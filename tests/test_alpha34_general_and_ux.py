# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0

"""Alpha.34 tests for generalized compiler syntax, C-ABI buffer checks, and CLI/UX diagnostics."""

import json
import os
import subprocess
import sys
import warnings

import numpy as np
import pytest

from hotloop import explain_fallback, hotloop, inspect_dispatch, why
from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
from hotloop.backends.mojo import MojoBackend


def _build_mod(tmp_path, name: str, source: str):
    p = tmp_path / f"{name}.py"
    p.write_text(source, encoding="utf-8")
    ok, msg, _ = MojoBackend().build(str(p))
    assert ok, f"Build failed for {name}: {msg}"
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    if name in sys.modules:
        del sys.modules[name]
    return __import__(name)


def test_alpha34_pow_list_startswith_native(tmp_path):
    src = """
from hotloop import hotloop

@hotloop(force_native=True)
def mod_pow_batch(bases: list[int], exp: int, mod: int) -> int:
    acc: int = 0
    for b in bases:
        acc += pow(b, exp, mod)
    return acc

@hotloop(force_native=True)
def mod_pow_kw(b: int, e: int, m: int) -> int:
    return pow(base=b, exp=e, mod=m)

@hotloop(force_native=True)
def list_builders(xs: list[int], scale: int) -> list[int]:
    a = list(range(len(xs)))
    b = list(x * scale for x in xs if x > 0)
    c = list(xs)
    d = {k: k + 10 for k in a}
    dk = list(d.keys())
    dv = list(d.values())
    out: list[int] = []
    for i in range(len(a)):
        out.append(a[i] + c[i] + dk[i] + dv[i])
    for v in b:
        out.append(v)
    return out

@hotloop(force_native=True)
def sliced_prefix_suffix_hits(lines: list[str]) -> int:
    hits: int = 0
    for s in lines:
        if s[2:10].startswith("http"):
            hits += 1
        if s[1:8].endswith(("🚀!", ".log")):
            hits += 2
        if s[2:].startswith("🚀"):
            hits += 4
        if s.endswith("cd"):
            hits += 8
    return hits

@hotloop(force_native=True)
def bounded_policy_check(s: str) -> bool:
    return s.startswith("http", 2, 10)
"""
    mod = _build_mod(tmp_path, "a34_gen_mod", src)

    # 1. 3-arg pow: positive/negative base, positive/negative mod, 0 exp, large values
    bases = [-7, -1, 0, 1, 2, 999999937, 1 << 60]
    for exp in (0, 1, 2, 5, 19):
        for m in (1, -1, 5, -5, 1_000_000_007, -998_244_353):
            got = mod.mod_pow_batch(bases, exp, m)
            ref = mod.mod_pow_batch._original(bases, exp, m)
            assert got == ref, f"Mismatch exp={exp} mod={m}: {got} != {ref}"
            assert mod.mod_pow_batch._last_backend == "native"

    assert mod.mod_pow_kw(123456789, 65537, 1000000007) == mod.mod_pow_kw._original(123456789, 65537, 1000000007)
    assert mod.mod_pow_kw._last_backend == "native"

    # Zero modulus must match ValueError; negative exp falls back cleanly
    with pytest.raises(ValueError):
        mod.mod_pow_kw(2, 3, 0)
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert mod.mod_pow_kw(3, -1, 7) == pow(3, -1, 7)
        assert mod.mod_pow_kw._last_backend == "python_fallback_semantics"

    # 2. list(...) constructors
    assert mod.list_builders([-3, 2, 0, 5], 3) == mod.list_builders._original([-3, 2, 0, 5], 3)
    assert mod.list_builders._last_backend == "native"
    orig_in = [1, 2, 3]
    out_lb = mod.list_builders(orig_in, 2)
    assert out_lb is not orig_in

    # 3. Sliced startswith / endswith native + bounded policy fallback check
    samples = [
        "xxhttp://a",
        "xabc🚀!zz",
        "ab🚀cd",
        "a",
        "",
        "abcd",
        "z.log!!",
        "abcdefg",
    ]
    assert mod.sliced_prefix_suffix_hits(samples) == mod.sliced_prefix_suffix_hits._original(samples)
    assert mod.sliced_prefix_suffix_hits._last_backend == "native"
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert mod.bounded_policy_check("xxhttp://a") is True
        assert mod.bounded_policy_check._last_backend == "python_fallback_semantics"


