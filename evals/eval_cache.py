"""Content-addressed eval cache. Repeat hits issue 0 provider calls."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
def cache_key(payload: object) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()
def load(cache_dir: Path, key: str) -> dict | None:
    path = Path(cache_dir) / f"{key}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
def store(cache_dir: Path, key: str, value: dict) -> Path:
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    path = Path(cache_dir) / f"{key}.json"
    path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
    return path
def run_cached(cache_dir: Path, payload: object, provider) -> tuple[dict, int]:
    key = cache_key(payload)
    hit = load(cache_dir, key)
    if hit is not None:
        return hit, 0
    result = provider(payload)
    store(cache_dir, key, result)
    return result, 1
