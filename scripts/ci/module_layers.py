"""Downward harness module-layer DAG and unlisted fail-closed check (#1114)."""
from __future__ import annotations
import ast, json
from pathlib import Path
EXEMPT_PREFIX = ("scripts/", "tests/", "evals/")
def load_map(root: Path) -> dict:
  path = Path(root) / "harness" / "manifests" / "module-layers.json"
  return json.loads(path.read_text(encoding="utf-8"))
def _mod_path(root: Path, module: str, importer: Path | None = None, level: int = 0) -> str | None:
  if level > 0 and importer is not None:
    base = importer.parent
    for _ in range(level - 1):
      base = base.parent
    parts = module.split(".") if module else []
    cands = (base.joinpath(*parts).with_suffix(".py"), base.joinpath(*parts, "__init__.py")) if parts else (base / "__init__.py",)
    for cand in cands:
      if cand.is_file() and cand.resolve().is_relative_to(root.resolve()):
        return cand.relative_to(root).as_posix()
    return None
  rel = module.replace(".", "/")
  for prefix in ("harness/", ""):
    for suffix in (".py", "/__init__.py"):
      cand = Path(root) / prefix / (rel + suffix)
      if cand.is_file():
        return cand.relative_to(root).as_posix()
  return None
def layer_failures(root: Path) -> list[str]:
  root = Path(root)
  if not (root / "harness" / "manifests" / "module-layers.json").is_file():
    return ["MISSING_MODULE_LAYERS_MANIFEST"]
  doc = load_map(root)
  layers = {str(k): int(v) for k, v in (doc.get("layers") or {}).items()}
  departures = {(d.get("importer"), d.get("imported")) for d in doc.get("departures") or [] if d.get("issue_or_adr") and d.get("remove_when")}
  failures = []
  for path in sorted((root / "harness").rglob("*.py")):
    rel = path.relative_to(root).as_posix()
    if rel not in layers:
      failures.append(f"UNLISTED_MODULE_LAYER:{rel}")
      continue
    try:
      tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
      continue
    targets: list[str] = []
    for node in ast.walk(tree):
      if isinstance(node, ast.Import):
        targets += [t for a in node.names if (t := _mod_path(root, a.name))]
      elif isinstance(node, ast.ImportFrom):
        if t := _mod_path(root, node.module or "", path, node.level):
          targets.append(t)
        for a in node.names:
          sub = f"{node.module}.{a.name}" if node.module else a.name
          if t := _mod_path(root, sub, path, node.level):
            targets.append(t)
      elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        fn = node.func.attr if isinstance(node.func, ast.Attribute) else (node.func.id if isinstance(node.func, ast.Name) else "")
        if fn == "import_module" and (t := _mod_path(root, node.args[0].value)):
          targets.append(t)
    for target in dict.fromkeys(targets):
      if target in layers and layers[target] > layers[rel] and (rel, target) not in departures:
        failures.append(f"UPWARD_LAYER:{rel}->{target}")
  return failures
