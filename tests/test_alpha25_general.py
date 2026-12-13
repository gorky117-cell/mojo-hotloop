# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.25 general Python, math stdlib, and generator-expression NumPy provenance tests."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


GEN25_SRC = """
import math
from hotloop import hotloop

@hotloop
def math_trig_hyp_bench(x: float, y: float) -> float:
    return (
        math.tan(x)
        + math.tanh(x)
        + math.atan(y)
        + math.copysign(x, y)
    )

@hotloop
def math_exp_log_suite(x: float, y: float) -> float:
    return math.expm1(x) + math.log1p(y) + math.log2(y + 2.0) + math.log10(y + 2.0)

@hotloop
def math_inv_trig_suite(x: float) -> float:
    return math.sinh(x) + math.cosh(x) + math.asin(x * 0.5) + math.acos(x * 0.5)

@hotloop
def math_tan_probe(x: float) -> float:
    return math.tan(x)

@hotloop
def math_log1p_probe(x: float) -> float:
    return math.log1p(x)

@hotloop
def math_log2_probe(x: float) -> float:
    return math.log2(x)

@hotloop
def math_log10_probe(x: float) -> float:
    return math.log10(x)

@hotloop
def math_expm1_probe(x: float) -> float:
    return math.expm1(x)

@hotloop
def math_sinh_probe(x: float) -> float:
    return math.sinh(x)

@hotloop
def math_cosh_probe(x: float) -> float:
    return math.cosh(x)

@hotloop
def math_asin_probe(x: float) -> float:
    return math.asin(x)

@hotloop
def math_acos_probe(x: float) -> float:
    return math.acos(x)

@hotloop
def range_dot_sum(a: list[float], b: list[float]) -> float:
    return sum(a[i] * b[i] for i in range(len(a)))

@hotloop
def range_filtered_sum(a: list[float], thresh: float) -> float:
    return sum(a[i] * 2.0 for i in range(len(a)) if a[i] > thresh)

@hotloop
def zip_filtered_start_sum(a: list[float], b: list[float], cutoff: float) -> float:
    return sum((x * y for x, y in zip(a, b) if x > cutoff), 0.5)

@hotloop(force_native=True)
def forced_range_sum_i64(a: list[int], b: list[int]) -> int:
    return sum(a[i] - b[i] for i in range(len(a)))

@hotloop
def math_floor_still_fallback(x: float) -> int:
    return math.floor(x)

@hotloop
def math_ceil_still_fallback(x: float) -> int:
    return math.ceil(x)
"""

ROUND2_FALLBACK_SRC = """
from hotloop import hotloop

@hotloop
def round_2arg_still_fallback(x: float) -> float:
    return round(x, 2)
"""


