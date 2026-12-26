#!/usr/bin/env python3
"""
Pre-done self-review gate (#7325): fail a repository artifact whose views drift or whose gaps lack a rule.
Checks one markdown repository artifact (PR body, handoff note, status doc):
1. Status table parity: every mermaid node that names a table ID must carry that row's status.
2. Every Blocked/Skipped row cites a permitting rule (``rule:``) and an alternative tried (``alt:``
   naming a mock, fixture, stub, fake, simulator or recording) that points at an existing covering
   test file (``path`` or ``path::name``; the name must appear in the file); negations such as
   "no", "not yet", "candidate", "TODO" or "pending" before the first path fail (#7360 gap). A
   non-data block (human step, platform-only, feature off) may use
   ``alt: none-possible (<reason>) verified: <how>``; data-blocked rows may not.
3. Declared counts (``Blocked: 3``) match the table.
4. A non-empty ``## What's missing`` section answers "are we missing any?"; a bare "nothing"/"none"
   needs a ``verified: <how>`` note.
Exit 0 pass, 1 findings, 2 usage error. ``--gate OBS.json`` is the mechanical
done gate: exit 0 pass, 1 a rule was skipped, 2 usage or bad JSON.
``--shell-check [PROJECT_ROOT]`` checks edited shell scripts for syntax errors
and new CR bytes: exit 0 pass, 1 findings, 2 usage error. A ``diff`` or
``diff_text`` on the gate object, or the working tree when a root is set and
no diff is passed, is scored by the test quality gate so instruction-only
hosts and GAP-EXIT2 hosts see the same findings. Stdlib only.
"""
from __future__ import annotations
from collections.abc import Sequence
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
GAP_STATUSES = ("blocked", "skipped")
STATUS_WORDS = ("passed", "pass", "done", "failed", "fail", "blocked", "skipped", "wip", "todo",
                "in progress", "pending", "mocked")
ALIASES = dict(zip(("pass", "fail", "approved", "fixed"), ("passed", "failed", "passed", "passed")))
_NEGATED_PASS = re.compile(r"\b(?:not(?:\s+yet)?|never|no|without)\s+(?:passed|pass|done|approved|fixed)\b", re.I)
_FAILURE_FIRST_WORDS = ("failed", "fail", "blocked", "skipped", "wip", "todo", "in progress", "pending")
_ALL_STATUS_WORDS = STATUS_WORDS + ("approved", "fixed")
ALTERNATIVE = re.compile(r"\balt:\s*\S.*\b(mock|fixture|stub|fake|simulat|record|emulat)", re.I)
ALT_TEXT = re.compile(r"\balt:\s*(.*)", re.I)
NEGATION = re.compile(r"\b(no|not|never|none|candidate|todo|tbd|pending|planned|later|missing|without)\b", re.I)
PATH_TOKEN = re.compile(r"`?([\w./-]+\.\w+)(?:(?:::|#)([\w.-]+))?`?")
NONE_POSSIBLE = re.compile(r"none-possible\s*\(\s*[^)\s][^)]*\)\s*verified:\s*\S", re.I)
DATA_WORDS = re.compile(r"\b(data|dataset|fixtures?|mocks?|seed\w*|accounts?|credentials?|stubs?|records?|users?|tokens?)\b", re.I)
NOTHING = re.compile(r"^[-*\s]*(nothing|none|n/?a|nil)\.?\s*$", re.I)
VERIFIED = re.compile(r"\bverified:\s*\S", re.I)
RULE = re.compile(r"\brule:\s*\S", re.I)
MERMAID = re.compile(r"```mermaid\n(.*?)```", re.S)
NODE = re.compile(r"\b([A-Za-z][\w-]*)\s*(?:\[\[?|\(\(?|\{\{?|>)\s*\"?([^\]\)\}\"]*)")
CLASS = re.compile(r"^\s*class\s+([\w,-]+)\s+([\w-]+)", re.M)
COUNT = re.compile(r"\b(" + "|".join(w for w in STATUS_WORDS if " " not in w) + r")\s*[:=]\s*(\d+)\b", re.I)
MISSING = re.compile(r"^#{2,6}\s*what'?s missing\??\s*$(.*?)(?=^#{1,6}\s|\Z)", re.I | re.M | re.S)
def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]
def norm(status: str) -> str:
    text = status.strip().lower().replace("-", " ").replace("_", " ")
    if _NEGATED_PASS.search(text):
        return "failed"
    for word in sorted(_FAILURE_FIRST_WORDS, key=len, reverse=True):
        if re.search(rf"\b{word}\b", text):
            return ALIASES.get(word, word)
    for word in sorted(_ALL_STATUS_WORDS, key=len, reverse=True):
        if re.search(rf"\b{word}\b", text):
            return ALIASES.get(word, word)
    return text
def parse_table(text: str) -> list[dict]:
    """First markdown table with a Status/Verdict/Result column; rows keep the raw line for rule/alt search."""
    lines = text.splitlines()
    for i, line in enumerate(lines[:-1]):
        if "|" not in line or not re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1]):
            continue
        header = [cell.lower() for cell in _cells(line)]
        status_col = next((col for col in ("status", "verdict", "result") if col in header), None)
        if status_col is None:
            continue
        status_at = header.index(status_col)
        rows = []
        for row_line in lines[i + 2:]:
            if "|" not in row_line:
                break
            cells = _cells(row_line)
            if len(cells) <= status_at:
                continue
            rows.append({"id": cells[0].strip("` *"), "status": norm(cells[status_at]), "line": row_line})
        return rows
    return []
