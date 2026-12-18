"""Alpha.36 Phase F syntax coverage, 20 unfamiliar real-world holdouts, and negative controls."""

from __future__ import annotations

import importlib
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import hotloop as hl


def _load_built_module(tmp_path: Path, name: str, source: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(source, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    res = subprocess.run(
        [hotloop_bin, "build", str(mod_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"hotloop build failed:\n{res.stdout}\n{res.stderr}"
    sys.path.insert(0, str(tmp_path))
    try:
        if name in sys.modules:
            del sys.modules[name]
        return importlib.import_module(name)
    finally:
        if sys.path and sys.path[0] == str(tmp_path):
            sys.path.pop(0)


_ALPHA36_HOLDOUT_SRC = '''
import math
from hotloop import hotloop

# 1. int.bit_length() & int.bit_count() across positive, zero, negative
@hotloop(strict=True)
def h36_01_bit_entropy_sum(xs: list[int]) -> int:
    total: int = 0
    for x in xs:
        total += x.bit_length() * 17 + x.bit_count() * 31
    return total

# 2. bool.bit_length() / bit_count() (bool subclass of int)
@hotloop(strict=True)
def h36_02_bool_bit_ops(flags: list[bool]) -> int:
    total: int = 0
    for f in flags:
        total += f.bit_length() + f.bit_count()
    return total

# 3. str.isupper(), islower(), isdecimal(), isnumeric() ASCII predicates
@hotloop(strict=True)
def h36_03_classify_tokens(tokens: list[str]) -> list[int]:
    up_cnt: int = 0
    lo_cnt: int = 0
    dig_cnt: int = 0
    for tok in tokens:
        if tok.isupper():
            up_cnt += 1
        elif tok.islower():
            lo_cnt += 1
        elif tok.isdecimal() and tok.isnumeric():
            dig_cnt += 1
    return [up_cnt, lo_cnt, dig_cnt]

# 4. PEP 584 dict merge (|) and in-place merge (|=)
@hotloop(strict=True)
def h36_04_dict_merge_scores(keys_a: list[str], vals_a: list[int], keys_b: list[str], vals_b: list[int], probe: str) -> int:
    da: dict[str, int] = dict(zip(keys_a, vals_a))
    db: dict[str, int] = dict(zip(keys_b, vals_b))
    dc: dict[str, int] = da | db
    dc |= db
    dc |= dc
    return dc.get(probe, -1) + len(dc) * 10

# 5. Membership hoisting (Pass C1) inside log filtering + string search
@hotloop(strict=True)
def h36_05_allowlist_packet_filter(pkt_ids: list[int], deny_ids: list[int], payloads: list[int]) -> int:
    acc: int = 0
    n: int = len(pkt_ids)
    for i in range(n):
        if pkt_ids[i] not in deny_ids:
            acc += payloads[i]
    return acc

# 6. String token allowlist filter via Pass C1
@hotloop(strict=True)
def h36_06_stopword_score(words: list[str], stopwords: list[str]) -> int:
    score: int = 0
    for w in words:
        if w not in stopwords:
            score += len(w)
    return score

# 7. Contiguous ndarray ray projection energy (Phase D _hl_gather4_f64 stride==1)
@hotloop
def h36_07_contiguous_3d_energy(xs: list[float], ys: list[float], zs: list[float], ox: float, oy: float, oz: float) -> float:
    n: int = len(xs)
    total: float = 0.0
    for i in range(n):
        dx: float = xs[i] - ox
        dy: float = ys[i] - oy
        dz: float = zs[i] - oz
        total += dx * dx + dy * dy + dz * dz
    return total

# 8. Sliding window peak net-flow (Pass C2)
@hotloop(strict=True)
def h36_08_peak_sliding_throughput(bytes_per_ms: list[int], window_ms: int) -> int:
    n: int = len(bytes_per_ms)
    if window_ms <= 0 or window_ms > n:
        return 0
    best: int = -9223372036854775807
    for i in range(n - window_ms + 1):
        w_sum: int = 0
        for j in range(i, i + window_ms):
            w_sum += bytes_per_ms[j]
        if w_sum > best:
            best = w_sum
    return best

# 9. Sliding window form B with strided skip
@hotloop(strict=True)
def h36_09_anomaly_window_count(deltas: list[int], w: int, thresh: int) -> int:
    n: int = len(deltas)
    if w <= 0 or w > n:
        return 0
    hits: int = 0
    for i in range(n - w + 1):
        s: int = 0
        for k in range(w):
            s += deltas[i + k]
        if s >= thresh:
            hits += 1
    return hits

# 10. Loop-invariant len(str) + bitops histogram
@hotloop(strict=True)
def h36_10_frame_header_scan(frame: str, n_iter: int) -> int:
    tag: str = frame[:120] + "_hdr"
    acc: int = 0
    for i in range(n_iter):
        k: int = len(tag)
        acc += ((i + k).bit_count() & 15)
    return acc

# 11. Generalized Levenshtein fuzzy tag match (Myers 64-bit path preserved)
@hotloop(strict=True)
def h36_11_fuzzy_tag_index(target: str, tags: list[str], limit: int) -> int:
    best_i: int = -1
    best_d: int = limit + 1
    m: int = len(target)
    for ti in range(len(tags)):
        s: str = tags[ti]
        n: int = len(s)
        if abs(m - n) >= best_d:
            continue
        prev: list[int] = [j for j in range(n + 1)]
        curr: list[int] = [0 for _ in range(n + 1)]
        for i in range(1, m + 1):
            curr[0] = i
            row_min: int = curr[0]
            tc: str = target[i - 1]
            for j in range(1, n + 1):
                sub_c: int = 0 if tc == s[j - 1] else 1
                a: int = prev[j] + 1
                b: int = curr[j - 1] + 1
                c: int = prev[j - 1] + sub_c
                v: int = a if a < b else b
                if c < v:
                    v = c
                curr[j] = v
                if v < row_min:
                    row_min = v
            for k in range(n + 1):
                prev[k] = curr[k]
            if row_min >= best_d:
                break
        if prev[n] < best_d:
            best_d = prev[n]
            best_i = ti
    return best_i

# 12. CSV header & column normalization (strip/lower/split/isupper/dict)
@hotloop(strict=True)
def h36_12_normalize_flags(rows: list[str]) -> int:
    score: int = 0
    for row in rows:
        parts = row.strip().split(",")
        for p in parts:
            t = p.strip()
            if t.isupper():
                score += 3
            elif t.isdecimal():
                score += 1
    return score

# 13. Sliding prefix/slice materializer across mixed Unicode kinds
@hotloop(strict=True)
def h36_13_mixed_unicode_slices(text: str, win: int, step: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    i: int = 0
    while i < n:
        end: int = i + win
        if end > n:
            end = n
        out.append(text[i:end])
        i += step
    return out

# 14. Float64 SIMD conditional filter + hypot norm
@hotloop
def h36_14_norm_gate_sum(xs: list[float], ys: list[float], gate: float) -> float:
    n: int = len(xs)
    total: float = 0.0
    for i in range(n):
        h: float = math.hypot(xs[i], ys[i])
        if h > gate:
            total += h
    return total

# 15. Bitmask popcount hamming distance over int64 sequences
@hotloop(strict=True)
def h36_15_hamming_xor_sum(a: list[int], b: list[int]) -> int:
    n: int = len(a)
    if len(b) < n:
        n = len(b)
    dist: int = 0
    for i in range(n):
        dist += (a[i] ^ b[i]).bit_count()
    return dist

# 16. Set comprehension + sorted + membership check
@hotloop(strict=True)
def h36_16_unique_positive_in_range(nums: list[int], lo: int, hi: int) -> int:
    s = {x for x in nums if lo <= x <= hi}
    out = sorted(s)
    return out[0] * 1000 + out[-1] * 10 + len(out) if out else -1

# 17. Chained assignment + tuple swap fibonacci mod
@hotloop(strict=True)
def h36_17_fib_mod(n: int, mod: int) -> int:
    if n <= 0 or mod <= 1:
        return 0
    a = b = 1
    for _ in range(n - 1):
        a, b = b, (a + b) % mod
    return a

# 18. Non-strict negative control: INT64_MIN bit_length + fallback triggers cleanly on >64-bit
@hotloop
def h36_18_bit_length_extreme(x: int) -> int:
    return x.bit_length() * 100 + x.bit_count()

# 19. Non-strict negative control: non-ASCII str.isupper() falls back cleanly
@hotloop
def h36_19_nonascii_case_pred(s: str) -> bool:
    return s.isupper()

# 20. Integer dict merge + self-update (aliasing no-op) + distinct key override
@hotloop(strict=True)
def h36_20_int_dict_merge(k: int) -> int:
    d1: dict[int, int] = {1: 10, 2: 20}
    d2: dict[int, int] = {2: 99, 3: 30}
    d1 |= d1
    dm = d1 | d2
    return dm[k]
'''


def test_alpha36_unfamiliar_holdouts_and_negative_controls(tmp_path: Path):
    mod = _load_built_module(tmp_path, "a36_holdouts", _ALPHA36_HOLDOUT_SRC)

    # 1 & 2: bit_length / bit_count exact parity including 0 and INT64_MIN
    xs = [0, 1, -1, 7, -8, 1023, -1024, (1 << 62) - 1, -(1 << 63), (1 << 63) - 1]
    assert mod.h36_01_bit_entropy_sum(xs) == mod.h36_01_bit_entropy_sum.__wrapped__(xs)
    assert hl.inspect_dispatch(mod.h36_01_bit_entropy_sum)["last_backend"] == "native"
    bflags = [False, True, False, True, True]
    assert mod.h36_02_bool_bit_ops(bflags) == mod.h36_02_bool_bit_ops.__wrapped__(bflags)
    assert hl.inspect_dispatch(mod.h36_02_bool_bit_ops)["last_backend"] == "native"

    # 3: str predicates
    toks = ["", "ABC", "abc", "12345", "Abc", "A1B", "a1b", "   ", "XYZ_9", "xy9"]
    assert mod.h36_03_classify_tokens(toks) == mod.h36_03_classify_tokens.__wrapped__(toks)
    assert hl.inspect_dispatch(mod.h36_03_classify_tokens)["last_backend"] == "native"

    # 4: dict merge | and |=
    res_dm = mod.h36_04_dict_merge_scores(["k1", "k2"], [10, 20], ["k2", "k3"], [99, 30], "k2")
    assert res_dm == mod.h36_04_dict_merge_scores.__wrapped__(["k1", "k2"], [10, 20], ["k2", "k3"], [99, 30], "k2")
    assert hl.inspect_dispatch(mod.h36_04_dict_merge_scores)["last_backend"] == "native"

    # 5 & 6: Membership hoisting holdouts
    p_ids = list(range(100))
    d_ids = list(range(0, 100, 3))
    plds = [i * 5 for i in range(100)]
    assert mod.h36_05_allowlist_packet_filter(p_ids, d_ids, plds) == mod.h36_05_allowlist_packet_filter.__wrapped__(p_ids, d_ids, plds)
    assert hl.inspect_dispatch(mod.h36_05_allowlist_packet_filter)["last_backend"] == "native"

    words = ["alpha", "the", "beta", "and", "gamma"] * 10
    stops = [f"stop_{i}" for i in range(25)] + ["the", "and"]
    assert mod.h36_06_stopword_score(words, stops) == mod.h36_06_stopword_score.__wrapped__(words, stops)
    assert hl.inspect_dispatch(mod.h36_06_stopword_score)["last_backend"] == "native"

    # 7: Contiguous + strided ndarray 3D energy
    rng = np.random.default_rng(36)
    nxa = rng.normal(size=200)
    nya = rng.normal(size=200)
    nza = rng.normal(size=200)
    got7 = mod.h36_07_contiguous_3d_energy(nxa, nya, nza, 0.5, -0.25, 1.0)
    exp7 = mod.h36_07_contiguous_3d_energy.__wrapped__(nxa.tolist(), nya.tolist(), nza.tolist(), 0.5, -0.25, 1.0)
    assert math.isclose(got7, exp7, rel_tol=1e-12, abs_tol=1e-12)
    assert hl.inspect_dispatch(mod.h36_07_contiguous_3d_energy)["last_backend"] == "native"
    got7_s = mod.h36_07_contiguous_3d_energy(nxa[::2], nya[::2], nza[::2], 0.5, -0.25, 1.0)
    exp7_s = mod.h36_07_contiguous_3d_energy.__wrapped__(nxa[::2].tolist(), nya[::2].tolist(), nza[::2].tolist(), 0.5, -0.25, 1.0)
    assert math.isclose(got7_s, exp7_s, rel_tol=1e-12, abs_tol=1e-12)

    # 8 & 9: Sliding windows
    w_arr = [(i * 19) % 41 - 15 for i in range(200)]
    assert mod.h36_08_peak_sliding_throughput(w_arr, 25) == mod.h36_08_peak_sliding_throughput.__wrapped__(w_arr, 25)
    assert mod.h36_09_anomaly_window_count(w_arr, 15, 20) == mod.h36_09_anomaly_window_count.__wrapped__(w_arr, 15, 20)

    # 10 & 11 & 12: len LICM, fuzzy match, CSV normalize
    assert mod.h36_10_frame_header_scan("A" * 300, 100) == mod.h36_10_frame_header_scan.__wrapped__("A" * 300, 100)
    tags = ["hotloop", "compiler", "mojo_rt", "myers", "avx2"]
    assert mod.h36_11_fuzzy_tag_index("myrs", tags, 3) == 3
    rows = [" OK , 12 , bad ", "WARN, 99,ok ", " ERR , a1 "]
    assert mod.h36_12_normalize_flags(rows) == mod.h36_12_normalize_flags.__wrapped__(rows)

    # 13: mixed Unicode slicing (strict=True)
    mtxt = "\U0001f600" + "hello world " * 40 + "\u2603" * 30 + " end"
    assert mod.h36_13_mixed_unicode_slices(mtxt, 80, 60) == mod.h36_13_mixed_unicode_slices.__wrapped__(mtxt, 80, 60)
    assert hl.inspect_dispatch(mod.h36_13_mixed_unicode_slices)["last_backend"] == "native"

    # 14 & 15 & 16 & 17
    got14 = mod.h36_14_norm_gate_sum(nxa, nya, 1.0)
    exp14 = mod.h36_14_norm_gate_sum.__wrapped__(nxa.tolist(), nya.tolist(), 1.0)
    assert math.isclose(got14, exp14, rel_tol=1e-12, abs_tol=1e-12)
    assert mod.h36_15_hamming_xor_sum([3, 15, -1, 0], [1, 8, 0, -2]) == mod.h36_15_hamming_xor_sum.__wrapped__([3, 15, -1, 0], [1, 8, 0, -2])
    assert mod.h36_16_unique_positive_in_range([9, 1, 5, 1, -2, 7, 12], 1, 10) == 1 * 1000 + 9 * 10 + 4
    assert hl.inspect_dispatch(mod.h36_16_unique_positive_in_range)["last_backend"] == "native"
    assert mod.h36_17_fib_mod(50, 1_000_000_007) == mod.h36_17_fib_mod.__wrapped__(50, 1_000_000_007)

    # 18, 19, 20 Negative / fallback parity controls
    assert mod.h36_18_bit_length_extreme(-(1 << 63)) == 64 * 100 + 1
    assert mod.h36_18_bit_length_extreme(1 << 80) == (1 << 80).bit_length() * 100 + 1
    assert mod.h36_19_nonascii_case_pred("ABC") is True
    assert mod.h36_19_nonascii_case_pred("\u00c9\u00dc") is True
    assert mod.h36_19_nonascii_case_pred("\u00c9\u00fc") is False
    assert mod.h36_20_int_dict_merge(2) == 99
    assert mod.h36_20_int_dict_merge(1) == 10
    assert hl.inspect_dispatch(mod.h36_20_int_dict_merge)["last_backend"] == "native"

    # str predicate edge cases (empty / digits / mixed)
    assert mod.h36_19_nonascii_case_pred("") is False
    assert mod.h36_19_nonascii_case_pred("123") is False
    assert mod.h36_19_nonascii_case_pred("A1") is True
    assert mod.h36_19_nonascii_case_pred("a1") is False

    # Cross-type dict merge negative control: rejected at AST level & runtime fallback works
    from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
    cross_src = """
from hotloop import hotloop

@hotloop
def _cross_merge(k: str) -> float:
    d1: dict[str, int] = {"a": 1, "b": 2}
    d2: dict[str, float] = {"b": 2.5, "c": 3.5}
    dm = d1 | d2
    return float(dm[k])
"""
    with pytest.raises(ASTTranspileError, match="dict"):
        transpile_python_to_mojo(cross_src, "cross_neg")

    @hl.hotloop
    def _rt_cross_merge(k: str) -> float:
        d1: dict[str, int] = {"a": 1, "b": 2}
        d2: dict[str, float] = {"b": 2.5, "c": 3.5}
        dm = d1 | d2
        return float(dm[k])

    assert math.isclose(_rt_cross_merge("b"), 2.5)
    assert hl.inspect_dispatch(_rt_cross_merge)["last_backend"] != "native"


def test_alpha36_unfamiliar_non_avx2(tmp_path: Path):
    mod_file = tmp_path / "a36_noavx.py"
    mod_file.write_text(_ALPHA36_HOLDOUT_SRC, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, b.stderr
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check_py = (
        f"import sys, numpy as np; sys.path.insert(0, {str(tmp_path)!r}); "
        "import a36_noavx as m; "
        "assert m.h36_01_bit_entropy_sum([0, -8, 15]) == m.h36_01_bit_entropy_sum.__wrapped__([0, -8, 15]); "
        "assert m.h36_03_classify_tokens(['OK', 'hi', '42']) == [1, 1, 1]; "
        "assert m.h36_13_mixed_unicode_slices('\\U0001f600abc\\u2603def'*20, 15, 10) == m.h36_13_mixed_unicode_slices.__wrapped__('\\U0001f600abc\\u2603def'*20, 15, 10); "
        "arr = np.linspace(0.0, 3.0, 64); "
        "assert abs(m.h36_07_contiguous_3d_energy(arr, arr, arr, 1.0, 1.0, 1.0) - m.h36_07_contiguous_3d_energy.__wrapped__(arr.tolist(), arr.tolist(), arr.tolist(), 1.0, 1.0, 1.0)) < 1e-10; "
        "assert m.h36_18_bit_length_extreme(-(1 << 63)) == 6401; "
        "assert m.h36_19_nonascii_case_pred('\u00c9\u00dc') is True; "
        "assert m.h36_20_int_dict_merge(2) == 99"
    )
    run = subprocess.run([sys.executable, "-c", check_py], env=env, capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr
