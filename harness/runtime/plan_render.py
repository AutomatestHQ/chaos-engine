#!/usr/bin/env python3
"""Pure ce-plan renderers: terminal, Markdown, Mermaid, HTML, walkthrough."""

from __future__ import annotations

import html
import os
import re
import struct
import sys
import textwrap
import time
import unicodedata
from pathlib import Path

try:
    import fcntl as _fcntl
    import termios as _termios
except ImportError:  # pragma: no cover - Windows
    _fcntl = None  # type: ignore[assignment]
    _termios = None  # type: ignore[assignment]

_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import ce_ui  # noqa: E402
import plan_model  # noqa: E402

MAX_TUI_WIDTH = 240

_UNI = {
    "done": "✓",
    "in_progress": "◉",
    "pending": "·",
    "failed": "✗",
    "skipped": "⊘",
    "blocked": "⏸",
}
_ASCII = {
    "done": "[x]",
    "in_progress": "[>]",
    "pending": "[ ]",
    "failed": "[!]",
    "skipped": "[-]",
    "blocked": "[=]",
}
_IMAGE = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_CLASS = {
    "pending": "fill:#eee,stroke:#333",
    "in_progress": "fill:#adf,stroke:#333",
    "done": "fill:#ada,stroke:#333",
    "failed": "fill:#faa,stroke:#333",
    "skipped": "fill:#ddd,stroke:#333",
    "blocked": "fill:#fda,stroke:#333",
}


_ANSI_RE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|\Z)"
    r"|\x1b[PX^_][^\x1b]*(?:\x1b\\|\Z)"
    r"|\x1b\[[0-9;:?<=>! -/]*[@-~]"
    r"|\x1b[()*+-./].?"
    r"|\x1b[@-_]?"
)


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _sanitize_inline(text: object, *, ascii_only: bool = False) -> str:
    """Strip VT escape sequences and C0/C1 controls; flatten tabs/newlines to spaces."""
    raw = _strip_ansi(str(text or ""))
    out: list[str] = []
    for ch in raw:
        cp = ord(ch)
        if ch in "\r\n\t\x0b\x0c":
            out.append(" ")
        elif cp < 32 or (0x7F <= cp < 0xA0):
            continue
        elif ascii_only and cp > 0x7E:
            out.append("?")
        else:
            out.append(ch)
    return "".join(out)


def _vs16_widens(cp: int) -> bool:
    return (cp in {0x23, 0x2A} or 0x30 <= cp <= 0x39 or cp >= 0x00A9) and not (0x2500 <= cp <= 0x259F)


def _char_width(ch: str) -> int:
    cp = ord(ch)
    if cp < 32 or (0x7F <= cp < 0xA0):
        return 0
    if unicodedata.category(ch) in {"Mn", "Me", "Cf"}:
        return 0
    if unicodedata.east_asian_width(ch) in {"W", "F"}:
        return 2
    return 1


def display_width(text: str) -> int:
    clean = _strip_ansi(text)
    total, cl_w, cl_cp, after_zwj = 0, 0, 0, False
    for ch in clean:
        if ch == "\u200d":
            if cl_w > 0:
                after_zwj = True
            continue
        if ch == "\ufe0f":
            if cl_w == 1 and _vs16_widens(cl_cp):
                total += 1
                cl_w = 2
            continue
        cw = _char_width(ch)
        if after_zwj and cw > 0:
            if cw > cl_w:
                total += cw - cl_w
                cl_w = cw
            after_zwj = False
            continue
        if cw == 0:
            continue
        after_zwj = False
        cl_w, cl_cp = cw, ord(ch)
        total += cw
    return total


def _visible_len(text: str) -> int:
    return display_width(text)


def _slice_to_width(clean: str, budget: int) -> str:
    if budget <= 0 or not clean:
        return ""
    out: list[str] = []
    used, cl_w, cl_cp, cl_idx, after_zwj = 0, 0, 0, 0, False
    for ch in clean:
        if ch == "\u200d":
            if out and cl_w > 0:
                out.append(ch)
                after_zwj = True
            continue
        if ch == "\ufe0f":
            if out and cl_w == 1 and _vs16_widens(cl_cp):
                if used + 1 > budget:
                    del out[cl_idx:]
                    break
                out.append(ch)
                used += 1
                cl_w = 2
            elif out:
                out.append(ch)
            continue
        cw = _char_width(ch)
        if after_zwj and cw > 0:
            delta = max(0, cw - cl_w)
            if used + delta > budget:
                del out[cl_idx:]
                break
            out.append(ch)
            used += delta
            cl_w = max(cl_w, cw)
            after_zwj = False
            continue
        if cw == 0:
            if out:
                out.append(ch)
            continue
        after_zwj = False
        if used + cw > budget:
            break
        cl_idx, cl_w, cl_cp = len(out), cw, ord(ch)
        out.append(ch)
        used += cw
    while out and out[-1] == "\u200d":
        out.pop()
    return "".join(out)


