"""Comprehensive tests for once-per-project, delta-optimized SHAFT provisioning."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
OLD = "10.4.20261108"
NEW = "10.4.20261112"


def _load(name: str, relative: str):
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _modules():
    boot = _load("bootstrap", "installer/bootstrap.py")
    detect = _load("ce_shaft_detect", "harness/packs/shaft/detect.py")
    sync = _load("ce_shaft_sync", "harness/packs/shaft/sync.py")
    prov = _load("ce_shaft_provision", "harness/packs/shaft/provision.py")
    return boot, detect, sync, prov


def _pom(version: str, artifact: str = "SHAFT_ENGINE", group: str = "io.github.shafthq") -> str:
    return "\n".join(
        [
            "<project>",
            "  <dependencies>",
            "    <dependency>",
            f"      <groupId>{group}</groupId>",
            f"      <artifactId>{artifact}</artifactId>",
            f"      <version>{version}</version>",
            "    </dependency>",
            "  </dependencies>",
            "</project>",
            "",
        ]
    )


def _skill_bytes(name: str, version: str = "1") -> bytes:
    return f"---\nname: {name}\ndescription: test skill v{version}\n---\n# {name} v{version}\n".encode("utf-8")


class _DeltaFixtureServer:
    """HTTP fixture server supporting ETag / 304 Not Modified and commit-pinned trees."""

    def __init__(self, boot_mod, *, tags_to_commits: dict[str, str], trees: dict[str, dict[str, bytes]]):
        self.boot = boot_mod
        self.tags_to_commits = dict(tags_to_commits)
        self.trees = dict(trees)
        self.requests: list[tuple[str, int, str]] = []
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> str:
        srv = self

        def _tree_sha(tag_name: str, commit: str) -> str:
            return hashlib.sha1(f"{commit}:{tag_name}".encode("utf-8")).hexdigest()

        def _blobs_for(commit: str) -> dict[str, tuple[str, bytes]]:
            raw_files = srv.trees[commit]
            return {rel: (srv.boot.git_blob_sha1(data), data) for rel, data in raw_files.items()}

        def _tree_payload(sha: str) -> list[dict[str, str]] | None:
            for commit in srv.trees:
                by_sha: dict[str, list[dict[str, str]]] = {}
                dir_children: dict[str, dict[str, str]] = {}
                for rel, (bsha, _data) in sorted(_blobs_for(commit).items()):
                    full_rel = rel if rel.startswith(("shaft-skills/", "scripts/")) else f"shaft-skills/{rel}"
                    segs = full_rel.split("/")
                    for idx in range(len(segs) - 1):
                        parent = "/".join(segs[:idx])
                        child = segs[idx]
                        child_path = "/".join(segs[: idx + 1])
                        dir_children.setdefault(parent, {})[child] = "tree"
                        dir_children.setdefault(child_path, {})
                    parent = "/".join(segs[:-1])
                    dir_children.setdefault(parent, {})[segs[-1]] = f"blob:{bsha}"
                for dpath, children in dir_children.items():
                    tsha = commit if dpath == "" else _tree_sha(dpath, commit)
                    rows = []
                    for cname, ctype in sorted(children.items()):
                        cpath = f"{dpath}/{cname}" if dpath else cname
                        if ctype == "tree":
                            rows.append({"path": cname, "type": "tree", "sha": _tree_sha(cpath, commit)})
                        else:
                            rows.append({"path": cname, "type": "blob", "sha": ctype.split(":", 1)[1]})
                    by_sha[tsha] = rows
                if sha in by_sha:
                    return by_sha[sha]
            return None

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                inm = self.headers.get("If-None-Match", "").strip()
                parts = path.strip("/").split("/")
                body: bytes | None = None
                etag = ""

                repo_prefixes = ("/repos/AutomatestHQ/shaft", "/repos/ShaftHQ/shaft", "/repos/ShaftHQ/SHAFT_ENGINE")
                matched_repo = next((rp for rp in repo_prefixes if path.startswith(rp + "/")), "")
                subpath = path[len(matched_repo):] if matched_repo else ""

                if subpath.startswith("/git/ref/tags/"):
                    tag = path.rsplit("/", 1)[-1]
                    commit = srv.tags_to_commits.get(tag)
                    if commit is None:
                        self.send_error(404, f"fixture-404-tag: {path}")
                        return
                    etag = f'"ref-{tag}-{commit[:12]}"'
                    if inm == etag:
                        srv.requests.append((path, 304, inm))
                        self.send_response(304)
                        self.end_headers()
                        return
                    body = json.dumps({"object": {"type": "commit", "sha": commit}}).encode("utf-8")
                elif subpath == "/tags":
                    etag = '"tags-list"'
                    if inm == etag:
                        srv.requests.append((path, 304, inm))
                        self.send_response(304)
                        self.end_headers()
                        return
                    body = json.dumps([{"name": t} for t in sorted(srv.tags_to_commits)]).encode("utf-8")
                elif subpath.startswith("/git/trees/"):
                    sha = path.rsplit("/", 1)[-1]
                    tree_rows = _tree_payload(sha)
                    if tree_rows is not None:
                        etag = f'"tree-{sha}"'
                        if inm == etag:
                            srv.requests.append((path, 304, inm))
                            self.send_response(304)
                            self.end_headers()
                            return
                        body = json.dumps({"tree": tree_rows}).encode("utf-8")
                    else:
                        self.send_error(404, f"fixture-404-tree: {path}")
                        return
                elif len(parts) >= 4 and parts[0] in {"AutomatestHQ", "ShaftHQ"} and parts[1] in {"shaft", "SHAFT_ENGINE"}:
                    commit = parts[2]
                    rel = "/".join(parts[3:])
                    rel_short = rel[len("shaft-skills/") :] if rel.startswith("shaft-skills/") else rel
                    files = srv.trees.get(commit, {})
                    content = files.get(rel) or files.get(rel_short)
                    if content is None:
                        self.send_error(404, f"fixture-404-blob: {path}")
                        return
                    etag = f'"{srv.boot.git_blob_sha1(content)}"'
                    body = content
                else:
                    self.send_error(404, f"fixture-404-route: {path}")
                    return

                srv.requests.append((path, 200, inm))
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                if etag:
                    self.send_header("ETag", etag)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()


def _healthy_fake_runner_factory(env: dict[str, str], detect_mod):
    calls: list[list[str]] = []

    def runner(argv, **_kwargs):
        calls.append([str(x) for x in argv])
        data_root = detect_mod.shaft_agentic_data_root(env)
        data_root.mkdir(parents=True, exist_ok=True)
        mcp_jar = data_root / "shaft-mcp.jar"
        cli_jar = data_root / "shaft-cli.jar"
        mcp_jar.write_bytes(b"jar-mcp")
        cli_jar.write_bytes(b"jar-cli")
        client = "claude"
        if "--client" in argv:
            idx = argv.index("--client")
            if idx + 1 < len(argv):
                client = str(argv[idx + 1])
        tag = NEW
        if "--version" in argv:
            idx = argv.index("--version")
            if idx + 1 < len(argv):
                tag = str(argv[idx + 1])
        receipt = {
            "schemaVersion": 1,
            "version": tag,
            "client": client,
            "components": {
                "shaft-mcp": {"path": str(mcp_jar), "client": client},
                "shaft-cli": {"path": str(cli_jar)},
            },
        }
        (data_root / "install-receipt.json").write_text(json.dumps(receipt) + "\n", encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, json.dumps({"status": "ok"}), "")

    return calls, runner


def test_detection_maven_parent_gradle_subprojects_toml_and_no_false_positives(tmp_path):
    _boot, detect, _sync, _prov = _modules()

    parent_pom_proj = tmp_path / "mvn-parent"
    parent_pom_proj.mkdir()
    (parent_pom_proj / "pom.xml").write_text(
        "\n".join(
            [
                "<project>",
                "  <parent>",
                "    <groupId>io.github.shafthq</groupId>",
                "    <artifactId>shaft-parent</artifactId>",
                f"    <version>{NEW}</version>",
                "  </parent>",
                "</project>",
                "",
            ]
        ),
        encoding="utf-8",
    )
    info_mvn = detect.detect(parent_pom_proj)
    assert info_mvn["kind"] == "user"
    assert info_mvn["version"] == NEW

    gradle_multi = tmp_path / "gradle-multi"
    (gradle_multi / "e2e-suite").mkdir(parents=True)
    (gradle_multi / "settings.gradle.kts").write_text('include(":e2e-suite")\n', encoding="utf-8")
    (gradle_multi / "gradle.properties").write_text(f"shaftVersion={OLD}\n", encoding="utf-8")
    (gradle_multi / "e2e-suite" / "build.gradle.kts").write_text(
        'dependencies { testImplementation("io.github.shafthq:SHAFT_ENGINE:${shaftVersion}") }\n',
        encoding="utf-8",
    )
    info_gradle = detect.detect(gradle_multi)
    assert info_gradle["kind"] == "user"
    assert info_gradle["version"] == OLD

    toml_proj = tmp_path / "gradle-toml"
    (toml_proj / "gradle").mkdir(parents=True)
    (toml_proj / "gradle" / "libs.versions.toml").write_text(
        '[versions]\nshaftVer = "10.4.20261112"\n'
        '[libraries]\nshaft-engine = { name = "SHAFT_ENGINE", group = "io.github.shafthq", version.ref = "shaftVer" }\n',
        encoding="utf-8",
    )
    info_toml = detect.detect(toml_proj)
    assert info_toml["kind"] == "user"
    assert info_toml["version"] == NEW

    plain_java = tmp_path / "plain-junit"
    plain_java.mkdir()
    (plain_java / "pom.xml").write_text(
        _pom("5.11.0", artifact="junit-jupiter", group="org.junit.jupiter"),
        encoding="utf-8",
    )
    assert detect.detect(plain_java)["kind"] == "none"

    unrelated_toml = tmp_path / "unrelated-toml"
    (unrelated_toml / "gradle").mkdir(parents=True)
    (unrelated_toml / "gradle" / "libs.versions.toml").write_text(
        '[versions]\nu = "1.0.0"\n'
        '[libraries]\nhelper = { group = "io.github.shafthq", name = "unrelated-helper", version.ref = "u" }\n',
        encoding="utf-8",
    )
    assert detect.detect(unrelated_toml)["kind"] == "none"

    fp_a = detect.project_fingerprint(toml_proj, info=info_toml, environ={})
    fp_b = detect.project_fingerprint(toml_proj, info=info_toml, environ={"CHAOS_ENGINE_SHAFT_SKILLS_VERSION": OLD})
    assert fp_a["digest"] != fp_b["digest"]
    assert detect.is_auto_tools_disabled({"CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "false"}) is True


def test_trigger_b_user_scope_once_only_o1_skip_and_version_bump(tmp_path):
    boot, detect, _sync, prov = _modules()
    commit_old = "1" * 40
    commit_new = "2" * 40
    script_bytes = b"print('installed shaft')\n"
    shared_skill = _skill_bytes("shaft-developer", "common")
    trees = {
        commit_old: {
            "shaft-developer/SKILL.md": shared_skill,
            "shaft-web-actions/SKILL.md": _skill_bytes("shaft-web-actions", "old"),
            "scripts/mcp/install_shaft_agentic_tools.py": script_bytes,
        },
        commit_new: {
            "shaft-developer/SKILL.md": shared_skill,
            "shaft-web-actions/SKILL.md": _skill_bytes("shaft-web-actions", "new"),
            "scripts/mcp/install_shaft_agentic_tools.py": script_bytes,
        },
    }
    server = _DeltaFixtureServer(boot, tags_to_commits={OLD: commit_old, NEW: commit_new}, trees=trees)
    origin = server.start()
    try:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        user_data = home / ".local" / "share" / "chaos-engine"
        user_state = home / ".local" / "state" / "chaos-engine"
        proj = tmp_path / "shaft-consumer"
        proj.mkdir()
        (proj / "pom.xml").write_text(_pom(OLD), encoding="utf-8")

        env = {
            "CHAOS_ENGINE_USER_HOME": str(home),
            "CHAOS_ENGINE_USER_DIR": str(user_data),
            "CHAOS_ENGINE_STATE_DIR": str(user_state),
            "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin,
            "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "0",
            "CHAOS_ENGINE_OFFLINE": "0",
            "CHAOS_ENGINE_NO_AUTO_ADDONS": "0",
            "PATH": os.environ.get("PATH", ""),
        }
        calls, fake_runner = _healthy_fake_runner_factory(env, detect)

        res1 = prov.ensure_shaft_provisioned(
            proj,
            trigger="cli-first-run",
            scope="user",
            opener=urllib.request.urlopen,
            runner=fake_runner,
            quiet_stdout=True,
            environ=env,
        )
        assert res1["status"] == "provisioned", json.dumps(res1, sort_keys=True)
        assert not (proj / ".chaos-engine").exists()
        assert (user_data / "cache" / "shaft" / "skills" / OLD / "shaft-developer" / "SKILL.md").is_file()
        assert (home / ".claude" / "skills" / "shaft-developer" / "SKILL.md").is_file()
        assert len(calls) == 1

        req_count_after_first = len(server.requests)
        prov._SESSION_PROVISIONED.clear()
        res2 = prov.ensure_shaft_provisioned(
            proj,
            trigger="cli-first-run",
            scope="user",
            opener=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("unexpected network call")),
            runner=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("unexpected subprocess")),
            quiet_stdout=True,
            environ=env,
        )
        assert res2["status"] == "already-provisioned"
        assert res2["cached"] is True
        assert len(server.requests) == req_count_after_first
        assert len(calls) == 1

        (proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
        (detect.shaft_agentic_data_root(env) / "install-receipt.json").unlink()
        before_bump_reqs = len(server.requests)
        res3 = prov.ensure_shaft_provisioned(
            proj,
            trigger="cli-first-run",
            scope="user",
            opener=urllib.request.urlopen,
            runner=fake_runner,
            quiet_stdout=True,
            environ=env,
        )
        assert res3["status"] == "provisioned"
        bump_reqs = [p for p, _code, _inm in server.requests[before_bump_reqs:]]
        assert any("shaft-web-actions/SKILL.md" in p for p in bump_reqs)
        assert not any("shaft-developer/SKILL.md" in p for p in bump_reqs)
        assert not any("install_shaft_agentic_tools.py" in p for p in bump_reqs)
    finally:
        server.close()


def test_shared_cache_cross_project_reuse_and_etag_304(tmp_path):
    boot, detect, sync, prov = _modules()
    commit = "3" * 40
    trees = {
        commit: {
            "shaft-developer/SKILL.md": _skill_bytes("shaft-developer", "1"),
            "scripts/mcp/install_shaft_agentic_tools.py": b"print('tools')\n",
        }
    }
    server = _DeltaFixtureServer(boot, tags_to_commits={NEW: commit}, trees=trees)
    origin = server.start()
    try:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        env = {
            "CHAOS_ENGINE_USER_HOME": str(home),
            "CHAOS_ENGINE_USER_DIR": str(home / ".local" / "share" / "chaos-engine"),
            "CHAOS_ENGINE_STATE_DIR": str(home / ".local" / "state" / "chaos-engine"),
            "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin,
            "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "0",
            "CHAOS_ENGINE_OFFLINE": "0",
            "CHAOS_ENGINE_NO_AUTO_ADDONS": "0",
            "PATH": os.environ.get("PATH", ""),
        }
        proj_a = tmp_path / "proj-a"
        proj_b = tmp_path / "proj-b"
        proj_a.mkdir()
        proj_b.mkdir()
        (proj_a / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
        (proj_b / "pom.xml").write_text(_pom(NEW), encoding="utf-8")

        calls, fake_runner = _healthy_fake_runner_factory(env, detect)
        res_a = prov.ensure_shaft_provisioned(
            proj_a, trigger="installer", scope="user", opener=urllib.request.urlopen, runner=fake_runner, quiet_stdout=True, environ=env
        )
        assert res_a["status"] == "provisioned", json.dumps(res_a, sort_keys=True)
        assert res_a["skills"]["downloads"] >= 1

        res_b = prov.ensure_shaft_provisioned(
            proj_b, trigger="cli-first-run", scope="user", opener=urllib.request.urlopen, runner=fake_runner, quiet_stdout=True, environ=env
        )
        assert res_b["status"] == "provisioned"
        assert res_b["skills"]["downloads"] == 0
        assert len(calls) == 1

        # Conditional HTTP ETag revalidation: already cached ref returns 304 Not Modified; fresh /tags fetches 200 then 304!
        raw1, fetched1 = sync._read_conditional(urllib.request.urlopen, f"{origin}/repos/{sync.REPOSITORY}/tags", environ=env)
        assert fetched1 is True
        raw2, fetched2 = sync._read_conditional(urllib.request.urlopen, f"{origin}/repos/{sync.REPOSITORY}/tags", environ=env)
        assert fetched2 is False
        assert raw1 == raw2
        assert any(status == 304 for _p, status, _inm in server.requests)
    finally:
        server.close()


def test_offline_degradation_and_recovery(tmp_path):
    boot, detect, _sync, prov = _modules()
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    env = {
        "CHAOS_ENGINE_USER_HOME": str(home),
        "CHAOS_ENGINE_USER_DIR": str(home / ".local" / "share" / "chaos-engine"),
        "CHAOS_ENGINE_STATE_DIR": str(home / ".local" / "state" / "chaos-engine"),
        "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
        "CHAOS_ENGINE_SKIP_TOOLS": "0",
        "CHAOS_ENGINE_OFFLINE": "0",
        "CHAOS_ENGINE_NO_AUTO_ADDONS": "0",
        "PATH": os.environ.get("PATH", ""),
    }
    proj = tmp_path / "offline-proj"
    proj.mkdir()
    (proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")

    def offline_opener(*_args, **_kwargs):
        raise urllib.error.URLError("offline simulation")

    with mock.patch.object(prov.urllib.request, "urlopen", side_effect=offline_opener):
        res = prov.maybe_auto_provision_for_command(proj, trigger="cli-first-run", environ=env)
    assert res["status"] == "deferred-offline"

    prov._SESSION_PROVISIONED.clear()
    res_cd = prov.check_provisioned_o1(proj, scope="user", environ=env)
    assert res_cd is not None and res_cd["status"] == "deferred-offline"

    commit = "4" * 40
    trees = {
        commit: {
            "shaft-developer/SKILL.md": _skill_bytes("shaft-developer", "online"),
            "scripts/mcp/install_shaft_agentic_tools.py": b"print('online')\n",
        }
    }
    server = _DeltaFixtureServer(boot, tags_to_commits={NEW: commit}, trees=trees)
    origin = server.start()
    try:
        online_env = {**env, "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin}
        calls, fake_runner = _healthy_fake_runner_factory(online_env, detect)
        res_ok = prov.ensure_shaft_provisioned(
            proj, trigger="installer", scope="user", opener=urllib.request.urlopen, runner=fake_runner, quiet_stdout=True, environ=online_env
        )
        assert res_ok["status"] == "provisioned", json.dumps(res_ok, sort_keys=True)
        assert len(calls) == 1
    finally:
        server.close()


def test_concurrency_lock_double_checked_once(tmp_path):
    boot, detect, _sync, prov = _modules()
    commit = "5" * 40
    trees = {
        commit: {
            "shaft-developer/SKILL.md": _skill_bytes("shaft-developer", "conc"),
            "scripts/mcp/install_shaft_agentic_tools.py": b"print('conc')\n",
        }
    }
    server = _DeltaFixtureServer(boot, tags_to_commits={NEW: commit}, trees=trees)
    origin = server.start()
    try:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        env = {
            "CHAOS_ENGINE_USER_HOME": str(home),
            "CHAOS_ENGINE_USER_DIR": str(home / ".local" / "share" / "chaos-engine"),
            "CHAOS_ENGINE_STATE_DIR": str(home / ".local" / "state" / "chaos-engine"),
            "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin,
            "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "0",
            "CHAOS_ENGINE_OFFLINE": "0",
            "CHAOS_ENGINE_NO_AUTO_ADDONS": "0",
            "PATH": os.environ.get("PATH", ""),
        }
        proj = tmp_path / "conc-proj"
        proj.mkdir()
        (proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
        calls, base_runner = _healthy_fake_runner_factory(env, detect)
        runner_entered = threading.Event()
        release_runner = threading.Event()

        def coordinated_runner(argv, **kwargs):
            runner_entered.set()
            release_runner.wait(timeout=5)
            return base_runner(argv, **kwargs)

        results: list[dict[str, object]] = []
        errors: list[BaseException] = []

        def worker(block_in_runner: bool):
            try:
                results.append(
                    prov.ensure_shaft_provisioned(
                        proj,
                        trigger="cli-first-run",
                        scope="user",
                        opener=urllib.request.urlopen,
                        runner=coordinated_runner if block_in_runner else base_runner,
                        quiet_stdout=True,
                        environ=env,
                    )
                )
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        t1 = threading.Thread(target=worker, args=(True,))
        t1.start()
        assert runner_entered.wait(timeout=5)
        t2 = threading.Thread(target=worker, args=(False,))
        t2.start()
        release_runner.set()
        t1.join(timeout=15)
        t2.join(timeout=15)
        assert not errors
        statuses = {r["status"] for r in results}
        assert statuses <= {"provisioned", "already-provisioned"}
        assert len(calls) == 1
    finally:
        server.close()


def test_6239_protected_checkouts_and_uninstall_and_mcp_merge(tmp_path):
    _boot, detect, sync, prov = _modules()

    protected = tmp_path / "protected-shaft"
    protected.mkdir()
    (protected / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
    user_state = tmp_path / "state"
    env = {
        "CHAOS_ENGINE_USER_DIR": str(tmp_path / "udata"),
        "CHAOS_ENGINE_STATE_DIR": str(user_state),
        "CHAOS_ENGINE_PROTECTED_CHECKOUTS": str(protected),
    }
    res_ss = prov.ensure_shaft_provisioned(protected, trigger="session-start", scope="user", environ=env)
    res_cli = prov.ensure_shaft_provisioned(protected, trigger="cli-first-run", scope="user", environ=env)
    assert res_ss["status"] == "skipped-protected"
    assert res_cli["status"] == "skipped-protected"
    assert not (protected / ".chaos-engine").exists()
    assert not (protected / ".chaos-engine-state").exists()
    assert not user_state.exists()

    mcp_cfg = tmp_path / ".mcp.json"
    mcp_cfg.write_text(json.dumps({"mcpServers": {"custom-tool": {"command": "node"}}}), encoding="utf-8")
    changed = sync.merge_mcp_server_config(mcp_cfg, "mcpServers", "shaft-mcp", {"command": "java", "args": ["@args"]})
    assert changed is True
    changed_again = sync.merge_mcp_server_config(mcp_cfg, "mcpServers", "shaft-mcp", {"command": "java", "args": ["@args"]})
    assert changed_again is False
    parsed = json.loads(mcp_cfg.read_text(encoding="utf-8"))
    assert "custom-tool" in parsed["mcpServers"]
    assert "shaft-mcp" in parsed["mcpServers"]

    with pytest.raises(ValueError):
        sync._enforce_allowed_url("http://evil.example.com/payload", environ={})
    with pytest.raises(ValueError):
        sync._safe_cache_child(tmp_path, "../escape")

    with mock.patch.object(detect.os, "name", "nt"), mock.patch.object(detect, "Path", PureWindowsPath):
        win_root = detect._ce_user_data_root(
            {"CHAOS_ENGINE_USER_HOME": "C:/Users/dev", "LOCALAPPDATA": "C:/Users/dev/AppData/Local"}
        )
        assert "AppData" in str(win_root) and str(win_root).endswith("chaos-engine")
    with mock.patch.object(detect.os, "name", "posix"), mock.patch.object(detect.sys, "platform", "darwin"), mock.patch.object(detect, "Path", PurePosixPath):
        mac_root = detect._ce_user_data_root({"CHAOS_ENGINE_USER_HOME": "/Users/dev"})
        assert mac_root == PurePosixPath("/Users/dev/Library/Application Support/chaos-engine")

    spath = prov.sentinel_path(protected, scope="project", environ={})
    spath.parent.mkdir(parents=True, exist_ok=True)
    spath.write_text('{"status": "provisioned"}\n', encoding="utf-8")
    assert prov.clear_project_sentinel(protected, scope="project") is True
    assert not spath.exists()


def test_tool_py_and_lifecycle_session_start_trigger_b_e2e(tmp_path):
    boot, detect, _sync, _prov = _modules()
    commit = "6" * 40
    trees = {
        commit: {
            "shaft-developer/SKILL.md": _skill_bytes("shaft-developer", "e2e"),
            "scripts/mcp/install_shaft_agentic_tools.py": b"print('e2e')\n",
        }
    }
    server = _DeltaFixtureServer(boot, tags_to_commits={NEW: commit}, trees=trees)
    origin = server.start()
    try:
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        udata = home / ".local" / "share" / "chaos-engine"
        ustate = home / ".local" / "state" / "chaos-engine"
        payload = udata / "payload" / ("7" * 40)
        payload.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / "harness", payload)
        shutil.copy2(ROOT / "installer" / "bootstrap.py", payload / "bootstrap.py")
        (udata / "user-receipt.json").write_text(json.dumps({"commit": "7" * 40, "hosts": ["claude"]}), encoding="utf-8")
        (home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")

        proj = tmp_path / "consumer-sha"
        proj.mkdir()
        (proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")

        env = {
            "CHAOS_ENGINE_USER_HOME": str(home),
            "CHAOS_ENGINE_USER_DIR": str(udata),
            "CHAOS_ENGINE_STATE_DIR": str(ustate),
            "CHAOS_ENGINE_USER_PAYLOAD": str(payload),
            "CHAOS_ENGINE_HOOK_LAYER": "user",
            "CHAOS_ENGINE_PROJECT_DIR": str(proj),
            "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin,
            "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "0",
            "CHAOS_ENGINE_QUIET": "1",
        }
        sys.modules.pop("bootstrap", None)
        sys.modules.pop("ce_shaft_sync", None)
        lifecycle = _load("ce_lifecycle_e2e", str(payload / "hooks" / "lifecycle.py"))
        prov_in_payload = lifecycle._ce_load_module(
            "ce_engine_provision_ss", payload / "packs" / "shaft" / "provision.py", cache=True
        )
        prov_in_payload._SESSION_PROVISIONED.clear()

        calls, fake_runner = _healthy_fake_runner_factory(env, detect)
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(
            prov_in_payload, "subprocess", SimpleNamespace(run=fake_runner, DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE)
        ), mock.patch.object(prov_in_payload, "_SESSION_PROVISIONED", set()):
            orig_ensure = prov_in_payload.ensure_shaft_provisioned

            def wrapped_ensure(*args, **kwargs):
                kwargs.setdefault("runner", fake_runner)
                kwargs.setdefault("opener", urllib.request.urlopen)
                return orig_ensure(*args, **kwargs)

            with mock.patch.object(prov_in_payload, "ensure_shaft_provisioned", side_effect=wrapped_ensure) as spy:
                ctx = lifecycle.session_start_context(None, "hook", session_id="s1", project=proj, hook_event="SessionStart")
                assert "ChaosEngine:" in ctx
                assert spy.call_count == 1
                assert len(calls) == 1
                assert prov_in_payload.check_provisioned_o1(proj, scope="user", environ=env)["status"] == "already-provisioned"

                brain_cli = _load("ce_brain_cli_e2e", "harness/runtime/brain_cli.py")
                out = io.StringIO()
                with redirect_stdout(out):
                    brain_cli.maybe_provision_user_engine(
                        payload, "tools", [], lambda r, a: (proj, a), lambda p: p
                    )
                assert out.getvalue() == ""
                assert len(calls) == 1
    finally:
        server.close()


def test_trigger_a_install_py_user_and_project_scopes(tmp_path):
    boot, detect, _sync, _prov = _modules()
    commit = "8" * 40
    trees = {
        commit: {
            "shaft-developer/SKILL.md": _skill_bytes("shaft-developer", "inst"),
            "scripts/mcp/install_shaft_agentic_tools.py": b"print('inst')\n",
        }
    }
    server = _DeltaFixtureServer(boot, tags_to_commits={NEW: commit}, trees=trees)
    origin = server.start()
    try:
        # Build clean tracked source tree so local untracked files do not leak.
        tracked = tmp_path / "src-tracked"
        tracked.mkdir()
        res = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
        for rel_b in res.stdout.split(b"\x00"):
            if not rel_b:
                continue
            rel = rel_b.decode("utf-8")
            src_f = ROOT / rel
            if src_f.is_file() and not src_f.is_symlink():
                dst_f = tracked / rel
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst_f)

        install_mod = _load("ce_install_trigger_a", "installer/install.py")
        home = tmp_path / "home"
        (home / ".claude").mkdir(parents=True)
        udata = home / ".local" / "share" / "chaos-engine"
        ustate = home / ".local" / "state" / "chaos-engine"
        proj = tmp_path / "sha-inst-proj"
        proj.mkdir()
        (proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
        (proj / ".claude").mkdir()

        env = {
            "CHAOS_ENGINE_USER_HOME": str(home),
            "CHAOS_ENGINE_USER_DIR": str(udata),
            "CHAOS_ENGINE_STATE_DIR": str(ustate),
            "CHAOS_ENGINE_SHAFT_FIXTURE_ORIGIN": origin,
            "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
            "CHAOS_ENGINE_SKIP_TOOLS": "0",
            "CHAOS_ENGINE_QUIET": "1",
        }
        calls, fake_runner = _healthy_fake_runner_factory(env, detect)

        # User-scope install invokes _provision_engine_on_install without writing project overlay.
        real_run = subprocess.run

        def selective_runner(argv, **kwargs):
            if any("install_shaft_agentic_tools.py" in str(x) for x in argv):
                return fake_runner(argv, **kwargs)
            return real_run(argv, **kwargs)

        for clear_key in (
            "CHAOS_ENGINE_JSON",
            "CHAOS_ENGINE_QUIET",
            "CHAOS_ENGINE_DRY_RUN",
            "CHAOS_ENGINE_OFFLINE",
            "CHAOS_ENGINE_NO_AUTO_ADDONS",
            "CHAOS_ENGINE_ADDON_PATHS",
            "CHAOS_ENGINE_OVERWRITE_EDITS",
            "CHAOS_ENGINE_SHAFT_SKILLS_VERSION",
            "CHAOS_ENGINE_FIXTURE_ORIGIN",
        ):
            env.setdefault(clear_key, "")
        env["CHAOS_ENGINE_JSON"] = "0"
        env["CHAOS_ENGINE_OFFLINE"] = "0"
        env["CHAOS_ENGINE_NO_AUTO_ADDONS"] = "0"
        with mock.patch.dict(os.environ, env, clear=False):
            prov_mod = install_mod._load_engine_provision(tracked / "harness")
            assert prov_mod is not None
            prov_mod._SESSION_PROVISIONED.clear()
            with mock.patch.object(subprocess, "run", side_effect=selective_runner), mock.patch.object(
                urllib.request, "urlopen", side_effect=urllib.request.urlopen
            ), mock.patch.object(
                sys,
                "argv",
                [
                    "install.py",
                    "install",
                    "--project",
                    str(proj),
                    "--source",
                    str(tracked),
                    "--scope",
                    "user",
                    "--host",
                    "claude",
                    "--yes",
                ],
            ):
                rc = install_mod.main()
        assert rc == 0
        assert not (proj / ".chaos-engine").exists()
        assert (user_skills := udata / "cache" / "shaft" / "skills" / NEW / "shaft-developer" / "SKILL.md").is_file()
        assert len(calls) == 1
        assert user_skills.read_bytes().startswith(b"---")

        # Also verify `--scope both` installs both project overlay addons AND user-scope cache + both sentinels.
        both_proj = tmp_path / "sha-both-proj"
        both_proj.mkdir()
        (both_proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
        (both_proj / ".claude").mkdir()
        for clear_key in (
            "CHAOS_ENGINE_JSON",
            "CHAOS_ENGINE_QUIET",
            "CHAOS_ENGINE_DRY_RUN",
            "CHAOS_ENGINE_OFFLINE",
            "CHAOS_ENGINE_NO_AUTO_ADDONS",
            "CHAOS_ENGINE_ADDON_PATHS",
            "CHAOS_ENGINE_OVERWRITE_EDITS",
            "CHAOS_ENGINE_SHAFT_SKILLS_VERSION",
            "CHAOS_ENGINE_FIXTURE_ORIGIN",
        ):
            env.setdefault(clear_key, "")
        env["CHAOS_ENGINE_JSON"] = "0"
        env["CHAOS_ENGINE_OFFLINE"] = "0"
        env["CHAOS_ENGINE_NO_AUTO_ADDONS"] = "0"
        with mock.patch.dict(os.environ, env, clear=False):
            prov_mod._SESSION_PROVISIONED.clear()
            with mock.patch.object(subprocess, "run", side_effect=selective_runner), mock.patch.object(
                urllib.request, "urlopen", side_effect=urllib.request.urlopen
            ), mock.patch.object(
                sys,
                "argv",
                [
                    "install.py",
                    "install",
                    "--project",
                    str(both_proj),
                    "--source",
                    str(tracked),
                    "--commit",
                    "8" * 40,
                    "--scope",
                    "both",
                    "--host",
                    "claude",
                    "--skip-tools",
                    "--yes",
                ],
            ):
                rc_both = install_mod.main()
        assert rc_both == 0
        assert (both_proj / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").is_file()
        assert (both_proj / ".chaos-engine-state" / "shaft-provision.json").is_file()
        assert detect.user_workspace_sentinel_path(both_proj, environ=env).is_file()

        # Verify `.git`-backed source repo is never dirtied by addon staging.
        git_proj = tmp_path / "sha-git-src-proj"
        git_proj.mkdir()
        (git_proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
        (git_proj / ".claude").mkdir()
        if (tracked / "addons" / "shaft-engine-users").exists():
            shutil.rmtree(tracked / "addons" / "shaft-engine-users")
        (tracked / ".git").mkdir()
        for clear_key in (
            "CHAOS_ENGINE_JSON",
            "CHAOS_ENGINE_QUIET",
            "CHAOS_ENGINE_DRY_RUN",
            "CHAOS_ENGINE_OFFLINE",
            "CHAOS_ENGINE_NO_AUTO_ADDONS",
            "CHAOS_ENGINE_ADDON_PATHS",
            "CHAOS_ENGINE_OVERWRITE_EDITS",
            "CHAOS_ENGINE_SHAFT_SKILLS_VERSION",
            "CHAOS_ENGINE_FIXTURE_ORIGIN",
        ):
            env.setdefault(clear_key, "")
        env["CHAOS_ENGINE_JSON"] = "0"
        env["CHAOS_ENGINE_OFFLINE"] = "0"
        env["CHAOS_ENGINE_NO_AUTO_ADDONS"] = "0"
        with mock.patch.dict(os.environ, env, clear=False):
            prov_mod._SESSION_PROVISIONED.clear()
            with mock.patch.object(subprocess, "run", side_effect=selective_runner), mock.patch.object(
                urllib.request, "urlopen", side_effect=urllib.request.urlopen
            ), mock.patch.object(
                sys,
                "argv",
                [
                    "install.py",
                    "install",
                    "--project",
                    str(git_proj),
                    "--source",
                    str(tracked),
                    "--commit",
                    "8" * 40,
                    "--scope",
                    "project",
                    "--host",
                    "claude",
                    "--skip-tools",
                    "--yes",
                ],
            ):
                rc_git = install_mod.main()
        assert rc_git == 0
        assert not (tracked / "addons" / "shaft-engine-users").exists()
        assert (git_proj / ".chaos-engine" / "addons" / "shaft-engine-users" / "receipt.json").is_file()
        assert (git_proj / ".chaos-engine-state" / "shaft-provision.json").is_file()
    finally:
        server.close()


def test_shaft_dev_git_source_seals_core_addon_and_passes_verify_install(tmp_path):
    """Regression: git-backed source on SHAFT_ENGINE checkout must seal shaft-core-developers with zero drift."""
    install_mod = _load("ce_install_shaft_dev", "installer/install.py")
    tracked = tmp_path / "src-tracked"
    tracked.mkdir()
    res = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True)
    for rel_b in res.stdout.split(b"\x00"):
        if not rel_b:
            continue
        rel = rel_b.decode("utf-8")
        src_f = ROOT / rel
        if src_f.is_file() and not src_f.is_symlink():
            dst_f = tracked / rel
            dst_f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_f, dst_f)
    (tracked / ".git").mkdir()

    proj = tmp_path / "shaft-dev"
    proj.mkdir()
    (proj / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
    ce_pack = proj / "shaft-skills" / "ce-pack"
    (ce_pack / "references").mkdir(parents=True)
    dev_skill = proj / "shaft-skills" / "shaft-developer"
    dev_skill.mkdir(parents=True)
    (dev_skill / "SKILL.md").write_bytes(_skill_bytes("shaft-developer", "dev"))
    (ce_pack / "addon.json").write_text(
        json.dumps({"schemaVersion": 1, "kind": "addon", "name": "shaft-core-developers"}) + "\r\n",
        encoding="utf-8",
    )
    (ce_pack / "profile.json").write_text(
        json.dumps({"repository": "ShaftHQ/SHAFT_ENGINE", "name": "shaft"}) + "\r\n",
        encoding="utf-8",
    )
    (ce_pack / "entrypoint.md").write_text("# Entry\r\n", encoding="utf-8")
    (ce_pack / "references" / "graphify.md").write_text("# Graphify\r\n", encoding="utf-8")
    (ce_pack / "references" / "self-improve-master-plan.md").write_text("**Owner:** Mohab Mohie\r\n", encoding="utf-8")
    (proj / ".claude").mkdir()

    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    env = {
        "CHAOS_ENGINE_USER_HOME": str(home),
        "CHAOS_ENGINE_USER_DIR": str(home / ".local" / "share" / "chaos-engine"),
        "CHAOS_ENGINE_STATE_DIR": str(home / ".local" / "state" / "chaos-engine"),
        "CHAOS_ENGINE_SKIP_TOOLS": "1",
        "CHAOS_ENGINE_OFFLINE": "1",
        "CHAOS_ENGINE_QUIET": "1",
    }
    with mock.patch.dict(os.environ, env, clear=False):
        for _pass in range(2):
            with mock.patch.object(
                sys,
                "argv",
                [
                    "install.py",
                    "install",
                    "--project",
                    str(proj),
                    "--source",
                    str(tracked),
                    "--commit",
                    "8" * 40,
                    "--scope",
                    "project",
                    "--host",
                    "claude",
                    "--skip-tools",
                    "--yes",
                ],
            ):
                assert install_mod.main() == 0
        install_mod.verify_install(proj / ".chaos-engine")
        assert install_mod.verify_payload_report(proj)["drifted"] == []
        manifest = json.loads((proj / ".chaos-engine" / "manifest.json").read_text(encoding="utf-8"))
        assert "addons/shaft-core-developers/addon.json" in manifest["files"]
        assert "addons/shaft-core-developers/ce-pack/entrypoint.md" in manifest["files"]
        doc_out = io.StringIO()
        with redirect_stdout(doc_out), mock.patch.object(sys, "argv", ["install.py", "doctor", "--project", str(proj), "--json"]):
            install_mod.main()
        assert "ownership drift" not in doc_out.getvalue()
        assert "CHAOS_ENGINE_JSON" not in os.environ or os.environ["CHAOS_ENGINE_JSON"] == ""


def test_shaft_gradle_three_arg_psmodulepath_scrub_and_prompt_line(tmp_path: Path, monkeypatch) -> None:
    """Detect 3-arg Gradle SHAFT dep, scrub PSModulePath on Windows runner, and emit clean session line."""
    detect_mod = _load("ce_shaft_detect_test_ex", ROOT / "harness" / "packs" / "shaft" / "detect.py")
    sync_mod = _load("ce_shaft_sync_test_ex", ROOT / "harness" / "packs" / "shaft" / "sync.py")
    prov_mod = _load("ce_shaft_prov_test_ex", ROOT / "harness" / "packs" / "shaft" / "provision.py")

    proj = tmp_path / "gradle-three-arg"
    proj.mkdir()
    (proj / "build.gradle.kts").write_text(
        'val shaftVersion = "9.1.20260101"\n'
        'dependencies {\n'
        '    implementation("io.github.shafthq", "SHAFT_ENGINE", "$shaftVersion")\n'
        '}\n',
        encoding="utf-8",
    )
    info = detect_mod.detect(proj)
    assert info["kind"] == "user"
    assert info["version"] == "9.1.20260101"

    assert prov_mod.format_shaft_session_line({"status": "absent"}) == ""
    line = prov_mod.format_shaft_session_line({"status": "provisioned", "tag": "9.1.20260101"})
    assert "9.1.20260101" in line and "shaft-developer" in line

    (proj / "scripts" / "mcp").mkdir(parents=True)
    (proj / "scripts" / "mcp" / "install_shaft_agentic_tools.py").write_text("# stub\n", encoding="utf-8")
    seen_envs = []

    def fake_runner(argv, **kwargs):
        seen_envs.append(dict(kwargs.get("env") or {}))
        return mock.MagicMock(returncode=0, stdout="", stderr="")

    # SHAFT PR #8449 parity: CHAOS_ENGINE_HOST=all + --quiet + rc=4 -> deferred-offline
    all_hosts = sync_mod._detect_host_clients(proj, {"CHAOS_ENGINE_HOST": "all"})
    assert "antigravity" in all_hosts and "claude" in all_hosts

    monkeypatch.setattr(sync_mod, "_is_windows", lambda: True)
    monkeypatch.setattr(sync_mod, "_detect_host_clients", lambda *_a, **_kw: ["claude"])
    monkeypatch.setattr(detect_mod, "doctor_readiness", lambda *_a, **_kw: {})
    res = sync_mod.provision_agentic_tools(
        proj,
        opener=lambda _u, **_kw: b"",
        runner=fake_runner,
        environ={"PSModulePath": r"C:\Program Files\PowerShell\7\Modules", "PATH": "C:\\bin"},
    )
    assert res["status"] == "installed"
    assert seen_envs and all(k.casefold() != "psmodulepath" for k in seen_envs[0])

    quiet_calls = []

    def offline_rc4_runner(argv, **kwargs):
        quiet_calls.append(list(argv))
        return mock.MagicMock(returncode=4, stdout="", stderr="offline")

    sentinel_tmp = tmp_path / "rc4-proj"
    sentinel_tmp.mkdir()
    (sentinel_tmp / "pom.xml").write_text(_pom(NEW), encoding="utf-8")
    monkeypatch.setenv("CHAOS_ENGINE_SHAFT_AUTO_TOOLS", "1")
    with mock.patch.object(sync_mod, "prepare_user_scope", return_value={"status": "installed", "tag": NEW, "commit": "8" * 40, "receipt": {"commit": "8" * 40}}):
        monkeypatch.setattr(sync_mod, "_is_windows", lambda: False)
        (sentinel_tmp / "scripts" / "mcp").mkdir(parents=True)
        (sentinel_tmp / "scripts" / "mcp" / "install_shaft_agentic_tools.py").write_text("# stub\n", encoding="utf-8")
        def_res = prov_mod.ensure_shaft_provisioned(
            sentinel_tmp,
            scope="user",
            quiet_stdout=True,
            runner=offline_rc4_runner,
            force=True,
            environ={
                "CHAOS_ENGINE_USER_DIR": str(tmp_path / "u8449"),
                "CHAOS_ENGINE_STATE_DIR": str(tmp_path / "s8449"),
                "CHAOS_ENGINE_SHAFT_AUTO_TOOLS": "1",
                "CHAOS_ENGINE_HOST": "claude",
            },
        )
        assert def_res["status"] == "deferred-offline"
        assert quiet_calls and "--quiet" in quiet_calls[0]
