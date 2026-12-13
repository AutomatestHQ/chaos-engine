"""Research-receipt shims for hosts that can read a project file before the hook gate (#6218).

Cursor and OpenCode have a hook runtime. This shim still opens a pending
receipt at `.chaos-engine-state/research-receipt.md` before the host's first
project read. It never blocks, never overwrites an existing receipt, and never
fills the `retrieve:` field: the agent still records `used`, `skipped(<reason>)`
or `exempt(harness)`, and the Learning Session keeps flagging a pending one.

    ensure  --host cursor|opencode|antigravity|copilot-cloud [--project DIR]   (Cursor: JSON on stdin)
    install --host cursor|opencode|antigravity [--project DIR]

The installer wires these automatically for detected hosts (#6230).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader


def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)


def _load_instruction_only_hosts() -> tuple[str, ...]:
    """Derive instruction-only host ids via AST from canonical ``runtime/install_options.py`` (#846)."""
    import ast

    here = Path(__file__).resolve()
    for path in (
        here.parents[1] / "runtime" / "install_options.py",
        here.parents[2] / "runtime" / "install_options.py",
    ):
        if path.is_file():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in tree.body:
                    if isinstance(node, ast.Assign):
                        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                        val = node.value
                    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                        names = [node.target.id]
                        val = node.value
                    else:
                        continue
                    if "INSTRUCTION_ONLY_HOST_IDS" in names:
                        raw = ast.literal_eval(val)
                        hosts = tuple(h for h in raw if h != "independent-bot")
                        if hosts:
                            return hosts
            except Exception:
                continue
    return ("grok-bot", "openbot")


SINK = ".chaos-engine-state/research-receipt.md"
SHIM_HOSTS = ("cursor", "opencode", "antigravity")
# Copilot cloud has no project hook file; its setup-steps job runs `ensure` (#6218).
SETUP_STEP_HOSTS = ("copilot-cloud",)
INSTRUCTION_ONLY = _load_instruction_only_hosts()
CURSOR_HOOKS = ".cursor/hooks.json"
CURSOR_EVENTS = ("beforeReadFile", "beforeShellExecution")
SHIM_RELATIVE = ".chaos-engine/hooks/receipt_shim.py"
STEPS = (
    "Read live files and current instructions.",
    "Load the routed skill and directly required references.",
    "Native Memory: used, or the irrelevance reason.",
    "MemPalace: used, skipped with a reason, or degraded.",
    "Graphify: used with live-verified paths, or the irrelevance reason.",
    "Online research: source URLs and date.",
    "Compare approaches; steelman the rejected one.",
    "Plan and deferred consolidated proof commands.",
)


def _python_command() -> str:
    return "py -3" if os.name == "nt" else "python3"


def receipt_template(host: str, opened: str) -> str:
    lines = ["# Research receipt", "", f"host: {host}", f"opened: {opened}", ""]
    lines += [f"{index}. [ ] {step}" for index, step in enumerate(STEPS, start=1)]
    lines += [
        "",
        "Replace the pending line with used, skipped(<reason>) or exempt(harness).",
        "retrieve: pending",
        "",
    ]
    return "\n".join(lines)


def ensure_receipt(project: Path, host: str) -> bool:
    """Create the pending receipt when absent. Returns True when it was created."""
    sink = project / SINK
    if sink.exists() or sink.is_symlink():
        return False
    sink.parent.mkdir(parents=True, exist_ok=True)
    opened = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    try:
        with sink.open("x", encoding="utf-8") as handle:
            handle.write(receipt_template(host, opened))
    except FileExistsError:
        return False
    return True


def _project_from_payload(raw: str, fallback: Path) -> Path:
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return fallback
    roots = payload.get("workspace_roots") if isinstance(payload, dict) else None
    if isinstance(roots, list) and roots and isinstance(roots[0], str):
        return Path(roots[0])
    return fallback


def cursor_hooks(existing: dict[str, object]) -> dict[str, object]:
    """Merge the shim into a Cursor hooks document without touching other hooks."""
    command = f"{_python_command()} {SHIM_RELATIVE} ensure --host cursor"
    document = dict(existing) if isinstance(existing, dict) else {}
    document.setdefault("version", 1)
    hooks = document.get("hooks")
    hooks = dict(hooks) if isinstance(hooks, dict) else {}
    for event in CURSOR_EVENTS:
        entries = [entry for entry in hooks.get(event, []) if not _is_shim_entry(entry)]
        entries.append({"command": command, "timeout": 10})
        hooks[event] = entries
    document["hooks"] = hooks
    return document


def _load_surfaces():
    """Load the sibling surface writer while the core tree is still on disk.

    Uninstall loads this module, then deletes ``.chaos-engine``. A later
    import would look for ``runtime`` after that directory is gone.
    Load by file path so a consumer overlay on sys.path cannot shadow it.
    """
    root = Path(__file__).resolve().parents[1]
    path = root / "runtime" / "hook_surfaces.py"
    module = _ce_load_module("ce_receipt_shim_surfaces", path)
    return module


_SURFACES = _load_surfaces()


def _surfaces():
    return _SURFACES


def install(project: Path, host: str) -> Path:
    """Write the shared-guard surface. Cursor, OpenCode, and Antigravity."""
    surfaces = _surfaces()
    if host == "cursor":
        return surfaces.install_cursor(project)
    if host == "antigravity":
        return surfaces.install_antigravity(project)
    return surfaces.install_opencode(project)


def _is_shim_entry(entry: object) -> bool:
    return isinstance(entry, dict) and "receipt_shim.py" in str(entry.get("command", ""))


def uninstall(project: Path, host: str) -> bool:
    """Remove only what `install` wrote (#6230). Returns True when something changed."""
    surfaces = _surfaces()
    if host == "opencode":
        return surfaces.uninstall_opencode(project)
    if host == "antigravity":
        return surfaces.uninstall_antigravity(project)
    return surfaces.uninstall_cursor(project)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("ensure", "install"))
    parser.add_argument("--host", required=True)
    parser.add_argument("--project", type=Path)
    args = parser.parse_args(argv)
    host = args.host.strip().casefold()
    if host in SETUP_STEP_HOSTS and args.command == "install":
        print(f"{host} is wired by its setup step; run `ensure` there", file=sys.stderr)
        return 2
    if host not in SHIM_HOSTS + SETUP_STEP_HOSTS:
        reason = "instruction-only" if host in INSTRUCTION_ONLY else "unsupported"
        print(f"{host} is {reason}; no receipt shim ships for it", file=sys.stderr)
        return 2
    if args.command == "install":
        print(install((args.project or Path.cwd()).resolve(), host))
        return 0
    # Only the Cursor hook sends a JSON payload; any other host would wait on an open pipe (#6234).
    reads_payload = host == "cursor" and sys.stdin is not None and not sys.stdin.isatty()
    raw = sys.stdin.read() if reads_payload else ""
    project = args.project or _project_from_payload(raw, Path.cwd())
    try:
        ensure_receipt(project.resolve(), host)
    except OSError:
        pass  # Never block the host on a receipt write.
    if host == "cursor":
        print(json.dumps({"permission": "allow"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
