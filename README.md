# mojo-hotloop

> **Mojo Hotloop v0.3.0-alpha.4 — Experimental Developer Preview (`PRERELEASE`; public tag `v0.3.0a4`, Python distribution `mojo-hotloop==0.3.0a4`, branch `v0.3.0/alpha.4-public-rc`).** Extends the published [`v0.2.1` corrective release](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.1) with a CPython 3.12 C `vectorcall` dispatcher (`hotloop._fast_dispatch`), 6-argument `PyCapsule` ABI, CPython 3.12 function/dict watchers, safe PEP-3118 1D buffer pinning (`ndarray`, `array.array`, `memoryview`) with AVX2/SIMD reductions, UTF-8 byte-stream lowering + 256B stack `_ByteBuf`, preallocated two-pass `list[str]` slice-list return provenance, tuple unpacking + constant-tuple return provenance, `enumerate()`, `zip()` (including `strict=True`), `sum()` / `any()` / `all()` / `min()` / `max()` reductions, typed list comprehensions, and tree-shaken Mojo preambles (`-29%` to `-40%` cold compile time on tested modules) with optional verified `.mojoc` runtime caching (`HOTLOOP_PRECOMPILE=1`) — while preserving strict math domain/overflow, bounds, refcount, and cache security checks. Experimental prerelease only; not a production-certified release.

An offline, deterministic Python-to-Mojo transpiler for a documented typed Python subset via `@hotloop`, with observable native execution and automatic safe Python fallback.

The published releases on GitHub are `v0.1.0`, [v0.2.0 Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.0), and [v0.2.1 Corrective Release](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.1) (`reference/m0-v1`). This `Mojo Hotloop v0.3.0-alpha.4` prerelease (`v0.3.0a4` on `v0.3.0/alpha.4-public-rc`, preserving code checkpoint `checkpoint/v0.3.0-alpha.4` `b0bd0c8`) expands native coverage (`reference/m0-v2`) and runtime performance as an experimental developer preview.

## Supported environment and semantics

`v0.3.0-alpha.4` qualifies native execution on **Linux x86-64, little-endian, 64-bit GIL-enabled CPython 3.12.16 with 30-bit `PyLong` digits and Mojo 1.2.0 (`2016d0cd`)**. Ubuntu 24.04 LTS (including WSL2) is the verified local environment. Other CPython patch versions, architectures, free-threaded builds, and native Windows/macOS are unqualified for native execution and fall back to Python safely (or raise `HotloopNativeExecutionError` under `strict=True`).

Supported native inputs and constructs include exact built-in Python scalars (`int`, `float`, `bool`, `str`), append-only slice-list `list[str]` returns, qualified contiguous 1D PEP-3118 numeric buffers (`numpy.ndarray`, `array.array`, `memoryview` with 8-byte native `float64`/`int64` elements), validated private copies of qualified `list[int|float|bool|str]` inputs, tuple unpacking with constant-tuple provenance, `break`/`continue`, `enumerate()`, `zip(..., strict=...)`, `sum`/`any`/`all`/`min`/`max`, and typed list comprehensions. Bounded/keyword `startswith`/`endswith` calls, variadic signatures, replaced stdlib bindings, unproven mutable/aliased containers, `math.floor`/`math.ceil`, and unsupported syntax fall back safely to Python (or raise `HotloopNativeExecutionError` in `strict=True`).

See [syntax and qualification](docs/SUPPORTED_SYNTAX.md), [Alpha.4 consolidated engineering report](docs/V0_3_0_ALPHA_4_RELEASE_REPORT.md), and [Alpha.4 release notes](RELEASE_NOTES_v0.3.0-alpha.4.md). Language lowering support does not guarantee native admission for every value or a speedup.

## Install a reviewed candidate

Obtain an owner-approved wheel and its SHA-256. No public release is implied. Dependency installation may use the network; installed transpilation and execution are offline.

