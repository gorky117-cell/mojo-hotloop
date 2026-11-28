# Mojo Hotloop `v0.3.0-alpha.1` Local Development Checkpoint & Ledger

**Status:** Local immutable development snapshot (`v0.3.0-alpha.1`) — **NOT approved for public publication**.  
**Exact Commit SHA:** `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`  
**Parent Checkpoint:** `dd79ed688d76ed97f2536119fb19dc4fd39e0942` (prior: `f43e17d928d54beb5d15ee9f3b92e4f7c66a67c5`)  
**Next Engineering Branch:** `v0.3.0/alpha.2-engineering` (created from `v0.3.0-alpha.1`)  
**Preserved Baseline Refs:**
- Public release tag `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`) — unchanged
- Protected branch `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`) — unchanged
- Frozen M0-v1 corpus (`reference/m0-v1`) and baseline dataset (`benchmarks/current_public_v0_2_1_20261122.json`) — byte-identical to `v0.2.1` (`git diff --exit-code v0.2.1 -- ...` exited `0`)

---

## 1. DCO / Contributor Identity Blocker (Unresolved)

`git config user.name` and `git config user.email` are unset locally/globally on this workstation. As a result, commits `f43e17d`, `dd79ed6`, and `e1c2423` (and local tag `v0.3.0-alpha.1`) carry:

```text
gaurav <gaurav@workstation-10.localdomain>
```

**Action required before any public PR/publication:** Do not rewrite contributor metadata without authorization. Prior to upstream PR submission, set maintainer-authorized `user.name` / `user.email` and re-sign/verify all DCO commit signatures cleanly.

---

## 2. Verified Recovery Procedure

To inspect, build, or restore exact `v0.3.0-alpha.1` (`e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`) without mutating `main` or active worktrees:

```bash
# 1. Verify immutable local snapshot points strictly to e1c24237ea25ae30b1d3cc33528ac4639ed64aa8
git rev-parse v0.3.0-alpha.1^{commit}

# 2. Restore into an isolated read/build worktree
git worktree add --detach /tmp/verify_alpha1 v0.3.0-alpha.1
cd /tmp/verify_alpha1

# 3. Build native dispatcher C extension cleanly
export PATH="/home/gaurav/mojo-hotloop/.venv/bin:/usr/bin:/bin"
python setup.py build_ext --inplace

# 4. Run tests / examples verification
pytest -q
for app in ocr_matcher geo_distance ar_spatial pdf_cleaner quant_backtest pii_scrubber rag_chunker; do
    python "examples/$app/verify.py"
done

# 5. Clean up temporary worktree when done
git -C /home/gaurav/mojo-hotloop worktree remove /tmp/verify_alpha1
```

This recovery procedure was executed and verified (`RECOVERED_WORKTREE_SHA=e1c24237ea25ae30b1d3cc33528ac4639ed64aa8`, `RECOVERED_BUILD_AND_PYTEST_COLLECT=OK`).

---

## 3. Accepted Compiler/Runtime Changes & Reverted Experiments

### Accepted in `e1c2423`
1. **CPython 3.12 Dict & Function Watchers + `guard_bdicts` (`hotloop/_fast_dispatch.c`):** Per-epoch watcher invalidation + direct `PyFunctionObject.func_dict` pointer checks (avoiding per-call `PyObject_GetAttr("__dict__")` and guard re-walks) with GC traverse/clear/dealloc cleanup.
2. **Boolean-Correlated Static Return-Origin Elision (`hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`):** Abstract interpretation over pure boolean state flags (`_solve_static_returns`), eliminating loop `_hotloop_origin_*` writes while preserving exact `is` object provenance.
3. **Bounded Integer Interval Prover (`hotloop/_opt_analysis.py`, `hotloop/ast_transpiler.py`):** Flow-sensitive parameter range proving (`prove_bounded_int_ops`, ±`1 << 40` gate with `@no_inline _slow` arbitrary-precision fallback) plus proven non-negative slice clamping.
4. **Loop Body & Codegen Cleanups (`hotloop/ast_transpiler.py`):** `@no_inline` error throwers and cold C-API fallbacks, inline `8B`/`16B` stores in `_ByteBuf.write_bytes`, single-`_PyUnicodePtr` `ast.While` UCS1/2/4 unswitching, `stack_pairs = 128` in `_slice_list_meta`, and selective `@always_inline` for byte-stream and `<= 120`-node non-`StaticTuple` helpers.
5. **Clean Test Discovery & Regression Suite (`pyproject.toml`, `tests/test_v030_optimizations.py`):** `testpaths = ["tests"]` + 6 dedicated v0.3.0 regression tests covering boundary sizes `0..512`.

