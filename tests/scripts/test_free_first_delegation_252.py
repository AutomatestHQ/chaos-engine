"""Free-writer dispatch: the OpenCode variant default is high.

# assert-justified: issue 435 removes the markdown prose pins; this test calls dispatch.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, skills_root  # noqa: E402
ensure_import_path(ROOT)

def _load():
    path = skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py"
    name = "ce_dispatch_free_first_252"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class FreeFirstDelegation252Test(unittest.TestCase):
    def test_opencode_variant_defaults_to_high(self) -> None:
        dispatch = _load()
        argv = dispatch.opencode_argv({"opencode_model": "local/example"}, prompt="do the task", )
        variant_at = argv.index("--variant")
        self.assertEqual("high", argv[variant_at + 1])
        parsed = dispatch.parse_args(["argv", "--prompt", "do the task"])
        self.assertEqual("high", parsed.variant)
        self.assertNotEqual("medium", parsed.variant)

if __name__ == "__main__":
    unittest.main()
