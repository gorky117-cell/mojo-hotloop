# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.23 tests for 4-wide int/float list unboxing and adaptive collection admission."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import pytest


ALPHA23_UNBOX_SRC = """
from hotloop import hotloop


@hotloop
def sum_int_list_buf(xs: list[int]) -> int:
    total: int = 0
    for i in range(len(xs)):
        total += xs[i]
    return total


@hotloop
def sum_float_list_buf(xs: list[float]) -> float:
    total: float = 0.0
    for i in range(len(xs)):
        total += xs[i]
    return total


@hotloop
def count_long_strings(xs: list[str]) -> int:
    c: int = 0
    for s in xs:
        if len(s) >= 3:
            c += 1
    return c
"""


class IntSub(int):
    pass


class FloatSub(float):
    pass


class ListSub(list):
    pass


BOUNDARY_LENGTHS = (0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 127, 128, 129, 255, 256, 257, 513)


@pytest.fixture(scope="module")
def alpha23_unbox_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha23_unbox")
    src_p = td / "alpha23_unbox_mod.py"
    src_p.write_text(ALPHA23_UNBOX_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha23_unbox_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha23_unbox_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha23_4wide_unbox_ir_markers(alpha23_unbox_mod):
    src = alpha23_unbox_mod._mojo_src
    assert "_capi_unbox_int_items_into" in src
    assert "_capi_unbox_float_items_into" in src
    assert "((t0 ^ 8) | (t1 ^ 8) | (t2 ^ 8) | (t3 ^ 8)) == 0" in src


def test_alpha23_4wide_int_unboxing_boundaries_and_tags(alpha23_unbox_mod):
    patterns = [
        lambda i: (i * 17) + 1,  # lv_tag == 8 (all positive)
        lambda i: -((i * 17) + 1),  # lv_tag == 10 (all negative)
        lambda i: 0,  # lv_tag == 1 (all zero)
        lambda i: (-1) ** i * ((i * 13) % 100) if i % 5 != 0 else 0,  # mixed tags 8/10/1
        lambda i: (1 << 40) + i if i % 3 == 0 else (-(1 << 40) - i if i % 3 == 1 else i),  # 2-digit + 1-digit PyLong
        lambda i: ((1 << 62) - i) if i % 2 == 0 else (-((1 << 62) - i)),  # paired alternating 3-digit 64-bit extremes (bounded sum)
    ]
    for n in BOUNDARY_LENGTHS:
        for pat in patterns:
            data = [pat(i) for i in range(n)]
            fn = alpha23_unbox_mod.sum_int_list_buf
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                got = fn(data)
            exp = fn._original(data)
            assert got == exp and type(got) is int
            if n >= 8:
                assert fn._last_backend == "native", f"{fn.__name__} at n={n}: {fn._last_backend}"
            else:
                assert fn._last_backend.startswith("python_fallback"), f"{fn.__name__} at n={n}: {fn._last_backend}"


def test_alpha23_4wide_float_unboxing_boundaries_and_specials(alpha23_unbox_mod):
    for n in BOUNDARY_LENGTHS:
        data = [float(i) * 1.25 - 3.5 for i in range(n)]
        fn = alpha23_unbox_mod.sum_float_list_buf
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got = fn(data)
        exp = fn._original(data)
        assert math.isclose(got, exp, rel_tol=1e-12, abs_tol=1e-12)
        assert type(got) is float
        if n >= 8:
            assert fn._last_backend == "native"
        else:
            assert fn._last_backend.startswith("python_fallback")

    specials = [-0.0, 0.0, float("inf"), -0.0, 1.5, float("nan"), -2.25, 3.75, -0.0]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert math.isnan(alpha23_unbox_mod.sum_float_list_buf(specials))
        assert math.isinf(alpha23_unbox_mod.sum_float_list_buf([-0.0, 1.0, float("inf"), 2.0, 3.0, 4.0, 5.0, 6.0]))


def test_alpha23_unboxing_adversarial_overflow_subclass_and_mixed(alpha23_unbox_mod):
    for pos in (0, 1, 2, 3, 4, 9):
        xs = [1] * 10
        xs[pos] = 1 << 70
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            got = alpha23_unbox_mod.sum_int_list_buf(xs)
        assert got == alpha23_unbox_mod.sum_int_list_buf._original(xs)
        assert got > (1 << 69)
        assert alpha23_unbox_mod.sum_int_list_buf._last_backend.startswith("python_fallback")
        if pos == 0:
            assert len(w) >= 1

    sub_int_xs = [1, 2, 3, 4, IntSub(5), 6, 7, 8, 9]
    with pytest.warns(UserWarning):
        assert alpha23_unbox_mod.sum_int_list_buf(sub_int_xs) == alpha23_unbox_mod.sum_int_list_buf._original(sub_int_xs)
    assert alpha23_unbox_mod.sum_int_list_buf._last_backend.startswith("python_fallback")

    sub_float_xs = [1.0, 2.0, 3.0, 4.0, FloatSub(5.0), 6.0, 7.0, 8.0, 9.0]
    with pytest.warns(UserWarning):
        assert alpha23_unbox_mod.sum_float_list_buf(sub_float_xs) == alpha23_unbox_mod.sum_float_list_buf._original(sub_float_xs)
    assert alpha23_unbox_mod.sum_float_list_buf._last_backend.startswith("python_fallback")

    sub_list = ListSub([1, 2, 3, 4, 5, 6, 7, 8, 9])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert alpha23_unbox_mod.sum_int_list_buf(sub_list) == 45
    assert alpha23_unbox_mod.sum_int_list_buf._last_backend.startswith("python_fallback")

    mixed = [1, 2, 3, "bad", 5, 6, 7, 8, 9]
    with pytest.raises(TypeError):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            alpha23_unbox_mod.sum_int_list_buf(mixed)


def test_alpha23_adaptive_admission_thresholds(alpha23_unbox_mod):
    s15 = ["abc"] * 15
    s16 = ["abc"] * 16
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert alpha23_unbox_mod.count_long_strings(s15) == 15
    assert alpha23_unbox_mod.count_long_strings._last_backend.startswith("python_fallback")
    assert alpha23_unbox_mod.count_long_strings(s16) == 16
    assert alpha23_unbox_mod.count_long_strings._last_backend == "native"
