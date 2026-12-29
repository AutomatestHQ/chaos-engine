"""Pure-stdlib anti-bypass target and inline-Python safety checks."""
from __future__ import annotations
import ast as _ast
import os
import re
from pathlib import Path
_G: dict = {}
_ANTI_BYPASS_SUBSTRINGS = (
    "hooks.disabled", "user-receipt.json", "chaos-engine-user.json", "chaos-engine.json",
    "identity-policy.json", ".opencode/plugins", ".chaos-engine/hooks/", "harness/hooks/",
    "plugins/chaos-engine/hooks/", ".cursor/hooks.json", ".grok/hooks/", ".claude/settings.json",
    ".codex/hooks.json", ".gemini/settings.json", ".gemini/config/hooks.json",
    ".copilot/hooks/", ".github/hooks/chaos-engine.json", ".agents/hooks.json",
    ".chaos-engine-state/architect-intake", ".chaos-engine-state/reflection",
    ".upgrade-approved", ".patch-streak.json", ".liveness.json", ".liveness.lock",
    ".stall-alerts.json", ".stall-alerts.lock", ".chaos-engine-state/sessions",
)
_ANTI_BYPASS_PATTERNS = (
    re.compile(r"(?:^|[\s\"'=/\\])hooks\.json\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'=/\\])(?:\.chaos-engine/hooks/|harness/hooks/|plugins/chaos-engine/hooks/|hooks/)?(?:guard|launch)\.py\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'=/\\])(?:\.chaos-engine/hooks/|harness/hooks/|plugins/chaos-engine/hooks/|hooks/)?launch\.js\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'/\\])(?:\.claude|\.gemini(?:/config)?)/settings\.json\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'/\\])(?:\.opencode/plugins/[^/\s\"']+|chaos-engine)/index\.js\b", re.IGNORECASE),
    re.compile(r"(?:^|[\s\"'/\\])(?:\.?chaos-engine|share/chaos-engine|local/chaos-engine)/payload/", re.IGNORECASE),
)
_PROTECTED_MARKERS = (
    "hooks.disabled", "user-receipt.json", "identity-policy.json", "/.cursor/hooks.json",
    "/.grok/hooks/", "/.claude/settings.json", "/.codex/hooks.json", "/.gemini/settings.json",
    "/.gemini/config/hooks.json", "/.copilot/hooks/", "/.github/hooks/chaos-engine.json",
    "/.opencode/plugins/", "/.config/opencode/plugins/chaos-engine", "/.agents/hooks.json",
    "/.chaos-engine/hooks/", "/.chaos-engine-state/architect-intake",
    "/.chaos-engine-state/reflection", ".upgrade-approved", ".patch-streak.json", ".liveness.json", ".liveness.lock",
    ".stall-alerts.json", ".stall-alerts.lock", "/.chaos-engine-state/sessions",
)
_SAFE_TRACKED_PY_ATTRS = frozenset({
    "write", "writelines", "write_text", "write_bytes", "mkdir", "makedirs", "touch", "open",
})
_ANTI_BYPASS_SAFE_DATA_HEADS = frozenset({"cat", "gh", "git"})
_PY_HEREDOC_HEAD_RE = re.compile(
    r"^(?:[\w./\\-]*[pP][yY][tT][hH][oO][nN](?:3(?:\.\d+)?)?(?:\s+-[BbEdEiIOqsSuvx]+)*|[\w./\\-]*\b[pP][yY](?:\s+-3(?:\.\d+)?)?(?:\s+-[BbEdEiIOqsSuvx]+)*)(?:\s+-)?$"
)
def _unbalanced_group(text: str, flags: list[bool]) -> bool:
    p = b = 0
    for i, ch in enumerate(text):
        if i >= len(flags) or not flags[i]:
            continue
        if ch == "(": p += 1
        elif ch == ")": p -= 1
        elif ch == "{": b += 1
        elif ch == "}": b -= 1
    return p > 0 or b > 0
