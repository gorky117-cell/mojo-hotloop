# mojo-hotloop

> **Published Baseline: `Mojo Hotloop v0.3.0-alpha.4` (`v0.3.0a4`, immutable). Public Release Candidate: `v0.3.0-alpha.20` (`mojo-hotloop==0.3.0a20` on `v0.3.0/alpha.20-public-rc` from immutable checkpoint `checkpoint/v0.3.0-alpha.20` `5a904842`, frozen implementation `33a784b`) — Experimental Developer Preview; publication pending founder authorization and hosted CI.**
>
> **Summary of `v0.3.0a4` → `v0.3.0a20`:** Consolidates 16 engineering cycles (`Alpha.5`–`Alpha.20`, `86+` DCO-signed commits) atop `v0.3.0a4`: runtime CPUID/OSXSAVE/XCR0-gated AVX2 `libmvec` math (`hypot`/`exp`/`log`), 4-wide float SIMD reductions (`abs`/`min`/`max`/`argmin`/`argmax`/`minval`/`maxval` & loop-local `for x in arr:`), C fast-path `hl_box_numpy_scalar` NumPy scalar returns (`examples/numpy_vector/verify.py` upgraded from `30/34` fallback mismatches in `v0.3.0a4` to `34/34` `0 mismatches`), zero-copy `_StrView` & lazy `_PyListStrView` lowering, `str` methods (`strip`/`split`/`replace`/`partition`/`zfill`/`just`/`center`), `IfExp`, local `dict`, `sorted()`, `round()`, `divmod()`, `pow()`, `[val] * n` stack-buffer DP lists, and `-fno-omit-frame-pointer` ASan/UBSan/LSan + `PYTHONMALLOC=debug` verification. Beats `v0.3.0a4` on **20/20** canonical benchmark cases (up to **2.75x** faster on `geo_distance`) with zero confirmed regressions against `Alpha.18` in Latin-square evaluation.

An offline, deterministic Python-to-Mojo transpiler for a documented typed Python subset via `@hotloop`, with observable native execution and automatic safe Python fallback.

The published releases on GitHub are `v0.1.0`, [v0.2.0 Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.0), [v0.2.1 Corrective Release](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.2.1) (`reference/m0-v1`), and [v0.3.0-alpha.4 Experimental Developer Preview](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a4). The `v0.3.0a20` public RC (`v0.3.0/alpha.20-public-rc`, `reference/m0-v3`) is evaluated in [`docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md`](docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md). Experimental developer preview only; no independent production validation is claimed.

## Supported environment and semantics

Native execution is qualified strictly on **Linux x86-64, little-endian, 64-bit GIL-enabled CPython 3.12.16 with 30-bit `PyLong` digits and independently installed Mojo 1.2.0 (`2016d0cd`)**. Ubuntu 24.04 LTS (including WSL2) is the verified local environment; AVX2 `libmvec` math dispatch is dynamically gated on CPUID + OSXSAVE + XCR0 `0x6` + AVX2, falling back transparently to verified scalar `libm` loops when unavailable or when `HOTLOOP_NO_AVX2=1` is set. Other CPython patch versions, architectures, free-threaded builds, and native Windows/macOS are unqualified for native execution and fall back to Python safely (or raise `HotloopNativeExecutionError` under `strict=True`).

Supported native inputs and constructs include exact built-in Python scalars (`int`, `float`, `bool`, `str`), append-only slice-list `list[str]` returns, qualified contiguous 1D PEP-3118 `float64`/`int64` buffers (`numpy.ndarray`, `array.array`, `memoryview` with `has_loop` threshold `len >= 4`, NumPy scalar return parity; multi-dimensional, strided, unaligned, non-native-endian, `len <= 3`, or mutating containers fall back safely), validated/zero-copy read-only `list[int|float|bool|str]`, local typed `dict` literals/comprehensions, tuple unpacking with constant-tuple provenance, `IfExp`, `sorted()`, `reversed()`, `enumerate()`, `zip(..., strict=...)`, `sum`/`any`/`all`/`min`/`max`, `round`/`divmod`/`pow`/`hex`/`bin`/`oct`, stack-allocated homogeneous `[val] * n` DP lists, and typed list comprehensions. Bounded/keyword `startswith`/`endswith` calls, variadic signatures, replaced stdlib bindings, unproven mutable/aliased containers, `math.floor`/`math.ceil`, and unsupported syntax fall back safely to Python (or raise `HotloopNativeExecutionError` in `strict=True`).

