# Mojo Hotloop

**Keep your Python. Accelerate with Mojo.**

> **Experimental Prerelease — Developer Evaluation Only (`v0.3.0a70`, Not Production-Ready)**
>
> Consolidates cumulative development from [`v0.3.0a58`](RELEASE_NOTES_v0.3.0-alpha.58.md) through Alpha.70. Protected `main` remains on `v0.2.1`. Independent external developer validation (M1) is **OPEN**.

---

## Project Overview

1. **What is Mojo Hotloop?** An offline ahead-of-time Python acceleration compiler that translates `@hotloop`-decorated typed Python functions into native Mojo shared libraries, caches verified artifacts with SHA-256 build-context manifests, and dispatches calls through a CPython C extension (`_fast_dispatch.c`).
2. **What problem does it address?** CPU-bound Python loops often require rewriting into C, Cython, or manual Mojo FFI bindings (`PythonModuleBuilder`, manual unboxing, pointer safety). Hotloop automates translation, qualification, caching, and fallback for supported Python subsets.
3. **Who may benefit?** Python developers running numeric reductions, NumPy array loops, rolling/sliding windows, dictionary grouping/lookups, comprehension reductions, edit-distance matching, or multilingual UTF-8 text scanning on Linux x86-64.
4. **How does it work?** Hotloop analyzes Python ASTs (its own analysis, Pass IR, cost model, and algorithmic transformations), emits native Mojo source, invokes your separately installed `mojo==1.2.0` compiler (`-O3 --fp-mode contract=off`) to build a shared library, verifies SHA-256 manifests at load time, and falls back to the original Python function when inputs, overflow checks, or unsupported constructs cannot be preserved natively.
5. **What can you try in a few minutes?** Install alongside Mojo 1.2.0, run `hotloop doctor`, run static `hotloop eval your_file.py --json` (no code execution), then run `hotloop eval your_file.py --run --iters 40 --json` on trusted code — see [docs/QUICKSTART.md](docs/QUICKSTART.md).
6. **Where may it be unsuitable?** Code relying on arbitrary Python dynamism (`yield`, `async def`, nested classes, `eval`/`exec`, arbitrary `try/except`, mutating aliased `dict`/`set` parameters), sub-100 ns tiny functions dominated by call-boundary safety checks, or platforms outside Linux x86-64 / CPython 3.12 / Mojo 1.2.0.

**Hotloop vs. upstream Mojo:** Upstream `mojo` provides the LLVM/MLIR compiler, native SIMD/vector code generation, and runtime libraries (`libKGENCompilerRTShared.so`, `libMSupportGlobals.so`, `libAsyncRTRuntimeGlobals.so`). Mojo Hotloop provides the Python AST transpiler, Pass IR planner, algorithmic rewrites, cost-based admission/fallback, CPython C-API direct unboxing/dispatch (`_fast_dispatch.c`), incremental per-function shard caching, and developer CLI diagnostics (`doctor`, `analyze`, `explain`, `eval`).

---

## Experimental Prerelease Status

- **Package version:** `0.3.0a70` (Apache-2.0, zero telemetry, offline build/evaluation).
- **Previous public prerelease:** `v0.3.0a58` (see [docs/CHANGELOG_A58_TO_A70.md](docs/CHANGELOG_A58_TO_A70.md) for cumulative changes since Alpha.58).
- **Milestone status:** M0 technical reference foundation preserved; **M1 independent developer validation OPEN**; not recommended for production or commercial SLA deployments.

---

## Developer Benefits

- Minimal source edits (add `@hotloop` and type annotations on hot functions).
- Automatic complexity reductions and loop/allocation fusion rather than literal line-by-line transpilation.
- Safe CPython fallback on type subclasses, integer overflow, aliasing/mutation, `KeyError`/`IndexError`, and unsupported syntax.
- Local-only static inspection (`hotloop analyze`, `hotloop eval`) that never executes user code unless `--run` is explicitly passed.
- Per-function incremental rebuilds with content-addressed caching and `flock` concurrency protection.

---

## Installation Requirements

| Category | Requirement |
|---|---|
| Operating system | Linux x86-64 (`Ubuntu 24.04 LTS`, `glibc 2.39`, native Linux or **WSL2**; native Windows, macOS, and ARM64 are **not validated**) |
| Python runtime | GIL-enabled **CPython 3.12** (tested on `3.12.16`) |
| Compilation toolchain | **Mojo 1.2.0 (`2016d0cd`)** installed separately (not bundled), plus `gcc`/`g++` for building the CPython `_fast_dispatch` extension |
| Native runtime dependencies | Generated `.so` artifacts dynamically link `libKGENCompilerRTShared.so`, `libMSupportGlobals.so`, and `libAsyncRTRuntimeGlobals.so` from your local Mojo runtime (plus `libc.so.6`, `libm.so.6`, `libstdc++.so.6`, `libgcc_s.so.1`) — standalone distribution without Mojo runtime libraries is **not** supported |
| Optional dependencies | `numpy` (enables `ndarray` `float64`/`int64` specialization) |
| Pure Python fallback | If no compiled `.so` or Mojo toolchain is present, `@hotloop` functions fall back to their original Python implementation (emitting `HotloopFallbackWarning`) |

