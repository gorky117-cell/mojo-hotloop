# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.16 compiler generalization, fixed-list DP bounds, StrView split pipelines, and NumPy pointer origin."""

from __future__ import annotations

import array
import importlib.util
import math
from pathlib import Path
import sys
import warnings

import numpy as np
import pytest

from hotloop.backends.mojo import MojoBackend


ALPHA16_GENERAL_SRC = """from hotloop import hotloop

@hotloop
def telemetry_window_summary(blob: str) -> list[int]:
    warn_cnt: int = 0
    crit_cnt: int = 0
    weighted_sum: int = 0
    hosts: dict[str, int] = {}
    scores: list[int] = []
    for raw in blob.splitlines():
        line: str = raw.strip()
        if not line or line.startswith("#"):
            continue
        cols: list[str] = line.replace(";", ",").split(",")
        if len(cols) < 4:
            continue
        sev: str = cols[0].strip().lower()
        host: str = cols[1].strip()
        val_tok: str = cols[2].strip()
        if not cols[3].strip().isdigit():
            continue
        cnt: int = int(cols[3].strip())
        val: float = float(val_tok)
        _ = hosts.setdefault(host, 0)
        hosts[host] = hosts[host] + cnt
        if sev == "warn":
            warn_cnt += 1
        elif sev == "crit":
            crit_cnt += 1
        w: int = round(val * 10.0) + cnt
        weighted_sum += w
        scores.append(w)
    ordered: list[int] = sorted(scores)
    p90: int = ordered[(len(ordered) * 9) // 10] if len(ordered) > 0 else 0
    return [warn_cnt, crit_cnt, weighted_sum, len(hosts), p90]

@hotloop
def tridiagonal_dp_recurrence(n: int, alpha: float) -> int:
    dp: list[int] = [0] * (n + 2)
    scale: list[float] = (n + 2) * [1.0]
    flags: list[bool] = [False] * (n + 2)
    dp[0] = 1
    dp[1] = 2
    flags[0] = True
    for i in range(2, n + 2):
        dp[i] = dp[i - 1] + dp[i - 2] + (1 if (i % 3 == 0) else 2)
        scale[i] = scale[i - 1] * alpha + 0.5
    return dp[n + 1] + round(scale[n + 1]) + (1 if flags[0] else 0)

@hotloop
def signal_ema_origin(signal: list[float], decay: float) -> float:
    n: int = len(signal)
    if n == 0:
        return 0.0
    state: float = signal[0]
    weight: float = 1.0 - decay
    for i in range(1, n):
        state = state * decay + signal[i] * weight
    return state
"""


def _compile_and_load(tmp_path: Path, name: str, source: str):
    path = tmp_path / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(path)
    assert ok, diag
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha16_general_holdouts_and_numpy_origin(tmp_path: Path):
    mod = _compile_and_load(tmp_path, "a16_gen_mod", ALPHA16_GENERAL_SRC)
    try:
        # 1. StrView split list + lower() case-fold + float(StrView)
        blob = "\n".join(
            [
                " WARN ; srv-a ; 12.25 ; 3 \r",
                "# skip",
                " CRIT , srv-b , 99.5 , 7 ",
                " ok ; srv-a ; 1.0 ; bad_cnt ",
                " crIt ; srv-c ; 0.75 ; 2 ",
            ]
            * 30
        )
        assert mod.telemetry_window_summary(blob) == mod.telemetry_window_summary._original(blob)
        assert mod.telemetry_window_summary._last_backend == "native"

        # Non-ASCII sharp-s lower/upper case-fold edge falls back cleanly
        non_ascii = " ß ; srv-x ; 1.5 ; 4\n warn ; srv-y ; 2.0 ; 1"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.telemetry_window_summary(non_ascii) == mod.telemetry_window_summary._original(non_ascii)
            assert "python_fallback" in mod.telemetry_window_summary._last_backend

        # 2. Fixed-length list repeat DP recurrence (backward i - 2 & bounds checks)
        for n in (0, 1, 2, 12, 40):
            assert mod.tridiagonal_dp_recurrence(n, 0.5) == mod.tridiagonal_dp_recurrence._original(n, 0.5)
            assert mod.tridiagonal_dp_recurrence._last_backend == "native"

        # Negative n causes len(dp) == 0 -> dp[0] = 1 must still raise IndexError identically
        with pytest.raises(IndexError):
            mod.tridiagonal_dp_recurrence(-3, 0.5)

        # 3. Scalar-origin NumPy zero-copy pointer kernel (signal_ema_origin)
        arr_large = np.ascontiguousarray(np.linspace(-10.0, 10.0, 200), dtype=np.float64)
        got_np = mod.signal_ema_origin(arr_large, 0.9)
        ref_np = mod.signal_ema_origin._original(arr_large, 0.9)
        assert math.isclose(got_np, ref_np, rel_tol=1e-12, abs_tol=1e-12)
        assert mod.signal_ema_origin._last_backend == "native"

        # Single-element list[float] preserves exact object identity (forced native vs boxed path)
        x0 = 42.125 + 0.0
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got_list_1 = mod.signal_ema_origin([x0], 0.8)
        assert got_list_1 is x0

        # array.array('d') zero-copy buffer works cleanly under force/large size
        arr_py = array.array("d", [float(i) * 0.5 for i in range(100)])
        got_arr = mod.signal_ema_origin(arr_py, 0.85)
        ref_arr = mod.signal_ema_origin._original(arr_py, 0.85)
        assert math.isclose(got_arr, ref_arr, rel_tol=1e-12, abs_tol=1e-12)
        assert mod.signal_ema_origin._last_backend == "native"
    finally:
        sys.modules.pop("a16_gen_mod", None)
