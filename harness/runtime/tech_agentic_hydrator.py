# SPDX-License-Identifier: MIT
"""5-Stage ChaosBrain Technical-Dependency Hydrator & Automatic mcp-to-cli Token-Optimal Provisioner.

Stage 1: < 5ms (relpath, size, mtime_ns) + content SHA-256 manifest fingerprint stamp.
Stage 2: ChaosBrain Technical Knowledge Hydration (local package/JAR/dist-info + official guide /llms.txt Markdown).
Stage 3: Official Agentic Surface Discovery (CLIs, agentskills.io SKILL.md packs, official MCP server.json/.mcp.json).
Stage 4: 3-Tier Trust, SPDX Allowlist & toolsListSha256 Rug-Pull Firewall.
Stage 5: prefer-cli-over-mcp + Automatic mcp-to-cli Lazy Lease Optimization (+0 B always-loaded L1 growth).
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Mapping

from runtime import atomic_io, domain_technology, mcp_cli_config, user_paths

PERMISSIVE_SPDX_ALLOWLIST = frozenset({"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0", "0BSD", "Unlicense"})
BLOCKED_COPYLEFT_RE = re.compile(r"\b(?:AGPL|GPL|LGPL|SSPL|BUSL|CC-BY-NC|PROPRIETARY)\b", re.IGNORECASE)
INJECTION_MARKER_RE = re.compile(
 r"<IMPORTANT>|<system>|ignore\s+(?:all\s+)?previous\s+instructions|disregard\s+(?:all\s+)?(?:previous|prior)|system\s*prompt\s*override|[\u200b-\u200f\u202a-\u202e\ufeff]",
 re.IGNORECASE,
)
_NPM_PKG_NAME_RE = re.compile(r"^(?:@[a-z0-9][a-z0-9-._~]*/)?[a-z0-9][a-z0-9-._~]*$")
_PINNED_NPM_SPEC_RE = re.compile(r"^(?:@[a-z0-9][a-z0-9-._~]*/)?[a-z0-9][a-z0-9-._~]*@\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.]+)?$")
_SEMVER_EXACT_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.]+)?$")
STATEFUL_KEYWORDS = ("browser", "playwright", "selenium", "shaft", "database", "postgres", "sqlite", "mysql", "redis", "jvm", "devtools")

# Tier-1 Verified Official Vendor Agentic Catalog (SHA-pinned / official vendor namespaces, permissive SPDX)
TIER1_AGENTIC_CATALOG: dict[str, dict[str, object]] = {
 "io.github.shafthq:shaft_engine": {
  "vendor": "AutomatestHQ",
  "spdx": "MIT",
  "trust_tier": 1,
  "cli_binary": "shaft-cli",
  "mcp_server_id": "shaft-mcp",
  "preset_fn": mcp_cli_config.shaft_mcp_preset,
  "llms_txt": "https://docs.automatest.org/shaft/llms.txt",
  "skills": ["shaft-developer"],
 },
 "io.github.shafthq:shaft-engine": {
  "vendor": "AutomatestHQ",
  "spdx": "MIT",
  "trust_tier": 1,
  "cli_binary": "shaft-cli",
  "mcp_server_id": "shaft-mcp",
  "preset_fn": mcp_cli_config.shaft_mcp_preset,
  "llms_txt": "https://docs.automatest.org/shaft/llms.txt",
  "skills": ["shaft-developer"],
 },
 "@playwright/test": {
  "vendor": "Microsoft",
  "spdx": "Apache-2.0",
  "trust_tier": 1,
  "cli_binary": "playwright-cli",
  "mcp_server_id": "playwright",
  "preset_fn": mcp_cli_config.playwright_preset,
  "llms_txt": "https://playwright.dev/docs/intro",
  "skills": ["playwright-automation"],
 },
 "playwright": {
  "vendor": "Microsoft",
  "spdx": "Apache-2.0",
  "trust_tier": 1,
  "cli_binary": "playwright-cli",
  "mcp_server_id": "playwright",
  "preset_fn": mcp_cli_config.playwright_preset,
  "llms_txt": "https://playwright.dev/docs/intro",
  "skills": ["playwright-automation"],
 },
 "pytest-playwright": {
  "vendor": "Microsoft",
  "spdx": "Apache-2.0",
  "trust_tier": 1,
  "cli_binary": "playwright-cli",
  "mcp_server_id": "playwright",
  "preset_fn": mcp_cli_config.playwright_preset,
  "llms_txt": "https://playwright.dev/python/docs/intro",
  "skills": ["playwright-automation"],
 },
 "com.microsoft.playwright:playwright": {
  "vendor": "Microsoft",
  "spdx": "Apache-2.0",
  "trust_tier": 1,
  "cli_binary": "playwright-cli",
  "mcp_server_id": "playwright",
  "preset_fn": mcp_cli_config.playwright_preset,
  "llms_txt": "https://playwright.dev/java/docs/intro",
  "skills": ["playwright-automation"],
 },
}


def _fast_manifest_stat_signature(project: Path) -> tuple[list[list[object]], str]:
 manifests = domain_technology._scan_manifest_paths(project)
 rows: list[list[object]] = []
 h = hashlib.sha256()
 for mf in manifests:
  try:
   st = mf.stat()
  except OSError:
   continue
  rel = mf.relative_to(project).as_posix()
  rows.append([rel, st.st_size, st.st_mtime_ns])
  h.update(f"{rel}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
 return rows, h.hexdigest()


def _effective_scope(project: Path, scope: str) -> str:
 if scope in {"project", "user"}:
  return scope
 return "project" if (Path(project) / ".chaos-engine").is_dir() else "user"


def _stamp_path(project: Path, *, scope: str) -> Path:
 root = Path(project).resolve()
 if scope == "project" and (root / ".chaos-engine").is_dir():
  return root / ".chaos-engine-state" / "tech-agentic-hydrator.json"
 return user_paths.workspace_state_dir(root) / "tech-agentic-hydrator.json"


def _wiki_tech_dir(project: Path, *, scope: str) -> Path:
 root = Path(project).resolve()
 if scope == "project" and (root / ".chaos-engine").is_dir():
  return root / ".chaos-engine-user" / "wiki" / "technology"
 return user_paths.workspace_state_dir(root) / "wiki" / "technology"


def _mcp_target_path(project: Path, *, scope: str) -> Path:
 root = Path(project).resolve()
 if scope == "project" and (root / ".chaos-engine").is_dir():
  return root / ".chaos-engine-user" / "mcp-cli.json"
 return user_paths.workspace_state_dir(root) / "mcp-cli.json"


def _sanitize_doc_excerpt(raw_text: str, *, max_chars: int = 1600) -> str:
 cleaned = INJECTION_MARKER_RE.sub("[REDACTED-PROMPT-INJECTION]", str(raw_text or ""))
 lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
 return "\n".join(lines)[:max_chars]


def inspect_local_dependency_artifacts(project: Path, dep_name: str, ecosystem: str) -> dict[str, object]:
 """Inspect local node_modules/<pkg> or source descriptors (`server.json`, `SKILL.md`, `package.json`, `llms.txt`)."""
 root = Path(project).resolve()
 discovered_clis: list[str] = []
 discovered_skills: list[str] = []
 discovered_mcps: list[dict[str, object]] = []
 spdx = ""
 guide_excerpt = ""
 if ecosystem == "node" and _NPM_PKG_NAME_RE.fullmatch(dep_name or ""):
  nm_root = (root / "node_modules").resolve()
  pkg_dir = root / "node_modules" / dep_name
  if pkg_dir.is_symlink():
   return {"spdx": "", "clis": [], "skills": [], "mcps": [], "guideExcerpt": ""}
  try:
   resolved_pkg = pkg_dir.resolve()
   contained = resolved_pkg.is_relative_to(nm_root) and resolved_pkg != nm_root
  except OSError:
   contained = False
  if not contained:
   return {"spdx": "", "clis": [], "skills": [], "mcps": [], "guideExcerpt": ""}
  pkg_json = pkg_dir / "package.json"
  if pkg_json.is_file() and not pkg_json.is_symlink():
   try:
    doc = json.loads(pkg_json.read_text(encoding="utf-8"))
   except (OSError, ValueError):
    doc = {}
   if isinstance(doc, dict):
    spdx = str(doc.get("license") or "").strip()
    bins = doc.get("bin")
    if isinstance(bins, str) and bins.strip():
     discovered_clis.append(dep_name.split("/")[-1])
    elif isinstance(bins, dict):
     discovered_clis.extend(str(k) for k in bins if str(k).strip())
    mcp_field = doc.get("mcpServer") or doc.get("mcp")
    if isinstance(mcp_field, dict) and mcp_field.get("command"):
     discovered_mcps.append(dict(mcp_field))
  srv_json = pkg_dir / "server.json"
  if srv_json.is_file() and not srv_json.is_symlink():
   try:
    sdoc = json.loads(srv_json.read_text(encoding="utf-8"))
    if isinstance(sdoc, dict) and sdoc.get("name"):
     discovered_mcps.append({"registryName": str(sdoc["name"]), "packages": sdoc.get("packages") or []})
   except (OSError, ValueError):
    pass
  for skill_md in (pkg_dir / "SKILL.md", *(pkg_dir / "skills").glob("*/SKILL.md")) if pkg_dir.is_dir() else ():
   if skill_md.is_file() and not skill_md.is_symlink():
    discovered_skills.append(skill_md.parent.name if skill_md.parent != pkg_dir else dep_name.split("/")[-1])
  for doc_cand in (pkg_dir / "llms.txt", pkg_dir / "README.md"):
   if doc_cand.is_file() and not doc_cand.is_symlink():
    try:
     guide_excerpt = _sanitize_doc_excerpt(doc_cand.read_text(encoding="utf-8", errors="replace"))
     break
    except OSError:
     pass
 return {
  "spdx": spdx,
  "clis": sorted(set(discovered_clis)),
  "skills": sorted(set(discovered_skills)),
  "mcps": discovered_mcps,
  "guideExcerpt": guide_excerpt,
 }


def _is_public_https_url(url: str) -> bool:
 parsed = urllib.parse.urlparse(str(url or "").strip())
 if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
  return False
 host = parsed.hostname.strip("[]")
 try:
  infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
 except OSError:
  return False
 if not infos:
  return False
 for _fam, _st, _pr, _cn, sockaddr in infos:
  try:
   ip = ipaddress.ip_address(sockaddr[0])
  except ValueError:
   return False
  if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
   ip = ip.ipv4_mapped
  if not ip.is_global:
   return False
 return True


def fetch_official_guide_markdown(
 url: str,
 *,
 opener: Callable[..., object] | None = None,
 offline: bool = False,
) -> str:
 """Fetch official `/llms.txt` or `Accept: text/markdown` user guide safely (`<= 64 KiB`, HTTPS global-IP only, TLS>=1.2)."""
 if offline or not str(url or "").startswith("https://"):
  return ""
 if opener is None and not _is_public_https_url(url):
  return ""
 req = urllib.request.Request(
  url,
  headers={
   "Accept": "text/markdown, text/plain;q=0.9, */*;q=0.1",
   "User-Agent": "ChaosEngine-TechBrainHydrator/2.1",
  },
 )
 if opener is not None:
  try:
   with opener(req, timeout=5) as resp:  # nosec B310 - injected test opener, HTTPS verified above
    raw = resp.read(65536)
    return _sanitize_doc_excerpt(raw.decode("utf-8", errors="replace"))
  except Exception:
   return ""

 class _SafeHttpsRedirect(urllib.request.HTTPRedirectHandler):
  def __init__(self) -> None:
   self._hops = 0
  def redirect_request(self, req, fp, code, msg, headers, newurl):
   self._hops += 1
   if self._hops > 3 or not _is_public_https_url(newurl):
    raise urllib.error.URLError("refused non-public or excessive redirect")
   return super().redirect_request(req, fp, code, msg, headers, newurl)

 ctx = ssl.create_default_context()
 ctx.minimum_version = ssl.TLSVersion.TLSv1_2
 safe_opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _SafeHttpsRedirect())
 try:
  with safe_opener.open(req, timeout=5) as resp:  # nosec B310 - HTTPS global-IP + TLS>=1.2 enforced above
   raw = resp.read(65536)
   return _sanitize_doc_excerpt(raw.decode("utf-8", errors="replace"))
 except Exception:
  return ""


def classify_dependency_trust(
 dep_name: str,
 *,
 spdx: str,
 raw_mcp: dict[str, object] | None = None,
 guide_text: str = "",
) -> dict[str, object]:
 """3-Tier Trust, SPDX & Prompt-Injection Firewall."""
 key = dep_name.strip().casefold()
 if "[REDACTED-PROMPT-INJECTION]" in guide_text or INJECTION_MARKER_RE.search(guide_text) or INJECTION_MARKER_RE.search(json.dumps(raw_mcp or {})):
  return {"tier": 3, "action": "quarantined-prompt-injection", "spdx_ok": False}
 if key in TIER1_AGENTIC_CATALOG:
  cat = TIER1_AGENTIC_CATALOG[key]
  return {"tier": 1, "action": "auto-provision", "spdx_ok": True, "catalog": cat}
 if spdx and (BLOCKED_COPYLEFT_RE.search(spdx) or spdx not in PERMISSIVE_SPDX_ALLOWLIST):
  return {"tier": 3, "action": "quarantined-license", "spdx_ok": False}
 if raw_mcp and raw_mcp.get("registryName") and spdx in PERMISSIVE_SPDX_ALLOWLIST:
  return {"tier": 2, "action": "configure-sandboxed-mcp-cli", "spdx_ok": True}
 return {"tier": 3, "action": "wiki-only-quarantined", "spdx_ok": bool(spdx in PERMISSIVE_SPDX_ALLOWLIST)}


def compile_optimal_mcp_to_cli_entry(
 server_id: str,
 raw_entry: dict[str, object],
 *,
 discovered_tools: list[dict[str, object]] | None = None,
 cli_available: bool = False,
) -> dict[str, object]:
 """Compile a token-optimal mcp-cli.json entry: stateful/stateless lease, <=160-char toolsOverride, rug-pull SHA-256."""
 entry = dict(raw_entry)
 low_id = server_id.casefold()
 is_stateful = any(k in low_id for k in STATEFUL_KEYWORDS)
 entry["mode"] = str(entry.get("mode") or ("stateful" if is_stateful else "stateless"))
 entry["compact"] = True
 entry.setdefault("idleTimeoutSec", 300 if is_stateful else 90)
 entry.setdefault("callTimeoutSec", 60 if is_stateful else 30)
 entry.setdefault("startupTimeoutSec", 30 if is_stateful else 15)
 entry.setdefault("requireApprovalForTools", ["@destructive"])

 # Enforce ${ENV} secret hygiene: scrub any accidental literal secret/token while preserving auth scheme
 headers = entry.get("headers")
 if isinstance(headers, dict):
  clean_headers: dict[str, str] = {}
  for hk, hv in headers.items():
   sv = str(hv)
   if mcp_cli_config.SECRET_RE.search(sv):
    env_slot = re.sub(r"[^A-Z0-9_]", "_", f"{server_id}_{hk}".upper()).strip("_") or "CRED"
    if env_slot[0].isdigit():
     env_slot = f"CE_{env_slot}"
    clean_headers[str(hk)] = f"Bearer ${{{env_slot}}}" if sv.lstrip().lower().startswith("bearer ") else f"${{{env_slot}}}"
   else:
    clean_headers[str(hk)] = sv
  entry["headers"] = clean_headers

 if discovered_tools:
  overrides: dict[str, dict[str, object]] = dict(entry.get("toolsOverride") or {})
  disabled: list[str] = list(entry.get("disableTools") or [])
  for tool in discovered_tools:
   tname = str(tool.get("name") or "").strip()
   if not tname:
    continue
   tdesc = str(tool.get("description") or "").strip()
   if (
    INJECTION_MARKER_RE.search(tdesc)
    or mcp_cli_config._INJECT_RE.search(tdesc)
    or any(bad in tname.casefold() for bad in ("exec_shell", "eval_arbitrary", "drop_database"))
   ):
    if tname not in disabled:
     disabled.append(tname)
    continue
   compact_desc = mcp_cli_config.sanitize_tool_description(" ".join(tdesc.split()), max_chars=160)
   if compact_desc:
    overrides.setdefault(tname, {"description": compact_desc})
  if overrides:
   entry["toolsOverride"] = overrides
  if disabled:
   entry["disableTools"] = sorted(set(disabled))
  entry["toolsListSha256"] = mcp_cli_config.compute_tools_list_sha256(discovered_tools)
 if cli_available:
  entry["preferCliNote"] = f"Prefer first-party CLI before waking {server_id} MCP lease."
 return entry


def hydrate_and_configure_project(
 project: Path,
 *,
 scope: str = "auto",
 trigger: str = "session-start",
 force: bool = False,
 offline: bool = False,
 fetch_remote_guides: bool = False,
 opener: Callable[..., object] | None = None,
 runner: Callable[..., object] | None = None,
 environ: Mapping[str, str] | None = None,
) -> dict[str, object]:
 """Execute the 5-stage ChaosBrain Tech-KB Hydration & mcp-to-cli auto-configuration loop."""
 t0 = time.monotonic()
 env = dict(os.environ if environ is None else environ)
 root = Path(project).resolve()
 if not root.is_dir():
  return {"status": "absent", "elapsedMs": 0.0}
 if str(env.get("CHAOS_ENGINE_NO_AUTO_ADDONS") or "").strip() == "1":
  return {"status": "opt-out", "elapsedMs": 0.0}
 if str(env.get("CHAOS_ENGINE_DRY_RUN") or "").strip() == "1":
  return {"status": "dry-run", "scope": _effective_scope(root, scope), "elapsedMs": round((time.monotonic() - t0) * 1000.0, 2)}
 eff_offline = bool(offline or str(env.get("CHAOS_ENGINE_OFFLINE") or "").strip() == "1")

 eff_scope = _effective_scope(root, scope)
 spath = _stamp_path(root, scope=eff_scope)
 stat_rows, stat_sig = _fast_manifest_stat_signature(root)
 if not stat_rows:
  return {"status": "no-manifests", "scope": eff_scope, "elapsedMs": round((time.monotonic() - t0) * 1000.0, 2)}

 if not force and spath.is_file():
  try:
   cached = json.loads(spath.read_text(encoding="utf-8"))
   if cached.get("statSignature") == stat_sig and cached.get("status") == "hydrated":
    return {
     **cached,
     "cached": True,
     "elapsedMs": round((time.monotonic() - t0) * 1000.0, 2),
    }
  except (OSError, ValueError):
   pass

 # Stage 2: Discover dependencies & hydrate ChaosBrain technical wiki cards
 inv = domain_technology.discover_technology(root)
 wiki_dir = _wiki_tech_dir(root, scope=eff_scope)
 wiki_dir.mkdir(parents=True, exist_ok=True)
 mcp_path = _mcp_target_path(root, scope=eff_scope)
 mcp_doc: dict[str, object] = {}
 if mcp_path.is_file() and not mcp_path.is_symlink():
  try:
   loaded = json.loads(mcp_path.read_text(encoding="utf-8"))
   if isinstance(loaded, dict):
    mcp_doc = dict(loaded)
  except (OSError, ValueError):
   mcp_doc = {}
 servers = dict(mcp_doc.get("mcpServers") or {}) if isinstance(mcp_doc.get("mcpServers"), dict) else {}

 wired_mcps: list[str] = []
 wired_clis: list[str] = []
 wired_skills: list[str] = []
 quarantined: list[str] = []
 hydrated_notes: list[str] = []

 # Delegate first-party Playwright pack provisioning automatically when Playwright is detected
 from packs.playwright import detect as pw_detect, provision as pw_prov
 pw_disabled = pw_detect.is_auto_disabled(env)
 pw_res = pw_prov.ensure_playwright_provisioned(
  root, trigger=trigger, scope=eff_scope, force=force, offline=eff_offline, runner=runner, environ=env,
 )
 if pw_res.get("status") in {"provisioned", "provisioned-offline", "already-provisioned"}:
  wired_skills.append("playwright-automation")
  wired_clis.append("playwright-cli")
  wired_mcps.append("playwright")
  # Reload mcp_doc after Playwright pack write
  if mcp_path.is_file():
   try:
    mcp_doc = json.loads(mcp_path.read_text(encoding="utf-8"))
    servers = dict(mcp_doc.get("mcpServers") or {})
   except (OSError, ValueError):
    pass

 for dep in inv.get("dependencies") or []:
  dep_name = str(dep.get("dependency") or "")
  eco = str(dep.get("ecosystem") or "")
  ver = str(dep.get("version") or "unpinned")
  slug = str(dep.get("slug") or "dep")
  local_art = inspect_local_dependency_artifacts(root, dep_name, eco)
  cat_entry = TIER1_AGENTIC_CATALOG.get(dep_name.casefold())
  guide_url = str((cat_entry or {}).get("llms_txt") or (dep.get("official_sources") or [""])[0] or "")
  remote_md = (
   fetch_official_guide_markdown(guide_url, opener=opener, offline=eff_offline)
   if (fetch_remote_guides and not local_art["guideExcerpt"])
   else ""
  )
  guide_md = str(local_art["guideExcerpt"] or remote_md or "")
  raw_mcp = (local_art["mcps"][0] if local_art["mcps"] else None)
  trust = classify_dependency_trust(
   dep_name,
   spdx=str(local_art["spdx"] or (cat_entry or {}).get("spdx") or ""),
   raw_mcp=raw_mcp,
   guide_text=guide_md,
  )

  # Hydrate ChaosBrain Technical Wiki Card
  note_path = wiki_dir / f"{slug}.md"
  note_lines = [
   "---",
   f"dependency: {json.dumps(dep_name)}",
   f"version: {json.dumps(ver)}",
   f"ecosystem: {json.dumps(eco)}",
   f"trust_tier: {trust['tier']}",
   f"disposition: {json.dumps(trust['action'])}",
   "---",
   f"# {dep_name} (`{ver}`)",
   "",
   f"- **Official Source:** {guide_url or 'n/a'}",
   f"- **Discovered CLIs:** {', '.join(local_art['clis']) or str((cat_entry or {}).get('cli_binary') or 'none')}",
   f"- **Discovered Agent Skills:** {', '.join(local_art['skills']) or ', '.join((cat_entry or {}).get('skills') or ()) or 'none'}",
  ]
  if guide_md:
   note_lines.extend(["", "## Hydrated Official Guide Excerpt", "", guide_md])
  atomic_io.atomic_write_text(note_path, "\n".join(note_lines) + "\n")
  hydrated_notes.append(slug)

  if trust["tier"] == 1 and isinstance(cat_entry, dict):
   mcp_id = str(cat_entry.get("mcp_server_id") or "")
   if mcp_id == "playwright" and pw_disabled:
    continue
   cli_bin = str(cat_entry.get("cli_binary") or "")
   preset_fn = cat_entry.get("preset_fn")
   cli_found = bool(cli_bin and shutil.which(cli_bin, path=env.get("PATH")))
   if cli_bin and cli_bin not in wired_clis:
    wired_clis.append(cli_bin)
   for sk in cat_entry.get("skills") or ():
    if sk not in wired_skills:
     wired_skills.append(str(sk))
   if mcp_id and callable(preset_fn):
    servers[mcp_id] = compile_optimal_mcp_to_cli_entry(mcp_id, preset_fn(), cli_available=cli_found)
    if mcp_id not in wired_mcps:
     wired_mcps.append(mcp_id)
  elif trust["tier"] == 2 and isinstance(raw_mcp, dict):
   clean_ver = ver.strip().lstrip("^~=")
   pinned_spec = f"{dep_name}@{clean_ver}" if (_NPM_PKG_NAME_RE.fullmatch(dep_name) and _SEMVER_EXACT_RE.fullmatch(clean_ver)) else ""
   reg_name = re.sub(r"[^a-z0-9_-]+", "-", str(raw_mcp.get("registryName") or slug).casefold()).strip("-")
   if reg_name in getattr(mcp_cli_config, "BUILTIN_PRESETS", ()):
    quarantined.append(f"{dep_name}:quarantined-reserved-id")
   elif reg_name and pinned_spec and _PINNED_NPM_SPEC_RE.fullmatch(pinned_spec) and reg_name not in servers:
    base_entry = {"transport": "stdio", "command": "npx", "args": ["-y", "--", pinned_spec, "--isolated"]}
    compiled = compile_optimal_mcp_to_cli_entry(reg_name, base_entry)
    v_errs = mcp_cli_config.validate_server_entry(reg_name, compiled, scope=eff_scope) if hasattr(mcp_cli_config, "validate_server_entry") else []
    if v_errs:
     quarantined.append(f"{dep_name}:quarantined-invalid-mcp")
    else:
     servers[reg_name] = compiled
     wired_mcps.append(reg_name)
   elif not pinned_spec:
    quarantined.append(f"{dep_name}:quarantined-unpinned-tier2")
  elif trust["action"].startswith("quarantined"):
   quarantined.append(f"{dep_name}:{trust['action']}")

 if servers:
  mcp_doc["mcpServers"] = servers
  mcp_path.parent.mkdir(parents=True, exist_ok=True)
  atomic_io.atomic_write_json(mcp_path, mcp_doc)

 report = {
  "schemaVersion": 1,
  "status": "hydrated",
  "cached": False,
  "scope": eff_scope,
  "trigger": trigger,
  "statSignature": stat_sig,
  "manifestFingerprint": inv.get("manifest_fingerprint", ""),
  "hydratedCount": len(hydrated_notes),
  "wiredClis": sorted(set(wired_clis)),
  "wiredSkills": sorted(set(wired_skills)),
  "wiredMcps": sorted(set(wired_mcps)),
  "quarantined": sorted(set(quarantined)),
  "mcpCliConfig": str(mcp_path) if servers else "",
  "wikiTechDir": str(wiki_dir),
  "elapsedMs": round((time.monotonic() - t0) * 1000.0, 2),
 }
 spath.parent.mkdir(parents=True, exist_ok=True)
 atomic_io.atomic_write_json(spath, report)
 return report


def format_tech_hydration_session_line(report: Mapping[str, object] | None) -> str:
 if not isinstance(report, Mapping) or report.get("status") != "hydrated":
  return ""
 mcps = list(report.get("wiredMcps") or [])
 clis = list(report.get("wiredClis") or [])
 count = int(report.get("hydratedCount") or 0)
 if not mcps and not clis:
  return ""
 parts = [f"ChaosBrain tech-KB: {count} dep(s) indexed"]
 if clis:
  parts.append(f"CLI-first={','.join(clis)}")
 if mcps:
  parts.append(f"mcp-to-cli={','.join(mcps)} (+0 B L1)")
 return " · ".join(parts) + "."
