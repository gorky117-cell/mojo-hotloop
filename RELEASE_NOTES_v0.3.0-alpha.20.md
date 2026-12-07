# Mojo Hotloop `v0.3.0-alpha.20` — Release Notes (DRAFT — Pending Founder Authorization)

> **Status:** **CANDIDATE PRERELEASE — NOT YET AUTHORIZED FOR PUBLIC RELEASE**  
> **Evaluated Branch / Metadata:** `v0.3.0/alpha.20-engineering` (`0.3.0a20.dev0`, frozen code/test commit `33a784b`)  
> **Prior Published Prerelease (Immutable):** [`v0.3.0a4`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a4) (`e5e21319`)  
> **Target Public Prerelease Tag (Upon Approval Only):** `v0.3.0a20` (Python distribution `mojo-hotloop==0.3.0a20`, Experimental Developer Preview)  
> **Consolidated Engineering Audit:** [`docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md`](docs/V0_3_0_ALPHA_20_RELEASE_READINESS_AUDIT.md)

---

## Executive Summary (`v0.3.0a4` → `v0.3.0-alpha.20` Candidate)

This candidate prerelease consolidates **16 engineering increments (`Alpha.5` through `Alpha.20`, `85+` DCO-signed commits)** built cumulatively atop published `v0.3.0a4`:

- **Beats `v0.3.0a4` on `20/20` canonical benchmark cases** in controlled paired measurement (`geo_distance` **2.38x–2.75x**, `ocr_matcher` **1.23x–1.62x**, `pii_scrubber/empty,short` **1.20x–1.31x**, `pdf_cleaner` **1.10x–1.25x**, `quant_backtest` **1.07x**, `rag_chunker` **1.02x–1.07x**, `ar_spatial` **1.03x–1.05x**).
- **Fixes NumPy Contiguous Buffer & Return Parity:** Upgrades `examples/numpy_vector/verify.py --mode both` from `30/34` fallback mismatches in `v0.3.0a4` to **`34/34` passed (`0` mismatches)**, lowers loop buffer admission threshold (`16 -> 4`), adds fast C NumPy scalar boxing (`hl_box_numpy_scalar`), and delivers 4-wide AVX2 SIMD across `abs()`, 2-arg `min`/`max`, `math.hypot`, `math.exp`, `math.log`, `argmin`/`argmax`/`minval`/`maxval`, and loop-local `for x in arr:`.
- **Substantially Broadens Safe Native Python Coverage:** Adds zero-copy `_StrView` & lazy `_PyListStrView` lowering, `_StrView` DP promotion (`ocr_matcher`), `str` methods (`strip`/`split`/`rsplit`/`splitlines`/`replace`/`partition`/`rpartition`/`removeprefix`/`removesuffix`/`zfill`/`ljust`/`rjust`/`center`/`capitalize`/`swapcase`/ASCII predicates), `IfExp`, `sorted()`, `reversed()`, `list.count`/`index`, `pow(a, b)`, `round(x)`, `divmod(int, int)`, `hex`/`bin`/`oct`, `math.trunc`/`math.fabs`, `int(s, base)`, local typed `dict` literals/comprehensions, `f`-string format specifiers (`PyOS_double_to_string`), and stack-allocated homogeneous `[val] * n` DP lists.
- **Maintains Strict Offline Safety & Correctness:** **502** passing pytest tests (`0` failed, `0` skipped), **7,220/7,220** canonical checks, **25/25** `M0-v3` (`15` default native, `20` forced native), **15/15** math semantics parity, **`PYTHONMALLOC=debug -X dev`** `80,000`-call leak plateau (`+384 KB` RSS), **`-fsanitize=address,undefined` (`46/46`) + LSan (`rc=0`)**, and zero bundled Modular SDK binaries in wheel or sdist.

---

## Verified Benchmark Highlights (`33a784b`, CPython `3.12.16`, Mojo `1.2.0`, Ubuntu 24.04 WSL2)

