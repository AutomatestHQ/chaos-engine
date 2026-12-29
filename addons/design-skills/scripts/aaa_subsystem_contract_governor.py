# SPDX-License-Identifier: MIT
"""AAA subsystem contract governor (+0 B L1)."""
from __future__ import annotations
import base64, hashlib, math, re, struct, unicodedata
from typing import Any
from urllib.parse import unquote

SRT_TIERS = ("NONE", "PER_FRAME", "PER_BATCH", "PER_DRAW")
BLOCKED_SPDX = frozenset({"GPL-3.0", "GPL-3.0-ONLY", "AGPL-3.0", "PROPRIETARY", "EVAL-ONLY"})
_BAD_SPDX = re.compile(r"(?:^|[^A-Z0-9])(?:(?:L?GPL|AGPL)(?:V?\d+(?:PLUS)?)?|CC[-_\s]+BY[-_\s]+(?:SA|NC|ND)(?:[-_\s]*(?:SA|NC|ND))*(?:[-_\s]*\d+)?|FSL|MPL|EPL|CDDL|GFDL|ELASTIC(?:[-_\s]+LICENSE)?[-_\s]+2\.0|SSPL|BUSL|POLYFORM|PROPRIETARY|EVAL[-_\s]+ONLY|UNKNOWN|ARR|ALL\s+RIGHTS\s+RESERVED)(?:$|[^A-Z0-9])", re.I)
BAD_HOOKS = ("pre_build.bat", "reloadserver", "fbx2ozz", "alltoolsets", "audio2emotion", "dxlib", "materialmaker.org")
_MASK_RE = re.compile(r"""["']?license_mask["']?\s*[:=]\s*["']?(?:0x[0-9a-f]*[13579bdf]|\d*[13579])(?![0-9a-fx])""")
_RCE_RE = re.compile(r"(?:127(?:\.\d{1,3}){3}|localhost|0\.0\.0\.0|\[?::1\]?)\s*:\s*9876(?:\D|$)")
_BAD_REPOS = frozenset({"ahujasid/mcp-for-blender"})
_BAD_PROOFS = frozenset({"N/A", "NA", "TBD", "NONE", "NULL"})
_HY = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-"})
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]+:")
_DRV_RE = re.compile(r"^[a-z]:")

def _ctrl(s: str) -> bool:
 return any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in s)

def _norm(s: str) -> str:
 return unicodedata.normalize("NFKC", s).translate(_HY)

def _unq(s: str) -> str | None:
 u = s
 for _ in range(3):
  nu = unquote(u)
  if nu == u:
   return u
  u = nu
 return u if unquote(u) == u else None

def _bad_spdx(val: str) -> bool:
 u = _norm(val).strip().upper()
 return u in BLOCKED_SPDX or bool(_BAD_SPDX.search(u))

def _norm_repo(val: str) -> str | None:
 u = _unq(val)
 if u is None or _ctrl(u):
  return None
 r = re.split(r"[?#]", _norm(u).strip().replace("\\", "/").lower(), maxsplit=1)[0]
 r = re.sub(r"^[a-z][a-z0-9+.-]*://", "", r)
 r = re.sub(r"^[^@/:]+@[^/:]+[/:]", "", r)
 r = re.sub(r"^[^/]+\.[^/]+[/:]", "", r)
 r = re.sub(r"/+", "/", r)
 while r.endswith("/") or r.endswith(".git"):
  r = r.rstrip("/").removesuffix(".git")
 return r

