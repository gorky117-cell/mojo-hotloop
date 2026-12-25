# Mojo Hotloop `v0.3.0a58` — Reproducible Benchmark Report

> **Provenance:** Original benchmark commit **`ee52bc18464edab180f09ad3b802def53bdca17a`** (compiler and runtime code in `v0.3.0a58` `release/v0.3.0a58-public-clean` are byte-identical to `ee52bc18`). All measurements are **internal maintainer runs**, not independent external benchmarks.

Machine-readable summary: [benchmarks/evidence/v0.3.0a58_summary.json](../benchmarks/evidence/v0.3.0a58_summary.json). Historical Alpha.44 baseline: [benchmarks/evidence/v0.3.0a44_summary.json](../benchmarks/evidence/v0.3.0a44_summary.json).

## 1. Environment & Methodology

- **OS / Kernel:** `Linux-6.6.87.2-microsoft-standard-WSL2-x86_64-with-glibc2.39`
- **CPU:** `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (`8` logical CPUs)
- **Python / Mojo / Compilers:** CPython `3.12.16`, `Mojo 1.2.0 (2016d0cd)` (`-O3 --fp-mode contract=off`), `g++ (Ubuntu 13.3.0-6ubuntu2~24.04) 13.3.0`
- **Libraries:** NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`
- **Protocol:** Warm 21-round medians (`gc.disable()` inside timed loops) after warmup; 31-round paired checks for close margins; 4-block alternated 3-way protocol for `quant_backtest/ticks_100k`.
- **Category distinctions:**
  - *Python-facing execution* crosses CPython's call boundary with Python inputs/outputs (Hotloop, CPython, Codon PyExt, live `@codon.jit`, Numba, NumPy, `g++ -O3`, C ext, RapidFuzz, `regex`).
  - *Standalone native execution* (`*Standalone Codon`) runs compiled AOT binaries without CPython object conversion and is scored separately.
  - *Default-native vs forced-native:* `ar_spatial`/`geo_distance` `ndarray` and `quant_backtest`/`pdf_cleaner`/`pii_scrubber`/`rag_chunker` run default-native; `ocr_matcher` and boxed `list` `numpy_vector` comparisons report `force_native` explicitly where noted.
  - *Algorithmic vs unoptimized native:* Speedups such as `O(N²) → O(N)`, `O(N·W) → O(N)`, `O(N) → O(1)`, or Myers bit-parallel DP reflect algorithmic complexity reductions on qualifying patterns — **not** universal Python speedups.
  - *Internal holdouts note:* `504` internal unfamiliar holdout functions measure compiler generalization inside maintainer tests — they are **not** independent developers, customer applications, or production deployments.

## 2. Seven Canonical Applications — All 20 Cases

- **vs CPython:** **`20/20`**
- **vs Codon Python extension:** **`19/20`**
- **vs live `@codon.jit` (JIT compile `5.02–17.23 s`, peak RSS `1.79 GB`):** **`19/20`**
- **vs strongest tested Python-facing alternative:** **`17/20`** (`17/20` in-process venv)
- **vs standalone Codon (`*` separate non-Python boundary, 19 non-empty cases):** **`14/19`**

| Application / Case | Hotloop (µs) | CPython (µs) | Codon PyExt (µs) | `@codon.jit` (µs) | Numba (µs) | NumPy (µs) | `g++ -O3` (µs) | C ext (µs) | RapidFuzz (µs) | `regex` (µs) | Standalone Codon* (µs) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `quant_backtest/ticks_100k` | **1492.578** | 105189.28 | 1440.72 | 531.65 | 1183.22 | — | — | — | — | — | 1344.96 |
| `ar_spatial/small` | **1.724** | 103.35 | 36.19 | 77.66 | 3.30 | 207.22 | — | — | — | — | 0.97 |
| `ar_spatial/medium` | **6.083** | 1127.58 | 263.54 | 89.23 | 14.23 | 489.80 | — | — | — | — | 11.16 |
| `ar_spatial/large` | **46.925** | 11008.50 | 2307.61 | 374.51 | 133.19 | 3228.80 | — | — | — | — | 117.40 |
| `geo_distance/short` | **5.675** | 212.71 | 44.95 | 75.79 | 23.61 | 153.85 | — | — | — | — | 27.85 |
| `geo_distance/medium` | **59.488** | 2932.59 | 568.31 | 195.16 | 230.17 | 462.54 | — | — | — | — | 270.99 |
| `geo_distance/large` | **598.360** | 25578.85 | 4647.01 | 1516.71 | 2227.34 | 3274.27 | — | — | — | — | 3114.43 |
| `pdf_cleaner/small` | **11.803** | 709.90 | 222.53 | 137.27 | — | — | 18.04 | — | — | 500.38 | 227.07 |
| `pdf_cleaner/medium` | **131.967** | 7457.44 | 2258.40 | 941.98 | — | — | 216.61 | — | — | 5242.89 | 2280.22 |
| `pdf_cleaner/large` | **1298.000** | 67444.56 | 17889.90 | 7992.80 | — | — | 1878.22 | — | — | 47599.24 | 17642.90 |
| `pii_scrubber/empty` | **0.169** | 0.32 | 0.31 | 75.64 | — | — | 0.15 | — | — | 0.47 | — |
| `pii_scrubber/short` | **0.768** | 69.16 | 23.25 | 43.52 | — | — | 0.85 | — | — | 15.57 | 23.12 |
| `pii_scrubber/medium` | **87.732** | 14202.78 | 4027.75 | 1662.46 | — | — | 119.66 | — | — | 3022.92 | 4040.03 |
| `pii_scrubber/large` | **1288.690** | 191171.32 | 58127.40 | 17629.80 | — | — | 1866.79 | — | — | 45086.86 | 36859.17 |
| `ocr_matcher/small` | **2.735** | 308.51 | 61.49 | 61.51 | — | — | — | — | 13.65 | — | 43.10 |
| `ocr_matcher/medium` | **15.898** | 2126.62 | 498.76 | 260.91 | — | — | — | — | 120.05 | — | 460.45 |
| `ocr_matcher/large` | **96.838** | 4451.35 | 733.33 | 469.43 | — | — | — | — | 957.96 | — | 464.26 |
| `rag_chunker/small` | **1.825** | 9.27 | 14.41 | 67.17 | — | — | — | 1.77 | — | — | 1.61 |
| `rag_chunker/medium` | **12.147** | 71.22 | 119.82 | 197.96 | — | — | — | 14.73 | — | — | 8.96 |
| `rag_chunker/large` | **115.865** | 672.03 | 2360.59 | 1228.76 | — | — | — | 125.09 | — | — | 43.99 |

