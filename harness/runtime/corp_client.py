"""MIT stdlib client & local fail-closed verifiers for corporate Hub integration (#1301)."""
from __future__ import annotations
import base64, fcntl, hashlib, json, os, re, subprocess, time, urllib.error, urllib.request
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
CORP_RECEIPT_SCHEMA = "ce.corp.receipt/v1"
RSI_PAYLOAD_SCHEMA = "ce.rsi-payload/v1"
POLICY_ENVELOPE_KEYS = frozenset({"policy_version", "payload_b64", "ed25519_sig_b64"})
CORP_ENDPOINTS = {
    "receipts": "/api/v1/corp/receipts",
    "slice_lease": "/api/v1/corp/leases/slice",
    "build_admission": "/api/v1/corp/admission/leases",
    "posture": "/api/v1/corp/posture",
    "rsi_ingest": "/api/v1/corp/rsi/ingest",
    "active_policy": "/api/v1/policies/active",
}
_FORBIDDEN_KEYS = frozenset({
    "prompt", "raw_prompt", "diff", "raw_diff", "stdout", "stderr", "env",
    "dotenv", "token", "secret", "password", "api_key", "private_key", "authorization",
})
_SECRET_RE = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,})"
)
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_USES_RE = re.compile(r"(?m)^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+)['\"]?")
_RECEIPT_KINDS = frozenset({"slice_lease", "build_admission", "review_1x", "review_2x", "posture_drift"})
class PolicyTamperError(ValueError):
    """Fail-closed policy signature/integrity error (CLI exit 2)."""
