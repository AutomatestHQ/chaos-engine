"""Push, remote, delete, and secret policy for operation-boundary checks."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import re
import shlex
class _LazyPattern:
    """Compile this pattern on first use so other rule groups stay unbuilt."""
    __slots__ = ("_pattern", "_flags", "_compiled")
    def __init__(self, pattern, flags=0):
        self._pattern = pattern
        self._flags = flags
        self._compiled = None
    def _get(self):
        compiled = self._compiled
        if compiled is None:
            compiled = re.compile(self._pattern, self._flags)
            self._compiled = compiled
        return compiled
    def __getattr__(self, name):
        return getattr(self._get(), name)
import sys
import time
from pathlib import Path
from typing import Any
from .parser import (
    _ASSIGN,
    _BURIED_ASSIGN,
    _DELETE,
    _DELETE_CHECK_INVOCATION,
    _DELETE_CODE,
    _FORCE,
    _FORCE_WORD,
    _REMOTE_ADD,
    _UNSAFE_ARG,
    _command_basename,
    _command_words,
    _consume_heredoc,
    _escaped,
    _has_git_push,
    _heredoc_delimiter,
    _is_approve_invocation,
    _normalized,
    _raw_command_pieces,
    _shell_statements,
    _strip_heredoc_closer,
    _strip_unquoted_comment,
    _unquoted_code,
    strip_heredoc_bodies,
)
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[2])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
_FACADE = (Path(__file__).resolve().parents[1] / "operation_boundary.py").resolve()
def _load(path: Path, name: str) -> Any:
    resolved = path.resolve()
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:12]
    scoped = f"{name}_{digest}"
    cached = sys.modules.get(scoped)
    cached_file = getattr(cached, "__file__", None) if cached is not None else None
    if cached is not None and cached_file and Path(cached_file).resolve() == resolved:
        return cached
    try:
        module = _ce_load_module(scoped, resolved, cache=True)
    except Exception:
        sys.modules.pop(scoped, None)
        raise
    return module
def _rules() -> Any:
    return _load(_FACADE.with_name("delegation_cycle.py"), "ce_boundary_lessons")
def _pdca() -> Any:
    return _load(_FACADE.with_name("pdca_cap.py"), "ce_boundary_pdca")
def _self_modify() -> Any:
    return _load(_FACADE.with_name("self_modify.py"), "ce_boundary_self_modify")
def _approval_root(root: Path) -> Path:
    """Git toplevel, so a subdirectory tool call sees the recorded approval."""
    current = Path(root)
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return candidate
    return current
def _collapsed_force(command: str) -> bool:
    """True when one statement still contains a force push.
    An unquoted newline separates statements, but a continuation, quote,
    here-document, or substitution keeps the flag on the same push. A hash
    ends its own line. Only a one-line approval command is left out.
    """
    if "\n" not in (command or "") and "\r" not in (command or "") and _is_approve_invocation(command):
        return False
    segments = [p for p in _hparts(command or "") if _has_git_push(p)]
    return any(_FORCE.search(part) for part in segments)
_BORROWED_FORCE = re.compile(
    r"""(?:^|[\s="'`])(?:--force(?:-with-lease|-if-includes)?(?=$|[\s;|&)<>\\"'`=])|-[A-Za-z]*f[A-Za-z]*(?=$|[\s;|&)<>\\"'`])|\+\S+)"""
)
def _force_push_pieces(pieces: list[str]) -> bool:
    segments = [
        part for part in pieces if _has_git_push(part) and not _is_approve_invocation(part)
    ]
    borrowed = any(re.search(r"[`$]", part) for part in segments) and any(
        (_ASSIGN.match(part.strip()) is not None or _BURIED_ASSIGN.search(part) is not None)
        and (_FORCE.search(part) is not None or _BORROWED_FORCE.search(part) is not None)
        for part in pieces
    )
    return (
        any(_FORCE.search(part) for part in segments)
        or any(_FORCE_WORD.search(_unquoted_code(part)) for part in segments)
        or borrowed
    )
def _strip_leading_redirs(toks: list[str]) -> list[str]:
    i = 0
    while i < len(toks):
        t = toks[i]
        if re.fullmatch(r"\d*[<>]+|&>", t):
            i += 2; continue
        if re.match(r"^(?:\d*[<>]+|&>)\S", t):
            i += 1; continue
        break
    return toks[i:]
def _stage_runs_shell(stage: str) -> bool:
    norm = re.sub(
        r"([A-Za-z]:\\|\\\\)([^\s;|&\"']+)",
        lambda m: m.group(0).replace("\\", "/"),
        stage.strip(),
    )
    if not norm:
        return False
    try:
        toks = _strip_leading_redirs(shlex.split(norm, posix=True))
    except ValueError:
        return True
    head = _effective_heredoc_head(toks, 0)
    return bool(head) and _sh_head(head)
def _scan_backtick(tx: str, start: int) -> int | None:
    i, n = start + 1, len(tx)
    while i < n:
        if tx[i] == "`" and not _escaped(tx, i):
            return i + 1
        i += 1
    return None
