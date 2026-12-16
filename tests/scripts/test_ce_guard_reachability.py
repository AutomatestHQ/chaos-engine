"""#6175: everything ChaosEngine emits is reachable, allowed and valid.

For every host in `agent_harness_parity.json`, on the installed
empty-project fixture: SessionStart locators, router links, catalog paths,
role-adapter paths and every documented `python3 <path>` command must exist
in the installed layout, must not be blocked by the retrieve gate, and each
documented flag value must pass the script's argparse `choices`.
"""

from __future__ import annotations

import ast
import os
import posixpath
import re
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

import sys
_ROOT = Path(__file__).resolve().parents[2]
_HARNESS = _ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
sys.path.insert(0, str(_ROOT))  # noqa: E402 - self-locating under python3 -I (#7197)
from runtime.repo_layout import harness_root, references_root, runtime_root  # noqa: E402
from tests.scripts.ce_installed_fixture import (SOURCE, build_installed_project, installed_layout, installer, load_module, parity_hosts, source_for_installed, )
from tests.scripts.test_issue_484_owned_channel_comms import assert_owned_channel_catalog_predicate

LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
COMMAND = re.compile(r"(?:python3|py -3|python)\s+(?P<path>\.?[\w./-]+\.py)(?P<args>(?:[ \t]+[^\s`|;&]+)*)")
REPO_ONLY = re.compile(r"repo-only", re.IGNORECASE)


def markdown_files() -> list[str]:
    return sorted(path for path in installed_layout() if path.endswith(".md"))


def ignored_starter_target(source: str, target: str, exists) -> bool:
    """True when `target` is not a file in this repository.

    `{slug}`, `{name}` and `{file}` are fill-ins in a copied starter. A path
    with no brace is still checked. A template may also name the workspace
    path a sibling starter is copied to (`setup/questionnaire.md` beside
    `questionnaire.md`). A missing basename is not that case.
    """
    if "{" in target or "}" in target:
        return True
    parts = source.split("/")
    if "assets" not in parts or "templates" not in parts:
        return False
    parent = posixpath.dirname(source)
    sibling = posixpath.normpath(posixpath.join(parent, posixpath.basename(target)))
    resolved = posixpath.normpath(posixpath.join(parent, target))
    return sibling != resolved and bool(exists(sibling))


def broken_installed_links() -> list[tuple[str, int, str]]:
    layout = installed_layout()
    directories = {posixpath.dirname(path) for path in layout}
    broken = []
    staged = installer()
    for relative in markdown_files():
        source = source_for_installed(relative)
        text = source.read_text(encoding="utf-8")
        try:
            source_rel = source.resolve().relative_to(SOURCE.resolve()).as_posix()
        except ValueError:
            source_rel = relative
        source_dir = posixpath.dirname(source_rel)
        for number, line in enumerate(text.splitlines(), 1):
            for target in LINK.findall(line):
                if "://" in target or target.startswith("mailto:"):
                    continue
                if ignored_starter_target(relative, target, layout.__contains__):
                    continue
                resolved = posixpath.normpath(posixpath.join(source_dir, target))
                if resolved in layout or resolved.rstrip("/") in directories:
                    continue
                installed_resolved = posixpath.normpath(posixpath.join(posixpath.dirname(relative), target))
                if installed_resolved in layout or installed_resolved.rstrip("/") in directories:
                    continue
                disk = SOURCE / resolved
                if not disk.exists():
                    broken.append((relative, number, target))
                    continue
                try:
                    installed = staged.payload_relative(SOURCE, disk).as_posix()
                except ValueError:
                    broken.append((relative, number, target))
                    continue
                if staged.is_origin_only(Path(installed)):
                    continue  # declared source-repo-only, absent from every install by design
                if installed not in layout and installed.rstrip("/") not in directories:
                    broken.append((relative, number, target))
    return broken


