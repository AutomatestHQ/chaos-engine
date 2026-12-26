"""Stdlib installer UI: capabilities, mode, redaction, URL layout, captured commands.

Stage-1 inlines this file into bootstrap.py. Keep it import-safe mid-file.
"""
import importlib.util
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import textwrap
import urllib.parse
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
        return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
        except ImportError:
            resolved = Path(path).resolve()
            spec = importlib.util.spec_from_file_location(module_name, resolved)
            if spec is None or spec.loader is None:
                raise ImportError(f"cannot load {resolved}")
            mod = importlib.util.module_from_spec(spec)
            _prev = sys.modules.get(spec.name)
            sys.modules[spec.name] = mod
            try:
                spec.loader.exec_module(mod)
            except BaseException:
                if _prev is None:
                    sys.modules.pop(spec.name, None)
                else:
                    sys.modules[spec.name] = _prev
                raise
            return mod
_UNICODE_PROBE = "✓✗◉·…█▀▄┬├┴╱◆⠋"
_HYPERLINK_PROGRAMS = frozenset({"iTerm.app", "vscode", "WezTerm", "ghostty"})
_URL_RE = re.compile(r"https?://\S+")
class Capabilities:
    """What this stream can show. Cursor is not colour."""
    __slots__ = ("tty", "cursor", "color", "unicode", "hyperlinks", "width")
    def __init__(
        self,
        *,
        tty: bool,
        cursor: bool,
        color: str,
        unicode: bool,
        hyperlinks: bool,
        width: int,
    ) -> None:
        self.tty = tty
        self.cursor = cursor
        self.color = color
        self.unicode = unicode
        self.hyperlinks = hyperlinks
        self.width = width
def _environ(environ):
    return os.environ if environ is None else environ
def _stream_is_tty(stream, environ=None) -> bool:
    environ = _environ(environ)
    if environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    try:
        return bool(isatty()) if callable(isatty) else False
    except (OSError, ValueError):
        return False
def terminal_color_enabled(*, tty: bool, environ=None) -> bool:
    """Colour follows no-color.org. ``NO_COLOR`` wins. ``FORCE_COLOR`` never implies a TTY."""
    environ = _environ(environ)
    if environ.get("TERM") == "dumb":
        return False
    if environ.get("NO_COLOR"):
        return False
    if environ.get("CHAOS_ENGINE_COLOR") == "never":
        return False
    if environ.get("CHAOS_ENGINE_COLOR") == "always":
        return True
    force = environ.get("FORCE_COLOR")
    if force not in (None, "", "0"):
        return True
    return bool(tty)
_TRUECOLOR_TERM_PROGRAMS = frozenset({"vscode", "warpterminal", "alacritty", "hyper", "tabby", "rio", "contour", "konsole", "ghostty", "wezterm", "iterm.app"})
def _is_truecolor_env(environ) -> bool:
    ct = (environ.get("COLORTERM") or "").casefold()
    if "truecolor" in ct or "24bit" in ct or bool(environ.get("WT_SESSION")) or bool(environ.get("KONSOLE_VERSION")):
        return True
    vte = (environ.get("VTE_VERSION") or "").strip()
    return (vte.isascii() and vte.isdigit() and int(vte) >= 5000) or (environ.get("TERM_PROGRAM") or "").casefold() in _TRUECOLOR_TERM_PROGRAMS
def color_level(environ=None, *, enabled: bool) -> str:
    """``none``, ``16``, ``256``, or ``truecolor``."""
    if not enabled:
        return "none"
    environ = _environ(environ)
    if _is_truecolor_env(environ):
        return "truecolor"
    if "256color" in (environ.get("TERM") or ""):
        return "256"
    return "16"
