"""The reviewer checklist matches the pull-request workflows (#427).

The step list comes from the workflow YAML. A second hard-coded list would
drift from the files the repository runs.
"""

from __future__ import annotations

import re
from pathlib import Path


import yaml

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, references_root  # noqa: E402
ensure_import_path(ROOT)
ROLES = references_root(ROOT) / "roles.md"
WORKFLOWS = ROOT / ".github/workflows"
REQUIRED_JOB = "Offline structure and syntax checks"
PR_WORKFLOWS = ("ci.yml", "install-windows.yml", "installer-contract.yml", "installer-macos.yml", "roadmap.yml", )
HARNESS_EVAL_STEP = "Harness eval suite"
VERSION_STEP = "Harness tests"
HEADINGS = ("### regression", "### missing-adoption", "### broken-verification", "### unbound-check", "### verdict", )


def _document(name: str) -> dict:
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise AssertionError(f"{name} did not parse to a mapping")
    return loaded


def _step_name(step: dict) -> str:
    named = step.get("name")
    if isinstance(named, str) and named.strip():
        return named.strip()
    uses = step.get("uses")
    if isinstance(uses, str) and uses.strip():
        return uses.strip()
    raise AssertionError(f"workflow step has no name or uses: {step!r}")


def _jobs(document: dict) -> list[dict]:
    jobs = document.get("jobs")
    if not isinstance(jobs, dict):
        return []
    return [job for job in jobs.values() if isinstance(job, dict)]


def _required_steps() -> list[str]:
    document = _document("ci.yml")
    for job in _jobs(document):
        if job.get("name") != REQUIRED_JOB:
            continue
        steps = job.get("steps")
        if not isinstance(steps, list):
            raise AssertionError("required job has no steps")
        return [_step_name(step) for step in steps if isinstance(step, dict)]
    raise AssertionError(f"job {REQUIRED_JOB!r} is not in ci.yml")


def _workflow_step_names() -> set[str]:
    names: set[str] = set()
    for filename in PR_WORKFLOWS:
        for job in _jobs(_document(filename)):
            steps = job.get("steps")
            if not isinstance(steps, list):
                continue
            for step in steps:
                if isinstance(step, dict):
                    names.add(_step_name(step))
    return names


def _reviewer_section() -> str:
    text = ROLES.read_text(encoding="utf-8")
    match = re.search(r"^## Reviewer\n(.*)^## ", text, re.M | re.S)
    if match is None:
        raise AssertionError("references/roles.md has no Reviewer section")
    return match.group(1)


def _checklist_rows(section: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 3:
            continue
        if cells[0].lower() == "step":
            continue
        if all(re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in cells):
            continue
        rows.append(cells)
    return rows


def _row_step(cells: list[str]) -> str:
    label = cells[0].replace("`", "").strip()
    if " / " in label:
        return label.split(" / ", 1)[1].strip()
    return label


def test_required_job_stays_structure_and_syntax() -> None:
    """#572: a harness-test failure must not fail the required structure job."""
    names = _required_steps()
    assert "Harness tests" not in names
    assert "Harness eval suite" not in names
    assert "Root layout" in names
    assert "Python syntax" in names
    assert "Generated reference check" in names


def test_required_job_steps_each_have_one_checklist_row() -> None:
    rows = _checklist_rows(_reviewer_section())
    present = {_row_step(row) for row in rows}
    missing = [name for name in _required_steps() if name not in present]
    assert missing == []


def test_checklist_rows_name_steps_the_workflows_still_run() -> None:
    live = _workflow_step_names()
    stale = []
    for row in _checklist_rows(_reviewer_section()):
        name = _row_step(row)
        if name not in live:
            stale.append(name)
    assert stale == []


def test_each_row_names_a_command_and_a_failing_diff() -> None:
    for row in _checklist_rows(_reviewer_section()):
        assert row[1]
        assert row[2]


def test_harness_eval_row_exists() -> None:
    rows = _checklist_rows(_reviewer_section())
    matched = [row for row in rows if _row_step(row) == HARNESS_EVAL_STEP]
    assert len(matched) == 1


def test_version_row_is_the_harness_tests_step() -> None:
    rows = _checklist_rows(_reviewer_section())
    matched = [row for row in rows if _row_step(row) == VERSION_STEP]
    assert len(matched) == 1


def test_reviewer_headings_stay_in_order() -> None:
    section = _reviewer_section()
    positions = [section.index(heading) for heading in HEADINGS]
    assert positions == sorted(positions)


def test_one_checklist_table() -> None:
    section = _reviewer_section()
    assert section.count("| Step |") == 1
    assert "Local command" in section
    assert len(_checklist_rows(section)) >= len(_required_steps())
