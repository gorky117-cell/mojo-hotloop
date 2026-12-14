# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.29 regression tests for mixed-numeric dictionary arithmetic and store qualification."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import warnings

import pytest


POS_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def mixed_dict_safe_const_update(k: str) -> float:
    d = {"a": 1, "b": 2.5}
    d["c"] = 4
    tot: float = 0.0
    tot += d[k]
    return tot

@hotloop(force_native=True)
def mixed_dict_f64_var_div(k: str) -> float:
    d = {"a": True, "b": 2}
    acc: float = 10.0
    acc /= d[k]
    return acc
"""

NEG_FUNCS = [
    ("augassign_div_int_var", """
def fn(k: str) -> float:
    d = {"a": True, "b": 2}
    x: int = 10
    x /= d[k]
    return float(x)
""", ("b",)),
    ("dict_int_assign_float", """
def fn(k: str) -> int:
    d = {"a": True, "b": 2}
    d["c"] = 2.5
    return 1 + d[k]
""", ("c",)),
    ("dict_f64_assign_big_int", """
def fn(n: int, k: str) -> float:
    d = {"a": 1.0, "b": 2}
    d["c"] = n
    return d[k] + 0.0
""", ((1 << 53) + 1, "c")),
    ("dict_f64_assign_huge_const", """
def fn(k: str) -> float:
    d = {"a": 1.0, "b": 2}
    d["c"] = 9007199254740993
    return d[k] + 0.0
""", ("c",)),
    ("dictcomp_ifexp_prec53", """
def fn(xs: list[int], flag: bool) -> float:
    d = {x: (x if flag else 1.5) for x in xs}
    return d[xs[0]] - 9007199254740992
""", ([(1 << 53) + 1], True)),
    ("dictcomp_ifexp_bool_fmt", """
def fn(n: int) -> str:
    d = {i: (True if i == 0 else i) for i in range(n)}
    return f"{d[0]}"
""", (3,)),
    ("dict_ifexp_lit_prec53", """
def fn(x: int, flag: bool) -> float:
    d = {"a": (x if flag else 1.5)}
    return d["a"] - 9007199254740992
""", ((1 << 53) + 1, True)),
    ("dict_ifexp_value_mixed", """
def fn(flag: bool, k: str) -> str:
    d = {"a": (True if flag else 1)}
    return f"{d[k]}"
""", (True, "a")),
]


def test_mixed_numeric_dict_positive_and_fallback(tmp_path):
    pos_p = tmp_path / "pos_dict29.py"
    pos_p.write_text(POS_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(pos_p), "--no-verify"], check=True)
    sp = importlib.util.spec_from_file_location("pos_dict29", pos_p)
    mod = importlib.util.module_from_spec(sp)
    sys.modules["pos_dict29"] = mod
    sp.loader.exec_module(mod)

    for k in ("a", "b", "c"):
        assert mod.mixed_dict_safe_const_update(k) == mod.mixed_dict_safe_const_update._original(k)
        assert mod.mixed_dict_safe_const_update._last_backend == "native"
    for k in ("a", "b"):
        assert mod.mixed_dict_f64_var_div(k) == mod.mixed_dict_f64_var_div._original(k)
        assert mod.mixed_dict_f64_var_div._last_backend == "native"

    for name, src, args in NEG_FUNCS:
        np = tmp_path / f"{name}.py"
        np.write_text("from hotloop import hotloop\n@hotloop(force_native=True)\n" + src, encoding="utf-8")
        res = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(np), "--no-verify"], capture_output=True, text=True)
        assert res.returncode != 0
        # Must fail cleanly in transpilation rather than crashing Mojo backend
        assert "ASTTranspileError" in (res.stdout + res.stderr) or "requires" in (res.stdout + res.stderr).lower()
        nsp = importlib.util.spec_from_file_location(f"neg_{name}", np)
        nmod = importlib.util.module_from_spec(nsp)
        sys.modules[f"neg_{name}"] = nmod
        nsp.loader.exec_module(nmod)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got = nmod.fn(*args)
            exp = nmod.fn._original(*args)
            assert got == exp and type(got) is type(exp)
            assert nmod.fn._last_backend != "native"
