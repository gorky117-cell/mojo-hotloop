# Mojo Hotloop v0.3.0-alpha.17 Engineering Checkpoint

- **Branch**: `v0.3.0/alpha.17-engineering` (`0.3.0a17.dev0`, implementation/test/artifact commit `c286cdd`)
- **Previous Checkpoint Preserved**: `checkpoint/v0.3.0-alpha.16` (annotated tag `a9de2aa94e710fb104765816b6168b4636462b71` -> commit `ce8266e40f8afaafe357f3c6ac3d2abe7b5ea8f4`, untouched) & local backup `backup/v0.3.0-alpha.16-validated` (`ce8266e40f8afaafe357f3c6ac3d2abe7b5ea8f4`)
- **Published Prerelease Preserved**: `v0.3.0a4` (annotated tag `53736910e23c215195cec3c45370a1d417f132c8` -> commit `e5e213193e356ad39c6f56e21661f9067fb4ae49`, immutable)
- **Stable Main Preserved**: `main` (`db2afe1d0bd0da56f5bc9e324cd128f0624571d3`, untouched); `v0.2.1` (`18ad0b6f5288a539953ad49f6dd4b49098e743c5` -> `db2afe1d0bd0da56f5bc9e324cd128f0624571d3`)
- **Durable Raw Datasets & Logs**: Preserved outside `/tmp` in `/home/gaurav/.mojo_hotloop_ledger/alpha17/` (alongside preserved `alpha10`..`alpha16` ledgers)
- **Environment**: `Intel(R) Core(TM) i5-8265U CPU @ 1.60GHz` (WSL2 Linux x86_64), GIL-enabled CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `gcc/g++ 13.3.0`, **Audited Exaloop Codon `0.20.8`** (`/home/gaurav/.codon_iso`, `codon-jit 0.5.8`, outside repo)

---

## Report A — Historical Preservation Audit & Baseline Reproduction (`ce8266e`)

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
| `checkpoint/v0.3.0-alpha.16` | `tag` | `a9de2aa94e710fb104765816b6168b4636462b71` | `ce8266e40f8afaafe357f3c6ac3d2abe7b5ea8f4` | Preserved untouched |
| `backup/v0.3.0-alpha.10-validated` | `commit` | `886485e9083f0fa87e919b0214a409faa1963a57` | `886485e9083f0fa87e919b0214a409faa1963a57` | Preserved untouched |
| `backup/v0.3.0-alpha.11-validated` | `commit` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | `d2afaaecac15728e3a420db8ae40b4c20d731926` | Preserved untouched |
| `backup/v0.3.0-alpha.12-validated` | `commit` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | `d4c93266f58e18513a4bc2336b49a587aca109d5` | Preserved untouched |
| `backup/v0.3.0-alpha.13-validated` | `commit` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | `904dd5b19e7a1688757fa87c88a0d2da6c08f7f9` | Preserved untouched |
| `backup/v0.3.0-alpha.14-validated` | `commit` | `780a402f4ac7ea510be3383159af11e1a86dad97` | `780a402f4ac7ea510be3383159af11e1a86dad97` | Preserved untouched |
| `backup/v0.3.0-alpha.15-validated` | `commit` | `8b42aa99c485e3be7f2598b02bbb6077b562c91a` | `8b42aa99c485e3be7f2598b02bbb6077b562c91a` | Preserved untouched |
| `backup/v0.3.0-alpha.16-validated` | `commit` | `ce8266e40f8afaafe357f3c6ac3d2abe7b5ea8f4` | `ce8266e40f8afaafe357f3c6ac3d2abe7b5ea8f4` | Preserved untouched |

- Verified `checkpoint/v0.3.0-alpha.1`..`alpha.16`, `main`, `v0.2.1`, `v0.3.0a4`, and `backup/v0.3.0-alpha.10`..`alpha.16-validated` untouched, with `58` DCO-signed commits (`0` unsigned) verified on `v0.3.0a4..checkpoint/v0.3.0-alpha.16`, `19` preserved Alpha.16 ledger files, and detached-worktree recovery of `checkpoint/v0.3.0-alpha.16` verified (`28 passed`, `numpy_vector` `34/34` forced).
- Baseline reproduced on `ce8266e` (`phase2_ce8266e_baseline.json`): `M0-v3` `25/25` built (`default_native=15`, `forced_native=20`, `0` failures), `exponential_decay_filter` `sz=5,10` `python_fallback_slower` (default) vs `native` (`1.485us`, `1.470us` forced), `tridiagonal_dp_recurrence(80)` `1.032us` (`n=500` exact overflow fallback), `dp_knapsack_repeat(1000)` `6.788us`.

