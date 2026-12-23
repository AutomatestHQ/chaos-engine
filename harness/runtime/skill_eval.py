#!/usr/bin/env python3
"""Zero-pollution in-memory skill trigger & paired-delta eval (#1063)."""
from __future__ import annotations
import argparse, json, sys, urllib.parse, urllib.request
from pathlib import Path
from typing import Any
_H = Path(__file__).resolve().parents[1]
_R = _H.parent
for _p in (str(_H), str(_R)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from runtime import context_rot, self_modify, skill_brain_index as sbi, yield_stats  # noqa: E402
try:
    from scripts.ci import validate_skills as vs  # noqa: E402
except ImportError:
    vs = None  # type: ignore[assignment]
_FALLBACK_SMUGGLE = __import__("re").compile(r"[\u200b-\u200c\u200e\u202a-\u202e\u2060\u2066-\u2069\u061c\ufeff\U000e0000-\U000e007f]")
def _load_catalog(root: Path, suite: dict[str, Any]) -> list[dict[str, str]]:
    if isinstance(suite.get("catalog"), list) and suite["catalog"]:
        return [{"slug": str(x["slug"]).strip().casefold(), "description": str(x.get("description") or "")} for x in suite["catalog"]]
    seen: set[str] = set()
    out: list[dict[str, str]] = []

    def _add_md(sm: Path) -> None:
        if sm.is_symlink() or sm.parent.is_symlink() or not sm.is_file():
            return
        meta, _ = sbi._parse_frontmatter(sm.read_text(encoding="utf-8", errors="replace"))
        slug = str(meta.get("name") or sm.parent.name).strip().casefold()
        if not slug or slug in seen:
            return
        seen.add(slug)
        out.append({"slug": slug, "description": " ".join(str(meta.get("description") or "").split())})

    for rel in ("harness/skills", ".chaos-engine/skills", "skills"):
        sdir = root / rel
        if sdir.is_dir():
            for sm in sorted(sdir.glob("*/SKILL.md")):
                _add_md(sm)
    try:
        from runtime import skill_overlay
        for _slug, info in sorted(skill_overlay.discover_external_skills(root).items()):
            _add_md(Path(str(info["path"])))
    except Exception:  # noqa: BLE001
        pass
    user_skills = root / ".chaos-engine-user/skills"
    if user_skills.is_dir():
        for sm in sorted(user_skills.glob("*/SKILL.md")):
            _add_md(sm)
    return out
def _score_tier1(q: str, cat: list[dict[str, str]], k: int) -> list[str]:
    qf, qts = q.strip().casefold(), sbi._tokens(q)
    sc = []
    for e in cat:
        slug, s = e["slug"], 0.0
        if qf and qf in (slug, slug.replace("-", " ")):
            s += 100.0
        elif qf and (slug in qf or qf in slug):
            s += 45.0
        st, dt = set(sbi._tokens(slug)), set(sbi._tokens(e["description"]))
        for tk in qts:
            s += 18.0 if tk in st else (9.0 if len(tk) >= 3 and any(x.startswith(tk) or tk.startswith(x) for x in st) else 0.0)
            s += 8.0 if tk in dt else 0.0
        if s > 0 or not qts:
            sc.append((s, slug))
    return [sl for _, sl in sorted(sc, key=lambda p: (-p[0], p[1]))[: max(1, min(k, 10))]]
def _score_tier2(q: str, cat: list[dict[str, str]], k: int, ep: str, model: str) -> list[str]:
    u = urllib.parse.urlparse(ep)
    if u.scheme not in {"http", "https"} or not u.netloc:
        raise ValueError(f"invalid endpoint: {ep!r}")
    listing = "\n".join(f"- {e['slug']}: {e['description'][:200]}" for e in cat)
    body = {"model": model, "temperature": 0, "messages": [{"role": "system", "content": f"Rank up to {k} slugs as JSON array.\n{listing}"}, {"role": "user", "content": q}]}
    req = urllib.request.Request(ep.rstrip("/") + "/chat/completions", data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:  # nosec B310
        raw = str((((json.loads(resp.read().decode("utf-8")).get("choices") or [{}])[0]).get("message") or {}).get("content") or "[]").strip()
    known = {e["slug"] for e in cat}
    return [str(x).strip().casefold() for x in (json.loads(raw) if raw.startswith("[") else []) if str(x).strip().casefold() in known][:k]
def _validate_candidate(slug: str, desc: str, wtu: str, cat: list[dict[str, str]], root: Path) -> list[str]:
    errs, txt = [], (f"{desc}\n{wtu}" if wtu else desc)
    smug_re = vs._SMUGGLE_UNICODE_RE if vs is not None else _FALLBACK_SMUGGLE
    if smug_re.search(txt):
        errs.append("forbidden BOM or smuggling Unicode")
    if not desc.strip() or len(desc) > 1024 or "<" in desc or ">" in desc:
        errs.append("invalid candidate description")
    if vs is not None:
        errs.extend(vs.check_skill_description_frontload(desc, wtu or None, slug))
    bp, ceil = root / "scripts/ci/agent_guidance_budget.json", 2200
    if bp.is_file():
        try:
            ceil = int(json.loads(bp.read_text(encoding="utf-8")).get("max_skill_listing_chars", 2200))
        except (OSError, ValueError, TypeError):
            pass
    cand_desc = f"{desc} {wtu}".strip() if wtu else desc
    tot = sum(len(e["slug"]) + len(cand_desc if e["slug"] == slug else e["description"]) for e in cat)
    if tot > ceil:
        errs.append(f"listing overflow: {tot}>{ceil}")
    scaf = getattr(context_rot, "_REASONING_SCAFFOLD_RE", None)
    if scaf and scaf.search(txt):
        errs.append("prompt-hobble: explicit-reasoning-scaffold")
    return errs
def _run_split(tasks: list[dict[str, Any]], slug: str, cat: list[dict[str, str]], k: int, ep: str | None, model: str) -> tuple[int, int]:
    return sum((slug in (_score_tier2(t["query"], cat, k, ep, model) if ep else _score_tier1(t["query"], cat, k))) == bool(t["should_trigger"]) for t in tasks), len(tasks)
def evaluate_suite(suite: dict[str, Any], *, root: Path = _R, top_k: int = 3, min_queries: int = 20, endpoint: str | None = None, model: str = "local") -> dict[str, Any]:
    slug, qs = str(suite.get("skill") or "").strip().casefold(), suite.get("queries") or suite.get("tasks") or suite.get("cases")
    if not slug or not isinstance(qs, list) or len(qs) < min_queries:
        raise ValueError(f"suite requires 'skill' and >= {min_queries} queries")
    cat = _load_catalog(root, suite)
    base_e = next((e for e in cat if e["slug"] == slug), None)
    bd = str(suite["baseline_description"] if suite.get("baseline_description") is not None else (base_e["description"] if base_e else ""))
    cd, wtu = str(suite["candidate_description"] if suite.get("candidate_description") is not None else bd), str(suite.get("when_to_use") or "")
    if base_e is None:
        cat.append({"slug": slug, "description": bd})
    bc = [{**e, "description": bd if e["slug"] == slug else e["description"]} for e in cat]
    cc = [{**e, "description": f"{cd} {wtu}".strip() if e["slug"] == slug else e["description"]} for e in cat]
    tasks = [{"id": str(q.get("id") or i), "query": str(q["query"]), "should_trigger": bool(q["should_trigger"]), "set": str(q.get("set") or "trigger"), "area": str(q.get("area") or ("pos" if q["should_trigger"] else "neg")), "assertions": q.get("assertions") or []} for i, q in enumerate(qs)]
    sp = self_modify.split_eval_tasks(tasks, train_ratio=0.70)
    pre = _validate_candidate(slug, cd, wtu, bc, root)
    btp, btn = _run_split(sp["train"], slug, bc, top_k, endpoint, model)
    bhp, bhn = _run_split(sp["held_out"], slug, bc, top_k, endpoint, model)
    ctp, ctn = _run_split(sp["train"], slug, cc, top_k, endpoint, model)
    chp, chn = _run_split(sp["held_out"], slug, cc, top_k, endpoint, model)
    r2 = _run_split(sp["held_out"], slug, cc, top_k, endpoint, model)[0]
    cm = {"train_score": ctp / ctn if ctn else 0.0, "held_out_score": chp / chn if chn else 0.0, "held_out_passed": chp, "held_out_total": chn, "grader_run_1": chp, "grader_run_2": r2}
    bm = {"train_score": btp / btn if btn else 0.0, "held_out_score": bhp / bhn if bhn else 0.0}
    gate = self_modify.evaluate_holdout_gate(cm, bm)
    aw = ao = at = 0
    nd = []
    for t in tasks:
        for a in t["assertions"]:
            at += 1
            ws, wo = bool(a.get("with_skill")), bool(a.get("without_skill"))
            aw, ao = aw + int(ws), ao + int(wo)
            if ws == wo:
                nd.append(f"{t['id']}:{a.get('name', 'unnamed')}")
    return {
        "ok": bool(gate["accepted"]) and not pre, "skill": slug, "tier": "tier2-http" if endpoint else "tier1-catalog",
        "train_count": len(sp["train"]), "held_out_count": len(sp["held_out"]),
        "baseline": {**bm, "heldOutCi": list(yield_stats.wilson_interval(bhp, bhn) or [])},
        "candidate": {**cm, "heldOutCi": gate.get("heldOutCi")},
        "holdout_gate": gate, "pre_promotion_errors": pre,
        "paired_assertions": {"total": at, "with_skill_rate": round(aw / at, 4) if at else None, "without_skill_rate": round(ao / at, 4) if at else None, "delta": round((aw - ao) / at, 4) if at else None, "non_discriminating": nd},
    }
def main_skill_eval(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tool.py brain skill-eval")
    ap.add_argument("--suite", type=Path, required=True)
    ap.add_argument("--root", type=Path, default=_R)
    ap.add_argument("--endpoint", default=None)
    ap.add_argument("--model", default="local")
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--min-queries", type=int, default=20)
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args(argv)
    try:
        rep = evaluate_suite(json.loads(ns.suite.read_text(encoding="utf-8")), root=ns.root, top_k=ns.top_k, min_queries=ns.min_queries, endpoint=ns.endpoint, model=ns.model)
    except (OSError, ValueError, KeyError) as exc:
        print(f"skill-eval error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(rep, indent=2))
    return 0 if rep["ok"] else 1
main = main_skill_eval
if __name__ == "__main__":
    raise SystemExit(main_skill_eval())
