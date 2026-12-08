"""Alpha.22 tests for zip() SIMD reductions, compound IfExp SIMD masks, fast list unboxing, and ABI cache hardening."""

from __future__ import annotations

import array
import importlib.util
import math
import os
import subprocess
import sys
from unittest import mock

import numpy as np
import pytest

from hotloop import _native_cache


ALPHA22_SRC = """
import math
from hotloop import hotloop

@hotloop
def zip_cosine_dot_norms(a: list[float], b: list[float]) -> float:
    dot: float = 0.0
    na: float = 0.0
    nb: float = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    denom: float = math.sqrt(na * nb)
    if denom == 0.0:
        return 0.0
    return dot / denom

@hotloop
def zip_strict_weighted_band(xs: list[float], ws: list[float], lo: float, hi: float) -> float:
    tot: float = 0.0
    for x, w in zip(xs, ws, strict=True):
        val: float = (x * w) if (lo <= x <= hi and not (w <= 0.0)) else 0.0
        tot += val
    return tot

@hotloop
def compound_ifexp_band_energy(xs: list[float], ys: list[float], lo: float, hi: float) -> float:
    n: int = min(len(xs), len(ys))
    acc: float = 0.0
    for i in range(n):
        x: float = xs[i]
        y: float = ys[i]
        keep: float = abs(x - y) if ((x < lo or x > hi) and y > 0.0) else 0.0
        acc += keep
    return acc

@hotloop
def zip_strict_sqrt_domain(xs: list[float], ys: list[float]) -> float:
    tot: float = 0.0
    for x, y in zip(xs, ys, strict=True):
        tot += math.sqrt(x) * y
    return tot
"""


