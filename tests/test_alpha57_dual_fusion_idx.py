"""Permanent Alpha.57 regression tests:
- Phase E: Automatic bounded NumPy float64/int64 runtime dual specialization (`dual-dtype-np(f64/i64)`)
  + pre-existing `IfExp.test` NumPy scalar taint fix (ast_transpiler.py:17358)
- Phase F: General-purpose consecutive pure read-only loop fusion (`consecutive-loop-fusion`)
  + automatic E+F composition
- Phase G: Repeated 1-arg `seq.index(q)` lazy O(N+M) first-occurrence map (`loop-invariant-index-map`)
"""
from __future__ import annotations

import array
import math
import pathlib
import random
import subprocess
import sys
import warnings

import numpy as np
import pytest

PY = sys.executable


def _build(mod_p: pathlib.Path) -> tuple[str, str]:
    r = subprocess.run([PY, "-m", "hotloop.cli", "build", str(mod_p)], capture_output=True, text=True)
    assert r.returncode == 0, f"build failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    ex = subprocess.run([PY, "-m", "hotloop.cli", "explain", str(mod_p)], capture_output=True, text=True)
    assert ex.returncode == 0, ex.stderr
    fm = mod_p.parent / "fast.mojo"
    return (fm.read_text(encoding="utf-8") if fm.exists() else ""), ex.stdout


