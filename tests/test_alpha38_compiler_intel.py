"""Alpha.38 Phase D tests: fast UInt64 comb/perm, Pass C6 (O(1) arith-range-sum), Pass C7 (lazy str query hoisting)."""
import importlib.util
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

import hotloop as hl

_INTEL38_SRC = '''
import math
from hotloop import hotloop

# Fast UInt64 comb/perm
@hotloop
def c38_comb_sum(n: int) -> int:
    total: int = 0
    for k in range(n + 1):
        total += math.comb(n, k)
    return total

@hotloop
def c38_perm_sum(n: int, max_k: int) -> int:
    total: int = 0
    for k in range(max_k + 1):
        total += math.perm(n, k)
    return total

# Pass C6: O(1) closed-form arithmetic range summation
@hotloop
def c6_sum_stop(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i
    return acc

@hotloop
def c6_sum_range_step(start: int, stop: int, step: int) -> int:
    acc: int = 10
    for i in range(start, stop, step):
        acc = acc + i
    return acc

@hotloop
def c6_sum_neg_step(start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop, -3):
        acc += i
    return acc

# Pass C6 adversarial negatives (MUST NOT emit var _ar_cnt)
@hotloop
def c6_neg_scaled(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * 2
    return acc

@hotloop
def c6_neg_step_zero(n: int) -> int:
    acc: int = 0
    for i in range(0, n, 0):
        acc += i
    return acc

@hotloop
def c6_neg_with_else(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i
    else:
        acc += 99
    return acc

@hotloop
def c6_neg_leaked_i(n: int) -> int:
    acc: int = 0
    i: int = -1
    for i in range(n):
        acc += i
    return acc + i

# Pass C7: Lazy loop-invariant str.count / find / rfind hoisting
@hotloop
def c7_str_query_score(xs: list[int], doc: str) -> int:
    total: int = 0
    for x in xs:
        total += x + doc.count("ERR") + doc.find("WARN") + doc.rfind("OK")
    return total

@hotloop
def c7_str_query_cond(xs: list[int], doc: str, flag: bool) -> int:
    total: int = 0
    for x in xs:
        if flag:
            total += x + doc.count("abc")
    return total

# Pass C7 adversarial negatives (MUST NOT emit _slicm_done_)
@hotloop
def c7_neg_mutated_str(xs: list[int], doc: str) -> int:
    cur: str = doc
    total: int = 0
    for x in xs:
        total += cur.count("a")
        if x == 1:
            cur = cur + "a"
    return total

@hotloop
def c7_neg_bounded_count(xs: list[int], doc: str) -> int:
    total: int = 0
    for x in xs:
        total += x + doc.count("a", 1)
    return total

@hotloop
def c7_neg_var_needle(xs: list[int], doc: str, needle: str) -> int:
    total: int = 0
    for x in xs:
        total += x + doc.count(needle)
    return total
'''


def _extract_native_fn(mojo_text: str, name: str) -> str:
    marker = f"def _native_{name}("
    i = mojo_text.find(marker)
    if i < 0:
        marker = f"def _native_return_origin_{name}("
        i = mojo_text.find(marker)
    assert i >= 0, f"missing {marker}"
    j = mojo_text.find("\ndef ", i + len(marker))
    return mojo_text[i:] if j < 0 else mojo_text[i:j]


