# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.28 tests: local SetComp, unified Dict literals, del statement, and fast AST walker equivalence."""

from __future__ import annotations

import ast
import importlib.util
import math
import os
import subprocess
import sys
import warnings

import pytest

from hotloop._opt_analysis import fast_walk


COMP28_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def setcomp_int_and_bool(xs: list[int], flag: bool, probe: int) -> int:
    s = {x * 2 for x in xs if x >= 0}
    has_flag = 1 if (probe in {True, 4, 6}) else 0
    return len(s) * 100 + (10 if (probe in s) else 0) + (1 if flag and (2 in {v for v in xs}) else 0) + has_flag

@hotloop(force_native=True)
def setcomp_str_filter(words: list[str], target: str) -> int:
    s = {w.strip().lower() for w in words if len(w) > 1}
    total_chars: int = sum(len(item) for item in s)
    return len(s) * 1000 + total_chars + (1 if (target in s) else 0)

@hotloop(force_native=True)
def dict_unified_weights(tags: list[str], extra: int) -> float:
    w = {"alpha": 1, "beta": 2.5, "gamma": 3}
    tot: float = 0.0
    for t in tags:
        tot += w.get(t, 0.25)
    return tot

@hotloop(force_native=True)
def dict_bool_int_keys(xs: list[int]) -> int:
    m = {True: 10, 2: 20, False: 5}
    acc: int = 0
    for x in xs:
        acc += m.get(x, -1)
    return acc

@hotloop(force_native=True)
def dict_and_list_del_ops(keys: list[str], drop_k: str, drop_idx: int) -> int:
    counts = {k: len(k) for k in keys}
    del counts[drop_k]
    nums: list[int] = [i * 3 for i in range(6)]
    del nums[drop_idx]
    return len(counts) * 100 + sum(counts.values()) + sum(nums)
"""

NEG28_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def neg_return_setcomp(xs: list[int]):
    return {x + 1 for x in xs}

@hotloop(force_native=True)
def neg_setcomp_order_iter(words: list[str]) -> str:
    s = {w.strip() for w in words}
    out: str = ""
    for w in s:
        out += w + ","
    return out

@hotloop(force_native=True)
def neg_chained_setcomp(xs: list[int]) -> int:
    a = b = {x for x in xs}
    return len(a) + len(b)

@hotloop(force_native=True)
def neg_setcomp_surrogate(n: int) -> int:
    s = {"ok" if i == 0 else "\\ud800" for i in range(n)}
    return len(s)
"""


@pytest.fixture(scope="module")
def comp28_mods(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha28_comp")
    p_pos = td / "comp28_pos.py"
    p_pos.write_text(COMP28_SRC, encoding="utf-8")
    p_neg = td / "comp28_neg.py"
    p_neg.write_text(NEG28_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p_pos), "--no-verify"], check=True)

    s1 = importlib.util.spec_from_file_location("alpha28_comp_pos", p_pos)
    m1 = importlib.util.module_from_spec(s1)
    sys.modules["alpha28_comp_pos"] = m1
    s1.loader.exec_module(m1)

    s2 = importlib.util.spec_from_file_location("alpha28_comp_neg", p_neg)
    m2 = importlib.util.module_from_spec(s2)
    sys.modules["alpha28_comp_neg"] = m2
    s2.loader.exec_module(m2)
    return m1, m2, str(p_pos)


