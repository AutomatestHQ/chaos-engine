#!/usr/bin/env python3
"""
Check a context budget and compact by dropping unmarked segments (#6518).
Chroma Context Rot: a context over the character budget is reported as rot.
Compaction keeps only segments marked keep, must shrink, and must land inside
the budget. The compacted file stays under project state.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
SCHEMA_VERSION = 1
INDEX_RELATIVE = Path(".chaos-engine-state") / "context-rot" / "index.json"
EVAL_TASK_ID = "reg-context-rot-6518"
EVAL_MODULE = "tests.scripts.test_chaos_engine_context_rot_6518"
BUDGET_CHARS = 400
MAX_SEGMENT = 2000
PRIVATE = (
    re.compile(
        r"(?i)(?:gh[oprsu]_|github_pat_|sk-|api[_-]?key|password|passwd|secret|token)"
        r"[A-Za-z0-9_:=./+\-]{8,}"
    ),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*[\"']?[^\s\"']{4,}"),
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
    return {"schemaVersion": SCHEMA_VERSION, "segments": []}
def load_index(project: Path | None = None) -> dict[str, Any]:
    path = index_path(project)
    if not path.is_file():
        return _empty()
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError("context-rot index schema is unsupported")
    document.setdefault("segments", [])
    return document
def _save(document: dict[str, Any], project: Path | None) -> None:
    path = index_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
def _clean(value: str) -> str:
    text = " ".join(value.split())
    if not text or len(text) > MAX_SEGMENT:
        raise ValueError(f"segment must be 1-{MAX_SEGMENT} characters")
    for pattern in PRIVATE:
        if pattern.search(text):
            raise ValueError("segment contains private text")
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
def record_segment(text: str, *, keep: bool = False, project: Path | None = None) -> dict[str, Any]:
    body = _clean(text)
    item = {
        "id": hashlib.sha256(f"{int(keep)}\n{body}".encode()).hexdigest()[:16],
        "text": body,
        "keep": bool(keep),
    }
    document = load_index(project)
    rows = document["segments"]
    if not isinstance(rows, list):
        raise ValueError("context-rot index is invalid")
    kept = [row for row in rows if isinstance(row, dict) and row.get("id") != item["id"]]
    kept.append(item)
    document["segments"] = kept[-32:]
    _save(document, project)
    return item
def _rows(project: Path | None) -> list[dict[str, Any]]:
    document = load_index(project)
    return [row for row in document.get("segments") or [] if isinstance(row, dict)]
def _chars(rows: list[dict[str, Any]]) -> int:
    return sum(len(str(row.get("text") or "")) for row in rows)
def check_budget(project: Path | None = None) -> dict[str, Any]:
    rows = _rows(project)
    chars = _chars(rows)
    over = chars > BUDGET_CHARS
    return {
        "chars": chars,
        "budget": BUDGET_CHARS,
        "status": "over" if over else "within",
        "compactionNeeded": over,
        "evalGateOpen": manifest_lists_task(),
    }
def compact(project: Path | None = None, *, eval_manifest: Path | None = None) -> dict[str, Any]:
    if not manifest_lists_task(eval_manifest):
        raise ValueError("context compaction stays behind the harness eval suite")
    rows = _rows(project)
    before = _chars(rows)
    kept = [row for row in rows if row.get("keep") is True]
    after = _chars(kept)
    if not rows or after >= before:
        raise ValueError("compaction must drop unmarked text")
    if after > BUDGET_CHARS:
        raise ValueError("kept text still exceeds the context budget")
    destination = index_path(project).parent / "compacted.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(str(row["text"]) for row in kept) + "\n", encoding="utf-8")
    document = load_index(project)
    document["segments"] = kept
    _save(document, project)
    return {"path": str(destination), "before": before, "after": after, "budget": BUDGET_CHARS}
HOBBLE_RULES = (
    ("explicit-reasoning-scaffold", "error"),
    ("uncalibrated-effort-booster", "warn"),
    ("mid-loop-verification-ritual", "warn"),
    ("oversized-trigger-prose", "warn"),
)
_REASONING_SCAFFOLD_RE = re.compile(
    r"(?i)(?:<\s*/?\s*(?:brainstorm|thinking)\s*>|\bthink\s+out\s+loud\b|\bwrite\s+out\s+your\s+step-by-step\s+reasoning\b)"
)
_EFFORT_BOOSTER_RE = re.compile(
    r"\b(?:CRITICAL:|IMPORTANT:|YOU MUST ALWAYS|BE EXTRA CAREFUL)\b"
)
_MID_LOOP_RITUAL_RE = re.compile(
    r"(?i)\b(?:double-check\s+your\s+work\s+after\s+every|re-read\s+every\s+file\s+after\s+editing)\b"
)
_WHEN_TO_USE_RE = re.compile(r"(?is)^##+\s*when\s+to\s+use\b.*?(?=^##+\s|\Z)", re.MULTILINE)
_RATIONALE_RE = re.compile(r"(?i)\b(?:because|so\s+that|prevents|when)\b")
_RULE_BLOCK_RE = re.compile(r"(?im)^(?:-\s+|\*\s+)?(?:never|always)\b.*$")
def _strip_markdown_fences(text: str) -> str:
    out: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith(("```", "~~~")):
                fence = stripped[:3]
                continue
            out.append(line)
        elif stripped.startswith(fence) and not stripped[len(fence) :].strip():
            fence = None
    return "\n".join(out)
def audit_prompt_hobbles(paths: list[Path] | tuple[Path, ...], *, strict_ci: bool = False) -> dict[str, Any]:
    """Static pure-stdlib audit for frontier-model prompt hobbles (#1019 Slice 1)."""
    findings: list[dict[str, Any]] = []
    for raw in paths:
        path = Path(raw)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        scannable = _strip_markdown_fences(text)
        name = path.as_posix()
        for match in _REASONING_SCAFFOLD_RE.finditer(scannable):
            findings.append({
                "rule": "explicit-reasoning-scaffold",
                "severity": "error",
                "path": name,
                "detail": match.group(0),
            })
        boosters = _EFFORT_BOOSTER_RE.findall(scannable)
        words = max(len(scannable.split()), 1)
        if len(boosters) > 5 and (len(boosters) * 1000 / words) > 3.0:
            findings.append({
                "rule": "uncalibrated-effort-booster",
                "severity": "warn",
                "path": name,
                "detail": f"{len(boosters)} boosters in {words} words",
            })
        for match in _MID_LOOP_RITUAL_RE.finditer(scannable):
            findings.append({
                "rule": "mid-loop-verification-ritual",
                "severity": "warn",
                "path": name,
                "detail": match.group(0),
            })
        raw_bytes = len(text.encode("utf-8"))
        if path.name == "SKILL.md" and raw_bytes > 15_000:
            findings.append({
                "rule": "oversized-trigger-prose",
                "severity": "warn",
                "path": name,
                "detail": f"SKILL.md {raw_bytes} B > 15000 B",
            })
        when_match = _WHEN_TO_USE_RE.search(scannable)
        if when_match and len(when_match.group(0)) > 4_500 and not (path.parent / "references").is_dir():
            findings.append({
                "rule": "oversized-trigger-prose",
                "severity": "warn",
                "path": name,
                "detail": f"when-to-use {len(when_match.group(0))} chars > 4500 without references/",
            })
        rules_without_rationale = [
            ln.strip() for ln in _RULE_BLOCK_RE.findall(scannable) if not _RATIONALE_RE.search(ln)
        ]
        if strict_ci and len(rules_without_rationale) >= 8:
            findings.append({
                "rule": "oversized-trigger-prose",
                "severity": "warn",
                "path": name,
                "detail": f"{len(rules_without_rationale)} imperative rule line(s) lack rationale",
            })
    errors = [item for item in findings if item["severity"] == "error"]
    warnings = [item for item in findings if item["severity"] == "warn"]
    return {
        "schemaVersion": SCHEMA_VERSION,
        "ok": not errors,
        "errorCount": len(errors),
        "warningCount": len(warnings),
        "findings": findings,
    }
TOK_PER_CHAR_DEFAULT = 0.478
DEFAULT_LOCAL_VRAM_MIB = 4740
DEFAULT_LOCAL_MAX_B = 4.0
LOCAL_ELIGIBLE_SHAPES = frozenset({"extraction", "classification", "ast-classification", "diff-classification", "pairwise-rubric", "single-item-rubric"})
def _require_int(val: Any, name: str, *, min_value: int = 0) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < min_value:
        raise ValueError(f"{name} must be an int >= {min_value}")
    return val
def estimate_tokens(text_or_chars: str | int, *, tok_per_char: float = TOK_PER_CHAR_DEFAULT) -> int:
    chars = len(text_or_chars) if isinstance(text_or_chars, str) else _require_int(text_or_chars, "chars")
    if isinstance(tok_per_char, bool) or not isinstance(tok_per_char, (int, float)) or not math.isfinite(tok_per_char) or tok_per_char <= 0:
        raise ValueError("tok_per_char must be finite > 0 and chars >= 0")
    return math.ceil(chars * tok_per_char)
def preflight_context_budget(
    *, input_text: str = "", input_chars: int | None = None, model_context_window: int = 32_768,
    reserved_output_tokens: int = 16_000, tool_schema_tokens: int = 0, tok_per_char: float = TOK_PER_CHAR_DEFAULT,
    reasoning_enabled: bool = False, reasoning_budget_tokens: int = 0, min_answer_tokens: int = 1024,
) -> dict[str, Any]:
    _require_int(model_context_window, "model_context_window", min_value=1)
    _require_int(reserved_output_tokens, "reserved_output_tokens", min_value=0)
    _require_int(tool_schema_tokens, "tool_schema_tokens", min_value=0)
    _require_int(reasoning_budget_tokens, "reasoning_budget_tokens", min_value=0)
    _require_int(min_answer_tokens, "min_answer_tokens", min_value=0)
    est_in = estimate_tokens(input_text if input_chars is None else input_chars, tok_per_char=tok_per_char)
    total, avail_in = est_in + reserved_output_tokens + tool_schema_tokens, model_context_window - reserved_output_tokens - tool_schema_tokens
    headroom = reserved_output_tokens - (reasoning_budget_tokens if reasoning_enabled else 0)
    ok, reason = (False, "context-window-exceeded") if (total > model_context_window or avail_in < 0) else ((False, "reasoning-output-starvation") if (reasoning_enabled and headroom < min_answer_tokens) else (True, "ok"))
    return {"ok": ok, "reason": reason, "estimated_input_tokens": est_in, "reserved_output_tokens": reserved_output_tokens, "tool_schema_tokens": tool_schema_tokens, "total_tokens": total, "model_context_window": model_context_window, "available_input_tokens": avail_in, "overflow_tokens": max(0, total - model_context_window), "answer_headroom_tokens": headroom}
def prune_pareto_dominated(candidates: Sequence[Mapping[str, Any]], objectives: Sequence[tuple[str, str] | str]) -> list[Mapping[str, Any]]:
    if not objectives:
        raise ValueError("objectives must be non-empty")
    specs = [(o, 1.0) if isinstance(o, str) else (o[0], 1.0 if o[1] == "max" else (-1.0 if o[1] == "min" else (_ for _ in ()).throw(ValueError(f"invalid direction {o[1]!r}")))) for o in objectives]
    vecs: list[tuple[int, tuple[float, ...]]] = []
    for i, r in enumerate(candidates):
        vals = tuple(r[k] for k, _ in specs)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in vals):
            continue
        vecs.append((i, tuple(float(v) * s for v, (_, s) in zip(vals, specs))))
    return [candidates[i] for i, vi in vecs if not any(j != i and all(vj[d] >= vi[d] for d in range(len(specs))) and any(vj[d] > vi[d] for d in range(len(specs))) for j, vj in vecs)]
