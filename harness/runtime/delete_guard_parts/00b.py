"""Fail-closed wrapper option parsing and shared shell option scanner (#1347)."""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

# (long_flags, long_values, short_flags, short_values) per wrapper in WRAPPERS.
_WRAPPER_SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...], frozenset[str], frozenset[str]]] = {
    "env": (
        (
            "--ignore-environment", "--null", "--debug", "--help", "--version",
            "--list-signal-handling", "--ignore-signal", "--block-signal", "--default-signal",
        ),
        ("--unset", "--chdir", "--split-string", "--argv0"),
        frozenset("i0v"),
        frozenset("uCSa"),
    ),
    "sudo": (
        (
            "--askpass", "--background", "--bell", "--edit", "--group-only", "--help", "--list",
            "--preserve-env", "--set-home", "--login", "--non-interactive",
            "--preserve-groups", "--reset-timestamp", "--remove-timestamp",
            "--shell", "--stdin", "--validate", "--version",
        ),
        (
            "--user", "--group", "--host", "--prompt", "--close-from", "--chdir",
            "--chroot", "--command-timeout", "--role", "--type", "--other-user",
        ),
        frozenset("AbBeEHiklKnPsSvV"),
        frozenset("ughpCDRTtrU"),
    ),
    "nice": (("--help", "--version"), ("--adjustment",), frozenset(), frozenset("n")),
    "timeout": (
        ("--preserve-status", "--foreground", "--verbose", "--help", "--version"),
        ("--signal", "--kill-after"),
        frozenset("v"),
        frozenset("sk"),
    ),
    "exec": ((), (), frozenset("cl"), frozenset("a")),
    "command": ((), (), frozenset("pvV"), frozenset()),
    "nohup": (("--help", "--version"), (), frozenset(), frozenset()),
    "builtin": ((), (), frozenset(), frozenset()),
    "setsid": (("--ctty", "--fork", "--wait", "--help", "--version"), (), frozenset("cfwVh"), frozenset()),
    "chrt": (
        (
            "--all-tasks", "--batch", "--deadline", "--fifo", "--idle", "--other",
            "--rr", "--reset-on-fork", "--max", "--pid", "--verbose", "--help", "--version",
        ),
        ("--sched-runtime", "--sched-deadline", "--sched-period"),
        frozenset("abdfiorRmpvVh"),
        frozenset("TPD"),
    ),
    "ionice": (
        ("--ignore", "--help", "--version"),
        ("--class", "--classdata", "--pid", "--pgid", "--uid"),
        frozenset("tVh"),
        frozenset("cnpPu"),
    ),
    "taskset": (
        ("--all-tasks", "--pid", "--cpu-list", "--help", "--version"),
        (),
        frozenset("apcVh"),
        frozenset(),
    ),
    "caffeinate": ((), (), frozenset("dimsu"), frozenset("tw")),
    "doas": ((), (), frozenset("Lns"), frozenset("aCu")),
    "chroot": ((), (), frozenset(), frozenset()),
}
_CHRT_PRIO_RE = re.compile(r"\A[0-9]+\Z")
_TASKSET_MASK_RE = re.compile(r"\A(?:0[xX][0-9a-fA-F]+|[0-9a-fA-F]+|[0-9]+(?:[-,:][0-9]+)*)\Z")
_SHELL_ARG_OPTIONS = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_TIMEOUT_SIMPLE_DUR_RE = re.compile(r"\A(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[smhd]?\Z")
_TIMEOUT_FAIL_DUR_RE = re.compile(r"\A(?:[+-]|inf|nan|0[xX])", re.IGNORECASE)
_NICE_NUMERIC_RE = re.compile(r"\A(?:[-+]|--)[0-9]+\Z")


def _split_env_s(s_val: str) -> list[str] | None:
    """Split simple GNU ``env -S`` payloads; fail closed on escapes, ``$``, ``#``, or mixed quotes."""
    if "$" in s_val or "\\" in s_val or any(ord(c) < 32 or ord(c) == 127 for c in s_val):
        return None
    in_sq = False
    in_dq = False
    for ch in s_val:
        if ch == "'":
            if in_dq:
                return None
            in_sq = not in_sq
        elif ch == '"':
            if not in_sq:
                in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq:
            return None
    if in_sq or in_dq:
        return None
    try:
        return shlex.split(s_val)
    except ValueError:
        return None


