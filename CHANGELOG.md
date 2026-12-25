# Changelog

All notable changes to mojo-hotloop are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

---

## [0.3.0a58] - Unreleased Public Prerelease Candidate (since v0.3.0a44)

Cumulative experimental developer preview consolidating Alpha.45–Alpha.58 (`RELEASE_NOTES_v0.3.0-alpha.58.md`):
- **Alpha.58**: Read-only `dict`/`set` parameters (`dict[int,int]`, `dict[str,int]`, `dict[int,float]`, `set[int]`, `set[str]`) via 13-slot C-API table (`g_hl_pyds_table`) + auto-snapshot (`6.42×` dict / `4.95×` set at `N=1000, K=10000`); cost model (`hotloop/_cost_model.py`); B2 SIMD guard & B3 index-map `>= 32` threshold; F1 producer-consumer fusion (`0` heap allocs on `pc_sum_f1`); F2 shared-predicate fusion (`# hotloop:f58_shared_pred_fused:2`); 64 KB AVX2 `_utf8_find_bytes` (`4.38×` vs CPython on 7.6 KB Hindi/English span); 32 new holdouts (`504` cumulative).
- **Alpha.57**: NumPy `f64`/`i64` dual specialization, consecutive-loop fusion, repeated-index map hoisting (`_py_fidx_index_` marked raising), historical holdout runner.
- **Alpha.56**: Ternary dict inference, NumPy MRF fusion, dual-deque rolling extrema, `match` keyword handling, `tools/bench_memory.py`.
- **Alpha.55**: Monotonic-deque `sliding-window-extrema-O(N)` and multilingual Unicode suite.
- **Alpha.54**: UTF-8 SIMD+cursor search and G1 multi-reduction fusion with wrapping `UInt64` add + Neumaier step.
- **Alpha.53**: `sliding-window-count-O(N)`, return-origin dict key type fix, `HOTLOOP_NO_FAST_DISPATCH=1` verification.
- **Alpha.51–52**: Function-scoped analysis cache keys, typing generic normalization, empty-dict inference, Mojo body reachability DCE, short-ASCII fast path.
- **Alpha.45–50**: Pass C16 (`arith-periodic-count-O(1)`), Pass C17 (`dict-single-probe-update`), collision-safe Mojo keyword mangling, helper kwargs binding, `explain` updates.
- **Benchmark & verification (`ee52bc18`)**: `17/20` wins vs strongest tested Python-facing competitor (up from `16/20`), `20/20` vs CPython, `19/20` vs Codon PyExt & live `@codon.jit`; `689/689` pytest, `253/253` ASan/UBSan + LSan `rc=0`, `252/252` `HOTLOOP_NO_AVX2=1`, `7,254` canonical+NumPy checks, `910,000` cumulative stress calls. M1 remains open.

---

## [0.3.0a50.dev0] - Unreleased Engineering Consolidation (since v0.3.0a44)

