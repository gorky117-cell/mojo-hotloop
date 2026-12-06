"""Alpha.17 tests for DP optimizations, stack-promoted lists, holdouts, and 14 real-world pipelines."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


GEN_SRC = """
import math
from hotloop import hotloop

# --- Cycle 2 DP & small stack-list optimizations ---

@hotloop
def dp_knapsack_repeat(n: int, step: int) -> int:
    dp = [0] * (n + 1)
    weights = (n + 1) * [1.5]
    flags = [False] * (n + 1)
    dp[0] = 1
    flags[0] = True
    for i in range(1, n + 1):
        dp[i] = dp[i - 1] + (step if i % 2 == 0 else 1)
        if i >= 2:
            weights[i] = weights[i - 1] + 0.25
    return dp[n] + round(weights[n]) + (1 if flags[0] else 0)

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
def coin_knapsack(cap: int) -> int:
    dp = [0] * (cap + 1)
    weights = [2, 3, 5, 7]
    values = [3, 5, 9, 13]
    for i in range(1, cap + 1):
        best = dp[i]
        for j in range(len(weights)):
            w = weights[j]
            v = values[j]
            if w <= i:
                cand = dp[i - w] + v
                if cand > best:
                    best = cand
        dp[i] = best
    return dp[cap]

@hotloop
def stack_augassign_boundary(n: int) -> int:
    acc = [1] * n
    for i in range(n):
        acc[i] += i * 2 + 1
    return acc[0] + acc[-1] + len(acc)

# --- 14 Real-World Pipelines ---

