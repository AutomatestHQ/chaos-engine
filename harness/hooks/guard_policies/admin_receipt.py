"""Fail-closed policy for gh pr merge strategy flags and auditable --admin receipts (#1234)."""
from __future__ import annotations
import json, os, re, shlex, stat, subprocess, urllib.parse  # nosec B404 - fixed gh/git argv, no shell.
from collections.abc import Callable, Mapping
from pathlib import Path
_G: dict = {}
ADMIN_RECEIPT_FILENAME = "admin-merge-receipt.json"
RECEIPT_ENV_VAR = "CHAOS_ENGINE_ADMIN_RECEIPT"
MAX_RECEIPT_BYTES = 65536
_DENY = "ChaosEngine refused gh pr merge: "
_REQUIRED = ("repo", "review_rounds", "ci_rounds", "p1_failures", "followup_issues")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_ISSUE_PATH_RE = re.compile(r"^/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/issues/([1-9][0-9]*)\Z")
_PR_PATH_RE = re.compile(r"^/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)\Z")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_UNSAFE_VAL_RE = re.compile(r"[\x00-\x1f\x7f;|&$`<>]")
_MERGE_HINT_RE = re.compile(r"\bgh(?:\.exe)?\b.*\bpr\b.*\bmerge\b", re.I | re.S)
_WORD_GH_RE = re.compile(r"\bgh(?:\.exe)?\b", re.I)
_WORD_MERGE_RE = re.compile(r"\bmerge\b", re.I)
_ORIGIN_RE = re.compile(r"^(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?\Z", re.I)
_SAFE_REDIR_RE = re.compile(r"(?:(?:1|2|&)?>>?\s*(?:/dev/null|'/dev/null'|\"/dev/null\")|(?:1|2)?>&[12])(?=$|[\s;|&)])")
_GH_VAL = frozenset({"--hostname", "--repo", "-R"})
_M_VAL = frozenset({"--repo", "-R", "--match-head-commit", "--subject", "-t", "--body", "-b", "--body-file", "-F", "--author-email", "-A"})
_M_SHORT_VAL = frozenset({"R", "b", "t", "F", "A"})
_WRAPPERS = frozenset({"command", "builtin", "exec", "nohup", "nice", "time", "env", "sudo", "timeout"})
_CD_CMDS = frozenset({"cd", "chdir", "pushd", "set-location"})
def _valid_repo(raw: object) -> str:
    if not isinstance(raw, str) or not _REPO_RE.fullmatch(raw): return ""
    owner, name = raw.split("/", 1)
    return "" if owner in {".", ".."} or name in {".", ".."} else raw
def _parse_github_url(raw: object, pattern: re.Pattern[str]) -> tuple[str, int] | None:
    if not isinstance(raw, str) or not raw or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "\\%?#@;$`|&<>" for c in raw): return None
    p = urllib.parse.urlsplit(raw)
    try: port = p.port
    except ValueError: return None
    if p.scheme.casefold() != "https" or p.query or p.fragment or p.username is not None or p.password is not None or p.hostname != "github.com" or port not in (None, 443) or p.netloc.casefold() not in {"github.com", "github.com:443"}:
        return None
    m = pattern.fullmatch(p.path)
    repo = _valid_repo(f"{m.group(1)}/{m.group(2)}") if m else ""
    return (repo, int(m.group(3))) if repo and m else None
