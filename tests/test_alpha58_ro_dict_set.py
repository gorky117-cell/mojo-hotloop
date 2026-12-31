"""Permanent Alpha.58 tests: read-only dict/set params, cost model, E1/E2/E3 algo selection, F1/F2 fusion, and 64KB AVX2 UTF-8 find."""
from __future__ import annotations

import math
import pathlib
import subprocess
import sys
import typing

import numpy as np
import pytest

from hotloop import _cost_model
from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo

HL = str(pathlib.Path(sys.executable).parent / "hotloop")


def _build(tmp_path: pathlib.Path, mod_name: str, src: str):
    p = tmp_path / f"{mod_name}.py"
    p.write_text(src, encoding="utf-8")
    r = subprocess.run([HL, "build", str(p)], capture_output=True, text=True)
    assert r.returncode == 0, f"build failed:\n{r.stdout}\n{r.stderr}"
    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    ex = subprocess.run([HL, "explain", str(p)], capture_output=True, text=True)
    sys.path.insert(0, str(tmp_path))
    try:
        mod = __import__(mod_name)
    finally:
        sys.path.remove(str(tmp_path))
    return mod, mojo_src, ex.stdout


def test_alpha58_ro_dict_set_semantics_and_snapshot(tmp_path: pathlib.Path) -> None:
    src = """
import typing
from hotloop import hotloop

@hotloop(force_native=True)
def d_ii_get_sum(d: dict[int, int], qs: list[int]) -> int:
    total = 0
    for q in qs:
        total += d.get(q, -1)
    return total

@hotloop(force_native=True)
def d_ii_idx_sum(d: dict[int, int], qs: list[int]) -> int:
    total = 0
    for q in qs:
        total += d[q]
    return total

@hotloop(force_native=True)
def d_ii_bare(d: dict[int, int], k: int) -> int:
    return d[k]

@hotloop(force_native=True)
def d_ii_arith(d: dict[int, int], k: int) -> int:
    return d[k] + 0

@hotloop(force_native=True)
def d_si_get_sum(d: typing.Dict[str, int], qs: list[str]) -> int:
    total = 0
    for q in qs:
        total += d.get(q, 0)
    return total

@hotloop(force_native=True)
def d_if_arith(d: dict[int, float], k: int) -> float:
    return d[k] * 1.0

@hotloop(force_native=True)
def d_if_sum(d: dict[int, float], qs: list[int]) -> float:
    total = 0.0
    for q in qs:
        total += d.get(q, 0.0)
    return total

@hotloop(force_native=True)
def s_i_cnt(s: set[int], qs: list[int]) -> int:
    c = 0
    for q in qs:
        if q in s:
            c += 1
    return c

@hotloop(force_native=True)
def s_s_cnt(s: typing.Set[str], qs: list[str]) -> int:
    c = 0
    for q in qs:
        if q not in s:
            c += 1
    return c

@hotloop(force_native=True)
def d_ii_len_in(d: dict[int, int], k: int) -> int:
    if len(d) == 0 or k not in d:
        return -1
    return d[k] + 0
"""
    mod_name = "a58_core_pyds"
    sys.modules.pop(mod_name, None)
    M, mojo_src, explain = _build(tmp_path, mod_name, src)
    try:
        assert "# hotloop:algo_select:ro_pyds_snap:" in mojo_src
        assert "ro-dict-set-auto-snapshot" in explain
        assert M.d_ii_get_sum({1: 10, 2: 20}, [1, 3, 2, 0]) == 28
        assert M.d_ii_get_sum._last_backend == "native"
        arr = np.array([1, 2, 1], dtype=np.int64)
        assert M.d_ii_idx_sum({1: 10, 2: 20}, arr) == 40
        assert M.d_ii_idx_sum._last_backend == "native"
        # Snapshot path (N=100, K=300 >= 2*N)
        d100 = {i: i * 3 for i in range(100)}
        qs300 = np.array([(i * 7) % 120 for i in range(300)], dtype=np.int64)
        assert M.d_ii_get_sum(d100, qs300) == M.d_ii_get_sum._original(d100, qs300.tolist())
        assert M.d_ii_get_sum._last_backend == "native"
        # Snapshot bailout for bool key, bool value, float key, bigint value
        d_bk = {i: i for i in range(20)}
        d_bk[True] = 999
        assert M.d_ii_get_sum(d_bk, [1] * 60 + [2, 99]) == M.d_ii_get_sum._original(d_bk, [1] * 60 + [2, 99])
        d_bv = {i: i for i in range(20)}
        d_bv[3] = True
        assert M.d_ii_get_sum(d_bv, [3] * 60) == M.d_ii_get_sum._original(d_bv, [3] * 60)
        assert M.d_ii_arith({(1 << 63) - 1: -(1 << 63)}, (1 << 63) - 1) == -(1 << 63)
        assert M.d_ii_arith({1.0: 77}, 1) == 77
        assert M.d_ii_arith({1: 1 << 70}, 1) == (1 << 70)
        # Bare return preserves exact object identity
        big = 987654321
        assert M.d_ii_bare({1: big}, 1) is big
        # KeyError exact arg
        with pytest.raises(KeyError) as ei:
            M.d_ii_idx_sum(d100, [1] * 250 + [999])
        assert ei.value.args == (999,)
        assert M.d_ii_len_in({}, 1) == -1
        assert M.d_ii_len_in({7: 42}, 7) == 42
        # Subclass fallback
        class MyDict(dict):
            pass
        class MySet(set):
            pass
        assert M.d_ii_arith(MyDict({1: 5}), 1) == 5
        assert M.d_ii_arith._last_backend == "python_fallback_semantics"
        assert M.s_i_cnt(MySet({1, 2}), [1, 3]) == 1
        assert M.s_i_cnt._last_backend == "python_fallback_semantics"
        # Evil key raising in __eq__
        class EvilKey:
            def __hash__(self):
                return hash(42)
            def __eq__(self, other):
                if other == 42:
                    raise RuntimeError("boom_eq")
                return False
        with pytest.raises(RuntimeError, match="boom_eq"):
            M.d_ii_arith({EvilKey(): 1}, 42)
        # str keys with empty, NUL, non-ASCII, emoji
        sd = {"": 1, "café": 2, "नमस्ते": 3, "a\x00b": 4, "🚀": 5}
        assert M.d_si_get_sum(sd, ["", "café", "नमस्ते", "a\x00b", "🚀", "miss"]) == 15
        assert M.d_si_get_sum._last_backend == "native"
        # float values with NaN, -0.0, int fallback
        assert math.isnan(M.d_if_arith({1: float("nan")}, 1))
        assert math.copysign(1.0, M.d_if_arith({1: -0.0}, 1)) < 0
        assert M.d_if_sum({1: 1.5, 2: 2.5}, [1, 2, 3]) == 4.0
        # set[int] snapshot + bool/float equivalence + set[str]
        s100 = set(range(0, 200, 2))
        assert M.s_i_cnt(s100, qs300) == M.s_i_cnt._original(s100, qs300.tolist())
        assert M.s_i_cnt({True, False}, [1, 0, 2]) == 2
        assert M.s_i_cnt({1.0}, [1, 2]) == 1
        assert M.s_s_cnt({"café", "नमस्ते", "a\x00b"}, ["café", "x", "a\x00b", "y"]) == 2
    finally:
        sys.modules.pop(mod_name, None)


