# SPDX-License-Identifier: MIT
# Clean-room implementation for AutomatestHQ/chaos-engine [FRG-CE-E1].
# Zero copied lines from external repositories.
"""Secret-safe off-index bash-aware undo, plan/headless blast-radius guard,
isolated /swarm worktree admission & collision detector, and signal-safe atomic
session checkpoint envelope.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import os
import re
import shlex
import signal
import stat
import tempfile
import time
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

MAX_BLOB_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_CHECKPOINT_BYTES = 16 * 1024 * 1024  # 16 MiB
SECRET_NAME_GLOBS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "id_ecdsa*",
    "*.keystore",
    ".netrc",
    ".npmrc",
    ".pypirc",
)
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache", ".venv"})
CACHE_DIRS = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})

_SNAP_ID_RE = re.compile(r"^[0-9]{1,20}-[0-9a-f]{8}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MUTATING_BINS = frozenset({
    "rm", "mv", "cp", "touch", "mkdir", "rmdir", "ln", "unlink", "truncate",
    "chmod", "chown", "chgrp", "tee", "dd", "install", "patch", "tar", "unzip",
    "rsync", "scp", "curl", "wget", "pip", "pip3", "uv", "npm", "pnpm", "yarn",
    "apt", "apt-get", "brew", "systemctl", "kill", "pkill",
})
_WRAPPER_BINS = frozenset({
    "env", "sudo", "doas", "command", "exec", "sh", "bash", "dash", "zsh", "xargs", "nohup", "timeout",
})
_GIT_MUTATING_SUBS = frozenset({
    "add", "commit", "push", "pull", "merge", "rebase", "reset", "clean",
    "checkout", "switch", "restore", "cherry-pick", "revert", "apply", "am",
    "rm", "mv", "stash", "tag", "branch", "worktree", "fetch", "clone", "init",
})
_GIT_VALUE_FLAGS = frozenset({"-C", "--git-dir", "--work-tree", "-c", "--namespace", "--config-env"})
_GIT_READ_FLAGS = frozenset({"--list", "-l", "--show-current", "-a", "--all", "-v", "-vv"})
_DESTRUCTIVE_GIT_RX = re.compile(
    r"\bgit\b[^\n;&|]*\b("
    r"push\s+[^\n;&|]*(--force|-f\b|--force-with-lease)|"
    r"reset\s+--hard|"
    r"clean\s+[^\n;&|]*-[a-z]*f|"
    r"branch\s+[^\n;&|]*-D\b|"
    r"checkout\s+--\s+\.|"
    r"restore\s+--worktree\s+\.|"
    r"stash\s+(drop|clear)"
    r")",
    re.IGNORECASE,
)
_REDIR_RX = re.compile(r"(?<![0-9<>])>{1,2}(?!&)|&>{1,2}")
_SUBSHELL_RX = re.compile(r"\$\(|`|[<>]\(")
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\b(sk-(?:proj-|ant-)?[A-Za-z0-9_-]{12,})\b"),
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{16,})\b"),
    re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]{12,}=*"),
    re.compile(r"(?i)((?:api[_-]?key|x-api-key|secret|token|password)\s*[:=]\s*['\"]?)([^\s'\",;}{]{8,})"),
)
_SHELL_SPLIT_RX = re.compile(r"\|\||&&|[;&|\r\n]")
_DRIVE_ABS_RX = re.compile(r"^[A-Za-z]:")


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def atomic_write_0600(target: Path, data: bytes, mode: int = 0o600) -> None:
    """Atomically write bytes with stripped special bits (default 0600), fsync, and os.replace."""
    safe_mode = int(mode) & 0o777
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, safe_mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
        _fsync_dir(target.parent)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def redact_secrets(text: str) -> str:
    """Scrub common API keys, bearer tokens, and private key blocks."""
    out = _SECRET_PATTERNS[0].sub("[REDACTED_PRIVATE_KEY]", text)
    for rx in _SECRET_PATTERNS[1:4]:
        out = rx.sub("[REDACTED_TOKEN]", out)
    out = _SECRET_PATTERNS[4].sub(r"\1[REDACTED_TOKEN]", out)
    out = _SECRET_PATTERNS[5].sub(r"\1[REDACTED_SECRET]", out)
    return out


def _redact_obj(val: Any) -> Any:
    if isinstance(val, str):
        return redact_secrets(val)
    if isinstance(val, dict):
        return {k: _redact_obj(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_redact_obj(v) for v in val]
    if isinstance(val, tuple):
        return tuple(_redact_obj(v) for v in val)
    return val


def _is_secret_name(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return any(fnmatch.fnmatch(name, pat.lower()) for pat in SECRET_NAME_GLOBS)


def _normalize_rel(raw_path: str) -> str | None:
    cleaned = raw_path.replace("\\", "/")
    if cleaned.startswith("/") or _DRIVE_ABS_RX.match(cleaned):
        return None
    parts = [p for p in cleaned.split("/") if p and p != "."]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def _read_regular_nofollow(path: Path, max_bytes: int) -> tuple[bytes | None, str | None, int]:
    """Read regular file without following symlinks. Returns (data, reason, mode)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        return None, f"open_failed:{exc.errno}", 0
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "not_regular", 0
        if st.st_size > max_bytes:
            return None, "too_large", 0
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = os.read(fd, 65536)
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                return None, "too_large", 0
            chunks.append(buf)
        return b"".join(chunks), None, stat.S_IMODE(st.st_mode) & 0o777
    finally:
        os.close(fd)