@pytest.fixture(scope="module")
def alpha22_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha22_simd")
    src_p = td / "alpha22_simd_mod.py"
    src_p.write_text(ALPHA22_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha22_simd_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha22_simd_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    mod._src_path = src_p
    return mod


def test_host_abi_includes_refcount_and_gil_flags():
    _native_cache.host_abi.cache_clear()
    base = _native_cache.host_abi()
    orig_get_cv = _native_cache.sysconfig.get_config_var
    for key in ("Py_TRACE_REFS", "Py_GIL_DISABLED"):
        _native_cache.host_abi.cache_clear()
        with mock.patch.object(
            _native_cache.sysconfig,
            "get_config_var",
            side_effect=lambda k, _t=key: 1 if k == _t else orig_get_cv(k),
        ):
            assert _native_cache.host_abi() != base
    _native_cache.host_abi.cache_clear()
    with mock.patch.object(_native_cache, "hasattr", return_value=True, create=True):
        assert _native_cache.host_abi() != base
    _native_cache.host_abi.cache_clear()


def test_alpha22_zip_and_compound_ifexp_simd_ir(alpha22_mod):
    src = alpha22_mod._mojo_src
    assert "unsafe_load[width=4]" in src
    assert ".select(" in src
    assert "&" in src and "|" in src and "~" in src
    assert "stack_allocation[256," in src


def test_alpha22_zip_compound_and_unbox_boundaries(alpha22_mod):
    rng = np.random.default_rng(202612)
    for n in (0, 1, 2, 3, 4, 5, 7, 63, 64, 65, 127, 128, 129, 255, 256, 257):
        a_np = rng.normal(0.0, 2.5, size=n).astype(np.float64)
        b_np = rng.uniform(0.1, 3.0, size=n).astype(np.float64)

        got_dot = alpha22_mod.zip_cosine_dot_norms(a_np, b_np)
        exp_dot = alpha22_mod.zip_cosine_dot_norms._original(a_np, b_np)
        assert math.isclose(got_dot, exp_dot, rel_tol=1e-12, abs_tol=1e-12)

        got_band = alpha22_mod.zip_strict_weighted_band(a_np, b_np, -1.0, 1.0)
        exp_band = alpha22_mod.zip_strict_weighted_band._original(a_np, b_np, -1.0, 1.0)
        assert math.isclose(got_band, exp_band, rel_tol=1e-12, abs_tol=1e-12)

        got_cmp = alpha22_mod.compound_ifexp_band_energy(a_np, b_np, -1.5, 1.5)
        exp_cmp = alpha22_mod.compound_ifexp_band_energy._original(a_np, b_np, -1.5, 1.5)
        assert math.isclose(got_cmp, exp_cmp, rel_tol=1e-12, abs_tol=1e-12)

        if n >= 64:
            assert alpha22_mod.zip_cosine_dot_norms._last_backend == "native"
            assert alpha22_mod.zip_strict_weighted_band._last_backend == "native"
            assert alpha22_mod.compound_ifexp_band_energy._last_backend == "native"

    # Forced list[float] parity across stack boundary (256) and 4-wide unroll tail sizes
    for n in (1, 3, 4, 5, 129, 255, 256, 257):
        xs_l = [float(i) * 0.1 - 5.0 for i in range(n)]
        ws_l = [1.5 if (i % 3) else -0.5 for i in range(n)]
        alpha22_mod.zip_strict_weighted_band._force_native = True
        try:
            got = alpha22_mod.zip_strict_weighted_band(xs_l, ws_l, -2.0, 2.0)
            exp = alpha22_mod.zip_strict_weighted_band._original(xs_l, ws_l, -2.0, 2.0)
            assert math.isclose(got, exp, rel_tol=1e-12, abs_tol=1e-12)
            assert alpha22_mod.zip_strict_weighted_band._last_backend == "native"
        finally:
            alpha22_mod.zip_strict_weighted_band._force_native = False

    # Mixed int inside float list at offsets 0..4 falls back cleanly under native entry
    alpha22_mod.zip_cosine_dot_norms._force_native = True
    try:
        for bad_idx in range(5):
            bad = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
            bad[bad_idx] = 7
            ws = [1.0] * 6
            assert math.isclose(
                alpha22_mod.zip_cosine_dot_norms(bad, ws),
                alpha22_mod.zip_cosine_dot_norms._original(bad, ws),
                rel_tol=1e-12,
                abs_tol=1e-12,
            )
            assert alpha22_mod.zip_cosine_dot_norms._last_backend == "python_fallback_semantics"
    finally:
        alpha22_mod.zip_cosine_dot_norms._force_native = False


def test_alpha22_zip_strict_nan_and_exception_parity(alpha22_mod):
    # strict=True length mismatch across both <4 and >=4 lengths
    for n_a, n_b in ((2, 3), (3, 2), (64, 65), (70, 64)):
        a = np.ones(n_a, dtype=np.float64)
        b = np.ones(n_b, dtype=np.float64)
        alpha22_mod.zip_strict_weighted_band._force_native = True
        try:
            with pytest.raises(ValueError):
                alpha22_mod.zip_strict_weighted_band(a, b, -10.0, 10.0)
        finally:
            alpha22_mod.zip_strict_weighted_band._force_native = False

    # Math domain error before zip strict=True mismatch raises ValueError identically
    a_dom = np.array([1.0, 4.0, -9.0, 16.0, 25.0], dtype=np.float64)
    b_dom = np.array([1.0, 1.0, 1.0, 1.0], dtype=np.float64)
    with pytest.raises(ValueError):
        alpha22_mod.zip_strict_sqrt_domain(a_dom, b_dom)

    # NaN IEEE-754 parity inside chained & not() IfExp (both NaN-propagating and NaN-filtered)
    xs_nan = np.array([float("nan"), -0.5, 0.5, float("nan"), 1.0] * 15, dtype=np.float64)
    ws_nan = np.array([float("nan"), 2.0, float("nan"), -1.0, 3.0] * 15, dtype=np.float64)
    got_nan = alpha22_mod.zip_strict_weighted_band(xs_nan, ws_nan, -1.0, 1.0)
    exp_nan = alpha22_mod.zip_strict_weighted_band._original(xs_nan, ws_nan, -1.0, 1.0)
    assert math.isnan(got_nan) and math.isnan(exp_nan)
    assert type(got_nan) is np.float64
    assert alpha22_mod.zip_strict_weighted_band._last_backend == "native"

    xs_flt = np.array([float("nan"), -0.5, 5.0, 0.25, 1.0] * 16, dtype=np.float64)
    ws_flt = np.array([2.0, 2.0, float("nan"), 4.0, -0.0] * 16, dtype=np.float64)
    got_flt = alpha22_mod.zip_strict_weighted_band(xs_flt, ws_flt, -1.0, 1.0)
    exp_flt = alpha22_mod.zip_strict_weighted_band._original(xs_flt, ws_flt, -1.0, 1.0)
    assert math.isclose(got_flt, exp_flt, rel_tol=1e-12, abs_tol=1e-12)
    assert type(got_flt) is np.float64
    assert alpha22_mod.zip_strict_weighted_band._last_backend == "native"


def test_alpha22_non_avx2_parity(alpha22_mod):
    env = os.environ.copy()
    env["HOTLOOP_NO_AVX2"] = "1"
    script = f"""
import importlib.util, math, sys, numpy as np
spec = importlib.util.spec_from_file_location("alpha22_simd_mod", {str(alpha22_mod._src_path)!r})
mod = importlib.util.module_from_spec(spec)
sys.modules["alpha22_simd_mod"] = mod
spec.loader.exec_module(mod)
rng = np.random.default_rng(99)
a = rng.normal(0.0, 2.0, size=259).astype(np.float64)
b = rng.uniform(0.1, 4.0, size=259).astype(np.float64)
for fn, args in [
    (mod.zip_cosine_dot_norms, (a, b)),
    (mod.zip_strict_weighted_band, (a, b, -1.0, 1.0)),
    (mod.compound_ifexp_band_energy, (a, b, -0.5, 0.5)),
]:
    r = fn(*args)
    e = fn._original(*args)
    assert fn._last_backend == "native"
    assert math.isclose(r, e, rel_tol=1e-12, abs_tol=1e-12), (fn.__name__, r, e)
print("ALPHA22_NO_AVX2_OK")
"""
    p = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr + "\n" + p.stdout
    assert "ALPHA22_NO_AVX2_OK" in p.stdout
