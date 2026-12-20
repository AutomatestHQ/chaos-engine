"""UI delivery route: lessons from a real UI-polish delivery bound to the portable overlay.

Each assertion pins one generalized lesson so a later edit that drops or
qualifies it fails here, on every host, instead of living in one agent's memory.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import execution_workflows_corpus, ensure_import_path, manifest_path, harness_root, references_root, skills_root  # noqa: E402
ensure_import_path(ROOT)
SOURCE = ROOT
UI = references_root(SOURCE) / "ui-delivery.md"
ROUTER = skills_root(SOURCE) / "chaos-engine/route-table.md"
LEVEL1 = references_root(SOURCE) / "level-1-catalog.md"
INDEX = manifest_path(SOURCE, "harness-index.json")
PORTABLE_ROUTING = harness_root(SOURCE) / "profiles/portable/references/routing.md"
TASK_ISOLATION = references_root(SOURCE) / "execution-workflows.md"
DELEGATION = references_root(SOURCE) / "execution-workflows.md"
HEAL = references_root(SOURCE) / "heal-route.md"
UI_MAX_BYTES = 4096
VIEWPORTS = ("390x844", "768x1024", "1440x900", "2560x1440", "3840x2160")


def compact(path: Path) -> str:
    return re.sub(r"\s+", " ", path.read_text(encoding="utf-8"))


def section(text: str, heading: str) -> str:
    match = re.search(rf"(?ms)^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text)
    if match is None:
        raise AssertionError(f"missing section: {heading}")
    return re.sub(r"\s+", " ", match.group(1))


class UiDeliveryRoutingTests(unittest.TestCase):
    def test_router_routes_ui_work_to_the_reference(self):
        self.assertIn("harness-index.json", ROUTER.read_text(encoding="utf-8"))
        entries = {entry["name"]: entry for entry in json.loads(INDEX.read_text(encoding="utf-8"))["entries"]}
        self.assertEqual("route", entries["ui-delivery"]["kind"])
        self.assertEqual("references/ui-delivery.md", entries["ui-delivery"]["path"])
        self.assertIn("user-visible UI", entries["ui-delivery"]["description"])
        self.assertTrue(UI.is_file())

    def test_level1_index_and_portable_profile_reach_the_reference(self):
        self.assertIn("harness-index.json", LEVEL1.read_text(encoding="utf-8"))
        self.assertIn("brain catalog", LEVEL1.read_text(encoding="utf-8"))
        entries = {entry["name"]: entry for entry in json.loads(INDEX.read_text(encoding="utf-8"))["entries"]}
        self.assertEqual("route", entries["ui-delivery"]["kind"])
        self.assertEqual("references/ui-delivery.md", entries["ui-delivery"]["path"])
        self.assertIn("user-visible UI", compact(PORTABLE_ROUTING))
        self.assertIn("(../../../references/ui-delivery.md)", PORTABLE_ROUTING.read_text(encoding="utf-8"))

    def test_plugin_mirror_ships_the_reference(self):
        sys.path.insert(0, str(ROOT))
        from scripts.ci.assemble_chaos_engine_plugin import assemble

        temp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, temp, True)
        assemble(ROOT, temp / "package")
        self.assertEqual(UI.read_bytes(), (temp / "package/references/ui-delivery.md").read_bytes())


class UiDeliveryLessonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = UI.read_text(encoding="utf-8")
        cls.text = compact(UI)

    def test_reference_stays_lean(self):
        self.assertLessEqual(len(UI.read_bytes()), UI_MAX_BYTES)

    def test_visual_matrix_covers_every_viewport_theme_and_scroll_sweep(self):
        matrix = section(self.raw, "Visual matrix")
        for viewport in VIEWPORTS:
            with self.subTest(viewport=viewport):
                self.assertIn(viewport, matrix)
        self.assertIn("every theme", matrix)
        self.assertIn("before and after", matrix)
        self.assertIn("from 320 to 3840 for horizontal scroll", matrix)
        self.assertIn("2560 and 3840 are required", matrix)
        for check in ("empty regions", "crowding", "nav readability"):
            self.assertIn(check, matrix)

    def test_tests_must_be_seen_red_against_the_base_build(self):
        red = section(self.raw, "Red, then green")
        self.assertIn("against a build of the base branch first", red)
        self.assertIn("must fail for the stated reason", red)
        self.assertIn("A test never seen red is not evidence", red)

    def test_empty_space_is_measured_not_eyeballed(self):
        measure = section(self.raw, "Measure, do not eyeball")
        for token in ("scrollWidth <= innerWidth", "getBoundingClientRect()", "empty-cell counts", "never replace an assertion"):
            self.assertIn(token, measure)

    def test_best_practice_research_is_cited_and_mapped(self):
        plan = section(self.raw, "Plan")
        for source in ("NN/g", "WCAG 2.2", "Baymard", "web.dev", "MDN"):
            self.assertIn(source, plan)
        self.assertIn("concrete change or to existing compliance", plan)
        self.assertIn("(deep-research.md)", self.raw)

    def test_test_contract_change_is_narrowed_and_proven(self):
        contract = section(self.raw, "Test-contract changes")
        self.assertIn("narrow it to the real invariant", contract)
        self.assertIn("Never delete it", contract)
        self.assertIn("still fails on the original bad case", contract)
        self.assertIn("`Test contract changes`", contract)

    def test_ci_coverage_gap_is_detected_and_disclosed(self):
        plan = section(self.raw, "Plan")
        report = section(self.raw, "PR body and report")
        self.assertIn('rg -n "pull_request|playwright|e2e" .github/workflows', plan)
        self.assertIn("CI coverage gap", plan)
        self.assertIn("PR CI green does not cover `<surface>`", report)
        self.assertIn("attach the local run", report)

    def test_adversarial_review_is_mandatory_and_cheap(self):
        review = section(self.raw, "Review")
        self.assertIn("is mandatory when a UI PR changes a test contract", review)
        self.assertIn("Time pressure is not a skip reason", review)
        self.assertIn("delivery-cycle", review)
        self.assertNotIn("one reviewer, one round", review)
        # Qualifying the rule is a mutation too: no escape hatch may be appended.
        for hedge in ("unless", "optional", "if time", "when possible"):
            self.assertNotIn(hedge, review.casefold())
        delegation = re.sub(r"\s+", " ", execution_workflows_corpus(SOURCE))
        self.assertIn("two independent adversarial reviews", delegation)
        self.assertIn("never skips this pair", delegation)
        self.assertIn("ui-delivery.md)", delegation)

    def test_manual_deploy_is_named_after_merge(self):
        report = section(self.raw, "PR body and report")
        self.assertIn("`Post-merge deploy`", report)
        self.assertIn("gh workflow run <file> --ref <default>", report)

    def test_consumer_repository_delivery_uses_a_separate_worktree(self):
        report = section(self.raw, "PR body and report")
        self.assertIn("(workflows/04-worker-keep-alive-keep-alive.md#task-isolation)", report)
        isolation = re.sub(r"\s+", " ", execution_workflows_corpus(SOURCE))
        self.assertIn("consumer repository", isolation)
        self.assertIn("uses a separate worktree by default", isolation)
        self.assertIn("git worktree add <path> -b <branch> origin/<default>", isolation)
        for path in (".chaos-engine/", ".claude/", ".grok/", ".mcp.json", "AGENTS.md", ".gitignore"):
            self.assertIn(path, isolation)
        self.assertIn("`git status --porcelain` lists only task files", isolation)

    def test_wide_tables_scroll_in_a_named_focusable_region_not_the_page(self):
        # #6246: WCAG 2.2 1.4.10 exempts only the table; 2.1.1 needs the tab stop.
        tables = section(self.raw, "Wide tables")
        for token in ('role="region"', 'tabindex="0"', "aria-labelledby", "caption", "focus-visible"):
            self.assertIn(token, tables)
        self.assertIn("not the page", tables)
        self.assertIn("scrollWidth <= innerWidth", tables)
        self.assertIn("1.4.10", tables)
        self.assertIn("2.1.1", tables)

    def test_wide_tables_keep_semantics_and_say_when_to_restructure(self):
        tables = section(self.raw, "Wide tables")
        self.assertIn("Keep table semantics", tables)
        for forbidden in ('role="grid"', "display", "card"):
            self.assertIn(forbidden, tables)
        self.assertIn("Restructure instead", tables)
        for trigger in ("paragraphs or lists", "rows differ", "layout", "too many columns"):
            self.assertIn(trigger, tables)

    def test_wide_tables_are_verified_by_axe_and_keyboard(self):
        tables = section(self.raw, "Wide tables")
        self.assertIn("axe `scrollable-region-focusable`", tables)
        self.assertIn("Tab reaches the named region", tables)
        self.assertIn("ArrowRight scrolls it", tables)
        for source in ("Roselli", "Pickering", "GOV.UK", "USWDS"):
            self.assertIn(source, tables)

    def test_heal_route_names_the_rate_limit_fix(self):
        heal = compact(HEAL)
        self.assertIn("rate limit", heal)
        self.assertIn('GITHUB_TOKEN="$(gh auth token)"', heal)


# #6331: pinned agnix (XML-001) reads a bare `<word ...>` outside a one-line
# code span as an unclosed XML tag. A code span that wraps across lines does
# not protect it, which is how `<caption or heading id>` slipped through.
_FENCE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_OPEN_TAG = re.compile(r"<([A-Za-z][\w-]*)(?:\s[^<>]*)?(/?)>")
_CLOSE_TAG = re.compile(r"</([A-Za-z][\w-]*)\s*>")
_VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "wbr", "source"}
AGNIX_CONTRACT = ROOT / "scripts/ci/agnix_conformance.json"


def bare_unclosed_tags(text: str) -> list[tuple[int, str]]:
    """Return (line, tag) for placeholders agnix XML-001 would flag."""
    lines: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            lines.append((number, _INLINE_CODE.sub("", line)))
    closed = {match.group(1).lower() for _, line in lines for match in _CLOSE_TAG.finditer(line)}
    found = []
    for number, line in lines:
        for match in _OPEN_TAG.finditer(line):
            name = match.group(1).lower()
            if match.group(2) or name in _VOID_TAGS or name in closed:
                continue
            found.append((number, match.group(0)))
    return found


def agnix_staged_markdown() -> list[Path]:
    """Markdown under the pinned agnix staging paths, minus its exclusions."""
    contract = json.loads(AGNIX_CONTRACT.read_text(encoding="utf-8"))
    excluded = [ROOT / item["path"] for item in contract.get("staging_exclusions", [])]
    files: list[Path] = []
    for relative in contract["staging_paths"]:
        path = ROOT / relative
        candidates = sorted(path.rglob("*.md")) if path.is_dir() else [path]
        for candidate in candidates:
            if candidate.suffix != ".md" or not candidate.is_file():
                continue
            if any(candidate.is_relative_to(item) for item in excluded):
                continue
            files.append(candidate)
    return files


class AgnixBarePlaceholderTest(unittest.TestCase):
    def test_detector_flags_the_placeholders_that_failed_pinned_agnix(self):
        before = ("- wrap it in `<div\n" '  role="region" aria-labelledby="<caption or heading id>">` with\n' '- write "PR CI green does not cover <surface>" here\n')
        self.assertEqual([(2, "<caption or heading id>"), (3, "<surface>")], bare_unclosed_tags(before), )

    def test_detector_ignores_code_spans_fences_and_closed_tags(self):
        clean = ("Use `<surface>` and `<div role=\"region\">`.\n" "```\n<raw placeholder>\n```\n" "<details><summary>x</summary></details>\n")
        self.assertEqual([], bare_unclosed_tags(clean))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_agnix_staged_markdown_has_no_bare_placeholders.


class GuideVideoFlowTests(unittest.TestCase):
    def test_guide_video_e2e_local_server_redaction_script_only_and_fail_fast(self):
        import runtime.guide_video as guide_video

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                html_doc = "<html><body><h1>Demo Portal</h1><input type='password' class='secret-box'/><p class='pii'>alice@example.com</p></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html_doc.encode("utf-8"))

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                flow_file = root / "login-walkthrough.yaml"
                flow_file.write_text(
                    "schemaVersion: ce-web-flow/v1\n"
                    "title: Demo Login Walkthrough\n"
                    f"baseUrl: http://127.0.0.1:{port}\n"
                    "redactSelectors:\n"
                    "  - .pii\n"
                    "steps:\n"
                    "  - id: open-home\n"
                    "    title: Open portal home\n"
                    "    action: goto\n"
                    "    url: /\n"
                    "    narration: Navigate with key ${DEMO_API_SECRET} for alice@example.com.\n"
                    "  - id: verify-title\n"
                    "    title: Verify heading\n"
                    "    action: assert_text\n"
                    "    text: Demo Portal\n"
                    "    narration: Confirm Demo Portal heading renders cleanly.\n",
                    encoding="utf-8",
                )
                old_secret = sys.modules["os"].environ.get("DEMO_API_SECRET")
                sys.modules["os"].environ["DEMO_API_SECRET"] = "SuperSecretToken_998877"
                try:
                    # 1. --script-only mode
                    out_script = root / "out-script"
                    script_res = guide_video.run_flow(flow_file, out_dir=out_script, script_only=True)
                    self.assertEqual("script-only", script_res["status"])
                    self.assertTrue(Path(script_res["script_path"]).is_file())
                    self.assertIn('data-geometry="quantum-mandate-v4"', Path(script_res["intro_slate"]).read_text(encoding="utf-8"))

                    # 2. Full run with mock fallback driver + script override + redaction check
                    out_full = root / "out-full"
                    edited_script = out_script / "narration-script.json"
                    res = guide_video.run_flow(flow_file, out_dir=out_full, script_path=edited_script, driver=guide_video._http_fallback_driver(f"http://127.0.0.1:{port}"), )
                    self.assertEqual("ok", res["status"])
                    self.assertEqual(2, res["steps_completed"])
                    self.assertIn("-16", " ".join(res["mux_command"]))
                    cue_text = Path(res["cue_sheet"]).read_text(encoding="utf-8")
                    vtt_text = Path(res["vtt"]).read_text(encoding="utf-8")
                    srt_text = Path(res["srt"]).read_text(encoding="utf-8")
                    guide_text = Path(res["guide"]).read_text(encoding="utf-8")
                    for txt in (cue_text, vtt_text, srt_text, guide_text):
                        self.assertNotIn("SuperSecretToken_998877", txt)
                        self.assertNotIn("alice@example.com", txt)
                    self.assertIn(".pii", cue_text)
                    self.assertTrue(vtt_text.startswith("WEBVTT"))
                    self.assertIn("-->", srt_text)
                    self.assertIn("![Open portal home](frames/01-open-home.png)", guide_text)

                    # 3. Fail-fast at step 3 stops before step 4
                    bad_flow = root / "fail-step3.yaml"
                    bad_flow.write_text(
                        "schemaVersion: ce-web-flow/v1\n"
                        "title: Fail Fast Demo\n"
                        f"baseUrl: http://127.0.0.1:{port}\n"
                        "steps:\n"
                        "  - id: s1\n"
                        "    action: goto\n"
                        "    url: /\n"
                        "  - id: s2\n"
                        "    action: assert_text\n"
                        "    text: Demo Portal\n"
                        "  - id: s3\n"
                        "    action: assert_text\n"
                        "    text: NONEXISTENT_WIDGET_TEXT\n"
                        "  - id: s4\n"
                        "    action: screenshot\n",
                        encoding="utf-8",
                    )
                    out_fail = root / "out-fail"
                    fail_res = guide_video.run_flow(bad_flow, out_dir=out_fail, driver=guide_video._http_fallback_driver(f"http://127.0.0.1:{port}"), )
                    self.assertEqual("failed", fail_res["status"])
                    self.assertEqual("s3", fail_res["failed_step"])
                    self.assertEqual(2, fail_res["completed_steps"])
                    self.assertTrue(Path(fail_res["failure_report"]).is_file())
                    self.assertFalse((out_fail / "frames" / "04-s4.png").exists())

                    # 4. Paid TTS guard + tool.py CLI wiring
                    with self.assertRaises(PermissionError):
                        guide_video.run_flow(flow_file, out_dir=root / "paid-deny", tts_provider="elevenlabs", driver=guide_video._http_fallback_driver(f"http://127.0.0.1:{port}"))
                    cli = subprocess.run(
                        [sys.executable, str(harness_root(ROOT) / "tool.py"), "guide-video", str(flow_file), "--out-dir", str(root / "cli-out"), "--script-only"],
                        cwd=str(ROOT),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(0, cli.returncode, cli.stderr)
                    self.assertEqual("script-only", json.loads(cli.stdout)["status"])
                finally:
                    if old_secret is None:
                        sys.modules["os"].environ.pop("DEMO_API_SECRET", None)
                    else:
                        sys.modules["os"].environ["DEMO_API_SECRET"] = old_secret
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
