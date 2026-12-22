_DEFAULT_ISSUE_REPOSITORY = "AutomatestHQ/chaos-engine"


def _failure_repository(issue_url: str) -> str:
    """Owner/name from a failure issue URL, else the harness repository."""
    match = re.search(
        r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?:/|\?|$)",
        issue_url or "",
    )
    if match is None:
        return _DEFAULT_ISSUE_REPOSITORY
    return match.group(1)


def _gh_issue_create_forms(repository: str) -> str:
    """Copyable ``gh issue create`` argv. No shell pipeline. Quotes differ by OS."""
    title = "[ChaosEngine installer] <short cause>"
    body = "<redacted failure and the fix that made doctor healthy>"
    posix = (
        "gh issue create --repo "
        + repository
        + " --title '"
        + title
        + "' --body '"
        + body
        + "'"
    )
    windows = (
        "gh issue create --repo "
        + repository
        + ' --title "'
        + title
        + '" --body "'
        + body
        + '"'
    )
    return "POSIX: `" + posix + "`. Windows: `" + windows + "`."


def _file_fixed_issue_clause(issue_url: str) -> str:
    """Tell the agent to file one issue after doctor is healthy. Do not run gh here."""
    repository = _failure_repository(issue_url)
    return (
        "After doctor --json reports required components healthy, open one GitHub issue "
        f"on {repository}. Do not ask the user before opening that issue. "
        "The title must start with `[ChaosEngine installer]`. "
        "The body must contain the redacted failure and the fix that made doctor healthy. "
        "If gh is not on PATH, install GitHub CLI (the harness provisions it) and then run "
        "`gh issue create`. "
        + _gh_issue_create_forms(repository)
        + " "
    )


def heal_handoff_prompt(
    doctor_command: str,
    issue_url: str,
    *,
    artifacts: list[str] | None = None,
    app_control_blocked: bool = False,
) -> str:
    cli = "py -3" if os.name == "nt" else "python3"
    issue_ref = heal_issue_reference(issue_url)
    read_clause = _artifact_read_clause(artifacts)
    shim = (
        "That source is the publishing repository, not a consumer chaos-engine/ forwarding shim."
    )
    if app_control_blocked:
        return (
            "Continue ChaosEngine install in this folder. Load ChaosEngine. "
            f"Read {read_clause}. Windows Smart App Control / WDAC blocked an "
            "unsigned Python child process, so stop the repair loop. Install a "
            "signed python.org CPython 3.14 from "
            "https://www.python.org/downloads/windows/, set "
            "UV_PYTHON_PREFERENCE=only-system, then rerun the same install "
            "one-liner. Do not retry the failed repair in a loop. "
            + _file_fixed_issue_clause(issue_url)
            + f"The report link is {issue_ref}. {shim}"
        )
    if doctor_command == "not available":
        restore = (
            "Restore the portable core with the documented ChaosEngine install one-liner"
        )
        if artifacts:
            restore += f", then read {read_clause}"
        elif artifacts is None:
            restore += ", then read .chaos-engine-state/heal-handoff.md"
        return (
            "Continue ChaosEngine install in this folder. Load ChaosEngine if present. "
            f"{restore}. "
            "Diagnose and fix the install failure locally (auto-provision missing JDK/mvn/"
            "JAVA_HOME/PATH when possible). "
            "After the core is present, run doctor --json until required components are healthy. "
            + _file_fixed_issue_clause(issue_url)
            + f"The report link is {issue_ref}. {shim}"
        )
    return (
        "Continue ChaosEngine install in this folder. Load ChaosEngine. "
        f"Read {read_clause}. "
        "Do not rerun the install one-liner unless the portable core is missing. "
        "If a fix-next says to rerun that one-liner while .chaos-engine/install.py is present, "
        "do not rerun it. "
        "Diagnose and fix the install failure locally (auto-provision missing JDK/mvn/"
        "JAVA_HOME/PATH only when those tools are actually missing). "
        "Continue unhealthy components with "
        f"{cli} .chaos-engine/install.py repair --project . --component <name> "
        f"and {doctor_command} until doctor --json reports required components healthy. "
        + _file_fixed_issue_clause(issue_url)
        + f"The report link is {issue_ref}. {shim}"
    )


def _is_reparse(path: Path) -> bool:
    """True for a symlink or a Windows reparse point. Does not follow links."""
    try:
        if path.is_symlink():
            return True
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attributes & 0x400)


def _regular_file_bytes(path: Path) -> bytes | None:
    """Return file bytes only when the path itself is a regular file."""
    try:
        if _is_reparse(path) or not path.is_file():
            return None
        return path.read_bytes()
    except OSError:
        return None


def _rmtree_best_effort(target: Path) -> None:
    """Remove a directory tree clearing read-only attributes (#891)."""
    if _is_reparse(target) or not target.exists():
        return
    if not target.is_dir():
        try:
            target.chmod(0o600)
        except OSError:
            pass
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return

    def _on_err(func, path_str, _exc):
        try:
            os.chmod(path_str, 0o700)
        except OSError:
            pass
        try:
            func(path_str)
        except OSError:
            pass

    for attempt in range(3):
        try:
            shutil.rmtree(target, onexc=_on_err)
            if not target.exists():
                return
        except TypeError:
            shutil.rmtree(target, onerror=_on_err)
            if not target.exists():
                return
        except OSError:
            pass
        if attempt < 2:
            time.sleep(0.05 * (attempt + 1))