# >>> generated: brand_mark
# Scan of docs/brand/symbol-primary.svg (caliber-v1). Regenerate: python3 scripts/ci/render_brand_mark.py --write
BRAND_MARK_WIDE = (
    ('   ▄██████ ███▄  ', '           cccc  '),
    (' ▄████████ █████▄', '           cccccc'),
    ('████▀        ████', '             cccc'),
    ('████   ▄██▄      ', '       cccc      '),
    ('████   █████     ', '       ccccc     '),
    ('████   ▀██▀      ', '       cccc      '),
    ('████▄        ████', '                 '),
    (' ▀██████████████▀', '                 '),
    ('   ▀██████████▀  ', '                 '),
)
BRAND_MARK_STACK = (
    ('   ▄██████ ███▄  ', '           cccc  '),
    (' ▄████████ █████▄', '           cccccc'),
    ('████▀        ████', '             cccc'),
    ('████   ▄██▄      ', '       cccc      '),
    ('████   █████     ', '       ccccc     '),
    ('████   ▀██▀      ', '       cccc      '),
    ('████▄        ████', '                 '),
    (' ▀██████████████▀', '                 '),
    ('   ▀██████████▀  ', '                 '),
)
# Wordmark scan of docs/brand/lockup-light.svg. Strokes are steel, not garnet.
BRAND_WORDMARK_WIDE = (
    ('█▀▀▀ ▐▌ ▐▌  ▐▛█▖ ▐▛▀▀█▌▐▛▀▀▀   ▐▛▀▀▘ █▙ ▐▌ █▀▀▀▘ █ ▐█▖▐█ ▐▛▀▀', '                                                             '),
    ('█    ▐███▌ ▗█▙█▙ ▐▌  ▐▌▝███▙   ▐███  █▜▙▟▌ █ ▄▄▖ █ ▐▛█▟█ ▐███', '                                                             '),
    ('█▄▄▄ ▐▌ ▐▌ ▟▌  █▖▐▙▄▄█▌▗▄▄▟█   ▐▙▄▄▖ █ ▀█▌ █▄▄▟▌ █ ▐▌▝██ ▐▙▄▄', '                                                             '),
)
BRAND_WORDMARK_ROW = 3
# <<< generated: brand_mark
# Cyber Garnet #C4162A (Caliber v2.0). Truecolor uses RGB; 256-color uses 160; 16-color uses ANSI red.
CYBERNETIC_RED = "\x1b[38;2;196;22;42m"
CYBER_GARNET = CYBERNETIC_RED
ANSI_256_RED = "\x1b[38;5;160m"
ANSI_RED = "\x1b[31m"
_COLOR_ROLES = {"ok": "32", "warn": "33", "fail": "31", "fail-bright": "1;91", "accent": "36"}
def paint(value: str, role: str, *, color: bool, intensity: bool = False) -> str:
    """Paint one semantic role. Prose stays the terminal's default foreground.

    ``dim`` and ``bold`` are intensity, so ``NO_COLOR`` keeps them. Colour roles
    use the terminal's own ANSI palette. Fixed RGB does not belong here.
    """
    if role in {"", "plain", "value"}:
        return value
    if role == "dim":
        if not intensity and not color:
            return value
        return f"\x1b[2m{value}\x1b[0m"
    if role == "bold":
        if not intensity and not color:
            return value
        return f"\x1b[1m{value}\x1b[0m"
    if not color:
        return value
    code = _COLOR_ROLES.get(role)
    if code is None:
        return value
    return f"\x1b[{code}m{value}\x1b[0m"
def paint_core(glyph: str, *, truecolor: bool) -> str:
    """Colour one core glyph. Armour stays unpainted. 16-color uses ``paint_mark_lines``."""
    if not truecolor:
        return glyph
    return f"{CYBERNETIC_RED}{glyph}\x1b[0m"
def mark_clear_space(rows: tuple) -> int:
    """Clear space equals the core's cell width."""
    indexes = [index for _glyphs, mask in rows for index, bit in enumerate(mask) if bit == "c"]
    if not indexes:
        return 1
    return max(indexes) - min(indexes) + 1
