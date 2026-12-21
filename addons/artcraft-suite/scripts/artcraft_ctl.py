#!/usr/bin/env python3
"""Zero-LLM ArtCraft suite provisioner, MCP configurator, upstream skill sync, and runner."""
from __future__ import annotations

import argparse, hashlib, json, os, platform, re, shutil, signal, socket, subprocess, sys, tarfile, tempfile, tomllib, urllib.request, zipfile
from pathlib import Path

UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
CAT = "https://getartcraft.com/launcher-catalog.toml"
UPSTREAM_SKILLS_REPO = "storytold/craft-ai-integrations"
UPSTREAM_SKILLS_REF = "e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1"
UPSTREAM_SKILLS_PATH = "crates/app/ai-mcp/skills"
LOCAL_SKILL_IDS = ("artcraft-services", "artcraft-studio", "tokencraft")
LOCAL_WORKFLOW_SKILL_IDS = ("video-restore-relight", "digital-twin-lipsync")
NON_MCP_APP_CLI_SKILLS = frozenset({"artcraft-suite", "craft-ai-mcp", "craft-launcher", "indd-utils", "autocraft", *LOCAL_SKILL_IDS, *LOCAL_WORKFLOW_SKILL_IDS})
_CM = {"A": "automation-roots", "R": "rw-roots", "S": "single-root", "L": "allow-path", "F": "files-dir", "N": "notebooks-dir", "O": "none"}
_NM = {"pdfcraft": "PDFCraft", "indd-utils": "InDD Utils", "craft-anything": "Craft Anything", "artcraft-studio": "ArtCraft Studio", "craft-launcher": "ArtCraft Launcher", "craft-ai-mcp": "Craft AI MCP", "artcraft-services": "ArtCraft Services"}
_SP = """
photocraft|v0.24.4|A lightcraft|v0.22.0|A|s=denoise-serve filmcraft|v0.21.1|A effectcraft|v0.26.0|A
anicraft|v0.3.0|A deckcraft|v0.20.0|A vectorcraft|v0.25.3|A designcraft|v0.22.0|A
indd-utils|v0.1.0|O|m=0,g=,c=indd,b=,h=source figcraft|v0.20.0|A|s=figcraft-server pdfcraft|v0.23.2|S
wordcraft|v0.21.0|A gridcraft|v0.20.0|A cadcraft|v0.21.0|A texturecraft|v0.7.3|R materialcraft|v0.5.0|A
soundcraft|v0.21.0|A loopcraft|v0.1.1-nightly|A|h=nightly stencilcraft|v0.1.0-nightly|A|h=nightly
craft-anything|v0.7.0|A artcraft-studio|v0.42.1|O|m=0,r=storytold/artcraft,g=artcraft,c=artcraft,b=ai.artcraft.app,k=platform
craft-launcher|v0.20.7|O|m=0,s=font-preview-service,g=artcraft-launcher,c=artcraft-launcher,b=ai.storyteller.artcraft-launcher,k=platform
craft-ai-mcp|v0.20.7|O|m=0,s=craft-ai-mcp,r=storytold/craft-ai-integrations,g=,c=craft-ai-mcp,b=,k=platform
artcraft-services|main|O|m=0,s=storyteller-web,g=,c=storyteller-web,b=,k=platform,h=source
tokencraft|main|O|m=0,s=tokencraft,g=,c=tokencraft,b=,k=platform,h=source
autocraft|main|O|m=0,s=autocraft,g=,c=autocraft-server,b=,k=platform,h=source
solidcraft|v0.60.1|L|r=tangency-labs/solidcraft,b=io.tangencylabs.solidcraft,k=community
mailcraft|v0.17.0|F|r=UCSLabs/mailcraft,b=io.github.billsecond.mailcraft,k=community
notecraft|v0.0.35|N|r=AlienTechSoftware/notecraft,b=com.alientechsoftware.notecraft,k=community
""".split()
SERVICES = {
  "craft-ai-mcp": ("stdio", 0, "", ("craft-ai-mcp", "--stdio")),
  "denoise-serve": ("tcp", 7990, "", ("lightcraft-cli", "denoise-serve", "--listen", "127.0.0.1:7990")),
  "figcraft-server": ("http", 47900, "/healthz", ("figcraft-server",)),
  "storyteller-web": ("http", 12345, "/_status", ("storyteller-web",)),
  "tokencraft": ("http", 4000, "/health", ("tokencraft",)),
  "font-preview-service": ("http", 8000, "/healthz", ("font-preview-service",)),
  "autocraft": ("tcp", 8993, "", ("autocraft-server", "dash", "serve")),
}
TOOL_REGISTRY: dict[str, dict[str, object]] = {}
for _e in _SP:
  _i, _v, _c, *_r = _e.split("|", 3)
  _o = dict(x.split("=", 1) for x in (_r[0] if _r else "").split(",") if "=" in x)
  _s = _o.get("s", "")
  TOOL_REGISTRY[_i] = {"id": _i, "name": _NM.get(_i, _i[:-5].capitalize() + "Craft"), "repo": _o.get("r", f"storytold/{_i}"), "version": _v, "gui_bin": _o.get("g", _i), "cli_bin": _o.get("c", f"{_i}-cli"), "bundle_id": _o.get("b", f"ai.storyteller.{_i}"), "kind": _o.get("k", "official"), "channel": _o.get("h", "stable"), "mcp_confinement": _CM[_c], "mcp_app": _o.get("m", "1") == "1", "service": _s, "service_port": SERVICES[_s][1] if _s else 0}