def _consume_wrapper_options(
    head: str,
    arguments: list[str],
    index: int,
    chdirs: list[str],
    split_depth: int,
) -> tuple[list[str], int, bool, int]:
    """Fail-closed wrapper option consumer; returns ``(args, next_idx, failed, split_depth)``."""
    if head == "chroot":
        return arguments, index, True, split_depth
    long_flags, long_values, short_flags, short_values = _WRAPPER_SPECS.get(
        head, ((), (), frozenset(), frozenset())
    )
    chdir_long = "--chdir" if head in {"env", "sudo"} else ""
    chdir_short = "C" if head == "env" else ("D" if head == "sudo" else "")
    saw_pid = False
    index += 1
    while index < len(arguments):
        tok = arguments[index]
        if tok == "--":
            index += 1
            break
        if head == "nice" and _NICE_NUMERIC_RE.fullmatch(tok):
            index += 1
            continue
        if tok.startswith("--"):
            matched = _match_long_option(tok, long_flags, long_values)
            if matched is None:
                return arguments, index, True, split_depth
            name, sep, attached = tok[2:].partition("=")
            opts = (*long_values, *long_flags)
            canon = next((o for o in opts if o == f"--{name}"), None) or next(o for o in opts if o[2:].startswith(name))
            if matched == "flag":
                if head == "env" and canon == "--split-string":
                    if not sep:
                        return arguments, index, True, split_depth
                    s_parts = _split_env_s(attached)
                    if s_parts is None or split_depth >= 4:
                        return arguments, index, True, split_depth
                    arguments = arguments[:index] + s_parts + arguments[index + 1 :]
                    split_depth += 1
                    continue
                if head == "sudo" and canon == "--chroot":
                    return arguments, index, True, split_depth
                if head in {"chrt", "taskset"} and canon == "--pid":
                    saw_pid = True
                if chdir_long and canon == chdir_long and sep:
                    chdirs.append(attached)
                index += 1
                continue
            if head == "sudo" and canon == "--chroot":
                return arguments, index, True, split_depth
            if index + 1 >= len(arguments):
                if head == "env" and canon == "--split-string":
                    return arguments, index, True, split_depth
                return arguments, index + 1, False, split_depth
            val = arguments[index + 1]
            if head == "env" and canon == "--split-string":
                s_parts = _split_env_s(val)
                if s_parts is None or split_depth >= 4:
                    return arguments, index, True, split_depth
                arguments = arguments[:index] + s_parts + arguments[index + 2 :]
                split_depth += 1
                continue
            if chdir_long and canon == chdir_long:
                chdirs.append(val)
            index += 2
            continue
        if tok.startswith("-") and len(tok) > 1:
            consumed = False
            for pos, ch in enumerate(tok[1:]):
                if ch in short_values:
                    if head == "sudo" and ch == "R":
                        return arguments, index, True, split_depth
                    rem = tok[pos + 2 :]
                    if head == "env" and ch == "S":
                        if rem:
                            s_val, next_i = rem, index + 1
                        elif index + 1 < len(arguments):
                            s_val, next_i = arguments[index + 1], index + 2
                        else:
                            return arguments, index, True, split_depth
                        s_parts = _split_env_s(s_val)
                        if s_parts is None or split_depth >= 4:
                            return arguments, index, True, split_depth
                        arguments = arguments[:index] + s_parts + arguments[next_i:]
                        split_depth += 1
                        consumed = True
                        break
                    if rem:
                        if ch == chdir_short:
                            chdirs.append(rem)
                        index += 1
                    elif index + 1 < len(arguments):
                        if ch == chdir_short:
                            chdirs.append(arguments[index + 1])
                        index += 2
                    else:
                        index += 1
                    consumed = True
                    break
                if ch not in short_flags:
                    return arguments, index, True, split_depth
                if head in {"chrt", "taskset"} and ch == "p":
                    saw_pid = True
            if not consumed:
                index += 1
            continue
        if head == "env" and tok == "-":
            index += 1
            while index < len(arguments) and ENV_ASSIGNMENT.match(arguments[index]):
                index += 1
            break
        if head in {"env", "sudo"} and ENV_ASSIGNMENT.match(tok):
            index += 1
            continue
        break
    if head == "timeout" and index < len(arguments):
        dur = arguments[index]
        if (
            dur != dur.strip()
            or _TIMEOUT_FAIL_DUR_RE.match(dur)
            or any(ord(c) < 32 or ord(c) >= 127 for c in dur)
        ):
            return arguments, index, True, split_depth
        if _TIMEOUT_SIMPLE_DUR_RE.fullmatch(dur):
            index += 1
    if head == "chrt" and not saw_pid:
        if index >= len(arguments) or _CHRT_PRIO_RE.fullmatch(arguments[index]) is None:
            return arguments, index, True, split_depth
        index += 1
    if head == "taskset" and not saw_pid:
        if index >= len(arguments) or _TASKSET_MASK_RE.fullmatch(arguments[index]) is None:
            return arguments, index, True, split_depth
        index += 1
    return arguments, index, False, split_depth


