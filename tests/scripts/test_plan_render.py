"""Golden renders and inert plan text."""

from __future__ import annotations

import html.parser
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))

import plan_model  # noqa: E402
import plan_render  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "plan"


def _golden_plan() -> dict:
    return plan_model.normalize(json.loads((FIXTURE / "all-status.plan.json").read_text(encoding="utf-8")))


def test_golden_formats_match_bytes():
    plan = _golden_plan()
    caps = plan_render.fixed_caps(unicode=True, width=80, tty=True)
    assert plan_render.render_term(plan, caps) == (FIXTURE / "all-status.term").read_text(encoding="utf-8")
    assert plan_render.render_md(plan) == (FIXTURE / "all-status.md").read_text(encoding="utf-8")
    assert plan_render.render_mermaid(plan) == (FIXTURE / "all-status.mermaid").read_text(encoding="utf-8")
    assert plan_render.render_html(plan) == (FIXTURE / "all-status.html").read_text(encoding="utf-8")
    assert plan_render.render_walkthrough_md(plan, FIXTURE) == (FIXTURE / "all-status.walkthrough.md").read_text(encoding="utf-8")


def test_seven_step_header_and_ascii():
    steps = [
        plan_model.blank_step("s1", "One", "done"),
        plan_model.blank_step("s2", "Two", "done"),
        plan_model.blank_step("s3", "Three", "done"),
        plan_model.blank_step("s4", "Four", "in_progress"),
        plan_model.blank_step("s5", "Five", "pending"),
        plan_model.blank_step("s6", "Six", "failed"),
        plan_model.blank_step("s7", "Seven", "skipped"),
    ]
    steps[3]["activeText"] = "Running tests"
    plan = plan_model.fresh_plan("seven", steps, explanation="Seven", now=0)
    text = plan_render.render_term(plan, plan_render.fixed_caps(unicode=True, width=80, tty=True))
    assert "Plan: Seven  3/7 done" in text
    assert "◉ Running tests" in text
    ascii_text = plan_render.render_term(plan, plan_render.fixed_caps(unicode=False, width=80, tty=False))
    assert "[x]" in ascii_text
    assert "[>]" in ascii_text
    assert "✓" not in ascii_text
    assert "\x1b" not in ascii_text


def test_term_truncates_to_width():
    plan = plan_model.fresh_plan("wide", [plan_model.blank_step("s1", "x" * 80)], explanation="Title", now=0)
    text = plan_render.render_term(plan, plan_render.fixed_caps(unicode=True, width=20, tty=True))
    assert all(len(line) <= 20 for line in text.splitlines())
    assert text.splitlines()[1].endswith("…")


def test_script_title_is_inert_in_html_and_mermaid():
    step = plan_model.blank_step("s1", 'before <script>alert(1)</script> "]')
    plan = plan_model.fresh_plan("inject", [step], explanation="Inject", now=0)
    page = plan_render.render_html(plan)
    chart = plan_render.render_mermaid(plan)
    assert "<script" not in page.casefold()
    assert "&lt;script&gt;" in page
    assert "<script" not in chart.casefold()
    assert "#quot;#rbrack;" in chart
    assert "#lt;script#gt;" in chart


