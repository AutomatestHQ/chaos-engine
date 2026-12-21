import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "harness" / "runtime"))
import stage_gates as sg  # noqa: E402

def gate(i, layer="unit", covers=("r",), **kw):
    return {"id": i, "layer": layer, "cost_s": 5, "check": {"command": "true"}, "covers": list(covers), "fix_hint": "Fix it now.", **kw}

BASE = {"schema": sg.SCHEMA, "workflow": "t", "work_type": "code", "risks": [{"id": "r", "severity": "blocker"}],
        "stages": [{"id": "a", "cost": "cheap", "gates": [gate("a1", "input")]}, {"id": "b", "cost": "medium", "gates": [gate("b1")]}],
        "final_gate": {"gates": [gate("f", "final")]}}

def codes(mut=lambda s: None):
    spec = copy.deepcopy(BASE)
    mut(spec)
    return {f.split()[0] for f in sg.validate(spec)}

def test_examples_and_baseline_pass():
    assert sg.scan(ROOT) == [] and codes() == set()

def test_rules():
    muts = {
        "SG001": lambda s: s.update(risks=[], stages=[]),
        "SG002": lambda s: s["stages"][1].update(gates=[], exempt="Medium stage may not exempt."),
        "SG003": lambda s: s.update(final_gate={"gates": [None]}),
        "SG004": lambda s: [s["stages"][0].update(gates=[gate("x", "review")]), s["stages"][1].update(gates=[gate("y", "review")]),
                            s["stages"].append({"id": "c", "cost": "expensive", "gates": [gate("z", "metric")]})],
        "SG005": lambda s: s["stages"][1]["gates"][0].update(fix_hint="   short   "),
        "SG006": lambda s: s["stages"][1]["gates"][0].update(cost_s=301),
        "SG007": lambda s: s["risks"].append({"id": "orphan", "severity": "minor"}),
        "SG008": lambda s: [s["final_gate"]["gates"][0].update(covers=[]), s["stages"][0]["gates"][0].update(layer="unit")],
        "SG009": lambda s: [s["stages"][0].update(gates=[gate("x", covers=())]), s["stages"][1].update(gates=[gate("y", covers=())]),
                            s["final_gate"]["gates"].append(gate("f2", "final"))],
        "SG010": lambda s: s["stages"][1]["gates"][0].update(covers=["ghost"]),
        "SG011": lambda s: s["risks"].append({"id": "r", "severity": "minor"}),
        "SG013": lambda s: s["stages"][1]["gates"][0].update(check={"command": "true", "manual": "bad"}),
    }
    for code, mut in muts.items():
        assert code in codes(mut), code

