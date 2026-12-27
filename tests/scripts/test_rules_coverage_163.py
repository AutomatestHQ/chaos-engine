"""Every rules/*.py module is on the pre-done or done path, or retired (#163)."""
from __future__ import annotations
import os
import sys
from pathlib import Path
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import load_mod, _rt  # noqa: E402
ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import evals_experiments_root, rules_root, runtime_root  # noqa: E402
sys.path.insert(0, str(runtime_root(ROOT)))
import dod  # noqa: E402
import owner_gate  # noqa: E402
import pre_done_review  # noqa: E402
BRIDGE = rules_root(ROOT) / "pre_done_bridge.py"
CASES = (
    ("consent_stops", "chrome --remote-debugging-port=9222", "personal-profile"),
    ("ethics_check", None, "blocks-submit"),
    ("gate_proven_red", {}, "gate-not-red"),
    ("large_read_deny", None, "Read denied"),
    ("worker_budget", {}, "missing-resumable-batches"),
    ("status_board", {"owner_status_requested": True}, "missing-fresh-poll"),
    ("delegation_cycle", {"multi_agent_order": True}, "missing-shared-instruction-file"),
    ("evidence_compose", "", "redaction"),
    ("pdca_cap", {"chained_fix_after_fail": True}, "chained-fix-after-fail"),
    ("mega_pr", "ship one PR per ticket", "one-pr-per-ticket"),
    ("memory_full_dump", "x" * 90, "truncated-memory"),
    ("operation_boundary", "password=hunter2", "password-in-output"),
    ("public_facts", {"trainee_count": "484", "assert_founded_year": False}, "superseded-trainee-count-484"),
    ("remote_credential_guard", "https://user:secret@example.com/repo", "userinfo-password"),
    ("quality_gate_tests", "time.sleep(1)\n", "sleep"),
    ("self_modify", {"tool_name": "Write", "tool_input": {"file_path": ".chaos-engine/skills/chaos-engine/SKILL.md"}}, "ChaosSkills immutable"),
    ("verify_dropped", "redo the task", "missing-live-state-receipt"),
)
DESIGN = ROOT / "addons" / "design-qc" / "rules"
DESIGN_CASES = (
    ("avatar_likeness_gate", {}, "glasses-missing"),
    ("cms_block_identity", {}, "missing-current-block-text"),
    ("design_fix_loop", {"full_regen_failures": 2}, "need-localized-masked-edit-after-cap-2"),
    ("no_probe_live", {"action": "write", "path": "/etc/hostname", "live_roots": ["/etc"]}, "probe-write-on-live-path"),
    ("orchestrator_pre_publish", {"surface": "web", "live_publish": True}, "missing-orchestrator-gate-pass"),
    ("preview_at_real_width", {}, "missing-orchestrator-pass"),
    ("web_ui_gate", {}, "bidi-not-ok"),
)
def _bridge():
    module = load_mod('ce_pre_done_bridge_163', BRIDGE, register=False)
    return module
def test_every_rule_module_is_wired_or_retired(tmp_path: Path):
    names = sorted(path.stem for path in (rules_root(ROOT)).glob("*.py") if path.stem != "pre_done_bridge")
    bridge = _bridge()
    assert set(names) == set(bridge.WIRED) | set(bridge.RETIRED)
    assert not (set(bridge.WIRED) & set(bridge.RETIRED))
    for name, reason in bridge.RETIRED.items():
        assert str(reason).strip()
    pre = _rt(runtime_root(ROOT) / "pre_done_review.py")
    done = _rt(runtime_root(ROOT) / "dod.py")
    assert "apply_wired_rules" in pre
    assert "apply_wired_rules" in done
    dump = tmp_path / "dump.log"
    dump.write_bytes(b"x" * 8192)
    cases = []
    for name, payload, needle in CASES:
        if name == "large_read_deny":
            payload = {"tool_name": "read", "tool_input": {"file_path": str(dump)}}
        cases.append((name, payload, needle))
    assert {name for name, _payload, _needle in cases} == set(bridge.WIRED)
    for name, payload, needle in cases:
        result = bridge.invoke(name, payload)
        assert result["ok"] is False, name
        assert any(needle in str(hit) for hit in result["hits"]), (name, result)
    direct = bridge.load_module("mega_pr").evaluate("ship one PR per ticket")
    via = bridge.invoke("mega_pr", "ship one PR per ticket")
    assert direct["hits"] == via["hits"]
    ethics = bridge.load_module("ethics_check")
    assert ethics.blocks_submit(None) is True
