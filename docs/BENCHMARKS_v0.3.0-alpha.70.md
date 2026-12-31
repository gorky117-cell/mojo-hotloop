# Mojo Hotloop `v0.3.0a70` — Verified Benchmark Report

Machine-readable companion: [benchmarks/evidence/v0.3.0a70_summary.json](../benchmarks/evidence/v0.3.0a70_summary.json).

> **Provenance note:** All numbers below were collected on validated Alpha.70 engineering commit `e628728f367ec5eb9894602c5c80516e1bb3c1fc` (identical `hotloop/` and `examples/` implementation to `v0.3.0a70`; see source-tree diff report). Timing and `tracemalloc` runs were strictly separated.

---

## 1. Environment & Methodology

- **Host:** Linux x86-64 (WSL2 Ubuntu, `6.6.87.2-microsoft-standard-WSL2`, glibc 2.39)
- **CPU:** `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (8 logical CPUs; observed 1.8 GHz under sustained laptop thermal load)
- **Runtime:** CPython `3.12.16` (GIL-enabled), NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, g++ `13.3.0`, Cython `3.3.2` (isolated venv)
- **Mojo:** `Mojo 1.2.0 (2016d0cd)`, flags `["-O3", "--fp-mode", "contract=off"]`
- **Rounds:** 21 timed rounds per canonical case after warmup (reporting median p50 µs); 15 interleaved ABAB rounds per Cython workload (1,000-rep bootstrap 95% CI on `cython/hotloop` ratio).
- **Execution backend:** All 20 canonical cases executed on `native` backend.
- **Uninstalled Mojo competitors:** `MojoJojo`, `MojoSub`, `Py2Mojo`, `Py2Many` are **not installed** (`NOT_EXECUTED`).

---

## 2. Competitive Summary (20 Canonical Cases)

| Comparison | Raw Median Wins | Notes |
|---|---|---|
| vs CPython | **20/20** | All 7 apps across all sizes |
| vs Codon Python extension (`codon_pyext`) | **20/20** | Up from `19/20` in Alpha.69 |
| vs Codon JIT (`@codon.jit`, Python-facing) | **19/20** | Only loss: `quant_backtest/ticks_100k` |
| vs strongest tested Python-facing alternative | **18/20** | Up from `17/20` in Alpha.69 |
| vs strongest in-process venv alternative | **18/20** | Same 2 remaining losses |
| vs Cython 3.3.2 (20-workload interleaved) | **18/20 raw**, **16/20 CI95-supported** | Build time: `34.97s` Hotloop (warm `rt_mojoc`) vs `30.17s` Cython |

---

## 3. Complete 20-Case Canonical Matrix (p50 µs)

| Case | Hotloop (µs) | CPython (µs) | Codon pyext (µs) | Codon JIT (µs) | Fastest Python-Facing (µs) | Ratio (best/HL) | Raw Result |
|---|---:|---:|---:|---:|---|---:|---|
| `quant_backtest/ticks_100k` | `614.755` | `38762.82` | `646.30` | `474.85` | `codon_jit_21r` (`474.848`) | `0.772×` | LOSS |
| `ar_spatial/small` | `0.709` | `31.79` | `9.98` | `76.91` | `numba_21r` (`1.224`) | `1.727×` | WIN |
| `ar_spatial/medium` | `2.495` | `398.98` | `98.96` | `76.41` | `numba_21r` (`7.162`) | `2.871×` | WIN |
| `ar_spatial/large` | `20.345` | `4040.75` | `835.53` | `161.84` | `numba_21r` (`65.395`) | `3.214×` | WIN |
| `geo_distance/short` | `2.635` | `73.49` | `15.46` | `67.42` | `numba_21r` (`7.943`) | `3.014×` | WIN |
| `geo_distance/medium` | `20.977` | `752.49` | `124.95` | `289.22` | `numba_21r` (`73.732`) | `3.515×` | WIN |
| `geo_distance/large` | `202.335` | `7633.70` | `1185.78` | `1152.71` | `numpy_21r` (`719.770`) | `3.557×` | WIN |
| `pdf_cleaner/small` | `3.440` | `253.96` | `89.23` | `120.14` | `cpp_O3_21r` (`6.463`) | `1.879×` | WIN |
| `pdf_cleaner/medium` | `37.711` | `2464.62` | `723.42` | `869.16` | `cpp_O3_21r` (`73.657`) | `1.953×` | WIN |
| `pdf_cleaner/large` | `369.045` | `23770.62` | `5117.50` | `7706.50` | `cpp_O3_21r` (`734.265`) | `1.990×` | WIN |
| `pii_scrubber/empty` | `0.064` | `0.11` | `0.11` | `25.48` | `cpp_O3_21r` (`0.053`) | `0.834×` | LOSS |
| `pii_scrubber/short` | `0.243` | `26.33` | `8.82` | `51.19` | `cpp_O3_21r` (`0.275`) | `1.131×` | WIN |
| `pii_scrubber/medium` | `25.620` | `5217.95` | `1554.09` | `1894.11` | `cpp_O3_21r` (`44.989`) | `1.756×` | WIN |
| `pii_scrubber/large` | `308.940` | `63359.46` | `18310.90` | `20261.10` | `cpp_O3_21r` (`550.930`) | `1.783×` | WIN |
| `ocr_matcher/small` | `1.012` | `118.34` | `26.21` | `65.24` | `rapidfuzz_21r` (`5.632`) | `5.568×` | WIN |
| `ocr_matcher/medium` | `10.197` | `1194.36` | `279.32` | `298.17` | `rapidfuzz_21r` (`48.020`) | `4.709×` | WIN |
| `ocr_matcher/large` | `43.700` | `2011.30` | `319.07` | `554.21` | `codon_pyext_21r` (`319.075`) | `7.301×` | WIN |
| `rag_chunker/small` | `0.739` | `4.43` | `6.79` | `58.86` | `c_ext_21r` (`0.749`) | `1.013×` | WIN |
| `rag_chunker/medium` | `4.985` | `25.97` | `61.04` | `209.86` | `c_ext_21r` (`5.362`) | `1.076×` | WIN |
| `rag_chunker/large` | `43.875` | `165.08` | `573.93` | `1718.80` | `c_ext_21r` (`45.080`) | `1.027×` | WIN |

**Quant Backtest disclosures:**
- In the 4-block thermally isolated reconciliation (`7` rounds/block): Mojo `473.28 µs` vs Numba `454.37 µs` vs Codon JIT `445.20 µs` (all within `~6%`).
- In the unloaded 5-way `_fc_` investigation: Alpha.68 `392.94 µs`, Alpha.69 (`sthr+blicm`) `444.38 µs`, Alpha.70 (`disable_both`) **`391.79 µs`**, live `codon_jit` `402.30 µs`, live `numba` `443.99 µs`.
- Standalone ahead-of-time native executables (outside CPython) eliminate Python call-boundary overhead and are distinct from Python-facing extensions/decorators compared here.

**Empty PII & small RAG disclosures:**
- `pii_scrubber/empty` (`0.064` vs `cpp_O3` `0.0531 µs`) reflects retained live `rdtsc` staleness checks in `_fast_dispatch.c` (`~11 ns`).
- `rag_chunker` vs `c_ext` varies by harness: scorecard 21-round run won all 3 tiers (`small 1.013×`, `medium 1.076×`, `large 1.027×`); separate standalone `rag_cext_standalone_live` measured `small` `0.711` vs `0.621 µs` (`0.873×`), `medium` `3.776` vs `4.329 µs` (`1.146×`), `large` `30.230` vs `32.613 µs` (`1.079×`) with identical `tracemalloc` peaks (`5,236 B`, `52,728 B`, `508,568 B`).

---

## 4. Complete 20-Workload Cython 3.3.2 Matrix (Interleaved ABAB, 15 rounds)

| Workload | Hotloop (µs) | Cython 3.3.2 (µs) | Ratio (Cy/HL) | 95% Bootstrap CI |
|---|---:|---:|---:|---|
| `c01_num_reduction` | `2.756` | `4.037` | `1.484×` | `[1.278, 1.717]` |
| `c02_ordinary_loop` | `19.845` | `28.771` | `1.494×` | `[1.302, 1.711]` |
| `c03_nested_loop` | `8.881` | `114.622` | `8.900×` | `[7.654, 15.684]` |
| `c04_str_search` | `0.968` | `1.708` | `1.879×` | `[1.738, 2.305]` |
| `c05_unicode_count` | `0.384` | `1.201` | `2.839×` | `[2.708, 3.417]` |
| `c06_sliding_window_sum` | `6.860` | `49.514` | `7.264×` | `[6.452, 7.507]` |
| `c07_multi_reduction` | `1.105` | `1.462` | `1.222×` | `[1.199, 1.676]` |
| `c08_small_dispatch` | `0.132` | `0.098` | `0.832×` | `[0.636, 0.965]` |
| `c09_list_processing` | `1.680` | `1.891` | `1.111×` | `[0.986, 1.198]` |
| `c10_readonly_array` | `2.626` | `2.606` | `0.999×` | `[0.957, 1.026]` |
| `c11_rolling_extrema_pair` | `22.102` | `42.782` | `2.365×` | `[2.146, 2.811]` |
| `c12_repeated_membership` | `7.325` | `20.135` | `2.787×` | `[2.095, 3.029]` |
| `c13_dual_np_i64` | `3.968` | `5.268` | `1.328×` | `[1.220, 12.315]` |
| `c14_fused_loops_nd` | `11.477` | `11.646` | `1.031×` | `[0.937, 1.067]` |
| `c15_repeated_index` | `235.525` | `320.900` | `1.362×` | `[1.299, 1.850]` |
| `c16_ro_dict_borrowed` | `3.270` | `3.790` | `1.115×` | `[1.034, 1.190]` |
| `c17_ro_dict_snapshot` | `62.790` | `360.625` | `5.718×` | `[4.060, 6.403]` |
| `c18_ro_set_snapshot` | `55.395` | `332.670` | `6.408×` | `[5.835, 6.776]` |
| `c19_prod_cons_fusion` | `32.327` | `43.703` | `1.308×` | `[1.162, 1.341]` |
| `c20_unicode_find_8kb` | `1.205` | `3.658` | `3.170×` | `[2.761, 3.724]` |

**Statistical note:** **`c09_list_processing`'s `1.111×` raw median ratio has 95% CI `[0.986, 1.198]`, which crosses `1.0` — it is NOT a statistically established win.** Likewise `c14_fused_loops_nd` (`[0.937, 1.067]`) crosses `1.0`. Only **16/20** workloads have lower CI bounds strictly above `1.0`.

---

## 5. Equivalent-Output Local HTTP/ASGI Benchmark

Stack: `uvicorn` + `starlette` + `aiohttp` over `127.0.0.1` ephemeral port with persistent keep-alive connections (`0.0%` errors across all runs). **Kernel benchmarks, in-process workflows, local HTTP/ASGI throughput, and production deployments are distinct measurements — do not treat local loopback throughput as production capacity or cloud savings.**

All three engines (`hotloop`, `cpython`, and `regex_exact` implementing **full equivalent PAN + Luhn + Verhoeff + phone parity**; non-equivalent simplified regex from Alpha.69 is excluded) returned **identical SHA-256 outputs** on every payload (`all_3_parity_exact: true`). Both `cpython` and `regex_exact` ran `chunk_document._original` for chunking; Hotloop ran native execution for both stages. Hotloop server memory: RSS `43,836 → 44,672 KB`, PSS `36,326 → 37,098 KB`, USS `31,544 → 32,252 KB`.

### Medium Payload Concurrency Sweep
| Concurrency | Hotloop (req/s) | Hotloop p50 (ms) | CPython (req/s) | Equivalent Regex (req/s) |
|---:|---:|---:|---:|---:|
| `1` | `877.1` | `1.000` | `244.3` | `544.8` |
| `2` | `1885.6` | `0.862` | `161.9` | `921.7` |
| `4` | `2052.7` | `1.578` | `238.3` | `946.5` |
| `8` | `1924.1` | `3.175` | `109.9` | `974.5` |
| `16` | `2065.3` | `6.878` | `159.9` | `959.2` |
| `32` | `1830.2` | `15.389` | `234.0` | `1051.2` |

### Payload Matrix at Concurrency `8`
| Payload | Hotloop (req/s) | CPython (req/s) | Equivalent Regex (req/s) | All 3 SHA-256 Equal |
|---|---:|---:|---:|---|
| `tiny` | `1847.1` | `1094.0` | `1604.5` | Yes |
| `short` | `1830.6` | `864.9` | `1675.9` | Yes |
| `medium` | `1375.4` | `291.4` | `1003.3` | Yes |
| `large` | **`1213.5`** | `58.6` | `275.2` | Yes |
| `unicode` | `1517.9` | `706.8` | `1020.5` | Yes |
| `batched` | `1568.6` | `681.1` | `1129.8` | Yes |
| `mixed` | **`1446.1`** | `398.4` | `879.2` | Yes |

### In-Process Workflows (WF1–WF9)
- `wf1` (60-doc ingestion): `3.757 ms` (`102.18×` vs CPython, `43.36×` vs regex+pychunk)
- `wf2` (dedup + weighted agg): `0.218 ms` (`33.67×` vs ordinary, `2.64×` vs idiomatic)
- `wf3` (logs/range/match pipe): `0.081 ms` (`502.58×` vs ordinary, `6.44×` vs idiomatic)
- `wf4` (inventory ops): `0.186 ms` (`11.49×` vs ordinary, `11.66×` vs idiomatic)
- `wf5` (Unicode records): `0.060 ms` (`106.41×` vs ordinary, `15.60×` vs idiomatic)
- `wf6` (data reconciliation): `0.099 ms` (`18.97×` vs ordinary)
- `wf7` (1,000-req in-process doc service): `5,886.1 req/s`, p50 `0.164 ms` (`43.76×` vs CPython, `17.12×` vs regex+pychunk)
- `wf8` (resource batch, `5/5` native): `0.062 ms` (`197.0×` vs ordinary, `18.23×` vs idiomatic; `tracemalloc` peak `7,325 B` vs `20,656 B` — Python-tracked temporary allocations only, **not** total RAM savings)
- `wf9` (opt-in persistent pool, `4` workers): `64×64KB` **`2.409×`** (`10.83` vs `26.10 ms`); `32×3KB` `0.98×` (adaptive inline avoids thread overhead).

---

## 6. Compilation, Multicore, Memory & Paired Stability

- **Incremental build (`inc12`):** cold no-`mojoc` `4,435.2 ms` (compiler peak RSS `43,152 KB`, `.mojo` `39,110 B`, `.so` `371,064 B`); cold auto-`mojoc` prep `9,593.9 ms` (`5,794.9 ms` one-time runtime prep); warm `rt_mojoc` fresh module **`3,671.9 ms`** p50; unchanged check **`9.81 ms`** p50; single-function edit **`1,929.9 ms`** p50; shared helper edit `1,963.0 ms`; corrupt manifest and truncated `.so` recovered; concurrent `flock` passed.
- **Experimental worker pool (`500k` float64):** init `3.48 ms`, shutdown `0.26 ms`, `w=4` pool p50 `0.929 ms` vs per-call `1.162 ms`, 4-thread concurrent `1.215×`.
- **Cumulative stress (`stress30k`):** `30,000` new calls (`1,231,000` cumulative), cohort 1→5 `Δ_RSS = 0 KB`, `Δ_USS = +124 KB`, `5` open fds. Finite stress testing does **not** prove universal leak freedom or thread safety.
- **Historical memory note:** Prior Numba RSS comparisons from Alpha.68 are **not** reproduced here on Alpha.70 and should be cited only as historical context.
- **5-baseline paired ABBA (`41` metrics each, `0 CONFIRMED_REGRESSION` across all 5):**
  - vs `alpha.69`: `26 NON_INFERIOR`, `5 PRACTICALLY_EQUIVALENT`, `9 INCONCLUSIVE`, `1 STAT_SLOWER_WITHIN_0.90`
  - vs `alpha.68`: `24 NON_INFERIOR`, `2 PRACTICALLY_EQUIVALENT`, `15 INCONCLUSIVE`
  - vs `v0.3.0a58`: `5 IMPROVED`, `12 NON_INFERIOR`, `3 PRACTICALLY_EQUIVALENT`, `20 INCONCLUSIVE`, `1 STAT_SLOWER_WITHIN_0.90`
  - vs `v0.3.0a44`: `5 IMPROVED`, `4 NON_INFERIOR`, `32 INCONCLUSIVE`
  - vs `v0.3.0a30`: `8 IMPROVED`, `14 NON_INFERIOR`, `18 INCONCLUSIVE`, `1 STAT_SLOWER_WITHIN_0.90`
  Thermal throttling on the WSL2 host keeps many paired CIs `INCONCLUSIVE`; absence of confirmed regressions does **not** establish universal performance non-inferiority.