def test_edge_cases_and_cli(tmp_path):
    # Cheap exempt (>=20 non-whitespace chars) passes; whitespace exempt or [None] gate fails; review/final >300s allowed; bool/NaN cost_s fails.
    ok_spec = copy.deepcopy(BASE)
    ok_spec["stages"][0]["gates"] = []
    ok_spec["stages"][0]["exempt"] = "Checked in preflight script."
    ok_spec["stages"].append({"id": "c", "cost": "expensive", "gates": [gate("cb", "unit", when="before"), gate("rev", "review", cost_s=600)]})
    assert sg.validate(ok_spec) == []

    # Invalid boundaries: unhashable covers, bool/NaN cost_s, traversal workflow, unclosed quote, non-dict gate.
    for mut in (
        lambda s: s["stages"][1]["gates"][0].update(covers=[{}]),
        lambda s: s["stages"][1]["gates"][0].update(cost_s=True),
        lambda s: s["stages"][1]["gates"][0].update(cost_s=float("nan")),
        lambda s: s.update(workflow="../escape"),
        lambda s: s["stages"][1]["gates"][0].update(check={"command": "'unclosed"}),
        lambda s: s["stages"][0].update(gates=[None]),
        lambda s: s["stages"][1]["gates"][0].update(layer="final"),
        lambda s: s["final_gate"]["gates"][0].update(layer="unit"),
        lambda s: s["stages"].append({"id": "a", "cost": "cheap", "gates": [gate("a2", "input")]}),
    ):
        assert sg.validate((lambda x: (mut(x), x)[1])(copy.deepcopy(BASE)))

    # Duplicate risk cannot downgrade blocker -> minor to hide SG008/SG009.
    dup = copy.deepcopy(BASE)
    dup["risks"].append({"id": "r", "severity": "minor"})
    dup["stages"][0]["gates"][0]["layer"] = "unit"
    dup["final_gate"]["gates"][0]["covers"] = []
    assert {"SG011", "SG008"} <= {f.split()[0] for f in sg.validate(dup)}

    # Minor risk covered only at final is allowed.
    minor = copy.deepcopy(BASE)
    minor["risks"].append({"id": "m", "severity": "minor"})
    minor["final_gate"]["gates"][0]["covers"] = ["r", "m"]
    assert sg.validate(minor) == []

    # run() handles OSError & TimeoutExpired, CLI exit codes (0/1/2/3), log writing & check_stage_gates.main().
    spec = copy.deepcopy(BASE)
    for _, _, g in sg.events(spec):
        g["check"] = {"command": f"{sys.executable} -c pass"}
    spec_path = tmp_path / "ok.stage-gates.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    log_dir = tmp_path / "logs"
    assert sg.main(["validate", str(spec_path), "--coverage"]) == 0
    assert sg.main(["run", str(spec_path), "--cwd", str(tmp_path), "--log-dir", str(log_dir)]) == 0
    assert len(list(log_dir.glob("stage-gates-t-*.json"))) == 1

    fail_spec = copy.deepcopy(spec)
    fail_spec["stages"][0]["gates"][0]["check"] = {"command": "no-such-binary-820-xyz"}
    assert sg.run(fail_spec, tmp_path)["stopped"]["status"] == "fail"
    timeout_spec = copy.deepcopy(spec)
    timeout_spec["stages"][0]["gates"][0]["check"] = {"command": f"{sys.executable} -c pass"}
    import unittest.mock as mock

    with mock.patch.object(sg.subprocess, "run", side_effect=sg.subprocess.TimeoutExpired(["x"], 30)):
        assert sg.run(timeout_spec, tmp_path)["stopped"]["status"] == "fail"

    (tmp_path / "broken.stage-gates.json").write_text("{bad json", encoding="utf-8")
    assert sg.main(["scan", str(tmp_path)]) == 1
    from scripts.ci import check_stage_gates

    assert check_stage_gates.main([str(ROOT)]) == 0

def test_coverage_map():
    spec = copy.deepcopy(BASE)
    spec["final_gate"]["gates"][0]["covers"] = []
    cov = sg.coverage(spec)
    assert "| r | blocker | input, unit | a, b | a | no |" in cov
    assert "Shift-left ratio: 1/1 (100%)" in cov

def test_run_stops_early_and_pauses_on_manual(tmp_path):
    spec = copy.deepcopy(BASE)
    for _, _, g in sg.events(spec):
        g["check"] = {"command": f"{sys.executable} -c pass"}
    assert sg.run(spec, tmp_path)["ok"]
    spec["stages"][1]["gates"][0]["check"] = {"command": f"{sys.executable} -c 'raise SystemExit(1)'"}
    stop = sg.run(spec, tmp_path)["stopped"]
    assert (stop["stage"], stop["skipped"], stop["fix_hint"]) == ("b", ["f"], "Fix it now.")
    spec["stages"][1]["gates"][0]["check"] = {"manual": {"how": "look", "evidence": "grab"}}
    assert sg.run(spec, tmp_path)["stopped"]["status"] == "manual" and sg.run(spec, tmp_path, {"b1"})["ok"]

