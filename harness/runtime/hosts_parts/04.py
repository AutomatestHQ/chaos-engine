from __future__ import annotations
_UNIX_HOOK_ARG = re.compile(r"[A-Za-z0-9_-]+")


def _unix_hook_arg_words(args: str) -> str:
    """Validate host/event tokens and render each as a literal shell word.

    Word splitting on an unquoted variable is a bash/sh extension: zsh keeps
    ``$a`` as one argument, so ``codex Stop`` reached ``launch.py`` as a single
    invalid host name (#256). Literal validated words behave the same everywhere.
    """
    words = args.split()
    if any(_UNIX_HOOK_ARG.fullmatch(word) is None for word in words):
        raise ValueError(f"unsafe hook launch arguments: {args!r}")
    return " ".join(shlex.quote(word) for word in words)


def _unix_antigravity_command(args: str, event: str | None) -> str:
    """POSIX sh (`sh -c`) launcher for Antigravity. Fail-closed JSON on exit 0."""
    missing_json = _antigravity_fail_json(event, f"missing {HOOK_LAUNCH_PY}")
    no_python_json = _antigravity_fail_json(event, HOOK_LAUNCH_PYTHON_BLOCK)
    if "'" in missing_json or "'" in no_python_json:
        raise ValueError("antigravity hook JSON must stay single-quote safe")
    words = _unix_hook_arg_words(args)
    suffix = f" {words}" if words else ""
    marker = f"missing {HOOK_LAUNCH_PY}"
    if marker in missing_json and HOOK_LAUNCH_PYTHON_BLOCK in no_python_json:
        j_pre, j_suf = missing_json.split(marker, 1)
        hdr = f"P='{j_pre}';S='{j_suf}';"
        m_echo = 'echo "${P}missing $h$S";exit 0'
        np_echo = f'echo "${{P}}{HOOK_LAUNCH_PYTHON_BLOCK}$S"'
    else:
        hdr = ""
        m_echo = f"echo '{missing_json}';exit 0"
        np_echo = f"echo '{no_python_json}'"
    if event is not None and event.casefold() == "stop":
        fb = (
            '[ "$f" ]||{ [ -d "$d/$C" ]||'
            '{ echo no-harness-runtime>&2;echo "{}";exit 0;};'
            f"{m_echo};}}"
        )
    else:
        fb = f'[ "$f" ]||{{ {m_echo};}}'
    return (
        hdr
        + 'd=$(pwd 2>&-);w=$d;c=chaos-engine;C=.$c;h=.chaos-engine/hooks/launch.py;'
        'while [ ! -f "$d/$h" ]&&[ "$d" ];do d=${d%/*};done;'
        '[ -f "$d/$h" ]||d=${CLAUDE_PROJECT_DIR-};'
        '[ -f "$d/$h" ]||{ [ -d "$d" ]&&cd "$d";p=$(git rev-parse --path-format=absolute --git-common-dir 2>&1);p=${p%/.git};'
        'for n in $C $c .;do for r in runtime/ "";do '
        's="$p/$n/${r}worktree_overlay.py";[ -f "$s" ]&&python3 "$s" adopt&&break 2;done;done;'
        'd=$(git rev-parse --show-toplevel 2>&-||echo "$w");};'
        f'set --{suffix};f=;[ "$d" ]&&[ -f "$d/$h" ]&&f=$d/$h||'
        '{ [ -d "$d/$C" ]||{ R=current/launch.py;u="${CHAOS_ENGINE_USER_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/$c}/$R";'
        '[ -f "$u" ]||u="$HOME/Library/Application Support/$c/$R";'
        '[ -f "$u" ]&&{ f=$u;set -- "$@" --layer user;};};};'
        + fb
        + ';i=$(cat "$d/$C-state/hook-python" 2>&-);[ -x "$i" ]&&exec "$i" "$f" "$@";'
        'for x in python3 python py;do p=$(command -v $x);case $p in ""|*WindowsApps*);;*)'
        '[ $x = py ]&&k=-3||k=;"$p" $k -c "import sys;exit(sys.version<\'3\')" 2>&-&&exec "$p" $k "$f" "$@";esac;done;'
        + np_echo
    )


def _py_text_expr(text: str) -> str:
    """Python expression for text. No double quote, dollar, or newline in the result."""
    parts: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            parts.append("'" + "".join(buf) + "'")
            buf.clear()

    for char in text:
        if char.isalnum() or char in " ./-_:;+":
            buf.append(char)
            continue
        flush()
        parts.append(f"chr({ord(char)})")
    flush()
    return "+".join(parts) if parts else "''"


