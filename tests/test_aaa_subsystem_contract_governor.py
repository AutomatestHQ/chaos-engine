# SPDX-License-Identifier: MIT
"""Tests for aaa_subsystem_contract_governor."""
import base64, struct, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "addons" / "design-skills" / "scripts"))
import aaa_subsystem_contract_governor as g


class TestAaaGovernor(unittest.TestCase):
 def test_provenance(self) -> None:
  ok = g.audit_aaa_stack_provenance([{"repo": "Auburn/FastNoise2", "spdx": "MIT"}, {"repo": "guillaumeblanc/ozz-animation", "spdx": "NOASSERTION", "license_proof": "MIT"}, {"repo": "x/bsl", "spdx": "BSL-1.0"}, {"repo": "RodZill4/material-maker", "spdx": "MIT core"}, {"repo": "x/m", "spdx": "CC-BY-4.0", "notes": "license_mask=0"}])
  self.assertTrue(ok["ok"])
  self.assertEqual(ok["warnings"], ["noassertion_with_proof:guillaumeblanc/ozz-animation"])
  bad = g.audit_aaa_stack_provenance([{"repo": "ahujasid/mcp-for-blender", "spdx": "GPL-3.0"}, {"repo": "ConfettiFX/The-Forge", "spdx": "Apache-2.0", "console_sdk": True, "hook": "PRE_BUILD.bat"}])
  self.assertFalse(bad["ok"])
  self.assertGreaterEqual(len(bad["violations"]), 3)
  for e in (
   {"repo": "x/y", "spdx": None}, {"repo": "x/y", "spdx": "LGPL-3.0"}, {"repo": "x/y", "spdx": "G\u200bPL-3.0"},
   {"repo": "x/y", "spdx": "CC\u2011BY\u2011SA\u20114.0"}, {"repo": "x/y", "spdx": "CC BY-SA 4.0"}, {"repo": "x/y", "spdx": "CC\u00a0BY\u00a0SA\u00a04.0"},
   {"repo": "x/y", "spdx": "CC_BY_SA_4.0"}, {"repo": "x/y", "spdx": "CC\u2015BY\u2015SA\u20154.0"}, {"repo": "x/y", "spdx": "CC-BY-NC-SA-4.0"},
   {"repo": "x/y", "spdx": "\uff27\uff30\uff2c-3.0"}, {"repo": "x/y", "spdx": "\uff2e\uff2f\uff21\uff33\uff33\uff25\uff32\uff34\uff29\uff2f\uff2e"},
   {"repo": "x/y", "spdx": "GPLv3plus"}, {"repo": "x/y", "spdx": "Elastic License 2.0"}, {"repo": "x/y", "spdx": "All Rights Reserved"},
   {"repo": "x/y", "spdx": "UNKNOWN"}, {"repo": "x/y", "spdx": "MIT AND NOASSERTION"}, {"repo": "x/y", "spdx": "FSL-1.1-ALv2"}, {"repo": "x/y", "spdx": "MPL-2.0"},
   {"repo": "x/y", "spdx": "NOASSERTION", "license_proof": "G\u200bPL-3.0"}, {"repo": "x/y", "spdx": "NOASSERTION", "license_proof": "\uff2e\uff2f\uff21\uff33\uff33\uff25\uff32\uff34\uff29\uff2f\uff2e"},
   {"repo": "x/y", "spdx": "NOASSERTION", "license_proof": "N/A"}, {"repo": "x/y", "spdx": "MIT", "eager_agent_dump": True},
   {"repo": "https://github.com/ahujasid/mcp-for-blender.git/", "spdx": "MIT"}, {"repo": "ahujasid\\mcp-for-blender", "spdx": "MIT"},
   {"repo": "git@github.com:ahujasid/mcp-for-blender.git", "spdx": "MIT"}, {"repo": "ssh://git@github.com:ahujasid/mcp-for-blender.git", "spdx": "MIT"},
   {"repo": "https://github.com/ahujasid/mcp-for-blender/tree/main", "spdx": "MIT"}, {"repo": "ahujasid/mcp%2Dfor%2Dblender", "spdx": "MIT"},
   {"repo": "\uff41hujasid/mcp\u2011for\u2011blender", "spdx": "MIT"}, {"repo": "x/reloadserver", "spdx": "MIT"}, {"repo": "x/y", "spdx": "MIT", "hooks": ["PRE_BUILD.bat"]},
   {"repo": "RodZill4/material-maker", "spdx": "MIT", "notes": "license_mask=1"}, {"repo": "x/m", "spdx": "MIT", "notes": '"license_mask": "1"'},
   {"repo": "x/m", "spdx": "MIT", "notes": "license_mask=0x1"}, {"repo": "x/m", "spdx": "MIT", "notes": "license_mask=3"},
   {"repo": "f/b", "spdx": "MIT", "notes": "127.0.0.1:9876"}, {"repo": "f/b", "spdx": "MIT", "notes": "localhost : 9876"},
   {"repo": "f/b", "spdx": "MIT", "notes": "[::1]:9876"}, {"repo": "f/b", "spdx": "MIT", "notes": "0.0.0.0:9876"},
  ):
   self.assertFalse(g.audit_aaa_stack_provenance([e])["ok"], repr(e))

 def test_capsule(self) -> None:
  class BadStr(str):
   def __lt__(self, other: object) -> bool:
    raise RuntimeError("boom")
  for s in ([], ["  "], ["a,b"], ["a", "b", "c", "d"]):
   with self.assertRaises(ValueError):
    g.compile_header_contract_capsule(s, {}, "vk", {})
  for args in ((["p"], {1: "a"}, "vk", {}), (["p"], {BadStr("a"): "1"}, "vk", {}), (["p"], {" ": "1"}, "vk", {}), (["p"], {"a": "1", " a ": "2"}, "vk", {}), (["p"], {}, "vk\u2028BP2:x", {}), (["p"], {"a;b": "1"}, "vk", {"p99": 4.0}), (["p"], {}, "vk", {"p99": float("nan")}), (["p"], {}, "vk", {"p99": 10**400})):
   with self.assertRaises(ValueError):
    g.compile_header_contract_capsule(*args)
  c1 = g.compile_header_contract_capsule(["phys", "nav"], {"b": "2", " a ": "1"}, "dx12", {"p99": -0.00001})
  c2 = g.compile_header_contract_capsule(["nav", "phys"], {"a": "1", "b": "2"}, "dx12", {"p99": 0.0})
  self.assertEqual(c1["sha256"], c2["sha256"])
  self.assertEqual(c1["l1_delta_bytes"], 0)

 def test_srt_vfs_noise(self) -> None:
  self.assertTrue(g.verify_srt_and_vfs_contract([{"name": "f", "frequency": "PER_FRAME"}], [{"role": "runtime", "path": "/a.glb"}, {"role": "runtime", "path": "https://cdn.example/foo..bar/a.glb"}])["ok"])
  self.assertFalse(g.verify_srt_and_vfs_contract(None, [])["ok"])
  self.assertFalse(g.verify_srt_and_vfs_contract([{"name": "b", "frequency": "BAD"}], [{"role": "runtime", "path": "http://x/Art.zip"}])["ok"])
  for p in ("tools/cook.exe", "tools./a.exe", "tools?v=1", "tools\u200b/a", "tools\u00a0/a", "%20tools/a", "%2e%2e/s.bin", "a/%252e%252e/t", "%2525252e%2525252e/s", "%25252500/a", "C:a/b", "C:\\Windows\\a.exe", "//srv/a.glb", "%20http://x/a", "%20", "ftp://x/a", "file:///etc/passwd", "data:text/html,x", "javascript:alert(1)", "git+http://x/a", ""):
   self.assertFalse(g.verify_srt_and_vfs_contract([], [{"role": "runtime", "path": p}])["ok"], repr(p))
  self.assertFalse(g.verify_srt_and_vfs_contract([], [{"role": "build", "path": "%20http://x/a"}])["ok"])
  self.assertFalse(g.verify_srt_and_vfs_contract([], [{"role": "runtime\u200b", "path": "tools/a"}])["ok"])
  good = base64.b64encode(bytes([4, 2, 0xFF, 0]) + struct.pack("<f", 0.5)).decode("ascii")
  self.assertTrue(g.validate_fastnoise2_encoded_tree(good, 16)["ok"])
  bad = base64.b64encode(bytes([4, 2, 1, 0]) + struct.pack("<f", float("nan"))).decode("ascii")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(bad, 8)["error"], "non_finite_float")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(good, 2)["error"], "simd_lane_x_count_lt_4")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(good, True)["error"], "simd_lane_x_count_lt_4")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(good, 10**400)["error"], "simd_lane_x_count_oob")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(base64.b64encode(bytes([0, 0, 0xFF, 0])).decode("ascii"))["error"], "max_nodes_exceeded")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(base64.b64encode(bytes([1, 2, 0xFF, 0])).decode("ascii"))["error"], "max_depth_exceeded")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(base64.b64encode(bytes([2, 1, 2, 0])).decode("ascii"))["error"], "ref_node_oob")
  self.assertEqual(g.validate_fastnoise2_encoded_tree(base64.b64encode(bytes([4, 2, 0xFF, 0, 1])).decode("ascii"))["error"], "truncated_header")
  self.assertEqual(g.validate_fastnoise2_encoded_tree("AQH/AR==")["error"], "invalid_base64")
  self.assertEqual(g.validate_fastnoise2_encoded_tree("bad!b64")["error"], "invalid_base64")
  self.assertEqual(g.validate_fastnoise2_encoded_tree("A" * 4097)["error"], "size_out_of_bounds")


if __name__ == "__main__":
 unittest.main()
