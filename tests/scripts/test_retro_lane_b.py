"""Lane B tests: atomic file_lock, retro_ledger hardening, retro_parser word boundaries,
retro_cli quiet mode, session_scratch pending persistence, and reflection->retro bridge.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime.repo_layout import hooks_root, runtime_root  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


SAMPLE_RETRO = (
    "What happened: hook loop retried a failing command.\n"
    "Why: missing parser gate premise for inline headings.\n"
    "Keep: run `pytest -q` before pushing changes.\n"
    "Stop: retrying failing hook commands without reading stderr.\n"
    "Start: check `tool.py retro pending` before closing a session.\n"
    "Next action: merge the fix.\n"
    "## Enhancements\n"
    "- awaiting approval: add idempotent retro ingestion guard\n"
)


class RetroLaneBTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.atomic_io = _load("ce_atomic_io_laneb", runtime_root(ROOT) / "atomic_io.py")
        cls.parser = _load("ce_retro_parser_laneb", runtime_root(ROOT) / "retro_parser.py")
        cls.ledger = _load("ce_retro_ledger_laneb", runtime_root(ROOT) / "retro_ledger.py")
        cls.cli = _load("ce_retro_cli_laneb", runtime_root(ROOT) / "retro_cli.py")
        cls.scratch = _load("ce_session_scratch_laneb", hooks_root(ROOT) / "session_scratch.py")
        cls.reflection = _load("ce_reflection_laneb", hooks_root(ROOT) / "reflection.py")

    def test_atomic_io_file_lock_serializes_and_times_out(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "counter.json"
            self.atomic_io.atomic_write_json(target, {"n": 0})
            errors: list[Exception] = []

            def worker():
                try:
                    for _ in range(10):
                        with self.atomic_io.file_lock(target, timeout=5.0):
                            data = json.loads(target.read_text(encoding="utf-8"))
                            data["n"] += 1
                            self.atomic_io.atomic_write_json(target, data, fsync=False)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual([], errors)
            self.assertEqual(40, json.loads(target.read_text(encoding="utf-8"))["n"])

            # Timeout when held by another thread
            entered = threading.Event()
            release = threading.Event()

            def holder():
                with self.atomic_io.file_lock(target, timeout=2.0):
                    entered.set()
                    release.wait(2.0)

            t_hold = threading.Thread(target=holder)
            t_hold.start()
            self.assertTrue(entered.wait(2.0))
            try:
                with self.assertRaises(TimeoutError):
                    with self.atomic_io.file_lock(target, timeout=0.08, poll_interval=0.01):
                        pass
            finally:
                release.set()
                t_hold.join()

    def test_idempotent_ingest_and_no_duplicate_in_session_scratch(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            (proj / ".chaos-engine").mkdir(parents=True)
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                r1 = self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="sess-idem", stage_only=False)
                self.assertFalse(r1.get("duplicate"))
                self.assertEqual(3, len(r1["memories"]))
                w_before = {m["id"]: m["weight"] for m in self.ledger.list_memories(proj, scope="workspace")}

                r2 = self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="sess-idem", stage_only=False)
                self.assertTrue(r2.get("duplicate"))
                self.assertEqual([], r2["memories"])
                self.assertEqual([], r2["pending"])
                self.assertEqual(r1["episode"]["id"], r2["episode"]["id"])
                w_after = {m["id"]: m["weight"] for m in self.ledger.list_memories(proj, scope="workspace")}
                self.assertEqual(w_before, w_after)

                # capture_message should NOT ingest into retro-ledger directly
                proj2 = base / "repo2"
                (proj2 / ".chaos-engine").mkdir(parents=True)
                self.scratch.capture_message(proj2, "sess-cap", "main", {"last_assistant_message": SAMPLE_RETRO})
                self.assertEqual([], self.ledger.list_memories(proj2, scope="workspace"))

    def test_wake_up_digest_preserves_stop_rules_under_tight_budget(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            proj.mkdir()
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                note = (
                    "What happened: flaky test suite.\n"
                    "Why: missing cleanup gate.\n"
                    "Keep: always keep local fixtures clean and deterministic across all runs.\n"
                    "Stop: NEVER force-push main branch without explicit human owner signoff.\n"
                    "Start: run targeted smoke tests before pushing any multi-file refactor.\n"
                    "Next action: done.\n"
                    "## Enhancements\n"
                    "- awaiting approval: enforce main branch force-push guard\n"
                )
                self.ledger.ingest_retrospective(proj, note, session_id="s-digest", stage_only=False)
                digest = self.ledger.wake_up_digest(proj, max_bytes=160)
                self.assertLessEqual(len(digest.encode("utf-8")), 160)
                self.assertIn("[STOP:", digest)
                self.assertNotIn("[KEEP:", digest)

    def test_namespaced_user_pending_two_way_sync_reject_reason_and_user_feedback(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            state = base / "user-state"
            proj_a = base / "projA"
            proj_b = base / "projB"
            proj_a.mkdir()
            proj_b.mkdir()
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(state)}
            with mock.patch.dict(os.environ, env, clear=True):
                note_a = SAMPLE_RETRO.replace("add idempotent retro ingestion guard", "projA unique approval")
                note_b = SAMPLE_RETRO.replace("add idempotent retro ingestion guard", "projB unique approval")
                self.ledger.ingest_retrospective(proj_a, note_a, session_id="sa-1", stage_only=False)
                self.ledger.ingest_retrospective(proj_b, note_b, session_id="sb-1", stage_only=False)

                # User-global store namespaces both without collision
                upend = json.loads((state / "retro" / "pending-approvals.json").read_text(encoding="utf-8"))
                u_ids = {item["id"] for item in upend["items"]}
                self.assertTrue(any(uid.startswith("projA:APR-") for uid in u_ids), u_ids)
                self.assertTrue(any(uid.startswith("projB:APR-") for uid in u_ids), u_ids)

                # Two-way sync: projA can see and approve projB's namespaced pending item
                pend_from_a = self.ledger.list_pending(proj_a)
                b_item = next(p for p in pend_from_a if p["title"] == "projB unique approval")
                self.assertTrue(b_item["id"].startswith("projB:APR-"))
                self.ledger.update_pending_status(proj_a, b_item["id"], "approve", target="user")
                # projB's list_pending now honors the user-global approval
                self.assertFalse(any(p["title"] == "projB unique approval" for p in self.ledger.list_pending(proj_b)))

                # Reject persists reason into meta-archive/rejected.json
                a_item = next(p for p in self.ledger.list_pending(proj_a) if p["title"] == "projA unique approval")
                res = self.ledger.update_pending_status(proj_a, a_item["id"], "reject", reason="out of scope for v1")
                self.assertEqual("out of scope for v1", res["reject_reason"])
                rej_doc = json.loads(
                    (self.ledger._workspace_retro_dir(proj_a) / "meta-archive" / "rejected.json").read_text(encoding="utf-8")
                )
                self.assertTrue(
                    any(r.get("reason") == "out of scope for v1" and r.get("title") == "projA unique approval" for r in rej_doc["reasons"])
                )

                # record_memory_feedback works on user-global namespaced IDs from another project
                umems = json.loads((state / "retro" / "behavioral-memories.json").read_text(encoding="utf-8"))["items"]
                b_mem_id = next(m["id"] for m in umems if m["id"].startswith("projB:RET-"))
                fb = self.ledger.record_memory_feedback(proj_a, b_mem_id, outcome="helpful", note="helped in projA")
                self.assertEqual(1, fb["helpful_count"])
                self.assertEqual("helped in projA", fb["last_feedback_note"])

    def test_monotonic_episode_sequence_across_200_cap_pruning(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            proj.mkdir()
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                rdir = self.ledger._workspace_retro_dir(proj)
                day_tag = datetime.now(UTC).strftime("%Y%m%d")
                seed_eps = [{"id": f"EP-{day_tag}-{i:02d}", "session_id": f"s{i}", "content_hash": f"h{i}"} for i in range(1, 201)]
                self.ledger._atomic_write_json(
                    rdir / "retro-ledger.json",
                    {"schema_version": 2, "episodes": seed_eps, "day_seq": {day_tag: 200}, "ingested_keys": []},
                )
                r201 = self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="s-201")
                r202 = self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="s-202")
                self.assertEqual(f"EP-{day_tag}-201", r201["episode"]["id"])
                self.assertEqual(f"EP-{day_tag}-202", r202["episode"]["id"])

    def test_decrement_deferred_sessions(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            proj.mkdir()
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="s-def")
                apr_id = self.ledger.list_pending(proj)[0]["id"]
                self.ledger.update_pending_status(proj, apr_id, "defer", sessions=2)
                self.assertFalse(any(p["id"] == apr_id for p in self.ledger.list_pending(proj)))

                res1 = self.ledger.decrement_deferred_sessions(proj)
                self.assertEqual([], res1)
                self.assertFalse(any(p["id"] == apr_id for p in self.ledger.list_pending(proj)))

                res2 = self.ledger.decrement_deferred_sessions(proj)
                self.assertEqual(1, len(res2))
                self.assertEqual(apr_id, res2[0]["id"])
                self.assertTrue(any(p["id"] == apr_id for p in self.ledger.list_pending(proj)))

    def test_git_tracked_export_import_and_surface_matching(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            (proj / ".chaos-engine").mkdir(parents=True)
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="s-git", stage_only=False)
                rules_file = proj / ".chaos-engine" / "retro" / "rules.json"
                ledger_file = proj / ".chaos-engine" / "retro" / "ledger.jsonl"
                self.assertTrue(rules_file.is_file())
                self.assertTrue(ledger_file.is_file())

                # Simulate fresh clone/worktree: wipe local workspace state
                ws_retro = self.ledger._workspace_retro_dir(proj)
                for p in ws_retro.glob("*.json"):
                    p.unlink()
                hydrated = self.ledger.list_memories(proj, scope="workspace")
                self.assertGreaterEqual(len(hydrated), 3)

                # Surface-scoped matching
                hook_matches = self.ledger.match_memories_for_surfaces(proj, ["hooks"], scope="workspace", include_workflow=False)
                self.assertTrue(hook_matches)
                self.assertTrue(all("hooks" in m.get("surfaces", []) for m in hook_matches))

    def test_retro_parser_word_boundaries(self):
        port_dec, surf_dec = self.parser.classify_portability("document the policy decision clearly")
        self.assertNotIn("verification", surf_dec)
        self.assertEqual(["workflow"], surf_dec)
        self.assertEqual("user-global", port_dec)

        _, surf_click = self.parser.classify_portability("avoid double click on client buttons")
        self.assertNotIn("cli", surf_click)
        self.assertEqual(["workflow"], surf_click)

        port_ci, surf_ci = self.parser.classify_portability("run CI checks before pushing")
        self.assertIn("verification", surf_ci)
        self.assertEqual("user-global", port_ci)

        port_cli, surf_cli = self.parser.classify_portability("keep CLI --json output deterministic")
        self.assertIn("cli", surf_cli)
        self.assertEqual("upstream-harness", port_cli)

    def test_retro_cli_honors_quiet_mode(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            (proj / ".chaos-engine").mkdir(parents=True)
            env = {
                **os.environ,
                "CHAOS_ENGINE_STATE_DIR": str(base / "user-state"),
                "CHAOSENGINE_UI_MODE": "quiet",
            }
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(self.cli, "_project_root", return_value=proj):
                self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="s-quiet")
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = self.cli.main(["memories"])
                self.assertEqual(0, rc)
                self.assertEqual("", buf.getvalue())

                # Explicit --json still emits JSON even when quiet is set
                buf_json = io.StringIO()
                with contextlib.redirect_stdout(buf_json):
                    rc_json = self.cli.main(["memories", "--json"])
                self.assertEqual(0, rc_json)
                self.assertIn("memories", json.loads(buf_json.getvalue()))

    def test_run_learning_session_persists_pending_approval(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            (proj / ".chaos-engine").mkdir(parents=True)
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                draft = self.scratch.run_learning_session(proj, "s-learn", "Add pre-push size cap guard")
                self.assertTrue(draft.is_file())
                pending = self.ledger.list_pending(proj)
                self.assertTrue(any(p["title"] == "Add pre-push size cap guard" for p in pending))

    def test_reflection_receipt_bridges_into_retro_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            (proj / ".chaos-engine").mkdir(parents=True)
            sid = "s-bridge-laneb"
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state")}
            with mock.patch.dict(os.environ, env, clear=True):
                # Trigger a pending reflection checkpoint
                self.reflection.record_trigger(sid, "repeated-fingerprint", "fp-bridge-1")
                token = self.reflection._ensure_session_token(sid)
                self.assertTrue(token)
                receipt = {
                    "schemaVersion": self.reflection.SCHEMA_VERSION,
                    "taskId": "task-bridge",
                    "trigger": "repeated-fingerprint",
                    "failureFingerprints": ["fp-bridge-1"],
                    "failedAssumption": "assumed cache was invalidated on edit",
                    "approachesCompared": ["retry blind", "invalidate cache by mtime"],
                    "chosenExperiment": "pytest -q tests/scripts/test_retro_lane_b.py",
                    "changedApproach": "invalidate cache using file mtime before read",
                    "proofCommandOrCheck": "pytest -q",
                    "proofOutcome": "all 10 tests passed",
                    "durableDisposition": "nothing-durable",
                }
                recorded = self.reflection.record_receipt(sid, receipt, token, project=proj)
                self.assertEqual("reflection-receipt", recorded["kind"])

                # Verify persistent retro-ledger.json and behavioral-memories.json received it
                ep = self.ledger.show_episode(proj)["episode"]
                self.assertEqual(sid, ep["session_id"])
                mems = self.ledger.list_memories(proj, scope="workspace")
                self.assertTrue(any("invalidate cache using file mtime" in m.get("text", "") for m in mems))

    def test_stage_first_default_and_triage_apply_flow(self):
        triage = _load("ce_retro_triage_laneb", runtime_root(ROOT) / "retro_triage.py")
        render = _load("ce_retro_render_laneb", runtime_root(ROOT) / "retro_render.py")
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            proj = base / "repo"
            (proj / ".chaos-engine").mkdir(parents=True)
            env = {**os.environ, "CHAOS_ENGINE_STATE_DIR": str(base / "user-state"), "CHAOS_ENGINE_OFFLINE": "1"}
            with mock.patch.dict(os.environ, env, clear=True):
                res = self.ledger.ingest_retrospective(proj, SAMPLE_RETRO, session_id="s-stage-first")
                self.assertTrue(res["stage_only"])
                self.assertEqual([], res["memories"])
                self.assertEqual(3, len(res["staged_memories"]))
                # Zero silent mutation of durable ChaosBrain stores
                self.assertEqual([], self.ledger.list_memories(proj, scope="workspace"))
                self.assertFalse((proj / ".memory" / "events.jsonl").exists())
                self.assertFalse((proj / ".chaos-engine" / "retro" / "rules.json").exists())
                tpath = self.ledger._workspace_retro_dir(proj) / "pending-triage.json"
                self.assertTrue(tpath.is_file())
                pend_doc = json.loads((self.ledger._workspace_retro_dir(proj) / "pending-approvals.json").read_text(encoding="utf-8"))
                self.assertEqual(3, pend_doc["schema_version"])

                batch = triage.load_triage_batch(proj)
                self.assertGreaterEqual(batch["counts"]["pending"], 3)
                for mode in ("tty", "log", "json", "quiet"):
                    out = render.render_triage_card(batch, mode=mode)
                    if mode == "quiet":
                        self.assertEqual("", out)
                    elif mode == "tty":
                        self.assertIn("CHAOSENGINE RETRO TRIAGE", out)
                    else:
                        self.assertTrue(out.strip())

                # Apply with per-item override & drop (offline GH preserves pending-approvals until tracked & skips re-weight)
                ids = [it["id"] for it in batch["items"] if it["status"] == "pending"]
                applied = triage.apply_triage_decisions(proj, approve_ids=[ids[0]], overrides={ids[1]: "brain"}, drop_ids=ids[2:], offline=True)
                self.assertGreaterEqual(applied["brain_commits"], 1)
                self.assertTrue((proj / ".memory" / "events.jsonl").is_file())
                mems = self.ledger.list_memories(proj, scope="workspace")
                self.assertTrue(mems)
                if applied["offline_queued"]:
                    triage.apply_triage_decisions(proj, approve_ids=[applied["offline_queued"][0]["id"]], offline=True)
                    self.assertEqual(mems[0]["weight"], self.ledger.list_memories(proj, scope="workspace")[0]["weight"])


if __name__ == "__main__":
    unittest.main()


class AdversarialRetroLockTests(unittest.TestCase):
    def test_adv_reentrant_lock_and_duplicate_ingest_no_deadlock(self):
        import tempfile
        from pathlib import Path
        import importlib.util as _ilu
        def _load_mod(name, path):
            spec = _ilu.spec_from_file_location(name, str(Path(path).resolve()))
            mod = _ilu.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        aio = _load_mod("ce_adv_aio", Path("harness/runtime/atomic_io.py"))
        rl = _load_mod("ce_adv_rl", Path("harness/runtime/retro_ledger.py"))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "state.json"
            with aio.file_lock(p, timeout=2.0):
                with aio.file_lock(p, timeout=2.0):
                    p.write_text("ok", encoding="utf-8")
            self.assertEqual("ok", p.read_text(encoding="utf-8"))
            # Duplicate ingestion must not deadlock on wake_up_digest()
            msg = SAMPLE_RETRO
            r1 = rl.ingest_retrospective(Path(td), msg, session_id="s-dup")
            r2 = rl.ingest_retrospective(Path(td), msg, session_id="s-dup")
            self.assertFalse(r1.get("duplicate", False))
            self.assertTrue(r2.get("duplicate", False))