### Reverted Experiments
- `@always_inline` on `fn_slice_list_str` (`_native_chunk_document`): bloated `_fc_chunk_document` and regressed `rag_large` (`40.947 vs 39.842 µs`).
- `@always_inline` on `_bs_` / `> 120`-node helpers: bloated `_fc_scrub_pii` without speeding up `pii_short`.
- `stack_pairs = 64` for `slice_list_str`: caused `rag_large` (~115 chunks) to spill stack -> heap; `128` keeps all 3 tiers stack-resident.

---

## 4. `v0.3.0-alpha.1` Benchmark Ledger (Exact `e1c2423`)

Protocol: 21 interleaved trials on identical payloads against fastest strictly equivalent Python-callable competitors (`numba`, `numpy`, `rapidfuzz`, `regex`, `cpp_O3` `cpp_clean_pdf`/`cpp_scrub_pii`, `c_ext` `c_chunk_document`). Codon JIT is unavailable in this environment (`ModuleNotFoundError: No module named 'codon'`). Peak process RSS: `179,876 KB`.

| Case | Backend (`_last_backend`) | Mojo p50 (µs) | Mojo p95 / p99 (µs) | Fastest Competitor | Comp p50 (p95) (µs) | Speedup vs Comp |
|---|---|---:|---:|---|---:|---:|
| `quant_backtest/ticks_100k` | `native` | 370.887 | 386.940 / 391.345 | `numba` | 361.585 (370.228) | 0.975x |
| `ar_spatial/small` | `native` (`ndarray`) | 0.566 | 0.939 / 0.971 | `numba` | 0.947 (1.112) | **1.672x** |
| `ar_spatial/medium` | `native` (`ndarray`) | 1.722 | 2.156 / 2.756 | `numba` | 4.553 (5.667) | **2.645x** |
| `ar_spatial/large` | `native` (`ndarray`) | 13.705 | 15.735 / 16.340 | `numba` | 47.215 (52.425) | **3.445x** |
| `geo_distance/short` | `native` (`ndarray`) | 5.596 | 7.217 / 8.109 | `numba` | 7.129 (9.767) | **1.274x** |
| `geo_distance/medium` | `native` (`ndarray`) | 54.389 | 62.152 / 81.204 | `numba` | 72.105 (80.286) | **1.326x** |
| `geo_distance/large` | `native` (`ndarray`) | 543.255 | 591.550 / 593.405 | `numpy` | 707.710 (801.390) | **1.303x** |
| `pdf_cleaner/small` | `native` | 4.830 | 9.820 / 10.126 | `cpp_O3` | 7.304 (11.142) | **1.512x** |
| `pdf_cleaner/medium` | `native` | 47.351 | 60.806 / 69.000 | `cpp_O3` | 70.774 (94.375) | **1.495x** |
| `pdf_cleaner/large` | `native` | 498.635 | 603.870 / 797.920 | `cpp_O3` | 700.175 (872.455) | **1.404x** |
| `pii_scrubber/empty` *(extra)* | `native` | 0.120 | 0.125 / 0.129 | `cpp_O3` | 0.086 (0.090) | 0.712x |
| `pii_scrubber/short` | `native` | 0.438 | 0.487 / 0.493 | `cpp_O3` | 0.316 (0.339) | 0.722x |
| `pii_scrubber/medium` | `native` | 34.816 | 39.304 / 42.776 | `cpp_O3` | 44.241 (51.266) | **1.271x** |
| `pii_scrubber/large` | `native` | 621.940 | 1191.345 / 1372.380 | `cpp_O3` | 810.225 (1175.905) | **1.303x** |
| `ocr_matcher/small` | `native` (def & forced) | 1.528 | 1.655 / 1.674 | `rapidfuzz` | 4.981 (5.167) | **3.259x** |
| `ocr_matcher/medium` | `native` (def & forced) | 14.790 | 16.773 / 16.837 | `rapidfuzz` | 42.000 (44.358) | **2.840x** |
| `ocr_matcher/large` | `native` (def & forced) | 69.725 | 84.750 / 90.875 | `rapidfuzz` | 394.075 (435.113) | **5.652x** |
| `rag_chunker/small` | `native` (def / frc: 0.766) | 0.778 | 1.002 / 1.030 | `c_ext` | 0.720 (0.783) | 0.925x |
| `rag_chunker/medium` | `native` (def / frc: 5.161) | 5.018 | 5.424 / 6.031 | `c_ext` | 4.953 (5.843) | 0.987x |
| `rag_chunker/large` | `native` (def / frc: 38.520) | 38.835 | 44.525 / 44.590 | `c_ext` | 38.160 (45.590) | 0.983x |

