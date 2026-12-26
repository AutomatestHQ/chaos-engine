#!/usr/bin/env python3
"""1080x1920 Remotion Short validator & Drive lifecycle (#711; skill: chaos://chaos-cut/skills/shorts-producer/SKILL.md)."""
from __future__ import annotations
import argparse, http.server, json, mimetypes, os, re, shutil, sys, tempfile, urllib.error, urllib.parse, urllib.request, webbrowser, zipfile
from pathlib import Path
from typing import Any
SAFE_ZONE_Y_MIN, SAFE_ZONE_Y_MAX, WCAG_V07_MIN_RATIO, MAX_BROLL_CLIP_S = 168, 1330, 7.0, 3.0
HOOK_PROBES_S = (0.8, 1.5, 1.7)
DRIVE_API_BASE, OAUTH_TOKEN_URL, OAUTH_AUTH_URL = "https://www.googleapis.com", "https://oauth2.googleapis.com/token", "https://accounts.google.com/o/oauth2/v2/auth"
DRIVE_SCOPE, RESUMABLE_CHUNK_BYTES, MIN_CALLOUT_DWELL_S = "https://www.googleapis.com/auth/drive", 16 * 1024 * 1024, 2.4
def _hex_to_rgb(color: str) -> tuple[float, float, float]:
 h = color.strip().lstrip("#")
 if len(h) == 3: h = "".join(c * 2 for c in h)
 if len(h) != 6: raise ValueError(f"invalid hex color: {color!r}")
 return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]
def _relative_luminance(rgb: tuple[float, float, float]) -> float:
 lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
 return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
def wcag_contrast(fg_hex: str, bg_rgb: tuple[float, float, float]) -> float:
 l1, l2 = _relative_luminance(_hex_to_rgb(fg_hex)), _relative_luminance(bg_rgb)
 return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)
def autotune_caption_scrim(*, text_hex: str, scrim_hex: str, underlay_rgb: tuple[float, float, float], min_ratio: float = WCAG_V07_MIN_RATIO) -> dict[str, Any]:
 scrim_rgb = _hex_to_rgb(scrim_hex)
 for step in range(35, 101):
  a = step / 100.0
  r = wcag_contrast(text_hex, tuple((1.0 - a) * u + a * s for u, s in zip(underlay_rgb, scrim_rgb)))  # type: ignore[arg-type]
  if r >= min_ratio: return {"alpha": round(a, 2), "contrast_ratio": round(r, 2), "passes": True}
 return {"alpha": 1.0, "contrast_ratio": round(wcag_contrast(text_hex, scrim_rgb), 2), "passes": False}
def verify_hook_continuity(cues: list[dict[str, Any]], *, safe_y_min: int = SAFE_ZONE_Y_MIN, safe_y_max: int = SAFE_ZONE_Y_MAX) -> list[str]:
 return [f"hook-continuity-gap at t={t}s inside y=[{safe_y_min},{safe_y_max}]" for t in HOOK_PROBES_S if not any(float(c.get("start", 0.0)) <= t <= float(c.get("end", 0.0)) and safe_y_min <= int(c.get("y", safe_y_min)) <= safe_y_max for c in cues)]
def validate_broll_manifest(manifest: dict[str, Any]) -> list[str]:
 errs: list[str] = []
 for idx, clip in enumerate(manifest.get("clips") or [], 1):
  dur = float(clip.get("duration_s", clip.get("duration", 0.0)))
  if dur <= 0 or dur > MAX_BROLL_CLIP_S: errs.append(f"clip {idx}: duration_s={dur} violates (0, {MAX_BROLL_CLIP_S}]s fair-use cap")
  if not str(clip.get("transform") or "").strip(): errs.append(f"clip {idx}: missing visual transform (crop/scale/overlay)")
  if not str(clip.get("license") or "").strip(): errs.append(f"clip {idx}: missing license ledger entry")
 return errs
def prevalidate_short_plan(*, brand_kit: dict[str, Any], cues: list[dict[str, Any]], broll_manifest: dict[str, Any] | None = None, fps: int = 30) -> dict[str, Any]:
 fg, scrim = str(brand_kit.get("caption_text_hex") or "#FFFFFF"), str(brand_kit.get("caption_scrim_hex") or "#090B10")
 tuned, errors = [], []
 for i, c in enumerate(cues, 1):
  res = autotune_caption_scrim(text_hex=fg, scrim_hex=scrim, underlay_rgb=tuple(float(x) for x in c.get("underlay_rgb", (0.7, 0.7, 0.7))))  # type: ignore[arg-type]
  if not res["passes"]: errors.append(f"cue {i}: cannot clear WCAG >= {WCAG_V07_MIN_RATIO}:1 even at alpha=1.0")
  tuned.append({**c, "scrim_alpha": res["alpha"], "contrast_ratio": res["contrast_ratio"]})
 errors.extend(verify_hook_continuity(cues))
 if broll_manifest is not None: errors.extend(validate_broll_manifest(broll_manifest))
 return {"status": "FAIL" if errors else "PASS", "errors": errors, "tuned_cues": tuned, "ffmpeg_args": ["-r", str(fps), "-g", str(fps), "-pix_fmt", "yuv420p"], "safe_zone": {"width": 1080, "height": 1920, "y_min": SAFE_ZONE_Y_MIN, "y_max": SAFE_ZONE_Y_MAX}}