def _clip_visible(text: str, limit: int, *, unicode: bool) -> str:
    """Truncate plain or ANSI-free text cleanly at word boundary with ellipsis."""
    clean = _sanitize_inline(text, ascii_only=not unicode)
    if limit <= 0:
        return ""
    if display_width(clean) <= limit:
        return clean
    ellipsis = "…" if unicode else "..."
    ell_w = display_width(ellipsis)
    if limit <= ell_w:
        return _slice_to_width(ellipsis, limit)
    budget = limit - ell_w
    candidate = _slice_to_width(clean, budget)
    if " " in candidate:
        trimmed = candidate.rsplit(" ", 1)[0].rstrip()
        if display_width(trimmed) >= max(4, budget // 2):
            candidate = trimmed
    return candidate.rstrip().rstrip("\u200d") + ellipsis


def _pad_visible(text: str, inner: int, *, unicode: bool) -> str:
    """Pad (or visibly clamp then pad) a row payload to exact visible column width."""
    vis = _visible_len(text)
    if vis > inner:
        text = _clip_visible(text, inner, unicode=unicode)
        vis = _visible_len(text)
    return text + (" " * max(0, inner - vis))


def _paint(text: str, *codes: str, enabled: bool) -> str:
    if not enabled or not codes or not text:
        return text
    prefix = "".join(f"\x1b[{code}m" for code in codes if code)
    if not prefix:
        return text
    return f"{prefix}{text}\x1b[0m"


def _clamp_tmux_cols(fd: int, cols: int) -> int:
    if not os.environ.get("TMUX") or not os.environ.get("TMUX_PANE"):
        return cols
    try:
        import plan_pane

        if hasattr(plan_pane, "clamp_tmux_tty_width"):
            return plan_pane.clamp_tmux_tty_width(fd, cols)
    except Exception:
        pass
    return cols


def live_terminal_size(stream=None, fallback: tuple[int, int] = (80, 24)) -> tuple[int, int]:
    """Query live (cols, rows) from stream's OS TTY fd when available, else shutil fallback."""
    targets = [stream] if stream is not None else [sys.stdout, sys.stderr]
    for cand in targets:
        if cand is None:
            continue
        try:
            if not callable(getattr(cand, "isatty", None)) or not cand.isatty():
                continue
            fd = cand.fileno()
        except (AttributeError, OSError, ValueError):
            continue
        if not isinstance(fd, int) or fd < 0:
            continue
        try:
            if not os.isatty(fd):
                continue
        except OSError:
            continue
        if _fcntl is not None and _termios is not None and hasattr(_termios, "TIOCGWINSZ"):
            try:
                raw = _fcntl.ioctl(fd, _termios.TIOCGWINSZ, b"\x00" * 8)
                rows, cols, _, _ = struct.unpack("HHHH", raw)
                if cols > 0 and rows > 0:
                    return _clamp_tmux_cols(fd, int(cols)), int(rows)
            except OSError:
                pass
        try:
            sz = os.get_terminal_size(fd)
            if sz.columns > 0 and sz.lines > 0:
                return _clamp_tmux_cols(fd, int(sz.columns)), int(sz.lines)
        except OSError:
            pass
    sz = ce_ui.shutil.get_terminal_size(fallback)
    return max(16, int(sz.columns)), max(4, int(sz.lines))


def fixed_caps(*, unicode: bool, width: int = 80, tty: bool = True, color: str = "") -> ce_ui.Capabilities:
    return ce_ui.Capabilities(
        tty=tty,
        cursor=False,
        color=color,
        unicode=unicode,
        hyperlinks=False,
        width=width,
    )


def caps_for(stream=None) -> ce_ui.Capabilities:
    target = sys.stdout if stream is None else stream
    detected = ce_ui.detect_capabilities(target)
    color = "" if detected.color in ("", "none") or not detected.tty else detected.color
    width = max(20, live_terminal_size(target, (int(detected.width or 80), 24))[0]) if detected.tty else 80
    return ce_ui.Capabilities(
        tty=bool(detected.tty),
        cursor=bool(detected.cursor),
        color=color,
        unicode=bool(detected.unicode and detected.tty),
        hyperlinks=bool(detected.hyperlinks),
        width=width,
    )


def display_title(plan: dict, *, ascii_only: bool = False) -> str:
    explanation = _sanitize_inline(plan.get("explanation") or "", ascii_only=ascii_only).strip()
    if explanation and display_width(explanation) <= 80:
        return explanation
    return "Plan"


def _fit(line: str, caps: ce_ui.Capabilities) -> str:
    width = max(1, int(caps.width or 80))
    return _clip_visible(line, width, unicode=bool(caps.unicode))


def _split_wide_token(token: str, limit: int) -> list[str]:
    chunks: list[str] = []
    cur: list[str] = []
    used, cl_w, cl_cp, cl_idx, after_zwj = 0, 0, 0, 0, False
    for ch in token:
        if ch == "\u200d":
            if cur and cl_w > 0:
                cur.append(ch)
                after_zwj = True
            continue
        if ch == "\ufe0f" and cur and cl_w == 1 and _vs16_widens(cl_cp):
            if used + 1 > limit and cl_idx > 0:
                head = cur[:cl_idx]
                while head and head[-1] == "\u200d":
                    head.pop()
                if head:
                    chunks.append("".join(head))
                cur = cur[cl_idx:] + [ch]
                cl_idx, cl_w, used = 0, 2, 2
            else:
                cur.append(ch)
                used += 1
                cl_w = 2
            continue
        cw = _char_width(ch)
        if after_zwj and cw > 0:
            delta = max(0, cw - cl_w)
            cur.append(ch)
            used += delta
            cl_w = max(cl_w, cw)
            after_zwj = False
            continue
        if cw == 0:
            if cur:
                cur.append(ch)
            continue
        after_zwj = False
        if cur and used + cw > limit:
            while cur and cur[-1] == "\u200d":
                cur.pop()
            if cur:
                chunks.append("".join(cur))
            cur, cl_idx, cl_w, cl_cp, used = [ch], 0, cw, ord(ch), cw
        else:
            cl_idx, cl_w, cl_cp = len(cur), cw, ord(ch)
            cur.append(ch)
            used += cw
    while cur and cur[-1] == "\u200d":
        cur.pop()
    if cur:
        chunks.append("".join(cur))
    return chunks or [token]


def _wrap_visible(text: str, width: int, *, ascii_only: bool = False) -> list[str]:
    clean = " ".join(_sanitize_inline(text, ascii_only=ascii_only).split())
    if not clean:
        return [""]
    limit = max(4, int(width))
    if all(_char_width(ch) == 1 for ch in clean) and "\u200d" not in clean:
        wrapped = textwrap.wrap(
            clean,
            width=limit,
            break_long_words=True,
            break_on_hyphens=False,
        )
        return wrapped or [clean[:limit]]
    lines: list[str] = []
    cur_words: list[str] = []
    cur_w = 0
    for raw_word in clean.split(" "):
        if not raw_word:
            continue
        pieces = _split_wide_token(raw_word, limit) if display_width(raw_word) > limit else [raw_word]
        for piece in pieces:
            pw = display_width(piece)
            if not cur_words:
                cur_words = [piece]
                cur_w = pw
            elif cur_w + 1 + pw <= limit:
                cur_words.append(piece)
                cur_w += 1 + pw
            else:
                lines.append(" ".join(cur_words))
                cur_words = [piece]
                cur_w = pw
    if cur_words:
        lines.append(" ".join(cur_words))
    return lines or [_slice_to_width(clean, limit)]


def _clock(seconds: float) -> str:
    total = max(0, int(seconds))
    if total >= 3600:
        hours, rem = divmod(total, 3600)
        return f"{hours:02d}:{rem // 60:02d}:{rem % 60:02d}"
    return f"{total // 60:02d}:{total % 60:02d}"


def _step_elapsed(step: dict, elapsed_seconds: float, now: float) -> str:
    started = step.get("startedAt")
    if isinstance(started, (int, float)) and not isinstance(started, bool) and started > 0:
        return _clock(max(0.0, now - float(started)))
    return _clock(elapsed_seconds)


def _render_step_rows(
    steps: list[dict],
    *,
    inner: int,
    width: int,
    use_color: bool,
    uni: bool,
    marks: dict[str, str],
    arrow: str,
    elapsed_seconds: float,
    now_ts: float,
    frame_row,
    clip,
    folded_done: int = 0,
    active_span: list[int] | None = None,
) -> list[str]:
    if active_span is not None:
        active_span.clear()
    rows: list[str] = []
    if folded_done > 0:
        mark = marks["done"]
        rollup_txt = f"{mark} {folded_done} earlier step{'s' if folded_done != 1 else ''} completed"
        rows.append(frame_row(_paint(clip(rollup_txt, inner), "2", enabled=use_color)))
    show_idx = width >= 44
    for idx, step in enumerate(steps, start=1):
        if folded_done > 0 and idx <= folded_done and step.get("status") == "done":
            continue
        status = step.get("status") or "pending"
        a0 = status == "in_progress" and active_span is not None and not active_span
        if a0:
            active_span.append(len(rows))
        mark = marks.get(status, marks["pending"])
        title = _sanitize_inline(step.get("title") or "", ascii_only=not uni)
        num = f"[{idx}] " if show_idx else ""
        prefix_plain = f"{mark} {num}"
        prefix_w = _visible_len(prefix_plain)
        cont_indent = " " * prefix_w
        wrapped = _wrap_visible(title, max(8, inner - prefix_w), ascii_only=not uni)
        for line_i, segment in enumerate(wrapped):
            if use_color:
                if line_i == 0:
                    if status == "done":
                        row = _paint(mark, "32", enabled=True) + " " + _paint(f"{num}{segment}", "2", enabled=True)
                    elif status == "in_progress":
                        row = _paint(mark, "1", "96", enabled=True) + " " + _paint(f"{num}{segment}", "1", "97", enabled=True)
                    elif status == "failed":
                        row = _paint(mark, "1", "31", enabled=True) + " " + _paint(f"{num}{segment}", "31", enabled=True)
                    elif status == "blocked":
                        row = _paint(mark, "33", enabled=True) + f" {num}{segment}"
                    else:
                        row = _paint(mark, "2", enabled=True) + " " + _paint(f"{num}{segment}", "2", enabled=status == "skipped")
                else:
                    style = {"done": "2", "in_progress": "97", "failed": "31", "skipped": "2"}.get(status, "")
                    row = cont_indent + (_paint(segment, style, enabled=True) if style else segment)
            else:
                row = f"{prefix_plain}{segment}" if line_i == 0 else f"{cont_indent}{segment}"
            rows.append(frame_row(row))

        active_text = _sanitize_inline(step.get("activeText") or "", ascii_only=not uni).strip()
        note_text = _sanitize_inline(step.get("note") or "", ascii_only=not uni).strip()
        if status == "in_progress" and active_text:
            indent = "  " + arrow + " "
            indent_w = _visible_len(indent)
            step_clock = f" ({_step_elapsed(step, elapsed_seconds, now_ts)})"
            sub_wrapped = _wrap_visible(active_text, max(8, inner - indent_w - _visible_len(step_clock)), ascii_only=not uni)
            for sub_i, sub_seg in enumerate(sub_wrapped):
                tail = step_clock if sub_i == len(sub_wrapped) - 1 else ""
                lead = indent if sub_i == 0 else " " * indent_w
                rows.append(frame_row(_paint(clip(f"{lead}{sub_seg}{tail}", inner), "96", enabled=use_color)))
        elif status in {"failed", "blocked"} and note_text:
            indent = "  " + arrow + " "
            indent_w = _visible_len(indent)
            sub_wrapped = _wrap_visible(note_text, max(8, inner - indent_w), ascii_only=not uni)
            tone = "31" if status == "failed" else "33"
            for sub_i, sub_seg in enumerate(sub_wrapped):
                lead = indent if sub_i == 0 else " " * indent_w
                rows.append(frame_row(_paint(clip(f"{lead}{sub_seg}", inner), tone, enabled=use_color)))
        if a0:
            active_span.append(max(active_span[0], len(rows) - 1))
    return rows


def compute_scroll_window(total_rows: int, budget: int, scroll_offset: int | None, active_row: int | None = None, auto_follow: bool = True) -> tuple[int, int]:
    t, c, o = max(0, int(total_rows)), max(1, int(budget)), (0 if scroll_offset is None else int(scroll_offset))
    if auto_follow and active_row is not None and t > c:
        a = max(0, min(int(active_row), t - 1))
        o = a if a < o else (a - c + 1 if a >= o + c else o)
    o = max(0, min(o, max(0, t - c)))
    return o, min(t, o + c)


def _clamp_plain_lines(lines: list[str], width: int, *, unicode: bool) -> list[str]:
    return [line if _visible_len(line) <= width else _clip_visible(line, width, unicode=unicode) for line in lines]


def render_tui(
    plan: dict,
    caps: ce_ui.Capabilities | None = None,
    *,
    elapsed_seconds: float = 0.0,
    max_rows: int | None = None,
    scroll_offset: int | None = None,
    auto_follow: bool = True,
) -> str:
    """Boxed checklist with ANSI color support, multi-line wrapping, progress bar, and height budget."""
    chosen = caps or fixed_caps(unicode=True, width=80, tty=True)
    width = max(16, min(int(chosen.width or 80), MAX_TUI_WIDTH))
    use_color = bool(chosen.color and chosen.color != "none")
    uni = bool(chosen.unicode)
    marks = _UNI if uni else _ASCII
    steps = list(plan.get("steps") or [])
    done, total = plan_model.progress(plan)
    pct = 0 if total == 0 else int(round((done / total) * 100))
    n_active = sum(1 for s in steps if s.get("status") == "in_progress")
    n_fail = sum(1 for s in steps if s.get("status") == "failed")
    inner = width - 2
    pad_x = 1 if width >= 44 else 0
    content_w = inner - (2 * pad_x)
    pad_str = " " * pad_x
    task_name = _sanitize_inline(plan.get("task") or "", ascii_only=not uni).strip()
    disp_title = display_title(plan, ascii_only=not uni)
    label = task_name or disp_title
    clock_str = _clock(elapsed_seconds)

    h = "─" if uni else "-"
    v = "│" if uni else "|"
    fill_ch = "█" if uni else "#"
    empty_ch = "░" if uni else "-"
    arrow = "↳" if uni else "->"
    sep = " · " if uni else " - "
    border_code = "96"

    def clip(text: str, budget: int) -> str:
        return _clip_visible(text, budget, unicode=uni)

    def frame_row(payload: str) -> str:
        padded = pad_str + _pad_visible(payload, content_w, unicode=uni) + pad_str
        border_v = _paint(v, border_code, enabled=use_color)
        return f"{border_v}{padded}{border_v}"

    if use_color:
        tl, tr, bl, br = ("╭", "╮", "╰", "╯") if uni else ("+", "+", "+", "+")
        header_inner = clip(f"ChaosEngine Plan{sep}{label}", max(4, inner - 4))
        header_tag = f" {header_inner} "
        fill_dash = max(0, inner - 1 - _visible_len(header_tag))
        top_raw = f"{tl}{h}{header_tag}{h * fill_dash}{tr}"
        top_line = (
            _paint(f"{tl}{h}", border_code, enabled=True)
            + _paint(header_tag, "1", "96", enabled=True)
            + _paint(f"{h * fill_dash}{tr}", border_code, enabled=True)
        )
        if _visible_len(top_raw) > width:
            top_line = _paint(tl + (h * inner) + tr, border_code, enabled=True)
        bot_line = _paint(bl + (h * inner) + br, border_code, enabled=True)

        pct_text = f" {pct:3d}%"
        bar_w = max(6, content_w - len(pct_text))
        filled_w = 0 if total == 0 else min(bar_w, int(round((done / total) * bar_w)))
        bar_row = (
            _paint(fill_ch * filled_w, "32", enabled=True)
            + _paint(empty_ch * (bar_w - filled_w), "2", "37", enabled=True)
            + _paint(pct_text, "1", "97", enabled=True)
        )
        summary = f"{done}/{total} done{sep}{pct}%{sep}Active: {n_active}{sep}Failed: {n_fail}{sep}{clock_str}"
        summary_row = _paint(clip(summary, content_w), "1", enabled=True)
        head_lines = [top_line, frame_row(bar_row), frame_row(summary_row)]
        if disp_title != "Plan" and task_name and disp_title != task_name:
            head_lines.append(frame_row(_paint(clip(disp_title, content_w), "2", enabled=True)))
    else:
        tl, tr, bl, br = ("┌", "┐", "└", "┘") if uni else ("+", "+", "+", "+")
        top_line = tl + (h * inner) + tr
        bot_line = bl + (h * inner) + br
        stats = f" {done}/{total} ({pct}%) {clock_str}" if width >= 44 else f" {done}/{total} {clock_str}"
        title_budget = max(4, content_w - _visible_len(stats))
        header_title = clip(disp_title if disp_title != "Plan" else label, title_budget)
        header = clip(f"{header_title}{stats}", content_w)
        filled_w = 0 if total == 0 else min(content_w, int(round((done / total) * content_w)))
        bar = (fill_ch * filled_w + empty_ch * (content_w - filled_w))[:content_w]
        head_lines = [top_line, frame_row(header), frame_row(bar)]

    now_ts = time.time()
    footer_lines: list[str] = []
    if width >= 48:
        stamp = time.strftime("%H:%M:%S", time.localtime(now_ts))
        watch_label = task_name or "latest"
        if width >= 78:
            footer_raw = f"Updated {stamp}{sep}watching {watch_label}{sep}Ctrl+C to close{sep}Reopen: ce-plan"
        else:
            footer_raw = f"Updated {stamp}{sep}Ctrl+C to close{sep}Reopen: ce-plan"
        footer = clip(footer_raw, content_w)
        footer_lines.append(frame_row(_paint(footer, "2", enabled=use_color)))

    if scroll_offset is not None:
        cap, sp = max(1, (max_rows - len(head_lines) - len(footer_lines) - 1) if (max_rows and max_rows > 0) else 9999), []
        kw = dict(width=width, use_color=use_color, uni=uni, marks=marks, arrow=arrow, elapsed_seconds=elapsed_seconds, now_ts=now_ts, frame_row=lambda s: s, clip=clip, active_span=sp)
        raw, hn, ts = _render_step_rows(steps, inner=content_w, **kw), ("↑↓/Wheel scroll · +/- resize" if uni else "Up/Dn scroll - +/- resize"), time.strftime("%H:%M:%S", time.localtime(now_ts))
        if len(raw) > cap and content_w > 10:
            sb_body_w = inner - 1 - pad_x
            raw = _render_step_rows(steps, inner=sb_body_w, **kw)
            s0, s1 = (sp[0] if sp else None), (sp[1] if len(sp) > 1 else (sp[0] if sp else None))
            si, ei = compute_scroll_window(len(raw), cap, scroll_offset, s1 if (auto_follow and s0 is not None and s1 is not None and s1 - s0 < cap) else s0, auto_follow)
            if auto_follow and s0 is not None and s0 < si:
                si, ei = s0, min(len(raw), s0 + cap)
            vis, tn = raw[si:ei], len(raw)
            vn = max(1, len(vis))
            th = max(1, min(vn, round(vn * vn / tn)))
            tt = round((si / max(1, tn - vn)) * (vn - th))
            tg, kg, bv = _paint("█" if uni else "#", "1", "96", enabled=use_color), _paint("░" if uni else "|", "2", enabled=use_color), _paint(v, border_code, enabled=use_color)
            sr, fr = [f"{bv}{pad_str}{_pad_visible(r, sb_body_w, unicode=uni)}{tg if tt <= i < tt + th else kg}{bv}" for i, r in enumerate(vis)], f"rows {si + 1}{'–' if uni else '-'}{ei}/{tn}{sep}{hn}{sep}Updated {ts}{sep}Reopen: ce-plan"
        else:
            sr, fr = [frame_row(r) for r in raw], f"Updated {ts}{sep}{hn}{sep}Ctrl+C to close{sep}Reopen: ce-plan"
        out = [*head_lines, *sr, *([frame_row(_paint(clip(fr, content_w), "2", enabled=use_color))] if width >= 48 else []), bot_line]
        return "\n".join(out if use_color else _clamp_plain_lines(out, width, unicode=uni)) + "\n"

    leading_done = 0
    for s in steps:
        if s.get("status") == "done":
            leading_done += 1
        else:
            break

    step_rows = _render_step_rows(
        steps,
        inner=content_w,
        width=width,
        use_color=use_color,
        uni=uni,
        marks=marks,
        arrow=arrow,
        elapsed_seconds=elapsed_seconds,
        now_ts=now_ts,
        frame_row=frame_row,
        clip=clip,
        folded_done=0,
    )
    if max_rows is not None and max_rows > 0:
        overhead = len(head_lines) + len(footer_lines) + 1
        budget = max(1, max_rows - overhead)
        if len(step_rows) > budget and leading_done > 0:
            lo, hi, best, last_cand = 1, leading_done, None, step_rows
            while lo <= hi:
                mid = (lo + hi) // 2
                candidate = _render_step_rows(
                    steps,
                    inner=content_w,
                    width=width,
                    use_color=use_color,
                    uni=uni,
                    marks=marks,
                    arrow=arrow,
                    elapsed_seconds=elapsed_seconds,
                    now_ts=now_ts,
                    frame_row=frame_row,
                    clip=clip,
                    folded_done=mid,
                )
                last_cand = candidate
                if len(candidate) <= budget:
                    best = candidate
                    hi = mid - 1
                else:
                    lo = mid + 1
            if best is not None:
                step_rows = best
            else:
                step_rows = last_cand if len(last_cand) <= len(step_rows) else _render_step_rows(
                    steps,
                    inner=content_w,
                    width=width,
                    use_color=use_color,
                    uni=uni,
                    marks=marks,
                    arrow=arrow,
                    elapsed_seconds=elapsed_seconds,
                    now_ts=now_ts,
                    frame_row=frame_row,
                    clip=clip,
                    folded_done=leading_done,
                )
        if len(step_rows) > budget:
            step_rows = step_rows[: max(1, budget - 1)]
            more = clip(f"{marks['pending']} ... more steps below (widen window or ce-plan)", content_w)
            step_rows.append(frame_row(_paint(more, "2", enabled=use_color)))

    lines = [*head_lines, *step_rows, *footer_lines, bot_line]
    if not use_color:
        lines = _clamp_plain_lines(lines, width, unicode=uni)
    return "\n".join(lines) + "\n"


def estimate_geometry(plan: dict | None, *, default_cols: int = 96) -> tuple[int, int]:
    """Return dynamic ``(cols, rows)`` sized to fit *plan* cleanly without truncation."""
    cols = max(80, min(int(default_cols or 96), 120))
    if not plan:
        return cols, 20
    rendered = render_tui(plan, fixed_caps(unicode=True, width=cols, tty=True, color=""))
    row_count = len(rendered.splitlines())
    return cols, max(20, min(row_count + 4, 42))


def render_empty_tui(
    caps: ce_ui.Capabilities | None = None,
    *,
    session_id: str = "",
    elapsed_seconds: float = 0.0,
) -> str:
    """Polished empty-state ChaosEngine Plan box when waiting for a new session plan."""
    chosen = caps or fixed_caps(unicode=True, width=80, tty=True)
    width = max(16, min(int(chosen.width or 80), MAX_TUI_WIDTH))
    use_color = bool(chosen.color and chosen.color != "none")
    uni = bool(chosen.unicode)
    inner = width - 2
    pad_x = 1 if width >= 44 else 0
    content_w = inner - (2 * pad_x)
    pad_str = " " * pad_x
    h = "─" if uni else "-"
    v = "│" if uni else "|"
    empty_ch = "░" if uni else "-"
    sep = " · " if uni else " - "
    clock_str = _clock(elapsed_seconds)
    clean_sid = _sanitize_inline(session_id, ascii_only=not uni).strip()
    border_code = "96"

    def clip(text: str, budget: int) -> str:
        return _clip_visible(text, budget, unicode=uni)

    def frame_row(payload: str) -> str:
        padded = pad_str + _pad_visible(payload, content_w, unicode=uni) + pad_str
        border_v = _paint(v, border_code, enabled=use_color)
        return f"{border_v}{padded}{border_v}"

    if use_color:
        tl, tr, bl, br = ("╭", "╮", "╰", "╯") if uni else ("+", "+", "+", "+")
        header_inner = clip(f"ChaosEngine Plan{sep}Ready", max(4, inner - 4))
        header_tag = f" {header_inner} "
        fill_dash = max(0, inner - 1 - _visible_len(header_tag))
        top_raw = f"{tl}{h}{header_tag}{h * fill_dash}{tr}"
        top_line = (
            _paint(f"{tl}{h}", border_code, enabled=True)
            + _paint(header_tag, "1", "96", enabled=True)
            + _paint(f"{h * fill_dash}{tr}", border_code, enabled=True)
        )
        if _visible_len(top_raw) > width:
            top_line = _paint(tl + (h * inner) + tr, border_code, enabled=True)
        bot_line = _paint(bl + (h * inner) + br, border_code, enabled=True)
        pct_text = "   0%"
        bar_w = max(6, content_w - len(pct_text))
        bar_row = _paint(empty_ch * bar_w, "2", "37", enabled=True) + _paint(pct_text, "2", "37", enabled=True)
        body_row = _paint(clip(f"0/0 done{sep}Waiting for active task plan...", content_w), "2", enabled=True)
        footer_text = f"Listening for active session{sep}{clock_str}{sep}Ctrl+C to close"
        if clean_sid and width >= 64:
            footer_text = f"Listening for active session ({clean_sid[:12]}){sep}Ctrl+C to close"
        footer_row = _paint(clip(footer_text, content_w), "2", enabled=True)
        lines = [top_line, frame_row(bar_row), frame_row(body_row)]
        if width >= 36:
            lines.append(frame_row(footer_row))
        lines.append(bot_line)
        return "\n".join(lines) + "\n"

    tl, tr, bl, br = ("╭", "╮", "╰", "╯") if uni else ("+", "+", "+", "+")
    header_inner = clip(f"ChaosEngine Plan{sep}Ready", max(4, inner - 4))
    header_tag = f" {header_inner} "
    fill_dash = max(0, inner - 1 - _visible_len(header_tag))
    top_line = f"{tl}{h}{header_tag}{h * fill_dash}{tr}"
    if _visible_len(top_line) > width:
        top_line = tl + (h * inner) + tr
    bot_line = bl + (h * inner) + br
    pct_text = "   0%"
    bar_w = max(6, content_w - len(pct_text))
    bar_row = (empty_ch * bar_w)[:bar_w] + pct_text
    body_row = clip(f"0/0 done{sep}Waiting for active task plan...", content_w)
    footer_row = clip(f"Listening for active session{sep}Ctrl+C to close", content_w)
    lines = [top_line, frame_row(bar_row), frame_row(body_row)]
    if width >= 36:
        lines.append(frame_row(footer_row))
    lines.append(bot_line)
    return "\n".join(_clamp_plain_lines(lines, width, unicode=uni)) + "\n"


def render_term(plan: dict, caps: ce_ui.Capabilities | None = None) -> str:
    chosen = caps or fixed_caps(unicode=True, width=80, tty=True)
    uni = bool(chosen.unicode)
    marks = _UNI if uni else _ASCII
    done, total = plan_model.progress(plan)
    lines = [_fit(f"Plan: {display_title(plan, ascii_only=not uni)}  {done}/{total} done", chosen)]
    for step in plan.get("steps") or []:
        raw_text = step.get("activeText") if step.get("status") == "in_progress" and step.get("activeText") else step.get("title") or ""
        text = _sanitize_inline(raw_text, ascii_only=not uni)
        mark = marks.get(step.get("status") or "", marks["pending"])
        lines.append(_fit(f"{mark} {text}", chosen))
    return "\n".join(lines) + "\n"


def render_md(plan: dict, *, pr_section: bool = False) -> str:
    lines: list[str] = []
    if pr_section:
        lines.extend(["## Plan", ""])
    header = plan.get("goal") or plan.get("explanation") or ""
    if header:
        lines.extend([str(header), ""])
    for step in plan.get("steps") or []:
        box = "x" if step.get("status") == "done" else " "
        suffix = "" if step.get("status") in {"done", "pending"} else f" ({step.get('status')})"
        lines.append(f"- [{box}] {step.get('title') or ''}{suffix}")
        for item in step.get("evidence") or []:
            lines.append(f"  - [{item.get('kind')}]({item.get('ref')})")
    return "\n".join(lines) + "\n"


def _mermaid_id(step_id: str) -> str:
    cleaned = "".join(char if char.isalnum() or char == "_" else "_" for char in step_id)
    if not cleaned or cleaned[0].isdigit():
        cleaned = "s_" + cleaned
    return cleaned


def _mermaid_label(text: str) -> str:
    return (
        text.replace("&", "#amp;")
        .replace('"', "#quot;")
        .replace("<", "#lt;")
        .replace(">", "#gt;")
        .replace("[", "#lbrack;")
        .replace("]", "#rbrack;")
    )


def render_mermaid(plan: dict) -> str:
    lines = ["flowchart TD"]
    for step in plan.get("steps") or []:
        lines.append(f'  {_mermaid_id(step["id"])}["{_mermaid_label(step.get("title") or "")}"]')
    if any(step.get("dependsOn") for step in plan.get("steps") or []):
        for step in plan["steps"]:
            for dep in step.get("dependsOn") or []:
                lines.append(f"  {_mermaid_id(dep)} --> {_mermaid_id(step['id'])}")
    else:
        ids = [_mermaid_id(step["id"]) for step in plan.get("steps") or []]
        for left, right in zip(ids, ids[1:]):
            lines.append(f"  {left} --> {right}")
    for status, paint in _CLASS.items():
        lines.append(f"  classDef {status} {paint}")
    for step in plan.get("steps") or []:
        lines.append(f"  class {_mermaid_id(step['id'])} {step.get('status')}")
    return "\n".join(lines) + "\n"


def _image(ref: str) -> bool:
    path = ref.split("?", 1)[0].split("#", 1)[0].lower()
    return path.endswith(_IMAGE)


def _html_evidence(item: dict) -> str:
    ref = str(item.get("ref") or "")
    kind = html.escape(str(item.get("kind") or ""))
    href = html.escape(ref, quote=True)
    if ref.startswith(("http://", "https://")):
        return f'<a href="{href}">{kind}</a>'
    if _image(ref):
        return f'<img src="{href}" alt="{kind}">'
    return f'<a href="{href}">{kind}</a>'


def _html_shell(title: str, body: str) -> str:
    safe = html.escape(title)
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        f"<title>{safe}</title>\n"
        "<style>\n"
        "body{font-family:sans-serif;margin:1rem}\n"
        ".bar{background:#ddd;height:8px}\n"
        ".fill{background:#333;height:8px}\n"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"{body}\n"
        "</body>\n"
        "</html>\n"
    )