def _resolve_git_common_chaos_dir(project: Path) -> Path | None:
    proj = Path(project)
    git_entry = proj / ".git"
    if _is_reparse(git_entry):
        return None
    git_dir: Path | None = None
    if git_entry.is_dir():
        git_dir = git_entry
    elif git_entry.is_file():
        try:
            text = git_entry.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return None
        first = text[0].strip() if text else ""
        if first.lower().startswith("gitdir:"):
            raw = first.split(":", 1)[1].strip()
            if raw:
                cand_dir = Path(raw) if Path(raw).is_absolute() else (proj / raw)
                if not _is_reparse(cand_dir) and cand_dir.is_dir():
                    common_file = cand_dir / "commondir"
                    if common_file.is_file() and not _is_reparse(common_file):
                        try:
                            rel = common_file.read_text(encoding="utf-8").strip()
                            if rel:
                                common_path = (cand_dir / rel).resolve()
                                if not _is_reparse(common_path) and common_path.is_dir():
                                    cand_dir = common_path
                        except OSError:
                            pass
                    git_dir = cand_dir
    if git_dir is None:
        return None
    cand = git_dir / "chaos-engine"
    return cand if cand.is_dir() and not _is_reparse(cand) else None


def clear_stale_install_failure_artifacts(
    project: Path,
    *,
    keep_backup: bool = False,
) -> None:
    """Drop prior failure handoffs, session logs, and superseded install backups after healthy install."""
    proj = Path(project)
    state = proj / ".chaos-engine-state"
    if _is_reparse(state):
        return
    try:
        if state.is_dir():
            patterns = (
                "agent-prompt*.md",
                "heal-handoff*.md",
                "official-self-heal-handoff*.md",
                "failure-report*.txt",
                "install-trace-*.json",
                "doctor-failure.json",
                "install-console.log",
                "install-rollback.json",
            )
            for pattern in patterns:
                for path in state.glob(pattern):
                    try:
                        if _is_reparse(path) or not path.is_file():
                            continue
                        path.unlink()
                    except OSError:
                        continue
            logs_dir = state / "logs"
            if logs_dir.is_dir() and not _is_reparse(logs_dir):
                for log_file in logs_dir.glob("install-*.log"):
                    try:
                        if _is_reparse(log_file) or not log_file.is_file():
                            continue
                        log_file.unlink()
                    except OSError:
                        continue
                try:
                    if not any(logs_dir.iterdir()):
                        logs_dir.rmdir()
                except OSError:
                    pass
            if not keep_backup:
                backups_dir = state / "install-backups"
                if backups_dir.is_dir() and not _is_reparse(backups_dir):
                    for child in list(backups_dir.iterdir()):
                        _rmtree_best_effort(child)
    except OSError:
        pass
    if not keep_backup:
        try:
            for core_bak in proj.glob(".chaos-engine.backup*"):
                # Preserve committed rollback generation (used by install rollback) while sweeping
                # stale rotation leftovers (.old/.next) and incomplete .chaos-engine.backup dirs.
                if (
                    core_bak.name == ".chaos-engine.backup"
                    and core_bak.is_dir()
                    and not _is_reparse(core_bak)
                    and (core_bak / "manifest.json").is_file()
                ):
                    continue
                _rmtree_best_effort(core_bak)
        except OSError:
            pass
        chaos_git = _resolve_git_common_chaos_dir(proj)
        if chaos_git is not None:
            sqlite_ok = (chaos_git / "mempalace" / "sqlite_exact.sqlite3").is_file()
            if sqlite_ok:
                for prev in chaos_git.glob("mempalace.previous-*"):
                    _rmtree_best_effort(prev)


INSTALL_ROLLBACK_RELATIVE = ".chaos-engine-state/install-rollback.json"


def installed_core_commit(project: Path) -> str | None:
    """Read the installed core commit straight from `.chaos-engine/manifest.json`."""
    raw = _regular_file_bytes(Path(project) / ".chaos-engine" / "manifest.json")
    if raw is None:
        return None
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    commit = source.get("commit") if isinstance(source, dict) else None
    return commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else None


def record_install_rollback(project: Path, requested: str, restored: str) -> None:
    """Persist a verify-failure rollback so status/doctor can name it (#6338)."""
    target = Path(project) / INSTALL_ROLLBACK_RELATIVE
    try:
        if _is_reparse(target.parent) or _is_reparse(target):
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "status": "rolled-back",
                    "requestedCommit": requested,
                    "restoredCommit": restored,
                },
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        # Best-effort evidence; the failure output still names the rollback.
        return


def install_rollback_summary(error: BaseException) -> str | None:
    """One line saying a failed install rolled the core back, and to which commit."""
    restored = getattr(error, "rolled_back_to", None)
    if not isinstance(restored, str) or COMMIT.fullmatch(restored) is None:
        return None
    requested = getattr(error, "rolled_back_from", None)
    requested_text = (
        f"requested core {requested[:12]}"
        if isinstance(requested, str) and COMMIT.fullmatch(requested)
        else "the new core"
    )
    return (
        f"Rolled back: {requested_text} was not kept; the previous core "
        f"{restored[:12]} is installed again, so status/doctor report {restored[:12]}."
    )


def _inexact_prior_rollback(error: BaseException) -> bool:
    """True when rollback cannot restore an exact prior receipt."""
    return isinstance(error, ValueError) and "no exact prior" in str(error)


