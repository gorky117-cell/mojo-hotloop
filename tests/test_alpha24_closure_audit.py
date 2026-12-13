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
import os
import random
import sys
import warnings

import numpy as np
import pytest

from hotloop.backends.mojo import MojoBackend
from hotloop.decorator import _prove_empty_str_passthrough

_GLOBAL_TAG = "GLOBAL_VAL"


_AUDIT_MOD_SRC = """import math
from hotloop import hotloop

@hotloop
def audit_split_on_ch(s: str, ch_ord: int) -> list[str]:
    out: list[str] = []
    n: int = len(s)
    st: int = 0
    for i in range(n):
        if ord(s[i]) == ch_ord:
            out.append(s[st:i])
            st = i + 1
    out.append(s[st:n])
    return out

@hotloop(force_native=True)
def audit_i64_sum(xs: list[int], start_v: int) -> int:
    acc: int = start_v
    for x in xs:
        acc += x
    return acc

@hotloop(force_native=True)
def audit_i64_sub(xs: list[int], start_v: int) -> int:
    acc: int = start_v
    for x in xs:
        acc -= x
    return acc

@hotloop(force_native=True)
def audit_i64_zip_dot(a: list[int], b: list[int]) -> int:
    acc: int = 0
    for x, y in zip(a, b, strict=True):
        acc += x * y
    return acc

@hotloop(force_native=True)
def audit_i64_pos_gen(xs: list[int]) -> int:
    return sum(x for x in xs if x > 0)

@hotloop(force_native=True)
def audit_fmin_first_tie(xs: list[float]) -> float:
    best: float = xs[0]
    for x in xs:
        if x < best:
            best = x
    return best

@hotloop(force_native=True)
def audit_fmax_first_tie(xs: list[float]) -> float:
    best: float = xs[0]
    for x in xs:
        if x > best:
            best = x
    return best

@hotloop(force_native=True)
def audit_argmin_first(xs: list[int]) -> int:
    bv: int = xs[0]
    bi: int = 0
    for i in range(len(xs)):
        v: int = xs[i]
        if v < bv:
            bv = v
            bi = i
    return bi

@hotloop(force_native=True)
def audit_argmin_last_le(xs: list[int]) -> int:
    bv: int = xs[0]
    bi: int = 0
    for i in range(len(xs)):
        v: int = xs[i]
        if v <= bv:
            bv = v
            bi = i
    return bi

@hotloop
def audit_mixed_fdot(a: list[float], b: list[float]) -> float:
    acc: float = 0.0
    for x, y in zip(a, b, strict=True):
        acc += x * y
    return acc

@hotloop(force_native=True)
def audit_sum_f64_gen(xs: list[float]) -> float:
    return sum(x for x in xs)

@hotloop(force_native=True)
def audit_sum_f64_filt(xs: list[float]) -> float:
    return sum(x for x in xs if x > 0.0)

@hotloop
def audit_empty_ok(text: str, flag: bool = True) -> str:
    if not text:
        return ""
    out: str = ""
    n: int = len(text)
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch != " " or flag:
            out += ch
        i += 1
    return out

@hotloop(strict=True)
def audit_empty_strict(text: str) -> str:
    if not text:
        return ""
    out: str = ""
    n: int = len(text)
    i: int = 0
    while i < n:
        out += text[i]
        i += 1
    return out
"""


@pytest.fixture(scope="module")
def aud(tmp_path_factory):
    root = tmp_path_factory.mktemp("alpha24_audit")
    mp = root / "alpha24_audit_mod.py"
    mp.write_text(_AUDIT_MOD_SRC, encoding="utf-8")
    ok, msg, _ = MojoBackend().build(str(mp), engine="ast")
    assert ok, msg
    spec = importlib.util.spec_from_file_location("alpha24_audit_mod", str(mp))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha24_audit_mod"] = mod
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("alpha24_audit_mod", None)


