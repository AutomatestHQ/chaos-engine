#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, time, urllib.error, urllib.request
from pathlib import Path
from typing import Any, Mapping, Sequence
GOOGLE_AGENT_USER_AGENT = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
GITHUB_HARD_BODY_LIMIT = 65536
GITHUB_EPIC_BODY_LIMIT = 59000
GITHUB_OFFLINE_BROKER_LIMIT = 62000

def _split_h2_fence_aware(body: str) -> list[str]:
 """Split markdown on top-level `## ` headings while ignoring lines inside ```/~~~ fences."""
 sections: list[str] = []
 buf: list[str] = []
 fence: tuple[str, int] | None = None
 for line in body.splitlines(keepends=True):
  stripped = line.lstrip()
  fm = re.match(r'^(`{3,}|~{3,})', stripped)
  if fm:
   ch, ln = fm.group(1)[0], len(fm.group(1))
   if fence is None:
    fence = (ch, ln)
   elif fence[0] == ch and ln >= fence[1] and not stripped[ln:].strip():
    fence = None
  elif fence is None and re.match(r'^##\s+', line) and buf:
   sections.append(''.join(buf))
   buf = []
  buf.append(line)
 if buf:
  sections.append(''.join(buf))
 return sections or [body]

def plan_zero_truncation_subissues(slices: Sequence[Mapping[str, Any]], *, per_issue_cap: int = GITHUB_EPIC_BODY_LIMIT) -> list[dict[str, Any]]:
 """Never truncate details to fit one ticket; validate or split slices into linked native GitHub sub-issues."""
 planned: list[dict[str, Any]] = []
 for idx, sl in enumerate(slices, start=1):
  title = str(sl.get('title') or f'Sub-Issue {idx}')
  body = str(sl.get('body') or '')
  if len(body) <= per_issue_cap:
   planned.append({'index': len(planned) + 1, 'title': title, 'body': body, 'chars': len(body)})
   continue
  sections = _split_h2_fence_aware(body)
  chunk, part_no = '', 1
  for sec in sections:
   if len(sec) > per_issue_cap:
    raise BodyLengthValidationError(f'{title} single section ({len(sec)} chars) > {per_issue_cap}; split diff slice cleanly without truncating.')
   if chunk and len(chunk) + len(sec) > per_issue_cap:
    planned.append({'index': len(planned) + 1, 'title': f'{title} (Part {part_no})', 'body': chunk, 'chars': len(chunk)})
    chunk, part_no = sec, part_no + 1
   else:
    chunk += sec
  if chunk:
   planned.append({'index': len(planned) + 1, 'title': f'{title} (Part {part_no})' if part_no > 1 else title, 'body': chunk, 'chars': len(chunk)})
 return planned
_SECRET_RE = re.compile(r"(gh[pousr]_[A-Za-z0-9_]{16,}|github_pat_[A-Za-z0-9_]{16,})")
_EVIDENCE_RE = re.compile(r"(^##\s+Evidence\s+Pack\b[\s\S]*?)(?=^##\s+|\Z)", re.IGNORECASE | re.MULTILINE)
_COAUTHOR_RE = re.compile(r"^\s*Co-authored-by:\s*(?P<name>[^<\r\n]+?)\s*<(?P<email>[^>\s]+)>\s*$", re.IGNORECASE | re.MULTILINE)
class GitHubBatchError(RuntimeError): pass
class GitHubConfigError(GitHubBatchError): pass
class BodyLengthValidationError(GitHubBatchError): pass
class ActivePullRequestLockError(GitHubBatchError): pass
class ProtectedIssueError(GitHubBatchError): pass
class GitHubAPIError(GitHubBatchError):
 def __init__(self, status: int, message: str) -> None:
  super().__init__(f"GitHub API error ({status}): {message}")
  self.status = status
def redact_secrets(text: str, raw_token: str | None = None) -> str:
 c = _SECRET_RE.sub("[REDACTED_GITHUB_TOKEN]", text or "")
 return c.replace(raw_token.strip(), "[REDACTED_GITHUB_TOKEN]") if (raw_token and raw_token.strip()) else c
def load_github_token(token_file: Path | None = None, environ: Mapping[str, str] | None = None, search_paths: Sequence[Path] | None = None) -> str:
 env = os.environ if environ is None else environ
 for k in ("GITHUB_TOKEN", "GH_TOKEN"):
  if str(env.get(k) or "").strip():
   return str(env[k]).strip()
 for p in ([Path(token_file)] if token_file else []) + list(search_paths or []):
  if p.is_file():
   for ln in p.read_text(encoding="utf-8").splitlines():
    st = ln.strip()
    if st and not st.startswith("#"):
     st = st.split("=", 1)[1].strip().strip('"\'') if "=" in st else st
     if st:
      return st
 if shutil.which("gh"):
  r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=5, check=False)
  if r.returncode == 0 and r.stdout.strip():
   return r.stdout.strip()
 raise GitHubConfigError("No GitHub token found.")
