# Repo Cartography

Map the repository without assumptions.

## Steps

- List top-level dirs; identify monorepo vs single.
- Read manifests: package.json, pyproject.toml, go.mod, pom.xml, Cargo.toml.
- Find entrypoints: main, cmd/, src/main, app/.
- Map build/test commands from scripts/Makefile/CI.
- Note external services and env vars.
- Artifact fingerprint (no-source targets): identify packaging format, runtime/ABI, framework markers, and bundled libraries before inferring structure.

## Output

- Tree summary (depth 2).
- Entry point list with file:line.
- Dependency count and key libs.
- Build/test commands.

## Failure modes

- Assuming framework from one file.
- Missing generated code dirs.
- Ignoring vendor/ but reading it.

## Checklist

- [ ] Manifests read
- [ ] Entrypoints identified
- [ ] Commands documented
- [ ] Unknowns listed

## Hardened ICM Workspace Engine

- Verify L0–L4 `CONTEXT.md` contracts, `O_NOFOLLOW` links, paged `_index.md`, zero-CDN SVG viewer, multilingual quotes, and `check.md` branch walks via [`../scripts/icm_workspace_engine.py`](../scripts/icm_workspace_engine.py).
