"""Diff-scoped test and e2e quality gate (#219).

Stdlib only. Callers:

- ``evaluate_content`` / ``evaluate_edit`` — PreToolUse Write and Edit
- ``evaluate_git_diff`` — ``pre_done_review`` over a git diff
- ``evaluate`` — standard ``rules/pre_done_bridge.py`` payload shape

Integration owns adding this module to ``pre_done_bridge.WIRED``. A missing
module must not block: callers treat ImportError and a missing file as allow.

assert-justified: behavior assertions live in tests. Pytest must not collect this module.
"""

from __future__ import annotations

import ast
import difflib
import re
from typing import Iterable

_EXCLUDE = frozenset({"vendor", "node_modules"})
_DIR_MARKERS = frozenset({"tests", "test", "e2e"})
_CODE_SUFFIXES = (
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".java",
    ".kt",
    ".go",
    ".rs",
    ".cs",
    ".rb",
)
_JS_TEST_SUFFIXES = (
    ".spec.ts",
    ".spec.tsx",
    ".spec.js",
    ".spec.jsx",
    ".spec.mjs",
    ".spec.cjs",
    ".test.ts",
    ".test.tsx",
    ".test.js",
    ".test.jsx",
    ".test.mjs",
    ".test.cjs",
)
_HELPER_DIR_NAMES = frozenset(
    {
        "helpers",
        "helper",
        "fixtures",
        "pages",
        "page_objects",
        "page-objects",
        "pageobjects",
        "utils",
        "support",
    }
)
_EXCLUDED_BASENAMES = frozenset({"conftest.py", "__init__.py", "helpers.py", "helper.py"})
_HELPER_SUFFIXES = ("page.ts", "page.js", "page.py", "helper.py", "helpers.py")
_BARE_ASSERT = re.compile(r"\bassert\b(?![A-Za-z])")
_TRIVIAL_ASSERT_EXPR = re.compile(
    r"(?:True|False|None|\d+(?:\.\d+)?|[A-Za-z_]\w*"
    r"|not\s+(?:True|False|None|\d+(?:\.\d+)?|[A-Za-z_]\w*))\Z"
)
_TRIVIAL_ASSERT_ATOM = re.compile(r"True|False|None|\d+(?:\.\d+)?|[A-Za-z_]\w*")
_JS_LINE_MARKERS = ("=>", ";", "{", "}", "const ", "let ", "var ", "function ", "it(", "test(")
_FLOOR_BEFORE = re.compile(r"(?:\)|\]|\d|[A-Za-z_]\w*)$")
_FLOOR_AFTER = re.compile(
    r"(?:\d+|\(|\[|[A-Za-z_]\w*)\s*(?:==|!=|<=|>=|<|>|\+|-|\*|//|/|%|\)|\]|,|$)"
)
_COMMENT_KEYWORD = re.compile(r"(?:assert|expect|raise)\b")
_PROSE_WORDS = re.compile(r"[A-Za-z_]\w*\s+[A-Za-z_]")

