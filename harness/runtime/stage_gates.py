#!/usr/bin/env python3
"""Stage gates (harness/references/stage-gates.md): validate F [--coverage] | scan [ROOT] | audit [ROOT] [--strict] [--json] | run F [--cwd D] [--ack G]."""
import argparse
import json
import math
import os
import re
import shlex
import subprocess  # nosec B404 - argv list, never shell=True
import sys
import time
from pathlib import Path
SCHEMA = "chaos-engine/stage-gates/v1"
LAYERS = ("input", "static", "unit", "smoke", "metric", "review", "final")
EARLY = LAYERS[:4]
_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]*\Z")
_L = lambda v: v if isinstance(v, list) else []  # noqa: E731
_D = lambda v: v if isinstance(v, dict) else {}  # noqa: E731
def _is_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ID.fullmatch(value))
def events(spec):
    ev = []
    for st in map(_D, _L(spec.get("stages"))):
        gs = [g for g in _L(st.get("gates")) if isinstance(g, dict)]
        ev += [("gate", st.get("id"), g) for g in gs if g.get("when") == "before"] + [("stage", st.get("id"), {})]
        ev += [("gate", st.get("id"), g) for g in gs if g.get("when") != "before"]
    return ev + [("gate", "final", g) for g in _L(_D(spec.get("final_gate")).get("gates")) if isinstance(g, dict)]
