"""Tests for Brief 4A (#484): owned-channel-comms add-on.

Covers all 5 acceptance criteria from the brief plus index-parity and
catalog-invariant checks.

Test command::

    env -u OPENCODE -u OPENCODE_CONFIG -u OPENCODE_CONFIG_CONTENT \
        -u OPENCODE_PID -u CHAOS_ENGINE_GRAPHIFY_OUT -u CHAOS_ENGINE_MEMPALACE \
        python3 -m unittest -v tests/scripts/test_issue_484_owned_channel_comms.py \
        tests/scripts/test_skill_index_parity.py

    python3 -m pytest -q tests/scripts/test_tip_preflight_skill_catalog.py \
        tests/scripts/test_harness_optimization_invariants.py
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, manifest_path, references_root, runtime_root, skills_root  # noqa: E402
ensure_import_path(ROOT)
ADDON_ROOT = ROOT / "addons" / "owned-channel-comms"
SOURCE = ROOT  # chaos-engine source root

OWNED_CHANNEL_PATH = "../addons/owned-channel-comms/SKILL.md"


def assert_owned_channel_catalog_predicate(l1_text: str) -> None:
    """Verify the owned-channel-catalog row uses a backtick code span, not a markdown link.

    The path `` ../addons/owned-channel-comms/SKILL.md `` must appear as a
    repo-only code span (`` `...` ``) in level-1-catalog.md and must NOT
    appear inside a markdown-link target `` [...] (...) ``.
    """
    # 1. The path substring must be present
    assert OWNED_CHANNEL_PATH in l1_text, (f"Expected '{OWNED_CHANNEL_PATH}' to appear in level-1-catalog.md")

    # 2. It must appear inside backticks (code span) — at least once
    code_span_pattern = re.compile(rf"`{re.escape(OWNED_CHANNEL_PATH)}`")
    assert code_span_pattern.search(l1_text), (f"Expected '{OWNED_CHANNEL_PATH}' to appear as a backtick code span in level-1-catalog.md")

    # 3. It must NOT appear inside a markdown link target
    markdown_link_pattern = re.compile(rf"\]\(\s*{re.escape(OWNED_CHANNEL_PATH)}\s*\)")
    assert not markdown_link_pattern.search(l1_text), (f"Expected '{OWNED_CHANNEL_PATH}' to NOT appear as a markdown link target in level-1-catalog.md")


def _load_preflight():
    """Load addons/owned-channel-comms/scripts/preflight.py as a module."""
    path = ADDON_ROOT / "scripts" / "preflight.py"
    spec = importlib.util.spec_from_file_location("ce_preflight", path)
    assert spec is not None and spec.loader is not None
    return importlib.util.module_from_spec(spec)


def _load_tip_preflight():
    """Load skills/local-agency/scripts/tip_preflight.py as a module."""
    path = skills_root(ROOT) / "local-agency" / "scripts" / "tip_preflight.py"
    spec = importlib.util.spec_from_file_location("ce_tip_preflight_catalog", path)
    assert spec is not None and spec.loader is not None
    return importlib.util.module_from_spec(spec)


def _load_harness_index():
    """Load runtime/harness_index.py as a module."""
    path = runtime_root(ROOT) / "harness_index.py"
    spec = importlib.util.spec_from_file_location("ce_harness_index", path)
    assert spec is not None and spec.loader is not None
    return importlib.util.module_from_spec(spec)


class TestAC1VoiceProfileMismatch(unittest.TestCase):
    """AC-1: org channel draft with personal profile fails validate_voice_profile / preflight_post."""

    def test_personal_profile_on_org_channel_fails_validate(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        validate_voice_profile = ns["validate_voice_profile"]

        profile = {"kind": "personal", "channels": ["twitter"], "pronouns": "i", "banned_claims": [], }
        findings = validate_voice_profile(profile, channel="org:linkedin", draft_text="")
        codes = [f for f in findings if "voice-profile-mismatch" in f]
        self.assertTrue(len(codes) > 0, f"Expected voice-profile-mismatch, got: {findings}")

    def test_personal_profile_on_org_channel_fails_preflight(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        preflight_post = ns["preflight_post"]

        profile = {"kind": "personal", "channels": ["twitter"], "pronouns": "i", "banned_claims": [], }
        result = preflight_post("Hello world", platform="x", voice_profile=profile, channel="org:linkedin", )
        self.assertEqual(result["status"], "FAIL")
        codes = [f["code"] for f in result["findings"]]
        self.assertIn("voice-profile-mismatch", codes)

    def test_channel_not_in_profile_channels_fails(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        validate_voice_profile = ns["validate_voice_profile"]

        profile = {"kind": "personal", "channels": ["twitter"], "pronouns": "i", "banned_claims": [], }
        findings = validate_voice_profile(profile, channel="instagram", draft_text="")
        codes = [f for f in findings if "voice-profile-mismatch" in f]
        self.assertTrue(len(codes) > 0, f"Expected voice-profile-mismatch for unknown channel, got: {findings}")


class TestAC2PlatformCapPlaceholderDenylist(unittest.TestCase):
    """AC-2: draft over platform cap + placeholder + denylisted name fails preflight_post with those 3 findings."""

    def test_over_cap_placeholder_denylist_fails_preflight(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        preflight_post = ns["preflight_post"]

        profile = {"kind": "personal", "channels": ["x"], "pronouns": "i", "banned_claims": [], }
        long_text = "a" * 290 + " AcmeCorp "  # over x's 280 cap, includes denylist name
        text_with_placeholder = long_text + "<PLACEHOLDER>"

        result = preflight_post(text_with_placeholder, platform="x", voice_profile=profile, channel="x", denylist=["AcmeCorp"], )
        self.assertEqual(result["status"], "FAIL")
        codes = [f["code"] for f in result["findings"]]
        self.assertIn("length-cap", codes)
        self.assertIn("placeholder-leftover", codes)
        self.assertIn("denylist-hit", codes)

    def test_clean_draft_passes_preflight(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        preflight_post = ns["preflight_post"]

        profile = {"kind": "personal", "channels": ["x"], "pronouns": "i", "banned_claims": [], }
        result = preflight_post("Clean draft text", platform="x", voice_profile=profile, channel="x", denylist=["AcmeCorp"], )
        self.assertEqual(result["status"], "PASS")


class TestAC3MojibakeDetection(unittest.TestCase):
    """AC-3: double-encoded UTF-8 mojibake (Latin and Arabic) caught cleanly; clean UTF-8 passes."""

    def test_latin_mojibake_caught(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        detect_mojibake = ns["detect_mojibake"]

        # "café" encoded as UTF-8 then decoded as latin-1 → mojibake
        mojibake = "cafe\u0302\u00a9".encode("utf-8").decode("latin-1")
        findings = detect_mojibake(mojibake)
        self.assertTrue(len(findings) > 0, f"Expected mojibake detection, got: {findings}")

    def test_arabic_mojibake_caught(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        detect_mojibake = ns["detect_mojibake"]

        # Arabic "مرحبا" encoded as UTF-8 then decoded as latin-1 → mojibake
        mojibake = "مرحبا".encode("utf-8").decode("latin-1")
        findings = detect_mojibake(mojibake)
        self.assertTrue(len(findings) > 0, f"Expected Arabic mojibake detection, got: {findings}")

    def test_clean_utf8_latin_passes(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        detect_mojibake = ns["detect_mojibake"]

        clean = "cafe\u0302\u00a9"  # clean café in UTF-8
        findings = detect_mojibake(clean)
        self.assertEqual(findings, [])

    def test_clean_utf8_arabic_passes(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        detect_mojibake = ns["detect_mojibake"]

        clean = "مرحبا"  # clean Arabic in UTF-8
        findings = detect_mojibake(clean)
        self.assertEqual(findings, [])

    def test_re_encodeable_utf8_caught(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        detect_mojibake = ns["detect_mojibake"]

        # Text that is valid UTF-8 but when encoded as latin-1 decodes back to valid UTF-8
        text = "cafe\u0302\u00a9".encode("utf-8").decode("latin-1")
        findings = detect_mojibake(text)
        self.assertTrue(len(findings) > 0, f"Expected re-encodable detection, got: {findings}")


def _addon_text_files():
    """Return tracked source/doc files in ADDON_ROOT, skipping compiled bytecode."""
    for path in sorted(ADDON_ROOT.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        if path.name == "addon.json":
            continue
        yield path


class TestAC4InboxTriageAndNoSendCode(unittest.TestCase):
    """AC-4: inbox-triage.md lists all 4 classes and owner to-do; zero send invocations in addon."""

    def test_inbox_triage_has_all_four_classes(self):
        triage_path = ADDON_ROOT / "references" / "inbox-triage.md"
        text = triage_path.read_text(encoding="utf-8")
        for cls in ("answered", "needs-reply", "wrong-automated-answer", "spam"):
            self.assertIn(cls, text, f"Missing class '{cls}' in inbox-triage.md")

    def test_inbox_triage_has_owner_todo(self):
        triage_path = ADDON_ROOT / "references" / "inbox-triage.md"
        text = triage_path.read_text(encoding="utf-8")
        self.assertIn("## Owner to-do", text, "Missing '## Owner to-do' section in inbox-triage.md")

    def test_no_send_code_in_addon(self):
        """AST/text test confirms zero urlopen, requests, gh pr, or send invocations."""
        forbidden_patterns = [r"urlopen", r"\brequests\b", r"gh\s+pr", r"\.send\("]
        for path in _addon_text_files():
            text = path.read_text(encoding="utf-8")
            for pattern in forbidden_patterns:
                with self.subTest(file=path, pattern=pattern):
                    matches = list(re.finditer(pattern, text))
                    # Allow references to outbound-send.md or similar docs
                    for m in matches:
                        line_start = text.rfind("\n", 0, m.start()) + 1
                        line_end = text.find("\n", m.end())
                        line = text[line_start:line_end] if line_end >= 0 else text[line_start:]
                        # It's OK if it references outbound-send in a doc path
                        if "outbound-send" in line or "per [outbound-send" in line:
                            continue
                        self.fail(f"{path}: found forbidden pattern '{pattern}' at pos {m.start()}: {line.strip()}")


class TestAC5IndexParityAndCatalog(unittest.TestCase):
    """AC-5: tip_preflight passes, harness optimization invariants hold, on-demand family."""

    def test_tip_preflight_skill_catalog_failures(self):
        """owned-channel-comms must be in the level-1 catalog."""
        mod = _load_tip_preflight()
        code = (skills_root(ROOT) / "local-agency" / "scripts" / "tip_preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        failures = ns["skill_catalog_failures"](ROOT, ["addons/owned-channel-comms/SKILL.md"])
        self.assertEqual(failures, [], f"Catalog failures: {failures}")

    def test_harness_optimization_invariants(self):
        """owned-channel-comms stays indexed in harness-index.json as on-demand without a markdown link in level-1-catalog.md."""
        l1_path = references_root(ROOT) / "level-1-catalog.md"
        l1_text = l1_path.read_text(encoding="utf-8")  # router-index
        self.assertNotIn("](../addons/owned-channel-comms/SKILL.md)", l1_text)
        index = json.loads(manifest_path(ROOT, "harness-index.json").read_text(encoding="utf-8"))
        row = next(e for e in index["entries"] if e["name"] == "owned-channel-comms")
        self.assertEqual("addons/owned-channel-comms/SKILL.md", row["path"])
        self.assertEqual("on-demand", row["family"])

    def test_owned_channel_comms_is_on_demand(self):
        """owned-channel-comms must have family 'on-demand' in harness-index.json."""
        index_path = manifest_path(ROOT, "harness-index.json")
        index = json.loads(index_path.read_text(encoding="utf-8"))
        for entry in index["entries"]:
            if entry["name"] == "owned-channel-comms":
                self.assertEqual(entry["family"], "on-demand", f"Expected on-demand, got: {entry['family']}")
                break
        else:
            self.fail("owned-channel-comms not found in harness-index.json")


class TestAddonJsonStructure(unittest.TestCase):
    """Verify addon.json matches the brief's exact specification."""

    def test_addon_json_content(self):
        addon_path = ADDON_ROOT / "addon.json"
        data = json.loads(addon_path.read_text(encoding="utf-8"))
        self.assertEqual(data["schemaVersion"], 1)
        self.assertEqual(data["kind"], "addon")
        self.assertEqual(data["name"], "owned-channel-comms")
        self.assertEqual(data["title"], "Owned-channel communications")
        self.assertEqual(data["description"], "Use when writing or triaging posts, replies, or inbox threads on owned channels.")
        self.assertEqual(data["useWhen"], "writing or triaging posts, replies, or inbox threads on owned channels")
        self.assertEqual(data["requires"], [])
        self.assertEqual(data["router"], "SKILL.md")


