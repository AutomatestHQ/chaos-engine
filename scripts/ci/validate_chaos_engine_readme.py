#!/usr/bin/env python3
"""Validate source-derived ChaosEngine README inventories and topology diagrams."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import hooks_root, manifest_path, skills_root, vendor_root  # noqa: E402
README = Path("docs/source-inventory.md")
AGGREGATE = Path("docs/evidence/decision-quality-calibration.aggregate.json")
EVIDENCE_MARKERS = ("omniroute-calibration",)
EVIDENCE_METRICS = (
    "correctness",
    "tokens",
    "latency_seconds",
    "external_run_minutes",
    "actions",
    "retries",
    "cost_usd",
    "variance",
)
FIELDS = ("Item", "Purpose", "Source of truth", "Status", "Platforms", "Provisioner", "Owner", "Failure behavior")
REQUIRED_DIAGRAMS = {
    "Prerequisite and dependency topology",
    "Skill topology",
    "Five-host lifecycle topology",
    "Fresh installation flow",
    "Managed upgrade and repair flow",
    "Dependency provisioning flow",
    "POSIX symlink and Windows junction flow",
    "Rollback flow",
    "Ownership and foreign-file preservation flow",
    "Lifecycle terminal-state flow",
}
MERMAID_FENCE = re.compile(r"```mermaid[ \t]*\r?\n(.*?)\r?\n```", re.DOTALL)
MERMAID_DIRECTIVE = re.compile(r"(?:flowchart\s+(?:TB|TD|BT|RL|LR)|stateDiagram-v2)")
MERMAID_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

# Directories the python-libraries scanner skips from the packaged tree.
PACKAGED_PYTHON_SKIP = frozenset({"tests", "scripts", ".github", ".git", ".chaos-engine", ".chaos-engine-state", "experiments", "docs/research"})


def _skipped_packaged_python(relative: str) -> bool:
    parts = relative.replace("\\", "/").split("/")
    if parts[0] in PACKAGED_PYTHON_SKIP:
        return True
    return len(parts) >= 2 and f"{parts[0]}/{parts[1]}" in PACKAGED_PYTHON_SKIP


def _git_tracked_py(root: Path) -> list[Path]:
    """Tracked *.py files via ``git ls-files`` when *root* is the toplevel."""
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        top = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=True,
            env=env,
            text=True,
        )
        if Path(top.stdout.strip()).resolve() != root.resolve():
            return []
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", "*.py"],
            capture_output=True,
            check=True,
            env=env,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    result = [root / item.decode() for item in listed.stdout.split(b"\0") if item]
    return [p for p in result if p.is_file()]


def _git_untracked_py(root: Path) -> list[Path]:
    """Untracked *.py files (excluding host prefixes)."""
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-o", "--exclude-standard", "-z", "--", "*.py"],
            capture_output=True,
            check=True,
            env=env,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    HOST_PREFIXES = (".grok/", ".memory/", ".agents/", ".claude/", ".codex/", ".cursor/", ".gemini/", ".opencode/")
    paths = [root / item.decode() for item in listed.stdout.split(b"\0") if item]
    return [p for p in paths if p.is_file() and not any(p.as_posix().startswith(prefix) for prefix in HOST_PREFIXES)]


def _escape(value: object) -> str:
    return " ".join(str(value).replace("|", "\\|").split())


def _table(rows: list[tuple[object, ...]]) -> str:
    lines = [
        "| " + " | ".join(FIELDS) + " |",
        "| " + " | ".join("---" for _ in FIELDS) + " |",
    ]
    lines.extend("| " + " | ".join(_escape(value) for value in row) + " |" for row in rows)
    return "\n".join(lines)


def _folded_purpose(text: str) -> str:
    name = "ce_check_repo_hygiene"
    module = sys.modules.get(name)
    if module is None:
        path = Path(__file__).resolve().with_name("check_repo_hygiene.py")
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path.name}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module.folded_purpose(text)


def _description(path: Path) -> str:
    purpose = _folded_purpose(path.read_text(encoding="utf-8"))
    return purpose if purpose else "Routed ChaosEngine skill."


# Trees the python-libraries scanner does not read. tip_preflight.PACKAGED_PYTHON_SKIP
# must stay equal. A slash entry skips that directory only (docs/research, not all of docs/).
def _python_libraries(root: Path, include_untracked: bool = False) -> list[tuple[object, ...]]:
    uses: dict[str, list[str]] = {}
    # Packaged tree only. tests/, scripts/, and .github were SHAFT siblings, not chaos-engine/.
    # shortcut: those trees stay out of this catalog; include them if CI or tests must move the inventory.
    tracked_py = _git_tracked_py(root)
    if tracked_py:
        paths = [
            path
            for path in tracked_py
            if not _skipped_packaged_python(path.relative_to(root).as_posix())
        ]
        if include_untracked:
            untracked = [
                path
                for path in _git_untracked_py(root)
                if not _skipped_packaged_python(path.relative_to(root).as_posix())
            ]
            paths = paths + untracked
    else:
        # Fallback to filesystem walk when root is not a git toplevel.
        paths = sorted(
            path
            for path in root.rglob("*.py")
            if path.is_file()
            and not path.is_symlink()
            and "__pycache__" not in path.parts
            and not _skipped_packaged_python(path.relative_to(root).as_posix())
        )
    if not paths:
        raise ValueError("packaged Python source catalog is empty")
    for path in paths:
        relative = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for name in names:
                if name != "__future__" and name in sys.stdlib_module_names:
                    uses.setdefault(name, []).append(relative)
    # One path index, not the same path repeated on every stdlib row.
    order = sorted({path for paths in uses.values() for path in paths})
    number = {path: str(index) for index, path in enumerate(order, start=1)}
    rows = [
        (
            name,
            "stdlib",
            ",".join(number[path] for path in sorted(set(paths))),
            "required",
            "all",
            "python",
            "runtime",
            "fails closed",
        )
        for name, paths in sorted(uses.items())
    ]
    rows.append(
        (
            "files",
            "path index for the rows above",
            " ".join(f"{number[path]}={path}" for path in order),
            "required",
            "all",
            "python",
            "runtime",
            "fails closed",
        )
    )
    return rows


def _managed_dependencies(root: Path) -> list[tuple[object, ...]]:
    specification = json.loads(manifest_path(root, "dependencies.json").read_text(encoding="utf-8"))
    rows = []
    for name, value in sorted(specification["tools"].items()):
        packages = [value["package"], *value.get("with", [])]
        commands = ", ".join(value.get("commands", [name]))
        rows.append(
            (
                name,
                f"Managed commands: {commands}; packages: {', '.join(packages)}.",
                "dependencies.json",
                "required",
                "Windows, Linux, macOS",
                "immutable generation installer",
                "installer receipt",
                "repair full candidate or retain prior active generation",
            )
        )
    return rows


def _skills(root: Path) -> list[tuple[object, ...]]:
    paths = sorted(skills_root(root).glob("*/SKILL.md")) + sorted(
        vendor_root(root).glob("*/skills/*/SKILL.md")
    )
    rows = []
    for path in paths:
        relative = path.relative_to(root).as_posix()
        name = path.parent.name
        required = name in {"chaos-engine", "caveman", "ponytail"}
        rows.append(
            (
                name,
                _description(path),
                relative,
                "required" if required else "optional routed",
                "all hosts",
                "core or pinned vendor installer",
                "canonical skill" if name == "chaos-engine" else "skill package",
                "required skill blocks routing; optional skill reports capability gap",
            )
        )
    return rows


def _literal_assignments(path: Path) -> dict[str, object]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    result = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                try:
                    result[targets[0].id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    # Dynamic assignments are outside the literal inventory.
                    pass
    return result


def _hosts(root: Path) -> list[tuple[object, ...]]:
    hooks = hooks_root(root)
    paths = [hooks / "kernel.py"]
    part_dir = hooks / "kernel_parts"
    if part_dir.is_dir():
        paths.extend(sorted(part_dir.glob("*.py")))
    host_names: list[str] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "HOST_CAPABILITIES":
                if isinstance(node.value, ast.Dict):
                    host_names = [str(ast.literal_eval(key)) for key in node.value.keys]
    if not host_names:
        raise ValueError("kernel host capability map could not be derived")
    return [
        (
            host,
            "Thin native event and JSON protocol adapter.",
            "hooks/kernel.py; runtime/hosts.py",
            "supported adapter",
            "Windows, Linux, macOS",
            "host installer",
            "provider-neutral kernel",
            "unsupported native events remain explicit capability gaps",
        )
        for host in sorted(host_names)
    ]


def _events(root: Path) -> list[tuple[object, ...]]:
    values = _literal_assignments(hooks_root(root) / "lifecycle.py")
    events = values.get("LIFECYCLE_EVENTS")
    if not isinstance(events, tuple):
        raise ValueError("lifecycle event registry could not be derived")
    return [
        (
            event,
            "Normalize native input and evaluate one provider-neutral lifecycle event.",
            "hooks/lifecycle.py; hooks/kernel.py",
            "declared",
            "capability-mapped hosts",
            "generated host adapter",
            "lifecycle kernel",
            "missing mapping fails host parity validation",
        )
        for event in events
    ]


def inventory_sections(root: Path = ROOT, include_untracked: bool = False) -> dict[str, str]:
    static: dict[str, list[tuple[object, ...]]] = {
        "prerequisites": [
            ("Latest stable Python", "Run bootstrap, installer, kernel, and tools without old-runtime defects.", "install.ps1; install.sh; dependencies.json", "managed", "Windows, Linux, macOS", "uv managed Python", "user account", "install stops before activation"),
            ("PowerShell or POSIX shell", "Launch the reviewed bootstrap wrapper.", "install.ps1; install.sh", "required", "platform native", "operating system", "consumer environment", "bootstrap does not start"),
            ("curl or wget", "Download immutable source on POSIX.", "install.sh", "required on POSIX", "Linux, macOS", "operator", "consumer environment", "download fails closed"),
            ("Node.js, npm, and npx", "Provision Memory, Context7 CLI, and plugin MCP runtimes.", "dependencies.json; hooks/launch.js", "managed", "Windows, Linux, macOS", "platform standard provider", "user account", "install stops before activation"),
            ("network", "Resolve source and provision a fresh or upgraded generation.", "bootstrap.py; runtime/dependencies.py", "required for fresh install or upgrade", "Windows, Linux, macOS", "operator", "prior verified generation remains active"),
            ("Git, managed Temurin JDK 25+, and managed Apache Maven", "Build optional Maven Tools MCP cache when ambient JDK/Maven are missing.", "dependencies.json; install.py; runtime/hosts.py", "optional and managed with `--with-maven-tools`", "Windows, Linux, macOS", "managed Temurin/Maven cache plus upstream Maven wrapper", "receipt-owned shared cache", "optional component reports absent"),
        ],
        "external-services": [
            ("GitHub API and raw content", "Resolve immutable source and deliver pull requests.", "bootstrap.py; work-github-playbook.md", "required for remote install and delivery", "network", "operator credentials", "GitHub and repository owner", "install or delivery blocks"),
            ("PyPI and uv package service", "Provision uv, MemPalace, and Graphify packages.", "dependencies.json", "required when generation repair needs Python packages", "network", "uv", "installer generation", "candidate is discarded"),
            ("npm registry", "Provision project-local Memory commands.", "dependencies.json", "required when Memory is missing or stale", "network", "npm", "installer generation", "candidate is discarded"),
            ("host APIs (5-host promotion harness; 10 supported targets: 8 hook-integrated hosts + 2 instruction-only bots)", "Run scheduled paired promotion trials.", "scripts/ci/chaos_engine_promotion.py", "required for promotion only", "scheduled/manual CI", "host credentials", "promotion evaluator", "promotion remains Blocked"),
            ("ShaftHQ/shafthq.github.io", "Publish companion functional documentation.", "repository documentation policy", "required in same delivery campaign", "GitHub", "documentation PR", "documentation repository", "campaign remains incomplete"),
        ],
        # Keep the Memory/MemPalace/Graphify row aligned with .gitignore /
        # hosts.py durable-Memory tracking policy (#5776).
        "generated-assets": [
            ("dependency generations", "Immutable project-local tools and interpreters.", "runtime/dependencies.py", "generated", "Windows, Linux, macOS", "installer", "receipt-owned", "unselected candidate is removed; foreign content is preserved"),
            ("active and previous pointers", "Atomically select current and rollback generations.", "runtime/dependencies.py", "generated", "Windows, Linux, macOS", "installer", "installer control plane", "invalid pointer fails closed"),
            ("host adapters and receipts", "Install native hook, skill, plugin, and MCP projections.", "runtime/hosts.py", "generated and trackable", "8 hook-integrated hosts + 2 instruction-only bots (10 supported targets)", "host installer", "receipt-owned", "rollback restores exact prior bytes"),
            ("Memory, MemPalace, and Graphify state", "Persist canonical Memory/relations (tracked) plus derived indexes (`graphify-out/`, MemPalace palace data, `.memory` runtime).", ".gitignore; runtime/hosts.py", "durable Memory tracked; derived indexes untracked", "project local", "owned tools", "project or derived single writer", "doctor reports recovery-required"),
            ("reports, caches, and evaluation receipts", "Carry bounded diagnostics without transcripts or secrets.", ".gitignore; chaos_engine_promotion.py", "generated and never tracked", "local and CI", "requesting command", "ephemeral evidence owner", "missing evidence blocks promotion"),
        ],
    }
    rows = {
        "prerequisites": static["prerequisites"],
        "python-libraries": _python_libraries(root, include_untracked=include_untracked),
        "managed-dependencies": _managed_dependencies(root),
        "skills": _skills(root),
        "hosts": _hosts(root),
        "lifecycle-events": _events(root),
        "external-services": static["external-services"],
        "generated-assets": static["generated-assets"],
    }
    return {name: _table(values) for name, values in rows.items()}


def rendered_inventory(root: Path = ROOT, include_untracked: bool = False) -> str:
    parts = []
    for name, table in inventory_sections(root, include_untracked=include_untracked).items():
        title = name.replace("-", " ").title()
        parts.append(
            f"### {title}\n\n<!-- inventory:{name}:start -->\n{table}\n<!-- inventory:{name}:end -->"
        )
    return "\n\n".join(parts)


def _load_aggregate(root: Path) -> dict[str, object]:
    path = root / AGGREGATE
    if not path.is_file():
        raise ValueError(f"missing committed aggregate: {AGGREGATE.as_posix()}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("committed aggregate must be a JSON object")
    return value


def render_omniroute_evidence(root: Path = ROOT) -> str:
    """Render the README evidence block from the committed #5522 aggregate only."""
    evidence = _load_aggregate(root)
    identity = evidence.get("identity")
    metrics = evidence.get("metrics")
    comparison = evidence.get("comparison")
    accounting = evidence.get("trialAccounting")
    if not isinstance(identity, dict) or not isinstance(metrics, dict):
        raise ValueError("committed aggregate identity/metrics are invalid")
    if not isinstance(comparison, dict) or not isinstance(accounting, dict):
        raise ValueError("committed aggregate comparison/accounting are invalid")
    gate = comparison.get("gateVerdict")
    if not isinstance(gate, dict):
        raise ValueError("committed aggregate gateVerdict is invalid")
    control = metrics.get("control")
    treatment = metrics.get("chaos-engine")
    if not isinstance(control, dict) or not isinstance(treatment, dict):
        raise ValueError("committed aggregate arm metrics are invalid")

    task_names = []
    for task in identity.get("tasks") or []:
        if isinstance(task, dict) and isinstance(task.get("name"), str):
            task_names.append(task["name"])
    models = evidence.get("modelsUsed") or []
    if not isinstance(models, list):
        models = []
    model_text = ", ".join(str(model) for model in models) or "UNAVAILABLE"

    lines = [
        "This section is generated from",
        "[`decision-quality-calibration.aggregate.json`](evidence/decision-quality-calibration.aggregate.json).",
        "Do not hand-edit the numbers; refresh with",
        "`python3 scripts/ci/validate_chaos_engine_readme.py --write`.",
        "",
        "Label: **directional walking skeleton** (n="
        f"{accounting.get('observed')}/{accounting.get('planned')} observed/planned trials).",
        "This is not a Harbor 95% CI powered pilot.",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Gate verdict | {gate.get('verdict')} |",
        f"| Gate reason | {gate.get('reason')} |",
        f"| Correctness delta (treatment - control) | {comparison.get('correctnessDelta')} |",
        f"| Models used | {model_text} |",
        f"| Preferred model | {identity.get('preferredModel')} |",
        f"| Tasks | {', '.join(task_names)} |",
        f"| Status | {evidence.get('status')} |",
        "",
        "| Metric | control | chaos-engine |",
        "| --- | --- | --- |",
    ]
    for name in EVIDENCE_METRICS:
        lines.append(f"| `{name}` | {control.get(name)} | {treatment.get(name)} |")
    lines.extend(
        [
            "",
            "Methodology and final report:",
            "[decision-quality-calibration.md](evidence/decision-quality-calibration.md),",
            "[decision-quality-report.md](evidence/decision-quality-report.md).",
            "Missing telemetry remains the literal `UNAVAILABLE` (never `0`).",
        ]
    )
    return "\n".join(lines)


