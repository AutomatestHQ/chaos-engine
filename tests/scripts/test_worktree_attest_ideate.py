"""Tests for worktree_lease, pr_attest, and ideate (#1081, #1082)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "harness" / "runtime"))

import ideate  # noqa: E402
import pr_attest  # noqa: E402
import worktree_lease as wl  # noqa: E402

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return res.stdout.strip()


def _init_repo(root: Path) -> None:
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@example.test")
    _git(root, "config", "user.name", "Tester")
    _git(root, "config", "commit.gpgsign", "false")
    (root / ".gitignore").write_text(".cache/\n", encoding="utf-8")
    (root / "app.py").write_text("def alpha():\n    return 1\n\ndef beta():\n    return 2\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")


class WorktreeAttestIdeateTests(unittest.TestCase):
    def test_inv03_symbol_extraction_and_hash_only_payload(self) -> None:
        cases = [
            ("a.ts", "export function secretCalc() {}\nclass OrderService {}", [("class", "OrderService"), ("function", "secretCalc")]),
            ("A.java", "public class PayService {}", [("class", "PayService")]),
            ("a.go", "func handleReq() {}\ntype Cfg struct{}", [("func", "handleReq"), ("type", "Cfg")]),
            ("a.rs", "pub fn run_job() {}\nstruct Node {}", [("fn", "run_job"), ("struct", "Node")]),
        ]
        for path, src, expected in cases:
            with self.subTest(path=path):
                self.assertEqual(wl.extract_symbols(path, src), expected)
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            _git(repo, "checkout", "-b", "feat")
            (repo / "app.py").write_text("def alpha():\n    return 9\n\ndef secret_fn():\n    return 0\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "feat")
            payload = wl.build_lease_payload(repo, "main", "HEAD", repo_salt="salt1")
            raw = json.dumps(payload)
            for token in ("secret_fn", "alpha", "app.py"):
                self.assertNotIn(token, raw)
            for h in payload["file_hashes"] + payload["symbol_hashes"]:
                self.assertRegex(h, _HEX64)

    def test_preflight_merge_tree_and_symbol_collision(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            # Disjoint edits pass cleanly without mutating main.
            _git(repo, "checkout", "-b", "ok")
            (repo / "other.py").write_text("def gamma():\n    return 3\n", encoding="utf-8")
            _git(repo, "add", "."); _git(repo, "commit", "-m", "ok")
            _git(repo, "checkout", "main")
            (repo / "app.py").write_text("def alpha():\n    return 10\n\ndef beta():\n    return 2\n", encoding="utf-8")
            _git(repo, "add", "."); _git(repo, "commit", "-m", "main-move")
            clean = wl.preflight_merge(repo, "ok", "main", repo_salt="s")
            self.assertTrue(clean["ok"])
            self.assertTrue(clean["merge_tree_ok"])
            self.assertEqual(clean["symbol_collision_count"], 0)
            self.assertEqual(len(clean["stages"]), 6)

            # Same-symbol collision detected and escalates with clean target tree.
            base_parent = _git(repo, "rev-parse", "main~1")
            _git(repo, "checkout", "-b", "collide", base_parent)
            (repo / "app.py").write_text("def alpha():\n    return 99\n\ndef beta():\n    return 2\n", encoding="utf-8")
            _git(repo, "add", "."); _git(repo, "commit", "-m", "collide")
            bad = wl.preflight_merge(repo, "collide", "main", repo_salt="s")
            self.assertFalse(bad["ok"])
            self.assertGreaterEqual(bad["symbol_collision_count"], 1)
            self.assertTrue(bad["escalate_resolver"])
            self.assertEqual(_git(repo, "status", "--porcelain"), "")

    def test_cleanup_ancestry_lock_and_gotcha_harvest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "repo"; repo.mkdir()
            _init_repo(repo)
            wt_unmerged = root / "wt-unmerged"
            _git(repo, "worktree", "add", "-b", "unm", str(wt_unmerged))
            (wt_unmerged / "x.py").write_text("def x(): pass\n", encoding="utf-8")
            _git(wt_unmerged, "add", "."); _git(wt_unmerged, "commit", "-m", "unm")
            denied = wl.cleanup_worktree(repo, wt_unmerged, "main")
            self.assertFalse(denied["ok"])
            self.assertEqual(denied["reason"], "unmerged-head")
            self.assertTrue(wt_unmerged.exists())

            _git(repo, "merge", "--no-ff", "unm", "-m", "merge unm")
            (wt_unmerged / ".cache").mkdir()
            (wt_unmerged / ".cache" / "tmp.bin").write_text("ignored", encoding="utf-8")
            no_remote = wl.cleanup_worktree(repo, wt_unmerged, "main", remote_authorized=False)
            self.assertFalse(no_remote["ok"])
            self.assertEqual(no_remote["reason"], "remote-receipt-missing")
            ok = wl.cleanup_worktree(repo, wt_unmerged, "main", remote_authorized=True)
            self.assertTrue(ok["ok"])
            self.assertFalse(wt_unmerged.exists())

            out = root / "gotchas.jsonl"
            cap = wl.harvest_gotcha("merge conflict on alpha", symbols=["alpha"], conflict_files=["app.py"], repo_salt="k", out_path=out)
            self.assertEqual(cap["kind"], "merge_hazard")
            self.assertNotIn("alpha", json.dumps(cap["symbol_hashes"]))
            self.assertRegex(cap["fingerprint_sha256"], _HEX64)
            self.assertEqual(len(out.read_text(encoding="utf-8").splitlines()), 1)

    def test_pr_attest_anchors_corroboration_and_ephemeral_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            _git(repo, "checkout", "-b", "pr1")
            (repo / "app.py").write_text("def alpha():\n    return 42\n\ndef beta():\n    return 2\n", encoding="utf-8")
            _git(repo, "add", "."); _git(repo, "commit", "-m", "change alpha")
            raw = [
                {"lens": "security", "path": "app.py", "line_start": 2, "line_end": 2, "message": "check"},
                {"lens": "logic", "path": "app.py", "line_start": 2, "line_end": 2, "message": "logic check"},
                {"lens": "quality", "path": "ghost.py", "line_start": 1, "message": "hallucinated file"},
                {"lens": "quality", "path": "../secret", "line_start": 1, "message": "traversal"},
                {"lens": "quality", "path": "app.py", "line_start": 99, "message": "oob line"},
                {"lens": "security", "path": "app.py", "line_start": 2, "tool": "Bash", "message": "bad tool"},
            ]
            att = pr_attest.attest_pr(repo, pr_number=7, base_ref="main", head_ref="pr1", policy_etag="v1", raw_findings=raw)
            self.assertEqual(att["dropped_unverified_anchors"], 4)
            self.assertEqual(att["corroborated_count"], 1)
            self.assertEqual(att["findings"][0]["confidence_boost"], 0.25)
            self.assertEqual(att["allowed_tools"], ["Read", "Grep", "Glob"])
            self.assertNotEqual(att["attestation_key"], pr_attest.attestation_key(7, att["head_sha"], "v2"))
            self.assertNotEqual(att["attestation_key"], pr_attest.attestation_key(7, "0" * 40, "v1"))
            self.assertEqual(len([ln for ln in _git(repo, "worktree", "list").splitlines() if ln.strip()]), 1)

            def _boom(**_: object) -> list[dict]:
                raise RuntimeError("lens crash")

            with self.assertRaises(RuntimeError):
                pr_attest.attest_pr(repo, pr_number=7, base_ref="main", head_ref="pr1", runner=_boom)
            self.assertEqual(len([ln for ln in _git(repo, "worktree", "list").splitlines() if ln.strip()]), 1)

    def test_ideate_quota_dedup_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _init_repo(repo)
            (repo / "sample.py").write_text("import subprocess\nsubprocess.run('ls', shell=True)\n# TODO fix\n", encoding="utf-8")
            _git(repo, "add", "."); _git(repo, "commit", "-m", "sample")
            cands = [{"category": "code_quality", "path": "a.py", "line": i, "title": f"t{i}"} for i in range(8)]
            cands.append({"category": "code_quality", "path": "a.py", "line": 0, "title": "t0"})
            sweep = ideate.run_sweep(repo, max_per_category=5, candidates=cands)
            self.assertTrue(sweep["read_only"])
            self.assertFalse(sweep["auto_open_issues"])
            self.assertEqual(len(ideate.CATEGORIES), 6)
            self.assertEqual(sweep["total"], 5)
            self.assertEqual(sweep["dropped_per_category"]["code_quality"], 4)
            self.assertIn("## code_quality (5)", ideate.render_markdown(sweep))
            scanned = ideate.run_sweep(repo)
            self.assertTrue(any(c["category"] == "security_hardening" for c in scanned["candidates"]))


if __name__ == "__main__":
    unittest.main()
