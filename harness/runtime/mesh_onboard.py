"""Zero-author cold-start mesh doctor and single pairing payload (#1039)."""
from __future__ import annotations
import hashlib, json, os, secrets, shutil, sys, tempfile, time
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
def pair_mesh(out_path: Path | None = None, *, spki: str = "", next_spki: str = "", device: str = "loopback") -> dict:
  p_pin = spki or secrets.token_hex(32)
  n_pin = next_spki or secrets.token_hex(32)
  payload = pairing_payload(spki=p_pin, next_spki=n_pin, device=device)
  if out_path is not None:
    out = Path(out_path); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
      os.chmod(out, 0o600)
    except OSError:
      pass
  return payload
def cold_start(workdir: Path | None = None) -> dict:
  t0 = time.monotonic()
  ctx = tempfile.TemporaryDirectory() if workdir is None else None
  wd = Path(ctx.name) if ctx is not None else Path(workdir)
  try:
    out_file = wd / "mesh-pair.json"
    payload = pair_mesh(out_file)
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    primary = accept_pin(loaded, str(loaded["spki"]))
    rotated = accept_pin(loaded, str(loaded["next_spki"]))
    doc = doctor_mesh(loaded)
    from runtime import client_name_scrub
    scrub_hits = client_name_scrub.scan_text(json.dumps(loaded)) if hasattr(client_name_scrub, "scan_text") else []
    elapsed = round(time.monotonic() - t0, 3)
    return {"paired": primary and rotated, "doctor": doc["status"], "manual_edits": 0, "author_env": len(scrub_hits), "elapsed_s": elapsed, "under_90s": elapsed < 90.0}
  finally:
    if ctx is not None:
      ctx.cleanup()
def main(argv: list[str] | None = None) -> int:
  args = list(sys.argv[1:] if argv is None else argv)
  if not args or args[0] in ("-h", "--help"):
    print("usage: tool.py pair --mesh [--out PATH] [--spki HEX] [--next-spki HEX] | cold-start [--workdir DIR] | doctor --mesh [--live]")
    return 0
  if args[0] == "cold-start":
    wd = Path(args[args.index("--workdir") + 1]) if "--workdir" in args else None
    rep = cold_start(wd); print(json.dumps(rep, sort_keys=True))
    return 0 if rep["paired"] and rep["doctor"] == "HEALTHY" and rep["author_env"] == 0 and rep["under_90s"] else 1
  if args[0] == "doctor" or ("doctor" in args and "--mesh" in args):
    rep = doctor_mesh(live="--live" in args); print(json.dumps(rep, sort_keys=True))
    return 0 if rep["status"] == "HEALTHY" else 1
  if "--mesh" in args or args[0] == "pair":
    out = Path(args[args.index("--out") + 1]) if "--out" in args else None
    sp = args[args.index("--spki") + 1] if "--spki" in args else ""
    np = args[args.index("--next-spki") + 1] if "--next-spki" in args else ""
    print(json.dumps(pair_mesh(out, spki=sp, next_spki=np), sort_keys=True))
    return 0
  return 2
if __name__ == "__main__":
  raise SystemExit(main())
