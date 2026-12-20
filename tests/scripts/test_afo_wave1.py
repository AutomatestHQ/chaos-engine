"""Wave 1 unit tests for AgentFinOps #1085, #1086, #1088."""
from __future__ import annotations

import hashlib, http.server, json, os, stat, subprocess, sys, threading, time
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import ensure_import_path, runtime_root  # noqa: E402
ensure_import_path(ROOT); sys.path.insert(0, str(runtime_root(ROOT)))
import chaoshub_sync as cs, learn_traces as lt, session_token_usage as stu, task_ledger as tl  # noqa: E402

R = "AutomatestHQ/chaos-engine"
_cmsg = lambda rid, mid, mod, **u: json.dumps({"requestId": rid, "message": {"id": mid, "model": mod, "usage": u}})


@pytest.mark.parametrize("raw,repo,exp", [("12", R, f"{R}#12"), ("#12", f"https://github.com/{R}.git", f"{R}#12"), (f"{R}#1085", "", f"{R}#1085"), (f"https://github.com/{R}/issues/1085?t=1#c", "", f"{R}#1085"), ("https://github.com/AutomatestHQ/chaos-hub/pull/77", "", "AutomatestHQ/chaos-hub#77"), ("12", "", "UNTRACKED"), ("UNTRACKED", R, "UNTRACKED"), ("", R, "UNTRACKED"), ("bad", R, "UNTRACKED")])
def test_normalize_ticket_key(raw: str, repo: str, exp: str) -> None:
    assert tl.normalize_ticket_key(raw, repo) == exp


def test_resolve_ticket_from_linked_worktree_ledger_and_subagent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "t")); monkeypatch.delenv("CHAOS_ENGINE_TICKET", raising=False)
    bg, wg, wt = tmp_path / "r/.git", tmp_path / "r/.git/worktrees/w", tmp_path / "w"
    wg.mkdir(parents=True); wt.mkdir()
    (bg / "config").write_text(f'[remote "origin"]\n\turl = git@github.com:{R}.git\n', encoding="utf-8")
    (wg / "commondir").write_text("../..\n", encoding="utf-8"); (wg / "HEAD").write_text("ref: refs/heads/ChaosEngine/issue-1085-afo\n", encoding="utf-8")
    (wt / ".git").write_text(f"gitdir: {wg}\n", encoding="utf-8")
    assert tl.resolve_ticket_key(workdir=wt) == f"{R}#1085"
    assert tl.resolve_ticket_key(workdir=tmp_path / "u") == "UNTRACKED"
    assert tl.record_item("t1", "#42", status="todo", workdir=str(wt))["ticket_key"] == f"{R}#42"
    assert tl.record("t2", "plan", workdir=str(wt), session_id="p1")["ticket_key"] == f"{R}#1085"
    assert tl.resolve_ticket_key(task="t1") == f"{R}#42"
    assert tl.inherit_subagent_ticket("p1", session_id="c1") == f"{R}#1085"
    assert tl.inherit_subagent_ticket("c1", session_id="g1") == f"{R}#1085"
    assert tl.inherit_subagent_ticket("none", workdir=tmp_path / "u") == "UNTRACKED"


