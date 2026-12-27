#!/usr/bin/env python3
"""Verify advertised Chaos Engine install URLs & optional local SHA-256 parity."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
from typing import Any
import urllib.parse
import urllib.request

CANONICAL_VERIFIED_URLS = frozenset({
    "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install",
    "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh",
    "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1",
})
PORTAL_GATED_URLS = frozenset({
    "https://docs.automatest.org/install",
    "https://docs.automatest.org/install.sh",
    "https://docs.automatest.org/install.ps1",
})
ALLOWED_CONTENT_TYPES = frozenset({"text/plain", "text/x-sh", "text/x-shellscript", "application/x-sh", "application/x-shellscript"})
_POSIX_SHEBANGS = frozenset({"#!/bin/sh", "#!/usr/bin/env sh", "#!/usr/bin/env bash", "#!/bin/bash"})
_HTML_RE = re.compile(r"<!doctype|<html\b|<head\b|<body\b|<\?xml", re.I)
_URL_RE = re.compile(r"""https?://[^\s"'|)`]+""")
_CURL_RE = re.compile(r"(?:^|[\s;&(])(?:curl|wget)\b", re.I)
_SH_RE = re.compile(r"^\s*(?:env\s+)?(?:/usr/bin/|/bin/)?(?:ba)?sh\b")
_PS_RE = re.compile(r"(?:^|[\s;&(])(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b", re.I)
_IEX_RE = re.compile(r"^\s*(?:iex|Invoke-Expression)\b", re.I)
_SB_RE = re.compile(r"scriptblock\]::Create\(\(\s*(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\b[^)]*\)\)", re.I)
_MAX_B = 2_097_152


def _line_urls(line: str) -> list[str]:
    out = [u for m in _SB_RE.finditer(line) for u in _URL_RE.findall(m.group(0))]
    for grp in re.split(r"(?:&&|;)", line):
        segs = grp.split("|")
        for i, s in enumerate(segs):
            tl = segs[i + 1 :]
            if (_CURL_RE.search(s) and any(_SH_RE.match(t) for t in tl)) or (_PS_RE.search(s) and any(_IEX_RE.match(t) for t in tl)):
                out.extend(_URL_RE.findall(s))
    return out


def extract_advertised_install_urls(text: str) -> list[str]:
    seen: list[str] = []
    for line in re.sub(r"\\\r?\n", " ", text or "").splitlines():
        for u in (x.rstrip(".,;:") for x in _line_urls(line)):
            if u and u not in seen:
                seen.append(u)
    return seen


def _check_sha(sha: str, exp: str | None) -> str | None:
    if exp is None:
        return None
    e = exp.strip().lower()
    return None if re.fullmatch(r"[0-9a-f]{64}", e) and sha == e else f"sha256 drift ({sha} != {e!r})"


def validate_script_payload(url: str, body_text: str, content_type: str = "text/plain", *, expected_sha256: str | None = None) -> dict[str, Any]:
    sha = hashlib.sha256((body_text or "").encode("utf-8")).hexdigest()
    st = (body_text or "").lstrip("\ufeff").lstrip()
    if not st:
        return {"ok": False, "url": url, "sha256": sha, "problems": [f"{url}: empty"]}
    probs = []
    if _HTML_RE.search(st[:512]):
        probs.append(f"{url}: HTML payload")
    if (content_type or "").split(";", 1)[0].strip().lower() not in ALLOWED_CONTENT_TYPES:
        probs.append(f"{url}: unsafe Content-Type {content_type!r}")
    if urllib.parse.urlparse(url).path.lower().endswith(".ps1"):
        if not any(k in st for k in ("$ErrorActionPreference", "ChaosEngine", "Chaos Engine")) or "404 Not Found" in st:
            probs.append(f"{url}: missing PS signature")
    elif st.splitlines()[0].strip() not in _POSIX_SHEBANGS:
        probs.append(f"{url}: missing shebang")
    if err := _check_sha(sha, expected_sha256):
        probs.append(f"{url}: {err}")
    return {"ok": not probs, "url": url, "sha256": sha, "problems": probs}


