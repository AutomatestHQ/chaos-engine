"""Cold-start user-scope & non-git HOME domain vault E2E CLI journey suite (#1457)."""
from __future__ import annotations
import json, os, stat, subprocess, sys, tempfile, unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = str(ROOT / "harness" / "tool.py")
WIKI_DIRS = ("product", "domain", "decisions", "technical", "entities", "concepts")
SAMPLE_ADDR = "user" + "@" + "example.invalid"
PII_TOKENS = (SAMPLE_ADDR, "TEAM999", "tok_redacted_999", "00008110-001234567890001E", "FixturePhone", "198.51.100.7")
CHECK_IDS = (
 "python", "node", "java", "mvn", "docker", "grid", "appium", "appium-drivers",
 "android-sdk", "android-accel", "android-avd", "android-device", "ios-sim", "xtool", "playwright", "testcontainers",
)

def _w(path: Path, text: str) -> Path:
 path.parent.mkdir(parents=True, exist_ok=True)
 path.write_text(text, encoding="utf-8")
 return path

def _env(home: Path, *, path_env: str | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
 tmp = home / ".tmp"; tmp.mkdir(parents=True, exist_ok=True)
 env = {
  "PATH": os.environ.get("PATH", "") if path_env is None else path_env,
  "HOME": str(home), "USERPROFILE": str(home),
  "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local" / "share"),
  "XDG_STATE_HOME": str(home / ".local" / "state"), "XDG_CACHE_HOME": str(home / ".cache"),
  "TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp), "PYTHONDONTWRITEBYTECODE": "1",
 }
 if os.name == "nt":
  for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE"):
   if v := os.environ.get(k): env[k] = v
  env.setdefault("PATHEXT", ".COM;.EXE;.BAT;.CMD")
  env["APPDATA"] = str(home / "AppData" / "Roaming")
  env["LOCALAPPDATA"] = str(home / "AppData" / "Local")
 if extra: env.update(extra)
 return env

def _seed_wiki(home: Path, token: str) -> None:
 today, wiki = date.today().isoformat(), home / ".chaos-engine-user" / "wiki"
 for d in WIKI_DIRS:
  t = f"Cold Start {d.title()} {token}"
  _w(wiki / d / f"note-{d}.md", f'---\ntitle: {t}\ntype: {d}\ntags: ["{d}", "{token.lower()}"]\nsources: ["cold-start-fixture"]\nupdated_at: {today}\nverified_by: owner\nstatus: active\n---\n\n# {t}\n\nChaos Engine user-scope note for {d} validating {token} cold-start flow.\n\n## Links\n\n[[index]] [[log]]\n')
 _w(home / "work" / "ignored_app.py", "@app.get('/must-not-walk-home')\ndef f():\n return 1\n")

def _xtool_path(bin_dir: Path) -> str:
 if os.name == "nt":
  _w(bin_dir / "xtool.cmd", f'@echo off\r\nif "%1"=="--version" goto ver\r\nif "%1"=="auth" goto auth\r\nif "%1"=="devices" goto dev\r\nexit /b 1\r\n:ver\r\necho xtool 1.27.0 {SAMPLE_ADDR}\r\nexit /b 0\r\n:auth\r\necho Logged in: {SAMPLE_ADDR} TEAM999 tok_redacted_999\r\nexit /b 0\r\n:dev\r\necho Found 1 device:\r\necho 00008110-001234567890001E FixturePhone\r\nexit /b 0\r\n')
  for s in ("zip.cmd", "unzip.cmd"): _w(bin_dir / s, "@echo off\r\nexit /b 0\r\n")
  sys32 = str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32")
  return os.pathsep.join([str(bin_dir), str(Path(sys.executable).parent), sys32])
 xt = _w(bin_dir / "xtool", f"#!/bin/sh\ncase \"$1\" in\n --version) printf 'xtool 1.27.0 ({SAMPLE_ADDR})\\n' ;;\n auth) printf 'Logged in: {SAMPLE_ADDR} TEAM999 tok_redacted_999\\n' ;;\n devices) printf 'Found 1 device:\\n00008110-001234567890001E FixturePhone\\n' ;;\n *) exit 1 ;;\nesac\n")
 for p in (xt, _w(bin_dir / "zip", "#!/bin/sh\nexit 0\n"), _w(bin_dir / "unzip", "#!/bin/sh\nexit 0\n")):
  p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
 return os.pathsep.join([str(bin_dir), str(Path(sys.executable).parent)])

