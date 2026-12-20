"""Issue 605: project uninstall preview matches the removal plan."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import importlib.util

from runtime.installer_ux.preview import (STALE_UNINSTALL_PLAN, project_uninstall_plan, refuse_stale_plan, release_uninstalled_blobs, render_uninstall_preview, )

def _blob(body: bytes) -> tuple[str, dict[str, str]]:
    digest = hashlib.sha256(body).hexdigest()
    return digest, {"sha256": digest, "blob": f".chaos-engine-state/backups/{digest}"}

def _write_blob(project: Path, body: bytes) -> dict[str, str]:
    digest, ref = _blob(body)
    path = project / ".chaos-engine-state" / "backups" / digest
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return ref

def test_dry_run_lists_deletes_restores_and_outside_writes(tmp_path: Path) -> None:
    stale = b'{"hooks":["chaos-engine"]}\n'
    ref = _write_blob(tmp_path, stale)
    (tmp_path / ".chaos-engine").mkdir()
    (tmp_path / ".chaos-engine" / "tool.py").write_text("x", encoding="utf-8")
    receipt = {"phase": "installed", "before": {".cursor/hooks.json": ref, "../home/.claude/settings.json": ref, }, }
    (tmp_path / ".chaos-engine-hosts.json").write_text(json.dumps(receipt), encoding="utf-8")
    plan = project_uninstall_plan(tmp_path)
    text = render_uninstall_preview(plan)
    assert ".chaos-engine" in plan["deletions"]
    assert ".chaos-engine-hosts.json" in plan["deletions"]
    assert ref["blob"] in plan["deletions"]
    flagged = [row for row in plan["restores"] if row["path"] == ".cursor/hooks.json"]
    assert flagged and flagged[0]["chaosengine_still_active"] is True
    assert "../home/.claude/settings.json" in plan["outside_writes"]
    assert "LEAVES_CHAOSENGINE_ACTIVE" in text
    assert "Writes outside the project:" in text
    assert "delete .chaos-engine" in text

def test_rebound_receipt_flags_stale_hooks_and_stale_plan_stops(tmp_path: Path) -> None:
    quiet = b"{}\n"
    live = b'{"command":"chaosengine-harness"}\n'
    quiet_ref = _write_blob(tmp_path, quiet)
    receipt = {"before": {".cursor/hooks.json": quiet_ref}}
    (tmp_path / ".chaos-engine-hosts.json").write_text(json.dumps(receipt), encoding="utf-8")
    reviewed = project_uninstall_plan(tmp_path)
    assert reviewed["restores"][0]["chaosengine_still_active"] is False
    live_ref = _write_blob(tmp_path, live)
    receipt["before"][".cursor/hooks.json"] = live_ref
    (tmp_path / ".chaos-engine-hosts.json").write_text(json.dumps(receipt), encoding="utf-8")
    rebound = project_uninstall_plan(tmp_path)
    assert rebound["restores"][0]["chaosengine_still_active"] is True
    assert rebound["fingerprint"] != reviewed["fingerprint"]
    with pytest.raises(RuntimeError, match=STALE_UNINSTALL_PLAN):
        refuse_stale_plan(tmp_path, str(reviewed["fingerprint"]))
    fresh = refuse_stale_plan(tmp_path, str(rebound["fingerprint"]))
    assert fresh["fingerprint"] == rebound["fingerprint"]

def test_shared_backup_blob_survives_when_a_receipt_is_retained(tmp_path: Path) -> None:
    body = b"shared-hook-bytes"
    ref = _write_blob(tmp_path, body)
    only = _write_blob(tmp_path, b"only-this-receipt")
    current = {"before": {".cursor/hooks.json": ref, ".claude/settings.json": only}}
    retained = {"before": {".cursor/hooks.json": ref}}
    history = tmp_path / ".chaos-engine-state" / "receipts"
    history.mkdir(parents=True, exist_ok=True)
    (history / "kept.json").write_text(json.dumps(retained), encoding="utf-8")
    raw = json.dumps(current).encode("utf-8")
    (tmp_path / ".chaos-engine-hosts.json").write_bytes(raw)
    plan = project_uninstall_plan(tmp_path)
    assert ref["blob"] in plan["retained_blobs"]
    assert ref["blob"] not in plan["deletions"]
    assert only["blob"] in plan["deletions"]
    release_uninstalled_blobs(tmp_path, raw)
    assert (tmp_path / ref["blob"]).is_file(), ("blob path under .chaos-engine-state/backups/<sha> was deleted " "though still referenced by a retained receipt")
    assert not (tmp_path / only["blob"]).is_file()
    source = Path(__file__).resolve().parents[2] / "installer" / "install_parts" / "05.py"
    text = source.read_text(encoding="utf-8")
    assert "restore_retained_blobs" in text
    assert "release_uninstalled_blobs" in text

def test_uninstall_cli_dry_run_and_stale_plan(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("ce_issue_605_install", root / "install.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / ".chaos-engine-hosts.json").write_text('{"before":{}}\n', encoding="utf-8")
    dry = module.parser().parse_args(["uninstall", "--dry-run", "--scope", "project", "--project", str(tmp_path)])
    assert dry.dry_run is True
    assert dry.scope == "project"
    planned = module._command_result(dry, [])
    assert planned["scope"] == "project"
    assert (tmp_path / ".chaos-engine-hosts.json").is_file()
    stale = module.parser().parse_args(["uninstall", "--scope", "project", "--project", str(tmp_path), "--plan-fingerprint", "0" * 64, ])
    with pytest.raises(RuntimeError, match=STALE_UNINSTALL_PLAN):
        module._command_result(stale, [])
