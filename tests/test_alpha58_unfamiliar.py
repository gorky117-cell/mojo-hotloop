"""Alpha.58 Phase M: 32 new frozen unfamiliar holdout functions (472 -> 504 cumulative unique)."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import typing

import numpy as np

HL = str(pathlib.Path(sys.executable).parent / "hotloop")

HOLDOUT_SRC = """
import math
import typing
from hotloop import hotloop

@hotloop(force_native=True)
def h58_01_dict_ii_price_sum(prices: dict[int, int], items: list[int]) -> int:
    total = 0
    for it in items:
        total += prices.get(it, 0)
    return total

@hotloop(force_native=True)
def h58_02_dict_ii_taxed_total(rates: dict[int, int], ids: list[int], base: int) -> int:
    total = 0
    for k in ids:
        total += base + rates.get(k, 5)
    return total

@hotloop(force_native=True)
def h58_03_dict_ii_hit_count(table: dict[int, int], qs: list[int]) -> int:
    hits = 0
    for q in qs:
        if q in table:
            hits += 1
    return hits

@hotloop(force_native=True)
def h58_04_dict_ii_miss_count(table: dict[int, int], qs: list[int]) -> int:
    misses = 0
    for q in qs:
        if q not in table:
            misses += 1
    return misses

@hotloop(force_native=True)
def h58_05_dict_ii_weighted_sum(w: dict[int, int], keys: list[int], vals: list[int]) -> int:
    acc = 0
    for i in range(len(keys)):
        acc += w.get(keys[i], 1) * vals[i]
    return acc

@hotloop(force_native=True)
def h58_06_dict_ii_max_val(table: dict[int, int], qs: list[int]) -> int:
    best = -1000000
    for q in qs:
        v = table.get(q, -1000000)
        if v > best:
            best = v
    return best

@hotloop(force_native=True)
def h58_07_dict_si_token_score(scores: dict[str, int], toks: list[str]) -> int:
    total = 0
    for t in toks:
        total += scores.get(t, 0)
    return total

@hotloop(force_native=True)
def h58_08_dict_si_present_cnt(scores: typing.Dict[str, int], toks: list[str]) -> int:
    c = 0
    for t in toks:
        if t in scores:
            c += 1
    return c

@hotloop(force_native=True)
def h58_09_dict_if_dot(weights: dict[int, float], idx: list[int], x: float) -> float:
    acc = 0.0
    for k in idx:
        acc += weights.get(k, 0.0) * x
    return acc

@hotloop(force_native=True)
def h58_10_dict_if_mean_hits(weights: dict[int, float], idx: list[int]) -> float:
    acc = 0.0
    hits = 0
    for k in idx:
        if k in weights:
            acc += weights[k]
            hits += 1
    return 0.0 if hits == 0 else acc / float(hits)

@hotloop(force_native=True)
def h58_11_set_i_allow_cnt(allow: set[int], ids: list[int]) -> int:
    c = 0
    for x in ids:
        if x in allow:
            c += 1
    return c

@hotloop(force_native=True)
def h58_12_set_i_block_sum(block: typing.Set[int], ids: list[int]) -> int:
    s = 0
    for x in ids:
        if x not in block:
            s += x
    return s

@hotloop(force_native=True)
def h58_13_set_s_stopword_cnt(stop: set[str], words: list[str]) -> int:
    c = 0
    for w in words:
        if w in stop:
            c += 1
    return c

@hotloop(force_native=True)
def h58_14_set_s_len_ratio(stop: set[str], k: str) -> int:
    if len(stop) == 0:
        return 0
    return 1 if k in stop else 2

@hotloop(force_native=True)
def h58_15_pc_sum_sq_pos(xs: list[int], lo: int) -> int:
    vals = [x * x for x in xs if x > lo]
    return sum(vals)

@hotloop(force_native=True)
def h58_16_pc_max_scaled(xs: list[int], k: int) -> int:
    vals = [x * k + 1 for x in xs if x >= 0]
    return max(vals)

@hotloop(force_native=True)
def h58_17_pc_min_shift(xs: list[int], off: int) -> int:
    vals = [x - off for x in xs if x != 0]
    return min(vals)

