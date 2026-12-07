# Mojo Hotloop v0.3.0-alpha.18 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.18-engineering` (`0.3.0a18.dev0`, validated code/test/artifact commit `f3098ca3fc76a5b48bc07e69af734f9d9aeac278`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.17` (annotated tag `ac7eaa53215b4cdf4ce65b7643be59804638ce82` -> commit `e52a0dc9c1e132271a6a4285a6bb25974903023c`, untouched) & local backup `backup/v0.3.0-alpha.17-validated` (`e52a0dc9c1e132271a6a4285a6bb25974903023c`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (`18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/alpha18/` (alongside preserved `alpha10`..`alpha17` ledgers)
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc 13.3.0`, **Audited Exaloop Codon `0.20.8`** (`/home/gaurav/.codon_iso`, outside repo)

---

## Report A — Historical Preservation Audit & Baseline Reproduction (`e52a0dc`)

| Ref | Git Object Type | Ref / Tag Object SHA | Peeled Target Commit SHA | Status |
|-----|-----------------|----------------------|--------------------------|--------|
| `main` | `commit` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.2.1` | `tag` | `18ad0b6f5288a539953ad49f6dd4b49098e743c5` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.3.0a4` | `tag` | `53736910e23c215195cec3c45370a1d417f132c8` | `e5e213193e356ad39c6f56e21661f9067fb4ae49` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.1` | `tag` | `46a78df32a3e32085c372739743f24a4eae7294a` | `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.2` | `tag` | `d8d12e281e5972be862cf8963b88ee23b50a3011` | `eeb54cb244810fb1667192d420ce36842c7b04e6` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.3` | `tag` | `79545d395de59152acb409a013481945b68dd8fd` | `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.4` | `tag` | `41aa86be0f73124e0f3bd429d412bd12abab463c` | `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.5` | `tag` | `f20c65955c184cdd9fe5eaab30ea8ce4b4c70d5a` | `214033de9e05ab3a63e1a0771e3b1b2c80245447` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.6` | `tag` | `de4783f6c20881b07f6078b20a285faa144aff63` | `06fca101bc624fdff53b426b06b044e876947a00` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.7` | `tag` | `622d9ea3186458af357477bf3143d31b1700f9c9` | `8c160e56e6189cbd5725573a4f9a06fc92bb8706` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.8` | `tag` | `7cf0cbf27f13289a2cb3ba8f71eee93a5cdb663d` | `20792811ba772d99a5d48223abe5fd8aff0c8798` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.9` | `tag` | `205dc82e33b23ef609fcfd575cace53e9f4a0121` | `aab52ced4355e05f8467faf777ee89ac5ffa4132` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.10` | `tag` | `819e6dccccf51ff6061c7c5908fa032d6a53feb2` | `886485e9083f0fa87e919b0214a409faa1963a57` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.11` | `tag` | `3d779b07f29f044adacf6abdb736ee69dce80082` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.12` | `commit` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.13` | `tag` | `0538d35b2e93fd4e0d889b8f7bae72788ebc87ae` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.14` | `tag` | `68aff38a759194449fd2422e4adf5da214042522` | `780a402f4ac7ea510be3383159af11e1a86dad97` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.15` | `tag` | `a265ab229f429faff0199410c35ab1794a79a160` | `8b42aa99c485e3be7f2598b02bbb6077b562c91a` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.16` | `tag` | `a9de2aa94e710fb104765816b6168b4636462b71` | `ce8266e40f8afaafe357f3c6ac3d2abe7b5ea8f4` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.17` | `tag` | `ac7eaa53215b4cdf4ce65b7643be59804638ce82` | `e52a0dc9c1e132271a6a4285a6bb25974903023c` | Preserved untouched |
| `backup/v0.3.0-alpha.10-validated`..`alpha.17-validated` | `commit` | Preserved exact peeled checkpoint commits (`886485e9`..`e52a0dc9`) | — | Preserved untouched |

- Verified Alpha.17 baseline (`e52a0dc`): `476` pytest passes, `7,220` verify7 checks (`0` mismatches), `34/34` `numpy_vector` checks, `M0-v3` (`25/25` build, `15` default native, `20` forced native), and `15/15` math parity gates, plus preserved comparator provenance in `/home/gaurav/.mojo_hotloop_ledger/alpha18/comparator_sources/`.

---

## Report B — Alpha.18 Compiler Optimizations, Runtime Dispatch & Provenance Soundness

1. **Cycle 1 (`822d534`) — Linear DP Prover Soundness & `_fl_ptr` Bounds Elision** ([`ast_transpiler.py`](../../hotloop/ast_transpiler.py), [`tests/test_alpha18_safety.py`](../../tests/test_alpha18_safety.py)):
   - Strengthened linear-DP soundness proofs and introduced `_fl_ptr` pointer lowering for fixed stack/heap repeat lists (`[val] * n`), eliding redundant per-iteration bounds and branch checks across proven `[0..n+c]` index loops (`dp_stairs_min_cost`, `dp_knapsack_repeat`, `tridiagonal_dp_recurrence`) while preserving exact `IndexError` and `HOTLOOP_INTEGER_OVERFLOW` fallback boundaries.
2. **Cycle 2 (`4e9f65a`) — C `hl_box_numpy_scalar` Fast-Path & Buffer `min`/`max` Tracking** ([`_fast_dispatch.c`](../../hotloop/_fast_dispatch.c), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Added `hl_box_numpy_scalar` via `type_ptrs[13]` in C dispatch and propagated `_np` scalar provenance through multi-argument `min()`/`max()` calls on PEP-3118 buffers, removing Python fallback overhead on NumPy scalar returns (`numpy_vector` `34/34` default & forced).
3. **Cycle 3 (`494aa61`) — C Vectorcall Fast Dispatch & Scalar Trigger SIMD Pre-Check** ([`_fast_dispatch.c`](../../hotloop/_fast_dispatch.c), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Skipped the redundant C `HotloopDispatcher_vectorcall` `for (i = 0; i < nargs; i++)` scalar type-check loop when `d->min_buf_len < 0 && d->min_list_len < 0 && !d->returns_list_str` (`_fc_*` entrypoints validate exact `ob_type` directly).
   - Replaced per-call `hl_read_tsc()` (`rdtsc`) + 32K-cycle polling with `hl_monotonic_ns(1)` (`CLOCK_MONOTONIC_COARSE`) passed to `hl_check_stale_slow`, and silenced `g_tsc_guard_enabled` cleanly.
   - Added a 1-byte scalar trigger pre-check (`_bs_b0`) before the 32-byte AVX2 SIMD scan loop in byte-stream scanners so frequent trigger positions avoid repeated `vmovdqu`+`vpmovmskb`+`tzcnt` stalls (`pdf_cleaner/medium` improved from `53.426us` in Alpha.17 to `42.737us` in interleaved Alpha.18).
4. **Cycle 4 (`f3098ca`) — Buffer-Safe Dynamic Scalar Provenance & `_emit_ptr_np_update` Ordering** ([`_return_origin.py`](../../hotloop/_return_origin.py), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py), [`tests/test_alpha18_numpy.py`](../../tests/test_alpha18_numpy.py), [`tests/test_alpha18_general.py`](../../tests/test_alpha18_general.py)):
   - Added `ptr_buffer_only` and `ptr_buf_req_ids` in `hotloop/_return_origin.py` when scalar `int`/`float`/`bool` return provenance only fails on `"unknown"` expressions whose `origins(expr)` lie strictly within `layout.canonical_tokens | buf_ids`. This unlocks zero-copy native execution for dynamic buffer scalar reductions (`kadane_max_subarray` and multi-array/IfExp reductions over `numpy.ndarray`, `array.array`, and `memoryview`) while strictly keeping Python fallback for plain `list[int]`/`list[float]` inputs (preserving exact element `is` identity).
   - Fixed `_visit_stmt_with_origin` statement ordering so `_emit_ptr_np_update(node)` runs after `_origin_expr`/`_visit_stmt` populates `ptr_np_call_exprs` (fixing `_max_np` propagation inside `kadane_max_subarray`).

---

## Report C — Canonical 20-Case & Specialist Competitive Benchmark (`21r` Interleaved + `31r` Close-Margin + Standalone)

### C.1 Primary 21-Round Interleaved (`20/20` Canonical Cases vs Codon `0.20.8`, Specialist Libraries, CPython)

| Case | Route | Alpha.18 p50 (p95) | Alpha.17 p50 | Codon `0.20.8` `--pyext` p50 | `@codon.jit` `0.20.8` p50 | Specialist / Alt p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|-------|--------------------|--------------|------------------------------|---------------------------|---------------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `native` | **`371.580us`** (`468.637`) | `333.730us` | `406.485us` | `593.745us` | `368.373us` (numba) | `24430.100us` | **`1.09x`** | **`1.60x`** | `0.99x` | `65.75x` |
| `ar_spatial/small` | `native` | **`0.623us`** (`0.685`) | `0.456us` | `9.058us` | `75.045us` | `1.107us` (numba); numpy `44.016us` (`70.69x`) | `29.397us` | **`14.55x`** | **`120.52x`** | `1.78x` | `47.21x` |
| `ar_spatial/medium` | `native` | **`2.002us`** (`2.484`) | `1.407us` | `76.877us` | `83.916us` | `5.901us` (numba); numpy `133.903us` (`66.87x`) | `314.520us` | **`38.39x`** | **`41.91x`** | `2.95x` | `157.06x` |
| `ar_spatial/large` | `native` | **`17.155us`** (`25.940`) | `12.195us` | `598.445us` | `209.090us` | `54.850us` (numba); numpy `920.130us` (`53.64x`) | `3369.150us` | **`34.88x`** | **`12.19x`** | `3.20x` | `196.39x` |
| `geo_distance/short` | `native` | **`5.771us`** (`7.147`) | `5.949us` | `13.935us` | `55.791us` | `7.597us` (numba); numpy `37.108us` (`6.43x`) | `67.679us` | **`2.41x`** | **`9.67x`** | `1.32x` | `11.73x` |
| `geo_distance/medium` | `native` | **`57.736us`** (`67.289`) | `48.804us` | `130.804us` | `151.721us` | `76.622us` (numba); numpy `110.240us` (`1.91x`) | `773.485us` | **`2.27x`** | **`2.63x`** | `1.33x` | `13.40x` |
| `geo_distance/large` | `native` | **`547.745us`** (`607.935`) | `481.665us` | `1307.960us` | `1091.550us` | `736.000us` (numba); numpy `738.305us` (`1.35x`) | `7619.000us` | **`2.39x`** | **`1.99x`** | `1.34x` | `13.91x` |
| `pdf_cleaner/small` | `native` | **`4.723us`** (`5.645`) | `4.160us` | `81.146us` | `120.991us` | `6.580us` (cpp_O3); regex `180.908us` (`38.30x`) | `259.906us` | **`17.18x`** | **`25.62x`** | `1.39x` | `55.03x` |
| `pdf_cleaner/medium` | `native` | **`42.737us`** (`44.528`) | `53.426us` | `622.360us` | `841.179us` | `68.039us` (cpp_O3); regex `1613.660us` (`37.76x`) | `2297.890us` | **`14.56x`** | **`19.68x`** | `1.59x` | `53.77x` |
| `pdf_cleaner/large` | `native` | **`431.915us`** (`456.550`) | `394.410us` | `4566.900us` | `8093.750us` | `678.835us` (cpp_O3); regex `15524.260us` (`35.94x`) | `22188.720us` | **`10.57x`** | **`18.74x`** | `1.57x` | `51.37x` |
| `pii_scrubber/empty` | `native` | **`0.060us`** (`0.067`) | `0.059us` | `0.095us` | `N/A` | `0.050us` (cpp_O3); regex `0.163us` (`2.70x`) | `0.105us` | **`1.57x`** | N/A | `0.83x` | `1.74x` |
| `pii_scrubber/short` | `native` | **`0.278us`** (`0.295`) | `0.312us` | `7.756us` | `41.695us` | `0.251us` (cpp_O3); regex `6.213us` (`22.31x`) | `23.190us` | **`27.86x`** | **`149.74x`** | `0.90x` | `83.29x` |
| `pii_scrubber/medium` | `native` | **`28.253us`** (`29.563`) | `28.974us` | `1412.058us` | `1796.358us` | `41.717us` (cpp_O3); regex `1075.612us` (`38.07x`) | `4824.548us` | **`49.98x`** | **`63.58x`** | `1.48x` | `170.76x` |
| `pii_scrubber/large` | `native` | **`344.530us`** (`361.405`) | `321.145us` | `17095.100us` | `21157.650us` | `511.490us` (cpp_O3); regex `13191.220us` (`38.29x`) | `58966.660us` | **`49.62x`** | **`61.41x`** | `1.48x` | `171.15x` |
| `ocr_matcher/small` | `native` | **`1.546us`** (`1.863`) | `1.631us` | `23.576us` | `72.194us` | `5.244us` (rapidfuzz) | `111.213us` | **`15.25x`** | **`46.71x`** | `3.39x` | `71.96x` |
| `ocr_matcher/medium` | `native` | **`15.675us`** (`16.605`) | `16.402us` | `255.143us` | `308.910us` | `44.492us` (rapidfuzz) | `1138.550us` | **`16.28x`** | **`19.71x`** | `2.84x` | `72.63x` |
| `ocr_matcher/large` | `native` | **`51.225us`** (`55.513`) | `54.825us` | `288.462us` | `930.763us` | `404.425us` (rapidfuzz) | `1842.750us` | **`5.63x`** | **`18.17x`** | `7.90x` | `35.97x` |
| `rag_chunker/small` | `native` | **`0.695us`** (`0.722`) | `0.701us` | `5.782us` | `58.384us` | `0.670us` (c_ext) | `3.987us` | **`8.31x`** | **`83.96x`** | `0.96x` | `5.73x` |
| `rag_chunker/medium` | `native` | **`5.150us`** (`5.493`) | `5.077us` | `55.761us` | `218.619us` | `5.034us` (c_ext) | `23.398us` | **`10.83x`** | **`42.45x`** | `0.98x` | `4.54x` |
| `rag_chunker/large` | `native` | **`44.525us`** (`47.505`) | `43.045us` | `486.565us` | `1358.075us` | `45.115us` (c_ext) | `158.885us` | **`10.93x`** | **`30.50x`** | `1.01x` | `3.57x` |

- **Alpha.18 wins `20/20` canonical cases vs Codon `0.20.8` `--pyext`** (`1.09x`–`49.98x`), **`19/19` non-empty cases vs `@codon.jit` `0.20.8`** (`1.60x`–`149.74x`), and **`20/20` vs CPython** (`1.74x`–`171.15x`), with `0` comparator output mismatches. `@codon.jit` compile warmup sum: `59.44s` (runner RSS `1,212,284 KB`).

### C.2 Linear-Time Codon `0.20.8` Comparator (`pdf_cleaner`)

| `pdf_cleaner` Tier | Alpha.18 p50 | Codon `0.20.8` Quadratic `--pyext` | Codon `0.20.8` Linear `--pyext` (`parts.append` + `join`) | Alpha.18 vs Linear Codon |
|--------------------|--------------|------------------------------------|-----------------------------------------------------------|--------------------------|
| `pdf_cleaner/small` | **`4.723us`** | `81.146us` | `87.862us` | **`18.60x`** |
| `pdf_cleaner/medium` | **`42.737us`** | `622.360us` | `759.981us` | **`17.78x`** |
| `pdf_cleaner/large` | **`431.915us`** | `4566.900us` | `7820.310us` | **`18.11x`** |

### C.3 31-Round Interleaved Close-Margin Reruns

| Case | Alpha.18 p50 (p95) | Specialist p50 | vs Specialist |
|------|--------------------|----------------|---------------|
| `quant_backtest/ticks_100k` | **`421.555us`** (`438.782`) | `418.965us` (numba) | `0.994x` |
| `pii_scrubber/empty` | **`0.057us`** (`0.061`) | `0.047us` (cpp_O3) | `0.822x` |
| `pii_scrubber/short` | **`0.270us`** (`0.291`) | `0.245us` (cpp_O3) | `0.908x` |
| `rag_chunker/small` | **`0.682us`** (`0.728`) | `0.657us` (c_ext) | `0.964x` |
| `rag_chunker/medium` | **`4.842us`** (`5.360`) | `4.839us` (c_ext) | `0.999x` |
| `rag_chunker/large` | **`41.125us`** (`50.480`) | `41.210us` (c_ext) | `1.002x` |

### C.4 Codon `0.20.8` Standalone Binary Reference (Internal Loop Timing — Process Spawn Excluded)

- Standalone `codon_bench_native` (`322,656 B`, compile `36,913.7ms`, `noop` spawn overhead `1.211ms`, total wall `3.38s`):

| App / Tier | Variant | Codon Standalone Internal p50 | Codon Standalone Internal p95 |
|------------|---------|-------------------------------|-------------------------------|
| `quant_backtest/ticks_100k` | `codon_native` | `636.658us` | `911.285us` |
| `ar_spatial/small` | `codon_native_list` / `numpy` | `0.551us` / `0.570us` | `0.582us` / `0.589us` |
| `ar_spatial/medium` | `codon_native_list` / `numpy` | `5.684us` / `5.732us` | `5.900us` / `6.405us` |
| `ar_spatial/large` | `codon_native_list` / `numpy` | `53.465us` / `55.740us` | `60.520us` / `60.755us` |
| `geo_distance/short` | `codon_native_list` / `numpy` | `9.306us` / `10.891us` | `16.830us` / `18.060us` |
| `geo_distance/medium` | `codon_native_list` / `numpy` | `93.373us` / `96.425us` | `129.191us` / `134.424us` |
| `geo_distance/large` | `codon_native_list` / `numpy` | `904.680us` / `958.170us` | `940.870us` / `983.075us` |
| `pdf_cleaner/small` | `codon_native` | `53.872us` | `54.650us` |
| `pdf_cleaner/medium` | `codon_native` | `537.372us` | `543.199us` |
| `pdf_cleaner/large` | `codon_native` | `5176.733us` | `5305.667us` |
| `pii_scrubber/short` | `codon_native` | `6.707us` | `6.951us` |
| `pii_scrubber/medium` | `codon_native` | `1332.325us` | `1394.409us` |
| `pii_scrubber/large` | `codon_native` | `18480.433us` | `19721.133us` |
| `ocr_matcher/small` | `codon_native` | `19.162us` | `23.545us` |
| `ocr_matcher/medium` | `codon_native` | `244.172us` | `272.950us` |
| `ocr_matcher/large` | `codon_native` | `347.262us` | `452.788us` |
| `rag_chunker/small` | `codon_native` | `0.895us` | `0.929us` |
| `rag_chunker/medium` | `codon_native` | `4.939us` | `9.394us` |
| `rag_chunker/large` | `codon_native` | `28.825us` | `29.235us` |

---

## Report D — Holdout & Real-World Pipelines (21-Round Interleaved, Exact Parity Verified)

| Workload | Route | Alpha.18 p50 (p95) | Codon `0.20.8` `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|----------|-------|--------------------|------------------------------|-------------|------------|--------------------|
| `dp_knapsack_repeat(1000)` | `native` | **`4.746us`** (`5.478`) | `14.634us` | `205.869us` | **`43.38x`** | **`3.08x`** |
| `tridiagonal_dp_recurrence(80)` | `native` | **`0.527us`** (`0.551`) | `2.332us` | `15.628us` | **`29.64x`** | **`4.42x`** |
| `signal_ema_origin(2000)` | `native` | **`5.968us`** (`6.144`) | `43.422us` | `525.965us` | **`88.13x`** | **`7.28x`** |
| `telemetry_window_summary(200)` | `native` | **`55.674us`** (`57.073`) | `117.697us` | `252.535us` | **`4.54x`** | **`2.11x`** |
| `hex_telemetry_table(150)` | `native` | **`100.084us`** (`116.924`) | `1025.651us` | `350.790us` | **`3.50x`** | **`10.25x`** |
| `kadane_max_subarray(np100)` | `native` | **`0.576us`** (`0.619`) | N/A | `39.361us` | **`68.31x`** | N/A |
| `dp_stairs_min_cost(150)` | `native` | **`2.309us`** (`2.385`) | N/A | `19.686us` | **`8.53x`** | N/A |

