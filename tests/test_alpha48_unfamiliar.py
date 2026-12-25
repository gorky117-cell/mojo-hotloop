"""Alpha.48 unfamiliar default-mode holdout cohort (10 new functions -> 309 cumulative unique holdouts)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from hotloop import inspect_dispatch

_ALPHA48_HOLDOUT_SRC = '''
from hotloop import hotloop

# 1. Default-mode population std-style accumulation using reserved keyword `var`
@hotloop
def h48_01_pop_variance_kw(samples: list[float]) -> float:
    n: int = len(samples)
    if n == 0:
        return 0.0
    fn: float = 0.0
    for i in range(n):
        fn += samples[i]
    mu: float = fn / float(n)
    var: float = 0.0
    for i in range(n):
        d: float = samples[i] - mu
        var += d * d
    return var / float(n)

# 2. Default-mode cosine similarity numerator/denominator
@hotloop
def h48_02_cosine_score(a: list[float], b: list[float]) -> float:
    n: int = len(a)
    if len(b) < n:
        n = len(b)
    dot: float = 0.0
    na: float = 0.0
    nb: float = 0.0
    for i in range(n):
        x: float = a[i]
        y: float = b[i]
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / ((na ** 0.5) * (nb ** 0.5))

# 3. Default-mode thresholded running drawdown over float series
@hotloop
def h48_03_max_drawdown(prices: list[float]) -> float:
    if len(prices) == 0:
        return 0.0
    peak: float = prices[0]
    worst: float = 0.0
    for i in range(len(prices)):
        p: float = prices[i]
        if p > peak:
            peak = p
        if peak > 0.0:
            dd: float = (peak - p) / peak
            if dd > worst:
                worst = dd
    return worst

# 4. Default-mode discrete convolution tap accumulator
@hotloop
def h48_04_fir_energy(sig: list[float], k0: float, k1: float, k2: float) -> float:
    n: int = len(sig)
    if n < 3:
        return 0.0
    acc: float = 0.0
    for i in range(2, n):
        y: float = k0 * sig[i] + k1 * sig[i - 1] + k2 * sig[i - 2]
        acc += y * y
    return acc

# 5. Default-mode integer hysteresis crossing counter
@hotloop
def h48_05_hysteresis_edges(vals: list[int], lo: int, hi: int) -> int:
    state: int = 0
    edges: int = 0
    for i in range(len(vals)):
        v: int = vals[i]
        if state == 0 and v >= hi:
            state = 1
            edges += 1
        elif state == 1 and v <= lo:
            state = 0
            edges += 1
    return edges

# 6. Default-mode linear-algebra trace-style modular checksum
@hotloop
def h48_06_weighted_mod_hash(ids: list[int], mod_base: int) -> int:
    if mod_base <= 0:
        return 0
    h: int = 17
    for i in range(len(ids)):
        h = (h * 31 + ids[i] + i) % mod_base
    return h

# 7. Default-mode closed-form periodic sum (Pass C16 eligible) with keyword param `out`
@hotloop
def h48_07_periodic_quota(lo: int, hi: int, stride: int, rem: int, out: int) -> int:
    total: int = out
    for t in range(lo, hi):
        if t % stride == rem:
            total += 1
    return total

# 8. Default-mode arithmetic sum of cubes (Pass C10 eligible)
@hotloop
def h48_08_cubic_series(n: int, seed: int) -> int:
    acc: int = seed
    for k in range(n):
        acc += k * k * k
    return acc

# 9. Default-mode multi-line ASCII/Unicode log sanitizer
@hotloop
def h48_09_strip_control_ws(text: str) -> str:
    n: int = len(text)
    if n == 0:
        return ""
    out: str = ""
    prev_sp: bool = False
    for i in range(n):
        ch: str = text[i]
        if ch == " " or ch == "\\t" or ch == "\\r":
            if not prev_sp:
                out += " "
                prev_sp = True
        else:
            out += ch
            prev_sp = False
    return out

# 10. Default-mode piecewise quadratic cost (ordinary Python with param `read`)
@hotloop
def h48_10_huber_total(errs: list[float], read: float) -> float:
    total: float = 0.0
    for i in range(len(errs)):
        e: float = errs[i]
        if e < 0.0:
            e = -e
        if e <= read:
            total += 0.5 * e * e
        else:
            total += read * (e - 0.5 * read)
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


def test_alpha48_unfamiliar_holdouts(tmp_path: Path):
    mod = _load(tmp_path, "a48_holdouts", _ALPHA48_HOLDOUT_SRC)

    xs = [float((i % 73) - 36) * 0.25 + 1.0 for i in range(1024)]
    ys = [float((i % 41) - 20) * 0.3 + 0.5 for i in range(1024)]
    ints = [(i * 53) % 200 - 100 for i in range(1024)]
    txt = "hello   world\\t\\tfrom\\rhotloop   café Ωλ 🚀  end\\n" * 40

    cases = [
        (mod.h48_01_pop_variance_kw, (xs,), "float"),
        (mod.h48_02_cosine_score, (xs, ys), "float"),
        (mod.h48_03_max_drawdown, ([abs(v) + 1.0 for v in xs],), "float"),
        (mod.h48_04_fir_energy, (xs, 0.5, -0.25, 0.125), "float"),
        (mod.h48_05_hysteresis_edges, (ints, -30, 30), "exact"),
        (mod.h48_06_weighted_mod_hash, (ints, 1_000_000_007), "exact"),
        (mod.h48_07_periodic_quota, (-15_000, 75_000, 17, 4, 100), "exact"),
        (mod.h48_08_cubic_series, (400, 7), "exact"),
        (mod.h48_09_strip_control_ws, (txt,), "exact"),
        (mod.h48_10_huber_total, (xs, 2.5), "float"),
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
