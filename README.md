# Mojo Hotloop

**Keep your Python. Accelerate with Mojo.**

> **Latest Public Prerelease: [`v0.3.0a44` (Experimental Developer Preview)](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a44)** on branch `release/v0.3.0a44` — cumulative upgrade over [`v0.3.0a30`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30). Protected `main` intentionally remains on `v0.2.1`.

Mojo Hotloop is an **offline Python acceleration compiler** that automatically translates supported typed Python functions into native Mojo, recognizes qualifying algorithmic optimization opportunities without manual rewrites, and preserves transparent CPython fallback whenever native execution is unproven, incompatible, or unprofitable.

---

## Why existing Python developers should consider Hotloop

- **Minimal source changes:** Add `@hotloop` to supported typed Python functions — no manual Mojo FFI, `PythonModuleBuilder`, or pointer management required.
- **Automatic compiler intelligence:** Generalized AST analysis applies **16 optimization families** (Myers bit-parallel edit distance + C1–C15) automatically — developers do not manually select passes or optimize for benchmark names.
- **Safe by design:** Strict ownership, bounds, dtype, overflow, cache-staleness, and ABI guards preserve exact CPython semantics and transparently fall back to Python when needed.
- **100% offline execution:** Zero mandatory runtime dependencies, zero telemetry, zero AI/cloud APIs.

![Mojo Hotloop Compilation Pipeline](docs/assets/alpha44_compiler_pipeline.png)

---

## Quick-start installation

Qualified platform: **Linux x86-64** (`Ubuntu 24.04 LTS`, `glibc 2.39`, native Linux or **WSL2** — not native Windows), **GIL-enabled CPython 3.12.16**, external **Mojo 1.2.0** (`2016d0cd`). Other platforms and Python versions safely fall back to Python (or raise under `strict=True`).

```bash
python3.12 -m venv .venv
. .venv/bin/activate

# Install the supported Mojo toolchain separately through authorized channels:
python -m pip install mojo==1.2.0

# Install Hotloop v0.3.0a44 (from GitHub Release wheel or tag):
python -m pip install --no-index --no-deps mojo_hotloop-0.3.0a44-cp312-cp312-linux_x86_64.whl
# Or from source tag:
# git clone --branch v0.3.0a44 https://github.com/gorky117-cell/mojo-hotloop.git
# python -m pip install --no-build-isolation ./mojo-hotloop

# Verify environment:
hotloop doctor
```

---

## Minimal decorator example

```python
from hotloop import hotloop

@hotloop
def sum_positive_squares(xs: list[int], threshold: int) -> int:
    # Automatically fused by Pass C15 (no intermediate list allocation)
    return sum([x * x for x in xs if x > threshold])
```

Build, inspect compiler decisions, and verify backend provenance:

```bash
hotloop build your_module.py
hotloop explain --json your_module.py   # Shows applied optimization families & fallback reasons
```

```python
res = sum_positive_squares(data, 10)
print(sum_positive_squares._last_backend)  # "native" or transparent fallback reason
print(sum_positive_squares.why())          # Human-readable dispatch explanation
```

Use `@hotloop(strict=True)` to reject fallback during qualification, or `force_native=True` to bypass profitability gating only (never bypasses safety, ownership, or ABI guards).

---

## Automatic compiler intelligence (16 generalized families)

All optimizations operate via generalized AST analysis, type qualification, mutation/alias proofs, and profitability gating across **unseen Python functions**. The seven canonical applications are **validation workloads, not boundaries of compiler functionality**.