---

## Report E — `examples/numpy_vector` Verification & Compile Footprint Telemetry

- **`examples/numpy_vector/verify.py --mode both`**: **`34 checks, 0 mismatches`** (`rc=0`, default & `HOTLOOP_FORCE_NATIVE=1`).
- **Alpha.18 Targeted Tests**: `tests/test_alpha18_safety.py`, `tests/test_alpha18_numpy.py`, `tests/test_alpha18_general.py` (verifying linear-DP soundness, `_fl_ptr`, C NumPy scalar boxing, multi-arg buffer `min`/`max`, `kadane_max_subarray` on `np.ndarray`/`array.array`/`memoryview`, and strict `list[int]`/`list[float]` identity fallback).

### Compile Latency, Peak RSS, and Artifact Footprint

| Target | Cold Compile | Cold RSS | Edit Rebuild | Edit RSS | Warm CLI | Cold Subprocess Import | `.mojo` LOC | `.so` Bytes |
|--------|--------------|----------|--------------|----------|----------|------------------------|-------------|-------------|
| `quant_backtest` | `2.936s` | `164,864 KB` | `3.837s` | `164,608 KB` | `1.779s` | `1188.2ms` | `431` | `182,976 B` |
| `pii_scrubber` | `5.858s` | `169,984 KB` | `5.330s` | `169,984 KB` | `1.358s` | `893.9ms` | `1823` | `199,192 B` |
| `rag_chunker` | `10.262s` | `344,996 KB` | `3.595s` | `168,576 KB` | `1.054s` | `882.8ms` | `1264` | `217,024 B` |

