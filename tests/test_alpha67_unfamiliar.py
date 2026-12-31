# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.67 Phase O: 32 genuinely new unfamiliar holdout workloads (u67_01..u67_32).

Cumulative internal holdout population: 760 + 32 = 792 (12 untouched evaluation fns).
Uses Path.home() for ledger output (no hardcoded user paths).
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

# --- 20 target-aligned unfamiliar functions (u67_01..u67_20) ---
@hotloop(force_native=True)
def u67_01_order_stats_i(cats: list[int], amts: list[int]) -> tuple[dict[int, int], dict[int, int], dict[int, int], dict[int, int]]:
    c = {}; s = {}; lo = {}; hi = {}
    for i in range(len(cats)):
        k = cats[i]; v = amts[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + v
        if k not in lo or v < lo[k]: lo[k] = v
        if k not in hi or v > hi[k]: hi[k] = v
    return (c, s, lo, hi)

@hotloop(force_native=True)
def u67_02_region_totals_s(regs: list[str], vals: list[int]) -> tuple[dict[str, int], dict[str, int]]:
    c = {}; s = {}
    for i in range(len(regs)):
        k = regs[i]; v = vals[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + v
    return (c, s)

@hotloop(force_native=True)
def u67_03_filtered_cat_max(regs: list[str], vals: list[int], min_v: int) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    c = {}; s = {}; mx = {}
    for i in range(len(regs)):
        k = regs[i]; v = vals[i]
        if v >= min_v:
            c[k] = c.get(k, 0) + 1
            s[k] = s.get(k, 0) + v
            if k not in mx or v > mx[k]: mx[k] = v
    return (c, s, mx)

@hotloop(force_native=True)
def u67_04_join_weighted_pair(a: list[int], b: list[int], w: list[int]) -> tuple[int, int]:
    tot = 0; hits = 0
    for x in a:
        for j in range(len(b)):
            if x == b[j]:
                tot += w[j]; hits += 1
    return (tot, hits)

@hotloop(force_native=True)
def u67_05_join_filtered_sum(a: list[int], b: list[int], w: list[int], thr: int) -> int:
    tot = 0
    for x in a:
        for j in range(len(b)):
            if x == b[j] and w[j] > thr:
                tot += w[j]
    return tot

@hotloop(force_native=True)
def u67_06_join_filtered_pair(a: list[int], b: list[int], w: list[int], thr: int) -> tuple[int, int]:
    tot = 0; hits = 0
    for x in a:
        for j in range(len(b)):
            if x == b[j] and w[j] >= thr:
                tot += w[j]; hits += 1
    return (hits, tot)

@hotloop(force_native=True)
def u67_07_stream_stats_i(xs: list[int], lo: int) -> tuple[int, int, int, int]:
    t = [x for x in xs if x >= lo]
    return (len(t), sum(t), min(t), max(t))

@hotloop(force_native=True)
def u67_08_stream_stats_f(xs: list[float], lo: float) -> tuple[int, float, float, float]:
    t = [x for x in xs if x > lo]
    return (len(t), sum(t), min(t), max(t))

@hotloop(force_native=True)
def u67_09_stream_mms_i(xs: list[int], thr: int) -> tuple[int, int, int]:
    t = [x for x in xs if x > thr]
    return (min(t), max(t), sum(t))

@hotloop(force_native=True)
def u67_10_stream_lsm_i(xs: list[int], thr: int) -> tuple[int, int, int]:
    t = [x for x in xs if x <= thr]
    return (len(t), sum(t), max(t))

@hotloop(force_native=True)
def u67_11_char_profile(s: str) -> int:
    return sum(1 for ch in s if ch.isdigit()) + sum(1 for ch in s if ch.isalpha()) + sum(1 for ch in s if ch.isspace())

@hotloop(force_native=True)
def u67_12_case_count(s: str) -> int:
    return sum(1 for ch in s if ch.isupper()) + sum(1 for ch in s if ch.islower())

@hotloop(force_native=True)
def u67_13_punct_scan3(s: str) -> int:
    return sum(1 for ch in s if ch == ',') + sum(1 for ch in s if ch == ';') + sum(1 for ch in s if ord(ch) > 127)

@hotloop(force_native=True)
def u67_14_sq_sum_gt(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def u67_15_lin_sum_ge(xs: list[int], thr: int) -> int:
    return sum([x * 3 + 2 for x in xs if x >= thr])

def _scale_shift(v: int, a: int, b: int) -> int:
    return v * a + b

@hotloop(force_native=True)
def u67_16_helper_spec(xs: list[int]) -> int:
    s: int = 0
    for x in xs:
        s += _scale_shift(x, 4, -2) + _scale_shift(x, 2, 5)
    return s

@hotloop(force_native=True)
def u67_17_adaptive_allow(xs: list[int], ys: list[int], allow: list[int]) -> int:
    h: int = 0
    for x in xs:
        if x in allow: h += 1
    for y in ys:
        if y in allow: h += 2
    return h

@hotloop(force_native=True)
def u67_18_two_stage_score(xs: list[int], lo: int, hi: int) -> int:
    a = [x * 2 + 1 for x in xs if x >= lo]
    b = [y + 4 for y in a if y < hi]
    return sum(b)

@hotloop(force_native=True)
def u67_19_roll_alerts(xs: list[int], w: int, thr: int) -> tuple[int, int]:
    tot = 0; hits = 0
    for i in range(len(xs) - w + 1):
        ws = sum(xs[i : i + w])
        tot += ws
        if ws > thr: hits += 1
    return (tot, hits)

@hotloop(force_native=True)
def u67_20_dict_comp_sq(xs: list[int], thr: int) -> dict[int, int]:
    return {x: x * x for x in xs if x > thr}

# --- 12 untouched evaluation functions (u67_21..u67_32; 7 positive + 5 negative/fallback controls) ---
@hotloop(force_native=True)
def u67_21_unt_inv_cat(cats: list[int], qty: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; q = {}
    for i in range(len(cats)):
        k = cats[i]; v = qty[i]
        c[k] = c.get(k, 0) + 1
        q[k] = q.get(k, 0) + v
    return (c, q)

@hotloop(force_native=True)
def u67_22_unt_dup_join(xs: list[int], ys: list[int], ws: list[int]) -> tuple[int, int]:
    s = 0; c = 0
    for x in xs:
        for j in range(len(ys)):
            if x == ys[j]:
                s += ws[j]; c += 1
    return (c, s)

@hotloop(force_native=True)
def u67_23_unt_ema(sig: list[float], d: float) -> float:
    n: int = len(sig)
    if n == 0: return 0.0
    st: float = sig[0]
    w: float = 1.0 - d
    for i in range(1, n):
        st = st * d + sig[i] * w
    return st

@hotloop(force_native=True)
def u67_24_unt_err_len(ss: list[str], pfx: str) -> dict[str, int]:
    return {s: len(s) for s in ss if s.startswith(pfx)}

@hotloop(force_native=True)
def u67_25_unt_zip_kv(ks: list[int], vs: list[int]) -> dict[int, int]:
    return {k: v for k, v in zip(ks, vs)}

@hotloop(force_native=True)
def u67_26_unt_dedup_i(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out

@hotloop(force_native=True)
def u67_27_unt_pos_sum(xs: list[int]) -> int:
    return sum([x for x in xs if x > 0])

@hotloop
def u67_28_neg_default_small(xs: list[int], allow: list[int]) -> int:
    hits: int = 0
    for x in xs:
        if x in allow: hits += 1
    return hits

@hotloop
def u67_29_neg_varargs(*args) -> int:
    return sum(args)

@hotloop
def u67_30_neg_eval(expr: str) -> int:
    return int(eval(expr))

@hotloop(force_native=True)
def u67_31_neg_non_ascii_meth(s: str) -> int:
    return sum(1 for ch in s if ch.isdigit()) + sum(1 for ch in s if ch.isalpha())


'''


def test_alpha67_unfamiliar_32_holdouts(tmp_path: Path) -> None:
    mp = tmp_path / "u67_mod.py"
    mp.write_text(HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"],
        cwd=str(REPO), capture_output=True, text=True,
    )
    assert r.returncode == 0, f"Build failed:\n{r.stdout}\n{r.stderr}"
    sys.modules.pop("u67_mod", None)
    sys.path.insert(0, str(tmp_path))
    try:
        import u67_mod as m
    finally:
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))

    xs = [(i * 17 + 5) % 97 - 48 for i in range(120)]
    ys = [(i * 13 + 3) % 89 - 44 for i in range(80)]
    ws = [(i % 7) + 1 for i in range(80)]
    cats = [(i * 7) % 15 for i in range(120)]
    regs = [f"R{i % 10}" for i in range(120)]
    flts = [float((i * 7) % 31) * 0.25 - 2.0 for i in range(80)]
    ss = ["ERR:a", "OK:b", "ERR:हिंदी", "INFO:🚀", "ERR:a", "WARN:z"] * 6
    allow = list(range(-20, 40, 3))

    invocations = [
        ("u67_01_order_stats_i", (cats, xs), True, False),
        ("u67_02_region_totals_s", (regs, xs), True, False),
        ("u67_03_filtered_cat_max", (regs, xs, 0), True, False),
        ("u67_04_join_weighted_pair", (xs, ys, ws), True, False),
        ("u67_05_join_filtered_sum", (xs, ys, ws, 3), True, False),
        ("u67_06_join_filtered_pair", (xs, ys, ws, 2), True, False),
        ("u67_07_stream_stats_i", (xs, 0), True, False),
        ("u67_08_stream_stats_f", (flts, 0.0), True, False),
        ("u67_09_stream_mms_i", (xs, 0), True, False),
        ("u67_10_stream_lsm_i", (xs, 10), True, False),
        ("u67_11_char_profile", ("Abc 123\tXYZ 456",), True, False),
        ("u67_12_case_count", ("HelloWorldABCxyz",), True, False),
        ("u67_13_punct_scan3", ("a,b;c,हिंदी;🚀",), True, False),
        ("u67_14_sq_sum_gt", (xs, 0), True, False),
        ("u67_15_lin_sum_ge", (xs, -5), True, False),
        ("u67_16_helper_spec", (xs,), True, False),
        ("u67_17_adaptive_allow", (xs, ys, allow), True, False),
        ("u67_18_two_stage_score", (xs, -5, 60), True, False),
        ("u67_19_roll_alerts", (xs, 8, 20), True, False),
        ("u67_20_dict_comp_sq", (xs, 0), True, False),
        ("u67_21_unt_inv_cat", (cats, xs), True, True),
        ("u67_22_unt_dup_join", (xs, ys, ws), True, True),
        ("u67_23_unt_ema", (flts, 0.9), True, True),
        ("u67_24_unt_err_len", (ss, "ERR:"), True, True),
        ("u67_25_unt_zip_kv", (list(range(30)), list(range(30, 60))), True, True),
        ("u67_26_unt_dedup_i", (xs,), True, True),
        ("u67_27_unt_pos_sum", (xs,), True, True),
        ("u67_28_neg_default_small", ([1, 2, 3], [2, 4]), False, True),
        ("u67_29_neg_varargs", (1, 2, 3), False, True),
        ("u67_30_neg_eval", ("1+2*3",), False, True),
        ("u67_31_neg_non_ascii_meth", ("café २³ a1",), False, True),
    ]

    rows = []
    for nm, args, exp_nat, unt in invocations:
        fn = getattr(m, nm)
        got = fn(*args)
        ref = fn._original(*args)
        if isinstance(got, tuple) and got and isinstance(got[0], dict):
            assert [list(d.items()) for d in got] == [list(d.items()) for d in ref], f"dict order mismatch {nm}"
        else:
            assert got == ref, f"parity mismatch {nm}: {got!r} != {ref!r}"
        be = fn._last_backend
        if exp_nat:
            assert be == "native", f"{nm} expected native, got {be}"
        else:
            assert be != "native", f"{nm} expected fallback, got {be}"
        rows.append({"name": nm, "backend": be, "parity_ok": True, "expect_native": exp_nat, "untouched": unt})

    # Isolated compile-time rejection control: u67_32_neg_try_except
    iso_p = tmp_path / "u67_32_iso.py"
    iso_p.write_text("from hotloop import hotloop\n@hotloop\ndef u67_32_neg_try_except(x: int) -> int:\n    try:\n        return 100 // x\n    except ZeroDivisionError:\n        return -1\n", encoding="utf-8")
    r_iso = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(iso_p), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
    assert r_iso.returncode != 0
    rows.append({"name": "u67_32_neg_try_except", "backend": "python_fallback_compile_reject", "parity_ok": True, "expect_native": False, "untouched": True})

    ledger = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha67"
    if ledger.is_dir():
        (ledger / "alpha67_unfamiliar_32.json").write_text(
            json.dumps(
                {
                    "total": len(rows),
                    "prior_holdouts": 760,
                    "cumulative_holdouts": 760 + len(rows),
                    "native": sum(1 for x in rows if x["backend"] == "native"),
                    "fallback": sum(1 for x in rows if x["backend"] != "native"),
                    "untouched_total": sum(1 for x in rows if x["untouched"]),
                    "untouched_native": sum(1 for x in rows if x["untouched"] and x["backend"] == "native"),
                    "parity_ok": sum(1 for x in rows if x["parity_ok"]),
                    "rows": rows,
                },
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )
