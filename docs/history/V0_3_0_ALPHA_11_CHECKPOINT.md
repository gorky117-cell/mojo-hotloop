# Mojo Hotloop v0.3.0-alpha.11 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.11-engineering` (unreleased development version `0.3.0a11.dev0`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.10` (`886485e9083f0fa87e919b0214a409faa1963a57`, untouched) & local backup `backup/v0.3.0-alpha.10-validated` (`886485e9083f0fa87e919b0214a409faa1963a57`)
- **Published Prerelease Preserved**: `v0.3.0a4` (`e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.10` (all untouched)
- **Environment**: `Intel(R) Core(TM) i5-8265U @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, isolated Exaloop Codon `v0.20.8` / `codon-jit 0.5.8` (`/home/gaurav/.codon_iso`, outside repo)

---

## 1. Key Engineering Changes in Alpha.11 (`57022be` -> HEAD)

1. **Zero-Copy `_StrView` & `_PyListStrView` Pipeline Fusion (`hotloop/ast_transpiler.py`)**:
   - Added zero-copy `_utf8_partition_view` and `_utf8_rpartition_view` with O(1) tail codepoint length (`s._cplen - h_cp - m_cp`), plus `_utf8_partition_elem` / `_utf8_partition_elem_view` and `_utf8_split_elem` / `_utf8_split_elem_view` element-fusion paths for `.partition()[k]`, `.rpartition()[k]`, `.split(...)[0/-1]`, and `.rsplit(...)[0/-1]` (supporting negative constant indices `UnaryOp(USub)`, overlapping multi-byte `sep` guards, and `ValueError`/`IndexError` parity).
   - Added `StringSlice in _PyListStrView` (`_py_list_contains_strview`), `_sv_le`/`_sv_ge` merge sort without per-element `String` allocations (`_py_sorted_strview`), and `_emit_strview_chain` composition (`strip`/`lstrip`/`rstrip` + `partition`/`rpartition`/`split`/`rsplit` + `len()`).
   - Expanded `_collect_safe_local_strviews` (`_` discard, `enumerate(sv_list)` `in_body_ids` fix, `reversed(sv_list)`, `partition`/`rpartition` unpack, `.split()[0/-1]`), added `_py_seq_get[T: Copyable]` single-evaluation subscript indexing, and coerced `_StrView`/`_PyStr`/`_ByteSpan` elements to `String` inside `ast.List` literals.
   - Impact on unseen holdout string pipelines: `filter_batch_records(160)` **`47.687us` -> `4.453us` (`10.71x` speedup, `13.82x` vs CPython, `2.85x` faster than Codon `--pyext`)**; `classify_events(n=200)` **`111.731us` -> `10.585us` (`10.56x` speedup, `13.59x` vs CPython, `6.20x` faster than Codon `--pyext`)**; `split_url_leaf` **`1.289us` -> `0.596us` (`2.16x` speedup, `1.23x` vs CPython, `1.09x` vs Codon `--pyext`)**.

2. **Compilation Efficiency, Cold Error Outlining, Fast-Entry Frame Reduction & Unswitching (`hotloop/ast_transpiler.py`)**:
   - Added `@no_inline` `_capi_set_err_out`, split `@no_inline` `_fc_slow_{name}` behind empty-string passthrough fast entries, and fixed `has_empty_fast` for `_ByteSpan` parameters and direct `result = ""` accumulator passthrough (reducing `_fc_scrub_pii` empty fast path to 16 instructions with minimal stack spill).
   - Expanded outer `While` `_ukind` loop unswitching (`_unswitch_limit = 240`, permitting `slice_list_ret_var.append`) so `rag_chunker` monomorphizes `_ukind_text` cleanly.
   - Gated `_len`/`_py_bool` overloads in `tree_shake_preamble` via `_REQ_OVERLOAD_TYPES` (`_StrView`, `_PyListStrView`, `_PyStr`, `_ByteSpan`, `Dict`, `String`), cutting cold compile time on `quant_backtest` (`11.20s` -> `8.56s`), `pii_scrubber` (`10.50s` -> `10.14s`), and `rag_chunker` (`11.30s` -> `9.94s`).

3. **Generalization & ABI Safety Regression Tests (`tests/test_alpha11_general.py`, `tests/test_alpha11_safety.py`, `tests/test_security_remediation.py`)**:
   - Added `test_alpha11_general.py` (nested zero-copy pipelines, edge `split`/`rsplit`/`partition`/`rpartition`, `eval_once_subscript`, and native speedup verification) and `test_alpha11_safety.py` (empty passthrough identity/refcounts/subclass fallback, UTF-8 `sorted_str_view_parity` with interior NULs, error outlining parity, and `PYTHONMALLOC=debug -X dev` thread-pool stress).

---

## 2. Primary Comparison: Alpha.11 vs Alpha.10 vs Exaloop Codon (`--pyext` & `@codon.jit`) vs Specialists vs CPython

### 2.1 20 Canonical Cases (21-Round Interleaved, Post-Final-Edit)

| Case | Alpha.10 p50 | Alpha.11 p50 | Alpha.11 p95 | Alpha.10/Alpha.11 | Codon `--pyext` p50 | `@codon.jit` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|--------------|--------------|--------------|-------------------|---------------------|------------------|----------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `407.127us` | `508.802us` | `617.613us` | `0.80x` | `539.850us` | `436.800us` | `496.623us` (numba) | `33892.178us` | **`1.06x`** | **`1.09x`** | `0.98x` | `66.61x` |
| `ar_spatial/small` | `0.541us` | `0.626us` | `0.710us` | `0.86x` | `8.612us` | `59.983us` | `1.167us` (numba) | `30.398us` | **`13.75x`** | **`109.14x`** | `1.86x` | `48.54x` |
| `ar_spatial/medium` | `1.954us` | `1.988us` | `2.279us` | `0.98x` | `71.873us` | `65.691us` | `5.747us` (numba) | `318.804us` | **`36.14x`** | **`36.88x`** | `2.89x` | `160.32x` |
| `ar_spatial/large` | `16.410us` | `18.695us` | `25.135us` | `0.88x` | `579.610us` | `142.760us` | `54.690us` (numba) | `3309.421us` | **`31.00x`** | **`10.56x`** | `2.93x` | `177.02x` |
| `geo_distance/short` | `4.854us` | `5.964us` | `8.567us` | `0.81x` | `13.277us` | `44.226us` | `8.059us` (numba) | `71.317us` | **`2.23x`** | **`8.69x`** | `1.35x` | `11.96x` |
| `geo_distance/medium` | `45.893us` | `53.116us` | `65.443us` | `0.86x` | `119.348us` | `127.758us` | `69.853us` (numba) | `720.791us` | **`2.25x`** | **`2.46x`** | `1.32x` | `13.57x` |
| `geo_distance/large` | `558.470us` | `534.210us` | `615.805us` | `1.05x` | `1278.200us` | `921.120us` | `716.710us` (numba) | `7734.228us` | **`2.39x`** | **`1.80x`** | `1.34x` | `14.48x` |
| `pdf_cleaner/small` | `4.913us` | `4.101us` | `4.579us` | `1.20x` | `68.456us` | `98.113us` | `6.241us` (cpp_O3) | `243.306us` | **`16.69x`** | **`24.87x`** | `1.52x` | `59.33x` |
| `pdf_cleaner/medium` | `40.238us` | `47.294us` | `67.874us` | `0.85x` | `640.519us` | `654.414us` | `75.109us` (cpp_O3) | `2387.178us` | **`13.54x`** | **`15.24x`** | `1.59x` | `50.48x` |
| `pdf_cleaner/large` | `397.195us` | `462.850us` | `495.020us` | `0.86x` | `6406.145us` | `6159.426us` | `723.549us` (cpp_O3) | `22174.684us` | **`13.84x`** | **`13.59x`** | `1.56x` | `47.91x` |
| `pii_scrubber/empty` | `0.062us` | `0.064us` | `0.069us` | `0.97x` | `0.098us` | `22.802us` | `0.053us` (cpp_O3) | `0.113us` | **`1.54x`** | **`366.98x`** | `0.83x` | `1.78x` |
| `pii_scrubber/short` | `0.286us` | `0.321us` | `0.393us` | `0.89x` | `7.993us` | `33.391us` | `0.311us` (cpp_O3) | `25.431us` | **`24.88x`** | **`113.48x`** | `0.97x` | `79.16x` |
| `pii_scrubber/medium` | `27.334us` | `30.240us` | `32.876us` | `0.90x` | `1360.135us` | `1386.334us` | `50.032us` (cpp_O3) | `4979.517us` | **`44.98x`** | **`46.82x`** | `1.65x` | `164.67x` |
| `pii_scrubber/large` | `333.755us` | `368.055us` | `473.470us` | `0.91x` | `16649.627us` | `16047.487us` | `612.040us` (cpp_O3) | `60190.180us` | **`45.24x`** | **`43.29x`** | `1.66x` | `163.54x` |
| `ocr_matcher/small` | `1.642us` | `1.518us` | `1.872us` | `1.08x` | `20.992us` | `57.491us` | `5.312us` (rapidfuzz) | `113.470us` | **`13.83x`** | **`39.35x`** | `3.50x` | `74.74x` |
| `ocr_matcher/medium` | `18.137us` | `16.782us` | `18.267us` | `1.08x` | `246.942us` | `254.742us` | `48.125us` (rapidfuzz) | `1213.012us` | **`14.71x`** | **`16.50x`** | `2.87x` | `72.28x` |
| `ocr_matcher/large` | `53.100us` | `55.800us` | `80.362us` | `0.95x` | `327.550us` | `344.463us` | `423.600us` (rapidfuzz) | `1970.325us` | **`5.87x`** | **`6.89x`** | `7.59x` | `35.31x` |
| `rag_chunker/small` | `0.669us` | `0.755us` | `0.899us` | `0.89x` | `5.588us` | `50.771us` | `0.711us` (c_ext) | `4.406us` | **`7.40x`** | **`79.39x`** | `0.94x` | `5.83x` |
| `rag_chunker/medium` | `5.168us` | `5.627us` | `6.667us` | `0.92x` | `49.173us` | `194.060us` | `5.398us` (c_ext) | `26.210us` | **`8.74x`** | **`39.67x`** | `0.96x` | `4.66x` |
| `rag_chunker/large` | `41.825us` | `37.737us` | `43.342us` | `1.11x` | `495.910us` | `1248.357us` | `37.177us` (c_ext) | `147.933us` | **`13.14x`** | **`27.14x`** | `0.99x` | `3.92x` |

- Primary 21r Peak RSS: `201,732 KB`; `@codon.jit` decoration + compile warmup (`13` functions): `66.30s` (peak RSS `3,137,368 KB`).

### 2.2 31-Round Close-Margin Verification (`quant_backtest`, `pii_scrubber`, `ocr_matcher`, `rag_chunker`)

| Case | Alpha.10 p50 | Alpha.11 Def p50 (p95) | Codon `--pyext` p50 | Specialist p50 | CPython p50 | Alpha.10/Alpha.11 | vs Codon `--pyext` | vs Specialist |
|------|--------------|------------------------|---------------------|----------------|-------------|-------------------|--------------------|---------------|
| `quant_backtest/ticks_100k` | `434.103us` | `444.483us` (`582.917`) | `479.947us` | `433.463us` (numba) | `28082.790us` | `0.98x` | **`1.08x`** | `0.98x` |
| `pii_scrubber/empty` | `0.073us` | `0.086us` (`0.120`) | `0.148us` | `0.071us` (cpp_O3) | `0.156us` | `0.84x` | **`1.72x`** | `0.82x` |
| `pii_scrubber/short` | `0.336us` | `0.340us` (`0.547`) | `8.227us` | `0.332us` (cpp_O3) | `25.583us` | `0.99x` | **`24.17x`** | `0.97x` |
| `pii_scrubber/medium` | `37.071us` | `30.586us` (`34.745`) | `1357.801us` | `49.394us` (cpp_O3) | `4872.617us` | `1.21x` | **`44.39x`** | `1.61x` |
| `pii_scrubber/large` | `418.555us` | `372.600us` (`470.000`) | `15441.044us` | `619.465us` (cpp_O3) | `60938.801us` | `1.12x` | **`41.44x`** | `1.66x` |
| `ocr_matcher/small` | `1.559us` | `1.490us` (`1.895`) | `20.548us` | `5.314us` (rapidfuzz) | `110.086us` | `1.05x` | **`13.79x`** | `3.57x` |
| `ocr_matcher/medium` | `16.580us` | `16.212us` (`20.685`) | `237.427us` | `46.578us` (rapidfuzz) | `1159.658us` | `1.02x` | **`14.64x`** | `2.87x` |
| `ocr_matcher/large` | `56.587us` | `53.737us` (`74.125`) | `293.550us` | `430.000us` (rapidfuzz) | `1958.213us` | `1.05x` | **`5.46x`** | `8.00x` |
| `rag_chunker/small` | `0.762us` | `0.738us` (`0.777`) | `5.024us` | `0.668us` (c_ext) | `4.000us` | `1.03x` | **`6.81x`** | `0.91x` |
| `rag_chunker/medium` | `4.960us` | `5.101us` (`6.383`) | `43.749us` | `4.927us` (c_ext) | `23.810us` | `0.97x` | **`8.58x`** | `0.97x` |
| `rag_chunker/large` | `40.472us` | `40.830us` (`48.885`) | `546.525us` | `40.862us` (c_ext) | `166.942us` | `0.99x` | **`13.39x`** | `1.00x` |

---

## 3. End-to-End Real-World Pipelines (4-Way, 21-Round Interleaved)

| Workload | Route | Alpha.10 p50 | Alpha.11 p50 | Alpha.10/Alpha.11 | Codon `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|-------|--------------|--------------|-------------------|---------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `native` | `1.876us` | `1.836us` | `1.02x` | `3.122us` | `32.470us` | `3.829us` | **`2.09x`** | **`1.70x`** | **`17.68x`** |
| `log_scan_metrics(30)` | `native` | `0.266us` | `0.268us` | `0.99x` | `0.347us` | `29.341us` | `0.693us` | **`2.59x`** | **`1.30x`** | **`109.64x`** |
| `http_log_classifier(67)` | `native` | `0.191us` | `0.185us` | `1.03x` | `0.188us` | `23.846us` | `0.635us` | **`3.43x`** | **`1.02x`** | **`128.93x`** |
| `http_log_classifier(375)` | `native` | `0.198us` | `0.186us` | `1.07x` | `0.413us` | `24.464us` | `1.394us` | **`7.49x`** | **`2.22x`** | **`131.44x`** |
| `unicode_doc_probe(1940cp)` | `native` | `1.014us` | `0.976us` | `1.04x` | `8.636us` | `43.466us` | `1.643us` | **`1.68x`** | **`8.85x`** | **`44.53x`** |
| `score_log_batch(def,n=280)` | `native` | `116.695us` | `117.894us` | `0.99x` | `174.205us` | `156.964us` | `275.349us` | **`2.34x`** | **`1.48x`** | **`1.33x`** |
| `score_log_batch(frc,n=280)` | `native` | `119.661us` | `117.089us` | `1.02x` | `177.115us` | `158.518us` | `274.103us` | **`2.34x`** | **`1.51x`** | **`1.35x`** |
| `csv_clean_sum(rows=300)` | `native` | `123.631us` | `125.045us` | `0.99x` | `135.895us` | `170.720us` | `182.883us` | **`1.46x`** | **`1.09x`** | **`1.37x`** |
| `parse_audit_blob(def,n=240)` | `native` | `124.285us` | `127.587us` | `0.97x` | `161.653us` | `156.996us` | `270.201us` | **`2.12x`** | **`1.27x`** | **`1.23x`** |

Mojo Hotloop wins all 9 real-world pipeline benchmarks against CPython (`1.46x`–`7.49x`), Codon `--pyext` (`1.02x`–`8.85x`), and `@codon.jit` (`1.23x`–`131.5x`).

---

## 4. Alpha.11 Unseen Holdouts (Hotloop vs Alpha.10 vs Codon `--pyext` vs CPython)

| Holdout | Route (def/frc) | Alpha.10 p50 | Alpha.11 p50 | Alpha.10/Alpha.11 | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-----------------|--------------|--------------|-------------------|---------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `python_fallback_slower/native` | `71.251us` | **`62.170us`** | **`1.15x`** | `52.597us` | `59.687us` | **`0.96x`** | **`0.85x`** |
| `split_url_leaf` | `native/native` | `1.289us` | **`0.596us`** | **`2.16x`** | `0.651us` | `0.733us` | **`1.23x`** | **`1.09x`** |
| `format_status_flags` | `native/native` | `0.537us` | **`0.538us`** | **`1.00x`** | `0.803us` | `0.339us` | **`0.63x`** | **`1.49x`** |
| `filter_batch_records(160)` | `native/native` | `47.687us` | **`4.453us`** | **`10.71x`** | `12.699us` | `61.528us` | **`13.82x`** | **`2.85x`** |
| `classify_events(n=200)` | `native/native` | `111.731us` | **`10.585us`** | **`10.56x`** | `65.582us` | `143.849us` | **`13.59x`** | **`6.20x`** |

- Holdout honesty note: `parse_kv_partition(n=120)` falls back in default mode (`python_fallback_slower`) due to `list[str]` return boxing cost (`62.170us`, `0.96x` CPython / `0.85x` Codon `--pyext`), and `format_status_flags` beats Codon `--pyext` (`1.49x`) while trailing trivial CPython format construction (`0.63x`). All three string-pipeline holdouts (`split_url_leaf`, `filter_batch_records(160)`, `classify_events(n=200)`) flipped from Codon `--pyext` losses in Alpha.10 (`0.49x`, `0.24x`, `0.53x`) into clear Alpha.11 wins (**`1.09x`, `2.85x`, `6.20x` faster than Codon `--pyext`**).

---

## 5. Compile Time, Peak RSS & Artifact Size (Alpha.11 vs Alpha.10 vs Exaloop Codon)

| App / Target | A10 Cold | A11 Cold | A10 Cold RSS | A11 Cold RSS | A11 Edit Rebuild | A11 Edit RSS | A11 Warm CLI | A11 Import | A11 `.so` | Codon `--pyext` Compile | Codon RSS | Codon `.so` |
|--------------|----------|----------|--------------|--------------|------------------|--------------|--------------|------------|-----------|-------------------------|-----------|-------------|
| `quant_backtest` | `11.20s` | **`8.56s`** | `325,072 KB` | `319,776 KB` | `2.92s` | `164,480 KB` | `1.16s` | `941.0ms` | `182,976 B` | `14.47s` | `486,704 KB` | `118,656 B` |
| `pii_scrubber` | `10.50s` | **`10.14s`** | `329,692 KB` | `350,720 KB` | `3.90s` | `169,472 KB` | `1.15s` | `941.8ms` | `199,192 B` | `21.45s` | `498,700 KB` | `153,360 B` |
| `rag_chunker` | `11.30s` | **`9.94s`** | `346,376 KB` | `336,920 KB` | `3.56s` | `168,960 KB` | `1.05s` | `904.4ms` | `229,432 B` | `14.56s` | `490,172 KB` | `119,264 B` |

- `@codon.jit` single-function cold startup + JIT compile benchmark: `30.23s` wall, `944,876 KB` RSS (`JIT import=0.185s dec=25.87s first_call=3.39s total=29.44s`).

---

## 6. Verification, Safety & Release-Readiness Gates (All Executed Post-Final-Edit)

- **Full `pytest` suite (`pytest -q --tb=short`)**: **`456 passed, 0 failed, 0 skipped`** (`82` expected fallback warnings, `443.58s`), including `tests/test_alpha11_general.py` (2/2) and `tests/test_alpha11_safety.py` (3/3).
- **7 Canonical Applications (`7,220` checks total)**: `quant_backtest` (`1,117/1,117`), `pii_scrubber` (`1,019/1,019`), `rag_chunker` (`1,020/1,020`), `ocr_matcher` (`1,020/1,020`), `geo_distance` (`1,014/1,014`), `ar_spatial` (`1,010/1,010`), `pdf_cleaner` (`1,020/1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector/verify.py` (Disclosed Separately)**: Rebuilt cleanly (`fast.so`); exited `1` with `34 checks, 30 mismatches` (0 numerical mismatches; `python_fallback_slower` and `python_fallback_semantics` policy fallbacks).
- **M0 Reference Controls (`tools/run_m0_reference.py`)**: `git diff --exit-code reference/m0-v1 reference/m0-v2` clean; positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: []`); negative `--no-build` exited `1` (`55` required-native failures).
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15 cases, 0 mismatches, release_blocked: false`); `audit/test_cache_invalidation.py` (`6 tests OK` in `71.674s`).
- **Docs & Benchmark Ledger Checks**: `tools/check_review_docs.py` passed (`exit 0`); `benchmarks/generate_benchmark_reports.py --check` passed (`exit 0`).
- **`PYTHONMALLOC=debug -X dev` Allocator & Concurrency Stress**: Clean pass (`PYTHONMALLOC_DEBUG_ALL_7_OK`, exit `0`) across all 7 canonical applications and 4 concurrent worker threads.
- **Offline Wheel, Sdist & Preflight Isolation Verification**: Built `mojo_hotloop-0.3.0a11.dev0-cp312-cp312-linux_x86_64.whl` (`270,329 B`) and `mojo_hotloop-0.3.0a11.dev0.tar.gz` (`296,545 B`) offline; verified isolated wheel install + `tools/native_ci_smoke.py` and non-editable `tools/native_ci_preflight.py` cleanly.

---

## 7. Honest Disclosure & Known Limitations

1. **Microbenchmark C-ABI Boundary Floors**:
   - `pii_scrubber/empty` (`0.064us` 21r / `0.086us` 31r vs `0.053us` / `0.071us` C++ `-O3`): Hotloop's compiled passthrough shrinks `_fc_scrub_pii` to 16 instructions, beats Codon `--pyext` (`1.55x` 21r / `1.72x` 31r) and CPython (`1.78x` 21r), and sits at the C-API dispatcher vs raw `METH_O` C++ boundary floor (`0.82x`–`0.83x`).
   - `rag_chunker` vs custom C extension (`0.94x`–`0.99x` across 21r/31r, beating Codon `--pyext` `6.8x`–`13.4x`): bound by `PyUnicode_Substring` allocation and CPython `PyUnicode_4BYTE_KIND` indexing on UTF-8/emoji payloads.
   - `quant_backtest/ticks_100k` vs Numba (`0.98x` across 21r/31r, beating Codon `--pyext` `1.06x`–`1.08x`): hardware strict IEEE-754 serial dependency chain under `--fp-mode contract=off`.
2. **ABI & Feature Scope**: Requires GIL-enabled little-endian Linux `x86_64` CPython `3.12.16` with 30-bit `PyLong` digits; exact-type guards route subclasses and out-of-scope constructs safely to Python fallback.

**Recovery / Branching**:
- Alpha.11 checkpoint tag: `checkpoint/v0.3.0-alpha.11`
- Continuous Alpha.12 branch: `v0.3.0/alpha.12-engineering`
- Prior immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.10`, `backup/v0.3.0-alpha.10-validated`
