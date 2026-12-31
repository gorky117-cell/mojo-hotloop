# Mojo Hotloop Quickstart (`v0.3.0a70`)

This guide walks through installation, static analysis, native compilation, parity checks, performance evaluation, incremental rebuilds, and fallback inspection using four self-contained examples.

> **Safety note:**
> - `hotloop analyze`, `hotloop explain`, and `hotloop eval <file>` (without `--run`) are **static-only** and **never execute your Python code**.
> - `hotloop eval <file> --run` **executes the supplied module** in a temporary directory. Use `--run` **only on trusted code**.

---

## 1. Install and Diagnose

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --no-build-isolation .
hotloop doctor
hotloop doctor --json
```

Confirm `mojo_version` reports `Mojo 1.2.0` and `fast_dispatch_loaded` is `true`. `doctor --json` also reports a read-only `storage_and_cache` summary (`root_free_gb`, `hotloop_cache_mb`, `rt_mojoc_entries`).

---

## 2. Four Self-Contained Examples

Save the following as `quickstart_examples.py`:

```python
from hotloop import hotloop

# 1. Numerical calculation (triggers zero-safe tag<=11 SIMD4 PyList scan)
@hotloop(force_native=True)
def sum_sq_above(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

# 2. Text / document processing (UTF-8 scanning)
@hotloop(force_native=True)
def count_ascii_digits(text: str) -> int:
    cnt: int = 0
    for ch in text:
        if "0" <= ch <= "9":
            cnt += 1
    return cnt

# 3. Dictionary-based grouping and aggregation (single-pass str->float fusion)
@hotloop(force_native=True)
def group_net_by_tag(tags: list[str], amounts: list[float]) -> tuple[dict[str, float], dict[str, float]]:
    pos = {}
    neg = {}
    for k, v in zip(tags, amounts):
        pos[k] = pos.get(k, 0.0) + v
        neg[k] = neg.get(k, 0.0) - v
    return (pos, neg)

# 4. Unsupported behavior demonstrating safe CPython fallback
@hotloop
def dynamic_eval_fallback(expr: str) -> int:
    return int(eval(expr))

HOTLOOP_EVAL_CASES = {
    "sum_sq_above": [[(i * 19 + 7) % 103 - 51 for i in range(400)], 0],
    "count_ascii_digits": ["Order-90482 Item-42 café 日本語 " * 40],
    "group_net_by_tag": [[f"t{i % 9}" for i in range(200)], [float(i) * 0.5 - 20.0 for i in range(200)]],
}
```

---

## 3. Analyze, Evaluate, Build, and Explain

```bash
# Static analysis (never executes user code)
hotloop analyze quickstart_examples.py

# Static local evaluation JSON (never executes user code)
hotloop eval quickstart_examples.py --json

# Inspect chosen optimizations and fallback reasons
hotloop explain quickstart_examples.py --json

# Opt-in build + parity check + timing + break-even calls (TRUSTED CODE ONLY)
hotloop eval quickstart_examples.py --run --iters 40 --json

# Compile the module in place and verify parity
hotloop build quickstart_examples.py
```

---

## 4. Verify Execution, Parity, and Fallback in Python

```python
import hotloop
import quickstart_examples as qe

xs = [(i * 19 + 7) % 103 - 51 for i in range(400)]
assert qe.sum_sq_above(xs, 0) == qe.sum_sq_above._original(xs, 0)
print("sum_sq_above backend:", qe.sum_sq_above._last_backend)

doc = "Order-90482 Item-42 café 日本語 " * 40
assert qe.count_ascii_digits(doc) == qe.count_ascii_digits._original(doc)
print("count_ascii_digits backend:", qe.count_ascii_digits._last_backend)

tags = [f"t{i % 9}" for i in range(200)]
amts = [float(i) * 0.5 - 20.0 for i in range(200)]
assert qe.group_net_by_tag(tags, amts) == qe.group_net_by_tag._original(tags, amts)
print("group_net_by_tag backend:", qe.group_net_by_tag._last_backend)

# Dynamic eval safely falls back to CPython
assert qe.dynamic_eval_fallback("2 + 3 * 4") == 14
print("dynamic_eval_fallback backend:", qe.dynamic_eval_fallback._last_backend)
print("why:", hotloop.why(qe.dynamic_eval_fallback))
```

---

## 5. Compilation Overhead, Break-Even, and Incremental Rebuilds

- **Cold compilation** takes several seconds (`~4.44s` without precompiled runtime shards; `~3.67s` p50 with warm `rt_mojoc` on the reference laptop).
- **Break-even:** `hotloop eval --run` prints `breakeven_calls` = build time divided by per-call time saved. Short-lived scripts or tiny inputs may not recoup compilation time; use `force_native=True` only after measuring.
- **Incremental rebuilds:** editing one independent function rebuilds only that shard (`~1.93s` p50); re-checking an unchanged module takes `~9.81 ms` p50. Simply edit a function and re-run `hotloop build quickstart_examples.py` (or use `hotloop._incremental_cache.build_incremental`).

Not every Python function is accelerated: functions using `yield`, `async def`, nested classes, arbitrary `try/except`, `eval`/`exec`, or mutating aliased collections fall back to CPython or fail compile-time qualification transparently.