def paint_mark_lines(rows: tuple, *, level: str) -> list[str]:
    """Paint core runs. ``level`` is ``truecolor``, ``256``, ``16``, or ``none``."""
    painted: list[str] = []
    for glyphs, mask in rows:
        if level == "none" or "c" not in mask:
            painted.append(glyphs)
            continue
        parts: list[str] = []
        index = 0
        while index < len(glyphs):
            if mask[index] != "c":
                parts.append(glyphs[index])
                index += 1
                continue
            end = index + 1
            while end < len(mask) and mask[end] == "c":
                end += 1
            span = glyphs[index:end]
            color = CYBERNETIC_RED if level == "truecolor" else ANSI_256_RED if level == "256" else ANSI_RED
            parts.append(f"{color}{span}\x1b[0m")
            index = end
        painted.append("".join(parts))
    return painted
def cursor_enabled(*, tty: bool, environ=None, vt_ok: bool = True) -> bool:
    """Cursor addressing follows the TTY, not ``NO_COLOR`` or ``FORCE_COLOR``."""
    environ = _environ(environ)
    if not tty or not vt_ok:
        return False
    if environ.get("TERM") == "dumb":
        return False
    return True
def unicode_enabled(stream, environ=None) -> bool:
    environ = _environ(environ)
    if environ.get("CHAOS_ENGINE_ASCII") == "1":
        return False
    locale = environ.get("LC_ALL") or environ.get("LANG") or ""
    if locale in {"C", "POSIX"}:
        return False
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        _UNICODE_PROBE.encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True
def terminal_width() -> int:
    return max(20, shutil.get_terminal_size(fallback=(80, 24)).columns)
def select_mode(stream=None, *, tty: bool | None = None, environ=None) -> str:
    """``--json`` / ``CHAOS_ENGINE_JSON=1`` beats quiet, tty, and log."""
    environ = _environ(environ)
    if environ.get("CHAOS_ENGINE_JSON") == "1":
        return "json"
    if environ.get("CHAOS_ENGINE_QUIET") == "1":
        return "quiet"
    if tty is None:
        tty = _stream_is_tty(sys.stderr if stream is None else stream, environ)
    ci = bool(environ.get("CI")) or environ.get("GITHUB_ACTIONS") == "true"
    if tty and not ci and environ.get("TERM") != "dumb":
        return "tty"
    return "log"
