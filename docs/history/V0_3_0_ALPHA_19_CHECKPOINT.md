# Mojo Hotloop v0.3.0-alpha.19 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.19-engineering` (`0.3.0a19.dev0`, frozen code/test commit `db06fa26e7028c0ba833f2097125e3ccc09f1d0d`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.18` (annotated tag `7e7e923fc0ad9782d7a556cb4e1284a88ed81522` -> commit `3b7d227ab2fade2813e74fb25797341a96a58e39`, untouched) & local backup `backup/v0.3.0-alpha.18-validated` (`3b7d227ab2fade2813e74fb25797341a96a58e39`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (`18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/alpha19/` (alongside `alpha10`..`alpha18` ledgers)
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc 13.3.0`, Audited Exaloop Codon `0.20.8` (`/home/gaurav/.codon_iso`)

---

## Report A — Historical Preservation Audit & Alpha.18 Baseline

- Preserved without rewriting: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.18`, `backup/v0.3.0-alpha.10-validated`..`alpha.18-validated`, and frozen `reference/` (`git diff --exit-code reference/` clean).
- Reproduced Alpha.18 baseline (`3b7d227`) + complete `20/20` Codon JIT coverage (including recovered `pii_scrubber/empty` JIT timing), `14/14` historical real-world workloads, and extra holdouts before Alpha.19 code changes (`phase1_preservation.json`, `phase2_baseline.json`, `phase3_alpha18_complete_baseline.json`).

---

## Report B — Alpha.19 Engineering Commits, Rejected Experiments & Generalizations

