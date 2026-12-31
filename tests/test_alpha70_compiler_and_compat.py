# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.70 compiler, c09 zero-safe SIMD4, Quant LICM reversion, and CLI/DX tests."""
from __future__ import annotations

import ast
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

from hotloop._opt_analysis import (
    analyze_module_for_dx,
    detect_a67_grouped_agg_fusion,
    detect_a70_cond_dict_comp_ext,
    detect_a70_str_float_grouped_agg,
)
from hotloop.ast_transpiler import transpile_python_to_mojo

REPO = Path(__file__).resolve().parent.parent


def test_alpha70_c09_zero_safe_tag11_and_simd4_semantics() -> None:
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def c09_sq(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def c09_id(xs: list[int], thr: int) -> int:
    return sum([x for x in xs if x >= thr])

@hotloop(force_native=True)
def c09_aff(xs: list[int], thr: int) -> int:
    return sum([-3 * x + 7 for x in xs if x != thr])

@hotloop(force_native=True)
def c09_nofilt(xs: list[int]) -> int:
    return sum([x * x for x in xs])
'''
    mojo = transpile_python_to_mojo(src, mod_name="a70_c09_chk")
    assert "# hotloop:a70_c09_zero_safe_tag11" in mojo
    assert "# hotloop:a70_c09_simd4_i64" in mojo
    assert "<= UInt64(11):" in mojo
    assert "SIMD[DType.int64, 4]" in mojo

    with tempfile.TemporaryDirectory(prefix="a70_c09_") as td:
        fp = Path(td) / "a70_c09_mod.py"
        fp.write_text(src, encoding="utf-8")
        bp = subprocess.run(
            [sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"],
            cwd=str(REPO), capture_output=True, text=True,
        )
        assert bp.returncode == 0, bp.stderr
        sys.path.insert(0, td)
        try:
            import a70_c09_mod as m
            # Zero mixed with + and - in same 4-elem chunk (previously broke at tag<=10!)
            xs_mix = [0, 1, -1, 5, -51, 0, 50, -3] * 50 + [0, 2, -2]
            xs_big = [0, 1073741823, -1073741823, 1, 1073741824, -1073741824, 0, 3]
            xs_empty: list[int] = []
            for xs in (xs_mix, xs_empty, [0, 0, 0, 0], [1, -1, 0]):
                for fn, args in (
                    (m.c09_sq, (xs, 0)),
                    (m.c09_id, (xs, -2)),
                    (m.c09_aff, (xs, 0)),
                    (m.c09_nofilt, (xs,)),
                ):
                    assert fn(*args) == fn._original(*args), (fn.__name__, xs[:8])
                    assert fn._last_backend == "native"
            # Boundary 2^30 and overflow fallback must preserve exact Python arbitrary-precision ints
            assert m.c09_sq(xs_big, -10) == m.c09_sq._original(xs_big, -10)
            assert m.c09_id(xs_big, -10**12) == m.c09_id._original(xs_big, -10**12)
            assert m.c09_aff(xs_big, 99) == m.c09_aff._original(xs_big, 99)
            xs_ovf = [10**20, 0, -5, 10**20]
            assert m.c09_sq(xs_ovf, -1) == m.c09_sq._original(xs_ovf, -1)
            # bool inside list must fall back cleanly to Python semantics
            xs_bool = [0, True, -1, 2]
            assert m.c09_sq(xs_bool, 0) == m.c09_sq._original(xs_bool, 0)
            assert m.c09_sq._last_backend == "python_fallback_semantics"
        finally:
            sys.path.remove(td)
            sys.modules.pop("a70_c09_mod", None)


def test_alpha70_quant_licm_disabled_and_u68_31_preserved() -> None:
    qsrc = (REPO / "examples/quant_backtest/original.py").read_text(encoding="utf-8")
    qmojo = transpile_python_to_mojo(qsrc, mod_name="a70_qchk")
    assert "# hotloop:a69_inv_scaled_thr:" not in qmojo
    assert "# hotloop:a69_bool_licm" not in qmojo

    # Preserve Alpha.68 negative control u68_31 (dict[int,int] subtraction rejected)
    bad_int_sub = '''
def u68_31_neg(ks: list[int], vs: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    c = {}; s = {}
    for i in range(len(ks)):
        k = ks[i]; v = vs[i]
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) - v
    return (c, s)
'''
    fn = ast.parse(bad_int_sub).body[0]
    assert isinstance(fn, ast.FunctionDef)
    assert detect_a67_grouped_agg_fusion(fn) is None
    assert detect_a70_str_float_grouped_agg(fn) is None
    assert detect_a70_cond_dict_comp_ext(fn) is None


def test_alpha70_str_float_gagg_and_cond_dict_comp_ext() -> None:
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def sfga_all(ks: list[str], vs: list[float], thr: float) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    if not ks:
        return ({}, {}, {})
    pos = {}; neg = {}; mx = {}
    for k, v in zip(ks, vs):
        if v >= thr:
            pos[k] = pos.get(k, 0.0) + v
            neg[k] = neg.get(k, 0.0) - v
            if k not in mx or v > mx[k]:
                mx[k] = v
    return (pos, neg, mx)

@hotloop(force_native=True)
def dcomp_if(ks: list[int], vs: list[float], thr: float) -> dict[int, float]:
    return {k: v * 2.0 + 0.5 for k, v in zip(ks, vs) if v >= thr}

@hotloop(force_native=True)
def dcomp_si(ks: list[str], vs: list[int], lim: int) -> dict[str, int]:
    return {k: v * 3 - 1 for k, v in zip(ks, vs) if v > lim}

@hotloop(force_native=True)
def dcomp_sf(ks: list[str], vs: list[float]) -> dict[str, float]:
    return {k: v - 1.25 for k, v in zip(ks, vs) if v != 0.0}
'''
    dx = analyze_module_for_dx(src, filename="a70_passes.py")
    pids = {f["name"]: {c["pass_id"] for c in f["selected_optimizations"]} for f in dx["functions"]}
    assert "A70_STR_FLT_GAGG" in pids["sfga_all"]
    assert "A70_CDICT_EXT" in pids["dcomp_if"]
    assert "A70_CDICT_EXT" in pids["dcomp_si"]
    assert "A70_CDICT_EXT" in pids["dcomp_sf"]

    with tempfile.TemporaryDirectory(prefix="a70_p_") as td:
        fp = Path(td) / "a70_pmod.py"
        fp.write_text(src, encoding="utf-8")
        bp = subprocess.run(
            [sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"],
            cwd=str(REPO), capture_output=True, text=True,
        )
        assert bp.returncode == 0, bp.stderr
        sys.path.insert(0, td)
        try:
            import a70_pmod as m
            sk = ["a", "café", "b", "a", "日本語", "café", "b"]
            ik = [1, 2, -3, 1, 5, 2, 0]
            vf = [-0.0, 1.5, -2.5, 4.0, 0.0, 3.25, 1.0]
            vi = [10, -3, 7, 2, 5, 0, -4]

            assert m.sfga_all(sk, vf, 0.0) == m.sfga_all._original(sk, vf, 0.0)
            assert m.sfga_all([], [], 0.0) == ({}, {}, {})
            assert m.sfga_all._last_backend == "native"
            # Non-float element fallback + clean error path
            assert m.sfga_all(["a"], [1], 0.0) == m.sfga_all._original(["a"], [1], 0.0)
            assert m.sfga_all._last_backend == "python_fallback_semantics"

            assert m.dcomp_if(ik, vf, 0.0) == m.dcomp_if._original(ik, vf, 0.0)
            assert m.dcomp_if._last_backend == "native"
            assert m.dcomp_si(sk, vi, 0) == m.dcomp_si._original(sk, vi, 0)
            assert m.dcomp_si._last_backend == "native"
            # Overflow fallback on str->int dict comp
            assert m.dcomp_si(["x"], [10**20], 0) == m.dcomp_si._original(["x"], [10**20], 0)
            assert m.dcomp_si._last_backend == "python_fallback_overflow"
            # Shorter second list zip parity
            assert m.dcomp_sf(sk, vf[:3]) == m.dcomp_sf._original(sk, vf[:3])
            assert m.dcomp_sf._last_backend == "native"
            # Signed zero sanity
            assert math.copysign(1.0, m.dcomp_if([7], [-0.0], -1.0)[7]) == 1.0
        finally:
            sys.path.remove(td)
            sys.modules.pop("a70_pmod", None)


def test_alpha70_cli_doctor_eval_explain_updates() -> None:
    pd = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "doctor", "--json"],
        cwd=str(REPO), capture_output=True, text=True,
    )
    assert pd.returncode == 0, pd.stderr
    assert "Alpha.35" not in pd.stdout
    doc = json.loads(pd.stdout)
    sc = doc["storage_and_cache"]
    assert "root_free_gb" in sc and "hotloop_cache_mb" in sc and "rt_mojoc_entries" in sc

    with tempfile.TemporaryDirectory(prefix="a70_dx_") as td:
        fp = Path(td) / "dx_mod.py"
        fp.write_text(
            '''from hotloop import hotloop
@hotloop
def f_c09(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])
@hotloop
def f_sfga(ks: list[str], vs: list[float]) -> dict[str, float]:
    d = {}
    for k, v in zip(ks, vs):
        d[k] = d.get(k, 0.0) + v
    return d
@hotloop
def f_dc(ks: list[str], vs: list[int]) -> dict[str, int]:
    return {k: v + 1 for k, v in zip(ks, vs) if v > 0}
''',
            encoding="utf-8",
        )
        pe = subprocess.run(
            [sys.executable, "-m", "hotloop.cli", "eval", "--json", str(fp)],
            cwd=str(REPO), capture_output=True, text=True,
        )
        assert pe.returncode == 0, pe.stderr
        ev = json.loads(pe.stdout)
        assert "storage_and_cache" in ev["environment"]

        px = subprocess.run(
            [sys.executable, "-m", "hotloop.cli", "explain", "--json", str(fp)],
            cwd=str(REPO), capture_output=True, text=True,
        )
        assert px.returncode == 0, px.stderr
        ex = json.loads(px.stdout)
        by_fn = {f["name"]: set(f.get("modes", [])) for f in ex["functions"]}
        assert {"a70-c09-tag11", "a70-c09-simd4-i64"}.issubset(by_fn["f_c09"])
        assert "a70-str-float-gagg" in by_fn["f_sfga"]
        assert "a70-str-cond-dcomp" in by_fn["f_dc"]