### Close-Margin 31-Round Paired & Alternated 3-Way Checks

- **`quant_backtest/ticks_100k`:** unblocked `1,492.58 µs` vs `@codon.jit` `531.65 µs` / Numba `1,183.22 µs` (loss). 31-round paired vs Numba: `1,005.68` vs `1,035.84 µs` (unpaired ratio `1.030×`, paired median `0.996×`, CI95 `[0.949, 1.070]`). Alternated 4-block 3-way: Hotloop `1,520.24 µs` (`[562.8, 2803.4, 2477.6, 547.6]`) vs `@codon.jit` `1,743.83 µs` (`[2984.8, 3252.0, 461.5, 502.9]`) vs Numba `2,366.33 µs` (`[1955.2, 2777.5, 2878.5, 447.9]`).
- **`pii_scrubber/empty`:** `0.198` vs `0.167 µs` `g++ -O3` (paired median `0.857×`, CI95 `[0.792, 0.946]` — CPython call-boundary overhead on empty string).
- **`pii_scrubber/short`:** `0.768` vs `0.850 µs` `g++ -O3` (`1.107×` win in unblocked 20-case run).
- **`rag_chunker/small`:** `2.377` vs `2.143 µs` C ext (paired median `0.945×`, CI95 `[0.856, 1.082]`).
- **`rag_chunker/medium`:** `13.197` vs `15.224 µs` C ext (paired median `1.129×`, CI95 `[1.029, 1.271]`).
- **`rag_chunker/large`:** `99.860` vs `108.875 µs` C ext (paired median `1.032×`, CI95 `[0.954, 1.123]`).

## 3. `numpy_vector` (Kept Separate from 20 Canonical Cases)

All 3 tiers execute natively (`default` on `ndarray` and `list`).

| Tier | Hotloop `ndarray` (µs) | Hotloop `list` default (µs) | CPython `ndarray` (µs) | CPython `list` (µs) | Numba `ndarray` (µs) |
|---|---:|---:|---:|---:|---:|
| `numpy_vector/small_1k` | 7.36 | 9.27 | 889.05 | 177.01 | 5.72 |
| `numpy_vector/medium_20k` | 103.32 | 204.16 | 15230.37 | 3254.46 | 102.35 |
| `numpy_vector/large_100k` | 542.25 | 1565.68 | 77420.10 | 16081.40 | 518.58 |

## 4. Cold Compilation, Warm Execution & End-to-End Pipelines

| Example | Transpile (ms) | Cold Build (ms) | Warm Cache Build (ms) | Mojo LOC | `.so` Size (B) |
|---|---:|---:|---:|---:|---:|
| `quant_backtest` | 91.27 | 7721.49 | 420.44 | 373 | 182928 |
| `ar_spatial` | 106.06 | 10130.39 | 566.51 | 1282 | 224320 |
| `geo_distance` | 162.19 | 17871.1 | 650.17 | 1218 | 213776 |
| `ocr_matcher` | 263.14 | 13550.39 | 782.17 | 1298 | 201408 |
| `pdf_cleaner` | 272.54 | 9956.92 | 964.87 | 1469 | 210944 |
| `pii_scrubber` | 949.13 | 16102.69 | 1449.69 | 1626 | 210896 |
| `rag_chunker` | 335.67 | 9308.65 | 818.03 | 968 | 216640 |
| `numpy_vector` | 72.93 | 8126.8 | 854.77 | 769 | 191872 |