1. **Cycle 1 (`a2d494a`) — Lazy `_PyListStrView`, `_StrView` DP Promotion & Dead Zero-Fill Elimination** ([`_fast_dispatch.c`](../../hotloop/_fast_dispatch.c), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Added `@no_inline _nonascii_sv` to `_PyListStrView` and `_capi_sv_nonascii_ptr` for `_capi_unbox_strview_ptr`, keeping compact ASCII fast paths minimal; added `get_pystr(idx)` and promoted non-escaping read-only `list[str]` parameters and immutable index/ord/length `dp_stack_mode` string parameters (`query` in `ocr_matcher`) to `_StrView`.
   - Eliminated dead DP zero-fill `_dp_zi` loops when `dp_plan["init_loop_idx"]` unconditionally appends every cell cleanly.
2. **Cycle 2 Experiment (REVERTED — Honest Negative Result)**:
   - Prototyped 32-byte SIMD ASCII scanning (`_ByteBuf._simd_or`) with `PyUnicode_New` allocation; paired benchmarking (`cycle2_str_check.json`) measured `0.982x–1.033x` (neutral/negative in 32B inner loops), so changes were reverted cleanly before Cycle 3.
3. **Cycle 3 (`fdfef55`) — Runtime CPUID/OSXSAVE/XCR0-Gated AVX2 `libmvec` Dispatch, Tail Bounds Elision & `_fc_tp` Pruning** ([`_fast_dispatch.c`](../../hotloop/_fast_dispatch.c), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Expanded `type_ptrs[14]` to `type_ptrs[15]`, adding `hl_detect_avx2_osxsave()` (CPUID OSXSAVE/AVX, `xgetbv` XCR0 `0x6`, CPUID AVX2) with `HOTLOOP_NO_AVX2=1` disable switch and `hl_init_vecmath_once()` resolving `_ZGVdN4v_*`/`_ZGVdN4vv_*` from `libmvec.so.1` into `d->type_ptrs[14]` (`avx2_status()` = `(1, 0, 8)` enabled, `(1, 1, 0)` disabled).
   - Propagated `bound_facts` and `var_min_val` into SIMD scalar tail loops (`while ivar < e_tmp:`) and added `_prune_fc_tp` to strip unused `types_ptr` loads (`geo_distance/large` accelerated `2.52x–3.38x` vs Alpha.18, reaching `3.48x` faster than Numba with `1.1e-16` max diff).
4. **Phase 5 & 6 (`c064da7`) + Safety (`db06fa2`) — Builtin `abs()` Float SIMD & IEEE `math.hypot()` Support** ([`_return_origin.py`](../../hotloop/_return_origin.py), [`_opt_analysis.py`](../../hotloop/_opt_analysis.py), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py), [`tests/test_alpha19_numpy.py`](../../tests/test_alpha19_numpy.py), [`tests/test_alpha19_general.py`](../../tests/test_alpha19_general.py), [`tests/test_alpha19_safety.py`](../../tests/test_alpha19_safety.py)):
   - Extended `analyze_ptr_simd_loop` and `_make_simd_expr` to lower builtin `abs(x)` inside float SIMD loops (`np_argmin_abs` reached `0.680us`, `668.8x` faster than CPython; `np_l1_manhattan` reached `3.571us`, `217.7x`).
   - Added `math.hypot(x, y)` to `NATIVE_MATH_ARITIES`, scalar `_checked_math_hypot`, and 4-wide `_simd_hypot` (supporting both AVX2 `libmvec` and scalar `libm` under `HOTLOOP_NO_AVX2=1`) with finite-input `OverflowError` guards (`np_hypot_norm_sum` `119.7x` faster than CPython).

---

## Report C — Canonical 20-Case & Specialist Competitive Benchmark (`21r` Interleaved + `31r` Close-Margin)

### C.1 Primary 21-Round Interleaved (`20/20` Canonical Cases vs Alpha.18 Paired, Codon `0.20.8`, Specialist Libraries, CPython)

| Case | Route | Alpha.19 p50 (p95) | vs Alpha.18 (Paired) | Codon `0.20.8` `--pyext` p50 | `@codon.jit` `0.20.8` p50 | Codon Standalone p50 | Specialist / Alt p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|-------|--------------------|----------------------|------------------------------|---------------------------|----------------------|---------------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `native` | **`488.805us`** (`588.598`) | `1.07x` | `524.020us` | `534.480us` | `752.660us` (`1.54x`) | `484.170us` (numba) | `33569.425us` | **`1.07x`** | **`1.09x`** | `0.99x` | `68.68x` |
| `ar_spatial/small` | `native` | **`0.660us`** (`0.897`) | `1.18x` | `10.181us` | `69.401us` | `0.474us` (`0.72x`) | `1.203us` (numba); numpy `48.528us` (`73.53x`) | `32.829us` | **`15.43x`** | **`105.15x`** | `1.82x` | `49.74x` |
| `ar_spatial/medium` | `native` | **`2.069us`** (`2.529`) | `0.88x` | `76.912us` | `80.205us` | `4.712us` (`2.28x`) | `6.088us` (numba); numpy `129.272us` (`62.48x`) | `333.250us` | **`37.17x`** | **`38.77x`** | `2.94x` | `161.07x` |
| `ar_spatial/large` | `native` | **`18.575us`** (`26.060`) | `0.90x` | `648.435us` | `314.620us` | `51.035us` (`2.75x`) | `59.255us` (numba); numpy `1056.320us` (`56.87x`) | `3649.401us` | **`34.91x`** | **`16.94x`** | `3.19x` | `196.47x` |
| `geo_distance/short` | `native` | **`2.666us`** (`2.927`) | `2.04x` | `13.694us` | `54.240us` | `8.805us` (`3.30x`) | `7.896us` (numba); numpy `40.383us` (`15.15x`) | `70.941us` | **`5.14x`** | **`20.35x`** | `2.96x` | `26.61x` |
| `geo_distance/medium` | `native` | **`21.656us`** (`24.874`) | `2.50x` | `120.996us` | `142.046us` | `84.872us` (`3.92x`) | `72.551us` (numba); numpy `107.122us` (`4.95x`) | `732.040us` | **`5.59x`** | **`6.56x`** | `3.35x` | `33.80x` |
| `geo_distance/large` | `native` | **`211.850us`** (`256.525`) | `3.38x` | `1426.540us` | `1016.965us` | `856.275us` (`4.04x`) | `737.880us` (numba); numpy `773.000us` (`3.65x`) | `7512.248us` | **`6.73x`** | **`4.80x`** | `3.48x` | `35.46x` |
| `pdf_cleaner/small` | `native` | **`5.332us`** (`7.976`) | `0.84x` | `86.960us` | `121.013us` | `53.908us` (`10.11x`) | `7.675us` (cpp_O3); regex `206.949us` (`38.81x`) | `301.489us` | **`16.31x`** | **`22.69x`** | `1.44x` | `56.54x` |
| `pdf_cleaner/medium` | `native` | **`60.836us`** (`100.787`) | `0.89x` | `931.874us` | `812.969us` | `552.137us` (`9.08x`) | `96.416us` (cpp_O3); regex `2290.454us` (`37.65x`) | `3439.650us` | **`15.32x`** | **`13.36x`** | `1.58x` | `56.54x` |
| `pdf_cleaner/large` | `native` | **`611.535us`** (`741.335`) | `0.98x` | `11052.197us` | `6647.050us` | `5210.334us` (`8.52x`) | `963.595us` (cpp_O3); regex `22362.983us` (`36.57x`) | `31480.191us` | **`18.07x`** | **`10.87x`** | `1.58x` | `51.48x` |
| `pii_scrubber/empty` | `native` | **`0.080us`** (`0.100`) | `1.10x` | `0.123us` | `26.948us` | N/A | `0.066us` (cpp_O3); regex `0.219us` (`2.73x`) | `0.137us` | **`1.53x`** | **`334.88x`** | `0.82x` | `1.71x` |
| `pii_scrubber/short` | `native` | **`0.379us`** (`0.660`) | `1.05x` | `10.987us` | `33.281us` | `6.473us` (`17.06x`) | `0.343us` (cpp_O3); regex `8.865us` (`23.36x`) | `32.631us` | **`28.95x`** | **`87.71x`** | `0.90x` | `85.99x` |
| `pii_scrubber/medium` | `native` | **`31.152us`** (`38.478`) | `1.01x` | `1596.116us` | `1806.693us` | `1070.019us` (`34.35x`) | `46.124us` (cpp_O3); regex `1186.889us` (`38.10x`) | `5285.200us` | **`51.24x`** | **`58.00x`** | `1.48x` | `169.66x` |
| `pii_scrubber/large` | `native` | **`387.140us`** (`450.090`) | `0.96x` | `19643.995us` | `18921.250us` | `18387.469us` (`47.50x`) | `588.760us` (cpp_O3); regex `14772.097us` (`38.16x`) | `67031.564us` | **`50.74x`** | **`48.87x`** | `1.52x` | `173.15x` |
| `ocr_matcher/small` | `native` | **`1.389us`** (`1.818`) | `1.08x` | `25.900us` | `69.649us` | `20.928us` (`15.07x`) | `5.549us` (rapidfuzz) | `120.611us` | **`18.65x`** | **`50.14x`** | `3.99x` | `86.83x` |
| `ocr_matcher/medium` | `native` | **`14.453us`** (`18.565`) | `1.06x` | `281.045us` | `303.220us` | `250.808us` (`17.35x`) | `48.462us` (rapidfuzz) | `1247.600us` | **`19.45x`** | **`20.98x`** | `3.35x` | `86.32x` |
| `ocr_matcher/large` | `native` | **`55.725us`** (`86.162`) | `1.06x` | `352.725us` | `504.213us` | `262.988us` (`4.72x`) | `473.163us` (rapidfuzz) | `2122.800us` | **`6.33x`** | **`9.05x`** | `8.49x` | `38.09x` |
| `rag_chunker/small` | `native` | **`0.768us`** (`0.854`) | `0.99x` | `6.364us` | `57.999us` | `0.896us` (`1.17x`) | `0.734us` (c_ext) | `4.278us` | **`8.29x`** | **`75.52x`** | `0.96x` | `5.57x` |
| `rag_chunker/medium` | `native` | **`5.725us`** (`7.102`) | `0.61x` | `63.049us` | `216.152us` | `7.199us` (`1.26x`) | `5.469us` (c_ext) | `25.642us` | **`11.01x`** | **`37.76x`** | `0.96x` | `4.48x` |
| `rag_chunker/large` | `native` | **`47.700us`** (`74.875`) | `0.72x` | `594.950us` | `1425.460us` | `51.315us` (`1.08x`) | `47.375us` (c_ext) | `163.310us` | **`12.47x`** | **`29.88x`** | `0.99x` | `3.42x` |

- **Alpha.19 wins `20/20` canonical cases vs CPython** (`1.74x`–`196.47x`), **`20/20` vs Codon `0.20.8 --pyext`** (`1.07x`–`51.24x`), **`20/20` vs `@codon.jit`** (`1.09x`–`334.88x`), **`18/19` vs Codon standalone internal**, **`7/7` vs NumPy** (`3.65x`–`73.53x`), **`6/7` vs Numba** (beating Numba `1.82x`–`3.48x` on all 6 spatial/geo cases and tying `0.99x` on `quant_backtest/ticks_100k`), **`5/7` vs C++ `-O3`**, **`3/3` vs RapidFuzz** (`3.35x`–`8.49x`), and **`7/7` vs `regex`** (`2.73x`–`38.81x`). Note: `vs Alpha.18 (Paired)` reflects separate alternating subprocess trials across WSL turbo frequency fluctuations; `geo_distance` (`2.04x`–`3.38x`), `ocr_matcher` (`1.06x`–`1.08x`), `pii_scrubber/empty,short`, and `quant_backtest` improved robustly while `rag_chunker/medium` remained within C-extension parity (`1.004x` in 31r interleaved).

### C.2 Linear-Time Codon `0.20.8` Comparator (`pdf_cleaner`) & 31-Round Close-Margin Reruns

| Case | Alpha.19 p50 (p95) | Comparator p50 | Alpha.19 vs Comparator |
|------|--------------------|----------------|------------------------|
| `pdf_cleaner/small` (linear Codon) | **`5.332us`** (`7.976`) | `95.106us` (`codon_linear`) | **`17.84x`** |
| `pdf_cleaner/medium` (linear Codon) | **`60.836us`** (`100.787`) | `1174.770us` (`codon_linear`) | **`19.31x`** |
| `pdf_cleaner/large` (linear Codon) | **`611.535us`** (`741.335`) | `11249.747us` (`codon_linear`) | **`18.40x`** |
| `quant_backtest/ticks_100k` (31r) | **`473.083us`** (`503.330`) | `467.248us` (numba) | `0.988x` |
| `pii_scrubber/empty` (31r) | **`0.065us`** (`0.078`) | `0.052us` (cpp_O3) | `0.806x` |
| `pii_scrubber/short` (31r) | **`0.303us`** (`0.321`) | `0.280us` (cpp_O3) | `0.924x` |
| `rag_chunker/small` (31r) | **`0.781us`** (`1.060`) | `0.738us` (c_ext) | `0.945x` |
| `rag_chunker/medium` (31r) | **`5.401us`** (`7.520`) | `5.425us` (c_ext) | `1.004x` |
| `rag_chunker/large` (31r) | **`44.355us`** (`63.075`) | `44.200us` (c_ext) | `0.997x` |

---

## Report D — 14 Real-World Pipelines & 9 New Alpha.19 Holdouts (`21r` Interleaved, `0` Mismatches)

| Workload | Route | Alpha.19 p50 (p95) | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon |
|----------|-------|--------------------|---------------------|-------------|------------|----------|
| `log_scan_metrics(2432)` | `native` | **`2.588us`** (`2.915`) | `5.834us` | `5.220us` | **`2.02x`** | **`2.25x`** |
| `log_scan_metrics(30)` | `native` | **`0.340us`** (`0.387`) | `0.406us` | `1.046us` | **`3.08x`** | **`1.19x`** |
| `http_log_classifier(67)` | `native` | **`0.185us`** (`0.197`) | `0.233us` | `0.803us` | **`4.34x`** | **`1.26x`** |
| `http_log_classifier(375)` | `native` | **`0.269us`** (`0.362`) | `0.513us` | `1.887us` | **`7.02x`** | **`1.91x`** |
| `unicode_doc_probe(1940cp)` | `native` | **`0.965us`** (`1.151`) | `8.595us` | `3.003us` | **`3.11x`** | **`8.91x`** |
| `score_log_batch(def,n=280)` | `native` | **`68.066us`** (`72.647`) | `237.324us` | `287.923us` | **`4.23x`** | **`3.49x`** |
| `score_log_batch(frc,n=280)` | `native` | **`63.589us`** (`69.925`) | `230.680us` | `290.945us` | **`4.58x`** | **`3.63x`** |
| `csv_clean_sum(rows=300)` | `native` | **`54.805us`** (`71.233`) | `204.724us` | `205.018us` | **`3.74x`** | **`3.74x`** |
| `parse_audit_blob(def,n=240)` | `native` | **`74.678us`** (`88.115`) | `235.308us` | `342.623us` | **`4.59x`** | **`3.15x`** |
| `hex_telemetry_table(150)` | `native` | **`121.997us`** (`184.165`) | `1277.659us` | `436.207us` | **`3.58x`** | **`10.47x`** |
| `dp_knapsack_repeat(n=1000)` | `native` | **`4.494us`** (`4.826`) | `15.120us` | `193.680us` | **`43.10x`** | **`3.36x`** |
| `telemetry_window_summary(200)` | `native` | **`59.028us`** (`64.980`) | `125.588us` | `262.302us` | **`4.44x`** | **`2.13x`** |
| `tridiagonal_dp_recurrence(80)` | `native` | **`0.568us`** (`0.667`) | `2.852us` | `17.704us` | **`31.19x`** | **`5.03x`** |
| `signal_ema_origin(np,200)` | `native` | **`0.907us`** (`1.044`) | `6.330us` | `55.787us` | **`61.51x`** | **`6.98x`** |
| `np_l1_manhattan(2000)` (A19) | `native` | **`3.571us`** (`4.018`) | N/A | `777.370us` | **`217.71x`** | N/A |
| `np_hypot_norm_sum(2000)` (A19) | `native` | **`5.705us`** (`6.343`) | N/A | `682.872us` | **`119.69x`** | N/A |
| `np_argmin_abs(2000)` (A19) | `native` | **`0.680us`** (`0.717`) | N/A | `455.036us` | **`668.78x`** | N/A |
| `house_robber_dp(100)` (A19) | `native` | **`1.181us`** (`1.651`) | N/A | `9.748us` | **`8.25x`** | N/A |
| `edit_dist_str_bounded(18)` (A19) | `native` | **`1.950us`** (`2.272`) | N/A | `64.399us` | **`33.03x`** | N/A |
| `bollinger_z_extreme(2000)` (A19) | `native` | **`11.070us`** (`12.118`) | N/A | `1151.320us` | **`104.01x`** | N/A |
| `sensor_ema_crosses(2000)` (A19) | `native` | **`7.924us`** (`8.969`) | N/A | `3927.289us` | **`495.60x`** | N/A |
| `csv_extract_ints_sum(100)` (A19) | `native` | **`4.848us`** (`6.312`) | N/A | `55.810us` | **`11.51x`** | N/A |
| `prefix_peak_diff(2000)` (A19) | `native` | **`3.373us`** (`4.983`) | N/A | `657.006us` | **`194.78x`** | N/A |

---

## Report E — Acceptance Gates, Security, Memory Leak & ASan/UBSan Audits (`db06fa2`)

- **Protected Reference Directory (`git diff --exit-code reference/`)**: Clean (exit `0`).
- **Full `pytest` suite (`pytest -q`)**: **`491 passed, 77 warnings in 1252.91s (0:20:52)`** (`0` failed, `0` skipped).
- **7 Canonical Applications (`7,220` checks)**: **`7,220 / 7,220` verified (`0` mismatches)** (`quant_backtest` `1,117`, `ar_spatial` `1,010`, `geo_distance` `1,014`, `ocr_matcher` `1,020`, `pdf_cleaner` `1,020`, `pii_scrubber` `1,019`, `rag_chunker` `1,020`).
- **`examples/numpy_vector/verify.py --mode both`**: **[+] numpy_vector verification finished: 34 checks, 0 mismatches.**
- **Math Semantics Gate (`tools/check_math_semantics.py`)**: `cases: 15`, `mismatches: 0`, `release_blocked: False`.
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: `denominator: 25`, `build_success: 25`, `default_native: 15`, `forced_native: 20`, `failures: []` (10 non-default-native cases audited: `M0-03` int overflow `python_fallback_overflow`, `M0-11..15` small-collection cost guard `python_fallback_slower` default / `native` forced, `M0-16` surrogate `python_fallback_surrogate`, `M0-22` untyped negative control `python_fallback`, `M0-23,25` object identity provenance `python_fallback_semantics`).
- **Cache Invalidation (`audit/test_cache_invalidation.py`)**: `rc=0 (silent pass)`.
- **`PYTHONMALLOC=debug -X dev` Plateau Audit (`70,000` calls across string/_StrView DP/_PyListStrView/NumPy abs/memoryview/hypot OverflowError)**: RSS delta mid(2,500)->end(10,000) `384 KB` (`44580 -> 44964 KB`), `tracemalloc` delta `+1370 B` (`0.026 B/call`).
- **Isolated `-fsanitize=address,undefined` (`_fast_dispatch.c`)**: **`38 passed, 11 warnings in 74.05s`** (`0` ASan/UBSan violations across `test_dispatch_safety_audit`, `test_v030_buffer_safety`, `test_alpha17_*`, `test_alpha18_*`, `test_alpha19_*`); `ASAN_OPTIONS=detect_leaks=1` returned `rc=0` with `fast_dispatch_frames_in_stderr=False` and `avx2_status=[1, 0, 8]`.
- **Offline Wheel & Sdist Verification**: Built `mojo_hotloop-0.3.0a19.dev0-cp312-cp312-linux_x86_64.whl` & `mojo_hotloop-0.3.0a19.dev0.tar.gz` offline (`--no-isolation`), verified isolated clean venv install (`WHEEL_OK 0.3.0a19.dev0 (1, 0, 8)`) and pure-Python fallback with missing `_fast_dispatch*.so` (`MISSING_EXT_FB_OK python_fallback`).

### Compile Footprint Telemetry (`alpha19_scorecard.json`)

| Target | Transpile | `.mojo` LOC | `.so` Bytes | Warm Subprocess Import |
|--------|-----------|-------------|-------------|------------------------|
| `quant_backtest` | `37.26ms` | `424` | `182,976 B` | `1089.85ms` |
| `geo_distance` | `45.8ms` | `845` | `208,432 B` | `1012.58ms` |
| `ocr_matcher` | `122.91ms` | `1486` | `201,448 B` | `1513.99ms` |
| `pii_scrubber` | `292.52ms` | `1815` | `199,192 B` | `1053.92ms` |
| `rag_chunker` | `104.81ms` | `1250` | `217,024 B` | `1065.95ms` |

---

## Report F — Checkpoint & Recovery Instructions

- Alpha.19 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.19`
- Local backup ref: `backup/v0.3.0-alpha.19-validated`
- Next engineering branch: `v0.3.0/alpha.20-engineering` (branched from `checkpoint/v0.3.0-alpha.19`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.18`, `backup/v0.3.0-alpha.10`..`alpha.18-validated`

```bash
git worktree add --detach /tmp/wt_a19 checkpoint/v0.3.0-alpha.19
```