@hotloop
def rw_01_telemetry_summary(blob: str) -> list[int]:
    warn_cnt: int = 0
    crit_cnt: int = 0
    weighted: int = 0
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
        if not cols[3].strip().isdigit():
            continue
        cnt: int = int(cols[3].strip())
        val: float = float(cols[2].strip())
        _ = hosts.setdefault(host, 0)
        hosts[host] = hosts[host] + cnt
        if sev == "warn":
            warn_cnt += 1
        elif sev == "crit":
            crit_cnt += 1
        w: int = round(val * 10.0) + cnt
        weighted += w
        scores.append(w)
    ordered: list[int] = sorted(scores)
    p90: int = ordered[(len(ordered) * 9) // 10] if len(ordered) > 0 else 0
    return [warn_cnt, crit_cnt, weighted, len(hosts), p90]

@hotloop
def rw_02_signal_ema(signal: list[float], decay: float) -> float:
    n: int = len(signal)
    if n == 0:
        return 0.0
    state: float = signal[0]
    weight: float = 1.0 - decay
    for i in range(1, n):
        state = state * decay + signal[i] * weight
    return state

@hotloop
def rw_03_rolling_vwap(prices: list[float], vols: list[float]) -> float:
    num: float = 0.0
    den: float = 0.0
    for p, v in zip(prices, vols):
        num += p * v
        den += v
    return num / den if den > 0.0 else 0.0

@hotloop
def rw_04_kalman_1d(obs: list[float], q: float, r: float) -> float:
    if len(obs) == 0:
        return 0.0
    x: float = obs[0]
    p: float = 1.0
    for i in range(1, len(obs)):
        p = p + q
        k: float = p / (p + r)
        x = x + k * (obs[i] - x)
        p = (1.0 - k) * p
    return x

@hotloop
def rw_05_rle_compress(s: str) -> str:
    n: int = len(s)
    if n == 0:
        return ""
    out: str = ""
    run: int = 1
    for i in range(1, n):
        if s[i] == s[i - 1]:
            run += 1
        else:
            out += s[i - 1] + str(run)
            run = 1
    out += s[n - 1] + str(run)
    return out

@hotloop
def rw_06_dna_gc_count(seq: str) -> int:
    gc: int = 0
    for ch in seq:
        if ch == "G" or ch == "C" or ch == "g" or ch == "c":
            gc += 1
    return gc

@hotloop
def rw_07_csv_numeric_sum(blob: str) -> float:
    total: float = 0.0
    for row in blob.splitlines():
        s: str = row.strip()
        if not s or s.startswith("#"):
            continue
        cols = s.split(",")
        if len(cols) >= 2:
            total += float(cols[1].strip())
    return total

@hotloop
def rw_08_quantile_bins(vals: list[float], lo: float, step: float, nbuckets: int) -> list[int]:
    counts = [0] * nbuckets
    for x in vals:
        idx = int((x - lo) / step)
        if idx < 0:
            idx = 0
        elif idx >= nbuckets:
            idx = nbuckets - 1
        counts[idx] += 1
    return counts

@hotloop
def rw_09_orderbook_imbalance(bids: list[float], asks: list[float]) -> float:
    tb: float = sum(bids)
    ta: float = sum(asks)
    denom: float = tb + ta
    return (tb - ta) / denom if denom > 0.0 else 0.0

@hotloop
def rw_10_grid_quantize_sum(xs: list[float], ys: list[float], cell: float) -> int:
    acc: int = 0
    for x, y in zip(xs, ys):
        gx: int = round(x / cell)
        gy: int = round(y / cell)
        acc += (gx * 31 + gy)
    return acc

@hotloop
def rw_11_log_level_counts(blob: str) -> list[int]:
    info_c: int = 0
    warn_c: int = 0
    err_c: int = 0
    for line in blob.splitlines():
        s: str = line.strip()
        if s.startswith("INFO:"):
            info_c += 1
        elif s.startswith("WARN:"):
            warn_c += 1
        elif s.startswith("ERROR:"):
            err_c += 1
    return [info_c, warn_c, err_c]

@hotloop
def rw_12_ring_buffer_max(vals: list[int], win: int) -> int:
    n: int = len(vals)
    if n == 0 or win <= 0:
        return 0
    buf = [0] * win
    cur: int = 0
    best: int = -1000000000
    for i in range(n):
        slot: int = i % win
        v: int = vals[i]
        cur = cur + v - buf[slot]
        buf[slot] = v
        if i + 1 >= win and cur > best:
            best = cur
    return best

@hotloop
def rw_13_hex_checksum_lines(blob: str) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        s: str = raw.strip()
        if not s:
            continue
        cols = s.split(",")
        if len(cols) < 2:
            continue
        code: int = int(cols[0].strip())
        tag: str = cols[1].strip().upper()
        q, rem = divmod(code, 16)
        out.append(f"{code:#06x}|{tag:<6}|q={q}:r={rem}")
    return out

@hotloop
def rw_14_pairwise_l1_dist(a: list[float], b: list[float]) -> float:
    acc: float = 0.0
    for x, y in zip(a, b):
        acc += abs(x - y)
    return acc
"""


@pytest.fixture(scope="module")
def gen_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha17_gen")
    src_p = td / "alpha17_gen_mod.py"
    src_p.write_text(GEN_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha17_gen_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha17_gen_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha17_dp_and_stack_promotions(gen_mod):
    dp_body = gen_mod._mojo_src.split("def _native_dp_knapsack_repeat(")[1].split("def _native_")[0]
    assert "_native_dp_knapsack_repeat_slow" in gen_mod._mojo_src
    assert "_fl_get(" in dp_body
    # Integer recurrence line must elide _checked_add
    dp_add_lines = [ln for ln in dp_body.splitlines() if "_fl_v_3" in ln or "(i - 1)" in ln]
    assert dp_add_lines and not any("_checked_add" in ln for ln in dp_add_lines if "(i - 1)" in ln and "step" in ln)

    tri_body = gen_mod._mojo_src.split("def _native_tridiagonal_dp_recurrence(")[1].split("def _pywrap_")[0]
    assert "stack_allocation[128," in tri_body
    assert "_checked_add" in tri_body

    for n, step in [(0, 5), (1, 5), (10, -3), (80, 7), (126, 3), (127, 3), (128, 3), (1000, 7)]:
        assert gen_mod.dp_knapsack_repeat(n, step) == gen_mod.dp_knapsack_repeat._original(n, step)
        assert gen_mod.dp_knapsack_repeat._last_backend == "native"

    for n in (0, 1, 2, 10, 80, 86):
        assert gen_mod.tridiagonal_dp_recurrence(n, 0.5) == gen_mod.tridiagonal_dp_recurrence._original(n, 0.5)
        assert gen_mod.tridiagonal_dp_recurrence._last_backend == "native"

    for cap in (0, 1, 7, 50, 127, 500):
        assert gen_mod.coin_knapsack(cap) == gen_mod.coin_knapsack._original(cap)
        assert gen_mod.coin_knapsack._last_backend == "native"

    for sz in (1, 10, 127, 128, 129, 256):
        assert gen_mod.stack_augassign_boundary(sz) == gen_mod.stack_augassign_boundary._original(sz)
        assert gen_mod.stack_augassign_boundary._last_backend == "native"


def test_alpha17_fourteen_realworld_pipelines(gen_mod):
    tel_blob = "#hdr\ninfo,h1,12.5,3\nwarn;h2;8.0;2\ncrit,h1,4.25,5\nbad,row\nwarn,h3,9.0,badcnt\n"
    assert gen_mod.rw_01_telemetry_summary(tel_blob) == gen_mod.rw_01_telemetry_summary._original(tel_blob)
    assert gen_mod.rw_01_telemetry_summary._last_backend == "native"

    sig = np.linspace(1.0, 25.0, 64, dtype=np.float64)
    vols = np.linspace(10.0, 50.0, 64, dtype=np.float64)
    assert math.isclose(gen_mod.rw_02_signal_ema(sig, 0.85), gen_mod.rw_02_signal_ema._original(sig, 0.85))
    assert gen_mod.rw_02_signal_ema._last_backend == "native"

    assert math.isclose(gen_mod.rw_03_rolling_vwap(sig, vols), gen_mod.rw_03_rolling_vwap._original(sig, vols))
    assert gen_mod.rw_03_rolling_vwap._last_backend == "native"

    assert math.isclose(gen_mod.rw_04_kalman_1d(sig, 0.05, 0.5), gen_mod.rw_04_kalman_1d._original(sig, 0.05, 0.5))
    assert gen_mod.rw_04_kalman_1d._last_backend == "native"

    rle_in = "aaabbbbbccaadddddd"
    assert gen_mod.rw_05_rle_compress(rle_in) == gen_mod.rw_05_rle_compress._original(rle_in)
    assert gen_mod.rw_05_rle_compress._last_backend == "native"

    dna = "ACGTgcTAgcNNAT" * 5
    assert gen_mod.rw_06_dna_gc_count(dna) == gen_mod.rw_06_dna_gc_count._original(dna)
    assert gen_mod.rw_06_dna_gc_count._last_backend == "native"

    csv_b = "# comment\na,1.25,x\nb,2.75,y\nc,0.5\n"
    assert math.isclose(gen_mod.rw_07_csv_numeric_sum(csv_b), gen_mod.rw_07_csv_numeric_sum._original(csv_b))
    assert gen_mod.rw_07_csv_numeric_sum._last_backend == "native"

    q_vals = [float(i) * 0.5 for i in range(60)]
    assert gen_mod.rw_08_quantile_bins(q_vals, 0.0, 5.0, 6) == gen_mod.rw_08_quantile_bins._original(q_vals, 0.0, 5.0, 6)
    assert gen_mod.rw_08_quantile_bins._last_backend == "native"

    assert math.isclose(gen_mod.rw_09_orderbook_imbalance(vols, sig), gen_mod.rw_09_orderbook_imbalance._original(vols, sig))
    assert gen_mod.rw_09_orderbook_imbalance._last_backend == "native"

    assert gen_mod.rw_10_grid_quantize_sum(sig, vols, 2.5) == gen_mod.rw_10_grid_quantize_sum._original(sig, vols, 2.5)
    assert gen_mod.rw_10_grid_quantize_sum._last_backend == "native"

    logs = "INFO: ok\nWARN: disk 80%\nERROR: timeout\nWARN: retry\n"
    assert gen_mod.rw_11_log_level_counts(logs) == gen_mod.rw_11_log_level_counts._original(logs)
    assert gen_mod.rw_11_log_level_counts._last_backend == "native"

    rb_in = [3, -1, 4, 1, 5, 9, -2, 6, 5, 3] * 4
    assert gen_mod.rw_12_ring_buffer_max(rb_in, 4) == gen_mod.rw_12_ring_buffer_max._original(rb_in, 4)
    assert gen_mod.rw_12_ring_buffer_max._last_backend == "native"

    hex_b = "255,alpha\n16,beta\n" * 20
    assert gen_mod.rw_13_hex_checksum_lines(hex_b) == gen_mod.rw_13_hex_checksum_lines._original(hex_b)
    assert gen_mod.rw_13_hex_checksum_lines._last_backend == "native"

    assert math.isclose(gen_mod.rw_14_pairwise_l1_dist(sig, vols), gen_mod.rw_14_pairwise_l1_dist._original(sig, vols))
    assert gen_mod.rw_14_pairwise_l1_dist._last_backend == "native"