~~~bash
python3.12 --version  # Must report 3.12.16 for native qualification
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install mojo==1.2.0
mojo --version       # Mojo 1.2.0 (2016d0cd)
python -m pip install --no-index --no-deps /path/to/approved/mojo_hotloop-0.3.0a4-cp312-cp312-linux_x86_64.whl
~~~

The SDK is an external prerequisite, not part of the Hotloop wheel. Review its own applicable terms; the project's Apache-2.0 license does not relicense external SDK components.

## Build and observe the public call

Save this as example.py:

~~~python
from hotloop import hotloop

@hotloop
def sum_squares(n: int) -> int:
    total: int = 0
    for i in range(n):
        total += i*i
    return total
~~~

~~~bash
hotloop build example.py --engine=ast
python -c 'import example; from hotloop import inspect_dispatch; print(example.sum_squares(5000)); print(inspect_dispatch(example.sum_squares))'
~~~

Inspect the actual backend. Missing/stale/unqualified artifacts or unsupported calls fall back with observable warnings and counters. Build in a directory you control and retain the verified cache. Rebuild artifacts from older versions. The compiler does not run a CPython differential benchmark on ordinary calls.

Use @hotloop(strict=True) to reject unsupported native execution. force_native=True bypasses performance qualification only; it does not bypass ownership, representation, range, cache or platform checks. Strict mode is not a performance guarantee.

## Alpha.4 benchmark & validation summary (`v0.3.0/alpha.4-public-rc`, code checkpoint `b0bd0c8`)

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

Existing hosted CI on public `main` predates the `v0.3.0` branch. Its [recorded run](https://github.com/gorky117-cell/mojo-hotloop/actions/runs/44120208039) includes a successful native smoke step. The updated CI workflow and 25-function `M0-v2` corpus are defined in `.github/workflows/ci.yml` and [M0 CI specification](docs/M0_NATIVE_CI_AND_REFERENCE.md); no new hosted badge is claimed without an authorized hosted run.

~~~bash
pytest -q
python tools/check_math_semantics.py --output /tmp/math-parity
python benchmarks/generate_benchmark_reports.py --check
~~~

On this `Mojo Hotloop v0.3.0-alpha.4` (`v0.3.0a4` / `v0.3.0/alpha.4-public-rc`) release candidate (matching validated `checkpoint/v0.3.0-alpha.4` `b0bd0c8`), local validation passed **416 pytest tests** (including cache invalidation, CPython ownership/teardown, and `.mojoc` security/corruption checks), **7,220/7,220** canonical application checks across the 7 canonical example `verify.py` suites, **15/15** math/exception parity checks, **M0-v2** positive (`24/25` built, `14` default native, `19` forced native, `0` failures) and `--no-build` negative controls, generalization/holdout suites (`12` pytest cases), offline wheel (`0.3.0a4`)/sdist installation, `PYTHONMALLOC=debug -X dev` teardown, and 8-thread `78,400`-call RSS stability (`+0.38 MB`). The separate legacy `examples/numpy_vector/verify.py` suite retains `30/34` forced-native fallback mismatches and is disclosed separately rather than counted as native support. Local passes do not substitute for a GitHub-hosted CI run.

## Contributing and reporting

Read [CONTRIBUTING.md](CONTRIBUTING.md), [the code of conduct](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md). DCO attestation and maintainer review remain required. Report vulnerabilities privately through the repository Security tab, not public issues.

History: [existing engineering index](docs/history/README.md) and [release/claim history](docs/history/REVIEW_HISTORY_2026.md).

## License and independence

Mojo Hotloop's own code is Apache-2.0; [LICENSE](LICENSE) and [NOTICE](NOTICE) are preserved. Copyright 2026 Gaurav Kumar Singh and contributors.

This independent project is not affiliated with, sponsored by or endorsed by Modular, Inc. MAX® and Mojo® are trademarks of Modular, Inc. used under license. The attribution follows the [published policy](https://www.modular.com/legal/trademark); it does not assert an exclusive trademark grant. [Third-party notices](docs/THIRD_PARTY_NOTICES.md) distinguish external SDK terms from the project's license.
