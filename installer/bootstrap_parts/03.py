def format_host_onboarding_cards(
    *,
    detected: list[tuple[str, str, bool]] | None = None,
    activated: dict[str, object] | None = None,
    color: bool = False,
    intensity: bool = False,
    targets: tuple[str, ...] | None = None,
    probes: dict[str, dict] | None = None,
) -> str:
    """Render a rustup-style host table; how/gap only for one actionable host."""
    detected_map = {
        host_id: found for host_id, _label, found in (detected or [])
    }
    activated_names = {
        str(name).casefold() for name in (activated or {})
    }
    probe_map = probes or {}

    def _probe(host_id: str) -> dict | None:
        row = probe_map.get(host_id)
        return row if isinstance(row, dict) else None

    def _is_activated(host_id: str) -> bool:
        return host_id in activated_names or any(
            name == host_id or name.startswith(f"{host_id}-")
            for name in activated_names
        )

    def _row_ready(host_id: str) -> bool:
        """Marketplace activation, or a trusted Grok hook load. A Codex file is not ready."""
        probe = _probe(host_id)
        if host_id == "grok" and isinstance(probe, dict) and probe.get("status") == "healthy":
            return True
        if host_id == "codex" and isinstance(probe, dict) and probe.get("status") in {
            "configured", "disabled", "unsupported",
        }:
            return False
        return _is_activated(host_id)

    actionable: str | None = None
    for host_id, _command, _label in HOST_DETECT_COMMANDS:
        if detected_map.get(host_id) and not _row_ready(host_id):
            actionable = host_id
            break
    if actionable is None:
        for host_id, _command, _label in HOST_DETECT_COMMANDS:
            if not detected_map.get(host_id) and not _row_ready(host_id):
                actionable = host_id
                break
    heading = _report_style("Hosts", "dim", enabled=color, intensity=intensity)
    lines = ["Host onboarding cards:", f"  {heading}"]
    for host_id, _command, _label in HOST_DETECT_COMMANDS:
        card = HOST_ONBOARDING_CARDS[host_id]
        found = bool(detected_map.get(host_id))
        probe = _probe(host_id)
        if host_id == "codex" and isinstance(probe, dict) and probe.get("status") in {
            "configured", "disabled", "unsupported",
        }:
            status = str(probe["status"])
        elif _row_ready(host_id):
            status = "activated"
        elif host_id == "copilot" and found:
            status = "IDE signal"
        elif found:
            status = "detected"
        else:
            status = "not on PATH"
        status_cell = f"{status:<14}"
        if color and status == "activated":
            status_cell = _report_style(status_cell, "ok", enabled=True, intensity=True)
        elif color or intensity:
            status_cell = _report_style(status_cell, "dim", enabled=color, intensity=intensity)
        path = card["path"].replace("file/hook injection", "file/hook")
        lines.append(f"    {card['label']:<16} {status_cell} {path}")
        if host_id == actionable:
            lines.append(f"      how: {card['how']}")
            gap = card["gap"]
            if (
                isinstance(probe, dict)
                and probe.get("detail")
                and probe.get("status") not in {None, "healthy", "absent"}
            ):
                gap = str(probe["detail"])
            lines.append(f"      gap: {gap}")
        elif (
            host_id == "codex"
            and isinstance(probe, dict)
            and probe.get("detail")
            and probe.get("status") not in {None, "healthy", "absent"}
        ):
            lines.append(f"      hook: {probe['detail']}")
    if targets and "grok-bot" in targets:
        lines.extend(_grok_bot_onboarding_lines())
    if targets and "openbot" in targets:
        lines.extend(_openbot_onboarding_lines())
    return "\n".join(lines) + "\n"


