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
EVAL_MARK = ("evals/evals.json", "evals/harness-suite/")


def fenced_blocks(text: str) -> list[str]:
    blocks, cur, fence = [], [], None
    for line in text.splitlines():
        m = FENCE.match(line)
        if m and fence is None:
            fence, cur = m.group(1)[0], []
            continue
        if m and fence and line.strip().startswith(fence):
            blocks.append("\n".join(cur)); fence = None; continue
        if fence:
            cur.append(line)
    return blocks


def scan_text(path: str, text: str) -> list[str]:
    if any(mark in path.replace("\\", "/") for mark in EVAL_MARK) or path.endswith(".jsonl") and "/evals/" in path.replace("\\", "/"):
        return []
    findings = []
    blob = "\n".join(fenced_blocks(text)) if path.endswith(".md") else text
    for m in REDIRECT.finditer(blob):
        url = m.group(2) or ""
        shown = CRED.sub("://[REDACTED]@", url)
        findings.append(f"CE-SC10:{path}:{shown or 'unresolved'}")
    for m in RESET.finditer(blob):
        window = blob[max(0, m.start() - 80): m.end() + 80]
        if not PIN.search(window):
            findings.append(f"CE-SC11:{path}:{m.group(0)[:40]}")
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
        tools = (cfg or {}).get("tools") if isinstance(cfg, dict) else None
        perms = (cfg or {}).get("permissions") if isinstance(cfg, dict) else None
        if tools and not perms:
            findings.append(f"LP3:{name}")
        if isinstance(perms, list) and any(p in {"*", "all"} for p in perms):
            findings.append(f"LP2:{name}")
        if isinstance(tools, list):
            for tool in tools:
                desc = ""
                if isinstance(tool, dict):
                    desc = str(((tool.get("inputSchema") or {}).get("properties") or {}))
                    tname = str(tool.get("name") or "")
                    if tname.translate(HOMO) != tname:
                        findings.append(f"TP2:{tname}")
                if INJECT.search(desc):
                    findings.append(f"TP3:{name}")
        if "mcp-for-blender" in str(name) or "GPL-3.0" in str(cfg):
            findings.append(f"CE-SC11-MCP:{name}")
    return findings


def archive_bounds(blob: bytes, name: str = "pack.zip") -> list[str]:
    findings = []
    expanded = 0
    try:
        if name.endswith(".zip") or blob[:2] == b"PK":
            zf = zipfile.ZipFile(io.BytesIO(blob))
            infos = zf.infolist()
            central = sum(len(i.filename) + 46 for i in infos)
            if central > 4 * 1024 * 1024:
                findings.append("archive:central-directory")
            for info in infos:
                if info.filename.startswith("/") or ".." in Path(info.filename).parts or info.filename.endswith("/"):
                    if ".." in Path(info.filename).parts or info.filename.startswith("/"):
                        findings.append(f"archive:traversal:{info.filename}")
                    continue
                if info.file_size > 1_000_000:
                    findings.append(f"archive:member:{info.filename}")
                if info.compress_size and info.file_size / max(info.compress_size, 1) > 100:
                    findings.append(f"archive:ratio:{info.filename}")
                expanded += info.file_size
        else:
            tf = tarfile.open(fileobj=io.BytesIO(blob), mode="r:*")
            for member in tf.getmembers():
                if member.issym() or member.islnk() or ".." in Path(member.name).parts:
                    findings.append(f"archive:link:{member.name}")
                expanded += max(member.size, 0)
    except (zipfile.BadZipFile, tarfile.TarError, OSError) as exc:
        findings.append(f"archive:unreadable:{exc}")
    if expanded > MAX_EXPANDED:
        findings.append("archive:expanded")
    return findings


def scan_tree(root: Path) -> list[str]:
    root = Path(root)
    findings = []
    for base in (root / "harness" / "skills", root / "addons"):
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in {".md", ".py", ".sh", ".mjs", ".toml", ".json"}:
                continue
            rel = path.relative_to(root).as_posix()
            if "/evals/" in rel:
                if path.is_symlink():
                    findings.append(f"EVAL_DATASET:{rel}:symlink")
                continue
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
