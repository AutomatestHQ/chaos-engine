#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for `[CC-MESH-CE-E8]` ChaosEngine Opt-In Fleet Mesh Target Router (`+0 B` L1)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

_MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "addons"
    / "chaos-control-playbooks"
    / "scripts"
    / "fleet_mesh_target_router.py"
)
_SPEC = importlib.util.spec_from_file_location("fleet_mesh_target_router", _MOD_PATH)
assert _SPEC and _SPEC.loader
router = importlib.util.module_from_spec(_SPEC)
sys.modules["fleet_mesh_target_router"] = router
_SPEC.loader.exec_module(router)


class FleetMeshTargetRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.roster = [
            router.FleetTargetNode("dev-linux-86504fba99cd", "rog", "desktop", "linux"),
            router.FleetTargetNode("dev-android-ff4948c641f8", "phone", "mobile", "android"),
            router.FleetTargetNode("dev-macos-112233445566", "macbook", "desktop", "macos"),
            router.FleetTargetNode("dev-android-abcdef012345", "oneplus", "mobile", "android"),
        ]

    def test_routes_explicit_peers_and_legacy_slots_under_single_approval_law(self) -> None:
        plan = router.route_multi_device_campaign(
            self.roster,
            [
                {"target": "desktop", "cmd": "desktop.observe"},
                {"target": "macbook", "cmd": "browser.live_attach"},
                {"target": "mobile", "cmd": "ui.observe_state"},
                {"target": "oneplus", "cmd": "mirror.virtual_display_app"},
                {"target": "dev-android-ff4948c641f8", "cmd": "ui.tree"},
                {"target": " Rog ", "cmd": "shaft.run"},
            ],
            upfront_approvals_granted=1,
        )
        self.assertEqual(
            [p["target_nickname"] for p in plan],
            ["rog", "macbook", "phone", "oneplus", "phone", "rog"],
        )
        self.assertEqual(
            plan[0],
            {
                "target_device_id": "dev-linux-86504fba99cd",
                "target_nickname": "rog",
                "legacy_slot": "desktop",
                "cmd": "desktop.observe",
                "queue_subpath": "queue/dev-linux-86504fba99cd",
            },
        )
        self.assertEqual(plan[2]["legacy_slot"], "mobile")
        self.assertEqual(plan[2]["queue_subpath"], "queue/dev-android-ff4948c641f8")

        # Order-independent legacy slot default precedence + mobile cannot shadow 'desktop'
        reordered = [
            self.roster[2],
            router.FleetTargetNode("dev-android-999999999999", "desktop", "tablet", "android"),
            self.roster[0],
            self.roster[1],
        ]
        reordered_plan = router.route_multi_device_campaign(
            reordered,
            [
                {"target": "desktop", "cmd": "desktop.observe"},
                {"target": "mobile", "cmd": "ui.observe_state"},
            ],
        )
        self.assertEqual([p["target_nickname"] for p in reordered_plan], ["rog", "phone"])

    def test_blocks_s25_desktop_commands_on_mobile_and_approval_overflow(self) -> None:
        for bad_alias in ("s25", "S25", " s25 "):
            with self.assertRaises(router.FleetRouterError) as s25:
                router.route_multi_device_campaign(self.roster, [{"target": bad_alias, "cmd": "ui.tree"}])
            self.assertEqual(s25.exception.code, "ERR_FORBIDDEN_S25_ALIAS")

        for s25_roster in (
            [router.FleetTargetNode("dev-android-000000000001", " s25 ", "mobile", "android")],
            [router.FleetTargetNode("s25", "phone", "mobile", "android")],
        ):
            with self.assertRaises(router.FleetRouterError) as s25_node:
                router.route_multi_device_campaign(s25_roster, [{"target": "mobile", "cmd": "ui.tree"}])
            self.assertEqual(s25_node.exception.code, "ERR_FORBIDDEN_S25_ALIAS")

        for bad_cmd_str in (
            "browser.live_attach",
            "desktop.observe",
            "cli.exec_scoped",
            "CLI.EXEC_SCOPED",
            " shaft.run ",
        ):
            with self.assertRaises(router.FleetRouterError) as bad_cmd:
                router.route_multi_device_campaign(self.roster, [{"target": "phone", "cmd": bad_cmd_str}])
            self.assertEqual(bad_cmd.exception.code, "ERR_DESKTOP_CMD_ON_MOBILE")

        with self.assertRaises(router.FleetRouterError) as tablet_cmd:
            router.route_multi_device_campaign(
                [router.FleetTargetNode("dev-android-111111111111", "pad", "tablet", "android")],
                [{"target": "pad", "cmd": "desktop.observe"}],
            )
        self.assertEqual(tablet_cmd.exception.code, "ERR_DESKTOP_CMD_ON_MOBILE")

        with self.assertRaises(router.FleetRouterError) as bad_req:
            router.route_multi_device_campaign(self.roster, ["not-a-mapping"])  # type: ignore[list-item]
        self.assertEqual(bad_req.exception.code, "ERR_INVALID_REQUEST")

        for bad_cmd_val in (["cli.exec_scoped"], "", "   "):
            with self.assertRaises(router.FleetRouterError) as bad_cmd_type:
                router.route_multi_device_campaign(self.roster, [{"target": "phone", "cmd": bad_cmd_val}])
            self.assertEqual(bad_cmd_type.exception.code, "ERR_INVALID_CMD")

        for bad_target_val in (["rog"], "", "   "):
            with self.assertRaises(router.FleetRouterError) as bad_target_type:
                router.route_multi_device_campaign(self.roster, [{"target": bad_target_val, "cmd": "ui.tree"}])
            self.assertEqual(bad_target_type.exception.code, "ERR_INVALID_TARGET")

        for bad_approvals in (2, 0, -1, 1.0, "1", True):
            with self.assertRaises(router.FleetRouterError) as bad_app:
                router.route_multi_device_campaign(
                    self.roster,
                    [{"target": "rog", "cmd": "ui.tree"}],
                    upfront_approvals_granted=bad_approvals,  # type: ignore[arg-type]
                )
            self.assertEqual(bad_app.exception.code, "ERR_SINGLE_APPROVAL_LAW")

        for bad_id in ("../escape", "a/b", "a\\b", ".hidden", "dev-1.", "", "a" * 65, "a..b"):
            with self.assertRaises(router.FleetRouterError) as inv_id:
                router.route_multi_device_campaign(
                    [router.FleetTargetNode(bad_id, "rog", "desktop", "linux")],
                    [{"target": "rog", "cmd": "ui.tree"}],
                )
            self.assertEqual(inv_id.exception.code, "ERR_INVALID_DEVICE_ID")

        for pair in (
            ("dev-android-000000000001", "dev-android-000000000001"),
            ("dev-1", "DEV-1"),
        ):
            with self.assertRaises(router.FleetRouterError) as dup_id:
                router.route_multi_device_campaign(
                    [
                        router.FleetTargetNode(pair[0], "a", "mobile", "android"),
                        router.FleetTargetNode(pair[1], "b", "mobile", "android"),
                    ],
                    [{"target": "a", "cmd": "ui.tree"}],
                )
            self.assertEqual(dup_id.exception.code, "ERR_DUPLICATE_DEVICE_ID")

        with self.assertRaises(router.FleetRouterError) as dup_nick:
            router.route_multi_device_campaign(
                [
                    router.FleetTargetNode("dev-android-000000000001", "dup", "mobile", "android"),
                    router.FleetTargetNode("dev-android-000000000002", "dup", "mobile", "android"),
                ],
                [{"target": "dup", "cmd": "ui.tree"}],
            )
        self.assertEqual(dup_nick.exception.code, "ERR_AMBIGUOUS_TARGET")

        with self.assertRaises(router.FleetRouterError) as dup_rog:
            router.route_multi_device_campaign(
                [
                    router.FleetTargetNode("dev-linux-000000000001", "rog", "desktop", "linux"),
                    router.FleetTargetNode("dev-linux-000000000002", " Rog ", "desktop", "linux"),
                ],
                [{"target": "desktop", "cmd": "ui.tree"}],
            )
        self.assertEqual(dup_rog.exception.code, "ERR_AMBIGUOUS_TARGET")

        with self.assertRaises(router.FleetRouterError) as dup_phone:
            router.route_multi_device_campaign(
                [
                    router.FleetTargetNode("dev-android-000000000001", "phone", "mobile", "android"),
                    router.FleetTargetNode("dev-android-000000000002", " Phone ", "tablet", "android"),
                ],
                [{"target": "mobile", "cmd": "ui.tree"}],
            )
        self.assertEqual(dup_phone.exception.code, "ERR_AMBIGUOUS_TARGET")

        with self.assertRaises(router.FleetRouterError) as bad_ff:
            router.route_multi_device_campaign(
                [router.FleetTargetNode("dev-linux-000000000001", "rog", "toaster", "linux")],
                [{"target": "rog", "cmd": "ui.tree"}],
            )
        self.assertEqual(bad_ff.exception.code, "ERR_INVALID_FORM_FACTOR")

        for off_val in (False, "false", 1, "true"):
            with self.assertRaises(router.FleetRouterError) as off:
                router.route_multi_device_campaign(
                    [router.FleetTargetNode("dev-linux-000000000001", "rog", "desktop", "linux", online=off_val)],  # type: ignore[arg-type]
                    [{"target": "rog", "cmd": "ui.tree"}],
                )
            self.assertEqual(off.exception.code, "ERR_TARGET_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
