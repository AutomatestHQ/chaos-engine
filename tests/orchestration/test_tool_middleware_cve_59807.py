"""Safe file upload path middleware (#1188 / CVE-2026-59807)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.orchestration.tool_middleware import FileUploadAbortedError, assert_safe_file_upload_path

class UploadTests(unittest.TestCase):
    def test_blocks_escape_and_ssh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            ok = root / "note.txt"
            ok.write_text("x", encoding="utf-8")
            self.assertEqual(assert_safe_file_upload_path(ok, [root]), ok.resolve())
            ssh = Path(tmp) / ".ssh" / "id_rsa"
            ssh.parent.mkdir()
            ssh.write_text("k", encoding="utf-8")
            with self.assertRaises(FileUploadAbortedError):
                assert_safe_file_upload_path(ssh, [root, ssh.parent])
            with self.assertRaises(FileUploadAbortedError):
                assert_safe_file_upload_path(Path(tmp) / "outside.txt", [root])
