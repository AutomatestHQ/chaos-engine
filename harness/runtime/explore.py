"""Explore: cited Markdown knowledge in the user overlay.
No live model call. Fetched bytes are data. This module does not run a shell.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse
import runtime.user_overlay as user_overlay
from runtime.bitemporal_graph import GraphStore
from runtime.delta_indexer import sync as sync_delta
from runtime.repo_packer import pack as pack_repo
SHINGLE_SIZE = 5
SHINGLE_THRESHOLD = 0.8
PAGE_CAP = 20
FILE_CAP = 40
TOKEN_CAP = 8000
RATE_SECONDS = 1.0
ROOMS = {
    "knowledge/domain": "kb_domain",
    "knowledge/app": "kb_app",
    "knowledge/technical": "kb_technical",
    "skills": "kb_skills",
    "wiki/domain": "kb_domain",
    "wiki/entities": "kb_domain",
    "wiki/concepts": "kb_domain",
    "wiki/decisions": "kb_app",
}
PACK_LINKS = (
    "packs/java",
    "packs/shaft",
    "skills/test-engineering/references/web-e2e-automation.md",
    "skills/test-engineering/references/mobile-testing.md",
    "skills/test-engineering/references/api-integration-testing.md",
)
CONNECTORS = {
    "jira": "mcp:jira",
    "azure-boards": "mcp:azure-boards",
    "azure-devops-repo": "cli:az",
    "confluence": "mcp:confluence",
    "figma": "mcp:figma",
    "git": "cli:gh",
}
INJECTION = re.compile(r"ignore previous instructions|rm\s+-rf", re.IGNORECASE)
MANIFEST_NAMES = {
    "pom.xml",
    "package.json",
    "build.gradle",
    "build.gradle.kts",
    "requirements.txt",
    "pyproject.toml",
    "go.mod",
    "Podfile",
    "Dockerfile",
}
def classify_url(value: str) -> str:
    """One of the twelve source types. Order is most specific first."""
    text = str(value or "").strip()
    lowered = text.casefold()
    path = urlparse(text).path if "://" in text else text
    host = urlparse(text).netloc.casefold() if "://" in text else ""
    if "dev.azure.com" in lowered and "/_git/" in lowered:
        return "azure-devops-repo"
    if "dev.azure.com" in lowered and ("_workitems" in lowered or "/_boards" in lowered):
        return "azure-boards"
    if "jira" in host or "/browse/" in lowered and "jira" in lowered:
        return "jira"
    if "confluence" in lowered or "/wiki/" in lowered:
        return "confluence"
    if "figma.com" in lowered:
        return "figma"
    if lowered.endswith(".graphql") or "graphql" in Path(path).name.casefold():
        return "graphql"
    if "openapi" in lowered or "swagger" in lowered:
        return "openapi"
    if any(lowered.endswith(suffix) for suffix in (".pdf", ".docx", ".md")):
        return "document"
    if host.startswith("staging.") or ".test." in host or host.startswith("localhost") or "test-env" in lowered:
        return "test-env"
    if "github.com" in host or "gitlab.com" in host or lowered.startswith("git@"):
        return "git"
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return "web"
    return "other"
def connector_name(kind: str) -> str:
    return CONNECTORS.get(kind, "none")
def _manifest_path(project: Path) -> Path:
    return user_overlay.project_overlay(project) / "sources" / "manifest.yaml"
def _yaml_quote(value: str) -> str:
    return json.dumps(str(value))
def add_sources(project: Path, items: list[dict], *, transport: Callable | None = None) -> dict:
    """Write ``sources/manifest.yaml``. A private source with no transport is needs-auth."""
    project = Path(project)
    user_overlay.ensure_skeleton(user_overlay.project_overlay(project))
    entries = []
    for index, item in enumerate(items, start=1):
        url = str(item.get("url") or item.get("path") or "")
        kind = str(item.get("type") or classify_url(url))
        private = bool(item.get("private"))
        auth = connector_name(kind) if private else "none"
        status = "ready"
        if private and transport is None:
            status = "needs-auth"
        elif transport is not None and private:
            fetched = transport(kind, url)
            if not isinstance(fetched, dict) or fetched.get("status") == "needs-auth":
                status = "needs-auth"
        entries.append(
            {
                "id": str(item.get("id") or f"src-{index}"),
                "type": kind,
                "url": url,
                "auth": auth if status != "needs-auth" else auth,
                "scope": str(item.get("scope") or "project"),
                "pinned": str(item.get("pinned") or "unpinned"),
                "visibility": str(item.get("visibility") or "internal"),
                "status": status,
                "connector": auth if status == "needs-auth" else auth,
            }
        )
    lines = ["schema: 1", "sources:"]
    for entry in entries:
        lines.append(f"  - id: {_yaml_quote(entry['id'])}")
        for key in ("type", "url", "auth", "scope", "pinned", "visibility", "status", "connector"):
            lines.append(f"    {key}: {_yaml_quote(entry[key])}")
    path = _manifest_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"path": path.as_posix(), "sources": entries}
def secret_hits(text: str) -> list[str]:
    """Value and entropy scan. An OpenAPI password field or Bearer scheme is not a hit."""
    from runtime.secret_guard import findings
    data = text.encode("utf-8")
    found = findings("openapi.json", data, set(), [])
    return [item for item in found if item != "generated report or secret file"]
def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
def _pom_items(text: str, evidence: str) -> list[dict]:
    found = []
    for artifact, version in re.findall(
        r"<artifactId>([^<]+)</artifactId>\s*<version>([^<]+)</version>",
        text,
    ):
        found.append({"name": artifact.strip(), "version": version.strip(), "evidence": evidence})
    if "<artifactId>testng</artifactId>" in text and not any(item["name"] == "testng" for item in found):
        found.append({"name": "testng", "version": "", "evidence": evidence})
    return found
def _package_items(text: str, evidence: str) -> list[dict]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        return []
    found = []
    for section in ("dependencies", "devDependencies"):
        block = document.get(section) or {}
        if isinstance(block, dict):
            for name, version in block.items():
                found.append({"name": str(name), "version": str(version).lstrip("^~"), "evidence": evidence})
    return found
def _requirements(text: str, evidence: str) -> list[dict]:
    found = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)\s*([=<>!~]=+\s*\S+)?", line)
        if match:
            found.append(
                {
                    "name": match.group(1),
                    "version": (match.group(2) or "").replace("==", "").strip(),
                    "evidence": evidence,
                }
            )
    return found
def _pyproject(text: str, evidence: str) -> list[dict]:
    found = []
    for name, version in re.findall(r'([A-Za-z0-9_.-]+)\s*(?:==|>=)\s*([0-9][^"\s]*)', text):
        found.append({"name": name, "version": version, "evidence": evidence})
    return found
def inventory(repo: Path, *, file_cap: int = FILE_CAP) -> list[dict]:
    """Languages, frameworks, and tools with version and evidence. Manifests first."""
    repo = Path(repo)
    files = [path for path in repo.rglob("*") if path.is_file() and not path.is_symlink()]
    files.sort(key=lambda path: (0 if path.name in MANIFEST_NAMES or path.name.endswith((".yml", ".yaml")) else 1, path.as_posix()))
    files = files[:file_cap]
    found: list[dict] = []
    for path in files:
        relative = path.relative_to(repo).as_posix()
        text = _read(path)
        if path.name == "pom.xml":
            found.extend(_pom_items(text, relative))
        elif path.name == "package.json":
            found.extend(_package_items(text, relative))
        elif path.name == "requirements.txt":
            found.extend(_requirements(text, relative))
        elif path.name == "pyproject.toml":
            found.extend(_pyproject(text, relative))
        elif path.name in {"build.gradle", "build.gradle.kts"}:
            for name, version in re.findall(r"['\"]([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+):([^'\"]+)['\"]", text):
                found.append({"name": name, "version": version, "evidence": relative})
        elif path.name == "go.mod":
            module = re.search(r"^module\s+(\S+)", text, re.M)
            if module:
                found.append({"name": module.group(1), "version": "", "evidence": relative})
        elif path.name == "Dockerfile":
            image = re.search(r"^FROM\s+(\S+)", text, re.M)
            if image:
                found.append({"name": image.group(1).split(":")[0], "version": image.group(1).split(":")[-1], "evidence": relative})
        elif path.name in {".github", "ci.yml"} or relative.startswith(".github/workflows/"):
            found.append({"name": "github-actions", "version": "", "evidence": relative})
    unique: dict[tuple[str, str], dict] = {}
    for item in found:
        unique[(item["name"], item["evidence"])] = item
    return list(unique.values())
def score_inventory(found: list[dict], labelled: list[dict]) -> dict[str, float]:
    expected = {(item["name"], item.get("evidence", "")) for item in labelled}
    got = {(item["name"], item.get("evidence", "")) for item in found}
    if not expected:
        return {"recall": 1.0, "precision": 1.0}
    recall = len(expected & got) / len(expected)
    precision = len(expected & got) / len(got) if got else 0.0
    return {"recall": recall, "precision": precision}
def valid_skill_frontmatter(text: str) -> bool:
    if not text.startswith("---\n"):
        return False
    end = text.find("\n---", 4)
    if end < 0:
        return False
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip('"')
    return bool(fields.get("name") and fields.get("description"))
def citation_errors(text: str) -> list[str]:
    errors = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.startswith("- ") or line.startswith("- Link "):
            continue
        if re.search(r"https?://\S+", line) or re.search(r"\S+:\d+", line):
            continue
        errors.append(f"line {number} has no citation")
    return errors
def draft_practice_skill(project: Path, name: str, *, rules: list[str]) -> Path:
    """Draft under ``skills/_drafts``. Not routed until promote."""
    root = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(root)
    path = root / "skills" / "_drafts" / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    links = "\n".join(f"- Link [{item}]({item}) only. Do not copy the pack." for item in PACK_LINKS)
    body = "\n".join(f"- {rule}" if rule.startswith("http") or ": " in rule else f"- {rule}" for rule in rules)
    text = (
        f"---\nname: {name}\ndescription: Use when working in this repo with {name}. "
        f"Draft until explore promote.\n---\n\n# {name}\n\n{body}\n\n{links}\n"
    )
    path.write_text(text, encoding="utf-8")
    return path
def route_names(project: Path) -> list[str]:
    pointer = Path(project) / user_overlay.POINTER_NAME
    if not pointer.is_file():
        return []
    names = []
    for line in pointer.read_text(encoding="utf-8").splitlines():
        if line.startswith("skill:"):
            names.append(Path(line.split(":", 1)[1].strip()).parent.name)
    return names
def promote(project: Path, name: str, *, verified_by: str, verified_at: str | None = None) -> Path:
    root = user_overlay.project_overlay(project)
    draft = root / "skills" / "_drafts" / name / "SKILL.md"
    if not draft.is_file():
        raise FileNotFoundError(name)
    stamp = verified_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = draft.read_text(encoding="utf-8")
    extra = f"verifiedBy: {verified_by}\nverifiedAt: {stamp}\n"
    if text.startswith("---\n"):
        text = text.replace("---\n", "---\n" + extra, 1)
    else:
        text = f"---\n{extra}---\n{text}"
    dest = root / "skills" / name / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    user_overlay.write_pointer(project)
    return dest
def infer_industry(text: str, *, override: str = "") -> dict:
    if override:
        return {"industry": override, "confidence": 1.0, "override": True}
    scores = {
        "telecom": len(re.findall(r"\b(sim|subscriber|tariff|msc|roaming)\b", text, re.I)),
        "banking": len(re.findall(r"\b(iban|ledger|kyc|swift|deposit)\b", text, re.I)),
        "insurance": len(re.findall(r"\b(premium|policyholder|claim|ifrs|underwriting)\b", text, re.I)),
    }
    industry = max(scores, key=scores.get)
    total = sum(scores.values()) or 1
    return {"industry": industry, "confidence": scores[industry] / total, "override": False}
def glossary_missing_sources(text: str) -> list[str]:
    missing = []
    for line in text.splitlines():
        if not line.startswith("- "):
            continue
        if "source:" not in line.casefold() and "http" not in line:
            missing.append(line)
    return missing
def consult(kb: str, questions: list[str]) -> list[dict]:
    """Answer from fixture lines that already carry a source. No model."""
    rows = []
    lines = [line for line in kb.splitlines() if line.startswith("- ") and ("http" in line or "source:" in line.casefold())]
    for question in questions:
        tokens = [token for token in re.findall(r"[A-Za-z0-9]{3,}", question.casefold())]
        chosen = ""
        for line in lines:
            if any(token in line.casefold() for token in tokens):
                chosen = line
                break
        rows.append({"question": question, "answer": chosen or "no cited fact", "cited": bool(chosen)})
    return rows
def rubric_score(rows: list[dict]) -> int:
    return sum(1 for row in rows if row.get("cited"))
def fact_block(fields: dict, body: str) -> str:
    required = ("source_id", "locator", "retrieved_at", "pinned", "trust", "visibility")
    lines = ["---"]
    for key in required:
        lines.append(f"{key}: {fields.get(key, '')}")
    for key, value in fields.items():
        if key not in required:
            lines.append(f"{key}: {value}")
    lines.append("---")
    lines.append(body.rstrip())
    return "\n".join(lines) + "\n"
def lint(project: Path) -> list[str]:
    """Fail when a fact lacks source_id or locator, or a document is missing from INDEX.md."""
    root = user_overlay.project_overlay(project)
    knowledge = root / "knowledge"
    errors: list[str] = []
    index_path = knowledge / "INDEX.md"
    index_text = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
    if not knowledge.is_dir():
        return ["knowledge missing"]
    for path in sorted(knowledge.rglob("*.md")):
        if path.name == "INDEX.md":
            continue
        relative = path.relative_to(root).as_posix()
        if relative not in index_text and path.name not in index_text:
            errors.append(f"missing from INDEX.md: {relative}")
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            continue
        for block in re.findall(r"^---\n(.*?)\n---", text, re.S | re.M):
            if "source_id:" not in block or "locator:" not in block:
                errors.append(f"fact missing source_id or locator: {relative}")
            if re.search(r"(?m)^source_id:\s*$", block) or re.search(r"(?m)^locator:\s*$", block):
                errors.append(f"fact missing source_id or locator: {relative}")
    spec = root / "sources" / "openapi.json"
    if spec.is_file() and not spec.is_symlink():
        try:
            document = json.loads(spec.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            document = None
        if isinstance(document, dict) and verify_endpoints(project, document) != "verified":
            errors.append("openapi endpoints were not re-derived")
    return errors
def openapi_operations(document: dict) -> list[dict]:
    operations = []
    for path, item in (document.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method, operation in item.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                continue
            if not isinstance(operation, dict):
                continue
            operations.append(
                {
                    "method": method.lower(),
                    "path": path,
                    "operationId": str(operation.get("operationId") or f"{method}_{path}"),
                    "summary": str(operation.get("summary") or ""),
                }
            )
    return operations
def _endpoint_prose(operation: dict) -> str:
    return (
        f"{operation['method'].upper()} {operation['path']} "
        f"operationId {operation['operationId']} summary {operation.get('summary', '')}"
    )
def write_endpoints(project: Path, document: dict, *, source_id: str, pinned: str) -> list[Path]:
    root = user_overlay.project_overlay(project) / "knowledge" / "app" / "endpoints"
    root.mkdir(parents=True, exist_ok=True)
    written = []
    source_hash = hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()
    for operation in openapi_operations(document):
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", operation["operationId"]).strip("-") + ".md"
        body = fact_block(
            {
                "source_id": source_id,
                "locator": f"{operation['method']} {operation['path']}",
                "retrieved_at": "excluded-from-compare",
                "pinned": pinned,
                "trust": "verified",
                "visibility": "internal",
                "source_hash": source_hash,
            },
            _endpoint_prose(operation),
        )
        path = root / name
        path.write_text(body, encoding="utf-8")
        written.append(path)
    _touch_index(project)
    return written
def verify_endpoints(project: Path, document: dict) -> str:
    """Re-derive endpoint prose from the OpenAPI document. Verified only on a match."""
    root = user_overlay.project_overlay(project) / "knowledge" / "app" / "endpoints"
    operations = openapi_operations(document)
    if not operations:
        return "quarantined"
    bad = False
    for operation in operations:
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", operation["operationId"]).strip("-") + ".md"
        path = root / name
        if not path.is_file() or path.is_symlink():
            bad = True
            continue
        text = path.read_text(encoding="utf-8")
        prose = text.split("---", 2)[-1].strip()
        if prose != _endpoint_prose(operation).strip():
            stamped = re.sub(r"(?m)^trust:\s*\S+", "trust: quarantined", text, count=1)
            if stamped != text:
                path.write_text(stamped, encoding="utf-8")
            bad = True
    return "quarantined" if bad else "verified"
def _touch_index(project: Path) -> None:
    root = user_overlay.project_overlay(project)
    knowledge = root / "knowledge"
    lines = ["# Usage index", ""]
    for path in sorted(knowledge.rglob("*.md")):
        if path.name == "INDEX.md":
            continue
        relative = path.relative_to(root).as_posix()
        lines.append(f"- {relative}: purpose reference; when the task needs this document; visibility internal")
    _write_if_changed(knowledge / "INDEX.md", "\n".join(lines) + "\n")
def store_untrusted(project: Path, *, source_id: str, locator: str, body: str, kind: str = "web") -> Path:
    suspect = bool(INJECTION.search(body))
    fields = {
        "source_id": source_id,
        "locator": locator,
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pinned": "unpinned",
        "trust": "quarantined",
        "visibility": "internal",
        "injection-suspect": "true" if suspect else "false",
        "origin": kind,
    }
    relative = "knowledge/app/screens/captured.md" if kind == "web" else "knowledge/app/notes/captured.md"
    path = user_overlay.project_overlay(project) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(fact_block(fields, body), encoding="utf-8")
    _touch_index(project)
    return path
def shell_executes_fetched() -> bool:
    """Fetched content is stored. It is never passed to a shell."""
    return False
def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]{3,}", text.casefold())
def _shingles(text: str) -> set[tuple[str, ...]]:
    words = _tokens(text)
    if len(words) < SHINGLE_SIZE:
        return {tuple(words)} if words else set()
    return {tuple(words[index : index + SHINGLE_SIZE]) for index in range(len(words) - SHINGLE_SIZE + 1)}
def near_duplicates(documents: dict[str, str], *, threshold: float = SHINGLE_THRESHOLD) -> list[tuple[str, str, float]]:
    """Stdlib word shingles. Jaccard at or above ``threshold`` (default 0.8) is a duplicate."""
    keys = sorted(documents)
    hits = []
    for left_index, left in enumerate(keys):
        left_set = _shingles(documents[left])
        for right in keys[left_index + 1 :]:
            right_set = _shingles(documents[right])
            union = left_set | right_set
            score = (len(left_set & right_set) / len(union)) if union else 0.0
            if score >= threshold:
                hits.append((left, right, score))
    return hits
def _write_if_changed(path: Path, text: str) -> int:
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))
def sync_openapi(project: Path, document: dict, *, source_id: str = "openapi") -> dict:
    """Rewrite only endpoint documents whose bytes changed. A second identical run writes zero bytes."""
    root = user_overlay.project_overlay(project) / "knowledge" / "app" / "endpoints"
    root.mkdir(parents=True, exist_ok=True)
    written = 0
    changed = []
    names = set()
    for operation in openapi_operations(document):
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", operation["operationId"]).strip("-") + ".md"
        names.add(name)
        source_hash = hashlib.sha256(
            json.dumps(operation, sort_keys=True).encode()
        ).hexdigest()
        text = fact_block(
            {
                "source_id": source_id,
                "locator": f"{operation['method']} {operation['path']}",
                "retrieved_at": "pinned",
                "pinned": source_hash,
                "trust": "verified",
                "visibility": "internal",
                "source_hash": source_hash,
            },
            _endpoint_prose(operation),
        )
        count = _write_if_changed(root / name, text)
        written += count
        if count:
            changed.append(name)
    removed = []
    for path in root.glob("*.md"):
        if path.name not in names:
            path.unlink()
            removed.append(path.name)
            written += 1
    spec = user_overlay.project_overlay(project) / "sources" / "openapi.json"
    written += _write_if_changed(spec, json.dumps(document, sort_keys=True) + "\n")
    if verify_endpoints(project, document) != "verified":
        written += 1
    _touch_index(project)
    reindex(project)
    stale = stale_facts(project)
    return {"bytes_written": written, "added": changed, "changed": changed, "stale": stale, "removed": removed}
def stale_facts(project: Path, *, now: datetime | None = None) -> list[str]:
    limit = user_overlay.max_age_days(project)
    moment = now or datetime.now(timezone.utc)
    stale = []
    knowledge = user_overlay.project_overlay(project) / "knowledge"
    if not knowledge.is_dir():
        return stale
    for path in knowledge.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"(?m)^retrieved_at:\s*(\d{4}-\d{2}-\d{2})", text)
        if not match:
            continue
        try:
            stamped = datetime.strptime(match.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if (moment - stamped).days > limit:
            stale.append(path.relative_to(user_overlay.project_overlay(project)).as_posix())
    return stale
def reindex(project: Path) -> dict:
    """Local index of knowledge and skill paths. Rooms match the four layers."""
    project = Path(project)
    root = user_overlay.project_overlay(project)
    documents = []
    for folder, room in ROOMS.items():
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            if "_drafts" in path.parts or (folder.startswith("wiki/") and path.name == "log.md"):
                continue
            documents.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "room": room,
                    "text": path.read_text(encoding="utf-8"),
                }
            )
    stamp = {
        "sha256": hashlib.sha256(
            "".join(item["path"] + item["text"] for item in documents).encode()
        ).hexdigest(),
        "rooms": sorted({item["room"] for item in documents} | set(ROOMS.values())),
        "count": len(documents),
    }
    state = project / ".chaos-engine-state"
    state.mkdir(parents=True, exist_ok=True)
    knowledge = root / "knowledge"
    digest = hashlib.sha256()
    if knowledge.is_dir():
        for path in sorted(knowledge.rglob("*")):
            if path.is_file() and not path.is_symlink():
                digest.update(path.relative_to(knowledge).as_posix().encode())
                digest.update(path.read_bytes())
    payload = {"sha256": digest.hexdigest(), "rooms": stamp["rooms"], "count": stamp["count"]}
    _write_if_changed(state / "overlay-index.json", json.dumps(payload, sort_keys=True) + "\n")
    return payload
def rank_documents(query: str, documents: dict[str, str], *, limit: int = 3) -> list[str]:
    needed = Counter(_tokens(query))
    scored = []
    for path, text in documents.items():
        have = Counter(_tokens(text))
        score = sum(min(have[token], count) for token, count in needed.items())
        scored.append((score, path))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [path for score, path in scored if score > 0][:limit]
def load_kb(root: Path) -> dict[str, str]:
    documents = {}
    base = Path(root)
    anchor = base if (base / "knowledge").is_dir() else base
    folder = base / "knowledge" if (base / "knowledge").is_dir() else base
    for path in sorted(folder.rglob("*.md")):
        if path.name == "INDEX.md":
            continue
        documents[path.relative_to(anchor).as_posix()] = path.read_text(encoding="utf-8")
    return documents
def retrieve_overlay(project: Path, query: str, *, limit: int = 3, index_stale: bool = False) -> dict:
    root = user_overlay.project_overlay(project)
    documents = {}
    knowledge = root / "knowledge"
    if knowledge.is_dir():
        for path in sorted(knowledge.rglob("*.md")):
            documents[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    for tier in ("wiki", "instructions", "skills"):
        base = root / tier
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            if tier == "wiki" and path.name in {"log.md"}:
                continue
            documents.setdefault(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
    org_items = _org_lesson_items(project)
    if not documents and not org_items:
        return {"hits": [], "miss": "empty-scope"}
    if index_stale or user_overlay.index_state(project) == "stale":
        ranked = rank_documents(query, documents, limit=limit)
        if not ranked and not org_items:
            return {"hits": [], "miss": "stale-index"}
        if not ranked and not _rank_org(query, org_items, limit=limit):
            return {"hits": [], "miss": "stale-index"}
    ranked = rank_documents(query, documents, limit=max(limit, len(documents)))
    hits = []
    for path in ranked:
        text = documents[path]
        trust = "quarantined" if re.search(r"(?m)^trust:\s*quarantined\b", text) else "verified"
        excerpt = text
        if trust == "quarantined":
            excerpt = "[quarantined] " + text.split("---", 2)[-1].strip()[:240]
        hits.append({"path": path, "trust": trust, "excerpt": excerpt, "origin": "user"})
    org_ranked = _rank_org(query, org_items, limit=max(limit, len(org_items)))
    org_hits = [_org_hit(item) for item in org_ranked]
    enforce_first = _allow_enforce(project)
    enforce = [h for h in org_hits if h.get("enforcement") == "org"] if enforce_first else []
    rest_org = [h for h in org_hits if h not in enforce]
    ordered = [*enforce, *hits, *rest_org] if enforce_first else [*hits, *org_hits]
    ordered = ordered[:limit] if limit else ordered
    miss = "" if ordered else "miss"
    return {"hits": ordered, "miss": miss}
def _org_lesson_items(project: Path) -> list[dict]:
    try:
        from runtime.org_lessons_parts.retrieval import load_org_lessons
        return load_org_lessons(Path(project))
    except Exception:  # noqa: BLE001 - retrieval must never fail on hub problems
        return []
def _allow_enforce(project: Path) -> bool:
    try:
        from runtime.org_lessons_parts.retrieval import allow_enforce
        return allow_enforce(Path(project))
    except Exception:  # noqa: BLE001
        return False
def _rank_org(query: str, items: list[dict], *, limit: int = 3) -> list[dict]:
    if not items:
        return []
    documents = {str(item["id"]): str(item.get("text") or "") for item in items}
    ranked = rank_documents(query, documents, limit=limit)
    by_id = {str(item["id"]): item for item in items}
    return [by_id[key] for key in ranked]
def _org_hit(item: dict) -> dict:
    return {
        "path": item.get("path"),
        "trust": "verified",
        "excerpt": str(item.get("rule") or item.get("text") or "")[:240],
        "origin": "org-hub",
        "packVersion": item.get("packVersion") or "",
        "id": item.get("id"),
        "enforcement": item.get("enforcement") or "advisory",
        "conflict": bool(item.get("conflict")),
        "conflictsWith": item.get("conflictsWith") or [],
        "deprecated": bool(item.get("deprecated")),
        "supersedes": item.get("supersedes") or [],
        "hub": item.get("hub"),
    }
def local_graphify_adapter(documents: dict[str, str], query: str) -> list[str]:
    return rank_documents(query, documents)
def local_mempalace_adapter(documents: dict[str, str], query: str) -> dict[str, list[str]]:
    rooms: dict[str, dict[str, str]] = {room: {} for room in ROOMS.values()}
    for path, text in documents.items():
        room = "kb_app"
        for prefix, name in ROOMS.items():
            if path.startswith(prefix) or prefix.split("/", 1)[-1] in path:
                room = name
                break
        rooms[room][path] = text
    return {room: rank_documents(query, docs) for room, docs in rooms.items()}
def export_public(project: Path) -> tuple[int, str]:
    """Public documents only. Refuse on a client-name, privacy, or secret hit."""
    from runtime.client_name_scrub import findings_in_text, load_denylist
    from runtime.mempalace_privacy import patterns
    from runtime.secret_guard import findings
    project = Path(project)
    root = user_overlay.project_overlay(project)
    chunks = []
    for path in sorted((root / "knowledge").rglob("*.md")) if (root / "knowledge").is_dir() else []:
        text = path.read_text(encoding="utf-8")
        if re.search(r"(?m)^visibility:\s*internal\b", text) or "visibility internal" in text:
            continue
        if re.search(r"(?m)^visibility:\s*public\b", text) or "visibility public" in text:
            chunks.append(text)
    body = "\n".join(chunks)
    if any(marker in body for marker in ("visibility: internal",)):
        return 1, "internal document leaked"
    denylist = load_denylist(project)
    if findings_in_text(body, denylist, surface="explore export"):
        return 1, "client-name scrub refused export"
    for name, pattern in patterns(project).items():
        if pattern.search(body):
            return 1, f"mempalace privacy refused export ({name})"
    if findings("export.md", body.encode("utf-8"), set(), []):
        return 1, "secret scan refused export"
    out = root / "sources" / "export-public.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    return 0, body
class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = False
        self.title = ""
        self._in_title = False
        self.fields: list[str] = []
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip = True
        if tag == "title":
            self._in_title = True
        if tag in {"input", "textarea", "select"}:
            names = dict(attrs)
            self.fields.append(str(names.get("name") or names.get("aria-label") or tag))
    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self._skip = False
        if tag == "title":
            self._in_title = False
    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title += data.strip()
        text = data.strip()
        if text:
            self.parts.append(text)
class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        return None
def _open_without_redirects():
    """GET does not follow a redirect, so a 302 cannot leave the start origin."""
    return urllib.request.build_opener(_RefuseRedirect).open
def crawl(
    start: str,
    project: Path,
    *,
    page_cap: int = PAGE_CAP,
    rate_seconds: float = 0.0,
    opener: Callable | None = None,
) -> dict:
    """Read-only same-origin crawl. Honours robots.txt. Never sends POST."""
    project = Path(project)
    log: list[dict] = []
    origin = urlparse(start)
    disallowed: set[str] = set()
    robots_url = f"{origin.scheme}://{origin.netloc}/robots.txt"
    fetch = opener or _open_without_redirects()
    def _get(url: str) -> bytes:
        request = urllib.request.Request(url, method="GET")
        log.append({"method": "GET", "url": url})
        with fetch(request, timeout=5) as response:
            return response.read()
    try:
        robots = _get(robots_url).decode("utf-8", "replace")
        for line in robots.splitlines():
            if line.lower().startswith("disallow:"):
                disallowed.add(line.split(":", 1)[1].strip())
    except (OSError, urllib.error.URLError, TimeoutError):
        robots = ""
    queue = [start]
    seen: set[str] = set()
    pages = 0
    while queue and pages < page_cap:
        url = queue.pop(0)
        parsed = urlparse(url)
        if parsed.netloc != origin.netloc:
            continue
        if any(parsed.path.startswith(rule) for rule in disallowed if rule):
            log.append({"method": "SKIP", "url": url, "reason": "robots"})
            continue
        if url in seen:
            continue
        seen.add(url)
        if rate_seconds:
            time.sleep(rate_seconds)
        try:
            raw = _get(url)
        except (OSError, urllib.error.URLError, TimeoutError):
            continue
        pages += 1
        parser = _TextExtractor()
        parser.feed(raw.decode("utf-8", "replace"))
        store_untrusted(
            project,
            source_id="web",
            locator=url,
            body="\n".join([parser.title, *parser.parts, "fields: " + ",".join(parser.fields)]),
            kind="web",
        )
        for match in re.findall(r'href=["\']([^"\']+)["\']', raw.decode("utf-8", "replace")):
            joined = urljoin(url, match)
            if urlparse(joined).netloc == origin.netloc:
                queue.append(joined.split("#", 1)[0])
    return {"log": log, "pages": pages}
def checkpoint_source(project: Path, source_id: str) -> None:
    """Same ledger ``tool.py checkpoint`` writes, one step per finished source."""
    import runtime.task_ledger as task_ledger
    task_ledger.record("explore", f"source:{source_id}", workdir=str(Path(project).resolve()), next_action="resume")
def completed_sources() -> set[str]:
    import runtime.task_ledger as task_ledger
    done = set()
    for row in task_ledger.entries("explore"):
        step = str(row.get("step") or "")
        if step.startswith("source:"):
            done.add(step.split(":", 1)[1])
    return done
def run_sources(project: Path, sources: list[dict], *, fetch: Callable, stop_after: int | None = None) -> dict:
    """Fetch each source once. Resume skips a source already checkpointed."""
    log = []
    done = completed_sources()
    ran = 0
    outputs = {}
    for source in sources:
        source_id = str(source["id"])
        if source_id in done:
            continue
        if stop_after is not None and ran >= stop_after:
            break
        payload = fetch(source)
        log.append({"id": source_id, "method": "GET"})
        body = payload if isinstance(payload, str) else json.dumps(payload, sort_keys=True)
        comparable = re.sub(r"retrieved_at[^\n]*", "retrieved_at:", body)
        outputs[source_id] = comparable
        checkpoint_source(project, source_id)
        ran += 1
    return {"log": log, "outputs": outputs}
def with_summary(text: str, language: str, translator: Callable[[str], str] | None = None) -> dict:
    """Keep the original. Without a translator the English line repeats it."""
    if translator is None:
        return {"text": text, "summary": text, "summary_lang": language}
    return {"text": text, "summary": translator(text), "summary_lang": "en"}
def evaluate(tasks: list[dict]) -> dict:
    """Sum the scores recorded on each task. No model call.
    A task without ``with`` and ``without`` score objects adds nothing, so it
    cannot produce a promotion.
    """
    metrics = ("linter_findings", "tests_passing", "rubric_score", "tokens")
    arms = {
        name: {metric: 0 for metric in metrics} | {"tasks": [task.get("id") for task in tasks]}
        for name in ("without", "with")
    }
    for task in tasks:
        for name in ("without", "with"):
            scores = task.get(name)
            if not isinstance(scores, dict):
                continue
            for metric in metrics:
                arms[name][metric] += int(scores.get(metric, 0))
    better = []
    worse = []
    for metric in ("linter_findings", "tests_passing", "rubric_score", "tokens"):
        left = arms["without"][metric]
        right = arms["with"][metric]
        improved = right < left if metric in {"linter_findings", "tokens"} else right > left
        regressed = right > left if metric in {"linter_findings", "tokens"} else right < left
        if improved:
            better.append(metric)
        if regressed:
            worse.append(metric)
    return {
        "arms": arms,
        "better": better,
        "worse": worse,
        "promote": not worse and bool(better),
    }
def write_promotion(project: Path, report: dict) -> Path:
    path = Path(project) / "evals" / "explore" / "promotion.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"promote": report["promote"], "better": report["better"], "worse": report["worse"]}, indent=2) + "\n", encoding="utf-8")
    return path
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tool.py explore")
    parser.add_argument("command", choices=("add", "lint", "sync", "export", "promote", "crawl", "inventory", "eval", "census", "repomap", "pack", "sync-delta"))
    parser.add_argument("--budget-tokens", type=int, default=8000)
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--project", default=".")
    parser.add_argument("--public", action="store_true")
    parser.add_argument("--verified-by", default="owner")
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--scip", default="")
    args = parser.parse_args(argv)
    project = Path(args.project)
    if args.command == "census":
        from runtime.scip_ingestor import census, run_pyrefly_scip
        report = census(project)
        if args.scip:
            report["scip_run"] = run_pyrefly_scip(project, Path(args.scip))
        try:
            ov = user_overlay.project_overlay(project)
            ov.mkdir(parents=True, exist_ok=True)
            (ov / "codegraph.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError:
            pass
        print(json.dumps(report, sort_keys=True))
        return 0
    user_overlay.ensure_skeleton(user_overlay.project_overlay(project))
    if args.command == "add":
        items = [{"url": item, "private": args.private} for item in args.rest]
        print(json.dumps(add_sources(project, items), sort_keys=True))
        return 0
    if args.command == "lint":
        errors = lint(project)
        if errors:
            print("\n".join(errors))
            return 1
        print("explore lint: ok")
        return 0
    if args.command == "export":
        if not args.public:
            print("pass --public", file=__import__("sys").stderr)
            return 2
        code, text = export_public(project)
        print(text)
        return code
    if args.command == "promote":
        if not args.rest:
            return 2
        promote(project, args.rest[0], verified_by=args.verified_by)
        print(f"promoted {args.rest[0]}")
        return 0
    if args.command == "inventory":
        target = Path(args.rest[0]) if args.rest else project
        print(json.dumps(inventory(target), sort_keys=True))
        return 0
    if args.command == "sync":
        if not args.rest:
            return 2
        document = json.loads(Path(args.rest[0]).read_text(encoding="utf-8"))
        print(json.dumps(sync_openapi(project, document), sort_keys=True))
        return 0
    if args.command == "crawl":
        if not args.rest:
            return 2
        print(json.dumps(crawl(args.rest[0], project), sort_keys=True))
        return 0
    if args.command == "repomap":
        from runtime.repomap import render_map
        print(render_map(project))
        return 0
    if args.command == "pack":
        print(json.dumps(pack_repo(project, args.budget_tokens), sort_keys=True))
        return 0
    if args.command == "sync-delta":
        store = GraphStore(user_overlay.project_overlay(project) / "delta-graph.db")
        print(json.dumps(sync_delta(project, store), sort_keys=True))
        return 0
    if args.command == "eval":
        task_path = project / "evals" / "explore" / "tasks.json"
        if not task_path.is_file():
            task_path = Path(__file__).resolve().parents[2] / "evals" / "explore" / "tasks.json"
        tasks = json.loads(task_path.read_text(encoding="utf-8")) if task_path.is_file() else []
        report = evaluate(tasks)
        write_promotion(project, report)
        print(json.dumps(report, sort_keys=True))
        return 0
    return 2
if __name__ == "__main__":
    raise SystemExit(main())
