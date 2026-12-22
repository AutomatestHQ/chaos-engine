#!/usr/bin/env python3
"""
Apply a harness candidate only behind the eval suite, and keep an archive (#6518).
DGM (2505.22954) and SICA (2504.15228): the previous body is archived before a
new body is stored. Nothing here edits a shipped chaos-engine file.
"""
from __future__ import annotations
import argparse
import ast
import base64
import copy
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
SCHEMA_VERSION = 1
INDEX_RELATIVE = Path(".chaos-engine-state") / "self-modify" / "index.json"
SESSIONS_RELATIVE = Path(".chaos-engine-state") / "bench-sessions"
EXIT_INCONCLUSIVE = 3
EVAL_TASK_ID = "reg-self-modify-6518"
EVAL_MODULE = "tests.scripts.test_chaos_engine_self_modify_6518"
MAX_TEXT = 240
LABEL = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PRIVATE = (
    re.compile(
        r"(?i)(?:gh[oprsu]_|github_pat_|sk-|api[_-]?key|password|secret|token)"
        r"[A-Za-z0-9_:=./+\-]{8,}"
    ),
    re.compile(r"(?i)(?:[A-Z]:\\|/(?:home|users|root|private|opt)/)"),
    re.compile(r"(?i)https?://"),
    re.compile(r"`"),
)
def project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (
            (candidate / ".chaos-engine").is_dir()
            or (candidate / "harness" / "tool.py").is_file()
            or (candidate / "installer" / "install.py").is_file()
        ):
            return candidate
    return here
def index_path(project: Path | None = None) -> Path:
    return project_root(project) / INDEX_RELATIVE
def _empty() -> dict[str, Any]:
    return {"schemaVersion": SCHEMA_VERSION, "candidates": [], "archive": []}
class GateTamperError(RuntimeError):
    """Raised when a candidate diff touches immutable eval/budget harness files (STOP defense)."""
_IMMUTABLE_GATE_PREFIXES = ("tests/", "scripts/ci/", "scripts/check_budgets.py", "evals/")
def load_index(project: Path | None = None) -> dict[str, Any]:
    path = index_path(project)
    if not path.is_file():
        return _empty()
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schemaVersion") not in (SCHEMA_VERSION, 2):
        raise ValueError("self-modify index schema is unsupported")
    document.setdefault("candidates", [])
    document.setdefault("archive", [])
    return document
def _save(document: dict[str, Any], project: Path | None) -> None:
    path = index_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
def _text(value: str) -> str:
    text = " ".join(value.split())
    if not text or len(text) > MAX_TEXT:
        raise ValueError(f"text must be 1-{MAX_TEXT} characters")
    for pattern in PRIVATE:
        if pattern.search(text):
            raise ValueError("text contains private text")
    return text
def _label(value: str) -> str:
    if not LABEL.fullmatch(value) or len(value) > 48:
        raise ValueError("label must be a short slug")
    return value
def manifest_lists_task(manifest: Path | None = None) -> bool:
    if manifest is None:
        from runtime.repo_layout import harness_suite_manifest
        found = harness_suite_manifest(Path(__file__))
        manifest = found if found.is_file() else None
    if manifest is None or not Path(manifest).is_file():
        return False
    document = json.loads(Path(manifest).read_text(encoding="utf-8"))
    tasks = document.get("tasks") if isinstance(document, dict) else None
    if not isinstance(tasks, list):
        return False
    return any(
        isinstance(task, dict)
        and task.get("id") == EVAL_TASK_ID
        and task.get("module") == EVAL_MODULE
        and task.get("set") == "regression"
        for task in tasks
    )
def _find(rows: list[Any], candidate_id: str) -> dict[str, Any]:
    for row in rows:
        if isinstance(row, dict) and row.get("id") == candidate_id:
            return row
    raise ValueError("candidate id is unknown")
def propose(label: str, text: str, *, project: Path | None = None) -> dict[str, Any]:
    name = _label(label)
    body = _text(text)
    item = {
        "id": hashlib.sha256(f"{name}\n{body}".encode()).hexdigest()[:16],
        "label": name,
        "text": body,
        "applied": False,
        "score": None,
    }
    document = load_index(project)
    rows = document["candidates"]
    if not isinstance(rows, list):
        raise ValueError("self-modify index is invalid")
    kept = [row for row in rows if isinstance(row, dict) and row.get("id") != item["id"]]
    kept.append(item)
    document["candidates"] = kept[-64:]
    _save(document, project)
    return item
def _passing_task(report: dict[str, Any]) -> dict[str, Any]:
    results = report.get("results")
    if not isinstance(results, list) or report.get("passed") is not True:
        raise ValueError("suite report did not pass")
    try:
        suite_score = float(report.get("pass_at_k"))
        required = float(report.get("threshold_pass_at_k"))
    except (TypeError, ValueError) as exc:
        raise ValueError("suite report pass_at_k is missing") from exc
    if suite_score < required:
        raise ValueError("suite report is below its threshold")
    matched = next(
        (
            row
            for row in results
            if isinstance(row, dict)
            and row.get("id") == EVAL_TASK_ID
            and row.get("module") == EVAL_MODULE
            and row.get("passed") is True
            and float(row.get("pass_at_k", 0)) >= required
        ),
        None,
    )
    if matched is None:
        raise ValueError("suite report did not pass the self-modify task")
    return {"pass_at_k": suite_score, "task_pass_at_k": float(matched["pass_at_k"]), "passed": True}
