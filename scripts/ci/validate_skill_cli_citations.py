#!/usr/bin/env python3
"""Zero-LLM validator for inline backticked ``tool.py`` CLI citations (#846).

Extracts every backticked ``tool.py <command> [subcommand]`` reference across
``harness/skills/**/*.md`` and ``harness/references/**/*.md`` and verifies both
top-level commands and subcommands against live handlers in ``harness/tool.py``
and its runtime modules. Zero external dependencies, stdlib only.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_INLINE_CODE_RE = re.compile(r"(?<!`)(`+)([^`\n]+?)\1(?!`)")
_TOOL_INVOCATION_RE = re.compile(r"(?:\btool\.py|chaos-?engine(?:-harness)?\s+tool)\s+\S")
_TOKEN_RE = re.compile(r"^[\w.<>|{}/:-]+$")

def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""

def _parse_top_level_commands(root: Path) -> set[str]:
    """Derive supported ``tool.py`` top-level commands from ``harness/tool.py``."""
    tool_py = root / "harness" / "tool.py"
    if not tool_py.is_file():
        return set()
    src = _read(tool_py)
    commands: set[str] = set()
    try:
        tree = ast.parse(src, filename=str(tool_py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {"SCRIPT_TOOLS", "TOOLS"}:
                        if isinstance(node.value, ast.Dict):
                            for key in node.value.keys:
                                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                                    commands.add(key.value)
                        elif isinstance(node.value, ast.Set):
                            for elt in node.value.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    commands.add(elt.value)
    except SyntaxError:
        pass
    # Also scan explicit `_dispatch_core` string literals (`tool == "x"`, `tool in {...}`).
    for match in re.finditer(r'\btool\s*==\s*"([a-z0-9-]+)"', src):
        commands.add(match.group(1))
    for block in re.finditer(r"\btool\s+in\s*\{([^}]+)\}", src):
        for item in re.findall(r'"([a-z0-9-]+)"', block.group(1)):
            commands.add(item)
    commands.update({"help", "--help", "-h", "pr", "delegation"})
    return commands

def _parse_brain_subcommands(root: Path) -> set[str]:
    bridge_src = _read(root / "harness" / "runtime" / "brain_bridge.py")
    cli_src = _read(root / "harness" / "runtime" / "brain_cli.py")
    found = set(re.findall(r'command\s*==\s*"([a-z0-9-]+)"', bridge_src))
    found.update(m for m in re.findall(r'\b(?:cmd|sub|command)\s*==\s*"([a-z0-9-]+)"', cli_src) if m != "state-path")
    found.update(re.findall(r'\brest\[:1\]\s*==\s*\[\s*"([a-z0-9-]+)"\s*\]', cli_src))
    for blk in re.findall(r'\b(?:cmd|sub|command)\s+in\s*\{([^}]+)\}', cli_src):
        found.update(re.findall(r'"([a-z0-9-]+)"', blk))
    return found or {"map", "kg-query", "kg-add", "tunnel", "explain", "status"}

def _parse_graphify_subcommands(root: Path) -> set[str]:
    src = _read(root / "harness" / "runtime" / "stores_parts" / "00.py")
    found: set[str] = set()
    m = re.search(r"GRAPHIFY_GRAPH_COMMANDS\s*=\s*frozenset\(\s*\{(.*?)\}\s*\)", src, re.S)
    if m:
        found.update(re.findall(r'"([a-z0-9-]+)"', m.group(1)))
    found.update({"update", "rebuild", "build", "help"})
    return found

def _parse_add_parsers(path: Path) -> set[str]:
    src = _read(path)
    found = set(re.findall(r'\.add_parser\(\s*"([a-z0-9_-]+)"', src))
    found.update(re.findall(r'args\.(?:cmd|command|action)\s*==\s*"([a-z0-9_-]+)"', src))
    found.update(re.findall(r'\ba\.cmd\s*==\s*"([a-z0-9_-]+)"', src))
    return found

def load_cli_registries(root: Path = _REPO) -> tuple[set[str], dict[str, set[str]]]:
    """Return ``(top_commands, subcommand_map)`` from live runtime source files."""
    top = _parse_top_level_commands(root)
    rt = root / "harness" / "runtime"
    hk = root / "harness" / "hooks"
    subs: dict[str, set[str]] = {
        "brain": _parse_brain_subcommands(root),
        "graphify": _parse_graphify_subcommands(root),
        "plan": _parse_add_parsers(rt / "plan_cli.py") | {"open", "pane"},
        "mcp": _parse_add_parsers(rt / "mcp_cli.py"),
        "explore": _parse_add_parsers(rt / "explore.py"),
        "vault": _parse_add_parsers(rt / "domain_vault.py") | {"status", "scan-raw", "rebuild-index", "lint"},
        "kb": _parse_add_parsers(rt / "domain_vault.py") | {"build-kb", "impact", "lint"},
        "job": _parse_add_parsers(rt / "jobs.py") | {"status", "stop", "resume"},
        "hooks": _parse_add_parsers(rt / "hooks_cli.py") | {"status", "disable", "enable"},
        "stage-gates": _parse_add_parsers(rt / "stage_gates.py"),
        "learning-session": _parse_add_parsers(rt / "learning_session.py") | {"finalize", "finalize-runtime", "consent", "record-round"},
        "retro": _parse_add_parsers(rt / "retro_cli.py") | {"record", "show", "memories", "pending", "triage", "apply", "approve", "reject", "defer", "promote", "feedback", "meta"},
        "reflection": _parse_add_parsers(hk / "reflection.py") | {"status", "research-preflight", "receipt", "trigger", "non-attempt"},
        "architect": {"replan"},
        "stores": {"refresh", "refresh-registered", "prune-missing", "install-schedule", "status", "doctor", "rebuild", "verify"},
        "skill": _parse_add_parsers(rt / "skill_forge.py"),
        "memory": {"query", "inspect", "save", "status", "doctor", "export", "prune", "reindex", "search", "list", "delete", "refresh", "verify", "pack"},
        "mempalace": {"search", "mine", "wake-up", "status", "doctor"},
        "prompt": {"prefix-hash"},
        "usage": {"report"},
        "pr": {"watch", "triage"},
        "delegation": {"report", "record"},
    }
    return top, subs

def _is_placeholder(tok: str) -> bool:
    return (
        not tok
        or tok.startswith(("-", "<", "[", "{", "\"", "'", "$", ">", "|", "="))
        or tok.isupper()
        or "." in tok
        or "/" in tok
        or tok in {"cmd", "subcmd", "command", "task", "query", "args"}
    )

def _alternatives(raw: str) -> list[str]:
    cleaned = raw.replace("\\|", "|").strip("`.,:;()[]{}")
    return [part.strip() for part in cleaned.split("|") if part.strip()]

def citation_findings(root: Path = _REPO) -> list[str]:
    """Return ``path:lineno: reason`` strings for invalid inline ``tool.py`` citations."""
    top, subs = load_cli_registries(root)
    findings: list[str] = []
    scan_roots = [root / "harness" / "skills", root / "harness" / "references"]
    # When validating a repo layout with top-level skills/ (no harness/), support it cleanly.
    if not (root / "harness").is_dir():
        scan_roots = [root / "skills", root / "references"]
    files = sorted({p for base in scan_roots if base.is_dir() for p in base.rglob("*.md") if p.is_file()})

    for path in files:
        raw_text = _read(path)
        lines = raw_text.splitlines()
        fence_char: str | None = None
        fence_len = 0
        rel = path.relative_to(root).as_posix()
        for lineno, line in enumerate(lines, 1):
            if fence_char is None:
                fm = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
                if fm and (fm.group(1)[0] == "~" or "`" not in fm.group(2)):
                    fence_char = fm.group(1)[0]
                    fence_len = len(fm.group(1))
                    continue
            else:
                if re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", line):
                    fence_char = None
                    fence_len = 0
                continue
            for match in _INLINE_CODE_RE.finditer(line):
                expr = match.group(2)
                if not _TOOL_INVOCATION_RE.search(expr):
                    continue
                if "tool.py" in expr:
                    after = expr.split("tool.py", 1)[1].strip()
                else:
                    after = re.split(r"chaos-?engine(?:-harness)?\s+tool\b", expr, maxsplit=1)[1].strip()
                tokens = after.split()
                if not tokens:
                    continue
                cmd_tok = tokens[0].strip(".,:;()")
                if _is_placeholder(cmd_tok):
                    continue
                cmd_alts = _alternatives(cmd_tok)
                for cmd in cmd_alts:
                    if cmd not in top:
                        findings.append(f"{rel}:{lineno}: unknown tool.py command {cmd!r} in `{expr}`")
                        continue
                    valid_subs = subs.get(cmd)
                    if valid_subs and len(tokens) > 1:
                        sub_tok = tokens[1].strip(".,:;()")
                        if _is_placeholder(sub_tok) or not _TOKEN_RE.match(sub_tok):
                            continue
                        for sub in _alternatives(sub_tok):
                            if _is_placeholder(sub):
                                continue
                            if sub not in valid_subs:
                                opts = "|".join(sorted(valid_subs))
                                findings.append(
                                    f"{rel}:{lineno}: invalid `tool.py {cmd} {sub}` in `{expr}` (valid: {opts})"
                                )
    return findings

def main(argv: list[str] | None = None) -> int:
    root = Path(argv[0]).resolve() if argv else _REPO
    findings = citation_findings(root)
    for item in findings:
        print(item, file=sys.stderr)
    return 1 if findings else 0

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