def _load_design(name: str):
 path = DESIGN / f'{name}.py'; return load_mod(f'ce_design_{name}', path, register=False)
def test_design_rules_keep_their_evaluate_contract():
    for name, payload, needle in DESIGN_CASES:
        result = _load_design(name).evaluate(payload)
        assert result["ok"] is False, name
        assert any(needle in str(hit) for hit in result["hits"]), (name, result)
def test_pre_done_and_dod_call_the_shipped_rule():
    plan = "ship one PR per ticket"
    reasons = pre_done_review.mechanical_problems({"proofs": [{"id": "pytest", "ran": True}], "rules": {"mega_pr": plan}})
    assert any("one-pr-per-ticket" in item for item in reasons)
    rows = dod.evaluate({"pr": {"labels": [{"name": "bug"}], "body": "Fixes #1\n", "files": []}, "checks": [], "human": True, "rules": {"mega_pr": plan}, })
    assert any(status == "gap" and "one-pr-per-ticket" in detail for _name, status, detail in rows)
def test_record_unverifiable_gate_once_without_sign_off(tmp_path: Path):
    path = tmp_path / "owner-gate.json"
    reason = "voice recording is not available in this session"
    first = owner_gate.record_unverifiable_gate(path, issue_id="71", reason=reason)
    assert first["blocking"] == "blocking: unverifiable"
    assert first["record"] is True
    assert first["sign_off"] is False
    assert first["ask"] == ""
    assert first["poll"] is False
    second = owner_gate.record_unverifiable_gate(path, issue_id="71", reason=reason)
    assert second["record"] is False
    assert second["blocking"] == "blocking: unverifiable"
    body = _rt(path)
    assert "blocking: unverifiable" in body
    assert '"issue": "71"' in body
    assert "sign_off" in body
    assert "approved" not in body.casefold()
    assert "PNG" not in body
def test_ab_report_host_is_scrubbed():
    text = _rt(evals_experiments_root(ROOT) / "harness-ab" / "REPORT.md")
    assert "TheMohie" not in text
    assert "mohab@" not in text.casefold()
    assert "<user>@<host>" in text
