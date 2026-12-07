"""Alpha.21 general Python compatibility tests: math.ceil parity, identity, exceptions, and monkeypatch fallback."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import pytest


GEN21_SRC = """
import math
from hotloop import hotloop

@hotloop
def ceil_scalar(x: float) -> int:
    return math.ceil(x)

@hotloop
def ceil_int_identity(n: int, take_ceil: bool) -> int:
    if take_ceil:
        return math.ceil(n)
    return n

@hotloop
def ceil_bool_to_int(flag: bool) -> int:
    return math.ceil(flag)

@hotloop
def ceil_bucket_counts(xs: list[float], step: float) -> list[int]:
    out: list[int] = []
    for x in xs:
        out.append(math.ceil(x / step))
    return out
"""


@pytest.fixture(scope="module")
def gen21_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha21_gen")
    src_p = td / "alpha21_gen_mod.py"
    src_p.write_text(GEN21_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha21_gen_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha21_gen_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha21_math_ceil_semantics_and_identity(gen21_mod):
    assert "_checked_math_ceil" in gen21_mod._mojo_src

    for v in (
        0.0,
        -0.0,
        0.25,
        -0.25,
        2.5,
        -2.5,
        3.0,
        -3.0,
        1e-12,
        -1e-12,
        -9223372036854775808.0,
        9223372036854774784.0,
    ):
        res = gen21_mod.ceil_scalar(v)
        exp = gen21_mod.ceil_scalar._original(v)
        assert res == exp and type(res) is int
        assert gen21_mod.ceil_scalar._last_backend == "native"

    big_n = (1 << 55) + 19
    res_big = gen21_mod.ceil_int_identity(big_n, True)
    assert res_big == big_n and res_big is big_n
    assert gen21_mod.ceil_int_identity._last_backend == "native"

    for fl in (True, False):
        r_b = gen21_mod.ceil_bool_to_int(fl)
        e_b = gen21_mod.ceil_bool_to_int._original(fl)
        assert r_b == e_b and type(r_b) is int
        assert gen21_mod.ceil_bool_to_int._last_backend == "native"

    xs = [-3.9, -2.0, -0.1, 0.0, 0.1, 1.5, 4.0] * 8
    assert gen21_mod.ceil_bucket_counts(xs, 1.5) == gen21_mod.ceil_bucket_counts._original(xs, 1.5)
    assert gen21_mod.ceil_bucket_counts._last_backend == "native"


def test_alpha21_math_ceil_exceptions_overflow_and_monkeypatch(gen21_mod):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            gen21_mod.ceil_scalar(float("nan"))
        with pytest.raises(OverflowError):
            gen21_mod.ceil_scalar(float("inf"))
        with pytest.raises(OverflowError):
            gen21_mod.ceil_scalar(-float("inf"))

        for big_f in (9223372036854775808.0, -9223372036854777856.0, 1e30, -1e30):
            assert gen21_mod.ceil_scalar(big_f) == gen21_mod.ceil_scalar._original(big_f)
            assert gen21_mod.ceil_scalar._last_backend == "python_fallback_overflow"

    orig_ceil = math.ceil
    try:
        math.ceil = lambda _v: 999  # type: ignore[assignment]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert gen21_mod.ceil_scalar(1.2) == 999
            assert gen21_mod.ceil_scalar._last_backend == "python_fallback_semantics"
    finally:
        math.ceil = orig_ceil
