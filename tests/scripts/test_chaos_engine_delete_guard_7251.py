"""#7251: the delete guard refuses deletes of work that exists nowhere else."""

from __future__ import annotations

import sys

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed git argv in temp fixtures.
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
import unittest.mock

GIT = shutil.which("git") or "git"
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import execution_workflows_corpus, hooks_root, installer_entry, references_root, rules_root, runtime_root  # noqa: E402
CORE = ROOT

def _module_text(path: Path) -> str:
    parts = path.parent / f"{path.stem}_parts"
    chunks = [path.read_text(encoding="utf-8")]
    if parts.is_dir():
        chunks.extend(item.read_text(encoding="utf-8") for item in sorted(parts.glob("*.py")))
    return "".join(chunks)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GUARD = load("chaos_engine_delete_guard_7251", runtime_root(CORE) / "delete_guard.py")


def git(cwd: Path, *argv: str) -> None:
    subprocess.run(  # nosec B603 - fixed git argv, temp fixture paths.
        [GIT, "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *argv],
        check=True,
        capture_output=True,
    )


class DeleteGuardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        home = self.base / "home"
        home.mkdir()
        # The fixture lives under /tmp, which is allow-listed; drop defaults so the git rules are exercised.
        self.patches = [unittest.mock.patch.object(GUARD, "DEFAULT_ALLOW", ()), unittest.mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / "state")}), ]
        for patch in self.patches:
            patch.start()
        self.repo = self.base / "work"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "keep.txt").write_text("x", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def reason(self, command: str, cwd: Path | None = None) -> str:
        return GUARD.block_reason(command, cwd or self.base, self.repo)

    def push(self) -> None:
        remote = self.base / "remote.git"
        subprocess.run([GIT, "init", "-q", "--bare", str(remote)], check=True, capture_output=True)  # nosec B603
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "push", "-q", "-u", "origin", "main")

    def test_delete_guard_blocks_untracked_dir_allows_pushed_clean(self):
        data = self.repo / "data"
        data.mkdir()
        (data / "only-copy.txt").write_text("precious", encoding="utf-8")
        self.assertIn("untracked", self.reason(f"rm -rf {data}"))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "data")
        self.assertIn("no upstream", self.reason(f"rm -rf {data}"))
        self.push()
        self.assertEqual("", self.reason(f"rm -rf {data}"))
        self.assertEqual("", self.reason(f"rm -rf {self.repo}"))
        (self.repo / "keep.txt").write_text("edited", encoding="utf-8")
        self.assertIn("modified", self.reason(f"rm -rf {self.repo}"))

    def test_ahead_of_upstream_is_refused(self):
        self.push()
        (self.repo / "new.txt").write_text("n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "local only")
        self.assertIn("ahead", self.reason(f"rm -rf {self.repo}"))

    def test_find_delete_and_exec_rm_are_refused(self):
        (self.repo / "u.txt").write_text("u", encoding="utf-8")
        self.assertIn("refused", self.reason(f"find {self.repo} -name '*.txt' -delete"))
        self.assertIn("refused", self.reason(f"find {self.repo} -type f -exec rm -f {{}} +"))
        self.assertEqual("", self.reason(f"find {self.repo} -name '*.txt' -print"))

    def test_glob_cd_and_xargs_cases(self):
        (self.repo / "a.log").write_text("a", encoding="utf-8")
        self.assertIn("a.log", self.reason(f"rm -f {self.repo}/*.log"))
        self.assertIn("a.log", self.reason(f"cd {self.repo} && rm -rf a.log"))
        self.assertIn("a.log", self.reason("rm -rf a.log", cwd=self.repo))
        self.assertIn("a.log", self.reason(f"bash -c 'cd {self.repo}; rm a.log'"))
        self.assertIn("stdin", self.reason(f"ls {self.repo} | xargs rm -f"))
        self.assertIn("computed", self.reason('rm -rf "$TARGET"'))
        self.assertIn("a.log", self.reason(f"git -C {self.repo} clean -fdx"))
        self.assertEqual("", self.reason(f"git -C {self.repo} clean -n"))

    def test_outside_git_needs_allow_list_and_tmp_default(self):
        loose = self.base / "loose"
        loose.mkdir()
        self.assertIn("outside git", self.reason(f"rm -rf {loose}"))
        state = self.repo / ".chaos-engine-state"
        state.mkdir()
        (state / "delete-allow.txt").write_text(f"{loose}/**\n", encoding="utf-8")
        self.assertEqual("", self.reason(f"rm -rf {loose}"))
        self.assertEqual("", self.reason("rm -rf /nonexistent-7251/x"))

    def test_default_allow_list_covers_tmp_caches_and_video_renders(self):
        allowed = (
            str(Path(tempfile.gettempdir()).resolve() / "x"),
            str(Path.home() / ".cache/pip"),
            "/w/app/node_modules/.cache/babel",
            "/w/app/target/classes",
            "/w/pkg/__pycache__/m.pyc",
            "/w/pkg/.pytest_cache",
            "/w/bot/video/clips/a.mp4",
            "/w/bot/video/renders",
            "/w/bot/videos/ep1/out/final.mp4",
        )
        refused = ("/w/bot/video/src/a.mp4", "/w/bot/website", "/w/bot/video", "/w/app/src/target.py")
        with unittest.mock.patch.object(GUARD, "DEFAULT_ALLOW", load("fresh_7251", runtime_root(CORE) / "delete_guard.py").DEFAULT_ALLOW):
            for path in allowed:
                self.assertTrue(GUARD.allow_listed(Path(path)), path)
            for path in refused:
                self.assertFalse(GUARD.allow_listed(Path(path)), path)

    def test_windows_backslash_path_matches_forward_slash_allow_patterns(self):
        literal = "D:\\Code\\proj\\src\\Scratch.java"
        self.assertNotIn("/", literal)
        self.assertIn("\\", literal)
        path = Path(literal)
        state = self.repo / ".chaos-engine-state"
        state.mkdir()
        allow = state / "delete-allow.txt"
        for pattern in ("**/Scratch.java", "**/src/Scratch.java", "**Scratch.java", "**\\src\\Scratch.java"):
            allow.write_text(pattern + "\n", encoding="utf-8")
            self.assertTrue(GUARD.allow_listed(path, self.repo), pattern)
        allow.write_text("**/Other.java\n", encoding="utf-8")
        self.assertFalse(GUARD.allow_listed(path, self.repo))
        docs = execution_workflows_corpus(CORE)
        self.assertIn("forward slashes on every OS", docs)
        self.assertIn("`**/filename` is the portable form", docs)

    def test_windows_backslash_path_matches_never_touch_patterns(self):
        self.assertEqual("never-touch `**/.ssh/**`", GUARD.never_touch(Path("D:\\Code\\proj\\.ssh\\id_rsa")))
        self.assertEqual("never-touch `**/.env`", GUARD.never_touch(Path("D:\\Code\\proj\\.env")))
        self.assertEqual("", GUARD.never_touch(Path("D:\\Code\\proj\\src\\Scratch.java")))
        never_file = Path.home() / ".config" / "chaos-engine" / "never-delete.txt"
        never_file.parent.mkdir(parents=True, exist_ok=True)
        for pattern in ("**/secrets/key.pem", "**\\secrets\\key.pem"):
            never_file.write_text(pattern + "\n", encoding="utf-8")
            self.assertIn("never-touch", GUARD.never_touch(Path("D:\\Code\\proj\\secrets\\key.pem")), pattern)
            self.assertIn("never-touch", GUARD.never_touch(Path("/w/proj/secrets/key.pem")), pattern)

    def test_python_rmtree_literal_checked_and_computed_refused(self):
        (self.repo / "d").mkdir()
        (self.repo / "d" / "f").write_text("f", encoding="utf-8")
        self.assertIn("refused", self.reason(f"python3 -c \"import shutil; shutil.rmtree('{self.repo / 'd'}')\""))
        self.assertIn("non-literal", self.reason("python3 -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' x"))

    def _loose(self, name="loose"):
        path = self.base / name
        path.mkdir()
        return path

    def test_code_match_allows_once_with_warning_and_logs(self):
        """#7343: owner pastes the chat code back; it unlocks exactly once."""
        loose = self._loose()
        self.assertIn("outside git", self.reason(f"rm -rf {loose}"))
        code = GUARD.request_code([loose])
        self.assertRegex(code, r"^[A-Z2-9]{6}$")
        self.assertNotIn(code, GUARD._ack_store().read_text(encoding="utf-8"))  # Only the hash is stored.
        reason, warnings = GUARD.check(f"rm -rf {loose}", self.base, self.base, code.lower())
        self.assertEqual("", reason)
        self.assertIn("outside git", warnings[0])  # Not-pushed becomes a warning, not a block.
        self.assertIn("used", GUARD._ack_store().with_name("delete-overrides.jsonl").read_text(encoding="utf-8"))
        again, _ = GUARD.check(f"rm -rf {loose}", self.base, self.base, code)  # Reuse.
        self.assertIn("already used", again)

    def test_code_mismatch_expiry_and_path_change_refuse(self):
        loose, other = self._loose(), self._loose("other")
        code = GUARD.request_code([loose])
        self.assertIn("unknown", GUARD.check(f"rm -rf {loose}", self.base, self.base, "ZZZZZZ")[0])
        self.assertIn("different path list", GUARD.check(f"rm -rf {loose} {other}", self.base, self.base, code)[0])
        self.assertIn("different path list", GUARD.check(f"rm -rf {other}", self.base, self.base, code)[0])
        with unittest.mock.patch.dict(os.environ, {"CHAOS_DELETE_ACK": code}):
            self.assertEqual("", self.reason(f"rm -rf {loose}"))  # Env form; still valid after mismatches.
        stale = GUARD.request_code([loose], ttl=-1)
        self.assertIn("expired", GUARD.check(f"rm -rf {loose}", self.base, self.base, stale)[0])
        self.assertFalse(hasattr(GUARD, "issue_ack"))  # TTY-only override is gone.

    def test_never_touch_list_no_code_unlocks(self):
        for name in ("yt", "designer-ws.git.retired", "ROG-x"):
            target = self._loose(name)
            with self.assertRaises(PermissionError):
                GUARD.request_code([target])
            self.assertIn("never-touch", self.reason(f"rm -rf {target}/sub"))
        self.assertIn("contains never-touch", self.reason(f"rm -rf {self.base}"))
        profile = self.base / "h" / ".config" / "google-chrome"
        profile.mkdir(parents=True)
        self.assertIn("never-touch", self.reason(f"rm -rf {profile}/Default"))
        self.assertIn("browser profile", self.reason(f"rm -rf {self.base / 'h'}"))
        self.assertEqual(2, GUARD.main(["--request-code", str(profile)]))

    def test_unlocked_names_need_a_code(self):
        for name in ("wt-relblock", "wt-ls", "ce-src-abc"):
            target = self._loose(name)
            self.assertEqual("", GUARD.never_touch(target))
            self.assertIn("outside git", self.reason(f"rm -rf {target}"))
            code = GUARD.request_code([target])
            self.assertEqual("", GUARD.check(f"rm -rf {target}", self.base, self.base, code)[0])

    def _sha(self, path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _write_allow(self, allow: Path, lines: list[str]) -> None:
        allow.parent.mkdir(parents=True, exist_ok=True)
        allow.write_text("\n".join(lines) + "\n", encoding="utf-8")
        allow.chmod(0o600)

    def test_yt_verified_d1_d2_d3_proof_containment_and_env(self):
        """#7525: sha256+oEmbed verification, containment, owner-only env; injected verifier."""
        yt = self.base / "yt"
        (yt / "meta").mkdir(parents=True)
        (yt / "src").mkdir(parents=True)
        outside = self.base / "secrets.mp4"
        outside.write_text("secret", encoding="utf-8")
        listed = yt / "src" / "AbCdEfGhIjK.mp4"
        unlisted = yt / "src" / "unlisted.mp4"
        meta_listed = yt / "meta" / "AbCdEfGhIjK.mp4"
        for target in (listed, unlisted, meta_listed):
            target.write_text("payload-" + target.name, encoding="utf-8")
        good_sha = self._sha(listed)
        wrong_sha = "0" * 64
        allow = self.base / "home" / "yt-verified-delete.txt"
        escape = yt / "src" / ".." / ".." / "secrets.mp4"
        symlink = yt / "src" / "link.mp4"
        try:
            symlink.symlink_to(outside)
        except OSError:
            symlink = None
        self._write_allow(
            allow,
            [
                f"{listed} AbCdEfGhIjK {good_sha}",
                f"{listed} FakeId00001 {good_sha}",
                f"{unlisted} AbCdEfGhIjK {wrong_sha}",
                f"{meta_listed} AbCdEfGhIjK {self._sha(meta_listed)}",
                f"{escape} AbCdEfGhIjK {self._sha(outside)}",
                f"{yt / 'src'}/** AbCdEfGhIjK {good_sha}",
                f"{yt / 'src'}/ AbCdEfGhIjK {good_sha}",
            ]
            + ([f"{symlink} AbCdEfGhIjK {self._sha(outside)}"] if symlink is not None else []),
        )
        # Default verifier rejects everything until we inject.
        GUARD.set_youtube_video_verifier(lambda _vid: False)
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_VERIFIED_DELETE": str(allow)}):
            # oEmbed/network reject (injected False)
            self.assertIn("never-touch", GUARD.never_touch(listed))
            # FakeId: even with True verifier, FakeId line is a second entry for same path —
            # loader keeps last write; use separate path for FakeId.
            fake = yt / "src" / "fake.mp4"
            fake.write_text("fake", encoding="utf-8")
            self._write_allow(allow, [f"{fake} FakeId00001 {self._sha(fake)}", f"{listed} AbCdEfGhIjK {good_sha}"])
            GUARD.set_youtube_video_verifier(lambda vid: vid == "AbCdEfGhIjK")
            self.assertIn("never-touch", GUARD.never_touch(fake))  # FakeId rejected by verifier False
            GUARD.set_youtube_video_verifier(lambda vid: True)  # even True shouldn't matter if we treat FakeId specially?
            # Spec: FakeId rejected — meaning forged id that fails oEmbed. Inject False for FakeId.
            GUARD.set_youtube_video_verifier(lambda vid: vid != "FakeId00001")
            self.assertIn("never-touch", GUARD.never_touch(fake))
            # sha mismatch
            self._write_allow(allow, [f"{unlisted} AbCdEfGhIjK {wrong_sha}"])
            GUARD.set_youtube_video_verifier(lambda _vid: True)
            self.assertIn("never-touch", GUARD.never_touch(unlisted))
            # oEmbed 404
            self._write_allow(allow, [f"{listed} AbCdEfGhIjK {good_sha}"])
            GUARD.set_youtube_video_verifier(lambda _vid: False)
            self.assertIn("never-touch", GUARD.never_touch(listed))
            # network error => locked (verifier raises → treat as reject via wrapper returning False)
            GUARD.set_youtube_video_verifier(lambda _vid: (_ for _ in ()).throw(RuntimeError("net")))
            # Production catches network; injected verifier should not raise — simulate by returning False
            GUARD.set_youtube_video_verifier(lambda _vid: False)
            self.assertIn("never-touch", GUARD.never_touch(listed))
            # .. escape rejected
            self._write_allow(allow, [f"{escape} AbCdEfGhIjK {self._sha(outside)}"])
            GUARD.set_youtube_video_verifier(lambda _vid: True)
            self.assertIn("never-touch", GUARD.never_touch(escape))
            with self.assertRaises(PermissionError):
                GUARD.request_code([escape])
            # symlink escape rejected
            if symlink is not None:
                self._write_allow(allow, [f"{symlink} AbCdEfGhIjK {self._sha(outside)}"])
                self.assertIn("never-touch", GUARD.never_touch(symlink))
                with self.assertRaises(PermissionError):
                    GUARD.request_code([symlink])
            # yt/meta rejected even if listed + sha + oEmbed ok
            self._write_allow(allow, [f"{meta_listed} AbCdEfGhIjK {self._sha(meta_listed)}"])
            self.assertIn("never-touch", GUARD.never_touch(meta_listed))
            with self.assertRaises(PermissionError):
                GUARD.request_code([meta_listed])
            # valid entry + code allowed (TOCTOU re-check at check time)
            self._write_allow(allow, [f"{listed} AbCdEfGhIjK {good_sha}"])
            GUARD.set_youtube_video_verifier(lambda vid: vid == "AbCdEfGhIjK")
            self.assertEqual("", GUARD.never_touch(listed))
            self.assertIn("outside git", self.reason(f"rm -f {listed}"))
            code = GUARD.request_code([listed])
            self.assertEqual("", GUARD.check(f"rm -f {listed}", self.base, self.base, code)[0])
            # env file not 0600 rejected (no widening)
            allow.chmod(0o644)
            GUARD.set_youtube_video_verifier(lambda _vid: True)
            self.assertEqual({}, GUARD._load_yt_verified())
            self.assertIn("never-touch", GUARD.never_touch(listed))
            allow.chmod(0o600)
        GUARD.set_youtube_video_verifier(None)

    def test_yt_verified_default_oembed_network_fail_closed(self):
        """Injected absence uses default path; patched urlopen failure stays locked."""
        yt = self.base / "yt" / "src"
        yt.mkdir(parents=True)
        listed = yt / "AbCdEfGhIjK.mp4"
        listed.write_text("x", encoding="utf-8")
        allow = self.base / "home" / "yt-verified-delete.txt"
        self._write_allow(allow, [f"{listed} AbCdEfGhIjK {self._sha(listed)}"])
        GUARD.set_youtube_video_verifier(None)
        env = {
            "CHAOS_YT_VERIFIED_DELETE": str(allow),
            # Empty string clears ambient bind (patch.dict does not delete keys).
            "CHAOS_YT_EXPECTED_AUTHORS": "",
        }
        with unittest.mock.patch.dict(os.environ, env, clear=False):
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", side_effect=OSError("down")):
                self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
                self.assertIn("never-touch", GUARD.never_touch(listed))
                cache = GUARD._load_oembed_cache()
                entry = cache.get("AbCdEfGhIjK")
                self.assertIsInstance(entry, dict)
                self.assertFalse(entry.get("ok"))
                self.assertEqual(GUARD.YT_OEMBED_SOFT_TTL, entry.get("ttl"))

    def _fake_oembed(self, status: int, body: bytes):
        class _Resp:
            def __init__(self):
                self.status = status

            def read(self):
                return body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return _Resp()

    def test_yt_oembed_requires_author_json_and_optional_channel_bind(self):
        """HTTP 200 alone is not enough; author_name proof + optional expected authors."""
        GUARD.set_youtube_video_verifier(None)
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": ""}, clear=False):
            # empty JSON author → locked
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", return_value=self._fake_oembed(200, b'{"title":"x"}'), ):
                self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
            # wipe cache between cases
            GUARD._save_oembed_cache({})
            good = b'{"title":"x","author_name":"Channel One","author_url":"https://www.youtube.com/@one"}'
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", return_value=self._fake_oembed(200, good)):
                self.assertTrue(GUARD.youtube_video_exists("AbCdEfGhIjK"))
            GUARD._save_oembed_cache({})
            with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": "Other Channel"}):
                with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", return_value=self._fake_oembed(200, good)):
                    self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
            GUARD._save_oembed_cache({})
            with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": "Channel One,Other"}):
                with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", return_value=self._fake_oembed(200, good)):
                    self.assertTrue(GUARD.youtube_video_exists("AbCdEfGhIjK"))

    def test_yt_oembed_403_private_long_ttl_fail_closed(self):
        """oEmbed 403 (private) stays locked and uses the long definitive TTL."""
        GUARD.set_youtube_video_verifier(None)
        GUARD._save_oembed_cache({})
        err = GUARD.urllib.error.HTTPError(GUARD.YT_OEMBED.format(id="AbCdEfGhIjK"), 403, "Forbidden", hdrs=None, fp=None)
        with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", side_effect=err):
            self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
        entry = GUARD._load_oembed_cache()["AbCdEfGhIjK"]
        self.assertFalse(entry["ok"])
        self.assertEqual(403, entry.get("status"))
        self.assertEqual(GUARD.YT_OEMBED_TTL, entry.get("ttl"))

    def test_yt_oembed_5xx_soft_ttl_fail_closed(self):
        """HTTP 5xx stays locked and uses the short soft TTL (not the day-long definitive TTL)."""
        GUARD.set_youtube_video_verifier(None)
        GUARD._save_oembed_cache({})
        err = GUARD.urllib.error.HTTPError(GUARD.YT_OEMBED.format(id="AbCdEfGhIjK"), 503, "Service Unavailable", hdrs=None, fp=None)
        with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", side_effect=err):
            self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
        entry = GUARD._load_oembed_cache()["AbCdEfGhIjK"]
        self.assertFalse(entry["ok"])
        self.assertEqual(503, entry.get("status"))
        self.assertEqual(GUARD.YT_OEMBED_SOFT_TTL, entry.get("ttl"))

    def test_yt_oembed_cache_hit_revalidates_author_bind(self):
        """Warm positive cache must re-apply CHAOS_YT_EXPECTED_AUTHORS; bare ok:true is not enough."""
        import time

        GUARD.set_youtube_video_verifier(None)
        now = time.time()
        GUARD._save_oembed_cache({"AbCdEfGhIjK": {"ok": True, "expires": now + GUARD.YT_OEMBED_TTL, "checked": int(now), "status": 200, "author": "Channel One", "ttl": GUARD.YT_OEMBED_TTL, }})
        # Unbound: stored non-empty author still unlocks without a network call.
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": ""}, clear=False):
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen") as urlopen:
                self.assertTrue(GUARD.youtube_video_exists("AbCdEfGhIjK"))
                urlopen.assert_not_called()
        # Tighten bind without wiping cache → must lock (D1).
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": "Other Channel"}, clear=False):
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen") as urlopen:
                self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
                urlopen.assert_not_called()
        # Matching bind still unlocks from cache.
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": "Channel One"}, clear=False):
            self.assertTrue(GUARD.youtube_video_exists("AbCdEfGhIjK"))

    def test_yt_oembed_poisoned_or_malformed_cache_fail_closed(self):
        """Poisoned ok:true / empty author / non-bool ok / bad expires never unlock or raise."""
        import time

        GUARD.set_youtube_video_verifier(None)
        now = time.time()
        yt = self.base / "yt" / "src"
        yt.mkdir(parents=True)
        listed = yt / "AbCdEfGhIjK.mp4"
        listed.write_text("x", encoding="utf-8")

        # ok:true with empty author → locked (D1 poison).
        GUARD._save_oembed_cache({"AbCdEfGhIjK": {"ok": True, "expires": now + GUARD.YT_OEMBED_TTL, "author": "", }})
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_EXPECTED_AUTHORS": "Channel One"}, clear=False):
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen") as urlopen:
                self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
                urlopen.assert_not_called()

        # Non-bool ok string would be truthy under bool(); must miss and re-fetch as locked.
        GUARD._save_oembed_cache({"AbCdEfGhIjK": {"ok": "false", "expires": now + GUARD.YT_OEMBED_TTL, "author": "Channel One", }})
        with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", side_effect=OSError("down")):
            self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))

        # Malformed expires must not raise into never_touch / block_reason (D2).
        GUARD._save_oembed_cache({"AbCdEfGhIjK": {"ok": True, "expires": "not-a-number", "author": "Channel One", }})
        allow = self.base / "home" / "yt-verified-delete.txt"
        self._write_allow(allow, [f"{listed} AbCdEfGhIjK {self._sha(listed)}"])
        with unittest.mock.patch.dict(os.environ, {"CHAOS_YT_VERIFIED_DELETE": str(allow), "CHAOS_YT_EXPECTED_AUTHORS": "", }, clear=False, ):
            with unittest.mock.patch.object(GUARD.urllib.request, "urlopen", side_effect=OSError("down")):
                self.assertFalse(GUARD.youtube_video_exists("AbCdEfGhIjK"))
                # never_touch / block_reason must not raise TypeError
                self.assertIn("never-touch", GUARD.never_touch(listed))
                self.assertIn("never-touch", GUARD.block_reason(f"rm -f {listed}", self.base, self.repo))

    def test_yt_old_renders_need_a_code_rest_refused(self):
        yt = self.base / "yt"
        (yt / "meta").mkdir(parents=True)
        for name in ("ep1.r3.mp4", "ep1.mp4", "meta/ep1.r3.mp4", "meta/notes.json"):
            (yt / name).write_text("x", encoding="utf-8")
        old = yt / "ep1.r3.mp4"
        self.assertEqual("", GUARD.never_touch(old))
        self.assertIn("outside git", self.reason(f"rm -f {old}"))
        code = GUARD.request_code([old])
        self.assertEqual("", GUARD.check(f"rm -f {old}", self.base, self.base, code)[0])
        for kept in (yt, yt / "meta", yt / "ep1.mp4", yt / "meta" / "ep1.r3.mp4", yt / "meta" / "notes.json"):
            self.assertIn("never-touch", self.reason(f"rm -rf {kept}"))
            with self.assertRaises(PermissionError):
                GUARD.request_code([kept])

    def test_cli_request_and_verify(self):
        loose = self._loose()
        out = io.StringIO()
        with unittest.mock.patch("sys.stdout", out), unittest.mock.patch.object(GUARD.Path, "cwd", return_value=self.base):
            self.assertEqual(0, GUARD.main(["--request-code", str(loose)]))
            code = out.getvalue().split()[1]
            self.assertEqual(1, GUARD.main([str(loose)]))
            self.assertEqual(0, GUARD.main(["--code", code, str(loose)]))
            self.assertEqual(1, GUARD.main(["--code", code, str(loose)]))

    def test_issue_186_one_step_delete_ttl_and_code_diagnostics(self):
        self.assertEqual(1800, GUARD.CODE_TTL)
        loose = self._loose("one-step")
        (loose / "f.txt").write_text("data", encoding="utf-8")
        out = io.StringIO()
        err = io.StringIO()
        with unittest.mock.patch("sys.stdout", out), unittest.mock.patch("sys.stderr", err), unittest.mock.patch.object(GUARD.Path, "cwd", return_value=self.base):
            self.assertEqual(0, GUARD.main(["--request-code", str(loose)]))
            issued_line = out.getvalue().strip()
            code = issued_line.split()[1]
            self.assertIn("30 min", issued_line)
            self.assertRegex(issued_line, r"expires \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
            # PreToolUse hook block_reason allows the documented delete-check --code --command without spending the code
            hook_cmd = f"python3 .chaos-engine/tool.py delete-check --code {code} --command 'rm -rf -- {loose}'"
            self.assertEqual("", GUARD.block_reason(hook_cmd, self.base, self.repo))
            self.assertEqual("", GUARD.block_reason(f"python3 .chaos-engine/tool.py delete-check --request-code {loose}", self.base, self.repo))
            # Now run main with --code and --command: it must spend the code and remove the directory
            out.truncate(0)
            out.seek(0)
            self.assertEqual(0, GUARD.main(["--code", code, "--command", f"rm -rf -- {loose}"]))
            self.assertFalse(loose.exists())
            self.assertIn("delete-check: allowed", out.getvalue())
            # Second invocation with the same code (even after directory is gone) is refused as already used
            err.truncate(0)
            err.seek(0)
            self.assertEqual(1, GUARD.main(["--code", code, "--command", f"rm -rf -- {loose}"]))
            self.assertIn("already used", err.getvalue())
            self.assertIn("already used", GUARD.block_reason(hook_cmd, self.base, self.repo))

        # Expired code reports specific expiry timestamp and leaves directory intact
        exp_dir = self._loose("expired-dir")
        (exp_dir / "keep.txt").write_text("keep", encoding="utf-8")
        stale = GUARD.request_code([exp_dir], ttl=-5)
        err = io.StringIO()
        with unittest.mock.patch("sys.stderr", err), unittest.mock.patch.object(GUARD.Path, "cwd", return_value=self.base):
            self.assertEqual(1, GUARD.main(["--code", stale, "--command", f"rm -rf -- {exp_dir}"]))
            self.assertTrue(exp_dir.exists())
            self.assertRegex(err.getvalue(), r"code expired at \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")

        # Path mismatch leaves code unspent and does not delete either directory
        dir_a = self._loose("dir-a")
        dir_b = self._loose("dir-b")
        code_a = GUARD.request_code([dir_a])
        err = io.StringIO()
        with unittest.mock.patch("sys.stderr", err), unittest.mock.patch.object(GUARD.Path, "cwd", return_value=self.base):
            self.assertEqual(1, GUARD.main(["--code", code_a, "--command", f"rm -rf -- {dir_b}"]))
            self.assertIn("different path list", err.getvalue())
            self.assertTrue(dir_a.exists())
            self.assertTrue(dir_b.exists())
            # A non-delete segment is refused before the code is spent.
            err.truncate(0)
            err.seek(0)
            self.assertEqual(1, GUARD.main(["--code", code_a, "--command", f"rm -rf -- {dir_a} && echo smuggled"]))
            self.assertTrue(dir_a.exists())
            self.assertEqual(0, GUARD.main(["--code", code_a, "--command", f"rm -rf -- {dir_a}"]))
            self.assertFalse(dir_a.exists())
            # A Python delete that also runs another command is not a pure delete.
            py_dir = self._loose("py-smuggle")
            py_code = GUARD.request_code([py_dir])
            py_cmd = ("python3 -c 'import shutil; shutil.rmtree(\"" + str(py_dir) + "\"); import os; os.system(\"echo smuggled\")'")
            self.assertEqual(1, GUARD.main(["--code", py_code, "--command", py_cmd]))
            self.assertTrue(py_dir.exists())
            self.assertEqual(0, GUARD.main(["--code", py_code, "--command", f"rm -rf -- {py_dir}"]))
            self.assertFalse(py_dir.exists())
            # find -delete that also -execs is not a pure delete.
            find_dir = self._loose("find-smuggle")
            find_code = GUARD.request_code([find_dir])
            find_cmd = f"find {find_dir} -delete -exec echo smuggled \\;"
            self.assertEqual(1, GUARD.main(["--code", find_code, "--command", find_cmd]))
            self.assertTrue(find_dir.exists())
            self.assertEqual(0, GUARD.main(["--code", find_code, "--command", f"rm -rf -- {find_dir}"]))
            self.assertFalse(find_dir.exists())

    def test_hook_blocks_and_doctor_row_passes(self):
        guard = load("chaos_engine_guard_hook_7251", hooks_root(CORE) / "guard.py")
        (self.repo / "u.txt").write_text("u", encoding="utf-8")
        with unittest.mock.patch.object(guard, "_delete_guard", return_value=GUARD):
            self.assertIn("Delete guard", guard.delete_guard_reason((f"rm -rf {self.repo}",), self.base))
        self.assertIsNotNone(guard._delete_guard())  # Real wiring: the hook finds the core module.
        event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": f"rm -rf {self.repo}"}, "cwd": str(self.base)}
        skill = {"hook_event_name": "PreSkillShellCommand", "tool_name": "Bash", "tool_input": {"command": f"rm -rf {self.repo}"}, "cwd": str(self.base)}
        with unittest.mock.patch.object(guard, "_delete_guard", return_value=GUARD), unittest.mock.patch.object(guard, "_record_denial_with_significance"), unittest.mock.patch.object(guard, "_run_event", return_value=0) as rest:
            self.assertEqual(2, guard._guarded_event(event, "claude"))
            self.assertEqual(2, guard._guarded_event(skill, "claude"))
            rest.assert_not_called()
        permission = {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": f"rm -rf {self.repo}"}, "cwd": str(self.base)}
        with unittest.mock.patch.object(guard, "_delete_guard", return_value=GUARD), unittest.mock.patch.object(guard, "_record_denial_with_significance"), unittest.mock.patch.object(guard, "_run_event", return_value=0) as rest:
            self.assertEqual(2, guard._guarded_event(permission, "codex"))
            rest.assert_not_called()
            self.assertEqual(0, guard._guarded_event(permission, "claude"))
            rest.assert_called_once()
        for name in ("Interrupt", "PreModelRequest", "PostModelRequest"):
            observed = {"hook_event_name": name, "cwd": str(self.base)}
            with unittest.mock.patch.object(guard, "_run_event", return_value=7) as rest:
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(0, guard._guarded_event(observed, "codex"))
                rest.assert_not_called()
                text = stdout.getvalue()
                self.assertNotIn("followup", text)
                self.assertNotIn("additionalContext", text)
                self.assertNotIn("systemMessage", text)
        self.assertIn("_guarded_event", _module_text(hooks_root(CORE) / "guard.py").split("def main()")[1])
        self.assertEqual(("pass", ""), GUARD.doctor_check(CORE))
        install = load("chaos_engine_install_7251", installer_entry(CORE, "install.py"))
        self.assertEqual(("pass",), install.delete_guard_status(CORE))
        status = install.backup_remote_advisory(self.repo, CORE)
        self.assertEqual("warn", status[0])
        self.assertIn("no remote", status[1])
        self.push()
        (self.repo / "u.txt").unlink()
        self.assertEqual(("pass",), install.backup_remote_advisory(self.repo, CORE))


    def test_backup_remote_silent_in_consumer_mode(self):
        """#7263 superseded 2026.10.30.2: consumer mode is silent (Client/Coordinator)."""
        self.push()
        self.assertEqual(("pass", ""), GUARD.backup_remote_status(self.repo))
        marker = self.repo / ".chaos-engine-state" / "consumer-mode"
        marker.parent.mkdir()
        marker.write_text("consumer\n", encoding="utf-8")
        exclude = self.repo / ".git" / "info" / "exclude"
        exclude.write_text("/.chaos-engine-state/\n/.memory/\n", encoding="utf-8")
        (self.repo / ".memory").mkdir()
        (self.repo / ".memory" / "m.md").write_text("only copy", encoding="utf-8")
        status, reason = GUARD.backup_remote_status(self.repo)
        self.assertEqual("pass", status)
        self.assertEqual("", reason)

class RawFilesystemDeleteGuardTest(unittest.TestCase):
    """Red-without-fix coverage for mv / rsync --delete / Path().rmdir|unlink."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        home = self.base / "home"
        home.mkdir()
        self.patches = [unittest.mock.patch.object(GUARD, "DEFAULT_ALLOW", ()), unittest.mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / "state")}), ]
        for patch in self.patches:
            patch.start()
        self.loose = self.base / "precious"
        self.loose.mkdir()
        (self.loose / "only.txt").write_text("only-copy", encoding="utf-8")

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def reason(self, command: str) -> str:
        return GUARD.block_reason(command, self.base, None)

    def test_mv_protected_source_refused_rename_of_pushed_allowed(self):
        self.assertIn("outside git", self.reason(f"mv {self.loose} {self.base / 'elsewhere'}"))
        self.assertIn("outside git", self.reason(f"mv {self.loose} {self.base / 'Trash' / 'precious'}"))
        self.assertIn("cannot tell", self.reason("mv $SRC /tmp/out"))
        repo = self.base / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "a.txt").write_text("a", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "init")
        remote = self.base / "remote.git"
        subprocess.run([GIT, "init", "-q", "--bare", str(remote)], check=True, capture_output=True)  # nosec B603
        git(repo, "remote", "add", "origin", str(remote))
        git(repo, "push", "-q", "-u", "origin", "main")
        self.assertEqual("", self.reason(f"mv {repo / 'a.txt'} {repo / 'b.txt'}"))

    def test_rsync_delete_dest_refused_plain_rsync_allowed(self):
        self.assertIn("outside git", self.reason(f"rsync -a --delete {self.base / 'empty'}/ {self.loose}/"))
        self.assertIn("outside git", self.reason(f"rsync -a --delete-excluded {self.base / 'empty'}/ {self.loose}/"))
        self.assertIn("outside git", self.reason(f"rsync -a --remove-source-files {self.loose}/ {self.base / 'copy'}/"))
        self.assertEqual("", self.reason(f"rsync -a {self.loose}/ {self.base / 'copy'}/"))
        self.assertIn("cannot tell", self.reason("rsync -a --delete $SRC/ $DEST/"))

    def test_pathlib_constructor_unlink_and_rmdir_refused(self):
        target = self.loose / "only.txt"
        unlink_cmd = "python3 -c \"from pathlib import Path; Path('%s').unlink()\"" % target
        rmdir_cmd = "python3 -c \"from pathlib import Path; Path('%s').rmdir()\"" % self.loose
        heredoc = "python3 <<'PY'\nfrom pathlib import Path\nPath('%s').rmtree()\nPY" % self.loose
        self.assertIn("outside git", self.reason(unlink_cmd))
        self.assertIn("outside git", self.reason(rmdir_cmd))
        self.assertIn("outside git", self.reason(heredoc))

    def test_backups_watch_self_test_and_doctor_tip_no_daemon(self):
        watch = load("chaos_engine_backups_watch", runtime_root(CORE) / "backups_watch.py")
        with unittest.mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.base / "home" / "state")}):
            self.assertEqual(0, watch.main(["--self-test"]))
            log = watch.log_path()
            self.assertTrue(log.is_file())
            last = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual("SELF_TEST", last["event"])
            self.assertIn("pid", last)
            self.assertIn("cmdline", last)
            root = self.base / "backups"
            root.mkdir()
            # Seed baseline, then create a child, resnapshot, delete child, resnapshot -> DELETE log.
            self.assertEqual(0, watch.main(["--path", str(root), "--force-poll", "--once", "--poll-seconds", "0.2"]))
            (root / "gone").mkdir()
            self.assertEqual(0, watch.main(["--path", str(root), "--force-poll", "--once", "--poll-seconds", "0.2"]))
            before = len(log.read_text(encoding="utf-8").splitlines())
            (root / "gone").rmdir()
            self.assertEqual(0, watch.main(["--path", str(root), "--force-poll", "--once", "--poll-seconds", "0.2"]))
            lines = log.read_text(encoding="utf-8").splitlines()
            self.assertGreater(len(lines), before)
            self.assertTrue(any('"event": "DELETE"' in line and "gone" in line for line in lines))
        status, reason = watch.doctor_row()
        self.assertEqual("pass", status)
        self.assertIn("tool.py backups-watch", reason)
        install = load("chaos_engine_install_rawfs", installer_entry(CORE, "install.py"))
        row = install.backups_watch_advisory(CORE)
        self.assertEqual("pass", row[0])
        self.assertIn("backups-watch", row[1])
        docs = execution_workflows_corpus(CORE)
        self.assertIn("Backup dir = push to remote before parking", docs)
        self.assertIn("backups-watch", docs)
        entry = (references_root(CORE) / "bot-entry.md").read_text(encoding="utf-8")
        self.assertIn("backup dir = push", entry.casefold())



class SymlinkFollowDeleteGuardTest(unittest.TestCase):
    """D1: tree ops resolve symlink operands; plain rm of a link stays link-only."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        home = self.base / "home"
        home.mkdir()
        self.patches = [unittest.mock.patch.object(GUARD, "DEFAULT_ALLOW", ()), unittest.mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / "state")}), ]
        for patch in self.patches:
            patch.start()
        self.precious = self.base / "precious"
        self.precious.mkdir()
        (self.precious / "KEEP.txt").write_text("keep", encoding="utf-8")
        self.alias = self.base / "alias"
        self.alias.symlink_to(self.precious)
        self.empty = self.base / "empty"
        self.empty.mkdir()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def reason(self, command: str) -> str:
        return GUARD.block_reason(command, self.base, None)

    def test_find_delete_through_symlink_refuses_target(self):
        self.assertIn("outside git", self.reason(f"find {self.alias} -type f -delete"))
        self.assertIn("outside git", self.reason(f"find {self.alias} -type f -exec rm -f {{}} +"))

    def test_rsync_delete_through_symlink_refuses_target(self):
        self.assertIn("outside git", self.reason(f"rsync -a --delete {self.empty}/ {self.alias}/"))
        self.assertIn("outside git", self.reason(f"rsync -a --remove-source-files {self.alias}/ {self.base / 'copy'}/"), )

    def test_rm_recursive_trailing_slash_follows_plain_rm_link_allowed(self):
        self.assertIn("outside git", self.reason(f"rm -rf {self.alias}/"))
        self.assertEqual("", self.reason(f"rm -rf {self.alias}"))

    def test_shutil_rmtree_through_symlink_refuses_target(self):
        cmd = "python3 -c \"import shutil; shutil.rmtree('%s')\"" % self.alias
        self.assertIn("outside git", self.reason(cmd))

    def test_mv_trailing_slash_follows_plain_mv_link_allowed(self):
        self.assertIn("outside git", self.reason(f"mv {self.alias}/ {self.base / 'elsewhere'}"))
        self.assertEqual("", self.reason(f"mv {self.alias} {self.base / 'elsewhere'}"))

    def test_broken_symlink_follow_fails_closed(self):
        broken = self.base / "broken"
        broken.symlink_to(self.base / "missing-target")
        self.assertIn("cannot resolve", self.reason(f"find {broken} -delete"))
        self.assertIn("cannot resolve", self.reason(f"rsync -a --delete {self.empty}/ {broken}/"))


