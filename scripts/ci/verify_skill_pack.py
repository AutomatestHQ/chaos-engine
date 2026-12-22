#!/usr/bin/env python3
"""Atomic zero-residue skill/addon ZIP packer (allowlist, LF, anchor, py_compile, SHA-256)."""
from __future__ import annotations
import argparse, ast, hashlib, json, os, py_compile, re, tempfile, zipfile
from pathlib import Path, PurePosixPath
from typing import Any
_BIN = frozenset({".png",".jpg",".jpeg",".gif",".webp",".bmp",".mp4",".mov",".mkv",".webm",".wav",".mp3",".flac",".ogg",".zip",".tar",".gz",".whl",".so",".dll",".dylib",".exe",".pdf",".pyc"})
_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_HDR = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^(`{3,}|~{3,})")
def _slug(t: str) -> str:
 return re.sub(r"[\s-]+", "-", re.sub(r"[^\w\s-]", "", re.sub(r"`([^`]*)`", r"\1", t.strip().lower()))).strip("-")
def _anchors(text: str) -> tuple[set[str], int]:
 out, cnt, f, lines = set(), {}, None, text.splitlines()
 for ln in lines:
  if (m := _FENCE.match(ln)): f = None if f == m.group(1)[0] else (m.group(1)[0] if f is None else f); continue
  if not f and (hm := _HDR.match(ln)) and (b := _slug(hm.group(1))):
   i = cnt.get(b, 0); cnt[b] = i+1; out.add(b if i==0 else f"{b}-{i}")
 return out, len(lines)
def _rel(raw: str) -> str:
 n = raw.replace("\\", "/")
 if n.startswith("/") or re.match(r"^[A-Za-z]:", n): raise ValueError(f"absolute path: {raw}")
 p = PurePosixPath(n)
 norm = p.as_posix()
 if ".." in p.parts or norm in ("", "."): raise ValueError(f"path traversal: {raw}")
 return norm
def _check_links(allowed: dict[str, bytes]) -> None:
 cache: dict[str, tuple[set[str], int]] = {}
 for rel, raw in allowed.items():
  if not rel.endswith(".md"): continue
  par, f = PurePosixPath(rel).parent, None
  for no, ln in enumerate(raw.decode("utf-8").splitlines(), 1):
   if (m := _FENCE.match(ln)): f = None if f == m.group(1)[0] else (m.group(1)[0] if f is None else f); continue
   if f: continue
   for ref in _LINK.findall(re.sub(r"`[^`]*`", "", ln)):
    if "://" in ref or ref.startswith(("mailto:","tel:","data:")): continue
    fp, sep, fr = ref.partition("#")
    tr = rel if not fp else _rel(os.path.normpath(str(par / fp)))
    if tr not in allowed: raise ValueError(f"{rel}:{no}: broken link '{ref}'")
    if sep and fr and tr.endswith(".md"):
     if tr not in cache: cache[tr] = _anchors(allowed[tr].decode("utf-8"))
     anc, lc = cache[tr]
     if (lm := re.fullmatch(r"L(\d+)", fr)):
      if not 1 <= int(lm.group(1)) <= lc: raise ValueError(f"{rel}:{no}: bad line anchor '{ref}'")
     elif fr not in anc: raise ValueError(f"{rel}:{no}: broken anchor '{ref}'")
def verify_zip_against_sources(zp: Path, exp: dict[str, bytes], man: dict[str, str]) -> None:
 with zipfile.ZipFile(zp, "r") as zf:
  if zf.namelist() != sorted(exp): raise ValueError("zip entry mismatch")
  for n in zf.namelist():
   if zf.getinfo(n).file_size != len(exp[n]): raise ValueError(f"zip size mismatch: {n}")
   got = zf.read(n)
   if got != exp[n] or hashlib.sha256(got).hexdigest() != man[n]: raise ValueError(f"zip mismatch: {n}")
def build_verified_pack(src_dir: Path, allowlist: list[str], out_path: Path, *, tamper_hook: Any = None) -> dict[str, Any]:
 if src_dir.is_symlink(): raise ValueError(f"symlink rejected: {src_dir}")
 root = src_dir.resolve()
 if not root.is_dir(): raise ValueError(f"bad src: {src_dir}")
 src, man, perms = {}, {}, {}
 with tempfile.TemporaryDirectory() as ct:
  for entry in sorted(set(allowlist)):
   rel, cur = _rel(entry), root
   for part in PurePosixPath(rel).parts:
    cur = cur / part
    if cur.is_symlink(): raise ValueError(f"symlink rejected: {rel}")
   if not cur.is_file(): raise ValueError(f"missing file: {rel}")
   if cur.suffix.lower() in _BIN: raise ValueError(f"binary rejected: {rel}")
   data = cur.read_bytes()
   if b"\x00" in data or data.startswith(b"\xef\xbb\xbf") or b"\r" in data: raise ValueError(f"binary/BOM/CRLF rejected: {rel}")
   txt = data.decode("utf-8")
   if rel.endswith(".py"):
    ast.parse(txt, filename=rel)
    py_compile.compile(str(cur), cfile=str(Path(ct)/f"{hashlib.sha256(rel.encode('utf-8')).hexdigest()}.pyc"), doraise=True)
   src[rel], man[rel] = data, hashlib.sha256(data).hexdigest()
   perms[rel] = 0o755 if (rel.endswith(".sh") or data.startswith(b"#!")) else 0o644
 _check_links(src)
 out_path.parent.mkdir(parents=True, exist_ok=True)
 with tempfile.TemporaryDirectory(dir=str(out_path.parent)) as sd:
  st = Path(sd) / "pack.zip"
  with zipfile.ZipFile(st, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
   for rel in sorted(src):
    zi = zipfile.ZipInfo(rel, date_time=(2020,1,1,0,0,0))
    zi.compress_type, zi.external_attr = zipfile.ZIP_DEFLATED, (0o100000|perms[rel])<<16
    zf.writestr(zi, src[rel])
  if tamper_hook: tamper_hook(st)
  verify_zip_against_sources(st, src, man)
  os.replace(st, out_path)
 return {"status":"pass","out":str(out_path),"files":len(src),"sha256":hashlib.sha256(out_path.read_bytes()).hexdigest(),"manifest":man}
def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__)
 p.add_argument("--src", type=Path, required=True); p.add_argument("--allowlist", type=Path)
 p.add_argument("--include", action="append", default=[]); p.add_argument("--out", type=Path, required=True)
 p.add_argument("--manifest-out", type=Path); a = p.parse_args(argv)
 items = list(a.include) + ([l.strip() for l in a.allowlist.read_text(encoding="utf-8").splitlines() if l.strip() and not l.strip().startswith("#")] if a.allowlist else [])
 try: res = build_verified_pack(a.src, items, a.out)
 except (OSError, ValueError, SyntaxError, UnicodeDecodeError, py_compile.PyCompileError) as e:
  print(json.dumps({"status":"fail","error":str(e)}, sort_keys=True)); return 1
 if a.manifest_out:
  a.manifest_out.parent.mkdir(parents=True, exist_ok=True)
  mt = a.manifest_out.with_name(f".{a.manifest_out.name}.{os.getpid()}.tmp")
  mt.write_text(json.dumps(res["manifest"], indent=2, sort_keys=True)+"\n", encoding="utf-8")
  os.replace(mt, a.manifest_out)
 print(json.dumps(res, sort_keys=True)); return 0
if __name__ == "__main__": raise SystemExit(main())
