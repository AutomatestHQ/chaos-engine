"""Offline child-process validation of engine/runtime/device presets preserving fallback (#1091)."""
from __future__ import annotations

import json, os, subprocess, sys
from pathlib import Path
from typing import Any
from runtime import atomic_io

_BOUNDS = {"threads": (1, 512), "memory_mb": (16, 1_048_576), "batch_size": (1, 65_536)}
_CHILD = (
    "import importlib,json,sys\n"
    "d=json.loads(sys.stdin.read() or '{}');p=d.get('preset');r=d.get('probe_ref') or '';b=d.get('bounds') or {}\n"
    "fail=lambda m:(print(json.dumps({'ok':False,'error':m})),sys.exit(1))\n"
    "if not isinstance(p,dict) or not p: fail('preset must be a non-empty object')\n"
    "for k in ('engine','runtime','device'):\n"
    " v=p.get(k)\n"
    " if v is not None and (not isinstance(v,str) or not v.strip() or '\\x00' in v): fail(f'invalid {k}')\n"
    "for k,(lo,hi) in b.items():\n"
    " if k in p and (isinstance(p[k],bool) or not isinstance(p[k],(int,float)) or not lo<=p[k]<=hi): fail(f'{k} out of range')\n"
    "if r:\n"
    " m,_,a=r.partition(':')\n"
    " if not getattr(importlib.import_module(m),a)(p): fail(f'probe {r} rejected preset')\n"
    "print(json.dumps({'ok':True,'error':''}))\n"
)


def validate_preset_in_subprocess(candidate: dict[str, Any], *, fallback: dict[str, Any] | None = None, probe_fn_ref: str = "", timeout_sec: float = 10.0, persist_path: Path | None = None) -> dict[str, Any]:
    """Validate candidate preset in an isolated offline child; keep fallback on failure."""
    env = {"PATH": os.environ.get("PATH", ""), "NO_PROXY": "*", "no_proxy": "*", "CHAOS_OFFLINE_PROBE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if os.environ.get("PYTHONPATH"):
        env["PYTHONPATH"] = os.environ["PYTHONPATH"]
    try:
        cp = subprocess.run([sys.executable, "-c", _CHILD], input=json.dumps({"preset": candidate, "probe_ref": probe_fn_ref, "bounds": _BOUNDS}), text=True, capture_output=True, env=env, timeout=float(timeout_sec), check=False)  # nosec B603
        data = json.loads((cp.stdout or "{}").strip()) if (cp.stdout or "").strip() else {}
        if cp.returncode == 0 and isinstance(data, dict) and data.get("ok") is True:
            if persist_path is not None:
                p = Path(persist_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                atomic_io.atomic_write_json(p, candidate, indent=2)
                if os.name != "nt":
                    try: os.chmod(p, 0o600)
                    except OSError: pass
            return {"ok": True, "active": candidate, "preserved_fallback": False, "error": ""}
        err = str(data.get("error") or (cp.stderr or "").strip() or f"probe exited {cp.returncode}")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        err = str(exc)
    return {"ok": False, "active": fallback, "preserved_fallback": fallback is not None, "error": err[:500]}
