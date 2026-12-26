"""Operation-boundary guards for push, remotes, deletes, and secret-bearing output.
Callers pass the real command and the project root. Approval is a file on disk,
not a boolean the caller asserts.
"""
from __future__ import annotations
import hashlib
import importlib
import importlib.util
import sys
from pathlib import Path
_PKG_DIR = (Path(__file__).resolve().parent / "operation_boundary_pkg").resolve()
_PKG_TAG = hashlib.sha256(str(_PKG_DIR).encode("utf-8")).hexdigest()[:12]
_PKG = f"operation_boundary_pkg_{_PKG_TAG}"
if _PKG not in sys.modules:
    _INIT = _PKG_DIR / "__init__.py"
    _SPEC = importlib.util.spec_from_file_location(
        _PKG,
        _INIT,
        submodule_search_locations=[str(_PKG_DIR)],
    )
    if _SPEC is None or _SPEC.loader is None:
        raise ImportError(_INIT)
    _MODULE = importlib.util.module_from_spec(_SPEC)
    _MODULE.__path__ = [str(_PKG_DIR)]
    _had = _PKG in sys.modules
    _prev = sys.modules.get(_PKG)
    sys.modules[_PKG] = _MODULE
    try:
        _SPEC.loader.exec_module(_MODULE)
    except BaseException:
        if _had:
            sys.modules[_PKG] = _prev
        else:
            sys.modules.pop(_PKG, None)
        raise
    del _INIT, _SPEC, _MODULE, _had, _prev
try:
    _PARSER = importlib.import_module(f"{_PKG}.parser")
    _POLICY = importlib.import_module(f"{_PKG}.policy")
except Exception:
    for _KEY in list(sys.modules):
        if _KEY == _PKG or _KEY.startswith(f"{_PKG}."):
            sys.modules.pop(_KEY, None)
    raise
