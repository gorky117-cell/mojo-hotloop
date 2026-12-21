"""Alpha.42 Phase K: 12 diverse unfamiliar-function holdouts covering Pass C13 (prefix-count-O(N)),
Pass C14 (lazy loop-invariant dict.get(k, default)), adaptive scanning, NumPy contiguous/strided,
combinatorics, sliding window, string predicates, and Unicode processing.
"""
import importlib.util
import math
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

_ALPHA42_HOLDOUT_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop(force_native=True)
def h42_01_cum_alerts_gt(vals: list[int], limit: int) -> int:
    total: int = 0
    for i in range(len(vals)):
        c: int = 0
        for j in range(i):
            if vals[j] > limit:
                c += 1
        total += c
    return total

@hotloop(force_native=True)
def h42_02_cum_zeros_incl(vals: list[int]) -> int:
    total: int = 0
    for i in range(len(vals)):
        c: int = 0
        for j in range(i + 1):
            if vals[j] == 0:
                c += 1
        total += c
    return total

@hotloop
def h42_03_np_cum_neg_count(xs: np.ndarray) -> int:
    total: int = 0
    for i in range(len(xs)):
        c: int = 0
        for j in range(i):
            if xs[j] < 0:
                c += 1
        total += c
    return total

@hotloop(force_native=True)
def h42_04_dict_get_fee(qtys: list[int], tier: str) -> int:
    fees: dict[str, int] = {"pro": 2, "ent": 1}
    total: int = 0
    for q in qtys:
        total += q * fees.get(tier, 5)
    return total

@hotloop(force_native=True)
def h42_05_dict_get_weight(vals: list[float], bucket: int) -> float:
    weights: dict[int, float] = {1: 0.75, 2: 1.25, 3: 2.5}
    acc: float = 0.0
    for v in vals:
        acc += v * weights.get(bucket, 1.0)
    return acc

@hotloop(force_native=True)
def h42_06_dict_get_gated_flag(xs: list[int], mode: str) -> int:
    cfg: dict[str, bool] = {"double": True, "single": False}
    acc: int = 0
    for x in xs:
        if x > 0:
            if cfg.get(mode, False):
                acc += x * 2
            else:
                acc += x
    return acc

@hotloop(force_native=True)
def h42_07_dict_get_label_len(xs: list[int], lang: str) -> int:
    labels: dict[str, str] = {"fr": "café", "jp": "東京"}
    acc: int = 0
    for x in xs:
        acc += x + len(labels.get(lang, "default"))
    return acc

@hotloop
def h42_08_back_scan_pipe(text: str, pos: int) -> int:
    i: int = pos
    lb: int = pos - 96 if pos >= 96 else 0
    while i > lb:
        ch: str = text[i]
        if ch == "|" or ch == ";":
            return i
        i -= 1
    return -1

@hotloop
def h42_09_np_strided_abs_sum(xs: np.ndarray) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        v: float = xs[i]
        if v < 0.0:
            acc -= v
        else:
            acc += v
    return acc

@hotloop
def h42_10_prefix_sum_and_comb(xs: list[int], n: int, k: int) -> int:
    acc: int = math.comb(n, k)
    for i in range(len(xs)):
        s: int = 0
        for j in range(i):
            s += xs[j]
        acc += s
    return acc

@hotloop(force_native=True)
def h42_11_sliding_win_span(xs: list[int], w: int) -> int:
    acc: int = 0
    for i in range(len(xs) - w + 1):
        s: int = 0
        for j in range(i, i + w):
            s += xs[j]
        acc += s
    return acc

@hotloop
def h42_12_unicode_replace_tab(text: str) -> str:
    n: int = len(text)
    if n == 0:
        return ""
    out: str = ""
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch == "\\t":
            out += " "
        else:
            out += ch
        i += 1
    return out
'''


def _py_refs():
    def _pc(xs, fn, incl=False):
        t = 0
        for i in range(len(xs)):
            end = i + 1 if incl else i
            t += sum(1 for j in range(end) if fn(xs[j]))
        return t
    def _bs(t, pos):
        lb = pos - 96 if pos >= 96 else 0
        i = pos
        while i > lb:
            if t[i] in ("|", ";"):
                return i
            i -= 1
        return -1
    return {
        "h42_01_cum_alerts_gt": lambda xs, lim: _pc(xs, lambda v: v > lim),
        "h42_02_cum_zeros_incl": lambda xs: _pc(xs, lambda v: v == 0, incl=True),
        "h42_03_np_cum_neg_count": lambda xs: _pc([int(v) for v in xs], lambda v: v < 0),
        "h42_04_dict_get_fee": lambda qs, t: sum(q * {"pro": 2, "ent": 1}.get(t, 5) for q in qs),
        "h42_05_dict_get_weight": lambda vs, b: sum(v * {1: 0.75, 2: 1.25, 3: 2.5}.get(b, 1.0) for v in vs),
        "h42_06_dict_get_gated_flag": lambda xs, m: sum((x * 2 if {"double": True, "single": False}.get(m, False) else x) for x in xs if x > 0),
        "h42_07_dict_get_label_len": lambda xs, lg: sum(x + len({"fr": "café", "jp": "東京"}.get(lg, "default")) for x in xs),
        "h42_08_back_scan_pipe": _bs,
        "h42_09_np_strided_abs_sum": lambda xs: sum(abs(float(x)) for x in xs),
        "h42_10_prefix_sum_and_comb": lambda xs, n, k: math.comb(n, k) + sum(sum(xs[:i]) for i in range(len(xs))),
        "h42_11_sliding_win_span": lambda xs, w: sum(sum(xs[i : i + w]) for i in range(len(xs) - w + 1)),
        "h42_12_unicode_replace_tab": lambda t: t.replace("\t", " "),
    }


def _sample_inputs():
    arr_i = np.array([float(((i * 7) % 13) - 6) for i in range(180)], dtype=np.float64)
    arr_s = np.linspace(-5.0, 5.0, 512, dtype=np.float64)[::2]
    return {
        "h42_01_cum_alerts_gt": ([((i * 11) % 20) for i in range(120)], 10),
        "h42_02_cum_zeros_incl": ([i % 5 for i in range(120)],),
        "h42_03_np_cum_neg_count": (arr_i,),
        "h42_04_dict_get_fee": (list(range(1, 101)), "missing_tier"),
        "h42_05_dict_get_weight": ([float(i) * 0.5 for i in range(120)], 99),
        "h42_06_dict_get_gated_flag": ([i - 20 for i in range(100)], "double"),
        "h42_07_dict_get_label_len": (list(range(1, 61)), "unknown"),
        "h42_08_back_scan_pipe": ("alpha|beta;gamma" * 12, 110),
        "h42_09_np_strided_abs_sum": (arr_s,),
        "h42_10_prefix_sum_and_comb": (list(range(1, 81)), 20, 6),
        "h42_11_sliding_win_span": (list(range(1, 101)), 8),
        "h42_12_unicode_replace_tab": (("col1\tcol2\tcafé🚀" + "x" * 60) * 10,),
    }


def test_alpha42_unfamiliar_holdouts(tmp_path: Path):
    src = tmp_path / "alpha42_holdouts_mod.py"
    src.write_text(_ALPHA42_HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("alpha42_holdouts_mod", str(src))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["alpha42_holdouts_mod"] = mod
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
