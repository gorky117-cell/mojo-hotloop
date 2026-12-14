# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.28 tests: safely qualified writable 1D strided buffers on proven read-only kernels & hazard rejection."""

from __future__ import annotations

import array
import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest

from hotloop.decorator import HotloopNativeExecutionError


WRITABLE28_SRC = """
from hotloop import hotloop

@hotloop
def ro_dot_f64(xs: list[float], ys: list[float]) -> float:
    tot: float = 0.0
    n: int = min(len(xs), len(ys))
    for i in range(n):
        tot += xs[i] * ys[i]
    return tot

@hotloop(force_native=True)
def ro_sum_f64_forced(xs: list[float]) -> float:
    return sum(xs)

@hotloop(strict=True)
def ro_strict_f64(xs: list[float]) -> float:
    tot: float = 0.0
    for v in xs:
        tot += v * 0.5
    return tot

@hotloop(force_native=True)
def ro_sum_i64(xs: list[int]) -> int:
    tot: int = 0
    for v in xs:
        tot += v
    return tot

@hotloop(force_native=True)
def two_param_one_mutated(xs: list[float], scratch: list[float]) -> float:
    if len(scratch) > 0:
        scratch[0] = scratch[0]
    tot: float = 0.0
    for x in xs:
        tot += x
    return tot

@hotloop(strict=True)
def strict_mut_param(xs: list[float]) -> float:
    if len(xs) > 0:
        xs[0] = xs[0]
    return sum(xs)
"""

ALIAS_NEG_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def alias_param_kernel(xs: list[float]) -> float:
    alias = xs
    tot: float = 0.0
    for v in alias:
        tot += v
    return tot
