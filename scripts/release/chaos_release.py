#!/usr/bin/env python3
"""Thin cross-app chaos-release orchestrator (D25-A, #1547).

Invokes each target repository's own ``scripts/release/release_contract.py`` across
the 5 standard stages (preflight -> build-sealed -> verify -> publish-drive -> upgrade-local)
with zero repo-specific build or sealing internals embedded. Emits deterministic JSON
and Markdown summaries consumable by D5-A dashboards.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Callable

STAGES = ("preflight", "build-sealed", "verify", "publish-drive", "upgrade-local")
DEFAULT_REPOS = ("chaos-control", "chaos-terminal", "chaos-vr", "chaos-hub")
Runner = Callable[..., subprocess.CompletedProcess[str]]


def _default_runner(cmd: list[str], *, cwd: Path | None = None, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def _stage_argv(
    contract_script: Path,
    stage: str,
    *,
    repo: Path,
    release_dir: Path,
    app_name: str,
    calver: str = "",
    remote_root: str = "",
    previous_calver: str = "",
    prior_files: list[str] | None = None,
    expected_cert_sha256: str = "",
    service_name: str = "",
    health_url: str = "",
) -> list[str]:
    base = [sys.executable, "-B", str(contract_script), stage]
    if stage == "preflight":
        return [*base, "--repo", str(repo)]
    if stage == "build-sealed":
        return [*base, "--repo", str(repo), "--release-dir", str(release_dir), "--app-name", app_name, "--calver", calver]
    if stage == "verify":
        args = [*base, "--release-dir", str(release_dir)]
        if expected_cert_sha256:
            args.extend(["--expected-cert-sha256", expected_cert_sha256])
        return args
    if stage == "publish-drive":
        args = [*base, "--release-dir", str(release_dir), "--remote-root", remote_root]
        if previous_calver:
            args.extend(["--previous-calver", previous_calver])
        for pf in prior_files or []:
            args.extend(["--prior-file", str(pf)])
        return args
    args = list(base)
    if service_name:
        args.extend(["--service", service_name])
    if health_url:
        args.extend(["--health-url", health_url])
    return args


def orchestrate_release(
    targets: list[dict[str, object]],
    *,
    stages: tuple[str, ...] = STAGES,
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Run requested stages across every configured repo, failing closed on first stage failure per repo."""
    invalid = [s for s in stages if s not in STAGES]
    if invalid:
        raise ValueError(f"unsupported stages: {', '.join(invalid)}")
    results: list[dict[str, object]] = []
    overall_ok = True

    for spec in targets:
        repo = Path(str(spec["repo"])).resolve()
        app_name = str(spec.get("app") or repo.name)
        release_dir = Path(str(spec.get("releaseDir") or (repo / "dist" / "sealed"))).resolve()
        contract_script = repo / "scripts" / "release" / "release_contract.py"
        calver = str(spec.get("calver") or "")
        remote_root = str(spec.get("remoteRoot") or f"gdrive:{app_name}")
        previous_calver = str(spec.get("previousCalver") or "")
        raw_prior = spec.get("priorFiles")
        prior_files = [str(p) for p in raw_prior] if isinstance(raw_prior, list) else []
        cert_pin = str(spec.get("expectedCertSha256") or "")
        service_name = str(spec.get("service") or "")
        health_url = str(spec.get("healthUrl") or "")

        repo_report: dict[str, object] = {
            "app": app_name,
            "repo": str(repo),
            "ok": True,
            "stages": [],
        }
        if contract_script.is_symlink() or not contract_script.is_file():
            repo_report["ok"] = False
            repo_report["error"] = f"missing or symlinked contract script: {contract_script}"
            overall_ok = False
            results.append(repo_report)
            continue

        stage_logs: list[dict[str, object]] = []
        for stage in stages:
            argv = _stage_argv(
                contract_script,
                stage,
                repo=repo,
                release_dir=release_dir,
                app_name=app_name,
                calver=calver,
                remote_root=remote_root,
                previous_calver=previous_calver,
                prior_files=prior_files,
                expected_cert_sha256=cert_pin,
                service_name=service_name,
                health_url=health_url,
            )
            proc = runner(argv, cwd=repo, timeout=600)
            parsed: dict[str, object] = {}
            if proc.stdout.strip():
                try:
                    loaded = json.loads(proc.stdout.strip().splitlines()[-1])
                    if isinstance(loaded, dict):
                        parsed = loaded
                except json.JSONDecodeError:
                    parsed = {}
            stage_ok = proc.returncode == 0 and parsed.get("ok") is True
            if stage == "preflight" and not calver and isinstance(parsed.get("calver"), str):
                calver = str(parsed["calver"])
            stage_logs.append(
                {
                    "stage": stage,
                    "ok": stage_ok,
                    "returncode": proc.returncode,
                    "payload": parsed,
                }
            )
            if not stage_ok:
                repo_report["ok"] = False
                overall_ok = False
                break

        repo_report["stages"] = stage_logs
        results.append(repo_report)

    return {"schemaVersion": 1, "ok": overall_ok, "repos": results}


def render_markdown_summary(report: dict[str, object]) -> str:
    """Render unified Markdown summary table consumable by D5-A."""
    lines = [
        "# Chaos Release Summary",
        "",
        "| App | Status | Stages Completed |",
        "| :--- | :--- | :--- |",
    ]
    for entry in report.get("repos", []):
        if not isinstance(entry, dict):
            continue
        app = str(entry.get("app") or "unknown")
        status = "PASS" if entry.get("ok") else "FAIL"
        stage_names = [
            f"{row.get('stage')}:{'ok' if row.get('ok') else 'fail'}"
            for row in (entry.get("stages") or [])
            if isinstance(row, dict)
        ]
        summary = ", ".join(stage_names) if stage_names else str(entry.get("error") or "none")
        lines.append(f"| `{app}` | **{status}** | {summary} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chaos_release.py", description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="JSON list of target repo specs")
    parser.add_argument("--stages", nargs="+", default=list(STAGES), choices=STAGES)
    parser.add_argument("--markdown-out", type=Path, default=None)
    args = parser.parse_args(argv)
    targets = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not isinstance(targets, list):
        raise SystemExit("manifest must be a JSON list of repo target objects")
    report = orchestrate_release(targets, stages=tuple(args.stages))
    if args.markdown_out is not None:
        args.markdown_out.write_text(render_markdown_summary(report), encoding="utf-8")
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
