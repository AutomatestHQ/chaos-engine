#!/usr/bin/env python3
"""Generate settings, keyword, and agent reference pages from registries.

Stdlib only. ``--check`` compares the committed pages and exits 1 with one
line when they drift. The agent page has no Mermaid and no images.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.harness_index import HOSTS, ROLES, ROUTES  # noqa: E402
from runtime.repo_layout import references_root, runtime_root  # noqa: E402
from runtime.install_options import CATALOG  # noqa: E402

SETTINGS_MD = "docs/reference/settings.md"
KEYWORDS_MD = "docs/reference/keywords.md"
AGENT_MD = "docs/agents/reference.md"
LLMS = "llms.txt"
AGENT_LIMIT = 32 * 1024

_GROUPS = (
    ("Phrases you can say", {"owner-phrase"}),
    ("Roles and workflows", {"role", "workflow"}),
    ("Modes", {"mode"}),
    ("Markers and tokens agents write", {"brief-marker", "receipt-token", "pr-marker"}),
    ("Status words", {"status-token"}),
    ("Principles and rituals", {"principle", "ritual"}),
)


def _cell(value: object) -> str:
    return " ".join(str(value).replace("|", "\\|").replace("\n", " ").split())


def _default(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value in ((), [], ""):
        return "[]" if value != "" else ""
    return str(value)


def _optin(kind: str, default: object) -> str:
    if kind == "bool":
        return "opt-out" if default else "opt-in"
    return "value"


def _flags(row: object) -> str:
    flags = tuple(getattr(row, "flags", ())) + tuple(getattr(row, "enable_flags", ()))
    return ", ".join(flags)


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_env_entries(root: Path) -> list[dict]:
    rt = runtime_root(root)
    document = _load_json(rt / "env_registry.json")
    by_name = {str(row["name"]): row for row in document.get("entries", [])}
    folder = rt / "env_registry.d"
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            extra = json.loads(path.read_text(encoding="utf-8"))
            rows = []
            if isinstance(extra, dict) and isinstance(extra.get("entries"), list):
                rows = extra["entries"]
            elif isinstance(extra, dict) and isinstance(extra.get("vars"), list):
                rows = extra["vars"]
            elif isinstance(extra, list):
                rows = extra
            elif isinstance(extra, dict):
                for name, row in extra.items():
                    if isinstance(row, dict) and (name.startswith("CHAOS_") or name.startswith("CE_")):
                        rows.append({"name": name, **row})
            for row in rows:
                if isinstance(row, dict) and row.get("name"):
                    by_name[str(row["name"])] = row
    return [by_name[name] for name in sorted(by_name)]


def load_keywords(root: Path) -> list[dict]:
    refs = references_root(root)
    document = _load_json(refs / "keywords.json")
    by_id = {str(row["id"]): row for row in document.get("keywords", [])}
    folder = refs / "keywords.d"
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            extra = json.loads(path.read_text(encoding="utf-8"))
            rows = extra.get("keywords", []) if isinstance(extra, dict) else extra
            for row in rows:
                by_id[str(row["id"])] = row
    return [by_id[key] for key in sorted(by_id)]


def load_status_codes(root: Path) -> list[dict]:
    document = _load_json(runtime_root(root) / "status_codes.json")
    rows = list(document.get("codes", []))
    return sorted(rows, key=lambda row: str(row.get("code", "")))


def _install_options_rel(root: Path) -> str:
    path = runtime_root(root) / "install_options.py"
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return "runtime/install_options.py"


def _catalog_lines(root: Path) -> dict[str, int]:
    path = runtime_root(root) / "install_options.py"
    lines: dict[str, int] = {}
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "COMPONENT_NAMES" for t in node.targets):
                if isinstance(node.value, (ast.Tuple, ast.List)):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            lines[f"components.{elt.value}"] = elt.lineno
        if not isinstance(node, ast.keyword) or node.arg != "key":
            continue
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            lines[node.value.value] = node.lineno
    return lines


def _resolve_site_path(target: str, root: Path | None = None) -> str:
    """Map a catalog site string onto the current repo layout."""
    base = root if root is not None else ROOT
    if (base / target).exists():
        return target
    harness = Path("harness") / target
    if (base / harness).exists():
        return harness.as_posix()
    installer = Path("installer") / target
    if (base / installer).exists():
        return installer.as_posix()
    if target == "experiments" or target.startswith("experiments/"):
        evals = Path("evals") / target
        if (base / evals).exists():
            return evals.as_posix()
    return target


_SPLIT_LINE_CACHE: dict[tuple[Path, int, int], list[str]] = {}
_MD_LINE_LINK_RE = re.compile(r"\]\(([^)#\s]+)#L(\d+)(?:-L?(\d+))?\)")


def _file_lines(path: Path) -> list[str]:
    resolved = path.resolve()
    st = resolved.stat()
    key = (resolved, st.st_mtime_ns, st.st_size)
    cached = _SPLIT_LINE_CACHE.get(key)
    if cached is None:
        cached = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
        _SPLIT_LINE_CACHE[key] = cached
    return cached


def _is_comment_line(text: str) -> bool:
    return text.lstrip().startswith(("#", "//"))


def _find_symbol_line(lines: list[str], pattern: re.Pattern[str]) -> int | None:
    comment_hit: int | None = None
    for idx, text in enumerate(lines, 1):
        if pattern.search(text):
            if not _is_comment_line(text):
                return idx
            if comment_hit is None:
                comment_hit = idx
    return comment_hit


def _resolve_split_site(target: str, line: int | None, symbol: str = "", root: Path | None = None) -> tuple[str, int]:
    """Resolve wrapper-shim or out-of-range sites onto live *_parts/*.py owners."""
    base = root if root is not None else ROOT
    resolved = _resolve_site_path(target, base)
    full = base / resolved
    pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(symbol)}(?![A-Za-z0-9_])") if symbol else None
    in_range = False
    file_lines: list[str] = []
    if full.is_file():
        file_lines = _file_lines(full)
        in_range = line is not None and 1 <= line <= len(file_lines)
        if in_range and (pattern is None or (pattern.search(file_lines[line - 1]) and not _is_comment_line(file_lines[line - 1]))):
            return resolved, line
        parts_dir = full.with_name(f"{full.stem}_parts")
        if parts_dir.is_dir() and pattern is not None:
            comment_fallback: tuple[str, int] | None = None
            for part in sorted(parts_dir.glob("*.py")):
                hit = _find_symbol_line(_file_lines(part), pattern)
                if hit is not None:
                    rel_part = part.relative_to(base).as_posix()
                    if not _is_comment_line(_file_lines(part)[hit - 1]):
                        return rel_part, hit
                    if comment_fallback is None:
                        comment_fallback = (rel_part, hit)
            if comment_fallback is not None:
                return comment_fallback
        if pattern is not None:
            hit = _find_symbol_line(file_lines, pattern)
            if hit is not None and not _is_comment_line(file_lines[hit - 1]):
                return resolved, hit
    if pattern is not None:
        stem = Path(resolved).stem
        comment_fallback = None
        for parent in (base / "installer", base / "harness" / "hooks", base / "harness" / "runtime"):
            parts_dir = parent / f"{stem}_parts"
            if parts_dir.is_dir():
                for part in sorted(parts_dir.glob("*.py")):
                    plines = _file_lines(part)
                    hit = _find_symbol_line(plines, pattern)
                    if hit is not None:
                        rel_part = part.relative_to(base).as_posix()
                        if not _is_comment_line(plines[hit - 1]):
                            return rel_part, hit
                        if comment_fallback is None:
                            comment_fallback = (rel_part, hit)
        if comment_fallback is not None:
            return comment_fallback
    if full.is_file() and pattern is not None:
        hit = _find_symbol_line(file_lines, pattern)
        if hit is not None:
            return resolved, hit
    if in_range:
        return resolved, line
    return resolved, line if line is not None else 1


def _link(from_rel: str, target: str, anchor: str = "", root: Path | None = None) -> str:
    target = _resolve_site_path(target, root)
    rel = Path(os.path.relpath(target, Path(from_rel).parent)).as_posix()
    if anchor:
        if not anchor.startswith("#"):
            anchor = "#" + anchor
        return f"{rel}{anchor}"
    return rel


def _site_link(from_rel: str, site: str, symbol: str = "", root: Path | None = None) -> str:
    if ":" in site and not site.startswith("http"):
        target, _, line = site.rpartition(":")
        if line.isdigit():
            res_target, res_line = _resolve_split_site(target, int(line), symbol=symbol, root=root)
            return _link(from_rel, res_target, f"L{res_line}", root=root)
    res_target, res_line = _resolve_split_site(site, None, symbol=symbol, root=root)
    return _link(from_rel, res_target, f"L{res_line}", root=root)


def _md_link(from_rel: str, target: str, symbol: str = "", root: Path | None = None) -> str:
    if "#" in target:
        path, _, anchor = target.partition("#")
        return _link(from_rel, path, anchor, root=root)
    if ":" in Path(target).name:
        return _site_link(from_rel, target, symbol=symbol, root=root)
    return _site_link(from_rel, target, symbol=symbol, root=root)


def _own(from_rel: str, targets: list[str], symbol: str = "", root: Path | None = None) -> str:
    if not targets:
        return ""
    href = _md_link(from_rel, targets[0], symbol=symbol, root=root)
    return f"[owner]({href})"


def _version(root: Path) -> str:
    return (root / "VERSION").read_text(encoding="utf-8").strip()


def _generator_sha() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]


def _clip(text: str, limit: int = 48) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def render_settings(root: Path) -> str:
    lines_by_key = _catalog_lines(root)
    env_rows = load_env_entries(root)
    out: list[str] = [
        "# Settings reference",
        "",
        f"Generated from the installer catalog and `runtime/env_registry.json`. Version {_version(root)}.",
        "Do not edit this page by hand. Run `python3 scripts/docs/gen_reference.py`.",
        "",
        "## Opt-in and opt-out switches",
        "",
        "Bool catalog rows and env rows marked opt-in or opt-out. `opt-out` means the default is on.",
        "",
        "| Name | Opt | Default | Flag | Env | Effect | Source |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in CATALOG:
        if row.kind != "bool":
            continue
        optin = _optin(row.kind, row.default)
        env = ", ".join(f"`{name}`" for name in row.env) or ""
        flag = _cell(_flags(row))
        source = _own(SETTINGS_MD, [f"{_install_options_rel(root)}:{lines_by_key.get(row.key, 1)}"])
        out.append(
            f"| `{_cell(row.key)}` | {optin} | `{_default(row.default)}` | {flag} | {env} | {_cell(row.help)} | {source} |"
        )
    for row in env_rows:
        if row.get("optin") not in {"opt-in", "opt-out"} or row.get("class") != "user":
            continue
        env = f"`{_cell(row['name'])}`"
        sites = list(row.get("read_at") or [])
        out.append(
            f"| {env} | {row.get('optin')} | `{_cell(row.get('default', 'unset'))}` |  | {env} | {_cell(row.get('effect', ''))} | {_own(SETTINGS_MD, sites, symbol=str(row['name']), root=root)} |"
        )
    out.extend([
        "",
        "## Installer options",
        "",
        "| Key | Type | Default | Allowed values | Levels | Flag | Env | Effect | Source |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for row in CATALOG:
        allowed = ", ".join(row.choices)
        env = ", ".join(row.env)
        source = _own(SETTINGS_MD, [f"{_install_options_rel(root)}:{lines_by_key.get(row.key, 1)}"])
        out.append(
            "| `{key}` | {kind} | `{default}` | {allowed} | {levels} | {flag} | {env} | {effect} | {source} |".format(
                key=_cell(row.key),
                kind=_cell(row.kind),
                default=_cell(_default(row.default)),
                allowed=_cell(allowed),
                levels=_cell(row.levels),
                flag=_cell(_flags(row)),
                env=_cell(env),
                effect=_cell(row.help),
                source=source,
            )
        )
    out.extend([
        "",
        "## Dynamic add-on flags",
        "",
        "These `--with-<addon>` and `--without-<addon>` flags are parsed from unknown arguments. They are not all on `install.py install --help`.",
        "",
    ])
    from runtime.install_options import ADDON_IDS

    for addon in ADDON_IDS:
        out.append(f"- `--with-{addon}` / `--without-{addon}`")
    out.extend([
        "",
        "## Environment-only variables",
        "",
        "Names read by code and not declared as a catalog env. Class `user`, then `maint`.",
        "",
        "| Name | Class | Type | Default | Values | Opt | Effect | Source |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for cls in ("user", "maint"):
        for row in env_rows:
            if row.get("class") != cls:
                continue
            sites = list(row.get("read_at") or [])
            out.append(
                "| `{name}` | {cls} | {typ} | `{default}` | {values} | {optin} | {effect} | {source} |".format(
                    name=_cell(row["name"]),
                    cls=_cell(row.get("class", "")),
                    typ=_cell(row.get("type", "")),
                    default=_cell(row.get("default", "unset")),
                    values=_cell(row.get("values", "")),
                    optin=_cell(row.get("optin", "")),
                    effect=_cell(row.get("effect", "")),
                    source=_own(SETTINGS_MD, sites, symbol=str(row["name"]), root=root),
                )
            )
    out.extend([
        "",
        "## Internal variables",
        "",
        "The harness sets these itself. They are not owner switches.",
        "",
        "| Name | Effect | Why internal | Source |",
        "| --- | --- | --- | --- |",
    ])
    for row in env_rows:
        if row.get("class") != "internal":
            continue
        sites = list(row.get("read_at") or [])
        why = "Set by the harness, not an owner switch."
        out.append(
            f"| `{_cell(row['name'])}` | {_cell(row.get('effect', ''))} | {why} | {_own(SETTINGS_MD, sites, symbol=str(row['name']), root=root)} |"
        )
    out.append("")
    return "\n".join(out)


def _keyword_sources(row: dict) -> list[str]:
    return list(row.get("code_refs") or []) + list(row.get("prose_refs") or [])


def render_keywords(root: Path) -> str:
    rows = load_keywords(root)
    code = sum(1 for row in rows if row.get("enforced_by") == "code")
    prose = sum(1 for row in rows if row.get("enforced_by") != "code")
    out: list[str] = [
        "# Keywords glossary",
        "",
        "Generated from `references/keywords.json`. One line says what the word does. The linked file owns the rule.",
        "",
        "```mermaid",
        "pie showData",
        "    title Keywords by enforcement",
        f'    "Code" : {code}',
        f'    "Prose" : {prose}',
        "```",
        "",
        "Code means a hook or parser matches the phrase. Prose means only the linked instructions define it.",
        "",
    ]
    for title, kinds in _GROUPS:
        chosen = [row for row in rows if row.get("kind") in kinds]
        if not chosen:
            continue
        out.extend([
            f"## {title}",
            "",
            "| Keyword | What it does | Enforced by | Example | Source |",
            "| --- | --- | --- | --- | --- |",
        ])
        for row in chosen:
            phrases = ", ".join(f"`{_cell(phrase)}`" for phrase in row.get("phrases", []))
            enforced = _cell(row.get("enforced_by", ""))
            out.append(
                f"| {phrases} | {_cell(row.get('effect', ''))} | {enforced} | {_cell(row.get('example', ''))} | {_own(KEYWORDS_MD, _keyword_sources(row))} |"
            )
        out.append("")
    out.extend([
        "## Routes",
        "",
        "Loaded from `runtime/harness_index.py`. This table does not copy the router rule text.",
        "",
        "| Route | Use when | Source |",
        "| --- | --- | --- |",
    ])
    for name, path, description in ROUTES:
        out.append(
            f"| {_cell(name)} | {_cell(description)} | {_own(KEYWORDS_MD, [path])} |"
        )
    out.append("")
    roles = ", ".join(name for name, _description in ROLES)
    out.append(f"Role ids: {roles}.")
    out.append("")
    return "\n".join(out)


def _commands(root: Path) -> list[tuple[str, str, int]]:
    found: list[tuple[str, str, int]] = []
    from runtime.repo_layout import installer_root

    origin = installer_root(root)
    candidates: list[Path] = []
    for rel in ("install.py", "bootstrap.py"):
        path = origin / rel
        if path.is_file():
            candidates.append(path)
    for parts_name in ("install_parts", "bootstrap_parts"):
        parts_dir = origin / parts_name
        if parts_dir.is_dir():
            candidates.extend(sorted(parts_dir.glob("*.py")))
    for path in candidates:
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        seen_calls: set[int] = set()

        def _iter_non_nested_calls(node: ast.AST):
            stack = [node]
            while stack:
                cur = stack.pop()
                if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(cur, ast.Call):
                    yield cur
                stack.extend(reversed(list(ast.iter_child_nodes(cur))))

        def _scan_scope(stmts: list[ast.stmt], parser_prefix: dict[str, str], subparser_prefix: dict[str, str]) -> None:
            def _qualify(sub_var: str, name: str) -> str:
                parent = subparser_prefix.get(sub_var, "")
                return f"{parent} {name}" if parent else name

            for stmt in stmts:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    _scan_scope(stmt.body, {}, {})
                    continue
                sub_blocks = (
                    (stmt.body, getattr(stmt, "orelse", ()))
                    if isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith))
                    else (stmt.body, *(h.body for h in stmt.handlers), stmt.orelse, stmt.finalbody)
                    if isinstance(stmt, ast.Try)
                    else ()
                )
                for sub_stmts in sub_blocks:
                    if sub_stmts:
                        child_p, child_s = dict(parser_prefix), dict(subparser_prefix)
                        _scan_scope(list(sub_stmts), child_p, child_s)
                        for k, v in child_p.items():
                            parser_prefix.setdefault(k, v)
                        for k, v in child_s.items():
                            subparser_prefix.setdefault(k, v)
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Attribute)
                ):
                    call = stmt.value
                    attr = call.func.attr
                    if attr == "add_parser" and call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
                        sub_var = call.func.value.id if isinstance(call.func.value, ast.Name) else ""
                        parser_prefix[stmt.targets[0].id] = _qualify(sub_var, call.args[0].value)
                    elif attr == "add_subparsers" and isinstance(call.func.value, ast.Name):
                        subparser_prefix[stmt.targets[0].id] = parser_prefix.get(call.func.value.id, "")
                if isinstance(stmt, ast.For) and isinstance(stmt.target, ast.Name) and isinstance(stmt.iter, (ast.Tuple, ast.List)):
                    items = [elt.value for elt in stmt.iter.elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)]
                    if items:
                        for sub in _iter_non_nested_calls(ast.Module(body=stmt.body, type_ignores=[])):
                            if id(sub) in seen_calls:
                                continue
                            if sub.args and isinstance(sub.func, ast.Attribute) and sub.func.attr == "add_parser":
                                arg = sub.args[0]
                                if isinstance(arg, ast.Name) and arg.id == stmt.target.id:
                                    seen_calls.add(id(sub))
                                    sub_var = sub.func.value.id if isinstance(sub.func.value, ast.Name) else ""
                                    for item in items:
                                        found.append((rel, _qualify(sub_var, item), arg.lineno))
                for node in _iter_non_nested_calls(stmt):
                    if id(node) in seen_calls or not node.args:
                        continue
                    func = node.func
                    if isinstance(func, ast.Attribute) and func.attr == "add_parser":
                        arg = node.args[0]
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            seen_calls.add(id(node))
                            sub_var = func.value.id if isinstance(func.value, ast.Name) else ""
                            found.append((rel, _qualify(sub_var, arg.value), arg.lineno))

        _scan_scope(tree.body, {}, {})
    return found


def render_agent(root: Path) -> str:
    version = _version(root)
    lines_by_key = _catalog_lines(root)
    out: list[str] = [
        "# ChaosEngine agent reference",
        "",
        f"Version {version}.",
        "",
        "## Settings",
        "",
        "| Key | Default | Flag or env | Source |",
        "| --- | --- | --- | --- |",
    ]
    for row in CATALOG:
        flag = _flags(row) or ", ".join(row.env)
        source = _own(AGENT_MD, [f"{_install_options_rel(root)}:{lines_by_key.get(row.key, 1)}"])
        out.append(
            f"| `{_cell(row.key)}` | `{_cell(_default(row.default))}` | {_cell(flag)} | {source} |"
        )
    out.extend([
        "",
        "## Environment",
        "",
        "Full text: [settings](../reference/settings.md).",
        "",
        "| Name | Class | Opt | Default | Effect | Source |",
        "| --- | --- | --- | --- | --- | --- |",
    ])
    for row in load_env_entries(root):
        if row.get("class") in {"internal", "maint"}:
            continue
        sites = list(row.get("read_at") or [])[:1]
        out.append(
            "|`{name}`|{cls}|{optin}|`{default}`|{effect}|{source}|".format(
                name=_cell(row["name"]),
                cls=_cell(row.get("class", "")),
                optin=_cell(row.get("optin", "")),
                default=_cell(row.get("default", "unset")),
                effect=_cell(_clip(str(row.get("effect", "")), 20)),
                source=_own(AGENT_MD, sites, symbol=str(row["name"]), root=root),
            )
        )
    out.extend([
        "",
        "## Keywords",
        "",
        "Full text: [keywords](../reference/keywords.md).",
        "",
        "| Phrase | Kind | Enforced by | Effect | Source |",
        "| --- | --- | --- | --- | --- |",
    ])
    for row in load_keywords(root):
        phrase = f"`{_cell(row.get('phrases', [''] )[0])}`"
        out.append(
            f"|{phrase}|{_cell(row.get('kind', ''))}|{_cell(row.get('enforced_by', ''))}|{_cell(_clip(str(row.get('effect', '')), 24))}|{_own(AGENT_MD, _keyword_sources(row))}|"
        )
    out.extend([
        "",
        "## Status codes",
        "",
        "| Code | Meaning | Source |",
        "| --- | --- | --- |",
    ])
    for row in load_status_codes(root):
        sites = [str(item) for item in row.get("emitted_by") or []][:1]
        out.append(
            f"|`{_cell(row.get('code', ''))}`|{_cell(_clip(str(row.get('meaning', '')), 24))}|{_own(AGENT_MD, sites, symbol=str(row.get('code', '')), root=root)}|"
        )
    out.extend([
        "",
        "## Commands",
        "",
        "Subcommands. Routes stay in the keywords glossary.",
        "",
        "| Command | Source |",
        "| --- | --- |",
    ])
    for rel, name, line in _commands(root):
        out.append(f"| `{_cell(name)}` | {_own(AGENT_MD, [f'{rel}:{line}'])} |")
    out.append("")
    text = "\n".join(out)
    if len(text.encode("utf-8")) > AGENT_LIMIT:
        raise SystemExit(f"docs/agents/reference.md is {len(text.encode('utf-8'))} bytes; limit is {AGENT_LIMIT}")
    return text


def render_llms(root: Path) -> str:
    version = _version(root)
    lines = [
        "# ChaosEngine",
        "",
        f"> Portable, provider-neutral working contract for coding agents. Version {version}.",
        "> Self-contained install guide. Hand this file to an agent with the repository URL.",
        "",
        "## Supported hosts",
        "",
        "8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets.",
        "Hook-integrated hosts: Claude Code, Codex, Grok CLI / Grok Build, GitHub Copilot CLI, OpenCode, Antigravity, Cursor, Gemini CLI.",
        "Instruction-only bots: Grok Bot, OpenBot.",
        "",
        "## User-level install (default)",
        "",
        "Linux or macOS:",
        "",
        "```bash",
        'curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash',
        "```",
        "",
        "Windows PowerShell:",
        "",
        "```powershell",
        'irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1" | iex',
        "```",
        "",
        "## Project-level install",
        "",
        "Linux or macOS:",
        "",
        "```bash",
        'curl -fsSL "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.sh" | bash -s -- --scope project',
        "```",
        "",
        "Windows PowerShell:",
        "",
        "```powershell",
        '& ([scriptblock]::Create((irm "https://raw.githubusercontent.com/AutomatestHQ/chaos-engine/main/install.ps1"))) -Scope project',
        "```",
        "",
        "A project-scope install also adds a daily per-user store-refresh timer; `--no-store-schedule` turns it off, and `uninstall` removes it.",
        "",
        "## Flags",
        "",
        "`--scope user` (default) or `--scope project`. `--no-store-schedule` skips the daily store-refresh timer. `--without-caveman`, `--without-ponytail`, `--without-icm-architect` skip a companion. `--no-optimize` skips the optimize pass.",
        "",
        "## After install",
        "",
        "Verify: `python3 install.py doctor --project .`",
        "",
        "Activate the contract: `chaos-engine tool entry` (project/source fallback: `python3 .chaos-engine/tool.py entry` / `python3 harness/tool.py entry`).",
        "",
        "Plan tracker defaults on: `plan.sticky_checklist`, `plan.auto_pane`, `plan.pane_mode=auto`.",
        "Execution defaults to `single` mode (opt into orchestration with `--orchestrated`). Domain Vault (`raw/` + `wiki/`) bridges with MemPalace and Graphify via `tool.py retrieve`.",
        "Defaults on: caveman=ultra, ponytail=ultra, radio silence, MemPalace, Graphify, sticky tracker. Project wins automatically when a user layer is also installed.",
        "",
    ]
    text = "\n".join(lines)
    if len(text.encode("utf-8")) > 4096:
        raise SystemExit("llms.txt is %s bytes; limit is 4096" % len(text.encode("utf-8")))
    return text

def rendered(root: Path) -> dict[str, str]:
    return {
        SETTINGS_MD: render_settings(root),
        KEYWORDS_MD: render_keywords(root),
        AGENT_MD: render_agent(root),
        LLMS: render_llms(root),
    }


_LLMS_HOST_TOKENS = {
    "claude": "claude code",
    "codex": "codex",
    "copilot": "github copilot cli",
    "gemini": "gemini cli",
    "grok": "grok cli",
    "opencode": "opencode",
    "cursor": "cursor",
    "antigravity": "antigravity",
    "grok-bot": "grok bot",
    "openbot": "openbot",
}


def validate_llms_txt(root: Path) -> list[str]:
    """Verify llms.txt version, 10-host roster, and documented installer flags."""
    path = root / LLMS
    if not path.is_file():
        return [f"{LLMS} is missing"]
    text = path.read_text(encoding="utf-8")
    folded = text.casefold()
    errors: list[str] = []
    version = _version(root)
    if f"Version {version}." not in text:
        errors.append(f"{LLMS}: missing Version {version}.")
    expected_phrase = "8 hook-integrated hosts + 2 instruction-only bots = 10 supported host targets"
    if expected_phrase not in folded:
        errors.append(f"{LLMS}: missing standardized '{expected_phrase}' wording")
    for host in HOSTS:
        token = _LLMS_HOST_TOKENS.get(host, host.replace("-", " "))
        if token not in folded:
            errors.append(f"{LLMS}: missing host {host} ({token})")
    known_flags: set[str] = set()
    for row in CATALOG:
        known_flags.update(getattr(row, "flags", ()))
        known_flags.update(getattr(row, "enable_flags", ()))
    required_flags = (
        "--scope",
        "--no-store-schedule",
        "--without-caveman",
        "--without-ponytail",
        "--without-icm-architect",
        "--no-optimize",
    )
    for flag in required_flags:
        if flag not in known_flags:
            errors.append(f"{LLMS}: required flag {flag} missing from install_options.CATALOG")
        elif flag not in text:
            errors.append(f"{LLMS}: missing documented flag {flag}")
    return errors


def _line_ref_failures(root: Path, rel: str, text: str) -> list[str]:
    """Fail when any #L<n> reference in generated Markdown is missing or out of range."""
    failures: list[str] = []
    source = root / rel
    for lineno, line in enumerate(text.splitlines(), 1):
        for target_rel, start_s, end_s in _MD_LINE_LINK_RE.findall(line):
            if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target_rel):
                continue
            target = (source.parent / target_rel).resolve()
            if not target.is_file():
                failures.append(f"{rel}:{lineno}: missing line-ref target {target_rel}#L{start_s}")
                continue
            total = len(_file_lines(target))
            start_ln = int(start_s)
            end_ln = int(end_s or start_s)
            if start_ln < 1 or end_ln > total or start_ln > end_ln:
                failures.append(f"{rel}:{lineno}: out-of-range {target_rel}#L{start_s} (lines=1..{total})")
    return failures


def check(root: Path) -> list[str]:
    """Return one line per drifted output or out-of-range #L<n>. Empty means clean."""
    drifted: list[str] = validate_llms_txt(root)
    for rel, text in rendered(root).items():
        path = root / rel
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if current != text:
            drifted.append(f"{rel} drifted; run python3 scripts/docs/gen_reference.py")
        if rel in {SETTINGS_MD, KEYWORDS_MD, AGENT_MD}:
            drifted.extend(_line_ref_failures(root, rel, current))
    return drifted


def write(root: Path) -> None:
    for rel, text in rendered(root).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = ROOT
    checking = "--check" in args
    if checking:
        drifted = check(root)
        for item in drifted:
            print(item)
        return 1 if drifted else 0
    write(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
