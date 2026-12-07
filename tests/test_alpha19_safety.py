# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0

"""Alpha.19 safety, soundness, cache integrity, AVX2 fallback, and runtime security tests."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from hotloop import HotloopFallbackWarning, HotloopNativeExecutionError


SAFETY_A19_SRC = """import math
from hotloop import hotloop

@hotloop
def dp_edit_strview(a: str, b: str) -> int:
    m: int = len(a)
    n: int = len(b)
    prev: list[int] = [0] * (n + 1)
    curr: list[int] = [0] * (n + 1)
    for j in range(n + 1):
        prev[j] = j
    for i in range(1, m + 1):
        curr[0] = i
        ai = a[i - 1]
        for j in range(1, n + 1):
            cost: int = 0 if ai == b[j - 1] else 1
            a_v: int = curr[j - 1] + 1
            b_v: int = prev[j] + 1
            c_v: int = prev[j - 1] + cost
            best: int = a_v if a_v < b_v else b_v
            if c_v < best:
                best = c_v
            curr[j] = best
        for j in range(n + 1):
            prev[j] = curr[j]
    return prev[n]

@hotloop
def dp_uncond_init_loop(n: int, seed: int) -> int:
    if n <= 0:
        return 0
    dp: list[int] = [0] * n
    for i in range(n):
        dp[i] = i + seed
    return dp[n - 1] + dp[0]

@hotloop
def dp_cond_init_guard(n: int, flag: bool) -> int:
    if n <= 0:
        return 0
    dp: list[int] = [7] * n
    if flag:
        for i in range(n):
            dp[i] = i * 2
    return dp[n - 1]

@hotloop
def dp_overflow_boundary(n: int) -> int:
    if n <= 0:
        return 0
    dp: list[int] = [1] * n
    dp[0] = 1 << 62
    for i in range(1, n):
        dp[i] = dp[i - 1] + (1 << 62)
    return dp[n - 1]

@hotloop
def liststr_nonascii_prefix_sum(items: list[str], pref: str) -> int:
    total: int = 0
    for s in items:
        if s.startswith(pref):
            total += len(s)
    return total

@hotloop
def abs_simd_soundness(xs: list[float], ys: list[float]) -> float:
    acc: float = 0.0
    n: int = min(len(xs), len(ys))
    for i in range(n):
        acc += abs(xs[i] - ys[i])
    return acc
