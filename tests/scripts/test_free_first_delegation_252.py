"""Test."""
from __future__ import annotations
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(ROOT)
from hooks._part_loader import load_module as _load_mod
class FreeFirstDelegation252Test(unittest.TestCase):
    def test_opencode_variant_defaults_to_high(self) -> None:
        dispatch = _load_mod("ce_dispatch_free_first_252", skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py")
        argv = dispatch.opencode_argv({"opencode_model": "local/example"}, prompt="do the task", )
        variant_at = argv.index("--variant")
        self.assertEqual("high", argv[variant_at + 1])
        parsed = dispatch.parse_args(["argv", "--prompt", "do the task"])
        self.assertEqual("high", parsed.variant)
        self.assertNotEqual("medium", parsed.variant)
if __name__ == "__main__":
    unittest.main()
