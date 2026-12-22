"""Tests for Ubuntu 24.04 AppArmor userns sandbox doctor (#1174)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "doctor"))

from check_linux_userns_sandbox import diagnose_linux_userns, render_apparmor_profile  # noqa: E402


class LinuxUsernsDoctorTests(unittest.TestCase):
    def _which(self, name: str) -> str | None:
        return "/usr/bin/bwrap" if name == "bwrap" else None

    def test_ubuntu_2404_restricted_without_profile_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sysctl = root / "apparmor_restrict_unprivileged_userns"
            clone_ctl = root / "unprivileged_userns_clone"
            profile = root / "chaos-bwrap"
            loaded = root / "profiles"
            sysctl.write_text("1\n", encoding="utf-8")
            clone_ctl.write_text("1\n", encoding="utf-8")
            loaded.write_text("usr.bin.firefox (enforce)\n", encoding="utf-8")

            rep = diagnose_linux_userns(
                os_name="Linux",
                sysctl_path=sysctl,
                clone_sysctl_path=clone_ctl,
                profile_path=profile,
                loaded_profiles_path=loaded,
                which_fn=self._which,
            )
            self.assertFalse(rep.ok)
            self.assertEqual("blocked_apparmor_userns", rep.status)
            self.assertTrue(rep.fail_closed)
            self.assertFalse(rep.allow_unsandboxed_fallback)
            self.assertIn("userns,", rep.remediation_profile)

    def test_ubuntu_2404_with_loaded_profile_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sysctl = root / "apparmor_restrict_unprivileged_userns"
            clone_ctl = root / "unprivileged_userns_clone"
            profile = root / "chaos-bwrap"
            loaded = root / "profiles"
            sysctl.write_text("1\n", encoding="utf-8")
            clone_ctl.write_text("1\n", encoding="utf-8")
            profile.write_text(render_apparmor_profile(), encoding="utf-8")
            loaded.write_text("chaos-bwrap (unconfined)\n", encoding="utf-8")

            rep = diagnose_linux_userns(
                os_name="Linux",
                sysctl_path=sysctl,
                clone_sysctl_path=clone_ctl,
                profile_path=profile,
                loaded_profiles_path=loaded,
                which_fn=self._which,
                userns_probe_fn=lambda: (True, "ok"),
            )
            self.assertTrue(rep.ok)
            self.assertEqual("ok", rep.status)
            self.assertFalse(rep.allow_unsandboxed_fallback)

    def test_missing_runtime_and_disabled_clone_never_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = diagnose_linux_userns(
                os_name="Linux",
                sysctl_path=root / "none",
                clone_sysctl_path=root / "none2",
                profile_path=root / "p",
                loaded_profiles_path=root / "l",
                which_fn=lambda _n: None,
            )
            self.assertFalse(missing.ok)
            self.assertEqual("missing_runtime", missing.status)
            self.assertFalse(missing.allow_unsandboxed_fallback)

            clone_ctl = root / "unprivileged_userns_clone"
            clone_ctl.write_text("0\n", encoding="utf-8")
            blocked = diagnose_linux_userns(
                os_name="Linux",
                sysctl_path=root / "none",
                clone_sysctl_path=clone_ctl,
                profile_path=root / "p",
                loaded_profiles_path=root / "l",
                which_fn=self._which,
            )
            self.assertFalse(blocked.ok)
            self.assertEqual("blocked_userns_clone", blocked.status)
            self.assertFalse(blocked.allow_unsandboxed_fallback)


if __name__ == "__main__":
    unittest.main()
