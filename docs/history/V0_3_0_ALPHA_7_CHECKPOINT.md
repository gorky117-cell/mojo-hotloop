# Mojo Hotloop v0.3.0-alpha.7 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.7-engineering` (local unreleased development version `0.3.0a7.dev0`)
- **Upstream Published Tag Preserved**: `v0.3.0a4` -> `e5e213193e356ad39c6f56e21661f9067fb4ae49` (untouched)
- **Stable Main / Prior Checkpoints Preserved**: `main` / `v0.2.1` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`), `checkpoint/v0.3.0-alpha.1`..`alpha.6` (`checkpoint/v0.3.0-alpha.6` = `06fca101bc624fdff53b426b06b044e876947a00`, untouched)
- **Toolchain Verified**: `Mojo 1.2.0 (2016d0cd)`, `CPython 3.12.16`, `Linux x86_64` (`--fp-mode contract=off`)

---

## 1. Key Engineering Changes in Alpha.7

1. **Versioning (`f6fc4c3`)**:
   - Bumped unreleased development version to `0.3.0a7.dev0` in `pyproject.toml`, `hotloop/__init__.py`, `tools/native_ci_preflight.py`, and `.github/workflows/ci.yml` without altering published `v0.3.0a4` assets or tags.

2. **Priority 1 — Eliminated Real-World String Search Regression (`3160618`)**:
   - Added zero-copy borrowed UTF-8 string view (`_StrView`) + zero-allocation C `memchr`/`memmem` byte search inside UTF-8 buffers with exact CPython byte-to-codepoint offset translation.
   - Turned the Alpha.6 `log_scan_metrics(len=2432)` regression (**`0.06x`**) into **`2.07x` faster than CPython** (~34.5x net improvement), preserving Unicode surrogate safety, NUL bytes, and fallback parity.

3. **Priority 2 — Commercial Hot-Loop Performance & SIMD UTF-8 Acceleration (`8fc9d98`)**:
   - Added x86_64 `rdtsc` guard (`hl_read_tsc`) in `hotloop/_fast_dispatch.c` gating `hl_monotonic_ns(1)` stat-check calls when `check_interval_ns >= 10_000_000` and `< 100,000` cycles elapsed.
   - Added 32-byte AVX2 SIMD `_utf8_pmovmskb` scan, SIMD `_utf8_rfind_bytes`, SIMD `_utf8_count_raw` (`pop_count` 1-byte and multi-byte bitmask scan), and closer-end codepoint indexing inside `hotloop/ast_transpiler.py`.
   - Improved `unicode_doc_probe(1940cp)` from **`0.38x`** -> **`2.56x` faster than CPython** while holding `quant_backtest` at LLVM `-O3` strict IEEE-754 parity (`0.999x` vs Numba under `--fp-mode contract=off`).

4. **Priority 3 — General Python Support & CFG Provenance (`e39b750`, `b22f8ac`, `c875148`)**:
   - Lowered `str.strip`/`lstrip`/`rstrip` (exact CPython Unicode whitespace), `str.replace`, `str.split`, `int(str)` (`ValueError`/sign/`_` parity + safe overflow/non-ASCII fallback), `str * int`, and `"x".join(gen_expr)` using aliasing-safe `StringSlice` helpers to satisfy Mojo 1.2 ASAP lifetimes.
   - Added `dict.setdefault`, `dict.update`, `dict.copy`, `dict == dict` / `!=`, `list.extend`, `list.pop`, `list.reverse`, `sorted(xs, reverse=...)` (stable bottom-up merge sort preserving `-0.0` vs `+0.0` Timsort parity), plus expanded `_StrView` lowering across `+`, `min`/`max`, `.join`, dicts, and tuples.
   - Upgraded `_return_origin.py` CFG provenance (`_prov_nonempty`, `Continue`-safe strictly dominating assignments, non-aliasing `+=` arithmetic accumulation) and ensured `restricted` Python-only entries validate AST syntax while deferring parameter mutations safely to Python fallback.

5. **Priority 4 — Compilation Cache & Staging Efficiency (`adf819d`)**:
   - Replaced randomized `.hotloop-build-*` temp staging directories with deterministic, `flock`-guarded `__mojocache__/.stage_<module>/` staging inside `verify_cache_directory`-validated directories with `O_NOFOLLOW` lock files and strict pre/post cleanup.
   - Controlled experiment showed `rag_chunker` cold compile (`8.50s` empty `MODULAR_CACHE_DIR`) matched `quant_backtest`/`ocr_matcher`/`pii_scrubber` (`8.68s`–`9.69s`); the `11.65s` outlier on repeated rebuilds was caused by randomized temp paths bypassing `~/.cache/modular/.mojo_cache`. Deterministic staging cuts repeat/warm rebuilds by **`2.2x`–`4.3x`** (`examples/rag_chunker`: `11,653 ms` -> `4,449–5,267 ms`; unseen multi-kernel test module: `14,202 ms` cold -> `3,260 ms` warm).
   - **Rejected & abandoned experiments**:
     - `HOTLOOP_PRECOMPILE=1` by default: tested across all 7 canonical cold builds (`34,837 ms` vs `29,618 ms` normal) — regressed `pii_scrubber` (`3,411 ms -> 8,535 ms`, `+5.1s`) and `ocr_matcher` (`2,995 ms -> 8,498 ms`, `+5.5s`); kept opt-in only.
     - `UnsafePointer.unsafe_origin_cast[ImmUntrackedOrigin]()` on temporary UTF-8 slice arguments: broke Mojo ASAP lifetime linkage (`var _u8s_1` freed before read); replaced cleanly with `StringSlice` parameters.

---

## 2. Final Competitive 20-Case Benchmark Matrix

21-round interleaved matrix (`bench_alpha6.py 21 all`), plus 31-round paired run (`quant,pii,rag`) on final Alpha.7 commit `c875148`:

| Case | Route | Mojo p50 (21r / 31r) | Mojo p95 (21r / 31r) | Competitor p50 | Speedup Ratio (vs Comp) |
|------|-------|----------------------|----------------------|----------------|-------------------------|
| `quant_backtest/ticks_100k` | `native` | `456.242us` / **`443.903us`** | `1029.953us` / **`474.397us`** | `numba`: `452.205us` / `443.510us` | `0.991x` / **`0.999x`** |
| `ar_spatial/small` | `native` | **`0.758us`** | `0.972us` | `numba`: `1.468us` | **`1.937x`** |
| `ar_spatial/medium` | `native` | **`2.462us`** | `2.961us` | `numba`: `7.544us` | **`3.065x`** |
| `ar_spatial/large` | `native` | **`18.530us`** | `26.355us` | `numba`: `67.745us` | **`3.656x`** |
| `geo_distance/short` | `native` | **`6.524us`** | `7.069us` | `numba`: `8.479us` | **`1.300x`** |
| `geo_distance/medium` | `native` | **`56.549us`** | `71.109us` | `numba`: `75.323us` | **`1.332x`** |
| `geo_distance/large` | `native` | **`564.137us`** | `607.592us` | `numba`: `753.323us` | **`1.335x`** |
| `pdf_cleaner/small` | `native` | **`4.143us`** | `4.746us` | `cpp_O3`: `6.898us` | **`1.665x`** |
| `pdf_cleaner/medium` | `native` | **`47.435us`** | `50.445us` | `cpp_O3`: `76.107us` | **`1.604x`** |
| `pdf_cleaner/large` | `native` | **`474.247us`** | `523.582us` | `cpp_O3`: `766.938us` | **`1.617x`** |
| `pii_scrubber/empty` | `native` | `0.072us` / **`0.071us`** | `0.120us` / **`0.081us`** | `cpp_O3`: `0.053us` | `0.731x` / **`0.746x`** |
| `pii_scrubber/short` | `native` | **`0.292us`** / `0.298us` | `0.469us` / **`0.338us`** | `cpp_O3`: `0.324us` / `0.315us` | **`1.112x`** / `1.056x` |
| `pii_scrubber/medium` | `native` | `30.665us` / **`29.963us`** | `37.321us` / **`32.597us`** | `cpp_O3`: `53.320us` / `52.925us` | `1.739x` / **`1.766x`** |
| `pii_scrubber/large` | `native` | **`369.325us`** / `375.560us` | `382.676us` / `420.450us` | `cpp_O3`: `882.478us` / `872.325us` | **`2.389x`** / `2.323x` |
| `ocr_matcher/small` | `native` | **`1.600us`** (`frc 1.619us`) | `1.868us` | `rapidfuzz`: `5.719us` | **`3.574x`** (`frc 3.458x`) |
| `ocr_matcher/medium` | `native` | **`15.917us`** (`frc 16.575us`) | `26.957us` | `rapidfuzz`: `46.237us` | **`2.905x`** (`frc 2.809x`) |
| `ocr_matcher/large` | `native` | **`71.188us`** (`frc 73.975us`) | `95.112us` | `rapidfuzz`: `447.912us` | **`6.292x`** (`frc 6.299x`) |
| `rag_chunker/small` | `native` | `0.762us` (`frc 0.749us`) / `0.790us` | `1.231us` / `0.897us` | `c_ext`: `0.726us` / `0.720us` | `0.952x` (`frc 0.953x`) / `0.911x` |
| `rag_chunker/medium` | `native` | `5.408us` (`frc 5.494us`) / `5.405us` | `7.631us` / `6.458us` | `c_ext`: `5.304us` / `5.244us` | `0.981x` (`frc 0.950x`) / `0.970x` |
| `rag_chunker/large` | `native` | **`40.257us`** (`frc 39.453us`) / **`41.362us`** | `52.425us` / `62.673us` | `c_ext`: `40.578us` / `41.815us` | **`1.008x`** / **`1.011x`** |

- **Benchmark Peak RSS**: `180,724 KB` (`21r` all), `179,696 KB` (`31r` `quant,pii,rag`).

---

## 3. Expanded Real-World End-to-End Benchmarks (vs Pure CPython)

Measured end-to-end (including dispatcher/wrapper entry checks, C-API unboxing/boxing, and return provenance) with 15 interleaved rounds (`cold` compile = `14,202 ms`, `warm` incremental rebuild = `3,260 ms`):

| Workload | Route | Mojo p50 | Mojo p95 | CPython p50 | Speedup | Honest Notes |
|----------|-------|----------|----------|-------------|---------|--------------|
| `log_scan_metrics(len=2432)` | `native` | `1.882us` | `1.995us` | `3.899us` | **`2.07x`** | Fixed Alpha.6 `0.06x` regression |
| `log_scan_metrics(len=30)` | `native` | `0.296us` | `0.350us` | `0.683us` | **`2.31x`** | `_StrView` short-string scan |
| `http_log_classifier(len=67)` | `native` | `0.265us` | `0.294us` | `0.675us` | **`2.55x`** | Multi-prefix/infix request scoring |
| `http_log_classifier(len=375)` | `native` | `0.647us` | `0.770us` | `1.734us` | **`2.68x`** | Offset-bounded `.count()` + checks |
| `unicode_doc_probe(1940cp)` | `native` | `0.844us` | `0.929us` | `2.159us` | **`2.56x`** | Improved from `0.38x` via AVX2 UTF-8 SIMD |
| `score_log_batch(default,n=280)` | `native` | `193.630us` | `197.965us` | `194.541us` | **`1.00x`** | `list[str]` C-FFI unboxing + `split`/`dict` matches CPython |
| `score_log_batch(forced,n=280)` | `native` | `199.938us` | `203.664us` | `198.849us` | `0.99x` | `force_native=True` on identical `list[str]` batch |
| `csv_clean_sum(rows=300)` | `python_fallback_semantics` | `193.123us` | `205.767us` | `183.826us` | `0.95x` | Safe fallback (`csv_clean_sum` semantics guard) adds wrapper dispatch cost (~5%) |

---

## 4. Mandatory Acceptance, Security & Packaging Gates

- **Full Test Suite (`pytest -q`)**: **`430 passed, 0 failed`** (`308.19s`).
- **7 Canonical App Verifies (`7,220` checks total)**: `quant_backtest` (`1117/1117`), `pii_scrubber` (`1019/1019`), `rag_chunker` (`1020/1020`), `ocr_matcher` (`1020/1020`), `geo_distance` (`1014/1014`), `ar_spatial` (`1010/1010`), `pdf_cleaner` (`1020/1020`) — **`7,220/7,220` passed, 0 mismatches**.
- **Legacy `examples/numpy_vector` Check (Reported Separately)**: Intentionally outside the 7 canonical apps; ran `34` checks with `30` backend-policy mismatches (`python_fallback_stale_cache`, previously collection FFI/provenance fallback expectation mismatch vs hardcoded `'native'` assertion).
- **M0-v3 Positive & Negative Controls (`tools/run_m0_reference.py`)**:
  - Frozen `reference/m0-v1` & `reference/m0-v2`: `git diff --exit-code` clean (untouched).
  - Positive (`reference/m0-v3/manifest.json`): **`25/25`** (`build_success=25`, `default_native=15`, `forced_native=20`, `failures=[]`).
  - Negative (`--no-build`): Exited `1` (`build_success=0`, `55` expected required-native refusal failures).
- **Math Semantics (`tools/check_math_semantics.py`)**: `15` cases, `0` mismatches (`release_blocked: false`).
- **Cache Invalidation & Toolchain Security (`audit/test_cache_invalidation.py`)**: `6/6` passed (`28.615s`).
- **Benchmark Reports Integrity (`benchmarks/generate_benchmark_reports.py --check`)**: Passed cleanly.
- **Offline Packaging & Isolated Smoke Install**: Built `mojo_hotloop-0.3.0a7.dev0-cp312-cp312-linux_x86_64.whl` (`250,055 B`) and `mojo_hotloop-0.3.0a7.dev0.tar.gz` (`262,905 B`) with `--no-isolation`; installed `--no-index --no-deps` into isolated `/tmp/a7_iso_venv` and passed `tools/native_ci_smoke.py`.
- **Allocator & Concurrency Stress (`PYTHONMALLOC=debug -X dev`)**: `4` threads x `250` mixed iterations across all 7 canonical apps (`STRESS_OK totals=[33250, 33250, 33250, 33250]`, `VmRSS 32,100 KB -> 32,612 KB`, `delta=512 KB`, zero refcount/allocator faults).
- **Detached Git Worktree**: `git worktree add --detach` at `c875148` verified clean checkout and consistent `0.3.0a7.dev0` version metadata across `pyproject.toml` and `hotloop/__init__.py`.

---

## 5. Remaining Limitations & Recovery Procedure

1. **`pii_scrubber/empty` (~18ns) & `rag_chunker/small` (~5–9%)**: Dispatcher security/provenance guards vs raw C `METH_O` on near-empty inputs remain the irreducible safety floor unless specialized zero-arg/empty fast-guards prove worthwhile.
2. **Compound `list[str]` ETL pipelines (`score_log_batch`)**: C-FFI element unboxing + Mojo heap allocations (`split`/`dict`) roughly break even (`~1.00x`) with CPython's C `str`/`dict` loops; best wins remain compute/string-scan kernels without per-element list/string heap churn.
3. **Legacy `examples/numpy_vector`**: Requires `list[float]` return provenance/aliasing expansion if native execution is desired for `exponential_decay_filter`.

**Recovery / Rollback**:
- Stay on local engineering history: `git checkout v0.3.0/alpha.7-engineering`
- Roll back to Alpha.6 checkpoint: `git reset --hard checkpoint/v0.3.0-alpha.6`
- Preserved refs never to rewrite: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.7`.