def _grok_bot_onboarding_lines() -> list[str]:
    """Point the Grok Bot card at hosts.INSTRUCTION_ONLY_HOSTS, not a receipt shim."""
    import importlib.util

    path = runtime_module(checkout_root(), "hosts.py")
    spec = importlib.util.spec_from_file_location("ce_bootstrap_hosts_card", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("hosts.py is required for the Grok Bot card")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    entry = module.INSTRUCTION_ONLY_HOSTS["grok-bot"]
    instructions = str(entry["instructions"])
    gap = str(entry["gap"])
    commands = (
        "entry --full, retrieve, delete-check, ethics-check, "
        "pre-done, dod, checkpoint, resume, maintain"
    )
    return [
        f"    {'Grok Bot':<16} {'instruction-only':<14} {instructions}",
        f"      how: Read {instructions} at task start. No receipt shim is installed.",
        f"      gap: {gap}",
        f"      self: tool.py {commands}. Residual risk GAP-BOT-ENTRY.",
    ]


def _openbot_onboarding_lines() -> list[str]:
    """Point the OpenBot card at hosts.INSTRUCTION_ONLY_HOSTS['openbot'] (canonical router)."""
    import importlib.util

    path = runtime_module(checkout_root(), "hosts.py")
    spec = importlib.util.spec_from_file_location("ce_bootstrap_openbot_card", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("hosts.py is required for the OpenBot card")
    module = importlib.util.module_from_spec(spec)
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _prev is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = _prev
        raise
    entry = module.INSTRUCTION_ONLY_HOSTS["openbot"]
    instructions = str(entry["instructions"])
    skill = str(entry.get("skill") or ".chaos-engine/skills/chaos-engine/SKILL.md")
    gap = str(entry["gap"])
    commands = (
        "entry --full, retrieve, delete-check, ethics-check, "
        "pre-done, dod, checkpoint, resume, maintain"
    )
    return [
        f"    {'OpenBot':<16} {'instruction-only':<14} {instructions}",
        f"      how: Read {instructions} and load {skill} directly. No hook runtime is installed.",
        f"      gap: {gap} (explicit retrieve receipt substitutes for read gate)",
        f"      self: tool.py {commands}.",
    ]



# Install-time client ids. Instruction-only ids stay out of HOST_CAPABILITIES.
INSTALL_HOST_IDS = (
    "claude",
    "codex",
    "grok",
    "gemini",
    "copilot",
    "opencode",
    "cursor",
    "antigravity",
    "grok-bot",
    "openbot",
)
_INSTALL_HOST_ALIASES = {
    "agy": "antigravity",
}
# Signals already read by this repository on 2026-11-08. Not detect_host(), and
# not PATH, GROK_SESSION_ID, GEMINI_HOME, GEMINI_PROJECT_DIR, or COPILOT_HOME.
IMPLICIT_CLIENT_SIGNALS = (
    ("CLAUDE_CODE_ENTRYPOINT", "claude"),
    ("CLAUDE_PLUGIN_ROOT", "claude"),
    ("CODEX_HOME", "codex"),
    ("GROK_HOOK_EVENT", "grok"),
    ("CURSOR_AGENT", "cursor"),
    ("CURSOR_CONVERSATION_ID", "cursor"),
)
PRECHECK_HOSTS = ("claude", "codex", "grok", "gemini")
CLIENT_QUESTION = "Which clients should this install complete?"


class InstallHostError(ValueError):
    """Explicit or implicit client selection failed closed."""


class InstallHostResolution:
    """Selected clients, and whether the interactive wizard may ask."""

    __slots__ = ("hosts", "prompt")

    def __init__(self, hosts: tuple[str, ...], prompt: bool) -> None:
        self.hosts = hosts
        self.prompt = prompt


def parse_install_hosts(raw: str) -> tuple[str, ...]:
    """Parse a comma- or whitespace-separated host list. Unknown ids fail closed."""
    parts = [
        _INSTALL_HOST_ALIASES.get(part.strip().casefold(), part.strip().casefold())
        for part in re.split(r"[\s,]+", raw.strip())
        if part.strip()
    ]
    known = ", ".join(INSTALL_HOST_IDS)
    if not parts:
        raise InstallHostError(f"missing ChaosEngine host (choose from: {known})")
    unknown = [part for part in parts if part not in INSTALL_HOST_IDS]
    if unknown:
        raise InstallHostError(
            "unknown ChaosEngine host: " + ", ".join(unknown) + f" (choose from: {known})"
        )
    return tuple(host for host in INSTALL_HOST_IDS if host in parts)


def resolve_install_hosts(
    *, explicit: str | None = None, environ: dict[str, str] | None = None
) -> InstallHostResolution:
    """Map --hosts / CHAOS_ENGINE_HOST, else exactly one implicit client signal.

    An empty result means no client. The prompt flag is true only then, so the
    interactive wizard may ask. This function does not call detect_host().
    """
    env = os.environ if environ is None else environ
    flag = explicit.strip() if isinstance(explicit, str) else ""
    configured = str(env.get("CHAOS_ENGINE_HOST") or "").strip()
    if flag or configured:
        chosen = parse_install_hosts(flag or configured)
        if flag and configured and chosen != parse_install_hosts(configured):
            known = ", ".join(INSTALL_HOST_IDS)
            raise InstallHostError(
                f"CHAOS_ENGINE_HOST={configured} conflicts with --hosts {flag} (choose from: {known})"
            )
        return InstallHostResolution(chosen, False)
    found: list[str] = []
    for key, host in IMPLICIT_CLIENT_SIGNALS:
        value = env.get(key)
        if isinstance(value, str) and value.strip() and host not in found:
            found.append(host)
    if len(found) > 1:
        raise InstallHostError("multiple ChaosEngine clients are active: " + " and ".join(found))
    if found:
        return InstallHostResolution((found[0],), False)
    return InstallHostResolution((), True)


def prechecked_completion_hosts(*, which=shutil.which) -> tuple[str, ...]:
    """PATH pre-check for the interactive empty answer. Not Copilot and not Cursor."""
    return tuple(host for host in PRECHECK_HOSTS if which(host))


def ask_completion_hosts(*, input_stream, output, which=shutil.which) -> tuple[str, ...]:
    """Ask once. An empty answer is the pre-checked set. An unknown id does not continue."""
    prechecked = prechecked_completion_hosts(which=which)
    known = ", ".join(INSTALL_HOST_IDS)
    marked = ", ".join(prechecked) if prechecked else "none"
    output.write(f"{CLIENT_QUESTION} [{known}]\n")
    output.write(f"Pre-checked (empty answer selects these only): {marked}\n")
    output.write("Clients: ")
    output.flush()
    answer = input_stream.readline()
    if not answer.strip():
        return prechecked
    try:
        return parse_install_hosts(answer)
    except InstallHostError:
        output.write(f"Unknown client. Choose from: {known}\n")
        raise


def detect_install_hosts(*, which=shutil.which) -> list[tuple[str, str, bool]]:
    """Return (id, label, detected) for the detected CLI hosts."""
    detected: list[tuple[str, str, bool]] = []
    for host_id, command, label in HOST_DETECT_COMMANDS:
        found = which(command) is not None
        if host_id == "copilot" and not found:
            # Copilot is IDE-hosted; treat a present `code`/`cursor` CLI as a soft signal.
            found = which("code") is not None or which("cursor") is not None
        detected.append((host_id, label, found))
    return detected


def run_first_run_wizard(
    *,
    project: Path,
    repository: str,
    with_maven_tools: bool,
    input_stream,
    output,
    which=shutil.which,
    ask_clients: bool = False,
    resolved_hosts: tuple[str, ...] = (),
) -> tuple[str, ...] | None:
    """Guide a first-time interactive install before any network work."""
    hosts = detect_install_hosts(which=which)
    present = [label for _host_id, label, found in hosts if found]
    absent = [label for _host_id, label, found in hosts if not found]
    unicode = stream_supports_unicode(output)
    found_glyph = status_glyph("ok", unicode=unicode)
    missing_glyph = status_glyph("pending", unicode=unicode)
    caps = detect_capabilities(output)
    color_on = caps.color != "none"
    intensity = color_on or bool(caps.tty and caps.cursor)
    output.write("ChaosEngine first-run wizard\n")
    output.write(_align_report("Project", str(project), color=color_on, intensity=intensity) + "\n")
    output.write(_align_report("Source", repository, color=color_on, intensity=intensity) + "\n")
    output.write("\n  " + paint("1. What gets installed", "dim", color=color_on, intensity=intensity) + "\n")
    output.write(
        "     The portable ChaosEngine core, lifecycle hooks, Memory, MemPalace,\n"
        "     Graphify CLI, host adapters, and the Caveman + Ponytail companion\n"
        "     skills (on by default; your off-switches still win).\n"
    )
    if with_maven_tools:
        output.write("     Maven Tools MCP will also be installed for this project.\n")
    output.write("\n  " + paint("2. Hosts", "dim", color=color_on, intensity=intensity) + "\n")
    if present:
        output.write("     Detected host CLIs: " + ", ".join(present) + "\n")
    else:
        output.write(
            "     No host CLIs detected yet (Claude Code, Codex, Grok, Gemini, or IDE).\n"
            "     Adapters still install for all supported hosts.\n"
        )
    if absent:
        output.write("     Not detected on PATH: " + ", ".join(absent) + "\n")
    for _host_id, label, found in hosts:
        glyph = found_glyph if found else missing_glyph
        status = "on PATH" if found else "not on PATH"
        role = "ok" if found else "dim"
        output.write(
            f"       {paint(glyph, role, color=color_on, intensity=intensity)} "
            f"{label:<16} {paint(status, role, color=color_on, intensity=intensity)}\n"
        )
    output.write("\n  " + paint("3. Next after install", "dim", color=color_on, intensity=intensity) + "\n")
    for host_id, label, found in hosts:
        glyph = found_glyph if found else missing_glyph
        role = "ok" if found else "dim"
        output.write(
            f"     {paint(glyph, role, color=color_on, intensity=intensity)} "
            f"{label}: {HOST_NEXT_ACTIONS[host_id]}\n"
        )
    if resolved_hosts:
        selected: tuple[str, ...] | None = tuple(resolved_hosts)
    elif ask_clients:
        selected = ask_completion_hosts(input_stream=input_stream, output=output, which=which) or None
    else:
        selected = None
    output.write("\n")
    output.flush()
    confirm_operation("Install companions (Caveman + Ponytail) with the core", input_stream=input_stream, output=output)
    confirm_operation("Continue ChaosEngine install", input_stream=input_stream, output=output)
    return selected


@contextmanager
def interactive_terminal():
    path = "CONIN$" if os.name == "nt" else os.path.join(os.sep, "dev", "tty")
    try:
        with open(path, "r", encoding="utf-8") as stream:  # noqa: PTH123 - controlling terminal path.
            yield stream
    except OSError as error:
        raise RuntimeError("interactive mode requires a usable controlling terminal") from error


def parse_retry_after(value: str) -> float | None:
    try:
        delay = float(value)
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if parsed is None or parsed.tzinfo is None:
            return None
        delay = max(0.0, parsed.timestamp() - time.time())
    if not 0 <= delay <= MAX_RETRY_AFTER_SECONDS:
        return None
    return delay


GITHUB_TOKEN_HOSTS = frozenset(
    {"api.github.com", "github.com", "codeload.github.com", "raw.githubusercontent.com"}
)
GH_AUTH_TIMEOUT_SECONDS = 5
RATE_LIMIT_FAILURE = "GitHub API rate limit reached"
_GH_CLI_TOKEN: list[str | None] = []
_GH_CLI_LOCK = threading.Lock()


def _gh_cli_token() -> str | None:
    """`gh auth token` once per process, bounded; None when gh is absent or signed out."""
    if os.environ.get("CHAOS_ENGINE_GH_AUTH", "").strip().casefold() in {"0", "false", "no", "off"}:
        return None
    with _GH_CLI_LOCK:
        if not _GH_CLI_TOKEN:
            _GH_CLI_TOKEN.append(_read_gh_cli_token())
        return _GH_CLI_TOKEN[0]


def _read_gh_cli_token() -> str | None:
    executable = shutil.which("gh")
    if not executable:
        return None
    try:
        completed = subprocess.run(  # nosec B603 - resolved gh binary, fixed argv.
            [executable, "auth", "token", "--hostname", "github.com"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=GH_AUTH_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    token = (completed.stdout or "").strip()
    if completed.returncode != 0 or not token or any(character.isspace() for character in token):
        return None
    return token


def github_request_token() -> tuple[str | None, str]:
    """#6235: GITHUB_TOKEN, then GH_TOKEN, then `gh auth token`, else anonymous.

    Returns the token and the name of its source. The value is only ever put
    in an Authorization header; it is never printed, traced, or written.
    """
    for key in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = os.environ.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip(), key
    token = _gh_cli_token()
    return (token, "gh auth token") if token else (None, "anonymous")


def request(url: str) -> urllib.request.Request:
    url = _rewrite_fixture_url(url)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ChaosEngine-bootstrap"}
    if (urllib.parse.urlsplit(url).hostname or "").casefold() in GITHUB_TOKEN_HOSTS:
        token, _source = github_request_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def _header(headers, name: str) -> str:
    if headers is None:
        return ""
    try:
        value = headers.get(name)
    except (AttributeError, TypeError):
        return ""
    if value is None:
        return ""
    return " ".join(str(value).split())[:80]


def _read_http_error_body(error: urllib.error.HTTPError) -> str:
    fp = getattr(error, "fp", None)
    if fp is None:
        return ""
    try:
        raw = fp.read(4096)
    except (OSError, ValueError, AttributeError):
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return str(raw or "")


def _remember_http_body(error: urllib.error.HTTPError) -> None:
    if getattr(error, "_ce_body", None) is not None:
        return
    error._ce_body = _read_http_error_body(error)


def _http_mentions_rate_limit(error: urllib.error.HTTPError) -> bool:
    if getattr(error, "_ce_body", None) is None:
        _remember_http_body(error)
    text = f"{getattr(error, 'msg', '') or ''}\n{getattr(error, '_ce_body', '') or ''}"
    return "rate limit" in text.casefold()


def http_error_detail(error: urllib.error.HTTPError) -> str:
    """Status, reason phrase, safe path, and rate-limit headers. No query or token."""
    url = str(getattr(error, "filename", None) or getattr(error, "url", "") or "")
    phrase = " ".join(str(getattr(error, "msg", "") or "").split())[:200]
    parts = [f"HTTP {error.code}"]
    if phrase:
        parts.append(phrase)
    parts.append(safe_url_path(url))
    extras = [
        f"{name}: {value}"
        for name in ("Retry-After", "X-RateLimit-Remaining", "X-RateLimit-Reset")
        if (value := _header(getattr(error, "headers", None), name))
    ]
    text = " ".join(parts)
    if extras:
        text += " (" + "; ".join(extras) + ")"
    return text


def rate_limit_failure(error: BaseException, url: str) -> str | None:
    """Actionable message for a GitHub 403/429 that is rate limited, else None.

    Quota is described as spent only when ``X-RateLimit-Remaining`` is ``0``.
    A reason phrase or body that says "rate limit" still names the status and path.
    """
    if not isinstance(error, urllib.error.HTTPError) or error.code not in {403, 429}:
        return None
    headers = error.headers
    remaining = _header(headers, "X-RateLimit-Remaining")
    if remaining != "0" and not _http_mentions_rate_limit(error):
        return None
    detail = http_error_detail(error)
    if remaining != "0":
        return (
            f"{RATE_LIMIT_FAILURE}: {detail}. "
            'Fix: export GITHUB_TOKEN="$(gh auth token)" '
            "(PowerShell: $env:GITHUB_TOKEN = gh auth token), or run `gh auth login` "
            "so the installer uses your GitHub login automatically; then rerun the same install command."
        )
    reset = _header(headers, "X-RateLimit-Reset")
    when = ""
    if reset.isdigit():
        minutes = max(0, round((int(reset) - time.time()) / 60))
        when = f"; it resets at {time.strftime('%H:%M UTC', time.gmtime(int(reset)))} (in about {minutes} min)"
    host = urllib.parse.urlsplit(url).hostname or "GitHub"
    _token, source = github_request_token()
    if source == "anonymous":
        quota = (
            f"{RATE_LIMIT_FAILURE}: the anonymous quota for {host} is spent{when}. "
            'Fix: export GITHUB_TOKEN="$(gh auth token)" '
            "(PowerShell: $env:GITHUB_TOKEN = gh auth token), or run `gh auth login` "
            "so the installer uses your GitHub login automatically; then rerun the same install command."
        )
    else:
        quota = (
            f"{RATE_LIMIT_FAILURE}: the quota of the token from {source} for {host} is spent{when}. "
            "Fix: wait for the reset, or export GITHUB_TOKEN with a different token; "
            "then rerun the same install command."
        )
    return f"{quota} Request: {detail}."


def valid_branch(branch: str) -> bool:
    parts = branch.split("/")
    return (
        re.fullmatch(r"[^\x00-\x20\x7f~^:?*\\\[\]]+", branch) is not None
        and not branch.startswith(("-", "/"))
        and not branch.endswith(("/", "."))
        and "//" not in branch
        and ".." not in branch
        and "@{" not in branch
        and branch != "HEAD"
        and all(part and not part.startswith(".") and not part.endswith(".lock") for part in parts)
    )


def is_transient_network_error(error: BaseException) -> bool:
    """True for blips worth a bounded exponential backoff (SSL EOF, GnuTLS, resets)."""
    if isinstance(error, urllib.error.HTTPError):
        retry_after = error.headers.get("Retry-After") if error.headers is not None else None
        return error.code in TRANSIENT_HTTP_STATUS or (
            error.code == 403 and retry_after is not None
        )
    if isinstance(error, (ConnectionError, TimeoutError, urllib.error.URLError)):
        return True
    if isinstance(error, ssl.SSLError):
        return True
    blob = f"{type(error).__name__}: {error}".upper()
    return any(marker in blob for marker in TRANSIENT_SSL_MARKERS)


def retry_delay(error: BaseException, attempt: int) -> float | None:
    """Per-attempt backoff; None means do not retry.

    CE 2026.10.31.8: ``ssl.SSLEOFError`` / UNEXPECTED_EOF used to return None
    (bare OSError path) and abort a 590-file raw download mid-tree. Treat SSL
    and marker-matched OSErrors as transient with exponential backoff.
    """
    if isinstance(error, urllib.error.HTTPError):
        retry_after = error.headers.get("Retry-After") if error.headers is not None else None
        if error.code not in TRANSIENT_HTTP_STATUS and not (
            error.code == 403 and retry_after is not None
        ):
            return None
        if retry_after is not None:
            delay = parse_retry_after(retry_after)
            if delay is None:
                return None
            return delay
        if error.code == 429:
            return MAX_RETRY_AFTER_SECONDS
        return RETRY_BASE_SECONDS * (2**attempt)
    if not is_transient_network_error(error):
        return None
    return RETRY_BASE_SECONDS * (2**attempt)


def rate_limit_reset_delay(error: BaseException) -> float | None:
    """One wait for a 403/429 that names ``X-RateLimit-Reset`` and not ``Retry-After``.

    The ceiling is ``MAX_RETRY_AFTER_SECONDS``, the same cap ``parse_retry_after`` uses.
    Callers sleep once and then fail; they do not open the request again.
    """
    if not isinstance(error, urllib.error.HTTPError) or error.code not in {403, 429}:
        return None
    headers = error.headers
    if headers is None or headers.get("Retry-After") is not None:
        return None
    if not _http_mentions_rate_limit(error):
        return None
    reset = _header(headers, "X-RateLimit-Reset")
    if not reset.isdigit():
        return None
    delay = max(0.0, int(reset) - time.time())
    if delay > MAX_RETRY_AFTER_SECONDS:
        return MAX_RETRY_AFTER_SECONDS
    return delay


class UpstreamReadError(RuntimeError):
    """A bounded upstream read failed. ``url_path`` is the path only, never a secret."""

    def __init__(self, message: str, *, url_path: str, http_status: int | None) -> None:
        super().__init__(message)
        self.url_path = url_path
        self.http_status = http_status


def safe_url_path(url: str) -> str:
    """Path of ``url`` with query, fragment, and userinfo removed."""
    path = urllib.parse.urlsplit(url).path or "/"
    if ".." in path.split("/"):
        return "/"
    path = re.sub(
        r"(?i)(token|secret|password|api_key)(=|/)[^/]+",
        r"\1\2<redacted>",
        path,
    )
    return path[:400]


def infer_read_purpose(url: str, purpose: str | None) -> str:
    """``download`` for source fetches; everything else stays a resolve read."""
    if purpose in {"download", "resolve"}:
        return purpose
    split = urllib.parse.urlsplit(url)
    host = (split.hostname or "").casefold()
    path = split.path.casefold()
    if host in {"raw.githubusercontent.com", "codeload.github.com"}:
        return "download"
    if (
        "git/trees/" in path
        or "/tarball/" in path
        or "/tar.gz/" in path
        or path.endswith(".tar.gz")
    ):
        return "download"
    return "resolve"


def upstream_read_failure_message(
    url: str, error: BaseException, attempts: int, purpose: str | None
) -> str:
    """Phase-specific cause. Resolve keeps the historical string; download names the HTTP status."""
    if infer_read_purpose(url, purpose) != "download":
        return "unable to resolve latest ChaosEngine from the configured upstream"
    status = error.code if isinstance(error, urllib.error.HTTPError) else None
    path = urllib.parse.urlsplit(url).path.casefold()
    label = (
        "tree"
        if "git/trees/" in path or "/tarball/" in path or "/tar.gz/" in path or path.endswith(".tar.gz")
        else "file"
    )
    status_text = f"HTTP {status} " if isinstance(status, int) else ""
    noun = "attempt" if attempts == 1 else "attempts"
    return (
        f"unable to download ChaosEngine source {label} "
        f"({status_text}after {attempts} {noun}): {safe_url_path(url)}"
    )


def _certificate_verify_failed(error: BaseException) -> bool:
    current: object = error
    for _ in range(5):
        if not isinstance(current, BaseException):
            return False
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        if "CERTIFICATE_VERIFY_FAILED" in str(current):
            return True
        reason = getattr(current, "reason", None)
        if isinstance(reason, BaseException) and reason is not current:
            current = reason
            continue
        cause = getattr(current, "__cause__", None)
        if isinstance(cause, BaseException) and cause is not current:
            current = cause
            continue
        return False
    return False


def _system_ca_context() -> ssl.SSLContext | None:
    """OS trust store. Verification stays required. Never an unverified context."""
    context = ssl.create_default_context()
    loaded = False
    if sys.platform == "darwin":
        chunks: list[bytes] = []
        for keychain in (
            "/System/Library/Keychains/SystemRootCertificates.keychain",
            "/Library/Keychains/System.keychain",
        ):
            if not os.path.isfile(keychain):
                continue
            try:
                chunks.append(
                    subprocess.check_output(  # nosec B603 - fixed security argv, no shell.
                        ["/usr/bin/security", "find-certificate", "-a", "-p", keychain],
                        stderr=subprocess.DEVNULL,
                        timeout=15,
                    )
                )
            except (OSError, subprocess.SubprocessError):
                continue
        blob = b"".join(chunks)
        if b"BEGIN CERTIFICATE" in blob:
            # Bytes cadata is DER. PEM from `security -p` must be str.
            context.load_verify_locations(cadata=blob.decode("ascii"))
            loaded = True
    else:
        for candidate in (
            "/etc/ssl/certs/ca-certificates.crt",
            "/etc/pki/tls/certs/ca-bundle.crt",
            "/etc/ssl/cert.pem",
            "/etc/ssl/certs/ca-bundle.crt",
        ):
            if os.path.isfile(candidate):
                context.load_verify_locations(cafile=candidate)
                loaded = True
                break
    if not loaded or context.verify_mode != ssl.CERT_REQUIRED or not context.check_hostname:
        return None
    return context


def _open_request(opener, built, timeout: float):
    """Open once. On a missing issuer, retry once with the OS trust store.

    A caller-supplied opener is not replaced. Other errors are not retried.
    """
    try:
        try:
            return opener(built, timeout=timeout)
        except TypeError:
            return opener(built)
    except urllib.error.URLError as error:
        if opener is not urllib.request.urlopen or not _certificate_verify_failed(error):
            raise
        system = _system_ca_context()
        if system is None:
            raise
        return urllib.request.urlopen(built, timeout=timeout, context=system)


def read_response(
    opener,
    url: str,
    *,
    limit: int = MAX_RESPONSE_BYTES,
    sleeper=None,
    progress=None,
    purpose: str | None = None,
) -> bytes:
    sleeper = time.sleep if sleeper is None else sleeper
    for attempt in range(MAX_READ_ATTEMPTS):
        try:
            with _open_request(opener, request(url), 30) as response:
                chunks = []
                total = 0
                while chunk := response.read(min(64 * 1024, limit + 1 - total)):
                    chunks.append(chunk)
                    total += len(chunk)
                    if progress is not None:
                        progress(len(chunk))
                    if total > limit:
                        break
                value = b"".join(chunks)
            break
        except (OSError, TimeoutError, urllib.error.URLError) as error:
            try:
                delay = retry_delay(error, attempt)
            finally:
                if isinstance(error, urllib.error.HTTPError):
                    _remember_http_body(error)
                    error.close()
            if delay is None or attempt + 1 == MAX_READ_ATTEMPTS:
                limited = rate_limit_failure(error, url)
                if limited is not None:
                    raise RuntimeError(limited) from error
                status = error.code if isinstance(error, urllib.error.HTTPError) else None
                raise UpstreamReadError(
                    upstream_read_failure_message(url, error, attempt + 1, purpose),
                    url_path=safe_url_path(url),
                    http_status=status if isinstance(status, int) else None,
                ) from error
            sleeper(delay)
    if len(value) > limit:
        raise ValueError("ChaosEngine upstream response exceeds the download limit")
    return value


def normalize_repository(value: str) -> str:
    """Accept `owner/name` or `https://github.com/owner/name[.git]` (#6230).

    Anything else is returned unchanged so `resolve_latest` rejects it.
    """
    match = GITHUB_URL.fullmatch(value.strip())
    return match.group(1) if match else value


def _pinned_local_head() -> str | None:
    """HEAD of an explicit local clone. Used only after the network resolve fails."""
    env = os.environ.get(LOCAL_CLONE_ENV, "").strip()
    if not env:
        return None
    root = resolve_local_clone(env)
    if root is None:
        return None
    try:
        completed = subprocess.run(  # nosec B603 B607 - fixed git argv, checkout from the env.
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    commit = (completed.stdout or "").strip()
    if completed.returncode != 0 or COMMIT.fullmatch(commit) is None:
        return None
    return commit


def resolve_latest(repository: str, branch: str | None, opener=urllib.request.urlopen) -> tuple[str, str]:
    repository = normalize_repository(repository)
    components = repository.split("/")
    if (
        REPOSITORY.fullmatch(repository) is None
        or len(components) != 2
        or any(component in {".", ".."} for component in components)
    ):
        raise ValueError("repository must be an explicit GitHub owner/repository")
    if branch is None:
        try:
            repository_document = read_response(
                opener,
                f"https://api.github.com/repos/{repository}",
                purpose="resolve",
            )
        except (OSError, urllib.error.URLError, TimeoutError, RuntimeError):
            pinned = _pinned_local_head()
            if pinned is None:
                raise
            return pinned, "main"
        try:
            repository_value = json.loads(repository_document)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("GitHub returned invalid repository metadata") from error
        branch = repository_value.get("default_branch") if isinstance(repository_value, dict) else None
        if not isinstance(branch, str):
            raise ValueError("GitHub returned invalid repository metadata")
    if not valid_branch(branch):
        raise ValueError("branch is invalid")
    if COMMIT.fullmatch(branch) is not None:
        return branch, branch
    encoded_branch = urllib.parse.quote(branch, safe="")
    try:
        document = read_response(
            opener,
            f"https://api.github.com/repos/{repository}/commits/{encoded_branch}",
            purpose="resolve",
        )
    except (OSError, urllib.error.URLError, TimeoutError, RuntimeError):
        pinned = _pinned_local_head()
        if pinned is None:
            raise
        return pinned, branch
    try:
        value = json.loads(document)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("GitHub returned an invalid ChaosEngine revision") from error
    commit = value.get("sha") if isinstance(value, dict) else None
    if not isinstance(commit, str) or COMMIT.fullmatch(commit) is None:
        raise ValueError("GitHub returned an invalid ChaosEngine revision")
    return commit, branch


def is_pack_path(path: PurePosixPath) -> bool:
    """A project pack or add-on manifest file that ships beside the core.

    `<dir>/ce-pack/...` is a project pack; `<dir>/ce-addons/...` holds optional
    add-on manifests. Files an add-on includes from elsewhere are fetched only
    after the user selected it (`download_addon_files`).
    """
    return len(path.parts) >= 3 and path.parts[1] in {"ce-pack", "ce-addons"}


ADDON_FLAG = re.compile(r"--(with|without)-([a-z][a-z0-9-]*)")


def split_addon_flags(arguments: list[str]) -> tuple[set[str], set[str], list[str]]:
    """`--with-<addon>` / `--without-<addon>` are validated against manifests after download."""
    requested: set[str] = set()
    removed: set[str] = set()
    rest: list[str] = []
    for argument in arguments:
        match = ADDON_FLAG.fullmatch(argument)
        if match is None:
            rest.append(argument)
            continue
        (requested if match.group(1) == "with" else removed).add(match.group(2))
    return requested, removed, rest


def _select_addon_blobs(
    tree: list, destination: Path, patterns: list[tuple[PurePosixPath, str]]
) -> tuple[list[PurePosixPath], set[PurePosixPath]]:
    """Add-on blobs still missing under ``destination``, and which of them are ``100755``."""
    selected: list[PurePosixPath] = []
    executable: set[PurePosixPath] = set()
    for entry in tree:
        path = PurePosixPath(str(entry.get("path", "")))
        if entry.get("type") != "blob" or ".." in path.parts or path.is_absolute():
            continue
        if destination.joinpath(*path.parts).is_file():
            continue
        if not any(
            path.is_relative_to(base) and fnmatch.fnmatchcase(path.relative_to(base).as_posix(), pattern)
            for base, pattern in patterns
        ):
            continue
        size = entry.get("size")
        if not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
            raise ValueError("ChaosEngine source file exceeds the download limit")
        selected.append(path)
        if entry.get("mode") == "100755":
            executable.add(path)
    return selected, executable


def download_addon_files(
    repository: str,
    commit: str,
    destination: Path,
    source: Path,
    addons: tuple[str, ...],
    *,
    opener=urllib.request.urlopen,
    reporter: InstallReporter | None = None,
) -> int:
    """Fetch files selected repository-shipped add-ons include from outside their folder."""
    catalog_path = runtime_module(source, "addon_catalog.py")
    if not addons or not catalog_path.is_file():
        return 0
    catalog = types.SimpleNamespace(**runpy.run_path(str(catalog_path)))
    found = catalog.discover(source)
    patterns = []
    for name in addons:
        entry = found[name]
        if entry["internal"] or not entry["manifest"].get("include"):
            continue
        manifest_path = PurePosixPath(Path(entry["root"]).relative_to(destination).as_posix()) / catalog.MANIFEST
        patterns.extend(catalog.repository_paths(manifest_path, entry["manifest"]))
    if not patterns:
        return 0
    encoded_repository = "/".join(urllib.parse.quote(part, safe="") for part in repository.split("/"))
    document = read_response(
        opener,
        f"https://api.github.com/repos/{encoded_repository}/git/trees/{commit}?recursive=1",
        purpose="download",
    )
    value = json.loads(document)
    if not isinstance(value, dict) or value.get("truncated") is not False:
        raise ValueError("GitHub returned an incomplete ChaosEngine source tree")
    selected, executable = _select_addon_blobs(value.get("tree", []), destination, patterns)
    if len(selected) > MAX_FILES:
        raise ValueError("ChaosEngine add-on contains too many files")
    for path in selected:
        encoded_path = "/".join(urllib.parse.quote(part, safe="") for part in path.parts)
        content = read_response(
            opener,
            f"https://raw.githubusercontent.com/{encoded_repository}/{commit}/{encoded_path}",
            limit=MAX_FILE_BYTES,
            purpose="download",
        )
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        if path in executable:
            mark_executable(target)
    if reporter is not None:
        reporter.trace(f"download {len(selected)} add-on files")
    return len(selected)


INSTALL_SOURCE_RECORD = ".chaos-engine-state/install-source.json"


def record_install_source(project: Path, repository: str, branch: str | None) -> None:
    """Keep the plain install source in local, untracked state for `maintain`.

    A portable manifest stores only digests and a consumer repository's origin is not
    the harness source, so `maintain` needs this record to rebuild the reinstall command.
    """
    path = Path(project) / INSTALL_SOURCE_RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"repository": normalize_repository(repository), "branch": branch or ""}
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")


def git_blob_sha1(content: bytes) -> str:
    """Git blob oid for *content* (sha1 of blob header + NUL + bytes)."""
    digest = hashlib.sha1()
    digest.update(b"blob " + str(len(content)).encode("ascii") + bytes([0]))
    digest.update(content)
    return digest.hexdigest()


def git_tree_sha1(entries: list[tuple[str, str, str]]) -> str:
    """Git tree oid. Each entry is ``(mode, name, hex_sha)``; directories use mode ``40000``."""

    def sort_key(item: tuple[str, str, str]) -> str:
        mode, name, _hexsha = item
        return name + "/" if mode == "40000" else name

    body = b"".join(
        f"{mode} {name}".encode("utf-8") + b"\0" + bytes.fromhex(hexsha)
        for mode, name, hexsha in sorted(entries, key=sort_key)
    )
    return hashlib.sha1(f"tree {len(body)}\0".encode("ascii") + body).hexdigest()


def source_directory_tree_sha(files: dict[str, tuple[bytes, bool]]) -> str:
    """Tree oid of one directory. Keys are relative posix paths; values are ``(bytes, executable)``."""
    nested: dict = {}
    for raw, (content, executable) in files.items():
        parts = PurePosixPath(raw).parts
        if not parts or any(part in {"", ".", ".."} for part in parts):
            raise ValueError("ChaosEngine source tree contains an unsafe path")
        node = nested
        for part in parts[:-1]:
            child = node.get(part)
            if child is None:
                child = {}
                node[part] = child
            elif not isinstance(child, dict):
                raise ValueError("ChaosEngine source tree has an unexpected layout")
            node = child
        if isinstance(node.get(parts[-1]), dict):
            raise ValueError("ChaosEngine source tree has an unexpected layout")
        node[parts[-1]] = (content, executable)
    return _hash_source_tree(nested)


def _hash_source_tree(node: dict) -> str:
    entries: list[tuple[str, str, str]] = []
    for name, value in node.items():
        if isinstance(value, dict):
            entries.append(("40000", name, _hash_source_tree(value)))
        else:
            content, executable = value
            entries.append(("100755" if executable else "100644", name, git_blob_sha1(content)))
    return git_tree_sha1(entries)



ORIGIN_ONLY_ROOT_FILES = frozenset(
    {
        "CONTRIBUTING.md",
        "CONTRIBUTORS.md",
        "CODE_OF_CONDUCT.md",
        "SECURITY.md",
        "CHANGELOG.md",
        "ROADMAP.md",
    }
)


REMOTE_MANIFEST_NAME = "chaosengine-manifest.json"
RELEASE_VERSION = re.compile(r"^v?\d+(?:\.\d+)?\.\d{8}(?:\.\d+)?$")
_SYNC_ACTIONS = frozenset({"unchanged", "update", "add", "restore", "edited", "stray", "remove"})


def normalize_payload(content: bytes) -> bytes:
    """Line-ending-only differences compare equal. The stored form is LF."""
    return content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def payload_sha256(content: bytes) -> str:
    return hashlib.sha256(normalize_payload(content)).hexdigest()


def assert_safe_sync_path(path: str) -> PurePosixPath:
    relative = PurePosixPath(path)
    if (
        relative.is_absolute()
        or not relative.parts
        or ".." in relative.parts
        or any(part in {"", ".", ".."} for part in relative.parts)
    ):
        raise ValueError(f"CE-INSTALL-FAILED: unsafe path {path}")
    return relative


def plan_file_actions(
    remote_files: dict[str, dict[str, object]],
    base_files: dict[str, str],
    local_sha: dict[str, str],
) -> list[dict[str, object]]:
    """Compare remote manifest, installed base, and on-disk sha256.

    ``local_sha`` values are newline-normalized. A missing path is absent from the dict.
    """
    actions: list[dict[str, object]] = []
    paths = set(remote_files) | set(base_files) | set(local_sha)
    for path in sorted(paths):
        assert_safe_sync_path(path)
        remote = remote_files.get(path)
        base = base_files.get(path)
        local = local_sha.get(path)
        if path not in remote_files and path.startswith("addons/"):
            # Add-on payloads are published by the add-on step, not the core manifest.
            continue
        if path not in remote_files and path not in base_files:
            actions.append({"path": path, "action": "stray"})
            continue
        if path not in remote_files:
            actions.append({"path": path, "action": "remove", "edited": local is not None and local != base})
            continue
        remote_sha = str(remote.get("sha256") or "") if isinstance(remote, dict) else ""
        if local is None:
            actions.append({"path": path, "action": "add" if path not in base_files else "restore"})
            continue
        if base is not None and local == base and remote_sha == base:
            actions.append({"path": path, "action": "unchanged"})
            continue
        if base is not None and local == base and remote_sha != base:
            actions.append({"path": path, "action": "update"})
            continue
        if base is not None and local != base:
            actions.append({"path": path, "action": "edited", "remote": remote_sha})
            continue
        if local == remote_sha:
            actions.append({"path": path, "action": "unchanged"})
            continue
        actions.append({"path": path, "action": "add" if base is None else "update"})
    return actions


def sync_counts(actions: list[dict[str, object]]) -> dict[str, int]:
    counts = {name: 0 for name in sorted(_SYNC_ACTIONS)}
    for row in actions:
        action = str(row.get("action") or "")
        if action in counts:
            counts[action] += 1
    counts["updated"] = counts["update"]
    counts["added"] = counts["add"] + counts["restore"]
    return counts


def format_sync_counts(actions: list[dict[str, object]]) -> str:
    counts = sync_counts(actions)
    return f"{counts['updated']} updated, {counts['added']} added, {counts['unchanged']} unchanged"


def core_blob_cache_root() -> Path:
    """Same root as ``dependencies.download_cache_root``. Inlined: curl|bash has no package path."""
    override = os.environ.get("CHAOS_ENGINE_CACHE_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or _bootstrap_home_dir() / "AppData/Local") / "chaos-engine"
    elif sys.platform == "darwin":
        base = _bootstrap_home_dir() / "Library/Caches/chaos-engine"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or _bootstrap_home_dir() / ".cache") / "chaos-engine"
    return base / "downloads"


def cached_git_blob(sha: str) -> bytes | None:
    """Bytes previously stored under their git blob oid."""
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha or ""):
        return None
    path = core_blob_cache_root() / "git" / sha.casefold()
    try:
        if path.is_file() and not path.is_symlink():
            return path.read_bytes()
    except OSError:
        return None
    return None


def _store_cache_bytes(root: Path, name: str, content: bytes) -> None:
    """Best-effort cache write. A same-key race or a full disk must not fail the download."""
    temporary: Path | None = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        target = root / name
        if target.exists():
            return
        temporary = root / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        temporary.write_bytes(content)
        os.replace(temporary, target)
        temporary = None
    except OSError:
        return
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass


def store_git_blob(sha: str, content: bytes) -> None:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", sha or ""):
        return
    _store_cache_bytes(core_blob_cache_root() / "git", sha.casefold(), content)


def cached_blob(digest: str) -> bytes | None:
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        return None
    path = core_blob_cache_root() / digest
    try:
        if path.is_file() and not path.is_symlink():
            return path.read_bytes()
    except OSError:
        return None
    return None


def store_cached_blob(digest: str, content: bytes) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        return
    _store_cache_bytes(core_blob_cache_root(), digest, content)


def kept_edits_root(project: Path, stamp: str) -> Path:
    return project / ".chaos-engine-state" / "kept-edits" / stamp


def read_installed_file_index(project: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Return ``(base sha256 by path, normalized local sha256 by path)`` for ``.chaos-engine``."""
    target = project / ".chaos-engine"
    base: dict[str, str] = {}
    manifest_path = target / "manifest.json"
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            document = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            document = {}
        files = document.get("files") if isinstance(document, dict) else None
        if isinstance(files, dict):
            base = {str(key): str(value) for key, value in files.items() if isinstance(value, str)}
    local: dict[str, str] = {}
    if not target.is_dir():
        return base, local
    for path in sorted(target.rglob("*")):
        if path.is_symlink() or not path.is_file():
            if path.is_symlink():
                raise ValueError(f"CE-INSTALL-FAILED: link in installed tree: {path}")
            continue
        relative = path.relative_to(target).as_posix()
        if relative == "manifest.json" or "__pycache__" in PurePosixPath(relative).parts or relative.endswith(".pyc"):
            continue
        if relative in {"runtime/entry-stamp", ".overlay-materialize.json"}:
            continue
        local[relative] = payload_sha256(path.read_bytes())
    return base, local


def _downloaded_tree_index(source: Path) -> dict[str, str]:
    if not source.is_dir():
        return {}
    index: dict[str, str] = {}
    for path in sorted(source.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(source).as_posix()
        parts = PurePosixPath(relative).parts
        if "__pycache__" in parts or relative.endswith(".pyc") or relative == "manifest.json":
            continue
        assert_safe_sync_path(relative)
        index[relative] = payload_sha256(path.read_bytes())
    return index


def _dry_run_runtime_module(project: Path, source: Path, name: str, module_name: str):
    """Load one runtime file by path. curl|bash must not import the runtime package."""
    for root in (source, project / ".chaos-engine", checkout_root()):
        path = runtime_module(root, name)
        if not path.is_file() or path.is_symlink():
            continue
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        _prev = sys.modules.get(spec.name)
        sys.modules[spec.name] = module
        try:
            try:
                spec.loader.exec_module(module)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
        except (OSError, SyntaxError, ImportError, ValueError):
            continue
        return module
    return None


def _dry_run_hosts_module(project: Path, source: Path):
    """Load hosts.py by path; curl|bash must not import the runtime package."""
    return _dry_run_runtime_module(project, source, "hosts.py", "ce_dry_run_receipts")


def _retired_receipt_removals(project: Path, hosts) -> list[str]:
    try:
        receipt, _raw = hosts.read_receipt(project)
        previous_after = receipt.get("after")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []
    if not isinstance(previous_after, dict):
        return []
    if previous_after and any(isinstance(item, str) for item in previous_after.values()):
        try:
            previous_after = hosts.decode_images(previous_after, nullable=True)
        except (OSError, ValueError, TypeError, AttributeError):
            return []
    try:
        retired = hosts.retired_receipt_paths(previous_after)
    except (OSError, ValueError, TypeError, AttributeError):
        return []
    removals: list[str] = []
    for relative in retired:
        expected = previous_after.get(relative)
        if not isinstance(relative, str) or not isinstance(expected, bytes):
            continue
        path = project / relative
        try:
            current = path.read_bytes() if path.is_file() and not path.is_symlink() else None
        except OSError:
            current = None
        if current == expected:
            removals.append(relative)
    return removals


def plan_dry_run_file_actions(
    project: Path, source: Path
) -> tuple[list[dict[str, object]], str | None]:
    """Diff a downloaded tree against the installed overlay without writing anything."""
    try:
        remote = _downloaded_tree_index(source)
    except (OSError, ValueError):
        return [], "downloaded tree could not be compared"
    if not remote:
        return [], "downloaded tree could not be compared"
    base, local = read_installed_file_index(project)
    remote_files = {path: {"sha256": digest} for path, digest in remote.items()}
    try:
        actions = plan_file_actions(remote_files, base, local)
    except (OSError, ValueError):
        return [], "downloaded tree could not be compared"
    hosts = _dry_run_hosts_module(project, source)
    if hosts is not None:
        planned = {str(row.get("path")) for row in actions}
        for relative in _retired_receipt_removals(project, hosts):
            if relative not in planned:
                actions.append({"path": relative, "action": "remove", "retired": True})
                planned.add(relative)
    return actions, None


# uninstall name None: hosts.install writes the path on every upgrade. A host
# flag does not uninstall it. Shim hosts still uninstall when they are not selected.
_HOST_SURFACE_FILES = (
    ("cursor", ".cursor/hooks.json", "uninstall_cursor"),
    ("opencode", ".opencode/plugins/chaos-engine/index.js", "uninstall_opencode"),
    ("antigravity", ".agents/hooks.json", "uninstall_antigravity"),
    ("claude", ".claude/settings.json", None),
    ("codex", ".codex/hooks.json", None),
    ("copilot", ".github/hooks/chaos-engine.json", None),
    ("gemini", ".gemini/settings.json", None),
    ("grok", ".grok/hooks/lifecycle.json", None),
)
_OPENCODE_LEGACY_PLUGIN = ".opencode/plugins/chaos-engine-receipt.js"
# install RECEIPT_SHIM_TARGETS. Receipt-owned means this set and managed_paths.
_RECEIPT_SHIM_RELATIVES = (
    ".cursor/hooks.json",
    ".opencode/plugins/chaos-engine/index.js",
    ".agents/hooks.json",
)


def _hook_surfaces_module(project: Path, source: Path):
    """Load hook_surfaces.py by path. curl|bash must not import the runtime package."""
    for root in (source, project / ".chaos-engine", checkout_root()):
        path = runtime_module(root, "hook_surfaces.py")
        if not path.is_file() or path.is_symlink():
            continue
        spec = importlib.util.spec_from_file_location("ce_dry_run_hook_surfaces", path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        _prev = sys.modules.get(spec.name)
        sys.modules[spec.name] = module
        try:
            try:
                spec.loader.exec_module(module)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
        except (OSError, SyntaxError, ImportError, ValueError):
            continue
        return module
    return None


def _uninstall_would_unlink(project: Path, relative: str, uninstall) -> bool:
    """True when the real uninstall would unlink this file. The project is not written."""
    target = project / relative
    if not target.is_file() or target.is_symlink():
        return False
    with tempfile.TemporaryDirectory() as temporary:
        copy_root = Path(temporary)
        copy = copy_root / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(target.read_bytes())
        try:
            uninstall(copy_root)
        except (OSError, ValueError, TypeError):
            return False
        return not copy.exists()


def _consumer_tracked_shims(project: Path, source: Path, relatives: tuple[str, ...]) -> set[str]:
    """Paths completion restore will not rewrite because consumer mode keeps them tracked."""
    module = _dry_run_runtime_module(
        project, source, "consumer_mode.py", "ce_dry_run_consumer_mode"
    )
    if module is None:
        return set()
    try:
        if not module.enabled(project):
            return set()
        tracked = module.tracked(project, relatives)
    except (OSError, ValueError, TypeError, AttributeError):
        return set()
    if not isinstance(tracked, (set, list, tuple, frozenset)):
        return set()
    return {item for item in tracked if isinstance(item, str)}


def _receipt_restored_shims(project: Path, source: Path) -> frozenset[str]:
    """Shim paths completion restore would write back after unwire.

    Omit a dry-run remove only for these. Cursor and OpenCode are not managed,
    so an uninstall that unlinks them stays a real removal.
    """
    hosts = _dry_run_hosts_module(project, source)
    if hosts is None:
        return frozenset()
    try:
        managed = hosts.managed_paths()
    except (OSError, ValueError, AttributeError, TypeError):
        return frozenset()
    if not isinstance(managed, (tuple, list, set, frozenset)):
        return frozenset()
    candidates = tuple(
        relative for relative in _RECEIPT_SHIM_RELATIVES if relative in managed
    )
    if not candidates:
        return frozenset()
    tracked = _consumer_tracked_shims(project, source, candidates)
    candidates = tuple(relative for relative in candidates if relative not in tracked)
    if not candidates:
        return frozenset()
    try:
        receipt, raw = hosts.read_receipt(project)
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return frozenset()
    if not isinstance(receipt, dict) or receipt.get("phase") != "installed":
        return frozenset()
    # read_receipt backfills missing paths from the live tree. Restore runs
    # after unwire, so only keys stored in the receipt after-image count.
    try:
        document = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError):
        return frozenset()
    stored_after = document.get("after") if isinstance(document, dict) else None
    if not isinstance(stored_after, dict):
        return frozenset()
    try:
        after = hosts.decode_images(receipt.get("after"), nullable=True)
    except (OSError, ValueError, TypeError, AttributeError):
        return frozenset()
    if not isinstance(after, dict):
        return frozenset()
    return frozenset(
        relative
        for relative in candidates
        if relative in stored_after and isinstance(after.get(relative), bytes)
    )


def dry_run_host_surface_actions(
    project: Path, source: Path, hosts: tuple[str, ...] | None
) -> list[dict[str, object]]:
    """Plan host-surface adds, updates, and owned removals without writing the project."""
    surfaces = _hook_surfaces_module(project, source)
    if surfaces is None:
        return []
    # No host flag wires every shim. An explicit set unwires the others.
    if hosts is None:
        selected = {host for host, _relative, _uninstall in _HOST_SURFACE_FILES}
    else:
        selected = set(hosts)
    rows: list[dict[str, object]] = []
    restored = frozenset()
    if any(
        host not in selected and uninstall_name is not None
        for host, _relative, uninstall_name in _HOST_SURFACE_FILES
    ):
        restored = _receipt_restored_shims(project, source)
    explicit_hosts = hosts is not None
    for host, relative, uninstall_name in _HOST_SURFACE_FILES:
        target = project / relative
        if host in selected or (not explicit_hosts and uninstall_name is None):
            exists = target.is_file() and not target.is_symlink()
            rows.append({"path": relative, "action": "update" if exists else "add", "host_surface": True})
            continue
        if not uninstall_name:
            continue
        uninstall = getattr(surfaces, uninstall_name, None)
        if not callable(uninstall):
            continue
        if _uninstall_would_unlink(project, relative, uninstall):
            if relative in restored:
                continue
            rows.append({
                "path": relative,
                "action": "remove",
                "untracked": True,
                "host_surface": True,
            })
    legacy_uninstall = getattr(surfaces, "uninstall_opencode", None)
    if callable(legacy_uninstall) and _uninstall_would_unlink(
        project, _OPENCODE_LEGACY_PLUGIN, legacy_uninstall
    ):
        rows.append({
            "path": _OPENCODE_LEGACY_PLUGIN,
            "action": "remove",
            "untracked": True,
            "host_surface": True,
        })
    return rows


def _is_addon_receipt_path(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return len(parts) == 3 and parts[0] == "addons" and parts[2] == "receipt.json"


def _is_retro_export_path(path: str) -> bool:
    return path.replace("\\", "/") in {"retro/rules.json", "retro/ledger.jsonl"}


def verify_named_paths(target: Path) -> list[str]:
    """Owned paths whose raw bytes differ from the manifest digest.

    The manifest stores ``file_sha256`` of the original bytes. A newline-normalized
    hash false-positives a CR checkout. Add-on receipts and retro exports are not ownership.
    """
    project = target.parent if target.name == ".chaos-engine" else target
    base, _local = read_installed_file_index(project)
    root = project / ".chaos-engine"
    drifted: list[str] = []
    for path, digest in base.items():
        if _is_addon_receipt_path(path) or _is_retro_export_path(path):
            continue
        file = root / path
        if file.is_symlink() or not file.is_file():
            drifted.append(path)
            continue
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            drifted.append(path)
    return sorted(drifted)


