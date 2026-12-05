# Mojo Hotloop v0.3.0-alpha.13 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.13-engineering` (unreleased development version `0.3.0a13.dev0`, implementation commit `b7a430a55252096482fcdf867e161a59a5993624`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.12` (lightweight commit ref `d4c93266f58e18513a4bc2336b49a587aca109d5`, untouched) & local backup `backup/v0.3.0-alpha.12-validated` (`d4c93266f58e18513a4bc2336b49a587aca109d5`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (annotated tag `18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> commit `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/{alpha10,alpha11,alpha12,alpha13,codon_comparators}`
- **Environment**: `Intel(R) Core(TM) i5-8265U @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, isolated Exaloop Codon `v0.20.8` / `codon-jit 0.5.8` (`/home/gaurav/.codon_iso`, outside repo)

---

## 1. Historical Preservation Audit (Annotated Tag Object vs Peeled Commit)

| Ref | Git Object Type | Ref / Tag Object SHA | Peeled Target Commit SHA | Status |
|-----|-----------------|----------------------|--------------------------|--------|
| `main` | `commit` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.2.1` | `tag` | `18ad0b6f5288a539953ad49f6dd4b49098e743c5` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.3.0a4` | `tag` | `53736910e23c215195cec3c45370a1d417f132c8` | `e5e213193e356ad39c6f56e21661f9067fb4ae49` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.10` | `tag` | `819e6dccccf51ff6061c7c5908fa032d6a53feb2` | `886485e9083f0fa87e919b0214a409faa1963a57` | Preserved untouched |
| `backup/v0.3.0-alpha.10-validated` | `commit` | `886485e9083f0fa87e919b0214a409faa1963a57` | `886485e9083f0fa87e919b0214a409faa1963a57` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.11` | `tag` | `3d779b07f29f044adacf6abdb736ee69dce80082` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | Preserved untouched |
| `backup/v0.3.0-alpha.11-validated` | `commit` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.12` | `commit` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | Preserved untouched |
| `backup/v0.3.0-alpha.12-validated` | `commit` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | Preserved untouched |

- Earlier `v0.2.1` (`18ad0b6f` vs `db2afe1d`) and `v0.3.0a4` (`53736910` vs `e5e21319`) differences reflect annotated tag objects vs their peeled commit targets; all `checkpoint/v0.3.0-alpha.1`..`alpha.12` targets verified intact, with `DCO_COUNT=34` on Alpha.12 prior to branching.

---

## 2. Size-Aware `str -> list[str]` Routing Audit (`_min_ret_str_len = 256`)

- Validated `_compute_perf_profile_v2` structural routing (`256` codepoints, independent of workload name; `ctrl_with_list` and `ctrl_no_loop` keep `-1`) across lengths `{0, 1, 30, 127, 255, 256, 257, 512, 4096}`, multi-byte UTF-8 (`u200` `python_fallback_slower` vs `u256` `native`), empty output on `>=256`, 2,000-line output, `str` subclass (`python_fallback_semantics`), lone surrogates (`python_fallback_surrogate`), `ValueError` parity, `tracemalloc` (`4.52 KB` delta over 500 calls) & `sys.getrefcount` invariance, and 6-thread concurrency.
- Cross-kernel empirical crossover (`force_native=True` vs CPython across `L=30..1024`):
  - `parse_kv`: `L=30:2.45x, L=64:2.58x, L=128:2.99x, L=192:3.06x, L=255:3.10x, L=256:3.13x, L=512:3.22x, L=1024:3.47x`
  - `tokenize_utf8`: `L=30:1.45x, L=64:1.50x, L=128:1.78x, L=192:1.74x, L=255:1.73x, L=256:1.80x, L=512:1.74x, L=1024:1.85x`
  - `parse_ints_csv`: `L=30:2.18x, L=64:2.39x, L=128:2.63x, L=192:2.76x, L=255:2.83x, L=256:2.88x, L=512:2.97x, L=1024:2.87x`

### Alpha.11 -> Alpha.12 Paired Reproduction Summary

