# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.29 general compiler expansions and unfamiliar real-world Python workload tests."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


UNFAMILIAR29_SRC = """
import math
from hotloop import hotloop

def _ewma_step(prev_val: float, prev_var: float, x: float, alpha: float) -> tuple[float, float]:
    diff: float = x - prev_val
    new_val: float = prev_val + alpha * diff
    new_var: float = (1.0 - alpha) * (prev_var + alpha * diff * diff)
    return new_val, new_var

def _scale_pair(a: int, b: int) -> tuple[int, int]:
    return a + 1, b + 1

@hotloop(force_native=True)
def multi_state_ewma_tracker(xs: list[float], alpha: float) -> float:
    if len(xs) == 0:
        return 0.0
    m: float = xs[0]
    v: float = 0.0
    for i in range(1, len(xs)):
        m, v = _ewma_step(m, v, xs[i], alpha)
    return m + math.sqrt(max(0.0, v))

@hotloop(force_native=True)
def sliding_lag_spread(prices: list[float]) -> float:
    if len(prices) < 2:
        return 0.0
    curr = prices[1:]
    prev = prices[:-1]
    tot: float = 0.0
    for c, p in zip(curr, prev, strict=True):
        tot += abs(c - p)
    return tot

@hotloop(force_native=True)
def palindrome_reverse_score(xs: list[int], s: str) -> int:
    rev_xs = xs[::-1]
    score: int = 0
    for a, b in zip(xs, rev_xs, strict=True):
        if a == b:
            score += 10
    rev_s = s[::-1]
    if s == rev_s:
        score += 100
    return score

@hotloop(force_native=True)
def kth_abs_deviation_sum(vals: list[float], k: int) -> float:
    if k <= 0 or len(vals) == 0:
        return 0.0
    ordered = sorted(vals, key=abs, reverse=True)
    top = ordered[:k]
    return sum(abs(v) for v in top)

@hotloop(force_native=True)
def stable_priority_rank_signature(words: list[str]) -> str:
    ranked = sorted(words, key=lambda w: len(w.strip()), reverse=True)
    return "[" + "|".join(ranked) + "]"

@hotloop(force_native=True)
def expand_and_dedup_buckets(a: int, b: int, base: list[int]) -> int:
    sa, sb = _scale_pair(a, b)
    lo, hi = (sb, sa) if sa > sb else (sa, sb)
    buf: list[int] = [lo, hi]
    buf.extend(range(lo, hi))
    buf.extend(x * 2 for x in base if x > 0)
    buf.extend((101, 202))
    uniq = {v for v in buf}
    rev_tail = buf[-3:][::-1]
    return len(uniq) * 1000 + sum(rev_tail)

@hotloop(force_native=True)
def quantile_trimmed_energy(vals: list[float], trim: int) -> float:
    ordered = sorted(vals)
    if len(ordered) <= 2 * trim or trim < 0:
        return 0.0
    mid = ordered[trim : len(ordered) - trim]
    mean: float = sum(mid) / float(len(mid))
    return sum((v - mean) * (v - mean) for v in mid)

@hotloop(force_native=True)
def slice_step_window_check(xs: list[int], step: int) -> int:
    sub = xs[::step]
    return sum(sub)
"""

NEG29_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def neg_entrypoint_tuple_ret(a: int, b: int) -> tuple[int, int]:
    return a + 1, b + 2

@hotloop(force_native=True)
def neg_list_dynamic_tuple_idx(xs: list[int], idx: int) -> int:
    t = (xs[0], xs[1])
    return t[idx]