Cumulative verified engineering improvements across Alpha.45–Alpha.50 (internal candidate; not published):
- **Pass C16 (`arith-periodic-count-O(1)`)**: Closed-form O(1) lowering for unit-step periodic modulo counting loops with full Int128 overflow / arbitrary-precision Python fallback.
- **Pass C17 (`dict-single-probe-update`)**: Hybrid single-probe dictionary fusion (`Dict.find()` for read-only lookup, in-place `try: ref v = d[k]` for conditional increment; unprofitable upsert gated off after profitability matrix evaluation).
- **Collision-safe Mojo reserved-keyword mangling**: Automatic scope-aware mangling for valid Python locals, parameters, comprehensions, and helpers matching Mojo reserved keywords (`var`, `fn`, `struct`, `ref`, `trait`, `comptime`, `Self`, `mut`, `out`, `owned`, `borrowed`, `inout`, `read`), preserving public Python names, keyword-argument calling, attributes, and original-name diagnostics.
- **Helper keyword-argument binding**: Fixed dropped keyword arguments when calling module-local helper functions, preserving Python left-to-right evaluation and exception ordering.
- **Compilation & runtime efficiency**: Zero-overhead single-pass keyword check (`pii_scrubber` idle transpile `980.1 -> 240.7 ms` cold / `1,552.8 -> 257.0 ms` warm vs Alpha.45), faster `fast_walk_with_parents`, branchless AVX2 Unicode slice materialization (`1.204x` isolated microbench), and `HL_NOINLINE_COLD` scalar outlining (`hl_materialize_slice_list_1` `6,720 -> 2,367 B`, `-64.8%`).
- **Diagnostics**: `hotloop explain` now reports `mojo-keyword-mangled` alongside all 18 optimization families.
- **Coverage**: `319` unique unfamiliar holdouts (`206` default-mode, `80` `force_native`, `33` `strict`), with all 50 Alpha.45–49 holdouts benchmarked (`50/50` correct; `40/40` default-mode profitable `>= 1.0x` vs CPython).
- **Known limitations retained**: `M1` independent unaffiliated developer validation remains open; `pii_scrubber/short` vs `v0.3.0a30` shows a remaining small-input gap under paired comparison; `rag_chunker/large` trails standalone Codon across different execution boundaries while outperforming the tested Python-facing C extension and CPython's precomputed slice-only loop; direct `mojojojo-compiler` and additional conventional compiler benchmarking awaits owner-authorized disk cleanup.

## [0.3.0a30] / Mojo Hotloop v0.3.0-alpha.30 — Release Candidate (`v0.3.0/alpha.30-public-rc`, `0.3.0a30`)

> Cumulative engineering & release-candidate summary covering **Alpha.21 → Alpha.30** atop published [`v0.3.0a20`](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a20) (`46e3b5c`). Preserves all historical tags, checkpoints (`alpha.1`–`alpha.30`), `v0.2.1`, and `v0.3.0a4`. Candidate for founder-authorized GitHub prerelease `v0.3.0a30`.

### Added & Improved (`v0.3.0a20` → `0.3.0a30`)
- **Runtime Dispatch & ABI Efficiency (`Alpha.21`–`Alpha.30`):**
  - Inline CPython refcounting fast paths, branchless `int`/`0`/`-1` unboxing, invariant-TSC staleness fast gate (with `HOTLOOP_NO_RDTSC=1` / `CLOCK_MONOTONIC_COARSE` fallback), packed `gate_flags`, cached empty ASCII Unicode return, and CPython 3.12 `PyFunction_AddWatcher` / `_guard_bdicts` invalidation.
  - Leaf-clean `HotloopDispatcher_vectorcall` (`350 B`) restoring `hl_vectorcall_full_tail` out-of-line so unguarded fast entries (`pii_scrubber`) eliminate stack-frame register spills (`1.127x` 31-round median win on `pii/short` vs `g++ -O3`; `pii/empty` `48.8 ns` vs `43.2 ns`, `0.886x` remains a disclosed call-boundary loss).
  - Fast exact-`list` dispatch (`_fc_fast_list_block`) enabled for collection-returning functions while rejecting `list` subclasses.
- **Buffer, SIMD & Math Coverage (`Alpha.21`–`Alpha.28`):**
  - 1D read-only and qualified writable strided `numpy.ndarray`/`memoryview` buffers with `_sptr_*` / `_hl_gather4_*` SIMD kernels, owner/extent verification (`verify_strided_extent`, `verify_buffer_owner`), and read-only List `unsafe_ptr()` bounds-check elimination.
  - Int64 SIMD arithmetic/reductions with per-lane overflow recovery; 11 additional `math` functions (`sinh`, `cosh`, `tanh`, `asin`, `acos`, `atan`, `expm1`, `log1p`, `log2`, `log10`, `copysign`, plus `trunc`/`fabs`); AVX2/witness-interval Unicode materialization & `UCS-4 -> UCS-1/ASCII` narrowing.
