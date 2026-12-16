#!/usr/bin/env python3
"""Strict, anti-spoof validator for exempt ChaosEngine CLI commands (#809 Section 4.4)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys

_META_TOKENS = (";", "&", "|", "<", ">", "$(", "`", "\n", "\r", "\x00", "@(", "${env:")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_DISALLOWED_FLAGS = frozenset({"-c", "--command", "-command", "-encodedcommand", "-enc"})
_SHELL_TOOLS = frozenset({
    "bash", "shell", "powershell", "pwsh", "exec_command", "execcommand",
    "run_command", "runcommand", "run_terminal_command", "runterminalcommand",
    "execute_command", "executecommand", "terminal",
})

_EXEMPT_SUBCOMMANDS = frozenset({"doctor", "status", "repair", "hooks", "uninstall", "install"})
_HOOKS_SUBACTIONS = frozenset({"status", "probe", "disable", "enable"})
_VALUE_FLAGS = {
    "doctor": frozenset({"--scope", "--host"}),
    "status": frozenset({"--scope"}),
    "repair": frozenset({"--scope", "--host"}),
    "hooks": frozenset({"--host", "--scope", "--code"}),
    "uninstall": frozenset({"--scope", "--user-hosts"}),
    "install": frozenset({"--scope", "--user-hosts", "--user-hooks", "--commit", "--source"}),
}
_BOOL_FLAGS = {
    "doctor": frozenset({"--user", "--json"}),
    "status": frozenset({"--json"}),
    "repair": frozenset({"--dry-run"}),
    "hooks": frozenset({"--json"}),
    "uninstall": frozenset({"--dry-run", "--json"}),
    "install": frozenset({"--no-user-hooks", "--dry-run"}),
}


def _has_symlink_component(path: Path, stop_at: Path | None = None) -> bool:
    cur = path
    limit = stop_at.resolve() if stop_at is not None else None
    for _ in range(16):
        if cur.is_symlink():
            return True
        if limit is not None:
            try:
                if cur == stop_at or cur.resolve() == limit:
                    break
            except OSError:
                return True
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return False


def _split_command(command: str) -> list[str] | None:
    if not isinstance(command, str) or not command.strip():
        return None
    lower = command.casefold()
    for tok in _META_TOKENS:
        if tok in lower:
            return None
    if os.name == "nt" or ("\\" in command.split()[0] and ("'" in command or '"' in command)):
        try:
            tokens = shlex.split(command, posix=(os.name != "nt"))
        except ValueError:
            return None
        cleaned: list[str] = []
        for tok in tokens:
            if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
                tok = tok[1:-1]
            cleaned.append(tok)
        return cleaned
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return None


def _default_data_dir() -> Path:
    override = str(os.environ.get("CHAOS_ENGINE_USER_DIR") or "").strip()
    if override:
        return Path(os.path.expanduser(override))
    home_override = str(os.environ.get("CHAOS_ENGINE_USER_HOME") or "").strip()
    home = Path(os.path.expanduser(home_override)) if home_override else Path(os.path.expanduser("~"))
    if os.name == "nt":
        base = str(os.environ.get("LOCALAPPDATA") or "").strip()
        root = Path(os.path.expanduser(base)) if base else home / "AppData" / "Local"
        return root / "chaos-engine"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "chaos-engine"
    xdg = str(os.environ.get("XDG_DATA_HOME") or "").strip()
    root = Path(os.path.expanduser(xdg)) if xdg else home / ".local" / "share"
    return root / "chaos-engine"


def _load_receipt(data_root: Path) -> dict[str, object] | None:
    receipt_path = data_root / "user-receipt.json"
    if not receipt_path.is_file() or receipt_path.is_symlink():
        return None
    try:
        loaded = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _receipt_hash_map(receipt: Mapping[str, object], data_root: Path) -> dict[Path, str]:
    out: dict[Path, str] = {}
    hashes = receipt.get("hashes")
    if isinstance(hashes, Mapping):
        for rel, digest in hashes.items():
            if isinstance(rel, str) and isinstance(digest, str) and digest:
                p = Path(rel)
                target = p if p.is_absolute() else (data_root / p)
                try:
                    out[target.resolve()] = digest
                except OSError:
                    continue
    for item in receipt.get("files", []) if isinstance(receipt.get("files"), list) else ():
        if isinstance(item, Mapping):
            raw_path = item.get("path")
            digest = item.get("sha256")
            if isinstance(raw_path, str) and isinstance(digest, str) and digest:
                p = Path(raw_path)
                target = p if p.is_absolute() else (data_root / p)
                try:
                    out[target.resolve()] = digest
                except OSError:
                    continue
    return out


def _verify_executable(exec_tok: str, data_root: Path) -> tuple[bool, bool]:
    """Return (valid, is_shim)."""
    if _ENV_ASSIGN_RE.match(exec_tok):
        return False, False
    p = Path(os.path.expanduser(exec_tok))
    if not p.is_absolute():
        return False, False
    try:
        resolved = p.resolve()
    except OSError:
        return False, False

    shims = (
        data_root / "bin" / "chaos-engine",
        data_root / "bin" / "chaos-engine.cmd",
        data_root / "bin" / "chaos-engine.exe",
        data_root / "bin" / "chaosengine-harness",
        data_root / "bin" / "chaosengine-harness.cmd",
        data_root / "bin" / "chaosengine-harness.exe",
    )
    for shim in shims:
        if shim.is_file() and not shim.is_symlink():
            try:
                if resolved == shim.resolve():
                    return True, True
            except OSError:
                continue

    managed_pys = [
        cand for cand in (
            data_root / "bin" / "python3",
            data_root / "bin" / "python3.cmd",
            data_root / "bin" / "python",
            data_root / "bin" / "python.cmd",
            data_root / "bin" / "python.exe",
            data_root / "python" / "signed-3.14" / "tools" / "python.exe",
        )
        if cand.exists()
    ]
    if managed_pys:
        for cand in managed_pys:
            try:
                # Allow the installer-created managed symlink itself (e.g. bin/python3),
                # while rejecting untrusted external symlinks pointing at it.
                if resolved == cand.resolve() and (not p.is_symlink() or p == cand):
                    return True, False
            except OSError:
                continue
        return False, False
    # No managed python binary on disk (lightweight test sandbox): allow running or standard installed python only.
    name = p.name.casefold()
    if not (name.startswith("python") or name == "py.exe"):
        return False, False
    allowed_pys = {Path(sys.executable).resolve()}
    import shutil as _shutil

    for py_name in ("python3", "python3.14", "python"):
        found = _shutil.which(py_name)
        if found:
            try:
                allowed_pys.add(Path(found).resolve())
            except OSError:
                pass
    if resolved not in allowed_pys:
        return False, False
    return True, False


def _verify_script(script_tok: str, data_root: Path, receipt: Mapping[str, object]) -> bool:
    p = Path(os.path.expanduser(script_tok))
    if not p.is_absolute() or _has_symlink_component(p, data_root) or not p.is_file():
        return False
    commit = str(receipt.get("commit") or "").strip()
    if not commit:
        return False
    payload_root = data_root / "payload" / commit
    allowed: dict[Path, Path] = {}
    for cand in (
        data_root / "current" / "tool.py",
        data_root / "current" / "launch.py",
        payload_root / "tool.py",
        payload_root / "launch.py",
        payload_root / "install.py",
    ):
        try:
            allowed[cand.resolve()] = cand
        except OSError:
            continue
    try:
        resolved = p.resolve()
    except OSError:
        return False
    if resolved not in allowed:
        return False
    hashes = _receipt_hash_map(receipt, data_root)
    expected_sha = hashes.get(resolved)
    if not expected_sha:
        return False
    try:
        actual_sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
    except OSError:
        return False
    return actual_sha == expected_sha


def _verify_subcommand(
    args: Sequence[str],
    data_root: Path,
    receipt: Mapping[str, object],
    pinned_commits: set[str] | None = None,
) -> bool:
    if not args:
        return False
    sub = args[0]
    if sub not in _EXEMPT_SUBCOMMANDS:
        return False
    rest = list(args[1:])
    if sub == "hooks":
        if not rest or rest[0] not in _HOOKS_SUBACTIONS:
            return False
        rest = rest[1:]
    parsed_flags: dict[str, str] = {}
    bools: set[str] = set()
    i = 0
    vflags = _VALUE_FLAGS[sub]
    bflags = _BOOL_FLAGS[sub]
    while i < len(rest):
        tok = rest[i]
        if tok.startswith("-") and "=" in tok:
            flag, val = tok.split("=", 1)
            if flag not in vflags or not val:
                return False
            parsed_flags[flag] = val
            i += 1
            continue
        if tok in vflags:
            if i + 1 >= len(rest):
                return False
            val = rest[i + 1]
            if val.startswith("-"):
                return False
            parsed_flags[tok] = val
            i += 2
            continue
        if tok in bflags:
            bools.add(tok)
            i += 1
            continue
        return False

    if sub == "uninstall":
        if parsed_flags.get("--scope") != "user":
            return False
    if sub == "install":
        if parsed_flags.get("--scope") != "user":
            return False
        commit = str(receipt.get("commit") or "").strip()
        allowed_commits = {commit} if commit else set()
        if pinned_commits:
            allowed_commits.update(pinned_commits)
        req_commit = parsed_flags.get("--commit")
        if req_commit is not None and req_commit not in allowed_commits:
            return False
        req_source = parsed_flags.get("--source")
        if req_source is not None:
            src_path = Path(os.path.expanduser(req_source))
            if _has_symlink_component(src_path, data_root):
                return False
            try:
                src_resolved = src_path.resolve()
            except OSError:
                return False
            allowed_sources: set[Path] = set()
            if commit:
                try:
                    allowed_sources.add((data_root / "payload" / commit).resolve())
                except OSError:
                    pass
            rec_src = str(receipt.get("source") or "").strip()
            if rec_src:
                try:
                    allowed_sources.add(Path(rec_src).resolve())
                except OSError:
                    pass
            if src_resolved not in allowed_sources:
                return False
    return True


def is_exempt_command(
    command: str,
    *,
    data_root: Path | None = None,
    pinned_commits: set[str] | None = None,
) -> tuple[bool, str]:
    """Return (True, subcommand) iff command passes Section 4.4 checks."""
    tokens = _split_command(command)
    if not tokens:
        return False, "invalid-syntax"
    if any(tok.casefold() in _DISALLOWED_FLAGS or _ENV_ASSIGN_RE.match(tok) for tok in tokens):
        return False, "disallowed-token"
    root = data_root or _default_data_dir()
    receipt = _load_receipt(root)
    if receipt is None:
        return False, "missing-receipt"
    exec_ok, is_shim = _verify_executable(tokens[0], root)
    if not exec_ok:
        return False, "untrusted-executable"
    if is_shim:
        sub_args = tokens[1:]
    else:
        if len(tokens) < 3:
            return False, "missing-script"
        if not _verify_script(tokens[1], root, receipt):
            return False, "untrusted-script"
        sub_args = tokens[2:]
    if not _verify_subcommand(sub_args, root, receipt, pinned_commits=pinned_commits):
        return False, "non-exempt-subcommand"
    return True, sub_args[0]


def is_exempt_tool_call(
    tool_name: str,
    tool_input: object,
    *,
    data_root: Path | None = None,
    pinned_commits: set[str] | None = None,
) -> bool:
    """True when tool call is a single exempt Shell invocation."""
    compact = re.sub(r"[^a-z_]", "", str(tool_name or "").casefold())
    if compact not in _SHELL_TOOLS or not isinstance(tool_input, Mapping):
        return False
    cmd = ""
    for key in ("command", "cmd", "CommandLine"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            cmd = val.strip()
            break
    if not cmd:
        return False
    ok, _reason = is_exempt_command(cmd, data_root=data_root, pinned_commits=pinned_commits)
    return ok
