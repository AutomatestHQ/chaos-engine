"""Unit tests for the opt-in diagram-studio add-on ([ARC-CE-E1])."""
from __future__ import annotations

from contextlib import redirect_stdout
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_MOD_PATH = _ROOT / "addons" / "diagram-studio" / "scripts" / "diagram_studio_ctl.py"
_SPEC = importlib.util.spec_from_file_location("diagram_studio_ctl", _MOD_PATH)
assert _SPEC and _SPEC.loader
ds = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = ds
_SPEC.loader.exec_module(ds)

if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from harness.runtime import addon_catalog  # noqa: E402

VALID_SHOWCASE_HTML = """<!doctype html>
<html lang="en"><head><script>const tpl = "<svg><rect/></svg>";</script></head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" width="600" height="300" viewBox="0 0 600 300">
  <rect data-role="container" x="20" y="20" width="560" height="200"/>
  <g>
    <foreignObject x="40" y="50" width="120" height="60">
      <div xmlns="http://www.w3.org/1999/xhtml"><svg width="16" height="16"><circle cx="8" cy="8" r="6"/></svg></div>
    </foreignObject>
  </g>
  <path data-role="relationship" data-rel-id="r1" d="M 160 80 L 260 80 L 260 120 L 360 120"/>
  <rect data-role="edge-label" data-rel-id="r1" x="190" y="60" width="48" height="14"/>
  <rect data-role="legend" x="20" y="240" width="180" height="36"/>
</svg>
</body></html>"""


