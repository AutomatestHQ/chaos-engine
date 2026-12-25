"""Deterministic unittest suite for voicestudio_runtime_governor ([VST-CE-E1])."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

MOD_PATH = (
    Path(__file__).resolve().parents[1]
    / "harness"
    / "skills"
    / "local-runtimes"
    / "scripts"
    / "voicestudio_runtime_governor.py"
)
_SPEC = importlib.util.spec_from_file_location("voicestudio_runtime_governor", MOD_PATH)
assert _SPEC and _SPEC.loader
vrg = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = vrg
_SPEC.loader.exec_module(vrg)


class VoiceStudioRuntimeGovernorTests(unittest.TestCase):
    def test_skills_lock_manifest_enforces_40hex_sha256_and_no_implicit_merge(self) -> None:
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as ext:
            root = Path(td)
            sdir = root / "fastapi-python"
            sdir.mkdir()
            sfile = sdir / "SKILL.md"
            payload = b"---\nname: fastapi-python\ndescription: test\n---\n"
            sfile.write_bytes(payload)
            h = hashlib.sha256(payload).hexdigest()
            os.symlink(Path(ext), root / "linked_dir")

            good = {
                "version": 1,
                "skills": {
                    "fastapi-python": {
                        "source": "mindrally/skills",
                        "sourceType": "github",
                        "commitSha": "e77feae0123456789abcdef0123456789abcdef0",
                        "skillPath": "fastapi-python/SKILL.md",
                        "computedHash": h,
                    }
                },
            }
            self.assertTrue(vrg.verify_skills_lock_manifest(good, root)["ok"])

            bad = {
                "version": True,
                "skills": {
                    "nl_pin": {
                        "source": "x/y",
                        "commitSha": "a" * 40 + "\n",
                        "skillPath": "fastapi-python/SKILL.md",
                        "computedHash": h,
                    },
                    "nl_hash": {
                        "source": "x/y",
                        "commitSha": "a" * 40,
                        "skillPath": "fastapi-python/SKILL.md",
                        "computedHash": "b" * 64 + "\n",
                    },
                    "maintainer": {
                        "source": "debpalash/VoiceStudio",
                        "skillPath": "../escape/SKILL.md",
                        "computedHash": h,
                    },
                    "fake_name": {
                        "source": "x/y",
                        "commitSha": "e77feae0123456789abcdef0123456789abcdef0",
                        "skillPath": "a/MY_SKILL.md",
                        "computedHash": h,
                    },
                    "linked": {
                        "source": "x/y",
                        "commitSha": "e77feae0123456789abcdef0123456789abcdef0",
                        "skillPath": "linked_dir/SKILL.md",
                        "computedHash": h,
                    },
                    "rogue": {
                        "source": "x/y",
                        "commitSha": "not-a-40-hex",
                        "skillPath": "fastapi-python/SKILL.md",
                        "computedHash": h,
                        "implicitAuthorizations": {"push": True},
                    },
                },
            }
            res_bad = vrg.verify_skills_lock_manifest(bad, root)
            self.assertFalse(res_bad["ok"])
            self.assertIn("UNSUPPORTED_SKILLS_LOCK_VERSION", res_bad["errors"])
            self.assertIn("MISSING_40HEX_COMMIT_PIN:nl_pin", res_bad["errors"])
            self.assertIn("INVALID_SHA256_HASH:nl_hash", res_bad["errors"])
            self.assertIn("UNSAFE_SKILL_PATH:maintainer", res_bad["errors"])
            self.assertIn("UNSAFE_SKILL_PATH:fake_name", res_bad["errors"])
            self.assertIn("SYMLINK_SKILL_FORBIDDEN:linked", res_bad["errors"])
            self.assertIn("MISSING_40HEX_COMMIT_PIN:rogue", res_bad["errors"])
            self.assertIn("IMPLICIT_MAINTAINER_MUTATION_FORBIDDEN:rogue", res_bad["errors"])
            self.assertNotIn("rogue", res_bad["verified_skills"])

    def test_gguf_vulkan_quant_arbitration_bf16_apu_and_shared_4740_clamp(self) -> None:
        rdna2 = vrg.arbitrate_gguf_speech_quant(
            probe_tier="vulkaninfo_full", dedicated_vram_mib=16384, bf16_shader_native=False
        )
        self.assertEqual(rdna2.quant, "Q8_0")
        self.assertIn("EMULATED_BF16_AVOIDED_USING_Q8_0", rdna2.reasons)

        bf16_ok = vrg.arbitrate_gguf_speech_quant(
            probe_tier="vulkaninfo_full", dedicated_vram_mib=16384, bf16_shader_native=True
        )
        self.assertEqual(bf16_ok.quant, "BF16")

        shared = vrg.arbitrate_gguf_speech_quant(
            probe_tier="vulkaninfo_full", host_ram_mib=32768, is_integrated_apu=True,
            bf16_shader_native=True, resident_llm_active=True,
        )
        self.assertEqual(shared.effective_vram_mib, 4740)
        self.assertEqual(shared.quant, "Q8_0")
        self.assertGreater(shared.generate_timeout_s, 300)

        cpu_pin = vrg.arbitrate_gguf_speech_quant(
            probe_tier="vulkaninfo_full", dedicated_vram_mib=16384,
            explicit_device="cpu", installed_quants=("Q8_0",),
        )
        self.assertEqual((cpu_pin.backend, cpu_pin.quant), ("cpu", "Q4_K_M"))
        self.assertIn("MISSING_EXPLICIT_QUANT:Q4_K_M", cpu_pin.reasons)

        os_pin = vrg.arbitrate_gguf_speech_quant(probe_tier="os_only", explicit_quant="BF16", installed_quants=())
        self.assertTrue(os_pin.strict_pin)
        self.assertEqual(os_pin.quant, "BF16")
        self.assertIn("NO_INSTALLED_QUANTS", os_pin.reasons)

    def test_native_runtime_bundle_placeholder_and_checksum_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td)
            (bdir / "omnivoice-tts-linux").write_bytes(b"ELF_BINARY")
            (bdir / "placeholder.so").write_bytes(b"")
            good_hash = hashlib.sha256(b"ELF_BINARY").hexdigest()
            r1 = vrg.verify_native_runtime_bundle(bdir, {"omnivoice-tts-linux": good_hash})
            self.assertTrue(r1["ok"])
            r2 = vrg.verify_native_runtime_bundle(
                bdir,
                {
                    "omnivoice-tts-linux": good_hash,
                    "placeholder.so": hashlib.sha256(b"").hexdigest(),
                    "bad_type.so": 123,  # type: ignore[dict-item]
                },
            )
            self.assertFalse(r2["ok"])
            self.assertIn("ZERO_BYTE_PLACEHOLDER_BINARY:placeholder.so", r2["errors"])
            self.assertIn("BINARY_SHA256_MISMATCH:bad_type.so", r2["errors"])
            env = vrg.build_isolated_hf_test_env(bdir)
            self.assertEqual(env["HF_HUB_OFFLINE"], "1")
            self.assertEqual(env["HF_HOME"], env["HF_HUB_CACHE"])

    def test_mcp_voice_gateway_security_ipv6_and_cli(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            real_dir = ws / "real"
            real_sub = real_dir / "sub"
            real_sub.mkdir(parents=True)
            os.symlink(real_dir, ws / "sym_dir")
            media = ws / "voice_io"
            media.mkdir()
            safe = vrg.audit_voice_mcp_config(
                endpoint_url="http://[::1]:3900/mcp/",
                client_id="chaos-engine",
                output_mode="files",
                base_path=media,
                workspace_root=ws,
            )
            self.assertTrue(safe["ok"], safe)

            sym_bypass = vrg.audit_voice_mcp_config(
                endpoint_url="http://127.0.0.1:3900/mcp/",
                client_id="chaos-engine",
                output_mode="files",
                base_path=ws / "sym_dir" / "sub",
                workspace_root=ws,
            )
            self.assertFalse(sym_bypass["ok"])
            self.assertIn("MCP_BASE_PATH_SYMLINK_FORBIDDEN", sym_bypass["errors"])

            empty_ui = vrg.audit_voice_mcp_config(
                endpoint_url="http://@127.0.0.1:3900/mcp/",
                client_id="chaos-engine\n",
                output_mode="files",
                base_path=media,
                workspace_root=ws,
                resident_tts_server_cors="https://ok.example, *",
            )
            self.assertFalse(empty_ui["ok"])
            self.assertIn("MCP_ENDPOINT_USERINFO_FORBIDDEN", empty_ui["errors"])
            self.assertIn("INVALID_AGENT_VOICE_CLIENT_ID", empty_ui["errors"])
            self.assertIn("WILDCARD_CORS_VOICE_CLONE_EXPOSURE_FORBIDDEN", empty_ui["errors"])

            spoof = vrg.audit_voice_mcp_config(
                endpoint_url="http://127.0.0.1@evil.example:3900/mcp/",
                client_id="chaos-engine",
                output_mode="files",
                base_path=media,
                workspace_root=ws,
                lan_pin_enabled=True,
                transport_scheme="ws",
            )
            self.assertFalse(spoof["ok"])
            self.assertIn("MCP_ENDPOINT_USERINFO_FORBIDDEN", spoof["errors"])
            self.assertIn("NON_LOOPBACK_MCP_REQUIRES_MTLS_OR_BEARER", spoof["errors"])
            self.assertIn("CLEARTEXT_LAN_PIN_FORBIDDEN", spoof["errors"])

            bad_port = vrg.audit_voice_mcp_config(
                endpoint_url="http://127.0.0.1:notaport/mcp/",
                client_id="chaos-engine",
                output_mode="files",
                base_path=media,
                workspace_root=ws,
            )
            self.assertFalse(bad_port["ok"])
            self.assertIn("INVALID_MCP_ENDPOINT_URL", bad_port["errors"])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = vrg.main(["--quant-json", json.dumps({"probe_tier": "os_only", "installed_quants": "Q8_0"})])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
