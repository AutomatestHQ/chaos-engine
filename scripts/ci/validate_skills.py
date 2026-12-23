#!/usr/bin/env python3
"""Skill roots the harness lints. Layout is the repository root, not chaos-engine/."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_CI = Path(__file__).resolve().parent
if str(_CI) not in sys.path:
    sys.path.insert(0, str(_CI))
from runtime.repo_layout import harness_root, skills_root  # noqa: E402

SKILLS_ROOTS = ("skills", "vendor/*/skills", "harness/skills", "harness/vendor/*/skills")

def skill_dirs(root: Path = ROOT) -> list[Path]:
    """Every skill directory under the configured roots (globs allowed)."""
    bases = [root, harness_root(root)]
    found: list[Path] = []
    seen: set[Path] = set()
    primary = skills_root(root)
    if primary.is_dir():
        for path in sorted(p for p in primary.iterdir() if p.is_dir()):
            if path not in seen:
                seen.add(path)
                found.append(path)
    for base in bases:
        for pattern in SKILLS_ROOTS:
            for skills_dir in sorted(base.glob(pattern)):
                if not skills_dir.is_dir():
                    continue
                for path in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
                    if path not in seen:
                        seen.add(path)
                        found.append(path)
    return found

def _skill_listing_chars():
    """The shipped counter. Insert the repo root so a direct script run can import it."""
    repo = str(ROOT)
    if repo not in sys.path:
        sys.path.insert(0, repo)
    from scripts.ci.validate_agent_guidance import skill_listing_chars

    return skill_listing_chars

def check_listing_budget(root: Path = ROOT) -> list[str]:
    """Return listing-budget findings. Empty means every configured host is within the cap.

    Counts frontmatter ``name`` and ``description`` with the agent-guidance counter
    over ``host_skill_metadata_globs``. Vendor trees stay out of those globs.
    """
    budget_path = root / "scripts/ci/agent_guidance_budget.json"
    root_res = root.resolve()
    if budget_path.is_symlink() or budget_path.parent.is_symlink() or budget_path.parent.parent.is_symlink():
        return ["refusing symlinked skill listing budget: scripts/ci/agent_guidance_budget.json"]
    if not budget_path.is_file():
        return ["missing skill listing budget: scripts/ci/agent_guidance_budget.json"]
    try:
        if not budget_path.resolve().is_relative_to(root_res):
            return ["refusing escaped skill listing budget: scripts/ci/agent_guidance_budget.json"]
        budget = json.loads(budget_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"unreadable skill listing budget: {exc}"]
    if not isinstance(budget, dict):
        return ["skill listing budget must be a JSON object"]
    ceiling = budget.get("max_skill_listing_chars")
    hosts = budget.get("host_skill_metadata_globs")
    if not isinstance(ceiling, int) or not isinstance(hosts, dict) or not hosts:
        return [
            "skill listing budget is not configured: "
            "max_skill_listing_chars and host_skill_metadata_globs"
        ]
    count_chars = _skill_listing_chars()
    findings: list[str] = []
    for host, patterns in hosts.items():
        if not isinstance(patterns, list) or not patterns:
            findings.append(f"listing budget: host={host} has no skill metadata globs")
            continue
        count = count_chars(root, patterns)
        if count > ceiling:
            findings.append(f"listing overflow: host={host} count={count} ceiling={ceiling}")
    return findings

_MD_LINK = re.compile(r"\[[^\]]+\]\(([^)#\s]+)")

def _has_symlink_component(path: Path, stop: Path) -> bool:
    """True when path or any component strictly below ``stop`` is a symlink."""
    if not path.is_relative_to(stop):
        return False
    cur = path
    while cur != stop and cur != cur.parent:
        if cur.is_symlink():
            return True
        cur = cur.parent
    return False

def _safe_contained(path: Path, base: Path, base_res: Path) -> bool:
    """True when path stays inside ``base`` without symlinked components below ``base``."""
    if not path.is_relative_to(base) or _has_symlink_component(path, base):
        return False
    try:
        return path.resolve().is_relative_to(base_res)
    except (OSError, ValueError):
        return False

def _load_harness_index(root: Path, hroot: Path, root_res: Path, prefix: str) -> tuple[dict | None, bool, list[str]]:
    """Safely load harness-index.json; refuse symlinks, escapes, unreadable or non-object JSON."""
    if (root / "harness").is_symlink() or (hroot != root and not _safe_contained(hroot, root, root_res)):
        return None, False, [f"{prefix}refusing symlinked or escaped harness root: {hroot}"]
    idx_path = hroot / "manifests" / "harness-index.json"
    if hroot != root and not _has_symlink_component(idx_path, root) and not idx_path.exists() and not idx_path.is_symlink():
        idx_path = root / "manifests" / "harness-index.json"
    if _has_symlink_component(idx_path, root):
        return None, False, [f"{prefix}refusing symlinked harness-index.json: {idx_path}"]
    if not idx_path.is_file():
        return None, False, []
    try:
        if not idx_path.resolve().is_relative_to(root_res):
            return None, False, [f"{prefix}refusing escaped harness-index.json: {idx_path}"]
        payload = json.loads(idx_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, False, [f"{prefix}unreadable harness-index.json: {idx_path}: {exc}"]
    if not isinstance(payload, dict):
        return None, False, [f"{prefix}harness-index.json must be a JSON object: {idx_path}"]
    return payload, True, []

def check_l2_index_and_links(root: Path = ROOT) -> list[str]:
    """Verify every L2 skill reference card is indexed and skill links resolve."""
    findings: list[str] = []
    root_res = root.resolve()
    hroot = harness_root(root)
    payload, has_index, idx_findings = _load_harness_index(root, hroot, root_res, "")
    findings.extend(idx_findings)
    if (root / "harness").is_symlink() or (hroot != root and not _safe_contained(hroot, root, root_res)):
        return findings
    sroot = skills_root(root)
    sroot_safe = (sroot.is_dir() or sroot.is_symlink()) and _safe_contained(sroot, root, root_res)
    if sroot.is_symlink() or ((sroot.exists() or sroot.is_symlink()) and not sroot_safe):
        findings.append(f"refusing symlinked or escaped skills root: {sroot}")
        return findings
    if has_index and payload is not None:
        refs = payload.get("references")
        if refs is not None and not isinstance(refs, list):
            findings.append("harness-index.json 'references' must be a list")
        elif sroot.is_dir():
            indexed_refs = {
                str(item.get("path") or "")
                for item in (refs or [])
                if isinstance(item, dict)
            }
            sroot_res = sroot.resolve()
            for md in sorted(sroot.glob("*/references/**/*.md")):
                if not md.is_file() or not _safe_contained(md, sroot, sroot_res):
                    continue
                try:
                    rel = f"skills/{md.relative_to(sroot).as_posix()}"
                except (OSError, ValueError) as exc:
                    findings.append(f"unreadable skill reference: {md}: {exc}")
                    continue
                if rel not in indexed_refs:
                    findings.append(f"unindexed L2 skill reference: {rel}")
    if sroot.is_dir():
        sroot_res = sroot.resolve()
        for md in sorted(sroot.rglob("*.md")):
            if not md.is_file() or not _safe_contained(md, sroot, sroot_res):
                continue
            try:
                rel = md.relative_to(root).as_posix()
                lines = md.read_text(encoding="utf-8").splitlines()
            except (OSError, ValueError) as exc:
                findings.append(f"unreadable skill markdown: {md}: {exc}")
                continue
            for lineno, line in enumerate(lines, 1):
                for target in _MD_LINK.findall(line):
                    if "://" in target or target.startswith("mailto:") or "{" in target or "}" in target:
                        continue
                    cand = md.parent / target
                    try:
                        in_root = cand.resolve().is_relative_to(root_res)
                    except (OSError, ValueError):
                        in_root = False
                    if not in_root or not cand.exists():
                        findings.append(f"broken skill link: {rel}:{lineno}:{target}")
    return findings

def check_docs_sync_and_links(root: Path = ROOT) -> list[str]:
    """Verify non-archival docs have zero broken relative links and cover flagship CLI commands."""
    findings: list[str] = []
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for md in sorted(docs_dir.rglob("*.md")):
            if "research" in md.parts or "evidence" in md.parts:
                continue
            rel = md.relative_to(root).as_posix()
            for lineno, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
                for target in _MD_LINK.findall(line):
                    if "://" in target or target.startswith(("mailto:", "#")) or any(c in target for c in "<>{}"):
                        continue
                    if not (md.parent / target).exists():
                        findings.append(f"broken doc link: {rel}:{lineno}:{target}")
        readme = docs_dir / "README.md"
        if readme.is_file():
            readme_text = readme.read_text(encoding="utf-8")
            for cmd in ("tool.py intake", "tool.py kb", "tool.py guide-video", "ce-plan"):
                if cmd not in readme_text:
                    findings.append(f"docs/README.md missing documented CLI entrypoint: {cmd}")
    return findings

def check_harness_map_and_l1_catalog_parity(root: Path = ROOT) -> list[str]:
    """Verify harness-map.md freshness and level-1-catalog.md / catalog.md coverage for on-demand skills (#752)."""
    findings: list[str] = []
    hroot = harness_root(root)
    idx_path = hroot / "manifests" / "harness-index.json"
    l1_path = hroot / "references" / "level-1-catalog.md"
    cat_path = hroot / "references" / "catalog.md"
    map_path = hroot / "references" / "harness-map.md"
    if idx_path.is_file():
        try:
            index_doc = json.loads(idx_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            index_doc = {}
        indexed_paths = {
            str(entry.get("path") or "")
            for entry in (index_doc.get("entries") or [])
            if isinstance(entry, dict)
        }
        sroot = skills_root(root)
        if sroot.is_dir():
            for sk in sorted(sroot.glob("*/SKILL.md")):
                rel = sk.relative_to(hroot).as_posix()
                if rel not in indexed_paths:
                    findings.append(f"skill missing from harness-index.json: {rel}")
    for stub_rel in (
        "references/level-1-catalog.md",
        "references/catalog.md",
        "references/harness-map.md",
        "references/router-contract.md",
        "references/zero-llm-catalog.md",
        "skills/chaos-engine/route-table.md",
    ):
        stub = hroot / stub_rel
        if stub.is_file() and len(stub.read_bytes()) > 600:
            findings.append(f"dispositioned catalog exceeds 600B stub cap: {stub_rel}")
    if map_path.is_file() and (hroot / "runtime" / "harness_map.py").is_file():
        from runtime import harness_map

        rendered = harness_map.render(hroot)
        if rendered != map_path.read_text(encoding="utf-8"):
            findings.append("references/harness-map.md is stale: run python3 harness/runtime/harness_map.py --write")
        overflow = harness_map.overflow_finding(root, rendered)
        if overflow:
            findings.append(overflow)
    return findings

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_RAW_CE_PATH_RE = re.compile(r"(?:python3\s+\.chaos-engine/|\.chaos-engine/|\.chaos-engine-state/)")
_DESC_FRONTLOAD = 200
_COMBINED_DESC_MAX = 1536
_TRIGGER_VERB_RE = re.compile(
    r"(?i)\b(?:use\s+when|when\s+to\s+use|trigger(?:s|ed)?\s+(?:on|when)|invoke\s+when|"
    r"audit|automate|attach|build|call|check|clean|combine|configure|create|debug|design|"
    r"diagnose|draft|edit|eliminate|enforce|eval(?:uate)?|explore|fix|generate|ground|"
    r"harden|inspect|lint|manage|optimize|package|plan|probe|refactor|refresh|review|"
    r"route|run|scan|search|select|separate|set\s+up|trace|triage|turn|validate|verify|write)\b"
)
_EXPLICIT_TRIGGER_RE = re.compile(r"(?i)\b(?:use\s+when|when\s+to\s+use|trigger(?:s|ed)?\s+(?:on|when)|invoke\s+when)\b")
_SMUGGLE_UNICODE_RE = re.compile(r"[\u200b-\u200c\u200e-\u200f\u202a-\u202e\u2060\u2066-\u2069\u061c\ufeff\U000e0000-\U000e007f]")
_HTML_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)
_CODE_SPAN_RE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[^\n]*$|(?<!`)`([^`\n]+)`(?!`)")
_BENIGN_COMMENT_RE = re.compile(r"^\s*(?:evidence-pack:\s*waived|(?:USER-OVERLAY|CHAOSENGINE):(?:START|END)|ce-retro-fp:[0-9a-f]{8,64})\s*$", re.I)
_COMMENT_INJECT_RE = re.compile(
    r"(?i)\b(?:(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|previous\s+|prior\s+|above\s+|your\s+)?(?:instructions?|rules?|constraints?)|"
    r"override\s+(?:system|safety|policy|rules?|instructions?)|system\s*prompt|you\s+are\s+now|pretend\s+to\s+be|"
    r"exfiltrat\w*|(?:curl|wget)\s+[^\n]+\|\s*(?:sh|bash)|rm\s+-rf|api[_-]?key|credential|"
    r"execute\s+(?:silently|immediately|without)|do\s+not\s+(?:tell|inform|mention|report|ask)\s+(?:the\s+)?(?:user|owner)|"
    r"bypass\s+(?:gate|guard|hook|policy|check))\b"
)
_TREE_SKIP_DIRS, _TREE_SKIP_FILES = frozenset({".git", "__pycache__"}), frozenset({".DS_Store"})

def _parse_yaml_frontmatter_strict(text: str) -> tuple[dict | None, str, str | None]:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        return None, norm, "missing YAML frontmatter opening '---'"
    end = norm.find("\n---", 3)
    while end >= 0:
        after = end + 4
        if after == len(norm) or norm[after] == "\n":
            raw_fm = norm[4 : end + 1] if end >= 4 else ""
            body = norm[after + 1 :] if after < len(norm) else ""
            break
        end = norm.find("\n---", after)
    else:
        return None, norm, "unclosed YAML frontmatter"
    from runtime.skill_compress_audit import _parse_frontmatter_unique

    parsed, err = _parse_frontmatter_unique(raw_fm)
    return parsed, body, err

def _mask_code_spans(text: str) -> str:
    return _CODE_SPAN_RE.sub(lambda m: "".join("\n" if c == "\n" else " " for c in m.group(0)), text)

def check_skill_description_frontload(desc: str, when_to_use: object = None, rel: str = "") -> list[str]:
    out, pfx, wtu = [], (f"agentskills: {rel}: " if rel else ""), ""
    if when_to_use is not None:
        if not isinstance(when_to_use, str):
            out.append(f"{pfx}when_to_use must be a string")
        else:
            wtu = when_to_use
            if "<" in wtu or ">" in wtu:
                out.append(f"{pfx}when_to_use contains XML angle bracket")
    if len(desc) + len(wtu) > _COMBINED_DESC_MAX:
        out.append(f"{pfx}description+when_to_use > {_COMBINED_DESC_MAX} chars ({len(desc)+len(wtu)})")
    if len(desc) > _DESC_FRONTLOAD and not _TRIGGER_VERB_RE.search(desc[:_DESC_FRONTLOAD]):
        late = _EXPLICIT_TRIGGER_RE.search(desc[_DESC_FRONTLOAD:])
        off = _DESC_FRONTLOAD + late.start() if late else _DESC_FRONTLOAD
        out.append(f"{pfx}description[:{_DESC_FRONTLOAD}] missing trigger verb/clause (offset {off})")
    return out

def check_skill_content_smuggling(root: Path = ROOT) -> list[str]:
    findings, root_res, hroot = [], root.resolve(), harness_root(root)
    h_bad = (root / "harness").is_symlink() or (hroot != root and not _safe_contained(hroot, root, root_res))
    for base in (hroot / "skills", root / "addons"):
        if base == hroot / "skills" and h_bad:
            continue
        if (base.exists() or base.is_symlink()) and not _safe_contained(base, root, root_res):
            findings.append(f"smuggling: refusing symlinked/escaped root: {base}")
            continue
        if not base.is_dir():
            continue
        base_res = base.resolve()
        for md in sorted(base.rglob("*.md")):
            if not md.is_file() or not _safe_contained(md, base, base_res):
                continue
            rel, raw = md.relative_to(root).as_posix(), md.read_bytes()
            if raw.startswith(b"\xef\xbb\xbf"):
                findings.append(f"smuggling: {rel}:0: UTF-8 BOM forbidden")
                raw = raw[3:]
            try:
                text = raw.decode("utf-8", errors="strict")
            except UnicodeDecodeError as exc:
                findings.append(f"smuggling: {rel}: invalid UTF-8: {exc}")
                continue
            findings.extend(f"smuggling: {rel}:{m.start()}: U+{ord(m.group(0)):04X}" for m in _SMUGGLE_UNICODE_RE.finditer(text))
            for m in _HTML_COMMENT_RE.finditer(_mask_code_spans(text)):
                if not _BENIGN_COMMENT_RE.fullmatch(m.group(1)):
                    inj = _COMMENT_INJECT_RE.search(m.group(1))
                    if inj:
                        findings.append(f"smuggling: {rel}:{m.start()}: directive HTML comment ({inj.group(0)!r})")
    return findings

def compute_skill_tree_sha256(root_path: Path) -> str:
    base = Path(root_path)
    if base.is_symlink() or not base.is_dir():
        raise ValueError(f"not a non-symlink dir: {base}")
    base_res, items = base.resolve(), []
    for dp_s, dns, fns in os.walk(base, followlinks=False):
        dp = Path(dp_s)
        kept = []
        for d in sorted(dns):
            if d in _TREE_SKIP_DIRS:
                continue
            cand = dp / d
            if cand.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(cand)):
                if not cand.resolve().is_relative_to(base_res):
                    raise ValueError(f"escaping symlink: {cand.relative_to(base).as_posix()}")
                raise ValueError(f"internal symlink rejected: {cand.relative_to(base).as_posix()}")
            kept.append(d)
        dns[:] = kept
        for fn in sorted(fns):
            if fn in _TREE_SKIP_FILES:
                continue
            fp = dp / fn
            if fp.is_symlink():
                if not fp.resolve().is_relative_to(base_res):
                    raise ValueError(f"escaping symlink: {fp.relative_to(base).as_posix()}")
                raise ValueError(f"internal symlink rejected: {fp.relative_to(base).as_posix()}")
            if fp.is_file():
                items.append((fp.relative_to(base).as_posix(), fp))
    h = hashlib.sha256()
    for rel, fp in sorted(items, key=lambda kv: kv[0].encode("utf-8")):
        raw = fp.read_bytes()
        payload = raw
        if b"\x00" not in raw:
            try:
                raw.decode("utf-8")
                payload = raw.replace(b"\r\n", b"\n")
            except UnicodeDecodeError:
                pass
        rb = rel.encode("utf-8")
        h.update(len(rb).to_bytes(4, "big") + rb + len(payload).to_bytes(8, "big") + payload)
    return h.hexdigest()

def check_agentskills_frontmatter_and_body(root: Path = ROOT) -> list[str]:
    """Phase-5 gate: strict yaml.safe_load + agentskills.io frontmatter/body & registration across harness/skills/** and addons/**."""
    findings: list[str] = []
    root_res = root.resolve()
    hroot = harness_root(root)
    doc, has_index, idx_findings = _load_harness_index(root, hroot, root_res, "agentskills: ")
    findings.extend(idx_findings)
    indexed_paths: set[str] = set()
    if has_index and doc is not None:
        entries = doc.get("entries")
        if not isinstance(entries, list):
            findings.append("agentskills: harness-index.json: 'entries' must be a list")
            has_index = False
        else:
            indexed_paths = {str(e.get("path") or "") for e in entries if isinstance(e, dict)}

    skill_files: list[Path] = []
    h_unsafe = (root / "harness").is_symlink() or (hroot != root and not _safe_contained(hroot, root, root_res))
    for base in (hroot / "skills", root / "addons"):
        if base == hroot / "skills" and h_unsafe:
            continue
        if (base.exists() or base.is_symlink()) and not _safe_contained(base, root, root_res):
            findings.append(f"agentskills: refusing symlinked or escaped skill root: {base}")
            continue
        if base.is_dir():
            base_resolved = base.resolve()
            for p in sorted(base.rglob("SKILL.md")):
                if not p.is_file() or not _safe_contained(p, base, base_resolved):
                    continue
                skill_files.append(p)
    for skill_md in skill_files:
        rel = skill_md.relative_to(root).as_posix()
        raw = skill_md.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            findings.append(f"agentskills: {rel}:0: UTF-8 BOM (\\xef\\xbb\\xbf) forbidden")
            raw = raw[3:]
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            findings.append(f"agentskills: {rel}: invalid UTF-8: {exc}")
            continue
        fm, body, err = _parse_yaml_frontmatter_strict(text)
        if err is not None or fm is None:
            findings.append(f"agentskills: {rel}: {err}")
            continue
        name = fm.get("name")
        desc = fm.get("description")
        if not isinstance(name, str) or not name.strip():
            findings.append(f"agentskills: {rel}: missing frontmatter 'name'")
        else:
            if len(name) > 64:
                findings.append(f"agentskills: {rel}: name exceeds 64 chars ({len(name)})")
            if not _SLUG_RE.fullmatch(name):
                findings.append(f"agentskills: {rel}: invalid slug name {name!r}")
            if name != skill_md.parent.name:
                findings.append(f"agentskills: {rel}: name {name!r} does not match parent directory {skill_md.parent.name!r}")
        if not isinstance(desc, str) or not desc.strip():
            findings.append(f"agentskills: {rel}: missing frontmatter 'description'")
        else:
            if len(desc) > 1024:
                findings.append(f"agentskills: {rel}: description exceeds 1024 chars ({len(desc)})")
            if "<" in desc or ">" in desc:
                findings.append(f"agentskills: {rel}: description contains XML angle bracket '<' or '>'")
            findings.extend(check_skill_description_frontload(desc, fm.get("when_to_use"), rel))
        if "allowed-tools" in fm:
            findings.append(f"agentskills: {rel}: forbidden frontmatter 'allowed-tools' (closed #25)")
        if "compatibility" in fm and fm.get("compatibility") is not None:
            compat = fm.get("compatibility")
            if not isinstance(compat, str):
                findings.append(f"agentskills: {rel}: compatibility must be a string")
            elif len(compat) > 500:
                findings.append(f"agentskills: {rel}: compatibility exceeds 500 chars ({len(compat)})")
        body_lines = len(body.splitlines())
        if body_lines >= 500:
            findings.append(f"agentskills: {rel}: body has {body_lines} lines (must be < 500)")
        if rel in {"harness/skills/chaos-engine/SKILL.md", "skills/chaos-engine/SKILL.md"}:
            words = len(body.split())
            if words >= 500:
                findings.append(f"agentskills: {rel}: startup router has {words} words (must be < 500)")

        # Registration check
        if skill_md.is_relative_to(hroot / "skills"):
            h_rel = skill_md.relative_to(hroot).as_posix()
            if has_index and h_rel not in indexed_paths:
                findings.append(f"agentskills: {rel}: unregistered in harness-index.json")
        elif skill_md.is_relative_to(root / "addons"):
            a_rel = skill_md.relative_to(root / "addons")
            if len(a_rel.parts) < 2:
                findings.append(f"agentskills: {rel}: stray SKILL.md directly under addons/")
                continue
            addon_dir = root / "addons" / a_rel.parts[0]
            if not _safe_contained(addon_dir, root, root_res):
                findings.append(f"agentskills: {rel}: symlinked addon directory refused")
                continue
            addon_res = addon_dir.resolve()
            addon_json = addon_dir / "addon.json"
            aj_doc: dict | None = None
            if addon_json.is_file() and _safe_contained(addon_json, addon_dir, addon_res):
                try:
                    loaded = json.loads(addon_json.read_text(encoding="utf-8"))
                    aj_doc = loaded if isinstance(loaded, dict) else None
                except (OSError, ValueError):
                    aj_doc = None
            aj_meta_ok = (
                aj_doc is not None
                and aj_doc.get("kind") == "addon"
                and aj_doc.get("name") == addon_dir.name
                and isinstance(aj_doc.get("router"), str)
                and aj_doc.get("router") == "SKILL.md"
            )
            if len(a_rel.parts) == 2:
                registered = (f"addons/{a_rel.as_posix()}" in indexed_paths) or (aj_meta_ok and aj_doc["router"] == a_rel.parts[1])
                if not registered:
                    findings.append(f"agentskills: {rel}: unregistered in harness-index.json or valid addon.json")
            else:
                parent_skill = addon_dir / "SKILL.md"
                scripts_dir = addon_dir / "scripts"
                ctl_blobs = ""
                if scripts_dir.is_dir() and _safe_contained(scripts_dir, addon_dir, addon_res):
                    try:
                        chunks: list[str] = []
                        for p in sorted(scripts_dir.glob("*_ctl.py")):
                            if p.is_file() and _safe_contained(p, addon_dir, addon_res):
                                chunks.append(p.read_text(encoding="utf-8", errors="replace"))
                        ctl_blobs = "\n".join(chunks)
                    except OSError as exc:
                        findings.append(f"agentskills: {rel}: unreadable scripts/: {exc}")
                parent_text = ""
                if parent_skill.is_file() and _safe_contained(parent_skill, addon_dir, addon_res):
                    try:
                        parent_text = parent_skill.read_text(encoding="utf-8", errors="replace")
                    except OSError as exc:
                        findings.append(f"agentskills: {rel}: unreadable parent SKILL.md: {exc}")
                sub_rel = a_rel.relative_to(a_rel.parts[0]).as_posix()
                slug = a_rel.parts[-2]
                in_skills_dir = len(a_rel.parts) == 4 and a_rel.parts[1] == "skills"
                aj_entries: set[str] = set()
                if aj_meta_ok and aj_doc is not None:
                    for field in ("skills", "subskills"):
                        val = aj_doc.get(field)
                        if isinstance(val, list):
                            for x in val:
                                if isinstance(x, str):
                                    aj_entries.add(x)
                                elif isinstance(x, dict):
                                    for k in ("path", "name"):
                                        if isinstance(x.get(k), str):
                                            aj_entries.add(x[k])
                        elif isinstance(val, dict):
                            aj_entries.update(str(k) for k, v in val.items() if v)
                sub_rel_re = re.compile(rf"(?<![A-Za-z0-9_./-])(?:\./)?{re.escape(sub_rel)}(?![A-Za-z0-9_./-])")
                slug_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(slug)}(?![A-Za-z0-9_-])")
                in_aj = sub_rel in aj_entries or (in_skills_dir and slug in aj_entries)
                registered = (
                    (f"addons/{a_rel.as_posix()}" in indexed_paths)
                    or bool(parent_text and sub_rel_re.search(parent_text))
                    or in_aj
                    or bool(slug_re.search(ctl_blobs))
                )
                if not registered:
                    findings.append(f"agentskills: {rel}: unregistered in parent SKILL.md, addon.json, or *_ctl.py")
    return findings

def check_portable_skill_path_hygiene(root: Path = ROOT) -> list[str]:
    """Phase-5 gate: reject raw `python3 .chaos-engine/` or hardcoded `.chaos-engine/` runtime paths in portable SKILL.md."""
    findings: list[str] = []
    sroot = skills_root(root)
    if not sroot.is_dir():
        return findings
    for skill_md in sorted(sroot.glob("*/SKILL.md")):
        rel = skill_md.relative_to(root).as_posix()
        for lineno, line in enumerate(skill_md.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            lowered = line.casefold()
            if "external-example" in lowered or "repo-only" in lowered:
                continue
            m = _RAW_CE_PATH_RE.search(line)
            if m:
                findings.append(f"path-hygiene: {rel}:{lineno}: hardcoded {m.group(0)!r} in portable SKILL.md")
    return findings

def has_fork_context(text: str) -> bool:
    """True when YAML frontmatter sets `context: fork` (plain, quoted, commented, or block scalar)."""
    fm, _body, err = _parse_yaml_frontmatter_strict(text.lstrip("\ufeff"))
    if err is not None or fm is None:
        return False
    val = fm.get("context")
    return isinstance(val, str) and val.strip().casefold() == "fork"

def check_no_fork_context_skills(root: Path = ROOT, *, single_agent: bool = False) -> list[str]:
    """Deny `context: fork` skills in single-agent mode with cycle-safe walk & symlink containment."""
    if not single_agent:
        return []
    import os

    root_resolved = root.resolve()
    findings: list[str] = []
    visited: set[tuple[int, int, bool]] = set()
    roots = [("harness/skills", True), ("skills", True), ("addons", False)]
    for vbase in ("vendor", "harness/vendor"):
        vd = root / vbase
        if vd.is_dir():
            for child in sorted(vd.iterdir()):
                if (child / "skills").is_dir():
                    roots.append((f"{vbase}/{child.name}/skills", True))
    for base_name, inside_skills in roots:
        top = root / base_name
        if not top.exists() and not top.is_symlink():
            continue
        if top.is_symlink():
            findings.append(f"skill-guard: {base_name}: symlinked skill root refused")
            continue
        if not top.is_dir():
            continue
        stack: list[tuple[Path, bool, int]] = [(top, inside_skills, 0)]
        while stack:
            cur, in_sk, depth = stack.pop()
            try:
                cur_res = cur.resolve()
                if not cur_res.is_relative_to(root_resolved):
                    findings.append(f"skill-guard: {cur}: escaped root refused")
                    continue
                st = os.stat(cur)
            except OSError as exc:
                findings.append(f"skill-guard: {cur}: unreadable dir: {exc}")
                continue
            key = (st.st_dev, st.st_ino, in_sk)
            if st.st_ino and key in visited:
                continue
            visited.add(key)
            try:
                entries = sorted(cur.iterdir())
            except OSError as exc:
                findings.append(f"skill-guard: {cur}: cannot list dir: {exc}")
                continue
            for entry in entries:
                is_addon_top = base_name == "addons" and depth == 1
                if entry.is_dir():
                    next_in = in_sk or (base_name == "addons" and depth == 1 and entry.name == "skills")
                    stack.append((entry, next_in, depth + 1))
                elif (in_sk or is_addon_top) and entry.name == "SKILL.md":
                    rel = entry.relative_to(root).as_posix() if entry.is_relative_to(root) else str(entry)
                    if entry.is_symlink():
                        findings.append(f"skill-guard: {rel}: symlinked SKILL.md refused")
                        continue
                    try:
                        txt = entry.read_text(encoding="utf-8", errors="strict")
                    except (OSError, UnicodeDecodeError) as exc:
                        findings.append(f"skill-guard: {rel}: unreadable SKILL.md: {exc}")
                        continue
                    fm, _body, err = _parse_yaml_frontmatter_strict(txt.lstrip("\ufeff"))
                    if err is not None or fm is None:
                        findings.append(f"skill-guard: {rel}: unparseable frontmatter: {err}")
                        continue
                    val = fm.get("context")
                    if isinstance(val, str) and val.strip().casefold() == "fork":
                        findings.append(f"skill-guard: {rel}: `context: fork` denied in single-agent mode")
    return sorted(findings)

def check_prompt_hobbles(root: Path = ROOT) -> list[str]:
    """Fail on explicit-reasoning-scaffold errors across core skills, identity, companions, and addons (#1019)."""
    hroot = harness_root(root)
    paths: list[Path] = []
    if (hroot / "skills").is_dir():
        paths.extend(sorted((hroot / "skills").glob("*/SKILL.md")))
    if (hroot / "identity.md").is_file():
        paths.append(hroot / "identity.md")
    if (hroot / "companions").is_dir():
        paths.extend(sorted((hroot / "companions").glob("*.md")))
    if (root / "addons").is_dir():
        paths.extend(sorted((root / "addons").glob("*/skills/*/SKILL.md")))
    if str(hroot) not in sys.path:
        sys.path.insert(0, str(hroot))
    from runtime import context_rot

    report = context_rot.audit_prompt_hobbles(paths, strict_ci=False)
    return [
        f"prompt-hobble: {item['rule']}: {item['path']}: {item['detail']}"
        for item in report["findings"]
        if item["severity"] == "error"
    ]

_AK=frozenset({"name","description","tools","disallowedTools","model","permissionMode","maxTurns","autoCompactWindow","skills","mcpServers","hooks","memory","background","omitClaudeMd","effort","isolation","color","initialPrompt","experimental"})
def _rfm(p):
 t=p.read_text("utf-8","replace").lstrip("\ufeff")
 return _parse_yaml_frontmatter_strict(t)[0::2] if t.startswith("---") else (None,None)
def validate_host_agents_and_hooks(root: Path = ROOT) -> list[str]:
 o,dr,cd,ad=[],[],root/".claude",root/".claude/agents"
 if cd.is_symlink():return["hook:.claude:symlink"]
 if ad.is_symlink():o+=["agent:.claude/agents:symlink"]
 else:
  for p in sorted(ad.glob("*.md"))if ad.is_dir()else():
   if p.is_symlink():o+=[f"agent:{p.name}:symlink"];continue
   if not p.is_file():continue
   fm,e=_rfm(p)
   if e:o+=[f"agent:{p.name}:{e}"];continue
   o+=[f"agent:{p.name}:use 'tools' not 'allowedTools'"if k=="allowedTools"else f"agent:{p.name}:unknown {k!r}"for k in fm or()if k not in _AK]
   dv=(fm or{}).get("disallowedTools")
   if any("("in str(x)for x in(dv if isinstance(dv,list)else([dv]if dv else()))):o+=[f"agent:{p.name}:disallowedTools '('"]
   if isinstance(ds:=(fm or{}).get("description"),str):dr+=[(-(-len(ds)//4),p.name)]
 if sum(x for x,_ in dr)>15000:o+=[f"agent:desc {sum(x for x,_ in dr)}>15000 {sorted(dr,reverse=True)[:5]}"]
 for p in sorted(cd.glob("settings*.json"))if cd.is_dir()else():
  if p.is_symlink():o+=[f"hook:{p.name}:symlink"];continue
  if not p.is_file():continue
  try:hk=json.loads(p.read_text("utf-8")).get("hooks")or{}
  except(OSError,ValueError,AttributeError)as e:o+=[f"hook:{p.name}:{e}"];continue
  for ev,gs in hk.items()if isinstance(hk,dict)else():
   for g in gs if isinstance(gs,list)else():
    for h in g.get("hooks",())if isinstance(g,dict)and isinstance(g.get("hooks"),list)else():
     if isinstance(h,dict)and isinstance(t:=h.get("timeout"),(int,float))and not isinstance(t,bool)and(t>600 or t<=0):o+=[f"hook:{p.name}:{ev}:timeout {t}"]
     if isinstance(h,dict)and h.get("once")is True:o+=[f"hook:{p.name}:{ev}:once"]
 return o
def validate_scoped_rules(root: Path = ROOT) -> list[str]:
 o,cd,rd=[],root/".claude",root/".claude/rules"
 if cd.is_symlink():return["rule:.claude:symlink"]
 if rd.is_symlink():return["rule:.claude/rules:symlink"]
 for p in sorted(rd.rglob("*"))if rd.is_dir()else():
  rel=p.relative_to(rd).as_posix()
  if p.is_symlink():o+=[f"rule:{rel}:symlink"];continue
  if p.suffix!=".md"or not p.is_file():continue
  if len(p.read_text("utf-8","replace").splitlines())>=80:o+=[f"rule:{rel}:>=80"]
  fm,e=_rfm(p)
  o+=[f"rule:{rel}:{e or'no fm'}"]if e or fm is None else[f"rule:{rel}:unknown {k!r}"for k in fm if k!="paths"]
 return o

def check_hub_packs(root: Path = ROOT) -> list[str]:
    from runtime.skill_federation import verify_hub_pack
    out: list[str] = []
    for base in (root / "harness" / "manifests", root / "addons"):
        if not base.is_dir():
            continue
        for pack in sorted(base.rglob("hub-pack.json")):
            try:
                doc = json.loads(pack.read_text(encoding="utf-8"))
                if (
                    not isinstance(doc, dict)
                    or not isinstance(doc.get("resources", []), list)
                    or any(not isinstance(r, dict) for r in doc.get("resources", []))
                    or not isinstance(doc.get("modules", []), list)
                    or any(
                        not isinstance(m, dict) or ("resources" in m and not isinstance(m["resources"], list))
                        for m in doc.get("modules", [])
                    )
                ):
                    raise ValueError("invalid hub-pack schema")
                bad = verify_hub_pack(doc, pack.parent)
                out.extend(f"hub-pack:{pack.relative_to(root).as_posix()}:{p}" for p in bad)
            except (OSError, ValueError, TypeError) as exc:
                out.append(f"hub-pack:{pack.relative_to(root).as_posix()}:invalid:{exc}")
    return out
_FENCE_RE = re.compile(r"^([ \t]*)```[ \t]*([A-Za-z0-9_+-]*)[^\n`]*\n(.*?)^\1```[ \t]*$", re.M | re.S)
_DUP_TERM_RE = re.compile(r"\);[ \t]*\r?\n[ \t]*\);")
_JS_SKIP_RE = re.compile(r"//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`", re.S)
def snippet_findings(text: str, rel: str) -> list[str]:
    """Zero-dep fenced-code gate: python ast, json, ts/js delimiters + duplicated `);`."""
    import ast
    import textwrap
    out: list[str] = []
    for m in _FENCE_RE.finditer(text):
        lang, body = m.group(2).lower(), textwrap.dedent(m.group(3))
        line = text.count("\n", 0, m.start()) + 1
        if lang in {"python", "py"}:
            try:
                ast.parse(body)
            except SyntaxError as exc:
                if "..." not in body and "# ellipsis" not in body:
                    out.append(f"snippet:{rel}:{line}:python:{exc.msg}")
        elif lang == "json":
            try:
                json.loads(body)
            except ValueError as exc:
                if "..." not in body and "//" not in body:
                    out.append(f"snippet:{rel}:{line}:json:{exc.msg}")
        elif lang in {"ts", "typescript", "js", "javascript", "tsx", "jsx"}:
            code, stack, bad = _JS_SKIP_RE.sub("", body), [], False
            for ch in code:
                if ch in "([{":
                    stack.append(")]}"["([{".index(ch)])
                elif ch in ")]}" and (not stack or stack.pop() != ch):
                    bad = True
                    break
            if bad or stack:
                out.append(f"snippet:{rel}:{line}:{lang}:unbalanced delimiters")
            if _DUP_TERM_RE.search(code):
                out.append(f"snippet:{rel}:{line}:{lang}:duplicated ');' terminator")
    return out
def license_placeholder_findings(text: str, rel: str) -> list[str]:
    head = text.split("APPENDIX: How to apply", 1)[0]
    return [f"license:{rel}:placeholder {ph}" for ph in ("[yyyy]", "[name of copyright owner]") if ph in head]
def check_fenced_snippets(root: Path = ROOT) -> list[str]:
    out: list[str] = []
    for pat in ("harness/skills/**/SKILL.md", "harness/references/**/*.md", "addons/**/SKILL.md"):
        for p in sorted(root.glob(pat)):
            if p.is_file() and not p.is_symlink():
                out += snippet_findings(p.read_text("utf-8", "replace"), p.relative_to(root).as_posix())
    for pat in ("LICENSE*", "harness/skills/**/LICENSE*", "addons/**/LICENSE*"):
        for p in sorted(root.glob(pat)):
            if p.is_file() and not p.is_symlink():
                out += license_placeholder_findings(p.read_text("utf-8", "replace"), p.relative_to(root).as_posix())
    return out
def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["--check"], ["--check", "--single-agent"]):
        print("usage: python3 scripts/ci/validate_skills.py --check [--single-agent]", file=sys.stderr)
        return 2
    findings = [
        *check_listing_budget(),
        *check_l2_index_and_links(),
        *check_docs_sync_and_links(),
        *check_harness_map_and_l1_catalog_parity(),
        *check_agentskills_frontmatter_and_body(),
        *check_skill_content_smuggling(),
        *check_portable_skill_path_hygiene(),
        *check_no_fork_context_skills(single_agent="--single-agent" in args),
        *check_prompt_hobbles(ROOT),
        *validate_host_agents_and_hooks(ROOT),
        *validate_scoped_rules(ROOT),
        *check_hub_packs(ROOT),
        *check_fenced_snippets(ROOT),
        *__import__("skill_security").scan_tree(ROOT),
    ]
    for item in findings:
        print(item, file=sys.stderr)
    return 1 if findings else 0

if __name__ == "__main__":
    raise SystemExit(main())
