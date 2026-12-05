# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.10 CPython 3.12 ABI fast-path, _PyListStrView borrowing, and runtime safety audit tests."""

from __future__ import annotations

import importlib.util
import math
import os
from pathlib import Path
import subprocess
import sys
import warnings

import pytest


ROOT = Path(__file__).resolve().parent.parent

SAFETY_PROBE_SRC = """from hotloop import hotloop

@hotloop(force_native=True)
def probe_int_bounds(x: int) -> int:
    return x + 1

@hotloop(force_native=True)
def probe_float_bits(x: float) -> float:
    return x * 2.0

@hotloop(force_native=True)
def probe_unicode_slices(s: str, step: int) -> list[str]:
    if len(s) == 0:
        return []
    if step <= 0:
        step = 1
    out: list[str] = []
    i: int = 0
    n: int = len(s)
    while i < n:
        end: int = i + step
        if end > n:
            end = n
        _ = s[i]
        out.append(s[i:end])
        i = end
    return out

@hotloop(force_native=True)
def probe_strview_list(xs: list[str], target: str) -> list[int]:
    hits: int = 0
    total: int = 0
    for s in xs:
        clean: str = s.strip()
        total += len(clean)
        if target in clean:
            hits += 1
    in_flag: int = 1 if target in xs else 0
    return [len(xs), hits, total, in_flag]

@hotloop
def probe_empty_passthrough(text: str) -> str:
    result: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        result.append(text[i])
        i += 1
    return "".join(result)
"""


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(SAFETY_PROBE_SRC, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_path), "--no-verify"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class _IntSub(int):
    pass


class _FloatSub(float):
    pass


class _StrSub(str):
    pass


class _ListSub(list):
    pass


def test_alpha10_pylong_and_pyfloat_abi_boundaries_and_subclasses(tmp_path: Path):
    mod = _build_and_load(tmp_path, "a10_safety_nums")

    # 0, +/-1-digit PyLong (<= 2^30 - 1), multi-digit, and INT64 limits
    native_vals = [
        0, 1, -1, 250, -250,
        (1 << 30) - 1, -(1 << 30) + 1,
        1 << 30, -(1 << 30),
        (1 << 62), -(1 << 62),
        (1 << 63) - 2, -(1 << 63),
    ]
    for v in native_vals:
        assert mod.probe_int_bounds(v) == v + 1
        assert mod.probe_int_bounds._last_backend == "native"

    # Overflow and subclass/bool inputs must fall back safely without corruption
    for bad in [(1 << 63) - 1, 1 << 63, -(1 << 64), True, False, _IntSub(41)]:
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            got = mod.probe_int_bounds(bad)
        assert got == mod.probe_int_bounds._original(bad)
        assert mod.probe_int_bounds._last_backend != "native"

    # Float ob_fval fast path: -0.0, inf, nan, subclass
    neg_zero = mod.probe_float_bits(-0.0)
    assert math.copysign(1.0, neg_zero) == -1.0 and neg_zero == 0.0
    assert mod.probe_float_bits._last_backend == "native"
    assert math.isnan(mod.probe_float_bits(float("nan")))
    assert mod.probe_float_bits._last_backend == "native"
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert mod.probe_float_bits(_FloatSub(3.5)) == 7.0
        assert mod.probe_float_bits._last_backend != "native"


def test_alpha10_compact_nonascii_and_empty_passthrough_safety(tmp_path: Path):
    mod = _build_and_load(tmp_path, "a10_safety_strs")

    # Compact ASCII, Latin-1 (kind=1), UCS-2 (kind=2), UCS-4 (kind=4)
    for text in ["", "ascii_ok", "café_latin1", "नमस्ते_ucs2", "🚀_ucs4_⚡"]:
        assert mod.probe_unicode_slices(text, 3) == mod.probe_unicode_slices._original(text, 3)
        assert mod.probe_unicode_slices._last_backend == "native"

    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        sub_s = _StrSub("café")
        assert mod.probe_unicode_slices(sub_s, 2) == mod.probe_unicode_slices._original(sub_s, 2)
        assert mod.probe_unicode_slices._last_backend != "native"

    # Empty passthrough shortcut preserves identity with canonical empty str and falls back on StrSub("")
    empty_res = mod.probe_empty_passthrough("")
    assert empty_res == "" and type(empty_res) is str and empty_res is ""
    assert mod.probe_empty_passthrough._last_backend == "native"
    assert mod.probe_empty_passthrough("a") == "a"
    assert mod.probe_empty_passthrough._last_backend == "native"
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert mod.probe_empty_passthrough(_StrSub("")) == ""
        assert mod.probe_empty_passthrough._last_backend != "native"


def test_alpha10_strview_list_borrowing_refcount_and_adversarial_inputs(tmp_path: Path):
    mod = _build_and_load(tmp_path, "a10_safety_list")

    items = [f"item_{i}_café" for i in range(50)] + ["target"]
    rc_list_before = sys.getrefcount(items)
    rc_elems_before = [sys.getrefcount(x) for x in items]

    for _ in range(25):
        got = mod.probe_strview_list(items, "target")
        ref = mod.probe_strview_list._original(items, "target")
        assert got == ref
        assert mod.probe_strview_list._last_backend == "native"

    assert sys.getrefcount(items) == rc_list_before
    assert [sys.getrefcount(x) for x in items] == rc_elems_before

    # Adversarial list inputs: list subclass, str subclass element, lone surrogate
    for bad_list in [
        _ListSub(["a", "target"]),
        ["ok", _StrSub("target")],
        ["\ud800", "target"],
    ]:
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert mod.probe_strview_list(bad_list, "target") == mod.probe_strview_list._original(bad_list, "target")
            assert mod.probe_strview_list._last_backend != "native"

    # Mixed non-str item falls back to Python semantics and raises identical AttributeError
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        with pytest.raises(AttributeError):
            mod.probe_strview_list(["ok", 123], "target")
        assert mod.probe_strview_list._last_backend != "native"


def test_alpha10_pythonmalloc_debug_stress(tmp_path: Path):
    mod_path = tmp_path / "a10_malloc_stress.py"
    mod_path.write_text(SAFETY_PROBE_SRC, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_path), "--no-verify"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    script = f"""import sys
sys.path.insert(0, {repr(str(tmp_path))})
import a10_malloc_stress as m
items = [f"tok_{{i}}_café" for i in range(40)] + ["hit"]
for k in range(300):
    assert m.probe_int_bounds(k) == k + 1
    assert m.probe_unicode_slices("café_नमस्ते_🚀", 3) == ["caf", "é_न", "मस्", "ते_", "🚀"]
    assert m.probe_strview_list(items, "hit") == m.probe_strview_list._original(items, "hit")
    assert m.probe_empty_passthrough("") == ""
print("MALLOC_DEBUG_OK")
"""
    dbg_env = dict(env)
    dbg_env["PYTHONMALLOC"] = "debug"
    proc = subprocess.run(
        [sys.executable, "-X", "dev", "-c", script],
        env=dbg_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "MALLOC_DEBUG_OK" in proc.stdout