def _scan_piped_heredocs(text: str, *, match_pipeline: bool = False, _depth: int = 0) -> tuple[bool, list[str]]:
    """Quote-aware heredoc collector; checks downstream shell stages when *match_pipeline*."""
    bodies: list[str] = []
    if _depth > 4:
        return match_pipeline, bodies
    n, i, q, cur_grp, s_idx = len(text), 0, "", 0, 0
    pd: list[tuple[str, bool, int, int]] = []
    heredocs: list[tuple[int, int, str]] = []
    stages: list[tuple[int, int, str]] = []
    buf: list[str] = []
    def flush() -> None:
        nonlocal s_idx
        if match_pipeline:
            stages.append((cur_grp, s_idx, "".join(buf))); buf.clear(); s_idx += 1
    def check() -> bool:
        nonlocal cur_grp, s_idx
        if not match_pipeline:
            return False
        if buf: flush()
        for h_grp, h_idx, body in heredocs:
            if any(_stage_runs_shell(st) for g, si, st in stages if g == h_grp and si > h_idx):
                if _force_push_pieces(_hparts(body)) or _piped_shell_force_push(body, _depth + 1):
                    return True
        heredocs.clear(); stages.clear(); cur_grp = 0; s_idx = 0
        return False
    def absorb_sub(span_inner: str, span_raw: str) -> bool:
        hit, inner = _scan_piped_heredocs(span_inner, match_pipeline=match_pipeline, _depth=_depth + 1)
        if hit and match_pipeline:
            return True
        if match_pipeline:
            heredocs.extend((cur_grp, s_idx, b) for b in inner)
            buf.append(span_raw)
        bodies.extend(inner)
        return False
    while i < n:
        c = text[i]
        if q:
            if q == '"' and text.startswith("$(", i) and not _escaped(text, i) and (end := _scan_cs(text, i + 2)) is not None:
                if absorb_sub(text[i + 2 : end - 1], text[i:end]): return True, bodies
                i = end; continue
            if q == '"' and c == "`" and not _escaped(text, i) and (end := _scan_backtick(text, i)) is not None:
                if absorb_sub(text[i + 1 : end - 1], text[i:end]): return True, bodies
                i = end; continue
            if match_pipeline: buf.append(c)
            if c == q and (q == "'" or not _escaped(text, i)): q = ""
            i += 1; continue
        if c == "\\" and i + 1 < n:
            step = 3 if text[i + 1] == "\r" and i + 2 < n and text[i + 2] == "\n" else 2
            if match_pipeline: buf.append(text[i : i + step])
            i += step; continue
        if c == "#" and (i == 0 or text[i - 1] in " \t\n\r;&|("):
            while i < n and text[i] not in "\n\r": i += 1
            continue
        if text.startswith("$(", i) and (end := _scan_cs(text, i + 2)) is not None:
            if absorb_sub(text[i + 2 : end - 1], text[i:end]): return True, bodies
            i = end; continue
        if c == "`" and (end := _scan_backtick(text, i)) is not None:
            if absorb_sub(text[i + 1 : end - 1], text[i:end]): return True, bodies
            i = end; continue
        if c in "'\"":
            q = c
            if match_pipeline: buf.append(c)
            i += 1; continue
        if text.startswith("<<", i) and not _is_arith_shift(text, i) and (found := _heredoc_delimiter(text, i)) is not None:
            pd.append((found[0], text.startswith("<<-", i), cur_grp, s_idx))
            if match_pipeline: buf.append(text[i : found[1]])
            i = found[1]; continue
        if pd and c in "\n\r":
            i += 1 + (c == "\r" and i + 1 < n and text[i + 1] == "\n")
            while pd:
                delim, strip_tabs, h_grp, h_idx = pd.pop(0)
                body_buf: list[str] = []
                i = _consume_heredoc(text, i, delim, body_buf, strip_tabs)
                body = _strip_heredoc_closer("".join(body_buf), delim)
                if match_pipeline:
                    heredocs.append((h_grp, h_idx, body))
                bodies.append(body)
            if check(): return True, bodies
            continue
        if match_pipeline:
            if text.startswith("|&", i): flush(); i += 2; continue
            if text.startswith("&&", i) or text.startswith("||", i):
                if pd: flush(); cur_grp += 1
                elif check(): return True, bodies
                i += 2; continue
            if c in ";\n\r" or (c == "&" and not (i > 0 and text[i - 1] in "<>") and not text.startswith("&>", i)):
                if pd and c in ";&": flush(); cur_grp += 1
                elif check(): return True, bodies
                i += 1 + (c == "\r" and i + 1 < n and text[i + 1] == "\n"); continue
            if c == "|": flush(); i += 1; continue
            buf.append(c)
        i += 1
    return check(), bodies
def _piped_shell_force_push(command: str, _depth: int = 0) -> bool:
    if _depth > 4 or not command or "push" not in command.casefold() or "|" not in command or "<<" not in command:
        return False
    return _scan_piped_heredocs(command, match_pipeline=True, _depth=_depth)[0]
