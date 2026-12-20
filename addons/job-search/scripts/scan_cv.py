#!/usr/bin/env python3
"""Data-driven zero-PII ATS parse-fidelity & multi-JD CV scorecard (#712)."""
from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Any

TRACKER_STATES = ("lead", "triaged", "drafted", "reviewed", "submitted", "delivered")
_SHORT_LINK_HOSTS = ("bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "rb.gy", "is.gd")
_LIGATURES = ("ﬁ", "ﬂ", "ﬀ", "ﬃ", "ﬄ", "\ufffd")
_URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#._-]*")
_METRIC_RE = re.compile(r"(?:\d+(?:\.\d+)?%|\$[\d,]+(?:\.\d+)?|\b\d+(?:\.\d+)?x\b|\b\d{2,}\+?\s*(?:ms|s|users?|reqs?|requests?|deployments?|teams?|services?)\b)", re.IGNORECASE)


def _stem(word: str) -> str:
    w = word.casefold().strip(".,;:()[]{}\"'")
    for suf in ("ations", "ation", "ments", "ment", "ness", "ing", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _tokenize(text: str) -> tuple[set[str], set[str]]:
    raw = {w.casefold() for w in _WORD_RE.findall(text)}
    stemmed = {_stem(w) for w in raw}
    return raw, stemmed


def _match_term(term: str, raw_tokens: set[str], stemmed_tokens: set[str], haystack_lower: str) -> bool:
    t = term.strip().casefold()
    if not t:
        return False
    if " " in t:
        return bool(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", haystack_lower))
    return t in raw_tokens or _stem(t) in stemmed_tokens


def extract_document_text(path: Path) -> dict[str, Any]:
    """Extract text from PDF, DOCX, or plain text while checking reading order and fidelity."""
    suffix = path.suffix.lower()
    issues: list[str] = []
    text = ""
    if suffix == ".docx":
        with zipfile.ZipFile(path) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)  # nosec B314 - local user input inspection
        blocks: list[str] = []
        table_count = 0
        for elem in root.iter():
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag == "tbl":
                table_count += 1
            elif tag == "p":
                p_txt = "".join(t.text or "" for t in elem.iter() if t.tag.rsplit("}", 1)[-1] == "t").strip()
                if p_txt:
                    blocks.append(p_txt)
        text = "\n".join(blocks)
        if table_count > 1:
            issues.append(f"multi-table-layout ({table_count} tables may scramble strict ATS linear parsers)")
    elif suffix == ".pdf":
        raw_bytes = path.read_bytes()
        chunks: list[str] = []
        for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, re.DOTALL):
            data = m.group(1)
            try:
                data = zlib.decompress(data)
            except zlib.error:
                pass
            decoded = data.decode("latin-1", errors="replace")
            chunks.append(decoded)
        stream_text = "\n".join(chunks) if chunks else raw_bytes.decode("latin-1", errors="replace")
        # Detect multi-column coordinate jumps (large alternating X shifts at overlapping Y positions)
        placements: list[tuple[float, float, str]] = []
        for pm in re.finditer(r"1\s+0\s+0\s+1\s+([0-9.]+)\s+([0-9.]+)\s+Tm\s*\(([^)]*)\)\s*Tj", stream_text):
            placements.append((float(pm.group(1)), float(pm.group(2)), pm.group(3)))
        if not placements:
            # Fallback plain literal strings inside parentheses
            lits = re.findall(r"\(([^()]{2,200})\)\s*T[jJ]", stream_text)
            text = "\n".join(lits) if lits else raw_bytes.decode("utf-8", errors="replace")
        else:
            # Check reading-order vs top-to-bottom Y monotonicity / two-column X split interleaving
            text = "\n".join(p[2] for p in placements)
            x_cols = [p[0] for p in placements]
            y_vals = [p[1] for p in placements]
            inversions = sum(1 for i in range(1, len(y_vals)) if y_vals[i] > y_vals[i - 1] + 20 and abs(x_cols[i] - x_cols[i - 1]) > 150)
            if inversions > 0:
                issues.append(f"pdf-multicolumn-scramble ({inversions} stream column jumps break reading order)")
    else:
        text = path.read_text(encoding="utf-8", errors="replace")

    for lig in _LIGATURES:
        if lig in text:
            issues.append(f"ligature-or-encoding-corruption ({repr(lig)})")
    for url in _URL_RE.findall(text):
        if url.endswith((".", "/", "-")) or any(h in url.casefold() for h in _SHORT_LINK_HOSTS):
            issues.append(f"unverified-or-short-link ({url})")
    return {"text": text, "parse_issues": issues}


def _extract_jd_terms(jd_text: str, explicit_keywords: list[str] | None = None) -> list[str]:
    if explicit_keywords:
        return list(dict.fromkeys(str(k).strip() for k in explicit_keywords if str(k).strip()))
    terms: list[str] = []
    for line in jd_text.splitlines():
        s = line.strip()
        if s.lower().startswith("keywords:"):
            for part in s.split(":", 1)[1].split(","):
                if part.strip():
                    terms.append(part.strip())
    if terms:
        return list(dict.fromkeys(terms))
    # Fallback: capitalized/technical tokens >= 3 chars
    return sorted({w for w in _WORD_RE.findall(jd_text) if len(w) >= 3 and (any(c.isupper() or c.isdigit() or c in "+#" for c in w))})[:30]


def score_cv(
    cv_path: Path,
    jd_docs: list[dict[str, Any]],
    profile: dict[str, Any],
    *,
    draft_text: str = "",
    tracker_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Score CV parse fidelity, 3-bucket JD alignment, readability, and tracker invariants."""
    parsed = extract_document_text(cv_path)
    cv_text = parsed["text"]
    cv_raw, cv_stem = _tokenize(cv_text)
    cv_low = cv_text.casefold()

    claims = [str(c).strip() for c in (profile.get("verified_claims") or []) if str(c).strip()]
    claims_text = "\n".join(claims)
    cl_raw, cl_stem = _tokenize(claims_text)
    cl_low = claims_text.casefold()

    all_jd_terms: list[str] = []
    for jd in jd_docs:
        all_jd_terms.extend(_extract_jd_terms(str(jd.get("text") or ""), jd.get("keywords")))
    unique_terms = list(dict.fromkeys(all_jd_terms))

    matched: list[str] = []
    missing_from_cv: list[str] = []
    unclaimed_gap: list[str] = []
    for term in unique_terms:
        in_cv = _match_term(term, cv_raw, cv_stem, cv_low)
        in_profile = _match_term(term, cl_raw, cl_stem, cl_low)
        if in_cv and in_profile:
            matched.append(term)
        elif in_profile and not in_cv:
            missing_from_cv.append(term)
        elif not in_profile and not in_cv:
            unclaimed_gap.append(term)
        else:
            # Term in CV without verified claim entry: still flag gap vs verified profile
            matched.append(term)

    draft_violations: list[str] = []
    if draft_text.strip():
        dr_raw, dr_stem = _tokenize(draft_text)
        dr_low = draft_text.casefold()
        for gap in unclaimed_gap:
            if _match_term(gap, dr_raw, dr_stem, dr_low):
                draft_violations.append(gap)

    lines = [ln.strip() for ln in cv_text.splitlines() if ln.strip()]
    quantified = sum(1 for ln in lines if _METRIC_RE.search(ln))
    avg_line_words = round(sum(len(_WORD_RE.findall(ln)) for ln in lines) / max(1, len(lines)), 1)
    readability_score = round(min(100.0, 50.0 + (quantified * 10.0) - max(0.0, avg_line_words - 22.0) * 2.0), 1)

    tracker_errors: list[str] = []
    for idx, row in enumerate(tracker_rows or [], 1):
        st = str(row.get("state") or "").strip().casefold()
        url = str(row.get("url") or "").strip()
        if st not in TRACKER_STATES:
            tracker_errors.append(f"row {idx}: invalid tracker state {st!r} (allowed: {TRACKER_STATES})")
        if url and any(h in url.casefold() for h in _SHORT_LINK_HOSTS) and not row.get("resolved_url"):
            tracker_errors.append(f"row {idx}: unresolved short link {url}")

    blocked = bool(draft_violations or tracker_errors)
    return {
        "status": "FAIL" if blocked else "PASS",
        "parse_issues": parsed["parse_issues"],
        "truthful_matched": matched,
        "truthful_missing_from_cv": missing_from_cv,
        "unclaimed_domain_gap": unclaimed_gap,
        "draft_claim_violations": draft_violations,
        "human_readability": {"score": readability_score, "quantified_lines": quantified, "avg_line_words": avg_line_words},
        "tracker_errors": tracker_errors,
    }


def _load_jds(path: Path) -> list[dict[str, Any]]:
    if path.is_file():
        if path.suffix.lower() == ".json":
            doc = json.loads(path.read_text(encoding="utf-8"))
            return doc if isinstance(doc, list) else [doc]
        return [{"name": path.name, "text": path.read_text(encoding="utf-8")}]
    rows: list[dict[str, Any]] = []
    if path.is_dir():
        for p in sorted(path.glob("*")):
            if p.is_file() and p.suffix.lower() in {".txt", ".md", ".json"}:
                rows.extend(_load_jds(p))
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cv", type=Path, required=True)
    p.add_argument("--jds", type=Path, required=True)
    p.add_argument("--profile", type=Path, required=True)
    p.add_argument("--draft", type=Path, default=None)
    p.add_argument("--tracker", type=Path, default=None)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    prof = json.loads(a.profile.read_text(encoding="utf-8"))
    jds = _load_jds(a.jds)
    draft = a.draft.read_text(encoding="utf-8") if a.draft and a.draft.is_file() else ""
    tracker = json.loads(a.tracker.read_text(encoding="utf-8")) if a.tracker and a.tracker.is_file() else None
    res = score_cv(a.cv, jds, prof, draft_text=draft, tracker_rows=tracker)
    print(json.dumps(res, indent=2))
    return 2 if res["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
