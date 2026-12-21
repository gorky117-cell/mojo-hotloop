# Mojo Hotloop `v0.3.0a44` — Experimental Developer Preview

**Keep your Python. Accelerate with Mojo.**

This prerelease consolidates **Alpha.31–Alpha.44** atop published [`v0.3.0a30`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30). Protected `main` intentionally remains on `v0.2.1`.

- **Engineering checkpoint:** `checkpoint/v0.3.0-alpha.44` (`5f7777e55699fe5fef9391373b3009024d461fac`)
- **Qualified environment:** Ubuntu 24.04 LTS (WSL2, Linux x86-64, `glibc 2.39`), GIL-enabled CPython 3.12.16, external Mojo 1.2.0 (`2016d0cd`)
- **License:** Apache-2.0 (zero Mojo SDK binaries redistributed; install `mojo==1.2.0` separately)

## Major cumulative highlights (`v0.3.0a30` → `v0.3.0a44`)

- **16 generalized compiler optimization families** (Myers bit-parallel edit distance + C1–C15): automatic membership hoisting, sliding-window `O(N)`, loop-invariant `len()`, lazy reductions, prefix-sum & prefix-count `O(N)`, `O(1)` arithmetic/squares/cubes range sums, invariant string query/predicate hoisting, lazy frequency histograms, lazy invariant `dict[k]` / `dict.get(k, default)` hoisting, and **Pass C15 comprehension & reduction fusion** (`sum`/`len`/`min`/`max`/`any`/`all`/`set`/`prod`).
- **Allocation & Unicode efficiency:** direct final-width `PyUnicode_New` construction, adaptive scalar-first backward delimiter scanning for RAG chunking, and Pass C15 intermediate collection elimination (`1.13×–1.46×` faster than unfused native `ListComp`; `32 B` Python-tracked `tracemalloc` peak vs `4,336–107,656 B` CPython — RSS flat at `28,944 KB`).
- **Compilation & dispatch efficiency:** persistent toolchain fingerprint cache (`HOTLOOP_NO_TC_CACHE=1` supported), live `HOTLOOP_NO_AVX2` semantics, C-ABI buffer lease improvements, `27.45 ms` import median, `2.38 s` time to first native execution, `0.180–0.348 s` warm rebuilds, and `1,251`-doc compilation breakeven.
- **Diagnostics & usability:** `hotloop doctor`, `hotloop explain --json` (reporting all optimization families), `why()`, and structured fallback diagnostics.

## Verified benchmark summary (raw medians)

- **20-case canonical scorecard:** `20/20` vs CPython · `20/20` vs Codon PyExt · `20/20` vs Codon JIT · **`16/20`** vs strongest tested Python-facing alternative.
  - Remaining gaps: `quant_backtest/ticks_100k` (`0.966×` vs Numba), `pii_scrubber/empty` (`0.868×` vs C++ `-O3`), `pii_scrubber/short` (`0.938×` vs C++ `-O3`), `rag_chunker/small` (`0.991×` vs C ext).
- **Direct manual Mojo 1.2.0 (same inputs & `-O3 --fp-mode contract=off`):** prefix count **`10.84×`**, AR spatial **`3.56×`**, OCR Levenshtein (auto-Myers vs manual DP) **`1.49×`**, Quant EWMA **`1.13×`**, Unicode whitespace **`0.95×`** (near parity). Source size: **64 LOC** vs **89 LOC** (−28%). Build time: `12.264 s` Hotloop vs `9.014 s` manual Mojo.
- **269 unique internal unfamiliar functions (`25` cohorts):** `261/269` (`97.0%`) combined native · `158/166` (`95.2%`) default-native · `154/158` (`97.5%`) default-native profitable · `154/166` (`92.8%`) overall default profitable (`6` profitability fallbacks, `2` overflow fallbacks).
- **End-to-end warm pipelines:** document ingestion `76.578×` vs CPython (`1,251`-doc breakeven), triage `786.43×` vs CPython / `44.39×` vs RapidFuzz, spatial `149.85×` vs CPython / `4.44×` vs Numba / `6.60×` vs NumPy, quant `68.35×` vs CPython.

## Known limitations & honest caveats

- **Cumulative RAG vs `v0.3.0a30`:** paired `rag_chunker/large` ratio `0.879×` (CI95 `[0.783, 0.955]`); offset scanning is `1.070×` faster than Alpha.30, while the remaining gap is in `Py_UCS4` slice materialization (`41.57 µs` A30-style vs `42.70 µs` current vs `49.56 µs` CPython `PyUnicode_Substring`).
- **Statistical uncertainty:** `0` confirmed regressions vs Alpha.43 (`30` non-inferior, `7` equivalent, `4` inconclusive) and vs Alpha.30 (`3` improved, `6` non-inferior, `32` inconclusive under WSL2 host turbo variance).
- **4 slower default-native holdouts:** `uf_a24_empty_str_passthrough` (`0.788×`), `kmer_gc_score_map(96)` (`0.990×`), `h35_06_isqrt(2^63-1)` (`0.908×`, uncontended `1.700×`), `h37_18_nonascii_istitle` (`0.582×` on ASCII scorecard input).
- **M1 OPEN:** independent unaffiliated developer validation (2 external testers on their own functions) is not yet complete.

## Reproducibility & artifacts

Attached: `mojo_hotloop-0.3.0a44-cp312-cp312-linux_x86_64.whl`, `mojo_hotloop-0.3.0a44.tar.gz`, `alpha44_sbom.json`, `v0.3.0a44_summary.json`, and `SHA256SUMS.txt`. Full evidence and charts live in `benchmarks/evidence/v0.3.0a44_summary.json` and `docs/assets/alpha44_*.png`.
