#!/usr/bin/env python3
"""Test-gated O(log K) binary-split SIZE_CAP & dead-code reducer (#1070)."""
from __future__ import annotations

import argparse, ast, difflib, json, os, re, shlex, shutil, subprocess, sys, tempfile
from collections import Counter
from pathlib import Path
from typing import NamedTuple

_CI = Path(__file__).resolve().parent
for _p in (str(_CI), str(_CI.parents[1] / "harness")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import check_repo_hygiene as crh  # noqa: E402

try:
    from runtime.user_paths import state_dir as _ce_state_dir  # noqa: E402
except ImportError:
    _ce_state_dir = None

_SKIP = ("guard_parts", "delegation_gate_parts", "golden", "__pycache__", ".git")
_LIFE = frozenset({"setUp", "tearDown", "setUpClass", "tearDownClass", "setUpModule", "tearDownModule"})
_KEEP = re.compile(r"(?i)(copyright|license|spdx|noqa|type:|coding:|#!|measured\s+census|size_cap)")
_DYN = frozenset({"eval", "exec", "globals", "locals"})
_PURE = frozenset({"frozenset", "set", "tuple", "list", "dict", "compile"})
_TOK = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\b")
_FROM = re.compile(r"^\s*from\s+(?:\.*[\w.]*\.)?([A-Za-z_][A-Za-z0-9_]*)\s+import\b", re.M)
_EXTS = frozenset({".py", ".sh", ".ps1", ".yml", ".yaml", ".json", ".toml", ".md"})
_RANK = {"dead_module": 0, "dup_test_helper": 1, "unused_private": 2, "unused_import": 3, "trailing_comment": 4, "whitespace": 5}

class Candidate(NamedTuple):
    id: str; kind: str; path: str; bytes_saved: int; action: str
    start: int = 0; end: int = 0; replacement: str = ""; reason: str = ""

def _default_report() -> Path:
    if _ce_state_dir is not None:
        return _ce_state_dir() / "hygiene-shrink-report.json"
    ov = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    base = Path(ov).expanduser() if ov else Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").expanduser() / "chaos-engine"
    return base / "hygiene-shrink-report.json"

def _read(path: Path) -> str | None:
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError): return None

def _excl(rel: str) -> bool: return any(p in _SKIP or p.endswith("_parts") for p in Path(rel).parts)
def _is_test(rel: str) -> bool: return "tests" in Path(rel).parts and rel.endswith(".py")
def _blen(s: str) -> int: return len(s.encode("utf-8"))
def assertion_count(src: str) -> int: return sum(1 for n in ast.walk(ast.parse(src)) if crh._is_assertion(n))
def test_defs(src: str) -> set[str]:
    return {n.name for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")}


def _is_pure(n: ast.AST | None) -> bool:
    if n is None or isinstance(n, ast.Constant): return True
    if isinstance(n, (ast.Tuple, ast.List, ast.Set)): return all(_is_pure(e) for e in n.elts)
    if isinstance(n, ast.Dict): return all(_is_pure(k) and _is_pure(v) for k, v in zip(n.keys, n.values))
    if isinstance(n, ast.UnaryOp): return _is_pure(n.operand)
    if isinstance(n, ast.BinOp): return _is_pure(n.left) and _is_pure(n.right)
    if isinstance(n, ast.Call):
        f = n.func
        ok = (isinstance(f, ast.Name) and f.id in _PURE) or (isinstance(f, ast.Attribute) and f.attr == "compile" and isinstance(f.value, ast.Name) and f.value.id == "re")
        return ok and all(_is_pure(a) for a in n.args) and all(_is_pure(k.value) for k in n.keywords)
    return False

def _ref_counts(tree: ast.AST) -> tuple[Counter[str], Counter[str]]:
    ids, strs, stk = Counter(), Counter(), [tree]
    while stk:
        cur = stk.pop()
        if isinstance(cur, ast.Name): ids[cur.id] += 1
        elif isinstance(cur, ast.Attribute): ids[cur.attr] += 1
        elif isinstance(cur, ast.Constant) and isinstance(cur.value, str): strs.update(_TOK.findall(cur.value))
        elif isinstance(cur, ast.arg):
            if cur.annotation is not None: stk.append(cur.annotation)
            continue
        stk.extend(ast.iter_child_nodes(cur))
    return ids, strs


def _priv_name(s: ast.stmt) -> str | None:
    if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
        n = "" if s.decorator_list else s.name
    elif isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) and _is_pure(s.value):
        n = s.targets[0].id
    elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.simple and _is_pure(s.value):
        n = s.target.id
    else:
        return None
    return n if n.startswith("_") and not n.startswith("__") and n != "_" else None


