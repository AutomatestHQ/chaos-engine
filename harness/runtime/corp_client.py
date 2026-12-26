"""MIT stdlib client & local fail-closed verifiers for corporate Hub integration (#1301)."""
from __future__ import annotations
import base64, hashlib, json, os, re, subprocess, time, urllib.parse, urllib.request
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from runtime import atomic_io
CORP_RECEIPT_SCHEMA = "ce.corp.receipt/v1"
RSI_PAYLOAD_SCHEMA = "ce.rsi-payload/v1"
POLICY_ENVELOPE_KEYS = frozenset({"policy_version", "payload_b64", "ed25519_sig_b64"})
MAX_RESPONSE_BYTES = 1024 * 1024
CORP_ENDPOINTS = {
    "receipts": "/api/v1/corp/receipts",
    "slice_lease": "/api/v1/corp/leases/slice",
    "build_admission": "/api/v1/corp/admission/leases",
    "posture": "/api/v1/corp/posture",
    "rsi_ingest": "/api/v1/corp/rsi/ingest",
}
_FORBIDDEN_KEYS = frozenset({
    "prompt", "raw_prompt", "diff", "raw_diff", "stdout", "stderr", "env", "dotenv",
    "token", "access_token", "refresh_token", "id_token", "session_token", "secret",
    "client_secret", "password", "passwd", "api_key", "x_api_key", "private_key",
    "authorization", "cookie", "credentials",
})
_SECRET_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|"
    r"(?:AKIA|ASIA)[0-9A-Z]{16}|xox[abp]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}|"
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}|https?://[^/\s:@]+:[^/\s@]+@)"
)
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA256_PIN_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
_USES_INLINE_RE = re.compile(r"""^\s*(?:-\s*(?:\{\s*)?)?["']?uses["']?\s*:\s*["']?([^"'\s#,}]+)["']?""")
_USES_KEY_ONLY_RE = re.compile(r"""^\s*(?:-\s*)?["']?uses["']?\s*:\s*(?:#.*)?$""")
_RECEIPT_KINDS = frozenset({"slice_lease", "build_admission", "review_1x", "review_2x", "posture_drift"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
class PolicyTamperError(ValueError):
    """Fail-closed policy signature/integrity error (CLI exit 2)."""
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError(f"HTTP redirect refused ({code}) for corporate Hub endpoint")
def _b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value or not value.isascii() or not _B64URL_RE.fullmatch(value):
        raise PolicyTamperError("invalid strict base64url field")
    stripped = value.rstrip("=")
    if len(stripped) % 4 == 1:
        raise PolicyTamperError("invalid base64url length")
    pad = "=" * (-len(stripped) % 4)
    try:
        return base64.b64decode((stripped + pad).encode("ascii"), altchars=b"-_", validate=True)
    except ValueError as exc:
        raise PolicyTamperError(f"invalid base64url encoding: {exc}") from exc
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
def verify_org_policy_envelope(
    envelope: Mapping[str, Any],
    pubkey_hex: str,
    *,
    now_utc: datetime | None = None,
    verify_fn: Callable[[bytes, bytes, bytes], bool] | None = None,
) -> dict[str, Any]:
    """Verify ChaosHub org-policy.sig.json envelope; sign input is ASCII payload_b64."""
    if not isinstance(envelope, Mapping) or not POLICY_ENVELOPE_KEYS.issubset(envelope.keys()):
        raise PolicyTamperError("org-policy envelope missing required keys")
    pk = str(pubkey_hex or "").strip().casefold()
    if not _HEX64_RE.fullmatch(pk):
        raise PolicyTamperError("org_policy_pubkey_hex must be 64 lowercase hex chars (32 bytes)")
    payload_b64, sig_b64 = envelope["payload_b64"], envelope["ed25519_sig_b64"]
    outer_ver = envelope["policy_version"]
    if not isinstance(outer_ver, str) or not outer_ver.strip():
        raise PolicyTamperError("policy_version must be a non-empty string")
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
    inner_ver = payload.get("policy_version")
    if inner_ver is not None and inner_ver != outer_ver:
        raise PolicyTamperError("outer policy_version does not match signed payload")
    exp = payload.get("expires_at")
    if not isinstance(exp, str) or not exp.strip():
        raise PolicyTamperError("signed policy must include non-empty string expires_at")
    try:
        exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PolicyTamperError(f"invalid expires_at: {exp}") from exc
    if exp_dt.tzinfo is None:
        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    ref = now_utc or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    if ref > exp_dt:
        raise PolicyTamperError("org policy expired")
    floors = payload.get("corp_floors")
    if floors is not None and not isinstance(floors, dict):
        raise PolicyTamperError("corp_floors must be an object when present")
    return {"policy_version": outer_ver, "payload": payload, "corp_floors": dict(floors or {})}
def _norm_key(key: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key)
    return s.strip().casefold().replace("-", "_")
def sanitize_outbound_payload(obj: Any, *, path: str = "$") -> None:
    """Reject forbidden source/prompt/diff/secret keys or token literals (INV-03)."""
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            ks = str(k)
            if _SECRET_RE.search(ks):
                raise ValueError(f"secret-like literal blocked in key at {path}")
            if _norm_key(ks) in _FORBIDDEN_KEYS:
                raise ValueError(f"forbidden outbound key: {path}.{ks}")
            sanitize_outbound_payload(v, path=f"{path}.{ks}")
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for i, item in enumerate(obj):
            sanitize_outbound_payload(item, path=f"{path}[{i}]")
    elif isinstance(obj, str) and _SECRET_RE.search(obj):
        raise ValueError(f"secret-like literal blocked at {path}")
def _canonical_json_bytes(data: Mapping[str, Any]) -> bytes:
    return json.dumps(dict(data), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
def build_corp_receipt(
    *, receipt_id: str, kind: str, repo: str, commit_sha: str, prev_receipt_hash: str = "",
    ticket_id: str = "", provider: str = "", branch: str = "", pr_url: str = "",
    release_tag: str = "", review_subject: str = "", review_round: int = 0,
    reviewer_id: str = "", reviewer_model_tier: str = "",
    touched_paths: list[str] | None = None, verdict: str = "", ts_utc: str | None = None,
) -> dict[str, Any]:
    """Build a WORM-chain-ready ce.corp.receipt/v1 object matching chaos-hub@11a3aad."""
    if kind not in _RECEIPT_KINDS:
        raise ValueError(f"unsupported receipt kind: {kind}")
    if isinstance(review_round, bool) or not isinstance(review_round, int) or review_round < 0:
        raise ValueError("review_round must be a non-negative integer")
    tpaths = [str(p) for p in (touched_paths or ())]
    if kind in {"review_1x", "review_2x"}:
        if not str(reviewer_id).strip():
            raise ValueError(f"reviewer_id required for {kind}")
        if not tpaths:
            raise ValueError(f"touched_paths required for {kind}")
    body: dict[str, Any] = {
        "schema": CORP_RECEIPT_SCHEMA, "receipt_id": str(receipt_id), "kind": kind,
        "ts_utc": ts_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo": str(repo), "commit_sha": str(commit_sha), "ticket_id": str(ticket_id),
        "provider": str(provider), "branch": str(branch), "pr_url": str(pr_url),
        "release_tag": str(release_tag), "review_subject": str(review_subject),
        "review_round": review_round, "reviewer_id": str(reviewer_id),
        "reviewer_model_tier": str(reviewer_model_tier), "touched_paths": tpaths,
        "verdict": str(verdict), "prev_receipt_hash": str(prev_receipt_hash),
    }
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
    parsed = urllib.parse.urlsplit(hub_url.strip())
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError("hub_url must not contain userinfo, query, or fragment")
    host = parsed.hostname.casefold()
    if parsed.scheme == "https" or (parsed.scheme == "http" and host in _LOOPBACK_HOSTS):
        return hub_url.strip().rstrip("/")
    raise ValueError("hub_url must use https:// (or loopback http://127.0.0.1|localhost|[::1])")
def post_corp_json(
    hub_url: str, endpoint_key: str, payload: Mapping[str, Any],
    *, token: str = "", headers: Mapping[str, str] | None = None, timeout: float = 10.0,
) -> dict[str, Any]:
    """POST sanitized JSON to a dedicated /api/v1/corp/* endpoint (no redirects, capped read)."""
    path = CORP_ENDPOINTS[endpoint_key]
    sanitize_outbound_payload(payload)
    base = _validate_hub_url(hub_url)
    hdrs: dict[str, str] = {}
    if headers:
        for k, v in headers.items():
            kl = str(k).strip().casefold()
            if kl.startswith("x-chaoshub-evaluation-"):
                raise ValueError(f"reserved evaluation header rejected: {k}")
            hdrs[kl] = str(v)
    hdrs.setdefault("content-type", "application/json")
    hdrs.setdefault("accept", "application/json")
    if token:
        hdrs["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{base}{path}", data=_canonical_json_bytes(payload), headers=hdrs, method="POST")  # nosec B310
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(req, timeout=max(1.0, min(timeout, 30.0))) as resp:
        raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Hub response exceeds 1 MiB limit")
        text = raw.decode("utf-8", errors="replace").strip()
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
def _extract_workflow_uses(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    lines = text.splitlines()
    run_indent: int | None = None
    awaiting_uses_indent: int | None = None
    for i, line in enumerate(lines, 1):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(stripped)
        if run_indent is not None:
            if indent > run_indent:
                continue
            run_indent = None
        if awaiting_uses_indent is not None:
            if indent > awaiting_uses_indent:
                found.append((i, stripped.strip("\"'")))
            awaiting_uses_indent = None
            continue
        if re.match(r"^(?:-\s*)?[\"']?run[\"']?\s*:\s*[|>]", stripped):
            run_indent = indent
            continue
        if _USES_KEY_ONLY_RE.match(line):
            awaiting_uses_indent = indent
            continue
        m = _USES_INLINE_RE.match(line)
        if m:
            found.append((i, m.group(1)))
    return found
def _valid_json_artifact(path: Path, *, jsonl: bool = False) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            return False
        if jsonl:
            return all(isinstance(json.loads(ln), dict) for ln in text.splitlines() if ln.strip())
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
    if wf_dir.is_dir():
        for wf in sorted(wf_dir.iterdir()):
            if wf.suffix.lower() not in {".yml", ".yaml"} or not wf.is_file() or wf.is_symlink():
                continue
            for ln, ref in _extract_workflow_uses(wf.read_text(encoding="utf-8", errors="replace")):
                if ref.startswith("./"):
                    continue
                if ref.startswith("docker://"):
                    if not _SHA256_PIN_RE.search(ref):
                        unpinned.append(f"{wf.name}:{ln}:{ref}")
                elif "@" not in ref or not _HEX40_RE.fullmatch(ref.rsplit("@", 1)[1]):
                    unpinned.append(f"{wf.name}:{ln}:{ref}")
    sig_status = "unknown"
    if (root / ".git").exists():
        env = {k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}}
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
