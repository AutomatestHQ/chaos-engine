"""Portable ChaosEngine core and project-profile contract tests (#4792)."""

import importlib.util
import json
import re
import unittest
import xml.etree.ElementTree as ET  # nosec B405
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
_HARNESS = ROOT / "harness"
if _HARNESS.is_dir() and str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from runtime.repo_layout import execution_workflows_corpus, harness_root, installer_entry, references_root, skills_root, vendor_root  # noqa: E402
CORE = ROOT
INSTALLER_SPEC = importlib.util.spec_from_file_location("chaos_engine_installer_portable_core", installer_entry(CORE, "install.py"))
if INSTALLER_SPEC is None or INSTALLER_SPEC.loader is None:
    raise RuntimeError("portable core tests could not load install.py")
INSTALLER = importlib.util.module_from_spec(INSTALLER_SPEC)
INSTALLER_SPEC.loader.exec_module(INSTALLER)
CANONICAL_SKILL = skills_root(CORE) / "chaos-engine/SKILL.md"
DELIVERY_CYCLE = references_root(CORE) / "delivery-cycle.md"
LIFECYCLE_HOOKS = references_root(CORE) / "lifecycle-hooks.md"
HOST_PARITY = references_root(CORE) / "host-parity-matrix.md"


def router_text() -> str:
    """The router card plus canonical behavioral references."""
    return "\n\n".join(
        path.read_text(encoding="utf-8")
        for path in (CANONICAL_SKILL, DELIVERY_CYCLE, LIFECYCLE_HOOKS, HOST_PARITY)
    )

CLEANUP_SCOPES = references_root(CORE) / "execution-workflows.md"
TASK_ISOLATION = references_root(CORE) / "execution-workflows.md"


def _cleanup_scopes_section() -> str:
    text = execution_workflows_corpus(CORE)
    return text.split("## Cleanup scopes", 1)[1].split("\n## Cleanup at item close", 1)[0]


def _task_isolation_section() -> str:
    text = execution_workflows_corpus(CORE)
    return text.split("## Task isolation", 1)[1].split("\n## Cleanup scopes", 1)[0]
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # noqa: E402,E702 - self-locating under python3 -I (#7197)
from runtime.repo_layout import skills_root, installer_entry  # noqa: E402
from tests.scripts.overlay_in_temp import lazy_session_overlay  # noqa: E402
from tests.scripts.ce_host_files import installed_overlay_text  # noqa: E402  (#6197)

BRAND_ASSETS = CORE / "docs" / "brand"
OVERLAY = lazy_session_overlay(ROOT)
REPOSITORY_ADAPTER = OVERLAY / ".agents/skills/chaos-engine/SKILL.md"
COMPATIBILITY_ALIAS = OVERLAY / ".agents/skills/chaos-engine/SKILL.md"
SHAFT_PACK = ROOT / "shaft-skills/ce-pack"
SHAFT_PROFILE = SHAFT_PACK / "profile.json"
PORTABLE_README = CORE / "README.md"
_POSIX_PATH_CANDIDATE = re.compile(r"(?:^|[\s`\"'(=])(/[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~*{}-]+)+)", re.MULTILINE, )
# #6216: not machine-specific filesystem paths -- HTTP API routes of local
# OpenAI-compatible runtimes, the Linux /proc kernel interface, and hidden-dir
# fragments such as `/.grok/skills` used for substring matching.
NON_FILESYSTEM_PATH = re.compile(r"^/(?:v1|api|dashboard|proc)/|^/\.")


class _MachinePathPattern:
    """`search` like a regex, but only for machine-specific filesystem paths."""

    def search(self, text: str):
        for match in _POSIX_PATH_CANDIDATE.finditer(text):
            if not NON_FILESYSTEM_PATH.match(match.group(1)):
                return match
        return None


POSIX_ABSOLUTE_PATH = _MachinePathPattern()