def _no_dup(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out: raise ValueError(k)
        out[k] = v
    return out
def _no_const(tok: str) -> object: raise ValueError(tok)
def _flag_on(sep: str, val: str) -> bool: return not (sep and val.casefold() in {"false", "0"})
def _unquoted_mask(text: str) -> list[bool]:
    mask, quote, i, n = [False] * len(text), "", 0, len(text)
    while i < n:
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < n and os.name != "nt": i += 2; continue
            if ch == quote: quote = ""
        elif ch == "\\" and i + 1 < n and os.name != "nt": i += 2; continue
        elif ch in {"'", '"'}: quote = ch
        else: mask[i] = True
        i += 1
    return mask
def _strip_safe_redirs(cmd: str) -> str:
    if ">" not in cmd: return cmd
    mask, out = _unquoted_mask(cmd), list(cmd)
    for m in _SAFE_REDIR_RE.finditer(cmd):
        s, e = m.span()
        gt = cmd.find(">", s, e)
        if gt >= 0 and mask[gt] and not (s > 0 and cmd[s - 1].isalnum()):
            out[s:e] = [" "] * (e - s)
    return "".join(out)
def _has_redir(cmd: str) -> bool:
    mask = _unquoted_mask(cmd)
    return any(mask[i] and ch in "<>" for i, ch in enumerate(cmd))
def _has_injection(cmd: str) -> bool:
    quote, i, n = "", 0, len(cmd)
    while i < n:
        ch, code = cmd[i], ord(cmd[i])
        if code == 0 or (code < 32 and ch not in "\t\n\r") or code == 127: return True
        if quote == "'":
            if ch == "'": quote = ""
        elif ch == "\\" and i + 1 < n and os.name != "nt": i += 2; continue
        elif quote == '"':
            if ch == "`" or (ch == "$" and i + 1 < n and cmd[i + 1] == "("): return True
            if ch == '"': quote = ""
        elif ch in {"'", '"'}: quote = ch
        elif ch == "`" or (ch in "$<>" and i + 1 < n and cmd[i + 1] == "("): return True
        i += 1
    return bool(quote)
def _split_stmts(cmd: str) -> list[tuple[str, str]] | None:
    parts, buf, sep, quote, i, n = [], [], "", "", 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if quote:
            buf.append(ch)
            if quote == '"' and ch == "\\" and i + 1 < n and os.name != "nt": buf.append(cmd[i + 1]); i += 2; continue
            if ch == quote: quote = ""
            i += 1; continue
        if ch == "\\" and i + 1 < n and os.name != "nt": buf.extend((ch, cmd[i + 1])); i += 2; continue
        if ch in {"'", '"'}: quote = ch; buf.append(ch); i += 1; continue
        if ch in "\n\r":
            if (seg := "".join(buf).strip()): parts.append((sep, seg))
            buf, sep = [], ";"; i += 1; continue
        if cmd[i : i + 2] in {"&&", "||"}:
            if (seg := "".join(buf).strip()): parts.append((sep, seg))
            buf, sep = [], cmd[i : i + 2]; i += 2; continue
        if ch in ";|&":
            if (seg := "".join(buf).strip()): parts.append((sep, seg))
            buf, sep = [], ch; i += 1; continue
        buf.append(ch); i += 1
    if quote: return None
    if (tail := "".join(buf).strip()): parts.append((sep, tail))
    return parts
def _tokenize(stmt: str) -> list[str] | None:
    text = stmt.strip()
    while len(text) >= 2 and text[0] == "(" and text[-1] == ")": text = text[1:-1].strip()
    if not text: return []
    try: toks = shlex.split(text, posix=(os.name != "nt"))
    except ValueError: return None
    return [t[1:-1] if os.name == "nt" and len(t) >= 2 and t[0] == t[-1] and t[0] in {"'", '"'} else t for t in toks]
def _unwrap_cmd(tokens: list[str]) -> tuple[str, list[str], dict[str, str], str | None, str]:
    env_map: dict[str, str] = {}
    chdir: str | None = None
    wrapped = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if _ENV_RE.match(tok): k, _, v = tok.partition("="); env_map[k] = v; i += 1; continue
        raw = re.split(r"[/\\]", tok)[-1].casefold()
        head = raw[:-4] if raw.endswith(".exe") else raw
        if head not in _WRAPPERS:
            err = f"unwrapped wrapper target {head}" if (wrapped and head not in {"gh", "echo", "printf", "git", "sh", "bash", "dash", "zsh", "ksh", "ash", "cmd", "powershell", "pwsh", "eval"} and head not in _CD_CMDS) else ""
            return head, tokens[i + 1 :], env_map, chdir, err
        wrapped = True
        i += 1
        while i < len(tokens):
            arg = tokens[i]
            if arg == "--": i += 1; break
            if head == "env" and arg in {"-C", "--chdir", "-u", "--unset", "-S", "--split-string"}:
                if i + 1 >= len(tokens): return "", [], env_map, chdir, f"unreadable env {arg}"
                if arg in {"-C", "--chdir"}: chdir = tokens[i + 1]
                elif arg in {"-S", "--split-string"}:
                    payload = tokens[i + 1]
                    if _has_injection(payload) or _has_redir(payload) or len(_split_stmts(payload) or ()) != 1:
                        return "", [], env_map, chdir, "unsafe env -S payload"
                    nested = _tokenize(payload)
                    if nested is None: return "", [], env_map, chdir, "unreadable env -S payload"
                    tokens, i = [*nested, *tokens[i + 2 :]], 0; break
                i += 2; continue
            if head == "env" and arg.startswith("--split-string="):
                payload = arg[15:]
                if _has_injection(payload) or _has_redir(payload) or len(_split_stmts(payload) or ()) != 1:
                    return "", [], env_map, chdir, "unsafe env --split-string payload"
                nested = _tokenize(payload)
                if nested is None: return "", [], env_map, chdir, "unreadable env --split-string payload"
                tokens, i = [*nested, *tokens[i + 1 :]], 0; break
            if head == "env" and arg.startswith("--chdir="): chdir = arg[8:]; i += 1; continue
            if head == "env" and arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
                consumed = restarted = False
                for pos in range(1, len(arg)):
                    ch = arg[pos]
                    if ch in "CuS":
                        rest = arg[pos + 1 :]
                        if ch == "C":
                            chdir = rest or (tokens[i + 1] if i + 1 < len(tokens) else None)
                            if not chdir: return "", [], env_map, chdir, "unreadable env -C"
                            consumed = not rest
                        elif ch == "S":
                            payload = rest or (tokens[i + 1] if i + 1 < len(tokens) else "")
                            if _has_injection(payload) or _has_redir(payload) or len(_split_stmts(payload) or ()) != 1:
                                return "", [], env_map, chdir, "unsafe env -S payload"
                            nested = _tokenize(payload)
                            if nested is None: return "", [], env_map, chdir, "unreadable env -S payload"
                            tokens, i, restarted = [*nested, *tokens[i + (1 if rest else 2) :]], 0, True
                        else:
                            if not rest and i + 1 >= len(tokens): return "", [], env_map, chdir, "unreadable env -u"
                            consumed = not rest
                        break
                if restarted: break
                i += 2 if consumed else 1; continue
            if head == "exec" and arg == "-a":
                if i + 1 >= len(tokens): return "", [], env_map, chdir, "unreadable exec -a"
                i += 2; continue
            if head == "sudo" and arg in {"-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-D", "--chdir", "-U", "-C", "-T", "-R", "-r", "-t"}:
                if i + 1 >= len(tokens): return "", [], env_map, chdir, f"unreadable sudo {arg}"
                if arg in {"-D", "--chdir"}: chdir = tokens[i + 1]
                i += 2; continue
            if head == "time" and arg in {"-o", "--output", "-f", "--format"}:
                if i + 1 >= len(tokens): return "", [], env_map, chdir, f"unreadable time {arg}"
                i += 2; continue
            if head == "nice" and arg in {"-n", "--adjustment"}:
                if i + 1 >= len(tokens): return "", [], env_map, chdir, f"unreadable nice {arg}"
                i += 2; continue
            if head == "timeout" and arg in {"-k", "--kill-after", "-s", "--signal"}:
                if i + 1 >= len(tokens): return "", [], env_map, chdir, f"unreadable timeout {arg}"
                i += 2; continue
            if head == "timeout" and re.fullmatch(r"(?i)(?:[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?[smhd]?|inf(?:inity)?)", arg): i += 1; continue
            if arg.startswith("-") and arg != "-": i += 1; continue
            if _ENV_RE.match(arg): k, _, v = arg.partition("="); env_map[k] = v; i += 1; continue
            break
    return "", [], env_map, chdir, ("unreadable wrapper command" if wrapped else "")
def _inner_shell(head: str, args: list[str]) -> str | None:
    if head == "eval": return " ".join(args) if args else None
    if head in {"sh", "bash", "dash", "zsh", "ksh", "ash"}:
        saw_c, i = False, 0
        while i < len(args):
            t = args[i]
            if t == "--": i += 1; break
            if t in {"-o", "+o", "-O", "+O"}: i += 2; continue
            if t in {"-c", "--command"} or re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", t): saw_c = True; i += 1; continue
            if (t.startswith("-") or t.startswith("+")) and len(t) > 1: i += 1; continue
            break
        if saw_c: return args[i] if i < len(args) else ""
    if head == "cmd":
        for i, t in enumerate(args):
            if t.casefold() in {"/c", "/k"} and i + 1 < len(args): return args[i + 1] if i + 2 == len(args) else " ".join(args[i + 1 :])
    if head in {"powershell", "pwsh"}:
        for i, t in enumerate(args):
            if t.casefold() in {"-c", "-command"} and i + 1 < len(args): return args[i + 1] if i + 2 == len(args) else " ".join(args[i + 1 :])
    return None
def _parse_gh_merge(args: list[str]) -> dict[str, object] | None:
    i, pre_repo, pr_seen = 0, None, False
    while i < len(args):
        tok, nxt = args[i], (args[i + 1] if i + 1 < len(args) else None)
        if tok in {"-R", "--repo"}:
            if not nxt or nxt.startswith("-"): return {"error": "malformed --repo flag"}
            pre_repo = nxt; i += 2; continue
        if tok.startswith("--repo=") or (tok.startswith("-R") and len(tok) > 2):
            val = tok[7:] if tok.startswith("--repo=") else (tok[3:] if tok[2] == "=" else tok[2:])
            if not val or val.startswith("-"): return {"error": "malformed --repo flag"}
            pre_repo = val; i += 1; continue
        if tok in _GH_VAL and "=" not in tok: i += 2; continue
        if tok.startswith("-"): i += 1; continue
        if not pr_seen:
            if tok != "pr": return None
            pr_seen = True; i += 1; continue
        if tok != "merge": return None
        tail = args[i + 1 :]; break
    else: return None
    repo, target, pos = pre_repo, "", False
    has_sq = has_rb = has_ad = False
    j, n = 0, len(tail)
    while j < n:
        arg = tail[j]
        if arg == "--":
            if not pos and j + 1 < n: target = tail[j + 1]
            break
        if arg.startswith("--"):
            key, sep, val = arg.partition("=")
            if key == "--repo":
                v = val if sep else (tail[j + 1] if j + 1 < n else "")
                if not v or v.startswith("-"): return {"error": "malformed --repo flag"}
                repo = v
                if not sep: j += 1
            elif key == "--squash": has_sq = has_sq or _flag_on(sep, val)
            elif key == "--rebase": has_rb = has_rb or _flag_on(sep, val)
            elif key == "--admin": has_ad = has_ad or _flag_on(sep, val)
            elif key in _M_VAL and not sep:
                if j + 1 >= n: return {"error": f"missing value for {key}"}
                j += 1
        elif arg.startswith("-") and len(arg) > 1:
            body = arg[1:]
            for k, ch in enumerate(body):
                if ch == "s": has_sq = True
                elif ch == "r": has_rb = True
                elif ch in _M_SHORT_VAL:
                    raw = body[k + 1 :]
                    if not raw:
                        if j + 1 >= n: return {"error": f"missing value for -{ch}"}
                        val = tail[j + 1]; j += 1
                        if ch == "R":
                            if not val or val.startswith("-"): return {"error": "malformed -R flag"}
                            repo = val
                    elif ch == "R":
                        if raw == "=" or raw.startswith(("=-", "-")): return {"error": "malformed -R flag"}
                        repo = raw[1:] if raw.startswith("=") else raw
                    break
        elif not pos: target, pos = arg, True
        j += 1
    return {"target": target, "repo": repo, "has_squash": has_sq, "has_rebase": has_rb, "has_admin": has_ad, "error": ""}
def _origin_repo(cwd: Path) -> str:
    import shutil
    git = shutil.which("git")
    if not git: return ""
    try:
        done = subprocess.run([git, "-C", str(cwd), "remote", "get-url", "origin"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False)  # nosec B603
    except (OSError, subprocess.TimeoutExpired): return ""
    m = _ORIGIN_RE.fullmatch((done.stdout or "").strip()) if done.returncode == 0 else None
    return _valid_repo(m.group(1)) if m else ""
def _verify_issue_gh(owner: str, name: str, number: int, url: str) -> tuple[bool, str]:
    import shutil
    gh = shutil.which("gh")
    if not gh: return False, f"gh CLI unavailable to verify followup issue {url}."
    try:
        done = subprocess.run([gh, "api", f"repos/{owner}/{name}/issues/{number}"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False)  # nosec B603
    except (OSError, subprocess.TimeoutExpired): return False, f"followup issue unreachable: {url}."
    if done.returncode != 0: return False, f"followup issue unreachable: {url}."
    try: payload = json.loads(done.stdout or "")
    except json.JSONDecodeError: return False, f"followup issue response invalid JSON: {url}."
    if not isinstance(payload, Mapping) or "pull_request" in payload: return False, f"followup URL is not a GitHub issue: {url}."
    if str(payload.get("state") or "").casefold() != "open": return False, f"followup issue is not open: {url}."
    labels = {str(x.get("name") or "").casefold() for x in (payload.get("labels") or []) if isinstance(x, Mapping)}
    return (True, "") if "ci-followup" in labels else (False, f"followup issue missing ci-followup label: {url}.")
def validate_admin_receipt(doc: object, *, target_repo: str, target_pr: int | None = None, issue_verifier: Callable[[str, str, int, str], tuple[bool, str]] | None = None) -> str:
    clean = _valid_repo(target_repo)
    if not clean: return _DENY + "target repository could not be verified for --admin."
    if not isinstance(doc, Mapping): return _DENY + "admin receipt must be a JSON object."
    missing = [k for k in _REQUIRED if k not in doc]
    if missing: return _DENY + f"admin receipt missing required field(s): {', '.join(missing)}."
    rrepo = _valid_repo(doc.get("repo"))
    if not rrepo or rrepo.casefold() != clean.casefold(): return _DENY + f"admin receipt repo mismatch (expected {clean})."
    if "pr_number" in doc:
        prn = doc.get("pr_number")
        if type(prn) is not int or prn <= 0: return _DENY + "admin receipt pr_number must be a positive integer."
        if target_pr is not None and prn != target_pr: return _DENY + f"admin receipt pr_number mismatch (expected {target_pr})."
    rr, cr, p1 = doc.get("review_rounds"), doc.get("ci_rounds"), doc.get("p1_failures")
    if type(rr) is not int or not (1 <= rr <= 2): return _DENY + "admin receipt requires integer review_rounds in 1..2."
    if type(cr) is not int or cr < 2: return _DENY + "admin receipt requires integer ci_rounds >= 2."
    if type(p1) is not int or p1 != 0: return _DENY + "admin receipt requires integer p1_failures == 0."
    issues = doc.get("followup_issues")
    if not isinstance(issues, list) or not issues: return _DENY + "admin receipt requires non-empty followup_issues list."
    verifier, seen = (_verify_issue_gh if issue_verifier is None else issue_verifier), set()
    for raw_url in issues:
        parsed = _parse_github_url(raw_url, _ISSUE_PATH_RE)
        if parsed is None: return _DENY + "admin receipt followup issue URL must be HTTPS on github.com."
        urepo, inum = parsed
        if urepo.casefold() != clean.casefold(): return _DENY + f"admin receipt followup issue repo mismatch: {raw_url}."
        canon = str(raw_url)
        if canon in seen: continue
        seen.add(canon)
        owner, name = urepo.split("/", 1)
        try: ok, detail = verifier(owner, name, inum, canon)
        except Exception: return _DENY + f"followup issue verification failed: {canon}."
        if not ok: return _DENY + (detail or f"followup issue unreachable: {canon}.")
    return ""
def validate_admin_receipt_file(path: Path, *, target_repo: str, target_pr: int | None = None, issue_verifier: Callable[[str, str, int, str], tuple[bool, str]] | None = None) -> str:
    cand = Path(path)
    if not os.path.lexists(cand): return _DENY + f"--admin requires verified receipt at {cand.name}."
    try: lst = os.lstat(cand)
    except OSError: return _DENY + "admin receipt could not be stated."
    if stat.S_ISLNK(lst.st_mode): return _DENY + "admin receipt path must not be a symlink."
    if cand.parent.name == ".chaos-engine-state" and cand.parent.is_symlink(): return _DENY + "admin receipt directory must not be a symlink."
    try: fd = os.open(cand, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError: return _DENY + "admin receipt could not be opened safely (possible symlink)."
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not (0 < st.st_size <= MAX_RECEIPT_BYTES): return _DENY + "admin receipt must be a non-empty regular file <= 64 KiB."
        raw = os.read(fd, MAX_RECEIPT_BYTES + 1)
    finally: os.close(fd)
    if len(raw) > MAX_RECEIPT_BYTES: return _DENY + "admin receipt exceeds size limit."
    try: doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup, parse_constant=_no_const)
    except (UnicodeError, json.JSONDecodeError, ValueError): return _DENY + "admin receipt is malformed JSON."
    return validate_admin_receipt(doc, target_repo=target_repo, target_pr=target_pr, issue_verifier=issue_verifier)
def _resolve_receipt_path(cwd: Path, env_map: Mapping[str, str], explicit: Path | None) -> tuple[Path | None, str]:
    if explicit is not None: return Path(explicit), ""
    for raw in (env_map.get(RECEIPT_ENV_VAR), os.environ.get(RECEIPT_ENV_VAR, "").strip()):
        if raw:
            if _UNSAFE_VAL_RE.search(raw): return None, _DENY + "unsafe CHAOS_ENGINE_ADMIN_RECEIPT path."
            p = Path(raw)
            return (p if p.is_absolute() else cwd / p), ""
        if raw == "" and RECEIPT_ENV_VAR in env_map: return None, _DENY + "empty CHAOS_ENGINE_ADMIN_RECEIPT path."
    state_env = os.environ.get("CHAOS_ENGINE_STATE_DIR", "").strip()
    return (Path(state_env) if state_env else cwd / ".chaos-engine-state") / ADMIN_RECEIPT_FILENAME, ""
def _strip_line_continuations(cmd: str) -> str:
    if "\\" not in cmd or "\n" not in cmd:
        return cmd
    out: list[str] = []
    q, i, n = "", 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if q == "'":
            out.append(ch)
            if ch == "'": q = ""
            i += 1; continue
        if ch == "\\":
            if i + 1 < n and cmd[i + 1] == "\n":
                i += 2; continue
            if i + 2 < n and cmd[i + 1] == "\r" and cmd[i + 2] == "\n":
                i += 3; continue
            if i + 1 < n:
                out.append(ch); out.append(cmd[i + 1]); i += 2; continue
        if ch == '"':
            q = "" if q == '"' else '"'
        elif ch == "'" and not q:
            q = "'"
        out.append(ch); i += 1
    return "".join(out)
def _unescape_backtick(body: str) -> str:
    if "\\" not in body:
        return body
    out: list[str] = []
    i, n = 0, len(body)
    while i < n:
        if body[i] == "\\" and i + 1 < n and body[i + 1] in "\\`$":
            out.append(body[i + 1]); i += 2; continue
        out.append(body[i]); i += 1
    return "".join(out)
def _extract_substs(cmd: str) -> list[str]:
    found: list[str] = []
    q, i, n = "", 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if q == "'":
            if ch == "'": q = ""
            i += 1; continue
        if ch == "\\" and i + 1 < n and os.name != "nt": i += 2; continue
        if ch == '"': q = "" if q == '"' else '"'; i += 1; continue
        if ch == "'" and not q: q = "'"; i += 1; continue
        if (ch == "$" and i + 1 < n and cmd[i + 1] == "(") or (not q and ch in "<>" and i + 1 < n and cmd[i + 1] == "("):
            j, dp, iq = i + 2, 1, ""
            while j < n and dp > 0:
                c = cmd[j]
                if iq == "'":
                    if c == "'": iq = ""
                elif c == "\\" and j + 1 < n and os.name != "nt": j += 2; continue
                elif c == '"': iq = "" if iq == '"' else '"'
                elif c == "'" and not iq: iq = "'"
                elif not iq:
                    if c == "#" and (j == i + 2 or cmd[j - 1] in " \t\r\n;|&(){}"):
                        while j < n and cmd[j] != "\n": j += 1
                        continue
                    if c == "(": dp += 1
                    elif c == ")": dp -= 1
                j += 1
            if dp == 0:
                found.append(cmd[i + 2 : j - 1]); i = j; continue
            found.append(cmd[i + 2 :]); break
        if ch == "`":
            j = i + 1
            while j < n:
                if cmd[j] == "\\" and j + 1 < n and os.name != "nt": j += 2; continue
                if cmd[j] == "`": break
                j += 1
            if j < n:
                found.append(_unescape_backtick(cmd[i + 1 : j])); i = j + 1; continue
            found.append(_unescape_backtick(cmd[i + 1 :])); break
        i += 1
    return found
_GH_ENV_PREFIX = r"(?:[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"$`]*\"|'[^']*'|[^\s;|&$`<>\"']+)\s+)*"
_GH_HEREDOC_TAIL_RE = re.compile(r"^<<(?P<dash>-?)[ \t]*(?:'(?P<d1>[A-Za-z0-9_.-]+)'|\"(?P<d2>[A-Za-z0-9_.-]+)\"|\\(?P<d3>[A-Za-z0-9_.-]+))[ \t]*$")
def _match_inert_bodyfile(bare_line: str) -> tuple[str, bool] | None:
    if "\r" in bare_line: return None
    pos = bare_line.rfind("<<")
    if pos < 0: return None
    m = _GH_HEREDOC_TAIL_RE.match(bare_line[pos:])
    if not m: return None
    prefix = bare_line[:pos].rstrip(" \t")
    if not prefix or not _line_keeps_top_level(prefix): return None
    mask = _unquoted_mask(prefix)
    if any(mask[idx] and ch in ";|&$`<>#()" for idx, ch in enumerate(prefix)): return None
    toks = _tokenize(prefix)
    if not toks: return None
    i = 0
    while i < len(toks) and _ENV_RE.match(toks[i]): i += 1
    if i >= len(toks) or re.split(r"[/\\]", toks[i])[-1].casefold() not in {"gh", "gh.exe"}: return None
    i += 1
    while i < len(toks):
        tok = toks[i]
        if tok in {"-R", "--repo", "-h", "-H", "--hostname"}: i += 2; continue
        if tok.startswith(("--repo=", "-R", "--hostname=", "-H")): i += 1; continue
        if tok.startswith("-"): return None
        break
    if i + 1 >= len(toks) or toks[i].casefold() not in {"pr", "issue"} or toks[i + 1].casefold() not in {"create", "edit", "comment"}: return None
    rest = toks[i + 2 :]
    if not any((tok in {"--body-file", "-F"} and k + 1 < len(rest) and rest[k + 1] == "-") or tok in {"--body-file=-", "-F-", "-F=-"} for k, tok in enumerate(rest)): return None
    return (m.group("d1") or m.group("d2") or m.group("d3"), bool(m.group("dash")))
_GH_CAT_OPEN_RE = re.compile(r'(?:^|[ \t])(?:--body|-b)(?:=|[ \t]+)"\$\(cat[ \t]+$', re.I)
def _match_inert_cat_body(bare_line: str) -> tuple[str, bool] | None:
    if "\r" in bare_line: return None
    pos = bare_line.rfind("<<")
    if pos < 0: return None
    m = _GH_HEREDOC_TAIL_RE.match(bare_line[pos:])
    if not m: return None
    mc = _GH_CAT_OPEN_RE.search(bare_line[:pos])
    if not mc: return None
    prefix = bare_line[: mc.start()].rstrip(" \t")
    if not prefix or not _line_keeps_top_level(prefix): return None
    mask = _unquoted_mask(prefix)
    if any(mask[idx] and ch in ";|&$`<>#()" for idx, ch in enumerate(prefix)): return None
    toks = _tokenize(prefix)
    if not toks: return None
    i = 0
    while i < len(toks) and _ENV_RE.match(toks[i]): i += 1
    if i >= len(toks) or re.split(r"[/\\]", toks[i])[-1].casefold() not in {"gh", "gh.exe"}: return None
    i += 1
    while i < len(toks):
        tok = toks[i]
        if tok in {"-R", "--repo", "-h", "-H", "--hostname"}: i += 2; continue
        if tok.startswith(("--repo=", "-R", "--hostname=", "-H")): i += 1; continue
        if tok.startswith("-"): return None
        break
    if i + 1 >= len(toks) or toks[i].casefold() not in {"pr", "issue"} or toks[i + 1].casefold() not in {"create", "edit", "comment"}: return None
    return (m.group("d1") or m.group("d2") or m.group("d3"), bool(m.group("dash")))
_GH_BODY_HINT_RE = re.compile(r"^\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*gh(?:\.exe)?\s+(?:(?:-R|--repo)(?:=|\s+)\S+\s+)*(pr|issue)\s+(create|edit)\b", re.I)
def _split_posix_lines(cmd: str) -> list[str]:
    """Split strictly on \\r\\n or \\n (never Unicode line separators)."""
    out: list[str] = []
    start, i, n = 0, 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if ch == "\n":
            out.append(cmd[start : i + 1]); start = i + 1
        elif ch == "\r" and i + 1 < n and cmd[i + 1] == "\n":
            out.append(cmd[start : i + 2]); i += 1; start = i + 1
        i += 1
    if start < n: out.append(cmd[start:])
    return out
def _strip_posix_eol(line: str) -> str:
    if line.endswith("\r\n"): return line[:-2]
    return line[:-1] if line.endswith("\n") else line
def _line_keeps_top_level(bare: str) -> bool:
    """Return True iff an unstripped line leaves shell at clean top-level (fail closed)."""
    if "\r" in bare: return False
    quote, paren, i, n = "", 0, 0, len(bare)
    while i < n:
        ch = bare[i]
        if quote == "'":
            if ch == "'": quote = ""
        elif ch == "\\" and os.name != "nt":
            if i + 1 >= n: return False
            i += 2; continue
        elif quote == '"':
            if ch == '"': quote = ""
            elif ch == "`" or (ch == "$" and i + 1 < n and bare[i + 1] == "("): return False
        else:
            if ch == "#" and (i == 0 or bare[i - 1].isspace() or bare[i - 1] in ";|&()"): break
            if (ch == "<" and i + 1 < n and bare[i + 1] == "<") or (ch == "$" and i + 1 < n and bare[i + 1] == "'") or ch == "`": return False
            if ch in {"'", '"'}: quote = ch
            elif ch == "(": paren += 1
            elif ch == ")":
                paren -= 1
                if paren < 0: return False
        i += 1
    return not quote and paren == 0
def _strip_inert_heredocs(cmd: str) -> str:
    """Strip ONLY strictly allowlisted top-level inert gh --body-file / --body "$(cat <<'EOF'...)" heredocs."""
    if "<<" not in cmd or "\n" not in cmd: return cmd
    lines = _split_posix_lines(cmd)
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        bare_line = _strip_posix_eol(line)
        bf = _match_inert_bodyfile(bare_line)
        cb = None if bf else _match_inert_cat_body(bare_line)
        if not bf and not cb:
            if not _line_keeps_top_level(bare_line):
                out.extend(lines[i:])
                break
            out.append(line)
            i += 1
            continue
        delim, strip_tabs = bf if bf else cb
        is_cat_form = cb is not None
        # Find exact closing delimiter line; restore untouched if unclosed (fail closed).
        j = i + 1
        close_idx = -1
        while j < n:
            cand = _strip_posix_eol(lines[j])
            if "\r" in cand:
                close_idx = -1
                break
            if (cand.lstrip("\t") if strip_tabs else cand) == delim:
                close_idx = j
                break
            j += 1
        if close_idx == -1:
            out.extend(lines[i:])
            break
        after = close_idx + 1
        if is_cat_form:
            # Verify immediately following line only closes `)"` (no chained shell commands on closer).
            if after >= n or "\r" in _strip_posix_eol(lines[after]) or not re.fullmatch(r'\s*\)"\s*', _strip_posix_eol(lines[after])):
                out.extend(lines[i : close_idx + 1])
                i = close_idx + 1
                continue
        out.append(line)
        for k in range(i + 1, close_idx):
            out.append("\r\n" if lines[k].endswith("\r\n") else ("\n" if lines[k].endswith("\n") else ""))
        out.append(lines[close_idx])
        if is_cat_form:
            out.append(lines[after])
            i = after + 1
        else:
            i = after
    return "".join(out)
def _gh_injected_merge_risk(args: list[str], seg: str) -> bool:
    if _WORD_MERGE_RE.search(seg):
        return True
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in _GH_VAL and "=" not in tok: i += 2; continue
        if tok.startswith("-"): i += 1; continue
        if "$" in tok or "`" in tok:
            return True
        if tok == "pr":
            rest = args[i + 1 :]
            j = 0
            while j < len(rest) and rest[j].startswith("-"):
                if "$" in rest[j] or "`" in rest[j]:
                    return True
                if rest[j] in _GH_VAL and "=" not in rest[j]:
                    if j + 1 < len(rest) and ("$" in rest[j + 1] or "`" in rest[j + 1]):
                        return True
                    j += 2
                else:
                    j += 1
            if j >= len(rest):
                return False
            subcmd = rest[j]
            if "$" in subcmd or "`" in subcmd:
                return True
            return subcmd == "merge" and any(("$" in a or "`" in a) for a in rest[j + 1 :])
        return False
    return False
def _check_cmd_ex(cmd: str, cwd: Path, *, receipt_path: Path | None, issue_verifier, repo_resolver, depth: int = 0) -> tuple[str, bool, bool]:
    if depth > 4: return _DENY + "excessive shell nesting around gh pr merge.", False, False
    cmd_norm = _strip_line_continuations(cmd)
    cmd_scan = _strip_inert_heredocs(cmd_norm)
    cleaned = _strip_safe_redirs(cmd_scan)
    parts = _split_stmts(cleaned)
    if parts is None: return ((_DENY + "unreadable/unterminated gh pr merge command.") if _MERGE_HINT_RE.search(cmd_scan) else ""), False, False
    injected = _has_injection(cleaned)
    eff, other, found_ad, found_m, bad_sep = cwd, False, False, False, False
    for sub in _extract_substs(cleaned):
        sub_reason, sub_ad, sub_m = _check_cmd_ex(sub, cwd, receipt_path=receipt_path, issue_verifier=issue_verifier, repo_resolver=repo_resolver, depth=depth + 1)
        if sub_reason: return sub_reason, sub_ad, sub_m
        if sub_ad: found_ad = True
        if sub_m: found_m = True
    for sep, seg in parts:
        if sep in {"|", "&", ";", "||"}: bad_sep = True
        seg_injected = _has_injection(seg)
        if seg_injected and _MERGE_HINT_RE.search(seg):
            if (bm := _GH_BODY_HINT_RE.search(seg)):
                return f"ChaosEngine refused gh {bm.group(1).lower()} {bm.group(2).lower()}: shell substitution in --body blocked; pass --body-file <path> instead.", False, False
            return _DENY + "shell injection blocked around gh pr merge.", False, False
        toks = _tokenize(seg)
        if toks is None:
            if _WORD_GH_RE.search(seg) and _WORD_MERGE_RE.search(seg): return _DENY + "unreadable gh pr merge command.", False, False
            other = True; continue
        if not toks: continue
        head, args, env_map, chdir, err = _unwrap_cmd(toks)
        if seg_injected and (
            (("$" in head or "`" in head) and _WORD_MERGE_RE.search(seg))
            or (head == "gh" and _gh_injected_merge_risk(args, seg))
        ):
            return _DENY + "shell injection blocked around gh pr merge.", False, False
        if head in _CD_CMDS and len(args) == 1 and not found_ad and not _UNSAFE_VAL_RE.search(args[0]) and "(" not in args[0] and ")" not in args[0]:
            td = Path(args[0]); eff = td if td.is_absolute() else (eff / td); continue
        inner = _inner_shell(head, args)
        if inner is not None:
            scwd = (Path(chdir) if Path(chdir).is_absolute() else (eff / chdir)) if chdir else eff
            reason, sub_ad, sub_m = _check_cmd_ex(inner, scwd, receipt_path=receipt_path, issue_verifier=issue_verifier, repo_resolver=repo_resolver, depth=depth + 1)
            if reason: return reason, sub_ad, sub_m
            if sub_ad: found_ad = True
            if sub_m: found_m = True
            if not sub_ad: other = True
            continue
        if err and _MERGE_HINT_RE.search(seg): return _DENY + err + ".", False, False
        if head != "gh" or (parsed := _parse_gh_merge(args)) is None: other = True; continue
        found_m = True
        if parsed["error"]: return _DENY + str(parsed["error"]) + ".", False, True
        if parsed["has_squash"]: return _DENY + "--squash is forbidden; use --merge (or merge queue with no strategy flag).", False, True
        if parsed["has_rebase"]: return _DENY + "--rebase is forbidden; use --merge (or merge queue with no strategy flag).", False, True
        if not parsed["has_admin"]: continue
        found_ad = True
        if injected or _has_redir(cleaned): return _DENY + "shell injection or redirection blocked with --admin.", True, True
        scwd = (Path(chdir) if Path(chdir).is_absolute() else (eff / chdir)) if chdir else eff
        flag_repo, target, url_info, target_pr = parsed["repo"], str(parsed["target"] or ""), None, None
        if target.startswith(("http://", "https://")) or "://" in target:
            url_info = _parse_github_url(target, _PR_PATH_RE)
            if url_info is None: return _DENY + "untrusted or malformed PR URL with --admin.", True, True
            target_pr = url_info[1]
        elif target.isdigit(): target_pr = int(target)
        if flag_repo is not None:
            clean_flag = _valid_repo(flag_repo)
            if not clean_flag: return _DENY + "malformed target repo with --admin.", True, True
            if url_info and url_info[0].casefold() != clean_flag.casefold(): return _DENY + "PR URL repo does not match --repo flag.", True, True
            target_repo = clean_flag
        elif url_info: target_repo = url_info[0]
        else: target_repo = _valid_repo((_origin_repo if repo_resolver is None else repo_resolver)(scwd))
        if not target_repo: return _DENY + "target repository could not be verified for --admin.", True, True
        rpath, path_err = _resolve_receipt_path(scwd, env_map, receipt_path)
        if path_err or rpath is None: return path_err or (_DENY + "admin receipt path unavailable."), True, True
        err_msg = validate_admin_receipt_file(rpath, target_repo=target_repo, target_pr=target_pr, issue_verifier=issue_verifier)
        if err_msg: return err_msg, True, True
    if found_ad and (injected or _has_redir(cleaned)): return _DENY + "shell injection or redirection blocked with --admin.", True, True
    if found_ad and (other or bad_sep): return _DENY + "--admin cannot be chained or piped with other shell commands.", True, True
    return (_DENY + "shell injection blocked around gh pr merge." if found_m and injected else ""), found_ad, found_m
def _check_cmd(cmd: str, cwd: Path, *, receipt_path: Path | None, issue_verifier, repo_resolver, depth: int = 0) -> str:
    return _check_cmd_ex(cmd, cwd, receipt_path=receipt_path, issue_verifier=issue_verifier, repo_resolver=repo_resolver, depth=depth)[0]
def admin_merge_block(commands: tuple[str, ...], cwd: Path | None = None, *, receipt_path: Path | None = None, issue_verifier: Callable[[str, str, int, str], tuple[bool, str]] | None = None, repo_resolver: Callable[[Path], str] | None = None) -> str:
    base = Path(cwd) if cwd is not None else Path.cwd()
    for cmd in commands:
        if isinstance(cmd, str) and cmd and (reason := _check_cmd(cmd, base, receipt_path=receipt_path, issue_verifier=issue_verifier, repo_resolver=repo_resolver)):
            return reason
    return ""
