# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.15 compiler generalization, rich f-string specs, builtins, and unseen holdouts."""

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

ALPHA15_SRC = """import math
from hotloop import hotloop

@hotloop
def format_int_matrix(n: int, ok: bool) -> str:
    return (
        f"{n:d}|{n:04x}|{n:#06X}|{n:08b}|{n:#o}|"
        f"{n:+05d}|{n:=+6d}|{n:^5d}|{n:_>6x}|"
        f"{hex(n)}|{bin(n)}|{oct(n)}|{ok:d}|{ok:>6}"
    )

@hotloop
def format_float_matrix(x: float) -> str:
    return f"{x:e}|{x:.2e}|{x:.4g}|{x:+.2f}|{x:08.2f}|{x:>8.2F}|{x:.2}"

@hotloop
def format_str_align(s: str) -> str:
    return f"[{s:<8}|{s:>8}|{s:^7}|{s:_>8}|{s:s}]"

@hotloop
def format_pad_direct_param(s: str) -> str:
    return f"{s:>5}"

@hotloop
def compute_round_and_divmod(x: float, a: int, b: int) -> list[int]:
    r: int = round(x)
    q, rem = divmod(a, b)
    t = divmod(a + 3, b)
    t0: int = t[0]
    t1: int = t[1]
    return [r, q, rem, t0, t1]

@hotloop
def round_int_identity(n: int) -> int:
    return round(n)

@hotloop
def dp_knapsack_repeat(n: int, step: int) -> int:
    dp: list[int] = [0] * (n + 1)
    weights: list[float] = (n + 1) * [1.5]
    flags: list[bool] = [False] * (n + 1)
    dp[0] = 1
    flags[0] = True
    for i in range(1, n + 1):
        dp[i] = dp[i - 1] + (step if i % 2 == 0 else 1)
        if i >= 2:
            weights[i] = weights[i - 1] + 0.25
    return dp[n] + round(weights[n]) + (1 if flags[0] else 0)

@hotloop
def list_repeat_str_param(s: str, n: int) -> list[str]:
    return [s] * n

@hotloop
def hex_telemetry_table(blob: str) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        s: str = raw.strip()
        if not s:
            continue
        cols: list[str] = s.split(",")
        if len(cols) < 3:
            continue
        code: int = int(cols[0].strip())
        val: float = float(cols[1].strip())
        tag: str = cols[2].strip().upper()
        q, rem = divmod(code, 16)
        out.append(f"{code:#06x}|{tag:<8}|{round(val):+04d}|{val:>8.2e}|q={q}:r={rem}")
    return out
"""

ALPHA15_FALLBACK_SRC = """from hotloop import hotloop

@hotloop
def round_2arg_fallback(x: float) -> float:
    return round(x, 2)

@hotloop
def divmod_float_fallback(a: float, b: float) -> float:
    q, r = divmod(a, b)
    return q + r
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


def test_alpha15_generalization_and_holdouts(tmp_path):
    mod = _build_and_load(tmp_path, "alpha15_gen_mod", ALPHA15_SRC)
    mojo_src = next(tmp_path.rglob("*.mojo")).read_text(encoding="utf-8")

    # Tree-shaken Alpha.15 helpers verified emitted
    assert "write_int_fmt" in mojo_src
    assert "write_float_fmt" in mojo_src
    assert "write_str_fmt" in mojo_src
    assert "_checked_round" in mojo_src
    assert "_checked_divmod" in mojo_src
    assert "_py_list_repeat" in mojo_src

    # 1. Integer format specs + hex/bin/oct + bool formatting
    for n in (0, 5, -5, 255, -1024, (1 << 40) + 7):
        for ok in (True, False):
            assert mod.format_int_matrix(n, ok) == mod.format_int_matrix._original(n, ok)
            assert mod.format_int_matrix._last_backend == "native"

    # 2. Float format specs (e/E/f/F/g, sign, 0-pad, width, special values)
    for x in (0.0, -0.0, 1.0, -3.14159, 1e-5, 12345.67, float("nan"), -float("nan"), float("inf"), -float("inf")):
        assert mod.format_float_matrix(x) == mod.format_float_matrix._original(x)
        assert mod.format_float_matrix._last_backend == "native"

    # 3. UTF-8 string format width & alignment
    for s in ("", "a", "ab", "hello", "🚀βγ", "exact_eight"):
        assert mod.format_str_align(s) == mod.format_str_align._original(s)
        assert mod.format_str_align._last_backend == "native"

    # Parameter identity preserved on >width formatting
    long_s = "hello world"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res_pad = mod.format_pad_direct_param(long_s)
    assert res_pad == long_s and res_pad is long_s

    # 4. round(x) and divmod(a, b) exact CPython parity & exception parity
    for x, a, b in [(-2.5, -7, 3), (-1.5, 7, -3), (0.5, 42, 5), (2.5, -42, -5), (1.49, 0, 7)]:
        assert mod.compute_round_and_divmod(x, a, b) == mod.compute_round_and_divmod._original(x, a, b)
        assert mod.compute_round_and_divmod._last_backend == "native"

    big_i = 1 << 70
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.round_int_identity(big_i) is big_i
        assert mod.round_int_identity(42) == 42
        assert mod.round_int_identity._last_backend == "native"

    for exc_args, exc_tp in [((float("nan"), 10, 3), ValueError), ((float("inf"), 10, 3), OverflowError), ((1.5, 10, 0), ZeroDivisionError)]:
        with pytest.raises(exc_tp):
            mod.compute_round_and_divmod(*exc_args)

    # 2-arg round() and float divmod() fall back cleanly
    fb_path = tmp_path / "alpha15_fb_mod.py"
    fb_path.write_text(ALPHA15_FALLBACK_SRC, encoding="utf-8")
    sys.modules.pop("alpha15_fb_mod", None)
    fb_spec = importlib.util.spec_from_file_location("alpha15_fb_mod", str(fb_path))
    assert fb_spec is not None and fb_spec.loader is not None
    fb_mod = importlib.util.module_from_spec(fb_spec)
    sys.modules["alpha15_fb_mod"] = fb_mod
    fb_spec.loader.exec_module(fb_mod)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert fb_mod.round_2arg_fallback(2.675) == fb_mod.round_2arg_fallback._original(2.675)
        assert "python_fallback" in fb_mod.round_2arg_fallback._last_backend
        assert fb_mod.divmod_float_fallback(7.5, 2.0) == 4.5
        assert "python_fallback" in fb_mod.divmod_float_fallback._last_backend

    # 5. List repetition [val] * n & n * [val]
    for n in (-2, 0, 1, 25):
        assert mod.dp_knapsack_repeat(max(0, n), 3) == mod.dp_knapsack_repeat._original(max(0, n), 3)
        assert mod.dp_knapsack_repeat._last_backend == "native"

    tok = "alpha_owned_token_xyz"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        rep_out = mod.list_repeat_str_param(tok, 3)
    assert rep_out == [tok, tok, tok]
    assert all(el is tok for el in rep_out)

    # 6. Unfamiliar holdout str -> list[str] size routing (<256 fallback vs >=256 native)
    short_blob = "12,3.5,ok\n"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.hex_telemetry_table(short_blob) == mod.hex_telemetry_table._original(short_blob)
        assert mod.hex_telemetry_table._last_backend == "python_fallback_slower"

    long_blob = "\n".join(f"{100 + i},{-12.345 + i * 0.5},svc_{i%5}" for i in range(40))
    assert mod.hex_telemetry_table(long_blob) == mod.hex_telemetry_table._original(long_blob)
    assert mod.hex_telemetry_table._last_backend == "native"