def _harvest_file(rel: str, text: str, tree: ast.Module, gtok: dict[str, set[str]], reexp: set[str], hbp: set[str], ctr: list[int]) -> list[Candidate]:
    lines, out = text.splitlines(keepends=True), []
    dyn = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _DYN for n in ast.walk(tree))
    ids, strs = _ref_counts(tree)
    is_t, name_py = _is_test(rel), Path(rel).name
    in_hbp = is_t and name_py in hbp

    def add(kind: str, saved: int, lo: int, hi: int, rep: str, reason: str) -> None:
        if saved > 0:
            ctr[0] += 1
            out.append(Candidate(f"{kind[:3]}-{ctr[0]}", kind, rel, saved, "edit_lines", lo, hi, rep, reason))

    if name_py != "__init__.py" and not dyn:
        imps = [s for s in tree.body if isinstance(s, (ast.Import, ast.ImportFrom))]
        if Path(rel).stem not in reexp:
            sb = Counter(a.asname or a.name.split(".", 1)[0] for s in imps for a in s.names)
            for s in imps:
                if (isinstance(s, ast.ImportFrom) and s.module == "__future__") or any(a.name == "*" for a in s.names):
                    continue
                lo, hi = s.lineno, s.end_lineno or s.lineno
                if any(o is not s and getattr(o, "lineno", 0) <= hi and (getattr(o, "end_lineno", 0) or getattr(o, "lineno", 0)) >= lo for o in tree.body):
                    continue
                seg = "".join(lines[lo - 1 : hi])
                if "#" in seg or "noqa" in seg.lower():
                    continue
                keep, drop = [], []
                for a in s.names:
                    b = a.asname or a.name.split(".", 1)[0]
                    (drop.append(b) if b not in ids and b not in strs and sb[b] == 1 else keep.append(f"{a.name} as {a.asname}" if a.asname else a.name))
                if drop:
                    eol = "\r\n" if seg.endswith("\r\n") else "\n"
                    rep = "" if not keep else (f"import {', '.join(keep)}{eol}" if isinstance(s, ast.Import) else f"from {'.' * s.level}{s.module or ''} import {', '.join(keep)}{eol}")
                    add("unused_import", _blen(seg) - _blen(rep), lo, hi, rep, f"unused {','.join(drop)}")
        if "hooks" not in Path(rel).parts:
            pc = Counter(n for s in tree.body if (n := _priv_name(s)))
            for s in tree.body:
                nm = _priv_name(s)
                if not nm or pc[nm] != 1 or any(f != rel for f in gtok.get(nm, ())):
                    continue
                si, ss = _ref_counts(s)
                if ids[nm] <= si[nm] and strs[nm] <= ss[nm] and not (is_t and any(crh._is_assertion(n) for n in ast.walk(s))):
                    lo, hi = s.lineno, s.end_lineno or s.lineno
                    if any(o is not s and getattr(o, "lineno", 0) <= hi and (getattr(o, "end_lineno", 0) or getattr(o, "lineno", 0)) >= lo for o in tree.body):
                        continue
                    add("dup_test_helper" if in_hbp else "unused_private", _blen("".join(lines[lo - 1 : hi])), lo, hi, "", f"unreachable {nm}")

    if in_hbp and not dyn:
        seen_fn: dict[str, ast.FunctionDef] = {}
        for s in tree.body:
            if not isinstance(s, ast.FunctionDef) or s.decorator_list or s.name.startswith("test_") or s.name in _LIFE:
                continue
            key = ast.dump(ast.FunctionDef(name="_", args=s.args, body=s.body, decorator_list=[], returns=s.returns, type_comment=s.type_comment, lineno=1, col_offset=0), include_attributes=False)
            if key not in seen_fn:
                seen_fn[key] = s
                continue
            if any(crh._is_assertion(n) for n in ast.walk(s)) or any(f != rel for f in gtok.get(s.name, ())):
                continue
            si, ss = _ref_counts(s)
            if strs[s.name] > ss[s.name] or any(isinstance(n, ast.Attribute) and n.attr == s.name for n in ast.walk(tree)):
                continue
            lo, hi = s.lineno, s.end_lineno or s.lineno
            if ids[s.name] <= si[s.name]:
                add("dup_test_helper", _blen("".join(lines[lo - 1 : hi])), lo, hi, "", f"dup of {seen_fn[key].name}")
            else:
                tgt = seen_fn[key].name
                bad_scope = any(isinstance(n, ast.Name) and n.id == s.name for n in ast.walk(seen_fn[key]))
                if not bad_scope:
                    for n in ast.walk(tree):
                        if n is s:
                            continue
                        if isinstance(n, ast.Name) and n.id in {s.name, tgt} and isinstance(n.ctx, (ast.Store, ast.Del)):
                            bad_scope = True; break
                        if isinstance(n, ast.arg) and n.arg in {s.name, tgt}:
                            bad_scope = True; break
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n is not seen_fn[key] and n.name in {s.name, tgt}:
                            bad_scope = True; break
                        if isinstance(n, ast.alias) and (n.asname or n.name.split(".", 1)[0]) in {s.name, tgt}:
                            bad_scope = True; break
                        if isinstance(n, ast.ExceptHandler) and n.name in {s.name, tgt}:
                            bad_scope = True; break
                        if isinstance(n, ast.Name) and n.id == s.name and isinstance(n.ctx, ast.Load) and n.end_col_offset is None:
                            bad_scope = True; break
                if not bad_scope:
                    hits = sorted(((n.lineno, n.col_offset, n.end_col_offset) for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == s.name and isinstance(n.ctx, ast.Load) and not (lo <= n.lineno <= hi)), reverse=True)
                    if hits:
                        lb = list(lines)
                        for rln, c0, c1 in hits:
                            raw = lb[rln - 1].encode("utf-8")
                            lb[rln - 1] = (raw[:c0] + tgt.encode("utf-8") + raw[c1:]).decode("utf-8")
                        upd = "".join(lb[: lo - 1] + lb[hi:])
                        add("dup_test_helper", _blen(text) - _blen(upd), 1, len(lines), upd, f"dedupe {s.name}->{tgt}")

    locked = {i for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and (e := getattr(n, "end_lineno", 0)) > (st := getattr(n, "lineno", 0)) for i in range(st, e + 1)}
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1
    c0 = end
    while c0 > 0 and lines[c0 - 1].lstrip().startswith("#") and c0 not in locked and not _KEEP.search(lines[c0 - 1]):
        c0 -= 1
    if 0 < c0 < end:
        add("trailing_comment", _blen("".join(lines[c0:end])), c0 + 1, end, "", "stale trailing comment")
    elif text:
        buf, run = [], 0
        for i, ln in enumerate(lines, 1):
            if i in locked:
                buf.append(ln)
                run = 0
                continue
            nl = "\r\n" if ln.endswith("\r\n") else ("\n" if ln.endswith("\n") else "")
            st = (ln[:-len(nl)] if nl else ln).rstrip(" \t")
            if not st:
                run += 1
                if run <= 2:
                    buf.append(nl or "\n")
            else:
                run = 0
                buf.append(st + nl)
        while len(buf) >= 2 and not buf[-1].strip() and not buf[-2].strip():
            buf.pop()
        nt = "".join(buf)
        if nt != text:
            add("whitespace", _blen(text) - _blen(nt), 1, len(lines), nt, "redundant whitespace")
    return out