def evidence_sections(root: Path = ROOT) -> dict[str, str]:
    return {"omniroute-calibration": render_omniroute_evidence(root)}


def _skip_spaces(value: str, position: int) -> int:
    while position < len(value) and value[position] in " \t":
        position += 1
    return position


def _parse_mermaid_node(value: str, position: int) -> int:
    position = _skip_spaces(value, position)
    if value.startswith("[*]", position):
        return position + 3
    identifier = MERMAID_IDENTIFIER.match(value, position)
    if identifier is None:
        raise ValueError("node identifier")
    position = identifier.end()
    if position == len(value) or value[position] not in "[{":
        return position
    opener = value[position]
    doubled = opener == "[" and value.startswith("[[", position)
    closing = "]]" if doubled else "]" if opener == "[" else "}"
    content_start = position + (2 if doubled else 1)
    content_end = value.find(closing, content_start)
    if content_end < 0:
        raise ValueError("unclosed node")
    content = value[content_start:content_end]
    if not content.strip() or any(character in content for character in "[]{}"):
        raise ValueError("invalid node label")
    if content[0] in "\"'" and (len(content) < 2 or content[-1] != content[0]):
        raise ValueError("unclosed quoted node label")
    return content_end + len(closing)


def _parse_mermaid_edge(value: str) -> None:
    position = _parse_mermaid_node(value, 0)
    position = _skip_spaces(value, position)
    arrow = next((token for token in ("-.->", "-->") if value.startswith(token, position)), None)
    if arrow is None:
        raise ValueError("edge operator")
    position = _skip_spaces(value, position + len(arrow))
    if position < len(value) and value[position] == "|":
        end = value.find("|", position + 1)
        if end < 0 or not value[position + 1 : end].strip():
            raise ValueError("edge label")
        position = _skip_spaces(value, end + 1)
    position = _parse_mermaid_node(value, position)
    if _skip_spaces(value, position) != len(value):
        raise ValueError("trailing Mermaid syntax")