def render_html(plan: dict) -> str:
    done, total = plan_model.progress(plan)
    percent = 0 if not total else round(100 * done / total)
    title = display_title(plan)
    chunks = [
        f"<h1>{html.escape(title)}</h1>",
        f"<p>{done}/{total} done</p>",
        f'<div class="bar"><div class="fill" style="width:{percent}%"></div></div>',
        "<ol>",
    ]
    for step in plan.get("steps") or []:
        chunks.append(
            f'<li data-status="{html.escape(str(step.get("status") or ""), quote=True)}">{html.escape(step.get("title") or "")}'
        )
        if step.get("status") == "in_progress" and step.get("activeText"):
            chunks.append(f"<em>{html.escape(step['activeText'])}</em>")
        for item in step.get("evidence") or []:
            chunks.append(_html_evidence(item))
        chunks.append("</li>")
    chunks.append("</ol>")
    return _html_shell(title, "\n".join(chunks))


def render_compact(plan: dict, *, unicode: bool = True) -> str:
    """One Tier-3 line, at most 160 characters, with no trailing newline."""
    marks = _UNI if unicode else _ASCII
    dash = "–" if unicode else "-"
    steps = [step for step in (plan.get("steps") or []) if isinstance(step, dict)]
    done, total = plan_model.progress(plan)
    done_ids: list[str] = []
    for step in steps:
        if step.get("status") != "done":
            break
        done_ids.append(_sanitize_inline(step.get("id") or "", ascii_only=not unicode))
    if not done_ids:
        span = ""
    elif len(done_ids) == 1:
        span = done_ids[0]
    else:
        span = f"{done_ids[0]}{dash}{done_ids[-1]}"
    current = next((step for step in steps if step.get("status") == "in_progress"), None)
    nxt = next((step for step in steps if step.get("status") == "pending"), None)

    def build(title: str) -> str:
        parts = [f"Plan [{done}/{total}]:"]
        if span:
            parts.append(f" {marks['done']} {span}")
        if current is not None:
            shown = f" ({title})" if title else ""
            parts.append(f" | {marks['in_progress']} Now: {_sanitize_inline(current.get('id') or '', ascii_only=not unicode)}{shown}")
        if nxt is not None:
            parts.append(f" | {marks['pending']} Next: {_sanitize_inline(nxt.get('id') or '', ascii_only=not unicode)}")
        return "".join(parts)

    title = _sanitize_inline((current or {}).get("title") or "", ascii_only=not unicode)
    line = build(title)
    if len(line) > 160 and title:
        line = build(title[: max(0, len(title) - (len(line) - 160))].rstrip())
    if len(line) > 160:
        line = line[:160]
    return line


