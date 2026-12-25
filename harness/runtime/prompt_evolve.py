#!/usr/bin/env python3
"""
Score prompt and skill candidates on the harness eval suite (#6518; GEPA 2507.19457).
A candidate is accepted only when a suite report shows this regression task at
pass@k 1.0 and the suite itself passed. Accepted text stays under
.chaos-engine-state and does not edit shipped skills.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
SCHEMA_VERSION = 1
OP_PRIORITY = ("DELETE", "REWRITE", "MOVE_TO_REFERENCE", "ADD")
MAX_OPS = 4
REJECTED_RELATIVE = Path(".chaos-engine-state") / "prompt-evolution" / "rejected-edits.jsonl"
EPOCH_SUMMARY_RELATIVE = Path(".chaos-engine-state") / "prompt-evolution" / "epoch-slow-summary.json"
INDEX_RELATIVE = Path(".chaos-engine-state") / "prompt-evolution" / "index.json"
EVAL_TASK_ID = "reg-prompt-evolution-6518"
EVAL_MODULE = "tests.scripts.test_chaos_engine_prompt_evolution_6518"
KINDS = ("prompt", "skill")
MAX_TEXT = 240
PRIVATE = (
    re.compile(
        r"(?i)(?:gh[oprsu]_|github_pat_|sk-|api[_-]?key|password|secret|token)"
        r"[A-Za-z0-9_:=./+\-]{8,}"
    ),
    re.compile(r"(?i)(?:[A-Z]:\\|/(?:home|users|root|private|opt)/)"),
    re.compile(r"(?i)https?://"),
    re.compile(r"`"),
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
def index_path(project: Path | None = None) -> Path:
    return project_root(project) / INDEX_RELATIVE
def _empty() -> dict[str, Any]:
    return {"schemaVersion": SCHEMA_VERSION, "candidates": []}
def load_index(project: Path | None = None) -> dict[str, Any]:
    path = index_path(project)
    if not path.is_file():
        return _empty()
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("prompt evolution index schema is unsupported")
    document.setdefault("candidates", [])
    return document
def _save(document: dict[str, Any], project: Path | None) -> None:
    path = index_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
def _check_text(value: str, *, label: str, limit: int) -> str:
    text = " ".join(value.split())
    if not text or len(text) > limit:
        raise ValueError(f"{label} must be 1-{limit} characters")
    for pattern in PRIVATE:
        if pattern.search(text):
            raise ValueError(f"{label} contains private text")
    return text
def manifest_lists_task(manifest: Path | None = None) -> bool:
    if manifest is None:
        from runtime.repo_layout import harness_suite_manifest
        found = harness_suite_manifest(Path(__file__))
        manifest = found if found.is_file() else None
    if manifest is None or not Path(manifest).is_file():
        return False
    document = json.loads(Path(manifest).read_text(encoding="utf-8"))
    tasks = document.get("tasks") if isinstance(document, dict) else None
    if not isinstance(tasks, list):
        return False
    return any(
        isinstance(task, dict)
        and task.get("id") == EVAL_TASK_ID
        and task.get("module") == EVAL_MODULE
        and task.get("set") == "regression"
        for task in tasks
    )
def propose(
    kind: str,
    name: str,
    text: str,
    *,
    project: Path | None = None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError("candidate kind must be prompt or skill")
    label = _check_text(name, label="name", limit=64)
    body = _check_text(text, label="text", limit=MAX_TEXT)
    item = {
        "id": hashlib.sha256(f"{kind}\n{label}\n{body}".encode()).hexdigest()[:16],
        "kind": kind,
        "name": label,
        "text": body,
        "accepted": False,
        "score": None,
    }
    document = load_index(project)
    rows = document["candidates"]
    if not isinstance(rows, list):
        raise ValueError("prompt evolution index is invalid")
    kept = [row for row in rows if isinstance(row, dict) and row.get("id") != item["id"]]
    kept.append(item)
    document["candidates"] = kept[-64:]
    _save(document, project)
    return item
def _find(document: dict[str, Any], candidate_id: str) -> dict[str, Any]:
    for row in document["candidates"]:
        if isinstance(row, dict) and row.get("id") == candidate_id:
            return row
    raise ValueError("candidate id is unknown")
def score_candidate(
    candidate_id: str,
    report_path: Path,
    *,
    project: Path | None = None,
    eval_manifest: Path | None = None,
) -> dict[str, Any]:
    """Attach the suite score. Refuses unless this task passed inside a passing suite."""
    if not manifest_lists_task(eval_manifest):
        raise ValueError("prompt evolution stays behind the harness eval suite")
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError("suite report is invalid")
    results = report.get("results")
    if not isinstance(results, list) or report.get("passed") is not True:
        raise ValueError("suite report did not pass")
    try:
        suite_score = float(report.get("pass_at_k"))
        required = float(report.get("threshold_pass_at_k", 1.0))
    except (TypeError, ValueError) as exc:
        raise ValueError("suite report pass_at_k is missing") from exc
    if suite_score < required:
        raise ValueError("suite report pass_at_k is below the threshold")
    matched = next(
        (
            row
            for row in results
            if isinstance(row, dict)
            and row.get("id") == EVAL_TASK_ID
            and row.get("module") == EVAL_MODULE
            and row.get("passed") is True
            and float(row.get("pass_at_k", 0)) >= required
        ),
        None,
    )
    if matched is None:
        raise ValueError("suite report did not pass the prompt-evolution task")
    document = load_index(project)
    chosen = _find(document, candidate_id)
    chosen["score"] = {
        "pass_at_k": suite_score,
        "task_pass_at_k": float(matched["pass_at_k"]),
        "passed": True,
    }
    chosen["accepted"] = False
    _save(document, project)
    return chosen
def accept_candidate(
    candidate_id: str,
    *,
    project: Path | None = None,
    eval_manifest: Path | None = None,
) -> Path:
    if not manifest_lists_task(eval_manifest):
        raise ValueError("prompt evolution stays behind the harness eval suite")
    document = load_index(project)
    chosen = _find(document, candidate_id)
    score = chosen.get("score")
    if not isinstance(score, dict) or score.get("passed") is not True:
        raise ValueError("candidate has no passing suite score")
    destination = index_path(project).parent / "accepted" / f"{candidate_id}.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        "\n".join(
            [
                "---",
                f"name: {chosen['name']}",
                f"kind: {chosen['kind']}",
                "scored_by: harness-eval-suite",
                "---",
                "",
                chosen["text"],
                "",
            ]
        ),
        encoding="utf-8",
    )
    chosen["accepted"] = True
    _save(document, project)
    return destination
def _atomic_write_0600(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path
def record_rejected_edit(entry: dict[str, Any], *, project: Path | None = None) -> Path:
    """Append rejected edit metadata externally (+0 B inside SKILL.md) with O_APPEND."""
    path = project_root(project) / REJECTED_RELATIVE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return path
def save_epoch_slow_summary(summary_data: dict[str, Any], *, project: Path | None = None) -> Path:
    """Persist slow-update epoch summary atomically; preserves prior file on error."""
    if not isinstance(summary_data, dict):
        raise ValueError("summary_data must be a dict")
    path = project_root(project) / EPOCH_SUMMARY_RELATIVE
    return _atomic_write_0600(path, json.dumps(summary_data, indent=2, sort_keys=True) + "\n")
def validate_balanced_minibatch(receipts: list[dict[str, Any]]) -> bool:
    """Require >= 1 passing and >= 1 failing receipt (SkillLens balanced pool)."""
    passed = any(r.get("passed") is True for r in receipts)
    failed = any(r.get("passed") is False for r in receipts)
    return passed and failed
def order_edit_budget(edits: list[dict[str, Any]], *, max_ops: int = MAX_OPS, near_cap: bool = False) -> list[dict[str, Any]]:
    """Enforce DELETE -> REWRITE -> MOVE_TO_REFERENCE -> ADD priority and LR cap."""
    rank = {k: i for i, k in enumerate(OP_PRIORITY)}
    ordered = sorted(edits, key=lambda e: rank.get(str(e.get("op_kind", "ADD")).upper(), 99))[:max(0, int(max_ops))]
    if near_cap and sum(int(e.get("byte_delta", 0)) for e in ordered) > 0:
        raise ValueError("net_byte_delta must be <= 0 when skill is near L2 budget")
    return ordered
def evaluate_no_regression(baseline: dict[str, bool], candidate: dict[str, bool]) -> dict[str, Any]:
    """Strict per-task gate_no_regression=True plus >= 1 improved fixture."""
    regressed = sorted(t for t, ok in baseline.items() if ok and not candidate.get(t, False))
    improved = sorted(t for t, ok in candidate.items() if ok and not baseline.get(t, False))
    return {"ok": (not regressed) and bool(improved), "regressed": regressed, "improved": improved}
def loo_prune_edits(edits: list[dict[str, Any]], evaluator: Callable[[list[dict[str, Any]]], float]) -> list[dict[str, Any]]:
    """Leave-One-Out ablation: drop zero-lift edits when len(edits) >= 2."""
    kept = list(edits)
    if len(kept) < 2:
        return kept
    full_score = float(evaluator(kept))
    idx = 0
    while idx < len(kept) and len(kept) >= 2:
        trial = kept[:idx] + kept[idx + 1:]
        if float(evaluator(trial)) >= full_score:
            kept = trial
        else:
            idx += 1
    return kept
def autosaddler_diff_matrix(baseline: dict[str, bool], candidate: dict[str, bool], tier0_ids: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """4-way contrastive regression matrix (fixed, regressed, still_failing, still_passing)."""
    keys = sorted(set(baseline) | set(candidate))
    fixed = [k for k in keys if not baseline.get(k, False) and candidate.get(k, False)]
    regressed = [k for k in keys if baseline.get(k, False) and not candidate.get(k, False)]
    still_failing = [k for k in keys if not baseline.get(k, False) and not candidate.get(k, False)]
    still_passing = [k for k in keys if baseline.get(k, False) and candidate.get(k, False)]
    t0_reg = [k for k in regressed if k in tier0_ids]
    return {"fixed": fixed, "regressed": regressed, "still_failing": still_failing, "still_passing": still_passing, "tier0_regressed": t0_reg, "ok": (not t0_reg) and (len(fixed) > len(regressed))}
def evaluate_hda_3way(baseline: dict[str, dict[str, float]], candidate: dict[str, dict[str, float]]) -> dict[str, Any]:
    """HDA 3-way compute-matched holdout gate defeating overfitting and compute inflation."""
    import math as _m
    for sp in ("search", "selection", "holdout"):
        if sp not in baseline or sp not in candidate:
            return {"ok": False, "reason": f"missing_split:{sp}"}
        for grp in (baseline[sp], candidate[sp]):
            pr, mt = float(grp.get("pass_rate", float("nan"))), float(grp.get("mean_tokens", float("nan")))
            if not (_m.isfinite(pr) and _m.isfinite(mt)) or not (0.0 <= pr <= 1.0) or mt < 0.0:
                return {"ok": False, "reason": f"invalid_metric:{sp}"}
    bp, bt = float(baseline["holdout"]["pass_rate"]), max(float(baseline["holdout"]["mean_tokens"]), 1.0)
    cp, ct = float(candidate["holdout"]["pass_rate"]), float(candidate["holdout"]["mean_tokens"])
    uplift = cp - bp
    ratio = ct / bt
    if uplift <= 0.0:
        return {"ok": False, "reason": "no_holdout_uplift", "uplift": uplift, "token_ratio": ratio}
    if ratio > 1.05:
        extra_tens = (ratio - 1.0) / 0.10
        if uplift < 0.05 * extra_tens:
            return {"ok": False, "reason": "compute_inflated_candidate", "uplift": uplift, "token_ratio": ratio}
    return {"ok": True, "reason": "ok", "uplift": uplift, "token_ratio": ratio}
def summary(project: Path | None = None) -> dict[str, Any]:
    document = load_index(project)
    rows = [row for row in document.get("candidates") or [] if isinstance(row, dict)]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "prompt-evolution-summary",
        "candidateCount": len(rows),
        "acceptedCount": sum(1 for row in rows if row.get("accepted") is True),
        "evalGateOpen": manifest_lists_task(),
        "status": "healthy" if rows else "absent",
    }
def load_adaptive_portfolio():
    """Lazy accessor for runtime.adaptive_portfolio evaluator primitives."""
    try:
        from . import adaptive_portfolio
    except ImportError:
        from runtime import adaptive_portfolio
    return adaptive_portfolio
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("propose")
    add.add_argument("--kind", required=True, choices=KINDS)
    add.add_argument("--name", required=True)
    add.add_argument("--text", required=True)
    add.add_argument("--project", type=Path, default=None)
    grade = sub.add_parser("score")
    grade.add_argument("--id", required=True)
    grade.add_argument("--report", type=Path, required=True)
    grade.add_argument("--project", type=Path, default=None)
    grade.add_argument("--eval-manifest", type=Path, default=None)
    keep = sub.add_parser("accept")
    keep.add_argument("--id", required=True)
    keep.add_argument("--project", type=Path, default=None)
    keep.add_argument("--eval-manifest", type=Path, default=None)
    report = sub.add_parser("summary")
    report.add_argument("--project", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.command == "propose":
        print(
            json.dumps(
                propose(args.kind, args.name, args.text, project=args.project),
                sort_keys=True,
            )
        )
        return 0
    if args.command == "score":
        print(
            json.dumps(
                score_candidate(
                    args.id,
                    args.report,
                    project=args.project,
                    eval_manifest=args.eval_manifest,
                ),
                sort_keys=True,
            )
        )
        return 0
    if args.command == "accept":
        print(
            json.dumps(
                {
                    "path": str(
                        accept_candidate(
                            args.id, project=args.project, eval_manifest=args.eval_manifest
                        )
                    )
                },
                sort_keys=True,
            )
        )
        return 0
    print(json.dumps(summary(args.project), sort_keys=True))
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
