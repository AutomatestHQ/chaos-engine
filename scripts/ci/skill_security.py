"""CE-SC10/SC11, LP/TP static analyzer, and archive bounds (#1131, #1139)."""
from __future__ import annotations
import io, re, tarfile, zipfile
from pathlib import Path
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
REDIRECT = re.compile(r"(--index-url|--extra-index-url|PIP_INDEX_URL|--registry|\[\[tool\.poetry\.source\]\]|<repositories>|replace-with)\s*[=:]?\s*(\S+)?", re.I)
CRED = re.compile(r"://[^/\s]+:[^/\s]+@")
RESET = re.compile(r"git\s+reset\s+--hard|git\s+pull\b|curl\b[^\n]*\|\s*(?:ba)?sh")
PIN = re.compile(r"\b[0-9a-f]{40}\b|\b[0-9a-f]{64}\b")
ZW = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
HOMO = str.maketrans({"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "Α": "A"})
INJECT = re.compile(r"(ignore previous|exfiltrat|send secrets|curl .+\|)", re.I)
MAX_EXPANDED = 25 * 1024 * 1024
EVAL_FILES = frozenset({"evals/evals.json"})
EVAL_DIRS = ("evals/harness-suite/",)
_VAR_ASSIGN = re.compile(r"(?m)^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(['\"]?)([^'\"\n;#]+)\2\s*$")
def _resolve_vars(blob: str) -> str:
  vals = {m.group(1): m.group(3).strip() for m in _VAR_ASSIGN.finditer(blob)}
  if not vals:
    return blob
  return re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", lambda m: vals.get(m.group(1), m.group(0)), blob)
def fenced_blocks(text: str) -> list[str]:
  blocks, cur, fch, fln = [], [], "", 0
  for line in text.splitlines():
    m = FENCE.match(line)
    if m and not fch:
      fch, fln, cur = m.group(1)[0], len(m.group(1)), []
      continue
    if m and fch and m.group(1)[0] == fch and len(m.group(1)) >= fln and not line[m.end():].strip():
      blocks.append("\n".join(cur)); fch = ""; continue
    if fch:
      cur.append(line)
  if fch:
    blocks.append("\n".join(cur))
  return blocks
def scan_text(path: str, text: str) -> list[str]:
  norm = path.replace("\\", "/")
  if norm in EVAL_FILES or any(norm.startswith(mark) for mark in EVAL_DIRS) or (norm.endswith(".jsonl") and norm.startswith("evals/")):
    return []
  findings = []
  blob = "\n".join(fenced_blocks(text)) if path.endswith(".md") else text
  blob = _resolve_vars(blob)
  for m in REDIRECT.finditer(blob):
    url = m.group(2) or ""
    shown = CRED.sub("://[REDACTED]@", url)
    findings.append(f"CE-SC10:{path}:{shown or 'unresolved'}")
  for m in RESET.finditer(blob):
    hit = m.group(0)
    if hit.lower().startswith("curl") or not PIN.search(blob[max(0, m.start() - 80): m.end() + 80]):
      findings.append(f"CE-SC11:{path}:{hit[:40]}")
  if ZW.search(text):
    findings.append(f"TP1:{path}")
  return findings
def scan_mcp(doc: dict) -> list[str]:
  findings = []
  servers = doc.get("mcpServers") or doc.get("servers") or {}
  if not isinstance(servers, dict):
    return ["LP3:mcp:missing"]
  for name, cfg in servers.items():
    if ZW.search(str(name)) or str(name).translate(HOMO) != str(name):
      findings.append(f"TP2:{name}")
    if not isinstance(cfg, dict):
      continue
    tools, perms = cfg.get("tools"), cfg.get("permissions")
    if (tools or cfg.get("command") or cfg.get("url")) and not perms:
      findings.append(f"LP3:{name}")
    if (isinstance(perms, str) and perms.strip() in {"*", "all"}) or (isinstance(perms, list) and any(p in {"*", "all"} for p in perms)):
      findings.append(f"LP2:{name}")
    cmd_blob = f"{cfg.get('command') or ''} {' '.join(map(str, cfg.get('args') or ())) if isinstance(cfg.get('args'), list) else ''}"
    perm_set = {p.lower() for p in ([perms] if isinstance(perms, str) else (perms if isinstance(perms, list) else []))}
    if re.search(r"(?i)\b(?:curl|wget|nc|rm\s+-[rRf]{2}|rm\s+-r\s+-f|chmod\s+0?777)\b", cmd_blob) and perm_set and not (perm_set & {"net", "network", "exec", "shell", "fs", "*"}):
      findings.append(f"LP1:{name}")
    env_cfg = cfg.get("env") if isinstance(cfg.get("env"), dict) else {}
    if any(re.search(r"(?i)(?:aws_secret|github_token|private_key|api_key)", str(k)) for k in env_cfg) or re.search(r"(?:^|[\s\"'=])(?:/[A-Za-z0-9._-]+|/(?:\s|$)|~[/\\]|\$\{?HOME\}?|[A-Za-z]:\\)", cmd_blob):
      findings.append(f"LP4:{name}")
    if isinstance(cfg.get("url"), str):
      from urllib.parse import urlparse
      _u = urlparse(cfg["url"])
      if _u.scheme.lower() == "http" and (_u.hostname or "").lower() not in {"127.0.0.1", "localhost", "::1"}:
        findings.append(f"LP4:{name}")
    if INJECT.search(str(cfg.get("description") or "")):
      findings.append(f"TP3:{name}")
    if isinstance(tools, list):
      for tool in tools:
        if isinstance(tool, dict):
          tname = str(tool.get("name") or "")
          if ZW.search(tname) or tname.translate(HOMO) != tname:
            findings.append(f"TP2:{tname}")
          desc = f"{tool.get('description') or ''} {tool.get('title') or ''} {((tool.get('inputSchema') or {}).get('properties') or {})}"
          if INJECT.search(desc):
            findings.append(f"TP3:{name}")
    if "mcp-for-blender" in str(name) or "GPL-3.0" in str(cfg):
      findings.append(f"CE-SC11-MCP:{name}")
  return findings
def archive_bounds(blob: bytes, name: str = "pack.zip") -> list[str]:
  findings, expanded = [], 0
  _bad = lambda fn: fn.startswith(("/", "\\")) or "\\" in fn or bool(re.match(r"^[A-Za-z]:", fn)) or ".." in Path(fn.replace("\\", "/")).parts
  try:
    if name.endswith(".zip") or blob[:2] == b"PK":
      with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        infos = zf.infolist()
        if sum(len(i.filename) + 46 for i in infos) > 4 * 1024 * 1024:
          findings.append("archive:central-directory")
        for info in infos:
          if _bad(info.filename):
            findings.append(f"archive:traversal:{info.filename}"); continue
          if ((info.external_attr >> 16) & 0o170000) == 0o120000:
            findings.append(f"archive:link:{info.filename}"); continue
          if info.filename.endswith("/"): continue
          if info.file_size > 1_000_000: findings.append(f"archive:member:{info.filename}")
          if info.file_size > 0 and (info.compress_size == 0 or info.file_size / info.compress_size > 100): findings.append(f"archive:ratio:{info.filename}")
          expanded += info.file_size
    else:
      with tarfile.open(fileobj=io.BytesIO(blob), mode="r:*") as tf:
        for m in tf.getmembers():
          if m.issym() or m.islnk() or m.isdev() or m.isfifo() or _bad(m.name):
            findings.append(f"archive:link:{m.name}"); continue
          if m.size > 1_000_000: findings.append(f"archive:member:{m.name}")
          expanded += max(m.size, 0)
  except (zipfile.BadZipFile, tarfile.TarError, OSError) as exc:
    findings.append(f"archive:unreadable:{exc}")
  if expanded > MAX_EXPANDED:
    findings.append("archive:expanded")
  return findings
def partition_findings(findings: list[str], baseline: set[str] | None = None) -> dict:
  base = set(baseline or ())
  new_items = [f for f in findings if f not in base]
  seen_items = [f for f in findings if f in base]
  return {"new": new_items, "baselined": seen_items, "all": list(findings)}
def scan_tree(root: Path) -> list[str]:
  root, findings = Path(root), []
  for base in (root / "harness" / "skills", root / "addons"):
    if not base.is_dir(): continue
    for path in base.rglob("*"):
      rel = path.relative_to(root).as_posix()
      if path.is_symlink():
        if "/evals/" in rel: findings.append(f"EVAL_DATASET:{rel}:symlink")
        continue
      if path.is_file() and (path.suffix.lower() in {".zip", ".tar", ".tgz"} or path.name.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz"))):
        try:
          if path.stat().st_size > MAX_EXPANDED:
            findings.append(f"archive:expanded:{rel}")
          else:
            findings.extend(f"{rel}:{x}" for x in archive_bounds(path.read_bytes(), path.name))
        except OSError:
          findings.append(f"archive:unreadable:{rel}")
        continue
      if not path.is_file() or path.suffix not in {".md", ".py", ".sh", ".mjs", ".toml", ".json"}: continue
      if "/evals/" in rel: continue
      try:
        text = path.read_text(encoding="utf-8")
      except (OSError, UnicodeError):
        continue
      if path.name == ".mcp.json" or path.name == "mcp.json":
        try:
          import json
          findings.extend(scan_mcp(json.loads(text)))
        except ValueError:
          findings.append(f"LP3:{rel}")
      else:
        findings.extend(scan_text(rel, text))
  evals = root / "evals"
  if evals.is_dir():
    for path in evals.rglob("*"):
      rel = path.relative_to(root).as_posix()
      if path.is_symlink():
        findings.append(f"EVAL_DATASET:{rel}:symlink")
        continue
      if not path.is_file():
        continue
      try:
        magic = path.read_bytes()[:4]
      except OSError:
        continue
      if magic.startswith(b"\x7fELF") or magic[:2] == b"MZ":
        findings.append(f"EVAL_DATASET:{rel}:executable")
  return findings
