# Mojo Hotloop `v0.3.0-alpha.2` Local Development Checkpoint & Ledger

**Status:** Local immutable development snapshot (`v0.3.0-alpha.2`) — **NOT approved for public publication**.  
**Exact Commit SHA:** `eeb54cb244810fb1667192d420ce36842c7b04e6`  
**Parent Checkpoint:** `v0.3.0-alpha.1` (`e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`) -> `fffffa697e06e2341056de3308b8a29656cc7cc1` (prior: `dd79ed688d76ed97f2536119fb19dc4fd39e0942`, `f43e17d928d54beb5d15ee9f3b92e4f7c66a67c5`)  
**Next Engineering Branch:** `v0.3.0/alpha.3-engineering` (created from `v0.3.0-alpha.2`)  
**Preserved Baseline Refs:**
- Public release tag `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`) — unchanged
- Protected branch `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`) — unchanged
- Local prior snapshot `v0.3.0-alpha.1` (`e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`) — unchanged
- Frozen M0-v1 corpus (`reference/m0-v1`) and baseline dataset (`benchmarks/current_public_v0_2_1_20261122.json`) — byte-identical to `v0.2.1` (`git diff --exit-code v0.2.1 -- ...` exited `0`)

---

## 1. DCO / Contributor Identity Blocker (Unresolved)

`git config user.name` and `git config user.email` remain unset locally/globally on this workstation. Commits `f43e17d`, `dd79ed6`, `e1c2423`, `fffffa6`, and `eeb54cb` (plus local tags `v0.3.0-alpha.1` and `v0.3.0-alpha.2`) carry:

```text
gaurav <gaurav@workstation-10.localdomain>
```

**Action required before any public PR/publication:** Do not rewrite contributor metadata without separate authorization. Before upstream PR creation, configure the maintainer-authorized `user.name` / `user.email` and re-sign/verify DCO metadata cleanly.

---

## 2. Verified Recovery Procedure

```bash
# 1. Verify immutable local snapshot points strictly to eeb54cb244810fb1667192d420ce36842c7b04e6
git rev-parse v0.3.0-alpha.2^{commit}

# 2. Restore into an isolated read/build worktree
git worktree add --detach /tmp/verify_alpha2 v0.3.0-alpha.2
cd /tmp/verify_alpha2

# 3. Build native dispatcher C extension cleanly
export PATH="/home/gaurav/mojo-hotloop/.venv/bin:/usr/bin:/bin"
python setup.py build_ext --inplace

# 4. Verify tests & examples
pytest -q
for app in ar_spatial geo_distance ocr_matcher pdf_cleaner pii_scrubber quant_backtest rag_chunker; do
    python "examples/$app/verify.py"
done

# 5. Clean up temporary worktree
git -C /home/gaurav/mojo-hotloop worktree remove /tmp/verify_alpha2
```

Verified directly: `RECOVERED_WORKTREE_SHA=eeb54cb244810fb1667192d420ce36842c7b04e6`, `setup.py build_ext --inplace` succeeded, `408 tests collected in 1.06s`.

---

## 3. Accepted Compiler/Runtime Changes & Reverted Experiments

### Accepted in `eeb54cb` (`v0.3.0-alpha.2`)
1. **`_ByteBuf` Uninitialized 128B Stack Buffer (`hotloop/ast_transpiler.py`):** Replaced `StaticTuple[UInt8, 128](fill=0)` with `stack_allocation[128, UInt8]().unsafe_origin_cast[MutUntrackedOrigin]()`, eliminating 128-byte zero-fill overhead on every string-builder invocation (`pii_empty`: `0.120 -> 0.074 µs`, `pii_short`: `0.438 -> 0.316 µs`, `pdf_small`: `4.830 -> 3.715 µs`).
2. **Conditional Sequence Minimum-Length Narrowing (`seq_min_lens` in `hotloop/ast_transpiler.py`):** Tracks proven lower bounds on read-only sequence lengths across `==`, `>=`, `>`, short-circuit `BoolOp(And)`, `elif`, and negated early-return fallthroughs (`_snapshot_bounds`, `_restore_bounds`, `_add_cond_bounds`, `_add_neg_cond_bounds`, `_check_subscript_safety`). Eliminates all five `_checked_pos_list_index` calls inside `_ptr_check_phone`.
3. **Inter-Procedural `list[int]` Element Bounds + Non-Raising `_ptr_` Helpers (`hotloop/_opt_analysis.py`, `hotloop/ast_transpiler.py`):**
   - Added `collect_caller_list_elem_bounds`, `StaticTuple` integer element bounds (`st_elem_bounds`), small-trip-count (`<= 1024`) linear additive accumulator bounds (`fixed_accs`), `Mod` safety checking, `AugAssign` location proving, and bottom-up callee-first helper ordering (`ordered_helpers`).
   - Unexported helpers (`_ptr_check_phone`, `_ptr_check_luhn`, `_ptr_check_verhoeff`, unseen `_ptr__score_digits`) emit non-raising, zero-`_checked_*` Mojo helpers while exported `@hotloop` entries keep strict arbitrary-precision overflow guards.
   - Also fixed `_origin_expr` helper forwarding when passing a `stack_reused_lists` (`_rl_*`) list argument.
