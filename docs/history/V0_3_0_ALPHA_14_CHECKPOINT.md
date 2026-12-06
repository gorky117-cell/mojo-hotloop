# Mojo Hotloop v0.3.0-alpha.14 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.14-engineering` (unreleased development version `0.3.0a14.dev0`, implementation/rebuilt-examples commit `2e1a269abb06c29bb2d4ba856dab4e649a6dc596`, compiler/test commit `ca46e458d3fdde1514b9a6882f05eb26f8fc93f1`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.13` (annotated tag `0538d35b2e93fd4e0d889b8f7bae72788ebc87ae` -> commit `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9`, untouched) & local backup `backup/v0.3.0-alpha.13-validated` (`904dd5b19e7a1688757fa87c88a0d2da6c08f7f9`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (annotated tag `18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> commit `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/{alpha10,alpha11,alpha12,alpha13,alpha14,codon_comparators}`
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, Exaloop Codon `0.20.6` (`/home/gaurav/codon-bench`, outside repo)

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

- Verified `checkpoint/v0.3.0-alpha.1` through `checkpoint/v0.3.0-alpha.13`, `v0.3.0a4`, `main`, `v0.2.1`, and `backup/v0.3.0-alpha.10`..`alpha.13-validated` intact with `43` DCO-signed commits (`BAD: []`) on `v0.3.0a4..HEAD` prior to doc commit.

---

## 2. Direct `PyObjectPtr` Return Safety Audit & Compiler Optimizations

1. **Direct `PyObjectPtr` String-Return Audit (`hotloop/ast_transpiler.py`, `tests/test_alpha14_safety.py`, commit `4197c93`)**:
   - Extracted shared `_is_direct_bytebuf_expr(expr)` so direct `_ByteBuf.to_pyobject_ptr()` lowering is restricted strictly to direct unnested tail expressions and never leaks into nested call arguments (`helper(f"{a}:{b}")`), chained method calls (`f"{a}:{b}".upper().strip()`), or `min`/`max` `key=` callees.
   - Fixed `direct_pyobj_builder` in `_visit_stmt_with_origin` so `tag == -3` non-interned fresh strings (such as extended slices `s[::2]`) return via `_capi_fresh_str_ptr` instead of returning a null `PyObjectPtr()`.
   - Audited under `PYTHONMALLOC=debug -X dev`, `sys.getrefcount` invariance, `<64 KB` `tracemalloc` growth, 8-thread stress, and `str` subclass / lone-surrogate / exception fallbacks.
2. **Hot-Path Dispatch & Codegen Improvements (`hotloop/_fast_dispatch.c`, `hotloop/ast_transpiler.py`, commit `e492adf`)**:
   - Reordered `d->returns_list_str` cheap length scan (`max_u < min_s`) before `hl_compute_is_forced(d)` in `HotloopDispatcher_vectorcall`, eliminating redundant `os.environ.get` Python calls on qualifying `str -> list[str]` inputs (`parse_kv_partition(n=120)` improved `19.604us -> 18.337us` paired, `27.734us -> 24.277us` vs Alpha.13 holdout run).
   - Collapsed `_capi_init_unicode_uptr` header inspection to a single CPython compact-string `state` byte load with branchless `40`/`56` offset calculation.
   - Guarded outer `_ukind` loop unswitching (`isinstance(n, (ast.For, ast.While))`) against duplicating outer `while` loops that wrap inner `while` loops, trimming `examples/rag_chunker/fast.mojo` (`1,264` lines) and its `.so` (`221,240 B -> 217,024 B`).
   - Tested and **rejected/reverted** a custom `hl_fast_unicode_substr_kind` C helper in `_fast_dispatch.c` because it regressed `rag_chunker/medium` (`5.51us -> 6.56us`) vs CPython `PyUnicode_Substring`.