def _parse_mermaid(readme: str) -> tuple[set[str], list[str]]:
    blocks = MERMAID_FENCE.findall(readme)
    errors: list[str] = []
    if len(blocks) != readme.count("```mermaid"):
        errors.append("Mermaid syntax has an unterminated fenced block")
    titles: list[str] = []
    for index, block in enumerate(blocks, start=1):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines or MERMAID_DIRECTIVE.fullmatch(lines[0]) is None:
            errors.append(f"Mermaid syntax block {index} has an invalid diagram directive")
            continue
        title_count = 0
        description_count = 0
        for line in lines[1:]:
            if line.startswith("accTitle:"):
                title = line.partition(":")[2].strip()
                title_count += 1
                if title:
                    titles.append(title)
                else:
                    errors.append(f"Mermaid syntax block {index} has a blank accTitle")
                continue
            if line.startswith("accDescr:"):
                description_count += 1
                if not line.partition(":")[2].strip():
                    errors.append(f"Mermaid syntax block {index} has a blank accDescr")
                continue
            try:
                _parse_mermaid_edge(line)
            except ValueError:
                errors.append(f"Mermaid syntax block {index} has an invalid statement")
        if title_count != 1 or description_count != 1:
            errors.append(
                f"Mermaid syntax block {index} requires one accTitle and one accDescr"
            )
    if len(titles) != len(set(titles)):
        errors.append("Mermaid syntax contains duplicate accTitle values")
    return set(titles), errors