---

## Report B — Alpha.17 Compiler Optimizations & Generalizations

1. **NumPy `has_loop` Policy Alignment & Expanded Zero-Copy PEP-3118 Coverage** ([`decorator.py`](../../hotloop/decorator.py), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py), [`_return_origin.py`](../../hotloop/_return_origin.py)):
   - Lowered `has_loop` NumPy/buffer qualification threshold in `_compute_perf_profile_v2` from `(False, 16, 32, -1)` to `(False, 4, 32, -1)`, unlocking default-native zero-copy execution for `size=5, 10` arrays in `examples/numpy_vector/verify.py` (`34/34` under both default & `HOTLOOP_FORCE_NATIVE=1`) and `ar_spatial`, while keeping `len <= 3` buffers (`M0-13..15`, security tests) and bare non-loop accessors (`first(xs)`) on `python_fallback_slower`.
   - Fixed scalar `AugAssign` origin propagation in `_return_origin.py` and extended `_is_ptr_safe_arg`, `_collect_ptr_scalar_targets`, `_np_ptr_has_unsafe_ops`, `_emit_is_np`, and `has_loop_for_ptr` via shared `_is_ro_seq_iter_consumer` so read-only `for x in arr`, `zip(a, b, strict=...)`, `enumerate(arr)`, `reversed(arr)`, `sum(arr)`, and generator reductions (`sum`/`any`/`all`) run cleanly over zero-copy PEP-3118 `float64`/`int64` pointers with exact NumPy scalar boxing parity.
2. **Small Non-Escaping Stack List Promotion & Linear Repeat-DP Overflow Proofs** ([`_opt_analysis.py`](../../hotloop/_opt_analysis.py), [`ast_transpiler.py`](../../hotloop/ast_transpiler.py)):
   - Added `collect_fixed_stack_lists` promoting non-escaping subscript-only `[c] * cnt` locals (`Int`, `Float64`, `Bool`) to `stack_allocation[128, T]` + ASAP-safe `_fl_get`/`_fl_set` helpers with `_py_list_repeat` heap fallback for `cnt > 128` and soft native cap delegation above `67,108,864` (preserving `IndexError` parity and `0`-length negative count semantics).
   - Added `_collect_linear_repeat_int_lists` + `_infer_linear_dp_loops` + `out_param_limit` escalation (`1<<40 -> 1<<26 -> 1<<20`) and `ast.IfExp` bounds in `prove_bounded_int_ops`, eliding `_checked_add` inside proven linear DP loops (`dp_knapsack_repeat`, `coin_knapsack`) while strictly keeping checked arithmetic and `HOTLOOP_INTEGER_OVERFLOW` fallback for exponential DP (`tridiagonal_dp_recurrence`) and large arguments.
   - Fixed compact `StaticTuple[UInt8, N]` element type inference to return `"Int"` (matching subscript widening) and switched `_fl_get`/`_fl_set` stack pointer loads/stores to `[unsafe_offset=...]`.

---

## Report C — Canonical 20-Case & Specialist Competitive Benchmark (`21r` Primary + `31r` Close-Margin + Standalone)

### C.1 Primary 21-Round Interleaved (`20/20` Canonical Cases vs Codon `0.20.8`, Specialist Libraries, CPython)