```bash
# Install from built wheel or source checkout inside a Python 3.12 venv with Mojo 1.2.0 available
python3.12 -m venv .venv && source .venv/bin/activate
pip install --no-build-isolation .
hotloop doctor
```

If `mojo` is missing, `hotloop doctor` reports the missing toolchain and `hotloop build` exits with a diagnostic explaining that a local Mojo 1.2.0 compiler is required.

---

## Minimal Working Example

```python
from hotloop import hotloop

@hotloop(force_native=True)
def sum_sq_above(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

HOTLOOP_EVAL_CASES = {
    "sum_sq_above": [[(i * 19 + 7) % 103 - 51 for i in range(400)], 0],
}
```

```bash
hotloop analyze example.py
hotloop eval example.py --json
hotloop eval example.py --run --iters 40 --json   # executes trusted code in a temp directory
hotloop explain example.py
```

Four complete examples (numerical, text/document, dictionary grouping, and fallback) are in [docs/QUICKSTART.md](docs/QUICKSTART.md).

---

## Supported Python Patterns

- **Numeric & loops:** typed `int`, `float`, `bool`, `range`, `while`, conditionals, math intrinsics, scalar reductions, multi-output numeric loops, and bit-parallel DP loops.
- **Collections:** read-only `list[int]`, `list[float]`, `list[str]`, read-only `dict[int|str, int|float]`, `set[int|str]`, plus qualified dict/list/tuple returns (`dict[int|str, int|float]`, `tuple[dict[...], ...]`, `tuple[list[float], list[float]]`, 3-stat `tuple[float, float, float]`).
- **NumPy specialization:** contiguous and qualified strided `float64`/`int64` `ndarray` inputs (ownership, dtype, and stride verified at runtime).
- **Text & Unicode:** ASCII/UTF-8 scanning, character counting, substring search (AVX2 first+last filter with `memmem` fallback up to 64 KB), and edit-distance matching (`<= 64` chars Myers bit-parallel).
- Full syntax reference: [docs/SUPPORTED_SYNTAX.md](docs/SUPPORTED_SYNTAX.md).

---

## Automatic Algorithm Optimization

Representative generalized compiler passes (selected via AST analysis and Pass IR cost modeling, never benchmark names):

- **Complexity reductions:** membership hoisting (`O(N·M) → O(N+M)`), sliding-window sum/count/extrema (`O(N·W) → O(N)`), prefix sum/count (`O(N²) → O(N)`), closed-form arithmetic loops (`O(N) → O(1)`), and Myers bit-parallel edit distance (`<= 64` chars).
- **Allocation & loop fusion:** comprehension-reduction fusion (`sum`/`len`/`min`/`max`/`any`/`all`/`set`/`math.prod`), producer-consumer loop fusion, consecutive-loop fusion, and single-pass grouped aggregations (`int`/`str` keys, `int`/`float` values: `sum`/`sub`/`count`/`min`/`max`).
- **SIMD & direct memory layout:** zero-safe CPython 3.12 `lv_tag <= 11` 4-way PyList scan with portable Mojo `SIMD[DType.int64, 4]`, direct `list[float]` scanning, and branchless 32B UTF-8 validation.
- **Evidence-driven restraint:** passes that regress real `_fc_` codegen are disabled (e.g., `a69_u32_lcg`, `a69_inv_scaled_thr`, and `a69_bool_licm` are disabled in Alpha.70 after `objdump` + interleaved benchmarks proved regressions).

---

## Python Collection Support

- Direct CPython `PyList` scanning for exact `int`/`float` lists with exact-type guards (`bool` and subclasses fall back to Python).
- Read-only `dict` and `set` parameters select between borrowed C-API lookups (zero heap alloc for small query counts) and recoverable open-addressing/dense native snapshots (large lookup loops).
- Single-pass grouped dictionary construction and filtered/affine `zip` dictionary comprehensions (`dict[int, int]`, `dict[int, float]`, `dict[str, int]`, `dict[str, float]`) with `Int128` overflow fallback.

---

## Numerical and Text-Processing Support

- Compiled with `-O3 --fp-mode contract=off` to avoid FMA contraction discrepancies relative to IEEE-754 operations.
- Explicit integer-overflow detection falls back cleanly to arbitrary-precision Python `int`.
- UTF-8 cursor search, multilingual counting, and Unicode-safe substring scanning retain runtime `HOTLOOP_NO_AVX2=1` scalar parity.

---

## Incremental Compilation

Hotloop caches precompiled runtime shards (`rt_mojoc`) and per-function shared-library shards keyed by source hash, helper dependencies, compiler version, Python ABI, and build flags with `flock` locking and recovery for corrupt manifests or truncated `.so` files.

