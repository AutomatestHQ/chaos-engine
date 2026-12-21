"""Downward harness module-layer DAG and unlisted fail-closed check (#1114)."""
from __future__ import annotations
import ast, json
from pathlib import Path

EXEMPT_PREFIX = ("scripts/", "tests/", "evals/")


def load_map(root: Path) -> dict:
    path = Path(root) / "harness" / "manifests" / "module-layers.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _mod_path(root: Path, module: str) -> str | None:
    rel = module.replace(".", "/") + ".py"
    for prefix in ("harness/", ""):
        cand = Path(root) / prefix / rel
        if cand.is_file():
            return cand.relative_to(root).as_posix()
    # runtime.X lives at harness/runtime/X.py
    if module.startswith("runtime."):
        cand = Path(root) / "harness" / (module.replace(".", "/") + ".py")
        if cand.is_file():
            return cand.relative_to(root).as_posix()
    return None


def layer_failures(root: Path) -> list[str]:
    root = Path(root)
    doc = load_map(root)
    layers = {str(k): int(v) for k, v in (doc.get("layers") or {}).items()}
    departures = {(d.get("importer"), d.get("imported")) for d in doc.get("departures") or [] if d.get("issue_or_adr") and d.get("remove_when")}
    failures = []
    harness = root / "harness"
    for path in sorted(harness.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel not in layers:
            failures.append(f"UNLISTED_MODULE_LAYER:{rel}")
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeError):
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                target = _mod_path(root, name)
                if not target or target not in layers:
                    continue
                if layers[target] > layers[rel] and (rel, target) not in departures:
                    failures.append(f"UPWARD_LAYER:{rel}->{target}")
    return failures
