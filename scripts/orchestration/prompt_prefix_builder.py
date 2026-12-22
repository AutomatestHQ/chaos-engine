"""Split cacheable static prompt prefixes from volatile dynamic context."""
from __future__ import annotations
import hashlib
from dataclasses import dataclass

@dataclass(frozen=True)
class Section:
    name: str
    text: str

def build(static_sections: tuple[Section, ...] | list[Section], dynamic_context: str = "") -> dict[str, str]:
    prefix = "\n\n".join(f"## {s.name}\n{s.text.strip()}" for s in static_sections)
    digest = hashlib.sha256(prefix.encode("utf-8")).hexdigest()
    assembled = prefix if not dynamic_context.strip() else f"{prefix}\n\n## dynamic\n{dynamic_context.strip()}"
    return {"prefix": prefix, "prefix_sha256": digest, "dynamic": dynamic_context, "prompt": assembled}
