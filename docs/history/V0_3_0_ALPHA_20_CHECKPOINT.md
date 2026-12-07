# Mojo Hotloop v0.3.0-alpha.20 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.20-engineering` (`0.3.0a20.dev0`, frozen code/test commit `33a784b0556dee800344630582a5a212805e0aca`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.19` (cleanly preserved immutable alongside `backup/v0.3.0-alpha.19-validated`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (`18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/alpha20/` (alongside `alpha10`..`alpha19` ledgers)
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc 13.3.0`, Audited Exaloop Codon `0.20.8` (`/home/gaurav/.codon_iso`)

---

## Report A — Historical Preservation & `v0.3.0a4` Paired Baseline

- Preserved without rewriting: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.19`, `backup/v0.3.0-alpha.10-validated`..`alpha.19-validated`, and frozen `reference/` (`git diff --exit-code reference/` exit `0`).
- Audited `32` preserved refs and `82` DCO-signed commits prior to Alpha.20 (`phase1_preservation.json`); refreshed `.venv` editable installation metadata to `mojo-hotloop==0.3.0a20.dev0` (`9ec9020`).
- Executed controlled 3-trial x 21-round paired subprocess benchmark (`alpha20_paired_vs_a4_a19.json`) across `v0.3.0a4` (`e5e21319`), `Alpha.19` (`647610b`), and `Alpha.20` (`33a784b`): Alpha.20 outperformed `v0.3.0a4` on **`20/20`** canonical cases (`1.020x`–`2.750x`) while `v0.3.0a4` failed `examples/numpy_vector/verify.py --mode both` (`30` mismatches out of `34`, `rc=1`) vs Alpha.20 (`34 checks, 0 mismatches`, `rc=0`).

---

## Report B — Alpha.20 Engineering Commits & Expanded Capabilities

1. **Metadata Advance (`9ec9020`):** Updated version strings to `0.3.0a20.dev0` in `pyproject.toml`, `hotloop/__init__.py`, `tools/native_ci_preflight.py`, and `.github/workflows/ci.yml`.
2. **Cycle 1 (`b30c9ee`) — Code-Size & Branch-Prediction Hot-Path Tightening ([`hotloop/ast_transpiler.py`](../../hotloop/ast_transpiler.py)):**
   - Outlined non-compact `uraw_addr != 0` `stack_allocation` fallback from `_capi_init_unicode_uptr` into `@no_inline _capi_init_unicode_uptr_raw_fb`.
   - Added `llvm_intrinsic["llvm.expect.i1", Bool]` cold branch hints on `_ByteBuf._grow` (passing `False`).
   - Pruned unreachable `== -2` / `== i` / `== j` / `box_numpy_scalar` branches in `_make_tagged_call_block`, `ptr_ret_lines`, and `fc_ptr_ret_lines`.
   - Cycle 1 paired benchmark (`cycle1_paired_vs_a19.json`): `pdf_cleaner` `+13.7–15.9%` (`3.75->3.30us`, `39.81->34.34us`, `409.35->353.50us`), `quant_backtest` `+10.9%` (`434.97->392.29us`), `ar_spatial` `+7.9–12.5%`, `geo_distance` `+8.0–10.0%`, `pii_scrubber/short` `+5.7%`.