def _dedupe(cands: list[Candidate]) -> list[Candidate]:
    dels = {c.path for c in cands if c.action == "delete_file"}
    spans: dict[str, list[tuple[int, int]]] = {}
    out: list[Candidate] = []
    for c in sorted(cands, key=lambda x: (-x.bytes_saved, _RANK.get(x.kind, 9), x.path, x.start)):
        if c.action != "delete_file" and c.path in dels:
            continue
        if c.action == "edit_lines":
            used = spans.setdefault(c.path, [])
            if any(not (c.end < a or c.start > b) for a, b in used):
                continue
            used.append((c.start, c.end))
        out.append(c)
    return out


def harvest_candidates(root: Path) -> list[Candidate]:
    root, ctr, cands = Path(root), [0], []
    for rel in crh.dead_modules(root):
        p = root / rel
        if p.is_file() and not _excl(rel):
            ctr[0] += 1
            cands.append(Candidate(f"dea-{ctr[0]}", "dead_module", rel, p.stat().st_size, "delete_file", reason="dead_modules"))
    gtok: dict[str, set[str]] = {}
    reexp: set[str] = set()
    pys: dict[str, tuple[str, ast.Module]] = {}
    for rel in crh._census_paths(root):
        p = root / rel
        if not p.is_file() or p.suffix not in _EXTS or (txt := _read(p)) is None:
            continue
        for t in _TOK.findall(txt):
            if t.startswith("_") and not t.startswith("__"):
                gtok.setdefault(t, set()).add(rel)
        if p.suffix == ".py":
            if not _excl(rel) and not any(crh.GENERATED_MARKER in ln for ln in txt.splitlines()[:2]):
                try:
                    t = ast.parse(txt, filename=rel)
                    pys[rel] = (txt, t)
                    for n in ast.walk(t):
                        if isinstance(n, ast.ImportFrom):
                            if n.module:
                                reexp.add(n.module.rsplit(".", 1)[-1])
                            for a in n.names:
                                if a.name != "*":
                                    reexp.add(a.name)
                except SyntaxError:
                    reexp.update(_FROM.findall(txt))
                    continue
            else:
                reexp.update(_FROM.findall(txt))
    hbp = {str(x["file"]) for x in crh.duplicate_test_stem_findings(root).get("high_boilerplate", [])}
    for rel, (txt, tree) in sorted(pys.items()):
        cands.extend(_harvest_file(rel, txt, tree, gtok, reexp, hbp, ctr))
    return _dedupe(cands)