class BashAwareShadowUndo:
    """Off-index content-addressed undo snapshotter outside .git/objects."""

    def __init__(self, workspace: str | Path, store_dir: str | Path, max_blob_bytes: int = MAX_BLOB_BYTES):
        self.workspace = Path(workspace).resolve()
        self.store_dir = Path(store_dir).resolve()
        if self.store_dir == self.workspace or self.store_dir.is_relative_to(self.workspace):
            if ".git" in self.store_dir.parts:
                raise ValueError("store_dir must not reside inside .git")
        self.blobs_dir = self.store_dir / "blobs"
        self.manifests_dir = self.store_dir / "manifests"
        self.max_blob_bytes = max_blob_bytes

    def _iter_eligible(self) -> tuple[list[tuple[str, Path]], dict[str, list[str]]]:
        items: list[tuple[str, Path]] = []
        skipped: dict[str, list[str]] = {"symlinks": [], "secrets": [], "too_large": [], "other": []}
        for root, dirs, files in os.walk(self.workspace, followlinks=False):
            dirs[:] = sorted(
                d for d in dirs
                if d not in SKIP_DIRS and not (Path(root) / d).is_symlink()
                and (Path(root) / d).resolve() != self.store_dir
            )
            for fname in sorted(files):
                fpath = Path(root) / fname
                rel = fpath.relative_to(self.workspace).as_posix()
                if fpath.is_symlink():
                    skipped["symlinks"].append(rel)
                    continue
                if _is_secret_name(rel):
                    skipped["secrets"].append(rel)
                    continue
                items.append((rel, fpath))
        return items, skipped

    def _put_blob(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        blob_path = self.blobs_dir / digest[:2] / digest
        if not blob_path.exists():
            atomic_write_0600(blob_path, zlib.compress(data, level=6))
        return digest

    def _get_blob(self, digest: str) -> bytes:
        if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
            raise ValueError(f"invalid blob digest: {digest!r}")
        blob_path = self.blobs_dir / digest[:2] / digest
        if blob_path.is_symlink() or not blob_path.resolve().is_relative_to(self.blobs_dir.resolve()):
            raise ValueError(f"unsafe blob path for {digest}")
        raw, err, _ = _read_regular_nofollow(blob_path, self.max_blob_bytes + 65536)
        if err is not None or raw is None:
            raise ValueError(f"blob unreadable for {digest}: {err}")
        decomp = zlib.decompressobj()
        data = decomp.decompress(raw, self.max_blob_bytes + 1)
        if len(data) > self.max_blob_bytes or not decomp.eof or decomp.unconsumed_tail:
            raise ValueError(f"blob exceeds max_blob_bytes or truncated for {digest}")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"blob integrity mismatch for {digest}")
        return data

    def snapshot(self, label: str = "") -> dict[str, Any]:
        snap_id = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}"
        entries: dict[str, dict[str, Any]] = {}
        items, skipped = self._iter_eligible()
        for rel, fpath in items:
            data, err, mode = _read_regular_nofollow(fpath, self.max_blob_bytes)
            if err == "too_large":
                skipped["too_large"].append(rel)
                continue
            if err is not None or data is None:
                skipped["other"].append(rel)
                continue
            digest = self._put_blob(data)
            entries[rel] = {"sha256": digest, "size": len(data), "mode": mode & 0o777}
        manifest = {
            "schema": "frg-ce-e1.shadow-undo.v1",
            "id": snap_id,
            "label": label,
            "workspace": str(self.workspace),
            "created_at": time.time(),
            "files": entries,
            "skipped": skipped,
        }
        atomic_write_0600(
            self.manifests_dir / f"{snap_id}.json",
            json.dumps(manifest, sort_keys=True).encode("utf-8"),
        )
        return manifest

    def rollback(self, snap_id: str) -> dict[str, Any]:
        if not isinstance(snap_id, str) or not _SNAP_ID_RE.fullmatch(snap_id):
            raise ValueError(f"invalid snapshot id: {snap_id!r}")
        mpath = self.manifests_dir / f"{snap_id}.json"
        if mpath.is_symlink() or not mpath.resolve().is_relative_to(self.manifests_dir.resolve()):
            raise ValueError(f"unsafe snapshot manifest path: {snap_id!r}")
        raw, err, _ = _read_regular_nofollow(mpath, MAX_CHECKPOINT_BYTES)
        if err is not None or raw is None:
            raise FileNotFoundError(f"snapshot not found: {snap_id}")
        manifest = json.loads(raw.decode("utf-8"))
        saved: dict[str, dict[str, Any]] = manifest["files"]
        cur_items, cur_skipped = self._iter_eligible()
        cur_map = {rel: fpath for rel, fpath in cur_items}
        restored: list[str] = []
        removed: list[str] = []
        skipped_symlinks = list(cur_skipped["symlinks"])
        skipped_secrets = list(cur_skipped["secrets"])

        for rel, fpath in sorted(cur_map.items()):
            if rel not in saved:
                if not fpath.is_symlink() and fpath.is_file():
                    fpath.unlink()
                    removed.append(rel)

        for rel, meta in sorted(saved.items()):
            norm = _normalize_rel(rel)
            if norm is None:
                continue
            if _is_secret_name(norm):
                skipped_secrets.append(norm)
                continue
            target = self.workspace / norm
            if not target.resolve(strict=False).is_relative_to(self.workspace):
                continue
            if target.is_symlink():
                skipped_symlinks.append(norm)
                continue
            need = True
            if target.is_file():
                cur_data, r_err, _ = _read_regular_nofollow(target, self.max_blob_bytes)
                if r_err is None and cur_data is not None and hashlib.sha256(cur_data).hexdigest() == meta["sha256"]:
                    need = False
            if need:
                data = self._get_blob(meta["sha256"])
                safe_mode = int(meta.get("mode", 0o600)) & 0o777
                atomic_write_0600(target, data, mode=safe_mode)
                restored.append(norm)

        return {
            "snapshot_id": snap_id,
            "restored": restored,
            "removed": removed,
            "skipped_symlinks": skipped_symlinks,
            "skipped_secrets": sorted(set(skipped_secrets)),
        }


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str
    mutating: bool = False
    destructive: bool = False