def write_heal_handoff(
    project: Path,
    fields: dict[str, str],
    issue_url: str,
    *,
    session_id: str | None = None,
) -> Path:
    target = Path(project) / HEAL_HANDOFF_RELATIVE
    target.parent.mkdir(parents=True, exist_ok=True)
    session_rel = (
        f".chaos-engine-state/heal-handoff-{session_id}.md"
        if session_id
        else HEAL_HANDOFF_RELATIVE
    )
    existing = [
        rel
        for rel in present_state_artifacts(project, session_id=session_id)
        if rel not in {HEAL_HANDOFF_RELATIVE, session_rel}
    ]
    listed = [HEAL_HANDOFF_RELATIVE, *([session_rel] if session_rel != HEAL_HANDOFF_RELATIVE else []), *existing]
    cause = str(fields.get("cause") or "").strip()
    fix_next = str(fields.get("fix_next") or "").strip()
    lines = [
        "# Heal handoff",
        "",
        "The portable core is installed. Continue with one agent step.",
        "",
        f"Issue: {issue_url}",
        "",
        f"Error code: {fields.get('error_code', '')}",
        f"Failed phase: {fields.get('failed_phase', '')}",
        f"Unhealthy: {fields.get('unhealthy', '')}",
        f"Doctor details: {fields.get('doctor_details', '')}",
        f"Doctor: `{fields.get('doctor_command', '')}`",
    ]
    if cause:
        lines.extend(["", f"Cause: {cause}"])
    if fix_next:
        lines.extend(["", f"Fix-next: {fix_next}"])
    lines.extend(
        [
            "",
            "Local artifacts:",
            "",
            *[f"- `{rel}`" for rel in listed],
            "",
            "Do not rerun the install one-liner unless `.chaos-engine/install.py` is missing.",
            "",
            INSTALLER_ISSUE_AUTHORITY,
            "",
        ]
    )
    try:
        text = redact("\n".join(lines), root=project)
    except Exception:
        text = "redaction failed; artifact withheld"
    if not text.endswith("\n"):
        text += "\n"
    target.write_text(text, encoding="utf-8")
    if session_id:
        session_target = session_heal_handoff_path(project, session_id)
        session_target.parent.mkdir(parents=True, exist_ok=True)
        session_target.write_text(text, encoding="utf-8")
    return target


def source_tree_url(repository: str, commit: str, *, root_layout: bool) -> str:
    """Source link printed after layout resolution. Root layout has no ``/chaos-engine`` segment."""
    url = f"https://github.com/{repository}/tree/{commit}"
    if not root_layout:
        url = f"{url}/chaos-engine"
    return url


# install.sh copies this file alone and draws the header before the repository
# download, so the sibling VERSION file is not there yet. Keep this equal to VERSION.
_EMBEDDED_VERSION = "2.0.0"

_MAJOR_VERSION = 1
_LAUNCH_VERSION = "2.0.0"
_DERIVED_VERSION_ENV = "CHAOS_ENGINE_DERIVED_VERSION"
_COMMIT_VERSION_RE = re.compile(r"^[1-9]\d*\.\d{8}\.\d+$")
_EXTERNAL_DERIVED_VERSION: str | None = None
_DERIVED_VERSION_FROM_STARTUP = False
_DERIVED_VERSION_STATE_STACK: list[tuple[str | None, bool]] = []


def valid_commit_version(value: object) -> bool:
    """Fail-closed check for ``<major>.<YYYYMMDD>.<index>`` versions."""
    if not isinstance(value, str):
        return False
    match = _COMMIT_VERSION_RE.fullmatch(value.strip())
    if match is None:
        return False
    text = value.strip().split(".")
    try:
        dt.date(int(text[1][:4]), int(text[1][4:6]), int(text[1][6:8]))
    except ValueError:
        return False
    return True


def derived_version_override() -> str | None:
    """A propagated derived version, or None when the override is absent/invalid."""
    value = (os.environ.get(_DERIVED_VERSION_ENV) or "").strip()
    return value if valid_commit_version(value) else None


def derive_commit_version(root: Path, *, major: int = _MAJOR_VERSION, ref: str = "HEAD") -> str:
    """``<major>.<UTC YYYYMMDD>.<0-based first-parent index on that UTC day>``.

    Self-contained stdlib equivalent of scripts/ci/ce_version.py: install.sh
    downloads bootstrap.py on its own, with no sibling scripts or packages.
    """
    if major == _MAJOR_VERSION:
        pin = _version_file_text(root)
        if pin == _LAUNCH_VERSION or pin.startswith("2."):
            major = 2
    if major < 1:
        raise ValueError("major must be >= 1")
    git = shutil.which("git")
    if git is None:
        raise ValueError("git is unavailable")
    env = {**os.environ, "TZ": "UTC"}

    def git_output(*arguments: str) -> tuple[int, str]:
        completed = subprocess.run(  # nosec B603 B607 - fixed argv, no shell.
            [git, "-C", str(root), *arguments],
            capture_output=True,
            text=True,
            check=False,
            env=env,
            timeout=15,
        )
        return completed.returncode, (completed.stdout or "").strip()

    status, shallow = git_output("rev-parse", "--is-shallow-repository")
    if status == 0 and shallow == "true":
        raise ValueError("shallow checkout has no reliable first-parent history")
    status, shown = git_output("show", "-s", "--format=%ct", ref)
    if status != 0 or not shown:
        raise ValueError("git show failed for the requested ref")
    target_day = f"{dt.datetime.fromtimestamp(int(shown), dt.timezone.utc):%Y%m%d}"
    status, log = git_output("log", "--first-parent", "--format=%ct", ref)
    if status != 0:
        raise ValueError("git log failed for the requested ref")
    same_day = 0
    for line in log.splitlines():
        if not line.strip():
            continue
        day = f"{dt.datetime.fromtimestamp(int(line.strip()), dt.timezone.utc):%Y%m%d}"
        if day < target_day:
            break
        if day == target_day:
            same_day += 1
    index = same_day - 1
    if index < 0:
        raise ValueError(f"no commit on {target_day} for {ref}")
    return f"{major}.{target_day}.{index}"