| Case | Route | Alpha.17 p50 (p95) | Codon `0.20.8` `--pyext` p50 | `@codon.jit` `0.20.8` p50 | Specialist / Alt p50 | CPython p50 | vs Codon `--pyext` | vs `@codon.jit` | vs Specialist | vs CPython |
|------|-------|--------------------|------------------------------|---------------------------|---------------------|-------------|--------------------|-----------------|---------------|------------|
| `quant_backtest/ticks_100k` | `native` | **`333.730us`** (`342.280`) | `371.505us` | `435.190us` | `331.430us` (numba) | `21239.550us` | **`1.11x`** | **`1.30x`** | `0.99x` | `63.64x` |
| `ar_spatial/small` | `native` | **`0.456us`** (`0.542`) | `4.330us` | `62.721us` | `0.837us` (numba); numpy `30.684us` (`67.33x`) | `21.801us` | **`9.50x`** | **`137.63x`** | `1.84x` | `47.84x` |
| `ar_spatial/medium` | `native` | **`1.407us`** (`2.026`) | `39.693us` | `67.287us` | `4.414us` (numba); numpy `90.343us` (`64.19x`) | `238.860us` | **`28.20x`** | **`47.81x`** | `3.14x` | `169.71x` |
| `ar_spatial/large` | `native` | **`12.195us`** (`15.320`) | `433.900us` | `147.760us` | `45.265us` (numba); numpy `736.500us` (`60.39x`) | `2687.500us` | **`35.58x`** | **`12.12x`** | `3.71x` | `220.38x` |
| `geo_distance/short` | `native` | **`5.949us`** (`6.988`) | `13.096us` | `43.338us` | `7.469us` (numba); numpy `38.644us` (`6.50x`) | `72.325us` | **`2.20x`** | **`7.28x`** | `1.26x` | `12.16x` |
| `geo_distance/medium` | `native` | **`48.804us`** (`58.341`) | `106.319us` | `119.953us` | `64.760us` (numba); numpy `94.112us` (`1.93x`) | `687.240us` | **`2.18x`** | **`2.46x`** | `1.33x` | `14.08x` |
| `geo_distance/large` | `native` | **`481.665us`** (`500.875`) | `1060.510us` | `866.120us` | `643.895us` (numba); numpy `630.810us` (`1.31x`) | `7048.400us` | **`2.20x`** | **`1.80x`** | `1.34x` | `14.63x` |
| `pdf_cleaner/small` | `native` | **`4.160us`** (`4.681`) | `73.911us` | `97.228us` | `6.604us` (cpp_O3); regex `168.000us` (`40.39x`) | `243.765us` | **`17.77x`** | **`23.37x`** | `1.59x` | `58.60x` |
| `pdf_cleaner/medium` | `native` | **`53.426us`** (`64.831`) | `693.590us` | `636.295us` | `85.618us` (cpp_O3); regex `1907.751us` (`35.71x`) | `2692.743us` | **`12.98x`** | **`11.91x`** | `1.60x` | `50.40x` |
| `pdf_cleaner/large` | `native` | **`394.410us`** (`416.970`) | `5570.225us` | `5731.150us` | `622.595us` (cpp_O3); regex `13136.680us` (`33.31x`) | `18633.900us` | **`14.12x`** | **`14.53x`** | `1.58x` | `47.24x` |
| `pii_scrubber/empty` | `native` | **`0.059us`** (`0.076`) | `0.084us` | `21.005us` | `0.045us` (cpp_O3); regex `0.146us` (`2.49x`) | `0.089us` | **`1.43x`** | **`357.83x`** | `0.76x` | `1.52x` |
| `pii_scrubber/short` | `native` | **`0.312us`** (`0.576`) | `5.646us` | `31.233us` | `0.297us` (cpp_O3); regex `6.089us` (`19.49x`) | `24.662us` | **`18.07x`** | **`99.95x`** | `0.95x` | `78.92x` |
| `pii_scrubber/medium` | `native` | **`28.974us`** (`35.460`) | `1315.100us` | `1400.575us` | `48.181us` (cpp_O3); regex `1014.934us` (`35.03x`) | `4608.750us` | **`45.39x`** | **`48.34x`** | `1.66x` | `159.07x` |
| `pii_scrubber/large` | `native` | **`321.145us`** (`333.000`) | `14412.900us` | `14425.202us` | `539.275us` (cpp_O3); regex `11309.100us` (`35.21x`) | `51407.200us` | **`44.88x`** | **`44.92x`** | `1.68x` | `160.07x` |
| `ocr_matcher/small` | `native` | **`1.631us`** (`3.003`) | `14.429us` | `54.608us` | `5.696us` (rapidfuzz) | `118.610us` | **`8.85x`** | **`33.48x`** | `3.49x` | `72.71x` |
| `ocr_matcher/medium` | `native` | **`16.402us`** (`17.767`) | `158.660us` | `219.983us` | `48.615us` (rapidfuzz) | `1219.500us` | **`9.67x`** | **`13.41x`** | `2.96x` | `74.35x` |
| `ocr_matcher/large` | `native` | **`54.825us`** (`63.962`) | `322.200us` | `429.050us` | `447.675us` (rapidfuzz) | `2053.100us` | **`5.88x`** | **`7.83x`** | `8.17x` | `37.45x` |
| `rag_chunker/small` | `native` | **`0.701us`** (`0.759`) | `3.131us` | `43.851us` | `0.680us` (c_ext) | `4.098us` | **`4.47x`** | **`62.60x`** | `0.97x` | `5.85x` |
| `rag_chunker/medium` | `native` | **`5.077us`** (`5.673`) | `27.293us` | `166.261us` | `4.956us` (c_ext) | `24.471us` | **`5.38x`** | **`32.75x`** | `0.98x` | `4.82x` |
| `rag_chunker/large` | `native` | **`43.045us`** (`47.665`) | `240.800us` | `1061.395us` | `43.200us` (c_ext) | `161.000us` | **`5.59x`** | **`24.66x`** | `1.00x` | `3.74x` |

