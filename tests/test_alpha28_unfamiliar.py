# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.28 unfamiliar real-world Python corpus: 10 native kernels across SetComp, Dict, del, writable strided buffers + negative controls."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


UNFAMILIAR28_SRC = """
import math
from hotloop import hotloop

@hotloop(force_native=True)
def window_unique_pair_count(nums: list[int], lo: int, hi: int) -> int:
    seen = {x * 2 for x in nums if lo <= x <= hi}
    pairs = {x * 2: x for x in nums if lo <= x <= hi}
    return len(seen) * 10 + sum(pairs.values()) + (1 if (lo * 2 in seen) else 0)

@hotloop(force_native=True)
def sparse_histogram_prune(keys: list[str], prune_lt: int) -> int:
    freq: dict[str, int] = {}
    for k in keys:
        freq[k] = freq.get(k, 0) + 1
    drops: list[str] = [k for k in freq.keys() if freq[k] < prune_lt]
    for dk in drops:
        del freq[dk]
    return len(freq) * 100 + sum(freq.values())

@hotloop(force_native=True)
def mixed_severity_score(alerts: list[str]) -> float:
    weights = {"info": 1, "warn": 2.5, "crit": 10, "ok": 0}
    tot: float = 0.0
    for a in alerts:
        tot += weights.get(a.strip().lower(), 0.5)
    return tot

@hotloop
def writable_strided_energy_ema(xs: list[float], ys: list[float], alpha: float) -> float:
    n: int = min(len(xs), len(ys))
    ema: float = 0.0
    energy: float = 0.0
    for i in range(n):
        d: float = xs[i] - ys[i]
        energy += d * d
        ema = alpha * d + (1.0 - alpha) * ema
    return math.sqrt(energy) + ema

@hotloop(force_native=True)
def two_hop_unique_reach(edges_u: list[int], edges_v: list[int], src: int) -> int:
    hop1 = {v for u, v in zip(edges_u, edges_v, strict=True) if u == src}
    hop2 = {v for u, v in zip(edges_u, edges_v, strict=True) if u in hop1 and v != src}
    return len(hop1) * 100 + len(hop2)

@hotloop(force_native=True)
def unicode_token_filter_score(lines: list[str], allow: list[str]) -> int:
    allow_set = {a.strip().lower() for a in allow if len(a.strip()) > 0}
    matched: int = 0
    chars: int = 0
    for ln in lines:
        tok = ln.strip().lower()
        if tok in allow_set:
            matched += 1
            chars += len(tok)
    return matched * 1000 + chars

@hotloop(force_native=True)
def unicode_exact_token_match(lines: list[str], allow: list[str]) -> int:
    allow_set = {a.strip() for a in allow if len(a.strip()) > 0}
    matched: int = 0
    chars: int = 0
    for ln in lines:
        tok = ln.strip()
        if tok in allow_set:
            matched += 1
            chars += len(tok)
    return matched * 1000 + chars

@hotloop(strict=True)
def strict_strided_dot_norm(xs: list[float], ys: list[float]) -> float:
    acc: float = 0.0
    nx: float = 0.0
    for x, y in zip(xs, ys, strict=True):
        acc += x * y
        nx += x * x
    if nx <= 0.0:
        return 0.0
    return acc / math.sqrt(nx)

@hotloop(force_native=True)
def multi_stage_gate_stats(vals: list[float], gate: float) -> int:
    has_hi: bool = any(v > gate for v in vals)
    all_fin: bool = all(not math.isnan(v) for v in vals)
    pos_sum: float = sum(v for v in vals if v > 0.0)
    return (1000 if has_hi else 0) + (100 if all_fin else 0) + int(math.trunc(pos_sum))

@hotloop(force_native=True)
def local_quantile_prune_sum(xs: list[int]) -> int:
    vals = sorted(xs)
    if len(vals) >= 2:
        del vals[-1]
        del vals[0]
    return sum(vals)

@hotloop(force_native=True)
def slice_narrow_chunks(s: str, split_pos: int) -> list[str]:
    out: list[str] = []
    n: int = len(s)
    if split_pos > 0 and split_pos < n:
        out.append(s[0:split_pos])
        out.append(s[split_pos:n])
    elif n > 0:
        out.append(s[0:n])
    return out

@hotloop(force_native=True)
def char_anagram_l1_distance(a: str, b: str) -> int:
    ca: dict[str, int] = {}
    for ch in a:
        ca[ch] = ca.get(ch, 0) + 1
    for ch in b:
        ca[ch] = ca.get(ch, 0) - 1
    dist: int = 0
    for v in ca.values():
        dist += abs(v)
    return dist
"""

