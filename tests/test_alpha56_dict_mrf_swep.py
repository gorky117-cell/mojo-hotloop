"""Permanent Alpha.56 regression tests for:
- G1: infer_empty_dict_type with IfExp ternary dict updates & early returns (incl. dx07_dict_early)
- F1: NumPy / array.array / memoryview pointer-backed multi-reduction fusion (+ strided _sptr_,
      scalar provenance, NaN/signed-zero/inf/empty parity, np.int64 wrapping vs Python bigint overflow)
- F2: paired monotonic-deque sliding-window-extrema-pair-O(N) (Forms A/B/C, stack[65] vs List[Int],
      rolling range, spike count, sibling jvar shadowing, boundary windows, overflow & negative controls)
- F6: hotloop explain tags emitted strictly when the optimization is emitted
- Phase H: default-native admission for 1-arg iterable min/max multi-reduction NumPy arrays
"""
from __future__ import annotations

import json
import math
import pathlib
import random
import subprocess
import sys

import numpy as np
import pytest


def _eq(a, b) -> bool:
    if isinstance(a, (float, np.floating)) and isinstance(b, (float, np.floating)):
        af, bf = float(a), float(b)
        if math.isnan(af) and math.isnan(bf):
            return True
        if af == 0.0 and bf == 0.0:
            return math.copysign(1.0, af) == math.copysign(1.0, bf)
        return math.isclose(af, bf, rel_tol=1e-12, abs_tol=1e-12)
    return a == b


