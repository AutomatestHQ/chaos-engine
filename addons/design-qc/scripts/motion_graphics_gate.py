"""L65/L73/L81 motion-graphics gate (fail-closed; skill: chaos://chaos-cut/skills/motion-graphics-beats/SKILL.md)."""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path
from typing import Any
LRI, PDI = "\u2066", "\u2069"
MAX_CAPTION_LINE_CHARS, MAX_CAPTION_LINES, MAX_STATIC_SECONDS, MAX_STATIC_WORDS, MAX_ONSET_MS = 32, 2, 3.0, 6, 150
_LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9._/+#-]{0,80}")
_DRAW_ON = frozenset({"draw-on", "draw_on", "drawon", "none", "n/a", "static"})
_POP_FADE = frozenset({"pop", "fade", "fade-in", "appear"})
_WORD_KEYS, _START_KEYS, _ASR_KEYS = ("word", "w", "t", "text"), ("start", "s", "start_s", "t_start"), ("asr_words", "aligner_words", "asr", "words")
_CUE_ALIGNED = frozenset({"cue-aligned", "cue_aligned", "from-cues", "from_cues", "builder", "builder-asr"})
_SELF_CLOCK_METHODS = frozenset({"mid_speech_voiced", "self_clock", "self-clock", "cue_start", "cue-start", "onset_eq_cue", "cue_as_onset"})
_words = lambda text: [tok for tok in re.split(r"\s+", (text or "").strip()) if tok]
def latin_runs_isolated(text: str) -> list[str]:
 return [m.group(0) for m in _LATIN_RUN.finditer(re.sub(re.escape(LRI) + r".*?" + re.escape(PDI), " ", text or "", flags=re.S))]
def has_rtl(text: str) -> bool:
 return any("\u0600" <= ch <= "\u06FF" or "\u0750" <= ch <= "\u077F" for ch in (text or ""))
_norm_text = lambda v: (v or "").replace(LRI, "").replace(PDI, "").strip()
_norm_tok = lambda t: (t or "").casefold().rstrip(".,:;!?\"'")
_key = lambda item, keys: next((item[k] for k in keys if k in item), None)
def _as_seconds(value: Any, *, assume_ms: bool = False) -> float | None:
 try: n = float(value)
 except (TypeError, ValueError): return None
 return n / 1000.0 if assume_ms else n
def _word_start_s(row: dict[str, Any]) -> float | None:
 return _as_seconds(row.get("start_ms", row.get("s_ms")), assume_ms=True) if ("start_ms" in row or "s_ms" in row) else _as_seconds(_key(row, _START_KEYS))
def _normalize_asr_words(raw: Any) -> list[dict[str, Any]]:
 found: list[dict[str, Any]] = []
 def walk(node: Any) -> None:
  if isinstance(node, list):
   for v in node: walk(v)
  elif isinstance(node, dict):
   w = _key(node, _WORD_KEYS)
   if isinstance(w, str) and w.strip():
    if (st := _word_start_s(node)) is not None: found.append({"word": w.strip(), "start": float(st)})
   else:
    for v in node.values(): walk(v)
 walk(raw); found.sort(key=lambda r: r["start"]); return found
def _asr_word_rows(row: dict[str, Any], obs: dict[str, Any] | None) -> list[dict[str, Any]]:
 words = row.get("asr_words") or row.get("words")
 if not isinstance(words, list) and obs is not None: words = obs.get("asr_words") or obs.get("words")
 if not isinstance(words, list) and obs is not None:
  try: extracted = extract_asr_words(obs)
  except Exception: extracted = None
  if isinstance(extracted, list): words = extracted
 if not isinstance(words, list): return []
 out: list[dict[str, Any]] = []
 for w in words:
  if not isinstance(w, dict) or not (tok := str(w.get("word") or w.get("text") or "").strip()): continue
  try: out.append({"word": tok, "start": float(w.get("start", w.get("begin", w.get("t"))))})
  except (TypeError, ValueError): continue
 return out
def _independent_asr_word_match(row: dict[str, Any], obs: dict[str, Any] | None = None) -> bool:
 try: onset = float(row.get("phrase_onset", row.get("onset", row.get("onset_s"))))
 except (TypeError, ValueError): return False
 words = _asr_word_rows(row, obs)
 return bool(words) and any(abs(float(w["start"]) - onset) <= 1e-4 for w in words)