4. **Compact-ASCII Slice List Materialization (`hl_fast_unicode_substr_ascii` in `hotloop/_fast_dispatch.c`):** Hoists `PyUnicode_IS_COMPACT_ASCII` outside the slice-materialization loop and creates compact-ASCII chunk strings via `PyUnicode_New(len, 127) + memcpy` while preserving CPython `Py_NewRef(src)` full-slice `is` identity, 1-char Latin-1 interning, and empty-string identity.
5. **General `str.join()` Support (`hotloop/ast_transpiler.py`, `hotloop/_return_origin.py`):** Exact pre-sized `_ByteBuf` `_str_join` overloads for `List[String]` and `List[_PyStr]`, with conservative return-origin rules preserving CPython single-element `"".join([s]) is s` identity via Python fallback on tainted parameter lists.
6. **Unseen Workload & Adversarial Test Suite (`tests/test_alpha2_unseen.py`):** Added protocol length-guard, inter-procedural digit-helper, overflow-fallback preservation, full-slice ASCII/UTF-8 chunking, and `str.join()` tests.

### Reverted / Rejected Experiments (Not Applied)
- `@always_inline` on `_ptr_check_verhoeff`: regressed `pii_short` (`0.506 -> 0.537 µs`) and `pii_medium` (`36.466 -> 40.347 µs`); kept `<= 120` AST node inline threshold.
- Raising SIMD cutoff to `n >= 128` in `pii_scrubber`: regressed `pii_short` (`0.431 -> 0.512 µs`); kept `>= 32`.
- `ch <= 32` pre-filter on `rag_chunker` backward scan: regressed `rag_small` (`0.849 -> 0.895 µs`) and `rag_medium` (`5.538 -> 5.686 µs`).
- Preamble helper pruning ablation (`1953 -> 430` lines): did not speed up cold Mojo compilation (`17.836s` vs `10.171s`); dominant compile latency is fixed `PythonModuleBuilder` / MLIR / LLVM startup rather than unused helper count.

---

## 4. `v0.3.0-alpha.2` Benchmark Ledger (Exact `eeb54cb`)

Protocol: 21 interleaved paired rounds (plus 31-round clean re-checks for `ocr_matcher` and `rag_chunker` due to transient end-of-run CPU throttling in the initial 20-case batch) against fastest strictly equivalent Python-callable competitors (`numba`, `numpy`, `rapidfuzz`, `cpp_O3` `cpp_clean_pdf`/`cpp_scrub_pii`, `c_ext` `c_chunk_document`). Benchmark process peak RSS: `179,320 KB`. Note `pii_scrubber/empty` is an extra zero-length row alongside the 19 canonical cases.

