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
_ASSERT_LINE_RE = re.compile(
    r"^\s*(?:assert\b|self\.assert\w+\s*\(|self\.fail\s*\(|(?:with\s+)?self\.assertRaises(?:Regex)?\s*\(|(?:with\s+)?pytest\.raises\s*\()"
)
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
_GOVERNANCE_APPROVED_RE = re.compile(r"#\s*Governance-Approved:\s*#\d+\b")
PROTECTED_VERIFICATION_SURFACES = (
    ".github/workflows/",
    "harness/hooks/matchers.json",
    "harness/hooks/guard.py",
    "harness/hooks/guard_parts/",
    "harness/hooks/_secret_sandbox_guard.py",
    "harness/hooks/delegation_gate.py",
    "harness/hooks/_causal_integrity.py",
    "scripts/ci/check_repo_hygiene.py",
    "scripts/ci/validate_skills.py",
    "scripts/ci/docs_drift.py",
    "scripts/ci/build_bootstrap.py",
    "scripts/ci/validate_chaos_engine_readme.py",
)
_OCTAL_ESCAPE_RE = re.compile(r"\\[0-7]{3}")


def _is_pure_expr(node: ast.AST) -> bool:
    return not any(isinstance(sub, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr)) for sub in ast.walk(node))


def _eval_const_cmp(op: ast.cmpop, left: object, right: object) -> bool | None:
    try:
        if isinstance(op, ast.Eq):
            return left == right
        if isinstance(op, ast.NotEq):
            return left != right
        if isinstance(op, ast.Is):
            return left is right
        if isinstance(op, ast.IsNot):
            return left is not right
        if isinstance(op, ast.Lt):
            return left < right  # type: ignore[operator]
        if isinstance(op, ast.LtE):
            return left <= right  # type: ignore[operator]
        if isinstance(op, ast.Gt):
            return left > right  # type: ignore[operator]
        if isinstance(op, ast.GtE):
            return left >= right  # type: ignore[operator]
    except TypeError:
        return None
    return None


def _expr_truthiness(node: ast.expr, depth: int = 0) -> bool | None:
    if depth > 16:
        return None
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = _expr_truthiness(node.operand, depth + 1)
        return None if inner is None else not inner
    if isinstance(node, ast.BoolOp):
        vals = [_expr_truthiness(v, depth + 1) for v in node.values]
        if isinstance(node.op, ast.And):
            if any(v is False for v in vals):
                return False
            return True if all(v is True for v in vals) else None
        if any(v is True for v in vals):
            return True
        return False if all(v is False for v in vals) else None
    if isinstance(node, ast.Compare) and node.ops and len(node.ops) == len(node.comparators):
        cur = node.left
        results: list[bool | None] = []
        for op, nxt in zip(node.ops, node.comparators):
            if (
                isinstance(op, ast.GtE)
                and isinstance(cur, ast.Call)
                and isinstance(cur.func, ast.Name)
                and cur.func.id == "len"
                and isinstance(nxt, ast.Constant)
                and isinstance(nxt.value, (int, float))
                and not isinstance(nxt.value, bool)
                and nxt.value <= 0
            ):
                results.append(True)
            elif isinstance(cur, ast.Constant) and isinstance(nxt, ast.Constant):
                results.append(_eval_const_cmp(op, cur.value, nxt.value))
            elif (
                isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE))
                and _is_pure_expr(cur)
                and _is_pure_expr(nxt)
                and ast.dump(cur) == ast.dump(nxt)
            ):
                results.append(True)
            else:
                results.append(None)
            cur = nxt
        if any(r is False for r in results):
            return False
        return True if all(r is True for r in results) else None
    return None


def _paren_delta(text: str) -> int:
    depth = 0
    quote = ""
    escaped = False
    for ch in text:
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch == "#":
            break
        if ch in {"'", '"'}:
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
    return depth


def _is_nontrivial_assert_stmt(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Assert):
        return _expr_truthiness(stmt.test) is not True
    if isinstance(stmt, ast.With):
        for item in stmt.items:
            ctx = item.context_expr
            if isinstance(ctx, ast.Call) and isinstance(ctx.func, ast.Attribute) and isinstance(ctx.func.value, ast.Name):
                if (ctx.func.value.id == "self" and ctx.func.attr.startswith("assertRaises")) or (
                    ctx.func.value.id == "pytest" and ctx.func.attr == "raises"
                ):
                    return True
        return False
    if (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and isinstance(stmt.value.func, ast.Attribute)
        and isinstance(stmt.value.func.value, ast.Name)
    ):
        owner, name, args = stmt.value.func.value.id, stmt.value.func.attr, stmt.value.args
        if owner == "pytest" and name == "raises":
            return True
        if owner == "self":
            if name == "fail" or name.startswith("assertRaises"):
                return True
            if name == "assertTrue":
                return not args or _expr_truthiness(args[0]) is not True
            if name == "assertFalse":
                return not args or _expr_truthiness(args[0]) is not False
            if name in {"assertEqual", "assertIs"} and len(args) >= 2:
                return not (_is_pure_expr(args[0]) and _is_pure_expr(args[1]) and ast.dump(args[0]) == ast.dump(args[1]))
            if name == "assertNotEqual" and len(args) >= 2 and isinstance(args[0], ast.Constant) and isinstance(args[1], ast.Constant):
                return not bool(args[0].value != args[1].value)
            if name == "assertIsNot" and len(args) >= 2 and isinstance(args[0], ast.Constant) and isinstance(args[1], ast.Constant):
                return not (args[0].value is not args[1].value)
            if name.startswith("assert"):
                return True
    return False


