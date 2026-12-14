#!/usr/bin/env python3
"""Single-link requirement hydration (Jira / Azure DevOps / GitHub / GitLab) (#698).

Stdlib only. CLI-first (gh, glab, az, acli/jira) -> env-token REST -> needs-auth.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed list-form CLI adapters, no shell.
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
import urllib.parse
from urllib.parse import urlparse

_RUNTIME_DIR = str(Path(__file__).resolve().parent)
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)

import domain_vault  # noqa: E402
import plan_model  # noqa: E402
import secret_guard  # noqa: E402
import user_overlay  # noqa: E402

_JIRA_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,15}-\d+)\b")
_GH_URL_RE = re.compile(r"^/([^/]+)/([^/]+)/(issues|pull)/(\d+)")
_GL_URL_RE = re.compile(r"^/(.+?)/-/(issues|merge_requests)/(\d+)")
_AZDO_URL_RE = re.compile(r"^/([^/]+)/([^/]+)/_workitems/edit/(\d+)")
_AMBIGUOUS_RE = re.compile(
    r"\b(fast|quickly|appropriate|user-friendly|intuitive|clean|proper|seamless|etc\.?|tbd|as needed|if needed|somehow|optimal)\b",
    re.IGNORECASE,
)
_AC_LINE_RE = re.compile(r"^\s*(?:[-*]|\d+[.)]|AC[-_ ]?\d+[:.)]?)\s+(.+)$")
_GWT_RE = re.compile(r"\b(given|when|then)\b", re.IGNORECASE)


class _TextHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"}:
            self._parts.append("\n")
        if tag == "li":
            self._parts.append("- ")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts)
        return re.sub(r"\n{3,}", "\n\n", raw).strip()


def html_to_markdown(value: str) -> str:
    """Normalize HTML work-item descriptions into readable Markdown."""
    if not value or "<" not in value:
        return str(value or "").strip()
    parser = _TextHTMLParser()
    parser.feed(value)
    parser.close()
    return parser.text()


def adf_to_markdown(node: Any) -> str:
    """Convert Atlassian Document Format (Jira REST v3) JSON into Markdown."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return str(node)
    kind = str(node.get("type") or "")
    content = node.get("content") or []
    children = "".join(adf_to_markdown(child) for child in content)
    if kind == "text":
        return str(node.get("text") or "")
    if kind == "hardBreak":
        return "\n"
    if kind == "paragraph":
        return children.strip() + "\n\n"
    if kind == "heading":
        lvl = int((node.get("attrs") or {}).get("level") or 2)
        return ("#" * max(1, min(6, lvl))) + " " + children.strip() + "\n\n"
    if kind == "listItem":
        return "- " + children.strip().replace("\n\n", "\n  ") + "\n"
    if kind in {"bulletList", "orderedList"}:
        return children + "\n"
    if kind == "codeBlock":
        return f"```\n{children.strip()}\n```\n\n"
    return children


def parse_work_item_ref(ref: str) -> dict[str, str]:
    """Classify a GitHub, GitLab, Azure Boards, or Jira URL/key."""
    text = str(ref or "").strip()
    if not text:
        raise ValueError("work-item URL or key required")
    if "://" not in text:
        if m := re.fullmatch(r"(?i)AB#(\d+)", text):
            return {
                "provider": "azure-boards",
                "org": os.environ.get("ADO_ORG", ""),
                "project": os.environ.get("ADO_PROJECT", ""),
                "id": m.group(1),
                "url": text,
                "base_url": os.environ.get("ADO_BASE_URL", "https://dev.azure.com"),
            }
        if m := re.fullmatch(r"(?i)gh#(\d+)", text):
            return {"provider": "github", "owner": "", "repo": "", "kind": "issues", "id": m.group(1), "url": text}
        if m := re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)#(\d+)", text):
            return {"provider": "github", "owner": m.group(1), "repo": m.group(2), "kind": "issues", "id": m.group(3), "url": f"https://github.com/{m.group(1)}/{m.group(2)}/issues/{m.group(3)}"}
        if m := re.fullmatch(r"(?i)gl#(\d+)", text):
            return {"provider": "gitlab", "project_path": "", "kind": "issues", "id": m.group(1), "host": "gitlab.com", "url": text}
        if _JIRA_KEY_RE.fullmatch(text):
            return {"provider": "jira", "id": text, "url": text, "base_url": os.environ.get("JIRA_BASE_URL", "")}
        raise ValueError(f"unsupported work-item reference: {text}")
    parsed = urlparse(text)
    host = parsed.netloc.casefold()
    path = parsed.path
    if "github.com" in host:
        m = _GH_URL_RE.match(path)
        if m:
            return {"provider": "github", "owner": m.group(1), "repo": m.group(2), "kind": m.group(3), "id": m.group(4), "url": text}
    if "gitlab" in host or "/-/issues/" in path or "/-/merge_requests/" in path:
        m = _GL_URL_RE.match(path)
        if m:
            return {"provider": "gitlab", "project_path": m.group(1), "kind": m.group(2), "id": m.group(3), "host": parsed.netloc, "url": text}
    if "dev.azure.com" in host or "visualstudio.com" in host:
        m = _AZDO_URL_RE.match(path)
        if m:
            return {"provider": "azure-boards", "org": m.group(1), "project": m.group(2), "id": m.group(3), "url": text, "base_url": f"{parsed.scheme}://{parsed.netloc}"}
    if "jira" in host or "/browse/" in path.casefold():
        m = _JIRA_KEY_RE.search(path)
        if m:
            return {"provider": "jira", "id": m.group(1), "url": text, "base_url": f"{parsed.scheme}://{parsed.netloc}"}
    raise ValueError(f"unsupported work-item URL: {text}")


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    exe = shutil.which(argv[0])
    if not exe:
        return 127, "", f"{argv[0]} not installed"
    try:
        completed = subprocess.run([exe, *argv[1:]], capture_output=True, text=True, check=False, timeout=20)  # nosec B603
        return int(completed.returncode), completed.stdout or "", completed.stderr or ""
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)


