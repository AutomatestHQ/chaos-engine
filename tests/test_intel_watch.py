"""Offline unit tests for scripts/intel_watch.py (#1271)."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[1]))  # noqa: E402,E702
from tests.support import _TD, _rt, _wt  # noqa: E402
import io, json, os, socket, stat, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import intel_watch as iw  # noqa: E402
EXPECTED_IDS = {"mcp-spec", "llms-txt-spec", "ag-ui-protocol", "ietf-oauth-wg", "openai-crawlers", "anthropic-crawlers", "cloudflare-ai-bots", "google-search-central", "bing-indexnow"}
def _el(tag: str, body: str, attrs: str = "") -> str:
 return f"<{tag + (' ' + attrs if attrs else '')}>{body}</{tag}>"
class _FakeHTTPResp:
 def __init__(self, status: int = 200, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
  self.status, self._buf, self._hdrs = status, io.BytesIO(body), {k.lower(): v for k, v in (headers or {}).items()}
  self.read_called = self.closed = False
 def getheader(self, name: str, default: str | None = None) -> str | None:
  return self._hdrs.get(name.lower(), default)
 def read(self, n: int = -1) -> bytes:
  self.read_called = True
  return self._buf.read(n)
 def close(self) -> None:
  self.closed = True
class _FakeConn:
 def __init__(self, resp: _FakeHTTPResp) -> None:
  self._resp, self.closed = resp, False
 def request(self, method: str, target: str, headers: dict[str, str] | None = None) -> None:
  pass
 def getresponse(self) -> _FakeHTTPResp:
  return self._resp
 def close(self) -> None:
  self.closed = True
class TestIntelWatch(unittest.TestCase):
 def _reg(self, root: Path, sources: list[dict[str, str]] | None = None) -> Path:
  p = root / "reg.json"
  _wt(p, json.dumps({"schema_version": 1, "sources": sources or [{"id": "s1", "url": "https://example.org/spec", "format": "html", "category": "agent-spec"}]}))
  return p
 def test_registry_has_nine_valid_sources(self) -> None:
  sources = iw.load_registry(ROOT / "scripts" / "intel-sources.json")
  self.assertEqual({s["id"] for s in sources}, EXPECTED_IDS)
  for s in sources:
   host, port = iw.validate_safe_https_url(s["url"])
   self.assertTrue(host and port == 443)
 def test_init_clean_flake_and_confirmed_drift(self) -> None:
  with _TD() as td:
   d = Path(td)
   reg, st, rep = self._reg(d), d / "state.json", d / "report.md"
   v1 = (_el("html", _el("title", "S1 | Doc") + _el("p", "v1")).encode(), "text/html", "https://example.org/spec")
   v2 = (_el("html", _el("title", "S1 | Doc") + _el("p", "v2")).encode(), "text/html", "https://example.org/spec")
   with mock.patch.object(iw, "fetch_url", return_value=v1):
    self.assertEqual(iw.main(["init", "--registry", str(reg), "--state", str(st), "--report", str(rep)]), 0)
    self.assertEqual(stat.S_IMODE(st.stat().st_mode), 0o600)
    self.assertNotIn("S1 | Doc", _rt(rep))
    self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 0)
   with mock.patch.object(iw, "fetch_url", side_effect=[v2, v1]):
    self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 0)
   with mock.patch.object(iw, "fetch_url", side_effect=[v2, v2]):
    self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 2)
    self.assertIn("Confirmed Drift", _rt(rep))
   with mock.patch.object(iw, "fetch_url", side_effect=iw.FetchError("boom")):
    self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 1)
 def test_ssrf_url_ip_and_manual_redirects(self) -> None:
  for bad_url in (
   "http://example.org/a", "file:///etc/passwd", "ftp://example.org/a", "data:text/plain,hi",
   "https://u:p@example.org/", "https://example\u3002org/", "https://[::1]/", "https://[::ffff:127.0.0.1]/",
   "https://1.0.0.127.in-addr.arpa/", "https://example.org./", "https://169.254.169.254/latest",
   "https://example.org:0/", "https://127.1/", "https://0177.0.0.1/", "https://0x7f.0.0.1/",
   "https://93.184.216.042/", "https://example.org/\u00e9", "https://example.org/\u0085",
   f"https://{'a' * 63}.{'b' * 63}.{'c' * 63}.{'d' * 63}.com/",
  ):
   with self.assertRaises(iw.SSRFError, msg=bad_url): iw.validate_safe_https_url(bad_url)
  self.assertTrue(iw.is_public_ip("93.184.216.34") and iw.is_public_ip("2606:2800:220:1:248:1893:25c8:1946"))
  for bad_ip in (
   "127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
   "192.88.99.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1",
   "::ffff:93.184.216.34", "64:ff9b::93.184.216.34", "2002:5db8:d822::1", "2001:0:4136:e378::1", "2001:20::1",
  ):
   self.assertFalse(iw.is_public_ip(bad_ip), bad_ip)
  mixed = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443)), (socket.AF_INET, 1, 6, "", ("127.0.0.1", 443))]
  with mock.patch.object(socket, "getaddrinfo", return_value=mixed):
   with self.assertRaises(iw.SSRFError): iw.resolve_public_addrs("example.org", 443)
  pub_dns = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))]
  for loc in ("file:///etc/passwd", "ftp://example.org/x", "data:text/html,x", "http://example.org/x", "https://169.254.169.254/latest", "https://example.org/bad\r\nX: 1", "https://example.org/a b", "https://example.org/caf\u00e9", "/\u0085"):
   r = _FakeHTTPResp(302, b"secret", {"Location": loc})
   with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", return_value=_FakeConn(r)):
    with self.assertRaises(iw.SSRFError, msg=loc): iw.fetch_url("https://example.org/start")
   self.assertFalse(r.read_called)
   self.assertTrue(r.closed)
  loop_conns = [_FakeConn(_FakeHTTPResp(302, b"", {"Location": "https://example.org/b"})), _FakeConn(_FakeHTTPResp(302, b"", {"Location": "https://example.org/start"}))]
  with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", side_effect=loop_conns):
   with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/start")
  hop_conns = [_FakeConn(_FakeHTTPResp(302, b"", {"Location": f"https://example.org/h{i}"})) for i in range(iw.MAX_REDIRECTS + 1)]
  with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", side_effect=hop_conns):
   with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/start")
 def test_2mib_cap_and_content_length_precheck(self) -> None:
  pub_dns = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443))]
  r_cl = _FakeHTTPResp(200, b"ok", {"Content-Length": str(iw.MAX_BYTES + 1)})
  with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", return_value=_FakeConn(r_cl)):
   with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/cl")
  self.assertFalse(r_cl.read_called)
  r_dup = _FakeHTTPResp(200, b"ok", {"Content-Length": f"{iw.MAX_BYTES + 1}, {iw.MAX_BYTES + 1}"})
  with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", return_value=_FakeConn(r_dup)):
   with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/dup")
  self.assertFalse(r_dup.read_called)
  r_len = _FakeHTTPResp(200, b"ok", {})
  r_len.length = iw.MAX_BYTES + 1
  with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", return_value=_FakeConn(r_len)):
   with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/len")
  self.assertFalse(r_len.read_called)
  r_stream = _FakeHTTPResp(200, b"x" * (iw.MAX_BYTES + 1))
  with mock.patch.object(socket, "getaddrinfo", return_value=pub_dns), mock.patch.object(iw, "_open_pinned", return_value=_FakeConn(r_stream)):
   with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/huge")
 def test_registry_bounds_paths_state_and_report_hygiene(self) -> None:
  with _TD() as td:
   d = Path(td)
   reg_link = d / "reg_link.json"
   os.symlink(self._reg(d), reg_link)
   with self.assertRaises(iw.UnsafePathError): iw.load_registry(reg_link)
   bad_json = d / "bad.json"
   _wt(bad_json, "{bad")
   with self.assertRaises(iw.IntelWatchError): iw.load_registry(bad_json)
   for bad_src in (
    [{"id": "BAD|ID", "url": "https://example.org/", "format": "html"}],
    [{"id": "s1\n", "url": "https://example.org/", "format": "html"}],
    [{"id": "dup", "url": "https://example.org/1", "format": "html"}, {"id": "dup", "url": "https://example.org/2", "format": "html"}],
    [{"id": "ok", "url": "https://example.org/", "format": "yaml"}],
    [{"id": "ok", "url": "http://example.org/", "format": "html"}],
   ):
    with self.assertRaises(iw.IntelWatchError): iw.load_registry(self._reg(d, bad_src))
   reg = self._reg(d)
   same = d / "same.json"
   with self.assertRaises(iw.UnsafePathError): iw.run_init(reg, same, same)
   with self.assertRaises(iw.UnsafePathError): iw.run_check(reg, same, same)
   st, rep = d / "state.json", d / "report.md"
   for bad_t in (True, float("nan"), float("inf"), 0.0, -1.0, 301.0):
    with self.assertRaises(iw.IntelWatchError): iw.run_init(reg, st, rep, timeout=bad_t)
   for bad_cd in (True, float("nan"), -0.1, 301.0):
    with self.assertRaises(iw.IntelWatchError): iw.run_check(reg, st, rep, confirm_delay=bad_cd)
   _wt(st, json.dumps({"sources": {"s1": "not-a-dict"}}))
   self.assertEqual(iw.run_check(reg, st, rep, confirm_delay=0), 1)
   st.write_bytes(b"\xff\xfe\x00")
   with self.assertRaises(iw.IntelWatchError): iw.read_private_json(st)
   self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 1)
   md = iw._report("check", "2026", [{"id": "a|b", "fingerprint": "1234", "summary": "x|y"}], [{"id": "a|b", "category": "c|d", "previous": "p|1", "current": "c|2", "summary": "s|1", "url": "https://ex.org/?a=1|2\n<x>"}], [{"id": "e|1", "url": "https://ex.org/<z>", "error": "err|1\n<y>"}])
   self.assertNotIn("a|b", md)
   self.assertNotIn("<x>", md)
   self.assertNotIn("<y>", md)
 def test_symlink_refusal(self) -> None:
  with _TD() as td:
   d = Path(td)
   real = d / "real.json"
   _wt(real, "{}")
   link = d / "link.json"
   os.symlink(real, link)
   with self.assertRaises(iw.UnsafePathError): iw.atomic_write_private(link, "{}")
   with self.assertRaises(iw.UnsafePathError): iw.read_private_json(link)
   dangling = d / "dangling.json"
   os.symlink(d / "missing.json", dangling)
   with self.assertRaises(iw.UnsafePathError): iw.run_check(self._reg(d), dangling, d / "r.md")
   real_dir, link_dir = d / "real_dir", d / "link_dir"
   real_dir.mkdir()
   os.symlink(real_dir, link_dir)
   with self.assertRaises(iw.UnsafePathError): iw.atomic_write_private(link_dir / "state.json", "{}", stop=d)
 def test_atom_and_html_fingerprints(self) -> None:
  mk_a = lambda ts, t: _el("feed", _el("updated", ts) + _el("entry", _el("id", "1") + _el("title", t) + _el("updated", "2026-01-01")), 'xmlns="http://www.w3.org/2005/Atom"').encode()
  self.assertEqual(iw.fingerprint_payload(mk_a("2026-01-01T00:00:00Z", "v1"), "atom")[0], iw.fingerprint_payload(mk_a("2026-12-25T05:00:00Z", "v1"), "atom")[0])
  self.assertNotEqual(iw.fingerprint_payload(mk_a("2026-01-01T00:00:00Z", "v1"), "atom")[0], iw.fingerprint_payload(mk_a("2026-01-01T00:00:00Z", "v2"), "atom")[0])
  mk_h = lambda n, b: _el("html", _el("title", "Doc") + _el("script", f"var n='{n}';") + _el("p", b)).encode()
  self.assertEqual(iw.fingerprint_payload(mk_h("deadbeef12345678", "Spec 2026-12-25T04:00:00Z deadbeefcafebabe"), "html")[0], iw.fingerprint_payload(mk_h("0000111122223333", "Spec 2026-12-25T05:00:00Z 1111222233334444"), "html")[0])
  self.assertNotEqual(iw.fingerprint_payload(mk_h("0000111122223333", "Spec v1"), "html")[0], iw.fingerprint_payload(mk_h("0000111122223333", "Spec v2"), "html")[0])
 def test_1497_d13a_noise_dampening_and_monthly_cadence(self) -> None:
  """#1497 D13-A: ietf-oauth-wg uses monthly cadence + noise dampening for churning index pages."""
  sources = {s["id"]: s for s in iw.load_registry(ROOT / "scripts" / "intel-sources.json")}
  self.assertEqual(sources["ietf-oauth-wg"]["cadence"], "monthly")
  self.assertTrue(sources["ietf-oauth-wg"]["noise_dampen"])
  p1 = _el("html", _el("title", "OAuth WG") + _el("p", "Updated 2026-12-30 (3 days ago) — 42 drafts — Page 1 of 2")).encode()
  p2 = _el("html", _el("title", "OAuth WG") + _el("p", "Updated 2027-01-01 (5 hours ago) — 43 drafts — Page 1 of 2")).encode()
  self.assertEqual(
   iw.fingerprint_payload(p1, "html", noise_dampen=True)[0],
   iw.fingerprint_payload(p2, "html", noise_dampen=True)[0],
  )
  p3 = _el("html", _el("title", "OAuth WG") + _el("p", "New RFC 9999 OAuth 2.1 published")).encode()
  self.assertNotEqual(
   iw.fingerprint_payload(p1, "html", noise_dampen=True)[0],
   iw.fingerprint_payload(p3, "html", noise_dampen=True)[0],
  )
  with _TD() as td:
   d = Path(td)
   reg = self._reg(d, [{"id": "ietf-oauth-wg", "url": "https://example.org/wg", "format": "html", "category": "auth-spec", "cadence": "monthly", "noise_dampen": True}])
   st, rep = d / "state.json", d / "report.md"
   with mock.patch.object(iw, "fetch_url", return_value=(p1, "text/html", "https://example.org/wg")):
    self.assertEqual(iw.run_init(reg, st, rep), 0)
   # Within monthly window, check defers without fetching (even if upstream changed)
   with mock.patch.object(iw, "fetch_url", side_effect=AssertionError("should be cadence-deferred")):
    self.assertEqual(iw.run_check(reg, st, rep, confirm_delay=0), 0)
   self.assertIn("cadence:monthly-deferred", _rt(rep))
   # --force bypasses cadence deferral
   with mock.patch.object(iw, "fetch_url", return_value=(p3, "text/html", "https://example.org/wg")):
    self.assertEqual(iw.run_check(reg, st, rep, confirm_delay=0, force=True), 2)
 def test_1497_non_bool_noise_dampen_rejected(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   reg = Path(td) / "sources.json"
   reg.write_text(json.dumps({"sources": [{"id": "s1", "name": "S1", "url": "https://example.com/", "format": "html", "category": "spec", "noise_dampen": "false"}]}), encoding="utf-8")
   with self.assertRaises(iw.IntelWatchError):
    iw.load_registry(reg)
 def test_1497_monthly_clean_probe_persists_checked_at_and_defers_next_run(self) -> None:
  with tempfile.TemporaryDirectory() as td:
   p = Path(td)
   reg, st, rep = p / "sources.json", p / "state.json", p / "report.md"
   reg.write_text(json.dumps({"sources": [{"id": "ietf-oauth-wg", "name": "OAuth WG", "url": "https://datatracker.ietf.org/wg/oauth/documents/", "format": "html", "category": "spec", "cadence": "monthly", "noise_dampen": True}]}), encoding="utf-8")
   doc_bytes = b"<h1>OAuth</h1>\n<p>RFC 9700</p>"
   calls = {"n": 0}
   def fake_fetch(_url, timeout=20.0):
    calls["n"] += 1
    return (doc_bytes, "text/html", _url)
   with mock.patch.object(iw, "fetch_url", side_effect=fake_fetch):
    self.assertEqual(iw.run_init(reg, st, rep), 0)
    self.assertEqual(calls["n"], 1)
    # Backdate state 31d -> first clean check probes once & persists checked_at -> second check defers!
    doc = json.loads(st.read_text(encoding="utf-8"))
    doc["sources"]["ietf-oauth-wg"]["updated_at"] = "2020-01-01T00:00:00Z"
    doc["sources"]["ietf-oauth-wg"]["checked_at"] = "2020-01-01T00:00:00Z"
    st.write_text(json.dumps(doc), encoding="utf-8")
    self.assertEqual(iw.run_check(reg, st, rep, confirm_delay=0), 0)
    self.assertEqual(calls["n"], 2)
    self.assertEqual(iw.run_check(reg, st, rep, confirm_delay=0), 0)
    self.assertEqual(calls["n"], 2)
if __name__ == "__main__":
 unittest.main()
