"""Alpha.42 compiler intelligence tests: Pass C13 (prefix-count-O(N)) and Pass C14 (lazy loop-invariant dict.get(k, default))."""
import importlib.util
import json
import math
import os
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

_SRC = '''
import numpy as np
from hotloop import hotloop

@hotloop(force_native=True)
def c13_prefix_gt(xs: list[int], thr: int) -> int:
    total: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        total += c
    return total

@hotloop(force_native=True)
def c13_prefix_incl_eq(xs: list[int], target: int) -> int:
    total: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i + 1):
            if target == xs[j]:
                c = c + 1
        total += c
    return total

@hotloop(force_native=True)
def c13_prefix_nonzero_start(xs: list[int], start: int, thr: int) -> int:
    total: int = 0
    for i in range(start, len(xs)):
        c: int = 0
        for j in range(0, i):
            if xs[j] <= thr:
                c += 1
        total += c
    return total

@hotloop
def c13_prefix_np_ge(xs: np.ndarray) -> int:
    total: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] >= 0:
                c += 1
        total += c
    return total

@hotloop(force_native=True)
def c13_neg_mutated(xs: list[int], thr: int) -> int:
    total: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        if i == 0 and len(xs) > 0:
            xs[0] = xs[0]
        total += c
    return total

@hotloop(force_native=True)
def c13_neg_leaked_j(xs: list[int], thr: int) -> int:
    total: int = 0
    j: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        total += c + j
    return total

@hotloop(force_native=True)
def c13_neg_step2(xs: list[int], thr: int) -> int:
    total: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 2
        total += c
    return total

@hotloop(force_native=True)
def c14_dict_get_int(xs: list[int], k: str, fb: int) -> int:
    d: dict[str, int] = {"a": 10, "b": 25, "c": 40}
    total: int = 0
    for x in xs:
        total += x + d.get(k, fb)
    return total

@hotloop(force_native=True)
def c14_dict_get_float(xs: list[float], k: int) -> float:
    d: dict[int, float] = {1: 1.5, 2: 3.25}
    total: float = 0.0
    for x in xs:
        total += x * d.get(k, 0.5)
    return total

@hotloop(force_native=True)
def c14_dict_get_bool(xs: list[int], k: str) -> int:
    flags: dict[str, bool] = {"fast": True, "slow": False}
    hits: int = 0
    for x in xs:
        if flags.get(k, False):
            hits += x
    return hits

@hotloop(force_native=True)
def c14_dict_get_str(xs: list[int], k: str, fb: str) -> int:
    labels: dict[str, str] = {"hi": "café🚀", "lo": "ok"}
    total: int = 0
    for x in xs:
        total += x + len(labels.get(k, fb))
    return total

@hotloop(force_native=True)
def c14_neg_mutated_dict(xs: list[int], k: str) -> int:
    d: dict[str, int] = {"a": 5, "b": 9}
    total: int = 0
    for x in xs:
        if x == 2:
            d["a"] = 20
        total += d.get(k, 1)
    return total

@hotloop(force_native=True)
def c14_neg_mutated_default(xs: list[int], k: str, fb: int) -> int:
    d: dict[str, int] = {"a": 5}
    total: int = 0
    for x in xs:
        fb += 1
        total += d.get(k, fb)
    return total
'''


