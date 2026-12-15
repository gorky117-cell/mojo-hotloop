# Mojo Hotloop `v0.3.0-alpha.30` — Public Release Readiness Audit (`v0.3.0a20` → `Alpha.30`)

> **Governance Status:** Local Release Evaluation Only — **NO** public tag, PyPI upload, `main` merge, GitHub Release, or push to `origin` has been performed.  
> **Current Public Releases (Immutable):** [`v0.3.0a20`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20) (`46e3b5cb8c4cf1243b84c9995d9b5faf60283c96`), [`v0.3.0a4`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a4) (`e5e213193e356ad39c6f56e21661f9067fb4ae49`), `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`).  
> **Validated Internal Predecessor:** `checkpoint/v0.3.0-alpha.29` (`b749ac809cbc47b788d7d0c881e7441a0e796b69`, tag object `b36307b7fc617a3a56cf08273e866d0451133755`), `backup/v0.3.0-alpha.29-validated`.  
> **Evaluated Engineering Branch & Runtime Revision:** `v0.3.0/alpha.30-engineering` (`0.3.0a30.dev0`, verified runtime/compiler revision `e70d019eaa30b6f5606d4dd10e985a9c68d03a48`).  
> **Proposed Public Candidate Tag (Upon Explicit Authorization Only):** `v0.3.0a30` (`Mojo Hotloop v0.3.0-alpha.30` Experimental Developer Preview).

---

## 1. Executive Release Readiness Summary

Alpha.30 (`v0.3.0/alpha.30-engineering`) completes ten incremental releases (`Alpha.21`–`Alpha.30`) on top of published `v0.3.0a20` without altering Hotloop's core offline deterministic Python-to-Mojo transpiler architecture or M0–M6 strategic roadmap:

1. **Performance & Dispatch:** Leaf-clean `HotloopDispatcher_vectorcall` (`350 B` via out-of-line `hl_vectorcall_full_tail`), inline refcounting, branchless int unboxing, invariant-TSC staleness gating (`HOTLOOP_NO_RDTSC=1` safe fallback), `PyFunction_AddWatcher` invalidation, packed gate flags, fast exact-`list` return paths, and `31.8 ms` package import.
2. **Numerical & General Python Coverage:** 1D read-only and qualified writable strided PEP-3118 buffers, `List` `unsafe_ptr()` read-only bounds-check elimination, Int64 SIMD overflow recovery, AVX2/witness Unicode narrowing, local `set[int|str]` + comprehensions, hardened cross-entry `dict` (`> 2**53`, exact `KeyError(k)`, `del`), tuple helpers (`_native_return_origin_<helper>`), stable `sorted()`, slicing (`xs[a:b:s]`, rejecting temporary slice-assignment), and `list.extend()`.
3. **Generalized Profitability Intelligence (`Alpha.30`):** Static AST profitability model (`_compute_perf_profile_v2`) routes C-builtin-dominated small collection workloads (`sorted()`, slices without explicit loop, short pure dict/set `list[str]` without string parsing) to `python_fallback_slower` by default with clear `HotloopFallbackWarning` diagnostics, while retaining `force_native=True`, `HOTLOOP_STRICT_PERF=1`, and default native admission for string-parsing `list[str]` loops (`csv_extract_ints_sum(100)` `11.80x`) and multi-pass numeric loops (`quantile_trimmed_energy(120)` `1.17x`).
4. **M1 Public Readiness Boundary:** Quickstart (`README.md`), [`SUPPORTED_SYNTAX.md`](SUPPORTED_SYNTAX.md), [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md), and M1 evaluation protocol ([`EXTERNAL_TESTING_GUIDE.md`](EXTERNAL_TESTING_GUIDE.md)) are prepared. Internal acceptance does **not** constitute completed M1 independent developer validation.

---

## 2. Competitive Benchmark Summary (`Alpha.30` `e70d019`)

Environment: Ubuntu 24.04 WSL2 (`Linux-6.6.87.2-microsoft-standard-WSL2-x86_64-with-glibc2.39`), Intel Core i5-8265U (8 vCPUs), CPython `3.12.16`, Mojo `1.2.0` (`-O3 --fp-mode contract=off`), NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, GCC/G++ `13.3.0`. Ledger: `/home/gaurav/.mojo_hotloop_ledger/alpha30/`.

