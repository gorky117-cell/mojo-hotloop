# mojo-hotloop

> **Latest Public Prerelease: [`Mojo Hotloop v0.3.0-alpha.30`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30) (`v0.3.0a30`, `0.3.0a30` on `v0.3.0/alpha.30-public-rc` — Experimental Developer Preview; protected `main` intentionally remains on `v0.2.1` — check out tag `v0.3.0a30` or download assets from [GitHub Releases](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30)).**
>
> **Summary of `v0.3.0a20` → `Alpha.30`:** Consolidates 10 cumulative engineering cycles (`Alpha.21`–`Alpha.30`) atop published `v0.3.0a20`: inline CPython refcounting fast paths, branchless integer unboxing, read-only & qualified writable 1D strided PEP-3118 buffers + gather SIMD (`ndarray`/`memoryview`), 11 additional `math` functions with `libmvec`/precision parity, local non-escaping `set`/`SetComp` & unified `dict` (with `> 2**53` & mixed-numeric safety guards, `del`, exact `KeyError`/`IndexError` arguments), AVX2 Unicode narrowing (`UCS-4 -> UCS-1/ASCII`), tuple-returning internal helpers, CPython-stable `sorted(..., key=..., reverse=...)`, `list`/pointer slicing `xs[start:stop:step]`, `list.extend(range/genexpr/tuple/self)`, leaf-clean `HotloopDispatcher_vectorcall` dispatch, and AST-based profitability & layout diagnostics.

An offline, deterministic Python-to-Mojo transpiler for a documented typed Python subset via `@hotloop`, with observable native execution and automatic safe Python fallback.

The published prereleases on GitHub are `v0.1.0`, [v0.2.0 Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.0), [v0.2.1 Corrective Release](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.1) (`reference/m0-v1`), [v0.3.0-alpha.4 Experimental Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a4), [v0.3.0-alpha.20 Experimental Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20), and [v0.3.0-alpha.30 Experimental Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30) (`v0.3.0a30`).

---

## Supported environment and boundaries

Native compilation and execution are qualified **only** on:
- **Actually tested host OS:** Linux x86-64, little-endian, 64-bit Ubuntu 24.04 LTS (`glibc 2.39`, native Linux or **Windows WSL2 Ubuntu Linux VM** — **not** native Windows without WSL2). The compiled wheel's C dispatcher ELF (`_fast_dispatch.cpython-312-x86_64-linux-gnu.so`) links `libc.so.6` with observed max symbol `GLIBC_2.34`; untested distros are not claimed as qualified.
- **Python:** GIL-enabled CPython **3.12.16** (64-bit, 30-bit `PyLong` digits)
- **Mojo compiler:** External Mojo **1.2.0** (`2016d0cd`) (`pip install mojo==1.2.0`)
- **SIMD:** AVX2/`libmvec` dynamically gated on CPUID + OSXSAVE + XCR0 `0x6` + AVX2 (scalar fallback verified via `HOTLOOP_NO_AVX2=1`)

Native Windows, macOS, ARM64, free-threaded CPython builds, and other CPython versions are **unqualified** for native execution and safely fall back to Python (or raise `HotloopNativeExecutionError` under `strict=True`).

See [Supported Syntax](docs/SUPPORTED_SYNTAX.md), [Troubleshooting Guide](docs/TROUBLESHOOTING.md), and [External Testing & M1 Evaluation Guide](docs/EXTERNAL_TESTING_GUIDE.md). Experimental developer preview — **not production-certified**.

---

## Installation

`mojo-hotloop` declares zero mandatory runtime Python dependencies (`numpy>=1.24` is an optional extra). Network access is only needed if installing packages via `pip`; installed transpilation, compilation, and runtime execution operate 100% offline.

~~~bash
python3.12 --version  # Expect 3.12.16 for native qualification
python3.12 -m venv .venv
. .venv/bin/activate

# Optional Mojo toolchain (required for native compilation; without it Hotloop safely runs Python fallback):
python -m pip install mojo==1.2.0
mojo --version       # Mojo 1.2.0 (2016d0cd)

# Install from GitHub Release v0.3.0a30 wheel or sdist (verify SHA256SUMS.txt first):
#   https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30
# Or clone the Alpha.30 release tag directly (main stays on v0.2.1):
#   git clone --branch v0.3.0a30 https://github.com/gorky117-cell/mojo-hotloop.git
python -m pip install --no-build-isolation .
# Or offline wheel: python -m pip install --no-index --no-deps mojo_hotloop-0.3.0a30-cp312-cp312-linux_x86_64.whl
~~~

