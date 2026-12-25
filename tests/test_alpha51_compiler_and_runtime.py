"""Alpha.51 compiler engineering tests:
- Phase G: _tree_shake_native_block reachability DCE (incl. overloads, string roots, @export, triple quotes)
- Phase C: utf8_bs node-id cache isolation across cloned ASTs (pdf_cleaner _bs_find_first_lane)
- Phase D: analyze_sliding_window_int_sum with len(immutable_seq) in loop bounds + negative controls
- Phase E/F/I: explain deduplication & real unfamiliar holdouts
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hotloop.ast_transpiler import _tree_shake_native_block, transpile_python_to_mojo


def test_tree_shake_native_block_reachability_and_overloads():
    native = '''
def _dead_leaf() -> Int:
    return 1

def _dead_caller() -> Int:
    return _dead_leaf()

def _live_helper() -> Int:
    return 2

def _ovl(x: Int) -> Int:
    return x + 1

def _ovl(x: Float64) -> Float64:
    return x + 1.0

def _str_ref() -> Int:
    return 42

@export
def _exported_hook() -> Int:
    return 7

def _has_triple() -> String:
    var s = """
def _inner_fake() -> Int:
    return 999
"""
    return s

def _live_entry() -> Int:
    return _live_helper() + _ovl(1)
'''
    roots = 'def _pywrap_f(): _live_entry(); _has_triple(); return "_str_ref"'
    pruned = _tree_shake_native_block(native, roots)
    # Live + transitive + overloads + string-literal root + @export + triple-quote kept
    assert "def _live_entry(" in pruned
    assert "def _live_helper(" in pruned
    assert "def _ovl(x: Int)" in pruned
    assert "def _ovl(x: Float64)" in pruned
    assert "def _str_ref(" in pruned
    assert "def _exported_hook(" in pruned
    assert "def _has_triple(" in pruned
    # Dead defs pruned
    assert "def _dead_caller(" not in pruned
    assert "def _dead_leaf(" not in pruned
    # Triple-quoted body inside reachable `_has_triple` was NOT falsely split
    assert 'var s = """\ndef _inner_fake() -> Int:\n    return 999\n"""' in pruned


def test_tree_shake_preserves_pdf_cleaner_simd_in_return_origin():
    pdf_src = (Path(__file__).resolve().parent.parent / "examples" / "pdf_cleaner" / "original.py").read_text(encoding="utf-8")
    mojo = transpile_python_to_mojo(pdf_src, "a51_pdf_simd_check")
    assert "def _native_clean_pdf_text(" not in mojo
    idx = mojo.find("def _native_return_origin_clean_pdf_text(")
    assert idx >= 0
    nxt = mojo.find("\ndef ", idx + 10)
    body = mojo[idx : nxt if nxt > 0 else len(mojo)]
    assert "_bs_find_first_lane(" in body


def test_sliding_window_len_immutable_seq_ir_and_parity(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def sw_len_plus_one(xs: list[int], k: int, thr: int) -> int:
    total = 0
    for i in range(len(xs) - k + 1):
        s = 0
        for j in range(i, i + k):
            s += xs[j]
        if s > thr:
            total += s
    return total

@hotloop(force_native=True)
def sw_len_minus_k(xs: list[int], k: int) -> int:
    best = 0
    for i in range(len(xs) - k):
        s = 0
        for j in range(i, i + k):
            s += xs[j]
        if s > best:
            best = s
    return best

@hotloop(force_native=True)
def sw_neg_mutated(xs: list[int], k: int) -> int:
    total = 0
    for i in range(len(xs) - k + 1):
        s = 0
        for j in range(i, i + k):
            s += xs[j]
        if i == 0 and len(xs) > 0:
            xs[0] = xs[0] + 1
        total += s
    return total
'''
    mojo = transpile_python_to_mojo(src, "a51_sw_len")
    # Positive IR checks (on _native_return_origin_ or _native_)
    for fn in ("sw_len_plus_one", "sw_len_minus_k"):
        i = mojo.find(f"def _native_{fn}(")
        if i < 0:
            i = mojo.find(f"def _native_return_origin_{fn}(")
        assert i >= 0, f"missing {fn}"
        nxt = mojo.find("\ndef ", i + 10)
        body = mojo[i : nxt if nxt > 0 else len(mojo)]
        assert "_sw_acc_" in body, f"expected sliding window on {fn}"
    # Negative control: mutated list must NOT trigger sliding window
    i_neg = mojo.find("def _native_sw_neg_mutated(")
    if i_neg < 0:
        i_neg = mojo.find("def _native_return_origin_sw_neg_mutated(")
    if i_neg >= 0:
        nxt = mojo.find("\ndef ", i_neg + 10)
        assert "_sw_acc_" not in mojo[i_neg : nxt if nxt > 0 else len(mojo)]

    # Compile and verify runtime differential parity across edge cases
    p = tmp_path / "sw_len_mod.py"
    p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    spec = importlib.util.spec_from_file_location("a51_sw_len_mod", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a51_sw_len_mod"] = mod
    spec.loader.exec_module(mod)

    for xs in (
        [],
        [5],
        [-3, -1, 0, 2, 4, -5, 10],
        [(i * 7 - 13) % 29 - 14 for i in range(60)],
    ):
        for k in (-2, 0, 1, 7, 8, 9, 15, len(xs), len(xs) + 3):
            for thr in (-100, 0, 10):
                assert mod.sw_len_plus_one(xs, k, thr) == mod.sw_len_plus_one._original(xs, k, thr)
            assert mod.sw_len_minus_k(xs, k) == mod.sw_len_minus_k._original(xs, k)
    # Overflow fallback parity
    big = [10**18] * 12
    assert mod.sw_len_plus_one(big, 10, 0) == mod.sw_len_plus_one._original(big, 10, 0)


def test_explain_dedup_kw_mangling(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop
def kw_mangle_fn(var: int, ref: int) -> int:
    return var + ref
'''
    p = tmp_path / "kw_exp.py"
    p.write_text(src, encoding="utf-8")
    out = subprocess.check_output(
        [sys.executable, "-m", "hotloop.cli", "explain", str(p), "--json"],
        text=True,
    )
    data = json.loads(out)
    modes = data["functions"][0]["modes"]
    assert modes.count("mojo-keyword-mangled") == 1, modes
