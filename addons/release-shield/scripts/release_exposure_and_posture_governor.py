"""Clean-room 4096 B magic-byte classifier, exposure auditor, and debug-posture governor."""

import hashlib
import re
import struct

BAD = (
    "--inspect",
    "--remote-debugging-port",
    "ELECTRON_RUN_AS_NODE",
    "get-task-allow",
    "android:debuggable=true",
)
_BLOCKED_EXTENSIONS = (".map", ".env", ".pem", ".keystore", ".p12", ".pfx", ".jks")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_BAD_LOWER = tuple(d.lower() for d in BAD if d != "android:debuggable=true")
_ANDROID_DEBUGGABLE_RE = re.compile(
    r"android:debuggable\s*=\s*(?:(['\"])\s*true\s*\1|true(?![A-Za-z0-9_]))",
    re.IGNORECASE,
)


def _to_bytes(data, limit=None):
    if isinstance(data, (bytes, bytearray)):
        return bytes(data[:limit]) if limit is not None else bytes(data)
    if isinstance(data, memoryview):
        view = data if (data.ndim == 1 and data.format == "B") else data.cast("B")
        return view[:limit].tobytes() if limit is not None else view.tobytes()
    raise TypeError(f"Expected bytes-like object, got {type(data).__name__}")


def _is_traversal_entry(entry):
    if "\x00" in entry:
        return True
    norm = entry.replace("\\", "/")
    if norm.startswith("/"):
        return True
    if _WIN_DRIVE_RE.match(norm):
        return True
    return ".." in norm.split("/")


def _is_blocked_entry(entry, allow_public_maps=False):
    norm = entry.strip().rstrip("./\\ ").replace("\\", "/")
    name = norm.rsplit("/", 1)[-1].lower()
    if not name:
        return False
    if name == ".env" or name.startswith(".env."):
        return True
    for ext in _BLOCKED_EXTENSIONS:
        if ext == ".map" and allow_public_maps:
            continue
        if name.endswith(ext):
            return True
    return False


def classify_artifact_prefix(path, b):
    """Classify an artifact from its path and up to a 4,096 B prefix."""
    p = path.lower()
    prefix = _to_bytes(b, 4096)
    if prefix[:4] == b"\xca\xfe\xba\xbe" and len(prefix) >= 8:
        return "jvm-class" if 45 <= struct.unpack(">H", prefix[6:8])[0] <= 90 else "macho-fat"
    if prefix[:2] == b"MZ":
        return "pe-clr" if b"BSJB" in prefix else "pe-native"
    for magic, label in (
        (b"dex\n", "dex"),
        (b"\0asm", "wasm"),
        (b"SQLite format 3\0", "sqlite"),
        (b"GGUF", "gguf"),
    ):
        if prefix.startswith(magic):
            return label
    if len(prefix) >= 10 and 2 <= struct.unpack("<Q", prefix[:8])[0] <= 10**8 and prefix[8:10] == b'{"':
        return "safetensors"
    if prefix[:4] == b"PK\3\4":
        return "apk" if p.endswith(".apk") else "zip"
    if p.endswith(".d.ts"):
        return "dts-bypass"
    return "excluded" if p.endswith(".db") else "unknown"


def audit_release_exposure(entries, inline_map_hits=0, allow_public_maps=False):
    """Audit archive/bundle entries for path traversal and blocked release files."""
    if isinstance(entries, (str, bytes, bytearray)):
        raise TypeError(f"entries must be a collection of paths, not {type(entries).__name__}")
    if isinstance(inline_map_hits, bool) or not isinstance(inline_map_hits, int) or inline_map_hits < 0:
        raise ValueError("inline_map_hits must be a non-negative int")
    traversal = sum(_is_traversal_entry(e) for e in entries)
    blocked = sum(_is_blocked_entry(e, allow_public_maps=allow_public_maps) for e in entries)
    ok = not (traversal or blocked or (not allow_public_maps and inline_map_hits))
    return {"ok": ok, "traversal": traversal, "blocked": blocked, "inline": inline_map_hits}


def audit_debug_posture(flags):
    """Check runtime flags and manifest snippets for forbidden debug settings."""
    if isinstance(flags, (str, bytes, bytearray)):
        raise TypeError(f"flags must be a collection of strings, not {type(flags).__name__}")
    blocked = 0
    for flag in flags:
        low = flag.lower()
        if any(token in low for token in _BAD_LOWER) or _ANDROID_DEBUGGABLE_RE.search(flag):
            blocked += 1
    return {"ok": not blocked, "blocked": blocked}


def register_external_artifact(d):
    """Return a content-addressed '<byteSize>/<sha256>' external registry key."""
    payload = _to_bytes(d)
    return f"{len(payload)}/{hashlib.sha256(payload).hexdigest()}"
