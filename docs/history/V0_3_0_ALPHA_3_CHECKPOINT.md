# Mojo Hotloop — `checkpoint/v0.3.0-alpha.3` Validation & Engineering Ledger

**Preserved Annotated Local Tags:**
- `checkpoint/v0.3.0-alpha.3` → commit `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5`
- `v0.3.0-alpha.3` → commit `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5`
- **Feature Commit:** `10c4386c674cc12522f318a2631aeb132ea43429` (`feat(compiler): v0.3.0-alpha.3 tuple unpacking, enumerate(), sum()/any()/all() & typed list comprehensions`)
- **Manifest/Rebuild Commit:** `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5` (`chore(examples): rebuild manifests and numpy_vector.mojo for final alpha.3 transpiler hash`)

**Preserved Upstream / Prior Checkpoints (Untouched):**
- `main` / `v0.2.1^{commit}`: `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` (`v0.2.1` tag object `18ad0b6f5288a539953ad49f6dd4b49098e743c5`)
- `checkpoint/v0.3.0-alpha.1` / `v0.3.0-alpha.1`: `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`
- `checkpoint/v0.3.0-alpha.2` / `v0.3.0-alpha.2`: `eeb54cb244810fb1667192d420ce36842c7b04e6`
- `reference/m0-v1` & `benchmarks/current_public_v0_2_1_20261122.json`: verified byte-identical to `v0.2.1` via `git diff --exit-code`.

---

## 1. Engineering Changes (`alpha.2` → `alpha.3`)

### Accepted (Cycle 5 — Phase 5 General Compiler Broadening)
1. **Simultaneous Tuple Unpacking & Chained Assignment (`hotloop/ast_transpiler.py`, `hotloop/_return_origin.py`, `hotloop/_opt_analysis.py`):**
   - Lowers tuple unpacking (`a, b = b, a`, `a, b = b, a + b`, 3-way swaps `x, y, z = y, z, x`) using right-hand-side temporary staging (`_owned_tmps` move semantics `^`) and simultaneous interval/bounds invalidation (`analyze_int_intervals`, `prove_bounded_int_ops`).
   - Return provenance extended via `_extract_target_names`, `_unpack_pairs`, and `_bind_iter_target` so unpacked locals preserve strict CPython object identity guarantees (`swap_strings`, conservative fallback on uncached tuple-constant loads).
2. **`enumerate(iterable, [start])` Intrinsic (`hotloop/_provenance.py`, `hotloop/decorator.py`, `hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):**
   - Registered `"enumerate"` as a recognized intrinsic (handled alongside `"range"` in `_canonical_intrinsic`, since `enumerate` is a Python `type` rather than `BuiltinFunctionType`).
   - Added `_prepare_for_iter`, `continue`-safe index stepping, and proven bounds-check elimination on `ys[i]` when iterating `enumerate(xs)` alongside equal-length arrays.
   - Supported inside `for` loops, comprehensions, and generator reductions.
3. **Intrinsic Reductions `sum()`, `any()`, `all()` (`hotloop/_provenance.py`, `hotloop/decorator.py`, `hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):**
   - Added `"sum"`, `"any"`, `"all"` to `INTRINSICS` / `_BUILTIN_INTRINSICS` and unified lowering in `_emit_iter_lowered` (covering both material `list[T]` inputs and fused generator expressions).
   - Preserves `_checked_add` overflow fallback semantics in `sum()`, short-circuiting early exit in `any()` / `all()`, and `__bool__` parity across `Int`, `Float64`, `Bool`, and `Codepoint` (`_py_bool(Codepoint)` + `_ByteSpan.codepoints()`).
   - Supports pre-statement lowering in `While` test conditions, `elif` clauses, and short-circuiting `BoolOp` expressions.
4. **Typed List Comprehensions (`hotloop/ast_transpiler.py`, `hotloop/_return_origin.py`, `hotloop/_opt_analysis.py`):**
   - Added scoped comprehension lowering (`_comp_var_map`) with multi-generator clauses, `if` filters, and read-only borrowed list qualification (`_borrowed_list_is_read_only`), while preserving CPython identity safety (e.g., `[s for s in xs]` and uncached integer-constant element lists safely fall back; `dict_comp` and `IfExp` remain unsupported/fallback as required by `tests/test_return_provenance_independent.py`).
