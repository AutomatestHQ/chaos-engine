"""Pure-stdlib test quality gate policy adapter for guard."""
from __future__ import annotations
from collections.abc import Mapping
from pathlib import Path
_G: dict = {}
QUALITY_TOOLS = frozenset({"Write", "Edit", "apply_patch"})
GAP_EXIT2_HOSTS = frozenset({"copilot", "cursor", "opencode"})
def quality_tool_name(tool_name: str) -> str:
    try:
        return str(_G["_kernel"]._tool_name(tool_name) or "")
    except Exception:
        return str(tool_name or "")
def quality_existing_text(event: dict, path: str) -> str | None:
    if not path:
        return None
    cwd = Path(str(event.get("cwd") or Path.cwd()))
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    try:
        if candidate.is_file() and candidate.stat().st_size <= 1_000_000:
            return candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    return None
def quality_reason(report: dict) -> str:
    parts = [f"{h.get('code')}@{h.get('line')}: {h.get('detail')}" for h in (report.get("hits") or [])[:8] if isinstance(h, dict)]
    detail = "; ".join(parts) or "test quality gate"
    return (
        f"Test quality gate blocked this edit ({report.get('path') or 'test file'}): {detail}. "
        "Fix the test or add the matching inline allow token "
        "`assert-justified: <reason>` above the test or annotation, or inside the test body "
        "(`// assert-justified: <reason>` for Java/Kotlin, `# assert-justified: <reason>` for Python)."
    )
def append_gap_exit2(host: str, reason: str) -> str:
    if host not in GAP_EXIT2_HOSTS or "GAP-EXIT2" in reason:
        return reason
    sentence = str(getattr(_G["_kernel"], "GAP_EXIT2_SENTENCE", "") or "")
    return f"{reason} {sentence}" if sentence else reason
def quality_edit_report(module, path: str, payload, existing: str | None):
    recognized = [chunk for chunk in payload.chunks if chunk.recognized]
    if recognized:
        current, report = existing, None
        for chunk in recognized:
            old_string, new_string = chunk.old_text, chunk.new_text
            report = module.evaluate_edit(path, "" if old_string is None else old_string, "" if new_string is None else new_string, current)
            if current is not None and old_string and old_string in current:
                current = current.replace(old_string, "" if new_string is None else new_string, 1)
            elif current is not None and old_string is None:
                current = "" if new_string is None else new_string
            if isinstance(report, dict) and not report.get("ok", True):
                return report
        return report
    if not payload.recognized:
        return None
    old_string = payload.old_text if isinstance(payload.old_text, str) else None
    new_string = payload.new_text if isinstance(payload.new_text, str) else None
    if old_string is None and new_string is None:
        return None
    return module.evaluate_edit(path, "" if old_string is None else old_string, "" if new_string is None else new_string, existing)
def test_quality_block(event: dict, event_name: str, tool_name: str, tool_input: object, host: str) -> int | None:
    """PreToolUse Write/Edit/apply_patch on a test path. Missing gate fails open."""
    if not _G["_preventive_event"](event_name) or quality_tool_name(tool_name) not in QUALITY_TOOLS:
        return None
    module = _G["_test_quality_api"]()
    if module is None or not isinstance(tool_input, Mapping):
        return None
    payload = _G["_kernel"].extract_file_payload(str(tool_name or ""), dict(tool_input))
    path = payload.path.strip()
    try:
        if payload.kind == "patch":
            if not isinstance(payload.patch, str):
                return None
            report = module.evaluate_patch(payload.patch)
        elif payload.kind == "edit":
            if not path or not module.is_test_path(path):
                return None
            report = quality_edit_report(module, path, payload, quality_existing_text(event, path))
            if report is None:
                return None
        elif payload.kind == "write":
            if not path or not module.is_test_path(path) or not isinstance(payload.new_text, str):
                return None
            report = module.evaluate_content(path, payload.new_text, quality_existing_text(event, path))
        else:
            return None
    except Exception:
        return None
    if not isinstance(report, dict) or report.get("ok", True):
        return None
    return _G["_deny"](event, event_name, tool_name, append_gap_exit2(host, quality_reason(report)))
_REVIEW_GATE_EXPORTS = frozenset({
    "check_anti_stub_rpc_ast",
    "check_asr_qa_placeholder_fallback",
    "check_cloud_deployment_parity",
    "check_file_fail_closed",
    "check_gh_issue_close_command",
    "check_issue_close_evidence",
    "check_vertical_slice_entrypoint",
    "check_wire_schema_parity",
})
def __getattr__(name: str):
    if name in _REVIEW_GATE_EXPORTS:
        import sys as _sys
        rp_path = Path(__file__).resolve().parents[2] / "runtime" / "review_packet.py"
        if rp_path.is_file():
            hroot = str(rp_path.parents[1])
            if hroot not in _sys.path:
                _sys.path.insert(0, hroot)
            loader = _G.get("_ce_load_module")
            if callable(loader):
                return getattr(loader("_ce_review_packet_qg", rp_path, cache=True), name)
        from runtime import review_packet as _rp
        return getattr(_rp, name)
    raise AttributeError(name)
