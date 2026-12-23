"""Wave 10 VoiceStudio clean-room guards (#1226)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import ml_loader_lint as mll  # noqa: E402


class Wave10VoiceStudioGuardsTest(unittest.TestCase):
    def test_allowlist_has_three_spdx_axes_and_passes_lint(self) -> None:
        path = ROOT / "harness/contracts/commercial_model_allowlist.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(doc["models"])
        for row in doc["models"]:
            self.assertTrue(str(row.get("tokenizer_spdx", "")).strip())
        self.assertEqual(mll.lint_manifest(doc, path.name), [])
        self.assertEqual(mll.main([str(path)]), 0)

    def test_torch_load_weights_only_ast(self) -> None:
        bad = [
            'import torch\ntorch.load("a.bin")\n',
            'import torch\ntorch.load("a.bin", weights_only=False)\n',
            'import torch\ntorch.load("a.bin", weights_only=flag)\n',
            'from torch import load as tl\ntl("a.bin")\n',
            'import torch.serialization as ts\nts.load("a.bin")\n',
        ]
        for src in bad:
            hits = mll.lint_python_source(src, "bad.py")
            self.assertTrue(any(h.startswith("ML-TORCH-LOAD-UNSAFE:") for h in hits), (src, hits))
        ok = 'import torch\ntorch.load("a.bin", weights_only=True)\n'
        self.assertEqual(mll.lint_python_source(ok, "ok.py"), [])

    def test_trust_remote_code_requires_sha40_pin(self) -> None:
        sha = "a" * 40
        bad = [
            'M.from_pretrained("org/m", trust_remote_code=True)\n',
            'M.from_pretrained("org/m", trust_remote_code=True, revision="main")\n',
            'M.from_pretrained("org/m", trust_remote_code=flag)\n',
        ]
        for src in bad:
            hits = mll.lint_python_source(src, "rc.py")
            self.assertTrue(any(h.startswith("ML-TRUST-REMOTE-CODE:") for h in hits), (src, hits))
        self.assertEqual(
            mll.lint_python_source(f'M.from_pretrained("org/m", trust_remote_code=True, revision="{sha}")\n', "ok.py"),
            [],
        )
        self.assertEqual(mll.lint_python_source('M.from_pretrained("org/m", trust_remote_code=False)\n', "ok.py"), [])

    def test_manifest_flags_missing_axes(self) -> None:
        self.assertEqual(
            mll.lint_manifest({"models": [{"id": "m1", "code_spdx": "MIT"}]}, "m.json"),
            ["ML-MODEL-SPDX-MISSING:m.json:m1:weights_spdx,tokenizer_spdx"],
        )
        self.assertEqual(
            mll.lint_manifest({"models": [{"id": "m2", "weights_spdx": "MIT", "tokenizer_spdx": "MIT"}]}, "m.json"),
            ["ML-MODEL-SPDX-MISSING:m.json:m2:code_spdx"],
        )
        self.assertEqual(
            mll.lint_manifest({"models": [{"id": "m3", "code_spdx": "MIT", "weights_spdx": "MIT", "tokenizer_spdx": "   "}]}, "m.json"),
            ["ML-MODEL-SPDX-MISSING:m.json:m3:tokenizer_spdx"],
        )
        bad_lic = mll.lint_manifest({"models": [{"id": "m4", "code_spdx": "AGPL-3.0-only", "weights_spdx": "CC-BY-NC-4.0", "tokenizer_spdx": "GPL-3.0"}]}, "m.json")
        self.assertEqual(len(bad_lic), 3)
        self.assertTrue(all("ML-MODEL-SPDX-DISALLOWED" in x for x in bad_lic))

    def test_safe_basename_cross_os_rules(self) -> None:
        reserved = ["CON", "con.txt", "NUL", "nul.wav", "AUX", "PRN", "COM1", "com9.json", "LPT1", "lpt9.bin", "CON .txt"]
        for name in reserved:
            self.assertIn("RESERVED_WIN_STEM", mll.validate_safe_basename(name), name)
        self.assertIn("TRAILING_DOT_OR_SPACE", mll.validate_safe_basename("clip."))
        self.assertIn("TRAILING_DOT_OR_SPACE", mll.validate_safe_basename("clip "))
        for bad in ("a\x00b", "a\nb", "a\x7fb"):
            self.assertIn("CONTROL_CHAR", mll.validate_safe_basename(bad), repr(bad))
        for bad in ("a/b.wav", "a\\b.wav"):
            self.assertIn("PATH_SEP", mll.validate_safe_basename(bad), bad)
        for bad in ("clip:ads.wav", "a?b.wav", "a*b.wav", "a<b.wav"):
            self.assertIn("ILLEGAL_WIN_CHAR", mll.validate_safe_basename(bad), bad)
        for bad in ("", ".", ".."):
            self.assertEqual(mll.validate_safe_basename(bad), ["EMPTY"], bad)
        self.assertIn("UTF8_TOO_LONG", mll.validate_safe_basename("a" * 241))
        self.assertIn("UTF8_TOO_LONG", mll.validate_safe_basename("\u00e9" * 121))
        for good in ("a" * 240, "\u00e9" * 120, "console.wav", "com10.wav", "lpt0.wav", "take-01.wav"):
            self.assertEqual(mll.validate_safe_basename(good), [], good)

    def test_cli_nonzero_and_parse_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_py = Path(tmp) / "unsafe.py"
            bad_py.write_text('import torch\ntorch.load("x")\n', encoding="utf-8")
            self.assertEqual(mll.main([str(bad_py)]), 1)
            syn = Path(tmp) / "syn.py"
            syn.write_text("def broken(:\n", encoding="utf-8")
            self.assertTrue(any("ML-PARSE-ERROR" in h for h in mll.lint_paths([syn])))

    def test_reference_cards_present(self) -> None:
        lic = (ROOT / "harness/skills/data-and-ai-systems/references/three-axis-model-license-and-loader-safety.md").read_text(encoding="utf-8")
        ops = (ROOT / "harness/skills/local-runtimes/references/cross-os-pytorch-audio-guards.md").read_text(encoding="utf-8")
        for tok in ("code_spdx", "weights_spdx", "tokenizer_spdx", "weights_only=True", "trust_remote_code=True"):
            self.assertIn(tok, lic)
        for tok in (
            "pedalboard",
            "setuptools",
            "pkg_resources",
            "FOR_DISABLE_CONSOLE_CTRL_HANDLER",
            "TORCH_COMPILE_DISABLE",
            "TORCHDYNAMO_DISABLE",
            "TORCHINDUCTOR_DISABLE",
            "BrokenPipeError",
            "CON",
            "240",
        ):
            self.assertIn(tok, ops)


if __name__ == "__main__":
    unittest.main()
