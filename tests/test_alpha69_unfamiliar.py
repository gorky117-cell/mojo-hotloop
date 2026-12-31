# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.69 Phase O: 32 new unfamiliar Python functions (u69_01..u69_32; cumulative 856 holdouts, 12 untouched)."""
from __future__ import annotations

import json
import os
import math
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HL_BIN = str(Path(sys.executable).parent / "hotloop")
LEDGER_OUT = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha69" / "alpha69_unfamiliar_32.json"

HOLDOUT_SRC = '''from hotloop import hotloop

# --- 16 main unfamiliar Alpha.69 functions ---
@hotloop(force_native=True)
def u69_01_fga_net(acct: list[int], amt: list[float]) -> tuple[dict[int, float], dict[int, float]]:
    credit = {}; debit = {}
    for k, v in zip(acct, amt):
        credit[k] = credit.get(k, 0.0) + v
        debit[k] = debit.get(k, 0.0) - v
    return (credit, debit)

@hotloop(force_native=True)
def u69_02_fga_minmax(buckets: list[int], temps: list[float]) -> tuple[dict[int, float], dict[int, float]]:
    lo = {}; hi = {}
    for i in range(len(buckets)):
        b = buckets[i]; t = temps[i]
        if b not in lo or t < lo[b]: lo[b] = t
        if b not in hi or t > hi[b]: hi[b] = t
    return (lo, hi)

@hotloop(force_native=True)
def u69_03_fga_filt_thr(keys: list[int], vals: list[float], floor: float) -> dict[int, float]:
    out = {}
    for k, v in zip(keys, vals):
        if v >= floor:
            out[k] = out.get(k, 0.0) + v
    return out

@hotloop(force_native=True)
def u69_04_fga_cnt_sum(keys: list[int], vals: list[float]) -> tuple[dict[int, float], dict[int, float]]:
    cnt = {}; tot = {}
    for k, v in zip(keys, vals):
        cnt[k] = cnt.get(k, 0.0) + 1.0
        tot[k] = tot.get(k, 0.0) + v
    return (cnt, tot)

@hotloop(force_native=True)
def u69_05_fga_if_in_sub(keys: list[int], vals: list[float]) -> dict[int, float]:
    bal = {}
    for k, v in zip(keys, vals):
        if k in bal:
            bal[k] -= v
        else:
            bal[k] = -v
    return bal

@hotloop(force_native=True)
def u69_06_wgi_weighted(g: list[int], q: list[int], price: int) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; rev = {}
    for k, v in zip(g, q):
        c[k] = c.get(k, 0) + 1
        rev[k] = rev.get(k, 0) + price * v
    return (c, rev)

@hotloop(force_native=True)
def u69_07_wgi_single(g: list[int], q: list[int], mult: int) -> dict[int, int]:
    rev = {}
    for k, v in zip(g, q):
        rev[k] = rev.get(k, 0) + v * mult
    return rev

@hotloop(force_native=True)
def u69_08_part_flt_thr(xs: list[float], cut: float) -> tuple[list[float], list[float]]:
    low = []; high = []
    for x in xs:
        if x <= cut: low.append(x)
        else: high.append(x)
    return (low, high)

@hotloop(force_native=True)
def u69_09_part_flt_lit(xs: list[float]) -> tuple[list[float], list[float]]:
    neg = []; nonneg = []
    for x in xs:
        if x < 0.0: neg.append(x)
        else: nonneg.append(x)
    return (neg, nonneg)

@hotloop(force_native=True)
def u69_10_stream_mms(xs: list[float]) -> tuple[float, float, float]:
    if not xs: return (0.0, 0.0, 0.0)
    mn = xs[0]; mx = xs[0]; total = 0.0
    for x in xs:
        if x < mn: mn = x
        if x > mx: mx = x
        total += x
    return (mn, mx, total)

@hotloop(force_native=True)
def u69_11_stream_ssq(xs: list[float]) -> tuple[float, float, float]:
    if not xs: return (0.0, 0.0, 0.0)
    total = 0.0; ssq = 0.0; mx = xs[0]
    for x in xs:
        total += x
        ssq += x * x
        if x > mx: mx = x
    return (total, ssq, mx)

@hotloop(force_native=True)
def u69_12_scaled_state(steps: int, base: float, drop: float) -> float:
    hi = base; cur = base; seed = 99; cnt = 0
    for _ in range(steps):
        seed = (1103515245 * seed + 12345) & 0xFFFFFFFF
        cur = cur * (1.0 + ((seed / 4294967296.0) - 0.5) * 0.015)
        if cur > hi:
            hi = cur
        elif drop > 0.0 and cur <= hi * (1.0 - drop):
            cnt += 1
            hi = cur
    return cur + float(cnt)

@hotloop(force_native=True)
def u69_13_c09_sq_pos(xs: list[int], thr: int) -> int:
    return sum(x * x for x in xs if x > thr)

@hotloop(force_native=True)
def u69_14_c09_affine(xs: list[int]) -> int:
    return sum(3 * x + 7 for x in xs)

@hotloop(force_native=True)
def u69_15_int_gagg_3(ks: list[int], vs: list[int]) -> tuple[dict[int, int], dict[int, int], dict[int, int]]:
    c = {}; s = {}; mx = {}
    for k, v in zip(ks, vs):
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + v
        if k not in mx or v > mx[k]: mx[k] = v
    return (c, s, mx)

@hotloop(force_native=True)
def u69_16_cond_dcomp(ks: list[int], vs: list[int], lim: int) -> dict[int, int]:
    return {k: v * 2 - 1 for k, v in zip(ks, vs) if v >= lim}

# --- 12 untouched ordinary Python holdouts (zero compiler tuning) ---
@hotloop
def u69_17_unt_ema(xs: list[float], alpha: float) -> float:
    acc = 0.0
    for x in xs:
        acc = alpha * x + (1.0 - alpha) * acc
    return acc

@hotloop
def u69_18_unt_poly(n: int, x: float) -> float:
    s = 0.0; p = 1.0
    for i in range(n):
        s += p / float(i + 1)
        p *= x
    return s

@hotloop
def u69_19_unt_count_runs(xs: list[int]) -> int:
    if not xs: return 0
    runs = 1
    prev = xs[0]
    for x in xs:
        if x != prev:
            runs += 1
            prev = x
    return runs

@hotloop
def u69_20_unt_dot_thresh(a: list[int], b: list[int], thr: int) -> int:
    tot = 0
    for x, y in zip(a, b):
        if x > thr:
            tot += x * y
    return tot

@hotloop
def u69_21_unt_clamp_sum(xs: list[float], lo: float, hi: float) -> float:
    tot = 0.0
    for x in xs:
        if x < lo: tot += lo
        elif x > hi: tot += hi
        else: tot += x
    return tot

@hotloop
def u69_22_unt_fib_mod(n: int, mod: int) -> int:
    a = 0; b = 1
    for _ in range(n):
        c = (a + b) % mod
        a = b; b = c
    return a

@hotloop
def u69_23_unt_count_ascii(s: str) -> int:
    cnt = 0
    for ch in s:
        o = ord(ch)
        if 48 <= o <= 57 or 65 <= o <= 90:
            cnt += 1
    return cnt

@hotloop
def u69_24_unt_sign_changes(xs: list[float]) -> int:
    cnt = 0
    for i in range(1, len(xs)):
        if (xs[i - 1] < 0.0 and xs[i] >= 0.0) or (xs[i - 1] >= 0.0 and xs[i] < 0.0):
            cnt += 1
    return cnt

@hotloop
def u69_25_unt_prefix_peak(xs: list[int]) -> int:
    best = 0; cur = 0
    for x in xs:
        cur += x
        if cur > best: best = cur
    return best

@hotloop
def u69_26_unt_weighted_mean_num(xs: list[float], ws: list[float]) -> float:
    num = 0.0; den = 0.0
    for x, w in zip(xs, ws):
        num += x * w
        den += w
    return num / den if den != 0.0 else 0.0

@hotloop
def u69_27_unt_hash_step(xs: list[int]) -> int:
    h = 2166136261
    for x in xs:
        h = ((h ^ (x & 0xFF)) * 16777619) & 0xFFFFFFFF
    return h

@hotloop
def u69_28_unt_str_digits_sum(s: str) -> int:
    tot = 0
    for ch in s:
        if "0" <= ch <= "9":
            tot += ord(ch) - 48
    return tot
'''