def test_session_token_usage_v2_costs_privacy_and_rev(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert stu.SCHEMA_VERSION == 2; monkeypatch.delenv(stu.RECORD_MODEL_ID_ENV, raising=False)
    e0 = stu.record("su", channel="cloud", prompt_tokens=100, completion_tokens=50, project=tmp_path)["events"][0]
    assert e0["cost_usd"] is None and e0["shadow_cost_usd"] is None and e0["model_tier"] == "unknown"
    assert "model_id" not in e0
    kw = dict(channel="cloud", prompt_tokens=1_000_000, cache_write_5m_tokens=1_000_000, cache_write_1h_tokens=1_000_000, cache_read_tokens=1_000_000, reasoning_tokens=100_000, model_id="claude-sonnet-4-5", ticket_key=f"{R}#1086", subscription=True, is_subagent=True, dedupe_key="k1", project=tmp_path)
    sub = stu.record("ss", completion_tokens=100_000, **kw); ev = sub["events"][0]
    assert ev["model_tier"] == "strong" and "model_id" not in ev and ev["is_subagent"] is True
    assert ev["cost_usd"] == 0.0
    assert ev["shadow_cost_usd"] == pytest.approx(16.05, abs=1e-6)
    assert sub["rev"] == 1 and sub["synced_rev"] == 0
    assert stu.record("ss", channel="cloud", prompt_tokens=500, completion_tokens=10, model_id="claude-sonnet-4-5", subscription=True, dedupe_key="k1", project=tmp_path)["rev"] == 1
    assert stu.record("ss", completion_tokens=200_000, **kw)["rev"] == 2
    monkeypatch.setenv(stu.RECORD_MODEL_ID_ENV, "1")
    opt = stu.record("so", channel="cloud", prompt_tokens=10, completion_tokens=10, model_id="claude-opus-4", project=tmp_path)["events"][0]
    assert opt["model_id"] == "claude-opus-4" and opt["model_tier"] == "frontier"
    vp = stu._ledger_path("v1", tmp_path); vp.parent.mkdir(parents=True, exist_ok=True)
    vp.write_text(json.dumps({"schemaVersion": 1, "sessionId": "v1", "events": [], "totals": {}}), encoding="utf-8")
    assert stu._load("v1", tmp_path)["schemaVersion"] == 2


@pytest.mark.parametrize("h,ri,cr,cw5,cw1h,exp", [("claude", 100, 50, 20, 10, 100), ("codex", 100, 60, 0, 0, 40), ("gemini", 120, 30, 10, 0, 80), ("opencode", 50, 80, 0, 0, 0), ("cursor", 90, 20, 10, 5, 55)])
def test_input_token_normalization(h: str, ri: int, cr: int, cw5: int, cw1h: int, exp: int) -> None:
    assert stu.normalize_input_tokens(ri, cache_read=cr, cache_write_5m=cw5, cache_write_1h=cw1h, host=h) == exp


def test_learn_traces_8_hosts_and_parsers(tmp_path: Path) -> None:
    assert len(lt.SUPPORTED_HOSTS) == 8
    assert {h for h, _ in lt.host_roots(tmp_path)} == set(lt.SUPPORTED_HOSTS)
    assert "export const recordUsage" in lt.opencode_bridge_esm()
    cm, sd = tmp_path / "s.jsonl", tmp_path / "s/subagents"; sd.mkdir(parents=True)
    ls = [_cmsg("r1", "m1", "claude-sonnet-4", input_tokens=10, output_tokens=5, cache_creation={"ephemeral_5m_input_tokens": 3, "ephemeral_1h_input_tokens": 2}, cache_read_input_tokens=4), _cmsg("r1", "m1", "claude-sonnet-4", input_tokens=10, output_tokens=20, cache_creation={"ephemeral_5m_input_tokens": 7, "ephemeral_1h_input_tokens": 2}, cache_read_input_tokens=4), _cmsg("r2", "m2", "<synthetic>", input_tokens=999, output_tokens=999)]
    cm.write_text("\n".join(ls) + "\n{partial", encoding="utf-8")
    (sd / "a.jsonl").write_text(_cmsg("rs", "ms", "claude-haiku-4", input_tokens=5, output_tokens=6) + "\n", encoding="utf-8")
    cevs, off = lt.read_host_token_events(cm, "claude", session_id="cs")
    assert len(cevs) == 2 and off == len(("\n".join(ls) + "\n").encode())
    mev = next(e for e in cevs if not e["is_subagent"])
    assert mev["completion_tokens"] == 20 and mev["cache_write_5m_tokens"] == 7 and mev["cache_write_1h_tokens"] == 2
    assert any(e["is_subagent"] and e["prompt_tokens"] == 5 for e in cevs)
    cl = json.dumps({"payload": {"type": "PostModelRequest", "model": "codex-1", "info": {"last_token_usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 12, "reasoning_tokens": 3}}}})
    cf = tmp_path / "cx.jsonl"; cf.write_text(cl + "\n", encoding="utf-8")
    e1, _ = lt.read_host_token_events(cf, "codex", session_id="cx"); e2, _ = lt.read_host_token_events(cf, "codex", session_id="cx")
    assert e1[0]["dedupe_key"] == e2[0]["dedupe_key"] == hashlib.sha256(f"cx:0:{cl}".encode()).hexdigest() and e1[0]["prompt_tokens"] == 60
    gf = tmp_path / "g.jsonl"; gf.write_text(json.dumps({"name": "token.usage", "attributes": [{"key": "gen_ai.usage.input_tokens", "value": {"intValue": 100}}, {"key": "gen_ai.usage.cache_read.input_tokens", "value": {"intValue": 25}}, {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 15}}]}) + "\n" + json.dumps({"name": "chat_compression", "attributes": []}) + "\n", encoding="utf-8")
    gevs, cn, _ = lt.read_gemini_otlp(gf, session_id="gm")
    assert cn == 1 and gevs[0]["prompt_tokens"] == 75 and gevs[0]["cache_read_tokens"] == 25
    for h, row in (("opencode", {"tokens": {"input": 50, "output": 10, "reasoning": 2, "cache": {"read": 20, "write": 5}}}), ("grok", {"usage": {"input_tokens": 30, "output_tokens": 4}}), ("copilot", {"usage": {"prompt_tokens": 40, "completion_tokens": 5}}), ("cursor", {"token_usage": {"input_tokens": 60, "cached_input_tokens": 10, "output_tokens": 6}}), ("antigravity", {"usage": {"input_tokens": 70, "cache_read_tokens": 20, "output_tokens": 7}})):
        fp = tmp_path / f"{h}.jsonl"; fp.write_text(json.dumps(row) + "\n", encoding="utf-8")
        hv, _ = lt.read_host_token_events(fp, h, session_id=f"s-{h}")
        assert len(hv) == 1 and hv[0]["host"] == h and len(hv[0]["dedupe_key"]) == 64


def test_chaoshub_sync_noop_token_security_hmac_and_lease(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(cs.URL_ENV, raising=False); t0 = time.perf_counter()
    res = cs.request_sync(tmp_path, spawn=lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
    assert res == {"ok": True, "skipped": "unconfigured"} and (time.perf_counter() - t0) < 0.01
    assert not (tmp_path / ".chaos-engine-state").exists()
    cfg, tok, lnk = tmp_path / "config.json", tmp_path / "t", tmp_path / "l"
    cfg.write_text('{"token":"x"}', encoding="utf-8"); tok.write_text("sec\n", encoding="utf-8"); os.chmod(tok, 0o644); lnk.symlink_to(tok)
    with pytest.raises(PermissionError): cs.load_auth_token(token_file=cfg, use_keyring=False)
    if os.name == "posix":
        with pytest.raises(PermissionError): cs.load_auth_token(token_file=tok, use_keyring=False)
    with pytest.raises(PermissionError): cs.load_auth_token(token_file=lnk, use_keyring=False)
    os.chmod(tok, 0o600)
    assert cs.load_auth_token(token_file=tok, use_keyring=False) == "sec"
    hdrs = cs.sign_request_v3("sec", method="POST", path=cs.SYNC_PATH, body=b"{}", timestamp="1000", nonce="n1")
    assert cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1010)
    assert not cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"[]", now=1010)
    assert not cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"{}", now=2000)
    assert cs.acquire_lease(tmp_path, now=100.0)
    assert not cs.acquire_lease(tmp_path, now=200.0)
    assert cs.acquire_lease(tmp_path, now=221.0)
    cs._release_lease(tmp_path); monkeypatch.setenv(cs.URL_ENV, "https://hub.example.test")
    seen, D = [], type("D", (), {"pid": 42})
    r1 = cs.request_sync(tmp_path, spawn=lambda a, **k: (seen.append((a, k)), D())[1])
    assert r1["spawned"] is True and r1["pid"] == 42 and (tmp_path / ".chaos-engine-state/sync_dirty").is_file()
    assert seen[0][1]["stdin"] is subprocess.DEVNULL and seen[0][1]["stdout"] is subprocess.DEVNULL
    assert cs.request_sync(tmp_path, spawn=lambda *a, **k: D())["skipped"] == "lease_active"


def test_chaoshub_sync_worker_e2e_mock_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tok = tmp_path / "t"; tok.write_text("k\n", encoding="utf-8"); os.chmod(tok, 0o600)
    stu.record("s1", channel="cloud", prompt_tokens=1000, completion_tokens=200, model_id="claude-sonnet-4", subscription=True, project=tmp_path)
    got: dict[str, object] = {}
    class _H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            got.update(path=self.path, verified=cs.verify_request_v3("k", dict(self.headers), method="POST", path=self.path, body=raw))
            rb = json.dumps({"ok": True, "acked": {"s1": 1}, "admin_budgets": {"daily_usd": 25.0}, "envelopes": {"P50": 1.5, "P90": 6.0}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(rb))); self.end_headers(); self.wfile.write(rb)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv(cs.URL_ENV, f"http://127.0.0.1:{srv.server_port}"); monkeypatch.setenv(cs.ALLOW_LOOPBACK_ENV, "1")
        out = cs.run_sync_worker(tmp_path, token_file=tok, use_keyring=False)
    finally: srv.shutdown(); srv.server_close()
    assert out == {"ok": True, "synced": 1}
    assert got["path"] == cs.SYNC_PATH and got["verified"] is True
    assert stu._load("s1", tmp_path)["synced_rev"] == 1
    assert stu.unsynced_ledgers(tmp_path) == []
    assert cs.load_cached_envelopes(tmp_path)["admin_budgets"]["daily_usd"] == 25.0
    assert cs.load_cached_envelopes(tmp_path)["envelopes"]["P90"] == 6.0
    assert os.name != "posix" or (stat.S_IMODE(cs._envelopes_path(tmp_path).stat().st_mode) & 0o077) == 0


def test_r1_chaoshub_sync_security_and_lease_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hdrs = cs.sign_request_v3("sec", method="POST", path=cs.SYNC_PATH, body=b"{}", timestamp="1000", nonce="n1")
    # Non-finite timestamp, CRLF smuggling, non-ASCII signature, nonce replay
    for bad_ts in ("nan", "inf", "-inf"):
        h = {**hdrs, "X-ChaosHub-Timestamp": bad_ts}
        assert not cs.verify_request_v3("sec", h, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000)
    assert not cs.verify_request_v3("sec", {**hdrs, "X-ChaosHub-Nonce": "n1\r\nx"}, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000)
    assert not cs.verify_request_v3("sec", hdrs, method="POST", path=f"{cs.SYNC_PATH}\nx", body=b"{}", now=1000)
    assert not cs.verify_request_v3("sec", {**hdrs, "X-ChaosHub-Signature": "héllo"}, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000)
    seen: set[str] = set()
    hook = lambda n: (n in seen) or (seen.add(n) is not None)
    assert cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000, seen_nonce=hook)
    assert not cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000, seen_nonce=hook)
    ncache: dict[str, float] = {}
    assert cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000, nonce_cache=ncache)
    assert not cs.verify_request_v3("sec", hdrs, method="POST", path=cs.SYNC_PATH, body=b"{}", now=1000, nonce_cache=ncache)
    # Stale worker must NOT delete fresh active lease with a different owner token
    assert cs.acquire_lease(tmp_path, now=100.0, owner_token="tok-a")
    assert cs.acquire_lease(tmp_path, now=250.0, owner_token="tok-b")
    cs._release_lease(tmp_path, owner_token="tok-a")
    assert not cs.acquire_lease(tmp_path, now=260.0, owner_token="tok-c")
    cs._release_lease(tmp_path, owner_token="tok-b")
    assert cs.acquire_lease(tmp_path, now=260.0, owner_token="tok-c")
    cs._release_lease(tmp_path, owner_token="tok-c")
    # Redirects disabled and oversized response rejected
    tok = tmp_path / "t"; tok.write_text("k\n", encoding="utf-8"); os.chmod(tok, 0o600)
    stu.record("sr", channel="cloud", prompt_tokens=10, completion_tokens=5, project=tmp_path)
    mode = {"kind": "redirect"}
    class _H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if mode["kind"] == "redirect":
                self.send_response(302); self.send_header("Location", "http://127.0.0.1:9/evil"); self.end_headers()
            else:
                rb = b"x" * (cs.MAX_RESPONSE_BYTES + 10)
                self.send_response(200); self.send_header("Content-Length", str(len(rb))); self.end_headers(); self.wfile.write(rb)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv(cs.URL_ENV, f"http://127.0.0.1:{srv.server_port}"); monkeypatch.setenv(cs.ALLOW_LOOPBACK_ENV, "1")
        r_redir = cs.run_sync_worker(tmp_path, token_file=tok, use_keyring=False)
        mode["kind"] = "big"
        r_big = cs.run_sync_worker(tmp_path, token_file=tok, use_keyring=False)
    finally: srv.shutdown(); srv.server_close()
    assert r_redir["ok"] is False and "redirect" in str(r_redir.get("error", "")).lower()
    assert r_big == {"ok": False, "error": "response_too_large"}


