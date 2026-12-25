"""Alpha.39 Phase D tests: Pass C8 (O(1) arith-sum-squares) and Pass C9 (lazy O(N+M) loop-invariant list.count histogram)."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import hotloop as hl

_INTEL39_SRC = '''
from hotloop import hotloop

# Pass C8: O(1) closed-form arithmetic sum-of-squares
@hotloop
def c8_sum_sq_stop(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * i
    return acc

@hotloop
def c8_sum_sq_range_pow(start: int, stop: int) -> int:
    acc: int = 7
    for i in range(start, stop):
        acc += i ** 2
    return acc

@hotloop
def c8_sum_sq_assign_comm(start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop, 1):
        acc = (i * i) + acc
    return acc

# Pass C8 adversarial negatives (MUST NOT emit var _asq_lo128)
@hotloop
def c8_neg_step_two(start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop, 2):
        acc += i * i
    return acc

@hotloop
def c8_neg_cube(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * i * i
    return acc

@hotloop
def c8_neg_with_else(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * i
    else:
        acc += 42
    return acc

@hotloop
def c8_neg_cond(n: int) -> int:
    acc: int = 0
    for i in range(n):
        if i % 2 == 0:
            acc += i * i
    return acc

@hotloop
def c8_neg_leaked_i(n: int) -> int:
    acc: int = 0
    i: int = -1
    for i in range(n):
        acc += i * i
    return acc + i

# Pass C9: lazy O(N+M) loop-invariant list.count histogram hoisting
@hotloop(force_native=True)
def c9_count_int(data: list[int], queries: list[int]) -> int:
    total: int = 0
    for q in queries:
        total += data.count(q)
    return total

@hotloop(force_native=True)
def c9_count_int_gated(data: list[int], queries: list[int]) -> int:
    total: int = 0
    for q in queries:
        if q > 0:
            total += data.count(q)
    return total

@hotloop(force_native=True)
def c9_count_bool_int(flags: list[bool], queries: list[int]) -> int:
    total: int = 0
    for q in queries:
        total += flags.count(q)
    return total

@hotloop(force_native=True)
def c9_count_str(tokens: list[str], queries: list[str]) -> int:
    total: int = 0
    for q in queries:
        total += tokens.count(q)
    return total

# Pass C9 adversarial negative (mutated seq MUST NOT emit var _fhist_done)
@hotloop
def c9_neg_mutated(data: list[int], queries: list[int]) -> int:
    total: int = 0
    for q in queries:
        total += data.count(q)
        data.append(q)
    return total

# Pass C9 lazy short-circuit (emits var _fhist_done INSIDE if _bo_ branch)
@hotloop(force_native=True)
def c9_lazy_short_circuit(data: list[int], queries: list[int]) -> int:
    total: int = 0
    for q in queries:
        if q > 0 and data.count(q) > 0:
            total += 1
    return total
'''

# Add numpy import at top properly
_INTEL39_SRC = "import numpy as np\n" + _INTEL39_SRC


def _compile_intel39(tmp_path: Path):
    src = tmp_path / "intel39_mod.py"
    src.write_text(_INTEL39_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert r.returncode == 0, f"build failed:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    spec = importlib.util.spec_from_file_location("intel39_mod", str(src))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["intel39_mod"] = mod
    spec.loader.exec_module(mod)
    mojo_text = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    return src, mod, mojo_text


def _fn_body(mojo_text: str, fn_name: str) -> str:
    marker = f"def _native_{fn_name}("
    idx = mojo_text.find(marker)
    if idx < 0:
        marker = f"def _native_return_origin_{fn_name}("
        idx = mojo_text.find(marker)
    assert idx >= 0, f"{marker} not found in generated Mojo"
    nxt = mojo_text.find("\ndef _native_", idx + len(marker))
    return mojo_text[idx:nxt] if nxt >= 0 else mojo_text[idx:]


def test_alpha39_pass_c8_c9_codegen_and_parity(tmp_path: Path):
    src, mod, mojo_text = _compile_intel39(tmp_path)

    # Pass C8 positive codegen
    for nm in ("c8_sum_sq_stop", "c8_sum_sq_range_pow", "c8_sum_sq_assign_comm"):
        assert "var _asq_lo128" in _fn_body(mojo_text, nm), f"Pass C8 did not fire on {nm}"

    # Pass C8 negative controls
    for nm in ("c8_neg_step_two", "c8_neg_cube", "c8_neg_with_else", "c8_neg_cond"):
        assert "var _asq_lo128" not in _fn_body(mojo_text, nm), f"Pass C8 wrongly fired on {nm}"
    assert "def _native_c8_neg_leaked_i(" not in mojo_text, "Escaped loop target should be rejected"

    # Pass C8 parity: empty, positive, negative, cross-zero, comm, overflow
    assert mod.c8_sum_sq_stop(0) == 0
    assert mod.c8_sum_sq_stop(-5) == 0
    assert mod.c8_sum_sq_stop(10) == sum(i * i for i in range(10))
    assert mod.c8_sum_sq_stop(1000) == sum(i * i for i in range(1000))
    assert mod.c8_sum_sq_stop(100_000) == sum(i * i for i in range(100_000))
    assert mod.c8_sum_sq_range_pow(5, 5) == 7
    assert mod.c8_sum_sq_range_pow(10, 3) == 7
    assert mod.c8_sum_sq_range_pow(-50, 0) == 7 + sum(i * i for i in range(-50, 0))
    assert mod.c8_sum_sq_range_pow(-50, 1) == 7 + sum(i * i for i in range(-50, 1))
    assert mod.c8_sum_sq_range_pow(-50, 75) == 7 + sum(i * i for i in range(-50, 75))
    assert mod.c8_sum_sq_range_pow(20, 60) == 7 + sum(i * i for i in range(20, 60))
    assert mod.c8_sum_sq_assign_comm(-30, 40) == sum(i * i for i in range(-30, 40))

    # Pass C8 overflow parity (falls back to exact Python arbitrary-precision result!)
    assert mod.c8_sum_sq_stop(5_000_000) == sum(i * i for i in range(5_000_000))
    assert mod.c8_sum_sq_range_pow(10**10, 10**10 + 3) == 7 + sum(i * i for i in range(10**10, 10**10 + 3))

    # Pass C8 negative controls parity
    assert mod.c8_neg_step_two(-10, 25) == sum(i * i for i in range(-10, 25, 2))
    assert mod.c8_neg_cube(15) == sum(i * i * i for i in range(15))
    assert mod.c8_neg_with_else(10) == sum(i * i for i in range(10)) + 42
    assert mod.c8_neg_cond(20) == sum(i * i for i in range(20) if i % 2 == 0)
    assert mod.c8_neg_leaked_i(5) == sum(i * i for i in range(5)) + 4

    # Pass C9 positive codegen
    for nm in ("c9_count_int", "c9_count_int_gated", "c9_count_bool_int", "c9_count_str"):
        assert "var _fhist_done" in _fn_body(mojo_text, nm), f"Pass C9 did not fire on {nm}"

    # Pass C9 negative control & lazy short-circuit check
    assert "def _native_c9_neg_mutated(" not in mojo_text
    assert "var _fhist_done" in _fn_body(mojo_text, "c9_lazy_short_circuit")
    # Ensure lazy init is emitted inside `if _bo_`, never unconditionally before the branch
    _sc_body = _fn_body(mojo_text, "c9_lazy_short_circuit")
    assert _sc_body.find("if _bo_") < _sc_body.find("if not _fhist_done")

    # Pass C9 parity: small (<16 fallback), large (>=16 hist), empty, missing keys, bool/int, unicode
    big_ints = [i % 17 for i in range(200)]
    q_ints = list(range(-5, 25))
    assert mod.c9_count_int(big_ints, q_ints) == sum(big_ints.count(q) for q in q_ints)
    assert mod.c9_count_int([1, 2, 1, 3], [1, 2, 3, 4]) == 4  # len < 16 fallback
    assert mod.c9_count_int([], q_ints) == 0
    assert mod.c9_count_int(big_ints, []) == 0
    assert mod.c9_count_int_gated(big_ints, [-3, -2, -1, 0]) == 0  # lazy: branch never hit
    assert mod.c9_count_int_gated(big_ints, [-3, 1, 2, 0, 5, 6, 7, 8, 9, 10]) == sum(
        big_ints.count(q) for q in [-3, 1, 2, 0, 5, 6, 7, 8, 9, 10] if q > 0
    )

    flags = [bool(i % 3 == 0) for i in range(64)]
    assert mod.c9_count_bool_int(flags, [0, 1, 2, -1, 0, 1, 0, 1, 1, 0]) == sum(
        flags.count(q) for q in [0, 1, 2, -1, 0, 1, 0, 1, 1, 0]
    )

    tokens = ["café", "🚀", "alpha", "beta", "γ", "café", "🚀", "delta"] * 6
    t_queries = ["café", "🚀", "missing", "γ", "alpha", "beta", "delta", "café", "x"]
    assert mod.c9_count_str(tokens, t_queries) == sum(tokens.count(q) for q in t_queries)

    # Pass C9 negative control parity
    d_mut = [1, 2, 3, 1, 2]
    d_ref = list(d_mut)
    assert mod.c9_neg_mutated(d_mut, [1, 2, 3]) == sum(
        (d_ref.count(q), d_ref.append(q))[0] for q in [1, 2, 3]
    )
    assert d_mut == d_ref
    assert mod.c9_lazy_short_circuit(big_ints, [-2, -1, 0, 1, 2, 99]) == sum(
        1 for q in [-2, -1, 0, 1, 2, 99] if q > 0 and big_ints.count(q) > 0
    )
    assert mod.c9_lazy_short_circuit(big_ints, [-5, -4, -3, -2, -1, 0, -10, -20]) == 0
    # Verify C9 actually executed natively on the forced functions (not silent fallback)
    assert mod.c9_count_int._last_backend == "native"
    assert mod.c9_count_str._last_backend == "native"

    # Verify CLI explain reports Pass C8 and C9 modes
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", str(src), "--json"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    exp = json.loads(r.stdout)
    by_fn = {item["name"]: item for item in exp["functions"]}
    assert "arith-sum-squares-O(1)" in by_fn["c8_sum_sq_stop"]["modes"]
    assert "loop-invariant-count-hist" in by_fn["c9_count_int"]["modes"]

    # Verify under genuine HOTLOOP_NO_AVX2=1
    env = dict(os.environ, HOTLOOP_NO_AVX2="1")
    r_na = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util; "
                f"s=importlib.util.spec_from_file_location('intel39_na', {str(src)!r}); "
                "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); "
                "assert m.c8_sum_sq_range_pow(-20, 30) == 7 + sum(i*i for i in range(-20, 30)); "
                "xs=[i%11 for i in range(120)]; qs=list(range(15)); "
                "assert m.c9_count_int(xs, qs) == sum(xs.count(q) for q in qs); "
                "toks=['α','🚀','ok']*10; "
                "assert m.c9_count_str(toks, ['α','🚀','no']*4) == 80"
            ),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert r_na.returncode == 0, f"NO_AVX2 failed: {r_na.stderr}"
