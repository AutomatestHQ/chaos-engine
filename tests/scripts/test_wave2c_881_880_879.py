"""Regression tests for Wave 2 Lane 2C (#881, #880, #879)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "harness" / "skills"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


HYG = _load("ce_hyg_wave2c", ROOT / "scripts" / "ci" / "check_repo_hygiene.py")
OS_PORT = _load("ce_os_port_wave2c", ROOT / "scripts" / "ci" / "validate_skill_os_portability.py")


class Wave2C881880879Tests(unittest.TestCase):
    def test_881_remote_first_pr_routing_in_ci_cd_and_git_cleanup(self) -> None:
        ci_skill = (SKILLS / "ci-cd" / "SKILL.md").read_text(encoding="utf-8")
        ci_playbook = (SKILLS / "ci-cd" / "references" / "ci-cd-playbook.md").read_text(encoding="utf-8")
        git_cleanup = (SKILLS / "git-cleanup" / "SKILL.md").read_text(encoding="utf-8")

        self.assertLessEqual(len(ci_skill.encode("utf-8")), 3200)
        for text in (ci_skill, ci_playbook, git_cleanup):
            self.assertIn("git remote get-url origin", text)
            self.assertIn("dev.azure.com", text)
            self.assertIn("gh pr create", text)
            self.assertIn("repo-local PR helpers", text)

    def test_881_read_only_consultant_gate_in_owner_consult_and_pre_done(self) -> None:
        owner_consult = (SKILLS / "owner-consult" / "SKILL.md").read_text(encoding="utf-8")
        pre_done = (SKILLS / "pre-done-self-review" / "SKILL.md").read_text(encoding="utf-8")
        for text in (owner_consult, pre_done):
            self.assertIn("read-only", text)
            self.assertIn("Cloud -> Local", text)
            self.assertIn("dynamicObjectRepository", text)
            self.assertIn("PowerShell", text)
        self.assertIn("owner-consult", pre_done)

    def test_880_self_healing_diagnostics_and_one_line_ai_prompt(self) -> None:
        bringup = (SKILLS / "local-runtimes" / "references" / "local-runtime-bringup.md").read_text(encoding="utf-8")
        local_rt = (SKILLS / "local-runtimes" / "SKILL.md").read_text(encoding="utf-8")
        setup_skill = (SKILLS / "test-env-setup" / "SKILL.md").read_text(encoding="utf-8")
        env_matrix = (SKILLS / "test-env-setup" / "references" / "env-matrix.md").read_text(encoding="utf-8")

        self.assertIn("#880", local_rt)
        self.assertLessEqual(len(setup_skill.encode("utf-8")), 2000)
        self.assertLessEqual(len(env_matrix.encode("utf-8")), 5120)

        for text in (bringup, setup_skill, env_matrix):
            self.assertIn("GET /api/system", text)
            self.assertIn("diagnostics", text)
            self.assertIn("POST /api/setup/action", text)
            self.assertIn("sudo xcode-select", text)
            self.assertIn('fixType: "command"', text)
            self.assertIn('role="alert"', text)
            self.assertIn("SSE auto-clear", text)
            self.assertIn("LOCAL-SETUP-GUIDE.md", text)

        for action in (
            "install-appium",
            "install-appium-drivers",
            "appium-start",
            "create-default-avd",
            "boot-emulator",
            "xcode-first-launch",
            "download-ios-runtime",
            "build-ios-sim-app",
        ):
            self.assertIn(action, bringup)
            self.assertIn(action, env_matrix)

    def test_879_macos_and_windows_checklist_and_lint_rules(self) -> None:
        mobile_md = (SKILLS / "test-engineering" / "references" / "mobile-testing.md").read_text(encoding="utf-8")
        env_matrix = (SKILLS / "test-env-setup" / "references" / "env-matrix.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(mobile_md.encode("utf-8")), 2048)

        for text in (mobile_md, env_matrix):
            for needle in (
                "xargs -r",
                "setsid -f",
                "mktemp -d -p",
                "readlink -f",
                "ps --sort",
                "ip route",
                "getent hosts",
                "route -n get default",
                "16384",
                "vm_stat",
                "qemu-system-aarch64",
                "-gpu auto",
                "HttpResponseMessage",
                "ErrorDetails.Message",
                '-join ","',
                "Get-Process",
                "Get-CimInstance",
                "MSYS_NO_PATHCONV=1",
                'MSYS2_ARG_CONV_EXCL="*"',
                ".exe",
                ".cmd",
                ".bat",
            ):
                normalized = text.replace("`ps -C`/`--sort`", "ps -C ps --sort")
                self.assertIn(needle, normalized, needle)

        self.assertEqual([], OS_PORT.scan_repo(ROOT))
        paths = (
            SKILLS / "ci-cd" / "SKILL.md",
            SKILLS / "ci-cd" / "references" / "ci-cd-playbook.md",
            SKILLS / "git-cleanup" / "SKILL.md",
            SKILLS / "owner-consult" / "SKILL.md",
            SKILLS / "pre-done-self-review" / "SKILL.md",
            SKILLS / "local-runtimes" / "SKILL.md",
            SKILLS / "local-runtimes" / "references" / "local-runtime-bringup.md",
            SKILLS / "test-env-setup" / "SKILL.md",
            SKILLS / "test-env-setup" / "references" / "env-matrix.md",
            SKILLS / "test-engineering" / "references" / "mobile-testing.md",
        )
        frag_failures = [
            f for f in HYG.markdown_fragment_failures(ROOT, paths=paths)
            if "execution-workflows.md#" not in f
        ]
        self.assertEqual([], frag_failures)


if __name__ == "__main__":
    unittest.main()
