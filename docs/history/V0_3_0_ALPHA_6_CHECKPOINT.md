# Mojo Hotloop v0.3.0-alpha.6 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.6-engineering` (local unreleased development version `0.3.0a6.dev0`)
- **Upstream Published Tag Preserved**: `v0.3.0a4` -> `e5e213193e356ad39c6f56e21661f9067fb4ae49` (untouched)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.5` (untouched)
- **Alpha.6 Base Commit**: `d90c8f874971e467266fd0a9c59b5daf7e7ae126` (`v0.3.0/alpha.5` carry-forward atop published `v0.3.0a4`)
- **Toolchain Verified**: `Mojo 1.2.0 (2016d0cd)`, `CPython 3.12.16`, `Linux x86_64` (`--fp-mode contract=off`)

---

## 1. Key Engineering Changes in Alpha.6

1. **Versioning (`d5e7160`)**:
   - Bumped unreleased development version to `0.3.0a6.dev0` in `pyproject.toml`, `hotloop/__init__.py`, `tools/native_ci_preflight.py`, and `.github/workflows/ci.yml` without altering published `v0.3.0a4` assets or tags.

2. **Commercial Hot-Loop Optimization (`0d9226f`)**:
   - Out-of-lined checked error raises (`@no_inline _raise_int_err`, `_raise_math_err`) in `@always_inline` arithmetic helpers (`_checked_lshift`, `_checked_rshift`, `_checked_neg`, `_py_range_len`, `_checked_div`, `_checked_pow`), removing `Error` allocation register pressure inside tight inner loops.
   - Cached direct buffer pointer (`_ptr`) inside `_ByteBuf`, updated only at `__init__` and `_grow`, eliminating per-byte heap vs stack branch overhead.
   - Added flat `guard_funcs` `PyObject **` pointer array, `has_guards` fast skip flag, `HL_LIKELY`/`HL_UNLIKELY` hints, and deferred numpy/array type lookups in `hotloop/_fast_dispatch.c`.
   - **Rejected & reverted experiments** (verified slower or regressive):
     - `@no_inline _capi_record_error(...)` in `except e:` wrapper path regressed `quant_backtest/ticks_100k` to `~450us`.
     - Custom manual C UCS-4 widen loop in `fast_dispatch` regressed `rag_chunker` (`0.658us` vs `PyUnicode_Substring` `0.570us`) due to multi-byte UTF-8 payloads.
     - Removing `@always_inline` on `_native_chunk_document` did not materially change `rag_chunker` cold compile time (`8.28s–9.25s`, dominated inside `mojo build` itself where even `-O0` takes `12.42s`).

3. **Native Compiler Lowering Expansion (`1c2eb55`)**:
   - **String search & prefix/suffix**: Unbounded `str.startswith`/`endswith` across `_ByteSpan` and `_PyStr` (single and tuple literals; bounded/keyword forms remain safely Python fallback); `str.find`, `str.rfind`, `str.rindex` with `ValueError` parity.
   - **Membership (`in` / `not in`)**: Supported for `str`, `range`, local `dict`, homogeneous literal `tuple`, and read-only `list[int|float|bool|str]` / buffer pointers (updated `_borrowed_list_is_read_only` & `_is_ptr_safe_arg` safely).
   - **Local Typed Dictionaries & Dict Comprehensions**: `dict[int|str, int|float|bool|str]` literals, comprehensions, `.get()`, `.pop()`, `.clear()`, `.keys()`, `.values()`, `.items()`, `d[k]` (`HOTLOOP_KEY_ERROR` -> `KeyError`), `len(d)`, `bool(d)`; `dict` arguments/returns remain safely rejected as Python-only.
   - **Ternary `IfExp` (`a if cond else b`)**: Native lowering with short-circuiting, branch bounds propagation, ownership/move handling, and `_origin_expr` scalar identity preservation (promoted `helper_list` in `exception_parity/gate.py` from fallback to native `254/390`, `conditional_expression` in `test_return_provenance_independent.py`, `dict_comp` in `test_unfamiliar_functions.py`, and created `reference/m0-v3/manifest.json` promoting `M0-24` from fallback to native while keeping `reference/m0-v1` and `reference/m0-v2` frozen).
   - **Nested Comprehensions & Bounds**: `List[List[...]]` nested comprehensions with non-copyable borrowed element handling (`_hold_if_needed`), homogeneous tuple iteration, and extended integer interval propagation (`IfExp`, positive-divisor `FloorDiv`, `RShift`, `ord()`, `int()`).

---

## 2. Competitive 20-Case Benchmark Matrix (21-Round Interleaved, Median + p95)

Baseline measured on Alpha.6 starting commit `d90c8f8`; Final measured on Alpha.6 post-Step 3/4/5 clean rebuild:

| Case | Baseline Mojo (Ratio vs Comp) | Alpha.6 Final Mojo | p95 | Competitor | Final Ratio (vs Comp) |
|------|------------------------------|--------------------|-----|------------|-----------------------|
| `quant_backtest/ticks_100k` | `438.897us` (`0.975x`) | **`357.280us`** *(31r paired: `349.013us` = `1.010x`)* | `1108.270us` | `numba`: `352.347us` | **`0.986x`** (`1.010x` paired) |
| `ar_spatial/small` | (`1.875x`) | **`0.497us`** | `0.806us` | `numba`: `0.903us` | **`1.816x`** |
| `ar_spatial/medium` | (`3.181x`) | **`1.457us`** | `3.115us` | `numba`: `4.668us` | **`3.204x`** |
| `ar_spatial/large` | (`3.792x`) | **`11.745us`** | `15.645us` | `numba`: `41.535us` | **`3.536x`** |
| `geo_distance/short` | (`1.324x`) | **`4.580us`** | `4.703us` | `numba`: `6.354us` | **`1.387x`** |
| `geo_distance/medium` | (`1.328x`) | **`43.684us`** | `44.268us` | `numba`: `60.365us` | **`1.382x`** |
| `geo_distance/large` | (`1.338x`) | **`442.440us`** | `465.710us` | `numba`: `626.160us` | **`1.415x`** |
| `pdf_cleaner/small` | (`1.502x`) | **`3.550us`** | `3.978us` | `cpp_O3`: `6.032us` | **`1.699x`** |
| `pdf_cleaner/medium` | (`1.590x`) | **`43.777us`** | `48.344us` | `cpp_O3`: `71.614us` | **`1.636x`** |
| `pdf_cleaner/large` | (`1.540x`) | **`431.245us`** | `468.240us` | `cpp_O3`: `699.210us` | **`1.621x`** |
| `pii_scrubber/empty` | `0.072us` (`0.685x`) | **`0.066us`** | `0.071us` | `cpp_O3`: `0.049us` | **`0.752x`** |
| `pii_scrubber/short` | `0.330us` (`0.900x`) | **`0.281us`** | `0.406us` | `cpp_O3`: `0.292us` | **`1.039x`** |
| `pii_scrubber/medium` | (`1.771x`) | **`28.166us`** | `30.476us` | `cpp_O3`: `49.303us` | **`1.750x`** |
| `pii_scrubber/large` | (`2.273x`) | **`541.350us`** | `572.610us` | `cpp_O3`: `798.080us` | **`1.474x`** |
| `ocr_matcher/small` | (`3.447x`) | **`2.666us`** (`frc 2.421us`) | `3.300us` | `rapidfuzz`: `8.670us` | **`3.252x`** (`frc 2.993x`) |
| `ocr_matcher/medium` | (`2.850x`) | **`34.972us`** (`frc 22.942us`) | `40.843us` | `rapidfuzz`: `104.860us` | **`2.998x`** (`frc 2.856x`) |
| `ocr_matcher/large` | (`5.926x`) | **`112.225us`** (`frc 110.963us`) | `201.850us` | `rapidfuzz`: `619.700us` | **`5.522x`** (`frc 6.159x`) |
| `rag_chunker/small` | `0.760us` (`0.924x`) | **`1.078us`** (`frc 1.002us`) | `1.456us` | `c_ext`: `0.999us` | **`0.927x`** (`frc 0.946x`) |
| `rag_chunker/medium` | (`0.978x`) | **`6.718us`** (`frc 6.851us`) | `8.559us` | `c_ext`: `6.679us` | **`0.994x`** (`frc 1.015x`) |
| `rag_chunker/large` | (`0.991x`) | **`50.817us`** (`frc 50.700us`) | `79.533us` | `c_ext`: `49.393us` | **`0.972x`** (`frc 1.021x`) |

- **Benchmark Peak RSS**: `179,816 KB` (improved vs `182,444 KB` baseline).
- **Unseen Alpha.6 Micro-Benchmarks (Native Mojo vs CPython)**:
  - `two_sum_pair_sum(n=1000)`: `52.217us` (`p95=59.744us`) vs CPython `119.879us` (**`2.30x` speedup**)
  - `nested_comp_tuple_bounds(20x25)`: `11.198us` (`p95=11.711us`) vs CPython `48.146us` (**`4.30x` speedup**)
  - `log_scan_metrics(len=2432)`: `68.488us` (`p95=70.817us`) vs CPython `3.791us` (**`0.06x`**; `_PyStr` eagerly decodes `List[Codepoint]` before linear codepoint search, noted for Alpha.7 byte-scan optimization).

---

## 3. Compile Time & Cache Efficiency (`Step 4`)

- One-time `hotloop_rt.mojoc` precompile (`HOTLOOP_PRECOMPILE=1`): `4,284.4 ms` cold.
- CLI build (`hotloop.cli build --no-verify`) comparisons:
  - `pii_scrubber`: `4557.6 ms` normal vs `3374.3 ms` `.mojoc` (**`-26.0%`**), `1100.9 ms` warm `__mojocache__` hit
  - `pdf_cleaner`: `3362.7 ms` vs `2917.8 ms` (**`-13.2%`**), `975.9 ms` warm hit
  - `ar_spatial`: `3611.5 ms` vs `3233.8 ms` (**`-10.5%`**), `921.9 ms` warm hit
  - `geo_distance`: `3600.9 ms` vs `3334.5 ms` (**`-7.4%`**), `1058.6 ms` warm hit
  - `ocr_matcher`: `3433.2 ms` vs `3246.6 ms` (**`-5.4%`**), `1047.6 ms` warm hit
  - `rag_chunker`: `9216.5 ms` vs `9119.3 ms` (`-1.1%`), `999.0 ms` warm hit
  - `quant_backtest`: `2766.1 ms` normal vs `3025.0 ms` `.mojoc` (`+9.4%` — kept standalone default), `800.8 ms` warm hit
- All `7/7` canonical apps compile cleanly with `HOTLOOP_PRECOMPILE=1` on `Mojo 1.2.0 (2016d0cd)`.

---

## 4. Mandatory Verification Gates (`Step 5`)

- **Full Test Suite (`pytest -q`)**: **`425 passed, 0 failed`** (`305.32s`).
- **7 Canonical App Verifies (`7,220` checks total)**: `quant_backtest` (`1117/1117`), `pii_scrubber` (`1019/1019`), `rag_chunker` (`1020/1020`), `ocr_matcher` (`1020/1020`), `geo_distance` (`1014/1014`), `ar_spatial` (`1010/1010`), `pdf_cleaner` (`1020/1020`) — **`7,220/7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector` Check (Reported Separately)**: Freshly built under Alpha.6, ran `34` checks with `30` backend-policy mismatches (`12` `python_fallback_slower` + `18` `python_fallback_semantics` from default collection FFI / provenance limits) and **`0` numeric value mismatches**.
- **M0-v3 Positive & Negative Controls (`tools/run_m0_reference.py`)**:
  - Positive (`reference/m0-v3/manifest.json`): **`25/25`** passed (`build_success=25`, `default_native=15`, `forced_native=20`, `failures=[]`).
  - Negative (`--no-build`): Failed cleanly as expected with `55` required-native refusal failures.
- **Exception Parity (`tests/test_exception_parity.py`)**: `390` rows (`A=254, B=113, C=23, D=0` mismatches).
- **Math Semantics (`tools/check_math_semantics.py`)**: `15/15` cases, `0` mismatches (`release_blocked: false`).
- **Cache Invalidation & Toolchain Security (`audit/test_cache_invalidation.py`)**: `6/6` passed.
- **Native CI Preflight & Benchmark Reports**: Both `tools/native_ci_preflight.py` (in isolated wheel venv) and `benchmarks/generate_benchmark_reports.py --check` passed.
- **Packaging, Offline Install, Leaks & Worktree**:
  - Built `mojo_hotloop-0.3.0a6.dev0-cp312-cp312-linux_x86_64.whl` and `mojo_hotloop-0.3.0a6.dev0.tar.gz` offline; installed offline (`--no-index --no-deps`) into clean venv and passed native + fallback smoke tests.
  - Under `PYTHONMALLOC=debug -X dev`: `20,000` native `quant_backtest` calls (`RSS 28,996 KB -> 28,996 KB`, delta `0 KB`), `10,000` native `pii_scrubber` calls (`RSS 29,252 KB -> 29,252 KB`, delta `0 KB`), `4`-thread concurrent execution passed, and `tests/test_alpha6_unseen.py` (`5/5`) passed.
  - Detached worktree (`git worktree add --detach`) verified `tests/test_cli.py` (`5/5`).

---

## 5. Remaining Limitations & Alpha.7 Backlog

1. **`str.find` / `rfind` / `in` Byte-Scan Fast Path**: Replace eager `_PyStr` codepoint-array decode with lazy two-way ASCII/UTF-8 byte scanning when indexing/finding on large strings (`log_scan_metrics` currently `0.06x` vs CPython's C `memmem`).
2. **`pii_scrubber/empty` (~17ns) & `rag_chunker/small` (~7%)**: Further trim dispatch call/staleness overhead and small-payload UTF-8 specialization in `_fast_dispatch.c`.
3. **Legacy `examples/numpy_vector`**: Requires expanding `list[float]` return provenance/buffer aliasing analysis for `exponential_decay_filter`.