def chaos_guard_locator_command(
    *, windows: bool, host: str, managed_python: Path | None = None, event: str | None = None,
) -> str:
    """Short hook command pointing at ``hooks/launch.py`` (#7667).

    Hosts echo the hook command on every block. The previous inline polyglot was
    ~11KB / 241 lines. Locate/guard logic lives in ``launch.py``; this command
    stays under ``HOOK_COMMAND_MAX_CHARS``. Bash and Windows Grok walk parent
    directories for ``launch.py`` (#7874). The Windows walker waits with
    ``subprocess.call`` because ``os.execv`` does not keep the child exit code
    on Windows. The Windows non-Grok PowerShell command walks parents for
    ``launch.py``. The unix polyglot keeps a short probe so the combined
    command stays within ``HOOK_COMMAND_MAX_CHARS``.
    ``launch.py`` still walks parents / payload cwd for ``guard.py`` (#6632).
    A linked worktree is not under the primary tree, so a miss runs
    ``worktree_overlay.py adopt`` before exit 2. That locates the primary
    checkout with git and copies the real launcher and guard. The locator
    tries ``runtime/worktree_overlay.py`` and then ``./worktree_overlay.py`` when the nested overlay scripts are absent.
    """
    del managed_python
    if not re.fullmatch(r"[a-z0-9-]+", host):
        raise ValueError(f"unsupported hook host: {host}")
    if event is not None and not re.fullmatch(r"[A-Za-z]+", event):
        raise ValueError(f"unsupported hook event: {event}")
    args = host if event is None else f"{host} {event}"
    target = f"{HOOK_LAUNCH_PY} {args}"
    block = json.dumps(
        {"decision": "block", "reason": HOOK_LAUNCH_PYTHON_BLOCK},
        separators=(",", ":"),
    )
    if "'" in block or "'" in target:
        raise ValueError("hook launch command must stay single-quote safe")
    probe = _powershell_interpreter_probe(host, event, block)
    windows_probe = _powershell_interpreter_probe(host, event, block, walk=True)
    if windows and host in {"grok", "antigravity"}:
        # Grok rejects unresolved `$NAME` (#7667); Antigravity runs Windows hooks
        # through `cmd /c` (not PowerShell), so both use the cmd-safe Python walker.
        if host == "antigravity":
            missing = _antigravity_fail_json(event, f"missing {HOOK_LAUNCH_PY}")
            rendered = _py_text_expr(missing)
            script = (
                "import os,shutil as H,subprocess as S,sys;from pathlib import Path as P;"
                "C,O,X='chaos-engine','worktree_overlay.py',sys.executable;r='.'+C+'/hooks/launch.py';d=P.cwd();"
                "W=lambda:next((x/r for x in(d,*d.parents)if(x/r).is_file()),0);f=W();g=not f and H.which('git');"
                "c=g and S.run([g,'rev-parse','--git-common-dir'],stdout=-1,stderr=-1,text=1);"
                "q=c and not c.returncode and(d/c.stdout.strip()).resolve();q=q.parent if q and q.name=='.git'else q;"
                "s=q and next((q/a/b for a in('.'+C,C,'.')for b in('runtime/'+O,O)if(q/a/b).is_file()),0);"
                "s and S.call([X,s,'adopt']);f=f or W();e=os.environ.get;"
                "u=P(e('CHAOS_ENGINE_USER_DIR')or P(e('LOCALAPPDATA')or P.home()/'AppData/Local')/C)/'current/launch.py';"
                "z=not f and not(d/('.'+C)).is_dir()and u.is_file();f=u if z else f;"
                f"f or print({rendered});"
                "sys.exit(0 if not f else S.call([X,f,*sys.argv[1:],*(('--layer','user')if z else())]))"
            )
        else:
            script = (
                "import pathlib,subprocess,sys,shutil;"
                "r=pathlib.Path('.chaos-engine/hooks/launch.py');"
                "d=pathlib.Path.cwd();"
                "f=next((x/r for x in (d,*d.parents) if (x/r).is_file()), None);"
                "g=shutil.which('git') if f is None else '';"
                "c=subprocess.run([g,'rev-parse','--path-format=absolute','--git-common-dir'],capture_output=True,text=True) if g else None;"
                "q=pathlib.Path(c.stdout.strip()) if c is not None and c.returncode==0 else None;"
                "q=q.parent if q is not None and q.name=='.git' else q;"
                "s=next((q/a/b for a in('.chaos-engine','chaos-engine','.') for b in('runtime/worktree_overlay.py','worktree_overlay.py') if q and (q/a/b).is_file()),None);"
                "subprocess.call([sys.executable,str(s),'adopt']) if s else None;"
                "f=next((x/r for x in (d,*d.parents) if (x/r).is_file()), None) if f is None else f;"
                "sys.stderr.write('missing .chaos-engine/hooks/launch.py\\n') if f is None else None;"
                "sys.exit(2 if f is None else subprocess.call([sys.executable,str(f),*sys.argv[1:]]))"
            )
        if "$" in script:
            raise ValueError("windows cmd walker must stay $-free")
        command = f'py -3 -c "{script}" {args}'
    elif windows:
        command = windows_probe
    elif host == "antigravity":
        command = _unix_antigravity_command(args, event)
    else:
        # Copilot CLI runs the unix `command` through PowerShell (#7831). The
        # same string is bash on Linux (#7830). `>` must not name a file.
        command = _unix_powershell_polyglot(
            target,
            block,
            probe,
            consumer_stop=event is not None and event.casefold() == "stop",
            project_env="GEMINI_PROJECT_DIR" if host == "gemini" else "CLAUDE_PROJECT_DIR",
        )
    targets = powershell_out_file_targets(command)
    if targets:
        raise ValueError(f"hook command Out-File target {targets[0]}")
    if len(command) > HOOK_COMMAND_MAX_CHARS:
        raise ValueError(
            f"hook command is {len(command)} chars; max {HOOK_COMMAND_MAX_CHARS} (#7667)"
        )
    if host == "grok":
        unresolved = grok_unresolved_env_refs(command)
        if unresolved:
            raise ValueError("grok hook command still requires env vars: " + ", ".join(unresolved))
    return command



def hook_command_source(command: str) -> str:
    """Locator source carried by a hook command, any generation (#6632)."""
    match = re.search(r"^s='([^']*)'$", command, re.MULTILINE)
    if match is not None:
        return match.group(1)
    return decoded_quote_free_exec(command)


_PS_BLOCK_COMMENT = re.compile(r"<#.*?#>", re.DOTALL)
_PS_FILE_REDIRECT = re.compile(r"(?<![0-9&])>(?!&)\s*([^\s;|&]+)")


def powershell_out_file_targets(command: str, drive: str = "D") -> list[str]:
    """File paths a PowerShell ``>`` redirect would hand to Out-File.

    Block comments are ignored. ``>&`` and a redirect to ``$null`` or ``NUL``
    are not files. A ``/...`` path is the drive-qualified path PowerShell
    builds. A leading slash is qualified with the caller drive (#7831).
    """
    if not isinstance(command, str) or not command.strip():
        return []
    visible = _PS_BLOCK_COMMENT.sub(" ", command)
    found: list[str] = []
    for match in _PS_FILE_REDIRECT.finditer(visible):
        token = match.group(1).strip("'\"")
        if token.casefold() in {"$null", "nul"}:
            continue
        if token.startswith("/"):
            token = drive + ":" + token.replace("/", "\\")
        if token not in found:
            found.append(token)
    return found