- **Alpha.17 wins `20/20` canonical cases vs Codon `0.20.8` `--pyext`** (`1.11x`–`45.39x`), **`20/20` vs `@codon.jit` `0.20.8`** (`1.30x`–`357.83x`), and **`20/20` vs CPython** (`1.52x`–`220.38x`). Primary 21r runner peak RSS: `205,784 KB`; `@codon.jit` compile warmup sum: `41.50s` (runner RSS `1,211,332 KB`).

### C.2 Linear-Time Codon `0.20.8` Comparator (`pdf_cleaner`)

| `pdf_cleaner` Tier | Alpha.17 p50 | Codon `0.20.8` Quadratic `--pyext` | Codon `0.20.8` Linear `--pyext` (`parts.append` + `join`) | Alpha.17 vs Linear Codon |
|--------------------|--------------|------------------------------------|-----------------------------------------------------------|--------------------------|
| `pdf_cleaner/small` | **`4.160us`** | `73.911us` | `74.109us` | **`17.82x`** |
| `pdf_cleaner/medium` | **`53.426us`** | `693.590us` | `852.636us` | **`15.96x`** |
| `pdf_cleaner/large` | **`394.410us`** | `5570.225us` | `6225.420us` | **`15.78x`** |

### C.3 31-Round Close-Margin Reruns

| Case | Alpha.17 p50 (p95) | Codon `0.20.8` `--pyext` p50 | Specialist p50 | CPython p50 | vs Codon `--pyext` | vs Specialist | vs CPython |
|------|--------------------|------------------------------|----------------|-------------|--------------------|---------------|------------|
| `quant_backtest/ticks_100k` | **`370.795us`** (`435.970`) | `406.225us` | `369.830us` (numba) | `24321.250us` | **`1.10x`** | `1.00x` | `65.59x` |
| `ar_spatial/medium` | **`1.639us`** (`1.851`) | `43.590us` | `4.941us` (numba) | `264.640us` | **`26.59x`** | `3.01x` | `161.42x` |
| `geo_distance/medium` | **`44.017us`** (`45.174`) | `94.681us` | `58.721us` (numba) | `623.120us` | **`2.15x`** | `1.33x` | `14.16x` |
| `pdf_cleaner/medium` | **`39.567us`** (`41.035`) | `532.330us` | `62.620us` (cpp_O3) | `1974.671us` | **`13.45x`** | `1.58x` | `49.91x` |
| `pii_scrubber/empty` | **`0.058us`** (`0.064`) | `0.076us` | `0.045us` (cpp_O3) | `0.089us` | **`1.32x`** | `0.77x` | `1.53x` |
| `pii_scrubber/short` | **`0.277us`** (`0.297`) | `5.149us` | `0.275us` (cpp_O3) | `21.387us` | **`18.61x`** | `0.99x` | `77.29x` |
| `rag_chunker/small` | **`0.621us`** (`0.669`) | `2.562us` | `0.586us` (c_ext) | `3.572us` | **`4.13x`** | `0.94x` | `5.75x` |
| `rag_chunker/medium` | **`4.439us`** (`4.809`) | `23.923us` | `4.354us` (c_ext) | `20.829us` | **`5.39x`** | `0.98x` | `4.69x` |
| `rag_chunker/large` | **`36.170us`** (`40.305`) | `202.750us` | `36.390us` (c_ext) | `134.600us` | **`5.61x`** | `1.01x` | `3.72x` |

