#!/usr/bin/env python3
"""Clean-room Interactive Side-by-Side Visual A/B Picker Studio governor (+0 B L1)."""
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
FORBIDDEN_DISPLAY_CODEPOINTS = {0x2014: "U+2014 EM DASH (HB5)", 0xFFFD: "U+FFFD"}
EXTERNAL_ASSET_RE = re.compile(r"""(?:src|href)\s*=\s*["'](?:https?:)?//|@import\s+url\(\s*["']?(?:https?:)?//""", re.I)
BALLOT_ITEM_RE = re.compile(r"Pair\s+(?P<num>\d+)\s*(?:\((?P<axis>[^)]+)\))?\s*:\s*(?P<pick>\d+[ABab]|[ABab])")
CAMEL_PRODUCT_BANS = {
    "ChaosEngine": "Chaos Engine", "ChaosControl": "Chaos Control", "ChaosTerminal": "Chaos Terminal",
    "ChaosCut": "Chaos Cut", "ChaosHub": "Chaos Hub", "ShaftEngine": "SHAFT Engine",
}
_CSS = (
    ":root{--bg:#07111E;--nv:#00335C;--mt:#526378;--gn:#C4162A;--cv:#FFFFFF;--kl:#CBD5E1}"
    "*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--cv);font:16px/1.5 'Caliber Text',system-ui,sans-serif}"
    ".topbar{position:sticky;top:0;z-index:20;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;padding:12px 20px;background:#07111Eee;border-bottom:1px solid #52637873}"
    ".topbar h1{font-size:1.1rem;margin:0}.tb,.aa,.hd{display:flex;flex-wrap:wrap;gap:10px;align-items:center}"
    "button{cursor:pointer;border:1px solid var(--mt);background:#0F172A;color:var(--cv);padding:8px 12px;border-radius:6px;font-weight:600}"
    "button.active-pick,button.primary{background:var(--gn);border-color:var(--cv)}"
    "main{max-width:1440px;margin:0 auto;padding:20px;display:grid;gap:24px}"
    ".pr{border:1px solid #52637873;border-radius:12px;padding:18px;background:#0F172Ac7}"
    ".ph,.zh,.bb{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px}.ph{margin-bottom:14px}"
    ".pk{font-size:.78rem;color:var(--kl);letter-spacing:.08em;text-transform:uppercase}.ph h2{margin:4px 0 0;font-size:1.1rem}"
    ".gr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}@media(max-width:900px){.gr{grid-template-columns:1fr}}"
    ".ab-option{border:1px solid #52637880;border-radius:10px;overflow:hidden;background:#0B1626;display:flex;flex-direction:column}"
    ".ab-option.selected{border-color:var(--gn);box-shadow:0 0 0 2px #C4162A8c}"
    ".ab-stage-wrap{width:100%;aspect-ratio: 16 / 9;background:#050C16;position:relative;overflow:hidden}"
    ".ab-stage{width:100%;height:100%;position:relative}.mt{padding:12px 14px;display:grid;gap:8px}.hd h3{margin:0;font-size:1rem}"
    ".bd{background:var(--nv);border:1px solid var(--mt);padding:2px 8px;border-radius:4px;font-size:.8rem;font-weight:700}"
    "body.motion-paused *,body.motion-paused *::before,body.motion-paused *::after{animation-play-state:paused!important;transition:none!important}"
    "@media (prefers-reduced-motion: reduce){*,*::before,*::after{animation-duration:.001ms!important;transition-duration:.001ms!important}}"
    ".zm{display:none;position:fixed;inset:0;z-index:50;background:#050C16eb;padding:24px;align-items:center;justify-content:center}.zm.open{display:flex}"
    ".zc{width:min(1280px,96vw);background:#0B1626;border:1px solid var(--mt);border-radius:12px;padding:14px}.zh{margin-bottom:10px}"
    ".bb{border:1px solid var(--mt);border-radius:10px;padding:12px 16px;background:#0B1626}code{color:var(--kl);font-size:.9rem}"
)
_JS = (
    "const PICKS={};"
    "function renderBallotText(){return PAIRS.map(p=>`Pair ${p.num} (${p.axis}): ${PICKS[p.num]||(p.num+'?')}`).join(', ');}"
    "function selectPick(n,c){PICKS[n]=c;"
    "document.querySelectorAll(`.ab-option[data-pair='${n}']`).forEach(e=>e.classList.toggle('selected',e.dataset.pick===c));"
    "document.querySelectorAll(`.btn-pick[data-pair='${n}']`).forEach(b=>b.classList.toggle('active-pick',b.dataset.pick===c));"
    "const s=document.getElementById(`status-pair-${n}`);if(s)s.textContent=`Locked: ${c}`;"
    "document.getElementById('ballot-out').textContent=renderBallotText();}"
    "function toggleMotion(){const p=document.body.classList.toggle('motion-paused');"
    "document.getElementById('btn-motion').textContent=p?'Resume Motion':'Pause Motion';}"
    "function openZoom(c,l){const s=document.getElementById(`stage-${c}`),d=document.getElementById('zoom-stage');"
    "d.innerHTML='';if(s){const x=s.cloneNode(true);x.removeAttribute('id');d.appendChild(x);}"
    "document.getElementById('zoom-title').textContent=`${c} - ${l}`;document.getElementById('zoom-modal').classList.add('open');}"
    "function closeZoom(){document.getElementById('zoom-modal').classList.remove('open');document.getElementById('zoom-stage').innerHTML='';}"
    "document.addEventListener('keydown',e=>{if(e.key==='Escape')closeZoom();});"
    "function copyBallot(){const t=renderBallotText();"
    "if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(t).catch(()=>{});"
    "document.getElementById('ballot-out').textContent=`Copied: ${t}`;}"
)


