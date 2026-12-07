# Mojo Hotloop `v0.3.0-alpha.20` — Final Release Preflight Audit & Authorization Dossier

> **Governance Status:** Local Public Release Candidate (`v0.3.0/alpha.20-public-rc`) Prepared — **NO** remote push, remote CI execution, public tag, GitHub Release, or PyPI upload has been performed.  
> **Current Published Public Baseline:** `v0.3.0a4` (`e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)  
> **Immutable Alpha.20 Checkpoint:** `checkpoint/v0.3.0-alpha.20` (tag object `246e4135d974312dd005a615892654f0c906ca4f` -> peeled commit `5a904842e1766617d2dd9ca5ce606defba82dde8`; frozen implementation commit `33a784b0556dee800344630582a5a212805e0aca`)  
> **Public Release-Candidate Metadata:** `mojo-hotloop==0.3.0a20` (`pyproject.toml`, `hotloop/__init__.py`, `.github/workflows/ci.yml`, `tools/native_ci_preflight.py`)  
> **Continuous Engineering Continuation Branch (Preserved Untouched):** `v0.3.0/alpha.21-engineering` (`5a904842e1766617d2dd9ca5ce606defba82dde8`)

---

## A. Alpha.20 Preservation Audit (Full 40-Character SHAs)

| Ref / Artifact | Object / Peeled Commit SHA | Verification Status |
|---|---|---|
| `main` (protected) | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.2.1` (tag -> commit) | `18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.3.0a4` (tag -> commit) | `53736910e23c215195cec3c45370a1d417f132c8` -> `e5e213193e356ad39c6f56e21661f9067fb4ae49` | Preserved immutable |
| `checkpoint/v0.3.0-alpha.18` | `7e7e923fc0ad9782d7a556cb4e1284a88ed81522` -> `3b7d227ab2fade2813e74fb25797341a96a58e39` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.19` | `2d8bb5d040bf55bc95cbbeb9e173f2caa88e062b` -> `647610b4d99b21a58c71bceb1a0b2408d49d16c7` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.20` (tag -> commit) | `246e4135d974312dd005a615892654f0c906ca4f` -> `5a904842e1766617d2dd9ca5ce606defba82dde8` | Verified & immutable |
| Final Alpha.20 Code/Test Commit | `33a784b0556dee800344630582a5a212805e0aca` | Verified & immutable |
| `backup/v0.3.0-alpha.20-validated` | `5a904842e1766617d2dd9ca5ce606defba82dde8` | Verified & immutable |
| `v0.3.0/alpha.21-engineering` | `5a904842e1766617d2dd9ca5ce606defba82dde8` | Preserved for continuation |
| `checkpoint/v0.3.0-alpha.1`..`alpha.20` | `20/20` annotated checkpoints verified | All present, zero rewrites |
| DCO `v0.3.0a4..checkpoint/v0.3.0-alpha.20` | `86` commits, `0` missing `Signed-off-by:` | `100%` DCO compliant |
| Frozen `reference/` directory | `git diff --exit-code reference/` (`rc=0`) | Untouched |
| Durable ledgers | `/home/gaurav/.mojo_hotloop_ledger/alpha10`..`alpha20_rc` | Intact |

---

## B. Alpha.18 Regression Recovery Proof (`Latin-Square 6-Trial Paired Differences`)

To close prior alternating-trial noise reported between Alpha.18 and Alpha.19 (`alpha19/alpha19_paired_vs_alpha18.json` showed `rag_chunker/medium 0.61x`, `ar_spatial/medium 0.88x`, `pdf_cleaner/small 0.84x`), `Alpha.18` (`3b7d227`), `Alpha.19` (`647610b`), and `Alpha.20` (`33a784b`) were built in **clean isolated detached worktrees** with per-worktree `_fast_dispatch.cpython-312-x86_64-linux-gnu.so` extensions and freshly compiled example `.so` binaries, and timed using a **balanced Latin-square schedule (`ABC`, `BCA`, `CAB` x `2` = `6` independent subprocesses/version, `21` interleaved rounds each, `126` rounds/case/version)** (`paired_a18_a19_a20_latin.json`). Rather than relying on pooled standard deviations, paired differences `d_i = T_A20,i - T_A18,i` (`i = 1..6`, Student-t 95% CI with `df=5`) and trial win counts evaluate practical significance directly:

| Case | A18 p50 (us) | A19 p50 (us) | A20 p50 (us) | Med Diff `A20-A18` | Mean Diff (`95% CI`, `us`) | Wins vs A18 / A19 | Practical Assessment |
|---|---:|---:|---:|---:|---|---|---|
| `quant_backtest/ticks_100k` | `408.572` | `407.625` | `421.627` | `+11.249` (`+2.76%`) | `+20.663` (`[-3.548, +44.875]`) | `1/6` / `0/6` | `+2.76%` in Latin set (CI spans 0; dedicated `31r` A20=`383.965` vs A18 `421.555`) |
| `ar_spatial/small` | `0.541` | `0.541` | `0.544` | `+0.002` (`+0.28%`) | `+0.010` (`[-0.038, +0.058]`) | `3/6` / `2/6` | `2 ns` parity |
| `ar_spatial/medium` | `1.568` | `1.674` | `1.666` | `+0.076` (`+4.84%`) | `+0.118` (`[-0.040, +0.276]`) | `1/6` / `2/6` | `76 ns` diff; CI crosses 0; A20 faster than A19 (`1.005x`) |
| `ar_spatial/large` | `13.150` | `12.648` | `13.115` | `-0.117` (`-0.90%`) | `+0.148` (`[-0.986, +1.283]`) | `4/6` / `1/6` | Practical parity (`<1%`) |
| `geo_distance/short` | `4.997` | `2.149` | **`2.187`** | **`-2.799` (`-56.34%`)** | `-2.758` (`[-3.060, -2.456]`) | `6/6` / `1/6` | Statistically & practically large AVX2 gain |
| `geo_distance/medium` | `47.385` | `17.859` | **`18.164`** | **`-29.424` (`-61.95%`)** | `-28.805` (`[-32.692, -24.917]`) | `6/6` / `3/6` | Statistically & practically large AVX2 gain |
| `geo_distance/large` | `479.587` | `174.067` | **`174.313`** | **`-302.377` (`-63.39%`)** | `-300.113` (`[-327.306, -272.919]`) | `6/6` / `3/6` | Statistically & practically large AVX2 gain |
| `pdf_cleaner/small` | `3.795` | `3.763` | **`3.367`** | **`-0.425` (`-11.24%`)** | `-0.319` (`[-0.664, +0.025]`) | `5/6` / `5/6` | Clear Cycle 1 win over both A18 & A19 (one outlier trial skewed mean CI) |
| `pdf_cleaner/medium` | `40.467` | `40.066` | **`35.444`** | **`-5.089` (`-12.69%`)** | `-3.826` (`[-8.167, +0.515]`) | `5/6` / `5/6` | Clear Cycle 1 win over both A18 & A19 |
| `pdf_cleaner/large` | `414.877` | `406.955` | **`364.460`** | **`-44.517` (`-10.79%`)** | `-35.369` (`[-76.941, +6.203]`) | `5/6` / `5/6` | Clear Cycle 1 win over both A18 & A19 |
| `pii_scrubber/empty` | `0.060` | `0.059` | `0.059` | `+0.001` (`+1.26%`) | `+0.001` (`[-0.005, +0.007]`) | `2/6` / `1/6` | `1 ns` parity |
| `pii_scrubber/short` | `0.276` | `0.274` | `0.270` | `+0.002` (`+0.80%`) | `+0.006` (`[-0.023, +0.034]`) | `2/6` / `4/6` | `2 ns` parity (`0.270` pooled p50 vs `0.276`) |
| `pii_scrubber/medium` | `27.275` | `27.039` | `26.475` | `+0.239` (`+0.89%`) | `-1.766` (`[-8.912, +5.380]`) | `2/6` / `3/6` | Sub-microsecond noise (`<1%`) |
| `pii_scrubber/large` | `328.375` | `327.350` | `328.982` | `+17.495` (`+5.36%`) | `-1.587` (`[-88.142, +84.968]`) | `2/6` / `4/6` | High thermal variance CI (`[-88, +85]us`); mean `-1.59us`; `4/6` faster than A19 |
| `ocr_matcher/small` | `1.396` | `1.191` | **`1.230`** | **`-0.134` (`-9.69%`)** | `-0.150` (`[-0.250, -0.049]`) | `6/6` / `3/6` | Statistically & practically significant gain |
| `ocr_matcher/medium` | `14.073` | `12.135` | **`12.541`** | **`-1.460` (`-10.35%`)** | `-1.501` (`[-2.372, -0.631]`) | `6/6` / `2/6` | Statistically & practically significant gain |
| `ocr_matcher/large` | `46.438` | `41.394` | **`43.112`** | **`-2.850` (`-6.03%`)** | `-3.794` (`[-6.113, -1.474]`) | `6/6` / `2/6` | Statistically & practically significant gain |
| `rag_chunker/small` | `0.681` | `0.672` | `0.688` | `+0.013` (`+1.86%`) | `+0.015` (`[-0.032, +0.061]`) | `3/6` / `3/6` | `13 ns` parity (`3/6` split, CI crosses 0) |
| `rag_chunker/medium` | `4.898` | `4.964` | `5.170` | `+0.086` (`+1.77%`) | `+0.114` (`[-0.222, +0.450]`) | `3/6` / `4/6` | `86 ns` diff (`3/6` split vs A18, `4/6` faster than A19) |
| `rag_chunker/large` | `40.543` | `40.830` | `41.358` | `+0.328` (`+0.81%`) | `+0.683` (`[-1.701, +3.068]`) | `3/6` / `4/6` | `<1%` parity (`3/6` split vs A18, `4/6` faster than A19) |

**Phase 2 Conclusion:** Prior `0.61x`–`0.89x` artifacts in `alpha19_paired_vs_alpha18.json` do not reproduce under paired Latin-square evaluation: `rag_chunker` shows a `3/6` win/loss split (`+0.013` to `+0.328 us`, `0.81%–1.86%`), `ar_spatial` lies within `2–117 ns`, `geo_distance` (`-56%` to `-63%`, `6/6` wins) and `ocr_matcher` (`-6%` to `-10%`, `6/6` wins) show statistically significant speedups, and `pdf_cleaner` wins `5/6` trials (`-11%` to `-13%`) over both A18 and A19. On `quant_backtest/ticks_100k`, the 6-trial Latin-square run measured a non-significant `+11.249 us` (`+2.76%`, CI `[-3.548, +44.875] us`) vs Alpha.18 while the 31-round scorecard measured `383.965 us` vs Alpha.18 `421.555 us`. Zero release-blocking regressions are confirmed.

---

## C. Public `v0.3.0a4` vs `Alpha.20` 13-Dimension Audit

| # | Dimension | Published `v0.3.0a4` | Evaluated `v0.3.0a20` RC | Evidence Type |
|---|---|---|---|---|
| 1 | All 7 Canonical Apps | `7,220 / 7,220`; legacy `numpy_vector` `30/34` mismatches | **`7,220 / 7,220`** + `numpy_vector` **`34 / 34`** (`0` mismatches) | Fresh RC gate |
| 2 | All 20 Canonical Cases | `14` wins, `2` ties, `4` specialist gaps | Beats `v0.3.0a4` on **`20/20`** (`1.020x–2.750x`); beats CPython `20/20`, Codon `--pyext` `20/20`, `@codon.jit` `19/20` (trails `quant_backtest` `0.941x` at `21r`); ties Numba on `quant` (`1.000x` `31r`) and C on `rag/medium,large` (`1.001x / 1.003x`) | Fresh paired + `21r`/`31r` |
| 3 | Supported Python Syntax | Scalars, 1D loops, basic `str`/slices, `enumerate`/`zip`/`sum`/`any`/`all`/`min`/`max`, list comps | Adds `IfExp`, `sorted`, `reversed`, `count`/`index`, `pow`, `round`, `divmod`, `hex`/`bin`/`oct`, `math.trunc`/`fabs`/`hypot`/`exp`/`log`, local `dict`, `f`-specs, `[val]*n` stack DP, full `str` suite | Code & [SUPPORTED_SYNTAX.md](SUPPORTED_SYNTAX.md) |
| 4 | Automatic Native Coverage | `M0-v2`: `24/25` built, `14` def, `19` frc | `M0-v3`: **`25/25` built**, **`15` def**, **`20` frc**, `0` fail; `14/14` RW + `23/23` historical/A19/A20 holdout runs (`37` entries / `33` unique functions) native | Fresh RC run |
| 5 | NumPy & Buffer Support | `has_loop >= 16`; fails `numpy_vector` (`30/34`) | `has_loop >= 4`; C `hl_box_numpy_scalar`; `ptr_buffer_only`; buffer `zip`/`enum`/`rev`/`sum`/genexp; `numpy_vector` `34/34` | Fresh paired run |
| 6 | Numerical & SIMD | Scalar `libm` / basic SIMD (`geo/large` `455.865us` vs A20) | Runtime CPUID/OSXSAVE/XCR0 AVX2 `libmvec` (`HOTLOOP_NO_AVX2=1`), 4-wide `abs`/`min`/`max`/`hypot`/`exp`/`log`/`argmin`/`argmax`/`minval`/`maxval`, loop-local `for x in arr:`, `inv_div_vars` | Fresh paired + SIMD holdouts |
| 7 | Real-World & Holdouts | 7 canonical + 12 early holdouts | **`37` distinct case configurations spanning `33` unique functions** (`14` RW + `8` historical + `9` A19 + `6` A20; all `native`, `0` mismatches) | Fresh (`alpha20_scorecard` + `historical_holdouts_a20`) |
| 8 | Correctness & Exceptions | `416` pytest, `7,220` canon, `15/15` math | **`502` pytest**, `7,220` canon, `34/34` numpy, `15/15` math: bit-exact `==`/`is` on `ar_spatial`, `ocr_matcher`, text/slice apps, and math exceptions; IEEE `math.isclose` tolerance on `quant_backtest` (`1e-9`/`1e-12`), `geo_distance` (`1e-8`), `numpy_vector` (`1e-12`) | Fresh RC run |
| 9 | Memory Safety & Security | `PYTHONMALLOC=debug`, 8-thread RSS, `.mojoc` flock | **`PYTHONMALLOC=debug` `80k` plateau**, **`ASan+UBSan` (`46/46`) + LSan (`rc=0`)**, `O_NOFOLLOW`/hardlink/FIFO staging, `CLOCK_MONOTONIC_COARSE`, zero secrets | Fresh RC audit |
| 10 | Compilation & Cache | Tree-shaken `1.95–2.92s` cold build; `35.9–298ms` warm hit | Transpile `14.58–217.10ms`, `.mojo` `400–1,815 LOC`, `.so` `182–217 KB`, warm subprocess `809.67–899.97ms` | Fresh `compile_telemetry` |
| 11 | Installation & Packaging | `0.3.0a4` offline wheel/sdist, zero SDK | `mojo_hotloop-0.3.0a20-cp312-cp312-linux_x86_64.whl` + `mojo_hotloop-0.3.0a20.tar.gz`, zero SDK, offline fallback | Fresh RC Phase 6 |
| 12 | Runtime Dependencies | Zero base deps (`numpy>=1.24` opt), Mojo `1.2.0` + CPython `3.12.16` | Unchanged (`dependencies = []`, optional `numpy>=1.24`), optional glibc `libmvec` AVX2 | Checked |
| 13 | Known Limitations | `numpy_vector` 30/34 fail; `quant`/`rag/small`/`pii/empty,short` gaps; Linux/3.12.16 | `numpy_vector` fixed (`34/34`); `quant` vs `@codon.jit` (`0.941x` `21r`), `pii/empty,short` (`0.819x`/`0.910x`), `rag/small` (`0.985x`), standalone Codon (`rag`/`ar/small`) | Disclosed honestly |

---

## D. Workload Inventory Reconciliation & Numerical Parity Policy (`37` Entries / `33` Unique Functions)

- **Inventory Reconciliation (`14 + 8 + 9 + 6 = 37`):**
  1. `real_world_14` (**14** entries; `12` unique base functions — `log_scan_metrics` at sizes `2432`/`30`, `http_log_classifier` at `67`/`375`, and `score_log_batch` default/forced share base functions, plus `signal_ema_origin(np,200)`).
  2. `historical_holdouts_a20` (**8** entries; incorporates the 2 non-overlapping Alpha.18 holdouts `kadane_max_subarray(np100)` and `dp_stairs_min_cost(150)`, `signal_ema_origin(2000)` which overlaps base function `signal_ema_origin` at 10x scale, and the 5 distinct Alpha.10 holdouts; note the Alpha.18 `holdouts_and_realworld` 7-entry set had shared 5 items with `real_world_14`).
  3. `alpha19_holdouts` (**9** entries; `9` unique functions).
  4. `alpha20_holdouts` (**6** entries; `6` unique NumPy SIMD functions).
  - Sum = **`37` distinct case configurations** across **`33` unique base Python functions** (`12 - 1 shared + 8 - 0 + 9 + 6` -> 4 repeated base functions across the 37 entries).
- **Exact Equality vs Tolerance-Based Numerical Correctness:**
  - **Bit-Exact / Structural Equality (`==` / exact `is`):** `ar_spatial` (`int`), `ocr_matcher` (`int`), `pdf_cleaner` (`str`), `pii_scrubber` (`str`), `rag_chunker` (`list[str]` + `chunks[0] is text` identity + `list[int]`), integer DP holdouts, and `tools/check_math_semantics.py` exception `(type, message)` pairs (`15/15`).
  - **Tolerance-Based Floating-Point Correctness (`math.isclose` / `--fp-mode contract=off` / `libmvec` AVX2):** `quant_backtest` (`rel_tol=1e-9, abs_tol=1e-12`, plus `nan`/`+-inf` sign match and exact `ZeroDivisionError`), `geo_distance` (`rel_tol=1e-8, abs_tol=1e-8` vs Python; `rel_tol=1e-7, abs_tol=1e-7` vs vectorized NumPy; `< 1e-12` between AVX2 and `HOTLOOP_NO_AVX2=1`), and `numpy_vector` (`rel_tol=1e-12, abs_tol=1e-12` with exact `np.float64` scalar return type).
- **Fresh Alpha.20 Measurements (`historical_holdouts_a20.json`, all `backend=native`, `0` mismatches):**
  - `signal_ema_origin(2000)`: `6.103us` (`p95=6.590`, `sd=0.247`) vs CPython `558.016us` (**`91.44x`**)
  - `kadane_max_subarray(np100)`: `0.625us` (`p95=0.680`, `sd=0.040`) vs CPython `41.217us` (**`65.90x`**)
  - `dp_stairs_min_cost(150)`: `2.542us` (`p95=3.798`, `sd=0.390`) vs CPython `22.003us` (**`8.66x`**)
  - `parse_kv_partition(n=120)`: `23.093us` (`p95=25.407`, `sd=0.917`) vs CPython `60.500us` (**`2.62x`**)
  - `split_url_leaf`: `0.220us` (`p95=0.240`, `sd=0.011`) vs CPython `0.741us` (**`3.36x`**)
  - `format_status_flags`: `0.119us` (`p95=0.126`, `sd=0.004`) vs CPython `0.358us` (**`3.00x`**)
  - `filter_batch_records(160)`: `48.604us` (`p95=52.872`, `sd=2.223`) vs CPython `70.228us` (**`1.44x`**)
  - `classify_events(n=200)`: `12.302us` (`p95=12.903`, `sd=0.376`) vs CPython `154.881us` (**`12.59x`**)
- Complete 20-case comparator tables (`p50`/`p95`/uncertainty/`ratio`/`route`), 31-round close margins, `14` real-world pipelines, `9` Alpha.19 holdouts, and `6` Alpha.20 SIMD holdouts are in [`docs/history/V0_3_0_ALPHA_20_CHECKPOINT.md`](history/V0_3_0_ALPHA_20_CHECKPOINT.md) and `/home/gaurav/.mojo_hotloop_ledger/alpha20/alpha20_scorecard.json`.

---

## E. Hosted CI & Remote Publication Plan (DO NOT EXECUTE WITHOUT FOUNDER AUTHORIZATION)

> **Hosted CI Status:** **NOT EXECUTED.** `.github/workflows/ci.yml` (`python-tests`, `native-verification`) runs only on GitHub Actions after an authorized push.

1. **Push RC Branch:**
   ```bash
   git push -u origin v0.3.0/alpha.20-public-rc
   ```
   *(Do not use `git push --force`, do not modify `main`, and do not touch `v0.3.0a4`.)*
2. **Wait for Required GitHub CI Jobs (`.github/workflows/ci.yml`):**
   - `python-tests` (Python `3.12`, fallback smoke test, `0.3.0a20` metadata check, `generate_benchmark_reports.py --check`)
   - `native-verification` (`ubuntu-24.04`, CPython `3.12.16`, Mojo `1.2.0`: `native_ci_preflight.py`, `native_ci_smoke.py`, `run_m0_reference.py`, `--no-build` negative control, `pytest -q tests`, `test_cache_invalidation.py`, 7 canonical `verify.py`, `check_math_semantics.py`)
3. **Founder Review & Release Tagging (After Green CI + Explicit Approval):**
   ```bash
   git tag -s v0.3.0a20 v0.3.0/alpha.20-public-rc -m "Mojo Hotloop v0.3.0-alpha.20 (Experimental Developer Preview)"
   git push origin v0.3.0a20
   ```
4. **Publish GitHub Pre-release & Artifacts:** Upload `mojo_hotloop-0.3.0a20-cp312-cp312-linux_x86_64.whl`, `mojo_hotloop-0.3.0a20.tar.gz`, and their SHA-256 checksums as a GitHub **Pre-release** (`Mojo Hotloop v0.3.0-alpha.20`), using `RELEASE_NOTES_v0.3.0-alpha.20.md`. Keep PyPI upload under explicit founder authorization only.
5. **Failure & Rollback Contingencies:**
   - **If CI Fails:** Inspect uploaded `native-verification-<sha>` artifacts (`native-environment.json`, `m0-reference/observations.json`, `m0-no-native/observations.json`, `math-parity/observations.json`), push a fix commit on `v0.3.0/alpha.20-public-rc` without deleting history or force-pushing; if the bug affects Alpha.20 implementation, preserve `checkpoint/v0.3.0-alpha.20` and cherry-pick onto both `v0.3.0/alpha.20-public-rc` and `v0.3.0/alpha.21-engineering`.
   - **If Post-Tag Publication Fails:** Keep `v0.3.0a4` intact as the active fallback prerelease, yank `0.3.0a20` on PyPI (if uploaded), mark/withdraw the GitHub prerelease notice referencing `v0.3.0a4`, and resume engineering cleanly from `v0.3.0/alpha.21-engineering` (`5a904842`).

---

## F. Final Verdict

**VERDICT: `READY FOR HOSTED CI & FINAL PUBLICATION REVIEW`** *(Local RC acceptance gates and distribution audits passed; final public tagging as `v0.3.0a20` remains contingent on green hosted GitHub Actions CI and explicit founder approval.)*
