"""Tests for check_mobile_narrow_pty_and_trampolines.py."""
from __future__ import annotations
import fcntl, json, os, pty, struct, subprocess, sys, tempfile, termios, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci/check_mobile_narrow_pty_and_trampolines.py"
sys.path.insert(0, str(ROOT / "scripts/ci"))
import check_mobile_narrow_pty_and_trampolines as g  # noqa: E402

class TestStageMeta(unittest.TestCase):
    def _ok(self) -> dict[str, str]:
        return {"repository": "AutomatestHQ/chaos-engine", "ref": "main", "commit": "a" * 40, "tarball_sha256": "b" * 64}
    def test_valid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".ce-stage-meta.json"; p.write_text(json.dumps(self._ok()))
            self.assertEqual(g.StageMetaV1Validator.validate_file(p), [])
    def test_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            r, l = Path(td) / "r", Path(td) / "l"; r.write_text(json.dumps(self._ok())); os.symlink(r, l)
            self.assertTrue(g.StageMetaV1Validator.validate_file(l))
    def test_bad_sha(self) -> None:
        d = self._ok(); d["commit"] = "x"; d["tarball_sha256"] = "y"
        self.assertGreaterEqual(len(g.StageMetaV1Validator.validate_payload(d)), 2)
    def test_oversized(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "m.json"; p.write_text("{" + " " * (g.MAX_META_BYTES + 8) + "}")
            self.assertTrue(g.StageMetaV1Validator.validate_file(p))

class TestGeometryAndChannels(unittest.TestCase):
    def test_matrix(self) -> None:
        r = g.NarrowPtyGeometryGate(ROOT).run(strict=False)
        self.assertTrue(r["ok"], r["errors"]); self.assertEqual(r["cells"], 15)
    def test_pty_38x69(self) -> None:
        m, s = pty.openpty()
        try:
            fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack("HHHH", 38, 69, 0, 0))
            z = os.get_terminal_size(s); self.assertEqual((z.lines, z.columns), (38, 69))
        finally:
            os.close(s); os.close(m)
    def test_channel_leak(self) -> None:
        lines = ["DONE ok", "probing hooks: claude", "fetching..."]
        self.assertEqual(len(g.ReporterChannelContract.audit_done_scrollback(lines)), 2)
        tr, tm = g.ReporterChannelContract.partition(lines); self.assertEqual((len(tr), tm), (2, ["DONE ok"]))
    def test_cli_json_manifest(self) -> None:
        r = subprocess.run([sys.executable, str(SCRIPT), "--json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(json.loads(r.stdout)["geometry"]["cells"], 15)
        m = subprocess.run([sys.executable, str(SCRIPT), "--emit-manifest"], capture_output=True, text=True)
        self.assertEqual(m.returncode, 0); mf = json.loads(m.stdout)
        for n in ("install", "install.sh", "install.ps1"): self.assertEqual(len(mf[n]["sha256"]), 64)

if __name__ == "__main__":
    unittest.main()
