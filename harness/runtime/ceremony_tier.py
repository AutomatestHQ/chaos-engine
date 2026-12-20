"""Ceremony tier decided once from the request, the tree, and the planned change.

high-risk (payments, auth, secrets) wins over size. A near-empty repo plus a
one-sentence request is small. A large repo is normal. Over-budget is a warning.
"""
from __future__ import annotations
import json
import re
from pathlib import Path
TIERS = ("small", "normal", "high-risk")
NEAR_EMPTY_LOC = 300
LARGE_LOC = 2000
SMALL_FILES = 3
SMALL_LINES = 300
CALL_BUDGET = {"small": 6, "normal": 15}
CHAR_BUDGET = {"small": 20000, "normal": 60000}
REF_BUDGET = {"small": 2}
_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".chaos-engine", "dist", "build"}
_SUFFIXES = {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".rb", ".c", ".h", ".css", ".html"}
_INTEGRATIONS = ("postgres", "postgresql", "kafka", "redis", "kubernetes", "graphql", "firebase", "dynamodb")
# Same path tokens and suffixes as runtime/review_packet.py. Keywords stay request-only.
_MONEY_PATHS = (
    "payment", "payments", "billing", "invoice", "invoices", "checkout",
    "wallet", "refund", "refunds", "payout", "payouts",
)
_MONEY_WORDS = ("stripe", "paypal", "braintree", "charge_amount", "purchase_order")
_AUTH_PATHS = (
    "auth", "oauth", "login", "logins", "signin", "sign-in", "session",
    "sessions", "jwt", "sso", "saml", "password", "passwords",
)
_AUTH_WORDS = ("oauth", "openid", "jsonwebtoken")
_SECRET_PATHS = (
    "secret", "secrets", "secret-guard", "secret_guard", "vault",
    "credentials", "api-key", "api_key", "apikey",
)
_SECRET_WORDS = ("api_key", "client_secret", "private_key")
_RISK = (
    ("money", _MONEY_PATHS, _MONEY_WORDS),
    ("auth", _AUTH_PATHS, _AUTH_WORDS),
    ("secrets", _SECRET_PATHS, _SECRET_WORDS),
)
_RISK_SUFFIXES = (".env.local", ".env", ".pem", ".p12", ".key")
def _whole_word(text: str, token: str) -> bool:
    return re.search(rf"(?i)(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text or "") is not None
def product_loc(root: Path, *, stop_at: int = LARGE_LOC) -> int:
    """Non-blank product lines. Stops at the large-repo threshold."""
    base = Path(root)
    if not base.is_dir():
        return 0
    total = 0
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _SKIP for part in path.relative_to(base).parts):
            continue
        if path.suffix.lower() not in _SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            if not line.strip():
                continue
            total += 1
            if total >= stop_at:
                return total
    return total
def _path_names(path: str) -> set[str]:
    """Path segments plus the filename stem, matching review_packet."""
    normalized = str(path or "").replace("\\", "/").strip()
    parts = [part for part in normalized.split("/") if part not in {"", "."}]
    names = {part.casefold() for part in parts}
    if parts:
        filename = parts[-1]
        stem = filename.rsplit(".", 1)[0] if "." in filename else filename
        if stem:
            names.add(stem.casefold())
    return names
def _risk_reasons(request: str, paths: list[str]) -> list[str]:
    found: set[str] = set()
    blob = request or ""
    names: set[str] = set()
    for path in paths:
        names.update(_path_names(path))
        normalized = str(path or "").replace("\\", "/")
        filename = normalized.rsplit("/", 1)[-1].casefold()
        if any(filename.endswith(suffix) for suffix in _RISK_SUFFIXES):
            found.add("secrets")
        if "runtime/secret_guard.py" in normalized.casefold():
            found.add("secrets")
    for category, path_tokens, keywords in _RISK:
        if names.intersection(token.casefold() for token in path_tokens):
            found.add(category)
        words = path_tokens + keywords
        if any(_whole_word(blob, token) for token in words):
            found.add(category)
    if not found:
        return []
    return [f"high-risk signals: {', '.join(sorted(found))}"]
def _one_sentence(request: str) -> bool:
    text = (request or "").strip()
    if not text:
        return False
    chunks = [part for part in re.split(r"[.!?]+", text) if part.strip()]
    return len(chunks) <= 1 and len(text.split()) <= 30
def _integration(request: str) -> bool:
    return any(_whole_word(request or "", token) for token in _INTEGRATIONS)
def _planned_small(planned_files: int | None, planned_lines: int | None) -> bool | None:
    if planned_files is None and planned_lines is None:
        return None
    files = 0 if planned_files is None else planned_files
    lines = 0 if planned_lines is None else planned_lines
    return files <= SMALL_FILES and lines <= SMALL_LINES
