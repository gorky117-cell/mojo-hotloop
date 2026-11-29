# Mojo Hotloop — `checkpoint/v0.3.0-alpha.5` Validation & Engineering Ledger

**Preserved Annotated Local Tags:**
- `checkpoint/v0.3.0-alpha.5` → commit `214033de9e05ab3a63e1a0771e3b1b2c80245447` (`alpha.5: reversed(), .count()/.index(), and relational slice-clamp elimination`)
- `v0.3.0-alpha.5` → commit `214033de9e05ab3a63e1a0771e3b1b2c80245447`
- **Documentation & Staged Alpha.4 Prerelease Consolidation Ancestor:** `4960fdc8bbc634f2a755eb659aa75693c07feaba` (`v0.3.0/alpha.4-release-candidate`)

**Preserved Upstream / Prior Checkpoints (Untouched):**
- `main` / `v0.2.1^{commit}`: `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` (`v0.2.1` tag `18ad0b6f5288a539953ad49f6dd4b49098e743c5`)
- `checkpoint/v0.3.0-alpha.1` / `v0.3.0-alpha.1`: `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`
- `checkpoint/v0.3.0-alpha.2` / `v0.3.0-alpha.2`: `eeb54cb244810fb1667192d420ce36842c7b04e6`
- `checkpoint/v0.3.0-alpha.3` / `v0.3.0-alpha.3`: `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5`
- `checkpoint/v0.3.0-alpha.4` / `v0.3.0-alpha.4`: `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659`

---

## 1. Engineering Changes (`alpha.4` → `alpha.5`)

### Accepted Features & Compiler Optimizations
1. **Relational Exact Slice-Bounds Clamp Elimination (`hotloop/_opt_analysis.py`, `hotloop/ast_transpiler.py`):**
   - Added bounded relational `u <= v` transitive-closure analysis (`out_exact_slices` in `prove_bounded_int_ops`) tracking un-reassigned length aliases (`n = len(seq)`), affine/min/max bounds, self-updates (`idx -= 1`), loop fixpoints, and conditional branch narrowing under guarded integer bounds (`[-2^40, 2^40]` params, `[-2^58, 2^58]` intermediates).
   - When `0 <= lower <= upper <= len(src)` is proven at a `slice_list_str` append site (`self.bounded_exact_slices`), emits direct slice bounds with zero per-chunk clamping branches (`examples/rag_chunker/fast.mojo` shrank from `1,191` to `1,179` lines; `rag_chunker/medium` default 31-round measured `6.341 vs 6.379us` (`1.006x`) and `rag_chunker/large` forced 21-round `45.845 vs 46.440us` (`1.013x`) vs `c_ext`).
2. **`reversed(...)` Native Lowering (`hotloop/_provenance.py`, `hotloop/decorator.py`, `hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):**
   - Registered `"reversed"` in `INTRINSICS` / `_BUILTIN_INTRINSICS` and `_canonical_intrinsic` (static builtin type check without `Py_TPFLAGS_HEAPTYPE`).
   - Added `_analyze_reversed_iter`, `_prepare_seq_reader`, `_bind_comp_target`, `_iter_elem_mojo_type`, `_return_origin._iter_spec`, and `_borrowed_list_is_read_only` (`_is_ro_iter_consumer` including `enumerate(..., start=...)` keyword handling) to lower `reversed(...)` over `list[*]`, `str` (codepoints), and `range(...)` (1/2/3 args including `step == 0` `ValueError` parity).
   - Composes directly inside `for`, `enumerate(reversed(...), start=...)`, `zip(..., strict=True)`, `sum`, `any`, `all`, `min`, `max`, and list comprehensions; added `@always_inline def _py_ord(cp: Codepoint) -> Int`.
   - Rejects non-reversible targets (`reversed(enumerate(...))`, `reversed(zip(...))`, `reversed(reversed(...))`, `reversed(<genexp>)`) and preserves CPython `TypeError` and builtin shadowing via safe Python fallback.
3. **`list[*].count` / `list[*].index` & Unicode `str.count` / `str.index` (`hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):**
   - Lowered `list[int|float|bool|str]` and ptr-array `.count(val)` and `.index(val[, start[, end]])` (`_py_list_*` / `_py_ptr_*`), matching Python `bool`/`int` equality (`True == 1`), `HOTLOOP_VALUE_ERROR` -> `ValueError` on missing elements, and safe Python fallback on `NaN` identity checks (`val != val`) or large mixed `int`/`float` (`|x| > 2^53`).
   - Lowered `str.count(sub[, start[, end]])` and `str.index(sub[, start[, end]])` over `Codepoint` units (`_py_adj_bounds`, `_py_cps_count`, `_py_cps_index`), matching CPython `ADJUST_INDICES` edge cases (`"abc".count("", 5, 10) == 0`, `"abc".count("", 2, 1) == 0`, non-overlapping substrings, Unicode surrogate-free UCS1/UCS2/UCS4 codepoint positions).
