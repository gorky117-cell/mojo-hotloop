"""Alpha.21 tests for multi-accumulator SIMD reductions, IfExp thresholds, and non-AVX2 parity."""

from __future__ import annotations

import array
import importlib.util
import math
import os
import subprocess
import sys
import warnings

import numpy as np
import pytest


NP21_SRC = """
import math
from hotloop import hotloop

@hotloop
def np_cosine_sim(a: list[float], b: list[float]) -> float:
    n: int = min(len(a), len(b))
    if n == 0:
        return 0.0
    dot: float = 0.0
    na: float = 0.0
    nb: float = 0.0
    for i in range(n):
        ai: float = a[i]
        bi: float = b[i]
        dot += ai * bi
        na += ai * ai
        nb += bi * bi
    denom: float = math.sqrt(na * nb)
    if denom == 0.0:
        return 0.0
    return dot / denom

@hotloop
def np_batch_moments_std(xs: list[float]) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    sx: float = 0.0
    sx2: float = 0.0
    for x in xs:
        sx += x
        sx2 += x * x
    inv_n: float = 1.0 / float(n)
    mu: float = sx * inv_n
    var_v: float = max(0.0, sx2 * inv_n - mu * mu)
    return math.sqrt(var_v)

@hotloop
def np_option_payoff_and_notional(prices: list[float], weights: list[float], strike: float, scale: float) -> float:
    n: int = min(len(prices), len(weights))
    pnl: float = 0.0
    wt_notional: float = 0.0
    for i in range(n):
        px: float = prices[i]
        w: float = weights[i]
        payoff: float = (px - strike) if px > strike else 0.0
        pnl += w * payoff
        wt_notional += (w * px) if px > 0.0 else 0.0
    if wt_notional == 0.0:
        return 0.0
    return (pnl * scale) / wt_notional

@hotloop
def np_weighted_threshold_sensor(vals: list[float], thresh: float, gain: float, floor_v: float, bias_i: int) -> float:
    tot_w: float = 0.0
    for v in vals:
        adj: float = (v - thresh) * gain if v > thresh else floor_v
        tot_w += adj + float(bias_i)
    return tot_w
"""


@pytest.fixture(scope="module")
def np21_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha21_np")
    src_p = td / "alpha21_np_mod.py"
    src_p.write_text(NP21_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha21_np_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha21_np_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    mod._src_path = src_p
    return mod


def test_alpha21_simd_ir_for_multi_acc_and_ifexp(np21_mod):
    src = np21_mod._mojo_src
    assert src.count("_term_v_") >= 6
    assert ".select(" in src
    assert "Float64(bias_i)" in src


def test_alpha21_numpy_array_memoryview_list_parity(np21_mod):
    rng = np.random.default_rng(2026)
    for n in (0, 1, 3, 4, 5, 7, 63, 64, 65, 257):
        a_np = rng.normal(10.0, 4.0, size=n).astype(np.float64)
        b_np = rng.uniform(0.1, 3.0, size=n).astype(np.float64)
        exp_c = np21_mod.np_cosine_sim._original(a_np, b_np)
        got_c = np21_mod.np_cosine_sim(a_np, b_np)
        assert math.isclose(got_c, exp_c, rel_tol=1e-12, abs_tol=1e-12)
        if n >= 64:
            assert np21_mod.np_cosine_sim._last_backend == "native"

        exp_m = np21_mod.np_batch_moments_std._original(a_np)
        got_m = np21_mod.np_batch_moments_std(a_np)
        assert math.isclose(got_m, exp_m, rel_tol=1e-12, abs_tol=1e-12)
        if n >= 64:
            assert np21_mod.np_batch_moments_std._last_backend == "native"

        exp_p = np21_mod.np_option_payoff_and_notional._original(a_np, b_np, 9.5, 100.0)
        got_p = np21_mod.np_option_payoff_and_notional(a_np, b_np, 9.5, 100.0)
        assert math.isclose(got_p, exp_p, rel_tol=1e-12, abs_tol=1e-12)
        if n >= 64:
            assert np21_mod.np_option_payoff_and_notional._last_backend == "native"

        exp_s = np21_mod.np_weighted_threshold_sensor._original(a_np, 10.0, 1.5, -0.25, 2)
        got_s = np21_mod.np_weighted_threshold_sensor(a_np, 10.0, 1.5, -0.25, 2)
        assert math.isclose(got_s, exp_s, rel_tol=1e-12, abs_tol=1e-12)
        if n >= 64:
            assert np21_mod.np_weighted_threshold_sensor._last_backend == "native"

    # array.array and memoryview parity
    arr_a = array.array("d", rng.normal(5.0, 2.0, size=129))
    arr_b = array.array("d", rng.uniform(0.5, 2.0, size=129))
    assert math.isclose(np21_mod.np_cosine_sim(arr_a, arr_b), np21_mod.np_cosine_sim._original(arr_a, arr_b), rel_tol=1e-12, abs_tol=1e-12)
    assert np21_mod.np_cosine_sim._last_backend == "native"
    mv_a = memoryview(arr_a)
    assert math.isclose(np21_mod.np_batch_moments_std(mv_a), np21_mod.np_batch_moments_std._original(mv_a), rel_tol=1e-12, abs_tol=1e-12)
    assert np21_mod.np_batch_moments_std._last_backend == "native"

    # list[float] forced native and large automatic native
    lst_a = list(arr_a)
    lst_b = list(arr_b)
    np21_mod.np_option_payoff_and_notional._force_native = True
    try:
        assert math.isclose(
            np21_mod.np_option_payoff_and_notional(lst_a, lst_b, 5.0, 10.0),
            np21_mod.np_option_payoff_and_notional._original(lst_a, lst_b, 5.0, 10.0),
            rel_tol=1e-12,
            abs_tol=1e-12,
        )
        assert np21_mod.np_option_payoff_and_notional._last_backend == "native"
    finally:
        np21_mod.np_option_payoff_and_notional._force_native = False


def test_alpha21_non_avx2_parity(np21_mod):
    env = os.environ.copy()
    env["HOTLOOP_NO_AVX2"] = "1"
    script = f"""
import importlib.util, math, sys, numpy as np
spec = importlib.util.spec_from_file_location("alpha21_np_mod", {str(np21_mod._src_path)!r})
mod = importlib.util.module_from_spec(spec)
sys.modules["alpha21_np_mod"] = mod
spec.loader.exec_module(mod)
rng = np.random.default_rng(77)
a = rng.normal(3.0, 2.0, size=259).astype(np.float64)
b = rng.uniform(0.2, 4.0, size=259).astype(np.float64)
for fn, args in [
    (mod.np_cosine_sim, (a, b)),
    (mod.np_batch_moments_std, (a,)),
    (mod.np_option_payoff_and_notional, (a, b, 2.5, 50.0)),
    (mod.np_weighted_threshold_sensor, (a, 3.0, 1.25, -0.5, 3)),
]:
    r = fn(*args)
    e = fn._original(*args)
    assert fn._last_backend == "native"
    assert math.isclose(r, e, rel_tol=1e-12, abs_tol=1e-12), (fn.__name__, r, e)
print("NO_AVX2_PARITY_OK")
"""
    p = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr + "\n" + p.stdout
    assert "NO_AVX2_PARITY_OK" in p.stdout