def enable_windows_vt() -> bool:
    """Enable VT on a Windows console. Failure means plain text and no ESC bytes."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.GetStdHandle(-12)
        mode = ctypes.c_uint()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if not kernel.SetConsoleMode(handle, mode.value | 0x0004):
            return False
        return True
    except (AttributeError, OSError, ValueError):
        return False
def _tmux_supports_hyperlinks(environ) -> bool:
    term = environ.get("TERM") or ""
    if not environ.get("TMUX") and not term.startswith("tmux"):
        return False
    try:
        done = subprocess.run(
            ["tmux", "-V"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    match = re.search(r"(\d+)\.(\d+)", f"{done.stdout or ''}{done.stderr or ''}")
    if match is None:
        return False
    return (int(match.group(1)), int(match.group(2))) >= (3, 4)
def hyperlinks_allowed(environ=None) -> bool:
    """Allowlist, unless ``CHAOS_ENGINE_HYPERLINKS`` is ``0`` or ``1``."""
    environ = _environ(environ)
    override = environ.get("CHAOS_ENGINE_HYPERLINKS")
    if override == "0":
        return False
    if override == "1":
        return True
    if environ.get("WT_SESSION"):
        return True
    if environ.get("TERM_PROGRAM") in _HYPERLINK_PROGRAMS:
        return True
    if environ.get("KITTY_WINDOW_ID"):
        return True
    vte = environ.get("VTE_VERSION") or ""
    if vte.isascii() and vte.isdigit() and int(vte) >= 5000:
        return True
    return _tmux_supports_hyperlinks(environ)
def detect_capabilities(stream=None, environ=None, *, vt=None) -> Capabilities:
    """Detect once. A failed Windows VT enable stays plain: no cursor, colour, or links."""
    stream = sys.stderr if stream is None else stream
    environ = _environ(environ)
    tty = _stream_is_tty(stream, environ)
    vt_ok = True
    if tty and os.name == "nt":
        checker = vt if vt is not None else enable_windows_vt
        try:
            vt_ok = bool(checker())
        except (AttributeError, OSError, ValueError):
            vt_ok = False
    plain = bool(tty and os.name == "nt" and not vt_ok)
    enabled = False if plain else terminal_color_enabled(tty=tty, environ=environ)
    return Capabilities(
        tty=tty,
        cursor=False if plain else cursor_enabled(tty=tty, environ=environ, vt_ok=vt_ok),
        color="none" if plain else color_level(environ, enabled=enabled),
        unicode=unicode_enabled(stream, environ),
        hyperlinks=False if plain else hyperlinks_allowed(environ),
        width=terminal_width(),
    )
def link_label(url: str) -> str:
    host = urllib.parse.urlparse(url).hostname
    return host or "link"
def osc8(url: str, label: str) -> str:
    """OSC 8 hyperlink. Callers emit this only when hyperlinks are on and mode is tty."""
    shown = label or "link"
    return f"\x1b]8;;{url}\x1b\\{shown}\x1b]8;;\x1b\\"
def layout_lines(text: str, width: int, *, hyperlinks: bool = False) -> list[str]:
    """Wrap ``text``. A URL is never split at ``://``. It is its own line, or an OSC 8 label."""
    width = max(1, int(width))
    raw = strip_controls(text)
    parts = re.split(r"(https?://\S+)", raw)
    lines: list[str] = []
    pending = ""
    def flush() -> None:
        nonlocal pending
        if pending == "":
            return
        wrapped = textwrap.wrap(
            pending,
            width=width,
            break_long_words=True,
            break_on_hyphens=False,
        )
        if not wrapped:
            lines.append(pending[:width])
        else:
            lines.extend(wrapped)
        pending = ""
    for part in parts:
        if not part:
            continue
        if _URL_RE.fullmatch(part):
            flush()
            if hyperlinks:
                lines.append(osc8(part, link_label(part)))
            else:
                lines.append(part)
            continue
        pending += part
    flush()
    return lines or [""]
_COMMIT_SHA_ROW = re.compile(r"Commit\b.*\b([0-9a-fA-F]{40})\s*$")
def _commit_row_keeps_full_sha(line: str) -> bool:
    """A Commit row that already ends in a 40-hex SHA must stay intact."""
    return _COMMIT_SHA_ROW.search(line) is not None
def line_may_exceed_width(line: str) -> bool:
    """True for an unbreakable URL, an OSC 8 label, or a full 40-hex Commit row."""
    if "\x1b]8;;" in line:
        return True
    if _commit_row_keeps_full_sha(line):
        return True
    return _URL_RE.fullmatch(line.strip()) is not None
def run_captured(argv, runner=None, *, trace=None, **kwargs):
    """Run ``argv`` with stdout and stderr captured. The child does not inherit this process's stderr.

    The completed process grows a ``trace`` list of ``{argv, returncode, stdout, stderr}``.
    ``argv`` is passed through unchanged so callers can compare the original object.
    """
    run = subprocess.run if runner is None else runner
    options = dict(kwargs)
    options.pop("capture_output", None)
    if run is subprocess.run:
        options.setdefault("stdin", subprocess.DEVNULL)
    options["stdout"] = subprocess.PIPE
    options["stderr"] = subprocess.PIPE
    options.setdefault("text", True)
    done = run(argv, **options)
    stdout = getattr(done, "stdout", "") or ""
    stderr = getattr(done, "stderr", "") or ""
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", "replace")
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    record = {
        "argv": argv,
        "returncode": getattr(done, "returncode", None),
        "stdout": stdout,
        "stderr": stderr,
    }
    bucket = [] if trace is None else trace
    bucket.append(record)
    try:
        done.trace = bucket
    except (AttributeError, TypeError):
        pass
    return done