4. **Targeted Unseen & Adversarial Tests (`tests/test_alpha5_unseen.py`) & Docs (`docs/SUPPORTED_SYNTAX.md`):**
   - Verified native execution, Unicode codepoint parity, `NaN` identity fallback, shadowed-builtin fallback, adversarial `2^50` range/slice parity, `ValueError`/`TypeError` parity, and `3.66x` / `1.87x` native speedups over pure Python on unseen `reversed(zip(...))` and `.count`/`.index` loops.

### Reverted / Rejected Experiments
1. **`_ByteBuf._init_heap` cold split:** *REJECTED*.
   - Regressed `pii/large` (`561 -> 628us`).
2. **`scalar_str_only` C vectorcall argument-loop skip (`hotloop/_fast_dispatch.c`):** *REVERTED*.
   - Reverted via `git checkout -- hotloop/_fast_dispatch.c` + C-extension rebuild: measured `0.176us` vs `0.175us` (`pii/empty`) and `0.550us` vs `0.550us` (`pii/short`) — zero improvement within measurement noise over C++ `-O3` (`0.134us` / `0.434us`), because the ~40ns gap reflects immutable runtime guard checks and capsule dispatch safety rather than the single-iteration C loop.

---

## 2. 20-Case Competitive Matrix (`214033de9e05ab3a63e1a0771e3b1b2c80245447`)

Measured on `214033de` via `bench_alpha4_full.py` + `bench_alpha5_extras.py` (21-round interleaved + 31-round rechecks), benchmark peak RSS = `180,500 KB`:

