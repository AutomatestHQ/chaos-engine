"""Install SHAFT skills with the per-file plan, cache, and kept-edits rules."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator, Mapping
from pathlib import Path

import bootstrap


def _load_detect():
    import sys

    path = Path(__file__).resolve().parent / "detect.py"
    spec = importlib.util.spec_from_file_location("ce_shaft_detect", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"CE-INSTALL-FAILED: missing {path}")
    module = importlib.util.module_from_spec(spec)
    _had = spec.name in sys.modules
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _had:
            sys.modules[spec.name] = _prev
        else:
            sys.modules.pop(spec.name, None)
        raise
    return module


detect = _load_detect()

REPOSITORY = "AutomatestHQ/shaft"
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
        "description": "SHAFT skills for a checkout of AutomatestHQ/shaft.",
        "useWhen": "This directory is the SHAFT_ENGINE repository.",
        "requires": [USER],
        "distribution": "repository",
    },
}


_ALLOWED_REMOTE_HOSTS = frozenset(
    {
        "api.github.com",
        "raw.githubusercontent.com",
        "github.com",
        "codeload.github.com",
        "repo.maven.apache.org",
        "repo1.maven.org",
    }
)


def _enforce_allowed_url(url: str, *, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    fixture = str(env.get("CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN") or "").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.casefold()
    host = (parsed.hostname or "").casefold()
    if fixture:
        fix_parsed = urllib.parse.urlsplit(fixture)
        if scheme == fix_parsed.scheme.casefold() and host == (fix_parsed.hostname or "").casefold():
            return url
        if scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}:
            return url
    if scheme != "https" or host not in _ALLOWED_REMOTE_HOSTS:
        raise ValueError(f"CE-INSTALL-FAILED: disallowed shaft origin {url}")
    return url


def _origin(url: str, *, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    origin = str(env.get("CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN") or "").strip().rstrip("/")
    if not origin:
        return _enforce_allowed_url(url, environ=env)
    for prefix in (
        "https://raw.githubusercontent.com",
        "https://api.github.com",
        "https://codeload.github.com",
        "https://github.com",
    ):
        if url.startswith(prefix):
            return _enforce_allowed_url(origin + url[len(prefix) :], environ=env)
    return _enforce_allowed_url(url, environ=env)


def _shaft_shared_cache_root(environ: Mapping[str, str] | None = None) -> Path:
    return detect.shared_cache_root(environ)


def _safe_cache_child(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"CE-INSTALL-FAILED: unsafe cache path {relative}")
    cur = Path(os.path.abspath(root))
    if cur.is_symlink():
        raise ValueError(f"CE-INSTALL-FAILED: symlink cache root {cur}")
    for part in rel.parts:
        if part in {"", "."}:
            continue
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"CE-INSTALL-FAILED: symlink cache entry {cur}")
    root_real = os.path.realpath(str(root))
    cur_real = os.path.realpath(str(cur))
    if not Path(cur_real).is_relative_to(Path(root_real)):
        raise ValueError(f"CE-INSTALL-FAILED: escaped cache path {relative}")
    return cur


def _safe_mkdir(path: Path) -> None:
    cur = Path(os.path.abspath(path))
    for anc in (*reversed(cur.parents), cur):
        if anc.is_symlink():
            raise ValueError(f"CE-INSTALL-FAILED: symlink cache dir refused: {anc}")
    cur.mkdir(parents=True, exist_ok=True)


def _read_lock_token(lock_path: Path) -> str:
    try:
        st = lock_path.lstat()
    except OSError:
        return ""
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"CE-INSTALL-FAILED: symlink lock file refused: {lock_path}")
    try:
        doc = json.loads(lock_path.read_text(encoding="utf-8"))
        return str(doc.get("token") or "") if isinstance(doc, dict) else ""
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ""


@contextlib.contextmanager
def _shaft_cache_lock(
    name: str = "provision",
    *,
    timeout_s: float | None = None,
    environ: Mapping[str, str] | None = None,
) -> Iterator[None]:
    env = os.environ if environ is None else environ
    raw_timeout = timeout_s if timeout_s is not None else env.get("CHAOS_ENGINE_SHAFT_LOCK_TIMEOUT", "30")
    try:
        limit = max(0.2, float(raw_timeout))
    except (TypeError, ValueError):
        limit = 30.0
    locks_dir = _shaft_shared_cache_root(env) / "locks"
    _safe_mkdir(locks_dir)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "lock"
    lock_path = _safe_cache_child(locks_dir, f"{safe_name}.lock")
    lock_token = f"{os.getpid()}:{threading.get_ident()}:{time.monotonic_ns()}"
    deadline = time.monotonic() + limit
    acquired_fd: int | None = None
    attempt = 0
    while True:
        try:
            acquired_fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            payload = json.dumps({"pid": os.getpid(), "token": lock_token, "created": time.time()}).encode("utf-8")
            os.write(acquired_fd, payload)
            os.close(acquired_fd)
            acquired_fd = None
            break
        except FileExistsError:
            try:
                st = lock_path.lstat()
                if stat.S_ISLNK(st.st_mode):
                    raise ValueError(f"CE-INSTALL-FAILED: symlink lock file refused: {lock_path}")
                if (time.time() - st.st_mtime) > 120.0:
                    seen_token = _read_lock_token(lock_path)
                    # Only reap the exact stale owner we inspected so concurrent acquirers are not unlinked.
                    if _read_lock_token(lock_path) == seen_token:
                        lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"timed out waiting for shaft cache lock: {lock_path}")
            time.sleep(min(0.25, 0.02 * (2 ** min(attempt, 4))))
            attempt += 1
        except OSError:
            if acquired_fd is not None:
                with contextlib.suppress(OSError):
                    os.close(acquired_fd)
            raise
    try:
        yield
    finally:
        with contextlib.suppress(OSError, ValueError):
            if _read_lock_token(lock_path) == lock_token:
                lock_path.unlink(missing_ok=True)


def _atomic_write_bytes(target: Path, content: bytes) -> None:
    if target.is_symlink():
        raise ValueError(f"CE-INSTALL-FAILED: symlink target refused: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(content)
        os.replace(tmp, target)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def _read(opener, url: str, *, environ: Mapping[str, str] | None = None) -> bytes:
    """Fetch one SHAFT URL.

    ``CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN`` redirects this pack's downloads.
    The harness fixture origin must not capture them when that variable is
    unset, so a local-clone harness install can still pin skills from GitHub.
    """
    env = os.environ if environ is None else environ
    _enforce_allowed_url(_origin(url, environ=env), environ=env)
    if str(env.get("CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN") or "").strip():
        return bootstrap._read_url_bytes(opener, _origin(url, environ=env), rewrite=False)
    return bootstrap._read_url_bytes(opener, url, rewrite=False)


def _read_conditional(
    opener,
    url: str,
    *,
    environ: Mapping[str, str] | None = None,
    ttl_s: float = 0.0,
) -> tuple[bytes, bool]:
    """Fetch URL with ETag / Last-Modified / SHA-256 shared cache; returns (bytes, fetched_from_net)."""
    env = os.environ if environ is None else environ
    target = _origin(url, environ=env)
    meta_root = _shaft_shared_cache_root(env) / "http-meta"
    key = hashlib.sha256(target.encode("utf-8")).hexdigest()
    meta_path = meta_root / f"{key}.json"
    body_path = meta_root / f"{key}.bin"
    cached_meta: dict[str, object] = {}
    cached_bytes: bytes | None = None
    if meta_path.is_file() and not meta_path.is_symlink() and body_path.is_file() and not body_path.is_symlink():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            raw = body_path.read_bytes()
            if isinstance(loaded, dict) and hashlib.sha256(raw).hexdigest() == loaded.get("sha256"):
                cached_meta = loaded
                cached_bytes = raw
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            cached_meta = {}
            cached_bytes = None
    if cached_bytes is not None and ttl_s > 0:
        checked = cached_meta.get("checkedAt")
        if isinstance(checked, (int, float)) and (time.time() - float(checked)) <= ttl_s:
            return cached_bytes, False

    headers: dict[str, str] = {"Accept": "application/vnd.github+json", "User-Agent": "ChaosEngine-shaft-sync"}
    host = (urllib.parse.urlsplit(target).hostname or "").casefold()
    if host in getattr(bootstrap, "GITHUB_TOKEN_HOSTS", ()):
        tok_fn = getattr(bootstrap, "github_request_token", None)
        if callable(tok_fn):
            token, _src = tok_fn()
            if token:
                headers["Authorization"] = f"Bearer {token}"
    if cached_bytes is not None:
        if isinstance(cached_meta.get("etag"), str) and cached_meta["etag"]:
            headers["If-None-Match"] = str(cached_meta["etag"])
        if isinstance(cached_meta.get("lastModified"), str) and cached_meta["lastModified"]:
            headers["If-Modified-Since"] = str(cached_meta["lastModified"])

    req = urllib.request.Request(target, headers=headers)
    active_opener = opener
    if (
        host in {"127.0.0.1", "localhost", "::1"}
        and urllib.request.getproxies()
        and getattr(opener, "__module__", "") == "urllib.request"
        and getattr(opener, "__name__", "") == "urlopen"
    ):
        active_opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    try:
        resp_cm = (
            bootstrap._open_request(active_opener, req, 60)
            if hasattr(bootstrap, "_open_request")
            else active_opener(req, timeout=60)
        )
        with resp_cm as response:
            payload = response.read(8_000_001)
            if len(payload) > 8_000_000:
                raise ValueError("CE-INSTALL-FAILED: response exceeds the download limit")
            resp_headers = getattr(response, "headers", None)
            etag = resp_headers.get("ETag", "") if resp_headers is not None and hasattr(resp_headers, "get") else ""
            last_mod = resp_headers.get("Last-Modified", "") if resp_headers is not None and hasattr(resp_headers, "get") else ""
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and cached_bytes is not None:
            cached_meta["checkedAt"] = time.time()
            with contextlib.suppress(OSError, ValueError):
                _atomic_write_bytes(meta_path, (json.dumps(cached_meta, sort_keys=True) + "\n").encode("utf-8"))
            return cached_bytes, False
        raise urllib.error.HTTPError(target, exc.code, f"{exc.reason} ({target})", exc.headers, exc.fp) from exc

    digest = hashlib.sha256(payload).hexdigest()
    meta_doc = {
        "url": target,
        "sha256": digest,
        "etag": str(etag or ""),
        "lastModified": str(last_mod or ""),
        "checkedAt": time.time(),
    }
    with contextlib.suppress(OSError, ValueError):
        _atomic_write_bytes(body_path, payload)
        _atomic_write_bytes(meta_path, (json.dumps(meta_doc, sort_keys=True) + "\n").encode("utf-8"))
    return payload, True


def _json(opener, url: str, *, environ: Mapping[str, str] | None = None, conditional: bool = False) -> dict:
    raw = _read_conditional(opener, url, environ=environ)[0] if conditional else _read(opener, url, environ=environ)
    document = json.loads(raw.decode("utf-8"))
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


def _latest_tag(opener, *, environ: Mapping[str, str] | None = None) -> str:
    document = _json(
        opener,
        f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
        environ=environ,
        conditional=True,
    )
    tag = str(document.get("tag_name") or "").lstrip("v")
    _refuse(tag)
    if not detect.TAG.fullmatch(tag):
        raise ValueError("CE-INSTALL-FAILED: releases/latest is not a SHAFT tag")
    return tag


def _warn_latest(version: str, tag: str, *, stream=None) -> None:
    out = sys.stdout if stream is None else stream
    print(
        f"warning: SHAFT version {version} is not a release tag; using {tag}. "
        "Override with --shaft-skills-version.",
        file=out,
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


def resolve_pin(
    project: Path,
    info: dict[str, object],
    opener,
    override: str,
    *,
    environ: Mapping[str, str] | None = None,
    stream=None,
) -> tuple[str, str]:
    """Return ``(tag, commit)``. Unknown versions reuse releases/latest until they change."""
    env = os.environ if environ is None else environ
    version = str(info.get("version") or "")
    chosen = (override or env.get("CHAOS_ENGINE_SHAFT_SKILLS_VERSION") or "").strip()
    if chosen:
        if chosen == "latest":
            tag = _latest_tag(opener, environ=env)
        else:
            _refuse(chosen)
            tag = chosen
    elif detect._known(version):
        _refuse(version)
        tag = version
    else:
        if _refused_version(version):
            raise ValueError(f"CE-INSTALL-FAILED: unsafe shaft ref {version}")
        receipt = detect._receipt(project, environ=dict(env))
        if receipt.get("version") == version and detect.TAG.fullmatch(str(receipt.get("tag") or "")):
            tag = str(receipt["tag"])
        else:
            tag = _latest_tag(opener, environ=env)
            _warn_latest(version or "(missing)", tag, stream=stream)
    if tag != "main":
        try:
            _refuse(tag)
        except ValueError:
            raise
    commit = _commit_for(opener, tag, environ=env)
    if commit is None:
        fallback = _latest_tag(opener, environ=env)
        _warn_latest(tag, fallback, stream=stream)
        commit = _commit_for(opener, fallback, environ=env)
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
        document = _json(opener, url, environ=environ, conditional=True)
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


def _walk(opener, sha: str, prefix: str, *, environ: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for entry in _tree(opener, sha, environ=environ):
        name = str(entry.get("path") or "")
        if not name or name in {".", ".."} or "/" in name:
            raise ValueError(f"CE-INSTALL-FAILED: unsafe shaft path {name}")
        relative = f"{prefix}/{name}" if prefix else name
        kind = entry.get("type")
        child = str(entry.get("sha") or "")
        if kind == "tree":
            found.extend(_walk(opener, child, relative, environ=environ))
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


def _manifest_cache_path(commit: str, *, environ: Mapping[str, str] | None = None) -> Path:
    return _shaft_shared_cache_root(environ) / "manifests" / f"{commit}.json"


def _remote_rows(opener, commit: str, *, environ: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
    if bootstrap.COMMIT.fullmatch(commit):
        mpath = _manifest_cache_path(commit, environ=environ)
        if mpath.is_file() and not mpath.is_symlink():
            try:
                doc = json.loads(mpath.read_text(encoding="utf-8"))
                rows = doc.get("entries") if isinstance(doc, dict) else None
                if isinstance(rows, list) and all(isinstance(r, list) and len(r) == 2 for r in rows):
                    return [(str(r[0]), str(r[1])) for r in rows]
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
    root = _tree(opener, commit, environ=environ)
    skills = next((entry for entry in root if entry.get("path") == TREE_PREFIX and entry.get("type") == "tree"), None)
    if skills is None:
        raise ValueError("CE-INSTALL-FAILED: shaft-skills tree is missing")
    found = _walk(opener, str(skills.get("sha") or ""), "", environ=environ)
    if bootstrap.COMMIT.fullmatch(commit):
        mpath = _manifest_cache_path(commit, environ=environ)
        with contextlib.suppress(OSError, ValueError):
            _atomic_write_bytes(
                mpath,
                (json.dumps({"commit": commit, "entries": [[r, b] for r, b in found]}, sort_keys=True) + "\n").encode("utf-8"),
            )
    return found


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


def _shared_shaft_blob(blob_sha: str, *, environ: Mapping[str, str] | None = None) -> Path:
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", blob_sha or ""):
        raise ValueError(f"CE-INSTALL-FAILED: invalid blob digest {blob_sha}")
    return _shaft_shared_cache_root(environ) / "blobs" / blob_sha.lower()


def _allow_legacy_core_blob_cache(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    if str(env.get("CHAOS_ENGINE_CACHE_DIR") or "").strip():
        return True
    return not (str(env.get("CHAOS_ENGINE_USER_HOME") or "").strip() or str(env.get("CHAOS_ENGINE_USER_DIR") or "").strip())


def _cached_shaft(blob_sha: str, *, environ: Mapping[str, str] | None = None) -> bytes | None:
    candidates: list[Path] = []
    with contextlib.suppress(ValueError):
        candidates.append(_shared_shaft_blob(blob_sha, environ=environ))
    if _allow_legacy_core_blob_cache(environ):
        candidates.append(_shaft_cache(blob_sha))
    for path in candidates:
        try:
            if path.is_file() and not path.is_symlink():
                content = path.read_bytes()
            else:
                continue
        except OSError:
            continue
        if bootstrap.git_blob_sha1(content) == blob_sha or bootstrap.git_blob_sha1(bootstrap.normalize_payload(content)) == blob_sha:
            return content
    return None


def _store_shaft(blob_sha: str, content: bytes, *, environ: Mapping[str, str] | None = None) -> None:
    targets = [_shared_shaft_blob(blob_sha, environ=environ)]
    if _allow_legacy_core_blob_cache(environ):
        targets.insert(0, _shaft_cache(blob_sha))
    for path in targets:
        if path.exists():
            continue
        _atomic_write_bytes(path, content)


def _matches_blob(content: bytes, blob_sha: str) -> bool:
    return blob_sha in {
        bootstrap.git_blob_sha1(content),
        bootstrap.git_blob_sha1(bootstrap.normalize_payload(content)),
    }


def _fetch_blob(
    opener,
    commit: str,
    relative: str,
    blob_sha: str,
    *,
    offline: bool,
    environ: Mapping[str, str] | None = None,
) -> tuple[bytes, bool]:
    cached = _cached_shaft(blob_sha, environ=environ)
    if cached is not None:
        return cached, False
    if offline:
        raise urllib.error.URLError(f"offline cache miss: {relative}")
    url = f"https://raw.githubusercontent.com/{REPOSITORY}/{commit}/{TREE_PREFIX}/{relative}"
    content = _read(opener, url, environ=environ)
    if not _matches_blob(content, blob_sha):
        raise ValueError(f"CE-INSTALL-FAILED: blob hash mismatch: {relative}")
    _store_shaft(blob_sha, content, environ=environ)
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
    return str(env.get("CHAOS_ENGINE_QUIET") or "") == "1" or str(env.get("CHAOS_ENGINE_JSON") or "") == "1"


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
        with _shaft_cache_lock("skills-sync"):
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
        return {"status": "kept", "offline": True, "error": str(error), "downloads": int(getattr(prepare, "downloads", 0))}


def _install_into(project, source, opener, info, *, dry_run: bool, offline: bool) -> dict[str, object]:
    override = (os.environ.get("CHAOS_ENGINE_SHAFT_SKILLS_VERSION") or "").strip()
    local = info["kind"] == "core"
    if local:
        tag, commit = "local", "local"
        listed = _local_rows(project)
    else:
        tag, commit = resolve_pin(
            project,
            info,
            opener,
            override,
            stream=(sys.stderr if _quiet() else sys.stdout),
        )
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


def _user_host_skill_roots(env: Mapping[str, str]) -> list[tuple[str, Path]]:
    home_raw = str(env.get("CHAOS_ENGINE_USER_HOME") or "").strip()
    user_home = Path(home_raw).expanduser() if home_raw else Path.home()
    roots: list[tuple[str, Path]] = []
    if (user_home / ".agents").is_dir():
        roots.append(("agents", user_home / ".agents" / "skills"))
    if (user_home / ".claude").is_dir():
        roots.append(("claude", user_home / ".claude" / "skills"))
    if (user_home / ".codex").is_dir():
        roots.append(("codex", user_home / ".codex" / "skills"))
    if (user_home / ".cursor").is_dir():
        roots.append(("cursor", user_home / ".cursor" / "skills"))
    if (user_home / ".gemini").is_dir():
        roots.append(("gemini", user_home / ".gemini" / "skills"))
    if (user_home / ".gemini" / "config").is_dir():
        roots.append(("antigravity", user_home / ".gemini" / "config" / "skills"))
    if (user_home / ".copilot").is_dir():
        roots.append(("copilot", user_home / ".copilot" / "skills"))
    if (user_home / ".grok").is_dir():
        roots.append(("grok", user_home / ".grok" / "skills"))
    if (user_home / ".config" / "opencode").is_dir():
        roots.append(("opencode", user_home / ".config" / "opencode" / "skills"))
    return roots


def prepare_user_scope(
    project: Path,
    opener,
    *,
    requested: set[str] | None = None,
    removed: set[str] | None = None,
    environ: Mapping[str, str] | None = None,
    quiet_stdout: bool = False,
) -> dict[str, object]:
    """Delta-sync SHAFT skills into shared user cache and active user host roots without dirtying project."""
    project = Path(project)
    env = os.environ if environ is None else environ
    env_dict = {str(k): str(v) for k, v in env.items()}
    requested = detect._canon(requested)
    removed = detect._canon(removed)
    if USER in removed or (USER in detect.denied(project) and USER not in requested):
        return {"status": "opt-out", "downloads": 0}
    if detect.no_auto(env_dict) and not (requested & set(detect.NAMES)):
        return {"status": "disabled", "downloads": 0}
    info = detect.detect(project)
    if info["kind"] == "none" and not (requested & set(detect.NAMES)):
        return {"status": "absent", "downloads": 0}
    dry_run = env_dict.get("CHAOS_ENGINE_DRY_RUN") == "1"
    offline = env_dict.get("CHAOS_ENGINE_OFFLINE") == "1"
    override = str(env_dict.get("CHAOS_ENGINE_SHAFT_SKILLS_VERSION") or "").strip()
    local = info["kind"] == "core"
    stream = sys.stderr if quiet_stdout else sys.stdout
    try:
        with _shaft_cache_lock("skills-sync", environ=env_dict):
            if local:
                tag, commit = "local", "local"
                listed = _local_rows(project)
            else:
                tag, commit = resolve_pin(project, info, opener, override, environ=env_dict, stream=stream)
                listed = [(relative, blob, b"") for relative, blob in _remote_rows(opener, commit, environ=env_dict)]
            grouped: list[tuple[str, str, bytes, str]] = []
            for relative, blob, content in listed:
                mapped = _classify(relative, core=local)
                if mapped is None:
                    continue
                name, stored = mapped
                if name == USER:
                    grouped.append((stored, blob, content, relative))
            if dry_run:
                return {"status": "dry-run", "downloads": 0, "tag": tag, "files": len(grouped)}
            shared_root = _shaft_shared_cache_root(env_dict) / "skills" / tag
            downloads = 0
            unchanged = 0
            updated = 0
            indexes: dict[str, str] = {}
            payloads: dict[str, bytes] = {}
            for stored, blob, content, remote_relative in grouped:
                dest = _safe_cache_child(shared_root, stored)
                if local:
                    raw = content
                    if dest.is_file() and not dest.is_symlink() and dest.read_bytes() == bootstrap.normalize_payload(raw):
                        unchanged += 1
                    else:
                        updated += 1
                else:
                    matched = False
                    if dest.is_file() and not dest.is_symlink():
                        current = dest.read_bytes()
                        if _matches_blob(current, blob):
                            raw = current
                            matched = True
                            unchanged += 1
                    if not matched:
                        raw, hit = _fetch_blob(opener, commit, remote_relative, blob, offline=offline, environ=env_dict)
                        if hit:
                            downloads += 1
                        updated += 1
                norm = bootstrap.normalize_payload(raw)
                payloads[stored] = norm
                indexes[stored] = bootstrap.payload_sha256(norm)
            for stored, norm in payloads.items():
                dest = _safe_cache_child(shared_root, stored)
                if not (dest.is_file() and not dest.is_symlink() and dest.read_bytes() == norm):
                    _atomic_write_bytes(dest, norm)
            # Prune removed files from shared tag root.
            if shared_root.is_dir():
                for existing in sorted(shared_root.rglob("*"), reverse=True):
                    if existing.is_symlink() or not existing.is_file():
                        continue
                    rel = existing.relative_to(shared_root).as_posix()
                    if rel in {"addon.json", "receipt.json"}:
                        continue
                    if rel not in payloads:
                        existing.unlink(missing_ok=True)
            receipt = {
                "version": str(info.get("version") or tag),
                "tag": tag,
                "commit": commit,
                "detectedFrom": str(info.get("detectedFrom") or "pom.xml"),
                "scope": "user",
                "files": indexes,
            }
            _atomic_write_bytes(shared_root / "addon.json", (json.dumps(ADDON_JSON[USER], indent=2) + "\n").encode("utf-8"))
            _atomic_write_bytes(shared_root / "receipt.json", (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"))
            # Mirror shaft-developer into detected user host skill roots (non-destructive).
            if not local:
                for _host, host_skills in _user_host_skill_roots(env_dict):
                    if host_skills.is_symlink():
                        continue
                    for stored, norm in payloads.items():
                        if not stored.startswith("shaft-developer/"):
                            continue
                        target = _safe_cache_child(host_skills, stored)
                        if not (target.is_file() and not target.is_symlink() and target.read_bytes() == norm):
                            _atomic_write_bytes(target, norm)
            if not _quiet(environ=env_dict):
                print(
                    f"SHAFT skills {tag} (user cache): {updated} updated, {unchanged} unchanged",
                    file=stream,
                    flush=True,
                )
            return {
                "status": "installed",
                "downloads": downloads,
                "updated": updated,
                "unchanged": unchanged,
                "tag": tag,
                "commit": commit,
                "files": len(payloads),
                "path": str(shared_root),
                "receipt": receipt,
            }
    except ValueError as error:
        if str(error).startswith("CE-INSTALL-FAILED"):
            raise
        return {"status": "failed", "error": str(error), "downloads": 0}
    except (OSError, TimeoutError, urllib.error.URLError) as error:
        return {"status": "offline", "offline": True, "error": str(error), "downloads": 0}


def merge_mcp_server_config(
    config_path: Path,
    root_property: str,
    server_name: str,
    entry: dict[str, object],
) -> bool:
    """Idempotently merge one MCP server entry without clobbering existing servers."""
    config_path = Path(config_path)
    if config_path.is_symlink():
        raise ValueError(f"CE-INSTALL-FAILED: symlink MCP config refused: {config_path}")
    existing: dict[str, object] = {}
    if config_path.is_file():
        raw = config_path.read_text(encoding="utf-8")
        if raw.strip():
            loaded = json.loads(raw)
            if not isinstance(loaded, dict):
                raise ValueError(f"CE-INSTALL-FAILED: MCP config root must be JSON object: {config_path}")
            existing = dict(loaded)
    servers = existing.get(root_property)
    if servers is None:
        servers_map: dict[str, object] = {}
    elif isinstance(servers, dict):
        servers_map = dict(servers)
    else:
        raise ValueError(f"CE-INSTALL-FAILED: MCP property {root_property} must be an object")
    if servers_map.get(server_name) == entry:
        return False
    servers_map[server_name] = entry
    existing[root_property] = servers_map
    _atomic_write_bytes(config_path, (json.dumps(existing, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return True


def _detect_host_clients(
    project: Path, env: Mapping[str, str], *, clients: tuple[str, ...] | list[str] | None = None
) -> list[str]:
    explicit = str(env.get("CHAOS_ENGINE_HOST") or env.get("CHAOS_ENGINE_USER_HOSTS") or "").strip().lower()
    if explicit:
        tokens = [raw.strip().lower() for raw in explicit.split(",") if raw.strip()]
        if "all" in tokens:
            return sorted(_SUPPORTED_AGENTIC_CLIENTS)
        selected_env: list[str] = []
        for name in tokens:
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
    project_found = [
        client
        for client, markers in _HOST_CLIENT_MARKERS
        if any((project / marker).exists() for marker in markers)
    ]
    if project_found and (project / ".chaos-engine").is_dir():
        return project_found
    user_found: list[str] = list(project_found)
    data_root = detect._ce_user_data_root(dict(env))
    receipt_path = data_root / "user-receipt.json"
    if receipt_path.is_file() and not receipt_path.is_symlink():
        try:
            doc = json.loads(receipt_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                for key in ("hosts", "hookHosts"):
                    vals = doc.get(key)
                    if isinstance(vals, list):
                        for item in vals:
                            cid = str(item).strip().lower()
                            if cid in _SUPPORTED_AGENTIC_CLIENTS and cid not in user_found:
                                user_found.append(cid)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    if not user_found:
        home_raw = str(env.get("CHAOS_ENGINE_USER_HOME") or "").strip()
        user_home = Path(home_raw).expanduser() if home_raw else Path.home()
        home_markers = (
            ("claude", (".claude", ".claude.json")),
            ("codex", (".codex",)),
            ("antigravity", (".gemini/antigravity",)),
            ("gemini", (".gemini",)),
            ("cursor", (".cursor",)),
            ("grok", (".grok",)),
            ("opencode", (".config/opencode",)),
            ("copilot", (".copilot",)),
        )
        for cid, markers in home_markers:
            if any((user_home / m).exists() for m in markers) and cid not in user_found:
                user_found.append(cid)
    return user_found


def _detect_host_client(project: Path, env: Mapping[str, str]) -> str | None:
    found = _detect_host_clients(project, env)
    return found[0] if found else None


def _in_ci_or_no_input(env: Mapping[str, str]) -> bool:
    if str(env.get("CHAOS_ENGINE_SHAFT_AUTO_TOOLS", "")).strip() == "1":
        return False
    if any(bool(env.get(name)) for name in ("CI", "GITHUB_ACTIONS", "TF_BUILD", "BUILDKITE", "JENKINS_URL")):
        return True
    return False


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


def _is_windows() -> bool:
    return os.name == "nt"


def provision_agentic_tools(
    project: Path,
    opener,
    *,
    skip_tools: bool = False,
    skip_pack_post_install: bool = False,
    offline: bool = False,
    dry_run: bool = False,
    runner=None,
    environ: Mapping[str, str] | None = None,
    clients: tuple[str, ...] | list[str] | None = None,
    quiet_stdout: bool = False,
    resolved_tag: str = "",
    resolved_commit: str = "",
) -> dict[str, object]:
    """Idempotently install/update ``shaft-cli`` and ``shaft-mcp`` in SHAFT projects only."""
    project = Path(project)
    env = os.environ if environ is None else environ
    env_dict = {str(k): str(v) for k, v in env.items()}
    if _is_windows():
        env_dict = {k: v for k, v in env_dict.items() if k.casefold() != "psmodulepath"}
    active_runner = subprocess.run if runner is None else runner
    stream = sys.stderr if quiet_stdout else sys.stdout
    if (
        detect.is_auto_tools_disabled(env_dict)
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
    receipt = detect._receipt(project, environ=env_dict)
    tag = str(resolved_tag or receipt.get("tag") or info.get("version") or "")
    commit = str(resolved_commit or receipt.get("commit") or "")
    target_clients = _detect_host_clients(project, env_dict, clients=clients)
    first_client = target_clients[0] if target_clients else None
    manual_cmd = _manual_tools_command(first_client, tag)
    if offline or str(env_dict.get("CHAOS_ENGINE_OFFLINE", "")).strip() == "1":
        if not _quiet(environ=env_dict):
            print(f"SHAFT agentic tools skipped (offline). Run: {manual_cmd}", file=stream, flush=True)
        return {"status": "skipped", "reason": "offline"}
    if dry_run or str(env_dict.get("CHAOS_ENGINE_DRY_RUN", "")).strip() == "1":
        return {"status": "dry-run"}
    if _in_ci_or_no_input(env_dict):
        if not _quiet(environ=env_dict):
            print(f"SHAFT agentic tools skipped (non-interactive/CI). Run: {manual_cmd}", file=stream, flush=True)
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
    if _quiet(environ=env_dict) or quiet_stdout:
        base_argv.append("--quiet")
        env_dict.setdefault("SHAFT_MCP_QUIET", "1")
    if detect.TAG.fullmatch(tag):
        base_argv.extend(["--version", tag])
    invocations = [[*base_argv, "--client", c] for c in (pending_clients or target_clients)] or [base_argv]

    local_script = project / "scripts" / "mcp" / "install_shaft_agentic_tools.py"
    if local_script.is_file() and not local_script.is_symlink():
        for argv_tail in invocations:
            completed = active_runner(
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
            print(f"warning: SHAFT agentic tools skipped (no pinned commit). Run: {manual_cmd}", file=stream, flush=True)
            return {"status": "skipped", "reason": "unpinned"}
        try:
            blob_sha = _tree_blob_sha(
                opener,
                resolved_commit,
                ("scripts", "mcp", "install_shaft_agentic_tools.py"),
                environ=env_dict,
            )
        except (OSError, urllib.error.URLError, ValueError) as error:
            print(f"warning: SHAFT agentic tools tree lookup failed ({error}). Run: {manual_cmd}", file=stream, flush=True)
            return {"status": "failed", "error": str(error)}
        if blob_sha is None:
            print(f"warning: SHAFT agentic tools script missing at {resolved_commit[:12]}. Run: {manual_cmd}", file=stream, flush=True)
            return {"status": "failed", "error": "missing-blob-sha"}
        content = _cached_shaft(blob_sha, environ=env_dict)
        if content is None:
            url = (
                f"https://raw.githubusercontent.com/{REPOSITORY}/{resolved_commit}/"
                "scripts/mcp/install_shaft_agentic_tools.py"
            )
            try:
                content = _read(opener, url, environ=env_dict)
            except (OSError, urllib.error.URLError, ValueError) as error:
                print(f"warning: SHAFT agentic tools script fetch failed ({error}). Run: {manual_cmd}", file=stream, flush=True)
                return {"status": "failed", "error": str(error)}
            if not _matches_blob(content, blob_sha):
                print(f"warning: SHAFT agentic tools script hash mismatch. Run: {manual_cmd}", file=stream, flush=True)
                return {"status": "failed", "error": "blob-hash-mismatch"}
            _store_shaft(blob_sha, content, environ=env_dict)
        with tempfile.TemporaryDirectory(prefix="ce-shaft-tools-") as tmpdir:
            script = Path(tmpdir) / "install_shaft_agentic_tools.py"
            script.write_bytes(content)
            for argv_tail in invocations:
                completed = active_runner(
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
            file=stream,
            flush=True,
        )
        return {"status": "failed", "returncode": int(completed.returncode)}
    if not _quiet(environ=env_dict):
        print(f"SHAFT agentic tools ({tag or 'latest'}): shaft-cli + shaft-mcp provisioned", file=stream, flush=True)
    return {"status": "installed", "version": tag or "latest", "client": first_client or "cli-only"}