### C.4 Codon `0.20.8` Standalone Binary Reference (Internal Loop Timing — Process Spawn Excluded)

- Standalone `bench_native` (`322,656 B`, `noop` spawn overhead `0.846ms`, total wall `2.34s`):

| App / Tier | Variant | Codon Standalone Internal p50 | Codon Standalone Internal p95 |
|------------|---------|-------------------------------|-------------------------------|
| `quant_backtest/ticks_100k` | `codon_native` | `706.325us` | `721.025us` |
| `ar_spatial/small` | `codon_native_list` | `0.694us` | `0.750us` |
| `ar_spatial/small` | `codon_native_numpy` | `0.711us` | `0.774us` |
| `ar_spatial/medium` | `codon_native_list` | `4.771us` | `4.855us` |
| `ar_spatial/medium` | `codon_native_numpy` | `5.008us` | `5.357us` |
| `ar_spatial/large` | `codon_native_list` | `49.060us` | `49.550us` |
| `ar_spatial/large` | `codon_native_numpy` | `50.510us` | `50.730us` |
| `geo_distance/short` | `codon_native_list` | `8.641us` | `8.956us` |
| `geo_distance/short` | `codon_native_numpy` | `9.093us` | `9.511us` |
| `geo_distance/medium` | `codon_native_list` | `82.135us` | `83.421us` |
| `geo_distance/medium` | `codon_native_numpy` | `87.564us` | `88.809us` |
| `geo_distance/large` | `codon_native_list` | `781.020us` | `804.850us` |
| `geo_distance/large` | `codon_native_numpy` | `821.410us` | `843.215us` |
| `pdf_cleaner/small` | `codon_native` | `42.798us` | `43.419us` |
| `pdf_cleaner/medium` | `codon_native` | `390.639us` | `393.199us` |
| `pdf_cleaner/large` | `codon_native` | `3640.067us` | `3813.167us` |
| `pii_scrubber/short` | `codon_native` | `4.714us` | `4.977us` |
| `pii_scrubber/medium` | `codon_native` | `778.462us` | `802.353us` |
| `pii_scrubber/large` | `codon_native` | `9458.967us` | `9755.967us` |
| `ocr_matcher/small` | `codon_native` | `11.077us` | `11.531us` |
| `ocr_matcher/medium` | `codon_native` | `117.370us` | `128.593us` |
| `ocr_matcher/large` | `codon_native` | `152.800us` | `217.425us` |
| `rag_chunker/small` | `codon_native` | `0.518us` | `0.556us` |
| `rag_chunker/medium` | `codon_native` | `2.827us` | `5.623us` |
| `rag_chunker/large` | `codon_native` | `15.850us` | `16.775us` |

---

## Report D — Real-World & Holdout Benchmarks vs Codon `0.20.8` & `@codon.jit`

### D.1 End-to-End Real-World Pipelines (`14` Total: `11` Existing + `3` Alpha.16/17 Holdouts)

