# Mojo Hotloop v0.3.0-alpha.16 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.16-engineering` (`0.3.0a16.dev0`, implementation/test/artifact commit `cfcd5e1`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.15` (annotated tag `a265ab229f429faff0199410c35ab1794a79a160` -> commit `8b42aa99c485e3be7f2598b02bbb6077b562c91a`, untouched) & local backup `backup/v0.3.0-alpha.15-validated` (`8b42aa99c485e3be7f2598b02bbb6077b562c91a`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (`18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/alpha16/` (alongside preserved `alpha10`..`alpha15` ledgers)
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, **Audited Exaloop Codon `0.20.8`** (`/home/gaurav/.codon_iso`, `codon-jit 0.5.8`, outside repo)

---

## Report A — Historical Preservation Audit & Alpha.15 Ref Correction Analysis

| Ref | Git Object Type | Ref / Tag Object SHA | Peeled Target Commit SHA | Status |
|-----|-----------------|----------------------|--------------------------|--------|
| `main` | `commit` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.2.1` | `tag` | `18ad0b6f5288a539953ad49f6dd4b49098e743c5` | `db2afe1d0bd0da56f5bc9e324cd128f0624571d3` | Preserved untouched |
| `v0.3.0a4` | `tag` | `53736910e23c215195cec3c45370a1d417f132c8` | `e5e213193e356ad39c6f56e21661f9067fb4ae49` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.1` | `tag` | `46a78df32a3e32085c372739743f24a4eae7294a` | `e1c24237ea25ae30b1d3cc33528ac4639ed64aa8` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.2` | `tag` | `d8d12e281e5972be862cf8963b88ee23b50a3011` | `eeb54cb244810fb1667192d420ce36842c7b04e6` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.3` | `tag` | `79545d395de59152acb409a013481945b68dd8fd` | `c68dde7fdd639e3e3c66ff3fc8bb11efbf28b3b5` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.4` | `tag` | `41aa86be0f73124e0f3bd429d412bd12abab463c` | `b0bd0c8a8a5dc44fe73855f2eb4e58b169000659` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.5` | `tag` | `f20c65955c184cdd9fe5eaab30ea8ce4b4c70d5a` | `214033de9e05ab3a63e1a0771e3b1b2c80245447` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.6` | `tag` | `de4783f6c20881b07f6078b20a285faa144aff63` | `06fca101bc624fdff53b426b06b044e876947a00` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.7` | `tag` | `622d9ea3186458af357477bf3143d31b1700f9c9` | `8c160e56e6189cbd5725573a4f9a06fc92bb8706` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.8` | `tag` | `7cf0cbf27f13289a2cb3ba8f71eee93a5cdb663d` | `20792811ba772d99a5d48223abe5fd8aff0c8798` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.9` | `tag` | `205dc82e33b23ef609fcfd575cace53e9f4a0121` | `aab52ced4355e05f8467faf777ee89ac5ffa4132` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.10` | `tag` | `819e6dccccf51ff6061c7c5908fa032d6a53feb2` | `886485e9083f0fa87e919b0214a409faa1963a57` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.11` | `tag` | `3d779b07f29f044adacf6abdb736ee69dce80082` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.12` | `commit` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.13` | `tag` | `0538d35b2e93fd4e0d889b8f7bae72788ebc87ae` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.14` | `tag` | `68aff38a759194449fd2422e4adf5da214042522` | `780a402f4ac7ea510be3383159af11e1a86dad97` | Preserved untouched |
| `checkpoint/v0.3.0-alpha.15` | `tag` | `a265ab229f429faff0199410c35ab1794a79a160` | `8b42aa99c485e3be7f2598b02bbb6077b562c91a` | Preserved untouched |
| `backup/v0.3.0-alpha.10-validated` | `commit` | `886485e9083f0fa87e919b0214a409faa1963a57` | `886485e9083f0fa87e919b0214a409faa1963a57` | Preserved untouched |
| `backup/v0.3.0-alpha.11-validated` | `commit` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | Preserved untouched |
| `backup/v0.3.0-alpha.12-validated` | `commit` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | Preserved untouched |
| `backup/v0.3.0-alpha.13-validated` | `commit` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | Preserved untouched |
| `backup/v0.3.0-alpha.14-validated` | `commit` | `780a402f4ac7ea510be3383159af11e1a86dad97` | `780a402f4ac7ea510be3383159af11e1a86dad97` | Preserved untouched |
| `backup/v0.3.0-alpha.15-validated` | `commit` | `8b42aa99c485e3be7f2598b02bbb6077b562c91a` | `8b42aa99c485e3be7f2598b02bbb6077b562c91a` | Preserved untouched |

- **Alpha.15 `35f070d` vs `8b42aa9` Audit**: Initial Alpha.15 documentation commit `35f070df66bc05d9419aaa3fb728ff0ca6d4d85c` (prior tag object `420e659ac884d77da094fb9ea6b18ca97c1a1f89`) was amended once prior to closing Alpha.15 to correct a `@codon.jit` summary line in [V0_3_0_ALPHA_15_CHECKPOINT.md](V0_3_0_ALPHA_15_CHECKPOINT.md), yielding final commit `8b42aa99c485e3be7f2598b02bbb6077b562c91a` and final tag `a265ab229f429faff0199410c35ab1794a79a160`. Object `35f070d` remains in the local ODB and `checkpoint/v0.3.0-alpha.15` has not been touched since Alpha.15 completion.
- Verified `checkpoint/v0.3.0-alpha.1`..`alpha.15`, `main`, `v0.2.1`, `v0.3.0a4`, and `backup/v0.3.0-alpha.10`..`alpha.15-validated` untouched, with `51` DCO-signed commits verified on `v0.3.0a4..alpha.15` prior to starting Alpha.16 (`57` cumulative DCO commits through `cfcd5e1`), and detached-worktree restoration verified at Alpha.15 and Alpha.16.

---

## Report B — Alpha.16 Compiler Optimizations & Generalizations

1. **Direct Single-Allocation `_py_list_repeat` & Fixed-Length Local List Bounds Elision** ([`_opt_analysis.py`](../../hotloop/_opt_analysis.py), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Replaced `_py_list_repeat` element-append loop with direct `List` fill (`length=count, fill=val`).
   - Extended `prove_bounded_int_ops` (`ast.For`) to audit `range(...)` bound expressions and record `fixed_seq_lens` + `local_plus_seqs` (`lv = [v] * cnt`, `cnt * [v]`, literal lists without size mutation) in `analyze_bounds_context`, safely eliminating per-iteration bounds checks on `for i in range(start, n + c)` DP recurrences while preserving `IndexError` on negative lengths/out-of-range lookups.
2. **Zero-Alloc `_StrView` Split Lists, `float(_StrView)`, and ASCII Case-Fold Equality** ([`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Added `_collect_safe_local_strviews` detection for read-only single-definition `List[_StrView]` split lists (top-level inline and loop-hoisted reusable `List[_StrView]` buffers, including fused `.replace(c1, c2).split(c2)` and predecessor normalization `norm = ...replace(c1, c2)`).
   - Lowered `float(_StrView)` directly via `.as_slice()`, `_StrView == str_lit` / `_StrView == str`, `_len(List[_StrView])`, `_py_bool(List[_StrView])`, and single-def `.upper()`/`.lower()` case-fold equality via `_utf8_ascii_case_eq_lit` with safe non-ASCII CPython fallback (`"ß"` verified).
