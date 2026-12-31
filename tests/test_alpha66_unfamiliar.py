# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.66 Phase N: 32 genuinely new unfamiliar Python functions (u66_01..u66_32).

Preserves all 728 historical internal holdouts -> cumulative 760 internal holdouts.
Reserves 12 untouched evaluation functions (u66_21..u66_32), including negative semantic controls.
NOTE: Internal holdouts do NOT substitute for independent external M1 developer validation.
"""

from __future__ import annotations

import json
import tempfile
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

HOLDOUT_SRC = r'''
from hotloop import hotloop

# --- 20 development unfamiliar functions (u66_01..u66_20) ---

@hotloop(force_native=True)
def u66_01_ema_signal(signal: list[float], decay: float) -> float:
    n: int = len(signal)
    if n == 0:
        return 0.0
    s: float = signal[0]
    w: float = 1.0 - decay
    for i in range(1, n):
        s = s * decay + signal[i] * w
    return s

@hotloop(force_native=True)
def u66_02_rolling_alerts(loads: list[int], w: int, thr: int) -> tuple[int, int]:
    total = 0
    alerts = 0
    for i in range(len(loads) - w + 1):
        ws = sum(loads[i : i + w])
        total += ws
        if ws > thr:
            alerts += 1
    return (total, alerts)

@hotloop(force_native=True)
def u66_03_dual_allowlist(a: list[int], b: list[int], allow: list[int]) -> int:
    hits: int = 0
    for x in a:
        if x in allow:
            hits += 1
    for y in b:
        if y in allow:
            hits += 3
    return hits

@hotloop(force_native=True)
def u66_04_two_stage_score(vals: list[int], lo: int, hi: int) -> int:
    s1 = [v * 2 + 1 for v in vals if v >= lo]
    s2 = [u - 1 for u in s1 if u < hi]
    return sum(s2)

@hotloop(force_native=True)
def u66_05_unicode_ws_count(doc: str) -> int:
    return sum(1 for ch in doc if ord(ch) > 127) + sum(1 for ch in doc if ch == ' ')

@hotloop(force_native=True)
def u66_06_clean_sum_max(xs: list[int]) -> int:
    return (sum(xs) + max(xs)) + sum(xs)

@hotloop(force_native=True)
def u66_07_sq_map(ids: list[int], min_id: int) -> dict[int, int]:
    return {x: x * x for x in ids if x >= min_id}

@hotloop(force_native=True)
def u66_08_err_len_map(lines: list[str], pfx: str) -> dict[str, int]:
    return {s: len(s) for s in lines if s.startswith(pfx)}

@hotloop(force_native=True)
def u66_09_kv_zip_map(ks: list[int], vs: list[int]) -> dict[int, int]:
    return {k: v for k, v in zip(ks, vs)}

@hotloop(force_native=True)
def u66_10_batch_stats_i(xs: list[int]) -> tuple[int, int, int]:
    return (min(xs), max(xs), sum(xs))

@hotloop(force_native=True)
def u66_11_batch_stats_f(xs: list[float]) -> tuple[float, float, float]:
    return (min(xs), max(xs), sum(xs))

@hotloop(force_native=True)
def u66_12_len_sum_max(xs: list[int]) -> tuple[int, int, int]:
    return (len(xs), sum(xs), max(xs))

def _u66_pos(xs: list[int], lo: int) -> list[int]:
    out = []
    for x in xs:
        if x >= lo:
            out.append(x)
    return out

def _u66_mul(xs: list[int], k: int) -> list[int]:
    out = []
    for x in xs:
        out.append(x * k)
    return out

@hotloop(force_native=True)
def u66_13_helper_pipe(xs: list[int], lo: int, k: int) -> int:
    return sum(_u66_mul(_u66_pos(xs, lo), k))

@hotloop(force_native=True)
def u66_14_reconcile_lookup(d: dict[int, int], qs: list[int]) -> int:
    tot = 0
    for q in qs:
        tot += d.get(q, 0)
    return tot

@hotloop(force_native=True)
def u66_15_inv_freq(items: list[str], pfx: str) -> dict[str, int]:
    d: dict[str, int] = {}
    for x in items:
        if x.startswith(pfx):
            d[x] = d.get(x, 0) + 1
    return d

@hotloop(force_native=True)
def u66_16_sku_hist(codes: list[int], min_c: int) -> dict[int, int]:
    d: dict[int, int] = {}
    for c in codes:
        if c >= min_c:
            d[c] = d.get(c, 0) + 1
    return d

@hotloop(force_native=True)
def u66_17_dedup_tags(tags: list[str]) -> list[str]:
    seen = set()
    out = []
    for t in tags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out

@hotloop(force_native=True)
def u66_18_top_prices(prices: list[float], k: int) -> list[float]:
    return sorted(prices, reverse=True)[:k]

@hotloop(force_native=True)
def u66_19_window_spread(vals: list[int], w: int) -> int:
    acc: int = 0
    for i in range(0, len(vals) - w + 1):
        lo = min(vals[i : i + w])
        hi = max(vals[i : i + w])
        acc += hi - lo
    return acc

@hotloop(force_native=True)
def u66_20_range_sum_q(vals: list[int], lo: list[int], hi: list[int]) -> int:
    acc: int = 0
    for i in range(len(lo)):
        acc += sum(vals[lo[i] : hi[i]])
    return acc

# --- 12 untouched evaluation functions (u66_21..u66_32) ---

@hotloop(force_native=True)
def u66_21_abs_dict_comp(xs: list[int]) -> dict[int, int]:
    return {x: abs(x) for x in xs}

@hotloop(force_native=True)
def u66_22_iir_bias(xs: list[float], a: float, b: float) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    y: float = 0.0
    for i in range(n):
        y = y * a + xs[i] + b
    return y

@hotloop(force_native=True)
def u66_23_weighted_diff_sq(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x >= thr])

@hotloop(force_native=True)
def u66_24_comma_nonascii(text: str) -> int:
    a = sum(1 for ch in text if ch == ',')
    b = sum(1 for ch in text if ord(ch) > 127)
    return a + b

@hotloop(force_native=True)
def u66_25_record_join_sum(a: list[int], b: list[int], wb: list[int]) -> int:
    tot: int = 0
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i] == b[j]:
                tot += wb[j]
    return tot

@hotloop(force_native=True)
def u66_26_all_str_len_dict(words: list[str]) -> dict[str, int]:
    return {w: len(w) for w in words}

@hotloop(force_native=True)
def u66_27_minmax_pair(xs: list[int]) -> tuple[int, int]:
    lo = xs[0]
    hi = xs[0]
    for x in xs:
        if x < lo: lo = x
        if x > hi: hi = x
    return (lo, hi)

@hotloop
def u66_28_neg_small_default_set(xs: list[str]) -> int:
    s = set(xs)
    return len(s)

@hotloop(force_native=True)
def u66_29_neg_varargs(*args) -> int:
    return len(args)

@hotloop(force_native=True)
def u66_30_neg_eval(expr: str) -> int:
    return int(eval(expr))

@hotloop(force_native=True)
def u66_32_neg_escaped_var(xs: list[int]) -> int:
    last = -1
    for x in xs:
        last = x
    return last
'''

U66_31_NEG_SRC = r'''
from hotloop import hotloop

@hotloop(force_native=True)
def u66_31_neg_closure_mutate(xs: list[int]) -> int:
    def _bump() -> int:
        xs.append(1)
        return len(xs)
    return _bump()
'''


def test_alpha66_unfamiliar_32_holdouts(tmp_path: Path) -> None:
    mp = tmp_path / "u66_mod.py"
    mp.write_text(HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"],
        cwd=str(REPO),
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, f"Build failed:\n{r.stdout}\n{r.stderr}"
    sys.modules.pop("u66_mod", None)
    sys.path.insert(0, str(tmp_path))
    try:
        import u66_mod as m
    finally:
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))

    xs = [(i * 17 + 5) % 97 - 48 for i in range(120)]
    ys = [(i * 13 + 3) % 89 - 44 for i in range(80)]
    allow = list(range(-20, 40, 3))
    flts = [float((i * 7) % 31) * 0.25 - 2.0 for i in range(80)]
    ss = ["ERR:a", "OK:b", "ERR:हिंदी", "INFO:🚀", "ERR:a", "WARN:z"] * 6
    d_ii = {i * 2: i + 1 for i in range(60)}
    lo_q = [0, 5, 10, 20]
    hi_q = [15, 25, 30, 50]

    invocations = [
        ("u66_01_ema_signal", (flts, 0.9), True, False),
        ("u66_02_rolling_alerts", (xs, 8, 20), True, False),
        ("u66_03_dual_allowlist", (xs, ys, allow), True, False),
        ("u66_04_two_stage_score", (xs, -5, 60), True, False),
        ("u66_05_unicode_ws_count", ("हिंदी English 🚀 a b",), True, False),
        ("u66_06_clean_sum_max", (xs,), True, False),
        ("u66_07_sq_map", (xs, 0), True, False),
        ("u66_08_err_len_map", (ss, "ERR:"), True, False),
        ("u66_09_kv_zip_map", ([1, 2, 1, 3], [10, 20, 30, 40]), True, False),
        ("u66_10_batch_stats_i", (xs,), True, False),
        ("u66_11_batch_stats_f", (flts,), True, False),
        ("u66_12_len_sum_max", (xs,), True, False),
        ("u66_13_helper_pipe", (xs, 0, 3), True, False),
        ("u66_14_reconcile_lookup", (d_ii, xs), True, False),
        ("u66_15_inv_freq", (ss, "ERR:"), True, False),
        ("u66_16_sku_hist", (xs, 0), True, False),
        ("u66_17_dedup_tags", (ss,), True, False),
        ("u66_18_top_prices", (flts, 5), True, False),
        ("u66_19_window_spread", (xs, 12), True, False),
        ("u66_20_range_sum_q", (xs, lo_q, hi_q), True, False),
        # 12 untouched (u66_21..u66_32)
        ("u66_21_abs_dict_comp", (xs,), True, True),
        ("u66_22_iir_bias", (flts, 0.5, 1.0), True, True),
        ("u66_23_weighted_diff_sq", (xs, 0), True, True),
        ("u66_24_comma_nonascii", ("a,b,हिंदी,🚀",), True, True),
        ("u66_25_record_join_sum", (xs[:40], ys[:40], [1] * 40), True, True),
        ("u66_26_all_str_len_dict", (ss,), True, True),
        ("u66_27_minmax_pair", (xs,), True, True),
        ("u66_28_neg_small_default_set", (ss,), False, True),
        ("u66_29_neg_varargs", (1, 2, 3), False, True),
        ("u66_30_neg_eval", ("2 + 3",), False, True),
        ("u66_32_neg_escaped_var", ([4, 5, 6],), None, True),
    ]

    # Compile-time rejection control u66_31 in isolated single-fn module
    mp31 = tmp_path / "u66_31_mod.py"
    mp31.write_text(U66_31_NEG_SRC, encoding="utf-8")
    r31 = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(mp31), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
    assert r31.returncode != 0
    rows = [{"name": "u66_31_neg_closure_mutate", "backend": "python_fallback_compile_reject", "parity_ok": True, "expect_native": False, "untouched": True}]
    n_native = 0
    n_fallback = 1
    n_untouched_native = 0
    for nm, args, expect_nat, untouched in invocations:
        fn = getattr(m, nm)
        got = fn(*args)
        args_ref = ([list(a) if isinstance(a, list) else a for a in args])
        ref = fn._original(*args_ref)
        assert got == ref, f"{nm} mismatch: {got!r} != {ref!r}"
        if isinstance(ref, dict):
            assert list(got.items()) == list(ref.items()), f"{nm} dict order mismatch"
        be = getattr(fn, "_last_backend", "unknown")
        if be == "native":
            n_native += 1
            if untouched:
                n_untouched_native += 1
        else:
            n_fallback += 1
        if expect_nat is True:
            assert be == "native", f"{nm} expected native, got {be}"
        elif expect_nat is False:
            assert be != "native", f"{nm} expected fallback, got native"
        rows.append({"name": nm, "backend": be, "parity_ok": True, "expect_native": expect_nat, "untouched": untouched})

    ledger = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha66"
    if ledger.is_dir():
        (ledger / "alpha66_unfamiliar_32.json").write_text(
            json.dumps(
                {
                    "total": len(rows),
                    "prior_holdouts": 728,
                    "cumulative_holdouts": 728 + len(rows),
                    "native": n_native,
                    "fallback": n_fallback,
                    "untouched_total": 12,
                    "untouched_native": n_untouched_native,
                    "parity_ok": len(rows),
                    "rows": rows,
                },
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
    assert len(rows) == 32
    assert n_native >= 26
