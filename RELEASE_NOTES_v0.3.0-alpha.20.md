# Mojo Hotloop `v0.3.0-alpha.20` — Release Notes (Experimental Developer Preview — Pending Founder Authorization)

> **Status:** **LOCAL PUBLIC RELEASE CANDIDATE (`v0.3.0/alpha.20-public-rc`) — NOT YET PUBLISHED ON GITHUB OR PYPI**  
> **Python Distribution:** `mojo-hotloop==0.3.0a20` (`mojo_hotloop-0.3.0a20-cp312-cp312-linux_x86_64.whl` + `mojo_hotloop-0.3.0a20.tar.gz`)  
> **Base Checkpoint:** `checkpoint/v0.3.0-alpha.20` (`5a904842e1766617d2dd9ca5ce606defba82dde8`; frozen implementation commit `33a784b0556dee800344630582a5a212805e0aca`)  
> **Prior Published Prerelease (Immutable):** [`v0.3.0a4`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a4) (`e5e21319`)  
> **Target Public Prerelease Tag (Upon Founder Approval Only):** `v0.3.0a20` (Experimental Developer Preview — **not production-certified**)  
> **Release Preflight Audit & Scorecard:** [`docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md`](docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md)

---

## Executive Summary (`v0.3.0a4` → `v0.3.0-alpha.20`)

`v0.3.0a20` consolidates **16 engineering increments (`Alpha.5` through `Alpha.20`, `86+` DCO-signed commits)** built cumulatively atop published `v0.3.0a4`:

- **Beats `v0.3.0a4` on `20/20` canonical benchmark cases** in controlled paired measurement (`geo_distance` **2.381x–2.750x**, `ocr_matcher` **1.229x–1.616x**, `pii_scrubber/empty,short` **1.202x–1.311x**, `pdf_cleaner` **1.103x–1.247x**, `quant_backtest` **1.065x**, `rag_chunker` **1.020x–1.067x**, `ar_spatial` **1.027x–1.055x**).
- **Closes `Alpha.18`–`Alpha.19` Regression Evidence Gap:** Balanced Latin-square `6`-trial x `21`-round paired verification (`126` rounds/version/case) confirms `Alpha.20` preserves `Alpha.19` AVX2 `geo_distance` gains (**`2.285x–2.751x`** vs `Alpha.18`) and `ocr_matcher` gains (**`1.077x–1.135x`**), delivers **`+12.7%` to `+14.2%`** faster `pdf_cleaner` over `Alpha.18`, and eliminates previously misattributed alternation noise on `rag_chunker` and `ar_spatial`.
- **Fixes Contiguous NumPy Buffer & Return Parity:** Upgrades `examples/numpy_vector/verify.py --mode both` from `30/34` fallback mismatches in `v0.3.0a4` to **`34/34` passed (`0` mismatches)**, lowers loop buffer admission threshold (`16 -> 4`), adds C `hl_box_numpy_scalar` return parity and `ptr_buffer_only` provenance, and adds 4-wide AVX2 SIMD across `abs()`, 2-arg float `min`/`max`, `math.hypot`, `math.exp`, `math.log`, `argmin`/`argmax`/`minval`/`maxval`, and loop-local `for x in arr:`.
- **Substantially Expands Native Python Language Coverage:** Zero-copy UTF-8 `_StrView` & lazy `_PyListStrView` lowering, `_StrView` DP promotion (`ocr_matcher`), full `str` method suite (`strip`/`lstrip`/`rstrip`, `split`/`rsplit`/`splitlines`, `replace`, `partition`/`rpartition`, `removeprefix`/`removesuffix`, `zfill`/`ljust`/`rjust`/`center`/`capitalize`/`swapcase`, ASCII predicates), `IfExp`, `sorted()`, `reversed()`, `list.count`/`index`, `pow(a, b)`, `round(x)`, `divmod(int, int)`, `hex`/`bin`/`oct`, `math.trunc`/`math.fabs`, `int(s, base)`, local typed `dict` literals/comprehensions, `f`-string format specifiers (`PyOS_double_to_string`), and `[val] * n` stack-allocated DP lists (`stack_allocation[128, T]`).
- **Hardened Dispatcher, Cache Security & Safety Verification:** `CLOCK_MONOTONIC_COARSE` cache freshness checking, fixed-scalar dispatcher fast path, `flock` incremental staging with `O_NOFOLLOW`/hardlink/FIFO/owner verification, **502** passing pytest tests, **7,220/7,220** canonical checks, **25/25** `M0-v3`, **15/15** math semantics parity, **`PYTHONMALLOC=debug -X dev`** leak plateau (`80,000` calls), **`-fsanitize=address,undefined` (`46/46`) + LSan (`rc=0`)**, and zero Modular SDK files inside wheel or sdist.

---

## Verified Benchmark Highlights (`33a784b`, CPython `3.12.16`, Mojo `1.2.0`, Ubuntu 24.04 WSL2)

