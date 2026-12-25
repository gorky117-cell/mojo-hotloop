# Mojo Hotloop v0.3.0a58 — Automatic Algorithm Selection and Broader Python Support

**Experimental prerelease · Developer evaluation · Not production-ready**

Cumulative upgrade consolidating development since public [`v0.3.0a44`](RELEASE_NOTES_v0.3.0-alpha.44.md). Protected `main` intentionally remains on `v0.2.1`.

- **Release lineage:** Single squashed public commit on `release/v0.3.0a58-public-clean`, parented directly on public `origin/release/v0.3.0a44` (`19869f162a814da5bd7ebe1beaa2260fe536e7f3`).
- **Original engineering benchmark commit:** `ee52bc18464edab180f09ad3b802def53bdca17a` (compiler and runtime source in this public release are byte-identical to `ee52bc18`).
- **Qualified environment:** Ubuntu 24.04 LTS (WSL2, Linux x86-64, `glibc 2.39`), GIL-enabled CPython `3.12.16`, external Mojo `1.2.0 (2016d0cd)`.
- **License:** Apache-2.0 (`LICENSE`, `NOTICE`, `docs/THIRD_PARTY_NOTICES.md`; zero Mojo SDK binaries bundled).

---

## Cumulative Improvements Since Public `v0.3.0a44`

### Compiler Intelligence & Automatic Optimizations
- **Automatic computational complexity reduction (`arith-periodic-count-O(1)`):** Lowers qualifying unit-step periodic modulo counting loops from `O(N)` to `O(1)` `Int128` arithmetic with Python overflow / zero-divisor fallback.
- **Prefix-sum & sliding-window counting:** Extended `len(seq)` support and added incremental `O(N)` `sliding-window-count-O(N)`.
- **Rolling minimum, maximum & combined extrema:** Monotonic-deque `O(N)` lowering for rolling `min`/`max` and dual min+max extrema loops.
- **Automatic NumPy dtype specialization:** Dual `_ptr_*` / `_sptr_*` SIMD specialization for `float64` and `int64` `ndarray` inputs (plus safe Python `list` paths) without changing user code.
- **Multi-reduction fusion (G1):** Single-pass fusion of independent reductions with explicit wrapping `UInt64` addition and Neumaier floating-point compensation.
- **General consecutive-loop & shared-predicate fusion:** Merges adjacent read-only loops (and identical pure single-`if` guards under `# hotloop:f58_shared_pred_fused:2`) on non-SIMD `List` paths while keeping pointer SIMD unsuppressed via `hotloop/_cost_model.py`.
- **Repeated-index optimization:** Hoists repeated `xs[i]` lookups (crossover threshold tuned to `>= 32`) with `_py_fidx_index_` marked raising for exact exception parity.
- **Producer-consumer fusion (F1):** Eliminates temporary list allocations when `[expr for x in xs if pred]` feeds an immediate reduction (`0` `KGEN`/`malloc` heap allocations verified on `pc_sum_f1`).
- **Function-scoped analysis caching & Mojo keyword mangling:** Fixes cross-function cache keys, normalizes `typing` generics, adds Mojo body reachability DCE, and safely mangles Python identifiers matching Mojo reserved keywords while keeping Python names, kwargs, and diagnostics intact.

### Broader Python Compatibility, Unicode & Runtime Safety
- **Read-only `dict` and `set` parameters:** Supports `dict[int, int]`, `dict[str, int]`, `dict[int, float]`, `set[int]`, and `set[str]` as non-mutated, non-escaping parameters via a 13-slot C-API table (`g_hl_pyds_table`).
- **Automatic native lookup strategy selection:** Borrows directly via CPython C-API for small query counts (`K=64`: `0` heap allocs) and automatically builds a native snapshot for large lookup loops (`N=1,000, K=10,000`: up to `6.42×` dict / `4.95×` set vs CPython).
- **Unicode search & multilingual improvements:** UTF-8 cursor search for multilingual text (Hindi/CJK/emoji), branchless AVX2 slice materialization, and `_utf8_find_bytes` AVX2 first+last filtering extended from `2 KB` to `64 KB` with 64-false-hit bailout to `memmem` (`7.6 KB` Hindi/English span: `6.005 → 1.002 µs`, `4.38×` vs CPython).
- **Runtime safety hardening:** Preserves subclasses (`MyDict`/`MySet`), `KeyError` args, `IndexError`, `EvilKey` exceptions, overflow fallback, live `HOTLOOP_NO_AVX2=1`, and verified `HOTLOOP_NO_FAST_DISPATCH=1` pure-Python wrapper execution.

