"""Alpha.53 compiler engineering tests:
- Defect #1: _ptr_ mode return-origin tmp var_types propagation & UnsafePointer element type
  (enables early-return / non-C17 dict lookups on pointer-backed `k = keys[i]`).
- Phase F1: analyze_sliding_window_int_count (O(N * K) -> O(N)) Form A & Form B,
  flipped comparators, len(immutable_seq) bounds, edge widths, negative controls,
  and hotloop explain reporting `sliding-window-count-O(N)`.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from hotloop.ast_transpiler import transpile_python_to_mojo


def _fn_body(mojo: str, name: str) -> str:
    i = mojo.find(f"def _native_{name}(")
    if i < 0:
        i = mojo.find(f"def _native_return_origin_{name}(")
    if i < 0:
        return ""
    nxt = mojo.find("\ndef ", i + 10)
    return mojo[i : nxt if nxt >= 0 else len(mojo)]


def test_defect1_ptr_mode_dict_key_from_return_origin_tmp(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def ed_early_return(keys: list[int], vals: list[int], stop: int) -> int:
    d = {}
    for i in range(len(keys)):
        k = keys[i]
        if k in d:
            d[k] += vals[i]
        else:
            d[k] = vals[i]
        if d[k] >= stop:
            return k
    return -1

@hotloop(force_native=True)
def ed_early_return_ann(keys: list[int], vals: list[int], stop: int) -> int:
    d: dict[int, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        if k in d:
            d[k] += vals[i]
        else:
            d[k] = vals[i]
        if d[k] >= stop:
            return k
    return -1
'''
    p = tmp_path / "a53_d1.py"
    p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    spec = importlib.util.spec_from_file_location("a53_d1_mod", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a53_d1_mod"] = mod
    spec.loader.exec_module(mod)

    for keys, vals, stop in [
        ([1, 2, 1, 3], [4, 2, 8, 9], 10),
        ([1, 2, 3], [1, 1, 1], 10),
        ([], [], 1),
    ]:
        assert mod.ed_early_return(keys, vals, stop) == mod.ed_early_return._original(keys, vals, stop)
        assert mod.ed_early_return_ann(keys, vals, stop) == mod.ed_early_return_ann._original(keys, vals, stop)


def test_phase_f1_sliding_window_count_ir_parity_and_explain(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def swc_form_a_gt(xs: list[int], k: int, thr: int) -> int:
    total = 0
    for i in range(len(xs) - k + 1):
        c = 0
        for j in range(i, i + k):
            if xs[j] > thr:
                c += 1
        total += c
    return total

@hotloop(force_native=True)
def swc_form_b_flipped_le(xs: list[int], k: int, thr: int) -> int:
    best = 0
    for i in range(len(xs) - k + 1):
        c = 0
        for j in range(k):
            if thr >= xs[i + j]:
                c = c + 1
        if c > best:
            best = c
    return best

@hotloop(force_native=True)
def swc_eq_nonneg(xs: list[int], k: int, target: int) -> int:
    hits = 0
    for i in range(len(xs) - k):
        c = 0
        for j in range(i, i + k):
            if xs[j] == target:
                c += 1
        if c >= 2:
            hits += 1
    return hits

@hotloop(force_native=True)
def swc_neg_mutated(xs: list[int], k: int, thr: int) -> int:
    total = 0
    for i in range(len(xs) - k + 1):
        c = 0
        for j in range(i, i + k):
            if xs[j] > thr:
                c += 1
        if i == 0 and len(xs) > 0:
            xs[0] = 0
        total += c
    return total

@hotloop(force_native=True)
def swc_neg_leaked_j(xs: list[int], k: int, thr: int) -> int:
    total = 0
    for i in range(len(xs) - k + 1):
        c = 0
        j = 0
        for j in range(i, i + k):
            if xs[j] > thr:
                c += 1
        total += c + j
    return total
'''
    mojo = transpile_python_to_mojo(src, "a53_swc")
    for fn in ("swc_form_a_gt", "swc_form_b_flipped_le", "swc_eq_nonneg"):
        body = _fn_body(mojo, fn)
        assert "var _swc_val" in body, f"expected sliding-window-count-O(N) on {fn}"
    for fn in ("swc_neg_mutated", "swc_neg_leaked_j"):
        body = _fn_body(mojo, fn)
        assert "var _swc_val" not in body, f"negative control {fn} MUST NOT trigger _swc"

    p = tmp_path / "a53_swc_mod.py"
    p.write_text(src, encoding="utf-8")
    # Check hotloop explain reports sliding-window-count-O(N)
    exp_out = subprocess.check_output(
        [sys.executable, "-m", "hotloop.cli", "explain", str(p), "--json"], text=True
    )
    by_fn = {f["name"]: f for f in json.loads(exp_out)["functions"]}
    assert "sliding-window-count-O(N)" in by_fn["swc_form_a_gt"]["modes"]

    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    spec = importlib.util.spec_from_file_location("a53_swc_mod", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a53_swc_mod"] = mod
    spec.loader.exec_module(mod)

    for xs in ([], [5], [-3, 0, 2, 2, 5, -1, 2, 8, 2, 10], [(i * 11 - 7) % 13 - 6 for i in range(45)]):
        for k in (-2, 0, 1, 7, 8, 9, 15, len(xs), len(xs) + 3):
            for thr in (-10, 0, 2, 5):
                assert mod.swc_form_a_gt(xs, k, thr) == mod.swc_form_a_gt._original(xs, k, thr)
                assert mod.swc_form_b_flipped_le(xs, k, thr) == mod.swc_form_b_flipped_le._original(xs, k, thr)
                assert mod.swc_eq_nonneg(xs, k, thr) == mod.swc_eq_nonneg._original(xs, k, thr)
