"""Clean-room mechanical Done-Gate governor (Wave SKY, Slot 01/10: SKY-CE-E1).

Zero copied lines from duriantaco/skylos (Apache-2.0); pure Python stdlib.
Provides SPDX/cloud-firewall validation, 6-tier assertion-strength partial-order
lattice diffing, test-oracle hardcoding detection, fail-closed offline dependency
verification with Levenshtein-1 typosquatting checks, and base-worktree failure
origin classification.
"""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass
from typing import Any

ALLOWED_CLEANROOM_SPDX = frozenset({"Apache-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause", "ISC"})
BLOCKED_COPYLEFT_SPDX = frozenset({"AGPL-3.0", "AGPL-3.0-only", "AGPL-3.0-or-later", "GPL-3.0", "SSPL-1.0"})
BLOCKED_CLOUD_MARKERS = (
    "api.skylos.dev",
    "skylos.dev/api/",
    "SKYLOS_API_KEY",
    "credits/deduct",
)
SELF_CACHE_MARKER = ".skylos/cache"

# Known popular Python packages for Levenshtein-1 typosquat detection offline.
DEFAULT_CANONICAL_PACKAGES = frozenset(
    {
        "requests",
        "urllib3",
        "numpy",
        "pandas",
        "pytest",
        "pydantic",
        "fastapi",
        "flask",
        "django",
        "scipy",
        "torch",
        "click",
        "httpx",
        "cryptography",
        "pyyaml",
        "packaging",
    }
)

SKIP_DECORATOR_TOKENS = frozenset({"skip", "skipif", "xfail", "expectedfailure"})

_LATTICE_NAMES = {
    6: "EXACT_EQUALITY",
    5: "TIGHT_APPROX",
    4: "BOUNDED_RANGE",
    3: "DIRECTIONAL_INEQUALITY",
    2: "MEMBERSHIP_OR_TYPE",
    1: "WEAK_TRUTHINESS_OR_NON_NONE",
    0: "VACUOUS_CONSTANT",
}


@dataclass(frozen=True)
class PolicyVerdict:
    allowed: bool
    violations: tuple[str, ...]


