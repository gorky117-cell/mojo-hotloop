# Mojo Hotloop `v0.3.0-alpha.30` — Release Notes (DRAFT — Pending Founder Authorization)

> **Status:** **CANDIDATE PRERELEASE — NOT YET AUTHORIZED FOR PUBLIC RELEASE**  
> **Evaluated Branch / Metadata:** `v0.3.0/alpha.30-engineering` (`0.3.0a30.dev0`, verified runtime/compiler revision `e70d019eaa30b6f5606d4dd10e985a9c68d03a48`)  
> **Prior Published Prerelease (Immutable):** [`v0.3.0a20`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20) (`46e3b5c`)  
> **Validated Internal Baseline:** `checkpoint/v0.3.0-alpha.29` (`b749ac809cbc47b788d7d0c881e7441a0e796b69`)  
> **Target Public Prerelease Tag (Upon Approval Only):** `v0.3.0a30` (`mojo-hotloop==0.3.0a30`, Experimental Developer Preview)  
> **Consolidated Readiness Report:** [`docs/V0_3_0_ALPHA_30_RELEASE_READINESS.md`](docs/V0_3_0_ALPHA_30_RELEASE_READINESS.md)

---

## Executive Summary (`v0.3.0a20` → `v0.3.0-alpha.30` Candidate)

This candidate prerelease consolidates **ten cumulative engineering releases (`Alpha.21` through `Alpha.30`)** built atop published `v0.3.0a20` while keeping the same offline deterministic Python-to-Mojo architecture and M0–M6 strategic roadmap:

- **Faster Runtime Dispatch & Package Startup:** Introduces inline CPython refcounting fast paths, branchless integer unboxing, invariant-TSC cache staleness gating (`HOTLOOP_NO_RDTSC=1` / `CLOCK_MONOTONIC_COARSE` fallback), CPython 3.12 `PyFunction_AddWatcher` invalidation, packed gate flags, fast exact-`list` dispatch for collection-returning functions, leaf-clean `HotloopDispatcher_vectorcall` (`350 B`), and **`31.8 ms` median package import** (down from ~`181 ms` prior to Alpha.23).
- **Broader NumPy Strided & Mixed Buffer Support:** Adds 1D read-only and qualified writable strided `numpy.ndarray`/`memoryview` execution (`_sptr_*` / `_hl_gather4_*` SIMD kernels, owner/extent verification), read-only `List` `unsafe_ptr()` bounds-check elimination, Int64 SIMD overflow recovery, 11 additional `math` functions, and AVX2/witness-interval Unicode materialization (`UCS-4 → UCS-1/ASCII` narrowing).
- **Broader General Python Subset Coverage:** Adds local non-escaping `set[int|str]` (constructors, literals, comprehensions, order-sensitive iteration protection), cross-entry typed `dict` unification (`> 2**53` & mixed-numeric safety guards) with `del dict[k]` / exact `KeyError(k)` and `del list[i]` / exact `IndexError` parity, tuple-returning helpers with local unpacking, CPython-stable `sorted(..., key=..., reverse=...)`, slicing `xs[start:stop:step]` (with slice-assignment rejection), and `list.extend()` on `range`, generators, tuples, and self-aliases.
- **Generalized Profitability Routing & Clearer Diagnostics (`Alpha.30`):** Automatically routes small C-builtin-dominated collection workloads (`sorted()`, slices without explicit loops, short pure-dict/set `list[str]` loops) to `python_fallback_slower` by default with actionable `HotloopFallbackWarning` diagnostics (`force_native=True` and `HOTLOOP_STRICT_PERF=1` overrides), while keeping per-element string-parsing loops (`csv_extract_ints_sum(100)` `11.8x`) and multi-pass numeric loops (`quantile_trimmed_energy(120)` `1.17x`) native by default. Emits a deduplicated warning on incompatible buffer layouts (`python_fallback_incompatible_layout`).
- **M1 External Developer Readiness Materials:** Updated 5-minute quickstart (`README.md`), [`docs/SUPPORTED_SYNTAX.md`](docs/SUPPORTED_SYNTAX.md), [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md), and the M1 independent evaluation protocol ([`docs/EXTERNAL_TESTING_GUIDE.md`](docs/EXTERNAL_TESTING_GUIDE.md)). **Note:** Internal acceptance is not M1 external validation; external developer evaluation remains to be executed post-publication.

---

## Verified Benchmark Summary (`e70d019`, CPython `3.12.16`, Mojo `1.2.0`, Ubuntu 24.04 WSL2)

