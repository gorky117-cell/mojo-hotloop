"""Alpha.46 Pass C17 (dict-single-probe-update) soundness, negative controls, and ablation tests."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_C17_SRC = '''
from hotloop import hotloop

@hotloop(force_native=True)
def c17_str_inc_if_present(seq: list[str], init_keys: list[str]) -> int:
    counts: dict[str, int] = dict((k, 0) for k in init_keys)
    for ch in seq:
        if ch in counts:
            counts[ch] += 1
    tot: int = 0
    for k in init_keys:
        tot += counts[k]
    return tot

@hotloop(force_native=True)
def c17_int_inc_or_set(keys: list[int], delta: int, init_v: int) -> int:
    m: dict[int, int] = {}
    for k in keys:
        if k in m:
            m[k] += delta
        else:
            m[k] = init_v
    tot: int = 0
    for v in m.values():
        tot += v
    return tot

@hotloop(force_native=True)
def c17_not_in_flipped(keys: list[int], delta: int, init_v: int) -> int:
    m: dict[int, int] = {}
    for k in keys:
        if k not in m:
            m[k] = init_v
        else:
            m[k] -= delta
    tot: int = 0
    for v in m.values():
        tot += v
    return tot

@hotloop(force_native=True)
def c17_read_add_if_present(queries: list[str], table_keys: list[str], table_vals: list[int]) -> int:
    tbl: dict[str, int] = dict(zip(table_keys, table_vals))
    acc: int = 0
    for q in queries:
        if q in tbl:
            acc += tbl[q]
    return acc

@hotloop(force_native=True)
def c17_int_sub_if_present(keys: list[int], init_keys: list[int], delta: int) -> int:
    m: dict[int, int] = dict((k, 10) for k in init_keys)
    for k in keys:
        if k in m:
            m[k] = m[k] - delta
    tot: int = 0
    for k in init_keys:
        tot += m[k]
    return tot

@hotloop(force_native=True)
def c17_neg_diff_key(keys: list[int], other: int) -> int:
    m: dict[int, int] = {1: 5, 2: 7}
    for k in keys:
        if k in m:
            m[other] += 1
    return m.get(1, 0) + m.get(2, 0)

@hotloop(force_native=True)
def c17_pop_def(keys: list[str], vals: list[int], probe: str) -> int:
    d: dict[str, int] = dict(zip(keys, vals))
    return d.pop(probe, -42) + len(d)

@hotloop(force_native=True)
def c17_pop_eager_default(keys: list[str], vals: list[int], probe: str, denom: int) -> int:
    d: dict[str, int] = dict(zip(keys, vals))
    return d.pop(probe, 10 // denom)

@hotloop(force_native=True)
def c17_insertion_order(keys: list[int]) -> list[int]:
    d: dict[int, int] = {}
    for k in keys:
        if k in d:
            d[k] += 1
        else:
            d[k] = 1
    return list(d.keys())

@hotloop(force_native=True)
def c17_read_ovf_not_swallowed(tk: list[int], tv: list[int], probe: int, init_acc: int) -> int:
    d: dict[int, int] = dict(zip(tk, tv))
    acc: int = init_acc
    if probe in d:
        acc += d[probe]
    return acc

@hotloop(force_native=True)
def c17_ovf_inc(keys: list[int], init_v: int, delta: int) -> int:
    m: dict[int, int] = {}
    for k in keys:
        if k in m:
            m[k] += delta
        else:
            m[k] = init_v
    tot: int = 0
    for v in m.values():
        tot += v
    return tot
'''


def _load(tmp_path: Path, name: str, src: str):
    f = tmp_path / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    hl = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl, "build", str(f)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    sp = importlib.util.spec_from_file_location(name, f)
    assert sp and sp.loader
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m, f


def test_c17_dict_single_probe_semantics_and_edges(tmp_path: Path):
    mod, mod_file = _load(tmp_path, "a46_c17_mod", _C17_SRC)

    mojo = (tmp_path / "fast.mojo").read_text(encoding="utf-8")

    def fn_body(name: str) -> str:
        idx = mojo.find(f"def _native_{name}(")
        if idx < 0:
            idx = mojo.find(f"def _native_return_origin_{name}(")
        assert idx >= 0, f"missing {name}"
        nxt = mojo.find("\ndef ", idx + 10)
        return mojo[idx : nxt if nxt > 0 else len(mojo)]

    # Verify C17 activated on positive sites and NOT on negative control
    assert "_py_dict_inc_if_present(" in fn_body("c17_str_inc_if_present")
    # Profitability gate: upsert loops retain existing faster native if/else lowering.
    assert "_py_dict_inc_or_set(" not in fn_body("c17_int_inc_or_set")
    assert "_py_dict_inc_or_set(" not in fn_body("c17_not_in_flipped")
    assert "var _dsp_hit" in fn_body("c17_read_add_if_present")
    assert "_py_dict_inc_if_present(" in fn_body("c17_int_sub_if_present")
    assert "_py_dict_inc_" not in fn_body("c17_neg_diff_key")

    # Verify hotloop explain surfaces dict-single-probe-update
    hl = str(Path(sys.executable).parent / "hotloop")
    ex = subprocess.run([hl, "explain", str(mod_file)], capture_output=True, text=True, check=False)
    assert ex.returncode == 0
    assert "dict-single-probe-update" in ex.stdout

    # Differential parity
    seq = ["A", "C", "G", "T", "N", "café", "🚀", "A", "A", "G", "Z", "C"] * 25
    assert mod.c17_str_inc_if_present(seq, ["A", "C", "G", "T", "café"]) == mod.c17_str_inc_if_present.__wrapped__(seq, ["A", "C", "G", "T", "café"])
    assert mod.c17_str_inc_if_present._last_backend == "native"

    keys = [1, 2, 1, 3, 2, 2, -5, -5, 0, 1]
    assert mod.c17_int_inc_or_set(keys, 3, 10) == mod.c17_int_inc_or_set.__wrapped__(keys, 3, 10)
    assert mod.c17_int_inc_or_set._last_backend == "native"

    assert mod.c17_not_in_flipped(keys, 4, 20) == mod.c17_not_in_flipped.__wrapped__(keys, 4, 20)
    assert mod.c17_not_in_flipped._last_backend == "native"

    q = ["k1", "miss", "k2", "k1", "🚀", "miss2"]
    assert mod.c17_read_add_if_present(q, ["k1", "k2", "🚀"], [11, 22, 33]) == mod.c17_read_add_if_present.__wrapped__(q, ["k1", "k2", "🚀"], [11, 22, 33])
    assert mod.c17_read_add_if_present._last_backend == "native"

    assert mod.c17_int_sub_if_present([1, 2, 99, 1], [1, 2, 3], 7) == mod.c17_int_sub_if_present.__wrapped__([1, 2, 99, 1], [1, 2, 3], 7)
    assert mod.c17_int_sub_if_present._last_backend == "native"

    # INT64_MIN subtraction parity (overflow -> Python fallback!)
    i64_min = -(1 << 63)
    i64_max = (1 << 63) - 1
    assert mod.c17_int_sub_if_present([1], [1], i64_min) == mod.c17_int_sub_if_present.__wrapped__([1], [1], i64_min)

    # Overflow fallback parity for inc_or_set
    assert mod.c17_ovf_inc([5, 5, 5], i64_max, 1) == mod.c17_ovf_inc.__wrapped__([5, 5, 5], i64_max, 1)

    # Negative control: different key on update must match Python
    assert mod.c17_neg_diff_key([1, 3, 2], 1) == mod.c17_neg_diff_key.__wrapped__([1, 3, 2], 1)

    # Single-probe pop(k, default) parity
    assert mod.c17_pop_def(["a", "b"], [10, 20], "a") == mod.c17_pop_def.__wrapped__(["a", "b"], [10, 20], "a")
    assert mod.c17_pop_def(["a", "b"], [10, 20], "z") == mod.c17_pop_def.__wrapped__(["a", "b"], [10, 20], "z")
    # Promoted Alpha.46 C17 soundness checks: insertion order, eager pop default, overflow not swallowed
    assert mod.c17_insertion_order([5, 2, 5, 9, 1, 2, 7]) == [5, 2, 9, 1, 7]
    with pytest.raises(ZeroDivisionError):
        mod.c17_pop_eager_default(["a"], [42], "a", 0)
    assert mod.c17_pop_eager_default(["a"], [42], "a", 2) == 42
    assert mod.c17_pop_eager_default(["a"], [42], "z", 2) == 5
    assert mod.c17_read_ovf_not_swallowed([1], [5], 1, i64_max) == i64_max + 5
