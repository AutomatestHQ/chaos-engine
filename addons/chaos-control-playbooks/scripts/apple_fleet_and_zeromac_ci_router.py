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
import re
import sys
import unicodedata

TIER1_IOS_COMMANDS: frozenset[str] = frozenset(
    {
        "web.share_link_batch",
        "wkwebview.tree",
        "guide.pip_hud",
        "fleet.remote_view",
    }
)
UI_MOBILE_COMMANDS: frozenset[str] = frozenset(
    {
        "ui.assert_header",
        "ui.double_tap",
        "ui.drag",
        "ui.if_present_tap",
        "ui.key",
        "ui.long_press",
        "ui.observe_state",
        "ui.paste_text",
        "ui.rehydrate_observation",
        "ui.replace_text",
        "ui.screenshot",
        "ui.scroll_until_visible",
        "ui.swipe",
        "ui.tap",
        "ui.tree",
        "ui.type",
        "ui.wait_idle",
        "ui.wait_ms",
        "ui.wait_tree_settle",
    }
)
DESKTOP_ONLY_CMD_NAMESPACES: frozenset[str] = frozenset({"browser", "desktop", "shaft"})
DESKTOP_ONLY_CMD_PREFIXES: tuple[str, ...] = ("browser.", "desktop.", "cli.exec_scoped", "shaft.")
APPLE_CI_DIR_PREFIXES: tuple[str, ...] = ("ios-app", "macos-app", "apple-client", "ui-shared")
APPLE_MACOS_AGENT_PREFIX: str = "desktop-agent/macos"
LINUX_FAST_VERIFY_STAGE: str = "linux_fast_verify:protocol_kmp_swift_core"
MACOS_15_CI_STAGE: str = "macos_15_ci:xcodegen_simctl_loopback_xcuitest"
_ASCII_TOKEN_RE = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$", re.ASCII)


def _has_control_or_format(value: str) -> bool:
    return any(unicodedata.category(ch) in {"Cc", "Cf"} for ch in value)


def _is_desktop_only_command(command: str) -> bool:
    return command in DESKTOP_ONLY_CMD_NAMESPACES or command.startswith(DESKTOP_ONLY_CMD_PREFIXES)


def route_apple_fleet_task(
    *,
    target_platform: str,
    command_prefix: str,
    tier2_wireless_paired: bool = False,
) -> dict[str, object]:
    """Route an Apple fleet command across desktop-macos or mobile-ios Tier-1/Tier-2."""
    if not isinstance(target_platform, str) or not target_platform.isascii() or _has_control_or_format(target_platform):
        raise ValueError(f"Unsupported Apple target_platform: {target_platform!r}")
    platform = target_platform.strip().lower()
    if platform not in {"desktop-macos", "mobile-ios"}:
        raise ValueError(f"Unsupported Apple target_platform: {target_platform!r}")

    if not isinstance(command_prefix, str) or not command_prefix.isascii() or _has_control_or_format(command_prefix):
        raise ValueError("command_prefix must be an ASCII non-empty command token without control chars")
    command = command_prefix.strip().lower()
    if not command or not _ASCII_TOKEN_RE.fullmatch(command):
        raise ValueError(
            "command_prefix must be an ASCII dot/dash/underscore-delimited token without spaces or control chars"
        )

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
    if command in UI_MOBILE_COMMANDS:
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
    return {
        "wire_slot": "mobile",
        "platform_profile": platform,
        "allowed": False,
        "reason": "UNKNOWN_COMMAND_FORBIDDEN_ON_MOBILE_SLOT",
    }


def _normalize_repo_path(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"changed_paths entries must be strings, got {type(raw).__name__}")
    if _has_control_or_format(raw):
        raise ValueError("changed_paths entries must not contain control or format characters")
    cleaned = raw.strip().replace("\\", "/")
    if not cleaned:
        return ""
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha()):
        raise ValueError(f"changed_paths must contain repo-relative paths, got {raw!r}")
    norm = posixpath.normpath(cleaned)
    if norm == ".." or norm.startswith("../"):
        raise ValueError(f"changed_paths entry escapes repository root: {raw!r}")
    return "" if norm == "." else norm


def _matches_apple_prefix(lower_path: str) -> bool:
    if not lower_path:
        return False
    if any(lower_path == prefix or lower_path.startswith(f"{prefix}/") for prefix in APPLE_CI_DIR_PREFIXES):
        return True
    return lower_path.startswith(APPLE_MACOS_AGENT_PREFIX)


