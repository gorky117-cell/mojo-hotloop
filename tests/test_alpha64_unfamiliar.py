"""Alpha.64 Phase J: 32 newly frozen unfamiliar holdout workloads (u64_01..u64_32).

12 untouched evaluation functions: u64_21..u64_32.
Cumulative internal holdouts: 664 -> 696 (internal engineering tests, NOT external M1 validation).
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import os
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]

HOLDOUT64_SRC = '''from hotloop import hotloop

# --- Domain 1: Data cleaning & normalization ---
@hotloop
def u64_01_trim_lower_count(lines: list[str], tag: str) -> int:
    hits = 0
    for s in lines:
        if tag in s:
            hits += 1
    return hits

@hotloop(force_native=True)
def u64_02_clamp_scores(xs: list[int], lo: int, hi: int) -> int:
    tot = 0
    for x in xs:
        v = x
        if v < lo:
            v = lo
        elif v > hi:
            v = hi
        tot += v
    return tot

# --- Domain 2: Log processing & range queries (C27) ---
@hotloop(force_native=True)
def u64_03_log_range_bytes(sizes: list[int], starts: list[int], ends: list[int]) -> int:
    total = 0
    for q in range(len(starts)):
        total += sum(sizes[starts[q]:ends[q]])
    return total

@hotloop(force_native=True)
def u64_04_window_error_burst(flags: list[int], w: int) -> int:
    best = 0
    for i in range(len(flags) - w + 1):
        c = 0
        for j in range(i, i + w):
            if flags[j] > 0:
                c += 1
        if c > best:
            best = c
    return best

# --- Domain 3: Inventory grouping & weighted aggregation (C29) ---
@hotloop(force_native=True)
def u64_05_sku_freq(skus: list[str]) -> dict[str, int]:
    d: dict[str, int] = {}
    for s in skus:
        d[s] = d.get(s, 0) + 1
    return d

@hotloop(force_native=True)
def u64_06_warehouse_value(skus: list[str], price: list[int], qty: list[int]) -> dict[str, int]:
    d: dict[str, int] = {}
    for i in range(len(skus)):
        k = skus[i]
        d[k] = d.get(k, 0) + price[i] * qty[i]
    return d

@hotloop(force_native=True)
def u64_07_min_unit_cost(skus: list[str], costs: list[int]) -> dict[str, int]:
    d: dict[str, int] = {}
    for i in range(len(skus)):
        k = skus[i]
        v = costs[i]
        if k not in d or v < d[k]:
            d[k] = v
    return d

@hotloop(force_native=True)
def u64_08_max_revenue(regions: list[str], rev: list[float]) -> dict[str, float]:
    d: dict[str, float] = {}
    for i in range(len(regions)):
        k = regions[i]
        v = rev[i]
        if k not in d or v > d[k]:
            d[k] = v
    return d

# --- Domain 4: Document preparation & Unicode ---
@hotloop
def u64_09_count_newlines(text: str) -> int:
    c = 0
    for ch in text:
        if ch == "\\n":
            c += 1
    return c

@hotloop(force_native=True)
def u64_10_dedup_tokens_utf8(tokens: list[str]) -> list[str]:
    out: list[str] = []
    for t in tokens:
        if t not in out:
            out.append(t)
    return out

# --- Domain 5: Duplicate detection & record matching (C28) ---
@hotloop(force_native=True)
def u64_11_unique_order_nums(ids: list[int]) -> list[int]:
    out: list[int] = []
    seen = set()
    for x in ids:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

@hotloop(force_native=True)
def u64_12_join_order_matches(a: list[int], b: list[int]) -> int:
    c = 0
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i] == b[j]:
                c += 1
    return c

@hotloop(force_native=True)
def u64_13_join_weighted_orders(a: list[int], b: list[int], amounts: list[int]) -> int:
    tot = 0
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i] == b[j]:
                tot += amounts[j]
    return tot

# --- Domain 6: Multi-reduction stats (C30) & rolling stats ---
@hotloop(force_native=True)
def u64_14_spread_and_total(xs: list[int]) -> int:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop(force_native=True)
def u64_15_range_span(xs: list[int]) -> int:
    hi = max(xs)
    lo = min(xs)
    return hi - lo

@hotloop(force_native=True)
def u64_16_suffix_peak_sum(xs: list[int]) -> int:
    acc = 0
    for i in range(len(xs)):
        acc += max(xs[i:])
    return acc

# --- Domain 7: Multi-function business logic (Phase D v2) ---
def _h64_pos_adj(xs: list[int], floor_v: int) -> list[int]:
    adj = floor_v - 1
    return [x for x in xs if x > adj]

def _h64_taxed(xs: list[int], rate: int) -> list[int]:
    mul = rate + 100
    return [x * mul for x in xs]

@hotloop(force_native=True)
def u64_17_taxed_revenue(xs: list[int], floor_v: int, rate: int) -> int:
    return sum(_h64_taxed(_h64_pos_adj(xs, floor_v), rate))

@hotloop(force_native=True)
def u64_18_qualifying_count(xs: list[int], floor_v: int) -> int:
    return len(_h64_pos_adj(xs, floor_v))

# --- Domain 8: Adaptive cardinality & memory-sensitive ---
@hotloop
def u64_19_event_hist_default(tags: list[str], min_c: int) -> int:
    freq: dict[str, int] = {}
    for k in tags:
        freq[k] = freq.get(k, 0) + 1
    tot = 0
    for v in freq.values():
        if v >= min_c:
            tot += v
    return tot

@hotloop(force_native=True)
def u64_20_int_freq_map(xs: list[int]) -> dict[int, int]:
    d: dict[int, int] = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d

# === 12 UNTOUCHED EVALUATION FUNCTIONS (u64_21..u64_32) ===
@hotloop(force_native=True)
def u64_21_pair_delta_zero(xs: list[int]) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] + xs[j] == 0:
                c += 1
    return c

@hotloop
def u64_22_float_dot(xs: list[float], ys: list[float]) -> float:
    acc = 0.0
    for i in range(len(xs)):
        acc += xs[i] * ys[i]
    return acc

@hotloop
def u64_23_weighted_mean_sum(xs: list[float]) -> float:
    s = 0.0
    for x in xs:
        s += x * 0.25
    return s

@hotloop(force_native=True)
def u64_24_prefix_below_sum(xs: list[int], thr: int) -> int:
    tot = 0
    for i in range(len(xs)):
        c = 0
        for j in range(i + 1):
            if xs[j] < thr:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def u64_25_wgroup_float_inv(keys: list[str], price: list[float], qty: list[float]) -> dict[str, float]:
    d: dict[str, float] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0.0) + price[i] * qty[i]
    return d

@hotloop(force_native=True)
def u64_26_filter_high_scores(scores: dict[str, int], thr: int) -> dict[str, int]:
    out: dict[str, int] = {}
    for k, v in scores.items():
        if v >= thr:
            out[k] = v
    return out

@hotloop
def u64_27_arith_step_sum(n: int) -> int:
    acc = 0
    for i in range(n):
        acc += (i * 5) ^ (i >> 2)
    return acc

@hotloop
def u64_28_str_set_defer_default(xs: list[str]) -> list[str]:
    out: list[str] = []
    seen = set()
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

# Negative controls & adversarial semantics (u64_29..u64_32)
def _h64_impure(xs: list[int]) -> list[int]:
    print("bad")
    return [x for x in xs]

@hotloop(force_native=True)
def u64_29_neg_impure_helper(xs: list[int]) -> int:
    return sum(_h64_impure(xs))

@hotloop(force_native=True)
def u64_30_neg_varargs(*args: int) -> int:
    s = 0
    for a in args:
        s += a
    return s

@hotloop(force_native=True)
def u64_31_neg_dynamic_eval(x: int) -> int:
    return eval("x + 1")

@hotloop(force_native=True)
def u64_32_neg_escaped_loop(xs: list[int]) -> int:
    for z in xs:
        pass
    return z
'''


def test_alpha64_unfamiliar_32_holdouts(tmp_path: Path) -> None:
    mod_dir = tmp_path / "u64_mod"
    mod_dir.mkdir()
    mod_py = mod_dir / "u64_mod.py"
    mod_py.write_text(HOLDOUT64_SRC, encoding="utf-8")
    subprocess.check_call(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"],
        cwd=str(REPO_ROOT),
    )
    spec = importlib.util.spec_from_file_location("u64_mod", mod_py)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["u64_mod"] = mod
    spec.loader.exec_module(mod)

    xs = [(i * 19) % 70 - 30 for i in range(120)]
    xs_b = [(i * 7) % 40 - 10 for i in range(80)]
    wb = [(i % 9) + 1 for i in range(80)]
    lo = [i % 40 for i in range(24)]
    hi = [lo[i] + (i % 25) + 1 for i in range(24)]
    skus = [f"SKU-{i % 11}" for i in range(90)]
    vals_i = [(i * 23) % 100 - 20 for i in range(90)]
    vals_f = [float(v) * 0.5 for v in vals_i]
    qty_f = [float(i % 7 + 1) for i in range(90)]
    fs1 = [float(i) * 0.125 for i in range(200)]
    fs2 = [float(i % 13) * 0.25 for i in range(200)]
    utok = ["α", "β", "😀", "a\x00b", "α", "γ", "😀"] * 10
    d_sc = {f"p{i}": i * 3 for i in range(40)}

    cases = [
        ("u64_01_trim_lower_count", (["ERR ok", "info", "ERR fail", "ok"] * 12, "ERR"), True),
        ("u64_02_clamp_scores", (xs, -10, 15), True),
        ("u64_03_log_range_bytes", (xs, lo, hi), True),
        ("u64_04_window_error_burst", ([i % 3 for i in range(120)], 10), True),
        ("u64_05_sku_freq", (skus,), True),
        ("u64_06_warehouse_value", (skus, vals_i, [i % 5 + 1 for i in range(90)]), True),
        ("u64_07_min_unit_cost", (skus, vals_i), True),
        ("u64_08_max_revenue", (skus, vals_f), True),
        ("u64_09_count_newlines", ("line1\nline2\nline3\n" * 40,), True),
        ("u64_10_dedup_tokens_utf8", (utok,), True),
        ("u64_11_unique_order_nums", (xs,), True),
        ("u64_12_join_order_matches", (xs, xs_b), True),
        ("u64_13_join_weighted_orders", (xs, xs_b, wb), True),
        ("u64_14_spread_and_total", (xs,), True),
        ("u64_15_range_span", (xs,), True),
        ("u64_16_suffix_peak_sum", (xs,), True),
        ("u64_17_taxed_revenue", (xs, 2, 18), True),
        ("u64_18_qualifying_count", (xs, 2), True),
        ("u64_19_event_hist_default", (skus, 5), True),
        ("u64_20_int_freq_map", (xs,), True),
        ("u64_21_pair_delta_zero", (xs,), True),
        ("u64_22_float_dot", (fs1, fs2), True),
        ("u64_23_weighted_mean_sum", (fs1,), True),
        ("u64_24_prefix_below_sum", (xs, 5), True),
        ("u64_25_wgroup_float_inv", (skus, vals_f, qty_f), True),
        ("u64_26_filter_high_scores", (d_sc, 50), True),
        ("u64_27_arith_step_sum", (5000,), True),
        ("u64_28_str_set_defer_default", (utok,), False),
        ("u64_29_neg_impure_helper", ([1, 2],), False),
        ("u64_30_neg_varargs", (1, 2, 3), False),
        ("u64_31_neg_dynamic_eval", (41,), False),
        ("u64_32_neg_escaped_loop", ([1, 2, 3],), False),
    ]
    rows = []
    try:
        for nm, args, expect_native in cases:
            fn = getattr(mod, nm)
            got = fn(*args)
            exp = fn._original(*args)
            be = fn._last_backend
            if isinstance(exp, float):
                assert abs(got - exp) <= 1e-12, (nm, got, exp)
            else:
                assert got == exp, (nm, got, exp)
            rows.append({"name": nm, "backend": be, "parity_ok": True, "expect_native": expect_native, "untouched": int(nm.split("_")[1]) >= 21})
            if expect_native:
                assert be == "native", f"{nm}: expected native, got {be}"
        # Save summary if ledger exists
        l64 = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha64"
        if l64.is_dir():
            summary = {
                "total": len(rows),
                "native": sum(1 for r in rows if r["backend"] == "native"),
                "fallback": sum(1 for r in rows if r["backend"] != "native"),
                "untouched_total": sum(1 for r in rows if r["untouched"]),
                "untouched_native": sum(1 for r in rows if r["untouched"] and r["backend"] == "native"),
                "parity_ok": sum(1 for r in rows if r["parity_ok"]),
                "rows": rows,
            }
            (l64 / "alpha64_unfamiliar_32.json").write_text(json.dumps(summary, indent=2) + "\n")
    finally:
        sys.modules.pop("u64_mod", None)
