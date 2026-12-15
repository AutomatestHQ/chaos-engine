#!/usr/bin/env python3
"""Portable deep-research run scaffold & learning-syllabus Scout fan-out."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TRACK_BUDGET = 10
HARD_CAP_TRACKS = 6


def init(query: str, out: Path, breadth: int = 4, slow: bool = False) -> dict[str, object]:
    if breadth < 2 or breadth > HARD_CAP_TRACKS:
        breadth = 4
    if slow and breadth > 3:
        breadth = 3
    out.mkdir(parents=True, exist_ok=True)
    plan = {
        "query": query,
        "budget": TRACK_BUDGET,
        "breadth": breadth,
        "slow": slow,
    }
    run = {
        "schemaVersion": 1,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "breadth": breadth,
        "budget": TRACK_BUDGET,
        "slow": slow,
        "plan": plan,
        "phases": ["plan", "research", "verify", "report"],
        "next": "isolated subagents per references/deep-research.md; do not use a host TUI as owner",
    }
    (out / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    (out / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    answer = (
        f"This run has not verified an answer for: {query}.\n"
        "The verify phase is still required before any claim is treated as confirmed.\n"
    )
    (out / "report.md").write_text(answer + "\n## Unresolved\n", encoding="utf-8")
    return run


def from_syllabus(syllabus_path: Path, out: Path, *, breadth: int = 4, slow: bool = False) -> dict[str, Any]:
    """Materialize isolated Scout run packets from a ce-learning-syllabus/v1 JSON manifest."""
    doc = json.loads(Path(syllabus_path).read_text(encoding="utf-8"))
    cap = min(3 if slow else max(1, min(breadth, HARD_CAP_TRACKS)), HARD_CAP_TRACKS)
    all_tracks: list[dict[str, Any]] = []
    for dom in doc.get("domains") or []:
        for tr in dom.get("tracks") or []:
            if isinstance(tr, dict) and tr.get("status") in {None, "pending", "dispatched"}:
                all_tracks.append(tr)

    selected = all_tracks[:cap]
    dispatched: list[dict[str, str]] = []
    out.mkdir(parents=True, exist_ok=True)
    for tr in selected:
        tid = str(tr["track_id"])
        tdir = out / tid
        queries = [str(q) for q in (tr.get("queries") or [])]
        primary_q = queries[0] if queries else str(tr.get("topic") or tid)
        run = init(primary_q, tdir, breadth=min(max(2, len(queries)), HARD_CAP_TRACKS), slow=slow)
        run["track_id"] = tid
        run["taintIsolation"] = "scout-web-only"
        run["subagent_type"] = "chaos-engine-scout"
        run["queries"] = queries
        run["pin_destination"] = tr.get("pin_destination", "")
        run["kb_targets"] = tr.get("kb_targets", [])
        (tdir / "run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
        brief = tr.get("brief") or {}
        prompt_lines = [
            f"# Deep Research Scout Brief — `{tid}`",
            "",
            f"- **JTBD:** {brief.get('jtbd', primary_q)}",
            f"- **Bounded Context / Domain:** `{tr.get('bounded_context', '')}` / `{tr.get('domain_id', '')}`",
            f"- **Outcome:** {brief.get('outcome', '')}",
            f"- **Target Sources:** {', '.join(brief.get('sources') or [])}",
            f"- **Track Step Budget:** `{TRACK_BUDGET}` tool calls (`plan -> research -> verify -> report`)",
            "",
            "## Orthogonal Research Queries",
            "",
            *[f"{i}. {q}" for i, q in enumerate(queries, start=1)],
            "",
            "## Knowledge & DSL Gaps to Resolve",
            "",
            *[f"- {g}" for g in (tr.get("knowledge_gaps") or [])],
            "",
            "## Taint-Firewall & Verification Constraints",
            "",
            "- **Subagent Profile:** `chaos-engine-scout` (web-only allowlist; set `GROK_WEB_FETCH=1` when URL fetch is needed).",
            *[f"- {c}" for c in (brief.get("constraints") or [])],
            f"- Deliver verified report for `python3 .chaos-engine/tool.py kb ingest-scout --track {tid} --url <PRIMARY_URL> --report-file <REPORT_MD>`.",
            "",
        ]
        (tdir / "scout-prompt.md").write_text("\n".join(prompt_lines), encoding="utf-8")
        dispatched.append({
            "track_id": tid,
            "run_dir": tdir.as_posix(),
            "scout_prompt": (tdir / "scout-prompt.md").as_posix(),
            "pin_destination": str(tr.get("pin_destination") or ""),
        })

    manifest = {
        "schemaVersion": 1,
        "syllabus": Path(syllabus_path).as_posix(),
        "out_dir": out.as_posix(),
        "breadth_cap": cap,
        "total_pending_tracks": len(all_tracks),
        "seeded_tracks": dispatched,
    }
    (out / "scout-batch.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deep_research.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    init_p = sub.add_parser("init")
    init_p.add_argument("--query", required=True)
    init_p.add_argument("--out", type=Path, required=True)
    init_p.add_argument("--breadth", type=int, default=4)
    init_p.add_argument("--slow", action="store_true")

    syl_p = sub.add_parser("from-syllabus")
    syl_p.add_argument("--syllabus", type=Path, required=True)
    syl_p.add_argument("--out", type=Path, required=True)
    syl_p.add_argument("--breadth", type=int, default=4)
    syl_p.add_argument("--slow", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "init":
        run = init(args.query, args.out, args.breadth, slow=args.slow)
        print(json.dumps({"run_dir": str(args.out), **run}))
        return 0
    if args.cmd == "from-syllabus":
        res = from_syllabus(args.syllabus, args.out, breadth=args.breadth, slow=args.slow)
        print(json.dumps(res, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
