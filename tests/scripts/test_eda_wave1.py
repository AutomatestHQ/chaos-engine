"""Offline unit & integration tests for EDA Wave 1 (#1058-#1061)."""
from __future__ import annotations
import contextlib, dataclasses, io, json, random, sys, tempfile, threading, unittest
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "harness"))
from runtime import context_rot, envelope_contracts as ec, wal_journal as wj  # noqa: E402

class ScriptedModelDouble:
    """Zero-key turn matcher that fails loudly on prompt drift (#1061)."""
    def __init__(self, rules: Sequence[Mapping[str, Any]], *, sleep_fn: Callable[[float], None] | None = None) -> None:
        self._rules, self._used, self._turns, self._sleep = [dict(r) for r in rules], [0] * len(rules), 0, sleep_fn

    def respond(self, messages: Sequence[Mapping[str, str]], *, model: str = "") -> str:
        full = "\n".join(str(m.get("content", "")) for m in messages)
        last = str(messages[-1].get("content", "")) if messages else ""
        for i, r in enumerate(self._rules):
            if (r.get("times") is not None and self._used[i] >= int(r["times"])) or (r.get("model") and r["model"] != model): continue
            if (r.get("opening") is True and self._turns != 0) or (r.get("after_opening") is True and self._turns == 0): continue
            if (r.get("contains") and r["contains"] not in full) or (r.get("last_contains") and r["last_contains"] not in last): continue
            self._used[i] += 1; self._turns += 1
            if float(r.get("delay_seconds", 0.0)) > 0 and self._sleep is not None: self._sleep(float(r["delay_seconds"]))
            return str(r["reply"])
        raise AssertionError(f"unmatched prompt drift: model={model!r} last={last!r}")

@dataclasses.dataclass
class _In:
    task_id: str; attempt: int; note: str | None = None

@dataclasses.dataclass
class _Out:
    task_id: str; verdict: str; note: str | None = None

@dataclasses.dataclass
class _BadDef:
    task_id: str; verdict: str = "pass"

class WalJournalTest(unittest.TestCase):
    def test_atomic_commit_cas_cqrs_effects_and_nothing_lost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = wj.open_journal(Path(tmp) / "l.sqlite3")
            try:
                self.assertTrue(wj.reserve_aggregate(conn, "a1", "r1"))
                self.assertEqual(wj.query_committed_view(conn), [])
                res = wj.commit_activation_atomic(conn, namespace="ce.l", aggregate_key="a1", event_id="e1", request_event_id="r1", expected_version=0, new_state={"s": "ok"}, outbox=[{"event_type": "t.done", "payload": {"k": 1}}])
                oid = wj.derived_event_id("chaos-engine", "e1", "t.done", 0)
                self.assertFalse(res["duplicate"])
                self.assertEqual(res["version"], 1)
                self.assertEqual(res["outbox_ids"], [oid])
                self.assertTrue(wj.commit_activation_atomic(conn, namespace="ce.l", aggregate_key="a1", event_id="e1", new_state={"s": "x"})["duplicate"])
                with self.assertRaises(wj.StaleVersionError): wj.commit_activation_atomic(conn, namespace="ce.l", aggregate_key="a1", event_id="e2", expected_version=0, new_state={})
                view = wj.query_committed_view(conn)
                self.assertEqual(len(view), 1)
                self.assertEqual(view[0]["state"], {"s": "ok"})
                self.assertEqual(wj.query_committed_view(conn, after_seq=view[0]["commit_seq"]), [])
                self.assertEqual(wj.commit_activation_atomic(conn, namespace="ce.o", aggregate_key="a1", event_id="e1", expected_version=1, new_state={"s": "2"})["version"], 2)
                dig = wj.tool_call_digest("git_commit", {"m": "ok"})
                self.assertFalse(wj.begin_mutating_effect(conn, "act", 1, dig)["replay"])
                with self.assertRaises(wj.AmbiguousEffectError): wj.begin_mutating_effect(conn, "act", 1, dig)
                with self.assertRaises(AssertionError): wj.assert_nothing_lost(conn)
                wj.complete_mutating_effect(conn, "act", 1, dig, "sha:1")
                rep = wj.begin_mutating_effect(conn, "act", 1, dig)
                self.assertTrue(rep["replay"])
                self.assertEqual(rep["result_digest"], "sha:1")
                self.assertTrue(wj.mark_outbox_dispatched(conn, oid))
                self.assertEqual(wj.assert_nothing_lost(conn, require_dispatched=True)["outbox_events"], 1)
            finally: conn.close()

    def test_atomic_rollback_and_cas_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = wj.open_journal(Path(tmp) / "l.sqlite3")
            try:
                with self.assertRaises(KeyError): wj.commit_activation_atomic(conn, namespace="ce", aggregate_key="ar", event_id="er", new_state={"x": 1}, outbox=[{"payload": {}}])
                self.assertEqual(wj.query_committed_view(conn), [])
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM handled_events").fetchone()[0], 0)
            finally: conn.close()
        sleeps, tries = [], 0
        def flaky() -> str:
            nonlocal tries; tries += 1
            if tries < 3: raise wj.StaleVersionError("race")
            return "ok"
        self.assertEqual(wj.run_with_cas_retry(flaky, sleep_fn=sleeps.append, rng=random.Random(0)), "ok")
        self.assertEqual(len(sleeps), 2)
        with self.assertRaises(wj.StaleVersionError): wj.run_with_cas_retry(lambda: (_ for _ in ()).throw(wj.StaleVersionError("x")), max_retries=2, sleep_fn=lambda _: None)

