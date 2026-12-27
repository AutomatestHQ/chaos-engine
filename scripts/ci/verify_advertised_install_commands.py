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

_R, _D = "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/", "https://docs.automatest.org/"
_F = ("install", "install.sh", "install.ps1")
CANONICAL_VERIFIED_URLS = frozenset(_R + f for f in _F)
PORTAL_GATED_URLS = frozenset(_D + f for f in _F)
ALLOWED_CONTENT_TYPES = frozenset({"text/plain", "text/x-sh", "text/x-shellscript", "application/x-sh", "application/x-shellscript"})
_POSIX_SHEBANGS = frozenset({"#!/bin/sh", "#!/usr/bin/env sh", "#!/usr/bin/env bash", "#!/bin/bash"})
_PM = r"(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)"
_CW = r"(?:curl|wget)"
_HTML_RE = re.compile(r"<!doctype|<html\b|<head\b|<body\b|<\?xml", re.I)
_URL_RE = re.compile(r"""'(https?://(?:''|[^'\r\n])+)'|"(https?://(?:\\.|`.|""(?!")|[^"\\`\r\n])+)"|(https?://[^\s"'|)`]+)""", re.I)
_POSIX_URL_RE = re.compile(r"""'(https?://[^'\r\n]+)'|"(https?://(?:\\.|[^"\\\r\n])+)"|(https?://[^\s"'|)`]+)""", re.I)


def _find_urls(s: str, *, ps: bool = False) -> list[str]:
    pat = _URL_RE if ps else _POSIX_URL_RE
    return [next(g for g in m.groups() if g) for m in pat.finditer(s)]
_CURL_RE = re.compile(rf"(?:^|[\s;&(<\"'])(?:/usr/bin/|/bin/)?{_CW}\b", re.I)
_SH_RE = re.compile(r"^\s*(?:sudo(?:\s+(?:-[ugUhCp]\s+\S+|-(?![ugUhCp]\b)\S+))*\s+)?(?:command\s+)?(?:(?:/usr/bin/|/bin/)?env\s+)?(?:/usr/bin/|/bin/)?(?:ba|z|da|a|k)?sh\b", re.I)
_SH_C_RE = re.compile(r"""(?:^|[\s;&(])(?:sudo(?:\s+(?:-[ugUhCp]\s+\S+|-(?![ugUhCp]\b)\S+))*\s+)?(?:command\s+)?(?:(?:/usr/bin/|/bin/)?env\s+)?(?:/usr/bin/|/bin/)?(?:ba|z|da|a|k)?sh\s+-[a-zA-Z]*c\s+(?:"((?:\\.|[^"\\])*)"|'([^']*)')""", re.I)
_PS_C_RE = re.compile(r"""(?:^|[\s;&(])(?:powershell(?:\.exe)?|pwsh(?:\.exe)?)\s+(?:-\S+\s+)*-(?:c|command)\s+(?:"((?:`.|\\.|""|[^"\\`])*)"|'((?:''|[^'])*)')""", re.I)
_PS_RE = re.compile(rf"(?:^|[\s;&(]){_PM}\b", re.I)
_IEX_RE = re.compile(r"^\s*(?:iex|Invoke-Expression)\b", re.I)
_SB_HEAD_RE = re.compile(rf"scriptblock\]::Create\(\s*\(\s*{_PM}\b", re.I)
_WRAP_RE = re.compile(rf"(?:(?:iex|Invoke-Expression)\s*\(\s*{_PM}\b[^)]*\)|(?:ba|z|da|a|k)?sh\s+<\(\s*{_CW}\b[^)]*\)|(?:ba|z|da|a|k)?sh\s+-c\s+[\"']?\$\(\s*{_CW}\b[^)]*\))", re.I)
_MAX_B = 2_097_152