def _row_self_clock_hit(index: int, row: dict[str, Any], obs: dict[str, Any]) -> str | None:
 method = str(row.get("onset_method") or row.get("method") or "").strip().casefold()
 try:
  cue_s, onset = float(row.get("cue_s", row.get("cue_start", row.get("start")))), float(row.get("phrase_onset", row.get("onset", row.get("onset_s"))))
 except (TypeError, ValueError):
  return f"onset_rows[{index}]:self-clock-unreadable" if method in _SELF_CLOCK_METHODS else None
 return None if abs(cue_s - onset) > 1e-4 or _independent_asr_word_match(row, obs) else f"onset_rows[{index}]:self-clock:{method or 'unnamed'}"
def _obs_self_clock_hit(obs: dict[str, Any]) -> str | None:
 method = str(obs.get("onset_method") or "").strip().casefold()
 if obs.get("phrase_onset") is None or obs.get("cue_s", obs.get("cue_start")) is None: return None
 try: onset, cue_s = float(obs["phrase_onset"]), float(obs.get("cue_s", obs.get("cue_start")))
 except (TypeError, ValueError): return f"obs-self-clock-unreadable:{method}" if method in _SELF_CLOCK_METHODS else None
 if abs(onset - cue_s) > 1e-4: return None
 rowish = {"phrase_onset": obs.get("phrase_onset"), "asr_words": obs.get("asr_words"), "words": obs.get("words"), "caption": obs.get("caption") or obs.get("word")}
 return None if _independent_asr_word_match(rowish, obs) else f"obs-self-clock:{method or 'unnamed'}"
def self_clock_hits(obs: dict[str, Any], captions: list[Any] | None = None) -> list[str]:
 del captions
 rows = obs.get("onset_rows") or obs.get("gate_rows") or obs.get("cue_onsets")
 hits = [h for i, r in enumerate(rows) if isinstance(r, dict) and (h := _row_self_clock_hit(i, r, obs))] if isinstance(rows, list) else []
 if obs.get("onset_from_cue") is True or obs.get("self_clock") is True: hits.append("onset-from-cue-flag")
 if top := _obs_self_clock_hit(obs): hits.append(top)
 return hits
def asr_provenance_hits(obs: dict[str, Any]) -> list[str]:
 hits: list[str] = []
 if str(obs.get("asr_source") or obs.get("asr_origin") or "").strip().casefold() in _CUE_ALIGNED: hits.append("asr-source-cue-aligned")
 pv = obs.get("asr_path") or obs.get("aligner_path")
 if not pv: hits.append("missing-asr-path")
 elif not Path(str(pv)).is_file(): hits.append("asr-path-missing-file")
 claimed = str(obs.get("asr_sha256") or obs.get("asr_hash") or "").strip().casefold()
 if not claimed: hits.append("missing-asr-sha256")
 elif pv and Path(str(pv)).is_file():
  try:
   if claimed != hashlib.sha256(Path(str(pv)).read_bytes()).hexdigest().casefold(): hits.append("asr-sha256-mismatch")
  except OSError: hits.append("asr-sha256-unreadable")
 if not str(obs.get("asr_tool") or obs.get("aligner_tool") or "").strip(): hits.append("missing-asr-tool")
 if any(k in obs for k in _ASR_KEYS) and not pv: hits.append("inline-asr-words-without-path")
 return hits
def extract_asr_words(obs: dict[str, Any]) -> list[dict[str, Any]] | None:
 pv = obs.get("asr_path") or obs.get("aligner_path")
 if not pv: return None
 p = Path(str(pv))
 if not p.is_file(): return []
 try: return _normalize_asr_words(json.loads(p.read_text(encoding="utf-8")))
 except (OSError, json.JSONDecodeError): return []
def _cue_start_s(cue: dict[str, Any]) -> float | None:
 return _as_seconds(cue.get("start_ms", cue.get("t_start_ms")), assume_ms=True) if ("start_ms" in cue or "t_start_ms" in cue) else _as_seconds(_key(cue, ("start_s", "start", "s", "t_start")))
def _cue_text_tokens(cue: dict[str, Any]) -> list[str]:
 lines = cue.get("lines")
 if lines is None and cue.get("text"): lines = str(cue.get("text")).splitlines() or [str(cue.get("text"))]
 return [_norm_tok(tok) for line in lines for tok in _words(str(line)) if _norm_tok(tok)] if isinstance(lines, list) else []