| Metric Cohort | Result (`alpha30_scorecard.json`) | Notes & Honest Disclosures |
|---|---|---|
| Canonical 20 vs CPython `3.12.16` | **20 / 20 wins** (`1.87x` – `192.4x`) | `pii_scrubber/empty` `1.87x`; `ar_spatial/large` `192.4x` |
| Canonical 20 vs Codon `--pyext` | **20 / 20 wins** (`1.11x` – `50.96x`) | Across same Python C-API call boundary |
| Canonical 20 vs `@codon.jit` (separate) | **20 / 20 wins** (`1.014x` – `501.8x`) | Standalone JIT runner kept separate from `--pyext` |
| Canonical 20 vs Fastest Python-Facing | **19 / 20 raw `21r` (`18 / 20` definitive)** | `quant_backtest/ticks_100k` is `31r` statistical parity with Numba (`370.67 us` vs `369.21 us` = `0.996x`, CI95 `[0.982, 1.005]`); **`pii_scrubber/empty` loses to `g++ -O3`** (`48.8 ns` vs `43.2 ns` = `0.886x`, CI95 `[0.867, 0.941]`) |
| Standalone Codon (`codon_bench_native`) | Separate non-Python native baseline | Beats Python-called Hotloop on `ar_spatial/small` (`0.489 us` / `0.494 us` vs `0.719 us`); slower on remaining 19 cases |
| Additional NumPy (`numpy_vector`) | Parity vs Numba; `92.6x–94.6x` vs Python ndarray | `4.49 / 54.98 / 277.76 us` vs Numba `4.34 / 53.79 / 280.87 us` |
| Internal Real-World Pipelines (`14`) | **14 / 14 native by default** | `2.09x–60.23x` vs CPython; `1.21x–10.02x` vs Codon `--pyext` |
| Historical (`83`) + Alpha.30 (`7`) Holdouts | **90 total evaluated** (`default` & `forced` separated) | All **5/5** slow historical holdouts (`sparse_histogram_prune`, `local_quantile_prune_sum`, `kth_abs_deviation_sum`, `stable_priority_rank_signature`, `slice_step_window_check`) route to `python_fallback_slower` under default `@hotloop`; `csv_extract_ints_sum(100)` (`11.8x`) routes `native` by default; secondary tiny filter-list args remain conservatively fallback (Alpha.31 item) |
| Paired `checkpoint/v0.3.0-alpha.29` vs `Alpha.30` | **41 / 41 resolved in quiet-CPU runs (`0` regressions)** | Quiet-CPU ABBA runs (`CoV <= 0.060`) resolved all 41 metrics (`PRACTICALLY_EQUIVALENT` or `NON_INFERIOR`); an earlier run with a `31%` Windows load spike showed 19 noisy inconclusive intervals prior to quiet-CPU resolution (never claimed as universal non-inferiority) |

---

## 3. Clean-Install Matrix, SBOM & Redistribution Terms (`Phase F & H`)

Verified in `/home/gaurav/.mojo_hotloop_ledger/alpha30/phase_f_h_sbom_install.json` and `alpha30_sbom.json`:

- **Clean-Install Matrix (All Passed):**
  1. Pure offline wheel in NumPy-free/Mojo-free venv → `0.3.0a30.dev0`, zero mandatory runtime deps (`extra ==`), `python_fallback`.
  2. Offline wheel + external Mojo `1.2.0` + NumPy → `native_ci_preflight.py` PASS, `native_ci_smoke.py` (`rc=0`), native `geo_distance` & `numpy_vector` execution PASS.
  3. Wheel with `_fast_dispatch*.so` removed → graceful native `.so` execution (`MISSING_C_EXT_OK native`) and pure Python fallback (`MISSING_C_EXT_AND_MOJO_SO_OK python_fallback`).
  4. Offline sdist, offline source-tree, and `CC=/nonexistent` no-C-compiler sdist installs → all succeeded cleanly.
