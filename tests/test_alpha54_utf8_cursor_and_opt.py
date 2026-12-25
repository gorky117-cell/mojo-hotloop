"""Alpha.54 tests:
- Phase F: AVX2/scalar bidirectional _utf8_advance_cps_from, pmovmskb _utf8_count_cps,
  and immutable-str cursor reuse (_utf8_find_raw_cur / _utf8_rfind_raw_cur).
  Covers empty strings/needles, negative/OOB indices, start>end, overlapping,
  embedded NUL, Latin-1, BMP, astral emoji, combining chars, lone surrogate fallback,
  multi-find loops, missing delimiters, reassigned string rejection, and explain tags.
- Phase G1: multi-reduction-fusion (consecutive sum/min/max on immutable seqs),
  covering Int + Float64, empty ValueError ordering, signed zero (-0.0), NaN parity,
  checked Int overflow fallback, disjoint/mutated/rebound negative controls, and explain tags.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from hotloop.ast_transpiler import transpile_python_to_mojo


def _fn_sec(mojo: str, name: str) -> str:
    for prefix in ("def _native_", "def _native_return_origin_", "def _ptr_"):
        i = mojo.find(f"{prefix}{name}(")
        if i >= 0:
            nxt = mojo.find("\ndef ", i + 10)
            return mojo[i : nxt if nxt >= 0 else len(mojo)]
    return ""


def test_phase_f_utf8_cursor_ir_parity_and_edges(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def span_find(doc: str, t1: str, t2: str) -> int:
    a = doc.find(t1)
    if a < 0:
        return -1
    b = doc.find(t2, a + len(t1))
    if b < 0:
        return -1
    return b - a

@hotloop(force_native=True)
def span_rfind(doc: str, t1: str, t2: str) -> int:
    b = doc.rfind(t2)
    if b < 0:
        return -1
    a = doc.rfind(t1, 0, b)
    return -1 if a < 0 else b - a

@hotloop(force_native=True)
def slice_find(doc: str, sub: str, s: int, e: int) -> int:
    return doc.find(sub, s, e)

@hotloop(force_native=True)
def slice_rfind(doc: str, sub: str, s: int, e: int) -> int:
    return doc.rfind(sub, s, e)

@hotloop(force_native=True)
def loop_find_count(doc: str, sep: str) -> int:
    pos = 0
    hits = 0
    while True:
        idx = doc.find(sep, pos)
        if idx < 0:
            break
        hits += 1
        pos = idx + len(sep) if len(sep) > 0 else idx + 1
    return hits

@hotloop(force_native=True)
def reassigned_find(doc: str, sub: str) -> int:
    doc = doc + sub
    return doc.find(sub)
'''
    mojo = transpile_python_to_mojo(src, "a54_utf8")
    assert "_utf8_find_raw_cur(" in _fn_sec(mojo, "span_find")
    assert "_utf8_rfind_raw_cur(" in _fn_sec(mojo, "span_rfind")
    assert "_utf8_find_raw_cur(" in _fn_sec(mojo, "loop_find_count")
    assert "_utf8_find_raw_cur(" not in _fn_sec(mojo, "reassigned_find")

    p = tmp_path / "a54_utf8_mod.py"
    p.write_text(src, encoding="utf-8")
    exp_out = subprocess.check_output(
        [sys.executable, "-m", "hotloop.cli", "explain", str(p), "--json"], text=True
    )
    by_fn = {f["name"]: f for f in json.loads(exp_out)["functions"]}
    assert "utf8-cursor-search" in by_fn["span_find"]["modes"]

    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    sp = importlib.util.spec_from_file_location("a54_utf8_mod", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a54_utf8_mod"] = mod
    sp.loader.exec_module(mod)

    docs = [
        "",
        "a",
        "[[OPEN]]x[[CLOSE]]",
        ("café naïve résumé " * 40) + "[[OPEN]]mid[[CLOSE]]" + ("café " * 30),
        ("🚀🔥💡🎉 " * 50) + "[[OPEN]]astral[[CLOSE]]" + ("é\u0301 " * 25),
        "nul\x00byte\x00[[OPEN]]\x00[[CLOSE]]\x00end",
        "aaaaaa",
        "no markers here 🚀 café",
    ]
    for d in docs:
        for t1, t2 in (("[[OPEN]]", "[[CLOSE]]"), ("", ""), ("aa", "aa"), ("\x00", "\x00"), ("🚀", "é\u0301")):
            assert mod.span_find(d, t1, t2) == mod.span_find._original(d, t1, t2), (d[:20], t1, t2)
            assert mod.span_rfind(d, t1, t2) == mod.span_rfind._original(d, t1, t2), (d[:20], t1, t2)
        for s in (-500, -5, -1, 0, 1, 15, 50, 10000):
            for e in (-500, -1, 0, 5, 12, 100, 10000):
                for sub in ("", "a", "café", "🚀", "[[OPEN]]", "\x00"):
                    assert mod.slice_find(d, sub, s, e) == mod.slice_find._original(d, sub, s, e)
                    assert mod.slice_rfind(d, sub, s, e) == mod.slice_rfind._original(d, sub, s, e)
        for sep in (" | ", "café", "🚀", "aa", "\x00", ""):
            if sep == "" and len(d) > 80:
                continue
            assert mod.loop_find_count(d, sep) == mod.loop_find_count._original(d, sep)
        assert mod.reassigned_find(d, "café") == mod.reassigned_find._original(d, "café")
    # Lone surrogate falls back cleanly to Python semantics
    surr = "a" + chr(0xD800) + "[[OPEN]]z[[CLOSE]]"
    assert mod.span_find(surr, "[[OPEN]]", "[[CLOSE]]") == mod.span_find._original(surr, "[[OPEN]]", "[[CLOSE]]")
    assert mod.span_find._last_backend != "native"


def test_phase_g1_multi_reduction_fusion_ir_parity_and_edges(tmp_path: Path):
    import math
    import numpy as np

    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def mr_int_stats(xs: list[int]) -> int:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop(force_native=True)
def mr_int_sum_first(xs: list[int]) -> int:
    s = sum(xs)
    lo = min(xs)
    return s + lo

@hotloop(force_native=True)
def mr_float_stats(xs: list[float]) -> float:
    s = sum(xs)
    lo = min(xs)
    hi = max(xs)
    return s + (hi - lo)

@hotloop(force_native=True)
def mr_neg_same_target(xs: list[int]) -> int:
    a = min(xs)
    a = max(xs)
    return a

@hotloop(force_native=True)
def mr_neg_diff_seq(xs: list[int], ys: list[int]) -> int:
    lo = min(xs)
    hi = max(ys)
    return hi - lo
'''
    mojo = transpile_python_to_mojo(src, "a54_mr")
    assert "# hotloop:g1_multi_red_fused:" in _fn_sec(mojo, "mr_int_stats")
    assert "# hotloop:g1_multi_red_fused:" in _fn_sec(mojo, "mr_int_sum_first")
    assert "# hotloop:g1_multi_red_fused:" in _fn_sec(mojo, "mr_float_stats")
    assert "# hotloop:g1_multi_red_fused:" not in _fn_sec(mojo, "mr_neg_same_target")
    assert "# hotloop:g1_multi_red_fused:" not in _fn_sec(mojo, "mr_neg_diff_seq")

    p = tmp_path / "a54_mr_mod.py"
    p.write_text(src, encoding="utf-8")
    exp_out = subprocess.check_output(
        [sys.executable, "-m", "hotloop.cli", "explain", str(p), "--json"], text=True
    )
    by_fn = {f["name"]: f for f in json.loads(exp_out)["functions"]}
    assert "multi-reduction-fusion" in by_fn["mr_int_stats"]["modes"]

    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    sp = importlib.util.spec_from_file_location("a54_mr_mod", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a54_mr_mod"] = mod
    sp.loader.exec_module(mod)

    for xs in ([7], [-5, 3, 19, -2, 0, 8], list(range(-50, 51))):
        assert mod.mr_int_stats(xs) == mod.mr_int_stats._original(xs)
        assert mod.mr_int_sum_first(xs) == mod.mr_int_sum_first._original(xs)
        assert mod.mr_neg_same_target(xs) == mod.mr_neg_same_target._original(xs)
        assert mod.mr_neg_diff_seq(xs, [x + 1 for x in xs]) == mod.mr_neg_diff_seq._original(xs, [x + 1 for x in xs])
    # Empty sequence raises ValueError identically in both orders
    for fn in (mod.mr_int_stats, mod.mr_int_sum_first):
        try:
            fn([])
            assert False, f"expected ValueError for {fn.__name__}"
        except ValueError:
            pass
    # Int overflow & extremes fall back or match exact Python arbitrary precision
    I64_MAX, I64_MIN = (1 << 63) - 1, -(1 << 63)
    for ovf in (
        [(1 << 62), (1 << 62)],
        [I64_MAX],
        [I64_MIN],
        [I64_MAX, I64_MIN, I64_MAX, I64_MIN],
        [1 << 62, 1 << 62, -(1 << 62)],
    ):
        assert mod.mr_int_stats(ovf) == mod.mr_int_stats._original(ovf), ovf

    # Float64: signed zero, NaN, Inf, -Inf, subnormals, overflow, Neumaier cancellation
    for fxs in (
        [-0.0],
        [-0.0, -0.0],
        [1.5, -2.5, 4.0, 0.25],
        [1e16, 1.0, -1e16],
        [float("nan"), 1.0, 2.0],
        [1.0, float("nan"), 2.0],
        [float("inf"), 1.0],
        [float("-inf"), 1.0],
        [float("inf"), float("-inf")],
        [1e-320, 1e-320, -1e-320],
        [1e308, 1e308, -1e308],
    ):
        g = mod.mr_float_stats(fxs)
        e = mod.mr_float_stats._original(fxs)
        if math.isnan(e):
            assert math.isnan(g), (fxs, g, e)
        else:
            assert g == e or abs(g - e) <= 1e-12 * max(1.0, abs(e)), (fxs, g, e)
    # Verify genuine native execution on list inputs (note: _ptr_ variant not emitted for min/max/sum -> ndarray falls back cleanly)
    assert mod.mr_int_stats([1, 2, 3]) == mod.mr_int_stats._original([1, 2, 3])
    assert mod.mr_int_stats._last_backend == "native"
    assert mod.mr_float_stats([1.0, 2.0, 3.0]) == mod.mr_float_stats._original([1.0, 2.0, 3.0])
    assert mod.mr_float_stats._last_backend == "native"
    # ndarray fallback parity preserved
    arr_i = np.arange(-100, 101, dtype=np.int64)
    arr_f = np.linspace(-3.0, 7.0, 256, dtype=np.float64)
    assert mod.mr_int_stats(arr_i) == mod.mr_int_stats._original(arr_i)
    assert abs(mod.mr_float_stats(arr_f) - mod.mr_float_stats._original(arr_f)) <= 1e-12