@pytest.mark.parametrize("code", [
    "def f(d: dict[int, int]) -> int:\n    d[1] = 2\n    return 0\n",
    "def f(d: dict[int, int]) -> int:\n    return d.pop(1)\n",
    "def f(d: dict[int, int]) -> int:\n    d.clear()\n    return 0\n",
    "def f(s: set[int]) -> int:\n    s.add(1)\n    return 0\n",
    "def f(d: dict[int, int]) -> int:\n    a = d\n    return len(a)\n",
    "def f(d: dict[int, int]) -> dict[int, int]:\n    return d\n",
    "def f(s: set[int]) -> int:\n    c = 0\n    for x in s:\n        c += x\n    return c\n",
    "def f(d: dict[int, int], k: int) -> int:\n    return d.get(k)\n",
    "def f(d: dict[str, str]) -> int:\n    return len(d)\n",
    "def f(s: set[float]) -> int:\n    return len(s)\n",
])
def test_alpha58_ro_dict_set_negative_controls(code: str) -> None:
    with pytest.raises(ASTTranspileError):
        transpile_python_to_mojo(code, "neg_ro_pyds")


def test_alpha58_algo_select_fusion_and_utf8_find(tmp_path: pathlib.Path) -> None:
    pol = _cost_model.explain_policy()
    assert pol["index_map"]["min_trip"] >= 32
    assert pol["ro_pyds_snapshot"]["trip_ratio"] == 2
    src = """
from hotloop import hotloop

@hotloop(force_native=True)
def e1_simd_preserved(xs: list[int], t: int) -> int:
    a = 0
    for x in xs:
        if x > 0:
            a += 1
    b = 0
    for x in xs:
        if x > t:
            b += x
    return a + b

@hotloop(force_native=True)
def e2_rank_sum(vocab: list[int], qs: list[int]) -> int:
    total = 0
    for q in qs:
        total += vocab.index(q)
    return total

@hotloop(force_native=True)
def f1_pc_sum(xs: list[int], lo: int) -> int:
    tmp = [x * 2 + 1 for x in xs if x >= lo]
    return sum(tmp)

@hotloop(force_native=True)
def f1_pc_max(xs: list[int], lo: int) -> int:
    tmp = [x * 3 - 2 for x in xs if x > lo]
    return max(tmp)

@hotloop(force_native=True)
def f1_pc_len(xs: list[int], lo: int) -> int:
    tmp = [x + 1 for x in xs if x > lo]
    return len(tmp)

@hotloop(force_native=True)
def f2_shared_pred_bit(xs: list[int], t: int) -> int:
    c = 0
    for x in xs:
        if x > t and (x & 7) == 3:
            c += 1
    s = 0
    for x in xs:
        if x > t and (x & 7) == 3:
            s += x
    return c + s

@hotloop(force_native=True)
def h_hindi_span(s: str, a: str, b: str) -> int:
    i = s.find(a)
    if i < 0:
        return -1
    j = s.find(b, i + len(a))
    return -1 if j < 0 else j - i
"""
    mod_name = "a58_efh_mod"
    sys.modules.pop(mod_name, None)
    M, mojo_src, explain = _build(tmp_path, mod_name, src)
    try:
        # E1: ptr overload must NOT emit f57_loop_fused (preserves AVX2 SIMD!)
        ptr_idx = mojo_src.index("def _ptr_e1_simd_preserved(")
        ptr_end = mojo_src.index("\ndef ", ptr_idx + 1)
        ptr_body = mojo_src[ptr_idx:ptr_end]
        assert "# hotloop:f57_loop_fused:" not in ptr_body
        # E2: index-map threshold >= 32
        assert ">= 32) and (" in mojo_src
        # F1: producer-consumer fusion
        assert (mojo_src.count("# hotloop:f58_prod_cons_fused:") >= 3) or ("# hotloop:c35_local_comp_fused:" in mojo_src and mojo_src.count("# hotloop:c15_fused_comp:") >= 3)
        assert ("producer-consumer-fusion" in explain) or ("local-comp-producer-fused" in explain) or (explain.count("fused-comp-reduction") >= 3)
        # Execute & verify parity
        arr = np.arange(-500, 500, dtype=np.int64)
        assert M.e1_simd_preserved(arr, 10) == M.e1_simd_preserved._original(arr.tolist(), 10)
        vocab = list(range(100))
        assert M.e2_rank_sum(vocab, [0, 5, 10, 99]) == M.e2_rank_sum._original(vocab, [0, 5, 10, 99])
        assert M.e2_rank_sum(vocab, list(range(50))) == M.e2_rank_sum._original(vocab, list(range(50)))
        assert M.f1_pc_sum(arr, 0) == M.f1_pc_sum._original(arr.tolist(), 0)
        assert M.f1_pc_max(arr, 0) == M.f1_pc_max._original(arr.tolist(), 0)
        assert M.f1_pc_len(arr, 0) == M.f1_pc_len._original(arr.tolist(), 0)
        assert M.f2_shared_pred_bit(arr, 0) == M.f2_shared_pred_bit._original(arr.tolist(), 0)
        # H: 64KB AVX2 UTF-8 find + adversarial false-positive bailout to memmem
        hi_txt = ("नमस्ते दुनिया " * 200) + "END"
        assert M.h_hindi_span(hi_txt, "दुनिया", "END") == M.h_hindi_span._original(hi_txt, "दुनिया", "END")
        assert M.h_hindi_span(hi_txt, "दुनिया", "ZZZ") == -1
        adv = ("a" * 10000) + "X"
        assert M.h_hindi_span(adv, "a" * 4 + "b", "X") == -1
        assert M.h_hindi_span(adv, "aaaX", "Z") == -1
        # Check huge >64KB fallback to memmem
        big_hi = ("नमस्ते दुनिया " * 3000) + "END"
        assert M.h_hindi_span(big_hi, "दुनिया", "END") == M.h_hindi_span._original(big_hi, "दुनिया", "END")
    finally:
        sys.modules.pop(mod_name, None)
