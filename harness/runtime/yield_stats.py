"""Pure-stdlib yield statistics, claim hashing & anti-proxy heuristic linting.

Clean-room Python implementation using only stdlib (`math`, `hashlib`, `re`, `dataclasses`).
"""

from __future__ import annotations

import dataclasses
import hashlib
import math
import re
from typing import Any

DEFAULT_Z = 1.959963984540054
DEFAULT_PI0 = 0.30

_FREQ_HEDGE_RE = re.compile(
    r"\b(?:often\s+because|usually\s+when|sometimes\s+if|mostly\s+when|typically\s+because)\b",
    re.IGNORECASE,
)
_CLAIM_STRIP_HEDGE_RE = re.compile(
    r"\b(?:often\s+because|usually\s+when|mostly\s+when|typically\s+because)\b",
    re.IGNORECASE,
)
_EG_START_RE = re.compile(
    r"\(\s*(?:e\.g\.|for\s+example|such\s+as)(?=\s|,|$)",
    re.IGNORECASE,
)
_MAX_FISHER_SPAN = 50_000
_PROXY_ONLY_RE = re.compile(
    r"\b(?:char(?:acter)?\s*length|line\s*count|step\s*count|token\s*count|byte\s*length|word\s*count)\b",
    re.IGNORECASE,
)
_BEHAVIORAL_ANCHOR_RE = re.compile(
    r"\b(?:assert|exit\s*code|exception|error|timeout|schema|hash|invariant|status\s*code|return\s*value|stderr|stdout)\b",
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")


@dataclasses.dataclass(frozen=True)
class YieldEvaluation:
    """Structured yield summary for a 2x2 verification confusion matrix."""

    tp: int
    fp: int
    fn: int
    tn: int
    n_fail: int
    n_pass: int
    distinct_failed_tasks: int
    recall: float | None
    fpr: float | None
    recall_ci: tuple[float, float] | None
    fpr_ci: tuple[float, float] | None
    fisher_p: float | None
    odds_ratio: float | None
    ppv_pi0: float | None
    tier: str
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "tn": self.tn,
            "nFail": self.n_fail,
            "nPass": self.n_pass,
            "distinctFailedTasks": self.distinct_failed_tasks,
            "recall": self.recall,
            "fpr": self.fpr,
            "recallCi": list(self.recall_ci) if self.recall_ci is not None else None,
            "fprCi": list(self.fpr_ci) if self.fpr_ci is not None else None,
            "fisherP": self.fisher_p,
            "oddsRatio": self.odds_ratio,
            "ppvAtPi0": self.ppv_pi0,
            "tier": self.tier,
            "status": self.status,
        }


def _check_non_negative_int(name: str, value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a non-negative integer, not bool")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{name} must be a finite non-negative integer")
        value = int(value)
    if not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _check_pi0(pi0: float) -> float:
    if isinstance(pi0, bool) or not isinstance(pi0, (int, float)):
        raise ValueError("pi0 must be a finite float strictly in (0, 1)")
    val = float(pi0)
    if not math.isfinite(val) or not (0.0 < val < 1.0):
        raise ValueError("pi0 must lie strictly in (0, 1)")
    return val


def wilson_interval(k: int, n: int, z: float = DEFAULT_Z) -> tuple[float, float] | None:
    """Wilson score confidence interval for binomial proportion k/n."""
    k_i = _check_non_negative_int("k", k)
    n_i = _check_non_negative_int("n", n)
    if isinstance(z, bool) or not isinstance(z, (int, float)) or not math.isfinite(z) or z <= 0:
        raise ValueError("z must be a positive finite number")
    if k_i > n_i:
        raise ValueError("k cannot exceed n")
    if n_i == 0:
        return None
    p = k_i / n_i
    z_f = float(z)
    z2 = z_f * z_f
    denom = 1.0 + z2 / n_i
    center = (p + z2 / (2.0 * n_i)) / denom
    margin = (z_f / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n_i)) / n_i)
    return (max(0.0, center - margin), min(1.0, center + margin))


