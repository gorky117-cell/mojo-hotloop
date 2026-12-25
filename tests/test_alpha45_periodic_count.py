"""Alpha.45 Pass C16 (arith-periodic-count-O(1)) soundness, negative controls, and ablation tests."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

import hotloop as hl

_C16_SRC = '''
import math
from hotloop import hotloop

@hotloop
def c16_pos_count(start: int, stop: int, d: int, r: int) -> int:
    cnt: int = 0
    for i in range(start, stop):
        if i % d == r:
            cnt += 1
    return cnt

@hotloop
def c16_flipped_cmp_weighted(stop: int, d: int, r: int, init_v: int, w: int) -> int:
    acc: int = init_v
    for i in range(stop):
        if r == i % d:
            acc = acc + w
    return acc

@hotloop
def c16_step_one_explicit(start: int, stop: int, d: int, r: int, w: int) -> int:
    acc: int = 0
    for i in range(start, stop, 1):
        if i % d == r:
            acc = w + acc
    return acc

@hotloop
def c16_neg_const_div(start: int, stop: int) -> int:
    cnt: int = 0
    for i in range(start, stop):
        if i % -5 == -2:
            cnt += 3
    return cnt

@hotloop
def c16_neg_escaped_target(start: int, stop: int, d: int, r: int) -> int:
    cnt: int = 0
    i: int = -99
    for i in range(start, stop):
        if i % d == r:
            cnt += 1
    return cnt + i

@hotloop
def c16_neg_non_unit_step(start: int, stop: int, d: int, r: int) -> int:
    cnt: int = 0
    for i in range(start, stop, 2):
        if i % d == r:
            cnt += 1
    return cnt

@hotloop
def c16_neg_if_else(start: int, stop: int, d: int, r: int) -> int:
    cnt: int = 0
    for i in range(start, stop):
        if i % d == r:
            cnt += 1
        else:
            cnt -= 1
    return cnt

@hotloop
def c16_neg_for_else(start: int, stop: int, d: int, r: int) -> int:
    cnt: int = 0
    for i in range(start, stop):
        if i % d == r:
            cnt += 1
    else:
        cnt += 100
    return cnt

@hotloop
def c16_neg_lit_zero_div(start: int, stop: int) -> int:
    cnt: int = 0
    for i in range(start, stop):
        if i % 0 == 0:
            cnt += 1
    return cnt

@hotloop
def c16_neg_neq_cmp(start: int, stop: int, d: int, r: int) -> int:
    cnt: int = 0
    for i in range(start, stop):
        if i % d != r:
            cnt += 1
    return cnt
'''


def _load(tmp_path: Path, name: str, src: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(src, encoding="utf-8")
    hl_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    spec = importlib.util.spec_from_file_location(name, mod_file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod, mod_file


def test_c16_periodic_count_semantics_and_edges(tmp_path: Path):
    mod, mod_file = _load(tmp_path, "a45_c16_mod", _C16_SRC)

    # Confirm hotloop explain detects arith-periodic-count-O(1) on qualifying fns
    hl_bin = str(Path(sys.executable).parent / "hotloop")
    ex = subprocess.run([hl_bin, "explain", str(mod_file)], capture_output=True, text=True, check=False)
    assert ex.returncode == 0, ex.stdout + ex.stderr
    assert "arith-periodic-count-O(1)" in ex.stdout

    # Confirm generated Mojo actually lowered to _apc_st for positive fns and NOT for negative controls
    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    for fn_name in ("c16_pos_count", "c16_flipped_cmp_weighted", "c16_step_one_explicit", "c16_neg_const_div"):
        idx = mojo_src.find(f"def _native_{fn_name}(")
        if idx < 0:
            idx = mojo_src.find(f"def _native_return_origin_{fn_name}(")
        assert idx >= 0, fn_name
        nxt = mojo_src.find("\ndef ", idx + 10)
        body = mojo_src[idx : nxt if nxt >= 0 else len(mojo_src)]
        assert "var _apc_st" in body, f"{fn_name} did not activate Pass C16!"

    # Negative controls: must NOT activate Pass C16
    for fn_name in ("c16_neg_non_unit_step", "c16_neg_if_else", "c16_neg_for_else", "c16_neg_lit_zero_div", "c16_neg_neq_cmp"):
        for _pfx in ("def _native_", "def _native_return_origin_"):
            idx = mojo_src.find(f"{_pfx}{fn_name}(")
            if idx >= 0:
                nxt = mojo_src.find("\ndef ", idx + 10)
                body = mojo_src[idx : nxt if nxt >= 0 else len(mojo_src)]
                assert "var _apc_st" not in body, f"{fn_name} ({_pfx}) MUST NOT activate Pass C16!"

    # 1. Exhaustive small signed grid across positive/negative start, stop, d, r
    for start in (-7, -5, -1, 0, 1, 5):
        for stop in (-7, -5, -1, 0, 1, 5, 11):
            for d in (-5, -3, -1, 1, 3, 5):
                for r in (-6, -5, -4, -1, 0, 1, 2, 4, 5, 6):
                    got = mod.c16_pos_count(start, stop, d, r)
                    exp = mod.c16_pos_count.__wrapped__(start, stop, d, r)
                    assert got == exp, f"pos_count({start},{stop},{d},{r}): {got} != {exp}"
                    assert mod.c16_pos_count._last_backend == "native"

    # 2. Flipped compare, nonzero init, negative weight, step=1 explicit, neg const div
    for args in [
        (0, 3, 1, 10, 5),
        (25, 4, 3, -7, -2),
        (25, -4, -1, 100, 3),
        (25, 4, 9, 100, 3),
    ]:
        assert mod.c16_flipped_cmp_weighted(*args) == mod.c16_flipped_cmp_weighted.__wrapped__(*args)
        assert mod.c16_flipped_cmp_weighted._last_backend == "native"

    for s, e, d, r, w in [(-10, 10, 3, 2, 4), (-10, 10, -3, -2, -5), (5, 5, 0, 0, 9)]:
        assert mod.c16_step_one_explicit(s, e, d, r, w) == mod.c16_step_one_explicit.__wrapped__(s, e, d, r, w)
        assert mod.c16_step_one_explicit._last_backend == "native"

    for s, e in [(-12, 12), (-5, -5), (3, -2), (0, 100)]:
        assert mod.c16_neg_const_div(s, e) == mod.c16_neg_const_div.__wrapped__(s, e)
        assert mod.c16_neg_const_div._last_backend == "native"

    # 3. Escaped loop target MUST match Python (whether via C16 rejection or loop!)
    for s, e, d, r in [(-4, 6, 3, 1), (5, 5, 3, 1), (0, 1, 2, 0)]:
        assert mod.c16_neg_escaped_target(s, e, d, r) == mod.c16_neg_escaped_target.__wrapped__(s, e, d, r)

    # 4. Zero division parity: empty range does NOT raise; non-empty range MUST raise ZeroDivisionError
    assert mod.c16_pos_count(5, 5, 0, 0) == 0
    assert mod.c16_pos_count(10, 2, 0, 0) == 0
    with pytest.raises(ZeroDivisionError):
        mod.c16_pos_count(0, 1, 0, 0)
    assert mod.c16_neg_lit_zero_div(5, 5) == 0
    with pytest.raises(ZeroDivisionError):
        mod.c16_neg_lit_zero_div(0, 1)

    # 5. Overflow fallback parity (exact Int64 overflow → Python arbitrary precision!)
    big_stop = 10_000_000
    assert mod.c16_step_one_explicit(0, big_stop, 1, 0, 1 << 45) == mod.c16_step_one_explicit.__wrapped__(0, big_stop, 1, 0, 1 << 45)

    # 6. Large O(1) exact result check (no loop needed — instant!)
    assert mod.c16_pos_count(0, 100_000_000, 7, 3) == (100_000_000 - 1 - 3) // 7 + 1
    assert mod.c16_pos_count._last_backend == "native"

    # 7. Negative controls match CPython
    assert mod.c16_neg_non_unit_step(-5, 20, 3, 1) == mod.c16_neg_non_unit_step.__wrapped__(-5, 20, 3, 1)
    assert mod.c16_neg_if_else(-5, 20, 3, 1) == mod.c16_neg_if_else.__wrapped__(-5, 20, 3, 1)
    assert mod.c16_neg_for_else(-5, 20, 3, 1) == mod.c16_neg_for_else.__wrapped__(-5, 20, 3, 1)
    assert mod.c16_neg_neq_cmp(-5, 20, 3, 1) == mod.c16_neg_neq_cmp.__wrapped__(-5, 20, 3, 1)