def route_capability_tier(
    *, task_shape: str, option_count: int = 1, local_vram_mib: int = DEFAULT_LOCAL_VRAM_MIB,
    model_params_b: float | None = None, reasoning_enabled: bool = False,
    reserved_output_tokens: int = 0, min_answer_tokens: int = 1024,
) -> dict[str, Any]:
    shape, headroom_ok = task_shape.strip().casefold(), (not reasoning_enabled) or reserved_output_tokens >= min_answer_tokens
    if option_count >= 4 or shape in ("list-selection", "multi-constraint-selection", "stateful-replanning"):
        tier, allowed, reason = "frontier-free-first", False, "multi-option-or-replanning"
    elif isinstance(local_vram_mib, bool) or not isinstance(local_vram_mib, (int, float)) or not math.isfinite(local_vram_mib) or local_vram_mib <= 0:
        tier, allowed, reason = "frontier-free-first", False, "invalid-vram"
    elif model_params_b is not None and (isinstance(model_params_b, bool) or not isinstance(model_params_b, (int, float)) or not math.isfinite(model_params_b) or model_params_b <= 0):
        tier, allowed, reason = "frontier-free-first", False, "invalid-model-params"
    elif local_vram_mib > DEFAULT_LOCAL_VRAM_MIB or (model_params_b is not None and model_params_b > DEFAULT_LOCAL_MAX_B):
        tier, allowed, reason = "frontier-free-first", False, "exceeds-4740-mib-vram"
    elif shape in LOCAL_ELIGIBLE_SHAPES and option_count <= 2:
        tier, allowed, reason = "local-4b", True, "local-eligible-shape"
    else:
        tier, allowed, reason = "frontier-free-first", False, "unclassified-shape"
    return {"tier": tier, "allowedLocal": allowed, "reason": reason, "localVramLimitMib": DEFAULT_LOCAL_VRAM_MIB, "outputHeadroomOk": headroom_ok}
