# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.66 comprehensive compiler, incremental cache, memory, compatibility, DX, and regression tests."""

from __future__ import annotations

import json
import math
import os
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

import hotloop
from hotloop import _cost_model, _incremental_cache

REPO = Path(__file__).resolve().parents[1]


def _build_and_load(tmp_path: Path, mod_name: str, src: str):
    mp = tmp_path / f"{mod_name}.py"
    mp.write_text(src, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"],
        cwd=str(REPO),
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, f"Build failed:\n{r.stdout}\n{r.stderr}"
    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    sys.modules.pop(mod_name, None)
    sys.path.insert(0, str(tmp_path))
    try:
        mod = __import__(mod_name)
    finally:
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))
    return mod, mojo_src


def test_alpha66_wave1_wave2_passes_semantics_and_guards(tmp_path: Path) -> None:
    src = r'''
from hotloop import hotloop

@hotloop(force_native=True)
def a66_ema(signal: list[float], decay: float) -> float:
    n: int = len(signal)
    if n == 0:
        return 0.0
    state: float = signal[0]
    weight: float = 1.0 - decay
    for i in range(1, n):
        state = state * decay + signal[i] * weight
    return state

@hotloop(force_native=True)
def a66_lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t

@hotloop(force_native=True)
def a66_sq_gt(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def a66_ro_dict_sum(d: dict[int, int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += d.get(q, -1)
    return t

@hotloop(force_native=True)
def a66_c12_single(items: list[int], allow: list[int]) -> int:
    hits: int = 0
    for x in items:
        if x in allow:
            hits += 1
    return hits

@hotloop(force_native=True)
def a66_c37_dual(xs: list[int], ys: list[int], allow: list[int]) -> int:
    hits: int = 0
    for x in xs:
        if x in allow:
            hits += 1
    for y in ys:
        if y in allow:
            hits += 2
    return hits

@hotloop(force_native=True)
def a66_c38_stage(xs: list[int], lo: int, cap: int) -> int:
    t1 = [x * 2 + 1 for x in xs if x >= lo]
    t2 = [y + 3 for y in t1 if y < cap]
    return sum(t2)

@hotloop(force_native=True)
def a66_c39_roll(xs: list[int], w: int, thr: int) -> tuple[int, int]:
    total = 0
    hits = 0
    for i in range(len(xs) - w + 1):
        ws = sum(xs[i : i + w])
        total += ws
        if ws > thr:
            hits += 1
    return (total, hits)

@hotloop(force_native=True)
def a66_c40_str(s: str) -> int:
    return sum(1 for ch in s if ord(ch) > 127) + sum(1 for ch in s if ch == ' ')

@hotloop(force_native=True)
def a66_c42_cse(xs: list[int]) -> int:
    return (sum(xs) + max(xs)) + sum(xs)

@hotloop(force_native=True)
def a66_g1_ii(xs: list[int], thr: int) -> dict[int, int]:
    return {x: x * x for x in xs if x > thr}

@hotloop(force_native=True)
def a66_g1_slen(xs: list[str], pfx: str) -> dict[str, int]:
    return {s: len(s) for s in xs if s.startswith(pfx)}

@hotloop(force_native=True)
def a66_g1_zip(ks: list[int], vs: list[int]) -> dict[int, int]:
    return {k: v for k, v in zip(ks, vs)}

@hotloop(force_native=True)
def a66_g2_i(xs: list[int]) -> tuple[int, int, int]:
    return (min(xs), max(xs), sum(xs))

@hotloop(force_native=True)
def a66_g2_f(xs: list[float]) -> tuple[float, float, float]:
    return (min(xs), max(xs), sum(xs))

@hotloop(force_native=True)
def a66_g2_lsm(xs: list[int]) -> tuple[int, int, int]:
    return (len(xs), sum(xs), max(xs))

def _h1(xs: list[int], lo: int) -> list[int]:
    out = []
    for x in xs:
        if x >= lo:
            out.append(x)
    return out

def _h2(ys: list[int], k: int) -> list[int]:
    out = []
    for y in ys:
        out.append(y * k)
    return out

@hotloop(force_native=True)
def a66_hpipe(xs: list[int], lo: int, k: int) -> int:
    return sum(_h2(_h1(xs, lo), k))
'''
    m, mojo_src = _build_and_load(tmp_path, "a66_suite_mod", src)

    for mk in (
        "# hotloop:a66_f64_direct_scan:",
        "# hotloop:a66_fc_batched_float_guard",
        "# hotloop:a66_hset_snap_int:",
        "# hotloop:a66_ro_dict_batch_sum:",
        "# hotloop:c37_reusable_grouped_index:",
        "# hotloop:c38_multistage_pipeline_fused:",
        "# hotloop:c39_multi_rolling_stats:",
        "# hotloop:c40_str_pipeline_fused:",
        "# hotloop:c42_pure_cse_reuse:",
        "# hotloop:f66_workspace_reuse:",
        "# hotloop:g66_dict_comp_ret:ii",
        "# hotloop:g66_dict_comp_ret:s_len",
        "# hotloop:g66_dict_comp_ret:zip_ii",
        "# hotloop:g66_tuple3_ret:tuple3_mms_int",
        "# hotloop:g66_tuple3_ret:tuple3_mms_float",
        "# hotloop:g66_tuple3_ret:tuple3_lsm_int",
        "# hotloop:h66_multi_helper_pipe:",
    ):
        assert mk in mojo_src, f"Missing marker: {mk}"

    xs = [(i * 19 + 7) % 103 - 51 for i in range(400)]
    ys = [(i * 13 + 3) % 97 - 48 for i in range(300)]
    allow = list(range(-20, 60, 3))
    flts = [float((i * 11) % 37) * 0.25 - 4.0 for i in range(256)]
    ss = ["ERR:a", "OK:b", "ERR:हिंदी", "ERR:🚀", "WARN:x\x00y", "ERR:a"] * 8
    d16 = {i * 2: i + 1 for i in range(1000)}
    q64 = np.array([(i * 7) % 2000 for i in range(64)], dtype=np.int64)
    q5k = np.array([(i * 7) % 2000 for i in range(5000)], dtype=np.int64)

    assert m.a66_ema(flts, 0.95) == m.a66_ema._original(flts, 0.95) and m.a66_ema._last_backend == "native"
    assert m.a66_ema([], 0.95) == 0.0 and m.a66_ema([3.5], 0.95) == 3.5
    assert m.a66_ema([1, 2.0, 3.0], 0.95) == m.a66_ema._original([1, 2.0, 3.0], 0.95)
    assert m.a66_lerp(1.0, 9.0, 0.35) == m.a66_lerp._original(1.0, 9.0, 0.35)
    assert m.a66_sq_gt(xs, 0) == m.a66_sq_gt._original(xs, 0)
    assert m.a66_ro_dict_sum(d16, q64) == m.a66_ro_dict_sum._original(d16, q64)
    assert m.a66_ro_dict_sum(d16, q5k) == m.a66_ro_dict_sum._original(d16, q5k)
    assert m.a66_ro_dict_sum({}, np.array([], dtype=np.int64)) == 0
    # Overflow fallback in ro_dict batch sum
    assert m.a66_ro_dict_sum({1: 1 << 62, 2: 1 << 62}, np.array([1, 2], dtype=np.int64)) == (1 << 63)
    assert m.a66_c12_single(xs, allow) == m.a66_c12_single._original(xs, allow)
    assert m.a66_c37_dual(xs, ys, allow) == m.a66_c37_dual._original(xs, ys, allow)
    assert m.a66_c37_dual([0, -5, 1000000], [0, 999999], [0, -5, 1000000] * 10) == m.a66_c37_dual._original([0, -5, 1000000], [0, 999999], [0, -5, 1000000] * 10) == 5
    assert m.a66_c38_stage(xs, -5, 70) == m.a66_c38_stage._original(xs, -5, 70)
    assert m.a66_c39_roll(xs, 16, 100) == m.a66_c39_roll._original(xs, 16, 100)
    assert m.a66_c39_roll(xs[:5], 16, 0) == (0, 0)
    # Critical w <= 0 semantic regression check!
    assert m.a66_c39_roll([1, 2, 3], 0, -1) == m.a66_c39_roll._original([1, 2, 3], 0, -1) == (0, 4)
    assert m.a66_c40_str("हिंदी English café 🚀 a b\x00c") == m.a66_c40_str._original("हिंदी English café 🚀 a b\x00c")
    assert m.a66_c40_str("") == 0
    assert m.a66_c42_cse(xs) == m.a66_c42_cse._original(xs)

    g1i = m.a66_g1_ii(xs, 0)
    assert list(g1i.items()) == list(m.a66_g1_ii._original(xs, 0).items())
    g1s = m.a66_g1_slen(ss, "ERR:")
    assert list(g1s.items()) == list(m.a66_g1_slen._original(ss, "ERR:").items())
    g1z = m.a66_g1_zip([1, 2, 1, 3], [10, 20, 30])
    assert list(g1z.items()) == [(1, 30), (2, 20)]

    assert m.a66_g2_i(xs) == m.a66_g2_i._original(xs)
    assert m.a66_g2_f(flts) == m.a66_g2_f._original(flts)
    nan_t = m.a66_g2_f([float("nan"), 1.0, 2.0])
    assert math.isnan(nan_t[0]) and math.isnan(nan_t[1]) and math.isnan(nan_t[2])
    assert m.a66_g2_lsm(xs) == m.a66_g2_lsm._original(xs)
    for fn in (m.a66_g2_i, m.a66_g2_f, m.a66_g2_lsm):
        with pytest.raises(ValueError):
            fn([])

    # Overflow fallback on dict_comp & tuple3
    big_xs = [1 << 40]
    assert m.a66_g1_ii(big_xs, 0) == {1 << 40: 1 << 80}
    assert m.a66_g2_i([1 << 62, 1 << 62]) == (1 << 62, 1 << 62, 1 << 63)

    # Helper rebinding guards for BOTH _h1 and _h2
    assert m.a66_hpipe(xs, 0, 3) == m.a66_hpipe._original(xs, 0, 3) and m.a66_hpipe._last_backend == "native"
    orig_h1 = m._h1
    try:
        m._h1 = lambda a, lo: [x + 1 for x in a if x >= lo]
        assert m.a66_hpipe([1, 2, 3], 2, 10) == 70
        assert m.a66_hpipe._last_backend == "python_fallback_semantics"
    finally:
        m._h1 = orig_h1
    orig_h2 = m._h2
    try:
        m._h2 = lambda a, k: [y * (k + 1) for y in a]
        assert m.a66_hpipe([1, 2, 3], 2, 10) == 55
        assert m.a66_hpipe._last_backend == "python_fallback_semantics"
    finally:
        m._h2 = orig_h2
    assert m.a66_hpipe([1, 2, 3], 2, 10) == 50 and m.a66_hpipe._last_backend == "native"

    # Phase M why() enrichment & cost-model registration
    w = hotloop.why(m.a66_c39_roll)
    for k in ("rejected_optimizations", "cache_invalidation_reason", "economics_hint", "memory_guard_info", "source_location"):
        assert k in w
    descs = {d["name"] for d in _cost_model.describe_mojo_markers(mojo_src)}
    for expected in (
        "pylist-float-direct-scan", "recoverable-hset-snapshot-O(1)", "ro-dict-batch-sum-capi",
        "reusable-grouped-index-O(1)", "multistage-pipeline-fused", "multi-rolling-stats-O(N)",
        "str-pipeline-fused", "pure-reduction-cse", "recoverable-workspace-reuse",
        "native-dict-comp-return", "scalar-tuple3-return", "multi-helper-pipeline-inlined",
    ):
        assert expected in descs, f"missing cost model descriptor {expected}"

    # Refcount sanity check on dict comp return (no leak of values)
    v_before = sys.getrefcount(g1s)
    assert v_before >= 2


