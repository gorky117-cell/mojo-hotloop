"""Unseen workload and adversarial regression tests for v0.3.0-alpha.3 Phase 5 features."""

from __future__ import annotations

import importlib.util
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hotloop.backends.mojo import MojoBackend


def _build_and_load(tmp_path: Path, name: str, code: str):
    p = tmp_path / f"{name}.py"
    p.write_text(code, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(str(p), mod_name=p.stem)
    assert ok, msg
    spec = importlib.util.spec_from_file_location(name, str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
        return mod, p.with_name(f"{p.stem}.mojo").read_text(encoding="utf-8")
    finally:
        sys.modules.pop(name, None)


def test_alpha3_tuple_unpacking_swaps_and_overflow_fallback(tmp_path):
    code = """
from hotloop import hotloop

@hotloop
def fib_pair(n: int) -> int:
    a: int = 0
    b: int = 1
    for _ in range(n):
        a, b = b, a + b
    return a

@hotloop
def rot3_sum(x: int, y: int, z: int, rounds: int) -> int:
    a, b, c = x, y, z
    for _ in range(rounds):
        a, b, c = b, c, a + b
    return a + c

@hotloop
def swap_strings(s1: str, s2: str, flip: bool) -> str:
    a, b = s1, s2
    if flip:
        a, b = b, a
    return a
"""
    mod, _ = _build_and_load(tmp_path, "unseen_unpack", code)

    for n in (0, 1, 2, 10, 35, 70):
        got = mod.fib_pair(n)
        assert got == mod.fib_pair._original(n)
        assert mod.fib_pair._last_backend == "native"

    # Arbitrary-precision overflow fallback on n=100 (Fib(100) > 2**63)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got_big = mod.fib_pair(100)
    assert got_big == mod.fib_pair._original(100)
    assert mod.fib_pair._last_backend != "native"

    assert mod.rot3_sum(1, 2, 3, 12) == mod.rot3_sum._original(1, 2, 3, 12)
    assert mod.rot3_sum._last_backend == "native"

    # Simultaneous string tuple swap preserves exact CPython object identity
    p1 = "".join(["alpha_", "identity_", "one"])
    p2 = "".join(["beta_", "identity_", "two"])
    r_true = mod.swap_strings(p1, p2, True)
    r_false = mod.swap_strings(p1, p2, False)
    assert r_true is p2
    assert r_false is p1
    assert mod.swap_strings._last_backend == "native"


def test_alpha3_enumerate_bounds_continue_and_unicode(tmp_path):
    code = """
from hotloop import hotloop

@hotloop(force_native=True)
def weighted_dot_enum(xs: list[float], ys: list[float]) -> float:
    if len(xs) != len(ys):
        return -1.0
    acc: float = 0.0
    for i, x in enumerate(xs):
        acc += x * ys[i] + float(i) * 0.25
    return acc

@hotloop
def enum_str_skip(text: str, start_idx: int) -> int:
    total: int = 0
    for i, ch in enumerate(text, start=start_idx):
        if ch == " " or ch == "\\t":
            continue
        total += i * ord(ch)
    return total

@hotloop
def enum_range_mod(n: int) -> int:
    acc: int = 0
    for i, val in enumerate(range(2, n, 2), 10):
        if i % 2 == 0:
            acc += i + val
    return acc
"""
    mod, mojo_src = _build_and_load(tmp_path, "unseen_enum", code)

    # Verify bounds check was eliminated on `ys[i]` inside `for i, x in enumerate(xs)`
    dot_start = mojo_src.index("def _ptr_weighted_dot_enum(")
    dot_end = mojo_src.find("\ndef ", dot_start + 10)
    dot_body = mojo_src[dot_start:] if dot_end < 0 else mojo_src[dot_start:dot_end]
    assert "_checked_list_index" not in dot_body

    a = np.linspace(1.0, 5.0, 32, dtype=np.float64).tolist()
    b = np.linspace(2.0, 6.0, 32, dtype=np.float64).tolist()
    assert mod.weighted_dot_enum(a, b) == pytest.approx(mod.weighted_dot_enum._original(a, b))
    assert mod.weighted_dot_enum._last_backend == "native"
    assert mod.weighted_dot_enum(a, b[:4]) == -1.0

    for txt, st in [
        ("hello world 🚀 café", 5),
        ("   \t\t  ", 0),
        ("", -3),
        ("abc def ghi", -2),
    ]:
        assert mod.enum_str_skip(txt, st) == mod.enum_str_skip._original(txt, st)
        assert mod.enum_str_skip._last_backend == "native"

    # Surrogate fallback in enumerate(str)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sur = "ab\ud800cd"
        assert mod.enum_str_skip(sur, 1) == mod.enum_str_skip._original(sur, 1)
        assert mod.enum_str_skip._last_backend != "native"

    assert mod.enum_range_mod(30) == mod.enum_range_mod._original(30)
    assert mod.enum_range_mod._last_backend == "native"


def test_alpha3_sum_any_all_short_circuit_overflow_and_guards(tmp_path):
    code = """
from hotloop import hotloop

@hotloop(force_native=True)
def sum_any_all_logic(xs: list[int], thresh: int) -> int:
    count: int = sum(x > thresh for x in xs)
    base: int = sum(xs, 10)
    if thresh > 0 and all(x > 0 for x in xs):
        return count + base
    elif any(x < 0 for x in xs):
        return -count
    if all(xs):
        return base
    return 0

@hotloop(force_native=True)
def sum_float_even_idx(xs: list[float]) -> float:
    return sum(x * 1.5 for i, x in enumerate(xs) if i % 2 == 0)

@hotloop(force_native=True)
def while_any_local(xs: list[int]) -> int:
    vals: list[int] = [v + 0 for v in xs]
    steps: int = 0
    while any(v > 0 for v in vals):
        for i in range(len(vals)):
            if vals[i] > 0:
                vals[i] -= 1
        steps += 1
    return steps

@hotloop(force_native=True)
def while_any_param_mut(xs: list[int]) -> int:
    steps: int = 0
    while any(v > 0 for v in xs):
        for i in range(len(xs)):
            if xs[i] > 0:
                xs[i] -= 1
        steps += 1
    return steps
"""
    mod, _ = _build_and_load(tmp_path, "unseen_red", code)

    for xs_arr, th in [
        ([1, 2, 3, 4], 2),
        ([1, -2, 3], 1),
        ([0, 2, 4], 1),
        ([], 5),
    ]:
        assert mod.sum_any_all_logic(xs_arr, th) == mod.sum_any_all_logic._original(xs_arr, th)
        assert mod.sum_any_all_logic._last_backend == "native"

    # Integer overflow fallback on sum(huge ints)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        huge = [2**62, 2**62]
        assert mod.sum_any_all_logic(huge, 0) == mod.sum_any_all_logic._original(huge, 0)
        assert mod.sum_any_all_logic._last_backend != "native"

    f_arr = np.linspace(0.5, 10.5, 25, dtype=np.float64).tolist()
    assert mod.sum_float_even_idx(f_arr) == pytest.approx(mod.sum_float_even_idx._original(f_arr))
    assert mod.sum_float_even_idx._last_backend == "native"

    # while any(...) on local list runs native cleanly
    w_in1 = [3, 1, 2]
    assert mod.while_any_local(w_in1) == mod.while_any_local._original(w_in1)
    assert mod.while_any_local._last_backend == "native"
    assert w_in1 == [3, 1, 2]

    # Mutating borrowed parameter list safely falls back so caller observes in-place edits
    w_mut = [3, 1, 2]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.while_any_param_mut(w_mut) == 3
        assert w_mut == [0, 0, 0]
        assert mod.while_any_param_mut._last_backend != "native"

    # Builtin shadowing guard: overriding `sum` in module globals must invalidate native call
    mod.sum = lambda _it, _s=0: -7777
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.sum_float_even_idx(f_arr) == -7777
        assert mod.sum_float_even_idx._last_backend != "native"


def test_alpha3_listcomp_scoping_nested_and_identity_safety(tmp_path):
    code = """
from hotloop import hotloop

@hotloop(force_native=True)
def comp_filter_and_scope(xs: list[int], factor: int) -> list[int]:
    x: int = 77
    scaled: list[int] = [x * factor for x in xs if x > 0]
    scaled.append(x)
    return scaled

@hotloop(force_native=True)
def comp_enum_add(xs: list[int], ys: list[int]) -> list[int]:
    if len(xs) != len(ys):
        return []
    return [x + ys[i] for i, x in enumerate(xs) if x >= 0]

@hotloop
def comp_nested_sum(n: int) -> int:
    return sum(i * j for i in range(n) for j in range(i) if (i + j) % 2 == 0)

@hotloop(force_native=True)
def comp_alias_str(xs: list[str]) -> list[str]:
    return [s for s in xs]
"""
    mod, _ = _build_and_load(tmp_path, "unseen_comp", code)

    xs = [3, -1, 0, 5, 2]
    assert mod.comp_filter_and_scope(xs, 4) == mod.comp_filter_and_scope._original(xs, 4)
    assert mod.comp_filter_and_scope(xs, 4)[-1] == 77
    assert mod.comp_filter_and_scope._last_backend == "native"

    assert mod.comp_enum_add([1, -2, 3, 4], [10, 20, 30, 40]) == [11, 33, 44]
    assert mod.comp_enum_add._last_backend == "native"

    assert mod.comp_nested_sum(12) == mod.comp_nested_sum._original(12)
    assert mod.comp_nested_sum._last_backend == "native"

    # Identity-sharing `[s for s in xs]` must fall back to Python and preserve element `is` identity
    s0 = "".join(["keep_", "exact_", "identity_0"])
    s1 = "".join(["keep_", "exact_", "identity_1"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out_s = mod.comp_alias_str([s0, s1])
    assert out_s[0] is s0 and out_s[1] is s1
    assert mod.comp_alias_str._last_backend != "native"