def _b64url_decode(value: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise PolicyTamperError("empty base64url field")
    pad = "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode((value + pad).encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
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
    payload_b64 = envelope["payload_b64"]
    sig_b64 = envelope["ed25519_sig_b64"]
    if not isinstance(payload_b64, str) or not payload_b64.isascii() or not payload_b64:
        raise PolicyTamperError("payload_b64 must be non-empty ASCII")
    if not isinstance(sig_b64, str) or not sig_b64:
        raise PolicyTamperError("ed25519_sig_b64 must be non-empty")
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
    exp = payload.get("expires_at")
    if isinstance(exp, str) and exp.strip():
        try:
            exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise PolicyTamperError(f"invalid expires_at: {exp}") from exc
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        ref = now_utc or datetime.now(timezone.utc)
        if ref > exp_dt:
            raise PolicyTamperError("org policy expired")
    floors = payload.get("corp_floors")
    if floors is not None and not isinstance(floors, dict):
        raise PolicyTamperError("corp_floors must be an object when present")
    return {"policy_version": envelope["policy_version"], "payload": payload, "corp_floors": dict(floors or {})}
def sanitize_outbound_payload(obj: Any, *, path: str = "$") -> None:
    """Reject forbidden source/prompt/diff/secret keys or token literals (INV-03)."""
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            ks = str(k).strip().casefold()
            if ks in _FORBIDDEN_KEYS:
                raise ValueError(f"forbidden outbound key: {path}.{k}")
            sanitize_outbound_payload(v, path=f"{path}.{k}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            sanitize_outbound_payload(item, path=f"{path}[{i}]")
    elif isinstance(obj, str) and _SECRET_RE.search(obj):
        raise ValueError(f"secret-like literal blocked at {path}")
def _canonical_sha256(data: Mapping[str, Any]) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
def build_corp_receipt(
    *,
    receipt_id: str,
    kind: str,
    repo: str,
    commit_sha: str,
    prev_receipt_hash: str = "",
    ticket_id: str = "",
    provider: str = "",
    branch: str = "",
    pr_url: str = "",
    release_tag: str = "",
    review_subject: str = "",
    review_round: int = 0,
    reviewer_model_tier: str = "",
    verdict: str = "",
    ts_utc: str | None = None,
) -> dict[str, Any]:
    """Build a WORM-chain-ready ce.corp.receipt/v1 object (zero source/secret data)."""
    if kind not in _RECEIPT_KINDS:
        raise ValueError(f"unsupported receipt kind: {kind}")
    body: dict[str, Any] = {
        "schema": CORP_RECEIPT_SCHEMA,
        "receipt_id": str(receipt_id),
        "kind": kind,
        "ts_utc": ts_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repo": str(repo),
        "commit_sha": str(commit_sha),
        "ticket_id": str(ticket_id),
        "provider": str(provider),
        "branch": str(branch),
        "pr_url": str(pr_url),
        "release_tag": str(release_tag),
        "review_subject": str(review_subject),
        "review_round": int(review_round),
        "reviewer_model_tier": str(reviewer_model_tier),
        "verdict": str(verdict),
        "prev_receipt_hash": str(prev_receipt_hash),
    }
    sanitize_outbound_payload(body)
    body["sha256_digest"] = _canonical_sha256(body)
    return body
def build_rsi_payload(
    *,
    repo: str,
    head_sha: str,
    window: str,
    bugs: list[str] | None = None,
    enhancements: list[str] | None = None,
    keep: list[str] | None = None,
    stop: list[str] | None = None,
    start: list[str] | None = None,
    stores_pruned_count: int = 0,
    ci_status_digest: str = "",
) -> dict[str, Any]:
    """Build a sanitized ce.rsi-payload/v1 export for ChaosHub aggregation."""
    doc: dict[str, Any] = {
        "schema": RSI_PAYLOAD_SCHEMA,
        "repo": str(repo),
        "head_sha": str(head_sha),
        "window": str(window),
        "bugs": list(bugs or ()),
        "enhancements": list(enhancements or ()),
        "lessons": {"keep": list(keep or ()), "stop": list(stop or ()), "start": list(start or ())},
        "stores_pruned_count": int(stores_pruned_count),
        "ci_status_digest": str(ci_status_digest),
    }
    sanitize_outbound_payload(doc)
    return doc
def post_corp_json(
    hub_url: str,
    endpoint_key: str,
    payload: Mapping[str, Any],
    *,
    token: str = "",
    headers: Mapping[str, str] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """POST sanitized JSON to a dedicated /api/v1/corp/* endpoint (never /receipts/batch)."""
    path = CORP_ENDPOINTS[endpoint_key]
    if path == "/api/v1/receipts/batch":
        raise ValueError("refusing legacy /api/v1/receipts/batch endpoint for corp payload")
    sanitize_outbound_payload(payload)
    hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        for k, v in headers.items():
            if str(k).casefold().startswith("x-chaoshub-evaluation-"):
                raise ValueError(f"reserved evaluation header rejected: {k}")
            hdrs[str(k)] = str(v)
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    base = hub_url.rstrip("/")
    if not base.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ValueError("hub_url must use https:// (or loopback http:// for local dev)")
    data = json.dumps(dict(payload), sort_keys=True, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method="POST")  # nosec B310
    with urllib.request.urlopen(req, timeout=max(1.0, min(timeout, 30.0))) as resp:  # nosec B310
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {"ok": True}
@contextmanager
def local_single_slot_lease(lock_path: Path):
    """Offline standalone single-slot heavy-build admission fallback."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield {"mode": "local-fallback", "lock_path": str(lock_path), "acquired_at": time.time()}
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
def verify_repo_posture(repo_root: Path, *, require_sbom_slsa: bool = False) -> dict[str, Any]:
    """Verify 40-char SHA workflow pins, signed HEAD commit, and optional SBOM/SLSA artifacts."""
    root = Path(repo_root).resolve()
    unpinned: list[str] = []
    wf_dir = root / ".github" / "workflows"
    if wf_dir.is_dir():
        for wf in sorted(wf_dir.iterdir()):
            if wf.suffix.lower() not in {".yml", ".yaml"} or not wf.is_file() or wf.is_symlink():
                continue
            for i, line in enumerate(wf.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if line.lstrip().startswith("#"):
                    continue
                m = _USES_RE.match(line)
                if not m:
                    continue
                ref = m.group(1)
                if ref.startswith(("./", "docker://")):
                    continue
                if "@" not in ref or not _HEX40_RE.fullmatch(ref.rsplit("@", 1)[1]):
                    unpinned.append(f"{wf.name}:{i}:{ref}")
    sig_status = "unknown"
    if (root / ".git").exists():
        try:
            proc = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%G?"], capture_output=True, text=True, timeout=10, check=False)
            sig_status = (proc.stdout or "").strip() if proc.returncode == 0 else "error"
        except (OSError, subprocess.SubprocessError):
            sig_status = "error"
    sbom_ok = any((root / p).is_file() for p in ("sbom.cdx.json", "bom.json", "dist/sbom.cdx.json"))
    slsa_ok = any((root / p).is_file() for p in ("provenance.intoto.jsonl", "dist/provenance.intoto.jsonl"))
    ok = not unpinned and (not require_sbom_slsa or (sbom_ok and slsa_ok))
    return {"ok": ok, "unpinned_actions": unpinned, "head_commit_sig": sig_status, "sbom_present": sbom_ok, "slsa_present": slsa_ok}
