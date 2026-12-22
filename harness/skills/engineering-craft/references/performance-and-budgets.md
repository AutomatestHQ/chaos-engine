# Performance Profiling, Cold-Start & Memory Budgeting

Measure **p50/p95/p99**, bare spawn (`floor_ms`), and **peak RSS** before changing code.

## 1. Profilers & SPDX

| Stack | CPU | Memory | SPDX / Avoid |
| --- | --- | --- | --- |
| Python | `-X importtime`, `cProfile`, `py-spy`, `scalene` | `tracemalloc`, `memray` | `scalene` (`Apache-2.0`), `py-spy` (`MIT`); no `austin`/`codeflash` |
| Java 25 | `jfr`, `async-profiler v4.6` | JFR, MAT | `async-profiler` (`Apache-2.0`); `jmh` (`GPL-2.0+CE`) test-only |
| Node/TS | `--cpu-prof`, `--prof`, `0x` | `--heap-prof` | `--enable-source-maps` (`MIT`), opt-in; 0 `.mcp.json` cost |
| Go | `pprof`, `-cpuprofile` | `-alloc_space`, `gctrace=1` | stdlib |
| Rust | `flamegraph`, `perf`, `samply`, `criterion` | `dhat`, `heaptrack` | `samply` (`MIT/Apache-2.0`); strip symbols |

## 2. Cold-Start & Bottlenecks

- Hot CLI/hooks: stdlib-only, lazy imports; separate `floor_ms` from imports/I/O.
- Per-tool hooks: `hook_daemon.py` (`AF_UNIX`/auth `127.0.0.1`, `mtime` reload, `IDLE_S=300.0`, fail-open).
- Fallback: lexical BM25 (`harness-index.json`, `wiki/*.md`) before vector/graph stores.
- Multi-signal progress (child CPU, stdio, DB/WAL/artifact byte+mtime) over fixed cutoffs.
- Batch N+1 I/O/queries/spawns; stream logs/JSONL; hoist regex/schema loads.
- Regression guard: N>=10–30 vs `floor_ms`; flag stable regressions only.

## 3. `ABC-CBA` Gate (`tool.py bench`)

Avoid `AAAA-BBBB` thermal bias: run `A` base, `B` cand, `C` A/A in 6-round Latin square (`ABC, CBA, BCA, ACB, CAB, BAC`). Subtract empty-spawn overhead; 2,000-draw bootstrap CIs (`min_gain_pct=3.0`). Fail closed (`exit 3`, `INCONCLUSIVE`) on missing RSS, Peak-RSS `>15%` (`--max-mem-growth-pct 15.0`, `zod #6519`), CPU `>=90/95C`, drift `>4C`, VRAM `>4,740 MiB`.

## 4. 8 Hotspot Archetypes

1. `membership_in_loop` (`list`->`set`, NaN/unhashable guard)
2. `lookup_join_n_plus_one` (map/batch join)
3. `repeated_constructor_or_regex_in_loop` (hoist)
4. `memory_churn_intermediate_allocs` (stream/in-place)
5. `repeated_sync_io` (batch)
6. `sequential_independent_awaits` (gather)
7. `python_c_boundary_copy_volume` (vectorize/fuse)
8. `jvm_safepoint_blind_loop` (avoid blocking safepoints)