- **vs CPython `3.12.16`:** Wins `20/20` canonical cases (`1.74x`–`190.6x`), `14/14` real-world pipelines (`2.08x`–`60.84x`), `9/9` Alpha.19 holdouts (`8.13x`–`620.3x`), and `6/6` Alpha.20 NumPy SIMD holdouts (`32.96x`–`400.31x`).
- **vs Audited Codon `0.20.8`:** Wins `20/20` vs `--pyext` (`1.08x`–`50.4x`) and `20/20` vs `@codon.jit` (`1.09x`–`382x`).
- **vs Domain Specialists (`21r` / `31r`):**
  - `quant_backtest/ticks_100k`: **`383.965us`** vs Numba `384.007us` (**`1.000x`** tie in 31r interleaved).
  - `ar_spatial` (`small`/`medium`/`large`): **`0.535us` / `1.787us` / `15.000us`** (**`1.83x`–`3.20x`** vs Numba, **`50.2x`–`69.2x`** vs NumPy).
  - `geo_distance` (`short`/`medium`/`large`): **`2.217us` / `18.757us` / `181.595us`** (**`2.91x`–`3.36x`** vs Numba, **`3.26x`–`13.91x`** vs NumPy).
  - `pdf_cleaner` (`small`/`medium`/`large`): **`3.306us` / `35.235us` / `351.620us`** (**`1.64x`–`1.79x`** vs `g++ -O3`, **`39.4x`–`43.5x`** vs `regex`).
  - `pii_scrubber` (`medium`/`large`): **`25.987us` / `318.065us`** (**`1.47x`–`1.51x`** vs `g++ -O3`, **`37.4x`–`37.6x`** vs `regex`).
  - `ocr_matcher` (`small`/`medium`/`large`): **`1.169us` / `11.978us` / `39.062us`** (**`3.38x`–`9.26x`** vs RapidFuzz `3.14.6`).
  - `rag_chunker` (`medium`/`large`, 31r): **`4.535us` / `37.305us`** (**`1.001x` / `1.003x`** vs hand-written C `METH_FASTCALL` extension).
- **Remaining Close Specialist Gaps (`31r`):** `pii_scrubber/empty` (`0.0544us` vs `cpp_O3 0.0445us`, **`0.819x`**), `pii_scrubber/short` (`0.2484us` vs `cpp_O3 0.2260us`, **`0.910x`**), `rag_chunker/small` (`0.6069us` vs `c_ext 0.5976us`, **`0.985x`**).

---

## Platform, Installation & Dependencies

- **Qualified Native Host:** Linux `x86_64`, little-endian, 64-bit GIL-enabled CPython **`3.12.16`** (30-bit `PyLong`) + independently installed external **Mojo `1.2.0` (`2016d0cd`)** (`mojo`, `mojo-compiler`, `mojo-lldb-libs`).
- **AVX2 Acceleration:** Dynamically gated at runtime via CPUID + OSXSAVE + XCR0 `0x6` + AVX2 (`HOTLOOP_NO_AVX2=1` scalar override supported cleanly).
- **Base Python Dependencies:** None (`dependencies = []`); `numpy>=1.24` is optional (`[numpy]` / `[dev]`).
- **Artifacts Inspected (`0.3.0a20.dev0`):** Wheel (`308,867 B`, `22` files) and sdist (`364,216 B`, `93` files) contain zero Modular SDK binaries and degrade safely to `python_fallback` on machines without Mojo/NumPy or CPython 3.12 native extension ABI.
- **Upgrade Note from `v0.3.0a4`:** Delete or allow automatic rebuild of existing `__mojocache__/` directories and `HOTLOOP_RUNTIME_CACHE_DIR` `.mojoc` caches; `hotloop` binds compiler version and compiler source hashes into manifests and invalidates stale artifacts safely.

---

## Known Limitations & Publication Gate

1. **Experimental Prerelease:** Qualified specifically for Linux `x86_64` GIL CPython `3.12.16` + Mojo `1.2.0`; other OSes, architectures, free-threaded CPython, or unsupported Python features (`dict` param/return, `set`, arbitrary classes, `yield`, `try`/`except`, `*args`/`**kwargs`, `math.floor`/`math.ceil`, 2-arg `round`) fall back safely to Python.
2. **Pre-Publication Steps Required Upon Approval:** Cut dedicated candidate RC branch (e.g., `v0.3.0/alpha.20-public-rc`), bump `0.3.0a20.dev0 -> 0.3.0a20`, finalize these notes (removing `DRAFT`), pass GitHub-hosted `.github/workflows/ci.yml` (`python-tests` and `native-verification`), and tag/publish `v0.3.0a20` only on explicit founder authorization.
