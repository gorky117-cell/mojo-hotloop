# Changelog

All notable changes to mojo-hotloop are documented in this file.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/).

---

## 0.3.0 — Performance & native dispatch release candidate (local)

- Add CPython 3.12 C `vectorcall` dispatcher (`hotloop/_fast_dispatch.c`) with `tp_weaklistoffset`, GC traverse/clear, descriptor method binding, and a 6-argument `PyCapsule` native ABI.
- Replace private `os.environ._data` access with safe CPython `os.environ` dict lookup so runtime `HOTLOOP_STRICT`, `HOTLOOP_FORCE_NATIVE`, and `HOTLOOP_STRICT_PERF` changes take effect immediately without stale caching.
- Enable safe PEP-3118 1D contiguous native buffer qualification (`numpy.ndarray`, `array.array`, `memoryview` for aligned native 8-byte float/int buffers) with live lease/pinning, inequality/stride checks, and SIMD/AVX2 reductions.
- Add UTF-8 byte-stream lowering (`_ByteSpan`, 256-bit AVX2 trigger skip, 128-byte stack `_ByteBuf` with lazy heap growth, `.rodata` `StaticTuple[UInt8]` lookup tables), bounds-proof propagation across negated exiting guards, and ASAP lifetime fixes.
- Add safe preallocated two-pass `list[str]` slice-list return lowering (`stack_allocation` `(start, end)` pairs + single `PyList_New(cnt)` / `PyUnicode_Substring` / `PyList_SetItem` with `MemoryError` cleanup) preserving exact `chunks[0] is text` identity and surrogate safety.
- Replace `StaticTuple` >64-element DP storage (which triggered a Mojo 1.2 silent write-drop bug for `>= 128` elements) with pointer-swapped `stack_allocation` DP row pools.
- Preserve frozen `reference/m0-v1` as the `v0.2.1` historical corpus and introduce `reference/m0-v2` (25-function `v0.3.0` corpus promoting `M0-13`..`M0-15` buffer workloads to `forced`/`strict` native).

---

## 0.2.1 — Corrective release candidate (unpublished)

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
