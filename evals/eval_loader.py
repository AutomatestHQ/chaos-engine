"""Eval YAML loader. CE_EVAL_SAFE_MODE blocks inline code and oversized derivedMetrics."""
from __future__ import annotations
import os
import re
INLINE = re.compile(r"(?i)(?:javascript:|python:|ruby:|!!python|eval\(|exec\()")
def safe_mode(environ: dict | None = None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("CE_EVAL_SAFE_MODE") or "").strip() in {"1", "true", "yes"}
def load_eval_doc(text: str, *, environ: dict | None = None) -> dict:
    raw = str(text or "")
    if safe_mode(environ):
        if INLINE.search(raw):
            raise ValueError("CE_EVAL_SAFE_MODE blocks inline code")
        for match in re.finditer(r"(?im)^derivedMetrics:\s*(.*)$", raw):
            if len(match.group(1)) > 1024:
                raise ValueError("CE_EVAL_SAFE_MODE blocks derivedMetrics > 1024 chars")
        if re.search(r"(?i)derivedMetrics:[\s\S]{0,40}call:", raw):
            raise ValueError("CE_EVAL_SAFE_MODE blocks derivedMetrics call nodes")
    doc: dict = {}
    for line in raw.splitlines():
        if ":" not in line or line.strip().startswith("#"):
            continue
        key, val = line.split(":", 1)
        doc[key.strip()] = val.strip()
    return doc
def invert_assertion(name: str, result: str, *, error: bool = False) -> str:
    label = str(name or "")
    if error:
        return "error"
    if label.startswith("not-"):
        return "fail" if result == "pass" else "pass" if result == "fail" else result
    return result
def exit_code(*, assertion_failed: bool, verifier_error: bool) -> int:
    if verifier_error:
        return 1
    if assertion_failed:
        return 100
    return 0