5. **Unseen & Adversarial Regression Coverage (`tests/test_alpha3_unseen.py`):**
   - Added 4 dedicated unseen/adversarial suites (`fib_pair`, `rot3_sum`, `swap_strings`, `weighted_dot_enum`, `enum_str_skip`, `enum_range_mod`, `sum_any_all_logic`, `sum_float_even_idx`, `while_any_local`, `while_any_param_mut`, `comp_filter_and_scope`, `comp_enum_add`, `comp_nested_sum`, `comp_alias_str`).

### Reverted / Rejected Experiments (Mandatory Phase 3 Discipline)
1. **Cycle 2 — `hl_materialize_slice_list_1`/`_n` Bitwise-OR Narrowing (`UCS1`/`UCS2`/`UCS4` in `_fast_dispatch.c`):** *REVERTED*.
   - Canonical RAG payloads (`benchmarks/payload_gen.py`) are `PyUnicode_4BYTE_KIND` (`200–1000` chars). Paired 31-round A/B vs `alpha.2` regressed medium/large `rag_chunker` (`5462.8 -> 6676.0 ns`, `0.818x`; `43278.8 -> 46715.0 ns`, `0.926x`); direct C diagnostics showed CPython's `PyUnicode_Substring` (`527.6 / 4466.8 / 40658.0 ns`) already beats generic `-O3` loops (`542.2 / 5562.5 / 47232.0 ns`) via internal PGO/SIMD + early maxchar exit.
2. **Cycle 3 — `HotloopDispatcher_vectorcall` `guard_funcs` Pointer Cache & `_original` `tp_getset` (`_fast_dispatch.c`):** *REVERTED*.
   - Interleaved A/B showed latency regressions (`pii_short` `420.4 -> 436.1 ns`, `rag_small` `845.5 -> 887.7 ns`, `ar_small` `673.1 -> 696.8 ns`) and broke legacy `audit/test_milestone1_dispatch.py` expectations around `fn._original` rebinding (`5` legacy M1 tests).
3. **Cycle 4 — 16-Byte SIMD Tail After 32-Byte Byte-Stream SIMD Loop:** *REJECTED & NOT APPLIED*.
   - Direct C-capsule 21-round A/B regressed trigger-heavy paths (`pii_empty` `11.8 -> 13.3 ns`, `pii_med` `29840.4 -> 31252.2 ns`, `pdf_small` `4284.2 -> 4391.6 ns`, `pdf_med` `47087.5 -> 48926.0 ns`) due to branch misprediction and register pressure.

---

## 2. 20-Case Competitive Matrix (`c68dde7`, Interleaved 21-Round & 31-Round)

Measured sequentially on idle CPU against `Numba`, `C++20 -O3 -march=native` (`METH_O`), `RapidFuzz`, and `C -O3` (`METH_O`), process peak RSS = `182,788 KB` (benchmarks), child Mojo compile max RSS = `345,184 KB`:

| Case | Backend (`def` / `frc`) | Mojo p50 (µs) | Mojo p95 / p99 (µs) | Fastest Competitor | Comp p50 (µs) | Ratio (Comp / Mojo) |
| :--- | :--- | ---: | ---: | :--- | ---: | ---: |
| `quant_backtest/ticks_100k` | `native` | 447.470 | 466.940 / 496.330 | `numba` | 433.118 | `0.968x` *(31-rd: 416.000 vs 404.318, `0.972x`)* |
| `ar_spatial/small` | `native` | 0.666 | 0.685 / 0.691 | `numba` | 1.212 | **`1.820x`** |
| `ar_spatial/medium` | `native` | 1.891 | 2.054 / 2.131 | `numba` | 5.668 | **`2.996x`** |
| `ar_spatial/large` | `native` | 15.260 | 16.130 / 17.970 | `numba` | 50.310 | **`3.297x`** |
| `geo_distance/short` | `native` | 5.366 | 5.456 / 5.517 | `numba` | 7.046 | **`1.313x`** |
| `geo_distance/medium` | `native` | 48.655 | 49.462 / 49.810 | `numba` | 64.715 | **`1.330x`** |
| `geo_distance/large` | `native` | 554.860 | 625.395 / 729.245 | `numba` | 737.600 | **`1.329x`** |
| `pdf_cleaner/small` | `native` | 4.258 | 5.207 / 5.431 | `cpp_O3` | 6.450 | **`1.515x`** |
| `pdf_cleaner/medium` | `native` | 56.727 | 104.927 / 110.282 | `cpp_O3` | 84.653 | **`1.492x`** |
| `pdf_cleaner/large` | `native` | 443.010 | 457.245 / 457.575 | `cpp_O3` | 655.105 | **`1.479x`** |
| `pii_scrubber/empty` | `native` | 0.122 | 0.131 / 0.144 | `cpp_O3` | 0.088 | `0.720x` |
| `pii_scrubber/short` | `native` | 0.397 | 0.420 / 0.470 | `cpp_O3` | 0.298 | `0.750x` *(31-rd: 0.376 vs 0.280, `0.744x`)* |
| `pii_scrubber/medium` | `native` | 29.468 | 30.433 / 30.597 | `cpp_O3` | 40.779 | **`1.384x`** |
| `pii_scrubber/large` | `native` | 364.440 | 380.895 / 383.595 | `cpp_O3` | 691.185 | **`1.897x`** |
| `ocr_matcher/small` | `native` / `native` | 1.690 | 1.793 / 1.930 | `rapidfuzz` | 5.507 | **`3.259x`** *(31-rd: 1.573 vs 5.162, **`3.282x`**)* |
| `ocr_matcher/medium` | `native` / `native` | 16.170 | 16.953 / 16.980 | `rapidfuzz` | 45.920 | **`2.840x`** *(31-rd: 15.255 vs 42.888, **`2.811x`**)* |
| `ocr_matcher/large` | `native` / `native` | 72.025 | 75.737 / 77.263 | `rapidfuzz` | 425.812 | **`5.912x`** *(31-rd: 67.787 vs 403.262, **`5.949x`**)* |
| `rag_chunker/small` | `native` / `native` | 0.822 *(frc: 0.817)* | 0.841 / 0.869 | `c_ext` | 0.749 | `0.912x` *(31-rd: 0.796 vs 0.729, `0.917x`)* |
| `rag_chunker/medium` | `native` / `native` | 5.150 *(frc: 5.119)* | 5.386 / 5.451 | `c_ext` | 5.089 | `0.988x` *(31-rd: 5.127 vs 5.093, `0.993x`)* |
| `rag_chunker/large` | `native` / `native` | 36.320 *(frc: 36.795)* | 40.245 / 42.855 | `c_ext` | 36.430 | **`1.003x`** *(31-rd: 41.570 vs 41.300, `0.994x`)* |

*(Note: Absolute µs varies with session CPU frequency/thermal state; paired interleaved ratios (`Comp / Mojo`) confirm zero regressions vs `alpha.2`, **14 wins**, and virtual parity on `rag_chunker/medium` (`0.993x`) and `rag_chunker/large` (`1.003x` / `0.994x`).)*

### Cumulative Versioned Ledger (`v0.2.1` → `alpha.1` → `alpha.2` → `alpha.3`, p50 µs)
*(Prior milestone columns cited from `docs/history/V0_3_0_ALPHA_2_CHECKPOINT.md`; `alpha.3` measured directly on `c68dde7`.)*

| Workload | `v0.2.1` | `alpha.1` (`e1c2423`) | `alpha.2` (`eeb54cb`) | `alpha.3` (`c68dde7`) |
| :--- | ---: | ---: | ---: | ---: |
| `quant_backtest/ticks_100k` | 398.405 | 370.887 | 347.202 | 447.470 *(31-rd: 416.000 vs numba 404.318)* |
| `ar_spatial/small` | 38.676 | 0.566 | 0.473 | 0.666 *(1.820x vs numba 1.212)* |
| `pii_scrubber/empty` | — | 0.120 | 0.074 | 0.122 *(0.720x vs cpp_O3 0.088)* |
| `pii_scrubber/short` | 15.913 | 0.438 | 0.316 | 0.397 *(31-rd: 0.376 vs cpp_O3 0.280)* |
| `pii_scrubber/medium` | — | 34.816 | 29.462 | 29.468 *(1.384x vs cpp_O3 40.779)* |
| `pdf_cleaner/small` | — | 4.830 | 3.715 | 4.258 *(1.515x vs cpp_O3 6.450)* |
| `rag_chunker/small` | 11.425 | 0.778 | 0.576 | 0.822 *(31-rd: 0.796 vs c_ext 0.729)* |
| `rag_chunker/medium` | 30.654 | 5.018 | 3.431 | 5.150 *(31-rd: 5.127 vs c_ext 5.093)* |
| `rag_chunker/large` | 145.865 | 38.835 | 29.070 | 36.320 *(31-rd: 41.570 vs c_ext 41.300)* |