def test_large_read_deny_binary_images(tmp_path: Path):
    r=_bridge().load_module("large_read_deny")
    p0,jg,sz=b"\x89PNG\r\n\x1a\n\x00\x00\x00",b"\xff\xd8\xff\xe0",300_000
    pg=p0+b"\x0dIHDR"
    def wp(n,c=b"VP8 "):return b"RIFF"+(n-8).to_bytes(4,"little")+b"WEBP"+c
    def wf(n,h,s,sp=0):
        p=tmp_path/n
        if sp:
            with p.open("wb") as f:f.write(h);f.seek(s-1);f.write(b"\0")
        else:p.write_bytes(h+b"\0"*(s-len(h)))
        return p
    def dn(p,**k):return r.deny_reason("read",{"file_path":str(p),**k})
    def bd(m):return m is not None and "Read denied" in m and "image cap" not in m
    assert dn(wf("edge.txt",b"a",r.ANY_BYTES-1)) is None
    assert dn(wf("edge.log",b"x",r.DUMP_BYTES-1)) is None
    assert bd(dn(wf("big.txt",b"a",262_144)))
    assert bd(dn(wf("dump.log",b"x",8_192)))
    for n,h in (("ok.png",pg),("ok.jpg",jg),("ok.jpeg",jg),("ok.webp",wp(sz)),("ok_vp8l.webp",wp(sz,b"VP8L")),("ok_vp8x.webp",wp(sz,b"VP8X")),("UPPER.PNG",pg),("UPPER.JPG",jg),("UPPER.WEBP",wp(sz))):assert dn(wf(n,h,sz)) is None,n
    assert dn(wf("near_cap.png",pg,r.IMAGE_BYTES-1,1)) is None
    for n,h in (("spoof.png",b"not an image "),("mismatch.png",jg),("no_ihdr.png",p0+b"\x0dIDAT"),("bad_ihdr_len.png",p0+b"\x0cIHDR"),("bad_marker.jpg",b"\xff\xd8\xff\0"),("polyglot.webp",wp(sz-16)),("oversize_riff.webp",wp(sz+9))):assert bd(dn(wf(n,h,sz))),n
    hg=wf("huge.png",pg,r.IMAGE_BYTES,1);hm=dn(hg)
    assert hm is not None
    assert "Read denied" in hm
    assert f"image cap {r.IMAGE_BYTES} bytes" in hm
    assert dn(hg,limit=1) is None
    d=tmp_path/"dir.png";d.mkdir();assert dn(d) is None
    if hasattr(os,"mkfifo"):
        q=tmp_path/"pipe.png";os.mkfifo(q)
        assert dn(q) is None
        assert not r._is_binary_image(str(q))
    assert r._is_binary_image(str(tmp_path/"ok.png"))
    for n,b in (("short.webp",b"RIFF\x04\0\0\0WEBP"),("short8.webp",wp(16)),("short11.webp",wp(19)+b"\0\0\0")):
        p=tmp_path/n;p.write_bytes(b);assert not r._is_binary_image(str(p)),n
    assert not r._is_binary_image(str(tmp_path/"missing.png"))
    if os.name=="posix" and hasattr(os,"geteuid") and os.geteuid():
        u=wf("unreadable.png",b"not an image ",sz)
        try:u.chmod(0);assert bd(dn(u)),u.name
        finally:u.chmod(0o644)