| Case | Backend (`_last_backend`) | Mojo p50 (µs) | Mojo p95 / p99 (µs) | Fastest Competitor | Comp p50 (p95) (µs) | Speedup vs Comp |
|---|---|---:|---:|---|---:|---:|
| `quant_backtest/ticks_100k` | `native` | 347.202 | 355.750 / 359.680 | `numba` | 337.680 (340.496) | 0.973x |
| `ar_spatial/small` | `native` (`ndarray`) | 0.473 | 0.550 / 0.615 | `numba` | 0.856 (0.973) | **1.810x** |
| `ar_spatial/medium` | `native` (`ndarray`) | 1.417 | 1.520 / 1.565 | `numba` | 4.336 (4.603) | **3.059x** |
| `ar_spatial/large` | `native` (`ndarray`) | 11.740 | 14.545 / 18.720 | `numba` | 39.870 (46.530) | **3.396x** |
| `geo_distance/short` | `native` (`ndarray`) | 5.472 | 8.383 / 8.453 | `numba` | 7.218 (7.921) | **1.319x** |
| `geo_distance/medium` | `native` (`ndarray`) | 50.624 | 52.928 / 64.231 | `numba` | 67.441 (69.587) | **1.332x** |
| `geo_distance/large` | `native` (`ndarray`) | 499.115 | 511.110 / 521.040 | `numpy` | 633.930 (646.010) | **1.270x** |
| `pdf_cleaner/small` | `native` | 3.715 | 3.764 / 4.394 | `cpp_O3` | 5.795 (5.891) | **1.560x** |
| `pdf_cleaner/medium` | `native` | 43.539 | 44.566 / 45.149 | `cpp_O3` | 65.395 (67.734) | **1.502x** |
| `pdf_cleaner/large` | `native` | 426.795 | 445.470 / 445.810 | `cpp_O3` | 634.935 (652.925) | **1.488x** |
| `pii_scrubber/empty` *(extra)* | `native` | 0.074 | 0.076 / 0.076 | `cpp_O3` | 0.048 (0.051) | 0.648x |
| `pii_scrubber/short` | `native` | 0.316 | 0.326 / 0.326 | `cpp_O3` | 0.245 (0.264) | 0.777x |
| `pii_scrubber/medium` | `native` | 29.462 | 32.143 / 32.911 | `cpp_O3` | 42.224 (47.945) | **1.433x** |
| `pii_scrubber/large` | `native` | 415.105 | 508.590 / 637.775 | `cpp_O3` | 593.535 (843.440) | **1.430x** |
| `ocr_matcher/small` *(31-rd)* | `native` (`def` & `frc`) | 1.260 | 2.291 / — | `rapidfuzz` | 4.428 (8.147) | **3.513x** |
| `ocr_matcher/medium` *(31-rd)* | `native` (`def` & `frc`) | 12.720 | 13.580 / — | `rapidfuzz` | 36.553 (41.445) | **2.874x** |
| `ocr_matcher/large` *(31-rd)* | `native` (`def` & `frc`) | 62.175 | 71.125 / — | `rapidfuzz` | 360.025 (368.738) | **5.791x** |
| `rag_chunker/small` *(31-rd)* | `native` (`def` / `frc`: 0.554) | 0.576 | 0.697 / — | `c_ext` | 0.566 | 0.983x |
| `rag_chunker/medium` *(31-rd)* | `native` (`def` / `frc`: 3.353) | 3.431 | 4.316 / — | `c_ext` | 3.373 (frc comp 3.451) | 0.983x (`frc`: **1.029x**) |
| `rag_chunker/large` *(31-rd)* | `native` (`def` / `frc`: 29.425) | 29.070 | 36.700 / — | `c_ext` | 28.990 | 0.997x |

**Cumulative Ledger (`v0.2.1` → `f43e17d` → `dd79ed6` → `e1c2423` (`alpha.1`) → `eeb54cb` (`alpha.2`), p50 µs):**
- `quant_backtest/ticks_100k`: 398.405 → 395.263 → 482.468 → 370.887 → **347.202**
- `ar_spatial/small`: 38.676 → 0.702 → 0.858 → 0.566 → **0.473**
- `pii_scrubber/empty`: — → 0.430 → 0.359 → 0.120 → **0.074**
- `pii_scrubber/short`: 15.913 → 0.731 → 0.657 → 0.438 → **0.316**
- `pii_scrubber/medium`: — → — → — → 34.816 → **29.462**
- `pdf_cleaner/small`: — → — → — → 4.830 → **3.715**
- `rag_chunker/small`: 11.425 → 1.038 → 0.843 → 0.778 → **0.576** (`0.983x` vs `c_ext`)
- `rag_chunker/medium`: 30.654 → 6.900 → 5.673 → 5.018 → **3.431** (`0.983x` def / `1.029x` forced vs `c_ext`)
- `rag_chunker/large`: 145.865 → 47.245 → 42.210 → 38.835 → **29.070** (`0.997x` vs `c_ext`)

