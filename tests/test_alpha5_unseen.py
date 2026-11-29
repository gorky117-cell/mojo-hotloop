import importlib.util
import sys
import warnings
from pathlib import Path

import pytest

from hotloop.backends.mojo import MojoBackend


def _compile_and_load(tmp_path: Path, name: str, source: str):
    src_path = tmp_path / f"{name}.py"
    src_path.write_text(source, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(str(src_path))
    assert ok, diag
    spec = importlib.util.spec_from_file_location(name, src_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha5_reversed_sequences_ranges_and_unicode(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def rev_poly_int(coeffs: list[int], x: int) -> int:
    acc: int = 0
    for c in reversed(coeffs):
        acc = acc * x + c
    return acc

@hotloop(force_native=True)
def rev_str_enum_hash(s: str) -> int:
    acc: int = 0
    for idx, ch in enumerate(reversed(s), start=1):
        acc = acc * 131 + idx * ord(ch)
    return acc

@hotloop(force_native=True)
def rev_str_ords(s: str) -> list[int]:
    return [ord(ch) for ch in reversed(s)]

@hotloop(force_native=True)
def rev_range_weighted(a: int, b: int, step: int) -> int:
    acc: int = 0
    for idx, val in enumerate(reversed(range(a, b, step)), start=1):
        acc += idx * val
    return acc

@hotloop(force_native=True)
def rev_zip_diff(xs: list[float], ys: list[float]) -> float:
    tot: float = 0.0
    for x, y in zip(reversed(xs), ys, strict=True):
        tot += x - y
    return tot

@hotloop(force_native=True)
def rev_reductions(xs: list[int], threshold: int) -> int:
    s1: int = sum(x * 2 for x in reversed(xs) if x > threshold)
    m1: int = min(reversed(xs), default=999)
    m2: int = max(reversed(range(len(xs) + 1)))
    has_pos: bool = any(x > threshold for x in reversed(xs))
    return s1 + m1 + m2 + int(has_pos)

@hotloop(force_native=True)
def rev_list_comp(xs: list[int]) -> list[int]:
    return [x + 1 for x in reversed(xs)]

@hotloop(force_native=True)
def rev_list_str_weighted_len(words: list[str]) -> int:
    acc: int = 0
    for idx, w in enumerate(reversed(words), start=1):
        acc += idx * len(w)
    return acc

@hotloop(force_native=True)
def rev_list_str_first_nonempty(words: list[str]) -> str:
    for w in reversed(words):
        if len(w) > 0:
            return w
    return ""
"""
    mod = _compile_and_load(tmp_path, "a5_reversed", src)
    try:
        for coeffs, x in [([], 3), ([5], 2), ([1, 2, 3, 4], 10), ([-2, 0, 7], -3)]:
            assert mod.rev_poly_int(coeffs, x) == mod.rev_poly_int._original(coeffs, x)
            assert mod.rev_poly_int._last_backend == "native"

        for s in ("", "abc", "नमस्ते", "a🚀b⚡c", "éàü😀"):
            assert mod.rev_str_enum_hash(s) == mod.rev_str_enum_hash._original(s)
            assert mod.rev_str_enum_hash._last_backend == "native"
            assert mod.rev_str_ords(s) == mod.rev_str_ords._original(s)
            assert mod.rev_str_ords._last_backend == "native"

        for a, b, st in [(0, 0, 1), (0, 5, 1), (2, 11, 3), (10, -2, -3), (5, 5, 1)]:
            assert mod.rev_range_weighted(a, b, st) == mod.rev_range_weighted._original(a, b, st)
            assert mod.rev_range_weighted._last_backend == "native"

        with pytest.raises(ValueError):
            mod.rev_range_weighted(0, 0, 0)

        assert mod.rev_zip_diff([1.0, 2.5, 4.0], [10.0, 20.0, 30.0]) == pytest.approx(
            mod.rev_zip_diff._original([1.0, 2.5, 4.0], [10.0, 20.0, 30.0])
        )
        assert mod.rev_zip_diff._last_backend == "native"
        with pytest.raises(ValueError):
            mod.rev_zip_diff([1.0, 2.0], [1.0])

        for xs in ([], [3, -1, 5, 2], [-10, -20]):
            assert mod.rev_reductions(xs, 1) == mod.rev_reductions._original(xs, 1)
            assert mod.rev_reductions._last_backend == "native"

        assert mod.rev_list_comp([10, 20, 30]) == [31, 21, 11]
        assert mod.rev_list_comp._last_backend == "native"

        w_list = ["alpha", "long_tail_string_noninterned", ""]
        assert mod.rev_list_str_weighted_len(w_list) == mod.rev_list_str_weighted_len._original(w_list)
        assert mod.rev_list_str_weighted_len._last_backend == "native"
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            got_w = mod.rev_list_str_first_nonempty(w_list)
            assert got_w is w_list[1]
    finally:
        sys.modules.pop("a5_reversed", None)


def test_alpha5_reversed_negative_fallback_and_shadow(tmp_path: Path):
    for name, src_bad in [
        (
            "a5_bad_rev_zip",
            """from hotloop import hotloop

@hotloop(force_native=True)
def bad_rev_zip(xs: list[int], ys: list[int]) -> int:
    acc: int = 0
    for a, b in reversed(zip(xs, ys)):
        acc += a + b
    return acc
""",
        ),
        (
            "a5_bad_rev_rev",
            """from hotloop import hotloop

@hotloop(force_native=True)
def bad_rev_rev(xs: list[int]) -> int:
    acc: int = 0
    for x in reversed(reversed(xs)):
        acc += x
    return acc
""",
        ),
    ]:
        p = tmp_path / f"{name}.py"
        p.write_text(src_bad, encoding="utf-8")
        ok, diag, _ = MojoBackend().build_ast(str(p))
        assert not ok, f"Expected AST rejection for {name}: {diag}"
        spec = importlib.util.spec_from_file_location(name, p)
        assert spec is not None and spec.loader is not None
        m = importlib.util.module_from_spec(spec)
        sys.modules[name] = m
        spec.loader.exec_module(m)
        try:
            fn = getattr(m, "bad_rev_zip", None) or getattr(m, "bad_rev_rev")
            with warnings.catch_warnings():
                warnings.simplefilter("always")
                with pytest.raises(TypeError):
                    fn([1, 2], [3, 4]) if hasattr(m, "bad_rev_zip") else fn([1, 2])
        finally:
            sys.modules.pop(name, None)

    shadow_src = """from hotloop import hotloop

def _shadow_target(xs: list[int]) -> int:
    acc: int = 0
    for x in reversed(xs):
        acc += x
    return acc

rev_shadow = hotloop(force_native=True)(_shadow_target)
"""
    mod = _compile_and_load(tmp_path, "a5_rev_shadow", shadow_src)
    try:
        # Shadowing builtin reversed must safely fall back to Python semantics.
        mod.__dict__["reversed"] = lambda seq: [v * 10 for v in seq]
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            assert mod.rev_shadow([1, 2, 3]) == 60
            assert len(w) >= 1
    finally:
        sys.modules.pop("a5_rev_shadow", None)


def test_alpha5_count_and_index_lists_and_unicode_strings(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def int_list_stats(xs: list[int], target: int, s: int, e: int) -> int:
    return xs.count(target) * 1000 + xs.index(target, s, e)

@hotloop(force_native=True)
def bool_list_stats(bs: list[bool]) -> int:
    return bs.count(1) * 100 + bs.count(True) * 10 + bs.index(False)

@hotloop(force_native=True)
def float_list_stats(fs: list[float], target: float) -> int:
    return fs.count(target) * 100 + fs.index(target)

@hotloop(force_native=True)
def str_list_stats(ss: list[str], target: str) -> int:
    return ss.count(target) * 100 + ss.index(target)

@hotloop(force_native=True)
def str_count_all(text: str, sub: str) -> int:
    return text.count(sub)

@hotloop(force_native=True)
def str_count_window(text: str, sub: str, s: int, e: int) -> int:
    return text.count(sub, s, e)

@hotloop(force_native=True)
def str_index_window(text: str, sub: str, s: int, e: int) -> int:
    return text.index(sub, s, e)
"""
    mod = _compile_and_load(tmp_path, "a5_cnt_idx", src)
    try:
        for s, e in [(0, 10), (-4, 5), (1, 5)]:
            assert mod.int_list_stats([1, 7, 3, 7, 9], 7, s, e) == mod.int_list_stats._original([1, 7, 3, 7, 9], 7, s, e)
            assert mod.int_list_stats._last_backend == "native"

        with pytest.raises(ValueError):
            mod.int_list_stats([1, 2, 3], 2, 2, 1)
        with pytest.raises(ValueError):
            mod.int_list_stats([1, 2, 3], 99, 0, 3)

        assert mod.bool_list_stats([True, True, False, True]) == mod.bool_list_stats._original([True, True, False, True])
        assert mod.bool_list_stats._last_backend == "native"

        for target in (2.5, 0.0, float("inf")):
            fs = [1.0, -0.0, 2.5, float("inf"), 2.5]
            assert mod.float_list_stats(fs, target) == mod.float_list_stats._original(fs, target)
            assert mod.float_list_stats._last_backend == "native"

        # NaN identity edge case: [nan_obj].count(nan_obj) == 1 vs [float("nan")].count(float("nan")) == 0
        nan_obj = float("nan")
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert mod.float_list_stats([nan_obj, 1.0], nan_obj) == 100
        with pytest.raises(ValueError):
            with warnings.catch_warnings(record=True):
                warnings.simplefilter("always")
                mod.float_list_stats([float("nan")], float("nan"))

        words = ["alpha", "🚀", "beta", "🚀"]
        assert mod.str_list_stats(words, "🚀") == mod.str_list_stats._original(words, "🚀")
        assert mod.str_list_stats._last_backend == "native"

        # Non-overlapping str.count and empty needle bounds parity
        for t, sub in [("aaaa", "aa"), ("abaabaab", "aba"), ("abc", ""), ("", ""), ("नमस्तेनमस्ते", "नमस्ते"), ("a🚀b🚀c", "🚀")]:
            assert mod.str_count_all(t, sub) == mod.str_count_all._original(t, sub)
            assert mod.str_count_all._last_backend == "native"

        for t, sub, s, e in [
            ("abc", "", 5, 10),
            ("abc", "", 2, 1),
            ("abc", "", -10, 10),
            ("a🚀b🚀c", "🚀", 1, 5),
            ("a🚀b🚀c", "🚀", 2, 4),
        ]:
            assert mod.str_count_window(t, sub, s, e) == mod.str_count_window._original(t, sub, s, e)
            assert mod.str_count_window._last_backend == "native"

        assert mod.str_index_window("a🚀b🚀c", "🚀", 2, 5) == 3
        assert mod.str_index_window._last_backend == "native"
        for args in [("abc", "", 5, 10), ("abc", "", 2, 1), ("abc", "z", 0, 3)]:
            with pytest.raises(ValueError):
                mod.str_index_window(*args)
    finally:
        sys.modules.pop("a5_cnt_idx", None)


def test_alpha5_relational_exact_slices_and_unseen_algorithms(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def split_fixed_windows(text: str, win: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or win <= 0:
        return out
    start: int = 0
    while start < n:
        end: int = start + win
        if end >= n:
            out.append(text[start:n])
            break
        out.append(text[start:end])
        start = end
    return out

@hotloop(force_native=True)
def unseen_signal_audit(prices: list[float], log_line: str) -> int:
    if len(prices) < 2:
        return log_line.count("ERR")
    above_mid: int = 0
    mid: float = 0.5 * (prices[0] + prices[len(prices) - 1])
    for i, val in enumerate(reversed(prices)):
        if i >= 5:
            break
        if val > mid:
            above_mid += 1
    first_err: int = -1
    if log_line.count("ERR") > 0:
        first_err = log_line.index("ERR")
    return above_mid + first_err
"""
    mod = _compile_and_load(tmp_path, "a5_unseen_alg", src)
    try:
        # Adversarial extreme int bounds must match Python safely (overflow-safe bounded guard)
        for text, win in [("", 4), ("abcdefg", 3), ("a🚀bनमस्तेc", 2), ("short", 1 << 50)]:
            assert mod.split_fixed_windows(text, win) == mod.split_fixed_windows._original(text, win)
            assert mod.split_fixed_windows._last_backend == "native"

        for prices, line in [
            ([10.0, 11.0, 12.0, 15.0], "OK ERR warn ERR"),
            ([5.0], "ERR0"),
            ([3.0, 2.0, 4.0], "clean"),
        ]:
            assert mod.unseen_signal_audit(prices, line) == mod.unseen_signal_audit._original(prices, line)
            assert mod.unseen_signal_audit._last_backend == "native"
    finally:
        sys.modules.pop("a5_unseen_alg", None)
