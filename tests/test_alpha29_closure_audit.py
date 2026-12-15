# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.29 Phase A closure semantic, exception-order, and dispatcher safety audit tests."""

from __future__ import annotations

import importlib.util
import math
import sys
import warnings

import pytest

from hotloop import hotloop
from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
from hotloop.backends.mojo import MojoBackend


AUDIT29_SRC = """
import math
from hotloop import hotloop

def _inner_pair(x: int) -> tuple[int, float]:
    return (x + 1, float(x) * 0.5)

def _outer_pair(x: int, flag: bool) -> tuple[int, float]:
    a, b = _inner_pair(x)
    return (a * 2, b + 1.0) if flag else (a, b)

@hotloop(force_native=True)
def a5_nested_tuple_helper(x: int, flag: bool) -> float:
    p, q = _outer_pair(x, flag)
    return float(p) + q

@hotloop(force_native=True)
def a2_dict_req_str_err(k: str, den: int) -> int:
    d: dict[str, int] = {"present": 10}
    return d[k] // den

@hotloop(force_native=True)
def a2_dict_req_int_err(k: int, delta: int) -> int:
    d: dict[int, int] = {-5: 100}
    d[k] += delta
    return d[k]

@hotloop(force_native=True)
def a3_sorted_rev_stability(xs: list[int]) -> list[int]:
    ys = sorted(xs, key=abs, reverse=True)
    return [y * 1 for y in ys]

@hotloop(force_native=True)
def a3_sorted_negzero_stability(xs: list[float]) -> list[int]:
    ys = sorted(xs, key=lambda v: v * v, reverse=True)
    return [1 if math.copysign(1.0, v) > 0.0 else -1 for v in ys]

@hotloop(force_native=True)
def a3_sorted_bool_key(xs: list[int]) -> int:
    ys = sorted(xs, key=lambda v: v > 0)
    return ys[0] * 100 + ys[-1]

@hotloop(force_native=True)
def a4_slice_bounds_edges(xs: list[int], s: int, e: int, st: int) -> int:
    ys = xs[s:e:st]
    return len(ys) * 1000 + (ys[0] if len(ys) > 0 else -1)

@hotloop(force_native=True)
def a6_extend_range_step(start: int, stop: int, step: int) -> list[int]:
    out: list[int] = [99]
    out.extend(range(start, stop, step))
    return out

@hotloop(force_native=True)
def a6_extend_self_list() -> list[int]:
    out: list[int] = [1, 2]
    out.extend(out)
    return out
"""


