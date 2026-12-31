# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.30 Phase D automatic profitability cost-model and developer-diagnostic tests."""

from __future__ import annotations

import importlib.util
import sys
import warnings

import numpy as np
import pytest

from hotloop import HotloopFallbackWarning, HotloopNativeExecutionError, hotloop
from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
from hotloop.backends.mojo import MojoBackend


PROFIT_SRC = """
from hotloop import hotloop

@hotloop
def def_sparse_hist(keys: list[str], prune_lt: int) -> int:
    freq: dict[str, int] = {}
    for k in keys:
        freq[k] = freq.get(k, 0) + 1
    drops: list[str] = [k for k in freq.keys() if freq[k] < prune_lt]
    for dk in drops:
        del freq[dk]
    return len(freq) * 100 + sum(freq.values())

@hotloop
def def_kth_abs(vals: list[float], k: int) -> float:
    if k <= 0 or len(vals) == 0:
        return 0.0
    ordered = sorted(vals, key=abs, reverse=True)
    top = ordered[:k]
    return sum(abs(v) for v in top)

@hotloop
def def_slice_sum(xs: list[int], step: int) -> int:
    sub = xs[::step]
    return sum(sub)

@hotloop
def def_quantile_energy(vals: list[float], trim: int) -> float:
    ordered = sorted(vals)
    if len(ordered) <= 2 * trim or trim < 0:
        return 0.0
    mid = ordered[trim : len(ordered) - trim]
    mean: float = sum(mid) / float(len(mid))
    return sum((v - mean) * (v - mean) for v in mid)

@hotloop
def def_layout_vec(xs: list[float], ys: list[float]) -> float:
    tot: float = 0.0
    for x, y in zip(xs, ys, strict=True):
        tot += x * y
    return tot

@hotloop
def def_csv_extract(rows: list[str], tag: str) -> int:
    tot: int = 0
    for r in rows:
        rs = r.strip()
        if not rs or rs.startswith("#"):
            continue
        parts = rs.split(",")
        if len(parts) >= 3 and parts[0].strip() == tag:
            tot += int(parts[2].strip())
    return tot

@hotloop
def def_token_strip(lines: list[str], target: str) -> int:
    hits: int = 0
    for ln in lines:
        if ln.strip() == target:
            hits += 1
    return hits
"""


def test_alpha30_profitability_routing_and_diagnostics(tmp_path, monkeypatch):
    p = tmp_path / "profit30_mod.py"
    p.write_text(PROFIT_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag
    sp = importlib.util.spec_from_file_location("profit30_mod", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["profit30_mod"] = m
    sp.loader.exec_module(m)
    try:
        # 1. Small/medium list workloads with C-builtin dominance route to python_fallback_slower by default,
        # emit clear HotloopFallbackWarning, respect HOTLOOP_STRICT_PERF, and run natively when forced.
        keys = [f"k_{i % 15}" for i in range(180)]
        vals = [float(((i * 17) % 43) - 21) for i in range(120)]
        ints = list(range(240))

        with warnings.catch_warnings(record=True) as wrec:
            warnings.simplefilter("always")
            # Alpha.63: dict-grouping/hist threshold lowered to min_lst=8 (measured 1.70x at N=180: 10.835 vs 18.471 us).
            assert m.def_sparse_hist(keys, 10) == m.def_sparse_hist._original(keys, 10)
            assert m.def_sparse_hist._last_backend == "native"
            keys_small = [f"k_{i % 3}" for i in range(4)]
            assert m.def_sparse_hist(keys_small, 1) == m.def_sparse_hist._original(keys_small, 1)
            assert m.def_sparse_hist._last_backend == "python_fallback_slower"
            assert m.def_kth_abs(vals, 24) == pytest.approx(m.def_kth_abs._original(vals, 24))
            assert m.def_kth_abs._last_backend == "python_fallback_slower"
            assert m.def_slice_sum(ints, 3) == m.def_slice_sum._original(ints, 3)
            assert m.def_slice_sum._last_backend == "python_fallback_slower"
            msgs = [str(w.message) for w in wrec if issubclass(w.category, HotloopFallbackWarning)]
            assert any("force_native=True" in msg and "def_sparse_hist" in msg for msg in msgs)
            assert any("force_native=True" in msg and "def_kth_abs" in msg for msg in msgs)
            assert any("force_native=True" in msg and "def_slice_sum" in msg for msg in msgs)

        # Profitable multi-pass numeric sorted workload stays native by default
        qvals = [float((i * 19) % 53) for i in range(120)]
        assert m.def_quantile_energy(qvals, 12) == pytest.approx(m.def_quantile_energy._original(qvals, 12))
        assert m.def_quantile_energy._last_backend == "native"

        # Profitable multi-op list[str] parsing runs natively even on small inputs (>= 16)
        csv_rows = ["# h", "OK,a,10", "ERR,b,42", " ERR , c , -7 "] * 8
        assert len(csv_rows) == 32
        assert m.def_csv_extract(csv_rows, "ERR") == m.def_csv_extract._original(csv_rows, "ERR")
        assert m.def_csv_extract._last_backend == "native"

        # Simple list[str] parsing falls back cleanly below threshold (12 < 16) and runs native at 16/40 (>= 16)
        toks_12 = [" ERR ", "OK"] * 6
        toks_16 = [" ERR ", "OK"] * 8
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert m.def_token_strip(toks_12, "ERR") == 6
            assert m.def_token_strip._last_backend == "python_fallback_slower"
        assert m.def_token_strip(toks_16, "ERR") == 8
        assert m.def_token_strip._last_backend == "native"

        # Forced-native override still compiles & executes natively cleanly
        for fn, args in [(m.def_sparse_hist, (keys, 10)), (m.def_kth_abs, (vals, 24)), (m.def_slice_sum, (ints, 3))]:
            fn._force_native = True
            try:
                assert fn(*args) == fn._original(*args)
                assert fn._last_backend == "native"
            finally:
                fn._force_native = False

        # Strict-perf rejection
        monkeypatch.setenv("HOTLOOP_STRICT_PERF", "1")
        with pytest.raises(HotloopNativeExecutionError, match="Strict performance mode"):
            m.def_kth_abs(vals, 24)
        monkeypatch.delenv("HOTLOOP_STRICT_PERF", raising=False)

        # 2. Incompatible buffer layout diagnostic emits visible HotloopFallbackWarning and respects strict
        bcast = np.broadcast_to(np.array([1.0], dtype=np.float64), (16,))
        v_ok = np.arange(16, dtype=np.float64)
        with warnings.catch_warnings(record=True) as w_lay:
            warnings.simplefilter("always")
            got_b = m.def_layout_vec(bcast, v_ok)
            assert got_b == pytest.approx(m.def_layout_vec._original(bcast, v_ok))
            assert "python_fallback" in m.def_layout_vec._last_backend
            assert any(issubclass(w.category, HotloopFallbackWarning) for w in w_lay)

        with pytest.raises(HotloopNativeExecutionError):
            hotloop(strict=True)(m.def_layout_vec._original)(bcast, v_ok)

        # 3. Missing toolchain & unsupported syntax clear diagnostics
        b_missing = MojoBackend(mojo_bin="/nonexistent/mojo-missing-bin")
        ok_m, diag_m, _ = b_missing.build_ast(p)
        assert not ok_m and "mojo" in diag_m.lower()

        with pytest.raises(ASTTranspileError):
            transpile_python_to_mojo("from hotloop import hotloop\n@hotloop\ndef bad(x: int) -> int:\n    yield x\n", "bad")
    finally:
        sys.modules.pop("profit30_mod", None)
