"""Unseen workload and adversarial regression tests for v0.3.0-alpha.2 optimizations."""

from __future__ import annotations

import importlib.util
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hotloop.backends.mojo import MojoBackend


def _build_and_load(tmp_path: Path, name: str, code: str):
    p = tmp_path / f"{name}.py"
    p.write_text(code, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(str(p), mod_name=p.stem)
    assert ok, msg
    spec = importlib.util.spec_from_file_location(name, str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
        return mod, p.with_name(f"{p.stem}.mojo").read_text(encoding="utf-8")
    finally:
        sys.modules.pop(name, None)


def test_alpha2_seq_min_lens_and_interproc_helper_bounds(tmp_path):
    code = """
from hotloop import hotloop

def _score_digits(ds: list[int]) -> int:
    n: int = len(ds)
    if n != 6:
        return -1
    if ds[0] == 9 and ds[1] == 1:
        return (ds[2] * 1000 + ds[3] * 100 + ds[4] * 10 + ds[5]) % 97
    acc: int = 0
    for i in range(n):
        acc += ds[n - 1 - i] * (i + 1)
    return acc % 10

@hotloop
def parse_protocol(buf: list[int]) -> int:
    n: int = len(buf)
    if n == 4:
        return buf[0] + buf[3]
    elif n == 6 and buf[0] == 9:
        return buf[1] + buf[5]
    elif n == 8 and buf[0] == 7 and buf[1] == 5:
        return buf[2] + buf[7]
    return -1

@hotloop
def extract_token_score(text: str) -> int:
    n: int = len(text)
    total: int = 0
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch >= "0" and ch <= "9":
            ds: list[int] = []
            while i < n:
                c2: str = text[i]
                if c2 >= "0" and c2 <= "9":
                    ds.append(int(c2))
                    i += 1
                else:
                    break
            s: int = _score_digits(ds)
            if s > 0:
                total += s
            continue
        i += 1
    return total

@hotloop
def direct_sum_unbounded(xs: list[int]) -> int:
    n: int = len(xs)
    if n < 2 or n > 4:
        return 0
    tot: int = 0
    for i in range(n):
        tot += xs[i]
    return tot
"""
    mod, mojo_src = _build_and_load(tmp_path, "alpha2_proto_holdout", code)

    # 1. Verify conditional length bounds elided checked indexing in parse_protocol
    ptr_proto = mojo_src.split("def _ptr_parse_protocol")[1].split("\ndef ")[0]
    assert "_checked_pos_list_index" not in ptr_proto
    assert "_checked_list_index" not in ptr_proto

    # 2. Verify unexported helper _ptr__score_digits is non-raising & overflow/bounds clean
    ptr_helper = mojo_src.split("def _ptr__score_digits")[1].split("\ndef ")[0]
    assert ") -> Tuple[Int, Int, Int, Bool]:" in mojo_src
    assert "_checked_" not in ptr_helper

    # O(1) non-loop list function defaults safely to Python unless forced native
    assert mod.parse_protocol([10, 20, 30, 40]) == 50
    assert mod.parse_protocol._last_backend == "python_fallback_slower"

    mod.parse_protocol._force_native = True
    try:
        for arr in ([], [1, 2, 3], [10, 20, 30, 40], [9, 1, 2, 3, 4, 5], [7, 5, 11, 22, 33, 44, 55, 66], [8, 5, 1, 2, 3, 4, 5, 6]):
            assert mod.parse_protocol(arr) == mod.parse_protocol._original(arr)
            assert mod.parse_protocol._last_backend == "native"
    finally:
        mod.parse_protocol._force_native = False

    for txt in (
        "",
        "abc",
        "id=912345; alt=123456; bad=12345",
        "नमस्ते919999🚀654321end",
        "000000 910000",
    ):
        assert mod.extract_token_score(txt) == mod.extract_token_score._original(txt)
        assert mod.extract_token_score._last_backend == "native"

    # Adversarial overflow on exported @hotloop entry must STILL trigger overflow check and Python fallback
    mod.direct_sum_unbounded._force_native = True
    try:
        huge = [10**18, 10**18, 10**18]
        assert mod.direct_sum_unbounded(huge) == mod.direct_sum_unbounded._original(huge)
        assert mod.direct_sum_unbounded._last_backend == "native"
        overflow_vals = [2**62, 2**62, 2**62]
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            got = mod.direct_sum_unbounded(overflow_vals)
        assert got == mod.direct_sum_unbounded._original(overflow_vals)
        assert "overflow" in mod.direct_sum_unbounded._last_backend
    finally:
        mod.direct_sum_unbounded._force_native = False


def test_alpha2_slice_list_ascii_identity_and_str_join(tmp_path):
    code = """
from hotloop import hotloop

@hotloop
def split_fixed_words(text: str, width: int) -> list[str]:
    out: list[str] = []
    if width <= 0:
        return out
    n: int = len(text)
    if n == 0:
        return out
    i: int = 0
    while i < n:
        end: int = i + width
        if end > n:
            end = n
        out.append(text[i:end])
        i = end
    return out

@hotloop
def csv_row_encode(count: int) -> str:
    parts: list[str] = []
    for i in range(count):
        parts.append("item_" + str(i))
    return ",".join(parts)

@hotloop
def join_literal_pair(flag: bool) -> str:
    if flag:
        return "".join(["alpha", "-", "beta"])
    return "-".join([])

@hotloop
def identity_safe_join(parts: list[str]) -> str:
    return "".join(parts)

@hotloop
def build_ascii_buf(n: int) -> str:
    out: str = ""
    for i in range(n):
        out += "ab"
    return out
"""
    mod, _ = _build_and_load(tmp_path, "alpha2_join_slice_holdout", code)

    # Full-slice exact identity must match CPython
    s_non_interned = "".join(["hello", "_", "world", "_", "slice"])
    res_single = mod.split_fixed_words(s_non_interned, 100)
    assert res_single == [s_non_interned]
    assert res_single[0] is s_non_interned
    assert mod.split_fixed_words._last_backend == "native"

    # Empty, 1-char Latin-1 / ASCII, multi-chunk ASCII, and UTF-8 slices
    for sample, w in [
        ("", 5),
        ("a", 1),
        ("abcdef", 1),
        ("abcdefg", 2),
        ("The quick brown fox jumps over the lazy dog " * 12, 17),
        ("नमस्ते🚀world🎉alpha" * 5, 4),
    ]:
        assert mod.split_fixed_words(sample, w) == mod.split_fixed_words._original(sample, w)
        assert mod.split_fixed_words._last_backend == "native"

    # Native ",".join(parts) across 0, 1, inline, and >128B heap lengths
    for c in (0, 1, 2, 10, 40):
        assert mod.csv_row_encode(c) == mod.csv_row_encode._original(c)
        assert mod.csv_row_encode._last_backend == "native"

    assert mod.join_literal_pair(True) == "alpha-beta"
    assert mod.join_literal_pair._last_backend == "native"
    assert mod.join_literal_pair(False) == ""
    assert mod.join_literal_pair._last_backend == "native"

    # Parameter list join must preserve exact CPython `is` identity on single-element input
    assert mod.identity_safe_join([s_non_interned]) is s_non_interned
    assert mod.identity_safe_join(["foo", "bar"]) == "foobar"

    # _ByteBuf stack_allocation across exact 0..260 byte boundaries
    for n in (0, 1, 16, 32, 63, 64, 65, 128, 130):
        assert mod.build_ascii_buf(n) == mod.build_ascii_buf._original(n)
        assert mod.build_ascii_buf._last_backend == "native"
