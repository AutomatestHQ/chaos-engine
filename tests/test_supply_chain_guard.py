"""supply_chain_guard traps for scanners, PG, and media (#1190 #1193 #1194)."""
from __future__ import annotations
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import supply_chain_guard as guard

class GuardTests(unittest.TestCase):
    def _scan(self, name, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            path.write_text(text, encoding="utf-8")
            return guard.scan([path])

    def test_traps(self):
        self.assertTrue(any("SC12-SEMGREP" in x for x in self._scan("a.py", "import semgrep\n")))
        self.assertTrue(any("SC12-GITLEAKS-ACTION" in x for x in self._scan("w.yml", "uses: gitleaks/gitleaks-action@v3\n")))
        self.assertTrue(any("SC12-PARADEDB" in x for x in self._scan("m.sql", "CREATE EXTENSION pg_search;\n")))
        self.assertTrue(any("SC12-PHOENIX" in x for x in self._scan("r.txt", "arize-phoenix\n")))
        self.assertTrue(any("SC12-BEN3" in x for x in self._scan("m.md", "PramaLLC/BEN3\n")))
        self.assertTrue(any("SC12-VRAM" in x for x in self._scan("model_manifest.json", '{"peak_vram_mib": 5110, "code_spdx":"MIT","weights_spdx":"MIT","backbone_spdx":"MIT","hf_commit_sha40":"%s","file_sha256":"%s","format":"onnx"}' % ("a"*40, "b"*64))))
