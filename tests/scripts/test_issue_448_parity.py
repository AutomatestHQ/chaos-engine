"""#448: host-adapter manifest, parity proofs, git backstop, and bot turn gates."""

from __future__ import annotations

import importlib.util
import json
import math
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import harness_root, hooks_root, installer_root, runtime_root, tool_entry  # noqa: E402
MANIFEST_PATH = harness_root(ROOT) / "schemas" / "host-adapter.v1.json"
PARITY_PATH = ROOT / "scripts" / "ci" / "agent_harness_parity.json"
CI_PATH = ROOT / ".github" / "workflows" / "ci.yml"
CONTRACT_PATH = ROOT / ".github" / "workflows" / "installer-contract.yml"

HOSTS = {"claude", "codex", "grok", "gemini", "copilot", "cursor", "opencode", "antigravity", "grok-bot", "openbot", }
CAPABILITIES = {
    "entry_point_autoload",
    "session_start_identity",
    "user_prompt_architect_intake",
    "pre_tool_use_guard",
    "post_tool_use_firewall",
    "stop_verification_gate",
    "exit2_or_compensating_backstop",
    "skill_discovery",
    "plugin_or_adapter_packaging",
    "mcp_projection_no_github_mcp",
    "architect_skill",
    "doctor_self_heal",
}
BACKSTOP_HOSTS = {"copilot", "cursor", "opencode", "antigravity"}
MANIFEST_FIELDS = ("entry_point", "hooks", "skill_projection", "plugin_packaging", "mcp")


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_tool(*arguments: str, cwd: Path | None = None, env: dict[str, str] | None = None):
    return subprocess.run([sys.executable, str(tool_entry(ROOT)), *arguments], cwd=str(cwd or ROOT), env=env, capture_output=True, text=True, check=False, )


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def proof_path(proof: str) -> str:
    parts = proof.split(":", 2)
    return parts[1].strip() if parts[0] == "control" else proof


def layout_file(rel: str) -> Path:
    """Resolve install_parts via installer_root; skills/references/runtime/hooks via layout roots."""
    rel = rel.lstrip("./")
    if rel.startswith(("install_parts/", "bootstrap_parts/")):
        path = installer_root(ROOT) / rel
        if path.exists():
            return path
    if rel.startswith(("skills/", "references/")):
        path = harness_root(ROOT) / rel
        if path.exists():
            return path
    if rel.startswith("runtime/"):
        path = runtime_root(ROOT) / rel[len("runtime/") :]
        if path.exists():
            return path
    if rel.startswith("hooks/"):
        path = hooks_root(ROOT) / rel[len("hooks/") :]
        if path.exists():
            return path
    return ROOT / rel


