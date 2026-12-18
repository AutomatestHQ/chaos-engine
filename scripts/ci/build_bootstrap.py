#!/usr/bin/env python3
"""Rebuild bootstrap.py from bootstrap_parts.

curl still needs one file. The parts are the source of truth. This script
writes the single-file bundle. Do not hand-edit bootstrap.py. ``--check``
exits 1 when the committed bundle bytes differ.
"""
from __future__ import annotations

import ast
import base64
import sys
import zlib
from pathlib import Path

MARKER = "# GENERATED-BUNDLE-OK: scripts/ci/build_bootstrap.py\n"
_INSTALL_CATALOG_START = "# >>> generated: install_catalog\n"
_INSTALL_CATALOG_END = "# <<< generated: install_catalog\n"
_INSTALL_CATALOG_MODULES = (
    ("ce_user_paths", "user_paths.py"),
    ("ce_install_options", "install_options.py"),
    ("ce_install_config", "install_config.py"),
)
ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import ensure_import_path, installer_root  # noqa: E402
ensure_import_path(ROOT)

INSTALLER = installer_root(ROOT)
PARTS = INSTALLER / "bootstrap_parts"
TARGET = INSTALLER / "bootstrap.py"


def _runtime_catalog_dir(parts_dir: Path) -> Path | None:
    if len(parts_dir.parents) >= 2:
        cand = parts_dir.parents[1] / "harness" / "runtime"
        if all((cand / fname).is_file() for _key, fname in _INSTALL_CATALOG_MODULES):
            return cand
        flat = parts_dir.parents[1] / "runtime"
        if all((flat / fname).is_file() for _key, fname in _INSTALL_CATALOG_MODULES):
            return flat
    if parts_dir == PARTS:
        cand = ROOT / "harness" / "runtime"
        if all((cand / fname).is_file() for _key, fname in _INSTALL_CATALOG_MODULES):
            return cand
    return None


_EMBED_ZLIB_PREFIX = "z:"


def _encode_install_catalog(catalog: dict[str, str]) -> dict[str, str]:
    return {
        key: _EMBED_ZLIB_PREFIX
        + base64.b85encode(zlib.compress(src.encode("utf-8"), 9)).decode("ascii")
        for key, src in catalog.items()
    }


def _decode_install_catalog_entry(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    if value.startswith(_EMBED_ZLIB_PREFIX):
        try:
            raw = base64.b85decode(value[len(_EMBED_ZLIB_PREFIX) :].encode("ascii"))
            return zlib.decompress(raw).decode("utf-8")
        except (ValueError, zlib.error, UnicodeDecodeError):
            return None
    return value


def _expected_install_catalog(runtime_dir: Path) -> dict[str, str]:
    return {
        key: (runtime_dir / fname).read_text(encoding="utf-8")
        for key, fname in _INSTALL_CATALOG_MODULES
    }


def _parse_install_catalog_embed(part05_text: str) -> dict[str, str] | None:
    try:
        tree = ast.parse(part05_text)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "_INSTALL_CATALOG_EMBED"
            for target in node.targets
        ):
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                return None
            return value if isinstance(value, dict) else None
    return None


def install_catalog_drift(parts_dir: Path = PARTS) -> list[str]:
    """Return drifted module names when ``05.py`` ``_INSTALL_CATALOG_EMBED`` diverges from runtime sources."""
    part05 = parts_dir / "05.py"
    runtime_dir = _runtime_catalog_dir(parts_dir)
    if not part05.is_file() or runtime_dir is None:
        return []
    embed = _parse_install_catalog_embed(part05.read_text(encoding="utf-8"))
    if embed is None:
        return ["_INSTALL_CATALOG_EMBED(missing_or_invalid)"]
    expected = _expected_install_catalog(runtime_dir)
    return [key for key, src in expected.items() if _decode_install_catalog_entry(embed.get(key)) != src]


def sync_install_catalog(parts_dir: Path = PARTS) -> bool:
    """Refresh ``_INSTALL_CATALOG_EMBED`` in ``bootstrap_parts/05.py`` from runtime modules."""
    part05 = parts_dir / "05.py"
    runtime_dir = _runtime_catalog_dir(parts_dir)
    if not part05.is_file() or runtime_dir is None:
        return False
    original = part05.read_text(encoding="utf-8")
    if _INSTALL_CATALOG_START not in original or _INSTALL_CATALOG_END not in original:
        raise SystemExit("bootstrap_parts/05.py is missing install_catalog markers")
    start = original.index(_INSTALL_CATALOG_START)
    end = original.index(_INSTALL_CATALOG_END)
    if end < start:
        raise SystemExit("bootstrap_parts/05.py install_catalog markers are out of order")
    payload = f"_INSTALL_CATALOG_EMBED = {repr(_encode_install_catalog(_expected_install_catalog(runtime_dir)))}\n"
    updated = (
        original[:start]
        + _INSTALL_CATALOG_START
        + payload
        + _INSTALL_CATALOG_END
        + original[end + len(_INSTALL_CATALOG_END) :]
    )
    if updated == original:
        return False
    part05.write_text(updated, encoding="utf-8")
    return True


def bundle_text() -> str:
    parts = sorted(PARTS.glob("*.py"))
    if not parts:
        raise SystemExit("bootstrap_parts is empty")
    body = "".join(part.read_text(encoding="utf-8") for part in parts)
    lines = body.splitlines(keepends=True)
    if not lines:
        raise SystemExit("bootstrap parts are empty")
    if any(line.startswith("# GENERATED-BUNDLE-OK") for line in lines[:2]):
        return body
    return lines[0] + MARKER + "".join(lines[1:])


def bundle_bytes() -> bytes:
    return bundle_text().encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--check"]:
        drifted = install_catalog_drift(PARTS)
        if drifted:
            print(
                f"_INSTALL_CATALOG_EMBED drift ({', '.join(drifted)}): "
                "run python3 scripts/ci/build_bootstrap.py",
                file=sys.stderr,
            )
            return 1
        payload = bundle_bytes()
        current = TARGET.read_bytes() if TARGET.is_file() else b""
        if current != payload:
            print(
                "bootstrap.py drift: run python3 scripts/ci/build_bootstrap.py",
                file=sys.stderr,
            )
            return 1
        return 0
    if args:
        print(
            "usage: python3 scripts/ci/build_bootstrap.py [--check]",
            file=sys.stderr,
        )
        return 2
    sync_install_catalog(PARTS)
    payload = bundle_bytes()
    TARGET.write_text(payload.decode("utf-8"), encoding="utf-8")
    print(f"wrote {TARGET.name} {len(payload.splitlines())} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
