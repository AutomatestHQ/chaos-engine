"""Hosted-assistant bot-compat linter & canonical export adapter (#1302). Pure stdlib."""
from __future__ import annotations
import hashlib, json, os, re, shutil
from pathlib import Path
from typing import Any
from runtime import skill_lint
_ALLOWED_TOP_DIRS = frozenset({"scripts", "references", "assets"})
_ASSET_MAP_DIRS = frozenset({"templates", "schemas", "rules", "brand"})
_SKIP = frozenset({".git", "__pycache__", ".DS_Store", ".pytest_cache", ".chaos-engine-state"})
_BAD_END_RE = re.compile(r"(?:,\s*and\.|\band\.|\bor\.|\bwith\.|\bfor\.|\bto\.)$", re.I)
_BAD_IMP_RE = re.compile(r"^(?:select|create|run|build|use|check|scan|handle|parse|manage|automate|configure|install|verify|generate|audit|load|export|import|fix|make|write|read|process|find|fetch|query|deploy|test|debug|lint|validate|inspect)\b", re.I)
_MUTATE_RE = re.compile(r"\b(?:delete|remove|rm\s+-|publish|send\s+(?:email|message|pr)|post\s+to|deploy|secret|credential|api[-_ ]key)\b", re.I)
_GUARD_RE = re.compile(r"(?:owner|explicit\s+yes|confirm|ask\s+first|never\s+(?:print|store|commit|publish)|do\s+not\s+(?:delete|send|publish|store|print))", re.I)
_EXT_LINK_RE = re.compile(r"\[[^\]]*\]\((\.\./[^)#\s]+)(?:#[^)\s]*)?\)")
_CHAOS_URI_RE = re.compile(r"chaos://[a-z0-9._-]+/[^\s)\]`\"'>]+")
_REDIRECT_RE = re.compile(r"(?i)\b(?:moved\s+to|redirect(?:s|ed)?\s+to|alias\s+for|see\s+skill\s+`?[a-z0-9-]+`?\s+instead|pointer\s+to)\b")
_GIT_SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b", re.I)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SEC_RE = re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
_MAX_FILES, _WARN_FILES, _MAX_HELPER_BYTES, _MAX_SKILL_MD_BYTES = 100, 80, 102_400, 3584
def _iter_skill_files(sdir: Path) -> list[Path]:
    out: list[Path] = []
    for root, dirs, files in os.walk(sdir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP and not (Path(root) / d).is_symlink())
        for fn in sorted(files):
            if fn in _SKIP or fn.endswith(".pyc"): continue
            fp = Path(root) / fn
            if not fp.is_symlink() and fp.is_file(): out.append(fp)
    return out
def _desc_issues(desc: str) -> tuple[list[str], list[str]]:
    errs: list[str] = []; warns: list[str] = []
    if len(desc) > 160: errs.append(f"BOT-02: description length {len(desc)} > 160")
    if _BAD_END_RE.search(desc): errs.append("BOT-02: description ends mid-sentence or with dangling conjunction")
    if not desc.casefold().startswith("use when "):
        if _BAD_IMP_RE.match(desc) or re.match(r"^[A-Z][a-z]+(?:\s+[a-z]+){0,3}:\s", desc):
            errs.append("BOT-02: description ungrammatical after mechanical 'Use when ' prefix")
        else:
            warns.append("BOT-02: description does not start with 'Use when '")
    if len(desc) < 40: warns.append("BOT-02: description < 40 chars (low trigger signal)")
    if "do not use" not in desc.casefold(): warns.append("BOT-12: missing 'Do NOT use' boundary")
    return errs, warns
def _is_redirect_only_pointer(body: str, vals: dict[str, str]) -> bool:
    if vals.get("deprecated", "").strip().casefold() == "true": return False
    lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return 0 < len(lines) <= 4 and len(body.encode("utf-8")) <= 600 and bool(_REDIRECT_RE.search(body))