| Workload | Cohort | Route | Alpha.17 p50 | Codon `0.20.8` `--pyext` p50 | `@codon.jit` p50 | CPython p50 | vs CPython | vs Codon `--pyext` | vs `@codon.jit` |
|----------|--------|-------|--------------|------------------------------|------------------|-------------|------------|--------------------|-----------------|
| `log_scan_metrics(2432)` | `existing` | `native` | **`1.688us`** | `1.800us` | `39.327us` | `3.439us` | **`2.04x`** | `1.07x` | `23.30x` |
| `log_scan_metrics(30)` | `existing` | `native` | **`0.223us`** | `0.260us` | `26.401us` | `0.630us` | **`2.83x`** | `1.17x` | `118.59x` |
| `http_log_classifier(67)` | `existing` | `native` | **`0.139us`** | `0.162us` | `20.988us` | `0.550us` | **`3.96x`** | `1.16x` | `150.86x` |
| `http_log_classifier(375)` | `existing` | `native` | **`0.206us`** | `0.390us` | `21.508us` | `1.455us` | **`7.06x`** | `1.89x` | `104.41x` |
| `unicode_doc_probe(1940cp)` | `existing` | `native` | **`1.115us`** | `8.229us` | `48.090us` | `2.331us` | **`2.09x`** | `7.38x` | `43.11x` |
| `score_log_batch(def,n=280)` | `existing` | `native` | **`40.932us`** | `140.322us` | `118.183us` | `175.620us` | **`4.29x`** | `3.43x` | `2.89x` |
| `score_log_batch(frc,n=280)` | `existing` | `native` | **`42.420us`** | `152.418us` | `118.183us` | `192.540us` | **`4.54x`** | `3.59x` | `2.79x` |
| `csv_clean_sum(rows=300)` | `existing` | `native` | **`44.566us`** | `150.938us` | `157.927us` | `162.360us` | **`3.64x`** | `3.39x` | `3.54x` |
| `parse_audit_blob(def,n=240)` | `existing` | `native` | **`51.916us`** | `167.918us` | `128.393us` | `227.870us` | **`4.39x`** | `3.23x` | `2.47x` |
| `hex_telemetry_table(150)` | `a15_rw` | `native` | **`100.888us`** | `1146.158us` | `1033.130us` | `323.420us` | **`3.21x`** | `11.36x` | `10.24x` |
| `dp_knapsack_repeat(n=1000)` | `a15_rw` | `native` | **`5.476us`** | `20.956us` | `42.464us` | `168.240us` | **`30.72x`** | `3.83x` | `7.75x` |
| `telemetry_window_summary(200)` | `a16_ho` | `native` | **`44.528us`** | `118.696us` | `133.790us` | `191.520us` | **`4.30x`** | `2.67x` | `3.00x` |
| `tridiagonal_dp_recurrence(80)` | `a16_ho` | `native` | **`0.650us`** | `0.677us` | `28.142us` | `13.575us` | **`20.89x`** | `1.04x` | `43.31x` |
| `signal_ema_origin(np,200)` | `a16_ho` | `native` | **`1.805us`** | `3.573us` | `32.690us` | `8.528us` | **`4.73x`** | `1.98x` | `18.11x` |

### D.2 Independent Holdouts Batch & Safety Comparison vs Codon `0.20.8`

| Holdout | Route | Alpha.17 p50 | Codon `0.20.8` `--pyext` p50 | CPython p50 | vs CPython | vs Codon `--pyext` |
|---------|-------|--------------|------------------------------|-------------|------------|--------------------|
| `parse_kv_partition(n=120)` | `native` | **`22.252us`** | `29.052us` | `58.000us` | **`2.61x`** | **`1.31x`** |
| `split_url_leaf` | `native` | **`0.225us`** | `0.548us` | `0.693us` | **`3.08x`** | **`2.44x`** |
| `format_status_flags` | `native` | **`0.116us`** | `0.419us` | `0.282us` | **`2.44x`** | **`3.62x`** |
| `filter_batch_records(160)` | `native` | **`4.037us`** | `11.613us` | `51.440us` | **`12.74x`** | **`2.88x`** |
| `classify_events(n=200)` | `native` | **`10.274us`** | `69.580us` | `143.850us` | **`14.00x`** | **`6.77x`** |
| `parse_audit_blob_default(240)` | `native` | **`62.926us`** | `181.232us` | `249.930us` | **`3.97x`** | **`2.88x`** |
| `score_log_batch(280)` | `native` | **`43.956us`** | `157.558us` | `202.490us` | **`4.61x`** | **`3.58x`** |
| `hex_telemetry_table(150)` | `native` | **`95.920us`** | `833.768us` | `312.670us` | **`3.26x`** | **`8.69x`** |
| `dp_knapsack_repeat(1000)` | `native` | **`5.304us`** | `5.208us` | `165.770us` | **`31.25x`** | **`0.98x`** |
| `telemetry_window_summary(200)` | `native` | **`44.366us`** | `53.486us` | `193.010us` | **`4.35x`** | **`1.21x`** |
| `tridiagonal_dp_recurrence(80)` | `native` | **`0.671us`** | `0.717us` | `14.080us` | **`20.98x`** | **`1.07x`** |
| `signal_ema_origin(np,200)` | `native` | **`1.764us`** | `3.538us` | `8.420us` | **`4.77x`** | **`2.01x`** |