def _render(orig: str, edits: list[Candidate]) -> str:
    lines = orig.splitlines(keepends=True)
    for e in sorted(edits, key=lambda c: (c.start, c.end), reverse=True):
        lines[e.start - 1 : e.end] = e.replacement.splitlines(keepends=True) if e.replacement else []
    return "".join(lines)


def validate_edits(root: Path, cands: list[Candidate]) -> tuple[list[Candidate], list[dict[str, object]]]:
    by_f: dict[str, list[Candidate]] = {}
    valid, rej = [], []
    for c in cands:
        if c.action == "delete_file":
            (rej.append({**c._asdict(), "reason": "refuse_delete_test"}) if _is_test(c.path) else valid.append(c))
        else:
            by_f.setdefault(c.path, []).append(c)
    for rel, edits in sorted(by_f.items()):
        if (orig := _read(root / rel)) is None:
            rej.extend({**c._asdict(), "reason": "unreadable"} for c in edits)
            continue
        oa, ot = (assertion_count(orig), test_defs(orig)) if _is_test(rel) else (0, set())
        for c in edits:
            ren = _render(orig, [c])
            try:
                ast.parse(ren, filename=rel)
            except SyntaxError:
                rej.append({**c._asdict(), "reason": "syntax_error"})
                continue
            if _is_test(rel) and (assertion_count(ren) != oa or test_defs(ren) != ot):
                rej.append({**c._asdict(), "reason": "test_invariant_violation"})
                continue
            valid.append(c)
    return _dedupe(valid), rej


def _materialize(root: Path, cands: list[Candidate]) -> dict[str, str | None]:
    by_f: dict[str, list[Candidate]] = {}
    out: dict[str, str | None] = {}
    for c in cands:
        if c.action == "delete_file":
            out[c.path] = None
        else:
            by_f.setdefault(c.path, []).append(c)
    for rel, edits in by_f.items():
        if rel not in out:
            ot = _read(root / rel) or ""
            nt = _render(ot, edits)
            if nt != ot:
                out[rel] = nt
    return out


def _diff_map(root: Path, changes: dict[str, str | None]) -> tuple[str, int]:
    diffs, saved = [], 0
    for rel, nt in sorted(changes.items()):
        ot = _read(root / rel) or ""
        if nt is None:
            diffs.extend(difflib.unified_diff(ot.splitlines(keepends=True), [], f"a/{rel}", "/dev/null"))
            saved += _blen(ot)
        elif nt != ot:
            diffs.extend(difflib.unified_diff(ot.splitlines(keepends=True), nt.splitlines(keepends=True), f"a/{rel}", f"b/{rel}"))
            saved += _blen(ot) - _blen(nt)
    return "".join(diffs), saved


