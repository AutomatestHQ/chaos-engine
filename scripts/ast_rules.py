"""Stdlib AST relational rule evaluator (clean-room ast-grep subset)."""
from __future__ import annotations
import ast, re
from dataclasses import dataclass, field

class UnboundMetavarError(ValueError):
    pass

class RuleLoadError(ValueError):
    pass

@dataclass
class Match:
    rule_id: str
    lineno: int
    binds: dict[str, ast.AST] = field(default_factory=dict)

def load_rule(rule: dict) -> dict:
    body = rule.get("rule") or {}
    if "not" in body and not any(k in body for k in ("kind", "pattern", "all", "any")):
        raise RuleLoadError("standalone not: needs a positive kind or pattern anchor")
    for rel in ("inside", "has", "follows", "precedes"):
        node = body.get(rel)
        if isinstance(node, dict) and node.get("stopBy") not in {"neighbor", "end"}:
            raise RuleLoadError(f"{rel} requires stopBy neighbor|end")
    return rule

def _kind(node: ast.AST) -> str:
    return type(node).__name__

def _walk(tree: ast.AST) -> list[ast.AST]:
    return list(ast.walk(tree))

def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out

def evaluate(source: str, rule: dict) -> list[Match]:
    rule = load_rule(rule)
    tree = ast.parse(source)
    body = rule["rule"]
    parents = _parents(tree)
    hits: list[Match] = []
    kind = body.get("kind")
    pattern = body.get("pattern")
    for node in _walk(tree):
        if kind and _kind(node) != kind:
            continue
        binds: dict[str, ast.AST] = {}
        if pattern and pattern.startswith("$") and pattern[1:2].isupper():
            binds[pattern[1:]] = node
        elif pattern and isinstance(node, ast.Name) and node.id != pattern:
            continue
        elif pattern and not isinstance(node, ast.Name) and pattern not in ast.dump(node):
            continue
        inside = body.get("inside")
        if isinstance(inside, dict):
            stop = inside["stopBy"]
            want = inside.get("kind")
            cur = parents.get(node)
            found = False
            while cur is not None:
                if want and _kind(cur) == want:
                    found = True
                    break
                if stop == "neighbor":
                    break
                cur = parents.get(cur)
            if not found:
                continue
        has = body.get("has")
        if isinstance(has, dict):
            want = has.get("kind")
            stop = has["stopBy"]
            kids = list(ast.iter_child_nodes(node)) if stop == "neighbor" else list(ast.walk(node))[1:]
            if not any(_kind(k) == want for k in kids):
                continue
        follows = body.get("follows")
        if isinstance(follows, dict) and not _rel_ok(node, follows, tree, parents, after=False):
            continue
        precedes = body.get("precedes")
        if isinstance(precedes, dict) and not _rel_ok(node, precedes, tree, parents, after=True):
            continue
        hits.append(Match(rule.get("id", ""), getattr(node, "lineno", 0), binds))
    return hits

def _pos(node: ast.AST) -> tuple[int, int]:
    return (getattr(node, "lineno", 0) or 0, getattr(node, "col_offset", 0) or 0)

def _rel_ok(node: ast.AST, spec: dict, tree: ast.AST, parents: dict[ast.AST, ast.AST], *, after: bool) -> bool:
    want = spec.get("kind")
    stop = spec["stopBy"]
    here = _pos(node)
    candidates = [n for n in ast.walk(tree) if n is not node and (not want or _kind(n) == want)]
    if stop == "neighbor":
        parent = parents.get(node)
        sibs = list(ast.iter_child_nodes(parent)) if parent is not None else []
        if node not in sibs:
            return False
        idx = sibs.index(node)
        neighbor = sibs[idx + 1] if after and idx + 1 < len(sibs) else (sibs[idx - 1] if not after and idx else None)
        return neighbor is not None and (not want or _kind(neighbor) == want)
    if after:
        return any(_pos(n) > here for n in candidates)
    return any(_pos(n) < here for n in candidates)

def apply_fix(template: str, binds: dict[str, ast.AST]) -> str:
    out = template
    for token in re.findall(r"\$[A-Z][A-Z0-9_]*", template):
        name = token[1:]
        if name not in binds:
            raise UnboundMetavarError(name)
        node = binds[name]
        out = out.replace(token, getattr(node, "id", ast.dump(node)))
    return out
