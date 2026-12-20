"""Parse one test command and append a JSONL row outside the worktree. Stdlib only."""
from __future__ import annotations
import importlib.util
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
import sys
def _ce_loader_mod():
    try:
        from hooks import _part_loader
        return _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        try:
            from hooks import _part_loader
            return _part_loader
        except ImportError:
            _h = str(Path(__file__).resolve().parent)
            if _h not in sys.path:
                sys.path.insert(0, _h)
            import _part_loader
            return _part_loader
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    return _ce_loader_mod().load_module(module_name, path, cache=cache, check_mtime=check_mtime)
_COMMANDS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:^|[\s;&|])pytest(?:\s|$)",
        r"(?:^|[\s;&|])python3?(?:\s+-m)?\s+unittest(?:\s|$)",
        r"(?:^|[\s;&|])mvn(?:w)?(?:\.cmd)?\b[^|&;]*\btest\b",
        r"(?:^|[\s;&|])gradle(?:w)?(?:\.bat)?\b[^|&;]*\btest\b",
        r"\bplaywright\b[^|&;]*\btest\b",
        r"(?:^|[\s;&|])(?:npx\s+)?(?:vitest|jest|rspec|phpunit)(?:\s|$)",
        r"(?:^|[\s;&|])npm(?:\s+run)?\s+test(?:\s|$)",
        r"(?:^|[\s;&|])go\s+test\b",
        r"(?:^|[\s;&|])cargo\s+test\b",
        r"(?:^|[\s;&|])dotnet\s+test\b",
    )
)
_LEVELS = (
    ("mobile-e2e", ("appium", "android", "ios", "mobile")),
    ("web-e2e", ("playwright", "selenium", "cypress", "web-e2e")),
    ("db", ("migration", "database", "sql")),
    ("api", ("openapi", "graphql", "contract", "api")),
    ("component", ("component",)),
    ("unit", ("unit",)),
)
_LEVEL_LABEL = {
    "unit": "Unit",
    "component": "Component",
    "api": "API",
    "db": "DB",
    "web-e2e": "Web E2E",
    "mobile-e2e": "Mobile E2E",
    "unknown": "Unknown",
}
_PYTEST = re.compile(
    r"(?P<body>(?:\d+\s+(?:passed|failed|error|errors|skipped|xfailed|xpassed),?\s*)+)\s+in\s+(?P<secs>[0-9.]+)s",
    re.IGNORECASE,
)
_COUNT = re.compile(r"(\d+)\s+(passed|failed|errors?|skipped)", re.IGNORECASE)
_UNITTEST_RAN = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+([0-9.]+)s", re.IGNORECASE)
_UNITTEST_FAILED = re.compile(r"FAILED\s+\(([^)]*)\)", re.IGNORECASE)
_SUREFIRE = re.compile(
    r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)",
    re.IGNORECASE,
)
_CARGO = re.compile(
    r"test result:.*?(\d+)\s+passed;\s*(\d+)\s+failed;\s*(\d+)\s+ignored",
    re.IGNORECASE,
)
_LEDGER = None
def is_test_command(cmd: str) -> bool:
    text = " ".join(str(cmd or "").split())
    return any(pattern.search(text) for pattern in _COMMANDS)
def infer_test_level(cmd: str) -> str:
    text = str(cmd or "").casefold()
    for level, needles in _LEVELS:
        if any(needle in text for needle in needles):
            return level
    return "unknown"
def _tasks_module():
    global _LEDGER
    if _LEDGER is not None:
        return _LEDGER
    path = Path(__file__).resolve().parents[1] / "runtime" / "task_ledger.py"
    module = _ce_load_module("ce_task_ledger_test_runs", path)
    _LEDGER = module
    return module
def _blank() -> dict:
    return {
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "duration_s": None,
        "first_failure": "",
        "artifacts": [],
    }
def _ints(summary: dict) -> dict:
    row = _blank()
    row["passed"] = int(summary.get("passed") or 0)
    row["failed"] = int(summary.get("failed") or 0)
    row["errors"] = int(summary.get("other") or summary.get("errors") or 0)
    row["skipped"] = int(summary.get("skipped") or summary.get("pending") or 0)
    return row
def _ctrf_payload(payload: object) -> dict | None:
    if not isinstance(payload, dict):
        return None
    results = payload.get("results")
    tests = None
    if isinstance(results, dict) and isinstance(results.get("summary"), dict):
        summary = results["summary"]
        tests = results.get("tests")
    elif isinstance(payload.get("summary"), dict) and (
        "passed" in payload["summary"] or "failed" in payload["summary"]
    ):
        summary = payload["summary"]
        tests = payload.get("tests")
    else:
        return None
    row = _ints(summary)
    if isinstance(tests, list):
        for case in tests:
            if isinstance(case, dict) and str(case.get("status") or "").casefold() == "failed":
                row["first_failure"] = str(case.get("message") or case.get("name") or "failed")
                break
    return row