- **vs CPython `3.12.16`:** Wins **`20/20`** canonical cases (`1.87x` on empty PII up to `192.4x` on `ar_spatial/large`), **`14/14`** internal real-world pipelines (`2.09x`–`60.23x`), **`83/83`** historical holdouts under declared modes (`5/5` known slow holdouts now routed safely to `python_fallback_slower` under default `@hotloop`), plus all **`7`** Alpha.30 release-unfamiliar cases matching expected profitability policy.
- **vs Audited Codon `0.20.8` (Reported Separately):**
  - **Codon `--pyext` (Python C-extension boundary):** Wins **`20/20`** canonical cases (`1.11x`–`50.96x`) and **`14/14`** real-world pipelines (`1.21x`–`10.02x`).
  - **Codon `@codon.jit` (standalone JIT runner):** Wins **`20/20`** canonical cases (`1.014x`–`501.8x`).
  - **Standalone Codon binary (`codon_bench_native`, no Python boundary):** Faster than Python-called Hotloop on `ar_spatial/small` (`0.489 us` list / `0.494 us` numpy vs `0.719 us`), slower on the remaining 19 cases (`geo_distance`, `pdf_cleaner`, `pii_scrubber`, `ocr_matcher`, `rag_chunker`, `quant_backtest`, `ar_spatial/medium,large`).
- **vs Fastest Applicable Python-Facing Competitors (`21r` scorecard + `31r` close-margin paired check):**
  - **`19/20` raw 21-round point median wins** (**`18/20` definitive wins** after `quant_backtest/ticks_100k` 31-round paired check shows statistical parity with Numba `0.68.1`: `370.67 us` vs `369.21 us` = **`0.996x`**, CI95 `[0.982, 1.005]`).
  - **Explicit Remaining Loss:** `pii_scrubber/empty` (`48.8 ns` vs `g++ -O3` `43.2 ns` = **`0.886x`**, 31r CI95 `[0.867, 0.941]`) due to Python vectorcall wrapper overhead vs direct C++ extension entry.
  - **Notable Specialist Wins (`21r` / `31r`):** `ar_spatial` `1.92x–3.18x` vs Numba (`59x–77x` vs NumPy), `geo_distance` `3.23x–3.52x` vs Numba/NumPy, `pdf_cleaner` `1.38x–1.51x` vs `g++ -O3`, `pii_scrubber/short,medium,large` **`1.127x–1.544x`** vs `g++ -O3`, `ocr_matcher` `3.25x–6.90x` vs RapidFuzz/Codon `--pyext`, and `rag_chunker` **`1.075x–1.112x`** vs hand-written C extension (`c_ext`, 31r CI95 strictly > `1.06x`).
  - **Additional NumPy Vector Workload (`numpy_vector`):** Parity with Numba (`small_1k` `4.49 us` vs `4.34 us`, `medium_20k` `54.98 us` vs `53.79 us`, `large_100k` `277.76 us` vs `280.87 us`) and `92.6x–94.6x` over pure-Python ndarray loops.
- **Alpha.29 → Alpha.30 Stability (`alpha30_paired_vs_a29` + quiet-CPU follow-up):** Across 41 ABBA metrics against `checkpoint/v0.3.0-alpha.29`, **`0` confirmed regressions** were observed; quiet-CPU runs (`CoV <= 0.060` across all 41 metrics) resolved all 41 as `PRACTICALLY_EQUIVALENT` (`[0.95, 1.05]`) or `NON_INFERIOR` (`>= 0.90`), including `pii/empty` (`46 ns → 45 ns`, `1.028x`, CI `[1.008, 1.063]`) and `pii/short` (`193 ns → 188 ns`, `1.028x`, CI `[1.004, 1.052]`). An intermediate full run encountered a Windows background CPU spike (`31%` LoadPercentage during `rag`) yielding 19 noisy inconclusive intervals before the quiet-CPU follow-up.

---

## Platform, Packaging, Licensing & Known Limitations

- **Supported Native Platform (Experimental):** Linux `x86_64` (glibc >= 2.39 tested on Ubuntu 24.04 / WSL2), GIL-enabled CPython **`3.12.16`** (30-bit `PyLong`, little-endian), and externally installed **Mojo `1.2.0` (`2016d0cd`)**. All other platforms, Python versions, or free-threaded builds safely use `python_fallback`.
- **Dependencies & Redistribution Boundary:** Zero required PyPI runtime dependencies (`dependencies = []`, optional `numpy>=1.24`). **Zero** Modular SDK libraries (`libKGEN`, `libMSupport`, `libAsyncRT`, `bin/mojo`) or generated `.so` artifacts are redistributed inside the wheel or sdist; both include Apache-2.0 `LICENSE` and `NOTICE`. A **Source-Only GitHub Prerelease Option (`sdist` `.tar.gz` + `SHA256SUMS.txt`)** is prepared alongside the `cp312` Linux wheel in case upstream/glibc wheel distribution concerns arise.
- **Not Production-Certified:** Experimental developer preview. Unsupported constructs (`dict` params/returns, escaping `set`s, arbitrary user classes, `yield`, `try`/`except`, `*args`/`**kwargs`, `math.floor`/`math.ceil`, 2-arg `round`, 2D+ arrays, `slice` assignment) fall back safely to Python unless `strict=True` / `HOTLOOP_STRICT=1` raises `HotloopNativeExecutionError`.
