# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import array
import importlib.util
import math
import pathlib
import sys
import numpy as np
import pytest

from hotloop.backends.mojo import MojoBackend
from hotloop.decorator import _prove_empty_str_passthrough
from examples.ar_spatial import original as ar_orig
from examples.geo_distance import original as geo_orig
from examples.numpy_vector import original as npv_orig


_TARGET_SRC = """from hotloop import hotloop


@hotloop
def weighted_sensor_mix(xs: list[float], ys: list[float], gain: float) -> float:
    total: float = 0.0
    for i in range(len(xs)):
        d: float = xs[i] - ys[i]
        total += d * gain + 1.0
    return total


@hotloop(force_native=True)
def sum_i64_gen(xs: list[int]) -> int:
    return sum(x for x in xs)


@hotloop(force_native=True)
def sum_i64_pos(xs: list[int]) -> int:
    return sum(x for x in xs if x > 0)


@hotloop
def zip_dot_i64(a: list[int], b: list[int]) -> int:
    acc: int = 0
    for x, y in zip(a, b, strict=True):
        acc += x * y
    return acc


@hotloop(force_native=True)
def range_ssd_i64(a: list[int], b: list[int]) -> int:
    acc: int = 0
    for i in range(len(a)):
        d: int = a[i] - b[i]
        acc += d * d
    return acc


@hotloop(force_native=True)
def argmin_i64(xs: list[int]) -> int:
    best_v: int = xs[0]
    best_i: int = 0
    for i in range(len(xs)):
        v: int = xs[i]
        if v < best_v:
            best_v = v
            best_i = i
    return best_i


@hotloop(force_native=True)
def maxval_i64(xs: list[int]) -> int:
    best: int = xs[0]
    for x in xs:
        if x > best:
            best = x
    return best


@hotloop(force_native=True)
def neg_abs_sum_i64(xs: list[int]) -> int:
    acc: int = 0
    for x in xs:
        acc += abs(x)
    return acc


@hotloop
def neg_control_int_div_loop(xs: list[int]) -> int:
    acc: int = 0
    for x in xs:
        acc += x // 2
    return acc


@hotloop
def normalize_log_tag(text: str, keep_digits: bool) -> str:
    if not text:
        return ""
    out: str = ""
    n: int = len(text)
    i: int = 0
    while i < n:
        ch: str = text[i]
        if (ch >= "a" and ch <= "z") or (ch >= "A" and ch <= "Z") or (keep_digits and ch >= "0" and ch <= "9"):
            out += ch
        i += 1
    return out


@hotloop
def non_empty_sentinel(text: str) -> str:
    if len(text) == 0:
        return "DEFAULT"
    return text


@hotloop
def split_delim_chunks(doc: str, sep_ord: int) -> list[str]:
    out: list[str] = []
    n: int = len(doc)
    start: int = 0
    for i in range(n):
        if ord(doc[i]) == sep_ord:
            out.append(doc[start:i])
            start = i + 1
    out.append(doc[start:n])
    return out


@hotloop
def multi_op_sensor_norm(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        v: float = abs(x) * 0.5 + 1.0
        acc += v * v
    return acc


@hotloop
def single_op_sum_list(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        acc += x
    return acc
"""


