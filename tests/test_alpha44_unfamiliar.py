"""Alpha.44 Phase L: 8 focused, default-mode-friendly unfamiliar-function holdouts
covering C15 fused reductions on ndarray/list, C13+C14+C15 combinations, Unicode processing,
strided numerical analytics, and sliding window.
"""
import importlib.util
import math
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

_ALPHA44_HOLDOUT_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop
def h44_01_np_l1_above(xs: np.ndarray, thr: float) -> float:
    return sum([abs(x) for x in xs if abs(x) > thr])

@hotloop
def h44_02_np_strided_energy(xs: np.ndarray) -> float:
    return sum([x * x for x in xs if x > 0.0])

@hotloop
def h44_03_np_band_count(xs: np.ndarray, lo: float, hi: float) -> int:
    return len([x for x in xs if x >= lo and x <= hi])

@hotloop(force_native=True)
def h44_04_list_c13_c14_c15(xs: list[int], plan: str, thr: int) -> int:
    weights: dict[str, int] = {"hi": 4, "lo": 2}
    s: int = sum([x for x in xs if x > thr])
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        s += c * weights.get(plan, 1)
    return s

@hotloop(force_native=True)
def h44_05_any_outlier(xs: list[int], cap: int) -> bool:
    return any([abs(x) > cap for x in xs])

@hotloop
def h44_06_unicode_digit_count(text: str) -> int:
    c: int = 0
    for i in range(len(text)):
        ch: str = text[i]
        if ch >= "0" and ch <= "9":
            c += 1
    return c

@hotloop
def h44_07_np_cosine_dot(a: np.ndarray, b: np.ndarray) -> float:
    dot: float = 0.0
    na: float = 0.0
    nb: float = 0.0
    for i in range(len(a)):
        va: float = a[i]
        vb: float = b[i]
        dot += va * vb
        na += va * va
        nb += vb * vb
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))

@hotloop
def h44_08_np_max_drawdown(prices: np.ndarray) -> float:
    n: int = len(prices)
    if n == 0:
        return 0.0
    peak: float = prices[0]
    mdd: float = 0.0
    for i in range(1, n):
        p: float = prices[i]
        if p > peak:
            peak = p
        if peak > 0.0:
            dd: float = (peak - p) / peak
            if dd > mdd:
                mdd = dd
    return mdd
'''


def _py_refs():
    def _c13_c14_c15(xs, plan, thr):
        w = {"hi": 4, "lo": 2}.get(plan, 1)
        s = sum([x for x in xs if x > thr])
        for i in range(len(xs)):
            s += sum(1 for j in range(i) if xs[j] > thr) * w
        return s
    def _cos(a, b):
        dot = sum(float(x) * float(y) for x, y in zip(a, b))
        na = sum(float(x) ** 2 for x in a)
        nb = sum(float(y) ** 2 for y in b)
        return 0.0 if (na == 0.0 or nb == 0.0) else dot / (math.sqrt(na) * math.sqrt(nb))
    def _mdd(ps):
        if len(ps) == 0:
            return 0.0
        peak = float(ps[0]); mdd = 0.0
        for x in ps[1:]:
            p = float(x)
            if p > peak: peak = p
            if peak > 0.0:
                dd = (peak - p) / peak
                if dd > mdd: mdd = dd
        return mdd
    return {
        "h44_01_np_l1_above": lambda xs, thr: sum([abs(float(x)) for x in xs if abs(float(x)) > thr]),
        "h44_02_np_strided_energy": lambda xs: sum([float(x) * float(x) for x in xs if float(x) > 0.0]),
        "h44_03_np_band_count": lambda xs, lo, hi: len([x for x in xs if float(x) >= lo and float(x) <= hi]),
        "h44_04_list_c13_c14_c15": _c13_c14_c15,
        "h44_05_any_outlier": lambda xs, cap: any([abs(x) > cap for x in xs]),
        "h44_06_unicode_digit_count": lambda t: sum(1 for ch in t if "0" <= ch <= "9"),
        "h44_07_np_cosine_dot": _cos,
        "h44_08_np_max_drawdown": _mdd,
    }


def _sample_inputs():
    a = np.linspace(-5.0, 7.0, 256, dtype=np.float64)
    b = np.linspace(3.0, -2.0, 256, dtype=np.float64)
    s = np.linspace(-4.0, 6.0, 512, dtype=np.float64)[::2]
    ps = np.array([100.0 + 10.0 * math.sin(i * 0.15) for i in range(256)], dtype=np.float64)
    return {
        "h44_01_np_l1_above": (a, 1.5),
        "h44_02_np_strided_energy": (s,),
        "h44_03_np_band_count": (a, -1.0, 2.5),
        "h44_04_list_c13_c14_c15": ([((i * 11) % 25) - 5 for i in range(120)], "hi", 6),
        "h44_05_any_outlier": ([((i * 7) % 50) - 25 for i in range(200)], 24),
        "h44_06_unicode_digit_count": (("ID-2026-café-🚀-98765 " * 40),),
        "h44_07_np_cosine_dot": (a, b),
        "h44_08_np_max_drawdown": (ps,),
    }


def test_alpha44_unfamiliar_holdouts(tmp_path: Path):
    src = tmp_path / "alpha44_holdouts_mod.py"
    src.write_text(_ALPHA44_HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("alpha44_holdouts_mod", str(src))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["alpha44_holdouts_mod"] = mod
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
