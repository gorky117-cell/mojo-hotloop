# Mojo Hotloop `v0.3.0-alpha.30` — Experimental Developer Preview

> **Release Designation:** **GitHub Pre-release (`Experimental Developer Preview`, `0.3.0a30`)**  
> **Release Branch:** `v0.3.0/alpha.30-public-rc` (promoted from validated checkpoint `checkpoint/v0.3.0-alpha.30` at `b354a98e9cd83ab723df7971c719391e5154d4a0`)  
> **Prior Published Prerelease (Immutable):** [`v0.3.0a20`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20) (`46e3b5c`)  
> **Proposed Public Tag:** `v0.3.0a30`  
> **Consolidated Readiness Report:** [`docs/V0_3_0_ALPHA_30_RELEASE_READINESS.md`](docs/V0_3_0_ALPHA_30_RELEASE_READINESS.md)

> **Experimental Status Disclaimer:** Mojo Hotloop is an independent, Apache-2.0 open-source experimental compiler project — **not** production-certified, universally memory-safe across arbitrary host inputs, or commercially validated. Always benchmark and validate on your own workloads.

---

## 1. Summary of Changes Since `v0.3.0a20` (`Alpha.21` → `Alpha.30`)

This developer preview consolidates **ten cumulative engineering releases (`Alpha.21`–`Alpha.30`)** on top of `v0.3.0a20` while keeping the same offline, deterministic Python-to-Mojo transpiler architecture and M0–M6 strategic roadmap (no Rust integration, no external AI APIs):

- **Compiler Architecture & Runtime Dispatch:**
  - Restored out-of-line `hl_vectorcall_full_tail` in `_fast_dispatch.c`, shrinking `HotloopDispatcher_vectorcall` from `0x297` to `0x15e` (`350 B`) while retaining full `PyFunction_AddWatcher`, `_guard_bdicts`, stale-cache, ownership, and strict checks.
  - Added inline CPython refcounting fast paths, branchless `int` unboxing, invariant-TSC staleness gating (with `HOTLOOP_NO_RDTSC=1` / `CLOCK_MONOTONIC_COARSE` fallback), packed gate flags, cached empty ASCII Unicode returns, fast exact-`list` return dispatch, and **`31.8 ms` median package import** (down from ~`181 ms` pre-Alpha.23).
- **Generalized Python Coverage & Memory Safety:**
  - Read-only and qualified writable 1D strided PEP-3118 `numpy.ndarray`/`memoryview` kernels (`_sptr_*`, `_hl_gather4_*`, `verify_strided_extent`, `verify_buffer_owner`), read-only `List` `unsafe_ptr()` bounds-check elimination, Int64 SIMD overflow recovery, AVX2/witness-interval Unicode narrowing (`UCS-4 → UCS-1/ASCII`), and 11 additional `math` functions (`sinh`, `cosh`, `tanh`, `asin`, `acos`, `atan`, `expm1`, `log1p`, `log2`, `log10`, `copysign`).
  - Local non-escaping `set[int|str]` (constructors, literals, comprehensions, order-sensitive iteration protection), cross-entry `ast.Dict` unification (`> 2**53` and mixed-numeric safety guards) + `del dict[k]` / `del list[i]` preserving exact `KeyError(k)` and `IndexError` args, tuple-returning internal helpers (`_native_return_origin_<helper>`), CPython-stable `sorted(..., key=..., reverse=...)` with NaN safe fallback, `list`/pointer slicing `xs[start:stop:step]` (with local slice-mutation rejection), and `list.extend()` on `range`, generators, tuples, and self-aliases.
- **Automatic Profitability Routing (`Alpha.30`):**
  - Static AST cost model (`_compute_perf_profile_v2`) inspects loop nesting, loop string-parsing/casting calls (`.strip()`, `.split()`, `.startswith()`, `int()`, `float()`, `ord()`), local hash tables (`dict`/`set`), `sorted()`, and slices to automatically keep per-element string-parsing loops (`csv_extract_ints_sum(100)` `13.23x`, `def_token_strip(16)` `4.95x`) and multi-pass numeric loops (`quantile_trimmed_energy(120)` `2.01x`) native by default, while routing small C-builtin-dominated collection workloads (`sorted()`, slice-only sums, short pure-dict/set `list[str]` loops) to `python_fallback_slower` with actionable `HotloopFallbackWarning` guidance (`force_native=True`, `HOTLOOP_STRICT_PERF=1`). Also emits deduplicated warnings on incompatible buffer layouts (`HOTLOOP_INCOMPATIBLE_LAYOUT`).

---

## 2. Supported Python Syntax (High-Level Summary)