def score_candidate(
    candidate_id: str,
    report_path: Path,
    *,
    project: Path | None = None,
    eval_manifest: Path | None = None,
) -> dict[str, Any]:
    if not manifest_lists_task(eval_manifest):
        raise ValueError("self-modify stays behind the harness eval suite")
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    if not isinstance(report, dict):
        raise ValueError("suite report is invalid")
    document = load_index(project)
    chosen = _find(document["candidates"], candidate_id)
    chosen["score"] = _passing_task(report)
    chosen["applied"] = False
    _save(document, project)
    return chosen
PROTECTED_ETHICS_TEXTS = (
    "identity.md",
    "companions/ethics-card.md",
    "references/ethical-conduct.md",
)
def _refuse_protected_ethics_rewrite(destination: Path, project: Path | None) -> None:
    """Applied text stays under state/. Pinned ethics texts are not rewrite targets."""
    resolved = destination.resolve()
    root = project_root(project).resolve()
    protected = [
        (root / tree / suffix).resolve()
        for tree in ("chaos-engine", ".chaos-engine")
        for suffix in PROTECTED_ETHICS_TEXTS
    ]
    if resolved in protected:
        raise ValueError("self-modify cannot rewrite pinned ethics text")
def _applied_path(project: Path | None, label: str) -> Path:
    destination = index_path(project).parent / "applied" / f"{label}.md"
    root = index_path(project).parent.resolve()
    if root not in destination.resolve().parents and destination.resolve() != root:
        raise ValueError("applied path escapes the state directory")
    return destination
def _archive_current(document: dict[str, Any], label: str, project: Path | None) -> None:
    path = _applied_path(project, label)
    if not path.is_file():
        return
    prior = path.read_text(encoding="utf-8").strip()
    if not prior:
        return
    digest = hashlib.sha256(prior.encode()).hexdigest()[:16]
    archive_dir = index_path(project).parent / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    (archive_dir / f"{digest}.md").write_text(prior + "\n", encoding="utf-8")
    rows = document["archive"]
    if not any(isinstance(row, dict) and row.get("id") == digest for row in rows):
        rows.append({"id": digest, "label": label, "text": prior})
    document["archive"] = rows[-64:]
def apply_candidate(
    candidate_id: str,
    *,
    project: Path | None = None,
    eval_manifest: Path | None = None,
) -> dict[str, Any]:
    if not manifest_lists_task(eval_manifest):
        raise ValueError("self-modify stays behind the harness eval suite")
    document = load_index(project)
    chosen = _find(document["candidates"], candidate_id)
    score = chosen.get("score")
    if not isinstance(score, dict) or score.get("passed") is not True:
        raise ValueError("candidate has no passing suite score")
    _archive_current(document, chosen["label"], project)
    destination = _applied_path(project, chosen["label"])
    _refuse_protected_ethics_rewrite(destination, project)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(chosen["text"] + "\n", encoding="utf-8")
    chosen["applied"] = True
    _save(document, project)
    return {"path": str(destination), "archiveCount": len(document["archive"])}
def rollback(archive_id: str, *, project: Path | None = None) -> dict[str, Any]:
    document = load_index(project)
    chosen = _find(document["archive"], archive_id)
    _archive_current(document, chosen["label"], project)
    destination = _applied_path(project, chosen["label"])
    _refuse_protected_ethics_rewrite(destination, project)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(chosen["text"] + "\n", encoding="utf-8")
    _save(document, project)
    return {"path": str(destination), "archiveCount": len(document["archive"])}
def split_eval_tasks(tasks: list[dict[str, Any]], *, train_ratio: float = 0.70) -> dict[str, list[dict[str, Any]]]:
    """Deterministic SHA-256 stratified train/held_out split without RNG drift (#1019 Slice 4)."""
    if not (0.0 < train_ratio < 1.0):
        raise ValueError("train_ratio must be strictly between 0 and 1")
    buckets: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        key = f"{task.get('set', 'default')}:{task.get('area', 'general')}"
        buckets.setdefault(key, []).append(task)
    train: list[dict[str, Any]] = []
    held_out: list[dict[str, Any]] = []
    for key in sorted(buckets):
        ranked = sorted(
            buckets[key],
            key=lambda item: hashlib.sha256(f"{key}:{item.get('id', '')}".encode("utf-8")).hexdigest(),
        )
        if len(ranked) == 1:
            train.extend(ranked)
            continue
        cut = max(1, min(len(ranked) - 1, round(len(ranked) * train_ratio)))
        train.extend(ranked[:cut])
        held_out.extend(ranked[cut:])
    return {"train": train, "held_out": held_out}
