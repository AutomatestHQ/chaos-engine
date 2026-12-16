#!/usr/bin/env python3
"""Resolve and run a project-local tool."""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

# Cold `entry` skips unused stdlib; importing this file still binds subprocess.
_ENTRY_MAIN = __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "entry"
if _ENTRY_MAIN:
    hashlib = json = re = runpy = shutil = subprocess = None
else:
    import hashlib
    import json
    import re
    import shutil
    import subprocess  # nosec B404 - executes only fixed owned tool names.


def _ce_load_module(module_name: str, path: Path, *, cache: bool = False):
    try:
        from hooks._part_loader import load_module
    except ImportError:
        _here = str(Path(__file__).resolve().parent)
        if _here not in sys.path:
            sys.path.insert(0, _here)
        from hooks._part_loader import load_module
    return load_module(module_name, path, cache=cache)


def runtime_module(root: Path, name: str) -> Path:
    """Prefer runtime/<name> under overlay, harness/, or a flat older tree."""
    root = Path(root)
    for nested in (root / "runtime" / name, root / "harness" / "runtime" / name):
        if nested.is_file():
            return nested
    return root / name


def overlay_file(root: Path, relative: str) -> Path:
    from runtime.repo_layout import harness_root
    path = harness_root(root) / relative
    return path if path.exists() else root / relative


def _runpy(path: Path, run_name: str) -> dict:
    """Load *path* source and exec it under *run_name*. Zip-safe."""
    import zipfile

    source = None
    member_path = str(path)
    try:
        source = path.read_bytes()
    except OSError:
        for parent in path.parents:
            if parent.is_file():
                try:
                    with zipfile.ZipFile(parent) as zf:
                        relative = str(path.relative_to(parent))
                        source = zf.read(relative)
                        member_path = relative
                        break
                except (KeyError, ValueError, zipfile.BadZipFile):
                    continue
    if source is None:
        raise FileNotFoundError(f"script not found: {path}")

    code = compile(source, member_path, "exec")
    namespace: dict = {"__name__": run_name, "__file__": member_path}
    exec(code, namespace)
    return namespace


TOOLS = {"uv", "mempalace", "mempalace-mcp", "graphify", "memory", "memory-mcp"}
MEMORY_ORIGIN_MAIN_TOOLS = frozenset({"memory", "memory-mcp"})
ADVISORY_ORIGIN_MAIN_TOOLS = frozenset({"mempalace", "mempalace-mcp", "graphify"})
DEFAULT_REMOTE = "origin"
FETCH_RETRY_ATTEMPTS = 4
FETCH_RETRY_BASE_SECONDS = 1.0

DEFAULT_BRANCH_FALLBACKS = ("main", "master")
HELP_FLAGS = frozenset({"--help", "-h", "help"})
UPGRADE_USAGE = (
    "usage: tool.py upgrade [--branch BRANCH] [--repository OWNER/REPO] "
    "[--yes] [--allow-dirty] [bootstrap flags...]\n"
    "\n"
    "Upgrade the installed ChaosEngine overlay in place via bootstrap.py."
)
_CAPTURE_STORES = frozenset({"mempalace", "graphify"})


CORE_ENTRY_FILES = ("identity.md", "companions/ethics-card.md", "skills/chaos-engine/SKILL.md")
_COMPANION_FILES = {
    "caveman": "companions/caveman-ultra.md",
    "ponytail": "companions/ponytail-ultra.md",
    "radio_silence": "companions/radio-silence.md",
}
_STOP_PHRASES = (
    ("caveman", ("stop caveman", "--without-caveman")),
    ("ponytail", ("stop ponytail", "--without-ponytail")),
    ("radio_silence", ("stop radio silence", "verbose mode")),
)
_STYLE_MARKERS = {"<!-- caveman -->": "caveman", "<!-- ponytail -->": "ponytail", "<!-- radio silence -->": "radio_silence"}


def stopped_companions(opt_out: str) -> frozenset[str]:
    """Same phrases as hooks/lifecycle.py stopped_companion_names. Entry does not import it."""
    folded = str(opt_out or "").casefold()
    if "normal mode" in folded:
        return frozenset(_COMPANION_FILES)
    return frozenset(name for name, phrases in _STOP_PHRASES if any(p in folded for p in phrases))


def entry_files(opt_out: str = "") -> tuple[str, ...]:
    stopped = stopped_companions(opt_out)
    if stopped >= frozenset(_COMPANION_FILES):
        return CORE_ENTRY_FILES
    return CORE_ENTRY_FILES + ("companions/style-card.md",)


def python_cli() -> str:
    """Operator spelling shared with resolve_command. Windows has no python3.exe."""
    return "py -3" if os.name == "nt" else "python3"


def _up_attr(attr: str, *args, default=None):
    try:
        p = Path(__file__).resolve().parent / "runtime" / "user_paths.py"
        return getattr(_load_runtime_file("user_paths.py"), attr)(*args) if p.is_file() else default
    except (NotImplementedError, OSError, AttributeError):
        return default

def _tool_cli(root: Path | None = None) -> str:
    return ".chaos-engine/tool.py" if root is None or root.name == ".chaos-engine" else _up_attr("tool_cli_for_root", root, default=".chaos-engine/tool.py")

def _stamp_path(root: Path) -> Path:
    return root / "runtime" / "entry-stamp" if root.name == ".chaos-engine" else _up_attr("entry_stamp_path", root, default=root / "runtime" / "entry-stamp")

def _has_stamp_gate(root: Path) -> bool:
    return True if root.name == ".chaos-engine" else bool(_up_attr("is_user_payload_root", root, default=False))


def entry_retrieve(installed_root: Path | None = None) -> str:
    return f'Run `{python_cli()} {_tool_cli(installed_root)} retrieve --store graphify|mempalace "<q>"` before the first broad search; record `retrieve: used` or `skipped(<reason>)`.\n'


def retrieve_refusal(installed_root: Path | None = None) -> str:
    return f'run `{python_cli()} {_tool_cli(installed_root)} retrieve --store graphify|mempalace "<q>"` first'


def entry_full_hint(digest: str, installed_root: Path | None = None) -> str:
    return f"ChaosEngine entry unchanged ({digest}); new conversation, context summary, or cards not in context: run `{python_cli()} {_tool_cli(installed_root)} entry --full`.\n"


