#!/usr/bin/env python3
"""5-lens committed Advisory Council CLI (`tool.py perspectives`, #710)."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import Any
from runtime.user_paths import config_dir, home_dir
VALID_POSITIONS = frozenset({"yes", "no", "yes-with-conditions"})
FORBIDDEN_HEDGES = ("it depends", "maybe", "undecided")
DEFAULT_ADVISORS: tuple[dict[str, Any], ...] = (
    {"name": "Operator", "lens": "execution/breakage", "focus": "operational blast radius, rollback path, and failure recovery"},
    {"name": "Skeptic", "lens": "downside/cost of wrong", "focus": "hidden assumptions, reversibility, and failure cost"},
    {"name": "Visionary", "lens": "2-3 yr unlock", "focus": "compounding architectural leverage and long-term optionality"},
    {"name": "Customer Advocate", "lens": "real user value", "focus": "end-user workflow clarity, cognitive load, and time saved"},
    {"name": "Finance Mind", "lens": "cost/ROI/margin", "focus": "maintenance drag, compute/license cost, and payback horizon"},
)
SPECIALIST_SEATS: dict[str, dict[str, Any]] = {
    "architect": {
        "name": "Technical Architect",
        "lens": "architecture/boundaries",
        "focus": "system coupling, API contracts, failure domains, and reversibility",
    },
    "security": {
        "name": "Security & Privacy Lead",
        "lens": "security/privacy",
        "focus": "trust boundaries, least privilege, secret hygiene, and abuse paths",
    },
    "qa": {
        "name": "Principal QA / SDET",
        "lens": "testability/regression",
        "focus": "acceptance criteria coverage, failure modes, and flaky-gate isolation",
    },
    "legal": {
        "name": "Legal & Licensing Counsel",
        "lens": "compliance/licensing",
        "focus": "license compatibility, provenance, and regulatory/contractual exposure",
    },
    "gtm": {
        "name": "Go-To-Market Lead",
        "lens": "positioning/adoption",
        "focus": "user narrative, onboarding friction, and rollout packaging",
    },
}
def _load_panel_config(project: Path, explicit: Path | None = None) -> dict[str, Any]:
    candidates = [explicit] if explicit is not None else [
        config_dir() / "advisory-panel.json",
        project / ".chaos-engine-user" / "advisory-panel.json",
        home_dir() / ".chaos-engine-user" / "advisory-panel.json",
    ]
    for path in candidates:
        if path and path.is_file():
            doc = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                return doc
    return {}
def _resolve_advisors(
    config: dict[str, Any],
    seats: list[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    by_name = {a["name"]: dict(a) for a in DEFAULT_ADVISORS}
    for raw_seat in seats or ():
        key = str(raw_seat).strip().casefold()
        if not key:
            continue
        if key not in SPECIALIST_SEATS:
            raise ValueError(f"unknown specialist seat {raw_seat!r}; valid seats: {sorted(SPECIALIST_SEATS)}")
        spec = dict(SPECIALIST_SEATS[key])
        spec["seat"] = key
        by_name[spec["name"]] = spec
    for custom in config.get("advisors", []):
        if isinstance(custom, dict) and custom.get("name"):
            name = str(custom["name"])
            merged = by_name.get(name, {"name": name, "lens": str(custom.get("lens") or "custom"), "focus": str(custom.get("focus") or "domain lens")})
            merged.update(custom)
            by_name[name] = merged
    return list(by_name.values())
def _domain_primary_seats(decision: str, context: str, advisors: list[dict[str, Any]]) -> list[str]:
    low = f"{decision} {context}".casefold()
    primary: list[str] = []
    checks = (
        ("Technical Architect", ("architecture", "api", "schema", "migration", "refactor", "scale")),
        ("Security & Privacy Lead", ("auth", "token", "secret", "privacy", "security", "permission")),
        ("Principal QA / SDET", ("test", "ci", "flaky", "regression", "coverage", "gate")),
        ("Legal & Licensing Counsel", ("license", "legal", "gdpr", "compliance", "terms")),
        ("Go-To-Market Lead", ("launch", "pricing", "gtm", "landing", "onboarding")),
        ("Operator", ("deploy", "rollback", "infra", "ci", "incident")),
        ("Finance Mind", ("cost", "budget", "paid", "roi", "margin")),
        ("Customer Advocate", ("ux", "user", "cli", "onboarding", "doc")),
    )
    active_names = {str(a["name"]) for a in advisors}
    for seat_name, keywords in checks:
        if seat_name in active_names and any(kw in low for kw in keywords):
            primary.append(seat_name)
    if not primary:
        primary = [str(a["name"]) for a in advisors[:2]]
    return primary
def _normalize_position(raw: str) -> str:
    cleaned = raw.strip().casefold()
    if any(h in cleaned for h in FORBIDDEN_HEDGES) or cleaned not in VALID_POSITIONS:
        raise ValueError(f"invalid advisor position {raw!r}; must be one of {sorted(VALID_POSITIONS)} (never 'it depends')")
    return cleaned
def evaluate_perspectives(
    decision: str,
    *,
    context: str = "",
    project: Path | None = None,
    config_path: Path | None = None,
    trivial: bool = False,
    positions: dict[str, str] | None = None,
    seats: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Evaluate a decision across the 5 committed advisory lenses plus optional specialist seats."""
    if not decision.strip():
        raise ValueError("decision text is required")
    proj = Path(project) if project is not None else Path.cwd()
    cfg = _load_panel_config(proj, config_path)
    if trivial and cfg.get("short_circuit_trivial", True):
        return {
            "short_circuited": True,
            "decision": decision.strip(),
            "vote": "1 for, 0 against, 0 conditional",
            "consensus": "yes",
            "key_condition": "none (trivial reversible change; keep changes testable)",
            "positions": [],
            "domain_primary_seats": [],
            "fault_line": None,
            "fault_lines": [],
            "blind_spot_check": None,
            "unanimous_blind_spot": None,
        }
    advisors = _resolve_advisors(cfg, seats=seats)
    domain_primary = _domain_primary_seats(decision, context, advisors)
    low_ctx = f"{decision} {context}".casefold()
    high_risk = any(tok in low_ctx for tok in ("delete", "rewrite", "migrate", "billing", "auth", "schema", "public", "force"))
    cost_heavy = any(tok in low_ctx for tok in ("gpu", "cloud", "vendor", "hire", "paid", "license"))
    resolved: list[dict[str, Any]] = []
    overrides = {k.casefold(): v for k, v in (positions or {}).items()}
    for adv in advisors:
        name = str(adv["name"])
        override = overrides.get(name.casefold()) or adv.get("position")
        if override is not None:
            pos = _normalize_position(str(override))
        elif name == "Skeptic":
            pos = "yes-with-conditions" if high_risk or cost_heavy else "yes"
        elif name == "Finance Mind":
            pos = "yes-with-conditions" if cost_heavy else "yes"
        elif name == "Operator":
            pos = "yes-with-conditions" if high_risk else "yes"
        else:
            pos = "yes"
        cond = str(adv.get("condition") or (f"require rollback/verification gate before cutover" if pos == "yes-with-conditions" else ""))
        resolved.append({
            "advisor": name,
            "lens": adv["lens"],
            "position": pos,
            "rationale": f"Evaluated '{decision.strip()[:80]}' through {adv['focus']}.",
            "condition": cond,
        })
    yes_n = sum(1 for r in resolved if r["position"] == "yes")
    no_n = sum(1 for r in resolved if r["position"] == "no")
    cond_n = sum(1 for r in resolved if r["position"] == "yes-with-conditions")
    if no_n > yes_n + cond_n:
        consensus = "no"
    elif no_n > 0 or cond_n > 0:
        consensus = "yes-with-conditions"
    else:
        consensus = "yes"
    conditions = [r["condition"] for r in resolved if r["condition"]]
    key_cond = conditions[0] if conditions else "Preserve existing tests and rollback path."
    fault_lines: list[str] = []
    distinct_pos = {r["position"] for r in resolved}
    if len(distinct_pos) > 1:
        yes_names = [r["advisor"] for r in resolved if r["position"] == "yes"]
        other_names = [r["advisor"] for r in resolved if r["position"] != "yes"]
        if yes_names and other_names:
            fault_lines.append(f"{', '.join(yes_names)} push velocity/unlock vs {', '.join(other_names)} gating risk/cost")
    blind_spot = (
        "Unanimous agreement detected — explicitly verify inverse failure mode and customer friction before shipping."
        if len(distinct_pos) == 1
        else None
    )
    return {
        "short_circuited": False,
        "decision": decision.strip(),
        "vote": f"{yes_n} for, {no_n} against, {cond_n} conditional",
        "consensus": consensus,
        "key_condition": key_cond,
        "positions": resolved,
        "domain_primary_seats": domain_primary,
        "fault_line": fault_lines[0] if fault_lines else None,
        "fault_lines": fault_lines,
        "blind_spot_check": blind_spot,
        "unanimous_blind_spot": blind_spot,
    }
