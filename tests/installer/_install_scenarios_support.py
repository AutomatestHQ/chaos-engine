"""Installer scenarios through the shipped install.sh entry point.

Each case starts from a clean project and runs ``install.sh`` (or the
installed ``install.py`` for doctor, addons, verify, and uninstall).
"""

from __future__ import annotations
from runtime.repo_layout import runtime_root  # noqa: E402

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bash_path import posix_bash  # noqa: E402
from test_issue33_shaft import (  # noqa: E402
    NEW,
    OLD,
    REPO,
    ROOT,
    _ShaftServer,
    _modules,
    _pom,
)

OFFER = {
    "schemaVersion": 1,
    "framework": "SHAFT_ENGINE",
    "detect": {"manifest": "pom.xml", "groupId": "io.github.shafthq"},
    "agenticInstall": {
        "posix": "touch agentic-offer-ran",
        "nt": "New-Item -ItemType File agentic-offer-ran | Out-Null",
    },
}
DROP_LINE = "ChaosEngine: --without-shaft-engine-users also drops shaft-core-developers"
OFFER_LINE = "ChaosEngine: SHAFT_ENGINE agentic installer was not run (default No)."
PROFILE = {
    "schemaVersion": 1,
    "name": "shaft",
    "repository": "ShaftHQ/SHAFT_ENGINE",
    "defaultBranch": "main",
    "postInstall": {
        "script": "scripts/mcp/install_shaft_agentic_tools.py",
        "args": ["--install-shaft-skills", "--install-shaft-cli"],
    },
}


def _path_without_agent_clis() -> str:
    """Hide host Claude/Codex so doctor does not demand client activation.

    Scenario installs skip tool provisioning and do not activate plugins.
    A detected CLI with no marketplace for this temp project is recovery-required.
    """
    kept: list[str] = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        directory = Path(entry)
        if (directory / "claude").exists() or (directory / "codex").exists():
            continue
        kept.append(entry)
    return os.pathsep.join(kept) or "/usr/bin:/bin"