def matched_word_start_s(cue: dict[str, Any], asr_words: list[dict[str, Any]], *, consumed: set[int] | None = None) -> float | None:
 if not asr_words or not (tokens := _cue_text_tokens(cue)): return None
 target, used = tokens[0], consumed if consumed is not None else set()
 for i, row in enumerate(asr_words):
  if i not in used and _norm_tok(row["word"]) == target:
   used.add(i); return float(row["start"])
 return None
def _cue_asr_starts_correlated(captions: list[Any], asr_words: list[dict[str, Any]], *, eps_s: float = 1e-3) -> bool:
 if not captions or not asr_words: return False
 asr_starts: list[float] = []
 for w in asr_words:
  try: asr_starts.append(float(w.get("start", w.get("start_s", 0))))
  except (TypeError, ValueError): continue
 if not asr_starts: return False
 matched = considered = 0
 for cue in captions:
  if not isinstance(cue, dict): continue
  try: cs = float(cue.get("start", cue.get("start_s", 0)))
  except (TypeError, ValueError): continue
  considered += 1; matched += int(any(abs(cs - s) <= eps_s for s in asr_starts))
 return considered > 0 and matched == considered
def measured_onset_ms(cue: dict[str, Any], asr_words: list[dict[str, Any]], *, consumed: set[int] | None = None) -> float | None:
 cs, ws = _cue_start_s(cue), matched_word_start_s(cue, asr_words, consumed=consumed)
 return None if cs is None or ws is None else abs(float(cs) - float(ws)) * 1000.0
def _check_share(obs: dict[str, Any], hits: list[str]) -> None:
 if obs.get("wip_sample_shared") is True: hits.append("wip-sample-shared")
 if not (obs.get("shared_with_owner") is True or obs.get("deliverable_shared") is True): return
 if obs.get("reviewed") is not True: hits.append("shared-without-review")
 if obs.get("owner_approved") is not True: hits.append("shared-without-owner-approval")
 if obs.get("orchestrator_acceptance_applicable") is True and obs.get("orchestrator_accepted") is not True: hits.append("shared-without-orchestrator-acceptance")
def _check_ocr(frames: Any, hits: list[str]) -> None:
 if frames is None: hits.append("missing-ocr_frames"); return
 if not isinstance(frames, list) or not frames: hits.append("empty-ocr_frames"); return
 for i, f in enumerate(frames):
  if not isinstance(f, dict): hits.append(f"ocr_frames[{i}]:bad-row"); continue
  ocr, exp = str(f.get("text") or f.get("ocr") or ""), str(f.get("expected") or f.get("transcript") or "")
  if exp and _norm_text(ocr) != _norm_text(exp) and ocr.strip() != exp.strip(): hits.append(f"ocr_frames[{i}]:mismatch")
  if has_rtl(ocr): hits.extend(f"ocr_frames[{i}]:bidi-unisolated:{run}" for run in latin_runs_isolated(ocr))
def _check_static(obs: dict[str, Any], hits: list[str]) -> None:
 if str(obs.get("kind") or obs.get("deliverable_kind") or "").casefold() not in {"kinetic", "motion-graphics", "mg", "motion"}: return
 blocks = obs.get("static_text_blocks")
 if blocks is None: hits.append("missing-static_text_blocks"); return
 if not isinstance(blocks, list): return
 for i, b in enumerate(blocks):
  if not isinstance(b, dict): continue
  dur, wc = float(b.get("duration_s") or b.get("dur_s") or 0), int(b.get("words") or len(_words(str(b.get("text") or ""))))
  if dur > MAX_STATIC_SECONDS + 1e-9: hits.append(f"static_text_blocks[{i}]:duration>{MAX_STATIC_SECONDS:g}s")
  if wc > MAX_STATIC_WORDS: hits.append(f"static_text_blocks[{i}]:words>{MAX_STATIC_WORDS}")
def _phrase_split_ok(cue: dict[str, Any], lines: list[Any]) -> bool:
 ok = cue.get("phrase_split")
 if ok is False: return False
 if ok is True or len(lines) != 2: return True
 left, right = str(lines[0]).rstrip(), str(lines[1]).lstrip()
 return not (left.endswith("-") or (left.split() and len(left.split()[-1]) == 1) or (right.split() and len(right.split()[0]) == 1))