- **vs CPython `3.12.16`:** Wins `20/20` canonical cases (`1.74x`–`190.6x`), `14/14` real-world pipelines (`2.08x`–`60.84x`), `8/8` additional historical holdouts (`1.44x`–`91.44x`), `9/9` Alpha.19 holdouts (`8.13x`–`620.3x`), and `6/6` Alpha.20 NumPy SIMD holdouts (`32.96x`–`400.31x`).
- **vs Audited Exaloop Codon `0.20.8` (`--pyext` / `@codon.jit`):** Wins `20/20` vs `--pyext` (`1.08x`–`50.4x`) and `20/20` vs `@codon.jit` (`1.09x` on `quant_backtest` vs 31r Mojo, up to `384.8x` elsewhere; in 21r `quant_backtest`, `@codon.jit` was `375.055us` vs Mojo `398.525us`). Standalone `codon build` baselines are reported separately (`rag_chunker/medium,large` and `ar_spatial/small` are faster in standalone non-CPython Codon).
- **vs Domain Specialists (`21r` / `31r`):**
  - `quant_backtest/ticks_100k`: **`383.965us`** vs Numba `384.008us` (**`1.000x`** tie at `31r`).
  - `ar_spatial` (`small`/`medium`/`large`): **`0.535us` / `1.787us` / `15.000us`** (**`1.83x`–`3.20x`** vs Numba, **`50.2x`–`69.2x`** vs NumPy).
  - `geo_distance` (`short`/`medium`/`large`): **`2.217us` / `18.757us` / `181.595us`** (**`2.91x`–`3.36x`** vs Numba, **`3.26x`–`13.91x`** vs NumPy).
  - `pdf_cleaner` (`small`/`medium`/`large`): **`3.306us` / `35.235us` / `351.620us`** (**`1.64x`–`1.79x`** vs `g++ -O3`, **`39.4x`–`43.5x`** vs `regex`).
  - `pii_scrubber` (`medium`/`large`): **`25.987us` / `318.065us`** (**`1.47x`–`1.51x`** vs `g++ -O3`, **`37.4x`–`37.6x`** vs `regex`).
  - `ocr_matcher` (`small`/`medium`/`large`): **`1.169us` / `11.978us` / `39.062us`** (**`3.38x`–`9.26x`** vs RapidFuzz `3.14.6`).
  - `rag_chunker` (`medium`/`large`, 31r): **`4.5353us` / `37.3050us`** (**`1.001x` / `1.003x`** vs hand-written C `METH_FASTCALL` extension).
- **Remaining Close Specialist Losses (`31r`):** `pii_scrubber/empty` (`0.0544us` vs `cpp_O3 0.0445us`, **`0.819x`**), `pii_scrubber/short` (`0.2484us` vs `cpp_O3 0.2260us`, **`0.910x`**), `rag_chunker/small` (`0.6069us` vs `c_ext 0.5976us`, **`0.985x`**). No claim of universal compiler superiority is made.

---

## Disclosures, Compatibility Boundaries & Limitations

1. **Experimental Prerelease & No Independent Production Validation:** `v0.3.0a20` is an experimental developer preview that has not undergone independent third-party production certification. Hosted GitHub Actions CI (`python-tests`, `native-verification`) has **not** yet been run on `v0.3.0/alpha.20-public-rc`.
2. **Platform, CPython & Mojo Requirements:** Native execution requires **64-bit little-endian Linux `x86_64`**, **GIL-enabled CPython `3.12.16`** (30-bit `PyLong` digits), and independently installed **Mojo `1.2.0` (`2016d0cd`)** (`mojo`, `mojo-compiler`, `mojo-lldb-libs`). Windows, macOS, ARM/non-x86_64, free-threaded Python, or other CPython patch levels automatically fall back to Python (`HotloopFallbackWarning`) or raise `HotloopNativeExecutionError` under `strict=True`.
3. **Supported Python Subset & Native vs Fallback:** Functions require explicit parameter and return annotations inside the supported AST subset. Unsupported features (`dict` parameter/return annotations, `set`, `frozenset`, classes, `yield`, `try`/`except`, `with`, `*args`/`**kwargs`, `math.floor`/`math.ceil`, 2-arg `round()`, bounded `startswith`/`endswith`, aliased stdlib bindings, unproven aliased returns) trigger safe Python fallback (`python_fallback*` counters observable via `inspect_dispatch(fn)`) or strict refusal.
4. **NumPy Supported-Subset Limitations:** Only **1D C-contiguous `float64`/`int64` `numpy.ndarray` / `array.array` / `memoryview`** buffers (`len >= 4` with loops, or `force_native=True` loops) execute natively via live PEP-3118 buffer pinning; multi-dimensional, strided, unaligned, non-native-endian, unsupported-dtype, `len <= 3`, or mutating arrays fall back safely to NumPy/Python semantics.
5. **AVX2 & Scalar Fallback Behavior:** 4-wide SIMD transcendental/math calls (`libmvec` `_ZGVdN4v_*`, `_ZGVdN4vv_*`) are gated at runtime via CPUID + OSXSAVE + XCR0 `0x6` + AVX2. Hosts lacking AVX2/OSXSAVE (or runs setting `HOTLOOP_NO_AVX2=1`) transparently execute verified scalar `libm` loops with identical exception/domain parity.
6. **Compilation, Caching & Dependencies:** Offline compilation (`hotloop build file.py --engine=ast`) writes SHA-256-verified caches in owner-checked, symlink-free `__mojocache__/` directories (and optional `HOTLOOP_PRECOMPILE=1` `.mojoc` runtime caches). Base runtime dependencies are empty (`dependencies = []`, optional `numpy>=1.24`). Wheel and sdist contain **zero** Modular SDK binaries; locally compiled `.so` artifacts dynamically link user-installed Modular SDK libraries and must **not** be redistributed (`docs/THIRD_PARTY_NOTICES.md`). Delete/rebuild pre-existing caches when upgrading from `v0.3.0a4`.
