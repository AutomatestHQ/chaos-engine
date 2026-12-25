"""Offline unit tests for scripts/intel_watch.py (#1271)."""
from __future__ import annotations
import io, json, os, socket, stat, sys, tempfile, unittest, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import intel_watch as iw  # noqa: E402

EXPECTED_IDS = {"mcp-spec", "llms-txt-spec", "ag-ui-protocol", "ietf-oauth-wg", "openai-crawlers", "anthropic-crawlers", "cloudflare-ai-bots", "google-search-central", "bing-indexnow"}


def _el(tag: str, body: str, attrs: str = "") -> str:
    return f"<{tag + (' ' + attrs if attrs else '')}>{body}</{tag}>"


class _FakeResp:
    def __init__(self, body: bytes, ct: str = "text/html", url: str = "https://example.org/") -> None:
        self._buf, self.headers, self._url = io.BytesIO(body), {"Content-Type": ct}, url
    def read(self, n: int = -1) -> bytes: return self._buf.read(n)
    def geturl(self) -> str: return self._url
    def __enter__(self) -> "_FakeResp": return self
    def __exit__(self, *args: object) -> None: pass


class TestIntelWatch(unittest.TestCase):
    def _reg(self, root: Path) -> Path:
        p = root / "reg.json"
        p.write_text(json.dumps({"schema_version": 1, "sources": [{"id": "s1", "url": "https://example.org/spec", "format": "html", "category": "agent-spec"}]}), encoding="utf-8")
        return p

    def test_registry_has_nine_valid_sources(self) -> None:
        sources = iw.load_registry(ROOT / "scripts" / "intel-sources.json")
        self.assertEqual({s["id"] for s in sources}, EXPECTED_IDS)
        for s in sources:
            host, port = iw.validate_safe_https_url(s["url"])
            self.assertTrue(host and port == 443)

    def test_init_clean_flake_and_confirmed_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            reg, st, rep = self._reg(d), d / "state.json", d / "report.md"
            v1 = (_el("html", _el("title", "S1 | Doc") + _el("p", "v1")).encode(), "text/html", "https://example.org/spec")
            v2 = (_el("html", _el("title", "S1 | Doc") + _el("p", "v2")).encode(), "text/html", "https://example.org/spec")
            with mock.patch.object(iw, "fetch_url", return_value=v1):
                self.assertEqual(iw.main(["init", "--registry", str(reg), "--state", str(st), "--report", str(rep)]), 0)
                self.assertEqual(stat.S_IMODE(st.stat().st_mode), 0o600)
                self.assertNotIn("S1 | Doc", rep.read_text(encoding="utf-8"))
                self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 0)
            with mock.patch.object(iw, "fetch_url", side_effect=[v2, v1]):
                self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 0)
            with mock.patch.object(iw, "fetch_url", side_effect=[v2, v2]):
                self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 2)
                self.assertIn("Confirmed Drift", rep.read_text(encoding="utf-8"))
            with mock.patch.object(iw, "fetch_url", side_effect=iw.FetchError("boom")):
                self.assertEqual(iw.main(["check", "--registry", str(reg), "--state", str(st), "--report", str(rep), "--confirm-delay", "0"]), 1)

    def test_ssrf_url_ip_and_redirect_guards(self) -> None:
        for bad_url in ("http://example.org/a", "file:///etc/passwd", "https://u:p@example.org/", "https://example\u3002org/", "https://[::1]/", "https://[::ffff:127.0.0.1]/", "https://1.0.0.127.in-addr.arpa/", "https://example.org./", "https://169.254.169.254/latest"):
            with self.assertRaises(iw.SSRFError, msg=bad_url): iw.validate_safe_https_url(bad_url)
        self.assertTrue(iw.is_public_ip("93.184.216.34") and iw.is_public_ip("2606:2800:220:1:248:1893:25c8:1946"))
        for bad_ip in ("127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:93.184.216.34", "64:ff9b::93.184.216.34", "2002:5db8:d822::1", "2001:0:4136:e378::1"):
            self.assertFalse(iw.is_public_ip(bad_ip), bad_ip)
        mixed = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 443)), (socket.AF_INET, 1, 6, "", ("127.0.0.1", 443))]
        with mock.patch.object(socket, "getaddrinfo", return_value=mixed):
            with self.assertRaises(iw.SSRFError): iw.resolve_public_addrs("example.org", 443)
        req = urllib.request.Request("https://example.org/start")
        for target in ("https://169.254.169.254/latest/meta-data", "http://example.org/downgrade"):
            with self.assertRaises(iw.SSRFError): iw._SafeRedirect().redirect_request(req, None, 302, "Found", {}, target)
        with mock.patch.object(socket, "getaddrinfo", return_value=[(socket.AF_INET, 1, 6, "", ("169.254.169.254", 443))]):
            with self.assertRaises(iw.SSRFError): iw._SafeRedirect().redirect_request(req, None, 302, "Found", {}, "https://evil.example/x")

    def test_2mib_cap(self) -> None:
        fake_opener = mock.MagicMock()
        fake_opener.open.return_value = _FakeResp(b"x" * (iw.MAX_BYTES + 1))
        with mock.patch.object(urllib.request, "build_opener", return_value=fake_opener):
            with self.assertRaises(iw.FetchError): iw.fetch_url("https://example.org/huge")

    def test_symlink_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            real = d / "real.json"
            real.write_text("{}", encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
