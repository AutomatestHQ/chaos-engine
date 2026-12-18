"""Regression and boundary tests for #839, #840, and #842."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hooks import session_scratch  # noqa: E402
from runtime import ce_ui, dependencies, hosts, learning_session, pre_done_review, stores  # noqa: E402


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BOOTSTRAP = _load_module("ce_test_mega_bootstrap", ROOT / "installer" / "bootstrap.py")
INSTALL = _load_module("ce_test_mega_install", ROOT / "installer" / "install.py")


class Issue839PreDoneChecklistTests(unittest.TestCase):
    """#839: Verdict/Result columns, APPROVED/FIXED aliases, and decoupled checklist template."""

    def test_verdict_and_result_columns_with_approved_and_fixed_pass(self) -> None:
        for col, value in (("Verdict", "FIXED / PASS"), ("Result", "APPROVED")):
            report = (
                "# Adversarial Sign-off\n\n"
                f"| ID | {col} | Notes |\n"
                "| --- | --- | --- |\n"
                f"| R2-01 | {value} | Verified on head |\n\n"
                "## What's missing\n\n"
                "Nothing omitted — verified: full frame sheet checked.\n"
            )
            self.assertEqual([], pre_done_review.review(report, [ROOT]))

    def test_documented_template_in_video_checklist_passes_pre_done(self) -> None:
        doc = (HARNESS / "references" / "design-review-video-checklist.md").read_text(encoding="utf-8")
        match = re.search(
            r"### Canonical pre-done review report template\s+.*?```markdown\n(.*?)```",
            doc,
            re.S,
        )
        self.assertIsNotNone(match, "missing canonical markdown template section")
        template = match.group(1)
        self.assertEqual([], pre_done_review.review(template, [ROOT]))
        self.assertIn("Optional `design-skills` add-on commands", doc)
        self.assertIn("cap of 3 is a ceiling, not a quota", doc)
        self.assertIn("at most two sequential adversarial reviews", doc)

    def test_invalid_partitions_fail_closed(self) -> None:
        no_status_col = "| ID | Owner |\n| --- | --- |\n| R1 | ok |\n\n## What's missing\n\nverified: x\n"
        self.assertTrue(any("no status table" in item for item in pre_done_review.review(no_status_col)))

        missing_section = "| ID | Verdict |\n| --- | --- |\n| R1 | APPROVED |\n"
        self.assertTrue(any("no adversarial pass" in item for item in pre_done_review.review(missing_section)))

        bare_nothing = "| ID | Verdict |\n| --- | --- |\n| R1 | PASS |\n\n## What's missing\n\nNothing.\n"
        self.assertTrue(any("unverified adversarial pass" in item for item in pre_done_review.review(bare_nothing)))

    def test_negated_and_mixed_verdicts_and_gap_enforcement(self) -> None:
        for raw in (
            "NOT FIXED",
            "NOT APPROVED",
            "NOT YET FIXED",
            "NOT YET APPROVED",
            "NEVER FIXED",
            "FIXED / FAIL",
            "APPROVED / FAILED",
        ):
            self.assertEqual("failed", pre_done_review.norm(raw), raw)
        verdict_with_prose = (
            "| ID | Verdict | Notes |\n"
            "| --- | --- | --- |\n"
            "| R1 | APPROVED | ok |\n"
            "| R2 | FIXED | ok |\n\n"
            "Approved: 1. Fixed: 1.\n\n"
            "## What's missing\n\n"
            "Nothing omitted — verified: checked.\n"
        )
        self.assertEqual([], pre_done_review.review(verdict_with_prose, [ROOT]))
        verdict_blocked = "| ID | Result |\n| --- | --- |\n| R1 | BLOCKED |\n\n## What's missing\n\nverified: gap\n"
        findings = pre_done_review.review(verdict_blocked, [ROOT])
        self.assertTrue(any("uncited gap" in item for item in findings))
        self.assertTrue(any("no alternative" in item for item in findings))