Full specification in [`docs/SUPPORTED_SYNTAX.md`](docs/SUPPORTED_SYNTAX.md):
- Fixed-signature typed functions with `int`, `float`, `bool`, `str`, `list[T]`, `tuple[...]`, and PEP-3118 1D contiguous/strided `numpy.ndarray`/`array.array('d'|'q')`/`memoryview`.
- Local non-escaping `dict` and `set` (constructors, literals, comprehensions, `del`, safe indexing), `sorted(..., key=..., reverse=...)`, `xs[start:stop:step]` read slicing, `list.extend()`, `zip(..., strict=...)`, `enumerate()`, `reversed()`, generator reductions (`sum`/`any`/`all`), internal tuple-returning helpers, `str` methods, and `math.*` / checked integer arithmetic.
- Unsupported constructs (`dict` parameters/returns, escaping `set`s, arbitrary user classes, `yield`, `try`/`except`, `*args`/`**kwargs`, `math.floor`/`math.ceil`, 2-arg `round`, 2D+ arrays, local slice assignment) automatically fall back to exact Python (`strict=True` / `HOTLOOP_STRICT=1` raises `HotloopNativeExecutionError`).

---

## 3. Reproducible Benchmark Results & Methodology (`e70d019` + `b354a98` Reconciliation)

