# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.23 compiler generalization tests for conditional sum SIMD and sum/GenExp SIMD."""

from __future__ import annotations

import array
import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


ALPHA23_COMP_SRC = """
import math
from hotloop import hotloop


@hotloop
def simd_sum_zip_gen(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@hotloop
def simd_sum_filtered_gen(xs: list[float], lo: float, hi: float) -> float:
    return sum(abs(x) for x in xs if lo <= x <= hi)


@hotloop
def simd_sum_start_gen(xs: list[float]) -> float:
    return sum((x * x for x in xs), 12.5)


@hotloop
def simd_cond_if_sum(xs: list[float], thresh: float) -> float:
    acc: float = -0.0
    for x in xs:
        if x > thresh:
            acc += x * x
    return acc


@hotloop
def simd_cond_if_sub(xs: list[float], thresh: float) -> float:
    acc: float = -0.0
    for x in xs:
        if x > thresh:
            acc -= x
    return acc


@hotloop
def simd_cond_ifelse_zip(xs: list[float], ws: list[float], gate: float) -> float:
    acc: float = 0.0
    for x, w in zip(xs, ws):
        v: float = x * w
        if w > gate:
            acc += v
        else:
            acc += x * 0.25
    return acc


@hotloop
def simd_zip_strict_gen(a: list[float], b: list[float]) -> float:
    return sum(x + y for x, y in zip(a, b, strict=True))


@hotloop
def neg_raising_if_sum(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        if x > 0.0:
            acc += 1.0 / x
    return acc


@hotloop
def neg_mixed_ops_if(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        if x > 0.0:
            acc += x
        else:
            acc -= x
    return acc


@hotloop
def neg_shadowed_gen(xs: list[float]) -> float:
    x: float = 10.0
    s: float = sum(x * 2.0 for x in xs)
    return s + x
"""


