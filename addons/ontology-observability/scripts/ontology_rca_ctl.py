"""Clean-room Ontology-Driven Observability & Causal RCA Engine (pure stdlib)."""

from __future__ import annotations

import argparse
import ast
import dataclasses
import hashlib
import json
import math
import os
import pathlib
import re
import statistics
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

NAMESPACES: Dict[str, str] = {
    "ops": "https://automatest.org/ns/ops#",
    "chg": "https://automatest.org/ns/chg#",
    "inc": "https://automatest.org/ns/inc#",
    "met": "https://automatest.org/ns/met#",
    "log": "https://automatest.org/ns/log#",
    "dep": "https://automatest.org/ns/dep#",
    "cat": "https://automatest.org/ns/cat#",
    "own": "https://automatest.org/ns/own#",
    "hyp": "https://automatest.org/ns/hyp#",
    "evi": "https://automatest.org/ns/evi#",
    "fly": "https://automatest.org/ns/fly#",
    "prov": "http://www.w3.org/ns/prov#",
    "sh": "http://www.w3.org/ns/shacl#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}

ALLOWED_ENTITY_TYPES = frozenset({
    "ops:Application",
    "ops:DeviceSlot",
    "ops:TestTarget",
    "ops:RenderStage",
    "ops:UnregisteredCandidate",
    "ops:RejectedHypothesis",
    "chg:Change",
    "inc:Incident",
})

FORBIDDEN_EXTERNAL_DEPS = frozenset({
    "pyoxigraph",
    "duckdb",
    "pyshacl",
    "rdflib",
    "rcaeval",
    "anthropic",
    "openai",
    "huggingface_hub",
    "jupytext",
    "papermill",
})

FORBIDDEN_CLOUD_ENV_KEYS = frozenset({
    "MODELSCOPE_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
})

_DISALLOWED_SPDX_RE = re.compile(
    r"\b(?:noassertion|no\s+license|none|unlicensed|sspl|cc-by-nc|proprietary|"
    r"(?<!l)agpl(?:[- ]?v?[123](?:\.0)?)?|(?<!l)gpl(?:[- ]?v?[123](?:\.0)?))\b",
    re.IGNORECASE,
)

_PREFIXED_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:(?:[A-Za-z0-9_-]|[A-Za-z0-9_.-]*[A-Za-z0-9_-])$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")

FAST_WINDOW_MS = 600_000
SLOW_WINDOW_MS = 21_600_000
SPECIALIST_MARGIN_THRESHOLD = 0.15
MAX_SPECIALIST_ROUNDS = 3
DEFAULT_MAX_DEGREE = 64


@dataclasses.dataclass(frozen=True)
class Quad:
    quad_id: str
    subject: str
    predicate: str
    obj: Any
    graph: str
    occurred_ms: int
    ingested_ms: int
    available_ms: int
    entity_type: str = "ops:Application"
    confidence: Optional[float] = None
    is_canary: bool = False


class ShaclLiteViolation(ValueError):
    """Raised when a quad violates write-time SHACL-lite constraints."""


class CanaryLeakError(RuntimeError):
    """Raised when a planted post-T0 canary fact leaks into an as-of query."""


class ProvenanceFirewallError(PermissionError):
    """Raised when forbidden external deps, cloud keys, or unapproved licenses are detected."""


def _require_nonneg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ShaclLiteViolation(f"Invalid timestamp {name}={val!r}")
    return val


def _require_finite_float(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be finite numeric, not {type(val).__name__}")
    out = float(val)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def _is_declared_curie(val: Any) -> bool:
    return isinstance(val, str) and bool(_PREFIXED_NAME_RE.fullmatch(val)) and val.split(":", 1)[0] in NAMESPACES


def _encode_turtle_object(obj: Any) -> str:
    if isinstance(obj, str):
        try:
            obj.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ShaclLiteViolation(f"Invalid Unicode surrogate in string object: {exc}") from exc
        return obj if _is_declared_curie(obj) else json.dumps(obj, ensure_ascii=False)
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, int):
        return str(obj)
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ShaclLiteViolation(f"Non-finite float object rejected: {obj!r}")
        return str(obj)
    raise ShaclLiteViolation(f"Unsupported Turtle object type: {type(obj).__name__}")


def check_provenance_firewall(
    source_text: Optional[str] = None,
    *,
    env: Optional[Mapping[str, str]] = None,
    upstream_spdx: Optional[str] = None,
) -> None:
    """Enforce clean-room stdlib-only and SPDX/no-LICENSE provenance firewall."""
    if upstream_spdx is not None:
        low = upstream_spdx.strip()
        if not low or _DISALLOWED_SPDX_RE.search(low):
            raise ProvenanceFirewallError(f"UPSTREAM_LICENSE_FIREWALL_BLOCKED:{upstream_spdx}")
    if env:
        for key in sorted(FORBIDDEN_CLOUD_ENV_KEYS):
            if env.get(key):
                raise ProvenanceFirewallError(f"FORBIDDEN_CLOUD_ENV_KEY:{key}")
    if source_text is not None:
        tree = ast.parse(source_text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top in FORBIDDEN_EXTERNAL_DEPS:
                        raise ProvenanceFirewallError(f"FORBIDDEN_EXTERNAL_DEP:{top}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".", 1)[0]
                if top in FORBIDDEN_EXTERNAL_DEPS:
                    raise ProvenanceFirewallError(f"FORBIDDEN_EXTERNAL_DEP:{top}")
            elif isinstance(node, ast.Call):
                fn_name = ""
                if isinstance(node.func, ast.Name):
                    fn_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    fn_name = node.func.attr
                if fn_name in {"__import__", "import_module"}:
                    targets: List[ast.expr] = []
                    if node.args:
                        targets.append(node.args[0])
                    targets.extend(kw.value for kw in node.keywords if kw.arg == "name")
                    for arg_node in targets:
                        if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, str):
                            top = arg_node.value.split(".", 1)[0]
                            if top in FORBIDDEN_EXTERNAL_DEPS:
                                raise ProvenanceFirewallError(f"FORBIDDEN_EXTERNAL_DEP:{top}")


def validate_quad(
    quad: Quad,
    in_degree: int = 0,
    out_degree: int = 0,
    max_degree: int = DEFAULT_MAX_DEGREE,
) -> None:
    if quad.entity_type == "Service" or quad.entity_type == "ops:Service":
        raise ShaclLiteViolation("Generic Service type rejected; use specific ops:* subtype")
    if quad.entity_type not in ALLOWED_ENTITY_TYPES:
        raise ShaclLiteViolation(f"Disallowed entity_type: {quad.entity_type}")
    if not isinstance(quad.quad_id, str) or not _SAFE_ID_RE.fullmatch(quad.quad_id):
        raise ShaclLiteViolation(f"Unsafe quad_id: {quad.quad_id!r}")
    if not _is_declared_curie(quad.subject):
        raise ShaclLiteViolation(f"Subject must use a declared namespace CURIE: {quad.subject!r}")
    if not _is_declared_curie(quad.predicate):
        raise ShaclLiteViolation(f"Predicate must use a declared namespace CURIE: {quad.predicate!r}")
    if not isinstance(quad.graph, str) or not _PREFIXED_NAME_RE.fullmatch(quad.graph):
        raise ShaclLiteViolation(f"Invalid graph identifier: {quad.graph!r}")
    _encode_turtle_object(quad.obj)
    occurred_ms = _require_nonneg_int(quad.occurred_ms, "occurred_ms")
    ingested_ms = _require_nonneg_int(quad.ingested_ms, "ingested_ms")
    available_ms = _require_nonneg_int(quad.available_ms, "available_ms")
    if not (occurred_ms <= ingested_ms <= available_ms):
        raise ShaclLiteViolation(
            f"Inverted three-clock timestamps: occurred={occurred_ms}, "
            f"ingested={ingested_ms}, available={available_ms}"
        )
    if quad.confidence is not None:
        if isinstance(quad.confidence, bool) or not isinstance(quad.confidence, (int, float)):
            raise ShaclLiteViolation("confidence must be numeric, not string or bool")
        conf = float(quad.confidence)
        if not math.isfinite(conf) or not (0.0 <= conf <= 1.0):
            raise ShaclLiteViolation("confidence must be finite and in [0.0, 1.0]")
    if in_degree >= max_degree or out_degree >= max_degree:
        raise ShaclLiteViolation(f"Degree cap exceeded ({max_degree})")


class BiTemporalQuadStore:
    def __init__(self, max_degree: int = DEFAULT_MAX_DEGREE) -> None:
        self._quads: List[Quad] = []
        self._in_deg: Dict[str, int] = {}
        self._out_deg: Dict[str, int] = {}
        self._max_degree = max_degree

    def add(self, quad: Quad) -> None:
        validate_quad(
            quad,
            in_degree=self._in_deg.get(str(quad.obj), 0),
            out_degree=self._out_deg.get(quad.subject, 0),
            max_degree=self._max_degree,
        )
        self._quads.append(quad)
        self._out_deg[quad.subject] = self._out_deg.get(quad.subject, 0) + 1
        self._in_deg[str(quad.obj)] = self._in_deg.get(str(quad.obj), 0) + 1

    def query_as_of(self, t0_ms: int, plant_canary: bool = True) -> List[Quad]:
        cutoff = _require_nonneg_int(t0_ms, "t0_ms")
        items = list(self._quads)
        if plant_canary:
            items.append(Quad(
                quad_id="__canary_post_t0__",
                subject="inc:canary",
                predicate="ops:plantedLeak",
                obj="post-t0",
                graph="g:canary",
                occurred_ms=cutoff,
                ingested_ms=cutoff,
                available_ms=cutoff + 1,
                entity_type="inc:Incident",
                is_canary=True,
            ))
        result = [
            q for q in items
            if q.occurred_ms <= cutoff and q.ingested_ms <= cutoff and q.available_ms <= cutoff
        ]
        if any(q.is_canary for q in result):
            raise CanaryLeakError("Post-T0 canary leaked into as-of T0 snapshot")
        return result

    def to_turtle(self, t0_ms: Optional[int] = None) -> str:
        lines = [f"@prefix {k}: <{v}> ." for k, v in sorted(NAMESPACES.items())]
        lines.append("")
        quads = self._quads if t0_ms is None else self.query_as_of(t0_ms)
        for q in sorted(quads, key=lambda x: (x.graph, x.subject, x.predicate, x.quad_id)):
            validate_quad(q)
            val = _encode_turtle_object(q.obj)
            lines.append(f"{q.subject} {q.predicate} {val} . # id={q.quad_id} avail={q.available_ms}")
        return "\n".join(lines) + "\n"


def resolve_bitemporal_entity(
    alias: str,
    at_ms: int,
    catalog: Sequence[Dict[str, Any]],
) -> Tuple[str, str]:
    ts = _require_nonneg_int(at_ms, "at_ms")
    key = alias.strip().lower()
    for entry in catalog:
        valid_from = _require_nonneg_int(entry.get("valid_from_ms", 0), "valid_from_ms")
        valid_to = _require_nonneg_int(entry.get("valid_to_ms", 10**18), "valid_to_ms")
        aliases = {a.strip().lower() for a in entry.get("aliases", [])}
        aliases.add(str(entry.get("canonical_id", "")).strip().lower())
        if key in aliases and valid_from <= ts <= valid_to:
            etype = str(entry.get("entity_type", "ops:Application"))
            if etype in {"Service", "ops:Service"} or etype not in ALLOWED_ENTITY_TYPES:
                raise ShaclLiteViolation(f"Disallowed catalog entity_type: {etype}")
            return str(entry["canonical_id"]), etype
    slug = re.sub(r"[^a-z0-9_]+", "_", key).strip("_") or "empty"
    suffix = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"ops:unregistered:{slug}_{suffix}", "ops:UnregisteredCandidate"


def mad_zscore(value: float, baseline: Sequence[float], sigma_floor: float = 1e-3) -> float:
    floor = _require_finite_float(sigma_floor, "sigma_floor")
    if floor <= 0.0:
        raise ValueError("sigma_floor must be positive")
    val = _require_finite_float(value, "value")
    if not baseline:
        return 0.0
    clean = [_require_finite_float(x, "baseline_item") for x in baseline]
    med = statistics.median(clean)
    mad = statistics.median([abs(x - med) for x in clean])
    denom = max(1.4826 * mad, floor)
    return abs(val - med) / denom


def run_five_layer_ladder(
    raw_text: str,
    at_ms: int,
    catalog: Sequence[Dict[str, Any]],
    owners: Dict[str, str],
    changes: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    cutoff = _require_nonneg_int(at_ms, "at_ms")
    tokens = re.findall(r"[a-zA-Z0-9_.:-]+", raw_text)
    resolved = [resolve_bitemporal_entity(t, cutoff, catalog) for t in tokens]
    targets = {
        cid: (etype, owners.get(cid, "own:unknown"))
        for cid, etype in resolved
        if etype in ALLOWED_ENTITY_TYPES and etype != "ops:UnregisteredCandidate"
    }
    ranked: List[Dict[str, Any]] = []
    for chg in changes:
        cid = chg.get("entity_id", "")
        if cid not in targets:
            continue
        avail_ms = _require_nonneg_int(chg["available_ms"], "available_ms")
        occ_ms = _require_nonneg_int(chg.get("occurred_ms", avail_ms), "occurred_ms")
        ing_ms = _require_nonneg_int(chg.get("ingested_ms", avail_ms), "ingested_ms")
        if not (occ_ms <= ing_ms <= avail_ms):
            raise ShaclLiteViolation(
                f"Inverted three-clock timestamps: occurred={occ_ms}, ingested={ing_ms}, available={avail_ms}"
            )
        if occ_ms > cutoff or ing_ms > cutoff or avail_ms > cutoff:
            continue
        delta = cutoff - avail_ms
        if delta > SLOW_WINDOW_MS:
            continue
        horizon = "fast_10m" if delta <= FAST_WINDOW_MS else "slow_6h"
        prior = 0.85 if horizon == "fast_10m" else 0.45
        z = mad_zscore(chg.get("metric_value", 0.0), chg.get("baseline", []))
        score = round(prior * (1.0 - math.exp(-z / 3.0)), 4)
        ranked.append({
            "evidence_id": str(chg["evidence_id"]),
            "entity_id": cid,
            "entity_type": targets[cid][0],
            "owner": targets[cid][1],
            "horizon": horizon,
            "mad_z": round(z, 4),
            "score": score,
        })
    ranked.sort(key=lambda r: (-r["score"], r["evidence_id"]))
    return ranked


def build_fact_bundle_and_gate(
    ranked: Sequence[Dict[str, Any]],
    *,
    execute_remediation: bool = False,
) -> Dict[str, Any]:
    if execute_remediation:
        raise PermissionError("PROPOSED_REMEDIATION_EXECUTION_FORBIDDEN")
    top1 = _require_finite_float(ranked[0]["score"], "top1_score") if len(ranked) >= 1 else 0.0
    top2 = _require_finite_float(ranked[1]["score"], "top2_score") if len(ranked) >= 2 else 0.0
    margin = round(top1 - top2, 4)
    escalate = len(ranked) >= 2 and margin < SPECIALIST_MARGIN_THRESHOLD
    return {
        "mode": "specialist_escalation" if escalate else "single_shot_bundle",
        "max_rounds": MAX_SPECIALIST_ROUNDS if escalate else 1,
        "margin": margin,
        "allowed_evidence_ids": [r["evidence_id"] for r in ranked],
        "facts": list(ranked),
    }


def verify_closed_world_citations(cited_ids: Iterable[str], allowed_ids: Iterable[str]) -> Tuple[bool, List[str]]:
    allowed = set(allowed_ids)
    hallucinated = sorted({cid for cid in cited_ids if cid not in allowed})
    return (len(hallucinated) == 0), hallucinated


def laplace_flywheel_lift(
    confirmed: int,
    total_changes: int,
    base_rate: float,
    rejected_count: int = 0,
    alpha: float = 1.0,
) -> float:
    conf_i = _require_nonneg_int(confirmed, "confirmed")
    total_i = _require_nonneg_int(total_changes, "total_changes")
    rej_i = _require_nonneg_int(rejected_count, "rejected_count")
    if conf_i > total_i:
        raise ValueError("confirmed must be <= total_changes")
    rate = _require_finite_float(base_rate, "base_rate")
    if not (0.0 < rate <= 1.0):
        raise ValueError("base_rate must be in (0.0, 1.0]")
    lap = _require_finite_float(alpha, "alpha")
    if lap < 0.0 or (total_i + 2.0 * lap) <= 0.0:
        raise ValueError("alpha must be >= 0 with positive denominator")
    posterior = (conf_i + lap) / (total_i + 2.0 * lap)
    raw_lift = posterior / rate
    penalty = 1.0 / (1.0 + 0.25 * rej_i)
    return round(raw_lift * penalty, 4)


def check_ontology_semver_compat(prev_schema: Dict[str, str], next_schema: Dict[str, str]) -> List[str]:
    breaking: List[str] = []
    for pred, prev_range in sorted(prev_schema.items()):
        if pred not in next_schema:
            breaking.append(f"REMOVED_PREDICATE:{pred}")
        elif next_schema[pred] != prev_range:
            breaking.append(f"CHANGED_RANGE:{pred}:{prev_range}->{next_schema[pred]}")
    return breaking


def holm_bonferroni(p_values: Sequence[float], alpha: float = 0.05) -> Tuple[str, List[bool]]:
    sig = _require_finite_float(alpha, "alpha")
    if not (0.0 < sig <= 1.0):
        raise ValueError(f"Invalid alpha: {alpha!r}")
    clean_p: List[float] = []
    for pval in p_values:
        pf = _require_finite_float(pval, "p_value")
        if not (0.0 <= pf <= 1.0):
            raise ValueError(f"Invalid p-value: {pval!r}")
        clean_p.append(pf)
    digest = hashlib.sha256(json.dumps(clean_p).encode("utf-8")).hexdigest()
    m = len(clean_p)
    indexed = sorted(enumerate(clean_p), key=lambda pair: pair[1])
    rejected = [False] * m
    for rank, (orig_idx, pval) in enumerate(indexed, start=1):
        threshold = sig / (m - rank + 1)
        if pval <= threshold:
            rejected[orig_idx] = True
        else:
            break
    return digest, rejected


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Clean-room Ontology Observability RCA CLI")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args(argv)
    if args.self_check:
        check_provenance_firewall(pathlib.Path(__file__).read_text(encoding="utf-8"), env=os.environ)
        store = BiTemporalQuadStore()
        _ = store.query_as_of(1_000, plant_canary=True)
        print(json.dumps({"status": "ok", "namespaces": len(NAMESPACES)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
