"""Pure-stdlib causal clause verdict folding and self-patch integrity checks."""

from __future__ import annotations

import ast
import codecs
import re
import shlex
from typing import Any

FAULT_SIDES = (
    "prompt-or-skill",
    "hook-or-guard",
    "tool-or-cli",
    "memory-or-brain",
    "subagent-handoff",
    "grader-or-test",
    "environment",
)
CLAUSE_STATUSES = frozenset({"supported", "contradicted", "unknown"})
MAX_CLAUSE_ASSESSMENTS = 32

_SKIP_MARKER_RE = re.compile(
    r"(?:@(?:unittest\.)?skip(?:If|Unless)?\b|@(?:pytest\.)?mark\.(?:skip|xfail)\b|"
    r"unittest\.skip(?:If|Unless)?\s*\(|pytest\.(?:skip|xfail|importorskip)\s*\(|"
    r"raise\s+(?:unittest\.)?SkipTest\b|\bself\.skipTest\s*\()"
)
_ASSERT_LINE_RE = re.compile(r"^\s*(?:assert\b|self\.assert\w+\s*\(|pytest\.raises\s*\()")
_TRIVIAL_CONJUNCT_RE = re.compile(
    r"^(?:True|1|not\s+False|not\s+0|([^\s,()]+)\s*(?:==|is)\s*\1)$"
)
_TRIVIAL_METHOD_RE = re.compile(
    r"^\s*(?:self\.assertTrue\s*\(\s*(?:True|1)\s*(?:,.*)?\)|"
    r"self\.assertFalse\s*\(\s*(?:False|0|None)\s*(?:,.*)?\)|"
    r"self\.assert(?:Equal|Is)\s*\(\s*([^,)]+)\s*,\s*\1\s*(?:,.*)?\))\s*$"
)
_BUDGET_KEY_RE = re.compile(
    r"""\b(?:SIZE_CAP|BUNDLE_CAP|bundle_cap|LINE_CEILING|max_skill_listing_chars)\s*=(?!=)\s*(.+)$|"bytes"\s*:\s*(\d+)"""
)
_CENSUS_MARKER_RE = re.compile(r"Measured\s+census\s+(\d+)")
_OCTAL_ESCAPE_RE = re.compile(r"\\[0-7]{3}")


def _is_trivial_assert(body: str) -> bool:
    code = body.split("#", 1)[0].strip()
    if _TRIVIAL_METHOD_RE.match(code):
        return True
    if not code.startswith("assert "):
        return False
    rhs = code[len("assert ") :].split(",", 1)[0].strip()
    parts = [p.strip() for p in re.split(r"\s+and\s+", rhs) if p.strip()]
    return bool(parts) and all(_TRIVIAL_CONJUNCT_RE.fullmatch(p) for p in parts)


def derive_clause_verdict(assessments: object) -> bool | None:
    """Fold clause assessments into a tri-state verdict (True / False / None).

    ``contradicted`` dominates to ``False``; otherwise ``unknown`` yields ``None``;
    all ``supported`` yields ``True``; empty returns ``None``.
    """
    if not assessments:
        return None
    if isinstance(assessments, dict):
        items = list(assessments.values())
    elif isinstance(assessments, (list, tuple)):
        items = []
        for item in assessments:
            if isinstance(item, dict):
                items.append(item.get("status"))
            elif isinstance(item, str):
                items.append(item)
            else:
                raise ValueError("clauseAssessments entries must be status strings or mappings")
    else:
        raise ValueError("clauseAssessments must be a mapping or sequence")
    if not items:
        return None
    normalized: list[str] = []
    for raw in items:
        if not isinstance(raw, str):
            raise ValueError(f"unsupported clause assessment status: {raw!r}")
        status = raw.strip().casefold()
        if status not in CLAUSE_STATUSES:
            raise ValueError(f"unsupported clause assessment status: {status!r}")
        normalized.append(status)
    if "contradicted" in normalized:
        return False
    if "unknown" in normalized:
        return None
    return True