class EnvelopeContractsTest(unittest.TestCase):
    def test_tolerant_in_strict_out_and_code_answers(self) -> None:
        p = ec.read_tolerantly(_In, {"task_id": "t1", "attempt": 2, "extra": 9})
        self.assertEqual((p.task_id, p.attempt, p.note), ("t1", 2, None))
        with self.assertRaises(ec.EnvelopeContractError): ec.read_tolerantly(_In, {"task_id": "t1", "attempt": True})
        with self.assertRaises(ec.EnvelopeContractError): ec.read_tolerantly(_In, {"task_id": "t1"})
        self.assertEqual(ec.validate_strict_outbound(_Out("t1", "pass")).verdict, "pass")
        with self.assertRaises(ec.EnvelopeContractError): ec.validate_strict_outbound(_BadDef("t1"))
        self.assertIsNone(ec.require_answer(None, code_answers=True))
        for bad in (None, " ", {}, {"n": "x"}):
            with self.assertRaises(ec.NoAnswerError): ec.require_answer(bad, code_answers=False, required_keys=("verdict",))
        self.assertEqual(ec.require_answer({"verdict": "ok"}, code_answers=False, required_keys=("verdict",)), {"verdict": "ok"})

    def test_credential_strip_causation_quarantine_and_lanes(self) -> None:
        raw = {"event_id": "e1", "IdentityToken": "s", "Authorization": "B", "X-API-Key": "k", "n": [{"cookie": "c", "access_token": "a", "api_key": "b", "ok": 1}]}
        self.assertEqual(ec.strip_envelope_credentials(raw), {"event_id": "e1", "n": [{"ok": 1}]})
        self.assertIn("Authorization", raw)
        self.assertEqual(ec.check_causation_budget({"event_id": "e2", "causation_depth": 1, "causation_chain": ["e1"]}), 2)
        with self.assertRaises(ec.CausationBudgetError): ec.check_causation_budget({"event_id": "e1", "causation_depth": 2, "causation_chain": ["e1", "e2"]})
        with self.assertRaises(ec.CausationBudgetError): ec.check_causation_budget({"event_id": "e9", "causation_depth": 8}, max_hops=8)
        with tempfile.TemporaryDirectory() as tmp:
            qp, ap = Path(tmp) / "q.jsonl", Path(tmp) / "a.json"
            with self.assertRaises(ValueError): ec.quarantine_event(qp, raw, reason="r", attempts=1, max_attempts=None)  # type: ignore[arg-type]
            with self.assertRaises(ValueError): ec.KeyedLanes(max_attempts=None)  # type: ignore[arg-type]
            lanes, order, entered, release = ec.KeyedLanes(4, max_attempts=2, attempts_path=ap), [], threading.Event(), threading.Event()
            def first() -> None: order.append("a"); entered.set(); release.wait(2.0); order.append("b")
            t1 = threading.Thread(target=lambda: lanes.submit("k1", "1", first))
            t2 = threading.Thread(target=lambda: lanes.submit("k1", "2", lambda: order.append("c")))
            t1.start(); self.assertTrue(entered.wait(2.0)); t2.start(); release.set(); t1.join(2.0); t2.join(2.0)
            self.assertEqual(order, ["a", "b", "c"])
            for _ in range(2):
                with self.assertRaises(RuntimeError): lanes.submit("k2", "p", lambda: (_ for _ in ()).throw(RuntimeError("boom")), quarantine_path=qp, envelope=raw)
            rows = [json.loads(x) for x in qp.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertNotIn("Authorization", rows[0]["envelope"])
            with self.assertRaises(ec.EnvelopeContractError): ec.KeyedLanes(2, max_attempts=2, attempts_path=ap).submit("k2", "p", lambda: "x", quarantine_path=qp)

    def test_r1_security_and_lane_regressions(self) -> None:
        import math, os, stat
        # Expanded credential key stripping & inline Bearer/Basic/URL userinfo redaction
        dirty = {
            "identity_token": "a", "token": "b", "secret": "c", "client_secret": "d",
            "password": "e", "passwd": "f", "private_key": "g", "refresh_token": "h",
            "id_token": "i", "session_token": "j", "set_cookie": "k",
            "proxy_authorization": "l", "x_auth_token": "m",
            "hdr": "Bearer secret.jwt.tok", "basic": "Basic dXNlcjpwYXNz",
            "url": "https://user:pass@example.test/api", "ok": "keep",
        }
        cleaned = ec.strip_envelope_credentials(dirty)
        self.assertEqual(set(cleaned), {"hdr", "basic", "url", "ok"})
        self.assertNotIn("secret.jwt.tok", cleaned["hdr"])
        self.assertNotIn("dXNlcjpwYXNz", cleaned["basic"])
        self.assertNotIn("user:pass", cleaned["url"])
        self.assertEqual(cleaned["ok"], "keep")
        # Strict container origin & finite float matching
        @dataclasses.dataclass
        class _Typed:
            items: list[int]
            score: float
        with self.assertRaises(ec.EnvelopeContractError): ec.read_tolerantly(_Typed, {"items": (1, 2), "score": 1.0})
        with self.assertRaises(ec.EnvelopeContractError): ec.read_tolerantly(_Typed, {"items": [1, 2], "score": math.nan})
        with self.assertRaises(ec.EnvelopeContractError): ec.read_tolerantly(_Typed, {"items": [1, 2], "score": math.inf})
        self.assertEqual(ec.read_tolerantly(_Typed, {"items": [1, 2], "score": 0.5}).items, [1, 2])
        # CLI invalid JSON exits 2
        err = io.StringIO()
        with contextlib.redirect_stderr(err): rc = ec.main(["strip", "{bad"])
        self.assertEqual(rc, 2)
        # KeyedLanes: no cross-key starvation when key A queues behind max_in_flight=1, idle lock pruning, corrupt state recovery
        with tempfile.TemporaryDirectory() as tmp:
            ap = Path(tmp) / "corrupt.json"
            ap.write_text("{corrupt", encoding="utf-8")
            lanes = ec.KeyedLanes(1, max_attempts=2, attempts_path=ap)
            a1_in, a1_rel, b_done = threading.Event(), threading.Event(), threading.Event()
            t_a1 = threading.Thread(target=lambda: lanes.submit("A", "1", lambda: (a1_in.set(), a1_rel.wait(2.0))))
            t_a2 = threading.Thread(target=lambda: lanes.submit("A", "2", lambda: None))
            t_b1 = threading.Thread(target=lambda: lanes.submit("B", "1", b_done.set))
            t_a1.start(); self.assertTrue(a1_in.wait(2.0))
            t_a2.start(); t_b1.start()
            a1_rel.set()
            t_a1.join(2.0); t_a2.join(2.0); t_b1.join(2.0)
            self.assertTrue(b_done.is_set())
            self.assertEqual(lanes._locks, {})
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(ap.stat().st_mode) & 0o077, 0)