def _replace_marked_section(readme: str, kind: str, name: str, body: str) -> str:
    start = f"<!-- {kind}:{name}:start -->"
    end = f"<!-- {kind}:{name}:end -->"
    if readme.count(start) != 1 or readme.count(end) != 1:
        raise ValueError(f"{kind} marker count is invalid: {name}")
    before, rest = readme.split(start, 1)
    _, after = rest.split(end, 1)
    return f"{before}{start}\n{body}\n{end}{after}"


def _topology_text(root: Path, readme: str) -> str:
    """README plus docs/guides/architecture.md. Standalone docs moved the diagrams there."""
    architecture = root / "docs/guides/architecture.md"
    if not architecture.is_file():
        return readme
    return readme + "\n" + architecture.read_text(encoding="utf-8")


def validate(root: Path = ROOT, include_untracked: bool = False) -> list[str]:
    readme = (root / README).read_text(encoding="utf-8")
    errors: list[str] = []
    for name, table in inventory_sections(root, include_untracked=include_untracked).items():
        start = f"<!-- inventory:{name}:start -->"
        end = f"<!-- inventory:{name}:end -->"
        if readme.count(start) != 1 or readme.count(end) != 1:
            errors.append(f"inventory marker count is invalid: {name}")
            continue
        actual = readme.split(start, 1)[1].split(end, 1)[0].strip()
        if actual != table:
            errors.append(f"source-derived inventory drift: {name}")
    try:
        sections = evidence_sections(root)
    except ValueError as exc:
        errors.append(str(exc))
        sections = {}
    for name in EVIDENCE_MARKERS:
        start = f"<!-- evidence:{name}:start -->"
        end = f"<!-- evidence:{name}:end -->"
        if readme.count(start) != 1 or readme.count(end) != 1:
            errors.append(f"evidence marker count is invalid: {name}")
            continue
        expected = sections.get(name)
        if expected is None:
            continue
        actual = readme.split(start, 1)[1].split(end, 1)[0].strip()
        if actual != expected:
            errors.append(f"source-derived evidence drift: {name}")
    titles, mermaid_errors = _parse_mermaid(_topology_text(root, readme))
    errors.extend(mermaid_errors)
    missing_titles = REQUIRED_DIAGRAMS - titles
    if missing_titles:
        errors.append("missing Mermaid topology diagrams: " + ", ".join(sorted(missing_titles)))
    if "ShaftHQ/shafthq.github.io" not in readme or "same delivery campaign" not in readme:
        errors.append("companion documentation delivery policy is missing")
    lowered = readme.casefold()
    for retired in ("memory load", "mempalace wake-up"):
        if retired in lowered:
            errors.append(f"retired startup retrieval language remains: {retired}")
    errors.extend(_ghost_findings(root))
    errors.extend(_llms_findings(root))
    return errors


