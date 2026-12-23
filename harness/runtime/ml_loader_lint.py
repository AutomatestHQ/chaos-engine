"""Pure-stdlib ML loader, 3-axis SPDX manifest, and safe basename lint (#1226)."""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

_SHA40 = re.compile(r"^[0-9a-fA-F]{40}$")
_WIN_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_SPDX_AXES = ("code_spdx", "weights_spdx", "tokenizer_spdx")
_MANIFEST_JSON = re.compile(r"model.*(?:allowlist|licenses|manifest)\.json$", re.I)


def _is_bool_const(node: ast.AST | None, expected: bool) -> bool:
    return isinstance(node, ast.Constant) and node.value is expected


def _is_sha40_const(node: ast.AST | None) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _SHA40.fullmatch(node.value) is not None
    )


def _torch_aliases(tree: ast.AST) -> tuple[set[str], set[str], set[str]]:
    mods, sers, loads = {"torch"}, set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                asname = alias.asname or alias.name.split(".", 1)[0]
                if alias.name == "torch":
                    mods.add(asname)
                elif alias.name == "torch.serialization":
                    sers.add(alias.asname or "torch.serialization")
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                continue
            for alias in node.names:
                asname = alias.asname or alias.name
                if node.module == "torch" and alias.name == "serialization":
                    sers.add(asname)
                elif node.module in {"torch", "torch.serialization"} and alias.name == "load":
                    loads.add(asname)
    return mods, sers, loads


def _is_torch_load(func: ast.AST, mods: set[str], sers: set[str], loads: set[str]) -> bool:
    if isinstance(func, ast.Name):
        return func.id in loads
    if isinstance(func, ast.Attribute) and func.attr == "load":
        val = func.value
        if isinstance(val, ast.Name):
            return val.id in mods or val.id in sers
        if isinstance(val, ast.Attribute) and val.attr == "serialization":
            return isinstance(val.value, ast.Name) and val.value.id in mods
    return False


def lint_python_source(source: str, label: str = "<string>") -> list[str]:
    """Flag unsafe torch.load and unpinned trust_remote_code calls."""
    try:
        tree = ast.parse(source, filename=label)
    except SyntaxError as exc:
        return [f"ML-PARSE-ERROR:{label}:{exc.lineno or 0}"]
    mods, sers, loads = _torch_aliases(tree)
    findings: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kw = {k.arg: k.value for k in node.keywords if k.arg is not None}
        if _is_torch_load(node.func, mods, sers, loads):
            if not _is_bool_const(kw.get("weights_only"), True):
                findings.append(f"ML-TORCH-LOAD-UNSAFE:{label}:{node.lineno}")
        if "trust_remote_code" in kw and not _is_bool_const(kw["trust_remote_code"], False):
            if not _is_sha40_const(kw.get("revision")):
                findings.append(f"ML-TRUST-REMOTE-CODE:{label}:{node.lineno}")
    return findings


_DISALLOWED_SPDX = re.compile(r"(?i)(?:^|[^A-Za-z0-9])(?:agpl|gpl|cc-by-nc|nc-sa|non[- ]?commercial)(?:[^A-Za-z0-9]|$)")


def lint_manifest(data: object, label: str = "<manifest>") -> list[str]:
    """Require code_spdx, weights_spdx, and tokenizer_spdx on each model entry."""
    if isinstance(data, dict) and isinstance(data.get("models"), list):
        rows = data["models"]
    elif isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = [data]
    else:
        return [f"ML-MODEL-SPDX-INVALID:{label}:root"]
    findings: list[str] = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            findings.append(f"ML-MODEL-SPDX-INVALID:{label}:{idx}")
            continue
        mid = str(row.get("id") or idx)
        missing = [
            axis
            for axis in _SPDX_AXES
            if not isinstance(row.get(axis), str) or not row[axis].strip()
        ]
        if missing:
            findings.append(f"ML-MODEL-SPDX-MISSING:{label}:{mid}:{','.join(missing)}")
        for axis in _SPDX_AXES:
            val = row.get(axis)
            if isinstance(val, str) and val.strip() and _DISALLOWED_SPDX.search(val):
                findings.append(f"ML-MODEL-SPDX-DISALLOWED:{label}:{mid}:{axis}={val.strip()}")
    return findings


def validate_safe_basename(name: str, *, max_utf8_bytes: int = 240) -> list[str]:
    """Validate a cross-OS artifact basename against Windows and UTF-8 limits."""
    issues: list[str] = []
    if not name or name in {".", ".."}:
        return ["EMPTY"]
    if "/" in name or "\\" in name:
        issues.append("PATH_SEP")
    if any(ch in '<>:"|?*' for ch in name):
        issues.append("ILLEGAL_WIN_CHAR")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in name):
        issues.append("CONTROL_CHAR")
    if name.endswith((".", " ")):
        issues.append("TRAILING_DOT_OR_SPACE")
    stem = name.split(".", 1)[0].rstrip(" ").upper()
    if stem in _WIN_RESERVED:
        issues.append("RESERVED_WIN_STEM")
    if len(name.encode("utf-8")) > max_utf8_bytes:
        issues.append("UTF8_TOO_LONG")
    return issues


def lint_paths(paths: list[Path]) -> list[str]:
    """Scan explicit .py/.json files or recurse directories for ML safety issues."""
    findings: list[str] = []
    for base in paths:
        if base.is_file():
            targets = [(base, base.suffix == ".json")]
        else:
            targets = [
                (p, p.suffix == ".json")
                for p in sorted(base.rglob("*"))
                if p.is_file()
                and ".git" not in p.parts
                and "__pycache__" not in p.parts
                and (p.suffix == ".py" or _MANIFEST_JSON.search(p.name))
            ]
        for path, is_json in targets:
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                findings.append(f"ML-READ-ERROR:{path.as_posix()}:{exc}")
                continue
            label = path.as_posix()
            if is_json:
                try:
                    data = json.loads(text)
                except ValueError:
                    findings.append(f"ML-MODEL-SPDX-INVALID:{label}:json")
                    continue
                findings.extend(lint_manifest(data, label))
            else:
                findings.extend(lint_python_source(text, label))
    return findings


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    findings = lint_paths([Path(a) for a in (args or ["."])])
    for item in findings:
        print(item)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
