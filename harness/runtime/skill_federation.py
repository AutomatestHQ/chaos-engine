"""Federated skill index, retired tombstones, hub-pack drift, prune cap (#1036, #1133)."""
from __future__ import annotations
import hashlib, json, os, shutil
from pathlib import Path
RETIRED = (
  "api-integration-testing", "database-testing", "e2e-scenario-orchestration",
  "non-functional-testing", "unit-and-component-testing", "web-e2e-automation",
  "codebase-onboarding", "requirements-intake",
)
PRUNE_CAP = 5
COPY_HOSTS = frozenset({"codex", "cursor", "gemini", "antigravity"})
def file_sha(path: Path) -> str:
  return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def zip_entries(pkg: Path) -> int:
  pkg = Path(pkg)
  seen = set()
  for path in pkg.rglob("*"):
    rel = path.relative_to(pkg)
    seen.add(rel.as_posix())
    for parent in rel.parents:
      if parent.as_posix() != ".":
        seen.add(parent.as_posix())
  return len(seen)
def load_retired(root: Path) -> list[str]:
  path = Path(root) / "harness" / "manifests" / "retired_skills.json"
  data = json.loads(path.read_text(encoding="utf-8"))
  return list(data.get("retired") or [])
def prune_retired(skills_dir: Path, *, dry_run: bool = True) -> dict:
  skills_dir = Path(skills_dir)
  removed, kept = [], []
  for name in RETIRED:
    target = skills_dir / name
    if target.is_dir() and not target.is_symlink():
      removed.append(name)
      if not dry_run:
        shutil.rmtree(target)
    else:
      kept.append(name)
  hubs = [p.name for p in skills_dir.iterdir() if p.is_dir() and p.name not in RETIRED] if skills_dir.is_dir() else []
  return {"removed": removed, "absent": kept, "hubs_untouched": hubs, "dry_run": dry_run}
def emit_host_manifest(dest: Path, host: str, meta: dict | None = None) -> Path | None:
  dest = Path(dest)
  info = {"name": str((meta or {}).get("name") or dest.name), "version": str((meta or {}).get("version") or "1.0.0"), "description": str((meta or {}).get("description") or "ChaosEngine plugin")}
  if host == "codex":
    out = dest / "plugin.json"
  elif host == "cursor":
    out = dest / ".cursor-plugin" / "plugin.json"
  else:
    return None
  out.parent.mkdir(parents=True, exist_ok=True)
  out.write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
  return out
def materialize(src: Path, dest: Path, host: str, *, meta: dict | None = None) -> str:
  dest = Path(dest)
  if dest.is_symlink() or dest.is_file():
    dest.unlink()
  elif dest.exists():
    shutil.rmtree(dest)
  mode = "copy" if host in COPY_HOSTS else "symlink"
  if mode == "copy":
    shutil.copytree(src, dest, symlinks=True)
  else:
    dest.symlink_to(Path(src).resolve(), target_is_directory=True)
  if meta is not None and mode == "copy":
    emit_host_manifest(dest, host, meta)
  return mode
def _check_hub_entry(item: object, base: Path) -> str | None:
  if not isinstance(item, dict):
    return "<invalid-entry>"
  rel = str(item.get("path") or "")
  if not rel or "\\" in rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
    return rel or "<empty-path>"
  path = base / rel
  if path.is_symlink() or not path.resolve().is_relative_to(base) or not path.is_file() or file_sha(path) != item.get("sha256"):
    return rel
  return None
def verify_hub_pack(pack: dict, root: Path) -> list[str]:
  bad, base = [], Path(root).resolve()
  for item in pack.get("resources") or []:
    err = _check_hub_entry(item, base)
    if err is not None:
      bad.append(err)
  for mod in pack.get("modules") or []:
    if not isinstance(mod, dict):
      bad.append("<invalid-module>")
      continue
    nested = mod.get("resources")
    if isinstance(nested, list):
      for item in nested:
        err = _check_hub_entry(item, base)
        if err is not None:
          bad.append(err)
    elif "path" in mod or "sha256" in mod:
      err = _check_hub_entry(mod, base)
      if err is not None:
        bad.append(err)
  return bad
def _rewrite_flat_zip_links(text: str, *, in_references: bool) -> str:
  out = text.replace("../", "" if in_references else "references/")
  if in_references:
    out = out.replace("](references/", "](")
  return out