- **Import latency:** steady `44.08 ms` med (`39.64 ms` min); scorecard subprocess `52.48 ms` med (`35.87 ms` min).
- **Document ingestion (60 docs):** `6.4813 ms` warm (`75.958×` vs CPython; breakeven `~3078` docs; parallel cold 3-app `-j3`: `6.865 s`; time to first native: `4.464 s`).
- **PDF + OCR + PII triage (40 docs):** `0.6949 ms` (`913.58×` vs CPython; `46.03×` vs mixed CPython PDF/PII + RapidFuzz OCR).
- **Spatial + Geo (5,000 pts):** `0.1751 ms` (`244.46×` vs CPython, `7.54×` vs Numba, `8.76×` vs NumPy).
- **Quant NumPy pipeline:** `0.6241 ms` (`60.9×` vs CPython).

## 5. Alpha.58 Targeted Capabilities & Native Allocation Instrumentation

- **Read-only `dict`/`set` params:** `24/24` checks; `N=1,000, K=10,000` snapshot up to `6.42×` (`dict[int, int]`) / `4.95×` (`set[int]`) vs CPython; borrowed `K=64` uses `0` heap allocs.
- **64 KB AVX2 UTF-8 find:** `7603`-byte Hindi/English text: span `6.005 → 1.002 µs` (`4.38×` vs CPython `4.386 µs`).
- **Shared-predicate fusion & SIMD guard:** `# hotloop:f58_shared_pred_fused:2` fires on `if x > t:` (`List[int]` `16.4×` vs CPython) while `_ptr_*` SIMD stays unsuppressed (`69.316 µs`, `353.28×` vs CPython on `ndarray`). *Caveat: the isolated unfused-control marker returned `false`, so no fused-vs-unfused speedup ratio is claimed.*
- **Native heap allocations (`LD_PRELOAD` `KGEN_CompilerRT_AlignedAlloc` + `malloc`, `non_native_keys: []`):**

| Workload | `KGEN` alloc/call | `KGEN` B/call | `malloc`/call | `malloc` B/call | `tracemalloc` peak (B) |
|---|---:|---:|---:|---:|---:|
| `positive_c_malloc_4096` | 0.0 | 0.0 | 1.0 | 4096.0 | 108 |
| `swep_k128` | 0.0 | 0.0 | 0.0 | 0.0 | 160 |
| `heap_20k` | 1.0 | 160000.0 | 0.0 | 0.0 | 32 |
| `ro_dict_borrowed_k64` | 0.0 | 0.0 | 0.0 | 0.0 | 72 |
| `ro_dict_snap_k5k` | 5.0 | 74384.0 | 0.0 | 0.0 | 72 |
| `ro_set_borrowed_k64` | 0.0 | 0.0 | 0.0 | 0.0 | 72 |
| `ro_set_snap_k5k` | 4.0 | 66384.0 | 0.0 | 0.0 | 72 |
| `pc_sum_f1` | 0.0 | 0.0 | 0.0 | 0.0 | 160 |
| `pdf_cleaner` | 1.0 | 1250.0 | 1.0 | 921.0 | 921 |
| `pii_scrubber` | 1.0 | 1025.0 | 1.0 | 861.0 | 861 |
| `rag_chunker` | 0.0 | 0.0 | 0.0 | 0.0 | 3360 |

*Instrumentation limitation:* `kgen_peak_bytes` in the raw `LD_PRELOAD` hook was cumulative across repeated calls; `kgen_alloc_per_call` and `kgen_bytes_per_call` above are exact.

## 6. Paired Non-Inferiority & Host Variance

- **vs `checkpoint/v0.3.0-alpha.57`:** `0` regressions (`4` practically equivalent, `7` non-inferior, `30` inconclusive).
- **vs `v0.3.0a44`:** `0` regressions (`4` non-inferior, `37` inconclusive).
- **vs `v0.3.0a30`:** `3` improved (`pii/large 1.387×`, `ocr/small 1.243×`, `ocr/medium 1.505×`), `10` non-inferior (`pii/empty 0.956×`, `rag/small 1.059×`), `27` inconclusive (`pii/short 0.858×`, `rag/large 0.975×`), `1` flagged `CONFIRMED_REGRESSION` (`quant_backtest/ticks_100k 0.526×`, CI95 `[0.419, 0.855]`, thermal drift `1,229.8 → 525.2 µs`).
- **Uninstalled Mojo ecosystem competitors:** `mojojojo-compiler` and `mojosub` were not installed or executed.

## 7. Reproducible Commands

```bash
# Build and verify all 8 bundled examples (7,254 checks total)
for d in ar_spatial geo_distance numpy_vector ocr_matcher pdf_cleaner pii_scrubber quant_backtest rag_chunker; do
  hotloop build "examples/$d/original.py"
  python "examples/$d/verify.py"
done

# Run portable 20-workload Mojo ecosystem harness (vs CPython)
python tools/bench_mojo_ecosystem.py ecosystem_report.json

# Run memory harness (separating tracemalloc from RSS/PSS)
python tools/bench_memory.py --help

# Run offline developer evaluation kit (4 sample categories + optional --file)
python tools/m1_evaluate.py
```
