"""Alpha.47 unfamiliar holdout cohort (10 diverse default-mode functions -> 299 cumulative unique holdouts)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from hotloop import inspect_dispatch

_ALPHA47_HOLDOUT_SRC = '''
from hotloop import hotloop

# 1. Default-mode flat float dot product (mojojojo-compiler style SIMD reduction)
@hotloop
def h47_01_weighted_dot_float(xs: list[float], ws: list[float]) -> float:
    n: int = len(xs)
    if len(ws) < n:
        n = len(ws)
    acc: float = 0.0
    for i in range(n):
        acc += xs[i] * ws[i]
    return acc

# 2. Default-mode flat float L2 norm squared + threshold count
@hotloop
def h47_02_signal_energy_above(xs: list[float], thresh: float) -> float:
    total: float = 0.0
    for i in range(len(xs)):
        v: float = xs[i]
        if v > thresh or v < -thresh:
            total += v * v
    return total

# 3. Default-mode flat int prefix-threshold count (Pass C13 / numeric loop)
@hotloop
def h47_03_int_band_count(vals: list[int], lo: int, hi: int) -> int:
    cnt: int = 0
    for i in range(len(vals)):
        v: int = vals[i]
        if v >= lo and v <= hi:
            cnt += 1
    return cnt

# 4. Default-mode mean-centered variance over list[float]
@hotloop
def h47_04_float_variance(xs: list[float]) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    s: float = 0.0
    for i in range(n):
        s += xs[i]
    mean: float = s / float(n)
    var: float = 0.0
    for i in range(n):
        d: float = xs[i] - mean
        var += d * d
    return var / float(n)

# 5. Default-mode 1D moving-sum peak (sliding window)
@hotloop
def h47_05_max_window_sum(arr: list[int], k: int) -> int:
    n: int = len(arr)
    if k <= 0 or k > n:
        return 0
    best: int = -1000000000000
    for i in range(n - k + 1):
        s: int = 0
        for j in range(i, i + k):
            s += arr[j]
        if s > best:
            best = s
    return best

# 6. Default-mode polynomial Horner evaluation over float grid
@hotloop
def h47_06_horner_poly_eval(xs: list[float], c3: float, c2: float, c1: float, c0: float) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        x: float = xs[i]
        acc += ((c3 * x + c2) * x + c1) * x + c0
    return acc

# 7. Default-mode periodic event count (Pass C16 eligible)
@hotloop
def h47_07_periodic_maintenance_slots(start_hr: int, end_hr: int, period: int, offset: int) -> int:
    hits: int = 0
    for h in range(start_hr, end_hr):
        if h % period == offset:
            hits += 1
    return hits

# 8. Default-mode Unicode paragraph boundary chunker (ASCII + Latin-1 + BMP + astral)
@hotloop
def h47_08_unicode_clause_split(text: str, max_len: int, overlap: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or max_len <= 0:
        return out
    step: int = max_len - overlap
    if step <= 0:
        step = 1
    pos: int = 0
    while pos < n:
        end: int = pos + max_len
        if end >= n:
            out.append(text[pos:n])
            break
        lim: int = end - overlap
        if lim < pos:
            lim = pos
        j: int = end
        cut: int = -1
        while j > lim:
            ch: str = text[j]
            if ch == " " or ch == ";" or ch == "\\n":
                cut = j
                break
            j -= 1
        if cut > pos:
            end = cut
        out.append(text[pos:end])
        nxt: int = end - overlap
        if nxt <= pos:
            nxt = pos + step
        pos = nxt
    return out

# 9. Default-mode running balance clamp simulation
@hotloop
def h47_09_balance_clamp(deltas: list[int], start: int, floor_val: int, cap_val: int) -> int:
    bal: int = start
    clamps: int = 0
    for i in range(len(deltas)):
        bal += deltas[i]
        if bal < floor_val:
            bal = floor_val
            clamps += 1
        elif bal > cap_val:
            bal = cap_val
            clamps += 1
    return bal + clamps * 1000

# 10. Default-mode arithmetic sum of squares (Pass C8 eligible)
@hotloop
def h47_10_grid_quad_cost(n: int, base: int) -> int:
    total: int = base
    for i in range(n):
        total += i * i
    return total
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


def test_alpha47_unfamiliar_holdouts(tmp_path: Path):
    mod = _load(tmp_path, "a47_holdouts", _ALPHA47_HOLDOUT_SRC)

    xs = [float((i % 97) - 48) * 0.25 for i in range(1024)]
    ws = [float((i % 13) + 1) * 0.1 for i in range(1024)]
    vals = [(i * 37) % 200 - 100 for i in range(1024)]
    mixed_text = "alpha café résumé Ωλ 🚀;beta gamma delta\\n" * 60

    cases = [
        (mod.h47_01_weighted_dot_float, (xs, ws), "float"),
        (mod.h47_02_signal_energy_above, (xs, 3.5), "float"),
        (mod.h47_03_int_band_count, (vals, -25, 45), "exact"),
        (mod.h47_04_float_variance, (xs,), "float"),
        (mod.h47_05_max_window_sum, (vals, 8), "exact"),
        (mod.h47_06_horner_poly_eval, (xs, 0.25, -0.5, 1.2, -3.0), "float"),
        (mod.h47_07_periodic_maintenance_slots, (-20_000, 80_000, 24, 5), "exact"),
        (mod.h47_08_unicode_clause_split, (mixed_text, 96, 18), "exact"),
        (mod.h47_09_balance_clamp, (vals, 100, -50, 250), "exact"),
        (mod.h47_10_grid_quad_cost, (10_000, 42), "exact"),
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