| Case | Backend (`def` / `frc`) | Mojo p50 (µs) | Mojo p95 / p99 (µs) | Fastest Competitor | Comp p50 (µs) | Ratio (Comp / Mojo) |
| :--- | :--- | ---: | ---: | :--- | ---: | ---: |
| `quant_backtest/ticks_100k` | `native` | 539.983 | 611.538 / 656.463 | `numba` | 514.320 | `0.952x` *(31-rd: 503.007 vs 490.285, `0.975x`)* |
| `ar_spatial/small` | `native` | 1.091 | 1.702 / 1.707 | `numba` | 2.219 | **`2.035x`** |
| `ar_spatial/medium` | `native` | 2.169 | 2.408 / 2.633 | `numba` | 6.311 | **`2.910x`** |
| `ar_spatial/large` | `native` | 16.780 | 19.230 / 19.435 | `numba` | 57.395 | **`3.420x`** |
| `geo_distance/short` | `native` | 7.080 | 12.750 / 15.649 | `numba` | 10.982 | **`1.551x`** |
| `geo_distance/medium` | `native` | 62.898 | 86.888 / 94.776 | `numba` | 89.937 | **`1.430x`** |
| `geo_distance/large` | `native` | 629.610 | 728.296 / 771.581 | `numba` | 904.856 | **`1.437x`** |
| `pdf_cleaner/small` | `native` | 4.386 | 10.003 / 10.803 | `cpp_O3` | 6.480 | **`1.477x`** |
| `pdf_cleaner/medium` | `native` | 50.676 | 88.536 / 89.374 | `cpp_O3` | 77.181 | **`1.523x`** |
| `pdf_cleaner/large` | `native` | 556.339 | 737.880 / 737.979 | `cpp_O3` | 823.935 | **`1.481x`** |
| `pii_scrubber/empty` | `native` | 0.154 | 0.213 / 0.215 | `cpp_O3` | 0.115 | `0.748x` |
| `pii_scrubber/short` | `native` | 0.542 | 0.806 / 0.860 | `cpp_O3` | 0.441 | `0.815x` *(31-rd: 0.453 vs 0.355, `0.785x`)* |
| `pii_scrubber/medium` | `native` | 36.204 | 41.429 / 41.764 | `cpp_O3` | 51.244 | **`1.415x`** |
| `pii_scrubber/large` | `native` | 466.355 | 569.140 / 764.850 | `cpp_O3` | 916.915 | **`1.966x`** |
| `ocr_matcher/small` | `native` / `native` | 2.040 *(frc: 2.030)* | 3.354 / 3.408 | `rapidfuzz` | 6.805 | **`3.336x`** *(frc: **`3.352x`**; 31-rd: **`3.329x`**)* |
| `ocr_matcher/medium` | `native` / `native` | 20.668 *(frc: 20.820)* | 25.043 / 25.070 | `rapidfuzz` | 57.203 | **`2.768x`** *(31-rd: **`2.784x`**)* |
| `ocr_matcher/large` | `native` / `native` | 90.463 *(frc: 87.275)* | 114.037 / 140.400 | `rapidfuzz` | 529.250 | **`5.850x`** *(frc: **`6.064x`**; 31-rd: **`5.757x`**)* |
| `rag_chunker/small` | `native` / `native` | 0.969 *(frc: 0.975)* | 1.072 / 1.838 | `c_ext` | 0.888 | `0.916x` *(31-rd frc: `0.942x`)* |
| `rag_chunker/medium` | `native` / `native` | 6.362 *(frc: 6.439)* | 9.915 / 10.255 | `c_ext` | 6.261 | `0.984x` *(31-rd def: **`1.006x`**)* |
| `rag_chunker/large` | `native` / `native` | 46.610 *(frc: 45.845)* | 69.355 / 71.090 | `c_ext` | 46.440 | `0.996x` *(frc: **`1.013x`**)* |

### Unseen Python Workloads (`214033de`, Native vs Pure Python)
- `fib_pair(n=80)`: `0.382µs` (p95 `0.522µs`) vs `3.466µs` → **`9.08x`**
- `weighted_dot_enum(500)`: `7.825µs` vs `46.721µs` → **`5.97x`**
- `sum_any_all_logic(500)`: `7.948µs` vs `61.870µs` → **`7.78x`**
- `comp_nested_sum(50x20)`: `12.151µs` vs `144.803µs` → **`11.92x`**
- `alpha4_zip_dot(500)`: `11.072µs` vs `43.956µs` → **`3.97x`**
- `alpha4_minmax_sum(500)`: `7.023µs` vs `31.208µs` → **`4.44x`**
- `alpha5_rev_zip(500)`: `10.995µs` (p95 `11.428µs`) vs `40.208µs` → **`3.66x`**
- `alpha5_count_index(500)`: `5.280µs` (p95 `5.422µs`) vs `9.868µs` → **`1.87x`**