**Cold Compile Latency / Cache Hit / Build Proc RSS (`eeb54cb`, isolated `HOTLOOP_CACHE_DIR`):**
- `quant_backtest`: 3.029s cold / 24.79ms cache / 33,384 KB Python (`169,984 KB` Mojo child)
- `ar_spatial`: 3.341s cold / 53.25ms cache / 33,384 KB Python (`171,648 KB` Mojo child)
- `geo_distance`: 3.955s cold / 50.27ms cache / 33,384 KB Python (`171,264 KB` Mojo child)
- `pdf_cleaner`: 4.992s cold / 84.99ms cache / 33,384 KB Python (`169,788 KB` Mojo child)
- `pii_scrubber`: 3.790s cold / 193.68ms cache / 33,384 KB Python (`170,460 KB` Mojo child)
- `ocr_matcher`: 3.610s cold / 67.10ms cache / 33,384 KB Python (`171,264 KB` Mojo child)
- `rag_chunker`: 9.305s cold / 84.97ms cache / 33,384 KB Python (`337,752 KB` Mojo child)

---

## 5. Validation, Stability Evidence & Known Limitations (`eeb54cb`)

- **`pytest -q`:** **408 passed, 0 failed, 0 skipped** (`245.19s`, `79` expected fallback/runtime warnings, `testpaths = ["tests"]`).
- **7 Canonical Application Suites (`verify.py`):** **7,220 / 7,220 passed**, 0 mismatches (`ar_spatial` 1010, `geo_distance` 1014, `ocr_matcher` 1020, `pdf_cleaner` 1020, `pii_scrubber` 1019, `quant_backtest` 1117, `rag_chunker` 1020). Note `examples/numpy_vector/verify.py` (non-canonical demo) intentionally exercises fallback routing cleanly (`30` expected fallback/semantic checks out of 34).
- **M0-v2 Gate (`tools/run_m0_reference.py --manifest reference/m0-v2/manifest.json`):** 25/25 passed (`build_success=24`, `default_native=14`, `forced_native=19`, `failures=[]`); negative `--no-build` check failed as required (`exit 1`, `build_success=0`).
- **Math Semantics Gate (`tools/check_math_semantics.py`):** 15/15 passed, `release_blocked=false`.
- **Report Check & Cache Audit:** `benchmarks/generate_benchmark_reports.py --check` passed; `audit/test_cache_invalidation.py` 6/6 passed.
- **Generalization Suite (`benchmarks/generalization_results.json`):** 52/52 verified, 47/52 native (5 intentional `minkowski_dist_p3`, `shoelace_polygon_area`, `running_prod_mod`, `exp_weighted_average`, `sparse_dot_gather` fallbacks preserved; repo artifact restored cleanly after `pytest`).
- **Packaging / Fallback / Teardown / Concurrency:**
  - `sdist` (`53` files) byte-identical (`SDIST_CONTENT_DIFFS=[]`); `wheel` (`22` files) identical across all non-`.so` files (`WHEEL_NON_SO_DIFFS=[]`); offline wheel extract smoke `WHEEL_OK`; missing-`_fast_dispatch` fallback `MISSING_EXT_FALLBACK_OK`.
  - 3 subprocess `-X dev PYTHONMALLOC=debug` clean teardowns passed (`OK`).
  - 8-thread `PYTHONMALLOC=debug -X dev` stress test (`78,400` calls across all 7 canonical apps) passed with `ERRS=0`, RSS `41.49 MB -> 41.62 MB` (`+0.12 MB`).
- **Known Limitations & Alpha.3 Roadmap:**
  1. Unresolved `localdomain` DCO author/sign-off metadata (`gaurav <gaurav@workstation-10.localdomain>`).
  2. Small remaining margin on `pii_short` (`0.316 vs 0.245 µs`, CPython -> Mojo vectorcall + `_PyUnicode` FFI crossing) and `quant_backtest/ticks_100k` (`347.202 vs 337.680 µs`, ~2.8% LLVM instruction scheduling margin vs `numba`).
  3. `rag_chunker` closed from 18% behind in `f43e17d` and ~2.5-7.5% behind in `alpha.1` to virtual parity (`0.983x`, `0.983x`/`1.029x`, `0.997x` vs C `-O3`); remaining ~10ns on `rag_small` is indirect `_hl_mat` call boundary vs direct C function call.
  4. `α.3` targets: multi-module shared Mojo preamble caching / precompiled `.mojopkg` exploration for cold compile reduction, general comprehensions / `enumerate()` / tuple unpacking lowering, and extended non-ASCII `rag_chunker` / `str.join` fast paths.