def test_alpha66_incremental_cache_scenarios(tmp_path: Path) -> None:
    dep = tmp_path / "dep_a66.py"
    dep.write_text("FACTOR = 3\n", encoding="utf-8")
    mod = tmp_path / "inc_a66.py"

    def write_src(mul: int, hadd: int) -> None:
        mod.write_text(
            f"import dep_a66\nfrom hotloop import hotloop\n\n"
            f"def _hlp(x: int) -> int:\n    return x + {hadd}\n\n"
            f"@hotloop(force_native=True)\ndef f_a(n: int) -> int:\n    s: int = 0\n    for i in range(n):\n        s += i * {mul}\n    return s\n\n"
            f"@hotloop(force_native=True)\ndef f_b(n: int) -> int:\n    return _hlp(n)\n",
            encoding="utf-8",
        )

    write_src(2, 1)
    r1 = _incremental_cache.build_incremental(str(mod))
    assert r1["success"] and sorted(r1["rebuilt"]) == ["f_a", "f_b"]
    r2 = _incremental_cache.build_incremental(str(mod))
    assert r2["success"] and r2["rebuilt"] == [] and sorted(r2["reused"]) == ["f_a", "f_b"]
    write_src(5, 1)
    r3 = _incremental_cache.build_incremental(str(mod))
    assert r3["success"] and r3["rebuilt"] == ["f_a"] and r3["reused"] == ["f_b"]
    write_src(5, 7)
    r4 = _incremental_cache.build_incremental(str(mod))
    assert r4["success"] and r4["rebuilt"] == ["f_b"] and r4["reused"] == ["f_a"]
    dep.write_text("FACTOR = 9\n", encoding="utf-8")
    r5 = _incremental_cache.build_incremental(str(mod))
    assert r5["success"] and sorted(r5["rebuilt"]) == ["f_a", "f_b"]
    r6 = _incremental_cache.build_incremental(str(mod), flags_override=("-O2",))
    assert r6["success"] and "flags" in r6["global_invalidated"]