def test_a2_unicode_materialization_exhaustive_and_randomized(aud):
    # Boundary & special codepoint cases across ASCII, UCS-1, UCS-2, UCS-4, NUL, combining marks
    boundary_strings = [
        "",
        "|",
        "\x00|\x7f|\x80|\xff|\u0100|\uffff|\U00010000|\U0010ffff",
        "e\u0301|a\x00b|plain_ascii",
        "\x7f" * 5 + "|" + "\x80" * 9 + "|" + "\xff" * 4 + "|" + "\u0100" * 7,
        "\uffff" * 6 + "|" + "\U00010000" * 3 + "|" + "pure_ascii_chunk_here",
        "no_delim_single_full_chunk_identity",
    ]
    for s in boundary_strings:
        got = aud.audit_split_on_ch(s, ord("|"))
        ref = aud.audit_split_on_ch._original(s, ord("|"))
        assert got == ref
        assert all(type(c) is str for c in got)
        assert aud.audit_split_on_ch._last_backend == "native"
        if "|" not in s:
            assert got[0] is s

    # Lone surrogates preserved identically (codepoint-level UCS-2 slicing)
    sur = "ab|\ud800cd|\udfffef|ascii"
    got_sur = aud.audit_split_on_ch(sur, ord("|"))
    assert got_sur == aud.audit_split_on_ch._original(sur, ord("|"))
    assert aud.audit_split_on_ch._last_backend == "native"

    # Subclass must fall back safely (never bypass exact check or preserve subclass identity incorrectly)
    class SubStr(str):
        pass

    sub_s = SubStr("a|b")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sub_got = aud.audit_split_on_ch(sub_s, ord("|"))
    assert sub_got == ["a", "b"] and all(type(c) is str for c in sub_got)
    assert aud.audit_split_on_ch._last_backend == "python_fallback_semantics"

    # Randomized differential sweep across mixed widths & chunk boundaries (0..37 lengths)
    rng = random.Random(202604)
    alphabet = [
        "a", "Z", "\x00", "\x7f", "\x80", "\xe9", "\xff",
        "\u0100", "\u0301", "\u4e16", "\uffff", "\U00010000", "\U0001f680", "\U0010ffff",
    ]
    for _ in range(150):
        n = rng.randint(0, 80)
        chars = [rng.choice(alphabet) if rng.random() > 0.15 else "|" for _ in range(n)]
        txt = "".join(chars)
        got = aud.audit_split_on_ch(txt, ord("|"))
        ref = aud.audit_split_on_ch._original(txt, ord("|"))
        assert got == ref
        assert all(type(c) is str for c in got)
        assert aud.audit_split_on_ch._last_backend == "native"


def test_a3_int64_simd_overflow_recovery_and_strict_zip(aud):
    # Alternating +-2**62 (lane overflows after block 0 while sequential stays bounded -> break-to-scalar keeps native)
    alt62 = [(1 << 62) - i if i % 2 == 0 else -((1 << 62) - i) for i in range(19)]
    assert aud.audit_i64_sum(alt62, 0) == aud.audit_i64_sum._original(alt62, 0)
    assert aud.audit_i64_sum._last_backend == "native"

    # Sequential overflow hidden by lane accumulation (`[+2**62, +2**62, -2**62, -2**62]` cancels to 0!)
    seq_hidden_4 = [1 << 62, 1 << 62, -(1 << 62), -(1 << 62)]
    seq_hidden_8 = seq_hidden_4 + [-(1 << 62), -(1 << 62), 1 << 62, 1 << 62]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert aud.audit_i64_sum(seq_hidden_4, 0) == 0
        assert aud.audit_i64_sum(seq_hidden_8, 0) == 0
        # Cross-lane / explicit start boundary near 2**63-1 and -2**63
        assert aud.audit_i64_sum([-1, -1, -1, -1], (1 << 63) - 1) == (1 << 63) - 5
        assert aud.audit_i64_sum([1, -1, 1, -1], (1 << 63) - 1) == (1 << 63) - 1
        assert aud.audit_i64_sub([-(1 << 63), 1, 2, 3], 0) == aud.audit_i64_sub._original([-(1 << 63), 1, 2, 3], 0)

    # Exact multiplication boundary around 2**31 (fits sum <= 2**63-1 -> native) and cumulative >2**63 sum (clean overflow fallback)
    m31_fit = [-(1 << 31), (1 << 31) - 1, 1, 2, 3, 4, 5, 6]
    assert aud.audit_i64_zip_dot(m31_fit, m31_fit) == aud.audit_i64_zip_dot._original(m31_fit, m31_fit)
    assert aud.audit_i64_zip_dot._last_backend == "native"

    m31_ov = [-(1 << 31), -(1 << 31), (1 << 31) - 1, 1, 0, -(1 << 31), (1 << 31) - 1, 5]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert aud.audit_i64_zip_dot(m31_ov, m31_ov) == aud.audit_i64_zip_dot._original(m31_ov, m31_ov)

    m32 = [1 << 32, 1 << 32, 1, 1, 1, 1, 1, 1]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert aud.audit_i64_zip_dot(m32, m32) == aud.audit_i64_zip_dot._original(m32, m32)

    # Strict zip + overflow ordering: overflow on 0..3 with unequal tail len (5 vs 4) must still raise ValueError
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            aud.audit_i64_zip_dot([1 << 40, 1, 2, 3, 4], [1 << 40, 1, 2, 3])


