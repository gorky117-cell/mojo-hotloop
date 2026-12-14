"""Alpha.19 tests for NumPy/PEP-3118 SIMD abs(), math.hypot(), layouts, and scalar boxing safety."""

from __future__ import annotations

import array
import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


NP19_SRC = """
import math
from hotloop import hotloop

@hotloop
def np_l1_manhattan(a: list[float], b: list[float]) -> float:
    acc: float = 0.0
    n: int = min(len(a), len(b))
    for i in range(n):
        acc += abs(a[i] - b[i])
    return acc

@hotloop
def np_hypot_norm_sum(dx: list[float], dy: list[float]) -> float:
    acc: float = 0.0
    n: int = min(len(dx), len(dy))
    for i in range(n):
        acc += math.hypot(dx[i], dy[i])
    return acc

@hotloop
def np_argmin_abs(xs: list[float], target: float) -> int:
    best_i: int = 0
    best_d: float = abs(xs[0] - target)
    for i in range(1, len(xs)):
        d: float = abs(xs[i] - target)
        if d < best_d:
            best_d = d
            best_i = i
    return best_i

@hotloop
def np_filtered_dot_i64(a: list[int], b: list[int], thresh: int) -> int:
    acc: int = 0
    n: int = min(len(a), len(b))
    for i in range(n):
        va: int = a[i]
        if va > thresh:
            acc += va * b[i]
    return acc

@hotloop
def np_all_in_eps(a: list[float], b: list[float], eps: float) -> bool:
    n: int = min(len(a), len(b))
    for i in range(n):
        if abs(a[i] - b[i]) > eps:
            return False
    return True

@hotloop
def np_identity_direct(a: list[float]) -> float:
    if len(a) == 0:
        return 0.0
    return a[0]
"""