@pytest.fixture(autouse=True)
def _isolate_home_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_home = Path.home()
    if not os.environ.get("UV_PYTHON_INSTALL_DIR"):
        for cand in (real_home / ".local" / "share" / "chaos-engine" / "python", real_home / ".local" / "share" / "uv" / "python"):
            if cand.is_dir():
                monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", str(cand))
                break
    fake_home = tmp_path / "isolated-home"
    fake_home.mkdir(parents=True, exist_ok=True)
    for var in ("HOME", "USERPROFILE", "CHAOS_ENGINE_USER_HOME"):
        monkeypatch.setenv(var, str(fake_home))
    monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(fake_home / ".local" / "share" / "chaos-engine"))
    monkeypatch.setenv("CHAOS_ENGINE_CONFIG_HOME", str(fake_home / ".config" / "chaos-engine"))
    monkeypatch.setenv("CHAOS_ENGINE_STATE_DIR", str(fake_home / ".local" / "state" / "chaos-engine"))
    monkeypatch.setenv("XDG_DATA_HOME", str(fake_home / ".local" / "share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(fake_home / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(fake_home / ".local" / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(fake_home / ".cache"))
    monkeypatch.setenv("APPDATA", str(fake_home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(fake_home / "AppData" / "Local"))
    for var in ("CODEX_HOME", "COPILOT_HOME", "CLAUDE_CONFIG_DIR", "GEMINI_HOME"):
        monkeypatch.setenv(var, str(fake_home / f".{var.lower()}"))


def _env(tmp_path: Path, origin: str) -> dict[str, str]:
    env = os.environ.copy()
    for key in (
        "CHAOS_ENGINE_ADDONS",
        "CHAOS_ENGINE_NO_AUTO_ADDONS",
        "CHAOS_ENGINE_DRY_RUN",
        "CHAOS_ENGINE_JSON",
        "CHAOS_ENGINE_QUIET",
        "CHAOS_ENGINE_SHAFT_SKILLS_VERSION",
        "CHAOS_ENGINE_KEEP_EDITS",
        "CHAOS_ENGINE_PREREQUISITES",
        "CHAOS_ENGINE_OFFLINE",
        "JAVA_HOME",
    ):
        env.pop(key, None)
    env.update(
        {
            "CI": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "1",
            "CHAOS_ENGINE_NO_INPUT": "1",
            "CHAOS_ENGINE_LOCAL_CLONE": str(ROOT),
            "CHAOS_ENGINE_FIXTURE_ORIGIN": "http://127.0.0.1:1",
            "CHAOS_ENGINE_CACHE_DIR": str(tmp_path / "cache"),
            "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin,
            "PATH": _path_without_agent_clis(),
        }
    )
    return env


def _run(project: Path, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # A cp1252 console decodes the child's UTF-8 arrow unless the child is forced to UTF-8.
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # Catalog default install.scope is user (#595). Scenario fixtures assert a
    # project overlay (.chaos-engine/install.py, manifest), so pin project
    # unless the case already passes --scope.
    scoped = list(args)
    if "--scope" not in scoped:
        scoped.extend(["--scope", "project"])
    return subprocess.run(
        [posix_bash(), str(ROOT / "install.sh"), *scoped],
        cwd=project,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def _cli(project: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    if env is None:
        env = os.environ.copy()
        env.pop("JAVA_HOME", None)
        env["PATH"] = _path_without_agent_clis()
    return subprocess.run(
        [sys.executable, str(project / ".chaos-engine" / "install.py"), *args, "--project", str(project)],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def _seed_host_skills(project: Path) -> tuple[Path, Path]:
    agents = project / ".agents" / "skills" / "local.md"
    claude = project / ".claude" / "skills" / "shaft-cli" / "SKILL.md"
    agents.parent.mkdir(parents=True)
    claude.parent.mkdir(parents=True)
    agents.write_bytes(b"agents\n")
    claude.write_bytes(b"claude-shaft\n")
    return agents, claude


def _assert_host_skills(agents: Path, claude: Path) -> None:
    assert agents.read_bytes() == b"agents\n"
    assert claude.read_bytes() == b"claude-shaft\n"


def _distribution(project: Path) -> str:
    manifest = json.loads((project / ".chaos-engine" / "manifest.json").read_text(encoding="utf-8"))
    return str(manifest["distribution"]["id"])


def _doctor(project: Path) -> dict:
    completed = _cli(project, "doctor", "--json")
    assert completed.returncode == 0, completed.stdout[-2500:] + completed.stderr[-2500:]
    document = json.loads(completed.stdout)
    if document.get("status") != "healthy":
        rows = {
            name: item.get("status")
            for name, item in (document.get("components") or {}).items()
            if isinstance(item, dict) and item.get("status") != "healthy"
        }
        pytest.fail(f"doctor {document.get('status')}: {rows}")
    return document


def _runtime_provision_argv(argv: object) -> bool:
    """True when a doctor child is `python -m venv` or ensurepip (#77)."""
    parts = [str(part) for part in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
    if "ensurepip" in parts:
        return True
    return "-m" in parts and "venv" in parts


def _load_installed_install(project: Path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "ce_installed_doctor_venv", project / ".chaos-engine" / "install.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _addons(project: Path) -> dict:
    completed = _cli(project, "addons", "--json")
    assert completed.returncode == 0, completed.stderr[-2000:]
    return json.loads(completed.stdout)


def _core_tree(project: Path, *, exit_code: int = 0) -> None:
    pack = project / "shaft-skills" / "ce-pack"
    pack.mkdir(parents=True)
    (pack / "profile.json").write_text(json.dumps(PROFILE) + "\n", encoding="utf-8")
    (pack / "entrypoint.md").write_text("entrypoint\n", encoding="utf-8")
    skill = project / "shaft-skills" / "shaft-cli"
    skill.mkdir()
    (skill / "SKILL.md").write_text("local skill\n", encoding="utf-8")
    script = project / "scripts" / "mcp" / "install_shaft_agentic_tools.py"
    script.parent.mkdir(parents=True)
    script.write_text(
        textwrap.dedent(
            f"""\
            import pathlib, sys
            pathlib.Path("agentic-tools-ran").write_text(" ".join(sys.argv[1:]) + "\\n", encoding="utf-8")
            raise SystemExit({exit_code})
            """
        ),
        encoding="utf-8",
    )
    (project / "pom.xml").write_text(
        "<project><artifactId>shaft-parent</artifactId></project>\n",
        encoding="utf-8",
    )


def _assert_ran(completed: subprocess.CompletedProcess[str], code: int = 0) -> None:
    assert completed.returncode == code, completed.stderr[-2500:] + completed.stdout[-1500:]


def _offer_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("ce_offer_review2", runtime_root(ROOT) / "prerequisites.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _skill_project(tmp_path: Path, name: str) -> tuple[Path, Path]:
    project = tmp_path / name
    project.mkdir()
    addon = project / ".chaos-engine" / "addons" / "shaft-engine-users"
    addon.mkdir(parents=True)
    (addon / "SKILL.md").write_bytes(b"skill\n")
    (project / "pom.xml").write_text(_pom(OLD), encoding="utf-8")
    return project, addon


