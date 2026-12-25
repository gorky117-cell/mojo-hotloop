"""Alpha.57 frozen unfamiliar holdout cohort (32 unique functions; 440 -> 472 cumulative unique).

All 32 execute directly inside pytest (plus ASan/UBSan and HOTLOOP_NO_AVX2=1 suites).
Covers dual-dtype np.ndarray (f64/i64), consecutive loop fusion, repeated .index(q) map,
rolling extrema pair, multi-reduction fusion, periodic/arith O(1), dict single-probe,
comprehension fusion, multilingual Unicode, and intentional negative/fallback controls.
"""
from __future__ import annotations

import array
import math
import pathlib
import random
import subprocess
import sys
import warnings

import numpy as np
import pytest

PY = sys.executable

HOLDOUT_57_SRC = r'''
import math
import numpy as np
from hotloop import hotloop

# 1-5: dual-dtype np.ndarray (float64 + int64)
@hotloop
def h57_01_nd_dual_span_sum(xs: np.ndarray) -> float:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop
def h57_02_nd_dual_count_neg(xs: np.ndarray) -> int:
    c = 0
    for x in xs:
        if x < 0:
            c += 1
    return c

@hotloop
def h57_03_nd_dual_dot(a: np.ndarray, b: np.ndarray) -> float:
    s = 0.0
    for i in range(len(a)):
        s += a[i] * b[i]
    return s

@hotloop
def h57_04_nd_dual_any_big(xs: np.ndarray) -> bool:
    for x in xs:
        if x > 500:
            return True
    return False

@hotloop
def h57_05_nd_dual_energy_f(xs: np.ndarray) -> float:
    s = 0.0
    for x in xs:
        s += x * x
    return s

# 6-10: consecutive pure read-only loop fusion (including E+F composition)
@hotloop
def h57_06_fuse_tri_nd(xs: np.ndarray) -> float:
    pos = 0
    for x in xs:
        if x > 0:
            pos += 1
    neg = 0
    for y in xs:
        if y < 0:
            neg += 1
    tot = 0.0
    for z in xs:
        tot += z
    return tot + pos - neg

@hotloop(force_native=True)
def h57_07_fuse_list_thresh(xs: list[int], t: int) -> int:
    hi = 0
    for x in xs:
        if x >= t:
            hi += x
    lo = 0
    for x in xs:
        if x < -t:
            lo += 1
    return hi + lo

@hotloop
def h57_08_fuse_f64_only(xs: list[float]) -> float:
    s = 0.0
    for x in xs:
        s += x
    sq = 0.0
    for x in xs:
        sq += x * x
    return sq - s

@hotloop(force_native=True)
def h57_09_fuse_abs_sum(xs: list[int]) -> int:
    a = 0
    for x in xs:
        a += abs(x)
    b = 0
    for x in xs:
        if x % 2 == 0 if False else x > 10:
            b += 1
    return a + b

@hotloop(force_native=True)
def h57_10_fuse_dep_reject(xs: list[int]) -> int:
    s = 0
    for x in xs:
        s += x
    c = 0
    for x in xs:
        if x > s:
            c += 1
    return c

# 11-15: repeated 1-arg seq.index(q) lazy first-occurrence map & C9/C1
@hotloop(force_native=True)
def h57_11_idx_map_sum(vocab: list[int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += vocab.index(q)
    return t

@hotloop(force_native=True)
def h57_12_idx_map_weighted(vocab: list[int], qs: list[int]) -> int:
    t = 0
    for i in range(len(qs)):
        t += (i + 1) * vocab.index(qs[i])
    return t

@hotloop(force_native=True)
def h57_13_hist_count_sum(xs: list[int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += xs.count(q)
    return t

@hotloop(force_native=True)
def h57_14_mem_set_hits(items: list[int], allow: list[int]) -> int:
    c = 0
    for x in items:
        if x in allow:
            c += 1
    return c

@hotloop(force_native=True)
def h57_15_idx_start_no_hoist(vocab: list[int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += vocab.index(q, 1)
    return t

# 16-20: sliding-window pair / prefix / arith O(1)
@hotloop(force_native=True)
def h57_16_swep_spread(xs: list[int], w: int) -> int:
    t = 0
    for i in range(0, len(xs) - w + 1):
        lo = min(xs[i : i + w])
        hi = max(xs[i : i + w])
        t += hi - lo
    return t

@hotloop(force_native=True)
def h57_17_sw_sum_peak(xs: list[int], w: int) -> int:
    best = 0
    for i in range(0, len(xs) - w + 1):
        s = sum(xs[i : i + w])
        if s > best:
            best = s
    return best

@hotloop(force_native=True)
def h57_18_prefix_gt(xs: list[int], thr: int) -> int:
    tot = 0
    for i in range(1, len(xs) + 1):
        c = 0
        for j in range(0, i):
            if xs[j] > thr:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def h57_19_periodic_mod(n: int, m: int, r: int) -> int:
    c = 0
    for i in range(n):
        if i % m == r:
            c += 1
    return c

@hotloop(force_native=True)
def h57_20_arith_sq(n: int) -> int:
    s = 0
    for i in range(n):
        s += i * i
    return s

# 21-24: local dict single-probe & comprehension fusion
@hotloop(force_native=True)
def h57_21_dict_freq(xs: list[int]) -> int:
    d: dict[int, int] = {}
    for x in xs:
        if x in d:
            d[x] = d[x] + 1
        else:
            d[x] = 1
    return len(d)

@hotloop(force_native=True)
def h57_22_dict_max_val(xs: list[int]) -> int:
    d: dict[int, int] = {}
    for x in xs:
        d[x] = d[x] + 1 if x in d else 1
    best = 0
    for k in d:
        if d[k] > best:
            best = d[k]
    return best

@hotloop(force_native=True)
def h57_23_comp_sum_sq(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def h57_24_comp_any_big(xs: list[int], thr: int) -> bool:
    return any([x > thr for x in xs])

# 25-28: multilingual Unicode & string kernels
@hotloop(force_native=True)
def h57_25_devanagari_nonascii(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop(force_native=True)
def h57_26_cjk_delim_cnt(s: str) -> int:
    return s.count("、") + s.count("。") + s.count(";")

@hotloop(force_native=True)
def h57_27_emoji_len_match(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) > 65535:
            c += 1
    return c

@hotloop(force_native=True)
def h57_28_ascii_collapse_ws(s: str) -> str:
    return " ".join(s.split())

# 29-32: intentional fallback / negative / boundary controls
@hotloop
def h57_29_neg_div_nd(xs: np.ndarray) -> float:
    return sum(xs) / len(xs)

@hotloop
def h57_30_neg_tiny_scalar(a: int, b: int) -> int:
    return a * 3 + b

@hotloop
def h57_31_neg_empty_minmax(xs: np.ndarray) -> float:
    return max(xs) - min(xs)
'''