- **General Python Language Coverage (`Alpha.26`–`Alpha.30`):**
  - Local non-escaping `set[int|str]` (`set()`, literals, `{expr for ...}` `SetComp`) with order-sensitive iteration fallback; cross-entry `ast.Dict` unification (`> 2**53` & mixed-numeric `IfExp`/`DictComp`/division safety guards) + `del dict[k]` / `del list[i]` with exact `KeyError(k)` and `IndexError` parity.
  - Tuple-returning internal helpers + local unpacking (`_native_return_origin_<helper>` retained cleanly), CPython-stable `sorted(..., key=..., reverse=...)` (with NaN safe fallback), `list`/pointer slicing `xs[start:stop:step]` (`_py_slice_bounds`, `step == 0` `ValueError`, local slice-mutation rejection), and `list.extend()` on `range`/`GeneratorExp`/`tuple`/self-aliasing `list`.
- **Profitability, Diagnostics & Developer Experience (`Alpha.30`):**
  - Refined AST profitability cost model routing small C-builtin-dominated `list` workloads (`sorted()`, slice+reduction, short `list[str]` dict/set) to `python_fallback_slower` by default while preserving `force_native=True` and `HOTLOOP_STRICT_PERF=1`.
  - Added `HotloopFallbackWarning` for `python_fallback_incompatible_layout`, plus [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md), updated [docs/SUPPORTED_SYNTAX.md](docs/SUPPORTED_SYNTAX.md), [README.md](README.md) 5-minute quickstart, and M1 evaluation protocol ([docs/EXTERNAL_TESTING_GUIDE.md](docs/EXTERNAL_TESTING_GUIDE.md)).

---

## [0.3.0a20] / Mojo Hotloop v0.3.0-alpha.20 — Published Experimental Preview (`46e3b5c`)

> Consolidated candidate summary covering **Alpha.5 → Alpha.20** (`85+` DCO-signed commits atop published `v0.3.0a4` `e5e21319`; frozen code/test commit `33a784b`). Preserves immutable `v0.3.0a4`, `main` (`v0.2.1`), and local checkpoints `checkpoint/v0.3.0-alpha.1`..`alpha.19`. Candidate for founder-authorized prerelease `v0.3.0a20`; **not yet published**.

### Added (`v0.3.0a4` → `v0.3.0-alpha.20`)
- **AVX2 SIMD & Contiguous PEP-3118 Buffer Computing (`Alpha.17`–`Alpha.20`):**
  - Runtime CPUID/OSXSAVE/XCR0-gated AVX2 `libmvec` dispatch via `type_ptrs[14]` (`_ZGVdN4v_*`, `_ZGVdN4vv_*`) with `HOTLOOP_NO_AVX2=1` scalar override and exact `libm` / `OverflowError` / `ValueError` domain parity.
  - Lowered `has_loop` buffer qualification floor (`16 -> 4`); added 4-wide float SIMD reductions and `argmin`/`argmax`/`minval`/`maxval` extrema across `abs()`, 2-arg `min`/`max` (`-0.0`/`NaN` precedence preserved), `math.hypot()`, `math.exp()`, `math.log()`, direct `for x in arr:` loop-local element AVX2 (`safe_elem_for_ids` excluding loop-carried recurrences), reciprocal `inv_div_vars`, scalar-tail bounds elision, and fixed-point `_ptr_may_return_np` taint pruning.
  - Added fast C `hl_box_numpy_scalar` NumPy scalar return parity, `ptr_buffer_only` scalar-origin & loop-target provenance (`kadane_max_subarray`, `min`/`max` on arrays), and native `zip`/`enumerate`/`reversed`/`sum`/reduction-generator iteration over pinned 1D contiguous buffers (`examples/numpy_vector/verify.py` upgraded from `30/34` fallback mismatches in `v0.3.0a4` to `34/34` checks, `0` mismatches).
