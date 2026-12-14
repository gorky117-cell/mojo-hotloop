# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.25 tests: narrowly qualified 1D read-only strided buffer native execution & safety controls."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

from hotloop._buffer import numeric_lease_info, verify_strided_extent
from hotloop.decorator import HotloopNativeExecutionError


STRIDED25_SRC = """
import math
from hotloop import hotloop

@hotloop
def weighted_strided_f64(xs: list[float], ys: list[float], scale: float) -> float:
    tot: float = 0.0
    for x, y in zip(xs, ys, strict=True):
        tot += abs(x - y) * scale
    return tot

@hotloop(force_native=True)
def forced_strided_f64_sum(xs: list[float]) -> float:
    return sum(xs)

@hotloop
def strided_i64_indexed(xs: list[int]) -> int:
    n: int = len(xs)
    if n == 0:
        return 0
    acc: int = xs[-1] * 3
    for i, v in enumerate(xs):
        acc += (i + 1) * v
    return acc

@hotloop
def strided_f64_reversed_in(xs: list[float], needle: float) -> float:
    acc: float = 0.0
    for v in reversed(xs):
        acc = acc * 0.5 + v
    has_it: int = 1 if (needle in xs) else 0
    return acc + float(has_it * 10)

@hotloop(force_native=True)
def strided_i64_in_only(xs: list[int], target: int) -> int:
    if target not in xs:
        return -xs[-1] if len(xs) > 0 else 0
    return xs[0] + len(xs)

@hotloop(force_native=True)
def strided_i64_contains_count(xs: list[int], target: int) -> int:
    if target not in xs:
        return -xs[-1] if len(xs) > 0 else 0
    return xs.count(target) * 100 + xs.index(target)

@hotloop(strict=True)
def strict_strided_sum(xs: list[float]) -> float:
    return sum(xs)

@hotloop(force_native=True)
def canonical_ar_dot_like(a: list[float], b: list[float]) -> float:
    tot: float = 0.0
    n: int = min(len(a), len(b))
    for i in range(n):
        tot += a[i] * b[i]
    return tot

@hotloop(strict=True)
def strict_mutating_strided_kernel(xs: list[float]) -> float:
    tot: float = 0.0
    for x in xs:
        tot += x
    if len(xs) > 0:
        xs[0] = 0.0
    return tot

@hotloop(force_native=True)
def mutating_strided_kernel(xs: list[float]) -> float:
    tot: float = 0.0
    for x in xs:
        tot += x
    if len(xs) > 0:
        xs[0] = xs[0]
    return tot
"""


