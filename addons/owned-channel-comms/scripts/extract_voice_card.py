#!/usr/bin/env python3
"""Empirical multi-channel Voice Card extractor & edit-diff learner (#710)."""
from __future__ import annotations

import argparse
import difflib
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

def _default_voice_cards_dir() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        for candidate in (parent / "harness", parent / ".chaos-engine"):
            if (candidate / "runtime" / "user_paths.py").is_file():
                if str(candidate) not in sys.path:
                    sys.path.insert(0, str(candidate))
                break
    try:
        from runtime.user_paths import config_dir

        return config_dir() / "voice-cards"
    except ImportError:
        return Path.home() / ".config" / "chaos-engine" / "voice-cards"

_TRANSITIONS = ("however", "instead", "specifically", "meanwhile", "because", "therefore", "still", "yet", "first", "finally")
_CONTRACTIONS = re.compile(r"\b[a-zA-Z]+(?:'t|'re|'ve|'ll|'m|'s|'d)\b")
_WORDS = re.compile(r"[A-Za-z0-9']+")
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF]")

def _load_samples(samples_dir: Path | None, samples_json: Path | None) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if samples_json and samples_json.is_file():
        raw = json.loads(samples_json.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            for r in raw:
                if isinstance(r, dict) and str(r.get("text") or "").strip():
                    rows.append({"channel": str(r.get("channel") or "general"), "text": str(r["text"])})
    if samples_dir and samples_dir.is_dir():
        for p in sorted(samples_dir.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in {".txt", ".md"}:
                continue
            rel = p.relative_to(samples_dir)
            ch = rel.parts[0] if len(rel.parts) > 1 else p.stem.split("-")[0]
            txt = p.read_text(encoding="utf-8", errors="replace").strip()
            if txt:
                rows.append({"channel": ch, "text": txt})
    return rows

def extract_voice_card(
    samples: list[dict[str, str]],
    *,
    name: str = "default",
    kind: str = "personal",
    banned_words: list[str] | None = None,
    signature_phrases: list[str] | None = None,
    corrections: list[str] | None = None,
) -> dict[str, Any]:
    """Compute the 12 stylistic & quantitative voice dimensions across channels."""
    if not samples:
        raise ValueError("at least 1 writing sample is required")
    channels = sorted({s["channel"] for s in samples})
    sent_lens: list[int] = []
    word_lens: list[int] = []
    all_words: list[str] = []
    bigrams: Counter[str] = Counter()
    openings: Counter[str] = Counter()
    closings: Counter[str] = Counter()
    contr_count = 0
    punct = Counter({"em_dash": 0, "exclamation": 0, "question": 0, "semicolon": 0, "ellipsis": 0})
    rhet = {"questions": 0, "bullet_lines": 0, "bold_spans": 0, "emojis": 0}
    para_lens: list[int] = []
    by_ch: dict[str, list[str]] = {}

    for row in samples:
        txt = row["text"].strip()
        by_ch.setdefault(row["channel"], []).append(txt)
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
        if lines:
            openings[" ".join(_WORDS.findall(lines[0].lower())[:3])] += 1
            closings[" ".join(_WORDS.findall(lines[-1].lower())[-3:])] += 1
        paras = [p.strip() for p in re.split(r"\n\s*\n", txt) if p.strip()]
        for p in paras:
            para_lens.append(len(_WORDS.findall(p)))
        sents = [s.strip() for s in re.split(r"[.!?]+", txt) if s.strip()]
        for s in sents:
            w = _WORDS.findall(s.lower())
            if w:
                sent_lens.append(len(w))
                all_words.extend(w)
                word_lens.extend(len(x) for x in w)
                for i in range(len(w) - 1):
                    bigrams[f"{w[i]} {w[i+1]}"] += 1
        contr_count += len(_CONTRACTIONS.findall(txt))
        punct["em_dash"] += txt.count("—") + txt.count("--")
        punct["exclamation"] += txt.count("!")
        punct["question"] += txt.count("?")
        punct["semicolon"] += txt.count(";")
        punct["ellipsis"] += txt.count("...")
        rhet["questions"] += txt.count("?")
        rhet["bullet_lines"] += sum(1 for ln in lines if ln.startswith(("- ", "* ")))
        rhet["bold_spans"] += txt.count("**") // 2
        rhet["emojis"] += len(_EMOJI.findall(txt))

    total_w = max(1, len(all_words))
    ttr = round(len(set(all_words)) / total_w, 3)
    transitions = {t: sum(1 for w in all_words if w == t) for t in _TRANSITIONS if t in all_words}
    channel_registers = {
        ch: {
            "samples": len(txts),
            "avg_words": round(sum(len(_WORDS.findall(t)) for t in txts) / len(txts), 1),
        }
        for ch, txts in sorted(by_ch.items())
    }
    sigs = list(signature_phrases or []) or [bg for bg, _ in bigrams.most_common(5)]
    dimensions = {
        "sentence_length_cadence": {
            "mean": round(statistics.mean(sent_lens), 2) if sent_lens else 0.0,
            "median": round(statistics.median(sent_lens), 2) if sent_lens else 0.0,
            "stdev": round(statistics.pstdev(sent_lens), 2) if len(sent_lens) > 1 else 0.0,
        },
        "vocabulary_tier": {"ttr": ttr, "avg_word_len": round(statistics.mean(word_lens), 2) if word_lens else 0.0},
        "transition_bridges": transitions,
        "openings": [k for k, _ in openings.most_common(3) if k],
        "closings": [k for k, _ in closings.most_common(3) if k],
        "contractions_ratio": round((contr_count / total_w) * 100, 2),
        "punctuation_fingerprint": dict(punct),
        "rhetorical_patterns": {"questions": rhet["questions"], "lists": rhet["bullet_lines"]},
        "emoji_and_formatting": {"emojis": rhet["emojis"], "bold_spans": rhet["bold_spans"], "bullets": rhet["bullet_lines"]},
        "paragraph_cadence": {"mean_words": round(statistics.mean(para_lens), 1) if para_lens else 0.0},
        "channel_registers": channel_registers,
        "calibration": {
            "sample_count": len(samples),
            "multi_channel_ok": len(channels) >= 3,
            "recommended_range_ok": 15 <= len(samples) <= 30,
        },
    }
    return {
        "name": name,
        "kind": kind,
        "channels": channels,
        "pronouns": "i" if kind == "personal" else "we",
        "banned_words": [w.strip() for w in (banned_words or []) if w.strip()],
        "signature_phrases": sigs,
        "corrections": [c.strip() for c in (corrections or []) if c.strip()],
        "dimensions": dimensions,
    }

def render_voice_card_md(profile: dict[str, Any]) -> str:
    d = profile["dimensions"]
    cad = d["sentence_length_cadence"]
    return (
        f"# Voice Card: {profile['name']}\n\n"
        f"- Kind: `{profile['kind']}`\n"
        f"- Channels: {', '.join(profile['channels'])}\n"
        f"- Sentence cadence: mean={cad['mean']}, median={cad['median']}, stdev={cad['stdev']}\n"
        f"- Contractions / 100 words: {d['contractions_ratio']}\n"
        f"- Banned words (hard fail): {', '.join(profile['banned_words']) or 'none'}\n"
        f"- Signature phrases: {', '.join(profile['signature_phrases']) or 'none'}\n"
        f"- Corrections: {', '.join(profile['corrections']) or 'none'}\n"
    )

def learn_from_diff(draft_text: str, edited_text: str, profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extract removed words (banned candidates), added words/phrases, and cadence deltas."""
    d_words = _WORDS.findall(draft_text.lower())
    e_words = _WORDS.findall(edited_text.lower())
    sm = difflib.SequenceMatcher(None, d_words, e_words)
    removed: list[str] = []
    added: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in {"replace", "delete"}:
            removed.extend(d_words[i1:i2])
        if tag in {"replace", "insert"}:
            added.extend(e_words[j1:j2])
    cand_banned = [w for w, c in Counter(removed).items() if len(w) >= 4 and w not in set(e_words)]
    cand_sig: list[str] = []
    if len(added) >= 2:
        for i in range(len(added) - 1):
            bg = f"{added[i]} {added[i+1]}"
            if bg not in cand_sig:
                cand_sig.append(bg)
    proposed = dict(profile or {})
    proposed["banned_words"] = sorted({*(proposed.get("banned_words") or []), *cand_banned})
    proposed["signature_phrases"] = list(dict.fromkeys([*(proposed.get("signature_phrases") or []), *cand_sig[:3]]))
    corr = f"Edit delta: {len(d_words)}->{len(e_words)} words; cut {', '.join(cand_banned[:3]) or 'none'}"
    proposed["corrections"] = [*(proposed.get("corrections") or []), corr]
    return {
        "removed_words": cand_banned,
        "added_words": list(dict.fromkeys(added)),
        "proposed_profile": proposed,
    }

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name", default="default")
    p.add_argument("--kind", choices=("personal", "org"), default="personal")
    p.add_argument("--samples-dir", type=Path, default=None)
    p.add_argument("--samples", type=Path, default=None)
    p.add_argument("--out", type=Path, default=None, help="Output directory or JSON file path (defaults to user_paths.config_dir()/voice-cards)")
    p.add_argument("--out-root", type=Path, default=None)
    p.add_argument("--banned-words", default="")
    p.add_argument("--signature-phrases", default="")
    p.add_argument("--corrections", default="")
    p.add_argument("--learn-diff", nargs=2, metavar=("DRAFT", "EDITED"), default=None)
    p.add_argument("--profile", type=Path, default=None)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    if a.learn_diff:
        draft = Path(a.learn_diff[0]).read_text(encoding="utf-8")
        edited = Path(a.learn_diff[1]).read_text(encoding="utf-8")
        existing = json.loads(a.profile.read_text(encoding="utf-8")) if a.profile and a.profile.is_file() else {}
        res = learn_from_diff(draft, edited, existing)
        if a.profile:
            a.profile.parent.mkdir(parents=True, exist_ok=True)
            a.profile.write_text(json.dumps(res["proposed_profile"], indent=2) + "\n", encoding="utf-8")
        print(json.dumps(res, indent=2))
        return 0

    samples = _load_samples(a.samples_dir, a.samples)
    if not samples:
        print("no samples found; pass --samples-dir or --samples", file=sys.stderr)
        return 2
    profile = extract_voice_card(
        samples,
        name=a.name,
        kind=a.kind,
        banned_words=[x for x in a.banned_words.split(",") if x.strip()],
        signature_phrases=[x for x in a.signature_phrases.split(",") if x.strip()],
        corrections=[x for x in a.corrections.split(",") if x.strip()],
    )
    if a.out is not None:
        if a.out.suffix.lower() == ".json":
            json_path = a.out
            vp_dir = a.out.parent
        else:
            vp_dir = a.out
            json_path = vp_dir / f"{a.name}.json"
    elif a.out_root is not None:
        vp_dir = a.out_root / ".chaos-engine-user" / "voice-profiles"
        json_path = vp_dir / f"{a.name}.json"
    else:
        vp_dir = _default_voice_cards_dir()
        json_path = vp_dir / f"{a.name}.json"
    vp_dir.mkdir(parents=True, exist_ok=True)
    md_path = vp_dir / "VOICE-CARD.md"
    json_path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_voice_card_md(profile), encoding="utf-8")
    if a.json:
        print(json.dumps({"json": str(json_path), "card": str(md_path), "profile": profile}, indent=2))
    else:
        print(f"wrote {json_path} and {md_path}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
