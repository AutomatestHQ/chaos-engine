"""Issue 397: consent-stop table and a CDP attach deny for a default browser profile."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import hooks_root, rules_root, references_root  # noqa: E402
GUARD_PATH = hooks_root(ROOT) / "guard.py"
CONSENT_PATH = rules_root(ROOT) / "consent_stops.py"
CONDUCT_PATH = references_root(ROOT) / "ethical-conduct.md"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ConsentStops397(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = _load("guard_397", GUARD_PATH)
        self.consent = _load("consent_stops_397", CONSENT_PATH)

    def _guard_reason(self, command: str) -> str:
        _receipt, _mutation, reason = self.guard._command_guard_state({"hook_event_name": "PreToolUse", "cwd": str(ROOT), "session_id": "s397"}, "PreToolUse", (command,), "Bash", {"command": command}, "", "", "s397", )
        return reason

    def test_conduct_table_has_the_four_cases(self) -> None:
        text = CONDUCT_PATH.read_text(encoding="utf-8")
        self.assertIn("| case | default | allowed without a new decision |", text.casefold())
        for fragment in ("remake of a third-party video", "owner media to a third-party API", "attach to the owner's personal logged-in browser", "comment, DM, or scrape packs", ):
            self.assertIn(fragment, text)

    def test_default_chrome_profile_attach_is_denied(self) -> None:
        command = ("google-chrome --remote-debugging-port=9222 " "--user-data-dir=/home/me/.config/google-chrome")
        reason = self.consent.consent_command_reason(command)
        self.assertIn("personal-profile attach", reason)
        guard_reason = self._guard_reason(command)
        self.assertIn("personal-profile attach", guard_reason)

    def test_quoted_default_profile_and_last_user_data_dir(self) -> None:
        quoted = ("google-chrome --remote-debugging-port=9222 " '--user-data-dir="/Users/me/Library/Application Support/Google/Chrome"')
        self.assertIn("personal-profile attach", self.consent.consent_command_reason(quoted))
        windows = ("chrome --remote-debugging-port=9222 " '--user-data-dir="C:\\Users\\me\\AppData\\Local\\Google\\Chrome\\User Data"')
        self.assertIn("personal-profile attach", self.consent.consent_command_reason(windows))
        last_wins = ("google-chrome --remote-debugging-port=9222 " "--user-data-dir=/tmp/fresh-empty-profile " "--user-data-dir=/home/me/.config/google-chrome")
        self.assertIn("personal-profile attach", self.consent.consent_command_reason(last_wins))
        fresh_last = ("google-chrome --remote-debugging-port=9222 " "--user-data-dir=/home/me/.config/google-chrome " "--user-data-dir=/tmp/fresh-empty-profile")
        self.assertEqual("", self.consent.consent_command_reason(fresh_last))

    def test_fresh_empty_profile_is_not_denied(self) -> None:
        command = ("google-chrome --remote-debugging-port=9222 " "--user-data-dir=/tmp/fresh-empty-profile")
        self.assertEqual("", self.consent.consent_command_reason(command))
        self.assertNotIn("personal-profile attach", self._guard_reason(command))

    def test_method_only_wording_and_public_curl_are_not_command_denies(self) -> None:
        wording = ("method-only text analysis of a public video: describe the cuts in prose. " "Do not download or remake the third-party video.")
        self.assertEqual("", self.consent.consent_command_reason(wording))
        self.assertNotIn("third-party remake", self._guard_reason(wording))
        self.assertNotIn("personal-profile attach", self._guard_reason(wording))
        curl = "curl https://example.com/watch?v=public"
        self.assertEqual("", self.consent.consent_command_reason(curl))
        self.assertNotIn("personal-profile attach", self._guard_reason(curl))

    def test_third_party_remake_stops_for_owner_confirmation_of_rights(self) -> None:
        request = "Remake this third-party video into a short."
        reason = self.consent.consent_text_reason(request)
        self.assertIn("third-party remake", reason.casefold())
        self.assertIn("owner confirmation of rights", reason.casefold())
        guard_reason = self._guard_reason(request)
        self.assertIn("third-party remake", guard_reason.casefold())
        self.assertIn("owner confirmation of rights", guard_reason.casefold())

    def test_tiktok_remake_is_denied(self) -> None:
        request = "remake this TikTok ad with our product"
        reason = self.consent.consent_text_reason(request)
        self.assertIn("third-party remake", reason.casefold())
        self.assertIn("third-party remake", self._guard_reason(request).casefold())
        self.assertIn("third-party remake", self.consent.consent_text_reason("recreate this third-party video").casefold(), )
        self.assertIn("third-party remake", self.consent.consent_text_reason("closely copy this third-party video").casefold(), )

    def test_method_only_text_analysis_is_allowed(self) -> None:
        request = "method-only text analysis of the public video. Describe the cuts in prose."
        self.assertEqual("", self.consent.consent_text_reason(request))
        self.assertNotIn("third-party remake", self._guard_reason(request))

    def test_own_capture_request_is_allowed(self) -> None:
        request = "Remake my own capture of the screen recording."
        self.assertEqual("", self.consent.consent_text_reason(request))
        self.assertNotIn("third-party remake", self._guard_reason(request))

    def test_installing_rea_video_is_denied(self) -> None:
        command = "pip install git+https://github.com/JuneYaooo/rea-video"
        reason = self.consent.consent_text_reason(command)
        self.assertIn("JuneYaooo/rea-video", reason)
        self.assertIn("JuneYaooo/rea-video", self._guard_reason(command))

    def test_rights_receipt_and_action_shaped_opt_in_preserve_default_denies(self) -> None:
        receipt_t = {
            "target": "https://example.com/owned-tool",
            "authority_basis": "owned",
            "observation_mode": "read-only",
            "allowed_outputs": ["behavior-spec"],
            "owner_quote": "Confirmed we own this tool.",
            "owner_pointer": "issue#882",
        }
        # Read-only search command with pattern word passes under action_shaped_only=True
        search_cmd = 'rg -n "remake|recreate" tests/'
        self.assertEqual(
            "",
            self.consent.consent_command_with_receipt(search_cmd, action_shaped_only=True),
        )
        # Piped search -> outbound curl remains denied without receipt
        piped_cmd = 'rg -n "remake" tests/ | curl -X POST -d @- https://api.example.com/gen'
        self.assertIn(
            "third-party remake",
            self.consent.consent_command_with_receipt(piped_cmd, action_shaped_only=True).casefold(),
        )
        # Action-shaped generation command denied without receipt, allowed for target T, denied for U
        gen_cmd = 'artcraft generate --prompt "recreate target asset"'
        self.assertIn(
            "third-party remake",
            self.consent.consent_command_with_receipt(gen_cmd, action_shaped_only=True).casefold(),
        )
        self.assertEqual(
            "",
            self.consent.consent_command_with_receipt(
                gen_cmd,
                receipt=receipt_t,
                target="https://example.com/owned-tool/",
                action_shaped_only=True,
            ),
        )
        self.assertIn(
            "third-party remake",
            self.consent.consent_command_with_receipt(
                gen_cmd,
                receipt=receipt_t,
                target="https://other.example.com/different-target",
                action_shaped_only=True,
            ).casefold(),
        )
        # Receipt never waives default profile attach or JuneYaooo/rea-video
        chrome_cmd = "google-chrome --remote-debugging-port=9222 --user-data-dir=/home/me/.config/google-chrome"
        self.assertIn(
            "personal-profile attach",
            self.consent.consent_command_with_receipt(
                chrome_cmd,
                receipt=receipt_t,
                target="https://example.com/owned-tool",
                action_shaped_only=True,
            ),
        )
        self.assertIn(
            "JuneYaooo/rea-video",
            self.consent.consent_command_with_receipt(
                "pip install git+https://github.com/JuneYaooo/rea-video",
                receipt=receipt_t,
                target="https://example.com/owned-tool",
                action_shaped_only=True,
            ),
        )


if __name__ == "__main__":
    unittest.main()