@pytest.fixture(scope="module")
def strided25_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha25_strided")
    src_p = td / "strided25_mod.py"
    src_p.write_text(STRIDED25_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("strided25_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["strided25_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha25_sptr_code_emitted_and_lease_api_unchanged(strided25_mod):
    assert "def _sptr_weighted_strided_f64(" in strided25_mod._mojo_src
    assert "_ptr_weighted_strided_f64" in strided25_mod._mojo_src
    assert "_pstride_" in strided25_mod._mojo_src

    base = np.arange(16, dtype=np.float64)
    ro = base[::2]
    ro.setflags(write=False)
    # Contiguous lease helper keeps rejecting strided buffers as designed.
    assert numeric_lease_info(ro, "float64")[1] == -2
    mv = memoryview(ro)
    assert verify_strided_extent(mv, int(ro.ctypes.data), len(ro), ro.strides[0]) is True


def test_alpha25_positive_and_negative_strided_readonly_native(strided25_mod):
    a_base = np.linspace(-5.5, 19.25, 33, dtype=np.float64)
    b_base = np.linspace(10.0, -3.0, 33, dtype=np.float64)

    # Positive non-unit stride (::2 and ::3)
    ro_a2 = a_base[::2]
    ro_b2 = b_base[::2]
    ro_a2.setflags(write=False)
    ro_b2.setflags(write=False)
    out2 = strided25_mod.weighted_strided_f64(ro_a2, ro_b2, 1.5)
    exp2 = strided25_mod.weighted_strided_f64._original(ro_a2, ro_b2, 1.5)
    assert math.isclose(float(out2), float(exp2), rel_tol=1e-13, abs_tol=1e-13)
    assert strided25_mod.weighted_strided_f64._last_backend == "native"

    # Negative stride (::-1 and ::-2) + mixed contiguous+strided + mixed strided+list
    ro_rev_a = a_base[::-2]
    ro_rev_a.setflags(write=False)
    ro_rev_b = np.ascontiguousarray(b_base[:len(ro_rev_a)])
    out_mixed_buf = strided25_mod.weighted_strided_f64(ro_rev_a, ro_rev_b, 2.0)
    exp_mixed_buf = strided25_mod.weighted_strided_f64._original(ro_rev_a, ro_rev_b, 2.0)
    assert math.isclose(float(out_mixed_buf), float(exp_mixed_buf), rel_tol=1e-13, abs_tol=1e-13)
    assert strided25_mod.weighted_strided_f64._last_backend == "native"

    py_list_b = ro_b2[:len(ro_rev_a)].tolist()
    out_mixed_list = strided25_mod.weighted_strided_f64(ro_rev_a, py_list_b, 0.75)
    exp_mixed_list = strided25_mod.weighted_strided_f64._original(ro_rev_a, py_list_b, 0.75)
    assert math.isclose(float(out_mixed_list), float(exp_mixed_list), rel_tol=1e-13, abs_tol=1e-13)
    assert strided25_mod.weighted_strided_f64._last_backend == "native"

    # Read-only strided memoryview (backed by read-only ndarray and bytes)
    mv_rev = memoryview(ro_rev_a)
    assert mv_rev.readonly is True
    out_mv = strided25_mod.weighted_strided_f64(mv_rev, ro_rev_b, 1.25)
    exp_mv = strided25_mod.weighted_strided_f64._original(mv_rev, ro_rev_b, 1.25)
    assert math.isclose(float(out_mv), float(exp_mv), rel_tol=1e-13, abs_tol=1e-13)
    assert strided25_mod.weighted_strided_f64._last_backend == "native"

    raw_bytes = ro_rev_b.tobytes()
    mv_bytes_strided = memoryview(raw_bytes).cast("d")[::-2]
    out_mvb = strided25_mod.forced_strided_f64_sum(mv_bytes_strided)
    assert math.isclose(float(out_mvb), float(sum(mv_bytes_strided)), rel_tol=1e-13, abs_tol=1e-13)
    assert strided25_mod.forced_strided_f64_sum._last_backend == "native"

    # Strict zip length mismatch with strided buffers -> ValueError
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            strided25_mod.weighted_strided_f64(ro_a2, ro_rev_a[:-1], 1.0)


def test_alpha25_strided_lengths_0_1_3_4_and_int64_ops(strided25_mod):
    full_f = np.array([1e16, 1.0, 2.0, -1e16, 0.5, 1e16, 3.0, -1e16, 0.25, 4.0, 5.0, 6.0], dtype=np.float64)
    ro_cancel = full_f[::2]  # [1e16, 2.0, 0.5, 3.0, 0.25, 5.0]
    ro_cancel.setflags(write=False)

    # Length boundaries: 0, 1, 3, 4 on forced native & default admission
    for ln in (0, 1, 3, 4, 6):
        sub = ro_cancel[:ln]
        sub_rev = ro_cancel[::-1][:ln]
        assert strided25_mod.forced_strided_f64_sum(sub) == strided25_mod.forced_strided_f64_sum._original(sub)
        assert strided25_mod.forced_strided_f64_sum._last_backend == "native"
        assert strided25_mod.forced_strided_f64_sum(sub_rev) == strided25_mod.forced_strided_f64_sum._original(sub_rev)
        assert strided25_mod.forced_strided_f64_sum._last_backend == "native"

    # Default admission at len=3 triggers python_fallback_slower (validator recognizes read-only strided!)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert math.isclose(
            float(strided25_mod.weighted_strided_f64(ro_cancel[:3], ro_cancel[:3], 1.0)),
            float(strided25_mod.weighted_strided_f64._original(ro_cancel[:3], ro_cancel[:3], 1.0)),
        )
        assert strided25_mod.weighted_strided_f64._last_backend == "python_fallback_slower"

    # Read-only strided int64 indexed + negative index + enumerate
    ibase = np.arange(-12, 20, dtype=np.int64)
    iro_p = ibase[::3]
    iro_p.setflags(write=False)
    iro_n = ibase[::-2]
    iro_n.setflags(write=False)
    for iv in (iro_p, iro_n, iro_p[0:0], iro_p[:1]):
        res = strided25_mod.strided_i64_indexed(iv)
        exp = strided25_mod.strided_i64_indexed._original(iv)
        assert res == exp
        if len(iv) >= 4:
            assert strided25_mod.strided_i64_indexed._last_backend == "native"

    # reversed and in on strided float64 ndarray; ndarray.count/index fallback parity
    f_ro = np.array([1.5, 9.0, 2.5, 9.0, 3.5, 2.5, 4.5, 9.0, 5.5, 2.5], dtype=np.float64)[::2]
    f_ro.setflags(write=False)
    assert math.isclose(
        float(strided25_mod.strided_f64_reversed_in(f_ro, 3.5)),
        float(strided25_mod.strided_f64_reversed_in._original(f_ro, 3.5)),
    )
    assert strided25_mod.strided_f64_reversed_in._last_backend == "native"
    assert math.isclose(
        float(strided25_mod.strided_f64_reversed_in(f_ro, 99.5)),
        float(strided25_mod.strided_f64_reversed_in._original(f_ro, 99.5)),
    )
    assert strided25_mod.strided_f64_reversed_in._last_backend == "native"

    iro_big = np.arange(-128, 128, dtype=np.int64)[::-2]
    iro_big.setflags(write=False)
    iro_list = iro_big.tolist() * 4
    assert strided25_mod.strided_i64_in_only(iro_big, int(iro_big[3])) == strided25_mod.strided_i64_in_only._original(iro_big, int(iro_big[3]))
    assert strided25_mod.strided_i64_in_only._last_backend == "native"
    assert strided25_mod.strided_i64_in_only(iro_big, 999999) == strided25_mod.strided_i64_in_only._original(iro_big, 999999)
    assert strided25_mod.strided_i64_in_only._last_backend == "native"
    assert strided25_mod.strided_i64_contains_count(iro_list, iro_list[3]) == strided25_mod.strided_i64_contains_count._original(iro_list, iro_list[3])
    assert strided25_mod.strided_i64_contains_count._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(AttributeError):
            strided25_mod.strided_i64_contains_count(iro_n, int(iro_n[3]))
        assert strided25_mod.strided_i64_contains_count._last_backend == "python_fallback_semantics"


def test_alpha25_strided_safety_negative_controls(strided25_mod):
    base = np.arange(32, dtype=np.float64)
    w_stride = base[::2]  # writeable=True -> safe natively for proven read-only kernels
    w_rev = base[::-1]    # writeable=True -> safe natively for proven read-only kernels
    w_mv = memoryview(base)[::2]  # readonly=False -> safe natively for proven read-only kernels
    bcast = np.broadcast_to(base[:1], (16,))  # stride=0, writeable=False -> MUST reject
    f32 = np.arange(32, dtype=np.float32)[::2]
    f32.setflags(write=False)
    be_f64 = np.arange(32, dtype=">f8")[::2]
    be_f64.setflags(write=False)

    # Unaligned read-only strided ndarray
    raw = np.zeros(260, dtype=np.uint8)
    unaligned_dt = np.dtype(np.float64)
    unaligned = np.ndarray(shape=(12,), dtype=unaligned_dt, buffer=raw.data[1:], strides=(16,))
    unaligned.setflags(write=False)

    # Proven read-only kernels admit safe aligned native-endian writable 1D strided views
    for good_w in (w_stride, w_rev, w_mv):
        res_g = strided25_mod.canonical_ar_dot_like(good_w, good_w)
        assert math.isclose(float(res_g), float(strided25_mod.canonical_ar_dot_like._original(good_w, good_w)))
        assert strided25_mod.canonical_ar_dot_like._last_backend == "native"
        assert math.isclose(float(strided25_mod.strict_strided_sum(good_w)), float(strided25_mod.strict_strided_sum._original(good_w)))
        assert strided25_mod.strict_strided_sum._last_backend == "native"
        # Mutating / non-read-only-proven kernels MUST still reject writable strided buffers
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m_res = strided25_mod.mutating_strided_kernel(good_w)
            assert math.isclose(float(m_res), float(strided25_mod.mutating_strided_kernel._original(good_w)))
            assert strided25_mod.mutating_strided_kernel._last_backend in (
                "python_fallback_incompatible_layout",
                "python_fallback_semantics",
                "python_fallback",
            )
        with pytest.raises(HotloopNativeExecutionError):
            strided25_mod.strict_mutating_strided_kernel(good_w)

    for bad in (bcast, f32, be_f64, unaligned):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = strided25_mod.canonical_ar_dot_like(bad, bad)
            assert math.isclose(float(res), float(strided25_mod.canonical_ar_dot_like._original(bad, bad)))
            assert strided25_mod.canonical_ar_dot_like._last_backend in (
                "python_fallback_incompatible_layout",
                "python_fallback_semantics",
            )
        with pytest.raises(HotloopNativeExecutionError):
            strided25_mod.strict_strided_sum(bad)
