"""Stdlib SCIP v0.10 TLV decoder, EBNF tokenizer, and ingest guards (#1127)."""
from __future__ import annotations
import ast, json, mmap, re, shutil, struct, subprocess
from pathlib import Path
SUFFIX = {"/": "namespace", "#": "type", ".": "term", ":": "meta", "!": "macro"}
_DESC = re.compile(r"(`(?:[^`]|``)+`|[^/#.:!`\[\]()]+)(/|#|\.|:|!|\([^)]*\)\.|\[[^\]]+\]|\([^)]*\))")
def _varint(buf: bytes, i: int) -> tuple[int, int]:
  n = s = 0
  while i < len(buf):
    if s >= 70:
      raise ValueError("varint overflow")
    b = buf[i]; i += 1
    n |= (b & 0x7F) << s
    if b < 0x80:
      return n, i
    s += 7
  raise ValueError("truncated varint")
def decode_fields(buf: bytes) -> list[tuple[int, int, object]]:
  i, out = 0, []
  while i < len(buf):
    key, i = _varint(buf, i)
    field, wire = key >> 3, key & 7
    if wire == 0:
      val, i = _varint(buf, i)
    elif wire == 2:
      ln, i = _varint(buf, i)
      if i + ln > len(buf): raise ValueError("truncated bytes")
      val = buf[i:i + ln]; i += ln
    elif wire == 1:
      if i + 8 > len(buf): raise ValueError("truncated fixed64")
      val = buf[i:i + 8]; i += 8
    elif wire == 5:
      if i + 4 > len(buf): raise ValueError("truncated fixed32")
      val = buf[i:i + 4]; i += 4
    else:
      raise ValueError(f"bad wire {wire}")
    out.append((field, wire, val))
  return out
def _range_from_ints(nums: list[int]) -> dict | None:
  if len(nums) == 3:
    return {"start_line": nums[0], "start_character": nums[1], "end_line": nums[0], "end_character": nums[2]}
  if len(nums) >= 4:
    return {"start_line": nums[0], "start_character": nums[1], "end_line": nums[2], "end_character": nums[3]}
  return None
def typed_range(fields: list[tuple[int, int, object]]) -> dict | None:
  for f, w, v in fields:
    if w == 2 and f in (8, 9, 10, 11) and isinstance(v, (bytes, bytearray)):
      sub = decode_fields(bytes(v))
      got = {sf: int(sv) for sf, sw, sv in sub if sw == 0 and sf in (1, 2, 3, 4)}
      if {1, 2, 3, 4} <= set(got):
        return {"start_line": got[1], "start_character": got[2], "end_line": got[3], "end_character": got[4]}
      if {1, 2, 3} <= set(got):
        return {"start_line": got[1], "start_character": got[2], "end_line": got[1], "end_character": got[3]}
  legacy_packed = [v for f, w, v in fields if w == 2 and f in (1, 7) and isinstance(v, (bytes, bytearray))]
  for blob in legacy_packed:
    nums, pos = [], 0
    while pos < len(blob):
      val, pos = _varint(bytes(blob), pos)
      nums.append(val)
    if (rng := _range_from_ints(nums)) is not None:
      return rng
  for lf in (1, 7):
    nums = [int(v) for f, w, v in fields if w == 0 and f == lf]
    if (rng := _range_from_ints(nums)) is not None:
      return rng
  nums = [int(v) for f, w, v in fields if w == 0 and f in (8, 9, 10, 11)]
  if len(nums) == 4:
    return {"start_line": nums[0], "start_character": nums[1], "end_line": nums[2], "end_character": nums[3]}
  if len(nums) >= 3 and 8 in [f for f, w, _ in fields]:
    got = {f: int(v) for f, w, v in fields if w == 0 and f in (8, 9, 10, 11)}
    if set(got) == {8, 9, 10, 11}:
      return {"start_line": got[8], "start_character": got[9], "end_line": got[10], "end_character": got[11]}
  return None
def tokenize_symbol(symbol: str) -> dict:
  raw = str(symbol or "")
  if raw.startswith("local "):
    return {"local": True, "descriptors": raw[6:]}
  parts, buf, i = [], "", 0
  while i < len(raw):
    if raw[i] == " ":
      if i + 1 < len(raw) and raw[i + 1] == " ":
        buf += " "; i += 2; continue
      parts.append(buf); buf = ""; i += 1
      if len(parts) == 4:
        break
      continue
    buf += raw[i]; i += 1
  if len(parts) < 4:
    return {"ok": False, "reason": "bare_descriptor"}
  header = [("" if p == "." else p) for p in parts]
  rest = raw[i:] if len(parts) == 4 else buf
  if len(parts) == 4 and not rest and buf and buf not in parts:
    rest = buf
  descs = []
  for bracket in re.finditer(r"\[([^\]]+)\]", rest):
    descs.append({"name": bracket.group(1), "suffix": "[]", "kind": "typeparameter"})
  for m in _DESC.finditer(rest):
    name, suf = m.group(1), m.group(2)
    if name.startswith("`") and name.endswith("`"):
      name = name[1:-1].replace("``", "`")
    descs.append({"name": name, "suffix": suf, "kind": SUFFIX.get(suf, "method" if suf.endswith(").") else "other")})
  return {"ok": True, "scheme": header[0], "manager": header[1], "package": header[2], "version": header[3], "descriptors": descs}
