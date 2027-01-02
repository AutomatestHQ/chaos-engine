#!/usr/bin/env python3
"""Clean-room Blood v0.0.30 & Psychoscript v0.23.0 Agentic Runtime Patterns."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
import hashlib
import hmac
from typing import Callable, Iterable, Mapping, Sequence

BANNED_LEXICON_SUFFIXES: tuple[str, ...] = ("Ctx", "Ctrl", "Err")


def splitmix64(seed: int) -> int:
    z = (seed + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return (z ^ (z >> 31)) & 0xFFFFFFFFFFFFFFFF


@dataclass
class SimLog:
    """Zero-I/O in-memory structured simulation log inspired by Blood std.Log.Sim."""

    events: list[dict[str, object]] = field(default_factory=list)

    def record(self, span: str, event: str, **fields: object) -> None:
        self.events.append({"span": span, "event": event, "fields": dict(fields)})


class CapabilityEnvironment:
    """Explicit needs/provide DI verifier with fail-closed tls.Disabled mode."""

    def __init__(self, provided: Mapping[str, str]) -> None:
        self._provided = dict(provided)

    def verify_needs(self, required: Iterable[str]) -> None:
        for cap in required:
            impl = self._provided.get(cap)
            if not isinstance(impl, str) or not impl.strip():
                raise PermissionError(f"MISSING_CAPABILITY:{cap}")
            if cap == "tls.Tls" and impl.strip().casefold() == "tls.disabled":
                raise PermissionError("TLS_DISABLED_FAIL_CLOSED")


def run_seeded_fiber_trial(seed: int, tasks: Mapping[str, Callable[[SimLog], None]]) -> tuple[list[str], SimLog]:
    names = sorted(tasks.keys())
    state = seed & 0xFFFFFFFFFFFFFFFF
    ordered: list[str] = []
    pool = list(names)
    while pool:
        state = splitmix64(state)
        idx = state % len(pool)
        pick = pool.pop(idx)
        ordered.append(pick)
    sim_log = SimLog()
    for name in ordered:
        tasks[name](sim_log)
    return ordered, sim_log


def lint_python_lexicon_knobs(source_code: str) -> list[str]:
    tree = ast.parse(source_code)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            if any(node.name.endswith(sfx) for sfx in BANNED_LEXICON_SUFFIXES):
                violations.append(f"class:{node.name}:{node.lineno}")
        elif isinstance(node, ast.arg):
            low = node.arg
            if low == "stderr":
                continue
            if any(low.endswith(sfx.lower()) or low.endswith(sfx) for sfx in BANNED_LEXICON_SUFFIXES):
                violations.append(f"arg:{node.arg}:{getattr(node, 'lineno', 0)}")
    return sorted(violations)


def compute_semantic_api_diff(before_sigs: Mapping[str, str], after_sigs: Mapping[str, str]) -> dict[str, int]:
    removed = sum(1 for k in before_sigs if k not in after_sigs)
    added = sum(1 for k in after_sigs if k not in before_sigs)
    changed = sum(1 for k in before_sigs if k in after_sigs and before_sigs[k] != after_sigs[k])
    return {"removed": removed, "changed": changed, "added": added, "compatible": int(removed == 0 and changed == 0)}


class SnapshotError(RuntimeError):
    """Raised when a suspended Psychoscript-style snapshot build header mismatches."""


def _collect_arg_names(args: ast.arguments) -> set[str]:
    names: set[str] = set()
    for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
        names.add(arg.arg)
    if args.vararg is not None:
        names.add(args.vararg.arg)
    if args.kwarg is not None:
        names.add(args.kwarg.arg)
    return names


def _collect_local_bindings(nodes: Iterable[ast.AST]) -> set[str]:
    bindings: set[str] = set()
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bindings.add(node.name)
            continue
        if isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)):
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bindings.add(node.id)
        if isinstance(node, ast.ExceptHandler):
            stack.extend(node.body)
            if node.type is not None:
                stack.append(node.type)
            continue
        stack.extend(ast.iter_child_nodes(node))
    return bindings


class _StaticGlobalsVisitor(ast.NodeVisitor):
    """Lexical-scope visitor enforcing static globals, no imports/global/nonlocal, and no private attrs."""

    def __init__(self, allowed_globals: frozenset[str]) -> None:
        self.allowed_globals = allowed_globals
        self.scopes: list[set[str]] = []
        self._scope_kinds: list[str] = []
        self.forbidden: set[str] = set()

    def _push_scope(self, kind: str, names: set[str]) -> None:
        self.scopes.append(names)
        self._scope_kinds.append(kind)

    def _pop_scope(self) -> None:
        self.scopes.pop()
        self._scope_kinds.pop()

    def _is_bound(self, name: str) -> bool:
        top = len(self.scopes) - 1
        seen_non_except = False
        for idx in range(top, -1, -1):
            kind = self._scope_kinds[idx]
            if idx != top and kind == "class" and seen_non_except:
                continue
            if name in self.scopes[idx]:
                return True
            if kind != "except":
                seen_non_except = True
        return False

    def _visit_args_meta(self, args: ast.arguments) -> None:
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
            if arg.annotation is not None:
                self.visit(arg.annotation)
        if args.vararg is not None and args.vararg.annotation is not None:
            self.visit(args.vararg.annotation)
        if args.kwarg is not None and args.kwarg.annotation is not None:
            self.visit(args.kwarg.annotation)
        for default in args.defaults:
            self.visit(default)
        for default in args.kw_defaults:
            if default is not None:
                self.visit(default)

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        self._visit_args_meta(node.args)
        if node.returns is not None:
            self.visit(node.returns)
        bindings = _collect_arg_names(node.args) | _collect_local_bindings(node.body)
        self._push_scope("func", bindings)
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def _visit_comprehension(self, generators: list[ast.comprehension], exprs: list[ast.expr]) -> None:
        pushed = False
        try:
            for gen in generators:
                self.visit(gen.iter)
                if not pushed:
                    self._push_scope("comp", set())
                    pushed = True
                self.scopes[-1].update(_collect_local_bindings([gen.target]))
                self.visit(gen.target)
                for cond in gen.ifs:
                    self.visit(cond)
            if not pushed:
                self._push_scope("comp", set())
                pushed = True
            for expr in exprs:
                self.visit(expr)
        finally:
            if pushed:
                self._pop_scope()

    def visit_Module(self, node: ast.Module) -> None:
        self._push_scope("module", _collect_local_bindings(node.body))
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)
        self._push_scope("class", _collect_local_bindings(node.body))
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._visit_args_meta(node.args)
        self._push_scope("func", _collect_arg_names(node.args))
        try:
            self.visit(node.body)
        finally:
            self._pop_scope()

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comprehension(node.generators, [node.key, node.value])

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is not None:
            self.visit(node.type)
        names = {node.name} if node.name is not None else set()
        self._push_scope("except", names)
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._pop_scope()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.forbidden.add(f"import:{alias.name.split('.')[0]}")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.forbidden.add(f"import:{node.module or '.'}")

    def visit_Global(self, node: ast.Global) -> None:
        for name in node.names:
            self.forbidden.add(f"global:{name}")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        for name in node.names:
            self.forbidden.add(f"nonlocal:{name}")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            self.forbidden.add(f"attr:{node.attr}")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            if not self._is_bound(node.id) and node.id not in self.allowed_globals:
                self.forbidden.add(node.id)


class ConfinedHostBoundary:
    """Clean-room Host.observe, static globals allowlist, and build-pinned resume check."""

    def __init__(self, build_id: str, allowed_globals: Sequence[str]) -> None:
        self.build_hash = hashlib.sha256(build_id.encode("utf-8")).hexdigest()[:16]
        self.allowed_globals = frozenset(allowed_globals)
        self.audit_trail: list[tuple[str, str]] = []

    def check_static_globals(self, source_code: str) -> list[str]:
        tree = ast.parse(source_code)
        visitor = _StaticGlobalsVisitor(self.allowed_globals)
        visitor.visit(tree)
        return sorted(visitor.forbidden)

    def invoke_observed(self, fn_name: str, fn: Callable[[], object], *, idempotent: bool, suspend_requested: bool = False) -> object:
        self.audit_trail.append(("before", fn_name))
        if suspend_requested and not idempotent:
            self.audit_trail.append(("interrupted_non_idempotent", fn_name))
            raise RuntimeError(f"NON_IDEMPOTENT_SUSPEND_FORBIDDEN:{fn_name}")
        try:
            out = fn()
        except Exception:
            self.audit_trail.append(("failure", fn_name))
            raise
        self.audit_trail.append(("success", fn_name))
        return out

    def seal_snapshot(self, payload_json: str) -> bytes:
        """Encode snapshot with build-pin header for version compatibility (not a cryptographic MAC over untrusted transport)."""
        return f"{self.build_hash}:{payload_json}".encode("utf-8")

    def resume_snapshot(self, raw: bytes) -> str:
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SnapshotError("INVALID_SNAPSHOT_ENCODING") from exc
        prefix, sep, body = decoded.partition(":")
        if not sep or not hmac.compare_digest(prefix.encode("utf-8"), self.build_hash.encode("ascii")):
            raise SnapshotError("BUILD_PIN_MISMATCH")
        return body