def test_setcomp_dict_unification_and_delete(comp28_mods):
    m1, _, mod_path = comp28_mods

    assert m1.setcomp_int_and_bool([-1, 0, 2, 2, 3], True, 4) == m1.setcomp_int_and_bool._original([-1, 0, 2, 2, 3], True, 4)
    assert m1.setcomp_int_and_bool._last_backend == "native"
    assert m1.setcomp_int_and_bool([], False, 1) == m1.setcomp_int_and_bool._original([], False, 1)
    assert m1.setcomp_int_and_bool._last_backend == "native"

    words = [" Alpha ", "beta", "ALPHA", "x", "  Beta  ", "Gamma"]
    assert m1.setcomp_str_filter(words, "beta") == m1.setcomp_str_filter._original(words, "beta")
    assert m1.setcomp_str_filter._last_backend == "native"
    # Lone surrogate dynamically rejected cleanly to Python
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert m1.setcomp_str_filter(["ok", "bad\ud800"], "ok") == m1.setcomp_str_filter._original(["ok", "bad\ud800"], "ok")

    w_res = m1.dict_unified_weights(["alpha", "beta", "gamma", "other"], 4)
    w_ref = m1.dict_unified_weights._original(["alpha", "beta", "gamma", "other"], 4)
    assert m1.dict_unified_weights._last_backend == "native"
    assert math.isclose(float(w_res), float(w_ref), rel_tol=1e-13)

    assert m1.dict_bool_int_keys([0, 1, 2, 3]) == m1.dict_bool_int_keys._original([0, 1, 2, 3])
    assert m1.dict_bool_int_keys._last_backend == "native"

    assert m1.dict_and_list_del_ops(["a", "bb", "ccc"], "bb", -1) == m1.dict_and_list_del_ops._original(["a", "bb", "ccc"], "bb", -1)
    assert m1.dict_and_list_del_ops._last_backend == "native"
    with pytest.raises(KeyError) as ke:
        m1.dict_and_list_del_ops(["a", "bb"], "missing", 0)
    assert ke.value.args == ("missing",)
    with pytest.raises(IndexError) as ie:
        m1.dict_and_list_del_ops(["a", "bb"], "bb", 99)
    assert ie.value.args == ("list assignment index out of range",)

    # Multiple PYTHONHASHSEED parity
    for seed in ("1", "42", "99991"):
        code = (
            "import importlib.util, sys\n"
            f"s = importlib.util.spec_from_file_location('m', {repr(mod_path)})\n"
            "m = importlib.util.module_from_spec(s); sys.modules['m'] = m; s.loader.exec_module(m)\n"
            "assert m.setcomp_str_filter([' A ', 'b', 'a', 'B'], 'a') == m.setcomp_str_filter._original([' A ', 'b', 'a', 'B'], 'a')\n"
            "assert m.setcomp_str_filter._last_backend == 'native'\n"
            "assert m.dict_and_list_del_ops(['x', 'yy', 'zzz'], 'yy', 1) == m.dict_and_list_del_ops._original(['x', 'yy', 'zzz'], 'yy', 1)\n"
        )
        env = {**os.environ, "PYTHONHASHSEED": seed}
        subprocess.run([sys.executable, "-c", code], env=env, check=True)


def test_setcomp_negative_controls_fallback(comp28_mods):
    _, m2, _ = comp28_mods
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert m2.neg_return_setcomp([1, 2, 2]) == {2, 3}
        assert m2.neg_return_setcomp._last_backend.startswith("python_fallback")

        assert m2.neg_setcomp_order_iter(["x", "y"]) == m2.neg_setcomp_order_iter._original(["x", "y"])
        assert m2.neg_setcomp_order_iter._last_backend.startswith("python_fallback")

        assert m2.neg_chained_setcomp([1, 2, 3]) == 6
        assert m2.neg_chained_setcomp._last_backend.startswith("python_fallback")

        assert m2.neg_setcomp_surrogate(2) == m2.neg_setcomp_surrogate._original(2)
        assert m2.neg_setcomp_surrogate._last_backend.startswith("python_fallback")


def test_fast_walk_matches_stdlib_ast_walk():
    import hotloop._opt_analysis as opt_mod

    for path in (
        "examples/pii_scrubber/original.py",
        "examples/pdf_cleaner/original.py",
        "examples/rag_chunker/original.py",
        "examples/quant_backtest/original.py",
        opt_mod.__file__,
    ):
        tree = ast.parse(open(path, encoding="utf-8").read())
        assert fast_walk(tree) == list(ast.walk(tree))


