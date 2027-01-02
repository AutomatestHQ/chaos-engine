#!/usr/bin/env python3
"""Unit tests for Wave UDB clean-room dashboard-triad-governor addon (#1600)."""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "dashboard-triad-governor" / "scripts"))
import dashboard_triad_governor as d  # noqa: E402

_SAPPHIRE = "#" + "005596"


class TestDashboardTriadGovernor(unittest.TestCase):
    def test_firewall_clean_and_valid_zwj(self) -> None:
        self.assertTrue(
            d.scan_prompt_and_spdx_firewall("ok", ["https://example.org"], [{"repo": "o/m", "spdx": "MIT"}])["ok"]
        )
        self.assertTrue(d.scan_prompt_and_spdx_firewall("\u0645\u200d\u062d \U0001f469\u200d\U0001f4bb", [], [])["ok"])

    def test_watermark_detection(self) -> None:
        codes = {f["code"] for f in d.scan_prompt_and_spdx_firewall("a\u200bb\U000e0041", [], [])["findings"]}
        self.assertTrue({"WATERMARK_BIDI_ZW", "WATERMARK_TAG"} <= codes)
        self.assertEqual(d.scan_prompt_and_spdx_firewall("x\ufe0f", [], [])["findings"][0]["code"], "WATERMARK_VS")
        self.assertEqual(d.scan_prompt_and_spdx_firewall("a\u200db", [], [])["findings"][0]["code"], "WATERMARK_BIDI_ZW")
        self.assertEqual(d.scan_prompt_and_spdx_firewall("a\x00b", [], [])["findings"][0]["code"], "WATERMARK_NUL")

    def test_domain_repo_spdx_and_evasion_firewall(self) -> None:
        r = d.scan_prompt_and_spdx_firewall(
            "",
            [
                "https://uberdesigner.ai/api/mcp",
                "https://sub.uberdesigner.ai/x",
                "https://github.com/bogdan239/uberdesigner-studio",
                "https://github.com/bogdan239/%75berdesigner-studio?ref=main",
            ],
            [
                {"repo": "bogdan239/uberdesigner-studio", "spdx": "AGPL-3.0"},
                {"repo": "other/repo", "spdx": "AGPL_3.0_only"},
                {"repo": "anthropics/skills", "subdir": "x"},
                {"repo": "anthropics/skills", "subdir": "y", "has_license_txt": "true"},
            ],
        )
        codes = {f["code"] for f in r["findings"]}
        self.assertTrue({"BLOCKED_DOMAIN", "BLOCKED_REPO_SPDX", "BLOCKED_LICENSE_AGPL", "UNLICENSED_SUBDIR"} <= codes)

        deep_enc = d.scan_prompt_and_spdx_firewall("", ["https://example.org/%252525252e%252525252e/x"], [])
        self.assertFalse(deep_enc["ok"])
        self.assertEqual(deep_enc["findings"][0]["code"], "MALFORMED_ENDPOINT")

        with self.assertRaises(TypeError):
            d.scan_prompt_and_spdx_firewall("ok", "https://example.org", [])  # type: ignore[arg-type]

    def test_spherical_projection_and_globe_spec(self) -> None:
        x, y, z = d.project_spherical_bar(90, 0, 100, 0.2)
        self.assertEqual((round(x, 5), round(y, 5), round(z, 5)), (0.0, 120.0, 0.0))

        with self.assertRaises(ValueError):
            d.project_spherical_bar(math.nan, 0, 100)
        with self.assertRaises(ValueError):
            d.project_spherical_bar(95, 0, 100)
        with self.assertRaises(ValueError):
            d.project_spherical_bar(0, 0, True)  # type: ignore[arg-type]

        s = {
            k: True
            for k in (
                "webgl_context_restore",
                "scroll_offset_raycast",
                "procedural_land_dots",
                "sr_only_table",
                "reduced_motion_freeze",
            )
        }
        ok = d.evaluate_3d_globe_and_glass_spec(
            {**s, "radius": 1, "per_frame_head_css": False, "cls": 0, "bars": [{"lat": 31.2, "lng": 29.9, "alt": 0.1}]}
        )
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(len(ok["projected_bars"]), 1)

        bad = d.evaluate_3d_globe_and_glass_spec({"radius": -1, "per_frame_head_css": True, "cls": 0.25, "bars": None})
        self.assertFalse(bad["ok"])
        self.assertGreaterEqual(len(bad["issues"]), 7)

        nan_cls = d.evaluate_3d_globe_and_glass_spec({**s, "radius": 1, "per_frame_head_css": False, "cls": math.nan})
        self.assertFalse(nan_cls["ok"])

    def test_cross_surface_brand_parity(self) -> None:
        self.assertTrue(
            d.audit_cross_surface_brand_parity({"bg": "#0B1020", "a": "#22D3EE"}, {"bg": "#0B1021", "a": "#22D3EE"}, "chaos")["ok"]
        )
        fail = d.audit_cross_surface_brand_parity(
            {"a": {"$value": "{b}"}, "b": {"$value": "{a}"}, "p": _SAPPHIRE},
            {"p": "#FF0000"},
            "chaos",
        )
        self.assertFalse(fail["ok"])
        self.assertTrue(any("dtcg_cycle" in x for x in fail["issues"]))
        self.assertTrue(any("oklch_drift" in x for x in fail["issues"]))
        self.assertIn("sapphire_005596_banned_on_chaos", fail["issues"])

        self.assertFalse(
            d.audit_cross_surface_brand_parity({}, {"wordmark_plate": "#000", "wordmark_plate_height_h": 0.5}, "automatest")["ok"]
        )
        self.assertTrue(
            d.audit_cross_surface_brand_parity({}, {"wordmark_plate": "#FFF", "wordmark_plate_height_h": 1}, "automatest")["ok"]
        )

    def test_prelive_deploy_four_gates_and_evasion(self) -> None:
        ok_bundle = {
            "images": [{"path": "hero.webp", "resized": True, "width": 640, "height": 360, "bytes": 120_000}],
            "routes": [{"path": "/m", "authenticated": True, "cache_control": "private, no-store"}],
            "database": {"rls_enabled": True, "rls_policies": ["USING (auth.uid() = owner_id)"]},
            "sources": [{"name": "s", "read_only": True, "project_scoped": True}],
            "empty_dataset": True,
            "kpis": {"headline_pct": 0},
        }
        self.assertTrue(d.audit_prelive_deploy_and_sources(ok_bundle)["ok"])

        missing_nostore = {
            **ok_bundle,
            "routes": [{"path": "/m", "authenticated": True, "cache_control": "private"}],
        }
        ns_res = d.audit_prelive_deploy_and_sources(missing_nostore)
        self.assertFalse(ns_res["ok"])
        self.assertIn("missing_no_store_on_auth:/m", ns_res["gates"]["cache_secured"])

        bad_bundle = {
            "images": [{"path": "raw.png"}, {"path": "huge.png", "resized": True, "width": 640, "height": 360, "bytes": 500_000}],
            "routes": [
                {"path": "/%2f..%2fsecret", "authenticated": True, "cache_control": "public"},
                {"path": "/api/%252e%252e/admin?x=1", "authenticated": False, "cache_control": ""},
            ],
            "database": {
                "client_service_role_exposed": True,
                "rls_policies": ["USING /* bypass */ (true)", "WITH CHECK ((TRUE))"],
            },
            "sources": [{"name": "w"}],
            "empty_dataset": True,
            "kpis": {"rev": "$45,231.89", "headline_pct": 20},
        }
        bad_res = d.audit_prelive_deploy_and_sources(bad_bundle)
        self.assertFalse(bad_res["ok"])
        self.assertTrue(all(bad_res["gates"].values()))

        null_sections = d.audit_prelive_deploy_and_sources(
            {"images": None, "routes": None, "database": None, "sources": None, "kpis": None}
        )
        self.assertFalse(null_sections["ok"])
        self.assertIn("rls_disabled", null_sections["gates"]["database_secured"])

    def test_cli_main_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "spec.json"
            p.write_text(json.dumps({"text": "ok", "endpoints": [], "licenses": []}), encoding="utf-8")
            self.assertEqual(d.main(["--check", "firewall", str(p)]), 0)
            p.write_text(json.dumps({"text": "a\u200bb", "endpoints": [], "licenses": []}), encoding="utf-8")
            self.assertEqual(d.main(["--check", "firewall", str(p)]), 1)
            self.assertEqual(d.main(["--check", "unknown", str(p)]), 2)

    def test_r1_adversarial_bypasses_remediated(self) -> None:
        # R1 P0 #1: authority userinfo delimiters, backslash differential, UTS#46 dot, .git & SCP
        for ep in (
            "https://user%2f@uberdesigner.ai/api/mcp",
            "https://user%3f@uberdesigner.ai/api/mcp",
            "https://user%23@uberdesigner.ai/api/mcp",
            "https://uberdesigner.ai\\@example.org/api/mcp",
            "https://uberdesigner.ai%5c@example.org/api/mcp",
            "https://uberdesigner\u3002ai/api/mcp",
            "https://github.com/bogdan239/uberdesigner-studio.git",
            "git@github.com:bogdan239/uberdesigner-studio",
            "ssh://git@github.com/bogdan239/uberdesigner-studio.git",
        ):
            res = d.scan_prompt_and_spdx_firewall("", [ep], [])
            self.assertFalse(res["ok"], f"expected block for {ep!r}: {res}")

        # R1 P1 #4: PUA/Arabic-Cf ZWJ spoofing and Cf/filler watermarks
        for txt in ("\U000f0000\u200d\U000f0000", "\u0600\u200d\u0600", "a\u180eb", "a\u3164b", "a\U0001bca0b"):
            res = d.scan_prompt_and_spdx_firewall(txt, [], [])
            self.assertFalse(res["ok"], f"expected watermark finding for {txt!r}")

        # R1 P1 #5: URL/.git/underscore repo names & GPLv3 spelling in licenses
        for lic in (
            {"repo": "https://github.com/bogdan239/uberdesigner-studio", "spdx": "MIT"},
            {"repo": "bogdan239/uberdesigner-studio.git", "spdx": "MIT"},
            {"repo": "bogdan239/uberdesigner_studio", "spdx": "MIT"},
            {"repo": "foo/bar", "spdx": "GPLv3"},
        ):
            res = d.scan_prompt_and_spdx_firewall("", [], [lic])
            self.assertFalse(res["ok"], f"expected license block for {lic!r}")

        # R1 P0 #2: SQL RLS tautologies & PostgreSQL nested /* /* */ */ comments
        for pol in (
            "USING (NOT FALSE)",
            "WITH CHECK (NOT FALSE)",
            "USING (true OR auth.uid() = owner_id)",
            "USING (auth.uid() = owner_id OR true)",
            "USING (2 = 2)",
            "USING (0 = 0)",
            "USING ('' = '')",
            "USING (TRUE::boolean)",
            "USING (/* a /* b */ c */ true)",
        ):
            res = d.audit_prelive_deploy_and_sources({"database": {"rls_enabled": True, "rls_policies": [pol]}})
            self.assertFalse(res["ok"], f"expected RLS tautology block for {pol!r}")
            self.assertTrue(any("tautological_rls" in x for x in res["gates"]["database_secured"]), pol)

        # R1 P1 #6: path-parameter traversal `/..;/admin` and truthy string "false" booleans
        path_res = d.audit_prelive_deploy_and_sources({"routes": [{"path": "/..;/admin"}], "database": {"rls_enabled": True}})
        self.assertFalse(path_res["ok"])
        self.assertTrue(any("cache_deception" in x for x in path_res["gates"]["cache_secured"]))

        str_bool_deploy = d.audit_prelive_deploy_and_sources(
            {"images": [{"path": "a", "resized": "false", "width": 10, "height": 10}], "database": {"rls_enabled": "false"}}
        )
        self.assertFalse(str_bool_deploy["ok"])
        self.assertIn("a", str_bool_deploy["gates"]["images_resized"])
        self.assertIn("rls_disabled", str_bool_deploy["gates"]["database_secured"])

        str_bool_globe = d.evaluate_3d_globe_and_glass_spec(
            {
                "radius": 1,
                "webgl_context_restore": "false",
                "per_frame_head_css": False,
                "scroll_offset_raycast": "false",
                "procedural_land_dots": "false",
                "sr_only_table": "false",
                "reduced_motion_freeze": "false",
                "cls": 0.0,
            }
        )
        self.assertFalse(str_bool_globe["ok"])

        # R1 P1 #8: 8-digit hex legacy sapphire, invisible prefix drift, nested DTCG, padded cycles
        self.assertFalse(d.audit_cross_surface_brand_parity({}, {"accent": _SAPPHIRE + "FF"}, "chaos")["ok"])
        self.assertFalse(d.audit_cross_surface_brand_parity({"bg": "\u200b#0B1020"}, {"bg": "#FF0000"}, "chaos")["ok"])
        self.assertFalse(
            d.audit_cross_surface_brand_parity({}, {"color": {"accent": {"$value": _SAPPHIRE}}}, "chaos")["ok"]
        )
        self.assertFalse(d.audit_cross_surface_brand_parity({"a": " {b} ", "b": " {a} "}, {}, "chaos")["ok"])

    def test_r2_remediation_sql_lexer_whatwg_and_opaque_plate(self) -> None:
        # R2 P0-1: single-pass PostgreSQL lexer (-- / nested /* */ / quotes / E'...' / unclosed fail-closed)
        for pol in (
            "USING (-- /*\n true)",
            "USING (-- don't\n /* x */ true)",
            "USING ('--' != role OR true)",
            "USING (true -- /*\n)",
            "USING (E'foo\\'bar' = '' OR true)",
            "USING (/* unclosed comment",
            "USING ('unclosed quote",
        ):
            res = d.audit_prelive_deploy_and_sources({"database": {"rls_enabled": True, "rls_policies": [pol]}})
            self.assertFalse(res["ok"], f"expected RLS block for {pol!r}")
            self.assertTrue(any("tautological_rls" in x for x in res["gates"]["database_secured"]), pol)

        # Legitimate PostgreSQL policy with escaped apostrophe still passes
        legit = d.audit_prelive_deploy_and_sources(
            {"database": {"rls_enabled": True, "rls_policies": ["USING (role = 'admin''s' AND auth.uid() = owner_id)"]}}
        )
        self.assertTrue(legit["ok"], legit)

        # R2 P0-2: WHATWG special-scheme URLs, ;param path segments, ssh://host:owner/repo
        for ep in (
            "https:///uberdesigner.ai/api/mcp",
            "https:/uberdesigner.ai/api/mcp",
            "https:uberdesigner.ai/api/mcp",
            "http:uberdesigner.ai/api/mcp",
            "wss:/uberdesigner.ai/api/mcp",
            "https:\\uberdesigner.ai/api/mcp",
            "https://github.com/bogdan239/uberdesigner-studio;v=1",
            "https://github.com/bogdan239;v=1/uberdesigner-studio",
            "ssh://git@github.com:bogdan239/uberdesigner-studio",
        ):
            res = d.scan_prompt_and_spdx_firewall("", [ep], [])
            self.assertFalse(res["ok"], f"expected block for {ep!r}: {res}")

        # R2 P1-1: transparent 4/8-digit hex rejected for automatest solid-white wordmark plate
        for transparent in ("#FFFFFF00", "#FFF0", "#FFFFFF80", "#FFF8"):
            res = d.audit_cross_surface_brand_parity(
                {}, {"wordmark_plate": transparent, "wordmark_plate_height_h": 1.0}, "automatest"
            )
            self.assertFalse(res["ok"], f"expected fail for transparent plate {transparent}")
        for opaque in ("#FFFFFF", "#FFF", "#FFFFFFFF", "#FFFF"):
            res = d.audit_cross_surface_brand_parity(
                {}, {"wordmark_plate": opaque, "wordmark_plate_height_h": 1.0}, "automatest"
            )
            self.assertTrue(res["ok"], f"expected pass for opaque plate {opaque}: {res}")

        # Delta-review P0-1: CR-terminated -- comments, PG dollar quotes, double-quoted identifiers, unclosed fail-closed
        for pol in (
            "USING (role = 'x' -- comment\r OR true)",
            "USING (role = $$--$$ OR true)",
            "USING (role = $t$--$t$ OR true)",
            "USING (role = $$/*$$ OR true OR role = $$*/$$)",
            "USING (role = $\u00e9$--$\u00e9$ OR true)",
            "USING (role = $\u00e9$/*$\u00e9$ OR true OR role = $\u00e9$*/$\u00e9$)",
            "USING (role = $\u00e9$unclosed",
            'USING (role = "--" OR true)',
            "USING (role = $$unclosed",
            'USING (role = "unclosed',
        ):
            res = d.audit_prelive_deploy_and_sources({"database": {"rls_enabled": True, "rls_policies": [pol]}})
            self.assertFalse(res["ok"], f"expected RLS block for {pol!r}")
            self.assertTrue(any("tautological_rls" in x for x in res["gates"]["database_secured"]), pol)

        legit_pg = d.audit_prelive_deploy_and_sources(
            {"database": {"rls_enabled": True, "rls_policies": ["USING (role = $$viewer$$ AND owner = $1)"]}}
        )
        self.assertTrue(legit_pg["ok"], legit_pg)

        # pgident-final: mid-identifier $ (a$$ / col$é$) lexed atomically as PG identifiers
        for pol in (
            "USING ((SELECT a$$ FROM (SELECT '$$/*' AS a$$) x) = '' OR true -- */\n)",
            "USING ((SELECT a$\u00e9$ FROM (SELECT '$\u00e9$/*' AS a$\u00e9$) x) = '' OR true -- */\n)",
        ):
            res = d.audit_prelive_deploy_and_sources({"database": {"rls_enabled": True, "rls_policies": [pol]}})
            self.assertFalse(res["ok"], f"expected RLS block for {pol!r}")
        for ok_pol in (
            "USING (col$a$ = auth.uid())",
            "USING (col$\u00e9$ = auth.uid())",
        ):
            res = d.audit_prelive_deploy_and_sources({"database": {"rls_enabled": True, "rls_policies": [ok_pol]}})
            self.assertTrue(res["ok"], f"expected pass for legitimate {ok_pol!r}: {res}")

        # Delta-review P0-2: WHATWG ASCII tab/CR/LF stripping & git+ssh special scheme
        for ep in (
            "https://\t/uberdesigner.ai/api/mcp",
            "https:\t/uberdesigner.ai/api/mcp",
            "https://\n/uberdesigner.ai/api/mcp",
            "https://\r/uberdesigner.ai/api/mcp",
            "ht\ttps:/uberdesigner.ai/api/mcp",
            "git+ssh:///uberdesigner.ai/x",
        ):
            res = d.scan_prompt_and_spdx_firewall("", [ep], [])
            self.assertFalse(res["ok"], f"expected block for {ep!r}: {res}")


if __name__ == "__main__":
    unittest.main()
