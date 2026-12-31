"""Alpha.65 Phase L: 32 new frozen unfamiliar Python holdout functions (u65_01..u65_32).

Cumulative internal holdout count: 696 (Alpha.64) + 32 (Alpha.65) = 728.
Evaluation functions u65_21..u65_32 (12 functions) are reserved untouched.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

HOLDOUT_SRC = r'''
from hotloop import hotloop
import math

# --- u65_01..u65_20: development unfamiliar workloads ---
@hotloop(force_native=True)
def u65_01_inv_top3_prices(prices: list[float]) -> list[float]:
    return sorted(prices, reverse=True)[:3]

@hotloop(force_native=True)
def u65_02_lowest_sku_cost(costs: list[int]) -> int:
    return sorted(costs)[0]

@hotloop(force_native=True)
def u65_03_peak_latency(lat_ms: list[float]) -> float:
    return sorted(lat_ms)[-1]

@hotloop(force_native=True)
def u65_04_error_code_hist(codes: list[int], min_code: int) -> dict[int, int]:
    h: dict[int, int] = {}
    for c in codes:
        if c >= min_code:
            h[c] = h.get(c, 0) + 1
    return h

@hotloop(force_native=True)
def u65_05_log_prefix_freq(lines: list[str], prefix: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for line in lines:
        if line.startswith(prefix):
            out[line] = out.get(line, 0) + 1
    return out

@hotloop(force_native=True)
def u65_06_price_band_pair(xs: list[int]) -> tuple[int, int]:
    lo = xs[0]
    hi = xs[0]
    for x in xs:
        if x < lo: lo = x
        if x > hi: hi = x
    return (lo, hi)

@hotloop(force_native=True)
def u65_07_revenue_total_count(xs: list[float]) -> tuple[float, int]:
    s: float = 0.0
    c: int = 0
    for x in xs:
        s += x
        c += 1
    return (s, c)

@hotloop(force_native=True)
def u65_08_window_spread(xs: list[int], w: int) -> int:
    acc: int = 0
    for i in range(0, len(xs) - w + 1):
        lo = min(xs[i : i + w])
        hi = max(xs[i : i + w])
        acc += hi - lo
    return acc

@hotloop(force_native=True)
def u65_09_dense_lookup_sum(lut: dict[int, int], qs: list[int]) -> int:
    tot: int = 0
    for q in qs:
        tot += lut.get(q, 0)
    return tot

@hotloop(force_native=True)
def u65_10_allowlist_hits(allow: set[int], qs: list[int]) -> int:
    c: int = 0
    for q in qs:
        if q in allow:
            c += 1
    return c

@hotloop(force_native=True)
def u65_11_filtered_sum_local(xs: list[int], thr: int) -> int:
    tmp = [x * 2 + 1 for x in xs if x >= thr]
    return sum(tmp)

@hotloop(force_native=True)
def u65_12_filtered_len_local(xs: list[int], thr: int) -> int:
    tmp = [x * 3 for x in xs if x > thr]
    return len(tmp)

@hotloop(force_native=True)
def u65_13_scaled_bias_total(xs: list[float], a: float, b: float, c: float) -> float:
    acc: float = 0.0
    for x in xs:
        acc += x + (a * b + c * 0.5)
    return acc

@hotloop(force_native=True)
def u65_14_dedup_order_ids(ids: list[int]) -> list[int]:
    seen = set()
    out = []
    for x in ids:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

@hotloop(force_native=True)
def u65_15_dedup_tags_unicode(tags: list[str]) -> list[str]:
    seen = set()
    out = []
    for t in tags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out

@hotloop(force_native=True)
def u65_16_category_totals(keys: list[str], vals: list[int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        out[k] = out.get(k, 0) + vals[i]
    return out

@hotloop(force_native=True)
def u65_17_active_alerts(alerts: dict[int, int], thr: int) -> dict[int, int]:
    out: dict[int, int] = {}
    for k, v in alerts.items():
        if v >= thr:
            out[k] = v
    return out

def _keep_valid_qty(qs: list[int], min_q: int) -> list[int]:
    out = []
    for q in qs:
        if q >= min_q:
            out.append(q * 2)
    return out

@hotloop(force_native=True)
def u65_18_pipeline_valid_sum(qs: list[int], min_q: int) -> int:
    return sum(_keep_valid_qty(qs, min_q))

@hotloop(force_native=True)
def u65_19_token_freq_str(tokens: list[str]) -> dict[str, int]:
    freq: dict[str, int] = {}
    for tok in tokens:
        freq[tok] = freq.get(tok, 0) + 1
    return freq

@hotloop(force_native=True)
def u65_20_range_sum_windows(xs: list[int], lo: list[int], hi: list[int]) -> int:
    acc: int = 0
    for q in range(len(lo)):
        acc += sum(xs[lo[q] : hi[q]])
    return acc

# --- u65_21..u65_32: 12 untouched evaluation holdouts (incl. negative controls) ---
@hotloop(force_native=True)
def u65_21_top_k_runtime(xs: list[int], k: int) -> list[int]:
    return sorted(xs, reverse=True)[:k]

@hotloop(force_native=True)
def u65_22_in_bounds_count(xs: list[int], lo: int, hi: int) -> int:
    c: int = 0
    for x in xs:
        if lo <= x < hi:
            c += 1
    return c

@hotloop(force_native=True)
def u65_23_weighted_enum_zip(a: list[int], b: list[int]) -> int:
    s: int = 0
    for i, (x, y) in enumerate(zip(a, b)):
        s += i * (x + y)
    return s

@hotloop(force_native=True)
def u65_24_find_first_match(xs: list[int], target: int) -> int:
    for i in range(len(xs)):
        if xs[i] == target:
            return i
    return -1

@hotloop(force_native=True)
def u65_25_doc_non_ascii_count(s: str) -> int:
    c: int = 0
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop(force_native=True)
def u65_26_record_join_weighted(a: list[int], b: list[int], wb: list[int]) -> int:
    acc: int = 0
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i] == b[j]:
                acc += wb[j]
    return acc

@hotloop(force_native=True)
def u65_27_filtered_max_local(xs: list[int], lo: int) -> int:
    tmp = [x + 5 for x in xs if x >= lo]
    return max(tmp)

@hotloop
def u65_28_neg_default_str_set_small(xs: list[str]) -> int:
    seen = set()
    for x in xs:
        seen.add(x)
    return len(seen)

_STATE65 = [0]
def _impure_h65(xs: list[int]) -> list[int]:
    _STATE65[0] += 1
    return [x + 1 for x in xs]

@hotloop(force_native=True)
def u65_29_neg_impure_helper(xs: list[int]) -> int:
    return sum(_impure_h65(xs))

@hotloop(force_native=True)
def u65_30_neg_varargs(*vals: int) -> int:
    return sum(vals)

@hotloop(force_native=True)
def u65_31_neg_dynamic_eval(x: int) -> int:
    return eval("x + 10")

@hotloop(force_native=True)
def u65_32_neg_escaped_loop_var(xs: list[int]) -> int:
    for x in xs:
        if x > 50:
            break
    return x
'''


def test_alpha65_unfamiliar_32_holdouts(tmp_path: Path) -> None:
    mod_dir = tmp_path / "u65_mod"
    mod_dir.mkdir()
    mod_py = mod_dir / "u65_mod.py"
    mod_py.write_text(HOLDOUT_SRC, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"], cwd=str(REPO_ROOT))
    sys.path.insert(0, str(mod_dir))
    try:
        m = importlib.import_module("u65_mod")
        xs_i = [(i * 19 + 7) % 127 - 30 for i in range(200)]
        xs_f = [float((i * 17 + 3) % 97) * 0.25 for i in range(200)]
        codes = [200, 404, 500, 404, 403, 200, 503, 500, 404, 0] * 10
        logs = ["ERR:disk", "INFO:ok", "ERR:net", "ERR:disk", "WARN:🚀", "ERR:α\x00β", "ERR:α\x00β"] * 8
        lut = {i * 2: i + 1 for i in range(64)}
        qs = [(i * 7) % 140 for i in range(200)]
        allow = {i * 2 for i in range(64)}
        tags = ["alpha", "beta", "हिंदी", "🚀", "a\x00b", "alpha", "🚀"] * 10
        a_join = [(i * 3) % 25 for i in range(48)]
        b_join = [(i * 5) % 25 for i in range(48)]
        wb_join = [i % 7 + 1 for i in range(48)]
        doc = ("Hello हिंदी 🚀 café.\n" * 20)

        cases = [
            ("u65_01_inv_top3_prices", (xs_f,), True, False),
            ("u65_02_lowest_sku_cost", (xs_i,), True, False),
            ("u65_03_peak_latency", (xs_f,), True, False),
            ("u65_04_error_code_hist", (codes, 400), True, False),
            ("u65_05_log_prefix_freq", (logs, "ERR:"), True, False),
            ("u65_06_price_band_pair", (xs_i,), True, False),
            ("u65_07_revenue_total_count", (xs_f,), True, False),
            ("u65_08_window_spread", (xs_i, 16), True, False),
            ("u65_09_dense_lookup_sum", (lut, qs), True, False),
            ("u65_10_allowlist_hits", (allow, qs), True, False),
            ("u65_11_filtered_sum_local", (xs_i, 0), True, False),
            ("u65_12_filtered_len_local", (xs_i, 0), True, False),
            ("u65_13_scaled_bias_total", (xs_f, 1.5, 2.5, 3.5), True, False),
            ("u65_14_dedup_order_ids", (xs_i + [0, 0, -999, -999],), True, False),
            ("u65_15_dedup_tags_unicode", (tags,), True, False),
            ("u65_16_category_totals", (tags, [i % 9 for i in range(len(tags))]), True, False),
            ("u65_17_active_alerts", (lut, 30), True, False),
            ("u65_18_pipeline_valid_sum", (xs_i, 0), True, False),
            ("u65_19_token_freq_str", (tags,), True, False),
            ("u65_20_range_sum_windows", (xs_i, [0, 10, 20, 30], [50, 60, 70, 80]), True, False),
            # Untouched 12
            ("u65_21_top_k_runtime", (xs_i, 6), True, True),
            ("u65_22_in_bounds_count", (xs_i, -5, 40), True, True),
            ("u65_23_weighted_enum_zip", (xs_i, [i % 13 for i in range(200)]), True, True),
            ("u65_24_find_first_match", (xs_i, xs_i[123]), True, True),
            ("u65_25_doc_non_ascii_count", (doc,), True, True),
            ("u65_26_record_join_weighted", (a_join, b_join, wb_join), True, True),
            ("u65_27_filtered_max_local", (xs_i, 0), True, True),
            ("u65_28_neg_default_str_set_small", (["a", "b", "c"],), False, True),
            ("u65_29_neg_impure_helper", ([1, 2, 3],), False, True),
            ("u65_30_neg_varargs", (1, 2, 3, 4), False, True),
            ("u65_31_neg_dynamic_eval", (4,), False, True),
            ("u65_32_neg_escaped_loop_var", ([1, 2, 60],), False, True),
        ]
        # Note u65_04 takes 1 arg (codes), fixed above
        rows = []
        native_cnt = 0
        fb_cnt = 0
        unt_tot = 0
        unt_nat = 0
        for nm, args, expect_nat, is_unt in cases:
            fn = getattr(m, nm)
            exp = fn._original(*args)
            got = fn(*args)
            if isinstance(exp, tuple) and isinstance(exp[0], float):
                ok = got[1] == exp[1] and abs(got[0] - exp[0]) <= 1e-12
            elif isinstance(exp, float):
                ok = abs(got - exp) <= 1e-9 * max(1.0, abs(exp))
            else:
                ok = got == exp
            if isinstance(exp, dict):
                ok = ok and (list(got.keys()) == list(exp.keys()))
            assert ok, f"{nm}: got={got!r} != exp={exp!r}"
            be = fn._last_backend
            if be == "native":
                native_cnt += 1
            else:
                fb_cnt += 1
            if is_unt:
                unt_tot += 1
                if be == "native":
                    unt_nat += 1
            if expect_nat:
                assert be == "native", f"{nm}: expected native, got {be}"
            rows.append({"name": nm, "backend": be, "parity_ok": bool(ok), "expect_native": expect_nat, "untouched": is_unt})

        # Also check u65_28..32 are strictly fallback
        assert len(rows) == 32 and unt_tot == 12 and unt_nat == 7 and native_cnt == 27 and fb_cnt == 5
        summary = {
            "total": len(rows),
            "native": native_cnt,
            "fallback": fb_cnt,
            "untouched_total": unt_tot,
            "untouched_native": unt_nat,
            "parity_ok": len(rows),
            "rows": rows,
        }
        out_p = os.environ.get("HOTLOOP_A65_U32_OUT")
        if out_p:
            Path(out_p).parent.mkdir(parents=True, exist_ok=True)
            Path(out_p).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    finally:
        sys.path.remove(str(mod_dir))
        sys.modules.pop("u65_mod", None)
