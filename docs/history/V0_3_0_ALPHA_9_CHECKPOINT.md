# Mojo Hotloop v0.3.0-alpha.9 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.9-engineering` (local unreleased development version `0.3.0a9.dev0`)
- **Upstream Published Tag Preserved**: `v0.3.0a4` -> `e5e213193e356ad39c6f56e21661f9067fb4ae49` (untouched)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.8` (`checkpoint/v0.3.0-alpha.8` = `20792811ba772d99a5d48223abe5fd8aff0c8798`, untouched)
- **Toolchain Verified**: `Mojo 1.2.0 (2016d0cd)`, `CPython 3.12.16`, `Linux x86_64` (`--fp-mode contract=off`)

---

## 1. Key Engineering Changes in Alpha.9 (`5fbd96d` .. `c62c155`)

1. **Phase 1 — Branch Isolation & Version Advance (`5fbd96d`)**:
   - Verified `checkpoint/v0.3.0-alpha.8` (`2079281`), `main`/`v0.2.1` (`db2afe1`), and `v0.3.0a4` (`e5e2131`); advanced unreleased development metadata cleanly to `0.3.0a9.dev0` across `pyproject.toml`, `hotloop/__init__.py`, `tools/native_ci_preflight.py`, and `.github/workflows/ci.yml`.

2. **Phase 3 — Low-Level CPython 3.12 ABI & Runtime Safety Audit (`79a8d72`, `tests/test_alpha9_safety.py`)**:
   - **C Probe Verification**: Compiled and ran a `<Python.h>` layout probe confirming `PyASCIIObject` offsets (`sizeof=40`, `length=16`, `state=32`, `utf8_ptr_diff=40`), empty/1-char immortal static ASCII (`state=0x000000e7`, `& 0x7c == 0x64`), non-interned (`0x5f909e64 & 0x7c == 0x64`), interned (`0x04b94365 & 0x7c == 0x64`), UCS1/2/4 non-ASCII (`& 0x7c != 0x64`), `str`/`list` subclasses (`exact=0`), and `PyListObject` (`ob_size=16`, `ob_item=24`).
   - **Tightened C Extension Guards (`hotloop/_fast_dispatch.c`)**: Added compile-time rejection of `PY_VERSION_HEX >= 0x030d0000` (CPython 3.13+) and `#ifdef Py_GIL_DISABLED` (free-threaded builds), plus runtime `Py_Version` `0x030C` validation in `PyInit__fast_dispatch`.
   - **Safety Suite (`tests/test_alpha9_safety.py`)**: Verified free-threaded C-extension `#error` rejection, empty/1-char immortal & interned ASCII + UCS1/2/4 UTF-8 native execution, `str`/`list`/`int` subclass rejection to Python fallback, mocked Python 3.13 / `Py_GIL_DISABLED` / `_is_gil_enabled=False` / `aarch64` profile fallback without reading raw struct offsets, `HOTLOOP_NO_RDTSC=1` stale source invalidation, `PYTHONMALLOC=debug -X dev` interpreter shutdown cleanup, corrupted `.so`/manifest/symlink rejection, adversarial symlink/hardlink/FIFO `.stage_fast` & lock defense, and `ThreadPoolExecutor` concurrent build locking.

3. **Phase 4 — Genuine Paired Alpha.7 vs Alpha.8/Alpha.9 A/B Benchmark Investigation**:
   - Built an isolated `checkpoint/v0.3.0-alpha.7` worktree (`/tmp/a7_cmp`) and ran back-to-back interleaved `bench_alpha6.py` passes (`pii,quant,rag` 21r x 2 passes + 8-process bimodal probe) in the same thermal window:
     - **Root-Cause Finding on `pii_scrubber/large`**: The historical Alpha.7 `2.39x` vs Alpha.8 `1.40x` delta was not an Alpha.8 algorithmic regression. Paired runs showed both A7 (`516.7us`/`507.9us` = `1.49x`, 8-proc range `430-615us`) and A9 (`365.2us` = `2.07x` Pass 1 vs `537.5us` = `1.42x` Pass 2, 8-proc range `540-703us`) exhibit WSL2 P-state / allocation-alignment bimodality, with A9 ending at `2.114x` (21r) / `1.406x` (31r) vs C++ `-O3` (`quant_backtest/ticks_100k` `1.003x` 21r / `0.995x` 31r vs Numba; `rag_chunker/large` `0.994x` 21r / `1.002x` 31r vs C ext).
   - Preserved full `--fp-mode contract=off` precision discipline (no unsafe FP flags).

