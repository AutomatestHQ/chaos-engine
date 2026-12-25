"""Interactive first-install wizard: exactly three questions.
--yes, a non-TTY, and CI=true skip all questions.
"""
from __future__ import annotations
import os
import shutil
import sys
from pathlib import Path
ROLES = (
    "Developer",
    "Tester",
    "Product Owner",
    "Scrum Master",
    "Full-SDLC Team",
)
HOOKLESS_BOTS = ("Grok Bot", "OpenBot")
DETECTABLE_HOSTS = (
    "claude",
    "codex",
    "grok",
    "gemini",
    "copilot",
    "opencode",
    "cursor",
    "antigravity",
    "grok-bot",
    "openbot",
)
HOST_LABELS = {
    "claude": "Claude Code",
    "codex": "Codex",
    "grok": "Grok",
    "gemini": "Gemini CLI",
    "copilot": "GitHub Copilot",
    "opencode": "OpenCode",
    "cursor": "Cursor",
    "antigravity": "Antigravity",
    "grok-bot": "Grok Bot",
    "openbot": "OpenBot",
}
HOST_ACTIVATION = {
    "claude": "Open Claude Code in this project and use chaos-engine.",
    "codex": "Start Codex in this project and use chaos-engine.",
    "grok": "Open Grok in this project and follow AGENTS.md.",
    "gemini": "Open Gemini CLI in this project and use chaos-engine.",
    "copilot": "Open in a Copilot IDE and use chaos-engine.",
    "opencode": "Open OpenCode in this project and use chaos-engine.",
    "cursor": "Open in Cursor and use chaos-engine.",
    "antigravity": "Open Antigravity (agy) and use chaos-engine.",
    "grok-bot": "Paste the ChaosEngine bot-entry block in Grok Bot.",
    "openbot": "Paste the ChaosEngine bot-entry block in OpenBot.",
}
NEXT_60_SMOKE_PROMPT = (
    "Run a quick ChaosEngine health check and summarize this repo's architecture"
)
def next_60_card(
    host: str,
    *,
    cli: str = "chaos",
    project: str = ".",
    which=shutil.which,
) -> str:
    """The first-minute onboarding card for the host the operator selected."""
    host_id = str(host).strip().casefold()
    label = HOST_LABELS.get(host_id, str(host).strip() or "this host")
    activation = HOST_ACTIVATION.get(
        host_id, f"Open {label} in this project and ask it to use chaos-engine."
    )
    fallback = ""
    if cli == "chaos" and which("chaos") is None:
        fallback = "  (Fallback if `chaos` shim is absent on PATH: python3 .chaos-engine/install.py <cmd>)\n"
    return (
        f"Next 60 seconds ({label}):\n"
        f"  1. Activate: {activation}\n"
        f"  2. Smoke: {NEXT_60_SMOKE_PROMPT}\n"
        f"  3. Health: {cli} doctor --project {project}\n"
        f"  4. Upgrade: {cli} upgrade --project {project}\n"
        f"  5. Uninstall: {cli} uninstall --project {project}\n"
        f"{fallback}"
    )
class WizardResult:
    """Outcome of the three-question wizard.
    ``skipped`` is True when --yes / non-TTY / CI=true means no questions were asked.
    ``answers`` holds the three answers when not skipped.
    """
    def __init__(
        self,
        *,
        skipped: bool,
        answers: dict[str, object] | None = None,
    ) -> None:
        self.skipped = skipped
        self.answers = answers or {}
    @property
    def question_count(self) -> int:
        """Number of questions asked: 0 when skipped, otherwise exactly 3."""
        return 0 if self.skipped else 3
def prompt_skipped(
    *,
    yes: bool = False,
    ci: bool = False,
    tty: bool = False,
) -> bool:
    """True when the wizard should not ask any questions."""
    if yes or ci:
        return True
    return not tty