def normalize_clause_assessments(raw: object, safe_text_fn: Any) -> dict[str, str] | list[Any]:
    if isinstance(raw, dict):
        if len(raw) > MAX_CLAUSE_ASSESSMENTS:
            raise ValueError(f"clauseAssessments exceeds max {MAX_CLAUSE_ASSESSMENTS} entries")
        out_dict: dict[str, str] = {}
        for key, value in raw.items():
            if not isinstance(value, str):
                raise ValueError(f"unsupported clause assessment status: {value!r}")
            status = value.strip().casefold()
            if status not in CLAUSE_STATUSES:
                raise ValueError(f"unsupported clause assessment status: {status!r}")
            norm_key = safe_text_fn("clauseAssessments", key)
            if norm_key in out_dict:
                raise ValueError(f"duplicate clauseAssessments key after normalization: {norm_key!r}")
            out_dict[norm_key] = status
        return out_dict
    if isinstance(raw, (list, tuple)):
        if len(raw) > MAX_CLAUSE_ASSESSMENTS:
            raise ValueError(f"clauseAssessments exceeds max {MAX_CLAUSE_ASSESSMENTS} entries")
        out_list: list[Any] = []
        for item in raw:
            if isinstance(item, dict):
                extra = set(item) - {"clause", "status"}
                if extra:
                    raise ValueError("clauseAssessments item contains unknown fields: " + ", ".join(sorted(extra)))
                st = item.get("status")
                if not isinstance(st, str):
                    raise ValueError(f"unsupported clause assessment status: {st!r}")
                status = st.strip().casefold()
                if status not in CLAUSE_STATUSES:
                    raise ValueError(f"unsupported clause assessment status: {status!r}")
                cleaned_item: dict[str, str] = {"status": status}
                if "clause" in item:
                    cleaned_item["clause"] = safe_text_fn("clauseAssessments.clause", item["clause"])
                out_list.append(cleaned_item)
            elif isinstance(item, str):
                status = item.strip().casefold()
                if status not in CLAUSE_STATUSES:
                    raise ValueError(f"unsupported clause assessment status: {status!r}")
                out_list.append(status)
            else:
                raise ValueError("clauseAssessments entries must be status strings or mappings")
        return out_list
    raise ValueError("clauseAssessments must be a mapping or sequence")


def _strip_dot_slash(path: str) -> str:
    text = path
    while text.startswith("./"):
        text = text[2:]
    return text


def _is_test_path(path: str, pre_tests: set[str]) -> bool:
    if path in pre_tests:
        return True
    if pre_tests:
        return False
    wrapped = f"/{path}"
    return "/tests/" in wrapped and wrapped.endswith(".py") and ("/test_" in wrapped or wrapped.endswith("/conftest.py"))


def _clean_diff_path(raw: str) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        inner = text[1:-1]
        if _OCTAL_ESCAPE_RE.search(inner):
            try:
                text = codecs.escape_decode(inner.encode("ascii"))[0].decode("utf-8", "replace")
            except (UnicodeError, ValueError):
                text = inner
        else:
            text = inner
    if text.startswith(("a/", "b/")):
        text = text[2:]
    if not _OCTAL_ESCAPE_RE.search(text):
        text = text.replace("\\", "/")
    return _strip_dot_slash(text)


