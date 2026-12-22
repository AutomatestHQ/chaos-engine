"""Typed finite-state graph runner with strict JSON checkpoints (#1177)."""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Generic, Sequence, TypeVar

T = TypeVar("T")
_JSON_TYPES: dict[str, type | tuple[type, ...]] = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


class StateValidationError(ValueError):
    """Raised when graph state violates its JSON schema or strict-JSON rules."""


class InvalidTransitionError(ValueError):
    """Raised when a node returns an undeclared outgoing transition target."""


class MaxStepsExceededError(RuntimeError):
    """Raised when a graph exceeds max_steps without reaching End."""


@dataclass(frozen=True)
class End(Generic[T]):
    """Terminal node returned when a finite-state workflow completes."""
    result: T


@dataclass
class GraphRunContext:
    """Mutable typed state container passed across finite-state transitions."""
    state: dict[str, Any]
    step: int = 0
    history: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseNode:
    """Base class for graph nodes declaring explicit allowed outgoing node types."""
    allowed_next: ClassVar[tuple[type[BaseNode] | type[End], ...]] = ()

    @property
    def name(self) -> str:
        return type(self).__name__

    def run(self, ctx: GraphRunContext) -> BaseNode | End[Any]:
        raise NotImplementedError


def validate_json_state(state: dict[str, Any], schema: dict[str, Any] | None = None) -> None:
    """Enforce strict JSON serializability (no NaN/Inf/pickle) and optional schema."""
    if not isinstance(state, dict):
        raise StateValidationError("state must be a dict")
    try:
        json.dumps(state, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StateValidationError(f"state is not strict JSON: {exc}") from exc
    if not schema:
        return
    for key in schema.get("required", ()):
        if key not in state:
            raise StateValidationError(f"missing required field: {key}")
    props = schema.get("properties", {})
    if schema.get("additionalProperties", True) is False:
        extra = set(state) - set(props)
        if extra:
            raise StateValidationError(f"unexpected fields: {sorted(extra)}")
    for key, spec in props.items():
        if key not in state:
            continue
        val, exp = state[key], spec.get("type")
        if exp:
            py_t = _JSON_TYPES.get(exp)
            if py_t is None:
                raise StateValidationError(f"unsupported schema type: {exp}")
            if (exp in ("integer", "number") and isinstance(val, bool)) or not isinstance(val, py_t):
                raise StateValidationError(f"field {key} expected {exp}")
        if "enum" in spec and val not in spec["enum"]:
            raise StateValidationError(f"field {key} value {val!r} not in enum")


@dataclass(frozen=True)
class GraphRunResult:
    """Deterministic result of executing a TypedStateGraph."""
    output: Any
    state: dict[str, Any]
    steps: int
    history: tuple[str, ...]
    checkpoints: tuple[dict[str, Any], ...]


class TypedStateGraph:
    """Finite-state graph runner enforcing declared edges and strict JSON snapshots."""

    def __init__(self, nodes: Sequence[type[BaseNode]], *, state_schema: dict[str, Any] | None = None, max_steps: int = 100, checkpoint_dir: Path | None = None) -> None:
        if max_steps < 1:
            raise ValueError("max_steps must be >= 1")
        self.nodes, self.node_set, self.state_schema, self.max_steps = tuple(nodes), set(nodes), state_schema, max_steps
        self.checkpoint_dir = Path(checkpoint_dir) if checkpoint_dir is not None else None
        for cls in self.nodes:
            if not isinstance(cls, type) or not issubclass(cls, BaseNode):
                raise TypeError(f"invalid node class: {cls!r}")
            if not cls.allowed_next:
                raise InvalidTransitionError(f"{cls.__name__} must declare allowed_next")
            for target in cls.allowed_next:
                if target is not End and target not in self.node_set:
                    raise InvalidTransitionError(f"{cls.__name__} unregistered target {target!r}")

    def _snapshot(self, ctx: GraphRunContext, node: str, status: str) -> dict[str, Any]:
        return {"step": ctx.step, "node": node, "status": status, "history": list(ctx.history), "state": json.loads(json.dumps(ctx.state, allow_nan=False))}

    def _persist(self, run_id: str, checkpoints: list[dict[str, Any]]) -> None:
        if self.checkpoint_dir is None:
            return
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)
        (self.checkpoint_dir / f"{run_id}.json").write_text(json.dumps(checkpoints, indent=2, allow_nan=False), encoding="utf-8")

    def run(self, start: BaseNode, initial_state: dict[str, Any], *, run_id: str = "run") -> GraphRunResult:
        if type(start) not in self.node_set:
            raise InvalidTransitionError(f"start node {type(start).__name__} not registered")
        validate_json_state(initial_state, self.state_schema)
        ctx = GraphRunContext(state=json.loads(json.dumps(initial_state, allow_nan=False)))
        current, checkpoints = start, []
        for _ in range(self.max_steps):
            ctx.step += 1
            ctx.history.append(current.name)
            nxt = current.run(ctx)
            validate_json_state(ctx.state, self.state_schema)
            target_t = End if isinstance(nxt, End) else type(nxt)
            if target_t not in type(current).allowed_next:
                raise InvalidTransitionError(f"illegal transition {current.name} -> {target_t.__name__}")
            if isinstance(nxt, End):
                checkpoints.append(self._snapshot(ctx, current.name, "completed"))
                self._persist(run_id, checkpoints)
                return GraphRunResult(nxt.result, ctx.state, ctx.step, tuple(ctx.history), tuple(checkpoints))
            if not isinstance(nxt, BaseNode):
                raise InvalidTransitionError(f"node returned non-node: {nxt!r}")
            checkpoints.append(self._snapshot(ctx, current.name, "running"))
            self._persist(run_id, checkpoints)
            current = nxt
        raise MaxStepsExceededError(f"graph exceeded max_steps={self.max_steps}")


def load_checkpoints(path: Path) -> list[dict[str, Any]]:
    """Load strict JSON checkpoint snapshots (never pickle)."""
    return json.loads(Path(path).read_text(encoding="utf-8"))