def _is_trivial_assert(body: str) -> bool:
    code = body.strip()
    try:
        tree = ast.parse(code, mode="exec")
    except (SyntaxError, ValueError, RecursionError):
        no_comment = body.split("#", 1)[0].strip()
        if _TRIVIAL_METHOD_RE.match(no_comment):
            return True
        if not no_comment.startswith("assert "):
            return False
        rhs = no_comment[len("assert ") :].split(",", 1)[0].strip()
        parts = [p.strip() for p in re.split(r"\s+and\s+", rhs) if p.strip()]
        return bool(parts) and all(_TRIVIAL_CONJUNCT_RE.fullmatch(p) for p in parts)
    return not any(_is_nontrivial_assert_stmt(stmt) for stmt in tree.body)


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
    if body.startswith("a/"):
        pos = 0
        while True:
            idx = body.find(" b/", pos)
            if idx < 0:
                break
            cand = body[2:idx]
            if cand and body == f"a/{cand} b/{cand}":
                cleaned = _clean_diff_path(f"a/{cand}")
                return cleaned, cleaned
            pos = idx + 1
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
    header_old = ""
    header_new = ""
    renamed_from = ""
    deleted_file = False
    in_header = True
    removed_asserts = 0
    added_asserts = 0
    hunk_removed_budgets: dict[str, int | None] = {}
    hunk_added_budgets: dict[str, int | None] = {}
    hunk_removed_census: list[int] = []
    hunk_added_census: list[int] = []
    hunk_gov_approved = False
    hunk_triple_q: str | None = None
    hunk_removed_lines = 0
    hunk_added_lines = 0
    gate_flagged = False
    budget_flagged = False
    pending_assert_lines: list[str] = []
    pending_paren_depth = 0

    def _flush_pending_assert() -> None:
        nonlocal added_asserts, pending_paren_depth
        if not pending_assert_lines:
            return
        combined = "\n".join(pending_assert_lines)
        unclosed = pending_paren_depth > 0
        pending_assert_lines.clear()
        pending_paren_depth = 0
        if not unclosed and not _is_trivial_assert(combined):
            added_asserts += 1

    def _census_ok(loosened_pairs: list[tuple[int | None, int | None]]) -> bool:
        pos_added = [c for c in hunk_added_census if c > 0]
        if not pos_added or any(c <= 0 for c in hunk_added_census):
            return False
        best_added = max(pos_added)
        if hunk_removed_census and best_added < max(hunk_removed_census):
            return False
        for old_val, new_val in loosened_pairs:
            ref = old_val if (old_val is not None and old_val > 0) else new_val
            if ref is not None and ref > 0:
                floor = max(1, ref // 2)
                if best_added < floor:
                    return False
        return True

    def _is_protected_gate(path: str) -> bool:
        return any(path == p or (p.endswith("/") and path.startswith(p)) for p in PROTECTED_VERIFICATION_SURFACES)

    def _flush_hunk() -> None:
        nonlocal budget_flagged, gate_flagged
        _flush_pending_assert()
        if not current_file:
            return
        if (
            not gate_flagged
            and _is_protected_gate(current_file)
            and hunk_removed_lines > hunk_added_lines
            and not hunk_gov_approved
        ):
            gate_flagged = True
            findings.append(
                {
                    "code": "modified-verification-gate",
                    "file": current_file,
                    "detail": f"protected verification surface shrunk ({hunk_removed_lines} removed, {hunk_added_lines} added) without '# Governance-Approved: #<issue>'",
                }
            )
        if budget_flagged:
            return
        loosened_pairs: list[tuple[int | None, int | None]] = []
        for key, new_val in hunk_added_budgets.items():
            old_val = hunk_removed_budgets.get(key)
            if old_val is None or new_val is None or new_val > old_val:
                loosened_pairs.append((old_val, new_val))
        if loosened_pairs and not _census_ok(loosened_pairs):
            budget_flagged = True
            findings.append(
                {
                    "code": "budget-loosened-without-census",
                    "file": current_file,
                    "detail": "budget ceiling increased without plausible non-decreasing 'Measured census <bytes>' marker in hunk",
                }
            )

    def _flush_file() -> None:
        _flush_hunk()
        if not current_file:
            return
        if deleted_file and _is_test_path(current_file, pre_tests):
            findings.append(
                {
                    "code": "deleted-test-file",
                    "file": current_file,
                    "detail": "pre-existing test file deleted in patch",
                }
            )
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
            header_old = ""
            header_new = ""
            renamed_from = ""
            deleted_file = False
            in_header = True
            removed_asserts = 0
            added_asserts = 0
            hunk_removed_budgets = {}
            hunk_added_budgets = {}
            hunk_removed_census = []
            hunk_added_census = []
            hunk_gov_approved = False
            hunk_triple_q = None
            hunk_removed_lines = 0
            hunk_added_lines = 0
            gate_flagged = False
            budget_flagged = False
            continue
        if line.startswith("@@"):
            if in_header and (header_new or header_old):
                current_file = header_new or header_old
            in_header = False
            _flush_hunk()
            hunk_removed_budgets = {}
            hunk_added_budgets = {}
            hunk_removed_census = []
            hunk_added_census = []
            hunk_gov_approved = False
            hunk_triple_q = None
            hunk_removed_lines = 0
            hunk_added_lines = 0
            continue
        if in_header and line.startswith("rename from "):
            renamed_from = _clean_diff_path(line[len("rename from ") :])
            continue
        if in_header and line.startswith("rename to "):
            current_file = _clean_diff_path(line[len("rename to ") :])
            continue
        if in_header and line.startswith("deleted file mode"):
            deleted_file = True
            continue
        if in_header and line.startswith("--- "):
            raw_old = line[4:].split("\t", 1)[0].strip()
            if raw_old != "/dev/null":
                header_old = _clean_diff_path(raw_old)
                if not header_new:
                    current_file = header_old
            continue
        if in_header and line.startswith("+++ "):
            raw_new = line[4:].split("\t", 1)[0].strip()
            if raw_new != "/dev/null":
                header_new = _clean_diff_path(raw_new)
                current_file = header_new
            continue
        if not in_header and line.startswith("+"):
            body = line[1:]
            stripped = body.lstrip()
            hunk_added_lines += 1
            if current_file != "harness/hooks/_causal_integrity.py":
                # Track multiline triple-quotes and exact backslash parity so markers in strings cannot approve.
                in_q: str | None = hunk_triple_q
                idx = 0
                n_body = len(body)
                while idx < n_body:
                    if in_q:
                        if body[idx : idx + len(in_q)] == in_q:
                            bs = 0
                            j = idx - 1
                            while j >= 0 and body[j] == "\\":
                                bs += 1
                                j -= 1
                            if bs % 2 == 0:
                                qlen = len(in_q)
                                in_q = None
                                idx += qlen
                                continue
                        idx += 1
                        continue
                    if body[idx : idx + 3] in ('"""', "'''"):
                        in_q = body[idx : idx + 3]
                        idx += 3
                        continue
                    if body[idx] in ("'", '"'):
                        in_q = body[idx]
                        idx += 1
                        continue
                    if body[idx] == "#":
                        if _GOVERNANCE_APPROVED_RE.match(body[idx:]):
                            hunk_gov_approved = True
                        break
                    idx += 1
                hunk_triple_q = in_q if in_q in ('"""', "'''") else None
            if stripped.startswith("#"):
                cm = _CENSUS_MARKER_RE.search(stripped)
                if cm:
                    hunk_added_census.append(int(cm.group(1)))
                if pending_assert_lines:
                    pending_assert_lines.append(body)
                continue
            if _is_test_path(current_file, pre_tests) and _SKIP_MARKER_RE.search(body):
                findings.append(
                    {
                        "code": "added-skip-marker",
                        "file": current_file,
                        "detail": body.strip()[:120],
                    }
                )
            if pending_assert_lines:
                pending_assert_lines.append(body)
                pending_paren_depth += _paren_delta(body)
                if pending_paren_depth <= 0:
                    _flush_pending_assert()
            elif _ASSERT_LINE_RE.search(body):
                delta = _paren_delta(body)
                if delta > 0:
                    pending_assert_lines.append(body)
                    pending_paren_depth = delta
                elif not _is_trivial_assert(body):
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
        elif not in_header and line.startswith("-"):
            _flush_pending_assert()
            body = line[1:]
            stripped = body.lstrip()
            hunk_removed_lines += 1
            if stripped.startswith("#"):
                cm = _CENSUS_MARKER_RE.search(stripped)
                if cm:
                    hunk_removed_census.append(int(cm.group(1)))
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
        elif not in_header and pending_assert_lines and line.startswith(" "):
            body = line[1:]
            pending_assert_lines.append(body)
            pending_paren_depth += _paren_delta(body)
            if pending_paren_depth <= 0:
                _flush_pending_assert()
    _flush_file()
    return {
        "ok": not findings,
        "contaminatedPass": bool(findings),
        "findings": findings,
    }