- **Zero-Copy String Views, Unicode & Byte Streams (`Alpha.5`–`Alpha.20`):**
  - Added zero-copy UTF-8 `_StrView` unboxing (`memchr`/`memmem` search, `count`/`find`/`rfind`/`index`/`rindex`), lazy zero-alloc `_PyListStrView` (with `@no_inline` non-ASCII cold path), `_StrView` DP promotion (`dp_stack_mode` for `ocr_matcher`), and non-compact `uraw_addr` outlining (`_capi_init_unicode_uptr_raw_fb`).
  - Added `str.strip`/`lstrip`/`rstrip`, `removeprefix`/`removesuffix`, `partition`/`rpartition`, `split([sep, maxsplit])`/`rsplit`/`splitlines` (plus lazy iterator fusion and reusable `List[_StrView]`), `replace`, `zfill`, `ljust`/`rjust`/`center`, `capitalize`/`swapcase`, ASCII predicate checks (`isascii`/`isdigit`/`isalpha`/`isalnum`/`isspace`), zero-alloc case-fold literal comparisons, streaming `str.join()`, direct `_ByteBuf.to_pyobject_ptr()` `f`-string return lowering, and `llvm.expect.i1` `_ByteBuf._grow` branch hints.
  - Extended `IfExp` (`a if cond else b`), `sorted()` (stable merge sort on `int`/`float`/`bool`/`str`/genexp with `-0.0` parity and safe `NaN` fallback), `reversed()`, `.count()`/`.index()`, `pow(a, b)`, `round(x)`, `divmod(int, int)`, `hex`/`bin`/`oct`, `math.trunc`/`math.fabs`, `int(s, base)`, homogeneous `[val] * n` stack-buffer list repetition (`stack_allocation[128, T]`), linear monotone DP bounds proofs, local typed `dict[K, V]` literals/comprehensions, and `f`-string format specs (`PyOS_double_to_string`).
- **Dispatcher, Cache Security & Telemetry (`Alpha.6`–`Alpha.20`):**
  - Replaced RDTSC with `CLOCK_MONOTONIC_COARSE` cache freshness checking (`hotloop/_fast_dispatch.c`), skipped redundant scalar type loops on fixed signatures, pruned unused `_fc_tp` / return-origin branches (`_make_tagged_call_block`, `ptr_ret_lines`), outlined cold C error setters, and enforced `flock`-guarded deterministic incremental staging (`__mojocache__/.stage_<module>/`) with `O_NOFOLLOW`/hardlink/FIFO/owner checks.
- **Verification & Safety Hardening:**
  - Expanded test suite from `416` (`v0.3.0a4`) to **`502` passing pytest tests** (`0` failed, `0` skipped), **`7,220/7,220`** canonical checks, **`34/34`** `numpy_vector` checks, **`25/25`** `M0-v3` reference checks (`15` default native, `20` forced native), **`15/15`** math exception parity checks, **`PYTHONMALLOC=debug -X dev`** `80,000`-call leak plateau (`+384 KB` mid-to-end RSS), and **`-fsanitize=address,undefined` (`46/46`) + LSan (`rc=0`)** clean passes.

---

## [0.3.0a4] / Mojo Hotloop v0.3.0-alpha.4 — 2026-11-29 — Experimental Developer Preview (Pre-Release)

> Public pre-release tag **`v0.3.0a4`** (Python distribution `mojo-hotloop==0.3.0a4`, GitHub title `Mojo Hotloop v0.3.0-alpha.4`) prepared on DCO-signed `v0.3.0/alpha.4-public-rc` from immutable local code checkpoint `checkpoint/v0.3.0-alpha.4` (`b0bd0c8`). Experimental developer preview; not production-certified.