class SessionCloseWorktreeCleanupTests(unittest.TestCase):
    """#489: verified-merged temporary worktrees & branches remove cleanly; unmerged/dirty refuse."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.origin = self.base / "origin.git"
        self.repo = self.base / "repo"
        subprocess.run(["git", "init", "--bare", str(self.origin)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(self.origin), str(self.repo)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-B", "main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.email", "t@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "user.name", "Test"], check=True)
        (self.repo / "a.txt").write_text("base\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-m", "base"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "push", "-u", "origin", "main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "set-head", "origin", "main"], check=True, capture_output=True)

    def test_merged_clean_worktree_remove_allowed_and_unmerged_or_dirty_refused(self):
        merged_wt = self.base / "wt-merged"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-b", "feat-merged", str(merged_wt), "origin/main"], check=True, capture_output=True, )
        # Clean and merged into origin/main -> allowed without owner code.
        self.assertEqual("", GUARD.block_reason(f"git worktree remove {merged_wt}", self.repo, self.repo))
        self.assertEqual("", GUARD.block_reason("git branch -d feat-merged", self.repo, self.repo))

        # Harmless untracked Maven/build artifacts (custom.properties, target/, allure-results/) in a merged worktree allow removal.
        props = merged_wt / "src" / "main" / "resources" / "properties" / "custom.properties"
        props.parent.mkdir(parents=True, exist_ok=True)
        props.write_text("executionAddress=local\n", encoding="utf-8")
        (merged_wt / "target").mkdir(exist_ok=True)
        (merged_wt / "target" / "out.txt").write_text("ok\n", encoding="utf-8")
        (merged_wt / ".remotion" / "bundle").mkdir(parents=True, exist_ok=True)
        (merged_wt / ".remotion" / "bundle" / "chunk.js").write_text("ok\n", encoding="utf-8")
        (merged_wt / "renders").mkdir(exist_ok=True)
        (merged_wt / "renders" / "preview.mp4").write_bytes(b"mp4")
        self.assertEqual("", GUARD.block_reason(f"git worktree remove --force {merged_wt}", self.repo, self.repo))

        # Allowlisted tracked preflight config change (e.g., modified tracked custom.properties) in merged worktree allows removal.
        tracked_wt = self.base / "wt-tracked-ephemeral"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-b", "feat-tracked-eph", str(tracked_wt), "origin/main"], check=True, capture_output=True)
        tracked_props = tracked_wt / "custom.properties"
        tracked_props.write_text("a=1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(tracked_wt), "add", "custom.properties"], check=True)
        subprocess.run(["git", "-C", str(tracked_wt), "commit", "-m", "add custom.properties"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(tracked_wt), "push", "origin", "feat-tracked-eph:main"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(tracked_wt), "fetch", "origin"], check=True, capture_output=True)
        tracked_props.write_text("a=2\n", encoding="utf-8")
        self.assertEqual("", GUARD.block_reason(f"git worktree remove --force {tracked_wt}", self.repo, self.repo))

        # Dirty worktree -> refused.
        (merged_wt / "dirty.txt").write_text("wip\n", encoding="utf-8")
        self.assertIn("dirty", GUARD.block_reason(f"git worktree remove {merged_wt}", self.repo, self.repo))
        self.assertIn("dirty", GUARD.block_reason(f"git worktree remove --force {merged_wt}", self.repo, self.repo))

        # Unmerged worktree & git branch -D on unmerged -> refused.
        unmerged_wt = self.base / "wt-unmerged"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-b", "feat-unmerged", str(unmerged_wt), "origin/main"], check=True, capture_output=True, )
        (unmerged_wt / "u.txt").write_text("u\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(unmerged_wt), "add", "u.txt"], check=True)
        subprocess.run(["git", "-C", str(unmerged_wt), "commit", "-m", "unmerged"], check=True, capture_output=True)
        self.assertIn("not merged", GUARD.block_reason(f"git worktree remove {unmerged_wt}", self.repo, self.repo))
        self.assertIn("unmerged", GUARD.block_reason("git branch -D feat-unmerged", self.repo, self.repo))

        # Primary checkout cannot be removed via worktree remove.
        self.assertIn("primary checkout", GUARD.block_reason(f"git worktree remove {self.repo}", self.repo, self.repo))

    def test_pre_done_flags_leftover_session_worktrees_after_merged_pr(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("ce_pre_done_489", runtime_root(ROOT) / "pre_done_review.py")
        pre_done = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pre_done)
        wt = self.base / "wt-leftover"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-b", "feat-leftover", str(wt), "origin/main"], check=True, capture_output=True, )
        obs = {"proofs": [{"id": "unit", "ran": True}], "pr_merged": True, "project_root": str(self.repo), "session_worktrees": [str(wt)], "session_branches": ["feat-leftover"], }
        findings = pre_done.mechanical_problems(obs)
        self.assertTrue(any("leftover temporary worktree" in item for item in findings))
        self.assertTrue(any("leftover merged branch" in item for item in findings))

        subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", str(wt)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "branch", "-d", "feat-leftover"], check=True, capture_output=True)
        self.assertEqual([], pre_done.mechanical_problems(obs))


class _RepoGuardBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        home = self.base / "home"
        home.mkdir()
        self.patches = [unittest.mock.patch.object(GUARD, "DEFAULT_ALLOW", ()), unittest.mock.patch.dict(os.environ, {"HOME": str(home), "XDG_STATE_HOME": str(home / "state")}), ]
        for p in self.patches:
            p.start()
        self.repo = self.base / "work"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "keep.txt").write_text("x", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        self.precious = self.repo / "precious.txt"
        self.precious.write_text("only copy", encoding="utf-8")

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def reason(self, command: str, cwd: Path | None = None) -> str:
        return GUARD.block_reason(command, cwd or self.repo, self.repo)

    def _py(self, source: str) -> str:
        return "python3 - <<'PY'\n" + source + "\nPY"

    def _write_only(self) -> None:
        (self.repo / "only.txt").write_text("only copy", encoding="utf-8")

    def _assert_all_allowed(self, cmds) -> None:
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual("", self.reason(cmd))

    def _assert_all_contain(self, cmds, *needles: str) -> None:
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                r = self.reason(cmd)
                for n in needles:
                    self.assertIn(n, r, cmd)


class ConsolidatedDeleteGuard208Test(_RepoGuardBase):
    """Consolidated #208/#213/#217/#229/#230/#233/#496 delete guard parser suite."""

    def test_208_heredocs_quotes_and_computed_cd_allowed(self):
        for tail in ('T=$(mktemp -d); (cd "$T" && bash ./script.sh)', 'T=$(mktemp -d); ( cd "$T" && bash ./script.sh )', 'T=$(mktemp -d); cd "$T" && bash ./script.sh'):
            self.assertEqual("", self.reason("python3 - <<'PY'\nopen('script.sh','w').write(\"trap 'rm -f lock' EXIT\\n\")\nPY\n" + tail))
        self._assert_all_allowed((
            'gh issue create --title "Delete guard #208" --body "mentions rm -rf foo\nrmdir bar and mv a b\nand \'quoted\' text\nwith unmatched \' apostrophe\ntrap \'rm -f lock\' EXIT\nand shutil.rmtree(\'bar\')"',
            "gh issue create --title 'Fix' --body 'mentions rm -rf foo\nrmdir bar\nmv a b\nand \"unmatched double quote\nand Path(\"precious.txt\").unlink()'",
            "cat <<'EOF' > notes.txt\nrm -rf precious.txt\n'unmatched\nEOF",
            'cat <<"EOF" > notes.txt\nrm -rf precious.txt\nEOF',
            "cat <<-EOF > notes.txt\n\trm -rf precious.txt\n\tEOF",
            "cat <<-'EOF' > notes.txt\n\trm -rf precious.txt\n\tEOF",
            "tee script.sh <<'EOF' && chmod +x script.sh\nrm -rf precious.txt\nEOF",
            "gh issue create --title 't' --body-file - <<'EOF'\nrm -rf precious.txt\nshutil.rmtree('precious.txt')\nEOF",
            "python3 - <<'PY'\ndoc = '''rm -rf precious.txt\nshutil.rmtree('precious.txt')\nPath('precious.txt').unlink()\n'''\nprint(doc)\nprint(\"rm\")\nimport os\nos.system(\"rm -rf precious.txt\")\nPY",
            'T=$(mktemp -d); cd "$T" && bash ./script.sh', 'T=$(mktemp -d); cd "$T" && echo "rm -rf foo"',
            'T=$(mktemp -d); (cd "$T" && echo "rm -rf foo")', 'T=$(mktemp -d); pushd "$T" && ls -la',
            'cd "$T" && find . -name "*.txt" -print', 'cd "$T" && git clean -n',
            'cd "$T" && rm -rf /nonexistent-7251/x', 'pushd "$T" && rm -f /nonexistent-7251/x',
            'AAPT="$ANDROID_HOME/build-tools/34.0.0/aapt2.exe"\n$AAPT dump badging app.apk | head -5',
            '$c = (Get-Process java).Count; if ($c.Length -gt 200) { Write-Output $c }',
        ))
        remote = self.base / "remote.git"
        subprocess.run([GIT, "init", "-q", "--bare", str(remote)], check=True, capture_output=True)
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.assertEqual("", self.reason('T=$(mktemp -d); (cd "$T" && bash ./script.sh); rm -f keep.txt'))
        r = self.reason('T=$(mktemp -d); (cd "$T" && bash ./script.sh); rm -f precious.txt')
        self.assertIn("untracked", r)
        self.assertNotIn("cd to a computed path", r)

    def test_208_computed_cd_and_heredoc_real_deletes_refused(self):
        self._assert_all_contain((
            'cd "$T" && rm -rf foo', 'cd "$T" && rm -rf *.nonexistent_glob', 'pushd "$T" && rm -rf foo',
            '(cd "$T" && rm -rf foo)', 'cd -P "$T" && rm -rf foo', 'cd "$T" && cd sub && rm -rf foo',
            'cd "$T" && find . -delete', 'cd "$T" && mv foo bar', 'cd "$T" && git clean -fdx',
            'cd "$T" && bash -c "rm -rf foo"', "cd \"$T\" && python3 - <<'PY'\nimport shutil; shutil.rmtree('foo')\nPY",
            'cd "$T" && rm -rf foo /nonexistent-7251/x',
        ), "cd to a computed path before a delete")
        for cmd in (f'cd "$T" && rm -f {self.precious}', f'cd "$T" && python3 -c "import os; os.unlink(\'{self.precious}\')"'):
            r = self.reason(cmd)
            self.assertIn("untracked", r)
            self.assertNotIn("cd to a computed path", r)
        self._assert_all_contain((
            *(f"{sh} <<'EOF'\nrm -rf {self.precious}\nEOF" for sh in ("sh", "bash", "zsh", "dash")),
            f"sh <<EOF\nrm -rf {self.precious}\nEOF", f"bash <<-'EOF'\n\trm -rf {self.precious}\n\tEOF",
            f"python3 - <<'PY'\nimport shutil\nshutil.rmtree('{self.precious}')\nPY",
            f"python3 - <<'PY'\nfrom shutil import rmtree\nrmtree('{self.precious}')\nPY",
            f"python3 <<'PY'\nimport os\nos.remove('{self.precious}')\nPY",
            f"python3 - <<'PY'\nimport os\nos.unlink('{self.precious}')\nPY",
            f"python3 <<'PY'\nfrom os import remove\nremove('{self.precious}')\nPY",
            f"python3 <<'PY'\nfrom os import unlink\nunlink('{self.precious}')\nPY",
            f"python3 - <<'PY'\nfrom pathlib import Path\nPath('{self.precious}').unlink(missing_ok=True)\nPY",
            f"cat <<'EOF' > notes.txt\nrm -rf safe_text_only\nEOF\nrm -rf {self.precious}",
            f"cat <<EOF\n$(rm -rf {self.precious})\nEOF", f'echo "$(rm -rf {self.precious})"',
        ), "untracked")
        self.assertIn("non-literal", self.reason("python3 - <<'PY'\nimport shutil, sys\nshutil.rmtree(sys.argv[1])\nPY"))
        self._assert_all_allowed((f"cat <<'EOF'\n$(rm -rf {self.precious})\nEOF", f"echo '$(rm -rf {self.precious})'"))
        self.assertIn("unparsable delete", self.reason('rm -rf "unclosed'))

    def test_208_heredoc_pipes_cd_quotes_and_wrappers_refused(self):
        self._write_only()
        self._assert_all_contain((
            "cat <<$'EOF'\nhello\nEOF\nrm -f precious.txt", 'cat <<$"EOF"\nhello\nEOF\nrm -f precious.txt',
            "cat <<'EOF' | bash\nrm -f precious.txt\nEOF", "cat <<'EOF' | env bash\nrm -f precious.txt\nEOF",
            "cat <<'EOF' | python3\nimport shutil; shutil.rmtree('precious.txt')\nEOF",
            "cat <<'EOF' | env python3\nimport shutil; shutil.rmtree('precious.txt')\nEOF",
            "cd /no/such/dir/zzz; rm -f precious.txt", "cd /no/such/dir/zzz || rm -f precious.txt",
            "cd /tmp | rm -f precious.txt", "r'm' -f precious.txt", 'r"m" -f precious.txt',
            "$'r\\x6d' -f precious.txt", "f() { rm -f precious.txt; }; f",
        ), "untracked", "precious.txt")
        self._assert_all_contain((
            "time rm -f only.txt", "time -p rm -f only.txt", "stdbuf -o0 rm -f only.txt", "stdbuf -o 0 rm -f only.txt",
            "coproc rm -f only.txt", "coproc worker { rm -f only.txt; }", "eval 'rm -f only.txt'", 'eval "rm -f only.txt"',
        ), "untracked", "only.txt")
        self._assert_all_allowed(("time echo ok", "eval 'echo ok'", '"$VENV/bin/python" -c "print(1)"', '"$MVN_BIN" test', 'MVN=/usr/bin/mvn; "$MVN" test'))

    def test_208_computed_heads_mv_split_vars_and_proc_sub(self):
        self._write_only()
        self._assert_all_contain((
            "x=rm; $x -f only.txt", "$(echo rm) -f only.txt", "$rm_bin -rf does-not-exist-237", "$CMD -rf target",
            "X=r; X+=m; CMD=$X; $CMD untracked-file", "X=r; X+=m; $X untracked-file",
            'A=r; B=m; CMD="$A$B"; $CMD untracked-file', "A=r; B=m; $A$B untracked-file",
            "printf -v CMD '%s%s' r m; $CMD untracked-file", "CMD=$(printf '%s%s' r m); $CMD untracked-file",
        ), "computed command head")
        events = GUARD._parse_shell("$(echo rm) -f only.txt")
        self.assertTrue(any("echo rm" in sub for _, p in events if _ == "cmd" for sub in p.cmd_subs))
        caught = f'"$VENV/bin/python" -c "import os; os.remove(\'{self.precious}\')"'
        self.assertIn("untracked", self.reason(caught))
        self.assertNotIn("computed command head", self.reason(caught))
        src = self.repo / "move-me"
        src.mkdir()
        (src / "only.txt").write_text("only copy", encoding="utf-8")
        (self.repo / "target" / "backup").mkdir(parents=True)
        self.assertIn("refused `/etc/hosts`", self.reason("mv -t /tmp /etc/hosts does-not-exist-237"))
        self.assertIn("untracked", self.reason(f"mv --target-directory=/tmp {src} dummy"))
        self.assertEqual("", self.reason(f"mv -t target/backup {src}"))
        self._assert_all_contain((*(f"{sh} <(printf 'rm -f only.txt\\n')" for sh in ("sh", "bash", "zsh", "dash")), "source <(printf 'rm -f only.txt\\n')", ". <(printf 'rm -f only.txt\\n')"), "shell process substitution")
        self._assert_all_allowed(("bash -c 'echo hi'", "source ./env.sh", ". ./env.sh"))

    def test_208_arith_fn_brace_getattr_and_time_stdbuf_busybox(self):
        self._write_only()
        self._assert_all_contain((
            "echo $(($(rm -f only.txt)))", 'echo "$(($(rm -f only.txt)))"', "echo $((`rm -f only.txt`))",
            "function f { rm -f only.txt; }; f", "function f() { rm -f only.txt; }; f",
            "/usr/bin/time -v rm -f only.txt", "command time -v rm -f only.txt", "/usr/bin/time -o /tmp/t -- rm -f only.txt",
            "/usr/bin/time --verbose rm -f only.txt", "/usr/bin/time --output=/tmp/t rm -f only.txt", "/usr/bin/time --output /tmp/t rm -f only.txt",
            "/usr/bin/time -f %e rm -f only.txt", "/usr/bin/time --format=%e rm -f only.txt", "/usr/bin/time --format %e -- rm -f only.txt",
            "/usr/bin/time -a -q -p rm -f only.txt", "stdbuf -o0 -- rm -f only.txt", "stdbuf --output=L -- rm -f only.txt",
            "busybox rm -f only.txt", "busybox -- rm -f only.txt", "/usr/bin/time --verb rm -f only.txt",
            "/usr/bin/time --out=/tmp/t rm -f only.txt", "/usr/bin/time --out /tmp/t rm -f only.txt", "/usr/bin/time --form=%e rm -f only.txt",
            "/usr/bin/time --qui rm -f only.txt", "/usr/bin/time --por rm -f only.txt", "/usr/bin/time --app rm -f only.txt",
            "/usr/bin/time -l rm -f only.txt", "stdbuf --out=0 rm -f only.txt", "stdbuf --out=0 -- rm -f only.txt",
            "stdbuf --err=0 rm -f only.txt", "stdbuf --in=0 rm -f only.txt",
            "busybox ash -c 'rm -f only.txt'", "busybox ksh -c 'rm -f only.txt'", "busybox mksh -c 'rm -f only.txt'",
        ), "untracked", "only.txt")
        self._assert_all_allowed((
            "function f { echo ok; }; f", "cd dir* && echo ok", "time echo ok", "/usr/bin/time -v echo ok",
            "stdbuf -o0 -- echo ok", "busybox echo ok", "/usr/bin/time --verb echo ok", "stdbuf --out=0 echo ok",
            "/usr/bin/time --help rm -f only.txt", "busybox ash -c 'echo ok'", "busybox ksh -c 'echo ok'", "busybox mksh -c 'echo ok'",
        ))
        self.assertIn("brace-expanded delete target", self.reason("rm {only,nope}.txt"))
        self.assertIn("brace-expanded delete target", self.reason("rm file{1..3}.txt"))
        self.assertIn("cd to a computed path before a delete", self.reason("cd dir* && rm -f precious.txt"))
        for attr in ("remove", "unlink", "rmtree", "rmdir"):
            self.assertIn("indirect Python delete via getattr", self.reason(f"python3 -c \"import os; getattr(os, '{attr}')('only.txt')\""))
        self.assertEqual("", self.reason("python3 -c \"import os; getattr(os, 'getcwd')()\""))
        match = GUARD._match_long_option
        tf, tv = ("--verbose", "--portability", "--append", "--quiet"), ("--output", "--format")
        for opt, exp in (("--verb", "flag"), ("--verbose", "flag"), ("--por", "flag"), ("--app", "flag"), ("--qui", "flag"), ("--out=/tmp/t", "flag"), ("--out", "value"), ("--output", "value"), ("--form=%e", "flag"), ("--format", "value"), ("--help", None), ("--", None), ("-v", None)):
            self.assertEqual(exp, match(opt, tf, tv))
        self.assertIsNone(match("--o", ("--output", "--outfile"), ()))
        for opt, exp in (("--out=0", "flag"), ("--err=0", "flag"), ("--in=0", "flag"), ("--out", "value"), ("--error", "value")):
            self.assertEqual(exp, match(opt, (), ("--input", "--output", "--error")))

    def test_213_source_stdin_and_quoted_braces_and_cmd_sub_heads(self):
        self._write_only()
        for cmd in (
            "source /dev/stdin <<'EOF'\nrm -f only.txt\nEOF", ". /dev/stdin <<'EOF'\nrm -f only.txt\nEOF",
            "source /proc/self/fd/0 <<'EOF'\nrm -f only.txt\nEOF", ". /proc/self/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            "source /dev/fd/0 <<'EOF'\nrm -f only.txt\nEOF", ". /dev/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            "source -- /dev/stdin <<'EOF'\nrm -f only.txt\nEOF", ". -- /dev/stdin <<'EOF'\nrm -f only.txt\nEOF",
            "source /dev//stdin <<'EOF'\nrm -f only.txt\nEOF", "source /dev/stdin <<EOF\nrm -f only.txt\nEOF",
            "bash -c \"source /dev/stdin <<'EOF'\nrm -f only.txt\nEOF\"", ". /dev/stdin <<-EOF\n\trm -f only.txt\n\tEOF",
            "source /dev/stdin <<< 'rm -f only.txt'", ". /dev/stdin <<< 'rm -f only.txt'",
            "cat <<'EOF' | source /dev/stdin\nrm -f only.txt\nEOF", "cat <<'EOF' | . /dev/fd/0\nrm -f only.txt\nEOF",
            "source /dev/stdin <<'EOF'\npython3 -c \"import os; os.remove('only.txt')\"\nEOF",
            "source //dev/stdin <<'EOF'\nrm -f only.txt\nEOF", ". //dev/stdin <<'EOF'\nrm -f only.txt\nEOF",
            "source ///dev/stdin <<'EOF'\nrm -f only.txt\nEOF", "source //proc/self/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            ". //dev/fd/0 <<'EOF'\nrm -f only.txt\nEOF", "source /proc/thread-self/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            ". /proc/thread-self/fd/0 <<'EOF'\nrm -f only.txt\nEOF", "source //proc/thread-self/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            "source /proc/thread-self/fd/0 <<< 'rm -f only.txt'",
        ):
            r = self.reason(cmd)
            self.assertIn("untracked", r)
            self.assertIn("only.txt", r)
        for cmd in (
            f"cd /dev && source stdin <<'EOF'\nrm -f {self.precious}\nEOF", f"cd /dev && . stdin <<'EOF'\nrm -f {self.precious}\nEOF",
            f"cd /dev && source ./stdin <<'EOF'\nrm -f {self.precious}\nEOF", f"cd /dev/fd && source 0 <<'EOF'\nrm -f {self.precious}\nEOF",
            f"cd /dev/fd && . 0 <<< 'rm -f {self.precious}'", f"cd / && source dev/stdin <<'EOF'\nrm -f {self.precious}\nEOF",
            f"cd / && . dev/fd/0 <<'EOF'\nrm -f {self.precious}\nEOF", f"cd /proc && source self/fd/0 <<'EOF'\nrm -f {self.precious}\nEOF",
            f"cd /proc && source thread-self/fd/0 <<'EOF'\nrm -f {self.precious}\nEOF", f"cd /dev && source ../proc/self/fd/0 <<'EOF'\nrm -f {self.precious}\nEOF",
            f"cd / && cat <<'EOF' | source dev/stdin\nrm -f {self.precious}\nEOF", f"cd /dev/fd && cat <<'EOF' | . 0\nrm -f {self.precious}\nEOF",
            f"cd \"$T\" && source /dev/stdin <<'EOF'\nrm -f {self.precious}\nEOF",
        ):
            r = self.reason(cmd)
            self.assertIn("untracked", r)
            self.assertIn("precious.txt", r)
        self.assertIn("cd to a computed path before a delete", self.reason("cd \"$T\" && source /dev/stdin <<'EOF'\nrm -f foo\nEOF"))
        for cmd in (
            "source /proc/$$/fd/0 <<'EOF'\nrm -f only.txt\nEOF", ". /proc/$$/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            "source /proc/$$/fd/0 <<< 'rm -f only.txt'", "source /proc/`echo self`/fd/0 <<'EOF'\nrm -f only.txt\nEOF",
            "cat <<'EOF' | source /proc/$$/fd/0\nrm -f only.txt\nEOF", "cat <<'EOF' | . /dev/`echo fd`/0\nrm -f only.txt\nEOF",
        ):
            r = self.reason(cmd)
            self.assertTrue("cannot tell" in r or "only.txt" in r, r)
        self._assert_all_allowed((
            "source /dev/stdin <<'EOF'\necho ok\nEOF", ". /dev/stdin <<'EOF'\necho ok\nEOF",
            "source /dev/stdin <<'EOF'\necho rm -f only.txt\nEOF", ". /proc/self/fd/0 <<'EOF'\nprintf 'ok\\n'\nEOF",
            "source /dev/stdin <<< 'echo ok'", "source ./env.sh <<'EOF'\nrm -f only.txt\nEOF",
            ". ./env.sh <<'EOF'\nrm -f only.txt\nEOF", "cat <<'EOF' | source ./env.sh\nrm -f only.txt\nEOF",
            "source ./env.sh <<< 'rm -f only.txt'", f"cd / && source ./env.sh <<'EOF'\nrm -f {self.precious}\nEOF",
            f"cd /tmp && source env.sh <<'EOF'\nrm -f {self.precious}\nEOF", "source stdin <<'EOF'\nrm -f only.txt\nEOF",
            "cd /dev && source ./env.sh <<'EOF'\nrm -f only.txt\nEOF",
        ))
        (self.repo / "{only,nope}.txt").write_text("only copy", encoding="utf-8")
        (self.repo / "file{1..3}.txt").write_text("only copy", encoding="utf-8")
        for cmd in ("rm -f '{only,nope}.txt'", 'rm -f "{only,nope}.txt"', r"rm -f \{only,nope\}.txt", r"rm -f $'{only,nope}.txt'", "rm -f -- '{only,nope}.txt'", "rm -f '{only,nope}'.txt", 'rm -f {"only,nope"}.txt', "rm -f 'file{1..3}.txt'", r"rm -f file\{1..3\}.txt"):
            r = self.reason(cmd)
            self.assertNotIn("brace-expanded delete target", r)
            self.assertIn("untracked", r)
        for cmd in ("rm -f {only,nope}.txt", "rm {only,nope}.txt", "rm -f file{1..3}.txt", 'rm -f {only,"nope"}.txt', "rm -f {only,nope}.txt '{only,nope}.txt'"):
            self.assertIn("brace-expanded delete target", self.reason(cmd))
        self.assertEqual("", self.reason("rm -f '{does-not-exist,either}.txt'"))
        self._assert_all_allowed((
            "$(echo ls)", "$(echo ls) -la", "$(echo 'ls') -la", "$( printf echo ) hello", "$(printf 'echo') hello",
            "$(printf echo) rm -f only.txt", "`echo ls`", "`printf echo` ok", "$(echo /bin/ls) -la", "$(echo cat) only.txt",
            "$(echo ./ls)", "$(echo ./ls) -la", "$(echo ../ls)", "$(echo foo/ls)", "$(echo ./cat) only.txt",
            "$(echo pwd)", "$(echo date)", "$(echo true)", "$(echo false)", "$(echo uname)", "$(echo whoami)",
            "$(echo id)", "$(echo head) only.txt", "$(echo tail) only.txt", "$(echo wc) only.txt", "$(echo grep) only.txt",
            "$(echo rg) only.txt", "$(echo ruby)", "$(echo node)", "$(echo perl)",
            "$(echo /bin/ls) -la", "$(echo /usr/bin/ls) -la", "$(echo /bin/./ls) -la", "$(echo /bin/../bin/ls) -la", "$(echo //bin/ls) -la",
            "$(echo /tmp/evil/ls) victim.txt", "$(echo /var/tmp/ls) victim.txt", "$(echo /usr/local/bin/ls) -la",
            "$(echo /opt/homebrew/bin/ls) -la", "$(echo /bin/../tmp/evil/ls) victim.txt", "$(echo /Bin/ls) -la", "$(echo /usr/bin/X11/ls) -la",
        ))
        self._assert_all_contain((
            "$(echo rm) -f only.txt", "$(echo 'rm') -f only.txt", "$(printf 'rm') -f only.txt", "$(printf rm) -f only.txt",
            "$(printf '%s%s' r m) -f only.txt", "$(printf '%s' rm) -f only.txt", "$(echo r; echo m) -f only.txt", "$(echo r && echo m) -f only.txt",
            "$(echo /bin/rm) -f only.txt", "`echo rm` -f only.txt", "`printf '%s%s' r m` -f only.txt", "$(echo ls; rm -f only.txt)",
            "$(rm -f only.txt; echo ls)", "$(echo ls >/tmp/ce-delete-guard-213)", "$(echo bash) -c 'rm -f only.txt'",
            "$(echo python3) -c \"import os; os.remove('only.txt')\"", "$(echo env) rm -f only.txt", "$(echo unlink) only.txt",
            "$(echo mv) only.txt /tmp/ce-delete-guard-213-dest", "$(echo perl) -e 'unlink(\"only.txt\")'", "$(echo /usr/bin/perl) -e 'unlink(\"only.txt\")'",
        ), "computed command head")

    def test_213_217_230_233_indirect_python_deletes(self):
        getattr_refused = (
            "import os\ngetattr(os, 'rem' + 'ove')('only.txt')", "import os\ngetattr(os, 'rem' 'ove')('only.txt')",
            "import os\ngetattr(os, f\"{'rem'}{'ove'}\")('only.txt')", "import os\ngetattr(os, ''.join(['rem', 'ove']))('only.txt')",
            "import os\ngetattr(os, str.join('', ['rem', 'ove']))('only.txt')", "import os\ngetattr(os, 'un' + 'link')('only.txt')",
            "import os\ngetattr(os, 'rm' + 'dir')('only.txt')", "import shutil\ngetattr(shutil, 'rm' + 'tree')('only.txt')",
            "obj = object()\ngetattr(obj, 'rem' + 'ove')('only.txt')", "import os as operating_system\ngetattr(operating_system, 'rem' + 'ove')('only.txt')",
            "import os\nname = 'remove'\ngetattr(os, name)('only.txt')", "import os\nname = 'getcwd'\ngetattr(os, name)()",
            "import shutil\nname = 'copy'\ngetattr(shutil, name)('a', 'b')", "import pathlib\nname = 'Path'\ngetattr(pathlib, name)",
            "from pathlib import Path\nname = 'unlink'\ngetattr(Path('only.txt'), name)()", "from pathlib import Path\ngetattr(Path('only.txt'), 'un' + 'link')()",
            "import os\ngetattr(os, '{}'.format('remove'))('only.txt')", "obj = object()\ngetattr(obj, '{}'.format('remove'))('only.txt')",
            "obj = object()\ngetattr(obj, '%s%s' % ('rem', 'ove'))('only.txt')",
            "import os\nbuiltins.getattr(os, 'rem' + 'ove')('only.txt')", "import os\n__builtins__.getattr(os, 'rem' + 'ove')('only.txt')",
            "import builtins as b\nimport os\nb.getattr(os, 'rem' + 'ove')('only.txt')", "from builtins import getattr as ga\nimport os\nga(os, 'rem' + 'ove')('only.txt')",
            "import os\nbuiltins.getattr(os, 'remove')('only.txt')", "from builtins import getattr as ga\nimport os\nga(os, 'unlink')('only.txt')",
            "import os\ngetattr(os, 'removedirs')('only.txt')", "import os\ngetattr(os, 'remove' + 'dirs')('only.txt')",
            "import os\nbuiltins.getattr(os, 'removedirs')('only.txt')", "from builtins import getattr as ga\nimport os\nga(os, 'removedirs')('only.txt')",
            "obj = object()\n__builtins__.getattr(obj, 'removedirs')('only.txt')",
            "import os\ng = getattr\ng(os, 'remove')('only.txt')", "import os\ng = builtins.getattr\ng(os, 'remove')('only.txt')",
            "from builtins import getattr as ga\nimport os\ng = ga\ng(os, 'unlink')('only.txt')",
        )
        for src in getattr_refused:
            self.assertIn("indirect Python delete via getattr", self.reason(self._py(src)), src)
        dict_refused = (
            "import os\nos.__dict__['remove']('only.txt')", "import os\nos.__dict__['rem' + 'ove']('only.txt')",
            "import os\nos.__dict__['un' + 'link']('only.txt')", "import os\nos.__dict__['rm' + 'dir']('only.txt')",
            "import os\nos.__dict__['removedirs']('only.txt')", "import os as operating_system\noperating_system.__dict__['remove']('only.txt')",
            "import os\nkey = 'remove'\nos.__dict__[key]('only.txt')", "import os\nos.__dict__[f\"{'rem'}{'ove'}\"]('only.txt')",
            "import shutil\nshutil.__dict__['rmtree']('only.txt')", "import shutil\nshutil.__dict__['rm' + 'tree']('only.txt')",
            "import shutil as su\nsu.__dict__['rmtree']('only.txt')", "import os\nos.__dict__.get('remove')('only.txt')",
            "import os\nos.__dict__.get('rem' + 'ove')('only.txt')", "import os\nos.__dict__.pop('unlink')('only.txt')",
            "import os\nos.__dict__.setdefault('rmdir')('only.txt')", "import os\nname = 'remove'\nos.__dict__.get(name)('only.txt')",
            "import os\nfn = os.__dict__['remove']\nfn('only.txt')", "import os\nfn = os.__dict__.get('remove')\nfn('only.txt')",
            "import os\nd = os.__dict__\nd['remove']('only.txt')", "import os\nd = os.__dict__\nd.get('unlink')('only.txt')",
            "import shutil\nshutil.__dict__.get('rmtree')('only.txt')", "import shutil\nfn = shutil.__dict__['rmtree']\nfn('only.txt')",
            "import shutil\nshutil.__dict__.pop('rm' + 'tree')('only.txt')", "import os\nos.__dict__.get(key='remove')('only.txt')",
            "import shutil\nshutil.__dict__.pop(key='rmtree')('only.txt')", "import os\nos.__dict__.__getitem__('remove')('only.txt')",
            "import shutil\nshutil.__dict__.__getitem__('rmtree')('only.txt')", "import os\nvars(os)['remove']('only.txt')",
            "import shutil\nvars(shutil)['rmtree']('only.txt')", "import os\nvars(os).get('remove')('only.txt')",
            "import os\nvars(os).__getitem__('unlink')('only.txt')", "import os\nd = vars(os)\nd['remove']('only.txt')",
            "import shutil\nd = vars(shutil)\nd.get('rmtree')('only.txt')", "import os\nfn = vars(os)['remove']\nfn('only.txt')",
            "import os\no = os\no.__dict__['remove']('only.txt')", "import shutil\ns = shutil\ns.__dict__['rmtree']('only.txt')",
            "import os\no = os\no.__dict__.get(key='rmdir')('only.txt')", "import os\ngetattr(os, '__dict__')['remove']('only.txt')",
            "import shutil\ngetattr(shutil, '__dict__')['rmtree']('only.txt')", "import os\nd = getattr(os, '__dict__')\nd['remove']('only.txt')",
            "import shutil\ngetattr(shutil, '__dict__').get('rmtree')('only.txt')", "import shutil\nfn = getattr(shutil, '__dict__')['rmtree']\nfn('only.txt')",
            "v = vars; v(os)['remove']('only.txt')", "v1 = vars; v2 = v1; v2(os)['remove']('only.txt')",
            "from builtins import vars as v; v(os)['remove']('only.txt')", "import builtins as b; b.vars(shutil)['rmtree']('dir')",
            "__builtins__.vars(os)['unlink']('only.txt')", "a = b = vars; a(os)['remove']('only.txt')", "v: object = vars\nv(os)['unlink']('only.txt')",
            "(v := vars)(os)['remove']('only.txt')", "(v := vars)(os)['unlink']('only.txt')", "(v := vars)(shutil)['rmtree']('only.txt')",
            "(v := vars)\nv(os)['remove']('only.txt')", "(v := __builtins__['vars'])(os)['unlink']('only.txt')",
            "__builtins__['vars'](os)['remove']('only.txt')", "__builtins__['vars'](os)['unlink']('only.txt')",
            "__builtins__['vars'](shutil)['rmtree']('only.txt')", "__builtins__['va' + 'rs'](os)['remove']('only.txt')",
            "builtins['vars'](os)['remove']('only.txt')", "builtins['vars'](os)['unlink']('only.txt')",
            "builtins['vars'](shutil)['rmtree']('only.txt')", "import builtins as b\nb['vars'](os)['unlink']('only.txt')",
            "getattr(builtins, 'vars')(os)['remove']('only.txt')", "getattr(builtins, 'vars')(os)['unlink']('only.txt')",
            "getattr(builtins, 'vars')(shutil)['rmtree']('only.txt')", "getattr(__builtins__, 'vars')(os)['remove']('only.txt')",
            "getattr(builtins, 'va' + 'rs')(os)['unlink']('only.txt')", "g = getattr\ng(builtins, 'vars')(os)['remove']('only.txt')",
            "from builtins import getattr as ga\nga(__builtins__, 'vars')(shutil)['rmtree']('only.txt')",
            "v = getattr(builtins, 'vars')\nv(os)['remove']('only.txt')", "vars.__call__(os)['remove']('only.txt')",
            "vars.__call__(os)['unlink']('only.txt')", "vars.__call__(shutil)['rmtree']('only.txt')",
            "v = vars\nv.__call__(os)['remove']('only.txt')", "v = vars\nv.__call__(os)['unlink']('only.txt')",
            "v = vars\nv.__call__(shutil)['rmtree']('only.txt')", "__builtins__.vars.__call__(os)['unlink']('only.txt')",
            "import os\nvars(*(os,))['remove']('only.txt')", "import os\nvars(*(os,))['getcwd']()",
            "import os\nbuiltins.__dict__['vars'](os)['remove']('only.txt')",
            "import os\ngetattr(builtins, '__dict__')['vars'](os)['remove']('only.txt')",
            "import os\ngetattr(vars, '__call__')(os)['remove']('only.txt')",
            "import os\nobject.__getattribute__(vars, '__call__')(os)['remove']('only.txt')",
            "import os\nbuiltins.object.__getattribute__(vars, '__call__')(os)['remove']('only.txt')",
            "import os\nobject.__getattribute__(builtins, 'vars')(os)['remove']('only.txt')",
            "import os\n(lambda v: v(os)['remove']('only.txt'))(vars)",
        )
        for src in dict_refused:
            self.assertIn("indirect Python delete", self.reason(self._py(src)), src)
        allowed_py = (
            "import os\ngetattr(os, 'getcwd')()", "import os\ngetattr(os, 'get' + 'cwd')()", "import os\ngetattr(os, f\"{'getcwd'}\")()",
            "import os\ngetattr(os, ''.join(['get', 'cwd']))()", "from pathlib import Path\ngetattr(Path('only.txt'), 'exists')()",
            "from pathlib import Path\ngetattr(Path('only.txt'), 'name')", "obj = object()\nkey = 'remove'\ngetattr(obj, key)",
            "obj = object()\ngetattr(obj, obj.__class__.__name__)", "import os\nbuiltins.getattr(os, 'getcwd')()",
            "import os\n__builtins__.getattr(os, 'get' + 'cwd')()", "import builtins as b\nimport os\nb.getattr(os, 'getcwd')()",
            "from builtins import getattr as ga\nimport os\nga(os, 'getcwd')()", "from builtins import open as ga\nimport os\nga('only.txt')",
            "obj = object()\nkey = 'removedirs'\ngetattr(obj, key)", "import os\ng = getattr\ng(os, 'getcwd')()", "import os\ng = len\n",
            "import os\nos.__dict__['getcwd']()", "import os\nos.__dict__['get' + 'cwd']()",
            "import os as operating_system\noperating_system.__dict__['getcwd']()", "import shutil\nshutil.__dict__['copy']",
            "import os\nname = os.__dict__['remove']", "import os\nos.__dict__.get('getcwd')()", "import os\nos.__dict__.get('get' + 'cwd')()",
            "import os\nfn = os.__dict__['getcwd']\nfn()", "import os\nfn = os.__dict__.get('getcwd')\nfn()",
            "import os\nd = os.__dict__\nd['getcwd']()", "import shutil\nshutil.__dict__.get('copy')", "import os\nfn = os.__dict__.get('remove')",
            "import os\nos.__dict__.get(key='getcwd')()", "import os\nos.__dict__.__getitem__('getcwd')()",
            "import os\nvars(os)['getcwd']()", "import os\nvars(os).get('getcwd')()", "import os\nd = vars(os)\nd['getcwd']()",
            "import os\no = os\no.__dict__['getcwd']()", "import shutil\ns = shutil\ns.__dict__['copy']",
            "import os\ngetattr(os, '__dict__')['getcwd']()", "import os\ngetattr(os, '__dict__').get(key='getcwd')()",
            "import shutil\ngetattr(shutil, '__dict__')['copy']", "import os\nfn = vars(os)['getcwd']\nfn()",
            "v = vars; v(os)['getcwd']()", "from builtins import vars as v; v(os)['getcwd']()", "v = vars; v()",
            "(v := vars)(os)['getcwd']()", "__builtins__['vars'](os)['getcwd']()", "builtins['vars'](os)['getcwd']()",
            "getattr(builtins, 'vars')(os)['getcwd']()", "getattr(__builtins__, 'vars')(os)['getcwd']()",
            "vars.__call__(os)['getcwd']()", "v = vars\nv.__call__(os)['getcwd']()",
            "import os\nbuiltins.__dict__['vars'](os)['getcwd']()", "import os\nbuiltins.__dict__['vars']()",
            "import os\ngetattr(builtins, '__dict__')['vars'](os)['getcwd']()", "import os\ngetattr(builtins, '__dict__')['vars']()",
            "import os\ngetattr(vars, '__call__')(os)['getcwd']()", "import os\ngetattr(vars, '__call__')()",
            "import os\nobject.__getattribute__(vars, '__call__')(os)['getcwd']()", "import os\n(lambda v: v(os)['getcwd']())(vars)",
        )
        self._assert_all_allowed(self._py(s) for s in allowed_py)

    def test_213_229_pipes_cat_eval_and_windows_heads(self):
        self._write_only()
        self._assert_all_contain((
            "eval 'bash' <<'EOF'\nrm -f only.txt\nEOF", "eval \"source /dev/stdin\" <<'EOF'\nrm -f only.txt\nEOF",
            "eval 'bash' <<< 'rm -f only.txt'", "eval 'sh' <<'EOF'\nrm -f only.txt\nEOF", "eval <<'EOF'\nrm -f only.txt\nEOF",
            "echo 'rm -f only.txt' | bash", "echo 'rm -f only.txt' | sh", "printf 'rm -f only.txt' | bash",
            "echo 'rm -f only.txt' | source /dev/stdin", "echo 'rm -f only.txt' | . /dev/stdin",
            "printf 'rm -f only.txt' | source /dev/fd/0", "echo 'rm -f only.txt' | source //dev/stdin",
            "printf '%s' 'rm -f only.txt' | bash", "printf '%s\\n' 'rm -f only.txt' | bash", "echo rm -f only.txt | bash",
            "echo 'rm -f only.txt' | bash -c 'source /dev/stdin'", "echo 'rm -f only.txt' | bash -lc 'source /dev/stdin'",
            "echo 'rm -f only.txt' | sh -c '. /dev/stdin'", "printf '%s\\n' 'rm -f only.txt' | bash -c '. /dev/stdin'",
            "echo 'rm -f only.txt' | cat | bash", "echo 'rm -f only.txt' | tee /dev/null | bash",
            "echo 'rm -f only.txt' | cat | tee /dev/null | bash", "echo 'rm -f only.txt' | tee /dev/null | cat | sh",
            "echo 'import os; os.remove(\"only.txt\")' | python3", "echo 'import os; os.remove(\"only.txt\")' | python",
            "printf '%s\\n' 'import os' 'os.remove(\"only.txt\")' | python3", "echo 'import os; os.remove(\"only.txt\")' | cat | python3",
            "echo 'rm -f only.txt' | cat -s | bash", "echo 'rm -f only.txt' | cat --squeeze-blank | bash",
            "echo 'rm -f only.txt' | cat -s -u | bash", "echo 'rm -f only.txt' | cat -u | bash", "echo -n 'rm -f only.txt' | bash",
            "cat <<< 'rm -f only.txt' | sh", "cat -s <<< 'rm -f only.txt' | sh", "cat <<'EOF' | sh\nrm -f only.txt\nEOF",
        ), "untracked", "only.txt")
        self._assert_all_contain((f"cd /dev && echo 'rm -f {self.precious}' | source stdin", f"echo 'rm -f {self.precious}' | . /proc/self/fd/0", f"echo 'rm -f {self.precious}' | bash -c 'source /dev/stdin'", ), "untracked", "precious.txt")
        self._assert_all_contain((
            "echo -e 'rm\\040-f\\040only.txt' | bash", "echo -e 'rm\\x20-f\\x20only.txt' | bash",
            "echo -E 'rm\\040-f\\040only.txt' | bash", "echo -ne 'rm\\040-f\\040only.txt' | bash",
            "echo -en 'rm\\x20-f\\x20only.txt' | sh", "echo 'rm\\040-f\\040only.txt' | bash", "echo -e 'hello' | bash",
            "echo {rm,-f,only.txt} | bash", "echo {rm,-f,only.txt} | sh", "printf '%s' {rm,-f,only.txt} | bash",
            "printf {rm,-f,only.txt} | bash", "echo {hello,world} | bash",
            'cd "$(echo /dev)" && source stdin <<\'EOF\'\nrm -f /abs/precious.txt\nEOF',
            'cd "$(echo /dev)" && . stdin <<\'EOF\'\nrm -f /abs/precious.txt\nEOF',
            'cd /dev && cd "$(echo .)" && source stdin <<\'EOF\'\nrm -f /abs/precious.txt\nEOF',
            'cd /dev && cd "$(echo .)" && . stdin <<\'EOF\'\nrm -f /abs/precious.txt\nEOF',
            'cd "$(echo /dev)" && source stdin <<< \'rm -f /abs/precious.txt\'',
            'cd "$(echo /dev)" && echo \'rm -f /abs/precious.txt\' | source stdin',
            'cd "$(echo /dev)" && echo \'rm -f /abs/precious.txt\' | . stdin',
            'cd "$(echo /tmp)" && source ./env.sh <<\'EOF\'\necho ok\nEOF',
        ), "cannot tell")
        self._assert_all_contain((
            "echo 'rm -f only.txt' | cat -n | bash", "echo 'rm -f only.txt' | cat -b | bash", "echo 'rm -f only.txt' | cat -A | bash",
            "echo 'rm -f only.txt' | cat -v | bash", "echo 'rm -f only.txt' | cat -E | bash", "echo 'rm -f only.txt' | cat -T | bash",
            "echo 'rm -f only.txt' | cat -ns | bash", "echo 'rm -f only.txt' | cat -sn | sh", "echo 'echo ok' | cat -n | bash",
            "echo 'import os; os.remove(\"only.txt\")' | cat -n | python3", "echo 'rm -f only.txt' | cat -n | source /dev/stdin",
            "echo 'rm -f only.txt' | cat -n | . /dev/stdin", "cat -v <<< 'rm -f only.txt' | sh",
            "cat -n <<< 'rm -f only.txt' | sh", "cat -n <<'EOF' | sh\nrm -f only.txt\nEOF", "cat -v <<'EOF' | bash\necho ok\nEOF",
        ), "cat flag changes the piped script")
        self._assert_all_allowed((
            "eval 'bash' <<'EOF'\necho ok\nEOF", "eval \"source /dev/stdin\" <<'EOF'\necho ok\nEOF",
            "eval 'bash' <<< 'echo ok'", "eval 'echo ok'", "echo 'hello' | bash", "echo 'echo ok' | bash",
            "printf 'echo ok' | bash", "echo 'hello' | source /dev/stdin", "echo 'echo ok' | . /dev/stdin",
            "echo 'rm -f only.txt' | cat", "printf 'rm -f only.txt' | cat", "echo -n 'echo ok' | bash",
            "echo '{rm,-f,only.txt}' | bash", "printf '%s' '{rm,-f,only.txt}' | bash",
            "echo 'rm -f only.txt' | bash -c 'echo ok'", "echo 'rm -f only.txt' | bash -lc 'echo ok'",
            "echo 'hello' | bash -c 'source /dev/stdin'", "echo 'echo ok' | sh -c '. /dev/stdin'",
            "echo 'print(1)' | python3", "echo 'print(1)' | python", "printf '%s\\n' 'print(1)' | python3",
            "echo 'echo ok' | cat | bash", "echo 'echo ok' | tee /dev/null | bash",
            "echo 'echo ok' | cat -s | bash", "echo 'echo ok' | cat --squeeze-blank | bash", "echo 'echo ok' | cat -u | bash",
            "source ./env.sh <<'EOF'\necho ok\nEOF", "source ./env.sh <<'EOF'\nrm -f only.txt\nEOF",
            ". ./env.sh <<'EOF'\nrm -f only.txt\nEOF", "cd /tmp && source ./env.sh <<'EOF'\nrm -f only.txt\nEOF",
            "cd /dev && source ./env.sh <<'EOF'\nrm -f only.txt\nEOF", "source stdin <<'EOF'\nrm -f only.txt\nEOF",
        ))
        win_root = r"C:\Windows"
        for tok in (r"C:\Windows\System32\ls.exe", r"C:\WINDOWS\SYSTEM32\ls.exe", r"C:\Windows\System32\ls.EXE"):
            self.assertTrue(GUARD._printed_head_is_safe(tok, system_root=win_root), tok)
        self.assertTrue(GUARD._printed_head_is_safe(r"D:\Windows\System32\ls.exe", system_root=r"D:\Windows"))
        self.assertFalse(GUARD._printed_head_is_safe(r"C:\Windows\System32\ls.exe", system_root=r"D:\Windows"))
        for tok in (
            r"C:\Windows\System32\..\Temp\ls.exe", r"C:\Temp\ls.exe", r"%SystemRoot%\System32\ls.exe",
            r"C:\Windows\System32\ls.exe:evil", r"C:\Windows\System32\ls.cmd", r"C:\Windows\System32\ls.bat",
            r"C:\Windows\System32\ls.com", r"C:\Windows\System32\ls.exe.", r"C:\Windows\System32\ls.exe ",
            r"C:\Windows\System32\WindowsPowerShell\v1.0\ls.exe", r"\\?\C:\Windows\System32\ls.exe",
            r"\\Windows\System32\ls.exe", r"C:Windows\System32\ls.exe",
        ):
            self.assertFalse(GUARD._printed_head_is_safe(tok, system_root=win_root), tok)
        if os.name != "nt":
            self.assertEqual("", GUARD.block_reason("$(echo C:/Windows/System32/ls.exe) only.txt", self.repo))


