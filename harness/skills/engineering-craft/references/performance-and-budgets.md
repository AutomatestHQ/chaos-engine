# Performance Profiling, Cold-Start & Memory Budgeting

Load before optimizing latency, startup time, throughput, or memory footprint—or when enforcing automated performance regression budgets.

## 1. Measure First (Never Guess Hotspots)

Baseline **median (p50)**, **tail (p95 / p99)**, **interpreter/VM floor**, and **peak RSS/allocations** across multiple warmed/cold runs before changing a line of code:

| Stack | CPU / Wall Profiler | Memory / Allocation Tool |
| --- | --- | --- |
| Python | `python3 -X importtime`, `cProfile`, `py-spy`, `scalene` | `tracemalloc`, `memray` |
| Java / JVM | JDK Flight Recorder (`jfr`), `async-profiler` | JFR allocation events, Eclipse MAT |
| Node / TS | `node --cpu-prof`, `--prof`, `0x` flamegraphs | `--heap-prof`, Chrome DevTools heap snapshot |
| Go | `pprof` CPU & trace (`go test -bench -cpuprofile`) | `pprof -alloc_space`, `GODEBUG=gctrace=1` |
| Rust | `cargo flamegraph`, `perf`, `criterion` | `dhat`, `heaptrack` |

## 2. Cold-Start, Daemonization & Fallback Discipline

- Measure bare spawn cost (`floor_ms`) separately from imports and I/O.
- Keep hot CLI/hook entrypoints stdlib-only with lazy imports rather than eager multi-shard loaders.
- For repeated per-tool hooks, use a persistent per-session worker (`hook_daemon.py` over `AF_UNIX` / authenticated `127.0.0.1`) with `mtime` invalidation, idle auto-exit (`IDLE_S = 300.0`), and fail-open direct fallback.
- Fall back to local lexical search (BM25) over `harness-index.json` and `wiki/*.md` before failing on optional vector/graph stores.
- **Multi-signal progress over fixed wall clocks:** track descendant CPU + stdio + DB/WAL/artifact byte/mtime growth rather than parent-only CPU or fixed cutoffs.
- Replace per-item subprocess loops with batched in-process checks or short-lived caches.

## 3. Common Bottleneck Checklist

- **N+1 I/O & queries:** batch lookups, use prepared/indexed queries, avoid per-item subprocess spawns.
- **Unbounded buffers:** stream large logs/diffs/JSONL files line-by-line rather than `read_text()` into RAM.
- **Startup bloat:** defer regex pre-compilation or rarely used schema loads until first matching branch.

## 4. Regression Guard

Record baseline `p50`/`p95` and memory/artifact caps alongside CI benchmarks; fail or warn only on statistically stable regressions (N >= 10-30 samples, relative to platform `floor_ms`).

## 5. Counterbalanced `ABC-CBA` Gate (`tool.py bench`)

Sequential `AAAA-BBBB` runs misattribute laptop thermal throttling to whichever side runs second. Run 3 sides (`A` base, `B` candidate, `C` repeat A/A control) in a seed-permuted 6-round Latin square (`ABC, CBA, BCA, ACB, CAB, BAC`), subtract empty-spawn overhead, calibrate A/A noise with 2,000-draw bootstrap CIs (`min_gain_pct` default `3.0%`), and fail closed (`exit 3`, `INCONCLUSIVE`) on missing RSS, Peak-RSS growth `> 15%`, CPU `>= 90/95C`, drift `> 4C`, or GPU VRAM `> 4,740 MiB`.

## 6. 8 High-Signal Static Hotspot Archetypes

| Archetype | Pattern & Guard |
| --- | --- |
| `membership_in_loop` | Convert repeated `x in list` to `set` with `NaN`/unhashable-type guard |
| `lookup_join_n_plus_one` | Replace nested scans/queries with pre-indexed map/batch join |
| `repeated_constructor_or_regex_in_loop` | Hoist `re.compile`, clients, or formatters outside loops |
| `memory_churn_intermediate_allocs` | Stream/generator/in-place ops instead of copied intermediates |
| `repeated_sync_io` | Batch reads/writes; avoid per-item `stat`/subprocess loops |
| `sequential_independent_awaits` | Gather/parallelize independent async calls |
| `python_c_boundary_copy_volume` | Vectorize or fuse loops to cut Python<->C marshaling |
| `jvm_safepoint_blind_loop` | Avoid long counted loops blocking JVM safepoints |

## 7. SPDX-Safe Polyglot Profiler Routing

| Stack | Approved Profilers (SPDX) | Avoid / Scope Note |
| --- | --- | --- |
| Python | `scalene` (`Apache-2.0`), `py-spy` (`MIT`) | Never bundle `austin` (`GPL-3.0`); reject `codeflash` (`BSL-1.1`) |
| TS / Node | `node --cpu-prof --heap-prof --enable-source-maps` (`MIT`) | Opt-in local only; zero host `.mcp.json` cost |
| Rust / Native | `samply` (`MIT OR Apache-2.0`) | Keep debug symbols outside release artifacts |
| Java 25 | `async-profiler v4.6` (`Apache-2.0`) | `openjdk/jmh` (`GPL-2.0-only WITH Classpath-exception-2.0`) test-scope only |

## 8. PR Output-Identical Memory-Blowup Audit (`zod #6519` Pattern)

Flag any PR where functional tests pass identically yet Peak-RSS grows `> 15%` (`bench_gate.py --max-mem-growth-pct 15.0`); require RSS telemetry before merge.