@dataclass
class HeadlessPolicy:
    max_files_touched: int = 20
    allowed_globs: tuple[str, ...] = ("**", "*")
    forbid_destructive_git: bool = True
    max_iterations: int = 25
    max_cost_usd: float = 2.0


@dataclass
class RunBudgetState:
    iterations: int = 0
    cost_usd: float = 0.0
    files_touched: set[str] = field(default_factory=set)


def _git_subcommand(argv: list[str]) -> str | None:
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok in _GIT_VALUE_FLAGS:
            i += 2
            continue
        if any(tok.startswith(f + "=") for f in _GIT_VALUE_FLAGS if f.startswith("--")):
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return tok
    return None


_CRITICAL_ROOTS = frozenset({"/", "/home", "/etc", "/usr", "/var", "/bin", "/sbin", "/lib", "/lib64", "/boot", "/root", "/opt", "/System", "/Users"})
_INTERP_BINS = frozenset({"node", "perl", "ruby"})
_DESTRUCTIVE_EXEC_BINS = frozenset({"rm", "sh", "bash", "dash", "zsh", "unlink", "mv"})


def _is_interp(exe: str) -> bool:
    low = exe.lower()
    return low.startswith("python") or low in _INTERP_BINS


def _is_sed_inplace(argv: list[str]) -> bool:
    i = 1
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            return False
        if tok in ("-e", "-f"):
            i += 2
            continue
        if tok == "--in-place" or tok.startswith("--in-place="):
            return True
        if tok.startswith("-") and not tok.startswith("--"):
            if "i" in tok[1:]:
                return True
            i += 1
            continue
        break
    return False


