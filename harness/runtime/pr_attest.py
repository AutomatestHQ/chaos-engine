"""Detached read-only 4-lens PR attester and diff line-anchor validator."""
from __future__ import annotations

import argparse, contextlib, json, re, sys, tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

SCHEMA_VERSION = 1
READ_ONLY_TOOLS = ("Read", "Grep", "Glob")
LENSES = ("security", "logic", "quality", "codebase_fit")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _wl():
    d = str(Path(__file__).resolve().parent)
    if d not in sys.path: sys.path.insert(0, d)
    import worktree_lease
    return worktree_lease


def attestation_key(pr_number: int, head_sha: str, policy_etag: str = "default") -> str:
    return _wl()._h(f"{int(pr_number)}\0{head_sha.strip()}\0{policy_etag.strip()}")


def parse_diff_hunks(diff_text: str) -> dict[str, set[int]]:
    out, cur, ln, inside = {}, "", 0, False
    for line in diff_text.splitlines():
        if line.startswith("+++ "):
            raw = line[4:].strip()
            cur = "" if raw == "/dev/null" else _wl()._norm(raw.removeprefix("b/"))
            if cur: out.setdefault(cur, set())
            inside = False
        elif line.startswith("--- "): inside = False
        elif (m := _HUNK.match(line)) and cur: ln, inside = int(m.group(1)), True
        elif inside and cur and line.startswith(("+", " ")): out[cur].add(ln); ln += 1
    return out


def _safe_file(wt: Path, rel: str) -> tuple[str, Path] | None:
    norm = str(rel or "").replace("\\", "/").strip()
    if not norm or norm.startswith("/") or re.match(r"^[A-Za-z]:", norm) or ".." in norm.split("/"): return None
    root, target = wt.resolve(), wt.resolve() / norm
    if target.is_symlink(): return None
    try: res = target.resolve(); res.relative_to(root)
    except (OSError, ValueError): return None
    return (norm.lstrip("./"), res) if res.is_file() else None


def validate_findings(findings: list[dict], diff_lines: dict[str, set[int]], worktree: Path) -> tuple[list[dict], int]:
    ok, drop, counts = [], 0, {}
    for it in findings:
        if not isinstance(it, dict) or (it.get("tool") is not None and str(it["tool"]) not in READ_ONLY_TOOLS):
            drop += 1; continue
        ls_raw, le_raw = it.get("line_start"), it.get("line_end", it.get("line_start"))
        if isinstance(ls_raw, bool) or isinstance(le_raw, bool):
            drop += 1; continue
        safe = _safe_file(worktree, str(it.get("path") or ""))
        try: s, e = int(ls_raw), int(le_raw)
        except (TypeError, ValueError): drop += 1; continue
        if not safe or s < 1 or e < s: drop += 1; continue
        norm, res = safe
        counts.setdefault(norm, max(1, len(res.read_text(encoding="utf-8", errors="replace").splitlines())))
        valid = diff_lines.get(norm)
        if e > counts[norm] or not valid or not any(n in valid for n in range(s, e + 1)): drop += 1; continue
        lens = str(it.get("lens") or "quality")
        ok.append({"lens": lens if lens in LENSES else "quality", "path": norm, "line_start": s, "line_end": e,
                   "severity": str(it.get("severity") or "medium"), "message": str(it.get("message") or "").strip()[:300]})
    return ok, drop


def corroborate_findings(findings: list[dict]) -> list[dict]:
    grp: dict[tuple[str, int, int], dict] = {}
    for it in findings:
        e = grp.setdefault((it["path"], it["line_start"], it["line_end"]), {
            "path": it["path"], "line_start": it["line_start"], "line_end": it["line_end"],
            "severity": it["severity"], "lenses": [], "messages": [],
        })
        if it["lens"] not in e["lenses"]: e["lenses"].append(it["lens"])
        if it["message"] and it["message"] not in e["messages"]: e["messages"].append(it["message"])
    return sorted(
        [{**e, "lenses": sorted(e["lenses"]), "corroborated": len(e["lenses"]) >= 2, "confidence_boost": 0.25 if len(e["lenses"]) >= 2 else 0.0} for e in grp.values()],
        key=lambda r: (not r["corroborated"], r["path"], r["line_start"]),
    )


@contextlib.contextmanager
def ephemeral_detached_worktree(repo: Path, head_ref: str) -> Iterator[Path]:
    repo, wl = Path(repo), _wl()
    with tempfile.TemporaryDirectory(prefix="ce-pr-attest-") as td:
        wt = Path(td) / "wt"
        res = wl.run_git(repo, "worktree", "add", "--detach", str(wt), "--", wl._safe_ref(head_ref))
        if res.returncode != 0:
            wl.run_git(repo, "worktree", "prune")
            raise RuntimeError(res.stderr.strip() or "worktree add --detach failed")
        try: yield wt
        finally:
            wl.run_git(repo, "worktree", "remove", "--force", str(wt))
            wl.run_git(repo, "worktree", "prune")


def attest_pr(repo: Path, *, pr_number: int, base_ref: str, head_ref: str, policy_etag: str = "default", raw_findings: list[dict] | None = None, runner: Callable[..., list[dict]] | None = None) -> dict:
    repo, wl = Path(repo), _wl()
    br, hr = wl.run_git(repo, "rev-parse", "--verify", "--end-of-options", wl._safe_ref(base_ref)), wl.run_git(repo, "rev-parse", "--verify", "--end-of-options", wl._safe_ref(head_ref))
    base, head = (br.stdout.strip() if br.returncode == 0 else ""), (hr.stdout.strip() if hr.returncode == 0 else "")
    if not base or not head: raise ValueError(f"unresolved ref: {base_ref!r}/{head_ref!r}")
    diff = wl.run_git(repo, "diff", "--unified=3", f"{base}..{head}")
    if diff.returncode != 0:
        raise RuntimeError(f"git diff failed ({diff.returncode}): {diff.stderr.strip()}")
    dtxt = diff.stdout
    with ephemeral_detached_worktree(repo, head) as wt:
        cands = runner(worktree=wt, diff_text=dtxt, lenses=LENSES, allowed_tools=READ_ONLY_TOOLS) if runner else list(raw_findings or [])
        ver, drop = validate_findings(cands, parse_diff_hunks(dtxt), wt)
    cor = corroborate_findings(ver)
    return {
        "schema_version": SCHEMA_VERSION, "pr_number": int(pr_number), "base_sha": base, "head_sha": head,
        "policy_etag": policy_etag, "attestation_key": attestation_key(pr_number, head, policy_etag),
        "permission_mode": "plan", "mcp_servers": [], "allowed_tools": list(READ_ONLY_TOOLS), "lenses": list(LENSES),
        "dropped_unverified_anchors": drop, "corroborated_count": sum(1 for r in cor if r["corroborated"]), "findings": cor,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tool.py pr-attest")
    ap.add_argument("--repo", default="."); ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--base", required=True); ap.add_argument("--head", default="HEAD")
    ap.add_argument("--policy-etag", default="default"); ap.add_argument("--findings-json", default=""); ap.add_argument("--out", default="")
    a = ap.parse_args(argv)
    raw = json.loads(Path(a.findings_json).read_text(encoding="utf-8", errors="replace")) if a.findings_json else []
    txt = json.dumps(attest_pr(Path(a.repo), pr_number=a.pr, base_ref=a.base, head_ref=a.head, policy_etag=a.policy_etag, raw_findings=raw), indent=2)
    if a.out: Path(a.out).write_text(txt + "\n", encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
