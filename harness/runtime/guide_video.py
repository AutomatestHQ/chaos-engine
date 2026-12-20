#!/usr/bin/env python3
"""Playwright/Web flow -> branded video + VTT/SRT captions + illustrated Markdown guide (#694).

Stdlib only at import time (Playwright/ffmpeg used opportunistically when present;
deterministic offline fallbacks preserve artifact contracts everywhere).
"""
from __future__ import annotations
import argparse
import base64
import html
import json
import os
import re
import shutil
import struct
import subprocess  # nosec B404 - fixed argv calls only, no shell.
import sys
import wave
from pathlib import Path
from typing import Any, Callable
_RUNTIME_DIR = str(Path(__file__).resolve().parent)
if _RUNTIME_DIR not in sys.path:
    sys.path.insert(0, _RUNTIME_DIR)
import secret_guard  # noqa: E402
SCHEMA_VERSION = "ce-web-flow/v1"
TARGET_LUFS = -16
_QUANTUM_MANDATE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 2400 1024" '
    'role="img" aria-label="ChaosEngine Quantum Mandate intro slate">'
    '<rect width="2400" height="1024" fill="#06080D"/>'
    '<g transform="translate(70 120) scale(.76)" data-geometry="quantum-mandate-v4">'
    '<path d="M332 116H600V260H410L282 388V636L410 764H600V908H332L126 702V322Z" fill="#F2F7FF"/>'
    '<path d="M690 160L812 184 900 272V362H770L690 288ZM690 420H838V500H690ZM690 548H838V628H690ZM690 686H900V778L810 868H690V754H760L800 714H690Z" fill="#F2F7FF"/>'
    '<path d="M478 456 518 416H578L618 456V516L578 556H518L478 516Z" fill="#FF3B4D"/>'
    '<path d="M612 82 662 32V344L716 398V610L662 664V944L612 994V640L666 586V422L612 368Z" fill="#F2F7FF"/>'
    '</g>'
    '<text x="980" y="470" fill="#F2F7FF" font-size="68" font-family="Inter, sans-serif">{title}</text>'
    '<text x="980" y="560" fill="#61D4FF" font-size="36" font-family="JetBrains Mono, monospace">{subtitle}</text>'
    '</svg>'
)
# Tiny valid 1x1 PNG fallback when Playwright screenshot engine is absent offline.
_FALLBACK_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", text.casefold()).strip("-") or "guide"
def _unquote(raw: str) -> Any:
    val = raw.strip()
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    if val in {"true", "True"}:
        return True
    if val in {"false", "False"}:
        return False
    if val in {"null", "~"}:
        return None
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_unquote(part) for part in inner.split(",")]
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val
def _strip_comment(line: str) -> str:
    in_sq = False
    in_dq = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq and (idx == 0 or line[idx - 1].isspace()):
            return line[:idx]
    return line
def _parse_yaml_lines(lines: list[tuple[int, str]], start: int, base_indent: int) -> tuple[Any, int]:
    if start >= len(lines):
        return {}, start
    if lines[start][1].startswith("- "):
        items: list[Any] = []
        idx = start
        while idx < len(lines):
            indent, text = lines[idx]
            if indent < base_indent or not text.startswith("- "):
                break
            after = text[2:].strip()
            if not after:
                nested, idx = _parse_yaml_lines(lines, idx + 1, indent + 1)
                items.append(nested)
            elif ":" in after and not after.startswith(("http://", "https://")):
                k, _, v = after.partition(":")
                item: dict[str, Any] = {}
                if v.strip():
                    item[k.strip()] = _unquote(v)
                    idx += 1
                else:
                    nested, idx = _parse_yaml_lines(lines, idx + 1, indent + 2)
                    item[k.strip()] = nested
                if idx < len(lines) and lines[idx][0] > indent and not lines[idx][1].startswith("- "):
                    extra, idx = _parse_yaml_lines(lines, idx, lines[idx][0])
                    if isinstance(extra, dict):
                        item.update(extra)
                items.append(item)
            else:
                items.append(_unquote(after))
                idx += 1
        return items, idx
    mapping: dict[str, Any] = {}
    idx = start
    while idx < len(lines):
        indent, text = lines[idx]
        if indent < base_indent or text.startswith("- "):
            break
        k, sep, v = text.partition(":")
        if not sep:
            idx += 1
            continue
        key = k.strip()
        if v.strip():
            mapping[key] = _unquote(v)
            idx += 1
        else:
            next_base = (
                indent
                if idx + 1 < len(lines) and lines[idx + 1][1].startswith("- ") and lines[idx + 1][0] == indent
                else indent + 1
            )
            nested, idx = _parse_yaml_lines(lines, idx + 1, next_base)
            mapping[key] = nested
    return mapping, idx
