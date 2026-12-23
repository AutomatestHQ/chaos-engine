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
def _check_hub_entry(item: object, base: Path, seen: set[str]) -> str | None:
  if not isinstance(item, dict):
    return "<invalid-entry>"
  raw = item.get("path")
  if not isinstance(raw, str) or not raw:
    return "<invalid-path>"
  if any(ch in raw for ch in ("\\", "\r", "\n", "\x00")) or (len(raw) >= 2 and raw[1] == ":") or Path(raw).is_absolute():
    return raw
  parts = Path(raw).parts
  if not parts or any(part in {"", ".", ".."} for part in parts):
    return raw
  norm = "/".join(parts)
  if norm in seen:
    return norm
  seen.add(norm)
  cur = base
  for part in parts:
    cur = cur / part
    if cur.is_symlink():
      return raw
  sha = item.get("sha256")
  if not isinstance(sha, str) or not cur.resolve().is_relative_to(base) or not cur.is_file() or file_sha(cur) != sha:
    return raw
  return None
def verify_hub_pack(pack: dict, root: Path) -> list[str]:
  if not isinstance(pack, dict):
    return ["<invalid-pack>"]
  bad, base, seen = [], Path(root).resolve(), set()
  resources = pack.get("resources")
  if resources is not None and not isinstance(resources, list):
    bad.append("<invalid-resources>")
  elif isinstance(resources, list):
    for item in resources:
      err = _check_hub_entry(item, base, seen)
      if err is not None:
        bad.append(err)
  modules = pack.get("modules")
  if modules is not None and not isinstance(modules, list):
    bad.append("<invalid-modules>")
  elif isinstance(modules, list):
    for mod in modules:
      if not isinstance(mod, dict):
        bad.append("<invalid-module>")
        continue
      if "resources" in mod and mod.get("resources") is not None:
        nested = mod.get("resources")
        if not isinstance(nested, list):
          bad.append("<invalid-module-resources>")
        else:
          for item in nested:
            err = _check_hub_entry(item, base, seen)
            if err is not None:
              bad.append(err)
      if "path" in mod or "sha256" in mod:
        err = _check_hub_entry(mod, base, seen)
        if err is not None:
          bad.append(err)
  return bad
def _rewrite_flat_zip_links(text: str, *, in_references: bool) -> str:
  import posixpath
  import re as _re
  link_re = _re.compile(r"\]\(([^)\s]+)((?:\s+(?:\"[^\"]*\"|'[^']*'))?)\)")
  def _map_target(m: _re.Match[str]) -> str:
    tgt, title = m.group(1), m.group(2)
    if tgt.startswith("#") or _re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", tgt):
      return m.group(0)
    norm = posixpath.normpath(tgt)
    has_up = norm == ".." or norm.startswith("../") or tgt.startswith("./../")
    if has_up:
      stripped = _re.sub(r"^(?:\.\./)+", "", norm)
      stripped = _re.sub(r"^(?:references/)+", "", stripped)
      return f"]({stripped}{title})" if in_references else f"](references/{stripped}{title})"
    if in_references and norm.startswith("references/"):
      return f"]({_re.sub(r'^(?:references/)+', '', norm)}{title})"
    return m.group(0)
  def _rewrite_line(line: str) -> str:
    out_parts, i, n = [], 0, len(line)
    while i < n:
      if line[i] == "`":
        j = i
        while j < n and line[j] == "`":
          j += 1
        tick = line[i:j]
        end = line.find(tick, j)
        while end != -1 and ((end > 0 and line[end - 1] == "`") or (end + len(tick) < n and line[end + len(tick)] == "`")):
          end = line.find(tick, end + 1)
        if end != -1:
          out_parts.append(line[i : end + len(tick)])
          i = end + len(tick)
          continue
        out_parts.append(tick)
        i = j
        continue
      nxt = line.find("`", i)
      chunk = line[i:] if nxt == -1 else line[i:nxt]
      out_parts.append(link_re.sub(_map_target, chunk))
      i = n if nxt == -1 else nxt
    return "".join(out_parts)
  out, fence = [], ""
  for line in text.splitlines(keepends=True):
    stripped = line.lstrip()
    fm = _re.match(r"^(`{3,}|~{3,})", stripped)
    if fm:
      tok = fm.group(1)
      if not fence:
        fence = tok[0] * len(tok)
      elif stripped.startswith(fence) and stripped.strip(fence[0]).strip() == "":
        fence = ""
      out.append(line)
      continue
    out.append(line if fence else _rewrite_line(line))
  return "".join(out)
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
  catalog = "# Catalog\n\n" + "\n".join(cards)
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
