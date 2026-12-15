#!/usr/bin/env python3
"""Generate and check the one ChaosEngine harness/skill index (#6177).

`harness-index.json` is the single source for the router catalog
(`references/catalog.md`), the repository skills map block, both
marketplace manifests, `expected_skill_names`, and the retrieve-gate
harness allowlist (`hooks/retrieve_justification.py`). Zero LLM, stdlib only.

    python3 .chaos-engine/runtime/harness_index.py --check
    python3 chaos-engine/runtime/harness_index.py --write   # repo-only: source tree
"""

from __future__ import annotations

import argparse
import json
import re
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

INDEX_NAME = "harness-index.json"
CATALOG = "references/catalog.md"
HOSTS = ("claude", "codex", "copilot", "gemini", "grok", "opencode", "cursor", "grok-bot", "openbot", "antigravity")
HOOK_HOSTS = ("claude", "codex", "copilot", "gemini", "grok", "opencode", "cursor", "antigravity")
HARNESS_ROOTS = (
    ".chaos-engine/",
    "chaos-engine/",
    ".chaos-engine-state/",
    "plugins/",
    ".agents/",
    ".claude/",
    ".claude-plugin/",
    ".codex/",
    ".codex-plugin/",
    ".gemini/",
    ".grok/",
    ".opencode/",
    ".cursor/",
    ".github/hooks/",
    ".github/skills/",
    ".memory/",
)
HARNESS_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".github/copilot-instructions.md",
    ".mcp.json",
    "mempalace.yaml",
    ".graphifyignore",
)
README_START = "<!-- HARNESS-INDEX:START -->"
README_END = "<!-- HARNESS-INDEX:END -->"

_NATIVE = {"claude": "plugin", "codex": "plugin"}
_ADAPTER = {"gemini": "adapter", "grok": "adapter", "copilot": "adapter", "antigravity": "adapter"}

