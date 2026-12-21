"""Alpha.39 Phase E: 16 diverse unfamiliar-function holdouts spanning Pass C8 (O(1) sum of squares),
Pass C9 (O(N+M) loop-invariant list.count histogram), direct final-width Unicode construction,
combinatorics, finance, NumPy contiguous/strided, NLP, genomics, ACL, and safe fallbacks.
"""
import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

_ALPHA39_HOLDOUT_SRC = '''
import math
import numpy as np
from hotloop import hotloop

# 1. Pass C8: sum of squares (telemetry squared-index norm)
@hotloop
def h39_01_index_energy(n: int) -> int:
    energy: int = 0
    for k in range(n):
        energy += k * k
    return energy

# 2. Pass C8: signed centered variance numerator
@hotloop
def h39_02_centered_sq_span(lo: int, hi: int) -> int:
    acc: int = 0
    for d in range(lo, hi):
        acc += d ** 2
    return acc

# 3. Pass C8: shifted cumulative quadratic surcharge
@hotloop
def h39_03_tier_surcharge(base: int, start: int, stop: int) -> int:
    total: int = base
    for tier in range(start, stop, 1):
        total = (tier * tier) + total
    return total

# 4. Pass C9: repeated integer frequency lookup (inventory audit)
@hotloop
def h39_04_sku_audit(ledger: list[int], probes: list[int]) -> int:
    hits: int = 0
    for sku in probes:
        hits += ledger.count(sku)
    return hits

# 5. Pass C9: repeated Unicode token frequency lookup (NLP glossary)
@hotloop
def h39_05_glossary_freq(corpus: list[str], terms: list[str]) -> int:
    total: int = 0
    for term in terms:
        total += corpus.count(term)
    return total

# 6. Pass C9: boolean/int equality parity in event flags
@hotloop
def h39_06_flag_tally(events: list[bool], mask: list[int]) -> int:
    acc: int = 0
    for m in mask:
        acc += events.count(m)
    return acc

# 7. Pass C9: gated lazy count histogram
@hotloop
def h39_07_gated_alert_count(codes: list[int], watch: list[int]) -> int:
    total: int = 0
    for w in watch:
        if w >= 100:
            total += codes.count(w)
    return total

# 8. Direct final-width Unicode output builder (Latin-1 / BMP / astral normalize)
@hotloop
def h39_08_unicode_clean_norm(text: str) -> str:
    n: int = len(text)
    if n == 0:
        return ""
    out: str = ""
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch == "\\r" or ch == "\\t":
            out += " "
        elif ch != "\\u00a0":
            out += ch
        i += 1
    return out

# 9. Direct Unicode builder with ASCII + emoji redaction
@hotloop
def h39_09_redact_digits_uni(text: str) -> str:
    n: int = len(text)
    if n == 0:
        return ""
    out: str = ""
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch >= "0" and ch <= "9":
            out += "•"
        else:
            out += ch
        i += 1
    return out

# 10. Combinatorics: Pascal row parity weighted sum
@hotloop
def h39_10_pascal_weighted(n: int) -> int:
    acc: int = 0
    for k in range(n + 1):
        acc += math.comb(n, k) * (k + 1)
    return acc

# 11. Finance: exponentially decayed drawdown score
@hotloop
def h39_11_drawdown_area(prices: list[float]) -> float:
    if len(prices) == 0:
        return 0.0
    peak: float = prices[0]
    area: float = 0.0
    for p in prices:
        if p > peak:
            peak = p
        if peak > 0.0:
            area += (peak - p) / peak
    return area

# 12. NumPy contiguous: clipped L2 norm
@hotloop
def h39_12_np_clipped_l2(xs: np.ndarray, cap: float) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        v: float = xs[i]
        if v > cap:
            v = cap
        elif v < -cap:
            v = -cap
        acc += v * v
    return math.sqrt(acc)

# 13. NumPy strided: weighted dot difference
@hotloop
def h39_13_np_diff_energy(xs: np.ndarray) -> float:
    acc: float = 0.0
    for i in range(1, len(xs)):
        d: float = xs[i] - xs[i - 1]
        acc += d * d
    return acc

# 14. Genomics: codon transition count with invariant str query
@hotloop
def h39_14_motif_weight(weights: list[int], seq: str) -> int:
    total: int = 0
    for w in weights:
        total += w + seq.count("ATG") * 2 + seq.find("TAA")
    return total

# 15. ACL filtering: hoisted membership set + count
@hotloop
def h39_15_acl_allow_hits(allowed: list[int], reqs: list[int]) -> int:
    ok: int = 0
    for r in reqs:
        if r in allowed:
            ok += 1
    return ok

# 16. Negative/overflow fallback control: sum of squares exceeding Int64
@hotloop
def h39_16_sum_sq_overflow_ctrl(n: int) -> int:
    acc: int = 0
    for i in range(n):
        acc += i * i
    return acc
'''


def _build_holdouts(tmp_path: Path):
    src = tmp_path / "alpha39_holdouts_mod.py"
    src.write_text(_ALPHA39_HOLDOUT_SRC, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)],
        capture_output=True,
        text=True,
        timeout=240,
    )
    assert r.returncode == 0, f"build failed:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    spec = importlib.util.spec_from_file_location("alpha39_holdouts_mod", str(src))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules["alpha39_holdouts_mod"] = mod
    spec.loader.exec_module(mod)
    return src, mod


