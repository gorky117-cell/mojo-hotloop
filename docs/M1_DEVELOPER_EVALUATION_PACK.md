# Milestone M1 — Independent Developer Evaluation Pack (`v0.3.0-alpha.37`)

> [!IMPORTANT]
> **Milestone Status: `M1` REMAINS INCOMPLETE.**
> Publication of this evaluation pack does **not** constitute completion of Milestone M1. M1 requires independent external developers (outside the author/maintainer environment) to install `mojo-hotloop`, run unfamiliar workloads on their own machines, inspect diagnostics/fallbacks, and report reproducible feedback.

---

## 1. Objective

Enable an external Python developer to independently evaluate `mojo-hotloop` in ~10 minutes across three areas:

1. **Environment & ABI readiness (`hotloop doctor`)**
2. **Pre-build static qualification & optimization hints (`hotloop explain`)**
3. **Compilation, native dispatch, fallback transparency, and correctness/speed verification**

See [EXTERNAL_TESTING_GUIDE.md](EXTERNAL_TESTING_GUIDE.md) for host prerequisites (`Ubuntu 24.04 LTS x86_64`, CPython `3.12`, `GLIBC_2.34+`, optional `Mojo 1.2.0`) and [SUPPORTED_SYNTAX.md](SUPPORTED_SYNTAX.md) for supported constructs.

---

## 2. Step-by-Step Evaluation Protocol

### Step 1: Verify Runtime & Toolchain Readiness

```bash
hotloop doctor --json
```

Confirm `"status": "READY"`, `"fast_dispatch_loaded": true`, and whether `"mojo_version_qualified": true` matches your local installation. If Mojo is absent, `mojo-hotloop` cleanly falls back to Python semantics.

### Step 2: Inspect Static Qualification Before Compiling

```bash
hotloop explain path/to/your_kernel.py
hotloop explain --json path/to/your_kernel.py
```

`hotloop explain` reports per-function qualification (`NATIVE_QUALIFIED`, `SEMANTIC_FALLBACK`, `UNSUPPORTED_SYNTAX`) along with active compiler optimization modes such as:

- `SIMD/buffer-ptr` — vector / buffer-pointer loop lowering
- `UTF-8 byte-stream` — zero-copy UTF-8 streaming path
- `loop-invariant-membership-set` — hoisted `HashSet` membership lookup for immutable `in` / `not in` queries
- `sliding-window-O(N)` — `O(N*W) -> O(N)` integer sliding-window strength reduction
- `loop-invariant-len` — hoisted string `len(...)` outside invariant loops
- `myers-dp-fast-path` — bit-parallel Myers edit-distance kernel (`<= 64` chars)
- `loop-invariant-reduction` — lazy loop-invariant `min(s)` / `max(s)` / `sum(s)` hoisting
- `prefix-sum-O(N)` — `O(N^2) -> O(N)` integer prefix-sum strength reduction
- `profitability-gated for small list inputs` — automatic fallback threshold for small boxed Python lists

### Step 3: Build and Verify Bundled Reference Workloads

```bash
# Build all 8 reference workloads in parallel (--jobs 4) and run their verification suites
hotloop build examples/*/original.py --jobs 4
```

### Step 4: Evaluate Unfamiliar Kernels & Inspect Runtime Routing

Run your own `@hotloop` kernels and inspect live routing and fallback explanations:

```python
import hotloop as hl

@hl.hotloop
def scan_allowlist(items: list[int], allow: list[int]) -> int:
    hits = 0
    for x in items:
        if x in allow:
            hits += 1
    return hits
```

```python
res = scan_allowlist(items, allow)
print(hl.inspect_dispatch(scan_allowlist))
print(hl.explain_fallback(scan_allowlist))
```

Compare native results against `__wrapped__` (`scan_allowlist.__wrapped__(items, allow)`), including boundary/non-ASCII/overflow inputs where automatic fallback should preserve Python semantics.

---

## 3. External Feedback & Evidence Checklist

Independent evaluators should record and report (see [TROUBLESHOOTING.md](TROUBLESHOOTING.md) if any check fails):

1. Exact `hotloop doctor --json` output (OS, Python build, CPU AVX2 status, Mojo version).
2. `hotloop explain` output on at least one custom unfamiliar Python workload.
3. Exact output from `examples/*/verify.py` (or `--no-mojo` Python fallback parity).
4. Any unexpected `HotloopFallbackWarning`, `ASTTranspileError`, performance surprise, or unclear error message.

---

## 4. Technical Differentiation: What Mojo Provides vs. What Hotloop Adds

| Layer | Provided Directly by Mojo (`Mojo 1.2.0`) | Added by `mojo-hotloop` |
|---|---|---|
| **Compilation & Codegen** | LLVM-backed native machine code, `SIMD`, `Dict`, `List`, explicit ownership, `--fp-mode contract=off` | Offline deterministic Python AST-to-Mojo transpilation (`@hotloop`) with zero manual Mojo authoring required for supported Python subsets |
| **Algorithmic Optimization** | Low-level vector/pointer primitives when hand-written in Mojo | Automatic AST recognition & lowering: Myers bit-parallel edit distance (`<= 64` chars), hoisted `HashSet` membership (`in`/`not in`), `O(N)` sliding-window & prefix-sum strength reductions, lazy loop-invariant `min`/`max`/`sum` & `len` LICM |
| **Python Interoperability & Safety** | `std.python` / C-API primitives | Sub-100ns C-extension vectorcall dispatcher (`_fast_dispatch`), zero-copy 1D contiguous & strided NumPy/buffer lease qualification, batch UTF-8/BMP/UCS-4 slice materializers, function-watcher invalidation, and automatic Python fallback (`hl.why(fn)`) on arbitrary-precision overflow, non-ASCII predicates, or unproven object provenance |