def test_manifest_lists_every_host_with_real_fields() -> None:
    manifest = read_json(MANIFEST_PATH)
    hosts = manifest["hosts"]
    assert {item["id"] for item in hosts} == HOSTS
    for item in hosts:
        for field in MANIFEST_FIELDS:
            assert item.get(field) is not None, (item["id"], field)
        assert isinstance(item["hooks"], list)
        if item["id"] not in {"grok-bot", "openbot"}:
            assert item["hooks"], item["id"]
        assert layout_file(item["entry_point"]).is_file(), item["id"]
        assert layout_file(item["skill_projection"]).is_file(), item["id"]
        assert layout_file(item["plugin_packaging"]).is_file(), item["id"]
        assert layout_file(item["mcp"]["path"]).is_file(), item["id"]
        assert item["mcp"]["github_mcp"] is False, item["id"]
        assert "github" not in " ".join(item["mcp"]["servers"]).casefold(), item["id"]
        assert set(item["hooks"]) <= {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", }
    assert set(manifest["backstop_hosts"]) == BACKSTOP_HOSTS


def test_every_capability_has_a_real_proof_for_every_host() -> None:
    parity = read_json(PARITY_PATH)
    assert set(parity["hosts"]) == HOSTS
    rows = {row["id"]: row for row in parity["capabilities"]}
    assert CAPABILITIES <= set(rows)
    assert "technical_presentations_skill" in rows
    for capability in CAPABILITIES:
        for host in HOSTS:
            proofs = rows[capability].get(host)
            assert proofs, (capability, host)
            for proof in proofs:
                assert proof.strip(), (capability, host)
                rel = proof_path(proof)
                path = layout_file(rel)
                assert path.exists(), (capability, host, proof)
                if proof.startswith("control:"):
                    assert len(proof.split(":", 1)[1].strip()) > len(proof_path(proof))
    assert rows["architect_skill"]["claude"] == ["skills/architect/SKILL.md"]
    assert rows["technical_presentations_skill"]["claude"] == ["skills/technical-presentations/SKILL.md"]


def test_git_backstop_text_and_doctor_report(tmp_path: Path) -> None:
    git_hooks = load_module(runtime_root(ROOT) / "git_hooks.py", "ce_git_hooks_448")
    for name in ("pre-commit", "pre-push"):
        plain = git_hooks.hook_text(name)
        backstop = git_hooks.hook_text(name, backstop=True)
        assert "BLOCKED:" in backstop
        assert '"decision": "deny"' in backstop
        assert "BLOCKED:" not in plain
    commit = git_hooks.hook_text("pre-commit", backstop=True)
    push = git_hooks.hook_text("pre-push", backstop=True)
    assert "test-weakening" in commit
    assert "pre-done --gate" in push
    assert "force-push" in push
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "core.hooksPath", "chaos-engine-hooks"], check=True, )
    hooks = tmp_path / "chaos-engine-hooks"
    hooks.mkdir()
    (hooks / "secret_guard.py").write_bytes((runtime_root(ROOT) / "secret_guard.py").read_bytes())
    installed = git_hooks.install_backstop(tmp_path, ["copilot", "cursor", "opencode", "antigravity"])
    assert installed["status"] == "installed"
    assert git_hooks.doctor_line(tmp_path) == "git-hooks: active"


def test_entry_bot_paste_is_stable_and_bounded() -> None:
    first = run_tool("entry", "--bot-paste")
    second = run_tool("entry", "--bot-paste")
    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout
    assert first.stdout.strip()
    assert math.ceil(len(first.stdout.encode("utf-8")) / 4) <= 1500


def test_verify_turn_prints_one_stable_body(tmp_path: Path) -> None:
    fixture = tmp_path / "turn.json"
    fixture.write_text(json.dumps({"entry": True, "retrieve": True, "gates": ["pre-done", "ethics-check"]}), encoding="utf-8", )
    first = run_tool("verify-turn", "--fixture", str(fixture))
    second = run_tool("verify-turn", "--fixture", str(fixture))
    assert first.returncode == 0, first.stderr
    assert first.stdout == second.stdout
    assert first.stdout.strip()
    assert "verify-turn: PASS" in first.stdout


def test_verify_turn_fails_a_missing_gate(tmp_path: Path) -> None:
    fixture = tmp_path / "turn.json"
    fixture.write_text(json.dumps({"entry": True, "retrieve": True, "gates": ["pre-done"]}), encoding="utf-8", )
    result = run_tool("verify-turn", "--fixture", str(fixture))
    assert result.returncode == 1
    assert "verify-turn: FAIL" in result.stdout


