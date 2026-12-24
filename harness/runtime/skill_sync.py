#!/usr/bin/env python3
"""Bidirectional privacy-gated skill sync (`tool.py skill-sync`, #710)."""
from __future__ import annotations
import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any
from runtime import client_name_scrub
from runtime.skill_federation import RETIRED as _RETIRED_SKILLS
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_MACHINE_PATH_RE = re.compile(r"(?:/workspace/(?!research/generalized-)(?=[A-Za-z0-9_-])|/home/(?=[A-Za-z0-9_-])|/Users/(?=[A-Za-z0-9_-])|[A-Za-z]:\\Users\\(?=[A-Za-z0-9_-]))")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|invalid|org)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SECRET_RE = re.compile(r"(?:ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+PRIVATE KEY-----)")
_NON_COMMERCIAL_RE = re.compile(r"\b(?:non[-_\s]?commercial|cc-by-nc|proprietary|all rights reserved)\b", re.IGNORECASE)
_FM_NAME_RE = re.compile(r"(?m)^name:\s*(.+?)\s*$")
_FM_LICENSE_RE = re.compile(r"(?m)^license:\s*(.+?)\s*$")
_SLUG_ALIASES: dict[str, str] = {
    "architecture": "architect",
    "subagent-orchestration": "kanban",
    "verification-loop": "ci-cd",
    "github-backlog-groomer": "work-item",
    "github-issue-creator": "work-item",
    "github-pr-ci-triage": "ci-cd",
    "chaosengine-arch-epic": "architect",
    "chaosengine-mega-pr-prompt": "kanban",
}
def import_skills_and_additive_references(
    import_from: Path,
    dest_root: Path,
    names: set[str],
    ref_stems: set[str],
    *,
    dry_run: bool = False,
    blocked: bool = False,
) -> tuple[list[str], list[str]]:
    """Import brand-new skills with SKILL.md AND additive references/*.md into existing canonical skills,
    never creating orphan directories without SKILL.md."""
    imported: list[str] = []
    skipped_duplicates: list[str] = []
    for candidate_dir in sorted(p for p in import_from.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")):
        raw_slug = candidate_dir.name.casefold()
        target_slug = _SLUG_ALIASES.get(raw_slug, raw_slug)
        skill_md = candidate_dir / "SKILL.md"
        if target_slug not in names:
            if not skill_md.is_file() or skill_md.is_symlink():
                skipped_duplicates.append(f"rejected-orphan:{candidate_dir.name}")
                continue
            imported.append(target_slug)
            if not dry_run and not blocked:
                shutil.copytree(candidate_dir, dest_root / target_slug, dirs_exist_ok=True, symlinks=False)
            continue
        if skill_md.is_file():
            skipped_duplicates.append(candidate_dir.name)
        refs_dir = candidate_dir / "references"
        addons_skill_dir = dest_root.parents[1] / "addons" / target_slug if dest_root.parent.name == "harness" else dest_root.parent / "addons" / target_slug
        dest_skill_dir = dest_root / target_slug
        if not (dest_skill_dir / "SKILL.md").is_file() and (addons_skill_dir / "SKILL.md").is_file():
            dest_skill_dir = addons_skill_dir
        if refs_dir.is_dir() and (dest_skill_dir / "SKILL.md").is_file():
            for ref_md in sorted(refs_dir.rglob("*.md")):
                if ref_md.is_symlink():
                    continue
                rel_ref = ref_md.relative_to(candidate_dir)
                target_ref = dest_skill_dir / rel_ref
                if target_ref.is_file() or (ref_md.name.casefold() != "index.md" and f"{target_slug}/{ref_md.name.casefold()}" in ref_stems):
                    skipped_duplicates.append(f"{target_slug}/{rel_ref.as_posix()}")
                else:
                    imported.append(f"{target_slug}/{rel_ref.as_posix()}")
                    if not dry_run and not blocked:
                        target_ref.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(ref_md, target_ref)
    return imported, skipped_duplicates
def _repo_root(start: Path | None = None) -> Path:
    here = (start or Path(__file__).resolve()).resolve()
    for p in (here, *here.parents):
        if (p / "harness" / "manifests" / "harness-index.json").is_file() or (p / "manifests" / "harness-index.json").is_file():
            return p
    return Path.cwd()
def _existing_inventory(root: Path) -> tuple[set[str], set[str]]:
    """Return existing skill slugs and scoped `(skill/file)` reference keys."""
    names: set[str] = set()
    ref_stems: set[str] = set()
    for idx_cand in (root / "harness" / "manifests" / "harness-index.json", root / "manifests" / "harness-index.json"):
        if idx_cand.is_file():
            doc = json.loads(idx_cand.read_text(encoding="utf-8"))
            for row in doc.get("entries", []):
                if row.get("name"):
                    names.add(str(row["name"]).strip().casefold())
            for row in doc.get("references", []):
                if row.get("path"):
                    rp = Path(str(row["path"]))
                    slug = str(row.get("parent_skill") or rp.parts[1] if len(rp.parts) > 1 else "").strip().casefold()
                    if slug:
                        ref_stems.add(f"{slug}/{rp.name.casefold()}")
            break
    addons_dir = root / "addons"
    if addons_dir.is_dir():
        for skill_md in addons_dir.glob("*/SKILL.md"):
            names.add(skill_md.parent.name.casefold())
        for md in addons_dir.glob("*/references/**/*.md"):
            rel = md.relative_to(addons_dir)
            if rel.parts:
                ref_stems.add(f"{rel.parts[0].casefold()}/{md.name.casefold()}")
    return names, ref_stems
def audit_privacy_and_policy(target_dir: Path, *, root: Path | None = None, denylist: tuple[str, ...] | None = None) -> list[str]:
    """Audit markdown/script files under target_dir for privacy, path, slug, and license violations."""
    violations: list[str] = []
    if not target_dir.is_dir():
        return [f"missing directory: {target_dir}"]
    deny = denylist if denylist is not None else client_name_scrub.load_denylist(root)
    for path in sorted(target_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".py", ".sh", ".ps1", ".json", ".txt", ""}:
            continue
        if ".git" in path.parts or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(target_dir).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if _MACHINE_PATH_RE.search(text):
            violations.append(f"machine-path: {rel}")
        if _EMAIL_RE.search(text):
            violations.append(f"pii-email: {rel}")
        if _SECRET_RE.search(text):
            violations.append(f"secret-token: {rel}")
        if deny:
            violations.extend(f"{hit} ({rel})" for hit in client_name_scrub.findings_in_text(text, deny, surface=rel))
        if path.name in {"LICENSE", "LICENSE.md", "LICENSE.txt"} and _NON_COMMERCIAL_RE.search(text):
            violations.append(f"non-commercial-license: {rel}")
        if path.name == "SKILL.md":
            m_name = _FM_NAME_RE.search(text)
            slug = m_name.group(1).strip().strip("\"'") if m_name else path.parent.name
            if not _SLUG_RE.fullmatch(slug) or len(slug) > 64:
                violations.append(f"invalid-skill-slug: {rel} ({slug!r})")
            m_lic = _FM_LICENSE_RE.search(text)
            if m_lic and _NON_COMMERCIAL_RE.search(m_lic.group(1)):
                violations.append(f"non-commercial-license: {rel}")
    return violations
_HOST_CHOICES: tuple[str, ...] = (
    "portable",
    "gemini-consolidated",
    "gemini",
    "claude",
    "codex",
    "cursor",
    "copilot",
    "opencode",
    "grok",
    "antigravity",
)
_EXCLUDED_BOT_SKILLS = frozenset({"grok_bot_skill", "ce-bot-router"})
_HOST_ONLY_FM_KEYS = ("permissions", "disable-model-invocation", "user-invocable", "argument-hint", "compatibility")
_HOST_PRESERVE_FM_KEYS: dict[str, frozenset[str]] = {
    "claude": frozenset({"disable-model-invocation", "user-invocable"}),
    "copilot": frozenset({"disable-model-invocation", "user-invocable"}),
    "cursor": frozenset({"disable-model-invocation"}),
}
_VERB_PREFIXES = frozenset({
    "analyze", "apply", "audit", "build", "check", "compile", "configure", "create",
    "debug", "deploy", "design", "detect", "diagnose", "enforce", "explore", "export",
    "fix", "format", "generate", "guard", "heal", "import", "index", "inspect",
    "install", "lint", "manage", "migrate", "monitor", "orchestrate", "parse",
    "patch", "plan", "probe", "profile", "query", "refactor", "resolve", "review",
    "route", "run", "scan", "search", "secure", "sync", "test", "triage",
    "upgrade", "validate", "verify", "watch", "write",
})
_FILE_CONSOLIDATE_THRESHOLD = 80
_FILE_HARD_CAP = 95
_GEMINI_MAX_PACKAGES = 22
def _extract_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Split YAML frontmatter from body safely."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text
    raw_fm = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :])
    if text.endswith("\n") and not body.endswith("\n"):
        body += "\n"
    try:
        import yaml
        parsed = yaml.safe_load(raw_fm)
        return (parsed if isinstance(parsed, dict) else {}), body
    except Exception:
        data: dict[str, Any] = {}
        for line in lines[1:end_idx]:
            if ":" in line and not line.startswith((" ", "\t", "-")):
                k, v = line.split(":", 1)
                data[k.strip()] = v.strip().strip("\"'")
        return data, body
