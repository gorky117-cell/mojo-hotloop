"""Alpha.40 Phase L: 14 diverse unfamiliar-function holdouts spanning Pass C10 (O(1) sum of cubes),
Pass C11 (lazy loop-invariant str predicates), GCD-free math.comb, Latin-1 direct Unicode,
finance, signal/NumPy, genomics, ACL, and overflow fallback control.
"""
import importlib.util
import math
import os
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np

_ALPHA40_HOLDOUT_SRC = '''
import math
import numpy as np
from hotloop import hotloop

@hotloop
def h40_01_cubic_energy(n: int) -> int:
    e: int = 0
    for k in range(n):
        e += k * k * k
    return e

@hotloop
def h40_02_signed_skew_span(lo: int, hi: int) -> int:
    s: int = 0
    for d in range(lo, hi):
        s += d ** 3
    return s

@hotloop
def h40_03_shifted_cubic_fee(base: int, a: int, b: int) -> int:
    tot: int = base
    for t in range(a, b, 1):
        tot = (t * t * t) + tot
    return tot

@hotloop(force_native=True)
def h40_04_token_gate_weight(weights: list[int], label: str) -> int:
    acc: int = 0
    for w in weights:
        if label.isalpha():
            acc += w
        if label.isascii():
            acc += 1
    return acc

@hotloop(force_native=True)
def h40_05_digit_code_bonus(codes: list[int], key: str) -> int:
    s: int = 0
    for c in codes:
        if key.isdigit():
            s += c * 2
        else:
            s += c
    return s

@hotloop
def h40_06_binomial_row_moment(n: int) -> int:
    acc: int = 0
    for k in range(n + 1):
        acc += math.comb(n, k) * k
    return acc

@hotloop
def h40_07_pair_edges_large(nodes: int) -> int:
    return math.comb(nodes, 2)

@hotloop
def h40_08_latin1_sparse_clean(text: str) -> str:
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

@hotloop
def h40_09_isqrt_grid_side(areas: list[int]) -> int:
    s: int = 0
    for a in areas:
        s += math.isqrt(a)
    return s

@hotloop
def h40_10_np_ema_clip(xs: np.ndarray, alpha: float, cap: float) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        v: float = xs[i]
        if v > cap:
            v = cap
        acc = alpha * v + (1.0 - alpha) * acc
    return acc

@hotloop
def h40_11_np_strided_abs_sum(xs: np.ndarray) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        v: float = xs[i]
        if v < 0.0:
            acc -= v
        else:
            acc += v
    return acc

@hotloop
def h40_12_risk_var_ratio(xs: list[float], target: float) -> float:
    up: float = 0.0
    dn: float = 0.0
    for x in xs:
        d: float = x - target
        if d >= 0.0:
            up += d * d
        else:
            dn += d * d
    if dn == 0.0:
        return up
    return up / dn

@hotloop
def h40_13_acl_deny_filter(denied: list[int], reqs: list[int]) -> int:
    kept: int = 0
    for r in reqs:
        if r not in denied:
            kept += r
    return kept

@hotloop
def h40_14_cube_overflow_ctrl(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * i * i
    return acc
'''