def _load(tmp_path: Path):
    p = tmp_path / "a42_ci_mod.py"
    p.write_text(_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(p)],
        capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    mojo = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    sp = importlib.util.spec_from_file_location("a42_ci_mod", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a42_ci_mod"] = mod
    assert sp and sp.loader
    sp.loader.exec_module(mod)
    return p, mojo, mod


def _fn_body(mojo: str, name: str) -> str:
    i = mojo.find(f"def _native_{name}(")
    if i < 0:
        i = mojo.find(f"def _native_return_origin_{name}(")
    assert i >= 0, f"missing {name} in fast.mojo"
    j = mojo.find("\ndef ", i + 10)
    return mojo[i : j if j >= 0 else len(mojo)]


def test_alpha42_c13_and_c14_correctness_and_negatives(tmp_path: Path):
    p, mojo, mod = _load(tmp_path)

    def _not_opt(name: str, marker: str) -> bool:
        return f"def _native_{name}(" not in mojo or marker not in _fn_body(mojo, name)

    # Structural IR assertions for Pass C13
    assert "var _pfc_val" in _fn_body(mojo, "c13_prefix_gt")
    assert "var _pfc_val" in _fn_body(mojo, "c13_prefix_incl_eq")
    assert "var _pfc_val" in _fn_body(mojo, "c13_prefix_nonzero_start")
    assert _not_opt("c13_neg_mutated", "var _pfc_val")
    assert _not_opt("c13_neg_leaked_j", "var _pfc_val")
    assert _not_opt("c13_neg_step2", "var _pfc_val")

    # Structural IR assertions for Pass C14
    assert "var _dicm_done" in _fn_body(mojo, "c14_dict_get_int")
    assert "var _dicm_done" in _fn_body(mojo, "c14_dict_get_float")
    assert "var _dicm_done" in _fn_body(mojo, "c14_dict_get_bool")
    assert "var _dicm_done" in _fn_body(mojo, "c14_dict_get_str")
    assert _not_opt("c14_neg_mutated_dict", "var _dicm_done")
    assert _not_opt("c14_neg_mutated_default", "var _dicm_done")

    # CLI explain reports prefix-count-O(N) and loop-invariant-dict-get
    ex = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", "--json", str(p)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(ex.stdout)
    fn_list = data["functions"] if isinstance(data, dict) else data
    items = {(it.get("function") or it.get("name")): it for it in fn_list}
    assert "prefix-count-O(N)" in items["c13_prefix_gt"]["modes"]
    assert "loop-invariant-dict-get" in items["c14_dict_get_int"]["modes"]

    # Differential verification against CPython originals
    xs = [3, -1, 5, 5, 2, 8, 0, 5, -4, 7, 1, 9]
    arr = np.array(xs * 4, dtype=np.float64)
    fs = [float(i) * 0.25 for i in range(20)]

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        # C13
        for test_xs in ([], [5], xs, [5] * 12):
            assert mod.c13_prefix_gt(test_xs, 3) == mod.c13_prefix_gt._original(test_xs, 3)
            assert mod.c13_prefix_gt._last_backend == "native"
            assert mod.c13_prefix_incl_eq(test_xs, 5) == mod.c13_prefix_incl_eq._original(test_xs, 5)
            assert mod.c13_prefix_nonzero_start(test_xs, 2, 4) == mod.c13_prefix_nonzero_start._original(test_xs, 2, 4)
            assert mod.c13_prefix_nonzero_start(test_xs, 0, 4) == mod.c13_prefix_nonzero_start._original(test_xs, 0, 4)
            assert mod.c13_prefix_nonzero_start(test_xs, 50, 4) == mod.c13_prefix_nonzero_start._original(test_xs, 50, 4)
        assert mod.c13_prefix_np_ge(arr) == mod.c13_prefix_np_ge._original(arr)
        assert mod.c13_prefix_np_ge._last_backend == "native"
        assert mod.c13_neg_mutated(list(xs), 3) == mod.c13_neg_mutated._original(list(xs), 3)
        assert mod.c13_neg_leaked_j(list(xs), 3) == mod.c13_neg_leaked_j._original(list(xs), 3)
        assert mod.c13_neg_step2(list(xs), 3) == mod.c13_neg_step2._original(list(xs), 3)

        # C14: present & missing keys, empty list
        for k in ("a", "missing"):
            assert mod.c14_dict_get_int([], k, 99) == mod.c14_dict_get_int._original([], k, 99)
            assert mod.c14_dict_get_int(xs, k, 99) == mod.c14_dict_get_int._original(xs, k, 99)
            assert mod.c14_dict_get_int._last_backend == "native"
        for k in (1, 99):
            g = mod.c14_dict_get_float(fs, k)
            e = mod.c14_dict_get_float._original(fs, k)
            assert math.isclose(g, e, rel_tol=1e-12, abs_tol=1e-12)
        for k in ("fast", "slow", "unknown"):
            assert mod.c14_dict_get_bool(xs, k) == mod.c14_dict_get_bool._original(xs, k)
        for k in ("hi", "lo", "absent"):
            assert mod.c14_dict_get_str(xs, k, "é") == mod.c14_dict_get_str._original(xs, k, "é")
        assert mod.c14_neg_mutated_dict(xs, "a") == mod.c14_neg_mutated_dict._original(xs, "a")
        assert mod.c14_neg_mutated_default(xs, "missing", 7) == mod.c14_neg_mutated_default._original(xs, "missing", 7)

    fb = [
        str(x.message) for x in w
        if "HotloopFallbackWarning" in type(x.message).__name__
        and "c13_neg_mutated" not in str(x.message)
        and "c13_neg_leaked_j" not in str(x.message)
    ]
    assert not fb, fb


def test_alpha42_c13_c14_live_no_avx2(tmp_path: Path):
    _, _, mod = _load(tmp_path)
    xs = [1, 4, 2, 7, 5, 8, 3, 6] * 3
    prev = os.environ.get("HOTLOOP_NO_AVX2")
    try:
        os.environ["HOTLOOP_NO_AVX2"] = "1"
        assert mod.c13_prefix_gt(xs, 4) == mod.c13_prefix_gt._original(xs, 4)
        assert mod.c14_dict_get_int(xs, "missing", 17) == mod.c14_dict_get_int._original(xs, "missing", 17)
        assert mod.c13_prefix_gt._last_backend == "native"
        assert mod.c14_dict_get_int._last_backend == "native"
    finally:
        if prev is None:
            os.environ.pop("HOTLOOP_NO_AVX2", None)
        else:
            os.environ["HOTLOOP_NO_AVX2"] = prev