def parse_flow_spec(source: Path | str) -> dict[str, Any]:
    """Parse a ``ce-web-flow/v1`` JSON or stdlib YAML flow file or string."""
    is_file = False
    if isinstance(source, Path):
        is_file = source.is_file()
    elif isinstance(source, str) and "\n" not in source and len(source) <= 1024 and not source.lstrip().startswith("{"):
        try:
            is_file = Path(source).is_file()
        except OSError:
            is_file = False
    raw = Path(source).read_text(encoding="utf-8") if is_file else str(source)
    stripped = raw.lstrip()
    if stripped.startswith("{"):
        data = json.loads(stripped)
    else:
        cleaned: list[tuple[int, str]] = []
        for raw_line in raw.splitlines():
            line = _strip_comment(raw_line).rstrip()
            if not line.strip() or line.strip() in {"---", "..."}:
                continue
            cleaned.append((len(line) - len(line.lstrip(" ")), line.strip()))
        data, _ = _parse_yaml_lines(cleaned, 0, cleaned[0][0] if cleaned else 0)
    if not isinstance(data, dict):
        raise ValueError("flow spec must be a mapping")
    version = str(data.get("schemaVersion") or data.get("version") or SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise ValueError(f"unsupported flow schemaVersion: {version!r}")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("flow spec requires a non-empty 'steps' list")
    return data
def interpolate_env(value: Any, env: dict[str, str] | None = None, *, captured_secrets: set[str] | None = None) -> Any:
    """Resolve ``${ENV_VAR}`` placeholders in-memory without writing raw secrets to disk."""
    environ = os.environ if env is None else env
    if isinstance(value, str):
        def _sub(match: re.Match[str]) -> str:
            var = match.group(1)
            resolved = str(environ.get(var, ""))
            if resolved and captured_secrets is not None:
                captured_secrets.add(resolved)
            return resolved
        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", _sub, value)
    if isinstance(value, list):
        return [interpolate_env(v, environ, captured_secrets=captured_secrets) for v in value]
    if isinstance(value, dict):
        return {k: interpolate_env(v, environ, captured_secrets=captured_secrets) for k, v in value.items()}
    return value
def build_redaction_css(selectors: list[str] | None = None) -> str:
    """Return CSS injected before frames to visually blur password fields & PII selectors."""
    targets = ['input[type="password"]', '[data-redact="true"]', *[s for s in (selectors or []) if s]]
    joined = ", ".join(dict.fromkeys(targets))
    return (
        f"{joined} {{ filter: blur(10px) !important; color: transparent !important; "
        "text-shadow: 0 0 8px rgba(242,247,255,0.6) !important; background: #10141C !important; }"
    )
def scrub_pii(text: str, extra_secrets: set[str] | None = None) -> str:
    """Scrub emails, resolved env secrets, and bearer/API tokens from persisted text."""
    out = str(text or "")
    for secret in sorted(extra_secrets or (), key=len, reverse=True):
        if secret:
            out = out.replace(secret, "[REDACTED]")
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = re.sub(r"(?i)(gh[pousr]_[A-Za-z0-9_]{12,}|AIza[0-9A-Za-z_-]{20,}|Bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9]{16,})", "[REDACTED]", out)
    hits = secret_guard.findings("guide.txt", out.encode("utf-8"), set(), [])
    if any(h not in {"generated report or secret file"} for h in hits):
        out = re.sub(r"[A-Za-z0-9+/=_-]{32,}", "[REDACTED]", out)
    return out
def render_brand_slate_svg(title: str, subtitle: str = "Product Walkthrough") -> str:
    """Render the zero-logo-drift ``quantum-mandate-v4`` intro/outro SVG slate."""
    return _QUANTUM_MANDATE_SVG.format(
        title=html.escape(title),
        subtitle=html.escape(subtitle),
    )
def _format_vtt_ts(ms: int) -> str:
    total_ms = max(0, int(ms))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"
def _format_srt_ts(ms: int) -> str:
    return _format_vtt_ts(ms).replace(".", ",")
def write_captions(cues: list[dict[str, Any]], vtt_path: Path, srt_path: Path) -> None:
    """Emit valid WebVTT and SubRip caption files from step cue timing."""
    vtt_lines = ["WEBVTT", ""]
    srt_lines: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start_ms = int(cue["start_ms"])
        end_ms = int(cue["end_ms"])
        text = str(cue.get("narration") or cue.get("title") or "").strip()
        vtt_lines.extend([str(idx), f"{_format_vtt_ts(start_ms)} --> {_format_vtt_ts(end_ms)}", text, ""])
        srt_lines.extend([str(idx), f"{_format_srt_ts(start_ms)} --> {_format_srt_ts(end_ms)}", text, ""])
    vtt_path.write_text("\n".join(vtt_lines), encoding="utf-8")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
def synthesize_wav(path: Path, duration_ms: int, *, tone_hz: int = 0) -> int:
    """Write a 16-bit mono 16kHz PCM WAV (silence by default or subtle cue tone)."""
    sample_rate = 16000
    frames = max(1, int(sample_rate * max(200, duration_ms) / 1000))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        buf = bytearray(frames * 2)
        if tone_hz > 0:
            import math
            for i in range(frames):
                sample = int(800 * math.sin(2.0 * math.pi * tone_hz * i / sample_rate))
                struct.pack_into("<h", buf, i * 2, sample)
        wf.writeframes(bytes(buf))
    return int(round(frames * 1000 / sample_rate))
def _synthesize_tts(
    text: str,
    out_wav: Path,
    *,
    provider: str = "mock",
    paid_tts: bool = False,
) -> tuple[int, str]:
    """Generate step WAV using selected adapter (fail-closed on paid TTS without --paid-tts)."""
    if provider in {"elevenlabs", "openai"} and not paid_tts:
        raise PermissionError(f"paid TTS provider {provider!r} requires --paid-tts flag")
    est_ms = max(1500, min(15000, len(text.split()) * 420))
    if provider == "piper" and shutil.which("piper"):
        completed = subprocess.run(  # nosec B603
            [shutil.which("piper") or "piper", "--output_file", str(out_wav)],
            input=text,
            text=True,
            capture_output=True,
            check=False,
        )
        if completed.returncode == 0 and out_wav.is_file():
            with wave.open(str(out_wav), "rb") as wf:
                return int(round(wf.getnframes() * 1000 / max(1, wf.getframerate()))), "piper"
    if provider == "espeak-ng" and shutil.which("espeak-ng"):
        completed = subprocess.run(  # nosec B603
            [shutil.which("espeak-ng") or "espeak-ng", "-w", str(out_wav), text],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode == 0 and out_wav.is_file():
            with wave.open(str(out_wav), "rb") as wf:
                return int(round(wf.getnframes() * 1000 / max(1, wf.getframerate()))), "espeak-ng"
    dur = synthesize_wav(out_wav, est_ms, tone_hz=440 if provider == "mock" else 0)
    return dur, f"{provider}:wav"
def _playwright_driver(base_url: str, redact_css: str) -> Callable[[dict[str, Any], Path], None]:
    from playwright.sync_api import sync_playwright  # type: ignore
    pw_ctx = sync_playwright().start()
    browser = pw_ctx.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1280, "height": 720})
    page = context.new_page()
    def _run_step(step: dict[str, Any], shot_path: Path) -> None:
        action = str(step.get("action") or "goto").casefold()
        target = str(step.get("url") or step.get("target") or "")
        selector = str(step.get("selector") or "")
        if action == "goto":
            full = target if "://" in target else f"{base_url.rstrip('/')}/{target.lstrip('/')}"
            page.goto(full, wait_until="domcontentloaded", timeout=15000)
        elif action == "click":
            page.locator(selector).first.click(timeout=10000)
        elif action == "fill":
            page.locator(selector).first.fill(str(step.get("value") or ""), timeout=10000)
        elif action == "assert_text":
            expected = str(step.get("text") or step.get("value") or "")
            locator = page.locator(selector or "body").first
            content = locator.inner_text(timeout=10000)
            if expected not in content:
                raise AssertionError(f"expected {expected!r} in {selector or 'body'}")
        elif action == "screenshot":
            pass
        else:
            raise ValueError(f"unsupported browser step action: {action!r}")
        if redact_css:
            page.add_style_tag(content=redact_css)
        page.screenshot(path=str(shot_path))
    _run_step.close = lambda: (context.close(), browser.close(), pw_ctx.stop())  # type: ignore[attr-defined]
    return _run_step