"""


@pytest.fixture(scope="module")
def safety19_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha19_safety")
    src_p = td / "a19_safety_mod.py"
    src_p.write_text(SAFETY_A19_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("a19_safety_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a19_safety_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    mod._mod_dir = td
    mod._src_path = src_p
    return mod


def test_alpha19_dp_strview_and_overflow_soundness(safety19_mod):
    # Boundary lengths (0, 1, 31..33, 127..129) + UTF-8 multi-byte codepoints
    str_pairs = [
        ("", ""),
        ("", "abc"),
        ("abc", ""),
        ("a" * 31, "b" * 31),
        ("a" * 32, "a" * 16 + "b" * 16),
        ("a" * 33, "b" + "a" * 32),
        ("x" * 127, "x" * 126 + "y"),
        ("x" * 128, "y" + "x" * 127),
        ("x" * 129, "x" * 128 + "z"),
        ("café-naïve", "cafe-naive"),
        ("αβγδεζηθ", "αβγXεζηY"),
        ("🚀🔥✨" * 12, "🚀💧✨" * 12),
    ]
    for a, b in str_pairs:
        got = safety19_mod.dp_edit_strview(a, b)
        exp = safety19_mod.dp_edit_strview._original(a, b)
        assert got == exp
        assert safety19_mod.dp_edit_strview._last_backend == "native"

    # Unconditional DP init vs conditional DP init differential parity across boundaries
    safety19_mod.dp_uncond_init_loop._force_native = True
    safety19_mod.dp_cond_init_guard._force_native = True
    try:
        for n in (-1, 0, 1, 31, 32, 33, 127, 128, 129, 150):
            assert safety19_mod.dp_uncond_init_loop(n, 5) == safety19_mod.dp_uncond_init_loop._original(n, 5)
            assert safety19_mod.dp_uncond_init_loop._last_backend == "native"
            assert safety19_mod.dp_cond_init_guard(n, False) == safety19_mod.dp_cond_init_guard._original(n, False)
            assert safety19_mod.dp_cond_init_guard(n, True) == safety19_mod.dp_cond_init_guard._original(n, True)
            assert safety19_mod.dp_cond_init_guard._last_backend == "native"
    finally:
        safety19_mod.dp_uncond_init_loop._force_native = False
        safety19_mod.dp_cond_init_guard._force_native = False

    # 1<<62 DP arithmetic must fall back cleanly to Python on overflow
    assert safety19_mod.dp_overflow_boundary(1) == (1 << 62)
    assert safety19_mod.dp_overflow_boundary._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        got_ov = safety19_mod.dp_overflow_boundary(2)
        assert got_ov == safety19_mod.dp_overflow_boundary._original(2)
        assert safety19_mod.dp_overflow_boundary._last_backend == "python_fallback_overflow"

    # Lazy _PyListStrView + non-ASCII char lengths
    items = ["café-01", "café-αβγ", "naive", "café-🚀", "other"] * 10
    for pref in ("café-", "nai", "missing", ""):
        got_s = safety19_mod.liststr_nonascii_prefix_sum(items, pref)
        exp_s = safety19_mod.liststr_nonascii_prefix_sum._original(items, pref)
        assert got_s == exp_s
        assert safety19_mod.liststr_nonascii_prefix_sum._last_backend == "native"


def test_alpha19_concurrent_mixed_dispatch_and_nan(safety19_mod):
    rng = np.random.RandomState(55)
    a = np.array(rng.randn(101), dtype=np.float64)
    b = np.array(rng.randn(101), dtype=np.float64)
    exp_num = safety19_mod.abs_simd_soundness._original(a, b)

    # NaN propagation matches IEEE Python semantics
    nan_arr = np.array([1.0, 2.0, float("nan"), 4.0, 5.0, 6.0], dtype=np.float64)
    assert math.isnan(float(safety19_mod.abs_simd_soundness(nan_arr, nan_arr)))

    # Concurrent mixed Native + Fallback + Exception calls
    def worker(tid: int) -> None:
        if tid % 3 == 0:
            res = float(safety19_mod.abs_simd_soundness(a, b))
            assert math.isclose(res, float(exp_num), rel_tol=1e-12)
        elif tid % 3 == 1:
            assert safety19_mod.dp_edit_strview("kitten-" + str(tid % 4), "sitting-" + str(tid % 4)) >= 0
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                assert safety19_mod.abs_simd_soundness(a[::2], b[::2]) is not None

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(worker, i) for i in range(60)]
        for f in futs:
            f.result()


def test_alpha19_cache_security_tamper_and_strict(tmp_path):
    from hotloop import inspect_dispatch

    src = tmp_path / "tamper_mod.py"
    src.write_text(
        "from hotloop import hotloop\n"
        "@hotloop\ndef f_add(a: int, b: int) -> int:\n    return a + b\n"
        "@hotloop(strict=True)\ndef f_strict(a: int, b: int) -> int:\n    return a * 2 + b\n",
        encoding="utf-8",
    )
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src), "--no-verify"], check=True)
    so_files = list(tmp_path.rglob("*.so"))
    assert so_files

    # Corrupt compiled .so artifacts -> default rejects unverified binary & falls back, strict raises
    for so_file in so_files:
        so_file.write_bytes(b"corrupt_elf_payload_0000")
    spec = importlib.util.spec_from_file_location("tamper_mod_case1", src)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tamper_mod_case1"] = mod
    spec.loader.exec_module(mod)
    assert mod.f_add._compiled is None
    assert inspect_dispatch(mod.f_add)["fallback_reason"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.f_add(3, 4) == 7
    assert "fallback" in (mod.f_add._last_backend or "")
    with pytest.raises(HotloopNativeExecutionError):
        mod.f_strict(3, 4)


def test_alpha19_avx2_status_and_disabled_parity():
    import hotloop._fast_dispatch as fd

    hw_avx2, env_off, active_slots = fd.avx2_status()
    assert hw_avx2 in (0, 1)
    assert env_off == 0
    assert active_slots == (8 if hw_avx2 == 1 else 0)

    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import hotloop._fast_dispatch as fd; st = fd.avx2_status(); assert st[1] == 1 and st[2] == 0, st; print(st)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert ", 1, 0)" in proc.stdout
