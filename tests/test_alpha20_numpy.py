"""Alpha.20 tests for NumPy/PEP-3118 SIMD exp/log/min/max, extrema value reductions, and loop-element iteration."""

from __future__ import annotations

import array
import importlib.util
import math
import os
import subprocess
import sys

import numpy as np
import pytest


NP20_SRC = """
import math
from hotloop import hotloop

@hotloop
def np_relu_sum(xs: list[float], bias: float) -> float:
    acc: float = 0.0
    for x in xs:
        acc += max(0.0, x + bias)
    return acc

@hotloop
def np_clipped_l1(a: list[float], b: list[float], lo: float, hi: float) -> float:
    acc: float = 0.0
    n: int = min(len(a), len(b))
    for i in range(n):
        d: float = min(hi, max(lo, a[i] - b[i]))
        acc += abs(d)
    return acc

@hotloop
def np_softmax_denom(xs: list[float], m: float) -> float:
    acc: float = 0.0
    for x in xs:
        acc += math.exp(x - m)
    return acc

@hotloop
def np_neg_entropy(ps: list[float], qs: list[float]) -> float:
    acc: float = 0.0
    n: int = min(len(ps), len(qs))
    for i in range(n):
        acc -= ps[i] * math.log(qs[i])
    return acc

@hotloop
def np_max_elem_val(xs: list[float], init_v: float) -> float:
    best: float = init_v
    for x in xs:
        if x > best:
            best = x
    return best

@hotloop
def np_min_elem_val(xs: list[float], init_v: float) -> float:
    best: float = init_v
    for i in range(len(xs)):
        v: float = xs[i]
        if v < best:
            best = v
    return best

@hotloop
def np_scaled_z_max(xs: list[float], mu: float, sd: float) -> float:
    best: float = -1.0
    for x in xs:
        z: float = abs(x - mu) / sd
        if z > best:
            best = z
    return best
"""


