# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.70 Phase O: 32 new unfamiliar Python functions (u70_01..u70_32; cumulative 888 holdouts, 12 untouched)."""
from __future__ import annotations

import json
import os
import math
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LEDGER_OUT = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha70" / "alpha70_unfamiliar_32.json"

HOLDOUT_SRC = '''from hotloop import hotloop

# --- 16 targeted Alpha.70 unfamiliar functions ---
@hotloop(force_native=True)
def u70_01_sfga_sum_sub(tags: list[str], vals: list[float]) -> tuple[dict[str, float], dict[str, float]]:
    pos = {}; neg = {}
    for k, v in zip(tags, vals):
        pos[k] = pos.get(k, 0.0) + v
        neg[k] = neg.get(k, 0.0) - v
    return (pos, neg)

@hotloop(force_native=True)
def u70_02_sfga_minmax(tags: list[str], vals: list[float]) -> tuple[dict[str, float], dict[str, float]]:
    lo = {}; hi = {}
    for i in range(len(tags)):
        k = tags[i]; v = vals[i]
        if k not in lo or v < lo[k]: lo[k] = v
        if k not in hi or v > hi[k]: hi[k] = v
    return (lo, hi)

@hotloop(force_native=True)
def u70_03_sfga_filt_thr(tags: list[str], vals: list[float], floor: float) -> dict[str, float]:
    out = {}
    for k, v in zip(tags, vals):
        if v >= floor:
            out[k] = out.get(k, 0.0) + v
    return out

@hotloop(force_native=True)
def u70_04_sfga_cnt_sum(tags: list[str], vals: list[float]) -> tuple[dict[str, float], dict[str, float]]:
    cnt = {}; tot = {}
    for k, v in zip(tags, vals):
        cnt[k] = cnt.get(k, 0.0) + 1.0
        tot[k] = tot.get(k, 0.0) + v
    return (cnt, tot)

@hotloop(force_native=True)
def u70_05_sfga_if_in_sub(tags: list[str], vals: list[float]) -> dict[str, float]:
    bal = {}
    for k, v in zip(tags, vals):
        if k in bal:
            bal[k] -= v
        else:
            bal[k] = -v
    return bal

@hotloop(force_native=True)
def u70_06_sfga_empty_guard_3(tags: list[str], vals: list[float]) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    if not tags:
        return ({}, {}, {})
    tot = {}; lo = {}; hi = {}
    for k, v in zip(tags, vals):
        tot[k] = tot.get(k, 0.0) + v
        if k not in lo or v < lo[k]: lo[k] = v
        if k not in hi or v > hi[k]: hi[k] = v
    return (tot, lo, hi)

@hotloop(force_native=True)
def u70_07_dcomp_int_flt_thr(ks: list[int], vs: list[float], thr: float) -> dict[int, float]:
    return {k: v * 2.5 + 1.0 for k, v in zip(ks, vs) if v >= thr}

@hotloop(force_native=True)
def u70_08_dcomp_int_flt_nofilt(ks: list[int], vs: list[float]) -> dict[int, float]:
    return {k: v - 0.5 for k, v in zip(ks, vs)}

@hotloop(force_native=True)
def u70_09_dcomp_str_int_thr(ks: list[str], vs: list[int], lim: int) -> dict[str, int]:
    return {k: v * 3 + 2 for k, v in zip(ks, vs) if v > lim}

@hotloop(force_native=True)
def u70_10_dcomp_str_int_lit(ks: list[str], vs: list[int]) -> dict[str, int]:
    return {k: v for k, v in zip(ks, vs) if v != 0}

@hotloop(force_native=True)
def u70_11_dcomp_str_flt_thr(ks: list[str], vs: list[float], cut: float) -> dict[str, float]:
    return {k: 1.5 * v - 0.25 for k, v in zip(ks, vs) if v > cut}

@hotloop(force_native=True)
def u70_12_dcomp_str_flt_lit(ks: list[str], vs: list[float]) -> dict[str, float]:
    return {k: v + 3.0 for k, v in zip(ks, vs) if v >= 0.0}

@hotloop(force_native=True)
def u70_13_c09_zeros_sq(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def u70_14_c09_zeros_abs(xs: list[int]) -> int:
    return sum([abs(x) for x in xs if x != 0])

@hotloop(force_native=True)
def u70_15_c09_zeros_lin(xs: list[int]) -> int:
    return sum([x for x in xs if x >= 0])

@hotloop(force_native=True)
def u70_16_wgi_zero_mix(ks: list[int], vs: list[int], factor: int) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; s = {}
    for k, v in zip(ks, vs):
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + factor * v
    return (c, s)

# --- 12 completely untouched ordinary Python holdouts ---
@hotloop
def u70_17_unt_dot_f64_pos(a: list[float], b: list[float]) -> float:
    tot = 0.0
    for x, y in zip(a, b):
        if x > 0.0:
            tot += x * y
    return tot

@hotloop
def u70_18_unt_horner_poly(coeffs: list[float], x: float) -> float:
    acc = 0.0
    for c in coeffs:
        acc = acc * x + c
    return acc

@hotloop
def u70_19_unt_count_in_band(xs: list[float], lo: float, hi: float) -> int:
    cnt = 0
    for x in xs:
        if lo <= x <= hi:
            cnt += 1
    return cnt

@hotloop
def u70_20_unt_max_drawdown(xs: list[float]) -> float:
    if not xs:
        return 0.0
    peak = xs[0]
    mdd = 0.0
    for x in xs:
        if x > peak:
            peak = x
        dd = peak - x
        if dd > mdd:
            mdd = dd
    return mdd

@hotloop
def u70_21_unt_gcd_steps(a: int, b: int) -> int:
    steps = 0
    x = a if a >= 0 else -a
    y = b if b >= 0 else -b
    while y != 0:
        t = x % y
        x = y
        y = t
        steps += 1
    return x + steps

@hotloop
def u70_22_unt_collatz_len(n: int) -> int:
    cur = n
    steps = 0
    while cur > 1 and steps < 500:
        if cur % 2 == 0:
            cur = cur // 2
        else:
            cur = 3 * cur + 1
        steps += 1
    return steps

@hotloop
def u70_23_unt_count_vowels(s: str) -> int:
    cnt = 0
    for ch in s:
        if ch == "a" or ch == "e" or ch == "i" or ch == "o" or ch == "u":
            cnt += 1
    return cnt

@hotloop
def u70_24_unt_prefix_min_sum(xs: list[int]) -> int:
    if not xs:
        return 0
    cur = xs[0]
    tot = 0
    for x in xs:
        if x < cur:
            cur = x
        tot += cur
    return tot

@hotloop
def u70_25_unt_l1_err(a: list[float], b: list[float]) -> float:
    tot = 0.0
    for x, y in zip(a, b):
        d = x - y
        tot += d if d >= 0.0 else -d
    return tot

@hotloop
def u70_26_unt_xor_fold(xs: list[int]) -> int:
    h = 0x5A5A5A5A
    for x in xs:
        h = ((h << 3) ^ (h >> 1) ^ (x & 0xFFFF)) & 0xFFFFFFFF
    return h

@hotloop
def u70_27_unt_upper_digit_code(s: str) -> int:
    u = 0
    d = 0
    for ch in s:
        if "A" <= ch <= "Z":
            u += 1
        elif "0" <= ch <= "9":
            d += 1
    return u * 1000 + d

@hotloop
def u70_28_unt_trapezoid(ys: list[float], h: float) -> float:
    n = len(ys)
    if n < 2:
        return 0.0
    tot = 0.0
    for i in range(n - 1):
        tot += 0.5 * (ys[i] + ys[i + 1]) * h
    return tot
'''

