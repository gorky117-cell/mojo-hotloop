# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.33 compiler efficiency, Unicode witness/SIMD scan, listcomp reserve, and Phase G features."""

from __future__ import annotations

import ast
import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path

from hotloop.ast_transpiler import _clone_ast, transpile_python_to_mojo
from hotloop.backends.mojo import MojoBackend


ALPHA33_SRC = """
from hotloop import hotloop

@hotloop
def lc_reserve_zip_sum(xs: list[int], ys: list[int]) -> int:
    prods = [a * 3 + b for a, b in zip(xs, ys)]
    total = 0
    for v in prods:
        total += v
    return total

@hotloop
def lc_reserve_range(n: int) -> list[int]:
    return [i * i - 1 for i in range(n)]

@hotloop
def dict_gen_and_fromkeys_eval_once(keys: list[str], xs: list[int], flag: int) -> int:
    seeds = [11]
    d_fk = dict.fromkeys(keys, seeds.pop() if flag > 0 else 1)
    d_gen = dict((k, i + 1) for i, k in enumerate(keys))
    d_lc = dict([(k, x * 2) for k, x in zip(keys, xs) if x > 0])
    d_empty = dict.fromkeys(keys[:0], seeds.pop() if len(seeds) > 0 else 7)
    acc = len(d_empty) + len(seeds)
    for k in d_fk:
        acc += d_fk[k]
    for v in d_gen.values():
        acc += v
    for v in d_lc.values():
        acc += v
    return acc

@hotloop
def sorted_dict_views(xs: list[int], vals: list[float], keys: list[str]) -> int:
    d_iv = dict(zip(keys, xs))
    d_fv = dict(zip(keys, vals))
    sk_asc = sorted(d_iv)
    sk_desc = sorted(d_iv.keys(), reverse=True)
    sv_asc = sorted(d_fv.values())
    sv_key = sorted(d_iv.values(), key=abs, reverse=True)
    score = len(sk_asc) + len(sk_desc)
    if len(sv_asc) > 0 and sv_asc[0] <= sv_asc[-1]:
        score += 10
    if len(sv_key) > 0:
        score += abs(sv_key[0])
    return score

@hotloop
def dict_values_membership(keys: list[str], xs: list[int], fs: list[float], needle_f: float, needle_s: str, check_nan: bool) -> int:
    di = dict(zip(keys, xs))
    df = dict(zip(keys, fs))
    ds = dict.fromkeys(keys, needle_s)
    db = dict((k, (x % 2 == 0)) for k, x in zip(keys, xs))
    bits = 0
    if 42 in di.values():
        bits += 1
    if 42.0 in di.values():
        bits += 2
    if needle_f in df.values():
        bits += 4
    if -0.0 in df.values():
        bits += 8
    if True in db.values():
        bits += 16
    if 1 in db.values():
        bits += 32
    if needle_s in ds.values():
        bits += 64
    if check_nan and float("nan") in df.values():
        bits += 128
    return bits

@hotloop
def backward_delim_uptr(text: str, start: int, lb: int) -> int:
    boundary: int = -1
    idx: int = start
    while idx > lb:
        ch: str = text[idx]
        if ch == "," or ch == "|":
            boundary = idx
            break
        idx -= 1
    return boundary

@hotloop
def overlapping_slices_u4(text: str, width: int, step: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    pos: int = 0
    while pos < n:
        end = pos + width
        if end > n:
            end = n
        out.append(text[pos:end])
        pos += step
    return out
"""

ALPHA33_NEG_SRC = """
from hotloop import hotloop

@hotloop
def ok_anchor(x: int) -> int:
    return x + 1

@hotloop
def fk_unordered_set_neg(xs: list[int]) -> int:
    s = {x for x in xs}
    d = dict.fromkeys(s, 1)
    return len(d)

@hotloop
def fk_single_arg_none_neg(keys: list[str]) -> int:
    d = dict.fromkeys(keys)
    return len(d)

@hotloop
def dict_values_large_int_float_neg(keys: list[str], fs: list[float], big_i: int) -> bool:
    df = dict(zip(keys, fs))
    return big_i in df.values()
"""


def _load_mod(path: Path, name: str):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