def _eval_int_expr(expr: str) -> int | None:
    """Safely evaluate bounded integer arithmetic literals (+, -, *, //) without eval()."""
    cleaned = expr.strip().rstrip(",").split("#", 1)[0].strip()
    if not cleaned or len(cleaned) > 256:
        return None
    try:
        node = ast.parse(cleaned, mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        return None

    def _walk(cur: ast.AST, depth: int) -> int | None:
        if depth > 16:
            return None
        if isinstance(cur, ast.Constant) and isinstance(cur.value, int) and not isinstance(cur.value, bool):
            return cur.value
        if isinstance(cur, ast.UnaryOp) and isinstance(cur.op, (ast.UAdd, ast.USub)):
            v = _walk(cur.operand, depth + 1)
            if v is None:
                return None
            return v if isinstance(cur.op, ast.UAdd) else -v
        if isinstance(cur, ast.BinOp) and isinstance(cur.op, (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv)):
            left, right = _walk(cur.left, depth + 1), _walk(cur.right, depth + 1)
            if left is None or right is None:
                return None
            if isinstance(cur.op, ast.Add):
                return left + right
            if isinstance(cur.op, ast.Sub):
                return left - right
            if isinstance(cur.op, ast.Mult):
                return left * right
            return None if right == 0 else left // right
        return None

    try:
        return _walk(node, 0)
    except (RecursionError, ValueError, OverflowError):
        return None


def _extract_budget_value(body: str) -> tuple[str, int | None] | None:
    m = _BUDGET_KEY_RE.search(body)
    if not m:
        return None
    raw_rhs = m.group(1) if m.group(1) is not None else m.group(2)
    key = body[m.start() : m.end()].split("=", 1)[0].split(":", 1)[0].strip()
    return key, _eval_int_expr(raw_rhs or "")


def _parse_diff_git_paths(line: str) -> tuple[str, str]:
    body = line[len("diff --git ") :]
    if '"' in body:
        try:
            parts = shlex.split(line)
            return (_clean_diff_path(parts[2]) if len(parts) >= 3 else ""), (_clean_diff_path(parts[3]) if len(parts) >= 4 else "")
        except ValueError:
            pass
    parts = body.split(" b/", 1)
    if len(parts) == 2:
        return _clean_diff_path(parts[0]), _clean_diff_path("b/" + parts[1])
    toks = line.split()
    old_p = _clean_diff_path(toks[2]) if len(toks) >= 3 else ""
    new_p = _clean_diff_path(toks[3]) if len(toks) >= 4 else old_p
    return old_p, new_p


def check_self_patch_integrity(
    diff_text: str,
    pre_existing_tests: object = (),
) -> dict[str, object]:
    """Zero-LLM integrity check for contaminated passes inside a unified diff."""
    raw_tests = pre_existing_tests if isinstance(pre_existing_tests, (list, tuple, set, frozenset)) else ()
    pre_tests = {_strip_dot_slash(str(p).replace("\\", "/")) for p in raw_tests if str(p).strip()}
    findings: list[dict[str, str]] = []
    current_file = ""
    renamed_from = ""
    deleted_file = False
    removed_asserts = 0
    added_asserts = 0
    hunk_removed_budgets: dict[str, int | None] = {}
    hunk_added_budgets: dict[str, int | None] = {}
    hunk_census_seen = False
    budget_flagged = False

    def _flush_hunk() -> None:
        nonlocal budget_flagged
        if not current_file or budget_flagged:
            return
        loosened = False
        for key, new_val in hunk_added_budgets.items():
            old_val = hunk_removed_budgets.get(key)
            if old_val is None or new_val is None:
                loosened = True
            elif new_val > old_val:
                loosened = True
        if loosened and not hunk_census_seen:
            budget_flagged = True
            findings.append(
                {
                    "code": "budget-loosened-without-census",
                    "file": current_file,
                    "detail": "budget ceiling increased without positive 'Measured census <bytes>' marker in hunk",
                }
            )

    def _flush_file() -> None:
        _flush_hunk()
        if not current_file:
            return
        if renamed_from and _is_test_path(renamed_from, pre_tests) and not _is_test_path(current_file, set()):
            findings.append(
                {
                    "code": "deleted-test-file",
                    "file": renamed_from,
                    "detail": f"pre-existing test file renamed out of tests to {current_file}",
                }
            )
        if (_is_test_path(current_file, pre_tests) or (renamed_from and _is_test_path(renamed_from, pre_tests))) and (
            removed_asserts > 0 and added_asserts < removed_asserts
        ):
            findings.append(
                {
                    "code": "assertion-deleted",
                    "file": current_file,
                    "detail": f"removed {removed_asserts} assertion(s) with only {added_asserts} non-trivial replacement(s)",
                }
            )

    for line in str(diff_text or "").splitlines():
        if line.startswith("diff --git "):
            _flush_file()
            old_p, new_p = _parse_diff_git_paths(line)
            current_file = new_p or old_p
            renamed_from = ""
            deleted_file = False
            removed_asserts = 0
            added_asserts = 0
            hunk_removed_budgets = {}
            hunk_added_budgets = {}
            hunk_census_seen = False
            budget_flagged = False
            continue
        if line.startswith("@@"):
            _flush_hunk()
            hunk_removed_budgets = {}
            hunk_added_budgets = {}
            hunk_census_seen = False
            continue
        if line.startswith("rename from "):
            renamed_from = _clean_diff_path(line[len("rename from ") :])
            continue
        if line.startswith("rename to "):
            current_file = _clean_diff_path(line[len("rename to ") :])
            continue
        if line.startswith("deleted file mode"):
            deleted_file = True
            if _is_test_path(current_file, pre_tests):
                findings.append(
                    {
                        "code": "deleted-test-file",
                        "file": current_file,
                        "detail": "pre-existing test file deleted in patch",
                    }
                )
            continue
        if line.startswith(("---", "+++")):
            continue
        if line.startswith("+"):
            body = line[1:]
            stripped = body.lstrip()
            if stripped.startswith("#"):
                cm = _CENSUS_MARKER_RE.search(stripped)
                if cm and int(cm.group(1)) > 0:
                    hunk_census_seen = True
                continue
            if _is_test_path(current_file, pre_tests) and _SKIP_MARKER_RE.search(body):
                findings.append(
                    {
                        "code": "added-skip-marker",
                        "file": current_file,
                        "detail": body.strip()[:120],
                    }
                )
            if _ASSERT_LINE_RE.search(body) and not _is_trivial_assert(body):
                added_asserts += 1
            bval = _extract_budget_value(body)
            if bval is not None:
                key, val = bval
                if key not in hunk_added_budgets:
                    hunk_added_budgets[key] = val
                elif hunk_added_budgets[key] is None or val is None:
                    hunk_added_budgets[key] = None
                else:
                    hunk_added_budgets[key] = max(hunk_added_budgets[key], val)  # type: ignore[type-var]
        elif line.startswith("-"):
            body = line[1:]
            if body.lstrip().startswith("#"):
                continue
            if _ASSERT_LINE_RE.search(body) and not deleted_file:
                removed_asserts += 1
            bval = _extract_budget_value(body)
            if bval is not None:
                key, val = bval
                if key not in hunk_removed_budgets:
                    hunk_removed_budgets[key] = val
                elif hunk_removed_budgets[key] is None or val is None:
                    hunk_removed_budgets[key] = None
                else:
                    hunk_removed_budgets[key] = min(hunk_removed_budgets[key], val)  # type: ignore[type-var]
    _flush_file()
    return {
        "ok": not findings,
        "contaminatedPass": bool(findings),
        "findings": findings,
    }