def validate(spec):
    if not isinstance(spec, dict):
        return ["SG001 spec: must be a JSON object"]
    out = []
    bad = lambda c, w, m: out.append(f"{c} {w}: {m}")  # noqa: E731
    if spec.get("schema") != SCHEMA or not _is_id(spec.get("workflow")) or spec.get("work_type") not in ("code", "media", "docs", "web", "data", "other"):
        bad("SG001", "header", "schema, slug workflow id and work_type (code|media|docs|web|data|other)")
    raw_risks = _L(spec.get("risks"))
    if any(not isinstance(r, dict) for r in raw_risks):
        bad("SG001", "risks", "each risk must be a JSON object")
    risks = {}
    for r in (item for item in raw_risks if isinstance(item, dict)):
        rid, sev = r.get("id"), r.get("severity")
        if not _is_id(rid) or sev not in ("blocker", "major", "minor"):
            bad("SG001", "risks", f"bad risk {rid!r}")
        elif rid in risks:
            bad("SG011", rid, "duplicate risk")
        else:
            risks[rid] = sev
    raw_stages = _L(spec.get("stages"))
    if any(not isinstance(st, dict) for st in raw_stages):
        bad("SG001", "stages", "each stage must be a JSON object")
    stages = [st for st in raw_stages if isinstance(st, dict)]
    if not raw_risks or not raw_stages:
        bad("SG001", "spec", "declare risks and stages")
    ids = set()
    for st in stages:
        sid = st.get("id")
        if not _is_id(sid) or sid == "final" or st.get("cost") not in ("cheap", "medium", "expensive"):
            bad("SG001", repr(sid), "id (slug, not 'final') and cost cheap|medium|expensive")
        elif sid in ids:
            bad("SG011", sid, "duplicate stage id")
        if _is_id(sid):
            ids.add(sid)
        raw_gates = _L(st.get("gates"))
        if any(not isinstance(g, dict) for g in raw_gates):
            bad("SG001", str(sid), "each gate must be a JSON object")
        dict_gates = [g for g in raw_gates if isinstance(g, dict)]
        ex = st.get("exempt")
        if not dict_gates and not (st.get("cost") == "cheap" and isinstance(ex, str) and len(ex.strip()) >= 20):
            bad("SG002", sid, "no gate; only a cheap stage may exempt itself (20+ character reason)")
    raw_final = _L(_D(spec.get("final_gate")).get("gates"))
    if any(not isinstance(g, dict) for g in raw_final):
        bad("SG001", "final_gate", "each gate must be a JSON object")
    if not any(isinstance(g, dict) for g in raw_final):
        bad("SG003", "final_gate", "declare the final gate")
    ev, seen, hits = events(spec), set(), {r: [] for r in risks}
    for _, sid, g in (e for e in ev if e[0] == "gate"):
        gid, layer, raw_check, s = g.get("id"), g.get("layer"), g.get("check"), g.get("cost_s")
        w = f"{sid}.{gid}"
        if not _is_id(gid) or gid in seen:
            bad("SG011", w, "gate id missing or duplicate")
        if _is_id(gid):
            seen.add(gid)
        when = g.get("when")
        if when is not None and when not in ("before", "after"):
            bad("SG010", w, "when must be 'before' or 'after'")
        if layer not in LAYERS or (sid == "final") != (layer == "final"):
            bad("SG010", w, f"layer in {LAYERS}; 'final' only in final_gate")
        hint = g.get("fix_hint")
        if not isinstance(hint, str) or len(hint.strip()) < 10:
            bad("SG005", w, "fix_hint (10+ non-whitespace characters)")
        c = raw_check if isinstance(raw_check, dict) else {}
        cmd, manual = c.get("command"), c.get("manual")
        cmd_tokens = None
        if isinstance(cmd, str) and cmd.strip():
            try:
                cmd_tokens = shlex.split(cmd)
            except ValueError:
                cmd_tokens = None
        has_cmd = bool(cmd_tokens) and "manual" not in c
        has_manual = (
            isinstance(manual, dict)
            and "command" not in c
            and isinstance(manual.get("how"), str)
            and bool(manual["how"].strip())
            and isinstance(manual.get("evidence"), str)
            and bool(manual["evidence"].strip())
        )
        if not (has_cmd ^ has_manual):
            bad("SG013", w, "check: non-empty parseable command OR manual with non-empty how and evidence")
        if (
            not isinstance(s, (int, float))
            or isinstance(s, bool)
            or not math.isfinite(s)
            or s < 0
            or (sid != "final" and layer != "review" and s > 300)
        ):
            bad("SG006", w, "cost_s required; early gates stay finite, >= 0, and <= 300 s")
        covers = _L(g.get("covers"))
        if not covers:
            bad("SG010", w, "covers must name a risk")
        for r in covers:
            if not isinstance(r, str):
                bad("SG010", w, f"non-string risk id {r!r}")
            elif r in hits:
                hits[r].append((sid, layer))
            else:
                bad("SG010", w, f"unknown risk {r!r}")
    for st in stages:
        at = next((i for i, e in enumerate(ev) if e[:2] == ("stage", st.get("id"))), 0)
        if st.get("cost") == "expensive" and not any(e[0] == "gate" and e[2].get("layer") in EARLY for e in ev[:at]):
            bad("SG004", st.get("id"), "expensive stage needs an input/static/unit/smoke gate before it")
    for r, h in hits.items():
        if not h:
            bad("SG007", r, "no gate covers it")
        elif risks[r] == "blocker" and len({lay for _, lay in h}) < 2:
            bad("SG008", r, "blocker needs 2+ independent layers")
        if h and risks[r] != "minor" and all(s == "final" for s, _ in h):
            bad("SG009", r, "caught only by the final gate; add an earlier layer")
    return out
def coverage(spec):
    order = [_D(s).get("id") for s in _L(spec.get("stages"))] + ["final"]
    rows = {_D(r).get("id"): (_D(r).get("severity"), [], []) for r in _L(spec.get("risks")) if isinstance(r, dict) and isinstance(r.get("id"), str)}
    for _, sid, g in (e for e in events(spec) if e[0] == "gate"):
        for r in _L(g.get("covers")):
            if not isinstance(r, str) or r not in rows:
                continue
            for lst, v in ((rows[r][1], g.get("layer")), (rows[r][2], sid)):
                if v not in lst:
                    lst.append(v)
    lines = [f"# Coverage: {spec.get('workflow')}", "", "| Risk | Severity | Layers | Stages | Earliest | One layer |", "| --- | --- | --- | --- | --- | --- |"]
    for r, (sev, lay, st) in rows.items():
        lines.append(f"| {r} | {sev} | {', '.join(str(x) for x in lay) or '-'} | {', '.join(str(x) for x in st) or '-'} | {min(st, key=order.index) if st else 'NONE'} | {'YES' if len(lay) < 2 else 'no'} |")
    total = len(rows)
    early = sum(1 for _, _, st in rows.values() if any(s != "final" for s in st))
    ratio = (100.0 * early / total) if total else 0.0
    lines += ["", f"Shift-left ratio: {early}/{total} ({ratio:.0f}%) risks caught before final"]
    return "\n".join(lines) + "\n"
