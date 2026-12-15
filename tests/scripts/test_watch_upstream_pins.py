"""Repository pins compared with the latest stable upstream."""

from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))  # noqa: E402,E702 - self-locating under python3 -I (#7197)
from scripts.ci.watch_upstream_pins import (
    _VERSION_KINDS,
    CAVEMAN_OVERLAY,
    Pin,
    Stable,
    apply_linked_pin,
    apply_release_files,
    compare_and_suggest,
    compare_pin,
    load_pins,
    main,
    newest_adoptium_version,
    newest_node_version,
    newest_stable_version,
    unlinked_pin_error,
    uv_release_from_github_payload,
)


ROOT = Path(__file__).resolve().parents[2]
from runtime.repo_layout import manifest_path  # noqa: E402
GRAPHIFY_URL = "https://pypi.org/pypi/graphifyy/json"
MEMPALACE_URL = "https://pypi.org/pypi/mempalace/json"


class MemoryIssues:
    def __init__(self) -> None:
        self.created: list[tuple[int, str, str]] = []
        self.updated: list[tuple[int, str]] = []
        self._open: dict[str, int] = {}
        self._next = 1

    def open_by_title(self, title: str) -> int | None:
        return self._open.get(title)

    def create(self, title: str, body: str) -> int:
        number = self._next
        self._next += 1
        self._open[title] = number
        self.created.append((number, title, body))
        return number

    def update(self, number: int, body: str) -> None:
        self.updated.append((number, body))


class RefusingStore:
    def open_by_title(self, title: str) -> int | None:
        raise AssertionError(title)

    def create(self, title: str, body: str) -> int:
        raise AssertionError(title)

    def update(self, number: int, body: str) -> None:
        raise AssertionError(number)


class WatchUpstreamPinsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)

    def write_repo(self, *, graphify: str = "0.9.43", mempalace: str = "3.10.0", receipt: str = "0.9.88") -> Path:
        root = Path(self.temporary.name)
        chaos = root
        spec = {
            "dependencies": {"mempalace": {"stableChannel": MEMPALACE_URL}, "graphify": {"stableChannel": GRAPHIFY_URL}, "memory": {"stableChannel": "https://registry.npmjs.org/@aictx%2fmemory/latest"}, },
            "tools": {"mempalace": {"package": f"mempalace=={mempalace}"}, "graphify": {"package": f"graphifyy=={graphify}"}, "memory": {"package": "@aictx/memory@0.2.1"}, "uv": {"package": "uv==0.11.29"}, },
        }
        (chaos / "dependencies.json").write_text(json.dumps(spec), encoding="utf-8")
        (root / ".chaos-engine-dependencies.json").write_text(json.dumps({"components": {"graphify": {"installedVersion": receipt, "version": receipt}}}), encoding="utf-8", )
        vendors = (("caveman", "a" * 40, "JuliusBrussee/caveman"), ("icm-architect", "b" * 40, "RinDig/icm-architect"), ("ponytail", "c" * 40, "DietrichGebert/ponytail"), )
        for name, commit, repository in vendors:
            pin_dir = chaos / "vendor" / name
            pin_dir.mkdir(parents=True)
            (pin_dir / "PIN.json").write_text(json.dumps({"repository": repository, "commit": commit}), encoding="utf-8", )
        return root

    def fetch_graphify_behind(self, pin: Pin) -> Stable:
        if pin.name == "graphify":
            return Stable(version="0.9.88")
        if pin.kind in {"pypi", "npm", "github-tag", "node-index", "adoptium"}:
            return Stable(version=pin.current)
        return Stable(release_commit=pin.current)

    def test_behind_pin_suggests_once_with_current_latest_and_url(self) -> None:
        root = self.write_repo()
        store = MemoryIssues()
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--root", str(root), "--write"], fetch=self.fetch_graphify_behind, store_factory=lambda _repo: store, )

        self.assertEqual(0, code)
        self.assertEqual(1, len(store.created))
        number, title, body = store.created[0]
        self.assertEqual("Upstream pin drift", title)
        self.assertIn("0.9.43", body)
        self.assertIn("0.9.88", body)
        self.assertIn(GRAPHIFY_URL, body)
        report = json.loads(buffer.getvalue())
        graphify = next(row for row in report if row["name"] == "graphify")
        self.assertEqual("0.9.43", graphify["current"])
        self.assertEqual("0.9.88", graphify["latest"])
        self.assertTrue(graphify["behind"])
        self.assertEqual(number, store.open_by_title(title))

    def test_second_run_does_not_open_another_suggestion(self) -> None:
        root = self.write_repo()
        store = MemoryIssues()
        args = ["--root", str(root), "--write"]
        with redirect_stdout(io.StringIO()):
            first = main(args, fetch=self.fetch_graphify_behind, store_factory=lambda _repo: store)
            second = main(args, fetch=self.fetch_graphify_behind, store_factory=lambda _repo: store)

        self.assertEqual(0, first)
        self.assertEqual(0, second)
        self.assertEqual(1, len(store.created))
        self.assertEqual(1, len(store.updated))
        self.assertEqual(store.created[0][0], store.updated[0][0])

    def test_matching_pins_suggest_nothing(self) -> None:
        root = self.write_repo()

        def fetch(pin: Pin) -> Stable:
            if pin.kind in {"pypi", "npm", "github-tag", "node-index", "adoptium"}:
                return Stable(version=pin.current)
            return Stable(release_commit=pin.current)

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--root", str(root), "--write"], fetch=fetch, store_factory=lambda _repo: RefusingStore(), )

        self.assertEqual(0, code)
        self.assertTrue(all(not row["behind"] for row in json.loads(buffer.getvalue())))

    def test_report_only_ignores_the_machine_receipt(self) -> None:
        root = self.write_repo(receipt="9.9.9")

        def fetch(pin: Pin) -> Stable:
            if pin.name == "graphify":
                return Stable(version="9.9.9", unreleased_version="9.9.10")
            if pin.kind in {"pypi", "npm", "github-tag", "node-index", "adoptium"}:
                return Stable(version=pin.current)
            return Stable(release_commit=pin.current)

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["--root", str(root)], fetch=fetch, store_factory=RefusingStore)

        self.assertEqual(0, code)
        rows = json.loads(buffer.getvalue())
        graphify = next(row for row in rows if row["name"] == "graphify")
        self.assertEqual("0.9.43", graphify["current"])
        self.assertEqual("9.9.9", graphify["latest"])
        self.assertNotEqual("9.9.9", graphify["current"])
        memory = next(row for row in rows if row["name"] == "memory")
        self.assertEqual("0.2.1", memory["current"])
        self.assertEqual("0.2.1", memory["latest"])
        self.assertNotEqual("9.9.9", memory["current"])
        self.assertNotEqual("9.9.9", memory["latest"])

    def test_mempalace_published_release_is_current_when_head_is_newer(self) -> None:
        pin = Pin("mempalace", "pypi", "3.10.0", MEMPALACE_URL)
        stable = Stable(version="3.10.0", release_commit="e" * 40, head_commit="f" * 40, unreleased_version="3.11.0", )

        verdict = compare_pin(pin, stable)

        self.assertFalse(verdict.behind)
        self.assertEqual("3.10.0", verdict.latest)
        self.assertNotEqual(stable.head_commit, verdict.latest)
        self.assertNotEqual(stable.unreleased_version, verdict.latest)

    def test_pypi_stable_channel_skips_prereleases_and_yanked_files(self) -> None:
        payload = {"info": {"version": "3.11.0rc1"}, "releases": {"3.11.0": [{"yanked": True}], "3.11.0rc1": [{"yanked": False}], "3.10.0": [{"yanked": False}], }, }

        latest = newest_stable_version(payload)
        verdict = compare_pin(Pin("mempalace", "pypi", "3.10.0", MEMPALACE_URL), Stable(version=latest, head_commit="f" * 40, unreleased_version="3.11.0"), )

        self.assertEqual("3.10.0", latest)
        self.assertFalse(verdict.behind)

    def test_adoptium_feature_line_ignores_a_newer_major_on_the_same_page(self) -> None:
        payload = {"versions": [{"major": 27, "openjdk_version": "27.0.1+0"}, {"major": 25, "openjdk_version": "25.0.5+8-LTS"}, {"major": 25, "openjdk_version": "25.0.4+7-LTS"}, ]}

        latest = newest_adoptium_version(payload, feature=25)
        verdict = compare_pin(Pin("java", "adoptium", "25.0.4+7", "https://api.adoptium.net/v3/info/release_versions?feature_version=25&release_type=ga", ), Stable(version=latest), )

        self.assertEqual("25.0.5+8", latest)
        self.assertTrue(verdict.behind)
        self.assertNotEqual("27.0.1+0", verdict.latest)

    def test_adoptium_build_only_bump_is_behind(self) -> None:
        payload = {
            "versions": [
                {"major": 25, "openjdk_version": "25+36"},
                {"major": 25, "openjdk_version": "25.0.4+7-LTS"},
                {"major": 25, "openjdk_version": "25.0.4.1+1"},
                {"major": 25, "openjdk_version": "25.0.4+8-LTS"},
                {"major": 25, "openjdk_version": "25.0.5+8-LTS"},
            ]
        }
        channel = "https://api.adoptium.net/v3/info/release_versions?feature_version=25&release_type=ga"
        latest = newest_adoptium_version(payload, feature=25)
        current = compare_pin(Pin("java", "adoptium", "25.0.4+7", channel), Stable(version="25.0.4+7"))
        build_only = compare_pin(Pin("java", "adoptium", "25.0.4+7", channel), Stable(version="25.0.4+8"))
        short_ga = compare_pin(Pin("java", "adoptium", "25.0.4+7", channel), Stable(version="25+36"))
        rebuild = compare_pin(Pin("java", "adoptium", "25.0.4+7", channel), Stable(version="25.0.4.1+1"))
        behind = compare_pin(Pin("java", "adoptium", "25.0.4+7", channel), Stable(version=latest))

        self.assertEqual("25.0.5+8", latest)
        self.assertFalse(current.behind)
        self.assertTrue(build_only.behind)
        self.assertFalse(short_ga.behind)
        self.assertTrue(rebuild.behind)
        self.assertTrue(behind.behind)
        self.assertEqual("25.0.5+8", behind.latest)
        self.assertNotEqual("25+36", behind.latest)

    def test_node_index_uses_the_lts_line_not_current(self) -> None:
        latest = newest_node_version([{"version": "v26.12.1", "lts": False}, {"version": "v24.19.0", "lts": "Krypton"}, {"version": "v24.18.0", "lts": "Krypton"}, {"version": "v22.22.0", "lts": "Jod"}, ])
        verdict = compare_pin(Pin("node", "node-index", "24.19.0", "https://nodejs.org/dist/index.json"), Stable(version=latest), )

        self.assertEqual("24.19.0", latest)
        self.assertFalse(verdict.behind)

    def test_tip_pin_equal_to_head_is_current_even_when_ahead_of_release(self) -> None:
        """#7432: pin == default-branch tip is current; release remains latest for older pins."""
        release = "2" * 40
        head = "3" * 40
        url = "https://github.com/JuliusBrussee/caveman"
        tip = compare_pin(Pin("caveman", "git", head, url, repository="JuliusBrussee/caveman"), Stable(release_commit=release, head_commit=head), )
        older = compare_pin(Pin("caveman", "git", "1" * 40, url, repository="JuliusBrussee/caveman"), Stable(release_commit=release, head_commit=head), )
        self.assertFalse(tip.behind)
        self.assertEqual(head, tip.latest)
        self.assertTrue(older.behind)
        self.assertEqual(release, older.latest)

    def test_git_latest_is_the_release_commit_not_a_newer_head(self) -> None:
        old = "1" * 40
        release = "2" * 40
        head = "3" * 40
        url = "https://github.com/JuliusBrussee/caveman"
        behind = compare_pin(Pin("caveman", "git", old, url, repository="JuliusBrussee/caveman", overlay=CAVEMAN_OVERLAY), Stable(release_commit=release, head_commit=head), )
        current = compare_pin(Pin("caveman", "git", release, url, repository="JuliusBrussee/caveman"), Stable(release_commit=release, head_commit=head), )

        self.assertTrue(behind.behind)
        self.assertEqual(release, behind.latest)
        self.assertNotEqual(head, behind.latest)
        self.assertFalse(current.behind)

    def test_repo_without_releases_uses_default_branch_head(self) -> None:
        head = "4" * 40
        old = "5" * 40
        url = "https://github.com/RinDig/icm-architect"
        current = compare_pin(Pin("icm-architect", "git", head, url, repository="RinDig/icm-architect"), Stable(head_commit=head), )
        behind = compare_pin(Pin("icm-architect", "git", old, url, repository="RinDig/icm-architect"), Stable(head_commit=head), )

        self.assertFalse(current.behind)
        self.assertTrue(behind.behind)
        self.assertEqual(head, behind.latest)

    def test_caveman_issue_requires_reapplying_the_overlay(self) -> None:
        root = self.write_repo()
        pins = load_pins(root)
        upstream = {}
        for pin in pins:
            if pin.kind in {"pypi", "npm", "github-tag", "node-index", "adoptium"}:
                upstream[pin.name] = Stable(version=pin.current)
            elif pin.name == "caveman":
                upstream[pin.name] = Stable(release_commit="d" * 40, head_commit="e" * 40)
            else:
                upstream[pin.name] = Stable(release_commit=pin.current)
        store = MemoryIssues()

        _verdicts, action = compare_and_suggest(pins, upstream, store)

        self.assertEqual("created", action)
        self.assertEqual(1, len(store.created))
        body = store.created[0][2]
        self.assertIn("vendor/caveman/INVENTORY.md", body)
        self.assertIn("re-apply", body.lower())
        self.assertIn("a" * 40, body)
        self.assertIn("d" * 40, body)
        self.assertIn("https://github.com/JuliusBrussee/caveman", body)

    def test_several_drifts_stay_one_suggestion(self) -> None:
        pins = (Pin("graphify", "pypi", "0.9.43", GRAPHIFY_URL), Pin("ponytail", "git", "c" * 40, "https://github.com/DietrichGebert/ponytail"), )
        upstream = {"graphify": Stable(version="0.9.88"), "ponytail": Stable(release_commit="9" * 40, head_commit="8" * 40), }
        store = MemoryIssues()

        _verdicts, action = compare_and_suggest(pins, upstream, store)

        self.assertEqual("created", action)
        self.assertEqual(1, len(store.created))
        body = store.created[0][2]
        self.assertIn("0.9.43", body)
        self.assertIn("0.9.88", body)
        self.assertIn(GRAPHIFY_URL, body)
        self.assertIn("c" * 40, body)
        self.assertIn("9" * 40, body)
        self.assertNotIn("8" * 40, body)

    def test_every_vendor_pin_is_watched_and_other_tools_are_not(self) -> None:
        root = self.write_repo()
        extra = root / "vendor" / "extra"
        extra.mkdir()
        (extra / "PIN.json").write_text(json.dumps({"repository": "acme/extra", "commit": "6" * 40}), encoding="utf-8", )

        pins = {pin.name: pin for pin in load_pins(root)}

        self.assertEqual({"mempalace", "graphify", "memory", "caveman", "icm-architect", "ponytail", "extra"}, set(pins), )
        self.assertEqual("npm", pins["memory"].kind)
        self.assertEqual("0.2.1", pins["memory"].current)
        self.assertEqual(CAVEMAN_OVERLAY, pins["caveman"].overlay)
        self.assertEqual("", pins["ponytail"].overlay)
        self.assertEqual("", pins["extra"].overlay)

    def test_repository_pins_follow_the_committed_files(self) -> None:
        self.assertTrue((manifest_path(ROOT, "dependencies.json")).is_file())
        names = {pin.name for pin in load_pins(ROOT)}
        self.assertIn("mempalace", names)
        self.assertIn("caveman", names)
        self.assertTrue(any(name.startswith("ci-python@3.14") for name in names), names)
        self.assertFalse(any(name.startswith("ci-python@3.11") for name in names), names)
        self.assertFalse(any(name.startswith("ci-python@3.13") for name in names), names)

    def test_workflow_schedules_the_same_entry_and_is_inventoried(self) -> None:
        text = (ROOT / ".github" / "workflows" / "upstream-watch.yml").read_text(encoding="utf-8")
        cron = re.search(r"cron:\s*'([^']+)'", text)
        self.assertIsNotNone(cron)
        fields = cron.group(1).split()
        minute, hour, day_of_month, month, day_of_week = fields
        self.assertEqual(5, len(fields))
        self.assertTrue(day_of_week != "*" or day_of_month == "*", cron.group(1))
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("python3 scripts/ci/watch_upstream_pins.py --write", text)
        self.assertIn("issues: write", text)
        self.assertNotEqual("", minute + hour + month)
        self.assertIn("permissions:", text)

    def test_pr_gate_selects_this_module_for_pins_and_the_workflow(self) -> None:
        # The harness has no SHAFT pr-gate classifier. The weekly workflow is the selector.
        workflow = (ROOT / ".github" / "workflows" / "upstream-watch.yml").read_text(encoding="utf-8")
        self.assertIn("python3 scripts/ci/watch_upstream_pins.py --write", workflow)
        self.assertNotIn("--apply", workflow)
        script = (ROOT / "scripts/ci/watch_upstream_pins.py").read_text(encoding="utf-8")
        self.assertIn("dependencies.json", script)
        self.assertIn("vendor/*/PIN.json", script)