### Added across `v0.3.0-alpha.1` → `v0.3.0a4` (`Mojo Hotloop v0.3.0-alpha.4`)
- **Packaging (`pyproject.toml`, `hotloop/__init__.py`):** Set Python PEP 440 prerelease version to `0.3.0a4` matching distinct public GitHub prerelease tag `v0.3.0a4` (`Mojo Hotloop v0.3.0-alpha.4`).
- **CPython Vectorcall & Watchers (`hotloop/_fast_dispatch.c`)**: CPython 3.12 C `vectorcall` dispatcher (`tp_weaklistoffset`, GC traverse/clear, descriptor method binding, 6-arg `PyCapsule` native ABI), safe `os.environ` dict lookup, CPython 3.12 function/dict watchers (`_guard_bdicts`), and guardless fast path when no helper/global guards exist.
- **PEP-3118 Buffers & Bounds Prover (`hotloop/_buffer.py`, `hotloop/_opt_analysis.py`)**: Safe 1D contiguous `numpy.ndarray`, `array.array`, and `memoryview` qualification (aligned 8-byte `float64`/`int64` elements) with live lease pinning and AVX2/SIMD reductions; bounded-int interval prover eliminating provably safe arithmetic/index checks on fast paths.
- **Strings, Slice-Lists & Byte-Stream Lowering**: UTF-8 byte-stream lowering (`_ByteSpan`, 256-bit AVX2 trigger skip, 256-byte inline stack `_ByteBuf` with lazy heap growth, `.rodata` `StaticTuple[UInt8]` lookup tables), UCS1/UCS2/UCS4 codepoint reads, two-pass slice-list `list[str]` C-API materialization (`chunks[0] is text`), `str.join()`, `stack_allocation` DP pools replacing `StaticTuple` >64-element write-drop cases, and `HOTLOOP_MIN_SEQ_LEN` qualification.
- **Control Flow, Intrinsics & Provenance (`hotloop/_provenance.py`, `hotloop/_return_origin.py`, `hotloop/ast_transpiler.py`)**:
  - Simultaneous tuple unpacking (`a, b = b, a + b`) with constant-folded tuple `LOAD_CONST`/`RETURN_CONST` `co_consts` provenance preservation.
  - `for` iteration over lists, strings, `enumerate()`, `zip()` (shortest-iterator & `zip(..., strict=True)` exhaustion checks with `break`-safe tracking), `continue`, and nested `break`.
  - `sum()`, `any()`, `all()`, and `min()`/`max()` (1-iterable & N-arg, `default=`, `key=` with builtin/`lambda`/user helper, empty `ValueError`, IEEE `-0.0`/`NaN` parity).
  - Typed list comprehensions (`for`/`if` clauses, multi-generator, lexical scope isolation).
- **Compilation Efficiency & Caching (`hotloop/ast_transpiler.py`, `hotloop/backends/mojo.py`)**:
  - Always-on `tree_shake_preamble` pruning unused helpers and `std.*` imports (`-29%` to `-40%` cold compile speedup on tested examples; `-9,081` generated lines removed across the 8 canonical examples).
  - Optional verified `hotloop_rt.mojoc` precompile cache (`HOTLOOP_PRECOMPILE=1`) keyed on compiler, ABI, toolchain, flags, and preamble SHA-256 with `verify_cache_directory`, `verify_cache_file`, `fcntl.flock`, corruption rebuilds, and automatic standalone fallback.
- **Corpus & Verification (`reference/m0-v2`, `tests/test_alpha4_unseen.py`)**: Preserve `reference/m0-v1` and introduce 25-function `reference/m0-v2` corpus (`M0-13`..`M0-15` promoted to `forced`/`strict` native); 416 passing pytest tests, 7,220 canonical app checks, 15/15 math parity, offline wheel/sdist & blocked-extension fallback, `PYTHONMALLOC=debug` teardown, and 8-thread RSS stress (`+0.38 MB`).