@lru_cache(maxsize=None)
def argparse_choices(script: str) -> dict[str, frozenset[str]]:
    """Static `add_argument("--flag", choices=...)` map for one script."""
    try:
        tree = ast.parse(source_for_installed(script).read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return {}
    found: dict[str, frozenset[str]] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument"):
            continue
        flags = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
        for keyword in node.keywords:
            if keyword.arg != "choices":
                continue
            try:
                values = ast.literal_eval(keyword.value)
            except ValueError:
                values = ("*",)  # computed choices: not statically checkable
            for flag in flags:
                if flag.startswith("--"):
                    found[flag] = found.get(flag, frozenset()) | {str(value) for value in values}
    return found


def documented_commands() -> list[tuple[str, int, str, list[str], bool]]:
    commands = []
    for relative in markdown_files():
        text = source_for_installed(relative).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            for match in COMMAND.finditer(line):
                commands.append((relative, number, match.group("path"), match.group("args").split(), bool(REPO_ONLY.search(line))))
    return commands


def installed_script(path: str) -> str | None:
    normalized = path[2:] if path.startswith("./") else path
    if normalized.startswith(".chaos-engine/"):
        return normalized[len(".chaos-engine/"):]
    return None


class GuardReachabilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = build_installed_project(Path(cls._tmp.name) / "adopter")
        cls.gate = load_module("ce_reachability_gate", cls.project / ".chaos-engine/hooks/retrieve_justification.py")
        lifecycle = load_module("ce_reachability_lifecycle", cls.project / ".chaos-engine/hooks/lifecycle.py")
        previous = Path.cwd()
        os.chdir(cls.project)
        try:
            cls.session_context = lifecycle.session_start_context(None, "startup")
        finally:
            os.chdir(previous)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def allowed(self, path: str) -> bool:
        return self.gate.file_read_block_reason(project=self.project, event_name="PreToolUse", tool_name="Read", tool_input={"file_path": path}, commands=(), ) is None

    def emitted_paths(self) -> list[str]:
        import json
        from runtime import harness_index
        from runtime.repo_layout import manifest_path
        paths = list(self.gate.session_start_locators(self.session_context))
        router = ".chaos-engine/skills/chaos-engine/SKILL.md"
        paths.append(router)
        skill_text = source_for_installed("skills/chaos-engine/SKILL.md").read_text(encoding="utf-8")
        for target in LINK.findall(skill_text):
            if "://" in target:
                continue
            resolved = posixpath.normpath(posixpath.join("skills/chaos-engine", target))
            if resolved.startswith("manifests/") and resolved.count("/") == 1:
                resolved = resolved.removeprefix("manifests/")
            paths.append(f".chaos-engine/{resolved}")
        index_payload = json.loads(manifest_path(SOURCE, "harness-index.json").read_text(encoding="utf-8"))
        catalog_text = harness_index.render_brain_catalog(index_payload)
        for match in re.findall(r"`([^`]+\.(?:md|json))`", catalog_text):
            paths.append(f".chaos-engine/{match.lstrip('./')}")
        return list(dict.fromkeys(paths))

    def test_emitted_paths_exist_and_are_allowed_on_every_host(self):
        emitted = self.emitted_paths()
        self.assertTrue(any("vendor/caveman" in path for path in emitted))
        layout = installed_layout()
        for host in parity_hosts():
            for path in emitted:
                with self.subTest(host=host, path=path):
                    if not path.startswith(".chaos-engine-state/"):  # runtime artifacts are generated
                        rel = path.removeprefix(".chaos-engine/")
                        if rel.startswith("addons/"):
                            self.assertTrue((SOURCE / rel).is_file(), f"missing emitted addon path: {rel}")
                        else:
                            self.assertIn(rel, layout)
                    self.assertTrue(self.allowed(path))

    def test_role_adapters_point_at_installed_allowed_paths(self):
        hosts_module = load_module("ce_reachability_hosts", runtime_root(SOURCE) / "hosts.py")
        for relative in hosts_module.ROLE_ADAPTER_PATHS:
            body = hosts_module.role_adapter_desired(relative).decode("utf-8")
            with self.subTest(adapter=relative):
                self.assertTrue(self.allowed(relative))
                # #7434: primary source-tree refs + overlay fallbacks both named.
                source_named = re.findall(r"(?<![\w.-])chaos-engine/[\w./-]+\.md", body)
                overlay_named = re.findall(r"\.chaos-engine/[\w./-]+\.md", body)
                self.assertTrue(source_named, body)
                self.assertTrue(overlay_named, body)
                for path in overlay_named:
                    self.assertIn(path.removeprefix(".chaos-engine/"), installed_layout())
                    self.assertTrue(self.allowed(path))
                for path in source_named:
                    # SOURCE is the chaos-engine/ package root.
                    relative = path.removeprefix("chaos-engine/")
                    core = harness_root(SOURCE)
                    self.assertTrue((core / relative).is_file() or (SOURCE / relative).is_file(), path)
                    twin = f".chaos-engine/{relative}"
                    self.assertTrue(self.allowed(twin), twin)

    def test_documented_commands_exist_or_are_marked_repo_only(self):
        failures = []
        for relative, number, path, _args, repo_only in documented_commands():
            script = installed_script(path)
            if script is not None and script in installed_layout():
                continue
            if repo_only:
                continue
            failures.append(f"{relative}:{number}: {path}")
        self.assertEqual([], failures)

    def test_documented_flag_values_pass_argparse_choices(self):
        failures = []
        for relative, number, path, args, _repo_only in documented_commands():
            script = installed_script(path)
            if script is None or script not in installed_layout():
                continue
            choices = argparse_choices(script)
            for flag, value in zip(args, args[1:]):
                allowed = choices.get(flag)
                if allowed and "*" not in allowed and value.strip("`'\"") not in allowed and not value.startswith("<"):
                    failures.append(f"{relative}:{number}: {flag} {value}")
        self.assertEqual([], failures)

    def test_installed_overlay_has_no_broken_relative_links(self):
        self.assertEqual([], broken_installed_links())

    def test_owned_channel_catalog_is_code_span_not_link(self):
        """owned-channel-comms stays indexed in harness-index.json as on-demand without a markdown link in level-1-catalog.md."""
        import json
        from runtime.repo_layout import manifest_path
        l1_path = references_root(SOURCE) / "level-1-catalog.md"
        l1_text = l1_path.read_text(encoding="utf-8")  # router-index
        self.assertNotIn("](../addons/owned-channel-comms/SKILL.md)", l1_text)
        entries = json.loads(manifest_path(SOURCE, "harness-index.json").read_text(encoding="utf-8"))["entries"]
        row = next(e for e in entries if e["name"] == "owned-channel-comms")
        self.assertEqual("on-demand", row["family"])
        self.assertEqual("addons/owned-channel-comms/SKILL.md", row["path"])


class StarterLinkTest(unittest.TestCase):
    """A brace slot is not a missing file. A path with no brace still is."""

    def test_brace_placeholder_is_ignored_and_a_real_miss_is_not(self):
        present = {"assets/templates/questionnaire.md", "assets/templates/entry.md", }

        def exists(path: str) -> bool:
            return path in present

        self.assertTrue(ignored_starter_target("assets/templates/claim.md", "../concepts/{slug}.md", exists))
        self.assertTrue(ignored_starter_target("assets/templates/entry.md", "stages/01_{name}/CONTEXT.md", exists))
        self.assertTrue(ignored_starter_target("assets/templates/source.md", "raw/{file}", exists))
        self.assertTrue(ignored_starter_target("assets/templates/entry.md", "setup/questionnaire.md", exists))
        self.assertFalse(ignored_starter_target("assets/templates/entry.md", "setup/missing.md", exists))
        self.assertFalse(ignored_starter_target("references/guide.md", "missing.md", exists))
        self.assertFalse(ignored_starter_target("references/guide.md", "setup/questionnaire.md", exists))

    def test_stale_prefer_openai_compat_is_gone(self):
        for relative in markdown_files():
            with self.subTest(file=relative):
                self.assertNotIn("--prefer openai-compat", source_for_installed(relative).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