def _apply_wrapper_chdirs(chdirs: list[str], cwd: Path, cwd_computed: bool) -> tuple[Path, bool]:
    for raw_dir in chdirs:
        if not raw_dir or UNSURE.search(raw_dir):
            cwd_computed = True
            continue
        expanded = Path(os.path.expanduser(raw_dir))
        if cwd_computed:
            if expanded.is_absolute():
                cwd = expanded.resolve()
                cwd_computed = False
            continue
        cwd = (cwd / expanded).resolve()
    return cwd, cwd_computed


def _gh_merge_prefix_unsafe(
    words: list[str], rest: list[str], chdirs: list[str], split_depth: int, overrides: tuple[str, ...]
) -> bool:
    if chdirs or split_depth > 0:
        return True
    prefix_len = max(0, len(words) - len(rest) - 1)
    return any(
        tok.startswith(overrides)
        or tok.startswith("--chr")
        or (tok.startswith("-") and not tok.startswith("--") and any(c in "CDR" for c in tok[1:]))
        for tok in words[:prefix_len]
    )


def _scan_shell_options(arguments: list[str]) -> tuple[int, bool, bool, bool]:
    """Scan shell options before ``--`` or first operand -> ``(idx, saw_c, saw_noexec, saw_rcfile)``."""
    index = 0
    saw_c = False
    saw_noexec = False
    saw_rcfile = False
    while index < len(arguments):
        tok = arguments[index]
        if tok == "--":
            index += 1
            break
        if tok in _SHELL_ARG_OPTIONS:
            if tok in {"-o", "+o"} and index + 1 < len(arguments) and arguments[index + 1] == "noexec":
                saw_noexec = True
            elif tok in {"--rcfile", "--init-file"}:
                saw_rcfile = True
            index += 2
            continue
        if tok.startswith(("--rcfile=", "--init-file=")):
            saw_rcfile = True
            index += 1
            continue
        if tok == "--noexec":
            saw_noexec = True
            index += 1
            continue
        if tok.startswith(("-", "+")) and len(tok) > 1 and not tok.startswith("--"):
            is_minus = tok[0] == "-"
            consumed = False
            for pos, ch in enumerate(tok[1:]):
                if ch in "oO":
                    rem = tok[pos + 2 :]
                    if rem:
                        if ch == "o" and rem == "noexec":
                            saw_noexec = True
                        index += 1
                    elif index + 1 < len(arguments):
                        if ch == "o" and arguments[index + 1] == "noexec":
                            saw_noexec = True
                        index += 2
                    else:
                        index += 1
                    consumed = True
                    break
                if is_minus and ch == "c":
                    saw_c = True
                elif is_minus and ch == "n":
                    saw_noexec = True
            if not consumed:
                index += 1
            continue
        if tok.startswith("--"):
            index += 1
            continue
        break
    return index, saw_c, saw_noexec, saw_rcfile


