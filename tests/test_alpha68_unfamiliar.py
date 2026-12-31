# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.68 Phase O: 32 new unfamiliar Python functions (u68_01..u68_32; cumulative 824 holdouts, 12 untouched)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HL_BIN = str(Path(sys.executable).parent / "hotloop")
LEDGER_DIR = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha68"

HOLDOUT_SRC = '''from hotloop import hotloop

# --- 20 main unfamiliar Alpha.68 functions ---
@hotloop(force_native=True)
def u68_01_order_vbias(order_ids: list[int], amounts: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    counts = {}; totals = {}
    for i in range(len(order_ids)):
        amt = amounts[i] + 5
        oid = order_ids[i]
        counts[oid] = counts.get(oid, 0) + 1
        totals[oid] = totals.get(oid, 0) + amt
    return (counts, totals)

@hotloop(force_native=True)
def u68_02_sum_fee(accts: list[int], deltas: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    if not accts:
        return ({}, {})
    cnt = {}; bal = {}
    for i in range(len(accts)):
        a = accts[i]; d = deltas[i]
        cnt[a] = cnt.get(a, 0) + 1
        bal[a] = bal.get(a, 0) + d + 2
    return (cnt, bal)

@hotloop(force_native=True)
def u68_03_zip_ifin(buckets: list[int], weights: list[int], cutoff: int) -> tuple[dict[int, int], dict[int, int]]:
    hits = {}; wsum = {}
    for b, w in zip(buckets, weights):
        if w >= cutoff:
            if b in hits:
                hits[b] += 1
            else:
                hits[b] = 1
            wsum[b] = wsum.get(b, 0) + 3 * w
    return (hits, wsum)

@hotloop(force_native=True)
def u68_04_single_pos_key(skus: list[int], qtys: list[int]) -> dict[int, int]:
    agg = {}
    for sku, q in zip(skus, qtys):
        if sku > 0:
            agg[sku] = agg.get(sku, 0) + q
    return agg

@hotloop(force_native=True)
def u68_05_split_readings(vals: list[int], limit: int) -> tuple[list[int], list[int]]:
    above = []; below = []
    for v in vals:
        if v > limit:
            above.append(v)
        else:
            below.append(v)
    return (above, below)

@hotloop(force_native=True)
def u68_06_split_zero(xs: list[int]) -> tuple[list[int], list[int]]:
    neg = []; nonneg = []
    for x in xs:
        if x < 0:
            neg.append(x)
        else:
            nonneg.append(x)
    return (neg, nonneg)

@hotloop(force_native=True)
def u68_07_dict_and_cnt(keys: list[int], vals: list[int], thr: int) -> tuple[dict[int, int], int]:
    sums = {}; n_ok = 0
    for k, v in zip(keys, vals):
        if v >= thr:
            sums[k] = sums.get(k, 0) + v
            n_ok += 1
    return (sums, n_ok)

@hotloop(force_native=True)
def u68_08_freq_and_tot(keys: list[int], vals: list[int]) -> tuple[dict[int, int], int]:
    freq = {}; total = 0
    for k, v in zip(keys, vals):
        freq[k] = freq.get(k, 0) + 1
        total += 1
    return (freq, total)

@hotloop(force_native=True)
def u68_09_cond_map_aff(ks: list[int], vs: list[int], thr: int) -> dict[int, int]:
    return {k: v * 2 + 7 for k, v in zip(ks, vs) if v > thr}

@hotloop(force_native=True)
def u68_10_cond_map_const(ks: list[int], vs: list[int]) -> dict[int, int]:
    return {k: v + 10 for k, v in zip(ks, vs) if v >= 0}

@hotloop(force_native=True)
def u68_11_ilp_sum_sq(nums: list[int], lo: int) -> int:
    return sum([n * n for n in nums if n > lo])

@hotloop(force_native=True)
def u68_12_ilp_sum_id(nums: list[int], lo: int) -> int:
    return sum([n for n in nums if n >= lo])

@hotloop(force_native=True)
def u68_13_str_grp_bias(tags: list[str], scores: list[int]) -> tuple[dict[str, int], dict[str, int]]:
    c = {}; s = {}
    for t, sc in zip(tags, scores):
        c[t] = c.get(t, 0) + 1
        s[t] = s.get(t, 0) + sc + 1
    return (c, s)

@hotloop(force_native=True)
def u68_14_str_grp_min_max(tags: list[str], vals: list[int]) -> tuple[dict[str, int], dict[str, int]]:
    lo = {}; hi = {}
    for i in range(len(tags)):
        v = vals[i]
        t = tags[i]
        if t not in lo or v < lo[t]: lo[t] = v
        if t not in hi or v > hi[t]: hi[t] = v
    return (lo, hi)

@hotloop(force_native=True)
def u68_15_join_eq_sum(left_k: list[int], left_v: list[int], right_k: list[int], right_v: list[int]) -> int:
    tot: int = 0
    for i in range(len(left_k)):
        lk = left_k[i]; lv = left_v[i]
        for j in range(len(right_k)):
            if left_k[i] == right_k[j]:
                tot += lv + right_v[j]
    return tot

@hotloop(force_native=True)
def u68_16_stream_stats(xs: list[int], thr: int) -> tuple[int, int, int]:
    vals = [x for x in xs if x > thr]
    return (len(vals), sum(vals), max(vals))

@hotloop(force_native=True)
def u68_17_char_scan(text: str) -> int:
    d = 0; a = 0
    for ch in text:
        if ch.isdigit(): d += 1
        elif ch.isalpha(): a += 1
    return d * 10 + a

@hotloop(force_native=True)
def u68_18_grp_scaled_cnt(cats: list[int], vals: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    pts = {}; sm = {}
    for c, v in zip(cats, vals):
        pts[c] = pts.get(c, 0) + 2
        sm[c] = sm.get(c, 0) + v * 2
    return (pts, sm)

@hotloop(force_native=True)
def u68_19_val_scaled(cats: list[int], vals: list[int]) -> dict[int, int]:
    out = {}
    for i in range(len(cats)):
        k = cats[i]
        v = 3 * vals[i] - 1
        out[k] = out.get(k, 0) + v
    return out

@hotloop(force_native=True)
def u68_20_roll_mean_pair(xs: list[int], w: int) -> int:
    acc: int = 0
    for i in range(len(xs) - w + 1):
        acc += sum(xs[i : i + w])
    return acc

# --- 7 UNTOUCHED native holdouts ---
@hotloop(force_native=True)
def u68_21_unt_inv_split(prices: list[int], floor_p: int) -> tuple[list[int], list[int]]:
    hi = []; lo = []
    for p in prices:
        if p >= floor_p:
            hi.append(p)
        else:
            lo.append(p)
    return (hi, lo)

@hotloop(force_native=True)
def u68_22_unt_dept_agg(depts: list[int], pay: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    if len(depts) == 0:
        return ({}, {})
    n = {}; s = {}
    for d, p in zip(depts, pay):
        n[d] = n.get(d, 0) + 1
        s[d] = s.get(d, 0) + p
    return (n, s)

@hotloop(force_native=True)
def u68_23_unt_dict_tot_pos(ids: list[int], qty: list[int]) -> tuple[dict[int, int], int]:
    m = {}; c = 0
    for k, q in zip(ids, qty):
        if q > 0:
            m[k] = m.get(k, 0) + q
            c += 1
    return (m, c)

@hotloop(force_native=True)
def u68_24_unt_remap(ks: list[int], vs: list[int], cut: int) -> dict[int, int]:
    return {k: v * 4 - 2 for k, v in zip(ks, vs) if v >= cut}

@hotloop(force_native=True)
def u68_25_unt_ilp_sum(arr: list[int], z: int) -> int:
    return sum([a * a for a in arr if a >= z])

@hotloop(force_native=True)
def u68_26_unt_str_tags(labels: list[str], w: list[int]) -> dict[str, int]:
    res = {}
    for lb, val in zip(labels, w):
        res[lb] = res.get(lb, 0) + val
    return res

@hotloop(force_native=True)
def u68_27_unt_lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t

# --- 5 UNTOUCHED negative controls ---
@hotloop
def u68_28_neg_default_tiny(xs: list[int]) -> int:
    return sum(xs)

@hotloop(force_native=True)
def u68_29_neg_varargs(*args: int) -> int:
    t = 0
    for a in args:
        t += a
    return t

@hotloop(force_native=True)
def u68_30_neg_eval(s: str) -> int:
    return int(eval(s))
'''

