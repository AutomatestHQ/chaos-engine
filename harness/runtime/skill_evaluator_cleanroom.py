"""Clean-room 15-host SkillEvaluator firewall, parser, scorer, and Tier 1-3 gates."""
from __future__ import annotations

import math
import random
import re
import statistics
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

# 9-source SPDX & zero-egress firewall
ALLOWED_SPDX = frozenset({"Apache-2.0", "MIT", "Unicode-3.0", "BSD-3-Clause", "ISC"})
BLOCKED_LICENSES = frozenset({"LGPL-2.1", "LGPL-2.1-only", "LGPL-3.0", "LGPL-3.0-only", "GPL-3.0"})
BLOCKED_TOOLS = frozenset({"semgrep", "psycopg", "docker.sock", "nv-build", "npx-skills-add"})
ALLOWED_LOOPBACK_PORTS = frozenset({18080, 18083})
ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

SOURCE_FIREWALL: dict[str, dict[str, str]] = {
    "skill-spector-v2.14.0": {"spdx": "Apache-2.0", "action": "allow-cleanroom"},
    "bandit": {"spdx": "Apache-2.0", "action": "allow-cleanroom"},
    "gitleaks": {"spdx": "MIT", "action": "allow-cleanroom"},
    "unicode-uts39": {"spdx": "Unicode-3.0", "action": "allow-cleanroom"},
    "semgrep": {"spdx": "LGPL-2.1", "action": "block"},
    "psycopg": {"spdx": "LGPL-3.0-only", "action": "block"},
    "docker.sock": {"spdx": "proprietary-daemon", "action": "block"},
    "nv_build-cloud": {"spdx": "cloud-egress", "action": "block"},
    "npx-skills-add": {"spdx": "remote-install", "action": "block"},
}

# 15-host HarnessCheck specification
HOST_LIMITS: dict[str, dict[str, Any]] = {
    "claude-code": {"max_bytes": 65536, "max_lines": 2500},
    "codex": {"max_bytes": 65536, "max_lines": 2500},
    "copilot-cli": {"max_utf16_desc": 1024, "max_skills": 32},
    "hermes": {"max_trigger_chars": 57, "max_dirs": 4},
    "openclaw": {"max_bytes": 65536},
    "opencode": {"max_bytes": 51200, "max_lines": 2000},
    "pi": {"max_bytes": 65536},
    "gemini-cli": {"max_bytes": 65536},
    "antigravity": {"max_bytes": 65536},
    "cursor": {"max_bytes": 65536},
    "grok-build-1.0.77": {"max_bytes": 65536},
    "grok-bot": {"max_bytes": 65536},
    "openbot-sqlite": {"max_bytes": 65536},
    "aider": {"max_bytes": 65536},
    "gemini-app-zip": {"max_zip_entries": 88},
}

_ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060\u202a-\u202e]")
_UNBOUNDED_RETRY = re.compile(r"while\s+True\s*:|retry\s*=\s*infinity|max_retries\s*=\s*-1", re.I)


@dataclass
class ParsedSkill:
    frontmatter: dict[str, str]
    body: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _is_allowed_loopback_url(url: str) -> bool:
    if not isinstance(url, str) or not url or "\\" in url or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        return False
    try:
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").casefold()
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme.casefold() not in {"http", "https"}:
        return False
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False
    return host in ALLOWED_LOOPBACK_HOSTS and port in ALLOWED_LOOPBACK_PORTS


def check_spdx_and_egress(sources: list[dict[str, str]], urls: list[str] | None = None) -> list[str]:
    """Enforce 9-source SPDX allowlist (fail-closed on missing SPDX) and local loopback-only egress."""
    violations: list[str] = []
    for src in sources:
        name = str(src.get("name") or "").strip().lower()
        norm_name = re.sub(r"[\s_]+", "-", name)
        spdx = str(src.get("spdx") or "").strip()
        if any(bt in norm_name for bt in BLOCKED_TOOLS):
            violations.append(f"BLOCKED_SOURCE:{name}")
        if not spdx:
            violations.append(f"MISSING_SPDX:{name}")
        elif spdx in BLOCKED_LICENSES:
            violations.append(f"BLOCKED_SPDX:{name}:{spdx}")
        elif spdx not in ALLOWED_SPDX:
            violations.append(f"UNAPPROVED_SPDX:{name}:{spdx}")
    for url in urls or []:
        if not _is_allowed_loopback_url(url):
            violations.append(f"EGRESS_BLOCKED:{url}")
    return violations