# name, kind, path, description, family, codex default
SKILLS = (
    ("chaos-engine", "portable", "skills/chaos-engine/SKILL.md", "Use at task start on every host: canonical ChaosEngine router for main threads and delegates.",
     "core"),
    ("work-item", "portable", "skills/work-item/SKILL.md", "Use to manage work items across GitHub, GitLab, and ADO boards.", "delivery"),
    ("self-improve", "portable", "skills/self-improve/SKILL.md", "Use after delivery to file harness issues and queue retro tips.",
     "learning"),
    ("learn-from-external-harnesses", "portable", "skills/learn-from-external-harnesses/SKILL.md", "Use when scanning or learning from external repos or harnesses.",
     "on-demand"),
    ("opencode-delegate", "portable", "skills/opencode-delegate/SKILL.md", "Use to delegate one free local OpenCode writer pass to edit.",
     "on-demand"),
    ("explore", "portable", "skills/explore/SKILL.md", "Use when refreshing a project knowledge base via tool.py explore.",
     "on-demand"),
    ("kanban", "portable", "skills/kanban/SKILL.md", "Use for multi-deliverable boards: WIP 1 writer + 2 review, DoD.", "delivery"),
    ("architect", "portable", "skills/architect/SKILL.md", "Use for design judgement: requirements, ADRs, contracts, debug.", "delivery"),
    ("codebase-onboarding", "portable", "skills/codebase-onboarding/SKILL.md", "Use when mapping unfamiliar repos: topology, invariants, risk.",
     "on-demand"),
    ("product-discovery", "portable", "skills/product-discovery/SKILL.md", "Use to turn ambiguous asks into decision-ready specs and slices.",
     "on-demand"),
    ("engineering-craft", "portable", "skills/engineering-craft/SKILL.md", "Use for language-agnostic code craft: clarity, invariants, APIs.",
     "on-demand"),
    ("incident-rca", "portable", "skills/incident-rca/SKILL.md", "Use for scientific debugging: isolate, prove, and prevent RCA.",
     "on-demand"),
    ("sre-operations", "portable", "skills/sre-operations/SKILL.md", "Use for production readiness, safe rollouts, and observability.",
     "on-demand"),
    ("data-and-ai-systems", "portable", "skills/data-and-ai-systems/SKILL.md", "Use for data pipelines, contracts, and production AI/LLM apps.",
     "on-demand"),
    # On demand: one grouped core-card row. Bodies stay unloaded until that route matches.
    ("technical-presentations", "portable", "skills/technical-presentations/SKILL.md", "Use on demand to plan, build, or review technical talks/decks.",
     "on-demand"),
    # On demand: linked from the core card, bot-entry, and done/handoff paths.
    ("pre-done-self-review", "portable", "skills/pre-done-self-review/SKILL.md", "Use before claiming Done or handoff to reconcile every item.", "on-demand"),
    # On demand: core-card group row when applying for a job.
    ("job-search", "portable", "addons/job-search/SKILL.md",
     "Use when searching for a role, choosing the application channel (email, LinkedIn, or ATS), or drafting one application.",
     "on-demand"),
    # On demand: owned-channel comms — voice profiles, post preflight, inbox triage.
    ("owned-channel-comms", "portable", "addons/owned-channel-comms/SKILL.md",
     "Use when writing or triaging posts, replies, or inbox threads on owned channels.",
     "on-demand"),
    # On demand: design cards and objective QC. Not an always-loaded route.
    ("design-skills", "portable", "addons/design-skills/SKILL.md",
     "Use when a web/image/motion/video task needs one verified design card plus objective QC.",
     "on-demand"),
    ("course-studio", "portable", "addons/course-studio/SKILL.md",
     "Use when building a branch-tested technical course repo, student extracts, or multi-chapter training decks.",
     "on-demand"),
    ("artcraft-suite", "portable", "addons/artcraft-suite/SKILL.md",
     "Use when editing or generating photos, RAW, video, motion, 2D animation, slide decks, vectors, layouts, UI, PDFs, docs, sheets, CAD, 3D, or audio with ArtCraft.",
     "on-demand"),
    ("secure-by-design", "portable", "addons/secure-by-design/SKILL.md",
     "Use when designing zero-trust mTLS/OIDC pairing, sealed CI/CD releases, ANR-proof mobile clients, agentic CLI turn detectors, or mobile terminal UX.",
     "on-demand"),
    # On demand: source-of-truth docs, status vocabulary, journey maps (#7726).
    ("docs-hygiene", "portable", "skills/docs-hygiene/SKILL.md", "Use for source-of-truth docs, status tables, and formula checks.",
     "on-demand"),
    ("git-cleanup", "portable", "skills/git-cleanup/SKILL.md", "Use when cleaning dirty worktrees or stray branches (ask first).", "delivery"),
    ("ci-cd", "portable", "skills/ci-cd/SKILL.md", "Use when auditing, designing, or speeding up CI/CD & PR waits.",
     "delivery"),
    ("security-audit", "portable", "skills/security-audit/SKILL.md", "Use when auditing a repository we own or executable security tests; a 2nd pass confirms all findings.",
     "on-demand"),
    # On demand: testing skills stay in the level-1 catalog, not the always-loaded router.
    ("test-engineering", "portable", "skills/test-engineering/SKILL.md", "Use when you route test analysis, coverage evidence, flake triage, and an ISO 29119 report.",
     "on-demand"),
    ("web-e2e-automation", "portable", "skills/web-e2e-automation/SKILL.md", "Use when writing web E2E tests: locators, network faults, Playwright, and Selenium BiDi; one ref per turn.",
     "on-demand"),
    ("api-integration-testing", "portable", "skills/api-integration-testing/SKILL.md", "Use for HTTP, event, or contract API tests; delegate pack syntax via route() and keep coverage, schema, review gates.",
     "on-demand"),
    ("test-env-setup", "portable", "skills/test-env-setup/SKILL.md", "Use when a web, grid, mobile, or API host needs setup: read-only doctor first; ask before install.",
     "on-demand"),
    ("mobile-testing", "portable", "skills/mobile-testing/SKILL.md", "Use when authoring Android/iOS UI tests: probe host, then locators, deep links, permissions, reset.",
     "on-demand"),
    ("database-testing", "portable", "skills/database-testing/SKILL.md", "Use for schema, migrations, ACID, concurrency, and query plans.",
     "on-demand"),
    ("e2e-scenario-orchestration", "portable", "skills/e2e-scenario-orchestration/SKILL.md", "Use for cross-layer web, mobile, API, and DB E2E user journeys.",
     "on-demand"),
    ("unit-and-component-testing", "portable", "skills/unit-and-component-testing/SKILL.md", "Use for isolated unit, mounted component, and service tests.",
     "on-demand"),
    ("owner-consult", "portable", "skills/owner-consult/SKILL.md", "Use when owner input is required before acting on a decision.",
     "on-demand"),
    ("local-agency", "portable", "skills/local-agency/SKILL.md", "Use in orchestrated mode for a free local writer before paid.", "delegation"),
    ("local-runtimes", "portable", "skills/local-runtimes/SKILL.md", "Use when the delegation ladder already picked a local runtime.", "local-runtime"),
    ("brain-retrieval", "portable", "skills/brain-retrieval/SKILL.md", "Use when tracing callers, impact, and why a decision was made.",
     "on-demand"),
    ("mcp-cli", "portable", "skills/mcp-cli/SKILL.md", "Use tool.py mcp to call one MCP server; leases are opt-in only.",
     "on-demand"),
    ("requirements-intake", "portable", "skills/requirements-intake/SKILL.md", "Use to pull Jira, ADO, GitHub, or GitLab issues into a spec.",
     "on-demand"),
    ("non-functional-testing", "portable", "skills/non-functional-testing/SKILL.md", "Use for perf, load, WCAG accessibility, visual, and chaos tests.",
     "on-demand"),
    ("token-and-context-efficiency", "portable", "skills/token-and-context-efficiency/SKILL.md", "Use to optimize token spend, cache hits, compaction & routing.",
     "on-demand"),
    ("autonomous-routines-and-automations", "portable", "skills/autonomous-routines-and-automations/SKILL.md", "Use to design or audit scheduled/event routines via 5-part spec.",
     "on-demand"),
    ("grok-host-hardening", "portable", "skills/grok-host-hardening/SKILL.md", "Use to configure or audit .grok TOML policy, hooks, and MCP.",
     "on-demand"),
)
VENDOR = (
    ("caveman", "vendor/caveman/skills/caveman/SKILL.md",
     "Ultra-compressed communication companion. Use on every reply at ultra intensity; mandatory on "
     "the implementation path. Stop only with 'stop caveman' or 'normal mode'.", "INSTALLED_BY_DEFAULT"),
    ("ultracave", "vendor/caveman/skills/ultracave/SKILL.md",
     "Upstream caveman ultra intensity, stored as its own skill. Use when the pinned mode is ultra: "
     "fragments, each fact once, payload kept verbatim. Stop with 'stop caveman' or 'normal mode'.",
     "INSTALLED_BY_DEFAULT"),
    ("ponytail", "vendor/ponytail/skills/ponytail/SKILL.md",
     "Laziest-solution-that-works companion. Use at ultra before the first edit on the "
     "implementation path to choose the smallest correct change. Stop with 'stop ponytail'.",
     "INSTALLED_BY_DEFAULT"),
    ("icm-architect", "vendor/icm-architect/skills/icm-architect/SKILL.md",
     "Advisory ICM workspace architect (folder structure as agent architecture). Use only when the "
     "task is ICM, workspace structure, or 'ICM this' design work.", "AVAILABLE"),
)
ROLES = (
    ("orchestrator", "Plan, architecture, synthesis, and final verification."),
    ("implementer", "One bounded specification before consolidated validation."),
    ("reviewer", "Independent read-only adversarial review; never edit."),
    ("tester", "Reproduce behavior; regression and acceptance evidence."),
    ("mechanical-helper", "Deterministic reversible spec-exact work; stop on ambiguity."),
    ("scout", "Taint-isolated web-only Deep Research Scout; web search/fetch only."),
)
ROUTES = (
    ("Zero-LLM first", "references/zero-llm-catalog.md",
     "Use when install, doctor, or repair can run as a script before any host chat. Prefer these deterministic paths."),
    ("Heal", "references/heal-route.md",
     "Use when a drifted install, wiped runtime, or unhealthy doctor must be repaired by file path."),
    ("Level-1 catalog", "references/level-1-catalog.md",
     "Use when a task needs a secondary skill or tool beyond the core router. The list stays short and sorted."),
    ("Context firewall", "references/context-firewall.md",
     "Use when research or a multi-file explore should run in an isolated subagent so the parent stays small."),
    ("harness-learn", "references/harness-learn.md",
     "Use when repeated session traces show the git-tracked overlay should change; tune the harness in the repo, never under a user-home skill directory (`~/.grok/skills` is one host example)."),
    ("design-loop", "references/design-loop.md",
     "Use when a design document needs write-review-revise rounds until zero open review issues remain."),
    ("deep-research", "references/deep-research.md",
     "Use when a question needs bounded parallel research with verification and a cited final report. Not for single-fact lookups."),
    ("ui-delivery", "references/ui-delivery.md",
     "Use when a change touches user-visible UI, layout, styling, or themes: red-then-green e2e, measured geometry, viewport x theme matrix."),
    ("public-landing", "references/public-landing.md",
     "Use when a public calling card or product landing page must convince a human, rank in search, and orient an agent without becoming a second policy."),
    ("learn-traces", "references/learn-traces.md",
     "Use when session traces must be mapped, reduced, and verified into lessons without a host TUI runner."),
    ("Meta-optimize", "references/meta-optimize.md",
     "Use when a periodic offline review of shared logs is due. This is not a continuous session hook."),
    ("Draft skill PR", "references/draft-skill-pr.md",
     "Use when an opt-in eval-gated draft skill pull request is requested. The default is off."),
    ("Token budget", "references/token-budget-modes.md",
     "Use when triage or the environment selects an ultra-lean, balanced, or deep token budget."),
    ("Eliminate waste", "references/eliminate-waste.md",
     "Use when a hop, retry, or duplicate tool does not change the next decision and should be dropped."),
    ("Prefer CLI over MCP", "references/prefer-cli-over-mcp.md",
     "Use when CLI and MCP both fit the same job; prefer the CLI, and gh when it is configured."),
    ("No proxy", "references/no-proxy.md",
     "Use when a task would install, pin, or wrap a traffic proxy. Never install one."),
    ("GAP-EXIT2 UX", "references/host-parity-matrix.md",
     "Use when Grok, Copilot, Cursor, or OpenCode may not honor an exit-2 hard block and the compensating checklist applies."),
    ("Add-ons", "references/addons.md",
     "Use when a task fits an optional add-on (design, video, or a project pack): list, install, remove, or load one."),
    ("Complexity gate", "references/complexity-gate.md",
     "Use when a hot-spot dispatch change must treat a static-analysis Complexity ACTION_REQUIRED as a unit failure."),
    ("Durable jobs", "references/durable-jobs.md",
     "Use when work runs longer than a few minutes and must survive the agent session being killed, with no duplicate workers."),
    ("Docs follow the change", "references/docs-follow-change.md",
     "Use when a change alters a command, flag, default, or other reader-facing contract, including work already done in the session."),
    ("Model routing", "references/model-routing.md",
     "Use when configuring user-owned tier routing profiles, cache-stable prefixes, or quota-aware fallback."),
)
ROUTE_START = "<!-- HARNESS-ROUTES:START -->"
ROUTE_END = "<!-- HARNESS-ROUTES:END -->"
_USER_OVERLAY_SECTION = (
    "## USER-OVERLAY\n\n"
    "<!-- USER-OVERLAY:START -->\n"
    "Promoted overlay skills are listed by path in `.chaos-engine-state/user-overlay-pointer.md`. "
    "The pointer is CE-owned. Deleting it does not change the user overlay. "
    "Uninstall removes the pointer. Host fallback (repo-only): `docs/guides/explore-hosts.md`.\n"
    "<!-- USER-OVERLAY:END -->\n"
)


