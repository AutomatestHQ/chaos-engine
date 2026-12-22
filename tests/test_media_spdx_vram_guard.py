"""Commercial model allowlist and VRAM/SPDX guard (#1194)."""
from __future__ import annotations
import json, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import supply_chain_guard as guard

class MediaTests(unittest.TestCase):
    def test_allowlist_and_block(self):
        allow = json.loads((ROOT / "harness/contracts/commercial_model_allowlist.json").read_text(encoding="utf-8"))
        ids = {m["id"] for m in allow["models"]}
        self.assertTrue({"BEN2", "silero-vad", "demucs"} <= ids)
        for row in allow["models"]:
            self.assertTrue({"weights_spdx", "backbone_spdx"} <= set(row))
            self.assertNotIn("file_sha256", row)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "note.md"
            path.write_text("BiRefNet_HR-matting peak_vram_mib: 5110\n", encoding="utf-8")
            found = guard.scan([path])
            self.assertTrue(any("SC12-BIREFNET-HR" in x or "SC12-VRAM" in x for x in found), found)