def verify_woff2_ots_header_and_sha256(font_bytes: bytes, *, expected_sha256: str | None = None) -> dict[str, Any]:
    """Validate 48-byte wOF2 header, declared length, compressed bounds & SHA-256."""
    probs: list[str] = []
    n = len(font_bytes)
    sha = hashlib.sha256(font_bytes).hexdigest()
    if expected_sha256 is not None and sha != expected_sha256.strip().lower():
        probs.append(f"sha256 mismatch: {sha}")
    if n < WOFF2_HEADER_SIZE:
        return {"ok": False, "bytes": n, "sha256": sha, "problems": [*probs, f"woff2 truncated: {n} B < {WOFF2_HEADER_SIZE} B"]}
    sig, flav, decl, ntab, resv, sfnt, comp, _mj, _mn, mo, ml, _mo, po, pl = struct.unpack(">IIIHHIIHHIIIII", font_bytes[:48])
    if sig != WOFF2_SIGNATURE:
        probs.append(f"invalid woff2 signature: 0x{sig:08x}")
    if resv:
        probs.append(f"non-zero reserved: {resv}")
    if decl != n:
        probs.append(f"declared length {decl} B != {n} B (truncated stream)")
    if ntab <= 0:
        probs.append("numTables <= 0")
    if comp <= 0 or 48 + comp > n:
        probs.append(f"compressed stream ({comp} B) exceeds bounds ({n} B)")
    if sfnt <= 0:
        probs.append("totalSfntSize <= 0")
    if mo and (mo < 48 or mo + ml > n):
        probs.append("metadata block exceeds bounds")
    if po and (po < 48 or po + pl > n):
        probs.append("private block exceeds bounds")
    return {"ok": not probs, "bytes": n, "declared_length": decl, "num_tables": ntab, "flavor": f"0x{flav:08x}", "sha256": sha, "problems": probs}


def verify_glyph_coverage_hb5(texts: list[str]) -> dict[str, Any]:
    """Enforce HB5 display-subset glyph safety across visible copy."""
    viols = [
        {"text_index": i, "offset": p, "codepoint": f"U+{ord(c):04X}", "reason": FORBIDDEN_DISPLAY_CODEPOINTS.get(ord(c), "control char")}
        for i, t in enumerate(texts)
        for p, c in enumerate(str(t))
        if ord(c) in FORBIDDEN_DISPLAY_CODEPOINTS or (ord(c) < 0x20 and c not in "\n\t")
    ]
    return {"ok": not viols, "violations": viols}


def validate_caliber_brand_isolation(product_line: str, hex_tokens: list[str], visible_copy: list[str] | None = None) -> dict[str, Any]:
    """Enforce Caliber v2.0 Sapphire-vs-Garnet partition and Title Case product names."""
    line = product_line.strip().lower()
    hx = {h.strip().upper() for h in hex_tokens if str(h).strip()}
    probs: list[str] = []
    if line.startswith("chaos") and "#005596" in hx:
        probs.append("#005596 forbidden in Chaos marks")
    elif line.startswith("shaft") and "#C4162A" in hx:
        probs.append("#C4162A forbidden in SHAFT marks")
    elif not line.startswith(("chaos", "shaft")) and line != "automatest":
        probs.append(f"unknown product_line {product_line!r}")
    for item in visible_copy or []:
        probs.extend(f"forbidden {b!r}; use {c!r}" for b, c in CAMEL_PRODUCT_BANS.items() if re.search(rf"\b{re.escape(b)}\b", item))
    return {"ok": not probs, "product_line": line, "problems": probs}


