---
name: mcp-tool-server-hardening
description: Use when building, auditing, or hardening Python MCP or agent tool servers against shell injection, raw arg pass-through, unauthenticated routes, path traversal, and dynamic exec.
license: MIT
---

# MCP & Agent Tool-Server Hardening

Reusable defensive baseline for Python MCP and companion daemon tool servers. Pair with [tool_server_guard.py](../../scripts/tool_server_guard.py) (stdlib-only, Python 3.11-3.14, cross-OS).

## 1. Static AST Invariants

| Rule ID | CWE / ASVS | Invariant |
| --- | --- | --- |
| `CE-MCP-SHELL-001` | CWE-78 / `v5.0.0-V5.3.8` | Never invoke `os.system`, `os.popen`, or `commands.get*`. |
| `CE-MCP-SHELL-002` | CWE-78 / `v5.0.0-V5.3.8` | Never invoke `subprocess.*` with `shell=True` or `asyncio.create_subprocess_shell`. |
| `CE-MCP-ARG-001` | CWE-88 / `v5.0.0-V5.3.8` | Never pass raw `additional_args`/`extra_args`/`cli_args` into `subprocess.*` without allowlist validation. |
| `CE-MCP-AUTH-001` | CWE-287 / `v5.0.0-V8.2` | Require explicit auth guards on every HTTP/daemon route handler; never bind wildcard interfaces without an upstream auth boundary. |
| `CE-MCP-PATH-001` | CWE-22 / `v5.0.0-V5.3.2` | Confine every file-manager path parameter to a declared root before read/write/delete. |
| `CE-MCP-EXEC-001` | CWE-94 / `v5.0.0-V5.3.8` | Never call `eval()`, `exec()`, or `compile(..., mode="exec"|"eval"|"single")` on tool inputs. |

## 2. Safe Runtime Primitives

- **`BoundedSubprocessRunner`:** Enforces `shell=False`, executable and flag allowlists, `--` operand separator, timeout with process-group termination, and `max_output_bytes` pipe caps.
- **`ContextTTLCache`:** Thread-safe monotonic TTL + LRU + `max_entries` + `max_bytes` cache for tool-server context; rejects oversized entries instead of exhausting memory.
- **`resolve_confined_path(root, candidate)`:** Rejects empty strings and NUL bytes, resolves symlinks, and enforces `resolved.is_relative_to(root_resolved)`.

## 3. CLI Verification

Run `tool_server_guard.py` with `--json` or `--sarif` (add `--fail-on-findings` in CI gates) using the active Python interpreter (`python` on Windows, `python3` on POSIX):

```text
<python> addons/secure-by-design/scripts/tool_server_guard.py path/to/server.py --sarif --fail-on-findings
```