def test_a4_extrema_tie_and_signed_zero_semantics(aud):
    # Signed zero earliest winner in float minval/maxval
    xz_min = np.array([1.0, 1.0, 1.0, 0.0, -0.0, 1.0, 1.0, 1.0], dtype=np.float64)
    got_min = aud.audit_fmin_first_tie(xz_min)
    ref_min = aud.audit_fmin_first_tie._original(xz_min)
    assert math.copysign(1.0, float(got_min)) == math.copysign(1.0, float(ref_min)) == 1.0
    assert aud.audit_fmin_first_tie._last_backend == "native"

    xz_max = np.array([-1.0, -1.0, -1.0, -0.0, 0.0, -1.0, -1.0, -1.0], dtype=np.float64)
    got_max = aud.audit_fmax_first_tie(xz_max)
    ref_max = aud.audit_fmax_first_tie._original(xz_max)
    assert math.copysign(1.0, float(got_max)) == math.copysign(1.0, float(ref_max)) == -1.0
    assert aud.audit_fmax_first_tie._last_backend == "native"

    # First-occurrence vs explicit <= last-occurrence argmin
    ties = [9, 3, 7, 3, 5, 3, 8, 3, 10]
    assert aud.audit_argmin_first(ties) == 1 and aud.audit_argmin_first._last_backend == "native"
    assert aud.audit_argmin_last_le(ties) == 7 and aud.audit_argmin_last_le._last_backend == "native"

    # Empty input must raise IndexError
    with pytest.raises(IndexError):
        aud.audit_argmin_first([])


def test_a5_empty_str_passthrough_adversarial_proof(aud):
    def side_effect() -> str:
        return ""

    def bad_cmp_type(s: str) -> str:
        if 1 < s:  # type: ignore[operator]
            return ""
        return ""

    def closure_dep_factory():
        secret = "NON_EMPTY"
        def inner(s: str) -> str:
            if not s:
                return secret
            return s
        return inner

    def call_before_ret(s: str) -> str:
        if not s:
            side_effect()
            return ""
        return s

    def exc_before_ret(s: str) -> str:
        if len(s) == 0:
            raise ValueError("empty")
        return s

    assert _prove_empty_str_passthrough(aud.audit_empty_ok._original) == (0, (2 << 2) | 3)
    def reads_global(text: str) -> str:
        if not text:
            return _GLOBAL_TAG
        return text

    assert _prove_empty_str_passthrough(reads_global) == (-1, 0)
    assert _prove_empty_str_passthrough(bad_cmp_type) == (-1, 0)
    assert _prove_empty_str_passthrough(closure_dep_factory()) == (-1, 0)
    assert _prove_empty_str_passthrough(call_before_ret) == (-1, 0)
    assert _prove_empty_str_passthrough(exc_before_ret) == (-1, 0)

    # Default arg, kwargs, subclass, strict=True, HOTLOOP_CACHE_CHECK=always
    assert aud.audit_empty_ok("") == ""
    assert aud.audit_empty_ok("", flag=False) == ""
    assert aud.audit_empty_strict("") == "" and aud.audit_empty_strict._last_backend == "native"

    class MyStr(str):
        pass

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert aud.audit_empty_ok(MyStr(""), True) == ""
        assert aud.audit_empty_ok._last_backend == "python_fallback_semantics"

    prev_cc = os.environ.get("HOTLOOP_CACHE_CHECK")
    os.environ["HOTLOOP_CACHE_CHECK"] = "always"
    try:
        assert aud.audit_empty_ok("", False) == "" and aud.audit_empty_ok._last_backend == "native"
    finally:
        if prev_cc is None:
            os.environ.pop("HOTLOOP_CACHE_CHECK", None)
        else:
            os.environ["HOTLOOP_CACHE_CHECK"] = prev_cc


