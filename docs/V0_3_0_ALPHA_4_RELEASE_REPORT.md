# Mojo Hotloop — Consolidated Engineering Report (`v0.2.1` → `v0.3.0-alpha.4`)

> **Status:** Experimental Developer Preview (`PRERELEASE` — public tag **`v0.3.0a4`**, GitHub release **`Mojo Hotloop v0.3.0-alpha.4`**, Python distribution **`0.3.0a4`** — **not** a production-certified release)  
> **Release Branch (DCO-Signed):** `v0.3.0/alpha.4-public-rc` (contains consolidated release documentation, `0.3.0a4` metadata, and rebuilt manifests corresponding to the exact release commit)  
> **Validated Code Checkpoint:** `checkpoint/v0.3.0-alpha.4` (`b0bd0c8a8a5dc44fe73855f2eb4e58b169000659`, preserved unchanged)  
> **Prior Published Baseline:** `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, `tags/v0.2.1`)  
> **Historical Alpha Checkpoints Preserved Unchanged:** `alpha.1` (`e1c2423`), `alpha.2` (`eeb54cb`), `alpha.3` (`c68dde7`), `alpha.4` (`b0bd0c8`)

---

## A. Project Overview

**Mojo Hotloop** (`mojo-hotloop`) is an offline, deterministic Python-to-Mojo ahead-of-time (AOT) transpiler (`engine="ast"`) for a documented typed Python subset. Developers decorate functions with `@hotloop` (optionally setting `strict=True` or `force_native=True`), compile native shared libraries locally using an independently installed external Mojo 1.2.0 toolchain (`hotloop build`), and invoke them through Python with automatic semantic fallback when inputs, runtime guards, or syntax fall outside the verified native contract.

- **No External AI / Cloud Runtime:** All AST analysis, Mojo codegen, compilation, and CPython C-API dispatch run 100% offline.
- **Licensing Separation:**
  - `mojo-hotloop` Python and C sources are licensed under **Apache-2.0** (`LICENSE`, `NOTICE`), Copyright 2026 Gaurav Kumar Singh and contributors.
  - The external Modular / MAX / Mojo SDK is **not** bundled or relicensed inside Mojo Hotloop wheels or sdists. Locally built native `.so` artifacts dynamically link user-installed Modular SDK runtime libraries and are governed by Modular's separate SDK terms (`docs/THIRD_PARTY_NOTICES.md`). Independent project; no endorsement or trademark license from Modular, Inc. is claimed.

---

## B. Compiler & Runtime Development (`v0.2.1` → `v0.3.0-alpha.4`)

All improvements below are verified by automated tests in `tests/` and `audit/`:

| Release Increment | Commit SHA | Verified Capabilities Added |
|---|---|---|
| `v0.3.0-alpha.1` | `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8` | CPython 3.12 C `vectorcall` dispatcher (`hotloop/_fast_dispatch.c`), `tp_weaklistoffset`, GC `tp_traverse`/`tp_clear`, 6-arg `PyCapsule` ABI, CPython 3.12 function/dict watchers (`_guard_bdicts`), safe `os.environ` lookup, 1D PEP-3118 contiguous `ndarray`/`array.array`/`memoryview` pinning (`float64`/`int64`), bounded-int interval prover (`_opt_analysis.py`), UTF-8 `_ByteSpan` + AVX2 trigger scan, UCS1/UCS2/UCS4 char reads, preallocated slice-list `list[str]` C-API materialization (`chunks[0] is text`), stack-allocated DP row pools (`_st_`/`stack_allocation`), static return-origin elision |
| `v0.3.0-alpha.2` | `eeb54cb244810fb1667192d420ce36842c7b04e6` | `_ByteBuf` inline stack buffer (`128B`) + `HOTLOOP_MIN_SEQ_LEN` qualification, interprocedural helper sequence bounds propagation, single-char ASCII slice materialization + exact CPython identity reuse (`chunks[0] is text`), `_str_join` lowering (`tests/test_alpha2_unseen.py`) |
| `v0.3.0-alpha.3` | `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5` | Simultaneous tuple unpacking & swaps (`a, b = b, a + b`), `enumerate(it, [start])` (`continue`-safe stepping & array bounds elision), `sum()` / `any()` / `all()` reductions (lists & fused generators), typed list comprehensions (`for`/`if`, multi-generator, lexical isolation), `break`/`continue` parity (`tests/test_alpha3_unseen.py`) |
| `v0.3.0-alpha.4` | `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659` | **Step 2:** Constant-folded `LOAD_CONST`/`RETURN_CONST` tuple element provenance (`_provenance.py`, `_return_origin.py`), `zip()` & `zip(..., strict=True)` with `break`-safe exhaustion tracking (`_loop_broke_vars`), `min()`/`max()` (1-iterable & N-arg, `default=`, `key=` with builtin/`lambda`/helper, empty `ValueError`, IEEE `-0.0`/`NaN` first-wins parity). **Step 3:** Always-on `tree_shake_preamble` (`-29%` to `-40%` compile speedups; `-9,081` generated lines across 8 examples) + optional verified `hotloop_rt.mojoc` cache (`HOTLOOP_PRECOMPILE=1`) with SHA-256 manifest, `verify_cache_directory`/`verify_cache_file`, `fcntl.flock`, corruption rebuilds, and standalone fallback. **Step 4:** `_checked_div` `llvm.expect.i1` + direct raise (`+1.4%` Quant vs baseline), `_ByteBuf` `256B` inline stack (`+1.8%` `pii/short`), `@always_inline` on `slice_list_str` & single-caller non-bounded `_native_return_origin_*` (`+4.4%` `rag/small`), zero-guard fast path in `HotloopDispatcher_vectorcall` (`tests/test_alpha4_unseen.py`) |

**Cache Security & Ownership Guarantees:**
- Cache directories (`__mojocache__/` and `HOTLOOP_RUNTIME_CACHE_DIR`) enforce owner UID, reject symlinks, and reject group/world-writable (`0o022`) modes (`verify_cache_directory` / `verify_cache_file`).
- Binary/package manifests bind source SHA-256, generated Mojo SHA-256, compiler version, host ABI (`CPython 3.12.16` `pylong30` `linux-x86_64`), toolchain SDK file hashes, and compiler flags (`-O3 --fp-mode contract=off`).
- Corrupted ELF/.mojoc/manifest files or unsafe cache permissions automatically fail safe (Python fallback for user `.so`, or standalone tree-shaken `.mojo` build for `.mojoc`).

---

## C. Seven Real-World Business Workloads

All seven canonical examples verify against pure Python and strict competitors via `examples/*/verify.py` (**7,220 total checks, 0 mismatches**):

1. **Quantitative Backtesting (`examples/quant_backtest`)**: Trailing-stop strategy simulation (`100k` ticks, LCG RNG, scalar loop) — `1,117` checks passed natively (`0` fallbacks).
2. **AR Spatial 3D (`examples/ar_spatial`)**: Closest 3D vertex to ray across small/medium/large 1D contiguous `ndarray` coordinates — `1,010` checks passed (`950` default-native `ndarray`, `1,010` forced-native).
3. **Geospatial Distance (`examples/geo_distance`)**: Sequential Haversine trajectory distance accumulation over GPS coordinate arrays — `1,014` checks passed (`993` default-native `ndarray`, `1,014` forced-native).
4. **OCR Fuzzy Matcher (`examples/ocr_matcher`)**: Bounded/banded Levenshtein candidate matching (`stack_allocation` DP row pools, `unicode` support) — `1,020` checks passed (`1,020` forced-native + default `list[str]` fallback policy verified).
5. **PDF Text Cleaner (`examples/pdf_cleaner`)**: Hyphenation repair, `\f` normalization, `Page N` stripping, whitespace collapsing via `_ByteSpan` / `_ByteBuf` — `1,020` checks passed (`1,020` native, `0` fallbacks).
6. **PII Scrubber (`examples/pii_scrubber`)**: PAN, Luhn credit-card, Verhoeff Aadhaar, and phone redaction via SIMD byte-stream trigger scanning and `.rodata` tables — `1,019` checks passed (`1,019` native, `0` fallbacks).
7. **RAG Document Chunker (`examples/rag_chunker`)**: Overlap-aware boundary chunking (`list[str]` C-API slice materialization) — `1,020` checks passed (`1,022` default-native executions, `0` mismatches).

---

## D. Competitive Performance & Methodology (`b0bd0c8`)

### Methodology & Runtime Separation
- **Measured Platform:** Linux `x86_64` (`6.6.87.2-microsoft-standard-WSL2`, Ubuntu 24.04), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`.
- **Strictly Separated Baselines (Matched Input Contracts & Valid Output Parity):**
  1. **Python-Callable Mojo Hotloop (`@hotloop`):** End-to-end Python call latency through `HotloopDispatcher_vectorcall` + `PyCapsule` + native Mojo `.so` + Python return boxing (`p50` / `p95` / `p99` across `21` interleaved GC-disabled trials, plus `31`-round close re-checks). Does **not** omit Python call/FFI/guard overhead.
  2. **Ordinary Python:** Pure CPython `3.12.16` `_original` reference implementation.
  3. **Numba (`0.68.1`):** Warm `@njit(nopython=True)` LLVM JIT Python-callable baseline (`quant_backtest`, `ar_spatial`, `geo_distance`; JIT compile excluded from steady-state `p50`).
  4. **NumPy (`2.5.4`):** Vectorized C-BLAS/ufunc baseline (`ar_spatial`, `geo_distance`).
  5. **RapidFuzz (`3.14.6`):** Compiled C++ `rapidfuzz.distance.Levenshtein` library (`ocr_matcher`).
  6. **Optimized C/C++ Extensions (`gcc`/`g++ 13.3.0 -O3 -march=native`):** Hand-written `METH_O` C++20 extension (`pdf_cleaner`, `pii_scrubber`) and `METH_FASTCALL` C extension (`rag_chunker`).
  7. **Codon JIT (`@codon.jit`) & Standalone Codon Native (`codon build -release`):** Not installed in the current environment; historical `v0.1.0` (`0.17.0`) numbers exist only in [`benchmarks/canonical_benchmarks_v0.1.0.json`](../benchmarks/canonical_benchmarks_v0.1.0.json) (`docs/BENCHMARKS.md`) under a separate contract and are **never** equated with Python-callable Mojo Hotloop execution or current Alpha.4 claims.

### Revalidated 20-Case Scorecard (`b0bd0c8`, Interleaved 21-Round & 31-Round)
Process peak RSS during `bench_alpha4_full.py` = `180,612 KB`:

| Case | Backend (`def` / `frc`) | Mojo p50 (µs) | Mojo p95 / p99 (µs) | Fastest Valid Competitor | Comp p50 (µs) | Ratio (Comp / Mojo) | Outcome |
| :--- | :--- | ---: | ---: | :--- | ---: | ---: | :--- |
| `quant_backtest/ticks_100k` | `native` | 727.850 | 1135.602 / 1523.860 | `numba` | 701.558 | `0.964x` *(idle run: `448.79` vs `437.44`, `0.975x`; paired opt `409.48` vs `400.94`, `0.979x`)* | Loss (`~2–3.6%`) |
| `ar_spatial/small` | `native` | 1.534 | 2.500 / 4.214 | `numba` | 2.684 | **`1.749x`** | **Win** |
| `ar_spatial/medium` | `native` | 4.423 | 6.640 / 7.199 | `numba` | 13.323 | **`3.013x`** | **Win** |
| `ar_spatial/large` | `native` | 30.920 | 48.635 / 49.000 | `numba` | 106.710 | **`3.451x`** | **Win** |
| `geo_distance/short` | `native` | 6.488 | 10.005 / 10.296 | `numba` | 8.296 | **`1.279x`** | **Win** |
| `geo_distance/medium` | `native` | 55.848 | 60.456 / 67.006 | `numba` | 72.154 | **`1.292x`** | **Win** |
| `geo_distance/large` | `native` | 500.475 | 521.100 / 532.690 | `numba` | 664.890 | **`1.329x`** | **Win** |
| `pdf_cleaner/small` | `native` | 4.488 | 8.028 / 8.107 | `cpp_O3` | 6.900 | **`1.537x`** | **Win** |
| `pdf_cleaner/medium` | `native` | 46.463 | 81.194 / 83.515 | `cpp_O3` | 68.665 | **`1.478x`** | **Win** |
| `pdf_cleaner/large` | `native` | 455.195 | 550.760 / 567.960 | `cpp_O3` | 674.175 | **`1.481x`** | **Win** |
| `pii_scrubber/empty` | `native` | 0.117 | 0.120 / 0.122 | `cpp_O3` | 0.086 | `0.730x` | Loss (`-31 ns`) |
| `pii_scrubber/short` | `native` | 0.409 | 0.654 / 0.777 | `cpp_O3` | 0.314 | `0.769x` | Loss (`-95 ns`) |
| `pii_scrubber/medium` | `native` | 34.668 | 40.760 / 43.619 | `cpp_O3` | 45.883 | **`1.323x`** *(idle run: `1.432x`)* | **Win** |
| `pii_scrubber/large` | `native` | 391.490 | 454.160 / 538.105 | `cpp_O3` | 731.715 | **`1.869x`** | **Win** |
| `ocr_matcher/small` | `native` / `native` | 1.483 *(frc: 1.489)* | 1.901 / 3.483 | `rapidfuzz` | 4.854 | **`3.273x`** *(31-rd: **`3.252x`**)* | **Win** |
| `ocr_matcher/medium` | `native` / `native` | 14.240 *(frc: 14.525)* | 15.957 / 16.870 | `rapidfuzz` | 40.297 | **`2.830x`** *(31-rd: **`2.692x`**)* | **Win** |
| `ocr_matcher/large` | `native` / `native` | 66.950 *(frc: 67.675)* | 90.600 / 93.125 | `rapidfuzz` | 391.312 | **`5.845x`** *(31-rd: **`5.974x`**)* | **Win** |
| `rag_chunker/small` | `native` / `native` | 0.845 *(frc: 0.888)* | 1.252 / 1.347 | `c_ext` | 0.769 | `0.910x` *(31-rd: `0.934x`)* | Loss (`~6–9%`) |
| `rag_chunker/medium` | `native` / `native` | 5.870 *(frc: 6.003)* | 8.233 / 9.832 | `c_ext` | 5.841 | `0.995x` *(31-rd frc: `1.000x`)* | **Near Tie** |
| `rag_chunker/large` | `native` / `native` | 41.970 *(frc: 41.495)* | 44.360 / 44.540 | `c_ext` | 41.775 | `0.995x` *(frc: **`1.007x`**; 31-rd def: `0.990x`)* | **Near Tie** |

**Summary across 20 cases:** **14 clear wins**, **2 near ties**, **4 losses** (exact numbers reproduced cleanly; absolute µs vary across thermal/WSL2 CPU states, so paired interleaved ratios determine outcomes).

### Unseen General Python Workloads (`b0bd0c8`, vs Pure Python)
- `fib_pair(n=80)` (tuple swap): `0.467 µs` vs `4.345 µs` (**9.30x**)
- `weighted_dot_enum(500)` (`enumerate`): `8.617 µs` vs `53.114 µs` (**6.16x**)
- `sum_any_all_logic(500)` (`any`/`all`/`sum` genexp): `6.887 µs` vs `54.221 µs` (**7.87x**)
- `comp_nested_sum(50x20)` (filtered nested comprehension + `sum`): `6.423 µs` vs `78.437 µs` (**12.21x**)
- `alpha4_zip_dot(500)` (`zip(..., strict=True)`): `10.323 µs` vs `40.013 µs` (**3.88x**)
- `alpha4_minmax_sum(500)` (`min`/`max`/`key=abs`): `6.638 µs` vs `29.018 µs` (**4.37x**)

### Cold Compilation Efficiency & Code-Size Reduction
- Tree-shaken preamble generation (`tree_shake_preamble`) eliminated `-9,081` generated `.mojo` lines across the 8 canonical examples (`quant_backtest` `2,017L -> 420L`, `pdf_cleaner` `2,104L -> 1,024L`, `rag_chunker` `2,249L -> 1,191L`, `add1` `< 350L`).
- 3-round paired compilation A/B (`bench_step3_3round.py`):
  - `add1`: full `3.646s` -> tree-shaken `2.380s` (**-34.7%**)
  - `quant_backtest`: full `3.239s` -> tree-shaken `1.954s` (**-39.7%**)
  - `ocr_matcher`: full `4.121s` -> tree-shaken `2.918s` (**-29.2%**)
- Warm `__mojocache__` SHA-256 verification hit latency: `35.9 ms`–`298.3 ms` across the 7 canonical applications (`bench_alpha4_full.py`); optional `HOTLOOP_PRECOMPILE=1` builds/reuses `hotloop_rt.mojoc` (`180,970` bytes, `~3.1–3.3s` one-time precompile at `160.2 MB` child RSS).

---

## E. Quality Gates, Security & Honest Limitations

- **Test & Verification Summary (Verified on `checkpoint/v0.3.0-alpha.4` `b0bd0c8` and Revalidated on `v0.3.0/alpha.4-public-rc` with `0.3.0a4`):**
  - `pytest -q`: **416 passed, 0 failed, 0 skipped** (`79` expected fallback warnings).
  - Canonical `examples/*/verify.py`: **7,220 / 7,220 passed**, `0` mismatches.
  - Legacy `examples/numpy_vector/verify.py` (disclosed separately, excluded from the `7,220` canonical count): **`30/34` forced-native fallback mismatches** (`python_fallback_slower` on small contiguous `ndarray` sizes `< 64` without `force_native=True`, and `python_fallback_semantics` preserving NumPy `numpy.float64` scalar return semantics on `n == 1` rather than coercing to boxed Python `float`).
  - `tools/check_math_semantics.py`: **15/15** cases, `0` mismatches (`release_blocked=false`).
  - `tools/run_m0_reference.py` (`reference/m0-v2`): **25/25** positive (`24` built, `14` default native, `19` forced native, `0` failures); `--no-build` negative control exited non-zero as expected.
  - `audit/test_cache_invalidation.py`: `6 passed`; `tests/test_generalization_e6.py` + `tests/test_generalization_holdout_e8.py`: `12 passed`.
  - Offline sdist (`mojo_hotloop-0.3.0a4.tar.gz`, zero `.so`/`.mojoc`/`audit/` leakage) + wheel (`mojo_hotloop-0.3.0a4-cp312-cp312-linux_x86_64.whl`, zero bundled Modular SDK binaries) installed with `pip install --no-deps --no-index`, executed natively, and cleanly fell back to Python when `hotloop._fast_dispatch` was blocked.
  - `PYTHONMALLOC=debug python3 -X dev`: clean teardown across all 7 applications; 8-thread `78,400`-call concurrency stress (`+0.38 MB` RSS delta).
  - Detached worktree recovery verified cleanly (`hotloop build` + `quant_backtest/verify.py` `1,117/1,117`).
- **Known Limitations & Release Provenance:**
  - **DCO & Branch Provenance:** All 23 commits on `v0.3.0/alpha.4-public-rc` (`v0.2.1..HEAD`) carry maintainer author/committer identity and `Signed-off-by: Gaurav Kumar Singh <gorky117@gmail.com>`. Preserved immutable local checkpoints `checkpoint/v0.3.0-alpha.1`–`alpha.4` (`e1c2423`..`b0bd0c8`) and backup branch `backup/v0.3.0-alpha.4-rc-pre-dco` (`2015e18b`) remain untouched; public release tag `v0.3.0a4` is distinct from local engineering tag `v0.3.0-alpha.4`.
  - **Alpha.5/Alpha.6 Carry-Forward:** `checkpoint/v0.3.0-alpha.5` (`214033de`) and `v0.3.0/alpha.6-engineering` (`ab9e85de`) remain preserved locally; after `v0.3.0a4` release completion, Alpha.5/Alpha.6 commits will be cleanly replayed onto the DCO-signed `v0.3.0/alpha.4-public-rc` history without losing or duplicating work.
  - **Remaining Performance Gaps:** Fixed vectorcall/guard/unboxing dispatch (`~30–95 ns`) on `pii_scrubber/empty`, `pii_scrubber/short`, and `rag_chunker/small`, plus `ZeroDivisionError` & `--fp-mode contract=off` inside `quant_backtest/ticks_100k` (`~2–3.6%` behind Numba).
  - **Scope Limits:** Qualified strictly for Linux `x86_64` GIL CPython `3.12.16` + Mojo `1.2.0`; general Python objects (`dict`, `set`, arbitrary classes, `yield`, `try`/`except`, `*args`/`**kwargs`) fall back cleanly to Python.

---

## F. Roadmap Toward Alpha.5 and Maturity

Development continues cumulatively on `v0.3.0/alpha.5-engineering` / `v0.3.0/alpha.6-engineering`, preserving `checkpoint/v0.3.0-alpha.4` intact:
1. Reduce fixed CPython vectorcall / `PyLong` small-int unboxing / indirect `_hl_uraw` & `_hl_mat` overhead on `rag_small`, `pii_empty`, `pii_short`, and close `quant_backtest` vs Numba while preserving exact Python exceptions/semantics.
2. Expand unseen-function native support (e.g., `sorted()`/`reversed()`, `.count()`/`.index()`, relational slice bounds, additional comprehensions/iterators).
3. Complete hosted CI verification on `v0.3.0/alpha.4-public-rc`, publish `v0.3.0a4`, and carry forward DCO-signed Alpha.5/Alpha.6 engineering onto the published `v0.3.0a4` base.