def force_push_block(root: Path, command: str, *, attempt_token: str = "") -> str | None:
    text = _normalized(command)
    if (
        not _force_push_pieces(_hparts(command or ""))
        and not _collapsed_force(command)
        and not _piped_shell_force_push(command)
    ):
        return None
    path = _approval_root(root) / ".chaos-engine-state" / "force-push-approval.txt"
    recorded: list[str] = []
    if path.is_file():
        recorded = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if text in recorded:
        recorded.remove(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{line}\n" for line in recorded), encoding="utf-8")
        git_approved = path.parent / "force-push-git-approved.txt"
        git_approved.write_text(f"{int(time.time())}\n{text}\n{attempt_token}\n", encoding="utf-8")
        return None
    git_approved_path = path.parent / "force-push-git-approved.txt"
    if git_approved_path.is_file():
        try:
            lines = git_approved_path.read_text(encoding="utf-8").splitlines()
            ts = float(lines[0].strip())
            approved_cmd = lines[1].strip() if len(lines) > 1 else ""
            bridge_token = lines[2].strip() if len(lines) > 2 else ""
        except (OSError, json.JSONDecodeError, IndexError, ValueError):
            ts = -999.0
            approved_cmd = ""
            bridge_token = ""
        if 0 <= time.time() - ts <= 120 and approved_cmd == text:
            if not attempt_token or not bridge_token or attempt_token == bridge_token:
                return None
    return "force-push-without-approval"
def force_push_hint(command: str) -> str:
    """User-facing approval step. The denial token itself stays exact."""
    text = _normalized(command)
    lease = re.search(r"--force-with-lease=\S+:[0-9a-fA-F]{7,}", text) is not None
    form = "--force-with-lease=<ref>:<sha>" if lease else "bare --force"
    return (
        f"{form}. Ask the user to run `python3 .chaos-engine/tool.py force-push-approve -- {text}`"
    )
def _shell_tokens(text: str) -> list[str]:
    """Split one statement on whitespace. An empty quoted argument stays empty."""
    tokens: list[str] = []
    buf: list[str] = []
    quote = ""
    started = False
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            else:
                buf.append(char)
            continue
        if char in {"'", '"'}:
            quote = char
            started = True
            continue
        if char.isspace():
            if started:
                tokens.append("".join(buf))
                buf = []
                started = False
            continue
        buf.append(char)
        started = True
    if started:
        tokens.append("".join(buf))
    return tokens
def _checked_out_branch(root: Path) -> str | None:
    """Local branch name. Detached HEAD and a missing checkout are unknown."""
    result = _git(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    if result is None or result.returncode != 0:
        return None
    name = (result.stdout or "").strip()
    if not name or name == "HEAD":
        return None
    return name
def _head_commit_sha(root: Path) -> str | None:
    """SHA of the current HEAD commit."""
    result = _git(root, ["rev-parse", "--verify", "--quiet", "HEAD"])
    if result is None or result.returncode != 0:
        return None
    sha = (result.stdout or "").strip()
    return sha if sha else None
def _ref_commit_sha(root: Path, ref: str) -> str | None:
    """SHA of a given ref."""
    result = _git(root, ["rev-parse", "--verify", "--quiet", ref])
    if result is None or result.returncode != 0:
        return None
    sha = (result.stdout or "").strip()
    return sha if sha else None
def _is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    """True when *ancestor* is an ancestor of *descendant*."""
    result = _git(root, ["merge-base", "--is-ancestor", ancestor, descendant])
    return bool(result is not None and result.returncode == 0)
def _detached_feature_fast_forward(base: Path, name: str) -> bool:
    """Whether a detached-HEAD push to *name* is a fast-forward or new branch."""
    if not name or name in {"main", "master"}:
        return False
    head_sha = _head_commit_sha(base)
    if head_sha is None:
        return False
    target_sha = (
        _ref_commit_sha(base, f"refs/remotes/origin/{name}")
        or _ref_commit_sha(base, f"refs/heads/{name}")
    )
    if target_sha is None:
        return True
    return _is_ancestor(base, target_sha, head_sha)
def _absolute_git_path(cwd: Path, text: str) -> Path | None:
    """rev-parse prints a cwd-relative path when the repo root is cwd."""
    path = Path(text)
    if not path.is_absolute():
        path = Path(cwd) / path
    try:
        return path.resolve()
    except OSError:
        return None
def _git_dir_and_common(cwd: Path) -> tuple[Path, Path] | None:
    result = _git(cwd, ["rev-parse", "--git-dir", "--git-common-dir"])
    if result is None or result.returncode != 0:
        return None
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    if len(lines) != 2:
        return None
    git_dir = _absolute_git_path(cwd, lines[0])
    common = _absolute_git_path(cwd, lines[1])
    if git_dir is None or common is None:
        return None
    return git_dir, common
def _linked_worktree_checkout(root: Path) -> Path | None:
    """Process cwd when it is a linked worktree of root, not root itself."""
    try:
        cwd = Path.cwd()
        if not cwd.is_dir():
            return None
    except OSError:
        return None
    root_dirs = _git_dir_and_common(root)
    other = _git_dir_and_common(cwd)
    if root_dirs is None or other is None:
        return None
    other_git, other_common = other
    if other_common != root_dirs[1] or other_git == other_common:
        return None
    return cwd
_DIRECTORY_COMMANDS = frozenset({"cd", "set-location", "push-location"})
def _dynamic_path(text: str) -> bool:
    return (not text) or any(char in text for char in "$`*?~()<>")
def _directory_operand(statement: str) -> str | None:
    """Literal path, or empty when a directory change is not one literal path.
    None means the statement is not a cd, Set-Location, or Push-Location.
    """
    tokens = _shell_tokens(_strip_unquoted_comment(statement).strip())
    if not tokens or tokens[0].lower() not in _DIRECTORY_COMMANDS:
        return None
    if len(tokens) != 2 or _dynamic_path(tokens[1]):
        return ""
    return tokens[1]
def _leading_directory(pieces: list[str], root: Path) -> Path | None:
    """Directory selected before the first HEAD push.
    None means no directory statement precedes that push, so the caller keeps
    the process-cwd fallback. One literal cd, Set-Location, or Push-Location
    returns that path. A second or dynamic change returns the hook root.
    Statements after the first HEAD push do not count.
    """
    found: list[str] = []
    for piece in pieces:
        _workdir, destinations = _head_push_pairs(piece, root)
        if destinations:
            break
        operand = _directory_operand(piece)
        if operand is None:
            continue
        found.append(operand)
    if not found:
        return None
    if len(found) == 1 and found[0]:
        path = Path(found[0])
        return path if path.is_absolute() else Path(root) / path
    return Path(root)
def _head_push_pairs(statement: str, root: Path) -> tuple[str | None, list[str | None]]:
    """
    Return the directory flag path and destinations whose source is HEAD.
    None in the destination list means a push of HEAD with no colon.
    A source that is not the token HEAD is ignored. A later relative
    directory flag is relative to the earlier one. An empty one keeps it.
    An unquoted comment is not a push, so it cannot end the prefix scan.
    """
    tokens = _shell_tokens(_strip_unquoted_comment(statement))
    workdir: Path | None = None
    directory_flag = "-" + "C"
    def remember(argument: str) -> None:
        nonlocal workdir
        if argument == "":
            return
        candidate = Path(argument)
        if candidate.is_absolute():
            workdir = candidate
            return
        base = workdir if workdir is not None else Path(root)
        workdir = base / candidate
    index = 0
    while index < len(tokens) and tokens[index] != "git":
        index += 1
    if index >= len(tokens):
        return None, []
    index += 1
    while index < len(tokens) and tokens[index] != "push":
        token = tokens[index]
        if token == directory_flag and index + 1 < len(tokens):
            remember(tokens[index + 1])
            index += 2
            continue
        if token.startswith(directory_flag) and len(token) > len(directory_flag):
            remember(token[len(directory_flag) :])
            index += 1
            continue
        index += 1
    if index >= len(tokens):
        return None if workdir is None else str(workdir), []
    destinations: list[str | None] = []
    for token in tokens[index + 1 :]:
        if token.startswith("-"):
            continue
        bare = token[1:] if token.startswith("+") else token
        if bare == "HEAD":
            destinations.append(None)
        elif bare.startswith("HEAD:"):
            destinations.append(bare.split(":", 1)[1])
    return None if workdir is None else str(workdir), destinations
def head_destination_block(root: Path, command: str) -> str | None:
    """
    Refuse a HEAD push whose destination branch is not the checked-out branch.
    An explicit commit or branch name is not the token HEAD, so it stays
    allowed. HEAD with no destination names the checked-out branch.
    Options between git and push, including a directory flag, still count.
    One literal cd, Set-Location, or Push-Location before the first HEAD
    push selects that directory. A second or dynamic directory change before
    that push keeps the hook root. Statements after that push do not count.
    With neither a directory flag nor that prefix, a process cwd that is a
    linked worktree of the hook root is the checkout. Any other cwd keeps
    the hook root. Force-push stays a separate block. This read is local
    rev-parse only.
    """
    root_path = Path(root)
    pieces = [part for raw in _raw_command_pieces(command or "") for part in _shell_statements(raw)]
    prefixed = _leading_directory(pieces, root_path)
    for part in pieces:
        if _is_approve_invocation(part):
            continue
        workdir, destinations = _head_push_pairs(part, root_path)
        if not destinations:
            continue
        base = root_path
        if workdir:
            candidate = Path(workdir)
            base = candidate if candidate.is_absolute() else (root_path / candidate)
        elif prefixed is not None:
            base = prefixed
        else:
            linked = _linked_worktree_checkout(base)
            if linked is not None:
                base = linked
        branch = _checked_out_branch(base)
        for destination in destinations:
            if destination is None:
                continue
            name = destination.removeprefix("refs/heads/")
            if branch is not None and name != branch:
                return "head-destination-mismatch"
            if branch is None and not _detached_feature_fast_forward(base, name):
                return "head-destination-mismatch"
    return None
def private_remote_block(root: Path, command: str) -> str | None:
    if not _REMOTE_ADD.search(command or ""):
        return None
    marker = Path(root) / ".chaos-engine-state" / "private-working-copy"
    if marker.is_file():
        return "remote-on-private-copy"
    return None
_SAFE_FD_DUP = re.compile(r"(?:^|\s)\d*[<>]&(?:\d+|-)(?=\s|$)")
def _strip_safe_fd_dups(span: str) -> str:
    return _SAFE_FD_DUP.sub(" ", span)
def _exemption_is_unsafe(text: str) -> bool:
    """True when a delete-check exemption still carries shell syntax.
    Single-quoted spans are payload, and ``'`` always ends one. Double-quoted
    spans end only when ``_escaped`` is false, and are unsafe only when they
    contain ``$`` or a backtick. After the quote ends, unquoted text uses
    ``_UNSAFE_ARG`` (excluding benign FD duplications such as ``2>&1``).
    """
    quote = ""
    start = 0
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote and (quote == "'" or not _escaped(text, index)):
                if quote == '"' and ("$" in text[start:index] or "`" in text[start:index]):
                    return True
                quote = ""
                start = index + 1
            index += 1
            continue
        if char in {"'", '"'}:
            if _UNSAFE_ARG.search(_strip_safe_fd_dups(text[start:index])) is not None:
                return True
            quote = char
            index += 1
            start = index
            continue
        index += 1
    if quote == "'":
        return False
    if quote == '"':
        return "$" in text[start:] or "`" in text[start:]
    return _UNSAFE_ARG.search(_strip_safe_fd_dups(text[start:])) is not None
_NON_DELETE_CLI_HEADS = frozenset({"gh", "git"})
_TEXT_VALUE_FLAGS = frozenset(
    {
        "--title",
        "-t",
        "--body",
        "-b",
        "--message",
        "-m",
        "--notes",
        "--subject",
        "--summary",
        "--description",
    }
)
def _strip_non_delete_text_flags(statement: str) -> str:
    """Drop literal --title/--body/--message text values on non-delete CLIs."""
    try:
        import shlex
        tokens = shlex.split(statement, posix=True)
    except ValueError:
        return statement
    idx = 0
    while idx < len(tokens) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tokens[idx]):
        idx += 1
    if idx >= len(tokens):
        return statement
    head = Path(tokens[idx]).name.casefold()
    if head not in _NON_DELETE_CLI_HEADS:
        return statement
    if head == "git":
        sub = tokens[idx + 1].casefold() if idx + 1 < len(tokens) else ""
        if sub not in {"commit", "tag", "notes"}:
            return statement
    kept: list[str] = list(tokens[: idx + 1])
    pos = idx + 1
    while pos < len(tokens):
        tok = tokens[pos]
        if tok in _TEXT_VALUE_FLAGS and pos + 1 < len(tokens):
            val = tokens[pos + 1]
            if "$(" not in val and "`" not in val and "${" not in val:
                kept.append(tok)
                pos += 2
                continue
        elif "=" in tok:
            flag, val = tok.split("=", 1)
            if flag in _TEXT_VALUE_FLAGS and "$(" not in val and "`" not in val and "${" not in val:
                kept.append(flag)
                pos += 1
                continue
        kept.append(tok)
        pos += 1
    return " ".join(kept)
_HEREDOC_SHELL_HEADS = frozenset(
    {
        "sh", "bash", "zsh", "dash", "ksh", "ash", "fish", "eval", "source", ".",
        "pwsh", "powershell", "cmd", "node", "ruby", "perl", "php", "osascript",
        "lua", "deno", "bun", "tsx", "tclsh", "expect", "julia", "rscript", "make",
        "sh.exe", "bash.exe", "zsh.exe", "dash.exe", "ksh.exe", "ash.exe", "fish.exe",
        "pwsh.exe", "powershell.exe", "cmd.exe", "node.exe", "ruby.exe", "perl.exe", "php.exe",
    }
)
_HEREDOC_WRAPPERS = frozenset({
    "env", "command", "builtin", "busybox", "nohup", "nice", "timeout", "sudo",
    "time", "exec", "setsid", "stdbuf", "ionice", "doas", "flock", "xargs",
})
_WRAPPER_VAL_FLAGS = {
    "env": frozenset({"-u", "--unset", "-c", "--chdir", "-s", "--split-string", "-a"}),
    "timeout": frozenset({"-k", "--kill-after", "-s", "--signal"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "sudo": frozenset({
        "-u", "--user", "-g", "--group", "-c", "-d", "--chdir", "-h", "--host",
        "-p", "--prompt", "-r", "--role", "-t", "--type",
        "--chroot", "--close-from", "--command-timeout", "--other-user",
    }),
    "doas": frozenset({"-u", "-c"}),
    "time": frozenset({"-o", "-f", "--format", "--output"}),
    "exec": frozenset({"-a"}),
    "stdbuf": frozenset({"-o", "-e", "-i", "--output", "--error", "--input"}),
    "ionice": frozenset({"-n", "-p", "-c", "--class", "--classdata", "--pid", "--pgid", "--uid"}),
    "flock": frozenset({"-w", "--timeout", "--wait", "-E", "--conflict-exit-code", "-c", "--command"}),
    "xargs": frozenset({"-I", "-a", "-n", "-P", "-d", "-E", "-L", "-s", "--arg-file", "--delimiter", "--max-lines", "--max-args", "--max-procs", "--max-chars", "--process-slot-var"}),
}
_SCRIPT_EXTS = (
    ".sh", ".bash", ".zsh", ".ksh", ".dash", ".ash", ".fish",
    ".py", ".pyw", ".ps1", ".bat", ".cmd", ".vbs",
    ".rb", ".pl", ".php", ".lua", ".js", ".ts", ".mjs", ".cjs",
)
def _strip_opener_token(tok: str) -> str:
    return tok.lstrip("({").rstrip(")}").partition("<<")[0]
def _effective_heredoc_head(tokens: list[str], start: int, _depth: int = 0) -> str:
    if _depth > 8:
        return "sh"
    idx = start
    while idx < len(tokens):
        tok = _strip_opener_token(tokens[idx])
        if not tok or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tok):
            idx += 1
            continue
        base = _command_basename(tok).casefold()
        if base in _HEREDOC_WRAPPERS:
            idx += 1
            val_flags = _WRAPPER_VAL_FLAGS.get(base, frozenset())
            while idx < len(tokens):
                opt = _strip_opener_token(tokens[idx])
                if not opt:
                    idx += 1
                    continue
                if opt == "--":
                    idx += 1
                    break
                if opt.startswith("-"):
                    if base == "env" and opt in {"-S", "--split-string"} and idx + 1 < len(tokens):
                        try:
                            split_toks = shlex.split(tokens[idx + 1], posix=True)
                        except ValueError:
                            return "sh"
                        return _effective_heredoc_head(split_toks + tokens[idx + 2 :], 0, _depth + 1)
                    if base == "env" and (opt.startswith("--split-string=") or (opt.startswith("-S") and len(opt) > 2)):
                        raw_s = opt.partition("=")[2] if opt.startswith("--") else opt[2:]
                        try:
                            split_toks = shlex.split(raw_s, posix=True)
                        except ValueError:
                            return "sh"
                        return _effective_heredoc_head(split_toks + tokens[idx + 1 :], 0, _depth + 1)
                    if base == "flock" and ((opt in {"-c", "--command"} and idx + 1 < len(tokens)) or (opt.startswith("-c") and len(opt) > 2) or opt.startswith("--command=")):
                        return "sh"
                    is_val = (opt.casefold() in val_flags) if opt.startswith("--") else (opt in val_flags)
                    idx += 2 if is_val else 1
                    continue
                if base in {"env", "sudo"} and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", opt):
                    idx += 1
                    continue
                if base == "flock":
                    idx += 1
                    break
                if base == "timeout" and re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", opt, re.IGNORECASE):
                    idx += 1
                    continue
                break
            continue
        return base
    return ""
def _sh_head(h: str) -> bool:
    folded = (h or "").casefold()
    return not folded or folded in _HEREDOC_SHELL_HEADS or folded in {"py", "py.exe"} or folded.startswith("python")
def _sp(ts, ops):
    out, cur = [], []
    for t in ts:
        if t in ops:
            if cur:
                out.append(cur)
                cur = []
        else:
            cur.append(t)
    return out + ([cur] if cur else [])
def _hparts(cmd: str) -> list[str]:
    return [
        p
        for r in (_raw_command_pieces(cmd) or [cmd])
        for c in (strip_non_shell_heredocs(r),)
        for p in (_shell_statements(c) or [c])
    ]
def _is_shell_heredoc(s):
    op = s.split("\n", 1)[0].split("\r", 1)[0]
    try:
        import shlex
        lx = shlex.shlex(op, posix=True, punctuation_chars=";&|<>")
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        return True
    for pp in _sp(toks, {";", "&&", "||", "&"}):
        if not any(t.startswith("<<") and not t.startswith("<<<") for t in pp):
            continue
        for st in _sp(pp, {"|", "|&"}):
            h = _effective_heredoc_head(st, 0)
            if _sh_head(h):
                return True
            for i, t in enumerate(st):
                p = st[i - 1] if i else ""
                is_redir = p.endswith(">") or p == ">|" or p.endswith(">|")
                c = (
                    t if is_redir and not t.startswith(">")
                    else t[3:] if h == "dd" and t.casefold().startswith("of=")
                    else t if h == "tee" and not t.startswith("-")
                    else ""
                )
                if c and c.casefold().endswith(_SCRIPT_EXTS):
                    return True
    return False
def _is_arith_shift(tx: str, pos: int) -> bool:
    prefix = tx[:pos]
    line_start = max(prefix.rfind("\n"), prefix.rfind("\r")) + 1
    seg = prefix[line_start:]
    open_pos = seg.rfind("$((")
    return open_pos >= 0 and "))" not in seg[open_pos + 3 :]
def _scan_cs(tx, st):
    i, n, d, q, ticks, pd = st, len(tx), 1, "", False, []
    while i < n and d:
        c = tx[i]
        if ticks:
            if c == "`" and not _escaped(tx, i):
                ticks = False
            i += 1
        elif q:
            if c == q and (q == "'" or not _escaped(tx, i)):
                q = ""
            i += 1
        elif c == "`":
            ticks = True
            i += 1
        elif c in "'\"":
            q = c
            i += 1
        elif c == "\\" and i + 1 < n:
            i += 2
        elif c == "#" and (i == st or tx[i - 1] in " \t\n\r;&|("):
            while i < n and tx[i] not in "\n\r":
                i += 1
        elif tx.startswith("<<", i) and not _is_arith_shift(tx, i) and (f := _heredoc_delimiter(tx, i)) is not None:
            pd.append((f[0], tx.startswith("<<-", i)))
            i = f[1]
        elif pd and c in "\n\r":
            i += 1 + (c == "\r" and i + 1 < n and tx[i + 1] == "\n")
            while pd:
                dl, s = pd.pop(0)
                i = _consume_heredoc(tx, i, dl, [], s)
        else:
            d += (c == "(") - (c == ")")
            i += 1
    return i if d == 0 else None
def _outer_sh(p: str) -> bool:
    stmts = _shell_statements(p)
    last = stmts[-1] if stmts else p
    words = _command_words(last)
    return not words or _sh_head(_effective_heredoc_head(words, 0))
def _strip_dq_cmdsub(tx, kw):
    if "$(" not in tx or "<<" not in tx: return tx
    out, i, n, q, dq = [], 0, len(tx), "", 0
    while i < n:
        c = tx[i]
        if q != "'" and c == "\\" and i + 1 < n: out.append(tx[i:i + 2]); i += 2; continue
        if q == '"' and tx.startswith("$(", i) and not _outer_sh("".join(out[:dq])) and (e := _scan_cs(tx, i + 2)) is not None:
            tail = tx[e:]
            close_q = tail.find('"')
            after = tail[close_q + 1 :] if close_q >= 0 else ""
            if any(tok in after for tok in ("|", ">", ";", "&&", "||", "`", "$(")):
                out.append(c)
                i += 1
                continue
            inn = tx[i + 2:e - 1]
            out.append("$(" + "\n".join(strip_non_shell_heredocs(p, keep_unquoted_substitutions=kw) for p in (_raw_command_pieces(inn) or [inn])) + ")")
            i = e; continue
        if not q and c in "'\"": q = c; dq = len(out) if c == '"' else dq
        elif c == q: q = ""
        out.append(c); i += 1
    return "".join(out)
def strip_non_shell_heredocs(statement: str, *, keep_unquoted_substitutions: bool = True) -> str:
    """Strip heredoc bodies attached to non-shell CLIs while preserving shell heredocs."""
    if "<<" not in statement or ("\n" not in statement and "\r" not in statement):
        return statement
    c = _strip_dq_cmdsub(statement, keep_unquoted_substitutions)
    return c if _is_shell_heredoc(c) else strip_heredoc_bodies(c, keep_unquoted_substitutions=keep_unquoted_substitutions)
def relayed_delete_block(command: str) -> str | None:
    """A delete code inside the agent command was relayed, not typed by the human.
    A command with neither delete nor cleanup skips this group's patterns.
    ``tool.py delete-check`` after an owner paste is the check tool, not a
    relay. ``cleanup --delete-code`` and other non-check statements stay
    refused. A check prefix with substitutions, process-subs, or a
    lookalike basename is not an exemption (#7991). A ``#`` comment ends
    on its line, so a later line in the same group stays visible.
    """
    text = command or ""
    folded = text.casefold()
    if "delete" not in folded and "cleanup" not in folded:
        return None
    for statement in _hparts(text):
        stripped = _strip_unquoted_comment(statement)
        if _DELETE_CHECK_INVOCATION.search(stripped) and not _exemption_is_unsafe(stripped):
            continue
        candidate = _strip_non_delete_text_flags(stripped)
        if _DELETE.search(candidate) and _DELETE_CODE.search(candidate):
            return "relayed-delete-code"
    return None
def relayed_delete_hint(command: str) -> str:
    """Explain why a delete-check statement lost its exemption (shape-based check, #1308)."""
    for statement in _hparts(command or ""):
        stripped = _strip_unquoted_comment(statement)
        if _DELETE_CHECK_INVOCATION.search(stripped) and not _exemption_is_unsafe(stripped):
            continue
        candidate = _strip_non_delete_text_flags(stripped)
        if not (_DELETE.search(candidate) and _DELETE_CODE.search(candidate)):
            continue
        if not re.search(r"\b(?:tool\.py|chaos[-_]?engine(?:-harness)?)\s+delete-check\b", stripped, re.I):
            return "only `tool.py delete-check --code <code> --command 'rm -rf -- <paths>'` may spend an owner code"
        if not _DELETE_CHECK_INVOCATION.search(stripped):
            return "delete-check exemption lost: invocation must lead its statement (no if/then or wrapper prefix like `env FOO=1`; bare `FOO=1` is allowed; pipeline stages are checked per statement); use bare `python3 harness/tool.py delete-check --code <code> --command 'rm -rf -- <literal paths>'`"
        if _exemption_is_unsafe(stripped):
            return "delete-check exemption lost: substitution, variable, or unsafe shell metacharacter in statement; pass literal paths directly"
    return "use bare `python3 harness/tool.py delete-check --code <code> --command 'rm -rf -- <literal paths>'`"
_CREDENTIAL_HELPER_CMD = _LazyPattern(
    r"\bgit\b[^\n;|&]*\bcredential\s+fill\b"
    r"|'git'\s*,\s*'credential'\s*,\s*'fill'"
    r'|"git"\s*,\s*"credential"\s*,\s*"fill"',
    re.I,
)
_PRINTS_OR_LOGS = _LazyPattern(
    r"\b(?:print|echo|printf|console\.log|logging\.\w+|sys\.std(?:out|err)\.write)\b[^\n;]*(?:password|token|cred|secret|pass\b)"
    r"|\b(?:print|echo|printf|console\.log|logging\.\w+|sys\.std(?:out|err)\.write)\b"
    r"|--password[=\s]",
    re.I,
)
def _is_credential_helper_command(command: str) -> bool:
    """True when *command* invokes ``git credential fill``."""
    return bool(_CREDENTIAL_HELPER_CMD.search(command or ""))
def _prints_or_logs_secret(command: str) -> bool:
    """True when *command* prints / logs / echoes a credential or passes it on argv."""
    return bool(_PRINTS_OR_LOGS.search(command or ""))
_OPTIONAL_CHAIN_RE = _LazyPattern(r"\?\.")
_NULLISH_COALESCE_RE = _LazyPattern(r"\?\?")
_BENIGN_DOM_CALL_RE = _LazyPattern(
    r"""\b(querySelector(?:All)?|getElementById|getElementsBy(?:ClassName|TagName)|getAttribute|closest)\s*\(\s*('[^'\n]{1,96}'|"[^"\n]{1,96}")\s*\)"""
)
_SHA256_LINE_RE = _LazyPattern(
    r"""(?i)["']?[A-Za-z0-9_.-]*(?:sha256|sha-256|sha_256|digest|checksum|hash|integrity)["']?\s*[:=]\s*["']?[0-9a-f]{64}["']?"""
)
_HEADER_TOKEN_VAR_RE = _LazyPattern(
    r"""^\s*['"][A-Za-z0-9_-]*[Tt]oken['"]\s*:\s*[A-Za-z_][A-Za-z0-9_.]*(?:\s*\([^)]*\))?\s*[,}]?\s*$"""
)
_CODE_DECL_EXEMPT_RE = _LazyPattern(
    r"""^\s*(?:(?:private|public|protected)\s+)?(?:static\s+final\s+)?(?:Set<[^>]+>|List<[^>]+>|Pattern)\s+[A-Z0-9_]+\s*=\s*(?:Set\.of|List\.of|Pattern\.compile)\("""
)
_SECRET_ASSIGN_REDACT_RE = _LazyPattern(
    r"\b(password|token|secret|api_?key|access_?key|client_?secret|credential)\b([ \t]*(?::=|:(?!:)|=(?![=>]))[ \t]*)(.+)$",
    re.I,
)
_RAW_TOKEN_REDACT_RE = _LazyPattern(
    r"\b(?:ghp_[A-Za-z0-9]{8,}|github_pat_[A-Za-z0-9_]{8,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{8,}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})\b"
)
def _strip_benign_dom_call(match: re.Match[str]) -> str:
    method = match.group(1)
    arg = match.group(2)[1:-1]
    low = arg.casefold()
    if any(word in low for word in ("letmein", "supersecret", "password=")) or _RAW_TOKEN_REDACT_RE.search(arg):
        return match.group(0)
    if re.search(r"[0-9]", arg) and len(arg) >= 16 and not re.search(r"[\[\]=]", arg):
        return match.group(0)
    return f"{method}()"
def _normalize_secret_scan_line(line: str) -> str:
    text = line or ""
    if _SHA256_LINE_RE.search(text) or _HEADER_TOKEN_VAR_RE.match(text) or _CODE_DECL_EXEMPT_RE.match(text):
        return ""
    text = _OPTIONAL_CHAIN_RE.sub(".", text)
    text = _NULLISH_COALESCE_RE.sub("||", text)
    text = _BENIGN_DOM_CALL_RE.sub(_strip_benign_dom_call, text)
    return text
def _redact_secret_line(line: str) -> str:
    cleaned = " ".join((line or "").strip().split())
    cleaned = _RAW_TOKEN_REDACT_RE.sub("<redacted-token>", cleaned)
    m = _SECRET_ASSIGN_REDACT_RE.search(cleaned)
    if m:
        prefix = cleaned[: m.start(3)].strip()
        if len(prefix) > 48:
            prefix = "..." + prefix[-45:]
        val_len = len(m.group(3).strip())
        return f"{prefix} <redacted:{val_len} chars>"
    if len(cleaned) > 64:
        return cleaned[:61] + "..."
    return cleaned
def secret_failures(text: str, *, kind: str = "output") -> list[str]:
    lines = [_normalize_secret_scan_line(line) for line in (text or "").splitlines()]
    normalized = "\n".join(line for line in lines if line)
    if not normalized:
        return []
    result = _rules().evaluate_secrets_text(normalized, kind=kind)
    return list(result.get("hits") or [])
_STAGE = _LazyPattern(r"\b(?:pytest|unittest)\b|\bmvn\b[^\n]*\btest\b|\bnpm\b[^\n]*\btest\b")
_STAGE_FLAG = _LazyPattern(r"--stage(?:=|\s+)([A-Za-z0-9_.-]+)")
_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_REMOTE_BRANCH_FALLBACKS = ("main", "master")
def stage_of_command(command: str) -> str | None:
    flagged = _STAGE_FLAG.search(command or "")
    if flagged:
        return flagged.group(1)
    if _STAGE.search(command or ""):
        return "test"
    return None
def _pdca_dir(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "repeat-failure-pdca"
def _replay_events(path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            continue
        name = str(item.get("stage") or "").strip()
        if not name:
            continue
        counts[name] = counts.get(name, 0) + 1 if item.get("failed") is True else 0
    return counts
def record_stage_event(root: Path, stage: str, *, failed: bool) -> str | None:
    """Append one observed failure or reset. The events file is the source of truth."""
    folder = _pdca_dir(root)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        events = folder / "events.jsonl"
        with events.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"stage": stage, "failed": bool(failed)}) + "\n")
        counts = _replay_events(events)
        (folder / "failures.json").write_text(json.dumps({"stages": counts}), encoding="utf-8")
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return "pdca-state-unavailable"
    return None
def observe_commands(root: Path, commands: list[str] | tuple[str, ...], *, failed: bool) -> str | None:
    """Persist a stage event for a command the host actually ran."""
    for command in commands:
        stage = stage_of_command(command)
        if not stage:
            continue
        problem = record_stage_event(root, stage, failed=failed)
        if problem:
            return problem
    return None
_B64_WS_RUN = _LazyPattern(r"[A-Za-z0-9+/=_-]+(?:[ \t\r\n\f\v]+[A-Za-z0-9+/=_-]+)*")
def _base64_whitespace_blobs(text: str) -> list[bytes]:
    """Collapse whitespace inside each base64 run of at least 16 alphabet chars.
    Contiguous runs are skipped; the direct form check already covers them.
    Whitespace is stripped only inside the matched run.
    """
    blobs: list[bytes] = []
    for match in _B64_WS_RUN.finditer(text):
        piece = match.group(0)
        if not any(char.isspace() for char in piece):
            continue
        compact = "".join(char for char in piece if not char.isspace())
        if len(compact) >= 16:
            blobs.append(compact.encode("ascii", errors="ignore"))
    return blobs
def _output_has_guarded_secret(guard: Any, encoded: bytes, values: set[bytes]) -> bool:
    """True when output holds a guarded value or a base64 / percent-encoded form.
    Forms come from ``secret_guard`` (raw, standard and URL-safe base64 with and
    without ``=``, ``quote`` and ``quote_plus``). ``%HH`` hex digits match in
    any case. ``unquote`` and ``unquote_plus`` each run up to two passes,
    stopping when a pass does not change the text. Each pass is checked against
    the raw values, so a double encoding (``c`` as ``%2563``, or
    ``quote(quote(...))``) is withheld and a third encoding is not. Maximal
    runs of the base64 alphabet plus whitespace whose non-whitespace length is
    at least 16 are collapsed inside that run only and checked against
    ``_secret_byte_forms``. Decoding uses ``guard.urllib.parse``. This module
    does not import ``base64`` or ``urllib.parse``.
    """
    forms: set[bytes] = set()
    raws: list[bytes] = []
    for value in values:
        if not value:
            continue
        raws.append(value)
        forms.update(guard._secret_byte_forms(value))
    ordered: list[bytes] = []
    if forms:
        ordered = sorted(forms, key=len, reverse=True)
        if guard._scrub_bytes(encoded, ordered) != encoded:
            return True
    if not raws:
        return False
    text = encoded.decode("utf-8", errors="ignore")
    parse = guard.urllib.parse
    ordered_raw = sorted(set(raws), key=len, reverse=True)
    def _percent_chain(decoder: Any) -> bool:
        current = text
        for _pass in range(2):
            decoded = decoder(current)
            if decoded == current:
                return False
            raw_decoded = decoded.encode("utf-8", errors="ignore")
            if guard._scrub_bytes(raw_decoded, ordered_raw) != raw_decoded:
                return True
            current = decoded
        return False
    if _percent_chain(parse.unquote) or _percent_chain(parse.unquote_plus):
        return True
    for blob in _base64_whitespace_blobs(text):
        if ordered and guard._scrub_bytes(blob, ordered) != blob:
            return True
    return False
def output_secret_block(result: object, root: Path | None = None) -> str | None:
    """Scan tool stdout/stderr/output. The command string is not this evidence."""
    if not isinstance(result, dict):
        return None
    text = "\n".join(str(result.get(key) or "") for key in ("stdout", "stderr", "output"))
    hits = secret_failures(text, kind="output") if text.strip() else []
    if root is not None and text.strip() and not hits:
        tree = _FACADE.parents[1]
        nested = tree / "runtime" / "secret_guard.py"
        guard = _load(nested if nested.is_file() else tree / "secret_guard.py", "ce_boundary_secret_guard")
        names = [part.strip() for part in str(guard.DEFAULT_GUARDED_FILES).split(",") if part.strip()]
        encoded = text.encode("utf-8", errors="ignore")
        if _output_has_guarded_secret(guard, encoded, guard.secret_values(Path(root), names)):
            hits.append("secret-in-output")
    if not hits:
        return None
    code = result.get("exit_code", result.get("exitCode", 0))
    return (
        f"{hits[0]}; output withheld; the command already finished with exit code {code}; "
        "to read secret-like IDs inside a script without echoing them, use "
        "`secret_guard.py --exec-with-secret KEY=ENV_VAR -- <cmd>` or `read_secret_key`"
    )
def _git(root: Path, args: list[str]):
    import subprocess  # nosec B404 - fixed git argv, no shell.
    try:
        return subprocess.run(  # nosec B603 B607 - git from PATH, argument list, no shell.
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
def _remote_candidates(root: Path) -> list[str] | None:
    head = _git(root, ["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"])
    if head is None:
        return None
    names: list[str] = []
    text = (head.stdout or "").strip()
    if head.returncode == 0 and text:
        names.append(text)
    names.append("origin/HEAD")
    names.extend(f"refs/remotes/origin/{name}" for name in _REMOTE_BRANCH_FALLBACKS)
    return names
def _remote_base(root: Path) -> str | None:
    """Merge base with the remote default branch. ``''`` means no such branch."""
    names = _remote_candidates(root)
    if names is None:
        return None
    for name in names:
        verified = _git(root, ["rev-parse", "--verify", "--quiet", name])
        if verified is None:
            return None
        if verified.returncode != 0 or not (verified.stdout or "").strip():
            continue
        merged = _git(root, ["merge-base", "HEAD", name])
        if merged is None or merged.returncode != 0 or not (merged.stdout or "").strip():
            return None
        return merged.stdout.strip()
    return ""
def _outgoing_base(root: Path) -> str | None:
    """Commit range being published. ``None`` means the range cannot be read."""
    upstream = _git(root, ["rev-parse", "--verify", "--quiet", "@{upstream}"])
    if upstream is not None and upstream.returncode == 0 and (upstream.stdout or "").strip():
        base = _git(root, ["merge-base", "HEAD", "@{upstream}"])
        if base is not None and base.returncode == 0 and (base.stdout or "").strip():
            return base.stdout.strip()
        return None
    remote = _remote_base(root)
    if remote is None:
        return None
    if remote:
        return remote
    inside = _git(root, ["rev-parse", "--is-inside-work-tree"])
    if inside is None or inside.returncode != 0:
        return ""
    count = _git(root, ["rev-list", "--count", "HEAD"])
    if count is None or count.returncode != 0:
        return None
    try:
        commits = int((count.stdout or "0").strip() or "0")
    except ValueError:
        return None
    if commits > 40:
        return None
    return _EMPTY_TREE
def _added_diff_text(patch: str) -> str:
    """Additions in one surviving patch. ``+++`` headers are not additions.
    A line a later commit removed is absent from the tip diff, so it is not kept.
    """
    added: list[str] = []
    for line in (patch or "").splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added.append(line[1:])
    return "\n".join(added)
_HUNK_NEW_START_RE = _LazyPattern(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
def _iter_diff_added_lines(patch: str) -> list[tuple[str, int, str]]:
    """Return ``(file_path, new_line_number, line_text)`` for every ``+`` line in *patch*."""
    current_file = ""
    line_no = 0
    rows: list[tuple[str, int, str]] = []
    for raw_line in (patch or "").splitlines():
        if raw_line.startswith("+++ "):
            target = raw_line[4:].strip()
            if target == "/dev/null":
                current_file = ""
            elif target.startswith("b/"):
                current_file = target[2:]
            else:
                current_file = target
            continue
        if raw_line.startswith("@@ "):
            m = _HUNK_NEW_START_RE.match(raw_line)
            if m:
                line_no = int(m.group(1))
            continue
        if raw_line.startswith("+"):
            rows.append((current_file or "<unknown>", max(1, line_no), raw_line[1:]))
            line_no += 1
            continue
        if not raw_line.startswith("-"):
            line_no += 1
    return rows
def committed_secret_diagnostics(root: Path) -> tuple[list[dict[str, object]], str]:
    """Scan outgoing tip + staged additions and return ``(diagnostics, error_code)``."""
    if not (Path(root) / ".git").exists():
        return [], ""
    base = _outgoing_base(Path(root))
    if base is None:
        return [], "outgoing-diff-unavailable"
    if not base:
        return [], ""
    exclude = [".", ":(exclude)tests", ":(exclude)tests/**"]
    head = _git(Path(root), ["diff", "--no-color", f"{base}..HEAD", "--", *exclude])
    staged = _git(Path(root), ["diff", "--cached", "--no-color", "--", *exclude])
    if head is None or staged is None or head.returncode != 0 or staged.returncode != 0:
        return [], "outgoing-diff-unavailable"
    diagnostics: list[dict[str, object]] = []
    for scope, patch in (("HEAD", head.stdout or ""), ("staged", staged.stdout or "")):
        for file_path, line_no, line_text in _iter_diff_added_lines(patch):
            hits = secret_failures(line_text, kind="commit")
            for hit in hits:
                diagnostics.append({
                    "rule": hit,
                    "file": file_path,
                    "line": line_no,
                    "scope": scope,
                    "hint": _redact_secret_line(line_text),
                })
    return diagnostics, ""
def committed_secret_failures(root: Path) -> list[str]:
    """Scan the surviving tip and the index. History that the tip dropped is not a secret."""
    diagnostics, error_code = committed_secret_diagnostics(root)
    if error_code:
        return [error_code]
    seen: list[str] = []
    for item in diagnostics:
        rule = str(item.get("rule") or "")
        if rule and rule not in seen:
            seen.append(rule)
    return seen
def format_committed_secret_blocks(root: Path) -> list[str]:
    """Rich pre-push/commit secret denials with ``file:line``, rule, and safe redacted hint."""
    diagnostics, error_code = committed_secret_diagnostics(root)
    if error_code:
        return [error_code]
    blocks: list[str] = []
    for item in diagnostics:
        blocks.append(
            f"{item['rule']} at {item['file']}:{item['line']} ({item['hint']}); "
            "run `tool.py pre-push --explain` for details"
        )
    return blocks
def pdca_push_failures(root: Path) -> list[str]:
    """A second consecutive observed failure blocks push until that stage's note exists."""
    folder = _pdca_dir(root)
    events = folder / "events.jsonl"
    summary = folder / "failures.json"
    if not folder.exists() and not events.exists() and not summary.exists():
        return []
    if events.exists():
        try:
            return _pdca_stage_hits(Path(root), _replay_events(events))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            return ["pdca-state-unavailable"]
    if summary.is_file():
        return _summary_stage_hits(Path(root), summary)
    return [] if folder.is_dir() else ["pdca-state-unavailable"]
def _summary_stage_hits(root: Path, summary: Path) -> list[str]:
    try:
        payload = json.loads(summary.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ["pdca-state-unavailable"]
    stages = payload.get("stages") if isinstance(payload, dict) else None
    if not isinstance(stages, dict):
        return ["pdca-state-unavailable"]
    return _pdca_stage_hits(root, stages)
def _pdca_stage_hits(root: Path, stages: dict[str, Any]) -> list[str]:
    notes = _pdca()
    hits: list[str] = []
    for stage, count in stages.items():
        try:
            consecutive = int(count)
        except (TypeError, ValueError):
            continue
        if consecutive < 2:
            continue
        note_path = root / ".chaos-engine-state" / "repeat-failure-pdca" / f"{stage}.json"
        note = None
        if note_path.is_file():
            try:
                loaded = json.loads(note_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                loaded = None
            note = loaded if isinstance(loaded, dict) else None
        if not notes.note_covers_stage(note, str(stage)):
            hits.append(f"push-without-rca:{stage}")
    return hits
def write_blocks(
    root: Path,
    tool_name: str,
    tool_input: object = None,
    commands: tuple[str, ...] = (),
) -> list[str]:
    """Return ChaosSkills immutability denials for direct writes or edits."""
    sm_path = _FACADE.with_name("self_modify.py")
    if not sm_path.is_file():
        return []
    sm = _self_modify()
    hit = sm.chaosskills_write_guard(tool_name, tool_input, commands, root=root)
    return [hit] if hit else []
def command_blocks(root: Path, command: str, *, attempt_token: str = "") -> list[str]:
    """Guards that read the command about to run and the files already on disk."""
    hits: list[str] = []
    for item in (
        force_push_block(root, command, attempt_token=attempt_token),
        head_destination_block(root, command),
        private_remote_block(root, command),
        relayed_delete_block(command),
    ):
        if item:
            hits.append(item)
    hits.extend(write_blocks(root, "Bash", {"command": command}, (command,)))
    hits.extend(secret_failures(command, kind="command"))
    if _is_credential_helper_command(command) and not _prints_or_logs_secret(command):
        hits = [h for h in hits if h != "password-in-command"]
    return hits
def _watcher_loop_failures(root: Path, changed: list[str]) -> list[str]:
    interesting = [
        relative
        for relative in changed
        if Path(relative.replace("\\", "/")).name == "watch_pr_checks.py"
    ]
    if not interesting:
        return []
    resolved_root = Path(root).resolve()
    candidates: list[Path] = []
    if len(_FACADE.parents) > 2:
        candidates.append(_FACADE.parents[2] / "scripts" / "agents" / "watch_pr_checks.py")
    candidates.extend(
        [
            resolved_root / "scripts" / "agents" / "watch_pr_checks.py",
            resolved_root / "scripts" / "ci" / "watch_pr_checks.py",
        ]
    )
    preflight = None
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            watcher = _load(candidate, "ce_boundary_watch")
        except Exception as error:
            return [f"watcher:checker-error:{type(error).__name__}"]
        fn = getattr(watcher, "preflight_unbounded_loops", None)
        if callable(fn):
            preflight = fn
            break
    if preflight is None:
        return []
    hits: list[str] = []
    for relative in interesting:
        normal = relative.replace("\\", "/").strip()
        if not normal or Path(normal).is_absolute():
            continue
        path = (resolved_root / normal).resolve()
        if not path.is_relative_to(resolved_root) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for item in preflight(text):
            hits.append(f"watcher:{item}")
    return hits
def disk_blocks(root: Path, changed: list[str] | None = None) -> list[str]:
    """Push-time evidence: PDCA events, outgoing blobs, bounded watcher loops."""
    hits = list(pdca_push_failures(root))
    hits.extend(format_committed_secret_blocks(root))
    hits.extend(_watcher_loop_failures(root, list(changed or [])))
    return hits
def explain_pre_push(root: Path, changed: list[str] | None = None) -> dict[str, object]:
    """Structured diagnostic for ``tool.py pre-push --explain`` / ``operation-boundary --explain``."""
    resolved = Path(root).resolve()
    pdca = list(pdca_push_failures(resolved))
    secret_diags, secret_err = committed_secret_diagnostics(resolved)
    secret_blocks = [secret_err] if secret_err else format_committed_secret_blocks(resolved)
    watchers = _watcher_loop_failures(resolved, list(changed or []))
    blocks = [*pdca, *secret_blocks, *watchers]
    return {
        "ok": not blocks,
        "root": str(resolved),
        "blocks": blocks,
        "pdca": pdca,
        "secrets": secret_diags,
        "secret_error": secret_err,
        "watchers": watchers,
    }
def explain_pre_push_cli(root: Path, tool: str, args: list[str]) -> int:
    """Format ``tool.py pre-push|operation-boundary --explain`` output."""
    report = explain_pre_push(root)
    if "--json" in args:
        print(json.dumps(report, sort_keys=True))
    else:
        status = "pass" if report.get("ok") else "fail"
        print(f"{tool}: {status} (root={report.get('root')})")
        for item in report.get("secrets") or ():
            print(f"  {item.get('rule')} {item.get('file')}:{item.get('line')} [{item.get('scope')}] {item.get('hint')}")
        for item in report.get("pdca") or ():
            print(f"  pdca: {item}")
        for item in report.get("watchers") or ():
            print(f"  watcher: {item}")
        if report.get("secret_error"):
            print(f"  error: {report.get('secret_error')}")
    return 0 if report.get("ok") else 1
