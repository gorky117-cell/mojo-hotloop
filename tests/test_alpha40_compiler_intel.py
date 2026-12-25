"""Alpha.40 Phase F/G tests: GCD-free math.comb (n<=61), lzcnt math.isqrt, Pass C10 (O(1) arith-sum-cubes),
Pass C11 (lazy loop-invariant str predicate hoisting), and Latin-1 AVX2/SWAR direct Unicode fill."""
import importlib.util
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

_INTEL40_SRC = '''
import math
from hotloop import hotloop

# Fast GCD-free math.comb (n <= 61) & r == 2 (n > 61) & lzcnt math.isqrt
@hotloop
def f40_comb_sum(n: int) -> int:
    t: int = 0
    for k in range(n + 1):
        t += math.comb(n, k)
    return t

@hotloop
def f40_comb_pair(n: int) -> int:
    return math.comb(n, 2)

@hotloop
def f40_isqrt(n: int) -> int:
    return math.isqrt(n)

# Pass C10: O(1) closed-form arithmetic sum-of-cubes (Nicomachus)
@hotloop
def c10_sum_cb_stop(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * i * i
    return acc

@hotloop
def c10_sum_cb_range_pow(start: int, stop: int) -> int:
    acc: int = 11
    for i in range(start, stop):
        acc += i ** 3
    return acc

@hotloop
def c10_sum_cb_comm(start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop, 1):
        acc = (i * i * i) + acc
    return acc

# Pass C10 adversarial negatives
@hotloop
def c10_neg_step_two(start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop, 2):
        acc += i * i * i
    return acc

@hotloop
def c10_neg_with_else(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i ** 3
    else:
        acc += 99
    return acc

@hotloop
def c10_neg_cond(n: int) -> int:
    acc: int = 0
    for i in range(n):
        if i % 2 == 0:
            acc += i * i * i
    return acc

# Pass C11: lazy loop-invariant 0-arg str predicate hoisting
@hotloop(force_native=True)
def c11_pred_score(xs: list[int], tag: str) -> int:
    total: int = 0
    for x in xs:
        if tag.isalpha():
            total += x
        if tag.isdigit():
            total += x * 2
        if tag.istitle():
            total += 3
    return total

@hotloop(force_native=True)
def c11_pred_gated(xs: list[int], tag: str) -> int:
    total: int = 0
    for x in xs:
        if x > 1000 and tag.isupper():
            total += x
    return total

@hotloop
def c11_neg_mutated(xs: list[int], tag: str) -> int:
    total: int = 0
    for x in xs:
        if tag.isalpha():
            total += x
        tag = "123"
    return total
'''


def _compile(tmp_path: Path):
    src = tmp_path / "intel40_mod.py"
    src.write_text(_INTEL40_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)],
        capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0, f"build failed:\n{r.stdout}\n{r.stderr}"
    spec = importlib.util.spec_from_file_location("intel40_mod", str(src))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["intel40_mod"] = mod
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return src, mod, (tmp_path / "fast.mojo").read_text(encoding="utf-8")


def _fn_body(mojo_text: str, fn_name: str) -> str:
    marker = f"def _native_{fn_name}("
    idx = mojo_text.find(marker)
    if idx < 0:
        marker = f"def _native_return_origin_{fn_name}("
        idx = mojo_text.find(marker)
    assert idx >= 0, f"{marker} missing"
    nxt = mojo_text.find("\ndef _native_", idx + len(marker))
    return mojo_text[idx:nxt] if nxt >= 0 else mojo_text[idx:]


