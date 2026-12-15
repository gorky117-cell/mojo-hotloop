# Mojo Hotloop `v0.3.0-alpha.30` — Public Release Readiness Audit (`v0.3.0a20` → `Alpha.30`)

> **Governance Status:** Release Candidate `v0.3.0/alpha.30-public-rc` (`0.3.0a30`) — Prepared for Public Tag `v0.3.0a30` & GitHub Prerelease.  
> **Immutable Prior Public Releases:** [`v0.3.0a20`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20) (`46e3b5cb8c4cf1243b84c9995d9b5faf60283c96`), [`v0.3.0a4`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a4) (`e5e213193e356ad39c6f56e21661f9067fb4ae49`), `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`).  
> **Validated Internal Predecessors:** `checkpoint/v0.3.0-alpha.29` (`b749ac809cbc47b788d7d0c881e7441a0e796b69`) → **`checkpoint/v0.3.0-alpha.30`** (`c4aeb7b7875d3b6d1c468c1ea6d1a11ed21c2b21` → peeled `b354a98e9cd83ab723df7971c719391e5154d4a0`, `backup/v0.3.0-alpha.30-validated`).  
> **Proposed Public Tag:** `v0.3.0a30` (`Mojo Hotloop v0.3.0-alpha.30 — Experimental Developer Preview`).

---

## 1. Executive Summary (`v0.3.0a20` → `0.3.0a30`)

Alpha.30 consolidates **ten cumulative engineering increments (`Alpha.21`–`Alpha.30`)** atop `v0.3.0a20`, preserving Hotloop's offline deterministic transpiler architecture and M0–M6 roadmap:

1. **Dispatch & Runtime Optimization:** Out-of-line `hl_vectorcall_full_tail` shrinks `HotloopDispatcher_vectorcall` (`0x297 → 0x15e` B); inline refcounting, branchless int unboxing, invariant-TSC staleness gating (`HOTLOOP_NO_RDTSC=1` fallback), `PyFunction_AddWatcher` / `_guard_bdicts` invalidation, packed gate flags, fast exact-`list` return dispatch, and `31.8 ms` package import.
2. **Numerical & Language Expansion:** Qualified 1D read-only and writable strided PEP-3118 `ndarray`/`memoryview` kernels, read-only `List` `unsafe_ptr()` bounds-check elimination, Int64 SIMD overflow recovery, 11 additional `math` functions, AVX2 Unicode narrowing, local `set[int|str]` + `SetComp`, hardened cross-entry `dict` (`> 2**53`, `del`, exact `KeyError(k)` / `IndexError`), tuple helpers, stable `sorted()`, read slicing (`xs[start:stop:step]`), and `list.extend()`.
3. **Generalized Profitability Intelligence:** Static AST cost model routes C-builtin-dominated small collection workloads (`sorted()`, non-loop slices, short pure `dict`/`set` `list[str]`) to `python_fallback_slower` while keeping string-parsing `list[str]` loops (`csv_extract_ints_sum(100)` `13.23x`, `def_token_strip(16)` `4.95x`) and multi-pass numeric loops (`quantile_trimmed_energy(120)` `2.01x`) `native` by default.
4. **M1 External Readiness Boundary:** Documentation (`README.md`, `SUPPORTED_SYNTAX.md`, `TROUBLESHOOTING.md`, `EXTERNAL_TESTING_GUIDE.md`, `.github/ISSUE_TEMPLATE/external_evaluation.md`) prepared for `>= 2` independent non-maintainer evaluators; M1 external validation remains pending post-publication.

---

## 2. Phase 1 Evidence Reconciliation & Warning Audit (`e70d019` vs `b354a98`)

