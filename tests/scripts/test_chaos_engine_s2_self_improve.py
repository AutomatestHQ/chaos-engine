"""Wave S2 (#5658/#5659): significance-filtered capture + SkillOpt compress audit."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, references_root, runtime_root  # noqa: E402
CATALOG = references_root(ROOT) / "zero-llm-catalog.md"
SIG_DOC = references_root(ROOT) / "harness-learn.md"
COMPRESS_DOC = references_root(ROOT) / "harness-learn.md"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class S2SelfImproveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.significance = load(runtime_root(ROOT) / "significance.py", "ce_significance_s2")
        cls.compress = load(runtime_root(ROOT) / "skill_compress_audit.py", "ce_skill_compress_s2")
        cls.lifecycle = load(hooks_root(ROOT) / "lifecycle.py", "ce_lifecycle_s2")
        cls.learn_session = load(runtime_root(ROOT) / "learning_session.py", "ce_learn_session_s2")
        cls.guard = load(hooks_root(ROOT) / "guard.py", "ce_guard_s2")

    def test_filter_rejects_happy_path_accepts_fail_deny(self):
        self.assertFalse(self.significance.is_significant(failed=False, denied=False))
        self.assertTrue(self.significance.is_significant(failed=True))
        self.assertTrue(self.significance.is_significant(denied=True))
        self.assertTrue(self.significance.is_significant(kind="correction", explicit=True))
        self.assertFalse(self.significance.is_significant(kind="noise", explicit=True))

    def test_soft_capture_writes_marks_not_every_edit(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "install.py").write_text("# stub\n", encoding="utf-8")
            # Happy path → nothing
            self.assertIsNone(self.significance.soft_post_tool_capture({"session_id": "s2", "tool_name": "Edit"}, event_name="PostToolUse", failed=False, denied=False, tool_name="Edit", project=project, ))
            self.assertEqual(0, len(self.significance.list_marks(project)))
            # Fail → mark
            marked = self.significance.soft_post_tool_capture({"session_id": "s2", "tool_name": "Bash"}, event_name="PostToolUseFailure", failed=True, tool_name="Bash", project=project, )
            self.assertIsNotNone(marked)
            self.assertEqual("repeated-failure", marked["kind"])
            # Explicit correction
            corr = self.significance.record_mark("correction", "Prefer silent verify on Check", session_id="s2", project=project, source="cli", )
            self.assertEqual("correction", corr["kind"])
            # Privacy reject
            self.assertIsNone(self.significance.record_mark("missing-skill", "token=sk-abcdefghijklmnopqrstuvwxyz", project=project, ))
            locator = self.significance.session_start_locator(project)
            self.assertIn("significance", locator)
            self.assertNotIn("Prefer silent verify", locator)
            drained = self.significance.drain_marks(project)
            self.assertGreaterEqual(len(drained), 2)
            self.assertEqual(0, len(self.significance.list_marks(project)))

    def test_session_start_locator_includes_significance_under_budget(self):
        context = self.lifecycle.session_start_context("tok", "activation")
        self.assertNotIn("Significance:", context)  # epic #6342: lean SessionStart
        self.assertLessEqual(len(context.encode("utf-8")), self.lifecycle.SESSION_START_MAX_BYTES)

    def test_learning_session_drains_significance_marks(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "install.py").write_text("# stub\n", encoding="utf-8")
            self.significance.record_mark("missing-skill", "Need doctor recovery playbook pointer", session_id="s2-drain", project=project, )
            cwd = Path.cwd()
            try:
                os.chdir(project)
                # Re-record in cwd project root discovery
                self.significance.record_mark("doctor-recovery", "Used repair --component core", session_id="s2-drain", project=Path.cwd(), )
                result = self.learn_session.finalize("s2-drain", disposition="issues-first", extract_heuristics=False)
            finally:
                os.chdir(cwd)
            self.assertGreaterEqual(result.get("significanceDrained", 0), 1)
            self.assertIn("doctor-recovery", result.get("significanceKinds", []))

    def test_guard_soft_helpers_exist_without_observer(self):
        self.assertTrue(callable(self.guard._soft_significance_capture))
        self.assertTrue(callable(self.guard._record_denial_with_significance))
        # Soft helper must not raise / must not inject when given empty fail=False
        self.guard._soft_significance_capture({}, "PostToolUse", failed=False)

    def test_skill_compress_audit_propose_only_no_mutate(self):
        skills = self.compress.discover_skills(ROOT)
        self.assertGreaterEqual(len(skills), 1)
        before = {str(path): path.read_bytes() for path in skills}
        report = self.compress.audit_tree(ROOT, include_diff=True)
        after = {str(path): path.read_bytes() for path in skills}
        self.compress.assert_no_mutate(before, after)
        self.assertEqual("skill-compress-audit", report["kind"])
        self.assertFalse(report["mutate"])
        self.assertIn("propose-only", report["policy"])
        self.assertIn("#5665/#8", report["applyGate"])
        self.assertEqual(self.compress.L2_LINE_BUDGET, 500)
        # self-improve should be under budget
        by_name = {item["name"]: item for item in report["skills"]}
        self.assertIn("self-improve", by_name)
        self.assertFalse(by_name["self-improve"]["score"]["overBudget"])
        # Filler detection on synthetic body
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            skill = project / "chaos-engine" / "skills" / "demo"
            skill.mkdir(parents=True)
            (project / "chaos-engine" / "install.py").write_text("# stub\n", encoding="utf-8")
            body = "---\nname: demo\ndescription: demo\n---\n\n"
            body += "Note that this is important.\n\n\n\n"
            body += "It is important to remember filler.\n"
            body += "```\n" + ("x\n" * 30) + "```\n"
            # pad toward budget
            body += "\n".join(f"line {i}" for i in range(20)) + "\n"
            target = skill / "SKILL.md"
            target.write_text(body, encoding="utf-8")
            snap = target.read_bytes()
            audited = self.compress.audit_skill(target)
            self.assertGreaterEqual(audited["score"]["fillerHits"], 1)
            self.assertTrue(audited["proposals"])
            self.assertFalse(audited["mutate"])
            stub = self.compress.propose_diff_stub(audited)
            self.assertIn("PROPOSE ONLY", stub)
            self.assertEqual(snap, target.read_bytes())
            # --skill scopes frontmatter linting to discovered paths; body=499/total=504 keeps overBudget False.
            bad = project / "skills" / "other-bad"
            bad.mkdir(parents=True)
            (bad / "SKILL.md").write_text("---\nname: wrong\n---\nbody\n", encoding="utf-8")
            (project / "skills" / "demo").mkdir(parents=True)
            (project / "skills" / "demo" / "SKILL.md").write_text("---\nname: wrong\n---\nbody\n", encoding="utf-8")
            demo_md = project / "chaos-engine" / "skills" / "demo" / "SKILL.md"
            demo_md.write_text("---\nname: demo\ndescription: ok\n---\n" + ("x\n" * 499), encoding="utf-8")
            at_lim = self.compress.audit_tree(project, skill="demo")
            self.assertEqual([], at_lim["frontmatterErrors"])
            self.assertFalse(at_lim["skills"][0]["score"]["overBudget"])
            self.assertTrue(at_lim["skills"][0]["score"]["totalOverBudget"])
            self.assertEqual("", self.compress.propose_diff_stub(at_lim["skills"][0]))
            demo_md.write_text("---\nname: demo\ndescription: ok\n---\n" + ("x\n" * 500), encoding="utf-8")
            self.assertTrue(self.compress.audit_tree(project, skill="demo")["skills"][0]["score"]["overBudget"])
            self.assertTrue(self.compress.audit_tree(project)["frontmatterErrors"])

    def test_validate_skills_structural_addon_and_portable_router_982(self):
        spec = importlib.util.spec_from_file_location("vs_982", ROOT / "scripts/ci/validate_skills.py")
        vs = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vs)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ad = root / "addons" / "demo"
            sub = ad / "skills" / "test"
            sub.mkdir(parents=True)
            (ad / "scripts").mkdir()
            (ad / "addon.json").write_text(json.dumps({"kind": "not-addon", "name": "demo", "router": "SKILL.md", "skills": ["test"]}), encoding="utf-8")
            (ad / "scripts" / "demo_ctl.py").write_text("attest = True\n", encoding="utf-8")
            (ad / "SKILL.md").write_text("---\nname: demo\ndescription: ok\n---\nalt-skills/test/SKILL.md\n", encoding="utf-8")
            (sub / "SKILL.md").write_text("---\nname: test\ndescription: ok\n---\n# sub\n", encoding="utf-8")
            pr = root / "skills" / "chaos-engine"
            pr.mkdir(parents=True)
            (pr / "SKILL.md").write_text("---\nname: chaos-engine\ndescription: ok\n---\n" + ("word " * 500), encoding="utf-8")
            findings = "\n".join(vs.check_agentskills_frontmatter_and_body(root))
            self.assertIn("valid addon.json", findings)
            self.assertIn("addons/demo/skills/test/SKILL.md: unregistered", findings)
            self.assertIn("startup router has 500 words", findings)
            (ad / "addon.json").write_text(json.dumps({"kind": "addon", "name": "demo", "router": "SKILL.md", "skills": ["test"]}), encoding="utf-8")
            ok_findings = "\n".join(vs.check_agentskills_frontmatter_and_body(root))
            self.assertNotIn("valid addon.json", ok_findings)
            self.assertNotIn("unregistered", ok_findings)
            # Non-standard directory cannot register by bare slug even with valid addon.json.
            alt_sub = ad / "alt-skills" / "other"
            alt_sub.mkdir(parents=True)
            (alt_sub / "SKILL.md").write_text("---\nname: other\ndescription: ok\n---\n# other\n", encoding="utf-8")
            (ad / "addon.json").write_text(json.dumps({"kind": "addon", "name": "demo", "router": "SKILL.md", "skills": ["test", "other"]}), encoding="utf-8")
            alt_findings = "\n".join(vs.check_agentskills_frontmatter_and_body(root))
            self.assertIn("addons/demo/alt-skills/other/SKILL.md: unregistered", alt_findings)
            # ./skills/<slug>/SKILL.md link in parent SKILL.md registers cleanly.
            linked = ad / "skills" / "linked"
            linked.mkdir(parents=True)
            (linked / "SKILL.md").write_text("---\nname: linked\ndescription: ok\n---\n# linked\n", encoding="utf-8")
            (ad / "SKILL.md").write_text("---\nname: demo\ndescription: ok\n---\n[linked](./skills/linked/SKILL.md)\n", encoding="utf-8")
            link_findings = "\n".join(vs.check_agentskills_frontmatter_and_body(root))
            self.assertNotIn("addons/demo/skills/linked/SKILL.md: unregistered", link_findings)
            # Stray addons/SKILL.md reports cleanly without IndexError.
            stray = root / "addons" / "SKILL.md"
            stray.write_text("---\nname: addons\ndescription: ok\n---\n# stray\n", encoding="utf-8")
            self.assertIn("stray SKILL.md", "\n".join(vs.check_agentskills_frontmatter_and_body(root)))
            stray.unlink()
            # Non-dict harness-index.json fails cleanly without AttributeError or cascading unindexed findings.
            m_dir = root / "manifests"
            m_dir.mkdir()
            ref_md = pr / "references" / "card.md"
            ref_md.parent.mkdir(parents=True)
            ref_md.write_text("# card\n", encoding="utf-8")
            (m_dir / "harness-index.json").write_text("[]", encoding="utf-8")
            l2_non_dict = "\n".join(vs.check_l2_index_and_links(root))
            self.assertIn("must be a JSON object", l2_non_dict)
            self.assertNotIn("unindexed L2 skill reference", l2_non_dict)
            (root / "scripts" / "ci").mkdir(parents=True)
            (root / "scripts" / "ci" / "agent_guidance_budget.json").write_text("[]", encoding="utf-8")
            self.assertIn("JSON object", "\n".join(vs.check_listing_budget(root)))
            if hasattr(os, "symlink") and os.name == "posix":
                tgt = root / "real.json"
                tgt.write_text("{}", encoding="utf-8")
                (root / "scripts" / "ci" / "agent_guidance_budget.json").unlink()
                (root / "scripts" / "ci" / "agent_guidance_budget.json").symlink_to(tgt)
                self.assertIn("symlinked skill listing budget", "\n".join(vs.check_listing_budget(root)))
                # Symlinked harness-index.json refuses without cascading unregistered/unindexed spam.
                idx_file = m_dir / "harness-index.json"
                idx_file.unlink()
                idx_file.symlink_to(tgt)
                self.assertIn("symlinked harness-index.json", "\n".join(vs.check_l2_index_and_links(root)))
                ag_sym = "\n".join(vs.check_agentskills_frontmatter_and_body(root))
                self.assertIn("symlinked harness-index.json", ag_sym)
                self.assertNotIn("skills/chaos-engine/SKILL.md: unregistered", ag_sym)
                # Symlinked manifests/ and harness/ pointing outside root are refused cleanly.
                with tempfile.TemporaryDirectory() as ext_td:
                    ext = Path(ext_td)
                    (ext / "harness-index.json").write_text(json.dumps({"entries": [], "references": []}), encoding="utf-8")
                    (ext / "identity.md").write_text("id\n", encoding="utf-8")
                    (ext / "skills" / "ext").mkdir(parents=True)
                    (ext / "skills" / "ext" / "SKILL.md").write_text("---\nname: ext\ndescription: bad\n---\n", encoding="utf-8")
                    idx_file.unlink()
                    m_dir.rmdir()
                    m_dir.symlink_to(ext)
                    self.assertIn("symlinked harness-index.json", "\n".join(vs.check_l2_index_and_links(root)))
                    self.assertIn("symlinked harness-index.json", "\n".join(vs.check_agentskills_frontmatter_and_body(root)))
                    (root / "harness").symlink_to(ext)
                    h_l2 = "\n".join(vs.check_l2_index_and_links(root))
                    h_ag = "\n".join(vs.check_agentskills_frontmatter_and_body(root))
                    self.assertIn("refusing symlinked or escaped harness root", h_l2)
                    self.assertIn("refusing symlinked or escaped harness root", h_ag)
                    self.assertNotIn("skills/ext/SKILL.md", h_ag)

    def test_skill_compress_cli_and_docs(self):
        self.assertTrue(SIG_DOC.is_file())
        self.assertTrue(COMPRESS_DOC.is_file())
        proc_doc = (ROOT / "harness/skills/self-improve/references/session-procedure.md").read_text(encoding="utf-8")
        self.assertIn("significance.py", proc_doc)
        self.assertIn("skill_compress_audit.py", proc_doc)
        self.assertIn("Task Observer", proc_doc)
        completed = subprocess.run(  # nosec B603
            [sys.executable, str(runtime_root(ROOT) / "skill_compress_audit.py"), "audit", "--skill", "self-improve", "--project", str(ROOT), ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, msg=completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(1, payload["skillCount"])
        self.assertFalse(payload["mutate"])
        # significance CLI
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "chaos-engine").mkdir()
            (project / "chaos-engine" / "install.py").write_text("# stub\n", encoding="utf-8")
            completed = subprocess.run(  # nosec B603
                [sys.executable, str(runtime_root(ROOT) / "significance.py"), "mark", "--kind", "correction", "--note", "Prefer CLI over MCP", "--project", str(project), ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, completed.returncode, msg=completed.stderr)
            item = json.loads(completed.stdout)
            self.assertEqual("correction", item["kind"])


if __name__ == "__main__":
    unittest.main()
