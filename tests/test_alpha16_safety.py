# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.16 CPython ABI, refcount, tracemalloc leak, thread-safety, and fallback adversarial tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import gc
import importlib.util
import math
from pathlib import Path
import sys
import tracemalloc
import warnings

import numpy as np
import pytest

from hotloop.backends.mojo import MojoBackend


ALPHA16_SAFETY_SRC = """from hotloop import hotloop

@hotloop
def safe_audit_split(blob: str, col_idx: int) -> list[int]:
    ok_sum: int = 0
    err_sum: int = 0
    first_bad: int = 0
    for raw in blob.splitlines():
        line: str = raw.strip()
        if not line:
            continue
        cols: list[str] = line.replace(";", "|").split("|")
        lvl: str = cols[0].strip().upper()
        tok: str = cols[col_idx].strip()
        if not tok.isdigit():
            first_bad += 1
            continue
        v: int = int(tok)
        if lvl == "ERR":
            err_sum += v
        elif lvl == "OK":
            ok_sum += v
    return [ok_sum, err_sum, first_bad]

@hotloop
def safe_split_sep(blob: str, sep: str) -> int:
    total: int = 0
    for raw in blob.splitlines():
        cols: list[str] = raw.split(sep)
        total += len(cols)
    return total

@hotloop
def safe_dp_bounds(n: int, q_idx: int) -> int:
    dp: list[int] = [0] * (n + 1)
    weights: list[float] = (n + 1) * [1.5]
    dp[0] = 1
    for i in range(1, n + 1):
        dp[i] = dp[i - 1] + 2
        weights[i] = weights[i - 1] + 0.25
    return dp[q_idx] + round(weights[q_idx])

@hotloop
def safe_np_origin(xs: list[float], decay: float) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    acc: float = xs[0]
    w: float = 1.0 - decay
    for i in range(1, n):
        acc = acc * decay + xs[i] * w
    return acc
"""


class StrSub(str):
    pass


class IntSub(int):
    pass


def _compile_and_load(tmp_path: Path, name: str, source: str):
    path = tmp_path / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(path)
    assert ok, diag
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha16_safety_abi_memory_threads_and_exceptions(tmp_path: Path):
    mod = _compile_and_load(tmp_path, "a16_safe_mod", ALPHA16_SAFETY_SRC)
    try:
        blob = "\n".join(
            [
                " ok ; 12 ",
                " ERR | 40 ",
                " err ; bad ",
                " OK | 8 ",
            ] * 30
        )
        # 1. Baseline parity
        assert mod.safe_audit_split(blob, 1) == mod.safe_audit_split._original(blob, 1)
        assert mod.safe_audit_split._last_backend == "native"

        # 2. Split column IndexError parity
        with pytest.raises(IndexError):
            mod.safe_audit_split("only_one_col", 3)

        # 3. Empty split separator ValueError parity
        with pytest.raises(ValueError):
            mod.safe_split_sep("a,b", "")

        # 4. Non-ASCII upper()/lower() case-fold fallback & emoji unicode
        non_ascii_blob = " ß | 10 \n ERR | 5 "
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.safe_audit_split(non_ascii_blob, 1) == mod.safe_audit_split._original(non_ascii_blob, 1)
            assert "python_fallback" in mod.safe_audit_split._last_backend

        # 5. Surrogate string triggers safe Python fallback (no crash, no leak)
        surr_blob = " OK | 7\ud800 "
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.safe_audit_split(surr_blob, 1) == mod.safe_audit_split._original(surr_blob, 1)
            assert mod.safe_audit_split._last_backend == "python_fallback_surrogate"

        # 6. Subclass inputs safely preserve Python fallback
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.safe_audit_split(StrSub(blob), IntSub(1)) == mod.safe_audit_split._original(blob, 1)
            assert "python_fallback" in mod.safe_audit_split._last_backend

        # 7. Fixed-list DP negative n & out-of-bounds IndexError parity
        assert mod.safe_dp_bounds(10, 10) == mod.safe_dp_bounds._original(10, 10)
        assert mod.safe_dp_bounds(10, -1) == mod.safe_dp_bounds._original(10, -1)
        with pytest.raises(IndexError):
            mod.safe_dp_bounds(-2, 0)
        with pytest.raises(IndexError):
            mod.safe_dp_bounds(5, 99)

        # 8. Refcount & zero heap leak (<64KB over 300 iterations)
        arr = np.ascontiguousarray(np.linspace(1.0, 10.0, 128), dtype=np.float64)
        base_b_rc = sys.getrefcount(blob)
        base_a_rc = sys.getrefcount(arr)
        for _ in range(30):
            mod.safe_audit_split(blob, 1)
            mod.safe_dp_bounds(200, 200)
            mod.safe_np_origin(arr, 0.9)
        gc.collect()
        tracemalloc.start()
        snap0 = tracemalloc.take_snapshot()
        for _ in range(300):
            res_a = mod.safe_audit_split(blob, 1)
            res_d = mod.safe_dp_bounds(200, 200)
            res_n = mod.safe_np_origin(arr, 0.9)
            del res_a, res_d, res_n
        gc.collect()
        snap1 = tracemalloc.take_snapshot()
        tracemalloc.stop()
        leaked_kb = sum(d.size_diff for d in snap1.compare_to(snap0, "lineno") if d.size_diff > 0) / 1024.0
        assert leaked_kb < 64.0, f"Unexpected Python heap growth: {leaked_kb:.2f} KB"
        assert sys.getrefcount(blob) == base_b_rc
        assert sys.getrefcount(arr) == base_a_rc

        # 9. 8-thread concurrency stress across all three kernels
        exp_a = mod.safe_audit_split._original(blob, 1)
        exp_d = mod.safe_dp_bounds._original(150, 150)
        exp_n = mod.safe_np_origin._original(arr, 0.9)

        def _worker(_tid: int) -> bool:
            for _ in range(50):
                if mod.safe_audit_split(blob, 1) != exp_a:
                    return False
                if mod.safe_dp_bounds(150, 150) != exp_d:
                    return False
                if not math.isclose(mod.safe_np_origin(arr, 0.9), exp_n, rel_tol=1e-12):
                    return False
            return True

        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(_worker, range(8)))
        assert all(results)
    finally:
        sys.modules.pop("a16_safe_mod", None)
