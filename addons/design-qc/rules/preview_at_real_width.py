"""L76: real-width preview gate + anti-vacuous desktop ratio floor."""
from __future__ import annotations
import math
from typing import Any
def evaluate(obs: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(obs, dict): return {"ok": False, "hits": ["missing-input"]}
    hits: list[str] = []
    if obs.get("orchestrator_pass") is not True and obs.get("orchestrator_accepted") is not True: hits.append("missing-orchestrator-pass")
    preview_w = obs.get("preview_width_px") if obs.get("preview_width_px") is not None else obs.get("render_width_px")
    real_w = obs.get("real_container_width_px") if obs.get("real_container_width_px") is not None else obs.get("container_width_px")
    if isinstance(preview_w, bool) or isinstance(real_w, bool): return {"ok": False, "hits": hits + ["missing-width-pair"]}
    try: pw, rw = float(preview_w), float(real_w)
    except (TypeError, ValueError): return {"ok": False, "hits": hits + ["missing-width-pair"]}
    if not (math.isfinite(pw) and math.isfinite(rw) and pw > 0 and rw > 0): return {"ok": False, "hits": hits + ["missing-width-pair"]}
    if abs(pw - rw) > 1.0: hits.append(f"preview-width-mismatch:{pw:g}!={rw:g}")
    vw = obs.get("viewport_width_px")
    if vw is not None:
        if isinstance(vw, bool): hits.append("bad-viewport-width")
        else:
            try:
                fvw = float(vw)
                if not math.isfinite(fvw) or fvw <= 0: hits.append("bad-viewport-width")
                elif fvw >= 768.0 and (rw / fvw) < 0.75: hits.append("vacuous-narrow-desktop-container")
            except (TypeError, ValueError): hits.append("bad-viewport-width")
    if obs.get("live_paste") is True and hits: hits.append("live-paste-without-real-width-pass")
    if obs.get("live_broke") is True:
        if obs.get("reverted_same_turn") is not True: hits.append("live-break-not-reverted-same-turn")
        if obs.get("reported_same_turn") is not True: hits.append("live-break-not-reported-same-turn")
    return {"ok": not hits, "hits": hits}