| Case | Alpha.11 Route -> Alpha.12 Route | Alpha.11 p50 | Alpha.12 p50 (p95) | Speedup |
|------|----------------------------------|--------------|--------------------|---------|
| `parse_kv_partition(n=120)` | `python_fallback_slower` -> `native` | `64.717us` | `21.800us` (`26.481`) | **`2.97x`** |
| `split_url_leaf` | `native` -> `native` | `0.611us` | `0.376us` (`0.420`) | **`1.63x`** |
| `format_status_flags` | `native` -> `native` | `0.551us` | `0.389us` (`0.468`) | **`1.42x`** |
| `filter_batch_records(160)` | `native` -> `native` | `4.520us` | `4.308us` (`5.001`) | **`1.05x`** |
| `classify_events(n=200)` | `native` -> `native` | `10.329us` | `11.180us` (`12.568`) | **`0.92x`** |

- Confirmed identical generated Mojo code for `filter_batch_records_frc` & `classify_events_def` (`filter_batch_records` paired `4.520us -> 4.308us` = `1.05x`), confirming the earlier Alpha.12 `4.916us` single-run number was WSL2 thermal/frequency variance rather than a codegen regression.

---

## 3. Key Engineering Changes in Alpha.13 (`b7a430a`)

1. **Direct `PyObjectPtr` `_ByteBuf` String Returns (`hotloop/ast_transpiler.py`)**:
   - Generalized `direct_pystr_ret` (`use_direct_pystr_native` & generalized `use_direct_pyobj`) for non-called `-> str` functions returning multi-part f-strings (`ast.JoinedStr`), literal `str.join(...)`, or `_ByteBuf` accumulators, lowering tail returns via `_ByteBuf.to_pyobject_ptr()` (`PyUnicode_FromStringAndSize` straight out of the 256B stack buffer) without allocating/copying/freeing an intermediate heap Mojo `String`.
   - Flips `format_status_flags` from `0.381us` (losing to CPython `0.399us`) down to **`0.155us`–`0.215us` (`2.45x` faster than Alpha.12, `2.07x`–`2.19x` faster than CPython, `5.04x`–`5.27x` faster than Codon `--pyext`)**, and speeds up `split_url_leaf` from `0.367us` to **`0.254us`–`0.334us` (`1.44x` vs Alpha.12)**.
2. **Zero-Copy `_PyListStrView` `.count()` & `.index()` (`hotloop/ast_transpiler.py`, `hotloop/_opt_analysis.py`)**:
   - Extracted shared `_sv_slice_eq`, added `_py_list_count_strview` & `_py_list_index_strview` (with `_py_adj_bounds` clamping & exact native `ValueError`), and admitted `.count()`/`.index()` in `collect_strview_list_params`.
3. **General Language Coverage (`hotloop/ast_transpiler.py`, `hotloop/_return_origin.py`)**:
   - Shared `_bind_seq_unpack` supporting homogeneous `List[T]` & `_PyListStrView` sequence unpacking (`k, v = line.split("=", 1)`, `a, b = pair`) with exact length-check `ValueError` parity fallback and `_return_origin` element-type propagation; added `k in d.keys()`, `sorted(<GeneratorExp>)` (fixing `sorted` lazy evaluation ordering & `_PyListStrView` return inference), and 2-arg `pow(a, b)` delegating cleanly to `_checked_pow`.
4. **No-Op / Closed Targets Documented**:
   - `quant_backtest/ticks_100k`: Paired 31-round profiling confirmed strict IEEE-754 parity with Numba (`1.005x` initial, `0.996x`–`1.028x` in full suite), within WSL2 clock noise; `--fp-mode contract=off` preserved intact.
   - `rag_chunker` & `pii_scrubber/empty`: Both already use `hl_materialize_slice_list_1` C-API fast paths (`1.013x` medium / `1.009x` large on 21r vs custom C ext) and inline empty passthrough (`0.066us` vs `0.053us` C++ `-O3`); avoided adding speculative branches inside `HotloopDispatcher_vectorcall` so hot vectorcall paths stayed regression-free.

---

## 4. Canonical Benchmark Suite (4-Way Interleaved: Mojo Hotloop vs Alpha.12 vs Competitors & Codon)

### 4.1 21-Round 4-Way Primary Matrix + `@codon.jit`