def _safe_target(target: Path, rel: str) -> Path:
    rp = Path(rel)
    if not rp.parts or rp.drive or rp.root or rp.is_absolute() or re.match(r"^[A-Za-z]:", rel) or ".." in rp.parts:
        raise ValueError(f"unsafe relative path: {rel}")
    base = target.resolve()
    cur = base
    for part in rp.parts:
        cur = cur / part
        if cur.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(cur)):
            raise ValueError(f"refusing symlink path: {rel}")
    if not cur.resolve().is_relative_to(base):
        raise ValueError(f"path escapes root: {rel}")
    return cur


def _write_map(target: Path, mapping: dict[str, str | None]) -> None:
    for rel, content in mapping.items():
        p = _safe_target(target, rel)
        if content is None: p.unlink(missing_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("w", encoding="utf-8", newline="") as fh:
                fh.write(content)

def delta_shrink(cands: list[Candidate], test_fn, *, max_runs: int = 40, initial_runs: int = 0) -> tuple[list[Candidate], list[dict[str, object]], int]:
    """O(log K) binary-split delta debugger."""
    runs, acc, rej = initial_runs, [], []
    def bisect(items: list[Candidate]) -> None:
        nonlocal runs
        if not items: return
        if runs >= max_runs:
            rej.extend({**c._asdict(), "reason": "budget_exhausted"} for c in items)
            return
        runs += 1
        if test_fn(acc + items):
            acc.extend(items)
            return
        if len(items) == 1:
            rej.append({**items[0]._asdict(), "reason": "check_failed"})
            return
        mid = len(items) // 2
        bisect(items[:mid]); bisect(items[mid:])
    bisect(cands)
    return acc, rej, runs


def _report(root: Path, mode: str, applied: bool, ok: bool | None, before: int, saved: int, runs: int, rnds: int, acc: list[dict[str, object]], rej: list[dict[str, object]]) -> dict[str, object]:
    bk: dict[str, dict[str, int]] = {}
    for x in acc:
        s = bk.setdefault(str(x.get("kind", "unknown")), {"count": 0, "bytes": 0})
        s["count"] += 1
        s["bytes"] += int(x.get("bytes_saved", 0))
    return {"root": str(root), "mode": mode, "applied": applied, "baseline_ok": ok, "bytes_before": before, "bytes_after": before - saved, "bytes_saved": saved, "size_cap": crh.SIZE_CAP, "size_cap_slack_before": crh.SIZE_CAP - before, "new_size_cap_slack": crh.SIZE_CAP - (before - saved), "deleted_assertions": 0, "runs": runs, "rounds": rnds, "by_kind": dict(sorted(bk.items())), "accepted_cuts": acc, "rejected_cuts": rej}


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(k, None)
    return env


def _split_cmd(cmd: str) -> list[str]:
    if os.name != "nt":
        return shlex.split(cmd, posix=True)
    return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in shlex.split(cmd, posix=False)]


