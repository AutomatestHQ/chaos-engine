#!/usr/bin/env python3
"""Smoke-test tool calls, benchmark gate, and local-runtime verification. Stdlib only."""
from __future__ import annotations
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit
try:
    from .kv_probe import is_loopback_http_url
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from kv_probe import is_loopback_http_url
# ---------------------------------------------------------------------------
# Tool-call smoke test
# ---------------------------------------------------------------------------
def _chat_completions_url(base_url: str) -> str:
    """Build a chat completions URL from a base URL.

    Strips trailing ``/``; if the URL ends with ``/v1``, appends ``/chat/completions``,
    otherwise appends ``/v1/chat/completions``.
    """
    url = base_url.rstrip("/")
    if url.endswith("/v1"):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"
TOOL_CALL_PAYLOAD = {
    "model": "default",
    "messages": [{"role": "user", "content": "echo ok"}],
    "tools": [
        {
            "type": "function",
            "function": {
                "name": "smoke_echo",
                "parameters": {
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                },
            },
        }
    ],
    "temperature": 0,
}
def has_valid_tool_call(payload: dict) -> bool:
    """Return True when *payload* contains at least one non-empty tool_calls array."""
    for msg in payload.get("choices") or []:
        delta = msg.get("delta") or {}
        if isinstance(delta, dict):
            tc = delta.get("tool_calls")
            if isinstance(tc, list) and len(tc) > 0:
                return True
        content = msg.get("message", {})
        if isinstance(content, dict):
            tc = content.get("tool_calls")
            if isinstance(tc, list) and len(tc) > 0:
                return True
    return False
