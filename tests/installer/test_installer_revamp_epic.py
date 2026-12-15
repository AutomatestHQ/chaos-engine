"""#627 W8 installer revamp epic scope checks."""

from __future__ import annotations

import inspect
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BOOT = (ROOT / "installer" / "bootstrap_parts" / "05.py").read_text(encoding="utf-8")
BOOT6 = (ROOT / "installer" / "bootstrap_parts" / "06.py").read_text(encoding="utf-8")
INST = (ROOT / "installer" / "install_parts" / "03.py").read_text(encoding="utf-8")


class InstallerRevampEpicTests(unittest.TestCase):
    def test_project_scope_does_not_mutate_user_claude_home(self):
        # project scope resolution keeps project scope when overlay exists
        self.assertIn('if scope_source == "default" and overlay and not migrate:', BOOT6)
        self.assertIn('scope = "project"', BOOT6)
        self.assertIn("keeping project scope", BOOT6.lower())
        # project-scoped install path must not touch user-home Claude files
        self.assertNotIn('Path.home() / ".claude"', INST)
        self.assertNotIn("~/.claude", INST)
        # user-scope wiring is only selected by explicit user-scope flags
        self.assertIn("args._user_scope = scope == \"user\"", BOOT6)

    def test_hosts_receipt_records_scope(self):
        self.assertIn('host_bind["install_scope"] = install_scope', INST)
        self.assertIn('receipt["installScope"] = install_scope', INST)
        self.assertIn('CHAOS_ENGINE_INSTALL_SCOPE', INST)

    def test_auto_repair_allowlist_expanded_and_visible_only_when_unhealthy(self):
        for name in ("hooks", "core", "mcps", "skills", "roles", "tools", "maven-tools-mcp", "memory", "graphify", "mempalace", "retrieval-config", "mcp-bindings", "secret-guard", ):
            self.assertIn(f'"{name}"', BOOT)
        self.assertIn("_mapped_repair_name", BOOT)
        self.assertIn("REPAIRABLE_COMPONENTS", BOOT)
        verify = BOOT[BOOT.index("def _verify_and_activate"):]
        self.assertIn("if _required_install_unhealthy(doctor):", verify)
        self.assertIn("Self-heal failed checks", verify)
        start = verify.index("if _required_install_unhealthy(doctor):")
        block = verify[start:start + 1200]
        self.assertIn("Self-heal failed checks", block)
        # no self-heal line before unhealthy gate in verify flow
        self.assertNotIn("Self-heal failed checks", verify[:start])

    def test_activate_before_verify_then_conditional_self_heal(self):
        verify = BOOT[BOOT.index("def _verify_and_activate"):]
        self.assertLess(verify.index('confirm("Activate clients")'), verify.index('"Verify"'))
        self.assertLess(verify.index('"Verify"'), verify.index("Self-heal failed checks"))
        self.assertIn('phase="heal"', BOOT)

    def test_rollback_only_prior_install_with_backup(self):
        rb = BOOT[BOOT.index("def _rollback_replaced_core"):]
        self.assertIn("prior_install", rb)
        self.assertIn("backup", rb)
        self.assertIn("if prior_install and backup.exists()", rb)