**Methodology:** Executed on Ubuntu 24.04 WSL2 (`Linux-6.6.87.2-microsoft-standard-WSL2-x86_64-with-glibc2.39`), Intel Core i5-8265U (8 vCPUs), CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)` (`-O3 --fp-mode contract=off`), NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, GCC/G++ `13.3.0`, Codon `0.20.8`. Interleaved 21-round medians (`31` paired rounds for close-margin comparisons; `n=4/8/10` ABBA subprocess blocks against `checkpoint/v0.3.0-alpha.29`). Compiled binaries (`fast.mojo` → `.so`) are bit-identical between `e70d019` and `b354a98`.

### Canonical Seven Applications (`20` Cases)
| Application | Workloads | Hotloop vs CPython | Hotloop vs Codon `--pyext` | Hotloop vs Fastest Python-Facing Specialist | Standalone Codon (Separate, non-Python) |
|---|---|---|---|---|---|
| `quant_backtest` | `ticks_100k` | **63.6x** (`433.4 us` vs `27.55 ms`) | **1.11x** | **Parity (`0.996x` 31r)** vs Numba (`370.7 vs 369.2 us`, CI `[0.982, 1.005]`) | Hotloop faster (`433.4 vs 563.8 us` / `409.0 us` quiet) |
| `ar_spatial` | `small/med/large` | **47.4x–192.4x** | **14.1x–40.6x** | **1.92x–3.18x** vs Numba (`59x–77x` vs NumPy) | Standalone faster on `small` (`0.34–0.49 vs 0.72 us`); Hotloop faster `med/large` |
| `geo_distance` | `short/med/large` | **27.9x–36.1x** | **5.29x–6.35x** | **3.23x–3.52x** vs Numba/NumPy | Hotloop faster `3/3` (`2.7x–4.6x`) |
| `pdf_cleaner` | `small/med/large` | **48.2x–54.0x** | **10.1x–17.4x** | **1.38x–1.51x** vs `g++ -O3` (`33x–36x` vs `regex`) | Hotloop faster `3/3` (`10x–20x`) |
| `pii_scrubber` | `empty/short/med/large` | **1.87x–174.5x** | **1.74x–50.96x** | **`empty`: `0.886x` loss (`48.8 vs 43.2 ns`, CI `[0.867, 0.941]`)**; `short`: **1.127x (31r)**; `med/large`: **1.48x–1.54x** vs `g++ -O3` | Hotloop faster on `short/med/large` (`36x–58x`) |
| `ocr_matcher` | `small/med/large` | **44.7x–84.2x** | **6.90x–18.88x** | **3.25x–3.99x** vs RapidFuzz (`small/med`); **6.90x** vs `--pyext` (`large`) | Hotloop faster `3/3` (`11x–18x`) |
| `rag_chunker` | `small/med/large` | **3.89x–6.25x** | **8.90x–11.58x** | **1.075x–1.112x (31r)** vs C extension (`c_ext`, CI > `1.061x`) | Standalone faster (`~0.50–0.95 / 3.01–5.50 / 14.55–27.74 us`) |

- **Win Counts Reconciled:** **`20/20`** vs CPython, **`20/20`** vs Codon `--pyext`, **`20/20`** vs `@codon.jit` (standalone JIT runner, separate), **`19/20`** raw 21-round point median wins vs fastest Python-facing competitor (**`18/20`** favorable cases after close-margin reconciliation: `quant_backtest/ticks_100k` 31-round statistical near-parity `0.996x` CI95 `[0.982, 1.005]` vs Numba `0.68.1`, and `pii_scrubber/empty` confirmed loss `0.886x` CI95 `[0.867, 0.941]` vs `g++ -O3`; individual confidence intervals are not claimed across all 18 raw favorable cases), and **`16/20`** against standalone `codon_bench_native` (reported separately; standalone non-Python Codon retains advantages on `ar_spatial/small` and all three `rag_chunker` cases `small`/`medium`/`large`).
- **Additional NumPy Workload (`numpy_vector`):** Parity with Numba (`4.49 vs 4.34 us`, `54.98 vs 53.79 us`, `277.76 vs 280.87 us`), **`92.6x–94.6x`** over pure-Python ndarray loops. `ar_spatial_list` and `geo_distance_list` run `native` by default (`27x–66x` vs CPython lists).
- **Internal Pipelines & Holdouts:** **`14/14`** internal real-world pipelines run `native` by default (`2.09x–60.23x` vs CPython, `1.21x–10.02x` vs Codon `--pyext`); **`90` evaluated internal holdouts** (`83` historical holdouts + `7` Alpha.30 unfamiliar functions verified; `5/5` slow historical holdouts cleanly select `python_fallback_slower` under default `@hotloop`; `csv_extract_ints_sum(100)` executes `native` at `13.23x`).
- **Alpha.29 → Alpha.30 Paired Stability (`checkpoint/v0.3.0-alpha.29`, `41` metrics):** **`0`** confirmed regressions across all runs (`CoV <= 0.060` across all 41 tracked metrics under quiet CPU, resolving all 41 as `PRACTICALLY_EQUIVALENT` or `NON_INFERIOR` on those metrics without claiming universal non-inferiority across all code paths; an earlier run encountered a `31%` host load spike yielding 19 noisy inconclusive intervals prior to quiet-CPU resolution).

---

## 4. Correctness, Safety & Installation Evidence

- **Exact Final-RC Verification (hosted CI & Option A verification on the exact tagged RC revision):**
  - Full pytest suite: **`568 passed, 118 warnings`** (`0` defects; all `118` classified as `27` profitability, `72` expected security/cache/semantic fallback, `15` Int64 overflow, `3` NumPy `RuntimeWarning`, and `1` lone surrogate).
  - **`7,220/7,220`** canonical checks (`0` mismatches, native), **`34/34`** NumPy checks (`0` mismatches), **`15/15`** math semantics parity checks (`release_blocked: false`), **`6/6`** cache invalidation checks, and **`M0-v3`** positive (`25/25` build, `15` default, `20` forced) + negative (`0` default, `55` expected failures) controls.
  - Non-editable `installed-suite` verification (`10` passed), clean wheel/sdist offline installation (`python_fallback` when Mojo absent; `native` when built cleanly), native CI smoke preflight, and detached `8/8` example recovery.
- **Runtime-Identical Predecessor RC Verification (`d6f89cb71d103512157bc849c87d5fdd189470c7`; identical `hotloop/` compiler, C dispatcher, and runtime source):**
  - **`390/390`** exception parity checks and **`81 passed`** under genuine non-AVX2 (`HOTLOOP_NO_AVX2=1`, `AVX2_STATUS: (1, 1, 0)`).
  - **Targeted Memory & Sanitizer Gates (not universal memory-safety proof):** `-fsanitize=address,undefined` passed **`134 passed, 54 warnings`** (`0` defects), `LSan detect_leaks=1` exited `0` (`0` frames in `_fast_dispatch`), and `PYTHONMALLOC=debug -X dev` (`225,000` cumulative calls) recorded **`0 KB`** mid-to-end RSS plateau growth.
- **Installation & Compatibility Matrix:**
  - **Actually tested host environment:** Ubuntu 24.04 LTS Linux `x86_64` (`glibc 2.39`, WSL2 & GitHub Actions `ubuntu24`), GIL-enabled CPython **`3.12.16`**, externally installed **Mojo `1.2.0 (2016d0cd)`** (`pip install mojo==1.2.0`).
  - **Observed ELF symbol requirement (binary wheel):** `hotloop/_fast_dispatch.cpython-312-x86_64-linux-gnu.so` links `libc.so.6` with highest observed symbol version `GLIBC_2.34` (untested older or intermediate Linux distributions are not claimed as broadly compatible).
  - **Runtime deps:** None (`dependencies = []`); `numpy>=1.24` optional (`[numpy]`).
  - **No SDK Redistribution:** Wheel (`cp312-cp312-linux_x86_64`) and sdist contain zero Modular SDK libraries and fall back cleanly to Python when Mojo/NumPy/`_fast_dispatch.so` are absent. See [`README.md`](README.md) Quickstart and [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md).

---

## 5. Known Limitations & Independent External Testing Invitation (M1)

1. **Known Performance Losses & Conservative Fallbacks:** `pii_scrubber/empty` trails `g++ -O3` (`0.886x` due to Python call boundary); standalone non-Python `codon_bench_native` leads `rag_chunker` and `ar_spatial/small`; multi-list functions pairing a primary list with a tiny filter list (`allow=["a","b"]`) currently fall back conservatively when any list argument falls below `min_lst`.
2. **Invite for Independent Evaluation (M1 Pending):** Internal acceptance is **not** M1 external validation. We explicitly invite at least **two independent non-maintainer Python/Mojo developers** to test their own unfamiliar functions on Linux/WSL2 following [`docs/EXTERNAL_TESTING_GUIDE.md`](docs/EXTERNAL_TESTING_GUIDE.md) and submit feedback via our External Evaluation template (`.github/ISSUE_TEMPLATE/external_evaluation.md`).
3. **License & Ownership:** Apache-2.0 (`LICENSE`, `NOTICE`, [`docs/THIRD_PARTY_NOTICES.md`](docs/THIRD_PARTY_NOTICES.md)). Clean-room engineering; Modular Mojo is user-installed separately under Modular's terms.
