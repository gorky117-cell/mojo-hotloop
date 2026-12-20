"""Alpha.38 Phase H: 16 diverse unfamiliar-function holdouts spanning combinatorics,
arithmetic series (Pass C6), log/text scanning (Pass C7), finance, signal/NumPy,
genomics, ACL filtering, geometry, sliding windows, Unicode, and safe fallbacks.
"""
import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import hotloop as hl

_ALPHA38_HOLDOUT_SRC = '''
import math
from hotloop import hotloop

@hotloop
def h38_01_lottery_odds_sum(n: int, k: int) -> int:
    return math.comb(n, k) + math.comb(n - 1, k - 1)

@hotloop
def h38_02_route_permutations(stops: int, max_legs: int) -> int:
    total: int = 0
    for leg in range(1, max_legs + 1):
        total += math.perm(stops, leg)
    return total

@hotloop
def h38_03_triangular_billing(n: int) -> int:
    total: int = 0
    for tier in range(n):
        total += tier
    return total

@hotloop
def h38_04_stride_quota_sum(start: int, stop: int, step: int) -> int:
    acc: int = 0
    for idx in range(start, stop, step):
        acc += idx
    return acc

@hotloop
def h38_05_countdown_penalty(high: int, low: int) -> int:
    pen: int = 0
    for t in range(high, low, -2):
        pen += t
    return pen

@hotloop
def h38_06_log_alert_weight(weights: list[int], payload: str) -> int:
    score: int = 0
    for w in weights:
        score += w + payload.count("ERROR") * 3 + payload.find("CRITICAL") + payload.rfind("DONE")
    return score

@hotloop
def h38_07_header_probe_gated(flags: list[int], header: str) -> int:
    acc: int = 0
    for f in flags:
        if f > 0:
            acc += header.count("AUTH") + f
    return acc

@hotloop
def h38_08_cumulative_exposure(deltas: list[int], limit: int) -> int:
    breaches: int = 0
    for i in range(len(deltas)):
        run: int = 0
        for j in range(i + 1):
            run += deltas[j]
        if run > limit:
            breaches += 1
    return breaches

@hotloop
def h38_09_calibrated_spread_sum(samples: list[float], baseline: list[float]) -> float:
    acc: float = 0.0
    for s in samples:
        lo: float = min(baseline)
        hi: float = max(baseline)
        if hi > lo:
            acc += (s - lo) / (hi - lo)
    return acc

@hotloop
def h38_10_energy_weighted_norm(ax: list[float], ay: list[float], alpha: float) -> float:
    s: float = 0.0
    n: int = len(ax)
    for i in range(n):
        d: float = ax[i] * ax[i] + ay[i] * ay[i]
        s += math.sqrt(d) * alpha
    return s

@hotloop
def h38_11_hamming_distance_ints(a: list[int], b: list[int]) -> int:
    diff: int = 0
    for i in range(len(a)):
        diff += (a[i] ^ b[i]).bit_count()
    return diff

@hotloop
def h38_12_acl_score_filter(ids: list[int], blocked: list[int], vip: list[int]) -> int:
    total: int = 0
    for uid in ids:
        if uid not in blocked:
            if uid in vip:
                total += 10
            else:
                total += 1
    return total

@hotloop
def h38_13_manhattan_perimeter(xs: list[int], ys: list[int]) -> int:
    perim: int = 0
    for i in range(1, len(xs)):
        dx: int = xs[i] - xs[i - 1]
        dy: int = ys[i] - ys[i - 1]
        if dx < 0:
            dx = -dx
        if dy < 0:
            dy = -dy
        perim += dx + dy
    return perim

@hotloop
def h38_14_burst_rate_alerts(samples: list[int], win: int, thresh: int) -> int:
    alerts: int = 0
    for i in range(len(samples) - win + 1):
        s: int = 0
        for j in range(i, i + win):
            s += samples[j]
        if s >= thresh:
            alerts += 1
    return alerts

@hotloop
def h38_15_title_ratio_count(titles: list[str]) -> int:
    ok: int = 0
    for t in titles:
        if t.istitle():
            ok += 1
    return ok

@hotloop
def h38_16_overflow_step_zero_fb(n: int, k: int, step: int) -> int:
    if step == 0:
        acc: int = 0
        for i in range(0, n, step):
            acc += i
        return acc
    return math.comb(n, k)
'''


def _load_mod(tmp_path: Path, name: str, src: str):
    f = tmp_path / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    hb = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hb, "build", str(f)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    spec = importlib.util.spec_from_file_location(name, f)
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _eq(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return (math.isnan(a) and math.isnan(b)) or math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-11)
    return a == b