def _fold_non_ascii_path(norm_path: str) -> str:
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", norm_path) if not unicodedata.combining(ch)
    ).replace("\\", "/")
    if folded.startswith("/") or (len(folded) >= 2 and folded[1] == ":" and folded[0].isalpha()):
        raise ValueError(f"changed_paths must contain repo-relative paths, got {norm_path!r}")
    folded_norm = posixpath.normpath(folded)
    if folded_norm == ".." or folded_norm.startswith("../"):
        raise ValueError(f"changed_paths entry escapes repository root: {norm_path!r}")
    return "" if folded_norm == "." else folded_norm.lower()


def _is_apple_ci_path(norm_path: str) -> bool:
    if not norm_path:
        return False
    if _matches_apple_prefix(norm_path.lower()):
        return True
    if not norm_path.isascii():
        # Fold combining marks and fullwidth ASCII/separators without dropping unrelated base characters.
        return _matches_apple_prefix(_fold_non_ascii_path(norm_path))
    return False


def plan_zeromac_verification_stages(*, changed_paths: Iterable[str]) -> list[str]:
    """Plan Linux-first Zero-Mac CI verification stages, gating macos-15 strictly on Apple paths."""
    if isinstance(changed_paths, (str, bytes, bytearray)) or not isinstance(changed_paths, Iterable):
        raise ValueError("changed_paths must be an iterable of repo-relative path strings, not str/bytes/bytearray")
    out = [LINUX_FAST_VERIFY_STAGE]
    needs_macos = False
    for entry in changed_paths:
        norm = _normalize_repo_path(entry)
        if _is_apple_ci_path(norm):
            needs_macos = True
    if needs_macos:
        out.append(MACOS_15_CI_STAGE)
    return out


def _run_self_check() -> dict[str, object]:
    sample = route_apple_fleet_task(
        target_platform="mobile-ios",
        command_prefix="ui.tree",
        tier2_wireless_paired=True,
    )
    macos_res = route_apple_fleet_task(target_platform="desktop-macos", command_prefix="ui.tree")
    t1_res = route_apple_fleet_task(target_platform="mobile-ios", command_prefix="web.share_link_batch")
    deny_res = route_apple_fleet_task(
        target_platform="mobile-ios",
        command_prefix="desktop.observe",
        tier2_wireless_paired=True,
    )
    linux_only = plan_zeromac_verification_stages(changed_paths=["README.md"])
    apple_both = plan_zeromac_verification_stages(changed_paths=["ios-app/project.yml"])
    checks = {
        "desktop_macos": macos_res.get("mode") == "native_macos_daemon"
        and macos_res.get("wire_slot") == "desktop"
        and macos_res.get("capture_backend") == "ScreenCaptureKit.SCStream"
        and macos_res.get("allowed") is True,
        "mobile_ios_tier1": t1_res.get("allowed") is True
        and t1_res.get("mode") == "tier1_sandboxed_ios"
        and t1_res.get("wire_slot") == "mobile",
        "mobile_ios_tier2": sample.get("allowed") is True
        and sample.get("mode") == "tier2_paired_wireless_wda_via_host"
        and sample.get("wire_slot") == "desktop",
        "mobile_ios_desktop_deny": deny_res.get("allowed") is False
        and deny_res.get("reason") == "DESKTOP_PREFIX_FORBIDDEN_ON_MOBILE_SLOT",
        "zeromac_ci_stages": linux_only == [LINUX_FAST_VERIFY_STAGE]
        and apple_both == [LINUX_FAST_VERIFY_STAGE, MACOS_15_CI_STAGE],
    }
    return {"ok": all(checks.values()), "checks": checks, "sample": sample}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Opt-in ChaosEngine Apple fleet & Zero-Mac CI stage router (+0 B L1).",
        allow_abbrev=False,
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--self-check-json",
        action="store_true",
        help="Emit deterministic self-check JSON payload.",
    )
    mode.add_argument(
        "--route",
        action="store_true",
        help="Route a single Apple fleet task using --platform and --cmd (exits 0 allowed, 1 denied, 2 invalid).",
    )
    mode.add_argument(
        "--plan-ci",
        action="store_true",
        help="Plan Zero-Mac CI stages for positional repo-relative changed paths (use -- before dash-prefixed paths).",
    )
    parser.add_argument("--platform", help="Target platform (mobile-ios or desktop-macos) for --route.")
    parser.add_argument("--cmd", help="Command prefix for --route.")
    parser.add_argument(
        "--tier2-wireless-paired",
        action="store_true",
        help="Enable Tier-2 paired wireless WDA host bridge routing for --route.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="Changed repo-relative paths for --plan-ci.",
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
    if args.paths and not args.plan_ci:
        parser.error("positional PATH arguments require --plan-ci")
    if args.self_check_json:
        payload = _run_self_check()
        print(json.dumps(payload, sort_keys=True))
        return 0 if payload["ok"] else 1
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
        return 0 if decision["allowed"] else 1
    try:
        stages = plan_zeromac_verification_stages(changed_paths=args.paths)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"stages": stages}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
