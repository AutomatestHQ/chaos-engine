#!/usr/bin/env python3
"""Universal Release Contract (D21-A / D24-A / D25-A, #1547).

Standardizes the 5-stage sealed release lifecycle across Chaos apps:
  preflight -> build-sealed -> verify -> publish-drive -> upgrade-local

Zero credentials are ever accepted on CLI argv or printed to stdout/stderr
(CWE-214 / CWE-798).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

EPOCH = date(2026, 1, 1)
CALVER_RE = re.compile(r"^([1-9][0-9]*)\.([0-9]{4})([0-9]{2})([0-9]{2})\.([0-9]{1,3})$")
CREDENTIAL_LEAK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?<![A-Za-z0-9])(?:ghp_|github_pat_|chp_|chci_)[A-Za-z0-9_]{8,}"
)
CERT_SHA256_RE = re.compile(r"certificate\s+SHA-256\s+digest:\s*([0-9a-fA-F:]{64,95})", re.IGNORECASE)
V2_SCHEME_TRUE_RE = re.compile(r"verified\s+using\s+v2\s+scheme[^:\n]*:\s*true\b", re.IGNORECASE)
RCLONE_ZERO_DIFF_RE = re.compile(r"\b0\s+differences\s+found\b", re.IGNORECASE)
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
RELEASE_STAGES = ("preflight", "build-sealed", "verify", "publish-drive", "upgrade-local")
MIN_SDK_SIGNING = 24
Runner = Callable[..., subprocess.CompletedProcess[str]]


def _default_runner(cmd: list[str], *, cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def compute_calver_version_code(calver: str) -> int:
    """Bijective CalVer ``<major>.<YYYYMMDD>.<idx>`` -> Android versionCode."""
    match = CALVER_RE.fullmatch(str(calver or "").strip())
    if not match:
        raise ValueError(f"invalid CalVer: {calver!r}")
    major, y, m, d, idx = (int(match.group(i)) for i in range(1, 6))
    days = (date(y, m, d) - EPOCH).days
    if days < 0 or idx < 0 or idx > 999:
        raise ValueError(f"CalVer out of bounds: {calver!r}")
    return major * 100_000_000 + days * 1_000 + idx


def derive_calver(repo: Path, *, major: int = 1, runner: Runner = _default_runner) -> dict[str, object]:
    """Derive CalVer + monotonic versionCode from git HEAD UTC date and same-day first-parent count."""
    head_proc = runner(["git", "-C", str(repo), "rev-parse", "HEAD"])
    if head_proc.returncode != 0 or not head_proc.stdout.strip():
        raise RuntimeError("unable to resolve git HEAD")
    commit_sha = head_proc.stdout.strip()
    ts_proc = runner(["git", "-C", str(repo), "show", "-s", "--format=%ct", "HEAD"])
    raw_ts = ts_proc.stdout.strip()
    if ts_proc.returncode == 0 and raw_ts.isdigit():
        day_stamp = datetime.fromtimestamp(int(raw_ts), timezone.utc).strftime("%Y%m%d")
    else:
        day_stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    day_iso = f"{day_stamp[:4]}-{day_stamp[4:6]}-{day_stamp[6:8]}"
    count_proc = runner(
        ["git", "-C", str(repo), "rev-list", "--first-parent", "--count", f"--since={day_iso} 00:00:00 +0000", "HEAD"]
    )
    raw_count = int(count_proc.stdout.strip()) if count_proc.returncode == 0 and count_proc.stdout.strip().isdigit() else 1
    build_index = max(0, raw_count - 1)
    calver = f"{major}.{day_stamp}.{build_index}"
    return {
        "calver": calver,
        "versionCode": compute_calver_version_code(calver),
        "commit": commit_sha,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_fingerprint(raw: str) -> str:
    return re.sub(r"[^0-9a-f]", "", str(raw or "").casefold())


def _resolve_java_bin(
    java_home: Path | None, binary: str, which: Callable[[str], str | None] = shutil.which
) -> Path | None:
    if java_home is not None:
        cand = java_home / "bin" / binary
        if cand.is_file():
            return cand
        exe = java_home / "bin" / f"{binary}.exe"
        if exe.is_file():
            return exe
        return None
    found = which(binary)
    return Path(found) if found else None


def run_preflight(
    repo: Path,
    *,
    major: int = 1,
    java_home: Path | None = None,
    signing_store_path: Path | None = None,
    require_android_tools: bool = True,
    runner: Runner = _default_runner,
    which: Callable[[str], str | None] = shutil.which,
) -> dict[str, object]:
    """Stage 1: validate full JDK (with javac), Android build-tools, signing store readability, non-shallow git, CalVer."""
    root = Path(repo).resolve()
    errors: list[str] = []
    resolved_java = java_home or (Path(os.environ["JAVA_HOME"]) if os.environ.get("JAVA_HOME") else None)

    javac = _resolve_java_bin(resolved_java, "javac", which=which)
    java_bin = _resolve_java_bin(resolved_java, "java", which=which)
    if javac is None:
        errors.append(
            f"full JDK with javac is required (JRE-only JAVA_HOME rejected: {resolved_java or 'PATH'})"
        )
    if java_bin is None:
        errors.append("java executable not found")

    if require_android_tools:
        for tool in ("aapt2", "zipalign", "apksigner"):
            if not which(tool):
                errors.append(f"missing required Android build tool: {tool}")

    if signing_store_path is not None:
        store = Path(signing_store_path)
        if store.is_symlink() or not store.is_file() or not os.access(store, os.R_OK):
            errors.append("signing store path is missing, symlinked, or unreadable")
        elif store.stat().st_size == 0:
            errors.append("signing store file is empty")

    shallow_proc = runner(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"])
    if shallow_proc.returncode != 0:
        errors.append("target directory is not a valid git repository")
    elif shallow_proc.stdout.strip().lower() == "true":
        errors.append("shallow git clone detected; full history required for CalVer derivation")

    calver_info: dict[str, object] = {}
    if not any("git repository" in e for e in errors):
        try:
            calver_info = derive_calver(root, major=major, runner=runner)
        except (RuntimeError, ValueError) as exc:
            errors.append(str(exc))

    return {
        "ok": not errors,
        "stage": "preflight",
        "repo": root.name,
        "javac": str(javac) if javac else "",
        "calver": calver_info.get("calver", ""),
        "versionCode": calver_info.get("versionCode", 0),
        "commit": calver_info.get("commit", ""),
        "errors": errors,
    }


def _collect_release_artifacts(release_dir: Path) -> tuple[list[Path], list[Path]]:
    apks = sorted(p for p in release_dir.glob("*.apk") if p.is_file() and not p.is_symlink())
    zips = sorted(p for p in release_dir.glob("*.zip") if p.is_file() and not p.is_symlink())
    return apks, zips


def _write_release_manifests(
    release_dir: Path,
    *,
    app_name: str,
    calver: str,
    version_code: int,
    commit: str,
    cert_sha256: str,
) -> tuple[Path, Path]:
    apks, zips = _collect_release_artifacts(release_dir)
    entries = [*apks, *zips]
    sums_lines = [f"{_sha256_file(path)}  {path.name}" for path in entries]
    sums_path = release_dir / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(sums_lines) + ("\n" if sums_lines else ""), encoding="utf-8")
    meta = {
        "schemaVersion": 1,
        "app": app_name,
        "calver": calver,
        "versionCode": version_code,
        "commit": commit,
        "minSdkSigning": MIN_SDK_SIGNING,
        "certSha256": _normalize_fingerprint(cert_sha256),
        "artifacts": [{"name": path.name, "sha256": _sha256_file(path), "bytes": path.stat().st_size} for path in entries],
        "generatedAtUtc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    meta_path = release_dir / "RELEASE_META.json"
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return sums_path, meta_path


def run_build_sealed(
    repo: Path,
    *,
    release_dir: Path,
    app_name: str,
    calver: str,
    build_cmd: list[str] | None = None,
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Stage 2: execute local sealer build, check aapt2 badging & apksigner v2/v3, emit SHA256SUMS + RELEASE_META."""
    root = Path(repo).resolve()
    out_dir = Path(release_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    version_code = compute_calver_version_code(calver)

    if build_cmd:
        proc = runner(build_cmd, cwd=root, timeout=600)
        if proc.returncode != 0:
            errors.append(f"sealed build command failed (rc={proc.returncode})")

    idsigs = sorted(out_dir.rglob("*.idsig"))
    if idsigs:
        errors.append(f"forbidden .idsig artifacts present: {', '.join(p.name for p in idsigs)}")

    apks, zips = _collect_release_artifacts(out_dir)
    if not apks and not zips:
        errors.append("no .apk or .zip artifacts produced in release_dir")

    cert_digest = ""
    for apk in apks:
        badging = runner(["aapt2", "dump", "badging", str(apk)])
        if badging.returncode != 0:
            errors.append(f"aapt2 dump badging failed for {apk.name}")
        verify_proc = runner(
            ["apksigner", "verify", "--verbose", "--print-certs", "--min-sdk-version", str(MIN_SDK_SIGNING), str(apk)]
        )
        if verify_proc.returncode != 0:
            errors.append(f"apksigner verify failed for {apk.name}")
        else:
            out_text = f"{verify_proc.stdout}\n{verify_proc.stderr}"
            if not V2_SCHEME_TRUE_RE.search(out_text):
                errors.append(f"v2 signing scheme not verified true for {apk.name}")
            cert_match = CERT_SHA256_RE.search(out_text)
            if cert_match:
                cert_digest = _normalize_fingerprint(cert_match.group(1))

    commit_proc = runner(["git", "-C", str(root), "rev-parse", "HEAD"])
    commit_sha = commit_proc.stdout.strip() if commit_proc.returncode == 0 else ""

    sums_str, meta_str = "", ""
    if not errors:
        sums_path, meta_path = _write_release_manifests(
            out_dir,
            app_name=app_name,
            calver=calver,
            version_code=version_code,
            commit=commit_sha,
            cert_sha256=cert_digest,
        )
        sums_str, meta_str = str(sums_path), str(meta_path)
    return {
        "ok": not errors,
        "stage": "build-sealed",
        "repo": root.name,
        "releaseDir": str(out_dir),
        "apks": [p.name for p in apks],
        "companions": [p.name for p in zips],
        "sha256Sums": sums_str,
        "releaseMeta": meta_str,
        "certSha256": cert_digest,
        "errors": errors,
    }


def run_verify(
    release_dir: Path,
    *,
    expected_cert_sha256: str = "",
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Stage 3: verify checksums, zero *.idsig, CWE-798 hygiene, and permanent RSA-4096 cert pin."""
    out_dir = Path(release_dir).resolve()
    errors: list[str] = []

    idsigs = sorted(out_dir.rglob("*.idsig"))
    if idsigs:
        errors.append(f"forbidden .idsig artifacts present: {', '.join(p.name for p in idsigs)}")

    sums_path = out_dir / "SHA256SUMS.txt"
    meta_path = out_dir / "RELEASE_META.json"
    listed_names: set[str] = set()
    if not sums_path.is_file() or sums_path.is_symlink():
        errors.append("missing SHA256SUMS.txt")
    else:
        raw_sums = sums_path.read_text(encoding="utf-8", errors="replace")
        if CREDENTIAL_LEAK_RE.search(raw_sums):
            errors.append("CWE-798 credential pattern found in SHA256SUMS.txt")
        lines = [line.strip() for line in raw_sums.splitlines() if line.strip()]
        if not lines:
            errors.append("SHA256SUMS.txt is empty")
        for line in lines:
            parts = line.split(None, 1)
            if len(parts) != 2:
                errors.append(f"malformed SHA256SUMS.txt line: {line}")
                continue
            expected_hex, rel_name = parts[0].lower(), parts[1].strip().lstrip("*")
            if not SHA256_HEX_RE.fullmatch(expected_hex):
                errors.append(f"invalid SHA-256 hex digest for {rel_name}")
                continue
            if not rel_name or rel_name != Path(rel_name).name or "/" in rel_name or "\\" in rel_name:
                errors.append(f"unsafe artifact path in SHA256SUMS.txt: {rel_name}")
                continue
            artifact = out_dir / rel_name
            if artifact.is_symlink() or not artifact.is_file() or artifact.resolve().parent != out_dir:
                errors.append(f"listed artifact missing or unsafe: {rel_name}")
                continue
            listed_names.add(rel_name)
            actual_hex = _sha256_file(artifact)
            if actual_hex != expected_hex:
                errors.append(f"checksum mismatch for {rel_name}")

    apks, zips = _collect_release_artifacts(out_dir)
    for art in [*apks, *zips]:
        if art.name not in listed_names:
            errors.append(f"unlisted artifact not covered by SHA256SUMS.txt: {art.name}")

    if not meta_path.is_file() or meta_path.is_symlink():
        errors.append("missing RELEASE_META.json")
    else:
        raw_meta = meta_path.read_text(encoding="utf-8", errors="replace")
        if CREDENTIAL_LEAK_RE.search(raw_meta):
            errors.append("CWE-798 credential pattern found in RELEASE_META.json")
        try:
            meta_obj = json.loads(raw_meta)
            if not isinstance(meta_obj, dict) or not meta_obj.get("calver"):
                errors.append("RELEASE_META.json missing calver")
        except json.JSONDecodeError:
            errors.append("RELEASE_META.json is invalid JSON")

    expected_pin = _normalize_fingerprint(expected_cert_sha256)
    verified_certs: dict[str, str] = {}
    if expected_pin and not apks:
        errors.append("expected_cert_sha256 pin provided but no .apk artifacts found")
    for apk in apks:
        proc = runner(
            ["apksigner", "verify", "--verbose", "--print-certs", "--min-sdk-version", str(MIN_SDK_SIGNING), str(apk)]
        )
        if proc.returncode != 0:
            errors.append(f"apksigner verify failed for {apk.name}")
            continue
        combined = f"{proc.stdout}\n{proc.stderr}"
        if not V2_SCHEME_TRUE_RE.search(combined):
            errors.append(f"v2 signing scheme not verified true for {apk.name}")
        match = CERT_SHA256_RE.search(combined)
        cert_fp = _normalize_fingerprint(match.group(1)) if match else ""
        verified_certs[apk.name] = cert_fp
        if expected_pin and cert_fp != expected_pin:
            errors.append(f"certificate pin mismatch for {apk.name}")

    return {
        "ok": not errors,
        "stage": "verify",
        "releaseDir": str(out_dir),
        "verifiedCerts": verified_certs,
        "errors": errors,
    }


def run_publish_drive(
    release_dir: Path,
    *,
    remote_root: str,
    previous_calver: str = "",
    prior_files: list[str] | None = None,
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Stage 4 (D25-A): upload fresh release -> rclone check --one-way (0 diffs) -> archive prior files."""
    out_dir = Path(release_dir).resolve()
    remote = remote_root.rstrip("/")
    errors: list[str] = []
    archived: list[str] = []

    if not out_dir.is_dir():
        return {"ok": False, "stage": "publish-drive", "errors": ["release_dir does not exist"], "archived": []}
    backend, sep, remote_tail = remote.partition(":")
    if (
        not remote
        or not sep
        or not backend
        or remote.startswith("-")
        or any(ch.isspace() for ch in remote)
        or ".." in re.split(r"[/\\]", remote_tail)
    ):
        return {"ok": False, "stage": "publish-drive", "errors": [f"invalid rclone remote_root: {remote_root!r}"], "archived": []}
    if previous_calver:
        clean_prev = previous_calver.removeprefix("v")
        if not CALVER_RE.fullmatch(clean_prev):
            return {"ok": False, "stage": "publish-drive", "errors": [f"invalid previous_calver: {previous_calver!r}"], "archived": []}
    else:
        clean_prev = ""
    validated_prior: list[str] = []
    for raw_name in prior_files or []:
        name = str(raw_name or "")
        if not name or name in {".", ".."} or name != Path(name).name or "/" in name or "\\" in name or name.startswith("-"):
            return {"ok": False, "stage": "publish-drive", "errors": [f"unsafe prior_file name: {raw_name!r}"], "archived": []}
        validated_prior.append(name)

    copy_proc = runner(["rclone", "copy", str(out_dir), remote], timeout=300)
    if copy_proc.returncode != 0:
        errors.append(f"rclone copy failed (rc={copy_proc.returncode})")
        return {"ok": False, "stage": "publish-drive", "remote": remote, "archived": archived, "errors": errors}

    check_proc = runner(["rclone", "check", "--one-way", str(out_dir), remote], timeout=180)
    check_text = f"{check_proc.stdout}\n{check_proc.stderr}"
    if check_proc.returncode != 0 or not RCLONE_ZERO_DIFF_RE.search(check_text):
        errors.append("rclone check --one-way did not confirm 0 differences found; aborting archive")
        return {"ok": False, "stage": "publish-drive", "remote": remote, "archived": archived, "errors": errors}

    if clean_prev and validated_prior:
        archive_dest = f"{remote}/archived-superseded/v{clean_prev}"
        for clean_name in validated_prior:
            move_proc = runner(["rclone", "moveto", f"{remote}/{clean_name}", f"{archive_dest}/{clean_name}"], timeout=120)
            if move_proc.returncode != 0:
                errors.append(f"failed to archive {clean_name} to {archive_dest}")
            else:
                archived.append(f"{archive_dest}/{clean_name}")

    return {
        "ok": not errors,
        "stage": "publish-drive",
        "remote": remote,
        "archived": archived,
        "errors": errors,
    }


def run_upgrade_local(
    *,
    service_name: str = "",
    health_url: str = "",
    user_name: str = "",
    upgrade_cmd: list[str] | None = None,
    runner: Runner = _default_runner,
    http_get: Callable[[str], int] | None = None,
) -> dict[str, object]:
    """Stage 5: run local upgrade command, ensure systemd enable + Linger=yes, verify /health."""
    errors: list[str] = []
    if upgrade_cmd:
        proc = runner(upgrade_cmd, timeout=300)
        if proc.returncode != 0:
            errors.append(f"local upgrade command failed (rc={proc.returncode})")

    if service_name:
        en_proc = runner(["systemctl", "--user", "enable", "--now", service_name], timeout=60)
        if en_proc.returncode != 0:
            errors.append(f"systemctl --user enable --now {service_name} failed")
        target_user = user_name or os.environ.get("USER", "")
        if target_user:
            linger_proc = runner(["loginctl", "show-user", target_user, "-p", "Linger", "--value"], timeout=30)
            if linger_proc.returncode != 0 or linger_proc.stdout.strip().lower() != "yes":
                errors.append(f"systemd Linger=yes required for user {target_user}")

    health_status = 0
    if health_url:
        parsed_url = urllib.parse.urlparse(health_url)
        loopback_ok = parsed_url.scheme in {"http", "https"} and (parsed_url.hostname or "").casefold() in LOOPBACK_HOSTS
        if not loopback_ok:
            errors.append(f"health_url must target loopback http/https host: {health_url}")
        elif http_get is not None:
            health_status = http_get(health_url)
        else:
            class _NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
            try:
                with opener.open(health_url, timeout=15) as resp:  # nosec B310 - validated loopback, no redirects/proxies
                    health_status = int(resp.status)
            except (urllib.error.URLError, OSError, ValueError):
                health_status = 0
        if loopback_ok and health_status != 200:
            errors.append(f"health check {health_url} returned {health_status}")

    return {
        "ok": not errors,
        "stage": "upgrade-local",
        "service": service_name,
        "healthStatus": health_status,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="release_contract.py", description=__doc__)
    sub = parser.add_subparsers(dest="stage", required=True)

    p_pre = sub.add_parser("preflight")
    p_pre.add_argument("--repo", type=Path, required=True)
    p_pre.add_argument("--major", type=int, default=1)
    p_pre.add_argument("--java-home", type=Path, default=None)
    p_pre.add_argument("--signing-store", type=Path, default=None)
    p_pre.add_argument("--no-android-tools", action="store_true")

    p_bld = sub.add_parser("build-sealed")
    p_bld.add_argument("--repo", type=Path, required=True)
    p_bld.add_argument("--release-dir", type=Path, required=True)
    p_bld.add_argument("--app-name", required=True)
    p_bld.add_argument("--calver", required=True)
    p_bld.add_argument("--build-cmd", nargs="*", default=None)

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--release-dir", type=Path, required=True)
    p_ver.add_argument("--expected-cert-sha256", default="")

    p_pub = sub.add_parser("publish-drive")
    p_pub.add_argument("--release-dir", type=Path, required=True)
    p_pub.add_argument("--remote-root", required=True)
    p_pub.add_argument("--previous-calver", default="")
    p_pub.add_argument("--prior-file", action="append", default=[])

    p_upg = sub.add_parser("upgrade-local")
    p_upg.add_argument("--service", default="")
    p_upg.add_argument("--health-url", default="")
    p_upg.add_argument("--user", default="")
    p_upg.add_argument("--upgrade-cmd", nargs="*", default=None)

    args = parser.parse_args(argv)
    if args.stage == "preflight":
        result = run_preflight(
            args.repo,
            major=args.major,
            java_home=args.java_home,
            signing_store_path=args.signing_store,
            require_android_tools=not args.no_android_tools,
        )
    elif args.stage == "build-sealed":
        result = run_build_sealed(
            args.repo,
            release_dir=args.release_dir,
            app_name=args.app_name,
            calver=args.calver,
            build_cmd=args.build_cmd or None,
        )
    elif args.stage == "verify":
        result = run_verify(args.release_dir, expected_cert_sha256=args.expected_cert_sha256)
    elif args.stage == "publish-drive":
        result = run_publish_drive(
            args.release_dir,
            remote_root=args.remote_root,
            previous_calver=args.previous_calver,
            prior_files=list(args.prior_file or []),
        )
    else:
        result = run_upgrade_local(
            service_name=args.service,
            health_url=args.health_url,
            user_name=args.user,
            upgrade_cmd=args.upgrade_cmd or None,
        )

    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