def lint_bot_compat(
    skill_dir: Path,
    *,
    reserved_names: frozenset[str] | set[str] = frozenset(),
    seen_slugs: set[str] | None = None,
    check_privacy: bool = True,
) -> dict[str, Any]:
    """Check one skill folder against BOT-01..BOT-12."""
    sdir = Path(skill_dir).resolve(); smd = sdir / "SKILL.md"
    if not sdir.is_dir() or not smd.is_file() or smd.is_symlink():
        return {"ok": False, "slug": sdir.name, "path": str(sdir), "errors": ["BOT-03: missing SKILL.md"], "warnings": [], "file_count": 0}
    raw = smd.read_bytes(); text = raw.decode("utf-8", errors="replace")
    vals, _raws, body, fm_errs = skill_lint.parse_frontmatter_strict(text)
    errs: list[str] = [f"BOT-01: {e}" for e in fm_errs]; warns: list[str] = []
    slug = vals.get("name", "").strip()
    if not slug or len(slug) > 64 or not skill_lint._SLUG.fullmatch(slug): errs.append(f"BOT-01: invalid slug '{slug}'")
    if slug.casefold() in {n.casefold() for n in reserved_names}: errs.append(f"BOT-01: reserved name collision '{slug}'")
    if seen_slugs is not None:
        if slug.casefold() in seen_slugs: errs.append(f"BOT-01: duplicate slug '{slug}'")
        elif slug: seen_slugs.add(slug.casefold())
    desc = vals.get("description", "").strip()
    if not desc: errs.append("BOT-02: missing description")
    else:
        de, dw = _desc_issues(desc); errs.extend(de); warns.extend(dw)
    files = _iter_skill_files(sdir); nfiles = len(files)
    if nfiles > _MAX_FILES: errs.append(f"BOT-03: file count {nfiles} > {_MAX_FILES}")
    elif nfiles > _WARN_FILES: warns.append(f"BOT-03: file count {nfiles} > {_WARN_FILES}")
    if len(raw) > _MAX_SKILL_MD_BYTES: warns.append(f"BOT-03: SKILL.md {len(raw)} B > {_MAX_SKILL_MD_BYTES} B")
    hashes: dict[str, str] = {}
    for fp in files:
        rel = fp.relative_to(sdir).as_posix()
        if rel == "SKILL.md": continue
        parts = rel.split("/")
        if len(parts) == 1 or parts[0] not in _ALLOWED_TOP_DIRS:
            errs.append(f"BOT-04: non-canonical helper path '{rel}'")
        sz = fp.stat().st_size
        if sz > _MAX_HELPER_BYTES: warns.append(f"BOT-03: helper '{rel}' {sz} B > {_MAX_HELPER_BYTES} B")
        digest = hashlib.sha256(fp.read_bytes()).hexdigest()
        if digest in hashes: errs.append(f"BOT-04: duplicate content at '{rel}' and '{hashes[digest]}'")
        else: hashes[digest] = rel
    for tgt in _EXT_LINK_RE.findall(body): errs.append(f"BOT-05: out-of-folder link '{tgt}'")
    has_fallback = bool(re.search(r"(?i)\b(?:fallback|without\s+tool\.py|if\s+unavailable|hookless)\b", body))
    if _CHAOS_URI_RE.search(body) and not has_fallback: errs.append("BOT-05: chaos:// URI without hookless fallback")
    if "tool.py" in body and not has_fallback: warns.append("BOT-05: references tool.py without hookless fallback")
    if _MUTATE_RE.search(body) and not _GUARD_RE.search(body): errs.append("BOT-06: mutating skill missing inline hookless safety guardrail")
    if _is_redirect_only_pointer(body, vals): errs.append("BOT-08: redirect-only pointer skill (use Absorb->Deprecate->Verify->Remove)")
    if check_privacy:
        for fp in files:
            if fp.suffix.lower() not in {".md", ".py", ".json", ".txt", ".yaml", ".yml"}: continue
            scrubbed = _GIT_SHA_RE.sub("", fp.read_text(encoding="utf-8", errors="replace"))
            rel = fp.relative_to(sdir).as_posix()
            if _EMAIL_RE.search(scrubbed): errs.append(f"BOT-07: email address in '{rel}'")
            if _SEC_RE.search(scrubbed): errs.append(f"BOT-07: secret token in '{rel}'")
    return {"ok": not errs, "slug": slug or sdir.name, "path": str(sdir), "errors": errs, "warnings": warns, "file_count": nfiles}