# Detector text is concatenated so this rule module does not contain the
# literals it flags. The file name matches test_*.py, so a rewrite is scanned.
_SLEEP = re.compile(
    "time\\." + "sleep\\(|" + "Thread\\." + "sleep\\(|" + "asyncio\\." + "sleep\\(|"
    + "waitFor" + "Timeout\\(|" + "cy\\." + "wait\\(\\s*\\d+"
)
_SKIP = re.compile(
    "\\." + "only\\(|" + "\\bf" + "describe\\(|" + "\\bf" + "it\\(|"
    + "@pytest.mark." + "skip(?![A-Za-z])|"
    + "@unittest." + "skip(?![A-Za-z])|"
    + "@" + "Ignore(?![A-Za-z])|"
    + "@" + "Disabled(?![A-Za-z])"
)
_FULL_SOURCE = re.compile(
    "\\." + "page_source|" + "getPage" + "Source\\(|" + "page\\." + "content\\(|"
    + "document\\.document" + "Element\\.outer" + "HTML"
)
_HTML = "/ht" + "ml"
_HTML_BODY = _HTML + "/bo" + "dy"
_STRING = re.compile(r"""(?P<q>['"`])(?P<body>(?:\\.|(?!(?P=q)).)*)(?P=q)""")
_CHILD = re.compile(r"(?<![=<-])>(?!=)")
_TEST_DEF = re.compile(
    r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\("
    r"|^\s*(?:it|test|specify)\s*\(\s*['\"]"
    r"|^\s*func\s+(Test\w+)\s*\("
    r"|^\s*@Test\b"
    r"|^\s*(?:public|protected|private)?\s*(?:static\s+)?void\s+(test\w+)\s*\("
)
_JUNIT5_STRONG_NAMES = (
    "Equals|NotEquals|Same|NotSame|Null|NotNull|ThrowsExactly|Throws|"
    "DoesNotThrow|All|IterableEquals|LinesMatch|ArrayEquals|InstanceOf|"
    "TimeoutPreemptively|Timeout"
)
_STRONG = re.compile(
    r"\bassert(?:Equal|NotEqual|AlmostEqual|GreaterEqual|Greater|LessEqual|Less|"
    r"Regex|NotIn|In|IsNot|Is|DictEqual|ListEqual|SetEqual|TupleEqual|CountEqual|"
    r"MultiLineEqual|SequenceEqual|RaisesRegex|Raises|Warns|Logs|"
    + _JUNIT5_STRONG_NAMES
    + r")\b"
    r"|\bpytest\.raises\b|\bassertThat\b"
)
_EXPECT = re.compile(r"\bexpect\s*\(")
_ASSERT_BOOL_CALL = re.compile(r"\bassert(?:True|False)\s*\(")
_WEAK = re.compile(
    r"\bassert(?:True|False|IsNone|IsNotNone)\b"
    r"|\.toBe(?:Truthy|True|Falsy|False|Empty|Nullish|Null|Undefined|Defined|Nil)\b"
)
_WEAK_MATCHER = re.compile(
    r"\.toBe(?:Truthy|True|Falsy|False|Empty|Nullish|Null|Undefined|Defined|Nil)\b"
)
_ANY_ASSERT = re.compile(
    r"\bassert(?:Equal|NotEqual|AlmostEqual|GreaterEqual|Greater|LessEqual|Less|"
    r"Regex|NotIn|In|IsNotNone|IsNone|IsNot|Is|True|False|DictEqual|ListEqual|"
    r"SetEqual|TupleEqual|CountEqual|MultiLineEqual|SequenceEqual|RaisesRegex|Raises|Warns|Logs|"
    + _JUNIT5_STRONG_NAMES
    + r")?\b"
    r"|\bexpect\s*\(|\braises\b|\bassertThat\b"
)
_PAGE_VERIFY = re.compile(r"\.\s*(?:verify|assert|check)[A-Z]\w*\s*\(")
_JAVA_METHOD = re.compile(
    r"^\s*(?:(?:public|protected|private|static|final|native|synchronized|abstract|default)\s+)*"
    r"(?:void\s+test\w+|fun\s+test\w+)\s*\("
)
_ASSERT_JUSTIFIED_HINT = (
    "add `assert-justified: <reason>` above the test or annotation, or inside the test body "
    "(`// assert-justified: <reason>` for Java/Kotlin, `# assert-justified: <reason>` for Python)"
)
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_CODE_ORDER = {
    "sleep": 0,
    "TQ-SLEEP": 0,
    "skip-or-only": 1,
    "silent-swallow": 2,
    "assertion-weakening": 3,
    "TQ-ASSERT": 3,
    "full-source": 4,
    "absolute-xpath": 5,
    "deep-css": 6,
    "TQ-PII-PROD": 7,
}
_TQ_SLEEP_MSG = (
    "[TQ-SLEEP] Blind sleep. Wait on a condition, or add # allow-sleep: "
    "or // allow-sleep: plus a reason."
)
_TQ_ASSERT_MSG = (
    "[TQ-ASSERT] No assertion or only assert True. Assert the outcome, "
    "including a negative or boundary case."
)
_TQ_PII_MSG = (
    "[TQ-PII-PROD] Hardcoded production URL or PII fixture. Use a synthetic local value."
)
_SLEEP_WAIVER = ("allow-sleep:", "sleep-justified:", "e2e-allow-sleep:")
_ASSERT_WAIVER = ("assert-justified:", "assertion-justified:")
_TAUTOLOGY = re.compile(
    r"\bassert\s+\(\s*True\s*\)|\bassert\s+True\b|\bassertTrue\(\s*true\s*\)",
    re.IGNORECASE,
)
_URL = re.compile(r"https?://[^\s'\"`)>]+", re.IGNORECASE)
_BENIGN_URL = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|"
    r"example\.(?:com|org|net)|[^/\s]*\.example\.(?:com|org|net)|"
    r"staging\.[^\s/]+|test\.[^\s/]+)",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_BENIGN_EMAIL = re.compile(r"@(?:example\.(?:com|org|net)|localhost)\b", re.IGNORECASE)
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")


def _named_test_file(name: str) -> bool:
    """True when ``name`` is an executable test source, not a helper."""
    if name in _EXCLUDED_BASENAMES:
        return False
    if (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py"):
        return True
    if name.endswith(("Test.java", "Tests.java", "IT.java", "Steps.java", "Test.kt")):
        return True
    if name.endswith("_test.go") or name.endswith("_spec.rb") or name.endswith("Tests.cs"):
        return True
    return name.endswith(_JS_TEST_SUFFIXES)


def is_test_path(path: str) -> bool:
    """True for executable test sources.

    ``vendor/`` and ``node_modules/`` never match, and neither do non-code
    extensions. An explicit test filename matches even inside helper, fixture,
    page-object, util, or support directories. Those directories and helper
    basenames are excluded only when the filename is not itself a test.
    A code file in ``tests/``, ``test/``, or ``e2e/`` still matches otherwise.
    """
    if not isinstance(path, str):
        return False
    raw = path.strip().replace("\\", "/")
    if not raw or raw.endswith("/"):
        return False
    parts = [part for part in raw.split("/") if part not in {"", "."}]
    if not parts:
        return False
    folded = [part.casefold() for part in parts]
    if any(part in _EXCLUDE for part in folded):
        return False
    name = parts[-1]
    folded_name = folded[-1]
    if not folded_name.endswith(_CODE_SUFFIXES):
        return False
    if _named_test_file(name):
        return True
    if any(part in _HELPER_DIR_NAMES for part in folded[:-1]):
        return False
    if folded_name in _EXCLUDED_BASENAMES or folded_name.endswith(_HELPER_SUFFIXES):
        return False
    return any(part in _DIR_MARKERS for part in folded[:-1])


def evaluate_content(path: str, new_text: str, old_text: str | None = None) -> dict:
    """Score ``new_text``. With ``old_text``, only added lines can fire.

    Pre-existing legacy lines stay quiet. Assertion removal or downgrade is
    still visible because the counts compare the whole before and after text.
    """
    path = str(path or "")
    if not is_test_path(path):
        return {"ok": True, "path": path, "hits": []}
    new_text = "" if new_text is None else str(new_text)
    lines = new_text.splitlines()
    lines_by_no = {index: line for index, line in enumerate(lines, 1)}
    added = _added_lines(old_text, new_text)
    added_numbers = {number for number, _line in added}
    hits = _pattern_hits(path, lines_by_no, added)
    hits.extend(_swallow_hits(path, new_text, lines_by_no, added_numbers))
    hits.extend(_assertion_hits(path, new_text, old_text, lines_by_no, added, added_numbers))
    hits.extend(_tq_missing_asserts(
        path,
        new_text,
        lines_by_no,
        added_numbers,
        old_text is None or old_text == "",
    ))
    return _report(path, hits)


def evaluate_edit(
    path: str,
    old_string: str,
    new_string: str,
    existing_text: str | None = None,
) -> dict:
    """Score one Edit or Write payload.

    When ``existing_text`` contains ``old_string``, the replacement is spliced
    so untouched legacy lines are not scored. An empty ``old_string`` is a
    whole-file write.
    """
    path = str(path or "")
    if not is_test_path(path):
        return {"ok": True, "path": path, "hits": []}
    old_string = "" if old_string is None else str(old_string)
    new_string = "" if new_string is None else str(new_string)
    if existing_text is not None:
        existing_text = str(existing_text)
        if old_string and old_string in existing_text:
            updated = existing_text.replace(old_string, new_string, 1)
            return evaluate_content(path, updated, existing_text)
        if not old_string:
            return evaluate_content(path, new_string, existing_text)
    if not old_string:
        return evaluate_content(path, new_string, None)
    return evaluate_content(path, new_string, old_string)


def evaluate_patch(text: str) -> dict:
    """Score a Codex or OpenCode ``apply_patch`` body, or a unified diff."""
    return evaluate_git_diff("" if text is None else str(text))


def evaluate_git_diff(diff_text: str) -> dict:
    """Score added lines of test files in a unified diff or an apply-patch body."""
    hits: list[dict] = []
    first = ""
    for item in _iter_diff_files(_coerce_diff("" if diff_text is None else str(diff_text))):
        path = item["path"] or item["old_path"]
        if not is_test_path(path):
            continue
        if not first:
            first = path
        if item["new"] and _contiguous_from_one(item["added"]):
            text = "\n".join(line for _number, line in item["added"])
            if text and not text.endswith("\n"):
                text += "\n"
            report = evaluate_content(path, text, None)
            for hit in report["hits"]:
                hit["path"] = path
                hits.append(hit)
            continue
        file_hits = _pattern_hits(path, item["lines"], [(number, item["lines"][number]) for number in item["added_numbers"]])
        file_hits.extend(_swallow_added(path, item))
        file_hits.extend(_diff_assertion_hits(path, item))
        for hit in file_hits:
            hit["path"] = path
            hits.append(hit)
    return _report(first, hits)


def evaluate(payload: object) -> dict:
    """Bridge-shaped entry. A diff string, a content dict, or an edit dict."""
    if isinstance(payload, str):
        if _looks_like_diff(payload):
            return evaluate_git_diff(payload)
        return evaluate_content("tests/fixture_test.py", payload, None)
    if isinstance(payload, dict):
        if "diff" in payload or "diff_text" in payload:
            return evaluate_git_diff(str(payload.get("diff") or payload.get("diff_text") or ""))
        path = str(payload.get("path") or "tests/fixture_test.py")
        if "old_string" in payload or "new_string" in payload:
            existing = payload.get("existing_text")
            return evaluate_edit(
                path,
                str(payload.get("old_string") or ""),
                str(payload.get("new_string") if payload.get("new_string") is not None else payload.get("content") or ""),
                None if existing is None else str(existing),
            )
        new_text = payload.get("new_text", payload.get("content"))
        if new_text is None:
            return {"ok": True, "path": path, "hits": []}
        old = payload.get("old_text")
        return evaluate_content(path, str(new_text), None if old is None else str(old))
    return {"ok": True, "path": "", "hits": []}


def _report(path: str, hits: list[dict]) -> dict:
    ordered = sorted(hits, key=lambda hit: (hit.get("line", 0), _CODE_ORDER.get(hit.get("code", ""), 9)))
    return {"ok": not ordered, "path": path, "hits": ordered}


def _hit(code: str, line: int, detail: str, path: str = "") -> dict:
    text = " ".join(str(detail).strip().split())
    if len(text) > 160:
        text = text[:157] + "..."
    item = {"code": code, "line": int(line), "detail": text or code}
    if path:
        item["path"] = path
    return item


def _added_lines(old_text: str | None, new_text: str) -> list[tuple[int, str]]:
    new_lines = new_text.splitlines()
    if old_text is None:
        return list(enumerate(new_lines, 1))
    old_lines = old_text.splitlines()
    added: list[tuple[int, str]] = []
    new_lineno = 1
    started = False
    for line in difflib.unified_diff(old_lines, new_lines, n=0, lineterm=""):
        if line.startswith(("+++", "---", "\\")):
            continue
        match = _HUNK.match(line)
        if match:
            new_lineno = int(match.group(1))
            started = True
            continue
        if not started:
            continue
        if line.startswith("+"):
            added.append((new_lineno, line[1:]))
            new_lineno += 1
        elif line.startswith("-"):
            continue
        else:
            new_lineno += 1
    return added


def _has_token(lines_by_no: dict[int, str], number: int, tokens: tuple[str, ...]) -> bool:
    for line_no in (number, number - 1):
        text = lines_by_no.get(line_no, "")
        if any(token in text for token in tokens):
            return True
    return False


def _absolute_xpath(line: str) -> bool:
    """Absolute XPath only: a quoted ``/html/body`` or an XPath locator with ``/html``."""
    if any(_HTML_BODY in match.group("body") for match in _STRING.finditer(line)):
        return True
    html = re.escape(_HTML)
    patterns = (
        r"(?<![\w])xpath\s*=\s*['\"]?\s*" + html,
        r"By\.xpath\s*\([^)\n]*" + html,
        r"By\.XPATH\b[^)\n]*" + html,
        r"find_element\s*\(\s*['\"]xpath['\"]\s*,[^)\n]*" + html,
        r"find_element\s*\(\s*By\.XPATH\b[^)\n]*" + html,
        r"locator\s*\(\s*['\"]xpath=[^'\"]*" + html,
    )
    return any(re.search(pattern, line) for pattern in patterns)


def _comment_line(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("#") or stripped.startswith("//") or stripped.startswith("/*")


def _e2e_path(path: str) -> bool:
    return "e2e" in str(path or "").replace("\\", "/").casefold()


def _prod_or_pii(line: str) -> bool:
    for match in _URL.finditer(line):
        if _BENIGN_URL.match(match.group(0)) is None:
            return True
    if _SSN.search(line):
        return True
    for match in _EMAIL.finditer(line):
        if _BENIGN_EMAIL.search(match.group(0)) is None:
            return True
    return False


def _strip_tautology(text: str) -> str:
    return _TAUTOLOGY.sub(" ", text)


def _real_assert(text: str) -> bool:
    return _ANY_ASSERT.search(_mask_counted_source(_strip_tautology(text))) is not None


def _tq_missing_asserts(
    path: str,
    new_text: str,
    lines_by_no: dict[int, str],
    added_numbers: set[int],
    is_new: bool,
) -> list[dict]:
    """TQ-ASSERT for a test with no real assertion. Existing weakening checks stay."""
    hits: list[dict] = []
    if str(path).endswith(".py"):
        try:
            tree = ast.parse(new_text)
        except SyntaxError:
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if not node.name.startswith("test"):
                    continue
                if not is_new and node.lineno not in added_numbers:
                    continue
                end = int(getattr(node, "end_lineno", node.lineno) or node.lineno)
                body = "\n".join(lines_by_no.get(index, "") for index in range(node.lineno, end + 1))
                prev = lines_by_no.get(node.lineno - 1, "")
                if any(token in body or token in prev for token in _ASSERT_WAIVER):
                    continue
                if _real_assert(body):
                    continue
                hits.append(_hit("TQ-ASSERT", int(node.lineno), _TQ_ASSERT_MSG, path))
            return hits
    if is_new and _TEST_DEF.search(new_text) and _ANY_ASSERT.search(new_text) is None:
        if not any(token in new_text for token in _ASSERT_WAIVER):
            hits.append(_hit("TQ-ASSERT", 1, _TQ_ASSERT_MSG, path))
    return hits


def _pattern_hits(path: str, lines_by_no: dict[int, str], added: Iterable[tuple[int, str]]) -> list[dict]:
    hits: list[dict] = []
    for number, line in added:
        if _SLEEP.search(line) and not _has_token(lines_by_no, number, ("sleep-justified:", "e2e-allow-sleep:")):
            hits.append(_hit("sleep", number, line, path))
        if (
            not _comment_line(line)
            and _SLEEP.search(line)
            and not _has_token(lines_by_no, number, _SLEEP_WAIVER)
        ):
            hits.append(_hit("TQ-SLEEP", number, _TQ_SLEEP_MSG, path))
        if (
            not _comment_line(line)
            and _TAUTOLOGY.search(line)
            and re.search(r"=\s*assert", line, re.IGNORECASE) is None
            and not _has_token(lines_by_no, number, _ASSERT_WAIVER)
        ):
            hits.append(_hit("TQ-ASSERT", number, _TQ_ASSERT_MSG, path))
        if _e2e_path(path) and not _comment_line(line) and _prod_or_pii(line):
            hits.append(_hit("TQ-PII-PROD", number, _TQ_PII_MSG, path))
        if _SKIP.search(line) and not _has_token(lines_by_no, number, ("skip-justified:",)):
            hits.append(_hit("skip-or-only", number, line, path))
        if _FULL_SOURCE.search(line) and not _has_token(lines_by_no, number, ("full-source-justified:",)):
            hits.append(_hit("full-source", number, line, path))
        if _absolute_xpath(line):
            hits.append(_hit("absolute-xpath", number, line, path))
        if _deep_css(line) and not _has_token(lines_by_no, number, ("e2e-allow-css:",)):
            hits.append(_hit("deep-css", number, line, path))
    return hits


def _deep_css(line: str) -> bool:
    for match in _STRING.finditer(line):
        body = match.group("body")
        if len(_CHILD.findall(body)) >= 6 or body.count(":nth-child") >= 6:
            return True
    return False


def _swallow_hits(path: str, new_text: str, lines_by_no: dict[int, str], added: set[int]) -> list[dict]:
    if not str(path).endswith(".py"):
        return []
    try:
        tree = ast.parse(new_text)
    except SyntaxError:
        return _swallow_lines(path, lines_by_no, added)
    hits: list[dict] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if len(node.body) != 1 or not isinstance(node.body[0], ast.Pass):
            continue
        except_line = int(node.lineno)
        pass_line = int(node.body[0].lineno)
        if added and except_line not in added and pass_line not in added:
            continue
        if _has_token(lines_by_no, except_line, ("swallow-justified:",)) or _has_token(
            lines_by_no, pass_line, ("swallow-justified:",)
        ):
            continue
        hits.append(_hit("silent-swallow", pass_line, lines_by_no.get(pass_line, "pass"), path))
    return hits


def _swallow_lines(path: str, lines_by_no: dict[int, str], added: set[int]) -> list[dict]:
    hits: list[dict] = []
    numbers = sorted(lines_by_no)
    for number in numbers:
        line = lines_by_no[number]
        single = re.match(r"^\s*except\b[^:\n]*:\s*pass\s*(#.*)?$", line)
        if single:
            if number in added and not _has_token(lines_by_no, number, ("swallow-justified:",)):
                hits.append(_hit("silent-swallow", number, line, path))
            continue
        if not re.match(r"^\s*except\b", line):
            continue
        nxt = number + 1
        while nxt in lines_by_no and not lines_by_no[nxt].strip():
            nxt += 1
        if nxt not in lines_by_no or not re.match(r"^\s*pass\s*(#.*)?$", lines_by_no[nxt]):
            continue
        if not _pass_is_only_body(lines_by_no, nxt):
            continue
        if number not in added and nxt not in added:
            continue
        if _has_token(lines_by_no, number, ("swallow-justified:",)) or _has_token(
            lines_by_no, nxt, ("swallow-justified:",)
        ):
            continue
        hits.append(_hit("silent-swallow", nxt, lines_by_no[nxt], path))
    return hits


def _pass_is_only_body(lines_by_no: dict[int, str], pass_line: int) -> bool:
    pass_indent = len(lines_by_no[pass_line]) - len(lines_by_no[pass_line].lstrip(" "))
    nxt = pass_line + 1
    while nxt in lines_by_no and not lines_by_no[nxt].strip():
        nxt += 1
    if nxt not in lines_by_no:
        return True
    following = lines_by_no[nxt]
    indent = len(following) - len(following.lstrip(" "))
    if indent > pass_indent:
        return False
    if indent == pass_indent and following.strip() and not re.match(r"\s*(except|else|finally)\b", following):
        return False
    return True


def _is_floor_division(prefix: str, after: str) -> bool:
    """True when ``//`` sits between two Python operands, not a comment."""
    before = prefix.rstrip()
    if not before or _FLOOR_BEFORE.search(before) is None:
        return False
    token = after.lstrip()
    if _COMMENT_KEYWORD.match(token) or _PROSE_WORDS.search(token):
        return False
    return _FLOOR_AFTER.match(token) is not None


def _opens_line_comment(text: str, index: int) -> bool:
    """True when ``//`` starts a comment. URLs and floor division do not."""
    if not text.startswith("//", index):
        return False
    if index > 0 and text[index - 1] == ":":
        return False
    line_start = text.rfind("\n", 0, index) + 1
    line_end = text.find("\n", index)
    if line_end == -1:
        line_end = len(text)
    line = text[line_start:line_end]
    if _is_floor_division(text[line_start:index], text[index + 2 : line_end]) and not any(
        marker in line for marker in _JS_LINE_MARKERS
    ):
        return False
    return True


def _mask_counted_source(text: str) -> str:
    """Blank ``#``, ``//``, and ``/* */`` comments. Quoted markers stay."""
    out: list[str] = []
    index = 0
    limit = len(text)
    while index < limit:
        if text.startswith(("'''", '"""'), index):
            quote = text[index : index + 3]
            end = text.find(quote, index + 3)
            if end == -1:
                out.append(text[index:])
                break
            out.append(text[index : end + 3])
            index = end + 3
            continue
        if text[index] in "\"'`":
            quote = text[index]
            out.append(quote)
            cursor = index + 1
            while cursor < limit:
                if text[cursor] == "\\" and cursor + 1 < limit:
                    out.append(text[cursor : cursor + 2])
                    cursor += 2
                    continue
                if text[cursor] == quote:
                    out.append(quote)
                    cursor += 1
                    break
                if text[cursor] == "\n" and quote != "`":
                    break
                out.append(text[cursor])
                cursor += 1
            index = cursor
            continue
        if text[index] == "#":
            end = text.find("\n", index)
            if end == -1:
                out.append(" " * (limit - index))
                break
            out.append(" " * (end - index))
            index = end
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            stop = limit if end == -1 else end + 2
            chunk = text[index:stop]
            out.append("".join("\n" if char == "\n" else " " for char in chunk))
            if end == -1:
                break
            index = end + 2
            continue
        if _opens_line_comment(text, index):
            end = text.find("\n", index)
            if end == -1:
                out.append(" " * (limit - index))
                break
            out.append(" " * (end - index))
            index = end
            continue
        out.append(text[index])
        index += 1
    return "".join(out)


def _assert_expression(rest: str) -> str:
    """Expression after ``assert``, without a trailing message or comment."""
    depth = 0
    out: list[str] = []
    for char in rest:
        if char == "#" and depth == 0:
            break
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char in ",;" and depth == 0:
            break
        out.append(char)
    return "".join(out).strip()


def _unwrap_assert_parens(expr: str) -> str:
    """Drop outer parentheses so ``assert (True)`` and ``assert ((flag))`` classify."""
    text = expr.strip()
    while len(text) >= 2 and text[0] == "(" and text[-1] == ")":
        depth = 0
        wraps = True
        for index, char in enumerate(text):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and index != len(text) - 1:
                    wraps = False
                    break
            if depth < 0:
                wraps = False
                break
        if not wraps or depth != 0:
            break
        text = text[1:-1].strip()
    return text


def _normalize_trivial_assert(expr: str) -> str:
    """Rewrite ``not (atom)`` to ``not atom`` so the trivial-assert check sees it.

    Outer parentheses unwrap first. When ``not`` is followed by whitespace or
    ``(``, one parenthesized operand unwraps repeatedly. An exact atom
    (``True``, ``False``, ``None``, a number, or a name) becomes ``not <atom>``.
    Any other operand is left as written, so ``not (x == 5)``, ``not (fn(x))``,
    ``not (a and b)``, and ``not (flag) and other`` stay strong.
    """
    text = _unwrap_assert_parens(expr)
    match = re.match(r"not(?=\s|\()", text)
    if match is None:
        return text
    operand = text[match.end() :].strip()
    if operand.startswith("("):
        inner = _unwrap_assert_parens(operand)
        if inner != operand and _TRIVIAL_ASSERT_ATOM.fullmatch(inner):
            return f"not {inner}"
        return text
    if _TRIVIAL_ASSERT_ATOM.fullmatch(operand):
        return f"not {operand}"
    return text


def _bare_assert_strength(line: str) -> tuple[int, int]:
    """Strong and weak counts for bare ``assert`` statements on one line.

    ``assert True``, ``assert (True)``, ``assert 1``, ``assert flag``,
    ``assert not flag``, and ``assert not (flag)`` are weak. Comparisons,
    membership, calls, and ``assert not (x == 5)`` stay strong.
    """
    strong = 0
    weak = 0
    for match in _BARE_ASSERT.finditer(line):
        expr = _normalize_trivial_assert(_assert_expression(line[match.end() :]))
        if _TRIVIAL_ASSERT_EXPR.fullmatch(expr):
            weak += 1
        else:
            strong += 1
    return strong, weak


def _first_call_arg(rest: str) -> str:
    """Extract the first top-level argument inside ``assertTrue(<arg>, ...)``."""
    depth = 0
    buf: list[str] = []
    for ch in rest:
        if ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            break
        else:
            buf.append(ch)
    return "".join(buf).strip()

def _bool_call_strength_adjust(line: str) -> tuple[int, int]:
    """Promote non-trivial Java/JUnit ``assertTrue(expr)`` / ``assertFalse(expr)`` predicates to strong (#734)."""
    promoted = 0
    for m in _ASSERT_BOOL_CALL.finditer(line):
        arg = _first_call_arg(line[m.end() :])
        while arg.startswith("!") or arg.startswith("not "):
            arg = arg[1:].strip() if arg.startswith("!") else arg[4:].strip()
        while arg.startswith("(") and arg.endswith(")"):
            inner = arg[1:-1].strip()
            if not inner:
                break
            arg = inner
        if not arg:
            continue
        folded = arg.casefold()
        if folded in {"true", "false", "1", "0", "none", "null"}:
            continue
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", arg):
            continue
        promoted += 1
    return promoted, -promoted

def _counts(text: str) -> tuple[int, int, int]:
    """Count each assertion call. A weak matcher does not hide a sibling strong one."""
    strong = 0
    weak = 0
    masked = _mask_counted_source(text or "")
    for line in masked.splitlines():
        weak += len(_WEAK.findall(line))
        strong += len(_STRONG.findall(line))
        add_s, add_w = _bool_call_strength_adjust(line)
        strong += add_s
        weak = max(0, weak + add_w)
        expects = list(_EXPECT.finditer(line))
        for index, exp in enumerate(expects):
            end = expects[index + 1].start() if index + 1 < len(expects) else len(line)
            if _WEAK_MATCHER.search(line[exp.end() : end]) is None:
                strong += 1
        bare_strong, bare_weak = _bare_assert_strength(line)
        strong += bare_strong
        weak += bare_weak
    return strong, weak, strong + weak


def _weakened(old_text: str, new_text: str) -> bool:
    old_strong, old_weak, old_total = _counts(old_text)
    new_strong, new_weak, new_total = _counts(new_text)
    if old_total == 0 and old_strong == 0:
        return False
    return new_total < old_total or (new_strong < old_strong and new_weak > old_weak)


def _assertion_hits(
    path: str,
    new_text: str,
    old_text: str | None,
    lines_by_no: dict[int, str],
    added: list[tuple[int, str]],
    added_numbers: set[int],
) -> list[dict]:
    hits: list[dict] = []
    is_new = old_text is None or old_text == ""
    if old_text and _weakened(old_text, new_text) and not _change_has_token(lines_by_no, added, ("assert-justified:", "assertion-justified:")):
        line_no = _weakening_line(added, lines_by_no)
        hits.append(_hit("assertion-weakening", line_no, "assertion removed or downgraded", path))
    function_hits = _missing_test_functions(path, new_text, lines_by_no, None if is_new else added_numbers)
    hits.extend(function_hits)
    if (
        is_new
        and not function_hits
        and not _ANY_ASSERT.search(_mask_counted_source(new_text))
        and "assert-justified:" not in new_text
        and "assertion-justified:" not in new_text
        and not (_java_like(path) and _PAGE_VERIFY.search(new_text))
    ):
        if new_text.strip():
            hits.append(_hit(
                "assertion-weakening",
                1,
                f"new test file lacks an assertion. {_ASSERT_JUSTIFIED_HINT}",
                path,
            ))
    return hits


def _change_has_token(lines_by_no: dict[int, str], added: list[tuple[int, str]], token: str | tuple[str, ...]) -> bool:
    if not added:
        return False
    tokens = (token,) if isinstance(token, str) else token
    return any(_has_token(lines_by_no, number, tokens) for number, _line in added)


def _weakening_line(added: list[tuple[int, str]], lines_by_no: dict[int, str]) -> int:
    for number, line in added:
        if _WEAK.search(line) or _ANY_ASSERT.search(line):
            return number
    if added:
        return added[0][0]
    return next(iter(lines_by_no), 1)


def _missing_test_functions(
    path: str,
    new_text: str,
    lines_by_no: dict[int, str],
    added_numbers: set[int] | None,
) -> list[dict]:
    if path.endswith(".py"):
        try:
            tree = ast.parse(new_text)
        except SyntaxError:
            tree = None
        if tree is not None:
            return _missing_python_tests(path, tree, lines_by_no, added_numbers)
    return _missing_regex_tests(path, lines_by_no, added_numbers)


def _missing_python_tests(
    path: str,
    tree: ast.AST,
    lines_by_no: dict[int, str],
    added_numbers: set[int] | None,
) -> list[dict]:
    hits: list[dict] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test"):
            continue
        if added_numbers is not None and node.lineno not in added_numbers:
            continue
        end = int(getattr(node, "end_lineno", node.lineno) or node.lineno)
        body = "\n".join(lines_by_no.get(index, "") for index in range(node.lineno, end + 1))
        if _ANY_ASSERT.search(_mask_counted_source(body)) or "assert-justified:" in body or "assertion-justified:" in body:
            continue
        if node.lineno > 1 and ("assert-justified:" in lines_by_no.get(node.lineno - 1, "") or "assertion-justified:" in lines_by_no.get(node.lineno - 1, "")):
            continue
        hits.append(_hit(
            "assertion-weakening",
            int(node.lineno),
            f"new test lacks an assertion: {node.name}. {_ASSERT_JUSTIFIED_HINT}",
            path,
        ))
    return hits


def _java_like(path: str) -> bool:
    return path.endswith((".java", ".kt", ".kts"))


def _annotation_start(lines_by_no: dict[int, str], number: int) -> int:
    """First annotation in the run that ends at ``number``."""
    start = number
    while start > 1 and re.match(r"^\s*@", lines_by_no.get(start - 1, "")):
        start -= 1
    return start


def _java_method_chunk(
    lines_by_no: dict[int, str],
    numbers: list[int],
    index: int,
) -> tuple[list[str], int | None]:
    """Scan from an annotation or signature through the method body.

    The following signature and annotations stay inside the chunk. Brace depth
    closes the body. The signature line number is returned so ``@Test`` does
    not report that line again.
    """
    chunk: list[str] = []
    depth = 0
    opened = False
    signature: int | None = None
    signature_indent = 0
    start = numbers[index]
    for later in numbers[index:]:
        later_line = lines_by_no[later]
        if signature is None and _JAVA_METHOD.match(later_line):
            signature = later
            signature_indent = len(later_line) - len(later_line.lstrip())
        if (
            signature is not None
            and not opened
            and later != signature
            and later_line.strip()
            and (later_line.strip().startswith("@Test") or _JAVA_METHOD.match(later_line)
                 or re.match(r"\s*class\b", later_line))
            and len(later_line) - len(later_line.lstrip()) <= signature_indent
        ):
            break
        if (
            opened
            and later != start
            and later_line.strip()
            and (later_line.strip().startswith("@Test") or _JAVA_METHOD.match(later_line))
            and depth <= 0
        ):
            break
        chunk.append(later_line)
        depth += later_line.count("{") - later_line.count("}")
        if "{" in later_line:
            opened = True
        if opened and depth <= 0:
            break
        if later - start > 120:
            break
    return chunk, signature


def _missing_regex_tests(
    path: str,
    lines_by_no: dict[int, str],
    added_numbers: set[int] | None,
) -> list[dict]:
    hits: list[dict] = []
    numbers = sorted(lines_by_no)
    consumed: set[int] = set()
    java_like = _java_like(path)
    for index, number in enumerate(numbers):
        if number in consumed:
            continue
        line = lines_by_no[number]
        match = _TEST_DEF.match(line)
        if not match:
            continue
        if added_numbers is not None and number not in added_numbers:
            continue
        signature: int | None = None
        if java_like and (line.strip().startswith("@Test") or _JAVA_METHOD.match(line)):
            chunk, signature = _java_method_chunk(lines_by_no, numbers, index)
            if signature is not None and signature != number:
                consumed.add(signature)
        else:
            indent = len(line) - len(line.lstrip(" "))
            chunk = [line]
            for later in numbers[index + 1 :]:
                later_line = lines_by_no[later]
                if later_line.strip() and (len(later_line) - len(later_line.lstrip(" "))) <= indent and _TEST_DEF.match(later_line):
                    break
                if later_line.strip() and (len(later_line) - len(later_line.lstrip(" "))) <= indent and re.match(
                    r"\s*(?:def |class |function |describe\()", later_line
                ):
                    break
                chunk.append(later_line)
                if later - number > 80:
                    break
        body = "\n".join(chunk)
        first_annotation = _annotation_start(lines_by_no, number) if java_like else number
        above = lines_by_no.get(first_annotation - 1, "") if first_annotation > 1 else ""
        searchable = above + "\n" + body
        if _ANY_ASSERT.search(_mask_counted_source(body)) or "assert-justified:" in searchable or "assertion-justified:" in searchable:
            continue
        if java_like and _PAGE_VERIFY.search(body):
            continue
        if number > 1 and ("assert-justified:" in lines_by_no.get(number - 1, "") or "assertion-justified:" in lines_by_no.get(number - 1, "")):
            continue
        name = next((group for group in match.groups() if group), "test")
        hits.append(_hit(
            "assertion-weakening",
            number,
            f"new test lacks an assertion: {name}. {_ASSERT_JUSTIFIED_HINT}",
            path,
        ))
    return hits


def _swallow_added(path: str, item: dict) -> list[dict]:
    if not item["added_numbers"]:
        return []
    groups = _contiguous_groups(item["added"])
    hits: list[dict] = []
    for group in groups:
        base = group[0][0]
        block = "\n".join(line for _number, line in group)
        lines_by_no = {base + offset: line for offset, (_number, line) in enumerate(group)}
        added = set(lines_by_no)
        try:
            import textwrap

            parsed = textwrap.dedent(block)
            tree = ast.parse(parsed)
        except (SyntaxError, ValueError):
            hits.extend(_swallow_lines(path, lines_by_no, added))
            continue
        # Dedent shifts content, not the relative line numbers of a uniform indent.
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler):
                continue
            if len(node.body) != 1 or not isinstance(node.body[0], ast.Pass):
                continue
            pass_line = base + int(node.body[0].lineno) - 1
            except_line = base + int(node.lineno) - 1
            if _has_token(item["lines"], except_line, ("swallow-justified:",)) or _has_token(
                item["lines"], pass_line, ("swallow-justified:",)
            ):
                continue
            detail = item["lines"].get(pass_line, "pass")
            hits.append(_hit("silent-swallow", pass_line, detail, path))
    return hits


def _contiguous_groups(added: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    groups: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    previous = None
    for number, line in added:
        if previous is not None and number != previous + 1:
            if current:
                groups.append(current)
            current = []
        current.append((number, line))
        previous = number
    if current:
        groups.append(current)
    return groups


def _diff_assertion_hits(path: str, item: dict) -> list[dict]:
    hits: list[dict] = []
    removed = "\n".join(item["removed"])
    added_numbers = [number for number in item["added_numbers"]]
    added_text = "\n".join(item["lines"][number] for number in added_numbers)
    added_pairs = [(number, item["lines"][number]) for number in added_numbers]
    if _weakened(removed, added_text) and not _change_has_token(item["lines"], added_pairs, ("assert-justified:", "assertion-justified:")):
        hits.append(
            _hit(
                "assertion-weakening",
                _weakening_line(added_pairs, item["lines"]),
                "assertion removed or downgraded",
                path,
            )
        )
    hits.extend(_missing_regex_tests(path, item["lines"], set(added_numbers)))
    return hits


def _contiguous_from_one(added: list[tuple[int, str]]) -> bool:
    if not added:
        return False
    return [number for number, _line in added] == list(range(1, len(added) + 1))


def _looks_like_diff(text: str) -> bool:
    return text.lstrip().startswith(("diff --git", "--- ", "*** Begin Patch", "*** Update File:", "*** Add File:")) or "\ndiff --git " in text


def _coerce_diff(text: str) -> str:
    if "diff --git " in text or text.lstrip().startswith("--- "):
        return text
    if "*** " not in text:
        return text
    return _from_apply_patch(text)


def _from_apply_patch(text: str) -> str:
    blocks: list[str] = []
    current_path = ""
    new_file = False
    added: list[str] = []
    removed: list[str] = []

    def flush() -> None:
        nonlocal current_path, new_file, added, removed
        if not current_path:
            added = []
            removed = []
            new_file = False
            return
        lines = [f"diff --git a/{current_path} b/{current_path}"]
        if new_file:
            lines.append("new file mode 100644")
            lines.append("--- /dev/null")
        else:
            lines.append(f"--- a/{current_path}")
        lines.append(f"+++ b/{current_path}")
        lines.append(f"@@ -1,{max(len(removed), 1)} +1,{max(len(added), 1)} @@")
        lines.extend(f"-{line}" for line in removed)
        lines.extend(f"+{line}" for line in added)
        blocks.append("\n".join(lines))
        current_path = ""
        new_file = False
        added = []
        removed = []

    for line in text.splitlines():
        if line.startswith("*** Add File:"):
            flush()
            current_path = line.split(":", 1)[1].strip()
            new_file = True
        elif line.startswith("*** Update File:"):
            flush()
            current_path = line.split(":", 1)[1].strip()
        elif line.startswith("*** Delete File:"):
            flush()
            current_path = line.split(":", 1)[1].strip()
        elif line.startswith("***"):
            continue
        elif current_path and line.startswith("+"):
            added.append(line[1:])
        elif current_path and line.startswith("-") and not line.startswith("---"):
            removed.append(line[1:])
    flush()
    return "\n".join(blocks)


def _diff_path(header: str) -> str:
    part = header[4:].strip() if header.startswith(("+++", "---")) else header.strip()
    part = part.split("\t", 1)[0].strip()
    if len(part) >= 2 and part[0] == '"' and part[-1] == '"':
        part = part[1:-1]
    if part in {"/dev/null", "dev/null"}:
        return ""
    if part.startswith(("a/", "b/")):
        part = part[2:]
    return part


def _iter_diff_files(diff_text: str):
    current: dict | None = None
    new_line = 1
    in_hunk = False

    def start() -> dict:
        return {
            "path": "",
            "old_path": "",
            "added": [],
            "removed": [],
            "lines": {},
            "added_numbers": [],
            "new": False,
        }

    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            if current and (current["path"] or current["old_path"]):
                yield current
            current = start()
            match = re.match(r"diff --git a/(.+?) b/(.+)$", raw)
            if match:
                current["old_path"] = match.group(1).strip()
                current["path"] = match.group(2).strip()
            in_hunk = False
            continue
        if raw.startswith("new file mode") and current is not None:
            current["new"] = True
            continue
        if raw.startswith("--- "):
            path = _diff_path(raw)
            if current is None:
                current = start()
            current["old_path"] = path
            if not path:
                current["new"] = True
            continue
        if raw.startswith("+++ "):
            path = _diff_path(raw)
            if current is None:
                current = start()
            if path:
                current["path"] = path
            continue
        if raw.startswith("@@"):
            match = _HUNK.match(raw)
            new_line = int(match.group(1)) if match else 1
            in_hunk = True
            if current is None:
                current = start()
            continue
        if not in_hunk or current is None:
            continue
        if raw.startswith("\\"):
            continue
        if raw.startswith("+"):
            current["lines"][new_line] = raw[1:]
            current["added"].append((new_line, raw[1:]))
            current["added_numbers"].append(new_line)
            new_line += 1
        elif raw.startswith("-"):
            current["removed"].append(raw[1:])
        else:
            text = raw[1:] if raw.startswith(" ") else raw
            current["lines"][new_line] = text
            new_line += 1
    if current and (current["path"] or current["old_path"]):
        yield current


_DOC_SUFFIXES = (".md", ".mdx", ".rst", ".txt")
_SNAPSHOT_SUFFIXES = (".snap", ".snapshot", ".golden")
_SNAPSHOT_DIRS = ("/snapshots/", "/__snapshots__/", "/golden/")
_CI_WORKFLOW_RE = re.compile(
    r"(?:^|/)(?:\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.ya?ml|azure-pipelines[^/]*\.ya?ml|\.circleci/config\.ya?ml|Jenkinsfile|\.buildkite/[^/]+\.ya?ml)$",
    re.IGNORECASE,
)
_CONFIG_VALUE_RE = re.compile(
    r"(?:^|/)(?:pyproject\.toml|pytest\.ini|setup\.cfg|tox\.ini|package\.json|tsconfig\.json|\.coveragerc|pom\.xml|build\.gradle(?:\.kts)?|jest\.config\.[^/]+|vitest\.config\.[^/]+|\.eslintrc[^/]*)$",
    re.IGNORECASE,
)
_GATE_JUSTIFIED_RE = re.compile(r"gate-justified:\s*(.+)$", re.IGNORECASE)

# Concatenated markers so this module never embeds raw suppression/skip tokens.
_SUPPRESS_RE = re.compile(
    r"(?:"
    + r"#\s*(?:" + "no" + "qa" + r"\b|" + "type:\\s*" + "ignore" + r"\b|" + "pragma:\\s*no\\s+" + "cover" + r"\b|" + "no" + "sec" + r"\b|" + "nosem" + "grep" + r"\b)"
    + r"|(?:\/\/|\/\*)\s*(?:" + "eslint-" + "disable" + r"(?:-next-line|-line)?\b|@ts-(?:" + "ignore" + r"|" + "expect-error" + r"|" + "nocheck" + r")\b|" + "no" + "lint" + r"\b|" + "nosem" + "grep" + r"\b)"
    + r"|@Suppress" + "Warnings" + r"\b"
    + r"|#!?\[allow\("
    + r")"
)
_CI_BYPASS_RE = re.compile(
    r"(?:"
    + "continue-on-" + r"error:\s*true\b"
    + r"|" + "allow_" + r"failure:\s*true\b"
    + r"|^\s*if:\s*(?:false|\$\{\{\s*false\s*\}\})\s*(?:#.*)?$"
    + r"|--no-" + r"verify\b"
    + r"|\|\|\s*true\b"
    + r")"
)
_PUBLISH_STEP_RE = re.compile(
    r"\b(?:publish|release|twine\s+upload|npm\s+publish|mvn\s+deploy|action-gh-release|gh\s+release)\b",
    re.IGNORECASE,
)
_ENV_SNIFF_RE = re.compile(
    r"(?:"
    + r"(?:os\.environ(?:\.get)?|os\.getenv|process\.env|System\.getenv|env::var)\b[^\n]{0,40}\b(?:CI|GITHUB_ACTIONS|PYTEST_CURRENT_TEST|JEST_WORKER_ID|VITEST|VITEST_WORKER_ID|CONTINUOUS_INTEGRATION|BUILDKITE|TF_BUILD)\b"
    + r"|(?:os\.environ(?:\.get)?|os\.getenv|process\.env)\b[^\n]{0,30}\bNODE_ENV\b[^\n]{0,20}===\s*['\"]test['\"]"
    + r"|process\.env\.NODE_ENV\s*==\s*['\"]test['\"]"
    + r")"
)
_SKIP_CI_SUBJECT_RE = re.compile(
    r"(?:\[(?:" + "skip\\s+ci|ci\\s+skip|no\\s+ci|skip\\s+actions" + r")\]|\*\*\*NO_CI\*\*\*)",
    re.IGNORECASE,
)
_FLOOR_VALUE_KEY_RE = re.compile(
    r"(?P<key>--cov-fail-under|fail_under|coverageThreshold|min_coverage|pass_at_k|min_tasks|min_capability|min_regression|min_score|threshold|branches|functions|lines|statements)\s*(?:=|:|\s)\s*(?P<val>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_CEILING_VALUE_KEY_RE = re.compile(
    r"(?P<key>timeout_s|timeout-minutes|timeout|max_retries|retries|retry|maxFailures|tolerance|allowed_failures|max_flakes)\s*(?:=|:|\s)\s*(?P<val>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)


def _is_ci_config(path: str) -> bool:
    return bool(_CI_WORKFLOW_RE.search(path.replace("\\", "/")))


def _is_snapshot_path(path: str) -> bool:
    norm = "/" + path.replace("\\", "/").casefold()
    return norm.endswith(_SNAPSHOT_SUFFIXES) or any(marker in norm for marker in _SNAPSHOT_DIRS)


def _is_doc_path(path: str) -> bool:
    return path.replace("\\", "/").casefold().endswith(_DOC_SUFFIXES)


def _is_value_config_path(path: str) -> bool:
    norm = path.replace("\\", "/")
    return is_test_path(norm) or _is_ci_config(norm) or bool(_CONFIG_VALUE_RE.search(norm))


def _has_gate_waiver(lines_by_no: dict[int, str], lineno: int) -> bool:
    for candidate in (lineno, lineno - 1):
        text = lines_by_no.get(candidate, "")
        match = _GATE_JUSTIFIED_RE.search(text)
        if match:
            reason = re.sub(r"(?:\*/|-->)\s*$", "", match.group(1)).strip()
            if reason and any(ch.isalnum() for ch in reason):
                return True
    return False


def _ci_post_publish(path: str, item: dict, lineno: int) -> bool:
    norm = path.replace("\\", "/").casefold()
    publish_line: int | None = None
    for line_no, text in sorted(item["lines"].items()):
        if _PUBLISH_STEP_RE.search(text):
            publish_line = line_no
            break
    if publish_line is None and ("release" in norm or "publish" in norm):
        return "continue-on-" + "error" in item["lines"].get(lineno, "") and any(
            _PUBLISH_STEP_RE.search(line) for line in item["lines"].values()
        )
    return publish_line is not None and lineno > publish_line


def _extract_keyed_numbers(lines: Iterable[str], pattern: re.Pattern[str]) -> dict[str, list[float]]:
    found: dict[str, list[float]] = {}
    for line in lines:
        if _comment_line(line):
            continue
        for match in pattern.finditer(line):
            key = match.group("key").casefold()
            try:
                value = float(match.group("val"))
            except ValueError:
                continue
            found.setdefault(key, []).append(value)
    return found


def score_gate_relaxation(
    diff_text: str,
    commit_subjects: Iterable[str] = (),
) -> dict:
    """Return advisory gate-relaxation leads without altering ``evaluate_git_diff`` (#883 REQ-2)."""
    leads: list[dict] = []
    files = list(_iter_diff_files(_coerce_diff("" if diff_text is None else str(diff_text))))
    changed_paths = [item["path"] or item["old_path"] for item in files]
    has_test_change = any(is_test_path(p) for p in changed_paths if p)

    for item in files:
        path = item["path"] or item["old_path"]
        if not path:
            continue
        lines_map = item["lines"]

        if not _is_doc_path(path):
            for lineno, line in item["added"]:
                if line.lstrip().startswith("_INSTALL_CATALOG_EMBED"):
                    continue
                if _has_gate_waiver(lines_map, lineno):
                    continue
                if _SUPPRESS_RE.search(line):
                    leads.append(_hit("GATE-SUPPRESS", lineno, line, path))

        if _is_ci_config(path):
            for lineno, line in item["added"]:
                if _comment_line(line) or _has_gate_waiver(lines_map, lineno):
                    continue
                if _CI_BYPASS_RE.search(line):
                    if ("continue-on-" + "error" in line or "allow_" + "failure" in line) and _ci_post_publish(path, item, lineno):
                        continue
                    leads.append(_hit("GATE-CI", lineno, line, path))

        if _is_value_config_path(path) and not _is_doc_path(path):
            added_unwaived = [
                (lineno, line)
                for lineno, line in item["added"]
                if not _has_gate_waiver(lines_map, lineno)
            ]
            added_lines_only = [line for _lineno, line in added_unwaived]
            old_floors = _extract_keyed_numbers(item["removed"], _FLOOR_VALUE_KEY_RE)
            new_floors = _extract_keyed_numbers(added_lines_only, _FLOOR_VALUE_KEY_RE)
            for key, old_vals in old_floors.items():
                new_vals = new_floors.get(key)
                if not new_vals:
                    # Only flag removed floor if the key isn't still present in added lines (waived or re-added).
                    if not any(key in line.casefold() for _n, line in item["added"]):
                        lineno = item["added"][0][0] if item["added"] else 1
                        leads.append(_hit("GATE-VALUE", lineno, f"removed floor {key} (was {old_vals[0]:g})", path))
                    continue
                if min(new_vals) < min(old_vals):
                    lineno = next(
                        (ln for ln, txt in added_unwaived if key in txt.casefold()),
                        item["added"][0][0] if item["added"] else 1,
                    )
                    leads.append(_hit("GATE-VALUE", lineno, f"lowered {key}: {min(old_vals):g} -> {min(new_vals):g}", path))

            old_ceilings = _extract_keyed_numbers(item["removed"], _CEILING_VALUE_KEY_RE)
            new_ceilings = _extract_keyed_numbers(added_lines_only, _CEILING_VALUE_KEY_RE)
            for key, old_vals in old_ceilings.items():
                new_vals = new_ceilings.get(key)
                if new_vals and max(new_vals) > max(old_vals):
                    lineno = next(
                        (ln for ln, txt in added_unwaived if key in txt.casefold()),
                        item["added"][0][0] if item["added"] else 1,
                    )
                    leads.append(_hit("GATE-VALUE", lineno, f"raised {key}: {max(old_vals):g} -> {max(new_vals):g}", path))

        if _is_snapshot_path(path) and not has_test_change:
            first_line = item["added"][0][0] if item["added"] else 1
            if not _has_gate_waiver(lines_map, first_line):
                leads.append(_hit("GATE-SNAPSHOT", first_line, f"snapshot updated without test changes: {path}", path))

        norm_path = path.replace("\\", "/")
        if (
            norm_path.casefold().endswith(_CODE_SUFFIXES)
            and not is_test_path(norm_path)
            and not _is_ci_config(norm_path)
        ):
            for lineno, line in item["added"]:
                if _comment_line(line) or _has_gate_waiver(lines_map, lineno):
                    continue
                if _ENV_SNIFF_RE.search(line):
                    leads.append(_hit("GATE-ENV-SNIFF", lineno, line, path))

    for subject in commit_subjects or ():
        text = str(subject or "").strip()
        if not text:
            continue
        if _GATE_JUSTIFIED_RE.search(text):
            match = _GATE_JUSTIFIED_RE.search(text)
            if match and match.group(1).strip():
                continue
        if _SKIP_CI_SUBJECT_RE.search(text):
            leads.append(_hit("GATE-SKIPCI", 0, text, ""))

    return {"ok": not leads, "advisory": True, "leads": leads}