def _style_sections(text: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    current = ""
    for line in text.splitlines(keepends=True):
        hit = next((name for marker, name in _STYLE_MARKERS.items() if line.startswith(marker)), "")
        if hit:
            current = hit
            sections[current] = ""
        elif current and line.strip() != "caveman=ultra. ponytail=ultra.":
            sections[current] += line
    return {name: body.strip() for name, body in sections.items()}


def _companion_bundle(installed_root: Path, opt_out: str) -> str:
    """One style card. Stop phrases drop a register independently. A divergent card file still shows."""
    stopped = stopped_companions(opt_out)
    card = overlay_file(installed_root, "companions/style-card.md")
    card_text = card.read_text(encoding="utf-8") if card.is_file() else ""
    sections = _style_sections(card_text) if card_text else {}
    parts = []
    for name, relative in _COMPANION_FILES.items():
        if name in stopped:
            continue
        section = sections.get(name, "")
        path = overlay_file(installed_root, relative)
        file_text = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
        if file_text and file_text not in section:
            body = (section + "\n" + file_text).strip() if section else file_text
        else:
            body = section or file_text
        if body:
            parts.append(f"<!-- {relative} -->\n{body}\n")
    if not parts and card_text.strip() and stopped < frozenset(_COMPANION_FILES):
        parts.append(f"<!-- companions/style-card.md -->\n{card_text.strip()}\n")
    return "\n".join(parts)


def delegate_entry(installed_root: Path) -> str:
    """Identity Truth, the ethics card, and the delegate card. No router."""
    identity = overlay_file(installed_root, "identity.md").read_text(encoding="utf-8")
    start = identity.find("<!-- CHAOSENGINE-IDENTITY-TRUTH:START -->")
    end = identity.find("<!-- CHAOSENGINE-IDENTITY-TRUTH:END -->")
    truth = identity[start:end].strip() if start != -1 and end != -1 else ""
    ethics = overlay_file(installed_root, "companions/ethics-card.md").read_text(encoding="utf-8").strip()
    card = (installed_root / "references" / "delegate-card.md").read_text(encoding="utf-8").strip()
    return "\n\n".join(part for part in (truth, ethics, card) if part) + "\n"


def _context_budget_module(installed_root: Path):
    """Load read-only context-budget module (#495 REQ-1)."""
    for candidate in (
        runtime_module(installed_root, "context_budget.py"),
        runtime_module(Path(__file__).resolve().parent, "context_budget.py"),
    ):
        if candidate.is_file():
            try:
                return _ce_load_module("_ce_tool_context_budget", candidate)
            except Exception:  # nosec B110 - entry must not fail on probe error
                break
    return None


def entry_bundle(installed_root: Path, opt_out: str = "", *, full: bool = False) -> str:
    """#6377: one startup bundle for bots that auto-load nothing (Grok Bot, GPTs)."""
    mod = _context_budget_module(installed_root)
    project = _resolve_invocation_project(installed_root)[0]
    budget_info = mod.detect_context_budget(project) if mod is not None else {
        "enabled": False,
        "line": "context-budget: off (unknown window; set CHAOS_ENGINE_CONTEXT_WINDOW)",
    }
    if budget_info.get("enabled") and mod is not None:
        return mod.small_entry_bundle(installed_root, budget_info, entry_retrieve(installed_root))
    parts = []
    companions = False
    for relative in entry_files(opt_out):
        if relative in _COMPANION_FILES.values() or relative == "companions/style-card.md":
            if not companions:
                rendered = _companion_bundle(installed_root, opt_out)
                if rendered:
                    parts.append(rendered)
                companions = True
            continue
        path = overlay_file(installed_root, relative)
        if path.is_file():
            parts.append(f"<!-- {relative} -->\n{path.read_text(encoding='utf-8').strip()}\n")
    footer_lines = (
        mod.entry_budget_footer(budget_info)
        if mod is not None
        else [str(budget_info.get("line") or "context-budget: off")]
    )
    economy = runtime_module(installed_root, "token_economy.py")
    if economy.is_file():
        module = _ce_load_module("_chaos_engine_token_economy", economy)
        for persona in module.persona_files(installed_root):
            parts.append(f"<!-- persona -->\n{persona.read_text(encoding='utf-8').strip()}\n")
        parts.append(module.receipt(installed_root, stopped=stopped_companions(opt_out)))
        parts.extend(footer_lines)
        return "\n".join(parts)
    parts.extend(footer_lines)
    parts.append(entry_retrieve(installed_root))
    return "\n".join(parts)


def entry_identity_line(installed_root: Path) -> str:
    """Repo-local ChaosEngine git identity outside allowed remotes → one warning line."""
    path = runtime_module(installed_root, "commit_identity.py")
    if not path.is_file():
        # Source-tree layout during development.
        alt = runtime_module(installed_root.parent / "chaos-engine", "commit_identity.py")
        path = alt if alt.is_file() else path
    if not path.is_file():
        return ""
    import importlib.util

    try:
        module = _ce_load_module("_ce_commit_identity_entry", path)
    except Exception:  # nosec B110 - entry must not crash
        return ""
    project = _resolve_invocation_project(installed_root)[0]
    warn = module.entry_identity_warning(project)
    return (warn + "\n") if warn else ""


def _tasks_root() -> Path:
    if override := os.environ.get("CHAOS_ENGINE_TASKS_DIR"):
        return Path(override)
    home_raw = os.environ.get("CHAOS_ENGINE_USER_HOME", "").strip()
    try:
        home = Path(home_raw) if home_raw else Path.home()
    except (RuntimeError, OSError):
        sd = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
        return Path(sd) / "tasks" if sd else Path.cwd() / ".chaos-engine-state" / "tasks"
    return Path(os.environ.get("XDG_STATE_HOME") or str(home / ".local" / "state")) / "chaos-engine" / "tasks"


def _entry_unfinished_fast(project: Path) -> str:
    """Same listing as task_ledger.unfinished_listing, without importing that module."""
    root = _tasks_root()
    if not root.is_dir():
        return ""
    import json

    try:
        stale_days = float(os.environ.get("CHAOS_ENGINE_RESUME_STALE_DAYS") or 7)
    except ValueError:
        stale_days = 7.0
    missing_next = "(missing: rerun checkpoint with --next \"<exact next step>\")"
    now = time.time()
    project_real = os.path.realpath(project)
    rows_out = []
    for path in sorted(root.glob("*.jsonl")):
        parsed = []
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        lines = text.splitlines()
        last_nonempty = next((s for raw in reversed(lines) if (s := raw.strip())), None)
        if last_nonempty:
            try:
                last_row = json.loads(last_nonempty)
                if isinstance(last_row, dict) and last_row.get("step") == "done":
                    continue
            except json.JSONDecodeError:
                pass
        for line in lines:
            try:
                parsed.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        stepped = [row for row in parsed if "step" in row]
        if not stepped or stepped[-1].get("step") == "done":
            continue
        timed = [row for row in parsed if "t" in row]
        if not timed:
            continue
        workdir = ""
        nxt = ""
        for row in reversed(parsed):
            if not workdir and row.get("workdir"):
                workdir = str(row["workdir"])
            if not nxt and row.get("next"):
                nxt = str(row["next"])
            if workdir and nxt:
                break
        if not workdir:
            continue
        wd = os.path.realpath(workdir)
        if not (wd == project_real or wd.startswith(project_real + os.sep) or project_real.startswith(wd.rstrip(os.sep) + os.sep)):
            continue
        last_t = timed[-1]["t"]
        rows_out.append((last_t, path.stem, workdir, nxt or missing_next, now - last_t > stale_days * 86400))
    if not rows_out:
        return ""
    rows_out.sort(key=lambda row: row[0], reverse=True)
    lines = ["Unfinished tasks (run `tool.py resume TASK` first; follow its `Resume at:`):"]
    for last_t, name, _workdir, nxt, stale in rows_out:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last_t))
        tag = " [stale]" if stale else ""
        lines.append(f"- {name}{tag} ({when}): Resume at: {nxt}")
    return "\n".join(lines) + "\n"


def entry_unfinished(installed_root: Path) -> str:
    """#8065 R3: unfinished task checkpoints for this project, newest first ('' when none)."""
    project = _resolve_invocation_project(installed_root)[0] if _has_stamp_gate(installed_root) else Path.cwd()
    return _entry_unfinished_fast(project)


def _load_wake_pack(installed_root: Path):
    """Load runtime/wake_pack.py from the installed root or colocated source tree."""
    candidates = (
        runtime_module(installed_root, "wake_pack.py"),
        runtime_module(Path(__file__).resolve().parent, "wake_pack.py"),
    )
    for path in candidates:
        if path.is_file():
            return _ce_load_module("_chaos_engine_wake_pack", path)
    return None


def _env_memory_project(installed_root: Path) -> Path:
    if installed_root.name in {".chaos-engine", "harness", "chaos-engine"}:
        return installed_root.parent
    return _resolve_invocation_project(installed_root)[0]


def _claude_project_key(root: str) -> str:
    """ASCII twin of wake_pack's ``re.sub(r'[^A-Za-z0-9-]', '-', root)``."""
    return "".join(ch if ("A" <= ch <= "Z" or "a" <= ch <= "z" or ch.isdigit() or ch == "-") else "-" for ch in root)


def _memory_index_present(project: Path) -> bool:
    """shortcut: miss-path of wake_pack.find_memory_index_files, upgrade when that finder grows a root."""
    environ = os.environ
    root = Path(project).resolve()
    candidates: list[Path] = []
    raw_memory_dir = str(environ.get("MEMORY_DIR") or "").strip()
    if raw_memory_dir:
        mem_path = Path(raw_memory_dir)
        candidates.append(mem_path if mem_path.is_file() else mem_path / "MEMORY.md")
    candidates.append(root / ".memory" / "MEMORY.md")
    candidates.append(root / ".claude" / "memory" / "MEMORY.md")
    raw_home = str(environ.get("HOME") or environ.get("USERPROFILE") or "").strip()
    if not raw_home:
        expanded = os.path.expanduser("~")
        if expanded and not expanded.startswith("~"):
            raw_home = expanded
    if raw_home:
        home = Path(raw_home)
        root_text = str(root)
        encoded = (
            _claude_project_key(root_text),
            root_text.replace("\\", "-").replace("/", "-").replace(":", "-"),
        )
        seen: set[str] = set()
        for item in encoded:
            if item in seen:
                continue
            seen.add(item)
            candidates.append(home / ".claude" / "projects" / item / "memory" / "MEMORY.md")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return True
        except OSError:
            continue
    return False


def entry_env_memory(installed_root: Path) -> str:
    """#205: surface OS/shell/tools memory index hints only when entries match (0 bytes otherwise)."""
    try:
        project = _env_memory_project(installed_root)
        if not _memory_index_present(project):
            return ""
        module = _load_wake_pack(installed_root)
        if module is None or not hasattr(module, "env_memory_hints"):
            return ""
        hints = module.env_memory_hints(project)
        return (hints + "\n") if hints else ""
    except Exception:  # nosec B110 - entry must not crash
        return ""


def env_memory_command(installed_root: Path, arguments: list[str]) -> int:
    """`tool.py env-memory [--tools a,b] [--memory-dir DIR]`: print matching MEMORY.md lines (#205)."""
    import argparse

    if arguments and arguments[0] in HELP_FLAGS:
        print(
            "usage: tool.py env-memory [--tools a,b] [--memory-dir DIR] [--project PATH]\n"
            "\n"
            "Print MEMORY.md index entries matching the current OS, shell, and requested tools.\n"
            "Prints nothing (exit 0) when no index exists or no entry matches.\n",
            end="",
        )
        return 0
    parser = argparse.ArgumentParser(prog="tool.py env-memory", add_help=True)
    parser.add_argument("--tools", action="append", default=[], help="Comma-separated tool names")
    parser.add_argument("--memory-dir", default=None, help="Directory containing MEMORY.md")
    parser.add_argument("--project", type=Path, default=None, help="Project directory")
    try:
        args = parser.parse_args(arguments)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    module = _load_wake_pack(installed_root)
    if module is None or not hasattr(module, "env_memory_hints"):
        return 0
    env = dict(os.environ)
    if args.memory_dir:
        env["MEMORY_DIR"] = str(args.memory_dir)
    project = args.project if args.project is not None else _env_memory_project(installed_root)
    hints = module.env_memory_hints(project, env=env, tools=args.tools)
    if hints:
        print(hints)
    return 0