UNFAMILIAR28_NEG_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def neg_dictcomp_from_set(nums: list[int]) -> int:
    s = {x for x in nums}
    d = {x: x * 2 for x in s}
    return sum(d.values())

@hotloop(force_native=True)
def neg_escape_setcomp_return(xs: list[int]):
    return {x for x in xs if x > 0}
"""


@pytest.fixture(scope="module")
def unf28_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha28_unfamiliar")
    p = td / "unf28.py"
    p.write_text(UNFAMILIAR28_SRC, encoding="utf-8")
    p_neg = td / "unf28_neg.py"
    p_neg.write_text(UNFAMILIAR28_NEG_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("alpha28_unf_mod", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha28_unf_mod"] = mod
    spec.loader.exec_module(mod)

    spec_neg = importlib.util.spec_from_file_location("alpha28_unf_neg_mod", p_neg)
    mod_neg = importlib.util.module_from_spec(spec_neg)
    sys.modules["alpha28_unf_neg_mod"] = mod_neg
    spec_neg.loader.exec_module(mod_neg)
    mod._neg = mod_neg
    return mod


def test_alpha28_unfamiliar_native_and_fallbacks(unf28_mod):
    # 1. window_unique_pair_count
    assert unf28_mod.window_unique_pair_count([-5, 1, 2, 2, 3, 10], 0, 5) == unf28_mod.window_unique_pair_count._original([-5, 1, 2, 2, 3, 10], 0, 5)
    assert unf28_mod.window_unique_pair_count._last_backend == "native"

    # 2. sparse_histogram_prune
    tags = ["a", "b", "a", "c", "b", "a", "d"]
    assert unf28_mod.sparse_histogram_prune(tags, 2) == unf28_mod.sparse_histogram_prune._original(tags, 2)
    assert unf28_mod.sparse_histogram_prune._last_backend == "native"

    # 3. mixed_severity_score
    alerts = [" INFO ", "WARN", "crit", "unknown", "ok"]
    assert math.isclose(
        unf28_mod.mixed_severity_score(alerts),
        unf28_mod.mixed_severity_score._original(alerts),
        rel_tol=1e-13,
    )
    assert unf28_mod.mixed_severity_score._last_backend == "native"

    # 4. writable_strided_energy_ema
    raw = np.linspace(-5.0, 5.0, 64, dtype=np.float64)
    w1, w2 = raw[::2], raw[::-2]
    assert math.isclose(
        unf28_mod.writable_strided_energy_ema(w1, w2, 0.2),
        unf28_mod.writable_strided_energy_ema._original(w1, w2, 0.2),
        rel_tol=1e-12,
    )
    assert unf28_mod.writable_strided_energy_ema._last_backend == "native"

    # 5. two_hop_unique_reach
    eu = [1, 1, 2, 2, 3, 4]
    ev = [2, 3, 4, 1, 5, 5]
    assert unf28_mod.two_hop_unique_reach(eu, ev, 1) == unf28_mod.two_hop_unique_reach._original(eu, ev, 1)
    assert unf28_mod.two_hop_unique_reach._last_backend == "native"

    # 6. unicode_token_filter_score (ASCII .lower() native; non-ASCII .lower() safe fallback; non-ASCII strip SetComp native)
    lines = [" Alpha ", "cafe", "BETA", "noise"]
    allow = ["alpha", "CAFE"]
    assert unf28_mod.unicode_token_filter_score(lines, allow) == unf28_mod.unicode_token_filter_score._original(lines, allow)
    assert unf28_mod.unicode_token_filter_score._last_backend == "native"
    u_lines = ["  café ", "🚀  ", "BETA"]
    u_allow = ["café", "🚀"]
    assert unf28_mod.unicode_exact_token_match(u_lines, u_allow) == unf28_mod.unicode_exact_token_match._original(u_lines, u_allow)
    assert unf28_mod.unicode_exact_token_match._last_backend == "native"

    # 7. strict_strided_dot_norm
    assert math.isclose(
        unf28_mod.strict_strided_dot_norm(w1, w2),
        unf28_mod.strict_strided_dot_norm._original(w1, w2),
        rel_tol=1e-12,
    )
    assert unf28_mod.strict_strided_dot_norm._last_backend == "native"

    # 8. multi_stage_gate_stats
    vals = [1.5, -2.0, 3.25, 0.5]
    assert unf28_mod.multi_stage_gate_stats(vals, 2.0) == unf28_mod.multi_stage_gate_stats._original(vals, 2.0)
    assert unf28_mod.multi_stage_gate_stats._last_backend == "native"

    # 9. local_quantile_prune_sum
    nums = [10, 1, 5, 2, 8]
    assert unf28_mod.local_quantile_prune_sum(nums) == unf28_mod.local_quantile_prune_sum._original(nums)
    assert unf28_mod.local_quantile_prune_sum._last_backend == "native"

    # 10. char_anagram_l1_distance
    assert unf28_mod.char_anagram_l1_distance("listen", "silent") == 0
    assert unf28_mod.char_anagram_l1_distance("café🚀", "éfac🛰") == unf28_mod.char_anagram_l1_distance._original("café🚀", "éfac🛰")
    assert unf28_mod.char_anagram_l1_distance._last_backend == "native"

    # 11. AVX2 narrowing boundaries (u4->u1 ascii/latin1, u4->u2, u2->u1) vs Python + NO_AVX2 parity
    for boundary_len in (15, 16, 17, 31, 32, 33, 64, 65):
        u4_has_ascii = ("a" * boundary_len) + "🚀"
        u4_has_u1 = ("é" * boundary_len) + "🚀"
        u4_has_u2 = ("अ" * boundary_len) + "🚀"
        u2_has_ascii = ("x" * boundary_len) + "अ"
        u2_has_u1 = ("ñ" * boundary_len) + "अ"
        for src_s in (u4_has_ascii, u4_has_u1, u4_has_u2, u2_has_ascii, u2_has_u1):
            got_chunks = unf28_mod.slice_narrow_chunks(src_s, boundary_len)
            ref_chunks = unf28_mod.slice_narrow_chunks._original(src_s, boundary_len)
            assert got_chunks == ref_chunks
            assert unf28_mod.slice_narrow_chunks._last_backend == "native"
            assert [len(c) for c in got_chunks] == [len(c) for c in ref_chunks]
            assert sys.getsizeof(got_chunks[0]) == sys.getsizeof(ref_chunks[0])

    # Negative controls: order-sensitive dict-from-set & escaping SetComp return fall back cleanly
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert unf28_mod._neg.neg_escape_setcomp_return([1, -1, 2]) == {1, 2}
        assert unf28_mod._neg.neg_escape_setcomp_return._last_backend.startswith("python_fallback")
        assert unf28_mod._neg.neg_dictcomp_from_set([1, 2, 2, 3]) == 12
        assert unf28_mod._neg.neg_dictcomp_from_set._last_backend.startswith("python_fallback")

    # 12. Phase A5 non-repeating permutation boundaries across u4->u1/u2 and u2->u1
    for n_nr in (0, 1, 15, 16, 17, 31, 32, 33, 64, 65, 97):
        s_u4_asc = "".join(chr(32 + (i % 95)) for i in range(n_nr)) + "\U00010ffff"
        s_u4_l1 = "".join(chr(0x80 + (i % 128)) for i in range(n_nr)) + "\U0001f680"
        s_u4_u2 = "".join(chr(0x100 + ((i * 131) % 0xD000)) for i in range(n_nr)) + "\U0001f680"
        s_u2_u1 = "".join(chr(0x80 + (i % 128)) for i in range(n_nr)) + "\uffff"
        s_u4_nul = ("\x00a" * ((n_nr + 1) // 2))[:n_nr] + "\U0001f680"
        for src_nr in (s_u4_asc, s_u4_l1, s_u4_u2, s_u2_u1, s_u4_nul):
            got_nr = unf28_mod.slice_narrow_chunks(src_nr, n_nr)
            ref_nr = unf28_mod.slice_narrow_chunks._original(src_nr, n_nr)
            assert got_nr == ref_nr
            assert unf28_mod.slice_narrow_chunks._last_backend == "native"
            assert sys.getsizeof(got_nr[0]) == sys.getsizeof(ref_nr[0])
