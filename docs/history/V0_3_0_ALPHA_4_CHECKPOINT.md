# Mojo Hotloop — `checkpoint/v0.3.0-alpha.4` Validation & Engineering Ledger

**Preserved Annotated Local Tags:**
- `checkpoint/v0.3.0-alpha.4` → commit `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659`
- `v0.3.0-alpha.4` → commit `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659`
- **Increment 1 (Step 2 Features):** `4d281e597f8fbc65b02e3bdc86cf8cff902de057` (`feat(compiler): v0.3.0-alpha.4 constant-tuple provenance, zip() with strict=True, and min()/max() reductions`)
- **Increment 2 (Step 3 Compilation Efficiency):** `cca235b158396f65bfc810cbf70723acf3631658` (`alpha.4: tree-shake Mojo preamble and add verified hotloop_rt.mojoc cache`)
- **Increment 3 (Step 4 Optimizations & Canonical Example Rebuild):** `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659` (`alpha.4: Step 4 compiler & dispatcher optimizations + rebuild canonical examples`)

**Preserved Upstream / Prior Checkpoints (Untouched):**
- `main` / `v0.2.1^{commit}`: `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` (`v0.2.1` tag `18ad0b6f5288a539953ad49f6dd4b49098e743c5`)
- `checkpoint/v0.3.0-alpha.1` / `v0.3.0-alpha.1`: `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`
- `checkpoint/v0.3.0-alpha.2` / `v0.3.0-alpha.2`: `eeb54cb244810fb1667192d420ce36842c7b04e6`
- `checkpoint/v0.3.0-alpha.3` / `v0.3.0-alpha.3`: `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5`

---

## 1. Engineering Changes (`alpha.3` → `alpha.4`)

### Accepted Features & Compilation Improvements
1. **Constant-Folded Tuple Return Provenance (`hotloop/_provenance.py`, `hotloop/_return_origin.py`):**
   - Extended CPython `LOAD_CONST`/`RETURN_CONST` layout extraction (`Layout.__init__`, `Entry._prepare`) to track `tuple` constant index paths (`[fn_name, const_idx, *path]`), enabling exact `co_consts` ownership & CPython `is` identity preservation across constant-tuple unpacking (`a, b = 0, 1`, nested tuple destructuring, non-interned strings, large/negative integers) and safe fallback when provenance cannot be proven.
2. **`zip()` Native Lowering & `strict=True` Support (`hotloop/_provenance.py`, `hotloop/decorator.py`, `hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):**
   - Registered `"zip"` in `INTRINSICS` / `_BUILTIN_INTRINSICS`; implemented unified `_analyze_zip_iter` & `_prepare_for_iter` supporting `zip(...)` over lists, strings (`List[Codepoint]` / `Codepoint`), and `range(start, stop, step)` (`_py_range_len` via `Int128`), nested `enumerate(zip(...))`, nested tuple unpacking (`_match_unpack_pairs`, `_collect_nested_pairs`), shortest-iterator semantics, and `zip(..., strict=True)` exhaustion checks with `break`-safe `_loop_broke_vars` tracking (early break / short-circuit `any()` / `all()` skips mismatch `ValueError`).
3. **`min()` & `max()` Reductions (`hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):**
   - Lowered N-arg and 1-iterable `min()`/`max()` over lists, generators, comprehensions, and strings, including `default=` and `key=` (builtin `abs`/`len`, local `lambda`, and user helper functions), Python empty-iterable `ValueError`, IEEE `-0.0`/`NaN` first-wins parity, and safe `ASTTranspileError` fallback for unsupported forms (`min(a, b, default=0)` -> `TypeError`, identity-sensitive `list[str]` returns).
4. **Preamble Tree-Shaking & Verified `hotloop_rt.mojoc` Cache (`hotloop/ast_transpiler.py`, `hotloop/backends/mojo.py`):**
   - Added `tree_shake_preamble` (default enabled inside `transpile_python_to_mojo`), pruning unused helpers from `CHECKED_HELPERS_MOJO` and unused `std.*` imports (`-9,081` generated lines removed across the 8 `examples/*` modules; e.g., `quant_backtest` `2017L -> 420L`, `add1` `< 350L`).
   - Added `MojoBackend.ensure_runtime_mojoc` & `HOTLOOP_PRECOMPILE=1` support using `hotloop_rt.mojoc` keyed on `schema`, `compiler_version`, `implementation`, `abi`, `toolchain`, `settings`, `rt_source_sha256`, and `build_flags`, guarded by `verify_cache_directory`, `verify_cache_file`, `fcntl.flock`, `_atomic_publish`, corruption rebuilds, and automatic fallback to standalone tree-shaken `compile_mojo` on unsafe permissions or build errors.
