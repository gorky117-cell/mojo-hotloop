# Cumulative Public Technical Changelog (`v0.3.0a58` → `v0.3.0a70`)

This changelog summarizes substantive engineering work across **Alpha.59 through Alpha.70**, distinguishing **cumulative work** from **Alpha.70-only changes**.

> **Scope note:** Alpha.59–Alpha.69 were internal engineering iterations not published individually. Alpha.70 consolidates them into a single clean experimental prerelease following [`v0.3.0a58`](../RELEASE_NOTES_v0.3.0-alpha.58.md).

---

## Summary of Changes Introduced Exclusively in Alpha.70

- **Reverted regressive Quant LICM passes (`a69_inv_scaled_thr`, `a69_bool_licm`):** 5-way real `_fast_dispatch → _fc_` benchmarking + `objdump` showed `a69_inv_scaled_thr` caused LLVM to hoist `vmulsd` unconditionally before `vucomisd` (`1377 B / 347 insns / 12 vmulsd` vs `1329 B / 335 insns / 11 vmulsd`), regressing `quant_backtest/ticks_100k` (`444.38 µs` vs `391.79 µs` disabled; unloaded 4-block ABBA beat `codon_jit` `402.30 µs` and `numba` `443.99 µs`).
- **Fixed `c09_list_processing` zero-safe tag guard & upgraded to portable Mojo `SIMD[DType.int64, 4]`:** CPython 3.12 encodes `0` as `lv_tag=1`, `+1`-digit as `8`, and `-1`-digit as `10`. The prior `<= UInt64(10)` guard exited the 4-way loop whenever `0` shared a chunk with a negative int (`1 | 10 = 11 > 10`), sending 94% of `c09_list_processing` (`376/400`) to the scalar tail. Raising to `<= UInt64(11)` and emitting `SIMD[DType.int64, 4]` lowered unloaded `_fc_` p50 from `0.928 µs` to `0.620 µs` (min `0.575 µs`).
- **Added `a70_str_float_gagg`:** single-pass grouped `float` aggregation by `str` key (`sum`/`sub`/`cnt_f`/`min`/`max`, optional filter, `zip` or `range(len)`, optional empty guard).
- **Added `a70_float_cond_dcomp` and `a70_str_cond_dcomp`:** filtered/affine `zip` dictionary comprehensions for `dict[int, float]`, `dict[str, int]`, and `dict[str, float]` with `Int128` overflow fallback.
- **Developer diagnostics hygiene:** added read-only `storage_and_cache` summary to `hotloop doctor --json` and `hotloop eval --json`, removed stale `"Alpha.35"` warning text in `doctor`, and surfaced Alpha.70 mode tags in `hotloop explain --json`.
- **Verification expansion:** added 32 unfamiliar holdouts (`u70_01..u70_32`; cumulative `888`), 30,000 cohort stress calls (cumulative `1,231,000`), and equivalent-output HTTP/ASGI parity benchmarking.

---

## Cumulative Improvements Across Alpha.59 – Alpha.69

### Broader Python Collection Support, Dictionary Aggregation & Comprehensions
- **Read-only `dict`/`set` auto-snapshots (Alpha.59–60, 66):** `dict[str, float]`, `dict[int, float]`, flat open-addressing `dict[str, int]` / `dict[str, float]` auto-snapshots, batched read-only `dict` C-API sum, and recoverable `_IntSnapSet` hoisting.
- **Empty set inference & `PyDict_Next` iteration (Alpha.62):** broader read-only dictionary iteration and empty-set construction.
- **Grouped aggregations & tuple/dict/list returns (Alpha.63–69):** identity-exact dedup/dict returns, conditional frequency dicts, pair/tuple returns, `dict[int, int]` / `dict[int, float]` grouped aggregations (`sum`/`sub`/`min`/`max`/`cnt`), 3-arg weighted `int` grouped aggregations, `tuple[list[float], list[float]]` partitions, and streaming 3-stat `tuple[float, float, float]` summaries. *(Negative control preserving `dict[int, int]` subtraction rejection remains enforced.)*