class TestColdStartUserScopeE2E(unittest.TestCase):
 def _run(self, home: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
  return subprocess.run([sys.executable, TOOL, *args], cwd=str(home), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=False)

 def test_full_cold_start_non_git_home_cli_journey(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   base, token = Path(td), "ZXQCOLDHOME1457"
   home = base / "home"; home.mkdir()
   _seed_wiki(home, token)
   env = _env(home)
   sentinel = _w(home / ".chaos-engine-state" / "overlay-index.json", '{"sentinel":"preserve-non-git-home"}\n')

   # 1. vault lint
   r = self._run(home, env, "vault", "lint", "--project", str(home))
   self.assertEqual(0, r.returncode, r.stdout + r.stderr)
   d_lint = json.loads(r.stdout)
   self.assertTrue(d_lint["ok"]); self.assertEqual([], d_lint["findings"])

   # 2. vault brief across all 6 native wiki dirs without walking $HOME code
   r = self._run(home, env, "vault", "brief", token, "--project", str(home))
   self.assertEqual(0, r.returncode, r.stdout + r.stderr)
   b = json.loads(r.stdout)
   self.assertEqual(token, b["query"])
   self.assertEqual(["domain/note-domain.md", "decisions/note-decisions.md", "concepts/note-concepts.md", "entities/note-entities.md"], b["domain_knowledge"])
   self.assertEqual(["product/note-product.md"], b["product_knowledge"])
   self.assertEqual(["technical/note-technical.md"], b["technology_knowledge"])
   self.assertEqual([], b["code_entrypoints"])

   # 3. vault rebuild-index skips explore.reindex on non-git $HOME, preserves sentinel & Caliber Markdown
   r = self._run(home, env, "vault", "rebuild-index", "--project", str(home))
   self.assertEqual(0, r.returncode, r.stdout + r.stderr)
   ix = json.loads(r.stdout)
   self.assertEqual(6, ix["pages"]); self.assertTrue(ix["non_git_home"])
   self.assertEqual({"ok": True, "reason": "non-git-home", "skipped": True}, ix["bridges"]["overlay"])
   self.assertEqual("", ix["bridges"]["stores"]["graph_json"]); self.assertEqual(0, ix["bridges"]["stores"]["graph_edges"])
   self.assertEqual('{"sentinel":"preserve-non-git-home"}\n', sentinel.read_text(encoding="utf-8"))
   md = (home / ".chaos-engine-user" / "wiki" / "index.md").read_text(encoding="utf-8")
   self.assertTrue(md.startswith("# Chaos Engine Wiki Index\n"))
   self.assertIn("Chaos Engine", md); self.assertNotIn("ChaosEngine", md)
   self.assertIn("| Page | Type | Tags | Summary |", md)
   for d in WIKI_DIRS: self.assertIn(f"[[{d}/note-{d}]]", md)

   # 4. retrieve --store mempalace falls back cleanly to local index in non-git $HOME
   r = self._run(home, env, "retrieve", "--store", "mempalace", "--project", str(home), token)
   self.assertEqual(0, r.returncode, r.stdout + r.stderr)
   rt = json.loads(r.stdout)
   self.assertEqual(1, rt["schemaVersion"]); self.assertEqual("retrieve-orchestrator", rt["kind"]); self.assertEqual("used", rt["status"])
   hits = [h["path"] for h in rt["hits"]]
   self.assertGreaterEqual(len(hits), 6)
   for d in WIKI_DIRS: self.assertIn(f".chaos-engine-user/wiki/{d}/note-{d}.md", hits)

   # 5. env-doctor JSON & --text with real redacted xtool probe
   doc_env = _env(home, path_env=_xtool_path(base / "bin"), extra={"USBMUXD_SOCKET_ADDRESS": "198.51.100.7:27015"})
   r = self._run(home, doc_env, "env-doctor", "--json")
   self.assertEqual(0, r.returncode, r.stdout + r.stderr)
   for secret in PII_TOKENS: self.assertNotIn(secret, r.stdout + r.stderr)
   doc = json.loads(r.stdout)
   self.assertEqual(["schemaVersion", "mode", "platform", "checks"], list(doc))
   self.assertEqual(1, doc["schemaVersion"]); self.assertEqual("report", doc["mode"])
   self.assertEqual(list(CHECK_IDS), [c["id"] for c in doc["checks"]])
   xt = next(c for c in doc["checks"] if c["id"] == "xtool")
   self.assertEqual("ready", xt["state"], xt)
   self.assertIn("version=1.27.0 authenticated=true devices=1 zip=true unzip=true", xt["evidence"])
   rt_txt = self._run(home, doc_env, "env-doctor", "--text")
   self.assertEqual(0, rt_txt.returncode, rt_txt.stdout + rt_txt.stderr)
   self.assertIn("Chaos Engine Environment Doctor", rt_txt.stdout); self.assertNotIn("ChaosEngine", rt_txt.stdout)
   for secret in PII_TOKENS: self.assertNotIn(secret, rt_txt.stdout + rt_txt.stderr)

   # 6. self-heal (apply + --check) completes cleanly without crashing on missing .git
   for flags in (("--json",), ("--check", "--json")):
    r = self._run(home, env, "self-heal", "--project", str(home), *flags)
    self.assertEqual(0, r.returncode, r.stdout + r.stderr)
    sh = json.loads(r.stdout)
    self.assertEqual("skipped", sh["status"]); self.assertEqual("user", sh["scope"])
    self.assertIn("not a git repository", sh["reason"].casefold())

   # 7. Zero git/graph pollution in non-git HOME fixture
   self.assertFalse((home / ".git").exists())
   self.assertFalse((home / "graphify-out").exists())
   self.assertFalse((home / ".gitignore").exists())

 def test_rebuild_index_non_git_home_skips_creating_overlay_index(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   parent = Path(td) / "ancestor_repo"; (parent / ".git").mkdir(parents=True)
   home = parent / "clean_home"; home.mkdir()
   _seed_wiki(home, "ZXQCLEAN1457")
   env = _env(home)
   r = self._run(home, env, "vault", "rebuild-index", "--project", str(home))
   self.assertEqual(0, r.returncode, r.stdout + r.stderr)
   ix = json.loads(r.stdout)
   self.assertTrue(ix["non_git_home"]); self.assertEqual("non-git-home", ix["bridges"]["overlay"]["reason"])
   self.assertEqual("", ix["bridges"]["stores"]["graph_json"])
   self.assertFalse((home / ".chaos-engine-state" / "overlay-index.json").exists())
   self.assertFalse((parent / "graphify-out").exists())
   self.assertFalse((parent / ".git" / "chaos-engine").exists())
   r_sh = self._run(home, env, "self-heal", "--check", "--project", str(home), "--json")
   self.assertEqual(0, r_sh.returncode, r_sh.stdout + r_sh.stderr)
   self.assertEqual("skipped", json.loads(r_sh.stdout)["status"])
   self.assertIn("not a git repository", json.loads(r_sh.stdout)["reason"].casefold())
   if os.name != "nt":
    sym_home = Path(td) / "sym_home"; outside = Path(td) / "outside"; outside.mkdir()
    (sym_home / ".chaos-engine-user").mkdir(parents=True)
    (sym_home / ".chaos-engine-user" / "wiki").symlink_to(outside)
    r_sym = self._run(sym_home, _env(sym_home), "vault", "rebuild-index", "--project", str(sym_home))
    self.assertNotEqual(0, r_sym.returncode)
    self.assertFalse((outside / "index.md").exists())

if __name__ == "__main__":
 unittest.main()