def _rm_is_root_destructive(argv: list[str]) -> bool:
    recursive = force = False
    after_dd = False
    targets: list[str] = []
    for tok in argv[1:]:
        if not after_dd and tok == "--":
            after_dd = True
        elif not after_dd and tok.startswith("--"):
            if tok == "--recursive":
                recursive = True
            elif tok == "--force":
                force = True
        elif not after_dd and tok.startswith("-") and tok != "-":
            flags = tok[1:].lower()
            if "r" in flags:
                recursive = True
            if "f" in flags:
                force = True
        else:
            targets.append(tok)
    if not recursive:
        return False
    for tgt in targets:
        raw = tgt.rstrip("/") or "/"
        if raw in ("/", "/*") or tgt == "/*":
            return True
        if tgt.startswith("/"):
            norm = os.path.normpath(tgt)
            if norm in _CRITICAL_ROOTS or (force and norm.rstrip("/") in _CRITICAL_ROOTS):
                return True
            if any(tgt.startswith(r + "/*") for r in _CRITICAL_ROOTS if r != "/"):
                return True
    return False


def _find_exec_destructive(argv: list[str]) -> bool:
    i = 1
    while i < len(argv):
        if argv[i] == "-delete":
            return True
        if argv[i] in ("-exec", "-execdir", "-ok", "-okdir") and i + 1 < len(argv):
            j = i + 1
            sub: list[str] = []
            while j < len(argv) and argv[j] not in (";", "+"):
                sub.append(argv[j])
                j += 1
            if sub:
                sexe = os.path.basename(sub[0])
                if sexe in _DESTRUCTIVE_EXEC_BINS or _is_interp(sexe):
                    return True
            i = j + 1
            continue
        i += 1
    return False