def _fresh(path: Path, since_ts: float) -> bool:
    try:
        return path.stat().st_mtime + 1 >= float(since_ts or 0)
    except OSError:
        return False
def _from_ctrf(workdir: Path, since_ts: float) -> dict | None:
    found: list[tuple[float, Path, dict]] = []
    for root in (workdir, workdir / "ctrf", workdir / "reports", workdir / "test-results"):
        if not root.is_dir():
            continue
        for path in root.glob("*.json"):
            if not _fresh(path, since_ts):
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            row = _ctrf_payload(payload)
            if row is not None:
                row["artifacts"] = [str(path)]
                found.append((path.stat().st_mtime, row))
    if not found:
        return None
    found.sort(key=lambda item: item[0])
    return found[-1][1]
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
def _suite_row(node: ET.Element) -> dict:
    row = _blank()
    tests = int(node.attrib.get("tests") or 0)
    row["failed"] = int(node.attrib.get("failures") or 0)
    row["errors"] = int(node.attrib.get("errors") or 0)
    row["skipped"] = int(node.attrib.get("skipped") or 0)
    row["passed"] = max(0, tests - row["failed"] - row["errors"] - row["skipped"])
    if node.attrib.get("time"):
        row["duration_s"] = float(node.attrib["time"])
    for case in node.iter():
        if _local(case.tag) != "testcase":
            continue
        for child in list(case):
            if _local(child.tag) in {"failure", "error"}:
                row["first_failure"] = str(
                    child.attrib.get("message") or (child.text or "") or "failed"
                ).strip()
                return row
    return row
def _from_junit(workdir: Path, since_ts: float) -> dict | None:
    found: list[tuple[float, Path]] = []
    for root in (workdir, workdir / "reports", workdir / "test-results", workdir / "target" / "surefire-reports"):
        if not root.is_dir():
            continue
        found.extend((path.stat().st_mtime, path) for path in root.glob("*.xml") if _fresh(path, since_ts))
    for _mtime, path in sorted(found, reverse=True):
        try:
            tree = ET.parse(path)
        except (OSError, ET.ParseError):
            continue
        root = tree.getroot()
        name = _local(root.tag)
        if name == "testsuite":
            row = _suite_row(root)
        elif name == "testsuites":
            row = _blank()
            duration = 0.0
            for child in list(root):
                if _local(child.tag) != "testsuite":
                    continue
                part = _suite_row(child)
                for key in ("passed", "failed", "errors", "skipped"):
                    row[key] += part[key]
                duration += float(part["duration_s"] or 0)
                if part["first_failure"] and not row["first_failure"]:
                    row["first_failure"] = part["first_failure"]
            row["duration_s"] = duration or None
        else:
            continue
        row["artifacts"] = [str(path)]
        return row
    return None
def _named_counts(body: str) -> dict:
    row = _blank()
    for count, label in _COUNT.findall(body):
        key = label.casefold()
        if key == "passed":
            row["passed"] += int(count)
        elif key == "failed":
            row["failed"] += int(count)
        elif key.startswith("error"):
            row["errors"] += int(count)
        elif key == "skipped":
            row["skipped"] += int(count)
    return row