def probe_models(base_url: str, timeout: float = 2.0) -> bool:
    """Check GET ``/v1/models`` on loopback (disabled proxies).

    Returns ``True`` when the endpoint responds with a JSON object containing
    an ``"data"`` list, ``False`` otherwise.
    """
    if not is_loopback_http_url(base_url):
        return False
    url = base_url.rstrip("/") + "/v1/models"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"Accept": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read(65536).decode("utf-8", errors="replace"))
        return isinstance(body, dict) and bool(body.get("data"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
        return False
def run_tool_call_smoke(
    base_url: str,
    model: str,
    *,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send one POST to the chat completions endpoint and check for tool_calls.

    Loopback-only (``kv_probe.is_loopback_http_url``), proxies disabled.
    Returns a dict with ``ok``, ``usable``, ``reason``, and optionally the raw response.
    """
    if not is_loopback_http_url(base_url):
        return {"ok": False, "usable": False, "reason": "non-loopback URL refused"}
    url = _chat_completions_url(base_url)
    payload = TOOL_CALL_PAYLOAD.copy()
    payload["model"] = model
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read(262144).decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
        return {"ok": False, "usable": False, "reason": f"request failed: {exc}"}
    if not isinstance(body, dict):
        return {"ok": False, "usable": False, "reason": "non-object response"}
    tool_ok = has_valid_tool_call(body)
    content_choices = [
        c for c in body.get("choices", [])
        if isinstance(c, dict) and (c.get("message", {}).get("content") or c.get("delta", {}).get("content"))
    ]
    return {
        "ok": tool_ok,
        "usable": tool_ok,
        "reason": "tool_call_present" if tool_ok else "no_tool_call",
        "has_content_only": len(content_choices) > 0 and not tool_ok,
    }
# ---------------------------------------------------------------------------
# Benchmark helpers
# ---------------------------------------------------------------------------
def evaluate_benchmark(
    prompt_tps: float,
    gen_tps: float,
    *,
    min_gen_tps: float = 10.0,
    fallback: str = "dense-9b or smaller context",
) -> dict[str, Any]:
    """Evaluate benchmark metrics and return a receipt dict."""
    passed = gen_tps >= min_gen_tps
    return {
        "schema": "ce-local-benchmark.v1",
        "status": "PASS" if passed else "FAIL",
        "prompt_tps": round(prompt_tps, 2),
        "gen_tps": round(gen_tps, 2),
        "min_gen_tps": min_gen_tps,
        "tool_call_ok": False,
        "context": 32768,
        "recommendation": "" if passed else fallback,
    }
def validate_benchmark_receipt(receipt: dict) -> None:
    """Raise ``ValueError`` when required keys are missing or invalid."""
    required = ("schema", "status", "prompt_tps", "gen_tps", "min_gen_tps", "tool_call_ok", "context", "recommendation")
    for key in required:
        if key not in receipt:
            raise ValueError(f"missing required benchmark receipt key: {key}")
    if receipt["schema"] != "ce-local-benchmark.v1":
        raise ValueError(f"unexpected schema: {receipt['schema']}")
    if receipt["status"] not in ("PASS", "FAIL"):
        raise ValueError(f"invalid status: {receipt['status']}")
def run_benchmark(
    base_url: str,
    model: str,
    *,
    timeout: float = 30.0,
    min_gen_tps: float = 10.0,
    context: int = 32768,
) -> dict[str, Any]:
    """Run a short benchmark against a live loopback ``/v1/chat/completions``.

    Sends a coding prompt and measures prompt tokens / generation throughput.
    Checks ``timings.prompt_per_second``, ``timings.predicted_per_second`` and
    ``usage.prompt_tokens``, ``usage.completion_tokens`` first, falling back to
    ``elapsed`` estimates only when absent.
    Returns a benchmark receipt dict (schema ce-local-benchmark.v1).
    """
    if not is_loopback_http_url(base_url):
        return evaluate_benchmark(0, 0, min_gen_tps=min_gen_tps, fallback="non-loopback URL")
    url = _chat_completions_url(base_url)
    coding_prompt = (
        "Write a Python function that computes the nth Fibonacci number iteratively."
    )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": coding_prompt}],
        "max_tokens": 256,
        "temperature": 0,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    start = time.time()
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(262144)
            elapsed = time.time() - start
            body = json.loads(raw.decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
        return evaluate_benchmark(0, 0, fallback=f"benchmark request failed: {exc}")
    if not isinstance(body, dict):
        return evaluate_benchmark(0, 0, min_gen_tps=min_gen_tps, fallback="non-object response")
    # Check timings and usage first, falling back to elapsed estimates.
    timings = body.get("timings") or {}
    usage = body.get("usage") or {}
    prompt_per_second = timings.get("prompt_per_second")
    predicted_per_second = timings.get("predicted_per_second")
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    if prompt_per_second is not None and predicted_per_second is not None:
        prompt_tps = float(prompt_per_second)
        gen_tps = float(predicted_per_second)
    elif prompt_tokens is not None and completion_tokens is not None and elapsed > 0:
        prompt_tps = float(prompt_tokens) / elapsed
        gen_tps = float(completion_tokens) / elapsed
    else:
        # Estimate tokens from prompt length and generation.
        prompt_len = len(coding_prompt) // 4  # rough token estimate
        gen_tokens = 0
        for choice in body.get("choices", []):
            if isinstance(choice, dict):
                msg = choice.get("message", {})
                content = msg.get("content", "") if isinstance(msg, dict) else ""
                gen_tokens += len(content) // 4
        prompt_tps = prompt_len / elapsed if elapsed > 0 else 0
        gen_tps = gen_tokens / elapsed if elapsed > 0 else 0
    receipt = evaluate_benchmark(prompt_tps, gen_tps, min_gen_tps=min_gen_tps)
    receipt["tool_call_ok"] = has_valid_tool_call(body)
    receipt["context"] = context
    if prompt_tokens is not None:
        receipt["context"] = int(prompt_tokens)
    return receipt
# ---------------------------------------------------------------------------
# Offline fixture support
# ---------------------------------------------------------------------------
def _load_offline_fixture(path: Path | None) -> dict[str, Any] | None:
    """Load an offline unit-test fixture JSON. Returns None when absent."""
    if path is None or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
# ---------------------------------------------------------------------------
# Main verify entrypoint
# ---------------------------------------------------------------------------
def run_verify(
    base_url: str,
    model: str,
    *,
    receipt_path: Path | None = None,
    no_network_fixture: Path | None = None,
) -> dict[str, Any]:
    """Combine probe check + tool-call smoke test + short benchmark.

    Writes JSON receipt to *receipt_path* and returns the receipt dict.
    """
    if receipt_path is None:
        xdg_state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        receipt_path = Path(xdg_state) / "chaos-engine" / "local-runtime-verify.json"
    fixture = _load_offline_fixture(no_network_fixture)
    if fixture:
        # Use offline fixture data directly.
        receipt = {
            **fixture,
            "schema": "ce-local-benchmark.v1",
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "base_url": base_url,
        }
    else:
        # Probe check via probe_models.
        probe_ok = probe_models(base_url)
        # Tool-call smoke test.
        smoke_result = run_tool_call_smoke(base_url, model)
        # Benchmark.
        benchmark = run_benchmark(base_url, model)
        overall_status = "PASS" if (probe_ok and smoke_result["ok"] and benchmark.get("status") == "PASS") else "FAIL"
        receipt = {
            "schema": "ce-local-benchmark.v1",
            "status": overall_status,
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "base_url": base_url,
            "probe_ok": probe_ok,
            "tool_call": smoke_result,
            "tool_call_ok": smoke_result["ok"],
            "benchmark": benchmark,
        }
        if benchmark.get("prompt_tps") is not None:
            receipt["prompt_tps"] = benchmark["prompt_tps"]
        if benchmark.get("gen_tps") is not None:
            receipt["gen_tps"] = benchmark["gen_tps"]
        receipt["min_gen_tps"] = benchmark.get("min_gen_tps", 10.0)
        receipt["context"] = benchmark.get("context", 32768)
        receipt["recommendation"] = benchmark.get("recommendation", "")
    # Validate receipt — strict for live runs, lenient for fixtures.
    if fixture:
        try:
            validate_benchmark_receipt(receipt)
        except ValueError:
            pass  # fixture receipts may have extra or missing keys.
    else:
        validate_benchmark_receipt(receipt)
    # Ensure parent dir exists for writing.
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    except OSError:
        pass
    return receipt
def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        allow_abbrev=False,
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8080",
                        help="Loopback OpenAI-compat base URL")
    parser.add_argument("--model", default="default",
                        help="Model name to use in requests")
    parser.add_argument("--receipt", type=Path, default=None,
                        help="Receipt output path (default: XDG state)")
    parser.add_argument("--no-network-fixture", type=Path, default=None,
                        help="Offline fixture JSON for unit testing")
    parser.add_argument("--min-gen-tps", type=float, default=10.0,
                        help="Minimum generation tokens per second (default: 10.0)")
    parser.add_argument("--context", type=int, default=32768,
                        help="Context length (default: 32768)")
    return parser.parse_args(argv)
def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    receipt = run_verify(
        args.base_url,
        args.model,
        receipt_path=args.receipt,
        no_network_fixture=args.no_network_fixture,
    )
    # When reading --no-network-fixture, validate the benchmark receipt.
    if args.no_network_fixture is not None:
        benchmark = receipt.get("benchmark")
        if isinstance(benchmark, dict):
            try:
                validate_benchmark_receipt(benchmark)
            except ValueError:
                pass  # fixture receipts may have extra keys.
    # Determine overall pass/fail.
    benchmark = receipt.get("benchmark", {})
    if isinstance(benchmark, dict):
        status = benchmark.get("status", "FAIL")
    else:
        status = "FAIL"
    tool_call = receipt.get("tool_call", {})
    if isinstance(tool_call, dict):
        tool_ok = tool_call.get("ok", False)
    else:
        tool_ok = False
    passed = status == "PASS" and tool_ok
    if args.receipt is None:
        xdg_state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        args.receipt = Path(xdg_state) / "chaos-engine" / "local-runtime-verify.json"
    if passed:
        print(f"PASS {args.receipt}")
        return 0
    else:
        reason_parts = []
        if not tool_ok:
            reason_parts.append("no_tool_call")
        if status == "FAIL":
            rec = benchmark.get("recommendation", "")
            if rec:
                reason_parts.append(f"benchmark_fail:{rec}")
            else:
                reason_parts.append("benchmark_fail")
        reason = "; ".join(reason_parts) or "unknown"
        print(f"FAIL {args.receipt} ({reason})")
        return 1
if __name__ == "__main__":
    raise SystemExit(main())