def _audit_storyboard(spec: dict[str, Any]) -> list[str]:
 import importlib.util
 path = Path(__file__).resolve().parent / "web_and_media_qc.py"
 ms = importlib.util.spec_from_file_location("web_and_media_qc", path)
 if ms is None or ms.loader is None: raise RuntimeError(f"missing {path}")
 mod, prev = importlib.util.module_from_spec(ms), sys.modules.get(ms.name)
 sys.modules[ms.name] = mod
 try:
  ms.loader.exec_module(mod)
 except BaseException:
  sys.modules.pop(ms.name, None) if prev is None else sys.modules.__setitem__(ms.name, prev)
  raise
 return mod.audit_short_storyboard_spec(spec)
def parse_drive_id(url_or_id: str) -> str:
 s = (url_or_id or "").strip()
 for pat in (r"/folders/([a-zA-Z0-9_-]{10,})", r"/d/([a-zA-Z0-9_-]{10,})", r"[?&]id=([a-zA-Z0-9_-]{10,})"):
  if m := re.search(pat, s): return m.group(1)
 if re.fullmatch(r"[a-zA-Z0-9_-]{10,}", s): return s
 raise ValueError(f"Could not extract Google Drive ID from: {url_or_id!r}")
def find_bundled_client_secret(explicit_path: str = "", search_roots: list[Path] | None = None) -> Path | None:
 cands = ([Path(explicit_path).expanduser()] if explicit_path else []) + [
  Path(__file__).resolve().parent.parent / "auth" / "gdrive_desktop_client_secret.json",
  *(Path(r) / "shared" / "auth" / "gdrive_desktop_client_secret.json" for r in (search_roots or [])),
  Path.home() / ".config" / "chaos-engine" / "client_secret.json",
  Path.home() / ".config" / "gws" / "client_secret.json",
 ]
 return next((c for c in cands if c.is_file()), None)
def oauth_preflight_diagnostics(project_id: str) -> str:
 return f"  Testing-mode 403 access_denied fix (add account under Test users): https://console.cloud.google.com/auth/audience?project={project_id}\n  Enable Google Drive API: https://console.cloud.google.com/apis/library/drive.googleapis.com?project={project_id}" if project_id else ""
def interactive_oauth_login(client_secret_json: Path, save_to: Path, *, token_url: str = OAUTH_TOKEN_URL, open_browser: bool = True) -> dict[str, Any]:
 raw = json.loads(client_secret_json.read_text(encoding="utf-8"))
 cfg = raw.get("installed") or raw.get("web") or raw
 cid, csec, diag = str(cfg["client_id"]), str(cfg.get("client_secret") or ""), oauth_preflight_diagnostics(str(cfg.get("project_id") or ""))
 holder: dict[str, str] = {}
 class _Callback(http.server.BaseHTTPRequestHandler):
  def do_GET(self) -> None:  # noqa: N802
   qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
   if "code" in qs:
    holder["code"] = qs["code"][0]; self.send_response(200); self.end_headers(); self.wfile.write(b"Google Drive OAuth succeeded. You may close this tab.")
   elif "error" in qs:
    holder["error"] = qs["error"][0]; self.send_response(400); self.end_headers()
   else:
    self.send_response(204); self.end_headers()
  def log_message(self, *args: Any) -> None: pass
 srv = http.server.HTTPServer(("127.0.0.1", 0), _Callback); srv.timeout = 300
 redir = f"http://127.0.0.1:{srv.server_port}"
 if open_browser:
  webbrowser.open(f"{OAUTH_AUTH_URL}?" + urllib.parse.urlencode({"client_id": cid, "redirect_uri": redir, "response_type": "code", "scope": DRIVE_SCOPE, "access_type": "offline", "prompt": "consent"}))
 while "code" not in holder and "error" not in holder: srv.handle_request()
 srv.server_close()
 if "error" in holder: raise RuntimeError(f"OAuth failed ({holder['error']}).\n{diag}")
 body = urllib.parse.urlencode({"code": holder["code"], "client_id": cid, "client_secret": csec, "redirect_uri": redir, "grant_type": "authorization_code"}).encode("utf-8")
 with urllib.request.urlopen(urllib.request.Request(token_url, data=body, method="POST"), timeout=30) as resp:
  tok = json.loads(resp.read().decode("utf-8"))
 save_to.parent.mkdir(parents=True, exist_ok=True)
 saved = {"client_id": cid, "client_secret": csec, "refresh_token": tok["refresh_token"]}
 save_to.write_text(json.dumps(saved, indent=2), encoding="utf-8"); os.chmod(save_to, 0o600)
 return {"saved": saved, "access_token": tok.get("access_token", ""), "diagnostics": diag}