3. **Cycle 2 & Step 3 (`33a784b`) — Expanded AVX2 SIMD, Loop-Local Buffer Vectorization & Provenance ([`hotloop/_opt_analysis.py`](../../hotloop/_opt_analysis.py), [`hotloop/_return_origin.py`](../../hotloop/_return_origin.py), [`hotloop/ast_transpiler.py`](../../hotloop/ast_transpiler.py), [`tests/test_alpha20_numpy.py`](../../tests/test_alpha20_numpy.py), [`tests/test_alpha20_general.py`](../../tests/test_alpha20_general.py), [`tests/test_alpha20_safety.py`](../../tests/test_alpha20_safety.py)):**
   - Added 2-arg float `min`/`max` (`_simd_min_f64`, `_simd_max_f64`) preserving exact IEEE `NaN` / `-0.0` precedence parity.
   - Added 4-wide AVX2 `math.exp` (`_simd_exp` via glibc `libmvec` `_ZGVdN4v_exp` with exact `OverflowError`) and `math.log` (`log_checks` `<= 0.0` `ValueError` + `libmvec` / scalar parity).
   - Added `minval`/`maxval` extrema reductions on contiguous buffers, loop-local `for x in ptr_arr:` AVX2 SIMD (`safe_elem_for_ids` + `loop_floats = scalar_float_vars - loop_mutated`, excluding loop-carried recurrences like Kadane/EMA), reciprocal `inv_div_vars` (`HOTLOOP_ZERO_DIVISION_ERROR`), and fixed-point `_ptr_may_return_np` taint pruning.
   - Extended `_return_origin.py` to allow loop-target provenance for `int`/`float`/`bool` returns from `buf_ids` via `ptr_buffer_only = True`.

---

## Report C — Canonical 20-Case, Paired `v0.3.0a4` & `31r` Close-Margin Benchmarks (`33a784b`)

### C.1 Primary 21-Round Interleaved (`20/20` Canonical Cases vs Paired `v0.3.0a4`, Codon `0.20.8`, Specialist Libraries, CPython; `noop_wall_ms = 0.806ms`)

