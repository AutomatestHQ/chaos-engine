"""Optional rich panels for doctor and the wizard. Stdlib text remains the default."""
from __future__ import annotations
import os
import sys
def rich_enabled(stream=None, *, json_mode: bool = False, plain: bool = False, ascii_mode: bool = False) -> bool:
    """True only on a TTY when rich imports and color is allowed."""
    if json_mode or plain or ascii_mode or os.environ.get("NO_COLOR"):
        return False
    target = sys.stdout if stream is None else stream
    isatty = getattr(target, "isatty", None)
    if not callable(isatty) or not isatty():
        return False
    try:
        import rich  # noqa: F401
    except ImportError:
        return False
    return True
def render_doctor_table(components: dict, *, stream=None) -> str:
    """Doctor rows. Falls back to plain lines when rich is absent."""
    rows = []
    for name in sorted(components):
        item = components[name]
        status = item.get("status") if isinstance(item, dict) else item
        rows.append((str(name), str(status)))
    if not rich_enabled(stream):
        return "\n".join(f"{name}: {status}" for name, status in rows)
    from rich.console import Console
    from rich.table import Table
    table = Table(title="Doctor")
    table.add_column("Component")
    table.add_column("Status")
    for name, status in rows:
        table.add_row(name, status)
    console = Console(file=stream, force_terminal=True)
    console.print(table)
    return "\n".join(f"{name}: {status}" for name, status in rows)
def render_attention_panel(items: list, *, stream=None) -> str:
    """Attention items. Plain text when rich is not in use."""
    lines = [str(item) for item in items]
    body = "\n".join(lines)
    if not rich_enabled(stream):
        return body
    from rich.console import Console
    from rich.panel import Panel
    Console(file=stream, force_terminal=True).print(Panel(body, title="Needs attention"))
    return body
