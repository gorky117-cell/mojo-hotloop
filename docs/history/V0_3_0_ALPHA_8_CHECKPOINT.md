# Mojo Hotloop v0.3.0-alpha.8 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.8-engineering` (local unreleased development version `0.3.0a8.dev0`)
- **Upstream Published Tag Preserved**: `v0.3.0a4` -> `e5e213193e356ad39c6f56e21661f9067fb4ae49` (untouched)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.7` (`checkpoint/v0.3.0-alpha.7` = `8c160e56e6189cbd5725573a4f9a06fc92bb8706`, untouched)
- **Toolchain Verified**: `Mojo 1.2.0 (2016d0cd)`, `CPython 3.12.16`, `Linux x86_64` (`--fp-mode contract=off`)

---

## 1. Key Engineering Changes in Alpha.8 (`31a78b0` .. `0f303cc`)

1. **Phase 1 — Branch Isolation & Version Advance (`31a78b0`)**:
   - Bumped unreleased development version cleanly to `0.3.0a8.dev0` in `pyproject.toml`, `hotloop/__init__.py`, `tools/native_ci_preflight.py`, and `.github/workflows/ci.yml` without touching `v0.3.0a4`, `main`, `v0.2.1`, or `checkpoint/v0.3.0-alpha.1`..`alpha.7`.

2. **Phase 3 — Runtime, Lifetime & Staging Hardening (`ebde28c`, `tests/test_alpha8_safety.py`)**:
   - **RDTSC Guard Audit (`hotloop/_fast_dispatch.c`)**: Added `hl_detect_invariant_tsc()` via CPUID `0x80000007` EDX bit 8 (`Invariant TSC`) + `HOTLOOP_NO_RDTSC` kill-switch + conservative `32,768`-cycle window (`< 3.3 MHz` safe down to 10ms check intervals; backward cross-core jump wraps to unsigned `>= 32768`, triggering `hl_monotonic_ns(1)`).
   - **`_StrView` Helper Lifetime Audit (`hotloop/ast_transpiler.py`)**: Added fixed-point helper call-site filter + call-site guard ensuring internal helpers remain `_StrView` only when every call site supplies a non-reassigned caller `_StrView` parameter or a static `str` literal; helpers receiving computed/local `String` temporaries (e.g., `s.strip() + "_TAIL"`) cleanly demote to owned `String`, preventing compile-time origin mismatches, double evaluation, and ASAP UAF.
   - **Deterministic Cache Staging Hardening (`hotloop/backends/mojo.py`)**: Added `O_NONBLOCK | O_NOFOLLOW` lock open, `fstat` regular-file/owner/`st_nlink == 1` checks on `.{mod}.stage.lock`, `0o700` owner/mode verification on `.stage_{mod}`, `O_NOFOLLOW` + `st_nlink == 1` source staging write, and `lstat` verification before reading staged `.so`.

3. **Phase 2 — End-to-End ETL & Compact-ASCII Fast Paths (`fb82fe5`)**:
   - **CFG Provenance Unlock (`hotloop/_return_origin.py`)**: Extended `_container_aliases_safe()` `Continue`-loop straight-line block analysis across nested `ast.If` chains so `if len(cols) >= 2: v = int(cols[1]); valid.append(v)` qualifies natively (`csv_clean_sum`: `0.95x` semantic fallback -> **`1.16x` native**).
   - **Zero-FFI CPython 3.12 Compact-ASCII & Exact List Unboxing (`hotloop/ast_transpiler.py`)**: Added direct CPython 3.12.16 `PyListObject` (`ob_size`/`ob_item`) & `PyASCIIObject` (`(state & 0x7c) == 0x64`) direct reads after exact type checks in `_capi_unbox_str_list_ptr`, `_capi_unbox_pystr_list_ptr`, `_capi_unbox_int/float/bool_list_ptr`, `_capi_unbox_strview_ptr`, `_capi_unbox_pystr_ptr`, `_capi_unbox_utf8_ptr`, `_capi_check_str_val_ptr`, and `_capi_init_unicode_uptr` (with clean C-API fallback for non-ASCII/non-compact strings).
   - **String Pipeline Speedups**: Inline ASCII whitespace loops in `_utf8_strip_str`, 1-pass stack-buffered single-byte `_utf8_replace_str` (`<= 256B`), and pre-sized `_utf8_split_vec` with inline byte scan (`<= 256B`) and SIMD hit pre-counting (`> 256B`). Boosted `score_log_batch` (`1.00x` -> **`1.15x`**) and `ocr_matcher` (`4.03x` / `3.44x` / `8.58x` vs RapidFuzz).

4. **Phase 4 — `sorted()` Safety & Compiler Generalization (`0f303cc`, `tests/test_alpha8_general.py`)**:
   - **`sorted()` Full Semantic Validation**: Added `NaN` detection (`v != v`) in `_py_sorted_float` raising `HOTLOOP_PYTHON_SEMANTICS` for exact CPython Timsort parity on multi-element `NaN` sequences; added `sorted(..., key=None)` native support (plus `_borrowed_list_is_read_only` allowlist), verified signed `-0.0` / `+0.0` stability for `reverse=False` and `reverse=True`, `object` identity preservation, custom `key=` fallback, and comparison exception / `TypeError` parity.
   - **Additional Construct Lowering**: Added ASCII fast-path `str.lower()`, `str.upper()`, `str.isascii()`, `str.isdigit()`, `str.isalpha()`, `str.isalnum()`, `str.isspace()` (falling back cleanly on non-ASCII Unicode bytes `>= 128`), and exact CPython `str.splitlines([keepends])` (`