def validate_body_length(body: str, max_chars: int = GITHUB_HARD_BODY_LIMIT) -> int:
 if len(body or "") > max_chars:
  raise BodyLengthValidationError(f"Body {len(body)} > {max_chars} chars.")
 return len(body or "")
def validate_epic_body_length(body: str, max_chars: int = GITHUB_EPIC_BODY_LIMIT) -> int:
 return validate_body_length(body, max_chars=max_chars)
def _label_names(doc: Mapping[str, Any]) -> list[str]:
 out: list[str] = []
 for raw in doc.get("labels") or ():
  name = raw.get("name") if isinstance(raw, Mapping) else raw if isinstance(raw, str) else ""
  if isinstance(name, str) and name.strip():
   out.append(name.strip().casefold())
 return out
def check_issue_mutable(doc: Mapping[str, Any], *, allow_pr: bool = False, allow_protected: bool = False) -> None:
 if "pull_request" in doc and not allow_pr:
  raise ActivePullRequestLockError(f"#{doc.get('number')} is a PR.")
 if allow_protected:
  return
 for lbl in _label_names(doc):
  if lbl == "blocked":
   raise ProtectedIssueError(f"#{doc.get('number')} is protected by 'blocked' pin-hold.")
  if lbl.startswith("nightly-failure:"):
   raise ProtectedIssueError(f"#{doc.get('number')} is protected by '{lbl}'.")
def harvest_coauthors(messages: Sequence[str], *, exclude_emails: Sequence[str] = ()) -> list[str]:
 seen = {e.strip().casefold() for e in exclude_emails if e and e.strip()}
 trailers: list[str] = []
 for msg in messages:
  for m in _COAUTHOR_RE.finditer(msg or ""):
   email = m.group("email").strip()
   key = email.casefold()
   if key in seen:
    continue
   seen.add(key)
   name = " ".join(m.group("name").split())
   trailers.append(f"Co-authored-by: {name} <{email}>")
 return trailers
def extract_evidence_pack(existing_body: str) -> str | None:
 m = _EVIDENCE_RE.search(existing_body or "")
 return m.group(1).strip() if m else None
def parse_repo(slug: str) -> tuple[str, str]:
 pts = [p.strip() for p in (slug or "").strip("/").split("/") if p.strip()]
 if len(pts) != 2 or any(p in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9_.-]+", p) for p in pts):
  raise GitHubConfigError(f"Expected 'owner/repo', got {slug!r}")
 return pts[0], pts[1]