def classify_task(
    request: str,
    root: Path | None = None,
    paths: list[str] | None = None,
    planned_files: int | None = None,
    planned_lines: int | None = None,
) -> dict:
    """Return ``{tier, reasons}``. high-risk wins over a near-empty tree."""
    planned = [str(item) for item in (paths or [])]
    risk = _risk_reasons(request or "", planned)
    if risk:
        return {"tier": "high-risk", "reasons": risk}
    loc = product_loc(root) if root is not None else 0
    planned_small = _planned_small(planned_files, planned_lines)
    normal: list[str] = []
    if loc >= LARGE_LOC:
        normal.append(f"large repo ({loc} non-blank lines)")
    if planned_small is False:
        normal.append("planned change exceeds 3 files or 300 lines")
    if normal:
        return {"tier": "normal", "reasons": normal}
    small: list[str] = []
    if planned_small is True:
        small.append("planned change is at most 3 files and 300 lines")
    if loc < NEAR_EMPTY_LOC and _one_sentence(request or "") and not _integration(request or ""):
        small.append("near-empty repo and a one-sentence request")
    if small:
        return {"tier": "small", "reasons": small}
    return {"tier": "normal", "reasons": ["request is not a one-sentence near-empty task"]}
def tier_path(root: Path) -> Path:
    return Path(root) / ".chaos-engine-state" / "tier.json"
def load_tier(root: Path) -> dict | None:
    path = tier_path(root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("tier") not in TIERS:
        return None
    reasons = payload.get("reasons")
    if not isinstance(reasons, list):
        reasons = []
    return {"tier": payload["tier"], "reasons": [str(item) for item in reasons]}
def record_tier(root: Path, decision: dict) -> Path:
    """Write the tier and reasons once the classifier has decided."""
    path = tier_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"tier": decision.get("tier"), "reasons": list(decision.get("reasons") or [])}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
def small_entry_text() -> str:
    """Compact entry for a small tier. Stays under 4000 characters."""
    return (
        "ChaosEngine tier: small\n"
        "Iron laws: one owner for identity, ponytail, and ethics. "
        "Irreversible actions need explicit owner authority.\n"
        "Guards stay on in every tier: delete guard, secret guard, and ethics check.\n"
        "Light path: REQUIREMENTS.md when the request is vague, tests, one read-only review, pre-done.\n"
        "Do not read .chaos-engine/hooks/*.py or runtime/*.py to satisfy a gate; "
        "run the gate command or --explain.\n"
        "Memory save: python3 .chaos-engine/tool.py memory save --template\n"
        "Then: python3 .chaos-engine/tool.py memory save --dry-run --stdin\n"
        "Review: subagent type chaos-engine-reviewer, adversarial review, no product-file change. "
        "A small read-only reviewer does not need a paid-rung receipt.\n"
        "Headless review is a blocking wait of 300s. "
        "Headless entry does not block on a question. Record assumptions and continue.\n"
        "Lazy references stay unloaded until a trigger: ui-delivery on a browser check, "
        "retrieve-first before a broad search, delivery-cycle before review, "
        "complexity-gate when a plan is required, bot-entry on a bot host, "
        "self-improve after the delivery commit, bigger-picture-first when blast radius is unclear.\n"
        "Pre-done records ceremony.tier, ceremony.harnessCalls, ceremony.harnessChars, "
        "and ceremony.references. Over budget warns and does not block.\n"
    )
def ceremony_receipt(obs: dict) -> dict:
    """Receipt fields ceremony.tier, harnessCalls, harnessChars, and references."""
    raw = obs.get("ceremony") if isinstance(obs, dict) and isinstance(obs.get("ceremony"), dict) else {}
    source = obs if isinstance(obs, dict) else {}
    tier = str(raw.get("tier") or source.get("tier") or "normal")
    if tier not in TIERS:
        tier = "normal"
    calls = raw.get("harnessCalls", source.get("harnessCalls", 0))
    chars = raw.get("harnessChars", source.get("harnessChars", 0))
    references = raw.get("references", source.get("references", []))
    if isinstance(calls, bool) or not isinstance(calls, int):
        calls = 0
    if isinstance(chars, bool) or not isinstance(chars, int):
        chars = 0
    if not isinstance(references, list):
        references = []
    return {
        "tier": tier,
        "harnessCalls": calls,
        "harnessChars": chars,
        "references": references,
    }
def ceremony_warnings(obs: dict) -> list[str]:
    """Over budget on small or normal warns. It does not belong in the fail list."""
    receipt = ceremony_receipt(obs)
    tier = receipt["tier"]
    warnings: list[str] = []
    call_cap = CALL_BUDGET.get(tier)
    char_cap = CHAR_BUDGET.get(tier)
    ref_cap = REF_BUDGET.get(tier)
    if call_cap is not None and receipt["harnessCalls"] > call_cap:
        warnings.append(f"ceremony warning: harnessCalls {receipt['harnessCalls']} is over {call_cap}")
    if char_cap is not None and receipt["harnessChars"] > char_cap:
        warnings.append(f"ceremony warning: harnessChars {receipt['harnessChars']} is over {char_cap}")
    if ref_cap is not None and len(receipt["references"]) > ref_cap:
        warnings.append(f"ceremony warning: references {len(receipt['references'])} is over {ref_cap}")
    return warnings