def test_scan_flags_bad_file(tmp_path):
    (tmp_path / "x.stage-gates.json").write_text(json.dumps({**BASE, "final_gate": {}}), encoding="utf-8")
    assert sg.main(["scan", str(tmp_path)]) == 1

def test_audit_qa_tree_tool_dispatch_and_pre_done_review(tmp_path, capsys):
    # Multi-layer stage passes without flags; missing-mechanical and single-layer stages are flagged.
    skills = tmp_path / "skills"
    (skills / "presenter-matting").mkdir(parents=True)
    (skills / "presenter-matting" / "qa.yaml").write_text(
        "\n".join([
            "schema: video-producer/skill-qa/v1",
            "skill: presenter-matting",
            "status: active",
            "# comment with UTF-8",
            "items:",
            '  - id: "mat-01"',
            "    kind: mechanical",
            "    layer: static",
            "    stage: matte",
            "    thresholds: {alpha_iou: 0.9}",
            "    when_any: [edge, halo]",
            "  - id: mat-02",
            "    kind: judgment",
            "    layer: review",
            "    stage: matte",
            "  - id: comp-01",
            "    kind: judgment",
            "    stage: composite",
        ]) + "\n",
        encoding="utf-8",
    )
    (skills / "broken-skill").mkdir(parents=True)
    (skills / "broken-skill" / "qa.yml").write_text("items:\n\tbad: true\n", encoding="utf-8")

    rep, text = sg.audit_qa_tree(tmp_path)
    assert len(rep["files"]) == 2
    assert len(rep["errors"]) == 1
    by_stage = {r["stage"]: r for r in rep["stages"]}
    assert by_stage["matte"]["flags"] == []
    assert by_stage["matte"]["mechanical_count"] == 1
    assert set(by_stage["matte"]["layers"]) == {"static", "review"}
    assert set(by_stage["composite"]["flags"]) == {"no-mechanical-item", "one-layer"}
    assert "| presenter-matting | matte | static, review | 1/2 | ok |" in text

    # Tabs/errors make audit return 1 even without --strict; valid tree with gaps fails only under --strict.
    assert sg.main(["audit", str(tmp_path), "--json"]) == 1
    capsys.readouterr()
    (skills / "broken-skill" / "qa.yml").unlink()
    assert sg.main(["audit", str(tmp_path)]) == 0
    assert sg.main(["audit", str(tmp_path), "--strict"]) == 1
    capsys.readouterr()

    # Empty qa.yaml flags both conditions cleanly.
    (skills / "empty-skill").mkdir(parents=True)
    (skills / "empty-skill" / "qa.yaml").write_text("skill: empty-skill\nitems: []\n", encoding="utf-8")
    assert any(g["skill"] == "empty-skill" and g["flags"] == ["no-mechanical-item", "one-layer"] for g in sg.audit_qa_tree(tmp_path)[0]["gaps"])

    # tool.py dispatches `stage-gates` subcommand cleanly.
    sys.path.insert(0, str(ROOT / "harness"))
    import tool as harness_tool  # noqa: E402

    assert harness_tool.SCRIPT_TOOLS["stage-gates"] == "stage_gates.py"
    spec_file = tmp_path / "t.stage-gates.json"
    spec_file.write_text(json.dumps(BASE), encoding="utf-8")
    assert harness_tool.script_tool(ROOT / "harness", "stage-gates", ["validate", str(spec_file)]) == 0
    assert harness_tool.script_tool(ROOT / "harness", "stage-gates", ["audit", str(tmp_path), "--strict"]) == 1
    capsys.readouterr()

    # pre_done_review refuses claim_done when workflow has no valid *.stage-gates.json or gate run failed, and passes when valid.
    import pre_done_review as pdr  # noqa: E402

    base_obs = {"proof_required": False, "claim_done": True, "done_gate": "pass", "project_root": str(tmp_path)}
    assert any("no valid *.stage-gates.json" in p for p in pdr.mechanical_problems({**base_obs, "workflow": "missing-wf"}))
    assert any("did not pass" in p for p in pdr.mechanical_problems({**base_obs, "workflow": "t", "stage_gates_result": "fail"}))
    assert pdr.mechanical_problems({**base_obs, "workflow": "t", "stage_gates_result": "pass"}) == []
    bad_spec = tmp_path / "bad.stage-gates.json"
    bad_spec.write_text("{bad", encoding="utf-8")
    assert any("unreadable JSON" in p for p in pdr.mechanical_problems({**base_obs, "stage_gates_spec": str(bad_spec), "stage_gates_result": "pass"}))

    # Tight bypass & edge-case coverage (#820 follow-up review fixes).
    assert any("cannot bypass" in p for p in pdr.mechanical_problems({**base_obs, "stage_gates": False, "workflow": "t", "stage_gates_result": "pass"}))
    assert any("did not pass" in p for p in pdr.mechanical_problems({**base_obs, "workflow": "t"}))
    assert any("did not pass" in p for p in pdr.mechanical_problems({**base_obs, "workflow": "t", "stage_gates_result": None}))
    assert any("non-empty" in p for p in pdr.mechanical_problems({**base_obs, "workflow": ""}))
    assert any("non-empty" in p for p in pdr.mechanical_problems({**base_obs, "stage_gates_spec": 123}))
    outside = tmp_path.parent / "outside.stage-gates.json"
    outside.write_text(json.dumps(BASE), encoding="utf-8")
    try:
        assert any("escapes" in p for p in pdr.mechanical_problems({**base_obs, "stage_gates_spec": "../outside.stage-gates.json", "stage_gates_result": "pass"}))
    finally:
        outside.unlink(missing_ok=True)

    # audit errors on missing root, non-list items; parses BOM, apostrophes, block scalars with blank lines/#.
    assert sg.main(["audit", str(tmp_path / "nonexistent-820")]) == 1
    bad_items = tmp_path / "skills" / "bad-items"
    bad_items.mkdir(parents=True)
    (bad_items / "qa.yaml").write_text("skill: bad-items\nitems: not-a-list\n", encoding="utf-8")
    assert sg.main(["audit", str(tmp_path)]) == 1
    (bad_items / "qa.yaml").unlink()
    prose = sg._parse_yaml_lite("\ufeffskill: demo\nitems:\n  - id: p1\n    kind: mechanical\n    layer: unit\n    stage: lint\n    note: don't warn # cmt\n    quoted: 'it''s # ok'\n    flow: ['it''s, a']\n    check: |\n      \techo \"unclosed\n\n      line two # kept\n")
    assert prose["skill"] == "demo" and prose["items"][0]["note"] == "don't warn"
    assert prose["items"][0]["quoted"] == "it's # ok" and prose["items"][0]["flow"] == ["it's, a"]
    assert '\techo "unclosed\n\nline two # kept' in prose["items"][0]["check"]
    assert any("project_root must be a valid path" in p for p in pdr.mechanical_problems({**base_obs, "project_root": 123, "workflow": "t", "stage_gates_result": "pass"}))
    assert any("non-empty path" in p or "unreadable spec" in p for p in pdr.mechanical_problems({**base_obs, "stage_gates_spec": "bad\x00.stage-gates.json", "stage_gates_result": "pass"}))
    assert any("escapes" in p for p in pdr.mechanical_problems({**base_obs, "project_root": str(tmp_path / "missing-root"), "stage_gates_spec": str(spec_file), "stage_gates_result": "pass"}))
    assert any("conflicting" in p for p in pdr.mechanical_problems({**base_obs, "workflow": "t", "stage_gates": "other", "stage_gates_result": "pass"}))
    import pytest as _pt
    with _pt.raises(ValueError):
        sg._parse_yaml_lite("items: [1}\n")

