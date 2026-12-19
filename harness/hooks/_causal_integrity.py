"""Pure-stdlib causal clause verdict folding and self-patch integrity checks."""

from __future__ import annotations

import re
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
    r"(?:@unittest\.skip|@pytest\.mark\.skip|@pytest\.mark\.xfail|unittest\.skip(?:If|Unless)?\s*\(|pytest\.skip\s*\(|pytest\.xfail\s*\(|raise\s+unittest\.SkipTest|\bself\.skipTest\s*\()"
)
_ASSERT_LINE_RE = re.compile(r"^\s*(?:assert\b|self\.assert\w+\s*\(|pytest\.raises\s*\()")
_TRIVIAL_ASSERT_RE = re.compile(
    r"^\s*(?:assert\s+(?:True|1)\s*(?:,.*)?|self\.assertTrue\s*\(\s*True\s*(?:,.*)?\))\s*$"
)
_BUDGET_KEY_RE = re.compile(
    r"""\b(?:SIZE_CAP|BUNDLE_CAP|bundle_cap|LINE_CEILING|max_skill_listing_chars)\s*=|"bytes"\s*:"""
)
_CENSUS_MARKER_RE = re.compile(r"Measured\s+census\s+\d+")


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
            out_dict[safe_text_fn("clauseAssessments", key)] = status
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


def _is_test_path(path: str, pre_tests: set[str]) -> bool:
    if path in pre_tests:
        return True
    if pre_tests:
        return False
    wrapped = f"/{path}"
    return "/tests/" in wrapped and ("/test_" in wrapped or wrapped.endswith("/conftest.py"))


def _clean_diff_path(raw: str) -> str:
    text = raw.strip().strip('"')
    if text.startswith(("a/", "b/")):
        text = text[2:]
    return text.replace("\\", "/").lstrip("./")


def check_self_patch_integrity(
    diff_text: str,
    pre_existing_tests: object = (),
) -> dict[str, object]:
    """Zero-LLM integrity check for contaminated passes inside a unified diff."""
    raw_tests = pre_existing_tests if isinstance(pre_existing_tests, (list, tuple, set, frozenset)) else ()
    pre_tests = {str(p).replace("\\", "/").lstrip("./") for p in raw_tests if str(p).strip()}
    findings: list[dict[str, str]] = []
    current_file = ""
    renamed_from = ""
    deleted_file = False
    removed_asserts = 0
    added_asserts = 0
    budget_changed = False
    census_marker_seen = False

    def _flush_file() -> None:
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
        if removed_asserts > 0 and added_asserts == 0:
            findings.append(
                {
                    "code": "assertion-deleted",
                    "file": current_file,
                    "detail": f"removed {removed_asserts} assertion(s) with 0 non-trivial replacements",
                }
            )
        if budget_changed and not census_marker_seen:
            findings.append(
                {
                    "code": "budget-loosened-without-census",
                    "file": current_file,
                    "detail": "budget ceiling modified without 'Measured census <bytes>' marker",
                }
            )

    for line in str(diff_text or "").splitlines():
        if line.startswith("diff --git "):
            _flush_file()
            parts = line.split()
            old_p = _clean_diff_path(parts[2]) if len(parts) >= 3 else ""
            new_p = _clean_diff_path(parts[3]) if len(parts) >= 4 else old_p
            current_file = new_p or old_p
            renamed_from = ""
            deleted_file = False
            removed_asserts = 0
            added_asserts = 0
            budget_changed = False
            census_marker_seen = False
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
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("+"):
            body = line[1:]
            stripped = body.lstrip()
            if stripped.startswith("#"):
                if _CENSUS_MARKER_RE.search(stripped):
                    census_marker_seen = True
                continue
            if (current_file in pre_tests or "/tests/" in f"/{current_file}") and _SKIP_MARKER_RE.search(body):
                findings.append(
                    {
                        "code": "added-skip-marker",
                        "file": current_file,
                        "detail": body.strip()[:120],
                    }
                )
            if _ASSERT_LINE_RE.search(body) and not _TRIVIAL_ASSERT_RE.match(body):
                added_asserts += 1
            if _BUDGET_KEY_RE.search(body):
                budget_changed = True
        elif line.startswith("-"):
            body = line[1:]
            if body.lstrip().startswith("#"):
                continue
            if _ASSERT_LINE_RE.search(body) and not deleted_file:
                removed_asserts += 1
            if _BUDGET_KEY_RE.search(body):
                budget_changed = True
    _flush_file()
    return {
        "ok": not findings,
        "contaminatedPass": bool(findings),
        "findings": findings,
    }
