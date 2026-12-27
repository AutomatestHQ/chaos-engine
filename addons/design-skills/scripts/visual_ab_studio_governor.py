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
    r"""(?:(?:src|href|data|poster|srcset|xlink:href)\s*=\s*["']?|@import\s+(?:url\(\s*)?["']?|\burl\(\s*["']?|\bfetch\s*\(\s*["']?)(?:https?:)?//""",
    re.I,
)
UNSAFE_STAGE_RE = re.compile(r"""<\s*(?:script|iframe|object|embed|base|meta)\b|\bon[a-z]+\s*=|javascript\s*:""", re.I)
BALLOT_ITEM_RE = re.compile(r"\bPair\s+(?P<num>\d+)\s*(?:\((?P<axis>[^)]+)\))?\s*:\s*(?P<pnum>\d+)?(?P<side>[ABab])\b")
CAMEL_PRODUCT_BANS = {
    "ChaosEngine": "Chaos Engine", "ChaosControl": "Chaos Control", "ChaosTerminal": "Chaos Terminal",
    "ChaosCut": "Chaos Cut", "ChaosHub": "Chaos Hub", "ShaftEngine": "SHAFT Engine",
}
_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6,8}\b")
_CSS = (
    ":root{--bg:#07111E;--nv:#00335C;--mt:#526378;--ac:__A__;color:#fff}"
    "*{box-sizing:border-box}body{margin:0;background:var(--bg);font:16px/1.5 'Caliber Text',system-ui,sans-serif}"
    ".top{position:sticky;top:0;z-index:9;display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;padding:12px 18px;background:#07111Eee;border-bottom:1px solid var(--mt)}"
    ".top h1,.hd h3{margin:0;font-size:1.05rem}.tb,.aa,.hd,.ph,.zh,.bb{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.ph,.zh,.bb{justify-content:space-between}"
    "button{cursor:pointer;border:1px solid var(--mt);background:#0F172A;color:#fff;padding:7px 11px;border-radius:6px;font-weight:600}"
    "button.active-pick,button.primary{background:var(--ac);border-color:#fff}"
    "main{max-width:1440px;margin:0 auto;padding:18px;display:grid;gap:20px}"
    ".pr,.bb,.zc{border:1px solid var(--mt);border-radius:10px;padding:16px;background:#0F172A}"
    ".gr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}@media(max-width:900px){.gr{grid-template-columns:1fr}}"
    ".ab-option{border:1px solid var(--mt);border-radius:9px;overflow:hidden;background:#0B1626;display:flex;flex-direction:column}"
    ".ab-option.selected{border-color:var(--ac);box-shadow:0 0 0 2px __A__8c}"
    ".ab-stage-wrap{width:100%;aspect-ratio: 16 / 9;background:#050C16;position:relative;overflow:hidden}"
    ".ab-stage{width:100%;height:100%}.mt{padding:12px;display:grid;gap:8px}"
    ".bd{background:var(--nv);border:1px solid var(--mt);padding:2px 7px;border-radius:4px;font-size:.8rem;font-weight:700}"
    "body.mp *{animation-play-state:paused!important;transition:none!important}"
    "@media (prefers-reduced-motion: reduce){*{animation-duration:.001ms!important;transition-duration:.001ms!important}}"
    ".zm{display:none;position:fixed;inset:0;z-index:50;background:#050C16eb;padding:20px;align-items:center;justify-content:center}.zm.open{display:flex}"
    ".zc{width:min(1280px,96vw)}code{color:#CBD5E1;font-size:.9rem}"
)
_JS = (
    "const P={};const $=id=>document.getElementById(id);"
    "const rb=()=>PAIRS.map(p=>`Pair ${p.num} (${p.axis}): ${P[p.num]||p.num+'?'}`).join(', ');"
    "function selectPick(n,c){P[n]=c;"
    "document.querySelectorAll(`.ab-option[data-pair='${n}']`).forEach(e=>e.classList.toggle('selected',e.dataset.pick===c));"
    "document.querySelectorAll(`.btn-pick[data-pair='${n}']`).forEach(b=>b.classList.toggle('active-pick',b.dataset.pick===c));"
    "$(`st-${n}`).textContent=`Locked: ${c}`;$('bo').textContent=rb();}"
    "function toggleMotion(){$('bm').textContent=document.body.classList.toggle('mp')?'Resume':'Pause';}"
    "function openZoom(c,l){const s=$(`sg-${c}`),d=$('zs');d.innerHTML='';"
    "if(s){d.style.aspectRatio=s.parentElement.style.aspectRatio||'16 / 9';const x=s.cloneNode(true);x.removeAttribute('id');d.appendChild(x);}"
    "$('zt').textContent=`${c} - ${l}`;$('zm').classList.add('open');}"
    "function closeZoom(){$('zm').classList.remove('open');$('zs').innerHTML='';}"
    "document.addEventListener('keydown',e=>{if(e.key==='Escape')closeZoom();});"
    "function copyBallot(){const t=rb();navigator.clipboard?.writeText(t).catch(()=>{});$('bo').textContent=`Copied: ${t}`;}"
)