def _qsplit(s: str, pipe: bool = False, ps: bool = False) -> list[str]:
    out, buf, q, i, n = [], [], "", 0, len(s)
    while i < n:
        ch = s[i]
        if q:
            if (q == '"' and ((not ps and ch == "\\") or (ps and ch == "`")) and i + 1 < n) or (ps and ch == q and i + 1 < n and s[i + 1] == q):
                buf.append(s[i : i + 2]); i += 2; continue
            if ch == q:
                q = ""
        elif not ps and ch == "\\" and i + 1 < n:
            buf.append(s[i : i + 2]); i += 2; continue
        elif ch in ("'", '"'):
            q = ch
        elif (pipe and ch == "|") or (not pipe and (ch == ";" or s[i : i + 2] == "&&")):
            out.append("".join(buf)); buf = []; i += 2 if (not pipe and s[i : i + 2] == "&&") else 1; continue
        buf.append(ch); i += 1
    out.append("".join(buf))
    return out


def _sb_urls(line: str) -> list[str]:
    st, mp, q, i, n = [], {}, "", 0, len(line)
    while i < n:
        ch = line[i]
        if q:
            if (q == '"' and ch == "`" and i + 1 < n) or (ch == q and i + 1 < n and line[i + 1] == q):
                i += 2; continue
            if ch == q:
                q = ""
        elif ch in ("'", '"'):
            q = ch
        elif ch == "(":
            st.append(i)
        elif ch == ")" and st:
            mp[st.pop()] = i
        i += 1
    out, pos = [], 0
    for m in _SB_HEAD_RE.finditer(line):
        if m.start() < pos:
            continue
        first = line.find("(", m.start())
        second = line.find("(", first + 1) if first != -1 else -1
        end = mp.get(second)
        if end is not None and re.match(r"^\s*(?:\.content\s*)?\)", line[end + 1 :], re.I):
            out.extend(_find_urls(line[m.start() : end + 1], ps=True))
            pos = end + 1
    return out


def _line_urls(line: str, _depth: int = 0) -> list[str]:
    out = _sb_urls(line) + [u for m in _WRAP_RE.finditer(line) for u in _find_urls(m.group(0), ps=bool(_IEX_RE.match(m.group(0))))]
    for grp in _qsplit(line):
        segs = _qsplit(grp, True)
        for i, s in enumerate(segs):
            tl = segs[i + 1 :]
            if _CURL_RE.search(s) and any(_SH_RE.match(t) for t in tl):
                out.extend(_find_urls(s))
    for grp in _qsplit(line, ps=True):
        segs = _qsplit(grp, True, ps=True)
        for i, s in enumerate(segs):
            tl = segs[i + 1 :]
            if _PS_RE.search(s) and any(_IEX_RE.match(t) for t in tl):
                out.extend(_find_urls(s, ps=True))
    if _depth < 2:
        for m in _SH_C_RE.finditer(line):
            inner = re.sub(r'\\(["\\$`])', r"\1", m.group(1)) if m.group(1) is not None else m.group(2)
            out.extend(_line_urls(inner, _depth + 1))
        for m in _PS_C_RE.finditer(line):
            if m.group(1) is not None:
                inner = m.group(1).replace('""', '"').replace('`"', '"').replace('\\"', '"')
            else:
                inner = m.group(2).replace("''", "'")
            out.extend(_line_urls(inner, _depth + 1))
    return out


def _join_continuations(text: str) -> list[tuple[int, str]]:
    lines = (text or "").splitlines()
    out: list[tuple[int, str]] = []
    i = 0
    while i < len(lines):
        start_ln = i + 1
        buf = lines[i]
        while i + 1 < len(lines):
            bs = len(buf) - len(buf.rstrip("\\"))
            if (bs % 2 == 1) or (re.search(r"(?:^|\s)`$", buf) is not None):
                buf = buf[:-1] + " " + lines[i + 1].lstrip()
                i += 1
            else:
                break
        out.append((start_ln, buf))
        i += 1
    return out


def extract_advertised_install_urls(text: str) -> list[str]:
    seen: list[str] = []
    for _ln, line in _join_continuations(text):
        for u in (x.rstrip(".,;:") for x in _line_urls(line)):
            if u and u not in seen:
                seen.append(u)
    return seen


def _chk_sha(sha: str, exp: str | None) -> str | None:
    if exp is None:
        return None
    e = exp.strip().lower()
    return None if re.fullmatch(r"[0-9a-f]{64}", e) and sha == e else f"sha256 drift ({sha} != {e!r})"