"""


@pytest.fixture(scope="module")
def unf29_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha29_unf")
    p = td / "unf29.py"
    p.write_text(UNFAMILIAR29_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    sp = importlib.util.spec_from_file_location("alpha29_unf_mod", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["alpha29_unf_mod"] = m
    sp.loader.exec_module(m)
    return m


def test_alpha29_unfamiliar_workloads_and_edge_cases(unf29_mod, tmp_path):
    m = unf29_mod

    xs_f = [10.0, 12.5, 11.0, 14.0, 13.5, 16.0]
    assert math.isclose(m.multi_state_ewma_tracker(xs_f, 0.25), m.multi_state_ewma_tracker._original(xs_f, 0.25), rel_tol=1e-13)
    assert m.multi_state_ewma_tracker._last_backend == "native"
    assert m.multi_state_ewma_tracker([], 0.25) == 0.0

    # Read-only ndarray/list slicing
    assert math.isclose(m.sliding_lag_spread(xs_f), m.sliding_lag_spread._original(xs_f), rel_tol=1e-13)
    assert m.sliding_lag_spread._last_backend == "native"
    arr_f = np.array(xs_f, dtype=np.float64)
    assert math.isclose(float(m.sliding_lag_spread(arr_f)), float(m.sliding_lag_spread._original(arr_f)), rel_tol=1e-13)
    assert m.sliding_lag_spread._last_backend == "native"

    assert m.palindrome_reverse_score([1, 2, 3, 2, 1], "radar") == m.palindrome_reverse_score._original([1, 2, 3, 2, 1], "radar")
    assert m.palindrome_reverse_score._last_backend == "native"
    assert m.palindrome_reverse_score([1, 2, 3], "abc") == m.palindrome_reverse_score._original([1, 2, 3], "abc")

    vals = [-5.0, 2.0, -9.0, 1.5, 9.0, -3.5]
    assert math.isclose(m.kth_abs_deviation_sum(vals, 3), m.kth_abs_deviation_sum._original(vals, 3), rel_tol=1e-13)
    assert m.kth_abs_deviation_sum._last_backend == "native"
    # NaN in sorted(key=abs) falls back cleanly preserving Python semantics
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got_nan = m.kth_abs_deviation_sum([1.0, float("nan"), -4.0], 2)
        exp_nan = m.kth_abs_deviation_sum._original([1.0, float("nan"), -4.0], 2)
        assert math.isnan(got_nan) and math.isnan(exp_nan)

    # Stability check under ties with reverse=True
    words = [" bb ", "aaa", "cc", " ddd ", "x", "yy"]
    assert m.stable_priority_rank_signature(words) == m.stable_priority_rank_signature._original(words)
    assert m.stable_priority_rank_signature._last_backend == "native"

    assert m.expand_and_dedup_buckets(7, 3, [-1, 2, 4]) == m.expand_and_dedup_buckets._original(7, 3, [-1, 2, 4])
    assert m.expand_and_dedup_buckets._last_backend == "native"

    assert math.isclose(m.quantile_trimmed_energy(vals, 1), m.quantile_trimmed_energy._original(vals, 1), rel_tol=1e-13)
    assert m.quantile_trimmed_energy._last_backend == "native"

    assert m.slice_step_window_check([10, 20, 30, 40, 50], -2) == m.slice_step_window_check._original([10, 20, 30, 40, 50], -2)
    assert m.slice_step_window_check._last_backend == "native"
    with pytest.raises(ValueError):
        m.slice_step_window_check([10, 20, 30], 0)

    # Negative controls must cleanly fall back and preserve Python results
    np_f = tmp_path / "neg29.py"
    np_f.write_text(NEG29_SRC, encoding="utf-8")
    sm = importlib.util.spec_from_file_location("alpha29_neg_mod", np_f)
    nm = importlib.util.module_from_spec(sm)
    sys.modules["alpha29_neg_mod"] = nm
    sm.loader.exec_module(nm)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert nm.neg_entrypoint_tuple_ret(3, 4) == (4, 6)
        assert nm.neg_entrypoint_tuple_ret._last_backend != "native"
        assert nm.neg_list_dynamic_tuple_idx([7, 8], 1) == 8
        assert nm.neg_list_dynamic_tuple_idx._last_backend != "native"