def _load_runtime_file(name: str):
    path = Path(__file__).resolve().parent / "runtime" / name
    return _ce_load_module(f"_ce_tool_{name.replace('.', '_')}", path)


def entry_output(
    installed_root: Path,
    full: bool = False,
    opt_out: str = "",
    *,
    request: str = "",
    project: Path | None = None,
    tier: str = "",
    record: bool = False,
    role: str = "",
) -> str:
    """Installed re-runs print one line while the bundle is unchanged (token economy).

    A small fixture prints the compact tier bundle. This large repo stays on the normal bundle.
    """
    if role == "worker":
        return _load_runtime_file("worker_entry.py").worker_entry_text(installed_root)
    if role == "delegate":
        return delegate_entry(installed_root)
    if request or project is not None or tier:
        ceremony = _load_runtime_file("ceremony_tier.py")
        project_path = Path(project) if project is not None else None
        if tier in ceremony.TIERS:
            decision = {"tier": tier, "reasons": ["explicit tier"]}
        else:
            decision = ceremony.classify_task(request, root=project_path)
        if record and project_path is not None:
            ceremony.record_tier(project_path, decision)
        if decision.get("tier") == "small":
            return ceremony.small_entry_text()
    return (
        _entry_output(installed_root, full, opt_out)
        + entry_env_memory(installed_root)
        + entry_unfinished(installed_root)
    )


def _entry_cli(arguments: list[str]) -> tuple[bool, str, str, str, str, str]:
    full = False
    project = ""
    request = ""
    tier = ""
    role = ""
    rest: list[str] = []
    index = 0
    while index < len(arguments):
        arg = arguments[index]
        if arg == "--full":
            full = True
        elif arg == "--worker":
            role = "worker"
        elif arg == "--project" and index + 1 < len(arguments):
            index += 1
            project = arguments[index]
        elif arg.startswith("--project="):
            project = arg.split("=", 1)[1]
        elif arg == "--request" and index + 1 < len(arguments):
            index += 1
            request = arguments[index]
        elif arg.startswith("--request="):
            request = arg.split("=", 1)[1]
        elif arg == "--tier" and index + 1 < len(arguments):
            index += 1
            tier = arguments[index]
        elif arg.startswith("--tier="):
            tier = arg.split("=", 1)[1]
        elif arg == "--role" and index + 1 < len(arguments):
            index += 1
            role = arguments[index]
        elif arg.startswith("--role="):
            role = arg.split("=", 1)[1]
        else:
            rest.append(arg)
        index += 1
    return full, project, request, tier, " ".join(rest), role


def _memory_save_main(arguments: list[str]) -> int | None:
    outcome = _load_runtime_file("memory_save.py").intercept(arguments)
    if outcome is None:
        return None
    code, out, err = outcome
    if out:
        sys.stdout.write(out)
    if err:
        sys.stderr.write(err)
    return code


def _entry_output(installed_root: Path, full: bool = False, opt_out: str = "") -> str:
    bundle = entry_bundle(installed_root, opt_out, full=full)
    if not _has_stamp_gate(installed_root):
        return bundle
    import hashlib

    digest = hashlib.sha256(bundle.encode("utf-8")).hexdigest()[:12]
    try:
        unchanged = _stamp_path(installed_root).read_text(encoding="utf-8").split(" ", 1)[0].strip() == digest
    except OSError:
        unchanged = False
    identity = entry_identity_line(installed_root)
    if unchanged and not full:
        return identity + entry_full_hint(digest, installed_root)
    write_entry_stamp(installed_root, opt_out, digest)
    return identity + bundle


def write_entry_stamp(installed_root: Path, opt_out: str = "", digest: str = "") -> None:
    """The one load-stamp writer: `entry` (bots) and SessionStart/PreCompact (CLI hooks)."""
    import hashlib

    if not digest:
        digest = hashlib.sha256(entry_bundle(installed_root, opt_out).encode("utf-8")).hexdigest()[:12]
    stamp = _stamp_path(installed_root)
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(f"{digest} {int(time.time())} {opt_out}".rstrip() + "\n", encoding="utf-8")
    except OSError:
        pass


def entry_stamp_time(installed_root: Path) -> int:
    try:
        return int(_stamp_path(installed_root).read_text(encoding="utf-8").split(" ", 2)[1])
    except (OSError, ValueError, IndexError):
        return 0


RETRIEVE_REFUSAL = retrieve_refusal()


def retrieve_owed(installed_root: Path, arguments: list[str]) -> bool:
    """Bot twin of the CLI Stop retrieve gate: a work step needs a retrieve since the last load."""
    if not _has_stamp_gate(installed_root) or len(arguments) < 2 or arguments[1] in {"done", "--budget"} or "--start" in arguments or "--budget" in arguments:
        return False
    gate = installed_root / "hooks" / "retrieve_justification.py"
    if not gate.is_file():
        return False
    module = _ce_load_module("_chaos_engine_justification", gate)
    return not module.retrieved_since(_resolve_invocation_project(installed_root)[0], entry_stamp_time(installed_root))


LOAD_STAMP_MAX_AGE = 40 * 60
LOAD_STAMP_GATED = {"checkpoint", "resume"}
LOAD_STAMP_REFUSAL = "run entry --full"


def load_stamp_fresh(installed_root: Path, now: float | None = None) -> bool:
    """Load-stamp gate: the cards were printed by `entry --full` (or a changed bundle) under 40 min ago."""
    if not _has_stamp_gate(installed_root):
        return True
    try:
        digest, stamped, *phrase = _stamp_path(installed_root).read_text(encoding="utf-8").split(" ", 2)
        age = (time.time() if now is None else now) - int(stamped)
    except (OSError, ValueError):
        return False
    return 0 <= age <= LOAD_STAMP_MAX_AGE and digest == hashlib.sha256(entry_bundle(installed_root, " ".join(phrase).strip()).encode("utf-8")).hexdigest()[:12]


def load_stamp_refusal(installed_root: Path, tool: str) -> str:
    """#7207: say why the stamp is stale and list every step, in order."""
    try:
        digest, stamped, *phrase = _stamp_path(installed_root).read_text(encoding="utf-8").split(" ", 2)
        current = hashlib.sha256(entry_bundle(installed_root, " ".join(phrase).strip()).encode("utf-8")).hexdigest()[:12]
        why = "bundle changed after entry (reinstall?)" if digest != current else "stamp older than 40 min"
    except (OSError, ValueError):
        why = "no entry stamp"
    steps = ["install/repair if doctor is not pass", f"`{_tool_cli(installed_root)} entry --full`"]
    if tool == "checkpoint":
        steps += [retrieve_refusal(installed_root).removesuffix(" first"), f"`{_tool_cli(installed_root)} checkpoint <task> <step> --start --spec PATH`"]
    else:
        steps += [f"`{_tool_cli(installed_root)} {tool} <task>`"]
    return f"{LOAD_STAMP_REFUSAL} ({why}). Order: " + "; then ".join(steps)


MAINTAIN_STASH = "chaos-engine-maintain"
MAINTAIN_RELOAD = (
    "Reload now: re-read `.chaos-engine/skills/chaos-engine/SKILL.md` and both companion "
    "cards (bots without hooks: `tool.py entry`, see references/bot-entry.md).\n"
)


def _bind_runner(runner):
    """Default runner is subprocess.run. Entry leaves subprocess unbound until a git command."""
    if runner is not None:
        return runner
    global subprocess
    if subprocess is None:
        import subprocess as module

        subprocess = module
    return subprocess.run


def _maintain_git(project: Path, *args: str, runner=None) -> subprocess.CompletedProcess:
    return _bind_runner(runner)(  # nosec B603 - fixed Git argv, no shell.
        [_git_executable(), *args], cwd=project, capture_output=True, text=True, check=False
    )


def maintain_sync(project: Path, *, runner=None) -> tuple[bool, str]:
    """Fast-forward the default-branch checkout, keeping tracked edits (#6377)."""
    runner = _bind_runner(runner)
    def git(*args: str) -> subprocess.CompletedProcess:
        return _maintain_git(project, *args, runner=runner)

    branch = default_branch_name(project)
    current = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if current != branch:
        return True, f"sync: skipped (on {current or 'detached HEAD'}, not {branch})"
    # Coordinator 2026-10-31: GnuTLS handshake / non-proper TLS termination on fetch.
    fetch_ok = False
    fetch_detail = ""
    for attempt in range(FETCH_RETRY_ATTEMPTS):
        if attempt:
            time.sleep(FETCH_RETRY_BASE_SECONDS * (2 ** (attempt - 1)))
        fetched = git("fetch", DEFAULT_REMOTE, branch)
        if fetched.returncode == 0:
            fetch_ok = True
            break
        fetch_detail = (fetched.stderr or fetched.stdout or "").strip()
        blob = fetch_detail.upper()
        transient = any(
            marker in blob
            for marker in (
                "GNUTLS",
                "TLS",
                "SSL",
                "UNEXPECTED_EOF",
                "CONNECTION RESET",
                "HTTP/2",
                "RPC FAILED",
                "CURL",
            )
        )
        if not transient and attempt + 1 < FETCH_RETRY_ATTEMPTS:
            # Unknown failure: still retry once more (network blips vary by lib).
            continue
        if not transient:
            break
    if not fetch_ok:
        return False, f"sync: failed (git fetch {DEFAULT_REMOTE} {branch})"
    behind = git("rev-list", "--count", f"HEAD..{DEFAULT_REMOTE}/{branch}").stdout.strip()
    if behind in {"", "0"}:
        return True, "sync: current"
    dirty = bool(git("status", "--porcelain", "--untracked-files=no").stdout.strip())
    if dirty and git("stash", "push", "-m", MAINTAIN_STASH).returncode != 0:
        return False, "sync: failed (could not stash tracked edits)"
    merged = git("merge", "--ff-only", f"{DEFAULT_REMOTE}/{branch}").returncode == 0
    if dirty and git("stash", "pop").returncode != 0:
        return False, f"sync: conflict restoring edits; they stay in `git stash list` ({MAINTAIN_STASH})"
    if not merged:
        return False, f"sync: failed (not a fast-forward of {DEFAULT_REMOTE}/{branch})"
    return True, f"sync: fast-forwarded {behind} commit(s)" + (", edits kept" if dirty else "")