@hotloop(force_native=True)
def h58_18_pc_len_above(xs: list[int], hi: int) -> int:
    vals = [x for x in xs if x > hi]
    return len(vals)

@hotloop(force_native=True)
def h58_19_simd_dual_loops_int(xs: list[int], t: int) -> int:
    c = 0
    for x in xs:
        if x > t:
            c += 1
    s = 0
    for x in xs:
        if x < -t:
            s += x
    return c + s

@hotloop(force_native=True)
def h58_20_simd_dual_loops_f64(xs: list[float], t: float) -> float:
    s1 = 0.0
    for x in xs:
        if x > t:
            s1 += x
    s2 = 0.0
    for x in xs:
        s2 += x * x
    return s1 + s2

@hotloop(force_native=True)
def h58_21_idx_map_few_queries(vocab: list[int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += vocab.index(q)
    return t

@hotloop(force_native=True)
def h58_22_idx_map_many_queries(vocab: list[int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += vocab.index(q)
    return t

@hotloop(force_native=True)
def h58_23_hindi_tail_find(s: str, needle: str) -> int:
    return s.find(needle)

@hotloop(force_native=True)
def h58_24_cjk_span_gap(s: str, a: str, b: str) -> int:
    i = s.find(a)
    if i < 0:
        return -1
    j = s.find(b, i + len(a))
    return -1 if j < 0 else j - i

@hotloop(force_native=True)
def h58_25_arabic_marker_find(s: str, m: str) -> int:
    return s.find(m)

@hotloop(force_native=True)
def h58_26_emoji_delim_span(s: str, a: str, b: str) -> int:
    i = s.find(a)
    if i < 0:
        return -1
    j = s.find(b, i + len(a))
    return -1 if j < 0 else j - i

@hotloop(force_native=True)
def h58_27_shared_pred_list(xs: list[int], lo: int) -> int:
    c = 0
    for x in xs:
        if x > lo and (x & 3) == 1:
            c += 1
    s = 0
    for x in xs:
        if x > lo and (x & 3) == 1:
            s += x
    return c * 10 + s

@hotloop(force_native=True)
def h58_28_multi_red_energy(xs: list[float]) -> float:
    s = sum(xs)
    lo = min(xs)
    hi = max(xs)
    return (hi - lo) + s * 0.01

@hotloop(force_native=True)
def h58_29_arith_periodic_mod(n: int) -> int:
    c = 0
    for i in range(n):
        if i % 7 == 3:
            c += 2
    return c

@hotloop(force_native=True)
def h58_30_rolling_range_sum(xs: list[int], w: int) -> int:
    n = len(xs)
    total = 0
    for i in range(0, n - w + 1):
        lo = xs[i]
        hi = xs[i]
        for j in range(i + 1, i + w):
            v = xs[j]
            if v < lo:
                lo = v
            if v > hi:
                hi = v
        total += hi - lo
    return total

@hotloop(force_native=True)
def h58_31_hist_count_ints(xs: list[int]) -> int:
    d: dict[int, int] = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d.get(5, 0) + d.get(10, 0)

@hotloop(force_native=True)
def h58_32_dict_ii_snap_and_list(prices: dict[int, int], items: list[int], disc: int) -> int:
    total = 0
    for it in items:
        p = prices.get(it, 0)
        if p > disc:
            total += p - disc
    return total
"""


def test_alpha58_32_unfamiliar_holdouts(tmp_path: pathlib.Path) -> None:
    mod_name = "a58_holdouts_mod"
    p = tmp_path / f"{mod_name}.py"
    p.write_text(HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run([HL, "build", str(p)], capture_output=True, text=True)
    assert r.returncode == 0, f"build failed:\n{r.stdout}\n{r.stderr}"
    sys.modules.pop(mod_name, None)
    sys.path.insert(0, str(tmp_path))
    try:
        M = __import__(mod_name)
    finally:
        sys.path.remove(str(tmp_path))

    try:
        d_ii = {i: i * 3 + 1 for i in range(100)}
        d_si = {"alpha": 1, "café": 4, "नमस्ते": 7, "end": 10}
        d_if = {i: float(i) * 0.5 for i in range(60)}
        s_i = set(range(0, 120, 3))
        s_s = {"the", "and", "café", "🚀"}
        ai = np.arange(-100, 100, dtype=np.int64)
        af = np.linspace(-5.0, 5.0, 200, dtype=np.float64)
        ids = np.array([(i * 11) % 130 for i in range(250)], dtype=np.int64)
        vals = np.arange(1, 251, dtype=np.int64)
        toks = ["alpha", "miss", "café", "नमस्ते", "end", "x"] * 5
        vocab = list(range(200))
        hi = ("नमस्ते दुनिया " * 200) + "MARKER"
        cjk = ("今日は良い天気です " * 180) + "終了"
        ar = ("مرحبا بالعالم " * 180) + "نهاية"
        em = ("🚀🔥✨ " * 180) + "DONE"
        cases = [
            ("h58_01_dict_ii_price_sum", (d_ii, ids)),
            ("h58_02_dict_ii_taxed_total", (d_ii, ids, 10)),
            ("h58_03_dict_ii_hit_count", (d_ii, ids)),
            ("h58_04_dict_ii_miss_count", (d_ii, ids)),
            ("h58_05_dict_ii_weighted_sum", (d_ii, ids, vals)),
            ("h58_06_dict_ii_max_val", (d_ii, ids)),
            ("h58_07_dict_si_token_score", (d_si, toks)),
            ("h58_08_dict_si_present_cnt", (d_si, toks)),
            ("h58_09_dict_if_dot", (d_if, ids, 2.5)),
            ("h58_10_dict_if_mean_hits", (d_if, ids)),
            ("h58_11_set_i_allow_cnt", (s_i, ids)),
            ("h58_12_set_i_block_sum", (s_i, ids)),
            ("h58_13_set_s_stopword_cnt", (s_s, ["the", "cat", "café", "🚀", "dog"])),
            ("h58_14_set_s_len_ratio", (s_s, "café")),
            ("h58_15_pc_sum_sq_pos", (ai, 0)),
            ("h58_16_pc_max_scaled", (ai, 3)),
            ("h58_17_pc_min_shift", (ai, 7)),
            ("h58_18_pc_len_above", (ai, 10)),
            ("h58_19_simd_dual_loops_int", (ai, 5)),
            ("h58_20_simd_dual_loops_f64", (af, 0.5)),
            ("h58_21_idx_map_few_queries", (vocab, [3, 9, 15, 21, 50, 99, 120, 150, 199])),
            ("h58_22_idx_map_many_queries", (vocab, [(i * 13) % 200 for i in range(60)])),
            ("h58_23_hindi_tail_find", (hi, "MARKER")),
            ("h58_24_cjk_span_gap", (cjk, "天気", "終了")),
            ("h58_25_arabic_marker_find", (ar, "نهاية")),
            ("h58_26_emoji_delim_span", (em, "✨", "DONE")),
            ("h58_27_shared_pred_list", (ai.tolist(), 0)),
            ("h58_28_multi_red_energy", (af,)),
            ("h58_29_arith_periodic_mod", (10000,)),
            ("h58_30_rolling_range_sum", (ai, 16)),
            ("h58_31_hist_count_ints", (ids,)),
            ("h58_32_dict_ii_snap_and_list", (d_ii, ids.tolist(), 20)),
        ]
        intentional_fb = {"h58_06_dict_ii_max_val"}  # preserves exact PyObject `is` identity on dict.get return
        assert len(cases) == 32
        native_cnt = 0
        fb_cnt = 0
        for name, args in cases:
            fn = getattr(M, name)
            py_args = tuple(a.tolist() if isinstance(a, np.ndarray) else a for a in args)
            got = fn(*args)
            exp = fn._original(*py_args)
            if isinstance(exp, float):
                assert abs(got - exp) <= 1e-9 * max(1.0, abs(exp)), f"{name}: {got} != {exp}"
            else:
                assert got == exp, f"{name}: {got} != {exp}"
            if name in intentional_fb:
                assert fn._last_backend == "python_fallback_semantics", f"{name}: expected fallback, got {fn._last_backend}"
                fb_cnt += 1
            else:
                assert fn._last_backend == "native", f"{name}: backend={fn._last_backend}"
                native_cnt += 1
        assert native_cnt == 31 and fb_cnt == 1
    finally:
        sys.modules.pop(mod_name, None)