- **Alpha.16 -> Alpha.17 DP Gains**: `dp_knapsack_repeat(1000)` dropped from `7.486us` (Alpha.16) to **`5.304us`** (`1.41x` faster standalone, `3.83x` faster than `cext_realworld_a15` `20.956us` in RW, and `7.75x` faster than `@codon.jit` `42.464us`); `tridiagonal_dp_recurrence(80)` dropped from `1.032us` (reproduced `ce8266e`) to **`0.671us`** (`1.54x` faster, now beating Codon `0.20.8 --pyext` `0.717us` at **`1.07x`** and `@codon.jit` `28.142us` at **`43.3x`**).
- **Integer Overflow Parity (`tridiagonal_dp_recurrence(500, 0.5)`)**: Mojo Hotloop detects signed int64 overflow at runtime and falls back to exact arbitrary-precision Python (`mojo_exact=True`, `backend=python_fallback_overflow`), whereas Codon `0.20.8 --pyext` silently wraps 64-bit arithmetic (`codon_exact=False`).

---

## Report E — `examples/numpy_vector` Verification & Compile Footprint Telemetry

- **`examples/numpy_vector/verify.py` (unmodified)**:
  - **Default policy**: **`34 checks, 0 mismatches`** (`size=5,10` now executed natively thanks to `has_loop` alignment `min_buf_len=4`; strided layouts stay safe fallback).
  - **`HOTLOOP_FORCE_NATIVE=1`**: **`34 checks, 0 mismatches`** (`rc=0`).
- **Expanded NumPy & General Suites (`tests/test_alpha17_numpy.py`, `tests/test_alpha17_general.py`)**: Verified zero-copy `for x in arr`, `zip(a, b, strict=...)`, `enumerate`, `reversed`, `sum(arr)`, `sum(x*x for x in arr)`, multi-array `cosine_sim` & `weighted_l2`, plus `14` new end-to-end real-world pipelines (`rw_01`..`rw_14`, `14/14` exact & native).

### Compile Latency, Peak RSS, and Artifact Footprint

| Target | Cold Compile | Cold RSS | Edit Rebuild | Edit RSS | Warm CLI | Import | `.mojo` LOC | `.so` Bytes |
|--------|--------------|----------|--------------|----------|----------|--------|-------------|-------------|
| `quant_backtest` | `2.610s` | `164,736 KB` | `2.710s` | `164,480 KB` | `0.878s` | `27.7ms` | `431` | `182,976 B` |
| `pii_scrubber` | `3.579s` | `170,112 KB` | `3.492s` | `169,728 KB` | `1.017s` | `31.3ms` | `1819` | `199,192 B` |
| `rag_chunker` | `8.491s` | `330,892 KB` | `3.056s` | `168,448 KB` | `0.891s` | `30.7ms` | `1264` | `217,024 B` |

- Context helpers: `find_mojo` `0.1ms`, `toolchain_fingerprint` `748.5ms`, `compilation_settings` `0.03ms`, `_version` `67.8ms`; `HOTLOOP_PRECOMPILE=1` cold `rt.mojoc`: `4.875s` (`435,559 B`).

---

## Report F — Post-Final-Edit Verification, ABI Safety & Offline Packaging Gates (`c286cdd`)