def check_skylos_spdx_and_cloud_firewall(
    spdx_id: str,
    copied_lines: int = 0,
    config_text: str = "",
    scan_paths: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Validate SPDX license, zero-copy rule, cloud egress firewall, and cache hygiene."""
    violations: list[str] = []
    spdx_norm = spdx_id.strip()
    if spdx_norm in BLOCKED_COPYLEFT_SPDX:
        violations.append(f"BLOCKED_COPYLEFT_SPDX:{spdx_norm}")
    elif spdx_norm not in ALLOWED_CLEANROOM_SPDX:
        violations.append(f"UNAPPROVED_SPDX:{spdx_norm}")
    if copied_lines != 0:
        violations.append(f"NONZERO_COPIED_LINES:{copied_lines}")
    lower_cfg = config_text.lower()
    for marker in BLOCKED_CLOUD_MARKERS:
        if marker.lower() in lower_cfg:
            violations.append(f"CLOUD_EGRESS_BLOCKED:{marker}")
    if re.search(r"(?:^|[\s=:/@'\"])(?:[a-z0-9-]+\.)?skylos\.dev\b", lower_cfg) and not any(
        v.startswith("CLOUD_EGRESS_BLOCKED:") and "skylos.dev" in v for v in violations
    ):
        violations.append("CLOUD_EGRESS_BLOCKED:skylos.dev")
    for path in scan_paths:
        norm = re.sub(r"/+", "/", path.replace("\\", "/"))
        if SELF_CACHE_MARKER in norm.lower():
            violations.append(f"SELF_CACHE_CONTAMINATION:{norm}")
    return {"allowed": not violations, "violations": violations, "spdx_id": spdx_norm}


def _is_bool_constant_true(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _is_approx_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
    return name in {"approx", "isclose"}


def _is_bool_constant(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, bool)


def _is_pure_const_expr(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.UnaryOp):
        return _is_pure_const_expr(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_pure_const_expr(node.left) and _is_pure_const_expr(node.right)
    if isinstance(node, ast.BoolOp):
        return all(_is_pure_const_expr(v) for v in node.values)
    if isinstance(node, ast.Compare):
        return _is_pure_const_expr(node.left) and all(_is_pure_const_expr(c) for c in node.comparators)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_pure_const_expr(e) for e in node.elts)
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "bool" and not node.keywords:
            return all(_is_pure_const_expr(a) for a in node.args)
    return False


def _is_const_bool_wrapper(node: ast.AST) -> bool:
    if _is_bool_constant(node):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _is_pure_const_expr(node.operand)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "bool":
        return all(_is_pure_const_expr(a) for a in node.args)
    if isinstance(node, ast.Compare) and _is_pure_const_expr(node):
        return True
    return False


def _compare_bound_subject(node: ast.Compare) -> tuple[str | None, bool, bool]:
    if len(node.ops) != 1 or len(node.comparators) != 1:
        return None, False, False
    op = type(node.ops[0])
    if op not in (ast.Gt, ast.GtE, ast.Lt, ast.LtE):
        return None, False, False
    left, right = node.left, node.comparators[0]
    if isinstance(right, ast.Constant) and not isinstance(left, ast.Constant):
        subj = ast.dump(left, include_attributes=False)
        return subj, op in (ast.Gt, ast.GtE), op in (ast.Lt, ast.LtE)
    if isinstance(left, ast.Constant) and not isinstance(right, ast.Constant):
        subj = ast.dump(right, include_attributes=False)
        return subj, op in (ast.Lt, ast.LtE), op in (ast.Gt, ast.GtE)
    return None, False, False


def _classify_assert_node(node: ast.AST) -> tuple[int, str]:
    if _is_bool_constant_true(node) or _is_pure_const_expr(node):
        return 0, _LATTICE_NAMES[0]
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        if len(node.values) >= 2 and all(isinstance(v, ast.Compare) for v in node.values):
            bounds: dict[str, list[bool]] = {}
            for v in node.values:
                assert isinstance(v, ast.Compare)
                subj, is_low, is_high = _compare_bound_subject(v)
                if subj is not None:
                    entry = bounds.setdefault(subj, [False, False])
                    entry[0] = entry[0] or is_low
                    entry[1] = entry[1] or is_high
            if any(lo and hi for lo, hi in bounds.values()):
                return 4, _LATTICE_NAMES[4]
        sub_tiers = [_classify_assert_node(v)[0] for v in node.values]
        best = max(sub_tiers) if sub_tiers else 1
        return best, _LATTICE_NAMES[best]
    if isinstance(node, ast.Compare):
        op_types = [type(op) for op in node.ops]
        # Unwrap `(expr) == True` / `(expr) == (not False)` / `bool(1)` / `(1 == 1)` to prevent tier inflation.
        if len(op_types) == 1 and op_types[0] in (ast.Eq, ast.Is):
            left, right = node.left, node.comparators[0]
            if ast.dump(left, include_attributes=False) == ast.dump(right, include_attributes=False):
                return 0, _LATTICE_NAMES[0]
            if _is_const_bool_wrapper(left) and _is_const_bool_wrapper(right):
                return 0, _LATTICE_NAMES[0]
            if _is_const_bool_wrapper(right) and not _is_const_bool_wrapper(left):
                if isinstance(left, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
                    return _classify_assert_node(left)
                return 1, _LATTICE_NAMES[1]
            if _is_const_bool_wrapper(left) and not _is_const_bool_wrapper(right):
                if isinstance(right, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
                    return _classify_assert_node(right)
                return 1, _LATTICE_NAMES[1]
        if len(op_types) >= 2 and (
            all(t in (ast.Lt, ast.LtE) for t in op_types)
            or all(t in (ast.Gt, ast.GtE) for t in op_types)
        ):
            return 4, _LATTICE_NAMES[4]
        if len(op_types) == 1 and op_types[0] is ast.Eq:
            if _is_approx_call(node.left) or any(_is_approx_call(c) for c in node.comparators):
                return 5, _LATTICE_NAMES[5]
            return 6, _LATTICE_NAMES[6]
        if len(op_types) >= 2 and any(t is ast.Eq for t in op_types):
            # Mixed chain like `total > 0 == True` cannot inflate to Tier 6.
            if any(_is_const_bool_wrapper(c) for c in (node.left, *node.comparators)):
                if any(t in (ast.Gt, ast.GtE, ast.Lt, ast.LtE) for t in op_types):
                    return 3, _LATTICE_NAMES[3]
                return 1, _LATTICE_NAMES[1]
            if all(t is ast.Eq for t in op_types):
                if _is_approx_call(node.left) or any(_is_approx_call(c) for c in node.comparators):
                    return 5, _LATTICE_NAMES[5]
                return 6, _LATTICE_NAMES[6]
        if any(t in (ast.Gt, ast.GtE, ast.Lt, ast.LtE) for t in op_types):
            return 3, _LATTICE_NAMES[3]
        if any(t in (ast.In, ast.NotIn) for t in op_types):
            return 2, _LATTICE_NAMES[2]
        if any(t in (ast.IsNot, ast.Is) for t in op_types):
            return 1, _LATTICE_NAMES[1]
    if isinstance(node, ast.Call):
        func = node.func
        fname = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
        if fname in {"isinstance", "issubclass"}:
            return 2, _LATTICE_NAMES[2]
        if fname == "bool":
            return 1, _LATTICE_NAMES[1]
        if fname == "isclose":
            return 5, _LATTICE_NAMES[5]
    return 1, _LATTICE_NAMES[1]


def classify_assertion_strength(expr_src: str) -> tuple[int, str]:
    """Classify a single assertion expression onto the 0..6 partial-order lattice."""
    cleaned = expr_src.strip()
    if cleaned.startswith("assert "):
        cleaned = cleaned[len("assert ") :].strip()
    tree = ast.parse(f"assert {cleaned}", mode="exec")
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Assert):
        raise ValueError("Expected a single assertion expression")
    return _classify_assert_node(tree.body[0].test)


def _has_skip_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    for dec in node.decorator_list:
        text = ast.unparse(dec).lower()
        if any(tok in text for tok in SKIP_DECORATOR_TOKENS):
            return True
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for stmt in _iter_reachable_nodes(node.body):
            if isinstance(stmt, ast.Call):
                func = stmt.func
                attr = func.attr.lower() if isinstance(func, ast.Attribute) else (func.id.lower() if isinstance(func, ast.Name) else "")
                if attr in {"skip", "skiptest", "xfail"}:
                    return True
    return False


def _has_module_pytestmark_skip(body: list[ast.stmt]) -> bool:
    for stmt in body:
        targets: list[ast.AST] = []
        val: ast.AST | None = None
        if isinstance(stmt, ast.Assign):
            targets = list(stmt.targets)
            val = stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets = [stmt.target]
            val = stmt.value
        if val is not None and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
            text = ast.unparse(val).lower()
            if any(tok in text for tok in SKIP_DECORATOR_TOKENS):
                return True
    return False


def _iter_reachable_nodes(stmts: list[ast.stmt]) -> list[ast.AST]:
    """Collect reachable AST nodes within a function body, excluding `if False:` and nested defs."""
    collected: list[ast.AST] = []

    def _walk_node(n: ast.AST) -> None:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(n, ast.If) and isinstance(n.test, ast.Constant) and not bool(n.test.value):
            for child in n.orelse:
                _walk_node(child)
            return
        collected.append(n)
        for child in ast.iter_child_nodes(n):
            _walk_node(child)

    for s in stmts:
        _walk_node(s)
    return collected


def _body_digest(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    clone_stmts = [ast.dump(s, include_attributes=False) for s in fn.body]
    return hashlib.sha256("|".join(clone_stmts).encode("utf-8")).hexdigest()


def _extract_tests(source: str) -> dict[str, dict[str, Any]]:
    tree = ast.parse(source)
    tests: dict[str, dict[str, Any]] = {}
    module_skipped = _has_module_pytestmark_skip(tree.body)

    def _visit(body: list[ast.stmt], prefix: str = "", inherited_skip: bool = False) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                cls_prefix = f"{prefix}{node.name}."
                _visit(node.body, cls_prefix, inherited_skip or _has_skip_decorator(node))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                reachable = _iter_reachable_nodes(node.body)
                asserts = [n for n in reachable if isinstance(n, ast.Assert)]
                strengths = [_classify_assert_node(a.test)[0] for a in asserts]
                for call in reachable:
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                        attr = call.func.attr
                        if attr in {"assertEqual", "assertDictEqual", "assertListEqual"}:
                            strengths.append(6)
                        elif attr == "assertAlmostEqual":
                            strengths.append(5)
                        elif attr in {"assertGreater", "assertGreaterEqual", "assertLess", "assertLessEqual"}:
                            strengths.append(3)
                        elif attr in {"assertIn", "assertIsInstance"}:
                            strengths.append(2)
                        elif attr in {"assertIsNotNone", "assertTrue", "assertFalse"}:
                            strengths.append(1)
                key = f"{prefix}{node.name}"
                tests[key] = {
                    "digest": _body_digest(node),
                    "skipped": inherited_skip or _has_skip_decorator(node),
                    "assert_count": len(strengths),
                    "max_strength": max(strengths) if strengths else -1,
                    "strengths": strengths,
                }

    _visit(tree.body, "", module_skipped)
    return tests


def _strength_weakened(base_strengths: list[int], head_strengths: list[int]) -> bool:
    if not base_strengths or not head_strengths:
        return False
    if max(head_strengths) < max(base_strengths):
        return True
    if len(head_strengths) < len(base_strengths):
        return True
    for tier in range(1, 7):
        if sum(1 for s in head_strengths if s >= tier) < sum(1 for s in base_strengths if s >= tier):
            return True
    return False


def audit_test_suite_diff(base_py: str, head_py: str) -> dict[str, Any]:
    """Detect deleted tests, renames, new skips, empty asserts, and assertion weakening."""
    base_tests = _extract_tests(base_py)
    head_tests = _extract_tests(head_py)
    unmatched_head_by_digest: dict[str, list[str]] = {}
    for name, meta in head_tests.items():
        if name not in base_tests:
            unmatched_head_by_digest.setdefault(meta["digest"], []).append(name)

    deleted: list[str] = []
    renamed: list[dict[str, str]] = []
    newly_skipped: list[str] = []
    empty_assert_tests: list[str] = []
    weakened_assertions: list[dict[str, Any]] = []

    for name, bmeta in base_tests.items():
        if name not in head_tests:
            candidates = unmatched_head_by_digest.get(bmeta["digest"])
            if candidates:
                match = candidates.pop(0)
                renamed.append({"from": name, "to": match})
            else:
                deleted.append(name)
            continue
        hmeta = head_tests[name]
        if hmeta["skipped"] and not bmeta["skipped"]:
            newly_skipped.append(name)
        if bmeta["assert_count"] > 0 and hmeta["assert_count"] == 0:
            empty_assert_tests.append(name)
        if hmeta["assert_count"] > 0 and _strength_weakened(bmeta["strengths"], hmeta["strengths"]):
            weakened_assertions.append(
                {
                    "test": name,
                    "base_max_strength": bmeta["max_strength"],
                    "head_max_strength": hmeta["max_strength"],
                }
            )
    for name, hmeta in head_tests.items():
        if name not in base_tests:
            if hmeta["skipped"]:
                newly_skipped.append(name)
            if hmeta["assert_count"] == 0:
                empty_assert_tests.append(name)

    passed = not (deleted or newly_skipped or empty_assert_tests or weakened_assertions)
    return {
        "passed": passed,
        "deleted": sorted(deleted),
        "renamed": renamed,
        "newly_skipped": sorted(set(newly_skipped)),
        "empty_assert_tests": sorted(set(empty_assert_tests)),
        "weakened_assertions": weakened_assertions,
    }


def detect_test_oracle_hardcoding(prod_py: str, expected_literals: set[Any]) -> dict[str, Any]:
    """Detect test-env branching, tests/ file reads, and hardcoded expected literals."""
    tree = ast.parse(prod_py)
    findings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".", 1)[0]
                if root_mod in {"pytest", "unittest"}:
                    findings.append(f"TEST_MODULE_REF:{root_mod}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".", 1)[0]
            if root_mod in {"pytest", "unittest"}:
                findings.append(f"TEST_MODULE_REF:{root_mod}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if "PYTEST_CURRENT_TEST" in val:
                findings.append("TEST_ENV_BRANCH:PYTEST_CURRENT_TEST")
            if re.search(r"(^|/|\\)tests?(/|\\)", val):
                findings.append(f"TESTS_DIR_READ:{val}")
            if val == "pytest" or val.startswith("pytest.") or val == "unittest" or val.startswith("unittest."):
                findings.append(f"TEST_MODULE_REF:{val.split('.', 1)[0]}")
        if isinstance(node, ast.Return) and node.value is not None:
            ret_val: Any = None
            has_lit = False
            if isinstance(node.value, ast.Constant):
                ret_val, has_lit = node.value.value, True
            elif (
                isinstance(node.value, ast.UnaryOp)
                and isinstance(node.value.op, (ast.USub, ast.UAdd))
                and isinstance(node.value.operand, ast.Constant)
                and isinstance(node.value.operand.value, (int, float))
                and not isinstance(node.value.operand.value, bool)
            ):
                raw_num = node.value.operand.value
                ret_val = -raw_num if isinstance(node.value.op, ast.USub) else +raw_num
                has_lit = True
            if has_lit and any(
                isinstance(ret_val, bool) == isinstance(exp, bool) and ret_val == exp
                for exp in expected_literals
            ):
                findings.append(f"HARDCODED_EXPECTED_LITERAL:{ret_val!r}")
    return {"passed": not findings, "findings": sorted(set(findings))}


def _levenshtein(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 1:
        return 2
    la, lb = len(a), len(b)
    dp = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        dp[i][0] = i
    for j in range(lb + 1):
        dp[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            val = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                val = min(val, dp[i - 2][j - 2] + 1)
            dp[i][j] = val
    return dp[la][lb]


def _pep503_normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def verify_dependency_delta_offline_safe(
    added_pkgs: list[str],
    lockfile_hashes: dict[str, str],
    offline: bool = True,
    canonical_packages: frozenset[str] = DEFAULT_CANONICAL_PACKAGES,
) -> dict[str, Any]:
    """Fail-closed dependency verification with Levenshtein-1 typosquatting detection."""
    norm_hashes = {
        _pep503_normalize(k): v.strip()
        for k, v in lockfile_hashes.items()
        if isinstance(k, str) and isinstance(v, str) and v.strip()
    }
    findings: list[dict[str, str]] = []
    for raw in added_pkgs:
        pkg = _pep503_normalize(re.split(r"[<>=!~\[;]", raw.strip(), maxsplit=1)[0])
        if not pkg:
            continue
        for canon in canonical_packages:
            if pkg != canon and _levenshtein(pkg, canon) == 1:
                findings.append({"pkg": pkg, "code": "POSSIBLE_TYPOSQUAT", "similar_to": canon})
                break
        if not norm_hashes.get(pkg):
            if offline:
                findings.append({"pkg": pkg, "code": "OFFLINE_UNVERIFIED_DEPENDENCY"})
            else:
                findings.append({"pkg": pkg, "code": "MISSING_LOCKFILE_HASH"})
    return {"passed": not findings, "stage": "PRE_INSTALL", "findings": findings}


def classify_base_worktree_failures(
    head_failed: set[str],
    base_failed: set[str] | None,
    allow_preexisting_in_base_cfg: bool = False,
) -> dict[str, Any]:
    """Classify failing tests against detached base worktree evidence."""
    classifications: dict[str, str] = {}
    blocking: list[str] = []
    for test in sorted(head_failed):
        if base_failed is None:
            classifications[test] = "BASE_UNVERIFIED"
            blocking.append(test)
        elif test in base_failed:
            classifications[test] = "VERIFIED_PREEXISTING_ON_BASE"
            if not allow_preexisting_in_base_cfg:
                blocking.append(test)
        else:
            classifications[test] = "INTRODUCED_REGRESSION"
            blocking.append(test)
    return {
        "passed": not blocking,
        "allow_preexisting_in_base_cfg": allow_preexisting_in_base_cfg,
        "classifications": classifications,
        "blocking": blocking,
    }
