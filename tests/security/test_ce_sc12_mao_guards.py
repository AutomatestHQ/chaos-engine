"""CE-SC12 eval/exec, subprocess, and unauth MCP guards (#1185)."""
from __future__ import annotations
import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "security"))
import ce_sc12_supply_chain_lint as sc12

def ids(rel, text):
    return {f.split(":", 1)[0] for f in sc12.scan_text(rel, text)}

class MaoGuardTests(unittest.TestCase):
    def test_eval_exec_and_unauth_mcp(self):
        self.assertIn("SC12-EVAL-EXEC", ids("tot.py", "eval(model_output)\n"))
        self.assertIn("SC12-EVAL-EXEC", ids("tot.py", "exec(llm_text)\n"))
        self.assertNotIn("SC12-EVAL-EXEC", ids("ok.py", "eval('1+1')\n"))
        self.assertIn("SC12-UNAUTH-MCP", ids("mcp.py", "BURR_MCP_ENABLED=true\napp.mount('/mcp')\n"))
        self.assertIn("SC12-SUBPROCESS", ids("run.py", "subprocess.Popen(user_cmd)\n"))
