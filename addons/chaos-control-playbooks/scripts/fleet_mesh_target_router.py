# SPDX-License-Identifier: Apache-2.0
"""Opt-In ChaosEngine Fleet Mesh Target Router & Single-Approval Campaign Planner (`+0 B` L1).

Clean-room Apache-2.0 helper inside `addons/chaos-control-playbooks/scripts/fleet_mesh_target_router.py`
for `[CC-MESH-CE-E8]`.
Resolves N-device fleet nicknames (`workstation`, `phone`, `macbook`, `oneplus`, `winbox`) and explicit
`dev-<platform>-<12hex>` IDs while preserving backward-compatible `desktop` -> `workstation` and
`mobile` -> `phone` aliases, enforcing `MAX_APPROVALS = 1`, blocking deprecated legacy aliases, and adding `+0 B`
to `always-loaded-budget.json`.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping, Sequence

DESKTOP_ONLY_CMD_PREFIXES = ("browser.", "desktop.", "cli.exec_scoped", "shaft.")
VALID_FORM_FACTORS = frozenset({"desktop", "mobile", "tablet"})
MAX_CAMPAIGN_APPROVALS = 1
_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class FleetRouterError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class FleetTargetNode:
    device_id: str
    nickname: str
    form_factor: str  # "desktop" | "mobile" | "tablet"
    platform: str
    online: bool = True


def _pick_default(
    candidates: Sequence[FleetTargetNode],
    preferred_nick: str,
) -> tuple[FleetTargetNode | None, bool]:
    preferred = [n for n in candidates if n.nickname.strip().casefold() == preferred_nick]
    if len(preferred) > 1:
        return None, True
    if preferred:
        return preferred[0], False
    return (candidates[0] if candidates else None), False


def route_multi_device_campaign(
    roster: Sequence[FleetTargetNode],
    requests: Sequence[Mapping[str, Any]],
    *,
    upfront_approvals_granted: int = 1,
) -> list[dict[str, Any]]:
    if (
        isinstance(upfront_approvals_granted, bool)
        or not isinstance(upfront_approvals_granted, int)
        or upfront_approvals_granted != MAX_CAMPAIGN_APPROVALS
    ):
        raise FleetRouterError("ERR_SINGLE_APPROVAL_LAW", "Multi-device campaign requires exactly MAX_APPROVALS = 1")

    by_id: dict[str, FleetTargetNode] = {}
    by_id_cf: set[str] = set()
    by_nick: dict[str, list[FleetTargetNode]] = {}
    desktops: list[FleetTargetNode] = []
    mobiles: list[FleetTargetNode] = []

    for n in roster:
        if (
            not isinstance(n.device_id, str)
            or not _DEVICE_ID_RE.fullmatch(n.device_id)
            or ".." in n.device_id
            or n.device_id.endswith(".")
        ):
            raise FleetRouterError("ERR_INVALID_DEVICE_ID", f"Invalid device_id {n.device_id!r}")
        if not isinstance(n.nickname, str) or not n.nickname.strip():
            raise FleetRouterError("ERR_INVALID_NICKNAME", f"Invalid nickname {n.nickname!r}")
        if not isinstance(n.form_factor, str) or n.form_factor not in VALID_FORM_FACTORS:
            raise FleetRouterError("ERR_INVALID_FORM_FACTOR", f"Invalid form_factor {n.form_factor!r}")
        id_cf = n.device_id.casefold()
        if id_cf in by_id_cf:
            raise FleetRouterError("ERR_DUPLICATE_DEVICE_ID", f"Duplicate device_id {n.device_id!r}")
        by_id[n.device_id] = n
        by_id_cf.add(id_cf)
        by_nick.setdefault(n.nickname.strip().casefold(), []).append(n)
        if n.form_factor == "desktop":
            desktops.append(n)
        else:
            mobiles.append(n)

    default_desktop, desktop_ambig = _pick_default(desktops, "workstation")
    default_mobile, mobile_ambig = _pick_default(mobiles, "phone")

    routed_plan: list[dict[str, Any]] = []
    for req in requests:
        if not isinstance(req, Mapping):
            raise FleetRouterError("ERR_INVALID_REQUEST", "Request must be a mapping")
        raw_target_val = req.get("target")
        if not isinstance(raw_target_val, str) or not raw_target_val.strip():
            raise FleetRouterError("ERR_INVALID_TARGET", "Target must be a non-empty string")
        raw_target = raw_target_val.strip()
        target_cf = raw_target.casefold()
        if target_cf == "legacy-phone":
            raise FleetRouterError("ERR_FORBIDDEN_LEGACY_ALIAS", "Never target 'legacy-phone'; use 'phone' or explicit device_id")

        node: FleetTargetNode | None
        if target_cf == "desktop":
            if desktop_ambig:
                raise FleetRouterError("ERR_AMBIGUOUS_TARGET", "Multiple desktop peers share nickname 'workstation'")
            node = default_desktop
        elif target_cf == "mobile":
            if mobile_ambig:
                raise FleetRouterError("ERR_AMBIGUOUS_TARGET", "Multiple mobile peers share nickname 'phone'")
            node = default_mobile
        elif raw_target in by_id:
            node = by_id[raw_target]
        elif target_cf in by_nick:
            matches = by_nick[target_cf]
            if len(matches) != 1:
                raise FleetRouterError("ERR_AMBIGUOUS_TARGET", f"Nickname {raw_target!r} matches multiple peers")
            node = matches[0]
        else:
            node = None

        if node is not None and (
            node.nickname.strip().casefold() == "legacy-phone" or node.device_id.strip().casefold() == "legacy-phone"
        ):
            raise FleetRouterError("ERR_FORBIDDEN_LEGACY_ALIAS", "Never target 'legacy-phone'; use 'phone' or explicit device_id")
        if node is None or node.online is not True:
            raise FleetRouterError("ERR_TARGET_UNAVAILABLE", f"Target {raw_target!r} unavailable in active fleet")

        raw_cmd = req.get("cmd")
        if not isinstance(raw_cmd, str) or not raw_cmd.strip():
            raise FleetRouterError("ERR_INVALID_CMD", "Command must be a non-empty string")
        cmd = raw_cmd.strip()
        if node.form_factor != "desktop" and cmd.casefold().startswith(DESKTOP_ONLY_CMD_PREFIXES):
            raise FleetRouterError("ERR_DESKTOP_CMD_ON_MOBILE", f"Command {cmd!r} forbidden on {node.form_factor} peer")

        routed_plan.append({
            "target_device_id": node.device_id,
            "target_nickname": node.nickname,
            "legacy_slot": "desktop" if node.form_factor == "desktop" else "mobile",
            "cmd": cmd,
            "queue_subpath": f"queue/{node.device_id}",
        })
    return routed_plan