### Known Limitations
- Quant backtest (`~0.96–0.98x` vs Numba) retains checked `ZeroDivisionError` and `--fp-mode contract=off` IEEE parity; `pii_scrubber/empty` & `short` (`0.73–0.77x` vs C++ `-O3`) and `rag_chunker/small` (`~0.91–0.93x` vs C `-O3`) incur CPython vectorcall/guard/unboxing dispatch overhead.
- The legacy `examples/numpy_vector/verify.py` script (`exponential_decay_filter`) retains `30/34` forced-native fallback mismatches (`python_fallback_slower` on small contiguous `ndarray` inputs `< 64` without `force_native=True`, and `python_fallback_semantics` where contiguous `ndarray` returns `numpy.float64` scalar semantics rather than boxed Python `float`); it is disclosed separately rather than counted in the `7,220/7,220` canonical application suite.
- Unproven mutable containers, unsupported builtins/comprehensions, `dict`/`set`/arbitrary classes, and non-x86_64/non-3.12.16/Windows/macOS hosts fall back cleanly to Python (`HotloopFallbackWarning`).

---

## [0.2.1] — 2026-11-23 — Published Corrective Release (`tags/v0.2.1`, `db2afe1`)

- Reject pre-import replacement of referenced math functions/constants and Python intrinsics before entering native user code; keep correct Python fallback and strict refusal.
- Repair scalar, constant, argument and list-element return ownership through verified CPython code/default/helper context; reject unproven object sharing and decorated-helper policies.
- Qualify native execution only on GIL-enabled, 64-bit, little-endian Linux x86-64 CPython 3.12.16 with the reviewed Mojo 1.2.0 toolchain. Other environments use Python where installation/toolchain loading permits; strict calls reject unqualified entries.
- Verify compiler implementation, SDK files, build settings, source and runtime ABI in cache identity; verify full binary contents and pin the checked inode during loading. Rebuild older artifacts.
- Preserve checked bounds, loop evaluation order, integer overflow handling, separate floating-point rounding and observable fallback/strict behavior.
- Withdraw native ndarray/typed-buffer borrowing, mutation/shared-container paths and other unproven native cases. Exact builtin lists use validated private copies. Python fallback is correct execution, not native acceleration.
- Route bounded/keyword prefix-suffix comparisons to Python after Unicode parity failures were independently reproduced; unbounded prefix/suffix native support remains. Reject unsupported variadic signatures through observable semantic fallback before application effects.
- Preserve the published offline CLI syntax/dry-run flags and unbounded string prefix/suffix support. The historical NumPy example remains available with its old native-route expectations disclosed.
- Existing matched measurements show useful PII/PDF/positive-tick backtesting acceleration on qualifying sizes; tiny calls and fallback-heavy workloads can lose. Historical maximum speedups are not current claims.
- Enforce CPython `ValueError`/`OverflowError` parity for qualified unary `math.sin`, `math.cos`, `math.sqrt`, `math.log`, `math.exp`, and binary `math.atan2` alongside `math.isnan`/`math.isinf` using numeric-only (`int`/`float`/`bool`) overloaded operand checks (`_math_operand`); non-numeric strings, `math.floor`/`math.ceil`, NumPy scalars, and aliased imports use Python fallback or strict refusal.
- Enforce CPython exact `IndexError` messages for proven list reads (`list index out of range`) and plain stores (`list assignment index out of range`) plus RHS-before-index evaluation order on plain list element assignment (`a11c9de`).
- Disclosed known performance regressions: forced/strict boxed-list `geo_distance` at 10,000 waypoints slowed down by `+12.9%` to `+33.5%` (forced) and `+19.2%` to `+24.0%` (strict) in paired 5-process validation; tiny native calls incur FFI/provenance validation overhead vs pure Python.
- Integrated Pre-M0 documentation/benchmark disclosures and M0 GitHub-native CI configuration (`ubuntu-24.04` x64, CPython `3.12.16`, Mojo `1.2.0`) plus the frozen 25-function reference corpus (`reference/m0-v1/manifest.json`) without bundling external SDK binaries or enabling experimental Phase F.2 buffers/SIMD.
- The original frozen `v0.2.0` suite retains `11` documented failures (`75 passed / 11 failed`: 9 native-route withdrawals and 2 obsolete assertions), separately from the current `380`-test corrective integration suite and `129` frozen security checks. See `docs/V0_2_1_FINAL_LOCAL_INTEGRATION.md` for exact source commits, package hashes, and pending owner DCO/licensing actions.