AGENT_NONINTERACTIVE_ENV_VARS = (
    "ANTIGRAVITY_CONVERSATION_ID",
    "CLAUDECODE",
    "CLAUDE_SESSION_ID",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "GROK_CLI",
    "GROK_SESSION_ID",
    "CURSOR_AGENT",
    "CURSOR_CONVERSATION_ID",
    "OPENCODE_SESSION_ID",
    "GEMINI_CLI",
    "COPILOT_CLI",
    "AIDER",
)
def os_ci(environ: dict[str, str] | None = None) -> bool:
    env = _environ(environ)
    return str(env.get("CI") or "").strip().casefold() in {"1", "true", "yes"}
def os_no_input(environ: dict[str, str] | None = None) -> bool:
    env = _environ(environ)
    return env.get("CHAOS_ENGINE_NO_INPUT") == "1"
def os_noninteractive(environ: dict[str, str] | None = None) -> bool:
    """True when CI, explicit non-interactive flags, or any coding-agent env var is set."""
    env = _environ(environ)
    if os_ci(env) or os_no_input(env):
        return True
    if str(env.get("CHAOS_ENGINE_NONINTERACTIVE") or "").strip().casefold() in {"1", "true", "yes"}:
        return True
    if str(env.get("GIT_TERMINAL_PROMPT") or "").strip() == "0":
        return True
    return any(str(env.get(k) or "").strip() for k in AGENT_NONINTERACTIVE_ENV_VARS)
def _stream_is_tty(stream) -> bool:
    fn = getattr(stream, "isatty", None)
    try:
        return bool(callable(fn) and fn())
    except (OSError, ValueError):
        return False
def _environ(environ: dict[str, str] | None = None) -> dict[str, str]:
    return os.environ if environ is None else environ
def detected_hosts(*, which=shutil.which) -> list[str]:
    """Host ids detected on PATH, in stable order."""
    found: list[str] = []
    for host_id in DETECTABLE_HOSTS:
        if which(host_id) or (host_id == "antigravity" and which("agy")):
            found.append(host_id)
    return found
def hosts_question(
    detected: list[str] | None = None,
    *,
    add_hookless: bool = True,
    which=shutil.which,
) -> dict[str, object]:
    """Question 1: detected hosts pre-checked; hookless bots can be added.
    Detected hosts are pre-checked (selected). Hookless bots are offered but
    not selected by default.
    """
    if detected is None:
        detected = detected_hosts(which=which)
    selected = list(detected)
    available_hookless = list(HOOKLESS_BOTS) if add_hookless else []
    return {
        "question": "Which hosts should ChaosEngine complete?",
        "prechecked": selected,
        "available": available_hookless,
        "selected": selected,
    }
def role_question(role: str | None = None) -> dict[str, object]:
    """Question 2: exactly one of Developer, Tester, Product Owner, Scrum Master, Full-SDLC Team."""
    return {
        "question": "What is your role on this team?",
        "options": list(ROLES),
        "selected": role,
    }
def packs_question(
    project: str | os.PathLike[str],
    *,
    suggested: tuple[str, ...] = (),
) -> dict[str, object]:
    """Question 3: optional packs suggested from the repo scan. No fourth question."""
    project_path = Path(project)
    scan = _repo_scan(project_path)
    return {
        "question": "Which optional packs should be installed?",
        "suggested": list(suggested),
        "repo_scan": scan,
    }
def _repo_scan(project: Path) -> dict[str, object]:
    """Scan the repo for pack signals. Pure filesystem read, no mutation."""
    signals: list[str] = []
    pom = project / "pom.xml"
    if pom.is_file():
        signals.append("maven project")
    package_json = project / "package.json"
    if package_json.is_file():
        signals.append("node project")
    return {
        "signals": signals,
        "packs_available": ["design-skills", "shaft-engine-users"],
    }
