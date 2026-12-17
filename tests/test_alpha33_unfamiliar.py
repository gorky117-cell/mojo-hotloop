# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.33 unfamiliar domain workloads (8 native + 2 intentional fallbacks) & non-AVX2 parity."""

from __future__ import annotations

import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

from hotloop.backends.mojo import MojoBackend


UNFAMILIAR_33_SRC = """
import math
from hotloop import hotloop

@hotloop
def kmer_gc_score_map(seq: str, k: int, gc_bonus: int) -> int:
    # Bioinformatics: dict.fromkeys + dict((k, v) for ...) + sorted(d.values())
    if k <= 0 or len(seq) < k:
        return 0
    bases = ["A", "C", "G", "T"]
    weights = dict.fromkeys(bases, 1)
    weights["G"] = gc_bonus
    weights["C"] = gc_bonus
    counts = dict((b, 0) for b in bases)
    for ch in seq:
        if ch in counts:
            counts[ch] += 1
    ranked = sorted(counts.values(), reverse=True)
    score = 0
    for b in counts:
        score += counts[b] * weights.get(b, 0)
    return score + ranked[0]

@hotloop
def sensor_drift_normalize(readings: list[float], scale: float, bias: float) -> float:
    # Telemetry: array loop + pre-reserved comprehension + min/max
    n = len(readings)
    if n == 0 or scale == 0.0:
        return 0.0
    adjusted = [(readings[i] - bias) / scale for i in range(n)]
    lo = min(adjusted)
    hi = max(adjusted)
    span = hi - lo
    return span + adjusted[-1]

@hotloop
def syslog_tail_field_offset(line: str, max_lookback: int) -> int:
    # Log parsing: backward Unicode delimiter SIMD scan on UCS-1/2/4 strings
    n = len(line)
    if n == 0:
        return -1
    lb = n - 1 - max_lookback
    if lb < -1:
        lb = -1
    pos = -1
    idx = n - 1
    while idx > lb:
        c = line[idx]
        if c == "|" or c == ";" or c == "\\t":
            pos = idx
            break
        idx -= 1
    return pos

@hotloop
def portfolio_risk_buckets(tickers: list[str], weights: list[float], floor_w: float) -> int:
    # Quant/finance: dict(zip) + filtered dict((k, v) for ...) + d.values() membership
    n = len(tickers)
    if n == 0 or len(weights) != n:
        return 0
    book = dict(zip(tickers, weights))
    active = dict((k, v) for k, v in zip(tickers, weights) if v >= floor_w)
    flags = len(active) * 10
    if 0.0 in book.values():
        flags += 1
    sv = sorted(active.values())
    if len(sv) > 0 and sv[-1] > 1.0:
        flags += 2
    return flags

@hotloop
def warehouse_bin_reconcile(bin_ids: list[int], expected: list[int], observed: list[int]) -> int:
    # Supply chain: zip listcomp pre-reserve + set ops + dict.fromkeys(ints)
    n = len(bin_ids)
    if len(expected) != n or len(observed) != n:
        return -1
    deltas = [observed[i] - expected[i] for i in range(n)]
    status = dict.fromkeys(bin_ids, 0)
    for b, d in zip(bin_ids, deltas):
        status[b] = status[b] + d
    mismatches = sum(1 for v in status.values() if v != 0)
    return mismatches

@hotloop
def acoustic_band_envelope(samples: list[float], freqs: list[float], cutoff: float) -> float:
    # Signal processing: conditional SIMD Float64 reduction + hypot math
    n = len(samples)
    if n == 0 or len(freqs) != n:
        return 0.0
    energy = 0.0
    for s, f in zip(samples, freqs):
        if f >= cutoff:
            energy += math.hypot(s, f * 0.01)
    return energy

@hotloop
def doc_window_signatures(text: str, win: int, stride: int) -> list[str]:
    # NLP windowing: overlapping UCS-1/2/4 slice materialization
    if win <= 0 or stride <= 0:
        return []
    out: list[str] = []
    n = len(text)
    pos = 0
    while pos < n:
        end = pos + win
        if end > n:
            end = n
        out.append(text[pos:end])
        if end == n:
            break
        pos += stride
    return out

@hotloop
def packet_header_digest(records: list[str], sep: str) -> str:
    # Network ETL: strip + rpartition + join
    out: list[str] = []
    for rec in records:
        head, mark, tail = rec.strip().rpartition(sep)
        if mark:
            out.append(f"{head.lower()}={tail}")
    return ";".join(sorted(out))
"""

UNFAMILIAR_33_NEG_SRC = """
from hotloop import hotloop

@hotloop
def neg_mixed_dict_fromkeys_order(items: list[str]) -> int:
    # Negative control: set iteration order + fromkeys must fall back cleanly
    uniq = {x.strip() for x in items}
    m = dict.fromkeys(uniq, 1)
    return len(m)

@hotloop
def neg_rounding_digits(vals: list[float], ndigits: int) -> float:
    # Negative control: 2-arg round() must fall back cleanly to Python
    total = 0.0
    for v in vals:
        total += round(v, ndigits)
    return total
"""