def mermaid_statuses(text: str, ids: set[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for block in MERMAID.findall(text):
        for node, label in NODE.findall(block):
            if node in ids and norm(label) in STATUS_WORDS + ("passed", "failed"):
                found.setdefault(node, []).append(norm(label))
        for nodes, klass in CLASS.findall(block):
            for node in nodes.split(","):
                if node in ids and norm(klass) in STATUS_WORDS + ("passed", "failed"):
                    found.setdefault(node, []).append(norm(klass))
    return found
def _covering_file(alt: str, roots: list[Path]) -> bool:
    for path, name in PATH_TOKEN.findall(alt):
        for root in roots:
            target = root / path
            if target.is_file():
                if not name or name in target.read_text(encoding="utf-8", errors="ignore"):
                    return True
    return False
def alternative_problem(line: str, roots: list[Path]) -> str | None:
    match = ALT_TEXT.search(line)
    if not match:
        return "with no 'alt:' mock/fixture/stub tried"
    alt = match.group(1).split("|")[0]
    if alt.strip().lower().startswith("none-possible"):
        if DATA_WORDS.search(line[:match.start()] + line[match.end():]):
            return "is data-blocked: 'alt: none-possible' is not allowed; cite an existing covering test"
        if not NONE_POSSIBLE.match(alt.strip()):
            return "with 'alt: none-possible' lacking '(<reason>) verified: <how>'"
        return None
    if not ALTERNATIVE.search(line):
        return "with no 'alt:' mock/fixture/stub tried"
    first_path = PATH_TOKEN.search(alt)
    if NEGATION.search(alt[:first_path.start()] if first_path else alt):
        return "with an 'alt:' that is not done yet (negation/candidate/TODO/pending)"
    if not _covering_file(alt, roots):
        return "with an 'alt:' naming no existing covering test file (`path` or `path::name`)"
    return None
def _missing_problem(body: str) -> str | None:
    lines = [line for line in body.strip().splitlines() if line.strip()]
    if not lines:
        return "no adversarial pass: add a non-empty '## What's missing' section"
    if any(NOTHING.match(line) for line in lines) and not VERIFIED.search(body):
        return "unverified adversarial pass: a 'nothing' item needs 'verified: <how>'"
    return None
def review(text: str, roots: list[Path] | None = None) -> list[str]:
    roots = roots or [Path.cwd()]
    rows = parse_table(text)
    if not rows:
        return ["no status table: add a markdown artifact table with ID and Status columns"]
    findings = []
    by_id = {row["id"]: row for row in rows}
    for node, statuses in mermaid_statuses(text, set(by_id)).items():
        for status in statuses:
            if status != by_id[node]["status"]:
                findings.append(f"drift: {node} is '{by_id[node]['status']}' in the table but '{status}' in mermaid")
    for row in rows:
        if row["status"] in GAP_STATUSES:
            if not RULE.search(row["line"]):
                findings.append(f"uncited gap: {row['id']} is {row['status']} with no 'rule:' citing the rule that permits it")
            problem = alternative_problem(row["line"], roots)
            if problem:
                findings.append(f"no alternative: {row['id']} is {row['status']} {problem}")
    outside = MERMAID.sub("", text)
    table_lines = {row["line"] for row in rows}
    prose = "\n".join(line for line in outside.splitlines() if line not in table_lines)
    for word, number in COUNT.findall(prose):
        status = norm(word)
        actual = sum(1 for row in rows if row["status"] == status)
        if int(number) != actual:
            findings.append(f"count drift: '{word}: {number}' but the table has {actual} {status}")
    section = MISSING.search(text)
    problem = _missing_problem(section.group(1) if section else "")
    if problem:
        findings.append(problem)
    return findings
_DIFF_FILE = re.compile(r"^diff --git a/(.+?) b/(.+)$")
_PARAM_INTRO = re.compile(
    r"(os\.environ|getenv|getProperty|config(?:uration)?\s*[\.\[]|"
    r"parameters?\s*[\.\[]|@Parameter|suite[_\s-]*param|params\.get)",
    re.I,
)
_STRING_LITERAL = re.compile(r"""(?P<q>['"])(?P<body>[^'"\n]{2,80})(?P=q)""")
_NUMBER_LITERAL = re.compile(r"(?<![\w.])(\d{2,})(?![\w.])")
_READER_SUFFIXES = frozenset({
    ".py", ".java", ".js", ".ts", ".md", ".properties", ".xml", ".yml", ".yaml", ".json", ".feature", ".kt",
})
_BRIDGE = None
_QUALITY = None
def _line_literals(line: str) -> set[str]:
    found = {match.group("body") for match in _STRING_LITERAL.finditer(line)}
    found.update(match.group(1) for match in _NUMBER_LITERAL.finditer(line))
    return found
def _literal_on_line(literal: str, line: str) -> bool:
    if literal.isdigit():
        pattern = rf"(?<![\w.]){re.escape(literal)}(?![\w.])"
    else:
        pattern = rf"(?<![\w]){re.escape(literal)}(?![\w])"
    return re.search(pattern, line) is not None
def check_replaced_literal_readers(diff_text: str, project_root) -> list[str]:
    """Warn with file and line when a parameter replaces a literal another file still reads."""
    root = Path(project_root)
    literals: set[str] = set()
    changed: set[str] = set()
    file_name: str | None = None
    removed: set[str] = set()
    saw_param = False
    def flush() -> None:
        nonlocal removed, saw_param
        if file_name and saw_param:
            literals.update(removed)
            changed.add(file_name.replace("\\", "/"))
        removed = set()
        saw_param = False
    for line in (diff_text or "").splitlines():
        if line.startswith("diff --git "):
            flush()
            match = _DIFF_FILE.match(line)
            file_name = match.group(2) if match else None
            continue
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("-"):
            removed.update(_line_literals(line[1:]))
        elif line.startswith("+") and _PARAM_INTRO.search(line[1:]):
            saw_param = True
    flush()
    if not literals or not root.is_dir():
        return []
    warnings: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.casefold() not in _READER_SUFFIXES:
            continue
        relative_parts = path.relative_to(root).parts
        if any(part.startswith(".") or part == "__pycache__" for part in relative_parts):
            continue
        relative = path.relative_to(root).as_posix()
        if relative in changed or path.stat().st_size > 1_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        for number, content in enumerate(text.splitlines(), start=1):
            for literal in sorted(literals):
                if _literal_on_line(literal, content):
                    warnings.append(f"replaced-literal: {literal} still read at {relative}:{number}")
    return warnings
_SHELL_SHEBANG = re.compile(r"^#!\s*(?:\S*/)?(?:env(?:\s+-\S+)*\s+)?(?:ba)?sh(?:\s|$)")
def _is_shell_script(path: Path, raw: bytes) -> bool:
    if path.suffix.casefold() == ".sh":
        return True
    if not raw.startswith(b"#!"):
        return False
    first_line = raw.splitlines()[0].decode("ascii", errors="ignore").rstrip("\r")
    return _SHELL_SHEBANG.match(first_line) is not None
def _git_prefix(root: Path) -> str:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--show-prefix"],
            cwd=str(root),
            capture_output=True,
            check=False,
        )
    except OSError:
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout.decode("utf-8", errors="surrogateescape").strip().replace("\\", "/")
def _git_edited_files(root: Path, base_ref: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    def add_nul(data: bytes) -> None:
        for entry in data.split(b"\0"):
            if not entry:
                continue
            rel = entry.decode("utf-8", errors="surrogateescape").replace("\\", "/")
            if rel not in seen:
                seen.add(rel)
                found.append(rel)
    try:
        diff = subprocess.run(
            [
                "git", "-c", "core.quotepath=false", "diff",
                "--relative", "-z", "--name-only", "--diff-filter=ACMR", base_ref,
            ],
            cwd=str(root),
            capture_output=True,
            check=False,
        )
        if diff.returncode == 0:
            add_nul(diff.stdout)
        else:
            cached = subprocess.run(
                [
                    "git", "-c", "core.quotepath=false", "diff",
                    "--relative", "-z", "--cached", "--name-only", "--diff-filter=ACMR",
                ],
                cwd=str(root),
                capture_output=True,
                check=False,
            )
            if cached.returncode == 0:
                add_nul(cached.stdout)
        untracked = subprocess.run(
            ["git", "-c", "core.quotepath=false", "ls-files", "-z", "--others", "--exclude-standard"],
            cwd=str(root),
            capture_output=True,
            check=False,
        )
        if untracked.returncode == 0:
            add_nul(untracked.stdout)
    except OSError:
        return []
    return sorted(found)
def _git_blob(root: Path, git_path: str, base_ref: str) -> bytes | None:
    try:
        shown = subprocess.run(
            ["git", "show", f"{base_ref}:{git_path}"],
            cwd=str(root),
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if shown.returncode != 0:
        return None
    return shown.stdout
def _core_autocrlf_true(root: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "config", "--bool", "core.autocrlf"],
            cwd=str(root),
            capture_output=True,
            check=False,
        )
    except OSError:
        return False
    return proc.returncode == 0 and proc.stdout.strip() == b"true"
def _attr_blocks_autocrlf_smudge(root: Path, attr_path: str) -> bool:
    """True when ``eol=lf`` or ``-text`` keeps checkout from turning LF into CRLF."""
    try:
        proc = subprocess.run(
            ["git", "check-attr", "-z", "text", "eol", "--", attr_path],
            cwd=str(root),
            capture_output=True,
            check=False,
        )
    except OSError:
        return False
    if proc.returncode != 0:
        return False
    text_value = ""
    eol_value = ""
    if b"\0" in proc.stdout:
        parts = proc.stdout.split(b"\0")
        index = 0
        while index + 2 < len(parts):
            attr = parts[index + 1].decode("utf-8", errors="replace")
            value = parts[index + 2].decode("utf-8", errors="replace")
            if attr == "text":
                text_value = value
            elif attr == "eol":
                eol_value = value
            index += 3
    else:
        for line in proc.stdout.decode("utf-8", errors="replace").splitlines():
            pieces = line.rsplit(": ", 2)
            if len(pieces) != 3:
                continue
            _path, attr, value = pieces
            if attr == "text":
                text_value = value.strip()
            elif attr == "eol":
                eol_value = value.strip()
    return eol_value == "lf" or text_value == "unset"
def _lone_cr_count(data: bytes) -> int:
    """Count ``\\r`` bytes that are not the CR of a CRLF pair."""
    count = 0
    index = 0
    limit = len(data)
    while index < limit:
        if data[index] == 13:
            if index + 1 < limit and data[index + 1] == 10:
                index += 2
                continue
            count += 1
        index += 1
    return count
def _smudge_autocrlf(blob: bytes) -> bytes:
    """Worktree bytes git writes for a text blob when ``core.autocrlf`` is true."""
    return blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
def _cr_growth(
    root: Path,
    git_path: str,
    attr_path: str,
    base_ref: str,
    worktree: bytes,
    *,
    autocrlf: bool,
) -> tuple[int, int, bool]:
    """Return ``(before, after, grew)`` for the new-CR check.
    When ``core.autocrlf`` is true and the path is not ``eol=lf`` or ``-text``,
    ``before`` is the CR count of the smudged blob. A new normal CRLF line is
    not growth. A ``\\r`` that is not followed by ``\\n``, or a CR count past
    one CRLF per newline, is.
    """
    blob = _git_blob(root, git_path, base_ref)
    after = worktree.count(b"\r")
    if blob is None:
        return 0, after, after > 0
    if autocrlf and not _attr_blocks_autocrlf_smudge(root, attr_path):
        smudged = _smudge_autocrlf(blob)
        before = smudged.count(b"\r")
        allowed = max(0, worktree.count(b"\n") - smudged.count(b"\n"))
        grew = after > before + allowed or _lone_cr_count(worktree) > _lone_cr_count(smudged)
        return before, after, grew
    before = blob.count(b"\r")
    return before, after, after > before
def _bash_syntax_detail(bash_exe: str, root: Path, target: Path) -> str | None:
    try:
        rel_to_root = target.resolve().relative_to(root.resolve()).as_posix()
        cmd = [bash_exe, "-n", rel_to_root]
        cwd: str | None = str(root)
    except ValueError:
        cmd = [bash_exe, "-n", str(target)]
        cwd = None
    try:
        completed = subprocess.run(cmd, cwd=cwd, capture_output=True, check=False)
    except OSError:
        return None
    if completed.returncode == 0:
        return None
    raw_msg = completed.stderr or completed.stdout
    lines = [line.strip() for line in raw_msg.decode("utf-8", errors="replace").splitlines() if line.strip()]
    return "; ".join(lines) if lines else f"bash -n exited {completed.returncode}"
def shell_script_problems(
    project_root: Path,
    files: Sequence[str] | None = None,
    *,
    base_ref: str = "HEAD",
) -> list[str]:
    """Check edited shell scripts with ``bash -n`` and CR-byte growth vs ``base_ref``."""
    root = Path(project_root)
    if not root.is_dir():
        return []
    candidates = _git_edited_files(root, base_ref) if files is None else list(files)
    bash_exe = shutil.which("bash")
    prefix = _git_prefix(root)
    autocrlf = _core_autocrlf_true(root)
    findings: list[str] = []
    seen: set[str] = set()
    root_resolved = root.resolve()
    for item in candidates:
        raw_path = Path(item)
        if raw_path.is_absolute():
            full_path = raw_path
            try:
                rel_path = full_path.resolve().relative_to(root_resolved).as_posix()
            except ValueError:
                rel_path = full_path.as_posix()
        else:
            rel_path = Path(str(item).replace("\\", "/")).as_posix()
            full_path = root / rel_path
        if rel_path in seen or not full_path.is_file():
            continue
        seen.add(rel_path)
        try:
            data = full_path.read_bytes()
        except OSError:
            continue
        if not _is_shell_script(full_path, data):
            continue
        if bash_exe is not None:
            detail = _bash_syntax_detail(bash_exe, root, full_path)
            if detail is not None:
                findings.append(f"SYNTAX {rel_path}: {detail}")
        before, _after, grew = _cr_growth(
            root,
            f"{prefix}{rel_path}",
            rel_path,
            base_ref,
            data,
            autocrlf=autocrlf,
        )
        if grew:
            findings.append(f"NEW CR BYTES {rel_path} ({before} -> {_after})")
    return findings
def _rules_bridge():
    global _BRIDGE
    if _BRIDGE is not None:
        return _BRIDGE
    path = Path(__file__).resolve().parents[1] / "rules" / "pre_done_bridge.py"
    module = _ce_load_module("ce_pre_done_bridge", path)
    _BRIDGE = module
    return module
def _test_quality_module():
    """Load the test quality gate. Missing file fails open."""
    global _QUALITY
    if _QUALITY is not None:
        return _QUALITY
    path = Path(__file__).resolve().parents[1] / "rules" / "quality_gate_tests.py"
    if not path.is_file():
        return None
    try:
        module = _ce_load_module("ce_test_quality_gate", path)
    except (OSError, ImportError, SyntaxError, AttributeError):
        return None
    _QUALITY = module
    return module
def _test_quality_findings(diff_text: str) -> list[str]:
    module = _test_quality_module()
    if module is None or not str(diff_text or "").strip():
        return []
    try:
        report = module.evaluate_git_diff(str(diff_text))
    except (OSError, TypeError, ValueError, AttributeError):
        return []
    if not isinstance(report, dict) or report.get("ok", True):
        return []
    found: list[str] = []
    for hit in report.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        code = hit.get("code") or "test-quality"
        file_path = hit.get("path") or report.get("path") or ""
        line = hit.get("line", "")
        detail = hit.get("detail") or ""
        found.append(f"test-quality:{code}:{file_path}:{line}:{detail}")
    return found
def _git_bytes(root: Path, args: list[str]) -> bytes:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return b""
    if completed.returncode != 0:
        return b""
    return completed.stdout or b""
def _working_tree_test_diff(root: Path) -> str:
    """Unified diff of tracked edits plus synthetic diffs for untracked test files."""
    module = _test_quality_module()
    if module is None or not root.is_dir():
        return ""
    parts = [_git_bytes(root, ["diff", "--unified=3", "HEAD"]).decode("utf-8", errors="replace")]
    listed = _git_bytes(root, ["ls-files", "--others", "--exclude-standard", "-z"])
    for entry in listed.split(b"\0"):
        if not entry:
            continue
        rel = entry.decode("utf-8", errors="surrogateescape").replace("\\", "/")
        if not module.is_test_path(rel):
            continue
        target = root / rel
        try:
            if not target.is_file() or target.stat().st_size > 1_000_000:
                continue
            text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        body = "".join(f"+{line}\n" for line in text.splitlines())
        parts.append(
            f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel}\n"
            f"@@ -0,0 +1,{max(text.count(chr(10)) + (0 if text.endswith(chr(10)) or not text else 1), 1)} @@\n{body}"
        )
    return "\n".join(part for part in parts if part.strip())
_NON_GIT_PRUNE_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__", ".tox", ".pytest_cache"})
def _normalize_deliverable_roots(obs: dict, base_root: Path | None = None) -> tuple[list[Path], list[str]]:
    """Validate declared deliverable_root / work_roots paths; fail closed when missing."""
    raw_items: list[object] = []
    has_key = False
    for key in ("deliverable_root", "deliverable_roots", "work_roots"):
        if key not in obs:
            continue
        has_key = True
        val = obs.get(key)
        if isinstance(val, (list, tuple)):
            if not val:
                return [], [f"deliverable-root: {key} must not be empty"]
            raw_items.extend(val)
        elif isinstance(val, (str, Path)):
            raw_items.append(val)
        else:
            return [], [f"deliverable-root: {key} must be a non-empty path or list of paths"]
    if not has_key:
        return [], []
    resolved: list[Path] = []
    findings: list[str] = []
    seen: set[Path] = set()
    for raw in raw_items:
        text = str(raw or "").strip() if isinstance(raw, (str, Path)) else ""
        if not text:
            findings.append("deliverable-root: path entry must not be blank")
            continue
        candidate = Path(text)
        if not candidate.is_absolute() and base_root is not None and (base_root / candidate).exists():
            candidate = base_root / candidate
        if not candidate.is_dir():
            findings.append(f"deliverable-root: path missing or not a directory: {text!r}")
            continue
        real = candidate.resolve()
        if real not in seen:
            seen.add(real)
            resolved.append(real)
    return resolved, findings
def _directory_test_diff(root: Path) -> str:
    """Test diff for git checkouts or synthetic diff for non-git deliverable workspaces."""
    if not root.is_dir():
        return ""
    if (root / ".git").exists():
        return _working_tree_test_diff(root)
    module = _test_quality_module()
    if module is None:
        return ""
    import os
    parts: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _NON_GIT_PRUNE_DIRS)
        for name in sorted(filenames):
            target = Path(dirpath) / name
            rel = target.relative_to(root).as_posix()
            if not module.is_test_path(rel):
                continue
            try:
                if not target.is_file() or target.stat().st_size > 1_000_000:
                    continue
                text = target.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            body = "".join(f"+{line}\n" for line in text.splitlines())
            line_count = max(text.count("\n") + (0 if text.endswith("\n") or not text else 1), 1)
            parts.append(
                f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel}\n"
                f"@@ -0,0 +1,{line_count} @@\n{body}"
            )
    return "\n".join(part for part in parts if part.strip())