On the reference WSL2 laptop (`inc12`): cold no-`mojoc` `4.44s`, precompiled runtime fresh module `3.67s` p50, unchanged check `9.81 ms` p50, single-function edit `1.93s` p50.

---

## Experimental Multicore Execution

Opt-in experimental worker pool (`hotloop._parallel`) for large batch workloads (`par_sum_sq_f64`, `par_count_byte_batch`):

- Off by default; adaptive fallback keeps small batches inline (`32×3KB`: `0.98×` vs single-worker).
- Large batch `64×64KB` achieved `2.409×` speedup at 4 workers (reference WSL2 laptop).
- Pool lifecycle tested with `fork` safety and ThreadSanitizer (`TSAN RC: 0`); finite testing does not prove universal thread safety.

---

## Developer Diagnostics

- `hotloop doctor [--json]` — checks Python ABI, `_fast_dispatch` C extension, AVX2 status, Mojo version, and read-only `storage_and_cache` summary.
- `hotloop analyze <file.py>` — static AST eligibility, candidate optimizations, and blockers (never executes user code).
- `hotloop explain <file.py> [--json]` — per-function native qualification, fallback reasons, and active compiler mode tags.
- `hotloop eval <file.py> [--json]` — static-only local report (never executes user code). Pass `--run --iters 40` **only on trusted code** to compile in a temp directory, verify parity, and measure p50/p95 + break-even calls.
- `hotloop.why(fn)` / `fn._last_backend` — runtime backend provenance and fallback reason.

---

## Benchmark Reproduction

Full methodology, absolute timings, confidence intervals, and caveats: [docs/BENCHMARKS_v0.3.0-alpha.70.md](docs/BENCHMARKS_v0.3.0-alpha.70.md) and machine-readable [benchmarks/evidence/v0.3.0a70_summary.json](benchmarks/evidence/v0.3.0a70_summary.json).

- **20-case canonical scorecard:** `20/20` raw median wins vs CPython, `20/20` vs Codon pyext, `19/20` vs Codon JIT, `18/20` vs strongest tested Python-facing alternative.
- **Cython 3.3.2 20-workload interleaved ABAB:** `18/20` raw median wins, `16/20` CI95-supported wins (`c09_list_processing` raw `1.111×`, CI `[0.986, 1.198]` crosses parity — not statistically established).
- **Equivalent-output local HTTP/ASGI (`uvicorn`+`starlette`+`aiohttp`, `c=8`, SHA-256 parity across all 3 engines):** `mixed` `1,446.1 rps` (Hotloop) vs `398.4` (CPython) vs `879.2` (equivalent regex); `large` `1,213.5` vs `58.6` vs `275.2`.

```bash
python examples/quant_backtest/verify.py
python examples/rag_chunker/verify.py
python tools/bench_mojo_ecosystem.py
```

---

## Known Limitations

- **Linux x86-64 / GIL CPython 3.12 / Mojo 1.2.0 only** (no native Windows, macOS, ARM64, or free-threaded Python validation).
- **M1 independent external developer validation is OPEN.**
- **Direct Mojo-ecosystem tools** (`MojoJojo`, `MojoSub`, `Py2Mojo`, `Py2Many`) were not installed locally (`NOT_EXECUTED`).
- **Remaining competitive gaps:** `quant_backtest/ticks_100k` trails `codon_jit` (`614.76` vs `474.85 µs` under load; isolated 4-block reconciliation `473.28` vs `445.20 µs`); `pii_scrubber/empty` (`0.064` vs `cpp_O3` `0.053 µs`) and `c08_small_dispatch` (`0.132` vs Cython `0.098 µs` under load) reflect retained live `rdtsc` staleness checks in `_fast_dispatch.c`.
- **Single-host thermal variance:** measurements come from one WSL2 laptop (1.8 GHz under sustained load); several historical paired CIs remain `INCONCLUSIVE`.
- **Direct `PyLongObject` layout dependency:** CPython 3.12 `lv_tag` direct PyList scanning is guarded by exact `ob_type` checks and targets CPython 3.12 layout.
- **No standalone runtime-free deployment:** generated `.so` libraries require Mojo runtime shared libraries on the host.
- **Stress/sanitizer scope:** `1,231,000` cumulative stress calls, ASan/UBSan/LSan, and TSan do not prove universal leak freedom or thread safety.

---

## Contributing and Issue Reporting

Help evaluate **M1** with zero telemetry and no proprietary code sharing: see [docs/M1_EVALUATION_KIT.md](docs/M1_EVALUATION_KIT.md) and `.github/ISSUE_TEMPLATE/external_evaluation.md`.

For bugs, regressions, or unsupported syntax, use `.github/ISSUE_TEMPLATE/{fallback_or_wrong_result,unsupported_pattern,compiler_bug,native_crash,performance_regression,installation_failure}.md`.

---

## License and Acknowledgments

Licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party notices: [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md).

Mojo Hotloop is an independent open-source project and is not affiliated with, sponsored by, or endorsed by Modular, Inc. MAX and Mojo are trademarks of Modular, Inc., referenced solely to identify the external toolchain.
