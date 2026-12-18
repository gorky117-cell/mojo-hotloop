# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0

"""Alpha.34 16 unfamiliar real-world holdouts and 4 negative controls."""

import os
import subprocess
import sys
import warnings

import numpy as np
import pytest

from hotloop.backends.mojo import MojoBackend


HOLD_OUT_SRC = """
from hotloop import hotloop
import math

@hotloop(force_native=True)
def h01_fermat_screen(n: int, bases: list[int]) -> int:
    if n < 3:
        return 0
    hits: int = 0
    for a in bases:
        b = a % n
        if b > 1 and pow(b, n - 1, n) == 1:
            hits += 1
    return hits

@hotloop(force_native=True)
def h02_rolling_mod_poly(xs: list[int], base: int, mod: int) -> int:
    h: int = 0
    for i in range(len(xs)):
        h = (h * base + xs[i] + pow(base, i % 16, mod)) % mod
    return h

@hotloop(force_native=True)
def h03_log_route_window(lines: list[str]) -> int:
    score: int = 0
    for line in lines:
        if line[4:16].startswith(("ERR:", "WARN:")):
            score += 3
        if line[:12].endswith((".ok", "🚀")):
            score += 1
    return score

@hotloop(force_native=True)
def h04_window_copy_mix(xs: list[int], k: int) -> list[int]:
    base = list(range(len(xs)))
    scaled = list(v * k for v in base if v % 2 == 0)
    copied = list(xs)
    for i in range(len(scaled)):
        copied[i % len(copied)] += scaled[i]
    return copied

@hotloop(force_native=True)
def h05_kmer_dict_vals(xs: list[int]) -> int:
    d: dict[int, int] = {}
    for x in xs:
        k = x & 15
        d[k] = d.get(k, 0) + 1
    vals = list(d.values())
    ks = list(d.keys())
    return sum(vals) + sum(ks)

@hotloop(force_native=True)
def h06_ewma_signal(xs: list[float], alpha: float) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    s: float = xs[0]
    for i in range(1, n):
        s = alpha * xs[i] + (1.0 - alpha) * s
    return s

@hotloop(force_native=True)
def h07_url_prefix_classify(urls: list[str]) -> int:
    acc: int = 0
    for u in urls:
        if u.startswith(("https://", "http://")):
            if u[7:32].endswith("/v1"):
                acc += 2
            else:
                acc += 1
    return acc

@hotloop(force_native=True)
def h08_packet_checksum(words: list[int]) -> int:
    total: int = 0
    for w in words:
        q, r = divmod(w + 17, 251)
        total += pow(r + 3, 5, 65521) + (q & 255)
    return total

@hotloop(force_native=True)
def h09_sparse_overlap_chunks(text: str, sz: int, ov: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or sz <= 0:
        return out
    step: int = sz - ov
    if step <= 0:
        step = 1
    pos: int = 0
    while pos < n:
        end: int = pos + sz
        if end > n:
            end = n
        out.append(text[pos:end])
        if end == n:
            break
        pos += step
    return out

@hotloop(force_native=True)
def h10_strided_energy(xs: list[float], ys: list[float]) -> float:
    n: int = min(len(xs), len(ys))
    acc: float = 0.0
    for i in range(n):
        acc += xs[i] * ys[i] + math.fabs(xs[i] - ys[i])
    return acc

@hotloop(force_native=True)
def h11_freq_tiebreak(xs: list[int]) -> int:
    counts: dict[int, int] = {}
    for x in xs:
        counts[x] = counts.get(x, 0) + 1
    best_k: int = 0
    best_v: int = -1
    for k in list(counts.keys()):
        v = counts[k]
        if v > best_v or (v == best_v and k < best_k):
            best_v = v
            best_k = k
    return best_k

@hotloop(force_native=True)
def h12_mod_inv_fermat(vals: list[int], p: int) -> int:
    s: int = 0
    for v in vals:
        vm = v % p
        if vm != 0:
            s = (s + pow(vm, p - 2, p)) % p
    return s

@hotloop(force_native=True)
def h13_query_norm_count(lines: list[str]) -> int:
    cnt: int = 0
    for ln in lines:
        s = ln.strip()
        if s[:12].startswith("GET ") and s[4:].endswith("HTTP/2"):
            cnt += 1
    return cnt

@hotloop(force_native=True)
def h14_zero_crossings(sig: list[float]) -> int:
    n: int = len(sig)
    if n < 2:
        return 0
    z: int = 0
    for i in range(1, n):
        if (sig[i - 1] < 0.0 and sig[i] >= 0.0) or (sig[i - 1] >= 0.0 and sig[i] < 0.0):
            z += 1
    return z

@hotloop(force_native=True)
def h15_unique_tag_overlap(a: list[str], b: list[str]) -> int:
    sa = set(a)
    sb = set(b)
    return len(sa & sb) * 10 + len(sa | sb)

@hotloop(force_native=True)
def h16_keystream_mix(n: int, g: int, p: int) -> int:
    idxs = list(range(n))
    acc: int = 0
    for i in idxs:
        acc ^= pow(g, i, p)
    return acc
"""

NEG_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def neg1_pow_mod_zero(b: int, e: int, m: int) -> int:
    return pow(b, e, m)

@hotloop(force_native=True)
def neg3_pow_float_3arg(b: float, e: int, m: int) -> int:
    return pow(int(b), e, 1000)

@hotloop(force_native=True)
def neg4_bounded_sw_str(s: str) -> bool:
    return s.startswith("🚀", 1, 5)
"""

NEG_REJECT_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def neg2_list_set_order(xs: list[int]) -> list[int]:
    s = set(xs)
    return list(s)
"""