4. **Phase 2 — Fix `parse_audit_blob` (`0.82x -> 1.90x`) & Real-World ETL Acceleration (`449ecce`, `1766d62`)**:
   - **Zero-`List` Lazy String Loop & `_hold_if_needed` Rvalue Fix**: Eliminated redundant `.copy()` on owned rvalue expressions (`ast.Call`, comprehensions, etc.) in `_hold_if_needed`, and lowered `for raw in s.splitlines([keepends]):`, `for raw in s.split(sep):`, and `for tok in s.split():` into `continue`/`break`-safe lazy `while` loops over `_utf8_next_splitlines_*` / `_utf8_next_split_*`.
   - **Zero-Copy Local `_StrView` Propagation (`_collect_safe_local_strviews`)**: Propagated zero-allocation `_StrView` across single-definition, non-subscripted local loop variables and `.strip()`/`.lstrip()`/`.rstrip()` chains rooted in `_StrView` parameters (turning `parse_audit_blob` `step1_splitlines`+`step2_strip` from `90.5us` heap alloc/drop overhead into zero-allocation slice views).
   - **String & Parsing Pipeline Optimizations**: Single-pass `_utf8_ascii_case`, fused `_utf8_strip_ascii_case` (for `.strip().upper()/lower()`), single-byte inline scan in `_utf8_split_vec`, fused `_utf8_split_2bytes_vec` (for `x.replace(c1, c2).split(c2)` direct and adjacent statement-pair forms), and a `<= 18`-digit 64-bit fast path inside `_py_str_to_int`.
   - **Single-Probe Dict Updates (`_py_dict_add_default_int` / `_py_dict_add_req_int`)**: Borrowed read-only dict keys (`own=False`) in `_coerce_dict_key` and added `DictKeyError`-safe `ref v = d[k]` single-probe updates for `d[k] += delta`, `d[k] = d[k] + delta`, `d[k] = d.get(k, init) + delta`, and adjacent `d.setdefault(k, init); d[k] = d[k] + delta`.
   - **Real-World Speedup Impact**:
     - `parse_audit_blob(default,n=240)`: `271.35us` (`0.82x` at A9 start) -> **`112.592us` (`1.90x` vs CPython)**.
     - `score_log_batch(default,n=280)`: `164.55us` (`1.12x`) -> **`137.072us` (`1.38x` vs CPython)**.
     - `csv_clean_sum(rows=300)`: `148.74us` (`1.15x`) -> **`120.174us` (`1.39x` vs CPython)**.

5. **Phase 5 & Phase 6 — Compiler Generalization & Cold-Build Profiling (`c62c155`, `tests/test_alpha9_general.py`)**:
   - **New General Python Lowerings**: Added `str.removeprefix()`, `str.removesuffix()`, `str.zfill()`, `str.rsplit([sep, [maxsplit]])` (both `sep=None` whitespace and substring separators), `int(s, base)` / `base=0` (`0x`/`0b`/`0o` prefixes, `_` rules, `ValueError` & overflow parity), and lazy whitespace `for w in s.split():`.
   - **Cold-Build Profiling (`--mlir-timing`, `Mojo 1.2.0`)**:
     - Empty `MODULAR_CACHE_DIR` cold compile of `examples/quant_backtest/fast.mojo`: `12.174s` wall (`7.80s`–`11.73s` MLIR report: `Import Mojo 1.20s`, `LowerLIT 0.40s`, `VerifyParameters 0.53s`, `kgen.generator` / `llvm.func` pipelines + `Rest 3.58s` LLVM codegen/link); warm compile: `8.11s` `--mlir-timing` / `3.0s–4.6s` standard build (`4250ms` cold / `3364ms` warm in `bench_realworld_a8.py`).
     - Measured `MojoBackend` `HOTLOOP_PRECOMPILE=0` (`8.605s`) vs `HOTLOOP_PRECOMPILE=1` (`12.389s`); retained `HOTLOOP_PRECOMPILE` as opt-in and preserved deterministic `.stage_<mod>` incremental staging.

---

## 2. Final Competitive 20-Case Benchmark Scorecard (`c62c155`)

21-round interleaved matrix (`bench_alpha6.py 21 all`), plus 31-round paired run (`quant,pii,rag,ocr`):

