"""Alpha.20 general compilation tests: loop-local iteration, NaN/-0.0 semantics, and multi-loop reductions."""

from __future__ import annotations

import importlib.util
import math
import struct
import subprocess
import sys

import numpy as np
import pytest


GEN20_SRC = """
import math
from hotloop import hotloop

@hotloop
def multi_loop_elem_stats(xs: list[float]) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    tot: float = 0.0
    for x in xs:
        tot += x
    mu: float = tot / n
    best: float = 0.0
    for x in xs:
        d: float = abs(x - mu)
        if d > best:
            best = d
    return best

@hotloop
def live_after_loop_guard(xs: list[float]) -> float:
    x: float = -1.0
    for x in xs:
        pass_v = x + 1.0
    return x

@hotloop
def argmax_index_no_np(xs: list[float]) -> int:
    if len(xs) == 0:
        return -1
    best_i: int = 0
    best_v: float = xs[0]
    for i in range(1, len(xs)):
        v: float = xs[i]
        if v > best_v:
            best_v = v
            best_i = i
    return best_i

@hotloop
def nan_max_preserve(xs: list[float], init_v: float) -> float:
    best: float = init_v
    for x in xs:
        if x > best:
            best = x
    return best

@hotloop
def min_max_neg_zero(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        acc += min(0.0, max(-0.0, x))
    return acc
"""


@pytest.fixture(scope="module")
def gen20_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha20_gen")
    src_p = td / "alpha20_gen_mod.py"
    src_p.write_text(GEN20_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha20_gen_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha20_gen_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha20_bollinger_style_and_live_loop_var(gen20_mod):
    src = gen20_mod._mojo_src
    assert "def _ptr_multi_loop_elem_stats(" in src
    assert "_ptr_live_after_loop_guard" not in src or "unsafe_load[width=4]" not in src.split("def _ptr_argmax_index_no_np")[0].split("def _native_live_after_loop_guard")[1]

    xs = np.array([1.0, 2.5, -3.5, 4.0, 9.25, 0.5, -1.25], dtype=np.float64)
    assert math.isclose(float(gen20_mod.multi_loop_elem_stats(xs)), gen20_mod.multi_loop_elem_stats._original(xs.tolist()), rel_tol=1e-12)

    gen20_mod.live_after_loop_guard._force_native = True
    try:
        assert gen20_mod.live_after_loop_guard([1.0, 2.0, 3.0, 4.0, 7.5]) == 7.5
        assert gen20_mod.live_after_loop_guard([]) == -1.0
    finally:
        gen20_mod.live_after_loop_guard._force_native = False


def test_alpha20_argmax_never_boxes_numpy_scalar(gen20_mod):
    xs = np.array([1.0, 5.0, 3.0, 9.5, 2.0, 9.5, 4.0], dtype=np.float64)
    idx = gen20_mod.argmax_index_no_np(xs)
    assert type(idx) is int
    assert idx == 3
    assert gen20_mod.argmax_index_no_np._last_backend == "native"
    # Verify dead hotloop._buffer import was pruned for integer-only return in _ptr_argmax_index_no_np wrapper
    fc_part = gen20_mod._mojo_src.split("def _fc_argmax_index_no_np(")[1].split("\n\n")[0]
    assert "box_numpy_scalar" not in fc_part


def test_alpha20_nan_and_neg_zero_parity(gen20_mod):
    arr_nan = np.array([1.0, 5.0, float("nan"), 3.0, 2.0, 8.0], dtype=np.float64)
    assert float(gen20_mod.nan_max_preserve(arr_nan, 0.0)) == 8.0
    assert math.isnan(float(gen20_mod.nan_max_preserve(arr_nan, float("nan"))))

    arr_nz = np.array([float("-0.0"), 1.0, 2.0, 3.0, float("nan")], dtype=np.float64)
    r_hl = float(gen20_mod.min_max_neg_zero(arr_nz))
    r_py = gen20_mod.min_max_neg_zero._original(arr_nz.tolist())
    assert struct.pack(">d", r_hl) == struct.pack(">d", r_py)

    arr_nan_first = np.array([float("nan"), -0.0, 1.0, 2.0, 3.0], dtype=np.float64)
    r_nf_h = float(gen20_mod.min_max_neg_zero(arr_nan_first))
    r_nf_p = gen20_mod.min_max_neg_zero._original(arr_nan_first.tolist())
    assert struct.pack(">d", r_nf_h) == struct.pack(">d", r_nf_p)

    arr_z = np.array([-1.0, -2.0, -3.0, -4.0, -5.0], dtype=np.float64)
    r_zh = float(gen20_mod.min_max_neg_zero(arr_z))
    r_zp = gen20_mod.min_max_neg_zero._original(arr_z.tolist())
    assert struct.pack(">d", r_zh) == struct.pack(">d", r_zp)