"""


@pytest.fixture(scope="module")
def wstride_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha28_wstride")
    p = td / "wstride_mod.py"
    p.write_text(WRITABLE28_SRC, encoding="utf-8")
    p_neg = td / "wstride_alias_neg.py"
    p_neg.write_text(ALIAS_NEG_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("alpha28_wstride_mod", p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha28_wstride_mod"] = mod
    spec.loader.exec_module(mod)

    s_neg = importlib.util.spec_from_file_location("alpha28_wstride_alias_neg", p_neg)
    assert s_neg is not None and s_neg.loader is not None
    mod_neg = importlib.util.module_from_spec(s_neg)
    sys.modules["alpha28_wstride_alias_neg"] = mod_neg
    s_neg.loader.exec_module(mod_neg)
    mod._alias_neg = mod_neg.alias_param_kernel
    return mod


def test_writable_strided_ndarray_and_memoryview_positive(wstride_mod):
    rng = np.random.default_rng(2801)
    base = rng.uniform(-50.0, 50.0, size=600)
    views = [
        base[::2],
        base[1::3],
        base[::-1],
        base[::-2],
        base.reshape(20, 30)[:, 7],
        memoryview(base)[::2],
        memoryview(base)[::-2],
    ]
    for v in views:
        got = wstride_mod.ro_dot_f64(v, v)
        ref = wstride_mod.ro_dot_f64._original(v, v)
        assert wstride_mod.ro_dot_f64._last_backend == "native"
        assert math.isclose(float(got), float(ref), rel_tol=1e-12, abs_tol=1e-12)

        got_s = wstride_mod.ro_strict_f64(v)
        assert wstride_mod.ro_strict_f64._last_backend == "native"
        assert math.isclose(float(got_s), float(wstride_mod.ro_strict_f64._original(v)), rel_tol=1e-12)

    # Boundaries 0, 1, 3, 4, 5, 7, 8, 9, 64, 65, 255, 256, 257 on writable strided
    for n in (0, 1, 3, 4, 5, 7, 8, 9, 64, 65, 255, 256, 257):
        sl = base[::2][:n]
        sl_rev = base[::-2][:n]
        for cand in (sl, sl_rev, memoryview(sl), memoryview(base)[::2][:n]):
            got = wstride_mod.ro_sum_f64_forced(cand)
            ref = wstride_mod.ro_sum_f64_forced._original(cand)
            assert wstride_mod.ro_sum_f64_forced._last_backend == "native"
            assert math.isclose(float(got), float(ref), rel_tol=1e-12, abs_tol=1e-12)


def test_writable_strided_mixed_containers_lifetime_and_int64(wstride_mod):
    arr_f = np.linspace(1.0, 20.0, 40, dtype=np.float64)[::2]
    arr_rev = arr_f[::-1]
    py_list = [float(x) for x in range(len(arr_f))]
    arr_std = array.array("d", py_list)
    mv_ro = memoryview(bytes(np.array(py_list, dtype=np.float64).tobytes())).cast("d")

    for rhs in (arr_rev, py_list, arr_std, mv_ro):
        got = wstride_mod.ro_dot_f64(arr_f, rhs)
        ref = wstride_mod.ro_dot_f64._original(arr_f, rhs)
        assert wstride_mod.ro_dot_f64._last_backend == "native"
        assert math.isclose(float(got), float(ref), rel_tol=1e-12)

    # Aliasing read-only forward & reverse views + post-call mutation sees updated storage
    got1 = wstride_mod.ro_dot_f64(arr_f, arr_rev)
    arr_f[0] += 100.0
    got2 = wstride_mod.ro_dot_f64(arr_f, arr_rev)
    assert math.isclose(float(got2), float(wstride_mod.ro_dot_f64._original(arr_f, arr_rev)), rel_tol=1e-12)
    assert got2 != got1

    # Buffer pin released cleanly on bytearray memoryview::cast
    ba = bytearray(array.array("q", list(range(32))).tobytes())
    mv_i = memoryview(ba).cast("q")[::2]
    got_i = wstride_mod.ro_sum_i64(mv_i)
    assert wstride_mod.ro_sum_i64._last_backend == "native"
    assert got_i == sum(mv_i)
    mv_i.release()
    ba.append(0)  # Would raise BufferError if native leaked a Py_buffer pin!

    # Int64 overflow fallback preservation on writable strided ndarray
    ovf = np.array([2**62, 1, 2**62, 2, 2**62, 3, -2**62, 4, 2**62, 5], dtype=np.int64)[::2]
    assert wstride_mod.ro_sum_i64(ovf) == wstride_mod.ro_sum_i64._original(ovf)


def test_writable_strided_hazards_and_mutating_kernels_rejected(wstride_mod):
    base = np.arange(32, dtype=np.float64)
    good_w = base[::2]

    # Kernels that mutate/alias ANY param must reject writable strided buffers
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert math.isclose(
            float(wstride_mod.two_param_one_mutated(good_w, [1.0, 2.0])),
            float(wstride_mod.two_param_one_mutated._original(good_w, [1.0, 2.0])),
        )
        assert wstride_mod.two_param_one_mutated._last_backend != "native"
        assert math.isclose(
            float(wstride_mod._alias_neg(good_w)),
            float(wstride_mod._alias_neg._original(good_w)),
        )
        assert wstride_mod._alias_neg._last_backend != "native"
    with pytest.raises(HotloopNativeExecutionError):
        wstride_mod.strict_mut_param(good_w)

    # Custom subclass & foreign non-owning __array_interface__ view MUST reject
    class SubND(np.ndarray):
        pass

    sub = good_w.view(SubND)

    class ForeignBuf:
        def __init__(self, target):
            self.__array_interface__ = dict(target.__array_interface__)

    foreign = np.asarray(ForeignBuf(good_w))
    assert not foreign.flags.owndata
    assert isinstance(foreign.base, ForeignBuf)

    bcast = np.broadcast_to(base[:1], (16,))
    f32 = np.arange(32, dtype=np.float32)[::2]
    be_f64 = np.arange(32, dtype=">f8")[::2]
    raw = np.zeros(260, dtype=np.uint8)
    unaligned = np.ndarray(shape=(12,), dtype=np.dtype(np.float64), buffer=raw.data[1:], strides=(16,))

    for bad in (sub, foreign, bcast, f32, be_f64, unaligned):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got = wstride_mod.ro_sum_f64_forced(bad)
            ref = wstride_mod.ro_sum_f64_forced._original(bad)
            assert math.isclose(float(got), float(ref))
            assert wstride_mod.ro_sum_f64_forced._last_backend != "native"
        with pytest.raises(HotloopNativeExecutionError):
            wstride_mod.ro_strict_f64(bad)