def parse_frontmatter_strict(markdown: str) -> ParsedSkill:
    """Strict unique-key YAML frontmatter parser (fixes last_key_wins=True)."""
    norm = markdown.replace("\r\n", "\n")
    pre_errors = ["ZERO_WIDTH_SMUGGLING"] if _ZERO_WIDTH.search(norm) else []
    if not norm.startswith("---\n"):
        return ParsedSkill({}, norm, errors=[*pre_errors, "MISSING_FRONTMATTER"])
    m_end = re.search(r"(?:^|\n)---(?:\n|$)", norm[4:])
    if m_end is None:
        return ParsedSkill({}, norm, errors=[*pre_errors, "UNTERMINATED_FRONTMATTER"])
    raw_yaml = norm[4 : 4 + m_end.start()]
    body = norm[4 + m_end.end() :].lstrip("\n")
    fm: dict[str, str] = {}
    errors: list[str] = list(pre_errors)
    warnings: list[str] = []
    active_block_key: str | None = None
    block_lines: list[str] = []

    def _flush_block() -> None:
        nonlocal active_block_key, block_lines
        if active_block_key is not None and block_lines:
            fm[active_block_key] = " ".join(block_lines).strip()
        active_block_key = None
        block_lines = []

    for line in raw_yaml.splitlines():
        if not line.strip():
            continue
        if line[0] in (" ", "\t"):
            if active_block_key is not None:
                block_lines.append(line.strip())
            continue
        _flush_block()
        if line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            warnings.append(f"UNPARSED_LINE:{line[:40]}")
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if key in fm:
            errors.append(f"DUPLICATE_YAML_KEY:{key}")
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            warnings.append(f"OUTER_QUOTED_VALUE:{key}")
            val = val[1:-1]
        if val in ("|", "|-", ">", ">-"):
            warnings.append(f"BLOCK_SCALAR_VALUE:{key}")
            active_block_key = key
            block_lines = []
        fm[key] = val
    _flush_block()
    if _UNBOUNDED_RETRY.search(body):
        warnings.append("UNBOUNDED_RETRY_PATTERN")
    return ParsedSkill(fm, body, errors=errors, warnings=warnings)


def score_tier1(skill: ParsedSkill, pass_threshold: float = 70.0) -> dict[str, Any]:
    """4D Tier-1 quality scorer: 0.35*corr + 0.25*disc + 0.25*rel + 0.15*eff."""
    name = skill.frontmatter.get("name", "")
    desc = skill.frontmatter.get("description", "")
    correctness = 100.0 if (name and not skill.errors) else max(0.0, 60.0 - 20.0 * len(skill.errors))
    discoverability = 100.0 if (12 <= len(desc) <= 200) else 65.0 if desc else 20.0
    if any(w.startswith("OUTER_QUOTED_VALUE:description") for w in skill.warnings):
        discoverability = max(0.0, discoverability - 15.0)
    reliability = 100.0 - 20.0 * sum(1 for w in skill.warnings if w == "UNBOUNDED_RETRY_PATTERN")
    reliability = max(0.0, reliability - 15.0 * len(skill.errors))
    body_bytes = len(skill.body.encode("utf-8"))
    efficiency = 100.0 if body_bytes <= 16384 else 75.0 if body_bytes <= 51200 else 40.0
    total = round(0.35 * correctness + 0.25 * discoverability + 0.25 * reliability + 0.15 * efficiency, 2)
    return {
        "score": total,
        "pass": total >= pass_threshold and not skill.errors,
        "components": {
            "correctness": correctness,
            "discoverability": discoverability,
            "reliability": reliability,
            "efficiency": efficiency,
        },
    }