def _log_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def _log_hypergeom_pmf(k: int, n_fail: int, n_pass: int, col_pos: int) -> float:
    total = n_fail + n_pass
    return _log_comb(n_fail, k) + _log_comb(n_pass, col_pos - k) - _log_comb(total, col_pos)


def fisher_exact_two_sided(tp: int, fp: int, fn: int, tn: int) -> float | None:
    """Exact two-sided Fisher test p-value via log-space hypergeometric PMF."""
    tp_i = _check_non_negative_int("tp", tp)
    fp_i = _check_non_negative_int("fp", fp)
    fn_i = _check_non_negative_int("fn", fn)
    tn_i = _check_non_negative_int("tn", tn)
    n_fail = tp_i + fn_i
    n_pass = fp_i + tn_i
    col_pos = tp_i + fp_i
    if n_fail == 0 or n_pass == 0:
        return None
    lo = max(0, col_pos - n_pass)
    hi = min(n_fail, col_pos)
    if (hi - lo) > _MAX_FISHER_SPAN:
        return None
    try:
        log_p_obs = _log_hypergeom_pmf(tp_i, n_fail, n_pass, col_pos)
        log_tol = log_p_obs + 1e-12
        total_p = sum(
            math.exp(lp)
            for k in range(lo, hi + 1)
            if (lp := _log_hypergeom_pmf(k, n_fail, n_pass, col_pos)) <= log_tol
        )
    except (OverflowError, ValueError):
        return None
    return min(1.0, total_p)


def haldane_anscombe_or(tp: int, fp: int, fn: int, tn: int) -> float | None:
    """Odds ratio with Haldane-Anscombe +0.5 correction computed in log space."""
    tp_i = _check_non_negative_int("tp", tp)
    fp_i = _check_non_negative_int("fp", fp)
    fn_i = _check_non_negative_int("fn", fn)
    tn_i = _check_non_negative_int("tn", tn)
    if (tp_i + fn_i) == 0 or (fp_i + tn_i) == 0:
        return None
    try:
        log_or = (
            math.log(tp_i + 0.5)
            + math.log(tn_i + 0.5)
            - math.log(fp_i + 0.5)
            - math.log(fn_i + 0.5)
        )
        return math.exp(log_or)
    except (OverflowError, ValueError):
        return None


def ppv_at_pi0(tp: int, fp: int, fn: int, tn: int, pi0: float = DEFAULT_PI0) -> float | None:
    """Bayes-adjusted positive predictive value at base failure rate ``pi0``."""
    tp_i = _check_non_negative_int("tp", tp)
    fp_i = _check_non_negative_int("fp", fp)
    fn_i = _check_non_negative_int("fn", fn)
    tn_i = _check_non_negative_int("tn", tn)
    pi0_f = _check_pi0(pi0)
    n_fail = tp_i + fn_i
    n_pass = fp_i + tn_i
    if n_fail == 0 or n_pass == 0:
        return None
    recall = tp_i / n_fail
    fpr = fp_i / n_pass
    denom = pi0_f * recall + (1.0 - pi0_f) * fpr
    if denom == 0.0:
        return None
    return (pi0_f * recall) / denom


