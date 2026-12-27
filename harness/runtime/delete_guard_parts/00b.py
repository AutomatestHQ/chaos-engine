"""Wrapper option-value parsing and strict non-executing ``-n`` helpers (#1347)."""
from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

_WRAPPER_ARG_OPTIONS: dict[str, frozenset[str]] = {
    "env": frozenset({"-u", "-C", "-S", "-a", "--unset", "--chdir", "--split-string", "--argv0", "--ignore-signal", "--block-signal", "--default-signal"}),
    "sudo": frozenset({"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-r", "-t", "-U", "--user", "--group", "--host", "--prompt", "--close-from", "--chdir", "--chroot", "--command-timeout", "--role", "--type", "--other-user"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "timeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "exec": frozenset({"-a"}),
}
_SHELL_ARG_OPTIONS = frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
_TIMEOUT_DURATION_RE = re.compile(
    r"^(?:inf(?:inity)?|\+?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|\+?0[xX][0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?(?:[pP][+-]?\d+)?)[smhd]?$",
    re.IGNORECASE,
)


def _split_env_s(s_val: str) -> list[str] | None:
    """Split GNU ``env -S`` payload; returns None on ``$``, unsupported escapes, or bad quotes."""
    if "$" in s_val:
        return None
    buf: list[str] = []
    in_sq = False
    i, n = 0, len(s_val)
    while i < n:
        ch = s_val[i]
        if ch == "'" and not in_sq:
            in_sq = True
            buf.append(ch)
            i += 1
            continue
        if ch == "'" and in_sq:
            in_sq = False
            buf.append(ch)
            i += 1
            continue
        if not in_sq and ch == "\\" and i + 1 < n:
            nxt = s_val[i + 1]
            if nxt == "_":
                buf.append(" ")
                i += 2
                continue
            if nxt in "tnrfvc":
                return None
            buf.append(ch)
            buf.append(nxt)
            i += 2
            continue
        buf.append(ch)
        i += 1
    try:
        return shlex.split("".join(buf))
    except ValueError:
        return None


def _consume_wrapper_options(
    head: str,
    arguments: list[str],
    index: int,
    chdirs: list[str],
) -> tuple[list[str], int, bool]:
    """Advance past ``head`` wrapper options left-to-right; returns ``(args, next_idx, failed)``."""
    arg_opts = _WRAPPER_ARG_OPTIONS.get(head, frozenset())
    short_arg_chars = {o[1] for o in arg_opts if len(o) == 2 and o.startswith("-")}
    chdir_long = "--chdir" if head in {"env", "sudo"} else ""
    chdir_short = "C" if head == "env" else ("D" if head == "sudo" else "")
    index += 1
    split_depth = 0
    while index < len(arguments):
        tok = arguments[index]
        if tok == "--":
            index += 1
            break
        if chdir_long and tok.startswith(chdir_long + "="):
            chdirs.append(tok.split("=", 1)[1])
            index += 1
            continue
        if head == "env" and tok.startswith("--split-string="):
            s_parts = _split_env_s(tok.split("=", 1)[1])
            if s_parts is None or split_depth >= 4:
                return arguments, index, True
            arguments = arguments[:index] + s_parts + arguments[index + 1 :]
            split_depth += 1
            continue
        if tok in arg_opts:
            if index + 1 >= len(arguments):
                if head == "env" and tok in {"-S", "--split-string"}:
                    return arguments, index, True
                return arguments, index + 1, False
            val = arguments[index + 1]
            if head == "env" and tok in {"-S", "--split-string"}:
                s_parts = _split_env_s(val)
                if s_parts is None or split_depth >= 4:
                    return arguments, index, True
                arguments = arguments[:index] + s_parts + arguments[index + 2 :]
                split_depth += 1
                continue
            if chdir_long and tok == chdir_long or (chdir_short and tok == f"-{chdir_short}"):
                chdirs.append(val)
            index += 2
            continue
        if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
            consumed_cluster = False
            for pos, ch in enumerate(tok[1:]):
                if ch not in short_arg_chars:
                    continue
                rem = tok[pos + 2 :]
                if head == "env" and ch == "S":
                    if rem:
                        s_val, next_i = rem, index + 1
                    elif index + 1 < len(arguments):
                        s_val, next_i = arguments[index + 1], index + 2
                    else:
                        return arguments, index, True
                    s_parts = _split_env_s(s_val)
                    if s_parts is None or split_depth >= 4:
                        return arguments, index, True
                    arguments = arguments[:index] + s_parts + arguments[next_i:]
                    split_depth += 1
                    consumed_cluster = True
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
                consumed_cluster = True
                break
            if not consumed_cluster:
                index += 1
            continue
        if tok.startswith("-") or ENV_ASSIGNMENT.match(tok):
            index += 1
            continue
        break
    if head == "timeout" and index < len(arguments) and _TIMEOUT_DURATION_RE.match(arguments[index]):
        index += 1
    return arguments, index, False


def _apply_wrapper_chdirs(chdirs: list[str], cwd: Path, cwd_computed: bool) -> tuple[Path, bool]:
    for raw_dir in chdirs:
        if not raw_dir or UNSURE.search(raw_dir):
            cwd_computed = True
            continue
        if cwd_computed:
            if Path(os.path.expanduser(raw_dir)).is_absolute():
                cwd = Path(os.path.expanduser(raw_dir)).resolve()
                cwd_computed = False
            continue
        cwd = (cwd / os.path.expanduser(raw_dir)).resolve()
    return cwd, cwd_computed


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
        if (token[0] in "=~" and mask[0] == "0") or any(token[i : i + 2] == "=(" and mask[i : i + 2] == "00" for i in range(len(token) - 1)):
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
    """True when a shell option (before ``--`` or first operand) requests ``-n`` / ``--noexec``."""
    index = 0
    while index < len(arguments):
        tok = arguments[index]
        if tok == "--":
            return False
        if tok in {"-o", "+o"}:
            if index + 1 < len(arguments) and arguments[index + 1] == "noexec":
                return True
            index += 2
            continue
        if tok in _SHELL_ARG_OPTIONS:
            index += 2
            continue
        if tok.startswith(("--rcfile=", "--init-file=")):
            index += 1
            continue
        if tok == "--noexec" or (tok.startswith("-") and not tok.startswith("--") and "n" in tok[1:]):
            return True
        if tok.startswith(("-", "+")) and len(tok) > 1:
            index += 1
            continue
        return False
    return False
