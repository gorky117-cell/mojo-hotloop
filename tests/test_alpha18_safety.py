# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0

import importlib.util
import math
import subprocess
import sys
import numpy as np
import pytest

from hotloop import hotloop, HotloopFallbackWarning


SAFETY_A18_SRC = """from hotloop import hotloop

@hotloop
def stack_boundary_sum(n: int) -> int:
    arr = [3] * n
    if len(arr) == 0:
        return 0
    arr[0] = 7
    arr[-1] = arr[-1] + 2
    s: int = 0
    for i in range(len(arr)):
        s += arr[i]
    return s

@hotloop
def stack_augassign_side(n: int, idx: int) -> int:
    arr = [10] * n
    arr[idx] += 5
    return arr[idx]

def stack_leaf_helper(n: int, seed: int) -> int:
    tmp = [seed] * n
    if n <= 0:
        return 0
    tmp[0] = seed + 3
    tmp[-1] = tmp[-1] + 5
    return tmp[0] + tmp[-1]

@hotloop
def stack_caller_native(n: int) -> int:
    local = [2] * n
    a = stack_leaf_helper(n, 10)
    b = stack_leaf_helper(n, 20)
    if n <= 0:
        return a + b
    local[0] = 9
    return a + b + local[0] + local[-1]

@hotloop
def stack_recursive(depth: int, n: int) -> int:
    arr = [1] * n
    if n > 0:
        arr[0] = depth
    if depth <= 1:
        return len(arr) + (arr[0] if n > 0 else 0)
    return stack_recursive(depth - 1, n) + (arr[0] if n > 0 else 0)

@hotloop
def dp_chained_nonlinear(n: int) -> int:
    dp = [0] * (n + 1)
    dp[0] = 2
    for i in range(1, n + 1):
        dp[i] = tmp = dp[i - 1] * dp[i - 1]
    return dp[n] + 1

@hotloop
def dp_tuple_nonlinear(n: int) -> int:
    dp = [0] * (n + 1)
    dp[0] = 2
    for i in range(1, n + 1):
        flag, dp[i] = i, dp[i - 1] * dp[i - 1]
    return dp[n] + 1

@hotloop
def dp_while_then_for(n: int) -> int:
    dp = [0] * (n + 2)
    dp[0] = 1
    k: int = 1
    while k <= 2:
        dp[k] = 1 << 62
        k += 1
    for i in range(1, 3):
        dp[i] = dp[i] + dp[i]
    return dp[2]

@hotloop
def dp_negative_linear(n: int, step: int) -> int:
    dp = [-5] * (n + 1)
    for i in range(1, n + 1):
        dp[i] = dp[i - 1] - step
    return dp[n]

@hotloop
def zip_strict_sum(a: list[int], b: list[int]) -> int:
    total: int = 0
    for x, y in zip(a, b, strict=True):
        total += x * y
    return total

@hotloop
def zip_strict_early_break(a: list[int], b: list[int], stop: int) -> int:
    total: int = 0
    for x, y in zip(a, b, strict=True):
        if x == stop:
            break
        total += x + y
    return total

@hotloop
def zip_strict_early_return(a: list[int], b: list[int], stop: int) -> int:
    total: int = 0
    for x, y in zip(a, b, strict=True):
        if x == stop:
            return total
        total += x + y
    return total

@hotloop
def zip_strict_any(a: list[int], b: list[int]) -> bool:
    return any(x > y for x, y in zip(a, b, strict=True))
"""

NEG_STRICT_SRC = """from hotloop import hotloop

@hotloop
def zip_strict_int_kw(a: list[int], b: list[int]) -> int:
    total: int = 0
    for x, y in zip(a, b, strict=1):
        total += x + y
    return total
"""

NEG_FLOAT_REPEAT_SRC = """from hotloop import hotloop

@hotloop
def repeat_bad_cnt_float(n: float) -> int:
    arr = [0] * n
    return len(arr)
"""


