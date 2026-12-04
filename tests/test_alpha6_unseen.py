"""Unseen workload and adversarial regression tests for v0.3.0-alpha.6 features."""
import importlib.util
import math
from pathlib import Path
import sys
import warnings

import numpy as np
import pytest

from hotloop import HotloopFallbackWarning, HotloopNativeExecutionError
from hotloop.backends.mojo import MojoBackend


def _compile_and_load(tmp_path: Path, name: str, source: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(source, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(mod_path)
    assert ok, f"Build failed for {name}: {msg}"
    spec = importlib.util.spec_from_file_location(name, mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha6_string_search_and_membership(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def log_scan_metrics(line: str, needle: str) -> list[int]:
    sw: int = 1 if line.startswith(("ERR:", "WARN:")) else 0
    ew: int = 1 if line.endswith((".log", ".txt")) else 0
    has_tok: int = 1 if (needle in line and "DROP" not in line) else 0
    f_pos: int = line.find(needle)
    rf_pos: int = line.rfind(needle, 1, len(line))
    return [sw, ew, has_tok, f_pos, rf_pos]

@hotloop(force_native=True)
def rindex_window(s: str, sub: str, start: int, end: int) -> int:
    return s.rindex(sub, start, end)

@hotloop(force_native=True)
def bytespan_startswith_scan(text: str) -> str:
    out: str = ""
    n: int = len(text)
    i: int = 0
    if text.startswith("HDR:"):
        i = 4
    while i < n:
        ch: str = text[i]
        if ch != " ":
            out += ch
        i += 1
    if out.endswith(".tmp"):
        return out + "!"
    return out
'''
    mod = _compile_and_load(tmp_path, "a6_str_search", src)
    try:
        cases = [
            ("ERR: disk full at /var/a.log", "disk"),
            ("WARN: 🚀 नमस्ते foo 🚀 bar.txt", "🚀"),
            ("OK: DROP 🚀 foo", "🚀"),
            ("aaaa", "aa"),
            ("", ""),
            ("abc", ""),
        ]
        for line, needle in cases:
            assert mod.log_scan_metrics(line, needle) == mod.log_scan_metrics._original(line, needle)
            assert mod.log_scan_metrics._last_backend == "native"

        for s, sub, a, b in [
            ("a🚀b🚀c", "🚀", 0, 5),
            ("a🚀b🚀c", "🚀", 1, 3),
            ("abc", "", 0, 2),
            ("नमस्तेनमस्ते", "नमस्ते", 0, 12),
        ]:
            assert mod.rindex_window(s, sub, a, b) == mod.rindex_window._original(s, sub, a, b)
            assert mod.rindex_window._last_backend == "native"

        for bad in [("abc", "z", 0, 3), ("abc", "", 5, 10), ("abc", "", 2, 1)]:
            with pytest.raises(ValueError):
                mod.rindex_window(*bad)

        for t in ("HDR: a b.tmp", "a b.tmp", "HDR: नमस्ते 🚀 "):
            assert mod.bytespan_startswith_scan(t) == mod.bytespan_startswith_scan._original(t)
            assert mod.bytespan_startswith_scan._last_backend == "native"
    finally:
        sys.modules.pop("a6_str_search", None)


def test_alpha6_range_list_tuple_membership_and_adversarial(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def check_memberships(v: int, lo: int, hi: int, st: int, xs: list[int], ys: list[float], words: list[str]) -> list[int]:
    r_int: int = 1 if v in range(lo, hi, st) else 0
    r_not: int = 1 if (v + 1) not in range(lo, hi, st) else 0
    l_int: int = 1 if v in xs else 0
    l_flt: int = 1 if float(v) in ys else 0
    l_str: int = 1 if "🚀" in words else 0
    t_lit: int = 1 if v in (10, 20, 30) else 0
    return [r_int, r_not, l_int, l_flt, l_str, t_lit]

@hotloop(force_native=True)
def check_float_in_buf(x: float, arr: list[float]) -> bool:
    return x in arr
'''
    mod = _compile_and_load(tmp_path, "a6_mem", src)
    try:
        for args in [
            (10, 0, 20, 2, [5, 10, 15], [1.0, 10.0], ["alpha", "🚀"]),
            (7, 10, 0, -3, [1, 2], [3.0], ["beta"]),
            (-2, -10, 5, 4, [-2], [-2.0], []),
        ]:
            assert mod.check_memberships(*args) == mod.check_memberships._original(*args)
            assert mod.check_memberships._last_backend == "native"

        with pytest.raises(ValueError):
            mod.check_memberships(1, 0, 5, 0, [1], [1.0], ["a"])

        arr = np.array([1.0, 2.5, float("nan")], dtype=np.float64)
        assert mod.check_float_in_buf(2.5, arr) is True
        assert mod.check_float_in_buf._last_backend == "native"
        # Adversarial NaN falls back cleanly to Python identity semantics
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert mod.check_float_in_buf(float("nan"), [float("nan")]) is False
            assert mod.check_float_in_buf._last_backend == "python_fallback_semantics"
    finally:
        sys.modules.pop("a6_mem", None)


def test_alpha6_nested_comprehensions_tuples_and_bounds(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def nested_comp_tuple_bounds(n: int, m: int) -> list[int]:
    grid = [[(i + j) // 2 for j in range(m)] for i in range(n)]
    row_sums: list[int] = [sum(row) for row in grid]
    flat_sum: int = sum(x for row in grid for x in row)
    tpl_sum: int = 0
    for mult in (1, 2, 3):
        tpl_sum += mult * flat_sum
    ok_all: int = 1 if any(all(v >= 0 for v in row) for row in grid) else 0
    return [sum(row_sums), tpl_sum, ok_all]

@hotloop(force_native=True)
def binary_search_bounded(xs: list[int], target: int) -> int:
    lo: int = 0
    hi: int = len(xs) - 1
    while lo <= hi:
        mid: int = (lo + hi) // 2
        val: int = xs[mid]
        if val == target:
            return mid
        elif val < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
'''
    mod = _compile_and_load(tmp_path, "a6_nested", src)
    try:
        for n, m in [(0, 0), (1, 4), (4, 5)]:
            assert mod.nested_comp_tuple_bounds(n, m) == mod.nested_comp_tuple_bounds._original(n, m)
            assert mod.nested_comp_tuple_bounds._last_backend == "native"

        xs = [2, 5, 9, 14, 22, 31]
        for t in [2, 14, 31, 100, -5]:
            assert mod.binary_search_bounded(xs, t) == mod.binary_search_bounded._original(xs, t)
            assert mod.binary_search_bounded._last_backend == "native"
    finally:
        sys.modules.pop("a6_nested", None)


def test_alpha6_local_dicts_and_fallback_boundaries(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def two_sum_pair_sum(nums: list[int], target: int) -> int:
    seen: dict[int, int] = {}
    for i, x in enumerate(nums):
        need: int = target - x
        if need in seen:
            return seen[need] * 1000 + i
        seen[x] = i
    return -1

@hotloop(force_native=True)
def word_freq_stats(words: list[str]) -> list[int]:
    counts: dict[str, int] = {"__seed__": 1}
    for w in words:
        if w in counts:
            counts[w] += 1
        else:
            counts[w] = 1
    _ = counts.pop("__seed__")
    missing_pop: int = counts.pop("nonexistent", 7)
    doubled = {k: v * 2 for k, v in counts.items() if v >= 1}
    total_vals: int = sum(doubled.values())
    key_chars: int = sum(len(k) for k in doubled.keys())
    return [len(counts), counts.get("🚀", 0), missing_pop, total_vals, key_chars]

@hotloop(force_native=True)
def dict_key_error_check(k: str) -> int:
    d: dict[str, int] = {"alpha": 10}
    return d[k]
'''
    mod = _compile_and_load(tmp_path, "a6_dicts", src)
    try:
        for nums, tgt in [([2, 7, 11, 15], 9), ([3, 2, 4], 6), ([1, 2], 99)]:
            assert mod.two_sum_pair_sum(nums, tgt) == mod.two_sum_pair_sum._original(nums, tgt)
            assert mod.two_sum_pair_sum._last_backend == "native"

        for ws in [["a", "🚀", "a", "नमस्ते", "🚀"], []]:
            assert mod.word_freq_stats(ws) == mod.word_freq_stats._original(ws)
            assert mod.word_freq_stats._last_backend == "native"

        assert mod.dict_key_error_check("alpha") == 10
        assert mod.dict_key_error_check._last_backend == "native"
        with pytest.raises(KeyError):
            mod.dict_key_error_check("missing")
    finally:
        sys.modules.pop("a6_dicts", None)

    bad_src = '''from hotloop import hotloop

@hotloop
def unsupported_dict_return(x: int) -> dict[int, int]:
    return {x: x + 1}
'''
    bad_dir = tmp_path / "bad_dict_sub"
    bad_dir.mkdir()
    bad_path = bad_dir / "a6_bad_dict_ret.py"
    bad_path.write_text(bad_src, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(str(bad_path))
    assert not ok, f"Expected AST rejection for dict return annotation: {diag}"
    import importlib.util
    spec = importlib.util.spec_from_file_location("a6_bad_dict_ret", bad_path)
    assert spec is not None and spec.loader is not None
    bad_mod = importlib.util.module_from_spec(spec)
    sys.modules["a6_bad_dict_ret"] = bad_mod
    spec.loader.exec_module(bad_mod)
    try:
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert bad_mod.unsupported_dict_return(5) == {5: 6}
            assert bad_mod.unsupported_dict_return._last_backend == "python_fallback"
    finally:
        sys.modules.pop("a6_bad_dict_ret", None)


def test_alpha6_helper_call_ifexp_and_provenance(tmp_path: Path):
    src = '''from hotloop import hotloop

def _classify_tag(code: int, fallback_lbl: str) -> str:
    return "OK" if code == 0 else fallback_lbl

@hotloop(force_native=True)
def format_event_status(code: int, lbl: str) -> str:
    tag: str = _classify_tag(code, lbl)
    return tag + "!" if code < 0 else tag

@hotloop(force_native=True)
def choose_threshold(val: int, floor_v: int) -> int:
    return val if val >= floor_v else floor_v
'''
    mod = _compile_and_load(tmp_path, "a6_helper_prov", src)
    try:
        big_lbl = "CUSTOM_" + ("X" * 20)
        assert mod.format_event_status(0, big_lbl) == "OK"
        assert mod.format_event_status._last_backend == "native"
        r1 = mod.format_event_status(1, big_lbl)
        assert r1 == big_lbl
        assert r1 is big_lbl
        assert mod.format_event_status._last_backend == "native"
        assert mod.format_event_status(-1, big_lbl) == big_lbl + "!"
        assert mod.format_event_status._last_backend == "native"

        big_val = 100000
        big_floor = 50000
        r2 = mod.choose_threshold(big_val, big_floor)
        assert r2 == big_val and r2 is big_val
        assert mod.choose_threshold._last_backend == "native"
        r3 = mod.choose_threshold(10, big_floor)
        assert r3 == big_floor and r3 is big_floor
        assert mod.choose_threshold._last_backend == "native"
    finally:
        sys.modules.pop("a6_helper_prov", None)