def _py_refs():
    return {
        "h39_01_index_energy": lambda n: sum(k * k for k in range(n)),
        "h39_02_centered_sq_span": lambda lo, hi: sum(d ** 2 for d in range(lo, hi)),
        "h39_03_tier_surcharge": lambda b, s, e: b + sum(t * t for t in range(s, e)),
        "h39_04_sku_audit": lambda led, pr: sum(led.count(sku) for sku in pr),
        "h39_05_glossary_freq": lambda c, ts: sum(c.count(t) for t in ts),
        "h39_06_flag_tally": lambda ev, ms: sum(ev.count(m) for m in ms),
        "h39_07_gated_alert_count": lambda cs, ws: sum(cs.count(w) for w in ws if w >= 100),
        "h39_08_unicode_clean_norm": lambda t: "".join(" " if ch in "\r\t" else ch for ch in t if ch != "\u00a0"),
        "h39_09_redact_digits_uni": lambda t: "".join("•" if "0" <= ch <= "9" else ch for ch in t),
        "h39_10_pascal_weighted": lambda n: sum(math.comb(n, k) * (k + 1) for k in range(n + 1)),
        "h39_11_drawdown_area": lambda ps: (
            0.0 if not ps else sum(
                (max(ps[: i + 1]) - p) / max(ps[: i + 1])
                for i, p in enumerate(ps)
                if max(ps[: i + 1]) > 0.0
            )
        ),
        "h39_12_np_clipped_l2": lambda xs, cap: math.sqrt(sum(min(cap, max(-cap, float(x))) ** 2 for x in xs)),
        "h39_13_np_diff_energy": lambda xs: sum((float(xs[i]) - float(xs[i - 1])) ** 2 for i in range(1, len(xs))),
        "h39_14_motif_weight": lambda ws, s: sum(w + s.count("ATG") * 2 + s.find("TAA") for w in ws),
        "h39_15_acl_allow_hits": lambda al, rq: sum(1 for r in rq if r in al),
        "h39_16_sum_sq_overflow_ctrl": lambda n: sum(i * i for i in range(n)),
    }


def _sample_inputs():
    arr_c = np.linspace(-5.0, 5.0, 256, dtype=np.float64)
    arr_s = np.linspace(-4.0, 4.0, 512, dtype=np.float64)[::2]
    return {
        "h39_01_index_energy": (10_000,),
        "h39_02_centered_sq_span": (-500, 750),
        "h39_03_tier_surcharge": (100, 10, 5000),
        "h39_04_sku_audit": ([i % 37 for i in range(400)], list(range(50))),
        "h39_05_glossary_freq": (["αβ", "🚀", "term", "café", "x"] * 25, ["αβ", "🚀", "café", "miss"] * 5),
        "h39_06_flag_tally": ([bool(i % 2) for i in range(120)], [0, 1, 2, -1] * 6),
        "h39_07_gated_alert_count": ([100 + (i % 20) for i in range(200)], [50, 101, 105, 119, 200] * 6),
        "h39_08_unicode_clean_norm": ("hello\tworld\r\n\u00a0café naïve — 日本語 🚀🎉 " * 20,),
        "h39_09_redact_digits_uni": ("order 12345 user 98765 café 🚀 end 42 " * 20,),
        "h39_10_pascal_weighted": (25,),
        "h39_11_drawdown_area": ([100.0 + math.sin(i * 0.2) * 15.0 for i in range(120)],),
        "h39_12_np_clipped_l2": (arr_c, 2.5),
        "h39_13_np_diff_energy": (arr_s,),
        "h39_14_motif_weight": ([1, 2, 3, 4] * 10, "ATGCCCATGAAATTTAA" * 5),
        "h39_15_acl_allow_hits": ([i * 3 for i in range(64)], list(range(120))),
        "h39_16_sum_sq_overflow_ctrl": (3_500_000,),
    }


def test_alpha39_unfamiliar_holdouts_parity_and_noavx2(tmp_path: Path):
    src, mod = _build_holdouts(tmp_path)
    import warnings
    refs = _py_refs()
    inputs = _sample_inputs()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        for nm, args in inputs.items():
            got = getattr(mod, nm)(*args)
            exp = refs[nm](*args)
            if isinstance(exp, float):
                assert math.isclose(got, exp, rel_tol=1e-12, abs_tol=1e-12), f"{nm}: {got} != {exp}"
            else:
                assert got == exp, f"{nm}: {got} != {exp}"
    fb_warns = [str(w.message) for w in caught if "HotloopFallbackWarning" in type(w.message).__name__]
    # Only h39_16_sum_sq_overflow_ctrl (overflow) is allowed to fall back
    non_ovf_fb = [m for m in fb_warns if "h39_16_sum_sq_overflow_ctrl" not in m]
    assert not non_ovf_fb, f"Unexpected fallback warnings: {non_ovf_fb}"

    # Verify non-AVX2 execution on representative holdouts
    env = dict(os.environ, HOTLOOP_NO_AVX2="1")
    r_na = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util; "
                f"s=importlib.util.spec_from_file_location('h39_na', {str(src)!r}); "
                "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); "
                "assert m.h39_01_index_energy(100) == sum(k*k for k in range(100)); "
                "assert m.h39_08_unicode_clean_norm('a\\t\\u00a0café🚀'*25) == 'a café🚀'*25; "
                "assert m.h39_09_redact_digits_uni('id=42 café🚀'*25) == 'id=•• café🚀'*25; "
                "xs=[i%13 for i in range(100)]; "
                "assert m.h39_04_sku_audit(xs, list(range(20))) == sum(xs.count(k) for k in range(20))"
            ),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert r_na.returncode == 0, f"NO_AVX2 holdout failed: {r_na.stderr}"