@pytest.fixture(scope="module")
def np19_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha19_np")
    src_p = td / "alpha19_np_mod.py"
    src_p.write_text(NP19_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha19_np_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha19_np_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha19_numpy_simd_abs_and_hypot_kernels(np19_mod):
    assert "_ptr_np_l1_manhattan(" in np19_mod._mojo_src
    assert "_ptr_np_hypot_norm_sum(" in np19_mod._mojo_src
    assert "_ptr_np_argmin_abs(" in np19_mod._mojo_src
    assert "_simd_hypot(" in np19_mod._mojo_src
    assert "types_ptr[unsafe_offset=14]" in np19_mod._mojo_src
    assert "unsafe_load[width=4]" in np19_mod._mojo_src
    assert "_ptr_np_identity_direct(" not in np19_mod._mojo_src

    rng = np.random.RandomState(2026)
    a = np.array(rng.randn(257), dtype=np.float64)
    b = np.array(rng.randn(257), dtype=np.float64)
    ai = np.arange(-120, 140, dtype=np.int64)
    bi = np.arange(260, dtype=np.int64) - 50

    for fn, args in (
        (np19_mod.np_l1_manhattan, (a, b)),
        (np19_mod.np_hypot_norm_sum, (a, b)),
        (np19_mod.np_argmin_abs, (a, 0.375)),
        (np19_mod.np_filtered_dot_i64, (ai, bi, 10)),
        (np19_mod.np_all_in_eps, (a, a + 1e-9, 1e-6)),
        (np19_mod.np_all_in_eps, (a, b, 1e-6)),
    ):
        got = fn(*args)
        exp = fn._original(*args)
        assert fn._last_backend == "native", (fn.__name__, fn._last_backend)
        assert type(got) is type(exp), (fn.__name__, type(got), type(exp))
        if isinstance(exp, (bool, np.bool_)):
            assert bool(got) == bool(exp)
        elif isinstance(exp, (int, np.integer)):
            assert int(got) == int(exp)
        else:
            assert math.isclose(float(got), float(exp), rel_tol=1e-12, abs_tol=1e-12)

    # Empty ndarray with force_native keeps Python constant 0.0 identity
    empty_f = np.array([], dtype=np.float64)
    np19_mod.np_l1_manhattan._force_native = True
    try:
        got_e = np19_mod.np_l1_manhattan(empty_f, empty_f)
        exp_e = np19_mod.np_l1_manhattan._original(empty_f, empty_f)
        assert got_e == 0.0 and got_e is exp_e
        assert np19_mod.np_l1_manhattan._last_backend == "native"
    finally:
        np19_mod.np_l1_manhattan._force_native = False

    # array.array and memoryview execute natively
    arr_d1 = array.array("d", [-1.5, 2.25, -3.5, 4.0, 0.5, -0.25])
    arr_d2 = array.array("d", [0.5, -1.75, 0.5, 1.0, -0.5, 0.75])
    got_arr = np19_mod.np_hypot_norm_sum(arr_d1, arr_d2)
    exp_arr = np19_mod.np_hypot_norm_sum._original(arr_d1, arr_d2)
    assert np19_mod.np_hypot_norm_sum._last_backend == "native"
    assert type(got_arr) is float and math.isclose(got_arr, exp_arr, rel_tol=1e-12)

    got_mv = np19_mod.np_l1_manhattan(memoryview(a), memoryview(b))
    exp_mv = np19_mod.np_l1_manhattan._original(memoryview(a), memoryview(b))
    assert np19_mod.np_l1_manhattan._last_backend == "native"
    assert type(got_mv) is float and math.isclose(got_mv, exp_mv, rel_tol=1e-12)

    # Direct return refuses _ptr_ specialization yet preserves exact element identity natively via tagged origin
    xs_py = [float("12345.625")] * 5
    np19_mod.np_identity_direct._force_native = True
    try:
        got_id = np19_mod.np_identity_direct(xs_py)
        assert got_id is xs_py[0]
        assert np19_mod.np_identity_direct._last_backend == "native"
    finally:
        np19_mod.np_identity_direct._force_native = False


def test_alpha19_numpy_thresholds_layouts_and_safety(np19_mod):
    # Threshold boundary: 3 elements falls back, 4 elements runs natively
    a3 = np.array([1.0, -2.0, 3.0], dtype=np.float64)
    b3 = np.array([-1.0, 2.0, -3.0], dtype=np.float64)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got3 = np19_mod.np_l1_manhattan(a3, b3)
        assert np19_mod.np_l1_manhattan._last_backend == "python_fallback_slower"
        assert math.isclose(float(got3), float(np19_mod.np_l1_manhattan._original(a3, b3)), rel_tol=1e-12)

    a4 = np.array([1.0, -2.0, 3.0, -4.0], dtype=np.float64)
    b4 = np.array([-1.0, 2.0, -3.0, 4.0], dtype=np.float64)
    got4 = np19_mod.np_l1_manhattan(a4, b4)
    assert np19_mod.np_l1_manhattan._last_backend == "native"
    assert type(got4) is np.float64 and math.isclose(float(got4), float(np19_mod.np_l1_manhattan._original(a4, b4)), rel_tol=1e-12)

    # Incompatible dtypes, endianness, alignment, dims, and strides fall back safely
    raw_unaligned = np.empty(64, dtype=np.uint8)
    unaligned_f64 = np.frombuffer(raw_unaligned.data, dtype=np.float64, count=5, offset=1)
    unaligned_f64[:] = [1.0, 2.0, 3.0, 4.0, 5.0]
    for sx, sy in [
        (np.arange(16, dtype=np.float64)[::2], np.arange(16, dtype=np.float64)[::2]),
        (np.arange(8, dtype=np.float64)[::-1], np.arange(8, dtype=np.float64)[::-1]),
    ]:
        got_s = np19_mod.np_hypot_norm_sum(sx, sy)
        assert np19_mod.np_hypot_norm_sum._last_backend == "native"
        assert math.isclose(float(got_s), float(np19_mod.np_hypot_norm_sum._original(sx, sy)), rel_tol=1e-12)
    bad_inputs = [
        (np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32), np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32)),
        (np.array([1.0, 2.0, 3.0, 4.0], dtype=">f8"), np.array([1.0, 2.0, 3.0, 4.0], dtype=">f8")),
        (np.broadcast_to(a4[:1], (8,)), np.broadcast_to(b4[:1], (8,))),
        (unaligned_f64, a4),
    ]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for x, y in bad_inputs:
            got = np19_mod.np_hypot_norm_sum(x, y)
            exp = np19_mod.np_hypot_norm_sum._original(x, y)
            assert np19_mod.np_hypot_norm_sum._last_backend == "python_fallback_incompatible_layout"
            assert math.isclose(float(got), float(exp), rel_tol=1e-6, abs_tol=1e-6)

        arr_2d = np.ones((2, 4), dtype=np.float64)
        with pytest.raises(TypeError):
            np19_mod.np_hypot_norm_sum(arr_2d, arr_2d)

        ro = a4.copy()
        ro.setflags(write=False)
        got_ro = np19_mod.np_hypot_norm_sum(ro, b4)
        assert np19_mod.np_hypot_norm_sum._last_backend == "native"
        assert math.isclose(float(got_ro), float(np19_mod.np_hypot_norm_sum._original(ro, b4)), rel_tol=1e-12)

    # Released memoryview matches Python ValueError
    mv = memoryview(np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float64))
    mv.release()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            np19_mod.np_hypot_norm_sum(mv, b4)
