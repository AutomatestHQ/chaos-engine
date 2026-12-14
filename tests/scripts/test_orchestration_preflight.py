"""Unit and CLI tests for harness/scripts/orchestration_preflight.py (#860)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "harness" / "scripts" / "orchestration_preflight.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


MOD = _load("ce_orchestration_preflight_test", SCRIPT)


class OrchestrationPreflightTests(unittest.TestCase):
    def test_taint_lattice_steering_rules_and_boundaries(self) -> None:
        self.assertTrue(MOD.validate_subagent_steering("PURE_COMPUTE", "PURE_COMPUTE")["ok"])
        self.assertTrue(MOD.validate_subagent_steering("PURE_COMPUTE", "UNTRUSTED_WEB")["ok"])
        self.assertTrue(MOD.validate_subagent_steering("PRIVATE_WORKSPACE", "PRIVATE_WORKSPACE")["ok"])
        denied = MOD.validate_subagent_steering("UNTRUSTED_WEB", "PURE_COMPUTE")
        self.assertFalse(denied["ok"])
        self.assertIn("Scout", denied["remediation"])
        with self.assertRaises(ValueError):
            MOD.validate_subagent_steering("UNKNOWN", "PURE_COMPUTE")
        with self.assertRaises(ValueError):
            MOD.validate_subagent_steering(True, 0)  # type: ignore[arg-type]

        rc = MOD.main(["--check-steering-taint", "--parent-taint", "UNTRUSTED_WEB", "--worker-taint", "PURE_COMPUTE", "--json"])
        self.assertEqual(2, rc)
        rc_ok = MOD.main(["--check-steering-taint", "--parent-taint", "0", "--worker-taint", "1"])
        self.assertEqual(0, rc_ok)

    def test_workspace_headroom_circuit_breaker(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            shm_ok = root / "shm"
            shm_ok.mkdir()

            def low_disk(p):
                if Path(p) == shm_ok:
                    return SimpleNamespace(free=2048 * 1024 * 1024)
                return SimpleNamespace(free=128 * 1024 * 1024)

            low = MOD.check_workspace_headroom(root, min_free_mib=512, disk_usage_fn=low_disk, shm_dir=shm_ok)
            self.assertFalse(low["ok"])
            self.assertTrue(low["reject_binary_file_references"])
            self.assertTrue(low["scratch_dir"])

            ok = MOD.check_workspace_headroom(root, min_free_mib=512, disk_usage_fn=lambda _p: SimpleNamespace(free=1024 * 1024 * 1024))
            self.assertTrue(ok["ok"])
            self.assertFalse(ok["reject_binary_file_references"])
            self.assertEqual("", ok["scratch_dir"])

    def test_hermetic_handoff_tokens_assets_pull_and_provides(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pack = Path(td) / "pack"
            (pack / "assets").mkdir(parents=True)
            (pack / "assets" / "logo.svg").write_text("<svg viewBox='0 0 10 10'/>\n", encoding="utf-8")
            (pack / "builder.py").write_text("PROVIDES = ('assets/built.mp3',)\n", encoding="utf-8")
            (pack / "plan.json").write_text(
                json.dumps(
                    {
                        "logo": {"path": "assets/logo.svg"},
                        "audio": {"bgm": "assets/built.mp3"},
                        "pulls": [{"path": "assets/fetched.wav", "sha256": "a" * 64}],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual([], MOD.verify_hermetic_handoff(pack))

            (pack / "leak.json").write_text(json.dumps({"asset": "/working_dir/secret.mp4", "missing": "assets/absent.png"}), encoding="utf-8")
            findings = MOD.verify_hermetic_handoff(pack)
            self.assertTrue(any("/working_dir/" in f for f in findings), findings)
            self.assertTrue(any("assets/absent.png" in f for f in findings), findings)

        rc_live = MOD.main(["--verify-hermetic-handoff", str(ROOT / "docs" / "brand"), "--check-positive-manifests", str(ROOT / "docs" / "brand")])
        self.assertEqual(0, rc_live)

    def test_positive_manifests_and_structured_scan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "good.json").write_text(json.dumps({"brand": "alpha", "surface_plate": "#FFFFFF"}), encoding="utf-8")
            self.assertEqual([], MOD.check_positive_manifests(d))

            (d / "bad.yaml").write_text("forbidden_tokens:\n  - secret\n", encoding="utf-8")
            (d / "bad.json").write_text(json.dumps({"nested": {"disallowed_names": ["x"]}}), encoding="utf-8")
            findings = MOD.check_positive_manifests(d)
            self.assertEqual(2, len(findings), findings)
            hits = MOD.scan_manifest_values({"a": ["ok", "leaked_TOK"]}, ["leaked_tok"])
            self.assertEqual([{"path": "a[1]", "token": "leaked_tok", "value": "leaked_TOK"}], hits)

            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--check-positive-manifests", str(d), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(2, proc.returncode)
            self.assertFalse(json.loads(proc.stdout)["positive_manifests"]["ok"])


if __name__ == "__main__":
    unittest.main()
