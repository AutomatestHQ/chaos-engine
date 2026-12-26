#!/usr/bin/env python3
"""Clean-room Chaos3D-Pipe governor: 7-repo SPDX/Blender-taint firewall, CSG complexity breaker,
compact <= 485-token spec/GBNF compiler, 0-token clean critique, and early-cutoff SHA-256 CAS DAG planner.

Zero upstream source lines copied; GPL-3.0-or-later and Blender-derived components strictly firewalled.
"""
from __future__ import annotations

from collections import deque
import copy
from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any, Mapping, Sequence
from urllib.parse import unquote

EXIT_OK = 0
EXIT_INVARIANT_ROLLBACK = 3
EXIT_POLICY_BLOCKED = 4

MAX_SPEC_TOKENS_APPROX = 485
DEFAULT_MAX_CSG_WORK_UNITS = 24_000_000
DEFAULT_MAX_STATEMENTS = 512

ALLOWED_MCP_TOOLS: tuple[str, ...] = ("eval", "inspect", "tx", "export")
SEMANTIC_SELECTORS: tuple[str, ...] = (
    "vertical",
    "top_rim",
    "bottom_rim",
    "outer_rim",
    "sharp",
    "top",
    "bottom",
    "sides",
    "all",
)

UPSTREAM_PROVENANCE_LEDGER: dict[str, dict[str, str]] = {
    "wrong-nebula/sculta": {
        "pin": "v0.5.1 @ 6b63c23",
        "spdx": "GPL-3.0-or-later",
        "disposition": "HARD_FIREWALL",
        "reason": "Switched to GPL-3.0-or-later in v0.4.2; zero linking, crate, or WASM bundling permitted.",
    },
    "wrong-nebula/clipen": {
        "pin": "v0.6.0",
        "spdx": "MIT OR Apache-2.0",
        "disposition": "CLEAN_ROOM_IDEAS_ONLY",
        "reason": "2D NURBS/SVG SI=0/OPEN_FILL=0/SLIVER=0/OOB=0 rollback concepts re-implemented in Python stdlib.",
    },
    "wrong-nebula/hullyeah": {
        "pin": "v0.4.0 @ 8f1f97c",
        "spdx": "MIT OR Apache-2.0",
        "disposition": "CLEAN_ROOM_IDEAS_ONLY",
        "reason": "Signed-tetrahedron CoM/tipping stability and KHR_mesh_quantization math re-derived from first principles.",
    },
    "wrong-nebula/planner": {
        "pin": "v0.2.2 @ f167f36",
        "spdx": "MIT OR Apache-2.0",
        "disposition": "CLEAN_ROOM_IDEAS_ONLY",
        "reason": "Kahn backward-chaining DAG and multi-revision early-cutoff SHA-256 CAS re-implemented clean-room.",
    },
    "wrong-nebula/jolteon": {
        "pin": "quarantined-2026-12",
        "spdx": "QUARANTINED_BLENDER_TAINT",
        "disposition": "QUARANTINED",
        "reason": "BLENDER_DERIVATIVE_PROVENANCE_TAINT (author disclosed inspecting/translating Blender GPLv3 source).",
    },
    "wrong-nebula/bonedry": {
        "pin": "quarantined-2026-12",
        "spdx": "QUARANTINED_BLENDER_TAINT",
        "disposition": "QUARANTINED",
        "reason": "BLENDER_DERIVATIVE_PROVENANCE_TAINT (author disclosed inspecting/translating Blender GPLv3 source).",
    },
    "wrong-nebula/rootcause": {
        "pin": "unverified-2026-12",
        "spdx": "UNVERIFIED_LICENSE",
        "disposition": "HARD_FIREWALL",
        "reason": "UNVERIFIED_LICENSE procedural terrain binary/source blocked from commercial pipelines.",
    },
    "elalish/manifold": {
        "pin": "v3.5.3",
        "spdx": "Apache-2.0",
        "disposition": "ALLOWED_CLEAN_COUNTERPART",
        "reason": "Permissive Apache-2.0 manifold CSG reference counterpart.",
    },
    "mrdoob/three.js": {
        "pin": "r188",
        "spdx": "MIT",
        "disposition": "ALLOWED_CLEAN_COUNTERPART",
        "reason": "Permissive MIT WebGL/Three rendering counterpart.",
    },
}