| Family | What it automatically recognizes & transforms | Practical developer benefit |
|---|---|---|
| **Myers bit-parallel** | Classic dynamic-programming edit distance (`<= 64` chars) | Up to order-of-magnitude faster fuzzy matching without rewriting DP |
| **C1 Membership hoist** | Repeated `x in seq` / `x not in seq` inside loops | Converts `O(N·M)` membership scans into `O(N+M)` set lookups |
| **C2 Sliding window** | Repeated fixed-width integer window sums | Lowers `O(N·W)` recalculation to `O(N)` incremental updates |
| **C3 Invariant `len()`** | Loop-invariant immutable sequence lengths | Eliminates redundant length queries per iteration |
| **C4 Lazy reductions** | Repeated loop-invariant `sum`/`min`/`max` | Computes once on first execution while preserving zero-iter laziness |
| **C5 Prefix sum** | Repeated prefix integer summations | Lowers `O(N²)` to `O(N)` `Int128` running accumulation |
| **C6–C8, C10 Closed-form math** | Arithmetic range sums, sum-of-squares, sum-of-cubes | Lowers `O(N)` loops to `O(1)` exact arithmetic with overflow fallback |
| **C7, C11 String LICM** | Invariant `str.count`/`find`/`rfind` & predicates | Lazy hoisting preserving exact Unicode & exception behavior |
| **C9 Lazy histogram** | Repeated `seq.count(q)` queries | Builds frequency table once lazily on proven invariant sequences |
| **C12, C14 Dict LICM** | Loop-invariant `d[k]` and `d.get(k, default)` | Hoists lookups on non-mutated local dicts preserving `KeyError` & eval order |
| **C13 Prefix count** | Repeated conditional prefix counting on immutable `list[int]` | Lowers `O(N²)` counting to `O(N)` running count |
| **C15 Comp-reduction fusion** | Immediately consumed `[...]` in `sum`/`len`/`min`/`max`/`any`/`all`/`set`/`prod` | Eliminates intermediate list allocation with eager-exception safety |

---

## Seven real-world validation applications (+ NumPy Vector)

All results below are measured on **Ubuntu 24.04 LTS (WSL2, Linux x86-64)**, **CPython 3.12.16**, **Mojo 1.2.0** (`-O3 --fp-mode contract=off`), from verified engineering checkpoint `checkpoint/v0.3.0-alpha.44` (`5f7777e5`). Raw data: [`benchmarks/evidence/v0.3.0a44_summary.json`](benchmarks/evidence/v0.3.0a44_summary.json).

**20-case canonical raw median scorecard:**
- vs CPython: **20/20 wins**
- vs Codon Python extension: **20/20 wins**
- vs Codon JIT (Python-facing): **20/20 wins**
- vs strongest tested Python-facing alternative: **16/20 wins** (all 4 non-wins retained below)

![20-Case Canonical Scorecard](docs/assets/alpha44_seven_apps_scorecard.png)

| Case | Hotloop (µs) | Strongest Python-facing | Competitor (µs) | Speed ratio |
|---|---:|---|---:|---:|
| `quant_backtest/ticks_100k` | `469.03` | Numba | `453.21` | `0.966×` (gap) |
| `ar_spatial/{small,medium,large}` | `0.62–18.38`\* | Numba | — | Win across all 3 |
| `geo_distance/{short,medium,large}` | — | Numba / NumPy | — | Win across all 3 |
| `pdf_cleaner/{small,medium,large}` | — | C++ `-O3` | — | Win across all 3 |
| `pii_scrubber/empty` | `0.0628` | C++ `-O3` | `0.0545` | `0.868×` (gap) |
| `pii_scrubber/short` | `0.2995` | C++ `-O3` | `0.2808` | `0.938×` (gap) |
| `pii_scrubber/{medium,large}` | — | C++ `-O3` | — | Win on both |
| `ocr_matcher/{small,medium,large}` | — | RapidFuzz / Codon PyExt | — | Win across all 3 |
| `rag_chunker/small` | `0.7469` | C ext (`METH_FASTCALL`) | `0.7402` | `0.991×` (gap) |
| `rag_chunker/medium` | `4.8860` | C ext (`METH_FASTCALL`) | `5.3867` | **`1.102×`** |
| `rag_chunker/large` | `43.9700` | C ext (`METH_FASTCALL`) | `47.1100` | **`1.071×`** |

*\*See [`benchmarks/evidence/v0.3.0a44_summary.json`](benchmarks/evidence/v0.3.0a44_summary.json) for all 20 exact per-case timings and competitor names.*

**Honest cumulative note vs `v0.3.0a30`:** In paired ABBA testing (`41` metrics), Alpha.44 shows **`0` confirmed regressions**, `3` confirmed improvements (`pii_scrubber/large` `1.634×`, `ocr_matcher/medium` `1.438×`, `ocr_matcher/large` `1.129×`), `6` non-inferior, and `32` inconclusive under host turbo variance. On `rag_chunker/large` vs `v0.3.0a30`, the paired ratio is **`0.879×` (CI95 `[0.783, 0.955]`)** — isolated profiling confirms offset scanning is **`1.070×` faster** than Alpha.30, while the remaining gap sits inside `Py_UCS4` slice materialization (`41.57 µs` A30-style vs `42.70 µs` current vs `49.56 µs` CPython `PyUnicode_Substring` ceiling).

