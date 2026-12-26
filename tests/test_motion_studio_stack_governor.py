"""Unit tests for Motion Design Studio & YouTube Creator Stack Governor (MDS-CE-E1)."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import unittest

_MOD_PATH = (
    pathlib.Path(__file__).resolve().parents[1]
    / "addons"
    / "design-qc"
    / "scripts"
    / "motion_studio_stack_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("motion_studio_stack_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules["motion_studio_stack_governor"] = gov
_SPEC.loader.exec_module(gov)


class MotionStudioStackGovernorTests(unittest.TestCase):
    def test_license_and_copyleft_firewall(self) -> None:
        clean = gov.audit_package_dependencies(["three", "remotion", "@phosphor-icons/core", "svgo", ""], team_size=3)
        self.assertTrue(clean.ok)
        self.assertEqual(clean.checked_packages, 4)
        self.assertFalse(gov.audit_package_dependencies(["remotion"], team_size=4).ok)
        self.assertFalse(gov.audit_package_dependencies(["@remotion/cli"], team_size=4).ok)
        self.assertFalse(gov.audit_package_dependencies(["github:remotion-dev/remotion"], team_size=4).ok)
        self.assertFalse(gov.audit_package_dependencies(["remotion"], team_size=0).ok)
        self.assertFalse(gov.audit_package_dependencies(["remotion"], team_size=True).ok)
        blocked = gov.audit_package_dependencies([
            "gsap@3.15.1",
            "gsap/ScrollTrigger",
            "@gsap/business",
            "npm:@tldraw/editor@2.0",
            "audiowaveform==1.10.0",
            "github:remotion-dev/skills",
            "OpenMontage",
            "mcp-for-blender",
            "cairosvg",
            "foo@npm:gsap@3.15.1",
            "git+ssh://git@github.com/remotion-dev/skills.git",
            "https://github.com/user/OpenMontage/tree/main",
            "mcp_for_blender",
            "cairosvg;python_version>='3.11'",
        ])
        self.assertFalse(blocked.ok)
        self.assertEqual(len(blocked.violations), 14)

    def test_three_r188_and_r3f_disposal_checks(self) -> None:
        bad_src = (
            "// frameloop=\"demand\" x.dispose()\n"
            "<Canvas><mesh /></Canvas>; useFrame (() => {}); const enc = THREE.sRGBEncoding; "
            "const m = new THREE.ShaderMaterial(); const x = 'https://esm.sh/three'; "
            "const l = { runExpressions: true };"
        )
        rep = gov.audit_three_r3f_source(bad_src)
        self.assertFalse(rep.ok)
        joined = "\n".join(rep.violations)
        for code in (
            "STALE_THREE_API:Removed pre-r188 constant",
            "STALE_THREE_API:Lottie runExpressions",
            "REMOTE_3D_CDN_FORBIDDEN:esm.sh",
            "R3F_FRAMELOOP_DEMAND_REQUIRED",
            "THREE_DISPOSAL_MISSING",
        ):
            self.assertIn(code, joined)
        self.assertFalse(gov.audit_three_r3f_source('const l = {"runExpressions": true};').ok)
        self.assertFalse(gov.audit_three_r3f_source('<Canvas frameloop="demand" /><Canvas frameloop="always" />').ok)
        self.assertFalse(gov.audit_three_r3f_source('const s = "x.dispose()"; new THREE.ShaderMaterial();').ok)
        self.assertFalse(gov.audit_three_r3f_source('const a = new THREE.BufferGeometry(); const b = new THREE.ShaderMaterial(); b.dispose();').ok)
        self.assertFalse(gov.audit_three_r3f_source('const r = /foo\\/\\/bar/; new THREE.ShaderMaterial();').ok)
        self.assertTrue(gov.audit_three_r3f_source('/* unclosed ' * 100).ok)
        good_src = '<Canvas frameloop="demand"><mesh /></Canvas>; const m = new THREE.MeshStandardMaterial(); m.dispose();'
        self.assertTrue(gov.audit_three_r3f_source(good_src).ok)

    def test_caliber_svg_and_lottie_expression_sanitization(self) -> None:
        svg_ok = (
            '<svg viewBox="0 0 840 310"><style>'
            '@media (prefers-color-scheme: light){} @media (prefers-color-scheme: dark){}'
            '</style></svg>'
        )
        self.assertTrue(gov.audit_caliber_svg(svg_ok).ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10" fill="#005596"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10" fill="rgb(0, 85, 150)"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10" fill="hsl(206, 100%, 29%)"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10" fill="rgb(0 85 150)"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10" fill="hsl(206deg 100% 29.4%)"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10" fill="\\ffffff"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10"><a href="java&#x09;script:alert(1)"/></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 inf inf"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<html viewBox="0 0 10 10"></html>').ok)
        self.assertFalse(gov.audit_caliber_svg('<?xml-stylesheet href="x.xsl"?><svg viewBox="0 0 10 10"/>').ok)
        self.assertTrue(
            gov.audit_caliber_svg(
                '<svg viewBox="0 0 10 10" fill="#005596"><style>@media (prefers-color-scheme: light){} @media (prefers-color-scheme: dark){}</style></svg>',
                chaos_surface=False,
            ).ok
        )
        self.assertFalse(gov.audit_caliber_svg('<!DOCTYPE svg><svg viewBox="0 0 10 10"></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg viewBox="0 0 10 10"><script>alert(1)</script></svg>').ok)
        self.assertFalse(gov.audit_caliber_svg('<svg><desc>viewBox="0 0 10 10"</desc></svg>').ok)
        # Lottie: duplicate key, malformed JSON, depth DoS
        self.assertFalse(gov.audit_lottie_json('{"layers":[{"ks":{"o":{"a":0,"k":100,"x":"var $bm_rt = 1;"}}}]}').ok)
        self.assertFalse(gov.audit_lottie_json('{"x":"var $bm_rt = 1;","x":""}').ok)
        self.assertFalse(gov.audit_lottie_json("{not json").ok)
        self.assertFalse(gov.audit_lottie_json("[" * 80 + "]" * 80).ok)
        self.assertFalse(gov.audit_lottie_json("[" * 2000 + "]" * 2000).ok)
        self.assertFalse(gov.audit_lottie_json('{"v":NaN}').ok)
        self.assertFalse(gov.audit_lottie_json("[1,2,3]").ok)
        self.assertTrue(gov.audit_lottie_json('{"layers":[{"ks":{"o":{"a":0,"k":100}}}]}').ok)

    def test_youtube_creator_draft_only_gate(self) -> None:
        self.assertTrue(
            gov.audit_creator_action_plan(["youtube.analytics.read", "youtube.studio.stage_private_draft"]).ok
        )
        self.assertFalse(gov.audit_creator_action_plan(["youtube.videos.insert_public"]).ok)
        self.assertFalse(gov.audit_creator_action_plan(["YOUTUBE.VIDEOS.INSERT_PUBLIC"]).ok)


if __name__ == "__main__":
    unittest.main()
