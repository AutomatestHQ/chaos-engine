#!/usr/bin/env python3
"""Unit tests for Universal Release Contract, chaos-release, and OP13 ADB pre-flight (#1547)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RC_PATH = ROOT / "scripts" / "release" / "release_contract.py"
CR_PATH = ROOT / "scripts" / "release" / "chaos_release.py"
ADB_PATH = ROOT / "scripts" / "release" / "adb_sideload_preflight.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cp(rc: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=out, stderr=err)


def test_preflight_rejects_jre_only_and_shallow_clone(tmp_path: Path) -> None:
    rc = _load("release_contract_t1", RC_PATH)
    jre = tmp_path / "jre"
    (jre / "bin").mkdir(parents=True)
    (jre / "bin" / "java").write_text("#!/bin/sh\n", encoding="utf-8")

    def fake_runner(cmd: list[str], **_kw):
        if "--is-shallow-repository" in cmd:
            return _cp(0, "true\n")
        if "rev-parse" in cmd:
            return _cp(0, "a" * 40 + "\n")
        if "show" in cmd:
            return _cp(0, "20270101\n")
        return _cp(0, "1\n")

    res = rc.run_preflight(
        tmp_path,
        java_home=jre,
        signing_store_path=tmp_path / "missing.p12",
        runner=fake_runner,
        which=lambda tool: None if tool == "apksigner" else f"/usr/bin/{tool}",
    )
    assert res["ok"] is False
    joined = "\n".join(res["errors"])
    assert "javac" in joined
    assert "apksigner" in joined
    assert "signing store" in joined
    assert "shallow" in joined


def test_preflight_and_build_verify_publish_upgrade_happy_and_fail_paths(tmp_path: Path) -> None:
    rc = _load("release_contract_t2", RC_PATH)
    jdk = tmp_path / "jdk"
    (jdk / "bin").mkdir(parents=True)
    (jdk / "bin" / "java").write_text("", encoding="utf-8")
    (jdk / "bin" / "javac").write_text("", encoding="utf-8")
    store = tmp_path / "owner.p12"
    store.write_bytes(b"p12-bytes")

    def git_runner(cmd: list[str], **_kw):
        if "--is-shallow-repository" in cmd:
            return _cp(0, "false\n")
        if "rev-parse" in cmd:
            return _cp(0, "b" * 40 + "\n")
        if "show" in cmd:
            return _cp(0, "1798761600\n")  # 2027-01-01T00:00:00Z
        if "rev-list" in cmd:
            return _cp(0, "2\n")
        return _cp(0, "")

    pre = rc.run_preflight(
        tmp_path,
        major=4,
        java_home=jdk,
        signing_store_path=store,
        runner=git_runner,
        which=lambda t: f"/usr/bin/{t}",
    )
    assert pre["ok"] is True
    assert pre["calver"] == "4.20270101.1"
    assert pre["versionCode"] == 400365001

    rel = tmp_path / "release"
    rel.mkdir()
    apk = rel / "chaos-app-v4.20270101.1.apk"
    apk.write_bytes(b"PK\x03\x04dummy-apk")
    cert_hex = "ab" * 32

    def build_runner(cmd: list[str], **_kw):
        if cmd[0] == "apksigner":
            assert "--min-sdk-version" in cmd and "24" in cmd
            return _cp(
                0,
                "Verifies\n"
                "Verified using v1 scheme (JAR signing): false\n"
                "Verified using v2 scheme (APK Signature Scheme v2): true\n"
                "Verified using v3 scheme (APK Signature Scheme v3): true\n"
                "Verified using v4 scheme (APK Signature Scheme v4): false\n"
                f"Signer #1 certificate SHA-256 digest: {cert_hex}\n",
            )
        if cmd[0] == "git":
            return _cp(0, "b" * 40 + "\n")
        return _cp(0, "package: name='org.automatest.app'\n")

    bld = rc.run_build_sealed(tmp_path, release_dir=rel, app_name="chaos-app", calver="4.20270101.1", runner=build_runner)
    assert bld["ok"] is True
    assert bld["certSha256"] == cert_hex

    ver_ok = rc.run_verify(rel, expected_cert_sha256=cert_hex, runner=build_runner)
    assert ver_ok["ok"] is True

    ver_bad_pin = rc.run_verify(rel, expected_cert_sha256="cd" * 32, runner=build_runner)
    assert ver_bad_pin["ok"] is False

    (rel / "extra.idsig").write_bytes(b"idsig")
    ver_idsig = rc.run_verify(rel, expected_cert_sha256=cert_hex, runner=build_runner)
    assert ver_idsig["ok"] is False
    assert any(".idsig" in e for e in ver_idsig["errors"])
    (rel / "extra.idsig").unlink()

    # Path traversal & unlisted artifact rejected in run_verify
    unlisted = rel / "rogue.zip"
    unlisted.write_bytes(b"zip")
    ver_unlisted = rc.run_verify(rel, expected_cert_sha256=cert_hex, runner=build_runner)
    assert ver_unlisted["ok"] is False and any("unlisted" in e for e in ver_unlisted["errors"])
    unlisted.unlink()
    orig_sums = (rel / "SHA256SUMS.txt").read_text(encoding="utf-8")
    (rel / "SHA256SUMS.txt").write_text(f"{'0'*64}  ../outside.apk\n", encoding="utf-8")
    ver_trav = rc.run_verify(rel, expected_cert_sha256=cert_hex, runner=build_runner)
    assert ver_trav["ok"] is False and any("unsafe artifact path" in e for e in ver_trav["errors"])
    (rel / "SHA256SUMS.txt").write_text(orig_sums, encoding="utf-8")

    # Reject invalid remote_root, previous_calver traversal, and unsafe prior_files
    assert rc.run_publish_drive(rel, remote_root="-flag:bad")["ok"] is False
    assert rc.run_publish_drive(rel, remote_root=":local:/tmp")["ok"] is False
    assert rc.run_publish_drive(rel, remote_root="gdrive:app", previous_calver="../../evil")["ok"] is False
    assert rc.run_publish_drive(rel, remote_root="gdrive:app", previous_calver="vvvv1.20261231.0")["ok"] is False
    assert rc.run_publish_drive(rel, remote_root="gdrive:app", previous_calver="1.20261231.0", prior_files=[".."])["ok"] is False
    assert rc.run_publish_drive(rel, remote_root="gdrive:app", previous_calver="1.20261231.0", prior_files=["../../a.apk"])["ok"] is False

    # expected_cert_sha256 with zero APKs must fail closed
    zip_only = tmp_path / "zip_only"
    zip_only.mkdir()
    zf = zip_only / "daemon.zip"
    zf.write_bytes(b"zip")
    (zip_only / "SHA256SUMS.txt").write_text(f"{rc._sha256_file(zf)}  daemon.zip\n", encoding="utf-8")
    (zip_only / "RELEASE_META.json").write_text(json.dumps({"calver": "1.20270101.0"}), encoding="utf-8")
    assert rc.run_verify(zip_only, expected_cert_sha256=cert_hex)["ok"] is False

    # publish-drive must NEVER archive if rclone check --one-way fails
    calls: list[list[str]] = []

    def rclone_fail_check(cmd: list[str], **_kw):
        calls.append(cmd)
        if cmd[1] == "check":
            return _cp(1, "", "1 differences found")
        return _cp(0, "")

    pub_fail = rc.run_publish_drive(
        rel,
        remote_root="gdrive:chaos-app",
        previous_calver="4.20261231.0",
        prior_files=["chaos-app-v4.20261231.0.apk"],
        runner=rclone_fail_check,
    )
    assert pub_fail["ok"] is False
    assert not any(c[1] == "moveto" for c in calls)

    calls.clear()

    def rclone_ok(cmd: list[str], **_kw):
        calls.append(cmd)
        if cmd[1] == "check":
            return _cp(0, "", "2027/01/01 NOTICE: 0 differences found\n")
        return _cp(0, "")

    pub_ok = rc.run_publish_drive(
        rel,
        remote_root="gdrive:chaos-app",
        previous_calver="4.20261231.0",
        prior_files=["chaos-app-v4.20261231.0.apk"],
        runner=rclone_ok,
    )
    assert pub_ok["ok"] is True
    assert pub_ok["archived"] == ["gdrive:chaos-app/archived-superseded/v4.20261231.0/chaos-app-v4.20261231.0.apk"]

    # upgrade-local verifies systemd enable + Linger=yes + /health
    upg = rc.run_upgrade_local(
        service_name="chaos-daemon.service",
        health_url="http://127.0.0.1:8080/health",
        user_name="tester",
        runner=lambda cmd, **_kw: _cp(0, "yes\n") if cmd[0] == "loginctl" else _cp(0, ""),
        http_get=lambda _u: 200,
    )
    assert upg["ok"] is True
    upg_ssrf = rc.run_upgrade_local(health_url="file:///etc/passwd")
    assert upg_ssrf["ok"] is False and any("loopback" in e for e in upg_ssrf["errors"])


def test_chaos_release_orchestrator_and_markdown(tmp_path: Path) -> None:
    cr = _load("chaos_release_t1", CR_PATH)
    repo_a = tmp_path / "chaos-control"
    (repo_a / "scripts" / "release").mkdir(parents=True)
    (repo_a / "scripts" / "release" / "release_contract.py").write_text("# stub\n", encoding="utf-8")

    seen_stages: list[str] = []
    seen_cmds: list[list[str]] = []

    def fake_runner(cmd: list[str], **_kw):
        seen_cmds.append(cmd)
        stage = cmd[3]
        seen_stages.append(stage)
        payload = {"ok": True, "stage": stage, "calver": "1.20270101.0"}
        return _cp(0, json.dumps(payload) + "\n")

    report = cr.orchestrate_release(
        [
            {
                "app": "chaos-control",
                "repo": str(repo_a),
                "previousCalver": "1.20261231.0",
                "priorFiles": ["old.apk"],
            }
        ],
        runner=fake_runner,
    )
    assert report["ok"] is True
    assert seen_stages == list(cr.STAGES)
    pub_cmd = next(c for c in seen_cmds if c[3] == "publish-drive")
    assert "--previous-calver" in pub_cmd and "--prior-file" in pub_cmd
    md = cr.render_markdown_summary(report)
    assert "`chaos-control`" in md and "**PASS**" in md

    # Non-JSON and string "false" stdout must fail closed
    rep_bad = cr.orchestrate_release(
        [{"app": "chaos-control", "repo": str(repo_a)}],
        stages=("preflight",),
        runner=lambda _c, **_k: _cp(0, "not-json\n"),
    )
    assert rep_bad["ok"] is False
    rep_str = cr.orchestrate_release(
        [{"app": "chaos-control", "repo": str(repo_a)}],
        stages=("preflight",),
        runner=lambda _c, **_k: _cp(0, '{"ok": "false"}\n'),
    )
    assert rep_str["ok"] is False


def test_adb_sideload_preflight_blocks_cleanly_without_bypass(tmp_path: Path) -> None:
    adb = _load("adb_preflight_t1", ADB_PATH)
    apk = tmp_path / "app.apk"
    apk.write_bytes(b"apk")

    # dumpsys window failure must fail closed
    r_win_fail = adb.inspect_device_readiness(
        runner=lambda cmd, **_kw: _cp(0, "mWakefulness=Awake\n") if "power" in cmd else _cp(1, "", "error: device offline"),
    )
    assert r_win_fail["ok"] is False and "dumpsys window failed" in r_win_fail["status"]

    # dumpsys timeout must fail closed cleanly
    def _raise_to(cmd, **_kw):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=15)

    r_pow_to = adb.inspect_device_readiness(runner=_raise_to)
    assert r_pow_to["ok"] is False and "blocking: unverifiable" in r_pow_to["status"]

    # Screen asleep -> blocking: unverifiable
    r_asleep = adb.sideload_apk_bounded(
        apk,
        runner=lambda cmd, **_kw: _cp(0, "mWakefulness=Asleep\n") if "power" in cmd else _cp(0, ""),
    )
    assert r_asleep["ok"] is False
    assert "blocking: unverifiable" in r_asleep["status"]

    # ColorOS InstallGuideActivity visible -> blocking: unverifiable
    r_dialog = adb.sideload_apk_bounded(
        apk,
        runner=lambda cmd, **_kw: _cp(0, "mWakefulness=Awake\n")
        if "power" in cmd
        else _cp(0, f"mCurrentFocus=Window{{{adb.INSTALL_GUIDE_ACTIVITY}}}\n"),
    )
    assert r_dialog["ok"] is False
    assert "InstallGuideActivity" in r_dialog["status"]

    # Bounded 45s timeout on adb install -r -> blocking: unverifiable; never invokes input tap or settings put
    invoked: list[list[str]] = []

    def timeout_runner(cmd: list[str], **kw):
        invoked.append(cmd)
        if "install" in cmd:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw.get("timeout", 45))
        if "power" in cmd:
            return _cp(0, "mWakefulness=Awake\n")
        return _cp(0, "mCurrentFocus=Launcher\n")

    r_to = adb.sideload_apk_bounded(apk, timeout_seconds=120, runner=timeout_runner)
    assert r_to["ok"] is False
    assert r_to["timeoutSeconds"] == 45
    assert "blocking: unverifiable" in r_to["status"]
    assert not any("verifier_verify_adb_installs" in " ".join(c) or "input" in c for c in invoked)
