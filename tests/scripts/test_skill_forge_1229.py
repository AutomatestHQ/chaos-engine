"""Unit tests for #1229 ([SKF-CE-E1])."""
from __future__ import annotations
import hashlib, json, stat, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / "harness"), str(ROOT)):
  if _p not in sys.path:
    sys.path.insert(0, _p)
from runtime import skill_eval, skill_forge, skill_lint, skill_overlay  # noqa: E402

class TestSkillForge1229(unittest.TestCase):
  def test_retirements_and_unshadowing(self) -> None:
    self.assertTrue((ROOT / "harness/skills/skill-forge/SKILL.md").is_file())
    self.assertTrue((ROOT / "harness/skills/skill-forge/references/external-intake.md").is_file())
    self.assertTrue((ROOT / "harness/skills/skill-forge/references/study-procedure.md").is_file())
    self.assertTrue((ROOT / "harness/skills/skill-forge/references/replay-gates.md").is_file())
    for gone in ("harness/skills/learn-from-external-harnesses", "addons/eval-studio", "harness/vendor/caveman/skills/ultracave", "addons/chaos-control"):
      self.assertFalse((ROOT / gone).exists())
    self.assertTrue((ROOT / "addons/chaos-control-playbooks/SKILL.md").is_file())
    ret = json.loads((ROOT / "harness/manifests/retired_skills.json").read_text(encoding="utf-8"))["retired"]
    self.assertTrue({"learn-from-external-harnesses", "ultracave"}.issubset(set(ret)))
    self.assertEqual(len("skill-forge") + len("Create, lint, distill, optimize custom or external repo skills."), 74)
    self.assertIn('"skill": "skill_forge.py"', (ROOT / "harness/tool.py").read_text(encoding="utf-8"))
    self.assertIn("automatest-docs", {r["id"] for r in skill_overlay.skill_repo_registry()})
  def test_unshadow_and_chaos_uri(self) -> None:
    from tests.overlay_support import isolate_overlay_env, restore_overlay_env
    with tempfile.TemporaryDirectory() as tmp:
      ws = Path(tmp); ce = ws / "chaos-engine"
      (ce / "addons/chaos-control-playbooks").mkdir(parents=True)
      (ce / "addons/chaos-control-playbooks/SKILL.md").write_text('---\nname: chaos-control-playbooks\ndescription: "Playbooks."\n---\n', encoding="utf-8")
      ecc = ws / "chaos-control/skills/chaos-control/SKILL.md"; ecc.parent.mkdir(parents=True)
      ecc.write_text('---\nname: chaos-control\ndescription: "External."\n---\n', encoding="utf-8")
      prev = isolate_overlay_env(Path(tmp) / "empty-cache")
      try:
        self.assertEqual(skill_overlay.resolve_skill_path("chaos-control", repo_root=ce, include_siblings=True), ecc.resolve())
        self.assertEqual(skill_overlay.resolve_chaos_uri("chaos://chaos-engine/addons/chaos-control-playbooks/SKILL.md", repo_root=ce)["status"], "RESOLVED")
        self.assertEqual(skill_overlay.resolve_chaos_uri("chaos://chaos-control/skills/chaos-control/SKILL.md", repo_root=ce)["status"], "RESOLVED")
        self.assertEqual(skill_overlay.resolve_chaos_uri("chaos://automatest-docs/index.html", repo_root=ce, include_siblings=False)["status"], "OPTIONAL_ABSENT")
        self.assertEqual(skill_overlay.resolve_chaos_uri("chaos://nonexistent-repo/a.md", repo_root=ce)["status"], "BROKEN")
        self.assertEqual(skill_overlay.resolve_chaos_uri("chaos://chaos-engine/missing.md", repo_root=ce)["status"], "BROKEN")
      finally:
        restore_overlay_env(prev)
      ext_dir = ws / "outside-target"; ext_dir.mkdir()
      (ext_dir / "secret.txt").write_text("no", encoding="utf-8")
      (ce / "symdir").symlink_to(ext_dir)
      for bad_uri in (
        "chaos://chaos-engine/",
        "chaos://chaos-engine//etc/passwd",
        "chaos://chaos-engine/addons\\skill.md",
        "chaos://chaos-engine/addons/../secret.txt",
        "chaos://chaos-engine/addons/./SKILL.md",
        "chaos://chaos-engine/symdir/secret.txt",
        "chaos://chaos-engine/addons/chaos-control-playbooks/SKILL.md?x=1",
        "chaos://chaos-engine/addons/chaos-control-playbooks/SKILL.md#frag",
        "chaos://chaos-engine/addons/a\nb.md",
        "chaos://chaos-engine/addons/a\x00b.md",
      ):
        self.assertEqual(skill_overlay.resolve_chaos_uri(bad_uri, repo_root=ce)["status"], "BROKEN", bad_uri)
  def test_skill_lint_checks(self) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp); sk = base / "my-gate"; (sk / "scripts").mkdir(parents=True)
      (sk / "SKILL.md").write_text('---\nname: my-gate\ndescription: "Use when validating gate checks. Do NOT use for general chat."\n---\n<!-- invariant: check -->\n[x](references/missing.md)\n', encoding="utf-8")
      (sk / "scripts/bad.py").write_text("import pickle, subprocess\neval('1')\nsubprocess.run('ls', shell=True)\n", encoding="utf-8")
      rep = skill_lint.lint_skill(sk, root=base, strict_v2=True, enforce_placement=True, max_zip_entries=2, peers={"p": "Use when validating gate checks. Do NOT use for general chat."})
      j = "\n".join(rep["errors"])
      for needle in ("broken local link", "placement-law", "portable zip entry count", "unsafe-import-pickle", "unsafe-call-eval", "unsafe-shell-true", "description collision"):
        self.assertIn(needle, j)
      okd = base / "clean"; (okd / "scripts").mkdir(parents=True); (okd / "scripts/precheck.py").write_text("print('ok')\n", encoding="utf-8")
      (okd / "SKILL.md").write_text('---\nname: clean\ndescription: "Use when running clean checks. Do NOT use for unrelated work."\n---\n<!-- invariant: clean -->\n', encoding="utf-8")
      self.assertTrue(skill_lint.lint_skill(okd, root=base, strict_v2=True, enforce_placement=True, peers={})["ok"])
  def test_skill_forge_lifecycle(self) -> None:
    with tempfile.TemporaryDirectory() as tmp:
      proj = Path(tmp) / "proj"; (proj / "harness/skills/core-one").mkdir(parents=True)
      (proj / "harness/skills/core-one/SKILL.md").write_text('---\nname: core-one\ndescription: "Core."\n---\n', encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "init", "core-one"]), 2)
      self.assertEqual(skill_forge.main(["--root", str(proj), "init", "custom-flow", "--template", "gate"]), 0)
      sd = proj / ".chaos-engine-user/skills/custom-flow"
      self.assertTrue((sd / "scripts/precheck.py").is_file() and (proj / ".chaos-engine-state/user-overlay-pointer.md").is_file())
      self.assertTrue({"core-one", "custom-flow"}.issubset({e["slug"] for e in skill_eval._load_catalog(proj, {})}))
      self.assertEqual(skill_forge.main(["--root", str(proj), "lint", "custom-flow", "--strict-v2", "--enforce-placement"]), 0)
      self.assertEqual(skill_forge.main(["--root", str(proj), "distill", "--source", "https://example.com/r", "--slug", "x-u", "--spdx", "MIT"]), 2)
      bad = Path(tmp) / "b.md"; bad.write_text("a@example.com\n", encoding="utf-8")
      pk = Path(tmp) / "p.py"; pk.write_text("import pickle\n", encoding="utf-8")
      for s, sp in ((bad, "MIT"), (bad, "GPL-3.0"), (pk, "MIT")):
        self.assertEqual(skill_forge.main(["--root", str(proj), "distill", "--source", str(s), "--slug", "x-b", "--spdx", sp]), 2)
      good = Path(tmp) / "g.md"; good.write_text("Clean alpha workflow guidance paragraph.\n\n" * 200, encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "distill", "--source", str(good), "--slug", "distilled-doc", "--spdx", "MIT"]), 0)
      dd = proj / ".chaos-engine-user/skills/distilled-doc"
      self.assertLessEqual((dd / "SKILL.md").stat().st_size, 3584)
      self.assertTrue(all(f.stat().st_size <= 4608 for f in (dd / "references").glob("*.md")))
      for i in range(6):
        ev = skill_forge.record_skill_event(proj, "custom-flow", intent=f"q{i}", wrong_trigger=(i < 2), gate_code="G-1", l2_bytes_read=4000)
        self.assertEqual(ev["schema"], "ChaosEngineSkillTelemetryEventV1")
        self.assertEqual(len(ev["intent_fp"]), 16)
      self.assertEqual(stat.S_IMODE((proj / ".chaos-engine-state/skill-telemetry.jsonl").stat().st_mode), 0o600)
      self.assertIn("custom-flow", skill_forge.compute_telemetry_summary(proj, "custom-flow")["evolution_due"])
      self.assertEqual(skill_forge.main(["--root", str(proj), "harvest", "--min-runs", "2", "--since-days", "14"]), 0)
      self.assertTrue(list((proj / ".chaos-engine-state/skill-proposals").glob("custom-flow-*")))
      self.assertEqual(skill_forge.main(["--root", str(proj), "evolve", "custom-flow", "--endpoint", "https://remote.example/v1"]), 2)
      (sd / "evals/cases.json").write_text(json.dumps({"skill": "custom-flow", "cases": [{"query": "a", "should_trigger": True}]}), encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "evolve", "custom-flow"]), 3)
      bsha = skill_forge._sha_dir(sd); pd = proj / ".chaos-engine-state/skill-proposals/custom-flow-deadbeef"; pd.mkdir(parents=True, exist_ok=True)
      cmd = '---\nname: custom-flow\ndescription: "Use when running custom flow v2. Do NOT use for unrelated work."\n---\n# v2\n'
      (pd / "SKILL.md").write_text(cmd, encoding="utf-8")
      (pd / "scorecard.json").write_text(json.dumps({"ok": True, "base_sha256": bsha, "candidate_sha256": hashlib.sha256(cmd.encode()).hexdigest()}), encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "deadbeef"]), 0)
      self.assertIn("# v2", (sd / "SKILL.md").read_text(encoding="utf-8"))
      self.assertEqual(skill_forge.main(["--root", str(proj), "rollback", "custom-flow"]), 0)
      self.assertNotIn("# v2", (sd / "SKILL.md").read_text(encoding="utf-8"))
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "deadbeef"]), 2)
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "../../escape"]), 2)
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "../bad", "--proposal", "deadbeef"]), 2)
      pd2 = proj / ".chaos-engine-state/skill-proposals/custom-flow-tamper"; pd2.mkdir(parents=True, exist_ok=True)
      (pd2 / "SKILL.md").write_text("# tampered\n", encoding="utf-8")
      (pd2 / "scorecard.json").write_text(json.dumps({"ok": True, "base_sha256": skill_forge._sha_dir(sd), "candidate_sha256": "0" * 64}), encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "tamper"]), 2)
      # Corrupt archive must not delete live skill on rollback
      idx_p = proj / ".chaos-engine-state/self-modify/index.json"
      idx_doc = json.loads(idx_p.read_text(encoding="utf-8"))
      bad_tar = proj / ".chaos-engine-state/self-modify/archive/custom-flow/bad.tar.gz"
      bad_tar.write_bytes(b"not-a-valid-tar")
      idx_doc["archives"]["custom-flow"].append({"base_sha256": "dead", "candidate_sha256": "beef", "archive": str(bad_tar)})
      idx_p.write_text(json.dumps(idx_doc), encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "rollback", "custom-flow", "--to", "dead"]), 2)
      self.assertTrue((sd / "SKILL.md").is_file())
      # R2: malformed scorecard, missing base_sha256, cross-skill slug mismatch, SPDX YAML injection, string-literal nosec
      pd3 = proj / ".chaos-engine-state/skill-proposals/custom-flow-badjson"; pd3.mkdir(parents=True, exist_ok=True)
      (pd3 / "SKILL.md").write_text("# v3\n", encoding="utf-8"); (pd3 / "scorecard.json").write_text("{bad", encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "badjson"]), 2)
      (pd3 / "scorecard.json").write_text(json.dumps({"ok": True, "candidate_sha256": hashlib.sha256(b"# v3\n").hexdigest()}), encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "badjson"]), 2)
      (pd3 / "scorecard.json").write_text(json.dumps({"ok": True, "slug": "other-skill", "base_sha256": skill_forge._sha_dir(sd), "candidate_sha256": hashlib.sha256(b"# v3\n").hexdigest()}), encoding="utf-8")
      self.assertEqual(skill_forge.main(["--root", str(proj), "promote", "custom-flow", "--proposal", "badjson"]), 2)
      self.assertEqual(skill_forge.main(["--root", str(proj), "distill", "--source", str(good), "--slug", "bad-spdx", "--spdx", 'MIT"\nextra: "x']), 2)
      fake_nosec = Path(tmp) / "fake_nosec.py"
      fake_nosec.write_text('import subprocess\nsubprocess.run("echo nosec b602", shell=True)\n', encoding="utf-8")
      self.assertTrue(any("unsafe-shell-true" in f for f in skill_lint.scan_python_ast_safety(fake_nosec)))
  def test_skill_lint_all_core_skills_pass(self) -> None:
    self.assertEqual(skill_lint.main(["--root", str(ROOT), "--all"]), 0)
  def test_gepa_propose_absorbed(self) -> None:
    out = skill_forge.gepa_propose([{"id": "a", "quality": 0.8, "privacy_leak_score": 0, "token_cost": 100}, {"id": "b", "quality": 0.9, "privacy_leak_score": 0, "token_cost": 80}, {"id": "c", "quality": 0.99, "privacy_leak_score": 1, "token_cost": 10}])
    self.assertEqual((out["rejected_privacy"], [x["id"] for x in out["frontier"]]), (1, ["b"]))
if __name__ == "__main__":
  unittest.main()