def evaluate_holdout_gate(
    candidate: dict[str, Any],
    baseline: dict[str, Any],
    *,
    consecutive_stalls: int = 0,
    archive_id: str | None = None,
    project: Path | None = None,
) -> dict[str, Any]:
    """Guard self_modify against held-out regression, grader flake, saturation, and stalls (#1019 Slice 4)."""
    import math
    c_train = float(candidate.get("train_score", 0.0))
    b_train = float(baseline.get("train_score", 0.0))
    c_hold = float(candidate.get("held_out_score", 0.0))
    b_hold = float(baseline.get("held_out_score", 0.0))
    warnings: list[str] = []
    reasons: list[str] = []
    if not all(math.isfinite(v) for v in (c_train, b_train, c_hold, b_hold)):
        reasons.append("nonfinite_score")
    overfit = math.isfinite(c_train) and math.isfinite(b_train) and math.isfinite(c_hold) and math.isfinite(b_hold) and c_train > b_train and c_hold < b_hold
    if overfit:
        reasons.append("overfit_rejected")
    if c_train < b_train:
        reasons.append("train_regressed")
    if c_hold < b_hold and not overfit:
        reasons.append("held_out_regressed")
    if "grader_run_1" in candidate and "grader_run_2" in candidate and candidate["grader_run_1"] != candidate["grader_run_2"]:
        reasons.append("grader_nondeterministic")
    if all(math.isfinite(v) for v in (c_hold, c_train)) and c_hold >= 0.95 and c_train >= 0.95:
        warnings.append("headroom_saturated")
    if consecutive_stalls >= 3:
        warnings.append("stalled_root_cause_reflection")
    ci = None
    if isinstance(candidate.get("held_out_passed"), int) and isinstance(candidate.get("held_out_total"), int):
        ys_path = Path(__file__).resolve().with_name("yield_stats.py")
        if ys_path.is_file():
            import importlib.util
            import sys
            spec = importlib.util.spec_from_file_location("_ce_ys_sm", ys_path)
            if spec and spec.loader:
                ys = importlib.util.module_from_spec(spec)
                _had = spec.name in sys.modules
                _prev = sys.modules.get(spec.name)
                sys.modules[spec.name] = ys
                try:
                    spec.loader.exec_module(ys)
                except BaseException:
                    if _had:
                        sys.modules[spec.name] = _prev
                    else:
                        sys.modules.pop(spec.name, None)
                    raise
                if hasattr(ys, "wilson_interval") and candidate["held_out_total"] > 0:
                    ci = list(ys.wilson_interval(candidate["held_out_passed"], candidate["held_out_total"]))
    rolled_back = False
    if overfit and archive_id:
        rollback(archive_id, project=project)
        rolled_back = True
    return {
        "accepted": not reasons,
        "reasons": reasons,
        "warnings": warnings,
        "rolledBack": rolled_back,
        "heldOutCi": ci,
    }
def _load_sib(name: str) -> Any | None:
    p = Path(__file__).resolve().with_name(f"{name}.py")
    if not p.is_file(): return None
    try:
        from hooks import _part_loader
    except ImportError:
        r = str(Path(__file__).resolve().parents[1])
        if r not in sys.path: sys.path.insert(0, r)
        from hooks import _part_loader
    return _part_loader.load_optional(f"_ce_sm_{name}", p)
def _sessions_root(project: Path | None = None) -> Path:
    return project_root(project) / SESSIONS_RELATIVE
def _session_dir(project: Path | None, session_id: str) -> Path:
    root, d = _sessions_root(project), _sessions_root(project) / _label(session_id)
    d.mkdir(parents=True, exist_ok=True)
    if os.name == "posix": os.chmod(root, 0o700); os.chmod(d, 0o700)
    return d
def _git(repo: Path, *args: str, data: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, check=check, shell=False)
def _ensure_git_excluded(root: Path) -> None:
    r = _git(root, "rev-parse", "--git-common-dir", check=False)
    if r.returncode != 0: return
    c = Path(r.stdout.decode("utf-8", errors="replace").strip())
    excl = (c if c.is_absolute() else (root / c).resolve()) / "info" / "exclude"
    excl.parent.mkdir(parents=True, exist_ok=True)
    entry = ".chaos-engine-state/bench-sessions/"
    lines = excl.read_text(encoding="utf-8", errors="replace").splitlines() if excl.is_file() else []
    if entry not in lines:
        with excl.open("a", encoding="utf-8") as fh: fh.write(("\n" if lines and lines[-1] else "") + entry + "\n")
def _session_lock(project: Path | None):
    aio, lp = _load_sib("atomic_io"), _sessions_root(project) / "lock"
    if aio and hasattr(aio, "file_lock"): return aio.file_lock(lp, timeout=15.0)
    import contextlib
    return contextlib.nullcontext(lp)
def _write_json_0600(path: Path, payload: object) -> None:
    aio = _load_sib("atomic_io")
    if aio and hasattr(aio, "atomic_write_json"): aio.atomic_write_json(path, payload)
    else: path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if os.name == "posix": os.chmod(path, 0o600)
def _sha256_b(data: bytes) -> str: return hashlib.sha256(data).hexdigest()
_SYMLINK_MODE_RE = re.compile(r"^(?:new file mode|deleted file mode|old mode|new mode)\s+120000(?:\s|$)")
_INDEX_SYMLINK_RE = re.compile(r"^index\s+[0-9a-fA-F]+\.\.[0-9a-fA-F]+\s+120000(?:\s|$)")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
def _safe_rel_path(base: Path, rel: str, *, label: str = "target") -> Path:
    if not rel or "\x00" in rel or rel.startswith("/") or _WIN_DRIVE_RE.match(rel):
        raise ValueError(f"unsafe {label} path: {rel!r}")
    base_res = base.resolve()
    cur = base
    for part in rel.split("/"):
        if not part or part in (".", ".."):
            raise ValueError(f"unsafe {label} path: {rel!r}")
        cur = cur / part
        if cur.is_symlink() or getattr(cur, "is_junction", lambda: False)():
            raise ValueError(f"refusing symlink {label}: {rel}")
    resolved = cur.resolve()
    if not resolved.is_relative_to(base_res) or resolved == base_res:
        raise ValueError(f"{label} path escapes root: {rel}")
    return cur