def test_alpha40_comb_isqrt_c10_c11_and_noavx2(tmp_path: Path):
    src, mod, mojo_text = _compile(tmp_path)

    # GCD-free comb + r==2 + isqrt parity
    for n in (0, 1, 2, 10, 25, 30, 50, 61):
        assert mod.f40_comb_sum(n) == (1 << n), n
    for n in (2, 10, 61, 62, 1000, 1_000_000, 4_294_967_296):
        assert mod.f40_comb_pair(n) == math.comb(n, 2), n
    assert mod.f40_comb_pair(5_000_000_000) == math.comb(5_000_000_000, 2)  # overflow fallback
    for n in (0, 1, 2, 3, 15, 16, 17, 10**12, 2**63 - 1):
        assert mod.f40_isqrt(n) == math.isqrt(n), n

    # Pass C10 codegen + negatives
    for nm in ("c10_sum_cb_stop", "c10_sum_cb_range_pow", "c10_sum_cb_comm"):
        assert "var _acb_lo128" in _fn_body(mojo_text, nm), f"C10 missed {nm}"
    for nm in ("c10_neg_step_two", "c10_neg_with_else", "c10_neg_cond"):
        assert "var _acb_lo128" not in _fn_body(mojo_text, nm), f"C10 wrongly hit {nm}"

    # Pass C10 parity (empty, pos, neg, cross-zero, symmetric cancellation, overflow)
    assert mod.c10_sum_cb_stop(0) == 0
    assert mod.c10_sum_cb_stop(-5) == 0
    assert mod.c10_sum_cb_stop(100) == sum(i**3 for i in range(100))
    assert mod.c10_sum_cb_range_pow(5, 5) == 11
    assert mod.c10_sum_cb_range_pow(-30, 0) == 11 + sum(i**3 for i in range(-30, 0))
    assert mod.c10_sum_cb_range_pow(-30, 1) == 11 + sum(i**3 for i in range(-30, 1))
    assert mod.c10_sum_cb_range_pow(-30, 31) == 11  # exact antisymmetric cancellation!
    assert mod.c10_sum_cb_range_pow(-20, 45) == 11 + sum(i**3 for i in range(-20, 45))
    assert mod.c10_sum_cb_comm(-15, 25) == sum(i**3 for i in range(-15, 25))
    assert mod.c10_sum_cb_stop(100_000) == sum(i**3 for i in range(100_000))  # overflow fallback

    # Pass C10 negatives parity
    assert mod.c10_neg_step_two(-10, 20) == sum(i**3 for i in range(-10, 20, 2))
    assert mod.c10_neg_with_else(10) == sum(i**3 for i in range(10)) + 99
    assert mod.c10_neg_cond(12) == sum(i**3 for i in range(12) if i % 2 == 0)

    # Pass C11 codegen + negative + parity
    assert "var _spicm_done" in _fn_body(mojo_text, "c11_pred_score")
    _gb = _fn_body(mojo_text, "c11_pred_gated")
    assert _gb.find("if _bo_") < _gb.find("if not _spicm_done")
    assert "var _spicm_done" not in _fn_body(mojo_text, "c11_neg_mutated")

    xs = list(range(1, 51))
    for tag in ("Hello", "world", "12345", "a1b2", ""):
        exp = sum((x if tag.isalpha() else 0) + (x * 2 if tag.isdigit() else 0) + (3 if tag.istitle() else 0) for x in xs)
        assert mod.c11_pred_score(xs, tag) == exp
        assert mod.c11_pred_score._last_backend == "native"
    assert mod.c11_pred_gated(xs, "ABC") == 0
    assert mod.c11_pred_gated([2000, 10], "ABC") == 2000
    assert mod.c11_neg_mutated([1, 2, 3], "abc") == 1

    # CLI explain check
    r_ex = subprocess.run([sys.executable, "-m", "hotloop.cli", "explain", str(src), "--json"], capture_output=True, text=True, check=True)
    by_fn = {item["name"]: item for item in json.loads(r_ex.stdout)["functions"]}
    assert "arith-sum-cubes-O(1)" in by_fn["c10_sum_cb_stop"]["modes"]
    assert "loop-invariant-str-pred" in by_fn["c11_pred_score"]["modes"]

    # HOTLOOP_NO_AVX2=1 parity
    env = dict(os.environ, HOTLOOP_NO_AVX2="1")
    r_na = subprocess.run(
        [sys.executable, "-c", (
            f"import sys, importlib.util; s=importlib.util.spec_from_file_location('i40_na', {str(src)!r}); "
            "m=importlib.util.module_from_spec(s); sys.modules['i40_na']=m; s.loader.exec_module(m); "
            "assert m.f40_comb_sum(30) == (1<<30); "
            "assert m.f40_isqrt(2**63-1) == 3037000499; "
            "assert m.c10_sum_cb_range_pow(-20, 45) == 11 + sum(i**3 for i in range(-20, 45)); "
            "assert m.c11_pred_score(list(range(10)), 'Hello') == 75; "
            "from examples.pdf_cleaner.original import clean_pdf_text; "
            "from examples.pii_scrubber.original import scrub_pii; "
            "u = ('A'*80 + 'é' + 'B'*80) * 10; "
            "assert clean_pdf_text(u) == clean_pdf_text.__wrapped__(u); "
            "assert scrub_pii(u) == scrub_pii.__wrapped__(u); print('NOAVX2_40_OK')"
        )],
        env=env, capture_output=True, text=True, check=True,
    )
    assert "NOAVX2_40_OK" in r_na.stdout