_REDACTION_FAILED = "redaction failed; artifact withheld"
_CLIENT_SCRUB_MODULE: object = None
_TOKEN_PATTERNS = (
    ("github-token", re.compile(r"github_pat_[A-Za-z0-9_]{16,}")),
    ("github-token", re.compile(r"gh[pous]_[A-Za-z0-9_]{16,}")),
    ("gitlab-token", re.compile(r"glpat-[A-Za-z0-9_\-]{16,}")),
    ("openai-token", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("xai-token", re.compile(r"\bxai-[A-Za-z0-9_\-]{16,}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}")),
    ("aws-access-key", re.compile(r"\bAKIA[A-Z0-9]{16}\b")),
)
# Stop before JSON quotes and brackets so a serialized trace stays valid.
_SECRET_VALUE = r"[^\s\"'`<>\[\]{},;]+"
_BEARER = re.compile(
    rf"(?i)\b((?:authorization\s*[:=]\s*)?bearer)\s+{_SECRET_VALUE}"
)
_USER_PASS = re.compile(r"(?i)\b[A-Za-z0-9._%+\-]{1,64}:[^@\s/:]{1,256}@")
_ENV_ASSIGN = re.compile(
    rf"(?i)\b([A-Za-z_][A-Za-z0-9_]*(?:_TOKEN|_KEY|_SECRET|_PASSWORD))\s*=\s*{_SECRET_VALUE}"
)
_LEGACY_ASSIGN = re.compile(
    rf"(?i)\b(token|secret|password|api_key)\s*=\s*{_SECRET_VALUE}"
)
_ENV_NAME = re.compile(r"(?i).*(_TOKEN|_KEY|_SECRET|_PASSWORD)$")
_HOME_PATTERNS = (
    re.compile(r"(?<![:\w])/mnt/[a-z]/Users/[^/\s]+", re.IGNORECASE),
    re.compile(r"(?<![:\w])[A-Za-z]:[\\/]Users[\\/][^\\/\s]+"),
    re.compile(r"(?<![:\w])/Users/[^/\s]+"),
    re.compile(r"(?<![:\w])/home/[^/\s]+"),
    re.compile(
        r"(?<![:\w])\\\\wsl(?:\$|\.localhost)\\[^\\]+\\(?:home|Users)\\[^\\\s]+",
        re.IGNORECASE,
    ),
)
_OTHER_ABS = re.compile(
    rf"(?<![:\w])(?:[A-Za-z]:[\\/]|\\\\[^\s\"'`<>\[\]{{}},;\\/]+[\\/]|/(?:media|mnt|Volumes|tmp|var|private|dev)/){_SECRET_VALUE}"
)
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
def strip_controls(text: str) -> str:
    """Drop C0/C1 and ESC from an external value. Keep tab, LF, and CR."""
    return _CONTROLS.sub("", text)
def _scrub_module():
    """Load ``client_name_scrub`` when this tree has it. Stage-1 may not."""
    global _CLIENT_SCRUB_MODULE
    if _CLIENT_SCRUB_MODULE is not None:
        return _CLIENT_SCRUB_MODULE or None
    here = Path(__file__).resolve().parent
    nested = here / "runtime" / "client_name_scrub.py"
    path = nested if nested.is_file() else here / "client_name_scrub.py"
    if not path.is_file():
        _CLIENT_SCRUB_MODULE = False
        return None
    module = _ce_load_module("ce_client_name_scrub_redact", path)
    _CLIENT_SCRUB_MODULE = module
    return module
def _denylist_tokens(root: Path | None) -> tuple[str, ...]:
    """Same tokens as ``client_name_scrub.load_denylist``."""
    module = _scrub_module()
    if module is not None:
        return tuple(module.load_denylist(root))
    tokens: list[str] = []
    raw = (os.environ.get("CHAOS_ENGINE_CLIENT_NAME_DENYLIST") or "").strip()
    if raw:
        tokens.extend(part.strip() for part in raw.split(","))
    if root is not None:
        path = Path(root) / ".chaos-engine-state" / "client-name-denylist.txt"
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    tokens.append(stripped)
    cleaned: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if len(token) < 3:
            continue
        key = token.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(token)
    return tuple(cleaned)
def _replace_env_values(text: str) -> str:
    values: list[str] = []
    for name, value in os.environ.items():
        if not isinstance(value, str) or not _ENV_NAME.fullmatch(name):
            continue
        # Every matching value, including short ones. Empty values cannot leak.
        stripped = value.strip()
        if stripped:
            values.append(stripped)
        if value and value != stripped:
            values.append(value)
    for value in sorted(set(values), key=len, reverse=True):
        text = re.sub(
            rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])",
            "<redacted:env>",
            text,
        )
    return text