`, `
`, ``, ``, ``, ``–``, ``, ` `, ` `).
   - **Rejected / Non-Promoted Experiments**:
     - `HOTLOOP_PRECOMPILE=1` global default: kept opt-in (`0` default) after empty-cache precompilation cost `5,212 ms` and previously regressed `pii_scrubber`/`ocr_matcher` cold builds.
     - Arbitrary `list[int]` slicing (`xs[1:3]`): kept rejected (`ASTTranspileError`) per `test_unfamiliar_functions.py`.
     - `math.copysign`: left outside qualified `math` allowlist cleanly so math semantics scope stays strictly audited.

---

## 2. Competitive 20-Case Benchmark Scorecard

21-round interleaved matrix (`bench_alpha6.py 21 all`), plus 31-round paired run (`quant,pii,rag`) on final Alpha.8 commit `0f303cc`:

| Case | Route | Mojo p50 (21r / 31r) | Mojo p95 (21r / 31r) | Competitor p50 | Speedup (vs Comp) |
|------|-------|----------------------|----------------------|----------------|-------------------|
| `quant_backtest/ticks_100k` | `native` | `417.983us` / **`423.717us`** | `442.333us` / **`454.593us`** | `numba`: `411.527us` / `434.573us` | `0.985x` / **`1.026x`** |
| `ar_spatial/small` | `native` | **`0.547us`** | `0.578us` | `numba`: `1.033us` | **`1.890x`** |
| `ar_spatial/medium` | `native` | **`1.631us`** | `1.804us` | `numba`: `5.285us` | **`3.240x`** |
| `ar_spatial/large` | `native` | **`13.455us`** | `14.625us` | `numba`: `48.865us` | **`3.632x`** |
| `geo_distance/short` | `native` | **`5.120us`** | `5.309us` | `numba`: `6.704us` | **`1.309x`** |
| `geo_distance/medium` | `native` | **`49.053us`** | `50.485us` | `numba`: `66.049us` | **`1.346x`** |
| `geo_distance/large` | `native` | **`504.135us`** | `1114.355us` | `numba`: `679.210us` | **`1.347x`** |
| `pdf_cleaner/small` | `native` | **`5.643us`** | `14.150us` | `cpp_O3`: `8.924us` | **`1.581x`** |
| `pdf_cleaner/medium` | `native` | **`52.637us`** | `57.239us` | `cpp_O3`: `83.975us` | **`1.595x`** |
| `pdf_cleaner/large` | `native` | **`472.960us`** | `510.610us` | `cpp_O3`: `750.120us` | **`1.586x`** |
| `pii_scrubber/empty` | `native` | `0.069us` / **`0.062us`** | `0.075us` / **`0.066us`** | `cpp_O3`: `0.053us` / `0.048us` | **`0.778x`** / `0.764x` |
| `pii_scrubber/short` | `native` | `0.324us` / **`0.292us`** | `0.358us` / **`0.323us`** | `cpp_O3`: `0.310us` / `0.280us` | `0.955x` / `0.960x` |
| `pii_scrubber/medium` | `native` | **`31.785us`** / `29.729us` | `33.779us` / `31.174us` | `cpp_O3`: `49.756us` / `46.607us` | `1.565x` / **`1.568x`** |
| `pii_scrubber/large` | `native` | `555.400us` / **`557.825us`** | `592.070us` / `614.215us` | `cpp_O3`: `765.370us` / `782.205us` | `1.378x` / **`1.402x`** |
| `ocr_matcher/small` | `native` | **`1.282us`** (`frc 1.266us`) | `1.408us` | `rapidfuzz`: `5.167us` | **`4.029x`** (`frc 4.080x`) |
| `ocr_matcher/medium` | `native` | **`12.980us`** (`frc 13.393us`) | `20.730us` | `rapidfuzz`: `44.615us` | **`3.437x`** (`frc 3.387x`) |
| `ocr_matcher/large` | `native` | **`50.200us`** (`frc 48.375us`) | `101.975us` | `rapidfuzz`: `430.462us` | **`8.575x`** (`frc 8.890x`) |
| `rag_chunker/small` | `native` | `0.800us` (`frc 0.769us`) / **`0.716us`** | `0.995us` / `0.776us` | `c_ext`: `0.741us` / `0.672us` | `0.927x` (`frc 0.961x`) / `0.938x` |
| `rag_chunker/medium` | `native` | `5.487us` (`frc 5.470us`) / **`5.152us`** | `6.001us` / `6.401us` | `c_ext`: `5.360us` / `5.066us` | `0.977x` (`frc 0.992x`) / `0.983x` |
| `rag_chunker/large` | `native` | `41.377us` (`frc 40.385us`) / **`36.547us`** | `43.403us` / `40.138us` | `c_ext`: `41.183us` / `36.423us` | `0.995x` / **`0.997x`** (`frc 0.999x`) |

- **Benchmark Peak RSS**: `180,676 KB` (`21r` all), `179,708 KB` (`31r` `quant,pii,rag`).

---

## 3. End-to-End Real-World Workloads & Compile Metrics

Measured end-to-end (`bench_realworld_a8.py`, 15 interleaved rounds):

| Workload | Route | Mojo p50 | Mojo p95 | CPython p50 | Speedup | Notes |
|----------|-------|----------|----------|-------------|---------|-------|
| `log_scan_metrics(len=2432)` | `native` | `1.940us` | `2.105us` | `3.989us` | **`2.06x`** | Zero-copy `_StrView` + `memmem` |
| `log_scan_metrics(len=30)` | `native` | `0.503us` | `0.748us` | `1.123us` | **`2.23x`** | Compact-ASCII `_StrView` |
| `http_log_classifier(len=67)` | `native` | `0.473us` | `0.525us` | `1.623us` | **`3.43x`** | Prefix/infix request scoring |
| `http_log_classifier(len=375)` | `native` | `1.455us` | `2.855us` | `3.430us` | **`2.36x`** | Bounded `.count()` + checks |
| `unicode_doc_probe(1940cp)` | `native` | `1.354us` | `2.113us` | `3.074us` | **`2.27x`** | AVX2 UTF-8 `.count`/`.rfind` |
| `score_log_batch(default,n=280)` | `native` | `199.150us` | `234.587us` | `228.974us` | **`1.15x`** | Up from `1.00x` in Alpha.7 |
| `score_log_batch(forced,n=280)` | `native` | `176.686us` | `192.523us` | `197.408us` | **`1.12x`** | Compact-ASCII `list[str]` + fast `split`/`replace` |
| `csv_clean_sum(rows=300)` | `native` | `140.093us` | `149.275us` | `162.417us` | **`1.16x`** | Unlocked from `0.95x` semantic fallback |
| `parse_audit_blob(default,n=240)` | `native` | `280.553us` | `285.132us` | `230.013us` | `0.82x` | Honest loss: `.splitlines()` + `.upper()`/`.lower()` heap allocs exceed CPython C string ops |

- **Phase 5 Compilation & Startup Matrix**:
  - `quant_backtest` empty `MODULAR_CACHE_DIR`: `true_cold = 9,409 ms` (`MAXRSS_KB = 332,132`), `edit_rebuild = 2,319 ms`.
  - `rag_chunker` empty `MODULAR_CACHE_DIR`: `true_cold = 8,984 ms` (`MAXRSS_KB = 354,260`), `edit_rebuild = 2,448 ms`.
  - `a8_realworld.py` multi-kernel module: `cold = 15,211 ms` -> `warm = 3,816 ms`.
  - `HOTLOOP_PRECOMPILE=1` empty-cache runtime precompile: `5,212 ms`.
  - App import + cache verify startup: `quant_backtest = 1,191 ms`, `pii_scrubber = 976 ms`, `rag_chunker = 1,020 ms`.

---

## 4. Phase 6 Acceptance, Security & Stability Gates

- **Full Test Suite (`pytest -q`)**: **`436 passed, 0 failed`** (`615.13s`), including `test_alpha8_safety.py` (3/3) and `test_alpha8_general.py` (3/3).
- **7 Canonical App Verifies (`7,220` checks total)**: `quant_backtest` (`1117/1117`), `pii_scrubber` (`1019/1019`), `rag_chunker` (`1020/1020`), `ocr_matcher` (`1020/1020`), `geo_distance` (`1014/1014`), `ar_spatial` (`1010/1010`), `pdf_cleaner` (`1020/1020`) — **`7,220/7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector` Check (Disclosed Separately)**: Ran `34` checks with `30` mismatches (`python_fallback_stale_cache` — intentionally un-rebuilt legacy example outside the 7 canonical apps, also historically limited by collection return provenance).
- **M0-v3 Positive & Negative Controls (`tools/run_m0_reference.py`)**:
  - Frozen `reference/m0-v1` & `reference/m0-v2`: `git diff --exit-code` clean (untouched).
  - Positive (`reference/m0-v3/manifest.json`): **`25/25`** (`build_success=25`, `default_native=15`, `forced_native=20`, `failures=[]`).
  - Negative (`--no-build`): Exited `1` (`build_success=0`, `55` required-native failures).
- **Math Semantics & Cache Invalidation & Reports**:
  - `tools/check_math_semantics.py`: `15/15` cases, `0` mismatches (`release_blocked: false`).
  - `audit/test_cache_invalidation.py`: `6/6` passed (`29.266s`).
  - `benchmarks/generate_benchmark_reports.py --check`: Passed cleanly.
- **Offline Packaging & Isolated Install**: Built `mojo_hotloop-0.3.0a8.dev0-cp312-cp312-linux_x86_64.whl` and `mojo_hotloop-0.3.0a8.dev0.tar.gz` offline (`--no-isolation`); installed `--no-index --no-deps` into isolated `/tmp/a8_iso_venv` and passed `tools/native_ci_smoke.py`.
- **Allocator & Concurrency Stress (`PYTHONMALLOC=debug -X dev`)**: `4` threads x `250` mixed iterations across all 7 canonical apps (`STRESS_OK totals=[33250, 33250, 33250, 33250]`, `VmRSS 32,076 KB -> 32,460 KB`, `delta=384 KB`, zero leaks/corruption).
- **Detached Worktree**: Verified clean checkout and `0.3.0a8.dev0` consistency across `pyproject.toml` and `hotloop/__init__.py`.

---

## 5. Known Limitations & Recovery Procedure

1. **`parse_audit_blob` (`0.82x`)**: `splitlines()` + repeated `.upper()`/`.lower()`/`split()` heap `List[String]` allocations currently trail CPython's C `pymalloc` string methods (~18% slower).
2. **`pii_scrubber/empty` (`0.76x–0.78x`) & `rag_chunker/small` (`0.93x–0.96x`)**: Dispatcher guards + ABI trampoline (~15ns vs raw C `METH_O`) and small slice list boxing (`~30ns` vs C ext) represent the verified safety floor without sacrificing guard/provenance integrity.
3. **True-Cold Compile (`~9s` empty cache)**: Dominated by Mojo stdlib `python.bindings` / LLVM initialization inside `mojo build`; deterministic `.stage_{mod}` already accelerates edit/warm rebuilds by ~4x (`~2.3s–3.8s`).
4. **Legacy `examples/numpy_vector`**: Excluded from canonical apps; requires `list[float]` return provenance expansion for `exponential_decay_filter`.

**Recovery / Rollback**:
- Local Alpha.8 engineering branch: `git checkout v0.3.0/alpha.8-engineering`
- Roll back to Alpha.7 checkpoint: `git reset --hard checkpoint/v0.3.0-alpha.7`
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.8`.