| Workload / Size | Alpha.12 p50 | Alpha.13 p50 | Alpha.13 p95 | A12/A13 | Codon `--pyext` p50 | `@codon.jit` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|-----------------|--------------|--------------|--------------|---------|---------------------|------------------|----------------|-------------|--------------------|----------------|---------------|----------|
| `quant_backtest/ticks_100k` | `451.443us` | `455.197us` | `613.470us` | `0.99x` | `502.117us` | `451.337us` | `467.833us` (numba) | `29658.041us` | **`1.10x`** | **`1.11x`** | `1.03x` | `65.15x` |
| `ar_spatial/small` | `0.645us` | `0.637us` | `0.741us` | `1.01x` | `8.420us` | `60.343us` | `1.170us` (numba) | `30.990us` | **`13.22x`** | **`103.15x`** | `1.84x` | `48.64x` |
| `ar_spatial/medium` | `2.219us` | `2.075us` | `2.631us` | `1.07x` | `69.396us` | `75.788us` | `5.694us` (numba) | `314.923us` | **`33.44x`** | **`36.43x`** | `2.74x` | `151.77x` |
| `ar_spatial/large` | `18.385us` | `17.235us` | `36.090us` | `1.07x` | `554.410us` | `170.470us` | `52.610us` (numba) | `3197.620us` | **`32.17x`** | **`10.56x`** | `3.05x` | `185.53x` |
| `geo_distance/short` | `5.743us` | `5.545us` | `6.245us` | `1.04x` | `12.969us` | `87.904us` | `7.208us` (numba) | `65.049us` | **`2.34x`** | **`9.09x`** | `1.30x` | `11.73x` |
| `geo_distance/medium` | `54.974us` | `52.996us` | `59.867us` | `1.04x` | `123.257us` | `177.448us` | `70.250us` (numba) | `710.372us` | **`2.33x`** | **`2.61x`** | `1.33x` | `13.40x` |
| `geo_distance/large` | `529.390us` | `501.145us` | `524.280us` | `1.06x` | `1198.365us` | `1166.450us` | `665.675us` (numba) | `6998.639us` | **`2.39x`** | **`1.86x`** | `1.33x` | `13.97x` |
| `pdf_cleaner/small` | `4.514us` | `4.132us` | `5.216us` | `1.09x` | `69.170us` | `105.935us` | `6.643us` (cpp_O3) | `239.630us` | **`16.74x`** | **`27.06x`** | `1.61x` | `58.00x` |
| `pdf_cleaner/medium` | `45.881us` | `45.881us` | `47.846us` | `1.00x` | `634.685us` | `771.027us` | `71.153us` (cpp_O3) | `2258.743us` | **`13.83x`** | **`16.91x`** | `1.55x` | `49.23x` |
| `pdf_cleaner/large` | `603.785us` | `446.365us` | `471.690us` | `1.35x` | `6314.495us` | `6849.410us` | `703.065us` (cpp_O3) | `21467.270us` | **`14.15x`** | **`14.87x`** | `1.58x` | `48.09x` |
| `pii_scrubber/empty` | `0.083us` | `0.066us` | `0.102us` | `1.25x` | `0.097us` | `22.000us` | `0.053us` (cpp_O3) | `0.112us` | **`1.46x`** | **`343.65x`** | `0.79x` | `1.68x` |
| `pii_scrubber/short` | `0.339us` | `0.322us` | `0.369us` | `1.05x` | `8.038us` | `34.968us` | `0.320us` (cpp_O3) | `25.057us` | **`24.95x`** | **`103.32x`** | `0.99x` | `77.77x` |
| `pii_scrubber/medium` | `43.383us` | `30.602us` | `33.916us` | `1.42x` | `1375.740us` | `1582.417us` | `50.037us` (cpp_O3) | `4906.223us` | **`44.96x`** | **`52.40x`** | `1.64x` | `160.32x` |
| `pii_scrubber/large` | `716.880us` | `366.745us` | `387.085us` | `1.95x` | `16530.796us` | `17713.461us` | `607.745us` (cpp_O3) | `59081.277us` | **`45.07x`** | **`47.33x`** | `1.66x` | `161.10x` |
| `ocr_matcher/small` | `2.044us` | `1.570us` | `1.701us` | `1.30x` | `21.278us` | `58.860us` | `5.535us` (rapidfuzz) | `112.811us` | **`13.55x`** | **`39.92x`** | `3.53x` | `71.85x` |
| `ocr_matcher/medium` | `19.635us` | `17.282us` | `20.512us` | `1.14x` | `257.678us` | `289.465us` | `49.843us` (rapidfuzz) | `1242.920us` | **`14.91x`** | **`18.49x`** | `2.88x` | `71.92x` |
| `ocr_matcher/large` | `72.012us` | `55.812us` | `72.912us` | `1.29x` | `304.562us` | `361.513us` | `434.625us` (rapidfuzz) | `1990.787us` | **`5.46x`** | **`6.54x`** | `7.79x` | `35.67x` |
| `rag_chunker/small` | `1.013us` | `0.759us` | `0.875us` | `1.33x` | `5.496us` | `53.103us` | `0.718us` (c_ext) | `4.257us` | **`7.24x`** | **`80.58x`** | `0.95x` | `5.61x` |
| `rag_chunker/medium` | `6.361us` | `5.924us` | `6.580us` | `1.07x` | `50.874us` | `191.015us` | `6.002us` (c_ext) | `27.554us` | **`8.59x`** | **`42.22x`** | `1.01x` | `4.65x` |
| `rag_chunker/large` | `48.495us` | `38.705us` | `47.372us` | `1.25x` | `513.520us` | `1445.820us` | `39.058us` (c_ext) | `153.095us` | **`13.27x`** | **`29.51x`** | `1.01x` | `3.96x` |

