"""Install SHAFT skills with the per-file plan, cache, and kept-edits rules."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
from collections.abc import Mapping
from pathlib import Path

import bootstrap


def _load_detect():
    import sys

    path = Path(__file__).resolve().parent / "detect.py"
    spec = importlib.util.spec_from_file_location("ce_shaft_detect", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"CE-INSTALL-FAILED: missing {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


detect = _load_detect()

REPOSITORY = "ShaftHQ/shaft"
TREE_PREFIX = "shaft-skills"
USER = detect.USER
CORE = detect.CORE
ADDON_JSON = {
    USER: {
        "schemaVersion": 1,
        "kind": "addon",
        "name": USER,
        "description": "SHAFT skills for a project that depends on SHAFT_ENGINE.",
        "useWhen": "The project declares an io.github.shafthq SHAFT dependency.",
        "requires": [],
    },
    CORE: {
        "schemaVersion": 1,
        "kind": "addon",
        "name": CORE,
        "description": "SHAFT skills for a checkout of ShaftHQ/shaft.",
        "useWhen": "This directory is the SHAFT_ENGINE repository.",
        "requires": [USER],
        "distribution": "repository",
    },
}


def _origin(url: str, *, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    origin = str(env.get("CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN") or "").strip().rstrip("/")
    if not origin:
        return url
    for prefix in (
        "https://raw.githubusercontent.com",
        "https://api.github.com",
        "https://codeload.github.com",
        "https://github.com",
    ):
        if url.startswith(prefix):
            return origin + url[len(prefix) :]
    return url


def _read(opener, url: str, *, environ: Mapping[str, str] | None = None) -> bytes:
    """Fetch one SHAFT URL.

    ``CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN`` redirects this pack's downloads.
    The harness fixture origin must not capture them when that variable is
    unset, so a local-clone harness install can still pin skills from GitHub.
    """
    env = os.environ if environ is None else environ
    if str(env.get("CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN") or "").strip():
        return bootstrap._read_url_bytes(opener, _origin(url, environ=env), rewrite=False)
    return bootstrap._read_url_bytes(opener, url, rewrite=False)


def _json(opener, url: str, *, environ: Mapping[str, str] | None = None) -> dict:
    document = json.loads(_read(opener, url, environ=environ).decode("utf-8"))
    if not isinstance(document, dict):
        raise ValueError("CE-INSTALL-FAILED: SHAFT response is invalid")
    return document


def _refuse(ref: str) -> None:
    if ref in {"", "latest", "main"} or detect.TAG.fullmatch(ref):
        if ref and not bootstrap.valid_branch(ref):
            raise ValueError(f"CE-INSTALL-FAILED: unsafe shaft ref {ref}")
        return
    raise ValueError(f"CE-INSTALL-FAILED: unsafe shaft ref {ref}")


def _refused_version(version: str) -> bool:
    """Path traversal and a dotted ``10.4.x`` ref are refused. SNAPSHOT and ranges are not."""
    if not version:
        return False
    if ".." in version or "\\" in version or version.startswith(("/", "-")) or "//" in version:
        return True
    return re.fullmatch(r"\d+\.\d+\.x", version, flags=re.IGNORECASE) is not None


def _latest_tag(opener) -> str:
    document = _json(opener, f"https://api.github.com/repos/{REPOSITORY}/releases/latest")
    tag = str(document.get("tag_name") or "").lstrip("v")
    _refuse(tag)
    if not detect.TAG.fullmatch(tag):
        raise ValueError("CE-INSTALL-FAILED: releases/latest is not a SHAFT tag")
    return tag


def _warn_latest(version: str, tag: str) -> None:
    print(
        f"warning: SHAFT version {version} is not a release tag; using {tag}. "
        "Override with --shaft-skills-version.",
        flush=True,
    )


def _stored(project: Path) -> dict:
    path = project / ".chaos-engine" / "addons" / USER / "receipt.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return document if isinstance(document, dict) else {}


def doctor_note(project: Path) -> dict[str, str] | None:
    """Warn on a user-project version mismatch, or when skills were never installed.

    Kind ``none`` and ``core`` stay quiet. A denied user project
    (``--without-shaft-engine-users``) stays quiet when the receipt tag is
    missing. A known version that differs from the receipt tag still warns.
    ``install.py`` loads ``detect.doctor_note``; this is the same warning.
    """
    return detect.doctor_note(Path(project))


def resolve_pin(project: Path, info: dict[str, object], opener, override: str) -> tuple[str, str]:
    """Return ``(tag, commit)``. Unknown versions reuse releases/latest until they change."""
    version = str(info.get("version") or "")
    chosen = (override or os.environ.get("CHAOS_ENGINE_SHAFT_SKILLS_VERSION") or "").strip()
    if chosen:
        if chosen == "latest":
            tag = _latest_tag(opener)
        else:
            _refuse(chosen)
            tag = chosen
    elif detect._known(version):
        _refuse(version)
        tag = version
    else:
        if _refused_version(version):
            raise ValueError(f"CE-INSTALL-FAILED: unsafe shaft ref {version}")
        receipt = _stored(project)
        if receipt.get("version") == version and detect.TAG.fullmatch(str(receipt.get("tag") or "")):
            tag = str(receipt["tag"])
        else:
            tag = _latest_tag(opener)
            _warn_latest(version or "(missing)", tag)
    if tag != "main":
        try:
            _refuse(tag)
        except ValueError:
            raise
    commit = _commit_for(opener, tag)
    if commit is None:
        fallback = _latest_tag(opener)
        _warn_latest(tag, fallback)
        commit = _commit_for(opener, fallback)
        if commit is None:
            raise ValueError(f"CE-INSTALL-FAILED: SHAFT tag {tag} does not resolve")
        tag = fallback
    return tag, commit


def _commit_for(opener, tag: str, *, environ: Mapping[str, str] | None = None) -> str | None:
    if tag == "main":
        url = f"https://api.github.com/repos/{REPOSITORY}/git/ref/heads/main"
    else:
        url = f"https://api.github.com/repos/{REPOSITORY}/git/ref/tags/{urllib.parse.quote(tag, safe='')}"
    try:
        document = _json(opener, url, environ=environ)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    obj = document.get("object")
    if not isinstance(obj, dict):
        raise ValueError("CE-INSTALL-FAILED: SHAFT ref is invalid")
    sha = str(obj.get("sha") or "")
    kind = str(obj.get("type") or "")
    if kind == "tag":
        peeled = _json(opener, f"https://api.github.com/repos/{REPOSITORY}/git/tags/{sha}", environ=environ)
        inner = peeled.get("object")
        sha = str(inner.get("sha") or "") if isinstance(inner, dict) else ""
    if bootstrap.COMMIT.fullmatch(sha) is None:
        raise ValueError("CE-INSTALL-FAILED: SHAFT commit is invalid")
    return sha


def _tree(opener, sha: str, *, environ: Mapping[str, str] | None = None) -> list[dict]:
    if "recursive=1" in sha:
        raise ValueError("CE-INSTALL-FAILED: recursive root listing is not used")
    url = f"https://api.github.com/repos/{REPOSITORY}/git/trees/{sha}"
    document = _json(opener, url, environ=environ)
    tree = document.get("tree")
    if document.get("truncated") is True or not isinstance(tree, list):
        raise ValueError("CE-INSTALL-FAILED: SHAFT tree listing is incomplete")
    rows = []
    for entry in tree:
        if isinstance(entry, dict):
            rows.append(entry)
    return rows


def _walk(opener, sha: str, prefix: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for entry in _tree(opener, sha):
        name = str(entry.get("path") or "")
        if not name or name in {".", ".."} or "/" in name:
            raise ValueError(f"CE-INSTALL-FAILED: unsafe shaft path {name}")
        relative = f"{prefix}/{name}" if prefix else name
        kind = entry.get("type")
        child = str(entry.get("sha") or "")
        if kind == "tree":
            found.extend(_walk(opener, child, relative))
        elif kind == "blob":
            found.append((relative, child))
        else:
            raise ValueError(f"CE-INSTALL-FAILED: unsupported shaft entry {relative}")
    return found


# The consumer offer lives beside the generated addon manifest, not in the skill tree.
USER_POST_INSTALL = "ce-addons/shaft-engine-users/post-install.json"


def _classify(relative: str, *, core: bool) -> tuple[str, str] | None:
    """Return ``(addon, installed path)``. Core checkouts do not get the consumer offer."""
    if relative == USER_POST_INSTALL:
        if core:
            return None
        return USER, "post-install.json"
    name = _addon_for(relative)
    if name is None:
        return None
    return name, relative


def _addon_for(relative: str) -> str | None:
    if relative.endswith("/post-install.json") or relative == "post-install.json":
        return None
    if relative.startswith("ce-addons/") or relative.startswith("scripts/") or relative.startswith("shaft-upgrader/"):
        return None
    if relative.startswith("ce-pack/"):
        return CORE
    name = relative.split("/", 1)[0]
    if name.startswith("shaft-") or relative.startswith("references/"):
        return USER
    return None


def _local_rows(project: Path) -> list[tuple[str, str, bytes]]:
    root = project / TREE_PREFIX
    rows = []
    if not root.is_dir():
        return rows
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            if path.is_symlink():
                raise ValueError(f"CE-INSTALL-FAILED: link: {path}")
            continue
        relative = path.relative_to(root).as_posix()
        if _addon_for(relative) is None:
            continue
        rows.append((relative, "", path.read_bytes()))
    return rows


def _remote_rows(opener, commit: str) -> list[tuple[str, str]]:
    root = _tree(opener, commit)
    skills = next((entry for entry in root if entry.get("path") == TREE_PREFIX and entry.get("type") == "tree"), None)
    if skills is None:
        raise ValueError("CE-INSTALL-FAILED: shaft-skills tree is missing")
    return _walk(opener, str(skills.get("sha") or ""), "")


def _installed_index(project: Path, name: str) -> tuple[dict[str, str], dict[str, str]]:
    root = project / ".chaos-engine" / "addons" / name
    receipt = _stored(project) if name == USER else {}
    files = receipt.get("files") if isinstance(receipt.get("files"), dict) else {}
    base = {str(key): str(value) for key, value in files.items()}
    local: dict[str, str] = {}
    if not root.is_dir():
        return base, local
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"CE-INSTALL-FAILED: link: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative in {"addon.json", "receipt.json"}:
            continue
        local[relative] = bootstrap.payload_sha256(path.read_bytes())
    return base, local


def _shaft_cache(blob_sha: str) -> Path:
    return bootstrap.core_blob_cache_root().parent / f"shaft-{blob_sha}"


def _cached_shaft(blob_sha: str) -> bytes | None:
    path = _shaft_cache(blob_sha)
    try:
        if path.is_file() and not path.is_symlink():
            content = path.read_bytes()
        else:
            return None
    except OSError:
        return None
    if bootstrap.git_blob_sha1(content) == blob_sha or bootstrap.git_blob_sha1(bootstrap.normalize_payload(content)) == blob_sha:
        return content
    return None


def _store_shaft(blob_sha: str, content: bytes) -> None:
    path = _shaft_cache(blob_sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)


def _matches_blob(content: bytes, blob_sha: str) -> bool:
    return blob_sha in {
        bootstrap.git_blob_sha1(content),
        bootstrap.git_blob_sha1(bootstrap.normalize_payload(content)),
    }


def _fetch_blob(opener, commit: str, relative: str, blob_sha: str, *, offline: bool) -> tuple[bytes, bool]:
    cached = _cached_shaft(blob_sha)
    if cached is not None:
        return cached, False
    if offline:
        raise urllib.error.URLError(f"offline cache miss: {relative}")
    url = f"https://raw.githubusercontent.com/{REPOSITORY}/{commit}/{TREE_PREFIX}/{relative}"
    content = _read(opener, url)
    if not _matches_blob(content, blob_sha):
        raise ValueError(f"CE-INSTALL-FAILED: blob hash mismatch: {relative}")
    _store_shaft(blob_sha, content)
    bootstrap.store_cached_blob(bootstrap.payload_sha256(content), content)
    return content, True


def _copy_previous(project: Path, source: Path, names: tuple[str, ...]) -> None:
    for name in names:
        root = project / ".chaos-engine" / "addons" / name
        if not root.is_dir():
            continue
        destination = source / "addons" / name
        if destination.exists():
            shutil.rmtree(destination)
        destination.mkdir(parents=True, exist_ok=True)
        for path in sorted(root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def _keep_edited(project: Path, names: tuple[str, ...]) -> None:
    stamp = bootstrap.time.strftime("%Y%m%dT%H%M%SZ", bootstrap.time.gmtime())
    for name in names:
        base, local = _installed_index(project, name)
        root = project / ".chaos-engine" / "addons" / name
        for relative, digest in local.items():
            if base.get(relative) in {None, digest}:
                continue
            source_path = root / relative
            if source_path.is_file():
                bootstrap._copy_kept(project, stamp, f"addons/{name}/{relative}", source_path)


def _write_addon(source: Path, name: str, files: dict[str, bytes], receipt: dict[str, object]) -> None:
    root = source / "addons" / name
    root.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bootstrap.normalize_payload(content))
    (root / "addon.json").write_text(json.dumps(ADDON_JSON[name], indent=2) + "\n", encoding="utf-8")
    if name == USER:
        (root / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _quiet(*, environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("CHAOS_ENGINE_QUIET") or "") == "1"


def prepare(project: Path, source: Path, opener, *, requested: set[str] | None = None, removed: set[str] | None = None) -> dict[str, object]:
    """Put selected SHAFT add-ons into ``source/addons`` before the core publish."""
    project = Path(project)
    source = Path(source)
    prepare.downloads = 0  # type: ignore[attr-defined]
    requested = detect._canon(requested)
    removed = detect._canon(removed)
    # The catalog must see both add-ons to refuse this pair. Do not remember it.
    refused = USER in removed and CORE in requested
    if not refused:
        detect.record_flags(project, requested, removed)
    explicit = requested & set(detect.NAMES)
    if not refused and (USER in removed or (USER in detect.denied(project) and USER not in requested)):
        _keep_edited(project, detect.NAMES)
        return {"status": "opt-out", "downloads": 0}
    if detect.no_auto() and not explicit:
        _copy_previous(project, source, detect.NAMES)
        return {"status": "disabled", "downloads": 0}
    info = detect.detect(project)
    if info["kind"] == "none" and not explicit:
        if (project / ".chaos-engine" / "addons" / USER).is_dir():
            _keep_edited(project, detect.NAMES)
        return {"status": "absent", "downloads": 0}
    dry_run = os.environ.get("CHAOS_ENGINE_DRY_RUN") == "1"
    offline = os.environ.get("CHAOS_ENGINE_OFFLINE") == "1"
    try:
        return _install_into(project, source, opener, info, dry_run=dry_run, offline=offline)
    except ValueError as error:
        if str(error).startswith("CE-INSTALL-FAILED"):
            raise
        print(f"warning: SHAFT skills were not updated ({error}). The previous add-on tree was kept.", flush=True)
        _copy_previous(project, source, detect.NAMES)
        return {"status": "kept", "downloads": 0}
    except (OSError, urllib.error.URLError) as error:
        print(f"warning: SHAFT skills were not updated ({error}). The previous add-on tree was kept.", flush=True)
        _copy_previous(project, source, detect.NAMES)
        return {"status": "kept", "downloads": int(getattr(prepare, "downloads", 0))}


def _install_into(project, source, opener, info, *, dry_run: bool, offline: bool) -> dict[str, object]:
    override = (os.environ.get("CHAOS_ENGINE_SHAFT_SKILLS_VERSION") or "").strip()
    local = info["kind"] == "core"
    if local:
        tag, commit = "local", "local"
        listed = _local_rows(project)
    else:
        tag, commit = resolve_pin(project, info, opener, override)
        listed = [(relative, blob, b"") for relative, blob in _remote_rows(opener, commit)]
    grouped: dict[str, list[tuple[str, str, bytes, str]]] = {USER: [], CORE: []}
    core = info["kind"] == "core"
    for relative, blob, content in listed:
        mapped = _classify(relative, core=core)
        if mapped is None:
            continue
        name, stored = mapped
        if not core and name == CORE:
            continue
        grouped[name].append((stored, blob, content, relative))
    user_count = len(grouped[USER])
    origin = str(info.get("detectedFrom") or "pom.xml")
    if dry_run:
        if not _quiet():
            print(f"SHAFT {tag} from {origin} → {USER} @ {tag} ({user_count} files)", flush=True)
        return {"status": "dry-run", "downloads": 0, "tag": tag, "files": user_count}
    downloads = 0
    written: dict[str, dict[str, bytes]] = {}
    user_counts = {"updated": 0, "unchanged": 0}
    indexes: dict[str, dict[str, str]] = {}
    for name, entries in grouped.items():
        if not entries:
            continue
        base_map, installed_sha = _installed_index(project, name)
        payloads: dict[str, bytes] = {}
        remote_files: dict[str, dict[str, object]] = {}
        compare_local: dict[str, str] = {}
        for stored, blob, content, remote_relative in entries:
            installed_path = project / ".chaos-engine" / "addons" / name / stored
            if local:
                payloads[stored] = content
                digest = bootstrap.payload_sha256(content)
                compare_local[stored] = digest
            else:
                current = b""
                matched = False
                if installed_path.is_file() and not installed_path.is_symlink():
                    current = installed_path.read_bytes()
                    matched = _matches_blob(current, blob)
                if matched:
                    payloads[stored] = current
                else:
                    fetched, hit = _fetch_blob(opener, commit, remote_relative, blob, offline=offline)
                    payloads[stored] = fetched
                    if hit:
                        downloads += 1
                digest = bootstrap.payload_sha256(payloads[stored])
            remote_files[stored] = {"sha256": digest, "gitBlobSha1": blob or "0" * 40, "mode": "100644"}
            indexes.setdefault(name, {})[stored] = digest
        if local:
            # Working-tree bytes are the install. A difference from the installed copy is an edit.
            actions = bootstrap.plan_file_actions(remote_files, installed_sha, compare_local)
        else:
            # Receipt hashes are the base. On-disk hashes are the local edit.
            actions = bootstrap.plan_file_actions(remote_files, base_map, installed_sha)
        edited = [str(row["path"]) for row in actions if row["action"] == "edited"]
        if os.environ.get("CHAOS_ENGINE_KEEP_EDITS") == "1" and edited:
            raise bootstrap.SyncKeepEdits([f"addons/{name}/{path}" for path in edited])
        if os.environ.get("CHAOS_ENGINE_FORCE") != "1":
            stamp = bootstrap.time.strftime("%Y%m%dT%H%M%SZ", bootstrap.time.gmtime())
            for path in edited:
                installed_path = project / ".chaos-engine" / "addons" / name / path
                if installed_path.is_file() and not installed_path.is_symlink():
                    bootstrap._copy_kept(project, stamp, f"addons/{name}/{path}", installed_path)
        counts = bootstrap.sync_counts(actions)
        if name == USER:
            user_counts = counts
        written[name] = payloads
    prepare.downloads = downloads  # type: ignore[attr-defined]
    receipt = {
        "version": str(info.get("version") or tag),
        "tag": tag,
        "commit": commit,
        "detectedFrom": origin,
        "files": indexes.get(USER, {}),
    }
    for name, files in written.items():
        _write_addon(source, name, files, receipt)
    compliance = validate_synced_skills(source / "addons")
    if not compliance["ok"]:
        receipt["compliance"] = {
            key: len(compliance[key])
            for key in ("bad_frontmatter", "oversized", "broken_links", "rule_contradictions")
            if compliance[key]
        }
        if USER in written:
            _write_addon(source, USER, written[USER], receipt)
        if not _quiet():
            summary = ", ".join(f"{k}={v}" for k, v in receipt["compliance"].items())
            print(f"warning: SHAFT skill compliance findings ({summary})", flush=True)
    if not _quiet():
        print(
            f"SHAFT skills {tag} ({origin}): {user_counts['updated']} updated, {user_counts['unchanged']} unchanged",
            flush=True,
        )
    return {
        "status": "installed",
        "downloads": downloads,
        "tag": tag,
        "files": user_count,
        "receipt": receipt,
        "compliance": compliance,
    }


_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
_FRONTMATTER_RE = re.compile(r"(?ms)^---\n(.*?)\n---(?:\n|$)")
_CONTRADICTION_PATTERNS = (
    ("stale-installer-boundary", re.compile(r"must not publish\s+`?shaft-mcp`?\s+into\s+ce", re.I)),
    ("unconditional-two-reviews", re.compile(r"two independent adversarial reviews", re.I)),
    ("stale-ce-reference", re.compile(r"(?:consult-first|reflection-checkpoints|tdd-failure-modes)\.md", re.I)),
    ("delegation-first-contradiction", re.compile(r"\b(?:act as orchestrator|delegation-first)\b", re.I)),
)
_HOST_CLIENT_MARKERS = (
    ("claude", (".claude", ".mcp.json", "CLAUDE.md")),
    ("codex", (".codex",)),
    ("cursor", (".cursor",)),
    ("grok", (".grok",)),
    ("gemini", (".gemini", "GEMINI.md")),
    ("opencode", (".opencode", "opencode.json")),
    ("copilot", (".github/copilot-instructions.md", ".github/hooks")),
    ("vscode", (".vscode",)),
)


def _valid_skill_frontmatter(text: str) -> bool:
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return False
    block = match.group(1)
    has_name = bool(re.search(r"(?m)^name:\s*\S+", block))
    has_desc = bool(re.search(r"(?m)^description:\s*\S+", block))
    return has_name and has_desc


def validate_synced_skills(addons_root: Path, *, max_ref_bytes: int = 16384) -> dict[str, object]:
    """Validate synced SHAFT skill trees for frontmatter, size cap, links, and CE coherence."""
    addons_root = Path(addons_root)
    bad_frontmatter: list[str] = []
    oversized: list[str] = []
    broken_links: list[str] = []
    rule_contradictions: list[str] = []
    if not addons_root.is_dir():
        return {
            "ok": True,
            "bad_frontmatter": bad_frontmatter,
            "oversized": oversized,
            "broken_links": broken_links,
            "rule_contradictions": rule_contradictions,
        }
    for pack_dir in sorted(addons_root.glob("shaft-*")):
        if not pack_dir.is_dir() or pack_dir.is_symlink():
            continue
        for md in sorted(pack_dir.rglob("*.md")):
            if md.is_symlink() or not md.is_file():
                continue
            rel = md.relative_to(addons_root).as_posix()
            text = md.read_text(encoding="utf-8", errors="replace")
            if md.name == "SKILL.md" and not _valid_skill_frontmatter(text):
                bad_frontmatter.append(rel)
            if md.name not in {"ADDON.md", "README.md", "INVENTORY.md"} and len(text.encode("utf-8")) > max_ref_bytes:
                oversized.append(f"{rel} ({len(text.encode('utf-8'))} B)")
            for target in _LINK_RE.findall(text):
                if "://" in target or target.startswith("#") or "<" in target:
                    continue
                rel_part = target.split("#", 1)[0].strip()
                if not rel_part:
                    continue
                resolved = (md.parent / rel_part).resolve()
                try:
                    inside = resolved.is_relative_to(pack_dir.resolve())
                except ValueError:
                    inside = False
                if not inside or not resolved.exists():
                    broken_links.append(f"{rel} -> {target}")
            for label, pattern in _CONTRADICTION_PATTERNS:
                if pattern.search(text):
                    rule_contradictions.append(f"{rel} ({label})")
    return {
        "ok": not (bad_frontmatter or oversized or broken_links or rule_contradictions),
        "bad_frontmatter": bad_frontmatter,
        "oversized": oversized,
        "broken_links": broken_links,
        "rule_contradictions": rule_contradictions,
    }


_SUPPORTED_AGENTIC_CLIENTS = {item[0] for item in _HOST_CLIENT_MARKERS} | {"antigravity"}


def _detect_host_clients(
    project: Path, env: Mapping[str, str], *, clients: tuple[str, ...] | list[str] | None = None
) -> list[str]:
    explicit = str(env.get("CHAOS_ENGINE_HOST") or "").strip().lower()
    if explicit:
        selected_env: list[str] = []
        for raw in explicit.split(","):
            name = raw.strip().lower()
            if name in _SUPPORTED_AGENTIC_CLIENTS and name not in selected_env:
                selected_env.append(name)
        if selected_env:
            return selected_env
    if clients is not None:
        selected: list[str] = []
        for raw in clients:
            name = str(raw).strip().lower()
            if name in _SUPPORTED_AGENTIC_CLIENTS and name not in selected:
                selected.append(name)
        return selected
    for client, markers in _HOST_CLIENT_MARKERS:
        if any((project / marker).exists() for marker in markers):
            return [client]
    return []


def _detect_host_client(project: Path, env: Mapping[str, str]) -> str | None:
    found = _detect_host_clients(project, env)
    return found[0] if found else None


def _in_ci_or_no_input(env: Mapping[str, str]) -> bool:
    if str(env.get("CHAOS_ENGINE_SHAFT_AUTO_TOOLS", "")).strip() == "1":
        return False
    if str(env.get("CHAOS_ENGINE_NO_INPUT", "")).strip() == "1":
        return True
    if any(bool(env.get(name)) for name in ("CI", "GITHUB_ACTIONS", "TF_BUILD", "BUILDKITE", "JENKINS_URL")):
        return True
    try:
        return not sys.stdin.isatty()
    except Exception:
        return True


def _manual_tools_command(client: str | None, tag: str) -> str:
    launcher = (
        "scripts/mcp/install-shaft-agentic-tools.ps1"
        if os.name == "nt"
        else "scripts/mcp/install-shaft-agentic-tools.sh"
    )
    parts = [launcher, "--install-shaft-cli"]
    if client:
        parts.extend(["--client", client])
    if detect.TAG.fullmatch(tag):
        parts.extend(["--version", tag])
    return " ".join(parts)


def _tree_blob_sha(
    opener,
    commit: str,
    parts: tuple[str, ...],
    *,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    sha = commit
    for index, part in enumerate(parts):
        is_last = index == len(parts) - 1
        matched_sha: str | None = None
        for entry in _tree(opener, sha, environ=environ):
            if str(entry.get("path") or "") != part:
                continue
            kind = entry.get("type")
            child = str(entry.get("sha") or "")
            if is_last and kind == "blob" and bootstrap.COMMIT.fullmatch(child):
                matched_sha = child
                break
            if not is_last and kind == "tree" and bootstrap.COMMIT.fullmatch(child):
                matched_sha = child
                break
        if matched_sha is None:
            return None
        sha = matched_sha
    return sha


def provision_agentic_tools(
    project: Path,
    opener,
    *,
    skip_tools: bool = False,
    skip_pack_post_install: bool = False,
    offline: bool = False,
    dry_run: bool = False,
    runner=subprocess.run,
    environ: Mapping[str, str] | None = None,
    clients: tuple[str, ...] | list[str] | None = None,
) -> dict[str, object]:
    """Idempotently install/update ``shaft-cli`` and ``shaft-mcp`` in SHAFT projects only."""
    project = Path(project)
    env = os.environ if environ is None else environ
    env_dict = {str(k): str(v) for k, v in env.items()}
    if (
        str(env_dict.get("CHAOS_ENGINE_SHAFT_AUTO_TOOLS", "")).strip() == "0"
        or detect.no_auto(env_dict)
        or USER in detect.denied(project)
    ):
        return {"status": "opt-out"}
    info = detect.detect(project)
    kind = str(info.get("kind") or "none")
    if kind not in {"user", "core"}:
        return {"status": "absent"}
    if skip_tools or str(env_dict.get("CHAOS_ENGINE_SKIP_TOOLS", "")).strip() == "1" or skip_pack_post_install:
        return {"status": "skipped", "reason": "skip-tools"}
    receipt = _stored(project)
    tag = str(receipt.get("tag") or info.get("version") or "")
    commit = str(receipt.get("commit") or "")
    target_clients = _detect_host_clients(project, env_dict, clients=clients)
    first_client = target_clients[0] if target_clients else None
    manual_cmd = _manual_tools_command(first_client, tag)
    if offline or str(env_dict.get("CHAOS_ENGINE_OFFLINE", "")).strip() == "1":
        if not _quiet(environ=env_dict):
            print(f"SHAFT agentic tools skipped (offline). Run: {manual_cmd}", flush=True)
        return {"status": "skipped", "reason": "offline"}
    if dry_run or str(env_dict.get("CHAOS_ENGINE_DRY_RUN", "")).strip() == "1":
        return {"status": "dry-run"}
    if _in_ci_or_no_input(env_dict):
        if not _quiet(environ=env_dict):
            print(f"SHAFT agentic tools skipped (non-interactive/CI). Run: {manual_cmd}", flush=True)
        return {"status": "skipped", "reason": "ci"}

    readiness = detect.doctor_readiness(project, environ=env_dict) or {}
    cli_ok = (readiness.get("shaft-cli") or {}).get("status") == "healthy"
    mcp_row = readiness.get("shaft-mcp") or {}
    mcp_healthy = mcp_row.get("status") == "healthy"
    mcp_client = str(mcp_row.get("client") or "").strip().lower()
    if target_clients:
        pending_clients = [c for c in target_clients if not (mcp_healthy and mcp_client == c)]
        mcp_ok = not pending_clients
    else:
        pending_clients = []
        mcp_ok = mcp_healthy
    if cli_ok and mcp_ok:
        return {"status": "unchanged", "version": tag or "current"}

    base_argv = ["--install-shaft-cli", "--skip-shaft-skills", "--json"]
    if detect.TAG.fullmatch(tag):
        base_argv.extend(["--version", tag])
    invocations = [[*base_argv, "--client", c] for c in (pending_clients or target_clients)] or [base_argv]

    local_script = project / "scripts" / "mcp" / "install_shaft_agentic_tools.py"
    if local_script.is_file() and not local_script.is_symlink():
        for argv_tail in invocations:
            completed = runner(
                [sys.executable, str(local_script), *argv_tail],
                cwd=str(project),
                env=env_dict,
                capture_output=True,
                text=True,
                check=False,
            )
            if getattr(completed, "returncode", 1) != 0:
                break
    else:
        resolved_commit = commit if bootstrap.COMMIT.fullmatch(commit) else ""
        if not resolved_commit and detect.TAG.fullmatch(tag):
            try:
                resolved_commit = _commit_for(opener, tag, environ=env_dict) or ""
            except (OSError, urllib.error.URLError, ValueError):
                resolved_commit = ""
        if not resolved_commit or bootstrap.COMMIT.fullmatch(resolved_commit) is None:
            print(f"warning: SHAFT agentic tools skipped (no pinned commit). Run: {manual_cmd}", flush=True)
            return {"status": "skipped", "reason": "unpinned"}
        try:
            blob_sha = _tree_blob_sha(
                opener,
                resolved_commit,
                ("scripts", "mcp", "install_shaft_agentic_tools.py"),
                environ=env_dict,
            )
        except (OSError, urllib.error.URLError, ValueError) as error:
            print(f"warning: SHAFT agentic tools tree lookup failed ({error}). Run: {manual_cmd}", flush=True)
            return {"status": "failed", "error": str(error)}
        if blob_sha is None:
            print(f"warning: SHAFT agentic tools script missing at {resolved_commit[:12]}. Run: {manual_cmd}", flush=True)
            return {"status": "failed", "error": "missing-blob-sha"}
        url = (
            f"https://raw.githubusercontent.com/{REPOSITORY}/{resolved_commit}/"
            "scripts/mcp/install_shaft_agentic_tools.py"
        )
        try:
            content = _read(opener, url, environ=env_dict)
        except (OSError, urllib.error.URLError, ValueError) as error:
            print(f"warning: SHAFT agentic tools script fetch failed ({error}). Run: {manual_cmd}", flush=True)
            return {"status": "failed", "error": str(error)}
        if not _matches_blob(content, blob_sha):
            print(f"warning: SHAFT agentic tools script hash mismatch. Run: {manual_cmd}", flush=True)
            return {"status": "failed", "error": "blob-hash-mismatch"}
        with tempfile.TemporaryDirectory(prefix="ce-shaft-tools-") as tmpdir:
            script = Path(tmpdir) / "install_shaft_agentic_tools.py"
            script.write_bytes(content)
            for argv_tail in invocations:
                completed = runner(
                    [sys.executable, str(script), *argv_tail],
                    cwd=str(project),
                    env=env_dict,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if getattr(completed, "returncode", 1) != 0:
                    break
    if getattr(completed, "returncode", 1) != 0:
        detail = (getattr(completed, "stderr", "") or getattr(completed, "stdout", "")).strip()
        print(
            f"warning: SHAFT agentic tools exited {completed.returncode}"
            + (f" ({detail[:200]})" if detail else "")
            + f". Run: {manual_cmd}",
            flush=True,
        )
        return {"status": "failed", "returncode": int(completed.returncode)}
    if not _quiet(environ=env_dict):
        print(f"SHAFT agentic tools ({tag or 'latest'}): shaft-cli + shaft-mcp provisioned", flush=True)
    return {"status": "installed", "version": tag or "latest", "client": first_client or "cli-only"}