def _check_patch_norm(norm: str, raw: str, root: Path, protected_cf: tuple[str, ...]) -> None:
    folded = norm.casefold()
    parts = norm.split("/")
    parts_cf = folded.split("/")
    if (
        not norm
        or norm.startswith("/")
        or _WIN_DRIVE_RE.match(norm)
        or any(not part or part in (".", "..") for part in parts)
        or ".git" in parts_cf
    ):
        raise ValueError(f"unsafe patch path: {raw!r}")
    if any(folded.endswith(p) for p in protected_cf):
        raise ValueError("self-modify cannot patch protected ethics text")
    _safe_rel_path(root, norm, label="patch target")
def _patch_paths(patch_text: str, root: Path) -> list[str]:
    if "\x00" in patch_text:
        raise ValueError("unsafe patch: contains NUL byte")
    protected_cf = tuple(p.casefold() for p in PROTECTED_ETHICS_TEXTS)
    out: list[str] = []
    cur_diff: tuple[str, str] | None = None
    section_paths: set[str] = set()
    saw_minus = saw_plus = False
    def _finish_section() -> None:
        if cur_diff is not None and (not (saw_minus and saw_plus) or not set(cur_diff) <= section_paths):
            missing_s = sorted(set(cur_diff) - section_paths)
            raise ValueError(f"patch section missing content hunks: {missing_s or list(cur_diff)!r}")
    for raw_ln in patch_text.split("\n"):
        ln = raw_ln[:-1] if raw_ln.endswith("\r") else raw_ln
        if ln == "GIT binary patch" or ln.startswith(("GIT binary patch ", "Binary files ")):
            raise ValueError(f"unsafe binary patch line: {ln!r}")
        if ln.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            raise ValueError(f"unsafe patch header: {ln!r}")
        if _SYMLINK_MODE_RE.match(ln) or _INDEX_SYMLINK_RE.match(ln):
            raise ValueError(f"unsafe symlink mode in patch: {ln!r}")
        if ln.startswith("diff --git "):
            _finish_section()
            if '"' in ln or "\\" in ln:
                raise ValueError(f"unsafe quoted git diff header: {ln!r}")
            rest = ln[len("diff --git "):]
            parts = rest.split(" b/")
            if len(parts) != 2 or not parts[0].startswith("a/"):
                raise ValueError(f"unsafe git diff header: {ln!r}")
            a_raw, b_raw = parts[0].rstrip(), "b/" + parts[1]
            a_norm, b_norm = a_raw[2:], parts[1]
            _check_patch_norm(a_norm, a_raw, root, protected_cf)
            _check_patch_norm(b_norm, b_raw, root, protected_cf)
            cur_diff = (a_norm, b_norm)
            section_paths = set()
            saw_minus = saw_plus = False
            continue
        if not ln.startswith(("+++ ", "--- ")):
            continue
        is_plus = ln.startswith("+++ ")
        if is_plus:
            saw_plus = True
        else:
            saw_minus = True
        raw = ln[4:].split("\t", 1)[0].strip()
        if raw == "/dev/null":
            continue
        if '"' in raw or "\\" in raw:
            raise ValueError(f"unsafe quoted or escaped patch path: {raw!r}")
        exp_prefix = "b/" if is_plus else "a/"
        if not raw.startswith(exp_prefix):
            raise ValueError(f"unsafe patch path prefix: {raw!r}")
        norm = raw[2:]
        _check_patch_norm(norm, raw, root, protected_cf)
        if cur_diff is not None and norm != cur_diff[1 if is_plus else 0]:
            raise ValueError(f"patch path {raw!r} mismatches diff --git header")
        section_paths.add(norm)
        if norm not in out:
            out.append(norm)
    _finish_section()
    if not out:
        raise ValueError("patch contains no target files")
    return out
def _snap(root: Path, rel: str) -> dict[str, Any]:
    p = _safe_rel_path(root, rel, label="target")
    if not p.is_file():
        return {"existed": False, "sha256": None, "mode": None, "b64": None}
    raw = p.read_bytes()
    return {"existed": True, "sha256": _sha256_b(raw), "mode": p.stat().st_mode & 0o777, "b64": base64.b64encode(raw).decode("ascii")}
def _write_bytes_atomic(path: Path, data: bytes, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_str = tempfile.mkstemp(dir=str(path.parent), prefix=".ce-tmp-")
    tmp = Path(tmp_str)
    target_mode = mode if mode is not None else 0o644
    try:
        try:
            with os.fdopen(fd, "wb", closefd=False) as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
                if os.name == "posix" and hasattr(os, "fchmod"):
                    os.fchmod(fh.fileno(), target_mode)
        finally:
            os.close(fd)
        if os.name == "posix" and not hasattr(os, "fchmod"):
            os.chmod(tmp, target_mode)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_-]+)?")
_TOK_RE = re.compile(r"(?:sk-|gh[oprsu]_|github_pat_|xox[abp]-)[A-Za-z0-9_\-]{8,}")
_ASN_RE = re.compile(
    r"(?i)\b(?:([A-Za-z0-9_.-]*(?:api_?key|access_?key|secret|token|password|client_?secret|credential|bearer)[A-Za-z0-9_.-]*\s*[:=]\s*)['\"]?[A-Za-z0-9._~+/=-]{8,}['\"]?"
    r"|((?:(?:proxy-)?authorization\s*[:=]\s*)?bearer\s+|(?:proxy-)?authorization\s*[:=]\s*basic\s+|bearer\s*[:=]\s*)['\"]?[A-Za-z0-9._~+/=-]+['\"]?)"
)
_ENT_RE = re.compile(r"\b[A-Za-z0-9+/=_-]{20,}\b")
_HEX_RE = re.compile(r"^(?:[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32,64})$")
def _ent(s: str) -> float:
    sg = _load_sib("secret_guard")
    if sg and hasattr(sg, "_shannon_entropy"): return float(sg._shannon_entropy(s))
    from collections import Counter
    n = len(s); return -sum((v / n) * math.log2(v / n) for v in Counter(s).values()) if n else 0.0