| Case | Route | Alpha.20 p50 (p95) | vs `v0.3.0a4` (Paired) | Codon `0.20.8` `--pyext` p50 | `@codon.jit` `0.20.8` p50 | Codon Standalone p50 | Specialist / Alt p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|-------|--------------------|------------------------|------------------------------|---------------------------|----------------------|---------------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `native` | **`398.525us`** (`542.890`) | **`1.065x`** | `432.363us` | `375.055us` | `654.447us` | `394.430us` (numba) | `25391.220us` | `1.08x` | `0.94x`* | `0.99x` (`1.000x` 31r) | `63.71x` |
| `ar_spatial/small` | `native` | **`0.535us`** (`0.566`) | **`1.055x`** | `7.856us` | `52.126us` | `0.454us` / `0.459us` | `0.978us` (numba); numpy `37.006us` | `25.895us` | `14.68x` | `97.43x` | `1.83x` (numba) / `69.17x` (np) | `48.40x` |
| `ar_spatial/medium` | `native` | **`1.787us`** (`2.263`) | **`1.031x`** | `66.232us` | `58.944us` | `4.277us` / `4.490us` | `5.181us` (numba); numpy `106.438us` | `276.570us` | `37.06x` | `32.98x` | `2.90x` (numba) / `59.56x` (np) | `154.77x` |
| `ar_spatial/large` | `native` | **`15.000us`** (`16.170`) | **`1.027x`** | `503.225us` | `133.425us` | `44.990us` / `45.450us` | `47.950us` (numba); numpy `752.560us` | `2859.050us` | `33.55x` | `8.90x` | `3.20x` (numba) / `50.17x` (np) | `190.60x` |
| `geo_distance/short` | `native` | **`2.217us`** (`2.303`) | **`2.381x`** | `10.550us` | `45.222us` | `8.039us` / `8.463us` | `6.445us` (numba); numpy `30.839us` | `57.540us` | `4.76x` | `20.40x` | `2.91x` (numba) / `13.91x` (np) | `25.95x` |
| `geo_distance/medium` | `native` | **`18.757us`** (`19.093`) | **`2.694x`** | `101.286us` | `122.490us` | `78.261us` / `82.276us` | `61.654us` (numba); numpy `87.345us` | `622.435us` | `5.40x` | `6.53x` | `3.29x` (numba) / `4.66x` (np) | `33.18x` |
| `geo_distance/large` | `native` | **`181.595us`** (`187.095`) | **`2.750x`** | `1015.740us` | `865.320us` | `762.330us` / `805.810us` | `610.955us` (numba); numpy `591.370us` | `6339.650us` | `5.59x` | `4.77x` | `3.36x` (numba) / `3.26x` (np) | `34.91x` |
| `pdf_cleaner/small` | `native` | **`3.306us`** (`3.634`) | **`1.103x`** | `70.841us` | `95.698us` | `43.751us` | `5.425us` (`cpp_O3`); regex `143.766us` | `215.248us` | `21.43x` | `28.95x` | `1.64x` (`cpp_O3`) / `43.49x` (regex) | `65.11x` |
| `pdf_cleaner/medium` | `native` | **`35.235us`** (`36.183`) | **`1.221x`** | `582.930us` | `631.373us` | `393.847us` | `61.693us` (`cpp_O3`); regex `1408.827us` | `2069.480us` | `16.54x` | `17.92x` | `1.75x` (`cpp_O3`) / `39.98x` (regex) | `58.73x` |
| `pdf_cleaner/large` | `native` | **`351.620us`** (`450.260`) | **`1.247x`** | `4612.700us` | `5844.900us` | `3860.600us` | `629.815us` (`cpp_O3`); regex `13862.020us` | `19655.900us` | `13.12x` | `16.62x` | `1.79x` (`cpp_O3`) / `39.42x` (regex) | `55.90x` |
| `pii_scrubber/empty` | `native` | **`0.055us`** (`0.057`) | **`1.311x`** | `0.084us` | `21.162us` | N/A | `0.045us` (`cpp_O3`); regex `0.148us` | `0.096us` | `1.53x` | `384.8x` | `0.82x` (`0.819x` 31r) / `2.69x` (regex) | `1.75x` |
| `pii_scrubber/short` | `native` | **`0.296us`** (`0.324`) | **`1.202x`** | `8.190us` | `31.707us` | `5.162us` | `0.270us` (`cpp_O3`); regex `6.526us` | `24.728us` | `27.67x` | `107.1x` | `0.91x` (`0.910x` 31r) / `22.05x` (regex) | `83.54x` |
| `pii_scrubber/medium` | `native` | **`25.987us`** (`27.638`) | **`1.069x`** | `1193.926us` | `1512.381us` | `847.391us` | `39.269us` (`cpp_O3`); regex `976.612us` | `4401.166us` | `45.94x` | `58.20x` | `1.51x` (`cpp_O3`) / `37.58x` (regex) | `169.36x` |
| `pii_scrubber/large` | `native` | **`318.065us`** (`356.650`) | **`1.039x`** | `15609.600us` | `17080.751us` | `10537.567us` | `466.205us` (`cpp_O3`); regex `11896.320us` | `53413.560us` | `49.08x` | `53.70x` | `1.47x` (`cpp_O3`) / `37.40x` (regex) | `167.93x` |
| `ocr_matcher/small` | `native` | **`1.169us`** (`1.290`) | **`1.302x`** | `12.973us` | `55.429us` | `12.602us` | `4.708us` (rapidfuzz) | `97.771us` | `11.10x` | `47.42x` | `4.03x` (rapidfuzz) | `83.64x` |
| `ocr_matcher/medium` | `native` | **`11.978us`** (`12.567`) | **`1.229x`** | `143.692us` | `243.028us` | `135.708us` | `40.500us` (rapidfuzz) | `1022.175us` | `12.00x` | `20.29x` | `3.38x` (rapidfuzz) | `85.34x` |
| `ocr_matcher/large` | `native` | **`39.062us`** (`47.962`) | **`1.616x`** | `254.500us` | `417.675us` | `172.163us` | `361.788us` (rapidfuzz) | `1626.000us` | `6.52x` | `10.69x` | `9.26x` (rapidfuzz) | `41.63x` |
| `rag_chunker/small` | `native` | **`0.626us`** (`0.688`) | **`1.067x`** | `4.177us` | `44.970us` | `0.608us` | `0.625us` (`c_ext`) | `3.600us` | `6.67x` | `71.84x` | `1.00x` (`0.985x` 31r) | `5.75x` |
| `rag_chunker/medium` | `native` | **`4.872us`** (`5.563`) | **`1.020x`** | `25.885us` | `157.092us` | `3.221us` | `4.776us` (`c_ext`) | `22.297us` | `5.31x` | `32.24x` | `0.98x` (`1.001x` 31r) | `4.58x` |
| `rag_chunker/large` | `native` | **`41.270us`** (`43.375`) | **`1.033x`** | `434.295us` | `1121.535us` | `19.750us` | `42.180us` (`c_ext`) | `145.205us` | `10.52x` | `27.18x` | `1.02x` (`1.003x` 31r) | `3.52x` |

