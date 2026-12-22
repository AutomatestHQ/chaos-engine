"""MCP proxy hardening: URI decode, auth strip, slash reject, Host/Origin 421."""
from __future__ import annotations
from urllib.parse import unquote, urlparse

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "127.0.0.1:0", "localhost:0"}
_LOOPBACK = {"127.0.0.1", "localhost"}

def _hostname(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if "://" in text:
        return (urlparse(text).hostname or "").casefold()
    if text.startswith("["):
        end = text.find("]")
        return text[1:end].casefold() if end != -1 else text.casefold()
    return text.split("%")[0].split(":")[0].casefold()

def normalize_uri(uri: str) -> str:
    return unquote(uri)

def strip_authorization(headers: dict[str, str], proxy_terminates: bool) -> dict[str, str]:
    out = dict(headers)
    if proxy_terminates:
        out.pop("Authorization", None)
        out.pop("authorization", None)
    return out

def reject_path_slashes(value: str, allow_path_slashes: bool = False) -> None:
    if not allow_path_slashes and ("/" in value or "%2f" in value.lower()):
        raise ValueError("path slash rejected")

def reject_undeclared(payload: dict, declared: set[str]) -> None:
    extra = set(payload) - declared
    if extra:
        raise ValueError(f"undeclared keys: {sorted(extra)}")

def host_origin_status(host: str, origin: str) -> int:
    host_ok = _hostname(host) in _LOOPBACK
    origin_ok = (not origin) or _hostname(origin) in _LOOPBACK
    return 200 if host_ok and origin_ok else 421

def reject_circular_mount(mounts: list[str]) -> None:
    if len(mounts) != len(set(mounts)):
        raise ValueError("circular server mount")
