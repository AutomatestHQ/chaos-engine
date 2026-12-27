#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for [APPLE-CE-ROUTER-E8] Apple fleet & Zero-Mac CI stage router (+0 B L1)."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MOD_PATH = (
    _REPO_ROOT
    / "addons"
    / "chaos-control-playbooks"
    / "scripts"
    / "apple_fleet_and_zeromac_ci_router.py"
)
_MOD_NAME = "apple_fleet_and_zeromac_ci_router"
_SPEC = importlib.util.spec_from_file_location(_MOD_NAME, _MOD_PATH)
assert _SPEC and _SPEC.loader
afr = importlib.util.module_from_spec(_SPEC)
sys.modules[_MOD_NAME] = afr
try:
    _SPEC.loader.exec_module(afr)
except BaseException:
    sys.modules.pop(_MOD_NAME, None)
    raise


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
        self.assertEqual(
            r(target_platform="  Desktop-MacOS ", command_prefix=" DESKTOP.OBSERVE ")["mode"],
            "native_macos_daemon",
        )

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
            res_t2 = r(target_platform="mobile-ios", command_prefix=cmd, tier2_wireless_paired=True)
            self.assertEqual(res_t2["mode"], "tier1_sandboxed_ios")
            self.assertEqual(res_t2["wire_slot"], "mobile")

        self.assertEqual(len(afr.UI_MOBILE_COMMANDS), 19)
        for ui_cmd in sorted(afr.UI_MOBILE_COMMANDS):
            t2 = r(target_platform="mobile-ios", command_prefix=ui_cmd, tier2_wireless_paired=True)
            self.assertEqual(
                t2,
                {
                    "wire_slot": "desktop",
                    "platform_profile": "mobile-ios",
                    "allowed": True,
                    "mode": "tier2_paired_wireless_wda_via_host",
                },
                msg=ui_cmd,
            )
            t1_fb = r(target_platform="mobile-ios", command_prefix=ui_cmd, tier2_wireless_paired=False)
            self.assertEqual(
                t1_fb,
                {
                    "wire_slot": "mobile",
                    "platform_profile": "mobile-ios",
                    "allowed": True,
                    "mode": "tier1_guide_hud_fallback",
                },
                msg=ui_cmd,
            )

    def test_denies_desktop_and_unknown_commands_on_mobile_ios(self) -> None:
        r = afr.route_apple_fleet_task
        for forbidden in (
            "desktop.x",
            "DESKTOP.OBSERVE",
            "desktop",
            "cli.exec_scoped",
            "cli.exec_scoped_v2",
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

        for unknown in (
            "cli.exec",
            "shell.exec",
            "desktop_observe",
            "browser_open",
            "ui",
            "ui.desktop.observe",
            "ui.cli.exec_scoped",
            "ui.unknown",
            "ui.tree.extra",
            "other.action",
        ):
            for paired in (False, True):
                res = r(
                    target_platform="mobile-ios",
                    command_prefix=unknown,
                    tier2_wireless_paired=paired,
                )
                self.assertEqual(
                    res,
                    {
                        "wire_slot": "mobile",
                        "platform_profile": "mobile-ios",
                        "allowed": False,
                        "reason": "UNKNOWN_COMMAND_FORBIDDEN_ON_MOBILE_SLOT",
                    },
                )

    def test_route_rejects_invalid_and_unicode_bypass_inputs_fail_closed(self) -> None:
        r = afr.route_apple_fleet_task
        for bad_plat in (
            "android",
            "windows",
            "",
            "   ",
            "mobile-ios\n",
            "\x1cmobile-ios\x1f",
            "DES\u212aTOP-MACOS",
            "mobile-\u0130os",
            None,
            123,
        ):
            with self.assertRaises(ValueError):
                r(target_platform=bad_plat, command_prefix="ui.tree")  # type: ignore[arg-type]

        for bad_cmd in (
            "",
            "   ",
            "ui.tree --extra",
            "ui.tree\nfoo",
            "ui.tree\r\n",
            "\tdesktop.observe\x0b",
            "ui.tree\x00",
            "ui.tree\x9b",
            "ui.tree\ufeff",
            ".desktop.observe",
            "ui.",
            "ui..tree",
            "\u017fhaft.run",
            "CL\u0130.exec_scoped",
            "desktop\u200b.observe",
            "d\u0435sktop.observe",
            None,
            ["ui.tree"],
        ):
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
            plan(
                changed_paths=[
                    "README.md",
                    "core/apple_tier1_client_contract.py",
                    "docs/caf\u00e9.md",
                    "\u4e2dios-app/README.md",
                    "ui-\u4e2dshared/README.md",
                ]
            ),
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
            "\u0130os-app/project.yml",
            "\uff0e/ios-app/project.yml",
            "docs/\uff0e\uff0e/ios-app/project.yml",
            "macos-app/ChaosControl.xcodeproj/project.pbxproj",
            "apple-client/Sources/ChaosWireCore/Frame.swift",
            "ui-shared/CaliberTheme.kt",
            "desktop-agent/macos",
            "desktop-agent/macos/daemon.swift",
            "desktop-agent/macos_host_parity_contract.py",
            "desktop-agent/macos-bridge.swift",
            "desktop-agent/macos.swift",
            "desktop-agent/macos.py",
            "desktop-agent/macos2/daemon.swift",
            "docs/../ios-app/project.yml",
        ):
            self.assertEqual(
                plan(changed_paths=["README.md", apple_path]),
                [afr.LINUX_FAST_VERIFY_STAGE, afr.MACOS_15_CI_STAGE],
                msg=f"expected macos-15 stage for {apple_path!r}",
            )

        for bad_paths in (
            "ios-app/project.yml",
            b"ios-app/project.yml",
            bytearray(b"ios-app/project.yml"),
            123,
            [None],
            ["/ios-app/project.yml"],
            ["\uff0fios-app/project.yml"],
            [r"C:\repo\ios-app\project.yml"],
            ["../ios-app/project.yml"],
            ["ios-app/project.yml", "../escape.txt"],
            ["ios-app/foo\x00bar"],
            ["ios-app\u200b/project.yml"],
            ["desktop-agent/macos\x9b/daemon.swift"],
            ["ios-app/file\u202ename.swift"],
        ):
            with self.assertRaises(ValueError):
                plan(changed_paths=bad_paths)  # type: ignore[arg-type]

    def test_cli_self_check_route_plan_ci_and_error_modes(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(_MOD_PATH), "--self-check-json"],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertTrue(all(payload["checks"].values()))
        self.assertEqual(payload["sample"]["mode"], "tier2_paired_wireless_wda_via_host")
        self.assertEqual(payload["sample"]["wire_slot"], "desktop")

        out_buf = io.StringIO()
        with redirect_stdout(out_buf):
            rc = afr.main(
                ["--route", "--platform", "mobile-ios", "--cmd", "ui.tree", "--tier2-wireless-paired"]
            )
        self.assertEqual(rc, 0)
        routed = json.loads(out_buf.getvalue())
        self.assertEqual(routed["mode"], "tier2_paired_wireless_wda_via_host")
        self.assertEqual(routed["wire_slot"], "desktop")

        for denied_cmd, expected_reason in (
            ("desktop.observe", "DESKTOP_PREFIX_FORBIDDEN_ON_MOBILE_SLOT"),
            ("shell.exec", "UNKNOWN_COMMAND_FORBIDDEN_ON_MOBILE_SLOT"),
        ):
            deny_buf = io.StringIO()
            with redirect_stdout(deny_buf):
                rc = afr.main(
                    ["--route", "--platform", "mobile-ios", "--cmd", denied_cmd, "--tier2-wireless-paired"]
                )
            self.assertEqual(rc, 1)
            denied = json.loads(deny_buf.getvalue())
            self.assertFalse(denied["allowed"])
            self.assertEqual(denied["reason"], expected_reason)

        plan_buf = io.StringIO()
        with redirect_stdout(plan_buf):
            rc = afr.main(["--plan-ci", "README.md", "ios-app/project.yml"])
        self.assertEqual(rc, 0)
        self.assertEqual(
            json.loads(plan_buf.getvalue())["stages"],
            [afr.LINUX_FAST_VERIFY_STAGE, afr.MACOS_15_CI_STAGE],
        )

        empty_buf = io.StringIO()
        with redirect_stdout(empty_buf):
            self.assertEqual(afr.main(["--plan-ci"]), 0)
        self.assertEqual(json.loads(empty_buf.getvalue())["stages"], [afr.LINUX_FAST_VERIFY_STAGE])

        dash_buf = io.StringIO()
        with redirect_stdout(dash_buf):
            self.assertEqual(afr.main(["--plan-ci", "--", "-weird.txt"]), 0)
        self.assertEqual(json.loads(dash_buf.getvalue())["stages"], [afr.LINUX_FAST_VERIFY_STAGE])

        err_buf = io.StringIO()
        with redirect_stderr(err_buf):
            rc = afr.main(["--route", "--platform", "android", "--cmd", "ui.tree"])
        self.assertEqual(rc, 2)
        self.assertIn("Unsupported Apple target_platform", err_buf.getvalue())

        bad_plan_err = io.StringIO()
        with redirect_stderr(bad_plan_err):
            rc = afr.main(["--plan-ci", "../escape.txt"])
        self.assertEqual(rc, 2)

        for bad_argv in (
            [],
            ["--self"],
            ["--rou"],
            ["--self-check-json", "--route"],
            ["--self-check-json", "--platform", "mobile-ios"],
            ["--route", "--platform", "mobile-ios"],
            ["--self-check-json", "README.md"],
        ):
            with redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    afr.main(bad_argv)
            self.assertEqual(exc.exception.code, 2)

    def test_zero_byte_l1_always_loaded_budget_preserved(self) -> None:
        budget = json.loads(
            (_REPO_ROOT / "harness" / "manifests" / "always-loaded-budget.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertLessEqual(int(budget["bytes"]), 7083)
        self.assertTrue(_MOD_PATH.is_file())


if __name__ == "__main__":
    unittest.main()