def _llms_findings(root: Path) -> list[str]:
    gen_path = root / "scripts" / "docs" / "gen_reference.py"
    if not gen_path.is_file():
        return []
    spec = importlib.util.spec_from_file_location("ce_gen_reference_llms", gen_path)
    if spec is None or spec.loader is None:
        return ["gen_reference.py missing"]
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn = getattr(module, "validate_llms_txt", None)
    return list(fn(root)) if callable(fn) else []


def _ghost_findings(root: Path) -> list[str]:
    """Load the sibling checker without requiring the package on sys.path."""
    sibling = Path(__file__).resolve().parent / "validate_agent_guidance.py"
    spec = importlib.util.spec_from_file_location("ce_guidance_ghosts", sibling)
    if spec is None or spec.loader is None:
        return ["ghost checker missing"]
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ghost_findings(root)


def write_generated(root: Path = ROOT, include_untracked: bool = False) -> None:
    """Rewrite source-derived inventory and evidence sections between markers."""
    root = root.resolve()
    path = root / README
    readme = path.read_text(encoding="utf-8")
    for name, table in inventory_sections(root, include_untracked=include_untracked).items():
        readme = _replace_marked_section(readme, "inventory", name, table)
    for name, body in evidence_sections(root).items():
        readme = _replace_marked_section(readme, "evidence", name, body)
    path.write_text(readme, encoding="utf-8")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--root", type=Path, default=ROOT)
    result.add_argument("--check", action="store_true", help="validate generated inventory and llms.txt (default)")
    result.add_argument("--render", action="store_true")
    result.add_argument(
        "--write",
        action="store_true",
        help="refresh source-derived README inventory sections",
    )
    result.add_argument(
        "--include-untracked",
        action="store_true",
        help="also census untracked files (default: tracked only)",
    )
    return result


def main() -> int:
    arguments = parser().parse_args()
    root = arguments.root.resolve()
    if arguments.render:
        print(rendered_inventory(root, include_untracked=arguments.include_untracked))
        return 0
    if arguments.write:
        if sys.version_info[:2] != (3, 14):
            print(
                "source inventory --write requires Python 3.14; "
                f"running {sys.version.split()[0]} would write a different stdlib census",
                file=sys.stderr,
            )
            return 1
        write_generated(root, include_untracked=arguments.include_untracked)
    errors = validate(root, include_untracked=arguments.include_untracked)
    for error in errors:
        print(error, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