def kind_from_suffix(symbol: str, declared: int = 0) -> str:
  if declared:
    return str(declared)
  tok = tokenize_symbol(symbol)
  descs = tok.get("descriptors") or []
  if not descs:
    return "unknown"
  return str(descs[-1]["kind"])
def ingest_guards(occurrences: list[dict], source: str = "") -> dict:
  nodes, quarantined, unions = [], [], []
  star = "import *" in source
  for occ in occurrences:
    sym = str(occ.get("symbol") or "")
    tok = tokenize_symbol(sym)
    if not tok.get("ok") and not tok.get("local"):
      quarantined.append(sym); continue
    role = int(occ.get("symbol_roles") or 0)
    kind = kind_from_suffix(sym, int(occ.get("kind") or 0))
    if role & 0x1 and not occ.get("has_info"):
      nodes.append({"symbol": sym, "kind": kind, "fallback": True})
    else:
      nodes.append({"symbol": sym, "kind": kind, "fallback": False})
    if occ.get("union"):
      unions.append({"symbol": sym, "provenance": "ast_union_candidate"})
  lazy = []
  if "importlib" in source:
    lazy = re.findall(r"['\"]([A-Za-z0-9_]+)['\"]\s*:", source)
  return {"nodes": nodes, "quarantined": quarantined, "unions": unions, "star_import": star, "lazy": lazy, "test_role": 0x20}
def census(root: Path) -> dict:
  root = Path(root)
  buckets = {"code": 0, "test": 0, "fixtures": 0, "generated": 0}
  py = java = 0
  for path in root.rglob("*"):
    if not path.is_file():
      continue
    rel = path.as_posix()
    if any(p in rel for p in ("/__fixtures__/", "/fixtures/", "/snapshots/")):
      buckets["fixtures"] += 1
    elif path.name.startswith("test_") or "/tests/" in rel:
      buckets["test"] += 1
    elif path.suffix in {".py", ".java", ".ts", ".js"}:
      buckets["code"] += 1
    if path.suffix == ".py":
      py += 1
    if path.suffix == ".java":
      java += 1
  emitter = "pyrefly" if py else ("scip-java" if java else "ast")
  return {"buckets": buckets, "emitter": emitter, "excludes": ["**/__fixtures__/", "**/snapshots/", "**/vendor/**"]}
def refuse_downgrade(policy: str, *, scip: bool, allow_ast_downgrade: bool) -> None:
  if policy == "required" and not scip and not allow_ast_downgrade:
    raise SystemExit(1)
def write_phonebook(path: Path, entries: dict[str, bytes]) -> Path:
  path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
  items = sorted((k.encode("utf-8"), bytes(v)) for k, v in entries.items())
  out = bytearray(struct.pack("<I", len(items)))
  for kb, vb in items:
    out.extend(struct.pack("<II", len(kb), len(vb))); out.extend(kb); out.extend(vb)
  path.write_bytes(bytes(out))
  return path
def lookup_phonebook(path: Path, key: str) -> bytes | None:
  path = Path(path)
  if not path.is_file() or path.stat().st_size < 4:
    return None
  target = key.encode("utf-8")
  with path.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
    count = struct.unpack_from("<I", mm, 0)[0]
    pos = 4
    for _ in range(count):
      if pos + 8 > len(mm):
        break
      kl, vl = struct.unpack_from("<II", mm, pos); pos += 8
      if pos + kl + vl > len(mm):
        break
      kb = mm[pos:pos + kl]; pos += kl
      vb = mm[pos:pos + vl]; pos += vl
      if kb == target:
        return bytes(vb)
  return None
def run_pyrefly_scip(root: Path, out_scip: Path, *, policy: str = "optional", allow_ast_downgrade: bool = True, project_name: str = "", project_version: str = "", timeout_s: float = 120.0) -> dict:
  exe = shutil.which("pyrefly")
  out_p = Path(out_scip)
  if not exe:
    refuse_downgrade(policy, scip=False, allow_ast_downgrade=allow_ast_downgrade)
    return {"ok": False, "emitter": "ast", "reason": "pyrefly unavailable", "scip": str(out_p)}
  if out_p.exists(): out_p.unlink()
  cmd = [exe, "check", "--report-scip", str(out_p)]
  if project_name: cmd.extend(["--report-scip-project-name", project_name])
  if project_version: cmd.extend(["--report-scip-project-version", project_version])
  proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, check=False, timeout=timeout_s)
  ok = out_p.is_file() and out_p.stat().st_size > 0
  if not ok:
    refuse_downgrade(policy, scip=False, allow_ast_downgrade=allow_ast_downgrade)
  return {"ok": ok, "emitter": "pyrefly", "returncode": proc.returncode, "scip": str(out_p)}
