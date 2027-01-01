# Iteration Diff & Implementation Gap Analysis

Load when auditing a branch, RC, or release against base ref to catch scope drift, bloat, partial implementations, and optimization headroom.

## 1. Measure the Diff Envelope First

Run `git diff --stat <base>..HEAD` and `git diff --numstat <base>..HEAD` and inspect five signals:

| Metric | Healthy Signal | Red Flag |
| --- | --- | --- |
| Changed files | Tight to stated epics | Drive-by edits elsewhere |
| Add/delete ratio | Refactoring & deletion alongside features | > 3:1 additive bloat |
| Test-byte share | Table-driven cases in existing suites | Sparse boilerplate test files |
| Bundle budgets | Zero growth (`<= 9,500 B` always-loaded) | Growing startup/listing size |
| Reuse | Stdlib and shared helpers (`proc_utils`) | Duplicated sibling logic |

## 2. Verify Claimed Waves Against Live Code

1. **Symbol & caller proof:** confirm every new function/flag is wired to real entrypoints (`dead_modules == []`).
2. **Sibling scan:** inspect all OS/host adapters (`sh`, `ps1`, `js`, `py`) on any wrapper/hook edit.
3. **Boundaries:** verify missing env, unset `HOME`/`PATH`, symlinks, invalid partitions, and permission errors.
4. **Partial-fix scan:** eliminate `TODO` stubs, dead flags, swallowed exceptions, or unencoded `.read_text()` calls.
5. **Refactor before append:** unify duplicated logic and drop superseded shims before adding code.
6. **Carbon AST & sync checks:** verify `encoding="utf-8"` AST check passes, `proc_utils` replaces raw NT `os.kill`, `tempfile.gettempdir()` replaces `TEMP="."`/`"/tmp"`, `harness-index.json` + `harness-map.md` + `docs/source-inventory.md` + Business KB match disk.
7. **Cross-OS Java/macOS adversarial rubric (`#1517`, `scripts/ci/code_quality_preflight.py`):**
   - **Mixed canonical/non-canonical `Path.relativize()`:** On macOS, `@TempDir` resolves under `/var/folders/...` while `.toRealPath()` returns `/private/var/folders/...`; calling `root.relativize(target.toRealPath())` without canonicalizing both sides emits `../../../../../../private/var/...` on macOS while passing silently on Linux. Canonicalize both sides with `.toRealPath()` and add a symlinked temp-root (`Files.createSymbolicLink`) unit test on Linux to reproduce macOS symlink-relativize mismatches locally.
   - **Un-isolated host-toolchain calls in unit tests:** Flag Java unit tests calling `xcrun simctl`, `simctl`, or `lsof` without an injectable OS/executor seam, mock, or `@EnabledOnOs`/`Assumptions` guard so macOS runners never hang or mutate live simulators during unit tests.

## 3. Output Format

Report: (1) Verified delivered (`file:line` + command), (2) Remaining gaps/severity, (3) Pruning/latency wins.