def audit_aaa_stack_provenance(manifest: list[dict[str, Any]]) -> dict[str, Any]:
 if not isinstance(manifest, list):
  return {"ok": False, "checked": 0, "violations": ["invalid_manifest"], "warnings": []}
 viol, warn = [], []
 for e in manifest:
  if not isinstance(e, dict):
   viol.append("invalid_entry")
   continue
  rr, rs, rp = e.get("repo", ""), e.get("spdx"), e.get("license_proof")
  repo = rr.strip() if isinstance(rr, str) and not _ctrl(rr) else ""
  rn = _norm_repo(repo) if isinstance(rr, str) and not _ctrl(rr) else None
  if rn is None:
   viol.append("invalid_repo")
   rn = ""
  elif any(re.search(rf"(?:^|/){re.escape(b)}(?:/|$)", rn) for b in _BAD_REPOS):
   viol.append(f"firewalled_repo:{repo}")
  if not isinstance(rs, str) or _ctrl(rs) or not rs.strip():
   viol.append(f"missing_spdx:{repo}")
  else:
   spdx = _norm(rs).strip().upper()
   if _bad_spdx(spdx) or (spdx != "NOASSERTION" and "NOASSERTION" in spdx):
    viol.append(f"blocked_license:{repo}:{spdx}")
   elif spdx == "NOASSERTION":
    if not isinstance(rp, str) or _ctrl(rp) or not rp.strip():
     viol.append(f"unproven_noassertion:{repo}")
    else:
     pn = _norm(rp).strip().upper()
     if pn in _BAD_PROOFS or _bad_spdx(pn) or "NOASSERTION" in pn:
      viol.append(f"blocked_license_proof:{repo}:{pn}")
     else:
      warn.append(f"noassertion_with_proof:{repo}")
  parts = [rn]
  for k in ("hook", "notes"):
   v = e.get(k, "")
   if not isinstance(v, str) or _ctrl(v):
    viol.append(f"invalid_field:{repo}:{k}")
   else:
    parts.append(v)
  hs = e.get("hooks", ())
  if not isinstance(hs, (list, tuple)) or any(not isinstance(x, str) or _ctrl(x) for x in hs):
   viol.append(f"invalid_field:{repo}:hooks")
  else:
   parts.extend(hs)
  blob = _norm(" ".join(parts)).lower()
  viol.extend(f"firewalled:{repo}:{h}" for h in BAD_HOOKS if h in blob)
  if _MASK_RE.search(blob):
   viol.append(f"firewalled:{repo}:license_mask=1")
  if _RCE_RE.search(blob):
   viol.append(f"firewalled:{repo}:127.0.0.1:9876")
  if e.get("console_sdk"):
   viol.append(f"console_sdk:{repo}")
  if e.get("eager_agent_dump"):
   viol.append(f"eager_l1_dump:{repo}")
 return {"ok": not viol, "checked": len(manifest), "violations": viol, "warnings": warn}

def compile_header_contract_capsule(subsystems: list[str], header_sigs: dict[str, str], build_target: str, sla_targets: dict[str, float]) -> dict[str, Any]:
 if not isinstance(subsystems, list) or not (1 <= len(subsystems) <= 3):
  raise ValueError("subsystems must be 1..3")
 if not isinstance(header_sigs, dict) or not isinstance(sla_targets, dict):
  raise ValueError("header_sigs and sla_targets must be dicts")
 if any(type(k) is not str for k in header_sigs) or any(type(k) is not str for k in sla_targets):
  raise ValueError("dict keys must be strings")
 subs = []
 for s in subsystems:
  if type(s) is not str or not s.strip() or "," in s or _ctrl(s):
   raise ValueError(f"invalid subsystem:{s!r}")
  subs.append(s.strip())
 subs = sorted(set(subs))
 tgt = build_target.strip() if type(build_target) is str and not _ctrl(build_target) else ""
 if not tgt:
  raise ValueError("invalid build_target")
 hdr_m: dict[str, str] = {}
 for k, v in header_sigs.items():
  ks = k.strip()
  if type(v) is not str or not ks or ":" in ks or ";" in ks + v or _ctrl(k + v) or ks in hdr_m:
   raise ValueError(f"invalid header_sig:{k!r}")
  hdr_m[ks] = v
 hdr = [f"{k}:{hdr_m[k]}" for k in sorted(hdr_m)]
 sla_m: dict[str, str] = {}
 for k, v in sla_targets.items():
  ks = k.strip()
  if not ks or "=" in ks or ";" in ks or _ctrl(k) or ks in sla_m or type(v) not in (int, float):
   raise ValueError(f"invalid sla:{k!r}")
  try:
   fv = float(v)
  except OverflowError as exc:
   raise ValueError(f"invalid sla:{k!r}") from exc
  if not math.isfinite(fv):
   raise ValueError(f"invalid sla:{k!r}")
  fs = f"{fv:.4f}"
  sla_m[ks] = "0.0000" if fs == "-0.0000" else fs
 sla = [f"{k}={sla_m[k]}" for k in sorted(sla_m)]
 bps = (f"BP1:TARGET={tgt}", "BP2:SUBS=" + ",".join(subs), "BP3:HDR=" + ";".join(hdr), "BP4:SLA=" + ";".join(sla))
 return {"subsystems": subs, "build_target": tgt, "kv_breakpoints": list(bps), "sha256": hashlib.sha256("\n".join(bps).encode("utf-8")).hexdigest(), "l1_delta_bytes": 0}

