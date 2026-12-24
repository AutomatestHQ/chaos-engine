#!/usr/bin/env python3
"""Clean-room Python 3.14 stdlib AST structural + intra-function taint scanner.

Supports $X == $X / $X != $X metavariable unification, not_inside guard blocks,
sequential intra-function source -> sanitizer -> sink taint tracking (isolated
from nested scopes), and an optional BYO opengrep CLI adapter that fails closed
on proprietary semgrep-rules v1.0 or semgrep cloud login tokens.
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess  # nosec B404 - optional fixed-argv opengrep CLI only
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class TaintFinding:
    rule_id: str
    cwe: str
    path: str
    line: int
    message: str


TAINT_SOURCE_CALLS: frozenset[str] = frozenset({
    "input",
    "os.getenv",
    "os.environ.get",
    "request.args.get",
    "sys.stdin.read",
})

SANITIZER_CALLS: frozenset[str] = frozenset({
    "shlex.quote",
    "int",
    "float",
    "Path.resolve",
    "html.escape",
})

DANGEROUS_SINKS: dict[str, tuple[str, str]] = {
    "eval": ("CE-TAINT-001", "CWE-95"),
    "exec": ("CE-TAINT-001", "CWE-95"),
    "os.system": ("CE-TAINT-002", "CWE-78"),
    "subprocess.run": ("CE-TAINT-002", "CWE-78"),
    "subprocess.Popen": ("CE-TAINT-002", "CWE-78"),
    "pickle.loads": ("CE-TAINT-003", "CWE-502"),
    "tarfile.TarFile.extractall": ("CE-TAINT-004", "CWE-22"),
    "extractall": ("CE-TAINT-004", "CWE-22"),
    "cursor.execute": ("CE-TAINT-005", "CWE-89"),
    "urllib.request.urlopen": ("CE-TAINT-006", "CWE-918"),
}

_PROPRIETARY_RULES_RE = re.compile(r"(?i)semgrep\s+rules\s+license\s+v?1\.0|semgrep-rules\b")


def _call_name(node: ast.Call) -> str:
    fn = node.func
    parts: list[str] = []
    while isinstance(fn, ast.Attribute):
        parts.append(fn.attr)
        fn = fn.value
    if isinstance(fn, ast.Name):
        parts.append(fn.id)
    return ".".join(reversed(parts))


def _subprocess_shell_safe(node: ast.Call, cname: str) -> bool:
    if cname not in {"subprocess.run", "subprocess.Popen"}:
        return False
    shell_true = any(
        kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in node.keywords
    )
    return not shell_true


def _iter_expr_nodes(expr: ast.AST | None):
    """Yield expression nodes without crossing into nested def/class/lambda scopes."""
    if expr is None:
        return
    stack = [expr]
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        yield cur
        stack.extend(reversed(list(ast.iter_child_nodes(cur))))


def _expr_has_taint(expr: ast.AST | None, tainted_vars: set[str]) -> list[str]:
    """Return sorted tainted variable names or direct source calls found in *expr*."""
    if expr is None:
        return []
    hits: set[str] = set()
    for node in _iter_expr_nodes(expr):
        if isinstance(node, ast.Name) and node.id in tainted_vars:
            hits.add(node.id)
        elif isinstance(node, ast.Call):
            cname = _call_name(node)
            if cname in TAINT_SOURCE_CALLS:
                hits.add(f"{cname}()")
    return sorted(hits)


def _check_calls_in_expr(
    expr: ast.AST | None,
    tainted_vars: set[str],
    filename: str,
    findings: list[TaintFinding],
    *,
    guarded: bool,
) -> None:
    if expr is None or guarded:
        return
    for node in _iter_expr_nodes(expr):
        if not isinstance(node, ast.Call):
            continue
        cname = _call_name(node)
        tail = cname.rsplit(".", 1)[-1]
        sink_key = cname if cname in DANGEROUS_SINKS else (tail if tail in DANGEROUS_SINKS else "")
        if not sink_key or _subprocess_shell_safe(node, sink_key):
            continue
        taint_hits: set[str] = set()
        for arg in node.args:
            taint_hits.update(_expr_has_taint(arg, tainted_vars))
        for kw in node.keywords:
            taint_hits.update(_expr_has_taint(kw.value, tainted_vars))
        if taint_hits:
            rule_id, cwe = DANGEROUS_SINKS[sink_key]
            findings.append(
                TaintFinding(
                    rule_id=rule_id,
                    cwe=cwe,
                    path=filename,
                    line=node.lineno,
                    message=f"Unsanitized tainted expression {sorted(taint_hits)} flows into sink {cname}().",
                )
            )


def _scan_stmts_seq(
    stmts: list[ast.stmt],
    tainted_vars: set[str],
    filename: str,
    findings: list[TaintFinding],
    *,
    not_inside: frozenset[str],
    in_if_guard: bool,
) -> None:
    for stmt in stmts:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        guarded = in_if_guard and ("if_guard" in not_inside)
        if isinstance(stmt, ast.Assign):
            _check_calls_in_expr(stmt.value, tainted_vars, filename, findings, guarded=guarded)
            if len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                target_name = stmt.targets[0].id
                if isinstance(stmt.value, ast.Call) and _call_name(stmt.value) in SANITIZER_CALLS:
                    tainted_vars.discard(target_name)
                elif _expr_has_taint(stmt.value, tainted_vars):
                    tainted_vars.add(target_name)
                else:
                    tainted_vars.discard(target_name)
        elif isinstance(stmt, ast.AnnAssign):
            _check_calls_in_expr(stmt.value, tainted_vars, filename, findings, guarded=guarded)
            if isinstance(stmt.target, ast.Name) and stmt.value is not None:
                target_name = stmt.target.id
                if isinstance(stmt.value, ast.Call) and _call_name(stmt.value) in SANITIZER_CALLS:
                    tainted_vars.discard(target_name)
                elif _expr_has_taint(stmt.value, tainted_vars):
                    tainted_vars.add(target_name)
                else:
                    tainted_vars.discard(target_name)
        elif isinstance(stmt, ast.AugAssign):
            _check_calls_in_expr(stmt.value, tainted_vars, filename, findings, guarded=guarded)
            if isinstance(stmt.target, ast.Name) and _expr_has_taint(stmt.value, tainted_vars):
                tainted_vars.add(stmt.target.id)
        elif isinstance(stmt, ast.Expr):
            _check_calls_in_expr(stmt.value, tainted_vars, filename, findings, guarded=guarded)
        elif isinstance(stmt, ast.Return):
            _check_calls_in_expr(stmt.value, tainted_vars, filename, findings, guarded=guarded)
        elif isinstance(stmt, ast.If):
            _check_calls_in_expr(stmt.test, tainted_vars, filename, findings, guarded=guarded)
            _scan_stmts_seq(stmt.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=True)
            _scan_stmts_seq(stmt.orelse, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            _check_calls_in_expr(stmt.iter, tainted_vars, filename, findings, guarded=guarded)
            _scan_stmts_seq(stmt.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
            _scan_stmts_seq(stmt.orelse, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
        elif isinstance(stmt, ast.While):
            _check_calls_in_expr(stmt.test, tainted_vars, filename, findings, guarded=guarded)
            _scan_stmts_seq(stmt.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
            _scan_stmts_seq(stmt.orelse, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                _check_calls_in_expr(item.context_expr, tainted_vars, filename, findings, guarded=guarded)
            _scan_stmts_seq(stmt.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
        elif isinstance(stmt, ast.Try):
            _scan_stmts_seq(stmt.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
            for h in stmt.handlers:
                _scan_stmts_seq(h.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
            _scan_stmts_seq(stmt.orelse, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
            _scan_stmts_seq(stmt.finalbody, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)
        elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
            _check_calls_in_expr(stmt.subject, tainted_vars, filename, findings, guarded=guarded)
            for case in stmt.cases:
                _scan_stmts_seq(case.body, tainted_vars, filename, findings, not_inside=not_inside, in_if_guard=in_if_guard)


def scan_python_source(
    source: str,
    filename: str = "<mem>",
    *,
    not_inside: frozenset[str] = frozenset(),
) -> list[TaintFinding]:
    """Scan Python source for $X == $X / $X != $X tautologies and sequential intra-function taint flows."""
    tree = ast.parse(source, filename=filename)
    findings: list[TaintFinding] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            left_dump = ast.dump(node.left, include_attributes=False)
            right_dump = ast.dump(node.comparators[0], include_attributes=False)
            if left_dump == right_dump and not isinstance(node.left, ast.Constant):
                findings.append(
                    TaintFinding(
                        rule_id="CE-AST-SELF-CMP",
                        cwe="CWE-570",
                        path=filename,
                        line=node.lineno,
                        message="Identical expression compared against itself ($X == $X / $X != $X).",
                    )
                )

    for fn_node in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        if fn_node.name in not_inside:
            continue
        _scan_stmts_seq(fn_node.body, set(), filename, findings, not_inside=not_inside, in_if_guard=False)
    return findings


def validate_opengrep_rules_dir(rules_dir: Path, *, env: dict[str, str] | None = None) -> list[str]:
    """Fail closed if proprietary semgrep-rules v1.0 or cloud login tokens are present."""
    reasons: list[str] = []
    active_env = os.environ if env is None else env
    if active_env.get("SEMGREP_APP_TOKEN") or active_env.get("SEMGREP_LOGIN_TOKEN"):
        reasons.append("DENY_SEMGREP_CLOUD_TOKEN")
    rdir = Path(rules_dir)
    if _PROPRIETARY_RULES_RE.search(rdir.as_posix()):
        reasons.append("DENY_PROPRIETARY_SEMGREP_RULES_PATH")
    if rdir.is_dir():
        for f in sorted(rdir.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in {".yml", ".yaml", ".md", ".txt", ""}:
                continue
            try:
                head = f.read_text(encoding="utf-8", errors="replace")[:4096]
            except OSError:
                continue
            if _PROPRIETARY_RULES_RE.search(head):
                reasons.append(f"DENY_PROPRIETARY_SEMGREP_RULES_LICENSE:{f.name}")
    return reasons


def run_opengrep_subprocess(
    target: Path,
    rules_dir: Path,
    *,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Optional BYO opengrep CLI runner over strictly in-house MIT/Apache-2.0 YAML rules."""
    blocks = validate_opengrep_rules_dir(rules_dir, env=env)
    if blocks:
        return {"ok": False, "blocked": True, "reasons": blocks, "findings": []}
    exe = shutil.which("opengrep")
    if not exe:
        return {"ok": True, "skipped": True, "reason": "opengrep_not_installed", "findings": []}
    proc = subprocess.run(  # nosec B603
        [exe, "scan", "--config", str(rules_dir), "--json", "--metrics=off", str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    return {"ok": proc.returncode == 0, "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