def _replace_hostname(text: str) -> str:
    names: list[str] = []
    for candidate in (
        socket.gethostname(),
        platform.node(),
        os.environ.get("HOSTNAME", ""),
        os.environ.get("COMPUTERNAME", ""),
    ):
        candidate = (candidate or "").strip().strip(".")
        if len(candidate) < 3:
            continue
        if candidate.casefold() in {"localhost", "localhost.localdomain"}:
            continue
        names.append(candidate)
        short = candidate.split(".")[0]
        if short and short != candidate and len(short) >= 3:
            names.append(short)
    for name in sorted(set(names), key=len, reverse=True):
        text = re.sub(
            rf"(?i)(?<![A-Za-z0-9._-]){re.escape(name)}(?![A-Za-z0-9._-])",
            "<host>",
            text,
        )
    return text
def redact(text: str, root: Path | None = None) -> str:
    """Mask secrets and home paths. Same contract S3 will move to ``ce_ui.redact``.

    Placeholders keep the surrounding structure (``<home>/…``,
    ``<redacted:github-token>``). A raise at a sink writes
    ``redaction failed; artifact withheld`` instead of the original text.
    """
    if not isinstance(text, str):
        text = str(text)
    text = strip_controls(text)
    for label, pattern in _TOKEN_PATTERNS:
        text = pattern.sub(f"<redacted:{label}>", text)
    text = _BEARER.sub(lambda match: f"{match.group(1)} <redacted:bearer>", text)
    text = _USER_PASS.sub("<redacted:user-pass>@", text)
    text = _ENV_ASSIGN.sub(lambda match: f"{match.group(1)}=<redacted:env>", text)
    text = _replace_env_values(text)
    for token in sorted(_denylist_tokens(root), key=len, reverse=True):
        text = re.sub(re.escape(token), "<redacted:client-name>", text, flags=re.IGNORECASE)
    if root is not None:
        try:
            raw_root = str(root).strip()
            res_root = str(Path(root).resolve()).strip()
        except OSError:
            raw_root = str(root).strip()
            res_root = raw_root
        candidates = sorted(
            {p for p in (raw_root, res_root) if p and len(p) > 1 and p != "/"},
            key=len,
            reverse=True,
        )
        for cand in candidates:
            text = re.sub(
                rf"(?<![A-Za-z0-9_.-]){re.escape(cand)}(?=$|[/\\\s\"'`<>\[\]{{}},;:])",
                "<project>",
                text,
            )
    for pattern in _HOME_PATTERNS:
        text = pattern.sub("<home>", text)
    text = _OTHER_ABS.sub("[path]", text)
    text = _replace_hostname(text)
    text = _LEGACY_ASSIGN.sub(lambda match: f"{match.group(1)}=<redacted>", text)
    return text
def redact_report_text(text: str, root: Path | None = None) -> str:
    """Redact paths and secrets in installer reports. ``redact`` is the contract."""
    return redact(text, root=root)