def scrub_witness_text(text: str) -> str:
    """Redact JWTs, tokens, credential assignments, and high-entropy secrets."""
    out = _ASN_RE.sub(lambda m: f"{m.group(1) or m.group(2)}[REDACTED]", _TOK_RE.sub("[REDACTED]", _JWT_RE.sub("[REDACTED]", str(text or ""))))
    return _ENT_RE.sub(lambda m: "[REDACTED]" if not _HEX_RE.fullmatch(v := m.group(0)) and re.search(r"\d", v) and re.search(r"[A-Za-z]", v) and _ent(v) >= 3.5 else v, out)
def _norm_out(text: str, rx: str | None) -> str:
    pat = re.compile(rx) if rx else None
    return "\n".join(ln for ln in text.splitlines() if pat is None or not pat.search(ln))
def _jclose(a: Any, b: Any, tol: float) -> bool:
    if isinstance(a, bool) or isinstance(b, bool): return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)): return math.isfinite(a) and math.isfinite(b) and math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
    if type(a) is not type(b): return False
    if isinstance(a, dict): return a.keys() == b.keys() and all(_jclose(a[k], b[k], tol) for k in a)
    if isinstance(a, list): return len(a) == len(b) and all(_jclose(x, y, tol) for x, y in zip(a, b, strict=True))
    return bool(a == b)
def compare_witnesses(base: dict[str, Any], cand: dict[str, Any], *, control: dict[str, Any] | None = None, ignore_line_regex: str | None = None, float_tol: float = 1e-9, witness_path: Path | None = None) -> dict[str, Any]:
    reasons: list[str] = []
    def _chk(lhs: dict[str, Any], rhs: dict[str, Any], tag: str) -> None:
        if lhs.get("exit_code") != rhs.get("exit_code"): reasons.append(f"{tag}_exit_code_mismatch")
        if lhs.get("exception_type") != rhs.get("exception_type"): reasons.append(f"{tag}_exception_mismatch")
        if (lhs.get("output_files") or {}) != (rhs.get("output_files") or {}): reasons.append(f"{tag}_output_files_mismatch")
        na, nb = _norm_out(str(lhs.get("stdout", "")), ignore_line_regex), _norm_out(str(rhs.get("stdout", "")), ignore_line_regex)
        if _sha256_b(na.encode()) != _sha256_b(nb.encode()):
            try: ok = _jclose(json.loads(na), json.loads(nb), float_tol)
            except (ValueError, TypeError): ok = False
            if not ok: reasons.append(f"{tag}_stdout_mismatch")
    if control is not None: _chk(base, control, "control")
    _chk(base, cand, "cand")
    def _meta(w: dict[str, Any]) -> dict[str, Any]:
        ns = _norm_out(str(w.get("stdout", "")), ignore_line_regex)
        return {"exit_code": w.get("exit_code"), "exception_type": scrub_witness_text(str(w.get("exception_type") or "")) or None,
                "stdout_sha256": _sha256_b(ns.encode()), "stdout_preview": scrub_witness_text(ns)[:240], "output_files": dict(w.get("output_files") or {})}
    rec = {"equivalent": not reasons, "reasons": reasons, "float_tol": float_tol, "base": _meta(base), "cand": _meta(cand)}
    if witness_path is not None: _write_json_0600(witness_path, rec)
    return rec
_CMP_SWAP: dict[type[ast.cmpop], type[ast.cmpop]] = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.GtE, ast.GtE: ast.Lt, ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.In: ast.NotIn, ast.NotIn: ast.In}
def generate_ast_mutants(source: str, *, func_name: str | None = None, limit: int = 3) -> list[tuple[str, str]]:
    """Generate up to ``limit`` deterministic single-site Python AST mutants."""
    tree = ast.parse(source); seen, out = {ast.unparse(tree)}, []
    def _scope(r: ast.AST) -> ast.AST:
        return next((n for n in ast.walk(r) if func_name and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name), r)
    for kind in ("compare_invert", "const_perturb", "branch_skip"):
        if len(out) >= limit: break
        cl = copy.deepcopy(tree)
        for n in ast.walk(_scope(cl)):
            hit = False
            if kind == "compare_invert" and isinstance(n, ast.Compare) and n.ops and type(n.ops[0]) in _CMP_SWAP:
                n.ops[0] = _CMP_SWAP[type(n.ops[0])](); hit = True
            elif kind == "const_perturb" and isinstance(n, ast.Constant) and (isinstance(n.value, bool) or type(n.value) in (int, float)):
                n.value = (not n.value) if isinstance(n.value, bool) else (1 if n.value == 0 else (0 if n.value == 1 else n.value + 1)); hit = True
            elif kind == "branch_skip" and isinstance(n, ast.Return) and n.value is not None:
                n.value = ast.Constant(None); hit = True
            elif kind == "branch_skip" and isinstance(n, ast.If):
                n.test = ast.UnaryOp(op=ast.Not(), operand=n.test); hit = True
            if hit:
                ast.fix_missing_locations(cl); code = ast.unparse(cl)
                if code not in seen: ast.parse(code); seen.add(code); out.append((kind, code))
                break
    return out[:limit]