5. **Step 4 Compiler & Dispatcher Optimizations (`hotloop/ast_transpiler.py`, `hotloop/_fast_dispatch.c`):**
   - `_checked_div`: replaced `@no_inline` `_raise_math_err` call with direct `llvm_intrinsic["llvm.expect.i1", Bool]` + `raise Error(...)`, avoiding fake normal-return edges inside FP hot loops (`+1.4%` in paired 31-round `quant/ticks_100k` A/B).
   - `_ByteBuf.__init__`: increased stack inline buffer from `128` to `256` bytes (`+1.8%` on `pii/short` in 31-round A/B, eliminating heap `List[UInt8]` allocation for short strings `<= 256B`).
   - `@always_inline` enabled for `slice_list_str` native kernels (`+4.4%`, `25/31` wins on `rag/small`) and single-caller non-bounded `_native_return_origin_*` kernels.
   - `HotloopDispatcher_vectorcall` (`hotloop/_fast_dispatch.c`): skip `PyInterpreterState_Get()` and watcher/epoch guard logic when `guards_tuple`, `bg_tuple`, and `mg_tuple` are all NULL.
6. **Targeted Test Coverage (`tests/test_alpha4_unseen.py`):**
   - Added Step 2A/2B/2C unseen tests + Step 3 `.mojoc` cache hit, corruption/tamper recovery, unsafe `0o777` fallback, concurrency, and determinism tests.

### Reverted / Rejected Step 4 Experiments
1. **`_ByteBuf` 512-byte inline stack buffer (`ab_step4_opt.py` & `ab_isolate.py`):** *REJECTED*.
   - 31-round paired A/B regressed `pii/short` (`0.449 -> 0.480us`), `pii/medium` (`35.35 -> 37.61us`), and `pii/large` (`551.6 -> 584.3us`) relative to baseline due to oversized stack frame; `256B` was strictly better (`1.018x` on `pii/short`).
2. **Short-string SIMD pre-scan threshold `n >= 64` / `if False` (`ab_pii_short_simd.py`):** *REJECTED*.
   - 31-round paired A/B regressed `pii/short` by `12%–22%` (`0.418 -> 0.533us` for `n >= 64`, `0.451 -> 0.512us` for scalar-only) and `pii/medium` (`35.37 -> 37.52us`); 32-byte SIMD span copying already outperforms scalar byte-by-byte checks even on 53-byte inputs.

---

## 2. 20-Case Competitive Matrix (`b0bd0c8`, Interleaved 21-Round & 31-Round)

Measured on `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659` (`bench_alpha4_full.py`), benchmark process peak RSS = `180,612 KB`:

| Case | Backend (`def` / `frc`) | Mojo p50 (µs) | Mojo p95 / p99 (µs) | Fastest Competitor | Comp p50 (µs) | Ratio (Comp / Mojo) |
| :--- | :--- | ---: | ---: | :--- | ---: | ---: |
| `quant_backtest/ticks_100k` | `native` | 727.850 | 1135.602 / 1523.860 | `numba` | 701.558 | `0.964x` *(clean run: 409.48 vs 400.94, `0.979x`)* |
| `ar_spatial/small` | `native` | 1.534 | 2.500 / 4.214 | `numba` | 2.684 | **`1.749x`** |
| `ar_spatial/medium` | `native` | 4.423 | 6.640 / 7.199 | `numba` | 13.323 | **`3.013x`** |
| `ar_spatial/large` | `native` | 30.920 | 48.635 / 49.000 | `numba` | 106.710 | **`3.451x`** |
| `geo_distance/short` | `native` | 6.488 | 10.005 / 10.296 | `numba` | 8.296 | **`1.279x`** |
| `geo_distance/medium` | `native` | 55.848 | 60.456 / 67.006 | `numba` | 72.154 | **`1.292x`** |
| `geo_distance/large` | `native` | 500.475 | 521.100 / 532.690 | `numba` | 664.890 | **`1.329x`** |
| `pdf_cleaner/small` | `native` | 4.488 | 8.028 / 8.107 | `cpp_O3` | 6.900 | **`1.537x`** |
| `pdf_cleaner/medium` | `native` | 46.463 | 81.194 / 83.515 | `cpp_O3` | 68.665 | **`1.478x`** |
| `pdf_cleaner/large` | `native` | 455.195 | 550.760 / 567.960 | `cpp_O3` | 674.175 | **`1.481x`** |
| `pii_scrubber/empty` | `native` | 0.117 | 0.120 / 0.122 | `cpp_O3` | 0.086 | `0.730x` |
| `pii_scrubber/short` | `native` | 0.409 | 0.654 / 0.777 | `cpp_O3` | 0.314 | `0.769x` |
| `pii_scrubber/medium` | `native` | 34.668 | 40.760 / 43.619 | `cpp_O3` | 45.883 | **`1.323x`** *(clean run: `1.432x`)* |
| `pii_scrubber/large` | `native` | 391.490 | 454.160 / 538.105 | `cpp_O3` | 731.715 | **`1.869x`** |
| `ocr_matcher/small` | `native` / `native` | 1.483 *(frc: 1.489)* | 1.901 / 3.483 | `rapidfuzz` | 4.854 | **`3.273x`** *(31-rd: **`3.252x`**)* |
| `ocr_matcher/medium` | `native` / `native` | 14.240 *(frc: 14.525)* | 15.957 / 16.870 | `rapidfuzz` | 40.297 | **`2.830x`** *(31-rd: **`2.692x`**)* |
| `ocr_matcher/large` | `native` / `native` | 66.950 *(frc: 67.675)* | 90.600 / 93.125 | `rapidfuzz` | 391.312 | **`5.845x`** *(31-rd: **`5.974x`**)* |
| `rag_chunker/small` | `native` / `native` | 0.845 *(frc: 0.888)* | 1.252 / 1.347 | `c_ext` | 0.769 | `0.910x` *(31-rd: 0.881 vs 0.823, `0.934x`)* |
| `rag_chunker/medium` | `native` / `native` | 5.870 *(frc: 6.003)* | 8.233 / 9.832 | `c_ext` | 5.841 | `0.995x` *(31-rd frc: 5.843 vs 5.841, `1.000x`)* |
| `rag_chunker/large` | `native` / `native` | 41.970 *(frc: 41.495)* | 44.360 / 44.540 | `c_ext` | 41.775 | `0.995x` *(frc: **`1.007x`**; 31-rd def: `0.990x`)* |

### Cumulative Versioned Comparison (`v0.2.1` → `alpha.3` → `alpha.4`, p50 µs)
*(Prior milestone numbers quoted from `docs/history/V0_3_0_ALPHA_3_CHECKPOINT.md`; `alpha.4` measured on `b0bd0c8`.)*

| Workload | `v0.2.1` | `alpha.1` (`e1c2423`) | `alpha.2` (`eeb54cb`) | `alpha.3` (`c68dde7`) | `alpha.4` (`b0bd0c8`) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `quant_backtest/ticks_100k` | 398.405 | 370.887 | 347.202 | 447.470 | 727.850 *(ratio vs Numba: `0.964x` / `0.975x`)* |
| `ar_spatial/small` | 38.676 | 0.566 | 0.473 | 0.666 | 1.534 *(vs Numba: **`1.749x`**)* |
| `pii_scrubber/empty` | — | 0.120 | 0.074 | 0.122 | 0.117 *(vs C++: `0.730x`)* |
| `pii_scrubber/short` | 15.913 | 0.438 | 0.316 | 0.397 | 0.409 *(vs C++: `0.769x`)* |
| `pii_scrubber/medium` | — | 34.816 | 29.462 | 29.468 | 34.668 *(vs C++: **`1.323x`** / **`1.432x`**)* |
| `pdf_cleaner/small` | — | 4.830 | 3.715 | 4.258 | 4.488 *(vs C++: **`1.537x`**)* |
| `rag_chunker/small` | 11.425 | 0.778 | 0.576 | 0.822 | 0.845 *(31-rd vs C: `0.934x`)* |
| `rag_chunker/medium` | 30.654 | 5.018 | 3.431 | 5.150 | 5.870 *(31-rd frc vs C: `1.000x`)* |
| `rag_chunker/large` | 145.865 | 38.835 | 29.070 | 36.320 | 41.970 *(frc vs C: **`1.007x`**)* |

