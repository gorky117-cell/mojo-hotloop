# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.25 independent unfamiliar-function holdout corpus across strided buffers, Unicode segmentation, math, DP, and safety fallbacks."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


ALPHA25_UNFAMILIAR_SRC = """
import math
from hotloop import hotloop

@hotloop
def uf25_strided_ewma_corr(sig_a: list[float], sig_b: list[float], decay: float) -> float:
    acc: float = 0.0
    state: float = 0.0
    for x, y in zip(sig_a, sig_b, strict=True):
        state = state * decay + (x - y) * 0.5
        acc += abs(state) + math.tanh(x * 0.1)
    return acc

@hotloop
def uf25_reverse_mirrored_energy(vals: list[float]) -> float:
    total: float = 0.0
    for v in reversed(vals):
        total += math.expm1(min(v, 5.0)) - math.copysign(1.0, v)
    return total

@hotloop
def uf25_log_odds_range_sum(scores: list[float], priors: list[float]) -> float:
    return sum(math.log1p(scores[i]) + math.atan(priors[i]) for i in range(len(scores)))

@hotloop
def uf25_strided_i64_checksum(items: list[int]) -> int:
    h: int = 17
    for idx, v in enumerate(items):
        h += (idx + 1) * abs(v)
    return h

@hotloop
def uf25_segment_headers(doc: str, sep: str) -> list[str]:
    out: list[str] = []
    n: int = len(doc)
    start: int = 0
    for i in range(n):
        if doc[i] == sep:
            if i > start:
                out.append(doc[start:i])
            start = i + 1
    if n > start:
        out.append(doc[start:n])
    return out

@hotloop
def uf25_min_cost_steps(n: int, step_bias: int) -> int:
    dp: list[int] = [0] * (n + 1)
    for i in range(1, n + 1):
        best: int = dp[i - 1] + 3
        if i >= 2:
            c2: int = dp[i - 2] + 5 + step_bias
            if c2 < best:
                best = c2
        dp[i] = best
    return dp[n]

@hotloop
def uf25_log2_snr_db(signal: list[float], cutoff: float) -> float:
    return sum((10.0 * math.log10(x) + math.log2(x) for x in signal if x > cutoff), 0.0)

@hotloop
def uf25_neg_ceil_fallback(x: float) -> int:
    return math.ceil(x)
"""