class DiagramStudioAddonTests(unittest.TestCase):
    def test_addon_manifest_discovered_by_catalog(self) -> None:
        found = addon_catalog.discover(_ROOT)
        self.assertIn("diagram-studio", found)
        self.assertTrue(found["diagram-studio"]["internal"])
        self.assertEqual(found["diagram-studio"]["manifest"]["router"], "SKILL.md")

    def test_ast_extractor_ignores_script_svg_and_nested_foreign_object_svg(self) -> None:
        res = ds.validate_9_gates(VALID_SHOWCASE_HTML, profile="showcase")
        self.assertTrue(res["ok"], res)
        self.assertEqual(len(res["checks"]), 9)

        # Multiple root SVGs must fail even without an HTML wrapper.
        dup_svg = "<svg xmlns='http://www.w3.org/2000/svg'/><svg xmlns='http://www.w3.org/2000/svg'/>"
        self.assertFalse(ds.validate_9_gates(dup_svg)["ok"])

    def test_nested_foreign_object_does_not_hide_root_nan_rect_bug_1025(self) -> None:
        corrupt = VALID_SHOWCASE_HTML.replace(
            '<rect data-role="legend" x="20" y="240" width="180" height="36"/>',
            '<rect data-role="legend" x="NaN" y="240" width="180" height="36"/>',
        )
        res = ds.validate_9_gates(corrupt, profile="showcase")
        self.assertFalse(res["ok"])
        by_name = {c["name"]: c for c in res["checks"]}
        self.assertFalse(by_name["finite_svg"]["ok"])

    def test_rejects_vue_mark_phone_home_doctype_and_remote_href(self) -> None:
        nc_html = VALID_SHOWCASE_HTML.replace("<g>", '<g data-brand="vue">')
        self.assertFalse(ds.validate_9_gates(nc_html)["ok"])
        tel_html = VALID_SHOWCASE_HTML + "<!-- archify.si/docs/skill-updates -->"
        self.assertFalse(ds.validate_9_gates(tel_html)["ok"])
        dtd_html = VALID_SHOWCASE_HTML.replace(
            '<svg xmlns="http://www.w3.org/2000/svg"',
            '<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"',
        )
        # DOCTYPE before root svg isn't inside svg; DOCTYPE inside svg must fail too.
        dtd_inside = VALID_SHOWCASE_HTML.replace(
            "<g>",
            "<g><!ENTITY xxe 'boom'>",
        )
        self.assertTrue(ds.validate_9_gates(dtd_html)["ok"])
        self.assertFalse(ds.validate_9_gates(dtd_inside)["ok"])
        remote_href = VALID_SHOWCASE_HTML.replace(
            "<g>",
            '<g><image href="https://example.invalid/icon.svg" x="0" y="0" width="8" height="8"/>',
        )
        self.assertFalse(ds.validate_9_gates(remote_href)["ok"])

    def test_dijkstra_orthogonal_router_avoids_obstacle(self) -> None:
        obs = [ds.Rect(90.0, 40.0, 40.0, 80.0)]
        pts = ds.shortest_orthogonal_grid_route((40.0, 80.0), (180.0, 80.0), obs)
        self.assertGreaterEqual(len(pts), 4)
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            self.assertTrue(abs(x1 - x2) <= 1e-4 or abs(y1 - y2) <= 1e-4)

    def test_patch_roundtrip_snaps_movable_and_locks_sequence_geometry(self) -> None:
        arch = {"type": "architecture", "title": "Old", "nodes": [{"id": "api", "x": 16, "y": 24, "label": "API"}]}
        patch = {"schemaVersion": 1, "diagramTitle": "New", "nodes": {"api": {"dx": 15, "dy": -9, "label": "Gateway"}}}
        out = ds.apply_direct_edit_patch(arch, patch, snap_grid_px=8)
        self.assertEqual(out["title"], "New")
        self.assertEqual(out["nodes"][0]["x"], 32.0)
        self.assertEqual(out["nodes"][0]["y"], 16.0)
        self.assertEqual(out["nodes"][0]["label"], "Gateway")

        seq = {"type": "sequence", "nodes": [{"id": "client", "x": 10, "y": 10, "label": "Client"}]}
        with self.assertRaises(ValueError):
            ds.apply_direct_edit_patch(seq, {"schemaVersion": 1, "nodes": {"client": {"dx": 8}}})

        with self.assertRaises(ValueError):
            ds.apply_direct_edit_patch(arch, {"schemaVersion": 1, "nodes": {"api": {"dx": float("nan")}}})
        with self.assertRaises(ValueError):
            ds.apply_direct_edit_patch(arch, {"schemaVersion": 1, "edges": ["bad"]})

    def test_atomic_finalize_preserves_previous_good_html_on_gate_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_html = Path(td) / "arch.html"
            r1 = ds.atomic_finalize_artifact(b'{"v":1}', VALID_SHOWCASE_HTML, out_html)
            self.assertTrue(r1["ok"])
            good_bytes = out_html.read_bytes()

            bad_html = VALID_SHOWCASE_HTML.replace("L 260 80", "L 265 93")
            r2 = ds.atomic_finalize_artifact(b'{"v":2}', bad_html, out_html)
            self.assertFalse(r2["ok"])
            self.assertEqual(out_html.read_bytes(), good_bytes)

    def test_immutable_drift_baseline_never_overwritten_and_bad_threshold_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base_p = Path(td) / "findings.baseline.json"
            run_p = Path(td) / "findings.run.json"
            base_p.write_text(json.dumps({"findings": [{"fingerprint": "fp-existing", "severity": "high"}]}), encoding="utf-8")
            raw_before = base_p.read_bytes()

            rc_bad, _ = ds.compare_immutable_drift(base_p, [], fail_on="oops")
            self.assertEqual(rc_bad, 2)

            run_items = [
                {"fingerprint": "fp-existing", "severity": "high", "module": "a", "raw_source": "REDACTED_SRC_1"},
                {"fingerprint": "fp-new-cycle", "severity": "critical", "module": "b", "raw_source": "REDACTED_SRC_2"},
            ]
            rc1, rep1 = ds.compare_immutable_drift(base_p, run_items, fail_on="high", run_out_path=run_p)
            rc2, rep2 = ds.compare_immutable_drift(base_p, run_items, fail_on="high", run_out_path=run_p)
            self.assertEqual(rc1, 1)
            self.assertEqual(rc2, 1)
            self.assertEqual(rep1["new_blocking_count"], 1)
            self.assertEqual(rep2["new_blocking_count"], 1)
            self.assertEqual(base_p.read_bytes(), raw_before)
            self.assertNotIn("REDACTED_SRC", run_p.read_text(encoding="utf-8"))

            with self.assertRaises(ValueError):
                ds.compare_immutable_drift(base_p, run_items, run_out_path=base_p)

    def test_cli_check_html_finalize_out_apply_patch_and_check_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            html_p = tdp / "ok.html"
            receipt_p = tdp / "ok.finalize.json"
            html_p.write_text(VALID_SHOWCASE_HTML, encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ds.main(["check-html", str(html_p), "--profile", "showcase", "--finalize-out", str(receipt_p)])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(receipt_p.read_text(encoding="utf-8"))["ok"])

            spec_p = tdp / "spec.json"
            patch_p = tdp / "spec.patch.json"
            out_p = tdp / "spec.updated.json"
            spec_p.write_text(json.dumps({"type": "architecture", "nodes": [{"id": "n1", "x": 0, "y": 0}]}), encoding="utf-8")
            patch_p.write_text(json.dumps({"schemaVersion": 1, "nodes": {"n1": {"dx": 16}}}), encoding="utf-8")
            self.assertEqual(ds.main(["apply-patch", str(spec_p), str(patch_p), "--out", str(out_p)]), 0)
            self.assertEqual(json.loads(out_p.read_text(encoding="utf-8"))["nodes"][0]["x"], 16.0)

            base_p = tdp / "base.json"
            run_p = tdp / "run.json"
            base_p.write_text(json.dumps({"findings": [{"fingerprint": "fp-1", "severity": "high"}]}), encoding="utf-8")
            run_p.write_text(json.dumps({"findings": [{"fingerprint": "fp-1", "severity": "high"}]}), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = ds.main(["check-drift", str(base_p), str(run_p), "--fail-on", "high"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(buf.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