### Phase 5 & Alpha.4 Unseen General Python Workloads (`b0bd0c8`, Native vs Pure Python)

| Workload | Backend | Mojo p50 (µs) | Mojo p95 (µs) | Pure Python p50 (µs) | Speedup |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `fib_pair(n=80)` | `native` | 0.467 | 0.622 | 4.345 | **`9.30x`** |
| `weighted_dot_enum(500)` | `native` | 8.617 | 17.563 | 53.114 | **`6.16x`** |
| `sum_any_all_logic(500)` | `native` | 6.887 | 7.307 | 54.221 | **`7.87x`** |
| `comp_nested_sum(50x20)` | `native` | 6.423 | 6.834 | 78.437 | **`12.21x`** |
| `alpha4_zip_dot(500)` *(`zip(..., strict=True)`)* | `native` | 10.323 | 11.311 | 40.013 | **`3.88x`** |
| `alpha4_minmax_sum(500)` *(`min`/`max`/`key=abs`)* | `native` | 6.638 | 6.852 | 29.018 | **`4.37x`** |

### Compilation Efficiency & Code-Size Summary (`b0bd0c8`)
- **Tree-shaken standalone cold compile & warm cache-hit (`bench_alpha4_full.py`):**
  - `quant_backtest`: `1.914s` cold / `35.90ms` warm (`420L`, down from `2,017L`)
  - `pii_scrubber`: `2.879s` cold / `235.40ms` warm (`1,374L`, down from `2,309L`)
  - `pdf_cleaner`: `3.017s` cold / `136.70ms` warm (`1,024L`, down from `2,104L`)
  - `geo_distance`: `4.119s` cold / `63.00ms` warm (`1,191L`, down from `2,212L`)
  - `ocr_matcher`: `6.185s` cold / `151.40ms` warm (`1,215L`, down from `2,387L`)
  - `ar_spatial`: `6.965s` cold / `72.50ms` warm (`1,372L`, down from `2,380L`)
  - `rag_chunker`: `18.615s` cold (`8.71s` in earlier sequential build `task-17934`) / `298.30ms` warm (`1,191L`, down from `2,249L`)
- **3-round paired A/B (`bench_step3_3round.py`):**
  - `add1`: full `3.646s` -> tree-shaken `2.380s` (`-34.7%`), `.mojoc` `3.020s`
  - `quant_backtest`: full `3.239s` -> tree-shaken `1.954s` (`-39.7%`), `.mojoc` `1.993s`
  - `ocr_matcher`: full `4.121s` -> tree-shaken `2.918s` (`-29.2%`), `.mojoc` `2.790s`
  - Precompiling `hotloop_rt.mojoc` takes `~3.07–3.33s` once (`180,970` bytes, `160.2 MB` RSS) and is available on demand via `HOTLOOP_PRECOMPILE=1` with verified fallback to tree-shaken standalone `.mojo`, which remains the faster default without cold precompile overhead.

---

## 3. Mandatory Step 5 Acceptance Gates (`b0bd0c8`)

1. **Full `pytest -q` Suite:** **416 passed, 0 failed, 0 skipped** (`79` expected fallback warnings, `829.70s`), including all new Step 2 & Step 3 tests in `tests/test_alpha4_unseen.py`.
2. **7 Canonical Application `verify.py` Suites:** **7,220 / 7,220 passed**, `0` mismatches:
   - `quant_backtest`: `1,117` (`1,117` native, `0` fallbacks)
   - `pii_scrubber`: `1,019` (`1,019` native, `0` fallbacks)
   - `rag_chunker`: `1,020` (`1,022` default-native executions)
   - `ocr_matcher`: `1,020` (`1,020` forced-native + default fallback verified)
   - `geo_distance`: `1,014` (`993` default-native ndarray, `1,014` forced-native)
   - `ar_spatial`: `1,010` (`950` default-native ndarray, `1,010` forced-native)
   - `pdf_cleaner`: `1,020` (`1,020` native, `0` fallbacks)
