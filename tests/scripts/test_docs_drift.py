"""Docs drift fails a new CHAOS_ENGINE_* read and passes the committed tree."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocsDriftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drift = load("docs_drift_under_test", "scripts/ci/docs_drift.py")
        cls.gen = load("gen_reference_under_test", "scripts/docs/gen_reference.py")

    def test_clean_tree_has_no_docs_drift(self):
        self.assertEqual([], self.drift.gate_findings(ROOT, None))

    def test_new_env_read_fails_with_one_line_fix_next(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "env_registry.json").write_text('{"schema": "ce-env/v1", "entries": []}\n', encoding="utf-8", )
            (runtime / "x.py").write_text('import os\nos.environ.get("CHAOS_ENGINE_NEW_THING")\n', encoding="utf-8", )
            found = self.drift.gate_findings(root, ["runtime/x.py"])
        self.assertEqual(["CHAOS_ENGINE_NEW_THING read at runtime/x.py:2 has no entry in " "runtime/env_registry.json; add it and run scripts/docs/gen_reference.py"], found, )

    def test_unrelated_diff_skips_the_scan(self):
        self.assertEqual([], self.drift.gate_findings(ROOT, ["README.md"]))

    def test_new_catalog_row_names_the_key(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "install_options.py").write_text("_opt(key='new.key', default=False, kind='bool', levels='U', help='New.')\n", encoding="utf-8", )
            found = self.drift.gate_findings(root, ["runtime/install_options.py"])
        self.assertEqual(["new.key is missing optin or effect; set both on the InstallOption in runtime/install_options.py"], [item for item in found if item.startswith("new.key")], )

    def test_new_addon_id_names_the_flag(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root / "runtime"
            runtime.mkdir()
            (runtime / "install_options.py").write_text('ADDON_IDS = ("brand-new",)\n', encoding="utf-8")
            (runtime / "env_registry.json").write_text('{"schema": "ce-env/v1", "addon_flags": [], "entries": []}\n', encoding="utf-8", )
            found = self.drift.gate_findings(root, ["runtime/install_options.py"])
        self.assertEqual(["addon id brand-new has no --with-brand-new flag row in " "runtime/env_registry.json; add it and run scripts/docs/gen_reference.py"], found, )

    def test_new_stop_phrase_names_the_phrase(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            hooks = root / "hooks"
            hooks.mkdir()
            (hooks / "lifecycle.py").write_text("def stopped_companion_names(text):\n" "    if 'stop newthing' in text:\n" "        return set()\n", encoding="utf-8", )
            (root / "references").mkdir()
            (root / "references" / "keywords.json").write_text('{"schema": "ce-keywords/v1", "keywords": []}\n', encoding="utf-8", )
            found = self.drift.gate_findings(root, ["hooks/lifecycle.py"])
        self.assertEqual(["stop phrase stop newthing at hooks/lifecycle.py:2 has no entry in " "references/keywords.json; add it and run scripts/docs/gen_reference.py"], found, )

    def test_generator_check_matches_committed_pages(self):
        self.assertEqual([], self.gen.check(ROOT))

    def test_generator_check_fails_on_out_of_range_line_ref(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "docs" / "reference").mkdir(parents=True)
            target = root / "sample.py"
            target.write_text("x = 1\n", encoding="utf-8")
            ref_doc = root / "docs" / "reference" / "settings.md"
            ref_doc.write_text("[owner](../../sample.py#L999)\n", encoding="utf-8")
            findings = self.gen._line_ref_failures(root, "docs/reference/settings.md", ref_doc.read_text(encoding="utf-8"))
        self.assertEqual(1, len(findings))
        self.assertIn("out-of-range", findings[0])
        self.assertIn("sample.py#L999", findings[0])

    def test_host_parity_doc_findings_passes_tree_and_catches_dropped_host(self):
        import json
        import re
        import tempfile

        self.assertEqual([], self.drift.host_parity_doc_findings(ROOT))
        parity = json.loads((ROOT / "scripts" / "ci" / "agent_harness_parity.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "scripts" / "ci").mkdir(parents=True)
            (root / "docs" / "guides").mkdir(parents=True)
            (root / "scripts" / "ci" / "agent_harness_parity.json").write_text(json.dumps(parity), encoding="utf-8")
            (root / "scripts" / "ci" / "agent_guidance_budget.json").write_text(
                (ROOT / "scripts" / "ci" / "agent_guidance_budget.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            for rel in ("docs/install.md", "docs/guides/architecture.md", "README.md", "llms.txt"):
                text = (ROOT / rel).read_text(encoding="utf-8")
                if rel == "docs/install.md":
                    text = re.sub(r"(?i)openbot", "", text)
                elif rel == "docs/guides/architecture.md":
                    text = re.sub(r"(?i)\bagy\b", "", text)
                elif rel == "README.md":
                    text = re.sub(r"(?i)openbot", "", text)
                elif rel == "llms.txt":
                    text = re.sub(r"(?i)openbot", "", text)
                (root / rel).write_text(text, encoding="utf-8")
            findings = self.drift.host_parity_doc_findings(root)
        self.assertTrue(any("docs/install.md: missing host id openbot" in f for f in findings), findings)
        self.assertTrue(any("docs/guides/architecture.md: missing antigravity alias agy" in f for f in findings), findings)
        self.assertTrue(any("README.md: missing host openbot" in f for f in findings), findings)
        self.assertTrue(any("llms.txt: missing host openbot" in f for f in findings), findings)

    def test_host_parity_doc_findings_fails_closed_and_uses_word_boundaries(self):
        import json
        import re
        import tempfile

        parity = json.loads((ROOT / "scripts" / "ci" / "agent_harness_parity.json").read_text(encoding="utf-8"))
        budget = json.loads((ROOT / "scripts" / "ci" / "agent_guidance_budget.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(["scripts/ci/agent_harness_parity.json missing"], self.drift.host_parity_doc_findings(root))
            (root / "scripts" / "ci").mkdir(parents=True)
            (root / "docs" / "guides").mkdir(parents=True)
            (root / "scripts" / "ci" / "agent_harness_parity.json").write_text('{"hosts": []}\n', encoding="utf-8")
            self.assertEqual(
                ["scripts/ci/agent_harness_parity.json: hosts list is empty"],
                self.drift.host_parity_doc_findings(root),
            )
            (root / "scripts" / "ci" / "agent_harness_parity.json").write_text(json.dumps(parity), encoding="utf-8")
            for rel in ("docs/install.md", "docs/guides/architecture.md", "README.md", "llms.txt"):
                text = (ROOT / rel).read_text(encoding="utf-8")
                if rel == "docs/guides/architecture.md":
                    text = re.sub(r"(?i)\bopencode\b", "", text)
                elif rel == "README.md":
                    text = re.sub(r"(?i)cursor", "precursor", text)
                    text = re.sub(r"(?i)grok", "grokking", text)
                elif rel == "llms.txt":
                    text = re.sub(r"(?i)cursor", "precursor", text)
                    text = re.sub(r"(?i)grok", "grokking", text)
                (root / rel).write_text(text, encoding="utf-8")
            missing_budget = self.drift.host_parity_doc_findings(root)
            self.assertIn("scripts/ci/agent_guidance_budget.json missing", missing_budget)
            self.assertTrue(any("docs/guides/architecture.md: missing host id opencode" in f for f in missing_budget), missing_budget)
            self.assertTrue(any("README.md: missing host cursor" in f for f in missing_budget), missing_budget)
            self.assertTrue(any("README.md: missing host grok" in f for f in missing_budget), missing_budget)
            self.assertTrue(any("llms.txt: missing host cursor" in f for f in missing_budget), missing_budget)
            self.assertTrue(any("llms.txt: missing host grok" in f for f in missing_budget), missing_budget)
            dropped = json.loads(json.dumps(budget))
            dropped["host_skill_metadata_globs"].pop("openbot")
            dropped["mandated_chain"]["hosts"] = [h for h in dropped["mandated_chain"]["hosts"] if h != "antigravity"]
            (root / "scripts" / "ci" / "agent_guidance_budget.json").write_text(json.dumps(dropped), encoding="utf-8")
            budget_findings = self.drift.host_parity_doc_findings(root)
            self.assertIn("scripts/ci/agent_guidance_budget.json: host_skill_metadata_globs missing openbot", budget_findings)
            self.assertIn("scripts/ci/agent_guidance_budget.json: mandated_chain.hosts missing antigravity", budget_findings)

    def test_commands_components_and_normalized_env_rows(self):
        cmds = self.gen._commands(ROOT)
        names = {name for _rel, name, _line in cmds}
        self.assertTrue({"install", "doctor", "repair", "status", "uninstall"}.issubset(names), names)
        settings = (ROOT / "docs" / "reference" / "settings.md").read_text(encoding="utf-8")
        agent_ref = (ROOT / "docs" / "agents" / "reference.md").read_text(encoding="utf-8")
        self.assertIn("Default 3.14.", settings)
        self.assertNotIn("Default 3.12.", settings)
        self.assertNotIn("`components.memory` | opt-out | `true`", "\n".join(l for l in settings.splitlines() if "#L1)" in l))
        self.assertNotIn("install_options.py#L1)", agent_ref)
        self.assertIn("| --- | --- |\n", agent_ref.split("## Commands", 1)[1])
        self.assertNotIn("| --- | --- | --- |\n", agent_ref.split("## Commands", 1)[1])
        env_by_name = {row["name"]: row for row in self.gen.load_env_entries(ROOT)}
        for name in ("CE_HOOKS_DISABLED", "CHAOS_ENGINE_PROJECT_ROOT", "CHAOS_ENGINE_TRACE", "CHAOS_ENGINE_EXTERNAL_BRAIN"):
            row = env_by_name[name]
            for field in ("class", "type", "default", "values", "optin", "effect", "read_at", "since"):
                self.assertIn(field, row, f"{name} missing {field}")
            self.assertIn(row["optin"], {"opt-in", "opt-out", "value"}, name)
            self.assertTrue(row["read_at"], name)
        self.assertEqual([], self.gen._line_ref_failures(ROOT, "docs/agents/reference.md", "[ext](https://example.com/a#L999)\n"))

    def test_human_tree_has_nine_mermaid_diagrams(self):
        text = []
        for path in (ROOT / "docs").rglob("*.md"):
            text.append(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual("".join(text).count("```mermaid"), 9)
        self.assertEqual([], self.drift.mermaid_findings(ROOT))

    def test_agent_reference_is_dense_and_small(self):
        text = (ROOT / "docs/agents/reference.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.encode("utf-8")), 32 * 1024)
        self.assertNotIn("```mermaid", text)
        self.assertNotIn("![", text)
        self.assertIn("[owner](", text)

    def test_ghost_findings_scans_inline_and_fenced_blocks(self):
        import tempfile

        guidance = load("validate_agent_guidance_under_test", "scripts/ci/validate_agent_guidance.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "skills" / "demo").mkdir(parents=True)
            (root / "scripts" / "ci").mkdir(parents=True)
            (root / "skills" / "chaos-engine").mkdir(parents=True)
            (root / "scripts" / "ci" / "real.py").write_text("# ok\n", encoding="utf-8")
            (root / "skills" / "demo" / "SKILL.md").write_text(
                "\n".join(
                    [
                        "Use `scripts/ci/real.py` and `chaos-engine/missing_inline.py`.",
                        "```bash",
                        "python3 scripts/ci/missing_plain.py",
                        "$ python3 chaos-engine/missing_prompt.py",
                        "python3 \\",
                        "  scripts/ci/missing_continued.py",
                        "# python3 scripts/ci/ignored_comment.py",
                        "```",
                        "~~~sh",
                        "$ python3 scripts/ci/missing_tilde.py",
                        "~~~",
                        "`scripts/ci/external_inline.py` <!-- external-example -->",
                        "```bash repo-only",
                        "python3 scripts/ci/ignored_block.py",
                        "```",
                        "```bash",
                        "$ python3 scripts/ci/ignored_line.py # external-example",
                        "python3 scripts/ci/real.py",
                        "```",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            found = guidance.ghost_findings(root)
        self.assertEqual(
            [
                "ghost path: skills/demo/SKILL.md:1: chaos-engine/missing_inline.py",
                "ghost path: skills/demo/SKILL.md:3: scripts/ci/missing_plain.py",
                "ghost path: skills/demo/SKILL.md:4: chaos-engine/missing_prompt.py",
                "ghost path: skills/demo/SKILL.md:5: scripts/ci/missing_continued.py",
                "ghost path: skills/demo/SKILL.md:10: scripts/ci/missing_tilde.py",
            ],
            found,
        )

    def test_scan_env_reads_skips_venv_and_external_symlinks(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as ext:
            root = Path(temporary)
            (root / ".venv" / "bin").mkdir(parents=True)
            ext_py = Path(ext) / "ext.py"
            ext_py.write_text('import os\nos.environ.get("CHAOS_ENGINE_EXT_ONLY")\n', encoding="utf-8")
            try:
                os.symlink(ext_py, root / ".venv" / "bin" / "python.py")
                os.symlink(ext_py, root / "dangling_ext.py")
            except (OSError, NotImplementedError):
                self.skipTest("symlinks unavailable")
            (root / ".venv" / "lib.py").write_text('import os\nos.environ.get("CHAOS_ENGINE_VENV_ONLY")\n', encoding="utf-8")
            found = self.drift.scan_env_reads(root)
        self.assertEqual({}, found)

    def test_1028_nested_subparsers_fence_and_parity_type_guards(self):
        import tempfile

        cmds = [name for _rel, name, _line in self.gen._commands(ROOT)]
        self.assertEqual(len(cmds), len(set(cmds)), f"duplicate command names: {cmds}")
        self.assertIn("cache status", cmds)
        self.assertIn("config show", cmds)
        self.assertEqual(
            set(),
            self.drift._heading_slugs("# Real\n```md\n# Inside\n```\n# !\n"),
            msg="",
        ) if False else None
        slugs = self.drift._heading_slugs("# Real\n```md\n# Inside\n```\n# !\n")
        self.assertEqual({"real"}, slugs)
        hygiene = load("check_repo_hygiene_1028", "scripts/ci/check_repo_hygiene.py")
        # Inline triple-backtick span must not open a fence
        self.assertEqual((False, None), hygiene._step_fence("Use ```code``` inline.", None))
        self.assertEqual((True, ("`", 3)), hygiene._step_fence("```python", None))
        self.assertEqual((True, None), hygiene._step_fence("```", ("`", 3)))
        # Non-comment preference + line is None in _resolve_split_site
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            (r / "mod.py").write_text("# SYM comment\nSYM = 1\n", encoding="utf-8")
            self.assertEqual(("mod.py", 2), self.gen._resolve_split_site("mod.py", None, "SYM", root=r))
            # Invalid JSON and non-list/non-str hosts in parity & budget files
            ci = r / "scripts" / "ci"
            ci.mkdir(parents=True)
            (ci / "agent_harness_parity.json").write_text("{bad", encoding="utf-8")
            self.assertTrue(any("unreadable" in x for x in self.drift.host_parity_doc_findings(r)))
            (ci / "agent_harness_parity.json").write_text('{"hosts": ["claude", 1]}', encoding="utf-8")
            self.assertTrue(any("list of strings" in x for x in self.drift.host_parity_doc_findings(r)))
            (ci / "agent_harness_parity.json").write_text('{"hosts": ["codex"]}', encoding="utf-8")
            (r / "docs" / "install.md").parent.mkdir(parents=True, exist_ok=True)
            (r / "docs" / "install.md").write_text("codex\n", encoding="utf-8")
            (r / "docs" / "guides").mkdir(parents=True, exist_ok=True)
            (r / "docs" / "guides" / "architecture.md").write_text("codex\n", encoding="utf-8")
            (r / "README.md").write_text("codex\n", encoding="utf-8")
            (r / "llms.txt").write_text("codex\n", encoding="utf-8")
            (ci / "agent_guidance_budget.json").write_text('{"host_skill_metadata_globs": [], "mandated_chain": {"hosts": "bad"}}', encoding="utf-8")
            bf = self.drift.host_parity_doc_findings(r)
            self.assertTrue(any("must be an object" in x for x in bf), bf)
            self.assertTrue(any("must be a list of strings" in x for x in bf), bf)
            # include_untracked=False default skips untracked files
            import subprocess
            subprocess.run(["git", "init", "-q"], cwd=r, check=True)
            (r / "untracked.py").write_text("x = 1\n", encoding="utf-8")
            self.assertNotIn("untracked.py", hygiene._census_paths(r))


if __name__ == "__main__":
    unittest.main()
