#!/usr/bin/env python3
"""Periodic meta-optimize over shared CE logs (#5664 / Top 10 #9).

Offline/script aggregation of significance marks + learning queue metrics +
skill_compress_audit proposals into a bounded review summary / issue candidates.

NOT continuous Task Observer. NOT always-on SessionStart scan.
Operator cadence: run periodically (e.g. weekly) or after a Learning Session
burst — never from SessionStart / every-turn hooks.
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import time
from pathlib import Path
from typing import Any
import sys
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
SCHEMA_VERSION = 1
MAX_ISSUE_CANDIDATES = 8
MAX_NOTE_CHARS = 160
SUMMARY_RELATIVE = Path(".chaos-engine-state") / "meta-optimize" / "last-review.json"
CADENCE = (
    "periodic-offline",
    "operator weekly or post Learning Session burst",
    "never SessionStart",
    "never Task Observer / always-on",
)
def project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (
            (candidate / ".chaos-engine").is_dir()
            or (candidate / "harness" / "tool.py").is_file()
            or (candidate / "installer" / "install.py").is_file()
        ):
            return candidate
    return here
def _load_sibling(name: str, attribute: str | None = None):
    path = Path(__file__).resolve().parent / name
    module = _ce_load_module(f"ce_meta_{name}", path)
    if attribute is None:
        return module
    return getattr(module, attribute)
def _clip(text: str, limit: int = MAX_NOTE_CHARS) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)] + "…"
def _significance_slice(project: Path) -> dict[str, Any]:
    significance = _load_sibling("significance.py")
    marks = significance.list_marks(project)
    kinds: dict[str, int] = {}
    samples: list[dict[str, Any]] = []
    for mark in marks:
        if not isinstance(mark, dict):
            continue
        kind = str(mark.get("kind") or "unknown")
        kinds[kind] = kinds.get(kind, 0) + 1
        if len(samples) < 5:
            samples.append(
                {
                    "kind": kind,
                    "note": _clip(str(mark.get("note") or "")),
                    "source": mark.get("source"),
                }
            )
    return {
        "count": len(marks),
        "kinds": dict(sorted(kinds.items())),
        "samples": samples,
        "drained": False,
        "policy": "list-only; Learning Session owns drain",
    }
def _learning_slice(project: Path) -> dict[str, Any]:
    learning = _load_sibling("learning.py")
    metrics = learning.learning_metrics(project=project)
    return {
        "queued": metrics.get("queued"),
        "submitted": metrics.get("submitted"),
        "submittedRate": metrics.get("submittedRate"),
        "estimatedTokens": metrics.get("estimatedTokens"),
        "learningSessions": metrics.get("learningSessions"),
        "sessionStartBytesLast": metrics.get("sessionStartBytesLast"),
        "denials": metrics.get("denials"),
        "status": metrics.get("status"),
    }
def _compress_slice(project: Path) -> dict[str, Any]:
    compress = _load_sibling("skill_compress_audit.py")
    report = compress.audit_tree(project, include_diff=False)
    proposals: list[dict[str, Any]] = []
    for skill in report.get("skills") or []:
        if not isinstance(skill, dict) or not skill.get("proposals"):
            continue
        proposals.append(
            {
                "skill": skill.get("name"),
                "proposalCount": len(skill.get("proposals") or []),
                "overBudget": bool((skill.get("score") or {}).get("overBudget")),
                "score": skill.get("score"),
            }
        )
        if len(proposals) >= MAX_ISSUE_CANDIDATES:
            break
    return {
        "skillCount": report.get("skillCount"),
        "overBudgetCount": report.get("overBudgetCount"),
        "withProposals": report.get("withProposals"),
        "proposals": proposals,
        "mutate": False,
        "applyGate": report.get("applyGate"),
    }
def _env_blockers_slice(project: Path) -> dict[str, Any]:
    path = project / ".chaos-engine-state" / "env-blockers.jsonl"
    if not path.is_file():
        return {"count": 0, "byKey": {}}
    by_key: dict[str, int] = {}
    total = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            key = f"{row.get('kind', 'unknown')}:{row.get('tool_name', 'unknown')}"
            by_key[key] = by_key.get(key, 0) + 1
            total += 1
    return {"count": total, "byKey": dict(sorted(by_key.items(), key=lambda kv: (-kv[1], kv[0])))}
def _issue_candidates(
    significance: dict[str, Any],
    learning: dict[str, Any],
    compress: dict[str, Any],
    env_blockers: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    # Surface recurring infrastructure/env faults ahead of prompt-edit candidates (#1019 Slice 2).
    for key, count in ((env_blockers or {}).get("byKey") or {}).items():
        if len(candidates) >= MAX_ISSUE_CANDIDATES:
            break
        kind, _, tool = key.partition(":")
        candidates.append(
            {
                "track": "infra",
                "source": "env-blockers",
                "title": _clip(f"[CE] Env blocker: {kind} ({tool})", 72),
                "bodyStub": _clip(f"count={count} kind={kind} tool={tool}. Fix plumbing before prompt edits."),
                "proposeOnly": True,
            }
        )
    for sample in significance.get("samples") or []:
        if len(candidates) >= MAX_ISSUE_CANDIDATES:
            break
        candidates.append(
            {
                "track": "harness",
                "source": "significance",
                "title": _clip(f"[CE] Significance: {sample.get('kind')}", 72),
                "bodyStub": _clip(
                    f"From periodic meta-optimize. kind={sample.get('kind')}; "
                    f"note={sample.get('note')}. Propose-only — no auto-mutate."
                ),
                "proposeOnly": True,
            }
        )
    queued = int(learning.get("queued") or 0)
    submitted = int(learning.get("submitted") or 0)
    if queued > submitted and queued - submitted >= 3:
        candidates.append(
            {
                "track": "harness",
                "source": "learning-metrics",
                "title": "[CE] Learning queue backlog review",
                "bodyStub": _clip(
                    f"queued={queued} submitted={submitted} "
                    f"rate={learning.get('submittedRate')}. Review adopt/drop."
                ),
                "proposeOnly": True,
            }
        )
    for item in compress.get("proposals") or []:
        if len(candidates) >= MAX_ISSUE_CANDIDATES:
            break
        candidates.append(
            {
                "track": "harness",
                "source": "skill-compress-audit",
                "title": _clip(f"[CE] Skill compress proposal: {item.get('skill')}", 72),
                "bodyStub": _clip(
                    f"proposals={item.get('proposalCount')} "
                    f"overBudget={item.get('overBudget')}. "
                    "Apply only via opt-in draft-skill-pr gate (#5665 / #8)."
                ),
                "proposeOnly": True,
                "skill": item.get("skill"),
            }
        )
    return candidates[:MAX_ISSUE_CANDIDATES]
def review(project: Path | None = None) -> dict[str, Any]:
    """Aggregate shared logs into a bounded offline review summary."""
    root = project_root(project)
    significance = _significance_slice(root)
    learning = _learning_slice(root)
    compress = _compress_slice(root)
    env_blockers = _env_blockers_slice(root)
    candidates = _issue_candidates(significance, learning, compress, env_blockers=env_blockers)
    yield_mod = _ce_load_module("ce_meta_yield_stats", Path(__file__).resolve().parent / "yield_stats.py", cache=True)
    heur_mod = _ce_load_module("ce_meta_heuristics", Path(__file__).resolve().parent / "heuristics.py", cache=True)
    heur_items = [it for it in (heur_mod.load_index(root).get("items") or []) if isinstance(it, dict)]
    claim_stamped = sum(1 for it in heur_items if "claimHash" in it)
    fresh_confirmed = sum(
        1 for it in heur_items
        if "claimHash" in it and not it.get("revalidationRequired")
        and isinstance(it.get("freshConfirmations"), int) and not isinstance(it.get("freshConfirmations"), bool)
        and it["freshConfirmations"] >= 1
    )
    awaiting_reval = sum(
        1 for it in heur_items
        if "claimHash" in it and (it.get("revalidationRequired") or not (
            isinstance(it.get("freshConfirmations"), int) and not isinstance(it.get("freshConfirmations"), bool)
            and it["freshConfirmations"] >= 1
        ))
    )
    yield_summary = yield_mod.evaluate_yield(0, 0, 0, 0)
    yield_summary["confusionSource"] = "unavailable"
    yield_summary["claimStamped"] = claim_stamped
    yield_summary["freshConfirmed"] = fresh_confirmed
    yield_summary["awaitingRevalidation"] = awaiting_reval
    if isinstance(candidates, list) and candidates:
        candidates = sorted(
            candidates,
            key=lambda c: (
                0 if isinstance(c, dict) and c.get("yieldTier") == "GOOD"
                else (1 if isinstance(c, dict) and c.get("yieldTier") == "OK" else 2)
            ),
        )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "meta-optimize-review",
        "cadence": list(CADENCE),
        "continuous": False,
        "sessionStart": False,
        "taskObserver": False,
        "generatedAt": int(time.time()),
        "project": str(root),
        "significance": significance,
        "learningMetrics": learning,
        "envBlockers": env_blockers,
        "skillCompress": compress,
        "issueCandidates": candidates,
        "issueCandidateCount": len(candidates),
        "yieldSummary": yield_summary,
        "policy": (
            "offline/periodic aggregation; propose issue candidates only; "
            "never Task Observer; never always-on SessionStart; "
            "skill mutations remain S4/#8 opt-in draft PRs"
        ),
        "mutate": False,
        "autoMerge": False,
        "skillLifecycle": _skill_lifecycle(root),
    }


def _skill_lifecycle(root: Path) -> dict[str, Any]:
    import re, subprocess
    from runtime.learning import owner_repo, reject_duplicate, stale_skill_anchors
    citations: dict[str, list[str]] = {}
    skills_dir = root / "harness" / "skills"
    if skills_dir.is_dir():
        for sm in sorted(skills_dir.glob("*/SKILL.md")):
            txt = sm.read_text(encoding="utf-8", errors="ignore")
            refs = sorted(set(re.findall(r"(?:harness/)?runtime/[A-Za-z0-9_./-]+\.py", txt)))
            if refs:
                citations[sm.parent.name] = refs
    proc = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "HEAD~1", "HEAD"], capture_output=True, text=True, timeout=3.0, check=False)
    changed = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()] if proc.returncode == 0 else []
    return {
        "owner": owner_repo("chaos-engine"),
        "duplicateFloor": 0.75,
        "sampleDuplicate": reject_duplicate("review packet findings", "review packet findings"),
        "stale": stale_skill_anchors(changed, citations, []),
        "anchorCount": sum(len(v) for v in citations.values()),
        "project": str(root),
    }
def write_review(document: dict[str, Any], project: Path | None = None) -> Path:
    root = project_root(project)
    path = root / SUMMARY_RELATIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
def cadence_text() -> str:
    return (
        "Operator cadence (periodic, not continuous):\n"
        "  1. After a delivery / Learning Session burst, or weekly,\n"
        "  2. Run: python3 .chaos-engine/runtime/meta_optimize.py review\n"
        "  3. Triage issueCandidates → gh issue create (human),\n"
        "  4. Skill compress proposals → draft-skill-pr ONLY with opt-in gate.\n"
        "Never wire this into SessionStart or always-on Task Observer.\n"
    )
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        nargs="?",
        default="review",
        choices=("review", "cadence"),
        help="review (default) or print cadence",
    )
    parser.add_argument("--project", type=Path, default=None)
    parser.add_argument(
        "--write",
        action="store_true",
        help=f"persist summary under {SUMMARY_RELATIVE.as_posix()}",
    )
    args = parser.parse_args(argv)
    if args.command == "cadence":
        print(cadence_text(), end="")
        return 0
    document = review(args.project)
    if args.write:
        path = write_review(document, args.project)
        document = dict(document)
        document["writtenTo"] = str(path)
    print(json.dumps(document, indent=2, sort_keys=True))
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