*Note on `quant_backtest/ticks_100k`: In the standalone 21r table above, `@codon.jit` ran slightly faster (`375.055us` vs `398.525us`) whereas in the dedicated 31-round paired run Mojo reached `383.965us` (`1.000x` vs Numba `384.007us`). In separate `pdf_cleaner` linear Codon `0.20.8` `--pyext` runs, Mojo led `69.178us / 3.306us = 20.93x` (`small`), `710.989us / 35.235us = 20.18x` (`medium`), and `5710.590us / 351.620us = 16.24x` (`large`).*

### C.2 Close-Margin `31r` Interleaved Reruns

| Case | Alpha.20 p50 (p95) | Comparator p50 (p95) | Ratio |
|------|--------------------|----------------------|-------|
| `quant_backtest/ticks_100k` | **`383.965us`** (`406.003`) | `384.008us` (`397.955`) (`numba`) | **`1.000x`** |
| `pii_scrubber/empty` | `0.0544us` (`0.0551`) | `0.0445us` (`0.0460`) (`cpp_O3`) | `0.819x` |
| `pii_scrubber/short` | `0.2484us` (`0.2551`) | `0.2260us` (`0.2628`) (`cpp_O3`) | `0.910x` |
| `rag_chunker/small` | `0.6069us` (`0.6382`) | `0.5976us` (`0.6231`) (`c_ext`) | `0.985x` |
| `rag_chunker/medium` | **`4.5353us`** (`4.6793`) | `4.5380us` (`4.9660`) (`c_ext`) | **`1.001x`** |
| `rag_chunker/large` | **`37.3050us`** (`40.2850`) | `37.4200us` (`39.1000`) (`c_ext`) | **`1.003x`** |

---

## Report D — 14 Real-World Pipelines, 9 Alpha.19 Holdouts & 6 Alpha.20 SIMD Holdouts (`21r` Interleaved, `0` Mismatches)