def render_json(plan: dict) -> str:
    import json

    return json.dumps(plan, indent=2, sort_keys=True) + "\n"


def render(plan: dict, fmt: str, *, caps: ce_ui.Capabilities | None = None, pr_section: bool = False) -> str:
    chosen = fmt.strip().casefold()
    if chosen == "term":
        return render_term(plan, caps)
    if chosen == "md":
        return render_md(plan, pr_section=pr_section)
    if chosen == "mermaid":
        return render_mermaid(plan)
    if chosen == "html":
        return render_html(plan)
    if chosen == "json":
        return render_json(plan)
    if chosen == "compact":
        use_unicode = True if caps is None else bool(caps.unicode)
        return render_compact(plan, unicode=use_unicode) + "\n"
    raise plan_model.PlanError([f"unknown format: {fmt}"])


def render_walkthrough_md(plan: dict, root: Path | None = None) -> str:
    lines = ["# Walkthrough", "", "## Goal", "", str(plan.get("goal") or plan.get("explanation") or "Plan"), "", "## Steps", ""]
    for step in plan.get("steps") or []:
        lines.append(f"- {step['id']} {step.get('status')}: {step.get('title') or ''}")
    lines.extend(["", "## Changes made", ""])
    lines.extend(plan_model.changes_lines(plan) or ["not available"])
    lines.extend(["", "## Validation results", ""])
    for step in plan.get("steps") or []:
        lines.append(f"- {step['id']} {step.get('title') or ''}")
        evidence = step.get("evidence") or []
        if not evidence:
            lines.append("  - none")
            continue
        for item in evidence:
            mark = plan_model.evidence_mark(item, root)
            suffix = f" exit {item['exit']}" if "exit" in item else ""
            if mark:
                suffix += f" {mark}"
            lines.append(f"  - {item.get('kind')}: [{item.get('ref')}]({item.get('ref')}){suffix}")
    lines.extend(["", "## Open items", ""])
    lines.extend(plan_model.open_items(plan) or ["none"])
    lines.append("")
    return "\n".join(lines)