MAINTAIN_UNKNOWN_SOURCE = (
    "maintain: cannot recover the install source from its digest; rerun the install one-liner "
    "(or set CHAOS_ENGINE_REPOSITORY=owner/repository) (#6664)"
)


MAINTAIN_NO_LOCAL_SOURCE = (
    "maintain: this harness was installed from a local source and the project has no "
    "chaos-engine/install.py to reinstall from; rerun the install one-liner (#6757)"
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _origin_repository(project: Path) -> str:
    """`owner/name` of the project's origin remote, or "" when it is not a GitHub remote."""
    try:
        url = _maintain_git(project, "remote", "get-url", DEFAULT_REMOTE).stdout.strip()
    except (OSError, ValueError):
        return ""
    match = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    return match.group(1) if match else ""


def _match_digest(digest: object, candidates: tuple[str, ...], *, fold: bool = False) -> str:
    """First candidate whose sha256 equals the recorded digest, else ""."""
    for candidate in candidates:
        if candidate and _digest(candidate.casefold() if fold else candidate) == digest:
            return candidate
    return ""


INSTALL_SOURCE_RECORD = ".chaos-engine-state/install-source.json"


def _recorded_install_source(project: Path) -> tuple[str, str]:
    """`repository`/`branch` the bootstrap wrote to local, untracked state."""
    import json

    try:
        value = json.loads((project / INSTALL_SOURCE_RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ""
    if not isinstance(value, dict):
        return "", ""
    repository, branch = value.get("repository"), value.get("branch")
    return (repository if isinstance(repository, str) else "",
            branch if isinstance(branch, str) else "")


def recorded_source(source: dict, project: Path) -> tuple[str, str]:
    """Plain `repository`/`branch` win; git-digest installs match candidates by sha256 (#6664).

    A consumer repository's origin is not the harness source, so the source the
    bootstrap recorded in local state is a candidate too; any candidate is used only when
    its digest matches the manifest.
    """
    recorded_repository, recorded_branch = _recorded_install_source(project)
    repository = str(source.get("repository") or "") or _match_digest(
        source.get("repositorySha256"),
        (os.environ.get("CHAOS_ENGINE_REPOSITORY", ""), _origin_repository(project),
         recorded_repository), fold=True)
    branch = str(source.get("branch") or "") or _match_digest(
        source.get("branchSha256"),
        (default_branch_name(project), *DEFAULT_BRANCH_FALLBACKS, recorded_branch))
    return repository, branch


STORES_REFRESH_JOB = "stores-refresh"


def _upgrade_helper(installed_root: Path):
    path = runtime_module(installed_root, "upgrade_helper.py")
    path = path if path.is_file() else Path(__file__).resolve().parent / "runtime" / "upgrade_helper.py"
    return _runpy(path, "_ce_upgrade_helper") if path.is_file() else {}


def maintain_commands(installed_root: Path, project: Path) -> list[list[str]]:
    """Reinstall from the recorded source, then doctor and a stale-store refresh (#906)."""
    import json

    manifest = json.loads((installed_root / "manifest.json").read_text(encoding="utf-8"))
    source = manifest.get("source", {})
    uh = _upgrade_helper(installed_root)
    python = sys.executable if sys.version_info >= (3, 14) else ((uh["discover_or_provision_python_314"](project, auto_install=False) if uh else None) or sys.executable)
    if source.get("kind") == "local":
        try:
            reinstall = local_reinstall_command(project)
            reinstall = [python, *reinstall[1:]] if python != sys.executable and reinstall else reinstall
        except ValueError:
            if not (uh and uh["has_fallback_target"](installed_root)):
                raise
            reinstall = uh["maintain_local_fallback_command"](installed_root, project, python)
    else:
        repository, branch = recorded_source(source, project)
        if not repository:
            raise ValueError(MAINTAIN_UNKNOWN_SOURCE)
        reinstall = [python, str(installed_root / "bootstrap.py"), "--project", str(project), "--repository", repository]
        if branch:
            reinstall += ["--branch", branch]
    return [
        reinstall,
        [python, str(installed_root / "install.py"), "doctor", "--project", str(project)],
        [python, str(installed_root / "tool.py"), "job", "start", STORES_REFRESH_JOB, "--",
         python, str(installed_root / "tool.py"), "stores", "refresh", "--if-stale"],
    ]


def local_reinstall_command(project: Path) -> list[str]:
    """Reinstall a `kind: local` harness from a snapshot of the project's own source (#6757)."""
    snapshot = _runpy(
        Path(__file__).resolve().parent / "runtime" / "repo_layout.py", "_ce_repo_layout"
    )["stage_local_reinstall_snapshot"](project)
    if snapshot is None:
        raise ValueError(MAINTAIN_NO_LOCAL_SOURCE)
    commit = _maintain_git(project, "rev-parse", "HEAD").stdout.strip()
    return [sys.executable, str(snapshot / "install.py"), "install", "--project", str(project),
            "--source", str(snapshot), "--commit", commit]


def refresh_runs_superseded_code(installed_root: Path, project: Path) -> bool:
    """A live stores refresh started before the reinstall replaced stores.py keeps running old code."""
    import json

    lease_path = project / ".chaos-engine-state/jobs" / STORES_REFRESH_JOB / "lease.json"
    stores = runtime_module(installed_root, "stores.py")
    try:
        lease = json.loads(lease_path.read_text(encoding="utf-8"))
        installed_at = stores.stat().st_mtime
    except (OSError, ValueError):
        return False
    if not isinstance(lease, dict) or lease.get("state") != "running":
        return False
    return float(lease.get("started_at") or 0) < installed_at


def maintain(installed_root: Path, *, runner=None) -> int:
    """`tool.py maintain`: sync, reinstall, doctor, refresh, reload (#6377)."""
    runner = _bind_runner(runner)
    project = shared_project_root(_resolve_invocation_project(installed_root)[0])
    ok, summary = maintain_sync(project, runner=runner)
    print(summary)
    if not ok:
        return 1
    effective_root = _resolve_overlay_root(installed_root, project)
    mindset_path = runtime_module(installed_root, "harness_mindset.py")
    if not mindset_path.is_file():
        mindset_path = runtime_module(effective_root, "harness_mindset.py")
    if mindset_path.is_file():
        mindset = _runpy(mindset_path, "_chaos_engine_harness_mindset")
        pruned = mindset["prune_orphaned_host_entries"](project)
        print(f"maintain: pruned {len(pruned['removed'])} orphaned host entries")
        print("maintain: " + mindset["usage_line"](project))
    try:
        commands = maintain_commands(effective_root, project)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    for command in commands:
        if STORES_REFRESH_JOB in command and refresh_runs_superseded_code(effective_root, project):
            print("maintain: restarting stores refresh on the reinstalled code")
            runner([sys.executable, str(effective_root / "tool.py"), "job", "stop", STORES_REFRESH_JOB],
                   cwd=project, check=False)  # nosec B603 - fixed owned argv.
        completed = runner(command, cwd=project, check=False)  # nosec B603 - fixed owned argv.
        if STORES_REFRESH_JOB in command:
            if getattr(completed, "returncode", 0) != 0:
                print(f"maintain: warning: stores refresh not started (already running or failed); "
                      f"check `tool.py job status {STORES_REFRESH_JOB}`", file=sys.stderr)
            else:
                print(f"maintain: stores refresh runs in the background; `tool.py job status {STORES_REFRESH_JOB}`")
            continue
        if completed.returncode != 0:
            print(f"maintain: failed at `{' '.join(command[1:3])}`", file=sys.stderr)
            return completed.returncode or 1
    print(MAINTAIN_RELOAD, end="")
    return 0


def _resolve_overlay_root(installed_root: Path, project: Path) -> Path:
    rl_path = Path(__file__).resolve().parent / "runtime" / "repo_layout.py"
    if rl_path.is_file():
        return _runpy(rl_path, "_ce_repo_layout")["resolve_overlay_root"](installed_root, project)
    return installed_root if (installed_root / "manifest.json").is_file() else (
        project / ".chaos-engine" if (project / ".chaos-engine" / "manifest.json").is_file() else installed_root
    )


def upgrade(installed_root: Path, arguments: list[str], *, runner=None) -> int:
    """`tool.py upgrade`: reinstall overlay or run multi-repo workspace sweep (#184, #906)."""
    if arguments and arguments[0] in HELP_FLAGS:
        print(UPGRADE_USAGE)
        return 0
    runner, uh = _bind_runner(runner), _upgrade_helper(installed_root)
    if "--scan-root" in arguments or any(a.startswith("--scan-root=") for a in arguments):
        if not uh:
            print("upgrade: upgrade_helper missing", file=sys.stderr)
            return 1
        scan_root = next((arguments[i + 1] for i, a in enumerate(arguments) if a == "--scan-root" and i + 1 < len(arguments) and not arguments[i + 1].startswith("-")),
                         next((a.split("=", 1)[1] for a in arguments if a.startswith("--scan-root=")), ""))
        if not scan_root.strip():
            print("upgrade: --scan-root requires a path value", file=sys.stderr)
            return 2
        keeps = tuple(arguments[i + 1] for i, a in enumerate(arguments) if a == "--keep-project" and i + 1 < len(arguments)) + tuple(a.split("=", 1)[1] for a in arguments if a.startswith("--keep-project="))
        out = uh["sweep_workspaces"](Path(scan_root), migrate_to_user="--migrate-to-user" in arguments, keep_projects=keeps, dry_run="--dry-run" in arguments or "-n" in arguments, yes="--yes" in arguments or "--no-input" in arguments, runner=runner)
        print(out if isinstance(out, str) else __import__("json").dumps(out, sort_keys=True))
        return 1 if out.get("failed") or out.get("error") else 0
    given = lambda flag: flag in arguments or any(item.startswith(flag + "=") for item in arguments)
    project = shared_project_root(_resolve_invocation_project(installed_root, arguments)[0])
    bootstrap = uh["select_newest_bootstrap"](installed_root, project) if uh else next((p for p in (installed_root / "bootstrap.py", project / ".chaos-engine" / "bootstrap.py", project / "bootstrap.py") if p.is_file()), None)
    if bootstrap is None:
        print("upgrade: bootstrap.py not found", file=sys.stderr)
        return 1
    import json
    effective_root = _resolve_overlay_root(installed_root, project)
    payload = None
    try: payload = json.loads((effective_root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError): pass
    source = payload["source"] if isinstance(payload, dict) and isinstance(payload.get("source"), dict) else {}
    try: repository, branch = recorded_source(source, project)
    except (OSError, ValueError, subprocess.CalledProcessError): repository, branch = "", ""
    repository = repository or os.environ.get("CHAOS_ENGINE_REPOSITORY") or "ShaftHQ/chaosengine-harness"
    branch = branch or os.environ.get("CHAOS_ENGINE_BRANCH") or "main"
    py = sys.executable if sys.version_info >= (3, 14) else ((uh["discover_or_provision_python_314"](project) if uh else None) or sys.executable)
    cmd = [py, str(bootstrap)]
    if not given("--project"): cmd.extend(["--project", str(project)])
    if not given("--repository") and not given("--source"): cmd.extend(["--repository", repository])
    if not given("--branch") and not given("--commit"): cmd.extend(["--branch", branch])
    cmd.extend(arguments)
    return int(runner(cmd, cwd=project, check=False).returncode)


def tool_help_text() -> str:
    """One usage text for every host. There is no per-host help."""
    names = ", ".join(sorted(TOOLS | {"architect", "retrieve", "entry", "env-memory", "maintain", "upgrade", "self-heal", "update-check", "doctor", "pre-push", "operation-boundary", "dsl", "delegation", "job", "checkpoint", "resume", "delete-check", "backups-watch", "pre-done", "plan", "reflection", "force-push-approve", "output-search", "output-resume", "output-stats", "output-purge", "ethics-check", "supply-chain", "ce-version", "credits", "explore", "vault", "kb", "intake", "guide-video", "learning-session", "lessons", "issues", "local-runtime", "routing", "prompt"}))
    render_fn = _load_help_renderer()
    return render_fn(names)


def _load_help_renderer():
    """Exec harness_index help without re-entering __main__."""
    import zipfile

    here = Path(__file__).resolve()
    member = "runtime/harness_index.py"
    candidate = here.parent / member
    if candidate.is_file():
        source = candidate.read_bytes()
    else:
        with zipfile.ZipFile(here.parent) as package:
            source = package.read(member)
    namespace = {"__name__": "_chaos_engine_render_help", "__file__": member}
    exec(compile(source, member, "exec"), namespace)  # nosec B102 - owned help module
    return namespace["render_tool_help_text"]


def _record_store_output(installed_root: Path, store: str, text: str) -> None:
    path = installed_root / "hooks" / "retrieve_justification.py"
    if path.is_file() and text.strip() and callable(fn := _runpy(path, "chaos_engine_retrieve_justification").get("record_citations")):
        sid = _up_attr("resolve_env_session_id", default="") or None
        fn(shared_project_root(_resolve_invocation_project(installed_root)[0]), store, text, **({"session_id": sid} if sid else {}))


def _git_executable() -> str:
    """Resolve git once to an absolute path (Bandit B607 parity, #6165)."""
    git = shutil.which("git")
    if git is None:
        raise FileNotFoundError("git executable not found on PATH")
    return git


def shared_project_root(project: Path) -> Path:
    """Resolve the primary checkout that owns shared MemPalace / Memory / Graphify state."""
    if not (project / "tools/repository-map/resolve_mempalace.py").is_file():
        return project.resolve()
    git_file = project / ".git"
    if git_file.is_file():
        try:
            pointer = git_file.read_text(encoding="utf-8").strip()
            if pointer.startswith("gitdir: "):
                gitdir = Path(pointer[len("gitdir: ") :].strip())
                if not gitdir.is_absolute():
                    gitdir = (project / gitdir).resolve()
                common_text = (gitdir / "commondir").read_text(encoding="utf-8").strip()
                common = Path(common_text)
                if not common.is_absolute():
                    common = (gitdir / common).resolve()
                return common.parent.resolve()
        except (OSError, ValueError):
            pass
    try:
        completed = subprocess.run(  # nosec B603 - fixed Git query, no shell.
            [_git_executable(), "rev-parse", "--git-common-dir"],
            cwd=project,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return project.resolve()
    common = Path(completed.stdout.strip())
    if not common.is_absolute():
        common = (project / common).resolve()
    return common.parent.resolve()


def default_branch_name(root: Path) -> str:
    """Resolve the remote default branch from origin/HEAD, else a conventional fallback."""
    try:
        git = _git_executable()
        symbolic = subprocess.run(  # nosec B603 - fixed Git query, no shell.
            [git, "symbolic-ref", "--quiet", f"refs/remotes/{DEFAULT_REMOTE}/HEAD"],
            cwd=root, capture_output=True, text=True, check=False,
        ).stdout.strip()
        prefix = f"refs/remotes/{DEFAULT_REMOTE}/"
        if symbolic.startswith(prefix):
            return symbolic[len(prefix):]
        for name in DEFAULT_BRANCH_FALLBACKS:
            probe = subprocess.run(  # nosec B603 - fixed Git query, no shell.
                [git, "rev-parse", "--verify", "--quiet", f"{prefix}{name}"],
                cwd=root, capture_output=True, text=True, check=False,
            )
            if probe.returncode == 0:
                return name
    except (OSError, ValueError):
        # No git or no probe: fall back to the first documented default below.
        pass
    return DEFAULT_BRANCH_FALLBACKS[0]


def default_remote_ref(root: Path) -> str:
    return f"{DEFAULT_REMOTE}/{default_branch_name(root)}"


def sync_fix_next(root: Path) -> str:
    branch = default_branch_name(root)
    # Two lines: PowerShell 5.1 rejects ``&&``.
    return (
        f"git fetch {DEFAULT_REMOTE} {branch}\n"
        f"git merge --ff-only {DEFAULT_REMOTE}/{branch}"
    )


def origin_main_revisions(root: Path) -> tuple[str, str]:
    """Return (HEAD, remote default-branch tip) for the primary checkout."""
    revisions = subprocess.run(  # nosec B603 - fixed Git query, no shell.
        [_git_executable(), "rev-parse", "HEAD", f"refs/remotes/{default_remote_ref(root)}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    if len(revisions) != 2:
        ref = default_remote_ref(root)
        raise ValueError(
            f"primary checkout HEAD and {ref} could not both be resolved "
            f"(not synchronized with {ref}). fix-next: {sync_fix_next(root)}"
        )
    return revisions[0], revisions[1]


QUIET_ENVIRONMENT = {
    "TQDM_DISABLE": "1",
    "HF_HUB_DISABLE_PROGRESS_BARS": "1",
    "TRANSFORMERS_VERBOSITY": "error",
    "TOKENIZERS_PARALLELISM": "false",
}


def quiet_environment(environment: dict[str, str]) -> dict[str, str]:
    """#6179: retrieval output carries answers, not download progress bars."""
    return {**environment, **QUIET_ENVIRONMENT}


def desync_notice_applies(repo: Path) -> bool:
    """#6179: detached session worktrees never see the default-branch desync notice."""
    try:
        completed = subprocess.run(  # nosec B603 - fixed Git query, no shell.
            [_git_executable(), "symbolic-ref", "-q", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return True
    # `symbolic-ref -q` exits 1 only for a detached HEAD; other failures keep the notice.
    return completed.returncode != 1


def origin_main_desync_message(head: str, origin_main: str, root: Path | None = None) -> str:
    """Name HEAD != the default-branch tip and print the fast-forward fix-next (#5591)."""
    root = root or Path.cwd()
    ref = default_remote_ref(root)
    return (
        f"primary checkout HEAD ({head}) != {ref} ({origin_main}) "
        f"(not synchronized with {ref}). fix-next: {sync_fix_next(root)}"
    )


def enforce_tool_origin_main_policy(project: Path, tool: str) -> None:
    """Hard-fail Memory tools when HEAD != the default branch; soft-warn advisory tools."""
    if not (project / "tools/repository-map/resolve_mempalace.py").is_file():
        return
    root = shared_project_root(project)
    head, origin_main = origin_main_revisions(root)
    if head == origin_main:
        return
    message = origin_main_desync_message(head, origin_main, root)
    retrieve = os.environ.get("CHAOS_ENGINE_RETRIEVE") == "1"
    if tool in MEMORY_ORIGIN_MAIN_TOOLS and not retrieve:
        raise ValueError(message)
    if (tool in ADVISORY_ORIGIN_MAIN_TOOLS or retrieve) and desync_notice_applies(project):
        print(f"warning: {message}", file=sys.stderr)


def load_host_controller(installed_root: Path):
    """Load the colocated state classifier without requiring a Python package."""
    path = runtime_module(installed_root, "hosts.py")
    if not path.is_file():
        raise ValueError("ChaosEngine host controller could not be loaded")
    return _runpy(path, "_chaos_engine_runtime_hosts")


def _load_stores(installed_root: Path):
    """Load the colocated store resolver, including a source tree beside tool.py."""
    candidates = (runtime_module(installed_root, "stores.py"), runtime_module(Path(__file__).resolve().parent, "stores.py"))
    for path in candidates:
        if path.is_file():
            return _runpy(path, "_chaos_engine_stores")
    raise ValueError("ChaosEngine store resolver could not be loaded")


def bind_store_invocation(tool: str, invocation: list[str], project: Path, installed_root: Path) -> list[str]:
    """Pin MemPalace and Graphify invocations to the shared repository stores."""
    if tool not in {"mempalace", "mempalace-mcp", "graphify"} or len(invocation) < 2:
        return invocation
    stores = _load_stores(installed_root)
    if tool in {"mempalace", "mempalace-mcp"}:
        try:
            palace = stores["resolve_palace"](project)
        except RuntimeError as error:
            raise ValueError(str(error)) from error
        return [invocation[0], *stores["inject_mempalace_arguments"](invocation[1:], palace)]
    graph_json = stores["resolve_graph_out"](project) / "graph.json"
    return [invocation[0], *stores["inject_graphify_arguments"](invocation[1:], graph_json)]


def search_local_tools(query: str, limit: int = 5, root: Path | None = None) -> list[dict]:
    """Rank harness index, MCP names, and the level-1 catalog. Never more than ``limit``."""
    import json

    project = Path(root) if root is not None else Path(__file__).resolve().parent
    tokens = [token for token in re.findall(r"[a-z0-9]+", query.casefold()) if len(token) > 1]
    _layout = _runpy(Path(__file__).resolve().parent / "runtime" / "repo_layout.py", "_ce_repo_layout")
    _hroot = _layout["harness_root"](project)
    documents: list[dict] = []
    index = Path(_layout["manifest_path"](project, "harness-index.json"))
    if index.is_file():
        try:
            payload = json.loads(index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = {}
        for entry in payload.get("entries") or []:
            if not isinstance(entry, dict):
                continue
            text = " ".join(
                str(entry.get(key) or "") for key in ("name", "description", "path", "kind", "family")
            )
            documents.append(
                {"name": entry.get("name"), "path": entry.get("path"), "source": "harness-index", "text": text}
            )
        for ref in payload.get("references") or []:
            if not isinstance(ref, dict):
                continue
            keywords = " ".join(str(k) for k in (ref.get("keywords") or []))
            text = " ".join(
                str(ref.get(key) or "") for key in ("title", "parent_skill", "path", "kind")
            ) + " " + keywords
            documents.append(
                {
                    "name": ref.get("title") or ref.get("path"),
                    "path": ref.get("path"),
                    "parent_skill": ref.get("parent_skill"),
                    "kind": ref.get("kind") or "skill-reference",
                    "source": "harness-index",
                    "text": text,
                }
            )
    catalog = _hroot / "references" / "level-1-catalog.md"
    if not catalog.is_file():
        catalog = project / ".chaos-engine" / "references" / "level-1-catalog.md"
    if catalog.is_file():
        try:
            lines = catalog.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            stripped = line.strip()
            if stripped:
                documents.append(
                    {"name": stripped[:80], "path": "references/level-1-catalog.md", "source": "catalog", "text": stripped}
                )
    policy = runtime_module(project / "harness" if (project / "harness" / "runtime").is_dir() else project, "mcp_policy.py")
    if not policy.is_file():
        policy = project / "runtime" / "mcp_policy.py"
    if policy.is_file():
        try:
            namespace = _runpy(policy, "_chaos_engine_tool_search")
        except (OSError, RuntimeError, ValueError):
            namespace = {}
        table = namespace.get("EXPECTED_MCP_TOOL_NAMES") or {}
        if isinstance(table, dict):
            for server, names in table.items():
                documents.append({"name": str(server), "path": "runtime/mcp_policy.py", "source": "mcp", "text": str(server)})
                for name in names or []:
                    documents.append(
                        {"name": str(name), "path": "runtime/mcp_policy.py", "source": "mcp", "text": f"{server} {name}"}
                    )
    ranked = []
    for document in documents:
        folded = str(document["text"]).casefold()
        word_counts: dict[str, int] = {}
        for word in re.findall(r"[a-z0-9]+", folded):
            word_counts[word] = word_counts.get(word, 0) + 1
        score = sum(word_counts.get(token, 0) * 3 + folded.count(token) for token in tokens)
        if score <= 0:
            continue
        ranked.append((score, {key: value for key, value in document.items() if key != "text"}))
    ranked.sort(key=lambda item: (-item[0], str(item[1].get("name") or "")))
    return [row for _score, row in ranked[: max(0, int(limit))]]


def tools_command(installed_root: Path, arguments: list[str]) -> int:
    """`tool.py tools search <query> --limit N`."""
    import json

    if not arguments or arguments[0] != "search":
        print("usage: tool.py tools search <query> [--limit N]", file=sys.stderr)
        return 2
    limit = 5
    words: list[str] = []
    pending = arguments[1:]
    index = 0
    while index < len(pending):
        if pending[index] == "--limit" and index + 1 < len(pending):
            limit = int(pending[index + 1])
            index += 2
            continue
        words.append(pending[index])
        index += 1
    project = installed_root.resolve()
    _mp = _runpy(Path(__file__).resolve().parent / "runtime" / "repo_layout.py", "_ce_repo_layout")["manifest_path"]
    if not Path(_mp(project, "harness-index.json")).is_file():
        project = project.parent
    rows = search_local_tools(" ".join(words), limit=limit, root=project)
    print(json.dumps(rows[:limit]))
    return 0


def _resolve_invocation_project(installed_root: Path, arguments: list[str] | None = None) -> tuple[Path, list[str]]:
    rl_path = Path(__file__).resolve().parent / "runtime" / "repo_layout.py"
    if rl_path.is_file():
        return _runpy(rl_path, "_ce_repo_layout")["resolve_invocation_project"](installed_root, arguments)
    resolved = Path(installed_root).resolve()
    proj = resolved.parent if resolved.name in {".chaos-engine", "harness"} else Path.cwd().resolve()
    return proj, list(arguments or ())


def stores_command(installed_root: Path, arguments: list[str]) -> int:
    """Refresh, describe, or schedule the shared MemPalace, Graphify, and Memory stores."""
    stores = _load_stores(installed_root)
    project, remaining = _resolve_invocation_project(installed_root, arguments)
    action = remaining[0] if remaining else ""
    if action in HELP_FLAGS or action == "":
        print("usage: tool.py stores refresh [--if-stale] [--only COMP] [--project DIR] | status | install-schedule")
        return 0 if action in HELP_FLAGS else 2
    if action == "status":
        fresh, message = stores["graph_freshness"](project)
        print(message)
        return 0 if fresh else 1
    if action == "install-schedule":
        print(stores["install_schedule"](project))
        return 0
    if action == "refresh":
        rest = remaining[1:]
        only = {p.strip().casefold() for i, t in enumerate(rest) for p in (rest[i + 1] if t == "--only" and i + 1 < len(rest) else t.split("=", 1)[1] if t.startswith("--only=") else "").split(",") if p.strip()}
        return int(stores["refresh"](project, if_stale="--if-stale" in rest, components=only or None))
    if action == "refresh-registered":
        return int(stores["refresh_registered"]())
    if action == "coverage":
        import json

        print(json.dumps(stores["store_coverage"](project), separators=(",", ":")))
        return 0
    raise ValueError(f"unsupported stores command: {action}")


def mempalace_mcp_arguments(installed_root: Path, arguments: list[str]) -> list[str]:
    """Resolve the one owned palace and return its native MCP arguments."""
    project, _ = _resolve_invocation_project(installed_root)
    extra = ["--mcp", "light"] if arguments in (["--mcp", "light"], ["--mcp=light"]) else []
    if arguments and not extra:
        raise ValueError("MemPalace MCP does not accept host-supplied storage arguments")
    stores = _load_stores(installed_root)
    try:
        palace = stores["resolve_palace"](project)
    except RuntimeError as error:
        raise ValueError(str(error)) from error
    if not palace.is_absolute():
        raise ValueError("MemPalace MCP resolver returned a relative path")
    palace = palace.resolve()
    controller = load_host_controller(installed_root)
    state = controller["mempalace_directory_status"](palace)
    if state.get("status") != "healthy":
        raise ValueError(
            f"MemPalace runtime is {state.get('status', 'unknown')}: "
            f"{state.get('detail', 'operator action required')}"
        )
    backend = stores["mempalace_backend_flag"](palace) if "mempalace_backend_flag" in stores else "sqlite_exact"
    return ["--palace", str(palace), "--backend", str(backend), *extra]


def guard_mempalace_mcp(installed_root: Path, arguments: list[str]) -> None:
    """Compatibility wrapper for callers that only need validation."""
    mempalace_mcp_arguments(installed_root, arguments)


def resolve_command(installed_root: Path, tool: str, arguments: list[str] | None = None) -> list[str]:
    if tool not in TOOLS:
        raise ValueError(f"unsupported ChaosEngine tool: {tool}")
    installed_project = _resolve_invocation_project(installed_root)[0]
    project = shared_project_root(installed_project)
    enforce_tool_origin_main_policy(installed_project, tool)
    path = runtime_module(installed_root, "dependencies.py")
    if not path.is_file():
        cli = python_cli()
        raise ValueError(
            "ChaosEngine dependency controller could not be loaded "
            f"(wiped or incomplete `.chaos-engine` runtime). fix-next: run the ChaosEngine install one-liner from INSTALL.md, then `{cli} .chaos-engine/install.py doctor --project .`"
        )
    controller = _runpy(path, "_chaos_engine_runtime_dependencies")
    return controller["active_dispatch"](project, tool, arguments or [])


def resolve_maven_tools_command(installed_root: Path) -> list[str]:
    """Resolve java + cached jar via hosts discover_maven_tools_runtime (#5782)."""
    controller = load_host_controller(installed_root)
    discover = controller.get("discover_maven_tools_runtime")
    if not callable(discover):
        raise ValueError("maven-tools-mcp runtime discovery is unavailable")
    runtime = discover()
    if runtime is None:
        raise ValueError(
            "maven-tools-mcp cache runtime is absent; install with "
            "`--with-maven-tools` or use docker mode"
        )
    java, jar = runtime
    return [str(java), "-jar", str(jar), "--spring.profiles.active=no-context7"]


# In-process stdlib scripts.
PRODUCTION_RUNTIME = (
    "conformance.py",
    "context_rot.py",
    "deep_research.py",
    "draft_skill_pr.py",
    "external_reflection.py",
    "genai_spans.py",
    "insight_extract.py",
    "intent_converge.py",
    "issue_repository.py",
    "live_task.py",
    "meta_optimize.py",
    "moving_channel_pin.py",
    "profile_installs.py",
    "progress_log.py",
    "prompt_evolve.py",
    "sdlc_flows.py",
    "self_modify.py",
    "session_logs.py",
    "silent_verify.py",
    "trace_recorder.py",
    "windows_py_shim.py",
    "workflow_induce.py",
)


def load_production_runtime(installed_root: Path) -> tuple[str, ...]:
    """Import runtime modules shared by evals and product commands."""
    loaded: list[str] = []
    for name in PRODUCTION_RUNTIME:
        path = runtime_module(installed_root, name)
        if not path.is_file():
            raise FileNotFoundError(path)
        _ce_load_module(f"_ce_prod_{path.stem}", path)
        loaded.append(name)
    return tuple(loaded)


SCRIPT_TOOLS = {
    "dod": "dod.py",
    "usage": "session_token_usage.py",
    "job": "jobs.py",
    "checkpoint": "task_ledger.py",
    "resume": "task_ledger.py",
    "check": "task_ledger.py",
    "loop": "loop_runner.py",
    "delete-check": "delete_guard.py",
    "backups-watch": "backups_watch.py",
    "pre-done": "pre_done_review.py",
    "plan": "plan_cli.py",
    "retro": "retro_cli.py",
    "state": "state_bundle.py",
    "force-push-approve": "force_push_approve.py",
    "output-search": "tool_output_store.py",
    "output-resume": "tool_output_store.py",
    "output-stats": "tool_output_store.py",
    "output-purge": "tool_output_store.py",
    "ethics-check": "rules/ethics_check.py",
    "supply-chain": "supply_chain.py",
    "ce-version": "scripts/ci/ce_version.py",
    "routing": "model_routing.py",
    "prompt": "model_routing.py",
    "test-report": "test_report.py",
    "surefire-watch": "packs/java/maven_tools.py",
    "vault": "domain_vault.py",
    "kb": "domain_vault.py",
    "intake": "intake.py",
    "guide-video": "guide_video.py",
    "credits": "credits.py",
    "stage-gates": "stage_gates.py",
    "learning-session": "learning_session.py",
    "reflection": "hooks/reflection.py",
}


def script_tool(installed_root: Path, tool: str, arguments: list[str]) -> int:
    if tool in LOAD_STAMP_GATED and not load_stamp_fresh(installed_root):
        print(load_stamp_refusal(installed_root, tool), file=sys.stderr)
        return 2
    if tool == "checkpoint" and retrieve_owed(installed_root, arguments):
        print(retrieve_refusal(installed_root), file=sys.stderr)
        return 2
    relative = SCRIPT_TOOLS[tool]
    if "/" in relative:
        module_path = installed_root / relative
        if not module_path.is_file():
            module_path = installed_root.parent / relative
    else:
        module_path = runtime_module(installed_root, relative)
    module = _runpy(module_path, f"_chaos_engine_{tool}")
    if tool == "usage":
        return int(module["main"](["usage", *arguments]))
    if tool in {"checkpoint", "resume", "check", "output-search", "output-resume", "output-stats", "output-purge"}:
        return int(module["main"](arguments, tool))
    if tool == "routing":
        return int(module["main_routing"](arguments, installed_root))
    if tool == "prompt":
        return int(module["main_prompt"](arguments, installed_root))
    return int(module["main"](arguments))


def upstream_issues_text(installed_root: Path) -> str:
    """Return the issue URL and safe gh commands for filing a harness bug."""
    _ir = runtime_module(installed_root, "issue_repository.py")
    if _ir.is_file():
        repo = _runpy(_ir, "_chaos_engine_issue_repo")["HARNESS_REPO"]
    else:
        repo = "ShaftHQ/chaosengine-harness"
    url = f"https://github.com/{repo}/issues"
    return (
        f"Issue tracker: {url}\n"
        "\n"
        "Safe POSIX command (runs outside consumer hook root):\n"
        '(cd "${TMPDIR:-/tmp}" && gh issue create --repo '
        f'{repo}'
        ' --title \'<short cause>\' --body-file /tmp/ce-issue.md)\n'
        "\n"
        "Safe Windows PowerShell command (runs outside consumer hook root):\n"
        f'Push-Location $env:TEMP; try {{ gh issue create --repo {repo} '
        "--title \'<short cause>\' --body-file \"$env:TEMP\\ce-issue.md\" }} finally {{ Pop-Location }}"
    ) + "\n"


def _dispatch_core(installed_root: Path, tool: str, arguments: list[str]) -> int | None:
    if tool in {"issues", "upstream-issues"}:
        if arguments and arguments[0] in {"--help", "-h"}:
            print("usage: tool.py issues")
            return 0
        if arguments:
            print("usage: tool.py issues", file=sys.stderr)
            return 2
        print(upstream_issues_text(installed_root), end="")
        return 0
    if tool == "memory":
        handled = _memory_save_main(arguments)
        if handled is not None:
            return handled
    if tool == "hooks":
        from runtime.hooks_cli import main as hooks_main
        return hooks_main(arguments)
    if tool == "brain":
        if arguments[:1] == ["skill"]:
            from runtime.skill_brain_index import main_brain_skill
            return main_brain_skill(arguments[1:])
        from runtime.brain_cli import main as brain_main
        return brain_main(arguments)
    if tool == "dsl":
        from runtime.skill_overrides import main_dsl
        return main_dsl(arguments)
    if tool == "pr" and arguments[:1] == ["watch"]:
        from runtime.pr_watch import main as pr_main
        return pr_main(arguments[1:])
    if tool == "delegation" and arguments[:1] == ["report"]:
        from runtime.delegation_receipt import main as receipt_main
        return receipt_main(arguments[1:])
    if tool == "architect":
        path = runtime_module(installed_root, "architect_escalation.py")
        if path is None:
            print("architect_escalation.py missing from installed core", file=sys.stderr)
            return 1
        return int(_runpy(path, "_chaos_engine_architect_escalation")["main"](arguments, installed_root=installed_root))
    if tool == "entry":
        from runtime.brain_cli import entry_command
        return entry_command(installed_root, arguments, _runpy, runtime_module, _load_stores, _entry_cli, entry_output)
    if tool == "env-memory":
        return env_memory_command(installed_root, arguments)
    if tool == "maintain":
        if arguments and arguments[0] in HELP_FLAGS:
            print("usage: tool.py maintain")
            return 0
        if arguments:
            print("usage: tool.py maintain", file=sys.stderr)
            return 2
        return maintain(installed_root)
    if tool == "upgrade":
        return upgrade(installed_root, arguments)
    if tool in {"pre-push", "operation-boundary"}:
        if arguments and arguments[0] in HELP_FLAGS:
            print(f"usage: tool.py {tool} [--explain] [--json] [--project DIR]")
            return 0
        raw_project, rem = _resolve_invocation_project(installed_root, arguments)
        proj = shared_project_root(raw_project)
        policy_path = overlay_file(installed_root, "rules/operation_boundary_pkg/policy.py")
        if not policy_path.is_file():
            policy_path = installed_root.parent / "harness" / "rules" / "operation_boundary_pkg" / "policy.py"
        if not policy_path.is_file():
            print("operation_boundary_pkg/policy.py missing", file=sys.stderr)
            return 1
        boundary_path = overlay_file(installed_root, "rules/operation_boundary.py")
        if not boundary_path.is_file():
            boundary_path = installed_root.parent / "harness" / "rules" / "operation_boundary.py"
        bmod = _ce_load_module("_chaos_engine_operation_boundary_cli", boundary_path)
        cli_fn = getattr(bmod, "explain_pre_push_cli", None)
        if cli_fn is None:
            policy_mod_name = getattr(getattr(bmod, "disk_blocks", None), "__module__", "")
            policy_mod = sys.modules.get(policy_mod_name) if policy_mod_name else None
            cli_fn = getattr(policy_mod, "explain_pre_push_cli", None)
        if callable(cli_fn):
            return int(cli_fn(proj, tool, rem))
        explain_fn = getattr(bmod, "explain_pre_push", None)
        if not callable(explain_fn):
            print("explain_pre_push unavailable", file=sys.stderr)
            return 1
        report = explain_fn(proj)
        print(json.dumps(report, sort_keys=True) if "--json" in rem else f"{tool}: {'pass' if report.get('ok') else 'fail'} (root={report.get('root')})")
        return 0 if report.get("ok") else 1
    if tool == "self-heal":
        raw_project, rem = _resolve_invocation_project(installed_root, arguments)
        p = runtime_module(installed_root, "git_hooks.py")
        return int(_runpy(p, "_chaos_engine_git_hooks")["self_heal_cli"](shared_project_root(raw_project), rem, runtime_module(installed_root, "secret_guard.py"))) if p.is_file() else 1
    if tool == "doctor":
        raw_project, rem = _resolve_invocation_project(installed_root, arguments)
        proj = shared_project_root(raw_project)
        rc = 0
        for inst in (installed_root / "install.py", installed_root.parent / "installer" / "install.py"):
            if inst.is_file():
                rc = subprocess.call([sys.executable, str(inst), "doctor", "--project", str(proj), *rem])  # nosec B603
                break
        pane_mod = runtime_module(installed_root, "plan_pane.py")
        if pane_mod.is_file():
            try:
                line = _ce_load_module("_chaos_engine_plan_pane_doc", pane_mod).doctor_line(proj)
                if line:
                    print(line)
            except Exception:
                pass
        return rc
    if tool == "update-check":
        raw_project, rem = _resolve_invocation_project(installed_root, arguments)
        p = runtime_module(installed_root, "update_check.py")
        return int(_ce_load_module("_chaos_engine_update_check_cli", p).update_check_cli(installed_root, shared_project_root(raw_project), rem)) if p.is_file() else 0
    if tool == "delegation":
        from runtime.delegation_cli import main as delegation_main
        return delegation_main(arguments, installed_root=installed_root)
    if tool == "tools":
        return tools_command(installed_root, arguments)
    if tool == "siblings":
        if not arguments:
            print("usage: tool.py siblings nightly-failure:<workflow>", file=sys.stderr)
            return 2
        mindset = _runpy(runtime_module(installed_root, "harness_mindset.py"), "_chaos_engine_harness_mindset")
        signature = arguments[0]
        print(mindset["sibling_tracker_query"](signature))
        rows = mindset["sibling_trackers"](signature)
        if rows:
            import json

            print(json.dumps(rows, sort_keys=True))
        return 0
    if tool in SCRIPT_TOOLS:
        return script_tool(installed_root, tool, arguments)
    if tool == "retrieve" and ("--store=skills" in arguments or any(arguments[i] == "--store" and i + 1 < len(arguments) and arguments[i + 1] == "skills" for i in range(len(arguments)))):
        from runtime.skill_brain_index import main_retrieve_skills
        return main_retrieve_skills(arguments)
    if tool in {"verify-turn", "explore", "retrieve", "mcp", "perspectives", "skill-sync", "git-consolidate-plan", "signoff-verify", "freeze"}:
        mod_name = {"verify-turn": "verify_turn.py", "explore": "explore.py", "retrieve": "retrieve.py", "mcp": "mcp_cli.py", "perspectives": "perspectives.py", "skill-sync": "skill_sync.py", "git-consolidate-plan": "git_consolidate.py", "signoff-verify": "signoff_verify.py", "freeze": "scope_freeze.py"}[tool]
        path = runtime_module(installed_root, mod_name)
        if not path.is_file():
            print(f"{mod_name} missing from installed core", file=sys.stderr)
            return 1
        return int(_runpy(path, f"_chaos_engine_{mod_name[:-3]}")["main"](arguments))
    if tool == "stores":
        return stores_command(installed_root, arguments)
    if tool == "lessons":
        path = runtime_module(installed_root, "org_lessons.py")
        if not path.is_file():
            print("org_lessons.py missing from installed core", file=sys.stderr)
            return 1
        module = _runpy(path, "_chaos_engine_org_lessons")
        return int(module["main"](arguments, project=shared_project_root(_resolve_invocation_project(installed_root)[0])))
    if tool == "local-runtime":
        runtime_module_path = Path(__file__).resolve().parent / "runtime" / "harness_index.py"
        fn = _runpy(runtime_module_path, "_chaos_engine_lr_dispatch")["local_runtime_dispatch"]
        return fn(arguments)
    return None


def _dispatch_process(installed_root: Path, tool: str, arguments: list[str]) -> int:
    if tool == "mempalace-mcp":
        arguments = mempalace_mcp_arguments(installed_root, arguments)
    if tool == "maven-tools-mcp":
        command = resolve_maven_tools_command(installed_root)
        environment = quiet_environment(os.environ.copy())
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.call([*command, *arguments], env=environment, cwd=shared_project_root(_resolve_invocation_project(installed_root)[0]))  # nosec B603
    command = resolve_command(installed_root, tool, arguments)
    environment = quiet_environment(os.environ.copy())
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    invocation = (
        command
        if isinstance(command, list)
        else [str(command), *arguments]  # Compatibility for injected legacy tests.
    )
    project = shared_project_root(_resolve_invocation_project(installed_root)[0])
    invocation = bind_store_invocation(tool, invocation, project, installed_root)
    if tool in _CAPTURE_STORES:
        completed = subprocess.run(  # nosec B603
            invocation, env=environment, cwd=project, capture_output=True, text=True, check=False
        )
        text_out = completed.stdout
        if os.environ.get("CHAOS_ENGINE_RETRIEVE") == "1" and tool in {"graphify", "mempalace"}:
            mode = os.environ.get("CHAOS_ENGINE_TOKEN_BUDGET", "balanced").strip().casefold().replace("_", "-")
            cap = {"ultra-lean": 800, "lean": 800, "balanced": 1500, "default": 1500, "deep": 2500}.get(mode, 1500)
            raw = text_out.encode("utf-8")
            if len(raw) > cap:
                text_out = raw[:cap].decode("utf-8", errors="ignore")
        sys.stdout.write(text_out)
        sys.stderr.write(completed.stderr)
        if completed.returncode == 0:
            try:
                _record_store_output(installed_root, tool, completed.stdout + "\n" + completed.stderr)
            except (OSError, RuntimeError, ValueError):
                # The store text already printed. A ledger write must not hide it.
                pass
        return completed.returncode
    return subprocess.call(invocation, env=environment, cwd=project)  # nosec B603


def _configure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if callable(getattr(stream, "reconfigure", None)):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass


def _dispatch_any(installed_root: Path, tool: str, arguments: list[str]) -> int:
    local = _dispatch_core(installed_root, tool, arguments)
    return local if local is not None else _dispatch_process(installed_root, tool, arguments)


def main() -> int:
    _configure_utf8_streams()
    installed_root = Path(__file__).resolve().parent
    rl_path = installed_root / "runtime" / "repo_layout.py"
    if rl_path.is_file():
        return _runpy(rl_path, "_ce_repo_layout")["run_with_leading_project"](installed_root, sys.argv[1:], HELP_FLAGS, tool_help_text, _dispatch_any)
    if len(sys.argv) < 2:
        print("usage: tool.py <tool|retrieve> [args...]\ntry: tool.py --help", file=sys.stderr)
        return 2
    if sys.argv[1] in HELP_FLAGS:
        print(tool_help_text(), end="")
        return 0
    try:
        return _dispatch_any(installed_root, sys.argv[1], sys.argv[2:])
    except (OSError, RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