### Diagnostics, Measurement & Developer Evaluation
- **Developer diagnostics:** New `hotloop explain` markers (`ro-dict-set-borrowed-capi`, `ro-dict-set-auto-snapshot`, `producer-consumer-fusion`, `shared-predicate-fusion`, `utf8-cursor-search`, `mojo-keyword-mangled`).
- **Memory & ecosystem tooling:** Added `tools/bench_memory.py` (separating `tracemalloc` from RSS/PSS), portable `tools/bench_mojo_ecosystem.py`, portable `tools/run_historical_holdouts.py`.
- **Independent developer evaluation kit:** Added `tools/m1_evaluate.py` (4 sample workloads: numeric loop, dictionary lookup, rolling computation, Unicode processing + `--file` mode, zero telemetry), `docs/M1_EVALUATION_KIT.md`, and issue templates for unsupported patterns and unexpected fallback/wrong results.
- **Portable manifests:** Replaced local absolute paths in `examples/*/fast.hotloop_manifest.json` and `examples/*/bench.py` with portable references while keeping `hotloop/_native_cache.py` strict.

---

## Verified Benchmark Summary (Engineering Commit `ee52bc18`)

Full tables, methodology, `numpy_vector` separation, and standalone Codon comparison: [docs/BENCHMARKS_v0.3.0-alpha.58.md](docs/BENCHMARKS_v0.3.0-alpha.58.md).

- **Python-facing 20-case scorecard (raw medians):** `20/20` vs CPython · `19/20` vs Codon PyExt · `19/20` vs live `@codon.jit` (JIT compile `5.02–17.23 s`, peak RSS `1.79 GB`) · `17/20` vs strongest tested Python-facing alternative.
- **Standalone Codon (separate non-Python boundary):** Hotloop beats `14/19` non-empty cases; standalone Codon leads on `quant_backtest/ticks_100k`, `ar_spatial/small`, and `rag_chunker/{small,medium,large}`.
- **Internal generalization checks:** `504` unique internal unfamiliar holdout functions (`alpha51..56` `121/121` verified on `ee52bc18`; `269` executed in the scorecard). *These are internal compiler tests, not external developers, customer apps, or production deployments.*

---

## What Remains Unsupported & Known Limitations

- **Supported environment:** Linux x86-64 (`Ubuntu 24.04` / `glibc 2.39`), GIL-enabled CPython `3.12`, external Mojo `1.2.0 (2016d0cd)`. Native Windows, macOS, ARM64, and free-threaded Python are not qualified.
- **Restricted Python syntax:** Arbitrary dynamic classes, generators/async, exception handlers inside kernels, mutation/aliasing of unsupported containers, and dynamic builtins fall back to CPython (or raise under `strict=True`).
- **Read-only `dict`/`set` limits:** Mutated, aliased, returned, or iterated dicts/sets, `dict[str, str]`, `set[float]`, and 1-arg `d.get(k)` fall back to Python.
- **Compilation overhead:** Cold `mojo build` takes `7.72–17.87 s` per example module (`0.42–1.45 s` warm cache; `~44–52 ms` steady import).
- **Remaining performance losses:**
  - `quant_backtest/ticks_100k`: raw unblocked `1,492.58 µs` vs `@codon.jit` `531.65 µs` / Numba `1,183.22 µs`; alternated 4-block 3-way run measured Hotloop `1,520.24 µs` vs `@codon.jit` `1,743.83 µs` vs Numba `2,366.33 µs`; 31-round paired vs Numba measured `1,005.68` vs `1,035.84 µs` (paired median `0.996×`, CI95 `[0.949, 1.070]`).
  - `pii_scrubber/empty`: `0.169 µs` vs `0.148 µs` `g++ -O3` (31-round paired `0.857×`, CI95 `[0.792, 0.946]`).
  - `rag_chunker/small`: `1.825 µs` vs `1.773 µs` C ext (31-round paired `0.945×`, CI95 `[0.856, 1.082]`).
- **Host-specific benchmark variance:** Paired comparisons on WSL2 show wide CIs under turbo/thermal drift (vs `a57`: `0` regressions, `30` inconclusive; vs `a44`: `0` regressions, `37` inconclusive; vs `a30`: `3` improved, `10` non-inferior, `27` inconclusive, `1` flagged `CONFIRMED_REGRESSION` on `quant_backtest/ticks_100k` `0.526×` with monotonic drift `1,229.8 → 525.2 µs`).
- **Unverified direct Mojo ecosystem comparisons:** `mojojojo-compiler` and `mojosub` are not installed or executed in this environment; no performance claims are made against them.
- **No independent external developer validation yet:** All reported tests and benchmarks are internal maintainer runs.