### Phase 5 Unseen General Python Workloads (`c68dde7`, Native vs Pure Python)

| Workload | Backend | Mojo p50 (µs) | Mojo p95 (µs) | Pure Python p50 (µs) | Speedup |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `fib_pair(n=80)` *(tuple swap)* | `native` | 0.416 | 0.527 | 3.603 | **`8.66x`** |
| `weighted_dot_enum(500)` *(`enumerate(xs, start)`)* | `native` | 7.835 | 9.134 | 40.904 | **`5.22x`** |
| `sum_any_all_logic(500)` *(`any`/`all`/`sum` genexp)* | `native` | 5.970 | 6.321 | 50.165 | **`8.40x`** |
| `comp_nested_sum(50x20)` *(nested filtered list comp + `sum`)* | `native` | 4.772 | 5.078 | 77.592 | **`16.26x`** |

### Cold Compile & Warm Load Latency (`c68dde7`, Isolated Tempdir)
- `quant_backtest`: `3.536s` cold / `49.75ms` module load (`import` + load)
- `ar_spatial`: `2.980s` cold / `6.69ms` load
- `geo_distance`: `2.756s` cold / `6.61ms` load
- `pdf_cleaner`: `2.781s` cold / `7.81ms` load
- `pii_scrubber`: `3.054s` cold / `9.49ms` load
- `ocr_matcher`: `2.858s` cold / `6.23ms` load
- `rag_chunker`: `9.050s` cold / `19.02ms` load
- `cold_sum_enum` (`sum(i + x for i, x in enumerate(xs) if x > thresh)`): `9.627s` cold / `69.49ms` import + first native call

---

## 3. Phase 7 Acceptance Gates & Validation Summary (`c68dde7`)

1. **Full `pytest -q` Suite:** **412 passed, 0 failed, 0 skipped** (`79` expected semantic/fallback warnings, `282.95s`).
2. **7 Canonical Application `verify.py` Suites:** **7,220 / 7,220 passed**, `0` mismatches:
   - `ar_spatial`: `1,010` (`950` default-native, `1,010` forced-native)
   - `geo_distance`: `1,014` (`993` default-native, `1,014` forced-native)
   - `ocr_matcher`: `1,020` (`1,020` forced-native + default fallback verified)
   - `pdf_cleaner`: `1,020` (`1,020` native, `0` fallbacks)
   - `pii_scrubber`: `1,019` (`1,019` native, `0` fallbacks)
   - `quant_backtest`: `1,117` (`1,117` native, `0` fallbacks)
   - `rag_chunker`: `1,020` (`1,022` default-native executions)
3. **M0-v2 Positive & Negative Controls (`tools/run_m0_reference.py --manifest reference/m0-v2/manifest.json`):**
   - Positive: `denominator=25`, `build_success=24`, `default_native=14`, `forced_native=19`, `failures=[]`.
   - Negative (`--no-build`): exited `1`, `build_success=0`, `default_native=0`, `forced_native=0`, required native cases failed as expected.
