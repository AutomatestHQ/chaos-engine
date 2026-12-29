# SPDX-License-Identifier: MIT
import re

PROFILES = {
  "short_9x16": (540, 960, 30, 4.5, 18),
  "launch_16x9": (960, 540, 30, 4.5, 24),
  "training_16x9": (960, 540, 30, 8.0, 45),
  "omg_9x16": (540, 960, 30, 4.5, 20),
  "turntable_3d": (960, 540, 30, 4.5, 12),
  "canvas": (640, 360, 60, 4.5, 10),
}
_FW = (
  ("fsl", r"shinyobjectz/raea\b|FSL-1\.1(?:-ALv2)?"),
  ("raea_io", r"raea\.io(?:/(?:api|telemetry|bug|swipe|cloud|install))?"),
  ("skill_inj", r"~/\.claude/skills/raea"),
  ("weights", r"stable-audio-open|SA-1\.0|raea\s+make\s+sao|smart-turn-v3"),
)
_BRAND = {"automatest": "#005596", "shaft": "#005596", "chaos": "#C4162A", "omg": "#C4162A"}


def audit_firewall(m):
  h = [k for k, pat in _FW if re.search(pat, repr(m), re.I)]
  return {"ok": not h, "blocked": h}


def check_render_goal(s, stage="done"):
  pr = s.get("profile", "short_9x16")
  if stage not in ("edit", "done") or pr not in PROFILES:
    return {"ok": False, "stage": stage, "issues": ["bad_profile"]}
  cx, cy, fps, cr, mf = PROFILES[pr]
  e = []
  if pr in ("short_9x16", "omg_9x16"):
    if s.get("center", (cx, cy)) != (540, 960):
      e.append("center")
    x0, x1 = s.get("safe_x", (72, 1008))
    if x0 < 72 or x1 > 1008:
      e.append("safe_x")
    if s.get("companion_x2", 772) > 772:
      e.append("companion_x2")
  if stage == "done":
    if s.get("reading_grace_s", 0.1) < 0.1:
      e.append("grace")
    if s.get("clause_hold_frames", round(0.4 * fps)) < round(0.4 * fps):
      e.append("hold")
    if s.get("contrast", cr) < cr:
      e.append("wcag")
    if s.get("frozen_run_frames", 0) > mf:
      e.append("freeze")
    if abs(s.get("lufs", -14.0) + 14.0) > 0.25 or s.get("true_peak_dbtp", -1.5) > -1.5:
      e.append("loudness")
  return {"ok": not e, "stage": stage, "profile": pr, "issues": e}


def decompile_single_clock_cues(b, bpm=120.0, fps=30):
  n = round(240.0 * fps / bpm)
  return [{"cue": c, "frame": i * n, "end": (i + 1) * n, "bar": i + 1} for i, c in enumerate(b.get("cues", ()))]


def score_taste_fingerprint(sb, fp):
  b = sb.get("brand", "automatest").lower()
  exp = _BRAND.get(b, "#005596")
  a = str(sb.get("accent", exp)).upper() == exp
  v = [x for x in fp.get("avoid", ()) if x in sb.get("traits", ())] + ([] if a else ["bleed"])
  sc = round(max(0.0, (a + (sb.get("tone") == fp.get("tone")) + (sb.get("density") == fp.get("density"))) / 3 - 0.3 * len(v)), 3)
  return {"ok": not v and sc >= 0.6, "score": sc, "brand": b, "violations": v}