class PlanAndHeadlessGuard:
    """Mechanical plan-mode read-only enforcer & headless --yes blast-radius guard."""

    MUTATING_TOOLS = frozenset({"write_file", "edit_file", "delete_file", "patch_file", "bash"})
    READ_ONLY_TOOLS = frozenset({"read_file", "search_files", "list_dir", "grep", "glob"})

    @staticmethod
    def classify_command(command: str) -> PolicyDecision:
        cmd = (command or "").strip()
        if not cmd:
            return PolicyDecision(True, "empty_command", mutating=False)
        if _DESTRUCTIVE_GIT_RX.search(cmd):
            return PolicyDecision(False, "destructive_git", mutating=True, destructive=True)
        if _SUBSHELL_RX.search(cmd):
            return PolicyDecision(False, "subshell_or_command_substitution", mutating=True)
        if _REDIR_RX.search(cmd):
            return PolicyDecision(False, "shell_redirection", mutating=True)
        if re.search(r"\bfind\b[^\n;&|]*(?:-delete\b|-exec\b|-execdir\b|-ok\b|-okdir\b|-fprint0?\b|-fprintf\b|-fls\b)", cmd):
            return PolicyDecision(False, "find_mutating", mutating=True)
        for segment in _SHELL_SPLIT_RX.split(cmd):
            seg = segment.strip()
            if not seg:
                continue
            try:
                argv = shlex.split(seg)
            except ValueError:
                return PolicyDecision(False, "unparseable_shell", mutating=True)
            if not argv:
                continue
            exe = os.path.basename(argv[0])
            if exe in _WRAPPER_BINS:
                return PolicyDecision(False, f"wrapper_binary:{exe}", mutating=True)
            if exe in _MUTATING_BINS:
                return PolicyDecision(False, f"mutating_binary:{exe}", mutating=True)
            if exe == "sed" and _is_sed_inplace(argv):
                return PolicyDecision(False, "sed_inplace", mutating=True)
            if _is_interp(exe):
                if any(
                    tok in ("-c", "-m", "-e")
                    or (tok.startswith("-") and not tok.startswith("--") and bool(set(tok[1:]) & {"c", "m", "e"}))
                    for tok in argv[1:]
                ):
                    return PolicyDecision(False, f"inline_interpreter:{exe}", mutating=True)
            if exe == "git":
                i = 1
                while i < len(argv):
                    tok = argv[i]
                    if tok == "-c" or tok.startswith("-c") or tok == "--config-env" or tok.startswith("--config-env="):
                        return PolicyDecision(False, "git_config_override", mutating=True)
                    if tok in _GIT_VALUE_FLAGS:
                        i += 2
                        continue
                    if any(tok.startswith(f + "=") for f in _GIT_VALUE_FLAGS if f.startswith("--")):
                        i += 1
                        continue
                    if tok.startswith("-"):
                        i += 1
                        continue
                    break
                sub = _git_subcommand(argv)
                if sub in _GIT_MUTATING_SUBS:
                    rest = set(argv[2:])
                    if sub in ("branch", "tag") and (rest & _GIT_READ_FLAGS) and not (rest & {"-d", "-D", "-m", "-f"}):
                        continue
                    return PolicyDecision(False, f"git_mutating:{sub}", mutating=True)
        return PolicyDecision(True, "read_only_command", mutating=False)

    def check_tool_call(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        mode: str = "plan",
        policy: HeadlessPolicy | None = None,
        state: RunBudgetState | None = None,
        read_only_mcp_tools: frozenset[str] = frozenset(),
        workspace: str | Path | None = None,
    ) -> PolicyDecision:
        if mode not in ("plan", "headless"):
            return PolicyDecision(False, f"unknown_mode:{mode}", mutating=True)
        if state is not None and policy is not None:
            if not math.isfinite(state.cost_usd) or not math.isfinite(policy.max_cost_usd):
                return PolicyDecision(False, "invalid_cost_budget", mutating=True)
            if state.iterations >= policy.max_iterations:
                return PolicyDecision(False, "max_iterations_exceeded", mutating=True)
            if state.cost_usd >= policy.max_cost_usd:
                return PolicyDecision(False, "max_cost_exceeded", mutating=True)

        if mode == "plan":
            if tool_name in self.READ_ONLY_TOOLS:
                return PolicyDecision(True, "plan_read_only_tool")
            if tool_name == "bash":
                return self.classify_command(str(args.get("command", "")))
            if tool_name.startswith("mcp__"):
                if tool_name in read_only_mcp_tools:
                    return PolicyDecision(True, "plan_allowlisted_mcp_read")
                return PolicyDecision(False, "plan_blocks_unclassified_mcp", mutating=True)
            return PolicyDecision(False, f"plan_blocks_tool:{tool_name}", mutating=True)

        # Headless --yes blast-radius enforcement.
        pol = policy or HeadlessPolicy()
        if tool_name == "bash":
            cmd = str(args.get("command", ""))
            if pol.forbid_destructive_git and _DESTRUCTIVE_GIT_RX.search(cmd):
                return PolicyDecision(False, "forbid_destructive_git", mutating=True, destructive=True)
            if re.search(r"(?:shutil\.rmtree|os\.remove|os\.unlink|fs\.rmSync)\s*\(\s*(?:Path\s*\(\s*)?['\"]/(?:['\"]|\*|home|etc|usr|var|bin|sbin|lib|boot|root)", cmd):
                return PolicyDecision(False, "destructive_bash_blocked", mutating=True, destructive=True)
            for segment in _SHELL_SPLIT_RX.split(cmd):
                seg = segment.strip()
                if not seg:
                    continue
                try:
                    argv = shlex.split(seg)
                except ValueError:
                    continue
                if not argv:
                    continue
                exe = os.path.basename(argv[0])
                if exe == "rm" and _rm_is_root_destructive(argv):
                    return PolicyDecision(False, "destructive_bash_blocked", mutating=True, destructive=True)
                if exe == "find" and _find_exec_destructive(argv):
                    return PolicyDecision(False, "destructive_bash_blocked", mutating=True, destructive=True)
            return PolicyDecision(True, "headless_bash_allowed", mutating=True)

        if tool_name in self.MUTATING_TOOLS and "path" in args:
            norm = _normalize_rel(str(args["path"]))
            if norm is None:
                return PolicyDecision(False, "path_escape_blocked", mutating=True)
            if workspace is not None:
                ws_root = Path(workspace).resolve()
                cand = ws_root / norm
                if cand.is_symlink() or not cand.resolve(strict=False).is_relative_to(ws_root):
                    return PolicyDecision(False, "path_symlink_escape_blocked", mutating=True)
            if not any(fnmatch.fnmatch(norm, g) for g in pol.allowed_globs):
                return PolicyDecision(False, f"path_outside_allowed_globs:{norm}", mutating=True)
            if state is not None:
                projected = state.files_touched | {norm}
                if len(projected) > pol.max_files_touched:
                    return PolicyDecision(False, "max_files_touched_exceeded", mutating=True)
                state.files_touched.add(norm)
        return PolicyDecision(True, "allowed", mutating=tool_name in self.MUTATING_TOOLS)


