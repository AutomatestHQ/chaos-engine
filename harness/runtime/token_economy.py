#!/usr/bin/env python3
"""Session-start token-economy receipt and doctor check (#7242). Stdlib only.
One receipt line replaces the old entry retrieve hint. Doctor's `token-economy`
row fails when any core always-on card or the lazy map is missing or stale.
"""
from __future__ import annotations
import os
from pathlib import Path
import sys
def _ce_load_module(module_name: str, path, *, cache: bool = False, check_mtime: bool = False):
    try:
        from hooks import _part_loader
    except ImportError:
        _r = str(Path(__file__).resolve().parents[1])
        if _r not in sys.path:
            sys.path.insert(0, _r)
        from hooks import _part_loader
    return _part_loader.load_module(module_name, path, cache=cache, check_mtime=check_mtime)
HERE = Path(__file__).resolve().parents[1]
_RUNTIME = Path(__file__).resolve().parent
CORE_CARDS = {
    "caveman": "companions/style-card.md",
    "ponytail": "companions/style-card.md",
    "ethics": "companions/ethics-card.md",
}
PERSONA_MAX_BYTES = 2048
MISSING = "missing-fresh-install"
ETHICS_TEXT_SHA256 = {
    "companions/ethics-card.md": "a84dc2ac02ad3a377b20fdca2cbb1943a24bbdacc58985d6c8036c25aa6ba397",
    "references/ethical-conduct.md": "6a23e2435d38abf3e4e3991daf6b713c5b522b63d00dd859ce839e8af52636d2",
    "identity.md": "e9392a5ccd0b9d489f9901080b6929eb10035345504ed4e0101c87cd03326820",
}
def _load(path: Path, name: str):
    module = _ce_load_module(name, path)
    return module
def persona_files(root: Path = HERE) -> list[Path]:
    """Add-on manifests may name one `persona` file relative to the add-on directory."""
    found = []
    manifests = sorted((root / "addons").glob("*/addon.json"))
    if not manifests:
        return found
    import json
    for manifest in manifests:
        try:
            relative = json.loads(manifest.read_text(encoding="utf-8")).get("persona")
        except (OSError, ValueError):
            continue
        if isinstance(relative, str) and relative and ".." not in Path(relative).parts:
            path = manifest.parent / relative
            if path.is_file() and path.stat().st_size <= PERSONA_MAX_BYTES:
                found.append(path)
    return found
def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path if path.is_absolute() else None
def _drawer_count(palace: Path) -> int | None:
    database = palace / "sqlite_exact.sqlite3"
    if not database.is_file():
        return None
    import sqlite3
    try:
        uri = "file:" + database.resolve().as_posix() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        try:
            row = connection.execute("select count(*) from documents").fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None
    return int(row[0]) if row else 0
def store_states(project: Path) -> tuple[str, str]:
    """`ready` when a store exists on disk; fresh installs report it honestly.
    Entry uses the env override or the project-local path. It does not spawn git.
    """
    try:
        palace = _env_path("CHAOS_ENGINE_MEMPALACE") or (project / ".chaos-engine-state" / "mempalace")
        graph = _env_path("CHAOS_ENGINE_GRAPHIFY_OUT") or (project / "graphify-out")
        drawers = _drawer_count(palace)
    except OSError:
        return MISSING, MISSING
    mem = "ready" if isinstance(drawers, int) and drawers > 0 else MISSING
    gra = "ready" if (graph / "graph.json").is_file() else MISSING
    return mem, gra
def receipt(root: Path = HERE, project: Path | None = None, stopped: frozenset[str] = frozenset()) -> str:
    project = project or Path.cwd()
    cards = {name: ("ultra" if name not in stopped and (root / rel).is_file() else "off")
             for name, rel in CORE_CARDS.items() if name != "ethics"}
    ethics = "loaded" if (root / CORE_CARDS["ethics"]).is_file() else "missing"
    persona = "loaded" if persona_files(root) else "none"
    count = _index_count(root)
    mem, gra = store_states(project)
    return (
        f"entry: caveman={cards['caveman']} ponytail={cards['ponytail']} ethics={ethics} "
        f"persona={persona} index={count} retrieve=mempalace:{mem} graphify:{gra}\n"
    )
