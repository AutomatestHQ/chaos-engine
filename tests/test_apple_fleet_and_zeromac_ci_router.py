#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for [APPLE-CE-ROUTER-E8] Apple fleet & Zero-Mac CI stage router (+0 B L1)."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MOD_PATH = (
    _REPO_ROOT
    / "addons"
    / "chaos-control-playbooks"
    / "scripts"
    / "apple_fleet_and_zeromac_ci_router.py"
)
_SPEC = importlib.util.spec_from_file_location("apple_fleet_and_zeromac_ci_router", _MOD_PATH)
assert _SPEC and _SPEC.loader
afr = importlib.util.module_from_spec(_SPEC)
sys.modules["apple_fleet_and_zeromac_ci_router"] = afr
_SPEC.loader.exec_module(afr)


class AppleFleetAndZeroMacRouterTests(unittest.TestCase):
    def test_routes_desktop_macos_and_mobile_ios_tiers(self) -> None:
        r = afr.route_apple_fleet_task

        mac = r(target_platform="desktop-macos", command_prefix="ui.tree")
        self.assertEqual(
            mac,
            {
                "wire_slot": "desktop",
                "platform_profile": "desktop-macos",
                "capture_backend": "ScreenCaptureKit.SCStream",
                "allowed": True,
                "mode": "native_macos_daemon",
            },
        )
        # Case/whitespace normalization
        self.assertEqual(
            r(target_platform="  Desktop-MacOS ", command_prefix=" DESKTOP.OBSERVE ")["mode"],
            "native_macos_daemon",
        )

        # Tier-1 sandboxed iOS commands
        for cmd in ("web.share_link_batch", "wkwebview.tree", "guide.pip_hud", "fleet.remote_view"):
            res = r(target_platform="mobile-ios", command_prefix=cmd)
            self.assertEqual(
                res,
                {
                    "wire_slot": "mobile",
                    "platform_profile": "mobile-ios",
                    "allowed": True,
                    "mode": "tier1_sandboxed_ios",
                },
            )
            # Tier-1 commands remain sandboxed on mobile slot even when Tier-2 host bridge is paired
            res_t2 = r(target_platform="mobile-ios", command_prefix=cmd, tier2_wireless_paired=True)
            self.assertEqual(res_t2["mode"], "tier1_sandboxed_ios")
            self.assertEqual(res_t2["wire_slot"], "mobile")

        # Cross-app ui.* routes to Tier-2 host bridge when paired, else Tier-1 Guide HUD fallback
        t2 = r(target_platform="mobile-ios", command_prefix="ui.tree", tier2_wireless_paired=True)
        self.assertEqual(
            t2,
            {
                "wire_slot": "desktop",
                "platform_profile": "mobile-ios",
                "allowed": True,
                "mode": "tier2_paired_wireless_wda_via_host",
            },
        )
        t1_fb = r(target_platform="mobile-ios", command_prefix="ui.tree", tier2_wireless_paired=False)
        self.assertEqual(
            t1_fb,
            {
                "wire_slot": "mobile",
                "platform_profile": "mobile-ios",
                "allowed": True,
                "mode": "tier1_guide_hud_fallback",
            },
        )

    def test_denies_desktop_prefixes_on_mobile_ios_even_with_tier2_paired(self) -> None:
        r = afr.route_apple_fleet_task
        for forbidden in (
            "desktop.x",
            "DESKTOP.OBSERVE",
            "desktop",
            "cli.exec_scoped",
            "CLI.EXEC_SCOPED.RUN",
            "shaft.run",
            "shaft",
            "browser.open",
            "browser",
        ):
            for paired in (False, True):
                res = r(
                    target_platform="mobile-ios",
                    command_prefix=forbidden,
                    tier2_wireless_paired=paired,
                )
                self.assertEqual(
                    res,
                    {
                        "wire_slot": "mobile",
                        "platform_profile": "mobile-ios",
                        "allowed": False,
                        "reason": "DESKTOP_PREFIX_FORBIDDEN_ON_MOBILE_SLOT",
                    },
                )

    def test_route_rejects_invalid_inputs_fail_closed(self) -> None:
        r = afr.route_apple_fleet_task
        for bad_plat in ("android", "windows", "", "   ", None, 123):
            with self.assertRaises(ValueError):
                r(target_platform=bad_plat, command_prefix="ui.tree")  # type: ignore[arg-type]

        for bad_cmd in ("", "   ", "ui.tree --extra", "ui.tree\nfoo", "ui.tree\x00", None, ["ui.tree"]):
            with self.assertRaises(ValueError):
                r(target_platform="mobile-ios", command_prefix=bad_cmd)  # type: ignore[arg-type]

        for bad_bool in ("false", "true", 1, 0, None):
            with self.assertRaises(ValueError):
                r(
                    target_platform="mobile-ios",
                    command_prefix="ui.tree",
                    tier2_wireless_paired=bad_bool,  # type: ignore[arg-type]
                )

    def test_plan_zeromac_verification_stages_and_path_hygiene(self) -> None:
        plan = afr.plan_zeromac_verification_stages

        self.assertEqual(
            plan(changed_paths=["README.md", "core/apple_tier1_client_contract.py"]),
            [afr.LINUX_FAST_VERIFY_STAGE],
        )
        self.assertEqual(plan(changed_paths=[]), [afr.LINUX_FAST_VERIFY_STAGE])
        self.assertEqual(plan(changed_paths=["desktop-agent/linux_daemon.py"]), [afr.LINUX_FAST_VERIFY_STAGE])
        self.assertEqual(plan(changed_paths=["ios-app-docs/README.md"]), [afr.LINUX_FAST_VERIFY_STAGE])
        self.assertEqual(plan(changed_paths=["ios-app/../README.md"]), [afr.LINUX_FAST_VERIFY_STAGE])

        for apple_path in (
            "ios-app/project.yml",
            "./ios-app/project.yml",
            r"ios-app\Sources\App.swift",
            "IOS-App/Info.plist",
            "macos-app/ChaosControl.xcodeproj/project.pbxproj",
            "apple-client/Sources/ChaosWireCore/Frame.swift",
            "ui-shared/CaliberTheme.kt",
            "desktop-agent/macos",
            "desktop-agent/macos/daemon.swift",
            "desktop-agent/macos_host_parity_contract.py",
            "desktop-agent/macos-bridge.swift",
            "docs/../ios-app/project.yml",
        ):
            self.assertEqual(
                plan(changed_paths=["README.md", apple_path]),
                [afr.LINUX_FAST_VERIFY_STAGE, afr.MACOS_15_CI_STAGE],
                msg=f"expected macos-15 stage for {apple_path!r}",
            )

        # Bare str/bytes, non-str entries, absolute paths, NUL bytes, and root escapes fail closed
        for bad_paths in (
            "ios-app/project.yml",
            b"ios-app/project.yml",
            123,
            [None],
            ["/ios-app/project.yml"],
            [r"C:\repo\ios-app\project.yml"],
            ["../ios-app/project.yml"],
            ["ios-app/foo\x00bar"],
        ):
            with self.assertRaises(ValueError):
                plan(changed_paths=bad_paths)  # type: ignore[arg-type]

    def test_cli_self_check_route_and_plan_ci(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(_MOD_PATH), "--self-check-json"],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["sample"]["mode"], "tier2_paired_wireless_wda_via_host")
        self.assertEqual(payload["sample"]["wire_slot"], "desktop")

        out_buf = io.StringIO()
        with redirect_stdout(out_buf):
            rc = afr.main(["--route", "--platform", "mobile-ios", "--cmd", "desktop.observe"])
        self.assertEqual(rc, 0)
        self.assertFalse(json.loads(out_buf.getvalue())["allowed"])

        plan_buf = io.StringIO()
        with redirect_stdout(plan_buf):
            rc = afr.main(["--plan-ci", "README.md", "ios-app/project.yml"])
        self.assertEqual(rc, 0)
        self.assertEqual(
            json.loads(plan_buf.getvalue())["stages"],
            [afr.LINUX_FAST_VERIFY_STAGE, afr.MACOS_15_CI_STAGE],
        )

        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            rc = afr.main(["--route", "--platform", "android", "--cmd", "ui.tree"])
        self.assertEqual(rc, 2)
        self.assertIn("Unsupported Apple target_platform", err_buf.getvalue())

        self.assertEqual(afr.main([]), 0)

    def test_zero_byte_l1_always_loaded_budget_preserved(self) -> None:
        budget = json.loads(
            (_REPO_ROOT / "harness" / "manifests" / "always-loaded-budget.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(int(budget["bytes"]), 7083)
        self.assertTrue(_MOD_PATH.is_file())


if __name__ == "__main__":
    unittest.main()