def _ce_ui_is_link(p: Path) -> bool: return p.is_symlink() or bool(getattr(p, "is_junction", lambda: False)())
_CE_UI_MOD_CACHE: dict[tuple[str, str], object] = {}
def _load_sibling_runtime_mod(mod_name: str, filename: str):
    import importlib.util, stat as _s
    roots = [Path(s) for s in (globals().get("_CE_UI_SOURCE_ROOT"),) if isinstance(s, (str, Path))]
    if callable(cr := globals().get("checkout_root")):
        try: roots.append(Path(cr()))
        except Exception: pass
    here = Path(__file__).parent
    for base, path in ((here, here / filename), *((r, r / s / filename) for r in roots for s in ("harness/runtime", "runtime"))):
        try:
            if _ce_ui_is_link(base) or _ce_ui_is_link(path): continue
            rel = path.relative_to(base)
            if any(_ce_ui_is_link(base.joinpath(*rel.parts[:i])) for i in range(1, len(rel.parts) + 1)): continue
            st = path.lstat()
            if not _s.S_ISREG(st.st_mode): continue
            rb, rp = base.resolve(), path.resolve()
            if not rp.is_relative_to(rb): continue
            key = (mod_name, f"{rp}:{st.st_dev}:{st.st_ino}:{st.st_mtime_ns}:{st.st_size}")
            if key in _CE_UI_MOD_CACHE: return _CE_UI_MOD_CACHE[key]
            sp = importlib.util.spec_from_file_location(mod_name, rp)
            if sp is None or sp.loader is None: continue
            mod, prev = importlib.util.module_from_spec(sp), sys.modules.get(mod_name)
            sys.modules[mod_name] = mod
            try: sp.loader.exec_module(mod)
            except BaseException:
                if prev is None: sys.modules.pop(mod_name, None)
                else: sys.modules[mod_name] = prev
                raise
            finally:
                if prev is None: sys.modules.pop(mod_name, None)
                else: sys.modules[mod_name] = prev
            _CE_UI_MOD_CACHE[key] = mod; return mod
        except OSError: continue
    return None
def _load_hidpi_module():
    try: from runtime import ce_ui_hidpi as m; return m
    except Exception: return _load_sibling_runtime_mod("_ce_ui_hidpi_inline", "ce_ui_hidpi.py")
def load_hidpi_caps(*, environ: dict[str, str] | None = None, probe: bool = False):
    try: from runtime.ce_ui_ignition import detect_display_caps as fn
    except Exception:
        fn = getattr(_load_sibling_runtime_mod("_ce_ui_ignition_inline", "ce_ui_ignition.py"), "detect_display_caps", None)
        if not callable(fn): return None
    return fn(environ=environ, probe=probe)

CALIBER_GEOMETRY = "caliber-v1"
CALIBER_PALETTE = {"bg": "#FFFFFF", "titanium": "#526378", "navy": "#00335C", "garnet": "#C4162A"}
CALIBER_SYNC_BEGIN, CALIBER_SYNC_END = "\x1b[?2026h", "\x1b[?2026l"
_CALIBER_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAnUlEQVR42u3WsQ2AMAwEwJ+CIWjZhJqOJRiQvSBlBMn7cQyiSOSO8IeIjcDx8kIH/g7M61asdGkfxlRNQC09B0wDjvQLwA040u8AMeBILwI1A0p67ekUwwb4GbYC8XPAAbE1nYDYNs5PhdgzNoBpyes7IOwVESDmkDkQ0KYXwDTMzTZADGUnlNvEejAHUels0ELSjUluT+//RR0IWSfIVOxdc7fnIwAAAABJRU5ErkJggg=="
_CALIBER_QUAD_FG = {"t": "\x1b[38;2;82;99;120m", "n": "\x1b[38;2;0;51;92m", "g": CYBERNETIC_RED}
_CALIBER_QUAD_GRID = (
    ("                 ", "                 "),
    ("     ▄▄▄▄▖▄▖     ", "     tttttgg     "),
    ("   ▄█████▌██▙▖   ", "   tttttttgggg   "),
    ("   ██▌  ▄▖ ▀▀▘   ", "   ttt  gg ggg   "),
    ("   ▄▄▖ ███▌      ", "   nnn gggg      "),
    ("   ██▌  ▀▘ ▄▄▖   ", "   nnn  gg nnn   "),
    ("   ▀████████▛▘   ", "   nnnnnnnnnnn   "),
    ("     ▀▀▀▀▀▀▘     ", "     nnnnnnn     "),
    ("                 ", "                 "),
)


