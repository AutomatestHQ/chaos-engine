"""Read-only SHAFT project detector. Never runs Maven or Gradle."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

NAMES = ("shaft-engine-users", "shaft-core-developers")
USER = "shaft-engine-users"
CORE = "shaft-core-developers"
DENIALS = ".chaos-engine-state/addon-denials.json"
TAG = re.compile(r"^\d+\.\d+\.\d{8}$")
COORD = re.compile(
    r"io\.github\.shafthq\s*:\s*([A-Za-z0-9_.*-]+)(?:\s*:\s*([^\"'\s,)\]]+))?",
    re.IGNORECASE,
)
_GRADLE_THREE_ARG = re.compile(
    r"""['"]io\.github\.shafthq['"]\s*,\s*['"]([A-Za-z0-9_.*-]+)['"]\s*,\s*(['"]?[^'"\r\n,)\]]+['"]?)""",
    re.IGNORECASE,
)
_GRADLE_PROP_ASSIGN = re.compile(
    r"""(?:val\s+|ext\.|set\s*\(\s*['"]|def\s+)?([A-Za-z0-9_.-]+)\s*(?:=|:)\s*['"]([^'"]+)['"]"""
)
_TAG = re.compile(r"<([A-Za-z0-9_.-]+)>\s*([^<]*?)\s*</\1>", re.S)


def descriptor() -> dict[str, object]:
    path = Path(__file__).resolve().parent / "source.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("CE-INSTALL-FAILED: shaft source descriptor is invalid")
    return document


def no_auto(environ: dict[str, str] | None = None) -> bool:
    source = os.environ if environ is None else environ
    return str(source.get("CHAOS_ENGINE_NO_AUTO_ADDONS", "")).strip() == "1"


def _canon(names: set[str] | None) -> set[str]:
    aliases = {name.replace("-", ""): name for name in NAMES}
    found: set[str] = set()
    for name in names or ():
        found.add(name if name in NAMES else aliases.get(name.replace("-", ""), name))
    return found


def denials_path(project: Path) -> Path:
    return Path(project) / DENIALS


def denied(project: Path) -> set[str]:
    path = denials_path(project)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return set()
    values = document.get("denied") if isinstance(document, dict) else None
    if not isinstance(values, list):
        return set()
    return {item for item in values if item in NAMES}


def record_flags(project: Path, requested: set[str] | None, removed: set[str] | None) -> None:
    """Remember --without until a later --with. The file lives outside the payload."""
    requested, removed = _canon(requested), _canon(removed)
    current = denied(project)
    if USER in removed:
        current.add(USER)
    if USER in requested or CORE in requested:
        current.discard(USER)
    path = denials_path(project)
    if not current and not path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"denied": sorted(current)}, indent=2) + "\n", encoding="utf-8")


def _strip_xml_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def _strip_line_comments(text: str, *, hash_comment: bool = False) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    kept = []
    for line in text.splitlines():
        if hash_comment:
            line = line.split("#", 1)[0]
        else:
            line = re.sub(r"//.*", "", line)
        kept.append(line)
    return "\n".join(kept)


def _tag(block: str, name: str) -> str:
    match = re.search(rf"<{name}>\s*([^<]*?)\s*</{name}>", block, re.S)
    return match.group(1).strip() if match else ""


def _own_artifact(text: str) -> str:
    without_parent = re.sub(r"<parent\b[^>]*>.*?</parent>", "", text, flags=re.S)
    return _tag(without_parent, "artifactId")


