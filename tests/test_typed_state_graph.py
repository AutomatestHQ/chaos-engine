"""Tests for TypedStateGraph finite-state transitions & JSON checkpoints (#1177)."""

from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD  # noqa: E402

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.orchestration.typed_state_graph import (
    BaseNode,
    End,
    GraphRunContext,
    InvalidTransitionError,
    StateValidationError,
    TypedStateGraph,
    load_checkpoints,
)


class ValidateNode(BaseNode):
    allowed_next = ()  # filled below


class BuildNode(BaseNode):
    allowed_next = (End,)

    def run(self, ctx: GraphRunContext) -> BaseNode | End[str]:
        ctx.state["phase"] = "built"
        ctx.state["count"] += 1
        return End("ok")


class RogueNode(BaseNode):
    allowed_next = (End,)

    def run(self, ctx: GraphRunContext) -> End[str]:
        return End("rogue")


ValidateNode.allowed_next = (BuildNode,)


def _validate_run(self, ctx: GraphRunContext) -> BaseNode:
    ctx.state["phase"] = "validated"
    ctx.state["count"] += 1
    return BuildNode()


ValidateNode.run = _validate_run  # type: ignore[method-assign]


class SneakyNode(BaseNode):
    allowed_next = (BuildNode,)

    def run(self, ctx: GraphRunContext) -> BaseNode:
        return RogueNode()


class TypedStateGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = {
            "type": "object",
            "required": ["phase", "count"],
            "additionalProperties": False,
            "properties": {
                "phase": {"type": "string", "enum": ["init", "validated", "built"]},
                "count": {"type": "integer"},
            },
        }

    def test_valid_transitions_and_strict_json_checkpoints(self):
        with _TD() as tmp:
            graph = TypedStateGraph(
                [ValidateNode, BuildNode],
                state_schema=self.schema,
                checkpoint_dir=Path(tmp),
            )
            result = graph.run(ValidateNode(), {"phase": "init", "count": 0}, run_id="wave1")
            self.assertEqual("ok", result.output)
            self.assertEqual(("ValidateNode", "BuildNode"), result.history)
            self.assertEqual({"phase": "built", "count": 2}, result.state)
            snaps = load_checkpoints(Path(tmp) / "wave1.json")
            self.assertEqual(2, len(snaps))
            self.assertEqual("completed", snaps[-1]["status"])
            self.assertIsInstance(json.dumps(snaps), str)

    def test_illegal_transition_and_schema_violation_fail_closed(self):
        graph = TypedStateGraph([SneakyNode, BuildNode, RogueNode], state_schema=self.schema)
        with self.assertRaises(InvalidTransitionError):
            graph.run(SneakyNode(), {"phase": "init", "count": 0})

        with self.assertRaises(StateValidationError):
            graph.run(BuildNode(), {"phase": "bad", "count": 0})

        with self.assertRaises(StateValidationError):
            graph.run(BuildNode(), {"phase": "init", "count": float("nan")})


if __name__ == "__main__":
    unittest.main()
