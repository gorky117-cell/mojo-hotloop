# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.14 compiler generalization & independent unseen holdout coverage tests."""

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

ALPHA14_SRC = """import math
from hotloop import hotloop

@hotloop
def quantize_buckets(vals: list[float], scale: float) -> list[int]:
    out: list[int] = []
    for v in vals:
        mag: float = math.fabs(v) * scale
        out.append(math.trunc(mag) + math.trunc(v))
    return out

@hotloop
def trunc_int_identity(n: int, flag: bool) -> int:
    if flag:
        return math.trunc(n)
    return math.trunc(float(n) + 0.25)

@hotloop
def trunc_error_probe(x: float) -> int:
    return math.trunc(x)

@hotloop
def floor_fallback_holdout(x: float) -> int:
    return math.floor(x)

@hotloop
def format_telemetry_record(row_id: int, label: str, ratio: float, ok: bool) -> str:
    tag: str = label.strip().capitalize()
    sw: str = tag.swapcase()
    return f"#{row_id:04d}|{sw}|r={ratio:.2f}|raw={ratio}|ok={ok}|s={str(ratio)}"

@hotloop
def align_report_table(blob: str, width: int) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        s: str = raw.strip()
        if not s:
            continue
        out.append(s.center(width, ".") + "|" + s.ljust(width) + "|" + s.rjust(width, "_"))
    return out

@hotloop
def pad_identity_holdout(s: str, width: int, fill: str) -> str:
    return s.center(width, fill)
"""


def _build_and_load(tmp_path: Path, name: str, src: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(src, encoding="utf-8")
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


def test_alpha14_generalization_and_holdouts(tmp_path):
    mod = _build_and_load(tmp_path, "alpha14_gen_mod", ALPHA14_SRC)
    mojo_src = next(tmp_path.rglob("*.mojo")).read_text(encoding="utf-8")

    # Tree-shaken helpers verified present only when used
    assert "_checked_math_trunc" in mojo_src
    assert "_checked_math_fabs" in mojo_src
    assert "_capi_format_float" in mojo_src or "write_float" in mojo_src
    assert "_utf8_pad" in mojo_src

    # 1. math.floor / ceil / trunc / fabs: perf-routed short list vs native >=32 list
    short_vals = [1.2, -3.7, 2.5]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.quantize_buckets(short_vals, 1.5) == mod.quantize_buckets._original(short_vals, 1.5)
        assert mod.quantize_buckets._last_backend == "python_fallback_slower"

    vals = [1.2, -3.7, 0.0, -0.0, 2.5, -2.5] * 8  # len == 48 >= min_list_len
    assert mod.quantize_buckets(vals, 1.5) == mod.quantize_buckets._original(vals, 1.5)
    assert mod.quantize_buckets._last_backend == "native"

    # Exact int identity & precision preservation on large int > 2**53
    big_n = (1 << 55) + 7
    res_big = mod.trunc_int_identity(big_n, True)
    assert res_big == big_n and res_big is big_n
    assert mod.trunc_int_identity._last_backend == "native"
    assert mod.trunc_int_identity(10, False) == 10
    assert mod.trunc_int_identity._last_backend == "native"

    # Math error / overflow parity (NaN -> ValueError, inf -> OverflowError, huge float -> Python fallback int)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            mod.trunc_error_probe(float("nan"))
        with pytest.raises(OverflowError):
            mod.trunc_error_probe(float("inf"))
        assert mod.trunc_error_probe(1e30) == mod.trunc_error_probe._original(1e30)
        assert mod.trunc_error_probe._last_backend == "python_fallback_overflow"

    # 2. Float & zero-padded int f-strings + str(float) + capitalize() + swapcase()
    for rid, lbl, ratio, ok in [
        (5, "  aBcDe  ", 0.1 + 0.2, True),
        (-5, "hello", -0.0, False),
        (12345, "z9", 2.675, True),
        (0, "infcase", float("inf"), False),
        (1, "nanCase", float("nan"), True),
    ]:
        assert mod.format_telemetry_record(rid, lbl, ratio, ok) == mod.format_telemetry_record._original(rid, lbl, ratio, ok)
        assert mod.format_telemetry_record._last_backend == "native"

    # Non-ASCII capitalize/swapcase safely falls back to Python
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.format_telemetry_record(7, "straße", 1.25, True) == mod.format_telemetry_record._original(7, "straße", 1.25, True)
        assert mod.format_telemetry_record._last_backend == "python_fallback_semantics"

    # 3. str.center / ljust / rjust (UTF-8 codepoint lengths, odd/even symmetry, identity, bad fillchar fallback)
    short_blob = "  alpha  \nβγ\n🚀"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.align_report_table(short_blob, 5) == mod.align_report_table._original(short_blob, 5)
        assert mod.align_report_table._last_backend == "python_fallback_slower"

    long_blob = "\n".join(["  alpha  ", "βγ", "🚀", "", "xyzw"] * 40)
    assert len(long_blob) >= 256
    assert mod.align_report_table(long_blob, 5) == mod.align_report_table._original(long_blob, 5)
    assert mod.align_report_table._last_backend == "native"

    keep = "already_wide_enough"
    out_keep = mod.pad_identity_holdout(keep, 4, "*")
    assert out_keep is keep and mod.pad_identity_holdout._last_backend == "native"
    for w_s, w_n, f_ch in [("a", 4, " "), ("ab", 5, "*"), ("abc", 4, "é"), ("", 3, "-")]:
        assert mod.pad_identity_holdout(w_s, w_n, f_ch) == mod.pad_identity_holdout._original(w_s, w_n, f_ch)
        assert mod.pad_identity_holdout._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(TypeError):
            mod.pad_identity_holdout("a", 5, "xy")

    # Monkeypatch guard for math.trunc & unqualified math.floor fallback
    orig_trunc = math.trunc
    try:
        math.trunc = lambda _v: 777  # type: ignore[assignment]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.trunc_error_probe(3.9) == 777
            assert mod.trunc_error_probe._last_backend == "python_fallback_semantics"
    finally:
        math.trunc = orig_trunc
    assert mod.trunc_error_probe(3.9) == 3
    assert mod.trunc_error_probe._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.floor_fallback_holdout(3.9) == 3
        assert mod.floor_fallback_holdout._last_backend == "python_fallback_semantics"

    # 4. Unsupported syntax holdout (set comprehension) safely falls back to Python
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from hotloop import hotloop

        @hotloop
        def unsupported_set_holdout(xs: list[int]) -> int:
            return len({x for x in xs})

        assert unsupported_set_holdout([1, 2, 2, 3]) == 3
        assert unsupported_set_holdout._last_backend.startswith("python_fallback")