class LinkedPinSyncTest(unittest.TestCase):
    """A newer stable release moves every consumer, or the bump is rejected."""

    OLD = "0.11.29"
    NEW = "0.12.4"
    WINDOWS_OLD = "a" * 64
    LINUX_OLD = "b" * 64
    WINDOWS_NEW = "c" * 64
    LINUX_NEW = "d" * 64

    def spec(self) -> dict:
        return {
            "dependencies": {"python": {"minimumVersion": "3.14.0", "maximumSeries": "3.14"}, "mempalace": {"stableChannel": MEMPALACE_URL}, "graphify": {"stableChannel": GRAPHIFY_URL}, },
            "runtimes": {
                "python": {"version": "3.11", "provider": "uv-managed"},
                "uv": {
                    "version": self.OLD,
                    "artifacts": {
                        "windows-x64": {"url": f"https://github.com/astral-sh/uv/releases/download/{self.OLD}/uv-x86_64-pc-windows-msvc.zip", "sha256": self.WINDOWS_OLD, },
                        "linux-x64": {"url": f"https://github.com/astral-sh/uv/releases/download/{self.OLD}/uv-x86_64-unknown-linux-gnu.tar.gz", "sha256": self.LINUX_OLD, },
                    },
                },
            },
            "tools": {"uv": {"package": f"uv=={self.OLD}"}, "mempalace": {"package": "mempalace==3.10.0"}, "graphify": {"package": "graphifyy==0.9.88"}, },
        }

    def wrappers(self) -> dict[str, str]:
        return {
            "install.ps1": (f'$digest = "{self.WINDOWS_OLD}"\n' f'Invoke-WebRequest "https://github.com/astral-sh/uv/releases/download/{self.OLD}/uv-win.zip"\n'),
            "install.sh": (f'uv_sha={self.LINUX_OLD}\n' f'fetch "$uv_archive" "https://github.com/astral-sh/uv/releases/download/{self.OLD}/uv-linux.tar.gz"\n'),
        }

    def release(self) -> dict:
        return {"component": "uv", "version": self.NEW, "artifacts": {"windows-x64": {"sha256": self.WINDOWS_NEW}, "linux-x64": {"sha256": self.LINUX_NEW}, }, }

    def test_stable_release_rewrites_every_consumer_and_rejects_one_side(self) -> None:
        updated, wrappers = apply_linked_pin(self.spec(), self.wrappers(), self.release())
        self.assertIsNone(unlinked_pin_error(updated, wrappers, "uv"))
        self.assertEqual(f"uv=={self.NEW}", updated["tools"]["uv"]["package"])
        self.assertEqual(self.NEW, updated["runtimes"]["uv"]["version"])
        for platform, row in updated["runtimes"]["uv"]["artifacts"].items():
            self.assertIn(self.NEW, row["url"])
            self.assertNotIn(self.OLD, row["url"])
            self.assertEqual(self.WINDOWS_NEW if platform.startswith("windows") else self.LINUX_NEW, row["sha256"], )
        for text in wrappers.values():
            self.assertIn(self.NEW, text)
            self.assertNotIn(self.OLD, text)
        self.assertIn(self.WINDOWS_NEW, wrappers["install.ps1"])
        self.assertIn(self.LINUX_NEW, wrappers["install.sh"])
        self.assertEqual("3.11", updated["runtimes"]["python"]["version"])
        self.assertEqual("3.14", updated["dependencies"]["python"]["maximumSeries"])
        self.assertNotEqual(updated["runtimes"]["python"]["version"], updated["dependencies"]["python"]["maximumSeries"], )
        self.assertEqual("mempalace==3.10.0", updated["tools"]["mempalace"]["package"])
        one_sided = json.loads(json.dumps(updated))
        one_sided["tools"]["uv"]["package"] = "uv==9.9.9"
        self.assertIsNotNone(unlinked_pin_error(one_sided, wrappers, "uv"))
        with self.assertRaises(ValueError):
            apply_linked_pin(self.spec(), self.wrappers(), {"component": "python", "version": "3.14.8", "artifacts": {}})

    def test_apply_writes_the_linked_files_from_a_fixture_release(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        chaos = root
        (chaos / "dependencies.json").write_text(json.dumps(self.spec()), encoding="utf-8")
        (chaos / "install.ps1").write_text(self.wrappers()["install.ps1"], encoding="utf-8")
        (chaos / "install.sh").write_text(self.wrappers()["install.sh"], encoding="utf-8")
        for name, commit, repository in (("caveman", "a" * 40, "JuliusBrussee/caveman"), ("icm-architect", "b" * 40, "RinDig/icm-architect"), ("ponytail", "c" * 40, "DietrichGebert/ponytail"), ):
            pin_dir = chaos / "vendor" / name
            pin_dir.mkdir(parents=True)
            (pin_dir / "PIN.json").write_text(json.dumps({"repository": repository, "commit": commit}), encoding="utf-8", )
        spec = self.spec()
        spec["dependencies"]["mempalace"] = {"stableChannel": MEMPALACE_URL}
        spec["dependencies"]["graphify"] = {"stableChannel": GRAPHIFY_URL}
        spec["tools"]["graphify"] = {"package": "graphifyy==0.9.88"}
        # #7738: every runtime pin must be watched, so the fixture names uv's channel.
        spec["dependencies"]["uv"] = {"stableChannel": "https://api.github.com/repos/astral-sh/uv/releases/latest"}
        (chaos / "dependencies.json").write_text(json.dumps(spec), encoding="utf-8")

        def fetch(pin: Pin) -> Stable:
            if pin.kind in _VERSION_KINDS:
                return Stable(version=pin.current)
            return Stable(release_commit=pin.current)

        with redirect_stdout(io.StringIO()):
            code = main(["--root", str(root), "--apply"], fetch=fetch, release_for=lambda component: self.release() if component == "uv" else None, )
        self.assertEqual(0, code)
        written = json.loads((chaos / "dependencies.json").read_text(encoding="utf-8"))
        ps1 = (chaos / "install.ps1").read_text(encoding="utf-8")
        shell = (chaos / "install.sh").read_text(encoding="utf-8")
        self.assertEqual(self.NEW, written["runtimes"]["uv"]["version"])
        self.assertEqual(f"uv=={self.NEW}", written["tools"]["uv"]["package"])
        self.assertIn(self.NEW, ps1)
        self.assertIn(self.NEW, shell)
        self.assertIn(self.WINDOWS_NEW, ps1)
        self.assertIn(self.LINUX_NEW, shell)
        self.assertEqual("3.11", written["runtimes"]["python"]["version"])
        self.assertEqual("3.14", written["dependencies"]["python"]["maximumSeries"])

    def test_equal_release_does_not_rewrite_the_live_pin_files(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        chaos = root
        (chaos / "dependencies.json").write_text(json.dumps(self.spec()), encoding="utf-8")
        (chaos / "install.ps1").write_text(self.wrappers()["install.ps1"], encoding="utf-8")
        (chaos / "install.sh").write_text(self.wrappers()["install.sh"], encoding="utf-8")
        before = {path.name: path.read_bytes() for path in (chaos / "dependencies.json", chaos / "install.ps1", chaos / "install.sh")}
        apply_release_files(root, {"component": "uv", "version": self.OLD, "artifacts": {"windows-x64": {"sha256": self.WINDOWS_OLD}, "linux-x64": {"sha256": self.LINUX_OLD}, }})
        after = {path.name: path.read_bytes() for path in (chaos / "dependencies.json", chaos / "install.ps1", chaos / "install.sh")}
        self.assertEqual(before, after)

    def test_vendor_pin_without_spec_does_not_exit_zero(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        pin = root / "vendor" / "caveman"
        pin.mkdir(parents=True)
        (pin / "PIN.json").write_text(json.dumps({"repository": "JuliusBrussee/caveman", "commit": "a" * 40}), encoding="utf-8", )
        with self.assertRaisesRegex(ValueError, "without dependencies.json"):
            load_pins(root)
        with redirect_stderr(io.StringIO()):
            code = main(["--root", str(root)])
        self.assertEqual(1, code)

    def test_github_payload_requires_every_os_digest(self) -> None:
        assets = [
            {"name": filename, "digest": "sha256:" + ("ab" * 32)}
            for filename in (
                "uv-x86_64-pc-windows-msvc.zip",
                "uv-aarch64-pc-windows-msvc.zip",
                "uv-x86_64-unknown-linux-gnu.tar.gz",
                "uv-aarch64-unknown-linux-gnu.tar.gz",
                "uv-x86_64-apple-darwin.tar.gz",
                "uv-aarch64-apple-darwin.tar.gz",
            )
        ]
        release = uv_release_from_github_payload({"tag_name": "0.12.4", "assets": assets})
        self.assertEqual("uv", release["component"])
        self.assertEqual("0.12.4", release["version"])
        self.assertEqual(set(release["artifacts"]), {"windows-x64", "windows-arm64", "linux-x64", "linux-arm64", "macos-x64", "macos-arm64", })
        with self.assertRaises(Exception):
            uv_release_from_github_payload({"tag_name": "0.12.4", "assets": assets[:-1]})


if __name__ == "__main__":
    unittest.main()


class PreserveFormatTest(unittest.TestCase):
    """#7205: a one-pin bump edits one line, keeping compact entries compact."""

    def test_one_pin_bump_keeps_layout(self):
        from scripts.ci.watch_upstream_pins import preserve_format, apply_release_files  # noqa: F401
        text = '{\n  "a": {"package": "x==1.0", "with": ["y==2"]},\n  "b": {"package": "z==3"}\n}\n'
        before = json.loads(text)
        after = json.loads(text)
        after["a"]["package"] = "x==1.1"
        rewritten = preserve_format(text, before, after)
        self.assertEqual(text.replace("x==1.0", "x==1.1"), rewritten)
        self.assertEqual(after, json.loads(rewritten))

    def test_structural_change_falls_back_to_pretty_print(self):
        from scripts.ci.watch_upstream_pins import preserve_format
        before = {"a": "1"}
        after = {"a": "1", "b": "2"}
        self.assertEqual(json.dumps(after, indent=2) + "\n", preserve_format('{"a": "1"}', before, after))

    def test_workflow_no_longer_rewrites_moved_chaos_engine_pins(self):
        # #8057: the linked installer pins live in the harness now.
        workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/upstream-watch.yml").read_text(encoding="utf-8")
        self.assertNotIn("--apply", workflow)
        self.assertNotIn("chaos-engine/", workflow)
        self.assertNotIn("contents: write", workflow)


class FullCoverage7738Test(unittest.TestCase):
    """Consolidated #7738 full pin coverage, LTS, and held-back checks."""

    def test_repository_spec_exemptions_and_new_pin_failure(self):
        import scripts.ci.watch_upstream_pins as wup

        names = {pin.name for pin in load_pins(ROOT)}
        for tok in ("mempalace", "context7", "chrome-devtools-mcp", "runtime-python"):
            self.assertIn(tok, names)
        self.assertTrue(any(n.startswith("ci-python@3.14") for n in names), names)
        self.assertFalse(any(n.startswith(("ci-python@3.11", "ci-python@3.13", "ci-runner@ubuntu-22.04")) for n in names), names)
        with self.assertRaisesRegex(ValueError, "dependencies.brand-new-tool"):
            wup.require_full_coverage({"dependencies": {"brand-new-tool": {}}, "runtimes": {}}, [])
        for key, reason in wup.COVERAGE_EXEMPT.items():
            self.assertTrue(reason.strip(), key)
        self.assertNotIn("runtimes.python", wup.COVERAGE_EXEMPT)
        self.assertNotIn("ci-java@17", wup.HELD_BACK)
        self.assertNotIn("ci-python@3.11", wup.HELD_BACK)
        self.assertIn("artcraft-suite-skills", wup.HELD_BACK)
        art_pin = Pin(
            name="artcraft-suite-skills",
            kind="git",
            current="e44d3a1ac48b8e3336741469a6e0c6cd2dd1ffc1",
            upstream_url="https://github.com/storytold/craft-ai-integrations",
        )
        self.assertFalse(
            wup.compare_pin(
                art_pin,
                Stable(head_commit="145a4f1c9c6bdee4dc08fea5b7f8396ca11940f3"),
            ).behind
        )
        self.assertTrue(
            wup.compare_pin(
                art_pin,
                Stable(head_commit="f" * 40),
            ).behind
        )

    def test_workflow_pom_composite_and_lts_series_coverage(self):
        from unittest import mock
        import scripts.ci.watch_upstream_pins as wup

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            wf = root / ".github" / "workflows"
            wf.mkdir(parents=True)
            (wf / "a.yml").write_text("      node-version: '20'\n      java-version: 17\n      python-version: '3.12'\n      maven-version: '3.9.12'\n      python-version: ${{ matrix.python }}\n      node-version: lts/*\n", encoding="utf-8")
            (root / "pom.xml").write_text("<jdk.version>25</jdk.version>", encoding="utf-8")
            pins = sorted(p.name for p in wup.repository_runtime_pins(root))
        self.assertEqual(["ci-java@17 (.github/workflows/a.yml)", "ci-java@25 (pom.xml)", "ci-maven@3.9.12 (.github/workflows/a.yml)", "ci-node@20 (.github/workflows/a.yml)", "ci-python@3.12 (.github/workflows/a.yml)"], pins)
        with tempfile.TemporaryDirectory() as tmp:
            wf = Path(tmp, ".github", "workflows")
            wf.mkdir(parents=True)
            (wf / "a.yml").write_text("    runs-on: ubuntu-22.04\n      - uses: actions/cache@v4\n      maven-version: 3.9.12\n", encoding="utf-8")
            act = Path(tmp, ".github", "actions", "env")
            act.mkdir(parents=True)
            (act / "action.yml").write_text("inputs:\n  node-version:\n    default: '25'\n", encoding="utf-8")
            rp = {p.name: p for p in wup.repository_runtime_pins(Path(tmp))}
        self.assertTrue(any(k.startswith("ci-runner@ubuntu-22.04") for k in rp))
        self.assertTrue(any(k.startswith("ci-action@actions/cache@v4") for k in rp))
        self.assertTrue(any(p.kind == "maven-central" for p in rp.values()))
        self.assertTrue(any(p.current == "25" for p in rp.values()))
        self.assertTrue(wup.compare_pin(next(v for k, v in rp.items() if k.startswith("ci-runner@ubuntu-22.04")), Stable(version="ubuntu-latest")).behind)
        self.assertTrue(compare_pin(Pin("java-feature", "series-java", "25", "x"), Stable(version="27")).behind)
        self.assertFalse(compare_pin(Pin("java-feature", "series-java", "25", "x"), Stable(version="25")).behind)
        self.assertFalse(compare_pin(Pin("python", "series-python", "3.14", "x"), Stable(version="3.14.2")).behind)
        self.assertTrue(compare_pin(Pin("python", "series-python", "3.14", "x"), Stable(version="3.16.0")).behind)
        self.assertFalse(compare_pin(Pin("python", "series-python", "3.14", "u"), Stable(version="3.15.0")).behind)
        self.assertTrue(compare_pin(Pin("python", "series-python", "3.12", "u"), Stable(version="3.15.0")).behind)
        self.assertTrue(compare_pin(Pin("ci-node@24", "series-node", "24", "x"), Stable(version="26.13.0")).behind)
        self.assertTrue(compare_pin(Pin("ci-java@26", "series-java", "26", "u"), Stable(version="25")).behind)
        py_payload = [{"name": "Python 3.15.0", "pre_release": False, "is_published": True}, {"name": "Python 3.16.0a1", "pre_release": True, "is_published": True}, {"name": "Python 2.7.18", "pre_release": False, "is_published": True}]
        self.assertEqual("3.15.0", wup.newest_python_version(py_payload))
        versions = "".join(f"<version>{v}</version>" for v in ("3.9.12", "4.0.0-rc-5", "3.10.0"))
        self.assertEqual("3.10.0", wup.newest_maven_version(f"<versions>{versions}</versions>"))
        spec_pins = {p.name: p for p in wup.runtime_pins({"dependencies": {"python": {"maximumSeries": "3.14"}}, "runtimes": {"python": {"version": "3.14"}}})}
        self.assertEqual(("3.14", "3.14"), (spec_pins["python"].current, spec_pins["runtime-python"].current))
        with mock.patch.object(wup, "_request_json", return_value=(200, {"most_recent_lts": 25, "most_recent_feature_release": 27})):
            self.assertEqual("25", wup.fetch_java_feature("u").version)
        with mock.patch.object(wup, "_request_json", return_value=(200, [{"version": "v27.1.0", "lts": False}, {"version": "v26.13.0", "lts": "Krypton"}])):
            self.assertEqual("26.13.0", wup.fetch_newest_node("u").version)

    def test_addon_artcraft_suite_upstream_skills_pin_is_discovered_and_watched(self):
        import scripts.ci.watch_upstream_pins as wup

        pins = {p.name: p for p in load_pins(ROOT)}
        self.assertIn("artcraft-suite-skills", pins)
        pin = pins["artcraft-suite-skills"]
        self.assertEqual("git", pin.kind)
        self.assertEqual("storytold/craft-ai-integrations", pin.repository)
        self.assertRegex(pin.current, r"^[0-9a-f]{40}$")
        self.assertTrue(compare_pin(pin, Stable(head_commit="f" * 40)).behind)
        self.assertFalse(compare_pin(pin, Stable(head_commit=pin.current)).behind)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctl = root / "addons" / "artcraft-suite" / "scripts" / "artcraft_ctl.py"
            ctl.parent.mkdir(parents=True)
            ctl.write_text('UPSTREAM_SKILLS_REPO = "storytold/craft-ai-integrations"\nUPSTREAM_SKILLS_REF = "main"\n', encoding="utf-8")
            self.assertEqual([], wup.addon_skill_pins(root))
            ctl.write_text('UPSTREAM_SKILLS_REPO = "storytold/craft-ai-integrations"\nUPSTREAM_SKILLS_REF = ""\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                wup.addon_skill_pins(root)