def lint_ab_pair_spec(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate 2..7 side-by-side single-variable A/B pairs."""
    if not isinstance(pairs, list) or not (2 <= len(pairs) <= 7):
        return {"ok": False, "pair_count": len(pairs) if isinstance(pairs, list) else 0, "problems": ["expected 2..7 pairs"]}
    probs: list[str] = []
    ids: set[str] = set()
    axes: set[str] = set()
    copy: list[str] = []
    for i, pair in enumerate(pairs, 1):
        pid, ax, asp = str(pair.get("id") or f"pair-{i}").strip(), str(pair.get("axis") or "").strip(), str(pair.get("aspect_ratio") or "16:9").strip()
        if pid in ids:
            probs.append(f"duplicate id: {pid}")
        ids.add(pid)
        if not ax or ax.casefold() in axes:
            probs.append(f"{pid}: missing/duplicate axis {ax!r}")
        else:
            axes.add(ax.casefold())
        if asp not in ALLOWED_ASPECTS:
            probs.append(f"{pid}: bad aspect_ratio {asp!r}")
        for side in ("option_a", "option_b"):
            opt = pair.get(side)
            if not isinstance(opt, dict):
                probs.append(f"{pid}: missing {side}")
                continue
            t, r, st = (str(opt.get(k) or "").strip() for k in ("title", "rationale", "stage_html"))
            if not (t and r and st):
                probs.append(f"{pid}.{side}: empty title/rationale/stage_html")
            copy.extend((t, r))
    probs.extend(f"HB5[{v['text_index']}+{v['offset']}]: {v['reason']}" for v in verify_glyph_coverage_hb5(copy)["violations"])
    return {"ok": not probs, "pair_count": len(pairs), "problems": probs}


def format_owner_ab_ballot(pairs: list[dict[str, Any]], picks: dict[int, str]) -> str:
    """Serialize `Pair 1 (Axis): 1A, Pair 2 (Axis): 2B`."""
    out: list[str] = []
    for i, p in enumerate(pairs, 1):
        s = str(picks.get(i, "A")).strip().upper()
        s = s[len(str(i)):] if s.startswith(str(i)) else s
        if s not in ("A", "B"):
            raise ValueError(f"Invalid pick Pair {i}: {s!r}")
        out.append(f"Pair {i} ({str(p.get('axis') or f'Axis {i}').strip()}): {i}{s}")
    return ", ".join(out)


def parse_owner_ab_ballot(ballot_text: str) -> dict[int, str]:
    """Parse ballot into `{1: '1A', 2: '2B', ...}`."""
    parsed = {int(m.group("num")): f"{int(m.group('num'))}{m.group('pick').strip().upper()[-1]}" for m in BALLOT_ITEM_RE.finditer(ballot_text or "")}
    if not parsed:
        raise ValueError("No valid Pair picks found")
    return dict(sorted(parsed.items()))


def render_visual_ab_studio_html(spec: dict[str, Any]) -> str:
    """Compile zero-CDN Caliber v2.0 Visual A/B Picker Studio HTML."""
    title, line, pairs = str(spec.get("title") or "Visual A/B Decision Studio").strip(), str(spec.get("product_line") or "chaos-engine").strip(), list(spec.get("pairs") or [])
    lint = lint_ab_pair_spec(pairs)
    if not lint["ok"]:
        raise ValueError(f"lint failed: {lint['problems']}")
    brand = validate_caliber_brand_isolation(line, list(spec.get("palette_tokens") or ["#07111E", "#00335C", "#526378", "#C4162A", "#FFFFFF"]), [title])
    if not brand["ok"]:
        raise ValueError(f"brand failed: {brand['problems']}")
    cards, meta = [], []
    for i, pair in enumerate(pairs, 1):
        ax_raw = str(pair["axis"]).strip()
        asp = str(pair.get("aspect_ratio") or "16:9").strip()
        wst = "" if asp == "16:9" else f' style="aspect-ratio: {asp.replace(":", " / ")}"'
        meta.append({"num": i, "axis": ax_raw})
        opts = []
        for lt, key in (("A", "option_a"), ("B", "option_b")):
            o = pair[key]
            ot, orat, st, code = html.escape(str(o["title"]).strip()), html.escape(str(o["rationale"]).strip()), str(o["stage_html"]).strip(), f"{i}{lt}"
            opts.append(
                f'<article class="ab-option" data-pair="{i}" data-pick="{code}"><div class="ab-stage-wrap"{wst}><div class="ab-stage" id="stage-{code}">{st}</div></div>'
                f'<div class="mt"><div class="hd"><span class="bd">{code}</span><h3>{ot}</h3></div><p>{orat}</p><div class="aa">'
                f'<button type="button" class="btn-pick" data-pair="{i}" data-pick="{code}" onclick="selectPick({i},\'{code}\')">Select Option {lt}</button>'
                f'<button type="button" class="btn-zoom" data-label="{ot}" onclick="openZoom(\'{code}\',this.dataset.label)">Expand {html.escape(asp)} Zoom</button></div></div></article>'
            )
        q = html.escape(str(pair.get("question") or f"Choose visual treatment for {ax_raw}").strip())
        cards.append(f'<section class="pr" id="pair-{i}"><header class="ph"><div><span class="pk">PAIR {i} · {html.escape(ax_raw)}</span><h2>{q}</h2></div><span id="status-pair-{i}">Unselected</span></header><div class="gr">{"".join(opts)}</div></section>')
    mj, et = json.dumps(meta, ensure_ascii=False).replace("</", "<\\/"), html.escape(title)
    return (
        f'<!DOCTYPE html><html lang="en" data-geometry="caliber-v1"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{et}</title><style>{_CSS}</style></head><body><header class=\"topbar\"><h1>{et}</h1><div class=\"tb\">"
        f'<button type="button" id="btn-motion" onclick="toggleMotion()">Pause Motion</button><button type="button" class="primary" onclick="copyBallot()">Copy My A/B Picks</button></div></header>'
        f'<main>{"".join(cards)}<section class="bb"><code id="ballot-out">Select Option A or B on each pair.</code><button type="button" class="primary" onclick="copyBallot()">Copy Ballot</button></section></main>'
        f'<div class="zm" id="zoom-modal" onclick="if(event.target===this)closeZoom()"><div class="zc"><div class="zh"><strong id="zoom-title">Stage</strong><button type="button" onclick="closeZoom()">Close (Esc)</button></div>'
        f'<div class="ab-stage-wrap" id="zoom-stage"></div></div></div><script>const PAIRS={mj};{_JS}</script></body></html>\n'
    )


def audit_visual_ab_studio_html(html_text: str, *, product_line: str = "chaos-engine") -> dict[str, Any]:
    """Static zero-LLM QC gate for rendered Visual A/B Picker Studio HTML."""
    probs = [m for cond, m in (
        ('data-geometry="caliber-v1"' not in html_text, 'missing data-geometry="caliber-v1"'),
        (bool(EXTERNAL_ASSET_RE.search(html_text)), "external CDN URL detected"),
        ("prefers-reduced-motion: reduce" not in html_text, "missing prefers-reduced-motion: reduce"),
        ("aspect-ratio: 16 / 9" not in html_text and "aspect-ratio: 9 / 16" not in html_text, "missing stage aspect-ratio"),
    ) if cond]
    probs.extend(f"missing {s}" for s in ("function selectPick(", "function toggleMotion(", "function openZoom(", "function copyBallot(") if s not in html_text)
    probs.extend(validate_caliber_brand_isolation(product_line, re.findall(r"#[0-9A-Fa-f]{6}\b", html_text))["problems"])
    return {"ok": not probs, "problems": probs}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Interactive Side-by-Side Visual A/B Picker Studio Governor")
    sub = p.add_subparsers(dest="cmd", required=True)
    pw = sub.add_parser("verify-woff2", help="Verify WOFF2 header, length & SHA-256"); pw.add_argument("font"); pw.add_argument("--sha256")
    pa = sub.add_parser("audit-html", help="Audit rendered Studio HTML"); pa.add_argument("html_file"); pa.add_argument("--product-line", default="chaos-engine")
    pr = sub.add_parser("render", help="Compile JSON spec to Studio HTML"); pr.add_argument("spec_json"); pr.add_argument("-o", "--output", required=True)
    args = p.parse_args(argv)
    if args.cmd == "verify-woff2":
        res = verify_woff2_ots_header_and_sha256(Path(args.font).read_bytes(), expected_sha256=args.sha256)
    elif args.cmd == "audit-html":
        res = audit_visual_ab_studio_html(Path(args.html_file).read_text(encoding="utf-8"), product_line=args.product_line)
    else:
        spec = json.loads(Path(args.spec_json).read_text(encoding="utf-8"))
        out = render_visual_ab_studio_html(spec)
        Path(args.output).write_text(out, encoding="utf-8")
        res = {"ok": audit_visual_ab_studio_html(out, product_line=str(spec.get("product_line") or "chaos-engine"))["ok"], "output": args.output, "bytes": len(out.encode("utf-8"))}
    print(json.dumps(res, sort_keys=True))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
