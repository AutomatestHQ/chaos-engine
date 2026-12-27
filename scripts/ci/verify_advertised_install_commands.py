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

INSTALL_PIPELINE_RE = re.compile(
    r"(?:curl\s+[^\n|]*?(?P<curl_url>https://[^\s\"'|]+)\s*\|\s*(?:sh|bash))"
    r"|(?:irm\s+[\"']?(?P<irm_url>https://[^\s\"')]+)[\"']?\s*\|\s*iex)"
    r"|(?:scriptblock\]::Create\(\(\s*irm\s+[\"']?(?P<sb_url>https://[^\s\"')]+)[\"']?\s*\)\))"
)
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
HTML_ERROR_PREFIXES = ("<!doctype", "<html", "<head", "<body", "<?xml")
_POSIX_SHEBANGS = ("#!/bin/sh", "#!/usr/bin/env sh", "#!/usr/bin/env bash", "#!/bin/bash")


def extract_advertised_install_urls(text: str) -> list[str]:
    seen: list[str] = []
    for m in INSTALL_PIPELINE_RE.finditer(text or ""):
        u = (m.group("curl_url") or m.group("irm_url") or m.group("sb_url") or "").strip()
        if u and u not in seen:
            seen.append(u)
    return seen


def validate_script_payload(url: str, body_text: str, content_type: str = "text/plain", *, expected_sha256: str | None = None) -> dict[str, Any]:
    probs: list[str] = []
    sha = hashlib.sha256((body_text or "").encode("utf-8")).hexdigest()
    st = (body_text or "").lstrip("\ufeff").lstrip()
    if not st:
        return {"ok": False, "url": url, "sha256": sha, "problems": [f"{url}: empty payload"]}
    if st[:32].lower().startswith(HTML_ERROR_PREFIXES):
        probs.append(f"{url}: HTML payload")
    ct = (content_type or "").lower()
    if "text/html" in ct or "application/octet-stream" in ct:
        probs.append(f"{url}: unsafe Content-Type {content_type!r}")
    if url.endswith(".ps1"):
        if not any(k in st for k in ("$ErrorActionPreference", "ChaosEngine", "Chaos Engine")):
            probs.append(f"{url}: missing PowerShell signature")
    elif not st.startswith(_POSIX_SHEBANGS):
        probs.append(f"{url}: missing POSIX/bash shebang")
    if expected_sha256 and sha != expected_sha256.strip().lower():
        probs.append(f"{url}: sha256 drift ({sha} != {expected_sha256.strip().lower()})")
    return {"ok": not probs, "url": url, "sha256": sha, "problems": probs}


def scan_files_for_unverified_urls(paths: list[Path], *, verified_portal_urls: set[str] | None = None) -> dict[str, Any]:
    allowed = set(CANONICAL_VERIFIED_URLS) | set(verified_portal_urls or ())
    findings, scanned = [], 0
    for path in paths:
        if not path.is_file():
            continue
        scanned += 1
        for ln, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for u in extract_advertised_install_urls(line):
                if u not in allowed:
                    reason = "portal URL needs live 200 + safe Content-Type + parity (#1320/shafthq.github.io#1447)" if u in PORTAL_GATED_URLS else "unallowlisted install URL"
                    findings.append({"file": str(path), "line": ln, "url": u, "reason": reason})
    return {"ok": not findings, "scanned_files": scanned, "findings": findings}


def probe_live_url(url: str, timeout_s: float = 10.0, *, expected_sha256: str | None = None) -> dict[str, Any]:
    if urllib.parse.urlparse(url).scheme != "https":
        return {"ok": False, "url": url, "problems": ["non-HTTPS install URL rejected"]}
    req = urllib.request.Request(url, headers={"User-Agent": "ChaosEngine-InstallUrlVerifier/2.0"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # nosec B310 - HTTPS-only allowlisted probe
        final = resp.geturl() or url
        if urllib.parse.urlparse(final).scheme != "https":
            return {"ok": False, "url": url, "problems": [f"non-HTTPS redirect: {final}"]}
        status, ctype, raw = getattr(resp, "status", 200), resp.headers.get("Content-Type", ""), resp.read(2_097_152)
    if status != 200:
        return {"ok": False, "url": url, "problems": [f"HTTP {status} != 200"]}
    res = validate_script_payload(url, raw.decode("utf-8", errors="replace"), content_type=ctype)
    res["sha256"] = hashlib.sha256(raw).hexdigest()
    if expected_sha256 and res["sha256"] != expected_sha256.strip().lower():
        res["ok"] = False
        res["problems"].append(f"{url}: sha256 drift ({res['sha256']} != {expected_sha256.strip().lower()})")
    return res


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Verify advertised Chaos Engine install URLs.")
    p.add_argument("paths", nargs="*", default=["README.md", "llms.txt", "docs"])
    p.add_argument("--live-probe", action="store_true")
    p.add_argument("--check-local-parity", action="store_true")
    args = p.parse_args(argv)
    verified, probes = set(), []
    if args.live_probe:
        root = Path(__file__).resolve().parents[2]
        for u in sorted(CANONICAL_VERIFIED_URLS | PORTAL_GATED_URLS):
            loc = root / urllib.parse.urlparse(u).path.rsplit("/", 1)[-1]
            exp = hashlib.sha256(loc.read_bytes()).hexdigest() if args.check_local_parity and loc.is_file() else None
            try:
                res = probe_live_url(u, expected_sha256=exp)
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False, "url": u, "problems": [str(exc)]}
            probes.append(res)
            if res["ok"] and u in PORTAL_GATED_URLS:
                verified.add(u)
    targets = [q for r in args.paths for q in (sorted(Path(r).rglob("*.md")) if Path(r).is_dir() else ([Path(r)] if Path(r).is_file() else []))]
    report = scan_files_for_unverified_urls(targets, verified_portal_urls=verified)
    if probes:
        report["live_probes"] = probes
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
