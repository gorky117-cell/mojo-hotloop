# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.69 compiler, runtime, and developer-evaluation tests."""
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
    detect_a69_float_grouped_agg,
    detect_a69_tuple_float_ret,
    detect_a69_weighted_grouped_int_agg,
)
from hotloop.ast_transpiler import transpile_python_to_mojo

REPO = Path(__file__).resolve().parent.parent
HL_BIN = str(Path(sys.executable).parent / "hotloop")
PY_BIN = sys.executable


def test_alpha69_fc_bx_inlined_on_direct_pylist_reduction() -> None:
    src = '''from hotloop import hotloop

@hotloop
def sum_sq_above(xs: list[int], thr: int) -> int:
    return sum(x * x for x in xs if x > thr)
'''
    mojo = transpile_python_to_mojo(src, mod_name="a69_c09_inline")
    assert "@always_inline\ndef _fc_bx_sum_sq_above(" in mojo
    assert "# hotloop:a69_fc_bx_inline:sum_sq_above" in mojo
    # Verify non-direct boxed helper remains @no_inline
    src_nd = '''from hotloop import hotloop

@hotloop
def list_first_plus(xs: list[int], k: int) -> int:
    return xs[k] if len(xs) > k else 0
'''
    mojo_nd = transpile_python_to_mojo(src_nd, mod_name="a69_nd")
    if "def _fc_bx_list_first_plus(" in mojo_nd:
        assert "@no_inline\ndef _fc_bx_list_first_plus(" in mojo_nd


def test_alpha69_inv_scaled_thr_bool_licm_u32_lcg_bit_exact() -> None:
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def adaptive_trail(n: int, start: float, factor: float, gate: float) -> float:
    peak = start
    price = start
    rng = 12345
    hits = 0
    for _ in range(n):
        rng = (1664525 * rng + 1013904223) & 0xFFFFFFFF
        price = price * (1.0 + ((rng / 4294967296.0) - 0.5) * 0.01)
        if price > peak:
            peak = price
        elif gate > 0.0 and price <= peak * (1.0 - factor):
            hits += 1
            peak = price
    return price + hits * 0.001 + float(rng & 0xFF) * 0.0001
'''
    mojo = transpile_python_to_mojo(src, mod_name="a69_d1_test")
    # Disabled in Alpha.70 after 5-way _fc_ + objdump proof showed speculative vmulsd regressed quant (444.38 vs 391.79 us).
    assert "# hotloop:a69_inv_scaled_thr:" not in mojo
    assert "# hotloop:a69_bool_licm" not in mojo
    assert "# hotloop:a69_u32_lcg:" not in mojo
    with tempfile.TemporaryDirectory(prefix="a69_d1_") as td:
        fp = Path(td) / "a69_d1_mod.py"
        fp.write_text(src, encoding="utf-8")
        bp = subprocess.run([HL_BIN, "build", str(fp), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
        assert bp.returncode == 0, bp.stderr
        sys.path.insert(0, td)
        try:
            import a69_d1_mod as m
            for n, s, f, g in [
                (0, 100.0, 0.05, 1.0),
                (1, 50.0, 0.02, 0.0),
                (5000, 100.0, 0.03, 1.0),
                (5000, 100.0, 0.03, 0.0),
                (500, 100.0, 0.03, float("nan")),
                (500, float("nan"), 0.03, 1.0),
                (500, -0.0, 0.05, 1.0),
            ]:
                got = m.adaptive_trail(n, s, f, g)
                exp = m.adaptive_trail._original(n, s, f, g)
                assert (math.isnan(got) and math.isnan(exp)) or (got == exp), (n, s, f, g, got, exp)
                assert m.adaptive_trail._last_backend == "native"
        finally:
            sys.path.remove(td)
            sys.modules.pop("a69_d1_mod", None)


def test_alpha69_inv_scaled_thr_rejects_augassign_and_int_sub_preserved() -> None:
    # Ensure Alpha.68 negative control remains rejected by detect_a67_grouped_agg_fusion
    bad_int_sub = '''
def neg_sub(ks: list[int], vs: list[int]) -> tuple[dict[int, int], dict[int, int]]:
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
    assert detect_a69_float_grouped_agg(fn) is None
    assert detect_a69_weighted_grouped_int_agg(fn) is None

    # AugAssign on state variable must NOT trigger inv_scaled_thr
    aug_src = '''from hotloop import hotloop

@hotloop
def aug_state(n: int, x: float, scale: float) -> float:
    acc = x
    hits = 0
    for _ in range(n):
        acc += 0.1
        if x <= acc * scale:
            hits += 1
    return float(hits)
'''
    mojo = transpile_python_to_mojo(aug_src, mod_name="a69_aug_chk")
    assert "# hotloop:a69_inv_scaled_thr:" not in mojo


def test_alpha69_float_gagg_weighted_int_and_tuple_float_passes() -> None:
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def fga_ops(ks: list[int], vs: list[float], thr: float) -> tuple[dict[int, float], dict[int, float], dict[int, float]]:
    pos = {}
    neg = {}
    mn = {}
    for k, v in zip(ks, vs):
        if v >= thr:
            pos[k] = pos.get(k, 0.0) + v
            neg[k] = neg.get(k, 0.0) - v
            if k not in mn or v < mn[k]:
                mn[k] = v
    return (pos, neg, mn)

@hotloop(force_native=True)
def wgi_ops(ks: list[int], vs: list[int], w: int) -> tuple[dict[int, int], dict[int, int]]:
    c = {}
    s = {}
    for k, v in zip(ks, vs):
        c[k] = c.get(k, 0) + 1
        s[k] = s.get(k, 0) + w * v
    return (c, s)

@hotloop(force_native=True)
def split_flt(xs: list[float], thr: float) -> tuple[list[float], list[float]]:
    lo = []
    hi = []
    for x in xs:
        if x < thr:
            lo.append(x)
        else:
            hi.append(x)
    return (lo, hi)

@hotloop(force_native=True)
def stats_ssq(xs: list[float]) -> tuple[float, float, float]:
    if not xs:
        return (0.0, 0.0, 0.0)
    mn = xs[0]
    mx = xs[0]
    ssq = 0.0
    for x in xs:
        if x < mn:
            mn = x
        if x > mx:
            mx = x
        ssq += x * x
    return (mn, mx, ssq)
'''
    dx = analyze_module_for_dx(src, filename="a69_g2.py")
    pass_ids = {f["name"]: {c["pass_id"] for c in f["selected_optimizations"]} for f in dx["functions"]}
    assert "A69_FLT_GAGG" in pass_ids["fga_ops"]
    assert "A69_WG_INT" in pass_ids["wgi_ops"]
    assert "A69_TFLT" in pass_ids["split_flt"]
    assert "A69_TFLT" in pass_ids["stats_ssq"]

    with tempfile.TemporaryDirectory(prefix="a69_g2_") as td:
        fp = Path(td) / "a69_g2_mod.py"
        fp.write_text(src, encoding="utf-8")
        bp = subprocess.run([HL_BIN, "build", str(fp), "--no-verify"], cwd=str(REPO), capture_output=True, text=True)
        assert bp.returncode == 0, bp.stderr
        sys.path.insert(0, td)
        try:
            import a69_g2_mod as m
            ks = [0, 2, -3, 0, 2, 5, -3]
            vf = [-0.0, 1.5, -2.5, 4.0, 0.0, 3.25, 1.0]
            vi = [10, -3, 7, 2, 5, 0, -4]
            assert m.fga_ops(ks, vf, 0.0) == m.fga_ops._original(ks, vf, 0.0)
            assert m.fga_ops([], [], 0.0) == ({}, {}, {})
            assert m.fga_ops._last_backend == "native"
            # Exact type fallback on bool/int element inside float list
            assert m.fga_ops([0, 1], [1, 2.0], 0.0) == m.fga_ops._original([0, 1], [1, 2.0], 0.0)
            assert m.fga_ops._last_backend == "python_fallback_semantics"

            assert m.wgi_ops(ks, vi, -4) == m.wgi_ops._original(ks, vi, -4)
            assert m.wgi_ops._last_backend == "native"
            # Int128 overflow fallback safety
            assert m.wgi_ops([1], [10**18], 100) == m.wgi_ops._original([1], [10**18], 100)
            assert m.wgi_ops._last_backend == "python_fallback_overflow"

            # Partition preserves -0.0 sign bit and object identity
            neg_z = -0.0
            lo, hi = m.split_flt([neg_z, 2.0, -1.0], 0.0)
            assert lo == [-1.0] and hi[0] is neg_z and math.copysign(1.0, hi[0]) == -1.0
            assert m.split_flt._last_backend == "native"

            assert m.stats_ssq(vf) == m.stats_ssq._original(vf)
            assert m.stats_ssq([]) == (0.0, 0.0, 0.0)
            assert m.stats_ssq._last_backend == "native"
        finally:
            sys.path.remove(td)
            sys.modules.pop("a69_g2_mod", None)


def test_alpha69_cli_eval_static_no_exec_and_opt_in_run() -> None:
    with tempfile.TemporaryDirectory(prefix="a69_eval_") as td:
        marker = Path(td) / "executed_marker.txt"
        out_json = Path(td) / "eval_report.json"
        fp = Path(td) / "user_eval.py"
        fp.write_text(
            f'''from pathlib import Path