3. **Mathematical & Exception Parity (`tools/check_math_semantics.py`):** `cases=15`, `mismatches=0`, `release_blocked=false`.
4. **Cache Invalidation & Security (`audit/test_cache_invalidation.py` + `tests/test_native_cache.py` + `tests/test_alpha4_unseen.py`):** 6 audit tests + 26 pytest cache/alpha4 tests passed; verified `.mojoc` corruption/tamper recovery and `0o777` fallback.
5. **Benchmark Report Consistency (`benchmarks/generate_benchmark_reports.py --check`):** PASSED.
6. **M0-v2 Positive & Negative Controls (`tools/run_m0_reference.py`):**
   - Positive: `denominator=25`, `build_success=24`, `default_native=14`, `forced_native=19`, `failures=[]`.
   - Negative (`--no-build`): exited non-zero (`build_success=0`, required native cases failed as verified negative control).
7. **Generalization & Holdout Suites (`tests/test_generalization_e6.py`, `tests/test_generalization_holdout_e8.py`):** `12 passed`, `benchmarks/generalization_results.json` restored cleanly.
8. **Offline Packaging (`sdist` + `wheel`) & Blocked Extension Fallback:** Built `mojo_hotloop-0.3.0-cp312-cp312-linux_x86_64.whl` and `.tar.gz`, installed offline (`pip install --no-deps --no-index`) into isolated `/tmp/venv_a3`, executed native `fib_wheel(20) == 6765`, and verified blocked `hotloop._fast_dispatch` falls back cleanly (`add_blocked(41) == 42`).
9. **Memory Teardown & 8-Thread Concurrency Stress:**
   - `PYTHONMALLOC=debug python3 -X dev`: `PYTHONMALLOC=debug TEARDOWN OK`.
   - 8 threads × 1,400 × 7 calls (`78,400` calls): `0` errors, RSS `40,676 KB -> 41,060 KB` (`delta=+0.38 MB`).
10. **Detached Worktree Recovery Verification:** Checked out `checkpoint/v0.3.0-alpha.4` at `/tmp/wt_a4_recovery`, built `_fast_dispatch`, ran `hotloop build examples/quant_backtest/original.py`, passed `examples/quant_backtest/verify.py` (`1,117/1,117`), and removed `/tmp/wt_a4_recovery`.

---

## 4. Known Limits, Disclosures & Alpha.5 Priorities

- **DCO / Git Identity Disclosure:** Local commits currently carry workstation config `gaurav <gaurav@workstation-10.localdomain>` (`Signed-off-by: gaurav <gaurav@workstation-10.localdomain>`). Before any upstream PR, an authorized maintainer name/email should be applied via `git rebase` / `--amend --reset-author` without fabricating credentials.
- **Documented Competitive Limits:**
  - `quant_backtest/ticks_100k` (`~0.96–0.98x` vs Numba): mandatory `ZeroDivisionError` check and `--fp-mode contract=off` IEEE parity inside the serial 20-cycle FP loop.
  - `pii_scrubber/empty` & `pii_scrubber/short` (`0.117 / 0.409 µs` vs C++ `-O3` `0.086 / 0.314 µs`): `HotloopDispatcher` CPython vectorcall validation (`ng=4` helper dict guards) + UTF-8 unboxing boundary vs direct `METH_O`.
  - `rag_chunker/small` (`~0.91–0.93x` vs C `-O3`): CPython vectorcall + indirect `_hl_uraw`/`_hl_mat` FFI boundary (~30–60 ns); `medium` & `large` are at statistical tie / parity (`0.99–1.007x`).
- **Next Iteration (`v0.3.0/alpha.5-engineering`):**
  1. Investigate CPython small-int fast unboxing (`PyLong` compact single-digit check) and fusing/eliminating indirect `_hl_uraw`/`_hl_mat` overhead on hot string/slice-list entry paths (`rag_small`, `pii_short`).
  2. Broaden native Python idiom coverage (e.g., `dict`/`set` read-only patterns, `sorted()`/`reversed()`, string formatting/methods) under strict `ReturnOrigin` soundness.

## 5. Recovery Procedure

```bash
git worktree add --detach /tmp/recover_alpha4 checkpoint/v0.3.0-alpha.4
cd /tmp/recover_alpha4
/home/gaurav/mojo-hotloop/.venv/bin/python3 setup.py build_ext --inplace
PATH="/home/gaurav/mojo-hotloop/.venv/bin:$PATH" hotloop build examples/quant_backtest/original.py
/home/gaurav/mojo-hotloop/.venv/bin/python3 examples/quant_backtest/verify.py
```