def _is_strict_noexec_shell_check(arguments: list[str], quote_masks: list[str] | None = None) -> bool:
    """True only for non-executing ``-n`` shell checks on literal, non-expanding operands (#1347)."""
    if quote_masks is not None and len(quote_masks) != len(arguments):
        return False
    saw_noexec, options, operands = False, True, 0
    for idx, token in enumerate(arguments):
        if not token or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in token):
            return False
        mask = quote_masks[idx] if quote_masks is not None else "0" * len(token)
        if len(mask) != len(token) or any(ch in "*?[]{}" and flag == "0" for ch, flag in zip(token, mask)):
            return False
        if (token[0] in "=~" and mask[0] == "0") or any(
            token[i : i + 2] == "=(" and mask[i : i + 2] == "00" for i in range(len(token) - 1)
        ):
            return False
        if options and token == "--":
            options = False
            continue
        if options and token.startswith(("--", "+")):
            return False
        if options and token.startswith("-") and len(token) > 1:
            chars = set(token[1:])
            if not chars <= {"n", "e", "u", "v", "x"}:
                return False
            saw_noexec = saw_noexec or ("n" in chars)
            continue
        options = False
        if token == "-" or UNSURE.search(token):
            return False
        operands += 1
    return saw_noexec and operands > 0


def _shell_options_request_noexec(arguments: list[str]) -> bool:
    """True when shell options before ``--`` or first operand request ``-n`` / ``--noexec``."""
    return _scan_shell_options(arguments)[2]
def _is_abs_temp_root(val: str) -> bool:
    import posixpath
    if not val or "\x00" in val or not val.startswith("/") or ".." in val.split("/"):
        return False
    norm = posixpath.normpath(val)
    if norm == "/":
        return False
    roots = ("/tmp", "/var/tmp", "/private/tmp", "/var/folders", "/dev/shm")
    if not any(norm == r or norm.startswith(r + "/") for r in roots):
        return False
    if os.name != "nt":
        try:
            real = os.path.realpath(norm)
            real_roots = {os.path.realpath(r) for r in roots}
        except (OSError, ValueError):
            return False
        return any(real == r or real.startswith(r + "/") for r in real_roots)
    return True
def _mktemp_dir_status(rhs: str) -> tuple[bool, bool]:
    """Return ``(is_safe, has_explicit_abs_root)`` for ``mktemp -d`` (#1362)."""
    if rhs.startswith("$(") and rhs.endswith(")"):
        inner = rhs[2:-1].strip()
    elif rhs.startswith("`") and rhs.endswith("`"):
        inner = rhs[1:-1].strip()
    else:
        return False, False
    if any(ch in inner for ch in ("$", "`", ";", "&", "|", "\n", "\r", "\0")):
        return False, False
    try:
        toks = shlex.split(inner)
    except ValueError:
        return False, False
    if not toks or toks[0] != "mktemp":
        return False, False
    is_dir = has_t = has_p = False
    pos: list[str] = []
    idx = 1
    while idx < len(toks):
        tok = toks[idx]
        if tok == "--":
            pos.extend(toks[idx + 1 :]); break
        if tok in {"-d", "--directory"}:
            is_dir = True
        elif tok in {"-u", "--dry-run"}:
            return False, False
        elif tok == "-t":
            has_t = True
        elif tok in {"-q", "--quiet"}:
            pass
        elif tok == "-p":
            if idx + 1 >= len(toks) or not _is_abs_temp_root(toks[idx + 1]):
                return False, False
            idx += 1
            has_p = True
        elif tok.startswith(("--tmpdir=", "-p")):
            val = tok.split("=", 1)[1] if tok.startswith("--tmpdir=") else tok[2:]
            if not _is_abs_temp_root(val):
                return False, False
            has_p = True
        elif tok.startswith("--suffix="):
            if "/" in tok.split("=", 1)[1] or ".." in tok:
                return False, False
        elif tok.startswith("-") and tok != "-":
            return False, False
        else:
            pos.append(tok)
        idx += 1
    if not is_dir or len(pos) > 1:
        return False, False
    if pos:
        tmpl = pos[0]
        if tmpl in {".", ".."} or ".." in tmpl.split("/"):
            return False, False
        if "/" in tmpl:
            return _is_abs_temp_root(tmpl), True
        return (has_t or has_p), has_p
    return True, has_p
def _is_safe_mktemp_dir(rhs: str) -> bool:
    """True only for `mktemp -d` staying inside an absolute temp root (#1362)."""
    return _mktemp_dir_status(rhs)[0]
