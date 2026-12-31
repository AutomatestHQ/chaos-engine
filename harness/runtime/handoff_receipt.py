#!/usr/bin/env python3
"""One handoff receipt (ShaftHQ/SHAFT_ENGINE#8054).
The timings ledger stays ``tool.py usage``. This file stores ``usageRef`` and
one outcome line, not a second meter. Resume text comes from the receipt alone.
"""
from __future__ import annotations
import re
import sys
import uuid
from pathlib import Path
_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)
import honesty  # noqa: E402
import session_token_usage  # noqa: E402
SCHEMA_VERSION = honesty.SCHEMA_VERSION
NewerReceiptError = honesty.NewerReceiptError
_INVISIBLE_RE = re.compile(r"[\ufeff\u200b\u200c\u200d\u2060\u00ad\u200e\u200f]+")
_PLACEHOLDER_RE = re.compile(
    r"^(?:[\(\[\"'<`*{_]\s*)*(?:tbd|pending|not verified|unverified|should work|should pass|"
    r"looks right|looks correct|seems to work|to be verified|will verify|n/a)"
    r"(?:$|[\s,;:!?\"\'\)\]>}`*]|(?:_|\.{2,}|\u2026)(?:$|[\s,;:!?\)\]>}\"'`*])|[.\u2026]+(?:\s|$|[\)\]>}\"'`*]))",
    re.I,
)
def _validate_delivery_id(delivery_id: str | None) -> str | None:
    if delivery_id is None:
        return None
    if not isinstance(delivery_id, str):
        raise ValueError("delivery_id must be a UUID string")
    return str(uuid.UUID(delivery_id))
def _validate_event_ids(event_ids: list[int] | None) -> list[int] | None:
    if event_ids is None:
        return None
    if not isinstance(event_ids, (list, tuple)):
        raise ValueError("event_ids must be a sequence of positive ints")
    cleaned: set[int] = set()
    for val in event_ids:
        if type(val) is not int or val <= 0:
            raise ValueError("event_ids must contain positive ints only")
        cleaned.add(val)
    return sorted(cleaned)
def normalize_and_validate_evidence(text: object, *, max_chars: int = 400) -> str:
    """Normalize/truncate evidence and reject empty or leading placeholders pre- and post-truncation."""
    if not isinstance(text, str):
        raise ValueError("evidence must be a string")
    if type(max_chars) is not int or max_chars < 0:
        raise ValueError("max_chars must be a non-negative int")
    full_norm = " ".join(_INVISIBLE_RE.sub("", text).split())
    norm = full_norm[:max_chars].strip()
    if not norm:
        raise ValueError("placeholder evidence: empty")
    if _PLACEHOLDER_RE.match(full_norm) or _PLACEHOLDER_RE.match(norm):
        raise ValueError(f"placeholder evidence rejected: {norm!r}")
    return norm
def is_placeholder_evidence(text: object, *, max_chars: int = 400) -> bool:
    try:
        normalize_and_validate_evidence(text, max_chars=max_chars)
        return False
    except ValueError:
        return True
def verify_delivery(
    receipt: dict | None,
    *,
    expected_delivery_id: str | None = None,
    seen_event_ids: list[int] | None = None,
) -> dict:
    """Verify delivery_id/event_ids receipt ack, failing closed with uncertain_delivery."""
    if not isinstance(receipt, dict):
        return {"ok": False, "uncertain_delivery": True, "reason": "missing_receipt"}
    if receipt.get("uncertainDelivery", False) is not False:
        return {"ok": False, "uncertain_delivery": True, "reason": "marked_uncertain"}
    if expected_delivery_id is None and seen_event_ids is None:
        return {"ok": False, "uncertain_delivery": True, "reason": "no_expectations"}
    if expected_delivery_id is None and seen_event_ids == []:
        return {"ok": False, "uncertain_delivery": True, "reason": "empty_expectations"}
    if expected_delivery_id is not None:
        try:
            exp = _validate_delivery_id(expected_delivery_id)
            rec_did = _validate_delivery_id(receipt.get("deliveryId"))
        except ValueError:
            return {"ok": False, "uncertain_delivery": True, "reason": "delivery_id_invalid"}
        if rec_did is None or rec_did != exp:
            return {"ok": False, "uncertain_delivery": True, "reason": "delivery_id_mismatch"}
    if seen_event_ids is not None:
        try:
            want = _validate_event_ids(seen_event_ids) or []
        except ValueError:
            return {"ok": False, "uncertain_delivery": True, "reason": "event_ids_invalid"}
        got = receipt.get("eventIds")
        if not isinstance(got, list) or not all(type(v) is int and v > 0 for v in got) or got != want:
            return {"ok": False, "uncertain_delivery": True, "reason": "event_ids_mismatch"}
    return {"ok": True, "uncertain_delivery": False, "reason": "acked"}
