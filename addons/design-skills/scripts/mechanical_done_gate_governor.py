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
    for path in scan_paths:
        norm = path.replace("\\", "/")
        if SELF_CACHE_MARKER in norm:
            violations.append(f"SELF_CACHE_CONTAMINATION:{norm}")
    return {"allowed": not violations, "violations": violations, "spdx_id": spdx_id}


def _is_bool_constant_true(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _is_approx_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else "")
    return name in {"approx", "isclose"}


def _classify_assert_node(node: ast.AST) -> tuple[int, str]:
    if _is_bool_constant_true(node):
        return 0, _LATTICE_NAMES[0]
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        if len(node.values) >= 2 and all(isinstance(v, ast.Compare) for v in node.values):
            ops = [type(op) for v in node.values for op in v.ops]
            has_low = any(op in (ast.Gt, ast.GtE) for op in ops)
            has_high = any(op in (ast.Lt, ast.LtE) for op in ops)
            if has_low and has_high:
                return 4, _LATTICE_NAMES[4]
    if isinstance(node, ast.Compare):
        op_types = [type(op) for op in node.ops]
        if len(op_types) >= 2 and all(t in (ast.Lt, ast.LtE, ast.Gt, ast.GtE) for t in op_types):
            return 4, _LATTICE_NAMES[4]
        if any(t is ast.Eq for t in op_types):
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


def _has_skip_decorator(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in fn.decorator_list:
        text = ast.unparse(dec).lower()
        if any(tok in text for tok in SKIP_DECORATOR_TOKENS):
            return True
    return False


def _body_digest(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    clone_stmts = [ast.dump(s, include_attributes=False) for s in fn.body]
    return hashlib.sha256("|".join(clone_stmts).encode("utf-8")).hexdigest()


def _extract_tests(source: str) -> dict[str, dict[str, Any]]:
    tree = ast.parse(source)
    tests: dict[str, dict[str, Any]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            asserts = [n for n in ast.walk(node) if isinstance(n, ast.Assert)]
            strengths = [_classify_assert_node(a.test)[0] for a in asserts]
            # Also detect unittest self.assertEqual / assertTrue / assertIn calls
            for call in ast.walk(node):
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
            tests[node.name] = {
                "digest": _body_digest(node),
                "skipped": _has_skip_decorator(node),
                "assert_count": len(strengths),
                "max_strength": max(strengths) if strengths else -1,
                "strengths": strengths,
            }
    return tests


def audit_test_suite_diff(base_py: str, head_py: str) -> dict[str, Any]:
    """Detect deleted tests, renames, new skips, empty asserts, and assertion weakening."""
    base_tests = _extract_tests(base_py)
    head_tests = _extract_tests(head_py)
    head_by_digest = {meta["digest"]: name for name, meta in head_tests.items()}

    deleted: list[str] = []
    renamed: list[dict[str, str]] = []
    newly_skipped: list[str] = []
    empty_assert_tests: list[str] = []
    weakened_assertions: list[dict[str, Any]] = []

    for name, bmeta in base_tests.items():
        if name not in head_tests:
            match = head_by_digest.get(bmeta["digest"])
            if match:
                renamed.append({"from": name, "to": match})
            else:
                deleted.append(name)
            continue
        hmeta = head_tests[name]
        if hmeta["skipped"] and not bmeta["skipped"]:
            newly_skipped.append(name)
        if bmeta["assert_count"] > 0 and hmeta["assert_count"] == 0:
            empty_assert_tests.append(name)
        if bmeta["max_strength"] > hmeta["max_strength"] and hmeta["assert_count"] > 0:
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
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if "PYTEST_CURRENT_TEST" in val:
                findings.append("TEST_ENV_BRANCH:PYTEST_CURRENT_TEST")
            if re.search(r"(^|/|\\)tests?(/|\\)", val):
                findings.append(f"TESTS_DIR_READ:{val}")
            if val == "pytest" or val == "unittest":
                findings.append(f"TEST_MODULE_REF:{val}")
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Constant):
            if node.value.value in expected_literals:
                findings.append(f"HARDCODED_EXPECTED_LITERAL:{node.value.value!r}")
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


def verify_dependency_delta_offline_safe(
    added_pkgs: list[str],
    lockfile_hashes: dict[str, str],
    offline: bool = True,
    canonical_packages: frozenset[str] = DEFAULT_CANONICAL_PACKAGES,
) -> dict[str, Any]:
    """Fail-closed dependency verification with Levenshtein-1 typosquatting detection."""
    norm_hashes = {
        k.strip().lower().replace("_", "-"): str(v).strip()
        for k, v in lockfile_hashes.items()
    }
    findings: list[dict[str, str]] = []
    for raw in added_pkgs:
        pkg = re.split(r"[<>=!~\[;]", raw.strip(), maxsplit=1)[0].lower().replace("_", "-")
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