- **License, Secret & Upstream Binary Redistribution Terms:**
  - License: **Apache-2.0** (`LICENSE`, `NOTICE`, [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)); CycloneDX 1.5 SBOM generated (`alpha30_sbom.json`). Zero secrets or host paths in core wheel/sdist files.
  - **Zero Proprietary Modular SDK Redistribution:** Neither wheel nor sdist contains `libKGEN`, `libMSupport`, `libAsyncRT`, `bin/mojo`, or generated `.so` test/example binaries. Modular's `mojo` toolchain is installed separately by users under Modular's license.
  - **Binary Redistribution Option (`cp312` C-extension wheel vs Source-Only):** The Linux `cp312` wheel includes only `hotloop/_fast_dispatch.cpython-312-x86_64-linux-gnu.so` compiled from Apache-2.0 CPython C-API source on `glibc 2.39`. If founder/maintainer prefers avoiding glibc-pinned `.whl` binaries for `v0.3.0a30`, a **Source-Only GitHub Prerelease Option** (`sdist` `mojo_hotloop-0.3.0a30.tar.gz` + source archive + `SHA256SUMS.txt` without `.whl`) is ready.

---

## 4. Phase L — Proposed GitHub Publication Plan (Awaiting Owner Authorization)

**STOP BOUNDARY:** Do **not** execute any step below without explicit founder approval.

1. **Preserve Protected State:** Keep `main` (`v0.2.1`), `v0.3.0a4`, `v0.3.0a20`, `checkpoint/v0.3.0-alpha.1`..`alpha.29`, and `backup/*` untouched.
2. **Release Branch & Version Finalization (Upon Authorization):**
   - Create `checkpoint/v0.3.0-alpha.30` and `backup/v0.3.0-alpha.30-validated` on the final validated commit of `v0.3.0/alpha.30-engineering` (`0.3.0a30.dev0`).
   - Cut `v0.3.0/alpha.30-public-rc` from `checkpoint/v0.3.0-alpha.30`, bump `0.3.0a30.dev0` → `0.3.0a30` in `pyproject.toml`, `hotloop/__init__.py`, `.github/workflows/ci.yml`, `tools/native_ci_preflight.py`, rebuild example manifests cleanly, remove `DRAFT` banner from `RELEASE_NOTES_v0.3.0-alpha.30.md`, and commit with DCO (`git commit -s`).
3. **Hosted CI Verification:**
   - Push `v0.3.0/alpha.30-public-rc` ONLY (`no --force`, no `main` push) and verify `.github/workflows/ci.yml` (`python-tests` and `native-verification` on `ubuntu-24.04` with CPython `3.12.16` + Mojo `1.2.0`) passes green with genuine native execution.
4. **Release Artifacts & GitHub Prerelease (`Pre-release = TRUE`):**
   - Build clean offline artifacts from RC commit:
     - **Option A (Standard Linux cp312 wheel + source):** `mojo_hotloop-0.3.0a30-cp312-cp312-linux_x86_64.whl` + `mojo_hotloop-0.3.0a30.tar.gz` + `SHA256SUMS.txt`.
     - **Option B (Source-only fallback):** `mojo_hotloop-0.3.0a30.tar.gz` + `SHA256SUMS.txt` (builds optional CPython `_fast_dispatch` locally when a C compiler is present).
   - Tag `v0.3.0a30` targeting exact CI-validated RC commit (signed or explicit annotated exception) and publish GitHub Pre-release (`Mojo Hotloop v0.3.0-alpha.30 (Experimental Developer Preview)`). Do **not** publish to PyPI or mark `Latest` / stable unless separately authorized.
5. **M1 External Outreach & Rollback Procedure:**
   - Invite independent Python/Mojo developers to run [`docs/EXTERNAL_TESTING_GUIDE.md`](EXTERNAL_TESTING_GUIDE.md) (5-minute quickstart + M1 evaluation template) to validate real-world installs outside the maintainer host.
   - **Rollback:** Mark/withdraw prerelease pointing to immutable `v0.3.0a20` / `v0.3.0a4` (`main` unaffected); never rewrite public tags once distributed.