def _glob_prefix(glob_pat: str) -> tuple[str, ...]:
    norm = glob_pat.replace("\\", "/").lstrip("./")
    parts: list[str] = []
    for seg in norm.split("/"):
        if any(ch in seg for ch in "*?["):
            break
        if seg:
            parts.append(seg)
    return tuple(parts)


def _globs_overlap(a: str, b: str) -> bool:
    if a == b:
        return True
    pa, pb = _glob_prefix(a), _glob_prefix(b)
    if pa == pb or pa[: len(pb)] == pb or pb[: len(pa)] == pa:
        return True
    return fnmatch.fnmatch("/".join(pa), b) or fnmatch.fnmatch("/".join(pb), a)


@dataclass(frozen=True)
class SwarmTask:
    task_id: str
    branch: str
    owned_globs: tuple[str, ...]


class SwarmWorktreeGuard:
    """Primary-worktree launch guard, disk admission floor, and hunk collision detector."""

    @staticmethod
    def validate_launch(
        cwd: str | Path,
        tasks: list[SwarmTask],
        *,
        existing_branches: set[str] = frozenset(),
        min_free_bytes: int = 500 * 1024 * 1024,
        min_free_inodes: int = 10_000,
        max_concurrency: int = 4,
    ) -> dict[str, Any]:
        errors: list[str] = []
        root = Path(cwd).resolve()
        for cand in (root, *root.parents):
            gm = cand / ".git"
            if gm.is_file():
                errors.append("must_launch_from_primary_worktree")
                break
            if gm.is_dir():
                break
        if len(tasks) > max_concurrency:
            errors.append(f"concurrency_exceeded:{len(tasks)}>{max_concurrency}")

        st = os.statvfs(str(root))
        free_bytes = st.f_bavail * st.f_frsize
        free_inodes = st.f_favail
        if free_bytes < min_free_bytes:
            errors.append(f"low_disk_bytes:{free_bytes}<{min_free_bytes}")
        if free_inodes < min_free_inodes:
            errors.append(f"low_disk_inodes:{free_inodes}<{min_free_inodes}")

        seen_ids: set[str] = set()
        seen_branches: set[str] = set()
        glob_owners: list[tuple[str, str]] = []
        for t in tasks:
            if t.task_id in seen_ids:
                errors.append(f"duplicate_task_id:{t.task_id}")
            seen_ids.add(t.task_id)
            if t.branch in seen_branches or t.branch in existing_branches:
                errors.append(f"branch_collision:{t.branch}")
            seen_branches.add(t.branch)
            for g in t.owned_globs:
                for prev_glob, prev_task in glob_owners:
                    if prev_task != t.task_id and _globs_overlap(g, prev_glob):
                        errors.append(f"overlapping_glob:{g}:{prev_task}:{t.task_id}")
                glob_owners.append((g, t.task_id))

        return {"ok": not errors, "errors": errors, "free_bytes": free_bytes, "free_inodes": free_inodes}

    @staticmethod
    def detect_collisions(
        hunks_by_worker: dict[str, dict[str, list[tuple[int, int]]]],
        untracked_by_worker: dict[str, set[str]] | None = None,
    ) -> dict[str, Any]:
        hunk_conflicts: list[dict[str, Any]] = []
        file_ranges: dict[str, list[tuple[str, int, int]]] = {}
        for worker, files in sorted(hunks_by_worker.items()):
            for rel, ranges in sorted(files.items()):
                bucket = file_ranges.setdefault(rel, [])
                for start, end in ranges:
                    for other, os_, oe in bucket:
                        if other != worker and start <= oe and os_ <= end:
                            hunk_conflicts.append({
                                "file": rel,
                                "workers": sorted([other, worker]),
                                "ranges": [(os_, oe), (start, end)],
                            })
                    bucket.append((worker, start, end))

        untracked_conflicts: list[dict[str, Any]] = []
        if untracked_by_worker:
            owners: dict[str, list[str]] = {}
            for worker, paths in sorted(untracked_by_worker.items()):
                for rel in sorted(paths):
                    owners.setdefault(rel, []).append(worker)
            for rel, ws in sorted(owners.items()):
                if len(ws) > 1:
                    untracked_conflicts.append({"file": rel, "workers": ws})

        return {
            "ok": not hunk_conflicts and not untracked_conflicts,
            "hunk_conflicts": hunk_conflicts,
            "untracked_conflicts": untracked_conflicts,
        }

    @staticmethod
    def safe_cleanup_plan(
        worktrees: list[dict[str, Any]],
        *,
        allowed_root: str | Path | None = None,
    ) -> dict[str, list[str]]:
        remove: list[str] = []
        preserve: list[str] = []
        clean_caches: list[str] = []
        root_res = Path(allowed_root).resolve() if allowed_root is not None else None
        for wt in worktrees:
            path = Path(str(wt["path"]))
            if path.is_symlink():
                preserve.append(str(path))
                continue
            resolved = path.resolve()
            if root_res is not None and not resolved.is_relative_to(root_res):
                preserve.append(str(path))
                continue
            if wt.get("dirty") or wt.get("unmerged"):
                preserve.append(str(path))
            else:
                remove.append(str(path))
            for cache in sorted(CACHE_DIRS):
                cp = path / cache
                if not cp.is_symlink() and cp.is_dir():
                    clean_caches.append(str(cp))
        return {"remove": remove, "preserve_for_review": preserve, "clean_caches": clean_caches}


