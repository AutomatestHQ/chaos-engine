"""Unit tests for addons/artcraft-suite, artcraft_ctl.py, upstream skill sync, confinement, and trademarks."""
from __future__ import annotations

import importlib.util, json, os, stat, subprocess, sys, tempfile, tomllib, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness"))
from runtime import addon_catalog, harness_index  # noqa: E402

AD = ROOT / "addons" / "artcraft-suite"
CTL = AD / "scripts" / "artcraft_ctl.py"


def _ctl():
  s = importlib.util.spec_from_file_location("artcraft_ctl", CTL)
  assert s and s.loader
  m = importlib.util.module_from_spec(s)
  s.loader.exec_module(m)
  return m


class ArtCraftSuiteAddonTests(unittest.TestCase):
  def test_manifest_router_zero_duplication_trademarks_and_upstream_pointers(self) -> None:
    self.assertIn("artcraft-suite", addon_catalog.discover(ROOT))
    rt, ctl = (AD / "SKILL.md").read_text(encoding="utf-8"), _ctl()
    self.assertIn("name: artcraft-suite\n", rt)
    self.assertEqual(len(ctl.TOOL_REGISTRY), 29)
    self.assertEqual(len(ctl.LOCAL_SKILL_IDS), 3)
    self.assertEqual(len(ctl.UPSTREAM_SKILL_IDS), 26)
    self.assertEqual(set(ctl.LOCAL_SKILL_IDS) | set(ctl.UPSTREAM_SKILL_IDS), set(ctl.TOOL_REGISTRY))
    self.assertTrue(set(ctl.LOCAL_SKILL_IDS).isdisjoint(set(ctl.UPSTREAM_SKILL_IDS)))

    local_dirs = sorted(p for p in (AD / "skills").iterdir() if p.is_dir())
    self.assertEqual([p.name for p in local_dirs], sorted((*ctl.LOCAL_SKILL_IDS, *ctl.LOCAL_WORKFLOW_SKILL_IDS)))
    for sd in local_dirs:
      raw = (sd / "SKILL.md").read_bytes()
      self.assertLess(len(raw), 2000, sd.name)
      self.assertIn(f"name: {sd.name}\n", raw.decode("utf-8"))
      self.assertIn(f"](skills/{sd.name}/SKILL.md)", rt)

    base = f"https://github.com/{ctl.UPSTREAM_SKILLS_REPO}/blob/{ctl.UPSTREAM_SKILLS_REF}/{ctl.UPSTREAM_SKILLS_PATH}"
    for uid in ctl.UPSTREAM_SKILL_IDS:
      self.assertIn(f"]({base}/{uid}/SKILL.md)", rt)
      self.assertFalse((AD / "skills" / uid).exists(), f"upstream skill duplicated locally: {uid}")

    for md in AD.rglob("*.md"):
      self.assertEqual(ctl.find_banned_trademarks(md.read_text(encoding="utf-8")), [], str(md))
    self.assertEqual(len(ctl.find_banned_trademarks(f"Import {ctl.BANNED_TRADEMARKS[0]} or {ctl.BANNED_TRADEMARKS[10]}")), 2)
    self.assertEqual(ctl.find_banned_trademarks("Create a sketch from a vector path with realistic material substance."), [])
    self.assertEqual(harness_index.verify_skill_entrypoints_and_links(ROOT), [])

  def test_confinement_validator_checks_inline_fenced_and_negative_cases(self) -> None:
    ctl = _ctl()
    self.assertTrue(ctl.mcp_confinement_errors("photocraft", "- `photocraft-cli mcp --headless`\n"))
    self.assertTrue(ctl.mcp_confinement_errors("photocraft", "- `photocraft-cli mcp --automation-read-root <D>`\n- `photocraft-cli mcp --automation-write-root <D>`\n"))
    self.assertTrue(ctl.mcp_confinement_errors("photocraft", "- `photocraft-cli mcp --automation-read-root <D> --automation-write-root <D>`\n```sh\nphotocraft-cli mcp --headless\n```\n"))
    self.assertTrue(ctl.mcp_confinement_errors("materialcraft", "- `materialcraft-cli mcp [--headless] --automation-read-root <D> --automation-write-root <D>`\n"))
    self.assertEqual(ctl.mcp_confinement_errors("materialcraft", "- `materialcraft-cli mcp --headless --automation-read-root <D> --automation-write-root <D>`\n"), [])
    self.assertTrue(ctl.mcp_confinement_errors("mailcraft", "- `mailcraft-cli mcp --files <D> --allow send,delete`\n"))
    self.assertEqual(ctl.mcp_confinement_errors("solidcraft", "```sh\nsolidcraft-cli mcp --headless --allow-path <D>\nsolidcraft-cli mcp setup\n```\n"), [])
    self.assertEqual(ctl.mcp_confinement_errors("photocraft", "```sh\nphotocraft-cli mcp --headless \\\n  --automation-read-root <D> --automation-write-root <D>\n```\n"), [])
    self.assertTrue(ctl.mcp_confinement_errors("photocraft", "```sh\nphotocraft-cli mcp --headless \\\n\n--automation-read-root <D> --automation-write-root <D>\n```\n"))
    self.assertTrue(ctl.mcp_confinement_errors("photocraft", "```sh\nphotocraft-cli mcp --headless \\\n# roots follow\n--automation-read-root <D> --automation-write-root <D>\n```\n"))

  def test_ctl_commands_headless_confinement_autocraft_shims_and_verified_sync(self) -> None:
    ctl = _ctl()
    self.assertEqual(ctl.SERVICES["autocraft"][3], ("autocraft-server", "dash", "serve"))
    run = lambda *a, env=None: json.loads(subprocess.check_output([sys.executable, str(CTL), *a], text=True, env=env))
    inv = run("inventory", "--json")
    self.assertEqual((inv["count"], len(inv["local_skills"]), len(inv["upstream_skills"])), (29, 3, 26))
    self.assertEqual(len(run("doctor", "--json")["tools"]), 29)
    pl = run("install", "--preset", "creator-pro", "--dry-run", "--json")
    self.assertEqual([i["id"] for i in pl["items"]], ["craft-launcher", "craft-ai-mcp", "photocraft", "lightcraft", "filmcraft", "effectcraft", "anicraft", "deckcraft", "artcraft-studio"])
    ac_plan = run("install", "autocraft", "--dry-run", "--json")["items"][0]
    self.assertEqual([Path(p).name for p in ac_plan["symlinks"]], ["autocraft-server", "craft-auto"])

    with tempfile.TemporaryDirectory() as td:
      tp = Path(td)
      md, rd, wd, cfg = tp / "mcp", tp / "in", tp / "out", tp / "config.toml"
      rd.mkdir(); wd.mkdir()
      cfg.write_text('[model]\nname = "gpt-5"\n', encoding="utf-8")
      out = run("mcp-setup", "--headless", "--apps", "photocraft,materialcraft,texturecraft,craft-anything", "--read-root", str(rd), "--write-root", str(wd), "--host-format", "codex-toml", "--write-host-config", str(cfg), "--json", env={**os.environ, "CRAFT_MCP_DIR": str(md)})
      ap = Path(out["apps_json_path"])
      if os.name != "nt":
        self.assertEqual((stat.S_IMODE(ap.stat().st_mode), stat.S_IMODE(md.stat().st_mode)), (0o600, 0o700))
      by = {a["id"]: a["args"] for a in json.loads(ap.read_text(encoding="utf-8"))["apps"]}
      rr, wr = str(rd.resolve()), str(wd.resolve())
      self.assertEqual(by["photocraft"], ["mcp", "--headless", "--automation-read-root", rr, "--automation-write-root", wr])
      self.assertEqual(by["materialcraft"], ["mcp", "--headless", "--automation-read-root", rr, "--automation-write-root", wr])
      self.assertEqual(by["texturecraft"], ["mcp", "--headless", "--read-root", rr, "--write-root", wr])
      live_ca = ctl.find_binary("craft-anything", "craft-anything-cli")
      if {"--automation-read-root", "--automation-write-root"} <= ctl.probe_craft_anything_mcp_flags(binary=live_ca):
        self.assertEqual(by["craft-anything"], ["mcp", "--headless", "--restricted", "--automation-read-root", rr, "--automation-write-root", wr])
      else:
        self.assertEqual(by["craft-anything"], ["mcp", "--restricted", "--project", wr])
        self.assertTrue(any("weaker than file-root confinement" in w for w in out.get("confinement_warnings", [])), out)
      self.assertEqual(tomllib.loads(cfg.read_text(encoding="utf-8"))["mcp_servers"]["ArtCraft"]["args"], ["--stdio"])

      udir, bdir = tp / "opt", tp / "bin"
      (udir / "autocraft" / "src").mkdir(parents=True)
      (udir / "autocraft" / ".git").mkdir()
      (udir / "autocraft" / "src" / "cli.ts").write_text("// stub\n", encoding="utf-8")
      run("install", "autocraft", "--user-dir", str(udir), "--bin-dir", str(bdir), "--json", env={**os.environ, "PATH": "/usr/bin:/bin"})
      for sname in ("autocraft-server", "craft-auto"):
        shim = bdir / sname
        self.assertTrue(shim.is_file() and os.access(shim, os.X_OK), sname)
        self.assertIn("src/cli.ts", shim.read_text(encoding="utf-8"))

      src, cache = tp / "upstream-skills", tp / "cache"
      src.mkdir()
      (src / "README.md").write_text("# Skills\n", encoding="utf-8")
      (src / "artcraft-suite").mkdir()
      (src / "artcraft-suite" / "SKILL.md").write_text("---\nname: artcraft-suite\n---\n", encoding="utf-8")
      single = {"pdfcraft": "--root <D>", "mailcraft": "--files <D>", "notecraft": "--notebooks <D>", "solidcraft": "--allow-path <D>"}
      for uid in ctl.UPSTREAM_SKILL_IDS:
        (src / uid).mkdir()
        flags = "--read-root <D> --write-root <D>" if uid == "texturecraft" else single.get(uid, "--headless --automation-read-root <D> --automation-write-root <D>")
        cmd_line = "" if uid in ctl.NON_MCP_APP_CLI_SKILLS else f"- `{uid}-cli mcp {flags}`\n"
        (src / uid / "SKILL.md").write_text(f"---\nname: {uid}\n---\n# {uid}\n{cmd_line}", encoding="utf-8")
      synced = run("sync-skills", "--verify", "--source-dir", str(src), "--dest", str(cache), "--json")
      self.assertEqual((synced["count"], synced["verified"]), (28, True))
      self.assertIn("# materialcraft", run("skill", "materialcraft", "--dest", str(cache), "--json")["content"])
      self.assertIn("# tokencraft", run("skill", "tokencraft", "--dest", str(cache), "--json")["content"])
    self.assertEqual(len(run("services", "status", "--json")["services"]), 7)

  def test_verify_skill_entrypoints_catches_nested_orphan_and_broken_link(self) -> None:
    with tempfile.TemporaryDirectory() as td:
      fx = Path(td)
      ad = fx / "addons/sample"
      (ad / "skills/ok").mkdir(parents=True); (ad / "skills/orphan").mkdir(parents=True)
      (ad / "SKILL.md").write_text("[ok](skills/ok/SKILL.md) [bad](skills/no/SKILL.md)\n", encoding="utf-8")
      (ad / "skills/ok/SKILL.md").write_text("[x](nope.md)\n", encoding="utf-8")
      pr = harness_index.verify_skill_entrypoints_and_links(fx)
      self.assertTrue(any("orphan-nested-skill-dir" in p for p in pr) and any("skills/no/SKILL.md" in p for p in pr) and any("nope.md" in p for p in pr), pr)

  def test_github_release_fallback_parses_sha256sums_txt(self) -> None:
    import hashlib, io, tarfile
    from unittest import mock

    ctl = _ctl()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
      raw = b"#!/bin/sh\n"
      ti = tarfile.TarInfo("lightcraft-cli")
      ti.size = len(raw)
      tf.addfile(ti, io.BytesIO(raw))
    payload = buf.getvalue()
    good_sha = hashlib.sha256(payload).hexdigest()
    sums_body = f"{'0' * 64}  other-app.tar.gz\n{good_sha}  *lightcraft-linux-x86_64.tar.gz\n".encode()
    release_json = json.dumps({
        "assets": [
            {"name": "lightcraft-linux-x86_64.tar.gz", "browser_download_url": "https://example.test/asset.tar.gz"},
            {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.test/SHA256SUMS.txt"},
        ]
    }).encode()

    def _fake_req(url: str):
      if "launcher-catalog.toml" in url:
        raise RuntimeError("offline")
      if "releases/latest" in url:
        return b"", "https://github.com/storytold/lightcraft/releases/tag/v0.22.0"
      if "api.github.com" in url:
        return release_json, url
      if url.endswith("SHA256SUMS.txt"):
        return sums_body, url
      if url.endswith("asset.tar.gz"):
        return payload, url
      raise AssertionError(f"unexpected url: {url}")

    with tempfile.TemporaryDirectory() as td, mock.patch.object(ctl, "_req", side_effect=_fake_req), mock.patch.object(ctl.platform, "system", return_value="Linux"), mock.patch.object(ctl.platform, "machine", return_value="x86_64"):
      tp = Path(td)
      res = ctl._inst("lightcraft", "stable", tp / "opt", tp / "bin", False, False)
      self.assertEqual(res["status"], "installed")

      bad_sums = f"{'f' * 64}  lightcraft-linux-x86_64.tar.gz\n".encode()
      with mock.patch.object(ctl, "_req", side_effect=lambda u: (bad_sums, u) if u.endswith("SHA256SUMS.txt") else _fake_req(u)):
        with self.assertRaisesRegex(RuntimeError, "sha256 mismatch"):
          ctl._inst("lightcraft", "stable", tp / "opt2", tp / "bin2", False, False)

  def test_craft_anything_capability_probe_v070_fallback_and_future_roots(self) -> None:
    ctl = _ctl()
    v070_help = (
      "Options: --all-tools --format --output-format --json --restricted "
      "--allow-web --project --allow-capture --allow-run --deep --inbox "
      "--clean-room --target"
    )
    args_v070, warn_v070 = ctl.craft_anything_mcp_args("/in", "/out", headless=True, help_text=v070_help)
    self.assertEqual(args_v070, ["mcp", "--restricted", "--project", "/out"])
    for forbidden in ("--headless", "--automation-read-root", "--automation-write-root", "--allow-run"):
      self.assertNotIn(forbidden, args_v070)
    self.assertIsNotNone(warn_v070)
    assert warn_v070 is not None
    self.assertIn("weaker than file-root confinement", warn_v070)
    self.assertIn("not file confinement", warn_v070)

    args_cap, warn_cap = ctl.craft_anything_mcp_args(
      "/in", "/out", headless=True, help_text=v070_help, project_dir="/tmp/proj", allow_capture=True
    )
    self.assertEqual(args_cap, ["mcp", "--restricted", "--project", "/tmp/proj", "--allow-capture"])
    self.assertNotIn("--allow-run", args_cap)
    self.assertIsNotNone(warn_cap)

    future_help = v070_help + " --headless --automation-read-root --automation-write-root"
    args_future, warn_future = ctl.craft_anything_mcp_args("/in", "/out", headless=True, help_text=future_help)
    self.assertEqual(
      args_future,
      ["mcp", "--headless", "--restricted", "--automation-read-root", "/in", "--automation-write-root", "/out"],
    )
    self.assertIsNone(warn_future)

    with tempfile.TemporaryDirectory() as td:
      stub = Path(td) / "craft-anything-cli"
      stub.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"HELP = {v070_help!r}\n"
        "ALLOWED = set(HELP.split())\n"
        "args = sys.argv[1:]\n"
        "if args == ['mcp', '--help']:\n"
        "    print(HELP)\n"
        "    raise SystemExit(0)\n"
        "bad = [a for a in args if a.startswith('--') and a not in ALLOWED]\n"
        "if bad:\n"
        "    raise SystemExit(2)\n"
        "raise SystemExit(0)\n",
        encoding="utf-8",
      )
      stub.chmod(0o755)
      built, warn_stub = ctl.craft_anything_mcp_args("/in", "/out", headless=True, binary=str(stub), project_dir=td)
      self.assertEqual(built, ["mcp", "--restricted", "--project", td])
      self.assertIsNotNone(warn_stub)
      res = subprocess.run([str(stub), *built], capture_output=True, text=True, check=False)
      self.assertEqual(res.returncode, 0, res.stderr)

    live_ca = ctl.find_binary("craft-anything", "craft-anything-cli")
    if live_ca:
      live_flags = ctl.probe_craft_anything_mcp_flags(binary=live_ca)
      if live_flags:
        live_args, _ = ctl.craft_anything_mcp_args("/in", "/out", headless=True, binary=live_ca)
        for tok in live_args:
          if tok.startswith("--"):
            self.assertIn(tok, live_flags)


if __name__ == "__main__":
  unittest.main()
