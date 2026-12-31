"""Alpha.61 regression suite: C21 UTF-8 SIMD/byte-decode count, C20 wrapping sum + overflow, hoisted range proof, Phase F alloc guard."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SRC = r'''
from hotloop import hotloop
import numpy as np

@hotloop
def c21_nonascii(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop
def c21_ascii(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) <= 127:
            c += 1
    return c

@hotloop
def c21_gen_ge128(s: str) -> int:
    return sum(1 for ch in s if ord(ch) >= 128)

@hotloop
def c21_devanagari(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) >= 2304:
            c += 1
    return c

@hotloop
def c21_reversed_cmp(s: str) -> int:
    c = 0
    for ch in s:
        if 127 < ord(ch):
            c += 1
    return c

@hotloop
def c21_eq_nul(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) == 0:
            c += 1
    return c

@hotloop
def c21_nonzero_acc_ovf(s: str) -> int:
    c = 9223372036854775807
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop
def c20_sq(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def c20_affine(xs: list[int], lo: int) -> int:
    tmp = [x * 2 + 1 for x in xs if x >= lo]
    return sum(tmp)

@hotloop
def sra_bitwise(n: int) -> int:
    s = 0
    for i in range(n):
        s += (i * 3) ^ (i >> 1)
    return s

@hotloop
def sra_huge_acc_ovf(n: int) -> int:
    s = 9223372036854775800
    for i in range(n):
        s += (i * 3) ^ (i >> 1)
    return s

@hotloop
def alloc_guard_lc(n: int) -> list[int]:
    return [i for i in range(n)]
'''


def test_alpha61_c21_c20_sra_and_alloc_guard(tmp_path: Path) -> None:
    import numpy as np
    repo_root = str(Path(__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": repo_root,
        "PATH": os.path.dirname(sys.executable) + ":" + os.environ.get("PATH", ""),
    }
    mp = tmp_path / "a61_mod.py"
    mp.write_text(SRC, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"], cwd=str(tmp_path), env=env)
    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8") if (tmp_path / "fast.mojo").exists() else ""
    if mojo_src:
        assert "c21_utf8_cp_count:swar_nonascii" in mojo_src
        assert "c21_utf8_cp_count:swar_ascii" in mojo_src
        assert "c21_utf8_cp_count:byte_decode" in mojo_src
        assert "c20_wrap_sum_red:sq" in mojo_src
        assert "c20_wrap_sum_red:affine" in mojo_src
        assert "c21_safe_range_acc:" in mojo_src
        assert "f61_alloc_guard:listcomp" in mojo_src

    sys.path.insert(0, str(tmp_path))
    sys.modules.pop("a61_mod", None)
    m = __import__("a61_mod")

    samples = [
        "",
        "a",
        "é",
        "ह",
        "🚀",
        "\x00" * 35 + "é" + "\x00",
        "ascii only " * 20,
        "Hello नमस्ते Hinglish বাংলা தமிழ் café 🚀 " * 17,
        "𐍈" * 40,
    ]
    for s in samples:
        for fn_nm in ("c21_nonascii", "c21_ascii", "c21_gen_ge128", "c21_devanagari", "c21_reversed_cmp", "c21_eq_nul"):
            fn = getattr(m, fn_nm)
            assert fn(s) == fn._original(s), (fn_nm, len(s))
            assert fn._last_backend == "native", (fn_nm, fn._last_backend)
    # Lone surrogate must fall back to Python safely
    assert m.c21_nonascii("a\ud800b") == m.c21_nonascii._original("a\ud800b")
    assert "python" in m.c21_nonascii._last_backend
    # Non-zero accumulator overflow parity
    assert m.c21_nonzero_acc_ovf("é") == m.c21_nonzero_acc_ovf._original("é")
    assert "python" in m.c21_nonzero_acc_ovf._last_backend

    # C20 wrapping sum: normal (list & ndarray) + INT64_MIN + overflow fallback
    for xs in [[], [1, -2, 3, 4], list(range(-200, 200))]:
        assert m.c20_sq(xs, -50) == m.c20_sq._original(xs, -50)
        if len(xs) >= 32:
            assert m.c20_sq._last_backend == "native", m.c20_sq._last_backend
        assert m.c20_affine(xs, -50) == m.c20_affine._original(xs, -50) and m.c20_affine._last_backend == "native"
    arr = np.arange(-1000, 1000, dtype=np.int64)
    assert m.c20_affine(arr, 0) == m.c20_affine._original(arr.tolist(), 0) and m.c20_affine._last_backend == "native"
    # Overflow must fall back to arbitrary-precision Python
    big = [10**10, 10**10, -5]
    assert m.c20_sq(big, 0) == m.c20_sq._original(big, 0) and "python" in m.c20_sq._last_backend
    int64_min_case = [-9223372036854775808, 1]
    assert m.c20_sq(int64_min_case, -10**20) == m.c20_sq._original(int64_min_case, -10**20) and "python" in m.c20_sq._last_backend
    assert m.c20_affine([9223372036854775807, 1], 0) == m.c20_affine._original([9223372036854775807, 1], 0) and "python" in m.c20_affine._last_backend

    # Hoisted range(n) linear accumulator proof + overflow fallback
    assert m.sra_bitwise(0) == 0 and m.sra_bitwise(1000) == m.sra_bitwise._original(1000) and m.sra_bitwise._last_backend == "native"
    assert m.sra_huge_acc_ovf(10) == m.sra_huge_acc_ovf._original(10) and "python" in m.sra_huge_acc_ovf._last_backend

    # Phase F alloc guard: small runs native
    assert m.alloc_guard_lc(16) == list(range(16)) and m.alloc_guard_lc._last_backend == "native"