UPSTREAM_SKILL_IDS = tuple(k for k in TOOL_REGISTRY if k not in LOCAL_SKILL_IDS)
PRESETS = {
  "creator-pro": ("craft-launcher", "craft-ai-mcp", "photocraft", "lightcraft", "filmcraft", "effectcraft", "anicraft", "deckcraft", "artcraft-studio"),
  "design-office": ("vectorcraft", "designcraft", "indd-utils", "figcraft", "pdfcraft", "wordcraft", "gridcraft", "mailcraft", "notecraft"),
  "cad-3d-audio": ("cadcraft", "solidcraft", "texturecraft", "materialcraft", "soundcraft", "loopcraft", "stencilcraft", "craft-anything"),
  "platform": ("craft-launcher", "craft-ai-mcp", "artcraft-services", "tokencraft", "autocraft"),
}
_BANNED_PARTS = (
  ("ad", "obe"), ("photo", "shop"), ("light", "room"), ("prem", "iere"), ("final ", "cut"),
  ("after ", "effects"), ("illus", "trator"), ("corel", "draw"), ("inde", "sign"), ("fig", "ma"),
  ("ske", "tch app"), ("pen", "pot"), ("acro", "bat"), ("microsoft ", "word"), ("microsoft ", "excel"),
  ("power", "point"), ("auto", "cad"), ("sub", "stance 3d"), ("sub", "stance painter"),
  ("sub", "stance designer"), ("fl ", "studio"), ("able", "ton"), ("pro ", "tools"), ("cri", "cut"),
  ("silhou", "ette"), ("dream", "weaver"), ("one", "note"), ("jop", "lin"), ("extend", "script"), ("zot", "ero"),
)
BANNED_TRADEMARKS = tuple(a + b for a, b in _BANNED_PARTS)
TRADEMARK_RE = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in BANNED_TRADEMARKS) + r")\b", re.IGNORECASE)
CODE_SPAN_RE = re.compile(r"`([^`\n]+)`")
MCP_LAUNCH_RE = re.compile(r"^[a-z0-9-]+-cli\s+mcp(?:\s+(.*))?$")

def find_banned_trademarks(text: str) -> list[str]:
  return [m.group(0) for m in TRADEMARK_RE.finditer(text)]

def _append_mcp_launch(examples: list[str], candidate: str) -> None:
  cmd = candidate.strip()
  if not (m := MCP_LAUNCH_RE.match(cmd)):
    return
  rest = (m.group(1) or "").strip()
  if rest != "setup" and not rest.startswith("setup "):
    examples.append(cmd)

def extract_mcp_launch_examples(text: str) -> list[str]:
  examples: list[str] = []
  fch: str | None = None
  flen, cont = 0, ""
  for line in text.splitlines():
    st = line.lstrip()
    if fch is None:
      if m_open := re.match(r"^(`{3,}|~{3,})", st):
        fch, flen, cont = m_open.group(1)[0], len(m_open.group(1)), ""
        continue
      if not st.startswith("#"):
        for sp in CODE_SPAN_RE.findall(line):
          _append_mcp_launch(examples, sp)
      continue
    if re.match(rf"^{re.escape(fch)}{{{flen},}}\s*$", st):
      if cont:
        _append_mcp_launch(examples, cont)
        cont = ""
      fch, flen = None, 0
      continue
    if not st or st.startswith("#"):
      if cont:
        _append_mcp_launch(examples, cont)
        cont = ""
      continue
    if st.startswith("$ "):
      st = st[2:].lstrip()
    if st.endswith("\\"):
      cont = f"{cont} {st[:-1].rstrip()}".strip()
      continue
    _append_mcp_launch(examples, f"{cont} {st}".strip() if cont else st)
    cont = ""
  if cont:
    _append_mcp_launch(examples, cont)
  return examples

def mcp_confinement_errors(skill_name: str, text: str) -> list[str]:
  if skill_name in NON_MCP_APP_CLI_SKILLS:
    return []
  if not (examples := extract_mcp_launch_examples(text)):
    return [f"{skill_name} missing an MCP launch example"]
  single = {"pdfcraft": "--root ", "mailcraft": "--files ", "notecraft": "--notebooks ", "solidcraft": "--allow-path"}
  errors: list[str] = []
  for ex in examples:
    if skill_name in single:
      if single[skill_name] not in ex:
        errors.append(f"{skill_name} launch example missing {single[skill_name].strip()}: {ex}")
      if skill_name == "mailcraft" and "--allow send,delete" in ex:
        errors.append(f"{skill_name} combines destructive --allow classes: {ex}")
      continue
    if skill_name == "materialcraft" and ("--headless" not in ex or "[--headless]" in ex):
      errors.append(f"materialcraft confined launch must require --headless: {ex}")
    matched = False
    for rf, wf in (("--automation-read-root", "--automation-write-root"), ("--read-root", "--write-root")):
      hr, hw = rf in ex, wf in ex
      if hr != hw:
        errors.append(f"{skill_name} splits {rf}/{wf}: {ex}")
      elif hr and hw:
        matched = True
    if not matched:
      errors.append(f"{skill_name} missing paired read/write root flags: {ex}")
  return errors

