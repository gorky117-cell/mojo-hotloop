# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.26 strided 4-wide gather SIMD and branchless Int64 unboxing tests."""
from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest


def test_strided_ro_examples_geo_and_ar_use_gather_simd():
    from examples.geo_distance.original import accumulate_haversine_distance
    from examples.ar_spatial.original import find_closest_point_to_ray

    geo_mojo = Path(accumulate_haversine_distance._mod_file).with_name("fast.mojo").read_text(encoding="utf-8")
    ar_mojo = Path(find_closest_point_to_ray._mod_file).with_name("fast.mojo").read_text(encoding="utf-8")
    assert "_sptr_accumulate_haversine_distance" in geo_mojo and "_hl_gather4_f64(" in geo_mojo
    assert "_sptr_find_closest_point_to_ray" in ar_mojo and "_hl_gather4_f64(" in ar_mojo

    rng = np.random.default_rng(2601)
    raw_lats = rng.uniform(-80.0, 80.0, size=205)
    raw_lons = rng.uniform(-170.0, 170.0, size=205)
    for sl in (slice(None, None, 2), slice(1, None, 3), slice(None, None, -1), slice(200, 10, -2)):
        la = raw_lats[sl]
        lo = raw_lons[sl]
        la.flags.writeable = False
        lo.flags.writeable = False
        got = accumulate_haversine_distance(la, lo)
        ref = accumulate_haversine_distance._original(la, lo)
        assert accumulate_haversine_distance._last_backend == "native"
        assert math.isclose(float(got), float(ref), rel_tol=1e-11, abs_tol=1e-12)
        assert type(got) is type(ref)

    raw_x = rng.uniform(-100.0, 100.0, size=180)
    raw_y = rng.uniform(-100.0, 100.0, size=180)
    raw_z = rng.uniform(-100.0, 100.0, size=180)
    for sx, sy, sz in (
        (slice(None, None, 2), slice(1, None, 2), slice(None, None, -2)),
        (slice(None, None, -1), slice(None, None, -1), slice(None, None, -1)),
    ):
        vx, vy, vz = raw_x[sx], raw_y[sy], raw_z[sz]
        vx.flags.writeable = False
        vy.flags.writeable = False
        vz.flags.writeable = False
        got = find_closest_point_to_ray(vx, vy, vz, 0.1, -0.2, 0.3, 0.5, 0.5, 0.70710678)
        ref = find_closest_point_to_ray._original(vx, vy, vz, 0.1, -0.2, 0.3, 0.5, 0.5, 0.70710678)
        assert find_closest_point_to_ray._last_backend == "native"
        assert got == ref