def test_alpha34_cli_doctor_explain_and_why(tmp_path):
    # Test explain on a mixed file containing both valid and invalid @hotloop functions
    mixed = tmp_path / "mixed_diag.py"
    mixed.write_text(
        """from hotloop import hotloop

@hotloop
def good_kernel(xs: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        acc += x
    return acc

@hotloop
def bad_kernel(x: int) -> int:
    yield x
""",
        encoding="utf-8",
    )

    doc_res = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "doctor", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    doc_data = json.loads(doc_res.stdout)
    assert doc_data["status"] in ("READY", "PYTHON_FALLBACK_ONLY")
    assert doc_data["runtime"]["fast_dispatch_loaded"] is True
    assert doc_data["runtime"]["avx2_active"] == (
        doc_data["runtime"]["avx2_hardware"] and not doc_data["runtime"]["avx2_env_disabled"]
    )

    exp_res = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", str(mixed), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    exp_data = json.loads(exp_res.stdout)
    fns = {f["name"]: f for f in exp_data["functions"]}
    assert fns["good_kernel"]["status"] == "NATIVE_QUALIFIED"
    assert fns["bad_kernel"]["status"] == "UNSUPPORTED_SYNTAX"

    # Strict explain exits non-zero when an unsupported function exists
    exp_strict = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", str(mixed), "--strict"],
        capture_output=True,
        text=True,
    )
    assert exp_strict.returncode == 1

    # explain_fallback / why on unbuilt vs plain function
    @hotloop
    def unbuilt_add(a: int, b: int) -> int:
        return a + b

    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert unbuilt_add(2, 3) == 5
    exp_info = explain_fallback(unbuilt_add)
    assert exp_info["reason_code"] == "unbuilt"
    assert "hotloop build" in exp_info["actionable_hint"]
    assert why(lambda x: x)["reason_code"] == "not_hotloop"


def test_alpha34_cabi_buffer_acq_strided_and_errors(tmp_path):
    src = """
from hotloop import hotloop

@hotloop(force_native=True)
def sum_1d(xs: list[float]) -> float:
    s: float = 0.0
    for i in range(len(xs)):
        s += xs[i]
    return s
"""
    mod = _build_mod(tmp_path, "a34_buf_mod", src)

    # Contiguous float64
    arr = np.arange(64, dtype=np.float64)
    assert mod.sum_1d(arr) == pytest.approx(mod.sum_1d._original(arr))
    assert mod.sum_1d._last_backend == "native"

    # Writable strided float64 (step=2 and negative step=-2)
    s2 = arr[::2]
    assert mod.sum_1d(s2) == pytest.approx(mod.sum_1d._original(s2))
    assert mod.sum_1d._last_backend == "native"
    sneg = arr[::-2]
    assert mod.sum_1d(sneg) == pytest.approx(mod.sum_1d._original(sneg))
    assert mod.sum_1d._last_backend == "native"

    # Unsupported 2D and wrong dtype cleanly fall back via hl_try_acquire_buf1d
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        mat2d = np.arange(16, dtype=np.float64).reshape(4, 4)
        assert np.array_equal(mod.sum_1d(mat2d), mod.sum_1d._original(mat2d))
        assert mod.sum_1d._last_backend == "python_fallback_incompatible_layout"
        f32 = np.arange(16, dtype=np.float32)
        assert mod.sum_1d(f32) == pytest.approx(float(f32.sum()))
        assert mod.sum_1d._last_backend == "python_fallback_incompatible_layout"
