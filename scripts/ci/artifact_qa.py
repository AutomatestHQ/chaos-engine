#!/usr/bin/env python3
"""Zero-XSD, python3 -I safe, exit-strict artifact & blind-reader spec QA (#1065)."""
from __future__ import annotations

import argparse, json, posixpath, re, sys, urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_XL_ERR = frozenset({"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"})
_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
_ANCHOR_RE = re.compile(r"(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+|\b[0-9a-f]{7,40}\b)")
_VAGUE_RE = re.compile(r"(?i)\b(?:TBD|TODO|FIXME|as discussed earlier|from our chat|per previous message|see above chat)\b")
_STOP = frozenset({"a", "an", "and", "are", "be", "can", "do", "does", "for", "how", "in", "is", "it", "of", "on", "or", "should", "the", "to", "what", "when", "where", "which", "who", "why", "will", "with"})
_loc = lambda t: t.rsplit("}", 1)[-1]


def _zip_safety(zf: zipfile.ZipFile) -> list[str]:
    errs, total = [], 0
    seen_names: set[str] = set()
    for i in zf.infolist():
        n = i.filename
        if n in seen_names:
            errs.append(f"duplicate entry: {n}")
        seen_names.add(n)
        if n.startswith("/") or "\\" in n or ".." in posixpath.normpath(n).split("/"):
            errs.append(f"unsafe path: {n}")
        if (i.external_attr >> 16) & 0o170000 == 0o120000:
            errs.append(f"symlink entry: {n}")
        total += i.file_size
        if i.file_size > 1 << 20 and (i.compress_size == 0 or i.file_size / i.compress_size > 100):
            errs.append(f"zip bomb ratio: {n}")
    if total > 64 << 20:
        errs.append("archive exceeds 64 MiB uncompressed")
    return errs


def _safe_read_member(zf: zipfile.ZipFile, name: str, max_bytes: int = 8 << 20) -> bytes:
    with zf.open(name, "r") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"member exceeds {max_bytes} bytes: {name}")
    return data


def _check_rels(zf: zipfile.ZipFile, names: set[str], r_pfx: str, p_pfx: str) -> list[str]:
    errs, rmap = [], {}
    for rn in sorted(n for n in names if (n == "_rels/.rels" or (n.startswith(r_pfx) and n.endswith(".rels")))):
        base = posixpath.dirname(posixpath.dirname(rn))
        part = posixpath.join(base, posixpath.basename(rn)[:-5]) if base else posixpath.basename(rn)[:-5]
        try:
            root = ET.fromstring(_safe_read_member(zf, rn))
        except (ET.ParseError, ValueError) as exc:
            errs.append(f"{rn}: malformed XML: {exc}")
            continue
        ids = set()
        for el in root:
            if _loc(el.tag) != "Relationship":
                continue
            rid = el.attrib.get("Id", "")
            if rid:
                ids.add(rid)
            tgt = el.attrib.get("Target", "")
            if tgt and el.attrib.get("TargetMode", "").casefold() != "external":
                clean = urllib.parse.unquote(tgt.split("#", 1)[0])
                res = clean.lstrip("/") if clean.startswith("/") else posixpath.normpath(posixpath.join(base, clean))
                if clean and res not in names:
                    errs.append(f"{rn}: dangling rel {rid} -> {res}")
        rmap[part] = ids
    for pn in sorted(n for n in names if n.startswith(p_pfx) and n.endswith(".xml")):
        try:
            root = ET.fromstring(_safe_read_member(zf, pn))
        except (ET.ParseError, ValueError) as exc:
            errs.append(f"{pn}: malformed XML: {exc}")
            continue
        known = rmap.get(pn, set())
        for el in root.iter():
            for attr in (f"{_REL_NS}id", f"{_REL_NS}embed", f"{_REL_NS}link"):
                rid = el.attrib.get(attr)
                if rid and rid not in known:
                    errs.append(f"{pn}: dangling r:id/embed/link {rid!r}")
    return errs


