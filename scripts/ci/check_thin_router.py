#!/usr/bin/env python3
"""Fail when tests read_text a thin reference router for section prose (#599).

Existence checks and link-index strings may still name the router. A
``read_text`` inside a function whose name contains ``index``, or a line
marked ``router-index``, may load the router to assert topic links. Topic
files and reference_corpus / execution_workflows_corpus are the prose path.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_HARNESS = _REPO / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

from runtime.repo_layout import THIN_REFERENCE_ROUTERS  # noqa: E402

ROUTERS = frozenset(THIN_REFERENCE_ROUTERS)


def _basename(text: str) -> str | None:
    name = text.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return name if name in ROUTERS else None


def _expr_router(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _basename(node.value)
    if isinstance(node, ast.JoinedStr):
        for part in node.values:
            found = _expr_router(part)
            if found:
                return found
    if isinstance(node, ast.BinOp):
        return _expr_router(node.left) or _expr_router(node.right)
    if isinstance(node, ast.Call):
        for arg in list(node.args) + [kw.value for kw in node.keywords]:
            found = _expr_router(arg)
            if found:
                return found
    if isinstance(node, ast.Attribute):
        return _expr_router(node.value)
    if isinstance(node, ast.Subscript):
        return _expr_router(node.value) or _expr_router(node.slice)
    return None


class _Scanner(ast.NodeVisitor):
    def __init__(self, path: str, lines: list[str]) -> None:
        self.path = path
        self.lines = lines
        self.findings: list[str] = []
        self._scopes: list[dict[str, str]] = [{}]
        self._funcs: list[str] = []

    def _bind(self, target: ast.AST, value: ast.AST) -> None:
        router = _expr_router(value)
        if isinstance(target, ast.Name) and router:
            self._scopes[-1][target.id] = router
        elif isinstance(target, ast.Name):
            self._scopes[-1].pop(target.id, None)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._bind(elt, value)

    def _lookup(self, name: str) -> str | None:
        for scope in reversed(self._scopes):
            if name in scope:
                return scope[name]
        return None

    def _read(self, node: ast.Call) -> None:
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr != "read_text":
            return
        value = func.value
        router = None
        if isinstance(value, ast.Name):
            router = self._lookup(value.id)
        else:
            router = _expr_router(value)
        if not router:
            return
        line = self.lines[node.lineno - 1] if 0 < node.lineno <= len(self.lines) else ""
        func = self._funcs[-1] if self._funcs else ""
        if "router-index" in line or "index" in func.casefold():
            return
        self.findings.append(
            f"{self.path}:{node.lineno}: thin-router content pin reads {router} via read_text"
        )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._scopes.append({})
        self._funcs.append(node.name)
        self.generic_visit(node)
        self._funcs.pop()
        self._scopes.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._scopes.append({})
        self.generic_visit(node)
        self._scopes.pop()

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._bind(target, node.value)
        self.visit(node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None and node.target is not None:
            self._bind(node.target, node.value)
            self.visit(node.value)

    def visit_Call(self, node: ast.Call) -> None:
        self._read(node)
        self.generic_visit(node)


def scan_source(text: str, path: str = "<memory>") -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [f"{path}:{exc.lineno}: thin-router check cannot parse ({exc.msg})"]
    scanner = _Scanner(path, text.splitlines())
    scanner.visit(tree)
    return scanner.findings


def scan_tree(root: Path) -> list[str]:
    findings: list[str] = []
    tests = root / "tests"
    if not tests.is_dir():
        return findings
    for path in sorted(tests.rglob("*.py")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            findings.append(f"{path}: thin-router check cannot read ({exc})")
            continue
        rel = path.relative_to(root).as_posix()
        findings.extend(scan_source(text, rel))
    return findings


SKILL_ROUTER_PINS: tuple[str, ...] = (
    "review 1 with the self-accept push",
    "one fresh-context adversarial review",
    "PDCA cap is 3, not a quota.",
    "The gate refuses another.",
    "Review with no product-file change is not a stall while delegate-log progress counts.",
    "Learning Session after every final delivery.",
    "No plan document",
    "sticky task tracker is enabled by default",
)

DISPOSITIONED_CATALOGS: tuple[str, ...] = (
    "harness/references/level-1-catalog.md",
    "harness/references/catalog.md",
    "harness/references/harness-map.md",
    "harness/references/router-contract.md",
    "harness/references/zero-llm-catalog.md",
    "harness/skills/chaos-engine/route-table.md",
)
ORCHESTRATED_ONLY_TOKENS: tuple[str, ...] = (
    "epic-skips-free",
    "epic-no-second-free",
    "follows-adv-or-ci-report",
    "quota miss stays at `high`",
)


def check_skill_router_pins(root: Path) -> list[str]:
    """Mirror test-pinned SKILL.md substrings locally so pre-push catches edits early (#865)."""
    skill = Path(root) / "harness" / "skills" / "chaos-engine" / "SKILL.md"
    if not skill.is_file():
        return []
    text = skill.read_text(encoding="utf-8", errors="replace")
    folded = text.casefold()
    findings: list[str] = []
    for phrase in SKILL_ROUTER_PINS:
        if phrase == "sticky task tracker is enabled by default":
            ok = phrase in folded
        else:
            ok = phrase in text
        if not ok:
            findings.append(f"SKILL.md missing pinned phrase: {phrase}")
    if "<!-- HARNESS-ROUTES:START -->" in text or "<!-- HARNESS-ROUTES:END -->" in text:
        findings.append("SKILL.md must not contain static HARNESS-ROUTES link block")
    if "brain skill" not in text or "brain catalog" not in text:
        findings.append("SKILL.md must route via brain skill and brain catalog")
    for token in ORCHESTRATED_ONLY_TOKENS:
        if token in text:
            findings.append(f"SKILL.md retains --orchestrated-only token: {token}")
    cycle = Path(root) / "harness" / "references" / "delivery-cycle.md"
    if cycle.is_file():
        cycle_text = cycle.read_text(encoding="utf-8", errors="replace")
        for token in ORCHESTRATED_ONLY_TOKENS:
            if token not in cycle_text:
                findings.append(f"delivery-cycle.md missing orchestrated token: {token}")
    for rel in DISPOSITIONED_CATALOGS:
        cat = Path(root) / rel
        if cat.is_file() and len(cat.read_bytes()) > 600:
            findings.append(f"dispositioned catalog exceeds 600B stub cap: {rel}")
    return findings


def main(root: Path | None = None) -> int:
    target = Path(root) if root is not None else _REPO
    findings = scan_tree(target) + check_skill_router_pins(target)
    if findings:
        print("thin-router content pin: router/prose pin failure")
        print("\n".join(findings))
        return 1
    print("thin-router content pins: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