def test_html_has_no_http_src():
    plan = _golden_plan()
    page = plan_render.render_html(plan)

    class SrcParser(html.parser.HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.srcs: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            for key, value in attrs:
                if key == "src":
                    self.srcs.append(value or "")

    parser = SrcParser()
    parser.feed(page)
    assert parser.srcs
    assert all(not src.startswith(("http://", "https://")) for src in parser.srcs)


def test_mermaid_uses_depends_on_edges():
    steps = [plan_model.blank_step("s1", "One"), plan_model.blank_step("s2", "Two"), plan_model.blank_step("s3", "Three")]
    steps[1]["dependsOn"] = ["s1"]
    plan = plan_model.fresh_plan("edges", steps, now=0)
    chart = plan_render.render_mermaid(plan)
    assert "s1 --> s2" in chart
    assert "s2 --> s3" not in chart


def test_changed_and_missing_evidence(tmp_path):
    log = tmp_path / "log.txt"
    log.write_text("ok\nexit: 0\n", encoding="utf-8")
    step = plan_model.blank_step("s1", "Check", "done")
    step["evidence"] = [plan_model.build_evidence(f"test:{log.name}", tmp_path)]
    plan = plan_model.fresh_plan("ev", [step], goal="Check", now=0)
    assert "exit 0" in plan_render.render_walkthrough_md(plan, tmp_path)
    log.write_text("changed\nexit: 1\n", encoding="utf-8")
    assert "changed (sha mismatch)" in plan_render.render_walkthrough_md(plan, tmp_path)
    log.unlink()
    assert "missing" in plan_render.render_walkthrough_md(plan, tmp_path)


def test_plan_tui_v2_multiline_wrap_folding_and_hhmmss_timer():
    plan = {
        "task": "tui-v2",
        "steps": [
            {"id": "s1", "title": "First completed step", "status": "done"},
            {"id": "s2", "title": "Second completed step", "status": "done"},
            {
                "id": "s3",
                "title": "[1] Assess #688/#690/#691 worktree vs issue ACs; materialize full checklist without ellipsis clipping",
                "status": "in_progress",
                "activeText": "Running cross-OS terminal wrapper verification across VTE and wt.exe",
            },
            {"id": "s4", "title": "Pending validation step with multi-clause description to verify full wrapping", "status": "pending", },
        ],
    }
    rendered = plan_render.render_tui(plan, plan_render.fixed_caps(unicode=True, width=80, tty=True, color="ansi"), elapsed_seconds=3665)
    plain = "\n".join(plan_render._strip_ansi(ln) for ln in rendered.splitlines())
    collapsed = " ".join(ln.strip(" │") for ln in plain.splitlines())
    assert "01:01:05" in plain
    assert "materialize full checklist without ellipsis clipping" in collapsed
    assert "Reopen: ce-plan" in plain
    assert "…" not in plain
    # Tight vertical budget folds earlier done steps into rollup while keeping active/pending steps intact.
    folded = plan_render.render_tui(plan, plan_render.fixed_caps(unicode=True, width=80, tty=True, color=""), elapsed_seconds=65, max_rows=11)
    assert len(folded.splitlines()) <= 11
    assert "earlier steps completed" in folded
    cols, rows = plan_render.estimate_geometry(plan)
    assert cols == 96
    assert 20 <= rows <= 42


def test_scrollable_unfolded_tui_and_scrollbar():
    steps = [plan_model.blank_step(f"s{i}", f"Step {i} dock item", "done" if i < 6 else ("in_progress" if i == 6 else "pending")) for i in range(1, 15)]
    plan, caps = {"task": "sc14", "steps": steps}, plan_render.fixed_caps(unicode=True, width=92, tty=True, color="")
    assert "earlier steps completed" in plan_render.render_tui(plan, caps, elapsed_seconds=5, max_rows=10)
    af = plan_render.render_tui(plan, caps, elapsed_seconds=5, max_rows=10, scroll_offset=0, auto_follow=True)
    assert "earlier steps completed" not in af and "[6]" in af and "█" in af and "rows " in af
    assert "[1]" in plan_render.render_tui(plan, caps, elapsed_seconds=5, max_rows=10, scroll_offset=0, auto_follow=False)
    assert "[14]" in plan_render.render_tui(plan, caps, elapsed_seconds=5, max_rows=10, scroll_offset=99, auto_follow=False)
    assert plan_render.compute_scroll_window(20, 6, 0, active_row=10, auto_follow=True) == (5, 11)


def test_render_tui_empty_width_parity_and_wide_unicode_alignment(monkeypatch):
    import os

    steps = [
        {"id": "s1", "title": "🚀 Launch cluster & verify 日本語テスト configuration", "status": "done"},
        {
            "id": "s2",
            "title": "🔧 Reconcile ⚠️ multi-tab Café\u0301 terminal width alignment across Linux/macOS/Windows",
            "status": "in_progress",
            "activeText": "✅ Running テスト suite across 160-col & 220-col panes",
        },
        {"id": "s3", "title": "中文寬字元與 Emoji 邊界對齊測試 step item", "status": "blocked", "note": "⚠️ Waiting on 日本語 gate"},
        {"id": "s4", "title": "Final verification", "status": "pending"},
    ]
    plan = {"task": "wide-🚀-task", "explanation": "Unicode 日本語 & Emoji box", "steps": steps}

    for width in (68, 160, 220):
        for color in ("truecolor", ""):
            caps = plan_render.fixed_caps(unicode=True, width=width, tty=True, color=color)
            full_box = plan_render.render_tui(plan, caps, elapsed_seconds=42)
            empty_box = plan_render.render_empty_tui(caps, session_id="ccade3f3-ac1", elapsed_seconds=42)
            full_plain = [plan_render._strip_ansi(ln) for ln in full_box.splitlines()]
            empty_plain = [plan_render._strip_ansi(ln) for ln in empty_box.splitlines()]
            assert all(plan_render.display_width(ln) == width for ln in full_plain)
            assert all(plan_render.display_width(ln) == width for ln in empty_plain)
            for ln in full_plain[1:-1]:
                assert ln.startswith("│") and ln.endswith("│")
            for ln in empty_plain[1:-1]:
                assert ln.startswith("│") and ln.endswith("│")

    if os.name == "nt":
        return
    try:
        import fcntl
        import pty
        import struct
        import termios
    except ImportError:
        return
    master_fd, slave_fd = pty.openpty()
    try:
        monkeypatch.setenv("TERM", "xterm-256color")
        monkeypatch.setenv("COLUMNS", "80")
        monkeypatch.setenv("LINES", "24")
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 148, 0, 0))
        with os.fdopen(slave_fd, "w", encoding="utf-8", closefd=False) as tty_out:
            assert plan_render.live_terminal_size(tty_out) == (148, 30)
            assert plan_render.caps_for(tty_out).width == 148
            fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 22, 94, 0, 0))
            assert plan_render.live_terminal_size(tty_out) == (94, 22)
            assert plan_render.caps_for(tty_out).width == 94
    finally:
        os.close(master_fd)
        os.close(slave_fd)


