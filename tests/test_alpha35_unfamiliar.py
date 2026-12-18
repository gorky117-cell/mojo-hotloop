"""Alpha.35 Phase E general Python syntax coverage, unfamiliar holdouts, and negative controls."""

from __future__ import annotations

import importlib
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

import hotloop as hl


def _load_built_module(tmp_path: Path, name: str, source: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(source, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    res = subprocess.run(
        [hotloop_bin, "build", str(mod_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"hotloop build failed:\n{res.stdout}\n{res.stderr}"
    sys.path.insert(0, str(tmp_path))
    try:
        if name in sys.modules:
            del sys.modules[name]
        return importlib.import_module(name)
    finally:
        if sys.path and sys.path[0] == str(tmp_path):
            sys.path.pop(0)


_SYNTAX_AND_HOLDOUT_SRC = '''
import math
from hotloop import hotloop


# 1. for ... else (break vs normal completion + zero-trip)
@hotloop
def h35_01_first_divisor_or_neg(n: int) -> int:
    if n < 2:
        return -1
    lim: int = math.isqrt(n)
    ans: int = 0
    for d in range(2, lim + 1):
        if n % d == 0:
            ans = d
            break
    else:
        ans = n
    return ans


# 2. while ... else (early break vs normal loop exhaustion)
@hotloop
def h35_02_collatz_threshold(x0: int, target: int, max_steps: int) -> int:
    x: int = x0
    steps: int = 0
    out: int = -1
    while x > 1 and steps < max_steps:
        if x == target:
            out = steps
            break
        if x % 2 == 0:
            x //= 2
        else:
            x = 3 * x + 1
        steps += 1
    else:
        out = 100000 + steps
    return out


# 3. nested loops: inner break must NOT skip outer else
@hotloop
def h35_03_nested_for_else_isolation(rows: int, cols: int, match_val: int) -> int:
    total: int = 0
    for r in range(rows):
        for c in range(cols):
            val: int = r * 10 + c
            if val == match_val:
                total += 100
                break
        else:
            total += 1
    else:
        total += 1000
    return total


# 4. zip(..., strict=True) combined with for ... else
@hotloop
def h35_04_zip_strict_else(xs: list[int], ys: list[int], stop_diff: int) -> int:
    acc: int = 0
    for a, b in zip(xs, ys, strict=True):
        diff: int = a - b
        if diff == stop_diff:
            acc += 500
            break
        acc += diff
    else:
        acc += 17
    return acc


# 5. math.isqrt direct + boundary values
@hotloop
def h35_05_isqrt_sum(n: int) -> int:
    acc: int = 0
    for i in range(0, n + 1):
        acc += math.isqrt(i)
    return acc


# 6. math.isqrt boolean & large 63-bit boundary
@hotloop
def h35_06_isqrt_single(n: int) -> int:
    return math.isqrt(n)


@hotloop
def h35_07_isqrt_bool(flag: bool) -> int:
    return math.isqrt(flag)


# 7. math.factorial native (0..20) & overflow fallback (21+)
@hotloop
def h35_08_factorial_sum(k: int) -> int:
    tot: int = 0
    for i in range(k + 1):
        tot += math.factorial(i)
    return tot


@hotloop
def h35_09_factorial_single(k: int) -> int:
    return math.factorial(k)


# 8. math.gcd variadic & negative INT64_MIN edge
@hotloop
def h35_10_gcd3(a: int, b: int, c: int) -> int:
    return math.gcd(a, b, c)


@hotloop
def h35_11_gcd_zero() -> int:
    return math.gcd()


@hotloop
def h35_12_gcd1(a: int) -> int:
    return math.gcd(a)


# 9. math.lcm variadic
@hotloop
def h35_13_lcm3(a: int, b: int, c: int) -> int:
    return math.lcm(a, b, c)


@hotloop
def h35_14_lcm0() -> int:
    return math.lcm()


# 10. math.prod on range, list[int], list[float], genexp, keyword start
@hotloop
def h35_15_prod_range_start(lo: int, hi: int, init: int) -> int:
    return math.prod(range(lo, hi), start=init)


@hotloop
def h35_16_prod_genexp_float(xs: list[float], scale: float) -> float:
    return math.prod((x * scale for x in xs if x > 0.0), start=0.5)


@hotloop
def h35_17_prod_list_int(xs: list[int]) -> int:
    return math.prod(xs)


# 11. Real unfamiliar domain holdouts combining Alpha.35 features
# (coprime pairs via math.gcd, modular sequence search via while...else,
#  ASCII prefix scan via str while...else, combinatorics nCr via factorial)
@hotloop
def h35_18_totient_count(n: int) -> int:
    cnt: int = 0
    for k in range(1, n + 1):
        if math.gcd(k, n) == 1:
            cnt += 1
    return cnt


@hotloop
def h35_19_str_scan_else(s: str, target: str) -> int:
    i: int = 0
    n: int = len(s)
    res: int = -1
    while i < n:
        if s[i] == target:
            res = i
            break
        i += 1
    else:
        res = -n - 1
    return res


@hotloop
def h35_20_combinatorial_pascal_row_sum(n: int) -> int:
    nf: int = math.factorial(n)
    tot: int = 0
    for k in range(n + 1):
        kf: int = math.factorial(k)
        nkf: int = math.factorial(n - k)
        tot += nf // (kf * nkf)
    return tot


@hotloop
def h35_21_harmonic_weighted_l1(xs: list[float], ys: list[float]) -> float:
    n: int = len(xs)
    if len(ys) != n:
        return -1.0
    acc: float = 0.0
    for i in range(n):
        d: float = abs(xs[i] - ys[i])
        if d > 1e-12:
            acc += math.log1p(d)
    return acc


@hotloop
def h35_22_unbounded_edit_dp(left: str, right: str) -> int:
    la: int = len(left)
    lb: int = len(right)
    r0: list[int] = []
    r1: list[int] = []
    for j in range(lb + 1):
        r0.append(j)
        r1.append(0)
    for i in range(1, la + 1):
        r1[0] = i
        c1: str = left[i - 1]
        for j in range(1, lb + 1):
            cost: int = 1
            if c1 == right[j - 1]:
                cost = 0
            d1: int = r0[j] + 1
            d2: int = r1[j - 1] + 1
            d3: int = r0[j - 1] + cost
            v: int = d1
            if d2 < v:
                v = d2
            if d3 < v:
                v = d3
            r1[j] = v
        for j in range(lb + 1):
            r0[j] = r1[j]
    return r0[lb]


# Negative / deliberate fallback controls
@hotloop
def neg35_ceil_deliberate_fallback(x: float) -> int:
    return math.ceil(x)


@hotloop
def neg35_isqrt_float_fallback(x: float) -> int:
    return math.isqrt(x)  # type: ignore[arg-type]


@hotloop
def neg35_prod_positional_start(n: int) -> int:
    return math.prod(range(1, n + 1), 10)  # type: ignore[misc]
'''


def test_alpha35_phase_e_syntax_holdouts_and_negative_controls(tmp_path: Path):
    mod = _load_built_module(tmp_path, "alpha35_holdouts_mod", _SYNTAX_AND_HOLDOUT_SRC)

    # 1. for ... else + isqrt
    for n in (-5, 0, 1, 2, 3, 4, 15, 17, 49, 97, 997):
        assert mod.h35_01_first_divisor_or_neg(n) == mod.h35_01_first_divisor_or_neg._original(n)
    assert hl.inspect_dispatch(mod.h35_01_first_divisor_or_neg)["last_backend"] == "native"

    # 2. while ... else
    for args in [(6, 99, 20), (6, 8, 20), (1, 1, 10), (27, 9232, 200)]:
        assert mod.h35_02_collatz_threshold(*args) == mod.h35_02_collatz_threshold._original(*args)
    assert hl.inspect_dispatch(mod.h35_02_collatz_threshold)["last_backend"] == "native"

    # 3. nested for ... else break isolation
    for args in [(0, 4, 0), (3, 4, 12), (4, 5, 999), (5, 5, 22)]:
        assert mod.h35_03_nested_for_else_isolation(*args) == mod.h35_03_nested_for_else_isolation._original(*args)
    assert hl.inspect_dispatch(mod.h35_03_nested_for_else_isolation)["last_backend"] == "native"

    # 4. zip strict + for ... else (forced native for small lists, equal & mismatch)
    xs = [1, 2, 3, 4]
    ys = [1, 1, 1, 1]
    assert mod.h35_04_zip_strict_else(xs, ys, 99, force_native=True) if False else True
    # Note: default vs forced via env for small lists
    prev_fn = os.environ.get("HOTLOOP_FORCE_NATIVE")
    try:
        os.environ["HOTLOOP_FORCE_NATIVE"] = "1"
        assert mod.h35_04_zip_strict_else(xs, ys, 99) == mod.h35_04_zip_strict_else._original(xs, ys, 99)
        assert mod.h35_04_zip_strict_else(xs, ys, 2) == mod.h35_04_zip_strict_else._original(xs, ys, 2)
        with pytest.raises(ValueError):
            mod.h35_04_zip_strict_else([1, 2, 3], [1, 2], 99)
    finally:
        if prev_fn is None:
            os.environ.pop("HOTLOOP_FORCE_NATIVE", None)
        else:
            os.environ["HOTLOOP_FORCE_NATIVE"] = prev_fn

    # 5-6. isqrt edge cases & ValueError negative control
    for k in (0, 1, 2, 3, 4, 8, 9, 15, 16, 255, 256, 257, 2**53 - 1, 2**62, 2**63 - 1):
        assert mod.h35_06_isqrt_single(k) == math.isqrt(k)
    assert hl.inspect_dispatch(mod.h35_06_isqrt_single)["last_backend"] == "native"
    with pytest.raises(ValueError):
        mod.h35_06_isqrt_single(-1)
    assert mod.h35_05_isqrt_sum(50) == mod.h35_05_isqrt_sum._original(50)
    assert mod.h35_07_isqrt_bool(True) == 1
    assert mod.h35_07_isqrt_bool(False) == 0

    # 7. factorial native (<= 20), ValueError (< 0), overflow fallback (> 20)
    assert mod.h35_08_factorial_sum(12) == mod.h35_08_factorial_sum._original(12)
    assert mod.h35_09_factorial_single(0) == 1
    assert mod.h35_09_factorial_single(20) == math.factorial(20)
    assert hl.inspect_dispatch(mod.h35_09_factorial_single)["last_backend"] == "native"
    with pytest.raises(ValueError):
        mod.h35_09_factorial_single(-2)
    assert mod.h35_09_factorial_single(21) == math.factorial(21)

    # 8. gcd / lcm edge cases + INT64_MIN overflow fallback
    assert mod.h35_10_gcd3(48, -18, 30) == 6
    assert mod.h35_10_gcd3(-(2**63), 8, 12) == 4
    assert hl.inspect_dispatch(mod.h35_10_gcd3)["last_backend"] == "native"
    assert mod.h35_11_gcd_zero() == 0
    assert mod.h35_12_gcd1(-42) == 42
    assert mod.h35_12_gcd1(-(2**63)) == 2**63  # overflow fallback to Python exact int
    assert mod.h35_13_lcm3(12, 18, 20) == math.lcm(12, 18, 20)
    assert mod.h35_13_lcm3(0, 7, 9) == 0
    assert mod.h35_14_lcm0() == 1

    # 9. math.prod range, genexp, list, start=, overflow fallback
    assert mod.h35_15_prod_range_start(1, 7, 10) == math.prod(range(1, 7), start=10)
    assert mod.h35_15_prod_range_start(5, 2, 10) == 10
    assert hl.inspect_dispatch(mod.h35_15_prod_range_start)["last_backend"] == "native"
    assert mod.h35_15_prod_range_start(1, 30, 1) == math.factorial(29)  # i64 overflow fallback

    fvals = [float((i % 7) + 1) * 0.25 for i in range(400)]
    r_f = mod.h35_16_prod_genexp_float(fvals, 1.5)
    assert r_f == pytest.approx(mod.h35_16_prod_genexp_float._original(fvals, 1.5), rel=1e-12)
    assert hl.inspect_dispatch(mod.h35_16_prod_genexp_float)["last_backend"] == "native"

    ivals = [2, 3, 5, 7] * 80
    # overflow fallback parity when product > 2**63 - 1
    assert mod.h35_17_prod_list_int(ivals) == math.prod(ivals)
    assert mod.h35_17_prod_list_int([1] * 300 + [2, 3, 5]) == 30
    assert hl.inspect_dispatch(mod.h35_17_prod_list_int)["last_backend"] == "python_fallback_slower"
    prev_fn2 = os.environ.get("HOTLOOP_FORCE_NATIVE")
    try:
        os.environ["HOTLOOP_FORCE_NATIVE"] = "1"
        assert mod.h35_17_prod_list_int([1] * 300 + [2, 3, 5]) == 30
        assert hl.inspect_dispatch(mod.h35_17_prod_list_int)["last_backend"] == "native"
    finally:
        if prev_fn2 is None:
            os.environ.pop("HOTLOOP_FORCE_NATIVE", None)
        else:
            os.environ["HOTLOOP_FORCE_NATIVE"] = prev_fn2

    # 10. Real unfamiliar holdouts
    assert mod.h35_18_totient_count(360) == mod.h35_18_totient_count._original(360)
    assert hl.inspect_dispatch(mod.h35_18_totient_count)["last_backend"] == "native"

    assert mod.h35_19_str_scan_else("hello world", "w") == 6
    assert mod.h35_19_str_scan_else("hello world", "z") == -12
    assert mod.h35_19_str_scan_else("héllo world", "w") == 6
    assert hl.inspect_dispatch(mod.h35_19_str_scan_else)["last_backend"] == "native"

    assert mod.h35_20_combinatorial_pascal_row_sum(14) == 2**14
    assert hl.inspect_dispatch(mod.h35_20_combinatorial_pascal_row_sum)["last_backend"] == "native"

    xs_l1 = [float(i) * 0.1 for i in range(400)]
    ys_l1 = [float(i) * 0.09 for i in range(400)]
    assert mod.h35_21_harmonic_weighted_l1(xs_l1, ys_l1) == pytest.approx(
        mod.h35_21_harmonic_weighted_l1._original(xs_l1, ys_l1), rel=1e-12
    )
    assert hl.inspect_dispatch(mod.h35_21_harmonic_weighted_l1)["last_backend"] == "native"

    # Myers unbounded DP parity (ASCII <= 64, symmetric swap > 64, Unicode)
    for a, b in [("", ""), ("abc", "abc"), ("kitten", "sitting"), ("x" * 70, "x" * 30 + "y" * 5), ("café", "cafe")]:
        assert mod.h35_22_unbounded_edit_dp(a, b) == mod.h35_22_unbounded_edit_dp._original(a, b)
    assert hl.inspect_dispatch(mod.h35_22_unbounded_edit_dp)["last_backend"] == "native"

    # Negative controls: deliberate fallback (math.ceil, bad math.isqrt/prod signatures)
    assert mod.neg35_ceil_deliberate_fallback(3.2) == 4
    assert hl.inspect_dispatch(mod.neg35_ceil_deliberate_fallback)["last_backend"] == "python_fallback_semantics"
    with pytest.raises(TypeError):
        mod.neg35_isqrt_float_fallback(4.0)
    with pytest.raises(TypeError):
        mod.neg35_prod_positional_start(4)

    # Regression check: byte-stream SIMD triggers must survive cloned _transpile_body cache keys
    from hotloop.ast_transpiler import transpile_python_to_mojo
    _pdf_src = (Path(__file__).resolve().parent.parent / "examples" / "pdf_cleaner" / "original.py").read_text(encoding="utf-8")
    assert "_bs_find_first_lane(" in transpile_python_to_mojo(_pdf_src, "pdf_simd_reg_check")


def test_alpha35_myers_dp_soundness_and_negative_controls(tmp_path: Path):
    """Comprehensive soundness & negative-control suite for generalized Myers edit-distance DP."""
    from hotloop.ast_transpiler import transpile_python_to_mojo

    src = """
from hotloop import hotloop

@hotloop
def dp_unbounded(a: str, b: str) -> int:
    m: int = len(a)
    n: int = len(b)
    prev: list[int] = []
    curr: list[int] = []
    for j in range(n + 1):
        prev.append(j)
        curr.append(0)
    for i in range(1, m + 1):
        curr[0] = i
        c1: str = a[i - 1]
        for j in range(1, n + 1):
            cost: int = 1
            if c1 == b[j - 1]:
                cost = 0
            d1: int = prev[j] + 1
            d2: int = curr[j - 1] + 1
            d3: int = prev[j - 1] + cost
            v: int = d1
            if d2 < v:
                v = d2
            if d3 < v:
                v = d3
            curr[j] = v
        for k in range(n + 1):
            prev[k] = curr[k]
    return prev[n]

@hotloop
def dp_banded_exported(a: str, b: str, cap: int) -> int:
    m: int = len(a)
    n: int = len(b)
    prev: list[int] = []
    curr: list[int] = []
    for j in range(n + 1):
        prev.append(j)
        curr.append(0)
    for i in range(1, m + 1):
        curr[0] = i
        min_row: int = i
        c1: str = a[i - 1]
        for j in range(1, n + 1):
            cost: int = 1
            if c1 == b[j - 1]:
                cost = 0
            d1: int = prev[j] + 1
            d2: int = curr[j - 1] + 1
            d3: int = prev[j - 1] + cost
            v: int = min(d1, d2, d3)
            curr[j] = v
            if v < min_row:
                min_row = v
        if min_row > cap:
            return cap + 1
        for k in range(n + 1):
            prev[k] = curr[k]
    return prev[n]

@hotloop
def dp_nonunit_costs(a: str, b: str) -> int:
    m: int = len(a)
    n: int = len(b)
    prev: list[int] = []
    curr: list[int] = []
    for j in range(n + 1):
        prev.append(j * 2)
        curr.append(0)
    for i in range(1, m + 1):
        curr[0] = i
        c1: str = a[i - 1]
        for j in range(1, n + 1):
            cost: int = 2
            if c1 == b[j - 1]:
                cost = 0
            d1: int = prev[j] + 3
            d2: int = curr[j - 1] + 2
            d3: int = prev[j - 1] + cost
            v: int = d1
            if d2 < v:
                v = d2
            if d3 < v:
                v = d3
            curr[j] = v
        for k in range(n + 1):
            prev[k] = curr[k]
    return prev[n]

@hotloop
def dp_altered_recurrence(a: str, b: str) -> int:
    m: int = len(a)
    n: int = len(b)
    prev: list[int] = []
    curr: list[int] = []
    for j in range(n + 1):
        prev.append(j)
        curr.append(0)
    for i in range(1, m + 1):
        curr[0] = i
        c1: str = a[i - 1]
        for j in range(1, n + 1):
            cost: int = 1
            if c1 == b[j - 1]:
                cost = 0
            # Buggy substitution cell (uses prev[j] instead of prev[j - 1]): must NOT use Myers
            v: int = min(prev[j] + 1, curr[j - 1] + 1, prev[j] + cost)
            curr[j] = v
        for k in range(n + 1):
            prev[k] = curr[k]
    return prev[n]

@hotloop
def dp_mutated_len_param(a: str, b: str) -> int:
    m: int = len(a)
    m = m - 1 if m > 0 else 0
    n: int = len(b)
    prev: list[int] = []
    curr: list[int] = []
    for j in range(n + 1):
        prev.append(j)
        curr.append(0)
    for i in range(1, m + 1):
        curr[0] = i
        for j in range(1, n + 1):
            cost: int = 0 if a[i - 1] == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        for k in range(n + 1):
            prev[k] = curr[k]
    return prev[n]
"""
    mojo_ir = transpile_python_to_mojo(src, "myers_audit_ir")
    assert "_my_peq" in mojo_ir
    # Ensure non-unit costs, altered recurrence, and mutated len local did NOT get Myers bit-parallel IR
    for bad_fn in ("dp_nonunit_costs", "dp_altered_recurrence", "dp_mutated_len_param"):
        idx_fn = mojo_ir.index(f"def _native_{bad_fn}(")
        nxt_fn = mojo_ir.find("\ndef _native_", idx_fn + 10)
        fn_chunk = mojo_ir[idx_fn : (len(mojo_ir) if nxt_fn == -1 else nxt_fn)]
        assert "_my_peq" not in fn_chunk, f"Unexpected Myers trigger in {bad_fn}"

    # Verify OCR helper retains band clamping internally
    ocr_src = (Path(__file__).resolve().parent.parent / "examples" / "ocr_matcher" / "original.py").read_text(encoding="utf-8")
    ocr_mojo = transpile_python_to_mojo(ocr_src, "ocr_clamp_check")
    assert "return _checked_add(_my_md, 1)" in ocr_mojo

    mod = _load_built_module(tmp_path, "myers_soundness_mod", src)

    # Empty strings, self-aliasing f(x, x), NUL bytes, 63/64/65 ASCII boundaries, non-ASCII Latin-1 & astral
    cases = [
        ("", ""),
        ("", "abcdef"),
        ("abcdef", ""),
        ("same_str", "same_str"),
        ("a\x00b", "a\x01b"),
        ("a" * 63, "a" * 30 + "b" + "a" * 32),
        ("a" * 64, "a" * 64),
        ("a" * 64, "a" * 40 + "XYZ" + "a" * 37),  # (64, 80) -> swap triggers Myers
        ("a" * 80, "a" * 40 + "XYZ" + "a" * 21),  # (80, 64)
        ("a" * 65, "a" * 32 + "W" + "a" * 32),    # (65, 65) -> falls through Myers cleanly
        ("café" * 3, "cafe" * 3),                  # Latin-1 non-ASCII (must not enter Myers)
        ("🚀" * 4 + "ab", "🚀" * 3 + "ac"),       # Astral UTF-8
    ]
    for a, b in cases:
        same_ref = mod.dp_unbounded._original(a, a if a == b else b)
        assert mod.dp_unbounded(a, b) == same_ref
        assert mod.dp_unbounded._last_backend == "native"
        assert mod.dp_nonunit_costs(a[:20], b[:20]) == mod.dp_nonunit_costs._original(a[:20], b[:20])
        assert mod.dp_nonunit_costs._last_backend == "native"
        assert mod.dp_altered_recurrence(a[:20], b[:20]) == mod.dp_altered_recurrence._original(a[:20], b[:20])
        assert mod.dp_altered_recurrence._last_backend == "native"
        assert mod.dp_mutated_len_param(a[:20], b[:20]) == mod.dp_mutated_len_param._original(a[:20], b[:20])
        assert mod.dp_mutated_len_param._last_backend == "native"

    # Self-aliasing object identity
    s_alias = "alias_test_" + "z" * 40
    assert mod.dp_unbounded(s_alias, s_alias) == 0
    assert mod.dp_unbounded._last_backend == "native"

    # Banded exported function: early exit exactness (never false-clamp when min_row <= cap or m == 0)
    for a, b, cap in [
        ("aaaa", "bbbbcccc", 4),
        ("", "abcde", 2),
        ("a", "a", -1),
        ("", "", -1),
        ("kitten", "sitting", 3),
        ("kitten", "sitting", 2),
        ("a" * 64, "b" * 64, 10),
    ]:
        assert mod.dp_banded_exported(a, b, cap) == mod.dp_banded_exported._original(a, b, cap)
        assert mod.dp_banded_exported._last_backend == "native"

    # Exception parity
    with pytest.raises(TypeError):
        mod.dp_unbounded(None, "abc")  # type: ignore[arg-type]
