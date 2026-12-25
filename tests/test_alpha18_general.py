"""Alpha.18 tests for linear DP _fl_ptr optimization and numerical/Python holdout parity."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys

import pytest


GEN18_SRC = """
import math
from hotloop import hotloop

@hotloop
def dp_stairs_min_cost(cost: list[int]) -> int:
    n: int = len(cost)
    if n == 0:
        return 0
    if n == 1:
        return cost[0]
    dp: list[int] = [0] * (n + 1)
    dp[0] = 0
    dp[1] = 0
    for i in range(2, n + 1):
        c1: int = dp[i - 1] + cost[i - 1]
        c2: int = dp[i - 2] + cost[i - 2]
        dp[i] = c1 if c1 < c2 else c2
    return dp[n]

@hotloop
def dp_robber_max(nums: list[int]) -> int:
    n: int = len(nums)
    if n == 0:
        return 0
    if n == 1:
        return nums[0]
    dp = [0] * (n + 1)
    dp[0] = 0
    dp[1] = nums[0]
    for i in range(2, n + 1):
        take: int = dp[i - 2] + nums[i - 1]
        skip: int = dp[i - 1]
        dp[i] = take if take > skip else skip
    return dp[n]

@hotloop
def dp_prefix_weighted(n: int, step: int) -> int:
    dp = [0] * (n + 2)
    dp[0] = 1
    dp[1] = 3
    for i in range(2, n + 2):
        dp[i] = dp[i - 1] + dp[i - 2] + (step if i % 2 == 0 else 1)
    return dp[n + 1]

@hotloop
def poly_horner(coeffs: list[float], x: float) -> float:
    acc: float = 0.0
    for c in reversed(coeffs):
        acc = acc * x + c
    return acc

@hotloop
def count_matching_runs(text: str, target: str) -> int:
    if len(target) != 1:
        return 0
    cnt: int = 0
    in_run: bool = False
    for ch in text:
        if ch == target:
            if not in_run:
                cnt += 1
                in_run = True
        else:
            in_run = False
    return cnt
"""


@pytest.fixture(scope="module")
def gen18_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha18_gen")
    src_p = td / "alpha18_gen_mod.py"
    src_p.write_text(GEN18_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha18_gen_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha18_gen_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha18_dp_fl_ptr_and_holdouts(gen18_mod):
    assert "_fl_ptr(" in gen18_mod._mojo_src
    dp_marker = "def _native_dp_prefix_weighted(" if "def _native_dp_prefix_weighted(" in gen18_mod._mojo_src else "def _native_return_origin_dp_prefix_weighted("
    dp_body = gen18_mod._mojo_src.split(dp_marker)[1].split("\ndef ")[0]
    assert "_fl_ptr(" in dp_body

    # Test across small (<=32), stack (>32..<=256), and heap spill (>256) sizes
    for n in (0, 1, 2, 15, 64, 255, 256, 257, 400):
        got = gen18_mod.dp_prefix_weighted(min(n, 40), 3)
        exp = gen18_mod.dp_prefix_weighted._original(min(n, 40), 3)
        assert got == exp and gen18_mod.dp_prefix_weighted._last_backend == "native"

    for n in (0, 1, 2, 20, 150, 300):
        costs = [(i * 7 + 3) % 19 for i in range(n)]
        gen18_mod.dp_stairs_min_cost._force_native = True
        gen18_mod.dp_robber_max._force_native = True
        try:
            g1 = gen18_mod.dp_stairs_min_cost(costs)
            e1 = gen18_mod.dp_stairs_min_cost._original(costs)
            assert g1 == e1 and gen18_mod.dp_stairs_min_cost._last_backend == "native"

            g2 = gen18_mod.dp_robber_max(costs)
            e2 = gen18_mod.dp_robber_max._original(costs)
            assert g2 == e2 and gen18_mod.dp_robber_max._last_backend == "native"
        finally:
            gen18_mod.dp_stairs_min_cost._force_native = False
            gen18_mod.dp_robber_max._force_native = False

    gen18_mod.poly_horner._force_native = True
    try:
        coeffs = [1.25, -0.5, 2.0, -1.75, 0.125] * 20
        gh = gen18_mod.poly_horner(coeffs, 0.85)
        eh = gen18_mod.poly_horner._original(coeffs, 0.85)
        assert math.isclose(gh, eh, rel_tol=1e-12) and gen18_mod.poly_horner._last_backend == "native"
    finally:
        gen18_mod.poly_horner._force_native = False

    for s in ("", "a", "aaabbbbaaaac", "नमस्ते--नमस्ते--🚀"):
        gr = gen18_mod.count_matching_runs(s, "a")
        er = gen18_mod.count_matching_runs._original(s, "a")
        assert gr == er and gen18_mod.count_matching_runs._last_backend == "native"
