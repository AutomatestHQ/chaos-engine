"""Shared loopback probe helpers for local-runtimes probe scripts. Stdlib only."""
from __future__ import annotations
import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit
TIMEOUT_SECONDS = 2
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
STATES = ("ABSENT", "UNHEALTHY", "READY")
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so a loopback probe cannot be sent elsewhere."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None
def loopback_models_url(url: str) -> bool:
    """Accept only an http loopback `/v1/models` URL. Reject everything else."""
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        return False
    if parsed.path.rstrip("/") != "/v1/models":
        return False
    if parsed.query or parsed.fragment:
        return False
    return True
def is_models_payload(body: bytes) -> bool:
    """True for a JSON list or an object carrying a models/data array."""
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if isinstance(value, list):
        return True
    if isinstance(value, dict):
        return isinstance(value.get("models"), list) or isinstance(value.get("data"), list)
    return False
def fetch_models(url: str, timeout: float = TIMEOUT_SECONDS) -> tuple[bool, bytes]:
    """GET url with proxies and redirects disabled. answered, body."""
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"Accept": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return True, response.read(65536)
    except urllib.error.HTTPError as error:
        body = error.read(65536) if error.fp is not None else b""
        return True, body
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, b""
def classify(cli_on_path: bool, answered: bool, payload_ok: bool) -> str:
    if payload_ok:
        return "READY"
    if answered or cli_on_path:
        return "UNHEALTHY"
    return "ABSENT"
def parse_model_rows(body: bytes) -> list[dict[str, object]]:
    """Session-only model rows. Echo advertised context_length when present; never invent."""
    value = json.loads(body.decode("utf-8"))
    rows: list = []
    if isinstance(value, list):
        rows = value
    elif isinstance(value, dict):
        if isinstance(value.get("data"), list):
            rows = value["data"]
        elif isinstance(value.get("models"), list):
            rows = value["models"]
    out: list[dict[str, object]] = []
    for row in rows:
        if isinstance(row, str):
            if row:
                out.append({"id": row})
            continue
        if not isinstance(row, dict):
            continue
        mid = row.get("id") or row.get("model") or row.get("name")
        if not isinstance(mid, str) or not mid:
            continue
        item: dict[str, object] = {"id": mid}
        advertised = row.get("context_length")
        if advertised is None:
            advertised = row.get("max_model_len")
        if isinstance(advertised, int) and not isinstance(advertised, bool) and advertised > 0:
            item["context_length"] = advertised
        out.append(item)
    return out
def parse_model_ids(body: bytes) -> list[str]:
    """Extract model ids from a models payload for session stdout only."""
    return [str(item["id"]) for item in parse_model_rows(body) if "id" in item]