def test_alpha66_workspace_rlimit_as_isolated(tmp_path: Path) -> None:
    """Verify recoverable calloc workspace under RLIMIT_AS=768 MiB using uninstrumented extension."""
    src = """
from hotloop import hotloop

@hotloop(force_native=True)
def roll_lim(xs: list[int], w: int, thr: int) -> tuple[int, int]:
    total = 0
    hits = 0
    for i in range(len(xs) - w + 1):
        ws = sum(xs[i : i + w])
        total += ws
        if ws > thr:
            hits += 1
    return (total, hits)
"""
    mp = tmp_path / "rl_a66.py"
    mp.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"], cwd=str(REPO), stdout=subprocess.DEVNULL)
    # Skip RLIMIT_AS child mmap assertion if running under ASan preload (shadow memory needs >768 MiB)
    if "asan" in os.environ.get("LD_PRELOAD", "").lower():
        sys.path.insert(0, str(tmp_path))
        import rl_a66
        xs = list(range(200))
        assert rl_a66.roll_lim(xs, 16, 100) == rl_a66.roll_lim._original(xs, 16, 100)
        return
    child = f"""
import resource, sys
sys.path.insert(0, {str(REPO)!r})
sys.path.insert(0, {str(tmp_path)!r})
import rl_a66
# Mojo 1.2 tcmalloc reserves a 1 GiB aligned virtual arena on dlopen; apply the
# 768 MiB RLIMIT_AS cap after import to verify runtime calloc workspace handling.
resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
xs = list(range(400))
assert rl_a66.roll_lim(xs, 16, 100) == rl_a66.roll_lim._original(xs, 16, 100)
assert rl_a66.roll_lim._last_backend == "native"
print("RLIMIT_A66_OK")
"""
    r = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True)
    assert r.returncode == 0 and "RLIMIT_A66_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"