class TestPreflightPlatformCaps(unittest.TestCase):
    """Verify PLATFORM_CAPS data table."""

    def test_platform_caps_exist(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        PLATFORM_CAPS = ns["PLATFORM_CAPS"]

        for platform in ("linkedin", "x", "facebook", "instagram", "youtube_description", "newsletter"):
            self.assertIn(platform, PLATFORM_CAPS, f"Missing platform cap for '{platform}'")

    def test_x_cap_is_280(self):
        code = (ADDON_ROOT / "scripts" / "preflight.py").read_text(encoding="utf-8")
        ns = {}
        exec(code, ns)
        PLATFORM_CAPS = ns["PLATFORM_CAPS"]
        self.assertEqual(PLATFORM_CAPS["x"], 280)


class TestPreflightCLI(unittest.TestCase):
    """Verify CLI main() works with --json flag."""

    def test_cli_json_output(self):
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"kind": "personal", "channels": ["x"], "pronouns": "i", "banned_claims": []}, f)
            profile_path = f.name
        try:
            result = subprocess.run(
                [sys.executable, str(ADDON_ROOT / "scripts" / "preflight.py"), "--platform", "x", "--channel", "x", "--text-file", "-", "--profile-json", profile_path, "--json"],
                input="Hello world",
                capture_output=True,
                text=True,
            )
            output = json.loads(result.stdout)
            self.assertIn("status", output)
            self.assertEqual(output["status"], "PASS")
        finally:
            Path(profile_path).unlink()

    def test_cli_fail_output(self):
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump({"kind": "personal", "channels": ["x"], "pronouns": "i", "banned_claims": []}, f)
            profile_path = f.name
        try:
            result = subprocess.run(
                [sys.executable, str(ADDON_ROOT / "scripts" / "preflight.py"), "--platform", "x", "--channel", "org:linkedin", "--text-file", "-", "--profile-json", profile_path, "--json"],
                input="Hello world",
                capture_output=True,
                text=True,
            )
            output = json.loads(result.stdout)
            self.assertEqual(output["status"], "FAIL")
        finally:
            Path(profile_path).unlink()


