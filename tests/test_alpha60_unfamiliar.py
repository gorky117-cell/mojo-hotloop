"""Alpha.60 Phase J: 32 genuinely new unfamiliar Python functions (u60_01..u60_32).

Frozen before any tuning. u60_21..u60_32 (12 functions) are reserved as untouched
evaluation functions. Brings cumulative internal holdouts from 536 -> 568.
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
from pathlib import Path

MOD_SRC = r"""from hotloop import hotloop
import numpy as np

# --- Tuning/development holdout slice (u60_01..u60_20) ---

@hotloop
def u60_01_ema_bias_corr(xs: list[float], alpha: float) -> float:
    s = 0.0
    p = 1.0
    for x in xs:
        s = alpha * x + (1.0 - alpha) * s
        p *= (1.0 - alpha)
    denom = 1.0 - p
    return s / denom if denom > 1e-12 else s

@hotloop
def u60_02_rolling_var_pow2(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(i, i + w):
            v = xs[j]
            s += v
            sq += v ** 2
        acc += w * sq - s * s
    return acc

@hotloop
def u60_03_token_match_total(corpus: list[str], terms: list[str]) -> int:
    total = 0
    for t in terms:
        cnt = 0
        for tok in corpus:
            if tok == t:
                cnt += 1
        total += cnt
    return total

@hotloop
def u60_04_bool_event_tally(flags: list[bool], probes: list[bool]) -> int:
    total = 0
    for p in probes:
        cnt = 0
        for f in flags:
            if f == p:
                cnt += 1
        total += cnt
    return total

@hotloop
def u60_05_price_table_value(prices: dict[str, float], items: list[str]) -> float:
    total = 0.0
    for item in items:
        total += prices[item]
    return total

@hotloop
def u60_06_symbol_weight_sum(weights: dict[str, int], keys: list[str]) -> int:
    total = 0
    for k in keys:
        total += weights.get(k, 0)
    return total

@hotloop
def u60_07_dict_presence_count(vocab: dict[str, int], words: list[str]) -> int:
    hits = 0
    for w in words:
        if w in vocab:
            hits += 1
    return hits

@hotloop
def u60_08_sparse_lookup_dot(rates: dict[int, float], ids: list[int]) -> float:
    acc = 0.0
    for idx in ids:
        acc += rates.get(idx, 0.0)
    return acc

@hotloop
def u60_09_shared_pred_mask_sum(xs: list[int], thresh: int) -> int:
    s = 0
    for x in xs:
        if x >= thresh and (x & 3) == 1:
            s += x
    c = 0
    for y in xs:
        if y >= thresh and (y & 3) == 1:
            c += 1
    return s + c

@hotloop
def u60_10_separate_bw_checksum(xs: list[int]) -> int:
    a = 0
    for x in xs:
        a += (x & 127) ^ 31
    b = 0
    for y in xs:
        b += (y | 16) & 255
    return a + b

@hotloop
def u60_11_clamp_energy_f64(xs: list[float], lo: float, hi: float) -> float:
    e = 0.0
    for x in xs:
        v = lo if x < lo else (hi if x > hi else x)
        e += v * v
    return e

@hotloop
def u60_12_zero_crossing_count(xs: list[int]) -> int:
    n = len(xs)
    c = 0
    for i in range(1, n):
        if (xs[i - 1] < 0 and xs[i] >= 0) or (xs[i - 1] >= 0 and xs[i] < 0):
            c += 1
    return c

@hotloop
def u60_13_peak_drawdown_bps(prices: list[float]) -> float:
    if not prices:
        return 0.0
    peak = prices[0]
    worst = 0.0
    for p in prices:
        if p > peak:
            peak = p
        if peak > 0.0:
            dd = (peak - p) / peak
            if dd > worst:
                worst = dd
    return worst * 10000.0

@hotloop
def u60_14_prefix_above_sum(xs: list[int], cut: int) -> int:
    total = 0
    n = len(xs)
    for i in range(n):
        c = 0
        for j in range(i + 1):
            if xs[j] > cut:
                c += 1
        total += c
    return total

@hotloop
def u60_15_periodic_bucket_sum(n: int, mod: int, rem: int) -> int:
    cnt = 0
    for i in range(n):
        if i % mod == rem:
            cnt += 1
    return cnt

@hotloop
def u60_16_count_non_ascii(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) >= 128:
            c += 1
    return c

@hotloop
def u60_17_redact_digits_keep_len(s: str) -> str:
    out = ""
    for ch in s:
        o = ord(ch)
        if 48 <= o <= 57:
            out += "#"
        else:
            out += ch
    return out

@hotloop
def u60_18_listcomp_sq_sum(xs: list[int]) -> int:
    return sum([x * x for x in xs if x > 0])

@hotloop
def u60_19_membership_filter_sum(xs: list[int], allowed: list[int]) -> int:
    total = 0
    for x in xs:
        if x in allowed:
            total += x
    return total

@hotloop
def u60_20_haversine_step_check(vals: list[float]) -> float:
    acc = 0.0
    for i in range(1, len(vals)):
        d = vals[i] - vals[i - 1]
        acc += d * d
    return acc

# --- Untouched evaluation slice (u60_21..u60_32, 12 functions) ---

@hotloop
def u60_21_trapezoid_integral(ys: list[float], dx: float) -> float:
    n = len(ys)
    if n < 2:
        return 0.0
    acc = 0.0
    for i in range(n - 1):
        acc += 0.5 * (ys[i] + ys[i + 1]) * dx
    return acc

@hotloop
def u60_22_run_length_switches(xs: list[int]) -> int:
    if not xs:
        return 0
    runs = 1
    for i in range(1, len(xs)):
        if xs[i] != xs[i - 1]:
            runs += 1
    return runs

@hotloop
def u60_23_clipped_diff_l1(a: list[int], b: list[int], cap: int) -> int:
    n = min(len(a), len(b))
    total = 0
    for i in range(n):
        d = a[i] - b[i]
        if d < 0:
            d = -d
        if d > cap:
            d = cap
        total += d
    return total

@hotloop
def u60_24_str_tag_score_map(scores: dict[str, float], tags: list[str], floor_v: float) -> float:
    best = floor_v
    for t in tags:
        v = scores.get(t, floor_v)
        if v > best:
            best = v
    return best

@hotloop
def u60_25_freq_indexed_strings(data: list[str], queries: list[str]) -> int:
    total = 0
    for i in range(len(queries)):
        q = queries[i]
        c = 0
        for j in range(len(data)):
            if data[j] == q:
                c += 1
        total += c
    return total

@hotloop
def u60_26_rolling_l2_window(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(w):
            sq += xs[i + j] ** 2
            s += xs[i + j]
        acc += sq + s
    return acc

@hotloop
def u60_27_crc_mix_loop(xs: list[int], seed: int) -> int:
    h = seed
    for x in xs:
        h = ((h ^ x) * 1099511628211) & 0x7FFFFFFFFFFFFFFF
    return h

@hotloop
def u60_28_two_pass_range_int(xs: list[int]) -> int:
    if not xs:
        return 0
    lo = xs[0]
    hi = xs[0]
    for x in xs:
        if x < lo:
            lo = x
        if x > hi:
            hi = x
    return hi - lo

@hotloop
def u60_29_whitespace_word_count(s: str) -> int:
    in_word = False
    count = 0
    for ch in s:
        if ch == " " or ch == "\n" or ch == "\t":
            in_word = False
        elif not in_word:
            in_word = True
            count += 1
    return count

@hotloop
def u60_30_dict_neg_mutated_copy(d: dict[str, int], keys: list[str]) -> int:
    local = dict(d)
    total = 0
    for k in keys:
        local[k] = local.get(k, 0) + 1
        total += local[k]
    return total

@hotloop
def u60_31_int_set_overlap_count(a: list[int], b: list[int]) -> int:
    c = 0
    for x in a:
        if x in b:
            c += 1
    return c

@hotloop
def u60_32_weighted_log_free_entropy(counts: list[int]) -> float:
    total = 0
    for c in counts:
        if c > 0:
            total += c
    if total == 0:
        return 0.0
    gini = 0.0
    ft = float(total)
    for c in counts:
        if c > 0:
            p = float(c) / ft
            gini += p * p
    return 1.0 - gini
"""

UNTOUCHED_IDS = tuple(f"u60_{i:02d}" for i in range(21, 33))


def test_alpha60_32_unfamiliar_functions(tmp_path: Path) -> None:
    import ast as _ast
    repo_root = str(Path(__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": repo_root,
        "PATH": os.path.dirname(sys.executable) + ":" + os.environ.get("PATH", ""),
    }
    # Try batch build of all non-negative-control functions first (fast), falling back per-function
    # only if needed. Keep u60_30 (expected rejection) isolated without editing frozen sources.
    tree = _ast.parse(MOD_SRC)
    fn_defs = {n.name: "@hotloop\n" + _ast.get_source_segment(MOD_SRC, n) for n in tree.body if isinstance(n, _ast.FunctionDef)}
    built_fns = {}
    rejected = []
    batch_names = [k for k in fn_defs if k != "u60_30_dict_neg_mutated_copy"]
    batch_src = "from hotloop import hotloop\nimport numpy as np\n\n" + "\n\n".join(fn_defs[k] for k in batch_names) + "\n"
    bdir = tmp_path / "u60_batch"
    bdir.mkdir()
    bp = bdir / "u60_batch.py"
    bp.write_text(batch_src, encoding="utf-8")
    bpr = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(bp), "--no-verify"],
        cwd=str(bdir), env=env, text=True, capture_output=True,
    )
    if bpr.returncode == 0:
        if str(bdir) not in sys.path:
            sys.path.insert(0, str(bdir))
        if "u60_batch" in sys.modules:
            del sys.modules["u60_batch"]
        bm = __import__("u60_batch")
        for fname in batch_names:
            built_fns[fname] = (getattr(bm, fname), True)
    else:
        for fname in batch_names:
            fdir = tmp_path / fname
            fdir.mkdir()
            fp = fdir / f"{fname}.py"
            fp.write_text(f"from hotloop import hotloop\nimport numpy as np\n\n{fn_defs[fname]}\n", encoding="utf-8")
            pr = subprocess.run(
                [sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"],
                cwd=str(fdir), env=env, text=True, capture_output=True,
            )
            if str(fdir) not in sys.path:
                sys.path.insert(0, str(fdir))
            if fname in sys.modules:
                del sys.modules[fname]
            m = __import__(fname)
            built_fns[fname] = (getattr(m, fname), pr.returncode == 0)
            if pr.returncode != 0:
                rejected.append(fname)
    # Build u60_30 separately (frozen intentional rejection control)
    ndir = tmp_path / "u60_30_dir"
    ndir.mkdir()
    np_ = ndir / "u60_30_mod.py"
    np_.write_text(f"from hotloop import hotloop\n\n{fn_defs['u60_30_dict_neg_mutated_copy']}\n", encoding="utf-8")
    npr = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(np_), "--no-verify"],
        cwd=str(ndir), env=env, text=True, capture_output=True,
    )
    if str(ndir) not in sys.path:
        sys.path.insert(0, str(ndir))
    if "u60_30_mod" in sys.modules:
        del sys.modules["u60_30_mod"]
    nm = __import__("u60_30_mod")
    built_fns["u60_30_dict_neg_mutated_copy"] = (nm.u60_30_dict_neg_mutated_copy, npr.returncode == 0)
    if npr.returncode != 0:
        rejected.append("u60_30_dict_neg_mutated_copy")

    rng = random.Random(6032)
    xf = [rng.uniform(-10.0, 10.0) for _ in range(120)]
    pf = [abs(rng.uniform(10.0, 200.0)) for _ in range(100)]
    xi = [rng.randint(-40, 40) for _ in range(120)]
    xi_small = [rng.randint(-5, 5) for _ in range(60)]
    corpus = [f"t{int(rng.paretovariate(1.5)) % 20}" for _ in range(120)]
    terms = [f"t{i % 25}" for i in range(45)]
    prices = {f"p{i}": round(float(i + 1) * 1.25, 2) for i in range(24)}
    items = [f"p{i % 24}" for i in range(80)]
    weights = {f"p{i}": i * 2 - 3 for i in range(24)}
    rates = {i: float(i) * 0.5 for i in range(32)}
    ids = [i % 36 for i in range(96)]
    allowed = [rng.randint(-20, 20) for _ in range(30)]
    text = ("Hello café नमस्ते 🚀 12345\tline\n" * 6)

    cases = [
        ("u60_01_ema_bias_corr", (xf, 0.2)),
        ("u60_02_rolling_var_pow2", (xi_small, 8)),
        ("u60_03_token_match_total", (corpus, terms)),
        ("u60_04_bool_event_tally", ([True, False, True] * 25, [True, False] * 15)),
        ("u60_05_price_table_value", (prices, items)),
        ("u60_06_symbol_weight_sum", (weights, items)),
        ("u60_07_dict_presence_count", (weights, items + ["miss"])),
        ("u60_08_sparse_lookup_dot", (rates, ids)),
        ("u60_09_shared_pred_mask_sum", (xi, 0)),
        ("u60_10_separate_bw_checksum", (xi,)),
        ("u60_11_clamp_energy_f64", (xf, -2.0, 2.0)),
        ("u60_12_zero_crossing_count", (xi,)),
        ("u60_13_peak_drawdown_bps", (pf,)),
        ("u60_14_prefix_above_sum", (xi_small, 0)),
        ("u60_15_periodic_bucket_sum", (500, 7, 3)),
        ("u60_16_count_non_ascii", (text,)),
        ("u60_17_redact_digits_keep_len", (text,)),
        ("u60_18_listcomp_sq_sum", (xi,)),
        ("u60_19_membership_filter_sum", (xi, allowed)),
        ("u60_20_haversine_step_check", (xf,)),
        ("u60_21_trapezoid_integral", (xf, 0.5)),
        ("u60_22_run_length_switches", (xi,)),
        ("u60_23_clipped_diff_l1", (xi, list(reversed(xi)), 15)),
        ("u60_24_str_tag_score_map", (prices, items + ["miss"], -1.0)),
        ("u60_25_freq_indexed_strings", (corpus, terms)),
        ("u60_26_rolling_l2_window", (xi_small, 8)),
        ("u60_27_crc_mix_loop", (xi, 42)),
        ("u60_28_two_pass_range_int", (xi,)),
        ("u60_29_whitespace_word_count", (text,)),
        ("u60_30_dict_neg_mutated_copy", (weights, items)),
        ("u60_31_int_set_overlap_count", (xi, allowed)),
        ("u60_32_weighted_log_free_entropy", ([0, 3, 5, 2, 10, 0, 7] * 8,)),
    ]
    assert len(cases) == 32
    assert sum(1 for n, _ in cases if n[:6] in UNTOUCHED_IDS) == 12

    native_count = 0
    for name, args in cases:
        fn, compiled = built_fns[name]
        got = fn(*args)
        exp = fn._original(*args)
        if isinstance(exp, float):
            assert abs(got - exp) <= 1e-9 * max(1.0, abs(exp)), f"{name}: {got} != {exp}"
        else:
            assert got == exp, f"{name}: {got} != {exp}"
        if compiled and fn._last_backend == "native":
            native_count += 1
    assert "u60_30_dict_neg_mutated_copy" in rejected or built_fns["u60_30_dict_neg_mutated_copy"][0]._last_backend != "native"
    assert native_count >= 24, f"expected >=24/32 default-native, got {native_count} (rejected={rejected})"