def test_web_qa_1356_design_qc_rules(tmp_path: Path):
    cms = _load_design("cms_block_identity")
    base_cms = {"current_block_text": "hi", "expected_pre_text": "hi", "block_id": "b1", "paste": True, "readback_before_paste": True}
    assert cms.evaluate({**base_cms, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": 223})["hits"] == ["fluid-engine-desktop-crush"]
    assert cms.evaluate({**base_cms, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": 0})["hits"] == ["fluid-engine-desktop-crush"]
    assert cms.evaluate({**base_cms, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": float("nan")})["hits"] == ["bad-fe-width-metrics"]
    assert cms.evaluate({**base_cms, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": -100})["hits"] == ["bad-fe-width-metrics"]
    assert cms.evaluate({**base_cms, "fluid_engine": True, "viewport_width_px": 1512, "container_width_px": 1400})["ok"] is True
    prev = _load_design("preview_at_real_width")
    assert "vacuous-narrow-desktop-container" in prev.evaluate({"orchestrator_pass": True, "preview_width_px": 223, "real_container_width_px": 223, "viewport_width_px": 1512})["hits"]
    assert "bad-viewport-width" in prev.evaluate({"orchestrator_pass": True, "preview_width_px": 1200, "real_container_width_px": 1200, "viewport_width_px": -1})["hits"]
    assert "missing-width-pair" in prev.evaluate({"orchestrator_pass": True, "preview_width_px": 0, "real_container_width_px": 0})["hits"]
    assert "missing-width-pair" in prev.evaluate({"orchestrator_pass": True, "preview_width_px": -5, "real_container_width_px": -5, "viewport_width_px": 1440})["hits"]
    assert prev.evaluate({"orchestrator_pass": True, "preview_width_px": 1200, "real_container_width_px": 1200, "viewport_width_px": 1512})["ok"] is True
    import hashlib
    p390 = tmp_path / "390.png"; p390.write_bytes(b"a"); h390 = hashlib.sha256(b"a").hexdigest()
    p1440 = tmp_path / "1440.png"; p1440.write_bytes(b"b"); h1440 = hashlib.sha256(b"b").hexdigest()
    wug = _load_design("web_ui_gate")
    base_wug = {
        "bidi_ok": True, "no_raw_urls_in_copy": True, "min_contrast_ratio": 5.0,
        "alignment_ok": True, "render_widths_px": [390, 1440], "independent_visual_review": True,
        "render_artifacts": [{"path": str(p390), "sha256": h390, "width_px": 390}, {"path": str(p1440), "sha256": h1440, "width_px": 1440}],
        "layout": {"viewport": {"x": 0, "y": 0, "w": 1512, "h": 900}, "elements": [
            {"x": 0, "y": 0, "w": 1600, "h": 40, "scrollWidth": 1600, "clientWidth": 1512},
            {"x": 0, "y": 0, "w": 223, "h": 100, "engine": "fluid", "brand_wrap_lines": 2},
            {"x": 10, "y": 10, "w": 100, "h": 40, "role": "nav"},
            {"x": 90, "y": 20, "w": 100, "h": 40, "nav_item": True},
        ]},
        "og_title": "مرحبا SHAFT \u2014 Test",
        "page_text": "legacy my_automa-test token",
    }
    hits = wug.evaluate(base_wug)["hits"]
    for exp in ("elements[1]:fluid-engine-narrow-column-crush", "elements[1]:mid-word-brand-wrap", "nav-overlap:2:3", "og-title-banned-em-dash", "og-title-unisolated-bidi", "tombstoned-or-stale-token"):
        assert exp in hits, (exp, hits)
    assert "elements[1]:fluid-engine-off-centre-clip" not in hits
    bad_wug = {**base_wug, "min_contrast_ratio": float("nan"), "og_title": "\u2069hello\u2066 مرحبا", "layout": {"viewport": {"x": 0, "y": 0, "w": 1512, "h": 900}, "elements": [{"x": 0, "y": 0, "w": -10, "h": 10, "scrollWidth": float("nan"), "clientWidth": 10, "brand_wrap_lines": "2"}]}}
    bh = wug.evaluate(bad_wug)["hits"]
    for exp in ("missing-contrast", "og-title-unisolated-bidi", "elements[0]:bad-scroll-metrics", "elements[0]:missing-bbox"):
        assert exp in bh, (exp, bh)
    assert "elements[0]:bad-brand-wrap-lines" in wug.evaluate({**base_wug, "layout": {"viewport": {"x": 0, "y": 0, "w": 1512, "h": 900}, "elements": [{"x": 0, "y": 0, "w": 1400, "h": 100, "brand_wrap_lines": "2"}]}})["hits"]
    assert "og-title-unisolated-bidi" in wug.evaluate({**base_wug, "og_title": "\u2066\u2066\u2069مرحبا SHAFT\u2069", "layout": {"viewport": {"x": 0, "y": 0, "w": 1512, "h": 900}, "elements": [{"x": 0, "y": 0, "w": 1400, "h": 100}]}})["hits"]
    ok_wug = {**base_wug, "og_title": "مرحبا \u2068SHAFT\u2069", "page_text": "Automatest", "layout": {"viewport": {"x": 0, "y": 0, "w": 1512, "h": 900}, "elements": [{"x": 0, "y": 0, "w": 1400, "h": 100, "engine": "fluid"}]}}
    assert wug.evaluate(ok_wug)["ok"] is True
    for bad_txt in ("automa-test-v2", "my-automa-test"):
        assert "tombstoned-or-stale-token" in wug.evaluate({**ok_wug, "page_text": bad_txt})["hits"], bad_txt
    assert "tombstoned-or-stale-token" not in wug.evaluate({**ok_wug, "page_text": "automa-testx"})["hits"]
