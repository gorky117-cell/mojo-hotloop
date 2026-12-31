# Mojo Hotloop `v0.3.0a70` — Experimental Prerelease

> **Experimental developer evaluation prerelease — not production-ready.**
> Independent external developer validation (M1) remains **OPEN**. Protected `main` remains on `v0.2.1`.

Mojo Hotloop compiles supported `@hotloop`-decorated Python functions into native Mojo shared libraries, caches SHA-256-verified artifacts, and transparently falls back to CPython whenever native execution is incompatible, overflows, or cannot preserve Python semantics.

## Highlights Since `v0.3.0a58`

This clean squashed prerelease consolidates **Alpha.59 through Alpha.70** (see [full cumulative changelog](docs/CHANGELOG_A58_TO_A70.md)):

- **Broader collections, fusion, and algorithmic optimization:** read-only `dict`/`set` auto-snapshots, grouped `int`/`float` aggregations (`int` and `str` keys), filtered/affine `zip` dictionary comprehensions, Pass IR planner, cross-function/helper inlining, and incremental per-function shard caching (`~9.81 ms` unchanged, `~1.93s` single-function edit).
- **Alpha.70-specific fixes & passes:** reverted regressive `quant_backtest` LICM passes (recovered `391.79 µs` vs `444.38 µs` in 5-way `_fc_` tests); fixed CPython 3.12 zero-safe `lv_tag <= 11` guard and upgraded `c09_list_processing` to portable Mojo `SIMD[DType.int64, 4]`; added `a70_str_float_gagg`, `a70_float_cond_dcomp`, and `a70_str_cond_dcomp`.
- **Developer diagnostics:** `hotloop doctor --json` and `hotloop eval --json` include read-only `storage_and_cache` diagnostics; static `hotloop analyze`/`explain`/`eval` never execute user code (opt-in `--run` runs trusted code in a temp directory).
- **Opt-in experimental multicore:** pthread worker pool (`hotloop._parallel`, off by default) reached `2.409×` on `64×64KB` document batches (`0.98×` adaptive inline on `32×3KB`).

## Verified Benchmark Snapshot

Full tables, confidence intervals, and caveats: [docs/BENCHMARKS_v0.3.0-alpha.70.md](docs/BENCHMARKS_v0.3.0-alpha.70.md) (`benchmarks/evidence/v0.3.0a70_summary.json`).

- **20-case canonical scorecard:** `20/20` raw wins vs CPython, `20/20` vs Codon pyext, `19/20` vs Codon JIT, `18/20` vs strongest tested Python-facing alternative.
- **Cython 3.3.2 20-workload interleaved ABAB:** `18/20` raw median wins, `16/20` CI95-supported wins (`c09_list_processing` raw `1.111×`, CI `[0.986, 1.198]` crosses parity — not statistically established).
- **Equivalent-output local HTTP/ASGI (`c=8`, SHA-256 parity across all 3 engines):** `mixed` `1,446.1` vs `398.4` (CPython) vs `879.2` (equivalent regex) req/s; `large` `1,213.5` vs `58.6` vs `275.2` req/s.
- **Paired ABBA stability:** `0 CONFIRMED_REGRESSION` across all 5 historical baselines (`a69`, `a68`, `v0.3.0a58`, `v0.3.0a44`, `v0.3.0a30`), with thermal throttling leaving several CIs `INCONCLUSIVE`.

## Requirements & Known Limitations

- **Supported environment:** Linux x86-64 (Ubuntu 24.04 / WSL2, glibc 2.39), GIL-enabled CPython 3.12, separately installed **Mojo 1.2.0 (`2016d0cd`)**, and `gcc`/`g++`.
- **Runtime libraries required:** generated `.so` files link `libKGENCompilerRTShared.so`, `libMSupportGlobals.so`, and `libAsyncRTRuntimeGlobals.so` from your local Mojo runtime.
- **Not validated:** native Windows, macOS, ARM64, free-threaded Python.
- **Not executed:** `MojoJojo`, `MojoSub`, `Py2Mojo`, and `Py2Many` (not installed locally).
- **Try it & share feedback:** [docs/QUICKSTART.md](docs/QUICKSTART.md) and [docs/M1_EVALUATION_KIT.md](docs/M1_EVALUATION_KIT.md). Zero telemetry; no source upload required.

Licensed under Apache-2.0 (`LICENSE`, `NOTICE`). Independent project, not affiliated with Modular, Inc.