def test_alpha56_g1_f1_f2_f6_and_phase_h(tmp_path: pathlib.Path) -> None:
    src = tmp_path / "a56_reg.py"
    src.write_text(
        "import array\n"
        "import numpy as np\n"
        "from hotloop import hotloop\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def dx07_dict_early(ks: list[int], vs: list[int], s: int) -> int:\n"
        "    d = {}\n"
        "    for i in range(len(ks)):\n"
        "        k = ks[i]\n"
        "        d[k] = d[k] + vs[i] if k in d else vs[i]\n"
        "        if d[k] >= s:\n"
        "            return k\n"
        "    return -1\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def dict_str_ternary(keys: list[str], vals: list[float], thr: float) -> str:\n"
        "    d = {}\n"
        "    for i in range(len(keys)):\n"
        "        k = keys[i]\n"
        "        d[k] = d[k] + vals[i] if k in d else vals[i]\n"
        "        if d[k] >= thr:\n"
        "            return k\n"
        "    return ''\n"
        "\n"
        "@hotloop\n"
        "def mrf_np_f64(xs: np.ndarray) -> float:\n"
        "    lo = min(xs)\n"
        "    hi = max(xs)\n"
        "    s = sum(xs)\n"
        "    return (hi - lo) + s\n"
        "\n"
        "@hotloop\n"
        "def mrf_np_f64_pair(xs: np.ndarray) -> float:\n"
        "    lo = min(xs)\n"
        "    hi = max(xs)\n"
        "    return hi - lo\n"
        "\n"
        "@hotloop\n"
        "def mrf_i_any(xs: list[int]) -> int:\n"
        "    lo = min(xs)\n"
        "    hi = max(xs)\n"
        "    s = sum(xs)\n"
        "    return (hi - lo) + s\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def swep_slice_range(xs: list[int], w: int) -> int:\n"
        "    total = 0\n"
        "    for i in range(0, len(xs) - w + 1):\n"
        "        lo = min(xs[i : i + w])\n"
        "        hi = max(xs[i : i + w])\n"
        "        total += hi - lo\n"
        "    return total\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def swep_loop_range(xs: list[int], w: int) -> int:\n"
        "    total = 0\n"
        "    for i in range(0, len(xs) - w + 1):\n"
        "        hi = xs[i]\n"
        "        for j in range(i + 1, i + w):\n"
        "            if xs[j] > hi:\n"
        "                hi = xs[j]\n"
        "        lo = xs[i]\n"
        "        for j in range(i + 1, i + w):\n"
        "            if xs[j] < lo:\n"
        "                lo = xs[j]\n"
        "        total += hi - lo\n"
        "    return total\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def swep_spike_count(xs: list[int], w: int, spread: int) -> int:\n"
        "    cnt = 0\n"
        "    for i in range(0, len(xs) - w + 1):\n"
        "        lo = min(xs[i : i + w])\n"
        "        hi = max(xs[i : i + w])\n"
        "        if (hi - lo) >= spread:\n"
        "            cnt += 1\n"
        "    return cnt\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def kw_match_param(fn: int, match: int) -> int:\n"
        "    return fn * 2 + match\n"
        "\n"
        "@hotloop(force_native=True)\n"
        "def swep_neg_diff_w(xs: list[int], w: int) -> int:\n"
        "    total = 0\n"
        "    for i in range(0, len(xs) - w + 1):\n"
        "        lo = min(xs[i : i + w])\n"
        "        hi = max(xs[i : i + (w - 1)])\n"
        "        total += hi - lo\n"
        "    return total\n",
        encoding="utf-8",
    )
    neg_src = tmp_path / "a56_neg.py"
    neg_src.write_text(
        "from hotloop import hotloop\n"
        "@hotloop\n"
        "def dict_neg_mixed(ks: list[int], mode: int) -> int:\n"
        "    d = {}\n"
        "    d[ks[0]] = 1 if mode == 0 else 'bad'\n"
        "    return len(d)\n",
        encoding="utf-8",
    )
    rneg = subprocess.run([sys.executable, "-m", "hotloop.cli", "explain", "--json", str(neg_src)], capture_output=True, text=True)
    neg_exp = {fn["name"]: fn for fn in json.loads(rneg.stdout)["functions"]}
    assert neg_exp["dict_neg_mixed"]["status"] == "UNSUPPORTED_SYNTAX"

    rb = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src)], capture_output=True, text=True)
    assert rb.returncode == 0, rb.stdout + rb.stderr

    # Verify explain tags accurately reflect emitted IR (negative control: different widths do NOT emit pair tag)
    rexp = subprocess.run([sys.executable, "-m", "hotloop.cli", "explain", "--json", str(src)], capture_output=True, text=True)
    exp = {fn["name"]: fn for fn in json.loads(rexp.stdout)["functions"]}
    assert exp["dx07_dict_early"]["status"] == "NATIVE_QUALIFIED"
    assert exp["dict_str_ternary"]["status"] == "NATIVE_QUALIFIED"
    assert "multi-reduction-fusion" in exp["mrf_np_f64"]["modes"]
    assert "SIMD/buffer-ptr" in exp["mrf_np_f64"]["modes"]
    assert "sliding-window-extrema-pair-O(N)" in exp["swep_slice_range"]["modes"]
    assert "sliding-window-extrema-pair-O(N)" in exp["swep_loop_range"]["modes"]
    assert "sliding-window-extrema-pair-O(N)" in exp["swep_spike_count"]["modes"]
    assert "sliding-window-extrema-pair-O(N)" not in exp["swep_neg_diff_w"]["modes"]

    ir = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    assert "var _swep_val" in ir
    assert "(not _np_xs)" in ir
    assert "if _swep_ok" in ir or "var _swep_ok" in ir
    assert "if _swe_ok" in ir or "var _swe_cap" in ir

    # Execute differential parity checks in isolated subprocess
    runner = tmp_path / "run_a56.py"
    runner.write_text(
        "import array, math, random, sys\n"
        "import numpy as np\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import a56_reg as M\n"
        "INT64_MAX = (1 << 63) - 1\n"
        "INT64_MIN = -(1 << 63)\n"
        "def eq(a, b):\n"
        "    if isinstance(a, (float, np.floating)) and isinstance(b, (float, np.floating)):\n"
        "        af, bf = float(a), float(b)\n"
        "        if math.isnan(af) and math.isnan(bf): return True\n"
        "        if af == 0.0 and bf == 0.0: return math.copysign(1.0, af) == math.copysign(1.0, bf)\n"
        "        return math.isclose(af, bf, rel_tol=1e-12, abs_tol=1e-12)\n"
        "    return a == b\n"
        "def chk(lbl, fn, *args, req_native=False):\n"
        "    try: g, ge = fn(*args), None\n"
        "    except Exception as e: g, ge = None, type(e).__name__\n"
        "    try: e, ee = fn._original(*args), None\n"
        "    except Exception as ex: e, ee = None, type(ex).__name__\n"
        "    assert ge == ee and (ge is not None or eq(g, e)), f'{lbl}: got=({g!r},{ge}) exp=({e!r},{ee})'\n"
        "    if req_native:\n"
        "        assert fn._last_backend == 'native', f'{lbl}: backend={fn._last_backend}'\n"
        "# G1 ternary dict inference\n"
        "chk('dx07_hit', M.dx07_dict_early, [1,2,1,3,2], [3,4,8,1,5], 10, req_native=True)\n"
        "chk('dx07_miss', M.dx07_dict_early, [1,2,3], [1,2,3], 99, req_native=True)\n"
        "chk('dx07_empty', M.dx07_dict_early, [], [], 1, req_native=True)\n"
        "chk('dict_str_hi', M.dict_str_ternary, ['क','ख','क'], [1.0, 2.0, 5.0], 5.0, req_native=True)\n"
        "# F1 NumPy / array / memoryview / strided / NaN / signed-zero / overflow\n"
        "af = np.linspace(-10.0, 50.0, 2000, dtype=np.float64)\n"
        "ai = np.array([(i * 17) % 1000 - 500 for i in range(2000)], dtype=np.int64)\n"
        "chk('mrf_f64', M.mrf_np_f64, af, req_native=True)\n"
        "chk('mrf_f64_str', M.mrf_np_f64, af[::2], req_native=True)\n"
        "chk('mrf_f64_str3', M.mrf_np_f64, af[1::3], req_native=True)\n"
        "chk('mrf_f64_pair', M.mrf_np_f64_pair, af, req_native=True)\n"
        "chk('mrf_i64', M.mrf_i_any, ai, req_native=True)\n"
        "chk('mrf_i64_str', M.mrf_i_any, ai[::2], req_native=True)\n"
        "chk('mrf_f64_nan0', M.mrf_np_f64, np.array([float('nan'), 1.0, 2.0]))\n"
        "chk('mrf_f64_nan1', M.mrf_np_f64, np.array([1.0, float('nan'), 2.0]))\n"
        "chk('mrf_f64_inf', M.mrf_np_f64, np.array([float('inf'), 1.0, 2.0]))\n"
        "chk('mrf_f64_sz', M.mrf_np_f64, np.array([-0.0, 0.0]))\n"
        "chk('mrf_f64_empty', M.mrf_np_f64, np.array([], dtype=np.float64))\n"
        "chk('mrf_i64_empty', M.mrf_i_any, np.array([], dtype=np.int64))\n"
        "chk('mrf_i64_ovf', M.mrf_i_any, np.array([INT64_MAX, 1], dtype=np.int64))\n"
        "chk('mrf_arr_f', M.mrf_np_f64, array.array('d', [1.5, -2.5, 4.0, 3.0]))\n"
        "chk('mrf_mv_f', M.mrf_np_f64, memoryview(array.array('d', [1.5, -2.5, 4.0, 3.0])))\n"
        "chk('mrf_arr_i_ovf', M.mrf_i_any, array.array('q', [INT64_MAX, 1]))\n"
        "chk('mrf_list_i_ovf', M.mrf_i_any, [INT64_MAX, 1])\n"
        "assert type(M.mrf_np_f64(af)) is type(M.mrf_np_f64._original(af))\n"
        "assert type(M.mrf_i_any(ai)) is type(M.mrf_i_any._original(ai))\n"
        "# F2 paired monotonic deque: boundaries, duplicates, extremes, randomized\n"
        "rng = random.Random(5656)\n"
        "for w in (-2, 0, 1, 2, 7, 8, 9, 63, 64, 65, 66, 128):\n"
        "    xs = [rng.randint(-1000, 1000) for _ in range(130)]\n"
        "    chk(f'sl_{w}', M.swep_slice_range, xs, w, req_native=True)\n"
        "    chk(f'lp_{w}', M.swep_loop_range, xs, w, req_native=True)\n"
        "    chk(f'sp_{w}', M.swep_spike_count, xs, w, 1500, req_native=True)\n"
        "    chk(f'negw_{w}', M.swep_neg_diff_w, xs, w, req_native=True)\n"
        "chk('swep_dup', M.swep_slice_range, [7]*80, 64, req_native=True)\n"
        "chk('swep_empty', M.swep_slice_range, [], 8, req_native=True)\n"
        "chk('swep_singleton', M.swep_slice_range, [42], 8, req_native=True)\n"
        "chk('swep_ovf', M.swep_slice_range, [INT64_MAX, INT64_MIN]*12, 8)\n"
        "chk('swep_wmax', M.swep_slice_range, [], INT64_MAX)\n"
        "chk('kw_match', M.kw_match_param, 3, 5, req_native=True)\n"
        "for t in range(40):\n"
        "    n = rng.randint(1, 160)\n"
        "    w = rng.choice([1, 7, 8, 32, 64, 65, n, n+1])\n"
        "    xs = [rng.randint(-5000, 5000) for _ in range(n)]\n"
        "    chk(f'rnd_{t}', M.swep_slice_range, xs, w, req_native=True)\n"
        "    chk(f'rnd_lp_{t}', M.swep_loop_range, xs, w, req_native=True)\n"
        "print('ALPHA56_REG_OK')\n",
        encoding="utf-8",
    )
    rr = subprocess.run([sys.executable, str(runner), str(tmp_path)], capture_output=True, text=True)
    assert rr.returncode == 0, rr.stdout + rr.stderr
    assert "ALPHA56_REG_OK" in rr.stdout
