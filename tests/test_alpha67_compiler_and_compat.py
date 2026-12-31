# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.67 comprehensive tests: Pass IR, C41/C43-C48, incremental cache recovery,
static `hotloop analyze`, C47 container layouts, RLIMIT_AS, and opt-in multicore."""

from __future__ import annotations

import array
import concurrent.futures
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from hotloop import _incremental_cache, _parallel, _pass_ir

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


def test_alpha67_pass_ir_and_adaptive_c41() -> None:
    c1 = _pass_ir.OptimizationCandidate(
        pass_id="C44", family="algorithmic", complexity_from="O(N*M)", complexity_to="O(N+M)",
        estimated_mem_bytes=32768, profitability_score=4.5, conflicts=("C_FALLBACK",),
    )
    c2 = _pass_ir.OptimizationCandidate(
        pass_id="C_FALLBACK", family="fusion", estimated_mem_bytes=0, profitability_score=2.0,
    )
    c3 = _pass_ir.OptimizationCandidate(
        pass_id="C_HUGE", family="algorithmic", estimated_mem_bytes=512 * 1024 * 1024, profitability_score=9.0,
    )
    c4 = _pass_ir.OptimizationCandidate(
        pass_id="C_DEP", family="specialization", dependencies=("MISSING",), profitability_score=1.5,
    )
    sel, rej = _pass_ir.select_candidates([c1, c2, c3, c4])
    assert [c.pass_id for c in sel] == ["C44"]
    rej_ids = {c.pass_id for c in rej}
    assert rej_ids == {"C_FALLBACK", "C_HUGE", "C_DEP"}
    assert _pass_ir.choose_adaptive_lookup_strategy(10, 10, span=20)[0] == "linear_scan"
    assert _pass_ir.choose_adaptive_lookup_strategy(200, 100, span=1024)[0] == "dense_direct_index"
    assert _pass_ir.choose_adaptive_lookup_strategy(500, 2000, span=None)[0] == "hash_snap"
    assert _pass_ir.choose_adaptive_lookup_strategy(1000, 50, span=None)[0] == "borrowed_batch_lookup"
    assert _pass_ir.choose_adaptive_lookup_strategy(1000, 5000, span=None, budget_bytes=10000)[0] == "sorted_binsearch"


def test_alpha67_wave1_c43_to_c48_semantics_and_guards(tmp_path: Path) -> None:
    src = r'''
from hotloop import hotloop

@hotloop(force_native=True)
def a67_c09(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def a67_c43_i(keys: list[int], vals: list[int]) -> tuple[dict[int, int], dict[int, int], dict[int, int], dict[int, int]]:
    cnts = {}
    sums = {}
    mins = {}
    maxs = {}
    for i in range(len(keys)):
        k = keys[i]
        v = vals[i]
        cnts[k] = cnts.get(k, 0) + 1
        sums[k] = sums.get(k, 0) + v
        if k not in mins or v < mins[k]:
            mins[k] = v
        if k not in maxs or v > maxs[k]:
            maxs[k] = v
    return (cnts, sums, mins, maxs)

@hotloop(force_native=True)
def a67_c43_s(keys: list[str], vals: list[int], thr: int) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    cnts = {}
    sums = {}
    maxs = {}
    for i in range(len(keys)):
        k = keys[i]
        v = vals[i]
        if v >= thr:
            cnts[k] = cnts.get(k, 0) + 1
            sums[k] = sums.get(k, 0) + v
            if k not in maxs or v > maxs[k]:
                maxs[k] = v
    return (cnts, sums, maxs)

@hotloop(force_native=True)
def a67_c44_pair(a: list[int], b: list[int], wb: list[int], thr: int) -> tuple[int, int]:
    total = 0
    hits = 0
    for x in a:
        for j in range(len(b)):
            if x == b[j] and wb[j] > thr:
                total += wb[j]
                hits += 1
    return (total, hits)

@hotloop(force_native=True)
def a67_c44_sum(a: list[int], b: list[int], wb: list[int], thr: int) -> int:
    total = 0
    for x in a:
        for j in range(len(b)):
            if x == b[j] and wb[j] >= thr:
                total += wb[j]
    return total

@hotloop(force_native=True)
def a67_c45_i(xs: list[int], thr: int) -> tuple[int, int, int, int]:
    t = [x for x in xs if x >= thr]
    return (len(t), sum(t), min(t), max(t))

@hotloop(force_native=True)
def a67_c45_f(xs: list[float], thr: float) -> tuple[int, float, float, float]:
    t = [x for x in xs if x > thr]
    return (len(t), sum(t), min(t), max(t))

@hotloop(force_native=True)
def a67_c46_cls(s: str) -> int:
    return sum(1 for ch in s if ch.isdigit()) + sum(1 for ch in s if ch.isalpha()) + sum(1 for ch in s if ch.isspace())

def _lin(x: int, m: int, b: int) -> int:
    return x * m + b

@hotloop(force_native=True)
def a67_c48_spec(xs: list[int]) -> int:
    acc: int = 0
    for x in xs:
        acc += _lin(x, 2, 1) + _lin(x, 3, -1)
    return acc
'''
    m, mojo_src = _build_and_load(tmp_path, "a67_suite_mod", src)
    for mk in (
        "# hotloop:c47_layout_num_kernel:pylist_branchless_u4",
        "# hotloop:c43_grouped_agg_fusion:int_cnt_sum_min_max",
        "# hotloop:c43_grouped_agg_fusion:str_cnt_sum_max",
        "# hotloop:c44_repeated_join_idx:join_pair",
        "# hotloop:c44_repeated_join_idx:join_sum",
        "# hotloop:c45_streaming_bounded_red:int_len_sum_min_max",
        "# hotloop:c45_streaming_bounded_red:float_len_sum_min_max",
        "# hotloop:c46_str_scan_fusion:3_meth",
        "# hotloop:c48_pure_helper_spec:a67_c48_spec:_lin",
    ):
        assert mk in mojo_src, f"Missing marker: {mk}"

    # Verify CLI `explain --json` exposes C43-C48 markers
    exp = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", "--json", str(tmp_path / "a67_suite_mod.py")],
        cwd=str(REPO), capture_output=True, text=True, check=True,
    )
    by_nm = {f["name"]: f["modes"] for f in json.loads(exp.stdout)["functions"]}
    assert "c43-grouped-agg-fusion" in by_nm["a67_c43_i"]
    assert "c44-repeated-join-idx" in by_nm["a67_c44_pair"]
    assert "c45-streaming-bounded-red" in by_nm["a67_c45_i"]
    assert "c46-str-scan-fusion" in by_nm["a67_c46_cls"]

    # C47 container layouts (list, array.array, strided ndarray, memoryview)
    xs = [(i * 19 + 7) % 103 - 51 for i in range(400)]
    xs_big_mix = [0, 1, -1, 1 << 40, -(1 << 40), 7, 9, 11]
    assert m.a67_c09(xs, 0) == m.a67_c09._original(xs, 0) and m.a67_c09._last_backend == "native"
    assert m.a67_c09(xs_big_mix, -5) == m.a67_c09._original(xs_big_mix, -5)
    assert m.a67_c09(array.array("q", xs), 0) == m.a67_c09._original(xs, 0)
    np_full = np.array(xs, dtype=np.int64)
    assert m.a67_c09(np_full[::2], 0) == m.a67_c09._original(xs[::2], 0)
    assert m.a67_c09(memoryview(np_full), 0) == m.a67_c09._original(xs, 0)

    # C43 exact insertion order + zero key + overflow fallback
    ks_i = [0, 5, -3, 0, 5, 2, -3, 5]
    vs_i = [10, -2, 7, 4, 8, 9, -1, 3]
    assert [list(d.items()) for d in m.a67_c43_i(ks_i, vs_i)] == [list(d.items()) for d in m.a67_c43_i._original(ks_i, vs_i)]
    assert m.a67_c43_i._last_backend == "native"
    assert m.a67_c43_i([1, 1], [1 << 62, 1 << 62])[1][1] == (1 << 63)

    ks_s = ["b", "हिंदी", "a\x00c", "b", "🚀", "a\x00c"]
    vs_s = [1, 10, -5, 4, 7, 9]
    assert [list(d.items()) for d in m.a67_c43_s(ks_s, vs_s, 0)] == [list(d.items()) for d in m.a67_c43_s._original(ks_s, vs_s, 0)]
    assert m.a67_c43_s._last_backend == "native"

    # C44 duplicate multiplicity + zero key + overflow fallback
    a = [0, 0, 2, 5, 2, 99]
    b = [0, 2, 2, 0, 5, 5]
    wb = [3, 4, 5, 6, 1, 8]
    assert m.a67_c44_pair(a, b, wb, 2) == m.a67_c44_pair._original(a, b, wb, 2) and m.a67_c44_pair._last_backend == "native"
    assert m.a67_c44_sum(a, b, wb, 3) == m.a67_c44_sum._original(a, b, wb, 3) and m.a67_c44_sum._last_backend == "native"
    assert m.a67_c44_pair([1], [1, 1], [1 << 62, 1 << 62], 0) == (1 << 63, 2)

    # C45 empty ValueError + overflow + NaN
    assert m.a67_c45_i(xs, 0) == m.a67_c45_i._original(xs, 0) and m.a67_c45_i._last_backend == "native"
    with pytest.raises(ValueError):
        m.a67_c45_i([1, 2, 3], 100)
    assert m.a67_c45_i([1 << 62, 1 << 62], 0) == (2, 1 << 63, 1 << 62, 1 << 62)
    flts = [float((i * 11) % 37) * 0.25 - 4.0 for i in range(200)]
    assert m.a67_c45_f(flts, 0.0) == m.a67_c45_f._original(flts, 0.0) and m.a67_c45_f._last_backend == "native"
    with pytest.raises(ValueError):
        m.a67_c45_f([-1.0, -2.0], 5.0)

    # C46 ASCII native + non-ASCII semantic fallback
    assert m.a67_c46_cls("Abc 123\t\nXYZ0") == m.a67_c46_cls._original("Abc 123\t\nXYZ0") and m.a67_c46_cls._last_backend == "native"
    assert m.a67_c46_cls("café २³\u00a0a1") == m.a67_c46_cls._original("café २³\u00a0a1") and m.a67_c46_cls._last_backend == "python_fallback_semantics"

    # C48 helper rebinding guard
    assert m.a67_c48_spec(xs) == m.a67_c48_spec._original(xs) and m.a67_c48_spec._last_backend == "native"
    orig_lin = m._lin
    try:
        m._lin = lambda x, mm, bb: x * (mm + 1) + bb
        assert m.a67_c48_spec([1, 2, 3]) == m.a67_c48_spec._original([1, 2, 3])
        assert m.a67_c48_spec._last_backend == "python_fallback_semantics"
    finally:
        m._lin = orig_lin

    # Static `hotloop analyze --json` MUST NOT execute user module code!
    boom = tmp_path / "never_exec.py"
    boom.write_text('raise RuntimeError("MUST NOT EXECUTE")\nfrom hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> int:\n    return sum(xs)\n')
    r_an = subprocess.run([sys.executable, "-m", "hotloop.cli", "analyze", "--json", str(boom)], cwd=str(REPO), capture_output=True, text=True, check=True)
    rep = json.loads(r_an.stdout)
    assert rep["executed_user_code"] is False and rep["function_count"] == 1


def test_alpha67_incremental_cache_recovery_and_concurrency(tmp_path: Path) -> None:
    ip = tmp_path / "inc67.py"
    src = """from hotloop import hotloop
