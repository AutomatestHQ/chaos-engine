"""PreToolUse decision for an unranged Read of a large file.

A dump suffix (.html, .xml, .log, .har) at or above 8192 bytes is denied.
Any file at or above 262144 bytes is denied, except valid binary images
(.png, .jpg, .jpeg, .webp) verified by magic bytes, which are allowed below
10485760 bytes (10 MiB). offset, limit, or a host range key allows the Read.
This does not spill and does not replace a PostToolUse body.
"""

from __future__ import annotations

import os
import stat

DUMP_BYTES = 8192
ANY_BYTES = 262144
IMAGE_BYTES = 10 * 1024 * 1024
DUMP_SUFFIXES = frozenset({".html", ".xml", ".log", ".har"})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_JPEG_MARKERS = frozenset({
    0xDB, 0xDD,
    0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7,
    0xE8, 0xE9, 0xEA, 0xEB, 0xEC, 0xED, 0xEE, 0xEF,
    0xFE,
    0xC0, 0xC1, 0xC2, 0xC3, 0xC4,
})
READ_NAMES = frozenset({"read", "view", "readfile", "readmanyfiles"})
PATH_KEYS = ("file_path", "filePath", "path", "target_file")
RANGE_KEYS = frozenset({
    "offset",
    "limit",
    "start_line",
    "end_line",
    "startLine",
    "endLine",
    "line_offset",
    "line_limit",
    "head_limit",
    "view_range",
    "range",
})


def _read_tool(tool_name: object) -> bool:
    compact = "".join(character for character in str(tool_name or "").casefold() if character.isalpha())
    return compact in READ_NAMES


def _present(value: object) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict)):
        return bool(value)
    return True


def _ranged(tool_input: dict) -> bool:
    return any(_present(tool_input.get(key)) for key in RANGE_KEYS if key in tool_input)


def _absolute(path: str) -> bool:
    if path.startswith(("/", "\\")):
        return True
    return len(path) > 2 and path[1] == ":"


def _join(cwd: str | None, path: str) -> str:
    if _absolute(path) or not cwd:
        return path
    return cwd.rstrip("/\\") + "/" + path


def _file(tool_input: dict, cwd: str | None) -> str | None:
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return _join(cwd, value.strip())
    return None


def _suffix(path: str) -> str:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    dot = name.rfind(".")
    if dot <= 0:
        return ""
    return name[dot:].casefold()


def _is_binary_image(path: str, handle=None, *, file_size: int | None = None) -> bool:
    suffix = _suffix(path)
    if suffix not in IMAGE_SUFFIXES:
        return False
    try:
        if handle is not None:
            if file_size is None:
                fst = os.fstat(handle.fileno())
                if not stat.S_ISREG(fst.st_mode):
                    return False
                file_size = fst.st_size
            handle.seek(0)
            header = handle.read(16)
        else:
            st = os.stat(path)
            if not stat.S_ISREG(st.st_mode):
                return False
            with open(path, "rb") as own:
                fst = os.fstat(own.fileno())
                if not stat.S_ISREG(fst.st_mode):
                    return False
                if file_size is None:
                    file_size = fst.st_size
                header = own.read(16)
    except OSError:
        return False
    if suffix == ".png":
        return (
            len(header) >= 16
            and header[:8] == b"\x89PNG\r\n\x1a\n"
            and header[8:12] == b"\x00\x00\x00\x0d"
            and header[12:16] == b"IHDR"
        )
    if suffix in (".jpg", ".jpeg"):
        return len(header) >= 4 and header[:3] == b"\xff\xd8\xff" and header[3] in _JPEG_MARKERS
    if suffix == ".webp":
        if not (
            len(header) >= 16
            and header[:4] == b"RIFF"
            and header[8:12] == b"WEBP"
            and header[12:16] in (b"VP8 ", b"VP8L", b"VP8X")
        ):
            return False
        riff_size = int.from_bytes(header[4:8], "little")
        return riff_size >= 12 and (file_size is None or riff_size + 8 == file_size)
    return False


def deny_reason(tool_name: object, tool_input: object, cwd: str | None = None) -> str | None:
    """Return a deny string, or None when this Read may run."""
    if not _read_tool(tool_name) or not isinstance(tool_input, dict) or _ranged(tool_input):
        return None
    path = _file(tool_input, cwd)
    if path is None:
        return None
    suffix = _suffix(path)
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    size = st.st_size
    dump = suffix in DUMP_SUFFIXES and size >= DUMP_BYTES
    if not dump and size < ANY_BYTES:
        return None
    is_image = False
    if size >= ANY_BYTES and suffix in IMAGE_SUFFIXES:
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(path, flags)
        except FileNotFoundError:
            return None
        except OSError:
            is_image = False
        else:
            try:
                fst = os.fstat(fd)
                if not stat.S_ISREG(fst.st_mode):
                    return None
                size = fst.st_size
                if size < ANY_BYTES:
                    return None
                with os.fdopen(fd, "rb") as handle:
                    fd = -1
                    is_image = _is_binary_image(path, handle, file_size=size)
            except OSError:
                is_image = False
            finally:
                if fd >= 0:
                    os.close(fd)
    name = path.replace("\\", "/").rsplit("/", 1)[-1] or path
    if is_image:
        if size < IMAGE_BYTES:
            return None
        return (
            f"Read denied: {name} is {size} bytes (image cap {IMAGE_BYTES} bytes). "
            "Resize or compress the image, or inspect it with a script."
        )
    return (
        f"Read denied: {name} is {size} bytes. "
        "Use a ranged Read, rg or tail, or a script that prints only the answer."
    )