| Case | Route | Mojo p50 (21r / 31r) | Mojo p95 (21r / 31r) | Competitor p50 (21r / 31r) | Speedup (21r / 31r) |
|------|-------|----------------------|----------------------|----------------------------|---------------------|
| `quant_backtest/ticks_100k` | `native` | `421.583us` / **`626.793us`** | `429.430us` / `831.237us` | `numba`: `422.787us` / `623.623us` | **`1.003x`** / `0.995x` |
| `ar_spatial/small` | `native` | `0.569us` | `0.598us` | `numba`: `1.004us` | **`1.764x`** |
| `ar_spatial/medium` | `native` | `1.715us` | `1.965us` | `numba`: `5.359us` | **`3.124x`** |
| `ar_spatial/large` | `native` | `13.320us` | `14.750us` | `numba`: `49.905us` | **`3.747x`** |
| `geo_distance/short` | `native` | `5.247us` | `5.458us` | `numba`: `6.871us` | **`1.310x`** |
| `geo_distance/medium` | `native` | `49.670us` | `50.843us` | `numba`: `66.039us` | **`1.330x`** |
| `geo_distance/large` | `native` | `506.540us` | `513.565us` | `numba`: `676.280us` | **`1.335x`** |
| `pdf_cleaner/small` | `native` | `3.875us` | `4.093us` | `cpp_O3`: `6.209us` | **`1.602x`** |
| `pdf_cleaner/medium` | `native` | `43.691us` | `48.271us` | `cpp_O3`: `70.137us` | **`1.605x`** |
| `pdf_cleaner/large` | `native` | `436.950us` | `450.515us` | `cpp_O3`: `698.340us` | **`1.598x`** |
| `pii_scrubber/empty` | `native` | `0.066us` / `0.077us` | `0.087us` / `0.082us` | `cpp_O3`: `0.051us` / `0.059us` | `0.767x` / `0.759x` |
| `pii_scrubber/short` | `native` | `0.314us` / `0.357us` | `0.333us` / `0.377us` | `cpp_O3`: `0.299us` / `0.342us` | `0.953x` / `0.959x` |
| `pii_scrubber/medium` | `native` | `32.228us` / `33.974us` | `33.764us` / `35.878us` | `cpp_O3`: `51.118us` / `53.071us` | **`1.586x`** / **`1.562x`** |
| `pii_scrubber/large` | `native` | `390.215us` / `572.630us` | `462.560us` / `601.635us` | `cpp_O3`: `824.770us` / `804.970us` | **`2.114x`** / **`1.406x`** |
| `ocr_matcher/small` | `native` (`frc`) | `1.639us` / `1.256us` | `2.673us` / `1.331us` | `rapidfuzz`: `6.887us` / `5.144us` | **`4.201x`** / **`4.094x`** (`4.062x` / `4.130x` frc) |
| `ocr_matcher/medium` | `native` (`frc`) | `18.733us` / `13.018us` | `23.308us` / `15.578us` | `rapidfuzz`: `59.775us` / `43.343us` | **`3.191x`** / **`3.330x`** (`3.395x` / `3.399x` frc) |
| `ocr_matcher/large` | `native` (`frc`) | `61.987us` / `44.925us` | `78.100us` / `49.013us` | `rapidfuzz`: `519.837us` / `399.925us` | **`8.386x`** / **`8.902x`** (`8.543x` / `8.842x` frc) |
| `rag_chunker/small` | `native` (`frc`) | `0.839us` / `0.688us` | `1.202us` / `0.715us` | `c_ext`: `0.795us` / `0.642us` | `0.948x` / `0.932x` (`0.951x` / `0.943x` frc) |
| `rag_chunker/medium` | `native` (`frc`) | `5.759us` / `4.761us` | `6.555us` / `4.950us` | `c_ext`: `5.786us` / `4.730us` | **`1.005x`** / `0.994x` (`0.981x` / `0.999x` frc) |
| `rag_chunker/large` | `native` (`frc`) | `41.195us` / `35.897us` | `46.993us` / `37.432us` | `c_ext`: `40.953us` / `35.973us` | `0.994x` / **`1.002x`** (`1.001x` / `0.997x` frc) |

Peak RSS: `181,112 KB` (21r) / `179,876 KB` (31r).

---

## 3. Final Real-World End-to-End Benchmarks (vs Pure CPython 3.12.16)

| Workload | Route | Mojo p50 | Mojo p95 | CPython p50 | Speedup |
|----------|-------|----------|----------|-------------|---------|
| `log_scan_metrics(len=2432)` | `native` | `1.846us` | `1.983us` | `3.898us` | **`2.11x`** |
| `log_scan_metrics(len=30)` | `native` | `0.264us` | `0.277us` | `0.671us` | **`2.54x`** |
| `http_log_classifier(len=67)` | `native` | `0.262us` | `0.273us` | `0.673us` | **`2.57x`** |
| `http_log_classifier(len=375)` | `native` | `0.643us` | `1.064us` | `1.756us` | **`2.73x`** |
| `unicode_doc_probe(1940cp)` | `native` | `0.812us` | `0.872us` | `2.162us` | **`2.66x`** |
| `score_log_batch(default,n=280)` | `native` | `137.072us` | `138.135us` | `188.857us` | **`1.38x`** |
| `score_log_batch(forced,n=280)` | `native` | `133.318us` | `137.252us` | `183.634us` | **`1.38x`** |
| `csv_clean_sum(rows=300)` | `native` | `120.174us` | `127.717us` | `166.503us` | **`1.39x`** |
| `parse_audit_blob(default,n=240)` | `native` | `112.592us` | `116.323us` | `214.428us` | **`1.90x`** |