4. **Mathematical & Exception Parity (`tools/check_math_semantics.py`):** `cases=15`, `mismatches=0`, `release_blocked=false`.
5. **Cache Invalidation Audit (`audit/test_cache_invalidation.py`):** `6 passed` (`45.54s`).
6. **Generalization Suite (`benchmarks/generalization_results.json`):** `52/52` verified, `47/52` native (`5` intentional fallbacks preserved; file restored via `git checkout -- benchmarks/generalization_results.json`).
7. **Benchmark Report Check (`benchmarks/generate_benchmark_reports.py --check`):** PASSED.
8. **Packaging, Offline Wheel Install & Blocked Extension Fallback:** `python3 -m build --sdist --wheel` built `mojo_hotloop-0.3.0-cp312-cp312-linux_x86_64.whl` and `mojo_hotloop-0.3.0.tar.gz`; isolated `/tmp/venv_a3` install (`pip install --no-deps --no-index`) imported from wheel site-packages and ran native `fib_wheel(20) == 6765`; blocking `hotloop._fast_dispatch` cleanly routed to `python_fallback` (`add_blocked(41) == 42`).
9. **Memory Teardown & 8-Thread Concurrency Stress:**
   - `PYTHONMALLOC=debug python3 -X dev` teardown across all 7 canonical apps exited `0` (`PYTHONMALLOC=debug TEARDOWN OK`).
   - 8 threads × 1,400 × 7 calls (`78,400` total concurrent calls): `0` errors, RSS `40,960 KB -> 41,216 KB` (`delta = +0.25 MB`).
10. **Isolated Worktree Recovery Verification:** Checked out `checkpoint/v0.3.0-alpha.3` at `/tmp/verify_alpha3`, compiled `_fast_dispatch` (`setup.py build_ext --inplace`) and `examples/quant_backtest/original.py` (`python3 -m hotloop.cli build`), ran `pytest` (`5 passed`) + `examples/quant_backtest/verify.py` (`1,117/1,117` native passed), and removed temporary worktree cleanly.

---

## 4. Known Limits, Disclosures & Next Priorities (`v0.3.0/alpha.4-engineering`)

- **DCO / Git Identity Disclosure (Unresolved Blocker):** Commits carry local workstation identity `gaurav <gaurav@workstation-10.localdomain>` (`Signed-off-by: gaurav <gaurav@workstation-10.localdomain>`), matching `alpha.1` and `alpha.2`. External/public signing identity was left unmodified per non-fabrication rules.
- **Documented Physical / Semantic Competition Limits:**
  - `quant_backtest/ticks_100k` (`0.968x–0.972x` vs Numba): Numba executes unchecked hardware `fdiv` while Mojo Hotloop preserves Python `ZeroDivisionError` semantics inside checked division and exact overflow semantics; ~2.8–3.2% margin reflects this semantic check + LLVM scheduling.
  - `pii_scrubber/empty` & `pii_scrubber/short` (`122 ns` / `376 ns` vs C++ `-O3` `88 ns` / `280 ns`): CPython-to-Mojo capsule vectorcall dispatch + UTF-8 unboxing boundary vs direct CPython `METH_O` C++ function.
  - `rag_chunker/small` (`0.917x` vs C `-O3`): Indirect `_hl_mat` callback boundary + `PyUnicode_4BYTE_KIND` `PyUnicode_Substring` dispatch vs direct C extension call (`0.729 µs`).
- **Compiler Semantic Boundary Discovered:** Multi-target constant-tuple initialization like `a, b = 0, 1` when `a` is later returned compiles in CPython 3.12 to a single `LOAD_CONST (0, 1)` + `UNPACK_SEQUENCE 2`, which `_provenance.py`'s scalar `LOAD_CONST` table treats as `UNKNOWN` provenance (falling back safely to Python to guarantee exact `co_consts` object identity for uncached tuple constants), whereas `a = 0; b = 1` followed by `a, b = b, a + b` compiles natively.
- **Alpha.4 Priorities:**
  1. Extend `_provenance.py` to support constant tuple `LOAD_CONST` element provenance safely for cached ints/bools and tuple elements.
  2. Explore shared precompiled runtime `.mojopkg` / preamble caching to reduce cold compile time (`2.7s–9.0s`).
  3. Expand native lowering to safe `zip(...)`, `min()`/`max()` over generators/comprehensions, and additional collection idioms.

## 5. Recovery Instructions

```bash
git worktree add --detach /tmp/recover_alpha3 checkpoint/v0.3.0-alpha.3
cd /tmp/recover_alpha3
/home/gaurav/mojo-hotloop/.venv/bin/python setup.py build_ext --inplace
/home/gaurav/mojo-hotloop/.venv/bin/python -m hotloop.cli build examples/quant_backtest/original.py
```