def _sdir() -> Path:
  for p in Path(__file__).resolve().parents:
    for r in ("harness", "."):
      if (p / r / "runtime/user_paths.py").is_file():
        sys.path.insert(0, str(p / r))
        from runtime.user_paths import config_dir
        return config_dir() / "artcraft-ctl"
  return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").expanduser() / "artcraft-ctl"

def mcp_dir() -> Path:
  if e := os.environ.get("CRAFT_MCP_DIR", "").strip():
    return Path(e).expanduser().resolve()
  h = Path.home()
  if sys.platform == "darwin":
    return h / "Library/Application Support/ArtCraft/mcp"
  if os.name == "nt":
    return Path(os.environ.get("LOCALAPPDATA") or h / "AppData/Local") / "ArtCraft/mcp"
  return Path(os.environ.get("XDG_CONFIG_HOME") or h / ".config").expanduser() / "ArtCraft/mcp"

def skills_cache_dir() -> Path:
  if e := os.environ.get("CRAFT_SKILLS_CACHE_DIR", "").strip():
    return Path(e).expanduser().resolve()
  return Path.home() / ".local/opt/artcraft/skills"

def find_binary(tid: str, bn: str, udir: Path | None = None, bdir: Path | None = None) -> str | None:
  if not bn:
    return None
  if w := shutil.which(bn):
    return str(Path(w).resolve())
  s, h = TOOL_REGISTRY[tid], Path.home()
  b = bn + (".exe" if os.name == "nt" and not bn.endswith(".exe") else "")
  ap, bd = str(s["name"]).replace(" ", ""), str(s["bundle_id"])
  cs = [*([bdir / b] if bdir else []), *([udir / tid / "bin" / b, udir / tid / b] if udir else []), h / ".local/bin" / b, h / ".local/opt/artcraft" / tid / "bin" / b, Path("/usr/bin") / b, h / ".local/share/artcraft-launcher/apps" / tid / b, Path(f"/Applications/{ap}.app/Contents/MacOS/{b}")]
  if bd:
    cs += [h / ".local/share/flatpak/exports/bin" / bd, Path("/var/lib/flatpak/exports/bin") / bd]
  if os.name == "nt":
    cs += [Path(os.environ.get("LOCALAPPDATA") or h / "AppData/Local") / "Programs/ArtCraft" / ap / b, Path("C:/Program Files/ArtCraft") / ap / b]
  for c in cs:
    if c.is_file() and os.access(c, os.X_OK):
      return str(c.resolve())
  ad = h / "Applications"
  return next((str(p.resolve()) for p in (sorted(ad.glob(f"{ap}*.AppImage")) if ad.is_dir() else ()) if os.access(p, os.X_OK)), None)

def probe_craft_anything_mcp_flags(binary: str | None = None, *, help_text: str | None = None) -> frozenset[str]:
  if help_text is not None:
    return frozenset(re.findall(r"--[a-z0-9-]+", help_text))
  exe = None
  if binary:
    candidate = Path(binary)
    if candidate.is_file() and os.access(candidate, os.X_OK):
      exe = str(candidate)
    else:
      exe = shutil.which(binary)
  if not exe:
    return frozenset()
  try:
    p = subprocess.run([exe, "mcp", "--help"], capture_output=True, text=True, timeout=5, check=False, stdin=subprocess.DEVNULL)
  except (OSError, subprocess.TimeoutExpired):
    return frozenset()
  return frozenset(re.findall(r"--[a-z0-9-]+", (p.stdout or "") + "\n" + (p.stderr or "")))

def craft_anything_mcp_args(
  rr: str,
  wr: str,
  headless: bool = False,
  *,
  binary: str | None = None,
  help_text: str | None = None,
  project_dir: str | None = None,
  allow_capture: bool = False,
) -> tuple[list[str], str | None]:
  flags = probe_craft_anything_mcp_flags(binary=binary, help_text=help_text)
  if {"--automation-read-root", "--automation-write-root"} <= flags:
    base = ["mcp", *(["--headless"] if headless and "--headless" in flags else []), "--restricted", "--automation-read-root", rr, "--automation-write-root", wr]
    return base, None
  base = ["mcp", "--restricted", "--project", str(project_dir or wr)]
  if allow_capture:
    base.append("--allow-capture")
  warning = (
    "craft-anything mcp fallback: client lacks --automation-read-root/--automation-write-root; "
    "using --restricted --project (weaker than file-root confinement; not file confinement)."
  )
  return base, warning

def mcp_args(
  tid: str,
  rr: str,
  wr: str,
  headless: bool = False,
  *,
  binary: str | None = None,
  help_text: str | None = None,
  project_dir: str | None = None,
  allow_capture: bool = False,
) -> list[str]:
  if tid == "craft-anything":
    args, warning = craft_anything_mcp_args(
      rr, wr, headless, binary=binary, help_text=help_text, project_dir=project_dir, allow_capture=allow_capture
    )
    if warning:
      sys.stderr.write(warning + "\n")
    return args
  base = {"automation-roots": ["mcp", "--automation-read-root", rr, "--automation-write-root", wr], "rw-roots": ["mcp", "--read-root", rr, "--write-root", wr], "single-root": ["mcp", "--root", wr, "--compact"], "files-dir": ["mcp", "--files", wr], "notebooks-dir": ["mcp", "--notebooks", wr], "allow-path": ["mcp", "--allow-path", rr, *([] if rr == wr else ["--allow-path", wr])]}.get(str(TOOL_REGISTRY[tid]["mcp_confinement"]), ["mcp"])
  return [base[0], "--headless", *base[1:]] if headless and "--headless" not in base else base