def test_alpha57_dual_dtype_np_and_ifexp_taint(tmp_path: pathlib.Path) -> None:
    mod_p = tmp_path / "a57_dual_mod.py"
    mod_p.write_text(
        "import numpy as np\n"
        "from hotloop import hotloop\n"
        "@hotloop\n"
        "def mrf_nd(xs: np.ndarray) -> float:\n"
        "    lo = min(xs)\n"
        "    hi = max(xs)\n"
        "    s = sum(xs)\n"
        "    return (hi - lo) + s\n"
        "@hotloop\n"
        "def count_pos_nd(xs: np.ndarray) -> int:\n"
        "    c = 0\n"
        "    for x in xs:\n"
        "        if x > 0:\n"
        "            c += 1\n"
        "    return c\n"
        "@hotloop\n"
        "def sum_float_init_nd(xs: np.ndarray) -> float:\n"
        "    s = 0.0\n"
        "    for x in xs:\n"
        "        s += x\n"
        "    return s\n"
        "@hotloop\n"
        "def has_neg_nd(xs: np.ndarray) -> bool:\n"
        "    for x in xs:\n"
        "        if x < 0:\n"
        "            return True\n"
        "    return False\n"
        "@hotloop\n"
        "def dot_nd(a: np.ndarray, b: np.ndarray) -> float:\n"
        "    s = 0.0\n"
        "    for i in range(len(a)):\n"
        "        s += a[i] * b[i]\n"
        "    return s\n"
        "@hotloop\n"
        "def mean_div_nd(xs: np.ndarray) -> float:\n"
        "    return sum(xs) / len(xs)\n"
        "@hotloop\n"
        "def count_gt_f_nd(xs: np.ndarray, t: float) -> int:\n"
        "    c = 0\n"
        "    for x in xs:\n"
        "        if x > t:\n"
        "            c += 1\n"
        "    return c\n"
    )
    mojo_src, explain = _build(mod_p)
    assert "def _ptri_mrf_nd(" in mojo_src
    assert "def _sptri_mrf_nd(" in mojo_src
    assert "def _ptri_count_pos_nd(" in mojo_src
    assert "def _ptri_sum_float_init_nd(" in mojo_src
    assert "def _ptri_has_neg_nd(" in mojo_src
    assert "def _ptri_dot_nd(" in mojo_src
    assert "def _ptri_mean_div_nd(" not in mojo_src
    assert "def _ptri_count_gt_f_nd(" not in mojo_src
    assert "dual-dtype-np(f64/i64)" in explain

    sys.path.insert(0, str(tmp_path))
    try:
        import importlib
        M = importlib.import_module("a57_dual_mod")
        class SubArr(np.ndarray):
            pass
        f_c = np.linspace(-10, 20, 2000, dtype=np.float64)
        f2_c = np.linspace(1, 3, 2000, dtype=np.float64)
        i_c = np.arange(-1000, 1000, dtype=np.int64)
        i2_c = np.arange(1, 2001, dtype=np.int64)
        ro_i = np.arange(-50, 250, dtype=np.int64)
        ro_i.setflags(write=False)
        ro_f = np.linspace(-5, 5, 300, dtype=np.float64)
        ro_f.setflags(write=False)
        wrap_i = np.zeros(500, dtype=np.int64)
        wrap_i[0] = (1 << 63) - 1
        wrap_i[1] = 1
        nan_f = np.arange(500, dtype=np.float64)
        nan_f[10] = float("nan")
        sz_f = np.full(500, -0.0, dtype=np.float64)
        arr_q = array.array("q", range(-200, 300))
        mv_q = memoryview(arr_q)
        arr_d = array.array("d", [float(k) for k in range(-200, 300)])

        native_cases = [
            (M.mrf_nd, (f_c,)),
            (M.mrf_nd, (i_c,)),
            (M.mrf_nd, (f_c,)),
            (M.mrf_nd, (i_c,)),
            (M.mrf_nd, (f_c[::2],)),
            (M.mrf_nd, (i_c[::3],)),
            (M.mrf_nd, (i_c[::-2],)),
            (M.mrf_nd, (ro_i,)),
            (M.mrf_nd, (ro_f,)),
            (M.mrf_nd, (arr_q,)),
            (M.mrf_nd, (mv_q,)),
            (M.mrf_nd, (arr_d,)),
            (M.mrf_nd, (wrap_i,)),
            (M.mrf_nd, (nan_f,)),
            (M.mrf_nd, (sz_f,)),
            (M.count_pos_nd, (f_c,)),
            (M.count_pos_nd, (i_c,)),
            (M.count_pos_nd, (i_c[::2],)),
            (M.sum_float_init_nd, (f_c,)),
            (M.sum_float_init_nd, (i_c,)),
            (M.has_neg_nd, (np.arange(1000, dtype=np.float64),)),
            (M.has_neg_nd, (np.arange(1000, dtype=np.int64),)),
            (M.dot_nd, (f_c, f2_c)),
            (M.dot_nd, (i_c, i2_c)),
            (M.mean_div_nd, (f_c,)),
            (M.count_gt_f_nd, (f_c, 0.5)),
        ]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for fn, args in native_cases:
                g = fn(*args)
                assert fn._last_backend == "native", (fn.__name__, fn._last_backend)
                e = fn._original(*args)
                assert type(g) is type(e), (fn.__name__, type(g), type(e))
                if isinstance(g, (float, np.floating)):
                    gf, ef = float(g), float(e)
                    assert (math.isnan(gf) and math.isnan(ef)) or math.isclose(gf, ef, rel_tol=1e-11, abs_tol=1e-11)
                else:
                    assert g == e

            # Explicit exact Python int return on count_pos_nd(np.int64) (IfExp.test taint fix!)
            assert type(M.count_pos_nd(i_c)) is int
            # Fallback negative controls
            fb_cases = [
                (M.mrf_nd, (np.arange(500, dtype=np.float32),)),
                (M.mrf_nd, (np.arange(500, dtype=np.int32),)),
                (M.mrf_nd, (np.array([True, False] * 50),)),
                (M.mrf_nd, (np.arange(100, dtype=">i8"),)),
                (M.mrf_nd, (np.arange(100, dtype=np.int64).view(SubArr),)),
                (M.dot_nd, (f_c, i2_c)),
                (M.mean_div_nd, (i_c,)),
            ]
            for fn, args in fb_cases:
                ge = ee = None
                try:
                    g = fn(*args)
                except Exception as exc:
                    g, ge = None, type(exc).__name__
                assert fn._last_backend.startswith("python_fallback"), (fn.__name__, fn._last_backend)
                try:
                    e = fn._original(*args)
                except Exception as exc:
                    e, ee = None, type(exc).__name__
                if ge is not None or ee is not None:
                    assert ge == ee
                else:
                    assert type(g) is type(e) and g == e
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("a57_dual_mod", None)