class ChaosEnginePortableCoreTest(unittest.TestCase):
    def test_validation_scope_recommends_balanced_and_ci_reruns_only_changed_tests(self):
        skill_text = CANONICAL_SKILL.read_text(encoding="utf-8")
        cycle_text = DELIVERY_CYCLE.read_text(encoding="utf-8")
        guidance = "\n\n".join(
            (
                skill_text,
                cycle_text,
                (references_root(CORE) / "token-budget-modes.md").read_text(encoding="utf-8"),
                (references_root(CORE) / "context-firewall.md").read_text(encoding="utf-8"),
            )
        )

        self.assertIn("balanced default", cycle_text)
        self.assertIn("only tests created or edited", cycle_text)
        self.assertIn("Do not rerun an entire test suite merely because CI failed", cycle_text)
        self.assertNotIn("shaft", skill_text.casefold())
        self.assertNotIn("shaft", cycle_text.split("Validation scope and CI failures", 1)[1].split("\nMerge:", 1)[0].casefold())
        self.assertIn("license: MIT", skill_text)
        self.assertNotIn("load both vendor skills", skill_text.casefold())
        self.assertLessEqual(len(skill_text.splitlines()), 500)
        licenses_corpus = "\n".join(
            (references_root(CORE) / name).read_text(encoding="utf-8")
            for name in ("preserved-decisions.md", "work-github-playbook.md", "roles.md")
        )
        for relative, disk_path in (
            ("work-github-playbook.md#context-economy", "references/work-github-playbook.md"),
            ("harness-learn.md#script-first", "references/harness-learn.md"),
            ("LICENSE", "LICENSE"),
            ("THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
        ):
            target_corpus = guidance if "#" in relative else licenses_corpus
            self.assertIn(relative, target_corpus.replace("\\", "/"))
            located = references_root(CORE) / disk_path.removeprefix("references/") if disk_path.startswith("references/") else CORE / disk_path
            self.assertTrue(located.is_file(), disk_path)

    def test_portable_graphify_retrieval_is_read_only_and_ordered(self):
        guidance = (references_root(CORE) / "graphify.md").read_text(encoding="utf-8")
        retrieval = guidance.split("## Refresh", 1)[0]
        query = retrieval.find('graphify query "<bounded structural question>"')
        diagnostic = retrieval.find("graphify diagnose multigraph")
        degraded = retrieval.find("If the cache is stale")

        self.assertEqual(
            {"query_exists": True, "diagnostic_follows_query": True, "degraded_follows_diagnostic": True, "contains_mutation": False, },
            {
                "query_exists": query >= 0,
                "diagnostic_follows_query": diagnostic > query,
                "degraded_follows_diagnostic": degraded > diagnostic,
                "contains_mutation": any(token in retrieval for token in ("graphify update", " refresh --", "--force")),
            },
        )

    def test_graphify_refresh_is_primary_ff_only_then_mempalace(self):
        # #488/#534: refresh may fetch and fast-forward a clean primary default
        # branch. It does not reset or clean the user's checkout.
        guidance = (references_root(CORE) / "graphify.md").read_text(encoding="utf-8")
        refresh = " ".join(guidance.split("## Refresh", 1)[1].split())
        self.assertIn("detached snapshot of the local default-branch tip", refresh)
        self.assertIn("may fetch", refresh)
        self.assertIn("does not reset or clean", refresh)
        self.assertNotIn("does not fetch, reset, or clean", refresh)
        self.assertIn("tool.py stores refresh --if-stale", refresh)
        self.assertIn("must not refresh, retry-loop, clear the lock", refresh)
        self.assertIn("`fix-next: git fetch`", refresh)
        self.assertIn("--palace", refresh)
        self.assertNotRegex(refresh, r"origin/main")

    def test_portable_profile_owns_a_real_routing_surface(self):
        profile = harness_root(ROOT) / "profiles/portable/entrypoint.md"
        routing = harness_root(ROOT) / "profiles/portable/references/routing.md"

        self.assertTrue(routing.is_file())
        self.assertIn("references/routing.md", profile.read_text(encoding="utf-8"))

    def test_router_reads_selected_profile_when_portable_entrypoint_is_omitted(self):
        profiles_readme = " ".join((harness_root(CORE) / "profiles/README.md").read_text(encoding="utf-8").split())
        identity = " ".join((harness_root(CORE) / "identity.md").read_text(encoding="utf-8").split())
        self.assertIn("profiles/<id>/entrypoint.md", profiles_readme)
        self.assertIn("portable entrypoint on purpose", profiles_readme)
        self.assertIn("A 404 on the portable link is not a skipped load.", profiles_readme)
        self.assertIn("measure thrice, cut once", identity)
        truth = identity.split("<!-- CHAOSENGINE-IDENTITY-TRUTH:START -->", 1)[1]
        truth = truth.split("<!-- CHAOSENGINE-IDENTITY-TRUTH:END -->", 1)[0]
        self.assertNotIn("Peer with the owner", truth)

    def test_portable_readme_uses_existing_contained_targets(self):
        readme = PORTABLE_README.read_text(encoding="utf-8")
        targets = re.findall(r'\[[^]]+\]\(([^)]+)\)', readme)
        targets.extend(re.findall(r"(?m)^\s{0,3}\[[^]]+\]:\s*(\S+)", readme))
        targets.extend(re.findall(r'(?:href|src|srcset)="([^"]+)"', readme))

        self.assertIn("docs/brand/lockup-light.svg", targets)
        self.assertIn("docs/brand/lockup-dark.svg", targets)
        for target in targets:
            if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.IGNORECASE) or target.startswith("#"):
                continue
            resolved = (CORE / target.split("#", 1)[0]).resolve()
            with self.subTest(target=target):
                self.assertTrue(resolved.is_relative_to(CORE.resolve()))
                self.assertTrue(resolved.exists())

    def test_brand_assets_are_deterministic_accessible_vector_masters(self):
        expected = {
            "favicon-16-dark.svg",
            "favicon-16.svg",
            "favicon-dark.svg",
            "favicon.svg",
            "lockup-dark.svg",
            "lockup-light.svg",
            "symbol-dark.svg",
            "symbol-light.svg",
            "symbol-monochrome-black.svg",
            "symbol-monochrome-white.svg",
            "symbol-primary.svg",
            "specimen.svg",
        }
        self.assertEqual(expected, {path.name for path in BRAND_ASSETS.glob("*.svg")})

        forbidden_tags = {"filter", "image", "linearGradient", "radialGradient", "script", "style", "text"}
        for path in sorted(BRAND_ASSETS.glob("*.svg")):
            root = ET.parse(path).getroot()  # nosec B314
            tags = {element.tag.rsplit("}", 1)[-1] for element in root.iter()}
            labelled_by = root.attrib.get("aria-labelledby", "").split()
            element_ids = {element.attrib["id"] for element in root.iter() if "id" in element.attrib}
            forbidden_attributes = []
            for element in root.iter():
                for name, value in element.attrib.items():
                    local_name = name.rsplit("}", 1)[-1]
                    if (local_name in {"filter", "href"} or local_name.startswith("on")):
                        forbidden_attributes.append((local_name, value))
            with self.subTest(path=path.name):
                self.assertEqual("svg", root.tag.rsplit("}", 1)[-1])
                self.assertEqual("img", root.attrib.get("role"))
                self.assertEqual(["title", "desc"], labelled_by)
                self.assertTrue(set(labelled_by).issubset(element_ids))
                self.assertTrue({"title", "desc"}.issubset(tags))
                self.assertFalse(forbidden_tags & tags)
                self.assertEqual([], forbidden_attributes)
                if "monochrome" in path.name:
                    description = next(element.text or "" for element in root.iter() if element.tag.rsplit("}", 1)[-1] == "desc")
                    self.assertNotIn("amber", description.lower())

    def test_brand_v4_uses_the_polished_quantum_mandate_geometry_and_palette(self):
        brand = (BRAND_ASSETS / "BRAND.md").read_text(encoding="utf-8")
        palette = json.loads((BRAND_ASSETS / "palette.json").read_text(encoding="utf-8"))
        expected_palette = {"void": "#06080D", "carbon": "#10141C", "opticalWhite": "#F2F7FF", "ionBlue": "#2F7DFF", "electricCyan": "#61D4FF", "cyberneticRed": "#FF3B4D", }
        self.assertEqual(3, palette["schemaVersion"])
        self.assertEqual(expected_palette, palette["colors"])
        self.assertIn("Quantum Mandate", brand)
        self.assertIn("Chinese seal", brand)
        self.assertIn("abstract dark-authority", brand)

        readme = PORTABLE_README.read_text(encoding="utf-8")
        self.assertIn("Quantum Mandate", readme)
        self.assertNotIn("amber core", readme)

        allowed_colors = {
            "symbol-primary.svg": {"#10141C", "#FF3B4D"},
            "symbol-light.svg": {"#F2F7FF", "#10141C", "#FF3B4D"},
            "symbol-dark.svg": {"#06080D", "#F2F7FF", "#FF3B4D"},
            "lockup-light.svg": {"#F2F7FF", "#10141C", "#FF3B4D"},
            "lockup-dark.svg": {"#06080D", "#F2F7FF", "#FF3B4D"},
            "favicon.svg": {"#10141C", "#FF3B4D"},
            "favicon-dark.svg": {"#F2F7FF", "#FF3B4D"},
            "favicon-16.svg": {"#10141C", "#FF3B4D"},
            "favicon-16-dark.svg": {"#F2F7FF", "#FF3B4D"},
            "symbol-monochrome-black.svg": {"#10141C"},
            "symbol-monochrome-white.svg": {"#F2F7FF"},
            "specimen.svg": {"#06080D", "#10141C", "#F2F7FF", "#FF3B4D"},
        }

        def groups_with_direct_children(root, child_count, geometry_version="quantum-mandate-v4"):
            groups = []
            for element in root.iter():
                if element.attrib.get("data-geometry") != geometry_version:
                    continue
                children = list(element)
                if len(children) == child_count:
                    groups.append(children)
            return groups

        def geometry_signature(children):
            signature = []
            for element in children:
                tag = element.tag.rsplit("}", 1)[-1]
                attributes = tuple(sorted((name.rsplit("}", 1)[-1], value) for name, value in element.attrib.items() if name.rsplit("}", 1)[-1] not in {"fill", "stroke"}))
                signature.append((tag, attributes))
            return tuple(signature)

        canonical_root = ET.parse(BRAND_ASSETS / "symbol-primary.svg").getroot()  # nosec B314
        canonical_groups = groups_with_direct_children(canonical_root, 4)
        self.assertTrue(canonical_groups, "canonical Quantum Mandate v4 geometry is missing")
        canonical_children = canonical_groups[0]
        canonical_geometry = geometry_signature(canonical_children)
        canonical_paths = [element.attrib["d"] for element in canonical_children]
        self.assertEqual("M332 116H600V260H410L282 388V636L410 764H600V908H332L126 702V322Z", canonical_paths[0], )
        self.assertIn("H760L800 714H690Z", canonical_paths[1])
        self.assertEqual("M478 456 518 416H578L618 456V516L578 556H518L478 516Z", canonical_paths[2], )
        micro_root = ET.parse(BRAND_ASSETS / "favicon-16.svg").getroot()  # nosec B314
        micro_groups = groups_with_direct_children(micro_root, 4, geometry_version="quantum-mandate-v3")
        self.assertTrue(micro_groups, "dedicated Quantum Mandate v3 micro geometry is missing")
        micro_geometry = geometry_signature(micro_groups[0])
        full_size_assets = {
            "symbol-primary.svg", "symbol-light.svg", "symbol-dark.svg",
            "lockup-light.svg", "lockup-dark.svg", "favicon.svg",
            "favicon-dark.svg", "symbol-monochrome-black.svg",
            "symbol-monochrome-white.svg", "specimen.svg",
        }

        for path in sorted(BRAND_ASSETS.glob("*.svg")):
            content = path.read_text(encoding="utf-8")
            root = ET.fromstring(content)  # nosec B314
            colors = {value for element in root.iter() for name, value in element.attrib.items() if name.rsplit("}", 1)[-1] in {"fill", "stroke"} and value != "none"}
            with self.subTest(path=path.name):
                self.assertNotIn("17d4c5c2b655f876", content)
                expected_geometry_version = ("quantum-mandate-v3" if path.name in {"favicon-16.svg", "favicon-16-dark.svg"} else "quantum-mandate-v4")
                self.assertIn(expected_geometry_version, content)
                self.assertEqual(allowed_colors[path.name], colors)
                groups = groups_with_direct_children(root, 4, geometry_version=expected_geometry_version)
                if path.name in full_size_assets:
                    self.assertIn(canonical_geometry, map(geometry_signature, groups))
                if path.name in {"favicon-16.svg", "favicon-16-dark.svg"}:
                    self.assertEqual([micro_geometry], list(map(geometry_signature, groups)))
                    self.assertEqual("crispEdges", root.attrib.get("shape-rendering"))

        specimen_root = ET.parse(BRAND_ASSETS / "specimen.svg").getroot()  # nosec B314
        specimen_groups = groups_with_direct_children(specimen_root, 4)
        specimen_groups.extend(groups_with_direct_children(specimen_root, 4, geometry_version="quantum-mandate-v3"))
        specimen_signatures = list(map(geometry_signature, specimen_groups))
        self.assertEqual(5, len(specimen_signatures))
        self.assertEqual(3, specimen_signatures.count(canonical_geometry))
        self.assertEqual(2, specimen_signatures.count(micro_geometry))
        self.assertEqual({canonical_geometry, micro_geometry}, set(specimen_signatures))
        micro_specimens = [element for element in specimen_root.iter() if element.attrib.get("data-geometry") == "quantum-mandate-v3" and element.attrib.get("shape-rendering") == "crispEdges"]
        self.assertEqual(2, len(micro_specimens))

        for name in ("lockup-light.svg", "lockup-dark.svg"):
            content = (BRAND_ASSETS / name).read_text(encoding="utf-8")
            self.assertIn('d="M1610 0V130M1610 0H1680', content)
            self.assertIn('d="M2220 0V130M2220 0H2290', content)

        self.assertIn("interface and data-visualization use only", brand)

    def test_chaos_engine_is_the_canonical_skill_without_a_discoverable_alias(self):
        canonical = CANONICAL_SKILL.read_text(encoding="utf-8")
        repository_adapter = REPOSITORY_ADAPTER.read_text(encoding="utf-8")

        self.assertRegex(canonical, r"(?m)^name: chaos-engine$")
        self.assertIn("skills/chaos-engine/SKILL.md", repository_adapter)
        self.assertFalse((ROOT / ".agents/skills/act-as-mohab/SKILL.md").exists())
        self.assertFalse((ROOT / ".claude/skills/act-as-mohab/SKILL.md").exists())

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_generic_core_has_no_shaft_or_machine_specific_paths.

    def test_vendor_companions_are_pinned_trees_outside_owned_core_policy(self):
        for name in ("caveman", "ponytail"):
            vendor = vendor_root(CORE) / name
            pin = json.loads((vendor / "PIN.json").read_text(encoding="utf-8"))
            self.assertTrue((vendor / "skills" / name / "SKILL.md").is_file())
            self.assertGreaterEqual(len(pin["files"]), 3)
            for relative in pin["files"]:
                self.assertTrue((vendor / relative).is_file(), relative)

    def test_companions_are_always_on_ultra_and_beat_host_prose(self):
        skill = router_text()
        hooks = (references_root(CORE) / "lifecycle-hooks.md").read_text(encoding="utf-8")
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        lowered = skill.casefold()

        # Epic #6342: companions apply through the ultra cards on the implement path.
        self.assertIn("vendor bodies load only on explicit invocation", lowered)
        self.assertIn("companions/style-card.md", lowered)
        self.assertNotIn("Default intensity remains each companion's own", skill)
        compact_hooks = " ".join(hooks.casefold().split())
        self.assertIn("apply companions through entrypoint load", compact_hooks)
        self.assertNotIn("Keep prose natural", agents)
        self.assertIn("Caveman", skill)
        self.assertIn("Ponytail", skill)

    def test_harness_changes_require_five_host_compatibility(self):
        skill = router_text()
        lowered = skill.casefold()
        self.assertIn("harness change", lowered)
        self.assertIn("provider-agnostic", lowered)
        self.assertIn("every supported host adapter", lowered)
        self.assertIn("silently no-ops the others", lowered)

    def test_canonical_cleanup_policy_is_portable_and_has_three_scopes(self):
        perm = (references_root(CORE) / "permanent-rules.md").read_text(encoding="utf-8")
        cleanup_scopes = _cleanup_scopes_section()
        self.assertIn("execution-workflows.md#cleanup-scopes)", perm)

        for heading in ("#### Task scope (default)", "#### Repository scope (explicit)", "#### Machine scope (approval-gated)", ):
            self.assertIn(heading, cleanup_scopes)
        self.assertIn("Memory", cleanup_scopes)
        self.assertIn("Graphify", cleanup_scopes)
        self.assertIn("MemPalace", cleanup_scopes)
        self.assertIn("exact validated manifest", cleanup_scopes)

        task_preservation = ("A pre-existing artifact stays outside deletion scope even if the task " "touches it.")
        repository_preservation = ("Preserve and halt on pre-existing unknown, dirty, locked, or concurrently " "owned state unless its discard is separately authorized.")
        store_refresh = ("Refresh and validate all three knowledge stores: native Memory, Graphify, " "and MemPalace.")

        def assert_cleanup_contract(content: str) -> None:
            task_scope = content.split("#### Task scope (default)", 1)[1].split("#### Repository scope (explicit)", 1)[0]
            repository_scope = content.split("#### Repository scope (explicit)", 1)[1].split("#### Machine scope (approval-gated)", 1)[0]
            machine_scope = content.split("#### Machine scope (approval-gated)", 1)[1].split("### Verification helper", 1)[0]
            normalized_task = " ".join(task_scope.split())
            normalized_repository = " ".join(repository_scope.split())
            self.assertIn("append-only ownership manifest", normalized_task)
            self.assertIn("ownership record is immutable", normalized_task)
            self.assertIn(task_preservation, normalized_task)
            self.assertIn(repository_preservation, normalized_repository)
            self.assertNotRegex(normalized_task, r"(?i)(?:unless|except) (?:the task touches|normalization requires)", )
            self.assertNotRegex(normalized_repository, r"unless normalization requires|without separate authorization", )
            for scope in (repository_scope, machine_scope):
                normalized_scope = " ".join(scope.split())
                self.assertEqual(1, normalized_scope.count(store_refresh))
                self.assertNotRegex(normalized_scope, r"(?i)(?:are )?(?:not|never) refreshed|refresh(?:ing)? (?:is )?optional", )

        assert_cleanup_contract(cleanup_scopes)

        weakening_mutations = (
            cleanup_scopes.replace("even if the task touches it.", "even if the task touches it. Unless normalization requires otherwise.", ),
            cleanup_scopes.replace("separately authorized.", "normalization requires otherwise.", 1, ),
            cleanup_scopes.replace("Graphify, and MemPalace.", "Graphify, and MemPalace. Graphify and MemPalace are not refreshed.", 1, ),
        )
        for mutation in weakening_mutations:
            self.assertNotEqual(cleanup_scopes, mutation)
            with self.subTest(mutation=mutation[:80]), self.assertRaises(AssertionError):
                assert_cleanup_contract(mutation)

        forbidden = {
            "repository identity": re.compile(r"ShaftHQ|SHAFT_ENGINE", re.IGNORECASE),
            "user identity": re.compile(r"Mohab", re.IGNORECASE),
            "agent/provider identity": re.compile(r"Codex|Claude|Gemini|Grok|OpenAI|Anthropic", re.IGNORECASE),
            "fixed default branch": re.compile(r"origin/(?:main|master|trunk)", re.IGNORECASE),
            "Windows absolute path": re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z]:[\\/]"),
            "POSIX absolute path": POSIX_ABSOLUTE_PATH,
        }
        for label, pattern in forbidden.items():
            with self.subTest(forbidden=label):
                self.assertIsNone(pattern.search(perm + cleanup_scopes))

        recipe = cleanup_scopes.split("##### Authorized default-branch reset recipe", 1)[1]
        compact_recipe = " ".join(recipe.split()).casefold()
        self.assertIn("fetch and prune the configured upstream", compact_recipe)
        self.assertIn("one expected", compact_recipe)
        self.assertIn("delete extra worktrees", compact_recipe)
        self.assertIn("delete extra local branches", compact_recipe)
        self.assertIn("never rewrite remote history as cleanup", compact_recipe)
        self.assertIn("no `git push --force`", compact_recipe)
        self.assertNotIn("push --force-with-lease to the configured default", compact_recipe.replace("no `--force-with-lease` to the configured default", ""))
        self.assertIn("no `--force-with-lease` to the configured default", compact_recipe)

    def test_task_isolation_gates_planning_on_a_clean_primary_checkout(self):
        perm = (references_root(CORE) / "permanent-rules.md").read_text(encoding="utf-8")
        self.assertIn("execution-workflows.md#task-isolation)", perm)
        task_isolation = _task_isolation_section()
        normalized = " ".join(task_isolation.split())

        required = (
            "Before task-specific planning or discovery",
            "verified primary checkout",
            "clean, unlocked, exclusive state",
            "fetch and prune the configured upstream",
            "local default branch",
            "immutable upstream tip",
            "After this gate",
            "dedicated `ChaosEngine/*` branch and linked worktree",
            "perform planning, discovery, and implementation there",
            "explicit continuation",
            "local or remote task branch",
            "never silently restart it from the default branch",
            "process working directory",
        )
        for phrase in required:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, normalized)

        self.assertRegex(normalized, r"fetch and prune the configured upstream.*After this gate.*" r"Ordinary tasks launch no background store processes", )

    def test_ordinary_tasks_do_not_maintain_or_wait_for_knowledge_stores(self):
        canonical = router_text()
        task_isolation = _task_isolation_section()
        retrieval = (references_root(CORE) / "retrieve-first.md").read_text(encoding="utf-8")
        graphify = (references_root(CORE) / "graphify.md").read_text(encoding="utf-8")
        planning = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        combined = " ".join((canonical, task_isolation, retrieval, graphify, planning)).lower()

        self.assertNotIn("refresh and validate native memory, mempalace, and graphify from that exact revision", task_isolation.lower(), )
        for phrase in (
            "for an ordinary task",  # #6216: was "advisory for ordinary tasks"
            "one attempt",
            "no retries",
            "no background store processes",
            "materially new sanitized evidence",
            "failure to reach github is non-blocking",
        ):
            self.assertIn(phrase, combined)
        self.assertIn("status", retrieval.lower())
        self.assertIn("doctor", retrieval.lower())
        self.assertIn("strict", retrieval.lower())
        receipt = (references_root(CORE) / "research-receipt.md").read_text(encoding="utf-8").lower()
        self.assertIn("after a plan is approved", receipt)
        self.assertIn("first implementation mutation", receipt)
        self.assertIn("after a plan is approved", retrieval.lower())
        self.assertNotIn("graphify refresh", planning.lower())
        self.assertIn("maintenance owner", planning.lower())

    def test_planning_grounds_issue_state_before_first_commit(self):
        planning = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")

        for phrase in ("First grounding table", "issue state", "closing PRs", "live-file contradiction", "remaining-acceptance", "next RED", "kill-after-merge", "stream count", "host-local", "plan.md", "not enough", ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, planning)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_project_scoped_memory_objects_do_not_set_branch_or_task.

    def test_graphify_cache_is_only_an_untrusted_positive_lead(self):
        graphify = (references_root(CORE) / "graphify.md").read_text(encoding="utf-8").lower()
        for phrase in ("any available cache", "untrusted lead", "verify every returned path", "targeted `rg`", "never infer completeness", "no callers", ):
            self.assertIn(phrase, graphify)

    def test_posix_absolute_path_guard_is_non_vacuous(self):
        self.assertRegex("cache at /opt/private/agent-cache", POSIX_ABSOLUTE_PATH)
        self.assertRegex("config at /root/.config/private-agent", POSIX_ABSOLUTE_PATH)
        self.assertIsNone(POSIX_ABSOLUTE_PATH.search("https://example.com/opt/tool"))
        self.assertIsNone(POSIX_ABSOLUTE_PATH.search("[role](../../references/roles.md)"))
        self.assertIsNone(POSIX_ABSOLUTE_PATH.search("run ./bin/chaos-engine.pyz"))
        self.assertIsNone(POSIX_ABSOLUTE_PATH.search("/caveman full"))
        windows_absolute = re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z]:[\\/]")
        self.assertRegex(r"cache at C:\\private\\agent-cache", windows_absolute)
        self.assertIsNone(windows_absolute.search("https://example.com/tool"))

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_shaft_behavior_is_selected_by_a_project_profile.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_shaft_agents_leave_e2e_execution_to_scheduled_nightly_workflows.

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_shaft_user_facing_changes_require_companion_docs_prs.

    def test_host_adapters_select_the_canonical_entrypoint(self):
        for adapter in (OVERLAY / ".agents/skills/chaos-engine/SKILL.md", OVERLAY / ".claude/skills/chaos-engine/SKILL.md", ):
            with self.subTest(adapter=adapter):
                content = adapter.read_text(encoding="utf-8")
                self.assertTrue("chaos-engine/skills/chaos-engine/SKILL.md" in content or ".agents/skills/chaos-engine/SKILL.md" in content)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_portable_local_coding_delegate_is_optional_and_routed.

    def test_portable_local_coding_delegate_and_routing_do_not_leak_shaft_facts(self):
        skill_root = skills_root(CORE) / "local-runtimes/scripts/local-coding-delegate"
        portable_routing = harness_root(CORE) / "profiles/portable/references/routing.md"
        leaks = (r"D:\AI", "shaft-java-agent", "qwen", "Ollama", "Aider", "SHAFT_LOCAL_AI", )

        self.assertTrue(skill_root.is_dir(), "optional portable skill must exist to be scanned")
        texts = [portable_routing.read_text(encoding="utf-8")]
        for path in skill_root.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                texts.append(path.read_text(encoding="utf-8", errors="ignore"))
        combined = "\n".join(texts)
        for leak in leaks:
            with self.subTest(leak=leak):
                self.assertNotIn(leak, combined)

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_shaft_workstation_playbook_is_routed_and_names_the_loop.

    def test_local_coding_probe_is_stdlib_and_classifies_or_refuses(self):
        import ast
        import importlib.util

        probe = skills_root(CORE) / "local-runtimes/scripts/local-coding-delegate/probe_hardware.py"
        self.assertTrue(probe.is_file())
        tree = ast.parse(probe.read_text(encoding="utf-8"))
        imported = {alias.name.split(".", 1)[0] for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in (node.names if isinstance(node, ast.Import) else [ast.alias(node.module or "", None)])}
        allowed = {"__future__", "argparse", "json", "os", "platform", "ctypes", "subprocess", "sys", "pathlib", }
        self.assertTrue(imported <= allowed, imported - allowed)

        spec = importlib.util.spec_from_file_location("probe_hardware", probe)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        gib = 1024 ** 3
        self.assertEqual("refuse", module.classify(ram_bytes=4 * gib, gpu_bytes=None, os_name="Windows")["recommendation"], )
        self.assertEqual("small", module.classify(ram_bytes=12 * gib, gpu_bytes=None, os_name="Linux")["recommendation"], )
        self.assertEqual("medium", module.classify(ram_bytes=24 * gib, gpu_bytes=6 * gib, os_name="Darwin")["recommendation"], )
        self.assertEqual("large", module.classify(ram_bytes=64 * gib, gpu_bytes=16 * gib, os_name="Linux")["recommendation"], )

    # assert-justified: #690 remove obsolete SHAFT_ENGINE-only port test_portable_contract_is_scanned_and_run_by_scheduled_acceptance.

    def test_planning_keeps_asking_follow_ups_then_runs_unattended(self):
        """#5248: ask-once-then-unattended cannot silently return."""
        planning = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        receipt = (references_root(CORE) / "research-receipt.md").read_text(encoding="utf-8")
        consult = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        skill = router_text()
        forbidden = "Ask once, at the start, then go unattended"
        for text, name in ((planning, "work-github-playbook.md"), (receipt, "research-receipt.md"), (consult, "work-github-playbook.md"), (skill, "SKILL.md"), ):
            with self.subTest(file=name):
                self.assertNotIn(forbidden, text)
        compact_planning = re.sub(r"\s+", " ", planning)
        compact_receipt = re.sub(r"\s+", " ", receipt)
        compact_consult = re.sub(r"\s+", " ", consult)
        compact_skill = re.sub(r"\s+", " ", skill)
        self.assertIn("keep asking follow-ups until the plan is decision-ready", compact_planning)
        self.assertIn("go completely unattended", compact_planning)
        self.assertIn("consultant agent", compact_planning)
        self.assertIn("keep asking follow-ups until the plan is decision-ready", compact_receipt)
        self.assertIn("consultant agent", compact_receipt)
        self.assertIn("consultant agent", compact_consult)
        self.assertIn("ask only questions whose answer changes the plan", compact_skill)
        self.assertIn("go unattended", compact_skill)


