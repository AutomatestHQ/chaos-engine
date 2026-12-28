"""Always-loaded size, one-hop skill links, and merge-policy contradictions."""
from __future__ import annotations
import sys as _s; from pathlib import Path as _P; _s.path.insert(0, str(_P(__file__).resolve().parents[2]))  # noqa: E402,E702
from tests.support import ROOT, load_mod, _rt  # noqa: E402
import json
import re
import sys
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
from runtime.repo_layout import ensure_import_path, harness_root, manifest_path, references_root, skills_root  # noqa: E402
ensure_import_path(ROOT)
import harness_reachability as reach  # noqa: E402
CORE = "skills/chaos-engine/SKILL.md"
INSTALLER_SENTENCE = (
 "If the pull-request diff touches `install.py`, `bootstrap.py`, "
 "`runtime/dependencies.py`, `install.sh`, or `install.ps1`, a failed, "
 "cancelled, or pending `installer-contract` check blocks squash-merge "
 "even when another required check is green."
)
def _text(relative: str) -> str:
 top, _, rest = relative.partition("/")
 if top == "references":
  path = references_root(ROOT) / rest
 elif top == "skills":
  path = skills_root(ROOT) / rest
 else:
  path = ROOT / relative
 return _rt(path)
def test_every_skill_is_linked_from_the_entry_point_and_the_walk_is_clean() -> None:
 core = skills_root(ROOT) / "chaos-engine" / "SKILL.md"
 index = json.loads(_rt(manifest_path(ROOT, "harness-index.json")))
 by_path = {entry["path"]: entry for entry in index["entries"]}
 core_links = set()
 for raw in reach.MARKDOWN_LINK.findall(_rt(core)):
  target = raw.strip().strip("<>").split("#", 1)[0]
  if not target or reach.URI_SCHEME.match(target):
   continue
  resolved = (core.parent / target).resolve()
  try:
   core_links.add(resolved.relative_to(harness_root(ROOT).resolve()).as_posix())
  except ValueError:
   continue
 core_text = _rt(core)
 assert "brain skill" in core_text and "brain catalog" in core_text
 assert "references/delivery-cycle.md" in core_links
 assert "skills/brain-retrieval/SKILL.md" in core_links
 l1_text = _text("references/level-1-catalog.md")
 cat_text = _text("references/catalog.md")
 assert "harness-index.json" in l1_text and "harness-index.json" in cat_text
 skills = sorted(path.relative_to(harness_root(ROOT)).as_posix() for path in skills_root(ROOT).glob("*/SKILL.md"))
 assert skills
 for path in skills:
  if path == CORE:
   continue
  assert path in by_path, f"skill missing from harness-index.json: {path}"
 entry = CORE
 if harness_root(ROOT) != ROOT:
  entry = f"{harness_root(ROOT).relative_to(ROOT).as_posix()}/{CORE}"
 reached, broken = reach.link_walk(ROOT, entry)
 assert broken == []
 assert reached >= {f"{harness_root(ROOT).relative_to(ROOT).as_posix()}/{CORE}"}
def test_core_card_is_trimmed_without_a_fixed_byte_cap() -> None:
 card = _text(CORE)
 assert card.count("### Delegation ladder") == 1
 budget = json.loads(_rt(manifest_path(ROOT, "always-loaded-budget.json")))
 assert "not a target" in budget["note"]
 assert "keep every decision" in budget["note"]
def test_merge_queue_enqueues_without_a_strategy_flag() -> None:
 text = _text("references/delivery-cycle.md")
 assert "merge_queue" in text
 assert "pass no strategy flag (`--merge`, `--squash`, or `--rebase`)" in text
 assert "gh pr merge --merge" in text
 assert "gh pr merge --" + "squash" not in text
 assert "Never arm `gh pr merge --auto`" in text
def test_installer_contract_blocks_squash_merge_for_installer_paths() -> None:
 text = _text("references/delivery-cycle.md")
 assert INSTALLER_SENTENCE in text
def test_permanent_rules_have_no_merge_contradiction_or_stale_headroom_footnote() -> None:
 text = _text("references/permanent-rules.md")
 for line in text.splitlines():
  if "MERGE method" in line:
   assert "--squash" not in line
 assert "Headroom installs by default" not in text
def test_default_reviewer_is_not_hardcoded_to_grok() -> None:
 text = _text("references/delivery-cycle.md")
 assert "The default reviewer is the same local Grok path" not in text
 assert "grok" not in text.casefold()
 assert "any AI client" in text
def test_work_github_playbook_matches_merge_policy() -> None:
 playbook = _text("references/work-github-playbook.md")
 planning = _text("references/work-github-playbook.md")
 router = _text("references/router-contract.md")
 for text in (playbook, planning):
  assert "Never arm `gh pr merge --auto`" in text
  assert "Arm `gh pr merge --auto`" not in text
  assert "merge_queue" in text
  assert "pass no strategy flag (`--merge`, `--squash`, or `--rebase`)" in text
 for forbidden in ("Before arming:", "and re-arm", "auto-merge may remain armed", "where the playbook already requires it"):
  assert forbidden not in playbook
 assert "Arm it only when the platform queues" not in planning
 for text in (planning, playbook):
  assert "pr-merger-workflow-arm-watch-fix-confirm" not in text
  assert "pr-merger-workflow-watch-fix-confirm" in text
 assert "delivery-cycle.md" in router
def test_opencode_delegate_example_brief_passes_dispatch_validators() -> None:
 skill = _text("skills/local-agency/references/opencode-delegate.md")
 fenced = re.findall(r"```[^\n]*\n(.*?)```", skill, re.DOTALL)
 brief = next(block for block in fenced if "frozen_files" in block)
 dispatch_path = skills_root(ROOT) / "local-agency" / "scripts" / "dispatch.py"
 dispatch = load_mod('opencode_delegate_dispatch', dispatch_path, register=False)
 brief_check = dispatch.validate_brief_check(brief, 65536, project=ROOT)
 small_check = dispatch.validate_small_context_brief(brief, 65536, root=ROOT)
 assert brief_check.get("ok") is True, brief_check
 assert small_check.get("ok") is True, small_check
def test_work_github_default_protocol_10_host_parity() -> None:
 anchor = "work-github-playbook.md#default-work-github-protocol-max-parallel-3-pdca"
 playbook = _text("references/work-github-playbook.md")
 for token in ('## Default "work github" protocol (Max-Parallel 3-PDCA)', "PO refine → kill", "Resource Watcher", "2→3→4→max safe", "tool.py spawn-gate", "XDG_RUNTIME_DIR", "ce-heavy-build.lock", "gpu_fan", "closingIssuesReferences", "Gemini Neon (High)", "Gemini Helium (High)", "max-parallel", "Heavy-build mutex", "merge_queue", "no `-d / --delete-branch`", "irreversible/outbound/money/secrets", "never arm `gh pr merge --auto`", "mempalace_fast_mine.py", "vault lint", "10-host parity"):
  assert token in playbook, token
 kw = {r["id"]: r for r in json.loads(_text("references/keywords.json"))["keywords"]}["work-github"]
 assert kw["phrases"] == ["work github", "work-github"] and kw["enforced_by"] == "code"
 assert kw["code_refs"] == ["hooks/lifecycle.py:251"] and kw["prose_refs"] == [f"references/{anchor}"]
 assert anchor in _text(CORE) and "work-github-playbook.md" in _text("references/bot-entry.md")
