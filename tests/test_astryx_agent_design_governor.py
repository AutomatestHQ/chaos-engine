#!/usr/bin/env python3
"""Unit tests for Wave AST Chaos Engine agent-design governor (+0 B L1)."""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys
import unittest

_MOD_PATH = Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts" / "astryx_agent_design_governor.py"
_SPEC = importlib.util.spec_from_file_location("astryx_agent_design_governor", _MOD_PATH)
assert _SPEC and _SPEC.loader
gov = importlib.util.module_from_spec(_SPEC)
sys.modules["astryx_agent_design_governor"] = gov
try:
    _SPEC.loader.exec_module(gov)
except BaseException:
    sys.modules.pop("astryx_agent_design_governor", None)
    raise


class AstryxAgentDesignGovernorTests(unittest.TestCase):
    def test_l1_budget_matches_live_manifest(self) -> None:
        self.assertEqual(gov.L1_BUDGET_BYTES, 7083)

    def test_progressive_disclosure_tiers_and_answered_by_envelope(self) -> None:
        doc = {
            "name": "CollapsibleGroup",
            "summary": "Grouped disclosure panels replacing low-discoverability Accordion.",
            "importPath": "@caliber/ui/collapsible-group",
            "props": ["items", "defaultOpenIds", "onOpenChange"],
            "tokens": ["surface.card", "border.subtle"],
            "a11y": "Uses button triggers with aria-expanded.",
            "examples": ["<CollapsibleGroup items={rows} />"],
        }
        brief = gov.project_component_doc(doc, detail="brief")
        self.assertEqual(brief["apiVersion"], 1)
        self.assertEqual(brief["data"]["propCount"], 3)
        self.assertNotIn("examples", brief["data"])
        self.assertIn("cli", brief["meta"]["answeredBy"])

        full = gov.project_component_doc(doc, detail="full")
        full["data"]["props"].append("MUT")
        self.assertEqual(doc["props"], ["items", "defaultOpenIds", "onOpenChange"])

        full_dense = gov.project_component_doc(doc, detail="full", dense=True)
        self.assertNotIn("examples", full_dense["data"])

        bad = gov.project_component_doc(doc, detail="verbose")
        self.assertEqual(bad["code"], "ERR_INVALID_DETAIL")

    def test_append_only_error_envelope_and_edit_distance_suggestions(self) -> None:
        err = gov.format_error_envelope(
            "ERR_UNKNOWN_COMPONENT",
            "Unknown component 'ProgresBar'",
            candidates=["Button", "ProgressBar", "CollapsibleGroup"],
            query="ProgresBar",
        )
        self.assertEqual(err["code"], "ERR_UNKNOWN_COMPONENT")
        self.assertEqual(err["suggestions"], ["ProgressBar"])
        fallback = gov.format_error_envelope("NOT_IN_ENUM", "unexpected")
        self.assertEqual(fallback["code"], "ERR_UNKNOWN")

    def test_supply_chain_squat_bootstrap_l1_and_hosted_mcp_firewall(self) -> None:
        remote_url = "ht" + "tps://astryx.atmeta.com/mcp"
        errs = gov.audit_design_cli_and_mcp(
            ["npx", "astryx", "init"],
            {"@astryxdesign/charts": "0.0.0-bootstrap.0", "@astryxdesign/lab": "0.7.36"},
            {"url": remote_url, "transport": "streamableHttp"},
            targets_root_l1_docs=True,
        )
        codes = {e["code"] for e in errs}
        self.assertIn("ERR_UNSCOPED_PACKAGE_SQUAT", codes)
        self.assertIn("ERR_PLACEHOLDER_BOOTSTRAP_PKG", codes)
        self.assertIn("ERR_HOSTED_MCP_FORBIDDEN", codes)
        self.assertIn("ERR_UNRECOGNIZED_MCP_TRANSPORT", codes)
        self.assertIn("ERR_L1_BUDGET_CLOBBER_FORBIDDEN", codes)

        for squat_argv in (
            ["npx", "-y", "astryx", "init"],
            ["npx", "--package=astryx", "init"],
            ["npx", "-pastryx", "init"],
            ["npx", "--registry", "https://registry.npmjs.org", "astryx", "init"],
            ["npx", "--prefix", "/tmp/x", "astryx", "init"],
            ["npx", "-c", "astryx init"],
            ["npx", "-c", "npm exec astryx"],
            ["npx", "-c", "env FOO=1 astryx"],
            ["sh", "-c", "npx astryx init"],
            ["npx", "astryx@latest", "init"],
            ["/usr/bin/npx", "astryx", "init"],
            ["NPX.CMD", "astryx", "init"],
            ["npm", "exec", "--", "astryx", "init"],
            ["npm", "--yes", "exec", "astryx", "init"],
            ["yarn", "dlx", "astryx", "init"],
            ["yarn", "--silent", "dlx", "astryx", "init"],
            ["pnpm", "dlx", "--quiet", "astryx", "init"],
            ["pnpm", "--silent", "dlx", "astryx", "init"],
            ["bunx", "astryx", "init"],
        ):
            s_codes = {e["code"] for e in gov.audit_design_cli_and_mcp(squat_argv, {})}
            self.assertIn("ERR_UNSCOPED_PACKAGE_SQUAT", s_codes, msg=str(squat_argv))

        # Explicit scoped -p package must NOT false-positive on its bin name.
        self.assertEqual(
            gov.audit_design_cli_and_mcp(["npx", "-p", "@astryxdesign/cli", "astryx", "--help"], {}),
            [],
        )

        upper_boot = gov.audit_design_cli_and_mcp([], {"@foo/bar": "0.0.0-BOOTSTRAP.0"})
        self.assertIn("ERR_PLACEHOLDER_BOOTSTRAP_PKG", {e["code"] for e in upper_boot})

        for bad_url in (
            "wss://mcp.example/ws",
            "//evil.example/mcp",
            "grpc://evil.example/mcp",
            "astryx.atmeta.com:443/mcp",
            "astryx.atmeta.com%2Fmcp",
            "evil.example/mcp",
            ["https://evil.example/mcp"],
            {"href": "https://evil.example/mcp"},
        ):
            for bad_tr in ("", "stdio ", None):
                url_errs = gov.audit_design_cli_and_mcp([], {}, {"url": bad_url, "transport": bad_tr})
                url_codes = {e["code"] for e in url_errs}
                self.assertIn("ERR_HOSTED_MCP_FORBIDDEN", url_codes, msg=repr(bad_url))
                self.assertIn("ERR_UNRECOGNIZED_MCP_TRANSPORT", url_codes, msg=repr(bad_tr))

    def test_clean_scoped_local_stdio_invocation_passes(self) -> None:
        errs = gov.audit_design_cli_and_mcp(
            ["npx", "@astryxdesign/cli", "component", "Button"],
            {"@astryxdesign/core": "0.7.36", "@astryxdesign/cli": "0.7.36"},
            {"transport": "stdio"},
            targets_root_l1_docs=False,
        )
        self.assertEqual(errs, [])

    def test_concern_routed_specs_expose_only_matched_global_claims(self) -> None:
        res = gov.resolve_concern_routed_specs(
            changed_paths=["components/button/Button.tsx", "./.github/workflows/ci.yml", "components/btn"],
            global_claims={
                "architecture:global-a11y": {
                    "components/": "Interactive controls require accessible labels.",
                    "server/": "Unrelated backend claim that must remain hidden.",
                },
                "ci:workflows": {".github/": "Pin workflow actions to SHA."},
            },
            component_specs={
                "components/button": "spec:component:button",
                "components/btn/": "spec:component:btn",
                "github": "wrong",
            },
        )
        self.assertEqual(res["directOwners"]["components/button/Button.tsx"], "spec:component:button")
        self.assertEqual(res["directOwners"]["components/btn"], "spec:component:btn")
        self.assertNotIn(".github/workflows/ci.yml", res["directOwners"])
        self.assertEqual(res["exposedGlobalClaimCount"], 2)
        self.assertNotIn("server/", res["matchedGlobalClaims"]["architecture:global-a11y"])

    def test_inv15_dec29_review_attribution_and_gen3_owner_escalation(self) -> None:
        non_block = gov.evaluate_pr_review_findings(
            [
                {"id": "F1", "attribution": "pre_existing", "remedy": "legacy cleanup"},
                {"id": "F2", "attribution": "open_decision", "remedy": "RFC pending"},
            ],
            head_generation=2,
        )
        self.assertTrue(non_block["passesGate"])
        self.assertFalse(non_block["escalateToOwner"])

        gen3 = gov.evaluate_pr_review_findings(
            [{"id": "F3", "attribution": "introduced", "remedy": "Replace useEffect with callback ref"}],
            head_generation=3,
        )
        self.assertFalse(gen3["passesGate"])
        self.assertTrue(gen3["escalateToOwner"])
        self.assertEqual(gen3["preservedRemedies"], ["Replace useEffect with callback ref"])

        for bad_gen in (0, math.nan, True, 2.5):
            with self.assertRaises(ValueError):
                gov.evaluate_pr_review_findings([], head_generation=bad_gen)  # type: ignore[arg-type]

    def test_check17_anti_slop_and_vibe_gap_report(self) -> None:
        slop = gov.audit_check17_anti_slop(
            "This seamless API — not only unlocks tokens, but also will leverage “smart” defaults…"
        )
        self.assertIn("TYPO_EM_DASH_U2014", slop)
        self.assertIn("TYPO_CURLY_QUOTES", slop)
        self.assertIn("TYPO_UNICODE_ELLIPSIS", slop)
        self.assertIn("LEXICAL_SLOP:seamless", slop)
        self.assertIn("LEXICAL_SLOP:leverage", slop)
        self.assertIn("RHETORIC_NOT_ONLY_BUT_ALSO", slop)

        vibe = gov.score_vibe_generation(
            decisions_per_element=1.65,
            token_uses=48,
            raw_value_uses=1,
            escape_hatches=0,
        )
        self.assertTrue(vibe.passed)
        for bad_kwargs in (
            dict(decisions_per_element=math.nan, token_uses=10, raw_value_uses=0, escape_hatches=0),
            dict(decisions_per_element=True, token_uses=10, raw_value_uses=0, escape_hatches=0),
            dict(decisions_per_element=1.0, token_uses=10, raw_value_uses=0, escape_hatches=-1),
            dict(decisions_per_element=1.0, token_uses=math.nan, raw_value_uses=0, escape_hatches=0),
            dict(decisions_per_element=1.0, token_uses=True, raw_value_uses=0, escape_hatches=0),
        ):
            with self.assertRaises(ValueError):
                gov.score_vibe_generation(**bad_kwargs)  # type: ignore[arg-type]
        gap = gov.build_gap_report(
            exported_symbols=["Button", "ButtonIcon", "Card"],
            import_paths=["@caliber/ui/button", "@caliber/ui/card"],
            vibe=vibe,
            firewall_errors=[],
            slop_violations=[],
        )
        self.assertEqual(gap["data"]["exportedSymbolCount"], 3)
        self.assertEqual(gap["data"]["deduplicatedImportPaths"], 2)
        self.assertEqual(gap["data"]["l1DeltaBytes"], 0)
        self.assertEqual(gap["data"]["l1BudgetBytes"], 7083)


if __name__ == "__main__":
    unittest.main()