def _check_caption_lines(cue: dict[str, Any], i: int, hits: list[str]) -> list[Any] | None:
 lines = cue.get("lines")
 if lines is None and cue.get("text"): lines = str(cue.get("text")).splitlines() or [str(cue.get("text"))]
 if not isinstance(lines, list) or not lines: hits.append(f"captions[{i}]:missing-lines"); return None
 if len(lines) > MAX_CAPTION_LINES: hits.append(f"captions[{i}]:lines>{MAX_CAPTION_LINES}")
 hits.extend(f"captions[{i}]:line[{li}]>{MAX_CAPTION_LINE_CHARS}chars" for li, ln in enumerate(lines) if len(str(ln)) > MAX_CAPTION_LINE_CHARS)
 if not _phrase_split_ok(cue, lines): hits.append(f"captions[{i}]:mid-phrase-split")
 return lines
def _check_caption_onset(cue: dict[str, Any], i: int, asr_words: list[dict[str, Any]], hits: list[str], *, consumed: set[int], measured: list[float]) -> None:
 if _cue_start_s(cue) is None: hits.append(f"captions[{i}]:missing-start"); return
 if (delta := measured_onset_ms(cue, asr_words, consumed=consumed)) is None: hits.append(f"captions[{i}]:unmatched-asr-word"); return
 measured.append(float(delta))
 if delta > MAX_ONSET_MS + 1e-9: hits.append(f"captions[{i}]:onset>{MAX_ONSET_MS}ms (measured={delta:.1f}ms)")
def _check_captions(captions: Any, asr_words: list[dict[str, Any]] | None, hits: list[str], *, obs: dict[str, Any] | None = None) -> None:
 del obs
 if asr_words is None: hits.append("missing-asr-words")
 elif not asr_words: hits.append("empty-asr-words")
 if captions is None: hits.append("missing-captions"); return
 if not isinstance(captions, list) or not captions: hits.append("empty-captions"); return
 words, consumed, measured = asr_words or [], set(), []
 for i, cue in enumerate(captions):
  if not isinstance(cue, dict): hits.append(f"captions[{i}]:bad-row"); continue
  _check_caption_lines(cue, i, hits)
  if asr_words: _check_caption_onset(cue, i, words, hits, consumed=consumed, measured=measured)
 if measured and max(measured) <= 1e-9: hits.append("suspect-perfect-zero-onset-cue-correlated")
 elif measured and _cue_asr_starts_correlated(captions, words): hits.append("asr-timings-cue-correlated")
def _check_diagrams(diagrams: Any, hits: list[str]) -> None:
 if diagrams is None: hits.append("missing-diagrams"); return
 if not isinstance(diagrams, list): return
 for i, d in enumerate(diagrams):
  if not isinstance(d, dict): continue
  anim = str(d.get("animation") or d.get("motion") or "").casefold()
  if not anim: hits.append(f"diagrams[{i}]:missing-animation")
  elif anim in _POP_FADE or anim not in _DRAW_ON: hits.append(f"diagrams[{i}]:animation={anim} (need draw-on)")
def evaluate(obs: dict[str, Any] | None) -> dict[str, Any]:
 if obs is None or not isinstance(obs, dict): return {"ok": False, "hits": ["missing-input"], "error": "observations JSON object required (fail-closed)"}
 hits: list[str] = []
 if obs.get("transcript_manually_verified") is not True: hits.append("transcript-not-manually-verified")
 _check_share(obs, hits)
 if obs.get("reviewer_brief_lists_mg_checks") is not True: hits.append("reviewer-brief-missing-mg-checks")
 hits.extend(asr_provenance_hits(obs))
 hits.extend(self_clock_hits(obs, obs.get("captions") if isinstance(obs.get("captions"), list) else None))
 _check_ocr(obs.get("ocr_frames"), hits); _check_static(obs, hits)
 _check_captions(obs.get("captions"), extract_asr_words(obs), hits, obs=obs); _check_diagrams(obs.get("diagrams"), hits)
 return {"ok": not hits, "hits": hits, "error": None if not hits else "motion-graphics gate failed", "max_caption_line_chars": MAX_CAPTION_LINE_CHARS, "max_onset_ms": MAX_ONSET_MS, "asr_path": obs.get("asr_path") or obs.get("aligner_path"), "asr_tool": obs.get("asr_tool") or obs.get("aligner_tool"), "asr_sha256": obs.get("asr_sha256") or obs.get("asr_hash")}
def load_observations(path: Path) -> dict[str, Any] | None:
 if not path.is_file(): return None
 try: data = json.loads(path.read_text(encoding="utf-8"))
 except (OSError, json.JSONDecodeError): return None
 return data["observations"] if isinstance(data, dict) and isinstance(data.get("observations"), dict) else (data if isinstance(data, dict) else None)