### Automatic Algorithm Optimization & Fusion
- **Nested & rolling passes (Alpha.59–61):** C18 nested frequency counting (including `str`/`bool`), C19 rolling sum-of-squares (including `v**2`), bitwise fusion (non-shared-predicate bitwise consecutive fusion gated off by default after cost-model evaluation), C20 branchless wrap-sum, C21 UTF-8 SIMD count, SRA proof, and constant right-shift lowering.
- **Prefix, dedup, and lookup fusion (Alpha.62–68):** C22 prefix-extrema, C23 dup-count, C24–C36 generalized fusion passes, C41 and C43–C48 passes, Pass IR representation (`hotloop/_pass_ir.py`) and planner, and cross-function / imperative helper inlining with constant folding.
- **Intermediate collection elimination & memory-aware execution (Alpha.59–66):** recoverable open-addressing/dense snapshots, `calloc` zero-init reuse, workspace reuse, 256 MiB listcomp/allocation guards, `_hl_alloc_fits` checks, and live-peak KGEN byte tracking.
- **Direct list/Unicode scanning & SIMD (Alpha.60–69):** branchless 32B AVX2 UTF-8 validator and burst decode (preserving `HOTLOOP_NO_AVX2=1` scalar parity), direct `PyList` `int`/`float` scans, compact 1-limb scan, inline vectorcall, and `@always_inline` `_fc_bx_` helpers on direct PyList reductions.
- **Adaptive algorithm selection & cost modeling (Alpha.60–69):** cost-model gating for bitwise fusion, sparse-histogram promotion threshold calibration, and disabling net-negative `a69_u32_lcg` narrowing when LLVM already emitted 32-bit `imull`.

### Incremental Compilation, Multicore & Developer Experience
- **Incremental shard cache (`hotloop/_incremental_cache.py`, Alpha.66–68):** per-function `.so` shards, dependency tracking, automatic `rt_mojoc` runtime precompilation reuse, `flock` concurrency protection, and recovery from corrupt manifests or truncated `.so` binaries.
- **Opt-in experimental worker pool (`hotloop/_parallel.py`, Alpha.67–68):** pthread-backed persistent worker pool with `fork` safety, lifecycle management, and adaptive inline fallback for small batches.
- **CLI & diagnostics (Alpha.59–69):** lazy enriched `hotloop.why()` with source location, `hotloop analyze` static AST analysis (no execution), `hotloop eval` offline local evaluation (static default, opt-in `--run`), and expanded `hotloop explain` mode attribution.

### Notable Bug Fixes & Verification Hardening (Alpha.59–69)
- Fixed dual-dtype `i64` attribution in `hotloop explain` (Alpha.59).
- Isolated `RLIMIT_AS` child tests from ASan shadow memory and switched ELF `DT_NEEDED` checks to `readelf` (Alpha.62).
- Guarded negative starts in C25 and hardened restricted re-checks (Alpha.63).
- Fixed Phase D v2 preamble/capture and C27/C28 OOB audit issues; wired C30 exact-list fast path into normal `_fc_` capsules (Alpha.64).
- Fixed Wave 2 `_pywrap_` CPython type pointer resolution and `explain` detection for `a66_hset_snap_int` / `c37` (Alpha.66).
- Made Alpha.69 tests portable with `sys.executable`-derived `HL_BIN` and `Path.home()` (Alpha.69).

---

## Known Limitations

- Linux x86-64 / GIL-enabled CPython 3.12 / Mojo 1.2.0 only.
- M1 independent external developer validation remains **OPEN**.
- `MojoJojo`, `MojoSub`, `Py2Mojo`, and `Py2Many` are not installed in the reference environment (`NOT_EXECUTED`).
- Retaining live `rdtsc` staleness checks in `_fast_dispatch.c` adds `~7–11 ns` on sub-100 ns calls.
- Benchmarks reflect a single throttled WSL2 host; see [docs/BENCHMARKS_v0.3.0-alpha.70.md](BENCHMARKS_v0.3.0-alpha.70.md) for full matrices and CIs.