def render_markdown(panel: dict[str, Any]) -> str:
    lines = [
        "## Executive Summary",
        f"Vote: {panel['vote']}",
        f"Consensus: {panel['consensus']}",
        f"Key condition: {panel['key_condition']}",
    ]
    if panel["short_circuited"]:
        lines.append("\nShort-circuited: trivial reversible decision.")
        return "\n".join(lines) + "\n"
    lines.extend(["", "## Advisor Positions"])
    for row in panel["positions"]:
        cond = f" (condition: {row['condition']})" if row["condition"] else ""
        lines.append(f"- **{row['advisor']}** [{row['lens']}]: `{row['position']}` — {row['rationale']}{cond}")
    if panel["fault_lines"]:
        lines.extend(["", "## Cross-Advisor Fault Lines", *[f"- {fl}" for fl in panel["fault_lines"]]])
    if panel["unanimous_blind_spot"]:
        lines.extend(["", f"## Blind Spot Check\n- {panel['unanimous_blind_spot']}"])
    return "\n".join(lines) + "\n"
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tool.py perspectives", description=__doc__)
    p.add_argument("--decision", required=True)
    p.add_argument("--context", default="")
    p.add_argument("--config", type=Path, default=None)
    p.add_argument("--trivial", action="store_true")
    p.add_argument("--seats", default="", help="Comma-separated specialist seats: architect,security,qa,legal,gtm")
    p.add_argument("--position", action="append", default=[], help="Advisor=yes|no|yes-with-conditions")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    pos_map: dict[str, str] = {}
    for item in a.position:
        if "=" not in item:
            print(f"invalid --position {item!r}, expected Advisor=stance", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        pos_map[k.strip()] = v.strip()
    seat_list = [s.strip() for s in a.seats.split(",") if s.strip()]
    try:
        res = evaluate_perspectives(
            a.decision,
            context=a.context,
            config_path=a.config,
            trivial=a.trivial,
            positions=pos_map,
            seats=seat_list,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2) if a.json else render_markdown(res), end="")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