class DriveFolderClient:
 def __init__(self, access_token: str, api_base: str = DRIVE_API_BASE) -> None:
  self.access_token, self.api_base = access_token, api_base.rstrip("/")
 def _req(self, method: str, path_or_url: str, data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
  url = path_or_url if path_or_url.startswith("http") else f"{self.api_base}{path_or_url}"
  hdrs = {"Authorization": f"Bearer {self.access_token}", **(headers or {})}
  try:
   with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdrs, method=method), timeout=120) as r:
    return r.status, dict(r.headers), r.read()
  except urllib.error.HTTPError as e:
   if e.code == 308: return 308, dict(e.headers), e.read()
   raise RuntimeError(f"Drive API {method} {url} failed ({e.code}): {e.read().decode('utf-8', 'replace')}") from e
 def get_meta(self, file_id: str) -> dict[str, Any]:
  return json.loads(self._req("GET", f"/drive/v3/files/{file_id}?fields=id,name,mimeType&supportsAllDrives=true")[2].decode("utf-8"))
 def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
  q = urllib.parse.quote(f"'{folder_id}' in parents and trashed = false")
  return list(json.loads(self._req("GET", f"/drive/v3/files?q={q}&fields=files(id,name,mimeType,modifiedTime)&pageSize=100&supportsAllDrives=true&includeItemsFromAllDrives=true")[2].decode("utf-8")).get("files") or [])
 def download_item(self, file_id: str, mime_type: str, dest: Path) -> Path:
  dest.parent.mkdir(parents=True, exist_ok=True)
  if mime_type == "application/vnd.google-apps.document":
   out = dest.with_suffix(".txt")
   out.write_bytes(self._req("GET", f"/drive/v3/files/{file_id}/export?mimeType=text/plain")[2]); return out
  dest.write_bytes(self._req("GET", f"/drive/v3/files/{file_id}?alt=media&supportsAllDrives=true")[2]); return dest
 def resumable_upload(self, parent_id: str, local_path: Path) -> dict[str, Any]:
  mime, data = mimetypes.guess_type(local_path.name)[0] or "application/octet-stream", local_path.read_bytes()
  total, existing = len(data), [f for f in self.list_folder(parent_id) if f["name"] == local_path.name]
  method, path = ("PATCH", f"/upload/drive/v3/files/{existing[0]['id']}?uploadType=resumable&supportsAllDrives=true") if existing else ("POST", "/upload/drive/v3/files?uploadType=resumable&supportsAllDrives=true")
  meta = {"name": local_path.name} if existing else {"name": local_path.name, "parents": [parent_id]}
  _, hdrs, _ = self._req(method, path, data=json.dumps(meta).encode("utf-8"), headers={"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(total)})
  loc = hdrs.get("Location") or hdrs.get("location")
  if not loc: raise RuntimeError("Drive resumable upload missing Location header")
  if total == 0:
   return json.loads(self._req("PUT", loc, data=b"", headers={"Content-Length": "0"})[2].decode("utf-8"))
  last = b"{}"
  for off in range(0, total, RESUMABLE_CHUNK_BYTES):
   chunk = data[off:off + RESUMABLE_CHUNK_BYTES]
   st, _, raw = self._req("PUT", loc, data=chunk, headers={"Content-Length": str(len(chunk)), "Content-Range": f"bytes {off}-{off + len(chunk) - 1}/{total}"})
   if st in (200, 201): last = raw
  return json.loads(last.decode("utf-8"))
 def mark_folder_done(self, folder_id: str, prefix: str = "(Done) ") -> dict[str, Any]:
  old = str(self.get_meta(folder_id).get("name") or "")
  if old.startswith(prefix) or old.lower().startswith("(done)"): return {"id": folder_id, "name": old, "renamed": False}
  _, _, raw = self._req("PATCH", f"/drive/v3/files/{folder_id}?supportsAllDrives=true", data=json.dumps({"name": f"{prefix}{old}"}).encode("utf-8"), headers={"Content-Type": "application/json"})
  return {**json.loads(raw.decode("utf-8")), "renamed": True}
 def pull_workspace(self, folder_id: str, workdir: Path) -> dict[str, Any]:
  for sub in ("inputs", "episode", "kit", "output"): (workdir / sub).mkdir(parents=True, exist_ok=True)
  meta, downloaded = self.get_meta(folder_id), []
  for item in sorted(self.list_folder(folder_id), key=lambda x: str(x.get("modifiedTime") or "")):
   name = str(item["name"])
   if ".superseded" in name or ("final" in name.lower() and name.endswith(".mp4")): continue
   saved = self.download_item(str(item["id"]), str(item["mimeType"]), workdir / "inputs" / name)
   downloaded.append(str(saved))
   if saved.suffix.lower() == ".zip":
    with zipfile.ZipFile(saved, "r") as zf: zf.extractall(workdir / ("kit" if "portable_skill" in saved.name else "episode"))
  return {"folderId": folder_id, "folderName": meta.get("name", ""), "downloadedFiles": downloaded}
 def complete_workspace(self, folder_id: str, workdir: Path, prefix: str = "(Done) ", cleanup: bool = False) -> dict[str, Any]:
  out_dir = workdir / "output"
  files = sorted(p for p in out_dir.iterdir() if p.is_file()) if out_dir.is_dir() else []
  if not any(p.suffix.lower() == ".mp4" for p in files): raise RuntimeError(f"Refusing to mark Done: no rendered .mp4 in {out_dir}")
  uploaded = [{"name": p.name, "id": self.resumable_upload(folder_id, p).get("id")} for p in files]
  renamed = self.mark_folder_done(folder_id, prefix=prefix)
  if cleanup and str(workdir).startswith(tempfile.gettempdir()): shutil.rmtree(workdir, ignore_errors=True)
  return {"uploaded": uploaded, "folderRename": renamed, "cleanedTemp": cleanup}
def build_audio_only_stem_args(src_media: Path, dst_m4a: Path, duration_s: float = 55.0) -> list[str]:
 return ["ffmpeg", "-y", "-ss", "0", "-t", f"{duration_s:.2f}", "-i", str(src_media), "-vn", "-af", f"afade=t=in:st=0:d=0.08,afade=t=out:st={max(0.5, duration_s - 1.8):.2f}:d=1.8,loudnorm=I=-16:TP=-1.5:LRA=9", "-c:a", "aac", "-b:a", "256k", "-ar", "48000", str(dst_m4a)]
def audit_studio_master_v7_guards(*, spoken_script: str, visible_logos: list[str], callouts: list[dict[str, Any]], sprite_sequences: list[dict[str, Any]], third_party_platforms: tuple[str, ...] = ("xbox", "playstation", "ps4", "ps5", "sony", "nintendo switch", "esrb", "pegi")) -> list[str]:
 low_script, errors = spoken_script.lower(), []
 for logo in visible_logos:
  ll = logo.lower().strip()
  if any(p in ll for p in third_party_platforms) and not any(tok in low_script for tok in ll.split()):
   errors.append(f"unmentioned-platform-logo: {logo!r} absent from spoken script")
 for idx, card in enumerate(callouts, 1):
  if (hold := float(card.get("duration_s", 0.0))) < MIN_CALLOUT_DWELL_S:
   errors.append(f"callout {idx}: duration_s={hold} < {MIN_CALLOUT_DWELL_S}s dwell floor")
 for idx, seq in enumerate(sprite_sequences, 1):
  if bool(seq.get("loop")) and len(list(seq.get("frames") or [])) <= 2:
   errors.append(f"sprite {idx}: rough 2-frame ping-pong loop forbidden; use one-shot >=3-frame micro-acting sequence")
 return errors
def main(argv: list[str] | None = None) -> int:
 p = argparse.ArgumentParser(description=__doc__)
 p.add_argument("--brand-kit", type=Path, default=None); p.add_argument("--cues", type=Path, default=None)
 p.add_argument("--broll", type=Path, default=None); p.add_argument("--fps", type=int, default=30)
 p.add_argument("--audit-storyboard", type=Path, default=None, help="Run 10-point 1080x1920 short storyboard QC gate")
 a = p.parse_args(argv)
 if a.audit_storyboard is not None:
  errs = _audit_storyboard(json.loads(a.audit_storyboard.read_text(encoding="utf-8")))
  print(json.dumps({"status": "FAIL" if errs else "PASS", "errors": errs}, indent=2)); return 2 if errs else 0
 if a.brand_kit is None or a.cues is None: p.error("--brand-kit and --cues are required unless --audit-storyboard is given")
 res = prevalidate_short_plan(brand_kit=json.loads(a.brand_kit.read_text(encoding="utf-8")), cues=json.loads(a.cues.read_text(encoding="utf-8")), broll_manifest=json.loads(a.broll.read_text(encoding="utf-8")) if a.broll and a.broll.is_file() else None, fps=a.fps)
 print(json.dumps(res, indent=2)); return 2 if res["status"] == "FAIL" else 0
if __name__ == "__main__":
 raise SystemExit(main())