def render_walkthrough_html(plan: dict, root: Path | None = None) -> str:
    body = ["<h1>Walkthrough</h1>", "<h2>Goal</h2>", f"<p>{html.escape(str(plan.get('goal') or plan.get('explanation') or 'Plan'))}</p>", "<h2>Steps</h2>", "<ul>"]
    for step in plan.get("steps") or []:
        body.append(f"<li>{html.escape(step['id'])} {html.escape(str(step.get('status') or ''))}: {html.escape(step.get('title') or '')}</li>")
    body.extend(["</ul>", "<h2>Changes made</h2>", "<ul>"])
    changes = plan_model.changes_lines(plan) or ["not available"]
    body.extend(f"<li>{html.escape(line)}</li>" for line in changes)
    body.extend(["</ul>", "<h2>Validation results</h2>", "<ul>"])
    for step in plan.get("steps") or []:
        body.append(f"<li>{html.escape(step['id'])} {html.escape(step.get('title') or '')}")
        evidence = step.get("evidence") or []
        if not evidence:
            body.append("<p>none</p></li>")
            continue
        for item in evidence:
            mark = plan_model.evidence_mark(item, root)
            suffix = f" exit {item['exit']}" if "exit" in item else ""
            if mark:
                suffix += f" {mark}"
            body.append(_html_evidence(item) + html.escape(suffix))
        body.append("</li>")
    body.extend(["</ul>", "<h2>Open items</h2>", "<ul>"])
    opened = plan_model.open_items(plan) or ["none"]
    body.extend(f"<li>{html.escape(line)}</li>" for line in opened)
    body.append("</ul>")
    return _html_shell("Walkthrough", "\n".join(body))


def resume_block(plan: dict, caps: ce_ui.Capabilities | None = None) -> str:
    uni = True if caps is None else bool(caps.unicode)
    lines = [render_term(plan, caps).rstrip("\n")]
    for comment in (plan.get("approval") or {}).get("comments") or []:
        st = _sanitize_inline(comment.get("step") or "", ascii_only=not uni)
        tx = _sanitize_inline(comment.get("text") or "", ascii_only=not uni)
        lines.append(f"comment {st}: {tx}")
    return "\n".join(lines) + "\n"