3. **Loop-Guarded Scalar-Origin Zero-Copy `_ptr_` Buffer Kernels** ([`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Allowed `can_use_ptr` for scalar-origin (`plan.scalar`) functions that contain a loop (`ast.For` or `ast.While`), unlocking native zero-copy `ndarray`/`array.array`/`memoryview` pointer kernels for stateful loops like `exponential_decay_filter` and `signal_ema_origin`, while preserving CPython fallback semantics for bare non-loop direct element accessors (`first(xs) -> xs[0]`).

---

## Report C — Canonical 20-Case & Specialist Competitive Benchmark (`21r` Primary + `31r` Close-Margin + Standalone)

### C.1 Primary 21-Round Interleaved (`20/20` Canonical Cases vs Codon `0.20.8`, Specialist Libraries, CPython)

| Case | Route | Alpha.16 p50 (p95) | Codon `0.20.8` `--pyext` p50 | `@codon.jit` `0.20.8` p50 | Specialist / Alt p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|-------|--------------------|------------------------------|---------------------------|---------------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `native` | **`363.510us`** (`378.800`) | `391.630us` | `435.190us` | `360.760us` (numba) | `22836.199us` | **`1.08x`** | **`1.20x`** | `0.99x` | `62.82x` |
| `ar_spatial/small` | `native` | **`0.516us`** (`0.743`) | `5.061us` | `62.721us` | `0.869us` (numba); numpy `33.888us` (`65.64x`) | `22.792us` | **`9.80x`** | **`121.49x`** | `1.68x` | `44.15x` |
| `ar_spatial/medium` | `native` | **`1.560us`** (`2.032`) | `42.205us` | `67.287us` | `4.622us` (numba); numpy `93.907us` (`60.20x`) | `250.410us` | **`27.05x`** | **`43.13x`** | `2.96x` | `160.52x` |
| `ar_spatial/large` | `native` | **`12.380us`** (`17.635`) | `404.250us` | `147.760us` | `42.100us` (numba); numpy `702.700us` (`56.76x`) | `2701.100us` | **`32.65x`** | **`11.94x`** | `3.40x` | `218.18x` |
| `geo_distance/short` | `native` | **`4.464us`** (`5.428`) | `9.592us` | `43.338us` | `5.808us` (numba); numpy `29.722us` (`6.66x`) | `52.424us` | **`2.15x`** | **`9.71x`** | `1.30x` | `11.74x` |
| `geo_distance/medium` | `native` | **`41.776us`** (`44.638`) | `93.177us` | `119.953us` | `55.897us` (numba); numpy `84.558us` (`2.02x`) | `564.310us` | **`2.23x`** | **`2.87x`** | `1.34x` | `13.51x` |
| `geo_distance/large` | `native` | **`482.095us`** (`497.380`) | `1090.200us` | `866.120us` | `649.050us` (numba); numpy `637.660us` (`1.32x`) | `6684.300us` | **`2.26x`** | **`1.80x`** | `1.35x` | `13.87x` |
| `pdf_cleaner/small` | `native` | **`4.151us`** (`4.819`) | `76.410us` | `97.228us` | `6.343us` (cpp_O3); regex `165.554us` (`39.89x`) | `236.877us` | **`18.41x`** | **`23.42x`** | `1.53x` | `57.07x` |
| `pdf_cleaner/medium` | `native` | **`46.006us`** (`53.446`) | `629.077us` | `636.295us` | `77.838us` (cpp_O3); regex `1600.570us` (`34.79x`) | `2318.200us` | **`13.67x`** | **`13.83x`** | `1.69x` | `50.39x` |
| `pdf_cleaner/large` | `native` | **`466.275us`** (`664.835`) | `6693.750us` | `5731.150us` | `724.220us` (cpp_O3); regex `15654.540us` (`33.57x`) | `22431.400us` | **`14.36x`** | **`12.29x`** | `1.55x` | `48.11x` |
| `pii_scrubber/empty` | `native` | **`0.077us`** (`0.104`) | `0.104us` | `21.005us` | `0.059us` (cpp_O3); regex `0.193us` (`2.52x`) | `0.118us` | **`1.36x`** | **`273.67x`** | `0.77x` | `1.54x` |
| `pii_scrubber/short` | `native` | **`0.369us`** (`0.541`) | `6.731us` | `31.233us` | `0.361us` (cpp_O3); regex `7.614us` (`20.61x`) | `28.930us` | **`18.22x`** | **`84.55x`** | `0.98x` | `78.32x` |
| `pii_scrubber/medium` | `native` | **`30.259us`** (`34.315`) | `1399.680us` | `1400.575us` | `50.349us` (cpp_O3); regex `1080.136us` (`35.70x`) | `5001.610us` | **`46.26x`** | **`46.29x`** | `1.66x` | `165.30x` |
| `pii_scrubber/large` | `native` | **`370.575us`** (`454.700`) | `16873.800us` | `14425.202us` | `623.935us` (cpp_O3); regex `13435.620us` (`36.26x`) | `60022.299us` | **`45.53x`** | **`38.93x`** | `1.68x` | `161.97x` |
| `ocr_matcher/small` | `native` | **`2.957us`** (`4.313`) | `26.034us` | `54.608us` | `9.392us` (rapidfuzz) | `163.105us` | **`8.80x`** | **`18.47x`** | `3.18x` | `55.16x` |
| `ocr_matcher/medium` | `native` | **`24.363us`** (`208.602`) | `231.440us` | `219.983us` | `101.070us` (rapidfuzz) | `1766.100us` | **`9.50x`** | **`9.03x`** | `4.15x` | `72.49x` |
| `ocr_matcher/large` | `native` | **`86.287us`** (`137.637`) | `461.550us` | `429.050us` | `767.475us` (rapidfuzz) | `3596.300us` | **`5.35x`** | **`4.97x`** | `8.89x` | `41.68x` |
| `rag_chunker/small` | `native` | **`1.796us`** (`2.161`) | `8.539us` | `43.851us` | `1.636us` (c_ext) | `8.230us` | **`4.75x`** | **`24.41x`** | `0.91x` | `4.58x` |
| `rag_chunker/medium` | `native` | **`10.969us`** (`16.105`) | `65.600us` | `166.261us` | `10.539us` (c_ext) | `54.543us` | **`5.98x`** | **`15.16x`** | `0.96x` | `4.97x` |
| `rag_chunker/large` | `native` | **`102.605us`** (`143.120`) | `695.200us` | `1061.395us` | `89.640us` (c_ext) | `415.900us` | **`6.78x`** | **`10.34x`** | `0.87x` | `4.05x` |

- **Alpha.16 wins `20/20` canonical cases vs Codon `0.20.8` `--pyext`** (`1.08x`–`46.26x`), **`20/20` vs `@codon.jit` `0.20.8`** (`1.20x`–`273.67x`), and **`20/20` vs CPython** (`1.54x`–`218.18x`). Primary 21r runner peak RSS: `211,884 KB`; `@codon.jit` compile warmup sum: `41.50s` (runner RSS `1,211,332 KB`).

### C.2 Linear-Time Codon `0.20.8` Comparator (`pdf_cleaner`)

| `pdf_cleaner` Tier | Alpha.16 p50 | Codon `0.20.8` Quadratic `--pyext` | Codon `0.20.8` Linear `--pyext` (`parts.append` + `join`) | Alpha.16 vs Linear Codon |
|--------------------|--------------|------------------------------------|-----------------------------------------------------------|--------------------------|
| `pdf_cleaner/small` | **`4.151us`** | `76.410us` | `75.655us` | **`18.23x`** |
| `pdf_cleaner/medium` | **`46.006us`** | `629.077us` | `755.747us` | **`16.43x`** |
| `pdf_cleaner/large` | **`466.275us`** | `6693.750us` | `7326.740us` | **`15.71x`** |

### C.3 31-Round Close-Margin Reruns

| Case | Alpha.16 p50 (p95) | Codon `0.20.8` `--pyext` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs Specialist | vs CPython |
|------|--------------------|------------------------------|----------------|-------------|--------------------|---------------|------------|
| `quant_backtest/ticks_100k` | **`439.200us`** (`647.030`) | `492.925us` | `434.470us` (numba) | `29231.750us` | **`1.12x`** | `0.99x` | `66.56x` |
| `ar_spatial/medium` | **`2.010us`** (`3.590`) | `51.267us` | `5.853us` (numba) | `312.600us` | **`25.51x`** | `2.91x` | `155.52x` |
| `geo_distance/medium` | **`70.471us`** (`97.348`) | `150.439us` | `90.280us` (numba) | `913.410us` | **`2.13x`** | `1.28x` | `12.96x` |
| `pdf_cleaner/medium` | **`46.167us`** (`96.185`) | `653.863us` | `82.275us` (cpp_O3) | `2424.971us` | **`14.16x`** | `1.78x` | `52.53x` |
| `pii_scrubber/empty` | **`0.064us`** (`0.083`) | `0.084us` | `0.049us` (cpp_O3) | `0.098us` | **`1.31x`** | `0.76x` | `1.53x` |
| `pii_scrubber/short` | **`0.311us`** (`0.336`) | `5.628us` | `0.305us` (cpp_O3) | `23.951us` | **`18.12x`** | `0.98x` | `77.11x` |
| `rag_chunker/small` | **`0.688us`** (`0.758`) | `2.886us` | `0.656us` (c_ext) | `3.942us` | **`4.20x`** | `0.95x` | `5.73x` |
| `rag_chunker/medium` | **`4.913us`** (`5.576`) | `27.120us` | `4.917us` (c_ext) | `24.329us` | **`5.52x`** | `1.00x` | `4.95x` |
| `rag_chunker/large` | **`42.350us`** (`50.375`) | `237.575us` | `42.850us` (c_ext) | `159.400us` | **`5.61x`** | `1.01x` | `3.76x` |

- `quant_backtest/ticks_100k` ties Numba within noise (`439.200us` vs `434.470us` = `0.99x` 31r, `363.510us` vs `360.760us` = `0.99x` 21r) while beating Codon `0.20.8 --pyext` (`1.12x` 31r / `1.08x` 21r). `rag_chunker/medium` (`1.00x`) and `rag_chunker/large` (`1.01x`) achieve 31r parity with the custom C extension.

### C.4 Codon `0.20.8` Standalone Binary Reference (Internal Loop Timing — Process Spawn Excluded)

- Standalone `bench_native` (`322,656 B`, `noop` spawn overhead `0.931ms`, total wall `2.83s`):

| App / Tier | Variant | Codon Standalone Internal p50 | Codon Standalone Internal p95 |
|------------|---------|-------------------------------|-------------------------------|
| `quant_backtest/ticks_100k` | `codon_native` | `559.500us` | `859.393us` |
| `ar_spatial/small` | `codon_native_list` | `0.494us` | `0.513us` |
| `ar_spatial/small` | `codon_native_numpy` | `0.509us` | `0.527us` |
| `ar_spatial/medium` | `codon_native_list` | `4.989us` | `5.930us` |
| `ar_spatial/medium` | `codon_native_numpy` | `5.045us` | `5.259us` |
| `ar_spatial/large` | `codon_native_list` | `51.700us` | `52.050us` |
| `ar_spatial/large` | `codon_native_numpy` | `51.515us` | `57.370us` |
| `geo_distance/short` | `codon_native_list` | `8.639us` | `9.028us` |
| `geo_distance/short` | `codon_native_numpy` | `9.237us` | `9.434us` |
| `geo_distance/medium` | `codon_native_list` | `84.882us` | `96.477us` |
| `geo_distance/medium` | `codon_native_numpy` | `89.486us` | `91.361us` |
| `geo_distance/large` | `codon_native_list` | `820.410us` | `883.235us` |
| `geo_distance/large` | `codon_native_numpy` | `869.705us` | `880.685us` |
| `pdf_cleaner/small` | `codon_native` | `48.488us` | `51.864us` |
| `pdf_cleaner/medium` | `codon_native` | `461.555us` | `473.653us` |
| `pdf_cleaner/large` | `codon_native` | `4174.367us` | `4327.600us` |
| `pii_scrubber/short` | `codon_native` | `5.701us` | `5.833us` |
| `pii_scrubber/medium` | `codon_native` | `1010.075us` | `1109.447us` |
| `pii_scrubber/large` | `codon_native` | `13909.867us` | `14553.400us` |
| `ocr_matcher/small` | `codon_native` | `15.354us` | `17.683us` |
| `ocr_matcher/medium` | `codon_native` | `190.818us` | `817.998us` |
| `ocr_matcher/large` | `codon_native` | `470.988us` | `956.638us` |
| `rag_chunker/small` | `codon_native` | `1.290us` | `1.839us` |
| `rag_chunker/medium` | `codon_native` | `6.295us` | `12.600us` |
| `rag_chunker/large` | `codon_native` | `35.730us` | `39.120us` |

---

## Report D — Real-World 11 + Alpha.16 Holdouts & Paired Alpha.15 -> Alpha.16 Gains

### D.1 End-to-End Real-World Pipelines (`14` Total: `11` Existing + `3` Alpha.16 Holdouts)

| Workload | Cohort | Route | Alpha.16 p50 | Codon `0.20.8` `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|--------|-------|--------------|------------------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `existing` | `native` | **`2.716us`** | `2.784us` | `39.327us` | `5.368us` | **`1.98x`** | `1.02x` | `14.48x` |
| `log_scan_metrics(30)` | `existing` | `native` | **`0.380us`** | `0.441us` | `26.401us` | `1.044us` | **`2.75x`** | `1.16x` | `69.57x` |
| `http_log_classifier(67)` | `existing` | `native` | **`0.220us`** | `0.253us` | `20.988us` | `0.874us` | **`3.97x`** | `1.15x` | `95.24x` |
| `http_log_classifier(375)` | `existing` | `native` | **`0.324us`** | `0.609us` | `21.508us` | `2.282us` | **`7.04x`** | `1.88x` | `66.38x` |
| `unicode_doc_probe(1940cp)` | `existing` | `native` | **`1.760us`** | `12.521us` | `48.090us` | `3.472us` | **`1.97x`** | `7.12x` | `27.33x` |
| `score_log_batch(def,n=280)` | `existing` | `native` | **`56.964us`** | `183.604us` | `118.183us` | `247.850us` | **`4.35x`** | `3.22x` | `2.07x` |
| `score_log_batch(frc,n=280)` | `existing` | `native` | **`55.564us`** | `217.208us` | `118.183us` | `248.130us` | **`4.47x`** | `3.91x` | `2.13x` |
| `csv_clean_sum(rows=300)` | `existing` | `native` | **`53.236us`** | `174.386us` | `157.927us` | `202.520us` | **`3.80x`** | `3.28x` | `2.97x` |
| `parse_audit_blob(def,n=240)` | `existing` | `native` | **`60.300us`** | `186.840us` | `128.393us` | `271.460us` | **`4.50x`** | `3.10x` | `2.13x` |
| `hex_telemetry_table(150)` | `a15_rw` | `native` | **`125.508us`** | `1385.846us` | `1033.130us` | `454.760us` | **`3.62x`** | `11.04x` | `8.23x` |
| `dp_knapsack_repeat(n=1000)` | `a15_rw` | `native` | **`9.619us`** | `27.797us` | `42.464us` | `264.870us` | **`27.54x`** | `2.89x` | `4.41x` |
| `telemetry_window_summary(200)` | `a16_ho` | `native` | **`69.432us`** | `162.166us` | `133.790us` | `345.970us` | **`4.98x`** | `2.34x` | `1.93x` |
| `tridiagonal_dp_recurrence(80)` | `a16_ho` | `native` | **`1.146us`** | `1.011us` | `28.142us` | `20.660us` | **`18.02x`** | `0.88x` | `24.55x` |
| `signal_ema_origin(np,200)` | `a16_ho` | `native` | **`2.727us`** | `5.312us` | `32.690us` | `12.742us` | **`4.67x`** | `1.95x` | `11.99x` |

### D.2 Independent Holdouts Batch & Safety Comparison vs Codon `0.20.8`

| Holdout | Route | Alpha.16 p50 | Codon `0.20.8` `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-------|--------------|------------------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `native` | **`22.984us`** | `30.108us` | `59.120us` | **`2.57x`** | **`1.31x`** |
| `split_url_leaf` | `native` | **`0.220us`** | `0.534us` | `0.660us` | **`3.00x`** | **`2.43x`** |
| `format_status_flags` | `native` | **`0.119us`** | `0.418us` | `0.290us` | **`2.43x`** | **`3.50x`** |
| `filter_batch_records(160)` | `native` | **`4.207us`** | `11.855us` | `52.625us` | **`12.51x`** | **`2.82x`** |
| `classify_events(n=200)` | `native` | **`10.299us`** | `70.124us` | `143.955us` | **`13.98x`** | **`6.81x`** |
| `parse_audit_blob_default(240)` | `native` | **`60.348us`** | `179.412us` | `236.390us` | **`3.92x`** | **`2.97x`** |
| `score_log_batch(280)` | `native` | **`41.344us`** | `150.088us` | `194.090us` | **`4.69x`** | **`3.63x`** |
| `hex_telemetry_table(150)` | `native` | **`108.816us`** | `949.852us` | `351.460us` | **`3.23x`** | **`8.73x`** |
| `dp_knapsack_repeat(1000)` | `native` | **`7.486us`** | `6.135us` | `188.680us` | **`25.21x`** | **`0.82x`** |
| `telemetry_window_summary(200)` | `native` | **`48.772us`** | `58.346us` | `217.190us` | **`4.45x`** | **`1.20x`** |
| `tridiagonal_dp_recurrence(80)` | `native` | **`0.811us`** | `0.817us` | `16.110us` | **`19.87x`** | **`1.01x`** |
| `signal_ema_origin(np,200)` | `native` | **`1.870us`** | `3.688us` | `8.614us` | **`4.61x`** | **`1.97x`** |

- **Integer Overflow Parity (`tridiagonal_dp_recurrence(500, 0.5)`)**: `dp[500]` exceeds signed 64-bit integer range. Mojo Hotloop detects overflow at runtime and safely falls back to arbitrary-precision Python (`mojo_exact=True`, `backend=python_fallback_overflow`), whereas Codon `0.20.8 --pyext` silently wraps 64-bit arithmetic and returns an incorrect integer (`codon_exact=False`).

### D.3 Paired Isolated-Worktree Alpha.15 -> Alpha.16 Comparison (`5` Alternating Subprocess Pairs × `21r`)

| Case | Route (A15/A16) | Alpha.15 p50 | Alpha.16 p50 | Speedup (A15/A16) |
|------|-----------------|--------------|--------------|-------------------|
| `quant_backtest/ticks_100k` | `native` / `native` | `405.040us` | **`405.200us`** | **`1.00x`** |
| `ar_spatial/large` | `native` / `native` | `13.211us` | **`13.761us`** | **`0.96x`** |
| `geo_distance/large` | `native` / `native` | `470.320us` | **`453.840us`** | **`1.04x`** |
| `pdf_cleaner/large` | `native` / `native` | `429.800us` | **`418.260us`** | **`1.03x`** |
| `pii_scrubber/large` | `native` / `native` | `508.620us` | **`517.800us`** | **`0.98x`** |
| `ocr_matcher/large(frc)` | `native` / `native` | `46.163us` | **`45.093us`** | **`1.02x`** |
| `rag_chunker/large` | `native` / `native` | `34.905us` | **`35.455us`** | **`0.98x`** |
| `dp_knapsack_repeat(1000)` | `native` / `native` | `12.298us` | **`6.903us`** | **`1.78x`** |
| `parse_audit_blob_default(240)` | `native` / `native` | `116.242us` | **`55.040us`** | **`2.11x`** |
| `score_log_batch(frc,280)` | `native` / `native` | `80.302us` | **`39.672us`** | **`2.02x`** |
| `csv_clean_sum(300)` | `native` / `native` | `102.390us` | **`40.286us`** | **`2.54x`** |
| `telemetry_window_summary(200)` | `native` / `native` | `96.670us` | **`50.576us`** | **`1.91x`** |
| `exponential_decay_filter(np,1000)` | `python_fallback_semantics` / `native` | `262.403us` | **`3.817us`** | **`68.75x`** |

---

## Report E — Legacy `examples/numpy_vector` Audit & Compile / Footprint Telemetry

### E.1 `examples/numpy_vector/verify.py` Root-Cause & Remediation

- **Before Alpha.16 fix**: `34` checks, `30` mismatches (stale cached artifact initially, and `30` mismatches even after rebuild: `12` small `python_fallback_slower` + `18` `python_fallback_semantics` because `can_use_ptr` blocked `returns_coll` when `state = signal[0]` gave `plan.scalar == True`).
- **After Alpha.16 fix (`examples/numpy_vector/verify.py` preserved unmodified)**:
  - **Default policy**: `12` mismatches out of `34` checks — **`0` numerical errors**, **`0` unsupported fallbacks**, `18/18` native on all `size >= 50` NumPy inputs (`[0, 1, 50, 200, 1000, 100000]` native), and `12` expected policy fallbacks on tiny arrays (`size in [5, 10] < HOTLOOP_MIN_BUF_LEN=20`).
  - **`HOTLOOP_FORCE_NATIVE=1`**: **`34 / 34` checks passed, `0` mismatches** (`rc=0`). Strided non-contiguous arrays continue to fall back safely to Python (`python_fallback_semantics`).

### E.2 Compile Latency, Peak RSS, and Artifact Footprint

| Target | Cold Compile | Cold RSS | Edit Rebuild | Edit RSS | Warm CLI | Import | `.mojo` LOC | `.so` Bytes |
|--------|--------------|----------|--------------|----------|----------|--------|-------------|-------------|
| `quant_backtest` | `2.753s` | `165,120 KB` | `2.716s` | `164,736 KB` | `0.833s` | `46.0ms` | `431` | `182,976 B` |
| `pii_scrubber` | `4.688s` | `170,424 KB` | `4.820s` | `169,728 KB` | `2.162s` | `121.1ms` | `1819` | `199,192 B` |
| `rag_chunker` | `11.619s` | `348,164 KB` | `4.112s` | `168,320 KB` | `1.224s` | `58.1ms` | `1264` | `217,024 B` |

- Context helpers: `find_mojo` `0.02ms`, `toolchain_fingerprint` `674.34ms`, `compilation_settings` `0.04ms`, `_version` `70.95ms`; `HOTLOOP_PRECOMPILE=1` cold `rt.mojoc`: `5.238s` (`433,884 B`).

---

## Report F — Post-Final-Edit Verification, ABI Safety & Offline Packaging Gates (`cfcd5e1`)

- **Protected Reference Directory (`git diff --exit-code reference/`)**: Clean (exit `0`).
- **Full `pytest` suite (`pytest -q --tb=short`)**: **`468 passed, 0 failed, 0 skipped`** (`82` expected warnings, `582.65s`), including `tests/test_alpha16_general.py` and `tests/test_alpha16_safety.py` (added alongside full M0-v3, security remediation, and generalization `52/52` parity).
- **7 Canonical Applications (`7,220` checks total)**: `ar_spatial` (`1,010`), `geo_distance` (`1,014`), `ocr_matcher` (`1,020`), `pdf_cleaner` (`1,020`), `pii_scrubber` (`1,019`), `quant_backtest` (`1,117`), `rag_chunker` (`1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: Positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: 0`); negative `--no-build` failed cleanly with `build_success: 0/25`.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15/15` passed, `failures: 0`, `release_blocked: False`); `audit/test_cache_invalidation.py` (`6/6` tests OK in `25.301s`).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan (`_fast_dispatch.c`)**:
  - `PYTHONMALLOC=debug -X dev` passed cleanly on `cfcd5e1` (`test_alpha16_safety.py` + `test_security_remediation.py`: `28 passed in 10.71s`) as well as all 7 canonical `verify.py` suites & `test_alpha15_safety.py`.
  - Isolated `-fsanitize=address,undefined` `_fast_dispatch.c` build passed **`14 passed, 2 warnings in 32.62s`** across `test_alpha16_safety.py`, `test_alpha15_safety.py`, `test_alpha14_safety.py`, `test_alpha13_safety.py`, and `test_dispatch_safety_audit.py`.
- **Offline Wheel & Sdist Verification**: Built `mojo_hotloop-0.3.0a16.dev0-cp312-cp312-linux_x86_64.whl` (`286,942 B`, `22` entries, clean of `__mojocache__`/`tests`/`audit`) and `mojo_hotloop-0.3.0a16.dev0.tar.gz` (`328,657 B`, `81` entries) offline; verified clean isolated venv wheel install (`tools/native_ci_smoke.py`: `PASS`), missing `_fast_dispatch*.so` graceful fallback (`MISSING_FD_PASS`), and offline sdist-to-wheel rebuild + isolated venv smoke test (`PASS`).

---

## Report G — Honest Competitive Limitations, Noise Ties & Recovery

- **Tight-Loop Checked Arithmetic (`dp_knapsack_repeat` / `tridiagonal_dp_recurrence`)**: Standalone `dp_knapsack_repeat(1000)` runs in `7.486us` vs Codon `0.20.8 --pyext` `6.135us` (`0.82x`, `25.21x` vs CPython) due to Mojo checked overflow arithmetic & float rounding (in the full RW batch, Mojo measured `9.619us` vs `27.797us` due to `str`/alloc wrapper differences). `tridiagonal_dp_recurrence(80)` ties Codon `--pyext` within `~1%` (`0.811us` vs `0.817us`), while `tridiagonal_dp_recurrence(500)` highlights Mojo's exact overflow fallback safety over Codon's silent int64 wraparound.
- **Close Ties & Wrapper Floor Losses**:
  - `quant_backtest/ticks_100k` ties Numba within measurement noise (`0.99x`).
  - `rag_chunker/small` (`1.796us` vs `1.636us` = `0.91x`), `medium` (`0.96x` 21r / `1.00x` 31r), and `large` (`0.87x` 21r / `1.01x` 31r) track the hand-written C extension closely.
  - `pii_scrubber/empty` (`0.077us` vs C++ `-O3` `0.059us` = `0.77x`) and `pii_scrubber/short` (`0.369us` vs C++ `-O3` `0.361us` = `0.98x`) reflect CPython C-extension wrapper call overhead rather than inner-loop execution.

**Checkpoint & Next Branch Recovery**:
- Alpha.16 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.16`
- Next engineering branch: `v0.3.0/alpha.17-engineering` (created at `checkpoint/v0.3.0-alpha.16`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.15`, `backup/v0.3.0-alpha.10`..`alpha.15-validated`

```bash
git worktree add --detach /tmp/wt_a16 checkpoint/v0.3.0-alpha.16
```