def test_r1_stu_dedupe_task_ledger_and_learn_traces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAOS_ENGINE_TASKS_DIR", str(tmp_path / "tasks"))
    monkeypatch.delenv("CHAOS_ENGINE_TICKET", raising=False)
    # Dedupe must preserve prev model_tier & subscription
    ev1 = stu.record("sd", channel="cloud", prompt_tokens=100, completion_tokens=50, model_id="claude-sonnet-4-5", subscription=True, dedupe_key="d1", project=tmp_path)["events"][0]
    assert ev1["model_tier"] == "strong" and ev1["subscription"] is True and ev1["cost_usd"] == 0.0
    ev2 = stu.record("sd", channel="cloud", prompt_tokens=200, completion_tokens=100, model_id="claude-opus-4", subscription=False, dedupe_key="d1", project=tmp_path)["events"][0]
    assert ev2["model_tier"] == "strong" and ev2["subscription"] is True and ev2["cost_usd"] == 0.0 and ev2["promptTokens"] == 200
    # task_ledger: bare "1" must not become repo#1, ticket.json found walking up to repo root
    repo = tmp_path / "repo"; sub = repo / "a" / "b"; sub.mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / ".git" / "config").write_text(f'[remote "origin"]\n\turl = git@github.com:{R}.git\n', encoding="utf-8")
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    row_bare = tl.record_item("tb", "1", status="todo", workdir=str(sub))
    assert "ticket_key" not in row_bare
    (repo / ".chaos-engine-state").mkdir()
    (repo / ".chaos-engine-state" / "ticket.json").write_text(json.dumps({"ticket_key": f"{R}#777"}), encoding="utf-8")
    assert tl.resolve_ticket_key(workdir=sub) == f"{R}#777"
    # learn_traces: COPILOT_HOME default aligned to .copilot, subagent offsets, Gemini .json skip when unchanged
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    assert dict(lt.host_roots(tmp_path))["copilot"] == tmp_path / ".copilot" / "sessions"
    cm, sd = tmp_path / "cs.jsonl", tmp_path / "cs/subagents"; sd.mkdir(parents=True)
    cm.write_text(_cmsg("r1", "m1", "claude-sonnet-4", input_tokens=10, output_tokens=5) + "\n", encoding="utf-8")
    sp = sd / "sub1.jsonl"
    sp.write_text(_cmsg("rs1", "ms1", "claude-haiku-4", input_tokens=3, output_tokens=4) + "\n", encoding="utf-8")
    sub_offs: dict[str, int] = {}
    e1, off1 = lt.read_host_token_events(cm, "claude", session_id="s-inc", subagent_offsets=sub_offs)
    assert len(e1) == 2
    e2, off2 = lt.read_host_token_events(cm, "claude", session_id="s-inc", start_offset=off1, subagent_offsets=sub_offs)
    assert e2 == [] and off2 == off1
    with sp.open("a", encoding="utf-8") as fh: fh.write(_cmsg("rs2", "ms2", "claude-haiku-4", input_tokens=7, output_tokens=2) + "\n")
    e3, _ = lt.read_host_token_events(cm, "claude", session_id="s-inc", start_offset=off2, subagent_offsets=sub_offs)
    assert len(e3) == 1 and e3[0]["is_subagent"] is True and e3[0]["prompt_tokens"] == 7
    gj = tmp_path / "gem.json"
    gj.write_text(json.dumps({"name": "token.usage", "attributes": [{"key": "gen_ai.usage.input_tokens", "value": {"intValue": 50}}, {"key": "gen_ai.usage.output_tokens", "value": {"intValue": 10}}]}), encoding="utf-8")
    ge1, _, go1 = lt.read_gemini_otlp(gj, session_id="g1")
    ge2, _, go2 = lt.read_gemini_otlp(gj, session_id="g1", start_offset=go1)
    assert len(ge1) == 1 and ge2 == [] and go2 == go1
