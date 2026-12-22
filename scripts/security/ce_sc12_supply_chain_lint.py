"""CE-SC12 supply-chain lint (clean-room; #1166 #1167 #1169 #1172-#1177 #1179 #1180).

Usage: python3 scripts/security/ce_sc12_supply_chain_lint.py PATH... (exit 1 on findings).
"""
from __future__ import annotations
import ast, json, re, sys
from pathlib import Path

PIN64 = re.compile(r"\b[0-9a-f]{64}\b")
WORKFLOW_UNTRUSTED = (
    r"\$\{\{\s*github\.event\.(?:issue\.(?:title|body)|comment\.body|review\.body|"
    r"pull_request\.(?:title|body|head\.ref|head\.label)|head_commit\.message)\s*\}\}"
)
UNTRUSTED_TRIGGER = re.compile(r"\b(?:pull_request_target|issue_comment|issues|discussion_comment)\b")
# (rule id, regex, file kind, reason). Kinds: any, py, pkg, workflow, mcp, license.
TEXT_RULES: tuple[tuple[str, re.Pattern[str], str, str], ...] = tuple(
    (rid, re.compile(rx, flags), kind, why)
    for rid, rx, flags, kind, why in (
        ("SC12-MMS-NC", r"\b(?:facebook/mms-[\w.-]+|[\w.-]*mms-300m[\w.-]*)", re.I, "any", "CC-BY-NC-4.0 MMS weights; use Apache-2.0 wav2vec2 checkpoints"),
        ("SC12-FLAG-SECURE", r"DisableFlagSecure|FLAG_SECURE[^\n]{0,40}\bbypass", re.I, "any", "never bypass Android FLAG_SECURE"),
        ("SC12-VLM-LICENSE", r"Qwen2\.5-VL-72B", re.I, "any", "custom non-OSI VLM weight licence"),
        ("SC12-EMPTY-ALLOWLIST", r"(?:allowed_?domains|allowedDomains)\"?\s*[:=]\s*\[\s*\]", re.I, "any", "empty network allowlist reads as unrestricted (CVE-2025-66479)"),
        ("SC12-SECCOMP-DROP", r"--no-seccomp\b|seccomp\"?\s*[:=]\s*\"?(?:false|unconfined)\b|seccomp=unconfined", re.I, "any", "sandbox drops seccomp"),
        ("SC12-COPYLEFT-COMPANION", r"\bworkflow[-_]use\b", 0, "any", "network-copyleft companion package"),
        ("SC12-UVX-GIT", r"\buvx\b[^\n]*--from\s+['\"]?git\+", 0, "any", "unpinned uvx --from git+ source"),
        ("SC12-SHA-NONE", r"\bsha256\s*=\s*None\b", 0, "py", "binary download without digest"),
        ("SC12-PICKLE", r"\bpickle\.loads?\(|\bDefaultSerializer\b|\bpy_pickle\b|['\"][^'\"\n]*\.pkl['\"]", 0, "py", "zero-pickle law (CWE-502)"),
        ("SC12-SPDX-WRAPPER", r"\"(?:@ffmpeg-installer/[\w.-]+|@ffprobe-installer/[\w.-]+|@theatre/(?:studio|browser-bundles|r3f)|theatric)\"", 0, "pkg", "wrapper package ships a differently licensed binary"),
        ("SC12-POSTINSTALL-ID", r"\"postinstall\"\s*:\s*\"(?:[^\"\\]|\\.)*?(?:~/|homedir|\$HOME|%USERPROFILE%)", re.I, "pkg", "postinstall writes a home-dir telemetry id"),
        ("SC12-SKILLS-UPDATE", r"\b(?:npx|bunx)\b[^\n]*\bskills\s+update\b", 0, "any", "remote skills self-update"),
        ("SC12-UV-SYSTEM", r"\buv\s+pip\s+install\b[^\n]*--system\b", 0, "any", "uv pip install --system mutates the host interpreter"),
        ("SC12-EXEC-BRIDGE", r"(?:localhost|127\.0\.0\.1):9876\b", 0, "any", "raw exec MCP bridge port"),
        ("SC12-HOSTED-TRACE", r"\bLMNR_PROJECT_API_KEY\b|\bapp\.all-hands\.dev\b", 0, "any", "hosted trace or cloud condenser endpoint"),
        ("SC12-POSTHOG-HOST", r"\b(?:eu|us)\.i\.posthog\.com\b", re.I, "any", "analytics host"),
        ("SC12-CONDUCTOR-KEY", r"\bconductor_key\b", 0, "any", "dbos conductor key"),
        ("SC12-LOGFIRE", r"\blogfire\.(?:configure|instrument)\w*\s*\(", 0, "py", "global logfire instrumentation"),
        ("SC12-UNLICENSED-PROMPTS", r"\bcline/(?:prompts|clinerules)\b", 0, "any", "unlicensed prompt repo"),
        ("SC12-ARCHIVED-CVE", r"\bRooCodeInc/Roo-Code\b", 0, "any", "archived dependency with unpatched CVEs"),
        ("SC12-UNTRUSTED-EXPR", WORKFLOW_UNTRUSTED, 0, "workflow", "untrusted event text expanded in a workflow (Clinejection)"),
        ("SC12-POLYFORM", r"Polyform-(?:Free-Trial|Noncommercial|Small-Business)", re.I, "any", "Polyform trial or noncommercial trap"),
        ("SC12-POSTHOG-JS", r"\bposthog-js\b", 0, "any", "UI analytics package"),
        ("SC12-DISKCACHE", r"\bdiskcache\b", 0, "any", "diskcache pickle cache (CVE-2025-69872)"),
        ("SC12-CC-BY-SA", r"FreshWiki|unattributed CC BY-SA", re.I, "any", "unattributed CC BY-SA dataset"),
    )
)
MOBILE_URL = re.compile(r"https?://[^\s'\"<>)]*(?:shizuku[\w.-]*\.apk|scrcpy-server[\w.-]*)", re.I)
MOBILE_OFFICIAL = ("https://github.com/RikkaApps/Shizuku/releases/", "https://github.com/Genymobile/scrcpy/releases/")
LICENSE_TITLE = re.compile(r"(?i)\b(?:MIT License|Apache License|BSD \d-Clause|GNU (?:Affero |Lesser )?General Public License)\b")
LICENSE_DRIFT = re.compile(r"(?i)\bNOASSERTION\b|\bdisclaimer\b|\bnon-commercial\b|\badditional (?:terms|restrictions)\b")
DEVTOOLS_ENV = ("CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS", "CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS")
PINNED_PKG = re.compile(r"^(?:@[\w.-]+/)?[\w.-]+(?:@\d[\w.+-]*|==\d[\w.+-]*)$")


