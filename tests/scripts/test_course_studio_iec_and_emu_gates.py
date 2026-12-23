#!/usr/bin/env python3
"""Unit tests for course-studio Dual-State Red/Green IEC lab probing and pure-OOXML EMU slide gates."""
from __future__ import annotations
import importlib.util, sys, tempfile, unittest, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

def _load_mod(name: str, rel_path: str):
    fp = Path(__file__).resolve().parents[2] / rel_path
    spec = importlib.util.spec_from_file_location(name, fp)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return mod

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"

def _write_minimal_pptx(dest: Path, shapes_emu: list[tuple[int, str, int, int, int, int]], motion: tuple[str, str] | None = None) -> None:
    pres = ET.Element(f"{{{P_NS}}}presentation")
    ET.SubElement(pres, f"{{{P_NS}}}sldSz", {"cx": "18288000", "cy": "10287000"})
    sld = ET.Element(f"{{{P_NS}}}sld")
    csld = ET.SubElement(sld, f"{{{P_NS}}}cSld")
    tree = ET.SubElement(csld, f"{{{P_NS}}}spTree")
    for sid, name, x, y, cx, cy in shapes_emu:
        sp = ET.SubElement(tree, f"{{{P_NS}}}sp")
        nv = ET.SubElement(sp, f"{{{P_NS}}}nvSpPr")
        ET.SubElement(nv, f"{{{P_NS}}}cNvPr", {"id": str(sid), "name": name})
        sp_pr = ET.SubElement(sp, f"{{{P_NS}}}spPr")
        xfrm = ET.SubElement(sp_pr, f"{{{A_NS}}}xfrm")
        ET.SubElement(xfrm, f"{{{A_NS}}}off", {"x": str(x), "y": str(y)})
        ET.SubElement(xfrm, f"{{{A_NS}}}ext", {"cx": str(cx), "cy": str(cy)})
    if motion:
        spid, path = motion
        timing = ET.SubElement(sld, f"{{{P_NS}}}timing")
        tn = ET.SubElement(timing, f"{{{P_NS}}}tnLst")
        am = ET.SubElement(tn, f"{{{P_NS}}}animMotion", {"path": path})
        bhvr = ET.SubElement(am, f"{{{P_NS}}}cBhvr")
        tgt = ET.SubElement(bhvr, f"{{{P_NS}}}tgtEl")
        ET.SubElement(tgt, f"{{{P_NS}}}spTgt", {"spid": spid})
    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr("ppt/presentation.xml", ET.tostring(pres, encoding="utf-8", xml_declaration=True))
        zf.writestr("ppt/slides/slide1.xml", ET.tostring(sld, encoding="utf-8", xml_declaration=True))

class CourseStudioIecAndEmuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.builder = _load_mod("course_repo_builder", "addons/course-studio/scripts/course_repo_builder.py")
        cls.preflight = _load_mod("course_preflight", "addons/course-studio/scripts/course_preflight.py")

    def test_iec_red_green_passes_clean_lesson(self) -> None:
        spec = {"title": "Demo", "lessons": [{"slug": "add", "starter_files": {"calc.py": "def add(a, b):\n    return 0  # starter TODO\n"}, "solution_files": {"calc.py": "def add(a, b):\n    return a + b\n"}, "test_files": {"test_calc.py": "import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n    def test_add(self): self.assertEqual(add(2, 3), 5)\n"}, "oracle_tokens": ["SECRET_ORACLE_42"]}]}
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            res = self.builder.build_course_repo(spec, out_repo=t / "repo", extracts_dir=t / "ext", verify_labs=True)
            self.assertEqual((res["status"], res["branches"]), ("ok", ["lesson-01-add"]))

    def test_iec_rejects_false_positive_starter_and_rolls_back(self) -> None:
        spec = {"title": "Demo", "lessons": [{"slug": "good", "starter_files": {"a.py": "X = 0\n"}, "solution_files": {"a.py": "X = 1\n"}, "test_files": {"test_a.py": "import unittest, a\nclass T(unittest.TestCase):\n def test_x(self): self.assertEqual(a.X, 1)\n"}}, {"slug": "preloaded-pass", "starter_files": {"a.py": "X = 1  # starter TODO\n"}, "solution_files": {"a.py": "X = 1\n"}, "test_files": {"test_a.py": "import unittest, a\nclass T(unittest.TestCase):\n def test_x(self): self.assertEqual(a.X, 1)\n"}}]}
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            res = self.builder.build_course_repo(spec, out_repo=t / "repo", extracts_dir=t / "ext", verify_labs=True)
            self.assertEqual((res["status"], res["rolled_back"], res["quarantined_lessons"][0]["issues"][0]["code"]), ("FAIL", True, "starter_unexpected_pass"))
            self.assertFalse((t / "ext" / "lesson-01-good-starter").exists())

    def test_iec_rejects_oracle_leak_and_side_effects(self) -> None:
        self.assertEqual(self.builder.verify_lesson_iec({"slug": "leak", "starter_files": {"a.py": "ANS = 'MAGIC_42'\n"}, "solution_files": {"a.py": "ANS = 'MAGIC_42'\n"}, "test_files": {"test_a.py": "import unittest\n"}, "oracle_tokens": ["MAGIC_42"]})[0]["code"], "starter_oracle_leak")
        self.assertEqual(self.builder.verify_lesson_iec({"slug": "side", "starter_files": {"a.py": "def run(): return False\n"}, "solution_files": {"a.py": "from pathlib import Path\ndef run():\n Path('rogue.txt').write_text('x')\n return True\n"}, "test_files": {"test_a.py": "import unittest, a\nclass T(unittest.TestCase):\n def test_r(self): self.assertTrue(a.run())\n"}})[0]["code"], "side_effect_violation")

    def test_ooxml_emu_overlap_motion_and_spdx_firewall(self) -> None:
        e = 9525
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            cp, bp = t / "clean.pptx", t / "bad.pptx"
            _write_minimal_pptx(cp, [(1, "Background", 0, 0, 1920 * e, 1080 * e), (2, "Title", 100 * e, 100 * e, 600 * e, 120 * e), (3, "CodeCard", 100 * e, 300 * e, 800 * e, 400 * e)])
            self.assertEqual(self.preflight.inspect_pptx_ooxml_gates(cp), [])
            _write_minimal_pptx(bp, [(2, "Title", 100 * e, 100 * e, 600 * e, 150 * e), (3, "OverlapBox", 120 * e, 120 * e, 600 * e, 150 * e), (4, "TargetBelow", 100 * e, 340 * e, 600 * e, 150 * e)], motion=("2", "M 0 0 L 0 0.25"))
            errs = self.preflight.inspect_pptx_ooxml_gates(bp)
            self.assertTrue(any("gate_overlap" in x for x in errs) and any("gate_motion_overlap" in x for x in errs))
            meta = {"ai_disclosure_present": True, "pricing": {"amount": 199.99, "coupon_expires": "2027-01-15"}, "distill_budget": {"llm_calls_used": 120, "max_llm_calls_per_run": 500}, "source_resources": [{"id": "yt-nc", "license": "CC-BY-NC-4.0"}, {"id": "pdf-agpl", "spdx": "AGPL-3.0"}], "chapters": [{"id": "01", "caption_path": "01.vtt", "lufs": -14.0, "deck": {"width": 1920, "height": 1080}}]}
            res = self.preflight.check_course_preflight(meta, today="2026-12-22")
            self.assertEqual((res["status"], len([x for x in res["errors"] if "source_resource" in x])), ("FAIL", 2))

    def test_preflight_72_item_opt_in_gates(self) -> None:
        ok_meta = {
            "ai_disclosure_present": True,
            "iec_status": "PASS",
            "pdf_ligature_errors": 0,
            "mcq_answer_counts": {"A": 9, "B": 9, "C": 9, "D": 9},
            "mcq_expected_per_option": 9,
            "pricing": {"amount": 49, "deals_enabled": False},
            "chapters": [{"id": "01", "caption_path": "01.srt", "lufs": -14.0, "true_peak_db": -1.5, "atempo": 1.0, "pdf_ligature_errors": []}],
        }
        self.assertEqual(self.preflight.check_course_preflight(ok_meta)["status"], "PASS")
        bad_meta = {
            "ai_disclosure_present": True,
            "iec_status": "FAIL",
            "pdf_ligature_errors": ["fi"],
            "mcq_answer_counts": {"A": 12, "B": 8, "C": 8, "D": 8},
            "pricing": {"amount": 49, "deals_enabled": True},
            "chapters": [{"id": "01", "caption_path": "01.srt", "lufs": -14.0, "true_peak_db": -0.3, "atempo": 1.08, "pdf_ligature_errors": 1}],
        }
        res = self.preflight.check_course_preflight(bad_meta)
        self.assertEqual(res["status"], "FAIL")
        joined = "\n".join(res["errors"])
        for marker in ("deals_enabled", "iec_status", "pdf ligature", "mcq_answer_counts", "true peak", "atempo"):
            self.assertIn(marker, joined)
        strict_bad = {
            "ai_disclosure_present": True,
            "pdf_ligature_errors": True,
            "mcq_answer_counts": {"A": True, "B": -1},
            "distill_budget": {"llm_calls_used": True, "wall_minutes": float("nan")},
            "pricing": {"amount": float("nan")},
            "chapters": [{"id": "01", "caption_path": "01.srt", "lufs": float("inf"), "true_peak_db": None, "tp_db": -0.2, "atempo": True, "pdf_ligature_errors": "bad", "deck": {"width": 1920, "height": 1080, "safe_margin_px": float("nan"), "max_overlap_ratio": -1}}],
        }
        strict_res = self.preflight.check_course_preflight(strict_bad)
        self.assertEqual(strict_res["status"], "FAIL")
        s_joined = "\n".join(strict_res["errors"])
        for m in ("invalid price", "pdf_ligature_errors must be", "mcq_answer_counts values", "distill_budget:", "loudness", "true peak", "atempo", "invalid deck gate bounds"):
            self.assertIn(m, s_joined)

if __name__ == "__main__":
    unittest.main()
