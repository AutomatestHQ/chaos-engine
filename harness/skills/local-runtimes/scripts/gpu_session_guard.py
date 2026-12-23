#!/usr/bin/env python3
"""Cross-OS shared-workstation GPU lease & dead-man LLM restore guard (#712)."""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
def _service_argv(action: str, service: str, platform_name: str | None = None) -> list[str]:
    """Build space-safe argv for Linux systemd --user, macOS launchctl, or Windows."""
    plat = platform_name or sys.platform
    if plat.startswith("linux"):
        return ["systemctl", "--user", action, service]
    if plat == "darwin":
        verb = "bootout" if action == "stop" else "bootstrap"
        uid = os.getuid() if hasattr(os, "getuid") else 0
        return ["launchctl", verb, f"gui/{uid}/{service}"] if "/" not in service else ["launchctl", verb, f"gui/{uid}", service]
    verb = "stop" if action == "stop" else "start"
    return ["sc.exe", verb, service]
def _default_service_runner(action: str, service: str) -> int:
  return subprocess.run(_service_argv(action, service), capture_output=True, text=True, check=False).returncode  # nosec B603
def _warmup_slot0(health_url: str, model: str, timeout: float = 15.0) -> bool:
  parsed = urlsplit(health_url.strip())
  try:
    port = parsed.port
  except ValueError:
    return False
  raw_host = (parsed.hostname or "").lower()
  if parsed.scheme != "http" or raw_host not in _LOOPBACK_HOSTS or parsed.username or parsed.password:
    return False
  host = f"[{raw_host}]" if ":" in raw_host else raw_host
  port_part = f":{port}" if port else ""
  req = urllib.request.Request(
    f"http://{host}{port_part}/v1/chat/completions",
    data=json.dumps({"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1, "temperature": 0, "cache_prompt": True}).encode("utf-8"),
    method="POST",
    headers={"Content-Type": "application/json", "Accept": "application/json"},
  )
  try:
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as resp:  # nosec B310
      return int(resp.status) == 200
  except (urllib.error.URLError, TimeoutError, OSError, ValueError):
    return False
def _default_health_check(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # nosec B310 - loopback/user health endpoint
            return int(resp.status) == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False
def _default_telemetry_probe() -> dict[str, float]:
    """Query nvidia-smi if present; falls back cleanly to safe synthetic zeros if unavailable."""
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return {"vram_free_mib": 99999.0, "temp_c": 0.0}
    try:
        out = subprocess.check_output(  # nosec B603
            [nvsmi, "--query-gpu=memory.free,temperature.gpu", "--format=csv,noheader,nounits"],
            text=True,
            timeout=2.0,
        ).strip().splitlines()[0]
        free_s, temp_s = [p.strip() for p in out.split(",", 1)]
        return {"vram_free_mib": float(free_s), "temp_c": float(temp_s)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"vram_free_mib": 99999.0, "temp_c": 0.0}
def run_guarded_session(
    command: list[str],
    *,
    lease_path: Path,
    service_name: str,
    health_url: str = "http://127.0.0.1:11434/health",
    max_temp_c: float = 83.0,
    vram_floor_mib: float = 1024.0,
    heartbeat_timeout: float = 10.0,
    sample_interval: float = 0.25,
    health_timeout: float = 15.0,
    warmup_model: str | None = None,
    downtime_log: Path | None = None,
    rollback_md: Path | None = None,
    service_runner: Callable[[str, str], int] | None = None,
    telemetry_probe: Callable[[], dict[str, float]] | None = None,
    health_probe: Callable[[str], bool] | None = None,
    workload_runner: Callable[[list[str]], int] | None = None,
) -> dict[str, Any]:
    """Acquire GPU lease, stop resident service once, monitor telemetry & restore on exit or crash."""
    if not command:
        raise ValueError("workload command is required")
    lease_path.parent.mkdir(parents=True, exist_ok=True)
    if lease_path.exists():
        raise RuntimeError(f"active GPU lease already present: {lease_path}")
    svc = service_runner or _default_service_runner
    tel = telemetry_probe or _default_telemetry_probe
    hprobe = health_probe or _default_health_check
    wrun = workload_runner or (lambda cmd: subprocess.run(cmd, check=False).returncode)  # nosec B603
    dt_log = downtime_log or lease_path.with_name("service_downtime.log")
    rb_md = rollback_md or lease_path.with_name("ROLLBACK.md")
    rb_md.write_text(
        "# GPU Workstation Lease Rollback\n\n"
        f"- Lease file: `{lease_path}`\n"
        f"- Service: `{service_name}`\n"
        f"- Restore command: `{' '.join(_service_argv('start', service_name))}`\n"
        f"- Verify health: `{health_url}` returns `200 OK`\n",
        encoding="utf-8",
    )
    started_wall = dt.datetime.now(dt.timezone.utc).isoformat()
    started_mono = time.monotonic()
    lease_doc: dict[str, Any] = {
        "pid": os.getpid(),
        "service": service_name,
        "command": list(command),
        "started_at": started_wall,
        "last_heartbeat": time.monotonic(),
        "status": "running",
    }
    lease_path.write_text(json.dumps(lease_doc, indent=2) + "\n", encoding="utf-8")
    stop_event = threading.Event()
    restored = {"done": False, "deadman_fired": False, "health_ok": False, "warmed_slot0": False, "thermal_throttle_events": 0, "vram_low_events": 0}
    telemetry_samples: list[dict[str, float]] = []
    restore_lock = threading.Lock()
    def _restore_service(reason: str) -> None:
        with restore_lock:
            if restored["done"]:
                return
            rc = svc("start", service_name)
            if rc != 0 and sys.platform.startswith("linux"):
                svc("reset-failed", service_name)
                svc("start", service_name)
            deadline = time.monotonic() + health_timeout
            ok = hprobe(health_url)
            while not ok and time.monotonic() < deadline:
                time.sleep(0.05)
                ok = hprobe(health_url)
            if ok and warmup_model:
                restored["warmed_slot0"] = _warmup_slot0(health_url, warmup_model)
            restored["done"] = True
            restored["health_ok"] = ok
            elapsed = round(time.monotonic() - started_mono, 3)
            with dt_log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"service": service_name, "started_at": started_wall, "reason": reason, "downtime_s": elapsed, "health_ok": ok}) + "\n")
            if lease_path.exists():
                lease_path.unlink()
    def _watchdog() -> None:
        while not stop_event.wait(min(sample_interval, 0.25)):
            sample = tel()
            telemetry_samples.append(sample)
            if float(sample.get("temp_c", 0.0)) >= max_temp_c:
                restored["thermal_throttle_events"] += 1
            if float(sample.get("vram_free_mib", 99999.0)) < vram_floor_mib:
                restored["vram_low_events"] += 1
            last_hb = float(lease_doc.get("last_heartbeat", started_mono))
            try:
                disk_doc = json.loads(lease_path.read_text(encoding="utf-8"))
                if isinstance(disk_doc, dict) and "last_heartbeat" in disk_doc:
                    last_hb = float(disk_doc["last_heartbeat"])
            except (OSError, ValueError, TypeError):
                pass
            if (time.monotonic() - last_hb) > heartbeat_timeout:
                restored["deadman_fired"] = True
                _restore_service("deadman-timeout")
                break
    wd = threading.Thread(target=_watchdog, daemon=True)
    exit_code = 1
    reason = "completed"
    try:
        svc("stop", service_name)
        wd.start()
        exit_code = int(wrun(list(command)))
    except BaseException as exc:
        reason = f"crashed:{type(exc).__name__}"
        raise
    finally:
        stop_event.set()
        if wd.is_alive():
            wd.join(timeout=1.0)
        _restore_service(reason)
    return {
        "exit_code": exit_code,
        "health_ok": restored["health_ok"],
        "warmed_slot0": restored["warmed_slot0"],
        "samples": len(telemetry_samples),
        "thermal_throttle_events": restored["thermal_throttle_events"],
        "vram_low_events": restored["vram_low_events"],
        "downtime_log": str(dt_log),
        "rollback_md": str(rb_md),
    }
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lease-file", type=Path, default=Path(".gpu-lease.json"))
    p.add_argument("--service-name", default="local-llm")
    p.add_argument("--health-url", default="http://127.0.0.1:11434/health")
    p.add_argument("--warmup-model", default=None, help="Optional model alias to warm slot 0 after /health 200")
    p.add_argument("--max-temp-c", type=float, default=83.0)
    p.add_argument("--vram-floor-mib", type=float, default=1024.0)
    p.add_argument("--heartbeat-timeout", type=float, default=10.0)
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    cmd = list(a.command[1:]) if a.command[:1] == ["--"] else list(a.command)
    if not cmd:
        print("usage: gpu_session_guard.py [opts] -- <command...>", file=sys.stderr)
        return 2
    res = run_guarded_session(
        cmd,
        lease_path=a.lease_file,
        service_name=a.service_name,
        health_url=a.health_url,
        warmup_model=a.warmup_model,
        max_temp_c=a.max_temp_c,
        vram_floor_mib=a.vram_floor_mib,
        heartbeat_timeout=a.heartbeat_timeout,
    )
    print(json.dumps(res, indent=2))
    return 0 if res["exit_code"] == 0 and res["health_ok"] else 1
if __name__ == "__main__":
    raise SystemExit(main())