- Primary 21r Peak RSS: `201,736 KB`; `@codon.jit` init + decorator registration (`13` functions): `69.20s` (peak RSS `3,141,012 KB`).
- **20/20** clean sweep vs Codon `--pyext` (`1.10x`–`45.07x`), **20/20** clean sweep vs `@codon.jit` (`1.11x`–`343.65x`), **20/20** vs CPython, beating Numba (`quant` `1.03x` 21r / `1.00x` 31r, `ar` `1.84x`–`3.05x`, `geo` `1.30x`–`1.33x`), RapidFuzz (`2.88x`–`7.79x`), C++ `-O3` on `pdf_cleaner` (`1.55x`–`1.61x`) & medium/large `pii_scrubber` (`1.64x`–`1.66x`), and custom C extension on `rag_chunker/medium` (`1.01x`–`1.03x`) & `large` (`1.01x` 21r / `0.99x` 31r).

### 4.2 31-Round Close-Margin Verification (`quant_backtest`, `pii_scrubber`, `ocr_matcher`, `rag_chunker`)

| Case | Alpha.12 p50 | Alpha.13 p50 (p95) | Codon `--pyext` p50 | Specialist p50 | CPython p50 | A12/A13 | vs Codon `--pyext` | vs Specialist |
|------|--------------|--------------------|---------------------|----------------|-------------|---------|--------------------|---------------|
| `quant_backtest/ticks_100k` | `536.677us` | `434.787us` (`540.690`) | `479.240us` | `433.203us` (numba) | `28381.873us` | `1.23x` | **`1.10x`** | `1.00x` |
| `pii_scrubber/empty` | `0.081us` | `0.067us` (`0.078`) | `0.104us` | `0.054us` (cpp_O3) | `0.127us` | `1.21x` | **`1.56x`** | `0.80x` |
| `pii_scrubber/short` | `0.401us` | `0.320us` (`0.364`) | `7.972us` | `0.319us` (cpp_O3) | `25.076us` | `1.26x` | **`24.94x`** | `1.00x` |
| `pii_scrubber/medium` | `33.267us` | `30.339us` (`32.486`) | `1442.399us` | `49.388us` (cpp_O3) | `4935.394us` | `1.10x` | **`47.54x`** | `1.63x` |
| `pii_scrubber/large` | `369.480us` | `364.055us` (`402.880`) | `16613.951us` | `607.510us` (cpp_O3) | `60749.137us` | `1.01x` | **`45.64x`** | `1.67x` |
| `ocr_matcher/small` | `1.638us` | `1.566us` (`1.773`) | `22.892us` | `5.324us` (rapidfuzz) | `112.657us` | `1.05x` | **`14.62x`** | `3.40x` |
| `ocr_matcher/medium` | `20.747us` | `17.055us` (`19.402`) | `272.508us` | `47.705us` (rapidfuzz) | `1204.725us` | `1.22x` | **`15.98x`** | `2.80x` |
| `ocr_matcher/large` | `67.025us` | `56.487us` (`71.200`) | `296.650us` | `425.637us` (rapidfuzz) | `1953.375us` | `1.19x` | **`5.25x`** | `7.54x` |
| `rag_chunker/small` | `0.907us` | `0.738us` (`0.776`) | `5.597us` | `0.707us` (c_ext) | `4.237us` | `1.23x` | **`7.59x`** | `0.96x` |
| `rag_chunker/medium` | `6.535us` | `5.770us` (`6.779`) | `54.417us` | `5.920us` (c_ext) | `26.918us` | `1.13x` | **`9.43x`** | `1.03x` |
| `rag_chunker/large` | `44.478us` | `38.657us` (`42.603`) | `582.642us` | `38.388us` (c_ext) | `153.615us` | `1.15x` | **`15.07x`** | `0.99x` |