@pytest.fixture(scope="module")
def safety18_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha18_safety")
    src_p = td / "a18_safety_mod.py"
    src_p.write_text(SAFETY_A18_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("a18_safety_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a18_safety_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha18_stack_list_boundaries_recursion_and_errors(safety18_mod):
    # Test 0, negative, 127, 128, 129 boundaries
    for n in (-5, -1, 0, 1, 2, 127, 128, 129, 256):
        assert safety18_mod.stack_boundary_sum(n) == safety18_mod.stack_boundary_sum._original(n)
        assert safety18_mod.stack_boundary_sum._last_backend == "native"

    # Negative/positive out-of-bounds IndexError parity
    for n, idx in [(128, 0), (128, -1), (129, 128), (128, 128), (128, -129), (0, 0)]:
        if 0 <= idx < n or -n <= idx < 0:
            assert safety18_mod.stack_augassign_side(n, idx) == safety18_mod.stack_augassign_side._original(n, idx)
        else:
            with pytest.raises(IndexError):
                safety18_mod.stack_augassign_side(n, idx)

    # Nested native helper calls with 128/129-element stack/heap buffers isolate per frame
    for n in (0, 1, 127, 128, 129):
        assert safety18_mod.stack_caller_native(n) == safety18_mod.stack_caller_native._original(n)
        assert safety18_mod.stack_caller_native._last_backend == "native"

    # Recursive calls preserve Python semantics safely
    assert safety18_mod.stack_recursive(5, 128) == safety18_mod.stack_recursive._original(5, 128)
    assert safety18_mod.stack_recursive(5, 129) == safety18_mod.stack_recursive._original(5, 129)


def test_alpha18_negative_rejections_preserve_python(tmp_path):
    from hotloop.backends.mojo import MojoBackend

    p1 = tmp_path / "neg_strict.py"
    p1.write_text(NEG_STRICT_SRC, encoding="utf-8")
    ok1, _, _ = MojoBackend().build_ast(str(p1))
    assert not ok1
    s1 = importlib.util.spec_from_file_location("neg_strict", p1)
    m1 = importlib.util.module_from_spec(s1)
    s1.loader.exec_module(m1)
    with pytest.warns(HotloopFallbackWarning):
        with pytest.raises(ValueError):
            m1.zip_strict_int_kw([1, 2, 3], [4, 5])
    assert m1.zip_strict_int_kw([1, 2], [3, 4]) == 10

    p2 = tmp_path / "neg_float_rep.py"
    p2.write_text(NEG_FLOAT_REPEAT_SRC, encoding="utf-8")
    ok2, _, _ = MojoBackend().build_ast(str(p2))
    assert not ok2
    s2 = importlib.util.spec_from_file_location("neg_float_rep", p2)
    m2 = importlib.util.module_from_spec(s2)
    s2.loader.exec_module(m2)
    with pytest.warns(HotloopFallbackWarning):
        with pytest.raises(TypeError):
            m2.repeat_bad_cnt_float(2.5)


def test_alpha18_dp_soundness_and_overflow_parity(safety18_mod):
    # Chained & tuple non-linear writes must NOT elide checked arithmetic; large n overflows cleanly to Python
    for fn in (safety18_mod.dp_chained_nonlinear, safety18_mod.dp_tuple_nonlinear):
        assert fn(4) == fn._original(4)
        assert fn._last_backend == "native"
        with pytest.warns(HotloopFallbackWarning):
            res = fn(7)
        assert res == fn._original(7)
        assert fn._last_backend == "python_fallback_overflow"

    # While mutation before for loop must invalidate @dp: bounds and catch overflow
    with pytest.warns(HotloopFallbackWarning):
        w_res = safety18_mod.dp_while_then_for(5)
    assert w_res == safety18_mod.dp_while_then_for._original(5)
    assert safety18_mod.dp_while_then_for._last_backend == "python_fallback_overflow"

    # Negative linear DP preserves exact sign/overflow behavior
    for n, step in [(10, 3), (128, -2), (200, 100)]:
        assert safety18_mod.dp_negative_linear(n, step) == safety18_mod.dp_negative_linear._original(n, step)


def test_alpha18_strict_zip_differential(safety18_mod):
    # Matching vs mismatching on list & NumPy arrays (forced native)
    xs = [1, 2, 3, 4, 5]
    ys = [10, 20, 30, 40, 50]
    ys_short = [10, 20, 30]

    for fn in (safety18_mod.zip_strict_sum,):
        with hotloop_force(fn):
            assert fn(xs, ys) == fn._original(xs, ys)
            assert fn._last_backend == "native"
            with pytest.raises(ValueError):
                fn(xs, ys_short)
            with pytest.raises(ValueError):
                fn(ys_short, xs)

            ax = np.array(xs, dtype=np.int64)
            ay = np.array(ys, dtype=np.int64)
            ay_s = np.array(ys_short, dtype=np.int64)
            assert fn(ax, ay) == fn._original(ax.tolist(), ay.tolist())
            assert fn._last_backend == "native"
            with pytest.raises(ValueError):
                fn(ax, ay_s)

    # Early break and early return must NOT raise ValueError even when lengths differ
    with hotloop_force(safety18_mod.zip_strict_early_break):
        assert safety18_mod.zip_strict_early_break(xs, ys_short, 2) == safety18_mod.zip_strict_early_break._original(xs, ys_short, 2)
        with pytest.raises(ValueError):
            safety18_mod.zip_strict_early_break(xs, ys_short, 99)

    with hotloop_force(safety18_mod.zip_strict_early_return):
        assert safety18_mod.zip_strict_early_return(xs, ys_short, 2) == safety18_mod.zip_strict_early_return._original(xs, ys_short, 2)
        with pytest.raises(ValueError):
            safety18_mod.zip_strict_early_return(xs, ys_short, 99)

    with hotloop_force(safety18_mod.zip_strict_any):
        # Short-circuit True at index 0 -> no ValueError
        assert safety18_mod.zip_strict_any([99, 1], [10]) is True
        # Exhausted -> raises ValueError
        with pytest.raises(ValueError):
            safety18_mod.zip_strict_any([1, 2], [10, 20, 30])


class hotloop_force:
    def __init__(self, fn):
        self.fn = fn
        self.prev = False

    def __enter__(self):
        self.prev = self.fn._force_native
        self.fn._force_native = True
        return self.fn

    def __exit__(self, *exc):
        self.fn._force_native = self.prev