NEG_CONTROLS = [
    ("u70_29_neg_exec", '''from hotloop import hotloop
@hotloop(force_native=True)
def u70_29_neg_exec(s: str) -> int:
    ns = {"v": 0}
    exec(s, ns)
    return int(ns["v"])
'''),
    ("u70_30_neg_async", '''from hotloop import hotloop
@hotloop(force_native=True)
async def u70_30_neg_async(x: int) -> int:
    return x + 1
'''),
    ("u70_31_neg_gen_exp", '''from hotloop import hotloop
@hotloop(force_native=True)
def u70_31_neg_gen_exp(n: int):
    for i in range(n):
        yield i * 2
'''),
    ("u70_32_neg_nested_cls", '''from hotloop import hotloop
@hotloop(force_native=True)
def u70_32_neg_nested_cls(x: int) -> int:
    class Box:
        v: int = 1
    return x + Box().v
'''),
]


def test_alpha70_unfamiliar_32_holdouts() -> None:
    tags = [f"acct_{i % 11}" for i in range(120)]
    tags[5] = "café"
    ks = [i % 9 - 2 for i in range(120)]
    vf = [round(((i * 19) % 71 - 35) * 0.25, 4) for i in range(120)]
    wf = [round(((i * 7) % 13 + 1) * 0.5, 4) for i in range(120)]
    vi = [(i * 13 + 3) % 59 - 29 for i in range(120)]
    # Ensure plenty of zeros in vi for c09 tag<=11 check
    for idx in range(0, 120, 10):
        vi[idx] = 0
    text = "Alpha-70 Report: Order ID 90482 Item ZQ-17aeiou!\n" * 6

    rows = []
    with tempfile.TemporaryDirectory(prefix="a70_u32_") as td:
        fp = Path(td) / "u70_mod.py"
        fp.write_text(HOLDOUT_SRC, encoding="utf-8")
        bp = subprocess.run(
            [sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"],
            cwd=str(REPO), capture_output=True, text=True,
        )
        assert bp.returncode == 0, f"u70_mod build failed:\n{bp.stdout}\n{bp.stderr}"
        sys.path.insert(0, td)
        try:
            import u70_mod as m
            cases = [
                ("u70_01_sfga_sum_sub", (tags, vf), True, False),
                ("u70_02_sfga_minmax", (tags, vf), True, False),
                ("u70_03_sfga_filt_thr", (tags, vf, 0.25), True, False),
                ("u70_04_sfga_cnt_sum", (tags, vf), True, False),
                ("u70_05_sfga_if_in_sub", (tags, vf), True, False),
                ("u70_06_sfga_empty_guard_3", (tags, vf), True, False),
                ("u70_07_dcomp_int_flt_thr", (ks, vf, 0.0), True, False),
                ("u70_08_dcomp_int_flt_nofilt", (ks, vf), True, False),
                ("u70_09_dcomp_str_int_thr", (tags, vi, -5), True, False),
                ("u70_10_dcomp_str_int_lit", (tags, vi), True, False),
                ("u70_11_dcomp_str_flt_thr", (tags, vf, -1.0), True, False),
                ("u70_12_dcomp_str_flt_lit", (tags, vf), True, False),
                ("u70_13_c09_zeros_sq", (vi, 0), True, False),
                ("u70_14_c09_zeros_abs", (vi,), True, False),
                ("u70_15_c09_zeros_lin", (vi,), True, False),
                ("u70_16_wgi_zero_mix", (ks, vi, 3), True, False),
                ("u70_17_unt_dot_f64_pos", (vf, wf), True, True),
                ("u70_18_unt_horner_poly", (vf[:12], 0.5), True, True),
                ("u70_19_unt_count_in_band", (vf, -2.0, 2.0), True, True),
                ("u70_20_unt_max_drawdown", (vf,), True, True),
                ("u70_21_unt_gcd_steps", (1071, 462), True, True),
                ("u70_22_unt_collatz_len", (27,), True, True),
                ("u70_23_unt_count_vowels", (text,), True, True),
                ("u70_24_unt_prefix_min_sum", (vi,), True, True),
                ("u70_25_unt_l1_err", (vf, wf), True, True),
                ("u70_26_unt_xor_fold", (vi,), True, True),
                ("u70_27_unt_upper_digit_code", (text,), True, True),
                ("u70_28_unt_trapezoid", (vf, 0.25), True, True),
            ]
            for name, cargs, expect_nat, unt in cases:
                fn = getattr(m, name)
                got = fn(*cargs)
                exp = fn._original(*cargs)
                if isinstance(exp, float):
                    assert math.isclose(got, exp, rel_tol=1e-12, abs_tol=1e-12) or got == exp, (name, got, exp)
                else:
                    assert got == exp, (name, got, exp)
                bk = fn._last_backend
                if expect_nat:
                    assert bk == "native", f"{name} expected native, got {bk} ({fn._last_fallback_reason})"
                rows.append({"name": name, "backend": bk, "parity_ok": True, "untouched": unt})
        finally:
            sys.path.remove(td)
            sys.modules.pop("u70_mod", None)

    for nm, src_c in NEG_CONTROLS:
        with tempfile.TemporaryDirectory(prefix="a70_u32n_") as td:
            np_p = Path(td) / f"{nm}.py"
            np_p.write_text(src_c, encoding="utf-8")
            bp = subprocess.run(
                [sys.executable, "-m", "hotloop.cli", "build", str(np_p), "--no-verify"],
                cwd=str(REPO), capture_output=True, text=True,
            )
            if nm == "u70_29_neg_exec":
                if bp.returncode == 0:
                    sys.path.insert(0, td)
                    try:
                        import u70_29_neg_exec as ne
                        assert ne.u70_29_neg_exec("v = 7") == 7
                        assert ne.u70_29_neg_exec._last_backend == "python_fallback_semantics"
                    finally:
                        sys.path.remove(td)
                        sys.modules.pop("u70_29_neg_exec", None)
                    rows.append({"name": nm, "backend": "python_fallback_semantics", "parity_ok": True, "untouched": False})
                else:
                    rows.append({"name": nm, "backend": "compile_rejected", "parity_ok": True, "untouched": False})
            else:
                assert bp.returncode != 0, f"{nm} unexpectedly compiled"
                rows.append({"name": nm, "backend": "compile_rejected", "parity_ok": True, "untouched": False})

    assert len(rows) == 32
    LEDGER_OUT.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "new_count": len(rows),
        "prior_cumulative": 856,
        "cumulative_total": 856 + len(rows),
        "native_count": sum(1 for r in rows if r["backend"] == "native"),
        "untouched_count": sum(1 for r in rows if r["untouched"]),
        "untouched_native": sum(1 for r in rows if r["untouched"] and r["backend"] == "native"),
        "compile_rejected_neg_controls": sum(1 for r in rows if r["backend"] == "compile_rejected"),
        "all_parity_ok": all(r["parity_ok"] for r in rows),
        "rows": rows,
    }
    LEDGER_OUT.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