def prune_orphans(candidates: list[str], *, manifests_ok: bool) -> dict:
  if not manifests_ok:
    return {"aborted": True, "reason": "manifest parse failed", "deleted": []}
  if len(candidates) > PRUNE_CAP:
    return {"aborted": True, "reason": "PRUNE_CAP", "overflow": candidates, "deleted": []}
  return {"aborted": False, "deleted": list(candidates)}
def export_gemini_portable(dest: Path, root: Path | None = None) -> dict:
  dest = Path(dest)
  root = Path(root) if root else Path(__file__).resolve().parents[2]
  if dest.exists():
    shutil.rmtree(dest)
  dest.mkdir(parents=True)
  cards = []
  skills = root / "harness" / "skills"
  if skills.is_dir():
    for skill in sorted(skills.glob("*/SKILL.md")):
      text = skill.read_text(encoding="utf-8")
      desc = ""
      for line in text.splitlines():
        if line.startswith("description:"):
          desc = line.split(":", 1)[1].strip().strip("\"'")
          break
      body = text.split("---", 2)[-1]
      body = _rewrite_flat_zip_links(body, in_references=True)
      cards.append(f"## {skill.parent.name}\n\n{desc}\n\n{body.strip()[:400]}\n")
  (dest / "SKILL.md").write_text(
    '---\nname: "chaos-engine"\ndescription: "Portable hub of harness skills."\nlicense: "MIT"\n---\n\n# Hub\n\nSee [catalog](references/catalog.md).\n',
    encoding="utf-8",
  )
  refs = dest / "references"
  refs.mkdir()
  catalog = _rewrite_flat_zip_links("# Catalog\n\n" + "\n".join(cards), in_references=True)
  (refs / "catalog.md").write_text(catalog, encoding="utf-8")
  text = (dest / "SKILL.md").read_text(encoding="utf-8")
  quoted = all('"' in line for line in text.splitlines() if line.startswith(("name:", "description:", "license:")))
  links_ok = "../" not in text and "../" not in catalog
  return {"entries": zip_entries(dest), "dest": str(dest), "quoted": quoted, "links_ok": links_ok}
def skill_graph_edges(repo: str, slug: str, retired: str = "") -> list[dict]:
  edges = [
    {"rel": "owns_skill", "src": f"repo::{repo}", "dst": f"skill::{repo}::{slug}"},
    {"rel": "routes_to_card", "src": f"skill::{repo}::{slug}", "dst": f"card::{repo}::{slug}/SKILL.md"},
    {"rel": "governs_symbol", "src": f"skill::{repo}::{slug}", "dst": f"{slug}::main"},
  ]
  if retired:
    edges.append({"rel": "supersedes_skill", "src": f"skill::{repo}::{slug}", "dst": f"retired::{retired}"})
  return edges
def skill_impact(anchor: str, citations: list[str]) -> list[str]:
  needle = str(anchor or "")
  return [item for item in citations if needle and needle in item]
def discover(repo_skills: Path, shared_manifest: Path | None) -> list[str]:
  found = [p.name for p in Path(repo_skills).iterdir() if (p / "SKILL.md").is_file()] if Path(repo_skills).is_dir() else []
  if shared_manifest and Path(shared_manifest).is_file():
    try:
      data = json.loads(Path(shared_manifest).read_text(encoding="utf-8"))
      if isinstance(data, dict) and isinstance(data.get("skills"), list):
        found.extend(str(x) for x in data.get("skills") or [])
    except (OSError, ValueError):
      pass
  return sorted(set(found))
def cache_key(head: str, blob: bytes) -> str:
  return hashlib.sha256(head.encode() + blob).hexdigest()
def write_index(skills_dir: Path, dest: Path) -> dict:
  skills_dir = Path(skills_dir)
  rows = []
  if skills_dir.is_dir():
    for skill in sorted(p for p in skills_dir.iterdir() if (p / "SKILL.md").is_file()):
      body = (skill / "SKILL.md").read_bytes()
      rows.append({"name": skill.name, "sha256": hashlib.sha256(body).hexdigest()})
  payload = {"schema": "ce-skill-index.v1", "skills": rows}
  dest = Path(dest)
  dest.parent.mkdir(parents=True, exist_ok=True)
  blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
  dest.write_bytes(blob + b"\n")
  payload["index_sha256"] = hashlib.sha256(blob).hexdigest()
  return payload