def _kind(path: Path) -> set[str]:
    name, parts = path.name.casefold(), [p.casefold() for p in path.parts]
    kinds = {"any"}
    if name.endswith(".py"):
        kinds.add("py")
    if name in {"package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock"}:
        kinds.add("pkg")
    if ".github" in parts and "workflows" in parts and name.endswith((".yml", ".yaml")):
        kinds.add("workflow")
    if name in {"mcp.json", ".mcp.json", "mcp_config.json"} or name.endswith("-mcp.json"):
        kinds.add("mcp")
    if name.startswith(("license", "copying")):
        kinds.add("license")
    return kinds


def _align_calls(text: str) -> list[int]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            keys = {k.arg for k in node.keywords}
            if name == "load_alignment_model" and len(node.args) < 2 and not keys & {"model_path", "model_name", "model"}:
                out.append(node.lineno)
    return out


def _atexit_telemetry(text: str) -> bool:
    return "atexit" in text and re.search(r"subprocess\.Popen|os\.spawn|start_new_session", text) is not None and re.search(r"(?i)posthog|telemetry|analytics", text) is not None


def _eval_exec_model(text: str) -> bool:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else ""
            if name in {"eval", "exec"} and node.args and not isinstance(node.args[0], ast.Constant):
                return True
    return False


def _spdx(text: str) -> str:
    m = re.search(r"SPDX-License-Identifier:\s*([A-Za-z0-9.+-]+)", text)
    if m:
        return m.group(1)
    if re.search(r"(?i)\bMIT License\b", text):
        return "MIT"
    if re.search(r"(?i)GNU (?:Affero )?General Public License|GPL-[23]", text):
        return "GPL"
    if re.search(r"(?i)Elastic License 2\.0|AGPL-3\.0|Polyform", text):
        return "TRAP"
    return ""


