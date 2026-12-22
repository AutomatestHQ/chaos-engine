"""Lossless spill & Mark-Now-Sweep-Later M=10 observation masking + DTOC rehydration."""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path
from scripts.safe_fs import write_private

LIMIT = 2000
PREVIEW = 160
WINDOW_M = 10
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

def should_sweep_marked(reclaimable_tokens: int, prefix_after_tokens: int, *, horizon: int = 6, active_fill_ratio: float = 0.0) -> bool:
    """Trigger batched sweep iff H*0.10*R > 1.15*P_after or active fill > 0.72."""
    if active_fill_ratio > 0.72:
        return True
    return (max(1, horizon) * 0.10 * float(reclaimable_tokens)) > (1.15 * float(prefix_after_tokens))

def _pointer_text(text: str, exit_code: int | None) -> str:
    lines = text.splitlines()
    head = "\n".join(lines[:5])
    tail = "\n".join(lines[-12:]) if len(lines) > 5 else ""
    return f"exit={exit_code}\n---head---\n{head}\n---tail---\n{tail}"

def rehydrate_spill(spill_dir: Path, digest: str, *, start_line: int = 1, max_lines: int = 80) -> str:
    """DTOC reversible slice reader for spilled tool outputs (strict 64-hex & containment)."""
    d = str(digest or "").strip()
    if not _HEX64.fullmatch(d):
        raise ValueError(f"invalid spill digest: {digest!r}")
    base = Path(spill_dir).resolve()
    fp = base / f"{d}.txt"
    if fp.is_symlink() or not fp.resolve().is_relative_to(base) or not fp.is_file():
        raise FileNotFoundError(d)
    lines = fp.read_text(encoding="utf-8").splitlines()
    s = max(1, int(start_line))
    return "\n".join(lines[s - 1:s - 1 + max(1, int(max_lines))])

def _est_turn_tokens(item: dict) -> int:
    return (len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 3) // 4

def mark_and_sweep_turns(turns: list[dict], scratch: Path, current_turn: int, *, window_m: int = WINDOW_M, horizon: int = 6, active_fill_ratio: float = 0.0) -> dict:
    """Keep trailing M=10 turns byte-immutable; sweep older marked outputs only when amortized."""
    scratch.mkdir(parents=True, exist_ok=True)
    marked_idx = [
        i for i, it in enumerate(turns)
        if it.get("turn") is not None and (current_turn - int(it["turn"])) > window_m and len(str(it.get("output") or "")) > LIMIT
    ]
    reclaim = 0
    for i in marked_idx:
        txt = str(turns[i].get("output") or "")
        ptr = _pointer_text(txt, turns[i].get("exit_code"))
        reclaim += max(0, (len(txt.encode("utf-8")) - len(ptr.encode("utf-8")) - PREVIEW) // 4)
    p_after = sum(_est_turn_tokens(turns[i]) for i in range(max(marked_idx, default=-1) + 1, len(turns))) if marked_idx else 0
    swept = bool(marked_idx) and should_sweep_marked(reclaim, p_after, horizon=horizon, active_fill_ratio=active_fill_ratio)
    out = [dict(x) for x in turns]
    if swept:
        for i in marked_idx:
            text = str(out[i].get("output") or "")
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            ref = write_private(scratch / f"{digest}.txt", text, [scratch])
            out[i] = {"turn": out[i].get("turn"), "preview_head_160": text[:PREVIEW], "pointer": _pointer_text(text, out[i].get("exit_code")), "total_bytes": len(text.encode("utf-8")), "sha256": digest, "local_artifact_ref": str(ref)}
    return {"turns": out, "swept": swept, "marked_count": len(marked_idx), "reclaimable_tokens": reclaim}

def spill(turns: list[dict], scratch: Path, current_turn: int) -> list[dict]:
    out = []
    scratch.mkdir(parents=True, exist_ok=True)
    for item in turns:
        text = str(item.get("output") or "")
        age = current_turn - int(item["turn"]) if item.get("turn") is not None else 0
        if len(text) > LIMIT and age >= 2:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            ref = write_private(scratch / f"{digest}.txt", text, [scratch])
            out.append({
                "turn": item.get("turn"),
                "preview_head_160": text[:PREVIEW],
                "pointer": _pointer_text(text, item.get("exit_code")),
                "total_bytes": len(text.encode("utf-8")),
                "sha256": digest,
                "local_artifact_ref": str(ref),
            })
        else:
            out.append(dict(item))
    return out
