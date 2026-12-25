"""Alpha.52 compiler engineering tests:
- Phase B: strictly function-scoped _fn_cache (no same-location distinct-AST contamination)
- Phase D: typing.List/Dict/Set/Tuple normalization, postponed string annotations,
  bounded local empty-dict inference (`d = {}`), and clear parameter diagnostics
- Phase E: analyze_prefix_int_sum with len(immutable_seq) + negative control
- Phase F: short-ASCII (<64B) / boundary / embedded NUL / Unicode parity & live HOTLOOP_NO_AVX2
"""
from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from hotloop.ast_transpiler import ASTTranspileError, MojoASTTranspiler, transpile_python_to_mojo


def test_phase_b_same_location_distinct_ast_isolation():
    src_a = """
def same_loc(xs: list[int]) -> int:
    total = 0
    for i in range(len(xs)):
        total += xs[i]
    return total
"""
    src_b = """
def same_loc(xs: list[int]) -> int:
    total = 0
    for i in range(len(xs)):
        if i == 0:
            xs[0] = 999
        total += xs[i]
    return total
"""
    fn_a = ast.parse(src_a).body[0]
    fn_b = ast.parse(src_b).body[0]
    assert (fn_a.name, fn_a.lineno, fn_a.col_offset, len(fn_a.body)) == (
        fn_b.name, fn_b.lineno, fn_b.col_offset, len(fn_b.body)
    )

    t = MojoASTTranspiler(
        "a52_iso_mod",
        return_origins={
            "same_loc": SimpleNamespace(
                prefix="_ro", slice_list_str=None, scalar=False, returned=False, reason="", tags={}, slots={}
            )
        },
    )
    args = [("xs", "list[int]", "List[Int]", "int")]
    t._transpile_body(fn_a, args, {"xs"}, set())
    assert "xs" in t.immutable_seq_vars
    t._transpile_body(fn_b, args, {"xs"}, set())
    assert "xs" not in t.immutable_seq_vars