def test_alpha57_consecutive_loop_fusion_and_index_map(tmp_path: pathlib.Path) -> None:
    mod_p = tmp_path / "a57_fg_mod.py"
    mod_p.write_text(
        "import numpy as np\n"
        "from hotloop import hotloop\n"
        "@hotloop(force_native=True)\n"
        "def fused_stats_list(xs: list[int], thresh: int) -> int:\n"
        "    pos = 0\n"
        "    for x in xs:\n"
        "        if x > 0:\n"
        "            pos += 1\n"
        "    big = 0\n"
        "    for x in xs:\n"
        "        if x > thresh:\n"
        "            big += x\n"
        "    neg = 0\n"
        "    for y in xs:\n"
        "        if y < 0:\n"
        "            neg += 1\n"
        "    return pos + big + neg\n"
        "@hotloop(force_native=True)\n"
        "def fused_stats_nd(xs: np.ndarray) -> float:\n"
        "    pos = 0\n"
        "    for x in xs:\n"
        "        if x > 0:\n"
        "            pos += 1\n"
        "    tot = 0.0\n"
        "    for x in xs:\n"
        "        tot += x\n"
        "    return tot + pos\n"
        "@hotloop(force_native=True)\n"
        "def unfused_dep(xs: list[int]) -> int:\n"
        "    s = 0\n"
        "    for x in xs:\n"
        "        s += x\n"
        "    c = 0\n"
        "    for x in xs:\n"
        "        if x > s:\n"
        "            c += 1\n"
        "    return c\n"
        "@hotloop(force_native=True)\n"
        "def rank_sum_list(vocab: list[int], queries: list[int]) -> int:\n"
        "    total = 0\n"
        "    for q in queries:\n"
        "        total += vocab.index(q)\n"
        "    return total\n"
        "@hotloop(force_native=True)\n"
        "def rank_sum_start(vocab: list[int], queries: list[int]) -> int:\n"
        "    total = 0\n"
        "    for q in queries:\n"
        "        total += vocab.index(q, 1)\n"
        "    return total\n"
        "@hotloop(force_native=True)\n"
        "def rank_early_zero(vocab: list[int], queries: list[int]) -> int:\n"
        "    for q in queries:\n"
        "        idx = vocab.index(q)\n"
        "        if idx == 0:\n"
        "            return -1\n"
        "    return 0\n"
    )
    mojo_src, explain = _build(mod_p)
    assert "# hotloop:f57_loop_fused:3" in mojo_src
    assert "# hotloop:f57_loop_fused:2" in mojo_src
    assert "consecutive-loop-fusion" in explain
    assert "loop-invariant-index-map" in explain
    assert "def _py_build_first_idx_" in mojo_src
    # unfused_dep must NOT fuse
    ud_idx = mojo_src.find("def _native_unfused_dep(")
    ud_end = mojo_src.find("\n\ndef ", ud_idx + 1)
    assert "f57_loop_fused" not in mojo_src[ud_idx:ud_end]
    # rank_sum_start must NOT hoist index map
    rs_idx = mojo_src.find("def _native_rank_sum_start(")
    rs_end = mojo_src.find("\n\ndef ", rs_idx + 1)
    assert "_py_build_first_idx_" not in mojo_src[rs_idx:rs_end]

    sys.path.insert(0, str(tmp_path))
    try:
        import importlib
        M = importlib.import_module("a57_fg_mod")
        rng = random.Random(5702)
        xs = [rng.randint(-100, 200) for _ in range(1000)]
        assert M.fused_stats_list(xs, 50) == M.fused_stats_list._original(xs, 50)
        assert M.fused_stats_list([], 50) == 0
        xf = np.linspace(-50, 150, 1000, dtype=np.float64)
        xi = np.arange(-200, 800, dtype=np.int64)
        assert math.isclose(float(M.fused_stats_nd(xf)), float(M.fused_stats_nd._original(xf)), rel_tol=1e-11)
        assert M.fused_stats_nd._last_backend == "native"
        assert M.fused_stats_nd(xi) == M.fused_stats_nd._original(xi)
        assert type(M.fused_stats_nd(xi)) is type(M.fused_stats_nd._original(xi))
        assert M.fused_stats_nd._last_backend == "native"
        assert M.unfused_dep(xs[:60]) == M.unfused_dep._original(xs[:60])

        # Duplicates must return FIRST occurrence index
        vocab = [k % 120 for k in range(1000)]
        queries = [rng.randint(0, 119) for _ in range(200)]
        assert M.rank_sum_list(vocab, queries) == M.rank_sum_list._original(vocab, queries)
        assert M.rank_sum_list(vocab, queries[:3]) == M.rank_sum_list._original(vocab, queries[:3])
        assert M.rank_sum_list(vocab[:10], [vocab[0], vocab[5]]) == M.rank_sum_list._original(vocab[:10], [vocab[0], vocab[5]])
        assert M.rank_sum_list._last_backend == "native"
        with pytest.raises(ValueError):
            M.rank_sum_list(vocab, [0, 999999])
        assert M.rank_sum_start(vocab, [0, 1, 2, 3]) == M.rank_sum_start._original(vocab, [0, 1, 2, 3])
        # Regression test: _py_fidx_index_ must be in _RAISE_MARKERS so non-raising-looking _ptr_/_sptr_ compile
        assert M.rank_early_zero(vocab, [0] * 12) == -1
        with pytest.raises(ValueError):
            M.rank_early_zero(vocab, [999999])
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("a57_fg_mod", None)