def scan_files_for_unverified_urls(paths: list[Path], *, verified_portal_urls: set[str] | None = None) -> dict[str, Any]:
    allowed, findings, scanned = set(CANONICAL_VERIFIED_URLS) | set(verified_portal_urls or ()), [], 0
    for p in paths:
        if not p.is_file():
            continue
        scanned += 1
        for ln, line in enumerate(re.sub(r"\\\r?\n", " ", p.read_text(encoding="utf-8", errors="replace")).splitlines(), 1):
            for u in (x.rstrip(".,;:") for x in _line_urls(line)):
                if u not in allowed:
                    rsn = "http downgrade" if u.lower().startswith("http://") else "portal URL needs live 200+CT+parity (#1320/#1447)" if u in PORTAL_GATED_URLS else "unallowlisted URL"
                    findings.append({"file": str(p), "line": ln, "url": u, "reason": rsn})
    return {"ok": not findings, "scanned_files": scanned, "findings": findings}


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> urllib.request.Request | None:
        if urllib.parse.urlparse(newurl).scheme != "https":
            raise ValueError(f"non-HTTPS redirect: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def probe_live_url(url: str, timeout_s: float = 10.0, *, expected_sha256: str | None = None) -> dict[str, Any]:
    if urllib.parse.urlparse(url).scheme != "https":
        return {"ok": False, "url": url, "problems": ["non-HTTPS URL"]}
    req = urllib.request.Request(url, headers={"User-Agent": "ChaosEngine-InstallUrlVerifier/2.0"})
    with urllib.request.build_opener(_HttpsOnlyRedirect).open(req, timeout=timeout_s) as resp:  # nosec B310
        if urllib.parse.urlparse(resp.geturl() or url).scheme != "https":
            return {"ok": False, "url": url, "problems": [f"non-HTTPS redirect: {resp.geturl()}"]}
        status, ct, raw = getattr(resp, "status", 200), resp.headers.get("Content-Type", ""), resp.read(_MAX_B + 1)
    if len(raw) > _MAX_B:
        return {"ok": False, "url": url, "problems": ["payload > 2 MiB"]}
    if status != 200:
        return {"ok": False, "url": url, "problems": [f"HTTP {status}"]}
    res = validate_script_payload(url, raw.decode("utf-8", errors="replace"), content_type=ct)
    res["sha256"] = hashlib.sha256(raw).hexdigest()
    if err := _check_sha(res["sha256"], expected_sha256):
        res["ok"] = False
        res["problems"].append(f"{url}: {err}")
    return res


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Verify advertised Chaos Engine install URLs.")
    p.add_argument("paths", nargs="*", default=["README.md", "llms.txt", "docs"])
    p.add_argument("--live-probe", action="store_true")
    p.add_argument("--check-local-parity", action="store_true")
    a = p.parse_args(argv)
    verified, probes, root = set(), [], Path(__file__).resolve().parents[2]
    if a.live_probe:
        for u in sorted(CANONICAL_VERIFIED_URLS | PORTAL_GATED_URLS):
            loc = root / urllib.parse.urlparse(u).path.rsplit("/", 1)[-1]
            exp = hashlib.sha256(loc.read_bytes()).hexdigest() if a.check_local_parity and loc.is_file() else None
            try:
                res = probe_live_url(u, expected_sha256=exp)
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False, "url": u, "problems": [str(exc)]}
            probes.append(res)
            if res["ok"] and u in PORTAL_GATED_URLS and exp is not None:
                verified.add(u)
    targets = [q for r in a.paths for q in (sorted(Path(r).rglob("*.md")) if Path(r).is_dir() else ([Path(r)] if Path(r).is_file() else []))]
    report = scan_files_for_unverified_urls(targets, verified_portal_urls=verified)
    if probes:
        report["live_probes"] = probes
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