class TestSKILLMdFrontmatter(unittest.TestCase):
    """Verify SKILL.md frontmatter matches the brief."""

    def test_frontmatter_name(self):
        skill_path = ADDON_ROOT / "SKILL.md"
        text = skill_path.read_text(encoding="utf-8")
        match = re.search(r"(?ms)^---\n.*?^name:\s*(.+?)\n", text)
        self.assertIsNotNone(match, "Missing 'name' in SKILL.md frontmatter")
        self.assertEqual(match.group(1).strip(), "owned-channel-comms")

    def test_frontmatter_description(self):
        skill_path = ADDON_ROOT / "SKILL.md"
        text = skill_path.read_text(encoding="utf-8")
        match = re.search(r"(?ms)^---\n.*?^description:\s*(.+?)\n(?:[a-z_-]+:|---)", text)
        self.assertIsNotNone(match, "Missing 'description' in SKILL.md frontmatter")
        expected = "Use when writing or triaging posts, replies, or inbox threads on owned channels."
        actual = re.sub(r"^[>|][-+]?\s*", "", match.group(1).strip())
        actual = " ".join(actual.strip("\"'").split())
        self.assertEqual(actual, expected)


class TestNoSecretsOrBusinessNames(unittest.TestCase):
    """AC-5 privacy: no owner/client data or secrets in shipped files."""

    def test_no_secrets_in_addon_files(self):
        secret_patterns = [r"api[_\-]?key", r"secret", r"password", r"token"]
        for path in _addon_text_files():
            text = path.read_text(encoding="utf-8")
            for pattern in secret_patterns:
                with self.subTest(file=path, pattern=pattern):
                    matches = list(re.finditer(pattern, text, re.IGNORECASE))
                    for m in matches:
                        line_start = text.rfind("\n", 0, m.start()) + 1
                        line_end = text.find("\n", m.end())
                        line = text[line_start:line_end] if line_end >= 0 else text[line_start:]
                        # Allow references to documentation or user-owned paths
                        allowed = (
                            ".chaos-engine-user" in line
                            or "outbound-send" in line
                            or "placeholder" in line.lower()
                            or pattern == r"token" and ("denylist" in line.lower() or "for " in line or "allow_bilingual_tech_tokens" in line)
                            or pattern == r"secret" and "data" in line.lower()
                            # Allow Python variable named 'token' in code context
                            or re.search(r"\bfor\s+\w*token\w*\s+in\b", line)
                            or re.search(r"\bif\s+\w*token\w*\.", line)
                        )
                        if allowed:
                            continue
                        self.fail(f"{path}: found potential secret pattern '{pattern}': {line.strip()}")