def _caliber_dark_bg(environ=None) -> bool:
    e = _environ(environ); t = (e.get("CHAOS_ENGINE_THEME") or "").strip().casefold()
    if t in {"light", "dark"}: return t == "dark"
    b = (e.get("COLORFGBG") or "").rsplit(";", 1)[-1].strip()
    return not (b.isascii() and b.isdigit() and (int(b) == 7 or 9 <= int(b) <= 15))
def detect_caliber_hidpi_tier(environ=None, *, tty: bool = False, probe: bool = False) -> int:
    env = _environ(environ)
    force_tty = env.get("CHAOS_ENGINE_FORCE_TTY") == "1" and env.get("CHAOS_ENGINE_QUIET") != "1" and env.get("CHAOS_ENGINE_JSON") != "1"
    eff_tty = True if force_tty else tty
    if not eff_tty or not terminal_color_enabled(tty=eff_tty, environ=env) or env.get("CI") or env.get("CHAOS_ENGINE_JSON") == "1" or env.get("CHAOS_ENGINE_QUIET") == "1": return 5
    if (caps := load_hidpi_caps(environ=env, probe=probe)) is not None: return int(caps.tier)
    tm, term, prog = bool(env.get("TMUX")), (env.get("TERM") or "").casefold(), (env.get("TERM_PROGRAM") or "").casefold()
    if not tm and (env.get("KITTY_WINDOW_ID") or "kitty" in term or prog == "ghostty"): return 1
    if not tm and prog in {"iterm.app", "wezterm"}: return 2
    if "sixel" in term or prog == "mlterm": return 3
    return 4 if _is_truecolor_env(env) else 5
def render_caliber_hidpi_emblem(*, tier: int = 4, environ=None, dark_bg: bool | None = None) -> list[str]:
    hidpi = _load_hidpi_module()
    if hidpi is not None:
        if tier == 1: return [hidpi.render_kitty()]
        if tier == 2: return [hidpi.render_iterm2()]
        if tier == 3: return [hidpi.render_sixel()]
        if tier == 4: return hidpi.render_quadrant24(environ=environ, dark_bg=dark_bg).splitlines()
    if tier == 1: return [f"\x1b_Ga=T,f=100,t=d,q=2,C=1,c=9,m=0;{_CALIBER_PNG_B64}\x1b\\"]
    if tier == 2: return [f"\x1b]1337;File=inline=1;width=9;size=214;preserveAspectRatio=1:{_CALIBER_PNG_B64}\x07"]
    if tier == 3: return ["\x1bP0;1;q#0;2;100;100;100#1;2;32;39;47#2;2;0;20;36#3;2;77;9;16#0!32~-#1!10~#2!12~#3!10~\x1b\\"]
    if tier == 4:
        bg = "" if (_caliber_dark_bg(environ) if dark_bg is None else dark_bg) else "\x1b[48;2;255;255;255m"
        return ["".join(f"{bg}{_CALIBER_QUAD_FG[m]}{g}\x1b[0m" if m in _CALIBER_QUAD_FG else (f"{bg}{g}\x1b[0m" if bg else g) for g, m in zip(gs, ms)) for gs, ms in _CALIBER_QUAD_GRID]
    return paint_mark_lines(BRAND_MARK_WIDE, level="none")
def caliber_osc94_progress(percent: int | None = None, *, enabled: bool = False) -> str:
    return "" if not enabled else ("\x1b]9;4;0\x07" if percent is None else f"\x1b]9;4;1;{max(0, min(100, int(percent)))}\x07")
def caliber_sync_wrap(frame: str, *, enabled: bool = False) -> str:
    return f"{CALIBER_SYNC_BEGIN}{frame}{CALIBER_SYNC_END}" if enabled else frame