def _py_refs():
    return {
        "h40_01_cubic_energy": lambda n: sum(k * k * k for k in range(n)),
        "h40_02_signed_skew_span": lambda lo, hi: sum(d ** 3 for d in range(lo, hi)),
        "h40_03_shifted_cubic_fee": lambda b, a, e: b + sum(t * t * t for t in range(a, e)),
        "h40_04_token_gate_weight": lambda ws, lab: sum((w if lab.isalpha() else 0) + (1 if lab.isascii() else 0) for w in ws),
        "h40_05_digit_code_bonus": lambda cs, k: sum(c * 2 if k.isdigit() else c for c in cs),
        "h40_06_binomial_row_moment": lambda n: sum(math.comb(n, k) * k for k in range(n + 1)),
        "h40_07_pair_edges_large": lambda nodes: math.comb(nodes, 2),
        "h40_08_latin1_sparse_clean": lambda t: t.replace("\t", " "),
        "h40_09_isqrt_grid_side": lambda areas: sum(math.isqrt(a) for a in areas),
        "h40_10_np_ema_clip": lambda xs, al, cap: __import__("functools").reduce(lambda acc, v: al * min(float(v), cap) + (1.0 - al) * acc, xs, 0.0),
        "h40_11_np_strided_abs_sum": lambda xs: sum(abs(float(v)) for v in xs),
        "h40_12_risk_var_ratio": lambda xs, tgt: (
            (lambda u, d: u if d == 0.0 else u / d)(
                sum((x - tgt) ** 2 for x in xs if x - tgt >= 0.0),
                sum((x - tgt) ** 2 for x in xs if x - tgt < 0.0),
            )
        ),
        "h40_13_acl_deny_filter": lambda den, req: sum(r for r in req if r not in den),
        "h40_14_cube_overflow_ctrl": lambda n: sum(i * i * i for i in range(n)),
    }


def _sample_inputs():
    arr = np.linspace(-3.0, 5.0, 256, dtype=np.float64)
    arr_s = np.linspace(-4.0, 4.0, 512, dtype=np.float64)[::2]
    return {
        "h40_01_cubic_energy": (5000,),
        "h40_02_signed_skew_span": (-400, 500),
        "h40_03_shifted_cubic_fee": (50, 10, 2000),
        "h40_04_token_gate_weight": (list(range(1, 101)), "AlphaTag"),
        "h40_05_digit_code_bonus": (list(range(1, 101)), "90210"),
        "h40_06_binomial_row_moment": (40,),
        "h40_07_pair_edges_large": (1_000_000,),
        "h40_08_latin1_sparse_clean": (("header\tvalue\t" + "x" * 90 + " café ") * 20,),
        "h40_09_isqrt_grid_side": ([i * i + i for i in range(1, 80)],),
        "h40_10_np_ema_clip": (arr, 0.25, 3.0),
        "h40_11_np_strided_abs_sum": (arr_s,),
        "h40_12_risk_var_ratio": ([math.sin(i * 0.17) * 2.0 for i in range(120)], 0.1),
        "h40_13_acl_deny_filter": ([i * 5 for i in range(64)], list(range(150))),
        "h40_14_cube_overflow_ctrl": (60_000,),
    }


def test_alpha40_unfamiliar_holdouts_and_noavx2(tmp_path: Path):
    src = tmp_path / "alpha40_holdouts_mod.py"
    src.write_text(_ALPHA40_HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, f"build failed:\n{r.stdout}\n{r.stderr}"
    spec = importlib.util.spec_from_file_location("alpha40_holdouts_mod", str(src))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha40_holdouts_mod"] = mod
    assert spec and spec.loader
    spec.loader.exec_module(mod)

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
    fb = [str(w.message) for w in caught if "HotloopFallbackWarning" in type(w.message).__name__ and "h40_14_cube_overflow_ctrl" not in str(w.message)]
    assert not fb, f"Unexpected fallback warnings: {fb}"

    env = dict(os.environ, HOTLOOP_NO_AVX2="1")
    rn = subprocess.run(
        [sys.executable, "-c", (
            f"import sys, importlib.util; s=importlib.util.spec_from_file_location('h40_na', {str(src)!r}); "
            "m=importlib.util.module_from_spec(s); sys.modules['h40_na']=m; s.loader.exec_module(m); "
            "assert m.h40_01_cubic_energy(200) == sum(k**3 for k in range(200)); "
            "assert m.h40_06_binomial_row_moment(35) == sum(__import__('math').comb(35,k)*k for k in range(36)); "
            "assert m.h40_08_latin1_sparse_clean(('a\\t' + 'b'*80 + 'é')*5) == ('a ' + 'b'*80 + 'é')*5; print('H40_NA_OK')"
        )],
        env=env, capture_output=True, text=True, check=True,
    )
    assert "H40_NA_OK" in rn.stdout