class TestAddonOnDemandFamily(unittest.TestCase):
    """Verify the add-on is on-demand (not in always-loaded bundle)."""

    def test_addon_not_in_always_loaded(self):
        code = (runtime_root(ROOT) / "harness_index.py").read_text(encoding="utf-8")
        ns = {"__file__": str(runtime_root(ROOT) / "harness_index.py")}
        exec(code, ns)
        SKILLS = ns["SKILLS"]
        for entry in SKILLS:
            name = entry[0]
            if name == "owned-channel-comms":
                self.assertEqual(entry[4], "on-demand", f"Expected on-demand family, got: {entry[4]}")
                break
        else:
            self.fail("owned-channel-comms not found in SKILLS tuple")


class TestVoiceCardOnboarding710(unittest.TestCase):
    """#710 Wave 2: Empirical Voice Card extractor, hard banned_words preflight & --learn-diff."""

    def test_extract_voice_card_banned_word_preflight_and_learn_diff(self):
        import tempfile

        mod_path = ADDON_ROOT / "scripts" / "extract_voice_card.py"
        spec = importlib.util.spec_from_file_location("extract_voice_card_710", mod_path)
        evc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(evc)

        pre_path = ADDON_ROOT / "scripts" / "preflight.py"
        pre_spec = importlib.util.spec_from_file_location("preflight_710", pre_path)
        pre = importlib.util.module_from_spec(pre_spec)
        pre_spec.loader.exec_module(pre)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            samples = root / "samples"
            for ch in ("linkedin", "x", "newsletter"):
                (samples / ch).mkdir(parents=True)
                for idx in range(5):
                    (samples / ch / f"s{idx}.md").write_text(
                        f"Shipping code cleanly beats hype! However, tests don't lie — step {idx} matters.\n\nKeep building.",
                        encoding="utf-8",
                    )
            rc = evc.main([
                "--name", "founder",
                "--samples-dir", str(samples),
                "--out-root", str(root),
                "--banned-words", "synergy,delighted",
                "--signature-phrases", "ship the proof",
                "--corrections", "Short paragraphs",
            ])
            self.assertEqual(0, rc)
            prof_json = root / ".chaos-engine-user" / "voice-profiles" / "founder.json"
            card_md = root / ".chaos-engine-user" / "voice-profiles" / "VOICE-CARD.md"
            self.assertTrue(prof_json.is_file())
            self.assertTrue(card_md.is_file())
            profile = json.loads(prof_json.read_text(encoding="utf-8"))
            self.assertEqual(15, profile["dimensions"]["calibration"]["sample_count"])
            self.assertTrue(profile["dimensions"]["calibration"]["multi_channel_ok"])
            self.assertGreater(profile["dimensions"]["contractions_ratio"], 0.0)

            blocked = pre.preflight_post("We are delighted about synergy today.", platform="linkedin", voice_profile=profile, channel="linkedin")
            self.assertEqual("FAIL", blocked["status"])
            self.assertTrue(any(f["code"] == "banned-word" for f in blocked["findings"]), blocked)

            clean = pre.preflight_post("Tests don't lie. Keep shipping proof.", platform="linkedin", voice_profile=profile, channel="linkedin")
            self.assertEqual("PASS", clean["status"], clean)

            diff_res = evc.learn_from_diff("We are excited to leverage futuristic synergy today.", "We build reliable tests today.", profile)
            self.assertIn("synergy", diff_res["proposed_profile"]["banned_words"])


if __name__ == "__main__":
    unittest.main()