class GitHubBatchClient:
 def __init__(self, token: str | None = None, *, api_base: str = "https://api.github.com", max_retries: int = 3) -> None:
  self._token, self.api_base, self.max_retries = token, api_base.rstrip("/"), max_retries
 def _req(self, method: str, path: str, payload: dict[str, Any] | None = None, *, extra_headers: Mapping[str, str] | None = None) -> Any:
  import urllib.parse
  url = path if path.startswith(("http://", "https://")) else f"{self.api_base}/{path.lstrip('/')}"
  parsed_url, parsed_base = urllib.parse.urlsplit(url), urllib.parse.urlsplit(self.api_base)
  if parsed_url.scheme not in {"http", "https"} or (parsed_url.scheme == "http" and parsed_url.hostname not in {"127.0.0.1", "localhost"}):
   raise GitHubConfigError(f"Refused insecure or invalid API URL: {url}")
  data = json.dumps(payload).encode("utf-8") if payload is not None else None
  hdrs = {"User-Agent": GOOGLE_AGENT_USER_AGENT, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
  if extra_headers:
   hdrs.update(extra_headers)
  if self._token and parsed_url.scheme == parsed_base.scheme and parsed_url.netloc == parsed_base.netloc:
   hdrs["Authorization"] = f"Bearer {self._token}"
  if data is not None:
   hdrs["Content-Type"] = "application/json; charset=utf-8"
  for i in range(self.max_retries):
   try:
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdrs, method=method.upper()), timeout=30) as r:
     raw = r.read().decode("utf-8")
     return json.loads(raw) if raw.strip() else {}
   except urllib.error.HTTPError as e:
    msg = e.read().decode("utf-8", errors="replace")
    if e.code in {429, 502, 503, 504} and i + 1 < self.max_retries:
     time.sleep(1.5 * (i + 1))
     continue
    raise GitHubAPIError(e.code, redact_secrets(msg[:400], self._token)) from e
  raise GitHubAPIError(503, "Exhausted retries")
 def graphql(self, q: str, v: dict[str, Any] | None = None, *, extra_headers: Mapping[str, str] | None = None) -> dict[str, Any]:
  r = self._req("POST", "/graphql", {"query": q, "variables": v or {}}, extra_headers=extra_headers)
  if isinstance(r, dict) and r.get("errors"):
   raise GitHubAPIError(422, redact_secrets(json.dumps(r["errors"]), self._token))
  return r.get("data", {}) if isinstance(r, dict) else {}
 def get_issue(self, repo: str, num: int) -> dict[str, Any]:
  o, n = parse_repo(repo)
  return self._req("GET", f"/repos/{o}/{n}/issues/{num}")
 def check_active_pr_lock(self, doc: Mapping[str, Any], *, allow_pr: bool = False) -> None:
  if "pull_request" in doc and not allow_pr:
   raise ActivePullRequestLockError(f"#{doc.get('number')} is a PR.")
 def create_epic(self, repo: str, title: str, body: str, labels: Sequence[str] = (), *, max_chars: int = GITHUB_EPIC_BODY_LIMIT) -> dict[str, Any]:
  validate_epic_body_length(body, max_chars=max_chars)
  o, n = parse_repo(repo)
  return self._req("POST", f"/repos/{o}/{n}/issues", {"title": title, "body": body, **({"labels": list(labels)} if labels else {})})
 def edit_body_in_place(self, repo: str, num: int, body: str, *, title: str | None = None, preserve_evidence: bool = True, allow_protected: bool = False, max_chars: int = GITHUB_EPIC_BODY_LIMIT) -> dict[str, Any]:
  o, n = parse_repo(repo)
  cur = self.get_issue(repo, num)
  check_issue_mutable(cur, allow_protected=allow_protected)
  ev = extract_evidence_pack(str(cur.get("body") or "")) if (preserve_evidence and "## Evidence Pack" not in body) else None
  final = (body.rstrip() + "\n\n" + ev + "\n") if ev else body
  validate_epic_body_length(final, max_chars=max_chars)
  return self._req("PATCH", f"/repos/{o}/{n}/issues/{num}", {"body": final, **({"title": title} if title else {})})
 def set_labels(self, repo: str, num: int, labels: Sequence[str]) -> Any:
  o, n = parse_repo(repo)
  return self._req("PUT", f"/repos/{o}/{n}/issues/{num}/labels", {"labels": list(labels)})
 def set_issue_type_graphql(self, node_id: str, type_id: str) -> dict[str, Any]:
  return self.graphql("mutation($id:ID!,$tid:ID!){updateIssue(input:{id:$id,issueTypeId:$tid}){issue{id number}}}", {"id": node_id, "tid": type_id})
 def add_sub_issue_graphql(self, parent_node_id: str, child_node_id: str) -> dict[str, Any]:
  q = "mutation($pid:ID!,$cid:ID!){addSubIssue(input:{issueId:$pid,subIssueId:$cid}){issue{id number}subIssue{id number}}}"
  v = {"pid": parent_node_id, "cid": child_node_id}
  try:
   return self.graphql(q, v, extra_headers={"GraphQL-Features": "sub_issues"})
  except TypeError:
   return self.graphql(q, v)
 def add_blocked_by_graphql(self, issue_node_id: str, blocking_node_id: str) -> dict[str, Any]:
  return self.graphql("mutation($iid:ID!,$bid:ID!){addBlockedBy(input:{issueId:$iid,blockingIssueId:$bid}){issue{id number}blockingIssue{id number}}}", {"iid": issue_node_id, "bid": blocking_node_id})
 def close_consolidated(self, repo: str, num: int, ref: str, *, allow_protected: bool = False) -> dict[str, Any]:
  o, n = parse_repo(repo)
  check_issue_mutable(self.get_issue(repo, num), allow_protected=allow_protected)
  self._req("POST", f"/repos/{o}/{n}/issues/{num}/comments", {"body": f"Consolidated into {ref}."})
  return self._req("PATCH", f"/repos/{o}/{n}/issues/{num}", {"state": "closed", "state_reason": "not_planned"})
 def execute_batch(self, manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
  al, out = {}, []
  for op in manifest.get("operations", []):
   k, rp = str(op["op"]), str(op["repo"])
   b = Path(str(op["body_file"])).read_text(encoding="utf-8") if op.get("body_file") else str(op.get("body") or "")
   for ak, av in al.items():
    b = b.replace(f"{{{{{ak}}}}}", av)
   if k == "create":
    c = self.create_epic(rp, str(op["title"]), b, op.get("labels") or ())
    if op.get("alias"):
     al[str(op["alias"])] = f"{rp}#{c['number']}"
    out.append({"op": k, "repo": rp, "number": c["number"]})
   elif k == "edit_in_place":
    e = self.edit_body_in_place(rp, int(op["number"]), b, title=op.get("title"))
    out.append({"op": k, "repo": rp, "number": e["number"]})
   elif k == "labels":
    self.set_labels(rp, int(op["number"]), op.get("labels") or ())
    out.append({"op": k, "repo": rp, "number": int(op["number"])})
   elif k == "close_consolidated":
    rf = str(op["epic_ref"])
    for ak, av in al.items():
     rf = rf.replace(f"{{{{{ak}}}}}", av)
    self.close_consolidated(rp, int(op["number"]), rf)
    out.append({"op": k, "repo": rp, "number": int(op["number"])})
   elif k == "add_sub_issue":
    def _res_num(raw_v: Any, default_repo: str) -> tuple[str, int]:
     s = str(raw_v)
     for ak, av in al.items(): s = s.replace(f"{{{{{ak}}}}}", av)
     if "#" in s:
      r_part, n_part = s.rsplit("#", 1)
      return r_part, int(n_part)
     return default_repo, int(s)
    pr_repo, pr_num = _res_num(op["parent_number"], rp)
    ch_repo, ch_num = _res_num(op["child_number"], str(op.get("child_repo") or rp))
    parent_doc = self.get_issue(pr_repo, pr_num)
    child_doc = self.get_issue(ch_repo, ch_num)
    self.check_active_pr_lock(parent_doc)
    self.check_active_pr_lock(child_doc)
    self.add_sub_issue_graphql(str(parent_doc["node_id"]), str(child_doc["node_id"]))
    out.append({"op": k, "repo": pr_repo, "parent": pr_num, "child": ch_num})
   elif k == "add_blocked_by":
    def _res_num_b(raw_v: Any, default_repo: str) -> tuple[str, int]:
     s = str(raw_v)
     for ak, av in al.items(): s = s.replace(f"{{{{{ak}}}}}", av)
     if "#" in s:
      r_part, n_part = s.rsplit("#", 1)
      return r_part, int(n_part)
     return default_repo, int(s)
    is_repo, is_num = _res_num_b(op["issue_number"], rp)
    bk_repo, bk_num = _res_num_b(op["blocking_number"], str(op.get("blocking_repo") or rp))
    iss_doc = self.get_issue(is_repo, is_num)
    blk_doc = self.get_issue(bk_repo, bk_num)
    self.check_active_pr_lock(iss_doc)
    self.check_active_pr_lock(blk_doc)
    self.add_blocked_by_graphql(str(iss_doc["node_id"]), str(blk_doc["node_id"]))
    out.append({"op": k, "repo": is_repo, "issue": is_num, "blocked_by": bk_num})
   else:
    raise GitHubConfigError(f"Unknown op: {k}")
  return out
def main(argv: Sequence[str] | None = None) -> int:
 ap = argparse.ArgumentParser()
 ap.add_argument("--token-file", type=Path)
 sub = ap.add_subparsers(dest="cmd", required=True)
 for nm, has_n in (("create", False), ("edit", True)):
  p = sub.add_parser(nm)
  p.add_argument("--repo", required=True)
  p.add_argument("--title", required=not has_n)
  p.add_argument("--body-file", type=Path, required=True)
  (p.add_argument("--number", type=int, required=True) if has_n else p.add_argument("--label", action="append", default=[]))
 sub.add_parser("batch").add_argument("manifest", type=Path)
 ns = ap.parse_args(argv)
 c = GitHubBatchClient(load_github_token(ns.token_file))
 res = (
  c.create_epic(ns.repo, ns.title, ns.body_file.read_text(encoding="utf-8"), ns.label) if ns.cmd == "create"
  else c.edit_body_in_place(ns.repo, ns.number, ns.body_file.read_text(encoding="utf-8"), title=ns.title) if ns.cmd == "edit"
  else c.execute_batch(json.loads(ns.manifest.read_text(encoding="utf-8")))
 )
 print(json.dumps(res, indent=2))
 return 0
if __name__ == "__main__":
 raise SystemExit(main())
