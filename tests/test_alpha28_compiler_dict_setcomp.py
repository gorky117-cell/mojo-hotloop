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
    w = {"alpha": 1, "beta": 2.5, "gamma": extra}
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
    with pytest.raises(KeyError):
        m1.dict_and_list_del_ops(["a", "bb"], "missing", 0)
    with pytest.raises(IndexError):
        m1.dict_and_list_del_ops(["a", "bb"], "bb", 99)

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
    for path in (
        "examples/pii_scrubber/original.py",
        "examples/pdf_cleaner/original.py",
        "examples/rag_chunker/original.py",
        "examples/quant_backtest/original.py",
        "hotloop/_opt_analysis.py",
    ):
        tree = ast.parse(open(path, encoding="utf-8").read())
        assert fast_walk(tree) == list(ast.walk(tree))