class Issue840CrossRepoAndPdcaTests(unittest.TestCase):
    """#840: --deliverable-root / work_roots and delegated multi-agent PDCA tracking."""

    def test_deliverable_root_inspected_while_primary_stays_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            primary = base / "primary-readonly"
            primary.mkdir()
            deliverable = base / "deliverable-workspace"
            deliverable.mkdir()
            obs_good = {
                "project_root": str(primary),
                "deliverable_root": str(deliverable),
                "proofs": [{"id": "unit", "ran": True}],
            }
            self.assertEqual([], pre_done_review.mechanical_problems(obs_good))

            tests_dir = deliverable / "tests"
            tests_dir.mkdir()
            # assert-justified: intentional synthetic bad-test fixture verifying deliverable_root test-quality scan
            (tests_dir / "test_placeholder.py").write_text("def test_ok():\n    assert " + "True\n", encoding="utf-8")
            findings = pre_done_review.mechanical_problems(obs_good)
            self.assertTrue(findings, "expected test quality finding inside non-git deliverable_root")

            (tests_dir / "test_placeholder.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")
            obs_file = base / "obs.json"
            obs_file.write_text(
                json.dumps({"project_root": str(primary), "proofs": [{"id": "unit", "ran": True}]}),
                encoding="utf-8",
            )
            exit_code = pre_done_review.main(["--gate", str(obs_file), "--deliverable-root", str(deliverable)])
            self.assertEqual(0, exit_code)

    def test_deliverable_root_invalid_partitions_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            primary = base / "primary"
            primary.mkdir()
            regular_file = base / "not-a-dir.txt"
            regular_file.write_text("hi", encoding="utf-8")

            missing_findings = pre_done_review.mechanical_problems(
                {"project_root": str(primary), "deliverable_root": str(base / "does-not-exist")}
            )
            self.assertTrue(any("path missing or not a directory" in item for item in missing_findings))

            file_findings = pre_done_review.mechanical_problems(
                {"project_root": str(primary), "deliverable_root": str(regular_file)}
            )
            self.assertTrue(any("path missing or not a directory" in item for item in file_findings))

            empty_findings = pre_done_review.mechanical_problems(
                {"project_root": str(primary), "work_roots": []}
            )
            self.assertTrue(any("must not be empty" in item for item in empty_findings))

            obs_file = base / "obs.json"
            obs_file.write_text(json.dumps({"project_root": str(primary)}), encoding="utf-8")
            self.assertEqual(2, pre_done_review.main(["--gate", str(obs_file), "--deliverable-root", "   "]))

            valid_deliv = base / "valid-deliv"
            valid_deliv.mkdir()
            bad_combo = base / "bad-combo.json"
            bad_combo.write_text(
                json.dumps({"project_root": str(primary), "proofs": [{"id": "u", "ran": True}], "work_roots": []}),
                encoding="utf-8",
            )
            self.assertEqual(1, pre_done_review.main(["--gate", str(bad_combo), "--deliverable-root", str(valid_deliv)]))

    def test_pdca_round_recording_and_learning_session_aggregation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            sid = "pdca-session-840"
            deliverable = str(project / "work-out")
            session_scratch.record_pdca_round(
                project,
                sid,
                round_id="R1",
                role="reviewer",
                agent_id="rev-1",
                verdict="changes_requested",
                findings=["fix crop bounds"],
                head_sha="a" * 40,
                deliverable_root=deliverable,
            )
            session_scratch.record_pdca_round(
                project,
                sid,
                round_id="R2",
                role="implementer",
                agent_id="impl-1",
                verdict="fixed",
                deliverable_root=deliverable,
            )
            rc = learning_session.main(
                [
                    "record-round",
                    "--session-id",
                    sid,
                    "--round-id",
                    "R3",
                    "--role",
                    "reviewer",
                    "--verdict",
                    "approved",
                    "--agent-id",
                    "rev-2",
                    "--deliverable-root",
                    deliverable,
                    "--project",
                    str(project),
                ]
            )
            self.assertEqual(0, rc)

            summary = learning_session.aggregate_pdca_rounds(sid, project)
            self.assertEqual(3, summary["count"])
            self.assertEqual(["reviewer", "implementer"], summary["roles"])
            self.assertEqual(["rev-1", "impl-1", "rev-2"], summary["agents"])
            self.assertEqual([deliverable], summary["deliverableRoots"])
            self.assertTrue(summary["resolved"])
            self.assertEqual([], summary["openFindings"])

            prev_cwd = Path.cwd()
            try:
                os.chdir(project)
                receipt = learning_session.finalize(
                    sid,
                    disposition="issues-first",
                    extract_heuristics=False,
                    note=None,
                )
            finally:
                os.chdir(prev_cwd)
            self.assertIn("pdcaRounds", receipt)
            self.assertEqual(3, receipt["pdcaRounds"]["count"])
            self.assertTrue(receipt["pdcaRounds"]["resolved"])

            sid_open = "pdca-session-840-open"
            session_scratch.record_pdca_round(
                project, sid_open, round_id="R1", role="reviewer", verdict="changes_requested", findings=["fix A"]
            )
            session_scratch.record_pdca_round(
                project, sid_open, round_id="R1b", role="reviewer-2", verdict="changes_requested", findings=["fix B"]
            )
            session_scratch.record_pdca_round(
                project, sid_open, round_id="R2", role="implementer", verdict="fixed"
            )
            unresolved = learning_session.aggregate_pdca_rounds(sid_open, project)
            self.assertFalse(unresolved["resolved"])
            self.assertEqual(["fix A", "fix B"], unresolved["openFindings"])

            session_scratch.record_pdca_round(
                project, sid_open, round_id="R2b", role="implementer", verdict="approved"
            )
            self_approved = learning_session.aggregate_pdca_rounds(sid_open, project)
            self.assertFalse(self_approved["resolved"])
            self.assertEqual(["fix A", "fix B"], self_approved["openFindings"])

    def test_pdca_round_invalid_partitions_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with self.assertRaises(ValueError):
                session_scratch.record_pdca_round(project, "", round_id="R1", role="reviewer", verdict="approved")
            with self.assertRaises(ValueError):
                session_scratch.record_pdca_round(project, "s1", round_id="R1", role="reviewer", verdict="unknown")
            rc = learning_session.main(
                [
                    "record-round",
                    "--session-id",
                    "s1",
                    "--round-id",
                    "R1",
                    "--role",
                    "reviewer",
                    "--verdict",
                    "bogus",
                    "--project",
                    str(project),
                ]
            )
            self.assertEqual(2, rc)

    def test_948_subagent_enhancements_captured_and_grouped_by_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            sid = "pdca-enh-948"
            handoff_md = project / "handoff.md"
            handoff_md.write_text(
                "## Summary\nDone.\n\n## Enhancements\n"
                "- Inherit parent paid delegation receipts for :agent: children.\n"
                "### Details\n"
                "```sh\n# shell comment should not end section\n```\n"
                "- Ignore /home/mohab/secret/path/foo.py in _python_sources.\n"
                "\n## Next\nNone.\n",
                encoding="utf-8",
            )
            extracted = session_scratch.extract_enhancements_from_text(handoff_md.read_text(encoding="utf-8"))
            self.assertEqual(2, len(extracted))

            rc = learning_session.main(
                [
                    "record-round",
                    "--session-id",
                    sid,
                    "--round-id",
                    "R1",
                    "--role",
                    "implementer",
                    "--verdict",
                    "fixed",
                    "--agent-id",
                    "repo-worker-1",
                    "--target-repo",
                    "AutomatestHQ/chaos-engine",
                    "--enhancements-file",
                    str(handoff_md),
                    "--project",
                    str(project),
                ]
            )
            self.assertEqual(0, rc)
            rc2 = learning_session.main(
                [
                    "record-round",
                    "--session-id",
                    sid,
                    "--round-id",
                    "R2",
                    "--role",
                    "reviewer",
                    "--verdict",
                    "approved",
                    "--agent-id",
                    "adv-rev-1",
                    "--target-repo",
                    "AutomatestHQ/shaft",
                    "--enhancement",
                    "- Allow custom.properties preflight artifacts in merged worktree cleanup.",
                    "--project",
                    str(project),
                ]
            )
            self.assertEqual(0, rc2)

            plain_file = project / "plain-enh.txt"
            plain_file.write_text("- Line fallback without heading\n- **Bold** item\n", encoding="utf-8")
            rc3 = learning_session.main(
                [
                    "record-round",
                    "--session-id",
                    sid,
                    "--round-id",
                    "R3",
                    "--role",
                    "reviewer",
                    "--verdict",
                    "approved",
                    "--agent-id",
                    "adv-rev-2",
                    "--target-repo",
                    "AutomatestHQ/shaft",
                    "--enhancements-file",
                    str(plain_file),
                    "--project",
                    str(project),
                ]
            )
            self.assertEqual(0, rc3)

            session_scratch.append_note(
                project, sid, agent="child-observer", kind="prevention", text="Surface payload drift on SessionStart."
            )

            agg = learning_session.aggregate_subagent_enhancements(sid, project)
            # Deduplicated across pdca-rounds.jsonl & scrubbed notes.jsonl: 2 + 1 + 2 + 1 = 6.
            self.assertEqual(6, agg["count"])
            self.assertIn("AutomatestHQ/chaos-engine", agg["byRepo"])
            self.assertIn("AutomatestHQ/shaft", agg["byRepo"])
            self.assertEqual(2, len(agg["byRepo"]["AutomatestHQ/chaos-engine"]))
            self.assertEqual(
                [
                    "Allow custom.properties preflight artifacts in merged worktree cleanup.",
                    "Line fallback without heading",
                    "**Bold** item",
                ],
                agg["byRepo"]["AutomatestHQ/shaft"],
            )
            self.assertEqual(["Surface payload drift on SessionStart."], agg["byRepo"]["unscoped"])

            prev_cwd = Path.cwd()
            try:
                os.chdir(project)
                receipt = learning_session.finalize(
                    sid, disposition="issues-first", extract_heuristics=False, note=None
                )
            finally:
                os.chdir(prev_cwd)
            self.assertIn("enhancementsByRepo", receipt)
            self.assertIn("subagentEnhancements", receipt)
            self.assertEqual(6, len(receipt["subagentEnhancements"]))