def test_alpha33_unfamiliar_workloads(tmp_path):
    p = tmp_path / "unfamiliar33.py"
    p.write_text(UNFAMILIAR_33_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag

    neg_dir = tmp_path / "neg_mod"
    neg_dir.mkdir(exist_ok=True)
    p_neg = neg_dir / "unfamiliar33_neg.py"
    p_neg.write_text(UNFAMILIAR_33_NEG_SRC, encoding="utf-8")

    sp = importlib.util.spec_from_file_location("unfamiliar33", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["unfamiliar33"] = m
    sp.loader.exec_module(m)

    sp_n = importlib.util.spec_from_file_location("unfamiliar33_neg", p_neg)
    m_neg = importlib.util.module_from_spec(sp_n)
    sys.modules["unfamiliar33_neg"] = m_neg
    sp_n.loader.exec_module(m_neg)
    try:
        native_fns = [
            m.kmer_gc_score_map,
            m.sensor_drift_normalize,
            m.syslog_tail_field_offset,
            m.portfolio_risk_buckets,
            m.warehouse_bin_reconcile,
            m.acoustic_band_envelope,
            m.doc_window_signatures,
            m.packet_header_digest,
        ]
        for fn in native_fns:
            fn._force_native = True

        samples_f = np.linspace(-2.5, 4.5, 128)
        freqs_f = np.linspace(10.0, 200.0, 128)

        assert m.kmer_gc_score_map("ACGTGGGCCCAT", 3, 5) == m.kmer_gc_score_map._original("ACGTGGGCCCAT", 3, 5)
        assert math.isclose(m.sensor_drift_normalize(samples_f, 2.5, 0.5), m.sensor_drift_normalize._original(samples_f, 2.5, 0.5), rel_tol=1e-12, abs_tol=1e-12)
        assert m.syslog_tail_field_offset("host|" + "x" * 70 + "\tmsg", 64) == m.syslog_tail_field_offset._original("host|" + "x" * 70 + "\tmsg", 64)
        assert m.portfolio_risk_buckets(["AAPL", "MSFT", "TSLA"], [0.4, 0.0, 1.2], 0.1) == m.portfolio_risk_buckets._original(["AAPL", "MSFT", "TSLA"], [0.4, 0.0, 1.2], 0.1)
        assert m.warehouse_bin_reconcile([101, 102, 101], [5, 10, 5], [5, 9, 6]) == m.warehouse_bin_reconcile._original([101, 102, 101], [5, 10, 5], [5, 9, 6])
        assert math.isclose(m.acoustic_band_envelope(samples_f, freqs_f, 50.0), m.acoustic_band_envelope._original(samples_f, freqs_f, 50.0), rel_tol=1e-12, abs_tol=1e-12)
        t_u4 = "🚀 data " * 15 + "ascii body " * 20
        assert m.doc_window_signatures(t_u4, 120, 80) == m.doc_window_signatures._original(t_u4, 120, 80)
        recs = ["  HDR:10  ", "META:20", "invalid"]
        assert m.packet_header_digest(recs, ":") == m.packet_header_digest._original(recs, ":")

        for fn in native_fns:
            assert fn._last_backend == "native", f"{fn.__name__} was {fn._last_backend}"
            fn._force_native = False

        # Verify intentional negative controls fall back safely
        assert m_neg.neg_mixed_dict_fromkeys_order([" a ", "a", "b"]) == 2
        assert m_neg.neg_mixed_dict_fromkeys_order._last_backend != "native"
        assert math.isclose(m_neg.neg_rounding_digits([1.234, 2.345], 2), 3.58, rel_tol=1e-12)
        assert m_neg.neg_rounding_digits._last_backend != "native"

        # Genuine HOTLOOP_NO_AVX2=1 subprocess parity across new Alpha.33 unfamiliar workloads
        sub = (
            f"import math, sys, numpy as np, hotloop._fast_dispatch as fd\n"
            f"sys.path.insert(0, {str(tmp_path)!r})\n"
            f"import unfamiliar33 as m\n"
            f"_, env_off, slots = fd.avx2_status()\n"
            f"assert env_off == 1 and slots == 0\n"
            f"for f in [m.kmer_gc_score_map, m.syslog_tail_field_offset, m.doc_window_signatures, m.acoustic_band_envelope]: f._force_native = True\n"
            f"assert m.kmer_gc_score_map('ACGTACGT', 2, 3) == m.kmer_gc_score_map._original('ACGTACGT', 2, 3)\n"
            f"assert m.syslog_tail_field_offset('क' * 40 + '|tail', 30) == m.syslog_tail_field_offset._original('क' * 40 + '|tail', 30)\n"
            f"t4 = '🚀 ' * 20 + 'pad ' * 30\n"
            f"assert m.doc_window_signatures(t4, 80, 50) == m.doc_window_signatures._original(t4, 80, 50)\n"
            f"xs = np.linspace(-2.0, 2.0, 32); fs = np.linspace(1.0, 100.0, 32)\n"
            f"assert math.isclose(m.acoustic_band_envelope(xs, fs, 20.0), m.acoustic_band_envelope._original(xs, fs, 20.0), rel_tol=1e-12)\n"
            f"assert m.kmer_gc_score_map._last_backend == 'native'\n"
            f"assert m.syslog_tail_field_offset._last_backend == 'native'\n"
            f"assert m.doc_window_signatures._last_backend == 'native'\n"
            f"assert m.acoustic_band_envelope._last_backend == 'native'\n"
        )
        env = os.environ.copy()
        env["HOTLOOP_NO_AVX2"] = "1"
        r = subprocess.run([sys.executable, "-c", sub], env=env, capture_output=True, text=True)
        assert r.returncode == 0, f"NO_AVX2 unfamiliar33 failed:\n{r.stdout}\n{r.stderr}"
    finally:
        sys.modules.pop("unfamiliar33", None)
        sys.modules.pop("unfamiliar33_neg", None)