def build(
    *,
    task: str,
    head_sha: str,
    branch: str = "",
    pr: str = "",
    changed_paths: list | None = None,
    verified: list | None = None,
    open_next: str = "",
    blockers: list | None = None,
    outcome: str = "unknown",
    usage_ref: str = "",
    coverage: str = "unknown",
    unknowns: list | None = None,
    how_obtained: str | None = None,
    limitations: list | None = None,
    review_budget: dict | None = None,
    review_rounds_used: int | None = None,
    follow_ups: list | None = None,
    waste: dict | None = None,
    wip: dict | None = None,
    pr_size: int | str | None = None,
    cycle_time_seconds: int | str | None = None,
    feedback_receipt: dict | str | None = None,
    delivery_id: str | None = None,
    event_ids: list[int] | None = None,
    uncertain_delivery: bool = False,
    output_identity: str | None = None,
    unverified: list[str] | None = None,
) -> dict:
    """Allow-listed handoff object. Waste fields are digests, not transcripts."""
    complete = coverage == "complete"
    receipt = {
        "schemaVersion": SCHEMA_VERSION,
        "task": task,
        "headSha": head_sha or "unknown",
        "branch": branch or "",
        "pr": pr or "",
        "changedPaths": list(changed_paths or []),
        "verified": list(verified or []),
        "open": {"next": open_next or "unknown", "blockers": list(blockers or [])},
        "outcome": outcome or "unknown",
        "usageRef": usage_ref or "",
        "coverage": coverage or "unknown",
        "howObtained": how_obtained or ("measured" if complete else "guessed"),
        "limitations": list(limitations) if limitations is not None else ([] if complete else ["unmeasured"]),
        "unknowns": list(unknowns) if unknowns is not None else (
            [] if complete else [{"label": "verification", "settle": "re-run gate"}]
        ),
    }
    if review_budget is not None:
        receipt["reviewBudget"] = review_budget
    if review_rounds_used is not None:
        receipt["reviewRoundsUsed"] = review_rounds_used
    if follow_ups is not None:
        receipt["followUps"] = list(follow_ups)
    receipt["waste"] = _digest_waste(waste)
    receipt["wip"] = _digest_wip(wip)
    receipt["prSize"] = _digest_number(pr_size)
    receipt["cycleTimeSeconds"] = _digest_number(cycle_time_seconds)
    feedback = feedback_receipt
    if feedback is None and isinstance(waste, dict):
        if "feedbackReceipt" in waste:
            feedback = waste.get("feedbackReceipt")
        elif "feedback_receipt" in waste:
            feedback = waste.get("feedback_receipt")
    receipt["feedbackReceipt"] = (
        session_token_usage.feedback_receipt(feedback) if feedback is not None else "unmeasured"
    )
    did = _validate_delivery_id(delivery_id)
    if did is not None:
        receipt["deliveryId"] = did
    eids = _validate_event_ids(event_ids)
    if eids is not None:
        receipt["eventIds"] = eids
    if uncertain_delivery:
        receipt["uncertainDelivery"] = True
    if output_identity is not None:
        receipt["outputIdentity"] = str(output_identity)
    if unverified is not None:
        receipt["unverified"] = [str(u) for u in unverified if str(u).strip()]
    return receipt
def _digest_number(value: object) -> int | str:
    if value is None or value == "unmeasured":
        return "unmeasured"
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("digest fields are non-negative ints or unmeasured")
    return value