---

## 5-Minute Quickstart

### 1. Minimal native function (`hotloop build`)
Save as `quickstart.py`:
~~~python
from hotloop import hotloop, inspect_dispatch

@hotloop
def sum_squares(n: int) -> int:
    total: int = 0
    for i in range(n):
        total += i * i
    return total
~~~
~~~bash
hotloop build quickstart.py --engine=ast
python -c "import quickstart as q; from hotloop import inspect_dispatch; print(q.sum_squares(5000), q.sum_squares._last_backend, inspect_dispatch(q.sum_squares))"
~~~

### 2. Strict mode & visible Python fallback
~~~python
import warnings
from hotloop import hotloop, HotloopNativeExecutionError

warnings.simplefilter("always")

@hotloop
def fallback_demo(xs: list[int]) -> list[int]:
    return sorted(xs)  # Small/medium Python list or unproven ownership emits HotloopFallbackWarning

print(fallback_demo([3, 1, 2]), fallback_demo._last_backend)

@hotloop(strict=True)
def strict_demo(x: int) -> int:
    return 10 // x  # Without compiled .so or on unsupported semantics raises HotloopNativeExecutionError
~~~

### 3. Numerical & text workloads
- **Numerical (1D PEP-3118 `float64`/`int64` `ndarray`, `array.array`, `memoryview`):** see [`examples/ar_spatial/original.py`](examples/ar_spatial/original.py), [`examples/geo_distance/original.py`](examples/geo_distance/original.py), and [`examples/numpy_vector/original.py`](examples/numpy_vector/original.py).
- **Text / Unicode processing:** see [`examples/pdf_cleaner/original.py`](examples/pdf_cleaner/original.py), [`examples/pii_scrubber/original.py`](examples/pii_scrubber/original.py), [`examples/rag_chunker/original.py`](examples/rag_chunker/original.py), and [`examples/ocr_matcher/original.py`](examples/ocr_matcher/original.py).

Use `@hotloop(strict=True)` to reject unsupported native execution. `force_native=True` bypasses profitability heuristics only; it never bypasses ownership, representation, range, cache, or platform checks.

## Historical published `v0.3.0a4` benchmark summary (`v0.3.0/alpha.4-public-rc`, `b0bd0c8`)

Across the 20-case interleaved competitive suite (19 canonical cases + `pii_scrubber/empty`, matching input contracts and valid output parity on Ubuntu 24.04 WSL2, CPython 3.12.16, Mojo 1.2.0):

- **14 competitive wins:** `ar_spatial` (`1.749x / 3.013x / 3.451x` vs Numba 0.68.1), `geo_distance` (`1.279x / 1.292x / 1.329x` vs Numba), `pdf_cleaner` (`1.537x / 1.478x / 1.481x` vs `g++ -O3 -march=native`), `pii_scrubber/medium` & `large` (`1.323x`–`1.432x` / `1.869x` vs `g++ -O3`), and `ocr_matcher` (`3.273x / 2.830x / 5.845x` vs RapidFuzz 3.14.6).
- **2 statistical near ties:** `rag_chunker/medium` (`0.995x`, 31-round forced `1.000x` vs compiled C `METH_FASTCALL`) and `rag_chunker/large` (`0.995x` default / `1.007x` forced).
- **4 remaining gaps:** `quant_backtest/ticks_100k` (`0.964x`–`0.979x` vs Numba), `pii_scrubber/empty` (`0.730x`), `pii_scrubber/short` (`0.769x` vs `g++ -O3`), and `rag_chunker/small` (`0.910x` / 31-round `0.934x` vs C ext).

Python-callable Mojo Hotloop end-to-end timings (which include CPython vectorcall, guard checks, and boxing) are kept strictly distinct from Ordinary Python, Numba JIT, NumPy, RapidFuzz, hand-written C/C++ extensions, and historical Codon JIT / Standalone Codon Native baselines. See [`docs/V0_3_0_ALPHA_4_RELEASE_REPORT.md`](docs/V0_3_0_ALPHA_4_RELEASE_REPORT.md) for full `p50`/`p95`/`p99`, cold/warm compile times, memory RSS, and methodology.

## Preserved `v0.2.1` reference benchmark snapshot (`568faf2`)

These preserved `v0.2.1` measurements (`benchmarks/current_public_v0_2_1_20261122.json`) remain version-checked on one recorded workstation; they predate `v0.3.0` vectorcall, PEP-3118 buffers, and UTF-8 byte-stream lowering.

