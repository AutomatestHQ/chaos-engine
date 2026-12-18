#!/usr/bin/env python3
"""Zero-LLM skill-trigger, near-miss & description-collision evaluator (#975)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
HARNESS = REPO / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from runtime import skill_brain_index as sbi  # noqa: E402

DEFAULT_CORPUS = REPO / "evals" / "skill-trigger-corpus.json"


def _skills_src(root: Path) -> Path:
    for cand in (root / "harness" / "skills", root / ".chaos-engine" / "skills", root / "skills"):
        if cand.is_dir():
            return cand
    raise FileNotFoundError(f"no skills directory under {root}")


def _stage_temp_project(root: Path, tmp: Path) -> tuple[Path, list[tuple[str, str]]]:
    """Copy skills into an isolated temp project so live state is never touched."""
    proj = tmp / "proj"
    src_skills = _skills_src(root)
    dst_skills = proj / ".chaos-engine" / "skills"
    shutil.copytree(src_skills, dst_skills, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    idx_src = root / "harness" / "manifests" / "harness-index.json"
    if idx_src.is_file():
        idx_dst = proj / ".chaos-engine" / "manifests" / "harness-index.json"
        idx_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(idx_src, idx_dst)
    (proj / ".chaos-engine" / "manifest.json").write_text(
        json.dumps({"schemaVersion": 1, "source": {"commit": "eval-temp"}}),
        encoding="utf-8",
    )
    meta_pairs: list[tuple[str, str]] = []
    for sm in sorted(dst_skills.glob("*/SKILL.md")):
        meta, _ = sbi._parse_frontmatter(sm.read_text(encoding="utf-8", errors="replace"))
        slug = str(meta.get("name") or sm.parent.name).strip().casefold()
        desc = str(meta.get("description") or "").strip()
        meta_pairs.append((slug, desc))
    return proj, meta_pairs


def find_description_collisions(meta_pairs: list[tuple[str, str]], *, min_skills: int = 3) -> list[dict[str, Any]]:
    tok_map: dict[str, set[str]] = defaultdict(set)
    for slug, desc in meta_pairs:
        for tk in set(sbi._tokens(desc)):
            tok_map[tk].add(slug)
    hits = [
        {"token": tk, "count": len(slugs), "skills": sorted(slugs)}
        for tk, slugs in tok_map.items()
        if len(slugs) >= min_skills
    ]
    hits.sort(key=lambda item: (-item["count"], item["token"]))
    return hits


def _safe_div(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def evaluate(
    root: Path,
    corpus_path: Path,
    *,
    top_k: int = 3,
    min_train: float = 0.85,
    min_holdout: float = 0.85,
    max_collisions: int = 3,
    collision_min_skills: int = 3,
) -> dict[str, Any]:
    doc = json.loads(corpus_path.read_text(encoding="utf-8"))
    cases = doc.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("corpus must contain a non-empty 'cases' list")

    saved_env = {k: os.environ.get(k) for k in ("CHAOS_ENGINE_USER_HOME", "CHAOS_ENGINE_ADDONS", "CHAOS_ENGINE_USER_OVERLAY")}
    try:
        with tempfile.TemporaryDirectory(prefix="ce-skill-eval-") as td:
            tmp = Path(td)
            proj, meta_pairs = _stage_temp_project(root, tmp)
            os.environ["CHAOS_ENGINE_USER_HOME"] = str(tmp / "empty-home")
            os.environ["CHAOS_ENGINE_ADDONS"] = ""
            os.environ.pop("CHAOS_ENGINE_USER_OVERLAY", None)

            collisions = find_description_collisions(meta_pairs, min_skills=collision_min_skills)
            listing_chars = sum(len(slug) + 2 + len(desc) for slug, desc in meta_pairs)

            split_tot: dict[str, int] = {"train": 0, "holdout": 0}
            split_ok: dict[str, int] = {"train": 0, "holdout": 0}
            per_skill: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fn": 0, "fp": 0, "tn": 0})
            failures: list[dict[str, Any]] = []

            for case in cases:
                cid = str(case.get("id") or "")
                split = str(case.get("split") or "")
                target = str(case.get("skill") or "").strip().casefold()
                should = case.get("should_trigger")
                query = str(case.get("query") or "")
                if split not in split_tot or not target or not isinstance(should, bool) or not query:
                    raise ValueError(f"invalid corpus case: {case!r}")
                res = sbi.query_skills(proj, query, top_k=top_k)
                ranked = [str(item.get("slug") or "").casefold() for item in (res.get("results") or [])]
                top1 = ranked[0] if ranked else ""
                if should:
                    ok = target in ranked
                    per_skill[target]["tp" if ok else "fn"] += 1
                else:
                    ok = top1 != target
                    per_skill[target]["tn" if ok else "fp"] += 1
                split_tot[split] += 1
                if ok:
                    split_ok[split] += 1
                else:
                    failures.append({"id": cid, "split": split, "skill": target, "should_trigger": should, "ranked": ranked})
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    train_score = _safe_div(split_ok["train"], split_tot["train"])
    holdout_score = _safe_div(split_ok["holdout"], split_tot["holdout"])
    skill_metrics = {
        slug: {
            **m,
            "precision": _safe_div(m["tp"], m["tp"] + m["fp"]),
            "recall": _safe_div(m["tp"], m["tp"] + m["fn"]),
        }
        for slug, m in sorted(per_skill.items())
    }
    reasons: list[str] = []
    if train_score is None or train_score < min_train:
        reasons.append(f"train_score {train_score} < min_train {min_train}")
    if holdout_score is None or holdout_score < min_holdout:
        reasons.append(f"holdout_score {holdout_score} < min_holdout {min_holdout}")
    if len(collisions) > max_collisions:
        reasons.append(f"collisions {len(collisions)} > max_collisions {max_collisions}")
    return {
        "ok": not reasons,
        "skill_count": len(meta_pairs),
        "listing_chars": listing_chars,
        "train_score": train_score,
        "holdout_score": holdout_score,
        "collision_count": len(collisions),
        "collisions": collisions,
        "per_skill": skill_metrics,
        "failures": failures,
        "reasons": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Zero-LLM skill trigger & collision evaluator.")
    ap.add_argument("--root", type=Path, default=REPO)
    ap.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--min-train", type=float, default=0.85)
    ap.add_argument("--min-holdout", type=float, default=0.85)
    ap.add_argument("--max-collisions", type=int, default=3)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        report = evaluate(
            args.root,
            args.corpus,
            top_k=args.top_k,
            min_train=args.min_train,
            min_holdout=args.min_holdout,
            max_collisions=args.max_collisions,
        )
    except (OSError, ValueError, KeyError) as exc:
        print(f"skill_trigger_eval error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"skills={report['skill_count']} listing={report['listing_chars']} "
            f"train={report['train_score']} holdout={report['holdout_score']} "
            f"collisions={report['collision_count']} ok={report['ok']}"
        )
        for reason in report["reasons"]:
            print(f"FAIL: {reason}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
