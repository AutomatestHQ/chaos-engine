"""Run ``mempalace`` with two write-path speedups for the sqlite_exact backend.
Runs under MemPalace's own interpreter: ``<mempalace python> mempalace_fast_mine.py <mempalace args>``.
MemPalace 3.8 rewrites each drawer's full-text row with ``DELETE FROM docs_fts WHERE doc_id = ?``.
``doc_id`` is an UNINDEXED FTS5 column, so every drawer scans the whole FTS table. On a palace with
126k drawers that was 145 s of a 227 s mine of 36 files. Measured on the same palace: 230 s before,
48 s after (4.8x), with identical search results.
1. ``fts_rowid_map(collection_id, doc_id) -> rowid`` turns that delete into a rowid lookup. The
   rowid is re-checked against ``doc_id`` before deleting; a miss falls back to the original delete.
2. An expression index on ``source_file`` serves ``file_already_mined`` and per-file deletes.
Anything unexpected (another MemPalace version, a changed method) runs MemPalace unpatched.
The shim also retires itself when the installed ``_replace_fts`` already deletes by rowid
(upstream MemPalace/mempalace#2727). MemPalace 3.12.0 deletes FTS rows by rowid, so the wrap retires for that pin (#6912).
"""
from __future__ import annotations
import importlib.util
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
SUPPORTED_VERSIONS = frozenset({"3.8.0", "3.10.0", "3.11.0", "3.12.0"})
DEFAULT_MINE_NICE = 10
DEFAULT_THERMAL_PAUSE_C = 88.0
DEFAULT_THERMAL_RESUME_C = 78.0
_THERMAL_CHECK_INTERVAL = 8
_THERMAL_OPS = 0
_SENSORS_BIN_MISSING = False
_PREFERRED_TEMP_LABELS = frozenset({"tctl", "tdie", "package id 0", "cpu", "core 0"})
_SENSORS_TEMP_RE = re.compile(r"(?:Tctl|Tdie|Package id 0|CPU)\s*:\s*\+?([0-9]+(?:\.[0-9]+)?)\s*°?C", re.IGNORECASE)
def default_mine_workers(cpu_count: int | None = None) -> int:
    """Cap background mine concurrency to at most half of logical cores (bounded to 1..4)."""
    logical = cpu_count if isinstance(cpu_count, int) and cpu_count > 0 else (os.cpu_count() or 2)
    return min(4, max(1, logical // 2))
def parse_shim_args(argv: list[str]) -> tuple[int | None, list[str]]:
    """Extract optional ``--workers N`` / ``--workers=N`` shim flag before forwarding to MemPalace CLI."""
    workers: int | None = None
    forwarded: list[str] = []
    idx = 0
    while idx < len(argv):
        arg = argv[idx]
        if arg == "--workers" and idx + 1 < len(argv):
            try:
                workers = max(1, int(argv[idx + 1]))
            except ValueError:
                workers = default_mine_workers()
            idx += 2
            continue
        if arg.startswith("--workers="):
            try:
                workers = max(1, int(arg.split("=", 1)[1]))
            except ValueError:
                workers = default_mine_workers()
            idx += 1
            continue
        forwarded.append(arg)
        idx += 1
    return workers, forwarded
def apply_low_priority_and_worker_caps(
    workers: int | None = None,
    *,
    nice_target: int | None = None,
    environ: dict[str, str] | None = None,
) -> dict[str, object]:
    """Lower scheduling priority (POSIX nice 10) and bound BLAS/OMP/Rayon worker pools."""
    env = os.environ if environ is None else environ
    if workers is None:
        raw_env_w = str(env.get("CHAOS_ENGINE_MINE_WORKERS") or "").strip()
        workers = max(1, int(raw_env_w)) if raw_env_w.isascii() and raw_env_w.isdigit() and int(raw_env_w) > 0 else default_mine_workers()
    else:
        workers = max(1, int(workers))
    if nice_target is None:
        raw_nice = str(env.get("CHAOS_ENGINE_MINE_NICE") or "").strip()
        try:
            nice_target = int(raw_nice) if raw_nice else DEFAULT_MINE_NICE
        except ValueError:
            nice_target = DEFAULT_MINE_NICE
    applied_nice: int | None = None
    if hasattr(os, "nice") and nice_target > 0:
        try:
            current = os.nice(0)
            if current < nice_target:
                applied_nice = os.nice(nice_target - current)
            else:
                applied_nice = current
        except OSError:
            applied_nice = None
    w_str = str(workers)
    env["CHAOS_ENGINE_MINE_WORKERS"] = w_str
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_MAX_THREADS", "RAYON_NUM_THREADS"):
        env.setdefault(var, w_str)
    env.setdefault("TOKENIZERS_PARALLELISM", "false")
    return {"workers": workers, "nice": applied_nice}
def read_cpu_temp_c(hwmon_root: Path = Path("/sys/class/hwmon")) -> float | None:
    """Read Linux CPU package/Tctl temperature in Celsius via sysfs hwmon (fallback: ``sensors``)."""
    best_labeled: float | None = None
    best_any: float | None = None
    if hwmon_root.is_dir():
        for hwdir in sorted(hwmon_root.glob("hwmon*")):
            chip = ""
            try:
                if (hwdir / "name").is_file():
                    chip = (hwdir / "name").read_text(encoding="utf-8", errors="ignore").strip().casefold()
            except OSError:
                chip = ""
            for inp in sorted(hwdir.glob("temp*_input")):
                try:
                    milli = int(inp.read_text(encoding="utf-8", errors="ignore").strip())
                except (OSError, ValueError):
                    continue
                temp_c = milli / 1000.0 if milli > 200 else float(milli)
                if not (5.0 <= temp_c <= 130.0):
                    continue
                lbl_path = hwdir / inp.name.replace("_input", "_label")
                label = ""
                try:
                    if lbl_path.is_file():
                        label = lbl_path.read_text(encoding="utf-8", errors="ignore").strip().casefold()
                except OSError:
                    label = ""
                if label in _PREFERRED_TEMP_LABELS or chip in {"k10temp", "coretemp", "zenpower"}:
                    if best_labeled is None or temp_c > best_labeled:
                        best_labeled = temp_c
                elif best_any is None or temp_c > best_any:
                    best_any = temp_c
    if best_labeled is not None:
        return best_labeled
    if best_any is not None and sys.platform.startswith("linux"):
        return best_any
    if not sys.platform.startswith("linux"):
        return None
    global _SENSORS_BIN_MISSING
    if _SENSORS_BIN_MISSING:
        return None
    try:
        proc = subprocess.run(["sensors"], capture_output=True, text=True, timeout=1.5, check=False)
    except FileNotFoundError:
        _SENSORS_BIN_MISSING = True
        return None
    except (OSError, subprocess.SubprocessError):
        return None
    matches = [float(m.group(1)) for m in _SENSORS_TEMP_RE.finditer(proc.stdout or "")]
    return max(matches) if matches else None
def thermal_guard_wait(
    *,
    pause_c: float | None = None,
    resume_c: float | None = None,
    sleep_fn=time.sleep,
    temp_fn=None,
    poll_seconds: float = 2.0,
    max_polls: int = 60,
) -> int:
    """When CPU temperature >= *pause_c* (default 88 C), sleep/yield until <= *resume_c* (default 78 C)."""
    if os.environ.get("CHAOS_ENGINE_DISABLE_THERMAL_GUARD") == "1":
        return 0
    high = DEFAULT_THERMAL_PAUSE_C if pause_c is None else float(pause_c)
    low = DEFAULT_THERMAL_RESUME_C if resume_c is None else float(resume_c)
    raw_hi = os.environ.get("CHAOS_ENGINE_THERMAL_PAUSE_C", "").strip()
    raw_lo = os.environ.get("CHAOS_ENGINE_THERMAL_RESUME_C", "").strip()
    if raw_hi:
        try:
            high = float(raw_hi)
        except ValueError:
            pass
    if raw_lo:
        try:
            low = float(raw_lo)
        except ValueError:
            pass
    import math as _math
    if not (_math.isfinite(high) and _math.isfinite(low)):
        high, low = DEFAULT_THERMAL_PAUSE_C, DEFAULT_THERMAL_RESUME_C
    if low > high:
        low = high - 5.0
    probe = read_cpu_temp_c if temp_fn is None else temp_fn
    current = probe()
    if current is None or current < high:
        return 0
    polls = 0
    while current is not None and current > low and polls < max_polls:
        sleep_fn(poll_seconds)
        polls += 1
        current = probe()
    return polls
def _maybe_thermal_throttle() -> None:
    global _THERMAL_OPS
    _THERMAL_OPS += 1
    if _THERMAL_OPS % _THERMAL_CHECK_INTERVAL == 0:
        thermal_guard_wait()
SOURCE_FILE_INDEX = (
    "CREATE INDEX IF NOT EXISTS chaos_engine_idx_source_file "
    "ON documents(collection_id, json_extract(metadata_json, '$.source_file'))"
)
def _ensure_map(cur) -> None:
    cur.execute(
        "CREATE TABLE IF NOT EXISTS fts_rowid_map("
        "collection_id INTEGER, doc_id TEXT, fts_rowid INTEGER, PRIMARY KEY(collection_id, doc_id))"
    )
    mapped = cur.execute("SELECT count(*) FROM fts_rowid_map").fetchone()[0]
    indexed = cur.execute("SELECT count(*) FROM docs_fts").fetchone()[0]
    if mapped != indexed:
        cur.execute("DELETE FROM fts_rowid_map")
        cur.execute("INSERT OR REPLACE INTO fts_rowid_map SELECT collection_id, doc_id, rowid FROM docs_fts")
def ensure_source_file_index(cur) -> None:
    """Create the source_file index even when MemPalace itself is left unpatched."""
    cur.execute(SOURCE_FILE_INDEX)
def arm_source_file_index(collection) -> bool:
    """Create the source_file index on the next write connection.
    MemPalace 3.12 deletes FTS rows by rowid, so ``install`` does not wrap
    ``_replace_fts``. The index still has to exist for ``file_already_mined``.
    """
    original = getattr(collection, "_connect", None)
    if not callable(original) or getattr(original, "chaos_engine_source_index", False):
        return False
    def _connect(self, *args, **kwargs):
        handle = original(self, *args, **kwargs)
        if kwargs.get("read_only"):
            return handle
        conn = handle[0] if isinstance(handle, tuple) else handle
        try:
            ensure_source_file_index(conn.cursor())
        except (AttributeError, OSError, sqlite3.Error, TypeError):
            return handle
        return handle
    _connect.chaos_engine_source_index = True
    collection._connect = _connect
    return True
def replace_fts(original):
    """Build the rowid-mapped ``_replace_fts``; ``original`` is the fallback."""
    prepared: set[int] = set()
    def _replace_fts(self, cur, collection_id, doc_id, document):
        _maybe_thermal_throttle()
        if not self._fts_available(cur):
            return
        if id(self) not in prepared:
            _ensure_map(cur)
            ensure_source_file_index(cur)
            prepared.add(id(self))
        row = cur.execute(
            "SELECT fts_rowid FROM fts_rowid_map WHERE collection_id = ? AND doc_id = ?",
            (collection_id, doc_id),
        ).fetchone()
        deleted = 0
        if row is not None:
            deleted = cur.execute(
                "DELETE FROM docs_fts WHERE rowid = ? AND collection_id = ? AND doc_id = ?",
                (row[0], collection_id, doc_id),
            ).rowcount
        if row is None or deleted != 1:
            cur.execute("DELETE FROM docs_fts WHERE collection_id = ? AND doc_id = ?", (collection_id, doc_id))
        cur.execute(
            "INSERT INTO docs_fts(collection_id, doc_id, document) VALUES (?, ?, ?)",
            (collection_id, doc_id, document),
        )
        cur.execute(
            "INSERT OR REPLACE INTO fts_rowid_map VALUES (?, ?, ?)", (collection_id, doc_id, cur.lastrowid)
        )
    _replace_fts.chaos_engine_original = original
    return _replace_fts
def upstream_deletes_by_rowid(method) -> bool:
    """True when MemPalace's own ``_replace_fts`` already uses the rowid delete (#6912)."""
    import inspect
    try:
        source = inspect.getsource(method)
    except (OSError, TypeError):
        return False
    return "DELETE FROM docs_fts WHERE rowid" in source
_STORES = None
_ROOTS: dict[str, list] = {}
def _stores():
    global _STORES
    if _STORES is not None:
        return _STORES
    install_root = str(Path(__file__).resolve().parent.parent)
    if install_root not in sys.path:
        sys.path.insert(0, install_root)
    path = Path(__file__).resolve().with_name("stores.py")
    module = _ce_load_module("_chaos_engine_fast_mine_stores", path)
    _STORES = module
    return module
def cached_registered_roots(stores, start: Path):
    key = str(start)
    if key not in _ROOTS:
        _ROOTS[key] = stores.registered_roots(start)
    return _ROOTS[key]
def wrap_file_already_mined(original):
    """Treat another checkout's absolute ``source_file`` as the same repository file."""
    def file_already_mined(collection, source_file, check_mtime=False, *args, **kwargs):
        _maybe_thermal_throttle()
        if original(collection, source_file, check_mtime=check_mtime, *args, **kwargs):
            return True
        try:
            stores = _stores()
            start = Path(source_file) if Path(str(source_file)).is_absolute() else Path.cwd()
            roots = cached_registered_roots(stores, start if start.is_dir() else start.parent)
            alternates = stores.equivalent_source_files(str(source_file), roots)
        except (OSError, RuntimeError, TypeError, ValueError, ModuleNotFoundError):
            return False
        for alternate in alternates:
            try:
                if original(collection, alternate, check_mtime=False):
                    return True
            except (OSError, RuntimeError, TypeError, ValueError, ModuleNotFoundError):
                continue
        return False
    file_already_mined.chaos_engine_source_alias = True
    file_already_mined.chaos_engine_original = original
    return file_already_mined
def _install_source_alias() -> bool:
    """Patch ``file_already_mined`` when MemPalace is installed. Never required to import."""
    import importlib
    patched = False
    for module_name in ("mempalace.miner", "mempalace.palace"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        original = getattr(module, "file_already_mined", None)
        if not callable(original) or getattr(original, "chaos_engine_source_alias", False):
            continue
        setattr(module, "file_already_mined", wrap_file_already_mined(original))
        patched = True
    return patched
def install_collection_route() -> None:
    """Send a harness mine at the separate collection.
    ``get_collection`` rejects an ad-hoc name unless ``_skip_name_check`` is set (#2347).
    The env wraps each harness mine, including the harness files of a full tree.
    """
    name = os.environ.get("CHAOS_ENGINE_MEMPALACE_COLLECTION", "").strip()
    if not name:
        return
    try:
        import mempalace.palace.collection as collection
    except ImportError:
        return
    original = collection.get_collection
    if getattr(original, "chaos_engine_collection_route", False):
        return
    def routed(palace_path, collection_name=None, *args, **kwargs):
        kwargs["_skip_name_check"] = True
        return original(palace_path, name, *args, **kwargs)
    routed.chaos_engine_collection_route = True
    collection.get_collection = routed
    try:
        import mempalace.palace as palace
    except ImportError:
        palace = None
    if palace is not None and getattr(palace, "get_collection", None) is original:
        palace.get_collection = routed
def _shim_tokenizers_truncation() -> None:
    """Restore Tokenizer.enable_truncation removed in tokenizers>=1.0 for chromadb==1.5.9."""
    try:
        from tokenizers import Tokenizer as _Tokenizer
    except ImportError:
        return
    if hasattr(_Tokenizer, "enable_truncation"):
        return
    def _enable_truncation(self, max_length=256, stride=0, strategy="longest_first", direction="right"):
        set_trunc = getattr(self, "set_truncation", None)
        if callable(set_trunc):
            return set_trunc(max_length=max_length, stride=stride, strategy=strategy, direction=direction)
        return None
    _Tokenizer.enable_truncation = _enable_truncation  # type: ignore[attr-defined]
DEFAULT_MAX_MINE_FILE_BYTES = 2 * 1024 * 1024
_SKIP_MINE_SUFFIXES = (".min.js", ".min.mjs", ".min.cjs", ".min.css", ".bundle.js", ".chunk.js", ".js.map", ".css.map")
def _max_mine_file_bytes() -> int:
    raw = (os.environ.get("CHAOS_ENGINE_MEMPALACE_MAX_FILE_BYTES") or "").strip()
    return int(raw) if raw.isascii() and raw.isdigit() and int(raw) >= 1024 else DEFAULT_MAX_MINE_FILE_BYTES
def should_skip_mine_file(path: Path, *, max_bytes: int | None = None) -> bool:
    """Skip minified bundles, sourcemaps, symlinks, non-regular/oversized, and NUL-byte blobs."""
    import stat as _stat
    limit = _max_mine_file_bytes() if max_bytes is None else max_bytes
    if path.name.lower().endswith(_SKIP_MINE_SUFFIXES) or path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        return True
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return True
    try:
        st = os.fstat(fd)
        return (not _stat.S_ISREG(st.st_mode)) or st.st_size > limit or (b"\x00" in os.read(fd, 4096))
    except OSError:
        return True
    finally:
        os.close(fd)
def install_scan_filters() -> bool:
    """Cap MemPalace file scan size and skip minified/binary files before mining."""
    import importlib
    try:
        miner = importlib.import_module("mempalace.miner")
    except ImportError:
        return False
    max_bytes = _max_mine_file_bytes()
    cur_max = getattr(miner, "MAX_FILE_SIZE", None)
    if isinstance(cur_max, int) and not isinstance(cur_max, bool) and cur_max > max_bytes:
        miner.MAX_FILE_SIZE = max_bytes
    original = getattr(miner, "scan_project", None)
    if not callable(original) or getattr(original, "chaos_engine_scan_filter", False):
        return False
    def filtered_scan_project(*args, **kwargs):
        return [p for p in original(*args, **kwargs) if not (isinstance(p, (str, os.PathLike)) and should_skip_mine_file(Path(p), max_bytes=max_bytes))]
    filtered_scan_project.chaos_engine_scan_filter = True
    filtered_scan_project.chaos_engine_original = original
    miner.scan_project = filtered_scan_project
    return True
def install() -> bool:
    """Patch MemPalace in this process; False (unpatched) for any unexpected shape."""
    _shim_tokenizers_truncation()
    try:
        install_collection_route()
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        pass  # collection route is optional; the mine still uses the default drawers
    aliased = False
    try:
        aliased = _install_source_alias()
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        aliased = False
    try:
        import mempalace
        from mempalace.backends import sqlite_exact
    except ImportError:
        return aliased
    collection = getattr(sqlite_exact, "SQLiteExactCollection", None)
    if collection is not None:
        arm_source_file_index(collection)
    original = getattr(collection, "_replace_fts", None)
    if getattr(mempalace, "__version__", None) not in SUPPORTED_VERSIONS:
        return aliased
    try:
        install_scan_filters()
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        pass
    if original is None or upstream_deletes_by_rowid(original):
        return aliased
    collection._replace_fts = replace_fts(original)
    return True
def main(argv: list[str]) -> int:
    """Throttle priority/workers, guard thermals, patch when supported, then run MemPalace CLI."""
    workers, forwarded = parse_shim_args(argv)
    apply_low_priority_and_worker_caps(workers)
    thermal_guard_wait()
    install()
    from mempalace import cli
    sys.argv = ["mempalace", *forwarded]
    result = cli.main()
    return int(result or 0)
if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
