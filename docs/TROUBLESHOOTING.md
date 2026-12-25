# Troubleshooting & Diagnostics Guide

Mojo Hotloop guarantees safe Python-equivalent behavior: whenever native execution cannot be compiled, qualified, or proven profitable, it falls back cleanly to the original Python function (or raises `HotloopNativeExecutionError` under `@hotloop(strict=True)`).

## Quick CLI & Runtime Diagnostics

- `hotloop doctor` (`--json`, `--strict`): Verifies OS/architecture, GIL-enabled CPython 3.12 ABI, C `_fast_dispatch` extension, AVX2/`libmvec` readiness, Mojo compiler version, NumPy availability, and active environment overrides.
- `hotloop explain <file.py>` (`--json`, `--strict`): Checks every `@hotloop` function in a file independently and reports whether each qualifies cleanly (`NATIVE_QUALIFIED`), requires Python semantic fallback (`SEMANTIC_FALLBACK`), or uses unsupported syntax (`UNSUPPORTED_SYNTAX`) with actionable suggestions.
- `hotloop.explain_fallback(fn)` / `hotloop.why(fn)`: Inspects live per-function dispatch status, normalized `reason_code`, and actionable resolution hints in Python.

---

## Diagnostic Categories

| Situation | Observed Backend (`fn._last_backend`) | Diagnostic / Resolution |
|---|---|---|
| **Unsupported syntax** | `python_fallback` | `hotloop check file.py` reports `ASTTranspileError: ...`. Check [SUPPORTED_SYNTAX.md](SUPPORTED_SYNTAX.md) or rewrite using supported typed constructs. |
| **Unsafe semantics / provenance** | `python_fallback_semantics` | Emits `HotloopFallbackWarning: <fn>: <reason>` (e.g. unproven mutable container aliasing or return provenance). Keep pure Python or avoid escaping mutable aliases. |
| **Missing Mojo toolchain** | `python_fallback` | `mojo` CLI not found in `.venv`, `MOJO_BIN`, or `PATH`. Pure-Python fallback still works identically; install `mojo==1.2.0` on Linux x86-64 / WSL2 to build `.so` artifacts. |
| **Native build failure** | `python_fallback` | `hotloop build file.py` reports compiler diagnostics from `mojo build`. Inspect syntax/type annotations or build in a writable user-owned directory. |
| **Unsupported buffer layout** | `python_fallback_incompatible_layout` | Non-contiguous multi-dimensional arrays, broadcast `stride == 0` views, non-native endianness, or unsupported dtypes emit `HotloopFallbackWarning` (`Incompatible buffer or mixed container layout`). Use contiguous or 1D strided native-endian `float64`/`int64` `ndarray`/`array.array`/`memoryview`. |
| **Unprofitable execution** | `python_fallback_slower` | Small collections or C-builtin-dominated functions (e.g., short `sorted()`/`slice+sum` on Python `list`) emit `HotloopFallbackWarning` suggesting `force_native=True` (or `ndarray`/`array.array`). `HOTLOOP_STRICT_PERF=1` rejects this as `HotloopNativeExecutionError`. |
| **Cache invalidation / stale binary** | `python_fallback_stale_cache` | Source code, Mojo/CPython version, or ABI changed since `fast.so` was built, or `__mojocache__` / manifest failed integrity checks. Re-run `hotloop build <file.py>`. |
| **Strict-mode rejection** | `native_error` | `@hotloop(strict=True)` (or `HOTLOOP_STRICT=1`) raises `HotloopNativeExecutionError` for any fallback condition (`lone surrogate`, `integer overflow`, `incompatible layout`, missing binary, or unproven semantics). |

---

## Environment Overrides

- `HOTLOOP_STRICT=1`: Treat any fallback condition as `HotloopNativeExecutionError`.
- `HOTLOOP_FORCE_NATIVE=1`: Bypass default profitability thresholds (never bypasses safety, ownership, ABI, or platform checks).
- `HOTLOOP_STRICT_PERF=1`: Raise `HotloopNativeExecutionError` if a workload is routed to `python_fallback_slower`.
- `HOTLOOP_NO_AVX2=1`: Force scalar native path (`avx2_status() -> (..., 0)`) instead of AVX2/`libmvec`.
- `HOTLOOP_NO_RDTSC=1`: Disable invariant-TSC cache staleness fast-check and use `CLOCK_MONOTONIC_COARSE`.
- `HOTLOOP_NO_FAST_DISPATCH=1`: Bypass the C `_fast_dispatch` extension and route `@hotloop` wrappers through the Python `_pywrap_*` dispatch path (evaluated at wrapper creation / decorator initialization time; existing wrappers are unaffected).
- `HOTLOOP_CACHE_CHECK=always|runtime|import`: Configure runtime source-staleness check cadence.

---

## Platform Notes (Linux x86-64 vs WSL2 vs Windows/macOS)

- **Qualified:** Native compilation and execution are tested on **Linux x86-64, little-endian, GIL-enabled CPython 3.12.16 (`PyLong` 30-bit digits) with Mojo 1.2.0 (`2016d0cd`)**, including Ubuntu 24.04 LTS natively and under **Windows WSL2 (Ubuntu Linux VM)**.
- **Unqualified:** Native Windows (outside WSL2), macOS, ARM64, free-threaded CPython (`3.13t+`), and unverified Python patch versions do not execute compiled native binaries and fall back cleanly to Python.

---

## Diagnostic Tools (`hotloop doctor` & `hotloop explain` & `explain_fallback`)

- `hotloop doctor --json`: Inspects Linux/WSL2 qualification, Python 3.12 GIL status, C `_fast_dispatch` availability, AVX2/`libmvec` slots, and Mojo `1.2.x` toolchain readiness (`READY`, `MOJO_VERSION_MISMATCH`, `PYTHON_FALLBACK_ONLY`, `UNSUPPORTED_PLATFORM`).
- `hotloop explain <file.py> [--json] [--strict]`: Static dry-run per `@hotloop` function distinguishing `NATIVE_QUALIFIED` (with detected `SIMD/buffer-ptr` / `UTF-8 byte-stream` / profitability notes), `SEMANTIC_FALLBACK` (provenance, mutable alias, or unqualified math such as `math.ceil` or `math.isqrt(float)`), and `UNSUPPORTED_SYNTAX`.
- `hotloop.explain_fallback(fn)` (alias `hotloop.why(fn)`): Reports live dispatch state (`reason_code`: `native`, `uncalled`, `unbuilt`, `stale_cache`, `unprofitable`, `incompatible_layout`, `integer_overflow`, `semantics`, `dynamic_source`) alongside `summary` and `actionable_hint`.