BLOCKED_LOOKALIKE_IDENTIFIERS: frozenset[str] = frozenset({
    "sculpta/bobseq",
    "bobseq",
    "sculta.cc",
    "sculta-3d",
    "wrong-nebula/forma",
})

_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$")
_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_SEGS_RE = re.compile(r"\bsegs\s*=\s*(\d+)", re.IGNORECASE)
_BOOL_OP_RE = re.compile(r"\b(union|cut|intersect|shell|bevel)\s*\(", re.IGNORECASE)
_FORBIDDEN_SPDX_TOKENS: tuple[str, ...] = ("GPL", "AGPL", "CC-BY-NC", "UNVERIFIED", "UNKNOWN", "NOASSERTION")
_ID_LEAD_BOUND = r"(?:^|[\s/:@=(\[\"'])"
_ID_TRAIL_BOUND = r"(?:$|[\s/?#@:=;,)\]\.\"']|\.git\b)"


class SpatialPolicyViolationError(PermissionError):
    """Raised when SPDX, Blender-provenance taint, or CSG complexity rules fail."""

    def __init__(self, code: str, detail: str, exit_code: int = EXIT_POLICY_BLOCKED) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.exit_code = exit_code


def _normalize_identifier(identifier: str) -> str:
    cur = identifier.strip()
    for _ in range(10):
        nxt = unquote(cur)
        if nxt == cur:
            break
        cur = nxt
    else:
        if unquote(cur) != cur:
            raise SpatialPolicyViolationError(
                "SPATIAL_ENCODING_BYPASS",
                f"Identifier {identifier!r} exceeds safe percent-decoding depth.",
            )
    return cur.replace("\\", "/").lower()


def _matches_id_token(norm: str, token: str) -> bool:
    key = token.lower()
    if norm == key:
        return True
    return bool(re.search(rf"{_ID_LEAD_BOUND}{re.escape(key)}{_ID_TRAIL_BOUND}", norm))


def _parse_seg_int(raw_digits: str) -> int:
    if len(raw_digits) > 6:
        raise SpatialPolicyViolationError(
            "CSG_COMPLEXITY_BOMB_BLOCKED",
            f"Segment count digits ({len(raw_digits)}) exceed safe CSG bounds.",
        )
    try:
        return int(raw_digits)
    except ValueError as exc:
        raise SpatialPolicyViolationError(
            "CSG_COMPLEXITY_BOMB_BLOCKED",
            "Invalid segment count literal in CSG input.",
        ) from exc


def _iter_dsl_statements(dsl_source: str) -> list[str]:
    """Split DSL statements on unquoted ';'/'\\n' and strip unquoted '#' comments."""
    stmts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    in_comment = False
    for ch in dsl_source:
        if in_comment:
            if ch == "\n":
                in_comment = False
                stmt = "".join(buf).strip()
                if stmt:
                    stmts.append(stmt)
                buf.clear()
            continue
        if quote is not None:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "#":
            in_comment = True
        elif ch in (";", "\n"):
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf.clear()
        else:
            buf.append(ch)
    if quote is not None:
        raise SpatialPolicyViolationError(
            "CSG_UNTERMINATED_STRING",
            "Unterminated quoted string literal in Chaos3D-Pipe DSL input.",
        )
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