del _PKG_DIR, _PKG_TAG, _PKG
_FORCE = _PARSER._FORCE
_REMOTE_ADD = _PARSER._REMOTE_ADD
_DELETE = _PARSER._DELETE
_DELETE_CODE = _PARSER._DELETE_CODE
_DELETE_CHECK_INVOCATION = _PARSER._DELETE_CHECK_INVOCATION
_PUSH = _PARSER._PUSH
_FORCE_WORD = _PARSER._FORCE_WORD
_ASSIGN = _PARSER._ASSIGN
_BURIED_ASSIGN = _PARSER._BURIED_ASSIGN
_APPROVE_ONLY = _PARSER._APPROVE_ONLY
_UNSAFE_ARG = _PARSER._UNSAFE_ARG
_normalized = _PARSER._normalized
_shell_statements = _PARSER._shell_statements
_GIT_VALUE_FLAGS = _PARSER._GIT_VALUE_FLAGS
_WRAPPER_COMMANDS = _PARSER._WRAPPER_COMMANDS
_SHELL_COMMANDS = _PARSER._SHELL_COMMANDS
_WRAPPER_VALUE_FLAGS = _PARSER._WRAPPER_VALUE_FLAGS
_COMMAND_STRING_FLAGS = _PARSER._COMMAND_STRING_FLAGS
_EXTRA_VALUE_FLAGS = _PARSER._EXTRA_VALUE_FLAGS
_SHELL_SYNTAX = _PARSER._SHELL_SYNTAX
_SIMPLE_ASSIGN = _PARSER._SIMPLE_ASSIGN
_command_basename = _PARSER._command_basename
_shell_c_flag = _PARSER._shell_c_flag
_strip_heredoc_closer = _PARSER._strip_heredoc_closer
_skip_redirection = _PARSER._skip_redirection
_command_words = _PARSER._command_words
_embedded_code = _PARSER._embedded_code
_SHORT_VALUE = _PARSER._SHORT_VALUE
_SHORT_COMMAND = _PARSER._SHORT_COMMAND
_env_split_words = _PARSER._env_split_words
_env_script_is_push = _PARSER._env_script_is_push
_short_option = _PARSER._short_option
_head_is_git_push = _PARSER._head_is_git_push
_has_git_push = _PARSER._has_git_push
_unquoted_code = _PARSER._unquoted_code
_strip_unquoted_comment = _PARSER._strip_unquoted_comment
_hash_starts_comment = _PARSER._hash_starts_comment
_escaped = _PARSER._escaped
_skip_line_body = _PARSER._skip_line_body
_comment_is_open = _PARSER._comment_is_open
_heredoc_delimiter = _PARSER._heredoc_delimiter
_advance_past_heredoc = _PARSER._advance_past_heredoc
_consume_heredoc = _PARSER._consume_heredoc
_matching_brace = _PARSER._matching_brace
_scan_braces = _PARSER._scan_braces
_continued_dollar = _PARSER._continued_dollar
_keep_assignment_flag = _PARSER._keep_assignment_flag
_fold_command_syntax = _PARSER._fold_command_syntax
_is_approve_invocation = _PARSER._is_approve_invocation
_command_pieces = _PARSER._command_pieces
strip_heredoc_bodies = _PARSER.strip_heredoc_bodies
_load = _POLICY._load
_rules = _POLICY._rules
_pdca = _POLICY._pdca
_approval_root = _POLICY._approval_root
_collapsed_force = _POLICY._collapsed_force
force_push_block = _POLICY.force_push_block
force_push_hint = _POLICY.force_push_hint
_shell_tokens = _POLICY._shell_tokens
_checked_out_branch = _POLICY._checked_out_branch
_absolute_git_path = _POLICY._absolute_git_path
_git_dir_and_common = _POLICY._git_dir_and_common
_linked_worktree_checkout = _POLICY._linked_worktree_checkout
_DIRECTORY_COMMANDS = _POLICY._DIRECTORY_COMMANDS
_dynamic_path = _POLICY._dynamic_path
_directory_operand = _POLICY._directory_operand
_leading_directory = _POLICY._leading_directory
_head_push_pairs = _POLICY._head_push_pairs
head_destination_block = _POLICY.head_destination_block
private_remote_block = _POLICY.private_remote_block
_exemption_is_unsafe = _POLICY._exemption_is_unsafe
strip_non_shell_heredocs = _POLICY.strip_non_shell_heredocs
relayed_delete_block = _POLICY.relayed_delete_block
relayed_delete_hint = _POLICY.relayed_delete_hint
secret_failures = _POLICY.secret_failures
_STAGE = _POLICY._STAGE
_STAGE_FLAG = _POLICY._STAGE_FLAG
_EMPTY_TREE = _POLICY._EMPTY_TREE
_REMOTE_BRANCH_FALLBACKS = _POLICY._REMOTE_BRANCH_FALLBACKS
stage_of_command = _POLICY.stage_of_command
_pdca_dir = _POLICY._pdca_dir
_replay_events = _POLICY._replay_events
record_stage_event = _POLICY.record_stage_event
observe_commands = _POLICY.observe_commands
_B64_WS_RUN = _POLICY._B64_WS_RUN
_base64_whitespace_blobs = _POLICY._base64_whitespace_blobs
_output_has_guarded_secret = _POLICY._output_has_guarded_secret
output_secret_block = _POLICY.output_secret_block
_git = _POLICY._git
_remote_candidates = _POLICY._remote_candidates
_remote_base = _POLICY._remote_base
_outgoing_base = _POLICY._outgoing_base
_added_diff_text = _POLICY._added_diff_text
committed_secret_failures = _POLICY.committed_secret_failures
pdca_push_failures = _POLICY.pdca_push_failures
_summary_stage_hits = _POLICY._summary_stage_hits
_pdca_stage_hits = _POLICY._pdca_stage_hits
command_blocks = _POLICY.command_blocks
_watcher_loop_failures = _POLICY._watcher_loop_failures
disk_blocks = _POLICY.disk_blocks
del _PARSER, _POLICY