def _shell_depth_issue(text: str, *, mode: str) -> bool:
    q, i, n, p, b, bt = "", 0, len(text), 0, 0, 0
    while i < n:
        c = text[i]
        if q == "'":
            if c == "'": q = ""
            i += 1; continue
        if q == '"':
            if c == "\\" and i + 1 < n: i += 2; continue
            if c == '"': q = ""
            elif text[i:i+2] == "$(" and mode == "prev": return True
            elif c == "`" and mode == "prev": return True
            i += 1; continue
        if c == "\\" and i + 1 < n: i += 2; continue
        if c in "'\"": q = c; i += 1; continue
        if c == "#" and (i == 0 or text[i-1] in " \t\r\n;|&(){}"):
            while i < n and text[i] != "\n": i += 1
            continue
        if text[i:i+2] in {"$(", "<(", ">("}: p += 1; i += 2; continue
        if c == "`": bt ^= 1; i += 1; continue
        if c == "(": p += 1
        elif c == ")":
            p -= 1
            if mode == "rest" and p < 0: return True
        elif c == "{": b += 1
        elif c == "}":
            b -= 1
            if mode == "rest" and b < 0: return True
        i += 1
    return bool(q or bt or p > 0 or b > 0) if mode == "prev" else bool(p < 0 or b < 0)
def _is_readonly_python_heredoc(
    logical_opener: str, match: re.Match[str], pipe_langs: list[str], body_lines: list[str],
    next_line: str = "", prev_text: str = "", rest_text: str = "",
) -> bool:
    if pipe_langs or not match.group("quote"):
        return False
    if (prev_text and _shell_depth_issue(prev_text, mode="prev")) or (rest_text and _shell_depth_issue(rest_text, mode="rest")):
        return False
    sl = _G["_policy"]("shell_lex")
    before = logical_opener[: match.start()]
    after = logical_opener[match.end() :]
    if sl.has_command_substitution(before) or "$(" in before or "`" in before or "<(" in before or ">(" in before:
        return False
    b_flags = _G["_unquoted_shell_spans"](before)
    if _unbalanced_group(before, b_flags):
        return False
    last_sep = 0
    for sm in re.finditer(r"(?:\$\(|&&|\|\||\|&|[;&(\{|])", before):
        if sm.start() < len(b_flags) and b_flags[sm.start()]:
            last_sep = sm.end()
    stmt_before = before[last_sep:].strip()
    after_clean = sl.strip_safe_null_redirections(after)
    a_flags = _G["_unquoted_shell_spans"](after_clean)
    stmt_after = after_clean
    for sm in re.finditer(r"(?:&&|\|\||\|&|[;&\)\|])", after_clean):
        if sm.start() < len(a_flags) and a_flags[sm.start()]:
            if sm.group(0) in {"|", "|&", ")"}:
                return False
            stmt_after = after_clean[: sm.start()]
            break
    if re.match(r"^[|}]|^\)", next_line.lstrip()):
        return False
    stmt_after = re.sub(r"(?:^|\s)#.*$", "", stmt_after).strip()
    if stmt_after or sl.has_command_substitution(stmt_before):
        return False
    if "}" in sl.strip_shell_quotes(after_clean) or ")" in sl.strip_shell_quotes(after_clean):
        return False
    if not _PY_HEREDOC_HEAD_RE.fullmatch(sl.strip_safe_null_redirections(stmt_before).strip()):
        return False
    pa = _G["_prompt_ast"]()
    return bool(body_lines) and pa.inline_python_is_readonly("\n".join(body_lines))
def _normalize_cmd_paths(cmd: str) -> str:
    import posixpath
    slash = cmd.replace("\\", "/")
    parts = []
    for tok in re.split(r"(\s+|[\"'=;,<>|&()])", slash):
        if "/" in tok and not re.match(r"^[A-Za-z]+://", tok):
            norm = posixpath.normpath(tok)
            parts.append(norm.rstrip("/") if len(norm) > 1 else norm)
        else:
            parts.append(tok)
    return "".join(parts)
