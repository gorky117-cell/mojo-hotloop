# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.26 unfamiliar real-world holdout corpus (negative & positive controls)."""
from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


HOLDOUT26_SRC = """
import math
from hotloop import hotloop

@hotloop
def strided_energy_sum(xs: list[float], scale: float) -> float:
    return sum(math.log1p(abs(x) * scale) for x in xs if x > -5.0)

@hotloop
def strided_pair_cosine_num(xs: list[float], ys: list[float]) -> float:
    dot: float = 0.0
    for a, b in zip(xs, ys, strict=True):
        dot += a * b
    return dot

@hotloop
def strided_i64_net_flow(vals: list[int]) -> int:
    tot: int = 0
    for v in vals:
        tot += v
    return tot

@hotloop(force_native=True)
def holdout_int_unbox_mix(xs: list[int]) -> int:
    acc: int = 0
    for x in xs:
        acc += (x ^ 3) - (1 if x < 0 else 0)
    return acc

@hotloop(force_native=True)
def unique_window_hits(stream: list[int], probes: list[int]) -> int:
    seen: set[int] = set()
    for x in stream:
        seen.add(x)
    seen.discard(-999)
    cnt: int = 0
    for p in probes:
        if p in seen:
            cnt += 1
    return cnt * 100 + len(seen)

@hotloop(force_native=True)
def dedup_tag_score(tags: list[str], banned: list[str]) -> int:
    active: set[str] = set()
    for t in tags:
        active.add(t)
    for b in banned:
        active.discard(b)
    tot: int = len(active) * 50
    for item in sorted(active):
        tot += len(item)
    return tot

@hotloop(force_native=True)
def priority_queue_sim(xs: list[int], val: int, drop: int) -> int:
    q = [i * 3 + 1 for i in range(len(xs))]
    q.insert(-1, val)
    if drop in q:
        q.remove(drop)
    return sum(q) + q[0]

@hotloop(force_native=True)
def lcs_row_dp(a: str, b: str) -> int:
    m: int = len(a)
    n: int = len(b)
    prev = [0 for _ in range(n + 1)]
    curr = [0 for _ in range(n + 1)]
    for i in range(1, m + 1):
        ca = ord(a[i - 1])
        for j in range(1, n + 1):
            if ca == ord(b[j - 1]):
                curr[j] = prev[j - 1] + 1
            else:
                curr[j] = prev[j] if prev[j] >= curr[j - 1] else curr[j - 1]
        prev, curr = curr, prev
    return prev[n]

@hotloop
def nested_matrix_diagonal_energy(xs: list[float], n: int) -> float:
    acc: float = 0.0
    for i in range(n):
        for j in range(n):
            if i == j:
                acc += math.hypot(xs[i], float(j + 1))
    return acc
"""

FALLBACK_HOLDOUT26_SRC = """
from hotloop import hotloop

@hotloop
def set_param_boundary_holdout(s: set[float]) -> int:  # Alpha.58 promoted read-only set[int]
    return len(s)
"""