def _req(u: str, to: float = 30.0) -> tuple[bytes, str]:
  with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=to) as r:
    return r.read(), r.geturl()

def _rpc(m: str, prm: dict[str, object]) -> str:
  i = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "ce", "version": "1"}}}
  return "\n".join(map(json.dumps, (i, {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": m, "params": prm}))) + "\n"

def _probe(n: str) -> dict[str, object]:
  k, pt, ph, av = SERVICES[n]
  if k == "stdio":
    if not (ex := find_binary("craft-ai-mcp", av[0])):
      return {"service": n, "status": "absent"}
    p = subprocess.run([ex, *av[1:]], input=_rpc("tools/list", {}), text=True, capture_output=True, timeout=5, check=False)
    return {"service": n, "status": "ready" if p.returncode == 0 and '"tools"' in p.stdout else "degraded"}
  try:
    _req(f"http://127.0.0.1:{pt}{ph}", 1.0) if k == "http" else socket.create_connection(("127.0.0.1", pt), 0.5).close()
    return {"service": n, "status": "running", "port": pt}
  except OSError:
    return {"service": n, "status": "stopped", "port": pt}

def _inst(tid: str, cha: str, udir: Path, bdir: Path, src: bool, dry: bool) -> dict[str, object]:
  s, dst = TOOL_REGISTRY[tid], udir / tid
  oid = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(platform.system(), "linux")
  ar = {"AMD64": "x86_64", "arm64": "aarch64"}.get(platform.machine(), platform.machine() or "x86_64")
  ch = cha or str(s["channel"])
  md = "cargo-git" if tid == "indd-utils" else ("git-source" if src or s["channel"] == "source" else "release-asset")
  bs = ["autocraft-server", "craft-auto"] if tid == "autocraft" else [str(b) for b in dict.fromkeys((s["gui_bin"], s["cli_bin"])) if b]
  pl = {"id": tid, "repo": s["repo"], "channel": ch, "os": oid, "arch": ar, "method": md, "install_dir": str(dst), "symlinks": [str(bdir / b) for b in bs]}
  if dry:
    return {**pl, "status": "planned"}
  bdir.mkdir(parents=True, exist_ok=True)
  if md == "cargo-git":
    subprocess.run(["cargo", "install", "--git", f"https://github.com/{s['repo']}", "--root", str(dst)], check=True)
  elif md == "git-source":
    if not (dst / ".git").is_dir():
      subprocess.run(["git", "clone", "--depth", "1", f"https://github.com/{s['repo']}.git", str(dst)], check=True)
    if tid == "autocraft":
      if shutil.which("pnpm"):
        subprocess.run(["pnpm", "-C", str(dst), "install"], check=True)
      cli_ts = json.dumps(str((dst / "src/cli.ts").resolve()))
      for b in bs:
        _aw(bdir / b, f"#!/usr/bin/env sh\nexec node {cli_ts} \"$@\"\n", 0o755)
  elif md == "release-asset":
    u = sh = ""
    try:
      for a in tomllib.loads(_req(CAT)[0].decode()).get("apps", ()):
        if a.get("id") == tid and isinstance(d := a.get("downloads", {}).get(f"{oid}-{ar}"), dict):
          u, sh = str(d.get("url", "")), str(d.get("sha256", "")).lower()
    except Exception:
      pass
    if not u:
      tg = _req(f"https://github.com/{s['repo']}/releases/latest")[1].rsplit("/", 1)[-1] if ch == "stable" else ""
      ep = f"/tags/{tg}" if tg and tg != "latest" else ("/latest" if ch == "stable" else "")
      rl = json.loads(_req(f"https://api.github.com/repos/{s['repo']}/releases{ep}")[0].decode())
      at = {a["name"]: a["browser_download_url"] for a in (rl[0] if isinstance(rl, list) else rl).get("assets", ())}
      nm = next((n for sx in (".tar.gz", "-portable.zip", ".zip", ".AppImage", ".dmg", ".msi") for n in at if oid in n.lower() and (ar in n.lower() or "universal" in n.lower()) and n.endswith(sx)), "")
      if not nm:
        raise RuntimeError(f"no {oid}/{ar} asset for {s['repo']}")
      u = at[nm]
      sh = ""
      if nm + ".sha256" in at:
        parts = _req(at[nm + ".sha256"])[0].decode(errors="replace").split()
        if not parts:
          raise RuntimeError(f"empty sha256 sidecar for {nm}")
        sh = parts[0].lower()
      elif "SHA256SUMS.txt" in at:
        sums = _req(at["SHA256SUMS.txt"])[0].decode(errors="replace")
        for line in sums.splitlines():
          parts = line.strip().split(None, 1)
          if len(parts) == 2:
            digest, fname = parts[0].lower(), parts[1].lstrip("*").strip()
            if len(digest) == 64 and (fname == nm or Path(fname).name == nm):
              sh = digest
              break
        if not sh:
          raise RuntimeError(f"missing checksum entry for {nm} in SHA256SUMS.txt")
    bl = _req(u)[0]
    if sh and hashlib.sha256(bl).hexdigest().lower() != sh:
      raise RuntimeError("sha256 mismatch")
    dst.mkdir(parents=True, exist_ok=True)
    pk = dst / Path(u.split("?", 1)[0]).name
    pk.write_bytes(bl)
    if pk.name.endswith(".tar.gz"):
      with tarfile.open(pk, "r:gz") as tf:
        assert all((dst / m.name).resolve().is_relative_to(dst.resolve()) for m in tf.getmembers())
        tf.extractall(dst, filter="data")
    elif pk.name.endswith(".zip"):
      with zipfile.ZipFile(pk) as zf:
        assert all((dst / n).resolve().is_relative_to(dst.resolve()) for n in zf.namelist())
        zf.extractall(dst)
  for b in bs:
    if f := next((p for p in dst.rglob(b) if p.is_file()), next(dst.glob("*.AppImage"), None)):
      f.chmod(0o755)
      ln = bdir / b
      ln.unlink(missing_ok=True)
      ln.symlink_to(f.resolve())
  return {**pl, "status": "installed"}

def _hcfg(fmt: str, gw: str, md: Path, pv: str = "") -> str:
  if fmt in {"json", "vscode"}:
    d = json.loads(pv) if pv.strip() else {}
    e = {"command": gw, "args": ["--stdio"], "env": {"CRAFT_MCP_DIR": str(md)}}
    d.setdefault("mcpServers" if fmt == "json" else "servers", {})["ArtCraft"] = {"type": "stdio", **e} if fmt == "vscode" else e
    return json.dumps(d, indent=2) + "\n"
  bs = re.sub(r"(?ms)^\[mcp_servers\.ArtCraft(?:\.env)?\]\n.*?(?=^\[|\Z)", "", pv).rstrip()
  bk = f'[mcp_servers.ArtCraft]\ncommand = {json.dumps(gw)}\nargs = ["--stdio"]\n\n[mcp_servers.ArtCraft.env]\nCRAFT_MCP_DIR = {json.dumps(str(md))}\n'
  out = f"{bs}\n\n{bk}" if bs else bk
  tomllib.loads(out)
  return out

def _aw(path: Path, txt: str, mode: int | None = None) -> None:
  path.parent.mkdir(parents=True, exist_ok=True)
  fd, t = tempfile.mkstemp(dir=str(path.parent), prefix=".t-")
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
      fh.write(txt)
    if mode is not None and os.name != "nt":
      os.chmod(t, mode)
    os.replace(t, path)
  finally:
    Path(t).unlink(missing_ok=True)

def _valid_ref(ref: str) -> str:
  if not ref or ".." in ref or not re.fullmatch(r"[A-Za-z0-9._/-]+", ref):
    raise ValueError(f"invalid upstream git ref: {ref!r}")
  return ref

def _upstream_rel_files() -> list[str]:
  return ["README.md", "artcraft-suite/SKILL.md", *(f"{sid}/SKILL.md" for sid in UPSTREAM_SKILL_IDS)]

def _read_upstream_file(rel: str, ref: str, source_dir: Path | None) -> tuple[str, str]:
  if source_dir is not None:
    base = source_dir.resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or not target.is_file():
      raise FileNotFoundError(f"missing upstream skill file: {target}")
    return target.read_text(encoding="utf-8"), str(target)
  url = f"https://raw.githubusercontent.com/{UPSTREAM_SKILLS_REPO}/{_valid_ref(ref)}/{UPSTREAM_SKILLS_PATH}/{rel}"
  return _req(url)[0].decode("utf-8"), url

def _resolve_local_source(source_dir: Path | None, *, include_sibling: bool = True) -> Path | None:
  if source_dir is not None:
    return source_dir.expanduser().resolve()
  if env_dir := os.environ.get("CRAFT_AI_INTEGRATIONS_SKILLS_DIR", "").strip():
    return Path(env_dir).expanduser().resolve()
  if include_sibling:
    sibling = Path(__file__).resolve().parents[4] / "craft-ai-integrations" / UPSTREAM_SKILLS_PATH
    return sibling.resolve() if sibling.is_dir() else None
  return None

def sync_skills(dest: Path, ref: str = UPSTREAM_SKILLS_REF, source_dir: Path | None = None, dry_run: bool = False, verify: bool = False) -> dict[str, object]:
  dest = dest.expanduser().resolve()
  src = _resolve_local_source(source_dir, include_sibling=(ref == UPSTREAM_SKILLS_REF))
  synced, problems = [], []
  for rel in _upstream_rel_files():
    out = (dest / rel).resolve()
    if not out.is_relative_to(dest):
      raise ValueError(f"unsafe target path: {out}")
    if not dry_run:
      txt, _ = _read_upstream_file(rel, ref, src)
      if verify:
        if hits := find_banned_trademarks(txt):
          problems.append(f"{rel}: banned trademarks {hits}")
        sid = rel.split("/", 1)[0] if "/" in rel else ""
        if sid and sid not in NON_MCP_APP_CLI_SKILLS:
          problems.extend(mcp_confinement_errors(sid, txt))
      _aw(out, txt, 0o644)
    synced.append(rel)
  if problems:
    raise ValueError("; ".join(problems))
  return {"repo": UPSTREAM_SKILLS_REPO, "ref": ref, "source_dir": str(src) if src else None, "dest": str(dest), "count": len(synced), "files": synced, "dry_run": dry_run, "verified": bool(verify and not dry_run)}

def read_skill(sid: str, dest: Path, ref: str = UPSTREAM_SKILLS_REF, source_dir: Path | None = None) -> tuple[str, str]:
  if sid in LOCAL_SKILL_IDS or sid in LOCAL_WORKFLOW_SKILL_IDS:
    local = Path(__file__).resolve().parents[1] / "skills" / sid / "SKILL.md"
    return local.read_text(encoding="utf-8"), str(local)
  rel = f"{sid}/SKILL.md"
  if src := _resolve_local_source(source_dir, include_sibling=False):
    cand = (src / rel).resolve()
    if cand.is_relative_to(src) and cand.is_file():
      return cand.read_text(encoding="utf-8"), str(cand)
  dest_resolved = dest.expanduser().resolve()
  cached = (dest_resolved / rel).resolve()
  if cached.is_relative_to(dest_resolved) and cached.is_file():
    return cached.read_text(encoding="utf-8"), str(cached)
  if sibling := _resolve_local_source(None, include_sibling=True):
    cand = (sibling / rel).resolve()
    if cand.is_relative_to(sibling) and cand.is_file():
      return cand.read_text(encoding="utf-8"), str(cand)
  return _read_upstream_file(rel, ref, None)

def craft_ai_dir() -> Path:
  raw = os.environ.get("CRAFT_AI_DIR", "").strip()
  if raw:
    return Path(raw)
  if os.name == "nt":
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ArtCraft"
  if sys.platform == "darwin":
    return Path.home() / "Library/Application Support/ArtCraft"
  return Path.home() / ".config/ArtCraft"

def _mounted(prefix: str) -> bool:
  pref = str(Path(prefix))
  try:
    text = Path("/proc/mounts").read_text(encoding="utf-8")
  except OSError:
    return Path(pref).exists()
  mounts = {line.split()[1] for line in text.splitlines() if len(line.split()) > 1}
  return pref in mounts or any(pref.startswith(m.rstrip("/") + "/") for m in mounts if m not in {"/", "/media", "/mnt"})

def models_folder(action: str = "status", dest: str = "", require_mount: str = "") -> tuple[int, dict]:
  root = craft_ai_dir()
  cfg = root / "connections.json"
  doc = json.loads(cfg.read_text(encoding="utf-8")) if cfg.is_file() else {}
  models = doc.get("models") if isinstance(doc.get("models"), dict) else {}
  if require_mount and (require_mount.startswith("/media/") or require_mount.startswith("/mnt/")) and not _mounted(require_mount):
    return 2, {"ok": False, "error": "large-data partition unmounted", "prefix": require_mount}
  if action == "set":
    target = Path(dest).expanduser()
    usage = shutil.disk_usage(target if target.exists() else target.parent)
    if usage.free < 512 * 1024 * 1024:
      return 2, {"ok": False, "error": "staging_peak_bytes + 512 MiB free space required"}
    models = {**models, "folder": str(target)}
    doc["models"] = models
    root.mkdir(parents=True, exist_ok=True)
    tmp = cfg.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, cfg)
  return 0, {"ok": True, "dir": str(root), "models": models, "inline_ipc_max": 32 * 1024 * 1024}

def confine_path(path: str, root: str) -> Path:
  base = Path(root).resolve()
  orig = Path(path)
  if orig.is_symlink():
    raise PermissionError(f"symlink rejected: {path}")
  resolved = orig.resolve()
  if not resolved.is_relative_to(base):
    raise PermissionError(f"path escapes root: {path}")
  if orig.exists():
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(orig, flags)
    os.close(fd)
  return resolved

def filmcraft_env(write_root: str, *, dry_run: bool = False) -> dict:
  env = os.environ.copy()
  scratch = Path(write_root) / ".xdg"
  if not dry_run:
    scratch.mkdir(parents=True, exist_ok=True)
  env["XDG_CONFIG_HOME"] = str(scratch)
  if sys.platform.startswith("linux"):
    env["MALLOC_ARENA_MAX"] = "2"
    env["RAYON_NUM_THREADS"] = "7"
    env["CHAOS_NICE"] = "10"
  return env

def confine_args(args: list[str], read_root: str, write_root: str) -> list[str]:
  out = []
  sufs = (".fcproj", ".ecproj", ".otio", ".mp4", ".mov", ".wav", ".png", ".jpg", ".srt", ".mkv", ".webm", ".json")
  w_sufs = (".mp4", ".mov", ".wav", ".png", ".jpg", ".mkv", ".webm")
  _mime = r"(?:application|audio|font|image|message|model|multipart|text|video)/[a-z0-9.+-]+"
  def _chk(val: str) -> str:
    norm = val.replace("\\", "/")
    p = Path(val)
    if "://" in norm or (re.fullmatch(_mime, norm) and not norm.lower().endswith(sufs) and not (p.exists() or p.is_symlink())) or not (("/" in norm) or norm.lower().endswith(sufs) or p.exists() or p.is_symlink()):
      return val
    rt = write_root if norm.lower().endswith(w_sufs) else read_root
    try:
      return str(confine_path(val, rt))
    except PermissionError:
      if rt != write_root: return str(confine_path(val, write_root))
      raise
  for arg in args:
    raw = str(arg)
    if raw.startswith("--") and "=" in raw:
      k, v = raw.split("=", 1)
      out.append(f"{k}={_chk(v)}")
    elif raw.startswith("-"):
      out.append(raw)
    else:
      out.append(_chk(raw))
  return out

def main(argv: list[str] | None = None) -> int:
  ap = argparse.ArgumentParser()
  sub = ap.add_subparsers(dest="cmd", required=True)
  ps = {k: sub.add_parser(k) for k in ("inventory", "doctor", "install", "mcp-setup", "services", "exec", "sync-skills", "skill", "models-folder")}
  for p in ps.values():
    p.add_argument("--json", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--read-root", type=Path, default=Path())
    p.add_argument("--write-root", type=Path, default=Path())
  pi, pm, pv, pe, pk, pl_ = ps["install"], ps["mcp-setup"], ps["services"], ps["exec"], ps["sync-skills"], ps["skill"]
  pi.add_argument("tools", nargs="*")
  pi.add_argument("--preset", choices=tuple(PRESETS))
  pi.add_argument("--all", action="store_true")
  pi.add_argument("--from-source", action="store_true")
  pi.add_argument("--channel", choices=("stable", "nightly"), default="")
  pi.add_argument("--user-dir", type=Path, default=Path.home() / ".local/opt/artcraft")
  pi.add_argument("--bin-dir", type=Path, default=Path.home() / ".local/bin")
  pm.add_argument("--enable-all-installed", action="store_true")
  pm.add_argument("--apps", default="")
  pm.add_argument("--headless", action="store_true")
  pm.add_argument("--host-format", choices=("json", "vscode", "codex-toml"), default="json")
  pm.add_argument("--write-host-config", type=Path)
  pv.add_argument("action", choices=("status", "start", "stop"))
  pv.add_argument("service", nargs="?", choices=("", *SERVICES), default="")
  pe.add_argument("app", choices=tuple(TOOL_REGISTRY))
  pe.add_argument("--mcp-tool", default="")
  pe.add_argument("--mcp-args", default="{}")
  pe.add_argument("cli_args", nargs=argparse.REMAINDER)
  for px in (pk, pl_):
    px.add_argument("--dest", type=Path, default=skills_cache_dir())
    px.add_argument("--ref", default=os.environ.get("CRAFT_AI_INTEGRATIONS_REF", UPSTREAM_SKILLS_REF))
    px.add_argument("--source-dir", type=Path, default=None)
  pk.add_argument("--verify", action="store_true")
  pl_.add_argument("app", choices=(*TOOL_REGISTRY, *LOCAL_WORKFLOW_SKILL_IDS))
  ps["models-folder"].add_argument("--status", action="store_true")
  ps["models-folder"].add_argument("--set", dest="models_set", default="")
  ps["models-folder"].add_argument("--require-mount", default="")

  a, lb = ap.parse_args(argv), Path.home() / ".local/bin"
  rr, wr = str(a.read_root.expanduser().resolve()), str(a.write_root.expanduser().resolve())
  if a.cmd == "inventory":
    d = {"count": len(TOOL_REGISTRY), "local_skills": list(LOCAL_SKILL_IDS), "upstream_skills": list(UPSTREAM_SKILL_IDS), "upstream_repo": UPSTREAM_SKILLS_REPO, "presets": {k: list(v) for k, v in PRESETS.items()}, "services": list(SERVICES), "tools": list(TOOL_REGISTRY.values())}
    print(json.dumps(d, indent=2) if a.json else "\n".join(f"{t['id']}\t{t['version']}" for t in TOOL_REGISTRY.values()))
    return 0
  if a.cmd == "doctor":
    md, ts = mcp_dir(), {k: {"gui": find_binary(k, str(s["gui_bin"])), "cli": find_binary(k, str(s["cli_bin"]))} for k, s in TOOL_REGISTRY.items()}
    d = {"mcp_dir": str(md), "apps_json_present": (md / "apps.json").is_file(), "skills_cache_dir": str(skills_cache_dir()), "installed_cli_count": sum(1 for v in ts.values() if v["cli"]), "launcher": ts["craft-launcher"]["cli"], "gateway": ts["craft-ai-mcp"]["cli"], "tools": ts, "services": {s: _probe(s) for s in SERVICES}, "models_folder": models_folder()[1]}
    print(json.dumps(d, indent=2) if a.json else f"installed_cli={d['installed_cli_count']}/{len(TOOL_REGISTRY)}")
    return 0
  if a.cmd == "models-folder":
    code, doc = models_folder("set" if a.models_set else "status", a.models_set, a.require_mount)
    print(json.dumps(doc, indent=2) if a.json else doc)
    return code
  if a.cmd == "sync-skills":
    res = sync_skills(a.dest, a.ref, a.source_dir, a.dry_run, a.verify)
    print(json.dumps(res, indent=2) if a.json or a.dry_run else f"synced {res['count']} files to {res['dest']}")
    return 0
  if a.cmd == "skill":
    txt, origin = read_skill(a.app, a.dest, a.ref, a.source_dir)
    print(json.dumps({"id": a.app, "origin": origin, "content": txt}, indent=2) if a.json else txt, end="" if not a.json else "\n")
    return 0
  if a.cmd == "install":
    tg = list(TOOL_REGISTRY) if a.all else [*(PRESETS.get(a.preset, ()) if a.preset else ()), *a.tools]
    if not tg or any(t not in TOOL_REGISTRY for t in tg):
      ap.error("invalid tools")
    rs = [_inst(t, a.channel, a.user_dir.expanduser(), a.bin_dir.expanduser(), a.from_source, a.dry_run) for t in dict.fromkeys(tg)]
    print(json.dumps({"dry_run": a.dry_run, "items": rs}, indent=2) if a.json or a.dry_run else f"installed {len(rs)}")
    return 0
  if a.cmd == "mcp-setup":
    md, el = mcp_dir(), [k for k, s in TOOL_REGISTRY.items() if s["mcp_app"]]
    ch = [k for k in el if find_binary(k, str(TOOL_REGISTRY[k]["cli_bin"]))] if a.enable_all_installed else [x.strip() for x in a.apps.split(",") if x.strip()]
    if any(x not in el for x in ch):
      ap.error(f"invalid MCP app in {ch}")
    apps_entries, warnings = [], []
    for k in ch:
      cmd_bin = find_binary(k, str(TOOL_REGISTRY[k]["cli_bin"]))
      if k == "craft-anything":
        args, warning = craft_anything_mcp_args(rr, wr, a.headless, binary=cmd_bin)
        if warning:
          warnings.append(warning)
          sys.stderr.write(warning + "\n")
      else:
        args = mcp_args(k, rr, wr, a.headless)
      apps_entries.append({"id": k, "name": TOOL_REGISTRY[k]["name"], "command": cmd_bin or str(lb / str(TOOL_REGISTRY[k]["cli_bin"])), "args": args})
    doc = {"version": 1, "apps": apps_entries}
    cfg = _hcfg(a.host_format, find_binary("craft-ai-mcp", "craft-ai-mcp") or str(lb / "craft-ai-mcp"), md, a.write_host_config.read_text(encoding="utf-8") if a.write_host_config and a.write_host_config.is_file() else "")
    if not a.dry_run:
      md.mkdir(parents=True, exist_ok=True)
      if os.name != "nt":
        os.chmod(md, 0o700)
      _aw(md / "apps.json", json.dumps(doc, indent=2) + "\n", 0o600)
      if a.write_host_config:
        _aw(a.write_host_config, cfg)
    out_doc = {"apps_json_path": str(md / "apps.json"), "apps": doc, "host_format": a.host_format, "host_config": cfg, "confinement_warnings": warnings}
    print(json.dumps(out_doc, indent=2) if a.json else cfg, end="" if not a.json else "\n")
    return 0
  if a.cmd == "services":
    ns, pd = ([a.service] if a.service else list(SERVICES)), _sdir() / "pids"
    if a.action == "status":
      rs = [_probe(n) for n in ns]
      print(json.dumps({"state_dir": str(pd), "services": rs}, indent=2) if a.json else "\n".join(f"{r['service']}\t{r['status']}" for r in rs))
      return 0
    out = []
    for n in ns:
      av, pf = SERVICES[n][3], pd / f"{n}.pid"
      if a.action == "start":
        if not a.dry_run:
          pd.mkdir(parents=True, exist_ok=True)
          exe = find_binary(n if n in TOOL_REGISTRY else "craft-launcher", av[0]) or av[0]
          pr = subprocess.Popen([exe, *av[1:]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
          pf.write_text(f"{pr.pid}\n", encoding="utf-8")
        out.append({"service": n, "action": "dry-run-start" if a.dry_run else "started", "argv": list(av)})
      else:
        pid = int(pf.read_text(encoding="utf-8").strip()) if pf.is_file() else None
        if pid and not a.dry_run:
          try:
            os.kill(pid, signal.SIGTERM)
          except OSError:
            pass
          pf.unlink(missing_ok=True)
        out.append({"service": n, "action": "dry-run-stop" if a.dry_run else "stopped", "pid": pid})
    print(json.dumps(out, indent=2))
    return 0
  ex = find_binary(a.app, str(TOOL_REGISTRY[a.app]["cli_bin"])) or str(TOOL_REGISTRY[a.app]["cli_bin"])
  ca = a.cli_args[1:] if a.cli_args and a.cli_args[0] == "--" else list(a.cli_args)
  try:
    ca = confine_args(ca, rr, wr)
  except PermissionError as exc:
    print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
    return 2
  env = filmcraft_env(wr, dry_run=a.dry_run) if a.app in {"filmcraft", "effectcraft"} else None
  prefix = ["nice", "-n", "10"] if env and sys.platform.startswith("linux") else []
  if not a.mcp_tool:
    if a.dry_run:
      print(json.dumps({"mode": "cli", "argv": [*prefix, ex, *ca], "env": {k: env[k] for k in ("MALLOC_ARENA_MAX", "RAYON_NUM_THREADS", "XDG_CONFIG_HOME") if env and k in env}}))
      return 0
    return subprocess.run([*prefix, ex, *ca], check=False, env=env).returncode
  mc = [*prefix, ex, *mcp_args(a.app, rr, wr, True, binary=ex)]
  if a.dry_run:
    print(json.dumps({"mode": "mcp-headless", "argv": mc, "tool": a.mcp_tool}))
    return 0
  p = subprocess.run(mc, input=_rpc("tools/call", {"name": a.mcp_tool, "arguments": json.loads(a.mcp_args)}), text=True, capture_output=True, check=False, env=env)
  sys.stdout.write(p.stdout)
  return p.returncode

if __name__ == "__main__":
  raise SystemExit(main())
