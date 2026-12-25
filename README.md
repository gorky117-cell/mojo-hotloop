# Mojo Hotloop

**Keep your Python. Accelerate with Mojo.**

> **Experimental Prerelease — Developer Evaluation Only (Not Production-Ready)**
>
> Public prerelease: **`v0.3.0a58`** (`release/v0.3.0a58-public-clean`), consolidating cumulative engineering progress since [`v0.3.0a44`](RELEASE_NOTES_v0.3.0-alpha.44.md). Protected `main` intentionally remains on `v0.2.1`. Independent external developer evaluation is **not yet complete**.

Mojo Hotloop is an **offline Python acceleration compiler** powered by Mojo for supported typed Python functions.

- **What does it do?** Ahead-of-time translates `@hotloop`-decorated Python functions into native Mojo shared libraries, applies qualifying AST optimizations automatically, and falls back to CPython when native execution is unproven, incompatible, or unprofitable.
- **Why might you use it?** To speed up CPU-bound Python loops without writing C, Cython, or manual Mojo FFI bindings (`PythonModuleBuilder`, raw pointers, or manual unboxing).
- **Which workloads benefit?** Numeric reductions and array loops (including NumPy `ndarray` `float64`/`int64`), rolling/sliding windows, prefix sums/counts, repeated membership or repeated-index loops, comprehension reductions, read-only `dict`/`set` lookups, fuzzy edit distance, and multilingual Unicode scanning/search.
- **How much existing Python code must change?** Usually just adding `@hotloop` and type annotations on supported functions (unsupported patterns remain in CPython automatically).
- **How do you install it?** One wheel/source install alongside an externally installed `mojo==1.2.0` toolchain (see [Quick Start](#quick-start)).
- **How do you verify native execution?** Check `fn._last_backend` (`"native"` vs fallback reason), call `hotloop.why(fn)`, or inspect before building with `hotloop explain your_file.py`.
- **What are the current limitations?** Linux x86-64 + GIL-enabled CPython 3.12 + Mojo 1.2.0 only; restricted Python syntax; read-only (non-mutated, non-escaping) `dict`/`set` parameters only; cold `mojo build` takes several seconds; small empty-input calls still carry CPython boundary overhead; not yet externally validated by independent developers.

---

## Core Capabilities

- **Automatic optimization of qualifying Python loops** — loop-invariant `len()`, reductions, string queries, consecutive-loop fusion, and shared-predicate fusion.
- **Automatic algorithmic complexity reduction** — membership hoisting (`O(N·M) → O(N+M)`), sliding-window sum/count/extrema (`O(N·W) → O(N)`), prefix sum/count (`O(N²) → O(N)`), closed-form arithmetic loops (`O(N) → O(1)`), and bit-parallel Myers edit distance (`<= 64` chars).
- **Runtime NumPy specialization** — automatic dual specialization for contiguous and qualified strided `float64`/`int64` `ndarray` inputs with ownership/stride checks.
- **Read-only `dict` and `set` support** — `dict[int, int]`, `dict[str, int]`, `dict[int, float]`, `set[int]`, and `set[str]` parameters.
- **Automatic lookup strategy selection** — cost-model selection between borrowed CPython C-API lookups (zero heap allocations for small query counts) and native snapshots (large lookup loops).
- **Rolling-window optimization** — monotonic-deque rolling min/max/extrema and incremental rolling sums and counts.
- **Reduced intermediate materialization** — producer-consumer and comprehension-reduction fusion (`sum`, `len`, `min`, `max`, `any`, `all`, `set`, `math.prod`).
- **Multilingual text processing** — UTF-8 cursor search and AVX2 first+last substring filtering up to 64 KB with worst-case `O(N)` `memmem` bailout.
- **Safe Python fallback** — exact CPython parity on subclasses, overflow, `KeyError`, `IndexError`, aliasing, mutation, and unsupported syntax; 100% offline with zero telemetry.

For compiler internals, see [docs/SUPPORTED_SYNTAX.md](docs/SUPPORTED_SYNTAX.md), [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md), and [RELEASE_NOTES_v0.3.0-alpha.58.md](RELEASE_NOTES_v0.3.0-alpha.58.md).

---

## Requirements

| Component | Qualified Version |
|---|---|
| OS / Architecture | Linux x86-64 (`Ubuntu 24.04 LTS`, `glibc 2.39`, native Linux or **WSL2**; native Windows is not supported) |
| Python | GIL-enabled **CPython 3.12** (tested on `3.12.16`) |
| External Mojo Toolchain | **Mojo 1.2.0 (`2016d0cd`)** installed separately (not bundled) |
| Optional | `numpy` (for `ndarray` specialization) |

If Mojo is absent, Hotloop still imports cleanly and executes decorated functions using their original Python implementation.

---

## Quick Start

```bash
python3.12 -m venv .venv
. .venv/bin/activate

# 1. Install the required external Mojo toolchain separately:
python -m pip install mojo==1.2.0

# 2. Install Mojo Hotloop from the release wheel:
python -m pip install --no-index --no-deps mojo_hotloop-0.3.0a58-cp312-cp312-linux_x86_64.whl

# Or from the public release tag:
# git clone --branch v0.3.0a58 https://github.com/gorky117-cell/mojo-hotloop.git
# python -m pip install --no-build-isolation ./mojo-hotloop

# 3. Verify environment and native runtime readiness:
hotloop doctor
```

Save `kernel.py`:

```python
from hotloop import hotloop

@hotloop(force_native=True)
def count_allowed(allow: set[int], ids: list[int]) -> int:
    hits = 0
    for item in ids:
        if item in allow:
            hits += 1
    return hits

@hotloop(force_native=True)
def sum_filtered_squares(xs: list[int], threshold: int) -> int:
    tmp = [x * x for x in xs if x > threshold]
    return sum(tmp)
```

Inspect, run the **first build**, verify **native execution**, and diagnose **fallback**:

```bash
hotloop explain kernel.py          # Qualification & detected optimization markers
hotloop explain --json kernel.py   # Machine-readable JSON diagnostics
hotloop build kernel.py            # First AOT compile (~3-18 s cold; ~0.4-1.5 s warm cache)
```

```python
from hotloop import why
from kernel import count_allowed, sum_filtered_squares

allow = {2, 4, 6, 8, 10}
ids = [1, 2, 3, 4, 5, 10]

print(count_allowed(allow, ids), count_allowed._last_backend)          # 3 native
print(sum_filtered_squares(ids, 2), sum_filtered_squares._last_backend) # 150 native
print(why(count_allowed))                                               # Detailed dispatch explanation
```

Subsequent imports with unchanged source, ABI, and toolchain reuse the verified SHA-256-checked `.so` cache (import latency ~`44–52 ms` median).

Useful controls:
- `@hotloop(strict=True)` — raise instead of falling back to Python.
- `@hotloop(force_native=True)` — bypass profitability threshold only (never bypasses safety, ownership, or ABI checks).
- `HOTLOOP_NO_AVX2=1` — dynamically force scalar paths.
- `HOTLOOP_NO_FAST_DISPATCH=1` — bypass the C dispatcher and run the pure Python wrapper.
- `HOTLOOP_NO_TC_CACHE=1` — bypass the persistent toolchain fingerprint cache.

---

## Testing Your Own Function (Offline Evaluation Kit)

```bash
python tools/m1_evaluate.py                    # Runs 4 sample workloads (numeric, dict, rolling, Unicode)
python tools/m1_evaluate.py --file kernel.py   # Checks your own @hotloop module (zero telemetry)
```

If you try Mojo Hotloop on an existing Python function, I would appreciate feedback on installation, correctness, performance, unsupported patterns and where the developer experience can improve. See [docs/M1_EVALUATION_KIT.md](docs/M1_EVALUATION_KIT.md) and remember to remove confidential code or data before sharing examples.

---

## Benchmark Snapshot (Experimental Reference)

Measured on Ubuntu 24.04 WSL2 (`Intel(R) Core(TM) i5-8265U @ 1.60 GHz`, CPython `3.12.16`, Mojo `1.2.0 (2016d0cd)`, NumPy `2.5.4`, Numba `0.68.1`, RapidFuzz `3.14.6`, `g++ 13.3.0`) at engineering commit `ee52bc18`. Full tables, `numpy_vector`, standalone Codon separation, losses, and host thermal caveats: [docs/BENCHMARKS_v0.3.0-alpha.58.md](docs/BENCHMARKS_v0.3.0-alpha.58.md) and [benchmarks/evidence/v0.3.0a58_summary.json](benchmarks/evidence/v0.3.0a58_summary.json).

- **20-case canonical suite (Python-facing, raw medians):** `20/20` vs CPython · `19/20` vs Codon PyExt · `19/20` vs live `@codon.jit` · `17/20` vs strongest tested Python-facing alternative.
- **Unfavorable / close results retained:** `quant_backtest/ticks_100k` (thermal variance across runs), `pii_scrubber/empty` (`0.169` vs `0.148 µs` `g++ -O3`), `rag_chunker/small` (`1.825` vs `1.773 µs` C ext).
- **Standalone Codon (separate non-Python boundary):** Hotloop beats `14/19` non-empty cases; standalone Codon leads on `quant_backtest/ticks_100k`, `ar_spatial/small`, and `rag_chunker/{small,medium,large}`.

---

## License & Historical Releases

- Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE), [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md)). Zero Mojo SDK binaries are redistributed.
- Previous public prerelease: [RELEASE_NOTES_v0.3.0-alpha.44.md](RELEASE_NOTES_v0.3.0-alpha.44.md) · [CHANGELOG.md](CHANGELOG.md).
