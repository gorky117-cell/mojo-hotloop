# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.68 compiler generalization, Pass-IR planner, persistent pool, auto-mojoc, and DX tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import numpy as np
import pytest

import hotloop
from hotloop import _parallel as par
from hotloop._incremental_cache import build_incremental
from hotloop._opt_analysis import analyze_module_for_dx
from hotloop._pass_ir import OptimizationCandidate, build_pass_plan

REPO = Path(__file__).resolve().parent.parent
HL_BIN = str(Path(sys.executable).parent / "hotloop")


def test_alpha68_pass_ir_planner_deterministic_and_cost_tiebreak() -> None:
    cands = [
        OptimizationCandidate(pass_id="P_SLOW_CMP", family="fusion", profitability_score=2.0, estimated_mem_bytes=1024, estimated_compile_cost=5.0),
        OptimizationCandidate(pass_id="P_FAST_CMP", family="fusion", profitability_score=2.0, estimated_mem_bytes=1024, estimated_compile_cost=0.5, conflicts=("P_CONFLICT",)),
        OptimizationCandidate(pass_id="P_CONFLICT", family="specialization", profitability_score=9.0, estimated_mem_bytes=0),
        OptimizationCandidate(pass_id="P_MISSING_DEP", family="streaming", profitability_score=5.0, dependencies=("NONEXISTENT",)),
        OptimizationCandidate(pass_id="P_HUGE_MEM", family="algorithmic", profitability_score=5.0, estimated_mem_bytes=10**12),
    ]
    plan1 = build_pass_plan(cands, memory_budget_bytes=1024 * 1024)
    plan2 = build_pass_plan(list(reversed(cands)), memory_budget_bytes=1024 * 1024)
    assert plan1["deterministic_key"] == plan2["deterministic_key"]
    sel_ids = [c["pass_id"] for c in plan1["selected"]]
    assert sel_ids[0] == "P_FAST_CMP"
    rej = {c["pass_id"]: c["reason"] for c in plan1["rejected"]}
    assert "conflicts" in rej["P_CONFLICT"]
    assert "missing dependency" in rej["P_MISSING_DEP"]
    assert "exceeds budget" in rej["P_HUGE_MEM"]


def test_alpha68_persistent_pool_lifecycle_contention_and_fork() -> None:
    assert par.parallel_available()
    arr = np.linspace(0.25, 2.25, 300_000, dtype=np.float64)
    ref1 = par.par_sum_sq_f64(arr, 1, adaptive=False)
    ref4_pool = par.par_sum_sq_f64(arr, 4, mode="pool", adaptive=True)
    ref4_per = par.par_sum_sq_f64(arr, 4, mode="per_call", adaptive=True)
    assert ref4_pool == ref4_per
    assert abs(ref4_pool - ref1) / ref1 < 1e-12
    st = par.pool_stats()
    assert st["workers_alive"] == 3 and st["pool_dispatches"] >= 1

    # Adaptive routing: small work stays single-threaded
    before_disp = par.pool_stats()["pool_dispatches"]
    small = np.ones(1000, dtype=np.float64)
    assert par.par_sum_sq_f64(small, 4, mode="pool", adaptive=True) == 1000.0
    assert par.pool_stats()["pool_dispatches"] == before_disp

    # Multi-thread Python callers (exercises trylock inline fallback safely)
    errs: list[Exception] = []

    def _caller() -> None:
        try:
            for _ in range(10):
                assert par.par_sum_sq_f64(arr, 4, mode="pool", adaptive=True) == ref4_pool
        except Exception as exc:
            errs.append(exc)

    ths = [threading.Thread(target=_caller) for _ in range(4)]
    for t in ths: t.start()
    for t in ths: t.join()
    assert not errs, errs

    # Error parity
    with pytest.raises(ValueError):
        par.par_sum_sq_f64(arr, 3)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        par.par_sum_sq_f64(arr, 2, mode="bogus")

    # Fork-safety (Linux/POSIX)
    if hasattr(os, "fork"):
        pid = os.fork()
        if pid == 0:
            cst = par.pool_stats()
            ok = (cst["workers_alive"] == 0 and cst["fork_resets"] >= 1)
            if ok:
                ok = (par.par_sum_sq_f64(arr, 4, mode="pool", adaptive=True) == ref4_pool)
                par.shutdown_pool()
            os._exit(0 if ok else 2)
        _, status = os.waitpid(pid, 0)
        assert status == 0, f"fork child status={status}"

    # Parent pool remains healthy, then shuts down deterministically
    assert par.par_sum_sq_f64(arr, 4, mode="pool", adaptive=True) == ref4_pool
    par.shutdown_pool()
    assert par.pool_stats()["workers_alive"] == 0
    # Re-init works cleanly
    assert par.par_sum_sq_f64(arr, 2, mode="pool", adaptive=True) == par.par_sum_sq_f64(arr, 2, mode="per_call", adaptive=True)
    par.shutdown_pool()


