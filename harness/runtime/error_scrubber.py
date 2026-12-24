"""7-class error scrubber plus header-form secrets for subprocess, MCP and HTTP error text (#1170). Stdlib only."""
from __future__ import annotations
import re
_HTML_RE = re.compile(r"(?is)<!doctype\s+html|<html[\s>]")
_TITLE_RE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")
_STATUS_RE = re.compile(r"\b([1-5]\d\d)\b")
RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?im)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|x-auth-token|x-ce-mcp-token)\s*:\s*.+?(?=\s+(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s|\s+https?://|\s+at\s|$)"), r"\1: <redacted>"),
    (re.compile(r"AIza[0-9A-Za-z_-]{35}"), "<redacted:api-key>"),
    (re.compile(r"\bAQ\.[0-9A-Za-z._-]+"), "<redacted:session-token>"),
    (re.compile(r"\bya29\.[0-9A-Za-z._-]+"), "<redacted:oauth-token>"),
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/-]+=*"), r"\1 <redacted>"),
    (re.compile(r"(?i)([?&](?:key|api_key|token|access_token|sig|signature)=)[^&\s\"']+"), r"\1<redacted>"),
    (re.compile(r"(?i)\b(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:internal|corp))(?::\d+)?\b"), "<internal-host>"),
)
def _collapse_html(text: str) -> str:
    m = _HTML_RE.search(text)
    if not m:
        return text
    head = " ".join(text[: m.start()].split())
    title = _TITLE_RE.search(text)
    t = " ".join(re.sub(r"<[^>]+>", "", title.group(1)).split()) if title else ""
    st = _STATUS_RE.search(head) or _STATUS_RE.search(t)
    tag = f"[html {st.group(1) if st else 'error'}: {t or 'page'}]"
    return f"{head} {tag}".strip()[:240]
def scrub_sensitive_error(raw: object, max_chars: int = 600) -> str:
    text = _collapse_html(str(raw or ""))
    for rx, rep in RULES:
        text = rx.sub(rep, text)
    return text if len(text) <= max_chars else text[: max(0, max_chars - 3)] + "..."
_FAILURE_KINDS = frozenset({"input", "missing_tool", "output", "policy", "timeout", "verification", "internal"})
def build_failure_document(
    *,
    exit_code: int,
    kind: str,
    code: str,
    reason: str,
    message: object,
    try_command: str = "",
    retryable: bool = False,
) -> dict[str, object]:
    """Emit a scrubbed structured failure JSON document (SPEC v2)."""
    k = str(kind or "internal").strip().casefold()
    if k not in _FAILURE_KINDS:
        k = "internal"
    return {
        "status": "failed",
        "exit_code": int(exit_code),
        "error": {
            "kind": k,
            "code": str(code or "CE_ERROR"),
            "reason": str(reason or "error"),
            "message": scrub_sensitive_error(message),
            "try_command": scrub_sensitive_error(str(try_command or "").strip()),
            "retryable": bool(retryable),
        },
    }
def validate_try_hint(parser_lookup, try_cmd: str) -> bool:
    """Validate a `try:` CLI hint against its target ArgumentParser without shell execution."""
    import contextlib, io, shlex
    try:
        tokens = shlex.split(str(try_cmd or "").strip())
    except ValueError:
        return False
    if not tokens:
        return False
    if tokens[0] in {"python", "python3", "python3.14", "py"}:
        tokens = tokens[1:]
        if tokens[:1] == ["-3"]:
            tokens = tokens[1:]
    if tokens and (tokens[0] == "tool.py" or tokens[0].endswith("/tool.py") or tokens[0] == "chaos-engine"):
        tokens = tokens[1:]
        if tokens[:1] == ["tool"]:
            tokens = tokens[1:]
    if not tokens:
        return False
    if tokens in (["--help"], ["-h"], ["help"]):
        return True
    cmd, rest = tokens[0], tokens[1:]
    parser = parser_lookup(cmd) if callable(parser_lookup) else parser_lookup.get(cmd)
    if parser is None:
        return False
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            parser.parse_args(rest)
        return True
    except SystemExit as exc:
        return exc.code == 0
