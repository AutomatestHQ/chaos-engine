#!/usr/bin/env python3
"""10-host skill invocation-visibility compiler, verify-<app> scaffolder & AST deslop gate (#1257).

Layer 1 pure-stdlib module. Clean-room implementation inspired by cursor/plugins/pstack (MIT).
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import re
import tokenize
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

SUPPORTED_HOSTS: tuple[str, ...] = (
    "claude",
    "codex",
    "copilot",
    "gemini",
    "grok",
    "opencode",
    "cursor",
    "antigravity",
    "grok-bot",
    "openbot",
)

_NATIVE_FM_HOSTS = frozenset({"claude", "copilot", "cursor"})
_TRUTHY = frozenset({"true", "yes", "on"})
_FALSY = frozenset({"false", "no", "off"})
_QUOTED_BOOL_RE = re.compile(r"""^(['"])(?:true|false|yes|no|on|off)\1$""", re.I)
_SCHEDULE_KEYS = ("schedule", "cron", "scheduled", "scheduled-prompt")
_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9-]+")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DESLOP_EXEMPT_RE = re.compile(
    r"(?i)(?:spdx-license-identifier|copyright|license|because|workaround|invariant|race|"
    r"cve-\d{4}-\d+|rfc\s*\d+|#\d+|noqa|type:\s*ignore|pragma:|nosec|pyright:|pylint:)"
)
_MUTATING_CALLS = frozenset(
    {"unlink", "rmtree", "write_text", "write_bytes", "mkdir", "rename", "replace", "remove", "rmdir"}
)
_BLANKET_KILL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pkill", re.compile(r"\bpkill\b")),
    ("killall", re.compile(r"\bkillall\b")),
    ("taskkill-im", re.compile(r"(?i)\btaskkill\b[^\n]*/im\b")),
    ("stop-process-name", re.compile(r"(?i)\bStop-Process\b[^\n]*-Name\b")),
)
_IGNORE_DIGEST_DIRS = frozenset({".git", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"})

# 24 clean-room pstack principles: 20 already-have, 3 improve-existing, 1 new.
PSTACK_PRINCIPLE_CROSSWALK: tuple[dict[str, str], ...] = (
    {"id": "P01", "principle": "explicit-user-only-skill-trigger", "disposition": "improve-existing", "surface": "skill_sync.py + skill_invocation_policy.py"},
    {"id": "P02", "principle": "codex-allow-implicit-invocation-policy", "disposition": "improve-existing", "surface": "skill_sync.py"},
    {"id": "P03", "principle": "repo-interviewed-verify-app-scaffolder", "disposition": "new", "surface": "skill_invocation_policy.py"},
    {"id": "P04", "principle": "ast-code-deslop-gate", "disposition": "improve-existing", "surface": "skill_invocation_policy.py"},
    {"id": "P05", "principle": "blast-radius-diff-scoping", "disposition": "already-have", "surface": "harness/runtime/scope_freeze.py"},
    {"id": "P06", "principle": "pre-edit-scope-freeze", "disposition": "already-have", "surface": "harness/runtime/scope_freeze.py"},
    {"id": "P07", "principle": "dry-run-honesty-contract", "disposition": "already-have", "surface": "harness/runtime/state_prune.py"},
    {"id": "P08", "principle": "pid-scoped-process-teardown", "disposition": "already-have", "surface": "harness/runtime/liveness.py"},
    {"id": "P09", "principle": "content-digest-cache-invalidation", "disposition": "already-have", "surface": "harness/runtime/repomap.py"},
    {"id": "P10", "principle": "subagent-bootstrap-inheritance", "disposition": "already-have", "surface": "harness/hooks/delegation_gate_parts/03.py"},
    {"id": "P11", "principle": "zero-l1-token-budget-growth", "disposition": "already-have", "surface": "scripts/ci/check_always_loaded_budget.py"},
    {"id": "P12", "principle": "fail-closed-delete-guard", "disposition": "already-have", "surface": "harness/runtime/delete_guard.py"},
    {"id": "P13", "principle": "structured-review-packet", "disposition": "already-have", "surface": "harness/runtime/review_packet.py"},
    {"id": "P14", "principle": "two-strike-architect-replan", "disposition": "already-have", "surface": "harness/runtime/architect_escalation.py"},
    {"id": "P15", "principle": "independent-adversarial-review", "disposition": "already-have", "surface": "harness/runtime/pre_done_review.py"},
    {"id": "P16", "principle": "single-line-yaml-frontmatter-lint", "disposition": "already-have", "surface": "harness/runtime/skill_lint.py"},
    {"id": "P17", "principle": "cross-host-skill-export-sanitization", "disposition": "already-have", "surface": "harness/runtime/skill_sync.py"},
    {"id": "P18", "principle": "worktree-lease-symbol-isolation", "disposition": "already-have", "surface": "harness/runtime/worktree_lease.py"},
    {"id": "P19", "principle": "privacy-firewall-before-export", "disposition": "already-have", "surface": "harness/runtime/skill_sync.py"},
    {"id": "P20", "principle": "hermetic-tmp-test-isolation", "disposition": "already-have", "surface": "tests/scripts/test_chaos_engine_hook.py"},
    {"id": "P21", "principle": "deterministic-generator-drift-gate", "disposition": "already-have", "surface": "scripts/ci/check_generator_drift.py"},
    {"id": "P22", "principle": "supply-chain-triple-spdx-gate", "disposition": "already-have", "surface": "scripts/supply_chain_guard.py"},
    {"id": "P23", "principle": "bounded-command-execution", "disposition": "already-have", "surface": "harness/runtime/bounded_exec.py"},
    {"id": "P24", "principle": "sticky-plan-checklist-tracking", "disposition": "already-have", "surface": "harness/runtime/plan_sticky.py"},
)


def _parse_bool_flag(raw: Any, key: str, errors: list[str], *, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip()
    if _QUOTED_BOOL_RE.fullmatch(text):
        errors.append(f"frontmatter '{key}' uses quoted boolean {text}; emit unquoted true/false")
        return text[1:-1].casefold() in _TRUTHY
    low = text.casefold()
    if low in _TRUTHY:
        return True
    if low in _FALSY:
        return False
    errors.append(f"frontmatter '{key}' must be boolean true/false, got {raw!r}")
    return default


def validate_invocation_frontmatter(frontmatter: Mapping[str, Any], *, slug: str = "") -> dict[str, Any]:
    """Validate disable-model-invocation / user-invocable 2x2 matrix and host conflicts."""
    errors: list[str] = []
    warnings: list[str] = []
    dmi = _parse_bool_flag(frontmatter.get("disable-model-invocation"), "disable-model-invocation", errors, default=False)
    ui = _parse_bool_flag(frontmatter.get("user-invocable"), "user-invocable", errors, default=True)
    if dmi and not ui:
        errors.append(f"dead skill '{slug or 'unknown'}': disable-model-invocation=true with user-invocable=false")
    if dmi and any(str(frontmatter.get(k) or "").strip() for k in _SCHEDULE_KEYS):
        warnings.append(
            f"skill '{slug or 'unknown'}': disable-model-invocation=true conflicts with Claude Code v2.1.196+ scheduled prompts"
        )
    return {
        "ok": not errors,
        "slug": slug,
        "disable_model_invocation": dmi,
        "user_invocable": ui,
        "errors": errors,
        "warnings": warnings,
    }


def compile_host_invocation_matrix(frontmatter: Mapping[str, Any], *, slug: str = "") -> dict[str, dict[str, Any]]:
    """Compile 2x2 invocation visibility across all 10 ChaosEngine supported hosts."""
    v = validate_invocation_frontmatter(frontmatter, slug=slug)
    dmi, ui = bool(v["disable_model_invocation"]), bool(v["user_invocable"])
    matrix: dict[str, dict[str, Any]] = {}
    for host in SUPPORTED_HOSTS:
        if host in _NATIVE_FM_HOSTS:
            transport = "frontmatter"
            emitted: dict[str, Any] = {"disable-model-invocation": dmi}
            if host in {"claude", "copilot"}:
                emitted["user-invocable"] = ui
        elif host == "codex":
            transport = "openai_yaml"
            emitted = {"policy": {"allow_implicit_invocation": not dmi}}
        else:
            transport = "l1_filter"
            emitted = {"l1_discovery_included": not dmi}
        entry: dict[str, Any] = {
            "host": host,
            "slug": slug,
            "disable_model_invocation": dmi,
            "user_invocable": ui,
            "model_auto_trigger": not dmi,
            "user_slash_invocable": ui,
            "l1_discovery_included": not dmi,
            "subagent_bootstrap_allowed": True,
            "transport": transport,
            "emitted": emitted,
        }
        if host == "opencode":
            entry["note"] = "opencode #11972: enforce via L1 discovery filter"
        matrix[host] = entry
    return matrix


def filter_l1_discovery_skills(skills: Iterable[Mapping[str, Any]], *, host: str = "claude") -> list[dict[str, Any]]:
    """Exclude disable-model-invocation skills from L1 auto-discovery lists."""
    kept: list[dict[str, Any]] = []
    for item in skills:
        raw = item.get("disable-model-invocation", item.get("disable_model_invocation", False))
        errs: list[str] = []
        if not _parse_bool_flag(raw, "disable-model-invocation", errs, default=False):
            kept.append(dict(item))
    return kept


def render_codex_openai_policy(slug: str, description: str, *, disable_model_invocation: bool = False) -> str:
    """Render Codex agents/openai.yaml policy with unquoted YAML boolean."""
    display = " ".join(p.capitalize() for p in slug.split("-") if p) or "ChaosEngine Skill"
    short_desc = " ".join((description or f"Run {slug}").split())[:120]
    allow = "false" if disable_model_invocation else "true"
    return (
        "interface:\n"
        f"  display_name: {json.dumps(display)}\n"
        f"  short_description: {json.dumps(short_desc)}\n"
        "policy:\n"
        f"  allow_implicit_invocation: {allow}\n"
    )


def interview_workspace(root: Path) -> dict[str, Any]:
    """Statically interview a repo to infer stack, build/test commands, and app slug."""
    base = Path(root).resolve()
    stack: list[str] = []
    test_cmds: list[str] = []
    build_cmds: list[str] = []
    signals: list[str] = []
    if (base / "pyproject.toml").is_file() or (base / "setup.py").is_file():
        stack.append("python")
        signals.append("pyproject.toml" if (base / "pyproject.toml").is_file() else "setup.py")
        test_cmds.append("python3 -m unittest discover -s tests")
    if (base / "package.json").is_file():
        stack.append("node")
        signals.append("package.json")
        try:
            pkg = json.loads((base / "package.json").read_text(encoding="utf-8", errors="replace"))
        except ValueError:
            pkg = {}
        scripts = pkg.get("scripts") if isinstance(pkg, dict) and isinstance(pkg.get("scripts"), dict) else {}
        if "test" in scripts:
            test_cmds.append("npm test")
        if "build" in scripts:
            build_cmds.append("npm run build")
    if (base / "pom.xml").is_file():
        stack.append("java-maven")
        signals.append("pom.xml")
        test_cmds.append("mvn -q test")
    if (base / "Cargo.toml").is_file():
        stack.append("rust")
        signals.append("Cargo.toml")
        test_cmds.append("cargo test")
    if (base / "go.mod").is_file():
        stack.append("go")
        signals.append("go.mod")
        test_cmds.append("go test ./...")
    slug = _SLUG_CLEAN_RE.sub("-", base.name.casefold()).strip("-") or "app"
    return {
        "app_name": slug,
        "root": str(base),
        "stack": stack,
        "signals": signals,
        "test_commands": test_cmds,
        "build_commands": build_cmds,
    }


def _load_source(source: str | Path) -> str:
    if isinstance(source, Path):
        return source.read_text(encoding="utf-8", errors="replace")
    return str(source)


def _node_mentions_dry_run(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Name) and n.id == "dry_run" for n in ast.walk(node))


def _dry_run_polarity(test: ast.AST) -> int:
    if isinstance(test, ast.Name) and test.id == "dry_run":
        return 1
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return -_dry_run_polarity(test.operand)
    if isinstance(test, ast.Call) and isinstance(test.func, ast.Name) and test.func.id == "bool" and len(test.args) == 1:
        return _dry_run_polarity(test.args[0])
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        left_p = _dry_run_polarity(test.left)
        right = test.comparators[0]
        if left_p and isinstance(right, ast.Constant) and isinstance(right.value, bool):
            op = test.ops[0]
            if isinstance(op, (ast.Is, ast.Eq)):
                return left_p if right.value else -left_p
            if isinstance(op, (ast.IsNot, ast.NotEq)):
                return -left_p if right.value else left_p
    return 0


def _block_unconditionally_exits(stmts: list[ast.stmt]) -> bool:
    return any(isinstance(s, (ast.Return, ast.Raise)) for s in stmts)


def _scan_mutations_in_stmts(fn_name: str, stmts: list[ast.stmt], findings: list[dict[str, Any]]) -> None:
    for stmt in stmts:
        for call in ast.walk(stmt):
            if not isinstance(call, ast.Call):
                continue
            cname = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
            if cname in _MUTATING_CALLS:
                findings.append({"kind": "unguarded-dry-run-mutation", "line": call.lineno, "detail": f"{fn_name}: unguarded {cname}()"})


def audit_dry_run_honesty(source: str | Path) -> dict[str, Any]:
    """Flag functions accepting dry_run that execute mutating calls outside a dry_run guard."""
    text = _load_source(source)
    findings: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return {"ok": False, "findings": [{"kind": "syntax-error", "line": exc.lineno or 1, "detail": str(exc)}]}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        arg_names = {a.arg for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs)}
        if "dry_run" not in arg_names:
            continue
        early_return = False
        for stmt in fn.body:
            if early_return:
                continue
            if isinstance(stmt, ast.If) and _node_mentions_dry_run(stmt.test):
                pol = _dry_run_polarity(stmt.test)
                if pol > 0:
                    _scan_mutations_in_stmts(fn.name, stmt.body, findings)
                    if _block_unconditionally_exits(stmt.body):
                        early_return = True
                    continue
                if pol < 0:
                    _scan_mutations_in_stmts(fn.name, stmt.orelse, findings)
                    if _block_unconditionally_exits(stmt.orelse):
                        early_return = True
                    continue
                if isinstance(stmt.test, ast.BoolOp) and isinstance(stmt.test.op, ast.And):
                    pols = [_dry_run_polarity(v) for v in stmt.test.values]
                    if -1 in pols:
                        _scan_mutations_in_stmts(fn.name, stmt.orelse, findings)
                        continue
                    if 1 in pols:
                        _scan_mutations_in_stmts(fn.name, stmt.body, findings)
                        continue
            _scan_mutations_in_stmts(fn.name, [stmt], findings)
    return {"ok": not findings, "findings": findings}


_NEGATED_PROSE_RE = re.compile(r"(?i)\b(?:never|do\s+not|don'?t|avoid)\s+(?:run|use|call|invoke)\b")
_CLAUSE_SEP_RE = re.compile(r"(?:&&|\|\||[;|])")


def audit_pid_scoped_teardown(source: str | Path) -> dict[str, Any]:
    """Ban blanket pkill/killall/taskkill-by-image; require PID-scoped teardown."""
    text = _load_source(source)
    findings: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        for kind, rx in _BLANKET_KILL_PATTERNS:
            for m in rx.finditer(line):
                prefix = _CLAUSE_SEP_RE.split(line[: m.start()])[-1]
                if _NEGATED_PROSE_RE.search(prefix):
                    continue
                findings.append({"kind": f"blanket-kill:{kind}", "line": lineno, "detail": stripped[:120]})
                break
    return {"ok": not findings, "findings": findings}


def scaffold_verify_skill(root: Path, *, app_name: str | None = None, write: bool = False) -> dict[str, Any]:
    """Generate .chaos-engine-user/skills/verify-<app>/SKILL.md (0 L1 tokens, honest dry-run)."""
    base = Path(root).resolve()
    info = interview_workspace(base)
    clean_app = _SLUG_CLEAN_RE.sub("-", (app_name or info["app_name"]).casefold()).strip("-") or "app"
    slug = f"verify-{clean_app}"[:64].rstrip("-")
    user_dir = base / ".chaos-engine-user"
    skills_dir = user_dir / "skills"
    slug_dir = skills_dir / slug
    target = slug_dir / "SKILL.md"
    for seg in (user_dir, skills_dir, slug_dir, target):
        if seg.is_symlink():
            raise ValueError(f"refusing symlink path: {seg}")
    cmds = info["test_commands"] or ["echo 'configure verification command'"]
    cmd_block = "\n".join(f"- `{c}`" for c in cmds)
    content = (
        "---\n"
        f"name: {slug}\n"
        f'description: "Explicitly verify {clean_app} builds and tests on demand. Use when asked to verify {clean_app}; Do NOT use for implicit auto-loading."\n'
        "disable-model-invocation: true\n"
        "user-invocable: true\n"
        "---\n\n"
        f"# Verify {clean_app}\n\n"
        f"Stack: {', '.join(info['stack']) or 'generic'}.\n\n"
        "## Checks\n\n"
        f"{cmd_block}\n\n"
        "## Teardown\n\n"
        "Record child PIDs and terminate only tracked PIDs (`kill <pid>` / `proc.terminate()`); never run `pkill` or `killall`.\n"
    )
    written = False
    if write:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.parent.resolve().is_relative_to(base) or target.is_symlink():
            raise ValueError(f"refusing symlink or escaped target: {target}")
        target.write_text(content, encoding="utf-8")
        written = True
    return {"slug": slug, "path": str(target), "written": written, "content": content, "interview": info}


def directory_content_digest(root: Path, *, ignore_names: frozenset[str] = _IGNORE_DIGEST_DIRS) -> str:
    """Compute deterministic SHA-256 over sorted non-symlink relative paths and file bytes."""
    base = Path(root).resolve()
    h = hashlib.sha256()
    if not base.is_dir():
        return h.hexdigest()
    files: list[Path] = []
    for p in base.rglob("*"):
        if any(part in ignore_names for part in p.relative_to(base).parts):
            continue
        if p.is_symlink() or not p.is_file():
            continue
        files.append(p)
    for fpath in sorted(files, key=lambda x: x.relative_to(base).as_posix()):
        rel = fpath.relative_to(base).as_posix()
        h.update(rel.encode("utf-8") + b"\0")
        h.update(fpath.read_bytes() + b"\0")
    return h.hexdigest()


def check_cache_digest_drift(source_dir: Path, cached_digest: str) -> dict[str, Any]:
    """Detect whether directory content has drifted from a cached SHA-256 digest."""
    current = directory_content_digest(source_dir)
    return {
        "drifted": current != str(cached_digest or ""),
        "current_digest": current,
        "cached_digest": str(cached_digest or ""),
    }


def scan_code_deslop(source: str | Path) -> dict[str, Any]:
    """AST + token deslop gate: narrating comments (>=0.6 overlap), tautological except:raise, _old_* shims."""
    text = _load_source(source)
    lines = text.splitlines()
    findings: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return {"ok": False, "findings": [{"kind": "syntax-error", "line": exc.lineno or 1, "detail": str(exc)}]}
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            for idx, handler in enumerate(node.handlers):
                if idx < len(node.handlers) - 1:
                    continue
                if len(handler.body) == 1 and isinstance(handler.body[0], ast.Raise) and handler.body[0].exc is None:
                    findings.append({"kind": "tautological-reraise", "line": handler.lineno, "detail": "except block only re-raises"})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("_old_"):
            findings.append({"kind": "legacy-shim", "line": node.lineno, "detail": f"legacy shim function {node.name}"})
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except tokenize.TokenError:
        tokens = []
    for tok in tokens:
        if tok.type != tokenize.COMMENT:
            continue
        lineno = tok.start[0]
        body = tok.string.lstrip("#").strip()
        if not body or _DESLOP_EXEMPT_RE.search(body):
            continue
        if re.search(r"(?i)\blegacy[-_\s]?compat\b|\bcompat[-_\s]?shim\b", body):
            findings.append({"kind": "legacy-shim", "line": lineno, "detail": body[:100]})
            continue
        next_code = ""
        for idx in range(lineno, min(len(lines), lineno + 3)):
            cand = lines[idx].strip()
            if cand and not cand.startswith("#"):
                next_code = cand
                break
        if not next_code:
            continue
        c_toks = {t.casefold() for t in re.findall(r"[A-Za-z0-9]{3,}", body.replace("_", " "))}
        n_toks = {t.casefold() for t in re.findall(r"[A-Za-z0-9]{3,}", next_code.replace("_", " "))}
        if len(c_toks) >= 2 and n_toks:
            overlap = len(c_toks & n_toks) / len(c_toks)
            if overlap >= 0.6:
                findings.append({"kind": "narrating-comment", "line": lineno, "detail": f"overlap={overlap:.2f}: {body[:80]}"})
    return {"ok": not findings, "findings": findings}