| Workload | Route | Alpha.20 p50 (p95) | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon |
|----------|-------|--------------------|---------------------|-------------|------------|----------|
| `log_scan_metrics(2432)` | `native` | **`1.856us`** (`1.891`) | `1.986us` | `3.864us` | **`2.08x`** | **`1.07x`** |
| `log_scan_metrics(30)` | `native` | **`0.265us`** (`0.280`) | `0.305us` | `0.790us` | **`2.99x`** | **`1.15x`** |
| `http_log_classifier(67)` | `native` | **`0.159us`** (`0.163`) | `0.181us` | `0.598us` | **`3.77x`** | **`1.14x`** |
| `http_log_classifier(375)` | `native` | **`0.208us`** (`0.220`) | `0.404us` | `1.468us` | **`7.07x`** | **`1.94x`** |
| `unicode_doc_probe(1940cp)` | `native` | **`0.794us`** (`0.827`) | `6.917us` | `2.496us` | **`3.15x`** | **`8.72x`** |
| `score_log_batch(def,n=280)` | `native` | **`56.610us`** (`58.843`) | `196.198us` | `253.520us` | **`4.48x`** | **`3.47x`** |
| `score_log_batch(frc,n=280)` | `native` | **`58.431us`** (`78.780`) | `197.429us` | `243.277us` | **`4.16x`** | **`3.38x`** |
| `csv_clean_sum(rows=300)` | `native` | **`55.693us`** (`75.708`) | `220.100us` | `218.928us` | **`3.93x`** | **`3.95x`** |
| `parse_audit_blob(def,n=240)` | `native` | **`73.426us`** (`119.951`) | `212.908us` | `312.442us` | **`4.26x`** | **`2.90x`** |
| `hex_telemetry_table(150)` | `native` | **`88.975us`** (`106.832`) | `924.768us` | `322.888us` | **`3.63x`** | **`10.39x`** |
| `dp_knapsack_repeat(n=1000)` | `native` | **`3.917us`** (`4.017`) | `13.929us` | `169.547us` | **`43.28x`** | **`3.56x`** |
| `telemetry_window_summary(200)` | `native` | **`51.776us`** (`59.125`) | `106.506us` | `230.108us` | **`4.44x`** | **`2.06x`** |
| `tridiagonal_dp_recurrence(80)` | `native` | **`0.454us`** (`0.480`) | `2.094us` | `13.585us` | **`29.93x`** | **`4.61x`** |
| `signal_ema_origin(np,200)` | `native` | **`0.743us`** (`0.774`) | `5.409us` | `45.194us` | **`60.84x`** | **`7.28x`** |
| `np_l1_manhattan(2000)` (A19) | `native` | **`3.033us`** (`3.096`) | N/A | `642.466us` | **`211.82x`** | N/A |
| `np_hypot_norm_sum(2000)` (A19) | `native` | **`4.908us`** (`5.278`) | N/A | `554.036us` | **`112.88x`** | N/A |
| `np_argmin_abs(2000)` (A19) | `native` | **`0.667us`** (`0.728`) | N/A | `413.540us` | **`620.28x`** | N/A |
| `house_robber_dp(100)` (A19) | `native` | **`1.116us`** (`1.197`) | N/A | `9.078us` | **`8.13x`** | N/A |
| `edit_dist_str_bounded(18)` (A19) | `native` | **`1.776us`** (`1.837`) | N/A | `59.213us` | **`33.33x`** | N/A |
| `bollinger_z_extreme(2000)` (A19) | `native` | **`6.983us`** (`7.075`) | N/A | `1013.728us` | **`145.18x`** | N/A |
| `sensor_ema_crosses(2000)` (A19) | `native` | **`6.441us`** (`6.578`) | N/A | `2993.592us` | **`464.76x`** | N/A |
| `csv_extract_ints_sum(100)` (A19) | `native` | **`3.103us`** (`3.245`) | N/A | `36.150us` | **`11.65x`** | N/A |
| `prefix_peak_diff(2000)` (A19) | `native` | **`2.049us`** (`2.128`) | N/A | `361.494us` | **`176.47x`** | N/A |
| `np_relu_sum(2000)` (A20) | `native` | **`2.721us`** (`2.786`) | N/A | `565.908us` | **`207.99x`** | N/A |
| `np_clipped_l1(2000)` (A20) | `native` | **`2.974us`** (`3.066`) | N/A | `1190.632us` | **`400.31x`** | N/A |
| `np_softmax_denom(2000)` (A20) | `native` | **`8.971us`** (`9.191`) | N/A | `295.660us` | **`32.96x`** | N/A |
| `np_neg_entropy(2000)` (A20) | `native` | **`10.211us`** (`10.584`) | N/A | `670.384us` | **`65.65x`** | N/A |
| `np_max_elem_val(2000)` (A20) | `native` | **`0.660us`** (`0.704`) | N/A | `134.158us` | **`203.30x`** | N/A |
| `np_scaled_z_max(2000)` (A20) | `native` | **`1.649us`** (`1.679`) | N/A | `431.818us` | **`261.88x`** | N/A |

---

## Report E — Acceptance Gates, Security, Memory Leak, ASan/UBSan & Packaging (`33a784b`)