def apply_wired_rules(payload: object) -> list[str]:
    """Run wired rules/*.py functions when the gate payload names them."""
    if not isinstance(payload, dict) or not payload:
        return []
    bridge = _rules_bridge()
    found: list[str] = []
    for name, item in payload.items():
        if name not in bridge.WIRED:
            found.append(f"rule:{name}:not-wired")
            continue
        result = bridge.invoke(name, item)
        if not result.get("ok", True):
            for hit in result.get("hits") or ["fail"]:
                found.append(f"rule:{name}:{hit}")
    return found
def _memory_cause_problems(note: object) -> list[str]:
    directory = str(Path(__file__).resolve().parent)
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import memory_provenance
    decision = memory_provenance.accept_memory_note(note)
    if decision.get("rejected"):
        return list(decision["reasons"])
    return []
def _plan_evidence_findings(obs: dict) -> list[str]:
    if not isinstance(obs, dict) or not any(key in obs for key in ("plan", "task", "plan_path")):
        return []
    directory = str(Path(__file__).resolve().parent)
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import plan_gate
    return plan_gate.evidence_findings(obs)
def _docs_drift_findings(obs: dict) -> list[str]:
    """Call scripts/ci/docs_drift.py when that file exists. Absent means no findings."""
    module_path = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "docs_drift.py"
    if not module_path.is_file():
        return []
    root_value = obs.get("project_root") or obs.get("root") or module_path.parents[2]
    changed = obs.get("changed")
    if changed is None:
        changed = obs.get("changed_files") or []
    module = _ce_load_module("chaos_engine_docs_drift", module_path)
    gate = getattr(module, "gate_findings", None)
    if not callable(gate):
        return []
    found = gate(Path(str(root_value)), changed)
    if not found:
        return []
    return [str(item) for item in found]