Compile timing in `bench_realworld_a8.py`: `compile_cold_ms=4250`, `compile_warm_ms=3364`.

---

## 4. Phase 7 Acceptance, Security & Stability Gates

- **Full Test Suite (`pytest -q`)**: **`445 passed, 0 failed`** (`470.40s`), including `test_alpha9_safety.py` (7/7), `test_alpha9_general.py` (2/2), `test_alpha8_safety.py`, and `test_alpha8_general.py`.
- **7 Canonical App Verifies (`7,220` checks total)**: `quant_backtest` (`1117/1117`), `pii_scrubber` (`1019/1019`), `rag_chunker` (`1020/1020`), `ocr_matcher` (`1020/1020`), `geo_distance` (`1014/1014`), `ar_spatial` (`1010/1010`), `pdf_cleaner` (`1020/1020`) — **`7,220/7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector` Verification (Cleanly Rebuilt & Disclosed Separately)**: Cleanly rebuilt `examples/numpy_vector/original.py` -> `fast.so` (zero stale-cache errors); `examples/numpy_vector/verify.py` exited `1` with `34 checks, 30 mismatches` (0 numerical mismatches; `12` `python_fallback_slower` default collection-perf policy + `18` `python_fallback_semantics` legacy expectations requiring native execution on semantics-preserving fallback).
- **M0-v3 Positive & Negative Controls (`tools/run_m0_reference.py`)**:
  - Frozen `reference/m0-v1` & `reference/m0-v2`: `git diff --exit-code` clean (untouched).
  - Positive (`reference/m0-v3/manifest.json`): **`25/25`** (`build_success=25`, `default_native=15`, `forced_native=20`, `failures=[]`).
  - Negative (`--no-build`): Exited `1` (`build_success=0`, `55` required-native failures).
- **Math Semantics, Cache Invalidation & Reports**:
  - `tools/check_math_semantics.py`: `15/15` cases, `0` mismatches (`release_blocked: false`).
  - `audit/test_cache_invalidation.py`: `6/6` passed (`26.433s`).
  - `benchmarks/generate_benchmark_reports.py --check`: Passed cleanly.
- **Offline Packaging & Isolated Install**: Built `mojo_hotloop-0.3.0a9.dev0-cp312-cp312-linux_x86_64.whl` (`263,079 B`) and `mojo_hotloop-0.3.0a9.dev0.tar.gz` (`283,217 B`) offline (`--no-isolation`); installed `--no-index --no-deps` into isolated `/tmp/a9_iso_venv` and passed `tools/native_ci_smoke.py` (`iso_version: 0.3.0a9.dev0`).
- **Allocator & Concurrency Stress (`PYTHONMALLOC=debug -X dev`)**: `4` threads x `250` mixed iterations across all 7 canonical apps (`STRESS_OK totals=[33250, 33250, 33250, 33250]`, `rss_kb 31,920 -> 32,304`, `delta_kb=384`, zero leaks/corruption).
- **Detached Worktree**: Verified clean checkout (`c62c155`) and `0.3.0a9.dev0` consistency across `pyproject.toml` and `hotloop/__init__.py`.

---

## 5. Known Limitations & Recovery Procedure

1. **`pii_scrubber/empty` (`0.76x`) & `rag_chunker/small` (`0.93x–0.95x`)**: Dispatch guards + ABI trampoline (~15ns vs raw C `METH_O`) and small slice list materialization (~45ns vs C ext) remain the verified safety floor without sacrificing guard/provenance integrity.
2. **True-Cold Compile (`~8.6s–12.2s` empty cache)**: Dominated by Mojo stdlib `Import Mojo` / `LLVM` initialization inside `mojo build`; deterministic `.stage_<mod>` incremental rebuilds stay at `~3.0s–4.6s`.
3. **Legacy `examples/numpy_vector`**: Excluded from canonical apps; clean rebuild leaves zero stale-cache errors while `30` legacy backend-expectation mismatches remain until `exponential_decay_filter` collection return provenance is expanded.

**Recovery / Rollback**:
- Local Alpha.9 engineering branch: `git checkout v0.3.0/alpha.9-engineering`
- Roll back to Alpha.8 checkpoint: `git reset --hard checkpoint/v0.3.0-alpha.8`
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.9`.