HOLDOUT_57_FB_SRC = r'''
from hotloop import hotloop

@hotloop
def h57_32_neg_dyn_eval(x: int) -> int:
    return int(str(x)[::-1]) if x >= 0 else -int(str(-x)[::-1])
'''


def test_alpha57_unfamiliar_32_holdouts(tmp_path: pathlib.Path) -> None:
    mod_p = tmp_path / "holdouts_a57.py"
    mod_p.write_text(HOLDOUT_57_SRC, encoding="utf-8")
    fb_p = tmp_path / "holdouts_a57_fb.py"
    fb_p.write_text(HOLDOUT_57_FB_SRC, encoding="utf-8")
    b = subprocess.run([PY, "-m", "hotloop.cli", "build", str(mod_p)], capture_output=True, text=True)
    assert b.returncode == 0, f"holdouts_a57 build failed:\n{b.stdout[-2500:]}\n{b.stderr[-2500:]}"

    sys.path.insert(0, str(tmp_path))
    try:
        import importlib
        M = importlib.import_module("holdouts_a57")
        MF = importlib.import_module("holdouts_a57_fb")
        rng = random.Random(5757)
        xf = np.linspace(-25.0, 75.0, 1200, dtype=np.float64)
        xf2 = np.linspace(0.5, 2.5, 1200, dtype=np.float64)
        xi = np.arange(-400, 800, dtype=np.int64)
        xi2 = np.arange(1, 1201, dtype=np.int64)
        xs_i = [rng.randint(-100, 200) for _ in range(800)]
        xs_f = [rng.uniform(-50.0, 50.0) for _ in range(800)]
        vocab = [k % 150 for k in range(600)]
        qs = [rng.randint(0, 149) for _ in range(120)]
        allow = list(range(0, 150, 3))
        hi_s = "नमस्ते दुनिया। यह परीक्षण है, और आगे बढ़ें; " * 20
        cjk_s = "これは、テストです。日本語;文字列、" * 20
        em_s = "ok 🚀🔥✨ test 🎉 end " * 20
        ws_s = "  hello   world\t\nalpha   beta  " * 20

        cases = [
            ("h57_01_f64", M.h57_01_nd_dual_span_sum, (xf,), "native"),
            ("h57_01_i64", M.h57_01_nd_dual_span_sum, (xi,), "native"),
            ("h57_02_f64", M.h57_02_nd_dual_count_neg, (xf,), "native"),
            ("h57_02_i64", M.h57_02_nd_dual_count_neg, (xi,), "native"),
            ("h57_03_f64", M.h57_03_nd_dual_dot, (xf, xf2), "native"),
            ("h57_03_i64", M.h57_03_nd_dual_dot, (xi, xi2), "native"),
            ("h57_04_f64", M.h57_04_nd_dual_any_big, (xf,), "native"),
            ("h57_04_i64", M.h57_04_nd_dual_any_big, (xi,), "native"),
            ("h57_05_f64", M.h57_05_nd_dual_energy_f, (xf,), "native"),
            ("h57_05_i64", M.h57_05_nd_dual_energy_f, (xi,), "native"),
            ("h57_06_f64", M.h57_06_fuse_tri_nd, (xf,), "native"),
            ("h57_06_i64", M.h57_06_fuse_tri_nd, (xi,), "native"),
            ("h57_07", M.h57_07_fuse_list_thresh, (xs_i, 40), "native"),
            ("h57_08", M.h57_08_fuse_f64_only, (xs_f,), "native"),
            ("h57_09", M.h57_09_fuse_abs_sum, (xs_i,), "native"),
            ("h57_10", M.h57_10_fuse_dep_reject, (xs_i[:60],), "native"),
            ("h57_11", M.h57_11_idx_map_sum, (vocab, qs), "native"),
            ("h57_12", M.h57_12_idx_map_weighted, (vocab, qs), "native"),
            ("h57_13", M.h57_13_hist_count_sum, (xs_i, qs[:60]), "native"),
            ("h57_14", M.h57_14_mem_set_hits, (xs_i, allow), "native"),
            ("h57_15", M.h57_15_idx_start_no_hoist, (vocab, qs[:40]), "native"),
            ("h57_16", M.h57_16_swep_spread, (xs_i[:400], 32), "native"),
            ("h57_17", M.h57_17_sw_sum_peak, (xs_i[:400], 16), "native"),
            ("h57_18", M.h57_18_prefix_gt, (xs_i[:120], 0), "native"),
            ("h57_19", M.h57_19_periodic_mod, (50000, 17, 5), "native"),
            ("h57_20", M.h57_20_arith_sq, (5000,), "native"),
            ("h57_21", M.h57_21_dict_freq, (xs_i,), "native"),
            ("h57_22", M.h57_22_dict_max_val, (xs_i,), "native"),
            ("h57_23", M.h57_23_comp_sum_sq, (xs_i, 0), "native"),
            ("h57_24", M.h57_24_comp_any_big, (xs_i, 195), "native"),
            ("h57_25", M.h57_25_devanagari_nonascii, (hi_s,), "native"),
            ("h57_26", M.h57_26_cjk_delim_cnt, (cjk_s,), "native"),
            ("h57_27", M.h57_27_emoji_len_match, (em_s,), "native"),
            ("h57_28", M.h57_28_ascii_collapse_ws, (ws_s,), "any"),
            ("h57_29_f64", M.h57_29_neg_div_nd, (xf,), "native"),
            ("h57_29_i64", M.h57_29_neg_div_nd, (xi,), "python_fallback"),
            ("h57_30", M.h57_30_neg_tiny_scalar, (7, 11), "any"),
            ("h57_31", M.h57_31_neg_empty_minmax, (np.array([], dtype=np.float64),), "any"),
            ("h57_32", MF.h57_32_neg_dyn_eval, (-12345,), "python_fallback"),
        ]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for nm, fn, args, exp_b in cases:
                ge = ee = None
                try:
                    g = fn(*args)
                except Exception as exc:
                    g, ge = None, type(exc).__name__
                be = fn._last_backend
                try:
                    e = fn._original(*args)
                except Exception as exc:
                    e, ee = None, type(exc).__name__
                if exp_b != "any":
                    assert be.startswith(exp_b), (nm, be, exp_b)
                if ge is not None or ee is not None:
                    assert ge == ee, (nm, ge, ee)
                elif isinstance(g, (float, np.floating)):
                    gf, ef = float(g), float(e)
                    assert (math.isnan(gf) and math.isnan(ef)) or math.isclose(gf, ef, rel_tol=1e-10, abs_tol=1e-10), (nm, g, e)
                    assert type(g) is type(e), (nm, type(g), type(e))
                else:
                    assert g == e and type(g) is type(e), (nm, g, e, type(g), type(e))
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("holdouts_a57", None)
        sys.modules.pop("holdouts_a57_fb", None)