def _powershell_interpreter_probe(host: str, event: str | None, block: str, *, walk: bool = False) -> str:
    """Probe python3, py, then python. Fail closed only when none of them start.

    ``walk`` searches parent directories for ``launch.py``. The unix polyglot
    keeps ``walk`` off so the combined command stays within the char cap.
    """
    if event is None:
        arr = f"'{HOOK_LAUNCH_PY}','{host}'"
    else:
        arr = f"'{HOOK_LAUNCH_PY}','{host}','{event}'"
    parent = ""
    if walk:
        fail_stmt = "$k" if walk else f"Write-Output '{block}'"
        parent = (
            "$d=$PWD.Path;"
            "while($d -and -not (Test-Path -lit (Join-Path $d $a[0]))){"
            "$n=Split-Path $d;"
            "if(-not $n -or $n -eq $d){$d='';break};"
            "$d=$n};"
            "if(-not $d){"
            "$c=git rev-parse --path-format=absolute --git-common-dir 2>$null;"
            "if($c){$p=if($c -match '\\.git$'){Split-Path $c}else{$c};"
            ":x foreach($b in 'runtime/worktree_overlay.py','worktree_overlay.py'){foreach($n in '.chaos-engine','chaos-engine','.'){"
            "$s=Join-Path $p \"$n/$b\";if(Test-Path -lit $s){u @($s,'adopt');break x}}};"
            "$d=git rev-parse --show-toplevel 2>$null;"
            "if(-not (Test-Path -lit (Join-Path $d $a[0]))){$d=''}};"
            f"if(-not $d){{{fail_stmt};exit 2}}}};"
            "$a[0]=(Join-Path $d $a[0]);"
        )
    launch = (
        "'python3','py','python'|%{if(($c=gcm $_ -ea 0)){"
        "if($_ -eq'py'){&$c -3 @a}else{&$c @a};if($LASTEXITCODE-9009){exit $LASTEXITCODE}}}"
    )
    if not walk:
        return f"$a={arr};{parent}{launch};'{block}';exit 2"
    picker = (
        "function u($p){foreach($i in 'python3','py','python'){$c=Get-Command $i -ea 0;"
        "if($c){if($i -eq 'py'){if($z){$z|& $c -3 @p}else{& $c -3 @p}}"
        "else{if($z){$z|& $c @p}else{& $c @p}};if($LASTEXITCODE -ne 9009){$r.v=1;return}}}};"
    )
    return (
        "&{"
        f"$z=@($input);$k='{block}';$a={arr};{picker}{parent}"
        "$r=@{};u $a;if($r.v){exit $LASTEXITCODE}"
        ";$k;exit 2}"
    )


def _unix_powershell_polyglot(
    target: str,
    block: str,
    probe: str,
    *,
    consumer_stop: bool = False,
    project_env: str = "CLAUDE_PROJECT_DIR",
) -> str:
    """One command: bash exec-chain, PowerShell foreach. No file Out-File target.

    ``<#`` is a bash syntax error, so the comment starts after ``echo``.
    The opener's newline goes to stderr (``>&2``), so a failed launch leaves
    stdout empty. Consumer Stop sends that opener to ``/dev/null`` so the
    receipt is the only stderr line. ``>&`` is not an Out-File target.
    ``exec`` replaces the process, so a real hook deny (exit 2) does not try
    the next interpreter. The command walks parents for ``launch.py``. On a
    miss it runs ``worktree_overlay.py adopt`` (git primary, real hook copy)
    and, when the launcher is still absent, exits 2 on stderr before ``shopt``.
    Stop is the exception (#118): a git toplevel with no ``.chaos-engine``
    directory is a consumer checkout, not a broken harness install. Stop writes
    ``no-harness-runtime`` to stderr and exits 0. It does not create a file.
    PreToolUse still exits 2. A tree that already has ``.chaos-engine`` still
    exits 2 when ``launch.py`` is missing.
    A non-interactive bash exits on a failed ``exec`` before ``||`` can try
    the next name, so ``execfail`` is set when ``BASH_VERSION`` is set.
    Dash leaves ``shopt`` unexecuted. PowerShell never sees those lines:
    they are inside ``<# #>``.
    The PowerShell tail sits in a quoted heredoc so ``bash -n`` and ``zsh -n``
    do not parse ``foreach`` (#125). PowerShell still runs that tail: the
    heredoc opener is inside the ``<#`` comment, and ``#>`` closes it.
    ``LASTEXITCODE=``, ``n=``, and ``r=`` satisfy Grok's ``$NAME`` scanner for the probe.
    """
    launcher, _, args = target.partition(" ")
    if not launcher or any(character in launcher for character in "\"'\\`$\n"):
        raise ValueError(f"unsafe hook launch path: {launcher!r}")
    words = _unix_hook_arg_words(args)
    suffix = f" {words}" if words else ""
    opener = "echo `# <#`>/dev/null\n"
    if consumer_stop:
        # stderr is the receipt. A new file would mutate a consumer checkout.
        miss = (
            '[ -f "$d/$h" ]||{ [ -d "$d/.chaos-engine" ]||'
            '{ echo no-harness-runtime>&2;exit 0;};'
            'echo missing $h>&2;exit 2;}\n'
        )
    else:
        miss = '[ -f "$d/$h" ]||{ echo missing $h>&2;exit 2;}\n'
    return (
        opener
        + "LASTEXITCODE=\n"
        "n=\n"
        "r=\n"
        "_=\n"
        'h=.chaos-engine/hooks/launch.py;d=$(pwd 2>/dev/null);while [ ! -f "$d/$h" ]&&[ "$d" ];do d=${d%/*};done;'
        f'[ -f "$d/$h" ]||d=${{{project_env}-}};'
        '[ -f "$d/$h" ]||{ [ -d "$d" ]&&cd "$d";p=$(git rev-parse --path-format=absolute --git-common-dir);p=${p%/.git};'
        'for n in .chaos-engine chaos-engine .;do for r in runtime/ "";do python3 "$p/$n/${r}worktree_overlay.py" adopt 2>/dev/null&&break 2;done;done;'
        'd=$(git rev-parse --show-toplevel);};'
        + miss
        + '[ "${BASH_VERSION-}" ]&&shopt -s execfail\n'
        + f'f="$d/$h";i=$(cat "$d/.chaos-engine-state/hook-python" 2>/dev/null);[ -x "$i" ]&&exec "$i" "$f"{suffix};'
        + f'exec python3 "$f"{suffix}||exec py -3 "$f"{suffix}||{{ echo \'{block}\';exit 2;}}\n'
        ": <<'#'\n"
        "#> >$null\n"
        f"{probe}\n"
        "#\n"
    )


