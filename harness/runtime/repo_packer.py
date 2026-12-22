"""3-tier repo packer: full, signatures, tree_only under a token budget."""
from __future__ import annotations
from pathlib import Path

def pack(root: Path, budget_tokens: int) -> dict:
    root = Path(root).resolve()
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            continue
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if ".git" in rel_parts:
            continue
        resolved = path.resolve()
        if root not in resolved.parents and resolved != root:
            continue
        files.append(path)
    full = []
    sigs = []
    tree = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        tree.append(rel)
        text = path.read_text(encoding="utf-8", errors="replace")
        sigs.append(next((ln for ln in text.splitlines() if ln.startswith(("def ", "class "))), rel))
        full.append(f"{rel}\n{text}")
    def cost(rows: list[str]) -> int:
        return sum(max(1, len(r) // 4) for r in rows)
    if cost(full) <= budget_tokens:
        return {"tier": "full", "items": full}
    if cost(sigs) <= budget_tokens:
        return {"tier": "signatures", "items": sigs}
    return {"tier": "tree_only", "items": tree}