- **Protected Reference Directory (`git diff --exit-code reference/`)**: Clean (exit `0`).
- **Full `pytest` suite (`pytest -q tests`)**: **`502 passed, 87 warnings in 559.28s (0:09:19)`** (`0` failed, `0` skipped).
- **7 Canonical Applications (`7,220` checks)**: **`7,220 / 7,220` verified (`0` mismatches)** (`quant_backtest` `1,117`, `ar_spatial` `1,010`, `geo_distance` `1,014`, `ocr_matcher` `1,020`, `pdf_cleaner` `1,020`, `pii_scrubber` `1,019`, `rag_chunker` `1,020`).
- **`examples/numpy_vector/verify.py --mode both`**: **`34 checks, 0 mismatches`** (`rc=0`).
- **Math Semantics Gate (`tools/check_math_semantics.py`)**: `cases: 15`, `mismatches: 0`, `release_blocked: false`.
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: `denominator: 25`, `build_success: 25`, `default_native: 15`, `forced_native: 20`, `failures: []`; `--no-build` negative control `rc=1`.
- **Cache Invalidation (`audit/test_cache_invalidation.py`)**: `rc=0`.
- **`PYTHONMALLOC=debug -X dev` Plateau Audit (`10,000` iters / `80,000` calls)**: `rss_start_kb=44872`, `rss_mid_2500_kb=45000`, `rss_end_kb=45384` (mid-to-end delta **`+384 KB`** < 512 KB), `tracemalloc_mid_2500_bytes=1143`, `tracemalloc_end_bytes=2513` (delta **`+1370 B`**, peak `12966 B`).
- **Isolated `-fsanitize=address,undefined -O1 -g -fno-omit-frame-pointer` (`_fast_dispatch.c`)**: **`46 passed, 20 warnings in 74.19s`** across 10 dispatch/buffer/NumPy/safety test files; `ASAN_OPTIONS=detect_leaks=1:halt_on_error=1` returned `rc=0` with `SANITY_AVX2 (1, 0, 8)`, `LSAN_NATIVE_OK 62.40620818191051`, and `fast_dispatch_frames_in_lsan=False`.
- **Offline Wheel & Sdist Verification (`alpha20_packaging_audit.json`)**: Wheel `mojo_hotloop-0.3.0a20.dev0-cp312-cp312-linux_x86_64.whl` (`308,867 B`, `22` files) and sdist `mojo_hotloop-0.3.0a20.dev0.tar.gz` (`364,216 B`, `93` files); `sdk_files_in_wheel=[]`, `sdk_files_in_sdist=[]`, `secret_or_private_hits_in_core=[]`; clean venv pure fallback `python_fallback`, native wheel array check `62.40620818191051`, missing `.so` fallback check `native | python_fallback`, CI smoke `rc=0`.

### Compile Footprint Telemetry (`alpha20_scorecard.json`)

| Target | Transpile | `.mojo` LOC | `.so` Bytes | Warm Subprocess Import |
|--------|-----------|-------------|-------------|------------------------|
| `quant_backtest` | `29.30ms` | `400` | `182,976 B` | `861.22ms` |
| `ar_spatial` | `51.97ms` | `832` | `210,080 B` | `851.87ms` |
| `geo_distance` | `45.53ms` | `789` | `203,976 B` | `899.97ms` |
| `ocr_matcher` | `108.78ms` | `1,452` | `201,400 B` | `889.02ms` |
| `pdf_cleaner` | `92.79ms` | `1,421` | `194,608 B` | `850.86ms` |
| `pii_scrubber` | `217.10ms` | `1,815` | `199,192 B` | `837.28ms` |
| `rag_chunker` | `80.84ms` | `1,260` | `217,264 B` | `809.67ms` |
| `numpy_vector` | `14.58ms` | `604` | `191,272 B` | `845.45ms` |

---

## Report F — Checkpoint & Recovery Instructions

- Alpha.20 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.20`
- Local backup ref: `backup/v0.3.0-alpha.20-validated`
- Next engineering branch: `v0.3.0/alpha.21-engineering` (branched from `checkpoint/v0.3.0-alpha.20`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.19`, `backup/v0.3.0-alpha.10-validated`..`alpha.19-validated`
- Release readiness evaluation: [`docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md`](../V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md)

```bash
git worktree add --detach /tmp/wt_a20 checkpoint/v0.3.0-alpha.20
```