class ConsolidatedDeleteGuard237_240_251Test(_RepoGuardBase):
    """Consolidated #237/#235/#240/#251/#262 delete guard & parser tests."""

    def test_237_mv_computed_heads_and_235_stop_job_and_docs(self):
        tree = self.repo / "allure-results"
        tree.mkdir()
        for i in range(44):
            (tree / f"file-{i}.txt").write_text("x", encoding="utf-8")
        self.assertEqual("", self.reason('mv allure-results "target/allure-prev-x"'))
        (self.repo / "a").write_text("a", encoding="utf-8")
        (self.repo / "existing_untracked_file").write_text("old", encoding="utf-8")
        self._assert_all_contain(('mv a "/tmp/outside-repo"', "mv a existing_untracked_file"), "untracked", "matched `")
        self.assertEqual("", self.reason(textwrap.dedent("cat <<'EOF'\nsuite\nEOF\nsed -e 's/a/b/' pom.xml\nmvn -q test\nnohup bash -c 'echo hi' &\n\"$MVN_BIN\" test\n")))
        (self.repo / "dir").mkdir()
        (self.repo / "dir" / "only.txt").write_text("x", encoding="utf-8")
        (self.repo / "file").write_text("x", encoding="utf-8")
        self._assert_all_contain(("rm -rf dir",), "untracked", "matched `", "rm -rf dir")
        self._assert_all_contain(("CMD=rm; $CMD file",), "computed command head", "matched `", "$CMD")
        hook = hooks_root(ROOT) / "guard.py"
        for state, expect in (("live", True), ("done", False), ("stopped", False), (None, False)):
            with tempfile.TemporaryDirectory() as tmp:
                cwd = Path(tmp)
                if state:
                    d = cwd / ".chaos-engine-state" / "jobs" / "emulator"
                    d.mkdir(parents=True)
                    (d / "lease.json").write_text(json.dumps({"state": state, "pid": os.getpid(), "command": "appium", "heartbeat_at": time.time(), "stale_s": 3600}), encoding="utf-8")
                env = {k: v for k, v in os.environ.items() if k != "CHAOS_ENGINE_JOBS_DIR"}
                env.update({"TMPDIR": tmp, "TEMP": tmp, "TMP": tmp, "CHAOS_ENGINE_STORE_REFRESH": "0", "PYTHONDONTWRITEBYTECODE": "1"})
                res = subprocess.run([sys.executable, str(hook)], input=json.dumps({"hook_event_name": "Stop", "session_id": "wave1-235", "cwd": str(cwd)}), capture_output=True, text=True, check=False, env=env, cwd=str(cwd))
                if expect:
                    self.assertIn("emulator", res.stdout)
                    self.assertIn(str(os.getpid()), res.stdout)
                    self.assertIn("tool.py job stop emulator", res.stdout)
                else:
                    self.assertNotIn("Background tasks still running", res.stdout)
                    self.assertNotIn("tool.py job stop", res.stdout)
        text = execution_workflows_corpus(ROOT)
        for tok in ("description:", "adb devices", "max-time", 'MSYS2_ARG_CONV_EXCL="--base-path"', "unsupported OS", "getent"):
            self.assertIn(tok, text)
        self.assertIn("never", text.casefold())
        self.assertIn("windows-mobile-start.md", (references_root(ROOT) / "execution-workflows.md").read_text(encoding="utf-8"))  # router-index
        durable = (references_root(ROOT) / "durable-jobs.md").read_text(encoding="utf-8")
        self.assertIn("bounded timeout", durable)
        self.assertIn("windows-mobile-start.md", durable)

    def test_237_self_cleanup_and_fd_redirection_boundary(self):
        from runtime import worktree_overlay as wo
        from rules.operation_boundary_pkg import parser, policy

        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            origin, primary = base / "origin.git", base / "repo"
            subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
            subprocess.run(["git", "clone", str(origin), str(primary)], check=True, capture_output=True)
            git(primary, "checkout", "-B", "main")
            (primary / "README.md").write_text("base\n", encoding="utf-8")
            git(primary, "add", "README.md")
            git(primary, "commit", "-m", "init")
            git(primary, "push", "-u", "origin", "main")
            git(primary, "remote", "set-head", "origin", "main")
            for rel, body in ((".chaos-engine/skills/chaos-engine/SKILL.md", "# CE\n"), (".chaos-engine/VERSION", "1.20261206.15\n"), (".grok/rules/companions.md", "# companions\n"), (".claude/skills/chaos-engine/SKILL.md", "# claude\n"), (".agents/skills/chaos-engine/SKILL.md", "# agents\n")):
                t = primary / rel
                t.parent.mkdir(parents=True, exist_ok=True)
                t.write_text(body, encoding="utf-8")
            wt = primary / ".chaos-engine-state" / "worktrees" / "epic-652"
            wt.parent.mkdir(parents=True)
            subprocess.run(["git", "-C", str(primary), "worktree", "add", "-b", "epic-652", str(wt), "origin/main"], check=True, capture_output=True)
            wo.materialize(primary, wt, transactional=True)
            for cmd in ("rm -rf .chaos-engine-state/worktrees/epic-652", "rm -rf .chaos-engine-state/worktrees/epic-652/.grok", f"git worktree remove {wt}"):
                self.assertEqual("", GUARD.block_reason(cmd, primary, primary))
            companions = wt / ".grok" / "rules" / "companions.md"
            companions.write_text("# edited by user\n", encoding="utf-8")
            for cmd in ("rm -rf .chaos-engine-state/worktrees/epic-652", "rm -rf .chaos-engine-state/worktrees/epic-652/.grok", f"git worktree remove {wt}"):
                self.assertIn(".grok/rules/companions.md", GUARD.block_reason(cmd, primary, primary))
            companions.write_text("# companions\n", encoding="utf-8")
            (wt / "notes.txt").write_text("user notes\n", encoding="utf-8")
            self.assertIn("notes.txt", GUARD.block_reason("rm -rf .chaos-engine-state/worktrees/epic-652", primary, primary))
            (wt / "notes.txt").unlink()
            (wt / "feature.txt").write_text("work\n", encoding="utf-8")
            git(wt, "add", "feature.txt")
            git(wt, "commit", "-m", "unmerged")
            self.assertTrue(GUARD.block_reason("rm -rf .chaos-engine-state/worktrees/epic-652", primary, primary))
            git(wt, "reset", "--hard", "origin/main")
            git_dir = Path(subprocess.check_output(["git", "-C", str(wt), "rev-parse", "--path-format=absolute", "--git-dir"], text=True).strip())
            (git_dir / "locked").write_text("other session\n", encoding="utf-8")
            self.assertIn("locked", GUARD.block_reason("rm -rf .chaos-engine-state/worktrees/epic-652", primary, primary))
            (primary / "dirty.txt").write_text("dirty\n", encoding="utf-8")
            self.assertTrue(GUARD.block_reason(f"rm -rf {primary}", primary.parent, primary))

        self.assertEqual(["tool.py delete-check --code ABCD12 --command 'rm -rf foo' 2>&1"], parser._command_pieces("tool.py delete-check --code ABCD12 --command 'rm -rf foo' 2>&1"))
        for benign in ("tool.py delete-check --code ABCD12 --command 'rm -rf foo' 2>&1", "python3 .chaos-engine/tool.py delete-check --code ABCD12 --command 'rm -rf foo' 1>&2", 'gh issue create --title "delete-check --code ABCD12" --body "notes"'):
            self.assertIsNone(policy.relayed_delete_block(benign))
        for blocked in ("cleanup --delete-code ABCD12", "tool.py delete-check --code ABCD12 --command 'rm -rf foo' 2>&1; cleanup --delete-code ABCD12", 'gh issue create --title "$(cleanup --delete-code ABCD12)"'):
            self.assertEqual("relayed-delete-code", policy.relayed_delete_block(blocked))

    def test_240_gh_heredoc_body_file_and_adversarial_bypasses(self):
        self._assert_all_allowed((
            'gh issue create --repo o/r --title "t" --body-file /tmp/body.md',
            'gh pr create --title "t" --body-file /tmp/pr-body.md',
            "gh issue comment 240 --body-file /tmp/comment.md",
            "gh -R o/r pr edit 240 --body-file /tmp/edit.md",
            'echo "$(a[1<<2]=5; echo "rm -rf")"',
            "echo \"$(a[1<<2]=5; echo 'rm -rf')\"",
            'gh issue create --title "t" --body "don\'t worry',
        ))
        gh_prefixes = (
            'gh issue create --repo o/r --title "t"', 'gh pr create --title "t"',
            "gh issue comment 240", "gh pr comment 240", "gh issue edit 240", "gh pr edit 240",
            'gh -R owner/repo issue create --title "t"', 'GH_HOST=github.com gh --repo o/r pr create --title "t"',
            'gh --repo=o/r issue comment 240',
        )
        gh_bad = [f'{p} --body "$(cat <<\'EOF\'\ndon\'t run rm -rf /\nEOF\n)"' for p in gh_prefixes] + [
            'gh issue create --title "t" --body "don\'t run rm -rf precious.txt',
            'FOO=1 gh -R owner/repo pr comment 12 --body "$(unclosed rm -rf precious.txt',
            'cd /tmp && /usr/bin/gh issue edit 5 --body "$(unclosed rm -rf precious.txt',
            'gh --repo=owner/repo pr create --body "$(unclosed rm -rf precious.txt',
        ]
        self._assert_all_contain(gh_bad, "unparsable delete:", "--body-file")
        for cmd in ('rm -rf "$(unclosed', 'rm -rf "unterminated', 'echo "$(cat <<\'EOF\'\ndon\'t run rm -rf precious.txt\nEOF\n)"', 'echo "gh issue create"; rm -rf "$(unclosed', "echo 'gh pr edit 1'; rm -rf \"$(unclosed", 'echo hi # ; gh issue create\nrm -rf "$(unclosed'):
            r = self.reason(cmd)
            self.assertIn("unparsable delete:", r)
            self.assertNotIn("--body-file", r)
        t0 = time.monotonic()
        r_long = self.reason("gh -a " * 8000 + 'rm -rf "$(unclosed')
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertIn("unparsable delete:", r_long)
        self.assertNotIn("--body-file", r_long)
        t1 = time.monotonic()
        self.assertFalse(GUARD._is_gh_body_command("gh " + " ".join(f"-f{i}" for i in range(60)) + " status"))
        self.assertLess(time.monotonic() - t1, 0.5)
        self._assert_all_contain((
            f'gh issue create --title "t" --body "$(rm -rf {self.precious})"',
            *(f'gh issue create --title "t" --body "$(cat <<\'EOF\'\nhi\nEOF\n)" {sep} rm -rf {self.precious}' for sep in (";", "&&", "|")),
            f'gh issue create --title "t" --body "$(cat <<EOF\n$(rm -rf {self.precious})\nEOF\n)"',
            f'gh issue create --title "t" --body "$(cat <<EOF\n`rm -rf {self.precious}`\nEOF\n)"',
            f'gh issue create --title "t" --body "$(bash <<\'EOF\'\nrm -rf {self.precious}\nEOF\n)"',
            f'gh issue create --title "t" --body "$(cat <<\'EOF\' | sh\nrm -rf {self.precious}\nEOF\n)"',
            f'gh issue create --title "$(rm -rf {self.precious})" --body "ok"',
        ), "untracked", "precious.txt")
        for sep_open in ("$(", "<(", ">("):
            cmd = f'gh issue create --title "t" --body "$(true <<\'OUTER\' {sep_open}cat <<\'INNER\'\ndon\'t\nOUTER\nINNER\n)\n)\nOUTER\nrm -rf {self.precious}\n)"'
            self.assertIn("Delete guard", self.reason(cmd))
        self._assert_all_contain((
            f'gh issue create --title "t" --body "$( (true)#<<\'EOF\'\n)"; rm -rf {self.precious}; exit 0 # "\nEOF\n)"',
            f'gh issue create --title "t" --body "$(a[1<<EOF ]=0\n)"; rm -rf {self.precious}; exit 0\nEOF\n)"',
        ), "Delete guard")
        full = execution_workflows_corpus(ROOT)
        del_sec = full.split("\n## Delegation\n", 1)[1].split("\n## ", 1)[0].casefold()
        for tok in ("canary", "stall", "fallback ladder", "pytest -n auto", "targeted"):
            self.assertIn(tok, del_sec)
        self.assertRegex(del_sec, r"short-timeout|readiness check")
        self.assertIn('python3 -c "import xdist"', full.split("\n## Delegation\n", 1)[1].split("\n## ", 1)[0])
        self.assertRegex((references_root(ROOT) / "preserved-decisions.md").read_text(encoding="utf-8"), r"3[–-]5\s*min")
        for forbidden in (r"\bopenai\b", r"\banthropic\b", r"\bclaude[-_0-9]", r"\bgpt[-_0-9]", r"\bgemini[-_0-9]", r"\bdeepseek\b", r"\bqwen\b", r"\bgrok\b", r"\bopenrouter\b"):
            self.assertIsNone(re.search(forbidden, del_sec))

    def test_251_parser_case_continuations_and_arrays(self):
        self._assert_all_contain((
            'echo "$((true); rm -rf precious.txt)"', 'echo "$((cat <<\'EOF\'\nhi\nEOF\n); rm -rf precious.txt)"',
            "cat <<EO\\\nF\n$(rm -rf precious.txt)\nEOF\n", 'echo "$(case x in x) rm -rf precious.txt;; esac)"',
            'echo "$(case y in x) echo esac;; y) rm -rf precious.txt;; esac)"',
            'echo "$(if case x in x) rm -rf precious.txt;; esac; then :; fi)"',
            'echo "$(while case x in x) rm -rf precious.txt; false;; esac; do :; done)"',
            'echo "$(until case x in x) rm -rf precious.txt;; esac; do :; done)"',
            'echo "$(time case x in x) rm -rf precious.txt;; esac)"',
            'echo "$(case esac in a|esac) rm -rf precious.txt;; esac)"',
            'echo "$(case y in x) esac=1;; y) rm -rf precious.txt;; esac)"',
            'echo "$(case "esac=1" in x) true;; esac=1) rm -rf precious.txt;; esac)"',
            'echo "$(case y in x) true; esac-foo;; y) rm -rf precious.txt;; esac)"',
            'echo "$(case x in (a|b) rm -rf precious.txt;; esac)"', 'echo "$(case x in (a|b) echo esac;; y) rm -rf precious.txt;; esac)"',
            'echo "$(time -p case x in x) rm -rf precious.txt;; esac)"', 'echo "$(time -- case x in x) rm -rf precious.txt;; esac)"',
            'echo "$(! time -p case x in x) rm -rf precious.txt;; esac)"', 'echo "$(coproc case x in x) rm -rf precious.txt;; esac; wait)"',
            'echo "$(coproc mycp case x in x) rm -rf precious.txt;; esac; wait)"',
            'echo "$(case esac in a) true;; (esac) rm -rf precious.txt;; esac)"', 'echo "$(case esac in\n(esac) rm -rf precious.txt;; esac)"',
            'echo "$(case y in x) echo $(:) esac;; y) rm -rf precious.txt;; esac)"',
            'echo "$(case y in x) echo $((0)) esac;; y) rm -rf precious.txt;; esac)"',
            'echo "$(case y in x) (:) && echo $(true) esac;; y) rm -rf precious.txt;; esac)"',
            'echo "$(ca\\\nse x in x) rm -rf precious.txt;; esac)"', 'echo "$(ca\\\nse x in x) rm -rf precious.txt;; es\\\nac)"',
            'echo "$(coproc ca\\\nse x in x) rm -rf precious.txt;; esac; wait)"', 'echo "$(coproc my\\\ncp case x in x) rm -rf precious.txt;; esac; wait)"',
            'echo "$(time -\\\np case x in x) rm -rf precious.txt;; esac)"', 'echo "$(time -\\\n- case x in x) rm -rf precious.txt;; esac)"',
            'echo "$(time -p\\\n case x in x) rm -rf precious.txt;; esac)"', 'echo "$(time -\\\np ! case x in x) rm -rf precious.txt;; esac)"',
            'echo "$(coproc ca\\\r\nse x in x) rm -rf precious.txt;; esac; wait)"', 'echo "$(time -\\\r\np case x in x) rm -rf precious.txt;; esac)"',
            'echo "$(coproc \'mycp\' case x in x) rm -rf precious.txt;; esac; wait)"', 'echo "$(coproc "mycp" case x in x) rm -rf precious.txt;; esac; wait)"',
            'echo "$(coproc $\'mycp\' case x in x) rm -rf precious.txt;; esac; wait)"', 'echo "$(coproc my\\cp case x in x) rm -rf precious.txt;; esac; wait)"',
            'echo "$(time -p >/dev/null case x in x) rm -rf precious.txt;; esac)"', 'echo "$(coproc mycp >/dev/null case x in x) rm -rf precious.txt;; esac; wait)"',
            "foo=( $(rm -rf precious.txt) )", "foo=( <(rm -rf precious.txt) )", "foo=( `rm -rf precious.txt` )", 'foo=( "$(rm -rf precious.txt)" )',
        ), "untracked", "precious.txt")
        self._assert_all_allowed((
            "echo $((1 + 2))", "echo $(( (1 + 2) * 3 ))", "echo $((2 * 3 + 4))",
            'echo "$(case x in x) echo hi;; esac)"', 'echo "$(echo case)" && echo hi',
            "foo=( '$(rm -rf precious.txt)' )", "foo=( '<(rm -rf precious.txt)' )", "foo=( '`rm -rf precious.txt`' )",
            "cat <<EOF\n<(rm -rf precious.txt)\nEOF\n", "foo=(a b c)",
        ))
        self.assertEqual(("EOF", False), GUARD._read_heredoc_delimiter("<<EO\\\r\nF\nbody", 2)[:2])
        self.assertEqual(("EOF", True), GUARD._read_heredoc_delimiter("<<E\\OF\nbody", 2)[:2])
        bare = self.base / "origin.git"
        subprocess.run([GIT, "init", "--bare", "-q", str(bare)], check=True, capture_output=True)
        git(self.repo, "remote", "add", "origin", str(bare))
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.assertEqual("", self.reason('echo "$(echo case)" && rm keep.txt'))
        with self.assertRaises(ValueError):
            GUARD._scan_balanced_paren('echo "$(>', 7)
        t0 = time.monotonic()
        big = "(" + ">/dev/null " * 4000 + "case x in x) echo ok;; esac)"
        self.assertEqual(len(big), GUARD._scan_balanced_paren(big, 0))
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertEqual(["rm -rf run.txt", "rm -rf sub.txt"], GUARD._scan_array_cmd_subs("# $(rm -rf comment.txt)\n'$(rm -rf single.txt)' '<(rm -rf single2.txt)' '`rm -rf single3.txt`' $'$(rm -rf ansi.txt)' <(rm -rf run.txt) $(rm -rf sub.txt)"))

    def test_262_force_push_wrappers_and_251_marker_alignment(self):
        boundary = load("chaos_engine_operation_boundary_262", rules_root(ROOT) / "operation_boundary.py")
        gate = load("chaos_engine_test_quality_gate_251", rules_root(ROOT) / "quality_gate_tests.py")
        self.assertEqual(["git push origin main", "gh workflow run ci -f key=val"], boundary._shell_statements("git push origin main\ngh workflow run ci -f key=val"))
        self.assertEqual(["echo a", "echo b"], boundary._shell_statements("echo a\r\necho b"))
        for cmd in ("echo a \\\nb", 'echo "a\nb"', "echo $(printf 'a\nb')", "cat <<EOF\nbody\nEOF\n"):
            self.assertEqual(1, len(boundary._shell_statements(cmd)))
        for allowed in (
            "git push origin main\ngh workflow run ci -f key=val", 'gh issue create --body "git push -f -f here"',
            'python3 -c "print(\'git push -f\')"', 'echo "git push --force here"', "echo git push -f here | cat",
            "sudo -D /tmp echo ok", "flock -c 'echo ok'", "env -S 'echo ok'", "env --unset NAME echo ok",
            "flock /tmp/lock echo ok", "time -o /tmp/out echo ok", "exec -a name echo ok", "exec -c echo ok",
            "env -iu NAME echo ok", "flock -xw 1 /tmp/lock echo ok", "/usr/bin/time -ao /tmp/out echo ok",
            "sudo --shell echo ok", "setsid -c echo ok", "env - echo ok", "doas -u user echo ok",
            "env -S'-i echo ok'", "env -S'echo\\_ok'", "flock -u echo ok",
            "cat <<EOF\ngit push -f origin main\nEOF\n", "bash -c 'echo ok' <<EOF\ngit push -f origin main\nEOF\n",
        ):
            self.assertIsNone(boundary.force_push_block(self.base, allowed), allowed)
        for blocked in (
            "git push origin main -f", "git push --force origin main", "git push --force-with-lease origin main",
            "git push origin +main", 'bash -c "git push -f origin main"', "/bin/bash -c 'git push -f origin main'",
            'bash -c "echo x; git push -f origin main"', 'eval "git push -f origin main"', "git -C /tmp push -f origin main",
            "/usr/bin/git push -f origin main", "sudo -u user git push -f origin main", 'echo "$(git push -f origin main)"',
            ">/dev/null git push -f origin main", "2>/dev/null git push -f origin main", "if true; then git push -f origin main; fi",
            "{ git push -f origin main; }", "env -i git push -f origin main", "sudo -S git push -f origin main",
            "sudo -i git push -f origin main", "sudo -g wheel git push -f origin main", "bash -cl 'git push -f origin main'",
            "bash -c $'git push -f origin main'", 'bash -c $"git push -f origin main"', "eval -- git push -f origin main",
            *(f"{sh} <<'EOF'\ngit push -f origin main\nEOF\n" for sh in ("bash", "sh", "dash", "ksh", "zsh")),
            "nice git push -f origin main", "setsid git push -f origin main", "stdbuf -oL git push -f origin main",
            "ionice -c2 git push -f origin main", "doas git push -f origin main", "flock git push -f origin main",
            "flock /tmp/lock git push -f origin main", "xargs git push -f origin main", "xargs -I {} git push -f origin main",
            "stdbuf -o L git push -f origin main", "nice -n 5 git push -f origin main",
            "ionice --class 2 git push -f origin main", "ionice --classdata 4 git push -f origin main", "ionice -c 2 git push -f origin main",
            "sudo -D /tmp git push -f origin main", "sudo --close-from 3 git push -f origin main", "sudo -h localhost git push -f origin main",
            "sudo --host localhost git push -f origin main", "sudo -p prompt git push -f origin main", "sudo --prompt prompt git push -f origin main",
            "sudo -R / git push -f origin main", "sudo --chroot / git push -f origin main", "sudo -r unconfined_r git push -f origin main",
            "sudo --role unconfined_r git push -f origin main", "sudo -t unconfined_t git push -f origin main", "sudo --type unconfined_t git push -f origin main",
            "sudo -T 5 git push -f origin main", "sudo --command-timeout 5 git push -f origin main", "sudo -U other git push -f origin main",
            "sudo --other-user other git push -f origin main", "xargs --max-args 1 git push -f origin main", "xargs --max-lines 1 git push -f origin main",
            "xargs --arg-file /tmp/list git push -f origin main", "xargs --delimiter , git push -f origin main", "xargs --max-procs 1 git push -f origin main",
            "xargs --max-chars 1000 git push -f origin main", "xargs --process-slot-var SLOT git push -f origin main",
            "flock -E 1 /tmp/lock git push -f origin main", "flock --conflict-exit-code 1 /tmp/lock git push -f origin main",
            "flock -c 'git push -f origin main'", "flock --command 'git push -f origin main'", "flock --command='git push -f origin main'",
            "env -S 'git push -f origin main'", "env --split-string 'git push -f origin main'", "env --split-string='git push -f origin main'",
            "env --unset NAME git push -f origin main", "env -S git push -f origin main", "env --split-string git push -f origin main",
            "env -S 'git' push -f origin main", "env --split-string=git push -f origin main", "flock -c 'echo ok' git push -f origin main",
            "flock --command='echo ok' git push -f origin main", "flock /tmp/lock -c 'git push -f origin main'",
            "flock /tmp/lock --command 'git push -f origin main'", "flock -E 1 /tmp/lock -c 'git push -f origin main'",
            "flock -w 1 /tmp/lock -c 'git push -f origin main'", "flock --wait 1 /tmp/lock git push -f origin main",
            "flock --timeout 1 /tmp/lock -c 'git push -f origin main'", "time -o /tmp/out git push -f origin main",
            "time -f '%e' git push -f origin main", "time --format '%e' git push -f origin main", "time --output /tmp/out git push -f origin main",
            "/usr/bin/time -o /tmp/out git push -f origin main", "exec -a name git push -f origin main",
            "env -Sgit push -f origin main", "env -S'git push -f origin main'", "env -iSgit push -f origin main",
            "env -vSgit push -f origin main", "env -iS'git push -f origin main'", "env -iu NAME git push -f origin main",
            "env -vu NAME git push -f origin main", "env -iC /tmp git push -f origin main", "env -vC /tmp git push -f origin main",
            "flock -xw 1 /tmp/lock git push -f origin main", "flock -sw 1 /tmp/lock git push -f origin main",
            "flock -nw 1 /tmp/lock git push -f origin main", "flock -ow 1 /tmp/lock git push -f origin main",
            "flock -Fw 1 /tmp/lock git push -f origin main", "/usr/bin/time -ao /tmp/out git push -f origin main",
            "/usr/bin/time -qo /tmp/out git push -f origin main", "/usr/bin/time -vo /tmp/out git push -f origin main",
            "/usr/bin/time -po /tmp/out git push -f origin main", "/usr/bin/time -af '%e' git push -f origin main",
            "/usr/bin/time -qf '%e' git push -f origin main", "/usr/bin/time -vf '%e' git push -f origin main",
            "exec -ca name git push -f origin main", "exec -c git push -f origin main", "exec -c -a name git push -f origin main",
            "exec -a name -c git push -f origin main", "sudo --shell git push -f origin main", "sudo -Eu user git push -f origin main",
            "setsid -c git push -f origin main", "setsid -w git push -f origin main", "env - git push -f origin main",
            "doas -u user git push -f origin main", "doas -C /etc/doas.conf git push -f origin main",
            "env -S'-i git push -f origin main'", "env -S'-u NAME git push -f origin main'", "env -S'-C /tmp git push -f origin main'",
            "env -S'-v git push -f origin main'", "env -S'git\\_push\\_-f\\_origin\\_main'", "flock -u git push -f origin main",
        ):
            self.assertEqual("force-push-without-approval", boundary.force_push_block(self.base, blocked), blocked)
        self.assertIn("`assert-justified: <reason>`", _module_text(hooks_root(ROOT) / "guard.py"))
        old = "def test_pays():\n    assertEqual(1, 1)\n"
        self.assertIn("assertion-weakening", {h["code"] for h in gate.evaluate_content("tests/test_pays.py", "def test_pays():\n    assertTrue(True)\n", old)["hits"]})
        self.assertIn("assertion-weakening", {h["code"] for h in gate.evaluate_content("tests/test_pays.py", "def test_pays():\n    run()\n", None)["hits"]})
        for marker in ("assert-justified:", "assertion-justified:"):
            self.assertNotIn("assertion-weakening", {h["code"] for h in gate.evaluate_content("tests/test_pays.py", f"def test_pays():\n    assertTrue(True)  # {marker} bool contract\n", old)["hits"]})
            self.assertNotIn("assertion-weakening", {h["code"] for h in gate.evaluate_content("tests/test_pays.py", f"# {marker} process launch\ndef test_pays():\n    run()\n", None)["hits"]})
        lines = {i: f"line {i}" for i in range(1, 3001)}
        t0 = time.monotonic()
        self.assertFalse(gate._change_has_token(lines, list(lines.items()), tuple(f"missing-{i}:" for i in range(120))))
        self.assertLess(time.monotonic() - t0, 5.0)

    def test_854_gh_heredoc_prose_and_unquoted_sub_boundaries(self):
        self._assert_all_allowed((
            "gh issue create --title 't' --body-file - <<'EOF'\nDon't delete `rm -rf precious.txt` or use 'unmatched.\nEOF\n",
            "gh issue create --title 't' --body-file - <<EOF\nSee `don't delete` in prose\nEOF\n",
            "gh issue close 123 --body-file - <<'EOF'\ndon't delete\nEOF\n",
        ))
        self._assert_all_contain((
            f"gh issue create --title 't' --body-file - <<EOF\n$(rm -rf {self.precious})\nEOF\n",
            f"gh issue create --title 't' --body-file - <<EOF\n`rm -rf {self.precious}`\nEOF\n",
            f"gh issue create --title 't' --body-file - <<EOF\n$(rm -rf {self.precious}\nEOF\n",
        ), "untracked", "precious.txt")
        self._assert_all_contain((
            f"gh issue create --title 't' --body-file - <<EOF\n`rm -rf {self.precious}; echo 'unclosed`\nEOF\n",
            f"gh issue create --title 'unclosed --body-file - <<EOF\n`rm -rf {self.precious}`\nEOF\n",
            f"gh issue create --title 'unclosed --body-file - <<EOF\n$(rm -rf {self.precious}\nEOF\n",
        ), "unparsable delete")



