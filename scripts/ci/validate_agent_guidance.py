#!/usr/bin/env python3
"""Skill-listing counter used by harness_index and the skill-index parity tests.

The full SHAFT guidance validator is not this module. Callers here need the
listing counter, the small frontmatter parser, and the ghost-path check for
markdown this workstream owns.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_HARNESS = _REPO / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from runtime.repo_layout import harness_root, manifest_path, references_root, skills_root  # noqa: E402

_BLOCK_SCALAR_HEADER = re.compile(r"^[|>][+-]?\d*$")


def expand_globs(root: Path, patterns: list[str]) -> list[Path]:
    """Expand repository-relative files and globs."""
    paths: set[Path] = set()
    for pattern in patterns:
        if any(character in pattern for character in "*?["):
            paths.update(path for path in root.glob(pattern) if path.is_file())
        else:
            path = root / pattern
            if path.is_file():
                paths.add(path)
    return sorted(paths)


def parse_frontmatter(content: str) -> dict[str, str] | None:
    """Parse flat YAML frontmatter, including folded description scalars."""
    if not content.startswith("---\n"):
        return None
    marker = content.find("\n---\n", 4)
    if marker < 0:
        return None
    lines = content[4:marker].splitlines()
    values: dict[str, str] = {}
    index = 0
    while index < len(lines):
        raw_line = lines[index]
        index += 1
        if ":" not in raw_line or raw_line[:1].isspace():
            continue
        key, value = raw_line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if _BLOCK_SCALAR_HEADER.match(value):
            folded = value.startswith(">")
            block_lines: list[str] = []
            while index < len(lines) and (lines[index][:1].isspace() or not lines[index].strip()):
                block_lines.append(lines[index].strip())
                index += 1
            if folded:
                paragraphs: list[str] = []
                current: list[str] = []
                for block_line in block_lines:
                    if block_line:
                        current.append(block_line)
                    elif current:
                        paragraphs.append(" ".join(current))
                        current = []
                if current:
                    paragraphs.append(" ".join(current))
                values[key] = "\n\n".join(paragraphs)
            else:
                values[key] = "\n".join(block_lines).strip()
        else:
            values[key] = value.strip("\"'")
    return values


def skill_listing_chars(root: Path, patterns: list[str]) -> int:
    """Count discovery metadata a host keeps resident for every matched skill."""
    characters = 0
    for path in expand_globs(root, patterns):
        frontmatter = parse_frontmatter(path.read_text(encoding="utf-8")) or {}
        characters += len(frontmatter.get("name", ""))
        characters += len(frontmatter.get("description", ""))
    return characters


_BACKTICK = re.compile(r"`([^`\n]+)`")
_FENCE_OPEN = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_GHOST = re.compile(r"(?:^|[\s\"'=`])((?:chaos-engine/|scripts/ci/)\S+)")
_OWNED_REFERENCES = (
    "bot-entry.md",
    "router-contract.md",
    "delivery-cycle.md",
    "permanent-rules.md",
    "delegate-card.md",
    "catalog.md",
    "harness-map.md",
    "level-1-catalog.md",
    "rule-retirement.md",
    "graphify.md",
    "box-durability.md",
)


def owned_guidance_markdown(root: Path) -> list[Path]:
    """Markdown this policy stream can fix. Other references stay out of the gate."""
    paths: list[Path] = []
    skills = skills_root(root)
    if skills.is_dir():
        paths.extend(skills.rglob("*.md"))
    refs = references_root(root)
    for name in _OWNED_REFERENCES:
        path = refs / name
        if path.is_file():
            paths.append(path)
    if refs.is_dir():
        paths.extend(refs.glob("ce-*-SPEC.md"))
        details = refs / "details"
        if details.is_dir():
            paths.extend(details.rglob("*.md"))
    guides = root / "docs" / "guides"
    if guides.is_dir():
        paths.extend(guides.glob("*.md"))
        tools = guides / "tools"
        if tools.is_dir():
            paths.extend(tools.glob("*.md"))
    companions = harness_root(root) / "companions"
    if not companions.is_dir():
        companions = root / "companions"
    if companions.is_dir():
        paths.extend(companions.glob("*.md"))
    for name in (
        "host-parity-matrix.md",
        "hook-trigger-map.md",
        "lifecycle-hooks.md",
        "parallel-streams.md",
    ):
        path = refs / name
        if path.is_file():
            paths.append(path)
    return sorted(set(paths))


def _token_exists(root: Path, token: str) -> bool:
    token = token.rstrip(".,:;)")
    rest = token[len("chaos-engine/"):] if token.startswith("chaos-engine/") else token
    for candidate in (root / token, root / rest, harness_root(root) / rest):
        if candidate.exists():
            return True
    name = Path(token).name
    if name in {
        "always-loaded-budget.json",
        "dependencies.json",
        "distributions.json",
        "harness-index.json",
    }:
        return manifest_path(root, name).is_file()
    return False


def _scan_ghost_text(
    root: Path,
    relative: str,
    number: int,
    text: str,
    findings: list[str],
) -> None:
    for hit in _GHOST.finditer(text):
        token = hit.group(1).rstrip(".,:;)\"'`")
        if _token_exists(root, token):
            continue
        findings.append(f"ghost path: {relative}:{number}: {token}")


def ghost_findings(root: Path) -> list[str]:
    """Ghost chaos-engine/ or scripts/ci/ paths in inline backticks or fenced blocks.

    A line or fence tagged external-example or repo-only is an intentional outside path.
    A chaos-engine/ prefix that exists at the repo root after the prefix is real.
    """
    _ = harness_root(root), manifest_path(root, "always-loaded-budget.json")
    findings: list[str] = []
    for path in owned_guidance_markdown(root):
        text = path.read_text(encoding="utf-8", errors="replace")
        relative = path.relative_to(root).as_posix()
        fence_char: str | None = None
        fence_len = 0
        fence_exempt = False
        cont = ""
        cont_start = 0
        cont_exempt = False

        def _flush_cont() -> None:
            nonlocal cont, cont_start, cont_exempt
            if cont and not fence_exempt and not cont_exempt:
                _scan_ghost_text(root, relative, cont_start, cont, findings)
            cont = ""
            cont_start = 0
            cont_exempt = False

        for number, line in enumerate(text.splitlines(), 1):
            if fence_char is None:
                m_open = _FENCE_OPEN.match(line)
                if m_open:
                    marker, info = m_open.group(1), m_open.group(2)
                    if not (marker[0] == "`" and "`" in info):
                        fence_char = marker[0]
                        fence_len = len(marker)
                        fence_exempt = "external-example" in info or "repo-only" in info
                        cont = ""
                        cont_start = 0
                        cont_exempt = False
                        continue
                if "external-example" in line or "repo-only" in line:
                    continue
                for backtick in _BACKTICK.finditer(line):
                    _scan_ghost_text(root, relative, number, backtick.group(1), findings)
                continue

            if re.match(rf"^\s*{re.escape(fence_char)}{{{fence_len},}}\s*$", line):
                _flush_cont()
                fence_char = None
                fence_len = 0
                fence_exempt = False
                continue

            if fence_exempt:
                continue

            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                _flush_cont()
                continue

            line_exempt = "external-example" in line or "repo-only" in line
            if line_exempt:
                cont_exempt = True
            if not cont and stripped.startswith("$ "):
                stripped = stripped[2:].lstrip()
            if stripped.endswith("\\"):
                if not cont_start:
                    cont_start = number
                part = stripped[:-1].rstrip()
                cont = f"{cont} {part}".strip() if cont else part
                continue

            cmd = f"{cont} {stripped}".strip() if cont else stripped
            cmd_line = cont_start or number
            exempt = cont_exempt or line_exempt
            cont = ""
            cont_start = 0
            cont_exempt = False
            if not exempt:
                _scan_ghost_text(root, relative, cmd_line, cmd, findings)

        _flush_cont()
    return findings


def mandated_chain_bytes(root: Path, budget: dict, host: str) -> int:
    """Bytes a host always loads. The host argument selects the same chain today."""
    del budget, host
    total = 0
    for relative in ("AGENTS.md", "identity.md", "skills/chaos-engine/SKILL.md"):
        path = harness_root(root) / relative
        if not path.is_file():
            path = root / relative
        if relative.endswith("SKILL.md") and not path.is_file():
            path = skills_root(root) / "chaos-engine" / "SKILL.md"
        if path.is_file():
            total += path.stat().st_size
    return total


def mandated_chain_errors(root: Path, budget: dict) -> list[str]:
    chain = budget["mandated_chain"]
    cap = int(chain["max_bytes"])
    return [
        f"{host} always-loaded chain exceeds {cap}"
        for host in chain["hosts"]
        if mandated_chain_bytes(root, budget, host) > cap
    ]


def root_and_host_entry_cap_findings(root: Path) -> list[str]:
    """Phase-5 gate: root/host entry line & byte caps plus <=7,200B always-loaded budget."""
    findings: list[str] = []
    agents = root / "AGENTS.md"
    if agents.is_file():
        raw = agents.read_bytes()
        lines = raw.decode("utf-8", errors="replace").splitlines()
        if len(lines) > 100:
            findings.append(f"cap: AGENTS.md has {len(lines)} lines (limit 100)")
        if len(raw) >= 4096:
            findings.append(f"cap: AGENTS.md is {len(raw)} bytes (limit < 4096)")
    claude = root / "CLAUDE.md"
    if claude.is_file():
        n = len(claude.read_text(encoding="utf-8", errors="replace").splitlines())
        if n > 20:
            findings.append(f"cap: CLAUDE.md has {n} lines (limit 20)")
    gemini = root / "GEMINI.md"
    if gemini.is_file():
        n = len(gemini.read_text(encoding="utf-8", errors="replace").splitlines())
        if n > 10:
            findings.append(f"cap: GEMINI.md has {n} lines (limit 10)")
    copilot_disk = root / ".github" / "copilot-instructions.md"
    if copilot_disk.is_file():
        n = len(copilot_disk.read_text(encoding="utf-8", errors="replace").splitlines())
        if n > 10:
            findings.append(f"cap: .github/copilot-instructions.md has {n} lines (limit 10)")
    hosts_mod = _load_hosts_module(root)
    if hosts_mod is not None:
        cop_gen = hosts_mod.copilot_instruction_block()
        n = len(cop_gen.splitlines())
        if n > 10:
            findings.append(f"cap: generated copilot_instruction_block() has {n} lines (limit 10)")
    budget_file = manifest_path(root, "always-loaded-budget.json")
    if budget_file.is_file():
        try:
            recorded = int(json.loads(budget_file.read_text(encoding="utf-8"))["bytes"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            findings.append(f"always-loaded-budget.json invalid: {exc}")
        else:
            if recorded > 7200:
                findings.append(f"cap: always-loaded-budget.json bytes={recorded} exceeds 7200")
    return findings


def _load_hosts_module(root: Path):
    import importlib.util

    hosts_path = harness_root(root) / "runtime" / "hosts.py"
    if not hosts_path.is_file():
        hosts_path = root / "runtime" / "hosts.py"
    if not hosts_path.is_file():
        return None
    h_parent = str(hosts_path.parents[1])
    inserted = h_parent not in sys.path
    if inserted:
        sys.path.insert(0, h_parent)
    try:
        spec = importlib.util.spec_from_file_location("ce_guidance_hosts_gate", hosts_path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except (OSError, ImportError, SyntaxError, RuntimeError):
        return None
    finally:
        if inserted and h_parent in sys.path:
            sys.path.remove(h_parent)


def cross_host_duplication_findings(root: Path) -> list[str]:
    """Phase-5 gate: reject duplicated universal policy paragraphs across host entry surfaces."""
    findings: list[str] = []
    hosts_mod = _load_hosts_module(root)
    policy_marker = "before every task, follow the canonical"
    for rel in ("CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"):
        p = root / rel
        if p.is_file() and policy_marker in p.read_text(encoding="utf-8", errors="replace").casefold():
            findings.append(f"duplication: {rel} repeats universal policy sentence")
    if hosts_mod is not None:
        cop_gen = hosts_mod.copilot_instruction_block()
        if policy_marker in cop_gen.casefold():
            findings.append("duplication: generated copilot_instruction_block() repeats universal policy sentence")
        agents_gen = hosts_mod.agents_md_block(project=root)
        testing_body = hosts_mod.testing_rule_text(".claude/rules/testing.md")
        for line in testing_body.splitlines():
            s = line.strip()
            if not s or s.startswith(("#", "---", "paths:", "- \"", "```")):
                continue
            if len(s) >= 24 and s in agents_gen:
                findings.append(f"duplication: agents_md_block() repeats testing_rule_text() clause: {s[:60]}")
    agents_file = root / "AGENTS.md"
    bot_file = references_root(root) / "bot-entry.md"
    if agents_file.is_file() and bot_file.is_file():
        def _long_clauses(text: str) -> set[str]:
            out: set[str] = set()
            for raw in text.splitlines():
                s = " ".join(raw.strip().lstrip("-* ").split())
                if len(s) >= 50 and not s.startswith(("#", "<!--", "Build:", "Test:", "Lint:", "Single test:")):
                    out.add(s)
            return out

        overlap = sorted(_long_clauses(agents_file.read_text(encoding="utf-8", errors="replace")) & _long_clauses(bot_file.read_text(encoding="utf-8", errors="replace")))
        for clause in overlap:
            findings.append(f"duplication: AGENTS.md and bot-entry.md share policy clause: {clause[:60]}")
    return findings


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[1]).resolve() if len(args) >= 2 and args[0] == "--root" else Path(__file__).resolve().parents[2]
    findings = [
        *ghost_findings(root),
        *root_and_host_entry_cap_findings(root),
        *cross_host_duplication_findings(root),
    ]
    for item in findings:
        print(item, file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
