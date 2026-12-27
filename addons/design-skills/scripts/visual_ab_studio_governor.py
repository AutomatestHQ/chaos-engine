#!/usr/bin/env python3
"""Visual A/B Picker Studio governor (+0 B L1)."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
from pathlib import Path
import re
import struct
from typing import Any

WOFF2_SIGNATURE = 0x774F4632
WOFF2_HEADER_SIZE = 48
ALLOWED_ASPECTS = frozenset({"16:9", "9:16", "4:3", "1:1"})
FORBIDDEN_DISPLAY_CODEPOINTS = {0x2014: "U+2014 (HB5)", 0xFFFD: "U+FFFD"}
EXTERNAL_ASSET_RE = re.compile(
    r"""(?:(?:src|href|data|poster|xlink:href|action)\s*=\s*["']?\s*|srcset\s*=\s*["'][^"']*|srcset\s*=\s*|@import\s+(?:url\(\s*)?["']?\s*|\b(?:url|image-set)\(\s*["']?\s*|\bfetch\s*\(\s*["'`]\s*)(?:https?:)?//""",
    re.I,
)
UNSAFE_STAGE_RE = re.compile(r"<\s*(?:script|iframe|object|embed|base|meta|form)\b|\bon[a-z]+\s*=|javascript\s*:", re.I)
_AUDIT_TAG_RE = re.compile(r"<\s*(?:iframe|object|embed|base|form)\b|javascript\s*:", re.I)
_OWN_ONCLICK_RE = re.compile(r'\bonclick="(?:selectPick\(\d+,\'[1-7][AB]\'\)|openZoom\(\'[1-7][AB]\',this\.dataset\.label\)|toggleMotion\(\)|copyBallot\(\)|if\(event\.target===this\)closeZoom\(\)|closeZoom\(\))"(?=[ >])')
BALLOT_ITEM_RE = re.compile(r"\bPair\s+(?P<num>\d+)\s*(?:\((?P<axis>[^()\r\n]+)\))?\s*:\s*(?P<pnum>\d+)?(?P<side>[ABab])\b")
_BALLOT_ITEM_SRC = r"Pair\s+\d+\s*(?:\([^()\r\n]+\))?\s*:\s*\d*[ABab]"
_BALLOT_FULL_RE = re.compile(rf"^\s*{_BALLOT_ITEM_SRC}(?:\s*,\s*{_BALLOT_ITEM_SRC})*\s*$")
CAMEL_PRODUCT_BANS = {
    "ChaosEngine": "Chaos Engine", "ChaosControl": "Chaos Control", "ChaosTerminal": "Chaos Terminal",
    "ChaosCut": "Chaos Cut", "ChaosHub": "Chaos Hub", "ShaftEngine": "SHAFT Engine",
}
_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6,8}\b")
_CSS = (
    ":root{--ac:__A__}*{box-sizing:border-box}body{margin:0;background:#07111E;color:#fff;font:16px/1.5 system-ui,sans-serif}"
    ".t{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;padding:12px 16px;border-bottom:1px solid #526378}"
    ".t h1,h3{margin:0;font-size:1rem}.r{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.sp{justify-content:space-between}"
    "button{cursor:pointer;border:1px solid #526378;background:#0F172A;color:#fff;padding:6px 10px;border-radius:6px}"
    "button.active-pick,button.p{background:var(--ac);border-color:#fff}main{padding:16px;display:grid;gap:16px}"
    ".pr,.bb,.zc{border:1px solid #526378;border-radius:8px;padding:14px;background:#0F172A}"
    ".gr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}@media(max-width:900px){.gr{grid-template-columns:1fr}}"
    ".ab-option{border:1px solid #526378;border-radius:8px;overflow:hidden;background:#0B1626}"
    ".ab-option.selected{border-color:var(--ac)}.ab-stage-wrap{width:100%;aspect-ratio: 16 / 9;background:#050C16;overflow:hidden}"
    ".ab-stage{width:100%;height:100%}.mt{padding:10px}.bd{background:#00335C;padding:2px 6px;border-radius:4px;font-size:.8rem}"
    "body.mp *{animation-play-state:paused!important;transition:none!important}"
    "@media (prefers-reduced-motion: reduce){*{animation-duration:.001ms!important;transition-duration:.001ms!important}}"
    ".zm{display:none;position:fixed;inset:0;background:#050C16eb;padding:18px;align-items:center;justify-content:center;overflow:auto}.zm.open{display:flex}"
    ".zc{width:min(1200px,96vw);max-height:94vh;display:flex;flex-direction:column;gap:8px}#zs{width:100%;height:auto;max-height:78vh;margin:0 auto}"
)
_JS = (
    "const P={},$=i=>document.getElementById(i),rb=()=>PAIRS.map(p=>`Pair ${p.num} (${p.axis}): ${P[p.num]||p.num+'?'}`).join(', ');"
    "function selectPick(n,c){P[n]=c;document.querySelectorAll(`.ab-option[data-pair='${n}']`).forEach(e=>e.classList.toggle('selected',e.dataset.pick===c));"
    "document.querySelectorAll(`.btn-pick[data-pair='${n}']`).forEach(b=>b.classList.toggle('active-pick',b.dataset.pick===c));$(`st-${n}`).textContent=c;$('bo').textContent=rb();}"
    "function toggleMotion(){$('bm').textContent=document.body.classList.toggle('mp')?'Resume':'Pause';}"
    "function openZoom(c,l){const s=$(`sg-${c}`),d=$('zs');d.innerHTML='';if(s){const ar=s.parentElement.style.aspectRatio||'16 / 9';d.style.aspectRatio=ar;const m=ar.match(/(\\d+)\\s*\\/\\s*(\\d+)/);d.style.maxWidth=m?`min(100%, calc(78vh * ${m[1]} / ${m[2]}))`:'100%';const x=s.cloneNode(true);x.removeAttribute('id');d.appendChild(x);}$('zt').textContent=`${c} - ${l}`;$('zm').classList.add('open');}"
    "function closeZoom(){$('zm').classList.remove('open');$('zs').innerHTML='';}addEventListener('keydown',e=>e.key==='Escape'&&closeZoom());"
    "async function copyBallot(){const t=rb();try{if(!navigator.clipboard?.writeText)throw 0;await navigator.clipboard.writeText(t);$('bo').textContent=`Copied: ${t}`;}catch{$('bo').textContent=`Copy manually: ${t}`;}}"
)


def _u128(b: bytes, p: int) -> tuple[int, int] | None:
    a = 0
    for i in range(5):
        if p >= len(b):
            return None
        x = b[p]; p += 1
        if (i == 0 and x == 0x80) or (a & 0xFE000000):
            return None
        a = (a << 7) | (x & 0x7F)
        if not (x & 0x80):
            return a, p
    return None


def verify_woff2_ots_header_and_sha256(font_bytes: bytes, *, expected_sha256: str | None = None) -> dict[str, Any]:
    n, sha, pr = len(font_bytes), hashlib.sha256(font_bytes).hexdigest(), []
    if expected_sha256 is not None and sha != expected_sha256.strip().lower():
        pr.append(f"sha256 mismatch: {sha}")
    if n < WOFF2_HEADER_SIZE:
        return {"ok": False, "bytes": n, "sha256": sha, "problems": [*pr, f"truncated: {n} < 48"]}
    sig, flav, decl, ntab, resv, sfnt, comp, _mj, _mn, mo, ml, moo, po, pl = struct.unpack(">IIIHHIIHHIIIII", font_bytes[:48])
    pr += [m for c, m in ((sig != WOFF2_SIGNATURE, f"bad sig: {sig:#x}"), (resv, f"reserved: {resv}"), (decl != n, f"length {decl}!={n}"), (ntab <= 0, "numTables<=0")) if c]
    pos = 48
    for _ in range(max(ntab, 0)):
        if pos >= n:
            pr.append("dir trunc"); break
        fl = font_bytes[pos]; pos += 1; ti, xf = fl & 0x3F, (fl >> 6) & 3
        if ti == 0x3F:
            if pos + 4 > n:
                pr.append("tag trunc"); break
            pos += 4
        r = _u128(font_bytes, pos)
        if not r:
            pr.append("bad origLen"); break
        pos = r[1]
        if (ti in (10, 11) and xf == 0) or (ti not in (10, 11) and xf != 0):
            r = _u128(font_bytes, pos)
            if not r:
                pr.append("bad xfLen"); break
            pos = r[1]
    de = pos
    if comp <= 0 or de + comp > n:
        pr.append(f"stream bounds ({n})")
    if sfnt < max(1, 12 + 16 * ntab) or sfnt < comp:
        pr.append(f"bad sfntSize: {sfnt}")
    bl = [(de, de + max(comp, 0))]
    for off, ln, o, lb in ((mo, ml, moo, "meta"), (po, pl, None, "priv")):
        if not off:
            if ln or o:
                pr.append(f"{lb} off=0")
        elif ln <= 0 or (o is not None and o <= 0) or off < de or off + ln > n:
            pr.append(f"{lb} bounds")
        else:
            bl.append((off, off + ln))
    end = de
    for s, e in sorted(bl):
        if s < end:
            pr.append("overlap")
        end = max(end, e)
    if n - end > 3:
        pr.append(f"trailing: {n - end}")
    return {"ok": not pr, "bytes": n, "declared_length": decl, "num_tables": ntab, "flavor": f"0x{flav:08x}", "sha256": sha, "problems": pr}


def verify_glyph_coverage_hb5(texts: list[str]) -> dict[str, Any]:
    v = [{"text_index": i, "offset": p, "codepoint": f"U+{ord(c):04X}", "reason": FORBIDDEN_DISPLAY_CODEPOINTS.get(ord(c), "ctrl")} for i, t in enumerate(texts) for p, c in enumerate(str(t)) if ord(c) in FORBIDDEN_DISPLAY_CODEPOINTS or (ord(c) < 32 and c not in "\n\t")]
    return {"ok": not v, "violations": v}


def validate_caliber_brand_isolation(product_line: str, hex_tokens: list[str], visible_copy: list[str] | None = None) -> dict[str, Any]:
    ln, hx, pr = product_line.strip().lower(), {h.strip().upper()[:7] for h in hex_tokens if str(h).strip()}, []
    if ln.startswith("chaos") and "#005596" in hx:
        pr.append("#005596 forbidden in Chaos")
    elif ln.startswith("shaft") and "#C4162A" in hx:
        pr.append("#C4162A forbidden in SHAFT")
    elif not ln.startswith(("chaos", "shaft")) and ln != "automatest":
        pr.append(f"bad product_line {product_line!r}")
    for t in visible_copy or []:
        pr += [f"use {c!r} not {b!r}" for b, c in CAMEL_PRODUCT_BANS.items() if re.search(rf"\b{b}\b", t)]
    return {"ok": not pr, "product_line": ln, "problems": pr}


def lint_ab_pair_spec(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(pairs, list) or not 2 <= len(pairs) <= 7:
        return {"ok": False, "pair_count": len(pairs) if isinstance(pairs, list) else 0, "problems": ["need 2..7 pairs"]}
    pr, ids, axes, cp = [], set(), set(), []
    for i, p in enumerate(pairs, 1):
        if not isinstance(p, dict):
            pr.append(f"pair[{i}]: not dict"); continue
        pid, ax, asp = str(p.get("id") or f"pair-{i}").strip(), str(p.get("axis") or "").strip(), str(p.get("aspect_ratio") or "16:9").strip()
        if pid in ids:
            pr.append(f"dup id: {pid}")
        ids.add(pid)
        if not ax or any(ch in ax for ch in "()\r\n") or ax.casefold() in axes:
            pr.append(f"{pid}: bad axis")
        axes.add(ax.casefold()); cp += [ax, str(p.get("question") or "")]
        if asp not in ALLOWED_ASPECTS:
            pr.append(f"{pid}: bad aspect")
        for sd in ("option_a", "option_b"):
            o = p.get(sd)
            if not isinstance(o, dict):
                pr.append(f"{pid}: missing {sd}"); continue
            t, r, st = (str(o.get(k) or "").strip() for k in ("title", "rationale", "stage_html"))
            if not (t and r and st):
                pr.append(f"{pid}.{sd}: empty")
            if UNSAFE_STAGE_RE.search(html.unescape(st)):
                pr.append(f"{pid}.{sd}: unsafe stage_html")
            cp += [t, r, re.sub(r"<[^>]+>", " ", st)]
    pr += [f"HB5[{v['text_index']}+{v['offset']}]: {v['reason']}" for v in verify_glyph_coverage_hb5(cp)["violations"]]
    return {"ok": not pr, "pair_count": len(pairs), "problems": pr}


def format_owner_ab_ballot(pairs: list[dict[str, Any]], picks: dict[int, str]) -> str:
    out = []
    for i, p in enumerate(pairs, 1):
        if i not in picks:
            raise ValueError(f"Missing Pair {i}")
        s = str(picks[i]).strip().upper()
        s = s[len(str(i)):] if s.startswith(str(i)) else s
        if s not in ("A", "B"):
            raise ValueError(f"Bad pick Pair {i}")
        out.append(f"Pair {i} ({str(p.get('axis') or f'Axis {i}').strip()}): {i}{s}")
    return ", ".join(out)


def parse_owner_ab_ballot(ballot_text: str) -> dict[int, str]:
    raw = str(ballot_text or "")
    if "->" in raw:
        body = raw.split("->", 1)[1]
        if "->" in body:
            raise ValueError("Ambiguous ballot prefix")
    else:
        body = raw
    if not body.strip() or not _BALLOT_FULL_RE.match(body):
        raise ValueError("Malformed ballot syntax")
    pd: dict[int, str] = {}
    for m in BALLOT_ITEM_RE.finditer(body):
        n, pn, sd = int(m.group("num")), m.group("pnum"), m.group("side").upper()
        if n < 1 or (pn is not None and int(pn) != n) or n in pd:
            raise ValueError(f"Bad ballot Pair {n}")
        pd[n] = f"{n}{sd}"
    if not pd:
        raise ValueError("No valid Pair picks")
    return dict(sorted(pd.items()))


def render_visual_ab_studio_html(spec: dict[str, Any]) -> str:
    ti, ln, ps = str(spec.get("title") or "Visual A/B Decision Studio").strip(), str(spec.get("product_line") or "chaos-engine").strip(), list(spec.get("pairs") or [])
    if not lint_ab_pair_spec(ps)["ok"]:
        raise ValueError("lint failed")
    if not verify_glyph_coverage_hb5([ti])["ok"]:
        raise ValueError("HB5 title")
    ac = "#005596" if ln.lower().startswith("shaft") else "#C4162A"
    if not validate_caliber_brand_isolation(ln, list(spec.get("palette_tokens") or ["#07111E", "#00335C", ac, "#FFFFFF"]), [ti])["ok"]:
        raise ValueError("brand failed")
    cards, meta = [], []
    for i, p in enumerate(ps, 1):
        ax, asp = str(p["axis"]).strip(), str(p.get("aspect_ratio") or "16:9").strip()
        ws = "" if asp == "16:9" else f' style="aspect-ratio: {asp.replace(":", " / ")}"'
        meta.append({"num": i, "axis": ax})
        opts = []
        for lt, key in (("A", "option_a"), ("B", "option_b")):
            o = p[key]; ot, orat, st, cd = html.escape(str(o["title"]).strip()), html.escape(str(o["rationale"]).strip()), str(o["stage_html"]).strip(), f"{i}{lt}"
            opts.append(f'<article class="ab-option" data-pair="{i}" data-pick="{cd}"><div class="ab-stage-wrap"{ws}><div class="ab-stage" id="sg-{cd}">{st}</div></div><div class="mt"><div class="r"><span class="bd">{cd}</span><h3>{ot}</h3></div><p>{orat}</p><div class="r"><button type="button" class="btn-pick" data-pair="{i}" data-pick="{cd}" onclick="selectPick({i},\'{cd}\')">Select {lt}</button><button type="button" data-label="{ot}" onclick="openZoom(\'{cd}\',this.dataset.label)">Zoom</button></div></div></article>')
        cards.append(f'<section class="pr"><header class="r sp"><div><span>PAIR {i} · {html.escape(ax)}</span><h2>{html.escape(str(p.get("question") or ax))}</h2></div><span id="st-{i}">-</span></header><div class="gr">{"".join(opts)}</div></section>')
    mj, et = json.dumps(meta, ensure_ascii=False).replace("<", "\\u003c"), html.escape(ti)
    csp = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:"
    out = (
        f'<!DOCTYPE html><html lang="en" data-geometry="caliber-v1"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{csp}"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{et}</title><style>{_CSS.replace("__A__", ac)}</style></head>'
        f'<body><header class="t"><h1>{et}</h1><div class="r"><button type="button" id="bm" onclick="toggleMotion()">Pause</button><button type="button" class="p" onclick="copyBallot()">Copy</button></div></header>'
        f'<main>{"".join(cards)}<section class="bb r sp"><code id="bo">-</code><button type="button" class="p" onclick="copyBallot()">Copy</button></section></main>'
        f'<div class="zm" id="zm" onclick="if(event.target===this)closeZoom()"><div class="zc"><div class="r sp"><strong id="zt"></strong><button type="button" onclick="closeZoom()">Close</button></div><div class="ab-stage-wrap" id="zs"></div></div></div><script>const PAIRS={mj};{_JS}</script></body></html>\n'
    )
    au = audit_visual_ab_studio_html(out, product_line=ln)
    if not au["ok"]:
        raise ValueError(f"audit failed: {au['problems']}")
    return out


def audit_visual_ab_studio_html(html_text: str, *, product_line: str = "chaos-engine") -> dict[str, Any]:
    un = html.unescape(html_text)
    st = _OWN_ONCLICK_RE.sub(" ", un.replace(">", "> "))
    pr = [m for c, m in (
        ('data-geometry="caliber-v1"' not in html_text, "missing caliber-v1"),
        (bool(EXTERNAL_ASSET_RE.search(un)), "external CDN"),
        ("prefers-reduced-motion: reduce" not in html_text, "missing reduced-motion"),
        ("aspect-ratio: 16 / 9" not in html_text and "aspect-ratio: 9 / 16" not in html_text, "missing aspect-ratio"),
        (len(re.findall(r"<\s*script\b", un, re.I)) > 1, "extra <script>"),
        (bool(_AUDIT_TAG_RE.search(un)), "unsafe tag/js URI"),
        (bool(re.search(r"\bon[a-z]+\s*=", st, re.I)), "inline handler"),
    ) if c]
    pr += [f"missing {s}" for s in ("function selectPick(", "function toggleMotion(", "function openZoom(", "function copyBallot(") if s not in html_text]
    pr += validate_caliber_brand_isolation(product_line, _HEX_RE.findall(html_text), [html_text])["problems"]
    return {"ok": not pr, "problems": pr}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(); sub = p.add_subparsers(dest="cmd", required=True)
    pw = sub.add_parser("verify-woff2"); pw.add_argument("font"); pw.add_argument("--sha256")
    pa = sub.add_parser("audit-html"); pa.add_argument("html_file"); pa.add_argument("--product-line", default="chaos-engine")
    pr = sub.add_parser("render"); pr.add_argument("spec_json"); pr.add_argument("-o", "--output", required=True)
    a = p.parse_args(argv)
    if a.cmd == "verify-woff2":
        res = verify_woff2_ots_header_and_sha256(Path(a.font).read_bytes(), expected_sha256=a.sha256)
    elif a.cmd == "audit-html":
        res = audit_visual_ab_studio_html(Path(a.html_file).read_text(encoding="utf-8"), product_line=a.product_line)
    else:
        sp = json.loads(Path(a.spec_json).read_text(encoding="utf-8")); out = render_visual_ab_studio_html(sp)
        Path(a.output).write_text(out, encoding="utf-8")
        res = {"ok": True, "output": a.output, "bytes": len(out.encode("utf-8"))}
    print(json.dumps(res, sort_keys=True))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