def powershell_hook_parse_error(command: str, *, cursor_pipeline: bool = False) -> str | None:
    """Return why a hook command would fail under Copilot CLI's PowerShell, or None.

    Copilot CLI runs cross-tool `.claude/settings.json` hook commands through
    PowerShell. A parse error, a quoted native argument PowerShell 5.1
    re-quotes, a ``>`` file path, or a hard-coded `python3`
    (missing or the Store stub on many Windows machines) exits non-zero: the
    user-visible `Denied by preToolUse hook from "repo settings" (hook errored)`.
    """
    if not isinstance(command, str) or not command.strip():
        return "empty hook command"
    if cursor_pipeline and command.lstrip().startswith("$"):
        return "Cursor PowerShell pipeline ParserError: command starts with '$...' inside '$input | <command>'; run repair --component hosts"
    targets = powershell_out_file_targets(command)
    if targets:
        return f"PowerShell Out-File target {targets[0]}"
    # The unix field is a polyglot. PowerShell takes the foreach tail (#7831).
    if command.startswith("echo `# <#`") and HOOK_LAUNCH_PY in command:
        return None
    # #7667: short launcher file. Windows hosts use `commandWindows` / the
    # powershell field (`py -3 ...`). A `python3 ...launch.py` string is the
    # Unix `command`/`bash` field, not executed by PowerShell.
    if HOOK_LAUNCH_PY in command and (
        command.startswith("py -3 ")
        or command.startswith("python3 ")
        or command.startswith("command -v python3 ")
        or command.startswith("$a=")
        or command.startswith("$c=Get-Command ")
    ):
        return None
    # #511: cursor pipeline wrapper `&{ $z=@($input); ... }` is safe — `$z` captures stdin
    if command.lstrip().startswith("&{") and "$a=" in command and HOOK_LAUNCH_PY in command:
        return None
    if command.startswith("py -3 ") or command.startswith("$a=") or command.startswith("$c=Get-Command "):
        return None
    lines = command.splitlines()
    if lines[:2] != ["echo --% >/dev/null;: ' | Out-Null", "<#'"] or "#>" not in lines:
        return "unix hook command is not the sh/PowerShell launcher; Windows PowerShell would run python3 directly"
    powershell = lines[lines.index("#>") + 1:]
    decoded = _decoded_powershell_branch(powershell)
    if decoded is not None:
        powershell = decoded
    # #7667 short launcher: PowerShell branch is `py -3 .chaos-engine/hooks/launch.py ...`
    if any(HOOK_LAUNCH_PY in line and line.strip().startswith("py -3 ") for line in powershell):
        return None
    invocation = next((line for line in powershell if line.startswith(LAUNCH_INVOCATION_PREFIXES)), None)
    if invocation is None:
        return "PowerShell branch does not hand the payload to a probed interpreter"
    arguments = re.findall(r"-c '([^']*)'", invocation)
    if not arguments or '"' in invocation or any(
            re.fullmatch(r"exec\(bytes\(\([0-9,]+\)\)\)", argument) is None for argument in arguments):
        return "PowerShell branch passes a quoted argument; PowerShell 5.1 strips its double quotes"
    return None


# Current form hands the payload over in a temporary file; `$d|&` is the
# earlier pipe-only generation, still parse-safe.
LAUNCH_INVOCATION_PREFIXES = ("if($p){& $c[0]", "$d|& $c[0]")


HOOK_CONTROLLER_NAMES = (
    "guard.py",
    "lifecycle.py",
    "entry_gate.py",
    "hook_dedupe.py",
    "kernel.py",
    "_part_loader.py",
    "_prompt_and_ast.py",
    "launch.js",
    "launch.py",
    "matchers.json",
    "reflection.py",
    "session_scratch.py",
)