@pytest.fixture(scope="module")
def audit29_mod(tmp_path_factory):
    p = tmp_path_factory.mktemp("a29_audit") / "a29_audit_mod.py"
    p.write_text(AUDIT29_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag
    spec = importlib.util.spec_from_file_location("a29_audit_mod", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a29_audit_mod"] = mod
    spec.loader.exec_module(mod)
    try:
        yield mod
    finally:
        sys.modules.pop("a29_audit_mod", None)


def test_alpha29_closure_audit_semantics_and_negative_controls(audit29_mod, tmp_path):
    # A2: Exact KeyError(k) args & exception ordering for str and int dicts
    for k, den in [("missing", 0), ("", 0), ("present", 0)]:
        with pytest.raises(Exception) as act_exc:
            audit29_mod.a2_dict_req_str_err(k, den)
        with pytest.raises(Exception) as exp_exc:
            audit29_mod.a2_dict_req_str_err._original(k, den)
        assert type(act_exc.value) is type(exp_exc.value)
        assert act_exc.value.args == exp_exc.value.args
        assert audit29_mod.a2_dict_req_str_err._last_backend == "native"

    assert audit29_mod.a2_dict_req_int_err(-5, 7) == 107
    assert audit29_mod.a2_dict_req_int_err._last_backend == "native"
    with pytest.raises(KeyError) as int_exc:
        audit29_mod.a2_dict_req_int_err(-7, 1)
    assert int_exc.value.args == (-7,)
    assert audit29_mod.a2_dict_req_int_err._last_backend == "native"

    # A3: reverse stability, signed-zero stability, Bool keys, NaN fallback
    assert audit29_mod.a3_sorted_rev_stability([-3, 3, -1, 1, 0]) == [-3, 3, -1, 1, 0]
    assert audit29_mod.a3_sorted_rev_stability._last_backend == "native"
    assert audit29_mod.a3_sorted_negzero_stability([0.0, -0.0, 2.0, -2.0]) == [1, -1, 1, -1]
    assert audit29_mod.a3_sorted_negzero_stability._last_backend == "native"
    assert audit29_mod.a3_sorted_bool_key([5, -2, 3, -1]) == -197
    assert audit29_mod.a3_sorted_bool_key._last_backend == "native"

    # A4: extreme bounds, negative step, step=0 ValueError, and local slice mutation rejections
    for s, e, st in [(1, 3, 1), (-(1 << 62), 1 << 62, 1), (3, 0, -1), (10, 2, 1)]:
        assert audit29_mod.a4_slice_bounds_edges([10, 20, 30, 40], s, e, st) == audit29_mod.a4_slice_bounds_edges._original([10, 20, 30, 40], s, e, st)
        assert audit29_mod.a4_slice_bounds_edges._last_backend == "native"
    with pytest.raises(ValueError, match="slice step cannot be zero"):
        audit29_mod.a4_slice_bounds_edges([10, 20, 30, 40], 0, 2, 0)
    assert audit29_mod.a4_slice_bounds_edges._last_backend == "native"

    for bad_slice_src in [
        "from hotloop import hotloop\n@hotloop\ndef f(n: int) -> int:\n    xs = [1, 2, 3, 4]\n    xs[1:3] = [9, 8]\n    return len(xs)\n",
        "from hotloop import hotloop\n@hotloop\ndef f(n: int) -> int:\n    xs = [1, 2, 3, 4]\n    xs[1:3] += [9]\n    return len(xs)\n",
        "from hotloop import hotloop\n@hotloop\ndef f(n: int) -> int:\n    xs = [1, 2, 3, 4]\n    del xs[1:3]\n    return len(xs)\n",
    ]:
        with pytest.raises(ASTTranspileError):
            transpile_python_to_mojo(bad_slice_src, "bad_slice_mut")

    # A5: nested tuple helpers
    for x, fl in [(5, True), (5, False)]:
        assert audit29_mod.a5_nested_tuple_helper(x, fl) == audit29_mod.a5_nested_tuple_helper._original(x, fl)
        assert audit29_mod.a5_nested_tuple_helper._last_backend == "native"

    # A6: extend self-list, extend(range) negative & zero step, self-gen rejection
    assert audit29_mod.a6_extend_self_list() == [1, 2, 1, 2]
    assert audit29_mod.a6_extend_self_list._last_backend == "native"
    assert audit29_mod.a6_extend_range_step(5, 0, -2) == [99, 5, 3, 1]
    assert audit29_mod.a6_extend_range_step._last_backend == "native"
    with pytest.raises(ValueError, match="must not be zero"):
        audit29_mod.a6_extend_range_step(0, 5, 0)
    assert audit29_mod.a6_extend_range_step._last_backend == "native"

    with pytest.raises(ASTTranspileError):
        transpile_python_to_mojo(
            "from hotloop import hotloop\n@hotloop\ndef f() -> int:\n    xs = [1, 2]\n    xs.extend(x * 2 for x in xs)\n    return len(xs)\n",
            "self_gen_ext",
        )

    # A7: list subclass safely rejected on returns_coll fast list path
    from examples.ar_spatial.original import find_closest_point_to_ray
    class MyList(list):
        pass
    ml = MyList([1.0, 2.0, 3.0])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res_ml = find_closest_point_to_ray(ml, ml, ml, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    assert res_ml == find_closest_point_to_ray._original(ml, ml, ml, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    assert "python" in find_closest_point_to_ray._last_backend
