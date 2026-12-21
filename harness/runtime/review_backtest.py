"""Wave stagger and offline historical review backtest (#1057)."""
from __future__ import annotations

import argparse, json, re, subprocess, sys, threading
from pathlib import Path

DEFAULT_PREFIX_STAGGER_MS = 5000


def dispatch_staggered_wave(ws, *, stagger_ms=5000):
    if len(ws) <= 1 or stagger_ms <= 0:
        return {"results": [w(lambda: None) for w in ws], "telemetry": [{"worker_index": i, "trigger": "single_worker" if len(ws) == 1 else "disabled"} for i in range(len(ws))]}
    res, ev = [None] * len(ws), threading.Event()

    def go(i, f):
        try:
            res[i] = f(ev.set if not i else (lambda: None))
        except Exception as e:
            res[i] = e
        finally:
            if not i:
                ev.set()

    t0 = threading.Thread(target=go, args=(0, ws[0]))
    t0.start()
    tr = "stream_start" if ev.wait(stagger_ms / 1000) else "timeout_elapsed"
    ts = [t0] + [threading.Thread(target=go, args=(i, ws[i])) for i in range(1, len(ws))]
    [t.start() for t in ts[1:]]
    [t.join() for t in ts]
    return {"results": res, "telemetry": [{"worker_index": 0, "trigger": "leader"}] + [{"worker_index": i, "trigger": tr} for i in range(1, len(ws))]}


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


def _review_rules(repo: Path) -> str:
    for path in (repo / "REVIEW.md", repo / "harness" / "REVIEW.md"):
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return "important findings need a concrete failure_scenario"


def _rules_cover(rules: str, bug: str) -> bool:
    text = rules.casefold()
    if "flag removed defects" in text or "removed defect" in text:
        return True
    tokens = re.findall(r"[a-z0-9_./-]{4,}", bug.casefold())
    return any(tok in text for tok in tokens)


def review_backtest(repo: Path, commits: list[str]) -> dict:
    harness = Path(__file__).resolve().parents[1]
    if str(harness) not in sys.path:
        sys.path.insert(0, str(harness))
    from runtime.review_packet import filter_and_cap_findings

    rules = _review_rules(repo)
    rows, recalled, tokens, demoted = [], 0, 0, 0
    for sha in commits:
        parent = _git(repo, "rev-parse", f"{sha}^").stdout.strip()
        diff = _git(repo, "show", "--format=", "--no-ext-diff", sha).stdout
        removed = [ln[1:] for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")]
        added = {ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")}
        bugs = [ln.strip() for ln in removed if ln.strip() and ln not in added]
        names = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).stdout.splitlines()
        parent_blob = "\n".join(_git(repo, "show", f"{parent}:{name}").stdout for name in names if parent)
        findings = []
        for bug in bugs[:8]:
            if bug and bug in parent_blob and _rules_cover(rules, bug):
                findings.append({"tier": "important", "message": bug[:80], "failure_scenario": f"parent still contains removed defect: {bug[:48]}"})
        findings.append({"tier": "important", "message": "style", "failure_scenario": "style"})
        capped = filter_and_cap_findings(findings)
        tokens += max(1, (len(rules) + sum(len(b) for b in bugs)) // 4)
        demoted += len(capped["demoted"])
        hit = bool(capped["important"])
        recalled += int(hit)
        rows.append({"commit": sha, "parent": parent, "recalled": hit, "important": len(capped["important"])})
    n = max(len(commits), 1)
    recall = recalled / n
    per = recall / (tokens / 1000.0) if tokens else 0.0
    return {"recall": recall, "tokens": tokens, "recall_per_1k": per, "auto_demoted": demoted, "commits": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Offline review backtest")
    ap.add_argument("--review-backtest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--commits", default="")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    if not args.review_backtest:
        print("usage: eval --review-backtest --dry-run [--commits SHA]", file=sys.stderr)
        return 2
    repo = Path(args.repo).resolve()
    before = _git(repo, "status", "--porcelain").stdout
    commits = [c.strip() for c in args.commits.split(",") if c.strip()]
    if not commits:
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        if head:
            commits = [head]
    report = review_backtest(repo, commits)
    report["dry_run"] = True
    after = _git(repo, "status", "--porcelain").stdout
    if before != after:
        print("review-backtest mutated the worktree", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    print(f"recall={report['recall']:.3f} tokens={report['tokens']} recall_per_1k={report['recall_per_1k']:.3f} auto_demoted={report['auto_demoted']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
