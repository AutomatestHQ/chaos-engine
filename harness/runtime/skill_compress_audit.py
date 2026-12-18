#!/usr/bin/env python3
"""
SkillOpt-style SKILL.md compression audit — propose only, never apply (#5659 / #6).

Offline/script CLI that scores skill bodies for filler/bloat and emits a bounded
propose-only report (optional unified-diff stubs). Never writes SKILL.md.
Apply path: draft_skill_pr.py opt-in (#5665/#8) — eval-parity + unit tests; default OFF.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
L2_LINE_BUDGET = 500
MAX_DIFF_LINES = 80
# Deterministic filler / bloat heuristics (zero-LLM).
FILLER = re.compile(
    r"(?i)^\s*(?:"
    r"note that|it is important(?: to)?|in order to|please (?:note|remember)|"
    r"as mentioned(?: above| earlier)?|basically|essentially|"
    r"keep in mind that|make sure (?:to|that)|don't forget|"
    r"this (?:section|document) (?:describes|explains|covers)"
    r")\b"
)
BLANK_RUN = re.compile(r"\n{3,}")
FENCE = re.compile(r"^```")


def project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (
            (candidate / ".chaos-engine" / "install.py").is_file()
            or (candidate / "harness" / "tool.py").is_file()
            or (candidate / "installer" / "install.py").is_file()
            or ((candidate / "harness" / "skills").is_dir() and (candidate / "harness" / "tool.py").is_file())
        ):
            return candidate
    return here


def discover_skills(root: Path | None = None) -> list[Path]:
    """Locate ChaosEngine overlay SKILL.md files (portable skills only)."""
    base = project_root(root)
    skills_root = base / "chaos-engine" / "skills"
    for candidate in (base / ".chaos-engine" / "skills", base / "harness" / "skills", base / "chaos-engine" / "skills"):
        if candidate.is_dir():
            skills_root = candidate
            break
    found: list[Path] = []
    if skills_root.is_dir():
        for path in sorted(skills_root.glob("*/SKILL.md")):
            if path.is_file():
                found.append(path)
    return found


def _split_frontmatter(text: str) -> tuple[str, str]:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        return "", norm
    end = norm.find("\n---", 4)
    while end >= 0:
        after = end + 4
        if after == len(norm) or norm[after] == "\n":
            body = norm[after + 1 :] if after < len(norm) else ""
            return norm[4:end], body
        end = norm.find("\n---", after)
    return "", norm


# Agent Skills name/description rules. permissions: is unused ChaosEngine-only
# metadata (not read by the installer, the index, or this audit). Do not add
# allowed-tools.
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_NAME_MAX = 64
_DESCRIPTION_MAX = 1024
_COMPAT_MAX = 500
_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*$")
_NON_STR_SCALAR_RE = re.compile(
    r"^(?:true|false|yes|no|on|off|\.inf|[-+]\.inf|\.nan|!![a-z0-9_:-]+(?:\s+.*)?|"
    r"\d{4}-\d{2}-\d{2}(?:[T\s]\d{2}:\d{2}(?::\d{2})?)?|"
    r"[-+]?(?:[\d_]+(?:\.[\d_]*)?|\.\d+)(?:[eE][-+]?\d+)?|0[xXoObB][\da-fA-F_]+)$",
    re.I,
)
_NULL_SCALAR_RE = re.compile(r"^(?:null|~)$", re.I)
_KEY_LINE_RE = re.compile(r'^((?:"[^"]*"|\'[^\']*\'|[A-Za-z0-9_-]+))\s*:(.*)$')


def _strip_inline_comment(value: str) -> str:
    in_q: str | None = None
    for i, ch in enumerate(value):
        if in_q:
            if ch == in_q and (in_q == "'" or (i == 0 or value[i - 1] != "\\")):
                in_q = None
        elif ch in ("'", '"'):
            in_q = ch
        elif ch == "#" and (i == 0 or value[i - 1].isspace()):
            return value[:i].strip()
    return value.strip()


def _unquote_strict(raw: str) -> tuple[bool, str]:
    """Return (is_valid_single_quoted_token, inner_value)."""
    if len(raw) >= 2 and raw[0] in ("'", '"'):
        q = raw[0]
        i = 1
        while i < len(raw):
            ch = raw[i]
            if q == '"' and ch == "\\" and i + 1 < len(raw):
                i += 2
                continue
            if ch == q:
                if q == "'" and i + 1 < len(raw) and raw[i + 1] == "'":
                    i += 2
                    continue
                return i == len(raw) - 1, raw[1:i]
            i += 1
        return False, raw
    return False, raw


def _parse_block_scalar(lines: list[str], start: int, header: str) -> tuple[str, int, bool]:
    folded = header.startswith(">")
    parts: list[str] = []
    tab_indent = False
    idx = start
    while idx < len(lines):
        ln = lines[idx]
        if not ln.strip():
            parts.append("")
            idx += 1
            continue
        if ln.startswith("\t"):
            tab_indent = True
            parts.append(ln.strip())
            idx += 1
            continue
        if ln.startswith(" "):
            parts.append(ln.strip())
            idx += 1
            continue
        break
    while parts and parts[-1] == "":
        parts.pop()
    if folded:
        val = " ".join(p for p in parts if p).strip()
    else:
        val = "\n".join(parts)
    return val, idx, tab_indent


def _frontmatter_scalars(block: str) -> tuple[str, str]:
    """Return (name, description) from a frontmatter block. Supports all YAML block scalar headers."""
    name = ""
    desc = ""
    lines = block.splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        idx += 1
        if not line or line.startswith((" ", "\t")) or line.lstrip().startswith("#"):
            continue
        m = _KEY_LINE_RE.match(line)
        if not m:
            continue
        key = m.group(1).strip("'\"")
        raw = m.group(2).strip()
        if key == "name":
            cleaned = _strip_inline_comment(raw)
            ok, inner = _unquote_strict(cleaned)
            name = inner if ok else cleaned
        elif key == "description":
            desc = ""
            header = _strip_inline_comment(raw)
            if _BLOCK_SCALAR_RE.fullmatch(header):
                desc, idx, _ = _parse_block_scalar(lines, idx, header)
            else:
                cleaned = _strip_inline_comment(raw)
                ok, inner = _unquote_strict(cleaned)
                desc = inner if ok else cleaned
    return name, desc


def _frontmatter_meta_errors(block: str) -> list[str]:
    """Validate optional `compatibility` (str, <= 500 chars), reject `allowed-tools`, and catch YAML traps."""
    errors: list[str] = []
    lines = block.splitlines()
    idx = 0
    seen_keys: set[str] = set()
    while idx < len(lines):
        line = lines[idx]
        idx += 1
        if not line or line.startswith((" ", "\t")) or line.lstrip().startswith("#"):
            continue
        m = _KEY_LINE_RE.match(line)
        if not m:
            continue
        key = m.group(1).strip("'\"")
        raw = m.group(2).strip()
        if key in {"name", "description", "compatibility", "allowed-tools"}:
            if key in seen_keys:
                errors.append(f"duplicate frontmatter key {key!r}")
            seen_keys.add(key)
        if key == "allowed-tools":
            errors.append("forbidden frontmatter 'allowed-tools' (closed #25)")
            continue
        if key not in {"description", "compatibility"}:
            continue
        header = _strip_inline_comment(raw)
        if _BLOCK_SCALAR_RE.fullmatch(header):
            val, idx, tab_indent = _parse_block_scalar(lines, idx, header)
            if tab_indent:
                errors.append(f"{key} uses invalid tab indentation in block scalar")
            if key == "compatibility" and len(val) > _COMPAT_MAX:
                errors.append(f"compatibility length {len(val)} exceeds {_COMPAT_MAX}")
            continue
        if key != "compatibility":
            continue
        if not header:
            for cont in lines[idx:]:
                if not cont.strip():
                    continue
                if cont.startswith((" ", "\t")):
                    errors.append("compatibility must be a string")
                break
            continue
        if header[0] in ("'", '"'):
            ok, inner = _unquote_strict(header)
            if not ok:
                errors.append("compatibility has invalid or multiline quoted string")
            elif len(inner) > _COMPAT_MAX:
                errors.append(f"compatibility length {len(inner)} exceeds {_COMPAT_MAX}")
            continue
        if _NULL_SCALAR_RE.fullmatch(header):
            continue
        if header[0] in ("[", "{") or _NON_STR_SCALAR_RE.fullmatch(header):
            errors.append("compatibility must be a string")
        elif len(header) > _COMPAT_MAX:
            errors.append(f"compatibility length {len(header)} exceeds {_COMPAT_MAX}")
    return errors


def skill_markdown_paths(root: Path | None = None) -> list[Path]:
    """In-tree SKILL.md files across core, harness, vendor, plugin-adapter, and addon trees."""
    base = project_root(root)
    found: list[Path] = []
    seen: set[Path] = set()
    for folder in ("harness/skills", "harness/vendor", "skills", "plugin-adapters", "vendor", "addons"):
        top = base / folder
        if not top.is_dir():
            continue
        for path in sorted(top.rglob("SKILL.md")):
            if path.is_symlink() or not path.is_file():
                continue
            rp = path.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(path)
    return found


def frontmatter_errors(path: Path) -> list[str]:
    """Official name, description, and compatibility failures for one SKILL.md. Empty means pass."""
    text = path.read_text(encoding="utf-8")
    block, _body = _split_frontmatter(text)
    if not block:
        return [f"{path}: missing frontmatter"]
    name, description = _frontmatter_scalars(block)
    directory = path.parent.name
    errors: list[str] = []
    if name != directory:
        errors.append(f"{path}: name {name!r} does not match parent directory {directory!r}")
    if not _NAME_RE.fullmatch(name) or not 1 <= len(name) <= _NAME_MAX:
        errors.append(f"{path}: name {name!r} must be 1-{_NAME_MAX} lowercase letters, digits, or single hyphens")
    if not 1 <= len(description) <= _DESCRIPTION_MAX:
        errors.append(f"{path}: description length {len(description)} is outside 1-{_DESCRIPTION_MAX}")
    if "<" in description or ">" in description:
        errors.append(f"{path}: description contains XML angle bracket '<' or '>'")
    for err in _frontmatter_meta_errors(block):
        errors.append(f"{path}: {err}")
    return errors


def lint_skill_frontmatter(root: Path | None = None) -> list[str]:
    """Every in-tree SKILL.md name/description error, in path order."""
    errors: list[str] = []
    for path in skill_markdown_paths(root):
        errors.extend(frontmatter_errors(path))
    return errors


def _fence_spans(lines: list[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start: int | None = None
    for index, line in enumerate(lines):
        if FENCE.match(line):
            if start is None:
                start = index
            else:
                spans.append((start, index))
                start = None
    return spans


def audit_skill(path: Path) -> dict[str, Any]:
    """Score one SKILL.md; propose compress actions without mutating the file."""
    text = path.read_text(encoding="utf-8")
    frontmatter, body = _split_frontmatter(text)
    lines = text.splitlines()
    body_lines = body.splitlines()
    line_count = len(lines)
    byte_count = len(text.encode("utf-8"))
    filler_hits: list[dict[str, Any]] = []
    for index, line in enumerate(lines, start=1):
        if FILLER.search(line):
            filler_hits.append({"line": index, "text": line.strip()[:100]})
    blank_runs = len(BLANK_RUN.findall(text + "\n"))
    fences = _fence_spans(lines)
    long_fences = [
        {"start": a + 1, "end": b + 1, "lines": b - a - 1}
        for a, b in fences
        if (b - a - 1) > 24
    ]
    duplicate_pairs = 0
    for index in range(1, len(lines)):
        if lines[index].strip() and lines[index] == lines[index - 1]:
            duplicate_pairs += 1
    over_budget = line_count > L2_LINE_BUDGET
    # Bounded compress proposals (never applied).
    proposals: list[dict[str, Any]] = []
    if over_budget:
        proposals.append(
            {
                "action": "split-refs",
                "reason": f"over L2 budget ({line_count}>{L2_LINE_BUDGET})",
                "hint": "Move long examples/tables into references/; keep router lean",
            }
        )
    if filler_hits:
        proposals.append(
            {
                "action": "drop-filler",
                "reason": f"{len(filler_hits)} filler phrase hit(s)",
                "lines": [hit["line"] for hit in filler_hits[:12]],
            }
        )
    if long_fences:
        proposals.append(
            {
                "action": "extract-fences",
                "reason": f"{len(long_fences)} long fenced block(s)",
                "blocks": long_fences[:6],
                "hint": "Prefer filepath citations over inlined dumps",
            }
        )
    if blank_runs:
        proposals.append(
            {
                "action": "collapse-blank-runs",
                "reason": f"{blank_runs} oversized blank run(s)",
            }
        )
    if duplicate_pairs:
        proposals.append(
            {
                "action": "dedupe-lines",
                "reason": f"{duplicate_pairs} consecutive duplicate line pair(s)",
            }
        )
    score = {
        "lineCount": line_count,
        "byteCount": byte_count,
        "bodyLines": len(body_lines),
        "frontmatterLines": len(frontmatter.splitlines()) if frontmatter else 0,
        "fillerHits": len(filler_hits),
        "longFences": len(long_fences),
        "blankRuns": blank_runs,
        "duplicatePairs": duplicate_pairs,
        "overBudget": over_budget,
        "l2Budget": L2_LINE_BUDGET,
    }
    return {
        "path": path.as_posix(),
        "name": path.parent.name,
        "score": score,
        "fillerSamples": filler_hits[:8],
        "proposals": proposals,
        "mutate": False,
        "applyGate": "draft_skill_pr opt-in (#5665/#8): eval-parity + unit tests; default OFF; never auto-merge",
    }


def _drop_lines_from_proposals(report: dict[str, Any]) -> set[int]:
    drop_lines: set[int] = set()
    for proposal in report.get("proposals") or []:
        if not isinstance(proposal, dict):
            continue
        if proposal.get("action") != "drop-filler":
            continue
        for line_no in proposal.get("lines") or []:
            if isinstance(line_no, int):
                drop_lines.add(line_no)
    return drop_lines


def _trim_trailing_blanks(lines: list[str]) -> list[str]:
    kept = list(lines)
    while kept and not kept[-1].strip():
        kept.pop()
    return kept


def _diff_body_lines(
    original: list[str], drop_lines: set[int], *, max_lines: int
) -> list[str]:
    body: list[str] = []
    for index, line in enumerate(original, start=1):
        if index in drop_lines:
            body.append(f"-{line}")
            continue
        if len(body) >= max_lines // 2:
            continue
        if any(abs(index - dropped) <= 1 for dropped in drop_lines):
            body.append(f" {line}")
    return body


def propose_diff_stub(report: dict[str, Any], *, max_lines: int = MAX_DIFF_LINES) -> str:
    """
    Build a bounded unified-diff *stub* of filler line removals (never written).
    """
    path = Path(str(report.get("path") or "SKILL.md"))
    try:
        original = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    drop_lines = _drop_lines_from_proposals(report)
    over_budget = bool((report.get("score") or {}).get("overBudget"))
    if not drop_lines and not over_budget:
        return ""
    kept = [line for index, line in enumerate(original, start=1) if index not in drop_lines]
    if len(kept) == len(original) and over_budget:
        kept = _trim_trailing_blanks(kept)
    if kept == original:
        return ""
    header = [
        f"--- a/{path.name}",
        f"+++ b/{path.name}  (PROPOSE ONLY — not applied)",
        f"@@ compress stub; gate: {report.get('applyGate')} @@",
    ]
    body = _diff_body_lines(original, drop_lines, max_lines=max_lines)
    if not body and len(kept) < len(original):
        body.append(f"-# trimmed {len(original) - len(kept)} trailing blank line(s)")
    stub = "\n".join(header + body[:max_lines])
    if len(body) > max_lines:
        stub += f"\n# ... truncated ({len(body) - max_lines} more propose lines)"
    return stub + "\n"



def audit_tree(
    root: Path | None = None,
    *,
    skill: str | None = None,
    include_diff: bool = False,
) -> dict[str, Any]:
    paths = discover_skills(root)
    if skill:
        paths = [path for path in paths if path.parent.name == skill]
    skills = [audit_skill(path) for path in paths]
    if include_diff:
        for report in skills:
            stub = propose_diff_stub(report)
            if stub:
                report["diffStub"] = stub
    over = sum(1 for report in skills if report["score"]["overBudget"])
    with_proposals = sum(1 for report in skills if report["proposals"])
    frontmatter = lint_skill_frontmatter(root)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "skill-compress-audit",
        "policy": "propose-only; never auto-apply / auto-merge",
        "applyGate": "draft_skill_pr opt-in (#5665/#8): eval-parity + unit tests; default OFF; never auto-merge",
        "l2Budget": L2_LINE_BUDGET,
        "skillCount": len(skills),
        "overBudgetCount": over,
        "withProposals": with_proposals,
        "frontmatterErrors": frontmatter,
        "skills": skills,
        "mutate": False,
    }


def assert_no_mutate(before: dict[str, str], after: dict[str, str]) -> None:
    """Test helper: skill file bytes must be unchanged by audit."""
    if before != after:
        raise AssertionError("skill_compress_audit mutated SKILL.md (forbidden)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        nargs="?",
        default="audit",
        choices=("audit",),
        help="audit (propose only)",
    )
    parser.add_argument("--project", type=Path, default=None)
    parser.add_argument("--skill", default=None, help="limit to one skill directory name")
    parser.add_argument(
        "--diff",
        action="store_true",
        help="include bounded unified-diff stubs in JSON (still not applied)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when any skill exceeds L2 budget (report still propose-only)",
    )
    args = parser.parse_args(argv)
    # Snapshot bytes to prove no mutate even if caller asks for diffs.
    root = project_root(args.project)
    snapshots = {str(path): path.read_bytes() for path in discover_skills(root)}
    report = audit_tree(root, skill=args.skill, include_diff=args.diff)
    after = {str(path): path.read_bytes() for path in discover_skills(root)}
    assert_no_mutate(snapshots, after)
    print(json.dumps(report, indent=2, sort_keys=True))
    if report.get("frontmatterErrors"):
        return 1
    if args.strict and report["overBudgetCount"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