def test_shipped_checks_still_have_their_source_proofs() -> None:
    manifest = read_json(MANIFEST_PATH)
    by_id = {item["id"]: item for item in manifest["hosts"]}
    assert "inline" in by_id["claude"]["entry_point_args"]
    assert "--instructions-placement" in manifest["claude_instructions_flag"]
    for relative, phrases in {
        "install_parts/04.py": ("activationProof", "Detected client marketplace/plugin activation"),
        "install_parts/03.py": ("_locked=True",),
        "runtime/hosts_parts/06.py": ("/hooks-trust",),
        "runtime/hosts_parts/02.py": ("copilot_instruction_block", ".github/copilot-instructions.md", ".opencode/plugins/chaos-engine/index.js", ),
        "runtime/worktree_overlay.py": ("primary hook is a symlink",),
        "runtime/hosts_parts/05.py": ('"UserPromptSubmit"',),
        "runtime/dependencies_parts/00.py": ("-ExecutionPolicy", "ByPass"),
        "runtime/prerequisites.py": ("-ExecutionPolicy", "Bypass", "utf-8"),
        "runtime/dependencies_parts/02.py": ("utf-8",),
        "hooks/kernel_parts/01.py": ("fcntl", "msvcrt"),
        "scripts/ci/env_doctor.py": ("xcode-select", "-p"),
    }.items():
        text = layout_file(relative).read_text(encoding="utf-8")
        for phrase in phrases:
            assert phrase in text, (relative, phrase)
    for relative in ("hooks/launch.js", "hooks/launch.py"):
        text = layout_file(relative).read_text(encoding="utf-8")
        assert text.encode("utf-8").decode("utf-8") == text
        assert "SessionStart" in text or "PostToolUse" in text
    assert "hooks/launch.js" in (installer_root(ROOT) / "install_parts" / "04.py").read_text(encoding="utf-8")


def test_posix_stale_lock_timeout_is_pure() -> None:
    git_hooks = load_module(runtime_root(ROOT) / "git_hooks.py", "ce_git_hooks_lock_448")
    assert git_hooks.lock_is_stale(31, limit=30)
    assert not git_hooks.lock_is_stale(29, limit=30)
    assert not git_hooks.lock_is_stale(31, limit=None)


def test_line_endings_rule_is_not_a_new_untracked_file() -> None:
    attributes = ROOT / ".gitattributes"
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", ".gitattributes"], capture_output=True, text=True, check=False, )
    if tracked.returncode == 0:
        text = attributes.read_text(encoding="utf-8")
        for suffix in ("sh", "py", "md"):
            assert f"*.{suffix} text eol=lf" in text
    else:
        assert not attributes.exists()


def test_noisy_tool_output_uses_existing_store_and_returns_a_handle(tmp_path: Path, capsys) -> None:
    store = load_module(runtime_root(ROOT) / "tool_output_store.py", "ce_tool_output_store_448")
    for name in ("pytest.log", "mvn.log", "npm.log", "gh-run-view.log"):
        body = "".join(f"line {index}: failure detail with a long tail\n" for index in range(300))
        preview = store.replacement_preview(body, name=name, project=tmp_path)
        assert len(preview.splitlines()) <= 80, name
        assert len(preview.encode("utf-8")) <= 4096, name
        match = re.search(r"\[tool-output id=(\d+)\]", preview)
        assert match, name
        capsys.readouterr()
        assert store.main(["output-resume", match.group(1), "--project", str(tmp_path)]) == 0
        assert capsys.readouterr().out == body
        connection = sqlite3.connect(store.db_path(tmp_path))
        try:
            assert connection.execute("SELECT COUNT(*) FROM outputs").fetchone()[0] == 1
        finally:
            connection.close()
        (store.db_path(tmp_path)).unlink()


def test_cross_os_core_job_and_windows_timing_gate() -> None:
    text = CI_PATH.read_text(encoding="utf-8")
    assert "name: Offline structure and syntax checks" in text
    assert "core-cross-os" in text
    for system in ("ubuntu-latest", "windows-latest"):
        assert system in text
    assert ("macos-latest" in text) or ("macos-15-intel" in text)
    assert "hooks/kernel.py" in text
    assert re.search(r"median.*80|80.*median", text, re.IGNORECASE)
    assert "20" in text


def test_installer_contract_adds_spaces_unicode_and_piped_stdout_cells() -> None:
    text = CONTRACT_PATH.read_text(encoding="utf-8")
    assert "spaces-unicode" in text
    assert "piped-non-tty" in text
    assert "--path-case" in text
    assert "--stdout" in text
    cell = (ROOT / "scripts" / "ci" / "installer_contract_cell.py").read_text(encoding="utf-8")
    assert '"spaces-unicode"' in cell
    assert '"piped-non-tty"' in cell