def commit_version_or_none(root: Path, ref: str = "HEAD") -> str | None:
    """Derive a commit version, or None for shallow/non-git/unreadable history."""
    try:
        value = derive_commit_version(root, ref=ref)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return None
    return value if valid_commit_version(value) else None


def _version_file_text(root: Path) -> str:
    try:
        return (Path(root) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _directory_is_git_root(root: Path) -> bool:
    """True only when ``root`` itself is the work tree. A parent repo does not count."""
    git = shutil.which("git")
    if not git:
        return False
    try:
        completed = subprocess.run(  # nosec B603 B607 - fixed argv, no shell.
            [git, "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if completed.returncode != 0:
        return False
    try:
        return Path((completed.stdout or "").strip()).resolve() == Path(root).resolve()
    except OSError:
        return False


def _repo_is_shallow(root: Path) -> bool:
    """True for a shallow clone, whose first-parent history cannot index HEAD."""
    git_path = Path(root) / ".git"
    try:
        if git_path.is_dir():
            return (git_path / "shallow").is_file()
        if git_path.is_file():
            line = git_path.read_text(encoding="utf-8").strip()
            if not line.startswith("gitdir:"):
                return False
            raw = Path(line.split(":", 1)[1].strip())
            git_dir = raw if raw.is_absolute() else (Path(root) / raw).resolve()
            return (git_dir / "shallow").is_file()
    except OSError:
        return False
    return False


def _local_git_version(root: Path) -> str | None:
    """``derive(HEAD)`` when ``root`` itself is a full-history git work tree, else None."""
    if not _directory_is_git_root(root) or _repo_is_shallow(root):
        return None
    return commit_version_or_none(Path(root))


def _manifest_stamp(root: Path) -> str:
    """Install-time ``manifest.json`` ``source.version`` of an overlay, else empty (#475)."""
    try:
        document = json.loads((Path(root) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return ""
    source = document.get("source") if isinstance(document, dict) else None
    version = source.get("version") if isinstance(source, dict) else None
    if valid_commit_version(version) or (isinstance(version, str) and version.strip() == _LAUNCH_VERSION):
        return version.strip()
    return ""


def startup_commit_version() -> str | None:
    """Version of the checkout running bootstrap, before any network access.

    Only a full-history git root knows its own version (``derive(HEAD)``).
    A sibling VERSION file is a fallback label, not a startup version: it
    may be a stale committed pin (#475), and propagating it as the derived
    override would let it beat the remote derivation. ``git show``/``git log``
    are purely local, so offline installs launched from a checkout still know
    their own version. ``CHAOS_ENGINE_OFFLINE`` only blocks the network
    derivation in ``derive_remote_commit_version``.
    """
    return _local_git_version(checkout_root())


def _iso_day(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return f"{moment.astimezone(dt.timezone.utc):%Y%m%d}"


def _commit_stamp(commit: object) -> str | None:
    """Committer ISO timestamp (matches ``git show --format=%ct``), falling back to author."""
    if not isinstance(commit, dict):
        return None
    for role in ("committer", "author"):
        actor = commit.get(role)
        if isinstance(actor, dict):
            date = actor.get("date")
            if isinstance(date, str) and date:
                return date
    return None


def _count_remote_same_day(listing: list[object], sha: str, day: str) -> int | None:
    """Count same-day first-parent commits up to and including ``sha``.

    GitHub's ``/commits?sha=<sha>`` endpoint returns commits newest-first so
    ``sha`` is normally ``listing[0]``. When ``parents`` links are present, walk
    the first-parent chain (matching ``git log --first-parent``) so merge commits
    do not inflate the daily index. When minimal fixtures omit ``parents``, count
    all same-day entries from ``sha`` onward (or up to ``sha`` if oldest-first).
    """
    entries = [item for item in listing if isinstance(item, dict) and isinstance(item.get("sha"), str)]
    by_sha = {str(item["sha"]): item for item in entries}
    target = by_sha.get(sha)
    if target is None or _iso_day(_commit_stamp(target.get("commit"))) != day:
        return None
    has_parents = any(isinstance(item.get("parents"), list) and item.get("parents") for item in entries)
    if has_parents:
        count = 0
        current = sha
        seen: set[str] = set()
        while current and current not in seen:
            if current not in by_sha:
                # A full API page means the walk can end before reaching the
                # previous day. Counting only the page would under-index (#253).
                return None if len(entries) >= 100 else count
            seen.add(current)
            item = by_sha[current]
            if _iso_day(_commit_stamp(item.get("commit"))) != day:
                break
            count += 1
            parents = item.get("parents")
            if isinstance(parents, list) and parents and isinstance(parents[0], dict):
                nxt = parents[0].get("sha")
                current = nxt if isinstance(nxt, str) else ""
            else:
                break
        return count
    same_day = [item for item in entries if _iso_day(_commit_stamp(item.get("commit"))) == day]
    return len(same_day)


def _remote_version_headers() -> dict[str, str]:
    """Bearer only for GITHUB_TOKEN or GH_TOKEN. The token is never logged."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "chaosengine-harness-installer",
    }
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _next_link(header: str) -> str:
    for part in (header or "").split(","):
        if 'rel="next"' in part:
            return part.split(";", 1)[0].strip().strip("<>")
    return ""


def _load_github_json(opener, url: str) -> tuple[object, str]:
    request = urllib.request.Request(url, headers=_remote_version_headers())
    with opener(request, timeout=60) as response:
        payload = response.read()
        link = ""
        hdrs = getattr(response, "headers", None)
        if hdrs is not None:
            link = hdrs.get("Link") or hdrs.get("link") or ""
        if not link and callable(getattr(response, "getheader", None)):
            link = response.getheader("Link") or ""
    return json.loads(payload.decode("utf-8")), str(link)


def derive_remote_commit_version(
    repository: str, ref: str, *, major: int = _MAJOR_VERSION, fetcher=None
) -> str | None:
    """Commit-date version from GitHub metadata; None on any offline/invalid reply.

    Looks back 24 hours so the previous UTC day's boundary commit is in the
    window, and follows Link rel=next for at most 3 pages. A bearer token is
    attached only when GITHUB_TOKEN or GH_TOKEN is set, and it is never logged.
    """
    if major < 1:
        return None
    try:
        normalized = normalize_repository(repository)
        components = normalized.split("/")
        if (
            REPOSITORY.fullmatch(normalized) is None
            or len(components) != 2
            or any(component in {".", ".."} for component in components)
        ):
            return None
        if COMMIT.fullmatch(ref) is None and not valid_branch(ref):
            return None
        opener = urllib.request.urlopen if fetcher is None else fetcher
        base = f"https://api.github.com/repos/{normalized}"
        document, _commit_link = _load_github_json(
            opener, f"{base}/commits/{urllib.parse.quote(ref, safe='')}"
        )
        if not isinstance(document, dict):
            return None
        sha = document.get("sha")
        if not isinstance(sha, str) or COMMIT.fullmatch(sha) is None:
            return None
        stamp = _commit_stamp(document.get("commit"))
        day = _iso_day(stamp)
        if day is None or not isinstance(stamp, str):
            return None
        start = dt.datetime(int(day[:4]), int(day[4:6]), int(day[6:8]), tzinfo=dt.timezone.utc)
        start = start - dt.timedelta(hours=24)
        since = f"{start:%Y-%m-%dT%H:%M:%SZ}"
        query = (
            f"since={urllib.parse.quote(since, safe=':-')}"
            f"&until={urllib.parse.quote(stamp, safe=':-')}"
            f"&sha={sha}&per_page=100"
        )
        url = f"{base}/commits?{query}"
        listing: list[object] = []
        count: int | None = None
        for _page in range(3):
            page, link = _load_github_json(opener, url)
            if not isinstance(page, list):
                return None
            listing.extend(page)
            count = _count_remote_same_day(listing, sha, day)
            if count is not None:
                break
            url = _next_link(link)
            if not url:
                return None
        if count is None or count < 1:
            return None
        value = f"{major}.{day}.{count - 1}"
        return value if valid_commit_version(value) else None
    except Exception:  # nosec B110 - an advisory version never fails the install.
        return None


def product_version_info(source_root: Path | None = None) -> tuple[str, bool]:
    """``(version, is_fallback)``. Fallback is the static pin, surfaced separately."""
    root = Path(source_root) if source_root is not None else checkout_root()
    static = _version_file_text(root)
    if static and not valid_commit_version(static):
        return static, False
    override = derived_version_override()
    if override:
        return override, False
    local = _local_git_version(root)
    if local:
        return local, False
    stamped = _manifest_stamp(root)
    if stamped:
        return stamped, False
    return (static or _EMBEDDED_VERSION), True


def product_version(source_root: Path | None = None) -> str:
    """Version string shown by this bootstrap (#253 scheme, #475 precedence).

    1. A non-empty legacy (non commit-date) VERSION stays authoritative.
    2. The version derived for the commit being installed wins: the
       propagated override (GitHub metadata or the startup derivation), then
       ``derive(HEAD)`` when ``root`` is a full-history git root.
    3. An installed overlay's manifest stamp (derived at install time).
    4. Only then the payload VERSION, then the embedded copy, as an offline
       fallback. A stale pin never beats a derivation.
    """
    return product_version_info(source_root)[0]


def brand_lockup() -> str:
    """Plain-text wordmark. The symbol is the scanned mark, not this line."""
    version = product_version()
    return f"ChaosEngine  chaosengine-harness {version}".rstrip()


def identity_line(*, version: str, repository: str = "", ref: str = "", sha: str = "") -> str:
    """One line for ASCII, ``TERM=dumb``, and terminals under 60 columns."""
    text = f"[ChaosEngine {version}]".rstrip()
    if repository and ref:
        text += f" {repository}@{ref}"
    elif repository:
        text += f" {repository}"
    if sha:
        text += f" ({sha[:12]})"
    return text


_ANSI_CSI_OSC_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
)


def strip_ansi_and_controls(text: str) -> str:
    """Strip ANSI CSI/OSC sequences and non-printable C0/C1 control characters."""
    clean = _ANSI_CSI_OSC_RE.sub("", text)
    return "".join(ch for ch in clean if ch >= " " or ch in "\t\n")


def _truncate_ansi_cells(text: str, width: int, *, unicode: bool) -> str:
    """Truncate ``text`` to ``width`` visible cells while preserving CSI/OSC spans."""
    if width <= 0:
        return ""
    plain = strip_ansi_and_controls(text)
    if len(plain) <= width:
        return text
    suffix = "…" if unicode else "..."
    if len(suffix) > width:
        return suffix[:width]
    keep = max(0, width - len(suffix))
    out: list[str] = []
    vis_count = 0
    open_sgr = False
    pos = 0
    length = len(text)
    while pos < length:
        match = _ANSI_CSI_OSC_RE.match(text, pos)
        if match is not None:
            token = match.group(0)
            out.append(token)
            if token.startswith("\x1b[") and token.endswith("m"):
                open_sgr = token not in {"\x1b[0m", "\x1b[m"}
            pos = match.end()
            continue
        ch = text[pos]
        pos += 1
        if ch < " " and ch not in "\t\n":
            continue
        if vis_count >= keep:
            break
        out.append(ch)
        vis_count += 1
    if open_sgr:
        out.append("\x1b[0m")
    out.append(suffix)
    return "".join(out)


def _fit_visible(line: str, width: int, *, unicode: bool) -> str:
    return _truncate_ansi_cells(line, width, unicode=unicode)


def brand_lines(
    *,
    width: int = 80,
    color: bool = False,
    unicode: bool = False,
    lockup: bool = True,
    truecolor: bool = False,
    color_level: str | None = None,
    repository: str = "",
    ref: str = "",
    sha: str = "",
    header: list[str] | None = None,
    show_mark: bool = True,
) -> list[str]:
    """Unified 9x15 half-block mark beside header at width >= 64, stacked at 32..63."""
    del lockup
    version = product_version()
    if not show_mark:
        rows = list(header or [])
        return [_fit_visible(row, width, unicode=unicode) for row in rows]
    if not unicode or width < 32:
        line = identity_line(version=version, repository=repository, ref=ref, sha=sha)
        return [_fit_visible(line, width, unicode=unicode)]
    if not color:
        level = "none"
    elif color_level in {"truecolor", "256", "16"}:
        level = color_level
    else:
        level = "truecolor" if truecolor else "16"
    table = BRAND_MARK_WIDE if width >= 64 else BRAND_MARK_STACK
    mark = paint_mark_lines(table, level=level)
    mark_width = len(table[0][0])
    word = f"ChaosEngine {version}".rstrip()
    rights = [word]
    if header:
        rights.extend(header)
    clear = mark_clear_space(table)
    gutter = "  "
    if width >= 64 and len(gutter) + mark_width + clear < width:
        gap = " " * clear
        budget = width - len(gutter) - mark_width - clear
        top_pad = max(0, (len(mark) - len(rights)) // 2)
        lines = []
        for index, left in enumerate(mark):
            right_index = index - top_pad
            if 0 <= right_index < len(rights):
                lines.append(gutter + left + gap + _fit_visible(rights[right_index], budget, unicode=True))
            else:
                lines.append(gutter + left)
        for extra in rights[len(mark) - top_pad:]:
            lines.append(" " * (len(gutter) + mark_width) + gap + _fit_visible(extra, budget, unicode=True))
        return lines
    lines = [*mark, word, *(header or [])]
    return [_fit_visible(line, width, unicode=True) for line in lines]


def _component_blocks_health(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    status = value.get("status")
    if status in {"healthy", "compatible-legacy", "sync-advisory"}:
        return False
    impact = value.get("taskImpact")
    if impact == "optional" and status in {"absent", "degraded", "skipped"}:
        return False
    if status == "degraded":
        return value.get("severity") == "error" or value.get("escalates") is True
    return impact == "required"


def observed_blocking_components(components: object) -> tuple[tuple[str, str], ...]:
    """Keep only bounded, path-free status labels for a failed upgrade report."""
    if not isinstance(components, dict):
        return ()
    result: list[tuple[str, str]] = []
    for name, value in components.items():
        status = value.get("status") if isinstance(value, dict) else None
        if (
            not isinstance(name, str)
            or not isinstance(status, str)
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name) is None
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", status) is None
            or not _component_blocks_health(value)
        ):
            continue
        result.append((name, status))
        if len(result) == 32:
            break
    return tuple(sorted(result))


def observed_blocking_component_details(components: object) -> tuple[tuple[str, str], ...]:
    """Keep only fixed outcome codes for required failed upgrade components."""
    if not isinstance(components, dict):
        return ()
    result: list[tuple[str, str]] = []
    for name, value in components.items():
        detail = value.get("detail") if isinstance(value, dict) else None
        if (
            not isinstance(name, str)
            or not isinstance(detail, str)
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", name) is None
            or re.fullmatch(r"[a-z][a-z0-9-]{0,63}", detail) is None
            or not _component_blocks_health(value)
        ):
            continue
        result.append((name, detail))
        if len(result) == 32:
            break
    return tuple(sorted(result))


def _required_install_unhealthy(doctor: dict[str, object]) -> bool:
    if not isinstance(doctor, dict):
        return False
    escalating = doctor.get("escalatingChecks")
    if isinstance(escalating, list) and any(
        isinstance(item, dict) and item.get("name") for item in escalating
    ):
        return True
    components = doctor.get("components")
    if isinstance(components, dict):
        if any(_component_blocks_health(value) for value in components.values()):
            return True
        if doctor.get("status") in {"recovery-required", "broken", "failed", "invalid"}:
            for value in components.values():
                if (
                    isinstance(value, dict)
                    and value.get("taskImpact") == "required-when-indexed"
                    and value.get("status") in {"degraded", "recovery-required", "broken", "failed", "invalid"}
                ):
                    return True
    for key in ("kernel", "hosts", "dependencies"):
        item = doctor.get(key)
        if isinstance(item, dict) and item.get("status") not in {None, "healthy", "absent"}:
            return True
    return False


def wants_maven_tools(project: Path, *, skip_tools: bool, requested: bool) -> bool:
    if skip_tools:
        return False
    return requested or (Path(project) / "pom.xml").is_file()


class InstallCancelled(RuntimeError):
    """Raised before an operation when interactive confirmation is declined."""


class InstallHealthError(RuntimeError):
    """Preserve bounded doctor context for recovery output."""

    def __init__(self, phase: str, doctor: dict[str, object]):
        """Capture the failed phase and names of unhealthy components."""
        components = doctor.get("components", {})
        unhealthy = tuple(
            name
            for name, value in components.items()
            if _component_blocks_health(value)
        ) if isinstance(components, dict) else ()
        cli = "py -3" if os.name == "nt" else "python3"
        blocker_text = ""
        try:
            rows = doctor_blocker_rows(doctor)
        except Exception:
            rows = []
        if rows:
            blocker_text = "; ".join(
                f"{row['name']} ({row['reason']})" for row in rows if row.get("name")
            )
        if unhealthy or blocker_text:
            detail = ", ".join(unhealthy)
            extra = f" Blockers: {blocker_text}." if blocker_text else ""
            shown = f" (unhealthy: {detail})." if detail else ""
            super().__init__(
                f"ChaosEngine doctor did not report a healthy installation"
                f"{shown}{extra} Run: {cli} .chaos-engine/install.py doctor "
                f"--project . --json"
            )
        else:
            super().__init__(
                "ChaosEngine doctor did not report a healthy installation. "
                f"Run: {cli} .chaos-engine/install.py doctor --project . --json"
            )
        self.phase = phase
        self.unhealthy = unhealthy
        commit = doctor.get("commit")
        self.observed_commit = commit if isinstance(commit, str) and COMMIT.fullmatch(commit) else None
        self.observed_components = observed_blocking_components(components)
        self.observed_component_details = observed_blocking_component_details(components)
        self.doctor = doctor if isinstance(doctor, dict) else {}



def safe_command_trace(command: list[str] | tuple[str, ...]) -> str:
    """Format a command for installer traces without leaking secret-looking values."""
    redacted: list[str] = []
    secret = re.compile(
        r"(?i)(token|secret|password|passwd|api[_-]?key|authorization|bearer)\s*[=:]\s*\S+"
    )
    hexish = re.compile(r"^[0-9a-fA-F]{32,}$")
    for part in command:
        value = str(part)
        if secret.search(value):
            value = secret.sub(
                lambda match: match.group(0).split("=", 1)[0].split(":", 1)[0] + "=***",
                value,
            )
        elif hexish.fullmatch(value):
            value = "***"
        redacted.append(value)
    return " ".join(shlex.quote(item) for item in redacted)


_ANSI_VISIBLE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][\s\S]*?(?:\x07|\x1b\\)")
_LIVE_REPORTERS: list["InstallReporter"] = []
_LIVE_SIGNALS: dict[int, object] = {}
_LIVE_SIGNAL_CLEANUPS: list[object] = []
_LIVE_EXCEPTHOOK = None
_LIVE_HOOKS = False
_RAIL_INDENT = "      "


def register_live_signal_cleanup(callback) -> None:
    """Register an idempotent cleanup callback across bootstrap and dynamically loaded installer modules."""
    if not callable(callback):
        return
    if callback not in _LIVE_SIGNAL_CLEANUPS:
        _LIVE_SIGNAL_CLEANUPS.append(callback)
    shared = sys.__dict__.setdefault("_ce_live_signal_cleanups", [])
    if callback not in shared:
        shared.append(callback)


def _signal_user_state_dir() -> Path:
    override = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(os.path.expandvars(os.path.expanduser(base))) if base else Path.home() / "AppData" / "Local"
        return root / "chaos-engine" / "state"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "chaos-engine" / "state"
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(os.path.expandvars(os.path.expanduser(xdg))) if xdg else Path.home() / ".local" / "state"
    return root / "chaos-engine"


def _record_signal_trace(signum: int) -> None:
    """Persist structured signal diagnostics before process termination."""
    try:
        sig_name = signal.Signals(signum).name
    except (ValueError, AttributeError):
        sig_name = f"SIG{signum}"
    for reporter in reversed(_LIVE_REPORTERS):
        phase = getattr(reporter, "current_operation", None)
        if not phase:
            in_flight = getattr(reporter, "_in_flight", ())
            phase = in_flight[-1] if in_flight else None
        substep = getattr(reporter, "detail", None)
        cause = f"interrupted by {sig_name}"
        if phase:
            cause += f" during {phase}"
        if substep:
            cause += f" ({substep})"
        result = {
            "status": "interrupted",
            "signal": sig_name,
            "exitCode": 128 + signum,
            "activePhase": str(phase or ""),
            "activeSubstep": str(substep or ""),
            "cause": cause,
        }
        traces = list(getattr(reporter, "traces", ()) or ())
        user_scope = bool(getattr(reporter, "user_scope", False))
        project_root = getattr(reporter, "project_root", None)
        trace_path = getattr(reporter, "trace_path", None)
        try:
            if user_scope:
                target = _signal_user_state_dir() / "install-trace.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps({"result": result, "trace": traces}, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
                continue
            writer = globals().get("write_install_trace")
            if project_root and callable(writer):
                writer(Path(project_root), result, traces)
                continue
            if trace_path:
                target = Path(trace_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps({"result": result, "trace": traces}, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
        except Exception:
            pass


def fit_visible_cells(text: str, width: int, *, unicode: bool) -> str:
    """Truncate to ``width`` visible cells while preserving ANSI CSI/OSC sequences."""
    return _truncate_ansi_cells(text, width, unicode=unicode)


def _shutdown_live_reporters() -> None:
    for reporter in reversed(_LIVE_REPORTERS):
        reporter._remove_stderr_proxy()
        reporter._restore_cursor()


def _disarm_live_hooks() -> None:
    global _LIVE_EXCEPTHOOK, _LIVE_HOOKS
    if not _LIVE_HOOKS:
        return
    if _LIVE_EXCEPTHOOK is not None:
        sys.excepthook = _LIVE_EXCEPTHOOK
        _LIVE_EXCEPTHOOK = None
    for signum, previous in list(_LIVE_SIGNALS.items()):
        try:
            signal.signal(signum, previous)
        except (ValueError, OSError):
            pass
    _LIVE_SIGNALS.clear()
    try:
        atexit.unregister(_shutdown_live_reporters)
    except (ValueError, TypeError):
        pass
    _LIVE_HOOKS = False


def _on_live_exception(exc_type, exc, tb) -> None:
    if exc_type is KeyboardInterrupt:
        _shutdown_live_reporters()
    hook = _LIVE_EXCEPTHOOK
    if hook is not None:
        hook(exc_type, exc, tb)


def _on_live_signal(signum: int, frame) -> None:
    _record_signal_trace(signum)
    _shutdown_live_reporters()
    shared = list(sys.__dict__.get("_ce_live_signal_cleanups") or ())
    seen: list[object] = []
    for cleanup in [*_LIVE_SIGNAL_CLEANUPS, *shared]:
        if cleanup in seen:
            continue
        seen.append(cleanup)
        try:
            cleanup()
        except Exception:
            pass
    snap_cleanup = globals().get("_cleanup_live_snapshots")
    if callable(snap_cleanup) and snap_cleanup not in seen:
        try:
            snap_cleanup()
        except Exception:
            pass
    previous = _LIVE_SIGNALS.get(signum, signal.SIG_DFL)
    _disarm_live_hooks()
    if callable(previous) and previous not in {signal.SIG_DFL, signal.SIG_IGN}:
        previous(signum, frame)
        return
    if signum == signal.SIGINT:
        raise KeyboardInterrupt
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _arm_live_reporter(reporter: "InstallReporter") -> None:
    global _LIVE_EXCEPTHOOK, _LIVE_HOOKS
    if reporter not in _LIVE_REPORTERS:
        _LIVE_REPORTERS.append(reporter)
    if _LIVE_HOOKS:
        return
    _LIVE_HOOKS = True
    _LIVE_EXCEPTHOOK = sys.excepthook
    sys.excepthook = _on_live_exception
    atexit.register(_shutdown_live_reporters)
    if threading.current_thread() is not threading.main_thread():
        return
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            _LIVE_SIGNALS[signum] = signal.getsignal(signum)
            signal.signal(signum, _on_live_signal)
        except (ValueError, OSError):
            pass


def _release_live_reporter(reporter: "InstallReporter") -> None:
    if reporter in _LIVE_REPORTERS:
        _LIVE_REPORTERS.remove(reporter)
    if not _LIVE_REPORTERS:
        _disarm_live_hooks()


class _StderrProxy:
    """Line-buffered stderr stand-in. One note, then the frame is drawn again."""

    def __init__(self, reporter: "InstallReporter", original) -> None:
        self._reporter = reporter
        self._original = original
        self._pending = ""

    def write(self, data) -> int:
        text = data if isinstance(data, str) else str(data)
        lines: list[str] = []
        with self._reporter._lock:
            if self._reporter._in_note:
                return self._original.write(data)
            self._pending += text
            while "\n" in self._pending:
                line, self._pending = self._pending.split("\n", 1)
                if line.strip():
                    lines.append(line)
        for line in lines:
            self._reporter.note(line)
        return len(text)

    def flush(self) -> None:
        pending_line: str | None = None
        with self._reporter._lock:
            if self._pending.strip() and not self._reporter._in_note:
                pending_line = self._pending
                self._pending = ""
        if pending_line is not None:
            self._reporter.note(pending_line)
        flush = getattr(self._original, "flush", None)
        if callable(flush):
            flush()

    def isatty(self) -> bool:
        fn = getattr(self._original, "isatty", None)
        try:
            return bool(fn()) if callable(fn) else False
        except (OSError, ValueError):
            return False

    @property
    def encoding(self):
        return getattr(self._original, "encoding", None) or "utf-8"

    def fileno(self):
        fn = getattr(self._original, "fileno", None)
        if callable(fn):
            return fn()
        raise OSError("stderr has no fileno")