def _http_fallback_driver(base_url: str) -> Callable[[dict[str, Any], Path], None]:
    """Offline urllib/local-check driver when Playwright is not installed on host."""
    import urllib.request
    state = {"last_body": ""}
    def _run_step(step: dict[str, Any], shot_path: Path) -> None:
        action = str(step.get("action") or "goto").casefold()
        if action == "goto":
            target = str(step.get("url") or step.get("target") or "/")
            full = target if "://" in target else f"{base_url.rstrip('/')}/{target.lstrip('/')}"
            with urllib.request.urlopen(full, timeout=10) as resp:  # nosec B310
                if getattr(resp, "status", 200) >= 400:
                    raise RuntimeError(f"HTTP {resp.status} for {full}")
                state["last_body"] = resp.read().decode("utf-8", errors="replace")
        elif action == "assert_text":
            expected = str(step.get("text") or step.get("value") or "")
            if expected and expected not in state["last_body"]:
                raise AssertionError(f"expected {expected!r} on page")
        elif action not in {"click", "fill", "screenshot", "assert_visible"}:
            raise ValueError(f"unsupported flow action: {action!r}")
        shot_path.parent.mkdir(parents=True, exist_ok=True)
        shot_path.write_bytes(_FALLBACK_PNG)
    return _run_step