@pytest.fixture(scope="module")
def alpha23_comp_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha23_comp")
    src_p = td / "alpha23_comp_mod.py"
    src_p.write_text(ALPHA23_COMP_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha23_comp_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha23_comp_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def _ptr_fn_body(mojo_src: str, name: str) -> str:
    return mojo_src.split(f"def {name}(")[1].split("\ndef ")[0]


def test_alpha23_general_simd_ir_and_negative_controls(alpha23_comp_mod):
    src = alpha23_comp_mod._mojo_src
    for fn in (
        "_ptr_simd_sum_zip_gen",
        "_ptr_simd_sum_filtered_gen",
        "_ptr_simd_sum_start_gen",
        "_ptr_simd_cond_if_sum",
        "_ptr_simd_cond_if_sub",
        "_ptr_simd_cond_ifelse_zip",
        "_ptr_simd_zip_strict_gen",
    ):
        assert "unsafe_load[width=4]" in _ptr_fn_body(src, fn), f"Expected 4-wide SIMD in {fn}"

    for neg_fn in ("_ptr_neg_raising_if_sum", "_ptr_neg_mixed_ops_if", "_ptr_neg_shadowed_gen"):
        assert "unsafe_load[width=4]" not in _ptr_fn_body(src, neg_fn), f"Unexpected SIMD in negative control {neg_fn}"


def test_alpha23_general_simd_differential_boundaries_and_containers(alpha23_comp_mod):
    for n in (0, 1, 2, 3, 4, 7, 8, 9, 15, 16, 17, 65, 257):
        xs = [float((i % 19) - 9) * 0.75 for i in range(n)]
        ws = [float((i % 7) - 2) * 0.5 for i in range(n)]
        pairs = [
            (alpha23_comp_mod.simd_sum_zip_gen, (xs, ws)),
            (alpha23_comp_mod.simd_sum_filtered_gen, (xs, -3.0, 4.0)),
            (alpha23_comp_mod.simd_sum_start_gen, (xs,)),
            (alpha23_comp_mod.simd_cond_if_sum, (xs, 1.5)),
            (alpha23_comp_mod.simd_cond_if_sub, (xs, 1.5)),
            (alpha23_comp_mod.simd_cond_ifelse_zip, (xs, ws, 0.25)),
            (alpha23_comp_mod.simd_zip_strict_gen, (xs, ws)),
            (alpha23_comp_mod.neg_mixed_ops_if, (xs,)),
            (alpha23_comp_mod.neg_shadowed_gen, (xs,)),
        ]
        for fn, args in pairs:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                got = fn(*args)
            exp = fn._original(*args)
            assert math.isclose(got, exp, rel_tol=1e-11, abs_tol=1e-11), f"{fn.__name__} n={n}: {got} vs {exp}"
            if n >= 8:
                assert fn._last_backend == "native"

        if n >= 8:
            na = np.array(xs, dtype=np.float64)
            nb = np.array(ws, dtype=np.float64)
            got_np = alpha23_comp_mod.simd_sum_zip_gen(na, nb)
            assert isinstance(got_np, np.float64)
            assert math.isclose(float(got_np), alpha23_comp_mod.simd_sum_zip_gen._original(xs, ws), rel_tol=1e-11, abs_tol=1e-11)

            arr_a = array.array("d", xs)
            mv_b = memoryview(nb)
            got_buf = alpha23_comp_mod.simd_cond_ifelse_zip(arr_a, mv_b, 0.25)
            assert type(got_buf) is float
            assert math.isclose(got_buf, alpha23_comp_mod.simd_cond_ifelse_zip._original(xs, ws, 0.25), rel_tol=1e-11, abs_tol=1e-11)


def test_alpha23_general_simd_signed_zero_nan_exception_and_fallback(alpha23_comp_mod):
    # -0.0 preservation when conditional branch is never taken across 4-wide lanes
    neg_ones = [-1.0] * 12
    z_add = alpha23_comp_mod.simd_cond_if_sum(neg_ones, 5.0)
    z_sub = alpha23_comp_mod.simd_cond_if_sub(neg_ones, 5.0)
    assert z_add == 0.0 and math.copysign(1.0, z_add) == -1.0
    assert z_sub == 0.0 and math.copysign(1.0, z_sub) == -1.0

    # NaN propagation
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        nan_xs = [1.0, 2.0, float("nan"), 4.0, 5.0, 6.0, 7.0, 8.0]
        # IEEE-754: nan > 0.0 and -10.0 <= nan <= 10.0 are both False, so filtered sums skip NaN just like Python
        assert alpha23_comp_mod.simd_cond_if_sum(nan_xs, 0.0) == alpha23_comp_mod.simd_cond_if_sum._original(nan_xs, 0.0) == 195.0
        assert alpha23_comp_mod.simd_sum_filtered_gen(nan_xs, -10.0, 10.0) == alpha23_comp_mod.simd_sum_filtered_gen._original(nan_xs, -10.0, 10.0)
        # Whereas unconditional branch / zip propagation produces NaN
        assert math.isnan(alpha23_comp_mod.simd_cond_ifelse_zip(nan_xs, [1.0] * 8, 5.0))
        assert math.isnan(alpha23_comp_mod.simd_sum_zip_gen(nan_xs, [1.0] * 8))

    # strict=True length mismatch ValueError parity
    with pytest.raises(ValueError):
        alpha23_comp_mod.simd_zip_strict_gen([1.0] * 10, [1.0] * 9)

    # Valid writable 1D strided executes natively; broadcast zero-stride falls back safely
    strided = np.arange(32, dtype=np.float64)[::2]
    got_strided = alpha23_comp_mod.simd_cond_if_sum(strided, 5.0)
    assert math.isclose(got_strided, alpha23_comp_mod.simd_cond_if_sum._original(strided, 5.0))
    assert alpha23_comp_mod.simd_cond_if_sum._last_backend == "native"
    bcast = np.broadcast_to(strided[:1], (16,))
    got_bcast = alpha23_comp_mod.simd_cond_if_sum(bcast, 5.0)
    assert math.isclose(got_bcast, alpha23_comp_mod.simd_cond_if_sum._original(bcast, 5.0))
    assert alpha23_comp_mod.simd_cond_if_sum._last_backend == "python_fallback_incompatible_layout"

    # Zero division non-SIMD negative control exact parity
    assert math.isclose(
        alpha23_comp_mod.neg_raising_if_sum([0.0, 2.0, 4.0, 0.0, 1.0, 2.0, 4.0, 8.0]),
        alpha23_comp_mod.neg_raising_if_sum._original([0.0, 2.0, 4.0, 0.0, 1.0, 2.0, 4.0, 8.0]),
    )