See [syntax and qualification](docs/SUPPORTED_SYNTAX.md), [Alpha.20 release readiness audit](docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md), [Alpha.20 checkpoint ledger](docs/history/V0_3_0_ALPHA_20_CHECKPOINT.md), [Alpha.20 RC release notes](RELEASE_NOTES_v0.3.0-alpha.20.md), and the [Alpha.4 consolidated engineering report](docs/V0_3_0_ALPHA_4_RELEASE_REPORT.md). Language lowering support does not guarantee native admission for every value or a speedup.

## Install a reviewed candidate

Obtain an owner-approved wheel and its SHA-256 checksum. No public release is implied prior to founder authorization. Dependency installation may use the network; installed transpilation, compilation, and execution run 100% offline.

~~~bash
python3.12 --version  # Must report 3.12.16 for native qualification
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install mojo==1.2.0
mojo --version       # Mojo 1.2.0 (2016d0cd)
python -m pip install --no-index --no-deps /path/to/approved/mojo_hotloop-0.3.0a20-cp312-cp312-linux_x86_64.whl
# Optional NumPy support: python -m pip install "numpy>=1.24"
~~~

The SDK is an external prerequisite, not part of the Hotloop wheel (`dependencies = []`, zero Modular binaries inside wheel/sdist). Review Modular's applicable terms and do **not** redistribute locally compiled `.so` artifacts; see [third-party notices](docs/THIRD_PARTY_NOTICES.md).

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

## Alpha.20 candidate benchmark & validation summary (`v0.3.0/alpha.20-engineering`, `33a784b`)

In direct paired multi-process measurement (`3` trials x `21` rounds, CPython `3.12.16`, Mojo `1.2.0`, Ubuntu 24.04 WSL2) comparing immutable **`v0.3.0a4`** (`e5e21319`) vs **`Alpha.20`** (`33a784b`), Alpha.20 beats `v0.3.0a4` on **20/20** canonical cases (`geo_distance` **2.38x–2.75x**, `ocr_matcher` **1.23x–1.62x**, `pii_scrubber/empty,short` **1.20x–1.31x**, `pdf_cleaner` **1.10x–1.25x**, `quant_backtest` **1.07x**, `rag_chunker` **1.02x–1.07x**, `ar_spatial` **1.03x–1.05x**) and fixes legacy `examples/numpy_vector/verify.py --mode both` from `30/34` mismatches (`rc=1`) to **`34/34` passed, `0` mismatches**.

Across the full `Alpha.20` 20-case competitive suite (`21` interleaved rounds; close-margin reruns at `31` rounds, `noop_wall_ms = 0.806 ms`):