@pytest.fixture(scope="module")
def unfam25_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha25_unfamiliar")
    src_p = td / "alpha25_unfam_mod.py"
    src_p.write_text(ALPHA25_UNFAMILIAR_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha25_unfam_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha25_unfam_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha25_unfamiliar_strided_math_dp_unicode(unfam25_mod):
    assert "_sptr_uf25_strided_ewma_corr" in unfam25_mod._mojo_src
    assert "_sptr_uf25_log_odds_range_sum" in unfam25_mod._mojo_src
    assert "_fl_ptr" in unfam25_mod._mojo_src

    base_a = np.linspace(0.5, 8.5, 41, dtype=np.float64)
    base_b = np.linspace(-2.0, 4.0, 41, dtype=np.float64)
    ro_a = base_a[::2]
    ro_b = base_b[::-2]
    ro_a.setflags(write=False)
    ro_b.setflags(write=False)

    # 1. Read-only positive + negative strided zip with math.tanh
    g1 = unfam25_mod.uf25_strided_ewma_corr(ro_a, ro_b, 0.85)
    e1 = unfam25_mod.uf25_strided_ewma_corr._original(ro_a, ro_b, 0.85)
    assert math.isclose(float(g1), float(e1), rel_tol=1e-12, abs_tol=1e-12)
    assert unfam25_mod.uf25_strided_ewma_corr._last_backend == "native"

    # Read-only memoryview over strided ndarray
    mv_a = memoryview(ro_a)
    g1_mv = unfam25_mod.uf25_strided_ewma_corr(mv_a, ro_b, 0.85)
    assert math.isclose(float(g1_mv), float(e1), rel_tol=1e-12, abs_tol=1e-12)
    assert unfam25_mod.uf25_strided_ewma_corr._last_backend == "native"

    # 2. Reverse mirrored energy on negative stride with expm1/copysign
    g2 = unfam25_mod.uf25_reverse_mirrored_energy(ro_b)
    e2 = unfam25_mod.uf25_reverse_mirrored_energy._original(ro_b)
    assert math.isclose(float(g2), float(e2), rel_tol=1e-12, abs_tol=1e-12)
    assert unfam25_mod.uf25_reverse_mirrored_energy._last_backend == "native"

    # 3. Log-odds range sum over strided ndarray (stdlib math.* returns Python float, so match exact type(e3))
    g3 = unfam25_mod.uf25_log_odds_range_sum(ro_a, ro_b)
    e3 = unfam25_mod.uf25_log_odds_range_sum._original(ro_a, ro_b)
    assert type(g3) is type(e3) and math.isclose(float(g3), float(e3), rel_tol=1e-12, abs_tol=1e-12)
    assert unfam25_mod.uf25_log_odds_range_sum._last_backend == "native"

    # 4. Strided int64 checksum + overflow fallback
    ibase = np.arange(-30, 30, dtype=np.int64)[::-3]
    ibase.setflags(write=False)
    assert unfam25_mod.uf25_strided_i64_checksum(ibase) == unfam25_mod.uf25_strided_i64_checksum._original(ibase)
    assert unfam25_mod.uf25_strided_i64_checksum._last_backend == "native"

    big_i = np.array([(1 << 61), 5, (1 << 61), 9, (1 << 61), 2, (1 << 61), 3], dtype=np.int64)[::2]
    big_i.setflags(write=False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert unfam25_mod.uf25_strided_i64_checksum(big_i) == unfam25_mod.uf25_strided_i64_checksum._original(big_i)
        assert unfam25_mod.uf25_strided_i64_checksum._last_backend == "python_fallback_overflow"

    # 5. Unicode segmentation with UCS-1 / UCS-2 / UCS-4 & identity
    for doc in ("alpha|beta|gamma|" * 30, "αβγ|δ|εζη|" * 30, "🚀|alpha|🧪|end|" * 30):
        g5 = unfam25_mod.uf25_segment_headers(doc, "|")
        e5 = unfam25_mod.uf25_segment_headers._original(doc, "|")
        assert g5 == e5
        assert unfam25_mod.uf25_segment_headers._last_backend == "native"
    whole = "no_separator_here_" * 20
    g_whole = unfam25_mod.uf25_segment_headers(whole, "|")
    assert len(g_whole) == 1 and g_whole[0] is whole and unfam25_mod.uf25_segment_headers._last_backend == "native"

    # 6. DP stack list & log10/log2 filtered genexpr with start
    assert unfam25_mod.uf25_min_cost_steps(25, 0) == unfam25_mod.uf25_min_cost_steps._original(25, 0)
    assert unfam25_mod.uf25_min_cost_steps._last_backend == "native"

    pos_sig = np.linspace(1.5, 25.0, 16, dtype=np.float64)
    g7 = unfam25_mod.uf25_log2_snr_db(pos_sig, 2.0)
    e7 = unfam25_mod.uf25_log2_snr_db._original(pos_sig, 2.0)
    assert type(g7) is type(e7) and math.isclose(float(g7), float(e7), rel_tol=1e-12, abs_tol=1e-12)
    assert unfam25_mod.uf25_log2_snr_db._last_backend == "native"
    miss7 = unfam25_mod.uf25_log2_snr_db(pos_sig, 1000.0)
    assert type(miss7) is float and miss7 == 0.0 and unfam25_mod.uf25_log2_snr_db._last_backend == "native"


def test_alpha25_unfamiliar_safety_fallbacks(unfam25_mod, tmp_path):
    base = np.linspace(1.0, 10.0, 20, dtype=np.float64)
    writable_strided = base[::2]
    bcast_ro = np.broadcast_to(base[:1], (10,))
    mat2d = np.ones((5, 2), dtype=np.float64)
    mat2d.setflags(write=False)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res_wr = unfam25_mod.uf25_reverse_mirrored_energy(writable_strided)
        assert math.isclose(float(res_wr), float(unfam25_mod.uf25_reverse_mirrored_energy._original(writable_strided)))
        assert unfam25_mod.uf25_reverse_mirrored_energy._last_backend == "native"
        for bad in (bcast_ro,):
            res = unfam25_mod.uf25_reverse_mirrored_energy(bad)
            assert math.isclose(float(res), float(unfam25_mod.uf25_reverse_mirrored_energy._original(bad)))
            assert unfam25_mod.uf25_reverse_mirrored_energy._last_backend == "python_fallback_incompatible_layout"
        with pytest.raises(ValueError):
            unfam25_mod.uf25_reverse_mirrored_energy(mat2d)
        assert unfam25_mod.uf25_reverse_mirrored_energy._last_backend == "python_fallback_incompatible_layout"

        assert unfam25_mod.uf25_neg_ceil_fallback(4.2) == 5
        assert unfam25_mod.uf25_neg_ceil_fallback._last_backend == "python_fallback_semantics"

    for idx, bad_src in enumerate([
        "from hotloop import hotloop\n@hotloop\ndef u_dict(d: dict[str, str], k: str) -> str:\n    return d[k]\n",  # Alpha.58 promoted read-only dict[str,int]
        "from hotloop import hotloop\n@hotloop\ndef u_setcomp_escape(xs: list[int]) -> set[int]:\n    return {x + 1 for x in xs}\n",
    ]):
        p = tmp_path / f"bad_unfam_{idx}.py"
        p.write_text(bad_src, encoding="utf-8")
        proc = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], capture_output=True, text=True)
        assert proc.returncode != 0 or "Python-only entries" in (proc.stdout + proc.stderr)