def match_anti_bypass_marker(cmd: str, *, cwd: Path | None = None) -> str:
    deq = re.sub(r'""|\'\'', "", cmd)
    norm_cmd = _normalize_cmd_paths(deq)
    low = norm_cmd.casefold()
    raw_low = deq.replace("\\", "/").casefold()
    for marker in _ANTI_BYPASS_SUBSTRINGS:
        if marker in low or marker in raw_low:
            return marker
    if cwd is not None:
        cwd_norm = str(cwd).replace("\\", "/").rstrip("/").casefold()
        for marker in ("/.chaos-engine-state/architect-intake", "/.chaos-engine-state/reflection", "/.chaos-engine-state/sessions"):
            if cwd_norm == marker or cwd_norm.endswith(marker) or f"{marker}/" in cwd_norm:
                return marker.lstrip("/")
    for pattern in _ANTI_BYPASS_PATTERNS:
        m = pattern.search(norm_cmd) or pattern.search(deq)
        if m:
            return m.group(0).lstrip(" \t\"'=/\\")
    return ""
def _fold_ast_str(node: _ast.AST) -> str | None:
    if isinstance(node, _ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Add):
        left, right = _fold_ast_str(node.left), _fold_ast_str(node.right)
        if left is not None and right is not None:
            return left + right
    return None
def inline_python_anti_bypass_safe(raw_seg: str, cwd: Path, data_dir: str, state_dir: str, protected_markers: tuple[str, ...]) -> bool:
    """True when inline python3 -c AST resolves all mutating targets outside protected paths."""
    sl = _G["_policy"]("shell_lex")
    if sl.has_command_substitution(raw_seg):
        return False
    cleaned_seg = sl.strip_safe_null_redirections(raw_seg)
    if sl._UNQUOTED_REDIRECT_RE.search(sl.strip_shell_quotes(cleaned_seg)):
        return False
    pa = _G["_prompt_ast"]()
    code = pa.extract_inline_python_code(cleaned_seg)
    if not code:
        return False
    try:
        tree = _ast.parse(code)
    except (SyntaxError, ValueError, TypeError):
        return False
    disallowed_attrs = pa._PY_MUTATING_ATTRS - _SAFE_TRACKED_PY_ATTRS
    call_funcs = {node.func for node in _ast.walk(tree) if isinstance(node, _ast.Call)}
    for node in _ast.walk(tree):
        if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Add):
            folded = _fold_ast_str(node)
            if folded and match_anti_bypass_marker(folded):
                return False
        if isinstance(node, _ast.Import):
            if any(str(a.name or "") not in pa._PY_ALLOWED_IMPORTS for a in node.names):
                return False
        elif isinstance(node, _ast.ImportFrom):
            allowed_exports = pa._PY_ALLOWED_FROM_EXPORTS.get(str(node.module or ""))
            if node.level != 0 or not allowed_exports or any(a.name == "*" or a.name not in allowed_exports for a in node.names):
                return False
        elif isinstance(node, _ast.Name):
            if node.id in pa._PY_BANNED_NAMES or (node.id == "open" and node not in call_funcs):
                return False
        elif isinstance(node, _ast.Attribute):
            if node.attr.startswith("_") or node.attr in disallowed_attrs or (node.attr in _SAFE_TRACKED_PY_ATTRS and node not in call_funcs):
                return False
        elif isinstance(node, _ast.Call) and not isinstance(node.func, (_ast.Name, _ast.Attribute)):
            return False
    dg = _G["_delegation_module"]()
    targets = dg._ast_mutating_paths(code) if dg is not None and hasattr(dg, "_ast_mutating_paths") else None
    if targets is None:
        return False
    for raw_p in targets:
        if match_anti_bypass_marker(raw_p):
            return False
        try:
            p = Path(os.path.expanduser(raw_p))
            abs_p = str((p if p.is_absolute() else (cwd / p)).resolve()).replace("\\", "/").casefold()
        except OSError:
            return False
        if abs_p == data_dir or abs_p.startswith(data_dir + "/") or (state_dir and abs_p == f"{state_dir}/identity-policy.json") or any(m in abs_p for m in protected_markers):
            return False
    return True
