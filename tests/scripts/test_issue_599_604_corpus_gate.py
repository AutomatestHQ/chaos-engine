"""Corpus helper and thin-router content-pin gate (#599, #604)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from runtime.repo_layout import (  # noqa: E402
    execution_workflows_corpus,
    reference_corpus,
    references_root,
)

def _load_gate():
    spec = importlib.util.spec_from_file_location("check_thin_router_599", ROOT / "scripts" / "ci" / "check_thin_router.py", )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

GATE = _load_gate()

BAD = '''
from pathlib import Path
ROOT = Path(".")
AUDIT = ROOT / "references" / "execution-workflows.md"
def pin():
    return AUDIT.read_text(encoding="utf-8")
'''

DIRECT = '''
def pin(root):
    return (root / "execution-workflows.md").read_text(encoding="utf-8")
'''

OK_CORPUS = '''
def pin(repo):
    return execution_workflows_corpus(repo)
'''

OK_EXISTS = '''
def pin(root):
    path = root / "execution-workflows.md"
    return path.is_file()
'''

OK_TOPIC = '''
def pin(root):
    return (root / "workflows" / "13-identity-fact-grounded-push-back.md").read_text(encoding="utf-8")
'''

OK_INDEX = '''
def test_workflow_index(root):
    text = (root / "execution-workflows.md").read_text(encoding="utf-8")  # router-index
    return "workflows/01-part-1.md" in text
'''

class CorpusGateTests(unittest.TestCase):
    def test_corpus_holds_topic_prose_absent_from_router(self):
        router_path = references_root(ROOT) / "execution-workflows.md"
        router = router_path.read_bytes().decode("utf-8")
        corpus = execution_workflows_corpus(ROOT)
        same = reference_corpus(ROOT, "execution-workflows.md")
        phrase = "Fact-grounded push-back"
        self.assertNotIn(phrase, router)
        self.assertIn(phrase, corpus)
        self.assertEqual(corpus, same)

    def test_synthetic_router_read_text_fails(self):
        alias = GATE.scan_source(BAD, "tests/fixture_alias.py")
        direct = GATE.scan_source(DIRECT, "tests/fixture_direct.py")
        self.assertTrue(any("thin-router content pin" in line for line in alias))
        self.assertTrue(any("thin-router content pin" in line for line in direct))

    def test_corpus_existence_and_topic_reads_pass(self):
        self.assertEqual([], GATE.scan_source(OK_CORPUS, "tests/ok_corpus.py"))
        self.assertEqual([], GATE.scan_source(OK_EXISTS, "tests/ok_exists.py"))
        self.assertEqual([], GATE.scan_source(OK_TOPIC, "tests/ok_topic.py"))
        self.assertEqual([], GATE.scan_source(OK_INDEX, "tests/ok_index.py"))

    def test_live_tree_has_no_router_content_pin(self):
        self.assertEqual([], GATE.scan_tree(ROOT))

    def test_docs_state_co_landing_rule(self):
        text = (ROOT / "harness/references/docs-follow-change.md").read_text(encoding="utf-8")
        self.assertIn("check_thin_router.py", text)
        self.assertIn("docs_drift", text)
        self.assertIn("do not prove", text)

    def test_taxonomy_names_thin_router_class(self):
        text = (ROOT / "harness/references/test-design.md").read_text(encoding="utf-8")
        self.assertIn("Thin-router content pin", text)
        self.assertIn("check_thin_router.py", text)

if __name__ == "__main__":
    unittest.main()