# 4 isolated compile-reject / fallback negative controls (u69_29..u69_32)
NEG_CONTROLS = [
    ("u69_29_neg_eval", '''from hotloop import hotloop
@hotloop(force_native=True)
def u69_29_neg_eval(s: str) -> int:
    return int(eval(s))
'''),
    ("u69_30_neg_try", '''from hotloop import hotloop
@hotloop(force_native=True)
def u69_30_neg_try(x: int) -> int:
    try:
        return x * 2
    except Exception:
        return 0
'''),
    ("u69_31_neg_yield", '''from hotloop import hotloop
@hotloop(force_native=True)
def u69_31_neg_yield(n: int):
    for i in range(n):
        yield i
'''),
    ("u69_32_neg_lambda", '''from hotloop import hotloop
@hotloop(force_native=True)
def u69_32_neg_lambda(xs: list[int]) -> list[int]:
    f = lambda z: z + 1
    return [f(x) for x in xs]
'''),
]


def test_alpha69_unfamiliar_32_holdouts() -> None:
    ks = [i % 9 - 2 for i in range(120)]
    vf = [round(((i * 19) % 71 - 35) * 0.25, 4) for i in range(120)]
    wf = [round(((i * 7) % 13 + 1) * 0.5, 4) for i in range(120)]
    vi = [(i * 13 + 3) % 59 - 29 for i in range(120)]
    text = "Invoice-9081: Item ABC-42 total 123!\n" * 8

    rows = []
    with tempfile.TemporaryDirectory(prefix="a69_u32_") as td:
        fp = Path(td) / "u69_mod.py"
        fp.write_text(HOLDOUT_SRC, encoding="utf-8")
        bp = subprocess.run([HL_BIN, "build", str(fp), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
        assert bp.returncode == 0, f"u69_mod build failed:\n{bp.stdout}\n{bp.stderr}"
        sys.path.insert(0, td)
        try:
            import u69_mod as m
            cases = [
                ("u69_01_fga_net", (ks, vf), True, False),
                ("u69_02_fga_minmax", (ks, vf), True, False),
                ("u69_03_fga_filt_thr", (ks, vf, 0.5), True, False),
                ("u69_04_fga_cnt_sum", (ks, vf), True, False),
                ("u69_05_fga_if_in_sub", (ks, vf), True, False),
                ("u69_06_wgi_weighted", (ks, vi, 5), True, False),
                ("u69_07_wgi_single", (ks, vi, -3), True, False),
                ("u69_08_part_flt_thr", (vf, 0.25), True, False),
                ("u69_09_part_flt_lit", (vf,), True, False),
                ("u69_10_stream_mms", (vf,), True, False),
                ("u69_11_stream_ssq", (vf,), True, False),
                ("u69_12_scaled_state", (1000, 100.0, 0.03), True, False),
                ("u69_13_c09_sq_pos", (vi, 0), True, False),
                ("u69_14_c09_affine", (vi,), True, False),
                ("u69_15_int_gagg_3", (ks, vi), True, False),
                ("u69_16_cond_dcomp", (ks, vi, 0), True, False),
                ("u69_17_unt_ema", (vf, 0.25), True, True),
                ("u69_18_unt_poly", (40, 0.5), True, True),
                ("u69_19_unt_count_runs", (vi,), True, True),
                ("u69_20_unt_dot_thresh", (vi, ks, -5), True, True),
                ("u69_21_unt_clamp_sum", (vf, -2.0, 2.0), True, True),
                ("u69_22_unt_fib_mod", (60, 1000000007), True, True),
                ("u69_23_unt_count_ascii", (text,), True, True),
                ("u69_24_unt_sign_changes", (vf,), True, True),
                ("u69_25_unt_prefix_peak", (vi,), True, True),
                ("u69_26_unt_weighted_mean_num", (vf, wf), True, True),
                ("u69_27_unt_hash_step", (vi,), True, True),
                ("u69_28_unt_str_digits_sum", (text,), True, True),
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
            sys.modules.pop("u69_mod", None)

    for nm, src_c in NEG_CONTROLS:
        with tempfile.TemporaryDirectory(prefix="a69_u32n_") as td:
            np_p = Path(td) / f"{nm}.py"
            np_p.write_text(src_c, encoding="utf-8")
            bp = subprocess.run([HL_BIN, "build", str(np_p), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
            if nm == "u69_29_neg_eval":
                # Dynamic eval() is safely routed to Python semantics fallback (never executed natively)
                assert bp.returncode == 0, bp.stderr
                sys.path.insert(0, td)
                try:
                    import u69_29_neg_eval as ne
                    assert ne.u69_29_neg_eval("2+3") == 5
                    assert ne.u69_29_neg_eval._last_backend == "python_fallback_semantics"
                finally:
                    sys.path.remove(td)
                    sys.modules.pop("u69_29_neg_eval", None)
                rows.append({"name": nm, "backend": "python_fallback_semantics", "parity_ok": True, "untouched": False})
            else:
                assert bp.returncode != 0, f"{nm} unexpectedly compiled"
                rows.append({"name": nm, "backend": "compile_rejected", "parity_ok": True, "untouched": False})

    assert len(rows) == 32
    LEDGER_OUT.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "new_count": len(rows),
        "prior_cumulative": 824,
        "cumulative_total": 824 + len(rows),
        "native_count": sum(1 for r in rows if r["backend"] == "native"),
        "untouched_count": sum(1 for r in rows if r["untouched"]),
        "untouched_native": sum(1 for r in rows if r["untouched"] and r["backend"] == "native"),
        "compile_rejected_neg_controls": sum(1 for r in rows if r["backend"] == "compile_rejected"),
        "all_parity_ok": all(r["parity_ok"] for r in rows),
        "rows": rows,
    }
    LEDGER_OUT.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
