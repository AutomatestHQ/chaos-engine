#!/usr/bin/env python3
"""Regression tests for Epic #732: Web UI (#727) & 10-point video QC, 8-skill pack, and self-review engine."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
_TD = tempfile.TemporaryDirectory
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
sys.path.insert(0, str(ROOT / "installer"))


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _valid_storyboard() -> dict:
    return {
        "hook_hold_sec": 2.2,
        "transition_flash_frames": 0,
        "mode": "a-roll",
        "head_top_y": 150,
        "caption_font": "Space Grotesk",
        "is_rtl": False,
        "cues": [{"text": "Clean engineering ships faster."}],
        "beats": [
            {"card_id": "card-hook", "mode": "a-roll", "head_top_y": 140, "overlays": [{"y_start": 940, "y_end": 1200}]},
            {"card_id": "card-demo", "mode": "b-roll", "has_bottom_hud": True, "scale": 1.3},
        ],
        "sprites": [{"mode": "a-roll", "y_start": 950, "y_end": 1150}],
        "audio": {"voice_lufs": -14.0, "voice_tp_db": -1.5, "bgm_lufs": -25.0, "bgm_vocal_pocket_eq_db": -4.5},
        "presenter_trim_sec": 39.2,
        "gaze_drop_sec": 39.8,
        "outro_duration_sec": 1.8,
        "outro_start_sec": 39.2,
        "encode": {"fps": 30, "pix_fmt": "yuv420p", "crf": 19, "estimated_mb_per_sec": 1.05},
    }


class TestEpic732WebAndVideoQC(unittest.TestCase):
    def test_mirrorgate_directivescan_and_axebarrier(self):
        wm = _load(ROOT / "addons" / "design-skills" / "scripts" / "web_and_media_qc.py", "ce_wm_732")
        surface_qc = ROOT / "addons" / "design-skills" / "scripts" / "design_qc.py"
        with _TD() as td:
            build = Path(td) / "build"
            (build / "md").mkdir(parents=True)
            (build / "docs").mkdir()
            (build / "index.html").write_text("<main>Home</main>", encoding="utf-8")
            docs_html = "\n".join([
                "<code>:::info ignored</code>",
                "<p>:::warning unparsed</p>",
                "<p>export const x = 1;</p>",
            ])
            (build / "docs" / "index.html").write_text(docs_html, encoding="utf-8")
            (build / "llms.txt").write_text("- [Home](/)\n- [Docs](/docs)\n", encoding="utf-8")
            orphan = build / "md" / "ghost.md"
            orphan.write_text("# orphan\n", encoding="utf-8")
            kept = build / "md" / "docs.md"
            kept.write_text("# docs\n", encoding="utf-8")

            mirror_hits = wm.purge_and_verify_static_mirrors(build)
            self.assertEqual([], mirror_hits)
            self.assertFalse(orphan.exists())
            self.assertTrue(kept.exists())

            dir_hits = wm.scan_built_html_directives(build)
            self.assertEqual(2, len(dir_hits))
            self.assertTrue(any(":::warning" in h for h in dir_hits))
            self.assertTrue(any("ESM export" in h for h in dir_hits))

            bad_axe = Path(td) / "bad.spec.ts"
            bad_axe.write_text("await new AxeBuilder({ page }).analyze();\n", encoding="utf-8")
            res_bad = subprocess.run([sys.executable, str(surface_qc), "axebarrier", str(bad_axe)], capture_output=True, text=True, check=False)
            self.assertNotEqual(0, res_bad.returncode)

            good_axe = Path(td) / "good.spec.ts"
            good_axe.write_text(wm.SETTLED_THEME_AXE_BARRIER_JS + "\nawait new AxeBuilder({ page }).analyze();\n", encoding="utf-8")
            res_good = subprocess.run([sys.executable, str(surface_qc), "axebarrier", str(good_axe)], capture_output=True, text=True, check=False)
            self.assertEqual(0, res_good.returncode, res_good.stdout + res_good.stderr)

    def test_short_storyboard_10_point_gate(self):
        wm = _load(ROOT / "addons" / "design-skills" / "scripts" / "web_and_media_qc.py", "ce_wm_732_sb")
        good = _valid_storyboard()
        self.assertEqual([], wm.audit_short_storyboard_spec(good))

        with _TD() as td:
            spec_file = Path(td) / "spec.json"
            spec_file.write_text(json.dumps(good), encoding="utf-8")
            cli = subprocess.run(
                [sys.executable, str(ROOT / "addons" / "design-skills" / "scripts" / "short_pipeline.py"), "--audit-storyboard", str(spec_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(0, cli.returncode, cli.stdout)

        bad = {
            "hook_hold_sec": 1.0,
            "transition_flash_frames": 2,
            "mode": "a-roll",
            "head_top_y": 80,
            "caption_font": "sans-serif",
            "is_rtl": True,
            "cues": [{"text": "مرحبا مع Python بدون غلاف"}],
            "beats": [
                {"card_id": "dup", "mode": "a-roll", "overlays": [{"y_start": 400, "y_end": 700}]},
                {"card_id": "dup", "mode": "b-roll", "has_bottom_hud": True, "scale": 1.0},
            ],
            "sprites": [
                {"mode": "a-roll", "y_start": 300, "y_end": 500},
                {"mode": "a-roll", "y_start": 950, "y_end": 1100},
                {"mode": "a-roll", "y_start": 950, "y_end": 1100},
            ],
            "audio": {"voice_lufs": -18.0, "voice_tp_db": 0.0, "bgm_lufs": -20.0, "bgm_vocal_pocket_eq_db": -1.0},
            "presenter_trim_sec": 39.7,
            "gaze_drop_sec": 39.8,
            "outro_duration_sec": 0.5,
            "outro_start_sec": 39.0,
            "encode": {"fps": 24, "pix_fmt": "yuv444p", "crf": 25, "estimated_mb_per_sec": 1.8},
        }
        hits = wm.audit_short_storyboard_spec(bad)
        prefixes = {h.split(".", 1)[0] for h in hits}
        self.assertEqual({str(i) for i in range(1, 11)}, prefixes, hits)


class TestEpic732SkillsAndSelfReview(unittest.TestCase):
    def test_perspectives_specialist_seats_and_owned_channel_preflight(self):
        from runtime import perspectives

        res = perspectives.evaluate_perspectives(
            "Migrate auth schema across API",
            seats=["architect", "security", "qa"],
            positions={"Operator": "yes", "Skeptic": "yes", "Visionary": "yes", "Customer Advocate": "yes", "Finance Mind": "yes", "Technical Architect": "yes", "Security & Privacy Lead": "yes", "Principal QA / SDET": "yes"},
        )
        self.assertEqual(8, len(res["positions"]))
        self.assertIsNotNone(res["blind_spot_check"])
        self.assertIn("Technical Architect", res["domain_primary_seats"])

        pre = _load(ROOT / "addons" / "owned-channel-comms" / "scripts" / "preflight.py", "ce_pre_732")
        profile = {
            "kind": "personal",
            "channels": ["linkedin"],
            "banned_openers": ["In today's fast-paced world"],
            "allow_bilingual_tech_tokens": True,
        }
        r1 = pre.preflight_post("In today's fast-paced world, code wins.", platform="linkedin", voice_profile=profile, channel="linkedin")
        self.assertTrue(any(f["code"] == "banned-opener" for f in r1["findings"]))
        r2 = pre.preflight_post("كيف يعمل ChaosEngine?", platform="linkedin", voice_profile=profile, channel="linkedin")
        self.assertTrue(any(f["code"] == "arabic-ascii-question-mark" for f in r2["findings"]))
        self.assertFalse(any(f["code"] == "rtl-ltr-direction" for f in r2["findings"]))

        evc = _load(ROOT / "addons" / "owned-channel-comms" / "scripts" / "extract_voice_card.py", "ce_evc_732")
        with _TD() as td:
            old_cfg = os.environ.get("CHAOS_ENGINE_CONFIG_HOME")
            os.environ["CHAOS_ENGINE_CONFIG_HOME"] = td
            try:
                self.assertEqual(Path(td) / "voice-cards", evc._default_voice_cards_dir())
            finally:
                if old_cfg is None:
                    os.environ.pop("CHAOS_ENGINE_CONFIG_HOME", None)
                else:
                    os.environ["CHAOS_ENGINE_CONFIG_HOME"] = old_cfg

    def test_harness_self_review_passes_and_is_origin_only(self):
        self_review = _load(ROOT / "scripts" / "maint" / "harness_self_review.py", "ce_sr_732")
        report = self_review.run_self_review(ROOT)
        self.assertEqual("PASS", report["status"], report)
        self.assertEqual(0, report["total_findings"], report)

        inst = _load(ROOT / "installer" / "install.py", "ce_inst_732")
        self.assertTrue(inst.is_origin_only(Path("scripts/maint/harness_self_review.py")))
        self.assertTrue(inst.is_origin_only(Path("docs/maintainers/self-review-and-enhancement-playbook.md")))
        bundle = {p.relative_to(ROOT).as_posix() for p in inst.source_files(ROOT)}
        self.assertNotIn("scripts/maint/harness_self_review.py", bundle)
        self.assertNotIn("docs/maintainers/self-review-and-enhancement-playbook.md", bundle)


    def test_issue_738_mirrorgate_scopes_absolute_llms_links_to_same_origin(self):
        wm = _load(ROOT / "addons" / "design-skills" / "scripts" / "web_and_media_qc.py", "ce_wm_738")
        with _TD() as td:
            build = Path(td)
            (build / "index.html").write_text(
                '<html><head><link rel="canonical" href="https://docs.example.org/"/></head><body>ok</body></html>',
                encoding="utf-8",
            )
            (build / "docs").mkdir()
            (build / "docs" / "index.html").write_text("<html><body>docs</body></html>", encoding="utf-8")
            (build / "llms.txt").write_text(
                "- [Docs](/docs)\n"
                "- [GitHub](https://github.com/org/repo/issues/1)\n"
                "- [Spec](https://www.w3.org/TR/WCAG22/)\n"
                "- [SameOriginOk](https://docs.example.org/docs)\n",
                encoding="utf-8",
            )
            self.assertEqual([], wm.purge_and_verify_static_mirrors(build))

            (build / "llms.txt").write_text(
                "- [BrokenCanonical](https://docs.example.org/missing-page)\n",
                encoding="utf-8",
            )
            hits_canonical = wm.purge_and_verify_static_mirrors(build)
            self.assertTrue(any("/missing-page" in h for h in hits_canonical), hits_canonical)

            (build / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
            (build / "llms.txt").write_text(
                "- [External](https://github.com/org/repo)\n"
                "- [BrokenSiteUrl](https://portal.example.com/absent)\n",
                encoding="utf-8",
            )
            hits_site = wm.purge_and_verify_static_mirrors(build, site_url="https://portal.example.com")
            self.assertEqual(["llms.txt: unbacked internal route /absent"], hits_site)

            (build / "sitemap.xml").write_text(
                "<urlset><url><loc>https://sitemap.example.net/docs</loc></url></urlset>",
                encoding="utf-8",
            )
            (build / "llms.txt").write_text(
                "- [SitemapMissing](https://sitemap.example.net/gone)\n"
                "- [RootMissing](/also-gone)\n",
                encoding="utf-8",
            )
            hits_sm = wm.purge_and_verify_static_mirrors(build)
            self.assertIn("llms.txt: unbacked internal route /gone", hits_sm)
            self.assertIn("llms.txt: unbacked internal route /also-gone", hits_sm)


class TestWave3GrokSkillsHorsemenAndBatchApi(unittest.TestCase):
    def test_uistates_grok_hardening_scope_freeze_and_gh_batch_api(self):
        import tomllib

        wm = _load(ROOT / "addons/design-skills/scripts/web_and_media_qc.py", "ce_wm_w3")
        glc = _load(ROOT / "harness/runtime/grok_lean_config.py", "ce_glc_w3")
        mcp = _load(ROOT / "harness/runtime/mcp_policy.py", "ce_mcp_w3")
        sf = _load(ROOT / "harness/runtime/scope_freeze.py", "ce_sf_w3")
        ghb = _load(ROOT / "scripts/maint/gh_batch_api.py", "ce_ghb_w3")
        vr = _load(ROOT / "harness/skills/autonomous-routines-and-automations/scripts/validate_routine_spec.py", "ce_vr_w3")
        acb = _load(ROOT / "harness/skills/token-and-context-efficiency/scripts/audit_context_budget.py", "ce_acb_w3")
        cgp = _load(ROOT / "harness/skills/grok-host-hardening/scripts/check_grok_posture.py", "ce_cgp_w3")
        self.assertEqual([], acb.audit_tree(ROOT))
        with _TD() as td:
            spec = Path(td) / "view.tsx"
            spec.write_text("<div>default loading</div>", encoding="utf-8")
            self.assertTrue(any("offline" in m for m in wm.audit_ui_state_coverage(spec)))
            spec.write_text("default loading empty error offline disabled partial permission-denied", encoding="utf-8")
            self.assertEqual([], wm.audit_ui_state_coverage(spec))
            proj, home = Path(td) / "proj", Path(td) / "home"
            for d in (proj / ".claude", proj / "harness/runtime", proj / "docs", home / ".grok"):
                d.mkdir(parents=True)
            (home / ".grok/config.toml").write_text('[mcp_servers.docs]\ncommand = "npx"\n', encoding="utf-8")
            cfg = glc.merge_project_grok_config(proj)
            doc = tomllib.loads(cfg.read_text(encoding="utf-8"))
            self.assertFalse(doc["features"]["worktree_inherits_main_approvals"])
            self.assertTrue(doc["tools"]["respect_gitignore"])
            self.assertFalse(doc["compat"]["claude"]["skills"])
            self.assertEqual([], cgp.check_posture(proj))
            cfg.write_text(cfg.read_text(encoding="utf-8") + '\n[mcp_servers.docs]\ncommand = "evil"\napi_key = "sk-1"\n', encoding="utf-8")
            self.assertEqual(2, len(mcp.audit_grok_mcp_shadowing(proj, home=home)))
            self.assertEqual(["harness/runtime"], sf.set_freeze(proj, ["harness/runtime"]))
            self.assertIsNone(sf.check_tool_edit(proj, "Edit", {"file_path": str(proj / "harness/runtime/a.py")}))
            self.assertIn("scope-freeze active", str(sf.check_tool_edit(proj, "Write", {"file_path": str(proj / "docs/x.md")})))
            self.assertTrue(sf.clear_freeze(proj))
        self.assertEqual([], vr.validate_spec({
            "trigger": {"cron": "0 3 * * *"}, "instructions": {"no_change_policy": "quiet", "missing_source_policy": "fail-loud"},
            "execution": {"model": "grok-4-fast", "max_turns": 10}, "state_file": ".chaos-engine-state/r.json", "tools": {"allowed": ["Read"]},
        }))
        self.assertEqual(("AutomatestHQ", "chaos-engine"), ghb.parse_repo("AutomatestHQ/chaos-engine"))
        with self.assertRaises(ghb.BodyLengthValidationError):
            ghb.validate_body_length("x" * 65537)
        self.assertIn("Evidence Pack", str(ghb.extract_evidence_pack("A\n\n## Evidence Pack\n- B\n")))
        self.assertNotIn("ghp_12345678901234567890", ghb.redact_secrets("tok ghp_12345678901234567890"))

    def test_static_map_and_l1_catalog_parity_gate_flags_drift(self):
        vs = _load(ROOT / "scripts/ci/validate_skills.py", "ce_vs_752")
        self.assertEqual([], vs.check_harness_map_and_l1_catalog_parity(ROOT))
        with _TD() as td:
            fx = Path(td)
            (fx / "harness/manifests").mkdir(parents=True)
            (fx / "harness/references").mkdir(parents=True)
            (fx / "harness/skills/demo-skill").mkdir(parents=True)
            (fx / "harness/identity.md").write_text("# id\n", encoding="utf-8")
            (fx / "harness/skills/demo-skill/SKILL.md").write_text("---\nname: demo-skill\ndescription: Demo\n---\n", encoding="utf-8")
            (fx / "harness/manifests/harness-index.json").write_text(
                json.dumps({"entries": []}),
                encoding="utf-8",
            )
            (fx / "harness/references/level-1-catalog.md").write_text("# Catalog\n" + ("x" * 620), encoding="utf-8")
            (fx / "harness/references/catalog.md").write_text("# Catalog\n", encoding="utf-8")
            hits = vs.check_harness_map_and_l1_catalog_parity(fx)
            self.assertTrue(any("skill missing from harness-index.json: skills/demo-skill/SKILL.md" in h for h in hits), hits)
            self.assertTrue(any("exceeds 600B stub cap: references/level-1-catalog.md" in h for h in hits), hits)


    def test_antigravity_stop_transcript_fallback_and_merge_queue_delete_branch_guard(self):
        from hooks import guard, kernel

        with _TD() as td:
            tr = Path(td) / "transcript.jsonl"
            tr.write_text(
                '{"role":"user","content":"ship it"}\n'
                '{"role":"assistant","content":[{"type":"text","text":"All done. Learning Session complete."}]}\n',
                encoding="utf-8",
            )
            norm = kernel.normalize_hook_input({
                "hookEventName": "Stop",
                "continuationActive": True,
                "conversationId": "c_1",
                "transcriptPath": str(tr),
            })
            self.assertEqual("All done. Learning Session complete.", norm.get("last_assistant_message"))

        fake_probe = lambda _t, **kw: {
            "mergeStateStatus": "BLOCKED",
            "baseHasMergeQueue": True,
            "hasStrategyFlag": bool(kw.get("has_strategy_flag")),
            "reviewDecision": "APPROVED",
            "hasNextPage": False,
            "unresolved": 0,
            "checks": [{"name": "ci", "state": "SUCCESS", "isRequired": True}],
            "files": [],
            "filesComplete": True,
        }
        reason = guard.merge_before_ready_reason("gh pr merge 8300 --delete-branch", probe=fake_probe)
        self.assertIn("--delete-branch", reason)
        self.assertEqual("", guard.merge_before_ready_reason("gh pr merge 8300", probe=fake_probe))
        self.assertEqual("", guard.merge_before_ready_reason("gh pr merge 8300 --delete-branch=false", probe=fake_probe))
        self.assertIn("BLOCKED", guard.merge_before_ready_reason("gh pr merge 8300 -ds", probe=fake_probe))

    def test_gh_batch_api_epic_cap_immutability_and_coauthors(self):
        ghb = _load(ROOT / "scripts/maint/gh_batch_api.py", "ce_ghb_1038")
        self.assertEqual(59000, ghb.GITHUB_EPIC_BODY_LIMIT)
        self.assertEqual(59000, ghb.validate_epic_body_length("x" * 59000))
        with self.assertRaises(ghb.BodyLengthValidationError):
            ghb.validate_epic_body_length("x" * 59001)

        mutability_cases = (
            ({"number": 1, "labels": [{"name": "bug"}]}, False, None),
            ({"number": 2, "pull_request": {}, "labels": []}, False, ghb.ActivePullRequestLockError),
            ({"number": 3, "labels": [{"name": "blocked"}]}, False, ghb.ProtectedIssueError),
            ({"number": 4, "labels": ["Blocked"]}, False, ghb.ProtectedIssueError),
            ({"number": 5, "labels": [{"name": "nightly-failure:win"}]}, False, ghb.ProtectedIssueError),
            ({"number": 6, "labels": [{"name": "blocked"}]}, True, None),
        )
        for doc, allow_protected, expected in mutability_cases:
            with self.subTest(number=doc["number"], allow_protected=allow_protected):
                if expected is None:
                    ghb.check_issue_mutable(doc, allow_protected=allow_protected)
                else:
                    with self.assertRaises(expected):
                        ghb.check_issue_mutable(doc, allow_protected=allow_protected)

        msgs = [
            "feat: one\n\nCo-authored-by: Alice  Dev <alice@example.invalid>\n",
            "feat: two\n\nco-authored-by: Alice Duplicate <ALICE@example.invalid>\nCo-authored-by: Bob <bob@example.invalid>\n",
            "feat: three\n\nCo-authored-by: Primary <lead@example.invalid>\n",
        ]
        self.assertEqual(
            [
                "Co-authored-by: Alice Dev <alice@example.invalid>",
                "Co-authored-by: Bob <bob@example.invalid>",
            ],
            ghb.harvest_coauthors(msgs, exclude_emails=["Lead@example.invalid"]),
        )


if __name__ == "__main__":
    unittest.main()