def test_alpha33_ast_clone_and_cache_isolation():
    src = """
def f1(a: int) -> int:
    return a + 1
def f2(a: int) -> int:
    return a + 2
"""
    tree = ast.parse(src)
    c1 = _clone_ast(tree)
    c2 = _clone_ast(tree)
    assert ast.dump(c1) == ast.dump(tree)
    assert c1 is not tree and c1 is not c2
    # Mutating c1 must not mutate tree or c2
    c1.body[0].body[0].value.right.value = 99  # type: ignore[attr-defined]
    assert ast.dump(c2) == ast.dump(tree)

    src_mod = "from hotloop import hotloop\n@hotloop\ndef f1(a: int) -> int:\n    return a + 1\n@hotloop\ndef f2(a: int) -> int:\n    return a + 2\n"
    mojo_out = transpile_python_to_mojo(src_mod, mod_name="alpha33_cache_test")
    assert "_native_f1(" in mojo_out and "_native_f2(" in mojo_out


def test_alpha33_compiler_efficiency_and_phase_g(tmp_path):
    p = tmp_path / "alpha33_features.py"
    p.write_text(ALPHA33_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag

    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    assert ".reserve(" in mojo_src
    assert "_py_dict_keys_to_list" in mojo_src
    assert "_py_dict_values_to_list" in mojo_src
    assert "_py_dict_contains_val_" in mojo_src
    assert "_bw_find_last_lane32" in mojo_src

    m = _load_mod(p, "alpha33_features_mod")
    try:
        m.lc_reserve_zip_sum._force_native = True
        try:
            for xs, ys in [([], []), ([1, 2, 3], [4, 5]), (list(range(200)), list(range(10, 210)))]:
                assert m.lc_reserve_zip_sum(xs, ys) == m.lc_reserve_zip_sum._original(xs, ys)
                assert m.lc_reserve_zip_sum._last_backend == "native"
        finally:
            m.lc_reserve_zip_sum._force_native = False
        for n in (-3, 0, 1, 64, 512):
            assert m.lc_reserve_range(n) == m.lc_reserve_range._original(n)
            assert m.lc_reserve_range._last_backend == "native"

        m.dict_gen_and_fromkeys_eval_once._force_native = True
        try:
            for keys, xs, flag in [([], [], 0), (["a", "b", "a", "c"], [1, -2, 3, 4], 1)]:
                assert m.dict_gen_and_fromkeys_eval_once(keys, xs, flag) == m.dict_gen_and_fromkeys_eval_once._original(keys, xs, flag)
                assert m.dict_gen_and_fromkeys_eval_once._last_backend == "native"
        finally:
            m.dict_gen_and_fromkeys_eval_once._force_native = False

        m.sorted_dict_views._force_native = True
        try:
            for xs, fs, ks in [
                ([3, -10, 2], [1.5, -0.0, 2.5], ["z", "a", "m"]),
                ([], [], []),
            ]:
                assert m.sorted_dict_views(xs, fs, ks) == m.sorted_dict_views._original(xs, fs, ks)
                assert m.sorted_dict_views._last_backend == "native"
            # NaN fallback
            assert m.sorted_dict_views([1, 2], [float("nan"), 1.0], ["a", "b"]) == m.sorted_dict_views._original([1, 2], [float("nan"), 1.0], ["a", "b"])
            assert "fallback" in m.sorted_dict_views._last_backend
        finally:
            m.sorted_dict_views._force_native = False

        m.dict_values_membership._force_native = True
        try:
            ks = ["a", "b", "c"]
            assert m.dict_values_membership(ks, [1, 42, 3], [0.0, 2.5, -1.0], 2.5, "hit", False) == m.dict_values_membership._original(ks, [1, 42, 3], [0.0, 2.5, -1.0], 2.5, "hit", False)
            assert m.dict_values_membership._last_backend == "native"
            # Distinct NaN is NOT in d.values() unless same object -> falls back cleanly
            res_nan = m.dict_values_membership(["a"], [1], [float("nan")], 1.0, "x", True)
            ref_nan = m.dict_values_membership._original(["a"], [1], [float("nan")], 1.0, "x", True)
            assert res_nan == ref_nan
            assert "fallback" in m.dict_values_membership._last_backend
        finally:
            m.dict_values_membership._force_native = False

        for txt, st, lb in [
            ("alpha," + "x" * 70 + "|tail", 79, 2),
            (("क" * 30) + "," + ("ख" * 20), 50, 0),
            (("🚀" * 20) + "|" + ("🧠" * 10), 30, 0),
        ]:
            assert m.backward_delim_uptr(txt, st, lb) == m.backward_delim_uptr._original(txt, st, lb)
            assert m.backward_delim_uptr._last_backend == "native"

        # Overlapping slice witness tests across UCS-1, UCS-2, UCS-4 (plus AVX2 disabled)
        for u_txt in [
            ("hello world " * 40 + "\u00e9 " * 10),
            ("\u2022item " * 80),
            ("\U0001f680 chunk " * 10 + "ascii padding " * 20 + "\U0001f9e0 " * 5) * 4,
        ]:
            assert m.overlapping_slices_u4(u_txt, 180, 120) == m.overlapping_slices_u4._original(u_txt, 180, 120)
            assert m.overlapping_slices_u4._last_backend == "native"

        # Non-AVX2 parity check for overlapping_slices_u4 + Phase G functions
        sub_code = (
            f"import sys, hotloop._fast_dispatch as fd\n"
            f"sys.path.insert(0, {str(tmp_path)!r})\n"
            f"import alpha33_features as m\n"
            f"_, env_off, slots = fd.avx2_status()\n"
            f"assert env_off == 1 and slots == 0\n"
            f"t4 = ('🚀 chunk ' * 10 + 'ascii padding ' * 20 + '🧠 ' * 5) * 3\n"
            f"assert m.overlapping_slices_u4(t4, 180, 120) == m.overlapping_slices_u4._original(t4, 180, 120)\n"
            f"assert m.overlapping_slices_u4._last_backend == 'native'\n"
            f"m.dict_gen_and_fromkeys_eval_once._force_native = True\n"
            f"assert m.dict_gen_and_fromkeys_eval_once(['x', 'y'], [3, 4], 1) == m.dict_gen_and_fromkeys_eval_once._original(['x', 'y'], [3, 4], 1)\n"
            f"assert m.dict_gen_and_fromkeys_eval_once._last_backend == 'native'\n"
        )
        env = os.environ.copy()
        env["HOTLOOP_NO_AVX2"] = "1"
        r = subprocess.run([sys.executable, "-c", sub_code], env=env, capture_output=True, text=True)
        assert r.returncode == 0, f"NO_AVX2 parity failed:\n{r.stdout}\n{r.stderr}"
    finally:
        sys.modules.pop("alpha33_features_mod", None)
        sys.modules.pop("alpha33_features", None)


def test_alpha33_negative_controls(tmp_path):
    for fn_src in [
        "from hotloop import hotloop\n@hotloop\ndef fk_unordered_set_neg(xs: list[int]) -> int:\n    s = {x for x in xs}\n    d = dict.fromkeys(s, 1)\n    return len(d)\n",
        "from hotloop import hotloop\n@hotloop\ndef fk_single_arg_none_neg(keys: list[str]) -> int:\n    d = dict.fromkeys(keys)\n    return len(d)\n",
    ]:
        try:
            transpile_python_to_mojo(fn_src, "neg_chk")
            raise AssertionError("Expected AST rejection for invalid dict.fromkeys pattern")
        except Exception:
            pass
    p = tmp_path / "alpha33_neg.py"
    p.write_text(ALPHA33_NEG_SRC, encoding="utf-8")
    m = _load_mod(p, "alpha33_neg_mod")
    try:
        assert m.fk_unordered_set_neg([3, 1, 2]) == 3
        assert m.fk_unordered_set_neg._last_backend != "native"
        assert m.fk_single_arg_none_neg(["a", "b"]) == 2
        assert m.fk_single_arg_none_neg._last_backend != "native"
        # Precision > 2**53 fallback
        big = (1 << 53) + 1
        assert m.dict_values_large_int_float_neg(["a"], [float(1 << 53)], big) is False
        assert m.dict_values_large_int_float_neg._last_backend != "native"
    finally:
        sys.modules.pop("alpha33_neg_mod", None)


MIXED_PTR_UPTR_SRC = """from hotloop import hotloop

@hotloop
def mixed_list_and_uptr_scan(keys: list[str], xs: list[int], fs: list[float], text: str, n_lc: int) -> int:
    d = dict.fromkeys(keys, 0)
    dg = dict((keys[i], xs[i]) for i in range(len(keys)))
    dl = dict([(keys[i], fs[i]) for i in range(len(keys))])
    sd = sorted(d)
    lc = [x * 2 + 1 for x in range(n_lc)]
    idx = len(text) - 1
    hit = -1
    while idx >= 0:
        ch = text[idx]
        if ch == "," or ch == "|":
            hit = idx
            break
        idx -= 1
    return len(sd) + len(dg) + (1 if 2.0 in dl.values() else 0) + (lc[len(lc) - 1] if len(lc) > 0 else 0) + hit
"""


def test_alpha33_mixed_list_and_unicode_ptr_wrapper(tmp_path):
    mojo_out = transpile_python_to_mojo(MIXED_PTR_UPTR_SRC, mod_name="mixed_ptr_uptr_chk")
    assert "var text = _input3._obj_ptr" in mojo_out
    p = tmp_path / "mixed_ptr_uptr.py"
    p.write_text(MIXED_PTR_UPTR_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag
    m = _load_mod(p, "mixed_ptr_uptr_mod")
    try:
        m.mixed_list_and_uptr_scan._force_native = True
        ks = ["k0", "k1", "k2", "k3"]
        xs = [1, 2, 3, 4]
        fs = [1.0, 2.0, 3.0, 4.0]
        for txt in [
            "alpha," + "x" * 70 + "|tail",
            ("क" * 20) + "," + ("ख" * 20),
            ("🚀" * 10) + "|" + ("🧠" * 10),
        ]:
            assert m.mixed_list_and_uptr_scan(ks, xs, fs, txt, 64) == m.mixed_list_and_uptr_scan._original(ks, xs, fs, txt, 64)
            assert m.mixed_list_and_uptr_scan._last_backend == "native"
        # Also verify non-AVX2 subprocess parity
        sub_code = (
            f"import sys, hotloop._fast_dispatch as fd\n"
            f"sys.path.insert(0, {str(tmp_path)!r})\n"
            f"import mixed_ptr_uptr as m\n"
            f"_, env_off, slots = fd.avx2_status()\n"
            f"assert env_off == 1 and slots == 0\n"
            f"m.mixed_list_and_uptr_scan._force_native = True\n"
            f"ks = ['k0', 'k1', 'k2', 'k3']\n"
            f"xs = [1, 2, 3, 4]\n"
            f"fs = [1.0, 2.0, 3.0, 4.0]\n"
            f"txt = ('🚀' * 10) + '|' + ('🧠' * 10)\n"
            f"assert m.mixed_list_and_uptr_scan(ks, xs, fs, txt, 64) == m.mixed_list_and_uptr_scan._original(ks, xs, fs, txt, 64)\n"
            f"assert m.mixed_list_and_uptr_scan._last_backend == 'native'\n"
        )
        env = os.environ.copy()
        env["HOTLOOP_NO_AVX2"] = "1"
        r = subprocess.run([sys.executable, "-c", sub_code], env=env, capture_output=True, text=True)
        assert r.returncode == 0, f"NO_AVX2 mixed_list_and_uptr_scan failed:\n{r.stdout}\n{r.stderr}"
    finally:
        m.mixed_list_and_uptr_scan._force_native = False
        sys.modules.pop("mixed_ptr_uptr_mod", None)
        sys.modules.pop("mixed_ptr_uptr", None)


AUDIT_HARDENING_SRC = """from hotloop import hotloop

def _helper_cnt(do_fail: bool) -> int:
    if do_fail:
        return 1 // 0
    return 3

@hotloop
def lc_edge_and_oom_safe(n: int, xs: list[int], ys: list[int]) -> int:
    a = [i for i in range(-5)]
    b = [i + 1 for i in range(True)]
    if n < 0:
        bad = [100 // i for i in range(10000000)]
        return len(bad)
    c = [p + q for p, q in zip(xs, ys, strict=True)]
    return len(a) + len(b) + (c[len(c) - 1] if len(c) > 0 else 0)

@hotloop
def bw_delim_boundaries(text: str, start_idx: int, lb: int) -> int:
    idx: int = start_idx
    hit: int = -1
    while idx > lb:
        ch: str = text[idx]
        if ch == "," or ch == "|":
            hit = idx
            break
        idx -= 1
    return hit

@hotloop
def dict_audit_semantics(ks: list[str], vals: list[float], do_fail: bool, search_v: float) -> int:
    fk = dict.fromkeys(["k1", "k2", "k1"][:_helper_cnt(do_fail)], 7)
    d = dict(zip(ks, vals))
    sk = sorted(d)
    sv = sorted(d.values(), reverse=True)
    if len(sv) > 0:
        sv[0] = 999.0
    hit: int = 1 if search_v in d.values() else 0
    return fk["k1"] + len(fk) + len(sk) + hit + len(d)
"""


def test_alpha33_closure_audit_clone_cache_reserve_unicode_dict(tmp_path):
    # 1. _clone_ast non-prim constants (Ellipsis, bytes, complex, tuple) + deterministic output
    t_ell = ast.parse("x = ...\nb = b'abc'\nc = (1, 2j)\n")
    cl = _clone_ast(t_ell)
    assert ast.dump(cl) == ast.dump(t_ell)

    m1 = transpile_python_to_mojo(AUDIT_HARDENING_SRC, mod_name="audit33_det")
    m2 = transpile_python_to_mojo(AUDIT_HARDENING_SRC, mod_name="audit33_det")
    assert m1 == m2
    assert "_lcc" in m1 and "65536" in m1
    assert "16777216" not in m1

    p = tmp_path / "audit33_hardening.py"
    p.write_text(AUDIT_HARDENING_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag
    m = _load_mod(p, "audit33_hardening_mod")
    try:
        # Same-name function cache isolation across AST locations using shared MojoASTTranspiler
        from hotloop.ast_transpiler import MojoASTTranspiler
        from hotloop import _provenance, _return_origin
        src_a = "def dup(x: int) -> int:\n    if x > 0:\n        return x + 1\n    return 0\n"
        src_b = "\n\ndef dup(x: int) -> int:\n    if x > 5:\n        return x + 2\n    return 1\n"
        fn_a = ast.parse(src_a).body[0]
        fn_b = ast.parse(src_b).body[0]
        ro_a = _return_origin.analyze([fn_a], _provenance.Layout(src_a, [fn_a]))
        ro_b = _return_origin.analyze([fn_b], _provenance.Layout(src_b, [fn_b]))
        tr = MojoASTTranspiler("shared_cache_chk", known_funcs={"dup"}, return_origins=ro_a)
        _, _, na = tr.transpile_function_components(fn_a)
        cnt_a = len(tr._fn_analysis_cache)
        tr.return_origins = ro_b
        _, _, nb = tr.transpile_function_components(fn_b)
        assert "_checked_add(x, 1)" in na and "_checked_add(x, 2)" in nb and len(tr._fn_analysis_cache) > cnt_a

        # 2. listcomp pre-reservation exceptions & range edge cases
        m.lc_edge_and_oom_safe._force_native = True
        assert m.lc_edge_and_oom_safe(0, [1, 2], [3, 4]) == 7
        assert m.lc_edge_and_oom_safe._last_backend == "native"
        try:
            m.lc_edge_and_oom_safe(-1, [1], [1])
            raise AssertionError("Expected ZeroDivisionError")
        except ZeroDivisionError:
            pass
        try:
            m.lc_edge_and_oom_safe(0, [1, 2], [3])
            raise AssertionError("Expected ValueError for zip strict mismatch")
        except ValueError:
            pass

        # 3. Backward Unicode delimiter SIMD exact lengths & boundaries (UCS-1/2/4, neg lb, surrogate)
        for ch_base in ("a", "\u00e9", "\u2022", "\U0001f680"):
            for L in (0, 1, 7, 8, 9, 15, 16, 17, 31, 32, 33, 64):
                if L == 0:
                    s = ""
                    assert m.bw_delim_boundaries(s, -1, -1) == -1
                else:
                    s = ("," if L > 2 else "") + (ch_base * max(0, L - (2 if L > 2 else 0))) + ("|" if L > 2 else ",")[: (1 if L > 2 else 1)]
                    if len(s) > 2:
                        s = ch_base + "," + (ch_base * (len(s) - 2))
                    for lb in (-1, -3, 0):
                        got = m.bw_delim_boundaries(s, len(s) - 1, lb)
                        ref = m.bw_delim_boundaries._original(s, len(s) - 1, lb)
                        assert got == ref, (ch_base, L, lb, got, ref)
        # Lone surrogate in Py_UCS2 unicode_ptr executes natively with exact codepoint index parity
        for s_sur in ("a,\ud800b", "a\ud800,b", "\ud800" * 20 + ",tail"):
            assert m.bw_delim_boundaries(s_sur, len(s_sur) - 1, -1) == m.bw_delim_boundaries._original(s_sur, len(s_sur) - 1, -1)
            assert m.bw_delim_boundaries._last_backend == "native"

        # 4. Dict evaluation order, duplicate keys, aliasing, NaN fallback
        m.dict_audit_semantics._force_native = True
        assert m.dict_audit_semantics(["b", "a", "b"], [1.0, -0.0, 2.0], False, 0.0) == m.dict_audit_semantics._original(["b", "a", "b"], [1.0, -0.0, 2.0], False, 0.0)
        assert m.dict_audit_semantics._last_backend == "native"
        try:
            m.dict_audit_semantics(["a"], [1.0], True, 1.0)
            raise AssertionError("Expected ZeroDivisionError from seq_fk before val_fk")
        except ZeroDivisionError:
            pass
        # NaN triggers clean Python fallback
        res_n = m.dict_audit_semantics(["a", "b"], [float("nan"), 1.0], False, 1.0)
        ref_n = m.dict_audit_semantics._original(["a", "b"], [float("nan"), 1.0], False, 1.0)
        assert res_n == ref_n
        assert "fallback" in m.dict_audit_semantics._last_backend
    finally:
        m.lc_edge_and_oom_safe._force_native = False
        m.dict_audit_semantics._force_native = False
        sys.modules.pop("audit33_hardening_mod", None)