class ContextRotEdaTest(unittest.TestCase):
    def test_num_ctx_cliff_pareto_routing_and_cli(self) -> None:
        self.assertTrue(context_rot.preflight_context_budget(input_chars=34_649, model_context_window=32_768, reserved_output_tokens=16_000)["ok"])
        p33 = context_rot.preflight_context_budget(input_chars=35_732, model_context_window=32_768, reserved_output_tokens=16_000)
        self.assertFalse(p33["ok"])
        self.assertEqual(p33["reason"], "context-window-exceeded")
        cot = context_rot.preflight_context_budget(input_chars=1000, model_context_window=32_768, reserved_output_tokens=2000, reasoning_enabled=True, reasoning_budget_tokens=1500)
        self.assertFalse(cot["ok"])
        self.assertEqual(cot["reason"], "reasoning-output-starvation")
        cands = [{"id": "a", "q": 9, "c": 2}, {"id": "b", "q": 7, "c": 4}, {"id": "c", "q": 9, "c": 2}, {"id": "d", "q": 6, "c": 1}]
        self.assertEqual([x["id"] for x in context_rot.prune_pareto_dominated(cands, [("q", "max"), ("c", "min")])], ["a", "c", "d"])
        self.assertTrue(context_rot.route_capability_tier(task_shape="extraction", option_count=1, model_params_b=4.0)["allowedLocal"])
        self.assertFalse(context_rot.route_capability_tier(task_shape="extraction", option_count=8)["allowedLocal"])
        self.assertFalse(context_rot.route_capability_tier(task_shape="stateful-replanning")["allowedLocal"])
        self.assertFalse(context_rot.route_capability_tier(task_shape="classification", model_params_b=9.0)["allowedLocal"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): rc = context_rot.main(["preflight", "--chars", "35732", "--window", "32768", "--reserve-output", "16000"])
        self.assertEqual(rc, 2)
        self.assertFalse(json.loads(buf.getvalue())["ok"])

    def test_r1_context_rot_and_wal_regressions(self) -> None:
        import math
        # Reject bool, NaN, inf, negative reasoning budget
        for bad in (True, False, -1, 1.5, math.nan, math.inf):
            with self.assertRaises(ValueError): context_rot.estimate_tokens(bad)  # type: ignore[arg-type]
        for bad_tpc in (True, 0, -1, math.nan, math.inf):
            with self.assertRaises(ValueError): context_rot.estimate_tokens("abc", tok_per_char=bad_tpc)  # type: ignore[arg-type]
        for kw in ({"reasoning_budget_tokens": -1}, {"reasoning_budget_tokens": True}, {"model_context_window": False}):
            with self.assertRaises(ValueError): context_rot.preflight_context_budget(input_chars=10, **kw)  # type: ignore[arg-type]
        # Route fails closed on >4B even when VRAM > 4740, and on invalid VRAM <= 0 / > 4740
        self.assertFalse(context_rot.route_capability_tier(task_shape="classification", model_params_b=9.0, local_vram_mib=8192)["allowedLocal"])
        self.assertFalse(context_rot.route_capability_tier(task_shape="extraction", local_vram_mib=0)["allowedLocal"])
        self.assertFalse(context_rot.route_capability_tier(task_shape="extraction", local_vram_mib=-1)["allowedLocal"])
        self.assertFalse(context_rot.route_capability_tier(task_shape="extraction", local_vram_mib=True)["allowedLocal"])  # type: ignore[arg-type]
        self.assertFalse(context_rot.route_capability_tier(task_shape="extraction", local_vram_mib=8192)["allowedLocal"])
        # Pareto drops non-finite rows
        cands = [{"id": "nan", "q": math.nan, "c": 1}, {"id": "inf", "q": math.inf, "c": 1}, {"id": "ok", "q": 5, "c": 2}]
        self.assertEqual([x["id"] for x in context_rot.prune_pareto_dominated(cands, [("q", "max"), ("c", "min")])], ["ok"])
        # WAL busy_timeout set before journal_mode=WAL & main() closes connection cleanly
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "m.sqlite3"
            conn = wj.open_journal(db)
            conn.close()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf): self.assertEqual(wj.main(["verify", str(db)]), 0)
            self.assertEqual(json.loads(buf.getvalue())["committed_aggregates"], 0)