def audit_dependency_provenance(identifier: str, declared_spdx: str = "") -> dict[str, Any]:
    """Fail-closed provenance and SPDX check across wrong-nebula repos, typosquats, and GPL licences."""
    norm = _normalize_identifier(identifier)
    spdx_upper = declared_spdx.strip().upper()
    if (
        norm in BLOCKED_LOOKALIKE_IDENTIFIERS
        or "sculta.cc" in norm
        or any(_matches_id_token(norm, tok) for tok in BLOCKED_LOOKALIKE_IDENTIFIERS)
    ):
        raise SpatialPolicyViolationError(
            "SPATIAL_LOOKALIKE_OR_NPM_FIREWALLED",
            f"Identifier {identifier!r} is a blocked GPL package or unaffiliated look-alike.",
        )
    for repo_key, entry in UPSTREAM_PROVENANCE_LEDGER.items():
        if _matches_id_token(norm, repo_key):
            if entry["disposition"] in ("HARD_FIREWALL", "QUARANTINED"):
                raise SpatialPolicyViolationError(
                    f"SPATIAL_{entry['disposition']}",
                    f"{repo_key} ({entry['spdx']}): {entry['reason']}",
                )
            if any(tok in spdx_upper for tok in _FORBIDDEN_SPDX_TOKENS):
                raise SpatialPolicyViolationError(
                    "SPATIAL_LICENSE_FORBIDDEN",
                    f"License {declared_spdx!r} on {repo_key!r} violates Apache-2.0/MIT clean-room policy.",
                )
            return {"ok": True, "identifier": repo_key, **entry}
    if any(tok in spdx_upper for tok in _FORBIDDEN_SPDX_TOKENS):
        raise SpatialPolicyViolationError(
            "SPATIAL_LICENSE_FORBIDDEN",
            f"License {declared_spdx!r} on {identifier!r} violates Apache-2.0/MIT clean-room policy.",
        )
    return {
        "ok": True,
        "identifier": identifier.strip(),
        "spdx": declared_spdx.strip() or "UNSPECIFIED",
        "disposition": "ALLOWED",
    }


@dataclass(frozen=True)
class CsgBudgetEstimate:
    statements: int
    estimated_vertices: int
    estimated_faces: int
    boolean_ops: int
    work_units: int
    within_budget: bool