def test_phase_a_dict_precision_bool_delete_order_and_walk(tmp_path):
    audit_src = """
from hotloop import hotloop

@hotloop(force_native=True)
def a1_prec53_const(k: str) -> bool:
    d = {"a": 9007199254740993, "b": 1.0}
    return d[k] - 9007199254740992 == 1

@hotloop(force_native=True)
def a1_prec53_var(x: int, k: str) -> bool:
    d = {"a": x, "b": 1.0}
    return d[k] == x

@hotloop(force_native=True)
def a1_bool_val_fmt(k: str) -> str:
    d = {"a": True, "b": 1}
    return f"{d[k]}"

@hotloop(force_native=True)
def a1_bool_key_iter() -> str:
    d = {True: 10, 2: 30}
    out: str = ""
    for k in d.keys():
        out += f"{k},"
    return out

@hotloop(force_native=True)
def a2_setcomp_nested_scope(xs: list[int], ys: list[int]) -> int:
    x: int = 99
    s = {x * 10 + y for x in xs for y in ys if y > 0}
    return x * 1000 + len(s)

@hotloop(force_native=True)
def a3_del_reinsert_order(k1: str, k2: str) -> str:
    d = {"a": 1, "b": 2, "c": 3}
    del d[k1]
    d[k2] = 99
    out: str = ""
    for k in d.keys():
        out += k
    return out

@hotloop(force_native=True)
def a3_del_during_iter(keys: list[str]) -> int:
    d = {k: len(k) for k in keys}
    for k in d.keys():
        del d[k]
    return len(d)

@hotloop(force_native=True)
def a3_del_int_key(k: int) -> int:
    d = {1: "a", 2: "b"}
    del d[k]
    return len(d)
"""
    for idx, fn_src in enumerate(audit_src.strip().split("@hotloop")):
        if not fn_src.strip() or fn_src.strip().startswith("from hotloop"):
            continue
        p = tmp_path / f"au_{idx}.py"
        p.write_text("from hotloop import hotloop\n@hotloop" + fn_src, encoding="utf-8")
        subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=False, capture_output=True)
        sp = importlib.util.spec_from_file_location(f"au_{idx}", p)
        m = importlib.util.module_from_spec(sp)
        sys.modules[f"au_{idx}"] = m
        sp.loader.exec_module(m)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if hasattr(m, "a1_prec53_const"):
                assert m.a1_prec53_const("a") is True and m.a1_prec53_const._last_backend != "native"
            elif hasattr(m, "a1_prec53_var"):
                assert m.a1_prec53_var((1 << 53) + 1, "a") is True and m.a1_prec53_var._last_backend != "native"
            elif hasattr(m, "a1_bool_val_fmt"):
                assert m.a1_bool_val_fmt("a") == "True" and m.a1_bool_val_fmt._last_backend != "native"
            elif hasattr(m, "a1_bool_key_iter"):
                assert m.a1_bool_key_iter() == "True,2," and m.a1_bool_key_iter._last_backend != "native"
            elif hasattr(m, "a2_setcomp_nested_scope"):
                assert m.a2_setcomp_nested_scope([1, 2], [-1, 3, 4]) == 99004
                assert m.a2_setcomp_nested_scope._last_backend == "native"
            elif hasattr(m, "a3_del_reinsert_order"):
                assert m.a3_del_reinsert_order("a", "d") == "bcd"
                assert m.a3_del_reinsert_order("b", "b") == "acb"
                assert m.a3_del_reinsert_order._last_backend == "native"
            elif hasattr(m, "a3_del_during_iter"):
                with pytest.raises(RuntimeError):
                    m.a3_del_during_iter(["a", "b"])
                assert m.a3_del_during_iter._last_backend != "native"
            elif hasattr(m, "a3_del_int_key"):
                assert m.a3_del_int_key(1) == 1 and m.a3_del_int_key._last_backend == "native"
                with pytest.raises(KeyError) as ke:
                    m.a3_del_int_key(99)
                assert ke.value.args == (99,)

    # fast_walk + fast_walk_with_parents parity on nested lambda/comp/function ASTs
    from hotloop._opt_analysis import fast_walk_with_parents
    complex_tree = ast.parse("""
def outer(xs):
    f = lambda a: [a + y for y in xs if y > 0]
    def inner(z):
        return {k: (v * 2 if v > 1 else 0) for k, v in zip(xs, xs)}
    return f(sum(inner(1).values()))
""")
    nodes, pmap = fast_walk_with_parents(complex_tree)
    assert nodes == list(ast.walk(complex_tree))
    for p_nd in nodes:
        for ch in ast.iter_child_nodes(p_nd):
            if not isinstance(ch, (ast.expr_context, ast.operator, ast.unaryop, ast.cmpop, ast.boolop)):
                assert pmap[id(ch)] is p_nd
