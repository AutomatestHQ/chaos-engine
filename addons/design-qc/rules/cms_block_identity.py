"""L79: multi-block CMS identity + desktop Fluid Engine width-ratio gate."""
from __future__ import annotations
import math
from typing import Any
def _norm(text: object) -> str:
    return " ".join(str(text or "").split())
def evaluate(obs: dict[str, Any] | None) -> dict[str, Any]:
    """Fail-closed: paste/save without matching block identity -> FAIL."""
    if not isinstance(obs, dict):
        return {"ok": False, "hits": ["missing-input"], "error": "cms block identity receipt required"}
    hits: list[str] = []
    cur, exp = obs.get("current_block_text"), obs.get("expected_pre_text")
    if cur is None: hits.append("missing-current-block-text")
    if exp is None: hits.append("missing-expected-pre-text")
    if cur is not None and exp is not None and _norm(cur) != _norm(exp): hits.append("block-identity-mismatch")
    paste = obs.get("paste") is True or obs.get("saving") is True or obs.get("save") is True
    if paste:
        if obs.get("paste") is True and obs.get("readback_before_paste") is not True: hits.append("missing-readback-before-paste")
        if (obs.get("saving") is True or obs.get("save") is True) and obs.get("readback_before_save") is not True: hits.append("missing-readback-before-save")
        if "block-identity-mismatch" in hits: hits.append("paste-or-save-with-wrong-block")
    block_id = obs.get("block_id") or obs.get("block_key")
    if paste and not block_id: hits.append("missing-block-id")
    vw = obs.get("viewport_width_px")
    cw = obs.get("container_width_px") if obs.get("container_width_px") is not None else obs.get("fe_block_width_px")
    if obs.get("fluid_engine") is True and vw is not None and cw is not None:
        if isinstance(vw, bool) or isinstance(cw, bool): hits.append("bad-fe-width-metrics")
        else:
            try:
                fvw, fcw = float(vw), float(cw)
                if not (math.isfinite(fvw) and math.isfinite(fcw) and fvw > 0 and fcw >= 0): hits.append("bad-fe-width-metrics")
                elif fvw >= 768.0 and (fcw / fvw) < 0.85: hits.append("fluid-engine-desktop-crush")
            except (TypeError, ValueError): hits.append("bad-fe-width-metrics")
    return {"ok": not hits, "hits": hits, "error": None if not hits else "L79 CMS block identity failed", "block_id": block_id}
