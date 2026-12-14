"""Alpha.18 tests for C NumPy scalar boxing, min/max tracking, and buffer-safe dynamic reductions."""

from __future__ import annotations

import array
import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


NP18_SRC = """
import math
from hotloop import hotloop

@hotloop
def kadane_max_subarray(xs: list[float]) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    max_so_far: float = xs[0]
    curr_max: float = xs[0]
    for i in range(1, n):
        curr_max = max(xs[i], curr_max + xs[i])
        if curr_max > max_so_far:
            max_so_far = curr_max
    return max_so_far

@hotloop
def np_max_abs_diff(xs: list[float], ys: list[float]) -> float:
    n: int = min(len(xs), len(ys))
    if n == 0:
        return 0.0
    best: float = abs(xs[0] - ys[0])
    for i in range(1, n):
        d: float = abs(xs[i] - ys[i])
        best = max(best, d)
    return best

@hotloop
def np_min_max_span_i64(xs: list[int]) -> int:
    n: int = len(xs)
    if n == 0:
        return 0
    lo: int = xs[0]
    hi: int = xs[0]
    for i in range(1, n):
        lo = min(lo, xs[i])
        hi = max(hi, xs[i])
    return hi - lo

@hotloop
def np_bool_all_in_range(xs: list[float], lo: float, hi: float) -> bool:
    for i in range(len(xs)):
        v: float = xs[i]
        if v < lo or v > hi:
            return False
    return True

@hotloop
def np_ema_accum(xs: list[float], alpha: float) -> float:
    acc: float = 0.0
    one_m: float = 1.0 - alpha
    for x in xs:
        acc = alpha * x + one_m * acc
    return acc

@hotloop
def np_mixed_scalar_fallback(xs: list[float], fallback: float) -> float:
    if len(xs) == 0:
        return fallback
    best: float = xs[0]
    for i in range(len(xs)):
        best = max(best, fallback)
    return best
"""