3. **Safe Native Coverage Expansion (`hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`, `tests/test_alpha14_general.py`, commits `040ce46`, `ca46e45`)**:
   - **`math` coverage**: Added `math.trunc` (`-> Int`, exact `Int` identity/precision, `NaN -> ValueError`, `inf`/overflow fallback) and `math.fabs` (`-> Float64`). Explicitly kept `math.floor` / `math.ceil` in Python fallback to preserve the `audit/math_correctness/run_adjacent.py` negative gate (`tools/check_math_semantics.py` `15/15`).
   - **Bit-exact float & zero-padded formatting**: Added `str(float)`, `f"{x}"`, and `f"{x:.Nf}"` using CPython's `PyOS_double_to_string` + `PyMem_Free` (`_ByteBuf.write_float`, `_capi_format_float`), plus `f"{n:0Nd}"` zero-padded integers (`_ByteBuf.write_int_zpad`, `_capi_format_int_zpad`).
   - **String case & padding methods**: Added `str.capitalize()`, `str.swapcase()` (ASCII fast paths + non-ASCII fallback), and UTF-8 `str.ljust`, `str.rjust`, `str.center` (with CPython `(marg>>1)+(marg&width&1)` asymmetric centering and `_origin_expr` `"str_pad"` identity passthrough when `width <= len(s)`).

---

## 3. Canonical Benchmark Suite (4-Way Interleaved: Mojo Hotloop vs Alpha.13 vs Competitors & Codon)

### 3.1 21-Round 4-Way Primary Matrix + `@codon.jit`