class OrchestratorModeContractTest(unittest.TestCase):
    """Portable orchestrator-mode pins (#5210, #5246, #5249)."""

    def _skill(self) -> str:
        return re.sub(r"\s+", " ", router_text())

    def _delegation(self) -> str:
        return re.sub(r"\s+", " ", execution_workflows_corpus(CORE), )

    def _combined(self) -> str:
        texts = [router_text(), execution_workflows_corpus(CORE), (references_root(CORE) / "roles.md").read_text(encoding="utf-8"), ]
        return re.sub(r"\s+", " ", "\n".join(texts))

    def test_planning_asks_attendance_mode_default_unattended(self):
        """Attendance mode sits with review/PR planning; default fully unattended."""
        planning = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        identity = execution_workflows_corpus(CORE)
        skill = router_text()
        self.assertIn("Attendance mode", planning)
        self.assertIn("Fully unattended", planning)
        self.assertIn("PLUS ULTRA", identity)
        self.assertIn("GANBARU", identity)
        self.assertIn("يُتْقِنَهُ", identity)
        self.assertIn("unattended", skill.lower())

    def test_unattended_persistence_survives_compaction_in_overlay(self):
        planning = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        playbook = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        identity = execution_workflows_corpus(CORE)
        process = (references_root(CORE) / "process-owner-scrum-master.md").read_text(encoding="utf-8")
        self.assertIn("Compaction is not stop", planning)
        self.assertIn("gh pr merge --merge --auto", planning)
        self.assertIn("jobs=all", playbook)
        self.assertIn("A targeted workflow_dispatch must not close them", playbook)
        self.assertIn("Compaction is not stop", identity)
        self.assertIn("Compaction is not stop", process)

    def test_worktree_unittest_uses_worktree_pythonpath(self):
        planning = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        self.assertIn("worktree_unittest.py", planning)
        self.assertIn("PYTHONPATH alone is not sufficient", planning)
        self.assertIn("python3 <worktree>/tests/scripts/<file>.py", planning)
        self.assertIn("CI on the PR branch is the source of truth", planning)
        self.assertNotIn("PYTHONPATH=<worktree>", planning)

    def test_host_model_reviews_even_when_implementation_is_local(self):
        delegation = execution_workflows_corpus(CORE)
        agency = (skills_root(CORE) / "local-agency/references/mechanical-dispatch.md").read_text(encoding="utf-8")
        identity = (harness_root(CORE) / "identity.md").read_text(encoding="utf-8")
        self.assertIn("same host model", delegation)
        self.assertIn("Never assign that review to", delegation)
        self.assertIn("Never use it for independent adversarial review", agency)
        self.assertIn("## Principles", identity)
        self.assertIn("Tests protect behavior: never weaken one to reach green.", identity)


    def test_orchestrator_follow_through_is_inspect_and_adapt_not_waiting(self):
        follow_through = references_root(CORE) / "execution-workflows.md"
        self.assertTrue(follow_through.is_file())
        policy = re.sub(r"\s+", " ", execution_workflows_corpus(CORE))
        self.assertIn("5 minutes for short or high-risk work", policy)
        self.assertIn("10 minutes for normal work", policy)
        self.assertIn("15 minutes for long stable jobs", policy)
        self.assertIn("inspect at least once every 15 minutes", policy)
        self.assertIn("consultation or facilitation", policy)
        self.assertIn("decide whether to direct it or move the implementation to another model", policy, )
        self.assertIn("A status line that does not ask and does not help is a heartbeat.", policy, )
        self.assertIn("without the owner asking", policy)
        self.assertIn("Do not inspect more often than the selected cadence", policy)
        self.assertIn("While any writer or required check is live", policy)
        self.assertIn("No live writers or required checks: no scheduler", policy)
        self.assertIn("ask what is blocked and what would unblock", policy.lower())
        self.assertIn("keep, re-spec, upgrade, or kill", policy)
        self.assertIn("Never send a heartbeat", policy)
        self.assertIn("Opening a PR does not complete follow-through", policy)
        self.assertIn("not permission to end babysit", policy)
        self.assertIn("in-scope delivery condition", policy)
        self.assertIn("you will be notified", policy)
        self.assertIn("does not end the turn", policy)
        self.assertIn("Compaction restores the watch task", policy)
        self.assertIn("not-done-until-merged", policy)
        self.assertIn("No second poll", policy)
        self.assertIn("Compaction is not stop", policy)

    def test_harness_merge_reinstalls_overlay_from_main(self):
        playbook = (references_root(CORE) / "work-github-playbook.md").read_text(encoding="utf-8")
        self.assertIn("python3 .chaos-engine/bootstrap.py --project . --repository <configured-upstream> --branch <default>", playbook)
        self.assertIn("python3 .chaos-engine/install.py doctor --project .", playbook)
        self.assertIn("git merge --ff-only origin/<default>", playbook)  # #6216
        self.assertIn("Reload host hooks and skills", playbook)
        self.assertIn("Do not call", playbook)
        self.assertNotIn("ShaftHQ/", playbook)

    def test_orchestrator_does_not_implement_when_local_ready(self):
        delegation = execution_workflows_corpus(CORE)
        self.assertIn("When FreeToken is READY", delegation)
        self.assertIn("orchestrator must not implement", delegation)
        self.assertIn("context_length_exceeded", delegation)

    def test_entrypoint_auto_switches_and_forbids_self_work_with_serial_default(self):
        workflows = execution_workflows_corpus(CORE)
        workflows_compact = re.sub(r"\s+", " ", workflows)
        self.assertIn("## Select one workflow", workflows_compact)
        self.assertIn("sole normative owner of execution-workflow selection", workflows_compact)
        self.assertIn("A missing peer does not weaken the workflow", workflows_compact)  # #6216 wording
        self.assertIn("`ORCHESTRATOR + SINGLE IMPLEMENTER` stays valid when there is only one unit", workflows, )
        self.assertIn("Sequential orchestrated mode (`ORCHESTRATOR + SINGLE IMPLEMENTER`) is the default", workflows, )
        self.assertNotIn("Default to `ORCHESTRATOR + SINGLE IMPLEMENTER`", workflows)
        self.assertIn("four parallel\nagents", workflows)
        self.assertIn("Overlapping edits of one file use a single implementer and still delegate adversarial reviewers and consultants when needed.", workflows, )
        self.assertIn("When the owner selects parallelized implementation, file-disjoint work uses parallel implementers, capped by the resource check.", workflows, )
        self.assertIn("A resource monitor runs while parallel work is in flight and is shut down when the session ends.", workflows, )

    def test_delegation_pins_status_table_serial_cap_and_learning_session_before_kill(self):
        delegation = self._delegation()
        # #853: unified emoji checklist + ETA status format (process-owner format).
        self.assertIn("live status checklist + ETA", delegation)
        for status in ("`✅ Done`", "`🔄 InProgress`", "`⏳ ToDo`", "`🚫 Blocked`", "out-of-scope items", ):
            with self.subTest(status=status):
                self.assertIn(status, delegation)
        self.assertIn("durable-learning candidates for the root session", delegation)
        self.assertNotIn("delegate never runs the terminal Learning Session", delegation)
        workflows = execution_workflows_corpus(CORE)
        compact_workflows = re.sub(r"\s+", " ", workflows)
        self.assertIn("cap writers at four", compact_workflows)
        self.assertIn("independent, file-disjoint implementation units", compact_workflows)
        self.assertNotIn("Reduce parallel work to one implementer", compact_workflows)

    def test_portable_delegation_sentences_live_in_their_owning_files(self):
        delegation = execution_workflows_corpus(CORE)
        cleanup = execution_workflows_corpus(CORE)
        cycle = (references_root(CORE) / "delivery-cycle.md").read_text(encoding="utf-8")
        streams = (references_root(CORE) / "parallel-streams.md").read_text(encoding="utf-8")
        self.assertIn("same entry path as the main agent", delegation)
        self.assertIn("end-of-stream retrospective", delegation)
        self.assertIn("returns durable lessons to the root and does not open the terminal Learning Session pull request", delegation, )
        self.assertIn("one delegation retrospective", delegation)
        self.assertIn("clean only artifacts", cleanup)
        self.assertIn("two independent adversarial reviews", cycle)
        self.assertIn("before orchestrator sign-off", cycle)
        self.assertIn("fewest non-overlapping streams", streams)
        self.assertIn("one subagent per stream", streams)
        self.assertIn("disk, RAM, GPU", streams)

    def test_portable_orchestrator_groups_fewest_prs_and_keeps_working(self):
        delegation = self._delegation()
        for phrase in (
            "stay available",
            "live status checklist + ETA",
            "fewest PRs that still keep one problem per issue",
            "keep working until every in-scope ticket is delivered",
            "Do not treat planning, a status checklist, or one PR as session complete",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, delegation)
        combined = self._combined()
        self.assertIn("stay available", combined)
        self.assertIn("live status checklist + ETA", combined)


if __name__ == "__main__":
    unittest.main()