def evaluate_yield(
    tp: int,
    fp: int,
    fn: int,
    tn: int,
    distinct_failed_tasks: int = 0,
    pi0: float = DEFAULT_PI0,
) -> dict[str, Any]:
    """Evaluate a 2x2 verification table and return a dict (never fabricates 0.0 on empty arms)."""
    tp_i = _check_non_negative_int("tp", tp)
    fp_i = _check_non_negative_int("fp", fp)
    fn_i = _check_non_negative_int("fn", fn)
    tn_i = _check_non_negative_int("tn", tn)
    dft = _check_non_negative_int("distinct_failed_tasks", distinct_failed_tasks)
    pi0_f = _check_pi0(pi0)
    n_fail = tp_i + fn_i
    n_pass = fp_i + tn_i
    if n_fail == 0 or n_pass == 0:
        return YieldEvaluation(
            tp=tp_i,
            fp=fp_i,
            fn=fn_i,
            tn=tn_i,
            n_fail=n_fail,
            n_pass=n_pass,
            distinct_failed_tasks=dft,
            recall=None,
            fpr=None,
            recall_ci=None,
            fpr_ci=None,
            fisher_p=None,
            odds_ratio=None,
            ppv_pi0=None,
            tier="INSUFFICIENT_DATA",
            status="unavailable",
        ).to_dict()

    recall = tp_i / n_fail
    fpr = fp_i / n_pass
    r_ci = wilson_interval(tp_i, n_fail)
    f_ci = wilson_interval(fp_i, n_pass)
    fisher_p = fisher_exact_two_sided(tp_i, fp_i, fn_i, tn_i)
    or_val = haldane_anscombe_or(tp_i, fp_i, fn_i, tn_i)
    ppv = ppv_at_pi0(tp_i, fp_i, fn_i, tn_i, pi0=pi0_f)

    if dft < 2 or n_fail < 2:
        tier = "INSUFFICIENT_DATA"
    elif ppv is not None and ppv >= 0.70 and fisher_p is not None and fisher_p < 0.05 and fpr <= 0.15:
        tier = "GOOD"
    elif ppv is not None and ppv >= 0.50 and recall > fpr:
        tier = "OK"
    else:
        tier = "WEAK"

    return YieldEvaluation(
        tp=tp_i,
        fp=fp_i,
        fn=fn_i,
        tn=tn_i,
        n_fail=n_fail,
        n_pass=n_pass,
        distinct_failed_tasks=dft,
        recall=recall,
        fpr=fpr,
        recall_ci=r_ci,
        fpr_ci=f_ci,
        fisher_p=fisher_p,
        odds_ratio=or_val,
        ppv_pi0=ppv,
        tier=tier,
        status="available",
    ).to_dict()


def _eg_paren_spans(text: str) -> list[tuple[int, int, bool]]:
    """Return ``(start, end, balanced)`` spans for ``(e.g. ...)`` / ``(for example ...)`` / ``(such as ...)``."""
    raw = str(text or "")
    spans: list[tuple[int, int, bool]] = []
    pos = 0
    while pos < len(raw):
        m = _EG_START_RE.search(raw, pos)
        if not m:
            break
        depth = 1
        idx = m.end()
        while idx < len(raw) and depth > 0:
            if raw[idx] == "(":
                depth += 1
            elif raw[idx] == ")":
                depth -= 1
            idx += 1
        balanced = depth == 0
        spans.append((m.start(), idx if balanced else len(raw), balanced))
        if not balanced:
            break
        pos = idx
    return spans


def _strip_eg_parens(text: str) -> str:
    """Remove balanced ``(e.g. ...)`` / ``(for example ...)`` / ``(such as ...)`` spans."""
    raw = str(text or "")
    spans = _eg_paren_spans(raw)
    if not spans:
        return raw
    out: list[str] = []
    pos = 0
    for start, end, balanced in spans:
        if not balanced:
            break
        out.append(raw[pos:start])
        pos = end
    out.append(raw[pos:])
    return "".join(out)


def strip_non_universal_clauses(text: str) -> str:
    """Strip balanced parenthetical examples and non-conditional hedging before hashing a claim."""
    cleaned = _strip_eg_parens(text)
    cleaned = _CLAIM_STRIP_HEDGE_RE.sub("", cleaned)
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return re.sub(r"\s+([.,;:!?])", r"\1", cleaned)


def compute_claim_hash(text: str) -> str:
    """Stable SHA-256[:24] digest over canonicalized universal claim text."""
    canon = strip_non_universal_clauses(text).casefold()
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:24]


def lint_heuristic_predicate(text: str) -> list[str]:
    """Flag shallow proxy-only predicates, parenthetical examples, and frequency hedging."""
    raw = str(text or "")
    warnings: list[str] = []
    if _PROXY_ONLY_RE.search(raw) and not _BEHAVIORAL_ANCHOR_RE.search(raw):
        warnings.append("proxy-only-predicate")
    if any(balanced for _, _, balanced in _eg_paren_spans(raw)):
        warnings.append("parenthetical-example")
    if _FREQ_HEDGE_RE.search(raw):
        warnings.append("frequency-hedging")
    return warnings
