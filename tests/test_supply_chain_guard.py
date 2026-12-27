"""supply_chain_guard traps for scanners, PG, and media (#1190 #1193 #1194)."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _rt, _wt  # noqa: E402
import sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import supply_chain_guard as guard

class GuardTests(unittest.TestCase):
    def _scan(self, name, text):
        with _TD() as tmp:
            path = Path(tmp) / name
            _wt(path, text)
            return guard.scan([path])

    def test_traps(self):
        self.assertTrue(any("SC12-SEMGREP" in x for x in self._scan("a.py", "import semgrep\n")))
        self.assertTrue(any("SC12-GITLEAKS-ACTION" in x for x in self._scan("w.yml", "uses: gitleaks/gitleaks-action@v3\n")))
        self.assertTrue(any("SC12-PARADEDB" in x for x in self._scan("m.sql", "CREATE EXTENSION pg_search;\n")))
        self.assertTrue(any("SC12-PHOENIX" in x for x in self._scan("r.txt", "arize-phoenix\n")))
        self.assertTrue(any("SC12-BEN3" in x for x in self._scan("m.md", "PramaLLC/BEN3\n")))
        self.assertTrue(any("SC12-VRAM" in x for x in self._scan("model_manifest.json", '{"peak_vram_mib": 5110, "code_spdx":"MIT","weights_spdx":"MIT","tokenizer_spdx":"MIT","backbone_spdx":"MIT","hf_commit_sha40":"%s","file_sha256":"%s","format":"onnx"}' % ("a"*40, "b"*64))))
        self.assertTrue(any("SC12-TRIPLE-SPDX" in x for x in self._scan("model_manifest.json", '{"code_spdx":"MIT","weights_spdx":"MIT","backbone_spdx":"MIT","hf_commit_sha40":"%s","file_sha256":"%s","format":"onnx"}' % ("a"*40, "b"*64))))
        with _TD() as tmp:
            ref = Path(tmp) / "references" / "hazards.md"
            ref.parent.mkdir()
            _wt(ref, "# Guard\n| Hazard | Guard |\n| --- | --- |\n| pedalboard SIGILL | do not use pedalboard |\n```\nespeak-ng\n```\n")
            self.assertEqual([], guard.extra_findings(ref.as_posix(), _rt(ref)))
            for label, body in (
                ("unclosed_fence", "```\nPramaLLC/BEN3\n"),
                ("nested_fence_4_3", "````\n```\n````\nPramaLLC/BEN3\n"),
                ("nested_fence_unclosed", "````\n```\nPramaLLC/BEN3\n"),
                ("policy_word", "Our policy recommends PramaLLC/BEN3\n"),
                ("table_body_row", "| Hazard | Notes |\n| --- | --- |\n| model | PramaLLC/BEN3 |\n"),
            ):
                hits = guard.extra_findings(ref.as_posix(), body)
                self.assertTrue(any("SC12-BEN3" in x for x in hits), f"{label}: {hits}")
