#!/usr/bin/env python3
"""Resolve a READY local runtime and emit ephemeral OpenCode dispatch material.

Stdlib only. Never installs OpenCode, never starts servers, never invokes FreeToken
launch/serve helpers, and never falls back to OmniRoute unless the caller passes
``--allow-cloud``.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess  # nosec B404 - local probe only, never executes untrusted input
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

SCRIPT_DIR = Path(__file__).resolve().parent
SKILLS_ROOT = SCRIPT_DIR.parents[1]


# Issue #597: delegates pick up this repo unless a brief/--project names another.
DEFAULT_DELEGATE_REPO = "AutomatestHQ/chaos-engine"


def _origin_slug(root: Path) -> str:
    """Return owner/repo for root's origin remote, or empty."""
    git = shutil.which("git")
    if not git:
        return ""
    try:
        completed = subprocess.run(  # nosec B603
            [git, "-C", str(root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if completed.returncode != 0:
        return ""
    match = re.search(
        r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$",
        completed.stdout.strip(),
    )
    return match.group(1) if match else ""


def default_delegate_project(explicit: Path | str | None = None, *, cwd: Path | None = None) -> Path:
    """Resolve the delegate project root.

    An explicit path wins. Otherwise prefer a cwd (or ancestor) whose origin is
    ``DEFAULT_DELEGATE_REPO``. Fall back to cwd.
    """
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    start = (cwd or Path.cwd()).expanduser().resolve()
    cursor = start
    for _ in range(8):
        if _origin_slug(cursor).casefold() == DEFAULT_DELEGATE_REPO.casefold():
            return cursor
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    return start



def _harness_module(name: str) -> Path:
    """Prefer ``runtime/<name>`` beside the skills tree; fall back to a flat file."""
    root = SKILLS_ROOT.parent
    nested = root / "runtime" / name
    if nested.is_file():
        return nested
    return root / name


CE_BRIEF_PATH = _harness_module("ce_brief.py")


def load_ce_brief():
    """Import chaos-engine/ce_brief.py by path (stdlib only)."""
    return _load_module("ce_brief", CE_BRIEF_PATH)


def attach_ce_brief(out: dict[str, object], project: Path | None = None) -> dict[str, object]:
    """Attach locator-only CE brief payload under ce_brief (#6068)."""
    brief = load_ce_brief().build_brief(project=project)
    out["ce_brief"] = brief
    return out


SESSION_TOKEN_USAGE_PATH = _harness_module("session_token_usage.py")


def load_session_token_usage():
    """Import chaos-engine/session_token_usage.py by path."""
    return _load_module("session_token_usage", SESSION_TOKEN_USAGE_PATH)


def runtime_class_for(runtime: str) -> str:
    """Map dispatch runtime id to session_token_usage coarse class (#6069).

    Never returns a model or vendor product id — only ledger enums.
    """
    if runtime == "freetoken":
        return "freetoken"
    if runtime == "colibri":
        return "colibri"
    if runtime in OPENAI_COMPAT_BASES:
        return "openai-compat"
    return "unknown"


def record_local_usage_from_chat(
    *,
    session_id: str,
    runtime: str,
    usage: dict[str, object],
    project: Path | None = None,
) -> dict[str, object] | None:
    """Record local runtime token usage when known. Omits model/provider fields entirely."""
    if not session_id:
        return None
    prompt = usage.get("prompt_tokens", usage.get("promptTokens", 0))
    completion = usage.get("completion_tokens", usage.get("completionTokens", 0))
    try:
        prompt_i = int(prompt)  # type: ignore[arg-type]
        completion_i = int(completion)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if prompt_i <= 0 and completion_i <= 0:
        return None
    stu = load_session_token_usage()
    return stu.record(
        session_id,
        channel="local",
        prompt_tokens=prompt_i,
        completion_tokens=completion_i,
        runtime_class=runtime_class_for(runtime),
        project=project,
    )



# Prefer FreeToken, then OpenAI-compat peers. Order is intentional.
RUNTIME_RANK = ("freetoken", "ollama", "lmstudio", "llamacpp", "colibri")

FREETOKEN_OPENAI_BASE = "http://127.0.0.1:1919/v1"
FREETOKEN_MODELS_URL = "http://127.0.0.1:1919/v1/models"

COLIBRI_OPENAI_BASE = "http://127.0.0.1:8000/v1"
COLIBRI_MODELS_URL = "http://127.0.0.1:8000/v1/models"

OPENAI_COMPAT_BASES = {
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "llamacpp": "http://127.0.0.1:8080/v1",
}


DURABLE_OPENCODE_MARKERS = (".config/opencode", ".opencode")


def is_durable_opencode_dir(directory: Path) -> bool:
    """True when a write would land in a durable OpenCode config location."""
    resolved = directory.expanduser().resolve()
    parts = {part.lower() for part in resolved.parts}
    if "opencode" in parts and (".config" in parts or "xdg" in str(resolved).lower()):
        return True
    rendered = str(resolved).replace("\\", "/").lower()
    return any(marker in rendered for marker in DURABLE_OPENCODE_MARKERS)



# ---------------------------------------------------------------------------
# Issue 517 / 524 – pre-dispatch brief check for small-context writers
# ---------------------------------------------------------------------------

FROZEN_FIXTURES = {"questions.json"}

FILE_CAP = 1400
LINE_CEILING = 1700


def _parse_brief_scope(brief_text: str) -> dict[str, object] | None:
    """Return {\"symbols\": [...], \"lines\": [(start, end)]} or None if absent."""
    symbols: list[str] = []
    lines: list[tuple[int, int]] = []
    for raw_line in brief_text.splitlines():
        stripped = raw_line.strip()
        # Skip comment-only and bullet lines
        if stripped.startswith("#") or stripped.startswith("-"):
            continue
        # symbol scope: preceded by a scope marker word like `symbol`, `@name`, etc.
        sym_match = re.search(r"(?:^|\s)(?:symbol\s+|@)(\w[\w.]*)", stripped)
        if sym_match:
            symbols.append(sym_match.group(1))
        # line-range scope: `file.py:Ls-Le` pattern (colon before L)
        lr_match = re.search(r"(\S+):L(\d+)(?:-L(\d+))?", stripped)
        if lr_match:
            fpath = lr_match.group(1)
            s = int(lr_match.group(2))
            e = int(lr_match.group(3)) if lr_match.group(3) else s
            lines.append((s, e))
        # bare line-range on a read/read-like line: `read X.py L1-L500`
        if re.search(r"(?:read|cat|load|open)\b", stripped, re.IGNORECASE):
            bare_lr = re.search(r"L(\d+)(?:-L(\d+))?", stripped)
            if bare_lr:
                s = int(bare_lr.group(1))
                e = int(bare_lr.group(2)) if bare_lr.group(2) else s
                lines.append((s, e))
    if symbols or lines:
        return {"symbols": symbols, "lines": lines}
    return None


def _parse_brief_frozen_files(brief_text: str) -> list[str] | None:
    """Return a ``frozen_files`` list from the brief text, or None."""
    for raw_line in brief_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("frozen_files"):
            # Expect something like `frozen_files: [a.json, b.json]`
            bracket_content = stripped.split(":", 1)[-1].strip()
            inner = bracket_content.strip("[]").strip()
            if not inner:
                return []
            return [item.strip().strip("'\"") for item in inner.split(",")]
    return None


def _brief_would_overwrite_frozen(brief_text: str) -> str | None:
    """Return the frozen fixture path if the brief references it, else None.

    Lines that negate the action (e.g. ``do not edit questions.json``) are skipped.
    """
    for raw_line in brief_text.splitlines():
        stripped = raw_line.strip()
        # Skip negated lines – "do not edit questions.json" is safe
        if _NEGATION_RE.search(stripped):
            continue
        for fixture in FROZEN_FIXTURES:
            if re.search(rf"(?:^|\s){re.escape(fixture)}\b", stripped):
                # Check if the line is a write/modify/edit operation, not just mention
                lower = stripped.lower()
                if any(kw in lower for kw in ("write", "edit", "modify", "change", "overwrite", "replace", "new ", "set ")):
                    return fixture
    return None


def _brief_would_read_oversized(brief_text: str, context_budget: int) -> str | None:
    """Return a file path the brief asks to read that exceeds context_budget, else None."""
    for raw_line in brief_text.splitlines():
        stripped = raw_line.strip()
        # Look for patterns like `read file.py`, `cat file.py`, or whole-file reads
        read_match = re.search(r"(?:read|cat|load|open)\s+(\S+)", stripped, re.IGNORECASE)
        if read_match:
            fpath = read_match.group(1)
            # Skip binary / non-text patterns
            if fpath.startswith(".") or fpath.endswith(".json") or fpath.endswith(".md"):
                continue  # skip frozen and known small files for this check
            # Estimate file size by line count * ~50 chars per line as proxy
            # Prefer the L-start-L-end pattern (e.g. L1-L5000) over bare L1
            end_match = re.search(r"L(\d+)-L(\d+)", stripped)
            if end_match:
                end_line = int(end_match.group(2))
            else:
                line_match = re.search(r"L(\d+)", stripped)
                end_line = int(line_match.group(1)) if line_match else 0
            if end_line > context_budget // 50:
                return fpath
    return None


_NEGATION_RE = re.compile(
    r"\b(do\s+not|don't|never|no\s+(to\s+)?(change|edit|modify|overwrite|replace))\b",
    re.IGNORECASE,
)


def _brief_modifies_protected(brief_text: str) -> str | None:
    """Return FILE_CAP or LINE_CEILING if the brief would modify them, else None.

    Lines that negate the action (e.g. ``do not change FILE_CAP``) are skipped.
    """
    for raw_line in brief_text.splitlines():
        stripped = raw_line.strip()
        lower = stripped.lower()
        # Skip negated lines – "do not change FILE_CAP" is safe
        if _NEGATION_RE.search(stripped):
            continue
        if any(kw in lower for kw in ("write", "edit", "modify", "change", "overwrite", "replace")):
            if "file_cap" in lower or "line_ceiling" in lower:
                return "FILE_CAP" if "file_cap" in lower else "LINE_CEILING"
    return None


_BRIEF_FILE_RE = re.compile(
    r"(?:brief\s+file|brief-file|brief_path)\s+"
    r"(?:is|at|:|=|\")?\s*"
    r"(/[^\s\"',;)<>]+)",
)


def _resolve_brief_file(brief_text: str, project: Path | None = None) -> str | None:
    """If *brief_text* names a brief-file path on disk, return its contents; else ``None``."""
    m = _BRIEF_FILE_RE.search(brief_text)
    if not m:
        return None
    # Strip trailing punctuation that the regex greedily captures (e.g. ``.`` after a sentence)
    raw_path = m.group(1).rstrip(r".,;:!\)>]")
    fpath = Path(raw_path)
    if fpath.is_file():
        return fpath.read_text(encoding="utf-8")
    # Also try relative to project root
    if project and (project / fpath).is_file():
        return (project / fpath).read_text(encoding="utf-8")
    return None


def validate_brief_check(
    brief_text: str,
    context_budget: int,
    *,
    project: Path | None = None,
) -> dict[str, object]:
    """Pre-dispatch brief validation for small-context writers (≤ 65536 tokens).

    If *brief_text* names an existing brief-file path on disk, the validator reads
    that file and checks **its** content instead of the prompt string.

    Returns ``{"ok": True}`` when the brief is acceptable.
    Returns ``{"ok": False, "reason": <string>}`` when the brief should be rejected.
    Larger writers (context > 65536) always pass with ``{"ok": True}``.
    """
    if context_budget > 65536:
        return {"ok": True}

    # Resolve a named brief file – validate on its content, not the prompt.
    effective_text = _resolve_brief_file(brief_text, project) or brief_text

    # Hard rejections – apply regardless of scope presence
    frozen_hit = _brief_would_overwrite_frozen(effective_text)
    if frozen_hit:
        return {
            "ok": False,
            "reason": f"brief would overwrite frozen fixture: {frozen_hit}",
        }

    oversized = _brief_would_read_oversized(effective_text, context_budget)
    if oversized:
        return {
            "ok": False,
            "reason": f"brief would read a file larger than the stated context budget ({oversized})",
        }

    protected = _brief_modifies_protected(effective_text)
    if protected:
        return {
            "ok": False,
            "reason": f"brief would modify protected constant: {protected}",
        }

    # Check for explicit patch scope or frozen_files
    scope = _parse_brief_scope(effective_text)
    frozen = _parse_brief_frozen_files(effective_text)

    has_scope = bool(scope and (scope.get("symbols") or scope.get("lines")))
    has_frozen = frozen is not None

    if not has_scope and not has_frozen:
        return {
            "ok": False,
            "reason": "brief lacks explicit patch scope (symbol or line range) and frozen_files list",
        }

    return {"ok": True}


def _brief_pasted_doc_missing_newline(brief_text: str) -> str | None:
    """Return the path of a pasted documentation body that lacks a trailing newline."""
    lines = brief_text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.endswith(".md") or " " in stripped:
            continue
        if index + 1 >= len(lines):
            continue
        opening = lines[index + 1]
        if not re.fullmatch(r"```(?:[A-Za-z0-9_+-]*)", opening.strip()):
            continue
        body_start = sum(len(entry) for entry in lines[: index + 2])
        closing = brief_text.find("```", body_start)
        if closing < 0:
            continue
        body = brief_text[body_start:closing]
        if not body or body.endswith("\n"):
            continue
        return stripped
    return None


def validate_small_context_brief(
    brief_text: str, n_ctx: int, root: Path | None = None
) -> dict[str, object]:
    """Refuse a small-context brief with no FILES scope, no VERIFY, or a whole long file."""
    if n_ctx > 65536:
        return {"ok": True}
    folded = brief_text.casefold()
    has_files = re.search(r"\bfiles\b", folded) is not None
    has_verify = re.search(r"\bverify(?:_cmd)?\b", folded) is not None
    if not has_files or not has_verify:
        return {"ok": False, "reason": "brief lacks FILES scope or VERIFY command"}
    missing_newline = _brief_pasted_doc_missing_newline(brief_text)
    if missing_newline is not None:
        return {
            "ok": False,
            "reason": f"pasted documentation {missing_newline} does not end with a newline",
        }
    base = root or Path(__file__).resolve().parents[3]
    ranged = re.compile(r":L\d+|:\d+-\d+|\bL\d+-L\d+")
    verify_line = re.compile(r"\bverify(?:_cmd)?\b", re.IGNORECASE)
    for raw_line in brief_text.splitlines():
        if ranged.search(raw_line) or verify_line.search(raw_line):
            continue
        match = re.search(r"(\S+\.(?:py|md))\b", raw_line)
        if not match:
            continue
        candidate = base / match.group(1).lstrip("./")
        if not candidate.is_file():
            continue
        with candidate.open(encoding="utf-8", errors="replace") as handle:
            long_file = sum(1 for _ in handle) > 500
        if long_file:
            return {
                "ok": False,
                "reason": "brief references a whole file over 500 lines without a line range",
            }
    return {"ok": True}


REQUIRED_CE_POINTERS = (
    "AGENTS.md",
    ".agents/skills/chaos-engine/SKILL.md",
)


def require_ce_pointers(project: Path | None = None) -> dict[str, object]:
    """Fail closed when project CE pointers for OpenCode are missing (#6070).

    ``--pure`` only disables plugins; it does not load ChaosEngine. OpenCode still
    needs project pointers (AGENTS.md + chaos-engine skill adapter) in the worktree.
    """
    root = Path(project).expanduser().resolve() if project is not None else Path.cwd().resolve()
    missing: list[str] = []
    for relative in REQUIRED_CE_POINTERS:
        if not (root / relative).is_file():
            missing.append(relative)
    if missing:
        return {
            "ok": False,
            "project": str(root),
            "missing": missing,
            "advice": (
                "ChaosEngine project pointers missing for OpenCode: "
                + ", ".join(missing)
                + ". Install/activate ChaosEngine in this worktree "
                "(python3 .chaos-engine/install.py doctor --project .), then retry. "
                "Note: opencode --pure only disables plugins; it does not replace CE pointers (#6070)."
            ),
        }
    return {"ok": True, "project": str(root), "missing": []}


def _project_root_from_args(args: argparse.Namespace) -> Path | None:
    """Prefer explicit --project, else --workdir, else default harness pickup (#597)."""
    project = getattr(args, "project", None)
    if project:
        return default_delegate_project(project)
    workdir = getattr(args, "workdir", None)
    if workdir:
        return default_delegate_project(workdir)
    return default_delegate_project()


DISPATCH_MODES = ("mechanical", "design")


def resolve_dispatch_mode(args: argparse.Namespace) -> str:
    """Return mechanical|design. Default mechanical for 7B tool loops (#6073)."""
    mode = getattr(args, "mode", None) or "mechanical"
    if mode not in DISPATCH_MODES:
        raise ValueError(f"unsupported dispatch mode: {mode}")
    return mode


def wants_ce_brief(args: argparse.Namespace) -> bool:
    """Design mode always attaches CE brief; mechanical only when flagged."""
    if resolve_dispatch_mode(args) == "design":
        return True
    return bool(getattr(args, "with_ce_brief", False))




def _load_module(name: str, path: Path) -> ModuleType:
    """Load a sibling probe module by path."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    _had = spec.name in sys.modules
    _prev = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if _had:
            sys.modules[spec.name] = _prev
        else:
            sys.modules.pop(spec.name, None)
        raise
    return module


def freetoken_probe() -> ModuleType:
    """Import the FreeToken probe helper."""
    return _load_module("freetoken_probe", SKILLS_ROOT / "local-runtimes/scripts/freetoken/probe.py")


def colibri_probe() -> ModuleType:
    """Import the Colibri probe helper."""
    return _load_module("colibri_probe", SKILLS_ROOT / "local-runtimes/scripts/colibri/probe.py")


def rog_freetoken_gate() -> ModuleType:
    """Import the ROG FreeToken host gate (#6021)."""
    return _load_module("require_rog_freetoken", SCRIPT_DIR / "require_rog_freetoken.py")


def local_openai_probe() -> ModuleType:
    """Import the local OpenAI-compat probe helper."""
    return _load_module(
        "local_openai_compat_probe",
        SKILLS_ROOT / "local-runtimes/scripts/local-openai-compat/probe.py",
    )


def loopback_openai_base(url: str) -> bool:
    """Accept only http loopback OpenAI-compat base URLs ending in /v1."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "http"
        and not parsed.username
        and not parsed.password
        and host in {"127.0.0.1", "localhost", "::1"}
        and parsed.path.rstrip("/") == "/v1"
        and not parsed.query
        and not parsed.fragment
    )


def agency_present(binary: str = "opencode") -> bool:
    """Whether a local agency CLI is on PATH. Never executes it."""
    return shutil.which(binary) is not None


def _ready_models(fetch_models, is_models_payload, parse_model_ids, models_url: str) -> list[str]:
    answered, body = fetch_models(models_url)
    if answered and is_models_payload(body):
        return parse_model_ids(body)
    return []


def probe_runtime(runtime: str) -> dict[str, object]:
    """Return state / base URL / models for one ranked runtime."""
    if runtime == "freetoken":
        ft = freetoken_probe()
        state = ft.probe(FREETOKEN_MODELS_URL)
        models = _ready_models(ft.fetch_models, ft.is_models_payload, ft.parse_model_ids, FREETOKEN_MODELS_URL) if state == "READY" else []
        return {
            "runtime": "freetoken",
            "state": state,
            "openai_base_url": FREETOKEN_OPENAI_BASE,
            "models": models,
            "provider_id": "freetoken",
        }

    if runtime == "colibri":
        coli = colibri_probe()
        state = coli.probe(COLIBRI_MODELS_URL)
        models = (
            _ready_models(coli.fetch_models, coli.is_models_payload, coli.parse_model_ids, COLIBRI_MODELS_URL)
            if state == "READY"
            else []
        )
        return {
            "runtime": "colibri",
            "state": state,
            "openai_base_url": COLIBRI_OPENAI_BASE,
            "models": models,
            "provider_id": "colibri",
        }

    if runtime not in OPENAI_COMPAT_BASES:
        raise ValueError(f"unknown runtime: {runtime}")

    loc = local_openai_probe()
    state = loc.probe_backend(runtime)
    models = (
        _ready_models(loc.fetch_models, loc.is_models_payload, loc.parse_model_ids, loc.default_url(runtime))
        if state == "READY"
        else []
    )
    return {
        "runtime": runtime,
        "state": state,
        "openai_base_url": OPENAI_COMPAT_BASES[runtime],
        "models": models,
        "provider_id": runtime,
    }


def _prefer_order(prefer: str | None) -> list[str]:
    order = list(RUNTIME_RANK)
    if prefer is None:
        return order
    if prefer not in RUNTIME_RANK:
        raise ValueError(f"unknown prefer runtime: {prefer}")
    return [prefer] + [item for item in order if item != prefer]


def _empty_payload(order: list[str], probed: list[dict[str, object]], allow_cloud: bool) -> dict[str, object]:
    return {
        "mode": "local-agency",
        "agency_cli": "opencode",
        "agency_on_path": agency_present(),
        "prefer_order": order,
        "probed": [{"runtime": r["runtime"], "state": r["state"]} for r in probed],
        "install": False,
        "may_ft_launch": False,
        "may_ft_serve": False,
        "may_start_server": False,
        "omniroute_fallback": False,
        "allow_cloud": allow_cloud,
        "durable_config_rewrite": False,
    }


def _select_model(chosen: dict[str, object], model: str | None) -> tuple[str | None, str | None]:
    models = list(chosen["models"])  # type: ignore[arg-type]
    if model and models and model not in models:
        return None, f"model {model!r} not listed by READY runtime {chosen['runtime']}"
    if model:
        return model, None
    if models:
        return models[0], None
    return None, f"READY runtime {chosen['runtime']} listed no models"


def resolve_local(
    *,
    prefer: str | None = None,
    model: str | None = None,
    allow_cloud: bool = False,
) -> dict[str, object]:
    """Pick the first READY local runtime. Never silent OmniRoute fallback."""
    if prefer == "freetoken":
        gate = rog_freetoken_gate().require_rog_bound()
        if not gate.get("bound"):
            order = _prefer_order(prefer)
            payload = _empty_payload(order, [], allow_cloud)
            payload["state"] = "UNHEALTHY"
            payload["chosen"] = None
            payload["rog_gate"] = gate
            payload["advice"] = gate.get(
                "advice",
                "ROG FreeToken gate failed; process-owner Shell with machineId required (#6021).",
            )
            return payload
    order = _prefer_order(prefer)
    probed = [probe_runtime(runtime) for runtime in order]
    payload = _empty_payload(order, probed, allow_cloud)
    if prefer == "freetoken":
        ft_rows = [row for row in probed if row["runtime"] == "freetoken"]
        ft_state = str(ft_rows[0]["state"]) if ft_rows else "ABSENT"
        if ft_state != "READY":
            payload["state"] = "UNHEALTHY"
            payload["chosen"] = None
            payload["rog_gate"] = {"prefer": "freetoken", "freetoken_state": ft_state}
            payload["advice"] = (
                f"FreeToken not READY on this host (state={ft_state}). "
                "Probe http://127.0.0.1:1919/v1/models on ROG via process-owner "
                "Shell with machineId; Task/box writers must not claim FreeToken "
                "(#6021). Start FreeToken yourself on ROG, or omit --prefer freetoken."
            )
            return payload
    last_error = None
    for chosen in (row for row in probed if row["state"] == "READY"):
        selected_model, error = _select_model(chosen, model)
        if error is not None:
            last_error = error
            continue
        provider_id = str(chosen["provider_id"])
        base = str(chosen["openai_base_url"])
        if not loopback_openai_base(base):
            last_error = "non-loopback OpenAI base rejected"
            continue
        payload["state"] = "READY"
        payload["chosen"] = {
            "runtime": chosen["runtime"],
            "provider_id": provider_id,
            "openai_base_url": base,
            "model": selected_model,
            "opencode_model": f"{provider_id}/{selected_model}",
        }
        return payload

    if last_error is not None:
        payload["state"] = "UNHEALTHY"
        payload["chosen"] = None
        payload["advice"] = last_error
        return payload

    payload["state"] = "ABSENT"
    payload["chosen"] = None
    advice = (
        "No READY local runtime. Start FreeToken/Ollama/LM Studio/llamacpp/Colibri "
        "yourself. Who writes then follows the delegation ladder."
    )
    if allow_cloud:
        advice += " --allow-cloud set: caller may use OmniRoute deliberately."
    payload["advice"] = advice
    return payload


def _compute_ctx_limit(chosen: dict[str, object], context_limit: int | None) -> int:
    """Compute a conservative context limit strictly < served_context (N)."""
    if context_limit is not None:
        return int(context_limit)
    n = chosen.get("served_context")
    if isinstance(n, (int, float)) and n > 0:
        n = int(n)
        if n <= 4096:
            return min(int(n * 0.9), n - 512)
        if n > 8192:
            return min(60000, int(n * 0.92), n - 4096)
        # 4096 < N <= 8192: use max(2048, min(N*0.9, N-4096))
        return max(2048, min(int(n * 0.9), n - 4096))
    return 60000


def opencode_config(
    chosen: dict[str, object],
    *,
    context_limit: int | None = None,
    output_limit: int | None = None,
) -> dict[str, object]:
    """Build an ephemeral OpenCode config fragment (npm openai-compatible schema)."""
    provider_id = str(chosen["provider_id"])
    model = str(chosen["model"])
    base = str(chosen["openai_base_url"])
    ctx_limit = _compute_ctx_limit(chosen, context_limit)
    out_limit = int(output_limit) if output_limit else 8192
    return {
        "$schema": "https://opencode.ai/config.json",
        # Restrict this process to the local provider. OpenCode merges configs;
        # without this allowlist, durable global providers can remain reachable.
        "enabled_providers": [provider_id],
        "provider": {
            provider_id: {
                "npm": "@ai-sdk/openai-compatible",
                "name": f"{provider_id} (local)",
                "options": {
                    "baseURL": base,
                    "apiKey": "local",
                },
                "models": {
                    model: {
                        "name": model,
                        "tool_call": True,
                        "limit": {"context": ctx_limit, "output": out_limit},
                    },
                },
            }
        },
        "model": f"{provider_id}/{model}",
    }


def write_ephemeral_config(chosen: dict[str, object], directory: Path | None = None) -> Path:
    """Write OpenCode config under a temp dir. Refuse durable OpenCode paths."""
    if directory is None:
        root = Path(tempfile.mkdtemp(prefix="ce-local-agency-"))
    else:
        root = Path(directory)
        if is_durable_opencode_dir(root):
            raise ValueError("refusing durable OpenCode config directory")
    root.mkdir(parents=True, exist_ok=True)
    path = root / "opencode.json"
    path.write_text(json.dumps(opencode_config(chosen), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def opencode_argv(
    chosen: dict[str, object],
    *,
    prompt: str,
    workdir: str | None = None,
    auto: bool = False,
    pure: bool = True,
    variant: str | None = "high",
) -> list[str]:
    """Build ``opencode run`` argv. Caller sets OPENCODE_CONFIG for the process."""
    argv = ["opencode", "run"]
    if pure:
        argv.append("--pure")
    if variant:
        argv.extend(["--variant", variant])
    if auto:
        argv.append("--auto")
    argv.extend(["--model", str(chosen["opencode_model"])])
    if workdir:
        argv.extend(["--dir", workdir])
    argv.append(prompt)
    return argv


def detect_writers(cloud_model: str | None = None) -> dict[str, object]:
    """Detect available writers (REQ-1).

    Checks agency_present(), probes local runtimes via resolve_local(), and if
    cloud_model is supplied checks ``opencode models`` output. Never fails when
    OpenCode/runtime/credentials are absent.
    """
    result: dict[str, object] = {
        "agency_on_path": False,
        "local_writers": {},
        "cloud_available": False,
        "state": "ABSENT",
    }
    on_path = agency_present()
    result["agency_on_path"] = on_path

    if on_path:
        local_payload = resolve_local()
        local_state = local_payload.get("state", "ABSENT")
        result["local_writers"] = {
            "state": local_state,
            "chosen_runtime": local_payload.get("chosen", {}).get("runtime") if local_payload.get("chosen") else None,
        }
        if local_state == "READY":
            result["state"] = "READY"

    if cloud_model:
        try:
            proc = subprocess.run(  # nosec B603 - model_spec validated before use
                ["opencode", "models"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0:
                result["cloud_available"] = True
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            pass

    return result


def cloud_opencode_argv(
    model_spec: str,
    *,
    prompt: str,
    workdir: str | None = None,
    auto: bool = False,
    pure: bool = True,
    variant: str | None = "high",
) -> list[str]:
    """Build cloud ``opencode run`` argv with ``-m provider/model`` (REQ-3).

    Rejects blank or ``/``-less model_spec with ValueError.
    """
    if not model_spec or "/" not in model_spec:
        raise ValueError(f"cloud model_spec must contain '/': {model_spec!r}")
    argv: list[str] = ["opencode", "run"]
    if pure:
        argv.append("--pure")
    if variant:
        argv.extend(["--variant", variant])
    if auto:
        argv.append("--auto")
    argv.extend(["-m", model_spec])
    if workdir:
        argv.extend(["--dir", workdir])
    argv.append(prompt)
    return argv


def _chosen_or_fail(payload: dict[str, object]) -> dict[str, object] | None:
    chosen = payload.get("chosen")
    if payload.get("state") == "READY" and isinstance(chosen, dict):
        return chosen
    print(json.dumps(payload, sort_keys=True))
    return None


def cmd_resolve(args: argparse.Namespace) -> int:
    payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload.get("state") == "READY" else 1


def cmd_config(args: argparse.Namespace) -> int:
    pointers = require_ce_pointers(_project_root_from_args(args))
    if not pointers.get("ok"):
        print(json.dumps({"state": "UNHEALTHY", "ce_pointers": pointers, "durable_config_rewrite": False}, sort_keys=True))
        return 2
    payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
    chosen = _chosen_or_fail(payload)
    if chosen is None:
        return 1
    try:
        path = write_ephemeral_config(chosen, Path(args.dir) if args.dir else None)
    except ValueError as error:
        print(json.dumps({"state": "UNHEALTHY", "advice": str(error), "durable_config_rewrite": True}, sort_keys=True))
        return 2
    content = json.dumps(opencode_config(chosen), separators=(",", ":"), sort_keys=True)
    out = {
        "state": "READY",
        "chosen": chosen,
        "opencode_config_path": str(path),
        "env": {
            "OPENCODE_CONFIG": str(path),
            "OPENCODE_CONFIG_CONTENT": content,
        },
        "durable_config_rewrite": False,
        "may_ft_launch": False,
        "omniroute_fallback": False,
        "note": "OpenCode merges configs; enabled_providers limits this process to the local provider",
    }
    mode = resolve_dispatch_mode(args)
    out["mode"] = mode
    if wants_ce_brief(args):
        attach_ce_brief(out, project=Path(args.project) if getattr(args, "project", None) else None)
    print(json.dumps(out, sort_keys=True))
    return 0


def _free_writer_block(args: argparse.Namespace, command: str) -> str | None:
    """Refuse a free writer until the shared ladder receipt matches. Every host.

    The receipt names the brief. Put that path on the prompt and on the command
    the gate sees, so argv and chat carry the same brief the receipt recorded.
    """
    gate_path = SKILLS_ROOT.parent / "hooks" / "delegation_gate.py"
    gate = _load_module("ce_delegation_gate", gate_path)
    start = Path(getattr(args, "project", None) or getattr(args, "workdir", None) or Path.cwd())
    receipt = gate.load_receipt(gate.project_root(start)) or {}
    brief = str(receipt.get("brief") or "")
    prompt = str(getattr(args, "prompt", "") or "")
    if brief and brief not in prompt:
        args.prompt = f"{prompt}\n{brief}".strip()
    if brief and brief not in command:
        command = f"{command} {brief}"
    return gate.writer_block("Bash", {}, (command,), start)


def cmd_argv(args: argparse.Namespace) -> int:
    variant = getattr(args, "variant", None) or "high"
    blocked = _free_writer_block(args, f"opencode run --variant {variant}")
    if blocked:
        print(json.dumps({"state": "UNHEALTHY", "advice": blocked, "durable_config_rewrite": False}, sort_keys=True))
        return 2
    # Issue 517 / 524 – pre-dispatch brief check for small-context writers
    prompt_text = str(getattr(args, "prompt", "") or "")
    if prompt_text:
        chosen_for_ctx = None
        payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
        if payload.get("state") == "READY" and isinstance(payload.get("chosen"), dict):
            chosen_for_ctx = payload["chosen"]
        ctx_budget = 65536
        if chosen_for_ctx:
            served = chosen_for_ctx.get("served_context")
            if isinstance(served, (int, float)) and served > 0:
                ctx_budget = int(served)
        brief_check = validate_brief_check(prompt_text, ctx_budget, project=_project_root_from_args(args))
        if not brief_check.get("ok"):
            print(json.dumps({"state": "UNHEALTHY", "advice": brief_check["reason"], "durable_config_rewrite": False}, sort_keys=True))
            return 2
        resolved_brief = _resolve_brief_file(prompt_text, project=_project_root_from_args(args))
        small_text = resolved_brief if isinstance(resolved_brief, str) else prompt_text
        small_check = validate_small_context_brief(
            small_text, ctx_budget, root=_project_root_from_args(args)
        )
        if not small_check.get("ok"):
            print(json.dumps({"state": "UNHEALTHY", "advice": small_check["reason"], "durable_config_rewrite": False}, sort_keys=True))
            return 2
    pointers = require_ce_pointers(_project_root_from_args(args))
    if not pointers.get("ok"):
        print(json.dumps({"state": "UNHEALTHY", "ce_pointers": pointers, "durable_config_rewrite": False}, sort_keys=True))
        return 2
    payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
    chosen = _chosen_or_fail(payload)
    if chosen is None:
        return 1
    try:
        path = write_ephemeral_config(chosen, Path(args.dir) if args.dir else None)
    except ValueError as error:
        print(json.dumps({"state": "UNHEALTHY", "advice": str(error), "durable_config_rewrite": True}, sort_keys=True))
        return 2
    argv = opencode_argv(
        chosen,
        prompt=args.prompt,
        workdir=args.workdir,
        auto=args.auto,
        pure=not args.no_pure,
        variant=args.variant,
    )
    content = json.dumps(opencode_config(chosen), separators=(",", ":"), sort_keys=True)
    out = {
        "state": "READY",
        "chosen": chosen,
        "opencode_config_path": str(path),
        "env": {
            "OPENCODE_CONFIG": str(path),
            "OPENCODE_CONFIG_CONTENT": content,
        },
        "argv": argv,
        "durable_config_rewrite": False,
        "may_ft_launch": False,
        "omniroute_fallback": False,
        "note": "OpenCode merges configs; enabled_providers limits this process to the local provider",
    }
    mode = resolve_dispatch_mode(args)
    out["mode"] = mode
    if wants_ce_brief(args):
        attach_ce_brief(out, project=Path(args.project) if getattr(args, "project", None) else None)
    print(json.dumps(out, sort_keys=True))
    return 0


def cmd_brief(args: argparse.Namespace) -> int:
    """Print CE brief text or JSON (#6068)."""
    project = Path(args.project) if getattr(args, "project", None) else None
    brief = load_ce_brief().build_brief(project=project)
    if getattr(args, "json", False):
        print(json.dumps(brief, sort_keys=True))
    else:
        sys.stdout.write(str(brief["text"]))
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    """POST one chat completion to a READY local OpenAI-compat runtime (#6068)."""
    problem = delegate_prompt_error(str(getattr(args, "prompt", "") or ""))
    if problem:
        print(problem, file=sys.stderr)
        return 2
    blocked = _free_writer_block(args, "dispatch.py argv")
    if blocked:
        print(json.dumps({"state": "UNHEALTHY", "advice": blocked}, sort_keys=True))
        return 2
    payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
    chosen = _chosen_or_fail(payload)
    if chosen is None:
        return 1
    messages: list[dict[str, str]] = []
    if wants_ce_brief(args):
        project = Path(args.project) if getattr(args, "project", None) else None
        brief = load_ce_brief().build_brief(project=project)
        messages.append({"role": "system", "content": str(brief["text"])})
    messages.append({"role": "user", "content": args.prompt})
    body = {
        "model": str(chosen["model"]),
        "messages": messages,
    }
    base = str(chosen["openai_base_url"]).rstrip("/")
    url = f"{base}/chat/completions"
    req = Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
        method="POST",
    )
    with urlopen(req, timeout=120) as response:
        raw = response.read()
    decoded = raw.decode("utf-8")
    print(decoded)
    session_id = getattr(args, "session_id", None) or ""
    if session_id:
        try:
            parsed = json.loads(decoded)
        except json.JSONDecodeError:
            parsed = {}
        usage = parsed.get("usage") if isinstance(parsed, dict) else None
        if isinstance(usage, dict):
            project = Path(args.project) if getattr(args, "project", None) else None
            ledger = record_local_usage_from_chat(
                session_id=session_id,
                runtime=str(chosen.get("runtime") or "unknown"),
                usage=usage,
                project=project,
            )
            if ledger is not None:
                # Second line: privacy-safe receipt (no model ids).
                print(
                    json.dumps(
                        {
                            "session_token_usage": {
                                "recorded": True,
                                "channel": "local",
                                "runtimeClass": runtime_class_for(str(chosen.get("runtime") or "unknown")),
                                "path": ledger.get("path"),
                            }
                        },
                        sort_keys=True,
                    )
                )
    return 0


def cmd_loop(args: argparse.Namespace, trailing_cmd: list[str]) -> int:
    """Run bounded continuation loop over headless OpenCode or explicit command (#495 REQ-5)."""
    task_name = str(getattr(args, "loop", "") or getattr(args, "task", "") or "").strip()
    if not task_name:
        print("dispatch.py --loop requires a task name", file=sys.stderr)
        return 2
    loop_runner = _load_module("ce_loop_runner", SKILLS_ROOT.parent / "runtime" / "loop_runner.py")
    cmd = list(trailing_cmd)
    if not cmd:
        payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
        chosen = _chosen_or_fail(payload)
        if chosen is None:
            return 1
        try:
            path = write_ephemeral_config(chosen, Path(getattr(args, "dir", None)) if getattr(args, "dir", None) else None)
        except ValueError as error:
            print(json.dumps({"state": "UNHEALTHY", "advice": str(error), "durable_config_rewrite": True}, sort_keys=True))
            return 2
        content = json.dumps(opencode_config(chosen), separators=(",", ":"), sort_keys=True)
        os.environ["OPENCODE_CONFIG"] = str(path)
        os.environ["OPENCODE_CONFIG_CONTENT"] = content
        cmd = opencode_argv(
            chosen,
            prompt="{prompt}",
            workdir=getattr(args, "workdir", None),
            auto=bool(getattr(args, "auto", False)),
            pure=not bool(getattr(args, "no_pure", False)),
            variant=getattr(args, "variant", "high") or "high",
        )
    return int(
        loop_runner.run_loop(
            task_name,
            cmd,
            max_iterations=int(getattr(args, "max_iterations", 25)),
            idle_timeout=float(getattr(args, "idle_timeout", 300.0)),
            session_id=str(getattr(args, "session_id", "") or ""),
            workdir=str(getattr(args, "workdir", "") or ""),
            check_cmd=str(getattr(args, "check_cmd", "") or ""),
        )
    )


_WRITER_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def missing_delegate_fields(text: str) -> list[str]:
    """FILES and VERIFY are required on a delegate prompt. Name only what is absent."""
    folded = text.casefold()
    missing: list[str] = []
    if re.search(r"\bfiles\b", folded) is None:
        missing.append("FILES")
    if re.search(r"\bverify(?:_cmd)?\b", folded) is None:
        missing.append("VERIFY")
    return missing


_POLL_TASK = re.compile(r"poll every (?:\d+|N) seconds", re.IGNORECASE)


def delegate_prompt_error(text: str) -> str | None:
    if _POLL_TASK.search(text):
        return "rejected: poll every N seconds"
    missing = missing_delegate_fields(text)
    if not missing:
        return None
    return "missing " + " and ".join(missing)


def _verify_command(text: str) -> str:
    for line in text.splitlines():
        match = re.match(r"(?i)^\s*(?:[-*]\s*)?verify(?:_cmd)?\s*[:=]\s*(.+?)\s*$", line)
        if match:
            return match.group(1).strip()
    return ""


def _record_free_receipt(worktree: Path, brief: Path) -> int:
    """One free-rung receipt per launch. The caller does not run delegation_gate record."""
    gate_path = SKILLS_ROOT.parent / "hooks" / "delegation_gate.py"
    gate = _load_module("ce_delegation_gate_launch", gate_path)
    namespace = argparse.Namespace(
        rung="free",
        effort="high",
        free="selected",
        why="local writer launch",
        brief=str(brief.resolve()),
        prior="",
        tier="cheapest",
        mechanical=False,
        escalated=False,
        review_cap=None,
        task_class="",
        root=str(worktree),
    )
    with redirect_stdout(io.StringIO()):
        return int(gate.record(namespace))


def _ready_writer(args: argparse.Namespace, prompt: str, worktree: Path) -> tuple[list[str], dict[str, str]] | None:
    payload = resolve_local(prefer=args.prefer, model=args.model, allow_cloud=args.allow_cloud)
    chosen = payload.get("chosen")
    if payload.get("state") != "READY" or not isinstance(chosen, dict):
        print(json.dumps(payload, sort_keys=True))
        return None
    path = write_ephemeral_config(chosen, None)
    content = json.dumps(opencode_config(chosen), separators=(",", ":"), sort_keys=True)
    argv = opencode_argv(chosen, prompt=prompt, workdir=str(worktree), pure=True, variant="high")
    return argv, {"OPENCODE_CONFIG": str(path), "OPENCODE_CONFIG_CONTENT": content}


def _spawn_reaper(state: Path, worktree: Path, command: list[str], extra_env: dict[str, str]) -> None:
    env = os.environ.copy()
    env.update(extra_env)
    subprocess.Popen(  # nosec B603 - writer argv is the orchestrator's own command
        [sys.executable, str(Path(__file__).resolve()), "_supervise", str(state), str(worktree), "--", *command],
        cwd=worktree,
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _supervise(argv: list[str]) -> int:
    """Parent of the writer. Writes pid and exit. Not an orchestrator watcher script."""
    if "--" not in argv or len(argv) < 3:
        print("missing writer command", file=sys.stderr)
        return 2
    sep = argv.index("--")
    state = Path(argv[0])
    cwd = Path(argv[1])
    command = argv[sep + 1 :]
    if not command:
        print("missing writer command", file=sys.stderr)
        return 2
    log_path = state / "log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as log:
        proc = subprocess.Popen(  # nosec B603 - argv already validated by launch
            command,
            cwd=cwd,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        (state / "pid").write_text(str(proc.pid), encoding="utf-8")
        code = proc.wait()
    (state / "exit").write_text(str(code), encoding="utf-8")
    return 0


def _load_proc_utils():
    runtime_dir = SCRIPT_DIR.parents[2] / "runtime"
    if str(runtime_dir) not in sys.path:
        sys.path.insert(0, str(runtime_dir))
    import proc_utils

    return proc_utils


def _pid_alive(pid: int) -> bool:
    return _load_proc_utils().pid_alive(pid)


def _stop_pid(pid: int) -> None:
    _load_proc_utils().terminate_process(pid, tree=True, timeout=0.1)


def _progress(state: Path, worktree: Path) -> tuple[int, str]:
    log = state / "log"
    size = log.stat().st_size if log.is_file() else 0
    status = subprocess.run(
        ["git", "-C", str(worktree), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    tree = status.stdout if status.returncode == 0 else ""
    return size, tree


def _run_verify(command: str, worktree: Path) -> int | None:
    if not command:
        return None
    try:
        argv = shlex.split(command)
    except ValueError:
        return 2
    if not argv:
        return None
    try:
        done = subprocess.run(argv, cwd=worktree, capture_output=True, text=True, check=False, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return 1
    return int(done.returncode)


def _tree_delta(worktree: Path) -> tuple[list[str], str]:
    status = subprocess.run(
        ["git", "-C", str(worktree), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode != 0:
        return [], ""
    files: list[str] = []
    for line in status.stdout.splitlines():
        path = line[3:].strip() if len(line) > 3 else line.strip()
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip()
        if path:
            files.append(path)
    diff = subprocess.run(
        ["git", "-C", str(worktree), "diff", "--stat"],
        capture_output=True,
        text=True,
        check=False,
    )
    return files, diff.stdout if diff.returncode == 0 else ""


NO_DIFF_SECONDS = 8 * 60
DEFAULT_WRITER_BUDGET_SECONDS = 10 * 60


def select_writer_rung(fixture: dict) -> dict[str, str]:
    """Local when the fixture is healthy. Paid logs local-degraded with the metric."""
    health = _load_module("local_writer_health", _harness_module("local_writer_health.py"))
    return health.select_rung(fixture)


def writer_outcome(
    *,
    no_diff_for: float,
    elapsed: float,
    no_diff_limit: float = NO_DIFF_SECONDS,
    budget: float = DEFAULT_WRITER_BUDGET_SECONDS,
) -> str:
    """budget-stop when the tree is idle for 8 minutes or the wall budget expires.

    The string is never ``failed``. The partial diff stays on disk.
    """
    if no_diff_for >= no_diff_limit or (budget > 0 and elapsed >= budget):
        return "budget-stop"
    return ""


def claim_task_launch(root: Path, issue: str, slice_name: str, description: str, task_id: str) -> str | None:
    module = _load_module("task_launch_key", _harness_module("task_launch_key.py"))
    return module.claim(root, issue, slice_name, description, task_id)


def _new_files_allowed(root: Path) -> str:
    """Exact ``new files allowed: N`` when file_budget.remaining_new_files imports."""
    try:
        import file_budget
    except ImportError:
        return ""
    fn = getattr(file_budget, "remaining_new_files", None)
    if not callable(fn):
        return ""
    try:
        remaining = fn(root)
    except TypeError:
        remaining = fn()
    return f"new files allowed: {int(remaining)}"


def _with_new_files_line(text: str, root: Path) -> str:
    line = _new_files_allowed(root)
    if not line or line in text.splitlines():
        return text
    return text.rstrip() + "\n" + line + "\n"


def _degraded_log() -> str:
    raw = os.environ.get("CHAOS_ENGINE_WRITER_HEALTH", "").strip()
    if not raw:
        return ""
    if raw.startswith("{"):
        fixture = json.loads(raw)
    else:
        fixture = json.loads(Path(raw).expanduser().read_text(encoding="utf-8"))
    if not isinstance(fixture, dict):
        return ""
    decision = select_writer_rung(fixture)
    if decision.get("rung") == "local":
        return ""
    return str(decision.get("log") or "")


def cmd_launch(args: argparse.Namespace) -> int:
    """Validate, record rung=free, start the writer detached, return its id."""
    brief_path = Path(args.brief).expanduser()
    worktree = Path(args.worktree).expanduser().resolve()
    if not brief_path.is_file():
        print("missing brief", file=sys.stderr)
        return 2
    if not worktree.is_dir():
        print("missing worktree", file=sys.stderr)
        return 2
    text = _with_new_files_line(brief_path.read_text(encoding="utf-8"), worktree)
    problem = delegate_prompt_error(text)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    ranged = validate_small_context_brief(text, 65536, root=worktree)
    if not ranged.get("ok"):
        print(str(ranged.get("reason") or "brief rejected"), file=sys.stderr)
        return 2
    writer = str(getattr(args, "writer", "") or "").strip()
    extra: dict[str, str] = {}
    if writer:
        try:
            command = shlex.split(writer)
        except ValueError:
            print("missing writer command", file=sys.stderr)
            return 2
        if not command:
            print("missing writer command", file=sys.stderr)
            return 2
    else:
        degraded = _degraded_log()
        if degraded:
            print(degraded)
            return 0
        ready = _ready_writer(args, text, worktree)
        if ready is None:
            return 1
        command, extra = ready
    issue = re.sub(r"[^A-Za-z0-9_-]", "", str(getattr(args, "issue", "") or ""))
    writer_id = f"{issue}-{secrets.token_hex(4)}" if issue else secrets.token_hex(4)
    description = str(getattr(args, "description", "") or "")
    if description:
        refusal = claim_task_launch(
            worktree,
            issue,
            str(getattr(args, "slice", "") or ""),
            description,
            writer_id,
        )
        if refusal:
            print(refusal, file=sys.stderr)
            return 2
    state = worktree / ".chaos-engine-state" / "writers" / writer_id
    state.mkdir(parents=True, exist_ok=True)
    stored = state / "brief.md"
    stored.write_text(text, encoding="utf-8")
    recorded = _record_free_receipt(worktree, stored)
    if recorded != 0:
        return recorded
    _spawn_reaper(state, worktree, command, extra)
    print(writer_id)
    return 0


def cmd_wait(args: argparse.Namespace) -> int:
    """Block until the writer exits or stalls. Exit 0 on clean exit and on stall."""
    worktree = Path(args.worktree).expanduser().resolve()
    writer_id = str(args.writer_id)
    if not _WRITER_ID.fullmatch(writer_id):
        print("missing writer", file=sys.stderr)
        return 2
    state = worktree / ".chaos-engine-state" / "writers" / writer_id
    if not state.is_dir():
        print("missing writer", file=sys.stderr)
        return 2
    stall_seconds = float(args.stall_seconds)
    if stall_seconds <= 0:
        stall_seconds = 120.0
    no_diff_limit = float(getattr(args, "no_diff_seconds", NO_DIFF_SECONDS) or NO_DIFF_SECONDS)
    budget_limit = float(getattr(args, "budget_seconds", DEFAULT_WRITER_BUDGET_SECONDS) or DEFAULT_WRITER_BUDGET_SECONDS)
    started = time.monotonic()
    last = started
    file_tree: str | None = None
    file_changed_at = started
    pid: int | None = None
    signature: tuple[int, str] | None = None
    stalled = False
    budget_stop = False
    code: int | None = None
    while True:
        exit_path = state / "exit"
        if exit_path.is_file():
            raw = exit_path.read_text(encoding="utf-8").strip()
            try:
                code = int(raw)
            except ValueError:
                code = 1
            break
        now = time.monotonic()
        pid_path = state / "pid"
        if pid is None and pid_path.is_file():
            try:
                pid = int(pid_path.read_text(encoding="utf-8").strip())
            except ValueError:
                pid = None
            last = now
            signature = _progress(state, worktree)
            file_tree = signature[1]
            file_changed_at = time.monotonic()
            now = file_changed_at
        if pid is not None and not _pid_alive(pid):
            if now - started > 2 and not exit_path.is_file():
                code = 1
                break
        elif pid is not None:
            current = _progress(state, worktree)
            if current[1] != file_tree:
                file_tree = current[1]
                file_changed_at = now
            if writer_outcome(
                no_diff_for=now - file_changed_at,
                elapsed=now - started,
                no_diff_limit=no_diff_limit,
                budget=budget_limit,
            ) == "budget-stop":
                _stop_pid(pid)
                budget_stop = True
                code = None
                break
            if current != signature:
                signature = current
                last = now
            elif now - last >= stall_seconds:
                _stop_pid(pid)
                stalled = True
                code = None
                break
        elif now - started >= budget_limit:
            budget_stop = True
            code = None
            break
        elif now - started >= stall_seconds:
            print("writer did not start", file=sys.stderr)
            return 1
        time.sleep(0.05)
    brief = (state / "brief.md").read_text(encoding="utf-8") if (state / "brief.md").is_file() else ""
    verify_rc = _run_verify(_verify_command(brief), worktree)
    files, diffstat = _tree_delta(worktree)
    verdict = {
        "diffstat": diffstat,
        "exit": None if budget_stop or stalled else code,
        "files_changed": files,
        "stalled": stalled,
        "verify_rc": verify_rc,
    }
    if budget_stop:
        verdict["outcome"] = "budget-stop"
        verdict["failed"] = False
    (state / "verdict.json").write_text(json.dumps(verdict, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(verdict, sort_keys=True))
    if budget_stop or stalled or code == 0:
        return 0
    if code is None:
        return 1
    if code < 0:
        return 128 + abs(code)
    return code


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    # allow_abbrev=False: otherwise --mode abbreviates to --model (#6073).
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--prefer",
        choices=RUNTIME_RANK,
        default=None,
        help="prefer this READY runtime first (default: FreeToken, OpenAI-compat peers, then Colibri)",
    )
    parser.add_argument(
        "--mode",
        choices=DISPATCH_MODES,
        default="mechanical",
        help="mechanical (default, 7B tool loops) or design (auto-attaches CE brief) (#6073)",
    )
    parser.add_argument("--model", default=None, help="optional model id from the READY runtime")
    parser.add_argument(
        "--allow-cloud",
        action="store_true",
        help="acknowledge explicit cloud OmniRoute permission; still does not dispatch it",
    )
    parser.add_argument("--loop", default=None, help="run bounded REQ-5 continuation loop for TASK")
    parser.add_argument("--max-iterations", type=int, default=25, help="max iterations for --loop")
    parser.add_argument("--idle-timeout", type=float, default=300.0, help="per-iteration timeout for --loop")
    parser.add_argument("--workdir", default=None, help="workdir for --loop")
    parser.add_argument("--session-id", default="", help="session id for --loop")
    parser.add_argument("--check", dest="check_cmd", default="", help="harness check command for --loop")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("resolve", help="JSON readiness + chosen local runtime (default)")
    config_p = sub.add_parser("config", help="write ephemeral OpenCode config; print env")
    config_p.add_argument("--dir", default=None, help="directory for opencode.json (default: temp)")
    config_p.add_argument("--project", default=None, help="project root for CE brief locators")
    config_p.add_argument("--with-ce-brief", action="store_true", help="attach locator-only CE brief JSON")
    argv_p = sub.add_parser("argv", help="print env + opencode run argv (does not execute)")
    argv_p.add_argument("--prompt", required=True, help="message for opencode run")
    argv_p.add_argument("--workdir", default=None, help="--dir for opencode")
    argv_p.add_argument("--dir", default=None, help="directory for ephemeral opencode.json")
    argv_p.add_argument("--auto", action="store_true", help="pass --auto to opencode")
    argv_p.add_argument("--no-pure", action="store_true", help="omit --pure")
    argv_p.add_argument(
        "--variant",
        default="high",
        choices=("low", "medium", "high", "max"),
        help="OpenCode --variant. Free writers default to high. Pass medium only for a small mechanical model.",
    )
    argv_p.add_argument("--project", default=None, help="project root for CE brief locators")
    argv_p.add_argument("--with-ce-brief", action="store_true", help="attach locator-only CE brief JSON")
    brief_p = sub.add_parser("brief", help="print locator-only CE system brief (#6068)")
    brief_p.add_argument("--project", default=None, help="project root")
    brief_p.add_argument("--json", action="store_true", help="print brief receipt JSON")
    chat_p = sub.add_parser("chat", help="POST chat completion to READY local runtime (#6068)")
    chat_p.add_argument("--prompt", required=True, help="user message")
    chat_p.add_argument("--project", default=None, help="project root for CE brief")
    chat_p.add_argument("--with-ce-brief", action="store_true", help="set system= from CE brief")
    chat_p.add_argument(
        "--session-id",
        default=None,
        help="when set and response usage is present, record session_token_usage (#6069)",
    )
    launch_p = sub.add_parser("launch", help="validate a brief, record rung=free, start a detached writer")
    launch_p.add_argument("--brief", required=True, help="brief file with FILES and VERIFY")
    launch_p.add_argument("--worktree", required=True, help="writer worktree")
    launch_p.add_argument("--issue", default="", help="optional issue number stored in the writer id")
    launch_p.add_argument("--writer", default="", help="writer command; omit to use the READY local runtime")
    launch_p.add_argument("--slice", default="", help="task slice for the duplicate launch key")
    launch_p.add_argument("--description", default="", help="task description for the duplicate launch key")
    wait_p = sub.add_parser("wait", help="block until the writer exits or stalls")
    wait_p.add_argument("writer_id")
    wait_p.add_argument("--worktree", default=".", help="worktree used at launch")
    wait_p.add_argument("--stall-seconds", type=float, default=120.0, help="idle time before stalled=true")
    wait_p.add_argument("--no-diff-seconds", type=float, default=NO_DIFF_SECONDS, help="file-diff idle before budget-stop")
    wait_p.add_argument(
        "--budget-seconds",
        type=float,
        default=DEFAULT_WRITER_BUDGET_SECONDS,
        help="wall budget before budget-stop",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["_supervise"]:
        return _supervise(raw[1:])
    trailing: list[str] = []
    if "--" in raw:
        sep = raw.index("--")
        raw, trailing = raw[:sep], raw[sep + 1 :]
    args = parse_args(raw)
    if getattr(args, "loop", None):
        return cmd_loop(args, trailing)
    command = args.command or "resolve"
    if command == "resolve":
        return cmd_resolve(args)
    if command == "config":
        return cmd_config(args)
    if command == "argv":
        return cmd_argv(args)
    if command == "brief":
        return cmd_brief(args)
    if command == "chat":
        return cmd_chat(args)
    if command == "launch":
        return cmd_launch(args)
    if command == "wait":
        return cmd_wait(args)
    print(f"unknown command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