**Same-Host Historical Comparison (`v0.2.1` → `f43e17d` → `dd79ed6` → `e1c2423`, p50 µs):**
- `quant_backtest/ticks_100k`: 398.405 → 395.263 → 482.468 → **370.887**
- `ar_spatial/small`: 38.676 → 0.702 → 0.858 → **0.566**
- `pii_scrubber/short`: 15.913 → 0.731 → 0.657 → **0.438**
- `pii_scrubber/empty`: — → 0.430 → 0.359 → **0.120**
- `rag_chunker/small`: 11.425 → 1.038 → 0.843 → **0.778**
- `rag_chunker/medium`: 30.654 → 6.900 → 5.673 → **5.018**
- `rag_chunker/large`: 145.865 → 47.245 → 42.210 → **38.835**

**Cold Compile Latency / Cache Hit / Build Proc RSS (`e1c2423`):**
- `quant_backtest`: 10.989s cold / 34.10ms cache / 20,980 KB
- `ar_spatial`: 12.836s cold / 58.50ms cache / 21,000 KB
- `geo_distance`: 11.574s cold / 59.60ms cache / 21,148 KB
- `pdf_cleaner`: 10.520s cold / 106.70ms cache / 21,536 KB
- `pii_scrubber`: 10.543s cold / 214.80ms cache / 21,876 KB
- `ocr_matcher`: 10.275s cold / 81.80ms cache / 21,372 KB
- `rag_chunker`: 9.882s cold / 79.90ms cache / 21,396 KB

---

## 5. Validation, Stability Evidence & Known Limitations (`e1c2423`)

- **`pytest -q`:** 406 passed, 0 failed (`448.09s`, `testpaths = ["tests"]`).
- **7 Application Suites (`verify.py`):** 7,220 / 7,220 passed, 0 mismatches.
- **M0-v2 Gate (`tools/run_m0_reference.py --manifest reference/m0-v2/manifest.json`):** 25/25 passed (`build_success=24`, `default_native=14`, `forced_native=19`, `failures=[]`); negative `--no-build` check failed as required (`exit 1`, `build_success=0`). Frozen `reference/m0-v1` differed only on the 6 expected `M0-13..15` forced/strict rows now promoted to native.
- **Math Semantics Gate (`tools/check_math_semantics.py`):** 15/15 passed, `release_blocked=false`.
- **Report Check & Cache Audit:** `benchmarks/generate_benchmark_reports.py --check` passed; `audit/test_cache_invalidation.py` 6/6 passed.
- **Generalization Suite (`benchmarks/generalization_results.json`):** 52/52 verified, 47/52 native, median 7.43x speedup.
- **Packaging / Fallback / Teardown / Concurrency:**
  - `sdist` (`52` files) byte-identical across clean builds (`sdist_content_diffs: []`); wheel (`22` files) matches across Python/metadata files (C `.so` ELF debug/build-id varies by build path); offline wheel smoke passed; missing-`_fast_dispatch*.so` fallback passed.
  - `_fast_dispatch` survived 4 `Py_Initialize()` / `Py_FinalizeEx()` cycles (`OK`); 3 subprocess `-X dev` `PYTHONMALLOC=debug` shutdowns passed (`OK`); 8-thread `PYTHONMALLOC=debug -X dev` stress (89,600 calls across all 7 apps) passed with `0` errors and `+0.00 MB` RSS growth (`41.57 MB` mid vs `41.57 MB` after).
- **Known Limitations:**
  1. Unresolved `localdomain` DCO author/sign-off metadata (`gaurav <gaurav@workstation-10.localdomain>`).
  2. Full `import hotloop` across repeated in-process `Py_Initialize()` / `Py_FinalizeEx()` aborts on cycle 1 inside `uv` CPython 3.12.16 stdlib `ctypes` (`stdlib ctypes rc=134`, reproduced without `hotloop`).
  3. Small irreducible boundary margins vs hand-written C (`rag_*`, `pii_short`) and Numba LLVM loop alignment (`quant_backtest`).
  4. ~9.9s–12.8s cold compilation latency per module (driven in part by unconditional emission of unused runtime helper boilerplate).