def _from_stdout(text: str) -> dict | None:
    surefire = _SUREFIRE.search(text)
    if surefire:
        tests, failures, errors, skipped = (int(part) for part in surefire.groups())
        row = _blank()
        row["failed"] = failures
        row["errors"] = errors
        row["skipped"] = skipped
        row["passed"] = max(0, tests - failures - errors - skipped)
        return row
    pytest_summary = _PYTEST.search(text)
    if pytest_summary:
        row = _named_counts(pytest_summary.group("body"))
        row["duration_s"] = float(pytest_summary.group("secs"))
        fail = re.search(r"^FAILED\s+(\S+)", text, re.MULTILINE)
        if fail:
            row["first_failure"] = fail.group(1)
        return row
    ran = _UNITTEST_RAN.search(text)
    if ran:
        total = int(ran.group(1))
        row = _blank()
        row["duration_s"] = float(ran.group(2))
        failed = _UNITTEST_FAILED.search(text)
        if failed:
            body = failed.group(1)
            failures = int(re.search(r"failures\s*=\s*(\d+)", body).group(1)) if "failures" in body else 0
            errors = int(re.search(r"errors\s*=\s*(\d+)", body).group(1)) if "errors" in body else 0
            row["failed"] = failures
            row["errors"] = errors
            row["passed"] = max(0, total - failures - errors)
        elif re.search(r"\bOK\b", text):
            row["passed"] = total
        return row
    cargo = _CARGO.search(text)
    if cargo:
        row = _blank()
        row["passed"] = int(cargo.group(1))
        row["failed"] = int(cargo.group(2))
        row["skipped"] = int(cargo.group(3))
        return row
    playwright = re.search(
        r"(\d+)\s+passed(?:.*?(\d+)\s+failed)?(?:.*?(\d+)\s+skipped)?(?:.*?\(([0-9.]+)s\))?",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if playwright and re.search(r"\d+\s+passed", text, re.IGNORECASE):
        row = _blank()
        row["passed"] = int(playwright.group(1))
        row["failed"] = int(playwright.group(2) or 0)
        row["skipped"] = int(playwright.group(3) or 0)
        if playwright.group(4):
            row["duration_s"] = float(playwright.group(4))
        return row
    return None
def parse_test_results(
    cmd: str,
    stdout: str,
    stderr: str,
    exit_code: int,
    workdir: Path,
    since_ts: float,
) -> dict:
    """CTRF JSON, then JUnit XML, then a stdout summary."""
    root = Path(workdir)
    row = _from_ctrf(root, since_ts) or _from_junit(root, since_ts)
    if row is None:
        row = _from_stdout(f"{stdout or ''}\n{stderr or ''}") or _blank()
    row["command"] = str(cmd or "")
    row["exit_code"] = int(exit_code)
    row["level"] = infer_test_level(cmd)
    row.setdefault("artifacts", [])
    return row
def _safe_task(task: str) -> str:
    name = str(task or "").strip() or "default"
    if "/" in name or "\\" in name or name in {".", ".."}:
        return "default"
    return name
def record_test_run(task: str, entry: dict) -> Path:
    """Append one immutable JSONL row under the task ledger root."""
    root = _tasks_module().tasks_root()
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{_safe_task(task)}.test-runs.jsonl"
    row = {
        "ts": entry.get("ts") if entry.get("ts") is not None else time.time(),
        "commit_sha": str(entry.get("commit_sha") or ""),
        "fingerprint": str(entry.get("fingerprint") or ""),
        "level": str(entry.get("level") or infer_test_level(str(entry.get("command") or ""))),
        "command": str(entry.get("command") or ""),
        "exit_code": int(entry.get("exit_code") or 0),
        "passed": int(entry.get("passed") or 0),
        "failed": int(entry.get("failed") or 0),
        "errors": int(entry.get("errors") or 0),
        "skipped": int(entry.get("skipped") or 0),
        "duration_s": entry.get("duration_s"),
        "first_failure": str(entry.get("first_failure") or ""),
        "artifacts": [str(item) for item in (entry.get("artifacts") or [])],
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    return path
def load_runs(task: str) -> list[dict]:
    path = _tasks_module().tasks_root() / f"{_safe_task(task)}.test-runs.jsonl"
    if not path.is_file():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows
def _duration(value: object) -> str:
    if value is None or value == "":
        return "—"
    return f"{float(value):.1f}s"
def render_session_report(task: str, *, unmeasured: list[str] | None = None) -> str:
    """ISO/IEC/IEEE 29119-3 executed-tests summary, about 150 tokens."""
    rows = load_runs(task)
    passed = sum(int(row.get("passed") or 0) for row in rows)
    failed = sum(int(row.get("failed") or 0) for row in rows)
    errors = sum(int(row.get("errors") or 0) for row in rows)
    skipped = sum(int(row.get("skipped") or 0) for row in rows)
    clean = bool(rows) and errors == 0 and failed == 0 and all(
        int(row.get("exit_code") or 0) == 0 for row in rows
    )
    verdict = "PASS" if clean else "FAIL"
    lines = [
        f"### Executed Tests Summary — {verdict} ({passed} passed, {failed} failed, {skipped} skipped)",
        "",
        "| Level | Command | Passed | Failed | Skipped | Exit | Duration | Artifacts |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        command = str(row.get("command") or "").replace("|", "/")
        artifacts = row.get("artifacts") or []
        artifact = ", ".join(f"`{item}`" for item in artifacts) if artifacts else "—"
        level = _LEVEL_LABEL.get(str(row.get("level") or "unknown"), str(row.get("level") or "Unknown"))
        lines.append(
            f"| {level} | `{command}` | {int(row.get('passed') or 0)} | {int(row.get('failed') or 0)} | "
            f"{int(row.get('skipped') or 0)} | {int(row.get('exit_code') or 0)} | "
            f"{_duration(row.get('duration_s'))} | {artifact} |"
        )
    gaps = [str(item) for item in (unmeasured or []) if str(item).strip()]
    lines.append("")
    lines.append(f"- **Not executed / Not measured:** {', '.join(gaps) if gaps else 'none'}")
    return "\n".join(lines) + "\n"