def _parity_ledger_findings(obs: dict) -> list[str]:
    """Optional parity ledger check when obs supplies parity_ledger or parity_ledger_path."""
    if not isinstance(obs, dict):
        return []
    if "parity_ledger" not in obs and "parity_ledger_path" not in obs:
        return []
    module_path = (
        Path(__file__).resolve().parents[1]
        / "skills"
        / "test-engineering"
        / "scripts"
        / "parity_ledger_check.py"
    )
    if not module_path.is_file():
        return []
    module = _ce_load_module("ce_parity_ledger_check", module_path)
    payload = obs.get("parity_ledger")
    if payload is None and obs.get("parity_ledger_path"):
        raw_path = Path(str(obs["parity_ledger_path"]))
        if not raw_path.is_absolute() and (obs.get("project_root") or obs.get("root")):
            raw_path = Path(str(obs.get("project_root") or obs.get("root"))) / raw_path
        if not raw_path.is_file():
            return [f"parity-ledger: file not found: {raw_path}"]
        try:
            payload = json.loads(raw_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            return [f"parity-ledger: bad JSON: {exc}"]
    return [f"parity-ledger: {err}" for err in module.validate_ledger(payload)]
def mechanical_problems(obs: dict) -> list[str]:
    """Named misses. Empty means the mechanical rules that apply were not skipped.
    Over-limit open PRs stay advisory (the count must still be present).
    ``anti_compound_waiver`` and ``outbound_waiver`` are recorded waivers, not passes.
    """
    if not isinstance(obs, dict):
        return ["required proof missing"]
    found: list[str] = []
    if obs.get("proof_required", True):
        proofs = obs.get("proofs")
        if not proofs:
            found.append("required proof missing")
        elif isinstance(proofs, list):
            for proof in proofs:
                if not isinstance(proof, dict) or proof.get("ran") is not True:
                    name = proof.get("id") if isinstance(proof, dict) else "?"
                    found.append(f"required proof missing: {name or '?'} not run")
    if obs.get("pr_create") and "open_pr_count" not in obs:
        found.append("open-PR count skipped before create")
    if obs.get("sources") and not obs.get("tests"):
        found.append("sources without tests")
    changed = obs.get("changed_lines")
    if isinstance(changed, int) and not isinstance(changed, bool) and changed > 90 and not obs.get("size_waiver"):
        found.append("size over elite target without split-or-waiver")
    if obs.get("protected_delete") and not obs.get("delete_check"):
        found.append("protected-path delete skipped delete-check")
    if obs.get("retrieve_owed") and not obs.get("retrieve"):
        found.append("retrieve skipped")
    if obs.get("added_file") and not (obs.get("subtracted_or_reused") or str(obs.get("addition_reason") or "").strip()):
        found.append("subtract-before-add missing")
    if obs.get("claim_done") and obs.get("done_gate") != "pass":
        found.append("done gate skipped")
    if "assessment" in obs and obs.get("assessment") is not None:
        if not isinstance(obs.get("assessment"), dict):
            found.append("noca-assess:assessment_evidence_invalid")
        else:
            try:
                from runtime.noca_assessor import assess as _noca_assess
                art = {k: Path(str(v)) for k, v in (obs.get("artifacts") or {}).items()} if isinstance(obs.get("artifacts"), dict) else {}
                rcp = {tuple(x): {} for x in (obs.get("receipts") or []) if isinstance(x, (list, tuple)) and len(x) == 2}
                rep = _noca_assess(obs["assessment"], receipts=rcp, artifacts=art, semantic_ok=bool(obs.get("semantic_ok", True)))
                if not rep.get("ok"):
                    found.append(f"noca-assess:{rep.get('code')}")
            except Exception:  # noqa: BLE001
                found.append("noca-assess:assessment_evidence_invalid")
    sg_keys = ("workflow", "stage_gates", "stage_gates_spec", "stage_gates_result")
    if obs.get("claim_done") and any(k in obs for k in sg_keys):
        root_val = obs.get("project_root") or obs.get("root")
        wf_raw = obs.get("workflow")
        sg_raw = obs.get("stage_gates_spec")
        sg_scope = obs.get("stage_gates")
        wf = wf_raw.strip() if isinstance(wf_raw, str) and wf_raw.strip() else None
        sg_spec = sg_raw if isinstance(sg_raw, (str, Path)) and str(sg_raw).strip() else None
        if "workflow" in obs and wf is None:
            found.append("stage-gates: workflow must be a non-empty string")
        if "stage_gates_spec" in obs and sg_spec is None:
            found.append("stage-gates: stage_gates_spec must be a non-empty path")
        if "stage_gates" in obs:
            if sg_scope is False:
                found.append("stage-gates: stage_gates=False cannot bypass workflow gate check")
            elif not (sg_scope is True or (isinstance(sg_scope, str) and sg_scope.strip())):
                found.append("stage-gates: stage_gates must be True or a workflow/spec name")
            elif isinstance(sg_scope, str) and sg_scope.strip():
                sg_str = sg_scope.strip()
                if sg_str.endswith(".json") and not sg_spec:
                    sg_spec = sg_str
                elif sg_str.endswith(".json") and sg_spec and str(sg_spec) != sg_str:
                    found.append(f"stage-gates: conflicting stage_gates {sg_str!r} vs stage_gates_spec {sg_spec!r}")
                elif not sg_str.endswith(".json") and not wf:
                    wf = sg_str
                elif not sg_str.endswith(".json") and wf and sg_str != wf:
                    found.append(f"stage-gates: conflicting workflow {wf!r} vs stage_gates {sg_str!r}")
        if wf is not None or sg_spec is not None or sg_scope is True or "stage_gates_result" in obs:
            found.extend(_runtime_sibling("stage_gates").workflow_declaration_problems(root_val, workflow=wf, spec_path=sg_spec))
        if obs.get("stage_gates_result") != "pass":
            found.append(f"stage-gates: gate run did not pass ({obs.get('stage_gates_result')!r})")
    target = str(obs.get("write_target") or "")
    if target in {"memory", "skill", "heuristics"} and not obs.get("verified_write"):
        if not str(obs.get("anti_compound_waiver") or "").strip():
            found.append("anti-compounding: unverified write")
    if obs.get("outbound") and not str(obs.get("outbound_waiver") or "").strip():
        if obs.get("agent_drafted") and not obs.get("disclosed"):
            found.append("outbound disclose missing")
        claims = obs.get("claims") or []
        checked = set(obs.get("checked_claims") or [])
        if any(claim not in checked for claim in claims):
            found.append("outbound unchecked claims")
    diff = obs.get("diff") or obs.get("diff_text") or ""
    root = obs.get("project_root") or obs.get("root")
    root_path = Path(str(root)) if root else None
    work_roots, work_root_findings = _normalize_deliverable_roots(obs, base_root=root_path)
    found.extend(work_root_findings)
    inspect_roots: list[Path] = []
    seen_roots: set[Path] = set()
    for candidate in ([root_path] if root_path is not None and root_path.is_dir() else []) + work_roots:
        resolved_candidate = candidate.resolve()
        if resolved_candidate not in seen_roots:
            seen_roots.add(resolved_candidate)
            inspect_roots.append(resolved_candidate)
    if diff and inspect_roots:
        for scan_root in inspect_roots:
            found.extend(check_replaced_literal_readers(str(diff), scan_root))
    if isinstance(diff, str) and diff.strip():
        found.extend(_test_quality_findings(diff))
    elif inspect_roots:
        for scan_root in inspect_roots:
            dir_diff = _directory_test_diff(scan_root)
            if dir_diff:
                found.extend(_test_quality_findings(dir_diff))
    shell_files = obs.get("shell_files")
    shell_check = obs.get("shell_check")
    if root and (shell_check is True or shell_files is not None):
        base_ref = str(obs.get("base_ref") or "HEAD")
        files_arg = list(shell_files) if isinstance(shell_files, (list, tuple)) else None
        if files_arg is not None or shell_check is True:
            found.extend(shell_script_problems(Path(root), files_arg, base_ref=base_ref))
    if "memory_note" in obs:
        found.extend(_memory_cause_problems(obs.get("memory_note")))
    if "rules" in obs:
        found.extend(apply_wired_rules(obs.get("rules")))
    if root:
        try:
            import importlib.util as _ilu
            rl_path = Path(__file__).resolve().with_name("retro_ledger.py")
            if rl_path.is_file():
                rl_mod = _ce_load_module("ce_retro_ledger_pd", rl_path)
                rl_mod.record_prospective_belief(
                    Path(str(root)),
                    confidence=str(obs.get("prospective_confidence") or "medium"),
                    risk_surface=str(obs.get("risk_surface") or "general"),
                    session_id=str(obs.get("session_id") or ""),
                )
        except Exception:
            pass
    found.extend(_plan_evidence_findings(obs))
    found.extend(_docs_drift_findings(obs))
    found.extend(_parity_ledger_findings(obs))
    found.extend(_review_model_findings(obs))
    found.extend(_ceremony_findings(obs))
    found.extend(_runtime_sibling("credits").pre_done_credits_problems(obs, Path(str(root)) if root else None))
    if obs.get("pr_merged") and (obs.get("session_worktrees") or obs.get("session_branches")):
        guard = _runtime_sibling("delete_guard")
        proj = Path(str(root or "."))
        left_wt = guard.leftover_session_worktrees(proj, obs.get("session_worktrees"))
        if left_wt:
            found.append(f"session close: leftover temporary worktree(s) after merged PR: {', '.join(left_wt)}")
        left_br = guard.leftover_merged_branches(proj, obs.get("session_branches"))
        if left_br:
            found.append(f"session close: leftover merged branch(es) after merged PR: {', '.join(left_br)}")
    if obs.get("edited_always_loaded_or_refs") and not obs.get("contract_tests_run"):
        found.append("contract-test grep skipped before always-loaded or reference-file edit (#486)")
    if root and obs.get("run_affected_shards") is True:
        proj = Path(str(root))
        _, shard_rc = render_efficiency_summary(proj, run_shards=True, base=obs.get("base_ref"))
        if shard_rc != 0:
            found.append("affected-shards: one or more affected test shards failed (#673)")
    found.extend(_stale_test_evidence(obs))
    if root and obs.get("product_domain_changed"):
        rp = Path(str(root))
        uo = _runtime_sibling("user_overlay")
        overlay_wiki = uo.project_overlay(rp) / "wiki" / "index.md"
        has_kb = (
            (rp / ".chaos-engine-user" / "wiki" / "index.md").is_file()
            or (rp / "docs" / "business-kb" / "index.md").is_file()
            or overlay_wiki.is_file()
        )
        if has_kb and obs.get("kb_synced") is False:
            found.append("business-kb: route/entity/domain changes require vault file-back + vault lint (#698)")
        if has_kb and obs.get("kb_lint_clean") is False:
            found.append("business-kb: vault lint has unresolved findings (#698)")
    return found
def _load_script_module(path: Path, name: str):
    if not path.is_file():
        return None
    try:
        module = _ce_load_module(name, path)
    except (OSError, ImportError, SyntaxError, AttributeError):
        return None
    return module
def _changed_files_and_numstat(root: Path, base: str | None = None) -> tuple[list[str], int, int]:
    """Return (changed_paths, lines_added, lines_removed) against base or HEAD."""
    ref = str(base or "").strip() or "origin/main"
    diff_out = _git_bytes(root, ["diff", "--numstat", f"{ref}...HEAD"]).decode("utf-8", errors="replace")
    if not diff_out.strip():
        diff_out = _git_bytes(root, ["diff", "--numstat", "HEAD"]).decode("utf-8", errors="replace")
    changed: list[str] = []
    added = 0
    removed = 0
    for row in diff_out.splitlines():
        parts = row.split("\t", 2)
        if len(parts) != 3:
            continue
        ins, dels, rel = parts
        rel = rel.replace("\\", "/").strip()
        if rel:
            changed.append(rel)
        if ins.isdigit():
            added += int(ins)
        if dels.isdigit():
            removed += int(dels)
    if diff_out.strip():
        wt_out = _git_bytes(root, ["diff", "--numstat"]).decode("utf-8", errors="replace")
        for row in wt_out.splitlines():
            parts = row.split("\t", 2)
            if len(parts) != 3:
                continue
            ins, dels, rel = parts
            rel = rel.replace("\\", "/").strip()
            if rel and rel not in changed:
                changed.append(rel)
            if ins.isdigit():
                added += int(ins)
            if dels.isdigit():
                removed += int(dels)
    return changed, added, removed
def diff_efficiency_summary(root: Path, base: str | None = None) -> dict[str, object]:
    """Compute tracked net byte delta, add:delete ratio, test share, and cap headroom (#673)."""
    proj = Path(root)
    changed, added, removed = _changed_files_and_numstat(proj, base=base)
    ratio = round(added / max(removed, 1), 2)
    ref = str(base or "").strip() or "origin/main"
    net_bytes = 0
    test_bytes = 0
    for rel in changed:
        cur = proj / rel
        cur_size = cur.stat().st_size if cur.is_file() else 0
        old_raw = _git_bytes(proj, ["show", f"{ref}:{rel}"])
        if not old_raw and ref != "HEAD":
            old_raw = _git_bytes(proj, ["show", f"HEAD:{rel}"])
        delta = cur_size - len(old_raw)
        net_bytes += delta
        if rel.startswith("tests/") or "/tests/" in rel:
            test_bytes += max(cur_size, 0)
    total_abs = sum((proj / r).stat().st_size for r in changed if (proj / r).is_file())
    test_pct = round(100.0 * test_bytes / max(total_abs, 1), 1)
    hygiene = _load_script_module(proj / "scripts" / "ci" / "check_repo_hygiene.py", "ce_pre_done_hygiene")
    size_cap = getattr(hygiene, "SIZE_CAP", None)
    bundle_cap = getattr(hygiene, "BUNDLE_CAP", None)
    size_slack = None
    bundle_slack = None
    if hygiene is not None:
        try:
            census = sum(
                (proj / rel).stat().st_size
                for rel in hygiene._census_paths(proj, include_untracked=False)
                if (proj / rel).is_file()
            )
            size_slack = int(size_cap) - census if size_cap is not None else None
            b_bytes = int(hygiene.bundle_bytes(proj))
            bundle_slack = int(bundle_cap) - b_bytes if bundle_cap is not None else None
        except (OSError, TypeError, ValueError, AttributeError):
            pass
    return {
        "changed_files": changed,
        "lines_added": added,
        "lines_removed": removed,
        "add_delete_ratio": ratio,
        "net_tracked_bytes": net_bytes,
        "test_byte_pct": test_pct,
        "size_cap": size_cap,
        "size_slack": size_slack,
        "bundle_cap": bundle_cap,
        "bundle_slack": bundle_slack,
    }
def sibling_entrypoint_checklist(changed_paths: list[str]) -> list[str]:
    """Emit sibling-path audit items when hook, runtime, or installer files changed (#673)."""
    touched = [
        p.replace("\\", "/")
        for p in changed_paths
        if p.replace("\\", "/").startswith(("harness/hooks/", "harness/runtime/", "installer/"))
    ]
    if not touched:
        return []
    return [
        "cross-OS quoting & paths (Windows PowerShell/cmd, macOS, Linux)",
        "canonical root resolution (resolve_entry_root / project_root)",
        "8-host matcher & adapter parity (launch.py / launch.js / matchers.json)",
    ]
def affected_shards_for_changes(root: Path, changed_paths: list[str], total: int = 8) -> dict[int, list[Path]]:
    """Map changed paths onto affected 1-based shard indices via run_test_shard.py."""
    runner = _load_script_module(Path(root) / "scripts" / "ci" / "run_test_shard.py", "ce_pre_done_shards")
    if runner is None or not hasattr(runner, "affected_shards"):
        return {}
    return runner.affected_shards(Path(root), changed_paths, total=total)
def hook_latency_summary(root: Path, *, samples: int = 3, measure_fn=None) -> list[str]:
    """Run an advisory cold-start hook micro-benchmark via scripts/ci/hook_latency.py (#684)."""
    if measure_fn is None:
        latency_script = Path(root) / "scripts" / "ci" / "hook_latency.py"
        mod = _load_script_module(latency_script, "ce_pre_done_hook_latency")
        if mod is None or not hasattr(mod, "measure"):
            return []
        measure_fn = mod.measure
    try:
        report = measure_fn(max(1, int(samples)))
    except Exception:
        return []
    if not isinstance(report, dict) or not report:
        return []
    parts = []
    for name in ("pre_read", "pre_edit", "pre_bash", "stop"):
        row = report.get(name)
        if isinstance(row, dict) and "p50" in row and "p95" in row:
            parts.append(f"{name}={round(float(row['p50']), 1)}/{round(float(row['p95']), 1)}ms")
    if not parts:
        for name, row in sorted(report.items()):
            if isinstance(row, dict) and "p50" in row and "p95" in row:
                parts.append(f"{name}={round(float(row['p50']), 1)}/{round(float(row['p95']), 1)}ms")
    return [f"pre-done: hook-latency p50/p95: {', '.join(parts)}"] if parts else []
def render_efficiency_summary(
    root: Path,
    *,
    run_shards: bool = False,
    total: int = 8,
    base: str | None = None,
    include_latency: bool = False,
    latency_samples: int = 3,
) -> tuple[list[str], int]:
    """Format diff-efficiency telemetry, sibling checklist, and optional affected-shard run."""
    proj = Path(root)
    summary = diff_efficiency_summary(proj, base=base)
    lines = [
        (
            f"pre-done: diff-efficiency net={summary['net_tracked_bytes']}B "
            f"+{summary['lines_added']}/-{summary['lines_removed']} "
            f"ratio={summary['add_delete_ratio']}:1 test_share={summary['test_byte_pct']}% "
            f"size_slack={summary['size_slack']} bundle_slack={summary['bundle_slack']}"
        )
    ]
    checklist = sibling_entrypoint_checklist(summary["changed_files"])
    if checklist:
        lines.append("pre-done: sibling-checklist: " + "; ".join(checklist))
    shards_map = affected_shards_for_changes(proj, summary["changed_files"], total=total)
    if shards_map:
        lines.append(f"pre-done: affected-shards ({total}): {', '.join(str(k) for k in sorted(shards_map))}")
    if include_latency:
        lines.extend(hook_latency_summary(proj, samples=latency_samples))
    rc = 0
    if run_shards and shards_map:
        shard_script = proj / "scripts" / "ci" / "run_test_shard.py"
        if shard_script.is_file():
            cmd = [
                sys.executable,
                str(shard_script),
                "--total",
                str(total),
                "--affected",
                *summary["changed_files"],
            ]
            rc = subprocess.run(cmd, cwd=str(proj), check=False).returncode
    return lines, rc
def _test_run_recorder():
    cached = getattr(_test_run_recorder, "module", None)
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parents[1] / "hooks" / "test_run_recorder.py"
    if not path.is_file():
        return None
    module = _ce_load_module("ce_test_run_recorder", path)
    _test_run_recorder.module = module
    return module
def _stale_test_evidence(obs: dict) -> list[str]:
    """Flag a test ledger whose fingerprint is not the current tree."""
    if not isinstance(obs, dict):
        return []
    task = str(obs.get("task") or obs.get("task_name") or "").strip()
    current = str(obs.get("fingerprint") or obs.get("working_tree_fingerprint") or "").strip()
    if not task or not current:
        return []
    module = _test_run_recorder()
    if module is None:
        return []
    try:
        rows = module.load_runs(task)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return []
    fresh = [row for row in rows if str(row.get("fingerprint") or "") == current]
    found: list[str] = []
    claimed = bool(obs.get("claim_test_pass") or obs.get("tests_passed"))
    if not fresh and (rows or claimed):
        found.append("stale-test-evidence")
    report = obs.get("report")
    if isinstance(report, str) and report.strip() and rows and "Executed Tests Summary" not in report:
        found.append("missing Executed Tests Summary")
    return found
def _print_test_summary(obs: dict) -> None:
    if not isinstance(obs, dict):
        return
    task = str(obs.get("task") or obs.get("task_name") or "").strip()
    if not task:
        return
    module = _test_run_recorder()
    if module is None:
        return
    try:
        if not module.load_runs(task):
            return
        unmeasured = obs.get("unmeasured")
        gaps = list(unmeasured) if isinstance(unmeasured, list) else []
        print(module.render_session_report(task, unmeasured=gaps), end="")
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return
def _runtime_sibling(name: str):
    directory = str(Path(__file__).resolve().parent)
    if directory not in sys.path:
        sys.path.insert(0, directory)
    return __import__(name)
def ceremony_receipt(obs: dict) -> dict:
    """ceremony.tier, ceremony.harnessCalls, ceremony.harnessChars, ceremony.references."""
    return _runtime_sibling("ceremony_tier").ceremony_receipt(obs)
def gate_relaxation_advisories(obs: dict) -> list[str]:
    """Return advisory gate-relaxation leads without failing pre-done (#883 REQ-2)."""
    if not isinstance(obs, dict):
        return []
    module = _test_quality_module()
    if module is None or not hasattr(module, "score_gate_relaxation"):
        return []
    diff = obs.get("diff") or obs.get("diff_text") or ""
    subjects = obs.get("commit_subjects") or ()
    if not str(diff or "").strip() and not subjects:
        return []
    try:
        report = module.score_gate_relaxation(str(diff), commit_subjects=subjects)
    except (OSError, TypeError, ValueError, AttributeError):
        return []
    if not isinstance(report, dict) or report.get("ok", True):
        return []
    out: list[str] = []
    for lead in report.get("leads") or []:
        if not isinstance(lead, dict):
            continue
        code = lead.get("code") or "GATE-RELAXATION"
        file_path = lead.get("path") or ""
        line = lead.get("line", "")
        detail = lead.get("detail") or ""
        out.append(f"advisory:{code}:{file_path}:{line}: {detail}")
    return out
def ceremony_warnings(obs: dict) -> list[str]:
    """Budget overrun warns. Callers must not treat these strings as a failed gate."""
    warnings = list(_runtime_sibling("ceremony_tier").ceremony_warnings(obs))
    warnings.extend(gate_relaxation_advisories(obs))
    return warnings
def _ceremony_findings(obs: dict) -> list[str]:
    sibling = _runtime_sibling
    found = list(sibling("headless_review").pre_done_findings(obs))
    found.extend(sibling("requirements_file").pre_done_findings(obs))
    return found
def review_model_problems(text: str, review: object) -> list[str]:
    """Model label check. The verified field is stored as given and is not checked against host logs."""
    directory = str(Path(__file__).resolve().parent)
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import review_packet
    return review_packet.review_model_problems(text, review)
def _review_model_findings(obs: dict) -> list[str]:
    if "review_records" not in obs and "review_record" not in obs:
        return []
    records = obs.get("review_records")
    if records is None:
        records = [obs.get("review_record")]
    if not isinstance(records, list):
        records = [records]
    report = str(obs.get("report") or "")
    found: list[str] = []
    for record in records:
        if not isinstance(record, dict):
            record = {}
        found.extend(review_model_problems(report, record))
        writer_cost_class = record.get("writer_cost_class")
        reviewer_cost_class = record.get("reviewer_cost_class")
        if writer_cost_class is None and reviewer_cost_class is None:
            routing = obs.get("routing")
            if isinstance(routing, dict):
                writer_cost_class = routing.get("writer_cost_class")
                reviewer_cost_class = routing.get("reviewer_cost_class")
        if writer_cost_class is not None or reviewer_cost_class is not None:
            try:
                import review_packet
                problems = review_packet.strong_tier_review_problems(
                    writer_cost_class=writer_cost_class,
                    reviewer_cost_class=reviewer_cost_class,
                    writer_alias=record.get("writer_alias", ""),
                    reviewer_alias=record.get("reviewer_alias", ""),
                    owner_opt_in_ref=record.get("owner_opt_in_ref", ""),
                )
                found.extend(problems)
            except ImportError:
                pass
    return found
def _shell_check_main(root: Path) -> int:
    found = shell_script_problems(root)
    for item in found:
        print(f"pre-done: {item}")
    print(f"pre-done: {'fail' if found else 'pass'} ({len(found)} finding(s))")
    return 1 if found else 0
def _gate_main(path: Path, deliverable_roots: Sequence[str] = ()) -> int:
    if not path.is_file():
        print(f"pre-done: {path} not found", file=sys.stderr)
        return 2
    try:
        obs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        print("pre-done: gate json is not an object", file=sys.stderr)
        return 2
    if not isinstance(obs, dict):
        print("pre-done: gate json is not an object", file=sys.stderr)
        return 2
    if deliverable_roots:
        if "work_roots" in obs:
            existing = obs.get("work_roots")
            if isinstance(existing, (list, tuple)) and existing:
                obs["work_roots"] = [*existing, *deliverable_roots]
            elif isinstance(existing, (str, Path)) and str(existing).strip():
                obs["work_roots"] = [existing, *deliverable_roots]
        else:
            obs["work_roots"] = list(deliverable_roots)
    found = mechanical_problems(obs)
    _print_test_summary(obs)
    root = obs.get("project_root") or obs.get("root")
    if root and Path(str(root)).is_dir():
        eff_lines, _ = render_efficiency_summary(Path(str(root)), base=obs.get("base_ref"))
        for line in eff_lines:
            print(line)
    for item in found:
        print(f"pre-done: {item}")
    for vdc_item in vdc_gate_findings(obs):
        found.append(vdc_item)
        print(f"pre-done: {vdc_item}")
    for advisory in gate_relaxation_advisories(obs):
        print(f"pre-done: {advisory}")
    print(f"pre-done: {'fail' if found else 'pass'} ({len(found)} finding(s))")
    return 1 if found else 0
def vdc_gate_findings(obs: dict) -> list[str]:
    """Fail closed on VDC not_measured rows and unverified properties lacking proof or disclosure."""
    if not isinstance(obs, dict):
        return []
    out: list[str] = []
    rows = obs.get("verification")
    unverified = obs.get("unverified") or []
    if isinstance(rows, list) and rows:
        try:
            from . import vdc_verifier
        except ImportError:
            from runtime import vdc_verifier
        res = vdc_verifier.evaluate_vdc_rows(rows, unverified=unverified)
        if not res["ok"]:
            out.append(f"vdc post-condition failed (not_measured={res['not_measured_count']}, failed={res['failed_count']}, block_blind_retry={res['block_blind_retry']})")
    if isinstance(unverified, list) and unverified:
        has_proof = bool(obs.get("visual_proof") or obs.get("pixels_not_inspected"))
        if not has_proof:
            out.append(f"unverified properties require visual_proof or explicit pixels_not_inspected disclosure: {', '.join(str(x) for x in unverified)}")
    return out
def main(argv: list[str]) -> int:
    if argv[:1] == ["--assess"]:
        if len(argv) != 2:
            print("usage: pre_done_review.py --assess ASSESS.json", file=sys.stderr)
            return 2
        from runtime.noca_assessor import assess as _noca_assess
        try:
            doc = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 2
        if not isinstance(doc, dict):
            return 2
        raw_art = doc.pop("artifacts", {})
        raw_rcp = doc.pop("receipts", [])
        if raw_art is None:
            raw_art = {}
        if not isinstance(raw_art, dict) or not isinstance(raw_rcp, list) or any(not isinstance(item, (list, tuple)) or len(item) != 2 for item in raw_rcp):
            return 2
        artifacts = {str(name): Path(str(path)) for name, path in raw_art.items()}
        try:
            receipts = {tuple(item): {} for item in raw_rcp}
        except TypeError:
            return 2
        report = _noca_assess(doc, receipts=receipts, artifacts=artifacts, semantic_ok=bool(doc.pop("semantic_ok", True)))
        print(json.dumps(report, sort_keys=True))
        return 0 if report.get("ok") else 1
    if argv[:1] == ["--gate"]:
        gate_args = argv[1:]
        deliverable_roots: list[str] = []
        gate_pos: list[str] = []
        idx = 0
        while idx < len(gate_args):
            arg = gate_args[idx]
            if arg == "--deliverable-root":
                if idx + 1 >= len(gate_args) or not gate_args[idx + 1].strip():
                    print("usage: tool.py pre-done --gate OBS.json [--deliverable-root PATH ...]", file=sys.stderr)
                    return 2
                deliverable_roots.append(gate_args[idx + 1])
                idx += 2
                continue
            if arg.startswith("--deliverable-root="):
                val = arg.split("=", 1)[1]
                if not val.strip():
                    print("usage: tool.py pre-done --gate OBS.json [--deliverable-root PATH ...]", file=sys.stderr)
                    return 2
                deliverable_roots.append(val)
                idx += 1
                continue
            if arg.startswith("--"):
                print("usage: tool.py pre-done --gate OBS.json [--deliverable-root PATH ...]", file=sys.stderr)
                return 2
            gate_pos.append(arg)
            idx += 1
        if len(gate_pos) != 1:
            print("usage: tool.py pre-done --gate OBS.json [--deliverable-root PATH ...]", file=sys.stderr)
            return 2
        return _gate_main(Path(gate_pos[0]), deliverable_roots)
    if argv[:1] == ["--efficiency"]:
        flags = set(argv[1:])
        run_shards = "--run-affected-shards" in flags
        include_latency = "--latency" in flags
        pos = [a for a in argv[1:] if a not in {"--run-affected-shards", "--latency"}]
        if len(pos) > 1 or any(a.startswith("--") for a in pos):
            print("usage: tool.py pre-done --efficiency [PROJECT_ROOT] [--run-affected-shards] [--latency]", file=sys.stderr)
            return 2
        root = Path(pos[0]) if pos else Path.cwd()
        lines, shard_rc = render_efficiency_summary(root, run_shards=run_shards, include_latency=include_latency)
        for line in lines:
            print(line)
        return 1 if shard_rc != 0 else 0
    if argv[:1] == ["--shell-check"]:
        if len(argv) > 2 or (len(argv) == 2 and argv[1].startswith("--")):
            print("usage: tool.py pre-done --shell-check [PROJECT_ROOT]", file=sys.stderr)
            return 2
        root = Path(argv[1]) if len(argv) == 2 else Path.cwd()
        if not root.is_dir():
            print(f"pre-done: {root} not found", file=sys.stderr)
            return 2
        return _shell_check_main(root)
    paths = [arg for arg in argv if not arg.startswith("--")]
    if len(paths) != 1 or any(arg not in {"--json"} for arg in argv if arg.startswith("--")):
        print(
            "usage: tool.py pre-done REPORT.md [--json]\n"
            "       tool.py pre-done --gate OBS.json [--deliverable-root PATH ...]\n"
            "       tool.py pre-done --efficiency [PROJECT_ROOT] [--run-affected-shards] [--latency]\n"
            "       tool.py pre-done --shell-check [PROJECT_ROOT]\n"
            "note: pre-done takes REPORT.md (or --efficiency/--shell-check PROJECT_ROOT), not --project DIR.",
            file=sys.stderr,
        )
        return 2
    path = Path(paths[0])
    if not path.is_file():
        print(f"pre-done: {path} not found", file=sys.stderr)
        return 2
    roots = [path.resolve().parent, Path.cwd()]
    roots += [parent for parent in path.resolve().parents if (parent / ".git").exists()][:1]
    findings = review(path.read_text(encoding="utf-8"), roots)
    if "--json" in argv:
        print(json.dumps({"status": "fail" if findings else "pass", "findings": findings}))
    else:
        for finding in findings:
            print(f"pre-done: {finding}")
        print(f"pre-done: {'fail' if findings else 'pass'} ({len(findings)} finding(s))")
    return 1 if findings else 0
COMMIT_GATE_MODES = ("off", "observe", "enforce")
DIFF_RELIABILITY_CHECKS = (
    ("installer-catalog-embed", ("harness/runtime/install_options.py", "installer/bootstrap_parts/05.py"), r"_INSTALL_CATALOG_EMBED|CATALOG", "#1019", "Run scripts/ci/build_bootstrap.py --check after catalog edits."),
    ("sqlite-quick-check-stamp", ("harness/runtime/stores_parts/", "harness/runtime/retrieve_parts/"), r"quick-check-stamp|progress_handler", "#1019", "Verify SQLite 1.5s progress handler and stamp fallback."),
    ("windows-hook-argv-9009", ("harness/hooks/launch.py", "harness/runtime/hosts_parts/"), r"\bargv\b|launch\.py|windows-hook-argv", "#1019", "Verify hook argv avoids unquoted Windows 9009 shell strings."),
    ("always-loaded-and-skill-budget", ("harness/identity.md", "harness/companions/", "harness/skills/"), r"SKILL\.md|always-loaded", "#1019", "Preserve always-loaded-budget.json (7085 B) and max_skill_listing_chars."),
    ("crlf-gitattributes-guard", (".gitattributes", "install.sh", "install.ps1"), r"\beol=", "#1019", "Keep LF for .sh and expected line endings per .gitattributes."),
    ("worktree-overlay-push", ("harness/runtime/worktree_overlay.py", "harness/runtime/git_hooks.py"), r"worktree|overlay", "#1019", "Verify worktree overlay preserves primary checkout safety."),
)
def select_diff_triggered_checks(changed_files: list[str] | tuple[str, ...], diff_text: str = "") -> list[dict[str, str]]:
    """Select only incident-backed checks matching touched files or diff symbols (#1019 Slice 3)."""
    norm_files = [str(f).replace("\\", "/").lstrip("./") for f in changed_files if str(f).strip()]
    selected: list[dict[str, str]] = []
    for check_id, prefixes, sym_re, ref, hint in DIFF_RELIABILITY_CHECKS:
        file_hit = any(f == p or (p.endswith("/") and f.startswith(p)) or f.startswith(p) for f in norm_files for p in prefixes)
        sym_hit = bool(diff_text and re.search(sym_re, diff_text))
        if file_hit or sym_hit:
            selected.append({"id": check_id, "ref": ref, "hint": hint})
    return selected
def evaluate_commit_gate_escape(
    block_ids: list[str] | tuple[str, ...],
    *,
    mode: str | None = None,
    attempt_count: int = 1,
    is_security: bool = False,
) -> dict[str, object]:
    """Allow pass #3 after 2 identical non-security blocks with audited stamp, never 'verified' (#1019 Slice 3)."""
    eff_mode = (mode or os.environ.get("CHAOS_ENGINE_COMMIT_GATE_MODE") or "enforce").strip().casefold()
    if eff_mode not in COMMIT_GATE_MODES:
        eff_mode = "enforce"
    ids = sorted({str(item).strip() for item in block_ids if str(item).strip()})
    if not ids:
        return {"allow": True, "mode": eff_mode, "verification_stamp": "verified", "blocking_ids": ids}
    if eff_mode == "off" and not is_security:
        return {"allow": True, "mode": eff_mode, "verification_stamp": "gate_off", "blocking_ids": ids}
    if eff_mode == "observe" and not is_security:
        return {"allow": True, "mode": eff_mode, "verification_stamp": "observed_with_blocks", "blocking_ids": ids}
    if not is_security and attempt_count >= 3:
        return {"allow": True, "mode": eff_mode, "verification_stamp": "escape_hatch_after_2_blocks", "blocking_ids": ids}
    return {"allow": False, "mode": eff_mode, "verification_stamp": "blocked", "blocking_ids": ids}
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