def _answer_line(input_stream, environ: dict[str, str] | None = None) -> str:
    """Read one answer line; never block on real sys.stdin in agent/non-TTY runs."""
    if input_stream is None:
        return ""
    if input_stream is sys.stdin and (os_noninteractive(environ) or not _stream_is_tty(input_stream)):
        return ""
    reader = getattr(input_stream, "readline", None)
    if not callable(reader):
        return ""
    try:
        return str(reader() or "")
    except (OSError, ValueError):
        return ""
def _tokens(line: str) -> list[str]:
    return [token for token in line.replace(",", " ").split() if token]
def _chosen_hosts(answer: str, offered: list[str], fallback: list[str]) -> list[str]:
    tokens = _tokens(answer)
    if not tokens:
        return list(fallback)
    known = {name.casefold(): name for name in (*DETECTABLE_HOSTS, *HOOKLESS_BOTS)}
    chosen: list[str] = []
    for token in tokens:
        if token.isdigit():
            index = int(token) - 1
            if 0 <= index < len(offered):
                chosen.append(offered[index])
            continue
        name = known.get(token.casefold())
        if name is not None and name not in chosen:
            chosen.append(name)
    return chosen or list(fallback)
def _chosen_role(answer: str, fallback: str | None) -> str | None:
    token = answer.strip()
    if not token:
        return fallback
    if token.isdigit():
        index = int(token) - 1
        return ROLES[index] if 0 <= index < len(ROLES) else fallback
    for role in ROLES:
        if role.casefold() == token.casefold():
            return role
    return fallback
def _chosen_packs(answer: str, suggested: list[str], available: list[str]) -> list[str]:
    tokens = _tokens(answer)
    if not tokens:
        return []
    known = {name.casefold(): name for name in (*suggested, *available)}
    chosen: list[str] = []
    for token in tokens:
        name = known.get(token.casefold())
        if name is not None and name not in chosen:
            chosen.append(name)
    return chosen
def run_wizard(
    *,
    yes: bool = False,
    ci: bool = False,
    tty: bool = False,
    detected: list[str] | None = None,
    role: str | None = None,
    packs: tuple[str, ...] = (),
    project: str | os.PathLike[str] = ".",
    environ: dict[str, str] | None = None,
    input_stream=None,
    output=None,
) -> WizardResult:
    """Run the three-question wizard.
    Returns a WizardResult with question_count == 3 when not skipped, else 0.
    """
    env = _environ(environ)
    effective_tty = tty and (input_stream is not sys.stdin or _stream_is_tty(input_stream))
    skip = prompt_skipped(
        yes=yes,
        ci=ci or os_noninteractive(env),
        tty=effective_tty,
    )
    if skip:
        return WizardResult(skipped=True)
    answers: dict[str, object] = {}
    hosts_answer = hosts_question(detected=detected)
    role_answer = role_question(role=role)
    packs_answer = packs_question(project=project, suggested=packs)
    hosts_answer["selected"] = _chosen_hosts(
        _answer_line(input_stream, environ=env),
        [*hosts_answer["prechecked"], *hosts_answer["available"]],
        list(hosts_answer["prechecked"]),
    )
    role_answer["selected"] = _chosen_role(_answer_line(input_stream, environ=env), role_answer["selected"])
    packs_answer["selected"] = _chosen_packs(
        _answer_line(input_stream, environ=env),
        list(packs_answer["suggested"]),
        list(packs_answer["repo_scan"]["packs_available"]),
    )
    answers["hosts"] = hosts_answer
    answers["role"] = role_answer
    answers["packs"] = packs_answer
    out = output if output is not None else sys.stdout
    if out is not None:
        for key in ("hosts", "role", "packs"):
            answer = answers[key]
            out.write(f"Q: {answer['question']}\n")
            selected = answer.get("selected") or []
            if isinstance(selected, (list, tuple)):
                out.write(f"  A: {', '.join(str(item) for item in selected) or '(default)'}\n")
            else:
                out.write(f"  A: {selected or '(default)'}\n")
            out.flush()
    return WizardResult(skipped=False, answers=answers)