def test_phase_d_annotations_empty_dict_and_diagnostics(tmp_path: Path):
    src = '''
import typing
from hotloop import hotloop

@hotloop(force_native=True)
def typing_list_sum(xs: typing.List[int]) -> int:
    return sum(xs)

@hotloop(force_native=True)
def local_str_dict_ann(n: int) -> int:
    d: "dict[int, int]" = {}
    for i in range(n):
        d[i] = i + 1
    return d.get(0, 0) + len(d)

@hotloop(force_native=True)
def local_typing_dict_and_set(words: typing.List[str]) -> int:
    counts: typing.Dict[str, int] = {}
    seen: typing.Set[str] = set()
    for w in words:
        seen.add(w)
        if w in counts:
            counts[w] = counts[w] + 1
        else:
            counts[w] = 1
    return len(seen) + counts.get("a", 0)

@hotloop(force_native=True)
def inferred_empty_dict_int(keys: list[int], vals: list[int]) -> int:
    d = {}
    for i in range(len(keys)):
        k = keys[i]
        if k in d:
            d[k] += vals[i]
        else:
            d[k] = vals[i]
    acc = 0
    for k in d:
        acc += d[k]
    return acc

@hotloop(force_native=True)
def inferred_empty_dict_str(words: list[str], target: str) -> int:
    d = {}
    for w in words:
        if w in d:
            d[w] = d[w] + 1
        else:
            d[w] = 1
    return d.get(target, 0)
'''
    p = tmp_path / "a52_ann.py"
    p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    spec = importlib.util.spec_from_file_location("a52_ann_mod", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a52_ann_mod"] = mod
    spec.loader.exec_module(mod)

    assert mod.typing_list_sum([1, 2, 3, 4]) == 10
    assert mod.local_str_dict_ann(5) == mod.local_str_dict_ann._original(5)
    assert mod.local_typing_dict_and_set(["a", "b", "a", "café"]) == mod.local_typing_dict_and_set._original(["a", "b", "a", "café"])
    assert mod.inferred_empty_dict_int([1, 2, 1, 3], [10, 20, 5, 7]) == 42
    assert mod.inferred_empty_dict_str(["x", "café", "x", "x"], "x") == 3
    assert mod.inferred_empty_dict_str([], "x") == 0

    # Clear diagnostics for unsupported parameter dict/set and un-inferable empty dicts
    # Alpha.58 Phase D now supports exact read-only dict[int,int]/dict[str,int]/dict[int,float]/set[int]/set[str] params;
    # keep unsupported shapes and dict/set returns strictly rejected with the same diagnostic.
    with pytest.raises(ASTTranspileError, match="local variables"):
        transpile_python_to_mojo("def f(d: dict[str, str]) -> int:\n    return len(d)\n", "neg_dp")
    with pytest.raises(ASTTranspileError, match="local variables"):
        transpile_python_to_mojo("def f(s: set[float]) -> int:\n    return len(s)\n", "neg_sp")
    with pytest.raises(ASTTranspileError, match="type annotation"):
        transpile_python_to_mojo("def f(n: int) -> int:\n    d = {}\n    return len(d)\n", "neg_ed1")
    with pytest.raises(ASTTranspileError, match="type annotation"):
        transpile_python_to_mojo("def f(n: int) -> int:\n    d = {}\n    d[0] = n\n    a = d\n    return len(a)\n", "neg_ed2")


def test_phase_e_prefix_sum_len_immutable_seq(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def pfx_len(xs: list[int], thr: int) -> int:
    total = 0
    for i in range(len(xs)):
        s = 0
        for j in range(i + 1):
            s += xs[j]
        if s > thr:
            total += s
    return total

@hotloop(force_native=True)
def pfx_len_neg_mutated(xs: list[int], thr: int) -> int:
    total = 0
    for i in range(len(xs)):
        s = 0
        for j in range(i + 1):
            s += xs[j]
        if i == 0:
            xs[0] = 0
        if s > thr:
            total += s
    return total
'''
    mojo = transpile_python_to_mojo(src, "a52_pfx_len")
    for fn, expect in (("pfx_len", True), ("pfx_len_neg_mutated", False)):
        i = mojo.find(f"def _native_{fn}(")
        if i < 0:
            i = mojo.find(f"def _native_return_origin_{fn}(")
        if i < 0:
            if not expect:
                continue  # Properly restricted to Python-only due to mutation
            raise AssertionError(f"missing native impl for {fn}")
        nxt = mojo.find("\ndef ", i + 10)
        body = mojo[i : nxt if nxt >= 0 else len(mojo)]
        assert ("_pf_val" in body) is expect, f"{fn} expect={expect}"

    p = tmp_path / "a52_pfx_mod.py"
    p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    spec = importlib.util.spec_from_file_location("a52_pfx_mod", str(p))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a52_pfx_mod"] = mod
    spec.loader.exec_module(mod)

    for xs in ([], [5], [-3, 1, 2, -4, 10], list(range(-20, 25))):
        for thr in (-100, 0, 5):
            assert mod.pfx_len(xs, thr) == mod.pfx_len._original(xs, thr)
            assert mod.pfx_len_neg_mutated(list(xs), thr) == mod.pfx_len_neg_mutated._original(list(xs), thr)


def test_phase_f_short_ascii_boundaries_and_live_no_avx2():
    spec = importlib.util.spec_from_file_location(
        "a52_pii_chk", Path(__file__).resolve().parent.parent / "examples" / "pii_scrubber" / "original.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a52_pii_chk"] = mod
    spec.loader.exec_module(mod)

    cases = ["", "\x00", "abc\x00def", "a" * 62 + "é", "a" * 63 + "é", "a" * 64, "Notice: Account card 9859 9256 5463 5169 charged $45.", "café 🚀 4111-1111-1111-1111"]
    cases += ["x" * n for n in range(1, 70)]
    prev = os.environ.get("HOTLOOP_NO_AVX2")
    try:
        for flag in (None, "1"):
            if flag is None:
                os.environ.pop("HOTLOOP_NO_AVX2", None)
            else:
                os.environ["HOTLOOP_NO_AVX2"] = flag
            for s in cases:
                assert mod.scrub_pii(s) == mod.scrub_pii._original(s)
    finally:
        if prev is None:
            os.environ.pop("HOTLOOP_NO_AVX2", None)
        else:
            os.environ["HOTLOOP_NO_AVX2"] = prev