Raw median wins are distinct from statistically established superiority. Standalone-native Codon binaries (which bypass Python object materialization entirely) remain faster on selected workloads and are reported separately.

---

## Direct comparison vs manual native Mojo 1.2.0

Same input representations (`list[int]`, `ndarray`, `str`), same compiler flags (`-O3 --fp-mode contract=off --emit shared-lib`), same Python-facing boundary:

| Workload | CPython (µs) | Manual Mojo (µs) | Hotloop (µs) | Hotloop vs Manual |
|---|---:|---:|---:|---:|
| Prefix count (`list[int]`, `512`) | `5,893.35` | `47.66` | **`4.40`** | **`10.84×`** |
| AR Spatial (`ndarray`, `1024`) | `679.95` | `6.92` | **`1.94`** | **`3.56×`** |
| OCR Levenshtein (`43×42`)\* | `379.71` | `31.56` | **`21.25`** | **`1.49×`** |
| Quant EWMA (`ndarray`, `4096`) | `1,826.68` | `16.29` | **`14.46`** | **`1.13×`** |
| Unicode whitespace (`str`) | `189.50` | **`2.92`** | `3.09` | `0.95×` (near parity) |

*\*OCR compares Hotloop's automatic Myers bit-parallel recognition against straightforward manual DP — illustrating automatic algorithm recognition rather than isolated codegen quality.*

- **Implementation size:** **64 LOC** Hotloop Python vs **89 LOC** manual Mojo (**−28% LOC**), with automatic ABI/bounds/lifetime/fallback checks.
- **Aggregate build time:** **12.264 s** Hotloop vs **9.014 s** manual Mojo (+3.25 s automatic translation & qualification overhead).
- Hotloop is **complementary to Mojo**, not a replacement. Optimized hand-written Mojo using raw pointers or relaxed math can still outperform Python-facing wrappers.

![Hotloop vs Manual Mojo](docs/assets/alpha44_vs_manual_mojo.png)

---

## Automatic execution on unfamiliar Python functions

Across **269 unique internal unfamiliar functions** (`25` cohorts):
- **Combined native execution:** `261 / 269` (**97.0%** across default + forced + strict)
- **Default-mode native coverage:** `158 / 166` (**95.2%**)
- **Profitability among default-native:** `154 / 158` (**97.5%**)
- **Profitable automatic coverage (full default cohort):** `154 / 166` (**92.8%**)
- **Intentional fallbacks:** `6` profitability (`python_fallback_slower`), `2` overflow (`python_fallback_overflow`)
- **4 slower default-native observations:** `uf_a24_empty_str_passthrough` (`0.788×`), `kmer_gc_score_map(96)` (`0.990×`), `h35_06_isqrt(2^63-1)` (`0.908×`, uncontended `1.700×`), and `h37_18_nonascii_istitle` (`0.582×` on ASCII `"Hello World"` scorecard input; actual non-ASCII properly falls back).

![Automatic Coverage and Profitability](docs/assets/alpha44_auto_coverage.png)

> *Note:* Internal holdouts test compiler generalization only — they do **not** satisfy independent external developer validation (**Milestone M1 remains OPEN**).

---

## Memory, allocation, and compilation efficiency

![Pass C15 Allocation Elimination](docs/assets/alpha44_c15_allocation.png)

- **Pass C15 fused vs unfused native:** **`1.13×–1.46×` faster** (`7.47×–9.48×` vs CPython); Python-tracked peak (`tracemalloc`) drops from `107,656 B` / `23,176 B` / `4,336 B` down to `32 B` *(Python-tracked heap only — not total native heap allocation; whole-process RSS remained flat at `28,944 KB`)*.
- **Direct final-width Unicode allocation (`PyUnicode_New`):** avoids redundant widening/copying for PDF cleaning and PII scrubbing.
- **560,000-call memory stress plateau:** `established` `384 KB` RSS delta (`< 512 KB` gate); `0 KB` RSS mid-to-end delta across all `23` subsequent cohorts (`alpha22..alpha44`). Leak-test stability does not imply lower peak RSS.