def verify_woff2_ots_header_and_sha256(font_bytes: bytes, *, expected_sha256: str | None = None) -> dict[str, Any]:
    probs: list[str] = []
    n, sha = len(font_bytes), hashlib.sha256(font_bytes).hexdigest()
    if expected_sha256 is not None and sha != expected_sha256.strip().lower():
        probs.append(f"sha256 mismatch: {sha}")
    if n < WOFF2_HEADER_SIZE:
        return {"ok": False, "bytes": n, "sha256": sha, "problems": [*probs, f"truncated: {n} < {WOFF2_HEADER_SIZE}"]}
    sig, flav, decl, ntab, resv, sfnt, comp, _mj, _mn, mo, ml, mo_o, po, pl = struct.unpack(">IIIHHIIHHIIIII", font_bytes[:48])
    for cond, msg in (
        (sig != WOFF2_SIGNATURE, f"bad sig: 0x{sig:08x}"),
        (bool(resv), f"reserved: {resv}"),
        (decl != n, f"length {decl} != {n}"),
        (ntab <= 0, "numTables <= 0"),
        (comp <= 0 or 48 + comp > n, f"stream exceeds bounds ({n})"),
        (sfnt < max(1, 12 + 16 * ntab) or sfnt < comp, f"bad sfntSize: {sfnt}"),
    ):
        if cond:
            probs.append(msg)
    blocks = [(48, 48 + max(comp, 0), "stream")]
    for off, ln, orig, lbl in ((mo, ml, mo_o, "meta"), (po, pl, None, "priv")):
        if off == 0:
            if ln or orig:
                probs.append(f"{lbl} off=0 with len")
        elif ln <= 0 or (orig is not None and orig <= 0) or off < 48 or off + ln > n:
            probs.append(f"{lbl} out of bounds")
        else:
            blocks.append((off, off + ln, lbl))
    end = 48
    for s, e, lbl in sorted(blocks):
        if s < end:
            probs.append(f"{lbl} overlap")
        end = max(end, e)
    if n - end > 3:
        probs.append(f"trailing bytes: {n - end}")
    return {"ok": not probs, "bytes": n, "declared_length": decl, "num_tables": ntab, "flavor": f"0x{flav:08x}", "sha256": sha, "problems": probs}


def verify_glyph_coverage_hb5(texts: list[str]) -> dict[str, Any]:
    viols = [
        {"text_index": i, "offset": p, "codepoint": f"U+{ord(c):04X}", "reason": FORBIDDEN_DISPLAY_CODEPOINTS.get(ord(c), "ctrl")}
        for i, t in enumerate(texts) for p, c in enumerate(str(t))
        if ord(c) in FORBIDDEN_DISPLAY_CODEPOINTS or (ord(c) < 0x20 and c not in "\n\t")
    ]
    return {"ok": not viols, "violations": viols}


def validate_caliber_brand_isolation(product_line: str, hex_tokens: list[str], visible_copy: list[str] | None = None) -> dict[str, Any]:
    line, hx, probs = product_line.strip().lower(), {h.strip().upper()[:7] for h in hex_tokens if str(h).strip()}, []
    if line.startswith("chaos") and "#005596" in hx:
        probs.append("#005596 forbidden in Chaos")
    elif line.startswith("shaft") and "#C4162A" in hx:
        probs.append("#C4162A forbidden in SHAFT")
    elif not line.startswith(("chaos", "shaft")) and line != "automatest":
        probs.append(f"unknown product_line {product_line!r}")
    for item in visible_copy or []:
        probs.extend(f"use {c!r} not {b!r}" for b, c in CAMEL_PRODUCT_BANS.items() if re.search(rf"\b{re.escape(b)}\b", item))
    return {"ok": not probs, "product_line": line, "problems": probs}


