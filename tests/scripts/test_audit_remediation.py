"""Regression contracts for issue #596 owned-file remediation."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWNED_HOOKS = (ROOT / "harness/hooks/delegation_gate.py", ROOT / "harness/hooks/read_dedupe.py", ROOT / "harness/hooks/continuation_gate.py", )

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module

class AuditRemediationTests(unittest.TestCase):
    def test_undefined_name_gate_is_clean(self) -> None:
        module = _load("check_undefined_names", ROOT / "scripts/ci/check_undefined_names.py")
        self.assertEqual(module.findings(ROOT), [])

    def test_join_parts_keeps_one_future_import(self) -> None:
        """Python 3.14 rejects mid-file future imports in concatenated *_parts."""
        import tempfile

        module = _load("check_undefined_names", ROOT / "scripts/ci/check_undefined_names.py")
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "a.py").write_text('"""a"""\n\nfrom __future__ import annotations\n\nX = 1\n', encoding="utf-8", )
            (directory / "b.py").write_text('"""b"""\n\nfrom __future__ import annotations\n\nY = X + 1\n', encoding="utf-8", )
            source = module._join_parts(sorted(directory.glob("*.py")))
        self.assertEqual(source.count("from __future__ import"), 1)
        self.assertTrue(source.lstrip().startswith("from __future__ import"))
        import symtable

        table = symtable.symtable(source, "parts", "exec")
        self.assertIsNotNone(table)

    def test_atomic_write_json_replaces_and_cleans_temp(self) -> None:
        module = _load("atomic_io", ROOT / "harness/runtime/atomic_io.py")
        target = Path(self.id().replace(".", "_") + ".json")
        directory = ROOT / ".chaos-engine-state" / "audit-596"
        path = directory / target.name
        module.atomic_write_json(path, {"b": 1, "a": 2})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"a": 2, "b": 1})
        self.assertEqual(list(directory.glob("*.tmp")), [])
        original = module._replace

        def boom(source: Path, dest: Path) -> None:
            raise OSError("simulated")

        module._replace = boom
        try:
            with self.assertRaises(OSError):
                module.atomic_write_json(path, {"c": 3})
        finally:
            module._replace = original
        self.assertEqual(list(directory.glob("*.tmp")), [])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"a": 2, "b": 1})
        path.unlink()

    def test_loader_returns_same_module(self) -> None:
        module = _load("ce_loader", ROOT / "harness/runtime/_loader.py")
        path = ROOT / "harness/runtime/atomic_io.py"
        first = module.load_cached("ce_audit_atomic_io", path)
        second = module.load_cached("ce_audit_atomic_io", path)
        self.assertIs(first, second)

    def test_owned_hooks_pass_timeout(self) -> None:
        for path in OWNED_HOOKS:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not (isinstance(func, ast.Attribute) and func.attr == "run" and isinstance(func.value, ast.Name) and func.value.id == "subprocess"):
                    continue
                self.assertTrue(any(keyword.arg == "timeout" for keyword in node.keywords), f"{path.name}:{node.lineno} missing timeout", )

    def test_workflow_index_and_topics_fit(self) -> None:
        index = ROOT / "harness/references/execution-workflows.md"
        self.assertLessEqual(index.stat().st_size, 8 * 1024)
        topics = list((ROOT / "harness/references/workflows").glob("*.md"))
        self.assertTrue(topics)
        for topic in topics:
            self.assertLessEqual(topic.stat().st_size, 15 * 1024, topic.name)
        text = index.read_text(encoding="utf-8")
        for topic in topics:
            self.assertIn(topic.name, text)

if __name__ == "__main__":
    sys.exit(unittest.main())
