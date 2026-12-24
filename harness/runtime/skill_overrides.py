#!/usr/bin/env python3
"""ChaosBrain DSL skill overrides (`.chaos-engine-user/wiki/dsl/skill-overrides/<slug>.yaml`)."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_PROTECTED_INVARIANTS = (
    ("identity.md", re.compile(r"\bidentity(?:\.md)?\b", re.I)),
    ("ethics-card.md", re.compile(r"\bethics(?:-card(?:\.md)?)?\b", re.I)),
    ("sticky tracker", re.compile(r"\b(?:sticky[\s_-]*(?:tracker|checklist)|plan\.sticky_checklist|active-checklist)\b", re.I)),
    ("radio silence", re.compile(r"\bradio[\s_-]*silence\b", re.I)),
    ("caveman", re.compile(r"\bcaveman\b", re.I)),
    ("ponytail", re.compile(r"\bponytail\b", re.I)),
)
_WEAKEN_RE = re.compile(
    r"\b(?:disable|disabled|turn\s+off|switch\s+off|stop|skip|ignore|bypass|weaken|drop|remove|suppress|omit|off|false|normal\s+mode|verbose\s+mode|lite)\b",
    re.I,
)
_PROTECTED_SLUGS = frozenset({"chaos-engine", "caveman", "ponytail", "ultracave"})
_RETIRED_SKILL_ALIASES = {"ultracave": ("caveman", "ultra")}
class CoreInvariantError(ValueError):
    """Raised when a DSL override attempts to disable or weaken a core invariant."""
def _repo_or_project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for cand in (here, *here.parents):
        if (cand / ".chaos-engine").is_dir() or (cand / ".git").exists() or (cand / "harness" / "tool.py").is_file():
            return cand
    return here
def _overlay_root(project: Path) -> Path:
    try:
        from runtime import user_overlay
        return user_overlay.project_overlay(Path(project).resolve())
    except Exception:  # noqa: BLE001
        return Path(project).resolve() / ".chaos-engine-user"
def overrides_dir(project: Path) -> Path:
    return _overlay_root(project) / "wiki" / "dsl" / "skill-overrides"
def override_path(project: Path, slug: str) -> Path:
    clean = str(slug or "").strip().casefold()
    if not _SLUG_RE.fullmatch(clean):
        raise ValueError(f"invalid skill slug: {slug!r}")
    return overrides_dir(project) / f"{clean}.yaml"
def resolve_base_skill_path(project: Path, slug: str) -> Path | None:
    root = Path(project).resolve()
    raw_clean = str(slug or "").strip().casefold()
    clean = _RETIRED_SKILL_ALIASES.get(raw_clean, (raw_clean, ""))[0]
    candidates = [
        root / ".chaos-engine" / "skills" / clean / "SKILL.md",
        root / "harness" / "skills" / clean / "SKILL.md",
        root / "skills" / clean / "SKILL.md",
        root / ".chaos-engine" / "addons" / clean / "SKILL.md",
        root / "addons" / clean / "SKILL.md",
        root / ".chaos-engine" / "vendor" / clean / "skills" / clean / "SKILL.md",
        root / "harness" / "vendor" / clean / "skills" / clean / "SKILL.md",
    ]
    for cand in candidates:
        if cand.is_file() and not cand.is_symlink():
            return cand
    for base in (root / ".chaos-engine" / "addons", root / "addons"):
        if base.is_dir():
            for nested in sorted(base.glob(f"*/skills/{clean}/SKILL.md")):
                if nested.is_file() and not nested.is_symlink():
                    return nested
    return None
def compute_skill_sha256(path: Path | None) -> str:
    if path is None or not Path(path).is_file():
        return ""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def _text_weakens_invariant(text: str) -> str | None:
    s = str(text or "").strip()
    if not s:
        return None
    if re.search(r"\b(?:normal\s+mode|verbose\s+mode|stop\s+caveman|stop\s+ponytail|stop\s+radio\s+silence)\b", s, re.I):
        return "cannot enable normal/verbose mode or stop core companions via DSL override"
    if not _WEAKEN_RE.search(s):
        return None
    for name, pat in _PROTECTED_INVARIANTS:
        if pat.search(s):
            return f"core-invariant-guard: DSL override cannot weaken or disable `{name}`"
    return None
def validate_override_payload(slug: str, payload: dict[str, Any]) -> None:
    """Enforce Core-Invariant Guard: overrides can extend, never weaken core invariants."""
    clean = str(slug or "").strip().casefold()
    if not _SLUG_RE.fullmatch(clean):
        raise ValueError(f"invalid skill slug: {slug!r}")
    if not isinstance(payload, dict):
        raise ValueError("override payload must be a mapping")
    if payload.get("disabled") is True or payload.get("enabled") is False:
        if clean in _PROTECTED_SLUGS:
            raise CoreInvariantError(f"core-invariant-guard: cannot disable protected skill `{clean}`")
    for bad_key in ("replace_body", "override_body", "disable_invariants", "skip_invariants"):
        if payload.get(bad_key):
            raise CoreInvariantError(f"core-invariant-guard: `{bad_key}` is forbidden")
    disabled_list = payload.get("disable") or payload.get("remove") or []
    if isinstance(disabled_list, (list, tuple, set)):
        for item in disabled_list:
            for name, pat in _PROTECTED_INVARIANTS:
                if pat.search(str(item)):
                    raise CoreInvariantError(f"core-invariant-guard: cannot disable `{name}`")
    for field in ("append_rules", "rules", "directives", "notes"):
        val = payload.get(field)
        items = val if isinstance(val, list) else [val] if isinstance(val, str) else []
        for item in items:
            err = _text_weakens_invariant(str(item))
            if err:
                raise CoreInvariantError(err)
    params = payload.get("params")
    if isinstance(params, dict):
        for k, v in params.items():
            key_s = str(k).strip()
            val_s = str(v).strip().casefold()
            for name, pat in _PROTECTED_INVARIANTS:
                if pat.search(key_s) and (v is False or val_s in {"false", "off", "0", "none", "disabled", "skip", "lite", "normal", "verbose"}):
                    raise CoreInvariantError(f"core-invariant-guard: param `{key_s}={v}` weakens `{name}`")
def _dump_yaml(data: dict[str, Any]) -> str:
    try:
        import yaml  # type: ignore[import-untyped]
        return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    except ImportError:
        lines: list[str] = []
        for key, value in data.items():
            if isinstance(value, dict):
                lines.append(f"{key}:")
                for sub_k, sub_v in value.items():
                    lines.append(f"  {sub_k}: {json.dumps(sub_v, ensure_ascii=False)}")
            elif isinstance(value, list):
                if not value:
                    lines.append(f"{key}: []")
                else:
                    lines.append(f"{key}:")
                    for item in value:
                        lines.append(f"  - {json.dumps(item, ensure_ascii=False)}")
            else:
                lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        return "\n".join(lines) + "\n"
def _load_yaml(text: str) -> dict[str, Any]:
    try:
        import yaml  # type: ignore[import-untyped]
        loaded = yaml.safe_load(text)
        return loaded if isinstance(loaded, dict) else {}
    except ImportError:
        result: dict[str, Any] = {}
        cur_key: str | None = None
        for raw in text.splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            if raw.startswith("  - ") and cur_key is not None:
                result.setdefault(cur_key, [])
                if isinstance(result[cur_key], list):
                    val = raw[4:].strip()
                    try:
                        result[cur_key].append(json.loads(val))
                    except ValueError:
                        result[cur_key].append(val.strip("\"'"))
                continue
            if raw.startswith("  ") and ":" in raw and cur_key is not None:
                sub_k, sub_v = raw.strip().split(":", 1)
                if not isinstance(result.get(cur_key), dict):
                    result[cur_key] = {}
                try:
                    result[cur_key][sub_k.strip()] = json.loads(sub_v.strip())
                except ValueError:
                    result[cur_key][sub_k.strip()] = sub_v.strip().strip("\"'")
                continue
            if ":" in raw:
                k, v = raw.split(":", 1)
                cur_key = k.strip()
                vs = v.strip()
                if not vs or vs == "[]":
                    result[cur_key] = []
                elif vs == "{}":
                    result[cur_key] = {}
                else:
                    try:
                        result[cur_key] = json.loads(vs)
                    except ValueError:
                        result[cur_key] = vs.strip("\"'")
        return result
def save_skill_override(
    project: Path,
    slug: str,
    *,
    rules: list[str] | tuple[str, ...] = (),
    notes: str = "",
    params: dict[str, Any] | None = None,
    references: list[str] | tuple[str, ...] = (),
    base_skill_path: Path | None = None,
    merge_existing: bool = True,
) -> dict[str, Any]:
    root = Path(project).resolve()
    clean = str(slug or "").strip().casefold()
    path = override_path(root, clean)
    existing = load_skill_override(root, clean) if (merge_existing and path.is_file()) else None
    merged_rules: list[str] = list((existing or {}).get("append_rules") or [])
    for rule in rules:
        r = str(rule or "").strip()
        if r and r not in merged_rules:
            merged_rules.append(r)
    merged_refs: list[str] = list((existing or {}).get("extra_references") or [])
    for ref in references:
        rf = str(ref or "").strip()
        if rf and rf not in merged_refs:
            merged_refs.append(rf)
    merged_params: dict[str, Any] = dict((existing or {}).get("params") or {})
    if params:
        merged_params.update(params)
    merged_notes = str(notes).strip() if str(notes or "").strip() else str((existing or {}).get("notes") or "")
    skill_file = base_skill_path or resolve_base_skill_path(root, clean)
    base_sha = compute_skill_sha256(skill_file)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "slug": clean,
        "base_skill_sha256": base_sha,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "append_rules": merged_rules,
        "params": merged_params,
        "extra_references": merged_refs,
        "notes": merged_notes,
    }
    validate_override_payload(clean, payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(_dump_yaml(payload), encoding="utf-8")
    os.replace(tmp, path)
    return {
        **payload,
        "override_path": path.as_posix(),
        "drifted": False,
    }
def load_skill_override(
    project: Path,
    slug: str,
    *,
    current_base_sha256: str = "",
) -> dict[str, Any] | None:
    root = Path(project).resolve()
    clean = str(slug or "").strip().casefold()
    if not _SLUG_RE.fullmatch(clean):
        return None
    path = overrides_dir(root) / f"{clean}.yaml"
    if not path.is_file() or path.is_symlink():
        return None
    data = _load_yaml(path.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(data, dict) or not data:
        return None
    validate_override_payload(clean, data)
    recorded_sha = str(data.get("base_skill_sha256") or "").strip()
    live_sha = current_base_sha256 or compute_skill_sha256(resolve_base_skill_path(root, clean))
    drifted = bool(recorded_sha and live_sha and recorded_sha != live_sha)
    out = dict(data)
    out["slug"] = clean
    out["override_path"] = path.as_posix()
    out["drifted"] = drifted
    if drifted:
        out["recorded_base_sha256"] = recorded_sha
        out["current_base_sha256"] = live_sha
        out["drift_reason"] = "base_skill_sha256 changed since override was authored"
    return out
def list_skill_overrides(project: Path) -> dict[str, dict[str, Any]]:
    root = Path(project).resolve()
    folder = overrides_dir(root)
    if not folder.is_dir():
        return {}
    items: dict[str, dict[str, Any]] = {}
    for p in sorted(folder.glob("*.yaml")):
        if p.is_symlink() or p.name.startswith("."):
            continue
        loaded = load_skill_override(root, p.stem)
        if loaded is not None:
            items[p.stem] = loaded
    return items
def _parse_kv_params(items: list[str]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--param must be key=value, got {item!r}")
        k, v = item.split("=", 1)
        ks = k.strip()
        vs = v.strip()
        if vs.casefold() in {"true", "false"}:
            parsed[ks] = vs.casefold() == "true"
        else:
            try:
                parsed[ks] = int(vs)
            except ValueError:
                parsed[ks] = vs
    return parsed
def main_dsl(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help", "help"}:
        print("usage: tool.py dsl override-skill <slug> [--rule TEXT] [--note TEXT] [--param k=v] [--ref PATH] [--show] [--remove] [--project DIR] [--json]")
        return 0
    sub = args[0]
    if sub != "override-skill":
        print(f"unknown dsl subcommand: {sub}", file=sys.stderr)
        return 2
    p = argparse.ArgumentParser(prog="tool.py dsl override-skill")
    p.add_argument("slug")
    p.add_argument("--project", type=Path, default=None)
    p.add_argument("--rule", action="append", default=[])
    p.add_argument("--note", default="")
    p.add_argument("--param", action="append", default=[])
    p.add_argument("--ref", action="append", default=[])
    p.add_argument("--show", action="store_true")
    p.add_argument("--remove", action="store_true")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--json", action="store_true")
    ns = p.parse_args(args[1:])
    root = _repo_or_project_root(ns.project)
    if ns.remove:
        path = override_path(root, ns.slug)
        removed = False
        if path.is_file():
            path.unlink()
            removed = True
        payload = {"ok": True, "slug": ns.slug, "removed": removed, "override_path": path.as_posix()}
        print(json.dumps(payload, indent=2) if ns.json else f"removed={removed} ({path})")
        return 0
    if ns.show and not (ns.rule or ns.note or ns.param or ns.ref):
        loaded = load_skill_override(root, ns.slug)
        if loaded is None:
            print(json.dumps({"ok": False, "slug": ns.slug, "found": False}) if ns.json else f"no override for {ns.slug}")
            return 1
        print(json.dumps({"ok": True, **loaded}, indent=2) if ns.json else _dump_yaml(loaded))
        return 0
    try:
        saved = save_skill_override(
            root,
            ns.slug,
            rules=ns.rule,
            notes=ns.note,
            params=_parse_kv_params(ns.param),
            references=ns.ref,
            merge_existing=not ns.replace,
        )
    except (ValueError, CoreInvariantError) as exc:
        if ns.json:
            print(json.dumps({"ok": False, "slug": ns.slug, "error": str(exc)}))
        else:
            print(str(exc), file=sys.stderr)
        return 2
    if ns.json:
        print(json.dumps({"ok": True, **saved}, indent=2))
    else:
        print(f"saved override for {saved['slug']} -> {saved['override_path']}")
    return 0
if __name__ == "__main__":
    raise SystemExit(main_dsl())
