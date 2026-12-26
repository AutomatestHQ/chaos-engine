"""MIT stdlib client & local fail-closed verifiers for corporate Hub integration (#1301).

Note: Ed25519 verification uses optional ``cryptography`` (Apache-2.0/BSD-3-Clause)
when installed and fails closed with ``PolicyTamperError`` otherwise (or callers
may inject ``verify_fn``). Aligns with live ``chaos-hub@11a3aad`` Phase A/B.
"""
from __future__ import annotations
import base64, hashlib, json, os, re, subprocess, time, unicodedata, urllib.parse, urllib.request
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from runtime import atomic_io
CORP_RECEIPT_SCHEMA = "ce.corp.receipt/v1"
RSI_PAYLOAD_SCHEMA = "ce.rsi-payload/v1"
POLICY_ENVELOPE_KEYS = frozenset({"policy_version", "payload_b64", "ed25519_sig_b64"})
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_ARTIFACT_BYTES = 5 * 1024 * 1024
MAX_SANITIZE_DEPTH = 16
CORP_ENDPOINTS = {
    "receipts": "/api/v1/corp/receipts",
    "slice_lease": "/api/v1/corp/leases/slice",
    "posture": "/api/v1/corp/posture",
    "brain_authorize": "/api/v1/corp/brain/authorize",
    "brain_prune_audit": "/api/v1/corp/brain/prune-audit",
    "tracker_links": "/api/v1/corp/tracker/links",
}
_FORBIDDEN_KEYS = frozenset({
    "prompt", "prompts", "raw_prompt", "diff", "diffs", "raw_diff", "stdout", "stderr",
    "env", "dotenv", "token", "access_token", "refresh_token", "id_token", "session_token",
    "secret", "client_secret", "password", "passwd", "api_key", "x_api_key", "private_key",
    "authorization", "cookie", "credentials", "args", "arguments", "file_contents", "code", "source", "raw",
})
_EVAL_HEADERS = frozenset({"x-evaluation-label", "x-eval-label"})
_SECRET_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|ch(?:p|ci)_[A-Za-z0-9_]{16,}|"
    r"sk-[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|xox[abp]-[A-Za-z0-9-]{10,}|"
    r"AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
    r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|"
    r"\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{16,}|"
    r"(?:https?|postgres(?:ql)?|rediss?|ssh|mysql)://[^/\s:@]+:[^/\s@]+@)"
)
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_ACTION_PIN_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
_DOCKER_PIN_RE = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")
_USES_FLOW_RE = re.compile(r"""(?:^|[,{\[\s])["']?uses["']?\s*:\s*["']?([^"'\s#,}\]]+)["']?""")
_USES_KEY_ONLY_RE = re.compile(r"""^\s*(?:-\s*)?["']?uses["']?\s*:\s*(?:#.*)?$""")
_RECEIPT_KINDS = frozenset({"slice_lease", "build_admission", "review_1x", "review_2x", "posture_drift"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
class PolicyTamperError(ValueError):
    """Fail-closed policy signature/integrity error (CLI exit 2)."""
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if fp is not None:
            try: fp.close()
            except OSError: pass
        raise ValueError(f"HTTP redirect refused ({code}) for corporate Hub endpoint")
def _b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value or not value.isascii() or not _B64URL_RE.fullmatch(value):
        raise PolicyTamperError("invalid strict base64url field")
    if "=" in value and len(value) % 4 != 0:
        raise PolicyTamperError("invalid base64url padding")
    stripped = value.rstrip("=")
    if len(stripped) % 4 == 1:
        raise PolicyTamperError("invalid base64url length")
    pad = "=" * (-len(stripped) % 4)
    try:
        decoded = base64.b64decode((stripped + pad).encode("ascii"), altchars=b"-_", validate=True)
    except ValueError as exc:
        raise PolicyTamperError(f"invalid base64url encoding: {exc}") from exc
    if base64.urlsafe_b64encode(decoded).rstrip(b"=") != stripped.encode("ascii"):
        raise PolicyTamperError("non-canonical base64url trailing bits")
    return decoded
def _default_ed25519_verify(pub_bytes: bytes, msg_bytes: bytes, sig_bytes: bytes) -> bool:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise PolicyTamperError("cryptography package required for Ed25519 policy verification") from exc
    try:
        Ed25519PublicKey.from_public_bytes(pub_bytes).verify(sig_bytes, msg_bytes)
        return True
    except (InvalidSignature, ValueError):
        return False
def _parse_utc(raw: str, field: str) -> datetime:
    val = raw.strip()
    if val.endswith("Z"):
        val = val[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(val)
    except ValueError as exc:
        raise PolicyTamperError(f"invalid {field}: {raw}") from exc
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
def verify_org_policy_envelope(
    envelope: Mapping[str, Any], pubkey_hex: str,
    *, now_utc: datetime | None = None, verify_fn: Callable[[bytes, bytes, bytes], bool] | None = None,
) -> dict[str, Any]:
    """Verify ChaosHub org-policy.sig.json (sign input: ASCII payload_b64; int policy_version)."""
    if not isinstance(envelope, Mapping) or not POLICY_ENVELOPE_KEYS.issubset(envelope.keys()):
        raise PolicyTamperError("org-policy envelope missing required keys")
    pk = str(pubkey_hex or "").strip().casefold()
    if not _HEX64_RE.fullmatch(pk):
        raise PolicyTamperError("org_policy_pubkey_hex must be 64 lowercase hex chars (32 bytes)")
    outer_ver = envelope["policy_version"]
    if isinstance(outer_ver, bool) or not isinstance(outer_ver, int) or outer_ver < 1:
        raise PolicyTamperError("policy_version must be a positive integer")
    payload_b64, sig_b64 = envelope["payload_b64"], envelope["ed25519_sig_b64"]
    if not isinstance(payload_b64, str) or not payload_b64.isascii() or not payload_b64:
        raise PolicyTamperError("payload_b64 must be non-empty ASCII")
    sig_bytes = _b64url_decode(sig_b64)
    if len(sig_bytes) != 64:
        raise PolicyTamperError("ed25519_sig_b64 must decode to 64 bytes")
    verifier = verify_fn or _default_ed25519_verify
    if not verifier(bytes.fromhex(pk), payload_b64.encode("ascii"), sig_bytes):
        raise PolicyTamperError("Ed25519 signature verification failed")
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise PolicyTamperError(f"invalid decoded policy JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise PolicyTamperError("decoded policy payload must be a JSON object")
    if payload.get("policy_version") != outer_ver or isinstance(payload.get("policy_version"), bool):
        raise PolicyTamperError("outer policy_version does not match signed payload")
    exp_raw = payload.get("expires_at")
    if isinstance(exp_raw, str) and exp_raw.strip():
        exp_dt = _parse_utc(exp_raw, "expires_at")
    elif isinstance(payload.get("issued_at"), str) and payload["issued_at"].strip():
        ttl = payload.get("offline_ttl_hours")
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or ttl <= 0:
            raise PolicyTamperError("signed policy offline_ttl_hours must be positive")
        exp_dt = _parse_utc(payload["issued_at"], "issued_at") + timedelta(hours=float(ttl))
    else:
        raise PolicyTamperError("signed policy must include expires_at or issued_at+offline_ttl_hours")
    ref = now_utc or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    if ref >= exp_dt:
        raise PolicyTamperError("org policy expired")
    floors = payload.get("corp_floors")
    if floors is not None and not isinstance(floors, dict):
        raise PolicyTamperError("corp_floors must be an object when present")
    return {"policy_version": outer_ver, "payload": payload, "corp_floors": dict(floors or {})}
def _norm_key(key: str) -> str:
    cleaned = "".join(ch for ch in unicodedata.normalize("NFKC", key) if unicodedata.category(ch) != "Cf")
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", cleaned)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return s.strip().casefold().replace("-", "_")
def sanitize_outbound_payload(obj: Any, *, path: str = "$", _depth: int = 0, _seen: set[int] | None = None) -> None:
    """Reject forbidden source/prompt/diff/secret keys or token literals (INV-03)."""
    if _depth > MAX_SANITIZE_DEPTH:
        raise ValueError(f"outbound payload exceeds max depth {MAX_SANITIZE_DEPTH} at {path}")
    seen = set() if _seen is None else _seen
    if isinstance(obj, Mapping):
        oid = id(obj)
        if oid in seen: raise ValueError(f"cyclic outbound payload at {path}")
        seen.add(oid)
        try:
            for k, v in obj.items():
                ks = str(k)
                if _SECRET_RE.search(ks): raise ValueError(f"secret-like literal blocked in key at {path}")
                if _norm_key(ks) in _FORBIDDEN_KEYS: raise ValueError(f"forbidden outbound key: {path}.{ks}")
                sanitize_outbound_payload(v, path=f"{path}.{ks}", _depth=_depth + 1, _seen=seen)
        finally:
            seen.discard(oid)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        oid = id(obj)
        if oid in seen: raise ValueError(f"cyclic outbound payload at {path}")
        seen.add(oid)
        try:
            for i, item in enumerate(obj):
                sanitize_outbound_payload(item, path=f"{path}[{i}]", _depth=_depth + 1, _seen=seen)
        finally:
            seen.discard(oid)
    elif isinstance(obj, str) and _SECRET_RE.search(obj):
        raise ValueError(f"secret-like literal blocked at {path}")
def _canonical_json_bytes(data: Mapping[str, Any]) -> bytes:
    return json.dumps(dict(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
def build_corp_receipt(
    *, receipt_id: str, kind: str, repo: str, commit_sha: str, prev_receipt_hash: str | None = None,
    ticket_id: str | None = None, provider: str | None = None, branch: str | None = None,
    pr_url: str | None = None, release_tag: str | None = None, review_subject: str | None = None,
    review_round: int | None = None, reviewer_id: str | None = None,
    reviewer_model_tier: str | None = None, touched_paths: list[str] | None = None,
    verdict: str | None = None, ts_utc: str | None = None,
) -> dict[str, Any]:
    """Build a WORM-chain-ready ce.corp.receipt/v1 object (omits unset optionals for Hub 422 parity)."""
    if kind not in _RECEIPT_KINDS:
        raise ValueError(f"unsupported receipt kind: {kind}")
    body: dict[str, Any] = {
        "schema": CORP_RECEIPT_SCHEMA, "receipt_id": str(receipt_id), "kind": kind,
        "ts_utc": ts_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo": str(repo), "commit_sha": str(commit_sha),
    }
    if kind in {"review_1x", "review_2x"}:
        if isinstance(review_round, bool) or review_round not in ({1} if kind == "review_1x" else {1, 2}):
            raise ValueError(f"invalid review_round for {kind}: {review_round!r}")
        for req_name, req_val in (("reviewer_id", reviewer_id), ("review_subject", review_subject), ("verdict", verdict)):
            if not isinstance(req_val, str) or not req_val.strip():
                raise ValueError(f"{req_name} required for {kind}")
        if not touched_paths:
            raise ValueError(f"touched_paths required for {kind}")
        if kind == "review_2x" and str(reviewer_model_tier or "").casefold() not in {"pro", "max"}:
            raise ValueError("review_2x requires reviewer_model_tier 'pro' or 'max'")
        body["review_round"] = review_round
        body["touched_paths"] = [str(p) for p in touched_paths]
    elif review_round is not None:
        if isinstance(review_round, bool) or review_round not in {1, 2}:
            raise ValueError("review_round must be 1 or 2 when provided")
        body["review_round"] = review_round
    for key, val in (
        ("prev_receipt_hash", prev_receipt_hash), ("ticket_id", ticket_id), ("provider", provider),
        ("branch", branch), ("pr_url", pr_url), ("release_tag", release_tag),
        ("review_subject", review_subject), ("reviewer_id", reviewer_id),
        ("reviewer_model_tier", reviewer_model_tier), ("verdict", verdict),
    ):
        if isinstance(val, str) and val.strip():
            body[key] = val.strip()
    sanitize_outbound_payload(body)
    body["sha256_digest"] = hashlib.sha256(_canonical_json_bytes(body)).hexdigest()
    return body
def build_rsi_payload(
    *, repo: str, head_sha: str, window: str, bugs: list[str] | None = None,
    enhancements: list[str] | None = None, keep: list[str] | None = None,
    stop: list[str] | None = None, start: list[str] | None = None,
    stores_pruned_count: int = 0, ci_status_digest: str = "",
) -> dict[str, Any]:
    """Build a sanitized ce.rsi-payload/v1 export for ChaosHub aggregation."""
    if isinstance(stores_pruned_count, bool) or not isinstance(stores_pruned_count, int) or stores_pruned_count < 0:
        raise ValueError("stores_pruned_count must be a non-negative integer")
    doc: dict[str, Any] = {
        "schema": RSI_PAYLOAD_SCHEMA, "repo": str(repo), "head_sha": str(head_sha),
        "window": str(window), "bugs": list(bugs or ()), "enhancements": list(enhancements or ()),
        "lessons": {"keep": list(keep or ()), "stop": list(stop or ()), "start": list(start or ())},
        "stores_pruned_count": stores_pruned_count, "ci_status_digest": str(ci_status_digest),
    }
    sanitize_outbound_payload(doc)
    return doc
def _validate_hub_url(hub_url: str) -> str:
    raw = hub_url.strip()
    if any(ch in raw for ch in ("\r", "\n", "\x00", "\\", ";")):
        raise ValueError("hub_url contains forbidden characters")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("hub_url must not contain userinfo")
    if parsed.query or parsed.fragment or (parsed.path and parsed.path != "/"):
        raise ValueError("hub_url must be a bare origin without path, query, or fragment")
    if not parsed.hostname or parsed.port == 0:
        raise ValueError("hub_url invalid host or port")
    host = parsed.hostname.casefold()
    if parsed.scheme == "https" or (parsed.scheme == "http" and host in _LOOPBACK_HOSTS):
        return raw.rstrip("/")
    raise ValueError("hub_url must use https:// (or loopback http://127.0.0.1|localhost|[::1])")
def post_corp_json(
    hub_url: str, endpoint_key: str, payload: Mapping[str, Any],
    *, token: str = "", headers: Mapping[str, str] | None = None, timeout: float = 10.0,
) -> dict[str, Any]:
    """POST sanitized JSON to a live /api/v1/corp/* endpoint (no proxy/redirects, capped read)."""
    path = CORP_ENDPOINTS[endpoint_key]
    sanitize_outbound_payload(payload)
    base = _validate_hub_url(hub_url)
    hdrs: dict[str, str] = {}
    if headers:
        for k, v in headers.items():
            kl, vs = str(k).strip().casefold(), str(v)
            if "\r" in kl or "\n" in kl or "\x00" in kl or "\r" in vs or "\n" in vs or "\x00" in vs:
                raise ValueError("header contains forbidden control characters")
            if kl.startswith("x-chaoshub-evaluation-") or kl in _EVAL_HEADERS:
                raise ValueError(f"reserved evaluation header rejected: {k}")
            if _SECRET_RE.search(vs) and kl != "authorization":
                raise ValueError(f"secret-like literal blocked in header: {k}")
            hdrs[kl] = vs
    hdrs.setdefault("content-type", "application/json")
    hdrs.setdefault("accept", "application/json")
    if token:
        if any(ch in token for ch in ("\r", "\n", "\x00")):
            raise ValueError("token contains forbidden control characters")
        hdrs["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{base}{path}", data=_canonical_json_bytes(payload), headers=hdrs, method="POST")  # nosec B310
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(req, timeout=max(1.0, min(timeout, 30.0))) as resp:
        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Hub response exceeds 1 MiB limit")
        try:
            text = raw.decode("utf-8", errors="strict").strip()
        except UnicodeDecodeError as exc:
            raise ValueError(f"Hub response is not valid UTF-8: {exc}") from exc
        if not text:
            return {"ok": True}
        doc = json.loads(text)
        if not isinstance(doc, dict):
            raise ValueError("Hub response must be a JSON object")
        return doc
@contextmanager
def local_single_slot_lease(lock_path: Path, *, timeout: float = 10.0):
    """Cross-platform offline single-slot heavy-build admission fallback."""
    with atomic_io.file_lock(lock_path, timeout=timeout):
        yield {"mode": "local-fallback", "lock_path": str(lock_path), "acquired_at": time.time()}
def _strip_yaml_comment(val: str) -> str:
    in_q = ""
    for i, ch in enumerate(val):
        if in_q:
            if ch == in_q: in_q = ""
        elif ch in {"'", '"'}:
            in_q = ch
        elif ch == "#" and (i == 0 or val[i - 1].isspace()):
            return val[:i].strip().strip("\"'")
    return val.strip().strip("\"'")
def _extract_workflow_uses(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    block_indent: int | None = None
    awaiting_uses_indent: int | None = None
    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(stripped)
        if block_indent is not None:
            if indent > block_indent: continue
            block_indent = None
        if awaiting_uses_indent is not None:
            if indent > awaiting_uses_indent:
                found.append((i, _strip_yaml_comment(stripped)))
            awaiting_uses_indent = None
            continue
        bm = re.match(r"^(\s*)(?:-\s+)?[\"']?[A-Za-z0-9_-]+[\"']?\s*:\s*[|>][-+]?(?:\s+#.*)?$", line)
        if bm:
            block_indent = len(bm.group(1)) + (2 if stripped.startswith("- ") else 0)
            continue
        if _USES_KEY_ONLY_RE.match(line):
            awaiting_uses_indent = indent
            continue
        for m in _USES_FLOW_RE.finditer(line):
            found.append((i, _strip_yaml_comment(m.group(1))))
    return found
def _valid_json_artifact(path: Path, *, jsonl: bool = False) -> bool:
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
        return False
    try:
        if path.stat().st_size > MAX_ARTIFACT_BYTES: return False
        text = path.read_text(encoding="utf-8").strip()
        if not text: return False
        if jsonl:
            rows = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
            return bool(rows) and all(isinstance(r, dict) and bool(r) for r in rows)
        obj = json.loads(text)
        return isinstance(obj, dict) and bool(obj)
    except (OSError, ValueError):
        return False
def verify_repo_posture(
    repo_root: Path, *, require_sbom_slsa: bool = False, require_signed_commit: bool = False,
) -> dict[str, Any]:
    """Verify 40-char SHA/docker digest pins, commit signature, and optional SBOM/SLSA."""
    root = Path(repo_root).resolve()
    unpinned: list[str] = []
    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir() and not wf_dir.is_symlink():
        for wf in sorted(wf_dir.iterdir()):
            if wf.suffix.lower() not in {".yml", ".yaml"} or not wf.is_file() or wf.is_symlink():
                continue
            for ln, ref in _extract_workflow_uses(wf.read_text(encoding="utf-8", errors="replace")):
                if ref.startswith("./"):
                    rel_ok = (root / ref).resolve().is_relative_to(root) and ".." not in Path(ref).parts
                    if not rel_ok: unpinned.append(f"{wf.name}:{ln}:{ref}")
                elif ref.startswith("docker://"):
                    if not _DOCKER_PIN_RE.fullmatch(ref): unpinned.append(f"{wf.name}:{ln}:{ref}")
                elif not _ACTION_PIN_RE.fullmatch(ref):
                    unpinned.append(f"{wf.name}:{ln}:{ref}")
    sig_status = "unknown"
    if (root / ".git").exists():
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG_") and k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}}
        try:
            proc = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%G?"], capture_output=True, text=True, timeout=10, check=False, env=env)
            sig_status = (proc.stdout or "").strip() if proc.returncode == 0 else "error"
        except (OSError, subprocess.SubprocessError):
            sig_status = "error"
    sbom_ok = any(_valid_json_artifact(root / p) for p in ("sbom.cdx.json", "bom.json", "dist/sbom.cdx.json"))
    slsa_ok = any(_valid_json_artifact(root / p, jsonl=True) for p in ("provenance.intoto.jsonl", "dist/provenance.intoto.jsonl"))
    sig_bad = sig_status in {"B", "R", "X", "Y", "E", "error"} or (require_signed_commit and sig_status not in {"G", "U"})
    ok = not unpinned and not sig_bad and (not require_sbom_slsa or (sbom_ok and slsa_ok))
    return {"ok": ok, "unpinned_actions": unpinned, "head_commit_sig": sig_status, "sbom_present": sbom_ok, "slsa_present": slsa_ok}
