"""Alpha.43 Phase A tests: Pass C15 intermediate collection & allocation elimination (fused-comp-reduction)."""
import importlib.util
import json
import math
import os
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest

_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop(force_native=True)
def c15_sum_listcomp(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop
def c15_sum_np_listcomp(xs: np.ndarray, thr: float) -> float:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def c15_len_filtered(xs: list[int], thr: int) -> int:
    return len([x for x in xs if x > thr])

@hotloop(force_native=True)
def c15_any_listcomp(xs: list[int], thr: int) -> bool:
    return any([x > thr for x in xs])

@hotloop(force_native=True)
def c15_all_listcomp(xs: list[int], thr: int) -> bool:
    return all([x >= thr for x in xs])

@hotloop(force_native=True)
def c15_min_filtered(xs: list[int], thr: int) -> int:
    return min([x * 2 for x in xs if x > thr])

@hotloop(force_native=True)
def c15_max_default(xs: list[int], thr: int) -> int:
    return max([x * 2 for x in xs if x > thr], default=-1)

@hotloop(force_native=True)
def c15_prod_listcomp(xs: list[int]) -> int:
    return math.prod([x + 1 for x in xs if x > 0])

@hotloop(force_native=True)
def c15_nested_sum_comp(xs: list[int], n: int) -> int:
    total: int = 0
    for k in range(n):
        total += sum([x + k for x in xs if x > k])
    return total

@hotloop(force_native=True)
def c15_neg_len_div0(xs: list[int]) -> int:
    return len([10 // x for x in xs])

@hotloop(force_native=True)
def c15_neg_any_div0(xs: list[int]) -> bool:
    return any([(10 // x) > 0 for x in xs])
'''


def _load(tmp_path: Path):
    p = tmp_path / "a43_c15_mod.py"
    p.write_text(_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(p)],
        capture_output=True, text=True, timeout=180,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    mojo = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    sp = importlib.util.spec_from_file_location("a43_c15_mod", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a43_c15_mod"] = mod
    assert sp and sp.loader
    sp.loader.exec_module(mod)
    return p, mojo, mod


def _fn_body(mojo: str, name: str) -> str:
    i = mojo.find(f"def _native_{name}(")
    if i < 0:
        i = mojo.find(f"def _native_return_origin_{name}(")
    assert i >= 0, f"missing {name} in fast.mojo"
    j = mojo.find("\ndef _native_", i + 10)
    return mojo[i : j if j >= 0 else len(mojo)]


def test_alpha43_c15_fusion_correctness_and_negatives(tmp_path: Path):
    p, mojo, mod = _load(tmp_path)

    # Structural IR assertions: fused sites emit marker, negative div0 sites do NOT
    for nm in (
        "c15_sum_listcomp", "c15_sum_np_listcomp", "c15_len_filtered",
        "c15_any_listcomp", "c15_all_listcomp", "c15_min_filtered",
        "c15_max_default", "c15_prod_listcomp", "c15_nested_sum_comp",
    ):
        assert "# hotloop:c15_fused_comp:" in _fn_body(mojo, nm), f"Pass C15 did not fuse {nm}"

    assert "# hotloop:c15_fused_comp:" not in _fn_body(mojo, "c15_neg_len_div0")
    assert "# hotloop:c15_fused_comp:" not in _fn_body(mojo, "c15_neg_any_div0")

    # CLI explain reports fused-comp-reduction
    ex = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", "--json", str(p)],
        capture_output=True, text=True, check=True,
    )
    items = {it["name"]: it for it in json.loads(ex.stdout)["functions"]}
    assert "fused-comp-reduction" in items["c15_sum_listcomp"]["modes"]
    assert "fused-comp-reduction" in items["c15_len_filtered"]["modes"]
    assert "fused-comp-reduction" not in items["c15_neg_len_div0"]["modes"]

    xs = [-3, 0, 2, 5, -1, 7, 4, 8, 1]
    arr = np.array([float(v) for v in xs], dtype=np.float64)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        for txs in ([], [-5, -1], xs):
            assert mod.c15_sum_listcomp(txs, 2) == mod.c15_sum_listcomp._original(txs, 2)
            assert mod.c15_sum_listcomp._last_backend == "native"
            assert mod.c15_len_filtered(txs, 2) == mod.c15_len_filtered._original(txs, 2)
            assert mod.c15_any_listcomp(txs, 5) == mod.c15_any_listcomp._original(txs, 5)
            assert mod.c15_all_listcomp(txs, -5) == mod.c15_all_listcomp._original(txs, -5)
            assert mod.c15_max_default(txs, 3) == mod.c15_max_default._original(txs, 3)
            assert mod.c15_nested_sum_comp(txs, 4) == mod.c15_nested_sum_comp._original(txs, 4)
        assert mod.c15_prod_listcomp([1, 2, 3, -4, 4]) == mod.c15_prod_listcomp._original([1, 2, 3, -4, 4])
        assert mod.c15_prod_listcomp([]) == 1
        assert math.isclose(mod.c15_sum_np_listcomp(arr, 1.5), mod.c15_sum_np_listcomp._original(arr, 1.5), rel_tol=1e-12)
        assert mod.c15_sum_np_listcomp._last_backend == "native"
        assert mod.c15_min_filtered(xs, 3) == mod.c15_min_filtered._original(xs, 3)
        # Empty filtered min raises ValueError just like CPython
        with pytest.raises(ValueError):
            mod.c15_min_filtered([-1, 0, 1], 10)
        # Adversarial: len([10 // x ...]) MUST raise ZeroDivisionError even though len discards values!
        with pytest.raises(ZeroDivisionError):
            mod.c15_neg_len_div0([2, 0, 1])
        # Adversarial: any([(10 // x) > 0 ...]) MUST raise ZeroDivisionError even though x=2 is already True!
        with pytest.raises(ZeroDivisionError):
            mod.c15_neg_any_div0([2, 0, 1])

    fb = [str(x.message) for x in w if "HotloopFallbackWarning" in type(x.message).__name__]
    assert not fb, fb


def test_alpha43_c15_live_no_avx2(tmp_path: Path):
    _, _, mod = _load(tmp_path)
    xs = [1, 4, -2, 7, 5, 8, 3, 6] * 3
    prev = os.environ.get("HOTLOOP_NO_AVX2")
    try:
        os.environ["HOTLOOP_NO_AVX2"] = "1"
        assert mod.c15_sum_listcomp(xs, 3) == mod.c15_sum_listcomp._original(xs, 3)
        assert mod.c15_len_filtered(xs, 3) == mod.c15_len_filtered._original(xs, 3)
        assert mod.c15_sum_listcomp._last_backend == "native"
        assert mod.c15_len_filtered._last_backend == "native"
    finally:
        if prev is None:
            os.environ.pop("HOTLOOP_NO_AVX2", None)
        else:
            os.environ["HOTLOOP_NO_AVX2"] = prev