def _dump_frontmatter(fm: dict[str, Any]) -> str:
    try:
        import yaml
        return yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).rstrip("\n")
    except Exception:
        out: list[str] = []
        for k, v in fm.items():
            if isinstance(v, bool):
                out.append(f"{k}: {'true' if v else 'false'}")
            else:
                out.append(f"{k}: {json.dumps(v)}" if isinstance(v, (str, list, dict)) else f"{k}: {v}")
        return "\n".join(out)
def codex_verb_domain_slug(slug: str) -> str:
    """Ensure Codex v0.176.0+ self-triggering verb-domain skill naming."""
    clean = re.sub(r"[^a-z0-9-]+", "-", slug.strip().casefold()).strip("-")
    if not clean:
        return "run-skill"
    first = clean.split("-", 1)[0]
    if first in _VERB_PREFIXES:
        return clean
    return f"run-{clean}"[:64].rstrip("-")
def _truthy_fm_flag(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().strip("\"'").casefold() in {"true", "yes", "on"}
def _codex_openai_yaml(slug: str, description: str, *, disable_model_invocation: bool = False) -> str:
    display = " ".join(part.capitalize() for part in slug.split("-") if part) or "ChaosEngine Skill"
    short_desc = re.sub(r"\s+", " ", description or f"Run {display} workflow cleanly.").strip()
    if len(short_desc) > 120:
        short_desc = short_desc[:117].rstrip() + "..."
    payload = {
        "interface": {
            "display_name": display,
            "short_description": short_desc,
            "default_prompt": f"Use ${slug} when the task requires {short_desc}",
        },
        "policy": {"allow_implicit_invocation": not bool(disable_model_invocation)},
    }
    return _dump_frontmatter(payload) + "\n"
def _sanitize_skill_frontmatter(text: str, *, slug: str, host: str | None = None) -> tuple[str, str, str]:
    """CE-SKILL-04: strip host-only FM keys, ensure valid quoted YAML, return (new_text, final_slug, desc)."""
    fm, body = _extract_frontmatter(text)
    preserve = _HOST_PRESERVE_FM_KEYS.get(host or "", frozenset())
    for key in _HOST_ONLY_FM_KEYS:
        if key not in preserve:
            fm.pop(key, None)
    for bkey in ("disable-model-invocation", "user-invocable"):
        if bkey in fm and str(fm[bkey]).strip().strip("\"'").casefold() in {"true", "false", "yes", "no", "on", "off"}:
            fm[bkey] = _truthy_fm_flag(fm[bkey])
    raw_name = str(fm.get("name") or slug).strip().strip("\"'")
    final_slug = codex_verb_domain_slug(raw_name) if host == "codex" else raw_name
    desc = str(fm.get("description") or f"ChaosEngine {final_slug} skill.").strip()
    fm["name"] = final_slug
    fm["description"] = desc
    rendered = f"---\n{_dump_frontmatter(fm)}\n---\n{body.lstrip(chr(10))}"
    if not rendered.endswith("\n"):
        rendered += "\n"
    return rendered, final_slug, desc
def resolve_plugin_adapter_path(repo: Path, rel: str) -> Path:
    """CE-SKILL-06: map `plugin-adapters/<slug>` to `harness/vendor/<slug>/skills/<slug>`."""
    norm = rel.replace("\\", "/").lstrip("./")
    m = re.match(r"^(?:harness/)?plugin-adapters/([a-z0-9._-]+)(/.*)?$", norm, re.IGNORECASE)
    if m:
        slug = m.group(1)
        tail = (m.group(2) or "").lstrip("/")
        vendor_cand = repo / "harness" / "vendor" / slug / "skills" / slug
        if tail:
            vendor_cand = vendor_cand / tail
        if vendor_cand.exists():
            return vendor_cand
        alt_vendor = repo / "vendor" / slug / "skills" / slug / tail if tail else repo / "vendor" / slug / "skills" / slug
        if alt_vendor.exists():
            return alt_vendor
    return repo / norm
def _normalize_portable_extensions(skill_dir: Path) -> None:
    """CE-SKILL-05: rename extensionless LICENSE -> LICENSE.txt and .ts/.tsx -> .ts.txt/.tsx.txt."""
    renames: list[tuple[str, str]] = []
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if path.name == "LICENSE":
            target = path.with_name("LICENSE.txt")
            path.replace(target)
            renames.append(("LICENSE", "LICENSE.txt"))
        elif path.suffix.lower() in {".ts", ".tsx"}:
            target = path.with_name(path.name + ".txt")
            path.replace(target)
            renames.append((path.name, target.name))
    if not renames:
        return
    for md in sorted(skill_dir.rglob("*.md")):
        if not md.is_file() or md.is_symlink():
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        updated = text
        for old_name, new_name in renames:
            updated = re.sub(rf"(?<![A-Za-z0-9_./-]){re.escape(old_name)}(?![A-Za-z0-9_.])", new_name, updated)
        if updated != text:
            md.write_text(updated, encoding="utf-8")
_REL_ASSET_RE = re.compile(r"((?:\.\./)+(?:\./)?(?:plugin-adapters/[^\s)\]`\"'>]+|(?:references|companions|scripts)/[^\s)\]`\"'>]+))")
def _bundle_relative_assets(repo: Path, src_dir: Path, dest_dir: Path) -> None:
    """CE-SKILL-07 & CE-SKILL-06: bundle ../../references|companions|scripts & plugin-adapters into bundled/."""
    for md in sorted(dest_dir.rglob("*.md")):
        if not md.is_file() or md.is_symlink():
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        def _repl(match: re.Match[str]) -> str:
            raw = match.group(1)
            stripped = re.sub(r"^(?:\.\./)+", "", raw).lstrip("./")
            if stripped.startswith("plugin-adapters/"):
                cand = resolve_plugin_adapter_path(repo, stripped)
            else:
                cand = (src_dir / raw).resolve()
                if not cand.exists():
                    for base in (repo / "harness", repo):
                        alt = (base / stripped).resolve()
                        if alt.exists():
                            cand = alt
                            break
            if not cand.exists() or cand.is_dir():
                return raw
            try:
                if not cand.is_relative_to(repo.resolve()) and not cand.is_relative_to(src_dir.resolve()):
                    return raw
            except OSError:
                return raw
            bundled_rel = Path("bundled") / stripped
            target = dest_dir / bundled_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copy2(cand, target)
            depth = len(md.relative_to(dest_dir).parts) - 1
            prefix = "../" * depth if depth > 0 else "./"
            return f"{prefix}{bundled_rel.as_posix()}"
        new_text = _REL_ASSET_RE.sub(_repl, text)
        if new_text != text:
            md.write_text(new_text, encoding="utf-8")
def _enforce_file_cap(skill_dir: Path, *, threshold: int = _FILE_CONSOLIDATE_THRESHOLD, hard_cap: int = _FILE_HARD_CAP) -> None:
    """CE-SKILL-01: consolidate leaf refs when > 80 files and guarantee <= 95 files per skill dir."""
    files = [p for p in sorted(skill_dir.rglob("*")) if p.is_file() and not p.is_symlink()]
    if len(files) <= threshold:
        return
    leaves = [
        p
        for p in files
        if p.suffix.lower() == ".md" and p.name != "SKILL.md" and p.name.casefold() != "index.md"
    ]
    leaves.sort(key=lambda p: p.relative_to(skill_dir).as_posix(), reverse=True)
    bundle_path = skill_dir / "references" / "consolidated-pack.md"
    sections: list[str] = []
    bundle_exists = bundle_path.is_file()
    if bundle_exists:
        sections.append(bundle_path.read_text(encoding="utf-8", errors="replace").rstrip())
    remaining = len(files)
    extra_for_bundle = 0 if bundle_exists else 1
    for leaf in leaves:
        projected = remaining + (extra_for_bundle if sections else 0)
        if projected <= threshold and projected <= hard_cap:
            break
        if leaf == bundle_path:
            continue
        rel = leaf.relative_to(skill_dir).as_posix()
        sections.append(f"## {rel}\n\n{leaf.read_text(encoding='utf-8', errors='replace').strip()}")
        leaf.unlink()
        remaining -= 1
    if sections:
        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        bundle_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
def _export_skill_dir(
    repo: Path,
    src_dir: Path,
    dest_dir: Path,
    *,
    slug: str,
    host: str,
) -> str:
    """Copy a single skill dir with CE-SKILL-01..07 portable hygiene applied; return exported slug."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src_dir, dest_dir, dirs_exist_ok=True, symlinks=False)
    stale_upstream = dest_dir / "scripts" / "ci" / "chaos-engine-upstream.txt"
    if stale_upstream.is_file():
        stale_upstream.unlink()
    skill_md = dest_dir / "SKILL.md"
    final_slug = slug
    desc = ""
    disable_model_invocation = False
    if skill_md.is_file():
        raw_skill_text = skill_md.read_text(encoding="utf-8", errors="replace")
        raw_fm, _ = _extract_frontmatter(raw_skill_text)
        disable_model_invocation = _truthy_fm_flag(raw_fm.get("disable-model-invocation"))
        sanitized, final_slug, desc = _sanitize_skill_frontmatter(
            raw_skill_text,
            slug=slug,
            host=host,
        )
        skill_md.write_text(sanitized, encoding="utf-8")
    _bundle_relative_assets(repo, src_dir, dest_dir)
    _normalize_portable_extensions(dest_dir)
    if host == "codex":
        agents_dir = dest_dir / "agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        (agents_dir / "openai.yaml").write_text(
            _codex_openai_yaml(final_slug, desc, disable_model_invocation=disable_model_invocation),
            encoding="utf-8",
        )
    _enforce_file_cap(dest_dir)
    return final_slug
def _cluster_for_skill(repo: Path, slug: str) -> str:
    for idx_cand in (repo / "harness" / "manifests" / "harness-index.json", repo / "manifests" / "harness-index.json"):
        if idx_cand.is_file():
            try:
                doc = json.loads(idx_cand.read_text(encoding="utf-8"))
                for row in doc.get("entries", []):
                    if str(row.get("name") or "").strip().casefold() == slug.casefold():
                        cluster = str(row.get("cluster") or row.get("domain") or "").strip().casefold()
                        if cluster:
                            return cluster
            except (OSError, ValueError):
                pass
            break
    if any(k in slug for k in ("test", "qa", "playwright", "spec")):
        return "testing"
    if any(k in slug for k in ("git", "pr", "ci", "push", "branch")):
        return "git-ci"
    if any(k in slug for k in ("brain", "memory", "dsl", "explore", "research", "wiki")):
        return "knowledge"
    if any(k in slug for k in ("guard", "security", "audit", "privacy", "secret", "ethics")):
        return "governance"
    return "core"
def _export_tree_for_host(
    repo: Path,
    skills_dir: Path,
    export_to: Path,
    *,
    host: str,
    dry_run: bool,
    blocked: bool,
) -> list[str]:
    """Export core + addon skills respecting CE-SKILL-01..07 and `--host` rules."""
    candidates: list[tuple[str, Path, bool]] = []
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        sdir = skill_md.parent
        if sdir.name.casefold() in _EXCLUDED_BOT_SKILLS:
            continue
        candidates.append((sdir.name, sdir, False))
    addons_dir = repo / "addons"
    if addons_dir.is_dir():
        for addon_dir in sorted(p for p in addons_dir.iterdir() if p.is_dir() and not p.is_symlink()):
            if addon_dir.name.casefold() in _EXCLUDED_BOT_SKILLS:
                continue
            if (addon_dir / "SKILL.md").is_file():
                candidates.append((addon_dir.name, addon_dir, True))
    if host != "gemini-consolidated":
        exported: list[str] = []
        for slug, sdir, _is_addon in candidates:
            target_slug = codex_verb_domain_slug(slug) if host == "codex" else slug
            exported.append(target_slug)
            if not dry_run and not blocked:
                _export_skill_dir(repo, sdir, export_to / "skills" / target_slug, slug=target_slug, host=host)
        if not dry_run and not blocked:
            stale = export_to / "scripts" / "ci" / "chaos-engine-upstream.txt"
            if stale.is_file():
                stale.unlink()
        return exported
    packages: dict[str, list[tuple[str, Path, bool]]] = {}
    for slug, sdir, is_addon in candidates:
        key = f"addon-{slug}" if is_addon else slug
        packages[key] = [(slug, sdir, is_addon)]
    if len(packages) > _GEMINI_MAX_PACKAGES:
        grouped: dict[str, list[tuple[str, Path, bool]]] = {}
        for slug, sdir, is_addon in candidates:
            pack_key = f"addon-{slug}" if is_addon else f"chaos-{_cluster_for_skill(repo, slug)}"
            grouped.setdefault(pack_key, []).append((slug, sdir, is_addon))
        while len(grouped) > _GEMINI_MAX_PACKAGES:
            smallest = sorted(grouped.items(), key=lambda kv: len(kv[1]))
            k1, items1 = smallest[0]
            k2, _ = smallest[1]
            grouped[k2].extend(items1)
            del grouped[k1]
        packages = grouped
    exported_packs: list[str] = []
    for pack_slug, items in sorted(packages.items()):
        exported_packs.append(pack_slug)
        if dry_run or blocked:
            continue
        pack_dir = export_to / "skills" / pack_slug
        primary_slug, primary_dir, _ = items[0]
        _export_skill_dir(repo, primary_dir, pack_dir, slug=pack_slug, host=host)
        nested_skills = pack_dir / "skills"
        if nested_skills.is_dir():
            for sub_md in sorted(nested_skills.glob("*/SKILL.md")):
                sub_dir = sub_md.parent
                ref_dest = pack_dir / "references" / f"nested-{sub_dir.name}.md"
                ref_dest.parent.mkdir(parents=True, exist_ok=True)
                ref_dest.write_text(sub_md.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
            shutil.rmtree(nested_skills, ignore_errors=True)
        for sec_slug, sec_dir, _ in items[1:]:
            sec_md = sec_dir / "SKILL.md"
            if sec_md.is_file():
                ref_dest = pack_dir / "references" / f"{sec_slug}.md"
                ref_dest.parent.mkdir(parents=True, exist_ok=True)
                ref_dest.write_text(sec_md.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
            sec_refs = sec_dir / "references"
            if sec_refs.is_dir():
                for rf in sorted(sec_refs.glob("*.md")):
                    if rf.is_file():
                        dest_rf = pack_dir / "references" / f"{sec_slug}-{rf.name}"
                        dest_rf.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(rf, dest_rf)
        _enforce_file_cap(pack_dir)
    if not dry_run and not blocked:
        stale = export_to / "scripts" / "ci" / "chaos-engine-upstream.txt"
        if stale.is_file():
            stale.unlink()
    return exported_packs
def run_skill_sync(
    *,
    root: Path | None = None,
    import_from: Path | None = None,
    export_to: Path | None = None,
    verify_privacy: bool = False,
    dry_run: bool = False,
    denylist: tuple[str, ...] | None = None,
    host: str = "portable",
) -> tuple[int, dict[str, Any]]:
    """Run privacy check + subtract-before-add import/export."""
    repo = _repo_root(root)
    names, ref_stems = _existing_inventory(repo)
    violations: list[str] = []
    if import_from is not None and (verify_privacy or not dry_run):
        violations.extend(audit_privacy_and_policy(import_from, root=repo, denylist=denylist))
    if verify_privacy and import_from is None:
        skills_dir = repo / "harness" / "skills" if (repo / "harness" / "skills").is_dir() else repo / "skills"
        violations.extend(audit_privacy_and_policy(skills_dir, root=repo, denylist=denylist))
    imported: list[str] = []
    skipped_duplicates: list[str] = []
    if import_from is not None and import_from.is_dir():
        dest_root = repo / "harness" / "skills" if (repo / "harness" / "skills").is_dir() else repo / "skills"
        imported, skipped_duplicates = import_skills_and_additive_references(
            import_from,
            dest_root,
            names,
            ref_stems,
            dry_run=dry_run,
            blocked=bool(violations),
        )
    exported: list[str] = []
    if export_to is not None:
        skills_dir = repo / "harness" / "skills" if (repo / "harness" / "skills").is_dir() else repo / "skills"
        if verify_privacy or not dry_run:
            violations.extend(audit_privacy_and_policy(skills_dir, root=repo, denylist=denylist))
        exported = _export_tree_for_host(
            repo,
            skills_dir,
            export_to,
            host=host,
            dry_run=dry_run,
            blocked=bool(violations),
        )
    retired_present = sorted(n for n in _RETIRED_SKILLS if (repo / "harness" / "skills" / n).is_dir())
    code = 2 if violations else 0
    payload = {
        "status": "blocked" if violations else ("dry-run" if dry_run else "ok"),
        "exit_code": code,
        "host": host,
        "violations": violations,
        "already_covered": skipped_duplicates,
        "imported": imported,
        "exported": exported,
        "retired_present": retired_present,
    }
    return code, payload
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tool.py skill-sync", description=__doc__)
    p.add_argument("--import-from", type=Path, default=None)
    p.add_argument("--export-to", type=Path, default=None)
    p.add_argument("--host", choices=_HOST_CHOICES, default="portable")
    p.add_argument("--verify-privacy", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--export-profile", default="")
    p.add_argument("--prune-retired", action="store_true")
    p.add_argument("--materialize", nargs=2, metavar=("SRC", "DEST"), default=None)
    p.add_argument("--verify-hub-pack", type=Path, default=None)
    p.add_argument("--root", type=Path, default=None)
    p.add_argument("--prune-orphans", nargs="*", default=None)
    p.add_argument("--manifests-ok", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--export-copilotkit-openbot", type=Path, default=None)
    a = p.parse_args(argv)
    if a.export_copilotkit_openbot is not None:
        from runtime.cob_openbot import export_tenant
        root = Path(a.root) if a.root else _repo_root()
        skills_dir = root / "harness" / "skills"
        if not skills_dir.is_dir():
            skills_dir = root / "skills"
        skills = []
        for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
            front, _body = _extract_frontmatter(skill_md.read_text(encoding="utf-8"))
            tools = front.get("skill_tools") or front.get("allowed-tools") or front.get("permissions") or []
            if isinstance(tools, str):
                tools = [part.strip() for part in tools.replace(",", " ").split() if part.strip()]
            skills.append({"id": skill_md.parent.name, "skill_tools": [str(t) for t in tools]})
        print(json.dumps(export_tenant(a.export_copilotkit_openbot, skills)))
        return 0
    if a.materialize is not None:
        from runtime.skill_federation import materialize
        src_p = Path(a.materialize[0])
        mode = materialize(src_p, Path(a.materialize[1]), a.host, meta={"name": src_p.name})
        print(json.dumps({"mode": mode, "host": a.host, "dest": a.materialize[1]}))
        return 0
    if a.verify_hub_pack is not None:
        from runtime.skill_federation import verify_hub_pack
        doc = json.loads(a.verify_hub_pack.read_text(encoding="utf-8"))
        bad = verify_hub_pack(doc, a.root or a.verify_hub_pack.parent)
        print(json.dumps({"ok": not bad, "bad": bad}))
        return 0 if not bad else 1
    if a.prune_orphans is not None:
        from runtime.skill_federation import prune_orphans
        res = prune_orphans(list(a.prune_orphans), manifests_ok=bool(a.manifests_ok))
        print(json.dumps(res))
        return 1 if res.get("aborted") else 0
    if a.export_profile == "gemini-portable":
        from runtime.skill_federation import export_gemini_portable
        if a.verify_privacy:
            code, payload = run_skill_sync(verify_privacy=True, dry_run=a.dry_run, host=a.host)
            if code != 0:
                for v in payload.get("violations") or ():
                    print(f"PRIVACY/POLICY BLOCK: {v}", file=sys.stderr)
                return code
        dest = a.export_to or Path("gemini-portable")
        if a.dry_run:
            print(json.dumps({"dry_run": True, "dest": str(dest), "profile": "gemini-portable"})); return 0
        print(json.dumps(export_gemini_portable(dest)))
        return 0
    if a.prune_retired:
        from runtime.skill_federation import prune_retired
        root = Path(__file__).resolve().parents[2]
        skills = root / "harness" / "skills"
        print(json.dumps(prune_retired(skills, dry_run=(a.dry_run or not a.apply))))
        return 0
    if a.import_from is None and a.export_to is None and not a.verify_privacy:
        print("usage: tool.py skill-sync [--import-from DIR] [--export-to DIR] [--host HOST] [--verify-privacy] [--dry-run]", file=sys.stderr)
        return 2
    code, payload = run_skill_sync(
        import_from=a.import_from,
        export_to=a.export_to,
        verify_privacy=a.verify_privacy,
        dry_run=a.dry_run,
        host=a.host,
    )
    print(json.dumps(payload, indent=2) if a.json else f"{payload['status']}: host={payload['host']} imported={len(payload['imported'])} skipped={len(payload['already_covered'])} exported={len(payload['exported'])} violations={len(payload['violations'])}")
    for v in payload["violations"]:
        print(f"PRIVACY/POLICY BLOCK: {v}", file=sys.stderr)
    return code
if __name__ == "__main__":
    raise SystemExit(main())
