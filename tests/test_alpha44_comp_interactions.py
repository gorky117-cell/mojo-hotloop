"""Alpha.44 permanent regression tests: C15 eager-vs-short-circuit semantics, NaN/signed-zero,
C13 float64 attribution honesty, C13+C14+C15 interactions, and live HOTLOOP_NO_AVX2 parity.
"""
import importlib.util
import json
import math
import os
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop(force_native=True)
def a44_any_filter_div0(xs: list[int]) -> bool:
    return any([x > 0 for x in xs if (10 // x) > 0])

@hotloop(force_native=True)
def a44_len_filter_div0(xs: list[int]) -> int:
    return len([x for x in xs if (10 // x) > 0])

@hotloop(force_native=True)
def a44_set_elt_div0(xs: list[int]) -> int:
    s: set[int] = set([10 // x for x in xs])
    return len(s)

@hotloop(force_native=True)
def a44_min_nan(xs: list[float]) -> float:
    return min([x for x in xs])

@hotloop(force_native=True)
def a44_sum_negzero(xs: list[float]) -> float:
    return sum([x for x in xs], -0.0)

@hotloop(force_native=True)
def a44_c13_c14_c15_all(xs: list[int], tier: str, thr: int) -> int:
    mult: dict[str, int] = {"a": 3, "b": 5}
    base: int = sum([x for x in xs if x > thr])
    acc: int = base
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        acc += c * mult.get(tier, 1)
    return acc

@hotloop
def a44_np_float_not_c13(xs: np.ndarray) -> int:
    t: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > 0:
                c += 1
        t += c
    return t
'''


def _load(tmp_path: Path):
    p = tmp_path / "a44_inter.py"
    p.write_text(_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(p)], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("a44_inter", str(p))
    m = importlib.util.module_from_spec(sp)
    sys.modules["a44_inter"] = m
    assert sp and sp.loader
    sp.loader.exec_module(m)
    return p, m


def test_alpha44_c15_eager_exceptions_and_interactions(tmp_path: Path):
    p, m = _load(tmp_path)

    # Verify honest explain attribution: float64 prefix loop must NOT claim prefix-count-O(N)
    ex = subprocess.run([sys.executable, "-m", "hotloop.cli", "explain", "--json", str(p)], capture_output=True, text=True, check=True)
    items = {it["name"]: it for it in json.loads(ex.stdout)["functions"]}
    assert "prefix-count-O(N)" not in items["a44_np_float_not_c13"]["modes"]
    assert "prefix-count-O(N)" in items["a44_c13_c14_c15_all"]["modes"]
    assert "loop-invariant-dict-get" in items["a44_c13_c14_c15_all"]["modes"]
    assert "fused-comp-reduction" in items["a44_c13_c14_c15_all"]["modes"]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ZeroDivisionError):
            m.a44_any_filter_div0([2, 0, 1])
        with pytest.raises(ZeroDivisionError):
            m.a44_len_filter_div0([2, 0, 1])
        with pytest.raises(ZeroDivisionError):
            m.a44_set_elt_div0([2, 0, 1])
        nan_v = float("nan")
        assert math.isnan(m.a44_min_nan([nan_v, 1.0, 2.0]))
        assert m.a44_min_nan([1.0, nan_v, 2.0]) == 1.0
        assert math.copysign(1.0, m.a44_sum_negzero([])) == -1.0
        xs = [3, -1, 5, 2, 8, 0, 4, 7]
        assert m.a44_c13_c14_c15_all(xs, "a", 2) == m.a44_c13_c14_c15_all._original(xs, "a", 2)
        assert m.a44_c13_c14_c15_all(xs, "missing", 2) == m.a44_c13_c14_c15_all._original(xs, "missing", 2)
        assert m.a44_c13_c14_c15_all([], "a", 2) == 0
        assert m.a44_c13_c14_c15_all._last_backend == "native"
        arr = np.array([1.0, -2.0, 3.0, float("nan"), 0.0], dtype=np.float64)
        assert m.a44_np_float_not_c13(arr) == m.a44_np_float_not_c13._original(arr)
        assert m.a44_np_float_not_c13._last_backend == "native"


def test_alpha44_interactions_live_no_avx2(tmp_path: Path):
    _, m = _load(tmp_path)
    xs = [1, 5, -2, 6, 3, 8, 0, 4] * 2
    prev = os.environ.get("HOTLOOP_NO_AVX2")
    try:
        os.environ["HOTLOOP_NO_AVX2"] = "1"
        assert m.a44_c13_c14_c15_all(xs, "b", 3) == m.a44_c13_c14_c15_all._original(xs, "b", 3)
        assert m.a44_c13_c14_c15_all._last_backend == "native"
    finally:
        if prev is None:
            os.environ.pop("HOTLOOP_NO_AVX2", None)
        else:
            os.environ["HOTLOOP_NO_AVX2"] = prev