![End-to-End and Compilation Efficiency](docs/assets/alpha44_e2e_and_compile.png)

- **End-to-end warm pipelines:** document ingestion **`76.578×`** vs CPython (breakeven **`1,251` docs**), triage **`786.43×`** vs CPython / **`44.39×`** vs RapidFuzz, spatial **`149.85×`** vs CPython / **`4.44×`** vs Numba / **`6.60×`** vs NumPy, quant **`68.35×`** vs CPython.
- **Startup & compile:** import median **`27.45 ms`**, time to first native execution **`2.38 s`**, warm rebuilds **`0.180–0.348 s`**, cold builds `2.41–3.87 s` (`numpy_vector` `10.21 s`). *Internal benchmarks — not guaranteed production savings.*

---

## Ecosystem comparison (capability snapshot)

| Project | Role | Auto Py→Mojo AST | Generalized opt families | Runtime guards & fallback | Status |
|---|---|---|---|---|---|
| **Mojo Hotloop** | Offline decorator accelerator | Yes | **16** (Myers + C1–C15) | Vectorcall + CPython fallback | `v0.3.0a44` experimental |
| `mojojojo-compiler` | Py→Mojo compiler | Documented | Not live-benchmarked | Unknown / not tested | Live test blocked by storage/toolchain |
| `mojosub`, `py2many`, `py2mojo`, `mojo-factory` | Transpilers / subsets | Partial / varies | Not live-benchmarked | Limited / varies | Public-source assessment only |
| Official Modular interop | Manual Mojo ↔ Python API | No (manual) | Manual | Manual | Baseline in this release |

Hotloop does **not** claim verified performance superiority over untested compilers, nor to be the first, only, or best Python-to-Mojo tool.

---

## Diagnostics, supported subset, and limitations

- `hotloop doctor` — verifies Python, Mojo 1.2.0, compiler, cache, and CPUID/AVX2 status.
- `hotloop explain --json file.py` — shows native eligibility, applied optimization families, and fallback reasons.
- `fn.why()` / `fn._last_backend` — inspects live per-call dispatch provenance.
- **Docs:** [Supported Syntax](docs/SUPPORTED_SYNTAX.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [External Testing & M1 Pack](docs/EXTERNAL_TESTING_GUIDE.md) · [Release Notes `v0.3.0a44`](RELEASE_NOTES_v0.3.0-alpha.44.md) · [Announcement Drafts](docs/announcements/v0.3.0a44_drafts.md)

**Limitations:** Linux x86-64 + CPython 3.12.16 + Mojo 1.2.0 only; arbitrary dynamic Python objects, generators escaping scope, async, and custom subclasses fall back to CPython; experimental preview, **not production-certified**.

---

## Independent developer evaluation invitation (Milestone M1 — OPEN)

We are inviting **two distinct unaffiliated developers** to test Hotloop `v0.3.0a44` on their **own unfamiliar typed Python functions** and report installation friction, correctness, native vs fallback behavior, and real speedups. Follow [docs/EXTERNAL_TESTING_GUIDE.md](docs/EXTERNAL_TESTING_GUIDE.md) and open an issue with your `hotloop doctor` and `hotloop explain` output.

**Milestone status:** M0 technical foundation strengthened (`638+` pytest, `7,220` canonical, `34` NumPy, `390` exception parity, `15` math parity, `198` ASan/UBSan/LSan, `197` non-AVX2, `560,000` stress calls, `M0-v3` intact). **M1–M13 and C0–C6 remain open** pending genuine external developer evidence.

---

## License and project independence

Mojo Hotloop's own code is licensed under **Apache-2.0** ([LICENSE](LICENSE), [NOTICE](NOTICE)). Copyright 2026 Gaurav Kumar Singh and contributors. Mojo SDK binaries are **not** redistributed; install Mojo separately under Modular's applicable terms ([Third-Party Notices](docs/THIRD_PARTY_NOTICES.md)).

This independent project is **not affiliated with, sponsored by, or endorsed by Modular, Inc.** MAX® and Mojo® are trademarks of Modular, Inc. DCO sign-off (`git commit -s`) is required for contributions. Report vulnerabilities privately via the GitHub Security tab.
