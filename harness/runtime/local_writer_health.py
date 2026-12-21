"""Local writer health gate. Fixture checks do no network (#576)."""
from __future__ import annotations
def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)
def _swap_fraction(value: object) -> float | None:
    number = _number(value)
    if number is None:
        return None
    if number > 1:
        return number / 100.0
    return number
def _metric(value: object) -> str:
    number = _number(value)
    if number is None:
        return str(value)
    text = f"{number:.4f}".rstrip("0").rstrip(".")
    return text or "0"
def _paid(metric: str) -> dict[str, str]:
    reason = f"local-degraded({metric})"
    return {"rung": "paid", "reason": reason, "log": f"rung=paid reason={reason}"}
MIN_N_CTX = 8192
def require_n_ctx(n_ctx: object) -> int:
    try:
        value = int(n_ctx)
    except (TypeError, ValueError) as exc:
        raise ValueError("CE_LOCAL_CTX_TOO_SMALL") from exc
    if value < MIN_N_CTX:
        raise ValueError("CE_LOCAL_CTX_TOO_SMALL")
    return value
def select_rung(fixture: dict) -> dict[str, str]:
    """Paid when generation is under half the benchmark or swap free is under 10 percent.
    A healthy fixture stays on the local rung. This function reads only ``fixture``.
    """
    generation = _number(fixture.get("generation_tok_s"))
    benchmark = _number(fixture.get("benchmark_tok_s"))
    throttled = bool(fixture.get("throttled"))
    if generation is not None and benchmark is not None and benchmark > 0:
        throttled = throttled or generation < benchmark * 0.5
    if throttled:
        shown = generation if generation is not None else fixture.get("generation_tok_s")
        return _paid(f"generation_tok_s={_metric(shown)}")
    swap_free = _swap_fraction(fixture.get("swap_free"))
    if swap_free is not None and swap_free < 0.10:
        return _paid(f"swap_free={_metric(swap_free)}")
    if "n_ctx" in fixture:
        try:
            require_n_ctx(fixture.get("n_ctx"))
        except ValueError:
            return _paid("CE_LOCAL_CTX_TOO_SMALL")
    return {"rung": "local", "reason": "", "log": "rung=local"}
