# Orchestration Preflight & Brand Manifest Guards

Use `harness/scripts/orchestration_preflight.py` (pure Python 3 stdlib, zero external dependencies) before dispatching multi-agent builds or consuming cross-machine artifact packs:

- **Taint-Lattice Firewall (`--check-steering-taint`)**: Enforces `PURE_COMPUTE (0) < PRIVATE_WORKSPACE (1) < UNTRUSTED_WEB (2)` so tainted orchestrators isolate retrieval in read-only Scout subagents and launch fresh zero-attachment workers instead of steering existing builders.
- **Disk-Quota Circuit Breaker (`--check-workspace-headroom DIR --min-free-mib 512`)**: Fails closed before workspace attachment sync saturates disk, emitting an alternate scratch directory and `reject_binary_file_references=true`.
- **Hermetic Handoff Preflight (`--verify-hermetic-handoff DIR`)**: Blocks ephemeral container/blobstore paths (`/working_dir/`, `/mnt/data/`, `/tmp/`, `watermarked_img_`, `blob:`) and unbacked relative asset references lacking physical files, SHA-256 pull manifests, or generator `PROVIDES`.
- **Positive-Only Manifest Linting (`--check-positive-manifests DIR`)**: Rejects negative-list keys (`forbidden_*`, `banned_*`, `disallowed_*`) inside JSON/YAML data manifests so deny tokens stay inside validators.

Canonical first-party marks and vendored client SVG locks live in `docs/brand/brand-manifest.json` (`docs/brand/clients/*.svg`).