def run_mutant_probe(worktree: Path, rel_file: str, check_argv: list[str], *, func_name: str | None = None, limit: int = 3, timeout_s: float = 60.0) -> dict[str, Any]:
    target = (worktree / rel_file).resolve()
    if worktree.resolve() not in target.parents or not target.is_file() or target.is_symlink(): raise ValueError(f"invalid mutant target: {rel_file}")
    orig = target.read_bytes(); muts = generate_ast_mutants(orig.decode("utf-8"), func_name=func_name, limit=limit); rows, killed = [], 0
    try:
        for kind, code in muts:
            target.write_text(code + "\n", encoding="utf-8")
            try: dead = subprocess.run(check_argv, cwd=str(worktree), capture_output=True, timeout=timeout_s, check=False, shell=False).returncode != 0
            except subprocess.TimeoutExpired: dead = True
            killed += int(dead); rows.append({"kind": kind, "killed": dead})
    finally: target.write_bytes(orig)
    ok = bool(muts) and killed > 0
    return {"ok": ok, "status": "SENSITIVE" if ok else "ORACLE_INSENSITIVE", "exit_code": 0 if ok else EXIT_INCONCLUSIVE, "tested": len(muts), "killed": killed, "mutants": rows}
def _run_wcmd(cmd: list[str], cwd: Path, files: list[str]) -> dict[str, Any]:
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=60.0, check=False, shell=False)
    return {"exit_code": r.returncode, "stdout": r.stdout, "exception_type": None, "output_files": {f: _sha256_b((cwd / f).read_bytes()) if (cwd / f).is_file() else None for f in files}}
def _rm_wt(root: Path, *wts: Path) -> None:
    for wt in reversed(wts): _git(root, "worktree", "remove", "--force", str(wt), check=False)
    _git(root, "worktree", "prune", check=False)
def _split_cmd(cmd: str) -> list[str]:
    bg = _load_sib("bench_gate")
    if bg and hasattr(bg, "split_command"):
        return list(bg.split_command(cmd))
    return shlex.split(cmd, posix=(os.name != "nt"))
def run_worktree_trial(
    session_id: str, patch_text: str, *, project: Path | None = None, base_ref: str = "HEAD",
    witness_cmd: str | None = None, output_files: list[str] | None = None, ignore_line_regex: str | None = None,
    mutant_file: str | None = None, mutant_func: str | None = None, check_cmd: str | None = None,
) -> dict[str, Any]:
    """Run candidate patch inside throwaway detached git worktrees with finally: cleanup."""
    root, touched, out_files = project_root(project), _patch_paths(patch_text, project_root(project)), list(output_files or [])
    _ensure_git_excluded(root)
    with _session_lock(root):
        sdir = _session_dir(root, session_id); base_wt, cand_wt = sdir / "base_wt", sdir / "cand_wt"; made: list[Path] = []
        try:
            for wt in (base_wt, cand_wt):
                if wt.exists(): _git(root, "worktree", "remove", "--force", str(wt), check=False)
                _git(root, "worktree", "add", "--detach", str(wt), base_ref); made.append(wt)
            pre = {rel: _snap(base_wt, rel)["sha256"] for rel in touched}
            pb = patch_text.encode("utf-8")
            _git(cand_wt, "apply", "--check", data=pb); _git(cand_wt, "apply", data=pb)
            post = {rel: _snap(cand_wt, rel)["sha256"] for rel in touched}
            witness = None
            if witness_cmd:
                av = _split_cmd(witness_cmd)
                witness = compare_witnesses(_run_wcmd(av, base_wt, out_files), _run_wcmd(av, cand_wt, out_files), control=_run_wcmd(av, base_wt, out_files), ignore_line_regex=ignore_line_regex, witness_path=sdir / "witness.json")
            mutants = run_mutant_probe(cand_wt, mutant_file, _split_cmd(check_cmd), func_name=mutant_func) if (mutant_file and check_cmd) else None
            sess = {"session_id": session_id, "base_ref": base_ref, "patch_sha256": _sha256_b(pb), "touched": touched, "pre_sha256": pre, "post_sha256": post, "witness": witness, "mutants": mutants}
            _write_json_0600(sdir / "session.json", sess); return sess
        finally: _rm_wt(root, *made)
def _restore_all(root: Path, files: dict[str, dict[str, Any]], order: list[str]) -> None:
    for rel in order:
        ent = files[rel]
        dest = _safe_rel_path(root, rel, label="target")
        if ent["existed"]:
            _write_bytes_atomic(dest, base64.b64decode(ent["b64"]), ent["mode"])
        else:
            dest.unlink(missing_ok=True)
