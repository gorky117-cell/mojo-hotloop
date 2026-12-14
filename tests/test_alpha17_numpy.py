"""Alpha.17 tests for expanded zero-copy PEP-3118 NumPy and buffer support."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest


NP_SRC = """
import math
from hotloop import hotloop

@hotloop
def np_for_scaled(a: list[float]) -> float:
    s: float = 0.0
    for x in a:
        s += x * 1.5
    return s

@hotloop
def np_builtin_sum_f(a: list[float]) -> float:
    return sum(a)

@hotloop
def np_builtin_sum_i(a: list[int]) -> int:
    return sum(a)

@hotloop
def np_genexpr_norm2(a: list[float]) -> float:
    return sum(x * x for x in a)

@hotloop
def np_zip_dot(a: list[float], b: list[float]) -> float:
    s: float = 0.0
    for x, y in zip(a, b):
        s += x * y
    return s

@hotloop
def np_cosine_sim(a: list[float], b: list[float]) -> float:
    dot: float = 0.0
    na: float = 0.0
    nb: float = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / math.sqrt(na * nb)

@hotloop
def np_weighted_l2(a: list[float], b: list[float], w: list[float]) -> float:
    acc: float = 0.0
    for i in range(min(len(a), len(b), len(w))):
        d: float = a[i] - b[i]
        acc += w[i] * d * d
    return acc

@hotloop
def np_enum_weighted(a: list[float]) -> float:
    s: float = 0.0
    for i, x in enumerate(a):
        s += (i + 1) * x
    return s

@hotloop
def np_enum_offset(a: list[float]) -> float:
    s: float = 0.0
    for i, x in enumerate(a, 1):
        s += i * x
    return s

@hotloop
def np_reversed_horner(a: list[float]) -> float:
    s: float = 0.0
    for x in reversed(a):
        s = s * 0.5 + x
    return s

@hotloop
def np_any_gt(a: list[int], thresh: int) -> bool:
    return any(x > thresh for x in a)

@hotloop
def np_all_nonneg(a: list[int]) -> bool:
    return all(x >= 0 for x in a)

@hotloop(force_native=True)
def np_forced_sum(a: list[float]) -> float:
    s: float = 0.0
    for x in a:
        s += x
    return s

@hotloop
def np_first_only(a: list[float]) -> float:
    return a[0]