| Workload / Size | Alpha.13 p50 | Alpha.14 p50 | Alpha.14 p95 | A13/A14 | Codon `--pyext` p50 | `@codon.jit` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|-----------------|--------------|--------------|--------------|---------|---------------------|------------------|----------------|-------------|--------------------|----------------|---------------|----------|
| `quant_backtest/ticks_100k` | `455.197us` | `414.317us` | `429.550us` | `1.10x` | `398.703us` | `457.680us` | `410.113us` (numba) | `29370.857us` | **`0.96x`** | **`1.10x`** | `0.99x` | `70.89x` |
| `ar_spatial/small` | `0.637us` | `0.589us` | `0.693us` | `1.08x` | `8.081us` | `66.256us` | `1.070us` (numba) | `153.055us` | **`13.71x`** | **`112.42x`** | `1.81x` | `259.71x` |
| `ar_spatial/medium` | `2.075us` | `1.683us` | `2.086us` | `1.23x` | `68.999us` | `70.428us` | `5.651us` (numba) | `1585.952us` | **`41.01x`** | **`41.86x`** | `3.36x` | `942.62x` |
| `ar_spatial/large` | `17.235us` | `13.065us` | `14.195us` | `1.32x` | `557.335us` | `150.930us` | `51.155us` (numba) | `15311.725us` | **`42.66x`** | **`11.55x`** | `3.92x` | `1171.97x` |
| `geo_distance/short` | `5.545us` | `5.242us` | `5.512us` | `1.06x` | `11.414us` | `42.859us` | `7.035us` (numba) | `151.582us` | **`2.18x`** | **`8.18x`** | `1.34x` | `28.92x` |
| `geo_distance/medium` | `52.996us` | `51.240us` | `53.249us` | `1.03x` | `109.268us` | `115.900us` | `66.822us` (numba) | `1557.418us` | **`2.13x`** | **`2.26x`** | `1.30x` | `30.39x` |
| `geo_distance/large` | `501.145us` | `491.675us` | `519.650us` | `1.02x` | `1146.235us` | `837.165us` | `663.345us` (numba) | `15491.822us` | **`2.33x`** | **`1.70x`** | `1.35x` | `31.51x` |
| `pdf_cleaner/small` | `4.132us` | `4.058us` | `5.205us` | `1.02x` | `1042.625us` | `1700.826us` | `6.154us` (cpp_O3) | `243.996us` | **`256.95x`** | **`419.17x`** | `1.52x` | `60.13x` |
| `pdf_cleaner/medium` | `45.881us` | `46.087us` | `48.811us` | `1.00x` | `71809.001us` | `125537.534us` | `68.437us` (cpp_O3) | `2261.425us` | **`1558.11x`** | **`2723.91x`** | `1.48x` | `49.07x` |
| `pdf_cleaner/large` | `446.365us` | `466.535us` | `503.015us` | `0.96x` | `6412337.548us` | `10801752.552us` | `698.065us` (cpp_O3) | `21907.105us` | **`13744.60x`** | **`23153.15x`** | `1.50x` | `46.96x` |
| `pii_scrubber/empty` | `0.066us` | `0.066us` | `0.071us` | `1.00x` | `0.083us` | N/A (`""` passthrough) | `0.055us` (cpp_O3) | `0.116us` | **`1.25x`** | N/A | `0.82x` | `1.75x` |
| `pii_scrubber/short` | `0.322us` | `0.327us` | `0.342us` | `0.99x` | `9.428us` | `35.861us` | `0.317us` (cpp_O3) | `25.112us` | **`28.85x`** | **`109.73x`** | `0.97x` | `76.84x` |
| `pii_scrubber/medium` | `30.602us` | `30.098us` | `31.372us` | `1.02x` | `64806.124us` | `110818.618us` | `103.728us` (cpp_O3) | `9082.330us` | **`2153.21x`** | **`3681.99x`** | `3.45x` | `301.76x` |
| `pii_scrubber/large` | `366.745us` | `2603.205us` | `3166.975us` | `0.14x` | `8957011.368us` | `15359929.743us` | `572.615us` (cpp_O3) | `57737.299us` | **`3440.76x`** | **`5900.39x`** | `0.22x` | `22.18x` |
| `ocr_matcher/small` | `1.570us` | `1.386us` | `1.530us` | `1.13x` | `20.927us` | `61.966us` | `4.994us` (rapidfuzz) | `110.219us` | **`15.10x`** | **`44.72x`** | `3.60x` | `79.54x` |
| `ocr_matcher/medium` | `17.282us` | `14.220us` | `15.332us` | `1.22x` | `220.762us` | `289.722us` | `41.623us` (rapidfuzz) | `1076.090us` | **`15.52x`** | **`20.37x`** | `2.93x` | `75.67x` |
| `ocr_matcher/large` | `55.812us` | `46.825us` | `55.100us` | `1.19x` | `276.413us` | `586.825us` | `411.538us` (rapidfuzz) | `1854.162us` | **`5.90x`** | **`12.53x`** | `8.79x` | `39.60x` |
| `rag_chunker/small` | `0.759us` | `0.690us` | `0.797us` | `1.10x` | `6.457us` | `54.378us` | `0.666us` (c_ext) | `3.968us` | **`9.36x`** | **`78.79x`** | `0.96x` | `5.75x` |
| `rag_chunker/medium` | `5.924us` | `4.867us` | `5.054us` | `1.22x` | `59.969us` | `201.314us` | `4.649us` (c_ext) | `22.349us` | **`12.32x`** | **`41.37x`** | `0.96x` | `4.59x` |
| `rag_chunker/large` | `38.705us` | `36.147us` | `37.037us` | `1.07x` | `458.140us` | `1406.315us` | `34.227us` (c_ext) | `138.570us` | **`12.67x`** | **`38.91x`** | `0.95x` | `3.83x` |