def test_strided_float64_sum_extrema_and_zip_strict(tmp_path):
    mod_p = tmp_path / "strided_f64_ops.py"
    mod_p.write_text(
        "from hotloop import hotloop\n\n"
        "@hotloop(cache_check='off')\n"
        "def s_filtered_sum(xs: list[float]) -> float:\n"
        "    return sum(x * 1.5 for x in xs if x > 0.0)\n\n"
        "@hotloop(cache_check='off')\n"
        "def s_negzero_sum(xs: list[float]) -> float:\n"
        "    acc: float = -0.0\n"
        "    for x in xs:\n"
        "        acc += x\n"
        "    return acc\n\n"
        "@hotloop(cache_check='off')\n"
        "def s_zip_dot(xs: list[float], ys: list[float]) -> float:\n"
        "    acc: float = 0.0\n"
        "    for a, b in zip(xs, ys, strict=True):\n"
        "        acc += a * b\n"
        "    return acc\n\n"
        "@hotloop(cache_check='off')\n"
        "def s_argmin(xs: list[float]) -> int:\n"
        "    best_i: int = -1\n"
        "    best_v: float = 1e308\n"
        "    for i in range(len(xs)):\n"
        "        v = xs[i]\n"
        "        if v < best_v:\n"
        "            best_v = v\n"
        "            best_i = i\n"
        "    return best_i\n",
        encoding="utf-8",
    )
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(mod_p), "--no-verify"], check=True)
    mojo_src = next(tmp_path.rglob("*.mojo")).read_text(encoding="utf-8")
    assert "_hl_gather4_f64(" in mojo_src
    spec = importlib.util.spec_from_file_location("strided_f64_ops", mod_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["strided_f64_ops"] = mod
    spec.loader.exec_module(mod)

    base = np.linspace(-10.0, 25.0, 257, dtype=np.float64)
    v1 = base[::2]
    v2 = base[::-2]
    v1.flags.writeable = False
    v2.flags.writeable = False

    got_sum = mod.s_filtered_sum(v1)
    assert mod.s_filtered_sum._last_backend == "native"
    assert math.isclose(got_sum, mod.s_filtered_sum._original(v1), rel_tol=1e-13)

    # Signed zero check on strided view
    zbase = np.array([-0.0] * 18, dtype=np.float64)
    zv = zbase[::2]
    zv.flags.writeable = False
    got_z = mod.s_negzero_sum(zv)
    ref_z = mod.s_negzero_sum._original(zv)
    assert mod.s_negzero_sum._last_backend == "native"
    assert math.copysign(1.0, float(got_z)) == math.copysign(1.0, float(ref_z))

    # Mixed contiguous + strided zip(strict=True)
    contig = np.ones(len(v2), dtype=np.float64) * 2.0
    contig.flags.writeable = False
    got_dot = mod.s_zip_dot(contig, v2)
    assert mod.s_zip_dot._last_backend == "native"
    assert math.isclose(got_dot, mod.s_zip_dot._original(contig, v2), rel_tol=1e-13)

    with pytest.raises(ValueError):
        mod.s_zip_dot(v1, v1[:-1])

    # First-occurrence tie breaking across strided SIMD lanes
    ties = np.array([9.0, 5.0, 9.0, 1.0, 9.0, 1.0, 9.0, 2.0, 9.0, 1.0, 9.0, 1.0, 9.0, 1.0, 9.0, 3.0, 9.0, 1.0], dtype=np.float64)
    tv = ties[1::2]
    tv.flags.writeable = False
    assert mod.s_argmin(tv) == mod.s_argmin._original(tv) == 1
    assert mod.s_argmin._last_backend == "native"

    # Alpha.28: valid aligned native-endian writable 1D strided views execute natively on proven read-only kernels
    wr = np.ones(128, dtype=np.float64)[::2]
    assert math.isclose(mod.s_filtered_sum(wr), mod.s_filtered_sum._original(wr))
    assert mod.s_filtered_sum._last_backend == "native"

    # Negative control: non-native endianness / zero-stride strided view MUST stay Python fallback
    wr_be = np.ones(128, dtype=">f8")[::2]
    assert math.isclose(mod.s_filtered_sum(wr_be), mod.s_filtered_sum._original(wr_be))
    assert mod.s_filtered_sum._last_backend == "python_fallback_incompatible_layout"


def test_strided_int64_simd_overflow_and_branchless_unboxing(tmp_path):
    mod_p = tmp_path / "strided_i64_ops.py"
    mod_p.write_text(
        "from hotloop import hotloop\n\n"
        "@hotloop(cache_check='off')\n"
        "def s_i64_sum(xs: list[int]) -> int:\n"
        "    total: int = 0\n"
        "    for x in xs:\n"
        "        total += x\n"
        "    return total\n\n"
        "@hotloop(cache_check='off')\n"
        "def s_i64_max(xs: list[int]) -> int:\n"
        "    best: int = xs[0]\n"
        "    for i in range(1, len(xs)):\n"
        "        if xs[i] > best:\n"
        "            best = xs[i]\n"
        "    return best\n",
        encoding="utf-8",
    )
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(mod_p), "--no-verify"], check=True)
    mojo_src = next(tmp_path.rglob("*.mojo")).read_text(encoding="utf-8")
    assert "_hl_gather4_i64(" in mojo_src
    spec = importlib.util.spec_from_file_location("strided_i64_ops", mod_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["strided_i64_ops"] = mod
    spec.loader.exec_module(mod)

    arr = np.arange(-40, 45, dtype=np.int64)
    for sl in (slice(None, None, 2), slice(None, None, -2), slice(3, None, 3)):
        v = arr[sl]
        v.flags.writeable = False
        assert mod.s_i64_sum(v) == mod.s_i64_sum._original(v)
        assert mod.s_i64_sum._last_backend == "native"
        assert mod.s_i64_max(v) == mod.s_i64_max._original(v)
        assert mod.s_i64_max._last_backend == "native"

    # Cross-lane / intermediate Int64 overflow must preserve Python arbitrary precision
    ovf = np.array([2**62, 1, 2**62, 2, 2**62, 3, -2**62, 4, 2**62, 5], dtype=np.int64)[::2]
    ovf.flags.writeable = False
    assert mod.s_i64_sum(ovf) == mod.s_i64_sum._original(ovf)

    # Branchless int unboxing across 0, +/-1-digit (30-bit), and multi-digit boundaries
    edge_vals = [0, 1, -1, 0, (1 << 30) - 1, -((1 << 30) - 1), 1 << 30, -(1 << 30), (1 << 62) - 5, -(1 << 62) + 7]
    mod.s_i64_sum._force_native = True
    try:
        for n in (0, 1, 3, 4, 5, 7, 8, 9, 65):
            payload = (edge_vals * ((n // len(edge_vals)) + 1))[:n]
            assert mod.s_i64_sum(payload) == sum(payload)
            assert mod.s_i64_sum._last_backend == "native"
    finally:
        mod.s_i64_sum._force_native = False