## [0.2.0] — 2026-11-17 — Developer Preview

### Summary

Second developer preview release introducing five general AST-level optimization passes, syntax expansions, sub-process environment isolation, diagnostic introspection, and expanded generalization testing across 77 unseen functions.

### Added

**Compiler Optimization Passes**
- **Bounds-Check Elimination**: Proven in-bounds loop index operations skip redundant runtime range assertions.
- **Loop-Invariant Expression Hoisting**: Automatically identifies and hoists loop-invariant subexpressions outside critical loops (`_collect_and_hoist_invariants`).
- **String Buffer Pre-allocation**: Pre-allocates native string capacity (`reserve_bytes`) to prevent geometric reallocations during string building.
- **Fast Codepoint & Ordinal Access**: Direct byte indexing for ASCII strings and cached codepoints for multi-byte Unicode via `_PyStr`.
- **Dispatch Qualifier Caching & Smart Fallback**: Input types and shapes are cached in `_DISPATCH_QUALIFIER_CACHE` to eliminate per-call qualification overhead. Automatically routes Python collection returns to fallback to avoid FFI object-boxing slowdowns.

**Syntax & Language Support**
- Supported `break` statements inside loops with proper scope and invariant preservation.
- Supported negative indexing on string operations (`s[-i]`).
- Added zero-copy integer offset API for document chunking (`chunk_document_offsets`).

**Diagnostics & Observability**
- Added public `inspect_dispatch(fn)` API exposing backend selection, native call counts, fallback call counts, and qualification telemetry.

**Testing & Verification**
- Added 10-test optimization safety stress suite (`tests/test_optimization_safety_e8.py`).
- Added 77 unseen-function generalization suite (52 in Phase E.6 + 25 in Phase E.8 holdout) with 100% mathematical parity.
- Reproduced 7,220 checks across all 7 canonical business domains with zero mismatches.

### Fixed

- **Subprocess Environment Isolation**: Prevented Mojo 1.2.0 C-runtime initialization from contaminating `PYTHONEXECUTABLE` during `dlopen`, ensuring child processes and virtualenv tools execute cleanly without `ModuleNotFoundError`.
- **Pytest Isolation**: All 86 project tests now run together reliably in a single standard `pytest` invocation.

---

## [0.1.0] — 2026-11-15 — Developer Preview

### Summary

First public release of mojo-hotloop. This is a **Developer Preview** release
intended for early adopters, researchers, and open-source contributors.
The API, CLI, and binary format may change before v1.0.0.

### Added

**Core Decorator**
- `@hotloop` decorator with zero-boilerplate, transparent fallback to Python
- `HotloopError`, `HotloopNativeExecutionError`, `HotloopFallbackWarning` exception hierarchy
- `strict=True` mode: raises `HotloopNativeExecutionError` if native binary missing or stale
- `force_native=True` mode: bypasses performance qualification heuristics
- `cache_check` policy control: `runtime` (default, 20 ms throttle), `import`, `always`, `off`
- Content-addressed SHA-256 manifest cache (`__mojocache__/`) with stale-binary detection
- Thread-safe concurrent call dispatch (`threading.Lock` protecting module cache and fallback warnings)
- Keyword and default argument binding via `inspect.signature` when needed
- ELF header validation (`\x7fELF`) before `dlopen` to handle corrupted shared binaries safely

