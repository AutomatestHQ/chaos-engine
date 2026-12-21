"""Brain bridge anchors, temporal triples, explain, brain map, and grep redirect."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from runtime.repo_layout import runtime_root

ROOT = Path(__file__).resolve().parents[2]

def _load(name: str, relative: str):
    if relative.startswith("hooks/"):
        path = ROOT / "harness" / relative
    else:
        path = runtime_root(ROOT) / relative
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module

class BrainBridgeTest(unittest.TestCase):
    def test_anchor_supersede_and_explain(self) -> None:
        bridge = _load("ce_brain_bridge", "brain_bridge.py")
        self.assertEqual("harness/runtime/stores_parts/00.py::resolve_palace", bridge.canonical_anchor("harness\\runtime\\stores_parts\\00.py", "resolve_palace"), )
        project = Path(tempfile.mkdtemp())
        database = project / "knowledge_graph.sqlite3"
        with mock.patch.object(bridge, "_database", return_value=database):
            first = bridge.kg_record(project, subject="src/a.py::Old", predicate="chose", obj="sqlite", wing="chaosengine-harness", room="retrieve", )
            self.assertTrue(first["ok"])
            second = bridge.kg_record(project, subject="src/a.py::Old", predicate="chose", obj="hybrid", wing="chaosengine-harness", room="retrieve", supersedes="src/a.py::Old", )
            self.assertTrue(second["ok"])
            live = bridge.kg_query(project, "src/a.py::Old")
            self.assertEqual(["hybrid"], [row["object"] for row in live["triples"]])
            expired = bridge.kg_query(project, "src/a.py::Old", include_expired=True)
            self.assertEqual(2, len(expired["triples"]))
            with mock.patch.object(bridge, "_graphify_explain", return_value={"symbol": "Old", "degraded": False}):
                merged = bridge.explain_with_context(project, "src/a.py::Old")
        self.assertIn("structural", merged)
        self.assertIn("decisions", merged)
        self.assertFalse(merged["degraded"])
        self.assertIn("brain_bridge", (runtime_root(ROOT) / "brain_cli.py").read_text(encoding="utf-8"))
        cli = _load("ce_brain_cli_bridge", "brain_cli.py")
        import runtime.brain_bridge as live_bridge

        with mock.patch.object(live_bridge, "explain_with_context", return_value=merged):
            self.assertEqual(0, cli.main(["explain", "src/a.py::Old"]))

    def test_brain_map_stays_under_600_bytes(self) -> None:
        stores = _load("ce_brain_stores", "stores.py")
        project = Path(tempfile.mkdtemp())
        graph_out = project / "graphify-out"
        graph_out.mkdir()
        nodes = [{"id": f"node-{index}", "label": f"room-{index}", "community": f"room-{index}"} for index in range(40)]
        edges = [{"source": f"node-{index}", "target": "node-0"} for index in range(40)]
        (graph_out / "graph.json").write_text(json.dumps({"nodes": nodes, "edges": edges}), encoding="utf-8")
        destination = stores._write_brain_map(project, graph_out, project / "palace")
        self.assertLessEqual(destination.stat().st_size, 600)
        self.assertIn("god:", destination.read_text(encoding="utf-8"))

    def test_broad_grep_redirects_once(self) -> None:
        gate = _load("ce_brain_retrieve_gate", "hooks/retrieve_justification.py")
        project = Path(tempfile.mkdtemp())
        graph = project / "graphify-out"
        graph.mkdir()
        (graph / "graph.json").write_text(json.dumps({"nodes": [{"source_file": "src/app.py", "id": "App"}]}), encoding="utf-8", )
        reason = gate.file_read_block_reason(project=project, event_name="PreToolUse", tool_name="Grep", tool_input={"pattern": "resolve_palace"}, commands=(), session_id="brain-nudge", )
        self.assertIsNotNone(reason)
        self.assertIn('retrieve "resolve_palace"', reason)
        again = gate.file_read_block_reason(project=project, event_name="PreToolUse", tool_name="Grep", tool_input={"pattern": "resolve_palace"}, commands=(), session_id="brain-nudge", )
        self.assertIsNone(again)
        narrow = gate.file_read_block_reason(project=project, event_name="PreToolUse", tool_name="Grep", tool_input={"pattern": "resolve_palace", "path": "src/app.py"}, commands=(), session_id="brain-narrow", )
        self.assertIsNone(narrow)

if __name__ == "__main__":
    unittest.main()