class Issue842InstallerHangsAndFormattingTests(unittest.TestCase):
    """#842: Subprocess timeouts/DEVNULL, watchdogs, ticker/OSC 9;4, and report formatting."""

    def test_stores_git_uses_noninteractive_env_timeout_and_devnull(self) -> None:
        seen: dict[str, object] = {}

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            seen["kwargs"] = kwargs
            return subprocess.CompletedProcess(argv, 0, stdout="abc\n", stderr="")

        git_sub = stores._git.__globals__["subprocess"]
        with unittest.mock.patch.object(git_sub, "run", side_effect=fake_run):
            out = stores._git(ROOT, "fetch", "origin")
        self.assertEqual("abc", out)
        kw = seen["kwargs"]
        self.assertEqual(subprocess.DEVNULL, kw["stdin"])
        self.assertEqual(120, kw["timeout"])
        self.assertEqual("0", kw["env"]["GIT_TERMINAL_PROMPT"])
        self.assertEqual("never", kw["env"]["GCM_INTERACTIVE"])
        self.assertIn("BatchMode=yes", kw["env"]["GIT_SSH_COMMAND"])

        with unittest.mock.patch.object(git_sub, "run", side_effect=fake_run):
            stores._git(ROOT, "rev-parse", "HEAD")
        self.assertEqual(subprocess.DEVNULL, seen["kwargs"]["stdin"])
        self.assertNotIn("timeout", seen["kwargs"])

        with unittest.mock.patch.object(
            git_sub, "run", side_effect=subprocess.TimeoutExpired(["git"], 120)
        ):
            with self.assertRaisesRegex(RuntimeError, "timed out after 120s"):
                stores._git(ROOT, "fetch", "origin")

    def test_copy_install_prompt_closes_fds_and_handles_timeout(self) -> None:
        with unittest.mock.patch.object(
            BOOTSTRAP, "_clipboard_argv", return_value=["xclip", "-selection", "clipboard"]
        ):
            with unittest.mock.patch.object(
                BOOTSTRAP.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
            ) as mock_run:
                self.assertTrue(BOOTSTRAP.copy_install_prompt("hello", mode="native", stream=io.StringIO()))
            _, kwargs = mock_run.call_args
            self.assertEqual(subprocess.DEVNULL, kwargs["stdout"])
            self.assertEqual(subprocess.DEVNULL, kwargs["stderr"])
            self.assertEqual(5, kwargs["timeout"])

            with unittest.mock.patch.object(
                BOOTSTRAP.subprocess, "run", side_effect=subprocess.TimeoutExpired(["xclip"], 5)
            ):
                self.assertFalse(BOOTSTRAP.copy_install_prompt("hello", mode="native", stream=io.StringIO()))

    def test_host_cli_and_ce_ui_pass_devnull_when_using_subprocess_run(self) -> None:
        host_sub = hosts.client_command.__globals__["subprocess"]
        with unittest.mock.patch.object(
            host_sub, "run", return_value=subprocess.CompletedProcess([], 0, stdout="ok", stderr="")
        ) as mock_host:
            hosts.client_command("claude", ["plugin", "list"], ROOT, runner=host_sub.run)
            self.assertEqual(subprocess.DEVNULL, mock_host.call_args.kwargs["stdin"])

        grok_sub = hosts.grok_runtime_status.__globals__["subprocess"]
        with unittest.mock.patch.object(
            grok_sub, "run", return_value=subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        ) as mock_grok:
            hosts.grok_runtime_status(ROOT, executable="grok", runner=grok_sub.run)
            self.assertEqual(subprocess.DEVNULL, mock_grok.call_args.kwargs["stdin"])

        with unittest.mock.patch.object(
            ce_ui.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="", stderr="")
        ) as mock_ce:
            ce_ui.run_captured(["echo", "hi"], runner=ce_ui.subprocess.run)
            self.assertEqual(subprocess.DEVNULL, mock_ce.call_args.kwargs["stdin"])

    def test_wrapped_run_until_stalled_preserves_wall_clock_cap(self) -> None:
        seen_kwargs: dict[str, object] = {}

        class WrappedRunner:
            def __init__(self, inner):
                self.inner = inner

            def __call__(self, args, **kwargs):
                seen_kwargs.update(kwargs)
                return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")

        wrapped = WrappedRunner(dependencies.run_until_stalled)
        dependencies._run_account_command(
            ["python3", "-V"],
            ROOT,
            runner=wrapped,
            which=lambda _cmd, **_kw: sys.executable,
        )
        self.assertEqual(dependencies.ACCOUNT_COMMAND_TIMEOUT_SECONDS, seen_kwargs.get("wall_clock_seconds"))

    def test_repair_policy_overlay_passes_no_input_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = base / "proj"
            overlay = project / ".chaos-engine"
            overlay.mkdir(parents=True)
            source = project / "chaos-engine"
            source.mkdir(parents=True)
            (source / "install.py").write_text("# stub\n", encoding="utf-8")
            seen: dict[str, object] = {}

            def fake_runner(argv, **kwargs):
                seen["argv"] = argv
                return subprocess.CompletedProcess(argv, 0)

            match_mod = unittest.mock.Mock()
            match_mod.is_repository_checkout.return_value = True
            match_mod.nested_overlay_drift.return_value = False
            match_mod.published_commit_ahead_of_checkout.return_value = False
            match_mod.policy_hash_mismatches.side_effect = [["drift"], []]
            with unittest.mock.patch.object(INSTALL, "_overlay_match_module", return_value=match_mod), \
                    unittest.mock.patch.object(INSTALL, "linked_worktree_refusal", return_value=""), \
                    unittest.mock.patch.object(INSTALL, "stage_project_packs", return_value=None), \
                    unittest.mock.patch.object(INSTALL, "resolve_rematerialize_distribution", return_value="core"), \
                    unittest.mock.patch.object(
                        subprocess,
                        "run",
                        return_value=subprocess.CompletedProcess([], 0, stdout="a" * 40 + "\n", stderr=""),
                    ):
                INSTALL._repair_policy_overlay(project, runner=fake_runner)
            self.assertIn("--no-input", seen["argv"])

    def test_run_until_stalled_kills_on_wait_timeout(self) -> None:
        fake_proc = unittest.mock.Mock()
        fake_proc.pid = 424242
        fake_proc.poll.return_value = None
        fake_proc.wait.side_effect = [
            subprocess.TimeoutExpired(["cmd"], 10),
            subprocess.TimeoutExpired(["cmd"], 5),
        ]
        ns = stores.run_until_stalled.__globals__
        mock_stop = unittest.mock.Mock()
        with unittest.mock.patch.object(ns["subprocess"], "Popen", return_value=fake_proc), \
                unittest.mock.patch.dict(ns, {"stop_process_tree": mock_stop}), \
                unittest.mock.patch.object(ns["time"], "monotonic", side_effect=[0.0, 10.0]):
            with self.assertRaises(subprocess.TimeoutExpired) as ctx:
                stores.run_until_stalled(["slow"], max_wall_clock_seconds=4.0, capture_output=True)
        self.assertEqual(4.0, ctx.exception.timeout)
        mock_stop.assert_called_once_with(fake_proc)
        fake_proc.kill.assert_called_once()

    def test_user_scope_provision_failure_does_not_mark_complete(self) -> None:
        reporter = unittest.mock.Mock()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = root / "dependencies.json"
            spec.write_text("{}", encoding="utf-8")
            ctl = unittest.mock.Mock()
            ctl.load_specification.return_value = {}
            ctl.install_account_dependencies.side_effect = RuntimeError("boom")
            with unittest.mock.patch.dict(
                INSTALL._provision.__globals__,
                {"_dep_spec": lambda *_a: spec, "_dep_ctl": lambda *_a: ctl},
            ):
                with self.assertRaisesRegex(RuntimeError, "boom"):
                    INSTALL._provision(object(), root, root, root, {}, reporter, lambda _n: ())
            reporter.complete.assert_not_called()

    def test_format_install_report_single_next_width_folding_handoff_and_extra_hosts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_root = Path(tmp) / "very-long-user-state-root-path" / "nested" / "chaos"
            state_root.mkdir(parents=True)
            with unittest.mock.patch.object(
                BOOTSTRAP,
                "detect_install_hosts",
                return_value=[("claude", "claude", False), ("codex", "codex", False)],
            ):
                user_report = BOOTSTRAP.format_install_report(
                    project=Path(tmp),
                    doctor_status="healthy",
                    healthy=2,
                    total=2,
                    commit="a" * 40,
                    clients={"cursor": {"status": "healthy"}, "opencode": {"status": "healthy"}},
                    repository="ShaftHQ/chaos-engine",
                    source_label="ShaftHQ/chaos-engine@main",
                    elapsed="00:02",
                    extra_blocks=["Overlay handoff", "Core is installed. Owned overlay bytes diverge."],
                    color=True,
                    intensity=True,
                    unicode=True,
                    width=60,
                    hyperlinks=True,
                    show_receipt_lines=False,
                    scope="user",
                    state_root=state_root,
                    coexistence="project-wins",
                )
        self.assertEqual(1, len(re.findall(r"(?m)^\s*(?:\x1b\[[0-9;]*m)*Next(?:\x1b\[[0-9;]*m)*\s*$", user_report)))
        self.assertNotIn(".chaos-engine/install.py", user_report)
        self.assertIsNone(re.search(r"(?<!\x1b)\[2m", user_report))
        self.assertIsNone(re.search(r"(?<!\x1b)\]8;;", user_report))
        self.assertIn("cursor (active)", user_report)
        self.assertIn("opencode (active)", user_report)
        self.assertIn("project install wins over the user layer", " ".join(user_report.split()))
        self.assertIn("  \x1b[33mOverlay handoff\x1b[0m", user_report)
        self.assertIn("  Core is installed.", user_report)
        for line in user_report.splitlines():
            visible = BOOTSTRAP.strip_ansi_and_controls(line)
            if not BOOTSTRAP.line_may_exceed_width(line):
                self.assertLessEqual(len(visible), 60, line)

        with unittest.mock.patch.object(
            BOOTSTRAP,
            "detect_install_hosts",
            return_value=[("claude", "claude", False), ("codex", "codex", False)],
        ):
            empty_report = BOOTSTRAP.format_install_report(
                project=Path(tmp),
                doctor_status="healthy",
                healthy=1,
                total=1,
                commit="b" * 40,
                clients={},
                repository="ShaftHQ/chaos-engine",
                source_label="ShaftHQ/chaos-engine@main",
                elapsed="00:01",
                scope="project",
            )
        self.assertEqual(1, len(re.findall(r"(?m)^\s*Next\s*$", empty_report)))

    def test_reporter_non_cursor_heartbeat_and_osc94_clear(self) -> None:
        class TtyStream(io.StringIO):
            def isatty(self) -> bool:
                return True

        pipe = io.StringIO()
        clock_vals = iter([10.0, 10.0, 30.0, 30.0]).__next__
        rep = BOOTSTRAP.InstallReporter(stream=pipe, clock=clock_vals, environ={"TERM": "xterm"})
        with unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            rep.start("Provision dependencies", remaining=())
        with rep._lock:
            rep._heartbeat_locked()
        rep.close()
        self.assertIn("... working (Provision dependencies, +00:20)", pipe.getvalue())

        tty = TtyStream()
        env = {"TERM": "xterm", "COLUMNS": "80", "NO_COLOR": "1"}
        tty_rep = BOOTSTRAP.InstallReporter(stream=tty, clock=lambda: 1.0, environ=env)
        with unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start", lambda self: None):
            tty_rep.start("Resolve source", remaining=())
            tty_rep.close()
        self.assertIn("\x1b]9;4;1;50\x07", tty.getvalue())
        self.assertIn("\x1b]9;4;0\x07", tty.getvalue())

    def test_shell_scripts_include_timeouts_and_aligned_card_colons(self) -> None:
        sh_text = (ROOT / "install.sh").read_text(encoding="utf-8")
        ps1_raw = (ROOT / "install.ps1").read_bytes()
        ps1_text = ps1_raw.decode("utf-8")
        self.assertFalse(ps1_raw.startswith(b"\xef\xbb\xbf"), "install.ps1 must not have UTF-8 BOM")
        self.assertIn("--connect-timeout 15 --max-time 120", sh_text)
        self.assertIn("--timeout=30 --tries=3", sh_text)
        self.assertIn('  Hosts  : $_ce_hosts', sh_text)
        self.assertIn('  Host   : $_ce_detected', sh_text)
        self.assertIn('  Preview: ', sh_text)
        self.assertEqual(6, sh_text.count('  Next   : '))
        self.assertNotIn('  Next  :', sh_text)
        self.assertIn('"--connect-timeout", "15", "--max-time", "120"', ps1_text)
        self.assertIn("--disable-interactivity", ps1_text)

    def test_narrow_color_report_wraps_scope_and_action_without_truncating_or_trailing_spaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_root = Path(tmp) / "very-long-user-state-root-path" / "nested" / "chaos"
            state_root.mkdir(parents=True)
            with unittest.mock.patch.object(
                BOOTSTRAP,
                "detect_install_hosts",
                return_value=[("codex", "Codex", True)],
            ):
                narrow = BOOTSTRAP.format_install_report(
                    project=Path(tmp),
                    doctor_status="healthy",
                    healthy=2,
                    total=2,
                    commit="c" * 40,
                    clients={"codex": {"status": "healthy"}},
                    repository="ShaftHQ/chaos-engine",
                    source_label="ShaftHQ/chaos-engine@main",
                    elapsed="00:02",
                    color=True,
                    intensity=True,
                    unicode=True,
                    width=50,
                    probes={"codex": {"status": "configured"}},
                    hyperlinks=False,
                    show_receipt_lines=False,
                    scope="user",
                    state_root=state_root,
                )
        self.assertIn(".codex/hooks.json", " ".join(narrow.split()))
        self.assertIn("active in every folder", " ".join(narrow.split()))
        self.assertNotIn(" \x1b[0m\n", narrow)
        for line in narrow.splitlines():
            visible = BOOTSTRAP.strip_ansi_and_controls(line)
            if not BOOTSTRAP.line_may_exceed_width(line):
                self.assertLessEqual(len(visible), 50, line)

        log_narrow = BOOTSTRAP.format_install_report(
            project=Path("/tmp/some/very/long/project/path/for/receipt"),
            doctor_status="healthy",
            healthy=5,
            total=5,
            commit="d" * 40,
            clients={"claude": {"status": "healthy"}},
            repository="ShaftHQ/chaos-engine",
            source_label="ShaftHQ/chaos-engine@main",
            elapsed="00:02",
            color=True,
            intensity=True,
            unicode=True,
            width=50,
            show_receipt_lines=True,
        )
        plain_log_narrow = BOOTSTRAP.strip_ansi_and_controls(log_narrow)
        self.assertIn("5/5 components healthy", " ".join(plain_log_narrow.split()))
        self.assertIn("install-trace.json", "".join(plain_log_narrow.split()))
        for line in log_narrow.splitlines():
            visible = BOOTSTRAP.strip_ansi_and_controls(line)
            if not BOOTSTRAP.line_may_exceed_width(line):
                self.assertLessEqual(len(visible), 50, line)

    def test_begin_download_restarts_finished_heartbeat_thread(self) -> None:
        pipe = io.StringIO()
        rep = BOOTSTRAP.InstallReporter(stream=pipe, clock=lambda: 1.0, environ={"TERM": "xterm"})
        dead = unittest.mock.Mock()
        dead.is_alive.return_value = False
        rep._thread = dead
        with unittest.mock.patch.object(BOOTSTRAP.threading.Thread, "start"):
            rep.begin_download(1024, detail="fetching")
        self.assertIsNot(dead, rep._thread)
        rep.close()