def _canonical_export_rel(rel: str) -> str:
    parts = rel.split("/")
    if rel == "SKILL.md": return "SKILL.md"
    if len(parts) >= 2 and parts[0] in _ALLOWED_TOP_DIRS: return rel
    if len(parts) >= 2 and parts[0] in _ASSET_MAP_DIRS: return f"assets/{rel}"
    return f"references/{rel}"
def export_bot_skill(
    skill_dir: Path,
    dest_dir: Path,
    *,
    source_repo: str,
    commit_sha: str,
    alias: str | None = None,
    description_override: str | None = None,
) -> dict[str, Any]:
    """Export one skill into a bot-ready folder with canonical paths and PROVENANCE.json."""
    src = Path(skill_dir).resolve(); dst = Path(dest_dir).resolve()
    files = _iter_skill_files(src)
    smd = src / "SKILL.md"
    if not smd.is_file() or smd.is_symlink(): raise ValueError(f"missing SKILL.md in {src}")
    vals, _, _, _ = skill_lint.parse_frontmatter_strict(smd.read_text(encoding="utf-8", errors="replace"))
    export_slug = alias or vals.get("name", src.name).strip()
    if dst.exists(): shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    emitted: list[dict[str, str]] = []; dropped: list[dict[str, str]] = []; seen_sha: dict[str, str] = {}; seen_dst: set[str] = set()
    for fp in files:
        rel = fp.relative_to(src).as_posix()
        data = fp.read_bytes()
        if rel == "SKILL.md":
            text = data.decode("utf-8", errors="replace")
            if alias: text = re.sub(r"(?m)^name:\s*.*$", f"name: {alias}", text, count=1)
            if description_override:
                q = json.dumps(description_override, ensure_ascii=False)
                text = re.sub(r"(?m)^description:\s*.*$", f"description: {q}", text, count=1)
            out_path = dst / "SKILL.md"; out_bytes = text.encode("utf-8")
            out_path.write_bytes(out_bytes)
            emitted.append({"src": rel, "dst": "SKILL.md", "sha256": hashlib.sha256(out_bytes).hexdigest()})
            continue
        if len(data) > _MAX_HELPER_BYTES:
            dropped.append({"src": rel, "reason": f"exceeds {_MAX_HELPER_BYTES} B"}); continue
        sha = hashlib.sha256(data).hexdigest()
        if sha in seen_sha:
            dropped.append({"src": rel, "reason": f"duplicate of {seen_sha[sha]}"}); continue
        target_rel = _canonical_export_rel(rel)
        if target_rel in seen_dst:
            dropped.append({"src": rel, "reason": f"path collision with {target_rel}"}); continue
        if len(emitted) >= _MAX_FILES - 1:  # reserve 1 slot for PROVENANCE.json
            dropped.append({"src": rel, "reason": f"exceeds {_MAX_FILES}-file cap"}); continue
        out_path = (dst / target_rel).resolve()
        if not out_path.is_relative_to(dst):
            dropped.append({"src": rel, "reason": "path escape blocked"}); continue
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
        seen_sha[sha] = target_rel; seen_dst.add(target_rel)
        emitted.append({"src": rel, "dst": target_rel, "sha256": sha})
    prov = {"schema": "ce.bot-provenance/v1", "slug": export_slug, "source_repo": source_repo, "commit_sha": commit_sha, "files": emitted, "dropped": dropped}
    prov_path = dst / "references" / "PROVENANCE.json"
    prov_path.parent.mkdir(parents=True, exist_ok=True)
    prov_path.write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return prov