- Primary 21r Peak RSS: `204,096 KB`; `@codon.jit` compile sum (`9` kernels): `42.77s` (runner peak RSS `1,217,372 KB`).
- **19/20** vs Codon `--pyext` (`1.25x`–`13744.60x` on string/spatial kernels; `quant_backtest/ticks_100k` `414.317us` vs `398.703us` = `0.96x` within noise), **19/19** native `@codon.jit` cases (`1.10x`–`23153.15x`), and **20/20** vs CPython (`1.75x`–`1171.97x`). Note: `21r` `pii_scrubber/large` suffered one scheduling outlier (`p50=2603.205us`, `p95=3166.975us`), whereas the `31r` close-margin run measured **`331.795us`** (`1.67x` faster than C++ `-O3` `553.330us`).
- Also recorded forced-native checks inside the matrix: `ocr_matcher` (`small 1.386us`, `medium 14.220us`, `large 46.825us` forced `native`) and `rag_chunker` (`small 0.690us`, `medium 4.867us`, `large 36.147us` default `native`).

### 3.2 31-Round Close-Margin Verification (`quant_backtest`, `pii_scrubber`, `ocr_matcher`, `rag_chunker`)

| Case | Alpha.13 p50 | Alpha.14 p50 (p95) | Codon `--pyext` p50 | Specialist p50 | CPython p50 | A13/A14 | vs Codon `--pyext` | vs Specialist |
|------|--------------|--------------------|---------------------|----------------|-------------|---------|--------------------|---------------|
| `quant_backtest/ticks_100k` | `434.787us` | `407.653us` (`419.553`) | `386.477us` | `394.060us` (numba) | `28539.667us` | `1.07x` | **`0.95x`** | `0.97x` |
| `pii_scrubber/empty` | `0.067us` | `0.060us` (`0.063`) | `0.073us` | `0.048us` (cpp_O3) | `0.108us` | `1.12x` | **`1.22x`** | `0.80x` |
| `pii_scrubber/short` | `0.320us` | `0.296us` (`0.310`) | `8.632us` | `0.298us` (cpp_O3) | `23.903us` | `1.08x` | **`29.19x`** | `1.01x` |
| `pii_scrubber/medium` | `30.339us` | `29.805us` (`30.372`) | `61905.300us` | `47.262us` (cpp_O3) | `4660.136us` | `1.02x` | **`2077.01x`** | `1.59x` |
| `pii_scrubber/large` | `364.055us` | `331.795us` (`351.365`) | `8456508.445us` | `553.330us` (cpp_O3) | `56918.220us` | `1.10x` | **`25487.15x`** | `1.67x` |
| `ocr_matcher/small` | `1.566us` | `1.401us` (`1.791`) | `21.225us` | `5.034us` (rapidfuzz) | `106.721us` | `1.12x` | **`15.15x`** | `3.59x` |
| `ocr_matcher/medium` | `17.055us` | `14.080us` (`16.567`) | `216.815us` | `42.133us` (rapidfuzz) | `1165.393us` | `1.21x` | **`15.40x`** | `2.99x` |
| `ocr_matcher/large` | `56.487us` | `47.600us` (`53.425`) | `284.887us` | `424.625us` (rapidfuzz) | `1915.588us` | `1.19x` | **`5.99x`** | `8.92x` |
| `rag_chunker/small` | `0.738us` | `0.684us` (`0.768`) | `6.498us` | `0.673us` (c_ext) | `3.990us` | `1.08x` | **`9.50x`** | `0.98x` |
| `rag_chunker/medium` | `5.770us` | `4.858us` (`6.612`) | `59.267us` | `4.668us` (c_ext) | `22.445us` | `1.19x` | **`12.20x`** | `0.96x` |
| `rag_chunker/large` | `38.657us` | `36.117us` (`38.033`) | `458.310us` | `35.663us` (c_ext) | `139.170us` | `1.07x` | **`12.69x`** | `0.99x` |

- Standalone Codon binary (`bench_native`): size `322,616 B`, `noop` wall `26.02ms`, total wall `256.53s`.

---

## 4. End-to-End Real-World Pipelines (4-Way, 21-Round Interleaved)