def validate_script_payload(url: str, body_text: str, content_type: str = "text/plain", *, expected_sha256: str | None = None) -> dict[str, Any]:
    sha, st = hashlib.sha256((body_text or "").encode("utf-8")).hexdigest(), (body_text or "").lstrip("\ufeff").lstrip()
    if not st:
        return {"ok": False, "url": url, "sha256": sha, "problems": ["empty"]}
    pr = []
    is_ps1 = urllib.parse.urlparse(url).path.lower().endswith(".ps1")
    if _HTML_RE.search(st if is_ps1 else st[:512]):
        pr.append("HTML payload")
    if (content_type or "").split(";", 1)[0].strip().lower() not in ALLOWED_CONTENT_TYPES:
        pr.append(f"unsafe Content-Type {content_type!r}")
    if is_ps1:
        if not any(k in st for k in ("$ErrorActionPreference", "ChaosEngine", "Chaos Engine")) or "404 Not Found" in st:
            pr.append("missing PS signature")
    elif st.splitlines()[0].strip() not in _POSIX_SHEBANGS:
        pr.append("missing shebang")
    if err := _chk_sha(sha, expected_sha256):
        pr.append(err)
    return {"ok": not pr, "url": url, "sha256": sha, "problems": pr}


def scan_files_for_unverified_urls(paths: list[Path], *, verified_portal_urls: set[str] | None = None) -> dict[str, Any]:
    allowed, fd, sc = CANONICAL_VERIFIED_URLS | set(verified_portal_urls or ()), [], 0
    for p in paths:
        if not p.is_file():
            continue
        sc += 1
        for ln, line in _join_continuations(p.read_text(encoding="utf-8", errors="replace")):
            for u in (x.rstrip(".,;:") for x in _line_urls(line)):
                if u not in allowed:
                    rsn = "http downgrade" if u.lower().startswith("http://") else "portal URL needs 200+CT+parity (#1320/#1447)" if u in PORTAL_GATED_URLS else "unallowlisted URL"
                    fd.append({"file": str(p), "line": ln, "url": u, "reason": rsn})
    return {"ok": not fd, "scanned_files": sc, "findings": fd}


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
            return {"ok": False, "url": url, "problems": ["non-HTTPS redirect"]}
        st, ct, raw = getattr(resp, "status", 200), resp.headers.get("Content-Type", ""), resp.read(_MAX_B + 1)
    if len(raw) > _MAX_B or st != 200:
        return {"ok": False, "url": url, "problems": [f"bad resp len={len(raw)} st={st}"]}
    res = validate_script_payload(url, raw.decode("utf-8", errors="replace"), content_type=ct)
    res["sha256"] = hashlib.sha256(raw).hexdigest()
    if err := _chk_sha(res["sha256"], expected_sha256):
        res["ok"] = False; res["problems"].append(err)
    return res


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("paths", nargs="*", default=["README.md", "llms.txt", "docs"])
    p.add_argument("--live-probe", action="store_true"); p.add_argument("--check-local-parity", action="store_true")
    a = p.parse_args(argv); verified, probes, root = set(), [], Path(__file__).resolve().parents[2]
    if a.live_probe:
        for u in sorted(CANONICAL_VERIFIED_URLS | PORTAL_GATED_URLS):
            loc = root / urllib.parse.urlparse(u).path.rsplit("/", 1)[-1]
            if a.check_local_parity and not loc.is_file():
                probes.append({"ok": False, "url": u, "problems": [f"missing local file: {loc.name}"]}); continue
            exp = hashlib.sha256(loc.read_bytes()).hexdigest() if a.check_local_parity else None
            try:
                res = probe_live_url(u, expected_sha256=exp)
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False, "url": u, "problems": [str(exc)]}
            probes.append(res)
            if res["ok"] and u in PORTAL_GATED_URLS and exp is not None:
                verified.add(u)
    targets = [q for r in a.paths for q in (sorted(Path(r).rglob("*.md")) if Path(r).is_dir() else ([Path(r)] if Path(r).is_file() else []))]
    rep = scan_files_for_unverified_urls(targets, verified_portal_urls=verified)
    if probes:
        rep["live_probes"] = probes
        if not all(r["ok"] for r in probes if r["url"] in CANONICAL_VERIFIED_URLS):
            rep["ok"] = False
    print(json.dumps(rep, indent=2, sort_keys=True))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