def strip_data_heredocs_for_anti_bypass(command: str) -> str:
    """Strip quoted non-code data/markdown heredoc bodies (keeping shell/python/node heredocs)."""
    if "<<" not in command or ("\n" not in command and "\r" not in command):
        return command
    sl = _G["_policy"]("shell_lex")
    lines, out, index = command.splitlines(), [], 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        match = _G["_unquoted_heredoc_match"](line, _G["_DESTRUCTIVE_HEREDOC_OP"])
        if match is None or not match.group("quote"):
            index += 1
            continue
        start_idx = index
        while start_idx > 0 and sl.has_line_continuation(lines[start_idx - 1]):
            start_idx -= 1
        end_idx = index
        while sl.has_line_continuation(lines[end_idx]) and end_idx + 1 < len(lines):
            end_idx += 1
            out.append(lines[end_idx])
        logical_opener = " ".join([ln.rstrip()[:-1] for ln in lines[start_idx:end_idx]] + [lines[end_idx]]) if start_idx < end_idx else line
        lang, pipe_langs, redirect_targets = _G["_heredoc_opener_targets"](logical_opener)
        keep_body = True
        if lang in _ANTI_BYPASS_SAFE_DATA_HEADS:
            keep_body = bool(pipe_langs) or any(cand.casefold().endswith(_G["_SCRIPT_REDIRECT_EXTS"]) for cand in redirect_targets)
        is_py_cand = lang == "py" or lang == "python" or re.fullmatch(r"python3(?:\.\d+)?", lang) is not None
        delim = match.group("delim")
        tab_strip = match.group(0).lstrip().startswith("<<-")
        index = end_idx + 1
        body_lines: list[str] = []
        closed = False
        while index < len(lines):
            body_line = lines[index]
            cand_line = body_line.lstrip("\t") if tab_strip else body_line
            if (cand_line == delim) if is_py_cand else (body_line.strip() == delim):
                next_ln = next((lines[k] for k in range(index + 1, len(lines)) if lines[k].strip()), "")
                if is_py_cand and _is_readonly_python_heredoc(
                    logical_opener, match, pipe_langs, body_lines, next_ln,
                    "\n".join(lines[:start_idx]), "\n".join(lines[index + 1:]),
                ):
                    pass
                elif keep_body:
                    out.extend(body_lines)
                out.append(body_line)
                closed = True
                index += 1
                break
            body_lines.append(body_line)
            index += 1
        if not closed:
            out.extend(body_lines)
    return "\n".join(out)
