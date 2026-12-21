"""Regressions for cross-OS / cross-provider shared-brain and user-overlay fixes."""

from __future__ import annotations

import json
import os
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))

from hooks import lifecycle, retrieve_justification  # noqa: E402
from runtime import (  # noqa: E402
    brain_bridge,
    domain_dsl,
    domain_layers,
    domain_technology,
    domain_vault,
    skill_brain_index,
    user_overlay,
)

class SharedBrainHarnessLessonsTests(unittest.TestCase):
    def test_scratch_edit_exempts_brain_dir_even_when_project_is_dot_gemini(self) -> None:
        with _TD() as tmp:
            gemini_root = Path(tmp) / ".gemini"
            scratch = gemini_root / "antigravity-cli" / "brain" / "sess-1" / "scratch" / "plan.md"
            scratch.parent.mkdir(parents=True)
            scratch.write_text("# Plan\n", encoding="utf-8")
            self.assertTrue(retrieve_justification._scratch_edit(gemini_root, {"Path": str(scratch)}))

    def test_external_overlay_does_not_crash_promoted_or_pre_code_brief(self) -> None:
        with _TD() as tmp:
            base = Path(tmp)
            proj = base / "repo"
            proj.mkdir()
            (proj / "app.py").write_text("def hello():\n    return 'ok'\n", encoding="utf-8")
            ext_vault = base / "external-shared-vault"
            skill_md = ext_vault / "skills" / "shared-po" / "SKILL.md"
            skill_md.parent.mkdir(parents=True)
            skill_md.write_text("---\nname: shared-po\ndescription: shared\n---\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_OVERLAY": str(ext_vault)}):
                promoted = user_overlay._promoted(proj)
                self.assertEqual([skill_md.as_posix()], promoted)
                brief = domain_dsl.pre_code_brief(proj, "app")
                self.assertIn(skill_md.as_posix(), brief["resident_po_skills"])

    def test_entry_lines_skips_tech_walk_and_includes_user_scope_markers(self) -> None:
        with _TD() as tmp:
            base = Path(tmp)
            proj = base / "repo"
            proj.mkdir()
            fake_home = base / "home"
            (proj / ".chaos-engine-user" / "instructions").mkdir(parents=True)
            (proj / ".chaos-engine-user" / "instructions" / "local.md").write_text(
                "marker: local-brain=/tmp/local\n", encoding="utf-8"
            )
            u_inst = fake_home / ".config" / "chaos-engine" / "user-overlay" / "instructions"
            u_inst.mkdir(parents=True)
            (u_inst / "shared.md").write_text("marker: shared-brain=/tmp/shared\n", encoding="utf-8")
            (proj / ".chaos-engine-user" / "wiki").mkdir(parents=True)
            (proj / ".chaos-engine-user" / "wiki" / "index.md").write_text("# Index\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(fake_home)}), mock.patch.object(
                domain_technology,
                "technology_drift_status",
                side_effect=AssertionError("entry_lines must not walk manifests"),
            ):
                lines = user_overlay.entry_lines(proj)
            self.assertIn("overlay-instruction: marker: local-brain=/tmp/local", lines)
            self.assertIn("overlay-instruction: marker: shared-brain=/tmp/shared", lines)

    def test_write_pointer_excludes_agents_readme_from_git_status(self) -> None:
        with _TD() as tmp:
            proj = Path(tmp) / "repo"
            (proj / ".git" / "info").mkdir(parents=True)
            (proj / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
            sm = proj / ".chaos-engine-user" / "skills" / "demo-po" / "SKILL.md"
            sm.parent.mkdir(parents=True)
            sm.write_text("---\nname: demo-po\ndescription: demo\n---\n", encoding="utf-8")
            user_overlay.write_pointer(proj)
            exclude_txt = (proj / ".git" / "info" / "exclude").read_text(encoding="utf-8")
            self.assertIn(".agents/skills/README.md", exclude_txt.splitlines())

    def test_session_start_context_surfaces_overlay_marker_within_budget(self) -> None:
        with _TD() as tmp:
            base = Path(tmp)
            proj = base / "repo"
            proj.mkdir()
            fake_home = base / "home"
            inst = proj / ".chaos-engine-user" / "instructions"
            inst.mkdir(parents=True)
            (inst / "shared.md").write_text("marker: shared-brain=/data/org-shared-brain\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(fake_home)}):
                out = lifecycle.session_start_context(None, "SessionStart", project=proj)
            self.assertIn("overlay-instruction: marker: shared-brain=/data/org-shared-brain", out)
            self.assertLessEqual(len(out.encode("utf-8")), lifecycle.SESSION_START_MAX_BYTES)

    def test_brain_bridge_map_honors_project_flag(self) -> None:
        with _TD() as tmp:
            base = Path(tmp)
            cwd_dir = base / "cwd_dir"
            target = base / "target_repo"
            cwd_dir.mkdir()
            (target / "graphify-out").mkdir(parents=True)
            (target / "graphify-out" / "graph.json").write_text(
                json.dumps({"nodes": [{"id": "n1", "label": "Foo"}], "edges": []}), encoding="utf-8"
            )
            old_cwd = Path.cwd()
            try:
                os.chdir(cwd_dir)
                rc = brain_bridge.main(["map", "--project", str(target)])
            finally:
                os.chdir(old_cwd)
            self.assertEqual(0, rc)
            self.assertTrue((target / ".chaos-engine-state" / "brain-map.md").is_file())
            self.assertFalse((cwd_dir / ".chaos-engine-state" / "brain-map.md").exists())

    def test_tech_prunes_fixtures_layers_accepts_additive_spec_and_lint_skips_tech(self) -> None:
        with _TD() as tmp:
            proj = Path(tmp) / "repo"
            proj.mkdir()
            (proj / "pyproject.toml").write_text("[project]\nname='real'\ndependencies=['numpy>=1.24']\n", encoding="utf-8")
            fix = proj / "tests" / "fixtures" / "sample"
            fix.mkdir(parents=True)
            (fix / "package.json").write_text('{"dependencies":{"left-pad":"1.3.0"}}', encoding="utf-8")
            ev = proj / "evals" / "live-tasks" / "t1"
            ev.mkdir(parents=True)
            (ev / "pyproject.toml").write_text("[project]\nname='eval'\ndependencies=['fastapi']\n", encoding="utf-8")

            manifests = [p.relative_to(proj).as_posix() for p in domain_technology._scan_manifest_paths(proj)]
            self.assertEqual(["pyproject.toml"], manifests)

            # Additive context in dsl/spec.json (and traversal attempt rejected)
            (proj / "android-app").mkdir()
            (proj / "android-app" / "Main.java").write_text("public class Main {}", encoding="utf-8")
            spec_p = proj / ".chaos-engine-user" / "wiki" / "dsl" / "spec.json"
            spec_p.parent.mkdir(parents=True)
            spec_p.write_text(
                json.dumps({
                    "contexts": [
                        {"id": "android-app", "path": "android-app", "scope_summary": "Android client"},
                        {"id": "escape", "path": "../outside", "scope_summary": "Must be ignored"},
                    ]
                }),
                encoding="utf-8",
            )
            ctx_ids = [c["id"] for c in domain_layers.discover_contexts(proj)["bounded_contexts"]]
            self.assertIn("android-app", ctx_ids)
            self.assertNotIn("escape", ctx_ids)

            # Vault lint does not flag boilerplate technology cards as near-duplicates
            tech_dir = proj / ".chaos-engine-user" / "wiki" / "technology" / "dev"
            tech_dir.mkdir(parents=True)
            (proj / ".chaos-engine-user" / "wiki" / "index.md").write_text("# Index\n", encoding="utf-8")
            for slug in ("pkg-a", "pkg-b"):
                (tech_dir / f"{slug}.md").write_text(
                    "---\n"
                    f"title: {slug}\n"
                    "type: concept\n"
                    "tags: [\"tech\"]\n"
                    "sources: [\"pom.xml\"]\n"
                    "updated_at: 2026-12-17\n"
                    "verified_by: test\n"
                    "status: active\n"
                    "---\n\n"
                    "# Shared boilerplate\n\n"
                    "Identical generated technology curriculum checklist body with more than ten words for shingle overlap.\n\n"
                    "[[index]] [[technology/dev/pkg-a]]\n",
                    encoding="utf-8",
                )
            findings = domain_vault.lint(proj)
            self.assertFalse(any(f["code"] == "near-duplicate" for f in findings), findings)

    def test_skill_brain_index_discovers_user_overlay_skills_and_skips_drafts(self) -> None:
        with _TD() as tmp:
            base = Path(tmp)
            proj = base / "repo"
            proj.mkdir()
            fake_home = base / "home"
            promoted = proj / ".chaos-engine-user" / "skills" / "custom-po" / "SKILL.md"
            promoted.parent.mkdir(parents=True)
            promoted.write_text("---\nname: custom-po\ndescription: Custom PO skill\n---\n", encoding="utf-8")
            draft = proj / ".chaos-engine-user" / "skills" / "_drafts" / "draft-po" / "SKILL.md"
            draft.parent.mkdir(parents=True)
            draft.write_text("---\nname: draft-po\ndescription: Draft\n---\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"CHAOS_ENGINE_USER_HOME": str(fake_home)}):
                _c, _d, entries, _sig = skill_brain_index._collect_skill_entries(proj)
            slugs = {e["slug"] for e in entries}
            self.assertIn("custom-po", slugs)
            self.assertNotIn("draft-po", slugs)

    def test_brain_creation_skill_reference_is_abstract_and_indexed(self) -> None:
        ref_rel = "skills/explore/references/shared-multi-repo-brain.md"
        ref_path = HARNESS / ref_rel
        self.assertTrue(ref_path.is_file())
        explore_skill = (HARNESS / "skills" / "explore" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("references/shared-multi-repo-brain.md", explore_skill)

        index_data = json.loads((HARNESS / "manifests" / "harness-index.json").read_text(encoding="utf-8"))
        refs = [r for r in index_data.get("references", []) if r.get("path") == ref_rel]
        self.assertEqual(1, len(refs), f"missing {ref_rel} in harness-index.json")
        self.assertEqual("skill-reference", refs[0].get("kind"))
        self.assertEqual("explore", refs[0].get("parent_skill"))

        repo_specific_tokens = ("automatest", "shafthq", "chaos-cut", "chaos-pocket", "hrsd")
        for skill_file in (
            ref_path,
            HARNESS / "skills" / "explore" / "SKILL.md",
            HARNESS / "skills" / "brain-retrieval" / "SKILL.md",
        ):
            lowered = skill_file.read_text(encoding="utf-8").casefold()
            for token in repo_specific_tokens:
                self.assertNotIn(token, lowered, f"{skill_file} must stay repo-agnostic (found {token!r})")

    def test_tech_covers_models_house_standards_docker_compose_and_tools(self) -> None:
        # assert-justified: replaced 16 repetitive asserts with exact dict/set subset checks covering all same keys
        with _TD() as tmp:
            p = Path(tmp) / "r"
            (p / ".github" / "workflows").mkdir(parents=True)
            (p / "evals" / "synthetic").mkdir(parents=True)
            for rel, txt in {
                "evals/synthetic/package.json": '{"dependencies":{"fake":"1.0.0"}}',
                "Dockerfile": "FROM --platform=linux/amd64 registry:5000/org/app:1.2\nFROM scratch\n",
                "docker-compose.yml": "services:\n  db:\n    image: ${DB_IMG}\n  api:\n    image: ghcr.io/org/api@sha256:abc123\n",
                "package.json": '{"engines":{"node":">=22","npm":">=10"},"packageManager":"pnpm@9.0.0"}',
                "pyproject.toml": '[build-system]\nrequires=["hatchling>=1.25"]\n',
                ".github/workflows/ci.yml": "with:\n  python-version: '3.14'\n",
                "house-standards.json": '{"media":{"ffmpeg":"7.1","model":"yunet","enabled":true,"version":true}}',
                "models.lock.json": '{"whisper":{"sha256":123456789012345},"tools":{"rhubarb":"1.14.0","ok":false}}',
                "tool-versions.txt": "# c\nnode 22.1.0\n",
                "versions.json": '{"remotion":"4.0.0","flag":true}',
            }.items():
                (p / rel).write_text(txt, encoding="utf-8")
            deps = {(d["ecosystem"], d["dependency"]): d["version"] for d in domain_technology.discover_technology(p)["dependencies"]}
            exp = {("docker","app"):"1.2",("docker","api"):"sha256:abc123",("docker","scratch"):"n/a",("node","pnpm"):"9.0.0",("python","hatchling"):">=1.25",("tool","python"):"3.14",("tool","ffmpeg"):"7.1",("model","yunet"):"declared",("model","whisper"):"123456789012",("tool","rhubarb"):"1.14.0",("tool","node"):"22.1.0",("tool","remotion"):"4.0.0"}
            self.assertEqual(exp, {k: deps.get(k) for k in exp})
            self.assertEqual(set(), {("node","fake"),("tool","media"),("tool","ok"),("tool","flag")} & set(deps))

if __name__ == "__main__":
    unittest.main()
