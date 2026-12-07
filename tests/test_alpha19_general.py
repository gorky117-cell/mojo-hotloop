"""Alpha.19 generalization tests: DP, numerical filters, math.hypot, SIMD abs(), and mixed fallback."""

from __future__ import annotations

import importlib.util
import math
import os
import subprocess
import sys
import warnings

import numpy as np
import pytest


GEN19_SRC = """
import math
from hotloop import hotloop

@hotloop
def house_robber_dp(vals: list[int]) -> int:
    n: int = len(vals)
    if n == 0:
        return 0
    if n == 1:
        return vals[0]
    dp: list[int] = [0] * n
    dp[0] = vals[0]
    a: int = vals[0]
    b: int = vals[1]
    dp[1] = a if a > b else b
    for i in range(2, n):
        take: int = dp[i - 2] + vals[i]
        skip: int = dp[i - 1]
        dp[i] = take if take > skip else skip
    return dp[n - 1]

@hotloop
def lcs_dp_len(a: str, b: str) -> int:
    m: int = len(a)
    n: int = len(b)
    prev: list[int] = [0] * (n + 1)
    curr: list[int] = [0] * (n + 1)
    for i in range(1, m + 1):
        ai = a[i - 1]
        for j in range(1, n + 1):
            if ai == b[j - 1]:
                curr[j] = prev[j - 1] + 1
            else:
                curr[j] = prev[j] if prev[j] > curr[j - 1] else curr[j - 1]
        for j in range(n + 1):
            prev[j] = curr[j]
    return prev[n]

@hotloop
def edit_dist_str_bounded(a: str, b: str) -> int:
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
            ins: int = curr[j - 1] + 1
            dlt: int = prev[j] + 1
            sub: int = prev[j - 1] + cost
            best: int = ins if ins < dlt else dlt
            if sub < best:
                best = sub
            curr[j] = best
        for j in range(n + 1):
            prev[j] = curr[j]
    return prev[n]

@hotloop
def bollinger_z_extreme(xs: list[float]) -> float:
    n: int = len(xs)
    if n < 2:
        return 0.0
    total: float = 0.0
    for x in xs:
        total += x
    mu: float = total / n
    var_acc: float = 0.0
    for x in xs:
        d: float = x - mu
        var_acc += d * d
    sd: float = math.sqrt(var_acc / n)
    if sd == 0.0:
        return 0.0
    best: float = 0.0
    for x in xs:
        z: float = abs(x - mu) / sd
        if z > best:
            best = z
    return best

@hotloop
def sensor_ema_crosses(xs: list[float], fast_a: float, slow_a: float) -> int:
    n: int = len(xs)
    if n == 0:
        return 0
    fast: float = xs[0]
    slow: float = xs[0]
    prev_above: bool = False
    crosses: int = 0
    for i in range(1, n):
        v: float = xs[i]
        fast = fast_a * v + (1.0 - fast_a) * fast
        slow = slow_a * v + (1.0 - slow_a) * slow
        above: bool = fast > slow
        if i > 1 and above != prev_above:
            crosses += 1
        prev_above = above
    return crosses

@hotloop
def csv_extract_ints_sum(rows: list[str], target_tag: str) -> int:
    total: int = 0
    for row in rows:
        row_s = row.strip()
        if not row_s or row_s.startswith("#"):
            continue
        parts = row_s.split(",")
        if len(parts) >= 3 and parts[0].strip() == target_tag:
            total += int(parts[2].strip())
    return total

@hotloop
def prefix_peak_diff(xs: list[float]) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    pref_min: float = xs[0]
    best_gain: float = 0.0
    for i in range(1, n):
        v: float = xs[i]
        if v < pref_min:
            pref_min = v
        elif v - pref_min > best_gain:
            best_gain = v - pref_min
    return best_gain

@hotloop
def hypot_scalar_pair(x: float, y: float) -> float:
    return math.hypot(x, y)

@hotloop
def hypot_simd_sum(dx: list[float], dy: list[float]) -> float:
    acc: float = 0.0
    n: int = min(len(dx), len(dy))
    for i in range(n):
        acc += math.hypot(dx[i], dy[i])
    return acc

@hotloop
def affine_dp_mixed_fallback(xs: list[float], decay: float, cap: float) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    dp: list[float] = [0.0] * n
    cur: float = xs[0]
    if cur < 0.0:
        cur = 0.0
    elif cur > cap:
        cur = cap
    dp[0] = cur
    for i in range(1, n):
        v: float = dp[i - 1] * decay + xs[i]
        if v < 0.0:
            v = 0.0
        elif v > cap:
            v = cap
        dp[i] = v
    return dp[n - 1]
"""