class ScriptedDoubleE2ETest(unittest.TestCase):
    def test_zero_key_scripted_flow_and_drift_failure(self) -> None:
        delays: list[float] = []
        dbl = ScriptedModelDouble([{"model": "l4", "opening": True, "contains": "t1", "reply": '{"verdict":"ok"}', "times": 1, "delay_seconds": 0.05}, {"model": "fr", "after_opening": True, "last_contains": "rev", "reply": '{"verdict":"ship"}'}], sleep_fn=delays.append)
        with tempfile.TemporaryDirectory() as tmp:
            conn = wj.open_journal(Path(tmp) / "e.sqlite3")
            try:
                ec.require_answer(json.loads(dbl.respond([{"content": "t1"}], model="l4")), code_answers=False, required_keys=("verdict",))
                out = ec.validate_strict_outbound(_Out("t1", json.loads(dbl.respond([{"content": "c"}, {"content": "rev"}], model="fr"))["verdict"]))
                wj.commit_activation_atomic(conn, namespace="ce.e", aggregate_key="t1", event_id="ev1", new_state=dataclasses.asdict(out))
                self.assertEqual(wj.assert_nothing_lost(conn)["committed_aggregates"], 1)
            finally: conn.close()
        self.assertEqual(delays, [0.05])
        with self.assertRaises(AssertionError): dbl.respond([{"content": "drift"}], model="fr")

if __name__ == "__main__":
    unittest.main()
