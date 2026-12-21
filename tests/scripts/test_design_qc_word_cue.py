"""Word-cue gate: missing evidence fails closed. No ASR model is run."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("design_qc_wordcue", ROOT / "addons/design-skills/scripts/design_qc.py")
design_qc = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = design_qc
assert _SPEC.loader is not None
_SPEC.loader.exec_module(design_qc)

def _line(**overrides: object) -> dict:
    line = {
        "text": "Fluent waits.",
        "words": [{"text": "Fluent", "start": 0.0, "end": 0.42}, {"text": "waits", "start": 0.42, "end": 0.9}, ],
        "picture": "queue holds one job",
        "take": "vo/01-fluent.wav",
        "word": "Fluent",
        "overflow": False,
    }
    line.update(overrides)
    return line

def _data(*lines: dict, draft: bool = False) -> dict:
    payload: dict = {"lines": list(lines) or [_line()]}
    if draft:
        payload["draft"] = True
    return payload

def _reasons(data: dict, whisper: Path | None) -> list[str]:
    return design_qc.word_cue_reasons(data, whisper)

def test_addon_whisper_binary_is_absent() -> None:
    assert design_qc.addon_whisper_bin() is None

def test_overflow_text_fails(tmp_path: Path) -> None:
    whisper = tmp_path / "whisper-cli"
    whisper.write_bytes(b"")
    missing = _data(_line())
    del missing["lines"][0]["overflow"]
    assert _reasons(missing, whisper) == ["overflow-text"]
    assert _reasons(_data(_line(overflow=True)), whisper) == ["overflow-text"]
    assert _reasons(_data(_line(overflow="title clipped")), whisper) == ["overflow-text"]

def test_missing_take_fails(tmp_path: Path) -> None:
    whisper = tmp_path / "whisper-cli"
    whisper.write_bytes(b"")
    gone = _data(_line())
    del gone["lines"][0]["take"]
    assert _reasons(gone, whisper) == ["missing-take"]
    assert _reasons(_data(_line(take="  ")), whisper) == ["missing-take"]

def test_scratch_take_fails_when_shipped(tmp_path: Path) -> None:
    whisper = tmp_path / "whisper-cli"
    whisper.write_bytes(b"")
    scratch = _data(_line(take="vo/line.scratch.wav"))
    assert _reasons(scratch, whisper) == ["scratch-take"]
    assert _reasons(_data(_line(take="vo/scratch.wav")), whisper) == []

def test_cue_without_word_fails(tmp_path: Path) -> None:
    whisper = tmp_path / "whisper-cli"
    whisper.write_bytes(b"")
    unnamed = _data(_line())
    del unnamed["lines"][0]["word"]
    assert _reasons(unnamed, whisper) == ["cue-without-word"]
    assert _reasons(_data(_line(word="")), whisper) == ["cue-without-word"]
    assert _reasons(_data(_line(word="Sleep")), whisper) == ["cue-without-word"]

def test_shipped_missing_whisper_fails(tmp_path: Path, capsys) -> None:
    path = tmp_path / "timings.json"
    path.write_text(json.dumps(_data()), encoding="utf-8")
    code = design_qc.main(["wordcue", str(path)])
    out = capsys.readouterr().out
    assert code != 0
    assert "missing-whisper" in out

def test_draft_allows_missing_whisper_and_scratch_take(tmp_path: Path, capsys) -> None:
    path = tmp_path / "timings.json"
    path.write_text(json.dumps(_data(_line(take="vo/line.scratch.wav"), draft=True)), encoding="utf-8", )
    code = design_qc.main(["wordcue", str(path)])
    out = capsys.readouterr().out
    assert code == 0
    assert '"status": "pass"' in out

def test_shipped_fake_timing_passes_without_running_whisper(tmp_path: Path) -> None:
    marker = tmp_path / "whisper-ran"
    whisper = tmp_path / "whisper-cli"
    whisper.write_text(f"#!/bin/sh\ntouch {marker}\n", encoding="utf-8")
    whisper.chmod(0o755)
    assert _reasons(_data(), whisper) == []
    assert not marker.exists()

def _review_line(**overrides: object) -> dict:
    line = {
        "text": "Fluent waits.",
        "words": [{"text": "Fluent", "start": 0.0, "end": 0.4}, {"text": "waits", "start": 0.4, "end": 0.8}, ],
        "word": "Fluent",
        "cue_at": 0.0,
        "cues": ["Fluent"],
        "picture": "queue holds one job",
        "take": "vo/01-fluent.wav",
    }
    line.update(overrides)
    return line

def _aspect(**overrides: object) -> dict:
    block = {"laid_out": True, "cropped": False, "overflow": False, "overlap": False}
    block.update(overrides)
    return block

def _good_review(**overrides: object) -> dict:
    payload = {
        "fps": 30,
        "lines": [_review_line()],
        "formats": {"16:9": _aspect(), "9:16": _aspect()},
        "hero": {"16:9": {"x": 0.3, "y": 0.2, "w": 0.4, "h": 0.4}, "9:16": {"x": 0.2, "y": 0.15, "w": 0.6, "h": 0.5}, },
        "score_payoff": {"start": 8.0, "end": 10.0, "score_db": -28.0, "vo_db": -16.0},
    }
    payload.update(overrides)
    return payload

def _sync(fps: float, cue_at: float, start: float = 1.0) -> dict:
    return {"fps": fps, "lines": [_review_line(word="Fluent", cue_at=cue_at, words=[{"text": "Fluent", "start": start, "end": start + 0.4}], )], }

def test_cue_sync_tolerance_is_three_frames_or_150ms() -> None:
    assert design_qc.cue_sync_reasons(_sync(60, 1.150)) == []
    assert design_qc.cue_sync_reasons(_sync(60, 1.151)) == ["cue-sync"]
    assert design_qc.cue_sync_reasons(_sync(10, 1.3)) == []
    assert design_qc.cue_sync_reasons(_sync(10, 1.301)) == ["cue-sync"]
    assert design_qc.cue_sync_reasons(_sync(30, 1.12)) == []
    missing = _good_review()
    del missing["fps"]
    assert design_qc.cue_sync_reasons(missing) == ["missing-cue-sync"]
    no_cue = _good_review()
    del no_cue["lines"][0]["cue_at"]
    assert design_qc.cue_sync_reasons(no_cue) == ["missing-cue-sync"]

def test_retake_retimes_only_the_replaced_line() -> None:
    other = _review_line(word="Sleep", cues=["Sleep"], take="vo/02-sleep.wav", cue_at=1.0, words=[{"text": "Sleep", "start": 1.0, "end": 1.4}])
    before = [_review_line(), other]
    moved = _review_line(cue_at=0.5, words=[{"text": "Fluent", "start": 0.5, "end": 0.9}, {"text": "waits", "start": 0.9, "end": 1.3}, ], )
    assert design_qc.retake_reasons(before, [moved, other], 0, 30) == []
    stale = _review_line(cue_at=0.0, words=[{"text": "Fluent", "start": 0.5, "end": 0.9}, {"text": "waits", "start": 0.9, "end": 1.3}, ], )
    assert design_qc.retake_reasons(before, [stale, other], 0, 30) == ["retake-stale-cue"]
    assert design_qc.retake_reasons(before, before, 0, 30) == ["retake-unchanged"]
    drifted = dict(other)
    drifted["take"] = "vo/02-sleep-again.wav"
    assert "retake-other-moved" in design_qc.retake_reasons(before, [moved, drifted], 0, 30)
    payload = _good_review(lines=[stale, other], fps=30)
    payload["retake"] = {"index": 0, "before": before}
    assert "retake-stale-cue" in design_qc.word_review_reasons(payload)["reasons"]

def test_orphaned_cue_fails() -> None:
    assert design_qc.orphaned_cue_reasons(_good_review()) == []
    renamed = _good_review()
    renamed["lines"][0]["cues"] = ["Sleep"]
    assert design_qc.orphaned_cue_reasons(renamed) == ["orphaned-cue"]
    gone = _good_review()
    del gone["lines"][0]["cues"]
    assert design_qc.orphaned_cue_reasons(gone) == ["orphaned-cue"]

def test_narration_pace_cap_and_wpm_report() -> None:
    ok = design_qc.narration_pace_report(_good_review())
    assert ok["reasons"] == []
    assert ok["wps"] == [2.5]
    assert ok["wpm"] == [150.0]
    assert ok["wpm_band"] == [140, 160]
    assert ok["wps_max"] == 3.5

    def paced(count: int, end: float) -> dict:
        words = []
        for index in range(count):
            start = 0.0 if index == 0 else index * (end / count)
            stop = end if index == count - 1 else start + (end / count) * 0.5
            words.append({"text": f"w{index}", "start": start, "end": stop})
        return _good_review(lines=[_review_line(words=words, word="w0", cues=["w0"], cue_at=0.0)])

    cap = design_qc.narration_pace_report(paced(7, 2.0))
    assert "pace-fast" not in cap["reasons"]
    assert "pace-band" in cap["reasons"]
    assert cap["wps"] == [3.5]
    assert cap["wpm"] == [210.0]
    fast = design_qc.narration_pace_report(paced(7, 1.9))
    assert "pace-fast" in fast["reasons"]
    assert "pace-band" in fast["reasons"]
    slow = design_qc.narration_pace_report(paced(2, 1.0))
    assert slow["reasons"] == ["pace-band"]
    assert slow["wpm"] == [120.0]
    assert design_qc.narration_pace_report({"lines": []})["reasons"] == ["missing-pace"]

def test_format_overflow_requires_both_layouts() -> None:
    assert design_qc.format_layout_reasons(_good_review()) == []
    wide = _good_review()
    wide["formats"]["16:9"]["overflow"] = True
    assert design_qc.format_layout_reasons(wide) == ["overflow-16:9"]
    tall = _good_review()
    tall["formats"]["9:16"]["overlap"] = True
    assert design_qc.format_layout_reasons(tall) == ["overflow-9:16"]
    crop = _good_review()
    crop["formats"]["16:9"]["cropped"] = True
    assert "cropped-16:9" in design_qc.format_layout_reasons(crop)
    relaid = _good_review()
    relaid["formats"]["9:16"]["laid_out"] = False
    assert "cropped-9:16" in design_qc.format_layout_reasons(relaid)
    missing = _good_review()
    del missing["formats"]["9:16"]
    assert design_qc.format_layout_reasons(missing) == ["missing-format-9:16"]

def test_hero_anchor_inside_both_frames() -> None:
    assert design_qc.hero_anchor_reasons(_good_review()) == []
    off = _good_review()
    off["hero"]["9:16"] = {"x": 0.8, "y": 0.2, "w": 0.3, "h": 0.2}
    assert design_qc.hero_anchor_reasons(off) == ["hero-anchor"]
    gone = _good_review()
    del gone["hero"]
    assert design_qc.hero_anchor_reasons(gone) == ["missing-hero"]
    waived = _good_review(hero=None, hero_waiver="no hero in this piece")
    assert design_qc.hero_anchor_reasons(waived) == []

def test_score_stem_payoff_window() -> None:
    ok = design_qc.score_payoff_report(_good_review())
    assert ok["reasons"] == []
    assert ok["score_db"] == -28.0
    assert ok["vo_db"] == -16.0
    quiet = _good_review()
    quiet["score_payoff"]["vo_db"] = -30.0
    assert design_qc.score_payoff_report(quiet)["reasons"] == ["score-payoff"]
    point = _good_review()
    point["score_payoff"]["end"] = 8.0
    assert design_qc.score_payoff_report(point)["reasons"] == ["score-payoff"]
    gone = _good_review()
    del gone["score_payoff"]
    assert design_qc.score_payoff_report(gone)["reasons"] == ["score-payoff"]
    waived = _good_review(score_payoff=None, score_waiver="no score stem")
    assert design_qc.score_payoff_report(waived)["reasons"] == []

def test_wordreview_logs_wpm_and_fails_closed(tmp_path: Path, capsys) -> None:
    path = tmp_path / "timings.json"
    path.write_text(json.dumps(_good_review()), encoding="utf-8")
    code = design_qc.main(["wordreview", str(path)])
    out = capsys.readouterr().out
    assert code == 0
    assert '"status": "pass"' in out
    assert '"wpm": [150.0]' in out
    assert '"wpm_band": [140, 160]' in out
    assert '"wps_max": 3.5' in out
    empty = tmp_path / "empty.json"
    empty.write_text("  \n", encoding="utf-8")
    assert design_qc.main(["wordreview", str(empty)]) != 0
    assert "empty-file" in capsys.readouterr().out
    bare = tmp_path / "bare.json"
    bare.write_text("{}", encoding="utf-8")
    assert design_qc.main(["wordreview", str(bare)]) != 0
    failed = capsys.readouterr().out
    for reason in ("missing-pace", "missing-cue-sync", "orphaned-cue", "missing-format", "missing-hero", "score-payoff"):
        assert reason in failed

def test_d24_card_example_and_wordtiming_gates(tmp_path: Path, capsys) -> None:
    import re

    card = ROOT / "addons" / "design-skills" / "references" / "word-timed-explainer.md"
    blocks = re.findall(r"^ *```json\n(.*?)^ *```", card.read_text(encoding="utf-8"), re.S | re.M)
    assert len(blocks) == 1
    ex_path = tmp_path / "ex.json"
    ex_path.write_text(json.dumps(json.loads(blocks[0])), encoding="utf-8")
    for gate in ("wordtiming", "wordcue", "wordreview"):
        assert design_qc.main([gate, str(ex_path)]) == 0, gate
    bad_ex = json.loads(ex_path.read_text(encoding="utf-8"))
    del bad_ex["hero"]
    ex_path.write_text(json.dumps(bad_ex), encoding="utf-8")
    assert design_qc.main(["wordreview", str(ex_path)]) != 0

    wt_path = tmp_path / "wt.json"
    for raw, reason in (
        ("", "empty-file"), ("{}", "missing-lines"), (json.dumps({"lines": []}), "missing-lines"),
        (json.dumps({"lines": [{"text": "Fluent waits.", "words": [], "picture": "queue holds"}]}), "no-words"),
        (json.dumps({"lines": [{"text": "Fluent waits.", "words": [{"text": "Fluent", "start": 0.0, "end": 0.4}], "picture": ""}]}), "no-picture"),
        (json.dumps({"lines": [{"text": "  ", "words": [{"text": "Fluent", "start": 0.0, "end": 0.4}], "picture": "queue holds"}]}), "empty-text"),
        (json.dumps({"lines": [{"text": "Fluent waits.", "words": [{"text": "Fluent", "start": 0.4, "end": 0.4}], "picture": "queue holds"}]}), "end-not-after-start"),
    ):
        wt_path.write_text(raw, encoding="utf-8")
        assert design_qc.main(["wordtiming", str(wt_path)]) != 0 and reason in capsys.readouterr().out
    wt_path.write_text(json.dumps({"lines": [{"text": "Fluent waits.", "words": [{"text": "Fluent", "start": 0.0, "end": 0.42}, {"text": "waits", "start": 0.42, "end": 0.9}], "picture": "queue holds one job"}, {"text": "Sleep guesses.", "words": [{"text": "Sleep", "start": 1.0, "end": 1.4}], "picture": "clock drifts off the cue"}]}), encoding="utf-8")
    assert design_qc.main(["wordtiming", str(wt_path)]) == 0 and '"status": "pass"' in capsys.readouterr().out

def _load_design_script(stem: str):
    import importlib.util
    p = ROOT / "addons" / "design-skills" / "scripts" / f"{stem}.py"
    spec = importlib.util.spec_from_file_location(f"test_711_{stem}", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def test_issue_711_avatar_rig_shorts_dubbing_c2pa_and_course_studio(tmp_path: Path) -> None:
    import math, pytest, zipfile

    # 1. Portrait rig: adaptive matte, clean-lip infill, 60 fps springs & strict QA
    rig = _load_design_script("portrait_rig")
    px = [[(10, 10, 10) for _ in range(8)] for _ in range(8)]
    px[3][3] = px[3][4] = px[4][3] = px[4][4] = (200, 150, 120)
    matte = rig.compute_adaptive_matte(px)
    assert matte[0][0] == 0.0 and matte[3][3] > 0.8
    inpainted = rig.clean_lip_inpaint(px, (3, 3, 2, 2))
    assert inpainted[3][3] != (200, 150, 120)
    frames = rig.simulate_60fps_springs([{"start": 0.05, "end": 0.35, "value": "A"}], duration_s=0.9, silence_windows=[(0.45, 0.90)])
    dbs = [-12.0 if 2 <= i <= 23 else -50.0 for i in range(len(frames))]
    qa_pass = rig.qa_sync_and_closure(dbs, frames, strict=True)
    assert qa_pass["status"] == "PASS" and qa_pass["pause_closure_ratio"] >= 0.98, qa_pass

    # 2. Short pipeline: Remotion TSX templates, V07 scrim autotune, 0.8/1.5/1.7 hook continuity & B-roll cap
    for tpl in ("Short.tsx", "PhraseCaption.tsx", "AvatarSlot.tsx", "EndCard.tsx", "theme.ts", "fonts.ts"):
        assert (ROOT / "addons" / "design-skills" / "templates" / "remotion-short" / tpl).is_file()
    sp = _load_design_script("short_pipeline")
    bk = {"caption_text_hex": "#FFFFFF", "caption_scrim_hex": "#000000"}
    cues_ok = [{"start": 0.0, "end": 2.0, "y": 500, "underlay_rgb": (0.85, 0.85, 0.85)}]
    broll_ok = {"clips": [{"duration_s": 2.5, "transform": "crop+scale", "license": "CC-BY-4.0"}]}
    res_short = sp.prevalidate_short_plan(brand_kit=bk, cues=cues_ok, broll_manifest=broll_ok, fps=30)
    assert res_short["status"] == "PASS" and res_short["tuned_cues"][0]["contrast_ratio"] >= 7.0
    assert "-g" in res_short["ffmpeg_args"]
    res_bad_broll = sp.prevalidate_short_plan(brand_kit=bk, cues=cues_ok, broll_manifest={"clips": [{"duration_s": 3.5, "transform": "", "license": ""}]})
    assert res_bad_broll["status"] == "FAIL" and len(res_bad_broll["errors"]) == 3

    # 3. Dub & caption: atempo == 1.0 hard invariant, onset snapper, pink-noise bed, post-trim gate
    dub = _load_design_script("dub_and_caption")
    with pytest.raises(ValueError):
        dub.solve_dub_slots_dp([{"max_duration_s": 2.0, "candidates": [{"duration_s": 1.0, "rank": 1}]}], atempo=1.15)
    solved = dub.solve_dub_slots_dp([{"max_duration_s": 2.0, "candidates": [{"duration_s": 2.5, "rank": 1}, {"duration_s": 1.4, "rank": 2}]}], atempo=1.0)
    assert solved["atempo"] == 1.0 and solved["selected"][0]["duration_s"] == 1.4
    stem = [0.0] * 320 + [0.6 * math.sin(i * 0.2) for i in range(640)]
    snap = dub.snap_word_onsets([{"word": "hello", "start": 0.03, "end": 0.1}], stem, sample_rate=16000)
    assert snap["snapped"] == 1 and snap["total"] == 1
    assert "\u2067" in dub.wrap_bidi_isolates("مرحبا?") and "؟" in dub.wrap_bidi_isolates("مرحبا?")
    gate_fail = dub.post_trim_speech_gate([{"text": "AcmeCorp costs $500", "mid_word_splice": True}], denylist=("AcmeCorp",), source_title="Don't skip tests", edited_title="Skip tests")
    assert gate_fail["status"] == "FAIL" and len(gate_fail["findings"]) == 4
    # Word-boundary negation prevents false positives on words containing 'no' (Python, Node, know)
    gate_ok = dub.post_trim_speech_gate([{"text": "Clean Python and Node tutorial"}], source_title="Python guide", edited_title="Node overview")
    assert gate_ok["status"] == "PASS" and not gate_ok["findings"]

    # 4. synth_bgm_sfx, blind_ab_pair, presenter_matte, c2pa_provenance + design_qc integration
    bgm = _load_design_script("synth_bgm_sfx")
    wav_p = tmp_path / "bgm.wav"
    assert bgm.synthesize_bgm_wav(wav_p, duration_s=0.3)["target_lufs"] == -22.0 and wav_p.is_file()
    ab = _load_design_script("blind_ab_pair")
    a_mp4, b_mp4 = tmp_path / "a.mp4", tmp_path / "b.mp4"
    a_mp4.write_bytes(b"render-A"); b_mp4.write_bytes(b"render-B")
    pair = ab.create_blind_ab_pair(a_mp4, b_mp4, out_dir=tmp_path / "ab")
    assert Path(pair["key_file"]).is_file() and len(ab.generate_expressive_script("CI")) == 5
    matte_mod = _load_design_script("presenter_matte")
    assert matte_mod.choose_matting_mode(static_bg=True, bg_uniformity=0.9)["mode"] == "framing-fast-path"
    assert matte_mod.choose_matting_mode(static_bg=False, bg_uniformity=0.5)["mode"] == "temporal-rvm-onnx-cpu"
    c2pa = _load_design_script("c2pa_provenance")
    asset = tmp_path / "clip.mp4"
    asset.write_bytes(b"ftypmp42c2padata")
    assert c2pa.inspect_c2pa_and_tos(asset, manifest={"license": "CC-BY-4.0"})["status"] == "PASS"
    assert c2pa.inspect_c2pa_and_tos(asset, manifest={"license": "non-commercial"})["status"] == "FAIL"
    assert design_qc.main(["c2pa", str(asset)]) == 0

    # 5. Optional addons/course-studio (--with-course-studio) & repo builder + preflight
    import importlib.util
    cs_dir = ROOT / "addons" / "course-studio"
    assert (cs_dir / "addon.json").is_file()
    rb_spec = importlib.util.spec_from_file_location("crb_711", cs_dir / "scripts" / "course_repo_builder.py")
    crb = importlib.util.module_from_spec(rb_spec); rb_spec.loader.exec_module(crb)
    cp_spec = importlib.util.spec_from_file_location("cp_711", cs_dir / "scripts" / "course_preflight.py")
    cp = importlib.util.module_from_spec(cp_spec); cp_spec.loader.exec_module(cp)
    res_repo = crb.build_course_repo({"title": "Python Mastery", "lessons": [{"slug": "intro", "starter_files": {"ex.py": "# todo\n"}, "solution_files": {"ex.py": "print(1)\n"}}]}, out_repo=tmp_path / "course-git", extracts_dir=tmp_path / "extracts")
    assert res_repo["branches"] == ["lesson-01-intro"]
    assert cp.check_course_preflight({"ai_disclosure_present": True, "pricing": {"amount": 49, "coupon_expires": "2099-01-01"}, "chapters": [{"id": "01", "caption_path": "01.srt", "lufs": -16.0, "deck": {"width": 1920, "height": 1080, "fg": "#FFFFFF", "bg": "#0D1117"}}]}, today="2026-12-09")["status"] == "PASS"
    assert cp.check_course_preflight({"ai_disclosure_present": False, "pricing": {"amount": -5, "coupon_expires": "2020-01-01"}, "chapters": [{"id": "01", "caption_path": "", "lufs": -30.0, "deck": {"width": 1280, "height": 720, "fg": "#777777", "bg": "#666666"}}]}, today="2026-12-09")["status"] == "FAIL"
    assert "course-studio" in (ROOT / "harness" / "runtime" / "install_options.py").read_text(encoding="utf-8")

    # 6. Studio Master v7.3: DriveFolderClient (mock HTTP + /favicon.ico OAuth resilience + .superseded skip + (Done) rename) & violet-safe chroma key
    import http.server, threading, urllib.parse, urllib.request, zipfile
    assert sp.parse_drive_id("https://drive.google.com/drive/folders/1IX7VL4j0M1-AJmmV5lJAmg9RvqvVi4sJ") == "1IX7VL4j0M1-AJmmV5lJAmg9RvqvVi4sJ"
    diag = sp.oauth_preflight_diagnostics("proj-123")
    assert "auth/audience?project=proj-123" in diag and "drive.googleapis.com?project=proj-123" in diag
    assert "-vn" in sp.build_audio_only_stem_args(tmp_path / "in.mp4", tmp_path / "out.m4a", 45.0)

    # Violet interior pixel survives strict #FF00FF chroma key while pure #FF00FF corners become transparent
    grid = [[(255, 0, 255, 255) for _ in range(7)] for _ in range(7)]
    for yy in range(2, 5):
        for xx in range(2, 5):
            grid[yy][xx] = (142, 58, 222, 255)
    keyed = matte_mod.chroma_key_rgba_grid(grid)
    assert keyed[0][0][3] == 0 and keyed[3][3][3] == 255 and keyed[3][3][2] == 222
    decontam = matte_mod.decontaminate_foreground_halo_rgb((0.75, 0.75, 0.75), (0.9, 0.9, 0.9), 0.5)
    assert decontam[0] < 0.75 and "cas=0.45" in matte_mod.hd_portrait_restore_filterchain("lut.png")

    # Exclusive-console unmentioned logo guard, callout dwell floor, and 2-frame ping-pong loop rejection
    v7_errs = sp.audit_studio_master_v7_guards(
        spoken_script="FromSoftware crafted Gothic environmental mysteries.",
        visible_logos=["PlayStation 4", "FromSoftware"],
        callouts=[{"duration_s": 1.2}, {"duration_s": 2.7}],
        sprite_sequences=[{"frames": ["a.png", "b.png"], "loop": True}, {"frames": ["1.png", "2.png", "3.png"], "loop": False}],
    )
    assert len(v7_errs) == 3 and any("PlayStation 4" in e for e in v7_errs)

    # Mock OAuth + Drive v3 server test (/favicon.ico before ?code=, Doc export, .superseded skip, resumable upload, idempotent (Done) rename)
    ep_zip_buf = tmp_path / "bundle_v7.zip"
    with zipfile.ZipFile(ep_zip_buf, "w") as zf:
        zf.writestr("SKILL.md", "# studio kit\n")
    state = {"folder_name": "Gothic Mystery Episode", "uploaded": []}

    class _MockDriveHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            if self.path == "/token":
                self._json(200, {"access_token": "tok_ok", "refresh_token": "ref_ok"})
            elif self.path.startswith("/upload/drive/v3/files"):
                self.send_response(200)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/upload_session/1")
                self.end_headers()
            else:
                self._json(404, {})

        def do_PUT(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(n)
            state["uploaded"].append(n)
            self._json(200, {"id": "up_1", "name": "final.mp4"})

        def do_PATCH(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            state["folder_name"] = body["name"]
            self._json(200, {"id": "fold_1234567890", "name": state["folder_name"]})

        def do_GET(self):  # noqa: N802
            if "/export?" in self.path:
                self.send_response(200); self.end_headers(); self.wfile.write(b"script text")
            elif "alt=media" in self.path:
                self.send_response(200); self.end_headers(); self.wfile.write(ep_zip_buf.read_bytes())
            elif self.path.startswith("/drive/v3/files/fold_1234567890"):
                self._json(200, {"id": "fold_1234567890", "name": state["folder_name"], "mimeType": "application/vnd.google-apps.folder"})
            elif self.path.startswith("/drive/v3/files?"):
                self._json(200, {"files": [
                    {"id": "old_z", "name": "old.superseded", "mimeType": "application/zip", "modifiedTime": "2026-12-09T01:00:00Z"},
                    {"id": "doc_1", "name": "Script", "mimeType": "application/vnd.google-apps.document", "modifiedTime": "2026-12-09T02:00:00Z"},
                    {"id": "zip_1", "name": "all_in_one.zip", "mimeType": "application/zip", "modifiedTime": "2026-12-09T03:00:00Z"},
                ]})
            else:
                self._json(404, {})

        def _json(self, code, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(raw)

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockDriveHandler)
    t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
    t_srv.start()
    base_url = f"http://127.0.0.1:{srv.server_port}"
    try:
        sec_file = tmp_path / "client_secret.json"
        sec_file.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "csec", "project_id": "p1"}}), encoding="utf-8")
        tok_out = tmp_path / "oauth.json"
        orig_wb = sp.webbrowser.open
        def _fake_wb(url: str) -> bool:
            redir = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["redirect_uri"][0]
            def _hit():
                urllib.request.urlopen(f"{redir}/favicon.ico", timeout=5).read()
                urllib.request.urlopen(f"{redir}/?code=ok_code", timeout=5).read()
            threading.Thread(target=_hit, daemon=True).start()
            return True
        sp.webbrowser.open = _fake_wb
        try:
            ores = sp.interactive_oauth_login(sec_file, tok_out, token_url=f"{base_url}/token", open_browser=True)
        finally:
            sp.webbrowser.open = orig_wb
        assert ores["access_token"] == "tok_ok" and tok_out.is_file()

        dc = sp.DriveFolderClient("tok_ok", api_base=base_url)
        wdir = tmp_path / "work"
        pulled = dc.pull_workspace("fold_1234567890", wdir)
        assert len(pulled["downloadedFiles"]) == 2 and (wdir / "episode" / "SKILL.md").is_file()
        (wdir / "output" / "render_final.mp4").write_bytes(b"mp4bytes")
        comp = dc.complete_workspace("fold_1234567890", wdir, prefix="(Done) ", cleanup=False)
        assert comp["folderRename"]["renamed"] is True and state["folder_name"].startswith("(Done) ")
        assert dc.mark_folder_done("fold_1234567890", prefix="(Done) ")["renamed"] is False
    finally:
        srv.shutdown()
        srv.server_close()