def test_alpha68_generalized_compiler_passes_and_c09_c08_guards() -> None:
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def g_c08(a: float, b: float, t: float) -> float:
    return a + (b - a) * t

@hotloop(force_native=True)
def g_c09(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def g_c43_vbias(cats: list[int], vals: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; s = {}
    for i in range(len(cats)):
        v = vals[i] + 1
        k = cats[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + v
    return (c, s)

@hotloop(force_native=True)
def g_c43_sbias_empty(cats: list[int], vals: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    if not cats:
        return ({}, {})
    c = {}; s = {}
    for i in range(len(cats)):
        k = cats[i]; v = vals[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + v + 1
    return (c, s)

@hotloop(force_native=True)
def g_c43_zip_in(cats: list[int], vals: list[int], thr: int) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; s = {}
    for k, v in zip(cats, vals):
        if v >= thr:
            if k in c:
                c[k] += 1
            else:
                c[k] = 1
            s[k] = s.get(k, 0) + 2 * v
    return (c, s)

@hotloop(force_native=True)
def g_c43_single_kfilt(cats: list[int], vals: list[int]) -> dict[int, int]:
    s = {}
    for k, v in zip(cats, vals):
        if k > 0:
            s[k] = s.get(k, 0) + v
    return s

@hotloop(force_native=True)
def g_part(xs: list[int], thr: int) -> tuple[list[int], list[int]]:
    pos = []; neg = []
    for x in xs:
        if x >= thr:
            pos.append(x)
        else:
            neg.append(x)
    return (pos, neg)

@hotloop(force_native=True)
def g_dict_tot(ks: list[int], vs: list[int], thr: int) -> tuple[dict[int, int], int]:
    s = {}; tot = 0
    for k, v in zip(ks, vs):
        if v > thr:
            s[k] = s.get(k, 0) + v
            tot += 1
    return (s, tot)

@hotloop(force_native=True)
def g_cond_dcomp(ks: list[int], vs: list[int], thr: int) -> dict[int, int]:
    return {k: v * 3 + 1 for k, v in zip(ks, vs) if v > thr}
'''
    with tempfile.TemporaryDirectory(prefix="a68_t_") as td:
        mp = Path(td) / "a68_mod.py"
        mp.write_text(src, encoding="utf-8")

        # Static analyze check (zero execution)
        rep = analyze_module_for_dx(src, filename=str(mp))
        assert rep["executed_user_code"] is False
        assert rep["eligible_count"] == 8

        # Build + explain check
        subprocess.check_call([HL_BIN, "build", str(mp), "--no-verify"], cwd=str(REPO), stdout=subprocess.DEVNULL)
        pe = subprocess.run([HL_BIN, "explain", "--json", str(mp)], cwd=str(REPO), capture_output=True, text=True, check=True)
        modes_by = {f["name"]: set(f.get("modes", [])) for f in json.loads(pe.stdout).get("functions", [])}
        assert "a68-gen-grouped-agg" in modes_by["g_c43_vbias"]
        assert "a68-gen-grouped-agg" in modes_by["g_c43_sbias_empty"]
        assert "a68-gen-grouped-agg" in modes_by["g_c43_zip_in"]
        assert "a68-tuple-list-ret" in modes_by["g_part"]
        assert "a68-tuple-list-ret" in modes_by["g_dict_tot"]
        assert "a68-cond-dict-comp" in modes_by["g_cond_dcomp"]

        sys.path.insert(0, td)
        try:
            import a68_mod as m
            # C08 scalar + type-switch + kwarg guard parity
            assert m.g_c08(1.0, 9.0, 0.25) == 3.0 and m.g_c08._last_backend == "native"
            assert m.g_c08(1, 9, 0.25) == m.g_c08._original(1, 9, 0.25)
            assert m.g_c08(a=1.0, b=9.0, t=0.25) == 3.0
            assert m.g_c08(1.0, 9.0, 0.25) == 3.0 and m.g_c08._last_backend == "native"

            # C09 ILP4 parity across empty, zero, neg, >2^30, >2^64, bool, overflow
            for xs, thr in [([], 0), ([0, 0, 0, 0], -1), ([-5, 5, 0, -1, 1], 0), ([1 << 31, -2, 3, 4, 5], 0), ([1, 2, 3, 1 << 65, 5], 0), ([True, 2, 3, 4], 0)]:
                assert m.g_c09(xs, thr) == m.g_c09._original(xs, thr)
            xs_ok = [(i * 19 + 7) % 103 - 51 for i in range(400)]
            assert m.g_c09(xs_ok, 0) == m.g_c09._original(xs_ok, 0) and m.g_c09._last_backend == "native"

            # Generalized C43 + tuple collections + dict comp + insertion order + fallback
            ks = [i % 13 - 3 for i in range(250)]
            vs = [i * 7 - 400 for i in range(250)]
            for fn, args in [
                (m.g_c43_vbias, (ks, vs)),
                (m.g_c43_sbias_empty, (ks, vs)),
                (m.g_c43_sbias_empty, ([], [])),
                (m.g_c43_zip_in, (ks, vs, 0)),
                (m.g_c43_single_kfilt, (ks, vs)),
                (m.g_part, (xs_ok, 0)),
                (m.g_dict_tot, (ks, vs, 0)),
                (m.g_cond_dcomp, (ks, vs, 0)),
            ]:
                got = fn(*args)
                exp = fn._original(*args)
                assert got == exp, f"{fn.__name__}: {got} != {exp}"
                assert fn._last_backend == "native", f"{fn.__name__}: {fn._last_backend}"
            # Dict insertion order check
            gc, gs = m.g_c43_vbias(ks, vs)
            ec, es = m.g_c43_vbias._original(ks, vs)
            assert list(gc.items()) == list(ec.items()) and list(gs.items()) == list(es.items())
            # Overflow fallback parity on C43 sum bias
            assert m.g_c43_sbias_empty([1, 1], [1 << 62, 1 << 62]) == m.g_c43_sbias_empty._original([1, 1], [1 << 62, 1 << 62])
            # Wrong element type fallback
            assert m.g_part([1.5, 2.0], 2) == m.g_part._original([1.5, 2.0], 2)
        finally:
            sys.path.remove(td)
            sys.modules.pop("a68_mod", None)


def test_alpha68_subtract_dict_update_not_miscompiled_as_add() -> None:
    """Negative control: d[k] = d.get(k, 0) - v must NOT be matched as C43 addition."""
    from hotloop._opt_analysis import detect_a67_grouped_agg_fusion
    import ast
    bad = '''
def neg_sub(ks: list[int], vs: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; s = {}
    for i in range(len(ks)):
        k = ks[i]; v = vs[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) - v
    return (c, s)
'''
    fn = ast.parse(bad).body[0]
    assert isinstance(fn, ast.FunctionDef)
    assert detect_a67_grouped_agg_fusion(fn) is None


def test_alpha68_incremental_auto_precompile_and_optout() -> None:
    src = '''from hotloop import hotloop

def helper(x: int) -> int:
    return x * 2 + 1

@hotloop(force_native=True)
def f_a(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += i * 3
    return s

@hotloop(force_native=True)
def f_b(xs: list[int]) -> int:
    return sum(helper(x) for x in xs)
'''
    with tempfile.TemporaryDirectory(prefix="a68_inc_") as td:
        mp = Path(td) / "inc_mod.py"
        mp.write_text(src, encoding="utf-8")
        r1 = build_incremental(str(mp), auto_precompile=True)
        assert r1["success"], r1
        assert "f_a" in r1["rebuilt"] and "f_b" in r1["rebuilt"]
        assert "mojoc_prep_ms" in r1 and "transpile_ms_total" in r1
        assert len(r1["used_mojoc_shards"]) >= 1, r1

        r2 = build_incremental(str(mp), auto_precompile=True)
        assert r2["success"] and not r2["rebuilt"] and set(r2["reused"]) == {"f_a", "f_b"}
