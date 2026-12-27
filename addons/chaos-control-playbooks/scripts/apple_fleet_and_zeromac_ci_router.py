#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Opt-in ChaosEngine router for mobile-ios (Tier-1/Tier-2), desktop-macos, and Zero-Mac CI (+0 B L1).

Clean-room Apache-2.0 helper inside
``addons/chaos-control-playbooks/scripts/apple_fleet_and_zeromac_ci_router.py``
for ``[APPLE-CE-ROUTER-E8]`` (AutomatestHQ/chaos-engine#1373).
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
import json
import posixpath
import sys

TIER1_IOS_COMMANDS: frozenset[str] = frozenset(
    {
        "web.share_link_batch",
        "wkwebview.tree",
        "guide.pip_hud",
        "fleet.remote_view",
    }
)
DESKTOP_ONLY_CMD_NAMESPACES: frozenset[str] = frozenset({"browser", "desktop", "shaft"})
DESKTOP_ONLY_CMD_PREFIXES: tuple[str, ...] = ("browser.", "desktop.", "cli.exec_scoped.", "shaft.")
APPLE_CI_DIR_PREFIXES: tuple[str, ...] = ("ios-app", "macos-app", "apple-client", "ui-shared")
APPLE_MACOS_AGENT_PREFIX: str = "desktop-agent/macos"
LINUX_FAST_VERIFY_STAGE: str = "linux_fast_verify:protocol_kmp_swift_core"
MACOS_15_CI_STAGE: str = "macos_15_ci:xcodegen_simctl_loopback_xcuitest"


def _has_control_or_space(value: str) -> bool:
    return any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _is_desktop_only_command(command: str) -> bool:
    return (
        command == "cli.exec_scoped"
        or command in DESKTOP_ONLY_CMD_NAMESPACES
        or command.startswith(DESKTOP_ONLY_CMD_PREFIXES)
    )


def route_apple_fleet_task(
    *,
    target_platform: str,
    command_prefix: str,
    tier2_wireless_paired: bool = False,
) -> dict[str, object]:
    """Route an Apple fleet command across desktop-macos or mobile-ios Tier-1/Tier-2."""
    if not isinstance(target_platform, str):
        raise ValueError(f"Unsupported Apple target_platform: {target_platform!r}")
    platform = target_platform.strip().lower()
    if platform not in {"desktop-macos", "mobile-ios"}:
        raise ValueError(f"Unsupported Apple target_platform: {target_platform!r}")

    if not isinstance(command_prefix, str):
        raise ValueError("command_prefix must be a non-empty string")
    command = command_prefix.strip().lower()
    if not command or _has_control_or_space(command):
        raise ValueError("command_prefix must be a non-empty token without whitespace or control characters")

    if not isinstance(tier2_wireless_paired, bool):
        raise ValueError("tier2_wireless_paired must be a bool")

    if platform == "desktop-macos":
        return {
            "wire_slot": "desktop",
            "platform_profile": platform,
            "capture_backend": "ScreenCaptureKit.SCStream",
            "allowed": True,
            "mode": "native_macos_daemon",
        }

    if _is_desktop_only_command(command):
        return {
            "wire_slot": "mobile",
            "platform_profile": platform,
            "allowed": False,
            "reason": "DESKTOP_PREFIX_FORBIDDEN_ON_MOBILE_SLOT",
        }
    if command in TIER1_IOS_COMMANDS:
        return {
            "wire_slot": "mobile",
            "platform_profile": platform,
            "allowed": True,
            "mode": "tier1_sandboxed_ios",
        }
    return {
        "wire_slot": "desktop" if tier2_wireless_paired else "mobile",
        "platform_profile": platform,
        "allowed": True,
        "mode": (
            "tier2_paired_wireless_wda_via_host"
            if tier2_wireless_paired
            else "tier1_guide_hud_fallback"
        ),
    }


def _normalize_repo_path(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"changed_paths entries must be strings, got {type(raw).__name__}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError("changed_paths entries must not contain control characters")
    cleaned = raw.strip().replace("\\", "/")
    if not cleaned:
        return ""
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha()):
        raise ValueError(f"changed_paths must contain repo-relative paths, got {raw!r}")
    norm = posixpath.normpath(cleaned)
    if norm == ".." or norm.startswith("../"):
        raise ValueError(f"changed_paths entry escapes repository root: {raw!r}")
    return "" if norm == "." else norm.lower()


def _is_apple_ci_path(norm_path: str) -> bool:
    if not norm_path:
        return False
    if any(norm_path == prefix or norm_path.startswith(f"{prefix}/") for prefix in APPLE_CI_DIR_PREFIXES):
        return True
    return norm_path == APPLE_MACOS_AGENT_PREFIX or norm_path.startswith(
        (
            f"{APPLE_MACOS_AGENT_PREFIX}/",
            f"{APPLE_MACOS_AGENT_PREFIX}_",
            f"{APPLE_MACOS_AGENT_PREFIX}-",
        )
    )


def plan_zeromac_verification_stages(*, changed_paths: Iterable[str]) -> list[str]:
    """Plan Linux-first Zero-Mac CI verification stages, gating macos-15 strictly on Apple paths."""
    if isinstance(changed_paths, (str, bytes)) or not isinstance(changed_paths, Iterable):
        raise ValueError("changed_paths must be an iterable of repo-relative path strings, not str/bytes")
    out = [LINUX_FAST_VERIFY_STAGE]
    needs_macos = False
    for entry in changed_paths:
        norm = _normalize_repo_path(entry)
        if _is_apple_ci_path(norm):
            needs_macos = True
    if needs_macos:
        out.append(MACOS_15_CI_STAGE)
    return out


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Opt-in ChaosEngine Apple fleet & Zero-Mac CI stage router (+0 B L1)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--self-check-json",
        action="store_true",
        help="Emit deterministic self-check JSON payload.",
    )
    mode.add_argument(
        "--route",
        action="store_true",
        help="Route a single Apple fleet task using --platform and --cmd.",
    )
    mode.add_argument(
        "--plan-ci",
        nargs="*",
        metavar="PATH",
        help="Plan Zero-Mac CI stages for changed repo-relative paths.",
    )
    parser.add_argument("--platform", help="Target platform (mobile-ios or desktop-macos) for --route.")
    parser.add_argument("--cmd", help="Command prefix for --route.")
    parser.add_argument(
        "--tier2-wireless-paired",
        action="store_true",
        help="Enable Tier-2 paired wireless WDA host bridge routing for --route.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    route_extras_used = (
        args.platform is not None or args.cmd is not None or bool(args.tier2_wireless_paired)
    )
    if route_extras_used and not args.route:
        parser.error("--platform, --cmd, and --tier2-wireless-paired require --route")
    if args.self_check_json:
        print(
            json.dumps(
                {
                    "ok": True,
                    "sample": route_apple_fleet_task(
                        target_platform="mobile-ios",
                        command_prefix="ui.tree",
                        tier2_wireless_paired=True,
                    ),
                },
                sort_keys=True,
            )
        )
        return 0
    if args.route:
        if args.platform is None or args.cmd is None:
            parser.error("--route requires both --platform and --cmd")
        try:
            decision = route_apple_fleet_task(
                target_platform=args.platform,
                command_prefix=args.cmd,
                tier2_wireless_paired=bool(args.tier2_wireless_paired),
            )
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps(decision, sort_keys=True))
        return 0
    if args.plan_ci is not None:
        try:
            stages = plan_zeromac_verification_stages(changed_paths=args.plan_ci)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(json.dumps({"stages": stages}, sort_keys=True))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