def estimate_csg_complexity(
    dsl_source: str,
    *,
    max_statements: int = DEFAULT_MAX_STATEMENTS,
    max_work_units: int = DEFAULT_MAX_CSG_WORK_UNITS,
) -> CsgBudgetEstimate:
    """Closed-form V * F * boolean_ops CSG complexity breaker fixing Sculta #459."""
    if max_statements < 1 or max_work_units < 1:
        raise ValueError("max_statements and max_work_units must be >= 1")
    stmts = _iter_dsl_statements(dsl_source)
    if len(stmts) > max_statements:
        raise SpatialPolicyViolationError(
            "CSG_STATEMENT_CAP_EXCEEDED",
            f"Statement count {len(stmts)} exceeds max_statements={max_statements}",
        )
    est_v = 0
    est_f = 0
    bool_ops = 0
    seg_by_var: dict[str, int] = {}
    non_bool_cap = max_work_units * 4
    for st in stmts:
        st_low = st.lower()
        segs_matches = [_parse_seg_int(m.group(1)) for m in _SEGS_RE.finditer(st)]
        assign_match = _ASSIGN_RE.match(st)
        rhs = assign_match.group(2) if assign_match else st
        ref_segs = [seg_by_var[tok] for tok in _IDENT_RE.findall(rhs) if tok in seg_by_var]
        max_seg = max(segs_matches + ref_segs, default=24)
        eff_seg = max(3, max_seg)
        if assign_match:
            if segs_matches or ref_segs:
                seg_by_var[assign_match.group(1)] = eff_seg
            else:
                seg_by_var.pop(assign_match.group(1), None)
        if "cyl(" in st_low or "sphere(" in st_low:
            v_add = eff_seg * max(4, eff_seg // 2)
            f_add = v_add * 2
        elif "extrude_svg_plate(" in st_low or "vox(" in st_low:
            v_add = 256
            f_add = 512
        elif "box(" in st_low or "bevel_prism(" in st_low:
            v_add = 24
            f_add = 44
        else:
            v_add = 16
            f_add = 32
        est_v += v_add
        est_f += f_add
        op_hits = len(_BOOL_OP_RE.findall(st))
        if op_hits:
            bool_ops += op_hits
            # Compounding growth on chained high-segment CSG booleans (#459)
            if eff_seg >= 64:
                est_v = (est_v * (100 + 35 * op_hits)) // 100
                est_f = (est_f * (100 + 35 * op_hits)) // 100
        work_units = (max(1, est_v) * max(1, est_f) * bool_ops) if bool_ops > 0 else (est_v * est_f)
        cap = max_work_units if bool_ops > 0 else non_bool_cap
        if work_units > cap:
            raise SpatialPolicyViolationError(
                "CSG_COMPLEXITY_BOMB_BLOCKED",
                f"Estimated V*F*ops work_units={work_units} exceeds cap={cap}",
            )
    work_units = (max(1, est_v) * max(1, est_f) * bool_ops) if bool_ops > 0 else (est_v * est_f)
    return CsgBudgetEstimate(
        statements=len(stmts),
        estimated_vertices=est_v,
        estimated_faces=est_f,
        boolean_ops=bool_ops,
        work_units=work_units,
        within_budget=True,
    )


def render_compact_spec(topic: str | None = None) -> str:
    """Emit <= 485-token JIT Chaos3D-Pipe spec with optional lazy --topic expansion."""
    core = (
        "Chaos3D-Pipe v1 | Tools: eval,inspect,tx,export | "
        "Prims: box(w,d,h) cyl(r,h,segs=24) bevel_prism(w,d,h,c) extrude_svg_plate(svg,h) vox(grid,pitch) | "
        "Ops: | bevel(sel,r) | shell(t) | union(b) | cut(b) | on(base) | align(ax,min|center|max,v) | "
        "Sel: vertical,top_rim,bottom_rim,outer_rim,sharp,top,bottom,sides,all | "
        "Rules: _name excluded from --scene; strict WT==ok & NM==0 else rollback exit 3."
    )
    topics = {
        "assertions": "Assertions: assert WT == ok; assert NM == 0; assert clearance(a,b) >= d; assert stable(margin>=m).",
        "formats": "Exports: glb (GLB 2.0 binary), vox (v150), png (5px RGB halo-free RGBA), svg (1200x900 wireframe).",
        "taint": "Taint: --no-strict stamps asset.extras.boolean_approximate=true and blocks strict release gates.",
    }
    if topic is not None:
        if topic not in topics:
            raise ValueError(f"Unknown Chaos3D-Pipe spec topic: {topic!r}")
        out = f"{core}\n{topics[topic]}"
    else:
        out = core
    approx_tokens = max(1, (len(out) + 3) // 4)
    if approx_tokens > MAX_SPEC_TOKENS_APPROX:
        raise AssertionError(f"Spec exceeded {MAX_SPEC_TOKENS_APPROX} token cap: {approx_tokens}")
    return out


def compile_chaos3d_gbnf() -> str:
    """Compile constrained decoding .gbnf grammar for Chaos3D-Pipe statements."""
    sel_union = " | ".join(f'"{s}"' for s in SEMANTIC_SELECTORS)
    return (
        "root ::= stmt (\"\\n\" stmt)*\n"
        "stmt ::= assign | assertion\n"
        "assign ::= ident \" = \" expr (\" | \" pipeop)*\n"
        "assertion ::= \"assert \" check\n"
        "expr ::= \"box(\" num \",\" num \",\" num \")\" | \"cyl(\" num \",\" num \")\" | \"bevel_prism(\" num \",\" num \",\" num \",\" num \")\"\n"
        "pipeop ::= \"bevel(\" selector \",\" num \")\" | \"shell(\" num \")\" | \"cut(\" ident \")\" | \"union(\" ident \")\" | \"on(\" ident \")\"\n"
        f"selector ::= {sel_union}\n"
        "check ::= \"WT == ok\" | \"NM == 0\" | \"stable\"\n"
        "ident ::= [a-zA-Z_][a-zA-Z0-9_]*\n"
        "num ::= \"-\"? [0-9]+ (\".\" [0-9]+)?\n"
    )


def filter_exportable_scene_bindings(dsl_source: str) -> list[str]:
    """Return public scene object bindings in declaration order, excluding _private helpers."""
    seen: list[str] = []
    for st in _iter_dsl_statements(dsl_source):
        m = _ASSIGN_RE.match(st)
        if not m:
            continue
        name = m.group(1)
        if not name.startswith("_") and name not in seen:
            seen.append(name)
    return seen


def evaluate_strict_critique(
    *,
    watertight: bool,
    non_manifold_edges: int,
    boolean_approximate: bool,
    failed_assertions: Sequence[str] = (),
    strict: bool = True,
) -> tuple[int, str]:
    """Return (exit_code, critique_text). Emits 0 tokens (empty string) when 100% clean."""
    if isinstance(non_manifold_edges, bool) or not isinstance(non_manifold_edges, int) or non_manifold_edges < 0:
        raise ValueError("non_manifold_edges must be an integer >= 0")
    issues: list[str] = []
    if not watertight:
        issues.append("WT!=ok")
    if non_manifold_edges > 0:
        issues.append(f"NM={non_manifold_edges}")
    if boolean_approximate and strict:
        issues.append("TAINT=boolean_approximate")
    for fa in failed_assertions:
        issues.append(f"ASSERT_FAIL:{fa}")
    if not issues:
        return (EXIT_OK, "")
    if strict:
        return (EXIT_INVARIANT_ROLLBACK, "ROLLBACK_EXIT_3: " + ", ".join(issues))
    return (EXIT_OK, "WARN_TAINTED: " + ", ".join(issues))


@dataclass
class _CasEntry:
    output_payload: Any
    semantic_digest: str


@dataclass
class EarlyCutoffCasPlanner:
    """Kahn parallel wave DAG + multi-revision SHA-256 Content-Addressed Store with early cutoff."""

    _cas: dict[str, _CasEntry] = field(default_factory=dict)
    cache_hits: int = 0
    executions: int = 0

    @staticmethod
    def topological_waves(nodes: Mapping[str, Sequence[str]]) -> list[list[str]]:
        in_deg: dict[str, int] = {n: 0 for n in nodes}
        dependents: dict[str, list[str]] = {n: [] for n in nodes}
        for node, deps in nodes.items():
            for dep in dict.fromkeys(deps):
                if dep not in nodes:
                    raise ValueError(f"Unknown dependency {dep!r} referenced by {node!r}")
                in_deg[node] += 1
                dependents[dep].append(node)
        ready = deque(sorted(n for n, d in in_deg.items() if d == 0))
        waves: list[list[str]] = []
        visited = 0
        while ready:
            current_wave = sorted(ready)
            ready.clear()
            waves.append(current_wave)
            next_batch: list[str] = []
            for n in current_wave:
                visited += 1
                for child in dependents[n]:
                    in_deg[child] -= 1
                    if in_deg[child] == 0:
                        next_batch.append(child)
            for nb in sorted(next_batch):
                ready.append(nb)
        if visited != len(nodes):
            raise ValueError("Cycle detected in spatial DAG")
        return waves

    def execute_dag(
        self,
        nodes: Mapping[str, Sequence[str]],
        params_by_node: Mapping[str, Mapping[str, Any]],
        compute_fn: Any,
        semantic_key_fn: Any | None = None,
    ) -> dict[str, Any]:
        waves = self.topological_waves(nodes)
        outputs: dict[str, Any] = {}
        sem_digests: dict[str, str] = {}
        for wave in waves:
            for node in wave:
                dep_digests = {dep: sem_digests[dep] for dep in sorted(dict.fromkeys(nodes[node]))}
                key_blob = json.dumps(
                    {"node": node, "params": params_by_node.get(node, {}), "deps": dep_digests},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
                cas_key = hashlib.sha256(key_blob).hexdigest()
                if cas_key in self._cas:
                    entry = self._cas[cas_key]
                    self.cache_hits += 1
                    outputs[node] = copy.deepcopy(entry.output_payload)
                    sem_digests[node] = entry.semantic_digest
                else:
                    self.executions += 1
                    dep_outputs = {dep: copy.deepcopy(outputs[dep]) for dep in dict.fromkeys(nodes[node])}
                    result = compute_fn(node, params_by_node.get(node, {}), dep_outputs)
                    sem_raw = semantic_key_fn(node, result) if semantic_key_fn else result
                    sem_digest = hashlib.sha256(
                        json.dumps(sem_raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ).hexdigest()
                    self._cas[cas_key] = _CasEntry(output_payload=copy.deepcopy(result), semantic_digest=sem_digest)
                    outputs[node] = copy.deepcopy(result)
                    sem_digests[node] = sem_digest
        return outputs
