"""Alpha.17 adversarial safety tests: overflow/bounds/memory/ASAP lifetime/leaks/threads."""

from __future__ import annotations

import gc
import importlib.util
import subprocess
import sys
import tracemalloc
import warnings
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest


SAFETY_SRC = """
from hotloop import hotloop

@hotloop
def dp_linear(n: int, step: int) -> int:
    dp = [0] * (n + 1)
    dp[0] = 1
    for i in range(1, n + 1):
        dp[i] = dp[i - 1] + step
    return dp[n]

@hotloop
def dp_exp(n: int) -> int:
    dp: list[int] = [0] * (n + 2)
    dp[0] = 1
    dp[1] = 2
    for i in range(2, n + 2):
        dp[i] = dp[i - 1] + dp[i - 2] + 1
    return dp[n + 1]

@hotloop
def oob_read_probe(n: int, idx: int) -> int:
    arr = [7] * n
    return arr[idx]

@hotloop
def oob_write_probe(n: int, idx: int) -> int:
    arr = [7] * n
    arr[idx] = 99
    return arr[0]

@hotloop
def huge_repeat_probe(n: int) -> int:
    arr = [0] * n
    return len(arr)

@hotloop
def rhs_order_probe(n: int) -> int:
    arr = [10] * n
    arr[0] = arr[n] + 1
    return arr[0]

@hotloop
def escaped_repeat(n: int) -> list[int]:
    arr = [3] * n
    return arr

@hotloop
def mutated_repeat(n: int) -> int:
    arr = [3] * n
    arr.append(9)
    return len(arr) + arr[-1]

@hotloop
def np_sum_int(a: list[int]) -> int:
    return sum(a)
"""


@pytest.fixture(scope="module")
def safety_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha17_safety")
    src_p = td / "alpha17_safety_mod.py"
    src_p.write_text(SAFETY_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha17_safety_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha17_safety_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha17_non_escaping_gate(safety_mod):
    esc_body = safety_mod._mojo_src.split("def _native_escaped_repeat(")[1].split("def _pywrap_")[0]
    mut_body = safety_mod._mojo_src.split("def _native_mutated_repeat(")[1].split("def _pywrap_")[0]
    assert "_fl_get" not in esc_body and "stack_allocation" not in esc_body
    assert "_fl_get" not in mut_body and "stack_allocation" not in mut_body

    assert safety_mod.escaped_repeat(5) == [3, 3, 3, 3, 3]
    assert safety_mod.mutated_repeat(5) == 15


def test_alpha17_overflow_bounds_and_exception_parity(safety_mod):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # Guarded linear DP fallback for large step > 2^26 or overflowing int64
        for n, step in [(1000, 1 << 60), (2000, -(1 << 60)), (1000, (1 << 55))]:
            assert safety_mod.dp_linear(n, step) == safety_mod.dp_linear._original(n, step)
            assert safety_mod.dp_linear._last_backend == "python_fallback_overflow"

        # Exponential DP fallback preserved at overflow boundary
        for n in (90, 126, 500):
            assert safety_mod.dp_exp(n) == safety_mod.dp_exp._original(n)
            assert safety_mod.dp_exp._last_backend == "python_fallback_overflow"

        # Negative n -> empty list -> exact IndexError parity
        for fn in (safety_mod.dp_linear,):
            with pytest.raises(IndexError):
                fn(-1, 3)
        with pytest.raises(IndexError):
            safety_mod.dp_exp(-2)

        # Stack (len=5) and heap (len=200) exact IndexError parity
        for n in (0, 5, 200):
            for bad_idx in (n, -n - 1, 9999, -9999):
                with pytest.raises(IndexError):
                    safety_mod.oob_read_probe(n, bad_idx)
                with pytest.raises(IndexError):
                    safety_mod.oob_write_probe(n, bad_idx)
                if n > 0:
                    assert safety_mod.oob_read_probe(n, -1) == 7
                    assert safety_mod.oob_write_probe(n, -n) == 99

        # Negative IndexError from RHS evaluated cleanly before write
        with pytest.raises(IndexError):
            safety_mod.rhs_order_probe(10)

        # Excessive [0] * n repeats fall back safely (MemoryError cap in _py_list_repeat)
        res_neg = safety_mod.huge_repeat_probe(-5)
        assert res_neg == 0
        # Over 67,108,864 -> fallback or MemoryError in Python
        with pytest.raises((MemoryError, OverflowError)):
            safety_mod.huge_repeat_probe(10**15)


def test_alpha17_memory_leak_asap_and_concurrency(safety_mod):
    # Exercise both stack path (<= 128) and ASAP heap path (> 128) heavily
    for _ in range(100):
        assert safety_mod.dp_linear(80, 3) == 241
        assert safety_mod.dp_linear(128, 3) == 385
        assert safety_mod.dp_linear(260, 3) == 781

    gc.collect()
    tracemalloc.start()
    snap_before = tracemalloc.take_snapshot()
    for _ in range(3000):
        assert safety_mod.dp_linear(80, 3) == 241
        assert safety_mod.dp_linear(200, 3) == 601
        assert safety_mod.dp_exp(40) == safety_mod.dp_exp._original(40)
    gc.collect()
    snap_after = tracemalloc.take_snapshot()
    tracemalloc.stop()

    total_growth = sum(st.size_diff for st in snap_after.compare_to(snap_before, "lineno"))
    assert total_growth < 64 * 1024, f"Unexpected Python heap growth: {total_growth} bytes"

    # Refcount stability on NumPy input across repeated calls
    arr_i = np.arange(1, 33, dtype=np.int64)
    gc.collect()
    rc_before = sys.getrefcount(arr_i)
    for _ in range(500):
        assert safety_mod.np_sum_int(arr_i) == 528
        assert safety_mod.np_sum_int._last_backend == "native"
    rc_after = sys.getrefcount(arr_i)
    assert rc_after == rc_before

    # Concurrent multi-threaded execution
    def _worker(k: int) -> tuple[int, int, int]:
        return (
            safety_mod.dp_linear(80 + (k % 10), 5),
            safety_mod.dp_linear(200 + (k % 10), 5),
            int(safety_mod.np_sum_int(arr_i)),
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, range(120)))
    for k, (r1, r2, r3) in enumerate(results):
        n1 = 80 + (k % 10)
        n2 = 200 + (k % 10)
        assert r1 == 1 + 5 * n1
        assert r2 == 1 + 5 * n2
        assert r3 == 528
