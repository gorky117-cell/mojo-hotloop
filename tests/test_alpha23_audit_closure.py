# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.23 Phase A audit closure tests: TSC/env_dict hardening, CPython 3.12 sum() Neumaier, and genuine HOTLOOP_NO_AVX2=1 parity."""

from __future__ import annotations

import array
import importlib.util
import math
import os
import subprocess
import sys
import warnings

import numpy as np
import pytest

from hotloop import HotloopNativeExecutionError, hotloop
from hotloop.backends.mojo import MojoBackend


AUDIT_MOD_SRC = """
import math
from hotloop import hotloop

@hotloop
def sum_list(xs: list[float]) -> float:
    return sum(xs)

@hotloop
def sum_gen(xs: list[float]) -> float:
    return sum(x * 1.0 for x in xs)

@hotloop
def sum_start(xs: list[float], st: float) -> float:
    return sum(xs, st)

@hotloop
def sum_filt(xs: list[float], thresh: float) -> float:
    return sum(x for x in xs if x > thresh)

@hotloop
def sum_zip_strict(a: list[float], b: list[float]) -> float:
    return sum(x / y for x, y in zip(a, b, strict=True))

@hotloop
def exp_log_simd(xs: list[float], scale: float) -> float:
    acc: float = 0.0
    for x in xs:
        acc += math.exp(x) * scale
    return acc
"""


@pytest.fixture(scope="module")
def audit_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha23_audit")
    src_p = td / "audit_mod.py"
    src_p.write_text(AUDIT_MOD_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("alpha23_audit_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha23_audit_mod"] = mod
    spec.loader.exec_module(mod)
    mod._src_path = src_p
    return mod


def test_alpha23_audit_a3_sum_neumaier_and_filtered_np_provenance(audit_mod):
    audit_mod.sum_list._force_native = True
    audit_mod.sum_gen._force_native = True
    audit_mod.sum_start._force_native = True
    audit_mod.sum_filt._force_native = True
    audit_mod.sum_zip_strict._force_native = True
    try:
        for fn in (audit_mod.sum_list, audit_mod.sum_gen):
            for seq in (
                [1e16, 1.0, -1e16],
                [1e16, 1.0, -1e16] * 3,
                [1e12, 1e-4, 1e-4, 1e-4, -1e12, 1e-4, 1e-4, 1e-4],
                [((-1.0) ** i) * 1e8 for i in range(16)],
                [1e-320] * 8,
                [1e308, 1e308, -1e308, 0.0, 0.0, 0.0, 0.0, 0.0],
                [1e308, 1.0, -1e308, 0.0, 0.0, 0.0, 0.0, 0.0],
                [float("inf"), 1.0, -float("inf"), 2.0, 3.0, 4.0, 5.0, 6.0],
                [-0.0] * 8,
            ):
                exp = fn._original(seq)
                got = fn(seq)
                assert fn._last_backend == "native"
                if math.isnan(exp):
                    assert math.isnan(got)
                else:
                    assert got == exp and math.copysign(1.0, got) == math.copysign(1.0, exp), (seq, got, exp)

        arr = np.array([1e16, 1.0, -1e16] * 3, dtype=np.float64)
        a_d = array.array("d", [1e16, 1.0, -1e16] * 3)
        mv = memoryview(a_d)
        for inp in (a_d, mv, arr):
            exp = audit_mod.sum_list._original(inp)
            got = audit_mod.sum_list(inp)
            assert type(got) is type(exp) and got == exp

        arr8 = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0], dtype=np.float64)
        hit = audit_mod.sum_filt(arr8, 4.0)
        assert type(hit) is np.float64 and hit == audit_mod.sum_filt._original(arr8, 4.0)
        miss = audit_mod.sum_filt(arr8, 100.0)
        assert type(miss) is float and miss == 0.0

        for seq in ([], [-0.0], [-0.0] * 8):
            g0 = audit_mod.sum_start(seq, -0.0)
            assert g0 == 0.0 and math.copysign(1.0, g0) == -1.0

        assert audit_mod.sum_zip_strict([1e16, 2.0, -1e16], [1.0, 2.0, 1.0]) == 1.0
        with pytest.raises(ZeroDivisionError):
            audit_mod.sum_zip_strict([1.0, 2.0, 3.0], [1.0, 0.0])
    finally:
        for fn in (audit_mod.sum_list, audit_mod.sum_gen, audit_mod.sum_start, audit_mod.sum_filt, audit_mod.sum_zip_strict):
            fn._force_native = False


def test_alpha23_audit_a2_environ_replacement_and_strict_perf(audit_mod):
    # Create fresh non-forced dispatcher bound to the compiled module
    disp = hotloop(audit_mod.sum_list._original)
    # Prime compilation/loading and warned_slower on short list
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert disp([1.0, 2.0]) == 3.0
        assert disp._last_backend == "python_fallback_slower"

    old_env = os.environ
    try:
        # 1. Replacing os.environ with a custom dict must invalidate stale env_dict cache
        os.environ = {"HOTLOOP_FORCE_NATIVE": "1"}
        assert disp([1e16, 1.0, -1e16]) == 1.0
        assert disp._last_backend == "native"

        # 2. Replacing os.environ with HOTLOOP_STRICT_PERF=1 after warned_slower=1 must raise
        os.environ = {"HOTLOOP_STRICT_PERF": "1"}
        with pytest.raises(HotloopNativeExecutionError):
            disp([1.0, 2.0])
    finally:
        os.environ = old_env

    # 3. Swapping os.environ._data in place must also be noticed cleanly
    if hasattr(os.environ, "_data"):
        orig_data = os.environ._data
        try:
            os.environ._data = {b"HOTLOOP_FORCE_NATIVE": b"1"}
            assert disp([1e16, 1.0, -1e16]) == 1.0
            assert disp._last_backend == "native"
        finally:
            os.environ._data = orig_data


def test_alpha23_audit_a1_a4_no_rdtsc_and_genuine_no_avx2_parity(audit_mod):
    code = (
        "import importlib.util, math, numpy as np, hotloop._fast_dispatch as fd; "
        "hw, env_off, slots = fd.avx2_status(); "
        "assert env_off == 1 and slots == 0, (hw, env_off, slots); "
        f"spec = importlib.util.spec_from_file_location('audit_sub', {str(audit_mod._src_path)!r}); "
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
        "inf_exp = np.array([0.0, float('-inf'), float('inf'), float('nan'), 1.0], dtype=np.float64); "
        "assert math.isnan(float(mod.exp_log_simd(inf_exp, 1.0))); "
        "mod.sum_list._force_native = True; "
        "assert mod.sum_list([1e16, 1.0, -1e16] * 3) == 3.0; "
        "print('NO_AVX2_AUDIT_OK', hw, env_off, slots)"
    )
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    env["HOTLOOP_NO_RDTSC"] = "1"
    env["HOTLOOP_CACHE_CHECK"] = "runtime"
    res = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert "NO_AVX2_AUDIT_OK" in res.stdout