def _http_json(url: str, headers: dict[str, str]) -> dict[str, Any] | None:
    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310 - HTTPS API endpoints from parsed work-item URL
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else None
    except (OSError, urllib.error.URLError, ValueError):
        return None


def _needs_auth(provider: str, url: str) -> dict[str, Any]:
    hints = {
        "github": "Run `gh auth login` or set GITHUB_TOKEN.",
        "gitlab": "Run `glab auth login` or set GITLAB_TOKEN.",
        "azure-boards": "Run `az login` + `az devops configure` or set AZURE_DEVOPS_EXT_PAT.",
        "jira": "Run `acli jira auth` or set JIRA_BASE_URL, JIRA_EMAIL, and JIRA_API_TOKEN.",
    }
    return {"status": "needs-auth", "provider": provider, "url": url, "fixNext": hints.get(provider, "Authenticate CLI or token.")}


def _default_transport(parsed: dict[str, str]) -> dict[str, Any]:
    provider = parsed["provider"]
    if provider == "github":
        has_repo = bool(parsed.get("owner") and parsed.get("repo"))
        repo = f"{parsed['owner']}/{parsed['repo']}" if has_repo else ""
        verb = "pr" if parsed["kind"] == "pull" else "issue"
        fields = "number,title,state,labels,body,comments,url"
        cli_cmd = ["gh", verb, "view", parsed["id"], *(["--repo", repo] if has_repo else []), "--json", fields]
        rc, out, _ = _run_cli(cli_cmd)
        if rc == 0 and out.strip():
            return {"status": "ok", "source": "cli:gh", "payload": json.loads(out)}
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if token and has_repo:
            data = _http_json(
                f"https://api.github.com/repos/{repo}/issues/{parsed['id']}",
                {"Authorization": f"Bearer {token}"},
            )
            if data:
                return {"status": "ok", "source": "rest:github", "payload": data}
        return _needs_auth("github", parsed["url"])
    if provider == "gitlab":
        proj_arg = ["--repo", parsed["project_path"]] if parsed.get("project_path") else []
        rc, out, _ = _run_cli(["glab", "issue" if parsed["kind"] == "issues" else "mr", "view", parsed["id"], *proj_arg, "-F", "json"])
        if rc == 0 and out.strip():
            return {"status": "ok", "source": "cli:glab", "payload": json.loads(out)}
        token = os.environ.get("GITLAB_TOKEN", "").strip()
        if token and parsed.get("project_path"):
            encoded = parsed["project_path"].replace("/", "%2F")
            kind_api = "issues" if parsed["kind"] == "issues" else "merge_requests"
            data = _http_json(
                f"https://{parsed['host']}/api/v4/projects/{encoded}/{kind_api}/{parsed['id']}",
                {"PRIVATE-TOKEN": token},
            )
            if data:
                return {"status": "ok", "source": "rest:gitlab", "payload": data}
        return _needs_auth("gitlab", parsed["url"])
    if provider == "azure-boards":
        az_cmd = ["az", "boards", "work-item", "show", "--id", parsed["id"], "--expand", "relations", "-o", "json"]
        if parsed.get("org") and parsed.get("base_url"):
            az_cmd.extend(["--org", f"{parsed['base_url']}/{parsed['org']}"])
        rc, out, _ = _run_cli(az_cmd)
        if rc == 0 and out.strip():
            return {"status": "ok", "source": "cli:az", "payload": json.loads(out)}
        pat = os.environ.get("AZURE_DEVOPS_EXT_PAT", "").strip()
        if pat and parsed.get("org") and parsed.get("project"):
            auth = base64.b64encode(f":{pat}".encode("utf-8")).decode("ascii")
            data = _http_json(
                f"{parsed['base_url']}/{parsed['org']}/{parsed['project']}/_apis/wit/workitems/{parsed['id']}?$expand=relations&api-version=7.1",
                {"Authorization": f"Basic {auth}"},
            )
            if data:
                return {"status": "ok", "source": "rest:azure-boards", "payload": data}
        return _needs_auth("azure-boards", parsed["url"])
    if provider == "jira":
        for cmd in (
            ["acli", "jira", "workitem", "view", parsed["id"], "--json"],
            ["jira", "issue", "view", parsed["id"], "--raw"],
        ):
            rc, out, _ = _run_cli(cmd)
            if rc == 0 and out.strip():
                return {"status": "ok", "source": f"cli:{cmd[0]}", "payload": json.loads(out)}
        token = os.environ.get("JIRA_API_TOKEN", "").strip()
        email = os.environ.get("JIRA_EMAIL", "").strip()
        base = parsed.get("base_url") or os.environ.get("JIRA_BASE_URL", "").strip()
        if token and base:
            headers = (
                {"Authorization": "Basic " + base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")}
                if email
                else {"Authorization": f"Bearer {token}"}
            )
            data = _http_json(f"{base.rstrip('/')}/rest/api/3/issue/{parsed['id']}", headers)
            if data:
                return {"status": "ok", "source": "rest:jira", "payload": data}
        return _needs_auth("jira", parsed["url"])
    return _needs_auth(provider, parsed["url"])


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        # Scrub inline tokens/secrets detected by secret_guard or known patterns.
        cleaned = re.sub(r"(?i)(gh[pousr]_[A-Za-z0-9_]{12,}|AIza[0-9A-Za-z_-]{20,}|Bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{16,})", "[REDACTED]", value)
        hits = secret_guard.findings("intake.txt", cleaned.encode("utf-8"), set(), [])
        if any(h not in {"generated report or secret file"} for h in hits):
            cleaned = re.sub(r"[A-Za-z0-9+/=_-]{32,}", "[REDACTED]", cleaned)
        return cleaned
    if isinstance(value, dict):
        return {k: _scrub_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_value(v) for v in value]
    return value


def _normalize_payload(parsed: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    provider = parsed["provider"]
    item_id = parsed["id"]
    if provider == "jira":
        fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else payload
        title = str(fields.get("summary") or payload.get("key") or item_id)
        status = str(((fields.get("status") or {}).get("name")) if isinstance(fields.get("status"), dict) else fields.get("status") or "")
        priority = str(((fields.get("priority") or {}).get("name")) if isinstance(fields.get("priority"), dict) else fields.get("priority") or "")
        labels = [str(x) for x in (fields.get("labels") or [])]
        desc_raw = fields.get("description")
        description = adf_to_markdown(desc_raw) if isinstance(desc_raw, dict) else html_to_markdown(str(desc_raw or ""))
        parent_raw = fields.get("parent")
        parent = {"id": parent_raw.get("key"), "title": ((parent_raw.get("fields") or {}).get("summary") or "")} if isinstance(parent_raw, dict) else None
        children = [
            {"id": st.get("key"), "title": ((st.get("fields") or {}).get("summary") or "")}
            for st in (fields.get("subtasks") or []) if isinstance(st, dict)
        ]
        raw_comments = ((fields.get("comment") or {}).get("comments") if isinstance(fields.get("comment"), dict) else fields.get("comments")) or []
        comments = [
            {
                "author": str(((c.get("author") or {}).get("displayName")) if isinstance(c.get("author"), dict) else c.get("author") or ""),
                "created": str(c.get("created") or ""),
                "body": adf_to_markdown(c.get("body")) if isinstance(c.get("body"), dict) else str(c.get("body") or ""),
            }
            for c in raw_comments if isinstance(c, dict)
        ]
        links = [str(lk.get("url") or "") for lk in (fields.get("issuelinks") or []) if isinstance(lk, dict) and lk.get("url")]
        links.extend(re.findall(r"https?://[^\s)>\"']+", description + "\n" + "\n".join(c["body"] for c in comments)))
        item_key = str(payload.get("key") or item_id)
    elif provider == "azure-boards":
        fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else payload
        item_key = f"AB#{payload.get('id') or item_id}"
        title = str(fields.get("System.Title") or item_key)
        status = str(fields.get("System.State") or "")
        priority = str(fields.get("Microsoft.VSTS.Common.Priority") or "")
        labels = [t.strip() for t in str(fields.get("System.Tags") or "").split(";") if t.strip()]
        desc = html_to_markdown(str(fields.get("System.Description") or ""))
        ac_field = html_to_markdown(str(fields.get("Microsoft.VSTS.Common.AcceptanceCriteria") or ""))
        description = (desc + ("\n\n## Acceptance Criteria\n\n" + ac_field if ac_field else "")).strip()
        parent = None
        children = []
        links = re.findall(r"https?://[^\s)>\"']+", description)
        for rel in payload.get("relations") or []:
            if not isinstance(rel, dict):
                continue
            rel_type = str(rel.get("rel") or "")
            rel_url = str(rel.get("url") or "")
            if "Hierarchy-Reverse" in rel_type and parent is None:
                parent = {"id": rel_url.rsplit("/", 1)[-1], "url": rel_url}
            elif "Hierarchy-Forward" in rel_type:
                children.append({"id": rel_url.rsplit("/", 1)[-1], "url": rel_url})
            elif rel_url:
                links.append(rel_url)
        comments = []
    else:
        item_key = f"GH-{payload.get('number') or item_id}" if provider == "github" else f"GL-{payload.get('iid') or item_id}"
        title = str(payload.get("title") or item_key)
        status = str(payload.get("state") or "")
        priority = ""
        labels = [str(lb.get("name") if isinstance(lb, dict) else lb) for lb in (payload.get("labels") or [])]
        description = str(payload.get("body") or payload.get("description") or "").strip()
        comments = [
            {
                "author": str(((c.get("author") or {}).get("login")) if isinstance(c.get("author"), dict) else ((c.get("user") or {}).get("login") if isinstance(c.get("user"), dict) else c.get("author") or "")),
                "created": str(c.get("createdAt") or c.get("created_at") or ""),
                "body": str(c.get("body") or ""),
            }
            for c in (payload.get("comments") or []) if isinstance(c, dict)
        ]
        parent = None
        children = []
        links = re.findall(r"https?://[^\s)>\"']+", description + "\n" + "\n".join(c["body"] for c in comments))

    dedup_links = list(dict.fromkeys(lnk for lnk in links if lnk))
    linked_prs = [u for u in dedup_links if "/pull/" in u or "/pullrequest/" in u or "/merge_requests/" in u]
    doc_refs = [u for u in dedup_links if any(k in u.casefold() for k in ("confluence", "/wiki/", "figma.com", "openapi", "swagger"))]
    acs, open_questions = extract_acceptance_criteria(description, title=title)
    return _scrub_value({
        "id": item_key,
        "provider": provider,
        "url": parsed["url"],
        "title": title,
        "status": status,
        "priority": priority,
        "labels": labels,
        "description": description,
        "parent": parent,
        "children": children,
        "comments": comments,
        "linked_prs": linked_prs,
        "doc_refs": doc_refs,
        "acceptance_criteria": acs,
        "open_questions": open_questions,
    })


def extract_acceptance_criteria(description: str, *, title: str = "") -> tuple[list[dict[str, str]], list[str]]:
    """Turn prose descriptions into atomic falsifiable AC-1..AC-n items + open_questions."""
    lines = description.splitlines()
    in_ac = False
    candidates: list[str] = []
    for line in lines:
        stripped = line.strip()
        if re.match(r"^#{1,6}\s+.*(acceptance|criteria|requirements|spec|behavior)", stripped, re.I):
            in_ac = True
            continue
        if re.match(r"^#{1,6}\s+", stripped) and in_ac:
            in_ac = False
        m = _AC_LINE_RE.match(line)
        if m and (in_ac or _GWT_RE.search(m.group(1)) or "must" in m.group(1).casefold() or "should" in m.group(1).casefold()):
            candidates.append(m.group(1).strip())
    if not candidates:
        for line in lines:
            m = _AC_LINE_RE.match(line)
            if m and len(m.group(1).strip()) >= 10:
                candidates.append(m.group(1).strip())
    if not candidates and title:
        candidates.append(f"Deliver verified behavior for: {title}")

    acs: list[dict[str, str]] = []
    questions: list[str] = []
    for idx, text in enumerate(candidates[:20], start=1):
        ac_id = f"AC-{idx}"
        acs.append({"id": ac_id, "text": text})
        amb = _AMBIGUOUS_RE.findall(text)
        if amb:
            questions.append(f"{ac_id} contains ambiguous qualifier(s) ({', '.join(sorted(set(amb)))}): {text}")
    if not questions:
        desc_amb = _AMBIGUOUS_RE.findall(description)
        if desc_amb:
            questions.append(f"Spec contains ambiguous qualifier(s): {', '.join(sorted(set(desc_amb)))}")
    return acs, questions


def hydrate_work_item(
    project: Path,
    ref: str,
    *,
    transport: Callable[[dict[str, str]], dict[str, Any]] | None = None,
    seed_plan: bool = False,
    plan_task: str = "",
) -> dict[str, Any]:
    """Hydrate one work-item URL/key into raw/intake/ + wiki/requirements/ and optional ce-plan."""
    project = Path(project)
    parsed = parse_work_item_ref(ref)
    fetched = (transport or _default_transport)(parsed)
    if not isinstance(fetched, dict) or fetched.get("status") == "needs-auth":
        return fetched if isinstance(fetched, dict) else _needs_auth(parsed["provider"], parsed["url"])
    raw_payload = fetched.get("payload")
    if not isinstance(raw_payload, dict):
        return _needs_auth(parsed["provider"], parsed["url"])
    norm = _normalize_payload(parsed, raw_payload)
    overlay = user_overlay.project_overlay(project)
    user_overlay.ensure_skeleton(overlay)

    slug = re.sub(r"[^a-z0-9-]+", "-", f"{parsed['provider']}-{norm['id']}".casefold()).strip("-")
    raw_path = overlay / "raw" / "intake" / f"{slug}.json"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_doc = {
        "schemaVersion": 1,
        "hydratedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": fetched.get("source") or parsed["provider"],
        "item": norm,
        "raw": _scrub_value(raw_payload),
    }
    raw_path.write_text(json.dumps(raw_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    req_dir = overlay / "wiki" / "requirements"
    req_dir.mkdir(parents=True, exist_ok=True)
    brief_path = req_dir / f"{slug}.md"
    today = date.today().isoformat()
    ac_lines = "\n".join(f"- **{ac['id']}**: {ac['text']}" for ac in norm["acceptance_criteria"])
    q_lines = "\n".join(f"- {q}" for q in norm["open_questions"]) or "- None detected."
    parent_line = f"- Parent: {norm['parent']}" if norm["parent"] else "- Parent: none"
    children_line = f"- Children/Subtasks: {len(norm['children'])}"
    brief_md = (
        "---\n"
        f"title: {norm['id']} {norm['title']}\n"
        "type: requirement\n"
        f"tags: [\"intake\", \"{parsed['provider']}\"]\n"
        f"sources: [\"raw/intake/{slug}.json\", \"{norm['url']}\"]\n"
        f"updated_at: {today}\n"
        "verified_by: intake\n"
        f"status: {norm['status'] or 'active'}\n"
        "---\n\n"
        f"# {norm['id']}: {norm['title']}\n\n"
        f"- **URL:** {norm['url']}\n"
        f"- **Status:** {norm['status'] or 'unknown'}\n"
        f"{parent_line}\n"
        f"{children_line}\n\n"
        "## Acceptance Criteria\n\n"
        f"{ac_lines}\n\n"
        "## Ambiguities & Open Questions\n\n"
        f"{q_lines}\n\n"
        "## Links\n\n"
        "[[index]] [[decisions]]\n"
    )
    brief_path.write_text(brief_md, encoding="utf-8")
    domain_vault.rebuild_index(project, sync=False)

    seeded_task = ""
    if seed_plan:
        seeded_task = plan_task or slug
        steps = [
            plan_model.blank_step(f"ac-{i}", f"{ac['id']}: {ac['text']}", "pending")
            for i, ac in enumerate(norm["acceptance_criteria"], start=1)
        ]
        steps.append(plan_model.blank_step("kb-sync", "Sync Business KB & traceability matrix (tool.py vault lint)", "pending"))
        steps.append(plan_model.blank_step("verify", "Run test pyramid & pre-done verification gates", "pending"))
        plan = plan_model.fresh_plan(seeded_task, steps, goal=f"{norm['id']}: {norm['title']}")
        plan_model.save(plan)
        if plan_model.read_active_session(root=project) is not None:
            plan_model.bind_active_task(seeded_task, root=project)
        plan_model.emit_reflection_plan_epoch(seeded_task, root=project)

    return {
        "status": "ok",
        "id": norm["id"],
        "provider": parsed["provider"],
        "raw_path": raw_path.as_posix(),
        "brief_path": brief_path.as_posix(),
        "acceptance_criteria": norm["acceptance_criteria"],
        "open_questions": norm["open_questions"],
        "seeded_plan": seeded_task,
    }




_GH_REPO_LIST_RE = re.compile(r"^/([^/]+)/([^/]+?)(?:/(issues|pulls|milestones(?:/\d+)?))?/?$")
_GL_PROJ_LIST_RE = re.compile(r"^/(.+?)(?:/-/(issues|merge_requests))?/?$")
_AZDO_PROJ_LIST_RE = re.compile(r"^/([^/]+)/([^/]+?)(?:/_(?:workitems|boards|backlogs).*)?/?$")


def parse_backlog_ref(ref: str) -> dict[str, str]:
    """Classify a multi-item backlog URL (GitHub repo, GitLab project, Jira project/JQL, Azure Boards) or local bundle path."""
    text = str(ref or "").strip()
    if not text:
        raise ValueError("backlog URL, project key, or local bundle path required")
    cand_path = Path(text)
    if cand_path.is_file():
        return {"provider": "local-bundle", "path": cand_path.resolve().as_posix(), "url": text}
    if "://" not in text:
        if re.fullmatch(r"[A-Z][A-Z0-9]{1,15}", text):
            return {"provider": "jira", "project_key": text, "url": text, "base_url": os.environ.get("JIRA_BASE_URL", "")}
        if m := re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", text):
            return {"provider": "github", "owner": m.group(1), "repo": m.group(2), "url": f"https://github.com/{text}/issues"}
        raise ValueError(f"unsupported backlog reference: {text}")
    parsed = urlparse(text)
    host = parsed.netloc.casefold()
    path = parsed.path
    if "github.com" in host:
        m = _GH_REPO_LIST_RE.match(path)
        if m and m.group(2) not in {"issues", "pull"}:
            return {"provider": "github", "owner": m.group(1), "repo": m.group(2), "url": text}
    if "dev.azure.com" in host or "visualstudio.com" in host:
        m = _AZDO_PROJ_LIST_RE.match(path)
        if m:
            return {"provider": "azure-boards", "org": m.group(1), "project": m.group(2), "url": text, "base_url": f"{parsed.scheme}://{parsed.netloc}"}
    if "jira" in host or "atlassian.net" in host or "/projects/" in path.casefold() or "jql=" in parsed.query.casefold():
        pm = re.search(r"/projects/([A-Z][A-Z0-9]{1,15})", path, re.I)
        return {"provider": "jira", "project_key": (pm.group(1).upper() if pm else ""), "query": parsed.query, "url": text, "base_url": f"{parsed.scheme}://{parsed.netloc}"}
    if "gitlab" in host or "/-/issues" in path:
        m = _GL_PROJ_LIST_RE.match(path)
        if m:
            return {"provider": "gitlab", "project_path": m.group(1).strip("/"), "host": parsed.netloc, "url": text}
    raise ValueError(f"unsupported backlog URL: {text}")


def _default_list_transport(parsed: dict[str, str], *, limit: int = 50, state: str = "all") -> dict[str, Any]:
    provider = parsed["provider"]
    if provider == "local-bundle":
        p = Path(parsed["path"])
        raw_txt = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix.casefold() == ".json":
            doc = json.loads(raw_txt)
            if isinstance(doc, dict) and "paths" in doc and ("openapi" in doc or "swagger" in doc):
                items = []
                for route, methods in (doc.get("paths") or {}).items():
                    if isinstance(methods, dict):
                        for verb, op in methods.items():
                            if isinstance(op, dict):
                                op_id = str(op.get("operationId") or f"{verb.upper()}-{route}")
                                items.append({
                                    "id": f"API-{op_id}",
                                    "provider": "github",
                                    "number": op_id,
                                    "title": str(op.get("summary") or f"{verb.upper()} {route}"),
                                    "state": "deprecated" if op.get("deprecated") else "open",
                                    "labels": list(op.get("tags") or ["openapi"]),
                                    "body": str(op.get("description") or f"Contract for {verb.upper()} {route}"),
                                    "url": f"{p.name}#{op_id}",
                                })
                return {"status": "ok", "source": "local:openapi", "items": items[:limit]}
            rows = doc.get("items") if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
            return {"status": "ok", "source": "local:json", "items": list(rows)[:limit]}
        items = []
        for m in re.finditer(r"(?m)^##\s+([A-Z0-9_-]+):\s*(.+)$", raw_txt):
            items.append({"number": m.group(1), "title": m.group(2).strip(), "state": "open", "labels": ["markdown-spec"], "body": m.group(2).strip(), "url": f"{p.name}#{m.group(1)}"})
        if not items:
            for idx, m in enumerate(re.finditer(r"(?m)^\s*-\s*\[([ xX])\]\s+(.+)$", raw_txt), start=1):
                st = "closed" if m.group(1).strip().casefold() == "x" else "open"
                items.append({"number": str(idx), "title": m.group(2).strip(), "state": st, "labels": ["checklist"], "body": m.group(2).strip(), "url": f"{p.name}#L{idx}"})
        return {"status": "ok", "source": "local:markdown", "items": items[:limit]}

    if provider == "github":
        repo = f"{parsed['owner']}/{parsed['repo']}"
        rc, out, _ = _run_cli(["gh", "issue", "list", "--repo", repo, "--state", state, "--limit", str(limit), "--json", "number,title,state,labels,body,comments,url,updatedAt"])
        if rc == 0 and out.strip():
            return {"status": "ok", "source": "cli:gh", "items": json.loads(out)}
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if token:
            req = urllib.request.Request(
                f"https://api.github.com/repos/{repo}/issues?state={state}&per_page={min(limit, 100)}",
                headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}"},
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
                    rows = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if isinstance(rows, list):
                        return {"status": "ok", "source": "rest:github", "items": [r for r in rows if isinstance(r, dict) and "pull_request" not in r][:limit]}
            except (OSError, urllib.error.URLError, ValueError):
                pass
        return _needs_auth("github", parsed["url"])

    if provider == "gitlab":
        rc, out, _ = _run_cli(["glab", "issue", "list", "--repo", parsed["project_path"], "--per-page", str(min(limit, 100)), "-F", "json"])
        if rc == 0 and out.strip():
            return {"status": "ok", "source": "cli:glab", "items": json.loads(out)[:limit]}
        return _needs_auth("gitlab", parsed["url"])

    if provider == "jira":
        pkey = parsed.get("project_key", "")
        jql = f"project = {pkey} ORDER BY updated DESC" if pkey else "ORDER BY updated DESC"
        token = os.environ.get("JIRA_API_TOKEN", "").strip()
        email = os.environ.get("JIRA_EMAIL", "").strip()
        base = parsed.get("base_url") or os.environ.get("JIRA_BASE_URL", "").strip()
        if token and base:
            headers = (
                {"Authorization": "Basic " + base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")}
                if email
                else {"Authorization": f"Bearer {token}"}
            )
            q_enc = urllib.parse.quote(jql)
            data = _http_json(f"{base.rstrip('/')}/rest/api/3/search?jql={q_enc}&maxResults={min(limit, 100)}", headers)
            if data and isinstance(data.get("issues"), list):
                return {"status": "ok", "source": "rest:jira", "items": data["issues"][:limit]}
        return _needs_auth("jira", parsed["url"])

    if provider == "azure-boards":
        wiql = f"SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = '{parsed['project']}' ORDER BY [System.ChangedDate] DESC"
        rc, out, _ = _run_cli(["az", "boards", "query", "--wiql", wiql, "-o", "json"])
        if rc == 0 and out.strip():
            rows = json.loads(out)
            items = []
            for r in (rows or [])[:limit]:
                wid = str(r.get("id") or "")
                if wid:
                    single = _default_transport({**parsed, "id": wid})
                    if single.get("status") == "ok" and isinstance(single.get("payload"), dict):
                        items.append(single["payload"])
            return {"status": "ok", "source": "cli:az", "items": items}
        return _needs_auth("azure-boards", parsed["url"])

    return _needs_auth(provider, parsed["url"])


def crawl_backlog(
    project: Path,
    ref: str,
    *,
    limit: int = 50,
    state: str = "all",
    list_transport: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Batch-hydrate a project/board URL or local requirement bundle into raw/intake/ + wiki/requirements/."""
    project = Path(project)
    parsed = parse_backlog_ref(ref)
    fetched = (list_transport or _default_list_transport)(parsed, limit=limit, state=state)
    if not isinstance(fetched, dict) or fetched.get("status") == "needs-auth":
        return fetched if isinstance(fetched, dict) else _needs_auth(parsed["provider"], parsed["url"])
    raw_items = fetched.get("items")
    if not isinstance(raw_items, list):
        return _needs_auth(parsed["provider"], parsed["url"])

    provider_for_norm = "github" if parsed["provider"] == "local-bundle" else parsed["provider"]
    hydrated_ids: list[str] = []
    for idx, payload in enumerate(raw_items[:limit], start=1):
        if not isinstance(payload, dict):
            continue
        raw_id = str(payload.get("key") or payload.get("number") or payload.get("iid") or payload.get("id") or idx)
        item_url = str(payload.get("url") or f"{parsed['url']}#{raw_id}")
        item_parsed = {**parsed, "provider": provider_for_norm, "id": raw_id, "kind": "issues", "url": item_url}
        norm = _normalize_payload(item_parsed, payload)
        if parsed["provider"] == "local-bundle" and payload.get("id"):
            norm["id"] = str(payload["id"])
        overlay = user_overlay.project_overlay(project)
        user_overlay.ensure_skeleton(overlay)
        slug = re.sub(r"[^a-z0-9-]+", "-", f"{parsed['provider']}-{norm['id']}".casefold()).strip("-")
        raw_path = overlay / "raw" / "intake" / f"{slug}.json"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_doc = {
            "schemaVersion": 1,
            "hydratedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": fetched.get("source") or parsed["provider"],
            "item": norm,
            "raw": _scrub_value(payload),
        }
        raw_path.write_text(json.dumps(raw_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        req_dir = overlay / "wiki" / "requirements"
        req_dir.mkdir(parents=True, exist_ok=True)
        today = date.today().isoformat()
        ac_lines = "\n".join(f"- **{ac['id']}**: {ac['text']}" for ac in norm["acceptance_criteria"])
        q_lines = "\n".join(f"- {q}" for q in norm["open_questions"]) or "- None detected."
        safe_title = f"{norm['id']} {norm['title']}".replace(":", " -")
        brief_md = (
            "---\n"
            f"title: {safe_title}\n"
            "type: requirement\n"
            f'tags: ["intake", "{parsed["provider"]}", "batch-crawl"]\n'
            f'sources: ["raw/intake/{slug}.json", "{norm["url"]}"]\n'
            f"updated_at: {today}\n"
            "verified_by: intake-crawl\n"
            f"status: {norm['status'] or 'active'}\n"
            "---\n\n"
            f"# {norm['id']}: {norm['title']}\n\n"
            f"- **URL:** {norm['url']}\n"
            f"- **Status:** {norm['status'] or 'unknown'}\n\n"
            "## Acceptance Criteria\n\n"
            f"{ac_lines}\n\n"
            "## Ambiguities & Open Questions\n\n"
            f"{q_lines}\n\n"
            "## Links\n\n"
            "[[index]] [[traceability-matrix]]\n"
        )
        (req_dir / f"{slug}.md").write_text(brief_md, encoding="utf-8")
        hydrated_ids.append(norm["id"])

    domain_vault.rebuild_index(project, sync=False)
    ckpt = project / ".chaos-engine-state" / "intake-crawl-checkpoint.json"
    ckpt.parent.mkdir(parents=True, exist_ok=True)
    ckpt.write_text(
        json.dumps(
            {
                "ref": ref,
                "provider": parsed["provider"],
                "crawledAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "count": len(hydrated_ids),
                "items": hydrated_ids,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "status": "ok",
        "provider": parsed["provider"],
        "count": len(hydrated_ids),
        "items": hydrated_ids,
        "checkpoint": ckpt.as_posix(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tool.py intake", description=__doc__)
    parser.add_argument("ref", help="Work-item URL/key, or project/board URL / local bundle with --crawl")
    parser.add_argument("--project", type=Path, default=Path("."))
    parser.add_argument("--crawl", action="store_true", help="Batch-crawl a project/board backlog URL or local JSON/MD/OpenAPI bundle")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--state", default="all")
    parser.add_argument("--seed-plan", action="store_true")
    parser.add_argument("--plan-task", default="")
    args = parser.parse_args(argv)
    try:
        if args.crawl:
            res = crawl_backlog(args.project, args.ref, limit=args.limit, state=args.state)
        else:
            res = hydrate_work_item(
                args.project,
                args.ref,
                seed_plan=args.seed_plan,
                plan_task=args.plan_task,
            )
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True))
        return 2
    print(json.dumps(res, sort_keys=True))
    return 0 if res.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