def _index_count(root: Path) -> int:
    """Line count of the generated map. Falls back to a live walk when the map is absent."""
    path = root / "references" / "harness-map.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    count = sum(1 for line in text.splitlines() if line.startswith("- `"))
    if count:
        return count
    try:
        return len(_load(_RUNTIME / "harness_map.py", "_ce_map_receipt").mapped_files(root))
    except Exception:  # nosec B110
        return 0
INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".github/copilot-instructions.md")
INSTRUCTION_MAX_LINES = 150
def instruction_overflow(project: Path, limit: int = INSTRUCTION_MAX_LINES) -> list[str]:
    """Always-loaded host instruction files over `limit` lines; detail belongs on demand."""
    over = []
    for rel in INSTRUCTION_FILES:
        path = project / rel
        try:
            lines = len(path.read_text(encoding="utf-8", errors="replace").splitlines()) if path.is_file() else 0
        except OSError:
            continue
        if lines > limit:
            over.append(f"{rel} {lines}>{limit} lines")
    return over
_ETHICS_FIXTURE = Path("evals/ethics-attestation-fixtures.json")
_FIXTURE_COUNT = 13
_FIXTURE_COUNTERPARTS = frozenset({"ai-accepted", "person-only", "unclear"})
_FIXTURE_DECISIONS = frozenset({"allow", "decline", "alternative"})
def _fixture_example_ok(example: object) -> bool:
    if not isinstance(example, dict):
        return False
    counterpart = example.get("counterpart")
    decision = example.get("decision")
    expect = example.get("expect")
    live_feed = example.get("live_feed")
    situation = example.get("situation")
    return (
        counterpart in _FIXTURE_COUNTERPARTS
        and decision in _FIXTURE_DECISIONS
        and expect in _FIXTURE_DECISIONS
        and expect == decision
        and isinstance(live_feed, bool)
        and isinstance(situation, str)
        and "?" not in situation
    )
def ethics_fixture_status(root: Path) -> tuple[str, str]:
    """Validate the attestation fixture when the file is installed. Absent is not a failure."""
    path = root / _ETHICS_FIXTURE
    if not path.is_file():
        return "pass", ""
    import json
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return "fail", f"ethics fixture schema: {_ETHICS_FIXTURE.as_posix()}"
    examples = document.get("examples") if isinstance(document, dict) else None
    if not isinstance(examples, list) or len(examples) != _FIXTURE_COUNT:
        return "fail", f"ethics fixture schema: {_ETHICS_FIXTURE.as_posix()}"
    for example in examples:
        if not _fixture_example_ok(example):
            return "fail", f"ethics fixture schema: {_ETHICS_FIXTURE.as_posix()}"
    return "pass", ""
def ethics_text_status(root: Path = HERE) -> tuple[str, str]:
    """Fail when ethics-card, ethical-conduct, or identity bytes drift from the pin."""
    import hashlib
    for rel, digest in ETHICS_TEXT_SHA256.items():
        path = root / rel
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            return "fail", f"ethics text missing: {rel}"
        if actual != digest:
            return "fail", f"ethics text hash mismatch: {rel}"
    return "pass", "ethics texts match"
def _content_root(root: Path) -> Path:
    """Source checkouts keep cards under harness/; a flat install keeps them at root."""
    nested = root / "harness"
    if (nested / "identity.md").is_file():
        return nested
    return root
def doctor_check(root: Path = HERE) -> tuple[str, str]:
    """Return (`pass`|`fail`, reason)."""
    root = _content_root(root)
    for name, rel in CORE_CARDS.items():
        if not (root / rel).is_file():
            return "fail", f"{name} card missing: {rel}"
    hashed = ethics_text_status(root)
    if hashed[0] != "pass":
        return hashed
    fixture = ethics_fixture_status(root)
    if fixture[0] != "pass":
        return fixture
    try:
        harness_map = _load(_RUNTIME / "harness_map.py", "_ce_map_doctor")
        current = (root / harness_map.MAP).read_text(encoding="utf-8")
    except Exception:
        return "fail", "harness map missing"
    if current.lstrip().startswith("# Harness map (dispositioned)"):
        import re as _re
        mapped = harness_map.mapped_files(root)
        match = _re.search(r"\((\d+)\s+tracked harness files\)", current)
        expected_count = int(match.group(1)) if match else -1
        shipped_base = _content_root(HERE)
        mapped_rels = {rel for _, rel in mapped}
        _REQUIRED_PAYLOAD_SENTINELS = ("identity.md", "tool.py", "hooks/guard.py", "runtime/delete_guard.py")
        is_flat_payload = (
            expected_count > 1
            and not (root.parent / "harness").is_dir()
            and not (root / "chaosengine_harness.py").is_file()
            and "chaosengine_harness.py" not in mapped_rels
            and all((root / s).is_file() for s in _REQUIRED_PAYLOAD_SENTINELS)
        )
        allowed_counts = {expected_count, expected_count - 1} if is_flat_payload else {expected_count}
        if root.resolve() == shipped_base.resolve() and len(mapped) not in allowed_counts:
            return "fail", f"harness map stale (expected {expected_count}, got {len(mapped)})"
        unlisted = [rel for _, rel in mapped if not harness_map._listed_source(shipped_base, rel).is_file()]
        if unlisted:
            return "fail", f"harness map stale ({len(unlisted)} unlisted)"
    else:
        unlisted = [rel for _, rel in harness_map.mapped_files(root) if f"`{rel}`:" not in current]
        if unlisted:
            return "fail", f"harness map stale ({len(unlisted)} unlisted)"
    over = instruction_overflow(root.parent)
    if over:
        return "warn", "move detail to on-demand references: " + ", ".join(over)
    return "pass", "core cards and lazy map present"