def test_alpha38_unfamiliar_holdouts_and_controls(tmp_path: Path):
    m = _load_mod(tmp_path, "u38_mod", _ALPHA38_HOLDOUT_SRC)
    rng = np.random.default_rng(38)
    ax = rng.normal(size=160)
    ay = rng.normal(size=160)
    payload = "INFO ok ERROR disk CRITICAL fail ERROR retry DONE end " * 20
    cases = [
        ("h38_01", m.h38_01_lottery_odds_sum, (24, 6), "native"),
        ("h38_02", m.h38_02_route_permutations, (10, 4), "native"),
        ("h38_03", m.h38_03_triangular_billing, (500_000,), "native"),
        ("h38_04", m.h38_04_stride_quota_sum, (5, 250_000, 7), "native"),
        ("h38_05", m.h38_05_countdown_penalty, (100_000, -500), "native"),
        ("h38_06", m.h38_06_log_alert_weight, (list(range(120)), payload), "native"),
        ("h38_07", m.h38_07_header_probe_gated, ([i % 3 for i in range(100)], "AUTH token " * 20), "native"),
        ("h38_08", m.h38_08_cumulative_exposure, ([(i * 7) % 19 - 8 for i in range(120)], 15), "native"),
        ("h38_09", m.h38_09_calibrated_spread_sum, (ax, ay.tolist()), "native"),
        ("h38_10", m.h38_10_energy_weighted_norm, (ax, ay, 0.75), "native"),
        ("h38_11", m.h38_11_hamming_distance_ints, (list(range(200)), [x * 3 + 1 for x in range(200)]), "native"),
        ("h38_12", m.h38_12_acl_score_filter, (list(range(200)), list(range(0, 200, 5)), list(range(0, 200, 3))), "native"),
        ("h38_13", m.h38_13_manhattan_perimeter, ([(i * 11) % 50 for i in range(150)], [(i * 17) % 40 for i in range(150)]), "native"),
        ("h38_14", m.h38_14_burst_rate_alerts, ([(i * 13) % 29 for i in range(200)], 10, 150), "native"),
        ("h38_15", m.h38_15_title_ratio_count, (["Alpha Beta", "lower case", "One Two Three", "123", "Title!"] * 8,), "native"),
        ("h38_16_ok", m.h38_16_overflow_step_zero_fb, (20, 5, 1), "native"),
    ]
    for label, fn, args, expected_bk in cases:
        got = fn(*args)
        exp = fn.__wrapped__(*args)
        assert _eq(got, exp), f"{label}: {got!r} != {exp!r}"
        assert hl.inspect_dispatch(fn)["last_backend"] == expected_bk, f"{label}: got {hl.inspect_dispatch(fn)['last_backend']}"

    # Adversarial fallback controls on h38_16 & h38_15 & h38_04
    with pytest.raises(ValueError):
        m.h38_16_overflow_step_zero_fb(10, 2, 0)
    with pytest.raises(ValueError):
        m.h38_04_stride_quota_sum(0, 10, 0)
    assert m.h38_16_overflow_step_zero_fb(100, 50, 1) == math.comb(100, 50)
    assert hl.inspect_dispatch(m.h38_16_overflow_step_zero_fb)["last_backend"] == "python_fallback_overflow"
    # Non-ASCII istitle safe fallback
    assert m.h38_15_title_ratio_count(["Café Latte", "not title"]) == 1


def test_alpha38_unfamiliar_non_avx2(tmp_path: Path):
    m_file = tmp_path / "u38_noavx.py"
    m_file.write_text(_ALPHA38_HOLDOUT_SRC, encoding="utf-8")
    hb = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hb, "build", str(m_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, b.stderr
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check = (
        f"import sys; sys.path.insert(0, {str(tmp_path)!r}); import u38_noavx as m; "
        "assert m.h38_03_triangular_billing(500_000) == (500_000 * 499_999) // 2; "
        "assert m.h38_06_log_alert_weight(list(range(50)), 'ERROR CRITICAL DONE ' * 10) == m.h38_06_log_alert_weight.__wrapped__(list(range(50)), 'ERROR CRITICAL DONE ' * 10); "
        "assert m.h38_08_cumulative_exposure(list(range(-5, 30)), 20) == m.h38_08_cumulative_exposure.__wrapped__(list(range(-5, 30)), 20)"
    )
    r = subprocess.run([sys.executable, "-c", check], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