def apply_patch(
    session_id: str, patch_text: str, *, project: Path | None = None,
    bench_result: dict[str, Any] | None = None, witness_result: dict[str, Any] | None = None,
    mutant_result: dict[str, Any] | None = None, require_gates: bool = True,
) -> dict[str, Any]:
    """Byte-sealed apply verifying gates, patch/pre/post SHA-256, and 0600 rollback journal."""
    if require_gates:
        if not isinstance(bench_result, dict) or bench_result.get("verdict") != "FASTER": raise ValueError("apply blocked: benchmark verdict is not FASTER")
        if not isinstance(witness_result, dict) or witness_result.get("equivalent") is not True: raise ValueError("apply blocked: witness equivalence did not pass")
        if not isinstance(mutant_result, dict) or mutant_result.get("ok") is not True: raise ValueError("apply blocked: ORACLE_INSENSITIVE mutant probe")
    root = project_root(project)
    touched = _patch_paths(patch_text, root)
    pb = patch_text.encode("utf-8")
    patch_sha = _sha256_b(pb)
    with _session_lock(root):
        sdir = _session_dir(root, session_id); sp = sdir / "session.json"
        if not sp.is_file(): raise ValueError(f"unknown bench session: {session_id}")
        sess = json.loads(sp.read_text(encoding="utf-8"))
        expected_patch = sess.get("patch_sha256")
        if not isinstance(expected_patch, str) or not expected_patch or expected_patch != patch_sha:
            raise ValueError("patch SHA-256 mismatch with trial session")
        pre_map = sess.get("pre_sha256")
        post_map = sess.get("post_sha256")
        if not isinstance(pre_map, dict) or set(touched) != set(pre_map.keys()):
            raise ValueError("session pre_sha256 map mismatch")
        if not isinstance(post_map, dict) or set(touched) != set(post_map.keys()):
            raise ValueError("session post_sha256 map mismatch")
        entries: dict[str, dict[str, Any]] = {}
        for rel in touched:
            sn = _snap(root, rel)
            if sn["sha256"] != pre_map[rel]:
                raise ValueError(f"pre-image SHA-256 drift detected on {rel}")
            entries[rel] = sn
        stage = sdir / "apply_wt"; post_b: dict[str, bytes | None] = {}
        try:
            _git(root, "worktree", "add", "--detach", str(stage), str(sess.get("base_ref", "HEAD")))
            _git(stage, "apply", data=pb)
            for rel in touched:
                sp_file = _safe_rel_path(stage, rel, label="staged target")
                post_b[rel] = sp_file.read_bytes() if sp_file.is_file() else None
        finally:
            _rm_wt(root, stage)
        for rel, data in post_b.items():
            actual_post = _sha256_b(data) if data is not None else None
            if actual_post != post_map[rel]:
                raise ValueError(f"post-image SHA-256 mismatch on {rel}")
            entries[rel]["post_sha256"] = actual_post
        _write_json_0600(sdir / "journal.json", {"session_id": session_id, "undone": False, "files": entries})
        written: list[str] = []
        try:
            for rel, data in post_b.items():
                dest = _safe_rel_path(root, rel, label="target")
                if data is None:
                    dest.unlink(missing_ok=True)
                else:
                    _write_bytes_atomic(dest, data, entries[rel]["mode"])
                written.append(rel)
        except BaseException:
            _restore_all(root, entries, list(reversed(written)))
            raise
        return {"applied": True, "session_id": session_id, "files": touched, "journal": str(sdir / "journal.json")}
def undo_patch(session_id: str, *, project: Path | None = None) -> dict[str, Any]:
    """Restore byte-for-byte pre-images only if installed post-image SHA-256 digests match."""
    root = project_root(project)
    with _session_lock(root):
        jp = _session_dir(root, session_id) / "journal.json"
        if not jp.is_file(): raise ValueError(f"missing journal for session: {session_id}")
        j = json.loads(jp.read_text(encoding="utf-8"))
        if j.get("undone") is True: raise ValueError(f"session already undone: {session_id}")
        files: dict[str, dict[str, Any]] = j["files"]
        for rel, ent in files.items():
            if _snap(root, rel)["sha256"] != ent.get("post_sha256"): raise ValueError(f"post-image SHA-256 drift detected on {rel}")
        _restore_all(root, files, list(files)); j["undone"] = True; _write_json_0600(jp, j)
        return {"undone": True, "session_id": session_id, "files": sorted(files)}
def verify_eval_manifest_immutable(touched_paths: list[str], *, expected_sha256: str = "", current_sha256: str = "") -> None:
    """Fail closed if a candidate touches eval/budget gates or drifts manifest SHA-256."""
    import posixpath
    bad: list[str] = []
    for p in touched_paths:
        norm = posixpath.normpath(str(p).replace("\\", "/").strip()).lstrip("/")
        if norm.startswith("..") or norm.casefold().startswith(_IMMUTABLE_GATE_PREFIXES):
            bad.append(p)
    if bad:
        raise GateTamperError(f"candidate modifies immutable gate files: {bad}")
    if expected_sha256 and expected_sha256 != current_sha256:
        raise GateTamperError("eval_manifest_sha256 mismatch")