def test_a6_a7_mixed_buffer_leak_and_numpy_compensated_sum(aud):
    # Partial buffer release check: array('d') + list with bad element must release Py_buffer on TypeError
    arr = array.array("d", [1.0, 2.0, 3.0, 4.0, 5.0])
    bad_list = [1.0, 2.0, 3.0, 4.0, "not_a_float"]
    with pytest.raises(TypeError):
        aud.audit_mixed_fdot(arr, bad_list)  # type: ignore[arg-type]
    # Must not raise BufferError: Existing exports of data
    arr.append(6.0)
    assert len(arr) == 6

    # Mixed 255 / 256 / 257 unboxing stack/heap boundaries
    for n in (255, 256, 257):
        xl = [float(i) for i in range(n)]
        ynp = np.ones(n, dtype=np.float64)
        got = aud.audit_mixed_fdot(ynp, xl)
        ref = aud.audit_mixed_fdot._original(ynp, xl)
        assert math.isclose(float(got), float(ref), rel_tol=1e-12)
        assert isinstance(got, np.float64)
        assert aud.audit_mixed_fdot._last_backend == "native"

    # A7 cancellation & provenance: list uses CPython 3.12 Neumaier (=1.0), ndarray follows NumPy/CPython iteration (=0.0)
    canc = [1e16, 1.0, -1e16, 0.0, 0.0, 0.0, 0.0, 0.0]
    got_l = aud.audit_sum_f64_gen(canc)
    assert got_l == aud.audit_sum_f64_gen._original(canc) == 1.0 and type(got_l) is float
    got_np = aud.audit_sum_f64_gen(np.array(canc, dtype=np.float64))
    assert float(got_np) == float(aud.audit_sum_f64_gen._original(np.array(canc, dtype=np.float64))) == 0.0
    assert isinstance(got_np, np.float64)

    # A7 Audit: All-filtered-out ndarray in `-> float` annotated sum(x for x in xs if cond):
    # CPython sum() without start defaults start=0 (<class 'int'>), whereas static `-> float` returns <class 'float'> (0.0)
    # rather than np.float64 (matching test_alpha23_audit_closure). Non-empty filtered hits match np.float64 identically.
    neg_np = np.array([-1.0, -2.0, -3.0, -4.0, -5.0], dtype=np.float64)
    got_f = aud.audit_sum_f64_filt(neg_np)
    ref_f = aud.audit_sum_f64_filt._original(neg_np)
    assert got_f == 0.0 and ref_f == 0
    assert type(got_f) is float and type(ref_f) is int
    pos_np = np.array([-1.0, 2.5, -3.0, 4.5, -5.0], dtype=np.float64)
    got_hit = aud.audit_sum_f64_filt(pos_np)
    ref_hit = aud.audit_sum_f64_filt._original(pos_np)
    assert got_hit == ref_hit and type(got_hit) is np.float64 and type(ref_hit) is np.float64