def _properties(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for block in re.findall(r"<properties\b[^>]*>(.*?)</properties>", text, flags=re.S):
        for match in _TAG.finditer(block):
            found[match.group(1)] = match.group(2).strip()
    return found


def _modules(text: str) -> list[str]:
    found = []
    for block in re.findall(r"<modules\b[^>]*>(.*?)</modules>", text, flags=re.S):
        found.extend(re.findall(r"<module>\s*([^<]+?)\s*</module>", block))
    return found


def _dependencies(text: str) -> list[tuple[str, str, str]]:
    rows = []
    for block in re.findall(r"<dependency\b[^>]*>(.*?)</dependency>", text, flags=re.S):
        rows.append((_tag(block, "groupId"), _tag(block, "artifactId"), _tag(block, "version")))
    return rows


def iter_poms(project: Path) -> list[tuple[Path, str]]:
    """Root POM plus module POMs through depth 3, at most 50 files. Depth 4 is not read."""
    project = Path(project)
    found: list[tuple[Path, str]] = []

    def add(path: Path, depth: int, props: dict[str, str]) -> None:
        if len(found) >= 50 or depth > 3 or not path.is_file():
            return
        try:
            text = _strip_xml_comments(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return
        found.append((path, text))
        inherited = dict(props)
        inherited.update(_properties(text))
        for module in _modules(text):
            add(path.parent / module / "pom.xml", depth + 1, inherited)

    add(project / "pom.xml", 1, {})
    return found


def _artifact_matches(artifact: str, rules: dict[str, object]) -> bool:
    if artifact in {str(item) for item in rules.get("artifactIds", [])}:
        return True
    return any(artifact.startswith(str(prefix)) for prefix in rules.get("artifactPrefixes", []))


def _resolve_token(token: str, props: dict[str, str]) -> str:
    match = re.fullmatch(r"\$\{([^}]+)\}", token or "")
    if match is None:
        return token
    return props.get(match.group(1), "")


def _known(token: str) -> bool:
    return token in {"latest", "main"} or TAG.fullmatch(token or "") is not None


def _parent_coordinate(text: str, props: dict[str, str], rules: dict[str, object]) -> tuple[str, str, str] | None:
    allowed_groups = {str(item) for item in rules.get("groupIds", [])}
    allowed_artifacts = {str(item) for item in rules.get("coreArtifactIds", [])}
    for block in re.findall(r"<parent\b[^>]*>(.*?)</parent>", text, flags=re.S):
        group = _tag(block, "groupId")
        artifact = _tag(block, "artifactId")
        version = _tag(block, "version")
        if group in allowed_groups and (artifact in allowed_artifacts or _artifact_matches(artifact, rules)):
            return group, artifact, _resolve_token(version, props) or version
    return None


def _gradle_properties(project: Path) -> dict[str, str]:
    props: dict[str, str] = {}
    path = Path(project) / "gradle.properties"
    if not path.is_file() or path.is_symlink():
        return props
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return props
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!")):
            continue
        if "=" in stripped:
            key, _, val = stripped.partition("=")
            props[key.strip()] = val.strip()
    return props


def _resolve_gradle_version(version: str, versions: dict[str, str], gradle_props: dict[str, str]) -> str:
    raw = (version or "").strip().strip('"').strip("'")
    if raw in versions:
        return versions[raw]
    match = re.fullmatch(r"\$\{?([A-Za-z0-9_.-]+)\}?", raw)
    if match is not None:
        return gradle_props.get(match.group(1), "")
    return raw


def _iter_gradle_files(project: Path) -> list[Path]:
    """Root Gradle files, version catalog, and bounded settings.gradle(.kts) modules (depth<=3, max 50)."""
    project = Path(project)
    found: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path) -> None:
        if len(found) >= 50 or path in seen or not path.is_file() or path.is_symlink():
            return
        try:
            resolved = path.resolve()
            if not resolved.is_relative_to(project.resolve()):
                return
        except OSError:
            return
        seen.add(path)
        found.append(path)

    for rel in ("build.gradle", "build.gradle.kts", "gradle/libs.versions.toml"):
        add(project / rel)

    for settings_name in ("settings.gradle", "settings.gradle.kts"):
        settings_path = project / settings_name
        if not settings_path.is_file() or settings_path.is_symlink():
            continue
        try:
            text = _strip_line_comments(settings_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        for inc in re.findall(r"include\s*\(([^)]+)\)|include\s+([^\r\n;]+)", text):
            raw_arg = inc[0] or inc[1]
            for mod in re.findall(r"['\"]([^'\"]+)['\"]", raw_arg):
                rel_parts = [p for p in mod.lstrip(":").split(":") if p and p not in {".", ".."}]
                if not rel_parts or len(rel_parts) > 3:
                    continue
                sub = project.joinpath(*rel_parts)
                add(sub / "build.gradle")
                add(sub / "build.gradle.kts")
    return found


def _toml_inline_tables(text: str, versions: dict[str, str], rules: dict[str, object]) -> list[tuple[int, str]]:
    """Parse [libraries] entries with separate group/name fields in libs.versions.toml."""
    found: list[tuple[int, str]] = []
    allowed_groups = {str(item).casefold() for item in rules.get("groupIds", [])}
    in_libraries = False
    buf = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not buf and stripped.startswith("[") and stripped.endswith("]"):
            in_libraries = stripped == "[libraries]"
            continue
        if not in_libraries or not stripped:
            continue
        buf = f"{buf} {stripped}".strip() if buf else stripped
        if "{" in buf and "}" not in buf:
            continue
        entry = buf
        buf = ""
        grp = re.search(r'group\s*=\s*["\']([^"\']+)["\']', entry)
        nam = re.search(r'name\s*=\s*["\']([^"\']+)["\']', entry)
        artifact = ""
        if grp and nam and grp.group(1).strip().casefold() in allowed_groups:
            artifact = nam.group(1).strip()
        else:
            mod_m = re.search(r'module\s*=\s*["\']io\.github\.shafthq\s*:\s*([A-Za-z0-9_.*-]+)["\']', entry, re.IGNORECASE)
            if mod_m:
                artifact = mod_m.group(1).strip()
        if artifact and _artifact_matches(artifact, rules):
            ref_m = re.search(r'version\.ref\s*=\s*["\']([^"\']+)["\']', entry)
            ver_m = re.search(r'(?<!\.)version\s*=\s*["\']([^"\']+)["\']', entry)
            ver = versions.get(ref_m.group(1), "") if ref_m else (ver_m.group(1).strip() if ver_m else "")
            if ver:
                found.append((0 if _known(ver) else 1, ver))
    return found


def detect(project: Path) -> dict[str, object]:
    """Return kind core|user|none, the winning version, where it was found, and add-on names."""
    project = Path(project)
    rules = descriptor()
    if _is_core(project, rules):
        return {
            "kind": "core",
            "version": "local",
            "detectedFrom": "shaft-skills",
            "addons": list(NAMES),
            "distribution": "repository",
        }
    candidates: list[tuple[int, str, str]] = []
    props: dict[str, str] = {}
    for path, text in iter_poms(project):
        props.update(_properties(text))
        # Parent files on disk contribute properties too.
        props.update(_parent_properties(path, text))
        for group, artifact, version in _dependencies(text):
            if group not in {str(item) for item in rules.get("groupIds", [])}:
                continue
            if not _artifact_matches(artifact, rules):
                continue
            resolved = _resolve_token(version, props)
            rank = 0 if _known(resolved) else 1
            candidates.append((rank, resolved or version, path.name))
        parent_coord = _parent_coordinate(text, props, rules)
        if parent_coord is not None:
            _pg, _pa, pver = parent_coord
            rank = 0 if _known(pver) else 1
            candidates.append((rank, pver, path.name))
    gradle_props = _gradle_properties(project)
    for path in _iter_gradle_files(project):
        try:
            raw_gradle = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        text = _strip_line_comments(
            raw_gradle,
            hash_comment=path.suffix == ".toml",
        )
        versions = _toml_versions(text) if path.suffix == ".toml" else {}
        local_props = dict(gradle_props)
        if path.suffix != ".toml":
            for pm in _GRADLE_PROP_ASSIGN.finditer(text):
                local_props.setdefault(pm.group(1), pm.group(2).strip())
        rel_origin = path.relative_to(project).as_posix()
        for match in COORD.finditer(text):
            artifact, raw_ver = match.group(1), (match.group(2) or "")
            if not _artifact_matches(artifact, rules):
                continue
            version = _resolve_gradle_version(raw_ver, versions, local_props)
            rank = 0 if _known(version) else 1
            candidates.append((rank, version, rel_origin))
        if path.suffix != ".toml":
            for match in _GRADLE_THREE_ARG.finditer(text):
                artifact = match.group(1)
                raw_ver = (match.group(2) or "").strip().strip("'\"")
                if not _artifact_matches(artifact, rules):
                    continue
                version = _resolve_gradle_version(raw_ver, versions, local_props)
                rank = 0 if _known(version) else 1
                candidates.append((rank, version, rel_origin))
        if path.suffix == ".toml":
            for rank, version in _toml_inline_tables(text, versions, rules):
                candidates.append((rank, version, rel_origin))
    if not candidates:
        return {"kind": "none", "version": "", "detectedFrom": "", "addons": [], "distribution": ""}
    candidates.sort(key=lambda item: (item[0], 0 if _known(item[1]) else 1))
    _rank, version, origin = candidates[0]
    return {
        "kind": "user",
        "version": version,
        "detectedFrom": origin,
        "addons": [USER],
        "distribution": "portable",
    }


def is_auto_tools_disabled(environ: Mapping[str, str] | None = None) -> bool:
    """True when CHAOS_ENGINE_SHAFT_AUTO_TOOLS disables automatic provisioning."""
    env = os.environ if environ is None else environ
    return str(env.get("CHAOS_ENGINE_SHAFT_AUTO_TOOLS") or "").strip().casefold() in {"0", "false", "no", "off"}


def project_fingerprint(
    project: Path,
    *,
    info: dict[str, object] | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Return canonical root and deterministic SHAFT component/version digest."""
    env = os.environ if environ is None else environ
    resolved = Path(project)
    try:
        canonical = Path(os.path.realpath(str(resolved)))
    except OSError:
        canonical = resolved.resolve()
    canonical_norm = os.path.normcase(canonical.as_posix())
    detected = info if info is not None else detect(resolved)
    kind = str(detected.get("kind") or "none")
    version = str(detected.get("version") or "")
    origin = str(detected.get("detectedFrom") or "")
    override = str(env.get("CHAOS_ENGINE_SHAFT_SKILLS_VERSION") or "").strip()
    payload = {
        "root": canonical_norm,
        "kind": kind,
        "version": version,
        "override": override,
        "components": ["maven-deps", "shaft-cli", "shaft-mcp", "shaft-skills"],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {
        "canonicalRoot": canonical.as_posix(),
        "canonicalKey": canonical_norm,
        "kind": kind,
        "version": version,
        "detectedFrom": origin,
        "digest": digest,
    }


def _toml_versions(text: str) -> dict[str, str]:
    versions: dict[str, str] = {}
    in_versions = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_versions = stripped == "[versions]"
            continue
        if in_versions and "=" in stripped:
            key, _, value = stripped.partition("=")
            versions[key.strip()] = value.strip().strip('"').strip("'")
    return versions


def _parent_properties(path: Path, text: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for block in re.findall(r"<parent\b[^>]*>(.*?)</parent>", text, flags=re.S):
        relative = _tag(block, "relativePath") or "../pom.xml"
        parent = (path.parent / relative).resolve()
        if parent.is_dir():
            parent = parent / "pom.xml"
        if not parent.is_file():
            continue
        try:
            parent_text = _strip_xml_comments(parent.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        props.update(_properties(parent_text))
    return props


def _is_core(project: Path, rules: dict[str, object]) -> bool:
    profile = project / "shaft-skills" / "ce-pack" / "profile.json"
    entry = project / "shaft-skills" / "ce-pack" / "entrypoint.md"
    if profile.is_file() and entry.is_file():
        try:
            document = json.loads(profile.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            document = {}
        if isinstance(document, dict) and str(document.get("repository") or "").casefold() in {
            str(rules.get("coreRepository") or "").casefold(),
            "automatesthq/shaft",
            "shafthq/shaft",
            "shafthq/shaft_engine",
        }:
            return True
    pom = project / "pom.xml"
    if not pom.is_file():
        return False
    text = _strip_xml_comments(pom.read_text(encoding="utf-8", errors="replace"))
    own = _own_artifact(text)
    return own in {str(item) for item in rules.get("coreArtifactIds", [])}


def shaft_auto(project: Path, found: set[str]) -> tuple[set[str], set[str]]:
    """Add-ons reidentify should select or drop. Denial and --no-auto-addons win."""
    if no_auto():
        return set(), set()
    if USER in denied(project):
        return set(), set(NAMES) & found
    info = detect(project)
    wanted = set(info["addons"]) & found
    if info["kind"] == "none":
        return set(), set(NAMES) & found
    return wanted, (set(NAMES) & found) - wanted


def apply_identity(
    project: Path,
    found: dict[str, dict[str, object]],
    select: set[str],
    drop: set[str],
    removed: set[str],
    requested: set[str],
) -> tuple[set[str], set[str], set[str]]:
    names = set(found)
    requested, removed = _canon(requested), _canon(removed)
    # Keeping the core add-on while removing the user add-on it requires is refused
    # by the catalog. Do not rewrite that into a silent drop, and do not remember it.
    if USER in removed and CORE in requested:
        return set(select), set(drop), removed
    record_flags(project, requested, removed)
    if USER in removed:
        removed = set(removed) | set(NAMES)
        if detect(project)["kind"] == "core":
            print(
                "ChaosEngine: --without-shaft-engine-users also drops shaft-core-developers",
                flush=True,
            )
        # The drop is already applied. Leaving the names in `removed` makes
        # resolve fail closed when this checkout has not materialized them.
        return set(select) - set(NAMES), set(drop) | (set(NAMES) & names), set(removed) - set(NAMES)
    extra_select, extra_drop = shaft_auto(project, names)
    return set(select) | extra_select, set(drop) | extra_drop, removed


def names_to_drop(project: Path) -> set[str]:
    if no_auto():
        return set()
    if USER in denied(project):
        return set(NAMES)
    if detect(project)["kind"] == "none":
        return set(NAMES)
    return set(NAMES) - set(detect(project)["addons"])


def doctor_note(project: Path) -> dict[str, str] | None:
    """Warn on a user-project version mismatch, or when skills were never installed.

    Kind ``none`` and ``core`` stay quiet. A denied user project stays quiet
    when the receipt tag is missing. A known version that differs from the
    receipt tag still warns. ``install.py`` loads this function.
    """
    info = detect(Path(project))
    if info.get("kind") != "user":
        return None
    version = str(info.get("version") or "")
    installed = str(_receipt(Path(project)).get("tag") or "")
    if _known(version) and installed and installed != version:
        warning = f"SHAFT project version {version} differs from installed skills {installed}"
        fix = "fix-next: rerun the install one-liner or pass --shaft-skills-version " + version
        return {"warning": warning, "fixNext": fix}
    if installed or USER in denied(Path(project)):
        return None
    warning = (
        "SHAFT skills are not installed. "
        "Run the installer or pass --with-shaft-engine-users."
    )
    fix = "fix-next: rerun the installer or pass --with-shaft-engine-users"
    return {"warning": warning, "fixNext": fix}


def _expand_env_path(raw: str | None) -> Path | None:
    text = str(raw or "").strip()
    if not text:
        return None
    return Path(os.path.expandvars(os.path.expanduser(text)))


def _resolve_user_home(env: Mapping[str, str]) -> Path:
    return _expand_env_path(env.get("CHAOS_ENGINE_USER_HOME")) or Path.home()


def _ce_user_data_root(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    override = _expand_env_path(env.get("CHAOS_ENGINE_USER_DIR"))
    if override is not None:
        return override
    user_home = _resolve_user_home(env)
    if os.name == "nt":
        base = _expand_env_path(env.get("LOCALAPPDATA")) or (user_home / "AppData" / "Local")
        return base / "chaos-engine"
    if sys.platform == "darwin":
        return user_home / "Library" / "Application Support" / "chaos-engine"
    base = _expand_env_path(env.get("XDG_DATA_HOME")) or (user_home / ".local" / "share")
    return base / "chaos-engine"


def shared_cache_root(environ: Mapping[str, str] | None = None) -> Path:
    """Return shared user-level SHAFT cache root across projects on this host."""
    env = os.environ if environ is None else environ
    env_dict = {str(k): str(v) for k, v in env.items()}
    if (
        str(env_dict.get("CHAOS_ENGINE_USER_DIR") or "").strip()
        or str(env_dict.get("CHAOS_ENGINE_USER_HOME") or "").strip()
        or str(env_dict.get("XDG_DATA_HOME") or "").strip()
        or not str(env_dict.get("CHAOS_ENGINE_CACHE_DIR") or "").strip()
    ):
        return _ce_user_data_root(env_dict) / "cache" / "shaft"
    cache_override = _expand_env_path(env_dict.get("CHAOS_ENGINE_CACHE_DIR"))
    assert cache_override is not None
    return cache_override / "shaft-shared"


def _ce_user_state_root(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    override = _expand_env_path(env.get("CHAOS_ENGINE_STATE_DIR"))
    if override is not None:
        return override
    user_home = _resolve_user_home(env)
    if os.name == "nt":
        base = _expand_env_path(env.get("LOCALAPPDATA")) or (user_home / "AppData" / "Local")
        return base / "chaos-engine" / "state"
    if sys.platform == "darwin":
        return user_home / "Library" / "Application Support" / "chaos-engine" / "state"
    base = _expand_env_path(env.get("XDG_STATE_HOME")) or (user_home / ".local" / "state")
    return base / "chaos-engine"


def user_workspace_sentinel_path(project: Path, *, environ: Mapping[str, str] | None = None) -> Path:
    """Return canonical workspace sentinel path under user state root."""
    try:
        canonical = Path(os.path.realpath(str(project)))
    except OSError:
        canonical = Path(project).resolve()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", canonical.name or "workspace").strip("-")[:32] or "workspace"
    digest = hashlib.sha256(os.path.normcase(str(canonical)).encode("utf-8")).hexdigest()[:12]
    return _ce_user_state_root(environ) / "workspaces" / f"{slug}-{digest}" / "shaft-provision.json"


def _user_sentinel(project: Path, *, environ: Mapping[str, str] | None = None) -> dict[str, object]:
    env = os.environ if environ is None else environ
    resolved = Path(project).resolve()
    explicit_user = str(env.get("CHAOS_ENGINE_SCOPE") or "").strip().casefold() == "user"
    if (resolved / ".chaos-engine").is_dir() and not explicit_user:
        cand = resolved / ".chaos-engine-state" / "shaft-provision.json"
    else:
        cand = user_workspace_sentinel_path(resolved, environ=env)
    try:
        doc = json.loads(cand.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _receipt(project: Path, *, environ: Mapping[str, str] | None = None) -> dict[str, object]:
    path = Path(project) / ".chaos-engine" / "addons" / USER / "receipt.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(document, dict) and document:
            return document
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    sentinel = _user_sentinel(Path(project), environ=environ)
    tag = str(sentinel.get("tag") or "")
    if tag and sentinel.get("status") == "provisioned":
        shared_receipt = shared_cache_root(environ) / "skills" / tag / "receipt.json"
        try:
            doc = json.loads(shared_receipt.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and doc:
                return doc
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
        return {"tag": tag, "version": str(sentinel.get("version") or tag), "scope": "user"}
    return {}


def shaft_agentic_data_root(environ: Mapping[str, str] | None = None) -> Path:
    """Match ``install_shaft_agentic_tools.py:application_data_root()`` across OSes."""
    env = os.environ if environ is None else environ
    user_home = _resolve_user_home(env)
    if os.name == "nt":
        base = _expand_env_path(env.get("LOCALAPPDATA")) or (user_home / "AppData" / "Local")
        return base / "ShaftHQ" / "shaft-mcp"
    if sys.platform == "darwin":
        return user_home / "Library" / "Application Support" / "ShaftHQ" / "shaft-mcp"
    base = _expand_env_path(env.get("XDG_DATA_HOME")) or (user_home / ".local" / "share")
    return base / "shafthq" / "shaft-mcp"


def shaft_agentic_receipt(environ: dict[str, str] | None = None) -> dict[str, object]:
    path = shaft_agentic_data_root(environ) / "install-receipt.json"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return document if isinstance(document, dict) else {}


def doctor_readiness(
    project: Path, *, environ: dict[str, str] | None = None
) -> dict[str, object] | None:
    """Readiness rows for SHAFT skills, ``shaft-cli``, and ``shaft-mcp`` in SHAFT projects."""
    import shutil

    project = Path(project)
    info = detect(project)
    kind = str(info.get("kind") or "none")
    if kind == "none":
        return None
    expected_version = str(info.get("version") or "")
    skills_receipt = _receipt(project, environ=environ)
    skills_tag = str(skills_receipt.get("tag") or "")
    if USER in denied(project):
        skills_row: dict[str, object] = {"status": "opt-out"}
    elif kind == "core" and (project / ".chaos-engine" / "addons" / CORE).is_dir():
        skills_row = {"status": "healthy", "tag": skills_tag or "local"}
    elif skills_tag and (not _known(expected_version) or skills_tag == expected_version):
        skills_row = {"status": "healthy", "tag": skills_tag}
    elif skills_tag:
        skills_row = {
            "status": "outdated",
            "tag": skills_tag,
            "expected": expected_version,
            "fixNext": f"rerun installer or pass --shaft-skills-version {expected_version}",
        }
    else:
        skills_row = {
            "status": "missing",
            "fixNext": "rerun the ChaosEngine installer or pass --with-shaft-engine-users",
        }

    agentic = shaft_agentic_receipt(environ)
    components = agentic.get("components") if isinstance(agentic.get("components"), dict) else {}
    installed_ver = str(agentic.get("version") or "")

    env = os.environ if environ is None else environ
    search_path = env.get("PATH")
    cli_comp = components.get("shaft-cli") if isinstance(components.get("shaft-cli"), dict) else {}
    cli_path = str(cli_comp.get("path") or "")
    cli_on_path = (
        (shutil.which("shaft", path=search_path) or shutil.which("shaft-cli", path=search_path))
        if search_path != ""
        else None
    )
    cli_present = bool((cli_path and Path(cli_path).is_file()) or cli_on_path)
    if USER in denied(project) and not cli_present:
        cli_row: dict[str, object] = {"status": "opt-out"}
    elif cli_present and (not _known(expected_version) or not installed_ver or installed_ver == expected_version):
        cli_row = {"status": "healthy", "version": installed_ver or "path"}
    elif cli_present:
        cli_row = {
            "status": "outdated",
            "version": installed_ver,
            "expected": expected_version,
            "fixNext": f"rerun install_shaft_agentic_tools.py --install-shaft-cli --version {expected_version}",
        }
    else:
        cli_row = {
            "status": "missing",
            "fixNext": "run scripts/mcp/install_shaft_agentic_tools.py --install-shaft-cli",
        }

    mcp_comp = components.get("shaft-mcp") if isinstance(components.get("shaft-mcp"), dict) else {}
    mcp_path = str(mcp_comp.get("path") or "")
    mcp_present = bool(mcp_path and Path(mcp_path).is_file())
    if USER in denied(project) and not mcp_present:
        mcp_row: dict[str, object] = {"status": "opt-out"}
    elif mcp_present and (not _known(expected_version) or not installed_ver or installed_ver == expected_version):
        mcp_row = {
            "status": "healthy",
            "version": installed_ver,
            "client": str(agentic.get("client") or mcp_comp.get("client") or ""),
        }
    elif mcp_present:
        mcp_row = {
            "status": "outdated",
            "version": installed_ver,
            "expected": expected_version,
            "fixNext": f"rerun install_shaft_agentic_tools.py --version {expected_version}",
        }
    else:
        mcp_row = {
            "status": "missing",
            "fixNext": "run scripts/mcp/install_shaft_agentic_tools.py --client <host>",
        }

    out: dict[str, object] = {
        "kind": kind,
        "version": expected_version,
        "shaft-skills": skills_row,
        "shaft-cli": cli_row,
        "shaft-mcp": mcp_row,
    }
    sentinel = _user_sentinel(project, environ=environ)
    if sentinel:
        out["provisioning"] = {
            "status": str(sentinel.get("status") or ""),
            "scope": str(sentinel.get("scope") or ""),
            "trigger": str(sentinel.get("trigger") or ""),
            "tag": str(sentinel.get("tag") or ""),
        }
    return out
