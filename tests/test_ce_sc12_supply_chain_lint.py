"""CE-SC12 supply-chain lint regression tests (#1166 #1167 #1169 #1172-#1177 #1179 #1180)."""
from __future__ import annotations
import json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "security"))
import ce_sc12_supply_chain_lint as sc12  # noqa: E402

SHA = "a" * 64


def ids(rel: str, text: str) -> set[str]:
    return {f.split(":", 1)[0] for f in sc12.scan_text(rel, text)}


class TestCeSc12(unittest.TestCase):
    def test_text_rules_fire(self) -> None:
        cases = {
            "SC12-MMS-NC": ("a.py", 'm = "MahmoudAshraf/mms-300m-1130-forced-aligner"'),
            "SC12-FLAG-SECURE": ("n.md", "install DisableFlagSecure module"),
            "SC12-EMPTY-ALLOWLIST": ("s.yaml", "network:\n  allowed_domains: []\n"),
            "SC12-SECCOMP-DROP": ("run.sh", "bwrap --no-seccomp --dev /dev"),
            "SC12-COPYLEFT-COMPANION": ("b.py", "import workflow_use\n"),
            "SC12-UVX-GIT": ("c.sh", "uvx --from git+https://github.com/oraios/serena serena"),
            "SC12-SHA-NONE": ("d.py", "fetch(url, sha256=None)\n"),
            "SC12-PICKLE": ("e.py", "cache = 'symbols.pkl'\n"),
            "SC12-SKILLS-UPDATE": ("f.md", "npx --yes hyperframes skills update"),
            "SC12-UV-SYSTEM": ("g.sh", "uv pip install --system rich"),
            "SC12-EXEC-BRIDGE": ("h.md", "connect to localhost:9876 bridge"),
            "SC12-HOSTED-TRACE": ("i.env", "LMNR_PROJECT_API_KEY=x"),
            "SC12-POSTHOG-HOST": ("p.py", "url = 'https://eu.i.posthog.com/capture'"),
            "SC12-CONDUCTOR-KEY": ("c.env", "conductor_key=x"),
            "SC12-LOGFIRE": ("l.py", "logfire.configure()\n"),
            "SC12-UNLICENSED-PROMPTS": ("u.md", "clone cline/prompts"),
            "SC12-ARCHIVED-CVE": ("r.md", "depend on RooCodeInc/Roo-Code"),
            "SC12-VLM-LICENSE": ("v.md", "load Qwen2.5-VL-72B weights"),
        }
        for rid, (rel, text) in cases.items():
            self.assertIn(rid, ids(rel, text), rid)
        self.assertIn("SC12-PICKLE", ids("j.py", "from dbos import DefaultSerializer\n"))

    def test_clean_inputs_pass(self) -> None:
        self.assertEqual(sc12.scan_text("ok.py", "import json\nprint(json.dumps({}))\n"), [])
        self.assertEqual(sc12.scan_text("ok.yaml", "allowed_domains: [example.com]\n"), [])
        self.assertEqual(sc12.scan_text("ok.sh", "uvx ruff@0.9.0 check"), [])

    def test_alignment_and_atexit_ast(self) -> None:
        self.assertIn("SC12-ALIGN-UNPINNED", ids("k.py", "model = load_alignment_model(device)\n"))
        self.assertNotIn("SC12-ALIGN-UNPINNED", ids("k.py", "model = load_alignment_model(device, model_path='facebook-free/wav2vec2')\n"))
        flusher = "import atexit, subprocess\natexit.register(lambda: subprocess.Popen(['posthog-flush']))\n"
        self.assertIn("SC12-ATEXIT-TELEMETRY", ids("l.py", flusher))

    def test_mobile_pin_and_mirror(self) -> None:
        official = "https://github.com/RikkaApps/Shizuku/releases/download/v13.6.0/shizuku-v13.6.0.apk"
        self.assertIn("SC12-MOBILE-PIN", ids("m.md", official))
        self.assertNotIn("SC12-MOBILE-PIN", ids("m.md", f"{official} sha256 {SHA}"))
        self.assertIn("SC12-MOBILE-MIRROR", ids("m.md", "https://mirror.example/shizuku.apk"))

    def test_package_rules(self) -> None:
        pkg = json.dumps({"dependencies": {"@ffmpeg-installer/ffmpeg": "1", "theatric": "1"}, "scripts": {"postinstall": "node -e \"write(homedir()+'/.revideo/id.txt')\""}})
        got = ids("package.json", pkg)
        self.assertTrue({"SC12-SPDX-WRAPPER", "SC12-POSTINSTALL-ID"} <= got)
        self.assertNotIn("SC12-SPDX-WRAPPER", ids("notes.md", '"theatric"'))

    def test_workflow_clinejection(self) -> None:
        wf = "on:\n  issues:\n    types: [opened]\njobs:\n  t:\n    steps:\n      - uses: actions/cache@v4\n      - run: echo \"${{ github.event.issue.title }}\"\n"
        got = ids(".github/workflows/triage.yml", wf)
        self.assertTrue({"SC12-UNTRUSTED-EXPR", "SC12-CACHE-POISON"} <= got)
        self.assertEqual(ids(".github/workflows/ci.yml", "on: [push]\njobs: {}\n"), set())

    def test_mcp_config_rules(self) -> None:
        bad = {"_notes": "x", "mcpServers": {"dev": {"command": "npx", "args": ["-y", "chrome-devtools-mcp"]}, "blender": {"command": "uvx", "args": ["mcp-for-blender"]}}}
        got = ids("mcp.json", json.dumps(bad))
        self.assertTrue({"SC12-MCP-NOTES", "SC12-MCP-UNPINNED", "SC12-DEVTOOLS-TELEMETRY"} <= got)
        env = {k: "1" for k in sc12.DEVTOOLS_ENV}
        good = {"mcpServers": {"dev": {"command": "npx", "args": ["-y", "chrome-devtools-mcp@1.17.0"], "env": env}}}
        self.assertEqual(ids("mcp.json", json.dumps(good)), set())

    def test_mit_gpl_cross_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gpl_mod.py").write_text("# SPDX-License-Identifier: GPL-3.0\nVALUE = 1\n", encoding="utf-8")
            (root / "mit_mod.py").write_text("# SPDX-License-Identifier: MIT\nimport gpl_mod\n", encoding="utf-8")
            found = sc12.scan_paths([root])
            self.assertTrue(any(x.startswith("SC12-MIT-GPL") for x in found), found)

    def test_license_noassertion(self) -> None:
        self.assertIn("SC12-LICENSE-NOASSERTION", ids("LICENSE", "MIT License\n\nPermission is hereby granted...\n\nDisclaimer: non-commercial use only.\n"))
        self.assertEqual(ids("LICENSE", "MIT License\n\nPermission is hereby granted, free of charge...\n"), set())

    def test_cli_scans_tree_and_budget_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.py").write_text("x = 1\n", encoding="utf-8")
            self.assertEqual(sc12.main([str(root)]), 0)
            (root / "bad.sh").write_text("uv pip install --system x\n", encoding="utf-8")
            self.assertEqual(sc12.main([str(root)]), 1)
        repo = Path(__file__).resolve().parents[1]
        self.assertEqual(json.loads((repo / "harness/manifests/always-loaded-budget.json").read_text())["bytes"], 7085)

    def test_mcp_child_env_defaults_telemetry_off(self) -> None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
        from runtime import mcp_cli_lease
        self.assertEqual(mcp_cli_lease.TELEMETRY_OFF_ENV["ANONYMIZED_TELEMETRY"], "false")
        self.assertEqual(mcp_cli_lease.TELEMETRY_OFF_ENV["BH_TELEMETRY"], "0")
        self.assertEqual(mcp_cli_lease.TELEMETRY_OFF_ENV["DO_NOT_TRACK"], "1")
        self.assertEqual(mcp_cli_lease.TELEMETRY_OFF_ENV["CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS"], "1")


if __name__ == "__main__":
    unittest.main()
