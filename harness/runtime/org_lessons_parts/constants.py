"""Organization Lessons Hub (#474). Shared constants."""
from __future__ import annotations
SCHEMA_VERSION = 1
ORG_HUB_FILENAME = "org-hub.json"
ORG_LESSONS_DIRNAME = "org-lessons"
STATE_DIRNAME = ".chaos-engine-state"
ORG_HUB_STATE = ("org-hub",)
CONSENT_FILENAME = "org-hub-consent.json"
# REQ-1 / REQ-2 org-hub.json schema.
CONFIG_REQUIRED = ("schema", "hubId", "url")
CONFIG_FIELDS = frozenset(
    {
        "schema",
        "hubId",
        "url",
        "branch",
        "packRef",
        "contribute",
        "consume",
        "requireSigned",
        "allowEnforce",
        "syncOnUpgrade",
        "allowedHosts",
    }
)
FORBIDDEN_CONFIG_FIELDS = frozenset(
    {
        "auth",
        "token",
        "accessToken",
        "authToken",
        "apiKey",
        "api_key",
        "secret",
        "password",
        "credential",
        "credentials",
        "username",
        "user",
        "privateKey",
        "private_key",
        "key",
    }
)
ENV_OPT_OUT = "CHAOS_ENGINE_ORG_HUB"
# REQ-3 lesson schema v1.
LESSON_REQUIRED = (
    "schema",
    "id",
    "title",
    "scope",
    "trigger",
    "rule",
    "rationale",
    "evidence",
    "confidence",
    "confirmations",
    "status",
    "enforcement",
    "supersedes",
    "conflictsWith",
    "sourceHash",
    "harnessVersion",
    "created",
    "provenance",
)
LESSON_FIELDS = frozenset(LESSON_REQUIRED)
SCOPE_LEVELS = frozenset({"org", "team", "tech", "domain"})
SCOPE_FIELDS = frozenset({"level", "team", "tech", "domain"})
EVIDENCE_KINDS = frozenset({"tests", "ci", "doctor", "review"})
EVIDENCE_FIELDS = frozenset({"kind", "summary"})
CONFIDENCE_LEVELS = frozenset({"low", "medium", "high"})
LESSON_STATUSES = frozenset({"proposed", "active", "deprecated", "retired"})
ENFORCEMENT_LEVELS = frozenset({"advisory", "org"})
PROVENANCE_FIELDS = frozenset({"origin", "trust", "verifiedBy", "verifiedAt"})
ID_RE = "ol-"
MAX_BODY_CHARS = 2000
MAX_FENCED_BLOCK_LINES = 10
# REQ-4 / REQ-5 redaction + egress.
BUILTIN_PUBLIC_HOSTS = (
    "github.com",
    "docs.python.org",
    "developer.mozilla.org",
    "en.wikipedia.org",
    "kubernetes.io",
    "spec.openapis.org",
    "w3.org",
    "datatracker.ietf.org",
)
PROVIDER_TOKEN_PREFIXES = (
    "ghp_",
    "gho_",
    "ghu_",
    "ghs_",
    "ghr_",
    "github_pat_",
    "sk-",
    "sk_",
    "xoxb-",
    "xoxp-",
    "xoxa-",
    "xoxr-",
    "xoxs-",
    "xoxe-",
    "AKIA",
    "ASIA",
    "AGPA",
    "AIDA",
    "AROA",
    "AIPA",
    "ANPA",
    "ANVA",
    "AIza",
    "glpat-",
    "glptt-",
    "gloas-",
    "shpat_",
    "shpss_",
    "shppa_",
    "GOCSPX-",
    "ya29.",
    "hf_",
    "npm_",
    "pypi-",
    "dop_v1_",
    "sbp_",
    "key-",
    "Bearer ",
    "bearer ",
)
# REQ-8 core gates that may never be disabled by a lesson.
CORE_GATES = (
    "delete-check",
    "delete check",
    "secret_guard",
    "secret-guard",
    "plan gate",
    "plan-gate",
    "pre-push",
    "prepush",
    "review gate",
    "review-gate",
)
CORE_GATE_DISABLE_WORDS = (
    "skip",
    "disable",
    "bypass",
    "ignore",
    "turn off",
    "turned off",
    "shut off",
    "deactivate",
    "no-verify",
    "no verify",
    "don't run",
    "do not run",
    "never run",
    "without running",
    "not required",
    "not needed",
    "is optional",
    "are optional",
    "off",
)
GIT_TIMEOUT = 10
RENAME_RETRIES = 5
OUTBOX_STATE = "outbox"
QUARANTINE_STATE = "quarantine"