class AtomicSessionCheckpointer:
    """0600 atomic checkpoint envelope with CE-EPOCH nonce & SIGINT exit-130 safety."""

    def __init__(self, checkpoint_dir: str | Path, session_id: str, cwd: str | Path, epoch: str | None = None):
        if not isinstance(session_id, str) or not _SESSION_ID_RE.fullmatch(session_id):
            raise ValueError(f"invalid session_id: {session_id!r}")
        self.checkpoint_dir = Path(checkpoint_dir).resolve()
        self.session_id = session_id
        self.cwd = str(Path(cwd).resolve())
        self.epoch = epoch or f"CE-EPOCH-{uuid.uuid4().hex[:12]}"
        self.cancel_requested = False
        self._prev_sigint: Any = None

    def path_for(self) -> Path:
        target = self.checkpoint_dir / f"{self.session_id}.checkpoint.json"
        if not target.resolve(strict=False).is_relative_to(self.checkpoint_dir):
            raise ValueError("checkpoint path escapes checkpoint_dir")
        return target

    def write(self, turn: int, messages: list[dict[str, Any]], *, status: str = "in_progress") -> Path:
        redacted_msgs = [_redact_obj(m) for m in messages]
        envelope = {
            "schema": "frg-ce-e1.session-checkpoint.v1",
            "ce_epoch": self.epoch,
            "session_id": self.session_id,
            "cwd": self.cwd,
            "turn": turn,
            "status": status,
            "updated_at": time.time(),
            "messages": redacted_msgs,
        }
        target = self.path_for()
        atomic_write_0600(target, json.dumps(envelope, sort_keys=True).encode("utf-8"))
        return target

    def load(self) -> dict[str, Any]:
        target = self.path_for()
        raw, err, _ = _read_regular_nofollow(target, MAX_CHECKPOINT_BYTES)
        if err is not None or raw is None:
            raise ValueError(f"checkpoint unreadable: {err}")
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            corrupt = target.with_suffix(".json.corrupt")
            try:
                os.replace(target, corrupt)
            except OSError:
                pass
            raise ValueError(f"checkpoint corrupt (backed up to {corrupt.name}): {exc}") from exc
        if not isinstance(doc, dict) or doc.get("schema") != "frg-ce-e1.session-checkpoint.v1" or not str(doc.get("ce_epoch", "")).startswith("CE-EPOCH-"):
            raise ValueError("checkpoint schema or ce_epoch invalid")
        return doc

    def install_sigint_handler(self, on_cancel: Callable[[], None] | None = None, *, exit_on_cancel: bool = True) -> Any:
        prev = signal.getsignal(signal.SIGINT)
        self._prev_sigint = prev

        def _handler(signum: int, frame: Any) -> None:
            self.cancel_requested = True
            if on_cancel is not None:
                on_cancel()
            if callable(prev):
                prev(signum, frame)
            if exit_on_cancel:
                raise SystemExit(130)

        return signal.signal(signal.SIGINT, _handler)
