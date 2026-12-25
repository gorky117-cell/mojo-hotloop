"""Alpha.36 Phase C generalized compiler intelligence passes and adversarial negative controls."""

from __future__ import annotations

import importlib
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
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


def _extract_native_fn(mojo_text: str, fn_name: str) -> str:
    marker = f"def _native_{fn_name}("
    ro_alt = f"def _native_return_origin_{fn_name}("
    alt = f"def _sptr_{fn_name}("
    out = []
    lines = mojo_text.splitlines()
    for head in (marker, ro_alt, alt):
        for i, line in enumerate(lines):
            if line.startswith(head):
                j = i + 1
                while j < len(lines) and (lines[j].startswith("    ") or lines[j] == "" or lines[j].startswith("@")):
                    if lines[j].startswith("def ") or lines[j].startswith("@"):
                        break
                    j += 1
                out.append("\n".join(lines[i:j]))
                break
    return "\n".join(out)


_INTEL_SRC = '''
import math
from hotloop import hotloop

# --- Pass C1: Loop-Invariant Membership Hoisting ---

@hotloop(strict=True)
def c1_count_int_hits(queries: list[int], allowed: list[int]) -> int:
    hits: int = 0
    for q in queries:
        if q in allowed:
            hits += 1
    return hits

@hotloop(strict=True)
def c1_count_bool_int_hits(queries: list[int], flags: list[bool]) -> int:
    hits: int = 0
    for q in queries:
        if q not in flags:
            hits += 1
    return hits

@hotloop(strict=True)
def c1_count_str_hits(tokens: list[str], stopwords: list[str]) -> int:
    kept: int = 0
    for tok in tokens:
        if tok not in stopwords:
            kept += 1
    return kept

@hotloop(strict=True)
def c1_local_list_hoist(n: int, m: int) -> int:
    table: list[int] = [i * 3 + 1 for i in range(m)]
    total: int = 0
    for k in range(n):
        if (k * 2 + 1) in table:
            total += k
    return total

@hotloop(strict=True)
def c1_nested_hoist(rows: int, cols: int, allowed: list[int]) -> int:
    hits: int = 0
    for r in range(rows):
        for c in range(cols):
            if (r + c) in allowed:
                hits += 1
    return hits

# C1 Negative Controls
@hotloop(strict=True)
def c1_neg_mutated_append(queries: list[int], seed: int) -> int:
    pool: list[int] = [seed + i for i in range(20)]
    hits: int = 0
    for q in queries:
        if q in pool:
            hits += 1
        pool.append(q)
    return hits

@hotloop(strict=True)
def c1_neg_mutated_subscript(queries: list[int], seed: int) -> int:
    pool: list[int] = [seed + i for i in range(20)]
    hits: int = 0
    for idx in range(len(queries)):
        q: int = queries[idx]
        if q in pool:
            hits += 1
        pool[idx % 20] = q
    return hits

@hotloop(strict=True)
def c1_neg_float_probe_on_int(queries: list[float], n: int) -> int:
    allowed: list[int] = [i + 1 for i in range(n)]
    hits: int = 0
    for q in queries:
        if q in allowed:
            hits += 1
    return hits

@hotloop
def c1_neg_float_nan_membership(queries: list[float], vals: list[float]) -> int:
    hits: int = 0
    for q in queries:
        if q in vals:
            hits += 1
    return hits

# --- Pass C2: Sliding-Window Integer Sum Elimination ---

@hotloop(strict=True)
def c2_max_window_form_a(vals: list[int], w: int) -> int:
    n: int = len(vals)
    if w <= 0 or w > n:
        return 0
    best: int = -9223372036854775807
    for i in range(0, n - w + 1):
        acc: int = 0
        for j in range(i, i + w):
            acc += vals[j]
        acc += 1
        if acc > best:
            best = acc
    return best

@hotloop(strict=True)
def c2_max_window_form_b(vals: list[int], start: int, stop: int, w: int) -> int:
    best: int = 0
    for i in range(start, stop):
        if i % 5 == 2:
            continue
        s: int = 0
        for j in range(w):
            s = s + vals[i + j]
        if s > best:
            best = s
    return best

@hotloop
def c2_window_with_possible_exc(vals: list[int], start: int, stop: int, w: int) -> int:
    total: int = 0
    for i in range(start, stop):
        s: int = 0
        for j in range(i, i + w):
            s += vals[j]
        total += s
    return total

# C2 Negative Controls
@hotloop(strict=True)
def c2_neg_float_window(vals: list[float], w: int) -> float:
    n: int = len(vals)
    if w <= 0 or w > n:
        return 0.0
    best: float = -1e300
    for i in range(n - w + 1):
        acc: float = 0.0
        for j in range(i, i + w):
            acc += vals[j]
        if acc > best:
            best = acc
    return best

@hotloop(strict=True)
def c2_neg_stepped_range(vals: list[int], w: int) -> int:
    n: int = len(vals)
    if w <= 0 or w > n:
        return 0
    total: int = 0
    for i in range(n - w + 1):
        acc: int = 0
        for j in range(i, i + w, 2):
            acc += vals[j]
        total += acc
    return total

@hotloop(strict=True)
def c2_neg_mutated_seq(n: int, w: int) -> int:
    arr: list[int] = [k for k in range(n)]
    total: int = 0
    for i in range(n - w + 1):
        acc: int = 0
        for j in range(i, i + w):
            acc += arr[j]
        arr[0] += 1
        total += acc
    return total

# --- Pass C3: Loop-Invariant len(str) LICM ---

@hotloop(strict=True)
def c3_invariant_str_len(s: str, repeats: int) -> int:
    prefix: str = s[:250] + "!"
    acc: int = 0
    for i in range(repeats):
        if i % len(prefix) == 0:
            acc += len(prefix)
    return acc

@hotloop(strict=True)
def c3_invariant_str_len_while(s: str, repeats: int) -> int:
    token: str = s[:120] + "x"
    i: int = 0
    acc: int = 0
    while i < repeats:
        acc += (len(token) & 7)
        i += 1
    return acc

@hotloop(strict=True)
def c3_neg_mutated_str_len(base: str, repeats: int) -> int:
    cur: str = base[:5]
    acc: int = 0
    for _ in range(repeats):
        acc += len(cur)
        cur = cur + "a"
    return acc
'''


