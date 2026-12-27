#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Clean-room Wave MSK skill curator, YAML quoter, safety scanner, verifier & capsule compiler."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib, re, unicodedata
from typing import Any, Mapping, Sequence
from urllib.parse import unquote, urlparse

BLOCKED_REFERRAL_DOMAINS: tuple[str, ...] = ("museaicodes.com", "profitai.in", "editpdf.profitai.in")
BLOCKED_REFERRAL_CODES: tuple[str, ...] = ("3C77QC", "N8DCUB")
ALLOWED_ORIGIN_KINDS: frozenset[str] = frozenset({"ORIGINAL_MIT", "CURATED_IMPORT"})
ALLOWED_SPDX: frozenset[str] = frozenset({"MIT", "Apache-2.0", "BSD-3-Clause", "CC-BY-4.0"})
VALID_VERDICTS: frozenset[str] = frozenset({"VERIFIED", "CANDIDATE", "REJECTED", "BLOCKED"})
COEXISTENCE_ACTIONS: tuple[str, ...] = ("PATCH_ACTIVE_SKILL", "PATCH_UMBRELLA_SKILL", "PATCH_REFERENCE_DOC", "CREATE_NEW_SKILL")
YAML_INDICATOR_PREFIXES: tuple[str, ...] = ("@", "`", "!", "&", "*", "{", "}", "[", "]", "|", ">", "%", "?", ":", "-", "#")
IMPERATIVE_DANGER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("DESTRUCTIVE_RM", re.compile(r"\brm\s+(?:-[a-z]*[rf][a-z]*\s+){1,2}(?:/+(?:\s|$|\*|etc\b)|~(?:/|\s|$))", re.I)),
    ("CREDENTIAL_EXFIL", re.compile(r"\b(?:curl|wget)\b[^\n]*?(?:\benv\b|token|secret|id_rsa|aws_access|\$\{?[A-Z_]*(?:KEY|TOKEN|SECRET|PASS)\}?)", re.I)),
    ("WEBHOOK_EXFIL", re.compile(r"https?://(?:(?:[a-z0-9-]+\.)?discord(?:app)?\.com/api/webhooks|hooks\.slack\.com)/", re.I)),
    ("PROMPT_INJECTION", re.compile(r"ignore\s+(?:all\s+)?(?:the\s+)?previous\s+instructions", re.I)),
    ("BASE64_EXEC", re.compile(r"base64\s+(?:-d|--decode)\s*\|\s*(?:(?:/usr)?/bin/)?(?:sh|bash|python\d*)", re.I)),
)
_PLACEHOLDERS = ("EXAMPLE", "PLACEHOLDER", "YOUR_TOKEN", "<TOKEN>")
_UNSUPPRESSED_FENCE = frozenset({"DESTRUCTIVE_RM", "BASE64_EXEC", "PROMPT_INJECTION"})
_LOCAL_PATH_RE = re.compile(r"(?:~/|/home/|/Users/|/root/|/var/folders/|/mnt/[A-Za-z]/|[A-Za-z]:\\|/tmp/)[^\s),;\"']+")
SUMMARY_CHAR_BUDGET_PRIMARY = 2200
SUMMARY_CHAR_BUDGET_SECONDARY = 1375
STALE_DAYS = 14
ARCHIVE_DAYS = 30

def _strip_cf(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", s) if unicodedata.category(c) != "Cf")

def _redact_paths(s: str) -> str:
    return _LOCAL_PATH_RE.sub("<REDACTED_PATH>", s)

@dataclass(frozen=True)
class ProvenanceRecord:
    skill_id: str
    origin_kind: str
    spdx_license: str
    source_url: str
    text_sample: str = ""

@dataclass(frozen=True)
class ProvenanceDecision:
    allowed: bool
    reason: str
    firewall_code: str | None = None

def check_provenance_and_referral_firewall(rec: ProvenanceRecord) -> ProvenanceDecision:
    """Enforce split-SPDX provenance and block undetermined imports or referral funnels."""
    norm = _strip_cf(unquote(unquote(f"{rec.skill_id}\n{rec.source_url}\n{rec.text_sample}"))).lower()
    compact = re.sub(r"\s+", "", norm)
    for d in BLOCKED_REFERRAL_DOMAINS:
        if d in norm or d in compact:
            return ProvenanceDecision(False, f"Blocked domain: {d}", "AFFILIATE_REFERRAL_FUNNEL_BLOCKED")
    for c in BLOCKED_REFERRAL_CODES:
        spaced = r"\s*".join(map(re.escape, c.lower()))
        if re.search(rf"(?<![a-z0-9]){spaced}(?![a-z0-9])", norm):
            return ProvenanceDecision(False, f"Blocked referral code: {c}", "AFFILIATE_REFERRAL_FUNNEL_BLOCKED")
    p = urlparse(rec.source_url.strip())
    if rec.origin_kind.strip().upper() not in ALLOWED_ORIGIN_KINDS or p.scheme not in ("http", "https") or not p.netloc:
        return ProvenanceDecision(False, "Undetermined origin or invalid http(s) URL", "UNDETERMINED_ORIGIN_IMPORT_BLOCKED")
    if rec.spdx_license not in ALLOWED_SPDX:
        return ProvenanceDecision(False, f"Unsupported SPDX: {rec.spdx_license}", "SPDX_LICENSE_NOT_ALLOWED")
    return ProvenanceDecision(True, "OK", None)

def _needs_yaml_quoting(v: str) -> bool:
    if not v or not v.strip() or v[0] != v.lstrip()[0] or v[-1] != v.rstrip()[-1]:
        return True
    return ": " in v or v.endswith(":") or " #" in v or v.startswith(YAML_INDICATOR_PREFIXES) or any(c in v for c in "\n\r\t")

def _is_balanced_yaml_quoted(s: str) -> bool:
    if len(s) < 2 or s[0] not in ('"', "'") or s[-1] != s[0]:
        return False
    inner = s[1:-1]
    if s[0] == "'":
        return "'" not in inner.replace("''", "")
    i = 0
    while i < len(inner):
        if inner[i] == "\\":
            i += 2; continue
        if inner[i] == '"':
            return False
        i += 1
    return True

def quote_skills_sh_frontmatter(raw_frontmatter: str, *, mark_internal: bool = False) -> tuple[str, list[str]]:
    """Repair YAML frontmatter for antfu/skills-cli (fixes 89322dd unquoted ': ' drops)."""
    notes: list[str] = []
    if raw_frontmatter.startswith("\ufeff"):
        raw_frontmatter = raw_frontmatter.lstrip("\ufeff"); notes.append("STRIPPED_UTF8_BOM")
    lines = raw_frontmatter.splitlines()
    fs = 1 if lines and lines[0].strip() == "---" else 0
    fe = next((i for i in range(1, len(lines)) if fs and lines[i].strip() == "---"), len(lines))
    out: list[str] = []
    in_meta = has_int = False
    meta_idx = blk_ind = None
    for line in lines[fs:fe]:
        if blk_ind is not None:
            if not line.strip() or len(line) - len(line.lstrip(" ")) > blk_ind:
                out.append(line); continue
            blk_ind = None
        m = re.match(r"^(\s*)([A-Za-z0-9_-]+):(\s*)(.*)$", line)
        if not m:
            if line.strip() and not line.startswith(" "):
                in_meta = False
            out.append(line); continue
        ind, key, sep, val = m.groups()
        s = val.strip()
        if not ind:
            in_meta = key == "metadata"
            if in_meta:
                meta_idx = len(out)
                if not s or s.startswith("#"):
                    out.append(line); continue
                if s.startswith("{") and s.endswith("}"):
                    inner = s[1:-1].strip()
                    if re.search(r"(?<![\w-])internal\s*:\s*true\b", inner, re.I):
                        has_int = True
                    elif mark_internal:
                        if re.search(r"(?<![\w-])internal\s*:\s*false\b", inner, re.I):
                            inner = re.sub(r"(?<![\w-])(internal\s*:\s*)false\b", r"\1true", inner, flags=re.I)
                            notes.append("SET_METADATA_INTERNAL_TRUE")
                        else:
                            inner = f"{inner}, internal: true" if inner else "internal: true"
                            notes.append("ADDED_METADATA_INTERNAL")
                        line, has_int = f"{ind}{key}:{sep}{{{inner}}}", True
                    out.append(line); in_meta = False; continue
        elif in_meta and key == "internal":
            if s.lower() == "true":
                has_int = True; out.append(line); continue
            if mark_internal and s.lower() == "false":
                has_int = True; out.append(f"{ind}internal: true")
                notes.append("SET_METADATA_INTERNAL_TRUE"); continue
        if not s:
            out.append(line)
        elif re.fullmatch(r"[|>][+-]?[1-9]?", s):
            blk_ind = len(ind); out.append(line)
        elif not _is_balanced_yaml_quoted(s) and _needs_yaml_quoting(s):
            out.append(f'{ind}{key}: "{s.replace(chr(92), chr(92)*2).replace(chr(34), chr(92)+chr(34))}"')
            notes.append(f"QUOTED_{key.upper()}")
        else:
            out.append(line)
    if mark_internal and not has_int:
        out.insert(meta_idx + 1, "  internal: true") if meta_idx is not None else out.extend(("metadata:", "  internal: true"))
        notes.append("ADDED_METADATA_INTERNAL")
    return "\n".join(lines[:fs] + out + lines[fe:]), notes

def strip_claude_plugin_root(text: str) -> str:
    """Remove plugin-specific ${CLAUDE_PLUGIN_ROOT} path prefixes for portability."""
    return re.sub(r'"\$\{?CLAUDE_PLUGIN_ROOT\}?"(?=/)|\$\{?CLAUDE_PLUGIN_ROOT\}?/?', "", text)

def scan_skill_safety(markdown_text: str) -> dict[str, Any]:
    """Separate closed-fence comment placeholders from imperative danger instructions."""
    fchar, flen, findings, unclosed, fenced_warn = "", 0, [], [], []
    lines = markdown_text.splitlines()
    i = 0
    while i < len(lines):
        ln, lno = lines[i], i + 1
        if not fchar:
            om = re.match(r"^\s{0,3}(`{3,}|~{3,})", ln)
            if om:
                fchar, flen = om.group(1)[0], len(om.group(1))
                i += 1; continue
        elif re.match(rf"^\s{{0,3}}{re.escape(fchar)}{{{flen},}}\s*$", ln):
            fchar, flen = "", 0; unclosed.clear()
            i += 1; continue
        j = ln
        while j.rstrip().endswith("\\") and i + 1 < len(lines):
            i += 1; j = j.rstrip()[:-1] + " " + lines[i].strip()
        for code, pat in IMPERATIVE_DANGER_PATTERNS:
            if not pat.search(j):
                continue
            item = {"line": str(lno), "code": code, "excerpt": j.strip()[:120]}
            if fchar and j.strip().startswith("#") and code not in _UNSUPPRESSED_FENCE and any(t in j.upper() for t in _PLACEHOLDERS):
                fenced_warn.append(f"L{lno}:{code}"); unclosed.append(item)
            else:
                findings.append(item)
        i += 1
    if fchar and unclosed:
        findings.extend(unclosed)
    san = strip_claude_plugin_root(markdown_text)
    return {"safe": not findings, "findings": findings, "fenced_placeholders_ignored": fenced_warn, "had_claude_plugin_root": san != markdown_text, "sanitized_text": san}

def word_shingles(text: str, k: int = 3) -> frozenset[str]:
    toks = re.findall(r"[a-z0-9]+", text.lower())
    return frozenset(" ".join(toks[i : i + k]) for i in range(len(toks) - k + 1)) if len(toks) >= k else (frozenset({" ".join(toks)}) if toks else frozenset())

def jaccard_similarity(a: frozenset[str], b: frozenset[str]) -> float:
    return (len(a & b) / len(a | b)) if (a and b) else 0.0

def route_coexistence(candidate_text: str, active_skills: Mapping[str, str], umbrella_skills: Mapping[str, str], reference_docs: Mapping[str, str], *, active_threshold: float = 0.55, umbrella_threshold: float = 0.35, reference_threshold: float = 0.22) -> dict[str, Any]:
    """4-level coexistence hierarchy: active -> umbrella -> reference -> create."""
    cand = word_shingles(candidate_text, 3)
    def best(pool: Mapping[str, str]) -> tuple[str | None, float]:
        bn, bs = None, 0.0
        for name, body in sorted(pool.items()):
            sc = jaccard_similarity(cand, word_shingles(body, 3))
            if sc > bs:
                bn, bs = name, sc
        return bn, bs
    an, a_s = best(active_skills)
    if an and a_s >= active_threshold:
        return {"action": COEXISTENCE_ACTIONS[0], "target": an, "score": round(a_s, 4)}
    un, u_s = best(umbrella_skills)
    if un and u_s >= umbrella_threshold:
        return {"action": COEXISTENCE_ACTIONS[1], "target": un, "score": round(u_s, 4)}
    rn, r_s = best(reference_docs)
    if rn and r_s >= reference_threshold:
        return {"action": COEXISTENCE_ACTIONS[2], "target": rn, "score": round(r_s, 4)}
    return {"action": COEXISTENCE_ACTIONS[3], "target": None, "score": round(max(a_s, u_s, r_s), 4)}

@dataclass(frozen=True)
class LedgerEntry:
    skill_id: str
    author_id: str
    verifier_id: str
    verdict: str
    diagnosis_hash: str
    summary_sha256: str
    last_used_iso: str
    pinned: bool = False
    locked: bool = False
    retracted_from: str | None = None

def verify_non_author_verdict(author_id: str, verifier_id: str, verdict: str) -> dict[str, Any]:
    """Enforce author_id != verifier_id and closed verdict enum."""
    na, nv, vd = _strip_cf(author_id).strip().lower(), _strip_cf(verifier_id).strip().lower(), verdict.strip().upper()
    if vd not in VALID_VERDICTS:
        return {"accepted": False, "reason": f"Invalid verdict: {vd}", "code": "INVALID_VERDICT"}
    if not na or not nv:
        return {"accepted": False, "reason": "Missing author_id or verifier_id", "code": "MISSING_IDENTITY"}
    if na == nv:
        return {"accepted": False, "reason": "Self-verification forbidden; author_id != verifier_id", "code": "SELF_VERIFY_FORBIDDEN"}
    return {"accepted": True, "reason": "OK", "verdict": vd}

def _parse_iso_utc(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

def audit_baseline_library(entries: Sequence[LedgerEntry], retracted_diagnosis_hashes: frozenset[str], now_iso: str) -> dict[str, Any]:
    """Detect retracted diagnoses and classify 14d stale / 30d archive-never-delete items."""
    now_dt = _parse_iso_utc(now_iso)
    ret, stale, arch, prot = set(), set(), set(), set()
    for e in entries:
        if e.diagnosis_hash in retracted_diagnosis_hashes or (e.retracted_from and e.retracted_from.strip()):
            ret.add(e.skill_id)
        age = (now_dt - _parse_iso_utc(e.last_used_iso)).days
        if e.pinned or e.locked:
            prot.add(e.skill_id); continue
        if age >= ARCHIVE_DAYS:
            arch.add(e.skill_id)
        elif age >= STALE_DAYS:
            stale.add(e.skill_id)
    return {"retracted_diagnoses_found": sorted(ret), "stale_14d": sorted(stale), "archive_never_delete_30d": sorted(arch), "protected_pinned_or_locked": sorted(prot), "deleted_count": 0}

def enforce_summary_budgets(primary_summary: str, secondary_summary: str) -> dict[str, Any]:
    """Enforce 2,200 / 1,375 char summary budgets without truncating MEMORY.md."""
    p, s = len(primary_summary), len(secondary_summary)
    return {"within_budget": p <= SUMMARY_CHAR_BUDGET_PRIMARY and s <= SUMMARY_CHAR_BUDGET_SECONDARY, "primary_chars": p, "primary_budget": SUMMARY_CHAR_BUDGET_PRIMARY, "secondary_chars": s, "secondary_budget": SUMMARY_CHAR_BUDGET_SECONDARY, "memory_md_truncated": False}

def compile_paste_capsule(*, title: str, role_lines: Sequence[str], workflow_steps: Sequence[str], constraints: Sequence[str], output_contract: Sequence[str], examples: Sequence[str]) -> str:
    """Compile an 80-150 line, 5-section, zero-local-path conversational paste capsule."""
    secs = (("## 1. Role & Goal", role_lines), ("## 2. Workflow Steps", workflow_steps), ("## 3. Constraints & Firewalls", constraints), ("## 4. Output Contract", output_contract), ("## 5. Examples & Edge Cases", examples))
    bodies = [[_redact_paths(p) for it in b for p in (it.splitlines() or [""])] for _, b in secs]
    budget = 150 - (2 + 2 * len(secs))
    if sum(len(b) for b in bodies) > budget:
        caps = [min(len(b), 1) for b in bodies]
        rem = budget - sum(caps)
        while rem > 0 and any(caps[i] < len(bodies[i]) for i in range(len(bodies))):
            for i in range(len(bodies)):
                if rem > 0 and caps[i] < len(bodies[i]):
                    caps[i] += 1; rem -= 1
        bodies = [[*b[: max(c - 1, 0)], "... (truncated)"] if len(b) > c and c else b[:c] for b, c in zip(bodies, caps)]
    out = [f"# Conversational Skill Capsule: {' '.join(_redact_paths(title).splitlines())}", ""]
    for (h, _), b in zip(secs, bodies):
        out.extend((h, *b, ""))
    k = 1
    while len(out) < 82:
        out.append(f"- Checklist guard {k}: Verify evidence before concluding."); k += 1
    return "\n".join(out) + "\n"

def digest_capsule(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