@pytest.fixture(scope="module")
def np20_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha20_np")
    src_p = td / "alpha20_np_mod.py"
    src_p.write_text(NP20_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha20_np_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha20_np_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    mod._src_path = src_p
    return mod


def test_alpha20_simd_codegen_markers(np20_mod):
    src = np20_mod._mojo_src
    for fn in ("np_relu_sum", "np_clipped_l1", "np_softmax_denom", "np_neg_entropy", "np_max_elem_val", "np_min_elem_val", "np_scaled_z_max"):
        assert f"def _ptr_{fn}(" in src, fn
    assert "_simd_max_f64(" in src
    assert "_simd_min_f64(" in src
    assert "_simd_exp(" in src
    assert "types_ptr[unsafe_offset=14]" in src
    assert "unsafe_load[width=4]" in src


def test_alpha20_numpy_relu_clip_exp_log_extrema(np20_mod):
    rng = np.random.RandomState(42)
    xs = rng.randn(259).astype(np.float64)
    ys = rng.randn(259).astype(np.float64)
    pos = np.abs(xs) + 0.05

    for n in (0, 1, 2, 3, 4, 5, 17, 259):
        xa = xs[:n]
        ya = ys[:n]
        pa = pos[:n]
        xl = xa.tolist()
        yl = ya.tolist()
        pl = pa.tolist()

        r_np = np20_mod.np_relu_sum(xa, 0.25)
        r_py = np20_mod.np_relu_sum._original(xl, 0.25)
        assert np20_mod.np_relu_sum._last_backend == ("native" if n >= 4 else "python_fallback_slower")
        assert isinstance(r_np, np.float64) if n >= 4 else isinstance(r_np, float)
        assert math.isclose(float(r_np), r_py, rel_tol=1e-12, abs_tol=1e-12)

        c_np = np20_mod.np_clipped_l1(xa, ya, -0.5, 0.5)
        c_py = np20_mod.np_clipped_l1._original(xl, yl, -0.5, 0.5)
        assert math.isclose(float(c_np), c_py, rel_tol=1e-12, abs_tol=1e-12)

        s_np = np20_mod.np_softmax_denom(xa, 0.1)
        s_py = np20_mod.np_softmax_denom._original(xl, 0.1)
        assert math.isclose(float(s_np), s_py, rel_tol=1e-12, abs_tol=1e-12)

        e_np = np20_mod.np_neg_entropy(pa, pa)
        e_py = np20_mod.np_neg_entropy._original(pl, pl)
        assert math.isclose(float(e_np), e_py, rel_tol=1e-12, abs_tol=1e-12)

        mx_np = np20_mod.np_max_elem_val(xa, -1e9)
        mx_py = np20_mod.np_max_elem_val._original(xl, -1e9)
        assert float(mx_np) == mx_py

        mn_np = np20_mod.np_min_elem_val(xa, 1e9)
        mn_py = np20_mod.np_min_elem_val._original(xl, 1e9)
        assert float(mn_np) == mn_py

        z_np = np20_mod.np_scaled_z_max(xa, 0.1, 2.5)
        z_py = np20_mod.np_scaled_z_max._original(xl, 0.1, 2.5)
        assert math.isclose(float(z_np), z_py, rel_tol=1e-12, abs_tol=1e-12)


def test_alpha20_array_memoryview_and_numpy_scalar_boxing(np20_mod):
    arr = array.array("d", [-1.5, 0.25, 2.0, -0.5, 3.5, 1.25])
    mv = memoryview(arr)
    res_arr = np20_mod.np_relu_sum(arr, 0.0)
    res_mv = np20_mod.np_relu_sum(mv, 0.0)
    assert type(res_arr) is float
    assert type(res_mv) is float
    assert float(res_arr) == np20_mod.np_relu_sum._original(list(arr), 0.0)
    assert float(res_mv) == float(res_arr)

    ro = np.array([-1.5, 0.25, 2.0, -0.5, 3.5, 1.25], dtype=np.float64)
    ro.setflags(write=False)
    assert isinstance(np20_mod.np_max_elem_val(ro, -10.0), np.float64)
    assert float(np20_mod.np_max_elem_val(ro, -10.0)) == 3.5

    with np20_mod.np_relu_sum._original.__globals__.get("warnings", __import__("warnings")).catch_warnings(record=True):
        pass
    # Forced list[float] remains plain Python float
    np20_mod.np_max_elem_val._force_native = True
    try:
        r_list = np20_mod.np_max_elem_val(list(arr), -10.0)
        assert type(r_list) is float
        assert r_list == 3.5
    finally:
        np20_mod.np_max_elem_val._force_native = False


def test_alpha20_exception_and_no_avx2_parity(np20_mod):
    bad_exp = np.array([0.0, 1.0, 800.0, 0.5, 0.0, 0.0], dtype=np.float64)
    with pytest.raises(OverflowError):
        np20_mod.np_softmax_denom(bad_exp, 0.0)

    inf_exp = np.array([0.0, float("-inf"), float("inf"), float("nan"), 1.0], dtype=np.float64)
    res_inf = np20_mod.np_softmax_denom(inf_exp, 0.0)
    assert math.isnan(float(res_inf))

    bad_log_zero = np.array([1.0, 2.0, 0.0, 4.0, 5.0], dtype=np.float64)
    with pytest.raises(ValueError):
        np20_mod.np_neg_entropy(bad_log_zero, bad_log_zero)

    bad_log_neg = np.array([1.0, 2.0, 3.0, -0.1, 5.0], dtype=np.float64)
    with pytest.raises(ValueError):
        np20_mod.np_neg_entropy(bad_log_neg, bad_log_neg)

    xs = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float64)
    with pytest.raises(ZeroDivisionError):
        np20_mod.np_scaled_z_max(xs, 0.0, 0.0)
    # Empty array -> zero iterations -> NO ZeroDivisionError
    assert float(np20_mod.np_scaled_z_max(xs[:0], 0.0, 0.0)) == -1.0

    # HOTLOOP_NO_AVX2=1 subprocess parity check
    code = (
        f"import importlib.util, numpy as np, math; "
        f"s = importlib.util.spec_from_file_location('m', {str(np20_mod._src_path)!r}); "
        f"m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
        f"a = np.linspace(0.1, 2.5, 37); "
        f"assert math.isclose(float(m.np_softmax_denom(a, 0.5)), m.np_softmax_denom._original(a.tolist(), 0.5), rel_tol=1e-12); "
        f"assert math.isclose(float(m.np_neg_entropy(a, a)), m.np_neg_entropy._original(a.tolist(), a.tolist()), rel_tol=1e-12); "
        f"assert float(m.np_max_elem_val(a, -1.0)) == max(a.tolist()); "
        f"print('NO_AVX2_OK')"
    )
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert "NO_AVX2_OK" in r.stdout
