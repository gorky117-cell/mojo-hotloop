# Mojo Hotloop v0.3.0-alpha.4 — Experimental Developer Preview

> **Pre-Release Notice (`PRERELEASE`):** This is an **experimental developer preview** (public GitHub release tag **`v0.3.0a4`**, release title **`Mojo Hotloop v0.3.0-alpha.4`**, Python distribution **`mojo-hotloop==0.3.0a4`**), **not** a stable or production-certified release. Public `v0.2.1` remains the latest corrective baseline on `main`.

## Highlights (`v0.2.1` → `v0.3.0-alpha.4`)

- **CPython Vectorcall & Zero-Copy Buffer Path:** Direct C `vectorcall` dispatcher (`hotloop._fast_dispatch`), 6-arg `PyCapsule` ABI, CPython 3.12 function/dict watchers, and safe 1D PEP-3118 contiguous buffer pinning (`numpy.ndarray`, `array.array`, `memoryview` `float64`/`int64`) with AVX2/SIMD reductions and bounded-int check elimination.
- **High-Throughput Strings & Slice-Lists:** `_ByteSpan` UTF-8 byte-stream lowering with 256-bit trigger scanning, 256B stack `_ByteBuf`, UCS1/2/4 reads, `.rodata` lookup tables, `str.join()`, and two-pass slice-list `list[str]` C-API materialization preserving `chunks[0] is text`.
- **Expanded Python Subset:** Simultaneous tuple unpacking with constant-folded tuple `co_consts` provenance, `enumerate(it, start)`, `zip(..., strict=True)` (`break`-safe exhaustion tracking), `sum()` / `any()` / `all()`, `min()`/`max()` (`default=`, `key=`, IEEE `-0.0`/`NaN` parity), typed list comprehensions, and `break`/`continue`.
- **Faster Offline Compilation:** Always-on preamble tree-shaking (`tree_shake_preamble`) trims unused helpers and stdlib imports (`-29%` to `-40%` cold compile speedups on tested modules; `-9,081` generated `.mojo` lines across canonical examples), plus optional verified `hotloop_rt.mojoc` precompile caching (`HOTLOOP_PRECOMPILE=1`) with automatic standalone fallback.

See [`docs/V0_3_0_ALPHA_4_RELEASE_REPORT.md`](docs/V0_3_0_ALPHA_4_RELEASE_REPORT.md) and [`CHANGELOG.md`](CHANGELOG.md) for the full technical consolidation.

## Qualified Platform & Installation

Qualified exclusively for native execution on **64-bit little-endian Linux `x86_64`, GIL-enabled CPython `3.12.16`, and external Mojo `1.2.0` (`2016d0cd`)** (tested on Ubuntu 24.04 / WSL2).

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install mojo==1.2.0
mojo --version  # Mojo 1.2.0 (2016d0cd)
python -m pip install --no-index --no-deps mojo_hotloop-0.3.0a4-cp312-cp312-linux_x86_64.whl
```

After verifying the release candidate assets' `SHA256SUMS.txt`:
- Build a Python module locally offline: `hotloop build your_module.py --engine=ast`
- Native fallback: unqualified platforms or unsupported Python constructs fall back transparently with `HotloopFallbackWarning` (or raise `HotloopNativeExecutionError` under `@hotloop(strict=True)`).

## Measured 20-Case Benchmark Snapshot (`b0bd0c8`)

- **14 wins** vs strongest valid competitors (`ar_spatial` `1.75x–3.45x` vs Numba, `geo_distance` `1.28x–1.33x` vs Numba, `pdf_cleaner` `1.48x–1.54x` vs `g++ -O3`, `pii_scrubber` medium/large `1.32x`/`1.87x` vs `g++ -O3`, `ocr_matcher` `2.83x–5.85x` vs RapidFuzz).
- **2 near ties** (`rag_chunker/medium` `0.995x` [31-rd forced `1.000x`], `rag_chunker/large` `0.995x` [forced `1.007x`]).
- **4 losses** (`quant_backtest/ticks_100k` `0.964x–0.979x` vs Numba due to mandatory checked division & `--fp-mode contract=off`; `pii_scrubber/empty` `0.730x`, `pii_scrubber/short` `0.769x` vs `g++ -O3`; `rag_chunker/small` `0.910x–0.934x` vs C `METH_FASTCALL`).

## Validation & Security

Verified locally on the DCO-signed `v0.3.0/alpha.4-public-rc` release tree (matching validated code checkpoint `checkpoint/v0.3.0-alpha.4` `b0bd0c8`, with Python prerelease version `0.3.0a4`): **416/416** pytest tests, **7,220/7,220** canonical app checks across the 7 canonical applications, **15/15** math/exception parity checks, **M0-v2** positive (`25` cases, `0` failures) and `--no-build` negative controls, offline sdist/wheel (`0.3.0a4`) install & blocked-extension fallback, `PYTHONMALLOC=debug -X dev` teardown, 8-thread RSS stress (`+0.38 MB`), and detached worktree recovery.

## Known Limitations & Release Provenance Notice

- **Separate `examples/numpy_vector` Limitation:** The legacy `examples/numpy_vector/verify.py` script retains `30/34` forced-native fallback mismatches (`python_fallback_slower` on small `< 64` `ndarray` sizes without `force_native=True` and `python_fallback_semantics` preserving `numpy.float64` return semantics rather than coercing to Python `float`) and is explicitly excluded from the `7,220`-check canonical pass count.
- **Modular SDK Boundary:** This `0.3.0a4` wheel/sdist contains **zero** Modular SDK binaries; Modular SDK licensing remains separate (`LICENSE`, `NOTICE`, `docs/THIRD_PARTY_NOTICES.md`), and locally built `.so` artifacts must not be redistributed as Apache-2.0 files.
- **Tag & DCO Provenance Note:** Public GitHub prerelease tag **`v0.3.0a4`** targets this DCO-signed `v0.3.0/alpha.4-public-rc` release tree (`Gaurav Kumar Singh <gorky117@gmail.com>`), kept distinct from the immutable local engineering checkpoint tag `v0.3.0-alpha.4` / `checkpoint/v0.3.0-alpha.4` (`b0bd0c8`) so documentation, `0.3.0a4` metadata, and manifests match the exact release commit.