def test_adversarial_osc_csi_control_escape_injection_and_zwj_grapheme_width():
    import shutil
    import subprocess
    import time

    evil_steps = [
        {"id": "s1", "title": "OSC52 \x1b]52;c;YWJj\x07 and OSC8 \x1b]8;;https://evil\x1b\\click\x1b]8;;\x1b\\ ok", "status": "in_progress", "activeText": "Tab\there\rand\nline\x1b(0qqq"},
        {"id": "s2", "title": "CSI \x1b[200~paste\x1b[201~ \x08bs \x7fdel", "status": "blocked", "note": "note\x1b]0;TITLE\x07\r\n2"},
        {"id": "s3", "title": "ZWJ 👨‍💻 family 👨‍👩‍👧‍👦 VS16 ⚠️ ❤️ 🛠️ CJK 日本語 Cafe\u0301", "status": "done"},
    ]
    evil_plan = {"task": "evil\x1b]0;X\x07task", "explanation": "Head\t\r\n\x1b]52;c;Z\x07line", "steps": evil_steps}

    for width in (45, 80, 120, 160):
        for color in ("truecolor", ""):
            for uni in (True, False):
                caps = plan_render.fixed_caps(unicode=uni, width=width, tty=True, color=color)
                rendered = plan_render.render_tui(evil_plan, caps, max_rows=14)
                empty = plan_render.render_empty_tui(caps, session_id="sid\x1b]0;PWN\x07\r\n99")
                for frame in (rendered, empty):
                    if not uni:
                        frame.encode("ascii")
                    for ln in frame.splitlines():
                        plain = plan_render._strip_ansi(ln)
                        assert "\x1b" not in plain and "\x07" not in plain and "\r" not in plain and "\t" not in plain and "\x08" not in plain
                        assert plan_render.display_width(ln) == width

    import plan_cli

    assert plan_render.display_width("👨‍💻") == 2
    assert plan_render.display_width("👨‍👩‍👧‍👦") == 2
    assert plan_render.display_width("⚠️") == 2
    assert plan_render.display_width("❤️") == 2
    assert plan_render.display_width("❤️‍🔥") == 2
    assert plan_render._slice_to_width("⚠️", 1) == ""
    clipped = plan_render._clip_visible("👨‍👩‍👧‍👦👨‍👩‍👧‍👦👨‍👩‍👧‍👦", 5, unicode=True)
    assert not clipped.rstrip("…").endswith("\u200d")

    if shutil.which("tmux"):
        srv = f"ce_zwj_verify_{__import__('os').getpid()}"
        subprocess.run(["tmux", "-L", srv, "new-session", "-d", "-s", "z", "-x", "100", "-y", "10", "cat"], check=True, timeout=5)
        try:
            pts = subprocess.check_output(["tmux", "-L", srv, "display-message", "-t", "z:0.0", "-p", "#{pane_tty}"], text=True).strip()
            p = {"task": "zwj", "steps": [{"id": "s1", "title": "Coder 👨‍💻 Family 👨‍👩‍👧‍👦 日本語 ⚠️ ❤️‍🔥", "status": "pending"}]}
            box = plan_render.render_tui(p, plan_render.fixed_caps(unicode=True, width=60, tty=True, color=""))
            anchored_row = plan_cli._anchor_tty_line(box.splitlines()[3], 1)
            with open(pts, "wb") as f:
                f.write(b"\x1b[2J\x1b[H" + anchored_row.encode("utf-8"))
                f.flush()
            deadline = time.time() + 2.0
            cx = 0
            while time.time() < deadline:
                cx = int(subprocess.check_output(["tmux", "-L", srv, "display-message", "-t", "z:0.0", "-p", "#{cursor_x}"], text=True).strip())
                if cx == 60:
                    break
                time.sleep(0.02)
            assert cx == 60
        finally:
            subprocess.run(["tmux", "-L", srv, "kill-server"], check=False, timeout=3)