def _hosts(native: dict[str, str], default: str = "catalog") -> dict[str, str]:
    return {host: native.get(host, default) for host in HOSTS}


_REF_STOPWORDS = frozenset({
    "the", "and", "for", "with", "use", "when", "from", "this", "that", "into",
    "only", "not", "are", "file", "files", "code", "path", "step", "steps",
    "test", "tests", "md", "run", "one", "per", "via", "all", "any", "non",
    "new", "old", "pre", "post", "guide", "reference", "references", "card",
})
_HEADING_RE = re.compile(r"(?m)^#{1,3}\s+(.+)$")
_TICK_RE = re.compile(r"`([A-Za-z0-9][A-Za-z0-9._:/-]{1,48})`")
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,32}")


def _extract_reference_meta(path: Path) -> tuple[str, list[str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    title = ""
    headings: list[str] = []
    for match in _HEADING_RE.finditer(text):
        heading = match.group(1).strip()
        if not title and match.group(0).startswith("# "):
            title = heading
        headings.append(heading)
    if not title:
        title = path.stem.replace("-", " ").title()
    raw_parts = [path.stem.replace("-", " ").replace("_", " "), *headings, *_TICK_RE.findall(text)[:24]]
    keywords: list[str] = []
    seen: set[str] = set()
    for part in raw_parts:
        for tok in _TOKEN_RE.findall(part.casefold()):
            tok = tok.strip("._-")
            if len(tok) < 2 or tok.isdigit() or tok in _REF_STOPWORDS or tok in seen:
                continue
            seen.add(tok)
            keywords.append(tok)
            if len(keywords) >= 7:
                return title, keywords
    return title, keywords


def build_reference_entries(source: Path | None = None) -> list[dict]:
    """Index all L2 ``skills/*/references/**/*.md`` cards without growing always-loaded budgets."""
    base = source or HERE
    skills_dir = base / "skills"
    if not skills_dir.is_dir():
        return []
    refs: list[dict] = []
    for path in sorted(skills_dir.glob("*/references/**/*.md")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        parts = rel.split("/")
        parent_skill = parts[1] if len(parts) > 1 else ""
        title, keywords = _extract_reference_meta(path)
        refs.append({
            "kind": "skill-reference",
            "parent_skill": parent_skill,
            "path": rel,
            "title": title,
            "keywords": keywords,
        })
    return refs


def build_index(source: Path | None = None) -> dict:
    entries: list[dict] = []
    for name, kind, path, description, family in SKILLS:
        native = {**_NATIVE, **(_ADAPTER if name == "chaos-engine" else {})}
        entries.append({
            "name": name, "kind": kind, "path": path, "description": description,
            "family": family, "hosts": _hosts(native),
        })
    for name, path, description, codex_default in VENDOR:
        # ultracave is the intensity body inside the caveman plugin, not its own plugin.
        native = {} if name == "ultracave" else _NATIVE
        entries.append({
            "name": name, "kind": "vendor", "path": path, "description": description,
            "family": "companion", "codexDefault": codex_default, "hosts": _hosts(native),
        })
    for name, description in ROLES:
        role_hosts = {"claude": "adapter", "codex": "adapter"}
        if name == "scout":
            role_hosts["grok"] = "adapter"
        entries.append({
            "name": name, "kind": "role", "path": "references/roles.md", "anchor": name,
            "description": description, "family": "role",
            "hosts": _hosts(role_hosts),
        })
    for name, path, description in ROUTES:
        entries.append({
            "name": name, "kind": "route", "path": path, "description": description,
            "family": "reference", "hosts": _hosts({}),
        })
    return {
        "schemaVersion": 1,
        "generator": "harness_index.py",
        "hosts": list(HOSTS),
        "hookHosts": list(HOOK_HOSTS),
        "harnessRoots": list(HARNESS_ROOTS),
        "harnessFiles": list(HARNESS_FILES),
        "entries": entries,
        "references": build_reference_entries(source),
    }


def render_index(index: dict) -> str:
    return json.dumps(index, sort_keys=True, separators=(",", ":")) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "/")


def render_catalog(index: dict) -> str:
    lines = [
        "# Catalog",
        "",
        "Generated by [harness_index.py](../runtime/harness_index.py) from",
        "[harness-index.json](../manifests/harness-index.json); edit the index source, then run",
        "`python3 .chaos-engine/runtime/harness_index.py --check`. Load a body on demand.",
        "router-skill-inventory-contract: a portable or vendor skill name absent from this",
        "catalog, or a catalog SKILL.md path missing or untracked, fails closed. Local runtime",
        "routes are reached through `local-runtimes`; roles through their adapters.",
        "",
        "## Catalog",
        "",
        "| name | description | path | open |",
        "| --- | --- | --- | --- |",
    ]
    for entry in index["entries"]:
        target = entry["path"] + (f"#{entry['anchor']}" if entry.get("anchor") else "")
        # Addon bodies stay out of the default portable payload. Link the shipped add-on page.
        href = "addons.md" if entry["path"].startswith("addons/") else f"../{target}"
        lines.append(
            f"| {entry['name']} | {_cell(entry['description'])} | `{target}` | [{entry['kind']}]({href}) |"
        )
    lines.append("")
    lines.append("Lean and Agile coverage: [lean-agile](lean-agile.md).")
    return "\n".join(lines) + "\n"


ROUTER_USE = {
    "kanban": "several deliverables, tickets, or delegates",
    "work-item": "open or rewrite an issue or work item",
    "self-improve": "after final delivery",
    "git-cleanup": "dirty worktree or stray branches",
    "ci-cd": "slow merges, CI",
    "architect": "design, API, risk, review",
    "local-agency": "delegate to local OSS agents",
    "local-runtimes": "pick a local inference runtime",
    "Zero-LLM first": "install, doctor, repair by script",
    "Heal": "drifted or unhealthy install",
    "Level-1 catalog": "secondary skill or tool needed",
    "Context firewall": "isolate broad research",
    "harness-learn": "traces show the overlay should change",
    "design-loop": "design doc needs review rounds",
    "deep-research": "cited multi-source research",
    "ui-delivery": "user-visible UI",
    "public-landing": "calling card or product page",
    "learn-traces": "turn traces into lessons",
    "Meta-optimize": "periodic offline log review",
    "Draft skill PR": "opt-in eval-gated skill PR",
    "Token budget": "lean, balanced, or deep",
    "Eliminate waste": "a hop or retry adds no decision",
    "Prefer CLI over MCP": "CLI and MCP both fit",
    "No proxy": "a task would add a traffic proxy",
    "GAP-EXIT2 UX": "host ignores exit-2 hard blocks",
    "Add-ons": "design, video, or project pack",
    "Complexity gate": "complexity gate",
    "Durable jobs": "outlives the session",
    "Docs follow the change": "a reader-facing contract changes",
    "Model routing": "configure user-owned tier routing and quotas",
    "security-audit": "audit a repository we own",
    "codebase-onboarding": "enter an unfamiliar repository",
    "product-discovery": "ambiguous ask -> decision-ready spec",
    "engineering-craft": "boundaries, types, refactoring, perf",
    "incident-rca": "scientific debugging, bisect, postmortem",
    "sre-operations": "rollouts, observability, SLO, DR",
    "data-and-ai-systems": "pipelines, contracts, LLM/agent evals",
    "explore": "refresh or query project knowledge base",
    "brain-retrieval": "trace callers, impact, and prior decisions",
}


# On-demand skills that still get one always-loaded route row. Family stays on-demand.
ROUTED_ON_DEMAND = frozenset({
    "security-audit",
    "codebase-onboarding",
    "product-discovery",
    "engineering-craft",
    "incident-rca",
    "sre-operations",
    "data-and-ai-systems",
    "explore",
    "brain-retrieval",
})


LOCAL_LLM_SKILLS = frozenset({
    "local-runtimes", "local-agency",
})


def render_route_table(index: dict) -> str:
    lines = ["| Route | Use when | Load |", "| --- | --- | --- |"]
    selected = [
        entry for entry in index["entries"]
        if entry.get("family") == "reference"
        or (entry["kind"] in {"portable", "route"} and entry["name"] != "chaos-engine"
            and (entry.get("family") != "on-demand" or entry["name"] in ROUTED_ON_DEMAND))
    ]
    selected.sort(key=lambda entry: entry.get("family") == "reference")
    local = [entry for entry in selected if entry["name"] in LOCAL_LLM_SKILLS]
    if local:
        links = ", ".join(
            f"[{entry['name']}](../{entry['path'][len('skills/'):]})"
            for entry in sorted(local, key=lambda entry: entry["name"] != "local-runtimes")
        )
        lines.append(f"| Local LLM | local runtime or agents | {links} |")
    for entry in selected:
        if entry in local:
            continue
        path = entry["path"]
        filename = path.rsplit("/", 1)[-1]
        href = "../" + path[len("skills/"):] if path.startswith("skills/") else "../../" + path
        use = ROUTER_USE[entry["name"]]
        label = {
            "harness-learn": "Harness learn",
            "design-loop": "Design loop",
            "deep-research": "Deep research",
            "ui-delivery": "UI delivery",
            "public-landing": "Public landing",
            "learn-traces": "Learn traces",
            "git-cleanup": "Git cleanup",
            "ci-cd": "CI",
            "security-audit": "Security audit",
            "codebase-onboarding": "Codebase onboarding",
            "product-discovery": "Product discovery",
            "engineering-craft": "Engineering craft",
            "incident-rca": "Incident RCA",
            "sre-operations": "SRE operations",
            "data-and-ai-systems": "Data and AI systems",
            "explore": "Explore",
            "brain-retrieval": "Brain retrieval",
        }.get(entry["name"], entry["name"])
        lines.append(f"| {label} | {use} | [{filename}]({href}) |")
    return "\n".join(lines)


def _replace_marked(text: str, start: str, end: str, inner: str) -> str:
    block = f"{start}\n{inner}\n{end}"
    if start in text and end in text:
        head, rest = text.split(start, 1)
        _, tail = rest.split(end, 1)
        return head + block + tail
    return text


def render_readme_block(index: dict) -> str:
    lines = [README_START, "", "Generated skill index (`chaos-engine/runtime/harness_index.py`):", ""]
    for entry in index["entries"]:
        if entry["kind"] in {"portable", "vendor"} or entry.get("family") == "local-runtime":
            lines.append(f"- [{entry['name']}](../../chaos-engine/{entry['path']}) ({entry['kind']})")
    lines.extend(["", README_END])
    return "\n".join(lines)


def expected_skill_names(index: dict) -> list[str]:
    return sorted(
        entry["name"] for entry in index["entries"]
        if entry["path"].startswith("skills/") and entry["path"].endswith("/SKILL.md")
    )


def _replace_block(text: str, block: str) -> str:
    if README_START in text and README_END in text:
        head, rest = text.split(README_START, 1)
        _, tail = rest.split(README_END, 1)
        return head + block + tail
    return text.rstrip("\n") + "\n\n" + block + "\n"


def _repo_targets(root: Path, index: dict) -> dict[Path, str]:
    targets: dict[Path, str] = {}
    readme = root / ".agents/skills/README.md"
    if readme.is_file():
        targets[readme] = _replace_block(readme.read_text(encoding="utf-8"), render_readme_block(index))
    budget = root / "scripts/ci/agent_guidance_budget.json"
    if budget.is_file():
        payload = json.loads(budget.read_text(encoding="utf-8"))
        payload.setdefault("expected_skill_names", {})["chaos-engine/skills"] = expected_skill_names(index)
        targets[budget] = json.dumps(payload, indent=2) + "\n"
    return targets


def _index_script(tree: Path) -> Path | None:
    """Return this generator in a tree, preferring runtime/ and accepting a flat copy."""
    nested = tree / "runtime" / "harness_index.py"
    flat = tree / "harness_index.py"
    if nested.is_file():
        return nested
    if flat.is_file():
        return flat
    return None


def _source_tree(root: Path) -> Path:
    """Prefer the tree that owns this generator.

    A source checkout keeps this file at runtime/harness_index.py and may also
    symlink .chaos-engine to an installed overlay. Catalogs for that checkout
    are the root copies. An installed copy still resolves chaos-engine/ then
    .chaos-engine/ when this file is not the root script.
    """
    for candidate_root in (root, root / "harness"):
        root_script = candidate_root / "runtime" / "harness_index.py"
        try:
            if root_script.is_file() and root_script.resolve() == Path(__file__).resolve():
                return candidate_root
        except OSError:
            pass
    for candidate in (root / "chaos-engine", root / ".chaos-engine", root):
        if _index_script(candidate) is not None:
            return candidate
    return HERE


def generated(root: Path) -> dict[Path, str]:
    from runtime.repo_layout import manifest_path

    source = _source_tree(root)
    index = build_index(source)
    targets = {manifest_path(source, INDEX_NAME): render_index(index), source / CATALOG: render_catalog(index)}
    # The locator table is on demand. The always-loaded skill only links it.
    targets[source / "skills/chaos-engine/route-table.md"] = (
        "# Route table\n\n"
        "Generated by [harness_index.py](../../runtime/harness_index.py). "
        "The always-loaded skill links this file.\n\n"
        + render_route_table(index)
        + "\n"
        + _USER_OVERLAY_SECTION
    )
    if source.name == "chaos-engine":
        targets.update(_repo_targets(root, index))
    return targets


def foreign_write_block(root: Path) -> str | None:
    """Block a --root whose chaos-engine/harness_index.py is a different file.

    The same file, including a symlink that resolves to this script, may write.
    A tree with no chaos-engine/harness_index.py keeps the previous write path.
    """
    candidate = _index_script(root / "chaos-engine")
    if candidate is None:
        return None
    other = candidate.resolve()
    if other == Path(__file__).resolve():
        return None
    return f"refusing to write this skill tuple into {other}; run that tree's script"


def _skill_listing_chars():
    """Import the shipped counter. An installed copy with no scripts package skips it."""
    repo = str(HERE.parent)
    if repo not in sys.path:
        sys.path.insert(0, repo)
    try:
        from scripts.ci.validate_agent_guidance import skill_listing_chars
    except ImportError:
        return None
    return skill_listing_chars


def listing_overflows(root: Path) -> list[str]:
    """Host listings over max_skill_listing_chars. The counter is not reimplemented."""
    budget_path = root / "scripts/ci/agent_guidance_budget.json"
    if not budget_path.is_file():
        return []
    budget = json.loads(budget_path.read_text(encoding="utf-8"))
    ceiling = budget.get("max_skill_listing_chars")
    hosts = budget.get("host_skill_metadata_globs")
    if not isinstance(ceiling, int) or not isinstance(hosts, dict):
        return []
    count_chars = _skill_listing_chars()
    if count_chars is None:
        return []
    findings: list[str] = []
    for host, patterns in hosts.items():
        if not isinstance(patterns, list):
            continue
        count = count_chars(root, patterns)
        if count > ceiling:
            findings.append(f"listing overflow: host={host} count={count} ceiling={ceiling}")
    return findings


def route_surface_findings(root: Path | None = None) -> list[str]:
    """SKILL route block, sorted level-1 rows, and the security-audit path."""
    root = root or HERE
    findings: list[str] = []
    table = render_route_table(build_index())
    route = root / "skills/chaos-engine/route-table.md"
    if not route.is_file() or table not in route.read_text(encoding="utf-8"):
        findings.append("route table drift: skills/chaos-engine/route-table.md")
    skill = root / "skills/chaos-engine/SKILL.md"
    if skill.is_file() and "route-table.md" not in skill.read_text(encoding="utf-8"):
        findings.append("route table not linked from skills/chaos-engine/SKILL.md")
    level = root / "references/level-1-catalog.md"
    if level.is_file():
        text = level.read_text(encoding="utf-8")
        if "skills/security-audit/SKILL.md" not in text:
            findings.append("level-1 catalog missing security-audit")
        names: list[str] = []
        for line in text.splitlines():
            if not line.startswith("|") or "---" in line or line.startswith("| Name"):
                continue
            cell = line.strip("|").split("|", 1)[0].strip()
            if cell and cell != "Name":
                names.append(cell)
        if names != sorted(names, key=str.casefold):
            findings.append("level-1 catalog rows are not sorted")
        for _title, path, _use in ROUTES:
            base = path.rsplit("/", 1)[-1]
            # The catalog does not name itself.
            if base == "level-1-catalog.md":
                continue
            if base not in text:
                findings.append(f"level-1 catalog missing route {base}")
    catalog = root / CATALOG
    if catalog.is_file() and "security-audit" not in catalog.read_text(encoding="utf-8"):
        findings.append("catalog missing security-audit")
    return findings


def _relative_inside(path: Path, root: Path) -> str | None:
    """POSIX path of ``path`` under ``root``, or None when it is outside that root."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def _index_entry_present(source: Path, relative: str) -> bool:
    """True when the indexed file exists under the harness source or the repo root.

    Addon skills stay at ``<repo>/addons/``. Skills stay under ``harness/skills``.
    """
    if (source / relative).is_file():
        return True
    if source.name != "harness":
        return False
    return (source.parent / relative).is_file()


def check(root: Path) -> list[str]:
    """Return drift findings; empty when every generated artifact matches."""
    findings: list[str] = []
    source = _source_tree(root)
    for path, expected in generated(root).items():
        relative = _relative_inside(path, root)
        if relative is None:
            continue
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        if current != expected:
            findings.append(f"stale generated artifact: {relative}")
    built = build_index(source)
    for entry in built["entries"]:
        if not _index_entry_present(source, entry["path"]):
            findings.append(f"index entry without a file: {entry['path']}")
    indexed_refs = {ref["path"] for ref in built.get("references", [])}
    for ref in built.get("references", []):
        if not _index_entry_present(source, ref["path"]):
            findings.append(f"reference entry without a file: {ref['path']}")
    skills_dir = source / "skills"
    if skills_dir.is_dir():
        for path in sorted(skills_dir.glob("*/references/**/*.md")):
            rel = path.relative_to(source).as_posix()
            if rel not in indexed_refs:
                findings.append(f"unindexed L2 skill reference: {rel}")
    findings.extend(listing_overflows(root))
    if source == root or source == HERE:
        findings.extend(route_surface_findings(source))
    if (root / "harness" / "skills").is_dir():
        findings.extend(verify_skill_entrypoints_and_links(root))
    return findings


_SKILL_MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#\s]+)(?:#[^)\s]+)?(?:\s+\"[^\"]*\")?\)")


def verify_skill_entrypoints_and_links(repo_root: Path) -> list[str]:
    """Enforce across harness/skills/* and addons/*:
    1. Every skill directory has a SKILL.md entry point (zero orphan directories).
    2. Every relative Markdown link in SKILL.md and references/**/*.md resolves inside repo_root.
    3. Every references/**/*.md file is reachable within <= 2 hops from its parent SKILL.md.
    """
    problems: list[str] = []
    root_resolved = repo_root.resolve()
    surfaces = [
        p
        for p in (repo_root / "harness" / "skills", repo_root / "skills", repo_root / "addons")
        if p.is_dir()
    ]
    seen_surfaces: set[Path] = set()
    for surface in surfaces:
        resolved_surface = surface.resolve()
        if resolved_surface in seen_surfaces:
            continue
        seen_surfaces.add(resolved_surface)
        if surface == repo_root / "skills" and (repo_root / "harness" / "skills").is_dir():
            continue
        for skill_dir in sorted(p for p in surface.iterdir() if p.is_dir() and not p.name.startswith(".")):
            skill_md = skill_dir / "SKILL.md"
            rel_dir = skill_dir.relative_to(repo_root).as_posix()
            if not skill_md.is_file():
                problems.append(f"orphan-skill-dir (missing SKILL.md): {rel_dir}")
                continue
            refs_root, nested_root = skill_dir / "references", skill_dir / "skills"
            if nested_root.is_dir():
                for nd in sorted(p for p in nested_root.iterdir() if p.is_dir() and not p.name.startswith(".")):
                    if not (nd / "SKILL.md").is_file():
                        problems.append(f"orphan-nested-skill-dir (missing SKILL.md): {nd.relative_to(repo_root).as_posix()}")
            all_refs = [*(sorted(refs_root.rglob("*.md")) if refs_root.is_dir() else []),
                        *(sorted(nested_root.rglob("*.md")) if nested_root.is_dir() else [])]
            md_files = [skill_md, *all_refs]

            reachable: set[Path] = {skill_md.resolve()}
            frontier: list[Path] = [skill_md.resolve()]
            edges: dict[Path, list[Path]] = {}

            for md in md_files:
                text = md.read_text(encoding="utf-8", errors="replace")
                scrubbed = re.sub(r"```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`]*`", "", text)
                targets: list[Path] = []
                for raw_target in _SKILL_MD_LINK_RE.findall(scrubbed):
                    if raw_target.startswith(("mailto:", "#")) or "://" in raw_target:
                        continue
                    resolved = (md.parent / raw_target).resolve()
                    if not resolved.exists() or not resolved.is_relative_to(root_resolved):
                        problems.append(
                            f"broken-skill-link: {md.relative_to(repo_root).as_posix()} -> {raw_target}"
                        )
                    else:
                        targets.append(resolved)
                edges[md.resolve()] = targets

            for _hop in range(2):
                next_frontier: list[Path] = []
                for node in frontier:
                    for nxt in edges.get(node, ()):
                        if nxt not in reachable:
                            reachable.add(nxt)
                            next_frontier.append(nxt)
                frontier = next_frontier

            for ref in all_refs:
                if ref.resolve() not in reachable:
                    problems.append(
                        f"unlinked-skill-reference: {ref.relative_to(repo_root).as_posix()} "
                        f"(not reachable within <=2 hops from {rel_dir}/SKILL.md)"
                    )
    return problems


def write(root: Path) -> list[str]:
    if foreign_write_block(root) is not None:
        return []
    written: list[str] = []
    for path, expected in generated(root).items():
        relative = _relative_inside(path, root)
        if relative is None:
            continue
        if not path.is_file() or path.read_text(encoding="utf-8") != expected:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(expected, encoding="utf-8")
            written.append(relative)
    return written


def load_index(tree: Path | None = None) -> dict:
    """Read the generated index beside this file; fall back to the built one."""
    from runtime.repo_layout import manifest_path

    path = manifest_path(tree or HERE, INDEX_NAME)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return build_index()


def render_tool_help_text(names: str) -> str:
    """Return the usage/help text for tool.py. One usage per host."""
    return (
        "usage: tool.py <tool|retrieve> [args...]\n"
        "       tool.py --help\n"
        "\n"
        f"tools: {names}\n"
        "\n"
        "entry (bots without hooks: print core card, companions, retrieve step):\n"
        "  tool.py entry [--full] [stop phrase]  (one line while unchanged; --full reprints)\n"
        "\n"
        "env-memory (surface MEMORY.md entries matching current OS, shell, and tools; #205):\n"
        "  tool.py env-memory [--tools a,b] [--memory-dir DIR]  (exit 0; empty when no match)\n"
        "\n"
        "ethics-check (no assessment submit and no live answer-feed without this receipt):\n"
        "  tool.py ethics-check [receipt.json]  (exit 0 allow or alternative; exit 2 person-only submit, decline, or live_feed)\n"
        "\n"
        "issues (upstream ChaosEngine harness bug-report URL and safe gh command):\n"
        "  tool.py issues\n"
        "\n"
        "maintain (after each delivery: fast-forward, reinstall, doctor, refresh, reload):\n"
        "  tool.py maintain\n"
        "\n"
        "upgrade (installed overlay in place via bootstrap.py):\n"
        "  tool.py upgrade [--branch BRANCH] [--repository OWNER/REPO] [--yes] [--allow-dirty]\n"
        "\n"
        "siblings (nightly trackers that share a signature, before triage):\n"
        "  tool.py siblings nightly-failure:<workflow>\n"
        "\n"
        "retrieve (MemPalace or Graphify checks justify later file reads):\n"
        "  tool.py retrieve [--store {memory,mempalace,graphify}] [--mode impact] [--project PATH] [--dry-run] QUERY\n"
        "  tool.py mempalace search QUERY\n"
        "  tool.py graphify query QUERY\n"
        "  tool.py stores refresh [--if-stale]\n"
        "  tool.py stores install-schedule\n"
        "  tool.py stores status\n"
        "\n"
        "job (long work that outlives the session; one worker per job; references/durable-jobs.md):\n"
        "  tool.py job start NAME [--heartbeat S] [--stale S] [--idle-timeout S] [--watch-log P]... [--part-dir D]... -- CMD...\n"
        "  tool.py job status NAME [--json]  (exit 0 live/done, 3 stale/stalled, 4 failed, 5 stopped, 6 absent)\n"
        "  tool.py job wait NAME [--timeout S] [--tail N]  (block until not live; 7 = still live)\n"
        "  tool.py job resume NAME  (watchdog: no-op while live or done)\n"
        "  tool.py job stop NAME\n"
        "  tool.py job checkpoint NAME STEP [--check]\n"
        "\n"
        "checkpoint/resume (agent work across session caps; references/durable-jobs.md):\n"
        "  tool.py checkpoint TASK STEP [--branch B] [--pr N] [--next TEXT] [--start]  (exit 3 = past 35 min, stop)\n"
        "  tool.py checkpoint TASK STEP --start --workdir PATH [--prereq swap|disk:GiB|mem:GiB]  (exit 5 = volatile root)\n"
        "  tool.py checkpoint TASK --verify  (exit 7 = pushed HEAD has no checkpoint)\n"
        "  tool.py checkpoint TASK --budget [35]  (exit 3 = wrap up now)\n"
        "  tool.py resume [TASK]  (brief from the handoff receipt: SHA, open step, verification; exit 6 = no ledger)\n"
        "\n"
        "plan (visual steps, no network; references/visual-plans.md):\n"
        "  tool.py plan new TASK (--from plan.json | --from-md checklist.md) [--goal TEXT]\n"
        "  tool.py plan show TASK [--format term|md|mermaid|html|json] [--out PATH] [--pr-section]\n"
        "  tool.py plan step TASK STEP --status STATUS [--evidence KIND:REF]... [--note TEXT]\n"
        "  tool.py plan edit TASK (--add TITLE [--after ID] | --remove ID | --move ID --after ID | --retitle ID TEXT)\n"
        "  tool.py plan approve TASK [--comment STEP:TEXT]... [--code CODE] [--ref TEXT] | --request-code\n"
        "  tool.py plan stop TASK\n"
        "  tool.py plan gate TASK  (exit 0 approved, 4 awaiting, 5 stopped, 6 no plan)\n"
        "  tool.py plan watch TASK [--no-alt-screen]\n"
        "  tool.py plan open [--restart] [--no-alt-screen]\n"
        "  tool.py plan walkthrough TASK [--out PATH]\n"
        "\n"
        "architect (two-strike Architect escalation replan receipt):\n"
        "  tool.py architect replan --rca \"...\" [--plan TASK] [--session ID] [--project PATH] [--retrieved SPEC ...]\n"
        "\n"
        "reflection (checkpoint receipts, research preflight, and ledger status; #836):\n"
        "  tool.py reflection receipt --session-id ID --assumption \"...\" --alternative \"...\" --change \"...\" --proof \"...\" --outcome \"...\"\n"
        "  tool.py reflection status|research-preflight --session-id ID\n"
        "\n"
        "pre-done (report parity, and the mechanical done gate):\n"
        "  tool.py pre-done REPORT.md [--json]  (exit 1 = findings, 2 = usage)\n"
        "  tool.py pre-done --gate OBS.json  (exit 1 = a mechanical rule was skipped, 2 = usage)\n"
        "\n"
        "learning-session (safe non-filing terminal close receipt unless consented; #831):\n"
        "  tool.py learning-session finalize --session-id ID [--no-create] [--disposition D] [--silent]\n"
        "  tool.py learning-session consent allow|deny|status\n"
        "\n"
        "supply-chain (outside-skill pin and provenance; #8060):\n"
        "  tool.py supply-chain pin PATH HASH  (exit 1 = bytes do not match the pin)\n"
        "  tool.py supply-chain provenance --name NAME --origin ORIGIN --trust TRUST  (exit 1 = provenance required)\n"
        "\n"
        "ce-version (read and check the harness VERSION file):\n"
        "  tool.py ce-version check  (exit 1 = missing, invalid, or future-dated)\n"
        "  tool.py ce-version read|broadcast [--path VERSION]\n"
        "\n"
        "output store (manual search of saved tool output; it does not replace host output):\n"
        "  tool.py output-search QUERY [--project PATH]\n"
        "  tool.py output-resume ID [--project PATH]\n"
        "  tool.py output-stats [--project PATH]\n"
        "  tool.py output-purge [--project PATH]\n"
        "\n"
        "local-runtime (verify smoke test and budget analysis for local OpenAI-compat runtimes):\n"
        "  tool.py local-runtime verify [--base-url URL] [--model NAME] [--receipt PATH]\n"
        "  tool.py local-runtime budget [--context N] [--headroom PCT] [--hardware-json PATH]\n"
        "\n"
        "intake / kb (requirements intake and code-backed domain KB):\n"
        "  tool.py intake REF [--seed-plan] [--plan-task NAME]\n"
        "  tool.py kb build-kb [--dry-run] | impact QUERY | lint\n"
        "\n"
        "guide-video (ce-web-flow/v1 flow recording, captions, and guide markdown; #694):\n"
        "  tool.py guide-video FLOW.yaml [--out-dir DIR] [--script-only] [--script FILE] [--tts MODE] [--paid-tts]\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=HERE.parent)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.write:
        blocked = foreign_write_block(root)
        if blocked is not None:
            print(blocked, file=sys.stderr)
            return 1
        for item in write(root):
            print(f"wrote {item}")
        return 0
    findings = check(root)
    for item in findings:
        print(item, file=sys.stderr)
    return 1 if findings else 0


def local_runtime_dispatch(arguments: list[str]) -> int:
    _repo = Path(__file__).resolve().parents[1]
    try:
        from repo_layout import skills_root as _skills_root
    except ImportError:
        from runtime.repo_layout import skills_root as _skills_root
    scripts_root = _skills_root(_repo) / "local-runtimes" / "scripts" / "local-openai-compat"
    subcmd = arguments[0] if arguments else ""
    usage = "usage: tool.py local-runtime verify [--base-url URL] [--model NAME]\n" \
            "       tool.py local-runtime budget [--context N] [--headroom PCT]\n"
    if subcmd in {"", "--help", "-h"}:
        print(usage, end="")
        return 0 if subcmd in {"--help", "-h"} else 2
    if subcmd == "verify":
        verify_path = scripts_root / "verify.py"
        if not verify_path.is_file():
            print("verify.py missing from local-openai-compat scripts", file=sys.stderr)
            return 1
        module = runpy.run_path(str(verify_path), run_name="_chaos_engine_local_runtime_verify")
        return int(module["main"](arguments[1:]))
    if subcmd == "budget":
        budget_path = scripts_root / "budget.py"
        if not budget_path.is_file():
            print("budget.py missing from local-openai-compat scripts", file=sys.stderr)
            return 1
        module = runpy.run_path(str(budget_path), run_name="_chaos_engine_local_runtime_budget")
        return int(module["main"](arguments[1:]))
    print(f"unknown local-runtime subcommand: {subcmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
