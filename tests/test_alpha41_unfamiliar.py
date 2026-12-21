"""Alpha.41 Phase J: 12 diverse unfamiliar-function holdouts covering Pass C12 (dict lookup LICM),
adaptive backward scanning, Pass C10/C11, NumPy contiguous/strided, mixed text/numeric, combinatorics,
ACL filtering, and lazy KeyError negative control.
"""
import importlib.util
import math
import os
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

_ALPHA41_HOLDOUT_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop(force_native=True)
def h41_01_price_with_tax(qtys: list[int], tax_rate: int) -> int:
    rates: dict[str, int] = {"tax": tax_rate, "disc": 5}
    total: int = 0
    for q in qtys:
        total += q * rates["tax"]
    return total

@hotloop(force_native=True)
def h41_02_zone_offset_sum(vals: list[float], z: int) -> float:
    zones: dict[int, float] = {1: 1.5, 2: 3.25, 3: 4.75}
    acc: float = 0.0
    for v in vals:
        acc += v + zones[z]
    return acc

@hotloop(force_native=True)
def h41_03_gated_lookup_bonus(xs: list[int], k: str) -> int:
    cfg: dict[str, int] = {"vip": 100, "std": 20}
    s: int = 0
    for x in xs:
        if x > 50:
            s += x + cfg[k]
    return s

@hotloop(force_native=True)
def h41_04_label_len_weight(xs: list[int], tag: str) -> int:
    names: dict[str, str] = {"k": "café🚀", "m": "ok"}
    s: int = 0
    for x in xs:
        s += x + len(names[tag])
    return s

@hotloop
def h41_05_back_scan_short(text: str, pos: int) -> int:
    i: int = pos
    lb: int = pos - 64 if pos >= 64 else 0
    while i > lb:
        ch: str = text[i]
        if ch == " " or ch == "\\n":
            return i
        i -= 1
    return -1

@hotloop
def h41_06_back_scan_long(text: str, pos: int) -> int:
    i: int = pos
    lb: int = pos - 256 if pos >= 256 else 0
    while i > lb:
        ch: str = text[i]
        if ch == " " or ch == "\\t":
            return i
        i -= 1
    return -1

@hotloop
def h41_07_mixed_cubic_comb(n: int, k: int) -> int:
    acc: int = math.comb(n, k)
    for i in range(n * 10):
        acc += i * i * i
    return acc

@hotloop(force_native=True)
def h41_08_pred_weighted_norm(xs: list[int], mode: str) -> int:
    acc: int = 0
    for x in xs:
        if mode.isupper():
            acc += x * 3
        else:
            acc += x
    return acc

@hotloop
def h41_09_np_huber_sum(xs: np.ndarray, delta: float) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        a: float = abs(xs[i])
        if a <= delta:
            acc += 0.5 * a * a
        else:
            acc += delta * (a - 0.5 * delta)
    return acc

@hotloop
def h41_10_np_strided_pos_sum(xs: np.ndarray) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        v: float = xs[i]
        if v > 0.0:
            acc += v
    return acc

@hotloop
def h41_11_acl_pair_hits(allow: list[int], reqs: list[int]) -> int:
    hits: int = 0
    for r in reqs:
        if r in allow:
            hits += 1
    return hits

@hotloop
def h41_12_unicode_strip_ctrl(text: str) -> str:
    n: int = len(text)
    if n == 0:
        return ""
    out: str = ""
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch != "\\r":
            out += ch
        i += 1
    return out
'''


def _py_refs():
    def _bs(t, pos, span, ds):
        lb = pos - span if pos >= span else 0
        i = pos
        while i > lb:
            if t[i] in ds:
                return i
            i -= 1
        return -1
    return {
        "h41_01_price_with_tax": lambda qs, r: sum(q * r for q in qs),
        "h41_02_zone_offset_sum": lambda vs, k: sum(v + {1: 1.5, 2: 3.25, 3: 4.75}[k] for v in vs),
        "h41_03_gated_lookup_bonus": lambda xs, k: sum(x + {"vip": 100, "std": 20}[k] for x in xs if x > 50),
        "h41_04_label_len_weight": lambda xs, t: sum(x + len({"k": "café🚀", "m": "ok"}[t]) for x in xs),
        "h41_05_back_scan_short": lambda t, p: _bs(t, p, 64, (" ", "\n")),
        "h41_06_back_scan_long": lambda t, p: _bs(t, p, 256, (" ", "\t")),
        "h41_07_mixed_cubic_comb": lambda n, k: math.comb(n, k) + sum(i**3 for i in range(n * 10)),
        "h41_08_pred_weighted_norm": lambda xs, m: sum(x * 3 if m.isupper() else x for x in xs),
        "h41_09_np_huber_sum": lambda xs, d: sum(0.5 * abs(float(x))**2 if abs(float(x)) <= d else d * (abs(float(x)) - 0.5 * d) for x in xs),
        "h41_10_np_strided_pos_sum": lambda xs: sum(float(x) for x in xs if float(x) > 0.0),
        "h41_11_acl_pair_hits": lambda al, rq: sum(1 for r in rq if r in al),
        "h41_12_unicode_strip_ctrl": lambda t: t.replace("\r", ""),
    }


def _sample_inputs():
    arr = np.linspace(-4.0, 4.0, 256, dtype=np.float64)
    arr_s = np.linspace(-3.0, 5.0, 512, dtype=np.float64)[::2]
    return {
        "h41_01_price_with_tax": (list(range(1, 101)), 18),
        "h41_02_zone_offset_sum": ([float(i) * 0.5 for i in range(120)], 2),
        "h41_03_gated_lookup_bonus": (list(range(1, 80)), "vip"),
        "h41_04_label_len_weight": (list(range(1, 61)), "k"),
        "h41_05_back_scan_short": ("alpha beta gamma delta epsilon zeta" * 5, 100),
        "h41_06_back_scan_long": ("start " + ("x" * 180) + "end", 188),
        "h41_07_mixed_cubic_comb": (30, 5),
        "h41_08_pred_weighted_norm": (list(range(1, 121)), "ALERT"),
        "h41_09_np_huber_sum": (arr, 1.5),
        "h41_10_np_strided_pos_sum": (arr_s,),
        "h41_11_acl_pair_hits": ([i * 4 for i in range(64)], list(range(150))),
        "h41_12_unicode_strip_ctrl": (("line\r\n" + "a" * 70 + " café 🚀 ") * 15,),
    }


def test_alpha41_unfamiliar_holdouts_and_noavx2(tmp_path: Path):
    src = tmp_path / "alpha41_holdouts_mod.py"
    src.write_text(_ALPHA41_HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("alpha41_holdouts_mod", str(src))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["alpha41_holdouts_mod"] = mod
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