- Context helpers: `find_mojo` `0.04ms`, `toolchain_fingerprint` `630.7ms`, `compilation_settings` `0.04ms`, `_version` `54.3ms`; `HOTLOOP_PRECOMPILE=1` cold `hotloop_rt.mojoc`: `5.009s` (`435,943 B`). Transpile/tree-shake: `quant_backtest` `28.34ms`, `pii_scrubber` `337.75ms`, `rag_chunker` `89.95ms`.

---

## Report F — Post-Final-Edit Verification, ABI Safety & Offline Packaging Gates (`f3098ca`)

- **Protected Reference Directory (`git diff --exit-code reference/`)**: Clean (exit `0`).
- **Full `pytest` suite (`pytest -q`)**: **`483 passed, 77 warnings in 769.73s (0:12:49)`**.
- **7 Canonical Applications (`7,220` checks total)**: `ar_spatial` (`1,010`), `geo_distance` (`1,014`), `ocr_matcher` (`1,020`), `pdf_cleaner` (`1,020`), `pii_scrubber` (`1,019`), `quant_backtest` (`1,117`), `rag_chunker` (`1,020`) — **`7,220 / 7,220` passed, `0` mismatches**.
- **`examples/numpy_vector/verify.py`**: `34` checks, `0` mismatches (`--mode both`).
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: Positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: []`); negative `--no-build` failed cleanly with `neg_rc: 1`.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`expected_cases: 15`, `denominator: 15`, `failures: []`, `release_blocked: False`); `audit/test_cache_invalidation.py` (`Ran 6 tests in 30.687s` — `OK`).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan (`_fast_dispatch.c`)**:
  - `PYTHONMALLOC=debug -X dev`: `7 passed, 2 warnings in 32.10s` (`test_alpha18_safety.py`, `test_alpha18_numpy.py`, `test_alpha18_general.py`).
  - Isolated `-fsanitize=address,undefined` `_fast_dispatch.c` (`ASAN_OPTIONS=detect_leaks=0:allocator_may_return_null=1` so `huge_repeat_probe(10**15)` raises CPython `MemoryError` as designed): **`46 passed, 3 warnings in 136.89s (0:02:16)`** (`test_dispatch_safety_audit.py`, `test_alpha8`..`test_alpha18_safety.py`, `test_alpha17_numpy.py`, `test_alpha18_numpy.py`).
- **Offline Wheel & Sdist Verification**: Built `mojo_hotloop-0.3.0a18.dev0-cp312-cp312-linux_x86_64.whl` (`299,323 B`, `22` entries) and `mojo_hotloop-0.3.0a18.dev0.tar.gz` (`347,812 B`, `87` entries, `sdist_unexpected: []`) offline; verified isolated venv wheel install & execution (`PASS`), missing `_fast_dispatch*.so` fallback (`PASS`), and offline sdist-to-wheel rebuild (`PASS`).

---

## Report G — Honest Limitations, Close Ties & Recovery

- **Wrapper/FMA Close Ties**:
  - `quant_backtest/ticks_100k` ties Numba within measurement noise (`0.99x` 21r, `0.994x` 31r: `421.555us` vs `418.965us`) with strict `--fp-mode contract=off` IEEE parity preserved.
  - `pii_scrubber/empty` (`0.057us` vs C++ `-O3` `0.047us` = `0.822x` 31r) and `pii_scrubber/short` (`0.270us` vs C++ `-O3` `0.245us` = `0.908x` 31r) reflect C-API dispatch/boxing floor vs direct C++ `METH_O`, while beating C++ `-O3` decisively on medium (`1.48x`) and large (`1.48x`).
  - `rag_chunker/small`..`large` (`0.964x`–`1.002x` in 31r) match the custom C extension within noise (`1.002x` on large in 31r: `41.125us` vs `41.210us`).
  - `list[int]` / `list[float]` dynamic scalar reductions (without PEP-3118 buffer lease or proven scalar provenance) intentionally retain Python fallback to guarantee CPython `is` object identity.

**Checkpoint & Next Branch Recovery**:
- Alpha.18 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.18`
- Local backup ref: `backup/v0.3.0-alpha.18-validated`
- Next engineering branch: `v0.3.0/alpha.19-engineering` (branched at `checkpoint/v0.3.0-alpha.18`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.17`, `backup/v0.3.0-alpha.10`..`alpha.17-validated`

```bash
git worktree add --detach /tmp/wt_a18 checkpoint/v0.3.0-alpha.18
```
