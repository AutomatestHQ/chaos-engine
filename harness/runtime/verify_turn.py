#!/usr/bin/env python3
"""One deterministic pass/fail body for a completed turn fixture."""
from __future__ import annotations
import json
import sys
from pathlib import Path
REQUIRED_GATES = ("pre-done", "ethics-check")
def evaluate(document: object) -> tuple[bool, list[str]]:
    if not isinstance(document, dict):
        return False, ["fixture must be one JSON object"]
    reasons: list[str] = []
    if not document.get("entry"):
        reasons.append("entry block missing")
    if not document.get("retrieve"):
        reasons.append("retrieve justification missing")
    gates = document.get("gates")
    if not isinstance(gates, list):
        reasons.append("gates list missing")
    else:
        for gate in REQUIRED_GATES:
            if gate not in gates:
                reasons.append(f"gate {gate} missing")
    root = Path(str(document.get("root") or "."))
    touched = Path(str(document.get("touched") or "x.py"))
    if isinstance(document.get("verification"), list) and document["verification"]:
        try:
            from . import vdc_verifier
        except ImportError:
            from runtime import vdc_verifier
        vdc = vdc_verifier.evaluate_vdc_rows(document["verification"], unverified=document.get("unverified") or ())
        if not vdc["ok"]:
            reasons.append(
                "vdc verification failed"
                + (" (not_measured)" if vdc["not_measured_count"] else "")
                + (" (attribution=unresolved; block blind retry)" if vdc["block_blind_retry"] else "")
            )
    from runtime.cob_crush import checker_active
    if document.get("diagwait") and checker_active(root, touched):
        settle_after_edit(lambda: int(document.get("publish_count") or 1))
    return not reasons, reasons
def _host_entry_ok(host: str) -> tuple[bool, str]:
    import os
    from runtime import git_hooks
    previous = os.environ.get("CHAOS_ENGINE_HOST")
    os.environ["CHAOS_ENGINE_HOST"] = host
    try:
        return git_hooks.check_hookless_entry_receipt(Path.cwd())
    finally:
        if previous is None:
            os.environ.pop("CHAOS_ENGINE_HOST", None)
        else:
            os.environ["CHAOS_ENGINE_HOST"] = previous
def _emit_stall_alerts(project: Path | None = None) -> None:
    try:
        from runtime import liveness
        root = Path(project) if project is not None else Path.cwd()
        for line in liveness.stall_alerts(root):
            print(line)
    except Exception:
        return
def main(arguments: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    fixture: Path | None = None
    host = ""
    index = 0
    while index < len(arguments):
        if arguments[index] == "--fixture" and index + 1 < len(arguments):
            fixture = Path(arguments[index + 1])
            index += 2
            continue
        if arguments[index] == "--host" and index + 1 < len(arguments):
            host = str(arguments[index + 1]).strip().casefold()
            index += 2
            continue
        if arguments[index] in {"-h", "--help"}:
            print("usage: tool.py verify-turn --fixture FILE")
            return 0
        print(f"verify-turn: unexpected argument {arguments[index]}", file=sys.stderr)
        return 2
    if fixture is None and host:
        from runtime.git_hooks import _HOOKLESS_GIT_HOSTS
        if host not in _HOOKLESS_GIT_HOSTS:
            print(f"verify-turn: FAIL\nunknown host {host}", file=sys.stderr)
            return 2
        ok, reason = _host_entry_ok(host)
        if not ok:
            print(f"verify-turn: FAIL\n{reason}", file=sys.stderr)
            return 2
        print("verify-turn: PASS\nhost: " + host)
        _emit_stall_alerts()
        return 0
    if fixture is None:
        print("verify-turn: --fixture is required", file=sys.stderr)
        return 2
    try:
        document = json.loads(fixture.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"verify-turn: FAIL\nfixture: unreadable ({type(error).__name__})")
        return 1
    passed, reasons = evaluate(document)
    if passed:
        print("verify-turn: PASS\nfixture: " + fixture.name + "\ngates: " + ", ".join(REQUIRED_GATES))
        _emit_stall_alerts(Path(str(document.get("root") or ".")))
        return 0
    print("verify-turn: FAIL\nfixture: " + fixture.name + "\n" + "\n".join(reasons))
    _emit_stall_alerts(Path(str(document.get("root") or ".")))
    return 1
def settle_after_edit(publish_count):
    from runtime.cob_crush import DiagnosticSettleBarrier
    return DiagnosticSettleBarrier().wait(publish_count)
if __name__ == "__main__":
    raise SystemExit(main())