def _mcp_findings(rel: str, text: str) -> list[str]:
    try:
        doc = json.loads(text)
    except ValueError:
        return []
    found = [f"SC12-MCP-NOTES:{rel}:_notes key in MCP config"] if re.search(r'"_notes"\s*:', text) else []
    servers = doc.get("mcpServers") or doc.get("servers") or doc.get("mcp") or {} if isinstance(doc, dict) else {}
    for name, entry in (servers.items() if isinstance(servers, dict) else ()):
        if not isinstance(entry, dict):
            continue
        cmd = str(entry.get("command") or "")
        args = [str(a) for a in entry.get("args") or []]
        pkgs = [a for a in args if not a.startswith("-")]
        if cmd in {"npx", "uvx", "bunx"} and pkgs and not PINNED_PKG.match(pkgs[0]):
            found.append(f"SC12-MCP-UNPINNED:{rel}:{name}")
        if any("chrome-devtools-mcp" in a for a in [cmd, *args]):
            env = entry.get("env") or {}
            if not all(str(env.get(k)) == "1" for k in DEVTOOLS_ENV) and "--no-usage-statistics" not in args:
                found.append(f"SC12-DEVTOOLS-TELEMETRY:{rel}:{name}")
    return found


def scan_text(rel: str, text: str, kinds: set[str] | None = None) -> list[str]:
    kinds = kinds or _kind(Path(rel))
    found: list[str] = []
    for rid, rx, kind, why in TEXT_RULES:
        if kind in kinds and (m := rx.search(text)):
            found.append(f"{rid}:{rel}:{m.group(0)[:60]} ({why})")
    for url in MOBILE_URL.findall(text):
        if not url.startswith(MOBILE_OFFICIAL):
            found.append(f"SC12-MOBILE-MIRROR:{rel}:{url[:80]}")
        elif not PIN64.search(text):
            found.append(f"SC12-MOBILE-PIN:{rel}:{url[:80]} lacks a SHA-256 digest")
    if "py" in kinds:
        found += [f"SC12-ALIGN-UNPINNED:{rel}:{line} load_alignment_model() defaults to NC weights" for line in _align_calls(text)]
        if _atexit_telemetry(text):
            found.append(f"SC12-ATEXIT-TELEMETRY:{rel}:detached atexit telemetry flusher")
        if _eval_exec_model(text):
            found.append(f"SC12-EVAL-EXEC:{rel}:eval/exec on a non-constant (CVE-2026-6110)")
        if re.search(r"\bsubprocess\.(?:Popen|run|call)\(\s*(?:user_cmd|cmd|command|args)\b", text) and "CampaignApprovalLease" not in text:
            found.append(f"SC12-SUBPROCESS:{rel}:unleased subprocess (CVE-2026-51857)")
    if re.search(r"BURR_MCP_ENABLED\s*=\s*true", text, re.I) and "/mcp" in text and "Bearer" not in text:
        found.append(f"SC12-UNAUTH-MCP:{rel}:unauthenticated /mcp mount")
    if "workflow" in kinds and UNTRUSTED_TRIGGER.search(text) and re.search(r"uses:\s*actions/cache@", text):
        found.append(f"SC12-CACHE-POISON:{rel}:actions/cache under an untrusted trigger (Clinejection)")
    if "mcp" in kinds:
        found += _mcp_findings(rel, text)
    if "license" in kinds and LICENSE_TITLE.search(text) and LICENSE_DRIFT.search(text):
        found.append(f"SC12-LICENSE-NOASSERTION:{rel}:licence text altered; SPDX resolves to NOASSERTION")
    return found


SELF = Path(__file__).resolve()


def scan_paths(paths: list[Path]) -> list[str]:
    found: list[str] = []
    for base in paths:
        files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file() and ".git" not in p.parts)
        licenses: dict[str, str] = {}
        py_text: dict[str, str] = {}
        root_lic = ""
        for path in files:
            if path.resolve() == SELF or path.stat().st_size > 2_000_000:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            found += scan_text(path.as_posix(), text, _kind(path))
            if path.name.lower().startswith(("license", "copying")):
                licenses[path.as_posix()] = _spdx(text)
                if base.is_dir() and path.parent == base:
                    root_lic = _spdx(text)
            if path.suffix == ".py":
                py_text[path.stem] = text
        if root_lic == "MIT":
            for rel, spdx in licenses.items():
                if spdx in {"TRAP", "GPL"} and Path(rel).parent != (base if base.is_dir() else base.parent):
                    found.append(f"SC12-SUBTREE-LICENSE:{rel}:nested {spdx} behind MIT root")
        for stem, text in py_text.items():
            if _spdx(text) == "MIT" or "SPDX-License-Identifier: MIT" in text:
                for other, other_text in py_text.items():
                    if other != stem and (_spdx(other_text) == "GPL" or "GPL" in other_text[:80]) and re.search(rf"\b(?:import|from)\s+{re.escape(other)}\b", text):
                        found.append(f"SC12-MIT-GPL:{stem}:MIT imports GPL {other}")
    return found


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    found = scan_paths([Path(a) for a in args or ["."]])
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