- **Why `e70d019` and `b354a98` required explicit reconciliation:** Native Mojo `.so` kernels are bit-identical between `e70d019` and `b354a98`, but `b354a98` added `has_local_hash_coll` to `_compute_perf_profile_v2` in `hotloop/decorator.py` so non-hash-table `list[str]` loops preserve Alpha.23 `min_lst = 16` admission (`count_long_strings(16)` `7.72x` native, `def_token_strip(16)` `4.95x` native) while pure hash-table `list[str]` loops (`sparse_histogram_prune(180)` `0.78x` forced) remain `python_fallback_slower` (`min_lst = 256`). Verified directly on `b354a98` (`alpha30_b354a98_reconciled.json`).
- **Standalone Codon (`codon_bench_native`) Reconciliation:** In `alpha30_scorecard.json`, `codon_bench_native` suffered a transient slowdown (`1.399 / 7.849 / 42.565 us` on `rag_chunker`). Fresh quiet-CPU verification (`alpha30_b354a98_reconciled.json` & `codon_bench_native` checks: `0.499–0.952 / 3.011–4.455 / 14.545–27.740 us`) confirms **standalone non-Python `codon_bench_native` retains an advantage on `rag_chunker/{small,medium,large}` and `ar_spatial/small` (`16/20` Hotloop wins vs standalone Codon)**, whereas Python-called Hotloop wins **`20/20`** vs `codon --pyext` and **`20/20`** vs standalone `@codon.jit`.
- **Fastest Python-Facing Competitors (`21r` + `31r`):** **`19/20`** raw 21-round point median wins (**`18/20`** favorable cases after close-margin reconciliation: `quant_backtest/ticks_100k` 31-round statistical parity `0.996x` CI95 `[0.982, 1.005]` with Numba `0.68.1`, and `pii_scrubber/empty` confirmed loss `0.886x` CI95 `[0.867, 0.941]` vs `g++ -O3`; individual CIs are not claimed across all 18 raw favorable cases). Note `pii_scrubber/short` wins `1.127x` (`31r`), `rag_chunker` wins `1.075x–1.112x` (`31r`) vs C `METH_FASTCALL`.
- **Alpha.29 → Alpha.30 Paired ABBA (`41` metrics):** `0` confirmed regressions; under quiet CPU (`CoV <= 0.060`), all 41 metrics resolved (`PRACTICALLY_EQUIVALENT` or `NON_INFERIOR`). An earlier run with a `31%` Windows CPU spike yielded 19 noisy inconclusive intervals (preserved raw; universal non-inferiority is not claimed).
- **Warning Audit (`0` engineering defects):**
  - Full pytest **`118/118` warnings:** `27` collection profitability (`python_fallback_slower`), `72` expected security/cache/semantic fallback, `15` Int64 overflow fallback, `3` NumPy domain/overflow `RuntimeWarning`, `1` lone surrogate fallback.
  - ASan+UBSan **`54/54` warnings:** `23` collection profitability, `22` expected security/cache/semantic fallback, `5` Int64 overflow fallback, `3` `RuntimeWarning`, `1` lone surrogate fallback.

---

## 3. Licensing, Upstream Redistribution & Binary Plan (Phase 4)

- **License & Notice Compliance:** Apache-2.0 (`LICENSE`, `NOTICE`, [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)); CycloneDX 1.5 SBOM generated. Zero secrets or host paths in core `hotloop/` or git history diffs (`HISTORY_SECRET_HITS: []`).
- **Modular SDK Non-Redistribution:** Wheel and sdist bundle **zero** Modular SDK binaries (`libKGEN`, `libMSupport`, `libAsyncRT`, `bin/mojo`) and **zero** compiled Mojo workload `.so` artifacts. Modular's `mojo` toolchain is user-installed separately under Modular's terms.
- **Recommended Option A (`cp312-cp312-linux_x86_64` wheel + sdist + `SHA256SUMS.txt`):** Wheel ships Apache-2.0 Python sources + `hotloop/_fast_dispatch.cpython-312-x86_64-linux-gnu.so` compiled against CPython 3.12 headers (`objdump -T` observed max symbol version **`GLIBC_2.34`**; tested environment is Ubuntu 24.04 `glibc 2.39`). **Option B (Source-Only `sdist .tar.gz` + `SHA256SUMS.txt`)** remains ready if binary wheel portability/terms require source-only assets.

---

## 4. Candidate Public Release Plan (`v0.3.0a30`)

1. Preserve `checkpoint/v0.3.0-alpha.30` (`b354a98e9cd83ab723df7971c719391e5154d4a0`) and `backup/v0.3.0-alpha.30-validated`, plus all `alpha.1`–`alpha.29`, `v0.3.0a4`, `v0.3.0a20`, and `main`/`v0.2.1`.
2. Verify all promoted `0.3.0a30` RC acceptance gates and Option A artifact audit on `v0.3.0/alpha.30-public-rc`.
3. Push **only** `v0.3.0/alpha.30-public-rc` to `https://github.com/gorky117-cell/mojo-hotloop` (`no --force`; do not push `main` or engineering/backup refs) and confirm hosted GitHub Actions CI (`python-tests` & `native-verification`) passes with genuine native execution.
4. **Stop and await explicit owner authorization** before creating/pushing tag `v0.3.0a30` or publishing GitHub Pre-release (`Mojo Hotloop v0.3.0-alpha.30 — Experimental Developer Preview`). Do not merge `main`, publish to PyPI, or begin Alpha.31.
