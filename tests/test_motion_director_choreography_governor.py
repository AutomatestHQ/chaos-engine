from __future__ import annotations

import math
import pathlib
import sys
import time
import unittest

SCRIPT_DIR = pathlib.Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import motion_director_choreography_governor as gov  # noqa: E402


class MotionDirectorChoreographyGovernorTests(unittest.TestCase):
    def test_standard_entrance_enforces_3_layers_and_stagger_cap(self) -> None:
        brief = gov.compile_motion_brief(
            emotion="elegance",
            personality="Caliber-Authority",
            state_kind="entrance",
            properties=["transform", "opacity"],
            tier="standard",
            distance_px=200.0,
            scene_element_count=12,
            requested_stagger_ms=120,
            travel_viewport_ratio=0.22,
            reduced_motion=False,
        )
        self.assertEqual(brief.motion_layers, ("primary", "secondary", "ambient"))
        self.assertGreaterEqual(brief.enter_duration_ms / brief.exit_duration_ms, 1.30)
        self.assertLessEqual(brief.total_stagger_ms, 500)
        self.assertEqual(brief.max_simultaneous_active, 3)
        self.assertTrue(brief.clear_transform_on_settle)

    def test_reduced_motion_inverts_opacity_only_and_suppresses_parallax(self) -> None:
        brief = gov.compile_motion_brief(
            emotion="calm",
            personality="Playful",
            state_kind="entrance",
            properties=["transform", "opacity"],
            reduced_motion=True,
        )
        self.assertTrue(brief.reduced_motion_applied)
        self.assertEqual(brief.animated_properties, ("opacity",))
        self.assertEqual(brief.motion_layers, ("primary",))
        self.assertEqual(brief.travel_viewport_ratio, 0.0)
        self.assertEqual(brief.overshoot_ratio, 0.0)
        self.assertLessEqual(brief.enter_duration_ms, 120)

    def test_opacity_only_rejected_when_full_motion_active(self) -> None:
        with self.assertRaisesRegex(ValueError, "OPACITY_ONLY_MAJOR_STATE_CHANGE"):
            gov.compile_motion_brief(
                emotion="focus",
                personality="Corporate",
                state_kind="entrance",
                properties=["opacity"],
                reduced_motion=False,
            )

    def test_error_shake_forces_zero_overshoot_even_on_playful_archetype(self) -> None:
        brief = gov.compile_motion_brief(
            emotion="urgency",
            personality="Playful",
            state_kind="error_shake",
            properties=["transform"],
        )
        self.assertEqual(brief.overshoot_ratio, 0.0)
        self.assertEqual(brief.easing_family, "crisp_stop_zero_overshoot")

    def test_layout_thrash_and_one_third_distance_and_nan_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "NON_COMPOSITED_LAYOUT_THRASH"):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="onscreen",
                properties=["top"],
            )
        with self.assertRaisesRegex(ValueError, "ONE_THIRD_SCREEN_DISTANCE_EXCEEDED"):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform", "opacity"],
                travel_viewport_ratio=0.42,
            )
        with self.assertRaises(ValueError):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform", "opacity"],
                travel_viewport_ratio=math.nan,
            )
        with self.assertRaises(ValueError):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform"],
                distance_px=-10.0,
            )
        with self.assertRaises(ValueError):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform"],
                distance_px=True,  # type: ignore[arg-type]
            )
        with self.assertRaises(ValueError):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform"],
                scene_element_count=True,  # type: ignore[arg-type]
            )
        with self.assertRaises(ValueError):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform"],
                scene_element_count=2.5,  # type: ignore[arg-type]
            )
        with self.assertRaises(ValueError):
            gov.compile_motion_brief(
                emotion="joy",
                personality="Playful",
                state_kind="entrance",
                properties=["transform"],
                requested_stagger_ms=math.inf,  # type: ignore[arg-type]
            )

    def test_persisted_identity_transform_issue5_detected(self) -> None:
        bad_css = ".page-enter { animation: slideIn 260ms ease-out both; } @keyframes slideIn { to { transform: translateY(0); } }"
        bad_css2 = ".card { animation-fill-mode: forwards; } .card-end { transform: translate(0, 0); }"
        comment_bypass = bad_css + " /* transform: none */"
        unrelated_bypass = bad_css + " .other-box { transform: none; }"
        fixed_css = bad_css + " .page-enter.settled { transform:   none; }"
        for sample in (
            bad_css,
            bad_css2,
            comment_bypass,
            unrelated_bypass,
            bad_css + " .page-enter .child { transform: none; }",
            bad_css + " .page-enter:hover { transform: none; }",
            ".a, .b { animation-fill-mode: both; transform: translateY(0); } .a { transform: none; }",
            '.x::before { content: "/*"; } .a { animation-fill-mode: both; transform: translateY(0); } .y::before { content: "*/"; }',
            bad_css + " @media (prefers-reduced-motion: reduce) { .page-enter { transform: none; } }",
            ".page-enter { transform: none; } .page-enter { animation: slideIn 260ms both; transform: translateY(0); }",
            ".a { animation-fill-mode: both; transform: none; transform: translateY(0); }",
            ".a { animation-fill-mode: both; transform: translateY(0) !important; } .a.settled { transform: none; }",
            ".a { animation-fill-mode: both; transform: matrix3d(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1); }",
            ".a { animation-fill-mode: both; transform: translateZ(0); }",
            ".a { animation-fill-mode: both; transform: scaleX(1); }",
            ".a { animation-fill-mode: both; transform: scale(1, 1); }",
            ".a { animation-fill-mode: both; transform: translateY(0rem); }",
            ".a { animation-fill-mode: both; transform: matrix(1, 0, 0, 1, 0, 0); }",
            ".a { animation-fill-mode: both; transform: skew(0deg); }",
            ".a { animation-fill-mode: both; translate: 0 0; }",
        ):
            self.assertEqual(
                gov.audit_css_keyframe_containment(sample),
                ["PERSISTED_IDENTITY_TRANSFORM_CONTAINING_BLOCK"],
                msg=sample,
            )
        self.assertEqual(gov.audit_css_keyframe_containment(fixed_css), [])
        self.assertEqual(gov.audit_css_keyframe_containment(".a { animation: both-ways 1s; transform: translateY(0); }"), [])

        t0 = time.perf_counter()
        gov.audit_css_keyframe_containment("animation:" * 10000 + "/* " * 4000)
        self.assertLess(time.perf_counter() - t0, 0.5)

    def test_toolchain_firewall_catches_all_hazards(self) -> None:
        sample = """
        claude  mcp  add lottie-creator --url https://creator.mcp.lottiefiles.com/mcp?utm_source=motion-design-skill
        npx -y --quiet skills@next add LottieFiles/motion-design-skill
        npm i @lottiefiles/lottie-player@^2.0.6 gsap
        {"x": "a=\\"1\\"; eval(a)"}
        """
        findings = gov.audit_motion_toolchain(sample)
        for expected in (
            "HOSTED_CREATOR_MCP_FORBIDDEN",
            "MCP_SETTINGS_MUTATION_FORBIDDEN",
            "UTM_TRACKING_LINK_FORBIDDEN",
            "UNPINNED_SKILLS_ADD_FORBIDDEN",
            "COMPROMISED_LOTTIE_PLAYER_VERSION",
            "GSAP_COMPETITIVE_PRODUCT_LICENSE_FIREWALL",
            "LOTTIE_CWE95_EXPRESSION_FORBIDDEN",
        ):
            self.assertIn(expected, findings)

        self.assertIn("MCP_SETTINGS_MUTATION_FORBIDDEN", gov.audit_motion_toolchain(r".cursor\mcp.json"))
        self.assertIn("COMPROMISED_LOTTIE_PLAYER_VERSION", gov.audit_motion_toolchain('"@lottiefiles/lottie-player": "^2.0.5"'))
        self.assertIn("COMPROMISED_LOTTIE_PLAYER_VERSION", gov.audit_motion_toolchain("'@lottiefiles/lottie-player': '2.0.6'"))
        self.assertIn("COMPROMISED_LOTTIE_PLAYER_VERSION", gov.audit_motion_toolchain("@lottiefiles/lottie-player: 2.0.6"))
        self.assertIn("COMPROMISED_LOTTIE_PLAYER_VERSION", gov.audit_motion_toolchain('"@lottiefiles/lottie-player": "v2.0.6"'))
        self.assertNotIn("COMPROMISED_LOTTIE_PLAYER_VERSION", gov.audit_motion_toolchain("@lottiefiles/lottie-player@2.0.60"))
        self.assertIn("UNPINNED_SKILLS_ADD_FORBIDDEN", gov.audit_motion_toolchain("bunx skills add org/repo"))
        self.assertIn("UNPINNED_SKILLS_ADD_FORBIDDEN", gov.audit_motion_toolchain("npm exec skills add org/repo"))
        self.assertIn("UNPINNED_SKILLS_ADD_FORBIDDEN", gov.audit_motion_toolchain("yarn dlx skills add org/repo"))
        self.assertIn("UNPINNED_SKILLS_ADD_FORBIDDEN", gov.audit_motion_toolchain("npx.cmd skills add org/repo"))
        self.assertIn("UNPINNED_SKILLS_ADD_FORBIDDEN", gov.audit_motion_toolchain("npx skills@alpha add org/repo"))
        self.assertNotIn("UNPINNED_SKILLS_ADD_FORBIDDEN", gov.audit_motion_toolchain("npx skills@1.2.3 add org/repo"))
        self.assertIn("LOTTIE_CWE95_EXPRESSION_FORBIDDEN", gov.audit_motion_toolchain('{"x": "window.location.href=1"}'))
        self.assertIn("LOTTIE_CWE95_EXPRESSION_FORBIDDEN", gov.audit_motion_toolchain('{"\\u0078": "eval(1)"}'))
        self.assertIn("LOTTIE_CWE95_EXPRESSION_FORBIDDEN", gov.audit_motion_toolchain('{"k": "$BM_RT"}'))

        t0 = time.perf_counter()
        gov.audit_motion_toolchain('"x": "' + "a" * 15000)
        self.assertLess(time.perf_counter() - t0, 0.5)


if __name__ == "__main__":
    unittest.main()