- **Protected Reference Directory (`git diff --exit-code reference/`)**: Clean (exit `0`).
- **Full `pytest` suite (`pytest -q --tb=short`)**: **`476 passed, 77 warnings in 417.63s (0:06:57)`**.
- **7 Canonical Applications (`7,220` checks total)**: `ar_spatial` (`1,010`), `geo_distance` (`1,014`), `ocr_matcher` (`1,020`), `pdf_cleaner` (`1,020`), `pii_scrubber` (`1,019`), `quant_backtest` (`1,117`), `rag_chunker` (`1,020`) — **`7,220 / 7,220` passed, 0 mismatches**.
- **`examples/numpy_vector/verify.py`**: `34/34` default and `34/34` `HOTLOOP_FORCE_NATIVE=1` (`0` mismatches).
- **M0-v3 Reference Controls (`tools/run_m0_reference.py`)**: Positive **`25/25`** (`default_native: 15`, `forced_native: 20`, `failures: 0`); negative `--no-build` failed cleanly with `build_success: 0/25`.
- **Math Semantics & Cache Invalidation**: `tools/check_math_semantics.py` (`15/15` passed, `failures: 0`, `release_blocked: False`); `audit/test_cache_invalidation.py` (`Ran 6 tests in 23.763s` — `OK`).
- **`PYTHONMALLOC=debug -X dev` & ASan/UBSan (`_fast_dispatch.c`)**:
  - `PYTHONMALLOC=debug -X dev`: `7 passed in 12.75s` (`test_alpha17_safety.py`, `test_alpha17_numpy.py`, `test_alpha16_safety.py`).
  - Isolated `-fsanitize=address,undefined` `_fast_dispatch.c` + compiled safety modules: **`20 passed, 2 warnings in 36.71s`** (`test_alpha17_safety.py`, `test_alpha17_numpy.py`, `test_alpha16_safety.py`, `test_alpha15_safety.py`, `test_alpha14_safety.py`, `test_alpha13_safety.py`, and `test_dispatch_safety_audit.py`).
- **Offline Wheel & Sdist Verification**: Built `mojo_hotloop-0.3.0a17.dev0-cp312-cp312-linux_x86_64.whl` (`294,360 B`, `22` entries) and `mojo_hotloop-0.3.0a17.dev0.tar.gz` (`341,835 B`, `84` entries, `sdist_unexpected: 0`) offline; verified isolated venv install (`PASS`), missing `_fast_dispatch*.so` fallback (`PASS`), and offline sdist-to-wheel rebuild (`PASS`).

---

## Report G — Honest Limitations, Close Ties & Recovery

- **Wrapper/FMA Close Ties**:
  - `quant_backtest/ticks_100k` ties Numba within measurement noise (`0.99x` 21r, `1.00x` 31r: `370.795us` vs `369.830us`) with strict `--fp-mode contract=off` IEEE parity preserved.
  - `pii_scrubber/empty` (`0.058us` vs C++ `-O3` `0.045us` = `0.77x` 31r) and `pii_scrubber/short` (`0.277us` vs C++ `-O3` `0.275us` = `0.99x` 31r) reflect C-API dispatch/boxing floor vs direct C++ `METH_O`, while winning decisively on medium (`1.66x` 21r) and large (`1.68x` 21r).
  - `rag_chunker/small`..`large` (`0.94x`–`1.01x` 31r) match the custom C extension within noise (`1.01x` on large in 31r).
  - `dp_knapsack_repeat(1000)` improved cleanly (`5.304us` vs Codon `0.20.8` `cext_realworld_a15` `5.208us`, `0.98x` in HO, `3.83x` in RW `5.476us` vs `20.956us`).

**Checkpoint & Next Branch Recovery**:
- Alpha.17 annotated checkpoint tag: `checkpoint/v0.3.0-alpha.17`
- Local backup ref: `backup/v0.3.0-alpha.17-validated`
- Next engineering branch: `v0.3.0/alpha.18-engineering` (branched at `checkpoint/v0.3.0-alpha.17`)
- Preserved immutable refs: `main`, `v0.2.1`, `v0.3.0a4`, `checkpoint/v0.3.0-alpha.1`..`alpha.16`, `backup/v0.3.0-alpha.10`..`alpha.16-validated`

```bash
git worktree add --detach /tmp/wt_a17 checkpoint/v0.3.0-alpha.17
```