### 7-App Cold & Warm Compile Timings (`214033de`)
- `quant_backtest`: `2.051s` cold / `42.00ms` warm (`420` lines)
- `pii_scrubber`: `3.771s` cold / `319.50ms` warm (`1,374` lines)
- `rag_chunker`: `10.543s` cold / `172.50ms` warm (`1,179` lines)
- `ocr_matcher`: `3.522s` cold / `126.30ms` warm (`1,215` lines)
- `geo_distance`: `3.682s` cold / `54.00ms` warm (`1,191` lines)
- `ar_spatial`: `3.091s` cold / `59.40ms` warm (`1,372` lines)
- `pdf_cleaner`: `2.614s` cold / `109.20ms` warm (`1,024` lines)

---

## 3. Mandatory Validation Gates (`214033de`)

- **Full `pytest -q`:** **`420 passed, 0 failed, 0 skipped`** (`342.97s`), including `tests/test_alpha5_unseen.py`.
- **7 Canonical Application Verification Suites (`verify.py`):** **`7,220 / 7,220` passed, `0` mismatches** (`quant_backtest`: `1,117`, `pii_scrubber`: `1,019`, `rag_chunker`: `1,020`, `ocr_matcher`: `1,020`, `geo_distance`: `1,014`, `ar_spatial`: `1,010`, `pdf_cleaner`: `1,020`). Note: legacy `examples/numpy_vector/verify.py` is excluded from canonical count (`30` expected fallback/provenance mismatches when forced).
- **Math Semantic Parity (`tools/check_math_semantics.py`):** `15` cases, `0` mismatches, `release_blocked: false`.
- **Cache Security & Invalidation (`audit/test_cache_invalidation.py`):** `6 tests`, `OK`.
- **Benchmark Report Consistency (`benchmarks/generate_benchmark_reports.py --check`):** Passed.
- **M0-v2 Positive & Negative Controls (`tools/run_m0_reference.py`):**
  - Positive: `denominator=25`, `build_success=24`, `default_native=14`, `forced_native=19`, `failures=[]`.
  - Negative (`--no-build`): `build_success=0`, exited non-zero (`1`).
- **Generalization & Holdout (`test_generalization_e6.py` + `test_generalization_holdout_e8.py`):** `12 passed`.
- **Offline Packaging & Blocked Extension Fallback:** `sdist` + `wheel` built cleanly (`0.3.0`), installed offline (`pip install --no-deps --no-index`), executed natively (`WHEEL OFFLINE NATIVE OK`), and cleanly fell back when `hotloop._fast_dispatch = None` (`BLOCKED _fast_dispatch FALLBACK OK`).
- **Interpreter Teardown (`PYTHONMALLOC=debug python3 -X dev`):** `PYTHONMALLOC=debug TEARDOWN OK`.
- **8-Thread Concurrency Stress:** `78,400` native calls across threads; RSS `40,952 KB -> 41,208 KB` (`delta=+0.25MB`).
- **Detached Worktree Recovery (`/tmp/wt_a5_recovery` from `checkpoint/v0.3.0-alpha.5`):** `A5_WORKTREE_RECOVERY_OK` (`1,117 / 1,117` passed, `0` mismatches).

---

## 4. Known Limitations, DCO Identity Notice & Recovery

- **DCO / Commit Identity Blocker for Upstream Publication:** Commits since `v0.2.1` (`4960fdc8`, `214033de`, and prior alpha commits) bear workstation identity `gaurav <gaurav@workstation-10.localdomain>` rather than the published `v0.2.1` maintainer identity (`Gaurav Kumar Singh <gorky117@gmail.com>`). Upstream push/publication remains halted pending maintainer DCO resolution.
- **Remaining Performance Gaps:** `quant/ticks_100k` (`0.952x–0.975x`, sequential IEEE-754 dependency bound), `pii/empty` & `pii/short` (`0.748x–0.815x`, immutable guard verification & C-API dispatch boundary overhead), and `rag/small` (`0.916x–0.942x`, ~40–60ns fixed dispatch overhead).
- **Recovery:**
  ```bash
  git worktree add --detach /tmp/recover checkpoint/v0.3.0-alpha.5
  cd /tmp/recover && python3 setup.py build_ext --inplace && hotloop build examples/quant_backtest/original.py
  ```