@pytest.fixture(scope="module")
def tgt(tmp_path_factory):
    root = tmp_path_factory.mktemp("alpha24_unfamiliar")
    mod_p = root / "alpha24_unfam_mod.py"
    mod_p.write_text(_TARGET_SRC, encoding="utf-8")
    ok, msg, _ = MojoBackend().build(str(mod_p), engine="ast")
    assert ok, msg
    spec = importlib.util.spec_from_file_location("alpha24_unfam_mod", str(mod_p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha24_unfam_mod"] = mod
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("alpha24_unfam_mod", None)


def test_alpha24_mixed_contiguous_containers(tgt):
    xl = [1.5, -2.0, 3.25, 4.0, -5.5, 6.75, 0.25, -1.0]
    yl = [0.5, 1.0, -1.25, 2.0, 0.5, 1.75, -0.75, 3.0]
    x_np = np.array(xl, dtype=np.float64)
    y_arr = array.array("d", yl)
    y_mv = memoryview(y_arr)
    for tag, (a, b, expect_np) in [
        ("np+list", (x_np, yl, True)),
        ("list+arr", (xl, y_arr, False)),
        ("list+mv", (xl, y_mv, False)),
        ("arr+np", (y_arr, x_np, True)),
    ]:
        py_ref = tgt.weighted_sensor_mix._original(a, b, 2.5)
        got = tgt.weighted_sensor_mix(a, b, 2.5)
        assert tgt.weighted_sensor_mix._last_backend == "native", f"{tag}: {tgt.weighted_sensor_mix._last_backend}"
        assert math.isclose(float(got), float(py_ref), rel_tol=1e-12)
        if expect_np:
            assert isinstance(got, np.float64), tag
        else:
            assert type(got) is float, tag

    got_smix = tgt.weighted_sensor_mix(x_np[::2], yl[:4], 2.5)
    assert tgt.weighted_sensor_mix._last_backend == "native"
    assert math.isclose(float(got_smix), float(tgt.weighted_sensor_mix._original(x_np[::2], yl[:4], 2.5)), rel_tol=1e-12)
    _ = tgt.weighted_sensor_mix(np.broadcast_to(x_np[:1], (8,)), yl, 2.5)
    assert tgt.weighted_sensor_mix._last_backend == "python_fallback_incompatible_layout"
    _ = tgt.weighted_sensor_mix(np.array(xl, dtype=np.float32), yl, 2.5)
    assert tgt.weighted_sensor_mix._last_backend == "python_fallback_incompatible_layout"


def test_alpha24_int64_simd_reductions_and_overflow(tgt):
    fast_txt = pathlib.Path(tgt.__file__).with_name("fast.mojo").read_text(encoding="utf-8")
    assert "_is_sv0_" in fast_txt and "_simd_i64_mul" in fast_txt

    for n in [0, 1, 3, 4, 5, 7, 8, 17, 128, 257]:
        xl = [((i * 13) % 41) - 20 for i in range(n)]
        yl = [((i * 7) % 19) - 9 for i in range(n)]
        x_np = np.array(xl, dtype=np.int64)
        y_np = np.array(yl, dtype=np.int64)

        for fn, args in [
            (tgt.sum_i64_gen, (xl,)),
            (tgt.sum_i64_gen, (x_np,)),
            (tgt.sum_i64_pos, (xl,)),
            (tgt.sum_i64_pos, (x_np,)),
            (tgt.range_ssd_i64, (xl, yl)),
            (tgt.range_ssd_i64, (x_np, yl)),
            (tgt.range_ssd_i64, (x_np, y_np)),
        ]:
            got = fn(*args)
            py_ref = fn._original(*args)
            assert got == py_ref and type(got) is type(py_ref), f"{fn.__name__} n={n}"
            assert fn._last_backend == "native", f"{fn.__name__} n={n}: {fn._last_backend}"

        if n >= 8:
            got_dot = tgt.zip_dot_i64(x_np, yl)
            assert got_dot == tgt.zip_dot_i64._original(x_np, yl)
            assert isinstance(got_dot, np.int64)
            assert tgt.zip_dot_i64._last_backend == "native"

        if n >= 1:
            assert tgt.argmin_i64(xl) == tgt.argmin_i64._original(xl)
            assert tgt.argmin_i64(x_np) == tgt.argmin_i64._original(x_np)
            assert tgt.maxval_i64(xl) == tgt.maxval_i64._original(xl)
            assert tgt.maxval_i64(x_np) == tgt.maxval_i64._original(x_np)

    assert type(tgt.sum_i64_pos(np.array([-5, -2, -1, -9, -4], dtype=np.int64))) is int

    with pytest.raises(ValueError):
        tgt.zip_dot_i64(np.arange(10, dtype=np.int64), list(range(9)))

    for ov in [
        [2**62, 2**62, 2**62, 1, 2, 3, 4, 5],
        [-2**63, -1, 0, 1, 2, 3, 4, 5],
        [-2**63, 1, 2, 3, 4, 5, 6, 7],
        [2**40, 2**40, 1, 2, 3, 4, 5, 6],
        [-2**31, -2**31, 2**31 - 1, 1, 2, 3, 4, 5],
    ]:
        assert tgt.sum_i64_gen(ov) == tgt.sum_i64_gen._original(ov)
        assert tgt.neg_abs_sum_i64(ov) == tgt.neg_abs_sum_i64._original(ov)
        assert tgt.zip_dot_i64(ov, ov) == tgt.zip_dot_i64._original(ov, ov)

    assert tgt.neg_control_int_div_loop([1, 2, 3, 4, 5, 6, 7, 8]) == 16
    assert tgt.sum_i64_gen(np.array([1, 2, 3, 4, 5], dtype=np.int32)) == 15


def test_alpha24_empty_str_passthrough_and_type_guards(tgt):
    assert _prove_empty_str_passthrough(tgt.normalize_log_tag._original) == (0, (2 << 2) | 3)
    assert _prove_empty_str_passthrough(tgt.non_empty_sentinel._original) == (-1, 0)

    class MyStr(str):
        pass

    assert tgt.normalize_log_tag("", True) == ""
    assert tgt.normalize_log_tag._last_backend == "native"
    assert tgt.normalize_log_tag("a1b2!", False) == "ab"
    assert tgt.normalize_log_tag._last_backend == "native"

    sub_res = tgt.normalize_log_tag(MyStr(""), True)
    assert sub_res == "" and type(sub_res) is str
    assert tgt.normalize_log_tag._last_backend == "python_fallback_semantics"

    # Passing an int for a bool falls back cleanly and matches Python behavior
    assert tgt.normalize_log_tag("", 123) == ""  # type: ignore[arg-type]
    assert tgt.normalize_log_tag._last_backend == "python_fallback_semantics"
    # Passing an int for a str falls back and raises TypeError identically to Python
    with pytest.raises(TypeError):
        tgt.normalize_log_tag(123, True)  # type: ignore[arg-type]

    assert tgt.non_empty_sentinel("") == "DEFAULT"


def test_alpha24_unicode_maxchar_slice_materializer(tgt):
    cases = [
        ("ascii", "alpha|beta|gamma|delta|epsilon"),
        ("ucs1", "caf\u00e9|na\u00efve|ascii_only|\u00ff_end"),
        ("ucs2", "hello|\u4e16\u754c|plain_ascii|caf\u00e9|\u03b1\u03b2\u03b3"),
        ("ucs4", "ascii|caf\u00e9|\u4e16\u754c|\U0001f680rocket|\U0001f9e0brain"),
    ]
    for tag, doc in cases:
        got = tgt.split_delim_chunks(doc, ord("|"))
        py_ref = tgt.split_delim_chunks._original(doc, ord("|"))
        assert got == py_ref, tag
        assert all(type(x) is str for x in got)
        assert tgt.split_delim_chunks._last_backend == "native"

    sample_txt = "exact_identity_text"
    whole = tgt.split_delim_chunks(sample_txt, ord("|"))
    assert len(whole) == 1 and whole[0] is sample_txt


def test_alpha24_adaptive_multiop_admission(tgt):
    for n in [3, 4, 5, 7, 8]:
        xs = [float(i + 1) for i in range(n)]
        _ = ar_orig.find_closest_point_to_ray(xs, xs, xs, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        assert ar_orig.find_closest_point_to_ray._last_backend == ("native" if n >= 4 else "python_fallback_slower")
        _ = geo_orig.accumulate_haversine_distance(xs, xs)
        assert geo_orig.accumulate_haversine_distance._last_backend == ("native" if n >= 4 else "python_fallback_slower")
        _ = npv_orig.exponential_decay_filter(xs, 0.1)
        assert npv_orig.exponential_decay_filter._last_backend == ("native" if n >= 4 else "python_fallback_slower")
        _ = tgt.multi_op_sensor_norm(xs)
        assert tgt.multi_op_sensor_norm._last_backend == ("native" if n >= 4 else "python_fallback_slower")

        _ = tgt.single_op_sum_list(xs)
        assert tgt.single_op_sum_list._last_backend == ("native" if n >= 8 else "python_fallback_slower")