def branch_focus(stack: list[dict[str, Any]], subtask: str, *, edit_test_oscillating: bool = False) -> dict[str, Any]:
    """FoldAgent branch(subtask) call-stack context folding; auto-suspended on edit-test loops."""
    if edit_test_oscillating:
        return {"active": False, "suspended": "edit-test-oscillation", "depth": len(stack)}
    entry = {"subtask": str(subtask), "status": "open"}
    stack.append(entry)
    return {"active": True, "suspended": None, "depth": len(stack), "entry": entry}
def complete_focus(stack: list[dict[str, Any]], summary_text: str) -> dict[str, Any]:
    if not stack:
        return {"popped": False, "summary": str(summary_text), "depth": 0}
    popped = stack.pop()
    return {"popped": True, "subtask": popped["subtask"], "summary": str(summary_text), "depth": len(stack)}
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("record")
    add.add_argument("--text", required=True)
    add.add_argument("--keep", action="store_true")
    add.add_argument("--project", type=Path, default=None)
    audit = sub.add_parser("check")
    audit.add_argument("--project", type=Path, default=None)
    shrink = sub.add_parser("compact")
    shrink.add_argument("--project", type=Path, default=None)
    shrink.add_argument("--eval-manifest", type=Path, default=None)
    pf = sub.add_parser("preflight")
    pf.add_argument("--chars", type=int, required=True)
    pf.add_argument("--window", type=int, default=32_768)
    pf.add_argument("--reserve-output", type=int, default=16_000)
    pf.add_argument("--tool-tokens", type=int, default=0)
    pf.add_argument("--reasoning", action="store_true")
    pf.add_argument("--reasoning-budget", type=int, default=0)
    args = parser.parse_args(argv)
    if args.command == "record":
        payload = record_segment(args.text, keep=args.keep, project=args.project)
    elif args.command == "check":
        payload = check_budget(args.project)
    elif args.command == "preflight":
        payload = preflight_context_budget(
            input_chars=args.chars,
            model_context_window=args.window,
            reserved_output_tokens=args.reserve_output,
            tool_schema_tokens=args.tool_tokens,
            reasoning_enabled=args.reasoning,
            reasoning_budget_tokens=args.reasoning_budget,
        )
    else:
        payload = compact(args.project, eval_manifest=args.eval_manifest)
    print(json.dumps(payload, sort_keys=True))
    return 0 if args.command != "preflight" or payload["ok"] else 2
if __name__ == "__main__":
    raise SystemExit(main())
