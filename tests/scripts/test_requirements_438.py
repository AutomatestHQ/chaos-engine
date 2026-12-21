"""Vague requests lint a requirements file. Headless does not wait on a question."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import runtime_root  # noqa: E402

CALCULATOR = """# Requirements: build me a calculator
Source request: "build me a calculator"
Mode: headless
## Acceptance criteria
AC-1: `2+3*4` then `=` shows `14`
AC-2: `(2+3)*4` shows `20`
AC-3: `5/0` shows an error and the next calculation works
AC-4: `0.1+0.2` shows `0.3`
AC-5: `3*-2` shows `-6`
AC-6: `1+2`, `=`, `+3`, `=` shows `6`
AC-7: `999999*999999` shows `999998000001`
## Assumptions (headless: chosen without asking)
A-1: standard precedence — because the request did not say; alternative: left-to-right pocket arithmetic
## Open questions
Q-1: which interface is in scope? (default taken: A-1)
## Out of scope
personas and UX research
"""

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

REQ = _load("ce_requirements_438", runtime_root(ROOT) / "requirements_file.py")
PRE_DONE = _load("ce_pre_done_438", runtime_root(ROOT) / "pre_done_review.py")

class RequirementsLintTest(unittest.TestCase):
    def test_classifier_separates_vague_and_specific_requests(self) -> None:
        vague = ("build me a calculator", "make a todo app", "write a notes tool", "create a timer", "build an app please", )
        specific = ("make 2+3*4 shows 14", "fix src/calc.py before release", "respond in under 200 ms", "add test_divide and keep it green", "return at least 3 rows", )
        errors = [text for text in vague if not REQ.is_vague(text)]
        errors += [text for text in specific if REQ.is_vague(text)]
        self.assertLessEqual(len(errors), 1, errors)

    def test_lint_failures_and_the_calculator_fixture(self) -> None:
        missing_source = ("Mode: interactive\n" "## Acceptance criteria\n" "AC-1: `2+3*4` shows `14`\n")
        zero = ('Source request: "build me a calculator"\n' "Mode: interactive\n" "## Acceptance criteria\n")
        soft = ('Source request: "build me a calculator"\n' "Mode: interactive\n" "## Acceptance criteria\n" "AC-1: the calculator should feel pleasant\n")
        empty_assumptions = ('Source request: "build me a calculator"\n' "Mode: headless\n" "## Acceptance criteria\n" "AC-1: `2+3*4` shows `14`\n" "## Assumptions (headless: chosen without asking)\n")
        self.assertTrue(any("source request" in item for item in REQ.lint_requirements(missing_source)))
        self.assertTrue(any("zero acceptance" in item for item in REQ.lint_requirements(zero)))
        self.assertTrue(any("not measurable" in item for item in REQ.lint_requirements(soft)))
        self.assertTrue(any("assumptions are empty" in item for item in REQ.lint_requirements(empty_assumptions)))
        self.assertEqual([], REQ.lint_requirements(CALCULATOR))

    def test_pre_done_fails_when_the_file_or_a_linked_test_is_missing(self) -> None:
        missing = PRE_DONE.mechanical_problems({"proof_required": False, "source_request": "build me a calculator", })
        self.assertTrue(any("REQUIREMENTS.md" in item for item in missing))
        unlinked = PRE_DONE.mechanical_problems({"proof_required": False, "source_request": "build me a calculator", "requirements_text": CALCULATOR, "tests_text": "def test_add():\n    assert True\n", })
        self.assertTrue(any("AC-1 has no linked test" in item for item in unlinked))
        linked = "\n".join(f"def test_case_{index}():\n    # AC-{index}\n    assert True\n" for index in range(1, 8))
        passed = PRE_DONE.mechanical_problems({"proof_required": False, "source_request": "build me a calculator", "requirements_text": CALCULATOR, "tests_text": linked, })
        self.assertFalse(any("REQUIREMENTS" in item or "linked test" in item for item in passed))
        only_ten = PRE_DONE.mechanical_problems({
            "proof_required": False,
            "source_request": "build me a calculator",
            "requirements_text": (
                'Source request: "build me a calculator"\n'
                "Mode: headless\n"
                "## Acceptance criteria\n"
                "AC-1: `2+3*4` shows `14`\n"
                "AC-10: `1+1` shows `2`\n"
                "## Assumptions\n"
                "A-1: recorded — because stated; alternative: other\n"
            ),
            "tests_text": "def test_ten():\n    # AC-10\n    assert True\n",
        })
        self.assertTrue(any(item.startswith("AC-1 has no linked test") for item in only_ten))
        self.assertFalse(any(item.startswith("AC-10 has no linked test") for item in only_ten))
        dirty = PRE_DONE.mechanical_problems({
            "proof_required": False,
            "source_request": "build me a calculator",
            "requirements_text": ('Source request: "make a todo app"\n' "Mode: headless\n" "## Acceptance criteria\n" "AC-1: the calculator should feel pleasant\n"),
            "tests_text": "def test_feel():\n    # AC-1\n    assert True\n",
        })
        self.assertTrue(any("not measurable" in item for item in dirty))
        self.assertTrue(any("verbatim" in item for item in dirty))
        self.assertTrue(any("assumptions are empty" in item for item in dirty))

    def test_headless_entry_does_not_block_on_a_question(self) -> None:
        env = {"CHAOS_ENGINE_HEADLESS": "1"}
        self.assertIsNone(REQ.blocking_question("build me a calculator", headless=True))
        self.assertFalse(REQ.entry_blocks_on_question("build me a calculator", env=env))
        self.assertFalse(REQ.entry_blocks_on_question("build me a calculator", headless=True, env={}))

    def test_headless_answer_lists_assumptions_before_the_summary(self) -> None:
        text = REQ.final_answer("headless", "A-1: recorded choice", "the build is ready")
        self.assertLess(text.index("## Assumptions"), text.index("## Summary"))
        interactive = REQ.final_answer("interactive", "A-1: recorded choice", "the build is ready")
        self.assertNotIn("## Assumptions", interactive)

    def test_assumption_recorder_does_not_invent_a_calculator_default(self) -> None:
        recorded = REQ.record_assumption("left-to-right pocket arithmetic", "the request did not say", "standard precedence", )
        self.assertIn("left-to-right pocket arithmetic", recorded)
        self.assertNotIn("14", recorded)
        self.assertNotIn("shows", recorded)

if __name__ == "__main__":
    unittest.main()