def test_alpha36_compiler_intelligence_and_negative_controls(tmp_path: Path):
    mod = _load_built_module(tmp_path, "intel36_mod", _INTEL_SRC)
    mojo_text = (tmp_path / "fast.mojo").read_text(encoding="utf-8")

    # Verify Codegen Structural Evidence
    assert "_hset_" in _extract_native_fn(mojo_text, "c1_count_int_hits")
    assert "_hset_" in _extract_native_fn(mojo_text, "c1_count_bool_int_hits")
    assert "_hset_" in _extract_native_fn(mojo_text, "c1_count_str_hits")
    assert "_hset_" in _extract_native_fn(mojo_text, "c1_local_list_hoist")
    assert "_hset_" in _extract_native_fn(mojo_text, "c1_nested_hoist")

    # Adversarial C1 negatives MUST NOT emit _hset_
    assert "_hset_" not in _extract_native_fn(mojo_text, "c1_neg_mutated_append")
    assert "_hset_" not in _extract_native_fn(mojo_text, "c1_neg_mutated_subscript")
    assert "_hset_" not in _extract_native_fn(mojo_text, "c1_neg_float_probe_on_int")
    assert "_hset_" not in _extract_native_fn(mojo_text, "c1_neg_float_nan_membership")

    # C2 positive vs negative codegen check
    assert "_sw_acc_" in _extract_native_fn(mojo_text, "c2_max_window_form_a")
    assert "_sw_acc_" in _extract_native_fn(mojo_text, "c2_max_window_form_b")
    assert "_sw_acc_" in _extract_native_fn(mojo_text, "c2_window_with_possible_exc")
    assert "_sw_acc_" not in _extract_native_fn(mojo_text, "c2_neg_float_window")
    assert "_sw_acc_" not in _extract_native_fn(mojo_text, "c2_neg_stepped_range")
    assert "_sw_acc_" not in _extract_native_fn(mojo_text, "c2_neg_mutated_seq")

    # C3 positive vs negative codegen check
    assert "_licm_len_" in _extract_native_fn(mojo_text, "c3_invariant_str_len")
    assert "_licm_len_" in _extract_native_fn(mojo_text, "c3_invariant_str_len_while")
    assert "_licm_len_" not in _extract_native_fn(mojo_text, "c3_neg_mutated_str_len")

    # --- Runtime Correctness & Parity Checks ---
    # C1 Int & NumPy & Strided
    for qs, al in [
        ([], [1, 2, 3]),
        ([1, 2], list(range(30))),
        (list(range(20)), [1, 5]),
        (list(range(0, 600, 3)), list(range(100, 350))),
    ]:
        assert mod.c1_count_int_hits(qs, al) == mod.c1_count_int_hits.__wrapped__(qs, al)
        assert hl.inspect_dispatch(mod.c1_count_int_hits)["last_backend"] == "native"

    arr_q = np.arange(0, 600, dtype=np.int64)[::2]
    arr_a = np.arange(50, 450, dtype=np.int64)[::2]
    assert mod.c1_count_int_hits(arr_q, arr_a) == mod.c1_count_int_hits.__wrapped__(arr_q.tolist(), arr_a.tolist())
    assert hl.inspect_dispatch(mod.c1_count_int_hits)["last_backend"] == "native"

    # C1 Bool-Int exact equivalence (True==1, False==0)
    assert mod.c1_count_bool_int_hits([0, 1, 2, -1] * 4, [False] * 20) == mod.c1_count_bool_int_hits.__wrapped__([0, 1, 2, -1] * 4, [False] * 20)
    assert mod.c1_count_bool_int_hits([0, 1, 2, 3] * 5, [True] * 20) == mod.c1_count_bool_int_hits.__wrapped__([0, 1, 2, 3] * 5, [True] * 20)

    # C1 Str & Unicode
    toks = [f"w_{i % 60}" if i % 4 else "émoji_\U0001f600" for i in range(200)]
    stops = [f"w_{i}" for i in range(0, 50, 2)] + ["émoji_\U0001f600"]
    assert mod.c1_count_str_hits(toks, stops) == mod.c1_count_str_hits.__wrapped__(toks, stops)

    # C1 Local list & nested loop
    assert mod.c1_local_list_hoist(120, 40) == mod.c1_local_list_hoist.__wrapped__(120, 40)
    assert mod.c1_nested_hoist(12, 12, list(range(0, 40, 2))) == mod.c1_nested_hoist.__wrapped__(12, 12, list(range(0, 40, 2)))

    # C1 Negative runtime parity (mutated, aliased, float probe, NaN)
    assert mod.c1_neg_mutated_append([1, 2, 3, 21, 5], 1) == mod.c1_neg_mutated_append.__wrapped__([1, 2, 3, 21, 5], 1)
    assert mod.c1_neg_mutated_subscript([10, 5, 10, 30], 4) == mod.c1_neg_mutated_subscript.__wrapped__([10, 5, 10, 30], 4)
    assert mod.c1_neg_float_probe_on_int([1.0, 1.5, 2.0, float("nan")], 20) == 2
    nan_val = float("nan")
    assert mod.c1_neg_float_nan_membership([nan_val, 1.0], [nan_val, 2.0]) == 1

    # C2 Sliding Window Parity + Edge Cases + Exceptions
    vals = [((i * 17) % 53) - 25 for i in range(300)]
    for w in (0, 1, 7, 8, 9, 40, 300, 301):
        assert mod.c2_max_window_form_a(vals, w) == mod.c2_max_window_form_a.__wrapped__(vals, w)
    assert mod.c2_max_window_form_b(vals, 0, 250, 12) == mod.c2_max_window_form_b.__wrapped__(vals, 0, 250, 12)
    assert mod.c2_max_window_form_b(vals, 10, 10, 12) == 0

    # NumPy int64 + strided view for C2
    np_vals = np.array(vals, dtype=np.int64)[::2]
    assert mod.c2_max_window_form_a(np_vals, 16) == mod.c2_max_window_form_a.__wrapped__(np_vals.tolist(), 16)

    # C2 Exception & Overflow parity
    with pytest.raises(IndexError):
        mod.c2_window_with_possible_exc([1, 2, 3, 4], 0, 10, 12)
    huge_vals = [2**62] * 12 + [-(2**62)] * 4
    assert mod.c2_window_with_possible_exc(huge_vals, 0, 3, 10) == mod.c2_window_with_possible_exc.__wrapped__(huge_vals, 0, 3, 10)

    # C2 Negatives parity
    fvals = [0.1 * ((i * 7) % 13) for i in range(60)]
    assert mod.c2_neg_float_window(fvals, 12) == mod.c2_neg_float_window.__wrapped__(fvals, 12)
    assert mod.c2_neg_stepped_range(vals[:60], 10) == mod.c2_neg_stepped_range.__wrapped__(vals[:60], 10)
    assert mod.c2_neg_mutated_seq(60, 10) == mod.c2_neg_mutated_seq.__wrapped__(60, 10)

    # C3 Invariant len(str) LICM parity
    u_txt = "café_\U0001f600_" * 60
    assert mod.c3_invariant_str_len(u_txt, 300) == mod.c3_invariant_str_len.__wrapped__(u_txt, 300)
    assert mod.c3_invariant_str_len_while(u_txt, 300) == mod.c3_invariant_str_len_while.__wrapped__(u_txt, 300)
    assert mod.c3_neg_mutated_str_len(u_txt, 20) == mod.c3_neg_mutated_str_len.__wrapped__(u_txt, 20)

    # Quick Performance Sanity (O(N*M) -> O(N+M) & O(N*W) -> O(N))
    big_q = list(range(2000))
    big_a = list(range(0, 2000, 3))
    t0 = time.perf_counter_ns()
    r_nat = mod.c1_count_int_hits(big_q, big_a)
    t_nat = time.perf_counter_ns() - t0
    t1 = time.perf_counter_ns()
    r_py = mod.c1_count_int_hits.__wrapped__(big_q, big_a)
    t_py = time.perf_counter_ns() - t1
    assert r_nat == r_py
    assert t_py > t_nat * 5, f"Expected >=5x speedup on C1, got {t_py / max(t_nat, 1):.2f}x"


def test_alpha36_compiler_intel_non_avx2(tmp_path: Path):
    mod_file = tmp_path / "intel36_noavx.py"
    mod_file.write_text(_INTEL_SRC, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, b.stderr
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check_py = (
        f"import sys, numpy as np; sys.path.insert(0, {str(tmp_path)!r}); "
        "import intel36_noavx as m; "
        "assert m.c1_count_int_hits(list(range(100)), list(range(0, 80, 2))) == 40; "
        "assert m.c1_count_str_hits(['a','b']*20, [f's{i}' for i in range(20)]+['a']) == 20; "
        "assert m.c2_max_window_form_a(list(range(100)), 12) == m.c2_max_window_form_a.__wrapped__(list(range(100)), 12); "
        "assert m.c3_invariant_str_len('abcé'*90, 50) == m.c3_invariant_str_len.__wrapped__('abcé'*90, 50)"
    )
    run = subprocess.run([sys.executable, "-c", check_py], env=env, capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr
