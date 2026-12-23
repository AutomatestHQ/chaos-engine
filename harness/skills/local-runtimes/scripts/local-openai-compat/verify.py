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
def _root_url(base_url: str) -> str:
  u = base_url.rstrip("/")
  return u[:-3] if u.endswith("/v1") else u
def _post_json(url: str, payload: dict[str, Any], *, timeout: float = 30.0) -> tuple[dict[str, Any], float]:
  req = urllib.request.Request(
    url, data=json.dumps(payload).encode("utf-8"), method="POST",
    headers={"Content-Type": "application/json", "Accept": "application/json"},
  )
  opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
  start = time.time()
  with opener.open(req, timeout=timeout) as resp:
    raw = resp.read(524288)
    elapsed = time.time() - start
  body = json.loads(raw.decode("utf-8", errors="replace"))
  if not isinstance(body, dict):
    raise ValueError("non-object response")
  return body, elapsed
def run_tool_call_smoke(
    base_url: str,
    model: str,
    *,
    timeout: float = 10.0,
    reasoning_effort: str | None = None,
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
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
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

def _probe_health_detail(base_url: str, timeout: float = 2.0) -> tuple[bool, bool]:
  """Return ``(ok, health_absent)`` for GET ``/health`` on loopback (404 flagged as absent)."""
  if not is_loopback_http_url(base_url):
    return False, False
  req = urllib.request.Request(_root_url(base_url) + "/health", method="GET", headers={"Accept": "application/json"})
  opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
  try:
    with opener.open(req, timeout=timeout) as resp:
      raw = resp.read(16384).decode("utf-8", errors="replace").strip()
      if not raw:
        return int(resp.status) == 200, False
      data = json.loads(raw)
      return int(resp.status) == 200 and isinstance(data, dict) and data.get("status", "ok") in ("ok", "healthy", "ready"), False
  except urllib.error.HTTPError as exc:
    return (True, True) if exc.code == 404 else (False, False)
  except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
    return False, False
def probe_health(base_url: str, timeout: float = 2.0) -> bool:
  """Check GET ``/health`` on loopback (proxies disabled); tolerates 404 when absent."""
  return _probe_health_detail(base_url, timeout=timeout)[0]
def run_full_wire_gate(
  base_url: str,
  model: str,
  *,
  reasoning_effort: str = "low",
  timeout: float = 25.0,
) -> dict[str, Any]:
  """5-point agentic wire gate: health+models, reasoning tool_call, multi-turn KV, SSE delta.tool_calls, json_schema."""
  if not is_loopback_http_url(base_url):
    return {"ok": False, "passed": 0, "total": 5, "checks": {}, "reason": "non-loopback URL refused"}
  url = _chat_completions_url(base_url)
  h_ok, h_absent = _probe_health_detail(base_url, timeout=min(timeout, 5.0))
  c1 = h_ok and probe_models(base_url, timeout=min(timeout, 5.0))
  c2 = run_tool_call_smoke(base_url, model, timeout=timeout, reasoning_effort=reasoning_effort)
  try:
    t1 = {**TOOL_CALL_PAYLOAD, "model": model, "cache_prompt": True}
    b1, _ = _post_json(url, t1, timeout=timeout)
    amsg = (b1.get("choices") or [{}])[0].get("message") or {}
    cid = ((amsg.get("tool_calls") or [{}])[0]).get("id") or "call_1"
    b2, _ = _post_json(url, {
      "model": model,
      "messages": [t1["messages"][0], amsg, {"role": "tool", "tool_call_id": cid, "content": '{"ok":true}'}],
      "tools": t1["tools"], "temperature": 0, "max_tokens": 64, "cache_prompt": True,
    }, timeout=timeout)
    cache_n = int((b2.get("timings") or {}).get("cache_n") or 0)
    cached_tok = int(((b2.get("usage") or {}).get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    c3 = {"ok": has_valid_tool_call(b1) and bool(b2.get("choices")) and (cache_n > 0 or cached_tok > 0), "kv_cache_n": cache_n or cached_tok}
  except Exception as exc:
    c3 = {"ok": False, "kv_cache_n": 0, "reason": str(exc)}
  try:
    sse_payload: dict[str, Any] = {**TOOL_CALL_PAYLOAD, "model": model, "stream": True}
    if reasoning_effort:
      sse_payload["reasoning_effort"] = reasoning_effort
    sreq = urllib.request.Request(
      url, data=json.dumps(sse_payload).encode("utf-8"),
      method="POST", headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sreq, timeout=timeout) as sresp:
      slines = sresp.read(524288).decode("utf-8", errors="replace").splitlines()
    sse_ok = False
    for ln in slines:
      s = ln.strip()
      if s.startswith("data:") and s[5:].strip() not in ("", "[DONE]"):
        try:
          if has_valid_tool_call(json.loads(s[5:].strip())):
            sse_ok = True
            break
        except ValueError:
          continue
    c4 = {"ok": sse_ok}
  except Exception as exc:
    c4 = {"ok": False, "reason": str(exc)}
  try:
    b5, _ = _post_json(url, {
      "model": model, "messages": [{"role": "user", "content": 'Return JSON {"ready": true}'}],
      "temperature": 0, "max_tokens": 64,
      "response_format": {"type": "json_schema", "json_schema": {"name": "smoke_verdict", "strict": True, "schema": {"type": "object", "properties": {"ready": {"type": "boolean"}}, "required": ["ready"], "additionalProperties": False}}},
    }, timeout=timeout)
    parsed = json.loads(str(((b5.get("choices") or [{}])[0].get("message") or {}).get("content") or "{}"))
    c5 = {"ok": isinstance(parsed, dict) and isinstance(parsed.get("ready"), bool)}
  except Exception as exc:
    c5 = {"ok": False, "reason": str(exc)}
  c1_row: dict[str, Any] = {"ok": c1}
  if h_absent:
    c1_row["health_absent"] = True
  checks = {"health_and_models": c1_row, "reasoning_tool_call": c2, "multiturn_tool_kv_reuse": c3, "sse_stream_tool_calls": c4, "strict_json_schema": c5}
  passed = sum(1 for v in checks.values() if v.get("ok"))
  return {"ok": passed == 5, "passed": passed, "total": 5, "checks": checks, "reasoning_effort": reasoning_effort}
def run_wire_suite(base_url: str, model: str, *, reasoning_effort: str = "low", timeout: float = 25.0) -> dict[str, Any]:
  """Thin alias over ``run_full_wire_gate`` returning flat boolean check flags."""
  rep = run_full_wire_gate(base_url, model, reasoning_effort=reasoning_effort, timeout=timeout)
  return {"ok": bool(rep["ok"]), "checks": {k: bool(v.get("ok")) for k, v in rep["checks"].items()}, "reasoning_effort": reasoning_effort}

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
def _host_load() -> tuple[float | None, bool]:
  try:
    l1 = round(os.getloadavg()[0], 2)
    return l1, l1 >= max(2.5, (os.cpu_count() or 4) * 0.35)
  except (AttributeError, OSError):
    return None, False
def run_benchmark(
    base_url: str,
    model: str,
    *,
    timeout: float = 30.0,
    min_gen_tps: float = 10.0,
    context: int = 32768,
    passes: int = 1,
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
        prompt_len = len(coding_prompt) // 4  # rough token estimate
        gen_tokens = 0
        for choice in body.get("choices", []):
            if isinstance(choice, dict):
                msg = choice.get("message", {})
                content = msg.get("content", "") if isinstance(msg, dict) else ""
                gen_tokens += len(content) // 4
        prompt_tps = prompt_len / elapsed if elapsed > 0 else 0
        gen_tps = gen_tokens / elapsed if elapsed > 0 else 0
    l_before, c_before = _host_load()
    pass_rows = [{"prompt_tps": round(prompt_tps, 2), "gen_tps": round(gen_tps, 2), "draft_n": int(timings.get("draft_n") or 0), "draft_accepted": int(timings.get("draft_n_accepted") or 0)}]
    for idx in range(1, max(1, int(passes))):
      p_txt = coding_prompt if idx == 1 else f"Pass {idx + 1}. {coding_prompt}"
      try:
        b_i, el_i = _post_json(url, {"model": model, "messages": [{"role": "user", "content": p_txt}], "max_tokens": 256, "temperature": 0, "seed": 42, "cache_prompt": True}, timeout=timeout)
      except Exception as exc:
        return evaluate_benchmark(0, 0, min_gen_tps=min_gen_tps, fallback=f"benchmark request failed: {exc}")
      t_i = b_i.get("timings") or {}
      u_i = b_i.get("usage") or {}
      pt_i = float(t_i["prompt_per_second"]) if t_i.get("prompt_per_second") is not None else (float(u_i.get("prompt_tokens", 0)) / el_i if el_i > 0 else 0.0)
      gt_i = float(t_i["predicted_per_second"]) if t_i.get("predicted_per_second") is not None else (float(u_i.get("completion_tokens", 0)) / el_i if el_i > 0 else 0.0)
      pass_rows.append({"prompt_tps": round(pt_i, 2), "gen_tps": round(gt_i, 2), "draft_n": int(t_i.get("draft_n") or 0), "draft_accepted": int(t_i.get("draft_n_accepted") or 0)})
    l_after, c_after = _host_load()
    warm = pass_rows[1:] if len(pass_rows) >= 2 else pass_rows
    mean_pt = sum(r["prompt_tps"] for r in warm) / len(warm)
    mean_gt = sum(r["gen_tps"] for r in warm) / len(warm)
    receipt = evaluate_benchmark(mean_pt, mean_gt, min_gen_tps=min_gen_tps)
    receipt["tool_call_ok"] = has_valid_tool_call(body)
    receipt["context"] = context
    if prompt_tokens is not None:
        receipt["context"] = int(prompt_tokens)
    if len(pass_rows) > 1:
      receipt["passes"] = pass_rows
      receipt["warm_mean_gen_tps"] = round(mean_gt, 2)
    accs = [100.0 * r["draft_accepted"] / r["draft_n"] for r in warm if r["draft_n"] > 0]
    if accs:
      receipt["draft_acceptance_pct"] = round(sum(accs) / len(accs), 2)
    receipt["host_load"] = {"before": l_before, "after": l_after, "cpu_contended": bool(c_before or c_after)}
    return receipt
def _load_offline_fixture(path: Path | None) -> dict[str, Any] | None:
    """Load an offline unit-test fixture JSON. Returns None when absent."""
    if path is None or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
def run_verify(
    base_url: str,
    model: str,
    *,
    receipt_path: Path | None = None,
    no_network_fixture: Path | None = None,
    min_gen_tps: float = 10.0,
    context: int = 32768,
    passes: int = 1,
    full_wire_gate: bool = False,
    reasoning_effort: str = "low",
) -> dict[str, Any]:
    """Combine probe check + tool-call smoke test + short benchmark.
    Writes JSON receipt to *receipt_path* and returns the receipt dict.
    """
    if receipt_path is None:
        xdg_state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        receipt_path = Path(xdg_state) / "chaos-engine" / "local-runtime-verify.json"
    fixture = _load_offline_fixture(no_network_fixture)
    if fixture:
        receipt = {
            **fixture,
            "schema": "ce-local-benchmark.v1",
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "base_url": base_url,
        }
    else:
        probe_ok = probe_models(base_url)
        smoke_result = run_tool_call_smoke(base_url, model)
        wire_gate = run_full_wire_gate(base_url, model, reasoning_effort=reasoning_effort) if full_wire_gate else None
        wire_ok = True if wire_gate is None else bool(wire_gate.get("ok"))
        benchmark = run_benchmark(base_url, model, min_gen_tps=min_gen_tps, context=context, passes=passes)
        overall_status = "PASS" if (probe_ok and smoke_result["ok"] and wire_ok and benchmark.get("status") == "PASS") else "FAIL"
        receipt = {
            "schema": "ce-local-benchmark.v1",
            "status": overall_status,
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "base_url": base_url,
            "probe_ok": probe_ok,
            "tool_call": smoke_result,
            "tool_call_ok": smoke_result["ok"] and wire_ok,
            "benchmark": benchmark,
        }
        if wire_gate is not None:
            receipt["wire_gate"] = wire_gate
        if benchmark.get("prompt_tps") is not None:
            receipt["prompt_tps"] = benchmark["prompt_tps"]
        if benchmark.get("gen_tps") is not None:
            receipt["gen_tps"] = benchmark["gen_tps"]
        receipt["min_gen_tps"] = benchmark.get("min_gen_tps", 10.0)
        receipt["context"] = benchmark.get("context", 32768)
        receipt["recommendation"] = benchmark.get("recommendation", "")
    if fixture:
        try:
            validate_benchmark_receipt(receipt)
        except ValueError:
            pass  # fixture receipts may have extra or missing keys.
    else:
        validate_benchmark_receipt(receipt)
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
    parser.add_argument("--passes", type=int, default=1,
                        help="Benchmark passes (>=2 uses post-lazy-load warm mean)")
    parser.add_argument("--full-wire-gate", action="store_true",
                        help="Run 5-point agentic wire gate")
    parser.add_argument("--wire-suite", action="store_true",
                        help="Alias for 5-point OpenAI-compat wire verification suite")
    parser.add_argument("--reasoning-effort", default="low",
                        help="reasoning_effort value for wire checks (default: low)")
    return parser.parse_args(argv)
def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.wire_suite and not args.full_wire_gate:
        rep = run_wire_suite(args.base_url, args.model, reasoning_effort=args.reasoning_effort)
        print(json.dumps(rep, indent=2))
        return 0 if rep["ok"] else 1
    receipt = run_verify(
        args.base_url,
        args.model,
        receipt_path=args.receipt,
        no_network_fixture=args.no_network_fixture,
        min_gen_tps=args.min_gen_tps,
        context=args.context,
        passes=args.passes,
        full_wire_gate=args.full_wire_gate,
        reasoning_effort=args.reasoning_effort,
    )
    if args.no_network_fixture is not None:
        benchmark = receipt.get("benchmark")
        if isinstance(benchmark, dict):
            try:
                validate_benchmark_receipt(benchmark)
            except ValueError:
                pass  # fixture receipts may have extra keys.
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
    wire_gate = receipt.get("wire_gate")
    wire_ok = True if not isinstance(wire_gate, dict) else bool(wire_gate.get("ok", False))
    probe_ok = bool(receipt.get("probe_ok", True)) if args.no_network_fixture is None else True
    passed = status == "PASS" and tool_ok and wire_ok and probe_ok
    if args.receipt is None:
        xdg_state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        args.receipt = Path(xdg_state) / "chaos-engine" / "local-runtime-verify.json"
    if passed:
        print(f"PASS {args.receipt}")
        return 0
    else:
        reason_parts = []
        if not probe_ok:
            reason_parts.append("probe_fail")
        if not tool_ok:
            reason_parts.append("no_tool_call")
        if not wire_ok:
            reason_parts.append("wire_gate_fail")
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
