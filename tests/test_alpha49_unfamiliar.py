"""Alpha.49 unfamiliar default-mode holdout cohort (10 new functions -> 319 cumulative unique holdouts)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from hotloop import inspect_dispatch

_ALPHA49_HOLDOUT_SRC = '''
from hotloop import hotloop

# 1. Default-mode trapezoid numerical integral over float series
@hotloop
def h49_01_trapezoid_integral(ys: list[float], dx: float) -> float:
    n: int = len(ys)
    if n < 2:
        return 0.0
    acc: float = 0.5 * (ys[0] + ys[n - 1])
    for i in range(1, n - 1):
        acc += ys[i]
    return acc * dx

# 2. Default-mode Euclidean distance squared between float vectors
@hotloop
def h49_02_sq_euclid(a: list[float], b: list[float]) -> float:
    n: int = len(a)
    if len(b) < n:
        n = len(b)
    s: float = 0.0
    for i in range(n):
        d: float = a[i] - b[i]
        s += d * d
    return s

# 3. Default-mode zero-crossing rate over signed float signal
@hotloop
def h49_03_zero_crossings(sig: list[float]) -> int:
    n: int = len(sig)
    if n < 2:
        return 0
    cnt: int = 0
    prev: float = sig[0]
    for i in range(1, n):
        cur: float = sig[i]
        if (prev < 0.0 and cur >= 0.0) or (prev >= 0.0 and cur < 0.0):
            cnt += 1
        prev = cur
    return cnt

# 4. Default-mode running peak-to-peak span over int list
@hotloop
def h49_04_int_range_span(vals: list[int]) -> int:
    n: int = len(vals)
    if n == 0:
        return 0
    lo: int = vals[0]
    hi: int = vals[0]
    for i in range(1, n):
        v: int = vals[i]
        if v < lo:
            lo = v
        if v > hi:
            hi = v
    return hi - lo

# 5. Default-mode Chebyshev norm (max abs diff)
@hotloop
def h49_05_chebyshev_dist(a: list[float], b: list[float]) -> float:
    n: int = len(a)
    if len(b) < n:
        n = len(b)
    best: float = 0.0
    for i in range(n):
        d: float = a[i] - b[i]
        if d < 0.0:
            d = -d
        if d > best:
            best = d
    return best

# 6. Default-mode weighted L1 error with Mojo keyword `mut` param
@hotloop
def h49_06_weighted_l1_kw(pred: list[float], target: list[float], mut: float) -> float:
    n: int = len(pred)
    if len(target) < n:
        n = len(target)
    total: float = 0.0
    for i in range(n):
        d: float = pred[i] - target[i]
        if d < 0.0:
            d = -d
        total += d * mut
    return total

# 7. Default-mode arithmetic periodic sum with negative bounds (Pass C16 eligible)
@hotloop
def h49_07_cron_fires(lo: int, hi: int, step: int, phase: int) -> int:
    fires: int = 0
    for t in range(lo, hi):
        if t % step == phase:
            fires += 1
    return fires

# 8. Default-mode longest monotonic rising streak in int sequence
@hotloop
def h49_08_longest_rise(arr: list[int]) -> int:
    n: int = len(arr)
    if n == 0:
        return 0
    best: int = 1
    cur: int = 1
    for i in range(1, n):
        if arr[i] > arr[i - 1]:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
    return best

# 9. Default-mode ASCII/Unicode digit & alpha tally
@hotloop
def h49_09_char_class_score(text: str) -> int:
    score: int = 0
    for i in range(len(text)):
        c: int = ord(text[i])
        if 48 <= c <= 57:
            score += 2
        elif (65 <= c <= 90) or (97 <= c <= 122):
            score += 1
    return score

# 10. Default-mode closed-form sum of squares with offset (Pass C8 eligible)
@hotloop
def h49_10_quad_energy(n: int, offset: int) -> int:
    var: int = offset
    for i in range(n):
        var += i * i
    return var
'''


def _load(tmp_path: Path, name: str, src: str):
    f = tmp_path / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    hl = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl, "build", str(f)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\\n{b.stdout}\\n{b.stderr}"
    sp = importlib.util.spec_from_file_location(name, f)
    assert sp and sp.loader
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


def test_alpha49_unfamiliar_holdouts(tmp_path: Path):
    mod = _load(tmp_path, "a49_holdouts", _ALPHA49_HOLDOUT_SRC)

    xs = [float((i % 67) - 33) * 0.25 for i in range(1024)]
    ys = [float((i % 53) - 26) * 0.35 for i in range(1024)]
    ints = [(i * 41) % 300 - 150 for i in range(1024)]
    txt = "Item-42 café Ωλ 🚀 price=99.50 OK! " * 60

    cases = [
        (mod.h49_01_trapezoid_integral, (xs, 0.1), "float"),
        (mod.h49_02_sq_euclid, (xs, ys), "float"),
        (mod.h49_03_zero_crossings, (xs,), "exact"),
        (mod.h49_04_int_range_span, (ints,), "exact"),
        (mod.h49_05_chebyshev_dist, (xs, ys), "float"),
        (mod.h49_06_weighted_l1_kw, (xs, ys, 1.5), "float"),
        (mod.h49_07_cron_fires, (-30_000, 90_000, 60, 13), "exact"),
        (mod.h49_08_longest_rise, (ints,), "exact"),
        (mod.h49_09_char_class_score, (txt,), "exact"),
        (mod.h49_10_quad_energy, (5_000, 11), "exact"),
    ]
    for fn, args, mode in cases:
        got = fn(*args)
        exp = fn.__wrapped__(*args)
        if mode == "float":
            assert abs(got - exp) <= 1e-6 * (1.0 + abs(exp)), f"{fn.__name__}: {got!r} != {exp!r}"
        else:
            assert got == exp, f"{fn.__name__}: {got!r} != {exp!r}"
        d = inspect_dispatch(fn)
        assert d["last_backend"] == "native", f"{fn.__name__}: {d}"