def helper(x: int) -> int:
    return x * 2 + 1
@hotloop(force_native=True)
def f_a(xs: list[int]) -> int:
    return sum(helper(x) for x in xs)
@hotloop(force_native=True)
def f_b(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += i * 3
    return s
"""
    ip.write_text(src, encoding="utf-8")
    r1 = _incremental_cache.build_incremental(str(ip))
    assert r1["success"] and set(r1["rebuilt"]) == {"f_a", "f_b"}
    r2 = _incremental_cache.build_incremental(str(ip))
    assert r2["success"] and set(r2["reused"]) == {"f_a", "f_b"} and r2["elapsed_ms"] < 500.0

    # Selective 1-function edit
    ip.write_text(src.replace("s += i * 3", "s += i * 5"), encoding="utf-8")
    r3 = _incremental_cache.build_incremental(str(ip))
    assert r3["success"] and r3["rebuilt"] == ["f_b"] and r3["reused"] == ["f_a"]

    # Corrupt manifest recovery
    idx = Path(r3["manifest_path"])
    idx.write_text("{corrupt json", encoding="utf-8")
    r4 = _incremental_cache.build_incremental(str(ip))
    assert r4["success"] and r4["corrupt_recovered"] is True and set(r4["rebuilt"]) == {"f_a", "f_b"}

    # Truncated shard binary recovery
    so_b = Path(r4["shards"]["f_b"]["so_path"])
    so_b.write_bytes(b"BAD")
    r5 = _incremental_cache.build_incremental(str(ip))
    assert r5["success"] and r5["rebuilt"] == ["f_b"] and r5["reused"] == ["f_a"]

    # Concurrent incremental builds under flock
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(_incremental_cache.build_incremental, str(ip)) for _ in range(2)]
        res = [f.result() for f in futs]
    assert all(x["success"] for x in res)


def test_alpha67_rlimit_as_and_optin_parallel(tmp_path: Path) -> None:
    src = r'''
from hotloop import hotloop

@hotloop(force_native=True)
def c43_lim(keys: list[int], vals: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    c = {}
    s = {}
    for i in range(len(keys)):
        k = keys[i]; v = vals[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + v
    return (c, s)

@hotloop(force_native=True)
def c44_lim(a: list[int], b: list[int], w: list[int]) -> tuple[int, int]:
    t = 0; h = 0
    for x in a:
        for j in range(len(b)):
            if x == b[j]:
                t += w[j]; h += 1
    return (t, h)
'''
    mp = tmp_path / "rl67.py"
    mp.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"], cwd=str(REPO), stdout=subprocess.DEVNULL)
    if "asan" not in os.environ.get("LD_PRELOAD", "").lower():
        child = f"""
import resource, sys
sys.path.insert(0, {str(REPO)!r}); sys.path.insert(0, {str(tmp_path)!r})
import rl67
resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
ks = [i % 20 for i in range(400)]; vs = [i for i in range(400)]
assert rl67.c43_lim(ks, vs) == rl67.c43_lim._original(ks, vs) and rl67.c43_lim._last_backend == "native"
assert rl67.c44_lim(ks, vs[:100], vs[:100]) == rl67.c44_lim._original(ks, vs[:100], vs[:100]) and rl67.c44_lim._last_backend == "native"
print("RLIMIT_A67_OK")
"""
        r = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True)
        assert r.returncode == 0 and "RLIMIT_A67_OK" in r.stdout, f"{r.stdout}\n{r.stderr}"

    # Opt-in Phase G multicore correctness & determinism across 1/2/4 workers
    assert _parallel.parallel_available()
    arr = np.linspace(0.1, 10.0, 40000, dtype=np.float64)
    ref_sq = float(np.sum(arr * arr))
    for w in (1, 2, 4):
        v1 = _parallel.par_sum_sq_f64(arr, workers=w)
        v2 = _parallel.par_sum_sq_f64(arr, workers=w)
        assert v1 == v2  # strict deterministic for fixed W
        assert math.isclose(v1, ref_sq, rel_tol=1e-12)
    # Small input (<16384) threshold
    assert math.isclose(_parallel.par_sum_sq_f64(arr[:100], workers=4), float(np.sum(arr[:100] ** 2)), rel_tol=1e-12)
    # Bit-exact batch exponential decay across 1/2/4 workers
    batch = np.linspace(0.0, 100.0, 32 * 1024, dtype=np.float64)
    e1 = _parallel.par_exp_decay_batch_f64(batch, 32, 0.95, workers=1)
    e2 = _parallel.par_exp_decay_batch_f64(batch, 32, 0.95, workers=2)
    e4 = _parallel.par_exp_decay_batch_f64(batch, 32, 0.95, workers=4)
    assert e1 == e2 == e4
    # Bit-exact byte/ASCII count across 1/2/4 workers
    docs = [b"hello world\x80\xff" * 400 if i % 2 == 0 else ("ascii line\n" * 600) for i in range(16)]
    c1 = _parallel.par_count_byte_batch(docs, 127, workers=1)
    c2 = _parallel.par_count_byte_batch(docs, 127, workers=2)
    c4 = _parallel.par_count_byte_batch(docs, 127, workers=4)
    assert c1 == c2 == c4
    with pytest.raises(ValueError):
        _parallel.par_sum_sq_f64(arr, workers=3)
    with pytest.raises(TypeError):
        _parallel.par_sum_sq_f64(np.arange(10, dtype=np.int64), workers=2)