def compute_pareto_front(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Non-dominated Pareto front over (holdout_pass_rate, -mean_tokens, -l2_delta_bytes)."""
    def vec(n: dict[str, Any]) -> tuple[float, float, float] | None:
        v = (float(n.get("holdout_pass_rate", 0.0)), -float(n.get("mean_tokens", 0.0)), -float(n.get("l2_delta_bytes", 0.0)))
        return v if all(math.isfinite(x) for x in v) else None
    vecs = [(i, a, vec(a)) for i, a in enumerate(nodes)]
    valid = [(i, a, v) for i, a, v in vecs if v is not None]
    out = []
    for i, a, va in valid:
        if not any(i != j and all(vb[k] >= va[k] for k in range(3)) and any(vb[k] > va[k] for k in range(3)) for j, _b, vb in valid):
            out.append(a)
    return out
def record_evodag_node(node: dict[str, Any], *, project: Path | None = None) -> dict[str, Any]:
    """Append Pareto EvoDAG lineage node (schemaVersion 2) blocking tombstoned oscillations."""
    doc = load_index(project)
    doc["schemaVersion"] = 2
    tombstones = set(doc.get("tombstone_digests") or [])
    digest = str(node.get("content_sha256") or hashlib.sha256(json.dumps(node, sort_keys=True).encode()).hexdigest())
    corr = node.get("new_corroboration")
    has_corr = isinstance(corr, dict) and len(set(corr.get("clean_sessions") or ())) >= 2
    if digest in tombstones and not has_corr:
        raise ValueError(f"oscillation blocked: tombstoned digest {digest}")
    enriched = {**node, "content_sha256": digest, "parent_id": node.get("parent_id")}
    archive = list(doc.get("archive") or [])
    archive.append(enriched)
    doc["archive"] = archive
    doc["pareto_front"] = [n.get("content_sha256") for n in compute_pareto_front(archive)]
    _write_json_0600(index_path(project), doc)
    return enriched
def tombstone_digest(digest: str, *, project: Path | None = None) -> None:
    doc = load_index(project)
    doc["schemaVersion"] = 2
    ts = sorted(set(doc.get("tombstone_digests") or []) | {digest})
    doc["tombstone_digests"] = ts
    _write_json_0600(index_path(project), doc)
def verify_events_jsonl_resume(events_path: Path) -> bool:
    """Validate content-addressed events.jsonl chain integrity before resuming."""
    if not events_path.is_file():
        return False
    prev = ""
    try:
        lines = events_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            return False
        if not isinstance(row, dict) or row.get("prev_sha256", "") != prev:
            return False
        payload = {k: v for k, v in row.items() if k != "sha256"}
        want = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        if row.get("sha256") != want:
            return False
        prev = want
    return bool(prev)
def summary(project: Path | None = None) -> dict[str, Any]:
    document = load_index(project)
    candidates = [row for row in document.get("candidates") or [] if isinstance(row, dict)]
    archive = document.get("archive") or []
    return {
        "schemaVersion": SCHEMA_VERSION, "kind": "self-modify-summary", "candidateCount": len(candidates),
        "appliedCount": sum(1 for row in candidates if row.get("applied") is True),
        "archiveCount": len(archive) if isinstance(archive, list) else 0,
        "evalGateOpen": manifest_lists_task(), "status": "healthy" if candidates else "absent",
    }
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest="command", required=True)
    for nm, opts in (
        ("propose", (("--label", {"required": True}), ("--text", {"required": True}), ("--project", {"type": Path, "default": None}))),
        ("score", (("--id", {"required": True}), ("--report", {"type": Path, "required": True}), ("--project", {"type": Path, "default": None}), ("--eval-manifest", {"type": Path, "default": None}))),
        ("apply", (("--id", {"required": True}), ("--project", {"type": Path, "default": None}), ("--eval-manifest", {"type": Path, "default": None}))),
        ("rollback", (("--archive-id", {"required": True}), ("--project", {"type": Path, "default": None}))),
        ("summary", (("--project", {"type": Path, "default": None}),)),
        ("trial", (("--session-id", {"required": True}), ("--patch", {"type": Path, "required": True}), ("--project", {"type": Path, "default": None}), ("--base-ref", {"default": "HEAD"}), ("--witness-cmd", {"default": None}), ("--output-file", {"action": "append", "default": []}), ("--ignore-line-regex", {"default": None}), ("--mutant-file", {"default": None}), ("--mutant-func", {"default": None}), ("--check-cmd", {"default": None}))),
        ("apply-patch", (("--session-id", {"required": True}), ("--patch", {"type": Path, "required": True}), ("--bench-json", {"type": Path, "required": True}), ("--project", {"type": Path, "default": None}))),
        ("undo-patch", (("--session-id", {"required": True}), ("--project", {"type": Path, "default": None}))),
    ):
        sp = sub.add_parser(nm)
        for f, kw in opts: sp.add_argument(f, **kw)  # type: ignore[arg-type]
    a, code = p.parse_args(argv), 0
    if a.command == "propose": payload = propose(a.label, a.text, project=a.project)
    elif a.command == "score": payload = score_candidate(a.id, a.report, project=a.project, eval_manifest=a.eval_manifest)
    elif a.command == "apply": payload = apply_candidate(a.id, project=a.project, eval_manifest=a.eval_manifest)
    elif a.command == "rollback": payload = rollback(a.archive_id, project=a.project)
    elif a.command == "trial":
        payload = run_worktree_trial(a.session_id, a.patch.read_text(encoding="utf-8"), project=a.project, base_ref=a.base_ref, witness_cmd=a.witness_cmd, output_files=a.output_file, ignore_line_regex=a.ignore_line_regex, mutant_file=a.mutant_file, mutant_func=a.mutant_func, check_cmd=a.check_cmd)
        if (payload.get("witness") and not payload["witness"]["equivalent"]) or (payload.get("mutants") and not payload["mutants"]["ok"]): code = EXIT_INCONCLUSIVE
    elif a.command == "apply-patch":
        sess = json.loads((_session_dir(a.project, a.session_id) / "session.json").read_text(encoding="utf-8"))
        payload = apply_patch(a.session_id, a.patch.read_text(encoding="utf-8"), project=a.project, bench_result=json.loads(a.bench_json.read_text(encoding="utf-8")), witness_result=sess.get("witness"), mutant_result=sess.get("mutants"))
    elif a.command == "undo-patch": payload = undo_patch(a.session_id, project=a.project)
    else: payload = summary(a.project)
    print(json.dumps(payload, sort_keys=True)); return code
if __name__ == "__main__":
    raise SystemExit(main())
