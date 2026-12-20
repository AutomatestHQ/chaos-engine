"""Compact Wave 1/2 tests for #1096 #1097 #1098 #1099 #1100 #1102 #1103 #1104."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DS = ROOT / "addons/design-skills/scripts"
PKG = DS / "design_qc_pkg"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _cli(*args: str) -> tuple[int, dict]:
    p = subprocess.run([sys.executable, str(DS / "design_qc.py"), *args], capture_output=True, text=True, check=False)
    return p.returncode, json.loads(p.stdout)


def test_1096_video_gates_and_bisquare() -> None:
    eng = _load(PKG / "engine.py", "w1_eng")
    okl = _load(PKG / "oklab_palette.py", "w1_okl")
    w = okl.bisquare_weights(9)
    assert len(w) == 9 and abs(sum(w) - 1.0) < 1e-4 and w[0] == 0.0 and w[4] > w[3]
    good = eng.parse_trace_headers_nclx("colour_primaries = 1\ntransfer_characteristics = 1\nmatrix_coefficients = 1\nvideo_full_range_flag = 0")
    assert eng.compare_container_vs_bitstream({"color_primaries": "bt709", "color_transfer": "bt709", "color_space": "bt709", "color_range": "tv"}, good) == []
    bad = eng.parse_trace_headers_nclx("colour_primaries = 2\ntransfer_characteristics = 2\nmatrix_coefficients = 1\nvideo_full_range_flag = 1")
    probs = eng.compare_container_vs_bitstream({"color_primaries": "bt709", "color_transfer": "bt709", "color_space": "bt709", "color_range": "tv"}, bad)
    assert any("2,2,1" in s for s in probs) and any("video_full_range_flag" in s for s in probs)
    dark, bright = bytes([10] * (96 * 54)), bytearray([10] * (96 * 54))
    for r in range(13):
        for c in range(24):
            bright[r * 96 + c] = 220
    frames = [dark if i % 2 == 0 else bytes(bright) for i in range(12)]
    assert not eng.detect_local_flash(frames, 12.0)["ok"]
    assert not eng.detect_local_flash(frames, 12.0)["flagged_tiles"] == []
    seq = [[10.0] * 64 for _ in range(10)]
    seq[3][0] = 90.0
    anom = eng.detect_cell_motion_anomalies(seq, 10.0, max_dead_s=0.3)
    assert not anom["ok"] and anom["pops"] and anom["dead_spans"]
    assert eng.check_pts_av_skew([i / 30.0 for i in range(10)], 0.0, 0.0, 30.0)["ok"]
    assert not eng.check_pts_av_skew([0.0, 0.05, 0.08], 0.03, 0.0, 30.0)["ok"]


def test_1097_hard_ban_non_downgrade_and_delta_rereview(tmp_path: Path) -> None:
    bc = _load(DS / "brief_contract.py", "w1_bc")
    res = bc.enforce_hard_ban_non_downgrade(
        [
            {"hard_ban_id": "HB1", "severity": "P2", "waived": True, "status": "open"},
            {"hard_ban_id": "HB2", "severity": "P0", "status": "refuted", "evidence": "frame-12 verified"},
            {"hard_ban_id": "HB3", "severity": "P0", "status": "refuted"},
        ],
        {"HB1", "HB2", "HB3"},
    )
    assert res["blocked_downgrades"] == ["HB1"] and res["open_hard_bans"] == ["HB1", "HB3"]
    assert res["findings"][0]["severity"] == "P0" and res["findings"][0]["waived"] is False
    dr = bc.format_delta_rereview_context(["frame_12.png"], ["R1"])
    assert dr["changed_files_or_frames"] == ["frame_12.png"] and dr["fixed_issue_ids"] == ["R1"]
    bp, ap = tmp_path / "b.json", tmp_path / "a.json"
    bp.write_text(json.dumps({"required_texts": ["Hi"], "required_hex": ["#112233"], "hard_bans": ["HB1"], "fixed_issue_ids": ["R0"]}), encoding="utf-8")
    ap.write_text(json.dumps({"boxes": ["Hi"], "fills": [{"hex": "#112233", "height": 20}], "findings": [{"hard_ban_id": "HB1", "severity": "minor", "waived": True}]}), encoding="utf-8")
    p = subprocess.run([sys.executable, str(DS / "brief_contract.py"), str(bp), str(ap)], capture_output=True, text=True, check=False)
    data = json.loads(p.stdout)
    assert p.returncode == 1 and data["hard_ban_gate"]["blocked_downgrades"] == ["HB1"] and "delta_rereview" in data


def test_1098_verify_skill_pack_atomic_and_rejections(tmp_path: Path) -> None:
    vp = _load(ROOT / "scripts/ci/verify_skill_pack.py", "w1_vp")
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.md").write_text("# Top\n\nSee [B](b.md#sec-one).\n", encoding="utf-8")
    (src / "b.md").write_text("# Sec One\n\nBody.\n", encoding="utf-8")
    (src / "ok.py").write_text("x = 1\n", encoding="utf-8")
    out1, out2 = tmp_path / "p1.zip", tmp_path / "p2.zip"
    r1 = vp.build_verified_pack(src, ["a.md", "b.md", "ok.py"], out1)
    r2 = vp.build_verified_pack(src, ["ok.py", "b.md", "a.md"], out2)
    assert r1["sha256"] == r2["sha256"] and out1.is_file()

    bad_out = tmp_path / "tampered.zip"
    def tamper(zp: Path) -> None:
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("a.md", b"corrupt")
    with pytest.raises(ValueError):
        vp.build_verified_pack(src, ["a.md", "b.md"], bad_out, tamper_hook=tamper)
    assert not bad_out.exists()

    cases = [
        ("anchor", lambda d: (d / "a.md").write_text("# Top\n[x](b.md#missing)\n", encoding="utf-8"), ["a.md", "b.md"]),
        ("crlf", lambda d: (d / "c.md").write_bytes(b"hi\r\n"), ["c.md"]),
        ("bom", lambda d: (d / "c.md").write_bytes(b"\xef\xbb\xbfhi\n"), ["c.md"]),
        ("bin", lambda d: (d / "pic.png").write_bytes(b"x"), ["pic.png"]),
        ("trav", lambda _d: None, ["../etc/passwd"]),
        ("syntax", lambda d: (d / "bad.py").write_text("def (:\n", encoding="utf-8"), ["bad.py"]),
    ]
    for name, mutate, allow in cases:
        case_dir = tmp_path / f"c_{name}"
        shutil.copytree(src, case_dir)
        mutate(case_dir)
        target = tmp_path / f"{name}.zip"
        with pytest.raises((ValueError, SyntaxError)):
            vp.build_verified_pack(case_dir, allow, target)
        assert not target.exists()

    sym_dir = tmp_path / "c_sym"
    sym_dir.mkdir()
    os.symlink(src / "ok.py", sym_dir / "link.py")
    sym_out = tmp_path / "sym.zip"
    with pytest.raises(ValueError, match="symlink"):
        vp.build_verified_pack(sym_dir, ["link.py"], sym_out)
    assert not sym_out.exists()


def test_1099_component_doc_props_graceful_and_syntax(tmp_path: Path) -> None:
    script = ROOT / "scripts/ci/check_component_doc_props.mjs"
    if not shutil.which("node"):
        pytest.skip("node not installed")
    chk = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True, check=False)
    assert chk.returncode == 0, chk.stderr
    entry = tmp_path / "index.ts"
    doc = tmp_path / "doc.md"
    entry.write_text("export function BisquareStageGround(props: { tone: string; opacity?: number }) { return null; }\n", encoding="utf-8")
    doc.write_text("```tsx\n<BisquareStageGround bogusProp={true} />\n```\n", encoding="utf-8")
    p = subprocess.run(["node", str(script), "--entry", str(entry), str(doc)], capture_output=True, text=True, check=False)
    out = json.loads(p.stdout)
    if p.returncode == 4:
        assert out["status"] == "skipped" and "typescript" in out["reason"]
    else:
        assert p.returncode == 1 and any(e.get("prop") == "bogusProp" for e in out["errors"])


def test_1100_four_judge_and_position_swap() -> None:
    ab = _load(DS / "blind_ab_pair.py", "w1_ab")
    assert not ab.pairwise_order_swapped_gate("A", "A")["passed"]
    assert ab.pairwise_order_swapped_gate("A", "A")["reason"] == "position_bias_split"
    assert ab.pairwise_order_swapped_gate("A", "B")["passed"]
    assert not ab.pairwise_order_swapped_gate("A", "B", hb_hits_candidate=1)["passed"]
    assert ab.pairwise_order_swapped_gate("tie", "tie", margin_tie=True)["passed"]
    j1 = ab.judge1_expectation_grade({"width": 1080, "height": 1920, "fps": 30, "rec709": True, "stillness_pct": 0.5, "loop_seam_ratio": 1.2, "lufs": -14.0, "true_peak_dbtp": -1.6}, {"width": 1080, "height": 1920, "fps": 30, "target_lufs": -14.0})
    scores = {d: 85 for d in ab.JUDGE_DIMENSIONS}
    ok_j = {"scores": scores, "saw_source_or_notes": False}
    assert ab.evaluate_4judge_contract(j1, ok_j, {**ok_j, "hard_ban_hits": []}, ok_j)["passed"]
    assert not ab.evaluate_4judge_contract(j1, {**ok_j, "saw_source_or_notes": True}, ok_j, ok_j)["passed"]


def test_1102_critic_median_calibration_and_revert() -> None:
    dr = _load(DS / "design_round.py", "w1_dr")
    agg = dr.aggregate_critics(
        [
            {"scores": {"motion": 90, "sound": 80}, "vision_only": True},
            {"scores": {"motion": 75, "sound": 88}},
        ],
        calibration_offset=-20.0,
        target_bar=75.0,
    )
    assert agg["needs_tiebreaker"] is True and agg["tiebreaker_axes"] == ["motion"]
    assert agg["raw_medians"]["motion"] == 82.5 and agg["calibrated_medians"]["motion"] == 62.5
    assert agg["raw_medians"]["sound"] == 88.0 and agg["stop_gate_pass"] is False
    assert dr.compute_calibration_offset(62.5, 82.5) == -20.0
    assert dr.tag_claim_basis({"ran": True, "howObtained": "measured"}) == "measured"
    assert dr.tag_claim_basis({"note": "looks good"}) == "eyeballed"
    rounds = [
        {"round": 1, "commit": "aaa111", "mechanical_pass": True, "calibrated_score": 82},
        {"round": 2, "commit": "bbb222", "mechanical_pass": True, "calibrated_score": 71},
        {"round": 3, "commit": "ccc333", "mechanical_pass": True, "calibrated_score": 74},
    ]
    best = dr.select_best_round(rounds)
    assert best["best_round_commit"] == "aaa111" and best["revert_required"] is True
    assert len(dr.compact_resume_state("BRIEF.md", rounds)["last_rounds"]) == 2


@pytest.mark.parametrize(
    ("rule", "html"),
    [
        ("MS-01", "<script>tl.to('.a',{x:10});</script>"),
        ("MS-02", "<script>tl.fromTo('.a',{x:0},{x:1}); tl.fromTo('.a',{x:1},{x:2});</script>"),
        ("MS-03", "<style>.a{opacity:0}</style><script>tl.fromTo('.a',{x:0},{x:1});</script>"),
        ("MS-04", "<script>tl.fromTo('.a',{x:0},{x:1,repeat:-1});</script>"),
        ("MS-05", "<script>fetch('/x').then(()=>tl.fromTo('.a',{x:0},{x:1}));</script>"),
        ("MS-06", "<script>video.play(); video.currentTime = 1;</script>"),
        ("MS-07", "<script>const r = Math.random(); requestAnimationFrame(f);</script>"),
        ("MS-08", "<video id='v'></video><script>tl.fromTo('#v',{x:0},{x:10});</script>"),
        ("MS-09", "<style>@font-face{font-family:X;src:url(x.woff2)}</style><script></script>"),
    ],
)
def test_1103_motion_seek_lint_rules(tmp_path: Path, rule: str, html: str) -> None:
    fp = tmp_path / f"{rule}.html"
    fp.write_text(html, encoding="utf-8")
    code, data = _cli("--check-motion-html", str(fp))
    assert code == 1 and rule in data["rules"], data


def test_1103_clean_rtl_fromto_passes(tmp_path: Path) -> None:
    fp = tmp_path / "rtl.html"
    fp.write_text(
        '<html dir="rtl" data-duration="5"><style>@font-face{font-family:Cairo;src:url(c.woff2)}.card{opacity:0}</style>'
        '<script>document.fonts.load("16px Cairo");'
        'tl.fromTo(".card",{opacity:0,x:0},{opacity:1,x:10});'
        'tl.fromTo(".card",{opacity:1,x:10},{opacity:1,x:20,immediateRender:false});</script></html>',
        encoding="utf-8",
    )
    code, data = _cli("--check-motion-html", str(fp))
    assert code == 0 and data["hits"] == [], data


def test_1104_palette_delta_e2000_and_sprite_qc(tmp_path: Path) -> None:
    okl = _load(PKG / "oklab_palette.py", "w1_okl2")
    assert abs(okl.delta_e_2000((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485)) - 2.0425) < 0.01
    p_ok = tmp_path / "ok.json"
    p_ok.write_text(json.dumps({"pairs": [{"name": "navy", "expected": "#101820", "actual": "#101820"}]}), encoding="utf-8")
    code, data = _cli("--check-palette", str(p_ok))
    assert code == 0 and data["results"][0]["delta_e00"] == 0.0
    p_bad = tmp_path / "bad.json"
    p_bad.write_text(json.dumps({"pairs": [{"name": "brand", "expected": "#2563EB", "actual": "#1D4ED8"}]}), encoding="utf-8")
    code, data = _cli("--check-palette", str(p_bad))
    assert code == 1 and data["results"][0]["delta_e00"] > 2.0

    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")

    def make_sprite(block: int, fringe_frac: float = 0.0, invert: bool = False) -> Path:
        arr = np.zeros((32, 32, 4), dtype=np.uint8)
        for y in range(4, 28):
            for x in range(4, 28):
                alt = (((x - 4) // block) + ((y - 4) // block)) % 2 == 0
                if invert:
                    alt = not alt
                arr[y, x] = (40, 120, 220, 255) if alt else (220, 160, 40, 255)
        n_fringe = int((24 * 24) * fringe_frac)
        if n_fringe:
            ys, xs = np.where(arr[..., 3] > 0)
            for idx in range(n_fringe):
                arr[ys[idx], xs[idx]] = (255, 0, 255, 255)
        out = tmp_path / f"sp_{block}_{fringe_frac}_{invert}.png"
        Image.fromarray(arr, mode="RGBA").save(out)
        return out

    clean1 = make_sprite(4)
    clean2 = make_sprite(4)
    code, data = _cli("--check-sprite", str(clean1), str(clean2))
    assert code == 0, data

    fringed = make_sprite(4, fringe_frac=0.04)
    code, data = _cli("--check-sprite", str(fringed))
    assert code == 1 and any("residue" in s for s in data["problems"]), data

    dbl = make_sprite(8)
    code, data = _cli("--check-sprite", str(clean1), str(dbl))
    assert code == 1 and any("pitch wobble" in s for s in data["problems"]), data
