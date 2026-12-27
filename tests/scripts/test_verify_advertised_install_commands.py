"""Unit tests for scripts/ci/verify_advertised_install_commands.py."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

MOD_PATH = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "verify_advertised_install_commands.py"


def _load_mod():
    spec = importlib.util.spec_from_file_location("verify_advertised_install_commands", MOD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class VerifyAdvertisedInstallCommandsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_mod()

    def test_extracts_curl_irm_and_scriptblock_urls(self) -> None:
        sample = (
            "curl -fsSL https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install | sh\n"
            'irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex\n'
            "& ([scriptblock]::Create((irm https://docs.automatest.org/install))) -Scope project\n"
        )
        self.assertEqual(
            self.mod.extract_advertised_install_urls(sample),
            [
                "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install",
                "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1",
                "https://docs.automatest.org/install",
            ],
        )

    def test_rejects_octet_stream_html_and_sha_drift(self) -> None:
        self.assertFalse(self.mod.validate_script_payload("https://docs.automatest.org/install", "#!/bin/sh\necho ok\n", content_type="application/octet-stream")["ok"])
        self.assertFalse(self.mod.validate_script_payload("https://docs.automatest.org/install.ps1", "<!DOCTYPE html><html>404</html>", content_type="text/html")["ok"])
        drift = self.mod.validate_script_payload(
            "https://docs.automatest.org/install.sh", "#!/bin/sh\necho old\n",
            content_type="application/x-sh", expected_sha256="0" * 64,
        )
        self.assertFalse(drift["ok"])
        self.assertTrue(any("sha256 drift" in p for p in drift["problems"]))

    def test_accepts_clean_polyglot_sh_and_ps1_payloads(self) -> None:
        body_sh = "#!/usr/bin/env sh\nset -eu\n"
        ok_sh = self.mod.validate_script_payload(
            "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh", body_sh,
            content_type="text/plain; charset=utf-8", expected_sha256=hashlib.sha256(body_sh.encode("utf-8")).hexdigest(),
        )
        self.assertTrue(ok_sh["ok"], ok_sh)
        ok_poly = self.mod.validate_script_payload(
            "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install",
            "#!/bin/sh\nset -eu\n",
            content_type="text/plain; charset=utf-8",
        )
        self.assertTrue(ok_poly["ok"], ok_poly)
        ok_ps = self.mod.validate_script_payload(
            "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1",
            "$ErrorActionPreference = 'Stop'\nWrite-Host 'Chaos Engine'\n",
            content_type="text/plain; charset=utf-8",
        )
        self.assertTrue(ok_ps["ok"], ok_ps)

    def test_flags_unverified_portal_url_until_live_verified(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            md = Path(td) / "README.md"
            md.write_text("curl -fsSL https://docs.automatest.org/install | sh\n", encoding="utf-8")
            self.assertFalse(self.mod.scan_files_for_unverified_urls([md])["ok"])
            self.assertTrue(self.mod.scan_files_for_unverified_urls([md], verified_portal_urls={"https://docs.automatest.org/install"})["ok"])

    def test_probe_rejects_non_https(self) -> None:
        res = self.mod.probe_live_url("http://docs.automatest.org/install")
        self.assertFalse(res["ok"])
        self.assertIn("non-HTTPS", res["problems"][0])


if __name__ == "__main__":
    unittest.main()