def run_shrink(root: Path, *, dry_run: bool = False, apply: bool = False, max_runs: int = 40, rounds: int = 4, check_cmd: str | None = None, report_path: Path | None = None, patch_path: Path | None = None) -> tuple[int, dict[str, object]]:
    root = Path(root).resolve()
    before = sum((root / r).stat().st_size for r in crh._census_paths(root) if (root / r).is_file())
    import importlib.util
    argv = _split_cmd(check_cmd) if check_cmd else ([sys.executable, "-m", "pytest", "-q", "tests"] if (root / "tests").is_dir() and importlib.util.find_spec("pytest") is not None else [sys.executable, "-m", "unittest", "discover", "-s", "tests"] if (root / "tests").is_dir() else [sys.executable, "-m", "compileall", "-q", "."])
    run_ok = lambda cwd: subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False).returncode == 0
    if dry_run:
        valid, rej = validate_edits(root, harvest_candidates(root))
        patch, saved = _diff_map(root, _materialize(root, valid))
        ok = run_ok(root) if check_cmd else None
        rep, code = _report(root, "dry-run", False, ok, before, saved, int(bool(check_cmd)), 1, [c._asdict() for c in valid], rej), (0 if ok is not False else 1)
    else:
        acc_all, rej_all, touched, runs, rnds, patch = [], [], set(), 0, 0, ""
        mode = "apply" if apply else "verify"
        genv = _git_env()
        try:
            top = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], env=genv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
            if Path(top.stdout.strip()).resolve() == root:
                dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], env=genv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
                if dirty.returncode != 0 or dirty.stdout.strip():
                    rep = _report(root, mode, False, False, before, 0, 0, 0, [], [{"reason": "dirty_working_tree" if dirty.returncode == 0 else "git_status_failed"}])
                    out = Path(report_path) if report_path else _default_report()
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                    return 2, rep
        except (OSError, subprocess.CalledProcessError):
            pass
        with tempfile.TemporaryDirectory(prefix="ce-hygiene-shrink-") as tmp:
            wt, is_git = Path(tmp) / "wt", False
            try:
                top = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], env=genv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
                if Path(top.stdout.strip()).resolve() == root:
                    is_git = subprocess.run(["git", "-C", str(root), "worktree", "add", "--detach", str(wt), "HEAD"], env=genv, capture_output=True, check=False).returncode == 0
            except (OSError, subprocess.CalledProcessError):
                pass
            if not is_git:
                shutil.copytree(root, wt, symlinks=True)
            try:
                runs = 1
                if not run_ok(wt):
                    rep, code = _report(root, mode, False, False, before, 0, runs, 0, [], [{"reason": "baseline_failed"}]), 1
                else:
                    for _ in range(max(rounds, 1)):
                        if runs >= max_runs:
                            break
                        valid, rej = validate_edits(wt, harvest_candidates(wt))
                        rej_all.extend(rej)
                        if not valid:
                            break
                        rnds += 1
                        origs = {c.path: _read(wt / c.path) for c in valid}
                        acc, rb, runs = delta_shrink(valid, lambda b, o=origs: (_write_map(wt, o), _write_map(wt, _materialize(wt, b)), run_ok(wt))[2], max_runs=max_runs, initial_runs=runs)
                        _write_map(wt, origs)
                        if not acc:
                            rej_all.extend(rb)
                            break
                        rc = _materialize(wt, acc)
                        _write_map(wt, rc)
                        touched.update(rc)
                        acc_all.extend(acc)
                        rej_all.extend(rb)
                    final = {rel: (_read(wt / rel) if (wt / rel).exists() else None) for rel in sorted(touched)}
                    patch, saved = _diff_map(root, final)
                    if apply and final:
                        _write_map(root, final)
                    rep, code = _report(root, mode, bool(apply and final), True, before, saved, runs, rnds, [c._asdict() for c in acc_all], rej_all), 0
            finally:
                if is_git:
                    subprocess.run(["git", "-C", str(root), "worktree", "remove", "--force", str(wt)], capture_output=True, check=False)
                if wt.exists():
                    shutil.rmtree(wt, ignore_errors=True)
                if is_git:
                    subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, check=False)
    out = Path(report_path) if report_path else _default_report()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if patch_path is not None:
        pp = Path(patch_path)
        pp.parent.mkdir(parents=True, exist_ok=True)
        with pp.open("w", encoding="utf-8", newline="") as fh:
            fh.write(patch)
    return code, rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    for flag, kw in (("--root", {"type": Path, "default": Path.cwd()}), ("--dry-run", {"action": "store_true"}), ("--apply", {"action": "store_true"}), ("--max-runs", {"type": int, "default": 40}), ("--rounds", {"type": int, "default": 4}), ("--check-cmd", {"default": None}), ("--report", {"type": Path, "default": None}), ("--patch", {"type": Path, "default": None})):
        ap.add_argument(flag, **kw)
    a = ap.parse_args(argv)
    code, r = run_shrink(a.root, dry_run=a.dry_run, apply=a.apply, max_runs=a.max_runs, rounds=a.rounds, check_cmd=a.check_cmd, report_path=a.report, patch_path=a.patch)
    print(f"mode={r['mode']} bytes_before={r['bytes_before']} bytes_after={r['bytes_after']} bytes_saved={r['bytes_saved']} new_size_cap_slack={r['new_size_cap_slack']} accepted={len(r['accepted_cuts'])} rejected={len(r['rejected_cuts'])} deleted_assertions={r['deleted_assertions']} runs={r['runs']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