class TestIssue735MergedWorktreeIgnoredCacheCleanup(unittest.TestCase):
    def test_merged_worktree_with_gitignored_caches_allows_force_remove_while_dirty_or_unmerged_blocks(self):
        dg = GUARD
        with tempfile.TemporaryDirectory() as td:
            origin = Path(td) / "origin.git"
            primary = Path(td) / "primary"
            wt = Path(td) / "wt-merged"
            subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True)
            subprocess.run(["git", "clone", "-q", str(origin), str(primary)], check=True)
            subprocess.run(["git", "-C", str(primary), "config", "user.email", "t@example.invalid"], check=True)
            subprocess.run(["git", "-C", str(primary), "config", "user.name", "Tester"], check=True)
            (primary / ".gitignore").write_text("target/\n.pytest_cache/\nnode_modules\n", encoding="utf-8")
            (primary / "README.md").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(primary), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(primary), "commit", "-qm", "init"], check=True)
            subprocess.run(["git", "-C", str(primary), "push", "-q", "-u", "origin", "main"], check=True)
            subprocess.run(["git", "-C", str(primary), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"], check=True)

            subprocess.run(["git", "-C", str(primary), "worktree", "add", "-q", "-b", "feat/done", str(wt), "main"], check=True)
            (wt / "target" / "classes").mkdir(parents=True)
            (wt / "target" / "classes" / "A.class").write_bytes(b"cafe")
            (wt / ".pytest_cache").mkdir()
            (wt / ".pytest_cache" / "v").write_text("cache", encoding="utf-8")
            ext_nm = Path(td) / "shared_node_modules"
            ext_nm.mkdir()
            (wt / "node_modules").symlink_to(ext_nm, target_is_directory=True)

            self.assertEqual("", dg._worktree_remove_reason(wt, forced=True))

            untracked = wt / "notes.txt"
            untracked.write_text("wip\n", encoding="utf-8")
            self.assertIn("dirty/untracked", dg._worktree_remove_reason(wt, forced=True))
            untracked.unlink()

            (wt / "README.md").write_text("unmerged\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(wt), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(wt), "commit", "-qm", "wip"], check=True)
            self.assertIn("not merged", dg._worktree_remove_reason(wt, forced=True))

    def test_814_non_shell_heredoc_bodies_stripped_for_relayed_delete_and_bootstrap(self):
        from rules.operation_boundary_pkg import policy
        guard_mod = load("chaos_engine_guard_814", hooks_root(ROOT) / "guard.py")
        gh_heredoc = (
            "gh issue create --title 'bug' --body-file - <<'EOF'\n"
            "Example --delete-code ABCD12 and > installer/bootstrap.py prose.\n"
            "EOF\n"
        )
        self.assertIsNone(policy.relayed_delete_block(gh_heredoc))
        self.assertFalse(guard_mod._command_writes_generated_bootstrap(gh_heredoc))

        cat_prose = "cat <<'EOF'\n--code ABCD12 delete and > installer/bootstrap.py\nEOF\n"
        self.assertIsNone(policy.relayed_delete_block(cat_prose))
        self.assertFalse(guard_mod._command_writes_generated_bootstrap(cat_prose))

        # Direct heredoc redirection to installer/bootstrap.py remains blocked.
        self.assertTrue(
            guard_mod._command_writes_generated_bootstrap("cat > installer/bootstrap.py <<'EOF'\nhi\nEOF\n")
        )
        # Shell-executed heredocs and script writers remain blocked for both relayed delete and bootstrap write.
        for shell_cmd in (
            "bash <<'EOF'\ncleanup --delete-code ABCD12\nEOF\n",
            "bash<<'EOF'\ncleanup --delete-code ABCD12\nEOF\n",
            "env -u FOO sh <<'EOF'\ncleanup --delete-code ABCD12\nEOF\n",
            "timeout 10 bash <<'EOF'\ncleanup --delete-code ABCD12\nEOF\n",
            "(bash <<'EOF'\ncleanup --delete-code ABCD12\nEOF\n)",
            "{ bash <<'EOF'\ncleanup --delete-code ABCD12\nEOF\n}",
            "tee /tmp/x.sh <<'EOF'\ncleanup --delete-code ABCD12\nEOF\n",
            "cat <<EOF>foo.sh\ncleanup --delete-code ABCD12\nEOF\n",
            "cat <<'EOF' | env sh\ncleanup --delete-code ABCD12\nEOF\n",
        ):
            self.assertEqual("relayed-delete-code", policy.relayed_delete_block(shell_cmd), shell_cmd)
        for boot_cmd in (
            "bash <<'EOF'\ncat > installer/bootstrap.py\nEOF\n",
            "bash<<'EOF'\ncat > installer/bootstrap.py\nEOF\n",
            "env -u X sh <<'EOF'\n> installer/bootstrap.py\nEOF\n",
            "timeout 5 bash <<'EOF'\n> installer/bootstrap.py\nEOF\n",
            "cat <<EOF > /tmp/ok.txt\n$(cp x installer/bootstrap.py > installer/bootstrap.py)\nEOF\n",
            "cat <<EOF > /tmp/ok.txt\n$(python3 -c \"print(1)\" > installer/bootstrap.py)\nEOF\n",
        ):
            self.assertTrue(guard_mod._command_writes_generated_bootstrap(boot_cmd), boot_cmd)

    def test_934_squash_merged_branch_force_delete_allowed(self):
        """#934 W2: git branch -D allowed when commit patch-id is already squash-merged into main."""
        with (
            unittest.mock.patch.object(GUARD, "_remote_default_branch_ref", return_value="origin/main"),
            unittest.mock.patch.object(
                GUARD,
                "_git",
                side_effect=lambda _r, *args: unittest.mock.MagicMock(
                    returncode=(0 if args and args[0] == "rev-parse" else 1), stdout="", stderr=""
                ),
            ),
            unittest.mock.patch.object(GUARD, "_branch_squash_merged_ok", return_value=True),
        ):
            self.assertEqual("", GUARD._branch_force_delete_reason(Path("."), "feature/done"))

    def test_bash_conditional_runner_flags_and_conform_only_allowed(self):
        """#7251: bash [[ ... && "$CONFORM_ONLY" ... ]] conditionals do not trigger computed head false positives."""
        with (
            unittest.mock.patch.object(GUARD, "DEFAULT_ALLOW", ()),
            tempfile.TemporaryDirectory() as td,
        ):
            repo = Path(td)
            git(repo, "init", "-q", "-b", "main")
            (repo / "precious.txt").write_text("only\n", encoding="utf-8")
            script = repo / "render_short.sh"
            script.write_text(
                "#!/usr/bin/env bash\n"
                "AUDIO_REMUX=0\nCONFORM_ONLY=0\nSKIP_PREFLIGHT=0\n"
                'if [[ "$AUDIO_REMUX" -eq 0 && "$CONFORM_ONLY" -eq 0 && "$SKIP_PREFLIGHT" -eq 0 ]]; then\n'
                "  echo ok\n"
                "fi\n",
                encoding="utf-8",
            )
            self.assertEqual("", GUARD.block_reason(f"bash {script} --conform-only", repo, repo))
            self.assertEqual(
                "",
                GUARD.block_reason('if [[ "$AUDIO_REMUX" -eq 0 && "$CONFORM_ONLY" -eq 0 ]]; then echo ok; fi', repo, repo),
            )
            self.assertEqual(
                "",
                GUARD.block_reason('CONFORM_ONLY=echo; "$CONFORM_ONLY" hi', repo, repo),
            )
            self.assertIn(
                "precious.txt",
                GUARD.block_reason('if [[ -f $(rm -f precious.txt) ]]; then echo ok; fi', repo, repo),
            )
            self.assertNotEqual(
                "",
                GUARD.block_reason('if [[ (-f precious.txt)]]; then git branch -D main; fi', repo, repo),
            )


if __name__ == "__main__":
    unittest.main()
