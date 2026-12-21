"""Lane D regression tests: host parity, backstop git hooks, env registry, and installer."""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
RUNTIME = HARNESS / "runtime"
HOOKS = HARNESS / "hooks"

def _load(name: str, path: Path):
    for extra in (str(HARNESS), str(RUNTIME), str(ROOT)):
        if extra not in sys.path:
            sys.path.insert(0, extra)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

def test_install_options_hosts_and_addons_parity() -> None:
    opts = _load("ce_lane_d_install_options", RUNTIME / "install_options.py")
    assert "openbot" in opts.HOST_IDS
    assert len(opts.HOST_IDS) >= 10
    for addon in ("job-search", "owned-channel-comms", "secure-by-design"):
        assert addon in opts.ADDON_IDS

def test_canonical_instruction_only_hosts_and_hosts_part02() -> None:
    hosts = _load("ce_lane_d_hosts", RUNTIME / "hosts.py")
    overlay = _load("ce_lane_d_overlay", RUNTIME / "worktree_overlay.py")
    just = _load("ce_lane_d_just", HOOKS / "retrieve_justification.py")
    learn = _load("ce_lane_d_learn", RUNTIME / "learning_session.py")

    assert {"grok-bot", "independent-bot", "openbot"} <= set(hosts.INSTRUCTION_ONLY_HOST_IDS)
    assert {"grok-bot", "openbot"} <= set(overlay.INSTRUCTION_ONLY_HOSTS)
    assert {"grok-bot", "independent-bot", "openbot"} <= set(just.INSTRUCTION_ONLY_HOSTS)
    assert {"grok-bot", "independent-bot", "openbot"} <= set(learn.INSTRUCTION_ONLY_HOSTS)

    assert ".grok/rules/testing.md" in hosts.TESTING_RULE_PATHS
    assert "paths:" in hosts.testing_rule_text(".grok/rules/testing.md")

    assert hosts.mempalace_mcp_arguments(None) == [".chaos-engine/tool.py", "mempalace-mcp"]
    assert hosts.mempalace_mcp_arguments(None, light=True) == [
        ".chaos-engine/tool.py",
        "mempalace-mcp",
        "--mcp",
        "light",
    ]

