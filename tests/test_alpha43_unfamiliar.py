"""Alpha.43 Phase L: 12 diverse unfamiliar-function holdouts covering Pass C15 intermediate
collection elimination (sum/len/min/max/any/all/prod over ListComp), Pass C13/C14 interactions,
NumPy contiguous/strided, adaptive Unicode scanning, and mixed numerical/text workloads.
"""
import importlib.util
import math
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

_ALPHA43_HOLDOUT_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop(force_native=True)
def h43_01_sum_sq_pos(xs: list[int]) -> int:
    return sum([x * x for x in xs if x > 0])

@hotloop(force_native=True)
def h43_02_count_in_band(xs: list[int], lo: int, hi: int) -> int:
    return len([x for x in xs if x >= lo and x <= hi])

@hotloop(force_native=True)
def h43_03_any_spike(xs: list[int], thr: int) -> bool:
    return any([x > thr for x in xs])

@hotloop(force_native=True)
def h43_04_all_nonneg(xs: list[int]) -> bool:
    return all([x >= 0 for x in xs])

@hotloop(force_native=True)
def h43_05_max_shifted(xs: list[int], off: int) -> int:
    return max([x + off for x in xs if x > 0], default=0)

@hotloop
def h43_06_np_energy_pos(xs: np.ndarray, thr: float) -> float:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def h43_07_nested_energy_bands(xs: list[int], n: int) -> int:
    acc: int = 0
    for k in range(n):
        acc += sum([x - k for x in xs if x > k])
    return acc

@hotloop(force_native=True)
def h43_08_c14_c15_combo(xs: list[int], tier: str) -> int:
    rates: dict[str, int] = {"gold": 3, "silver": 2}
    total: int = sum([x for x in xs if x > 0])
    for x in xs:
        total += x * rates.get(tier, 1)
    return total

@hotloop(force_native=True)
def h43_09_c13_c15_combo(xs: list[int], thr: int) -> int:
    base: int = len([x for x in xs if x > thr])
    acc: int = base
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        acc += c
    return acc

@hotloop
def h43_10_np_strided_rms(xs: np.ndarray) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    s: float = 0.0
    for i in range(n):
        v: float = xs[i]
        s += v * v
    return math.sqrt(s / float(n))

@hotloop(force_native=True)
def h43_11_prod_scaled(xs: list[int]) -> int:
    return math.prod([x + 1 for x in xs if x > 0])

@hotloop
def h43_12_unicode_ws_count(text: str) -> int:
    n: int = len(text)
    c: int = 0
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch == " " or ch == "\\t" or ch == "\\n":
            c += 1
        i += 1
    return c
'''


def _py_refs():
    return {
        "h43_01_sum_sq_pos": lambda xs: sum([x * x for x in xs if x > 0]),
        "h43_02_count_in_band": lambda xs, lo, hi: len([x for x in xs if x >= lo and x <= hi]),
        "h43_03_any_spike": lambda xs, thr: any([x > thr for x in xs]),
        "h43_04_all_nonneg": lambda xs: all([x >= 0 for x in xs]),
        "h43_05_max_shifted": lambda xs, off: max([x + off for x in xs if x > 0], default=0),
        "h43_06_np_energy_pos": lambda xs, thr: sum([float(x) * float(x) for x in xs if float(x) > thr]),
        "h43_07_nested_energy_bands": lambda xs, n: sum(sum([x - k for x in xs if x > k]) for k in range(n)),
        "h43_08_c14_c15_combo": lambda xs, t: sum([x for x in xs if x > 0]) + sum(x * {"gold": 3, "silver": 2}.get(t, 1) for x in xs),
        "h43_09_c13_c15_combo": lambda xs, thr: len([x for x in xs if x > thr]) + sum(sum(1 for j in range(i) if xs[j] > thr) for i in range(len(xs))),
        "h43_10_np_strided_rms": lambda xs: math.sqrt(sum(float(x) ** 2 for x in xs) / len(xs)) if len(xs) else 0.0,
        "h43_11_prod_scaled": lambda xs: math.prod([x + 1 for x in xs if x > 0]),
        "h43_12_unicode_ws_count": lambda t: sum(1 for ch in t if ch in (" ", "\t", "\n")),
    }


def _sample_inputs():
    arr = np.linspace(-3.0, 5.0, 256, dtype=np.float64)
    arr_s = np.linspace(-4.0, 4.0, 512, dtype=np.float64)[::2]
    return {
        "h43_01_sum_sq_pos": ([i - 50 for i in range(250)],),
        "h43_02_count_in_band": ([((i * 7) % 100) for i in range(250)], 25, 75),
        "h43_03_any_spike": (list(range(250)), 240),
        "h43_04_all_nonneg": (list(range(250)),),
        "h43_05_max_shifted": ([i - 40 for i in range(200)], 15),
        "h43_06_np_energy_pos": (arr, 0.5),
        "h43_07_nested_energy_bands": ([i for i in range(80)], 12),
        "h43_08_c14_c15_combo": (list(range(-20, 120)), "gold"),
        "h43_09_c13_c15_combo": ([((i * 11) % 20) for i in range(120)], 10),
        "h43_10_np_strided_rms": (arr_s,),
        "h43_11_prod_scaled": ([1, 2, -1, 3, 2, 0, 2, 1, 2, 3],),
        "h43_12_unicode_ws_count": (("alpha beta\tgamma\ncafé🚀 " * 40),),
    }


def test_alpha43_unfamiliar_holdouts(tmp_path: Path):
    src = tmp_path / "alpha43_holdouts_mod.py"
    src.write_text(_ALPHA43_HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("alpha43_holdouts_mod", str(src))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["alpha43_holdouts_mod"] = mod
    assert sp and sp.loader
    sp.loader.exec_module(mod)

    refs = _py_refs()
    inps = _sample_inputs()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for nm, args in inps.items():
            got = getattr(mod, nm)(*args)
            exp = refs[nm](*args)
            if isinstance(exp, float):
                assert math.isclose(got, exp, rel_tol=1e-12, abs_tol=1e-12), f"{nm}: {got} != {exp}"
            else:
                assert got == exp, f"{nm}: {got} != {exp}"
    fb = [str(w.message) for w in caught if "HotloopFallbackWarning" in type(w.message).__name__]
    assert not fb, f"Unexpected fallbacks: {fb}"
