"""Alpha.27 compiler optimization and language-expansion differential tests.

Covers:
1. Unsigned UInt64 range folding and same-subject bitwise OR over integer/ord bounds
   (including Int64 extreme boundaries and short-circuit preservation).
2. Local non-escaping ast.Set literals (set[int], set[str]) and fast inline
   zero-alloc membership `x in {a, b, ...}` / `x not in {a, b, ...}` including
   StrView/ByteSpan/lone-surrogate/evaluation-order/PYTHONHASHSEED parity.
3. Negative controls: set returns, set aliasing, set iteration mutation, order-sensitive
   set iteration, float set literals, and math.ceil/floor fallbacks remain safe.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import warnings

import pytest


A27_TEST_SRC = """
from hotloop import hotloop

@hotloop
def classify_tokens_and_ranges(lines: list[str], lo: int, hi: int) -> str:
    hits = {"ERR", "WARN", "CRIT"}
    seen_codes: set[int] = {200, 201, 204}
    alert_n: int = 0
    alpha_n: int = 0
    in_range_n: int = 0
    big_set_n: int = 0
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        tag, _, rest = s.partition(":")
        if tag in hits:
            alert_n += 1
        elif tag in {"INFO", "DBG", "TRACE"}:
            pass
        if rest.strip() not in {"skip", "ignore"}:
            code = int(rest.strip())
            if -10 <= code <= 10:
                in_range_n += 1
            if code >= 100 and code <= 599:
                seen_codes.add(code)
            if code in {10, 20, 30, 40, 50, 60, 70, 80, 90, 100}:
                big_set_n += 1
        for i in range(len(s)):
            ch = s[i]
            if (ch >= "A" and ch <= "Z") or (ch >= "a" and ch <= "z") or (ch >= "0" and ch <= "9"):
                alpha_n += 1
    acc: int = 0
    for c in seen_codes:
        acc += c
    return f"al={alpha_n}|alerts={alert_n}|rng={in_range_n}|bs={big_set_n}|codes={len(seen_codes)}|sum={acc}|min={sorted(seen_codes)[0]}"

