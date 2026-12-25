"""Alpha.21 differential SIMD & numerical soundness tests: loop-carried recurrences, NaN/-0.0/subnormals, div-by-zero, strided aliasing."""

from __future__ import annotations

import importlib.util
import math
import struct
import subprocess
import sys
import warnings

import numpy as np
import pytest


SAF21_SRC = """
import math
from hotloop import hotloop

@hotloop
def recurrence_two_acc(xs: list[float], alpha: float) -> float:
    ema: float = 0.0
    total: float = 0.0
    for x in xs:
        ema = alpha * x + (1.0 - alpha) * ema
        total += ema
    return total

@hotloop
def cross_dep_tail(xs: list[float]) -> float:
    s1: float = 0.0
    s2: float = 0.0
    for x in xs:
        s1 += x
        s2 += s1 * 0.5
    return s2

@hotloop
def ifexp_threshold_sum(xs: list[float], t: float) -> float:
    acc: float = 0.0
    for x in xs:
        acc += (x - t) if x > t else (-0.0 if x == 0.0 else 0.0)
    return acc

@hotloop
def dual_div_sum(xs: list[float], ys: list[float], scale: float) -> float:
    n: int = min(len(xs), len(ys))
    s1: float = 0.0
    s2: float = 0.0
    for i in range(n):
        s1 += xs[i] / scale
        s2 += ys[i] * scale
    return s1 + s2

@hotloop
def short_circuit_sqrt_guard(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        acc += math.sqrt(x) if x >= 0.0 else 0.0
    return acc
"""


@pytest.fixture(scope="module")
def saf21_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha21_saf")
    src_p = td / "alpha21_saf_mod.py"
    src_p.write_text(SAF21_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha21_saf_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha21_saf_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha21_recurrence_and_cross_dep_never_simdized(saf21_mod):
    xs = np.linspace(0.5, 5.0, 128, dtype=np.float64)
    assert math.isclose(saf21_mod.recurrence_two_acc(xs, 0.2), saf21_mod.recurrence_two_acc._original(xs, 0.2), rel_tol=1e-12)
    assert saf21_mod.recurrence_two_acc._last_backend == "native"
    assert math.isclose(saf21_mod.cross_dep_tail(xs), saf21_mod.cross_dep_tail._original(xs), rel_tol=1e-12)
    assert saf21_mod.cross_dep_tail._last_backend == "native"
    # Verify neither loop emitted SIMD vector loading
    _mk_r = "def _native_recurrence_two_acc(" if "def _native_recurrence_two_acc(" in saf21_mod._mojo_src else "def _native_return_origin_recurrence_two_acc("
    _mk_c = "def _native_cross_dep_tail(" if "def _native_cross_dep_tail(" in saf21_mod._mojo_src else "def _native_return_origin_cross_dep_tail("
    fn_r = saf21_mod._mojo_src.split(_mk_r)[1].split("\ndef ")[0]
    fn_c = saf21_mod._mojo_src.split(_mk_c)[1].split("\ndef ")[0]
    assert "unsafe_load[width=4]" not in fn_r
    assert "unsafe_load[width=4]" not in fn_c


def test_alpha21_nan_negzero_subnormals_divzero_and_strided_views(saf21_mod):
    # Signed zero / NaN / inf / subnormals in IfExp SIMD
    sub = 5e-324
    arr_edges = np.array([-0.0, 0.0, sub, -sub, float("nan"), 2.0, -1.0] * 12, dtype=np.float64)
    r_nan = saf21_mod.ifexp_threshold_sum(arr_edges, 0.5)
    assert r_nan == saf21_mod.ifexp_threshold_sum._original(arr_edges, 0.5) and saf21_mod.ifexp_threshold_sum._last_backend == "native"

    arr_z = np.array([-0.0] * 64, dtype=np.float64)
    r_z = saf21_mod.ifexp_threshold_sum(arr_z, 1.0)
    e_z = saf21_mod.ifexp_threshold_sum._original(arr_z, 1.0)
    assert struct.pack(">d", r_z) == struct.pack(">d", e_z)

    arr_sub = np.array([sub, 1.0, sub, -0.0] * 20, dtype=np.float64)
    assert saf21_mod.ifexp_threshold_sum(arr_sub, 0.5) == saf21_mod.ifexp_threshold_sum._original(arr_sub, 0.5)

    # ZeroDivisionError parity in multi-acc inv_div_vars
    a = np.ones(64, dtype=np.float64)
    b = np.ones(64, dtype=np.float64)
    with pytest.raises(ZeroDivisionError):
        saf21_mod.dual_div_sum(a, b, 0.0)

    # Conditional sqrt with negative values must NOT raise ValueError eagerly
    mixed = np.array([-4.0, 9.0, -1.0, 16.0] * 20, dtype=np.float64)
    assert math.isclose(saf21_mod.short_circuit_sqrt_guard(mixed), saf21_mod.short_circuit_sqrt_guard._original(mixed), rel_tol=1e-12)
    assert saf21_mod.short_circuit_sqrt_guard._last_backend == "native"

    # Valid writable 1D strided executes natively on proven read-only kernels; broadcast falls back safely
    base = np.arange(200, dtype=np.float64)
    strided = base[::2]
    assert math.isclose(saf21_mod.ifexp_threshold_sum(strided, 50.0), saf21_mod.ifexp_threshold_sum._original(strided, 50.0), rel_tol=1e-12)
    assert saf21_mod.ifexp_threshold_sum._last_backend == "native"
    bcast = np.broadcast_to(base[:1], (100,))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert math.isclose(saf21_mod.ifexp_threshold_sum(bcast, 50.0), saf21_mod.ifexp_threshold_sum._original(bcast, 50.0), rel_tol=1e-12)
        assert "python_fallback" in saf21_mod.ifexp_threshold_sum._last_backend
