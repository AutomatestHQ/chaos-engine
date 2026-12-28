"""User-layer payload and native host schema smoke (#629 stage 1.4)."""
from __future__ import annotations
import json
from pathlib import Path
import pytest
from runtime import user_layer as _ul
from runtime.user_layer import LIFECYCLE, install_user_layer
PAYLOAD = ("hooks/launch.py", "hooks/guard.py", "runtime/user_layer.py", "companions/style-card.md", "skills/chaos-engine/SKILL.md", "skills/brain-retrieval/SKILL.md", "identity.md", "references/lifecycle-hooks.md", "tool.py", "install.py", )
def _source(root: Path) -> None:
 for relative in PAYLOAD:
  path = root / "harness" / relative
  path.parent.mkdir(parents=True, exist_ok=True)
  path.write_text(relative + "\n", encoding="utf-8")
 for rel in ("scripts/ci/chaos_engine_harness_eval_suite.py", "scripts/ci/ce_version.py", "scripts/ci/env_doctor.py"):
  p = root / rel
  p.parent.mkdir(parents=True, exist_ok=True)
  p.write_text("#\n", encoding="utf-8")
def test_user_layer_payload_and_native_schemas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
 source = tmp_path / "src"
 home = tmp_path / "home"
 data = tmp_path / "data"
 _source(source)
 monkeypatch.setenv("CHAOS_ENGINE_USER_HOME", str(home))
 monkeypatch.setenv("CHAOS_ENGINE_USER_DIR", str(data))
 for key in ("CODEX_HOME", "COPILOT_HOME", "GROK_HOME"):
  monkeypatch.delenv(key, raising=False)
 monkeypatch.setattr(_ul, "probe_user_hooks", lambda *_a, **_k: {"passed": True})
 result = install_user_layer(home=home, project=tmp_path / "proj", source=source, commit="abc", hooks=True, user_hooks=("claude", "codex", "cursor", "copilot", "gemini", "antigravity", "opencode"), )
 assert result["status"] == "installed"
 payload = data / "payload" / "abc"
 for relative in PAYLOAD:
  assert (payload / relative).is_file(), relative
 launcher = (data / "current" / "launch.py").read_text(encoding="utf-8")
 assert "subprocess.call" in launcher
 assert "os.name == 'nt'" in launcher
 cursor = json.loads((home / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
 assert cursor["version"] == 1
 assert set(cursor["hooks"]) >= {"sessionStart", "beforeSubmitPrompt", "preToolUse", "postToolUse", "subagentStart", "subagentStop", "stop", "sessionEnd", }
 assert cursor["hooks"]["preToolUse"][0]["failClosed"] is False
 claude = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
 assert set(LIFECYCLE) <= set(claude["hooks"])
 codex = json.loads((home / ".codex" / "hooks.json").read_text(encoding="utf-8"))
 assert set(LIFECYCLE) <= set(codex["hooks"])
 assert codex["hooks"]["SessionEnd"][0]["hooks"][0]["timeout"] == 3
 copilot = json.loads((home / ".copilot" / "hooks" / "chaos-engine-user.json").read_text(encoding="utf-8"))
 assert copilot["version"] == 1
 assert {"sessionStart", "sessionEnd", "userPromptSubmitted", "preToolUse", "postToolUse", "subagentStart", "subagentStop", "agentStop", "errorOccurred"} <= set(copilot["hooks"])
 assert "bash" in copilot["hooks"]["sessionEnd"][0] and "powershell" in copilot["hooks"]["sessionEnd"][0]
 assert "bash" in copilot["hooks"]["errorOccurred"][0] and "powershell" in copilot["hooks"]["errorOccurred"][0]
 gemini = json.loads((home / ".gemini" / "settings.json").read_text(encoding="utf-8"))
 assert {"SessionStart", "SessionEnd", "BeforeTool", "AfterTool", "BeforeAgent", "AfterAgent"} <= set(gemini["hooks"])
 agy = json.loads((home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
 assert {"SessionStart", "PreToolUse", "PostToolUse", "PreInvocation", "PostInvocation", "Stop"} == set(agy["chaos-engine-user"])
 for event_name in ("PreToolUse", "PostToolUse"):
  assert "matcher" in agy["chaos-engine-user"][event_name][0]
  assert "hooks" in agy["chaos-engine-user"][event_name][0]
 for event_name in ("SessionStart", "PreInvocation", "PostInvocation", "Stop"):
  assert "matcher" not in agy["chaos-engine-user"][event_name][0]
  assert agy["chaos-engine-user"][event_name][0]["type"] == "command"
 plugin = (home / ".config" / "opencode" / "plugins" / "chaos-engine-user" / "index.js").read_text(encoding="utf-8")
 assert "@opencode/plugin" in plugin
 assert ".chaos-engine" in plugin
 assert "decision: 'allow'" in plugin
 assert "--layer" in plugin
 for observe_name in ("context", "compaction", "generate", "title", "retry", "fork"):
  assert observe_name in plugin
