"""Watch pack #399: injected frames, citation timestamps, no pasted frames."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "addons/design-skills/scripts/watch_pack.py"
FIXTURE = ROOT / "tests/fixtures/watch-399"
PY = sys.executable

# 1x1 PNG. The pack copies it; reviews must not inline full-resolution frames.
_PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01" b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDAT\x08\xd7c\xf8\xcf" b"\xc0\x00\x00\x00\x03\x00\x01\x00\x05\xfe\xd4\xef\x00\x00\x00\x00IEND" b"\xaeB`\x82")

def _env_without_extract_bins() -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = ""
    return env

def _run(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([PY, str(SCRIPT), *args], check=False, capture_output=True, text=True, env=env if env is not None else _env_without_extract_bins(), )

def _ensure_fixture_frames() -> None:
    FIXTURE.mkdir(parents=True, exist_ok=True)
    for name in ("frame-000.png", "frame-004.png"):
        path = FIXTURE / name
        if not path.is_file():
            path.write_bytes(_PNG)

def test_injected_pack_when_binaries_absent(tmp_path: Path) -> None:
    _ensure_fixture_frames()
    out = tmp_path / "pack"
    proc = _run(["build", "--out", str(out), "--frames", str(FIXTURE / "frames.json"), "--cues", str(FIXTURE / "cues.json"), "--video", str(FIXTURE / "missing.mp4"), ])
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] == "env-unavailable"
    assert "ffmpeg" in payload["missing"]
    assert (out / "contact-sheet.md").is_file()
    assert (out / "transcript.json").is_file()
    assert (out / "ARTIFACTS.md").is_file()
    sheet = (out / "contact-sheet.md").read_text(encoding="utf-8")
    assert "0:04" in sheet
    assert "0:00" in sheet
    art = (out / "ARTIFACTS.md").read_text(encoding="utf-8")
    assert "contact-sheet.md" in art
    assert "transcript.json" in art
    assert "env-unavailable" in art

def test_empty_transcript_is_recorded(tmp_path: Path) -> None:
    _ensure_fixture_frames()
    out = tmp_path / "pack"
    proc = _run(["build", "--out", str(out), "--frames", str(FIXTURE / "frames.json")])
    assert proc.returncode == 0, proc.stderr
    transcript = json.loads((out / "transcript.json").read_text(encoding="utf-8"))
    assert transcript["cues"] == []
    art = (out / "ARTIFACTS.md").read_text(encoding="utf-8")
    assert "transcript.json" in art
    assert "contact-sheet.md" in art

def test_cite_title_at_tile_or_cue(tmp_path: Path) -> None:
    _ensure_fixture_frames()
    out = tmp_path / "pack"
    built = _run(["build", "--out", str(out), "--frames", str(FIXTURE / "frames.json"), "--cues", str(FIXTURE / "cues.json"), ])
    assert built.returncode == 0, built.stderr

    ok = _run(["cite", "--pack", str(out), "--text", "at 0:04 the title is X"])
    assert ok.returncode == 0, ok.stdout
    assert json.loads(ok.stdout)["ok"] is True

    missing = _run(["cite", "--pack", str(out), "--text", "at 0:05 the title is X"])
    assert missing.returncode == 1
    assert json.loads(missing.stdout)["ok"] is False

    cue_only_frames = tmp_path / "frames-no-004.json"
    cue_only_frames.write_text(json.dumps({"frames": [{"t": "0:00", "path": str(FIXTURE / "frame-000.png")}]}), encoding="utf-8", )
    cue_pack = tmp_path / "cue-pack"
    cue_built = _run(["build", "--out", str(cue_pack), "--frames", str(cue_only_frames), "--cues", str(FIXTURE / "cues.json"), ])
    assert cue_built.returncode == 0, cue_built.stderr
    via_cue = _run(["cite", "--pack", str(cue_pack), "--text", "at 0:04 the title is X"])
    assert via_cue.returncode == 0, via_cue.stdout

    tile_only_cues = tmp_path / "no-cues.json"
    tile_only_cues.write_text(json.dumps({"cues": []}), encoding="utf-8")
    tile_pack = tmp_path / "tile-pack"
    tile_built = _run(["build", "--out", str(tile_pack), "--frames", str(FIXTURE / "frames.json"), "--cues", str(tile_only_cues), ])
    assert tile_built.returncode == 0, tile_built.stderr
    via_tile = _run(["cite", "--pack", str(tile_pack), "--text", "at 0:04 the title is X"])
    assert via_tile.returncode == 0, via_tile.stdout

    on_screen = _run(["cite", "--pack", str(out), "--text", "the logo is red"])
    assert on_screen.returncode == 1
    assert any(item.startswith("uncited-claim:") for item in json.loads(on_screen.stdout)["problems"])

def test_thirty_inlined_full_frames_fail(tmp_path: Path) -> None:
    frames = "\n".join(f"![frame {i}](data:image/png;base64,AAAA{i})" for i in range(30))
    report = tmp_path / "report.md"
    report.write_text(f"# notes\n\n{frames}\n", encoding="utf-8")
    proc = _run(["lint-report", "--report", str(report)])
    assert proc.returncode == 1
    problems = json.loads(proc.stdout)["problems"]
    assert any(item.startswith("pasted-frames:") for item in problems)

    named = "\n".join(f"![f](frames/frame-full-{i:02d}.png)" for i in range(30))
    named_path = tmp_path / "named.md"
    named_path.write_text(named, encoding="utf-8")
    named_proc = _run(["lint-report", "--report", str(named_path)])
    assert named_proc.returncode == 1

    tiles = "\n".join(f"![tile](tiles/tile-{i:03d}-004.png)" for i in range(30))
    tile_report = tmp_path / "tiles.md"
    tile_report.write_text(tiles + "\n", encoding="utf-8")
    tile_proc = _run(["lint-report", "--report", str(tile_report)])
    assert tile_proc.returncode == 1
    assert any(item.startswith("pasted-frames:") for item in json.loads(tile_proc.stdout)["problems"])

    one = tmp_path / "one.md"
    one.write_text("See the sheet.\n\n![sheet](contact-sheet.md)\n", encoding="utf-8")
    one_proc = _run(["lint-report", "--report", str(one)])
    assert one_proc.returncode == 0, one_proc.stdout

def test_video_without_frames_is_env_unavailable_not_a_crash() -> None:
    proc = _run(["build", "--out", "/tmp/unused-watch-pack", "--video", "clip.mp4"])
    assert proc.returncode == 0, proc.stderr
    assert "Traceback" not in proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] == "env-unavailable"
    assert payload["missing"]
