#!/usr/bin/env python3
"""ChaosBrain 3rd Arm: Technology Knowledge Discovery, Curriculum, Vault & Bidirectional Index (#897).

Repo-agnostic deterministic discovery of subprojects and pinned dependencies
(cleanly separated into `dev` vs `test-automation`), domain mastery curriculum
synthesis, taint-isolated official-source Scout contract (with offline deterministic
synthesis), Markdown vault generation under `technology/`, and bidirectional
`Technology <-> Subproject` mapping (`technology/INDEX.md` + `technology/index.json`).
Stdlib only; Python 3.14+.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

for _p in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from runtime import deep_research, domain_vault, explore, user_overlay  # noqa: E402

CATEGORY_DEV = "dev"
CATEGORY_TEST = "test-automation"

_TEST_EXACT_NAMES = frozenset({
    "pytest", "unittest", "unittest2", "nose", "nose2", "behave", "locust", "hypothesis",
    "coverage", "playwright", "selenium", "appium", "robotframework", "tox", "nox",
    "requests-mock", "responses", "faker", "factory-boy", "factory_boy", "freezegun",
    "jest", "vitest", "mocha", "chai", "sinon", "cypress", "puppeteer", "webdriverio",
    "supertest", "msw", "k6", "nyc", "c8", "ts-jest", "ava", "tap", "detox",
    "junit", "testng", "mockito", "assertj", "hamcrest", "cucumber", "rest-assured",
    "wiremock", "testcontainers", "karate", "gatling", "jacoco", "allure",
    "testify", "gomock", "ginkgo", "gomega",
    "criterion", "proptest", "mockall", "rstest",
    "xunit", "nunit", "mstest", "fluentassertions", "moq", "nsubstitute", "specflow", "reqnroll",
    "rspec", "capybara", "minitest", "phpunit", "codeception", "mockery",
})

_TEST_SUBSTRINGS = (
    "pytest", "junit", "testng", "selenium", "playwright", "appium", "cypress",
    "webdriver", "rest-assured", "restassured", "mockito", "assertj", "hamcrest",
    "cucumber", "allure", "testcontainers", "testing-library", "@playwright/",
    "spring-boot-starter-test", "shaft", "com.shaft", "gatling", "locust", "behave",
    "xunit", "nunit", "mstest", "fluentassertions", "rspec", "phpunit", "pestphp",
    "mock", "faker", "supertest", "vitest", "jest", "mocha", "chai", "sinon",
)

_DEV_OVERRIDES = frozenset({
    "typescript", "eslint", "prettier", "vite", "webpack", "rollup", "esbuild",
    "babel", "ruff", "black", "mypy", "pyright", "flake8", "isort", "pydantic",
    "fastapi", "flask", "django", "react", "next", "vue", "angular", "express",
    "spring-boot-starter-web", "spring-boot-starter-data-jpa",
})

_OFFICIAL_DOC_HINTS: dict[str, str] = {
    "pytest": "https://docs.pytest.org/",
    "playwright": "https://playwright.dev/",
    "@playwright/test": "https://playwright.dev/docs/intro",
    "selenium": "https://www.selenium.dev/documentation/",
    "selenium-java": "https://www.selenium.dev/documentation/",
    "appium": "https://appium.io/docs/en/latest/",
    "java-client": "https://appium.io/docs/en/latest/",
    "testng": "https://testng.org/",
    "junit": "https://junit.org/junit5/docs/current/user-guide/",
    "junit-jupiter": "https://junit.org/junit5/docs/current/user-guide/",
    "junit-jupiter-api": "https://junit.org/junit5/docs/current/user-guide/",
    "rest-assured": "https://rest-assured.io/",
    "mockito-core": "https://site.mockito.org/",
    "assertj-core": "https://assertj.github.io/doc/",
    "testcontainers": "https://testcontainers.com/guides/",
    "k6": "https://grafana.com/docs/k6/latest/",
    "jest": "https://jestjs.io/docs/getting-started",
    "vitest": "https://vitest.dev/guide/",
    "cypress": "https://docs.cypress.io/",
    "fastapi": "https://fastapi.tiangolo.com/",
    "pydantic": "https://docs.pydantic.dev/",
    "django": "https://docs.djangoproject.com/",
    "flask": "https://flask.palletsprojects.com/",
    "sqlalchemy": "https://docs.sqlalchemy.org/",
    "react": "https://react.dev/",
    "next": "https://nextjs.org/docs",
    "typescript": "https://www.typescriptlang.org/docs/",
    "spring-boot-starter-web": "https://docs.spring.io/spring-boot/",
    "express": "https://expressjs.com/",
    "gin": "https://gin-gonic.com/docs/",
    "tokio": "https://tokio.rs/tokio/tutorial",
    "serde": "https://serde.rs/",
    "python": "https://docs.python.org/3/",
    "node": "https://nodejs.org/docs/latest/api/",
    "go": "https://go.dev/doc/",
}

_MANIFEST_FILENAMES = frozenset({
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
    "libs.versions.toml", "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock",
    "pyproject.toml", "uv.lock", "poetry.lock", "Cargo.toml", "Cargo.lock", "go.mod", "go.work",
    "Gemfile", "composer.json",
    "house-standards.json",
})


def _slug(val: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(val or "").casefold()).strip("-") or "dep"


def _jlist(items: list[str] | tuple[str, ...]) -> str:
    return json.dumps(list(dict.fromkeys(str(x) for x in items if str(x).strip())))


def _is_test_dependency(name: str, *, scope: str = "", manifest_name: str = "") -> bool:
    norm = name.strip().casefold()
    short = norm.split("/")[-1].split(":")[-1]
    if short in _DEV_OVERRIDES or norm in _DEV_OVERRIDES:
        return False
    if short in _TEST_EXACT_NAMES or norm in _TEST_EXACT_NAMES:
        return True
    if any(tok in norm for tok in _TEST_SUBSTRINGS):
        return True
    if scope.casefold() in {"test", "testimplementation", "testruntimeonly", "androidtestimplementation", "test-automation"}:
        if any(tok in norm for tok in ("test", "spec", "mock", "assert", "e2e", "bdd", "fake", "fixture", "allure", "report")):
            return True
    if manifest_name.casefold().startswith("requirements") and any(k in manifest_name.casefold() for k in ("test", "qa", "e2e")):
        if not any(tok in norm for tok in ("lint", "ruff", "black", "mypy", "flake8")):
            return True
    return False


def _official_urls(name: str, ecosystem: str, version: str) -> list[str]:
    norm = name.strip().casefold()
    short = norm.split(":")[-1].split("/")[-1]
    urls: list[str] = []
    for key in (norm, short):
        if key in _OFFICIAL_DOC_HINTS:
            urls.append(_OFFICIAL_DOC_HINTS[key])
    ver_clean = re.sub(r"^[~^=<>! ]+", "", version or "").strip()
    if ecosystem == "python":
        urls.append(f"https://pypi.org/project/{short}/")
    elif ecosystem == "node":
        urls.append(f"https://www.npmjs.com/package/{name}")
    elif ecosystem in {"maven", "gradle"} and ":" in name:
        grp, art = name.split(":", 1)
        urls.append(f"https://central.sonatype.com/artifact/{grp}/{art}")
    elif ecosystem == "rust":
        urls.append(f"https://docs.rs/{short}/{ver_clean}" if ver_clean and ver_clean != "unpinned" else f"https://crates.io/crates/{short}")
    elif ecosystem == "go":
        urls.append(f"https://pkg.go.dev/{name}" + (f"@{ver_clean}" if ver_clean and ver_clean != "unpinned" else ""))
    elif ecosystem == "dotnet":
        urls.append(f"https://www.nuget.org/packages/{name}")
    elif ecosystem == "ruby":
        urls.append(f"https://rubygems.org/gems/{name}")
    elif ecosystem == "php":
        urls.append(f"https://packagist.org/packages/{name}")
    elif ecosystem == "docker":
        img = name.split("/", 1)[-1]
        urls.append(f"https://hub.docker.com/_/{img}" if "/" not in name else f"https://hub.docker.com/r/{name}")
    elif ecosystem == "github-actions":
        urls.append(f"https://github.com/{name}")
    return list(dict.fromkeys(urls)) or ["https://devdocs.io/"]


def _is_manifest_file(path: Path) -> bool:
    name = path.name
    lower = name.lower()
    if name in _MANIFEST_FILENAMES:
        return True
    if name.startswith("requirements") and name.endswith(".txt"):
        return True
    if name.startswith("Dockerfile") or lower.endswith(".dockerfile"):
        return True
    if lower in {"docker-compose.yml","docker-compose.yaml","compose.yml","compose.yaml"}:
        return True
    if path.suffix.casefold() == ".csproj":
        return True
    parts = path.parts
    if len(parts) >= 3 and parts[-3] == ".github" and parts[-2] == "workflows" and path.suffix.casefold() in {".yml", ".yaml"}:
        return True
    # model/tool lock files (structured, deterministic)
    if lower in {"models.lock.json", "model.lock.json", "models.json", "tool-versions.txt", "versions.json"}:
        return True
    if lower.endswith(".lock.json") and "model" in lower:
        return True
    if "model" in lower and lower.endswith(".json") and any(p in parts for p in ("models", "setup", "scripts")):
        return True
    return False


_SYNTHETIC_FIXTURE_PREFIXES = ("tests/fixtures", "test/fixtures", "evals/live-tasks", "evals/synthetic", "evals/fixtures")


def _scan_manifest_paths(project: Path) -> list[Path]:
    found: list[Path] = []
    project = Path(project).resolve()
    skip = domain_vault._SKIP_SCAN_DIRS
    for root, dirs, files in os.walk(project):
        root_p = Path(root)
        try:
            rel_dir = "" if root_p == project else root_p.relative_to(project).as_posix().casefold()
        except ValueError:
            rel_dir = ""
        if rel_dir and any(rel_dir == p or rel_dir.startswith(p + "/") for p in _SYNTHETIC_FIXTURE_PREFIXES):
            dirs[:] = []
            continue
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d in skip or (d.startswith(".") and d != ".github"):
                continue
            cand_rel = f"{rel_dir}/{d}".lstrip("/").casefold()
            if any(cand_rel == p or cand_rel.startswith(p + "/") for p in _SYNTHETIC_FIXTURE_PREFIXES):
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for fname in sorted(files):
            p = root_p / fname
            if p.is_symlink():
                continue
            if _is_manifest_file(p):
                found.append(p)
    return sorted(found)


def _manifest_fingerprint(project: Path, manifest_paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in manifest_paths:
        try:
            rel = p.relative_to(project).as_posix()
            data = p.read_bytes()
        except OSError:
            continue
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(hashlib.sha256(data).digest())
        h.update(b"\n")
    return h.hexdigest()


def _discover_all_subprojects(project: Path, manifests: list[Path]) -> list[dict[str, Any]]:
    from runtime import domain_layers

    raw_subs = domain_layers._discover_subprojects(project)
    by_rel: dict[str, dict[str, Any]] = {}
    for cid, cdir, eco, _desc in raw_subs:
        rel = "." if cdir.resolve() == project.resolve() else cdir.resolve().relative_to(project.resolve()).as_posix()
        by_rel[rel] = {"id": cid, "path": rel, "ecosystem": eco, "dir": cdir.resolve()}

    for mf in manifests:
        rel_mf = mf.relative_to(project).as_posix()
        if rel_mf.startswith(".github/") or mf.name in {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Cargo.lock", "uv.lock", "poetry.lock", "go.work", "settings.gradle", "settings.gradle.kts"}:
            continue
        parent_rel = "." if mf.parent.resolve() == project.resolve() else mf.parent.resolve().relative_to(project.resolve()).as_posix()
        if parent_rel not in by_rel:
            eco = (
                "dotnet" if mf.suffix.casefold() == ".csproj"
                else "ruby" if mf.name == "Gemfile"
                else "php" if mf.name == "composer.json"
                else "gradle" if mf.name.startswith("build.gradle")
                else "python" if mf.name.startswith("requirements") or mf.name == "pyproject.toml"
                else "node" if mf.name == "package.json"
                else "maven" if mf.name == "pom.xml"
                else "rust" if mf.name == "Cargo.toml"
                else "go" if mf.name == "go.mod"
                else "docker"
            )
            sid = _slug(project.name if parent_rel == "." else mf.parent.name)
            if any(v["id"] == sid for v in by_rel.values()):
                sid = _slug(parent_rel.replace("/", "-"))
            by_rel[parent_rel] = {"id": sid, "path": parent_rel, "ecosystem": eco, "dir": mf.parent.resolve()}

    if not by_rel:
        by_rel["."] = {"id": _slug(project.name), "path": ".", "ecosystem": "single-context", "dir": project.resolve()}

    subs = sorted(by_rel.values(), key=lambda s: (0 if s["path"] == "." else len(s["path"].split("/")), s["path"]))
    non_root_prefixes = [s["path"] for s in subs if s["path"] != "."]
    product_files = domain_vault._iter_product_files(project)

    for sub in subs:
        sp = sub["path"]
        areas: set[str] = set()
        for fp in product_files:
            rel = fp.relative_to(project).as_posix()
            if sp == ".":
                if any(rel == pref or rel.startswith(pref + "/") for pref in non_root_prefixes):
                    continue
                area = fp.parent.relative_to(project).as_posix() if fp.parent != project else "."
            else:
                if rel != sp and not rel.startswith(sp + "/"):
                    continue
                area = fp.parent.relative_to(project).as_posix()
            areas.add(area)
        sub["code_areas"] = sorted(areas)[:20] or [sp]
    return subs


def _owner_subproject(rel_manifest: str, subs: list[dict[str, Any]]) -> dict[str, Any]:
    parent = Path(rel_manifest).parent.as_posix()
    if parent == "":
        parent = "."
    specific = [s for s in subs if s["path"] != "."]
    for sub in sorted(specific, key=lambda s: len(s["path"]), reverse=True):
        if parent == sub["path"] or parent.startswith(sub["path"] + "/"):
            return sub
    return next((s for s in subs if s["path"] == "."), subs[0])


def _load_lock_versions(project: Path, manifests: list[Path]) -> dict[tuple[str, str], str]:
    """Return {(ecosystem, lower_name): pinned_version} from lockfiles present in the repo."""
    locks: dict[tuple[str, str], str] = {}
    for mf in manifests:
        if mf.name == "package-lock.json":
            try:
                doc = json.loads(mf.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            pkgs = doc.get("packages") if isinstance(doc, dict) else None
            if isinstance(pkgs, dict):
                for k, v in pkgs.items():
                    if k.startswith("node_modules/") and isinstance(v, dict) and v.get("version"):
                        pkg_name = k.split("node_modules/")[-1]
                        locks[("node", pkg_name.casefold())] = str(v["version"])
            deps = doc.get("dependencies") if isinstance(doc, dict) else None
            if isinstance(deps, dict):
                for k, v in deps.items():
                    if isinstance(v, dict) and v.get("version"):
                        locks.setdefault(("node", str(k).casefold()), str(v["version"]))
        elif mf.name == "Cargo.lock":
            try:
                doc = tomllib.loads(mf.read_text(encoding="utf-8", errors="replace"))
                for pkg in doc.get("package") or []:
                    if isinstance(pkg, dict) and pkg.get("name") and pkg.get("version"):
                        locks[("rust", str(pkg["name"]).casefold())] = str(pkg["version"])
            except (OSError, ValueError):
                pass
        elif mf.name in {"uv.lock", "poetry.lock"}:
            try:
                doc = tomllib.loads(mf.read_text(encoding="utf-8", errors="replace"))
                for pkg in doc.get("package") or []:
                    if isinstance(pkg, dict) and pkg.get("name") and pkg.get("version"):
                        locks[("python", str(pkg["name"]).casefold())] = str(pkg["version"])
            except (OSError, ValueError):
                pass
    return locks


def _parse_req_line(line: str) -> tuple[str, str] | None:
    clean = line.split("#", 1)[0].split(";", 1)[0].strip()
    if not clean or clean.startswith(("-", "--", "git+", "http://", "https://")):
        return None
    m = re.match(r"^([A-Za-z0-9_.\-]+)(?:\[[^\]]+\])?\s*([~^=<>!]+.*)?$", clean)
    if not m:
        return None
    name = m.group(1).strip()
    ver = (m.group(2) or "").strip()
    ver = ver.lstrip("=").strip() if ver.startswith("==") else ver
    return name, (ver or "unpinned")


def _extract_manifest_deps(mf: Path, rel_mf: str, lock_versions: dict[tuple[str, str], str]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    name = mf.name
    try:
        text = mf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out

    def _add(dep: str, ver: str, eco: str, scope: str = "") -> None:
        dname = dep.strip()
        if not dname:
            return
        pinned = lock_versions.get((eco, dname.casefold())) or ver.strip() or "unpinned"
        cat = CATEGORY_TEST if _is_test_dependency(dname, scope=scope, manifest_name=name) else CATEGORY_DEV
        out.append({"dependency": dname, "version": pinned, "ecosystem": eco, "category": cat, "manifest": rel_mf})

    if name == "package.json":
        try:
            doc = json.loads(text)
        except ValueError:
            return out
        if isinstance(doc, dict):
            eng = doc.get("engines")
            if isinstance(eng, dict):
                for k,v in eng.items():
                    if isinstance(v,str):
                        _add(str(k), str(v), "node", scope="runtime")
            pm = doc.get("packageManager")
            if isinstance(pm, str) and "@" in pm:
                n,v = pm.split("@",1)
                _add(n, v, "node", scope="tooling")
            for sec, sc in (("dependencies", "compile"), ("devDependencies", "dev"), ("peerDependencies", "compile"), ("optionalDependencies", "compile")):
                block = doc.get(sec)
                if isinstance(block, dict):
                    for pkg, ver in sorted(block.items()):
                        _add(str(pkg), str(ver), "node", scope=sc)
    elif name == "pyproject.toml":
        try:
            doc = tomllib.loads(text)
        except ValueError:
            return out
        proj = doc.get("project") if isinstance(doc.get("project"), dict) else {}
        if proj.get("requires-python"):
            _add("python", str(proj["requires-python"]), "python", scope="runtime")
        bs = doc.get("build-system") if isinstance(doc.get("build-system"), dict) else {}
        for req in (bs.get("requires") or []):
            if isinstance(req, str) and (parsed := _parse_req_line(req)):
                _add(parsed[0], parsed[1], "python", scope="build")
        for req in proj.get("dependencies") or []:
            if isinstance(req, str) and (parsed := _parse_req_line(req)):
                _add(parsed[0], parsed[1], "python", scope="compile")
        for grp, items in (proj.get("optional-dependencies") or {}).items():
            sc = "test" if "test" in str(grp).casefold() else "dev"
            for req in items or []:
                if isinstance(req, str) and (parsed := _parse_req_line(req)):
                    _add(parsed[0], parsed[1], "python", scope=sc)
        for grp, items in (doc.get("dependency-groups") or {}).items():
            sc = "test" if "test" in str(grp).casefold() else "dev"
            for req in items or []:
                if isinstance(req, str) and (parsed := _parse_req_line(req)):
                    _add(parsed[0], parsed[1], "python", scope=sc)
        poetry = ((doc.get("tool") or {}).get("poetry") or {})
        for sec, sc in (("dependencies", "compile"), ("dev-dependencies", "dev")):
            blk = poetry.get(sec)
            if isinstance(blk, dict):
                for pkg, ver in sorted(blk.items()):
                    if isinstance(ver, str):
                        _add(str(pkg), ver, "python", scope=sc)
                    elif isinstance(ver, dict):
                        _add(str(pkg), str(ver.get("version") or "unpinned"), "python", scope=sc)
        if isinstance((doc.get("tool") or {}).get("pytest"), dict):
            _add("pytest", "configured", "python", scope="test")
    elif name.startswith("requirements") and name.endswith(".txt"):
        for ln in text.splitlines():
            if parsed := _parse_req_line(ln):
                _add(parsed[0], parsed[1], "python", scope="test" if "test" in name.casefold() else "compile")
    elif name == "pom.xml":
        try:
            root_el = ET.fromstring(text)  # nosec B314
        except ET.ParseError:
            return out
        props: dict[str, str] = {}
        for el in root_el.iter():
            tag = el.tag.split("}")[-1]
            if tag == "properties":
                for ch in list(el):
                    if ch.text:
                        props[ch.tag.split("}")[-1]] = ch.text.strip()
        def _resolve_prop(val: str) -> str:
            m = re.fullmatch(r"\$\{([^}]+)\}", val.strip())
            return props.get(m.group(1), val.strip()) if m else val.strip()

        for dep in root_el.iter():
            if dep.tag.split("}")[-1] != "dependency":
                continue
            gid = art = ver = scope = ""
            for ch in list(dep):
                ct = ch.tag.split("}")[-1]
                val = (ch.text or "").strip()
                if ct == "groupId":
                    gid = val
                elif ct == "artifactId":
                    art = val
                elif ct == "version":
                    ver = _resolve_prop(val)
                elif ct == "scope":
                    scope = val
            if art:
                _add(f"{gid}:{art}" if gid else art, ver or "managed", "maven", scope=scope)
    elif name in {"build.gradle", "build.gradle.kts"}:
        pat = re.compile(
            r"""(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|androidTestImplementation)\s*\(?\s*['"]([^'":\s]+:[^'":\s]+)(?::([^'"\s)]+))?['"]\s*\)?"""
        )
        for m in pat.finditer(text):
            _add(m.group(2), m.group(3) or "managed", "gradle", scope=m.group(1))
        for m in re.finditer(r"""id\s*\(?\s*['"]([^'"]+)['"]\s*\)?\s*version\s*['"]([^'"]+)['"]""", text):
            _add(m.group(1), m.group(2), "gradle", scope="plugin")
    elif name == "Cargo.toml":
        try:
            doc = tomllib.loads(text)
        except ValueError:
            return out
        for sec, sc in (("dependencies", "compile"), ("dev-dependencies", "dev"), ("build-dependencies", "build")):
            blk = doc.get(sec)
            if isinstance(blk, dict):
                for pkg, val in sorted(blk.items()):
                    ver = val if isinstance(val, str) else (str(val.get("version") or "unpinned") if isinstance(val, dict) else "unpinned")
                    _add(str(pkg), ver, "rust", scope=sc)
    elif name == "go.mod":
        if gm := re.search(r"(?m)^go\s+([0-9]+\.[0-9]+(?:\.[0-9]+)?)", text):
            _add("go", gm.group(1), "go", scope="runtime")
        in_block = False
        for ln in text.splitlines():
            s = ln.split("//", 1)[0].strip()
            if s.startswith("require ("):
                in_block = True
                continue
            if in_block and s == ")":
                in_block = False
                continue
            if s.startswith("require ") and "(" not in s:
                parts = s[8:].split()
                if len(parts) >= 2:
                    _add(parts[0], parts[1], "go", scope="compile")
            elif in_block and s:
                parts = s.split()
                if len(parts) >= 2:
                    _add(parts[0], parts[1], "go", scope="compile")
    elif mf.suffix.casefold() == ".csproj":
        try:
            root_el = ET.fromstring(text)  # nosec B314
            for tf in root_el.iter("TargetFramework"):
                if tf.text:
                    _add("dotnet", tf.text.strip(), "dotnet", scope="runtime")
            for pr in root_el.iter("PackageReference"):
                inc = pr.attrib.get("Include") or pr.attrib.get("Update") or ""
                ver = pr.attrib.get("Version") or "unpinned"
                if inc:
                    _add(inc, ver, "dotnet", scope="compile")
        except ET.ParseError:
            pass
    elif name == "Gemfile":
        for m in re.finditer(r"""(?m)^\s*gem\s+['"]([^'"]+)['"](?:\s*,\s*['"]([^'"]+)['"])?""", text):
            _add(m.group(1), m.group(2) or "unpinned", "ruby", scope="compile")
    elif name == "composer.json":
        try:
            doc = json.loads(text)
        except ValueError:
            return out
        if isinstance(doc, dict):
            for sec, sc in (("require", "compile"), ("require-dev", "dev")):
                blk = doc.get(sec)
                if isinstance(blk, dict):
                    for pkg, ver in sorted(blk.items()):
                        _add(str(pkg), str(ver), "php", scope=sc)
    elif name.startswith("Dockerfile") or name.lower().endswith('.dockerfile'):
        for m in re.finditer(r"(?im)^\s*FROM\s+([^\s]+)", text):
            img = m.group(1).strip()
            if img.lower() == 'scratch':
                _add('scratch','n/a','docker', scope='container')
            elif ':' in img:
                nm,ver = img.rsplit(':',1)
                _add(nm.rsplit('/',1)[-1], ver, 'docker', scope='container')
            elif '@' in img:
                nm,ver = img.split('@',1)
                _add(nm.rsplit('/',1)[-1], ver, 'docker', scope='container')
            else:
                _add(img.rsplit('/',1)[-1], 'latest', 'docker', scope='container')
    elif name.lower() in {'docker-compose.yml','docker-compose.yaml','compose.yml','compose.yaml'}:
        for m in re.finditer(r"(?im)^\s*image:\s*([^\s#]+)", text):
            img = m.group(1).strip().strip('"\'')
            if ':' in img and not img.endswith(':'):
                nm,ver = img.rsplit(':',1)
                _add(nm.rsplit('/',1)[-1], ver, 'docker', scope='container')
            elif '@' in img:
                nm,ver = img.split('@',1)
                _add(nm.rsplit('/',1)[-1], ver, 'docker', scope='container')
            else:
                _add(img.rsplit('/',1)[-1], 'latest', 'docker', scope='container')
    elif len(mf.parts) >= 3 and mf.parts[-3] == ".github" and mf.parts[-2] == "workflows":
        for m in re.finditer(r"(?m)^\s*-?\s*uses:\s*([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([^\s#]+)", text):
            _add(m.group(1), m.group(2), "github-actions", scope="ci")
        for m in re.finditer(r"python-version:\s*['\"]?([0-9.x]+)", text):
            _add("python", m.group(1), "tool", scope="runtime")
        for m in re.finditer(r"node-version:\s*['\"]?([0-9.x]+)", text):
            _add("node", m.group(1), "tool", scope="runtime")
        for m in re.finditer(r"go-version:\s*['\"]?([0-9.x]+)", text):
            _add("go", m.group(1), "tool", scope="runtime")
        for m in re.finditer(r"java-version:\s*['\"]?([0-9.x]+)", text):
            _add("java", m.group(1), "tool", scope="runtime")
    elif name.lower() == "house-standards.json":
        try:
            obj = json.loads(text)
        except ValueError:
            return out
        def walk(o: Any, prefix: str = "") -> None:
            if isinstance(o, dict):
                for k, v in o.items():
                    lk = str(k).lower()
                    pfx = f"{prefix}.{lk}" if prefix else lk
                    if lk in {"engine","model","ffmpeg","remotion","fframes","rhubarb","whisper","chatterbox","deepfilternet","yunet_model","faster_whisper"} and isinstance(v,(str,int,float)):
                        if lk == "engine":
                            _add(prefix or "engine", str(v), "tool", scope="engine")
                        elif lk in {"model","yunet_model"}:
                            _add(str(v), "declared", "model", scope="declared")
                        else:
                            _add(str(k), str(v), "tool", scope="declared")
                    if (lk.endswith("_version") or lk in {"version","revision"}) and isinstance(v,(str,int,float)) and prefix:
                        _add(prefix, str(v), "tool", scope="version")
                    if lk == "models_lock" and isinstance(v, str):
                        _add("models.lock", v, "model", scope="lock-ref")
                    walk(v, str(k))
            elif isinstance(o, list):
                for it in o:
                    walk(it, prefix)
        walk(obj)
    elif name.lower() in {"models.lock.json","model.lock.json","models.json"} or (name.lower().endswith(".lock.json") and "model" in name.lower()) or name.lower().endswith("model_index.json") or ("model" in name.lower() and name.lower().endswith(".json")):
        try:
            obj = json.loads(text)
        except ValueError:
            return out
        def scan(o: Any) -> None:
            if isinstance(o, dict):
                if ("name" in o or "id" in o) and any(x in o for x in ("version","revision","sha256","url","filename","repo","model","source")):
                    nm = str(o.get("name") or o.get("id") or o.get("model") or "model")
                    ver = str(o.get("version") or o.get("revision") or ((o.get("sha256") or "")[:12]) or "unpinned")
                    _add(nm, ver, "model", scope="artifact")
                for k,v in o.items():
                    if isinstance(v, dict) and isinstance(k,str) and any(x in v for x in ("revision","sha256","url","filename","repo","model","source","artifact")):
                        ver = str(v.get("version") or v.get("revision") or ((v.get("sha256") or "")[:12]) or "unpinned")
                        _add(k, ver, "model", scope="artifact")
                    if str(k).lower() in ("tools","tool_versions","versions","engines") and isinstance(v, dict):
                        for tn,tv in v.items():
                            if isinstance(tv,(str,int,float)):
                                _add(str(tn), str(tv), "tool", scope="declared")
                    scan(v)
            elif isinstance(o, list):
                for it in o: scan(it)
        scan(obj)
    return out


def discover_technology(project: Path) -> dict[str, Any]:
    """Deterministically discover subprojects, manifests, and dev vs test-automation dependencies."""
    project = Path(project).resolve()
    manifests = _scan_manifest_paths(project)
    fingerprint = _manifest_fingerprint(project, manifests)
    subs = _discover_all_subprojects(project, manifests)
    locks = _load_lock_versions(project, manifests)

    agg: dict[tuple[str, str], dict[str, Any]] = {}
    for mf in manifests:
        rel_mf = mf.relative_to(project).as_posix()
        owner = _owner_subproject(rel_mf, subs)
        for item in _extract_manifest_deps(mf, rel_mf, locks):
            key = (item["ecosystem"], item["dependency"].casefold())
            ent = agg.setdefault(key, {
                "dependency": item["dependency"],
                "slug": _slug(item["dependency"].replace(":", "-").replace("/", "-")),
                "version": item["version"],
                "category": item["category"],
                "ecosystem": item["ecosystem"],
                "subprojects": [],
                "subproject_paths": [],
                "code_areas": [],
                "manifests": [],
                "official_sources": _official_urls(item["dependency"], item["ecosystem"], item["version"]),
            })
            if ent["version"] in {"unpinned", "managed", "configured"} and item["version"] not in {"unpinned", "managed", "configured"}:
                ent["version"] = item["version"]
            if item["category"] == CATEGORY_TEST:
                ent["category"] = CATEGORY_TEST
            if owner["id"] not in ent["subprojects"]:
                ent["subprojects"].append(owner["id"])
            if owner["path"] not in ent["subproject_paths"]:
                ent["subproject_paths"].append(owner["path"])
            for area in owner["code_areas"]:
                if area not in ent["code_areas"]:
                    ent["code_areas"].append(area)
            if rel_mf not in ent["manifests"]:
                ent["manifests"].append(rel_mf)

    deps = sorted(agg.values(), key=lambda d: (d["category"], d["ecosystem"], d["slug"]))
    seen_slugs: dict[tuple[str, str], int] = {}
    for d in deps:
        pair = (d["category"], d["slug"])
        cnt = seen_slugs.get(pair, 0)
        seen_slugs[pair] = cnt + 1
        if cnt > 0:
            d["slug"] = f"{d['slug']}-{d['ecosystem']}"

    dev_deps = [d for d in deps if d["category"] == CATEGORY_DEV]
    test_deps = [d for d in deps if d["category"] == CATEGORY_TEST]
    return {
        "schemaVersion": 1,
        "project": project.as_posix(),
        "manifest_fingerprint": fingerprint,
        "manifests": [m.relative_to(project).as_posix() for m in manifests],
        "subprojects": [{k: v for k, v in s.items() if k != "dir"} for s in subs],
        "dependencies": deps,
        "dev_dependencies": dev_deps,
        "test_automation_dependencies": test_deps,
        "counts": {
            "total": len(deps),
            "dev": len(dev_deps),
            "test-automation": len(test_deps),
            "subprojects": len(subs),
            "manifests": len(manifests),
        },
    }


def synthesize_curriculum(dep: dict[str, Any]) -> list[str]:
    """Synthesize a dependency-specific Domain Mastery Curriculum checklist."""
    name = dep["dependency"]
    ver = dep["version"]
    eco = dep["ecosystem"]
    cat = dep["category"]
    subs = ", ".join(dep.get("subprojects") or ["root"])
    return [
        f"- [ ] **Architecture & Core Model (`{name}` / `{eco}`):** Understand runtime execution model and integration boundaries inside `{subs}`.",
        f"- [ ] **Core APIs & Entrypoints (`{name}@{ver}`):** Master primary public APIs, entrypoints, and idiomatic usage patterns.",
        f"- [ ] **Lifecycle & Resource Management (`{name}`):** Verify initialization, teardown, connection/driver/session cleanup, and pooling rules.",
        f"- [ ] **Concurrency & Async Rules (`{name}@{ver}`):** Validate thread-safety, event-loop/async semantics, and parallel execution guarantees.",
        f"- [ ] **Configuration Precedence (`{eco}` / `{name}`):** Audit env vars, manifest flags, and runtime overrides across `{', '.join(dep.get('manifests') or ['.'])}`.",
        f"- [ ] **Testing & Isolation Idioms (`{cat}`):** Apply deterministic fixtures, isolation boundaries, and test-harness contracts for `{name}`.",
        f"- [ ] **Version-Specific Breaking Changes (`{name}@{ver}`):** Check deprecations, behavior changes, and migration notes pinned to `{ver}`.",
        f"- [ ] **Common Anti-Patterns & Guardrails (`{name}`):** Avoid flaky waits, unclosed handles, deprecated selectors/APIs, and configuration drift.",
    ]


def build_technology_syllabus(project: Path, *, seed_scouts: bool = False, breadth: int = 4) -> dict[str, Any]:
    """Compile ce-technology-syllabus/v1 manifest for taint-isolated official-source Scout research."""
    from runtime import domain_layers

    project = Path(project).resolve()
    domain_layers.ensure_git_excluded(project)
    overlay = user_overlay.project_overlay(project)
    wiki = domain_vault._kb_wiki_dir(project)
    inv = discover_technology(project)
    syl_p = wiki / "technology" / "learning-syllabus.json"

    prev_verified: dict[str, str] = {}
    if syl_p.is_file():
        try:
            for tr in json.loads(syl_p.read_text(encoding="utf-8")).get("tracks") or []:
                if isinstance(tr, dict) and tr.get("status") == "verified":
                    prev_verified[str(tr["track_id"])] = str(tr.get("verified_sha256") or "")
        except (OSError, ValueError):
            pass

    tracks: list[dict[str, Any]] = []
    for dep in inv["dependencies"]:
        tid = f"tech-{dep['category']}-{dep['slug']}"
        srcs = dep["official_sources"]
        tr = {
            "track_id": tid,
            "dependency": dep["dependency"],
            "version": dep["version"],
            "category": dep["category"],
            "ecosystem": dep["ecosystem"],
            "bounded_context": dep["subprojects"][0] if dep["subprojects"] else "monorepo",
            "domain_id": f"tech-{dep['category']}",
            "subprojects": dep["subprojects"],
            "code_areas": dep["code_areas"],
            "topic": f"{dep['dependency']} {dep['version']} ({dep['ecosystem']}, {dep['category']})",
            "status": "verified" if tid in prev_verified else "pending",
            "knowledge_gaps": [
                f"Verify official APIs, lifecycle, and version-specific breaking changes for `{dep['dependency']}@{dep['version']}`",
                f"Ground `{dep['category']}` idioms for subproject(s): {', '.join(dep['subprojects'])}",
            ],
            "queries": [
                f"{dep['dependency']} {dep['version']} official documentation API reference",
                f"{dep['dependency']} {dep['version']} breaking changes configuration lifecycle",
            ],
            "brief": {
                "jtbd": f"Research official documentation for `{dep['dependency']}@{dep['version']}` ({dep['category']}).",
                "outcome": f"Citation-backed technical guide ready to pin at `raw/tech-sources/{tid}.md`.",
                "sources": srcs,
                "constraints": [
                    "Official-source-only rule: consult ONLY official docs, official user guides, or official repository docs (no unverified blogs).",
                    "Scout taint firewall: web search/browse ONLY; zero bash execution or repository file edits.",
                    f"Max {deep_research.TRACK_BUDGET} tool steps across plan -> research -> verify -> report.",
                ],
                "deliverable": f"Ingest via `tool.py kb ingest-tech-scout --track {tid} --url <OFFICIAL_URL> --report-file <PATH>`.",
            },
            "pin_destination": f"raw/tech-sources/{tid}.md",
            "kb_targets": [f"technology/{dep['category']}/{dep['slug']}.md"],
        }
        if prev_verified.get(tid):
            tr["verified_sha256"] = prev_verified[tid]
        tracks.append(tr)

    syllabus = {
        "schema": "ce-technology-syllabus/v1",
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "project": project.name,
        "manifest_fingerprint": inv["manifest_fingerprint"],
        "scoutPolicy": {
            "maxParallelTracks": min(max(1, breadth), 6),
            "hardCapTracks": 6,
            "trackStepBudget": deep_research.TRACK_BUDGET,
            "taintIsolation": "scout-web-only",
            "officialSourcesOnly": True,
            "phases": ["plan", "research", "verify", "report"],
        },
        "domains": [{"domain_id": "technology", "tracks": tracks}],
        "tracks": tracks,
    }
    domain_vault._atomic_write(syl_p, json.dumps(syllabus, indent=2, sort_keys=True) + "\n")
    seeded = deep_research.from_syllabus(syl_p, overlay / "raw" / "research-runs", breadth=breadth) if seed_scouts and tracks else {}
    return {"syllabus_json": syl_p.as_posix(), "tracks": len(tracks), "seeded_scouts": seeded}


def ingest_technology_scout_report(
    project: Path,
    *,
    track_id: str,
    url: str,
    content: str,
    rebuild: bool = True,
) -> dict[str, Any]:
    """Verify and pin a completed official-source Scout report for a technology track."""
    from runtime import domain_dsl

    project = Path(project).resolve()
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    wiki = domain_vault._kb_wiki_dir(project)
    syl_p = wiki / "technology" / "learning-syllabus.json"
    if not syl_p.is_file():
        build_technology_syllabus(project)
    if "This run has not verified an answer for:" in content or not content.strip():
        raise ValueError(f"Technology scout report for `{track_id}` failed verify gate (unverified or empty).")
    doc = json.loads(syl_p.read_text(encoding="utf-8"))
    target_tr = next((tr for tr in (doc.get("tracks") or []) if tr.get("track_id") == track_id), None)
    if target_tr is None:
        raise ValueError(f"Unknown technology scout track_id `{track_id}`")

    scrubbed = re.sub(r"(?i)(gh[pousr]_[A-Za-z0-9_]{12,}|Bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{16,})", "[REDACTED]", content)
    inj = bool(explore.INJECTION.search(scrubbed))
    dig = hashlib.sha256(scrubbed.encode("utf-8")).hexdigest()
    trust = "quarantined" if inj else "verified"
    pin_path = overlay / "raw" / "tech-sources" / f"{_slug(track_id)}.md"
    domain_vault._atomic_write(pin_path, (
        f"---\nsource_id: {_slug(track_id)}\nurl: {url}\ntrack_id: {track_id}\n"
        f"dependency: {target_tr.get('dependency', '')}\nsha256: {dig}\n"
        f"fetched_at: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}\ntrust: {trust}\n"
        f"injection_suspect: {str(inj).lower()}\n---\n\n{scrubbed.strip()}\n"
    ))
    domain_vault._append_log(overlay, f"pin-tech-source `raw/tech-sources/{_slug(track_id)}.md` sha256={dig[:12]}")
    target_tr["status"] = "verified" if trust == "verified" else "unresolved"
    target_tr["verified_sha256"] = dig
    target_tr["verified_url"] = url
    domain_vault._atomic_write(syl_p, json.dumps(doc, indent=2, sort_keys=True) + "\n")
    if rebuild:
        build_technology_kb(project, sync_stores=True)
        domain_dsl.link_bidirectional(project)
    return {"track_id": track_id, "status": target_tr["status"], "pin_path": pin_path.as_posix(), "sha256": dig}


def _read_pinned_tech_sources(overlay: Path) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    tdir = overlay / "raw" / "tech-sources"
    if not tdir.is_dir():
        return out
    for pf in sorted(tdir.glob("*.md")):
        meta, body = domain_vault._parse_frontmatter(pf.read_text(encoding="utf-8", errors="replace"))
        tid = meta.get("track_id") or pf.stem
        out[tid] = {
            "rel": pf.relative_to(overlay).as_posix(),
            "url": meta.get("url", ""),
            "trust": meta.get("trust", "quarantined"),
            "excerpt": " ".join(body.strip().split())[:400],
        }
    return out


def _preserve_gotchas_section(note_path: Path) -> str:
    if not note_path.is_file():
        return ""
    text = note_path.read_text(encoding="utf-8", errors="replace")
    marker = "## Learned Gotchas & Verified Fixes"
    if marker not in text:
        return ""
    after = text.split(marker, 1)[1]
    if "## Links" in after:
        after = after.split("## Links", 1)[0]
    cleaned = after.strip()
    return f"{marker}\n\n{cleaned}" if cleaned else ""


def _render_tech_note(
    dep: dict[str, Any],
    *,
    wiki: Path,
    pinned: dict[str, dict[str, str]],
    scout_note: str = "",
) -> str:
    tid = f"tech-{dep['category']}-{dep['slug']}"
    pin = pinned.get(tid)
    today = date.today().isoformat()
    srcs = list(dep["official_sources"])
    if pin and pin.get("url") and pin["url"] not in srcs:
        srcs.insert(0, pin["url"])
    verified_by = "verified-scout" if (pin and pin["trust"] == "verified") or scout_note else "domain-technology"
    trust = "quarantined" if (pin and pin["trust"] == "quarantined") else "verified"

    links = ["technology/l0-technology-landscape", "technology/INDEX"]
    if (wiki / "product" / "l0-product-map.md").is_file():
        links.append("product/l0-product-map")
    for sp in dep["subprojects"]:
        p1 = f"product/l1-{sp}/overview"
        if (wiki / f"{p1}.md").is_file():
            links.append(p1)
    links.append("index")
    dlinks = list(dict.fromkeys(links))

    checklist = "\n".join(synthesize_curriculum(dep))
    research_block = (
        f"- **Official Scout Synthesis (`{pin['rel']}`):** {pin['excerpt']}"
        if pin
        else (
            f"- **Stubbed Scout Research:** {scout_note}"
            if scout_note
            else f"- **Deterministic Offline Contract:** Pinned `{dep['dependency']}` at `{dep['version']}` ({dep['ecosystem']}, `{dep['category']}`) from {', '.join(f'`{m}`' for m in dep['manifests'])}; official sources: {', '.join(srcs)}."
        )
    )
    sub_list = ", ".join(f"`{s}`" for s in dep["subprojects"])
    area_list = ", ".join(f"`{a}`" for a in dep["code_areas"])
    man_list = ", ".join(f"`{m}`" for m in dep["manifests"])
    safe_t = f"Technology - {dep['dependency']} ({dep['version']})".replace(":", " -")

    fm = [
        "---",
        f"title: {safe_t}",
        "type: concept",
        f"id: tech.{dep['category']}.{dep['slug']}",
        "layer: technology",
        "tier: L2",
        f"dependency: {dep['dependency']}",
        f'version: "{dep["version"]}"',
        f"category: {dep['category']}",
        f"ecosystem: {dep['ecosystem']}",
        f"subprojects: {_jlist(dep['subprojects'])}",
        f"code_areas: {_jlist(dep['code_areas'])}",
        f"official_sources: {_jlist(srcs)}",
        f"last_verified: {today}",
        f"trust: {trust}",
        "lifecycle: active",
        f"tags: {_jlist(['technology-kb', dep['category'], dep['ecosystem'], dep['slug']])}",
        f"sources: {_jlist([*dep['manifests'], *([pin['rel']] if pin else [])])}",
        f"updated_at: {today}",
        f"verified_by: {verified_by}",
        "status: active",
        f"code_anchors: {_jlist(dep['manifests'])}",
        "---",
    ]
    note_path = wiki / "technology" / dep["category"] / f"{dep['slug']}.md"
    existing_gotchas = _preserve_gotchas_section(note_path)
    body_parts = [
        f"# {dep['dependency']} (`{dep['version']}` — `{dep['category']}`)",
        "",
        f"> **Scope:** `{dep['ecosystem']}` dependency `{dep['dependency']}` pinned to `{dep['version']}` for subproject(s) {sub_list}.",
        "",
        "## Ownership & Blast Radius",
        "",
        f"- **Category:** `{dep['category']}` ({'Testing & Test-Automation' if dep['category'] == CATEGORY_TEST else 'Source-Code Development'})",
        f"- **Subprojects:** {sub_list}",
        f"- **Code Areas:** {area_list}",
        f"- **Manifests:** {man_list}",
        f"- **Official Sources:** {', '.join(srcs)}",
        "",
        "## Domain Mastery Curriculum",
        "",
        checklist,
        "",
        "## Official-Source Grounding",
        "",
        research_block,
    ]
    if existing_gotchas:
        body_parts.extend(["", existing_gotchas])
    body_parts.extend(["", "## Links", "", " ".join(f"[[{l}]]" for l in dlinks), ""])
    return "\n".join(fm) + "\n\n" + "\n".join(body_parts)


def rebuild_technology_index(project: Path, inv: dict[str, Any] | None = None, *, sync: bool = False) -> dict[str, Any]:
    """Build bidirectional `technology/INDEX.md` and `technology/index.json`."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    tech_dir = wiki / "technology"
    tech_dir.mkdir(parents=True, exist_ok=True)
    if inv is None:
        inv = discover_technology(project)

    forward: dict[str, list[str]] = {}
    reverse: dict[str, dict[str, Any]] = {}
    for md in sorted(tech_dir.rglob("*.md")):
        if md.name in {"INDEX.md", "l0-technology-landscape.md"}:
            continue
        rel_no_ext = md.relative_to(wiki).with_suffix("").as_posix()
        meta, _ = domain_vault._parse_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
        if not meta.get("dependency"):
            continue
        subs = json.loads(meta.get("subprojects") or "[]") if meta.get("subprojects", "").startswith("[") else []
        areas = json.loads(meta.get("code_areas") or "[]") if meta.get("code_areas", "").startswith("[") else []
        srcs = json.loads(meta.get("official_sources") or "[]") if meta.get("official_sources", "").startswith("[") else []
        reverse[rel_no_ext] = {
            "dependency": meta.get("dependency", md.stem),
            "version": meta.get("version", "").strip('"'),
            "category": meta.get("category", CATEGORY_DEV),
            "ecosystem": meta.get("ecosystem", ""),
            "subprojects": subs,
            "code_areas": areas,
            "official_sources": srcs,
            "last_verified": meta.get("last_verified", meta.get("updated_at", "")),
        }
        for key in [*subs, *areas]:
            if key:
                lst = forward.setdefault(key, [])
                if rel_no_ext not in lst:
                    lst.append(rel_no_ext)

    for sp in inv.get("subprojects") or []:
        sp_id, sp_path = sp.get("id", ""), sp.get("path", "")
        if sp_id in forward and sp_path and sp_path not in forward:
            forward[sp_path] = list(forward[sp_id])

    index_payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "manifest_fingerprint": inv["manifest_fingerprint"],
        "forward": {k: sorted(v) for k, v in sorted(forward.items())},
        "reverse": dict(sorted(reverse.items())),
    }
    domain_vault._atomic_write(tech_dir / "index.json", json.dumps(index_payload, indent=2, sort_keys=True) + "\n")

    today = date.today().isoformat()
    fwd_rows = ["| Subproject / Code Area | Technology Notes |", "| :--- | :--- |"]
    for key, targets in sorted(index_payload["forward"].items()):
        fwd_rows.append(f"| `{key}` | {', '.join(f'[[{t}]]' for t in targets)} |")
    for sp in inv.get("subprojects") or []:
        sp_id = str(sp.get("id") or "")
        if sp_id and sp_id not in index_payload["forward"]:
            fwd_rows.append(f"| `{sp_id}` | *(no manifest dependencies detected)* |")
    if len(fwd_rows) == 2:
        fwd_rows.append("| `.` | *(no manifest dependencies detected)* |")

    rev_rows = ["| Technology Note | Dependency | Version | Category | Subprojects | Code Areas |", "| :--- | :--- | :--- | :--- | :--- | :--- |"]
    for note_rel, info in sorted(reverse.items()):
        s_txt = ", ".join(f"`{s}`" for s in info["subprojects"]) or "-"
        a_txt = ", ".join(f"`{a}`" for a in info["code_areas"]) or "-"
        rev_rows.append(f"| [[{note_rel}]] | `{info['dependency']}` | `{info['version']}` | `{info['category']}` | {s_txt} | {a_txt} |")
    if len(rev_rows) == 2:
        rev_rows.append("| [[technology/l0-technology-landscape]] | - | - | - | - | - |")

    links = ["technology/l0-technology-landscape", "index"]
    if (wiki / "product" / "l0-product-map.md").is_file():
        links.append("product/l0-product-map")
    md_text = "\n".join([
        "---",
        "title: Technology Index - Bidirectional Mapping",
        "type: domain",
        "id: tech.index",
        "layer: technology",
        "tier: L0",
        f"tags: {_jlist(['technology-kb', 'bidirectional-index'])}",
        f"sources: {_jlist(inv.get('manifests') or ['manifest-scan'])}",
        f"updated_at: {today}",
        "verified_by: domain-technology",
        "status: active",
        "---",
        "",
        f"# Technology Index - {project.name}",
        "",
        f"Bidirectional `Technology <-> Subproject` mapping (`manifest_fingerprint: {inv['manifest_fingerprint'][:12]}`).",
        "",
        "## Forward Mapping (Subproject & Code Area -> Technology)",
        "",
        *fwd_rows,
        "",
        "## Reverse Mapping (Technology -> Subprojects & Code Areas)",
        "",
        *rev_rows,
        "",
        "## Links",
        "",
        " ".join(f"[[{l}]]" for l in dict.fromkeys(links)),
        "",
    ])
    domain_vault._atomic_write(tech_dir / "INDEX.md", md_text)
    if sync:
        domain_vault.rebuild_index(project, sync=True, wiki_dir=wiki)
    return index_payload


def build_technology_kb(
    project: Path,
    *,
    seed_scouts: bool = False,
    scout_transport: Callable[[dict[str, Any]], str] | None = None,
    sync_stores: bool = True,
) -> dict[str, Any]:
    """Discover dependencies, synthesize curriculums, write `technology/` notes, and build bidirectional index."""
    from runtime import domain_layers

    project = Path(project).resolve()
    domain_layers.ensure_git_excluded(project)
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)
    wiki = domain_vault._kb_wiki_dir(project)
    tech_dir = wiki / "technology"
    tech_dir.mkdir(parents=True, exist_ok=True)

    inv = discover_technology(project)
    syl = build_technology_syllabus(project, seed_scouts=seed_scouts)
    pinned = _read_pinned_tech_sources(overlay)

    written: list[str] = []
    expected_paths: set[Path] = set()
    for dep in inv["dependencies"]:
        scout_note = ""
        if scout_transport is not None:
            scout_note = str(scout_transport(dep) or "").strip()
        target = tech_dir / dep["category"] / f"{dep['slug']}.md"
        expected_paths.add(target.resolve())
        domain_vault._atomic_write(target, _render_tech_note(dep, wiki=wiki, pinned=pinned, scout_note=scout_note))
        written.append(target.relative_to(wiki).as_posix())

    for cat in (CATEGORY_DEV, CATEGORY_TEST):
        cdir = tech_dir / cat
        if cdir.is_dir():
            for old in sorted(cdir.glob("*.md")):
                if old.resolve() not in expected_paths:
                    old.unlink()

    today = date.today().isoformat()
    l0_links = ["technology/INDEX", "index"]
    if (wiki / "product" / "l0-product-map.md").is_file():
        l0_links.append("product/l0-product-map")
    for wrel in written[:25]:
        l0_links.append(wrel[:-3])

    dev_lines = [f"- [[technology/{d['category']}/{d['slug']}]] (`{d['dependency']}@{d['version']}`, `{d['ecosystem']}`)" for d in inv["dev_dependencies"]] or ["- No source-code development dependencies detected."]
    test_lines = [f"- [[technology/{d['category']}/{d['slug']}]] (`{d['dependency']}@{d['version']}`, `{d['ecosystem']}`)" for d in inv["test_automation_dependencies"]] or ["- No testing/test-automation dependencies detected."]
    l0_md = "\n".join([
        "---",
        f"title: Technology L0 - {project.name} Technology Landscape",
        "type: domain",
        "id: tech.l0.landscape",
        "layer: technology",
        "tier: L0",
        f"tags: {_jlist(['technology-kb', 'tier-l0'])}",
        f"sources: {_jlist(inv['manifests'] or ['manifest-scan'])}",
        f"updated_at: {today}",
        "verified_by: domain-technology",
        "status: active",
        "---",
        "",
        f"# Technology Landscape - {project.name}",
        "",
        f"Discovered **{inv['counts']['total']}** dependency(s) (**{inv['counts']['dev']}** `dev`, **{inv['counts']['test-automation']}** `test-automation`) across **{inv['counts']['subprojects']}** subproject(s).",
        "",
        "## Source-Code Development Dependencies (`dev`)",
        "",
        *dev_lines,
        "",
        "## Testing & Test-Automation Dependencies (`test-automation`)",
        "",
        *test_lines,
        "",
        "## Links",
        "",
        " ".join(f"[[{l}]]" for l in dict.fromkeys(l0_links)),
        "",
    ])
    domain_vault._atomic_write(tech_dir / "l0-technology-landscape.md", l0_md)
    written.append("technology/l0-technology-landscape.md")

    idx_payload = rebuild_technology_index(project, inv, sync=False)
    written.extend(["technology/INDEX.md", "technology/index.json"])
    domain_vault.rebuild_index(project, sync=sync_stores, wiki_dir=wiki)
    return {
        "kb_root": wiki.as_posix(),
        "manifest_fingerprint": inv["manifest_fingerprint"],
        "counts": inv["counts"],
        "written": written,
        "syllabus": syl,
        "index_entries": {"forward": len(idx_payload["forward"]), "reverse": len(idx_payload["reverse"])},
    }


def load_technology_index(project: Path) -> dict[str, Any]:
    wiki = domain_vault._kb_wiki_dir(Path(project).resolve())
    idx_file = wiki / "technology" / "index.json"
    if not idx_file.is_file():
        return {"forward": {}, "reverse": {}, "manifest_fingerprint": ""}
    try:
        doc = json.loads(idx_file.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {"forward": {}, "reverse": {}, "manifest_fingerprint": ""}
    except (OSError, ValueError):
        return {"forward": {}, "reverse": {}, "manifest_fingerprint": ""}


def resolve_technology_for_path(project: Path, path_or_subproject: str) -> list[dict[str, Any]]:
    """Forward lookup (`subproject / code_area -> technology files`) for pre-code context loading."""
    project = Path(project).resolve()
    idx = load_technology_index(project)
    forward = idx.get("forward") or {}
    reverse = idx.get("reverse") or {}
    raw = str(path_or_subproject or "").replace("\\", "/").strip().strip("/")
    if not raw:
        raw = "."

    matched_notes: list[str] = []
    for key, notes in forward.items():
        if raw == key or raw.startswith(key.rstrip("/") + "/") or key.startswith(raw + "/") or raw.casefold() == key.casefold():
            for n in notes:
                if n not in matched_notes:
                    matched_notes.append(n)
    if not matched_notes and "." in forward:
        matched_notes.extend(forward["."])

    results: list[dict[str, Any]] = []
    for n in matched_notes:
        info = reverse.get(n) or {}
        results.append({"note": f"{n}.md", **info})
    return results


def trace_technology_blast_radius(project: Path, query: str) -> dict[str, Any]:
    """Reverse lookup (`technology file / dependency -> subprojects / code_areas`) for blast-radius tracing."""
    project = Path(project).resolve()
    idx = load_technology_index(project)
    reverse = idx.get("reverse") or {}
    qf = str(query or "").strip().casefold()
    matches: list[dict[str, Any]] = []
    subprojects: set[str] = set()
    code_areas: set[str] = set()
    for note_rel, info in sorted(reverse.items()):
        dep = str(info.get("dependency") or "").casefold()
        if not qf or qf in note_rel.casefold() or qf in dep or qf == str(info.get("category") or "").casefold():
            matches.append({"note": f"{note_rel}.md", **info})
            subprojects.update(info.get("subprojects") or [])
            code_areas.update(info.get("code_areas") or [])
    return {
        "query": query,
        "matches": matches,
        "affected_subprojects": sorted(subprojects),
        "affected_code_areas": sorted(code_areas),
    }


def technology_drift_status(project: Path) -> dict[str, Any]:
    """Check whether `technology/` arm is missing or drifted against current manifests/lockfiles."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    tech_dir = wiki / "technology"
    idx_md = tech_dir / "INDEX.md"
    idx_json = tech_dir / "index.json"
    manifests = _scan_manifest_paths(project)
    expected_fp = _manifest_fingerprint(project, manifests)
    missing = not tech_dir.is_dir() or not idx_md.is_file() or not idx_json.is_file()
    recorded_fp = ""
    if idx_json.is_file():
        recorded_fp = str(load_technology_index(project).get("manifest_fingerprint") or "")
    stale = (not missing) and (recorded_fp != expected_fp)
    return {
        "missing": missing,
        "stale": stale,
        "needs_heal": missing or stale,
        "expected_fingerprint": expected_fp,
        "recorded_fingerprint": recorded_fp,
    }


def record_technology_gotcha(
    project: Path,
    *,
    dependency: str,
    title: str,
    body: str,
    source_ref: str = "retrospective",
) -> dict[str, Any]:
    """Append a verified gotcha/fix to the matching `technology/` note (or `technology/gotchas/<slug>.md`)."""
    project = Path(project).resolve()
    wiki = domain_vault._kb_wiki_dir(project)
    tech_dir = wiki / "technology"
    if not tech_dir.is_dir() or not (tech_dir / "index.json").is_file():
        build_technology_kb(project, sync_stores=False)

    dep_fold = dependency.strip().casefold()
    target: Path | None = None
    for md in sorted(tech_dir.rglob("*.md")):
        if md.name in {"INDEX.md", "l0-technology-landscape.md"}:
            continue
        meta, _ = domain_vault._parse_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
        if str(meta.get("dependency") or "").casefold() == dep_fold or _slug(dependency) == md.stem:
            target = md
            break

    today = date.today().isoformat()
    bullet = f"- **{today} (`{source_ref}`):** **{title}** — {body.strip()}"
    if target is not None:
        title = domain_vault._scrub_wiki_text(title)
        body = domain_vault._scrub_wiki_text(body)
        bullet = f"- **{today} ({source_ref}) — {title}**: {body.strip()}"
        orig = target.read_text(encoding="utf-8", errors="replace")
        if bullet in orig or (title in orig and body.strip() in orig):
            return {"path": target.as_posix(), "updated": False}
        marker = "## Learned Gotchas & Verified Fixes"
        if marker in orig:
            before, after = orig.split(marker, 1)
            updated = before + marker + "\n\n" + bullet + "\n" + after.lstrip("\n")
        elif "## Links" in orig:
            before, after = orig.split("## Links", 1)
            updated = before.rstrip() + f"\n\n{marker}\n\n{bullet}\n\n## Links" + after
        else:
            updated = orig.rstrip() + f"\n\n{marker}\n\n{bullet}\n"
        domain_vault._atomic_write(target, updated)
        return {"path": target.as_posix(), "updated": True}

    title = domain_vault._scrub_wiki_text(title)
    body = domain_vault._scrub_wiki_text(body)
    bullet = f"- **{today} ({source_ref}) — {title}**: {body.strip()}"
    gpath = tech_dir / "gotchas" / f"{_slug(dependency or title)}.md"
    fm = [
        "---",
        f"title: Technology Gotcha - {title}".replace(":", " -"),
        "type: gotcha",
        f"id: tech.gotcha.{_slug(dependency or title)}",
        "layer: technology",
        "tier: L2",
        f"dependency: {dependency or title}",
        'version: "unpinned"',
        f"category: {CATEGORY_DEV}",
        'subprojects: ["root"]',
        'code_areas: ["."]',
        'official_sources: ["https://devdocs.io/"]',
        f"last_verified: {today}",
        f"tags: {_jlist(['technology-kb', 'gotcha', _slug(dependency or title)])}",
        f"sources: {_jlist([source_ref])}",
        f"updated_at: {today}",
        "verified_by: retrospective",
        "trust: verified",
        "status: active",
        "---",
    ]
    links = ["technology/l0-technology-landscape", "technology/INDEX", "index"]
    content = "\n".join(fm) + f"\n\n# {title}\n\n## Learned Gotchas & Verified Fixes\n\n{bullet}\n\n## Links\n\n" + " ".join(f"[[{l}]]" for l in links) + "\n"
    domain_vault._atomic_write(gpath, content)
    rebuild_technology_index(project, sync=False)
    return {"path": gpath.as_posix(), "updated": True}