@pytest.fixture(scope="module")
def np18_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha18_np")
    src_p = td / "alpha18_np_mod.py"
    src_p.write_text(NP18_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha18_np_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha18_np_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha18_buffer_safe_kadane_and_identity(np18_mod):
    assert "_ptr_kadane_max_subarray(" in np18_mod._mojo_src
    assert "_ptr_np_mixed_scalar_fallback(" not in np18_mod._mojo_src
    assert "hl_box_numpy_scalar" not in np18_mod._mojo_src  # C-side pointer lookup uses types_ptr[13]
    assert "types_ptr[unsafe_offset=13]" in np18_mod._mojo_src

    rng = np.random.RandomState(99)
    mat = np.array(rng.randn(100), dtype=np.float64)
    ys = np.array(rng.randn(100), dtype=np.float64)
    arr_i = np.arange(-20, 45, dtype=np.int64)

    for fn, args in (
        (np18_mod.kadane_max_subarray, (mat,)),
        (np18_mod.kadane_max_subarray, (np.array([-5.0, -2.0, -9.0, -1.0, -3.0], dtype=np.float64),)),
        (np18_mod.np_max_abs_diff, (mat, ys)),
        (np18_mod.np_min_max_span_i64, (arr_i,)),
        (np18_mod.np_bool_all_in_range, (np.linspace(0.0, 1.0, 16, dtype=np.float64), 0.0, 1.0)),
        (np18_mod.np_ema_accum, (mat[:10], 0.2)),
    ):
        got = fn(*args)
        exp = fn._original(*args)
        assert fn._last_backend == "native", (fn.__name__, fn._last_backend)
        assert type(got) is type(exp), (fn.__name__, type(got), type(exp))
        if isinstance(exp, bool):
            assert got == exp
        else:
            assert math.isclose(float(got), float(exp), rel_tol=1e-12, abs_tol=1e-12)

    # Empty ndarray with force_native still preserves exact Python 0.0 constant identity
    empty_f = np.array([], dtype=np.float64)
    np18_mod.kadane_max_subarray._force_native = True
    try:
        assert np18_mod.kadane_max_subarray(empty_f) == 0.0
        assert np18_mod.kadane_max_subarray(empty_f) is np18_mod.kadane_max_subarray._original(empty_f)
        assert np18_mod.kadane_max_subarray._last_backend == "native"
    finally:
        np18_mod.kadane_max_subarray._force_native = False

    # array.array and memoryview execute natively too
    py_arr = array.array("d", [-2.0, 5.5, -1.0, 3.0, -4.0])
    got_arr = np18_mod.kadane_max_subarray(py_arr)
    exp_arr = np18_mod.kadane_max_subarray._original(py_arr)
    assert np18_mod.kadane_max_subarray._last_backend == "native"
    assert type(got_arr) is float and math.isclose(got_arr, exp_arr, rel_tol=1e-12)

    got_mv = np18_mod.kadane_max_subarray(memoryview(mat))
    exp_mv = np18_mod.kadane_max_subarray._original(memoryview(mat))
    assert np18_mod.kadane_max_subarray._last_backend == "native"
    assert type(got_mv) is float and math.isclose(got_mv, exp_mv, rel_tol=1e-12)

    # Pure Python list[float] keeps element identity via safe fallback (both small forced and large default)
    lst_small = [float("987654.25"), -1000000.0]
    lst_large = [float("987654.25")] + [-1000000.0] * 250
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        np18_mod.kadane_max_subarray._force_native = True
        try:
            got_small = np18_mod.kadane_max_subarray(lst_small)
            assert got_small is lst_small[0]
            assert np18_mod.kadane_max_subarray._last_backend == "python_fallback_semantics"
        finally:
            np18_mod.kadane_max_subarray._force_native = False
        got_large = np18_mod.kadane_max_subarray(lst_large)
        assert got_large is lst_large[0]
        assert np18_mod.kadane_max_subarray._last_backend == "python_fallback_semantics"

    # Scalar parameter fallback identity must never be bypassed
    sent = float("42.125")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got_mixed = np18_mod.np_mixed_scalar_fallback(np.array([-5.0, -1.0, -2.0, -3.0, -4.0], dtype=np.float64), sent)
        assert got_mixed is sent
        assert np18_mod.np_mixed_scalar_fallback._last_backend == "python_fallback_semantics"


def test_alpha18_small_numpy_threshold_and_layouts(np18_mod):
    # sz >= 4 qualifies natively for C NumPy scalar boxing; sz <= 3 hits python_fallback_slower
    a4 = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float64)
    got4 = np18_mod.np_ema_accum(a4, 0.25)
    exp4 = np18_mod.np_ema_accum._original(a4, 0.25)
    assert np18_mod.np_ema_accum._last_backend == "native"
    assert type(got4) is np.float64 and math.isclose(float(got4), float(exp4), rel_tol=1e-12)

    a3 = np.array([1.0, 2.0, 3.0], dtype=np.float64)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got3 = np18_mod.np_ema_accum(a3, 0.25)
        assert np18_mod.np_ema_accum._last_backend == "python_fallback_slower"
        assert math.isclose(float(got3), float(np18_mod.np_ema_accum._original(a3, 0.25)), rel_tol=1e-12)

    # Read-only array runs natively; non-contiguous view falls back safely
    ro = a4.copy()
    ro.setflags(write=False)
    assert math.isclose(float(np18_mod.np_ema_accum(ro, 0.25)), float(exp4), rel_tol=1e-12)
    assert np18_mod.np_ema_accum._last_backend == "native"

    strided = np.arange(20, dtype=np.float64)[::2]
    got_s = np18_mod.kadane_max_subarray(strided)
    assert np18_mod.kadane_max_subarray._last_backend == "native"
    assert math.isclose(float(got_s), float(np18_mod.kadane_max_subarray._original(strided)), rel_tol=1e-12)
    bcast = np.broadcast_to(a4[:1], (16,))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got_b = np18_mod.kadane_max_subarray(bcast)
        assert np18_mod.kadane_max_subarray._last_backend == "python_fallback_incompatible_layout"
        assert math.isclose(float(got_b), float(np18_mod.kadane_max_subarray._original(bcast)), rel_tol=1e-12)