def test_rc06_inner_horizontal_padding_and_bright_cyan_border_contrast():
    plan = {
        "task": "pad-check",
        "steps": [
            {"id": "s1", "title": "Verify inner horizontal margin next to vertical borders", "status": "in_progress", "activeText": "Checking padding"},
            {"id": "s2", "title": "Confirm scrollbar and empty Ready frame keep exact width", "status": "pending"},
        ],
    }
    caps_color = plan_render.fixed_caps(unicode=True, width=72, tty=True, color="truecolor")
    tui_color = plan_render.render_tui(plan, caps_color, elapsed_seconds=12)
    empty_color = plan_render.render_empty_tui(caps_color, session_id="b361f645-286", elapsed_seconds=4)

    # High-contrast bright cyan (\x1b[96m) active borders on both active and Ready boxes.
    assert "\x1b[96m╭─\x1b[0m" in tui_color
    assert "\x1b[96m│\x1b[0m " in tui_color
    assert "\x1b[96m╭─\x1b[0m" in empty_color
    assert "\x1b[96m│\x1b[0m " in empty_color

    for frame in (tui_color, empty_color):
        plain_lines = [plan_render._strip_ansi(ln) for ln in frame.splitlines()]
        assert all(plan_render.display_width(ln) == 72 for ln in plain_lines)
        for body_ln in plain_lines[1:-1]:
            # Every interior row at width >= 44 has 1-cell left and right breathing padding inside │ ... │.
            assert body_ln.startswith("│ ") and body_ln.endswith(" │"), f"missing inner padding: {body_ln!r}"


def test_838_large_plan_binary_search_leading_done_within_budget():
    steps = [plan_model.blank_step(f"s{i}", f"Completed task {i}", "done") for i in range(1, 89)]
    steps.append(plan_model.blank_step("s89", "Active work item", "in_progress"))
    steps.append(plan_model.blank_step("s90", "Next check", "pending"))
    plan = plan_model.fresh_plan("big-plan", steps, goal="Large multi-step rollout", now=1.0)

    caps = plan_render.fixed_caps(unicode=True, width=76, tty=True, color="ansi16")
    out = plan_render.render_tui(plan, caps, max_rows=10, elapsed_seconds=30)
    lines = out.splitlines()
    assert len(lines) <= 10
    plain = "\n".join(plan_render._strip_ansi(ln) for ln in lines)
    assert "earlier step" in plain
    assert "Active work item" in plain