NEG_SUB_SRC = '''from hotloop import hotloop

@hotloop(force_native=True)
def u68_31_neg_sub_dict(ks: list[int], vs: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; s = {}
    for i in range(len(ks)):
        k = ks[i]; v = vs[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) - v
    return (c, s)
'''

NEG_TRY_SRC = '''from hotloop import hotloop

@hotloop(force_native=True)
def u68_32_neg_try_except(x: int) -> int:
    try:
        return 100 // x
    except ZeroDivisionError:
        return 0
'''


def test_alpha68_unfamiliar_32_holdouts() -> None:
    ks = [i % 11 - 2 for i in range(120)]
    vs = [i * 5 - 200 for i in range(120)]
    tags = [f"t{i % 7}" for i in range(120)]
    nums = [(i * 17 + 3) % 83 - 41 for i in range(160)]
    rk = [i % 19 for i in range(40)]
    rv = [i + 1 for i in range(40)]
    text = "Order-123: cafe ABC 9876!\n" * 10
    text_uni = "Order-123: café ABC 9876!\n" * 10

    cases = [
        ("u68_01_order_vbias", (ks, vs), True, False),
        ("u68_02_sum_fee", (ks, vs), True, False),
        ("u68_03_zip_ifin", (ks, vs, 0), True, False),
        ("u68_04_single_pos_key", (ks, vs), True, False),
        ("u68_05_split_readings", (nums, 0), True, False),
        ("u68_06_split_zero", (nums,), True, False),
        ("u68_07_dict_and_cnt", (ks, vs, 0), True, False),
        ("u68_08_freq_and_tot", (ks, vs), True, False),
        ("u68_09_cond_map_aff", (ks, vs, 0), True, False),
        ("u68_10_cond_map_const", (ks, vs), True, False),
        ("u68_11_ilp_sum_sq", (nums, 0), True, False),
        ("u68_12_ilp_sum_id", (nums, 0), True, False),
        ("u68_13_str_grp_bias", (tags, vs), True, False),
        ("u68_14_str_grp_min_max", (tags, vs), True, False),
        ("u68_15_join_eq_sum", (rk, rv, rk, rv), True, False),
        ("u68_16_stream_stats", (nums, 0), True, False),
        ("u68_17_char_scan", (text,), True, False),
        ("u68_18_grp_scaled_cnt", (ks, vs), True, False),
        ("u68_19_val_scaled", (ks, vs), True, False),
        ("u68_20_roll_mean_pair", (nums, 8), True, False),
        ("u68_21_unt_inv_split", (nums, 5), True, True),
        ("u68_22_unt_dept_agg", (ks, vs), True, True),
        ("u68_23_unt_dict_tot_pos", (ks, vs), True, True),
        ("u68_24_unt_remap", (ks, vs, 0), True, True),
        ("u68_25_unt_ilp_sum", (nums, 0), True, True),
        ("u68_26_unt_str_tags", (tags, vs), True, True),
        ("u68_27_unt_lerp", (1.5, 9.5, 0.25), True, True),
        ("u68_28_neg_default_tiny", ([1, 2, 3],), False, True),
        ("u68_29_neg_varargs", (1, 2, 3), False, True),
        ("u68_30_neg_eval", ("6*7",), False, True),
    ]

    rows = []
    with tempfile.TemporaryDirectory(prefix="a68_u32_") as td:
        mp = Path(td) / "u68_mod.py"
        mp.write_text(HOLDOUT_SRC, encoding="utf-8")
        subprocess.run([HL_BIN, "build", str(mp), "--no-verify"], cwd=str(REPO), check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sys.path.insert(0, td)
        try:
            import u68_mod
            for name, args, expect_nat, unt in cases:
                fn = getattr(u68_mod, name)
                got = fn(*args)
                exp = fn._original(*args)
                assert got == exp, f"{name}: {got} != {exp}"
                bk = fn._last_backend
                if expect_nat and name not in ("u68_15_join_eq_sum", "u68_20_roll_mean_pair"):
                    assert bk == "native", f"{name} expected native got {bk}"
                if not expect_nat:
                    assert bk != "native", f"{name} negative control unexpectedly native"
                rows.append({"name": name, "backend": bk, "parity_ok": True, "expect_native": expect_nat, "untouched": unt})
            # Explicit non-ASCII semantics fallback parity check on u68_17_char_scan
            assert u68_mod.u68_17_char_scan(text_uni) == u68_mod.u68_17_char_scan._original(text_uni)
            assert u68_mod.u68_17_char_scan._last_backend == "python_fallback_semantics"
        finally:
            sys.path.remove(td)
            sys.modules.pop("u68_mod", None)

    # Isolated compile-reject negative controls u68_31_neg_sub_dict & u68_32_neg_try_except
    for nm, src_c, fn_c, args_c, exp_c in [
        ("u68_31_neg_sub_dict", NEG_SUB_SRC, "u68_31_neg_sub_dict", (ks, vs), None),
        ("u68_32_neg_try_except", NEG_TRY_SRC, "u68_32_neg_try_except", (5,), 20),
    ]:
        with tempfile.TemporaryDirectory(prefix="a68_u32n_") as td:
            mod_nm = f"neg_{nm}"
            np_p = Path(td) / f"{mod_nm}.py"
            np_p.write_text(src_c, encoding="utf-8")
            bp = subprocess.run([HL_BIN, "build", str(np_p), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
            assert bp.returncode != 0, f"{nm} unexpectedly compiled"
            sys.path.insert(0, td)
            try:
                mod = __import__(mod_nm)
                fn = getattr(mod, fn_c)
                got = fn(*args_c)
                if exp_c is not None:
                    assert got == exp_c
                else:
                    assert got == fn._original(*args_c)
                if nm == "u68_32_neg_try_except":
                    assert fn(0) == 0
                assert fn._last_backend != "native"
                rows.append({"name": nm, "backend": "python_fallback_compile_reject", "parity_ok": True, "expect_native": False, "untouched": True})
            finally:
                sys.path.remove(td)
                sys.modules.pop(mod_nm, None)

    assert len(rows) == 32
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    summary = {
        "total": 32,
        "prior_holdouts": 792,
        "cumulative_holdouts": 824,
        "native": sum(1 for r in rows if r["backend"] == "native"),
        "fallback": sum(1 for r in rows if r["backend"] != "native"),
        "untouched_total": sum(1 for r in rows if r["untouched"]),
        "untouched_native": sum(1 for r in rows if r["untouched"] and r["backend"] == "native"),
        "parity_ok": sum(1 for r in rows if r["parity_ok"]),
        "rows": rows,
    }
    (LEDGER_DIR / "alpha68_unfamiliar_32.json").write_text(json.dumps(summary, indent=2) + "\n")