from hotloop import hotloop

Path({str(marker)!r}).write_text("RAN")

@hotloop(force_native=True)
def stats_fn(xs: list[float]) -> tuple[float, float, float]:
    if not xs:
        return (0.0, 0.0, 0.0)
    mn = xs[0]; mx = xs[0]; s = 0.0
    for x in xs:
        if x < mn: mn = x
        if x > mx: mx = x
        s += x
    return (mn, mx, s)

HOTLOOP_EVAL_CASES = {{"stats_fn": [[1.0, -2.5, 3.5, 4.0] * 50]}}
''',
            encoding="utf-8",
        )
        # 1. Default static mode MUST NEVER execute user code!
        ps = subprocess.run([HL_BIN, "eval", "--json", "--output", str(out_json), str(fp)], cwd=str(REPO), capture_output=True, text=True)
        assert ps.returncode == 0, ps.stderr
        assert not marker.exists(), "hotloop eval static mode executed user code!"
        rep_s = json.loads(ps.stdout)
        assert rep_s["schema"] == "hotloop-eval-v1"
        assert rep_s["mode"] == "static_only_not_executed"
        assert "none" in rep_s["telemetry"]
        assert out_json.is_file()
        assert json.loads(out_json.read_text(encoding="utf-8"))["mode"] == "static_only_not_executed"

        # 2. Opt-in --run compiles in tempdir and verifies parity
        pr = subprocess.run([HL_BIN, "eval", "--run", "--iters", "20", "--json", str(fp)], cwd=str(REPO), capture_output=True, text=True)
        assert pr.returncode == 0, pr.stderr
        assert marker.exists(), "opt-in --run should execute user module"
        rep_r = json.loads(pr.stdout)
        assert rep_r["build"]["success"] is True
        rr = rep_r["runtime_results"][0]
        assert rr["executed"] is True and rr["parity_ok"] is True and rr["backend"] == "native"

        # 3. hotloop explain surfaces A69 mode tags
        pe = subprocess.run([HL_BIN, "explain", "--json", str(REPO / "examples/quant_backtest/original.py")], cwd=str(REPO), capture_output=True, text=True)
        assert pe.returncode == 0, pe.stderr
        ex = json.loads(pe.stdout)
        modes = set(ex["functions"][0].get("modes", []))
        assert {"a69-inv-scaled-thr", "a69-bool-licm", "a69-u32-lcg"}.isdisjoint(modes)