def harness_check_15(
    skill: ParsedSkill,
    *,
    skill_count: int = 1,
    dir_count: int = 1,
    zip_entries: int = 1,
    nested_collision: bool = False,
    dmi_ignored: bool = False,
    strict_harness: bool = True,
) -> dict[str, Any]:
    """15-host HarnessCheck with strict non-zero exit (1=not_loaded, 2=degraded)."""
    desc = skill.frontmatter.get("description", "")
    first_clause = re.split(r"[.;(]| - ", desc, maxsplit=1)[0].strip()
    desc_utf16 = len(desc.encode("utf-16-le")) // 2
    body_bytes = len(skill.body.encode("utf-8"))
    body_lines = skill.body.count("\n") + 1
    results: dict[str, str] = {}
    for host, lim in HOST_LIMITS.items():
        status = "loaded"
        if skill.errors:
            status = "not_loaded"
        elif "max_bytes" in lim and body_bytes > lim["max_bytes"]:
            status = "degraded"
        elif "max_lines" in lim and body_lines > lim["max_lines"]:
            status = "degraded"
        elif "max_utf16_desc" in lim and desc_utf16 > lim["max_utf16_desc"]:
            status = "degraded"
        elif "max_skills" in lim and skill_count > lim["max_skills"]:
            status = "degraded"
        elif "max_trigger_chars" in lim and len(first_clause) > lim["max_trigger_chars"]:
            status = "degraded"
        elif "max_dirs" in lim and dir_count > lim["max_dirs"]:
            status = "degraded"
        elif "max_zip_entries" in lim and zip_entries > lim["max_zip_entries"]:
            status = "not_loaded"
        if nested_collision or dmi_ignored:
            if status == "loaded":
                status = "degraded"
        results[host] = status
    flags = []
    if nested_collision:
        flags.append("NESTED_SKILL_COLLISION")
    if dmi_ignored:
        flags.append("DMI_IGNORED")
    if any(v == "not_loaded" for v in results.values()):
        exit_code = 1
    elif any(v == "degraded" for v in results.values()):
        exit_code = 2
    else:
        exit_code = 0
    return {
        "hosts": results,
        "flags": flags,
        "exit_code": exit_code if strict_harness else 0,
    }


def fourgram_jaccard(text_a: str, text_b: str) -> float:
    """Offline Tier-2 4-gram Jaccard overlap between two skill bodies/descriptions."""
    toks_a = re.findall(r"[a-z0-9_]+", text_a.lower())
    toks_b = re.findall(r"[a-z0-9_]+", text_b.lower())
    set_a = {tuple(toks_a[i : i + 4]) for i in range(max(0, len(toks_a) - 3))}
    set_b = {tuple(toks_b[i : i + 4]) for i in range(max(0, len(toks_b) - 3))}
    if not set_a or not set_b:
        return 0.0
    return round(len(set_a & set_b) / len(set_a | set_b), 4)


def hesterberg_paired_bootstrap_ci(
    deltas: list[float],
    *,
    n_boot: int = 500,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, float]:
    """Small-n Student-t expanded-percentile paired bootstrap CI."""
    n = len(deltas)
    if n < 2:
        raise ValueError("Need at least 2 paired deltas")
    if n_boot < 100 or not (0.0 < alpha < 1.0):
        raise ValueError("n_boot must be >= 100 and alpha in (0, 1)")
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(deltas) for _ in range(n)) / n for _ in range(n_boot))
    # Expanded percentile factor sqrt(n/(n-1)) for small-n bias reduction
    scale = math.sqrt(n / (n - 1))
    mid = statistics.mean(deltas)
    lo_raw = means[int((alpha / 2) * (n_boot - 1))]
    hi_raw = means[int((1 - alpha / 2) * (n_boot - 1))]
    return {
        "mean": round(mid, 4),
        "ci_low": round(mid + (lo_raw - mid) * scale, 4),
        "ci_high": round(mid + (hi_raw - mid) * scale, 4),
    }


def abba_order_bias_ok(ab_scores: list[float], ba_scores: list[float], max_gap: float = 0.15) -> bool:
    """Return True if AB vs BA ordering gap is within acceptable bias bound."""
    if not ab_scores or not ba_scores:
        return False
    return abs(statistics.mean(ab_scores) - statistics.mean(ba_scores)) <= max_gap


def verify_ce_epoch_survival(events: list[dict[str, Any]], canary: str) -> bool:
    """Verify ATIF efficiency_tokens present and non-empty CE-EPOCH canary survived compaction."""
    if not isinstance(canary, str) or not canary.strip():
        return False
    has_tokens = all(
        isinstance(e.get("efficiency_tokens"), int)
        and not isinstance(e.get("efficiency_tokens"), bool)
        and e["efficiency_tokens"] >= 0
        for e in events
    )
    has_canary = any(canary in str(e.get("text", "")) for e in events)
    return has_tokens and has_canary