@pytest.fixture(scope="module")
def gen19_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha19_gen")
    src_p = td / "alpha19_gen_mod.py"
    src_p.write_text(GEN19_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha19_gen_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha19_gen_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    mod._src_path = src_p
    return mod


def test_alpha19_general_holdouts_native(gen19_mod):
    rng = np.random.RandomState(19)
    xs = np.array(rng.randn(200), dtype=np.float64)
    ys = np.array(rng.randn(200), dtype=np.float64)
    iv = rng.randint(1, 50, size=100).tolist()
    rows = [
        "# header",
        "",
        "OK,node0,10",
        "ERR,node1,42",
        " ERR , node2 , -7 ",
        "WARN,node3,99",
    ] * 8

    for fn, args in (
        (gen19_mod.house_robber_dp, (iv,)),
        (gen19_mod.house_robber_dp, (np.array(iv, dtype=np.int64),)),
        (gen19_mod.lcs_dp_len, ("AGGTABAGGTAB", "GXTXAYBGXTX")),
        (gen19_mod.lcs_dp_len, ("", "abc")),
        (gen19_mod.edit_dist_str_bounded, ("kitten", "sitting")),
        (gen19_mod.edit_dist_str_bounded, ("café", "cafe")),
        (gen19_mod.bollinger_z_extreme, (xs,)),
        (gen19_mod.sensor_ema_crosses, (xs, 0.3, 0.05)),
        (gen19_mod.csv_extract_ints_sum, (rows, "ERR")),
        (gen19_mod.prefix_peak_diff, (xs,)),
        (gen19_mod.hypot_scalar_pair, (3.0, 4.0)),
        (gen19_mod.hypot_simd_sum, (xs, ys)),
    ):
        got = fn(*args)
        exp = fn._original(*args)
        assert fn._last_backend == "native", (fn.__name__, fn._last_backend)
        if isinstance(exp, (int, np.integer)):
            assert int(got) == int(exp)
        else:
            assert math.isclose(float(got), float(exp), rel_tol=1e-12, abs_tol=1e-12)

    # Small pure-list DP edge cases preserve exact parity natively when forced
    gen19_mod.house_robber_dp._force_native = True
    try:
        for small_iv in ([], [5], [5, 2]):
            assert gen19_mod.house_robber_dp(small_iv) == gen19_mod.house_robber_dp._original(small_iv)
            assert gen19_mod.house_robber_dp._last_backend == "native"
    finally:
        gen19_mod.house_robber_dp._force_native = False

    # Sound fallback on local DP list copying element provenance preserves object identity
    sent = float("3.25")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        gen19_mod.affine_dp_mixed_fallback._force_native = True
        try:
            got_fb = gen19_mod.affine_dp_mixed_fallback([sent], 0.9, 10.0)
            assert got_fb is sent
            assert gen19_mod.affine_dp_mixed_fallback._last_backend == "python_fallback_semantics"
        finally:
            gen19_mod.affine_dp_mixed_fallback._force_native = False
        seq = [1.0, 5.0, -3.0, 2.5, 4.0]
        assert math.isclose(
            gen19_mod.affine_dp_mixed_fallback(seq, 0.8, 6.0),
            gen19_mod.affine_dp_mixed_fallback._original(seq, 0.8, 6.0),
            rel_tol=1e-12,
        )


def test_alpha19_hypot_semantics_and_no_avx2_parity(gen19_mod):
    # Special IEEE semantics: hypot(inf, nan) == inf, hypot(nan, 1.0) == nan, finite overflow -> OverflowError
    assert math.isinf(gen19_mod.hypot_scalar_pair(float("inf"), float("nan")))
    assert math.isnan(gen19_mod.hypot_scalar_pair(float("nan"), 1.0))
    assert math.isclose(gen19_mod.hypot_scalar_pair(1e308, 1e308), math.hypot(1e308, 1e308), rel_tol=1e-14)
    assert gen19_mod.hypot_scalar_pair._last_backend == "native"
    with pytest.raises(OverflowError):
        gen19_mod.hypot_scalar_pair(1.5e308, 1.5e308)

    dx_ovf = np.array([3.0, 1.0, 1.5e308, 2.0, 5.0, 6.0], dtype=np.float64)
    dy_ovf = np.array([4.0, 2.0, 1.5e308, 3.0, 12.0, 8.0], dtype=np.float64)
    with pytest.raises(OverflowError):
        gen19_mod.hypot_simd_sum(dx_ovf, dy_ovf)

    # Non-AVX2 scalar fallback parity
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    probe_code = (
        "import importlib.util, math, numpy as np, hotloop._fast_dispatch as fd; "
        "hw, env_off, active = fd.avx2_status(); "
        "assert env_off == 1 and active == 0, (hw, env_off, active); "
        f"spec = importlib.util.spec_from_file_location('g19_sub', {repr(str(gen19_mod._src_path))}); "
        "mod = importlib.util.module_from_spec(spec); "
        "import sys; sys.modules['g19_sub'] = mod; spec.loader.exec_module(mod); "
        "a = np.linspace(-5.0, 5.0, 35, dtype=np.float64); "
        "b = np.linspace(1.0, 9.0, 35, dtype=np.float64); "
        "got = mod.hypot_simd_sum(a, b); exp = mod.hypot_simd_sum._original(a, b); "
        "assert mod.hypot_simd_sum._last_backend == 'native'; "
        "assert math.isclose(float(got), float(exp), rel_tol=1e-12, abs_tol=1e-12)"
    )
    subprocess.run([sys.executable, "-c", probe_code], env=env, check=True)
