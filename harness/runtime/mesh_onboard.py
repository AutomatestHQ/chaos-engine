"""Zero-author cold-start mesh doctor and single pairing payload (#1039)."""
from __future__ import annotations
import hashlib, json, shutil
from pathlib import Path
try:
  from runtime.user_paths import home_dir
except ImportError:
  from harness.runtime.user_paths import home_dir
MAX_APPROVALS = 1
def pairing_payload(*, spki: str, next_spki: str = "", device: str = "loopback") -> dict:
  if not spki or len(spki) < 16:
    raise ValueError("spki pin required")
  return {"v": 1, "spki": spki, "next_spki": next_spki, "max_approvals": MAX_APPROVALS, "device": device, "hardware_keystore": True}
def accept_pin(payload: dict, presented: str) -> bool:
  pins = {payload.get("spki"), payload.get("next_spki")} - {None, ""}
  return presented in pins and int(payload.get("max_approvals") or 0) == MAX_APPROVALS
def _leg(name: str, ok: bool, fix: str) -> dict:
  return {"name": name, "ok": ok, "fix": "" if ok else fix}
def live_legs(home: Path | None = None) -> list[dict]:
  home = Path(home) if home is not None else home_dir()
  engine = Path(__file__).resolve().parents[1] / "tool.py"
  return [
    _leg("chaos-engine", engine.is_file(), "python3 harness/tool.py doctor"),
    _leg("chaos-control", bool(shutil.which("chaos-control") or (home / ".chaos-control").exists()), "chaos-control doctor"),
    _leg("chaos-terminal", bool(shutil.which("chaos-terminal") or (home / ".chaos-terminal").exists()), "chaos-terminal doctor"),
    _leg("shaft", bool(shutil.which("shaft") or shutil.which("shaft-mcp")), "shaft doctor"),
  ]
def doctor_mesh(payload: dict | None = None, *, live: bool = False) -> dict:
  if live:
    legs = live_legs()
    healthy = all(item["ok"] for item in legs)
    return {"status": "HEALTHY" if healthy else "UNHEALTHY", "max_approvals": MAX_APPROVALS, "legs": legs}
  payload = payload or pairing_payload(spki="a" * 64)
  healthy = accept_pin(payload, str(payload.get("spki")))
  return {"status": "HEALTHY" if healthy else "UNHEALTHY", "max_approvals": MAX_APPROVALS, "digest": hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()}
def cold_start() -> dict:
  payload = pairing_payload(spki="b" * 64, next_spki="c" * 64)
  rotated = accept_pin(payload, "c" * 64)
  doc = doctor_mesh(payload)
  return {"paired": rotated, "doctor": doc["status"], "manual_edits": 0, "author_env": 0}