def test_host_adapter_schema_and_grok_conformance() -> None:
    schema = json.loads((HARNESS / "schemas" / "host-adapter.v1.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in schema["hosts"]}
    assert by_id["opencode"]["entry_point"] == "hooks/launch.py"
    for host_id in ("gemini", "copilot", "cursor", "opencode"):
        assert "UserPromptSubmit" in by_id[host_id]["hooks"]

    eval_doc = json.loads((ROOT / "evals" / "host-doc-conformance.json").read_text(encoding="utf-8"))
    grok = next(row for row in eval_doc["hook_events"] if row.get("host") == "grok")
    assert "stays false" not in grok["blocks"].lower()
    assert "true" in grok["blocks"].lower()

def test_git_hooks_identity_paths_and_backstop_behavior(tmp_path: Path) -> None:
    gh = _load("ce_lane_d_git_hooks", RUNTIME / "git_hooks.py")
    pre_commit = gh.hook_text("pre-commit")
    assert "$ROOT/.chaos-engine/runtime/commit_identity.py" in pre_commit
    assert "$ROOT/harness/runtime/commit_identity.py" in pre_commit

    push_script = gh.hook_text("pre-push", backstop=True)
    assert "obs.json" not in push_script
    assert "$ROOT/tool.py" not in push_script
    assert "pre-done --gate" in push_script

    repo = tmp_path / "repo"
    repo.mkdir()
    git = lambda *args: subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    git("init", "-q", "-b", "main")
    git("config", "user.name", "dev")
    git("config", "user.email", "dev@example.com")
    (repo / "app.txt").write_text("v1\n", encoding="utf-8")
    git("add", "app.txt")
    git("commit", "-q", "-m", "c1")
    sha1 = git("rev-parse", "HEAD").stdout.strip()
    (repo / "app.txt").write_text("v2\n", encoding="utf-8")
    git("add", "app.txt")
    git("commit", "-q", "-m", "c2")
    sha2 = git("rev-parse", "HEAD").stdout.strip()

    installed = gh.install_secret_guard(repo, RUNTIME / "secret_guard.py")
    assert installed["status"] == "installed"
    bs = gh.install_backstop(repo, ["cursor"])
    assert bs["status"] == "installed"
    hooks_dir = Path(bs["hooksPath"])

    push_env = {**os.environ, "CHAOS_ALLOW_MAIN_PUSH": "1"}
    # Fast-forward push to main is allowed by _BACKSTOP_PUSH.
    ff = subprocess.run(
        [str(hooks_dir / "pre-push"), "origin", "https://example.invalid/repo.git"],
        cwd=repo,
        env=push_env,
        input=f"refs/heads/main {sha2} refs/heads/main {sha1}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert ff.returncode == 0, ff.stdout + ff.stderr

    # Non-fast-forward force-push to main is blocked by _BACKSTOP_PUSH.
    nff = subprocess.run(
        [str(hooks_dir / "pre-push"), "origin", "https://example.invalid/repo.git"],
        cwd=repo,
        env=push_env,
        input=f"refs/heads/main {sha1} refs/heads/main {sha2}\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert nff.returncode == 1
    assert "force-push-without-approval" in (nff.stdout + nff.stderr)

    # Non-Python test-weakening markers are blocked in pre-commit backstop.
    for fname, snippet in (
        ("a.test.js", "it.skip('flaky', () => {});\n"),
        ("ATest.java", "@Disabled\nvoid t() {}\n"),
        ("a_test.go", "func TestA(t *testing.T) { t.Skip(\"x\") }\n"),
        ("a_test.rs", "#[ignore]\nfn t() {}\n"),
    ):
        (repo / fname).write_text(snippet, encoding="utf-8")
        git("add", fname)
        res = subprocess.run(
            [str(hooks_dir / "pre-commit")], cwd=repo, capture_output=True, text=True, check=False
        )
        assert res.returncode == 1, f"{fname} should be blocked"
        assert "test-weakening" in res.stdout
        git("reset", "-q", "HEAD", fname)
        (repo / fname).unlink()

def test_env_registry_addons_and_docs_drift() -> None:
    reg = json.loads((RUNTIME / "env_registry.json").read_text(encoding="utf-8"))
    for addon in ("job-search", "owned-channel-comms", "secure-by-design"):
        assert addon in reg["addon_flags"]
    drift = _load("ce_lane_d_docs_drift", ROOT / "scripts" / "ci" / "docs_drift.py")
    assert drift.gate_findings(ROOT, None) == []

def test_install_sh_quoting_nonce_cleanup_and_zero_byte_shim(tmp_path: Path) -> None:
    sh = shutil.which("sh")
    assert sh
    syntax = subprocess.run([sh, "-n", str(ROOT / "install.sh")], capture_output=True, text=True, check=False)
    assert syntax.returncode == 0, syntax.stderr

    # Forwarded flag with spaces survives without word-splitting.
    env = {k: v for k, v in os.environ.items() if k != "BASH_ENV"}
    env["CHAOS_ENGINE_ARGV_ONLY"] = "1"
    env.pop("CHAOS_ENGINE_RESOLVE_ONLY", None)
    ca_path = "/tmp/my dir/ca bundle.pem"
    res = subprocess.run(
        [sh, str(ROOT / "install.sh"), "--ca-bundle", ca_path, "--dry-run"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    forwarded = res.stdout.splitlines()[-1]
    assert f"'{ca_path}'" in forwarded

    # Zero-byte python3 shim is rejected and ce-py-nonce.* is cleaned up.
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    zero_shim = fake_bin / "python3"
    zero_shim.write_bytes(b"")
    zero_shim.chmod(0o755)
    real_py = fake_bin / "python"
    real_py.write_text("#!/bin/sh\necho CEPY\nexit 0\n", encoding="utf-8")
    real_py.chmod(0o755)
    tmp_dir = tmp_path / "tmp"
    tmp_dir.mkdir()
    probe_env = {
        **env,
        "PATH": f"{fake_bin}{os.pathsep}{env.get('PATH', '')}",
        "TMPDIR": str(tmp_dir),
        "CHAOS_ENGINE_PYTHON_PROBE_ONLY": "1",
    }
    probe_env.pop("CHAOS_ENGINE_ARGV_ONLY", None)
    probe = subprocess.run(
        [sh, str(ROOT / "install.sh")], cwd=ROOT, env=probe_env, capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.strip() == "python"
    assert not list(tmp_dir.glob("ce-py-nonce.*"))

def test_bootstrap_deduplicated_detect_install_hosts() -> None:
    part_defs = []
    for part in sorted((ROOT / "installer" / "bootstrap_parts").glob("*.py")):
        tree = ast.parse(part.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "detect_install_hosts":
                part_defs.append(part.name)
    assert part_defs == ["03.py"]

    boot_tree = ast.parse((ROOT / "installer" / "bootstrap.py").read_text(encoding="utf-8"))
    boot_defs = [
        n for n in boot_tree.body if isinstance(n, ast.FunctionDef) and n.name == "detect_install_hosts"
    ]
    assert len(boot_defs) == 1

    check = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ci" / "build_bootstrap.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check.returncode == 0, check.stderr

def test_adv_install_sh_quote_arg_no_injection(tmp_path: Path) -> None:
    import subprocess
    script = (
        "eval \"$(sed -n '/^_ce_quote_arg()/,/^}/p' install.sh)\"\n"
        "marker='" + str(tmp_path / "pwned") + "'\n"
        "bad=\"a'\\$(touch $marker)'b\"\n"
        "q=$(_ce_quote_arg \"$bad\")\n"
        "eval \"set -- $q\"\n"
        "printf '%s' \"$1\"\n"
    )
    res = subprocess.run(["sh", "-c", script], check=True, capture_output=True, text=True)
    assert not (tmp_path / "pwned").exists()
    assert res.stdout == f"a'$(touch {tmp_path / 'pwned'})'b"