def run(spec, cwd=".", acked=()):
    res, gates = [], [e for e in events(spec) if e[0] == "gate"]
    for i, (_, sid, g) in enumerate(gates):
        c = _D(g.get("check"))
        manual = c.get("manual")
        if isinstance(manual, dict) and "command" not in c:
            status, out = ("pass", "") if g.get("id") in acked else ("manual", str(manual.get("how") or ""))
        else:
            cmd_str = c.get("command") if isinstance(c.get("command"), str) else ""
            try:
                argv = shlex.split(cmd_str)
                if not argv:
                    raise ValueError("empty command")
                cost_s = g.get("cost_s")
                timeout_s = max(30.0, 4.0 * float(cost_s)) if isinstance(cost_s, (int, float)) and not isinstance(cost_s, bool) else 30.0
                p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)  # nosec B603
                status, out = ("pass" if p.returncode == 0 else "fail"), (p.stdout + p.stderr)[-500:]
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                status, out = "fail", str(exc)
        res.append({"stage": sid, "gate": g.get("id"), "layer": g.get("layer"), "status": status, "output": out})
        if status != "pass":
            stop = {"stage": sid, "gate": g.get("id"), "status": status, "fix_hint": g.get("fix_hint"), "skipped": [x[2].get("id") for x in gates[i + 1:]]}
            return {"ok": False, "results": res, "stopped": stop}
    return {"ok": True, "results": res, "stopped": None}
def _scan_yaml_quotes(text: str, stop_hash: bool = False, sep: str | None = None) -> tuple[str | None, list[str]]:
    parts, buf, quote, esc, stack = [], [], None, False, []
    pairs = {"]": "[", "}": "{"}
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if esc:
            buf.append(ch)
            esc = False
        elif quote == '"' and ch == "\\":
            buf.append(ch)
            esc = True
        elif quote == "'" and ch == "'" and i + 1 < n and text[i + 1] == "'":
            buf.extend(("'", "'"))
            i += 1
        elif ch in ("'", '"'):
            if quote == ch:
                quote = None
            elif quote is None and (i == 0 or text[i - 1].isspace() or text[i - 1] in "[:,{-"):
                quote = ch
            buf.append(ch)
        elif stop_hash and ch == "#" and quote is None and (i == 0 or text[i - 1].isspace()):
            return "".join(buf).rstrip(), parts
        elif not stop_hash and quote is None and ch in "[{":
            stack.append(ch)
            buf.append(ch)
        elif not stop_hash and quote is None and ch in "]}":
            if not stack or stack.pop() != pairs[ch]:
                raise ValueError(f"mismatched closing {ch!r}")
            buf.append(ch)
        elif sep is not None and quote is None and not stack and ch == sep:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if quote is not None or stack:
        raise ValueError("unclosed quote or bracket")
    parts.append("".join(buf))
    return "".join(buf), parts
def _strip_yaml_comment(line: str) -> str:
    stripped, _ = _scan_yaml_quotes(line, stop_hash=True)
    return (stripped or "").rstrip()
def _split_top(text: str, sep: str) -> list[str]:
    _, parts = _scan_yaml_quotes(text, stop_hash=False, sep=sep)
    return parts
def _split_kv(text: str) -> tuple[str, str] | None:
    parts = _split_top(text, ":")
    for i in range(1, len(parts)):
        key = ":".join(parts[:i]).strip()
        rest = ":".join(parts[i:])
        if not rest or rest[0].isspace():
            return _unquote(key), rest.strip()
    return None