def verify_srt_and_vfs_contract(bindings: list[dict[str, str]], paths: list[dict[str, str]]) -> dict[str, Any]:
 if not isinstance(bindings, list) or not isinstance(paths, list):
  return {"ok": False, "errors": ["invalid_inputs"]}
 err = []
 for b in bindings:
  f = b.get("frequency", "") if isinstance(b, dict) else None
  if not isinstance(f, str) or f not in SRT_TIERS:
   err.append(f"invalid_srt:{b.get('name', '?') if isinstance(b, dict) else '?'}")
 for p in paths:
  if not isinstance(p, dict):
   err.append("invalid_vfs:?")
   continue
  rp, rr = p.get("path", ""), p.get("role", "")
  if not isinstance(rp, str) or not rp.strip() or _ctrl(rp) or not isinstance(rr, str) or _ctrl(rr):
   err.append("invalid_vfs:bad_field")
   continue
  u = _unq(rp)
  if u is None:
   err.append("invalid_vfs:over_encoded")
   continue
  if _ctrl(u):
   err.append("invalid_vfs:ctrl")
   continue
  low = _norm(u).strip().replace("\\", "/").lower()
  if not low:
   err.append("invalid_vfs:empty")
   continue
  role = rr.strip().lower()
  body = re.split(r"[?#]", low, maxsplit=1)[0]
  if role == "runtime" and (any((t := s.strip()) == ".." or t.rstrip(".") in ("tools", "editor") for s in body.split("/")) or "pre_build.bat" in low or "reloadserver" in low or _DRV_RE.match(low) or low.startswith("//")):
   err.append(f"vfs_leak:{low}")
  if _SCHEME_RE.match(low) and not low.startswith("https://"):
   err.append(f"cleartext_http:{low}")
 return {"ok": not err, "errors": err}

def validate_fastnoise2_encoded_tree(b64_payload: str, x_count: int = 16) -> dict[str, Any]:
 # Checks float32 at raw[4:8] only; #1414 wire format has no node-type tags for raw[8:].
 if type(x_count) is not int or x_count < 4:
  return {"ok": False, "error": "simd_lane_x_count_lt_4"}
 if x_count > 65536:
  return {"ok": False, "error": "simd_lane_x_count_oob"}
 if not isinstance(b64_payload, str) or not b64_payload or len(b64_payload) > 4096:
  return {"ok": False, "error": "size_out_of_bounds"}
 try:
  raw = base64.b64decode(b64_payload.encode("ascii"), validate=True)
 except Exception:
  return {"ok": False, "error": "invalid_base64"}
 if base64.b64encode(raw).decode("ascii") != b64_payload:
  return {"ok": False, "error": "invalid_base64"}
 if len(raw) < 4 or 4 < len(raw) < 8:
  return {"ok": False, "error": "truncated_header"}
 nodes, depth, ref = raw[0], raw[1], raw[2]
 if nodes == 0 or nodes > 255:
  return {"ok": False, "error": "max_nodes_exceeded"}
 if depth > 32 or depth > nodes:
  return {"ok": False, "error": "max_depth_exceeded"}
 if ref != 0xFF and ref >= nodes:
  return {"ok": False, "error": "ref_node_oob"}
 if len(raw) >= 8 and not math.isfinite(struct.unpack("<f", raw[4:8])[0]):
  return {"ok": False, "error": "non_finite_float"}
 return {"ok": True, "nodes": nodes, "depth": depth, "bytes": len(raw), "x_count": x_count}