- **vs CPython `3.12.16`:** Wins **20/20** (`1.75x` on `pii_scrubber/empty` up to `190.6x` on `ar_spatial/large` and **`400.3x`–`620.3x`** on unseen NumPy holdouts).
- **vs Audited Codon `0.20.8` (`--pyext` / `@codon.jit` / standalone):** Wins **20/20** vs `--pyext` (`1.08x`–`49.08x`) and **19/20** vs `@codon.jit` (`4.77x`–`384.8x`), trailing `@codon.jit` on `quant_backtest/ticks_100k` at `21r` (`398.525us` vs `375.055us` = `0.941x`; `31r` `quant_backtest` reached `383.965us` vs `numba 384.008us`). Separate standalone non-CPython `codon build` baselines (`rag_chunker` `0.608/3.221/19.750us`, `ar_spatial/small` `0.454us`) remain faster where CPython FFI marshalling is excluded.
- **vs NumPy / Numba / RapidFuzz / `regex` / C & C++ `-O3`:** Beats NumPy **7/7** (`3.26x`–`69.17x`), beats Numba **6/7** (`1.83x`–`3.36x` on `ar_spatial` & `geo_distance`) and ties `quant_backtest/ticks_100k` in 31-round paired measurement (**`383.965us` vs `384.008us` = `1.000x`**), beats RapidFuzz **3/3** (`3.38x`–`9.26x`), beats `regex` **7/7** (`2.69x`–`43.49x`), beats `g++ -O3` on `pdf_cleaner` (**1.64x–1.79x**) and `pii_scrubber/medium,large` (**1.47x–1.51x**), and matches hand-written C `METH_FASTCALL` on `rag_chunker/medium,large` (**1.001x / 1.003x**).
- **Remaining specialist losses (`21r`/`31r`):** `quant_backtest/ticks_100k` vs `@codon.jit` (`0.941x` at `21r`), `pii_scrubber/empty` (`0.0544us` vs `cpp_O3 0.0445us`, **`0.819x`** at `31r`), `pii_scrubber/short` (`0.2484us` vs `cpp_O3 0.2260us`, **`0.910x`** at `31r`), `rag_chunker/small` (`0.6069us` vs `c_ext 0.5976us`, **`0.985x`** at `31r`).
- **Real-World Pipelines & Holdouts (`37` entries / `33` unique functions):** **`14/14`** native real-world pipelines (`2.08x`–`60.84x` vs CPython, `1.07x`–`10.39x` vs Codon `--pyext`), **`8/8`** historical holdouts (`1.44x`–`91.44x`), **`9/9`** Alpha.19 holdouts (`8.13x`–`620.28x`), and **`6/6`** Alpha.20 NumPy SIMD holdouts (`32.96x`–`400.31x`). Parity distinguishes exact `==`/`is` equality (`ar_spatial`, `ocr_matcher`, `pdf_cleaner`, `pii_scrubber`, `rag_chunker`) from IEEE `math.isclose` tolerance checks on floating-point reductions and `libmvec` AVX2 (`quant_backtest` `1e-9`/`1e-12`, `geo_distance` `1e-8`, `numpy_vector` `1e-12`).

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
pytest -q tests
python audit/run_all_verifications.py
python examples/numpy_vector/verify.py --mode both
python tools/run_m0_reference.py --output /tmp/m0-ref
python tools/check_math_semantics.py --output /tmp/math-parity
python benchmarks/generate_benchmark_reports.py --check
python benchmarks/run_hotloop_suite.py  # Requires optional numpy/numba/rapidfuzz & built examples
~~~

On the `v0.3.0/alpha.20-public-rc` release candidate (`0.3.0a20`), local validation covers **`502` pytest tests** (`0` failed, `0` skipped), **`7,220/7,220`** canonical application checks, **`34/34`** `numpy_vector` checks (`0` mismatches), **`15/15`** math/exception parity checks, **`M0-v3`** positive (`25/25` built, `15` default native, `20` forced native, `0` failures) and `--no-build` negative controls, **`6/6`** cache invalidation tests, **`PYTHONMALLOC=debug -X dev`** leak plateau, **`-fsanitize=address,undefined` (`46/46`) + LSan (`rc=0`)**, and offline wheel/sdist installation (`0` bundled SDK files, clean fallback). Hosted GitHub Actions CI has not yet been run on `v0.3.0/alpha.20-public-rc`.

## Contributing and reporting

Read [CONTRIBUTING.md](CONTRIBUTING.md), [the code of conduct](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md). DCO attestation and maintainer review remain required. Report vulnerabilities privately through the repository Security tab, not public issues.

History: [existing engineering index](docs/history/README.md) and [release/claim history](docs/history/REVIEW_HISTORY_2026.md).

## License and independence

Mojo Hotloop's own code is Apache-2.0; [LICENSE](LICENSE) and [NOTICE](NOTICE) are preserved. Copyright 2026 Gaurav Kumar Singh and contributors.

This independent project is not affiliated with, sponsored by or endorsed by Modular, Inc. MAX® and Mojo® are trademarks of Modular, Inc. used under license. The attribution follows the [published policy](https://www.modular.com/legal/trademark); it does not assert an exclusive trademark grant. [Third-party notices](docs/THIRD_PARTY_NOTICES.md) distinguish external SDK terms from the project's license.