def installed_hook_drift(project: Path) -> list[dict[str, str]]:
    """Installed hook copies that differ from ``chaos-engine/hooks``.

    ``launch.js`` runs ``.chaos-engine/hooks/guard.py`` before the source file.
    A stale ``lifecycle.py`` there drops the session id and skips companion
    opt-out. Absent install trees are not drift.
    """
    findings: list[dict[str, str]] = []
    source_root = project / "chaos-engine" / "hooks"
    for root in (".chaos-engine/hooks", "plugins/chaos-engine/hooks"):
        for name in HOOK_CONTROLLER_NAMES:
            installed = project / root / name
            source = source_root / name
            if not installed.is_file() or not source.is_file():
                continue
            try:
                differed = installed.read_bytes() != source.read_bytes()
            except OSError:
                differed = True
            if differed:
                findings.append(
                    {
                        "kind": "hook-controller-drift",
                        "path": f"{root}/{name}",
                        "triage": "open",
                        "reason": "installed copy differs from chaos-engine/hooks",
                    }
                )
    cursor_hooks = project / ".cursor" / "hooks.json"
    if cursor_hooks.is_file():
        try:
            cursor_document = json.loads(cursor_hooks.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            cursor_document = None
        if isinstance(cursor_document, dict):
            recorded = str(cursor_document.get("chaosEngineGeneratedOn") or "")
            current = platform.system().casefold()
            if recorded and recorded != current:
                findings.append(
                    {
                        "kind": "cursor-platform",
                        "path": ".cursor/hooks.json",
                        "triage": "open",
                        "reason": (
                            f"cursor hooks were generated on {recorded}; "
                            f"this machine is {current}"
                        ),
                    }
                )
            # #511: legacy `$a=...` assignment command triggers ParserError in Cursor pipeline
            hooks = cursor_document.get("hooks") if isinstance(cursor_document.get("hooks"), dict) else None
            if isinstance(hooks, dict):
                for hook_entry in hooks.values():
                    entries = hook_entry if isinstance(hook_entry, list) else [hook_entry]
                    for entry in entries:
                        cmd_val = entry.get("command", "") if isinstance(entry, dict) else ""
                        if isinstance(cmd_val, str) and (
                            powershell_hook_parse_error(cmd_val, cursor_pipeline=True) is not None
                            or recorded == "windows"
                            or current == "windows"
                        ):
                            findings.append(
                                {
                                    "kind": "cursor-powershell-parse",
                                    "path": ".cursor/hooks.json",
                                    "triage": "open",
                                    "reason": (
                                        "legacy `$a=...` command triggers Cursor pipeline ParserError; "
                                        "run repair --component hosts"
                                    ),
                                }
                            )
    antigravity_hooks = project / ".agents" / "hooks.json"
    if antigravity_hooks.is_file():
        try:
            antigravity_document = json.loads(antigravity_hooks.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            antigravity_document = None
        require_ce = True
        completion = project / ".chaos-engine-state" / "host-completion.json"
        if completion.is_file():
            try:
                comp_data = json.loads(completion.read_text(encoding="utf-8"))
                targets = comp_data.get("targets") if isinstance(comp_data, dict) else None
                if isinstance(targets, list) and targets and "antigravity" not in targets:
                    require_ce = False
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass
        surfaces_path = Path(__file__).resolve().with_name("hook_surfaces.py")
        if surfaces_path.is_file():
            surfaces = _ce_load_module("ce_doctor_hook_surfaces", surfaces_path)
            for reason in surfaces.antigravity_hooks_findings(
                antigravity_document, require_chaos_engine=require_ce
            ):
                findings.append(
                    {
                        "kind": "antigravity-hooks",
                        "path": ".agents/hooks.json",
                        "triage": "open",
                        "reason": reason,
                    }
                )
    return findings


def copilot_surface_findings(project: Path) -> list[dict[str, str]]:
    """Open Copilot parity, duplication, token-waste, and blocker findings."""
    findings: list[dict[str, str]] = []
    parse_error = powershell_hook_parse_error(
        chaos_guard_locator_command(windows=True, host="claude")
    )
    if parse_error:
        findings.append(
            {"kind": "powershell-parse", "triage": "open", "reason": parse_error}
        )
    document = json.loads(copilot_hooks_document())
    for event, handlers in document["hooks"].items():
        handler = handlers[0]
        expected_bash = chaos_guard_locator_command(windows=False, host="copilot", event=event)
        expected_ps = chaos_guard_locator_command(windows=True, host="copilot", event=event)
        if (
            handler.get("bash") != expected_bash
            or handler.get("powershell") != expected_ps
            or handler.get("cwd") != "."
        ):
            findings.append(
                {
                    "kind": "copilot-event-command",
                    "triage": "open",
                    "reason": f"{event} is not the shared launcher with that event",
                }
            )
    adapter = skill_adapter_bytes("chaos-engine").decode("utf-8")
    skill = project / "chaos-engine/skills/chaos-engine/SKILL.md"
    if skill.is_file():
        body = skill.read_text(encoding="utf-8")
        if body in adapter or "Measure thrice, cut once" in adapter:
            findings.append(
                {
                    "kind": "skill-body-duplicated",
                    "triage": "open",
                    "reason": "always-on adapter copies the router body",
                }
            )
    work_item = project / "chaos-engine/skills/work-item/SKILL.md"
    if work_item.is_file() and "One work item owns one actionable problem" in adapter:
        findings.append(
            {
                "kind": "catalog-skill-in-adapter",
                "triage": "open",
                "reason": "catalog skill body is in the always-on adapter",
            }
        )
    findings.extend(installed_hook_drift(project))
    return findings


def managed_python_for(
    dependency_runtime: Path | None, account_commands: dict[str, str] | None
) -> Path | None:
    """Managed interpreter chosen by the installer, or None for the system Python."""
    if dependency_runtime is not None:
        scripts = "Scripts" if os.name == "nt" else "bin"
        return dependency_runtime / "uv-tools/mempalace" / scripts / ("python.exe" if os.name == "nt" else "python")
    if account_commands is not None and account_commands.get("python3"):
        return Path(account_commands["python3"])
    return None


def write_hook_python_pointer(project: Path, managed_python: Path | None) -> None:
    """Record the managed hook interpreter in untracked state, never in tracked host files."""
    pointer = project / HOOK_PYTHON_POINTER
    if managed_python is None:
        with contextlib.suppress(FileNotFoundError):
            pointer.unlink()
        return
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(f"{managed_python}\n", encoding="utf-8")


def lifecycle_hooks_document(host: str, events: dict[str, str] | None = None, managed_python: Path | None = None) -> bytes:
    handler = {
        "type": "command",
        "command": chaos_guard_locator_command(windows=False, host=host, managed_python=managed_python),
        "commandWindows": chaos_guard_locator_command(windows=True, host=host, managed_python=managed_python),
        "timeout": 30,
    }
    defaults = lifecycle_event_names(host)
    selected = events or {event: event for event in defaults}
    hooks = {}
    for native in selected:
        command = dict(handler)
        if native.casefold() == "stop":
            # One shared command cannot tell Stop from PreToolUse. Stop alone
            # records a consumer receipt instead of failing closed (#118).
            command["command"] = chaos_guard_locator_command(
                windows=False, host=host, managed_python=managed_python, event="Stop",
            )
            command["commandWindows"] = chaos_guard_locator_command(
                windows=True, host=host, managed_python=managed_python, event="Stop",
            )
        elif native == "SessionStart" and host == "grok":
            # The user hook defers only after SessionStart records the session
            # layer file. A command with no event never records it, so a
            # trusted repo runs PreToolUse twice.
            command["command"] = chaos_guard_locator_command(
                windows=False, host=host, managed_python=managed_python, event="SessionStart",
            )
            command["commandWindows"] = chaos_guard_locator_command(
                windows=True, host=host, managed_python=managed_python, event="SessionStart",
            )
        if (native == "SessionEnd" and host in {"codex", "grok"}) or (
            native == "Interrupt" and host in {"codex", "claude"}
        ):
            # SessionEnd and Interrupt accept at most 3 seconds.
            command["timeout"] = 3
        if host == "grok" and native == "PreToolUse":
            command["failClosed"] = True
        if host == "claude" and native in {
            "PreToolUse",
            "PreSkillShellCommand",
            "UserPromptExpansion",
            "PermissionRequest",
        }:
            command["onFailure"] = "block"
        group = {"hooks": [command]}
        if native == "PreToolUse":
            group["matcher"] = PRE_TOOL_MATCHER
        elif native in {"PostToolUse", "PostToolUseFailure"}:
            group["matcher"] = POST_TOOL_MATCHER
        hooks[native] = [group]
    return (json.dumps({"hooks": hooks}, indent=2, sort_keys=True) + "\n").encode()


def copilot_launcher_command(event: str) -> str:
    """Copilot `.github/hooks` command: the shared Python launcher plus the event.

    Copilot's camelCase payload omits the event name, so the launcher carries
    it. No Node runtime (#6632): the native Windows Copilot CLI ships without
    `node` on PATH, and a missing launcher is a fail-closed "hook errored".
    """
    if not re.fullmatch(r"[A-Za-z]+", event):
        raise ValueError(f"unsupported copilot hook event: {event}")
    return chaos_guard_locator_command(windows=False, host="copilot", event=event)


def copilot_hooks_document(managed_node: Path | None = None) -> bytes:
    # #6632: the shared Python launcher (no Node), run from the repository
    # root (`cwd` is relative to it) and reading the untracked hook-python
    # pointer for the guard runtime.
    del managed_node
    hooks = {}
    for event in (
            "sessionStart",
            "sessionEnd",
            "userPromptSubmitted",
            "userPromptTransformed",
            "preToolUse",
            "postToolUse",
            "postToolUseFailure",
            "permissionRequest",
            "agentStop",
            "subagentStart",
            "subagentStop",
            "preCompact",
            "errorOccurred",
            "notification",
    ):
        entry: dict[str, object] = {
            "type": "command",
            "bash": chaos_guard_locator_command(windows=False, host="copilot", event=event),
            "powershell": chaos_guard_locator_command(windows=True, host="copilot", event=event),
            "cwd": ".",
            "timeoutSec": 30,
        }
        if event == "sessionEnd":
            entry["timeoutMs"] = 900
        hooks[event] = [entry]
    return (json.dumps({"version": 1, "hooks": hooks}, indent=2, sort_keys=True) + "\n").encode()


def gemini_hooks_document(managed_node: Path | None = None) -> bytes:
    del managed_node  # #6199: portable, see copilot_hooks_document.
    node = "node"
    handler = {
        "type": "command",
        "command": f"{node} .chaos-engine/hooks/launch.js gemini",
        "name": "ChaosEngine lifecycle",
        "timeout": 30000,
    }
    hooks = {}
    for event in (
            "SessionStart",
            "SessionEnd",
            "BeforeAgent",
            "AfterAgent",
            "BeforeModel",
            "AfterModel",
            "BeforeToolSelection",
            "BeforeTool",
            "AfterTool",
            "PreCompress",
            "Notification",
    ):
        group = {"hooks": [handler]}
        if event == "BeforeTool":
            group["matcher"] = PRE_TOOL_MATCHER
        elif event == "AfterTool":
            group["matcher"] = POST_TOOL_MATCHER
        hooks[event] = [group]
    return (json.dumps({"hooks": hooks}, indent=2, sort_keys=True) + "\n").encode()


def copilot_hook_content(before: bytes | None, managed_node: Path | None = None) -> bytes:
    desired = json.loads(copilot_hooks_document(managed_node))
    if before is None:
        return (json.dumps(desired, indent=2, sort_keys=True) + "\n").encode()
    try:
        existing = json.loads(before)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid Copilot hook configuration") from error
    hooks = existing.get("hooks") if isinstance(existing, dict) else None
    if existing.get("version") != 1 or not isinstance(hooks, dict):
        raise ValueError("ChaosEngine Copilot hook collision")
    for event, entries in list(hooks.items()):
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise ValueError("ChaosEngine Copilot hook collision")
        hooks[event] = [
            entry
            for entry in entries
            if not any(
                chaos_hook_command(entry.get(field))
                for field in ("bash", "powershell", "command")
            )
        ]
        if not hooks[event]:
            del hooks[event]
    for event, entries in desired["hooks"].items():
        current = hooks.setdefault(event, [])
        for entry in entries:
            if entry not in current:
                current.append(entry)
    from runtime import upgrade_manifest as _um

    raw_text = before.decode("utf-8") if before is not None else "{}"
    detected_indent = _um._detect_json_indent(raw_text) if before is not None else 2
    return (json.dumps(existing, indent=detected_indent, sort_keys=False) + "\n").encode()


QUOTE_FREE_EXEC = re.compile(r"exec\(bytes\(\(([0-9]+(?:,[0-9]+)*)\)\)\)")


def decoded_quote_free_exec(command: str) -> str:
    """Expand every `exec(bytes((...)))` body in a hook command to its source (#6632)."""
    decoded = []
    for match in QUOTE_FREE_EXEC.finditer(command):
        values = [int(value) for value in match.group(1).split(",")]
        if all(value < 128 for value in values):
            decoded.append(bytes(values).decode("ascii"))
    return "\n".join(decoded)


def chaos_hook_command(command: object) -> bool:
    if not isinstance(command, str):
        return False
    expanded = decoded_quote_free_exec(command)
    if expanded and chaos_hook_command(expanded.replace("\n", " ")):
        return True
    tokens = re.findall(r'"([^"]*)"|\'([^\']*)\'|(\S+)', command)
    owned_suffixes = (
        "scripts/agents/guard.py",
        ".chaos-engine/hooks/guard.py",
        "plugins/chaos-engine/hooks/guard.py",
        ".chaos-engine/hooks/launch.js",
        "plugins/chaos-engine/hooks/launch.js",
        ".chaos-engine/hooks/launch.py",
        "plugins/chaos-engine/hooks/launch.py",
        "chaos-engine/hooks/launch.py",
        "${CLAUDE_PLUGIN_ROOT}/hooks/guard.py",
    )
    for token_parts in tokens:
        token = next((part for part in token_parts if part), "").replace("\\", "/")
        token = token.rstrip(";,)")
        for suffix in owned_suffixes:
            found = token.find(suffix)
            if found < 0:
                continue
            after = found + len(suffix)
            if after == len(token) or token[after] in "/\"';, )|":
                return True
    return False


def without_chaos_hooks(before: bytes | None, label: str) -> bytes:
    """Remove only owned command handlers while preserving foreign handlers and metadata."""
    try:
        existing = json.loads(before) if before is not None else {"hooks": {}}
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid {label} hook configuration") from error
    if not isinstance(existing, dict):
        raise ValueError(f"invalid {label} hook configuration")
    hooks = existing.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"invalid {label} hook configuration")
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            raise ValueError(f"invalid {label} hook configuration")
        retained_groups = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                retained_groups.append(group)
                continue
            retained_hooks = [
                hook
                for hook in group["hooks"]
                if not (isinstance(hook, dict) and chaos_hook_command(hook.get("command")))
            ]
            if retained_hooks:
                retained_group = dict(group)
                retained_group["hooks"] = retained_hooks
                retained_groups.append(retained_group)
        if retained_groups:
            hooks[event] = retained_groups
        else:
            del hooks[event]
    from runtime import upgrade_manifest as _um

    raw_text = before.decode("utf-8") if before is not None else "{}"
    detected_indent = _um._detect_json_indent(raw_text) if before is not None else 2
    return (json.dumps(existing, indent=detected_indent, sort_keys=False) + "\n").encode()


def replace_owned_text_block(
    existing: str,
    start: str,
    end: str,
    block: str,
    label: str,
    *,
    relative: str | None = None,
    original: bytes | None = None,
) -> bytes:
    """Upgrade one marker-owned block while preserving all foreign text."""
    start_count = existing.count(start)
    end_count = existing.count(end)
    if start_count == end_count == 0:
        separator = "\n" if existing and not existing.endswith("\n") else ""
        return (existing + separator + block).encode()
    preserved = original if original is not None else existing.encode()
    path = relative or label
    if start_count != 1 or end_count != 1:
        _note_merge_handoff(
            path, "marker count is not a single matching start and end", block
        )
        return preserved
    begin = existing.index(start)
    finish = existing.index(end, begin) + len(end)
    if finish < begin:
        _note_merge_handoff(
            path, "marker count is not a single matching start and end", block
        )
        return preserved
    interior = existing[begin:finish].replace("\r\n", "\n")
    if not _is_current_or_recognized_legacy_owned_span(interior, start, end, block):
        _note_merge_handoff(
            path,
            "markers exist but the interior is not the current owned block",
            block,
        )
        return preserved
    if finish < len(existing) and existing[finish] == "\r":
        finish += 1
    if finish < len(existing) and existing[finish] == "\n":
        finish += 1
    return (existing[:begin] + block + existing[finish:]).encode()


def strip_owned_text_block(
    current: bytes,
    recorded: bytes | None,
    start: str,
    end: str,
    label: str,
    alternatives: tuple[bytes, ...] = (),
) -> bytes:
    """Remove an unchanged marker-owned block while preserving foreign text."""
    try:
        existing = current.decode("utf-8")
        expected_values = (
            recorded.decode("utf-8") if recorded is not None else "",
            *(value.decode("utf-8") for value in alternatives),
        )
    except UnicodeDecodeError as error:
        raise ValueError(f"invalid {label} configuration") from error

    def bounds(content: str) -> tuple[int, int]:
        if content.count(start) != 1 or content.count(end) != 1:
            raise ValueError(f"ChaosEngine {label} collision")
        begin = content.index(start)
        finish = content.index(end, begin) + len(end)
        if finish < len(content) and content[finish] == "\r":
            finish += 1
        if finish < len(content) and content[finish] == "\n":
            finish += 1
        return begin, finish

    begin, finish = bounds(existing)
    normalized = existing[begin:finish].replace("\r\n", "\n")
    accepted = set()
    for expected in expected_values:
        expected_begin, expected_finish = bounds(expected)
        accepted.add(expected[expected_begin:expected_finish].replace("\r\n", "\n"))
    if normalized not in accepted:
        raise ValueError(f"ChaosEngine {label} collision")
    return (existing[:begin] + existing[finish:]).encode()


def gitignore_content(before: bytes | None) -> bytes:
    original = b"" if before is None else before
    try:
        existing = original.decode("utf-8") if before is not None else ""
    except UnicodeDecodeError:
        existing = None
    block = (
        f"{GITIGNORE_START}\n"
        ".chaos-engine-runtime/\n.chaos-engine-runtime.lock\n.chaos-engine-runtime.*\n.chaos-engine-state/\n"
        ".chaos-engine.local.toml\n"
        ".chaos-engine-runtime-current.json\n.chaos-engine-runtime-current.json.*\n"
        ".chaos-engine-runtime-generations/\n.chaos-engine-runtime-transactions/\n"
        ".chaos-engine.lock\n.chaos-engine.transaction.json\n"
        ".chaos-engine.backup/\n.chaos-engine.backup.*/\n"
        ".chaos-engine-cross-rollback/\n.chaos-engine-uninstall-*\n"
        ".chaos-engine-dependencies.json\n"
        ".chaos-engine-hosts.json\n.chaos-engine-hosts.*\n"
        ".chaos-engine-directory-claim-*\ngraphify-out/\n"
        "# Durable native Memory is tracked. Runtime/private only:\n"
        ".memory/index/\n.memory/context/\n.memory/exports/\n"
        ".memory/recovery/\n.memory/.backup/\n.memory/.lock\n.memory/private/\n"
        ".chaos-engine/**/__pycache__/\n"
        ".chaos-engine/runtime/entry-stamp\n"
        "!.agents/\n!.agents/plugins/\n!.agents/plugins/marketplace.json\n"
        "!.agents/skills/\n!.agents/skills/README.md\n"
        "!.agents/skills/chaos-engine/\n!.agents/skills/chaos-engine/**\n"
        "!.agents/rules/\n!.agents/rules/testing.md\n"
        "!.claude/\n!.claude/**\n.claude/settings.local.json\n!.codex/\n!.codex/**\n"
        "!.grok/\n!.grok/hooks/\n!.grok/hooks/*.json\n"
        ".grok/rules/session-scratch.md\n"
        ".claude/**/__pycache__/\n"
        ".codex/**/__pycache__/\n"
        ".grok/rules/*.md\n"
        "/secrets.properties\n"
        "src/main/resources/properties/secrets.properties\n"
        "src/main/resources/secrets.properties\n"
        "!.gemini/\n!.gemini/settings.json\n!.gemini/skills/\n"
        "!.gemini/skills/chaos-engine/\n!.gemini/skills/chaos-engine/**\n"
        "!.github/\n!.github/copilot-instructions.md\n!.github/hooks/\n"
        "!.github/hooks/chaos-engine.json\n!.github/skills/\n"
        "!.github/skills/chaos-engine/\n!.github/skills/chaos-engine/**\n"
        "!plugins/\n!plugins/chaos-engine/\n!plugins/chaos-engine/**\n"
        "!plugins/caveman/\n!plugins/caveman/**\n"
        "!plugins/ponytail/\n!plugins/ponytail/**\n"
        "!plugins/icm-architect/\n!plugins/icm-architect/**\n"
        "!.mcp.json\n\n"
        "# Machine-local installer and Graphify artifacts remain untracked after the\n"
        "# installed-harness allowlist above.\n"
        ".chaos-engine-runtime-pointer.repair-backup-*.json\n"
        ".claude/*.graphify-bak\n.claude/skills/graphify/\n"
        ".codex/*.graphify-bak\n.codex/skills/\nplugins/**/__pycache__/\n"
        "!mempalace.yaml\n!AGENTS.md\n!CLAUDE.md\n!GEMINI.md\n!.gitattributes\n"
        ".chaos-engine-owned-directory\n"
        f"{GITIGNORE_END}\n"
    )
    if existing is None:
        _note_merge_handoff(
            ".gitignore", "file is not valid UTF-8 or does not parse", block
        )
        return original
    if existing.count(GITIGNORE_START) > 1 and existing.count(GITIGNORE_START) == existing.count(GITIGNORE_END):
        um = _upgrade_manifest_mod()
        out, status = um.merge_ignore_lines_idempotent(
            original,
            block,
            start_marker=GITIGNORE_START,
            end_marker=GITIGNORE_END,
            owned_lines=tuple(l.strip() for l in block.splitlines() if l.strip() and not l.strip().startswith("#")),
        )
        if status == "healed":
            _healed_merges.append(".gitignore (removed duplicate managed block)")
        return out
    if existing.count(GITIGNORE_START) == 1 and existing.count(GITIGNORE_END) == 1:
        begin = existing.index(GITIGNORE_START)
        finish = existing.index(GITIGNORE_END, begin) + len(GITIGNORE_END)
        if finish < len(existing) and existing[finish] == "\r":
            finish += 1
        if finish < len(existing) and existing[finish] == "\n":
            finish += 1
        interior = existing[begin:finish].replace("\r\n", "\n")
        if (
            ".memory/*\n!.memory/\n!.memory/config.json" in interior
            and ".memory/memory/*" in interior
        ):
            return (existing[:begin] + block + existing[finish:]).encode()
    return replace_owned_text_block(
        existing,
        GITIGNORE_START,
        GITIGNORE_END,
        block,
        "gitignore",
        relative=".gitignore",
        original=original,
    )


def gitattributes_content(before: bytes | None) -> bytes:
    original = b"" if before is None else before
    try:
        existing = original.decode("utf-8") if before is not None else ""
    except UnicodeDecodeError:
        existing = None
    repository_root_anchor = "/"
    block = (
        f"{GITATTRIBUTES_START}\n"
        f"{repository_root_anchor}.agents/** text eol=lf\n"
        f"{repository_root_anchor}.chaos-engine/** text eol=lf\n"
        f"{repository_root_anchor}.chaos-engine/evals/live-tasks/002-stray-cr/environment/script.sh -text\n"
        f"{repository_root_anchor}.claude-plugin/** text eol=lf\n"
        f"{repository_root_anchor}.claude/** text eol=lf\n"
        f"{repository_root_anchor}.codex/** text eol=lf\n"
        f"{repository_root_anchor}.grok/hooks/** text eol=lf\n"
        f"{repository_root_anchor}.grok/rules/** text eol=lf\n"
        f"{repository_root_anchor}.gemini/** text eol=lf\n"
        f"{repository_root_anchor}.github/hooks/** text eol=lf\n"
        f"{repository_root_anchor}.github/copilot-instructions.md text eol=lf\n"
        f"{repository_root_anchor}.github/skills/chaos-engine/** text eol=lf\n"
        f"{repository_root_anchor}.mcp.json text eol=lf\n"
        f"{repository_root_anchor}.memory/** text eol=lf\n"
        f"{repository_root_anchor}plugins/chaos-engine/** text eol=lf\n"
        f"{repository_root_anchor}plugins/caveman/** text eol=lf\n"
        f"{repository_root_anchor}plugins/ponytail/** text eol=lf\n"
        f"{repository_root_anchor}plugins/icm-architect/** text eol=lf\n"
        f"{repository_root_anchor}AGENTS.md text eol=lf\n"
        f"{repository_root_anchor}CLAUDE.md text eol=lf\n"
        f"{repository_root_anchor}GEMINI.md text eol=lf\n"
        f"{repository_root_anchor}mempalace.yaml text eol=lf\n"
        f"{repository_root_anchor}.gitignore text eol=lf\n"
        f"{repository_root_anchor}.gitattributes text eol=lf\n"
        f"{GITATTRIBUTES_END}\n"
    )
    if existing is None:
        _note_merge_handoff(
            ".gitattributes", "file is not valid UTF-8 or does not parse", block
        )
        return original
    if existing.count(GITATTRIBUTES_START) > 1 and existing.count(GITATTRIBUTES_START) == existing.count(GITATTRIBUTES_END):
        um = _upgrade_manifest_mod()
        out, status = um.merge_ignore_lines_idempotent(
            original,
            block,
            start_marker=GITATTRIBUTES_START,
            end_marker=GITATTRIBUTES_END,
            owned_lines=tuple(l.strip() for l in block.splitlines() if l.strip() and not l.strip().startswith("#")),
        )
        if status == "healed":
            _healed_merges.append(".gitattributes (removed duplicate managed block)")
        return out
    return replace_owned_text_block(
        existing,
        GITATTRIBUTES_START,
        GITATTRIBUTES_END,
        block,
        "gitattributes",
        relative=".gitattributes",
        original=original,
    )


def _owned_claude_version_record(existing: dict, entry: dict) -> bool:
    """True when the catalog row matches except for its cache version."""
    if "skills" not in entry and existing.get("skills") in (None, [], ["./chaos-engine"]):
        existing = dict(existing)
        existing.pop("skills", None)
    elif existing.get("skills") in (None, []):
        existing = dict(existing)
        existing["skills"] = entry.get("skills")
    versionless = dict(existing)
    versionless.pop("version", None)
    expected = dict(entry)
    expected.pop("version")
    if _canonical_plugin_source(versionless.get("source")) == _canonical_plugin_source(expected.get("source")):
        versionless["source"] = expected.get("source")
    return versionless == expected and isinstance(existing.get("version"), str)


def owned_claude_plugin_version_bytes(
    project: Path | None,
    marketplace: dict,
    existing: dict | None,
    entry: dict,
    before: bytes | None,
    plugin_version: str,
) -> bytes | None:
    """Return catalog bytes when merging must stop, otherwise None to continue.

    A consumer install writes ``plugin_version`` into a version-only chaos-engine
    record. A source checkout keeps the tracked catalog: that version is a
    function of the core SHA, so committing it goes stale, and rewriting it
    dirties the tree. The gitignored plugin manifest still receives the cache
    version. Any other same-name record is handed off with its original bytes.
    """
    del marketplace
    if existing is None:
        return None
    if engine_source_checkout(project) and (
        existing == entry or _owned_claude_version_record(existing, entry)
    ):
        return b"" if before is None else before
    if existing == entry:
        return None
    if _owned_claude_version_record(existing, entry):
        if "skills" not in entry:
            existing.pop("skills", None)
        elif existing.get("skills") in (None, []):
            existing["skills"] = entry["skills"]
        existing["version"] = plugin_version
        existing["source"] = entry.get("source", existing.get("source"))
    else:
        _note_merge_handoff(
            ".claude-plugin/marketplace.json",
            "plugin marketplace entry exists with unknown ownership",
            json.dumps(entry, indent=2, sort_keys=True) + "\n",
        )
        return b"" if before is None else before
    return None



def _chaos_plugin_source_path(source: object) -> str | None:
    """``plugins/<name>`` when ``source`` is already a ChaosEngine plugin path.

    Accepts ``./plugins/<name>`` and ``plugins/<name>`` for the shipped plugin
    names. Any other source, including a foreign path, stays unrecognized.
    """
    path = source.get("path") if isinstance(source, dict) else source
    if not isinstance(path, str):
        return None
    names = {PLUGIN_NAME, *COMPANION_PLUGIN_NAMES}
    for prefix in ("./plugins/", "plugins/"):
        if path.startswith(prefix):
            name = path[len(prefix):]
            if name in names:
                return f"plugins/{name}"
            return None
    return None


def _rewrite_agents_collision_sources(marketplace: dict) -> None:
    """On an ownership collision, drop a redundant ``./`` on our plugin paths."""
    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list):
        return
    for item in plugins:
        if not isinstance(item, dict):
            continue
        rewritten = _chaos_plugin_source_path(item.get("source"))
        if rewritten is None:
            continue
        source = item.get("source")
        if isinstance(source, dict):
            source["path"] = rewritten
        else:
            item["source"] = rewritten