def test_alpha26_unfamiliar_holdout_corpus(tmp_path):
    p = tmp_path / "holdout26.py"
    p.write_text(HOLDOUT26_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("holdout26", p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["holdout26"] = mod
    spec.loader.exec_module(mod)

    rng = np.random.default_rng(2626)
    base_f = rng.uniform(-4.0, 20.0, size=200)
    ro_f1 = base_f[::2]
    ro_f2 = base_f[::-2]
    ro_f1.flags.writeable = False
    ro_f2.flags.writeable = False

    got_e = mod.strided_energy_sum(ro_f1, 1.25)
    assert mod.strided_energy_sum._last_backend == "native"
    assert math.isclose(float(got_e), float(mod.strided_energy_sum._original(ro_f1, 1.25)), rel_tol=1e-12)

    got_dot = mod.strided_pair_cosine_num(ro_f1, ro_f2)
    assert mod.strided_pair_cosine_num._last_backend == "native"
    assert math.isclose(float(got_dot), float(mod.strided_pair_cosine_num._original(ro_f1, ro_f2)), rel_tol=1e-12)

    ro_i = np.arange(-60, 60, dtype=np.int64)[::-2]
    ro_i.flags.writeable = False
    assert mod.strided_i64_net_flow(ro_i) == mod.strided_i64_net_flow._original(ro_i)
    assert mod.strided_i64_net_flow._last_backend == "native"

    mix_ints = [0, -1, 1, 0, -(1 << 29), (1 << 29) - 1, 1 << 40, -(1 << 40)] * 3
    assert mod.holdout_int_unbox_mix(mix_ints) == mod.holdout_int_unbox_mix._original(mix_ints)
    assert mod.holdout_int_unbox_mix._last_backend == "native"

    assert mod.unique_window_hits([1, 2, 2, 5, -999, 8], [2, 8, 99]) == mod.unique_window_hits._original([1, 2, 2, 5, -999, 8], [2, 8, 99])
    assert mod.unique_window_hits._last_backend == "native"

    assert mod.dedup_tag_score(["ml", "simd", "ml", "mojo", "drop"], ["drop", "nope"]) == mod.dedup_tag_score._original(["ml", "simd", "ml", "mojo", "drop"], ["drop", "nope"])
    assert mod.dedup_tag_score._last_backend == "native"

    assert mod.priority_queue_sim([10, 20, 30, 40, 50], 77, 4) == mod.priority_queue_sim._original([10, 20, 30, 40, 50], 77, 4)
    assert mod.priority_queue_sim._last_backend == "native"

    assert mod.lcs_row_dp("AGG" * 6 + "TAB", "GXTXAYB" * 3) == mod.lcs_row_dp._original("AGG" * 6 + "TAB", "GXTXAYB" * 3)
    assert mod.lcs_row_dp._last_backend == "native"

    ro_sq = np.linspace(1.0, 10.0, 16, dtype=np.float64)[::2]
    ro_sq.flags.writeable = False
    got_diag = mod.nested_matrix_diagonal_energy(ro_sq, len(ro_sq))
    assert mod.nested_matrix_diagonal_energy._last_backend == "native"
    assert math.isclose(float(got_diag), float(mod.nested_matrix_diagonal_energy._original(ro_sq, len(ro_sq))), rel_tol=1e-12)

    # Valid writable 1D strided buffer executes natively; zero-stride broadcast falls back safely
    wr_f = np.ones(64, dtype=np.float64)[::2]
    assert math.isclose(mod.strided_energy_sum(wr_f, 1.0), mod.strided_energy_sum._original(wr_f, 1.0), rel_tol=1e-12)
    assert mod.strided_energy_sum._last_backend == "native"
    bcast_f = np.broadcast_to(wr_f[:1], (32,))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert math.isclose(mod.strided_energy_sum(bcast_f, 1.0), mod.strided_energy_sum._original(bcast_f, 1.0), rel_tol=1e-12)
        assert mod.strided_energy_sum._last_backend == "python_fallback_incompatible_layout"

    # Negative holdout 2: set parameter at ABI boundary -> Python fallback
    fb_p = tmp_path / "fb_holdout26.py"
    fb_p.write_text(FALLBACK_HOLDOUT26_SRC, encoding="utf-8")
    from hotloop.backends.mojo import MojoBackend
    ok_fb, _, _ = MojoBackend().build_ast(fb_p)
    assert not ok_fb
    fb_spec = importlib.util.spec_from_file_location("fb_holdout26", fb_p)
    fb_mod = importlib.util.module_from_spec(fb_spec)
    fb_spec.loader.exec_module(fb_mod)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert fb_mod.set_param_boundary_holdout({1.0, 2.0, 3.0}) == 3
        assert fb_mod.set_param_boundary_holdout._last_backend.startswith("python_fallback")