def _compile_tmp_mod(tmp_path, name: str, source: str):
    p = tmp_path / f"{name}.py"
    p.write_text(source, encoding="utf-8")
    ok, msg, _ = MojoBackend().build(str(p))
    assert ok, f"Build failed for {name}: {msg}"
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    if name in sys.modules:
        del sys.modules[name]
    return __import__(name)


def test_alpha34_16_unfamiliar_holdouts_and_non_avx2(tmp_path):
    mod = _compile_tmp_mod(tmp_path, "unfamiliar34_holdouts", HOLD_OUT_SRC)

    cases = [
        ("h01_fermat_screen", (101, [2, 3, 5, 7, 11, 101, 200])),
        ("h02_rolling_mod_poly", ([1, 5, 9, 13, 17, 25, 33], 257, 1000000007)),
        ("h03_log_route_window", (["[1] ERR: disk.ok", "[2] WARN:🚀   ", "INFO: clean.ok", "abcdERR: 🚀x"],)),
        ("h04_window_copy_mix", ([10, 20, 30, 40, 50], 3)),
        ("h05_kmer_dict_vals", ([1, 17, 2, 18, 31, 47, 5],)),
        ("h06_ewma_signal", (np.linspace(1.0, 50.0, 128, dtype=np.float64), 0.25)),
        ("h07_url_prefix_classify", (["https://a.co/v1", "http://x.org/v1", "ftp://none", "https://long/v2"],)),
        ("h08_packet_checksum", ([0, 10, 250, 999, 65535],)),
        ("h09_sparse_overlap_chunks", ("🚀" + ("retrieval augmented generation " * 250), 300, 60)),
        ("h10_strided_energy", (np.linspace(0.0, 10.0, 64, dtype=np.float64)[::2], np.linspace(1.0, 5.0, 64, dtype=np.float64)[::-2])),
        ("h11_freq_tiebreak", ([5, 2, 5, 2, 9, 1, 2, 5],)),
        ("h12_mod_inv_fermat", ([1, 2, 3, 4, 17, 0, -5], 101)),
        ("h13_query_norm_count", (["  GET /api HTTP/2  ", "POST / HTTP/2", "GET /old HTTP/1.1", "GET /a🚀b HTTP/2"],)),
        ("h14_zero_crossings", ([-1.5, 0.0, 2.0, -0.5, -1.0, 0.0, 3.0],)),
        ("h15_unique_tag_overlap", (["alpha", "beta", "gamma", "🚀"], ["beta", "🚀", "delta"])),
        ("h16_keystream_mix", (40, 5, 65521)),
    ]

    for fname, args in cases:
        fn = getattr(mod, fname)
        got = fn(*args)
        ref = fn._original(*args)
        if isinstance(ref, float):
            assert got == pytest.approx(ref), f"{fname}: {got} != {ref}"
        else:
            assert got == ref, f"{fname}: {got} != {ref}"
        assert fn._last_backend == "native", f"{fname} did not execute natively: {fn._last_backend}"

    # Also verify non-AVX2 execution across representative holdouts in subprocess
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    probe = f"""
import sys, numpy as np
sys.path.insert(0, {str(tmp_path)!r})
import unfamiliar34_holdouts as m
assert m.h09_sparse_overlap_chunks("🚀" + ("abc def " * 100), 120, 20) == m.h09_sparse_overlap_chunks._original("🚀" + ("abc def " * 100), 120, 20)
assert m.h09_sparse_overlap_chunks._last_backend == "native"
a = np.linspace(0.0, 10.0, 64, dtype=np.float64)[::2]
b = np.linspace(1.0, 5.0, 64, dtype=np.float64)[::-2]
assert abs(m.h10_strided_energy(a, b) - m.h10_strided_energy._original(a, b)) < 1e-9
assert m.h10_strided_energy._last_backend == "native"
assert m.h01_fermat_screen(101, [2, 3, 5]) == m.h01_fermat_screen._original(101, [2, 3, 5])
assert m.h01_fermat_screen._last_backend == "native"
print("NON_AVX2_HOLDOUT_OK")
"""
    res = subprocess.run([sys.executable, "-c", probe], env=env, capture_output=True, text=True, check=True)
    assert "NON_AVX2_HOLDOUT_OK" in res.stdout


def test_alpha34_4_negative_controls(tmp_path):
    mod = _compile_tmp_mod(tmp_path, "unfamiliar34_neg", NEG_SRC)

    with pytest.raises(ValueError):
        mod.neg1_pow_mod_zero(2, 3, 0)

    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        # 1. Negative exponent -> Python modular inverse fallback
        assert mod.neg1_pow_mod_zero(3, -1, 7) == pow(3, -1, 7)
        assert mod.neg1_pow_mod_zero._last_backend == "python_fallback_semantics"

        # 2. Unordered set list() cleanly rejected at AST transpilation
        rej_p = tmp_path / "unfamiliar34_neg_rej.py"
        rej_p.write_text(NEG_REJECT_SRC, encoding="utf-8")
        ok_rej, msg_rej, _ = MojoBackend().build(str(rej_p))
        assert not ok_rej and "Set iteration order" in msg_rej

        # 3. Lone surrogate / bounded policy falls back cleanly preserving exact Python boolean
        s_sur = "a\ud800b"
        assert mod.neg4_bounded_sw_str(s_sur) == mod.neg4_bounded_sw_str._original(s_sur)
        assert mod.neg4_bounded_sw_str._last_backend == "python_fallback_semantics"
        assert mod.neg4_bounded_sw_str("a🚀cd") is True
        assert mod.neg4_bounded_sw_str._last_backend == "python_fallback_semantics"
