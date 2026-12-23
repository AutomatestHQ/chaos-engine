#!/usr/bin/env python3
"""Wave-9 RDW9 (#1222): surface_qc 63-rule SARIF 2.1.0, hierarchical DESIGN.md, firewall & architect docs."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SURFACE_QC = ROOT / "addons" / "design-skills" / "scripts" / "surface_qc.py"
DESIGN_QC = ROOT / "addons" / "design-skills" / "scripts" / "design_qc.py"


def _load_surface():
    spec = importlib.util.spec_from_file_location("surface_qc_w9", SURFACE_QC)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


CLEAN_HTML = (
    '<!doctype html><html lang="en"><head>'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    "<style>.box { line-height: 1.5; font-size: 14px; }"
    " .btn:focus-visible { outline: 2px solid currentColor; }</style></head><body>"
    '<h1>Readable heading</h1>'
    '<button type="button" aria-expanded="false">+3</button>'
    '<span class="status"><span aria-hidden="true">*</span> Active</span>'
    '<img src="a.png" alt="Logo" width="32" height="32" loading="lazy">'
    '<a href="https://example.com" target="_blank" rel="noopener noreferrer">Docs</a>'
    "</body></html>\n"
)


class TestWave9RDW91222(unittest.TestCase):
    def test_sarif_210_has_exact_63_distinct_rules_and_priorities(self) -> None:
        mod = _load_surface()
        self.assertEqual(63, len(mod.SLOP_RULES))
        ids = [r[0] for r in mod.SLOP_RULES]
        self.assertEqual(63, len(set(ids)))
        self.assertEqual({"P0", "P1", "P2", "P3"}, {r[1] for r in mod.SLOP_RULES})
        with tempfile.TemporaryDirectory() as td:
            clean = Path(td) / "clean.html"
            clean.write_text(CLEAN_HTML, encoding="utf-8")
            for entry in (SURFACE_QC, DESIGN_QC):
                proc = subprocess.run(
                    [sys.executable, str(entry), "detect", str(clean), "--sarif"],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
                sarif = json.loads(proc.stdout)
                self.assertEqual("2.1.0", sarif["version"])
                self.assertIn("sarif-2.1.0.json", sarif["$schema"])
                run = sarif["runs"][0]
                rules = run["tool"]["driver"]["rules"]
                self.assertEqual(63, len(rules))
                self.assertEqual(63, len({r["id"] for r in rules}))
                self.assertEqual([], run["results"])
                for r in rules:
                    pri = r["properties"]["priority"]
                    lvl = r["defaultConfiguration"]["level"]
                    expected = "error" if pri in ("P0", "P1") else ("warning" if pri == "P2" else "note")
                    self.assertEqual(expected, lvl, r["id"])

    def test_resilience_and_firewall_rules_and_allow_suppression(self) -> None:
        dirty = "\n".join([
            "h2 { white-space: nowrap; }",
            ".clip { overflow: hidden; max-height: 40px; }",
            '<span class="chip">+4</span>',
            '<span class="status-dot bg-red-500"></span>',
            "el.addEventListener('transitionend', done);",
            "execute_blender_code(payload)",
            "connect('127.0.0.1:9876')",
            "lottie.loadAnimation({ container: el });",
            "import gsap from 'gsap';",
            "navigator.sendBeacon('/ping');",
        ])
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.tsx"
            bad.write_text(dirty, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SURFACE_QC), "detect", str(bad), "--sarif"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(1, proc.returncode)
            got = {r["ruleId"] for r in json.loads(proc.stdout)["runs"][0]["results"]}
            for rid in (
                "reflow-heading-nowrap", "zoom-200-fixed-clip", "chip-overflow-inoperable",
                "badge-color-only", "motion-cancel-trap", "mcp-raw-exec", "mcp-blender-port",
                "lottie-expressions", "gsap-import", "telemetry-ping-beacon",
            ):
                self.assertIn(rid, got)
            # Inline allow + safe Lottie + cancel listener clear findings
            ok = Path(td) / "safe.js"
            ok.write_text(
                "lottie.loadAnimation({ rendererSettings: { runExpressions: false } });\n"
                "el.addEventListener('transitionend', done);\n"
                "el.addEventListener('transitioncancel', done);\n"
                "import gsap from 'gsap'; // design-qc: allow\n",
                encoding="utf-8",
            )
            p_ok = subprocess.run(
                [sys.executable, str(SURFACE_QC), "detect", str(ok), "--sarif"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(0, p_ok.returncode, p_ok.stdout + p_ok.stderr)
            # GitHub Actions annotations mode
            p_ann = subprocess.run(
                [sys.executable, str(SURFACE_QC), "detect", str(bad), "--annotations"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(1, p_ann.returncode)
            self.assertIn("::error file=bad.tsx,", p_ann.stdout)
            self.assertIn("::notice file=bad.tsx,", p_ann.stdout)

    def test_hierarchical_design_tokens_and_traversal_guard(self) -> None:
        mod = _load_surface()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "PRODUCT.md").write_text("# Product\n", encoding="utf-8")
            (root / "design-system" / "pages").mkdir(parents=True)
            (root / "design-system" / "MASTER.md").write_text(
                "| --brand-bg | #0b1220 |\n--accent: #38bdf8;\n", encoding="utf-8"
            )
            (root / "design-system" / "pages" / "docs.md").write_text(
                "--accent: #f59e0b;\n--page-pad: 24px;\n", encoding="utf-8"
            )
            ctx = mod.resolve_design_tokens(root, "docs")
            self.assertTrue(ctx["product_context"])
            self.assertEqual(["design-system/MASTER.md", "design-system/pages/docs.md"], ctx["sources"])
            self.assertEqual("#0b1220", ctx["tokens"]["--brand-bg"])
            self.assertEqual("#f59e0b", ctx["tokens"]["--accent"])
            self.assertEqual("24px", ctx["tokens"]["--page-pad"])
            self.assertEqual(["--accent", "--page-pad"], ctx["overrides"])
            with self.assertRaises(ValueError):
                mod.resolve_design_tokens(root, "../secret")
            clean = root / "index.html"
            clean.write_text(CLEAN_HTML, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SURFACE_QC), "detect", str(clean), "--design-root", str(root), "--page", "docs", "--sarif"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(0, proc.returncode, proc.stdout)
            self.assertEqual(
                "#f59e0b",
                json.loads(proc.stdout)["runs"][0]["properties"]["designContext"]["tokens"]["--accent"],
            )

    def test_wave9_reference_docs_present_with_contracts(self) -> None:
        fw = (ROOT / "addons/design-skills/references/web-craft/anti-generic-lint.md").read_text(encoding="utf-8")
        for tok in ("CVE-2026-10688", "GPL-3.0", "9876", "GSAP", "runExpressions: false", "<= 3"):
            self.assertIn(tok, fw)
        agl = (ROOT / "addons/design-skills/references/web-craft/anti-generic-lint.md").read_text(encoding="utf-8")
        for tok in ("detect <path> --sarif", "MASTER.md", "reflow-heading-nowrap", "License & CVE Firewall Registry"):
            self.assertIn(tok, agl)
        gr = (ROOT / "harness/skills/architect/references/grill-and-worktree-resume.md").read_text(encoding="utf-8")
        for tok in ("/grill", "UNKNOWN_OUTCOME_VERIFY_FIRST", "refuse spawn", "Zero-Telemetry"):
            self.assertIn(tok, gr)


if __name__ == "__main__":
    unittest.main()
