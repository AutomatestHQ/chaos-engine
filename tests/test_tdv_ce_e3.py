#!/usr/bin/env python3
"""Regression tests for TDV-CE-E3 (#1526): chaosbrain_heal, plan_model & TDV-CE-07 installer parity."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "harness" / "runtime"
if str(RUNTIME) not in sys.path:
    sys.path.insert(0, str(RUNTIME))

import chaosbrain_heal  # noqa: E402
import plan_model  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_arm_states_decisions_and_legacy_ops(tmp_path: Path) -> None:
    wiki = tmp_path / ".chaos-engine-user" / "wiki"
    (wiki / "product").mkdir(parents=True)
    (wiki / "business").mkdir(parents=True)
    (wiki / "decisions").mkdir(parents=True)
    (wiki / "operations").mkdir(parents=True)
    (wiki / "product" / "l0-product-map.md").write_text("# product\n", encoding="utf-8")
    (wiki / "business" / "l0-domain-landscape.md").write_text("# business\n", encoding="utf-8")

    st = chaosbrain_heal._arm_states(tmp_path, wiki)
    assert st["decisions"] is True
    assert st["legacy_operations"] is True

    wiki2 = tmp_path / "empty-wiki"
    wiki2.mkdir()
    st2 = chaosbrain_heal._arm_states(tmp_path, wiki2)
    assert st2["decisions"] is False
    assert st2["legacy_operations"] is False


def test_actionable_progress_excludes_dropped() -> None:
    plan = {
        "steps": [
            {"id": "s1", "title": "A", "status": "done"},
            {"id": "s2", "title": "B", "status": "skipped"},
            {"id": "s3", "title": "C", "status": "dropped"},
            {"id": "s4", "title": "D", "status": "pending"},
        ]
    }
    assert plan_model.actionable_progress(plan) == (1, 2, 2)

    plan_cancel = {
        "steps": [
            {"id": "s1", "title": "A", "status": "done"},
            {"id": "s2", "title": "B", "status": "CANCELLED"},
            {"id": "s3", "title": "C", "status": "canceled"},
            {"id": "s4", "title": "D", "status": "in_progress"},
        ]
    }
    assert plan_model.actionable_progress(plan_cancel) == (1, 2, 2)


def test_tdv_ce_07_grok_user_hosts_and_doctor_and_step_counter(tmp_path: Path) -> None:
    # Bug A: --scope user --hosts grok forwards args.hosts to user_layer.install_user_layer
    install_mod = _load("ce_install_tdv07", ROOT / "installer" / "install.py")
    if str(ROOT / "harness") not in sys.path:
        sys.path.insert(0, str(ROOT / "harness"))
    import runtime.user_layer as real_ul
    captured: dict[str, object] = {}

    def _fake_install_user_layer(**kwargs):
        captured.update(kwargs)
        return {"files": [], "hosts": kwargs.get("hosts")}

    (tmp_path / "home").mkdir()
    proj = tmp_path / "proj"
    proj.mkdir()
    args = types.SimpleNamespace(
        project=proj,
        hosts=["grok"],
        user_hosts=None,
        user_hooks=None,
        no_user_hooks=False,
        identity_policy=None,
        dry_run=True,
        overwrite_edits=False,
        command="install",
        commit="a" * 40,
        source=ROOT,
    )
    with mock.patch.object(real_ul, "user_home", return_value=tmp_path / "home"), mock.patch.object(
        real_ul, "check_payload_source_commit", lambda *_a, **_k: None
    ), mock.patch.object(real_ul, "install_user_layer", side_effect=_fake_install_user_layer):
        install_mod._install_user_scope(args, _pinned=(ROOT, "a" * 40))
    assert captured["hosts"] == ["grok"]

    # Bug B: detected_plugin_status populates grok when .grok/hooks/lifecycle.json exists
    hosts_mod = _load("ce_hosts_tdv07", RUNTIME / "hosts.py")
    (proj / ".grok" / "hooks").mkdir(parents=True)
    (proj / ".grok" / "hooks" / "lifecycle.json").write_text(
        json.dumps({"hooks": {"PreToolUse": []}}), encoding="utf-8"
    )
    with mock.patch.object(hosts_mod, "activation_contract", return_value=(proj, "ce", "ce@ce", "1.0")), mock.patch.object(
        hosts_mod, "activation_plugins", return_value={}
    ):
        status = hosts_mod.detected_plugin_status(proj, which=lambda _c: None)
    assert status["grok"]["status"] == "healthy"
    assert status["grok"]["plugins"]["chaos-engine"] == "healthy"

    # Bug C: InstallReporter finishes cleanly on [N/N] even when planned steps were skipped
    boot = _load("ce_boot_tdv07", ROOT / "installer" / "bootstrap.py")
    buf = io.StringIO()
    rep = boot.InstallReporter(stream=buf, environ={"CHAOS_ENGINE_NO_COLOR": "1"})
    rep._planned_total = 15
    steps = [f"Step {i}" for i in range(1, 15)]
    for idx, name in enumerate(steps):
        rem = tuple(steps[idx + 1 :])
        rep.start(name, remaining=rem)
        rep.complete(name, remaining=rem)
    rep.close()
    last_line = [ln for ln in buf.getvalue().splitlines() if "DONE" in ln][-1]
    assert "[14/14]" in last_line
    assert "[14/15]" not in last_line

    # Rollback completion must preserve original _planned_total for failure reporting
    rep2 = boot.InstallReporter(stream=io.StringIO(), environ={"CHAOS_ENGINE_NO_COLOR": "1"})
    rep2._planned_total = 11
    rep2.start("Install core", remaining=("Verify", "Clean up"))
    rep2.fail("boom")
    rep2.start("Roll back", remaining=())
    rep2.complete("Roll back", remaining=())
    rep2.close()
    assert rep2._planned_total == 11