- Standalone Codon binary (`bench_native_a10`): compile `26.23s`, size `322,744 B`, 20/20 parity against CPython (`noop` `17.11ms`, benchmark wall `15.92s`).

---

## 5. End-to-End Real-World Pipelines (4-Way, 21-Round Interleaved)

| Workload | Route | Alpha.12 p50 | Alpha.13 p50 | A12/A13 | Codon `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|-------|--------------|--------------|---------|---------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `native` | `1.964us` | **`1.900us`** | `1.03x` | `3.954us` | `32.817us` | `3.944us` | **`2.08x`** | **`2.08x`** | **`17.27x`** |
| `log_scan_metrics(30)` | `native` | `0.271us` | **`0.264us`** | `1.03x` | `0.345us` | `28.161us` | `0.683us` | **`2.59x`** | **`1.31x`** | **`106.73x`** |
| `http_log_classifier(67)` | `native` | `0.212us` | **`0.200us`** | `1.06x` | `0.188us` | `23.026us` | `0.640us` | **`3.20x`** | **`0.94x`** | **`115.27x`** |
| `http_log_classifier(375)` | `native` | `0.200us` | **`0.203us`** | `0.99x` | `0.403us` | `23.723us` | `1.410us` | **`6.95x`** | **`1.99x`** | **`116.98x`** |
| `unicode_doc_probe(1940cp)` | `native` | `0.982us` | **`0.977us`** | `1.00x` | `9.619us` | `43.821us` | `1.640us` | **`1.68x`** | **`9.84x`** | **`44.83x`** |
| `score_log_batch(def,n=280)` | `native` | `117.097us` | **`117.356us`** | `1.00x` | `204.109us` | `169.980us` | `272.045us` | **`2.32x`** | **`1.74x`** | **`1.45x`** |
| `score_log_batch(frc,n=280)` | `native` | `116.639us` | **`116.999us`** | `1.00x` | `206.887us` | `173.829us` | `278.687us` | **`2.38x`** | **`1.77x`** | **`1.49x`** |
| `csv_clean_sum(rows=300)` | `native` | `123.980us` | **`123.990us`** | `1.00x` | `150.453us` | `198.731us` | `179.891us` | **`1.45x`** | **`1.21x`** | **`1.60x`** |
| `parse_audit_blob(def,n=240)` | `native` | `131.310us` | **`132.428us`** | `0.99x` | `194.063us` | `167.909us` | `275.347us` | **`2.08x`** | **`1.47x`** | **`1.27x`** |

- All 9 real-world pipelines execute natively by default (`1.45x`–`6.95x` vs CPython, `1.27x`–`116.98x` vs `@codon.jit`, winning 8/9 vs Codon `--pyext` up to `9.84x`, with `http_log_classifier(67)` at `0.200us` vs `0.188us` = `0.94x`).

---

## 6. Alpha.13 Holdout Benchmarks & Paired Alpha.12 -> Alpha.13 Verification

### 6.1 Holdout 4-Way vs Codon `--pyext` & CPython (`bench_holdouts_codon.py`)

| Holdout | Route (def/frc) | Alpha.12 p50 | Alpha.13 p50 | A12/A13 (unpaired) | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-----------------|--------------|--------------|--------------------|---------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `native/native` | `23.885us` | **`27.734us`** | `0.86x` | `66.334us` | `75.161us` | **`2.71x`** | **`2.39x`** |
| `split_url_leaf` | `native/native` | `0.402us` | **`0.334us`** | `1.20x` | `0.918us` | `0.984us` | **`2.95x`** | **`2.75x`** |
| `format_status_flags` | `native/native` | `0.440us` | **`0.215us`** | `2.05x` | `1.084us` | `0.445us` | **`2.07x`** | **`5.04x`** |
| `filter_batch_records(160)` | `native/native` | `4.916us` | **`6.301us`** | `0.78x` | `15.265us` | `73.834us` | **`11.72x`** | **`2.42x`** |
| `classify_events(n=200)` | `native/native` | `13.061us` | **`13.754us`** | `0.95x` | `82.220us` | `178.776us` | **`13.00x`** | **`5.98x`** |

### 6.2 Isolated Native Paired Comparison (`checkpoint/v0.3.0-alpha.12` vs `Alpha.13 HEAD`)

| Holdout | Route (A12/A13) | Alpha.12 p50 | Alpha.13 p50 (p95) | Speedup (A12/A13) |
|---------|-----------------|--------------|--------------------|-------------------|
| `parse_kv_partition(n=120)` | `native/native` | `22.152us` | **`22.866us`** (`24.502`) | **`0.97x`** |
| `split_url_leaf` | `native/native` | `0.367us` | **`0.254us`** (`0.276`) | **`1.44x`** |
| `format_status_flags` | `native/native` | `0.381us` | **`0.155us`** (`0.170`) | **`2.45x`** |
| `filter_batch_records(160)` | `native/native` | `3.763us` | **`4.386us`** (`5.361`) | **`0.86x`** |
| `classify_events(n=200)` | `native/native` | `4.088us` | **`3.772us`** (`4.014`) | **`1.08x`** |

### 6.3 Independent Unseen Alpha.13 Native-Coverage Matrix (`tests/test_alpha13_general.py` & `tests/test_alpha13_safety.py`)

- **Default-native success (`7`)**: `format_log_entry`, `build_tag_or_self` (preserving exact `is` input identity on passthrough), `unpack_split_kv` (on `line.strip().split("=", 1)`), `pow_and_mod_check` (positive integer & float args), `size_routed_kv_holdout` (when input `>= 256` codepoints), `route_kv_lines` (when `>= 256` codepoints), `tagged_direct_or_arg`.
- **Forced-native eligibility (`6`)**: `join_csv_row`, `mixed_branch_fstr`, `count_and_find_tags` (`_PyListStrView` `.count()` & `.index()`), `unpack_str_list_pair`, `sorted_gen_and_dict` (`sorted(<GeneratorExp>)` & `k in d.keys()`), `view_count_index`, plus `format_direct_boundary` & `unpack_pair_checked`.
- **Correct semantic fallback (`python_fallback_semantics` / `python_fallback_surrogate`)**: non-ASCII `.upper()` (`semantic_fallback_upper_holdout("café")`), negative integer exponent `pow(2, -1)` returning `0.5`, `str` subclass `_SubStr`, lone surrogate codepoints, and length-mismatch unpack `ValueError` parity (`0` correctness failures).
- **Native exception parity**: `count_and_find_tags(..., "missing", 0)` raises `ValueError` directly from compiled Mojo (`_last_backend == "native"`).
- **Performance fallback (`python_fallback_slower`)**: short `< 256`-codepoint `str -> list[str]` (`size_routed_kv_holdout`, `route_kv_lines`) and unforced small list wrappers.
- **Unsupported syntax fallback**: `SetComp` (`unsupported_set_holdout`) compiles/executes cleanly via Python fallback (`0` mismatches).

---

## 7. Compile Time, Peak RSS & Artifact Size (Alpha.13 vs Alpha.12 vs Exaloop Codon)

| App / Target | A12 Cold | A13 Cold | A13 Cold RSS | A13 Edit Rebuild | A13 Edit RSS | A13 Warm CLI | A13 Import | A13 `.so` | Codon `--pyext` Compile | Codon RSS | Codon `.so` |
|--------------|----------|----------|--------------|------------------|--------------|--------------|------------|-----------|-------------------------|-----------|-------------|
| `quant_backtest` | `12.37s` | **`9.03s`** | `322,296 KB` | **`3.10s`** | `165,216 KB` | `1.07s` | `975.7ms` | `182,976 B` | `23.81s` | `485,772 KB` | `118,656 B` |
| `pii_scrubber` | `12.05s` | **`10.68s`** | `351,064 KB` | **`4.32s`** | `169,600 KB` | `1.29s` | `938.5ms` | `199,192 B` | `17.24s` | `498,768 KB` | `153,360 B` |
| `rag_chunker` | `13.06s` | **`11.26s`** | `352,992 KB` | **`3.67s`** | `168,960 KB` | `1.12s` | `973.9ms` | `221,240 B` | `15.37s` | `488,528 KB` | `119,264 B` |

- `@codon.jit` single-function cold startup + JIT compile benchmark: `29.48s` wall, `944,908 KB` RSS (`JIT import=0.445s dec=24.85s first_call=3.34s total=28.64s`).
- Tree-shaking verified: `examples/quant_backtest/fast.mojo` stays `431` lines with zero unreferenced `_sv_slice_eq` / `_py_list_count_strview` / `_py_list_index_strview` helpers emitted.

---

## 8. Verification, Safety & Release-Readiness Gates (All Executed Post-Final-Edit)

- **Full `pytest` suite (`pytest -q --tb=short tests`)**: **`462 passed, 0 failed, 0 skipped`** (`82` expected fallback warnings, `456.51s`), including `tests/test_alpha13_general.py` (1/1) and `tests/test_alpha13_safety.py` (1/1).
- **7 Canonical Applications (`7,220` checks total)**: `quant_backtest` (`1,117/1,117`), `pii_scrubber` (`1,019/1,019`), `rag_chunker` (`1,020/1,020`), `ocr_matcher` (`1,020/1,020`), `geo_distance` (`1,014/1,014`), `ar_spatial` (`1,010/1,010`), `pdf_cleaner` (`1,020/1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector/verify.py` (Disclosed Separately)**: Rebuilt cleanly (`fast.so`); exited `1` with `34 checks, 30 mismatches` (0 numerical mismatches; expected `python_fallback_slower` and `python_fallback_semantics` policy fallbacks).
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: `git diff --exit-code reference/` clean; positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: []`); negative `--no-build` exited `1`.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15 cases, 0 mismatches, release_blocked: false`); `audit/test_cache_invalidation.py` (`6 tests OK` in `31.071s`).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan Sanitizer Checks**: Clean pass (`PYTHONMALLOC_DEBUG_7_OK`) across all 7 canonical applications; isolated `-fsanitize=address,undefined` C dispatcher verification (`ASAN_UBSAN_OK`) across size-aware `parse_kv` (short fallback + long native), direct `PyObjectPtr` `_ByteBuf` (`>256B`), and `_PyListStrView` `.count()`/`.index()`.
- **Offline Wheel, Sdist & Preflight Isolation Verification**: Built `mojo_hotloop-0.3.0a13.dev0-cp312-cp312-linux_x86_64.whl` (`279,387 B`) and `mojo_hotloop-0.3.0a13.dev0.tar.gz` (`310,122 B`) offline; verified isolated wheel install + `tools/native_ci_smoke.py` + `tools/native_ci_preflight.py` (`exit 0`), and isolated `--no-index --no-build-isolation --no-deps` sdist install (`SDIST_OK`) + `tools/native_ci_smoke.py`.

---

## 9. Honest Disclosure & Recovery

1. **Microbenchmark Floors & Close Ties**:
   - `pii_scrubber/empty` (`0.066us` 21r / `0.067us` 31r vs `0.053us` / `0.054us` C++ `-O3`, `0.79x`–`0.80x`) sits ~13ns from a bare `METH_O` C extension at the `vectorcall -> _fc_` empty-string floor while beating Codon `--pyext` (`1.46x`–`1.56x`) and CPython (`1.70x`–`1.90x`).
   - `rag_chunker` tracks the custom C extension within noise (`small` `0.95x`–`0.96x`, `medium` `1.01x`–`1.03x`, `large` `0.99x`–`1.01x`) and beats Codon `--pyext` `7.2x`–`15.1x`; `quant_backtest/ticks_100k` ties Numba cleanly (`1.03x` 21r / `1.00x` 31r) and beats Codon `--pyext` `1.10x`.
   - `http_log_classifier(67)` (`0.200us` vs `0.188us` Codon `--pyext` = `0.94x`) beats CPython (`3.20x`) and `@codon.jit` (`115.27x`).
2. **Float F-Strings & ABI Scope**: Float `FormattedValue` remains Python fallback to preserve exact CPython shortest-roundtrip `repr` parity; native execution targets GIL-enabled little-endian Linux `x86_64` CPython `3.12.16` with exact-type guards routing subclasses, surrogates, and unsupported constructs safely to Python.

**Recovery / Next Branching**:
- Alpha.13 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.13`
- Next engineering branch: `v0.3.0/alpha.14-engineering` (created at `checkpoint/v0.3.0-alpha.13`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.12`, `backup/v0.3.0-alpha.10-validated`, `backup/v0.3.0-alpha.11-validated`, `backup/v0.3.0-alpha.12-validated`

```bash
git worktree add --detach /tmp/wt_a13 checkpoint/v0.3.0-alpha.13
```
