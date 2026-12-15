"""Tests for #857: U1-U11 upgrade safety, manifest/report, idempotent merges, and UX."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "harness"
if str(HARNESS) not in sys.path:
    sys.path.insert(0, str(HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime import install_backup, setup_optimizer, upgrade_manifest, user_layer  # noqa: E402
import runtime.hosts as hosts  # noqa: E402


def _load_boot():
    spec = importlib.util.spec_from_file_location("ce_boot_upg_857", ROOT / "installer" / "bootstrap.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ce_boot_upg_857"] = mod
    spec.loader.exec_module(mod)
    return mod


def _iso_env(monkeypatch, tmp_path: Path) -> dict[str, Path]:
    home = tmp_path / "home"
    data = home / ".local" / "share" / "chaos-engine"
    state = home / ".local" / "state" / "chaos-engine"
    cfg = home / ".config" / "chaos-engine"
    for p in (home, data, state, cfg):
        p.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(state))
    monkeypatch.setenv("CHAOS_ENGINE_CONFIG_HOME", str(cfg))
    return {"home": home, "data": data, "state": state, "cfg": cfg}


def _seed_core(proj: Path, *, version: str = "") -> Path:
    core = proj / ".chaos-engine"
    skill = core / "skills" / "chaos-engine" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text("# ChaosEngine\n", encoding="utf-8")
    if version:
        (core / "VERSION").write_text(version + "\n", encoding="utf-8")
    return core


@pytest.mark.parametrize("prior_ver", ["0.4.20261115.5", "1.20261209.9", "1.20261211.5", ""])
def test_upgrade_fixtures_keep_edits_by_default_and_write_report(tmp_path, monkeypatch, prior_ver):
    _iso_env(monkeypatch, tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    _seed_core(proj, version=prior_ver)

    # Install v1 once so receipt exists
    r1 = hosts.install(proj, core_commit="1" * 40)
    assert r1

    # Simulate user edit to a CE-owned file recorded in install-manifest.json
    manifest_doc = upgrade_manifest.read_install_manifest(upgrade_manifest.project_manifest_path(proj))
    assert manifest_doc is not None
    owned_rel = next(
        row["path"]
        for row in manifest_doc["entries"]
        if isinstance(row, dict)
        and row.get("kind") == "owned-file"
        and str(row.get("path", "")).endswith(".md")
        and row.get("path") != ".agents/skills/README.md"
        and (proj / str(row["path"])).is_file()
    )
    owned_file = proj / owned_rel
    owned_file.write_text("# customized by developer\n", encoding="utf-8")

    # Default upgrade keeps user edit & logs upgrade-report.md
    hosts.install(proj, core_commit="2" * 40, keep_edits=True)
    assert "# customized by developer" in owned_file.read_text(encoding="utf-8")
    report = (proj / ".chaos-engine-state" / "upgrade-report.md").read_text(encoding="utf-8")
    assert "ChaosEngine Upgrade Report" in report
    assert upgrade_manifest.project_manifest_path(proj).is_file()

    # --overwrite-edits replaces user edit
    hosts.install(proj, core_commit="3" * 40, keep_edits=False)
    assert "# customized by developer" not in owned_file.read_text(encoding="utf-8")


def test_zero_write_idempotent_merges_preserve_formatting_and_fail_loudly_on_bad_json(tmp_path, monkeypatch):
    _iso_env(monkeypatch, tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    _seed_core(proj)

    # 4-space indented settings.json with custom key order & foreign handler in SessionStart group
    settings = proj / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        '{\n'
        '    "customTopKey": true,\n'
        '    "hooks": {\n'
        '        "SessionStart": [\n'
        '            {\n'
        '                "matcher": "*",\n'
        '                "hooks": [\n'
        '                    {"type": "command", "command": "echo foreign-hook"}\n'
        '                ]\n'
        '            }\n'
        '        ]\n'
        '    }\n'
        '}\n',
        encoding="utf-8",
    )

    # First install
    hosts.install(proj, core_commit="a" * 40)
    merged_once = settings.read_text(encoding="utf-8")
    assert merged_once.index('"customTopKey"') < merged_once.index('"hooks"')
    assert '    "customTopKey"' in merged_once
    assert "echo foreign-hook" in merged_once
    mtime_1 = settings.stat().st_mtime_ns

    # Second identical run does zero writes to unchanged settings.json
    hosts.install(proj, core_commit="a" * 40)
    assert settings.read_text(encoding="utf-8") == merged_once
    assert settings.stat().st_mtime_ns == mtime_1

    # Duplicate CE marker block + duplicate gitignore block healed cleanly
    dup_md = "user top\n<!-- CHAOSENGINE:START -->\nold1\n<!-- CHAOSENGINE:END -->\nmid\n<!-- CHAOSENGINE:START -->\nold2\n<!-- CHAOSENGINE:END -->\n"
    m_res = upgrade_manifest.merge_marker_block_idempotent(
        dup_md.encode("utf-8"),
        "<!-- CHAOSENGINE:START -->\nnew\n<!-- CHAOSENGINE:END -->\n",
        start_marker="<!-- CHAOSENGINE:START -->",
        end_marker="<!-- CHAOSENGINE:END -->",
    )
    assert m_res.healed_duplicates >= 1
    healed_md = m_res.content.decode("utf-8")
    assert healed_md.count("<!-- CHAOSENGINE:START -->") == 1
    assert "user top" in healed_md and "mid" in healed_md

    # Fail loudly on unparsable JSON (never clobber)
    bad_json = '{"hooks": {'
    settings.write_text(bad_json, encoding="utf-8")
    with pytest.raises((ValueError, json.JSONDecodeError)):
        upgrade_manifest.merge_json_hooks_preserving_format(
            settings, desired_by_event={"SessionStart": []}, is_ce_command=lambda _c: False
        )
    assert settings.read_text(encoding="utf-8") == bad_json


def test_retired_files_and_unselected_user_host_cleanup(tmp_path, monkeypatch):
    paths = _iso_env(monkeypatch, tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    _seed_core(proj)
    hosts.install(proj, core_commit="1" * 40)

    # Retired receipt file removal preserves user-edited one
    prev_after = {
        ".claude/agents/obsolete-857.md": b"old",
        ".claude/agents/edited-obsolete-857.md": b"old",
    }
    obsolete = proj / ".claude" / "agents" / "obsolete-857.md"
    edited_obsolete = proj / ".claude" / "agents" / "edited-obsolete-857.md"
    obsolete.parent.mkdir(parents=True, exist_ok=True)
    obsolete.write_bytes(b"old")
    edited_obsolete.write_bytes(b"user-edited")
    removed_list: list[tuple[str, bytes]] = []
    kept_list: list[str] = []
    hosts.remove_retired_receipt_files(proj, prev_after, removed_list, kept_edited=kept_list)
    assert not obsolete.exists()
    assert edited_obsolete.is_file()
    assert ".claude/agents/edited-obsolete-857.md" in kept_list

    # Unselected user host pruning
    unmodified = paths["home"] / ".cursor" / "rules" / "old.mdc"
    modified = paths["home"] / ".cursor" / "rules" / "edited.mdc"
    unmodified.parent.mkdir(parents=True)
    unmodified.write_text("ce", encoding="utf-8")
    modified.write_text("custom", encoding="utf-8")
    prev_map = {
        str(unmodified): {"path": str(unmodified), "kind": "owned-file", "sha256": upgrade_manifest.sha256_bytes(b"ce")},
        str(modified): {"path": str(modified), "kind": "owned-file", "sha256": upgrade_manifest.sha256_bytes(b"ce")},
    }
    records: list[dict[str, object]] = []
    kept_user: list[str] = []
    upgrade_manifest.prune_unselected_user_files(records, prev_map, keep_edits=True, kept_edited=kept_user)
    assert not unmodified.exists()
    assert modified.is_file()
    assert str(modified) in kept_user


def test_atomic_user_receipt_staged_probe_failure_and_deferred_finalize(tmp_path, monkeypatch):
    paths = _iso_env(monkeypatch, tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")

    # Initial user-layer install succeeds
    res1 = user_layer.install_user_layer(home=paths["home"], project=proj, source=ROOT, commit="1" * 40, hosts=("grok",), defer_cleanup=True)
    assert (paths["data"] / "user-receipt.json").is_file()
    assert upgrade_manifest.user_manifest_path(paths["data"]).is_file()
    r1_bytes = (paths["data"] / "user-receipt.json").read_bytes()

    # Probe failure during upgrade leaves live receipt, host files & current/ shims untouched
    claude_md = paths["home"] / ".claude" / "CLAUDE.md"
    if claude_md.is_file():
        claude_before = claude_md.read_bytes()
    cur_tool_before = (paths["data"] / "current" / "tool.py").read_bytes()
    with mock.patch.object(user_layer, "probe_user_hooks", side_effect=RuntimeError("probe failed")):
        with pytest.raises(RuntimeError, match="probe failed"):
            user_layer.install_user_layer(home=paths["home"], project=proj, source=ROOT, commit="2" * 40, hosts=("grok",), defer_cleanup=True)
    assert (paths["data"] / "user-receipt.json").read_bytes() == r1_bytes
    assert (paths["data"] / "current" / "tool.py").read_bytes() == cur_tool_before
    if claude_md.is_file():
        assert claude_md.read_bytes() == claude_before

    # Multi-project sharing + N-2 payload pruned on finalize (N-1 kept for rollback)
    proj2 = tmp_path / "proj2"
    proj2.mkdir()
    (proj2 / "package.json").write_text("{}\n", encoding="utf-8")
    res2 = user_layer.install_user_layer(home=paths["home"], project=proj2, source=ROOT, commit="2" * 40, hosts=("grok",), defer_cleanup=True)
    res3 = user_layer.install_user_layer(home=paths["home"], project=proj2, source=ROOT, commit="3" * 40, hosts=("grok",), defer_cleanup=True)
    assert res3.get("deferred_finalize") is True
    assert json.loads((paths["data"] / "user-receipt.json").read_text(encoding="utf-8"))["commit"] == "3" * 40
    user_layer.finalize_user_layer_upgrade(
        home=paths["home"],
        data_root=Path(res3["dataRoot"]),
        commit="3" * 40,
        previous_commit=str(res3["previousCommit"]),
    )
    assert not (paths["data"] / "payload" / ("1" * 40)).exists()
    assert (paths["data"] / "payload" / ("2" * 40)).is_dir()


def test_downgrade_refusal_dual_layer_skew_and_optimize_post_verify(tmp_path, monkeypatch):
    paths = _iso_env(monkeypatch, tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    (proj / ".chaos-engine").mkdir()
    (proj / ".chaos-engine" / "VERSION").write_text("1.20261211.5\n", encoding="utf-8")
    (proj / ".chaos-engine" / "manifest.json").write_text(json.dumps({"source": {"commit": "a" * 40}}), encoding="utf-8")

    # Version comparison across 0.4.x and 1.x
    assert upgrade_manifest.compare_versions("1.20261211.5", "0.4.20261115.5") == 1
    assert upgrade_manifest.compare_versions("1.20261209.9", "1.20261211.5") == -1

    with pytest.raises(install_backup.ProjectCheckError) as err:
        install_backup.check_project_target(proj, scope="project", requested_version="1.20261209.9", allow_downgrade=False)
    assert err.value.exit_code == 2
    assert "--allow-downgrade" in err.value.fix_next
    install_backup.check_project_target(proj, scope="project", requested_version="1.20261209.9", allow_downgrade=True)

    # Dual-layer commit skew warning in doctor
    user_layer.install_user_layer(home=paths["home"], project=proj, source=ROOT, commit="b" * 40, hosts=("grok",))
    doc = user_layer.doctor_user_scope(proj, probe_hooks=False)
    assert doc["components"]["dual-layer"]["status"] == "warn"
    assert "fixNext" in doc["components"]["dual-layer"]

    # Optimize heal gated by post_verify=True
    debris = proj / ".chaos-engine-runtime.backup"
    debris.mkdir()
    (debris / "x.txt").write_text("stale", encoding="utf-8")
    setup_optimizer.heal_upgrade_debris(proj, home=paths["home"], backup_dir=tmp_path / "opt-bak", post_verify=False)
    assert debris.exists()
    setup_optimizer.heal_upgrade_debris(proj, home=paths["home"], backup_dir=tmp_path / "opt-bak", post_verify=True)
    assert not debris.exists()
    assert (tmp_path / "opt-bak").is_dir()


def test_installer_upgrade_keeps_edits_by_default_and_legacy_synthesis(tmp_path, monkeypatch):
    import importlib.util
    import io

    _iso_env(monkeypatch, tmp_path)
    spec = importlib.util.spec_from_file_location("ce_boot_upg_857", ROOT / "installer" / "bootstrap.py")
    assert spec is not None and spec.loader is not None
    boot = importlib.util.module_from_spec(spec)
    sys.modules["ce_boot_upg_857"] = boot
    spec.loader.exec_module(boot)
    proj = tmp_path / "proj-upg"
    proj.mkdir()
    (proj / "package.json").write_text("{}\n", encoding="utf-8")
    _seed_core(proj, version="0.4.20261115.5")
    hosts.install(proj, core_commit="1" * 40)

    # Remove install-manifest.json to simulate a legacy pre-#857 install and customize a CE-owned file
    manifest_p = upgrade_manifest.project_manifest_path(proj)
    if manifest_p.is_file():
        manifest_p.unlink()
    owned_rel = next(rel for rel in hosts.managed_paths() if rel.endswith(".md") and rel not in set(hosts.MARKER_POLICY_FILES) and rel != ".agents/skills/README.md" and (proj / rel).is_file())
    (proj / owned_rel).write_text("# developer custom edit\n", encoding="utf-8")

    monkeypatch.delenv("CHAOS_ENGINE_OVERWRITE_EDITS", raising=False)
    monkeypatch.setenv("CHAOS_ENGINE_SKIP_TOOLS", "1")
    import types

    args = types.SimpleNamespace(_resolved_scope="project", allow_non_project=False, allow_downgrade=False, keep_backup=False, overwrite_edits=False, skip_pack_post_install=True, _resolved_hosts=None, _user_scope=False, _user_scope_also=False)
    with mock.patch.object(boot, "resolve_latest", return_value=("2" * 40, "main")), mock.patch.object(boot, "download_source", return_value=ROOT):
        boot.install_latest(proj, repository="ShaftHQ/chaosengine-harness", branch="main", skip_tools=True, opener=mock.Mock(), reporter=boot.InstallReporter(stream=io.StringIO()), install_args=args, check_project=True)
    assert "# developer custom edit" in (proj / owned_rel).read_text(encoding="utf-8")
    assert (proj / ".chaos-engine-state" / "upgrade-report.md").is_file()

    monkeypatch.setenv("CHAOS_ENGINE_OVERWRITE_EDITS", "1")
    args.overwrite_edits = True
    with mock.patch.object(boot, "resolve_latest", return_value=("3" * 40, "main")), mock.patch.object(boot, "download_source", return_value=ROOT):
        boot.install_latest(proj, repository="ShaftHQ/chaosengine-harness", branch="main", skip_tools=True, opener=mock.Mock(), reporter=boot.InstallReporter(stream=io.StringIO()), install_args=args, check_project=True)
    assert "# developer custom edit" not in (proj / owned_rel).read_text(encoding="utf-8")


def test_step_ux_16char_labels_substeps_and_header_dedup():
    boot = _load_boot()
    for skip_tools in (False, True):
        for with_maven in (False, True):
            ops = boot._install_operations(skip_tools, with_maven)
            assert len(ops) == len(set(ops))
            for label in [*ops, "Roll back"]:
                assert len(label) <= 16, f"label >16 chars: {label!r}"

    import io
    stream = io.StringIO()
    rep = boot.InstallReporter(stream=stream, environ={"CHAOS_ENGINE_HEADER_SHOWN": "1", "TERM": "xterm-256color"})
    rep.announce(ROOT, "ShaftHQ/chaosengine-harness", "main")
    rep.start("Plan changes", remaining=("Back up",))
    rep.note_substep("Plan changes", "+3 ~1 -0")
    assert any("STEP Plan changes: +3 ~1 -0" in line for _t, line in rep.traces)
    assert "___" not in stream.getvalue()


def test_default_scope_refuses_empty_dir_and_optimizer_no_rewrite_when_unchanged(tmp_path, monkeypatch):
    import subprocess
    paths = _iso_env(monkeypatch, tmp_path)
    empty_proj = tmp_path / "empty-dir"
    empty_proj.mkdir()
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    proc = subprocess.run([sys.executable, str(ROOT / "installer" / "install.py"), "install", "--project", str(empty_proj), "--source", str(ROOT), "--commit", head, "--scope", "project", "--hosts", "claude", "--skip-tools", "--json"], capture_output=True, text=True, check=False)
    assert proc.returncode == 2
    assert list(empty_proj.iterdir()) == []
    mcp_cfg = paths["home"] / ".cursor" / "mcp.json"
    mcp_cfg.parent.mkdir(parents=True, exist_ok=True)
    raw = '{"mcpServers": {"custom-oauth": {"url": "https://example.com", "auth": "oauth"}}}\n'
    mcp_cfg.write_text(raw, encoding="utf-8")
    bak_opt = tmp_path / "opt-nochange"
    res = setup_optimizer.convert_host_mcps_to_cli(empty_proj, home=paths["home"], scope="user", backup_dir=bak_opt)
    assert not res["converted"] and not res["backups"]
    assert mcp_cfg.read_text(encoding="utf-8") == raw


def test_logo_mark_renders_with_header_shown_and_suppresses_with_brand_shown():
    import io
    boot = _load_boot()
    for cols in (100, 48):
        stream = io.StringIO()
        with mock.patch("shutil.get_terminal_size", return_value=os.terminal_size((cols, 24))):
            rep = boot.InstallReporter(
                stream=stream,
                environ={"CHAOS_ENGINE_HEADER_SHOWN": "1", "TERM": "xterm-256color", "LANG": "C.UTF-8"},
            )
            rep._unicode = True
            rep.scope = "project"
            rep.announce(ROOT, "ShaftHQ/chaosengine-harness", "main")
            lines = rep._brand_header()
        rendered = "\n".join(lines)
        assert any(ch in rendered for ch in ("▀", "▄", "█")), f"missing logo mark at width={cols}: {rendered}"
        assert "Project" in rendered and "Source" in rendered
        assert "Scope" not in rendered

    suppressed_stream = io.StringIO()
    rep_sup = boot.InstallReporter(
        stream=suppressed_stream,
        environ={"CHAOS_ENGINE_BRAND_SHOWN": "1", "TERM": "xterm-256color", "LANG": "C.UTF-8"},
    )
    rep_sup._unicode = True
    rep_sup.announce(ROOT, "ShaftHQ/chaosengine-harness", "main")
    suppressed = "\n".join(rep_sup._brand_header())
    assert not any(ch in suppressed for ch in ("▀", "▄", "█"))
    assert "Project" in suppressed and "Source" in suppressed


def test_session_scoped_absolute_paths_cleanup_and_readonly_backup(tmp_path, monkeypatch):
    import io
    import re
    import stat

    boot = _load_boot()
    project = tmp_path / "my project"
    project.mkdir()
    user_doc = project / "README.md"
    user_doc.write_text("user content\n", encoding="utf-8")
    palace_dir = project / ".git" / "chaos-engine" / "mempalace"
    palace_dir.mkdir(parents=True)
    (palace_dir / "sqlite_exact.sqlite3").write_bytes(b"sqlite")
    stale_prev = project / ".git" / "chaos-engine" / "mempalace.previous-20261201000000"
    stale_prev.mkdir()
    (stale_prev / "old.txt").write_text("stale\n", encoding="utf-8")
    stale_core_bak = project / ".chaos-engine.backup.old"
    stale_core_bak.mkdir()
    (stale_core_bak / "old.py").write_text("old\n", encoding="utf-8")
    valid_rollback_bak = project / ".chaos-engine.backup"
    valid_rollback_bak.mkdir()
    (valid_rollback_bak / "manifest.json").write_text('{"files":{}}\n', encoding="utf-8")

    # Consecutive failures create distinct session-ID'd files and print resolved absolute paths.
    sids = []
    for idx in (1, 2):
        stderr = io.StringIO()
        stdout = io.StringIO()
        err = RuntimeError(f"boom #{idx}")
        with (
            mock.patch.object(boot, "install_latest", side_effect=err),
            mock.patch.object(boot.sys, "stdout", stdout),
            mock.patch.object(boot.sys, "stderr", stderr),
            mock.patch.object(
                boot.sys,
                "argv",
                ["bootstrap.py", "--project", str(project), "--repository", "owner/repo"],
            ),
        ):
            assert boot.main() == 1
        err_text = stderr.getvalue()
        m_prompt = re.search(r"agent-prompt-([0-9TZ]+-[0-9a-f]+)\.md", err_text)
        assert m_prompt is not None, err_text
        sid = m_prompt.group(1)
        sids.append(sid)
        state = project / ".chaos-engine-state"
        for expected_file in (
            state / f"failure-report-{sid}.txt",
            state / f"agent-prompt-{sid}.md",
            state / f"install-trace-{sid}.json",
            state / "logs" / f"install-{sid}.log",
        ):
            assert expected_file.is_file(), f"missing {expected_file}"
        assert str((state / f"failure-report-{sid}.txt").resolve()) in err_text
        assert str((state / f"agent-prompt-{sid}.md").resolve()) in err_text
        assert f"log: {(state / 'logs' / f'install-{sid}.log').resolve()}" in err_text

    assert sids[0] != sids[1]

    # Read-only backup cleanup succeeds without admin privileges.
    ro_backup = project / ".chaos-engine-state" / "install-backups" / "20261215T000000Z-bak"
    ro_backup.mkdir(parents=True)
    ro_file = ro_backup / "locked.txt"
    ro_file.write_text("readonly\n", encoding="utf-8")
    os.chmod(ro_file, stat.S_IREAD)
    assert install_backup.cleanup_install_backup(ro_backup, keep_backup=False)
    assert not ro_backup.exists()
    if os.name != "nt" and hasattr(os, "symlink"):
        broken_sym = project / ".chaos-engine-state" / "install-backups" / "broken-sym"
        broken_sym.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(project / "nonexistent-target", broken_sym)
        assert install_backup.cleanup_install_backup(broken_sym, keep_backup=False)
        assert not broken_sym.is_symlink()

    # Subsequent successful Clean up removes all failure artifacts/logs/superseded backups while preserving user files.
    another_bak = project / ".chaos-engine-state" / "install-backups" / "stale-bak"
    another_bak.mkdir(parents=True)
    (another_bak / "f.txt").write_text("x\n", encoding="utf-8")
    rep = boot.InstallReporter(stream=io.StringIO())
    boot._finish_cleanup(project, {}, None, rep, lambda _s: ())
    state = project / ".chaos-engine-state"
    for sid in sids:
        assert not (state / f"failure-report-{sid}.txt").exists()
        assert not (state / f"agent-prompt-{sid}.md").exists()
        assert not (state / f"install-trace-{sid}.json").exists()
        assert not (state / "logs" / f"install-{sid}.log").exists()
    assert not (state / "failure-report.txt").exists()
    assert not (state / "agent-prompt.md").exists()
    assert not another_bak.exists()
    assert not stale_core_bak.exists()
    assert (valid_rollback_bak / "manifest.json").is_file()
    assert not stale_prev.exists()
    assert user_doc.read_text(encoding="utf-8") == "user content\n"
    assert (palace_dir / "sqlite_exact.sqlite3").is_file()