@pytest.fixture(scope="module")
def gen25_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha25_general")
    src_p = td / "gen25_mod.py"
    src_p.write_text(GEN25_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("gen25_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gen25_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src

    fb_p = td / "round2_fb_mod.py"
    fb_p.write_text(ROUND2_FALLBACK_SRC, encoding="utf-8")
    fb_spec = importlib.util.spec_from_file_location("round2_fb_mod", fb_p)
    assert fb_spec is not None and fb_spec.loader is not None
    fb_mod = importlib.util.module_from_spec(fb_spec)
    sys.modules["round2_fb_mod"] = fb_mod
    fb_spec.loader.exec_module(fb_mod)
    mod._round2_fb = fb_mod.round_2arg_still_fallback
    return mod


def test_alpha25_math_stdlib_parity_and_exceptions(gen25_mod):
    for h in ("_checked_math_tan", "_checked_math_expm1", "_checked_math_log1p", "_checked_math_log2", "_checked_math_sinh", "_checked_math_asin", "_checked_math_copysign"):
        assert h in gen25_mod._mojo_src

    for x, y in [(0.3, -1.5), (-0.7, 2.25), (0.0, -0.0), (-0.0, 0.0), (1.0, 0.5)]:
        g1 = gen25_mod.math_trig_hyp_bench(x, y)
        e1 = gen25_mod.math_trig_hyp_bench._original(x, y)
        assert math.isclose(g1, e1, rel_tol=1e-14, abs_tol=1e-14)
        assert math.copysign(1.0, gen25_mod.math_trig_hyp_bench(0.0, -0.0)) == math.copysign(1.0, gen25_mod.math_trig_hyp_bench._original(0.0, -0.0))
        assert gen25_mod.math_trig_hyp_bench._last_backend == "native"

        g2 = gen25_mod.math_exp_log_suite(x, max(y, -0.5))
        e2 = gen25_mod.math_exp_log_suite._original(x, max(y, -0.5))
        assert math.isclose(g2, e2, rel_tol=1e-14, abs_tol=1e-14)
        assert gen25_mod.math_exp_log_suite._last_backend == "native"

        g3 = gen25_mod.math_inv_trig_suite(x)
        e3 = gen25_mod.math_inv_trig_suite._original(x)
        assert math.isclose(g3, e3, rel_tol=1e-14, abs_tol=1e-14)
        assert gen25_mod.math_inv_trig_suite._last_backend == "native"

    assert math.isnan(gen25_mod.math_tan_probe(float("nan")))
    assert gen25_mod.math_tan_probe._last_backend == "native"
    assert math.isnan(gen25_mod.math_asin_probe(float("nan")))
    assert gen25_mod.math_asin_probe._last_backend == "native"
    assert gen25_mod.math_cosh_probe(float("inf")) == float("inf")
    assert gen25_mod.math_cosh_probe._last_backend == "native"

    domain_cases = [
        (gen25_mod.math_tan_probe, float("inf"), ValueError),
        (gen25_mod.math_tan_probe, float("-inf"), ValueError),
        (gen25_mod.math_log1p_probe, -1.0, ValueError),
        (gen25_mod.math_log1p_probe, -2.5, ValueError),
        (gen25_mod.math_log2_probe, 0.0, ValueError),
        (gen25_mod.math_log2_probe, -0.0, ValueError),
        (gen25_mod.math_log10_probe, -1e-9, ValueError),
        (gen25_mod.math_asin_probe, 1.0001, ValueError),
        (gen25_mod.math_acos_probe, -1.0001, ValueError),
        (gen25_mod.math_acos_probe, float("inf"), ValueError),
        (gen25_mod.math_expm1_probe, 1000.0, OverflowError),
        (gen25_mod.math_sinh_probe, 1000.0, OverflowError),
        (gen25_mod.math_cosh_probe, -1000.0, OverflowError),
    ]
    for fn, bad_x, exc_tp in domain_cases:
        with pytest.raises(exc_tp):
            fn(bad_x)

    # Monkeypatch guard triggers safe Python fallback
    orig_log2 = math.log2
    try:
        math.log2 = lambda _v: 42.0  # type: ignore[assignment]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert gen25_mod.math_log2_probe(8.0) == 42.0
            assert gen25_mod.math_log2_probe._last_backend == "python_fallback_semantics"
    finally:
        math.log2 = orig_log2
    assert gen25_mod.math_log2_probe(8.0) == 3.0
    assert gen25_mod.math_log2_probe._last_backend == "native"

    # Deliberate legacy fallbacks remain preserved
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert gen25_mod.math_floor_still_fallback(3.7) == 3
        assert gen25_mod.math_floor_still_fallback._last_backend == "python_fallback_semantics"
        assert gen25_mod.math_ceil_still_fallback(3.2) == 4
        assert gen25_mod.math_ceil_still_fallback._last_backend == "python_fallback_semantics"
        assert gen25_mod._round2_fb(2.675) == gen25_mod._round2_fb._original(2.675)
        assert "python_fallback" in gen25_mod._round2_fb._last_backend


def test_alpha25_range_and_filtered_start_sum_provenance(gen25_mod):
    assert "_ptr_range_dot_sum" in gen25_mod._mojo_src
    assert "_sptr_range_dot_sum" in gen25_mod._mojo_src
    assert "unsafe_load[width=4]" in gen25_mod._mojo_src.split("def _ptr_zip_filtered_start_sum")[1].split("def _sptr_")[0]

    la = [1e16, 1.0, -1e16, 2.0, 0.5, -0.25, 4.0, -4.0]
    lb = [1.0, 1.0, 1.0, 1.0, 2.0, 4.0, 0.5, 0.5]
    na = np.array(la, dtype=np.float64)
    nb = np.array(lb, dtype=np.float64)
    ro_a = np.array([1.0, 99.0, 2.0, 99.0, -3.0, 99.0, 4.0, 99.0, 5.0, 99.0], dtype=np.float64)[::2]
    ro_b = np.array([2.0, 0.0, 3.0, 0.0, 4.0, 0.0, 5.0, 0.0, 6.0, 0.0], dtype=np.float64)[::2]
    ro_a.setflags(write=False)
    ro_b.setflags(write=False)

    # Catastrophic cancellation preserved on list, NumPy provenance preserved on ndarray/strided ndarray
    got_l = gen25_mod.range_dot_sum(la, lb)
    assert got_l == gen25_mod.range_dot_sum._original(la, lb)
    assert type(got_l) is float
    assert gen25_mod.range_dot_sum._last_backend == "native"

    got_np = gen25_mod.range_dot_sum(na, nb)
    assert type(got_np) is np.float64
    assert math.isclose(float(got_np), float(gen25_mod.range_dot_sum._original(na, nb)), rel_tol=1e-12, abs_tol=1e-12)
    assert gen25_mod.range_dot_sum._last_backend == "native"

    got_ro = gen25_mod.range_dot_sum(ro_a, ro_b)
    assert type(got_ro) is np.float64
    assert got_ro == gen25_mod.range_dot_sum._original(ro_a, ro_b)
    assert gen25_mod.range_dot_sum._last_backend == "native"

    # Filtered range sum: all-filtered -> Python float; some-matched -> np.float64
    got_f_hit = gen25_mod.range_filtered_sum(na, 0.0)
    assert type(got_f_hit) is np.float64
    assert math.isclose(float(got_f_hit), float(gen25_mod.range_filtered_sum._original(na, 0.0)), rel_tol=1e-12, abs_tol=1e-12)
    got_f_miss = gen25_mod.range_filtered_sum(na, 1e20)
    assert type(got_f_miss) is float and got_f_miss == 0.0

    # Filtered zip sum with non-zero start -> SIMD on contiguous ndarray + exact all-filtered start return
    got_z_hit = gen25_mod.zip_filtered_start_sum(na, nb, 0.0)
    assert type(got_z_hit) is np.float64
    assert math.isclose(float(got_z_hit), float(gen25_mod.zip_filtered_start_sum._original(na, nb, 0.0)), rel_tol=1e-12, abs_tol=1e-12)
    assert gen25_mod.zip_filtered_start_sum._last_backend == "native"

    got_z_miss = gen25_mod.zip_filtered_start_sum(na, nb, 1e20)
    assert type(got_z_miss) is float and got_z_miss == 0.5
    assert gen25_mod.zip_filtered_start_sum._last_backend == "native"

    got_z_list = gen25_mod.zip_filtered_start_sum(la, lb, 0.0)
    assert type(got_z_list) is float
    assert got_z_list == gen25_mod.zip_filtered_start_sum._original(la, lb, 0.0)
    assert gen25_mod.zip_filtered_start_sum._last_backend == "native"

    # Int64 range sum on empty & strided read-only ndarray
    ia = np.arange(0, 20, dtype=np.int64)[::2]
    ib = np.arange(10, 30, dtype=np.int64)[::-2]
    ia.setflags(write=False)
    ib.setflags(write=False)
    assert type(gen25_mod.forced_range_sum_i64(ia[:0], ib[:0])) is int
    assert gen25_mod.forced_range_sum_i64(ia[:0], ib[:0]) == 0
    got_i = gen25_mod.forced_range_sum_i64(ia, ib)
    assert type(got_i) is np.int64 and got_i == gen25_mod.forced_range_sum_i64._original(ia, ib)
    assert gen25_mod.forced_range_sum_i64._last_backend == "native"
