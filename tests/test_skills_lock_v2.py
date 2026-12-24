import io
import json
import os
import stat
import tarfile
import tempfile
import unittest
from pathlib import Path

from harness.runtime import skill_forge, skills_lock_v2


class SkillsLockV2Tests(unittest.TestCase):
    def test_upstream_computed_hash_vectors(self) -> None:
        self.assertEqual(
            skills_lock_v2.hash_skill_entries([]),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        self.assertEqual(
            skills_lock_v2.hash_skill_entries([("SKILL.md", b"# hi\r\n")]),
            "93c36952d8843b33e68ae970ebabcc03e1687c9bb0dd1ecaf357060318952f55",
        )
        self.assertEqual(
            skills_lock_v2.hash_skill_entries([("docs/b.md", b"b\n"), ("SKILL.md", b"a\r\n")]),
            "b22c4d22aa319d2924312fa18fcbfedc88fa89c74dbd8f298c683e1caf7b7f24",
        )

    def test_commit_cooldown_blocks_backdated_and_unpinned_commits(self) -> None:
        bad_pin = skills_lock_v2.evaluate_commit_cooldown(
            "main",
            author_commit_epoch_s=1_000,
            verified_epoch_s=1_000,
            now_epoch_s=9_000,
            min_age_minutes=60,
        )
        self.assertFalse(bad_pin["ok"])
        self.assertEqual(bad_pin["code"], "SKILLS_UNPINNED_COMMIT")

        sha = "248fea646fa7fdc2ebee05b7c083550047bc884b"
        unverified = skills_lock_v2.evaluate_commit_cooldown(
            sha,
            author_commit_epoch_s=1_000,
            verified_epoch_s=None,
            now_epoch_s=9_000,
            min_age_minutes=30,
        )
        self.assertFalse(unverified["ok"])
        self.assertEqual(unverified["code"], "SKILLS_COMMIT_UNVERIFIED")

        backdated = skills_lock_v2.evaluate_commit_cooldown(
            sha,
            author_commit_epoch_s=1_000,
            verified_epoch_s=10_000,
            now_epoch_s=10_500,
            min_age_minutes=30,
        )
        self.assertFalse(backdated["ok"])
        self.assertEqual(backdated["code"], "SKILLS_COMMIT_AGE_BLOCKED")

        mature = skills_lock_v2.evaluate_commit_cooldown(
            sha,
            author_commit_epoch_s=1_000,
            verified_epoch_s=10_000,
            now_epoch_s=12_000,
            min_age_minutes=30,
        )
        self.assertTrue(mature["ok"])

    def test_lock_reconcile_wellknown_and_exec_bit_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / ".agents/skills/demo-skill"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo testing skill\n---\n", encoding="utf-8")
            (sdir / "metadata.json").write_text('{"ignored": true}', encoding="utf-8")
            sha = "248fea646fa7fdc2ebee05b7c083550047bc884b"
            skills_lock_v2.write_skills_lock_v2(root, source="AutomatestHQ/chaos-engine", source_type="github", commit=sha)
            rec = skills_lock_v2.reconcile_skills_lock_v2(root)
            self.assertTrue(rec["ok"])
            self.assertTrue(rec["telemetry_disabled"])
            self.assertEqual(rec["entries"]["demo-skill"]["status"], "tracked")

            wk = skills_lock_v2.emit_wellknown_index_v2([sdir])
            self.assertEqual(wk["$schema"], skills_lock_v2.DISCOVERY_SCHEMA_V2)
            self.assertEqual(wk["skills"][0]["name"], "demo-skill")

            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                info = tarfile.TarInfo("scripts/run.sh")
                payload = b"#!/bin/sh\necho ok\n"
                info.size = len(payload)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(payload))
            out_dir = root / "unpacked"
            files = skills_lock_v2.extract_wellknown_archive_safe(buf.getvalue(), out_dir)
            self.assertEqual(files, ["scripts/run.sh"])
            mode = stat.S_IMODE(os.stat(out_dir / "scripts/run.sh").st_mode)
            self.assertEqual(mode, 0o755)

            bad = io.BytesIO()
            with tarfile.open(fileobj=bad, mode="w:gz") as tf:
                info = tarfile.TarInfo("../escape.sh")
                info.size = 2
                tf.addfile(info, io.BytesIO(b"hi"))
            with self.assertRaises(ValueError):
                skills_lock_v2.extract_wellknown_archive_safe(bad.getvalue(), out_dir)

    def test_reconcile_rejects_traversal_slug_and_case_normalized_source_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sdir = root / ".agents/skills/demo-skill"
            sdir.mkdir(parents=True)
            (sdir / "SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo\n---\n", encoding="utf-8")
            h = skills_lock_v2.compute_skill_folder_hash_v2(sdir, boundary_root=root / ".agents/skills")
            (root / "skills-lock.json").write_text(json.dumps({
                "version": 2,
                "skills": {
                    "../../..": {"source": "x", "sourceType": "local", "computedHash": h},
                    "demo-skill": {"source": "AutomatestHQ/x", "sourceType": "GitHub", "commit": "not-a-sha", "computedHash": h},
                },
            }), encoding="utf-8")
            rec = skills_lock_v2.reconcile_skills_lock_v2(root)
            self.assertFalse(rec["ok"])
            self.assertEqual(rec["entries"]["../../.."]["status"], "invalid_slug")
            self.assertFalse(rec["entries"]["demo-skill"]["pin_ok"])
            self.assertEqual(rec["entries"]["demo-skill"]["status"], "modified")
            outside = root / "outside"
            outside.mkdir()
            with self.assertRaises(ValueError):
                skills_lock_v2.collect_skill_folder_entries(outside, boundary_root=root / ".agents/skills")

    def test_marketplace_lists_all_live_skills_without_duplicates(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        doc = json.loads((repo_root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        core = next(p for p in doc["plugins"] if p["name"] == "chaos-engine-core")
        addons = next(p for p in doc["plugins"] if p["name"] == "chaos-engine-addons")
        live_core = sorted(f"./{p.name}" for p in (repo_root / "harness/skills").iterdir() if (p / "SKILL.md").is_file())
        live_addons = sorted(f"./{p.name}" for p in (repo_root / "addons").iterdir() if (p / "SKILL.md").is_file())
        self.assertEqual(core["skills"], live_core)
        self.assertIn("./chaos-brain", core["skills"])
        self.assertEqual(addons["skills"], live_addons)
        self.assertEqual(len(core["skills"]), len(set(core["skills"])))

    def test_cli_find_and_wellknown(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        hits = skills_lock_v2.find_capabilities_offline("distill lint external skill", repo_root)
        self.assertTrue(any(h["slug"] == "skill-forge" for h in hits))
        self.assertEqual(skill_forge.main(["--root", str(repo_root), "find", "security", "audit"]), 0)
        self.assertEqual(skill_forge.main(["--root", str(repo_root), "well-known"]), 0)


if __name__ == "__main__":
    unittest.main()