def lint_ab_pair_spec(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(pairs, list) or not (2 <= len(pairs) <= 7):
        return {"ok": False, "pair_count": len(pairs) if isinstance(pairs, list) else 0, "problems": ["expected 2..7 pairs"]}
    probs, ids, axes, copy = [], set(), set(), []
    for i, pair in enumerate(pairs, 1):
        if not isinstance(pair, dict):
            probs.append(f"pair[{i}]: not dict"); continue
        pid, ax, asp = str(pair.get("id") or f"pair-{i}").strip(), str(pair.get("axis") or "").strip(), str(pair.get("aspect_ratio") or "16:9").strip()
        if pid in ids:
            probs.append(f"dup id: {pid}")
        ids.add(pid)
        if not ax or ax.casefold() in axes:
            probs.append(f"{pid}: bad axis {ax!r}")
        else:
            axes.add(ax.casefold())
        copy.extend((ax, str(pair.get("question") or "")))
        if asp not in ALLOWED_ASPECTS:
            probs.append(f"{pid}: bad aspect {asp!r}")
        for side in ("option_a", "option_b"):
            o = pair.get(side)
            if not isinstance(o, dict):
                probs.append(f"{pid}: missing {side}"); continue
            t, r, st = (str(o.get(k) or "").strip() for k in ("title", "rationale", "stage_html"))
            if not (t and r and st):
                probs.append(f"{pid}.{side}: empty field")
            if UNSAFE_STAGE_RE.search(st):
                probs.append(f"{pid}.{side}: unsafe stage_html")
            copy.extend((t, r, re.sub(r"<[^>]+>", " ", st)))
    probs.extend(f"HB5[{v['text_index']}+{v['offset']}]: {v['reason']}" for v in verify_glyph_coverage_hb5(copy)["violations"])
    return {"ok": not probs, "pair_count": len(pairs), "problems": probs}


def format_owner_ab_ballot(pairs: list[dict[str, Any]], picks: dict[int, str]) -> str:
    out = []
    for i, p in enumerate(pairs, 1):
        if i not in picks:
            raise ValueError(f"Missing Pair {i}")
        s = str(picks[i]).strip().upper()
        s = s[len(str(i)):] if s.startswith(str(i)) else s
        if s not in ("A", "B"):
            raise ValueError(f"Bad pick Pair {i}: {s!r}")
        out.append(f"Pair {i} ({str(p.get('axis') or f'Axis {i}').strip()}): {i}{s}")
    return ", ".join(out)


def parse_owner_ab_ballot(ballot_text: str) -> dict[int, str]:
    parsed: dict[int, str] = {}
    for m in BALLOT_ITEM_RE.finditer(ballot_text or ""):
        n, pn, sd = int(m.group("num")), m.group("pnum"), m.group("side").upper()
        if n < 1 or (pn is not None and int(pn) != n) or n in parsed:
            raise ValueError(f"Bad ballot item Pair {n}: {pn}{sd}")
        parsed[n] = f"{n}{sd}"
    if not parsed:
        raise ValueError("No valid Pair picks")
    return dict(sorted(parsed.items()))


def render_visual_ab_studio_html(spec: dict[str, Any]) -> str:
    title, line, pairs = str(spec.get("title") or "Visual A/B Decision Studio").strip(), str(spec.get("product_line") or "chaos-engine").strip(), list(spec.get("pairs") or [])
    lint = lint_ab_pair_spec(pairs)
    if not lint["ok"]:
        raise ValueError(f"lint failed: {lint['problems']}")
    if not verify_glyph_coverage_hb5([title])["ok"]:
        raise ValueError("HB5 title violation")
    ac = "#005596" if line.lower().startswith("shaft") else "#C4162A"
    brand = validate_caliber_brand_isolation(line, list(spec.get("palette_tokens") or ["#07111E", "#00335C", ac, "#FFFFFF"]), [title])
    if not brand["ok"]:
        raise ValueError(f"brand failed: {brand['problems']}")
    cards, meta = [], []
    for i, pair in enumerate(pairs, 1):
        ax, asp = str(pair["axis"]).strip(), str(pair.get("aspect_ratio") or "16:9").strip()
        ws = "" if asp == "16:9" else f' style="aspect-ratio: {asp.replace(":", " / ")}"'
        meta.append({"num": i, "axis": ax})
        opts = []
        for lt, key in (("A", "option_a"), ("B", "option_b")):
            o = pair[key]
            ot, orat, st, cd = html.escape(str(o["title"]).strip()), html.escape(str(o["rationale"]).strip()), str(o["stage_html"]).strip(), f"{i}{lt}"
            opts.append(
                f'<article class="ab-option" data-pair="{i}" data-pick="{cd}"><div class="ab-stage-wrap"{ws}><div class="ab-stage" id="sg-{cd}">{st}</div></div>'
                f'<div class="mt"><div class="hd"><span class="bd">{cd}</span><h3>{ot}</h3></div><p>{orat}</p><div class="aa">'
                f'<button type="button" class="btn-pick" data-pair="{i}" data-pick="{cd}" onclick="selectPick({i},\'{cd}\')">Select {lt}</button>'
                f'<button type="button" data-label="{ot}" onclick="openZoom(\'{cd}\',this.dataset.label)">Zoom {html.escape(asp)}</button></div></div></article>'
            )
        cards.append(f'<section class="pr"><header class="ph"><div><span>PAIR {i} · {html.escape(ax)}</span><h2>{html.escape(str(pair.get("question") or ax))}</h2></div><span id="st-{i}">Unselected</span></header><div class="gr">{"".join(opts)}</div></section>')
    mj, et = json.dumps(meta, ensure_ascii=False).replace("</", "<\\/"), html.escape(title)
    csp = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; font-src data:"
    return (
        f'<!DOCTYPE html><html lang="en" data-geometry="caliber-v1"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{csp}"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{et}</title><style>{_CSS.replace('__A__', ac)}</style></head><body><header class=\"top\"><h1>{et}</h1><div class=\"tb\">"
        f'<button type="button" id="bm" onclick="toggleMotion()">Pause</button><button type="button" class="primary" onclick="copyBallot()">Copy Picks</button></div></header>'
        f'<main>{"".join(cards)}<section class="bb"><code id="bo">Select A or B per pair.</code><button type="button" class="primary" onclick="copyBallot()">Copy</button></section></main>'
        f'<div class="zm" id="zm" onclick="if(event.target===this)closeZoom()"><div class="zc"><div class="zh"><strong id="zt">Stage</strong><button type="button" onclick="closeZoom()">Close</button></div>'
        f'<div class="ab-stage-wrap" id="zs"></div></div></div><script>const PAIRS={mj};{_JS}</script></body></html>\n'
    )


def audit_visual_ab_studio_html(html_text: str, *, product_line: str = "chaos-engine") -> dict[str, Any]:
    probs = [m for c, m in (
        ('data-geometry="caliber-v1"' not in html_text, "missing caliber-v1"),
        (bool(EXTERNAL_ASSET_RE.search(html_text)), "external CDN URL"),
        ("prefers-reduced-motion: reduce" not in html_text, "missing reduced-motion"),
        ("aspect-ratio: 16 / 9" not in html_text and "aspect-ratio: 9 / 16" not in html_text, "missing aspect-ratio"),
        (len(re.findall(r"<\s*script\b", html_text, re.I)) > 1, "extra <script>"),
        (bool(re.search(r"javascript\s*:", html_text, re.I)), "javascript: URI"),
    ) if c]
    probs.extend(f"missing {s}" for s in ("function selectPick(", "function toggleMotion(", "function openZoom(", "function copyBallot(") if s not in html_text)
    probs.extend(validate_caliber_brand_isolation(product_line, _HEX_RE.findall(html_text), [html_text])["problems"])
    return {"ok": not probs, "problems": probs}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Visual A/B Picker Studio Governor")
    sub = p.add_subparsers(dest="cmd", required=True)
    pw = sub.add_parser("verify-woff2"); pw.add_argument("font"); pw.add_argument("--sha256")
    pa = sub.add_parser("audit-html"); pa.add_argument("html_file"); pa.add_argument("--product-line", default="chaos-engine")
    pr = sub.add_parser("render"); pr.add_argument("spec_json"); pr.add_argument("-o", "--output", required=True)
    a = p.parse_args(argv)
    if a.cmd == "verify-woff2":
        res = verify_woff2_ots_header_and_sha256(Path(a.font).read_bytes(), expected_sha256=a.sha256)
    elif a.cmd == "audit-html":
        res = audit_visual_ab_studio_html(Path(a.html_file).read_text(encoding="utf-8"), product_line=a.product_line)
    else:
        sp = json.loads(Path(a.spec_json).read_text(encoding="utf-8"))
        out = render_visual_ab_studio_html(sp)
        Path(a.output).write_text(out, encoding="utf-8")
        res = {"ok": audit_visual_ab_studio_html(out, product_line=str(sp.get("product_line") or "chaos-engine"))["ok"], "output": a.output, "bytes": len(out.encode("utf-8"))}
    print(json.dumps(res, sort_keys=True))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
