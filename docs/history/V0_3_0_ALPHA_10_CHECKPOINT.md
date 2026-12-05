# Mojo Hotloop v0.3.0-alpha.10 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.10-engineering` (unreleased development version `0.3.0a10.dev0`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.9` (`aab52ced4355e05f8467faf777ee89ac5ffa4132`, untouched)
- **Published Prerelease Preserved**: `v0.3.0a4` (`e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.9` (untouched)
- **Environment**: `Intel(R) Core(TM) i5-8265U @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, isolated Exaloop Codon `v0.20.8` / `codon-jit 0.5.8` (`/home/gaurav/.codon_iso`, outside repo)

---

## 1. Key Engineering Changes in Alpha.10 (`7d75c5a` -> HEAD)

1. **Priority A & B — CPython 3.12 ABI Fast Paths, Loop Unswitching, Empty Passthrough & Small-Helper Inlining (`hotloop/ast_transpiler.py`)**:
   - **Compact Non-ASCII Fast Entry**: Direct inline CPython 3.12 `PyCompactUnicodeObject` layout handling (`state >> 2 & 7` kind, `data_off=56`, `len_off=16`) in `_capi_init_unicode_uptr`, eliminating FFI call overhead on non-ASCII `str` parameters.
   - **Numeric ABI Fast Paths**: Inline 1-digit `PyLong` (`lv_tag` / `ob_digit` 30-bit digit) and `PyFloat` (`ob_fval` at offset `16`) unboxing in `_capi_check_int_ptr` / `_capi_check_float_ptr` (while preserving strict exact-type guards and overflow/subclass fallback).
   - **Loop & Helper Optimizations**: Outer `While` single-nested `_ukind` loop unswitching (`sum(ast.walk) <= 120`, no inner `For`), `@always_inline` on small `_bs_` string helpers (`<= 120` AST nodes), and `_is_proven_empty_str_bb_passthrough` (`Py_IncRef(_ep0)`) in `_fc_` fast entry.
   - Preserved `pii_scrubber/verify.py` (`1,019/1,019`) and `rag_chunker/verify.py` (`1,020/1,020`), bringing `pii_scrubber/short` to **`0.286us`** (21r tie `1.000x` with C++ `-O3`; 31r `0.336us` vs `0.332us`, `0.988x`) and `rag_chunker/large` to **`41.825us`** (`0.987x` C ext, `12.32x` Codon `--pyext`).
2. **Priority D — AVX2 SIMD Substring Scan & Zero-Copy Read-Only `list[str]` (`hotloop/_opt_analysis.py`, `hotloop/ast_transpiler.py`)**:
   - Added AVX2 32-byte SIMD byte scanning inside `_utf8_find_bytes` (`m == 1` for haystacks `<= 512` B; `m >= 2` first/last-byte filter for `<= 2048` B).
   - Added `_PyListStrView` zero-copy borrowed read-only `list[str]` lowering via `collect_strview_list_params`, `_capi_unbox_strview_list_ptr/_fb`, `_collect_safe_local_strviews`, `_py_list_contains_strview`, and `_py_sorted_strview` — eliminating O(N) CPython-to-Mojo `List[String]` copies when inputs are proven non-mutated and non-escaping.
3. **Language Generalization — `str.partition` / `rpartition`, Static Tuple Indexing & Basic F-Strings (`hotloop/ast_transpiler.py`, `hotloop/_return_origin.py`, `hotloop/_opt_analysis.py`)**:
   - Lowered `str.partition(sep)` and `str.rpartition(sep)` (`_utf8_partition_str` / `_utf8_rpartition_str`, tuple unpacking, static `Tuple[str, str, str]` indexing `[0..2]`, `ValueError` on empty separator, and `ReturnOrigin` provenance tracking).
   - Lowered basic f-strings (`ast.JoinedStr` / `FormattedValue` for `str`, `int`, `bool`, `Codepoint`, `_StrView`, and `_PyStr`); `:spec`, `!r`/`!a`, and `float` format expressions safely fall back to Python.
   - Re-isolated `ReturnOrigin.origins` so Alpha.9 identity/native contracts (`parse_endpoint_id`, `split_and_pad_ids`) remain intact alongside `partition`/`rpartition` provenance tracking.
4. **ABI & Security Validation (`tests/test_alpha10_safety.py`, `tests/test_alpha10_general.py`)**:
   - Verified `PyLong`/`PyFloat` boundaries, exact subclass rejection, compact ASCII + Latin-1/UCS-2/UCS-4 `_StrSub` fallback, empty string identity passthrough, `_PyListStrView` refcounts and mutation/surrogate adversarial inputs under `PYTHONMALLOC=debug -X dev`.

---

## 2. Primary Comparison: Mojo Hotloop vs Exaloop Codon (`--pyext` & `@codon.jit`) vs Best Competitors vs CPython

### 2.1 20 Canonical Cases (21-Round Interleaved, Post-Final-Edit)

| Case | Hotloop p50 | Hotloop p95 | Codon `--pyext` p50 | `@codon.jit` p50 | Best Competitor p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Competitor | vs CPython |
|------|-------------|-------------|---------------------|------------------|---------------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `407.127us` | `570.220us` | `433.320us` | `460.943us` | `392.553us` (numba) | `25094.896us` | **`1.06x`** | **`1.05x`** | `0.96x` | `61.64x` |
| `ar_spatial/small` | `0.541us` | `0.574us` | `7.562us` | `59.135us` | `1.014us` (numba) | `26.216us` | **`13.99x`** | **`99.48x`** | `1.88x` | `48.49x` |
| `ar_spatial/medium` | `1.954us` | `3.418us` | `67.052us` | `93.857us` | `5.734us` (numba) | `296.368us` | **`34.31x`** | **`35.71x`** | `2.93x` | `151.67x` |
| `ar_spatial/large` | `16.410us` | `18.430us` | `588.241us` | `190.830us` | `50.925us` (numba) | `3079.403us` | **`35.85x`** | **`10.56x`** | `3.10x` | `187.65x` |
| `geo_distance/short` | `4.854us` | `5.199us` | `10.646us` | `42.127us` | `6.528us` (numba) | `57.013us` | **`2.19x`** | **`8.36x`** | `1.34x` | `11.75x` |
| `geo_distance/medium` | `45.893us` | `50.828us` | `102.984us` | `124.072us` | `61.652us` (numba) | `628.628us` | **`2.24x`** | **`2.44x`** | `1.34x` | `13.70x` |
| `geo_distance/large` | `558.470us` | `1148.945us` | `1274.285us` | `947.085us` | `698.710us` (numba) | `7474.916us` | **`2.28x`** | **`1.82x`** | `1.25x` | `13.38x` |
| `pdf_cleaner/small` | `4.913us` | `6.548us` | `84.300us` | `101.622us` | `8.055us` (cpp_O3) | `318.033us` | **`17.16x`** | **`25.32x`** | `1.64x` | `64.73x` |
| `pdf_cleaner/medium` | `40.238us` | `41.578us` | `564.471us` | `734.967us` | `63.916us` (cpp_O3) | `2005.010us` | **`14.03x`** | **`16.20x`** | `1.59x` | `49.83x` |
| `pdf_cleaner/large` | `397.195us` | `465.730us` | `5620.765us` | `6581.005us` | `631.600us` (cpp_O3) | `19384.295us` | **`14.15x`** | **`14.19x`** | `1.59x` | `48.80x` |
| `pii_scrubber/empty` | `0.062us` | `0.066us` | `0.091us` | `21.896us` | `0.047us` (cpp_O3) | `0.103us` | **`1.48x`** | **`319.09x`** | `0.76x` | `1.67x` |
| `pii_scrubber/short` | `0.286us` | `0.344us` | `7.349us` | `32.749us` | `0.286us` (cpp_O3) | `22.215us` | **`25.71x`** | **`109.30x`** | `1.00x` | `77.71x` |
| `pii_scrubber/medium` | `27.334us` | `29.723us` | `1238.336us` | `1437.738us` | `45.058us` (cpp_O3) | `4342.005us` | **`45.30x`** | **`48.29x`** | `1.65x` | `158.85x` |
| `pii_scrubber/large` | `333.755us` | `400.940us` | `15013.390us` | `16859.340us` | `556.345us` (cpp_O3) | `53118.454us` | **`44.98x`** | **`45.80x`** | `1.67x` | `159.15x` |
| `ocr_matcher/small` | `1.642us` | `1.787us` | `22.301us` | `51.844us` | `5.665us` (rapidfuzz) | `120.096us` | **`13.58x`** | **`36.05x`** | `3.45x` | `73.15x` |
| `ocr_matcher/medium` | `18.137us` | `30.485us` | `266.097us` | `242.095us` | `51.897us` (rapidfuzz) | `1318.142us` | **`14.67x`** | **`16.27x`** | `2.86x` | `72.67x` |
| `ocr_matcher/large` | `53.100us` | `77.900us` | `289.412us` | `420.075us` | `401.150us` (rapidfuzz) | `1860.062us` | **`5.45x`** | **`7.06x`** | `7.55x` | `35.03x` |
| `rag_chunker/small` | `0.669us` | `0.706us` | `4.591us` | `55.185us` | `0.628us` (c_ext) | `3.824us` | **`6.86x`** | **`82.42x`** | `0.94x` | `5.72x` |
| `rag_chunker/medium` | `5.168us` | `5.520us` | `46.037us` | `181.306us` | `5.038us` (c_ext) | `23.907us` | **`8.91x`** | **`40.68x`** | `0.97x` | `4.63x` |
| `rag_chunker/large` | `41.825us` | `46.007us` | `515.142us` | `1297.340us` | `41.295us` (c_ext) | `158.221us` | **`12.32x`** | **`26.13x`** | `0.99x` | `3.78x` |

- Primary 21r peak RSS: `201,216 KB`; `@codon.jit` decoration + compile warmup (`13` functions): `71.11s` (peak RSS `3,139,484 KB`).
- `@force_native=True` 21r highlights: `ocr_matcher/small` `1.657us` (`13.46x` vs `--pyext`, `3.42x` vs rapidfuzz), `ocr_matcher/medium` `14.662us` (`18.15x` vs `--pyext`, `3.54x` vs rapidfuzz), `ocr_matcher/large` `48.250us` (`6.00x` vs `--pyext`, `8.31x` vs rapidfuzz), `rag_chunker/small` `0.721us` (`6.37x` vs `--pyext`, `0.87x` vs c_ext), `rag_chunker/medium` `5.622us` (`8.19x` vs `--pyext`, `0.90x` vs c_ext), `rag_chunker/large` `37.307us` (`13.81x` vs `--pyext`, `1.11x` vs c_ext).

### 2.2 31-Round Close-Margin Verification (`quant_backtest`, `pii_scrubber`, `ocr_matcher`, `rag_chunker`)

| Case | Hotloop Def p50 (p95) | Hotloop Forced p50 | Codon `--pyext` p50 | Competitor p50 | CPython p50 | vs Codon `--pyext` | vs Competitor |
|------|-----------------------|--------------------|---------------------|----------------|-------------|--------------------|---------------|
| `quant_backtest/ticks_100k` | `434.103us` (`565.877`) | - | `475.177us` | `423.586us` (numba) | `27668.318us` | **`1.09x`** | `0.976x` |
| `pii_scrubber/empty` | `0.073us` (`0.089`) | - | `0.121us` | `0.054us` (cpp_O3) | `0.124us` | **`1.67x`** | `0.748x` |
| `pii_scrubber/short` | `0.336us` (`0.678`) | - | `8.980us` | `0.332us` (cpp_O3) | `27.562us` | **`26.75x`** | `0.988x` |
| `pii_scrubber/medium` | `37.071us` (`109.453`) | - | `1866.986us` | `61.078us` (cpp_O3) | `6120.346us` | **`50.36x`** | `1.648x` |
| `pii_scrubber/large` | `418.555us` (`528.300`) | - | `18637.104us` | `650.495us` (cpp_O3) | `72184.889us` | **`44.53x`** | `1.554x` |
| `ocr_matcher/small` | `1.559us` (`2.476`) | `1.525us` | `21.275us` | `5.370us` (rapidfuzz) | `109.812us` | **`13.64x`** | `3.444x` |
| `ocr_matcher/medium` | `16.580us` (`18.105`) | `14.780us` | `230.220us` | `47.097us` (rapidfuzz) | `1177.873us` | **`13.89x`** | `2.841x` |
| `ocr_matcher/large` | `56.587us` (`91.263`) | `53.650us` | `299.975us` | `432.425us` (rapidfuzz) | `1924.500us` | **`5.30x`** | `7.642x` |
| `rag_chunker/small` | `0.762us` (`0.835`) | `0.738us` | `5.553us` | `0.729us` (c_ext) | `4.344us` | **`7.28x`** | `0.956x` |
| `rag_chunker/medium` | `4.960us` (`5.452`) | `5.254us` | `43.933us` | `4.888us` (c_ext) | `23.595us` | **`8.86x`** | `0.985x` |
| `rag_chunker/large` | `40.472us` (`45.468`) | `36.975us` | `530.550us` | `39.082us` (c_ext) | `158.337us` | **`13.11x`** | `0.966x` |

- Primary 31r peak RSS: `202,056 KB`.

### 2.3 Standalone `codon build -release` Executable (Separate No-Python-ABI Category)

Measured separately because standalone AOT executables run without CPython FFI boundaries (compile `26.14s`, stripped binary `322,744 B`, noop wall `21.86ms`, total 21-round harness wall `14.21s`):

| Case | Standalone Variant(s) p50 (us) | Mojo Hotloop Def p50 (us) |
|------|---------------------------------|---------------------------|
| `quant_backtest/ticks_100k` | standalone: `550.880us` | `407.127us` |
| `ar_spatial/small` | standalone_list: `0.514us`, standalone_numpy: `0.524us` | `0.541us` |
| `ar_spatial/medium` | standalone_list: `5.356us`, standalone_numpy: `5.381us` | `1.954us` |
| `ar_spatial/large` | standalone_list: `55.230us`, standalone_numpy: `54.626us` | `16.410us` |
| `geo_distance/short` | standalone_list: `10.234us`, standalone_numpy: `10.497us` | `4.854us` |
| `geo_distance/medium` | standalone_list: `89.525us`, standalone_numpy: `95.570us` | `45.893us` |
| `geo_distance/large` | standalone_list: `844.836us`, standalone_numpy: `889.082us` | `558.470us` |
| `pdf_cleaner/small` | standalone: `43.796us` | `4.913us` |
| `pdf_cleaner/medium` | standalone: `418.759us` | `40.238us` |
| `pdf_cleaner/large` | standalone: `3895.920us` | `397.195us` |
| `pii_scrubber/empty` | standalone: `0.022us` | `0.062us` |
| `pii_scrubber/short` | standalone: `5.298us` | `0.286us` |
| `pii_scrubber/medium` | standalone: `904.408us` | `27.334us` |
| `pii_scrubber/large` | standalone: `11104.118us` | `333.755us` |
| `ocr_matcher/small` | standalone: `12.693us` | `1.642us` |
| `ocr_matcher/medium` | standalone: `131.435us` | `18.137us` |
| `ocr_matcher/large` | standalone: `197.833us` | `53.100us` |
| `rag_chunker/small` | standalone: `0.633us` | `0.669us` |
| `rag_chunker/medium` | standalone: `3.348us` | `5.168us` |
| `rag_chunker/large` | standalone: `18.377us` | `41.825us` |

---

## 3. End-to-End Real-World Pipelines (4-Way, 21-Round Interleaved)

| Workload | Route | Mojo Hotloop p50 | Codon `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|-------|------------------|---------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `native` | `1.876us` | `3.223us` | `32.108us` | `3.881us` | **`2.07x`** | **`1.72x`** | **`17.11x`** |
| `log_scan_metrics(30)` | `native` | `0.266us` | `0.340us` | `28.034us` | `0.687us` | **`2.59x`** | **`1.28x`** | **`105.42x`** |
| `http_log_classifier(67)` | `native` | `0.191us` | `0.198us` | `24.044us` | `0.652us` | **`3.42x`** | **`1.04x`** | **`126.20x`** |
| `http_log_classifier(375)` | `native` | `0.198us` | `0.487us` | `25.193us` | `1.457us` | **`7.35x`** | **`2.46x`** | **`127.04x`** |
| `unicode_doc_probe(1940cp)` | `native` | `1.014us` | `8.775us` | `43.136us` | `1.669us` | **`1.65x`** | **`8.66x`** | **`42.55x`** |
| `score_log_batch(def,n=280)` | `native` | `116.695us` | `175.799us` | `158.601us` | `276.315us` | **`2.37x`** | **`1.51x`** | **`1.36x`** |
| `score_log_batch(frc,n=280)` | `native` | `119.661us` | `175.243us` | `165.685us` | `280.777us` | **`2.35x`** | **`1.46x`** | **`1.38x`** |
| `csv_clean_sum(rows=300)` | `native` | `123.631us` | `136.718us` | `169.753us` | `179.571us` | **`1.45x`** | **`1.11x`** | **`1.37x`** |
| `parse_audit_blob(def,n=240)` | `native` | `124.285us` | `158.550us` | `153.605us` | `268.027us` | **`2.16x`** | **`1.28x`** | **`1.24x`** |

Mojo Hotloop outperforms CPython (`1.45x`–`7.35x`), Codon `--pyext` (`1.04x`–`8.66x`), and `@codon.jit` across all 9 real-world rows.

---

## 4. Alpha.10 Unseen Holdouts (Hotloop vs Codon `--pyext` vs CPython)

| Holdout | Route (def/frc) | Hotloop p50 | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-----------------|-------------|---------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `python_fallback_slower/native` | `71.251us` | `57.668us` | `64.945us` | `0.91x` | `0.81x` |
| `split_url_leaf` | `native/native` | `1.289us` | `0.633us` | `0.752us` | `0.58x` | `0.49x` |
| `format_status_flags` | `native/native` | `0.537us` | `0.851us` | `0.334us` | `0.62x` | `1.59x` |
| `filter_batch_records(160)` | `native/native` | `47.687us` | `11.396us` | `56.952us` | `1.19x` | `0.24x` |
| `classify_events(n=200)` | `native/native` | `111.731us` | `59.312us` | `131.393us` | `1.18x` | `0.53x` |

- Holdout honesty note: `parse_kv_partition(n=120)` falls back in default mode (`python_fallback_slower`) due to `list[str]` return boxing cost, while `format_status_flags` beats Codon `--pyext` (`1.59x`), `filter_batch_records(160)` and `classify_events(n=200)` beat CPython (`1.19x`, `1.18x`) cleanly natively, and Codon `--pyext` leads on per-line partition/split holdout loops (`0.24x`–`0.81x`).

---

## 5. Compile Time, Peak RSS & Artifact Size vs Exaloop Codon

| App / Target | Mojo Cold | Mojo Cold RSS | Mojo Edit Rebuild | Mojo Edit RSS | Mojo Warm CLI | Mojo `.so` | Codon `--pyext` Compile | Codon RSS | Codon `.so` |
|--------------|-----------|---------------|-------------------|---------------|---------------|------------|-------------------------|-----------|-------------|
| `quant_backtest` | `11.20s` | `325,072 KB` | `3.20s` | `164,352 KB` | `1.49s` | `182,808 B` | `16.12s` | `483,668 KB` | `118,656 B` |
| `pii_scrubber` | `10.50s` | `329,692 KB` | `3.83s` | `169,472 KB` | `1.19s` | `198,480 B` | `16.64s` | `498,816 KB` | `153,360 B` |
| `rag_chunker` | `11.30s` | `346,376 KB` | `3.45s` | `168,960 KB` | `1.02s` | `216,856 B` | `15.96s` | `490,148 KB` | `119,264 B` |

- `@codon.jit` cold startup + JIT compile benchmark: `29.69s` wall, `945,068 KB` RSS (JIT import=0.409s dec=25.17s first_call=3.31s total=28.89s).

---

## 6. Verification, Safety & Release-Readiness Gates (All Re-Run Post-Final-Edit)

- **Full `pytest` suite (`pytest -q --tb=short`)**: **`451 passed, 0 failed, 0 skipped`** (`82` expected fallback warnings, `405.55s`), including `tests/test_alpha10_general.py` (2/2) and `tests/test_alpha10_safety.py` (4/4).
- **7 Canonical Applications (`7,220` checks total)**: `quant_backtest` (`1,117/1,117`), `pii_scrubber` (`1,019/1,019`), `rag_chunker` (`1,020/1,020`), `ocr_matcher` (`1,020/1,020`), `geo_distance` (`1,014/1,014`), `ar_spatial` (`1,010/1,010`), `pdf_cleaner` (`1,020/1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector/verify.py` (Disclosed Separately)**: Rebuilt cleanly (`fast.so`); exited `1` with `34 checks, 30 mismatches` (0 numerical mismatches; `python_fallback_slower` and `python_fallback_semantics` policy fallbacks).
- **M0 Reference Controls (`tools/run_m0_reference.py`)**:
  - Frozen `reference/m0-v1` & `reference/m0-v2`: `git diff --exit-code` clean.
  - Positive: **`25/25`** (`build_success: 25`, `default_native: 15`, `forced_native: 20`, `failures: []`).
  - Negative (`--no-build`): Exited `1` (`build_success: 0`, `55` required-native failures).
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15 cases, 0 mismatches, release_blocked: false`); `audit/test_cache_invalidation.py` (`6 tests OK` in `28.025s`).
- **Docs & Benchmark Ledger Checks**: `tools/check_review_docs.py` passed; `benchmarks/generate_benchmark_reports.py --check` passed cleanly (`exit 0`).
- **`PYTHONMALLOC=debug -X dev` Allocator Verification**: Clean pass (`exit 0`) across all 7 canonical `verify.py` harnesses.
- **Offline Wheel & Sdist Isolation Smoke Test**: Built `mojo_hotloop-0.3.0a10.dev0-cp312-cp312-linux_x86_64.whl` (`266,356 B` / `261K`) and `mojo_hotloop-0.3.0a10.dev0.tar.gz` (`284K`) offline; installed `--no-index` into an isolated venv and passed `tools/native_ci_smoke.py` (`OFFLINE_WHEEL_SMOKE_VERIFIED`).

---

## 7. Honest Disclosure & Known Limitations

1. **ABI Specialization**: Direct offset fast paths require GIL-enabled CPython `3.12.16` on little-endian Linux `x86_64`. CPython `3.13+`, free-threaded builds (`Py_GIL_DISABLED`), and sub-classed/non-exact types are guarded at compile time and runtime and route safely to Python fallback.
2. **Competitive Fairness**: Codon `v0.20.8` (`codon-jit 0.5.8`) was installed and benchmarked purely outside the repository (`/home/gaurav/.codon_iso`). Standalone Codon `-release` binaries bypass CPython object boundaries altogether and are reported in a separate category (`2.3`) with their binary size/startup/compile costs disclosed alongside kernel timing.
3. **Microbenchmarks**: On `pii_scrubber/empty` (`0.062us` vs `0.047us` C++ `-O3`), C-API trampoline guards + refcount return remain `0.76x` of raw `METH_O` C++; on `split_url_leaf`, `filter_batch_records`, and `classify_events`, Codon `--pyext` remains faster on repeated string partitioning.

**Recovery / Branching**:
- Alpha.10 checkpoint tag: `checkpoint/v0.3.0-alpha.10`
- Continuous Alpha.11 branch: `v0.3.0/alpha.11-engineering`
- Prior immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.9`