"""


@pytest.fixture(scope="module")
def np_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha17_np")
    src_p = td / "alpha17_np_mod.py"
    src_p.write_text(NP_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha17_np_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha17_np_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha17_numpy_ptr_codegen_and_loops(np_mod):
    for fn_name in (
        "np_for_scaled",
        "np_builtin_sum_f",
        "np_builtin_sum_i",
        "np_genexpr_norm2",
        "np_zip_dot",
        "np_cosine_sim",
        "np_weighted_l2",
        "np_enum_weighted",
        "np_enum_offset",
        "np_reversed_horner",
        "np_any_gt",
        "np_all_nonneg",
    ):
        assert f"_ptr_{fn_name}(" in np_mod._mojo_src

    assert "_ptr_np_first_only(" not in np_mod._mojo_src

    a = np.linspace(0.5, 10.5, 100, dtype=np.float64)
    b = np.linspace(1.0, 5.0, 100, dtype=np.float64)
    w = np.linspace(0.25, 1.25, 100, dtype=np.float64)
    ai = np.arange(-5, 95, dtype=np.int64)
    ai_nonneg = np.arange(0, 50, dtype=np.int64)

    for fn, args in (
        (np_mod.np_for_scaled, (a,)),
        (np_mod.np_builtin_sum_f, (a,)),
        (np_mod.np_builtin_sum_i, (ai,)),
        (np_mod.np_genexpr_norm2, (a,)),
        (np_mod.np_zip_dot, (a, b)),
        (np_mod.np_zip_dot, (a[:25], b)),
        (np_mod.np_cosine_sim, (a, b)),
        (np_mod.np_weighted_l2, (a, b, w)),
        (np_mod.np_enum_weighted, (a,)),
        (np_mod.np_enum_offset, (a,)),
        (np_mod.np_reversed_horner, (a[:20],)),
        (np_mod.np_any_gt, (ai, 50)),
        (np_mod.np_any_gt, (ai, 999)),
        (np_mod.np_all_nonneg, (ai,)),
        (np_mod.np_all_nonneg, (ai_nonneg,)),
    ):
        got = fn(*args)
        exp = fn._original(*args)
        assert math.isclose(float(got), float(exp), rel_tol=1e-12, abs_tol=1e-12)
        assert fn._last_backend == "native", (fn.__name__, fn._last_backend)
        assert type(got) is type(exp), (fn.__name__, type(got), type(exp))

    # Memoryview + ndarray zero-copy zip and pure Python list pair
    got_mv = np_mod.np_zip_dot(a, memoryview(b))
    exp_mv = np_mod.np_zip_dot._original(a, memoryview(b))
    assert math.isclose(float(got_mv), float(exp_mv), rel_tol=1e-12)
    assert np_mod.np_zip_dot._last_backend == "native"

    py_a = a.tolist()
    py_b = b.tolist()
    got_py = np_mod.np_zip_dot(py_a, py_b)
    exp_py = np_mod.np_zip_dot._original(py_a, py_b)
    assert math.isclose(float(got_py), float(exp_py), rel_tol=1e-12)
    assert np_mod.np_zip_dot._last_backend == "native"

    # Alpha.28: contiguous/valid 1D strided ndarray + list execute natively with NumPy scalar parity;
    # broadcast/incompatible layouts still fall back safely.
    got_mix = np_mod.np_zip_dot(a, py_b)
    exp_mix = np_mod.np_zip_dot._original(a, py_b)
    assert math.isclose(float(got_mix), float(exp_mix), rel_tol=1e-12)
    assert type(got_mix) is type(exp_mix)
    assert np_mod.np_zip_dot._last_backend == "native"
    got_strided_mix = np_mod.np_zip_dot(a[::2], py_b[:50])
    assert math.isclose(float(got_strided_mix), float(np_mod.np_zip_dot._original(a[::2], py_b[:50])), rel_tol=1e-12)
    assert np_mod.np_zip_dot._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        _ = np_mod.np_zip_dot(np.broadcast_to(a[:1], (50,)), py_b[:50])
        assert np_mod.np_zip_dot._last_backend == "python_fallback_incompatible_layout"


def test_alpha17_numpy_thresholds_layouts_and_safety(np_mod):
    a = np.linspace(1.0, 20.0, 32, dtype=np.float64)

    # Read-only array and contiguous memoryview use native zero-copy
    ro = a.copy()
    ro.setflags(write=False)
    mv = memoryview(a)
    assert math.isclose(np_mod.np_for_scaled(ro), np_mod.np_for_scaled._original(ro))
    assert np_mod.np_for_scaled._last_backend == "native"
    assert math.isclose(np_mod.np_for_scaled(mv), np_mod.np_for_scaled._original(mv))
    assert np_mod.np_for_scaled._last_backend == "native"

    # Length thresholds (default: len <= 3 falls back, len >= 4 native; force_native runs len=1..3 natively)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for small_n in (0, 1, 2, 3):
            sub = np.arange(1, small_n + 1, dtype=np.float64)
            assert np_mod.np_for_scaled(sub) == np_mod.np_for_scaled._original(sub)
            assert np_mod.np_for_scaled._last_backend == "python_fallback_slower"
            assert np_mod.np_builtin_sum_f(sub) == np_mod.np_builtin_sum_f._original(sub)
            assert np_mod.np_builtin_sum_f._last_backend == "python_fallback_slower"
            if small_n >= 1:
                assert np_mod.np_forced_sum(sub) == np_mod.np_forced_sum._original(sub)
                assert np_mod.np_forced_sum._last_backend == "native"

        sub4 = np.arange(1, 5, dtype=np.float64)
        assert np_mod.np_for_scaled(sub4) == np_mod.np_for_scaled._original(sub4)
        assert np_mod.np_for_scaled._last_backend == "native"

        # Non-loop scalar indexing preserves high admission threshold
        assert np_mod.np_first_only(a) == np_mod.np_first_only._original(a)
        assert np_mod.np_first_only._last_backend == "python_fallback_slower"

        # Incompatible dtypes, byte order, strided, unaligned, and 2D arrays safely fall back
        arr_f32 = np.ones(16, dtype=np.float32)
        arr_be = np.ones(16, dtype=">f8")
        arr_strided = a[::2]
        arr_2d = np.ones((4, 4), dtype=np.float64)
        raw = bytearray(16 * 8 + 1)
        arr_unaligned = np.ndarray(shape=(16,), dtype=np.float64, buffer=memoryview(raw)[1:], strides=(8,))
        arr_unaligned[:] = 2.0

        assert math.isclose(np_mod.np_for_scaled(arr_strided), np_mod.np_for_scaled._original(arr_strided))
        assert np_mod.np_for_scaled._last_backend == "native"
        arr_bcast = np.broadcast_to(a[:1], (16,))
        for bad in (arr_f32, arr_be, arr_bcast, arr_unaligned):
            assert math.isclose(np_mod.np_for_scaled(bad), np_mod.np_for_scaled._original(bad))
            assert np_mod.np_for_scaled._last_backend == "python_fallback_incompatible_layout"
        assert np_mod.np_for_scaled(arr_2d[0]) == np_mod.np_for_scaled._original(arr_2d[0])
        assert np_mod.np_for_scaled._last_backend == "native"

        # Int64 overflow inside zero-copy NumPy reduction falls back cleanly to exact Python
        big_i = np.array([1 << 62, 1 << 62, 1 << 62, 1 << 62], dtype=np.int64)
        assert np_mod.np_builtin_sum_i(big_i) == np_mod.np_builtin_sum_i._original(big_i)
        assert np_mod.np_builtin_sum_i._last_backend == "python_fallback_overflow"


def test_alpha17_numpy_concurrent(np_mod):
    a = np.linspace(1.0, 50.0, 256, dtype=np.float64)
    b = np.linspace(2.0, 10.0, 256, dtype=np.float64)
    exp = np_mod.np_cosine_sim._original(a, b)

    def _worker(_idx: int) -> float:
        res = np_mod.np_cosine_sim(a, b)
        assert np_mod.np_cosine_sim._last_backend == "native"
        return float(res)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outs = list(pool.map(_worker, range(64)))
    for v in outs:
        assert math.isclose(v, float(exp), rel_tol=1e-12)