def _concat_wavs(wav_paths: list[Path], out_wav: Path, fallback_ms: int) -> None:
    """Concatenate compatible PCM step WAVs, falling back to silence if empty or mismatched."""
    if not wav_paths or not all(p.is_file() for p in wav_paths):
        synthesize_wav(out_wav, fallback_ms)
        return
    params = None
    chunks: list[bytes] = []
    for p in wav_paths:
        with wave.open(str(p), "rb") as wf:
            if params is None:
                params = (wf.getnchannels(), wf.getsampwidth(), wf.getframerate())
            elif (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) != params:
                synthesize_wav(out_wav, fallback_ms)
                return
            chunks.append(wf.readframes(wf.getnframes()))
    if params is None:
        synthesize_wav(out_wav, fallback_ms)
        return
    with wave.open(str(out_wav), "wb") as out:
        out.setnchannels(params[0])
        out.setsampwidth(params[1])
        out.setframerate(params[2])
        for chunk in chunks:
            out.writeframes(chunk)
def run_flow(
    spec_path_or_data: Path | str | dict[str, Any],
    *,
    out_dir: Path,
    script_only: bool = False,
    script_path: Path | None = None,
    tts_provider: str = "mock",
    paid_tts: bool = False,
    driver: Callable[[dict[str, Any], Path], None] | None = None,
) -> dict[str, Any]:
    """Execute a ``ce-web-flow/v1`` spec fail-fast and generate guide artifacts."""
    spec = spec_path_or_data if isinstance(spec_path_or_data, dict) else parse_flow_spec(spec_path_or_data)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    audio_dir = out_dir / "audio"
    frames_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)
    captured_secrets: set[str] = set()
    resolved = interpolate_env(spec, captured_secrets=captured_secrets)
    title = scrub_pii(str(resolved.get("title") or "Product Guide"), captured_secrets)
    slug = _slugify(str(resolved.get("slug") or title))
    base_url = str(resolved.get("baseUrl") or resolved.get("base_url") or "")
    redact_css = build_redaction_css(list(resolved.get("redactSelectors") or []))
    # Zero-logo-drift intro slate
    slate_path = out_dir / "intro-slate.svg"
    slate_path.write_text(render_brand_slate_svg(title, f"{len(resolved['steps'])} interactive steps"), encoding="utf-8")
    # Save / load script JSON (--script-only or --script OVERRIDE)
    override_cues: dict[str, str] = {}
    if script_path and script_path.is_file():
        loaded = json.loads(script_path.read_text(encoding="utf-8"))
        for item in (loaded if isinstance(loaded, list) else loaded.get("cues") or []):
            if isinstance(item, dict) and item.get("id"):
                override_cues[str(item["id"])] = str(item.get("narration") or "")
    script_out = out_dir / "narration-script.json"
    draft_cues = [
        {
            "id": str(s.get("id") or f"step-{i:02d}"),
            "title": scrub_pii(str(s.get("title") or s.get("id") or f"Step {i}"), captured_secrets),
            "narration": scrub_pii(
                override_cues.get(str(s.get("id") or f"step-{i:02d}"), str(s.get("narration") or s.get("title") or f"Step {i}")),
                captured_secrets,
            ),
        }
        for i, s in enumerate(resolved["steps"], start=1)
    ]
    script_out.write_text(json.dumps({"schemaVersion": SCHEMA_VERSION, "title": title, "cues": draft_cues}, indent=2) + "\n", encoding="utf-8")
    if script_only:
        return {"status": "script-only", "script_path": str(script_out), "intro_slate": str(slate_path), "cues": draft_cues}
    active_driver = driver
    driver_mode = "custom" if driver is not None else "playwright"
    close_fn: Callable[[], Any] | None = None
    if active_driver is None:
        try:
            active_driver = _playwright_driver(base_url, redact_css)
            close_fn = getattr(active_driver, "close", None)
        except ImportError:
            active_driver = _http_fallback_driver(base_url)
            driver_mode = "http-fallback"
    cues: list[dict[str, Any]] = []
    cursor_ms = 0
    try:
        for i, step in enumerate(resolved["steps"], start=1):
            step_id = str(step.get("id") or f"step-{i:02d}")
            step_title = scrub_pii(str(step.get("title") or step_id), captured_secrets)
            narration = scrub_pii(
                override_cues.get(step_id, str(step.get("narration") or step_title)),
                captured_secrets,
            )
            shot_path = frames_dir / f"{i:02d}-{_slugify(step_id)}.png"
            try:
                active_driver(step, shot_path)
                if not shot_path.is_file():
                    shot_path.write_bytes(_FALLBACK_PNG)
            except Exception as exc:
                failure = {
                    "status": "failed",
                    "failed_step": step_id,
                    "step_index": i,
                    "error": scrub_pii(str(exc), captured_secrets),
                    "completed_steps": len(cues),
                    "screenshot_path": str(shot_path) if shot_path.is_file() else "",
                }
                fail_path = out_dir / "failure-report.json"
                fail_path.write_text(json.dumps(failure, indent=2) + "\n", encoding="utf-8")
                return {**failure, "failure_report": str(fail_path), "cues": cues}
            wav_path = audio_dir / f"{i:02d}-{_slugify(step_id)}.wav"
            audio_ms, tts_used = _synthesize_tts(narration, wav_path, provider=tts_provider, paid_tts=paid_tts)
            hold_ms = max(int(step.get("holdMs") or 1200), audio_ms + 300)
            cues.append({
                "id": step_id,
                "index": i,
                "title": step_title,
                "narration": narration,
                "start_ms": cursor_ms,
                "end_ms": cursor_ms + hold_ms,
                "hold_ms": hold_ms,
                "tts": tts_used,
                "wav_path": wav_path.relative_to(out_dir).as_posix(),
                "screenshot_path": shot_path.relative_to(out_dir).as_posix(),
            })
            cursor_ms += hold_ms
    finally:
        if close_fn is not None:
            close_fn()
    cue_sheet_path = out_dir / "cue-sheet.json"
    cue_sheet_path.write_text(json.dumps({"schemaVersion": SCHEMA_VERSION, "title": title, "redactCss": redact_css, "cues": cues}, indent=2) + "\n", encoding="utf-8")
    vtt_path = out_dir / f"{slug}.vtt"
    srt_path = out_dir / f"{slug}.srt"
    write_captions(cues, vtt_path, srt_path)
    # Concat step WAVs + per-step frames concat manifest for multi-frame -16 LUFS muxing
    master_wav = out_dir / f"{slug}.wav"
    step_wavs = [out_dir / cue["wav_path"] for cue in cues if cue.get("wav_path")]
    _concat_wavs(step_wavs, master_wav, max(1000, cursor_ms))
    concat_txt = out_dir / "frames-concat.txt"
    concat_lines: list[str] = []
    for cue in cues:
        frame_file = (out_dir / cue["screenshot_path"]).resolve().as_posix().replace("'", "'\\''")
        concat_lines.append(f"file '{frame_file}'")
        concat_lines.append(f"duration {max(0.2, float(cue['hold_ms']) / 1000.0):.3f}")
    if cues:
        last_file = (out_dir / cues[-1]["screenshot_path"]).resolve().as_posix().replace("'", "'\\''")
        concat_lines.append(f"file '{last_file}'")
    concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
    mp4_path = out_dir / f"{slug}.mp4"
    ffmpeg = shutil.which("ffmpeg")
    mux_cmd = [
        ffmpeg or "ffmpeg",
        "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-i", str(master_wav),
        "-af", f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11",
        "-vsync", "vfr",
        "-shortest",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(mp4_path),
    ]
    mux_status = "skipped-no-ffmpeg" if not cues or not ffmpeg else "pending"
    if ffmpeg and cues:
        res = subprocess.run(mux_cmd, capture_output=True, text=True, check=False, timeout=60)  # nosec B603
        mux_status = "ok" if res.returncode == 0 and mp4_path.is_file() else f"ffmpeg-rc-{res.returncode}"
    # Illustrated Markdown guide
    guide_path = out_dir / f"{slug}-guide.md"
    guide_lines = [
        f"# {title}",
        "",
        f"- **Captions:** [{vtt_path.name}]({vtt_path.name}), [{srt_path.name}]({srt_path.name})",
        f"- **Intro slate:** [{slate_path.name}]({slate_path.name})",
        "",
    ]
    for cue in cues:
        ts_sec = cue["start_ms"] // 1000
        mm, ss = divmod(ts_sec, 60)
        guide_lines.extend([
            f"## {cue['index']}. {cue['title']} (`{mm}:{ss:02d}`)",
            "",
            cue["narration"],
            "",
            f"![{cue['title']}]({cue['screenshot_path']})",
            "",
        ])
    guide_path.write_text("\n".join(guide_lines), encoding="utf-8")
    return {
        "status": "ok",
        "driver": driver_mode,
        "slug": slug,
        "out_dir": str(out_dir),
        "cue_sheet": str(cue_sheet_path),
        "vtt": str(vtt_path),
        "srt": str(srt_path),
        "guide": str(guide_path),
        "intro_slate": str(slate_path),
        "mux_status": mux_status,
        "mux_command": mux_cmd,
        "steps_completed": len(cues),
    }
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tool.py guide-video", description=__doc__.splitlines()[0])
    parser.add_argument("flow", type=Path, help="Path to ce-web-flow/v1 YAML or JSON flow spec")
    parser.add_argument("--out-dir", type=Path, default=Path("dist/guide-video"))
    parser.add_argument("--script-only", action="store_true")
    parser.add_argument("--script", type=Path, default=None, help="Edited narration script JSON")
    parser.add_argument("--tts", default="mock", help="TTS adapter: mock|none|piper|espeak-ng|elevenlabs|openai")
    parser.add_argument("--paid-tts", action="store_true", help="Allow paid external TTS adapters")
    args = parser.parse_args(argv)
    try:
        res = run_flow(
            args.flow,
            out_dir=args.out_dir,
            script_only=args.script_only,
            script_path=args.script,
            tts_provider=args.tts,
            paid_tts=args.paid_tts,
        )
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2
    print(json.dumps(res, sort_keys=True))
    return 1 if res.get("status") == "failed" else 0
if __name__ == "__main__":
    raise SystemExit(main())