def check_bbox_overlaps(boxes: list[dict[str, Any]]) -> list[str]:
    return [
        f"page {a.get('page')}: overlap {a.get('label', i)} vs {b.get('label', j)}"
        for i, a in enumerate(boxes) for j, b in enumerate(boxes[i + 1 :], i + 1)
        if a.get("page") == b.get("page") and max(float(a["x0"]), float(b["x0"])) < min(float(a["x1"]), float(b["x1"])) and max(float(a["y0"]), float(b["y0"])) < min(float(a["y1"]), float(b["y1"]))
    ]


def check_artifact(path: Path) -> dict[str, Any]:
    p, ext, math_txt = Path(path), Path(path).suffix.lower(), []
    if ext == ".pdf":
        try:
            size = p.stat().st_size
            with p.open("rb") as fh:
                head = fh.read(16)
                fh.seek(max(0, size - 2048))
                tail = fh.read(2048)
        except OSError as exc:
            return {"ok": False, "path": str(p), "kind": "pdf", "errors": [f"unreadable pdf: {exc}"], "math_text": math_txt}
        errs = (["missing %PDF-"] if not head.startswith(b"%PDF-") else []) + (["missing %%EOF"] if b"%%EOF" not in tail else []) + (["missing startxref/xref"] if b"startxref" not in tail and b"xref" not in tail else [])
        return {"ok": not errs, "path": str(p), "kind": "pdf", "errors": errs, "math_text": math_txt}
    if ext not in {".xlsx", ".pptx", ".potx", ".docx"}:
        return {"ok": False, "path": str(p), "kind": "unknown", "errors": [f"unsupported ext: {ext}"], "math_text": math_txt}
    try:
        with zipfile.ZipFile(p, "r") as zf:
            errs, names = _zip_safety(zf), set(zf.namelist())
            if errs:
                return {"ok": False, "path": str(p), "kind": ext[1:], "errors": errs, "math_text": math_txt}
            if ext == ".xlsx":
                errs.extend(_check_rels(zf, names, "xl/", "xl/"))
                for sn in sorted(n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml")):
                    for c in ET.fromstring(_safe_read_member(zf, sn)).iter():
                        if _loc(c.tag) == "c":
                            for ch in c:
                                if _loc(ch.tag) == "v" and ch.text and (c.attrib.get("t") == "e" or ch.text.strip() in _XL_ERR):
                                    errs.append(f"{sn}:{c.attrib.get('r','?')}: formula error {ch.text.strip()!r}")
            elif ext in {".pptx", ".potx"}:
                errs.extend(_check_rels(zf, names, "ppt/", "ppt/slides/"))
                if ext == ".potx" or ("[Content_Types].xml" in names and "presentationml.template.main" in _safe_read_member(zf, "[Content_Types].xml").decode("utf-8", "replace")):
                    errs.append(f"{p.name}: .potx template misuse")
                for sn in sorted(n for n in names if n.startswith("ppt/slides/") and n.endswith(".xml")):
                    stk = [ET.fromstring(_safe_read_member(zf, sn))]
                    while stk:
                        el = stk.pop()
                        loc = _loc(el.tag)
                        if (loc == "m" and (_A14_NS in el.tag or "a14" in el.tag)) or loc in {"oMath", "oMathPara"}:
                            mt = "".join(t.text or "" for t in el.iter() if _loc(t.tag) == "t").strip()
                            math_txt.append(mt)
                            errs.append(f"{sn}: unextracted a14:m/oMath: {mt!r}")
                        else:
                            stk.extend(reversed(list(el)))
            else:
                errs.extend(_check_rels(zf, names, "word/", "word/"))  # #2300: allow <w:zoom/> sans w:percent
                if "word/document.xml" not in names:
                    errs.append("missing word/document.xml")
    except (OSError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        return {"ok": False, "path": str(p), "kind": ext[1:], "errors": [f"invalid artifact: {exc}"], "math_text": math_txt}
    return {"ok": not errs, "path": str(p), "kind": ext[1:], "errors": errs, "math_text": math_txt}


def audit_blind_reader_spec(spec_text: str, questions: list[str], *, endpoint: str | None = None, model: str = "local") -> dict[str, Any]:
    errs = []
    if not spec_text.strip():
        errs.append("empty spec")
    if len(questions) < 5 or any(not str(q).strip() for q in questions):
        errs.append("need >= 5 non-empty questions")
    if not _ANCHOR_RE.search(spec_text):
        errs.append("missing file/SHA anchor")
    errs.extend(f"vague marker@{m.start()}: {m.group(0)!r}" for m in _VAGUE_RE.finditer(spec_text))
    spec_words = set(re.findall(r"[a-z0-9_]+", spec_text.casefold()))
    uncov = [str(q) for q in questions if (tks := [t for t in re.findall(r"[a-z0-9_]+", str(q).casefold()) if len(t) >= 3 and t not in _STOP]) and not any(t in spec_words for t in tks)]
    if uncov:
        errs.append(f"uncovered questions ({len(uncov)}): {uncov[0]!r}")
    if endpoint and not errs:
        u = urllib.parse.urlparse(endpoint)
        if u.scheme not in {"http", "https"} or u.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError(f"blind-reader endpoint must be loopback: {endpoint!r}")
        class _NoRedir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl): return None
        opener = urllib.request.build_opener(_NoRedir)
        body = {"model": model, "temperature": 0, "messages": [{"role": "system", "content": "Reply PASS or MISSING: <gap>."}, {"role": "user", "content": f"SPEC:\n{spec_text}\n\nQUESTIONS:\n" + "\n".join(questions)}]}
        req = urllib.request.Request(endpoint.rstrip("/") + "/chat/completions", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with opener.open(req, timeout=30) as resp:  # nosec B310
            raw = resp.read(1 << 20)
        reply = str((((json.loads(raw.decode("utf-8")).get("choices") or [{}])[0]).get("message") or {}).get("content") or "").strip()
        if not reply or not reply.upper().startswith("PASS") or any(w in reply.upper() for w in ("MISSING", "UNSTATED", "FAIL")):
            errs.append(f"blind-reader gap: {reply[:200] or 'empty response'}")
    return {"ok": not errs, "errors": errs, "uncovered_questions": uncov}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "blind-reader":
        ap = argparse.ArgumentParser(prog="artifact_qa.py blind-reader")
        ap.add_argument("--spec", type=Path, required=True)
        ap.add_argument("--questions", type=Path, required=True)
        ap.add_argument("--endpoint", default=None)
        ap.add_argument("--model", default="local")
        ap.add_argument("--json", action="store_true")
        ns = ap.parse_args(args[1:])
        res = audit_blind_reader_spec(ns.spec.read_text(encoding="utf-8"), json.loads(ns.questions.read_text(encoding="utf-8")), endpoint=ns.endpoint, model=ns.model)
        print(json.dumps(res) if ns.json or not res["ok"] else "PASS")
        return 0 if res["ok"] else 1
    if args and args[0] == "bboxes":
        ap = argparse.ArgumentParser(prog="artifact_qa.py bboxes")
        ap.add_argument("--file", type=Path, required=True)
        ns = ap.parse_args(args[1:])
        errs = check_bbox_overlaps(json.loads(ns.file.read_text(encoding="utf-8")))
        print(json.dumps({"ok": not errs, "errors": errs}))
        return 0 if not errs else 1
    ap = argparse.ArgumentParser(prog="artifact_qa.py")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(args)
    res = [check_artifact(f) for f in ns.files]
    ok = all(r["ok"] for r in res)
    if ns.json or not ok:
        print(json.dumps(res if len(res) > 1 else res[0]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