def _unquote(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] == "'":
        inner = s[1:-1].replace("''", "\x00")
        if "'" in inner:
            raise ValueError("unescaped single quote")
        return inner.replace("\x00", "'")
    if len(s) >= 2 and s[0] == s[-1] and s[0] == '"':
        decoded = json.loads(s)
        if not isinstance(decoded, str):
            raise ValueError("expected quoted string")
        return decoded
    if s and s[0] in ("'", '"'):
        raise ValueError("unclosed quote")
    return s
def _yaml_scalar(raw: str):
    s = raw.strip()
    if not s:
        return None
    if s[0] in ("'", '"'):
        return _unquote(s)
    if s[0] == "[" and s[-1] == "]":
        inner = s[1:-1].strip()
        return [] if not inner else [_yaml_scalar(p) for p in _split_top(inner, ",") if p.strip()]
    if s[0] == "{" and s[-1] == "}":
        inner = s[1:-1].strip()
        out = {}
        if not inner:
            return out
        for p in _split_top(inner, ","):
            kv = _split_kv(p.strip())
            if kv is None:
                raise ValueError(f"bad flow entry {p!r}")
            out[kv[0]] = _yaml_scalar(kv[1])
        return out
    if s[0] in "[{":
        raise ValueError("unclosed bracket")
    low = s.lower()
    if low in ("null", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+(?:[eE][+-]?\d+)?", s):
        return float(s)
    return s
def _parse_yaml_lite(text: str):
    raw_lines = text.lstrip("\ufeff").splitlines()
    tokens: list[tuple[int, str, int]] = []
    r_idx = 0
    while r_idx < len(raw_lines):
        raw = raw_lines[r_idx]
        if raw.startswith("\t") or (raw and raw[0] == " " and "\t" in raw[:len(raw) - len(raw.lstrip(" \t"))]):
            raise ValueError("tabs not supported in YAML indentation")
        indent = len(raw) - len(raw.lstrip(" "))
        cleaned = _strip_yaml_comment(raw.lstrip(" "))
        if not cleaned or (indent == 0 and cleaned in ("---", "...")):
            r_idx += 1
            continue
        tokens.append((indent, cleaned, r_idx))
        r_idx += 1
        if re.search(r"(?:^-\s*|:\s*)[|>]-?$", cleaned):
            while r_idx < len(raw_lines):
                nxt = raw_lines[r_idx]
                if nxt.strip() and (len(nxt) - len(nxt.lstrip(" "))) <= indent:
                    break
                r_idx += 1
    def read_block_scalar(idx: int, min_indent: int, chomp: str) -> tuple[str, int]:
        start_raw = (tokens[idx - 1][2] + 1) if idx > 0 else 0
        collected, base, end_raw = [], None, start_raw
        for raw_i in range(start_raw, len(raw_lines)):
            line = raw_lines[raw_i]
            if not line.strip():
                collected.append((None, ""))
                end_raw = raw_i + 1
                continue
            ind = len(line) - len(line.lstrip(" "))
            if ind <= min_indent:
                break
            base = ind if base is None else min(base, ind)
            collected.append((ind, line))
            end_raw = raw_i + 1
        while idx < len(tokens) and tokens[idx][2] < end_raw:
            idx += 1
        while collected and collected[-1][0] is None:
            collected.pop()
        rendered = [("" if ind is None else raw_line[base:]) for ind, raw_line in collected]
        return (" ".join(x.strip() or "" for x in rendered).strip() if chomp.startswith(">") else "\n".join(rendered)), idx
    def read_val(val_raw: str, idx: int, owner_indent: int, allow_same_seq: bool = False, block_indent: int | None = None):
        if val_raw in ("|", ">", "|-", ">-"):
            return read_block_scalar(idx, owner_indent if block_indent is None else block_indent, val_raw)
        if val_raw:
            return _yaml_scalar(val_raw), idx
        if idx < len(tokens):
            nxt_ind, nxt_txt, _ = tokens[idx]
            if nxt_ind > owner_indent or (allow_same_seq and nxt_ind == owner_indent and (nxt_txt == "-" or nxt_txt.startswith("- "))):
                return parse_block(idx)
        return None, idx
    def parse_block(idx: int):
        base, txt, _ = tokens[idx]
        if txt == "-" or txt.startswith("- "):
            items = []
            while idx < len(tokens) and tokens[idx][0] == base and (tokens[idx][1] == "-" or tokens[idx][1].startswith("- ")):
                line = tokens[idx][1]
                pad = len(line) - len(line[1:].lstrip(" "))
                after = line[pad:].strip()
                idx += 1
                if not after:
                    if idx < len(tokens) and tokens[idx][0] > base:
                        val, idx = parse_block(idx)
                    else:
                        val = None
                    items.append(val)
                    continue
                kv = _split_kv(after)
                if kv is None:
                    items.append(_yaml_scalar(after))
                    continue
                item_col = base + pad
                val, idx = read_val(kv[1], idx, item_col, block_indent=base)
                obj = {kv[0]: val}
                while idx < len(tokens) and tokens[idx][0] == item_col and not (tokens[idx][1] == "-" or tokens[idx][1].startswith("- ")):
                    skv = _split_kv(tokens[idx][1])
                    if skv is None:
                        raise ValueError(f"expected key: value at {tokens[idx][1]!r}")
                    idx += 1
                    obj[skv[0]], idx = read_val(skv[1], idx, item_col, allow_same_seq=True)
                items.append(obj)
            return items, idx
        mapping = {}
        while idx < len(tokens) and tokens[idx][0] == base and not (tokens[idx][1] == "-" or tokens[idx][1].startswith("- ")):
            kv = _split_kv(tokens[idx][1])
            if kv is None:
                raise ValueError(f"expected key: value at {tokens[idx][1]!r}")
            idx += 1
            mapping[kv[0]], idx = read_val(kv[1], idx, base, allow_same_seq=True)
        return mapping, idx
    if not tokens:
        return {}
    doc, end = parse_block(0)
    if end != len(tokens):
        raise ValueError(f"unexpected indentation at {tokens[end][1]!r}")
    return doc
def _iter_files(root, suffixes: tuple[str, ...], *, include_untracked: bool = False, names: tuple[str, ...] | None = None) -> list[str]:
    clean_env = {k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"}}
    cmd = ["git", "-C", str(root), "ls-files"]
    if include_untracked:
        cmd += ["--cached", "--others", "--exclude-standard"]
    git = subprocess.run(cmd, env=clean_env, capture_output=True, text=True, check=False)  # nosec B603
    root_p = Path(root)
    root_res = root_p.resolve(strict=False)
    if git.returncode == 0:
        cand = [n for n in git.stdout.split("\n") if n]
    else:
        skip = {".git", ".chaos-engine-state", "__pycache__", "node_modules", ".venv"}
        cand = [
            str(q.relative_to(root_p))
            for q in root_p.rglob("*")
            if not (set(q.relative_to(root_p).parts[:-1]) & skip)
        ]
    out = []
    for n in sorted(dict.fromkeys(cand)):
        p = root_p / n
        try:
            if not p.is_file() or not p.resolve().is_relative_to(root_res):
                continue
        except OSError:
            continue
        if names is not None and p.name not in names:
            continue
        if suffixes and not n.endswith(suffixes):
            continue
        out.append(n)
    return out
def scan(root):
    out = []
    root_p = Path(root)
    for n in _iter_files(root, (".stage-gates.json",)):
        try:
            out += [f"{n}: {f}" for f in validate(json.loads((root_p / n).read_text(encoding="utf-8")))]
        except (OSError, ValueError) as exc:
            out.append(f"{n}: unreadable JSON: {exc}")
    return out
def audit_qa_tree(root):
    root_p = Path(root)
    if not root_p.is_dir():
        err = f"root directory not found: {root}"
        rep = {"root": str(root_p), "files": [], "stages": [], "gaps": [], "errors": [err]}
        return rep, f"# QA Audit: {root_p}\n\n## Errors\n- {err}\n\nstage gates audit: 0 files, 0 stages, 0 flagged\n"
    files = _iter_files(root_p, (".yaml", ".yml"), include_untracked=True, names=("qa.yaml", "qa.yml"))
    stages, gaps, errors = [], [], []
    for rel in files:
        try:
            doc = _parse_yaml_lite((root_p / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errors.append(f"{rel}: unreadable YAML: {exc}")
            continue
        if not isinstance(doc, dict):
            errors.append(f"{rel}: root must be a mapping")
            continue
        skill = str(doc.get("skill") or Path(rel).parent.name or rel)
        raw_items = doc.get("items")
        if not isinstance(raw_items, list):
            errors.append(f"{rel}: 'items' must be a list")
            continue
        if any(not isinstance(it, dict) for it in raw_items):
            errors.append(f"{rel}: each item must be a mapping")
            continue
        by_stage = {}
        for it in raw_items:
            st = str(it.get("stage") or "default").strip() or "default"
            kind = str(it.get("kind") or "").strip().lower()
            raw_layer = it.get("layer")
            layer = str(raw_layer).strip().lower() if isinstance(raw_layer, str) and raw_layer.strip() else (kind or "unknown")
            is_mech = (kind == "mechanical") or ((layer in EARLY or layer == "metric") and kind not in ("manual", "human", "judgment", "subjective", "review"))
            entry = by_stage.setdefault(st, {"layers": [], "mechanical_count": 0, "items": 0})
            entry["items"] += 1
            if is_mech:
                entry["mechanical_count"] += 1
            if layer not in entry["layers"]:
                entry["layers"].append(layer)
        if not by_stage:
            row = {"file": rel, "skill": skill, "stage": "(none)", "layers": [], "mechanical_count": 0, "items": 0, "flags": ["no-mechanical-item", "one-layer"]}
            stages.append(row)
            gaps.append(row)
            continue
        for st, st_data in by_stage.items():
            flags = []
            if st_data["mechanical_count"] == 0:
                flags.append("no-mechanical-item")
            if len(st_data["layers"]) < 2:
                flags.append("one-layer")
            row = {"file": rel, "skill": skill, "stage": st, **st_data, "flags": flags}
            stages.append(row)
            if flags:
                gaps.append(row)
    lines = [f"# QA Audit: {root_p}", "", "| Skill | Stage | Layers | Mechanical | Flags |", "| --- | --- | --- | --- | --- |"]
    for row in stages:
        lines.append(f"| {row['skill']} | {row['stage']} | {', '.join(row['layers']) or '-'} | {row['mechanical_count']}/{row['items']} | {', '.join(row['flags']) or 'ok'} |")
    if errors:
        lines += ["", "## Errors", *[f"- {e}" for e in errors]]
    lines += ["", f"stage gates audit: {len(files)} files, {len(stages)} stages, {len(gaps)} flagged"]
    report = {"root": str(root_p), "files": files, "stages": stages, "gaps": gaps, "errors": errors}
    return report, "\n".join(lines) + "\n"
def workflow_declaration_problems(root=None, *, workflow: str | None = None, spec_path: str | Path | None = None) -> list[str]:
    if root is not None and (not isinstance(root, (str, Path)) or "\x00" in str(root)):
        return ["stage-gates: project_root must be a valid path"]
    if spec_path is not None:
        if not isinstance(spec_path, (str, Path)) or not str(spec_path).strip() or "\x00" in str(spec_path):
            return ["stage-gates: stage_gates_spec must be a non-empty path"]
        raw = Path(spec_path)
        resolved = raw if raw.is_absolute() or not root else Path(root) / raw
        if root:
            try:
                if not resolved.resolve(strict=False).is_relative_to(Path(root).resolve(strict=False)):
                    return [f"stage-gates: spec path {spec_path} escapes project_root"]
            except (OSError, ValueError):
                return [f"stage-gates: unreadable spec path {spec_path}"]
        try:
            if not resolved.is_file():
                return [f"stage-gates: missing spec {spec_path}"]
        except (OSError, ValueError):
            return [f"stage-gates: unreadable spec path {spec_path}"]
        try:
            spec = json.loads(resolved.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return [f"stage-gates: {spec_path}: unreadable JSON: {exc}"]
        errs = validate(spec)
        if errs:
            return [f"stage-gates: {spec_path}: {m}" for m in errs]
        if workflow and spec.get("workflow") != workflow:
            return [f"stage-gates: {spec_path} declares workflow {spec.get('workflow')!r}, expected {workflow!r}"]
        return []
    if not root or not Path(root).is_dir():
        target = workflow or "scope"
        return [f"stage-gates: cannot verify {target!r} declaration without project_root"]
    root_p = Path(root)
    files = _iter_files(root_p, (".stage-gates.json",), include_untracked=True)
    if workflow:
        matched, read_errs = [], []
        for rel in files:
            try:
                spec = json.loads((root_p / rel).read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                if Path(rel).name == f"{workflow}.stage-gates.json":
                    read_errs.append(f"stage-gates: {rel}: unreadable JSON: {exc}")
                continue
            if isinstance(spec, dict) and spec.get("workflow") == workflow:
                matched.append((rel, spec))
        if read_errs and not matched:
            return read_errs
        if not matched:
            return [f"stage-gates: no valid *.stage-gates.json declaration for workflow {workflow!r}"]
        out = []
        for rel, spec in matched:
            out.extend(f"stage-gates: {rel}: {m}" for m in validate(spec))
        return out
    if not files:
        return ["stage-gates: no *.stage-gates.json declaration found"]
    out = []
    for rel in files:
        try:
            spec = json.loads((root_p / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            out.append(f"stage-gates: {rel}: unreadable JSON: {exc}")
            continue
        out.extend(f"stage-gates: {rel}: {m}" for m in validate(spec))
    return out
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("scan").add_argument("root", nargs="?", default=str(Path(__file__).resolve().parents[2]))
    p_aud = sub.add_parser("audit")
    p_aud.add_argument("root", nargs="?", default=".")
    p_aud.add_argument("--strict", action="store_true")
    p_aud.add_argument("--json", action="store_true", dest="as_json")
    p_val = sub.add_parser("validate")
    p_val.add_argument("spec")
    p_val.add_argument("--coverage", action="store_true")
    p_run = sub.add_parser("run")
    p_run.add_argument("spec")
    p_run.add_argument("--cwd", default=".")
    p_run.add_argument("--ack", action="append", default=[])
    p_run.add_argument("--log-dir", default=".chaos-engine-state/logs")
    a = ap.parse_args(argv)
    if a.cmd == "scan":
        bad = scan(a.root)
        if bad:
            print("\n".join(bad), file=sys.stderr)
        print(f"stage gates: {'FAIL' if bad else 'pass'} ({len(bad)} findings)")
        return int(bool(bad))
    if a.cmd == "audit":
        rep, text = audit_qa_tree(a.root)
        print(json.dumps(rep, indent=2) if a.as_json else text, end="" if not a.as_json else "\n")
        return 1 if rep["errors"] or (a.strict and rep["gaps"]) else 0
    try:
        spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"{a.spec}: unreadable JSON: {exc}", file=sys.stderr)
        return 1
    bad = validate(spec)
    if bad:
        print("\n".join(bad), file=sys.stderr)
        return 1
    if a.cmd == "validate":
        print(coverage(spec) if a.coverage else "stage gates: pass")
        return 0
    rep = run(spec, a.cwd, set(a.ack))
    log_dir = Path(a.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    wf = spec["workflow"]
    (log_dir / f"stage-gates-{wf}-{time.time_ns()}.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    s = rep["stopped"]
    print(f"stage gates: pass ({len(rep['results'])} gates)" if not s else f"stage gates: STOP at stage {s['stage']}, gate {s['gate']} ({s['status']}). Fix: {s['fix_hint']}", file=sys.stderr if s else sys.stdout)
    return 0 if not s else 3 if s["status"] == "manual" else 2
if __name__ == "__main__":
    sys.exit(main())