<!-- CURRENT_BENCHMARKS_START -->
| Application / case | Backend | CPython p50 us | Public p50 / p95 us | Fastest measured strict competitor p50 us |
|---|---|---:|---:|---|
| pii_scrubber / large | native | 52567.603 | 8075.100 / 8338.500 | expert_regex: 18655.900 |
| pdf_cleaner / large | native | 19220.000 | 3173.501 / 3279.151 | cpython: 19220.000 |
| quant_backtest / 100000 | native | 24166.300 | 398.405 / 454.018 | numba: 370.810 |
| rag_chunker / large | python_fallback_slower | 137.762 | 145.865 / 154.016 | cpython: 137.762 |
| ocr_matcher / large | python_fallback_slower | 1677.625 | 1699.200 / 2180.033 | rapidfuzz: 370.600 |
| geo_distance / 10000 | python_fallback_slower | 6366.000 | 6284.801 / 6565.100 | manual_cpp: 684.163 |
| ar_spatial / 10000 | python_fallback_slower | 2799.550 | 2992.150 / 4100.700 | manual_cpp: 208.916 |
<!-- CURRENT_BENCHMARKS_END -->

[Complete v0.2.1 reference tables and protocol](docs/CURRENT_BENCHMARKS.md) are retained alongside [`benchmarks/current_public_v0_2_1_20261122.json`](benchmarks/current_public_v0_2_1_20261122.json). The [v0.1.0 historical dataset](benchmarks/canonical_benchmarks_v0.1.0.json) and [historical report](BENCHMARK_REPORT.md) remain unchanged archived provenance (their 69.34x backtest and earlier Codon figures are not current claims). Conflicting historical runs are indexed in [claim reconciliation](docs/PRE_M0_CREDIBILITY_REVIEW.md).

## CI, offline compilation, and verification

All transpilation, `mojo build` native compilation, SHA-256 manifest/cache verification, and runtime execution run **100% offline** with zero AI/cloud APIs or Rust dependencies (network access is only needed if installing packages via `pip`).

Existing hosted CI on public `main` predates the `v0.3.0` branch. Its [recorded run](https://github.com/gorky117-cell/mojo-hotloop/actions/runs/44120208039) includes a successful native smoke step. The updated CI workflow and 25-function `M0-v3` corpus are defined in `.github/workflows/ci.yml` and [M0 CI specification](docs/M0_NATIVE_CI_AND_REFERENCE.md); no new hosted badge is claimed without an authorized hosted run.

~~~bash
pytest -q
python tools/check_math_semantics.py --output /tmp/math-parity
python benchmarks/generate_benchmark_reports.py --check
~~~

Published [`v0.3.0a20`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20) passed hosted GitHub Actions CI ([run 47835460554](https://github.com/gorky117-cell/mojo-hotloop/actions/runs/47835460554)). Alpha.30 (`v0.3.0a30`) adds extended semantic/safety suites (`568` pytest tests, `7,220` canonical checks, `34/34` NumPy checks, `390` exception parity checks, `15/15` math parity checks, `M0-v3` positive/negative controls, ASan/UBSan/LSan, non-AVX2, `225,000`-call `PYTHONMALLOC=debug`, clean install matrix, and detached 8-example recovery); see [`RELEASE_NOTES_v0.3.0-alpha.30.md`](RELEASE_NOTES_v0.3.0-alpha.30.md). Local checks never substitute for an authorized hosted GitHub Actions run.

## Contributing and reporting

Read [CONTRIBUTING.md](CONTRIBUTING.md), [the code of conduct](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md). DCO attestation and maintainer review remain required. Report vulnerabilities privately through the repository Security tab, not public issues.

History: [existing engineering index](docs/history/README.md) and [release/claim history](docs/history/REVIEW_HISTORY_2026.md).

## License and independence

Mojo Hotloop's own code is Apache-2.0; [LICENSE](LICENSE) and [NOTICE](NOTICE) are preserved. Copyright 2026 Gaurav Kumar Singh and contributors.

This independent project is not affiliated with, sponsored by or endorsed by Modular, Inc. MAX® and Mojo® are trademarks of Modular, Inc. used under license. The attribution follows the [published policy](https://www.modular.com/legal/trademark); it does not assert an exclusive trademark grant. [Third-party notices](docs/THIRD_PARTY_NOTICES.md) distinguish external SDK terms from the project's license.
