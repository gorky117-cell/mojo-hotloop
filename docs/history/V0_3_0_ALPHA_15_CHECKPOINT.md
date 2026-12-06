# Mojo Hotloop v0.3.0-alpha.15 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.15-engineering` (unreleased development version `0.3.0a15.dev0`, implementation/test/examples commit `35f070df66bc05d9419aaa3fb728ff0ca6d4d85c`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.14` (annotated tag `68aff38a759194449fd2422e4adf5da214042522` -> commit `780a402f4ac7ea510be3383159af11e1a86dad97`, untouched) & local backup `backup/v0.3.0-alpha.14-validated` (`780a402f4ac7ea510be3383159af11e1a86dad97`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (annotated tag `18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> commit `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/{alpha10,alpha11,alpha12,alpha13,alpha14,alpha15,codon_comparators}`
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, **Audited Exaloop Codon `0.20.8`** (`/home/gaurav/.codon_iso`, `codon-jit 0.5.8`, outside repo)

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
| `checkpoint/v0.3.0-alpha.13` | `tag` | `0538d35b2e93fd4e0d889b8f7bae72788ebc87ae` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | Preserved untouched |
| `backup/v0.3.0-alpha.13-validated` | `commit` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.14` | `tag` | `68aff38a759194449fd2422e4adf5da214042522` | `780a402f4ac7ea510be3383159af11e1a86dad97` | Preserved untouched |
| `backup/v0.3.0-alpha.14-validated` | `commit` | `780a402f4ac7ea510be3383159af11e1a86dad97` | `780a402f4ac7ea510be3383159af11e1a86dad97` | Created at Alpha.14 checkpoint |

- Verified `checkpoint/v0.3.0-alpha.1` through `checkpoint/v0.3.0-alpha.14`, `v0.3.0a4`, `main`, `v0.2.1`, and `backup/v0.3.0-alpha.10`..`alpha.14-validated` intact with full DCO sign-off history on `v0.3.0a4..HEAD`.

---

## 2. Benchmark Integrity Audit (Phase 3) — Root Cause & Corrections

- **Codon `--pyext` `pii/large` (`8.46s`) & `pdf/large` (`6.41s`) disparity resolved**: Alpha.13 measured **Codon `0.20.8`** (`/home/gaurav/.codon_iso`, `codon-jit 0.5.8`), which lowers string `result += ch` accumulation via `_StrAppendBuffer` exponential `realloc` ($O(N)$: `19,948.76us` on `pii/large`, `6,831.78us` on `pdf/large`). Alpha.14 accidentally invoked **Codon `0.20.6`**, which lacked `_StrAppendBuffer` and hit $O(N^2)$ reallocation (`14.95s` / `9.79s`). Alpha.15 standardized exclusively on audited **Codon `0.20.8`**, where Mojo Hotloop still beats Codon `--pyext` cleanly without $O(N^2)$ skew (**`52.3x`** on `pii/large`, **`14.6x`** on `pdf/large`).
- **`@codon.jit` `19/19` vs `20` canonical + dispatch floor**: `benchmarks/run_codon_jit_suite.py` iterates `get_pii_payloads()` which omits `pii_scrubber/empty` (added explicitly in Alpha.15 for audited **`20/20`** coverage). Calling `@codon.jit def noop_len(s: str) -> int` on `""` measured **`34.955us`** CPython-to-JIT boxing floor (vs Mojo `_fast_dispatch` `~66ns`), explaining `>100x` ratios on small strings.
- **Multi-process `pii/large` variance**: Sustained WSL2 runs on `i5-8265U` recorded `564.58us`–`2,799.51us` across isolated processes (`1153.5us, 1145.0us, 1067.6us, 2799.5us, 1543.2us`), explaining the Alpha.14 `21r` outlier (`2,603us`).
- **Quant controlled compile baseline**: Isolated temp directory measured `cold=7.04s`, `edit=5.32s` (Alpha.14's `2.89s` reflected warmed package cache state).

---

## 3. Compiler Optimizations & General Python AST Expansion

1. **Hot-Path Dispatch Optimization (`hotloop/_fast_dispatch.c`, commit `13c93fe`)**:
   - Fused `d->returns_list_str` string-length scan (`max_u`) into the single `for (i=0; i<nargs; i++)` validation loop in `HotloopDispatcher_vectorcall`, removing a redundant second argument traversal.
   - Audited `quant_backtest/fast.so` x86-64 disassembly vs Numba under `--fp-mode contract=off` (`0.993x`–`1.009x` bit-exact tie, kept clean). Tested & **reverted** a custom `hl_fast_unicode_substr_compact_kind` C helper that regressed `rag_chunker/small` & `medium` vs CPython PGO `PyUnicode_Substring`.
2. **Unified Format Spec Engine, `hex`/`bin`/`oct`, `round`, `divmod`, & List Repeat (`hotloop/ast_transpiler.py`, `hotloop/_return_origin.py`, commits `08e5803`, `3daa04c`)**:
   - Added unified `_ByteBuf` & C-API formatting (`write_int_fmt`, `write_float_fmt`, `write_str_fmt`) supporting integer `[[fill]align][sign][#][0][width][d|x|X|o|b]`, float `[[fill]align][sign][0][width][.prec][f|F|e|E|g|G]` (via `PyOS_double_to_string`, `-0.0`/`nan`/`inf`, `Py_DTSF_ADD_DOT_0` on `.N`, explicit align + `0`-fill CPython rule), UTF-8 string `[[fill]align][width][s]`, `bool` int inheritance, plus `hex()`, `bin()`, `oct()`.
   - Added 1-arg `round(x)` (`llvm.roundeven.f64`, `NaN -> ValueError`, inf/overflow fallback, `round(int)` identity passthrough) and `divmod(int, int)` (`_checked_divmod`, tuple unpack, overflow/`ZeroDivisionError` parity; 2-arg `round` & float `divmod` safely fall back).
   - Added homogeneous `[val] * n` and `n * [val]` list repetition via `_py_list_repeat[T]` with `n <= 0` empty-list parity and strict container-alias identity provenance guards.

---

## 4. Canonical Benchmark Suite (Mojo Hotloop vs Audited Codon `0.20.8`, Specialist & CPython)

### 4.1 21-Round 4-Way Primary Matrix + `20/20` `@codon.jit` (Codon `0.20.8`)

| Workload / Size | Alpha.15 p50 | Alpha.15 p95 | Alpha.14 p50* | Codon `0.20.8` `--pyext` p50 | `@codon.jit` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|-----------------|--------------|--------------|---------------|------------------------------|------------------|----------------|-------------|--------------------|----------------|---------------|----------|
| `quant_backtest/ticks_100k` | **`394.787us`** | `402.493us` | `414.317us` | `432.440us` | `513.105us` | `392.190us` (numba) | `26966.401us` | **`1.10x`** | **`1.30x`** | `0.99x` | `68.31x` |
| `ar_spatial/small` | **`0.573us`** | `0.682us` | `0.589us` | `8.136us` | `68.806us` | `1.044us` (numba) | `144.815us` | **`14.20x`** | **`120.05x`** | `1.82x` | `252.67x` |
| `ar_spatial/medium` | **`1.637us`** | `1.724us` | `1.683us` | `69.118us` | `76.949us` | `5.487us` (numba) | `1435.115us` | **`42.23x`** | **`47.02x`** | `3.35x` | `876.94x` |
| `ar_spatial/large` | **`13.135us`** | `15.835us` | `13.065us` | `471.515us` | `988.010us` | `48.260us` (numba) | `14364.005us` | **`35.90x`** | **`75.22x`** | `3.67x` | `1093.57x` |
| `geo_distance/short` | **`5.175us`** | `5.404us` | `5.242us` | `10.653us` | `55.059us` | `6.587us` (numba) | `136.819us` | **`2.06x`** | **`10.64x`** | `1.27x` | `26.44x` |
| `geo_distance/medium` | **`48.312us`** | `49.656us` | `51.240us` | `103.103us` | `141.966us` | `63.026us` (numba) | `1389.419us` | **`2.13x`** | **`2.94x`** | `1.30x` | `28.76x` |
| `geo_distance/large` | **`484.695us`** | `542.830us` | `491.675us` | `1032.180us` | `979.520us` | `626.070us` (numba) | `14358.046us` | **`2.13x`** | **`2.02x`** | `1.29x` | `29.62x` |
| `pdf_cleaner/small` | **`4.392us`** | `4.673us` | `4.058us` | `70.061us` | `111.199us` | `5.926us` (cpp_O3) | `219.431us` | **`15.95x`** | **`25.32x`** | `1.35x` | `49.96x` |
| `pdf_cleaner/medium` | **`40.263us`** | `40.604us` | `46.087us` | `611.869us` | `788.931us` | `69.765us` (cpp_O3) | `2117.188us` | **`15.20x`** | **`19.59x`** | `1.73x` | `52.58x` |
| `pdf_cleaner/large` | **`412.955us`** | `428.135us` | `466.535us` | `6036.885us` | `7791.100us` | `646.175us` (cpp_O3) | `20290.955us` | **`14.62x`** | **`18.87x`** | `1.56x` | `49.14x` |
| `pii_scrubber/empty` | **`0.065us`** | `0.067us` | `0.066us` | `0.089us` | `34.250us` | `0.048us` (cpp_O3) | `0.101us` | **`1.37x`** | **`524.77x`** | `0.73x` | `1.55x` |
| `pii_scrubber/short` | **`0.287us`** | `0.298us` | `0.327us` | `7.041us` | `37.937us` | `0.294us` (cpp_O3) | `23.067us` | **`24.54x`** | **`132.20x`** | `1.03x` | `80.38x` |
| `pii_scrubber/medium` | **`27.437us`** | `28.590us` | `30.098us` | `1311.535us` | `1827.314us` | `45.335us` (cpp_O3) | `4513.396us` | **`47.80x`** | **`66.60x`** | `1.65x` | `164.50x` |
| `pii_scrubber/large` | **`334.140us`** | `344.545us` | `2603.205us` | `17475.145us` | `18740.350us` | `684.090us` (cpp_O3) | `55865.631us` | **`52.30x`** | **`56.09x`** | `2.05x` | `167.19x` |
| `ocr_matcher/small` | **`1.358us`** | `1.446us` | `1.386us` | `22.349us` | `64.088us` | `4.949us` (rapidfuzz) | `104.959us` | **`16.46x`** | **`47.19x`** | `3.64x` | `77.29x` |
| `ocr_matcher/medium` | **`13.855us`** | `14.790us` | `14.220us` | `238.502us` | `263.270us` | `41.440us` (rapidfuzz) | `1055.668us` | **`17.21x`** | **`19.00x`** | `2.99x` | `76.19x` |
| `ocr_matcher/large` | **`45.112us`** | `55.200us` | `46.825us` | `276.163us` | `510.088us` | `389.950us` (rapidfuzz) | `1794.650us` | **`6.12x`** | **`11.31x`** | `8.64x` | `39.78x` |
| `rag_chunker/small` | **`0.657us`** | `0.720us` | `0.690us` | `6.877us` | `57.216us` | `0.641us` (c_ext) | `3.830us` | **`10.46x`** | **`87.06x`** | `0.97x` | `5.83x` |
| `rag_chunker/medium` | **`4.858us`** | `5.013us` | `4.867us` | `45.734us` | `195.977us` | `4.796us` (c_ext) | `22.549us` | **`9.41x`** | **`40.34x`** | `0.99x` | `4.64x` |
| `rag_chunker/large` | **`36.003us`** | `37.633us` | `36.147us` | `489.817us` | `1610.405us` | `35.483us` (c_ext) | `137.080us` | **`13.60x`** | **`44.73x`** | `0.99x` | `3.81x` |

- **\*Note on Alpha.14 column**: Alpha.14 primary timings were collected under Codon `0.20.6` in a prior session; see Section 6 for isolated worktree paired Alpha.14 vs Alpha.15 measurements.
- **`20/20` vs `@codon.jit`** (`1.30x`–`524.77x`), **`20/20` vs Codon `0.20.8` `--pyext`** (`1.10x`–`52.30x`; `quant_backtest/ticks_100k` `394.787us` vs `432.440us`), and **`20/20` vs CPython** (`1.55x`–`1093.57x`); Primary 21r Peak RSS `204,616 KB`, `@codon.jit` compile sum `52.27s` (runner peak RSS `1,212,108 KB`).

### 4.2 31-Round Close-Margin Verification

| Case | Alpha.15 p50 (p95) | Codon `0.20.8` `--pyext` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs Specialist | vs CPython |
|------|--------------------|------------------------------|----------------|-------------|--------------------|---------------|------------|
| `quant_backtest/ticks_100k` | **`398.490us`** (`411.897`) | `431.750us` | `392.187us` (numba) | `27202.352us` | **`1.08x`** | `0.98x` | `68.26x` |
| `pii_scrubber/empty` | **`0.066us`** (`0.069`) | `0.090us` | `0.048us` (cpp_O3) | `0.106us` | **`1.37x`** | `0.74x` | `1.62x` |
| `pii_scrubber/short` | **`0.287us`** (`0.313`) | `7.237us` | `0.295us` (cpp_O3) | `22.963us` | **`25.20x`** | `1.03x` | `79.96x` |
| `pii_scrubber/medium` | **`28.466us`** (`29.525`) | `1321.308us` | `46.215us` (cpp_O3) | `4541.475us` | **`46.42x`** | `1.62x` | `159.54x` |
| `pii_scrubber/large` | **`335.455us`** (`349.665`) | `16048.020us` | `556.575us` (cpp_O3) | `56727.206us` | **`47.84x`** | `1.66x` | `169.11x` |
| `ocr_matcher/small` | **`1.387us`** (`1.496`) | `22.887us` | `5.006us` (rapidfuzz) | `104.433us` | **`16.50x`** | `3.61x` | `75.31x` |
| `ocr_matcher/medium` | **`13.932us`** (`15.485`) | `240.113us` | `41.532us` (rapidfuzz) | `1081.550us` | **`17.23x`** | `2.98x` | `77.63x` |
| `ocr_matcher/large` | **`44.487us`** (`47.737`) | `269.875us` | `392.425us` (rapidfuzz) | `1796.537us` | **`6.07x`** | `8.82x` | `40.38x` |
| `rag_chunker/small` | **`0.658us`** (`0.703`) | `6.841us` | `0.641us` (c_ext) | `3.853us` | **`10.40x`** | `0.97x` | `5.86x` |
| `rag_chunker/medium` | **`4.824us`** (`5.357`) | `45.611us` | `4.824us` (c_ext) | `22.668us` | **`9.46x`** | `1.00x` | `4.70x` |
| `rag_chunker/large` | **`35.587us`** (`40.013`) | `574.223us` | `42.460us` (c_ext) | `167.510us` | **`16.14x`** | `1.19x` | `4.71x` |

- Standalone Codon `0.20.8` native binary (`bench_native`): size `322,656 B`, `noop` wall `29.32ms`, total wall `5.54s`.

---

## 5. End-to-End Real-World Pipelines (`11` Total: `9` Existing + `2` New Unseen Alpha.15)

| Workload | Cohort | Route | Alpha.15 p50 | Codon `0.20.8` `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|--------|-------|--------------|------------------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `existing` | `native` | **`0.391us`** | `1.349us` | `71.416us` | `1.275us` | **`3.26x`** | **`3.45x`** | **`182.77x`** |
| `log_scan_metrics(30)` | `existing` | `native` | **`0.315us`** | `0.404us` | `102.639us` | `0.860us` | **`2.73x`** | **`1.28x`** | **`325.87x`** |
| `http_log_classifier(67)` | `existing` | `native` | **`0.213us`** | `0.238us` | `25.853us` | `0.814us` | **`3.83x`** | **`1.12x`** | **`121.63x`** |
| `http_log_classifier(375)` | `existing` | `native` | **`0.252us`** | `0.454us` | `25.386us` | `1.687us` | **`6.69x`** | **`1.80x`** | **`100.70x`** |
| `unicode_doc_probe(1940cp)` | `existing` | `native` | **`1.836us`** | `14.251us` | `59.853us` | `2.484us` | **`1.35x`** | **`7.76x`** | **`32.61x`** |
| `score_log_batch(def,n=280)` | `existing` | `native` | **`145.012us`** | `247.603us` | `290.452us` | `329.772us` | **`2.27x`** | **`1.71x`** | **`2.00x`** |
| `score_log_batch(frc,n=280)` | `existing` | `native` | **`174.497us`** | `400.350us` | `214.127us` | `696.705us` | **`3.99x`** | **`2.29x`** | **`1.23x`** |
| `csv_clean_sum(rows=300)` | `existing` | `native` | **`279.147us`** | `478.652us` | `312.912us` | `365.550us` | **`1.31x`** | **`1.71x`** | **`1.12x`** |
| `parse_audit_blob(def,n=240)` | `existing` | `native` | **`218.106us`** | `418.244us` | `178.984us` | `498.340us` | **`2.28x`** | **`1.92x`** | **`0.82x`** |
| `hex_telemetry_table(150)` | `new_unseen_a15` | `native` | **`245.593us`** | `1030.132us` | `1299.598us` | `389.705us` | **`1.59x`** | **`4.19x`** | **`5.29x`** |
| `dp_knapsack_repeat(n=1000)` | `new_unseen_a15` | `native` | **`14.741us`** | `16.946us` | `53.365us` | `377.114us` | **`25.58x`** | **`1.15x`** | **`3.62x`** |

- **`11/11` vs Codon `0.20.8` `--pyext`** (`1.12x`–`7.76x`), **`11/11` vs CPython** (`1.31x`–`25.58x`), and **`10/11` vs `@codon.jit`** (winners `1.12x`–`325.87x`; `parse_audit_blob(def,n=240)` `218.106us` vs `@codon.jit` `178.984us` = `0.82x`).

---

## 6. Holdouts, Alpha.15 Feature Microbenchmarks & Paired Alpha.14 -> Alpha.15 Reproduction

### 6.1 5 Core Holdouts & Alpha.15 Format / Built-in Benchmarks

| Kernel | Route | Alpha.15 p50 | Codon `0.20.8` `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|--------|-------|--------------|------------------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `native` | **`41.405us`** | `83.998us` | `143.702us` | **`3.47x`** | **`2.03x`** |
| `split_url_leaf` | `native` | **`0.589us`** | `1.567us` | `1.005us` | **`1.70x`** | **`2.66x`** |
| `format_status_flags` | `native` | **`0.159us`** | `0.550us` | `0.374us` | **`2.35x`** | **`3.46x`** |
| `filter_batch_records(160)` | `native` | **`4.830us`** | `14.603us` | `52.981us` | **`10.97x`** | **`3.02x`** |
| `classify_events(n=200)` | `native` | **`9.703us`** | `72.830us` | `158.654us` | **`16.35x`** | **`7.51x`** |
| `format_int_matrix` (Alpha.15 standalone) | `native` | **`0.438us`** | N/A (parity_mismatch) | `3.174us` | **`7.25x`** | N/A |
| `format_float_matrix` (Alpha.15 standalone) | `native` | **`1.320us`** | `17.536us` | `3.147us` | **`2.38x`** | **`13.28x`** |
| `dp_knapsack_repeat_1000` (Alpha.15 standalone) | `native` | **`14.587us`** | `12.935us` | `178.320us` | **`12.22x`** | **`0.89x`** |
| `hex_telemetry_table_150` (Alpha.15 standalone) | `native` | **`152.309us`** | `919.363us` | `356.488us` | **`2.34x`** | **`6.04x`** |

### 6.2 Isolated Native Paired Comparison (`checkpoint/v0.3.0-alpha.14` vs `Alpha.15 HEAD`)

| Case | Route (A14/A15) | Alpha.14 p50 | Alpha.15 p50 (p95) | Speedup (A14/A15) |
|------|-----------------|--------------|--------------------|-------------------|
| `quant_backtest/ticks_100k` | `native/native` | `530.683us` | **`434.003us`** (`448.760`) | `1.223x` |
| `pii_scrubber/empty` | `native/native` | `0.080us` | **`0.068us`** (`0.070`) | `1.177x` |
| `pii_scrubber/short` | `native/native` | `0.362us` | **`0.292us`** (`0.310`) | `1.238x` |
| `pii_scrubber/large` | `native/native` | `636.250us` | **`590.760us`** (`656.205`) | `1.077x` |
| `pdf_cleaner/large` | `native/native` | `485.765us` | **`475.055us`** (`509.425`) | `1.023x` |
| `rag_chunker/small` | `native/native` | `0.758us` | **`0.759us`** (`0.933`) | `0.998x` |
| `rag_chunker/medium` | `native/native` | `5.484us` | **`5.410us`** (`5.981`) | `1.014x` |
| `rag_chunker/large` | `native/native` | `45.090us` | **`43.483us`** (`54.303`) | `1.037x` |
| `parse_kv_partition(n=120)` | `native/native` | `21.300us` | **`20.733us`** (`21.727`) | `1.027x` |
| `filter_batch_records(160)` | `native/native` | `4.980us` | **`4.865us`** (`5.357`) | `1.024x` |
| `classify_events(n=200)` | `native/native` | `9.725us` | **`9.406us`** (`10.215`) | `1.034x` |
| `http_log_classifier(67)` | `native/native` | `0.179us` | **`0.175us`** (`0.187`) | `1.019x` |

- Paired isolated worktree comparison shows **0 regressions** (`rag_chunker/small` `0.998x` within noise) and measurable wins across `quant_backtest/ticks_100k` (`1.223x`), `pii_scrubber/empty` (`1.177x`), `pii_scrubber/short` (`1.238x`), `pii_scrubber/large` (`1.077x`), `rag_chunker/large` (`1.037x`), and `classify_events(n=200)` (`1.034x`).

---

## 7. Compile Time, Peak RSS & Artifact Size (`default` vs `HOTLOOP_PRECOMPILE=1`)

| App / Target | A14 Cold (Def) | A15 Cold (Def) | A15 Cold RSS | A15 Edit (Def) | A15 Precompile Cold | A15 Precompile Edit | A15 Warm CLI | A15 Import | A15 `.mojo` LOC | A15 `.so` Bytes |
|--------------|----------------|----------------|--------------|----------------|---------------------|---------------------|--------------|------------|-----------------|-----------------|
| `quant_backtest` | `2.89s` | `2.56s` | `164,864 KB` | `2.49s` | `7.07s` | `3.56s` | `0.80s` | `746.9ms` | `431` | `182,976 B` |
| `pii_scrubber` | `12.08s` | `3.91s` | `169,472 KB` | `4.01s` | `3.49s` | `3.43s` | `1.14s` | `868.8ms` | `1,780` | `199,192 B` |
| `rag_chunker` | `10.56s` | `10.42s` | `337,472 KB` | `4.46s` | `10.09s` | `3.24s` | `1.10s` | `895.0ms` | `1,264` | `217,024 B` |

- Import profiling: `find_mojo` `0.15ms`, `toolchain_fingerprint` `623.4ms`, `compilation_settings` `0.02ms`, `_version` `51.89ms`. Under fresh isolated cache `HOTLOOP_PRECOMPILE=1` compiled `quant_backtest` in `7.07s` cold -> `3.56s` edit; default mode reused warmed system Mojo stdlib caches on `quant_backtest` (`2.55s`) while full cold `rag_chunker` measured `10.42s` cold -> `4.46s` edit.

---

## 8. Verification, Safety & Release-Readiness Gates (Post-Final-Code-Edit)

- **Full `pytest` suite (`pytest -q --tb=short`)**: **`466 passed, 0 failed, 0 skipped`** (`84` expected warnings, `631.80s`), including `tests/test_alpha15_general.py` and `tests/test_alpha15_safety.py`.
- **7 Canonical Applications (`7,220` checks total)**: `quant_backtest` (`1,117/1,117`), `pii_scrubber` (`1,019/1,019`), `rag_chunker` (`1,020/1,020`), `ocr_matcher` (`1,020/1,020`), `geo_distance` (`1,014/1,014`), `ar_spatial` (`1,010/1,010`), `pdf_cleaner` (`1,020/1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector/verify.py` (Disclosed Separately)**: Legacy un-rebuilt example reported `34 checks, 30 mismatches` (`python_fallback_stale_cache`).
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: `git diff --exit-code reference/` clean; positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: []`); negative `--no-build` failed cleanly with `build_success: 0/25`.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15` cases, `0` mismatches, `release_blocked: false`); `audit/test_cache_invalidation.py` (`6/6` tests OK).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan Sanitizer Checks**: Clean pass across all 7 canonical applications + `tests/test_alpha15_safety.py` + `tests/test_alpha14_safety.py`; isolated `-fsanitize=address,undefined` `_fast_dispatch.c` build passed **`13/13`** in `tests/test_alpha15_safety.py`, `tests/test_alpha14_safety.py`, `tests/test_alpha13_safety.py`, and `tests/test_dispatch_safety_audit.py`.
- **Offline Wheel & Sdist Verification**: Built `mojo_hotloop-0.3.0a15.dev0-cp312-cp312-linux_x86_64.whl` (`282,162 B`) and `mojo_hotloop-0.3.0a15.dev0.tar.gz` (`321,411 B`) offline; verified isolated wheel install + `tools/native_ci_smoke.py`, missing `_fast_dispatch` graceful fallback (`PyWrapper`), and offline sdist-to-wheel rebuild + isolated venv install.

---

## 9. Honest Disclosure & Recovery

- **`dp_knapsack_repeat_1000` (standalone holdout)**: Mojo `14.587us` (`12.23x` vs CPython `178.320us`, `0.887x` vs Codon `0.20.8` `--pyext` `12.935us`) due to Mojo checked arithmetic & bounds checks inside the tight loop; when run inside the `21r` real-world batch (`14.741us` vs `16.946us` = `1.15x`), performance is within close margin.
- **Close Ties**: `quant_backtest/ticks_100k` ties Numba (`394.787us` vs `392.190us` = `0.993x` 21r / `398.490us` vs `392.187us` = `0.984x` 31r); `rag_chunker` tracks the custom C extension within ~1–2% (`0.657us` vs `0.641us`, `4.858us` vs `4.796us`); `pii_scrubber/empty` native wrapper floor (`0.065us`) trails C++ `-O3` (`0.048us`) while beating Codon `--pyext` (`0.089us`, `1.37x`) and `@codon.jit` (`~35us`).

**Recovery / Next Branching**:
- Alpha.15 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.15`
- Next engineering branch: `v0.3.0/alpha.16-engineering` (created at `checkpoint/v0.3.0-alpha.15`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.14`, `backup/v0.3.0-alpha.10`..`alpha.14-validated`

```bash
git worktree add --detach /tmp/wt_a15 checkpoint/v0.3.0-alpha.15
```