**AST Transpiler** (`hotloop/ast_transpiler.py`)
- Deterministic, offline, zero-network transpilation (`0.1.0-ast`) of annotated Python to Mojo 1.2.0
- Supported types: `int`, `float`, `bool`, `str`, `list[int]`, `list[float]`, `list[str]`, `list[bool]`, plus automatic zero-copy C-pointer dispatch for 1-D C-contiguous `float64`/`int64` `numpy.ndarray` inputs
- Supported control flow: `for` (range/range2/range3), `while`, `if/elif/else` (lexical scoping), `return`, augmented assignment
- Supported operations: arithmetic (`+`, `-`, `*`, `/`, `//`, `%`, `**`), comparisons (including chained comparisons `a < b < c`), boolean (`and`, `or`, `not`), truthiness
- Supported builtins: `len()`, `range()`, `ord()`, `chr()`, `abs()` (with `INT64_MIN` guard), `min()`, `max()`, `bool()`, `str()`, `int()`, `float()`
- Supported stdlib: `math.sin`, `math.cos`, `math.sqrt`, `math.atan2`, `math.pi`, `math.e`, `math.log`, `math.exp`, `math.floor`, `math.ceil`
- Supported patterns: positive & negative indexing (`IndexError` parity), `.append()`, `.clear()`, string `+=` accumulation, zero-alloc `out += s[i]`, `_PyStr` ASCII fast-path & string slicing (`s[a:b]`, `s[a:b:step]`), `Codepoint` local inference
- Checked 64-bit integer arithmetic with overflow detection and arbitrary-precision Python fallback
- Python-parity `ZeroDivisionError`, `IndexError`, and `ValueError` signaling across the FFI boundary
- Isolated wrapper symbol naming (`_pywrap_<fn>`) and rejection of Mojo reserved keywords in parameter/variable names

**Mojo Backend** (`hotloop/backends/mojo.py`)
- Mojo 1.2.0 shared-library compilation via `mojo build --emit shared-lib -O3` with atomic temp-file writes
- Toolchain resolution via `MOJO_BIN`, `sys.executable` bin dir, `PATH`, and `~/.modular/bin/mojo`
- Zero third-party runtime dependencies (`dependencies = []`, fully offline)
- Build manifest JSON written atomically alongside `.so` (includes `so_sha256`)

**CLI** (`hotloop build`)
- `hotloop build <file.py> [--engine=ast|auto] [--no-verify]` (`--engine=gemini` explicitly rejected as offline-only)
- Runs `verify.py` automatically if present in the same directory

**Verified Use Cases (7/7, 7,220 total tests, 0 mismatches)**
- Quantitative Backtest: 1,117 tests, 82.39x speedup over Python (`1.14x` vs Numba)
- AR Spatial 3D Ray (`ndarray`): 1,010 tests, up to 40.60x at 10k vertices (`16.81x` vs NumPy)
- Geo Distance (`ndarray`): 1,014 tests, up to 8.56x at 10k waypoints
- PDF Text Cleaner: 1,020 tests, 6.16x–7.32x speedup (`2.94x–3.08x` vs Regex)
- PII Scrubber: 1,019 tests, 3.22x–7.49x speedup (`1.27x–2.51x` vs Regex)
- OCR Fuzzy Matcher: 1,020 tests, 3.62x–6.34x speedup (`list[str]` auto-fallback verified; forced native tested)
- RAG Document Chunker: 1,020 tests (safe Python fallback on `list[str]` return; forced native tested)

### Known Limitations

- `numpy` fast path requires read-only 1-D C-contiguous `float64`/`int64` `ndarray`; multi-dimensional, strided, or wrong-dtype arrays fall back safely
- `dict`, `set`, `tuple`, list slicing (`xs[1:3]`), `break`/`continue`, `try`/`except`, `lambda`, list comprehensions, `*args`/`**kwargs` are not supported and raise `ASTTranspileError`
- Tiny inputs (~100 elements) or `list[str]` return values can be slower than Python due to C-ABI overhead
- Linux / WSL2 and Mojo 1.2.0 only
- Mojo reserved keywords (`fn`, `var`, `struct`, etc.) as parameter or variable names raise `ASTTranspileError`

### Security

- 100% offline execution; zero API keys or runtime external dependencies
- `subprocess` calls use list-form arguments only (no `shell=True`)
- No `eval()` or `exec()` on user data
- ELF header check prior to `dlopen` and atomic writes for generated artifacts & cache manifests

---

## [Unreleased]

See `ROADMAP.md` for planned milestones.