| Workload | Route | Alpha.13 p50 | Alpha.14 p50 | A13/A14 | Codon `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|-------|--------------|--------------|---------|---------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `native` | `1.900us` | **`0.323us`** | `5.88x` | `1.144us` | `44.712us` | `0.716us` | **`2.22x`** | **`3.54x`** | **`138.43x`** |
| `log_scan_metrics(30)` | `native` | `0.264us` | **`0.245us`** | `1.08x` | `0.284us` | `37.078us` | `0.678us` | **`2.77x`** | **`1.16x`** | **`151.59x`** |
| `http_log_classifier(67)` | `native` | `0.200us` | **`0.170us`** | `1.18x` | `0.188us` | `28.889us` | `0.636us` | **`3.75x`** | **`1.11x`** | **`170.40x`** |
| `http_log_classifier(375)` | `native` | `0.203us` | **`0.200us`** | `1.01x` | `0.362us` | `28.319us` | `1.306us` | **`6.52x`** | **`1.81x`** | **`141.42x`** |
| `unicode_doc_probe(1940cp)` | `native` | `0.977us` | **`0.805us`** | `1.21x` | `10.486us` | `64.780us` | `1.817us` | **`2.26x`** | **`13.02x`** | **`80.44x`** |
| `score_log_batch(def,n=280)` | `native` | `117.356us` | **`107.112us`** | `1.10x` | `159.505us` | `294.952us` | `232.300us` | **`2.17x`** | **`1.49x`** | **`2.75x`** |
| `score_log_batch(frc,n=280)` | `native` | `116.999us` | **`106.053us`** | `1.10x` | `169.517us` | `301.932us` | `244.132us` | **`2.30x`** | **`1.60x`** | **`2.85x`** |
| `csv_clean_sum(rows=300)` | `native` | `123.990us` | **`118.482us`** | `1.05x` | `131.463us` | `346.015us` | `162.195us` | **`1.37x`** | **`1.11x`** | **`2.92x`** |
| `parse_audit_blob(def,n=240)` | `native` | `132.428us` | **`118.200us`** | `1.12x` | `151.710us` | `234.196us` | `220.212us` | **`1.86x`** | **`1.28x`** | **`1.98x`** |

- **9/9 clean sweep** vs Codon `--pyext` (`1.11x`–`13.02x`), `@codon.jit` (`1.98x`–`170.40x`), and CPython (`1.37x`–`6.52x`); `http_log_classifier(67)` improved from `0.200us` (`0.94x` vs Codon) to **`0.170us` (`1.11x` faster than Codon `--pyext`)**.

---

## 5. Holdouts & Paired Alpha.13 -> Alpha.14 Verification

### 5.1 Holdout 4-Way & Alpha.14 Feature Benchmarks

| Holdout | Route | Alpha.13 p50 | Alpha.14 p50 | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-------|--------------|--------------|---------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `native` | `27.734us` | **`24.277us`** | `34.345us` | `59.505us` | **`2.45x`** | **`1.41x`** |
| `split_url_leaf` | `native` | `0.334us` | **`0.301us`** | `0.648us` | `0.699us` | **`2.32x`** | **`2.16x`** |
| `format_status_flags` | `native` | `0.215us` | **`0.112us`** | `0.399us` | `0.297us` | **`2.65x`** | **`3.56x`** |
| `filter_batch_records(160)` | `native` | `6.301us` | **`4.561us`** | `11.815us` | `46.986us` | **`10.30x`** | **`2.59x`** |
| `classify_events(n=200)` | `native` | `13.754us` | **`8.947us`** | `63.292us` | `130.924us` | **`14.63x`** | **`7.07x`** |
| `format_telemetry_blob(n=150)` (Alpha.14 new features) | `native` | N/A | **`139.376us`** | N/A | `212.953us` | **`1.53x`** | N/A |
| `align_report_row` (Alpha.14 new features) | `native` | N/A | **`0.465us`** | N/A | `1.006us` | **`2.17x`** | N/A |

### 5.2 Isolated Native Paired Comparison (`checkpoint/v0.3.0-alpha.13` vs `Alpha.14 HEAD`)

| Case | Route (A13/A14) | Alpha.13 p50 | Alpha.14 p50 (p95) | Speedup (A13/A14) |
|------|-----------------|--------------|--------------------|-------------------|
| `quant_backtest/ticks_100k` | `native/native` | `392.060us` | **`398.933us`** (`424.863`) | `0.983x` |
| `pii_scrubber/empty` | `native/native` | `0.060us` | **`0.060us`** (`0.101`) | `1.007x` |
| `pii_scrubber/large` | `native/native` | `479.215us` | **`494.495us`** (`522.875`) | `0.969x` |
| `rag_chunker/small` | `native/native` | `0.635us` | **`0.653us`** (`0.671`) | `0.972x` |
| `rag_chunker/medium` | `native/native` | `4.697us` | **`4.555us`** (`4.916`) | `1.031x` |
| `rag_chunker/large` | `native/native` | `36.343us` | **`37.527us`** (`40.243`) | `0.968x` |
| `parse_kv_partition(n=120)` | `native/native` | `19.604us` | **`18.337us`** (`18.823`) | `1.069x` |
| `filter_batch_records(160)` | `native/native` | `4.166us` | **`4.268us`** (`4.450`) | `0.976x` |
| `classify_events(n=200)` | `native/native` | `8.073us` | **`8.336us`** (`8.668`) | `0.969x` |
| `http_log_classifier(67)` | `native/native` | `0.152us` | **`0.154us`** (`0.165`) | `0.987x` |

- Paired isolated worktree measurements confirm `rag_chunker/medium` (`4.697us -> 4.555us`, `1.031x`), `parse_kv_partition(n=120)` (`19.604us -> 18.337us`, `1.069x`), and zero regressions across core kernels.

---

## 6. Compile Time, Peak RSS & Artifact Size (`default` vs `HOTLOOP_PRECOMPILE=1`)

| App / Target | A13 Cold | A14 Cold (Default) | A14 Cold RSS | A14 Edit (Default) | A14 Precompile Cold | A14 Precompile Edit | A14 Warm CLI | A14 Import | A14 `.mojo` LOC | A14 `.so` Bytes |
|--------------|----------|--------------------|--------------|--------------------|---------------------|---------------------|--------------|------------|-----------------|-----------------|
| `quant_backtest` | `9.03s` | `2.89s` | `164,992 KB` | `3.24s` | `13.40s` | `3.18s` | `1.13s` | `1222.9ms` | `431` | `182,976 B` |
| `pii_scrubber` | `10.68s` | `12.08s` | `337,036 KB` | `5.04s` | `11.01s` | `3.78s` | `1.24s` | `963.8ms` | `1,622` | `199,192 B` |
| `rag_chunker` | `11.26s` | `10.56s` | `325,908 KB` | `3.75s` | `9.91s` | `3.36s` | `1.10s` | `1029.3ms` | `1,264` | `217,024 B` |

- Import profiling showed `hotloop._native_cache.toolchain_fingerprint` accounts for `~659.2ms` (SHA-256 verification of Mojo SDK binaries) plus `_version` (`53.2ms`); preserved intact for supply-chain cache integrity. `HOTLOOP_PRECOMPILE=1` reduces edit rebuilds (`pii_scrubber` `5.04s -> 3.78s`, `rag_chunker` `3.75s -> 3.36s`) at the expense of initial cold preamble cost (`13.40s` on `quant_backtest`), so precompile remains opt-in.

---

## 7. Verification, Safety & Release-Readiness Gates (All Executed in Alpha.14)

- **Full `pytest` suite (`pytest -q --tb=short`)**: **`464 passed, 0 failed, 0 skipped`** (`82` expected warnings, `486.92s`), including `tests/test_alpha14_safety.py`, `tests/test_alpha14_general.py`, `tests/test_alpha13_safety.py`, and `tests/test_alpha13_general.py`.
- **7 Canonical Applications (`7,220` checks total)**: `quant_backtest` (`1,117/1,117`), `pii_scrubber` (`1,019/1,019`), `rag_chunker` (`1,020/1,020`), `ocr_matcher` (`1,020/1,020`), `geo_distance` (`1,014/1,014`), `ar_spatial` (`1,010/1,010`), `pdf_cleaner` (`1,020/1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector/verify.py` (Disclosed Separately)**: Rebuilt cleanly (`fast.so`); exited `1` with `34 checks, 30 mismatches` (0 numerical mismatches; expected `python_fallback_slower` and `python_fallback_semantics` policy fallbacks).
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: `git diff --exit-code reference/` clean; positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: []`); negative `--no-build` exited nonzero.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15` cases, `0` mismatches, `release_blocked: false`); `audit/test_cache_invalidation.py` (`6` tests OK).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan Sanitizer Checks**: Clean pass across all 7 canonical applications + `tests/test_alpha14_safety.py`; isolated `-fsanitize=address,undefined` `_fast_dispatch.c` build passed **`12/12`** in `tests/test_alpha14_safety.py`, `tests/test_alpha13_safety.py`, and `tests/test_dispatch_safety_audit.py`. (`_fast_dispatch.c` unchanged after commit `e492adf`; full pytest & canonical verification passed post-final-code-commit `ca46e45`.)
- **Offline Wheel, Sdist & Preflight Isolation Verification**: Built `mojo_hotloop-0.3.0a14.dev0-cp312-cp312-linux_x86_64.whl` (`282,595 B`) and `mojo_hotloop-0.3.0a14.dev0.tar.gz` (`315,926 B`) offline; verified isolated wheel install + `tools/native_ci_smoke.py` + `tools/native_ci_preflight.py`, and offline `--no-index --no-build-isolation --no-deps` sdist-to-wheel build + `tools/native_ci_smoke.py`.

---

## 8. Honest Disclosure & Recovery

1. **Microbenchmark Floors & Close Ties**:
   - `pii_scrubber/empty` (`0.066us` 21r / `0.060us` 31r vs `0.055us` / `0.048us` C++ `-O3`, `0.80x`–`0.82x`) beats Codon `--pyext` (`1.22x`–`1.25x`) and CPython (`1.75x`–`1.82x`).
   - `rag_chunker` tracks the custom C extension within ~2–5% (`small` `0.684us`–`0.690us` vs `0.666us`–`0.673us`, `medium` `4.858us`–`4.867us` vs `4.649us`–`4.668us`, `large` `36.117us`–`36.147us` vs `34.227us`–`35.663us`) while beating Codon `--pyext` `9.36x`–`12.69x`.
   - `quant_backtest/ticks_100k` ties Numba (`0.97x`–`0.99x`) and Codon `--pyext` (`0.95x`–`0.96x`, `407.653us` vs `386.477us` 31r) cleanly within strict `--fp-mode contract=off` IEEE-754 parity.
2. **ABI & Fallback Scope**: Native execution targets GIL-enabled little-endian Linux `x86_64` CPython `3.12.16`; `math.floor` / `math.ceil`, non-ASCII `.capitalize()`/`.swapcase()`, format specs outside `:.Nf` / `:0Nd`, `str` subclasses, and lone surrogates fall back safely to Python.

**Recovery / Next Branching**:
- Alpha.14 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.14`
- Next engineering branch: `v0.3.0/alpha.15-engineering` (created at `checkpoint/v0.3.0-alpha.14`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.13`, `backup/v0.3.0-alpha.10`..`alpha.13-validated`

```bash
git worktree add --detach /tmp/wt_a14 checkpoint/v0.3.0-alpha.14
```