def _digest_waste(waste: dict | None) -> dict:
    body = waste if isinstance(waste, dict) else {}
    return {
        "tokenWaste": _digest_number(body.get("tokenWaste", body.get("token_waste"))),
        "contextWaste": _digest_number(body.get("contextWaste", body.get("context_waste"))),
        "reworkWaste": _digest_number(body.get("reworkWaste", body.get("rework_waste"))),
        "softwareWastes": (
            session_token_usage.normalize_software_wastes(
                body.get("softwareWastes", body.get("software_wastes"))
            )
            if "softwareWastes" in body or "software_wastes" in body
            else "unmeasured"
        ),
        "source": (
            str(body.get("source"))
            if body.get("source") in {"unmeasured", "digest", "fixture"}
            else "unmeasured"
        ),
    }
def _digest_wip(wip: dict | None) -> dict:
    body = wip if isinstance(wip, dict) else {}
    return {
        "items": _digest_number(body.get("items")),
        "branches": _digest_number(body.get("branches")),
        "openPrs": _digest_number(body.get("openPrs", body.get("open_prs"))),
    }
def from_step(
    *,
    task: str,
    head: str,
    branch: str = "",
    pr: str = "",
    next_step: str = "",
) -> dict:
    """Cheap receipt from checkpoint fields. Verification stays unknown."""
    return build(
        task=task,
        head_sha=head or "unknown",
        branch=branch,
        pr=pr,
        open_next=next_step or "unknown",
        coverage="unknown",
        outcome="unknown",
        usage_ref="",
    )
def path_for(directory: Path, task: str) -> Path:
    return Path(directory) / f"{task}.handoff.json"
def write(directory: Path, task: str, receipt: dict) -> Path:
    target = path_for(directory, task)
    honesty.save(target, receipt)
    return target
def read(directory: Path, task: str) -> dict | None:
    target = path_for(directory, task)
    if target.is_symlink():
        raise OSError(f"refusing symlink receipt path: {target}")
    if not target.is_file():
        return None
    return honesty.load(target)
def verification_status(receipt: dict) -> str:
    """Partial coverage and any unknown stay unknown. Never a guessed pass."""
    if not isinstance(receipt, dict):
        return "unknown"
    if (receipt.get("coverage") or "unknown") != "complete" or receipt.get("unknowns"):
        return "unknown"
    verified = receipt.get("verified")
    if not isinstance(verified, list) or not verified:
        return "unknown"
    for item in verified:
        if not isinstance(item, dict):
            return "unknown"
        if item.get("status") == "not_measured":
            return "failed"
        if item.get("howObtained") not in {"measured", "computed"}:
            return "unknown"
        if "evidence" in item and is_placeholder_evidence(item.get("evidence")):
            return "unknown"
        if item.get("exit") not in (0, "0"):
            return "failed"
    if isinstance(receipt.get("verification"), list) and receipt["verification"]:
        try:
            from . import vdc_verifier
        except ImportError:
            import vdc_verifier
        vdc = vdc_verifier.evaluate_vdc_rows(receipt["verification"], unverified=receipt.get("unverified") or ())
        if not vdc["ok"]:
            return "failed"
    return "passed"
def _assumption_lines(receipt: dict) -> list[str]:
    rows = receipt.get("rows")
    if not isinstance(rows, list):
        rows = receipt.get("assumptions") if isinstance(receipt.get("assumptions"), list) else []
    lines: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or str(row.get("tag") or "").casefold() != "assumption":
            continue
        text = " ".join(str(row.get("text") or row.get("label") or "").split())
        if text:
            lines.append(f"assumption: {text}")
    return lines or ["assumptions: none"]
def attach_ledger(receipt: dict, ledger_dict: dict) -> dict:
    """Attach deterministic out-of-summarizer Rules-Releases-Receipts JSON ledger."""
    out = dict(receipt)
    out["rulesReleasesReceipts"] = dict(ledger_dict)
    return out
def resume_from_receipt(receipt: dict) -> str:
    """SHA, open step, verification, outcome, and assumption rows. No token meter."""
    if not isinstance(receipt, dict):
        receipt = {}
    opened = receipt.get("open") if isinstance(receipt.get("open"), dict) else {}
    outcome = " ".join(str(receipt.get("outcome") or "unknown").split()) or "unknown"
    lines = [
        f"SHA: {receipt.get('headSha') or 'unknown'}",
        f"open: {opened.get('next') or 'unknown'}",
        f"verification: {verification_status(receipt)}",
        f"outcome: {outcome}",
        *_assumption_lines(receipt),
    ]
    return "\n".join(lines[:10]) + "\n"