def anti_bypass_target_reason(tool_name: str, tool_input: object, raw_commands: tuple[str, ...], cwd: Path, session_id: str = "", *, record_reads: bool = True) -> str:
    if _G["_is_exempt_shell"](tool_name, tool_input):
        return ""
    data_dir = str(_G["_harness_user_data_dir"]().resolve()).replace("\\", "/").rstrip("/").casefold()
    si_mod = _G["_identity_runtime_mod"]("session_identity")
    state_dir = str(si_mod.default_state_dir(os.environ).resolve()).replace("\\", "/").rstrip("/").casefold() if si_mod is not None else ""
    _ssg_p = _G["_HOOKS_DIR_G04"] / "_secret_sandbox_guard.py"
    _ssg = _G["_ce_load_optional"]("_ce_secret_sandbox_guard", _ssg_p)  # Governance-Approved: #1019
    if _ssg is None and _ssg_p.is_file():
        return "Secret/sandbox guard failed to load (fail-closed); repair _secret_sandbox_guard.py."
    if _ssg is not None and (sr := _ssg.indirect_secret_read_reason(tool_name, tool_input, raw_commands)):
        return sr
    if isinstance(tool_input, dict):
        try:
            payload = _G["_kernel"].extract_file_payload(tool_name, tool_input)
            candidates = [payload.path.strip()] if isinstance(payload.path, str) and payload.path.strip() and payload.kind in {"write", "edit", "patch"} else []
            if payload.kind == "patch" and isinstance(payload.patch, str):
                candidates.extend(m.group(1).strip() for m in re.finditer(r"(?m)^(?:\*\*\* (?:Update|Add|Delete) File:|\*\*\* Move to:|\+\+\+ b/|--- a/)\s*(.+)$", payload.patch))
            for raw_p in candidates:
                if _ssg is not None and (sd := _ssg.sandbox_downgrade_reason(raw_p, tool_input)):
                    return sd
                p = Path(os.path.expanduser(raw_p))
                abs_p = str((p if p.is_absolute() else (cwd / p)).resolve()).replace("\\", "/").rstrip("/").casefold()
                if abs_p == data_dir or abs_p.startswith(data_dir + "/") or (state_dir and abs_p == f"{state_dir}/identity-policy.json") or any(m in abs_p for m in _PROTECTED_MARKERS):
                    return f"Refusing agent write to ChaosEngine hook config, data folder, or sentinel (path: {raw_p}); use chaosengine-harness CLI or edit outside the agent."  # Governance-Approved: #1019
        except Exception:
            pass
    sl = _G["_policy"]("shell_lex")
    for raw_cmd in raw_commands:
        cmd = strip_data_heredocs_for_anti_bypass(raw_cmd)
        matched_marker = match_anti_bypass_marker(cmd, cwd=cwd)
        if matched_marker:
            segs = sl.split_raw_shell_segments(cmd)
            if segs and all(
                (not match_anti_bypass_marker(s, cwd=cwd))
                or (".chaos-engine/hooks/" not in s.casefold() and _G["reflection_recovery"](s, cwd=cwd))
                or (sl._INLINE_PY_EXEC_RE.match(sl.strip_shell_quotes(s).strip()) and inline_python_anti_bypass_safe(s, cwd, data_dir, state_dir, _PROTECTED_MARKERS))
                for s in segs
            ):
                continue
            if sl.is_safe_inspection_or_gh_command(cmd):
                continue
            stripped = sl.strip_shell_quotes(sl.strip_safe_null_redirections(cmd))
            matched_op_m = sl._SHELL_MUTATOR_RE.search(stripped)
            if matched_op_m is None and sl.has_command_substitution(cmd):
                matched_op_m = sl._SHELL_MUTATOR_RE.search(sl.strip_safe_null_redirections(cmd))
            if matched_op_m:
                return (
                    "Refusing shell modification to ChaosEngine hook config, data folder, or sentinel "
                    f"(matched: {matched_marker}, op: {matched_op_m.group(0).strip()}); "
                    "use read-only inspection without write ops/redirects, run chaosengine-harness CLI, or edit outside the agent."
                )
    try:
        cob_path = Path(__file__).resolve().parents[2] / "runtime" / "cob_crush.py"
        if not cob_path.is_file():
            return "File access guard failed closed."
        loader = _G.get("_ce_load_module")
        if callable(loader):
            cob_mod = loader("_ce_cob_crush_ab", cob_path, cache=True)
        else:
            import sys as _sys
            hroot = str(cob_path.parents[1])
            if hroot not in _sys.path:
                _sys.path.insert(0, hroot)
            from hooks import _part_loader
            cob_mod = _part_loader.load_module("_ce_cob_crush_ab", cob_path, cache=True)
        access = cob_mod.file_access_guard(tool_name, tool_input, cwd, session_id=session_id, record_reads=record_reads)
        if access:
            return access
    except Exception:
        return "File access guard failed closed."
    return ""