def _load_built_module(tmp_path: Path, name: str, src: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(src, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    spec = importlib.util.spec_from_file_location(name, mod_file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha38_compiler_intelligence_and_negatives(tmp_path: Path):
    mod = _load_built_module(tmp_path, "intel38_mod", _INTEL38_SRC)
    mojo_text = (tmp_path / "fast.mojo").read_text(encoding="utf-8")

    # Codegen checks for Pass C6
    assert "var _ar_cnt" in _extract_native_fn(mojo_text, "c6_sum_stop")
    assert "var _ar_cnt" in _extract_native_fn(mojo_text, "c6_sum_range_step")
    assert "var _ar_cnt" in _extract_native_fn(mojo_text, "c6_sum_neg_step")
    assert "var _ar_cnt" not in _extract_native_fn(mojo_text, "c6_neg_scaled")
    assert "var _ar_cnt" not in _extract_native_fn(mojo_text, "c6_neg_step_zero")
    assert "var _ar_cnt" not in _extract_native_fn(mojo_text, "c6_neg_with_else")
    assert "def _native_c6_neg_leaked_i(" not in mojo_text

    # Codegen checks for Pass C7
    assert _extract_native_fn(mojo_text, "c7_str_query_score").count("var _slicm_done_") == 3
    assert "var _slicm_done_" in _extract_native_fn(mojo_text, "c7_str_query_cond")
    assert "_slicm_done_" not in _extract_native_fn(mojo_text, "c7_neg_mutated_str")
    assert "_slicm_done_" not in _extract_native_fn(mojo_text, "c7_neg_bounded_count")
    assert "_slicm_done_" not in _extract_native_fn(mojo_text, "c7_neg_var_needle")

    # Fast UInt64 comb/perm parity & overflow
    for n in (0, 1, 5, 10, 20, 30, 50, 60):
        assert mod.c38_comb_sum(n) == (1 << n)
        assert hl.inspect_dispatch(mod.c38_comb_sum)["last_backend"] == "native"
    # Overflow falls back cleanly to exact Python arbitrary precision
    assert mod.c38_comb_sum(66) == (1 << 66)
    assert mod.c38_perm_sum(12, 6) == mod.c38_perm_sum.__wrapped__(12, 6)
    assert mod.c38_perm_sum(20, 5) == mod.c38_perm_sum.__wrapped__(20, 5)
    assert mod.c38_perm_sum(25, 20) == mod.c38_perm_sum.__wrapped__(25, 20)

    # Pass C6 runtime parity (including huge O(1) N, negative steps, empty, runtime step==0, overflow)
    for n in (-5, 0, 1, 2, 100, 1_000_000):
        assert mod.c6_sum_stop(n) == mod.c6_sum_stop.__wrapped__(n)
        assert hl.inspect_dispatch(mod.c6_sum_stop)["last_backend"] == "native"
    assert mod.c6_sum_stop(100_000_000) == (100_000_000 * 99_999_999) // 2
    for st, sp, dp in [(0, 10, 1), (3, 50, 7), (-20, 30, 4), (50, 10, 3), (50, 10, -3), (10, -25, -5), (-5, -5, -1)]:
        assert mod.c6_sum_range_step(st, sp, dp) == mod.c6_sum_range_step.__wrapped__(st, sp, dp)
    with pytest.raises(ValueError):
        mod.c6_sum_range_step(0, 10, 0)
    with pytest.raises(ValueError):
        mod.c6_neg_step_zero(5)
    assert mod.c6_sum_neg_step(100, -10) == mod.c6_sum_neg_step.__wrapped__(100, -10)
    # Overflow parity on C6 (falls back to Python exact int in only 20 iterations!)
    assert mod.c6_sum_range_step(10**18, 10**18 + 20, 1) == mod.c6_sum_range_step.__wrapped__(10**18, 10**18 + 20, 1)

    # C6 negatives
    assert mod.c6_neg_scaled(25) == mod.c6_neg_scaled.__wrapped__(25)
    assert mod.c6_neg_with_else(15) == mod.c6_neg_with_else.__wrapped__(15)
    assert mod.c6_neg_leaked_i(10) == mod.c6_neg_leaked_i.__wrapped__(10)

    # Pass C7 runtime parity
    doc = "INFO start WARN a ERR b ERR c WARN d OK end " * 20
    xs = list(range(50))
    assert mod.c7_str_query_score(xs, doc) == mod.c7_str_query_score.__wrapped__(xs, doc)
    assert hl.inspect_dispatch(mod.c7_str_query_score)["last_backend"] == "native"
    assert mod.c7_str_query_score([], "") == 0
    assert mod.c7_str_query_cond(xs, doc, False) == 0
    assert mod.c7_str_query_cond(xs, doc, True) == mod.c7_str_query_cond.__wrapped__(xs, doc, True)
    # Non-ASCII fallback safety
    u_doc = "Café ERR WARN OK " * 10
    assert mod.c7_str_query_score(xs, u_doc) == mod.c7_str_query_score.__wrapped__(xs, u_doc)

    # C7 negatives
    assert mod.c7_neg_mutated_str([1, 2, 3], "ababa") == mod.c7_neg_mutated_str.__wrapped__([1, 2, 3], "ababa")
    assert mod.c7_neg_bounded_count(xs, doc) == mod.c7_neg_bounded_count.__wrapped__(xs, doc)
    assert mod.c7_neg_var_needle(xs, doc, "ERR") == mod.c7_neg_var_needle.__wrapped__(xs, doc, "ERR")

    # Verify CLI explain attributes Pass C6 & C7
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    ex = subprocess.run([hotloop_bin, "explain", "--json", str(tmp_path / "intel38_mod.py")], capture_output=True, text=True, check=True)
    by_fn = {fn["name"]: fn.get("modes", []) for fn in json.loads(ex.stdout)["functions"]}
    assert "arith-range-sum-O(1)" in by_fn["c6_sum_stop"]
    assert "loop-invariant-str-query" in by_fn["c7_str_query_score"]


def test_alpha38_compiler_intel_non_avx2(tmp_path: Path):
    mod_file = tmp_path / "intel38_noavx.py"
    mod_file.write_text(_INTEL38_SRC, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, b.stderr
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check_py = (
        f"import sys; sys.path.insert(0, {str(tmp_path)!r}); "
        "import intel38_noavx as m; "
        "assert m.c38_comb_sum(30) == (1 << 30); "
        "assert m.c6_sum_stop(1_000_000) == (1_000_000 * 999_999) // 2; "
        "assert m.c7_str_query_score(list(range(20)), 'ERR WARN OK ' * 10) == m.c7_str_query_score.__wrapped__(list(range(20)), 'ERR WARN OK ' * 10)"
    )
    r = subprocess.run([sys.executable, "-c", check_py], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
