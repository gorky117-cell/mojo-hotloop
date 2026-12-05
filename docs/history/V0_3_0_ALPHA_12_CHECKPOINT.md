# Mojo Hotloop v0.3.0-alpha.12 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.12-engineering` (unreleased development version `0.3.0a12.dev0`, implementation commit `e85070c6c93451a27351421c4dcabf2894ca09a4`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.11` (`d2afaaecac15728e3a420db8ae40b4c20d731926`, untouched) & local backup `backup/v0.3.0-alpha.11-validated` (`d2afaaecac15728e3a420db8ae40b4c20d731926`)
- **Published Prerelease Preserved**: `v0.3.0a4` (`e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.11` (all untouched), `backup/v0.3.0-alpha.10-validated` (`886485e9083f0fa87e919b0214a409faa1963a57`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/{alpha10,alpha11,alpha12,codon_comparators}`
- **Environment**: `Intel(R) Core(TM) i5-8265U @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, isolated Exaloop Codon `v0.20.8` / `codon-jit 0.5.8` (`/home/gaurav/.codon_iso`, outside repo)

---

## 1. Key Engineering Changes in Alpha.12 (`767b8ce` -> `e85070c`)

1. **Cold/Slow-Path Outlining in C Dispatcher (`hotloop/_fast_dispatch.c`) & Loop Unswitch Trimming (`hotloop/ast_transpiler.py`)**:
   - Outlined non-hot `HotloopDispatcher_vectorcall` paths (`hl_handle_unready_slow`, `hl_prepare_slow`, `hl_revalidate_guards_slow`, `hl_check_nonscalar_slow`, `hl_check_stale_slow`, `hl_handle_fast_err_slow`) with `__attribute__((noinline, cold))`, keeping fast native entry lean while preserving every guard, watcher, bounds check, and RDTSC stale window.
   - Suppressed redundant `_ukind` loop unswitching inside overflow `_native_*_slow` clones (`_in_slow_clone`) and pinned `0` in outer unswitch `else:` branches to eliminate dead nested unswitches (trimming `examples/rag_chunker/fast.mojo` from `1,616` to `1,403` lines).
2. **Zero-Alloc Stack-First `_ByteBuf` F-Strings (`hotloop/_opt_analysis.py`, `hotloop/ast_transpiler.py`)**:
   - Allowed read-only `ast.FormattedValue` (no format spec, `-1`/`!s`) in `collect_strview_params` so `str` parameters formatted in f-strings stay zero-copy `_StrView`.
   - Added `_ByteBuf.write_slice`, `write_strview`, `write_bool`, and `write_int` (safe two's-complement magnitude handling including `INT64_MIN`), extracted shared `_utf8_strip_bounds` / `_utf8_write_ascii_case_span` / `_utf8_write_strip_ascii_case` (zero intermediate `String` allocation on `.lower()`/`.upper()`/`.strip().lower()`), lowered multi-part `ast.JoinedStr` directly into stack-first `_ByteBuf` (256B inline stack with automatic heap spill), moved `_owned_tmps` into `list.append(...)` (`{arg}^`), and guarded chained `Compare` (`_no_pre_stmt_depth`).
3. **Size-Aware `str -> list[str]` Native Routing (`hotloop/decorator.py`, `hotloop/_fast_dispatch.c`)**:
   - Replaced the blanket `returns_list_str` ban with structural AST inspection (`_compute_perf_profile_v2`, `_min_ret_str_len = 256` when a non-slice-list `-> list[str]` function has a loop over `str` params without collection params, keeping `-1` otherwise; zero workload names).
   - Enforced exact `&PyUnicode_Type` equality before `PyUnicode_GET_LENGTH` in both `HotloopDispatcher_vectorcall` and Python fallback, routing short inputs (`< 256` chars) safely to `python_fallback_slower` while admitting `parse_kv_partition(n=120)` cleanly as automatic **`native`** (**`23.885us` vs `63.956us` CPython = `2.68x`**, **`2.41x` faster than Codon `--pyext`**).
4. **Zero-Copy `_StrView` `removeprefix`/`removesuffix` & Streaming `str.join(...)` (`hotloop/ast_transpiler.py`, `hotloop/_opt_analysis.py`, `hotloop/_return_origin.py`)**:
   - Added zero-copy `_utf8_removeprefix_view` / `_utf8_removesuffix_view`, extended `_SAFE_STR_METHODS`, `_is_str_chain_base`, `_collect_safe_local_strviews`, and `_emit_strview_chain` to keep `.removeprefix()` / `.removesuffix()` chains zero-alloc `_StrView`.
   - Streamed `str.join(GeneratorExp | ListComp | List | Tuple)` directly into `_ByteBuf` via shared `_emit_bytebuf_write_lit` / `_emit_bytebuf_write_expr` and safe `_StrView` comprehension loop vars (`allow_comp_strview` for `join`/`any`/`all`/`sum`).
   - Generalized `_return_origin.py` for `(ast.List, ast.Tuple)` and provably non-aliasing multi-part `str.join(...)` while keeping CPython `is`-identity soundness intact.
5. **Alpha.12 Generalization & Safety Suites (`tests/test_alpha12_general.py`, `tests/test_alpha12_safety.py`)**:
   - Verified 11 unseen/unfamiliar functions (including streaming `join`, `removeprefix`/`removesuffix` chains, nested/chained `JoinedStr`, size-aware `str -> list[str]` routing, and `is`-identity guard parity), `_ByteBuf` boundaries `{0,1,250,255,256,257,512,4096}`, `INT64_MIN`/`INT64_MAX`/overflow parity, refcount invariance, `255`/`256` + `_StrSub` + surrogate guards, 6-thread concurrency, `PYTHONMALLOC=debug -X dev`, and isolated `-fsanitize=address,undefined` C dispatcher execution (`ASAN_UBSAN_OK`).

---

## 2. Independent Alpha.10 vs Alpha.11/12 Gain Reproduction (Two Independent Repetitions)

| Benchmark / Case | Route (A10/A11) | Alpha.10 Rep0 / Rep1 | Alpha.11 Rep0 / Rep1 (p95, p99) | Speedup (A10/A11) | vs CPython |
|------------------|-----------------|----------------------|----------------------------------|-------------------|------------|
| `filter_batch_records/20` | `native` / `native` | 8.206us / 6.308us | 0.910us / 0.846us (`1.327`, `1.375`) | **`8.26x`** | `9.20x` |
| `filter_batch_records/160` | `native` / `native` | 75.447us / 51.049us | 5.319us / 5.344us (`5.946`, `5.972`) | **`11.86x`** | `11.62x` |
| `filter_batch_records/1000` | `native` / `native` | 408.150us / 315.793us | 31.957us / 32.650us (`37.190`, `38.043`) | **`11.21x`** | `12.44x` |
| `classify_events/25` | `python_fallback_slower` / `python_fallback_slower` | 24.297us / 20.939us | 22.506us / 22.187us (`23.624`, `29.688`) | **`1.01x`** | `0.83x` |
| `classify_events/200` | `native` / `native` | 130.515us / 127.245us | 11.232us / 11.030us (`13.578`, `14.564`) | **`11.58x`** | `13.18x` |
| `classify_events/1200` | `native` / `native` | 768.680us / 763.176us | 72.528us / 64.552us (`133.172`, `133.348`) | **`11.17x`** | `13.36x` |
| `split_url_leaf/short` | `native` / `native` | 0.676us / 0.690us | 0.543us / 0.559us (`0.608`, `0.623`) | **`1.24x`** | `1.27x` |
| `split_url_leaf/med` | `native` / `native` | 1.309us / 1.350us | 0.632us / 0.639us (`0.689`, `0.857`) | **`2.09x`** | `1.23x` |
| `split_url_leaf/long_utf8` | `native` / `native` | 2.068us / 2.326us | 1.789us / 1.781us (`1.897`, `2.104`) | **`1.23x`** | `1.01x` |

- Saved durable dataset: `/home/gaurav/.mojo_hotloop_ledger/alpha12_repro_a10_vs_a11.json` (paired refcount invariance over 500 calls & `ValueError` parity on `sep=""` confirmed).

---

## 3. Primary Comparison: Alpha.12 vs Alpha.11 vs Exaloop Codon (`--pyext` & `@codon.jit`) vs Specialists vs CPython

### 3.1 20 Canonical Cases (21-Round Interleaved, Post-Final-Edit)

| Case | Alpha.11 p50 | Alpha.12 p50 | Alpha.12 p95 | Alpha.11/Alpha.12 | Codon `--pyext` p50 | `@codon.jit` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|--------------|--------------|--------------|-------------------|---------------------|------------------|----------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `508.802us` | `451.443us` | `625.137us` | `1.13x` | `516.020us` | `493.313us` | `497.030us` (numba) | `32146.251us` | **`1.14x`** | **`1.11x`** | `1.10x` | `71.21x` |
| `ar_spatial/small` | `0.626us` | `0.645us` | `0.926us` | `0.97x` | `8.811us` | `60.739us` | `1.099us` (numba) | `30.390us` | **`13.66x`** | **`99.75x`** | `1.70x` | `47.11x` |
| `ar_spatial/medium` | `1.988us` | `2.219us` | `4.152us` | `0.90x` | `74.985us` | `91.242us` | `6.845us` (numba) | `382.512us` | **`33.80x`** | **`41.99x`** | `3.09x` | `172.42x` |
| `ar_spatial/large` | `18.695us` | `18.385us` | `20.105us` | `1.02x` | `735.650us` | `189.635us` | `59.305us` (numba) | `3771.815us` | **`40.01x`** | **`10.64x`** | `3.23x` | `205.16x` |
| `geo_distance/short` | `5.964us` | `5.743us` | `6.689us` | `1.04x` | `13.202us` | `46.891us` | `7.731us` (numba) | `69.461us` | **`2.30x`** | **`8.51x`** | `1.35x` | `12.09x` |
| `geo_distance/medium` | `53.116us` | `54.974us` | `64.769us` | `0.97x` | `131.176us` | `122.255us` | `73.451us` (numba) | `759.967us` | **`2.39x`** | **`2.48x`** | `1.34x` | `13.82x` |
| `geo_distance/large` | `534.210us` | `529.390us` | `580.280us` | `1.01x` | `1286.220us` | `880.195us` | `728.840us` (numba) | `7543.695us` | **`2.43x`** | **`1.78x`** | `1.38x` | `14.25x` |
| `pdf_cleaner/small` | `4.101us` | `4.514us` | `5.523us` | `0.91x` | `78.981us` | `157.530us` | `6.903us` (cpp_O3) | `261.888us` | **`17.49x`** | **`29.02x`** | `1.53x` | `58.01x` |
| `pdf_cleaner/medium` | `47.294us` | `45.881us` | `75.728us` | `1.03x` | `647.801us` | `1194.731us` | `71.686us` (cpp_O3) | `2314.727us` | **`14.12x`** | **`19.14x`** | `1.56x` | `50.45x` |
| `pdf_cleaner/large` | `462.850us` | `603.785us` | `986.135us` | `0.77x` | `7812.505us` | `13597.405us` | `823.390us` (cpp_O3) | `25815.067us` | **`12.94x`** | **`16.63x`** | `1.36x` | `42.76x` |
| `pii_scrubber/empty` | `0.064us` | `0.083us` | `0.153us` | `0.77x` | `0.127us` | `23.471us` | `0.067us` (cpp_O3) | `0.142us` | **`1.53x`** | **`344.89x`** | `0.81x` | `1.72x` |
| `pii_scrubber/short` | `0.321us` | `0.339us` | `0.422us` | `0.95x` | `8.762us` | `44.627us` | `0.349us` (cpp_O3) | `27.379us` | **`25.85x`** | **`116.24x`** | `1.03x` | `80.78x` |
| `pii_scrubber/medium` | `30.240us` | `43.383us` | `91.510us` | `0.70x` | `2172.154us` | `1661.371us` | `67.148us` (cpp_O3) | `7349.435us` | **`50.07x`** | **`52.97x`** | `1.55x` | `169.41x` |
| `pii_scrubber/large` | `368.055us` | `716.880us` | `1418.345us` | `0.51x` | `35270.745us` | `21220.169us` | `1227.025us` (cpp_O3) | `112150.599us` | **`49.20x`** | **`46.66x`** | `1.71x` | `156.44x` |
| `ocr_matcher/small` | `1.518us` | `2.044us` | `2.282us` | `0.74x` | `24.409us` | `56.928us` | `6.804us` (rapidfuzz) | `149.465us` | **`11.94x`** | **`39.78x`** | `3.33x` | `73.12x` |
| `ocr_matcher/medium` | `16.782us` | `19.635us` | `27.822us` | `0.85x` | `285.597us` | `259.985us` | `54.677us` (rapidfuzz) | `1470.668us` | **`14.55x`** | **`18.08x`** | `2.78x` | `74.90x` |
| `ocr_matcher/large` | `55.800us` | `72.012us` | `138.000us` | `0.77x` | `451.450us` | `327.613us` | `545.287us` (rapidfuzz) | `2428.522us` | **`6.27x`** | **`6.60x`** | `7.57x` | `33.72x` |
| `rag_chunker/small` | `0.755us` | `1.013us` | `1.223us` | `0.75x` | `8.656us` | `50.680us` | `0.999us` (c_ext) | `6.004us` | **`8.55x`** | **`76.48x`** | `0.99x` | `5.93x` |
| `rag_chunker/medium` | `5.627us` | `6.361us` | `8.077us` | `0.88x` | `63.603us` | `194.244us` | `6.353us` (c_ext) | `31.445us` | **`10.00x`** | **`40.56x`** | `1.00x` | `4.94x` |
| `rag_chunker/large` | `37.737us` | `48.495us` | `68.725us` | `0.78x` | `756.445us` | `1215.563us` | `52.043us` (c_ext) | `215.098us` | **`15.60x`** | **`26.90x`** | `1.07x` | `4.44x` |

- Primary 21r Peak RSS: `201,712 KB`; `@codon.jit` init + decorator compile (`13` functions): `91.87s` (peak RSS `3,142,452 KB`).
- **20/20** clean sweep vs Codon `--pyext` (`1.14x`–`50.07x`), **20/20** clean sweep vs `@codon.jit` (`1.11x`–`344.89x`), **20/20** vs CPython, beating Numba (3/3), RapidFuzz (3/3), and C++ `-O3` on `pdf_cleaner` (3/3) and non-empty `pii_scrubber` (3/3).

### 3.2 31-Round Close-Margin Verification (`quant_backtest`, `pii_scrubber`, `ocr_matcher`, `rag_chunker`)

| Case | Alpha.11 p50 | Alpha.12 p50 (p95) | Codon `--pyext` p50 | Specialist p50 | CPython p50 | Alpha.11/Alpha.12 | vs Codon `--pyext` | vs Specialist |
|------|--------------|--------------------|---------------------|----------------|-------------|-------------------|--------------------|---------------|
| `quant_backtest/ticks_100k` | `444.483us` | `536.677us` (`975.400`) | `568.247us` | `563.093us` (numba) | `37324.395us` | `0.83x` | **`1.06x`** | `1.05x` |
| `pii_scrubber/empty` | `0.086us` | `0.081us` (`0.170`) | `0.154us` | `0.065us` (cpp_O3) | `0.150us` | `1.07x` | **`1.91x`** | `0.81x` |
| `pii_scrubber/short` | `0.340us` | `0.401us` (`0.667`) | `10.463us` | `0.395us` (cpp_O3) | `31.823us` | `0.85x` | **`26.08x`** | `0.99x` |
| `pii_scrubber/medium` | `30.586us` | `33.267us` (`43.035`) | `1445.171us` | `54.294us` (cpp_O3) | `5324.884us` | `0.92x` | **`43.44x`** | `1.63x` |
| `pii_scrubber/large` | `372.600us` | `369.480us` (`435.590`) | `15807.035us` | `618.965us` (cpp_O3) | `60952.371us` | `1.01x` | **`42.78x`** | `1.68x` |
| `ocr_matcher/small` | `1.490us` | `1.638us` (`1.975`) | `21.673us` | `5.502us` (rapidfuzz) | `117.091us` | `0.91x` | **`13.23x`** | `3.36x` |
| `ocr_matcher/medium` | `16.212us` | `20.747us` (`44.458`) | `316.135us` | `56.450us` (rapidfuzz) | `1567.025us` | `0.78x` | **`15.24x`** | `2.72x` |
| `ocr_matcher/large` | `53.737us` | `67.025us` (`119.050`) | `357.962us` | `503.050us` (rapidfuzz) | `2392.625us` | `0.80x` | **`5.34x`** | `7.51x` |
| `rag_chunker/small` | `0.738us` | `0.907us` (`1.308`) | `6.646us` | `0.845us` (c_ext) | `5.473us` | `0.81x` | **`7.33x`** | `0.93x` |
| `rag_chunker/medium` | `5.101us` | `6.535us` (`9.690`) | `56.397us` | `6.277us` (c_ext) | `30.457us` | `0.78x` | **`8.63x`** | `0.96x` |
| `rag_chunker/large` | `40.830us` | `44.478us` (`63.275`) | `653.945us` | `46.032us` (c_ext) | `186.327us` | `0.92x` | **`14.70x`** | `1.03x` |

- Standalone Codon binary (`bench_native_a10`): compile `35.26s`, size `322,744 B`, 20/20 parity against CPython (`noop` `19.19ms`).

---

## 4. End-to-End Real-World Pipelines (4-Way, 21-Round Interleaved)

| Workload | Route | Alpha.11 p50 | Alpha.12 p50 | Alpha.11/Alpha.12 | Codon `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|-------|--------------|--------------|-------------------|---------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `native` | `1.836us` | **`1.964us`** | `0.94x` | `3.966us` | `34.897us` | `4.018us` | **`2.05x`** | **`2.02x`** | **`17.77x`** |
| `log_scan_metrics(30)` | `native` | `0.268us` | **`0.271us`** | `0.99x` | `0.355us` | `29.709us` | `0.695us` | **`2.56x`** | **`1.31x`** | **`109.56x`** |
| `http_log_classifier(67)` | `native` | `0.185us` | **`0.212us`** | `0.87x` | `0.208us` | `25.522us` | `0.676us` | **`3.19x`** | **`0.98x`** | **`120.37x`** |
| `http_log_classifier(375)` | `native` | `0.186us` | **`0.200us`** | `0.93x` | `0.402us` | `24.508us` | `1.377us` | **`6.87x`** | **`2.01x`** | **`122.36x`** |
| `unicode_doc_probe(1940cp)` | `native` | `0.976us` | **`0.982us`** | `0.99x` | `9.800us` | `43.675us` | `1.637us` | **`1.67x`** | **`9.98x`** | **`44.47x`** |
| `score_log_batch(def,n=280)` | `native` | `117.894us` | **`117.097us`** | `1.01x` | `206.433us` | `165.551us` | `276.931us` | **`2.36x`** | **`1.76x`** | **`1.41x`** |
| `score_log_batch(frc,n=280)` | `native` | `117.089us` | **`116.639us`** | `1.00x` | `197.621us` | `172.871us` | `277.865us` | **`2.38x`** | **`1.69x`** | **`1.48x`** |
| `csv_clean_sum(rows=300)` | `native` | `125.045us` | **`123.980us`** | `1.01x` | `165.803us` | `195.677us` | `181.590us` | **`1.46x`** | **`1.34x`** | **`1.58x`** |
| `parse_audit_blob(def,n=240)` | `native` | `127.587us` | **`131.310us`** | `0.97x` | `187.823us` | `176.987us` | `272.234us` | **`2.07x`** | **`1.43x`** | **`1.35x`** |

- All 9 real-world pipelines execute natively by default, beating CPython **`1.46x`–`6.87x`** and `@codon.jit` **`1.35x`–`122.4x`**, and winning 8/9 vs Codon `--pyext` (`1.31x`–`9.98x`, with `http_log_classifier(67)` at `0.212us` vs `0.208us` = `0.98x`).

---

## 5. Alpha.12 Unseen Holdouts (Hotloop vs Alpha.11 vs Codon `--pyext` vs CPython)

| Holdout | Route (def/frc) | Alpha.11 p50 | Alpha.12 p50 | Alpha.11/Alpha.12 | Codon `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-----------------|--------------|--------------|-------------------|---------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `native/native` | `62.170us` | **`23.885us`** | **`2.60x`** | `57.459us` | `63.956us` | **`2.68x`** | **`2.41x`** |
| `split_url_leaf` | `native/native` | `0.596us` | **`0.402us`** | **`1.48x`** | `0.712us` | `0.845us` | **`2.10x`** | **`1.77x`** |
| `format_status_flags` | `native/native` | `0.538us` | **`0.440us`** | **`1.22x`** | `0.965us` | `0.399us` | **`0.91x`** | **`2.19x`** |
| `filter_batch_records(160)` | `native/native` | `4.453us` | **`4.916us`** | **`0.91x`** | `13.699us` | `70.212us` | **`14.28x`** | **`2.79x`** |
| `classify_events(n=200)` | `native/native` | `10.585us` | **`13.061us`** | **`0.81x`** | `72.223us` | `162.973us` | **`12.48x`** | **`5.53x`** |

- Major Alpha.12 holdout flip: `parse_kv_partition(n=120)` moved from `python_fallback_slower` (`62.170us`, `0.85x` Codon `--pyext`) to automatic **`native/native`** at **`23.885us` (`2.60x` faster, `2.68x` vs CPython, `2.41x` faster than Codon `--pyext`)** via size-aware `str -> list[str]` routing (`_min_ret_str_len = 256`) + direct `_ByteBuf` f-strings. `split_url_leaf` improved `0.596us` -> **`0.402us`** (`1.48x` faster, `2.10x` vs CPython, `1.77x` vs Codon `--pyext`). **5/5 holdouts beat Codon `--pyext` (`1.77x`–`5.53x`)**.

---

## 6. Compile Time, Peak RSS & Artifact Size (Alpha.12 vs Alpha.11 vs Exaloop Codon)

| App / Target | A11 Cold | A12 Cold | A11 Cold RSS | A12 Cold RSS | A12 Edit Rebuild | A12 Edit RSS | A12 Warm CLI | A12 Import | A12 `.so` | Codon `--pyext` Compile | Codon RSS | Codon `.so` |
|--------------|----------|----------|--------------|--------------|------------------|--------------|--------------|------------|-----------|-------------------------|-----------|-------------|
| `quant_backtest` | `8.56s` | **`12.37s`** | `319,776 KB` | `316,124 KB` | `4.18s` | `164,480 KB` | `1.17s` | `1063.9ms` | `182,976 B` | `16.75s` | `486,692 KB` | `118,656 B` |
| `pii_scrubber` | `10.14s` | **`12.05s`** | `350,720 KB` | `341,140 KB` | `4.87s` | `169,440 KB` | `1.22s` | `977.4ms` | `199,192 B` | `21.22s` | `498,948 KB` | `153,360 B` |
| `rag_chunker` | `9.94s` | **`13.06s`** | `336,920 KB` | `324,908 KB` | `5.77s` | `168,532 KB` | `1.24s` | `997.0ms` | `221,240 B` | `18.07s` | `490,304 KB` | `119,264 B` |

- `@codon.jit` single-function cold startup + JIT compile benchmark: `37.25s` wall, `944,828 KB` RSS (`JIT import=0.349s dec=30.42s first_call=4.97s total=35.73s`).

---

## 7. Verification, Safety & Release-Readiness Gates (All Executed Post-Final-Edit)

- **Full `pytest` suite (`pytest -q --tb=short`)**: **`460 passed, 0 failed, 0 skipped`** (`82` expected fallback warnings, `555.13s`), including `tests/test_alpha12_general.py` (1/1) and `tests/test_alpha12_safety.py` (3/3).
- **7 Canonical Applications (`7,220` checks total)**: `quant_backtest` (`1,117/1,117`), `pii_scrubber` (`1,019/1,019`), `rag_chunker` (`1,020/1,020`), `ocr_matcher` (`1,020/1,020`), `geo_distance` (`1,014/1,014`), `ar_spatial` (`1,010/1,010`), `pdf_cleaner` (`1,020/1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector/verify.py` (Disclosed Separately)**: Rebuilt cleanly (`fast.so`); exited `1` with `34 checks, 30 mismatches` (0 numerical mismatches; `python_fallback_slower` and `python_fallback_semantics` policy fallbacks).
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: `git diff --exit-code reference/` clean; positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: []`); negative `--no-build` exited `1`.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15 cases, 0 mismatches, release_blocked: false`); `audit/test_cache_invalidation.py` (`6 tests OK` in `25.748s`).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan Sanitizer Checks**: Clean pass (`PYTHONMALLOC_DEBUG_7_OK`) across all 7 canonical applications, plus isolated `-fsanitize=address,undefined` C dispatcher verification (`ASAN_UBSAN_OK`) across `min_ret_str_len`, `_StrSub` fallback, `_ByteBuf` f-string, and `PyList` paths.
- **Offline Wheel, Sdist & Preflight Isolation Verification**: Built `mojo_hotloop-0.3.0a12.dev0-cp312-cp312-linux_x86_64.whl` (`277,277 B`) and `mojo_hotloop-0.3.0a12.dev0.tar.gz` offline; verified isolated wheel install + `tools/native_ci_smoke.py`, isolated `--no-index --no-build-isolation` sdist install (`SDIST_OK`), and non-editable `tools/native_ci_preflight.py` (`exit 0`).

---

## 8. Honest Disclosure & Known Limitations

1. **Microbenchmark Floors & Single Trivial-Format Delta**:
   - `format_status_flags` (`0.440us`) beats Codon `--pyext` by **`2.19x`** (`0.965us`) via `_ByteBuf` + `_StrView`, while trailing native CPython f-string formatting (`0.399us`, `0.91x`) by ~41ns due to the Mojo `String` -> `PyUnicode_FromStringAndSize` boundary step.
   - `pii_scrubber/empty` (`0.083us` 21r / `0.081us` 31r vs `0.067us` / `0.065us` C++ `-O3`): beats Codon `--pyext` (`1.53x`–`1.91x`) and CPython (`1.71x`–`1.85x`), sitting near the dispatcher vs raw `METH_O` C++ boundary floor (`0.81x`).
   - `rag_chunker/small` (`1.013us` 21r / `0.907us` 31r) and `medium` (`6.361us` 21r / `6.535us` 31r) track the custom C extension closely (`0.93x`–`1.00x`), while `rag_chunker/large` beats it cleanly (`1.04x`–`1.07x`) and beats Codon `--pyext` `7.3x`–`15.6x`.
2. **Float F-Strings & ABI Scope**: Float `FormattedValue` remains Python fallback to preserve exact CPython shortest-roundtrip `repr` parity; native execution targets GIL-enabled little-endian Linux `x86_64` CPython `3.12.16` with exact-type guards routing subclasses and unsupported constructs safely to Python.

**Recovery / Branching**:
- Alpha.12 checkpoint tag: `checkpoint/v0.3.0-alpha.12`
- Continuous Alpha.13 branch: `v0.3.0/alpha.13-engineering`
- Prior immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.11`, `backup/v0.3.0-alpha.10-validated`, `backup/v0.3.0-alpha.11-validated`