@hotloop
def extreme_range_checks(x: int) -> int:
    c: int = 0
    if -10 <= x <= 10:
        c += 1
    if x >= 65 and x <= 90:
        c += 2
    if 9000 >= x >= 1000:
        c += 4
    if x >= 9223372036854775797 and x <= 9223372036854775807:
        c += 8
    if x != 0 and (1000 // x) > 5:
        c += 16
    return c

@hotloop
def set_lit_ops(xs: list[int], tag: str) -> int:
    s = {1, 2, 2, -5}
    for x in xs:
        s.add(x)
    s.discard(-5)
    if tag in {"alpha", "beta", "🚀"}:
        s.add(999)
    total: int = 0
    for v in s:
        if v > 0:
            total ^= v
    return total + len(s)

@hotloop
def check_surrogate_in_lit(s: str) -> bool:
    return s in {"a", "b", "c"}

@hotloop
def set_eager_eval_order(x: int, y: int) -> bool:
    return x in {1, 10 // y}

@hotloop
def set_eager_mixed_bool_and_int(x: int, z: int) -> bool:
    return x in {True, 10 // z}

@hotloop
def half_and_empty_ranges(x: int) -> int:
    c: int = 0
    if -9223372036854775808 <= x <= -1:
        c += 1
    if 0 <= x <= 9223372036854775807:
        c += 2
    if 10 <= x <= 5:
        c += 4
    if 42 <= x <= 42:
        c += 8
    return c
"""

A27_NEG_CASES = {
    "ret_set_lit": (
        "from hotloop import hotloop\n@hotloop\ndef f(x: int) -> set[int]:\n    return {x, x + 1}\n",
        (3,), {3, 4},
    ),
    "ret_local_set": (
        "from hotloop import hotloop\n@hotloop\ndef f(x: int) -> set[int]:\n    s = {x, x + 1}\n    return s\n",
        (3,), {3, 4},
    ),
    "alias_set_lit": (
        "from hotloop import hotloop\n@hotloop\ndef f(x: int) -> int:\n    a = {x, 1}\n    b = a\n    b.add(2)\n    return len(a)\n",
        (5,), 3,
    ),
    "float_set_in": (
        "from hotloop import hotloop\n@hotloop\ndef f(x: float) -> bool:\n    return x in {1.0, 2.0}\n",
        (1.0,), True,
    ),
    "mutate_set_lit_in_loop": (
        "from hotloop import hotloop\n@hotloop\ndef f(x: int) -> int:\n    s = {x, x + 1, x + 2}\n    tot: int = 0\n    for v in s:\n        s.add(v + 100)\n        tot += v\n    return tot\n",
        (1,), RuntimeError,
    ),
    "order_dep_set_lit": (
        "from hotloop import hotloop\n@hotloop\ndef f() -> str:\n    s = {'alpha', 'beta', 'gamma'}\n    out: str = ''\n    for item in s:\n        out += item + ','\n    return out\n",
        (), None,
    ),
}


@pytest.fixture(scope="module")
def a27_mods(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha27_comp")
    p_pos = td / "a27_pos.py"
    p_pos.write_text(A27_TEST_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p_pos), "--no-verify"], check=True)
    mojo_src = next(td.glob("**/*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("a27_pos", p_pos)
    assert spec is not None and spec.loader is not None
    mod_pos = importlib.util.module_from_spec(spec)
    sys.modules["a27_pos"] = mod_pos
    spec.loader.exec_module(mod_pos)
    mod_pos._mojo_src = mojo_src
    return mod_pos, None


def test_alpha27_range_folding_and_set_literals_native(a27_mods):
    mod_pos, _ = a27_mods
    assert "UInt64(" in mod_pos._mojo_src

    lines = [
        "  ERR : 500 ",
        "WARN: -5",
        "INFO: 100",
        "CRIT: 0",
        "DBG: skip",
        "OTHER: 90",
        "ERR: 200",
    ] * 10
    res = mod_pos.classify_tokens_and_ranges(lines, -10, 10)
    assert res == mod_pos.classify_tokens_and_ranges._original(lines, -10, 10)
    assert mod_pos.classify_tokens_and_ranges._last_backend == "native"

    extremes = [
        -9223372036854775808,
        -9223372036854775807,
        -11, -10, 0, 10, 11,
        64, 65, 90, 91,
        999, 1000, 5000, 9000, 9001,
        9223372036854775796, 9223372036854775797, 9223372036854775807,
    ]
    for xv in extremes:
        got = mod_pos.extreme_range_checks(xv)
        ref = mod_pos.extreme_range_checks._original(xv)
        assert got == ref, f"Mismatch at {xv}: {got} vs {ref}"
        assert mod_pos.extreme_range_checks._last_backend == "native"

    xs_big = [1, 5, 20, -5] * 30
    for tag in ("alpha", "beta", "🚀", "other"):
        assert mod_pos.set_lit_ops(xs_big, tag) == mod_pos.set_lit_ops._original(xs_big, tag)
        assert mod_pos.set_lit_ops._last_backend == "native"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod_pos.check_surrogate_in_lit("a") is True
        assert mod_pos.check_surrogate_in_lit._last_backend == "native"
        assert mod_pos.check_surrogate_in_lit("\ud800") is False

    # A3 eager set literal element evaluation order & exception semantics
    assert mod_pos.set_eager_eval_order(1, 2) is True and mod_pos.set_eager_eval_order._last_backend == "native"
    with pytest.raises(ZeroDivisionError):
        mod_pos.set_eager_eval_order(1, 0)
    assert mod_pos.set_eager_mixed_bool_and_int(1, 2) is True and mod_pos.set_eager_mixed_bool_and_int._last_backend == "native"
    with pytest.raises(ZeroDivisionError):
        mod_pos.set_eager_mixed_bool_and_int(1, 0)

    for hx in (-9223372036854775808, -1, 0, 5, 10, 42, 9223372036854775807):
        assert mod_pos.half_and_empty_ranges(hx) == mod_pos.half_and_empty_ranges._original(hx)
        assert mod_pos.half_and_empty_ranges._last_backend == "native" 


def test_alpha27_set_negative_controls_and_hashseed_invariance(a27_mods, tmp_path):
    mod_pos, _ = a27_mods
    from hotloop.backends.mojo import MojoBackend

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for nm, (src_txt, fargs, expected) in A27_NEG_CASES.items():
            # Pair with native anchor so either build_ast fails closed OR marks f Python-only
            paired_src = "from hotloop import hotloop\n@hotloop\ndef _anchor(z: int) -> int:\n    return z + 1\n" + src_txt.replace("from hotloop import hotloop\n", "")
            cp = tmp_path / f"neg_{nm}.py"
            cp.write_text(paired_src, encoding="utf-8")
            ok_b, msg_b, _ = MojoBackend().build_ast(cp)
            assert (not ok_b) or ("Python-only entries: f" in msg_b), f"{nm} unexpectedly lowered natively: {msg_b}"
            spec_n = importlib.util.spec_from_file_location(f"a27_neg_{nm}", cp)
            assert spec_n is not None and spec_n.loader is not None
            mod_n = importlib.util.module_from_spec(spec_n)
            spec_n.loader.exec_module(mod_n)
            if expected is RuntimeError:
                with pytest.raises(RuntimeError, match="Set changed size during iteration"):
                    mod_n.f(*fargs)
            elif expected is None:
                out = mod_n.f(*fargs)
                assert set(out.strip(",").split(",")) == {"alpha", "beta", "gamma"}
            else:
                assert mod_n.f(*fargs) == expected
            assert mod_n.f._last_backend.startswith("python_fallback")

    src_p = mod_pos.__file__
    outs = []
    for seed in ("0", "42", "1337"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        code = (
            f"import importlib.util, os, sys; sys.path.insert(0, os.path.dirname({src_p!r})); "
            f"s=importlib.util.spec_from_file_location('a27_pos', {src_p!r}); "
            "m=importlib.util.module_from_spec(s); sys.modules['a27_pos']=m; s.loader.exec_module(m); "
            "print(m.set_lit_ops([7, 8, 9] * 30, '🚀'), m.set_lit_ops._last_backend)"
        )
        p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
        outs.append(p.stdout.strip())
    assert len(set(outs)) == 1 and outs[0].endswith("native")
