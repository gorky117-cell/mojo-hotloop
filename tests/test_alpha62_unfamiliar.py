"""Alpha.62 frozen 32 unfamiliar real-world-style holdouts (u62_01..u62_32; 600 -> 632 cumulative internal).

NOTE: Internal holdouts do NOT satisfy M1 independent external developer validation.
u62_21..u62_32 (12 functions) are reserved untouched evaluation holdouts.
"""
from __future__ import annotations

import copy
import json
import tempfile
import os
import subprocess
import sys
from pathlib import Path

from hotloop import hotloop


# --- Tuned/development cohort (u62_01..u62_20) ---

@hotloop
def u62_01_unique_order_ids(ids: list[int]) -> int:
    seen = set()
    for oid in ids:
        seen.add(oid)
    return len(seen)


@hotloop
def u62_02_unique_tags_utf8(tags: list[str]) -> int:
    seen = set()
    c = 0
    for t in tags:
        if t not in seen:
            seen.add(t)
            c += 1
    return c


@hotloop(force_native=True)
def u62_03_price_lookup_sum(prices: dict[str, float], tax: float) -> float:
    tot = 0.0
    for sku, p in prices.items():
        if len(sku) >= 2:
            tot += p * (1.0 + tax)
    return tot


@hotloop(force_native=True)
def u62_04_inventory_key_sum(stock: dict[int, int]) -> int:
    s = 0
    for k in stock.keys():
        if k > 0:
            s += k
    return s


@hotloop(force_native=True)
def u62_05_score_values_avg(scores: dict[str, int]) -> float:
    n = len(scores)
    if n == 0:
        return 0.0
    tot = 0
    for v in scores.values():
        tot += v
    return tot / n


@hotloop(force_native=True)
def u62_06_weighted_bucket_total(weights: dict[int, float]) -> float:
    acc = 0.0
    for k, w in weights.items():
        acc += k * w
    return acc


@hotloop
def u62_07_energy_norm_sq(samples: list[float]) -> float:
    s = 0.0
    for x in samples:
        s += x * x
    return s


@hotloop
def u62_08_signal_threshold_energy(samples: list[int], gate: int) -> int:
    return sum([x * x for x in samples if x >= gate])


@hotloop
def u62_09_batch_span_sum(readings: list[int]) -> int:
    lo = min(readings)
    hi = max(readings)
    s = sum(readings)
    return (hi - lo) + s


@hotloop
def u62_10_clipped_sensor_total(readings: list[int], lo: int, hi: int) -> int:
    tot = 0
    for r in readings:
        v = lo if r < lo else (hi if r > hi else r)
        tot += v
    return tot


@hotloop(force_native=True)
def u62_11_running_floor_sum(prices: list[int]) -> int:
    tot = 0
    for i in range(1, len(prices) + 1):
        tot += min(prices[:i])
    return tot


@hotloop(force_native=True)
def u62_12_running_peak_sum(temps: list[int]) -> int:
    tot = 0
    for i in range(len(temps)):
        tot += max(temps[:i + 1])
    return tot


@hotloop(force_native=True)
def u62_13_dup_event_ids(events: list[int]) -> int:
    dups = 0
    for i in range(len(events)):
        for j in range(i + 1, len(events)):
            if events[i] == events[j]:
                dups += 1
                break
    return dups


@hotloop(force_native=True)
def u62_14_dup_usernames(names: list[str]) -> int:
    dups = 0
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            if names[i] == names[j]:
                dups += 1
                break
    return dups


@hotloop
def u62_15_group_region_qty(regions: list[str], qty: list[int]) -> int:
    totals = {}
    for i in range(len(regions)):
        r = regions[i]
        totals[r] = totals.get(r, 0) + qty[i]
    acc = 0
    for v in totals.values():
        acc += v
    return acc


@hotloop
def u62_16_multilingual_nonascii_cnt(text: str) -> int:
    c = 0
    for ch in text:
        if ord(ch) > 127:
            c += 1
    return c


@hotloop
def u62_17_nested_grid_sum(n: int, m: int) -> int:
    return sum(i * 3 + j for i in range(n) for j in range(m) if (i + j) % 2 == 0)


@hotloop
def u62_18_banner_repeat_len(token: str, n: int) -> int:
    return len(token * n)


@hotloop
def u62_19_doc_span_distance(doc: str, open_m: str, close_m: str) -> int:
    a = doc.find(open_m)
    if a < 0:
        return -1
    b = doc.find(close_m, a + len(open_m))
    return -1 if b < 0 else b - a


@hotloop
def u62_20_neg_set_mixed_bool(xs: list[int]) -> int:
    seen = set()
    seen.add(1)
    seen.add(False)
    return len(seen)


# --- Untouched evaluation cohort (u62_21..u62_32; 12 functions) ---

@hotloop
def u62_21_log_error_ratio(codes: list[int]) -> int:
    return sum(1 for c in codes if c >= 500)


@hotloop
def u62_22_unique_customer_hashes(hashes: list[int]) -> int:
    seen = set()
    for h in hashes:
        if h >= 0:
            seen.add(h)
    return len(seen)


@hotloop(force_native=True)
def u62_23_ledger_entry_sum(entries: dict[str, int]) -> int:
    tot = 0
    for k, v in entries.items():
        if k.startswith("cr_"):
            tot += v
    return tot


@hotloop(force_native=True)
def u62_24_positive_dict_vals(m: dict[int, float]) -> float:
    acc = 0.0
    for v in m.values():
        if v > 0.0:
            acc += v
    return acc


@hotloop
def u62_25_linear_affine_sum(xs: list[int], lo: int) -> int:
    return sum([x * 3 - 2 for x in xs if x > lo])


@hotloop
def u62_26_float_weighted_bias(xs: list[float]) -> float:
    acc = 0.0
    for i in range(len(xs)):
        acc += xs[i] * 0.25
    return acc


@hotloop(force_native=True)
def u62_27_prefix_min_budget(costs: list[int]) -> int:
    s = 0
    for i in range(1, len(costs) + 1):
        s += min(costs[:i])
    return s


@hotloop(force_native=True)
def u62_28_dup_sku_codes(skus: list[str]) -> int:
    c = 0
    for i in range(len(skus)):
        for j in range(i + 1, len(skus)):
            if skus[i] == skus[j]:
                c += 1
                break
    return c


@hotloop
def u62_29_unicode_nul_safe_cnt(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) == 0:
            c += 1
    return c


@hotloop
def u62_30_neg_ro_dict_mutate(d: dict[str, int]) -> int:
    d["x"] = 1
    return len(d)


@hotloop
def u62_31_neg_ro_dict_escape(d: dict[int, int]) -> int:
    alias = d
    return len(alias)


@hotloop
def u62_32_neg_set_shadow_alias(xs: list[int]) -> int:
    seen = set()
    for x in xs:
        seen.add(x)
    ref = seen
    return len(ref)


CASES = [
    (u62_01_unique_order_ids, ([10, 20, 10, 30, 20, 40],)),
    (u62_02_unique_tags_utf8, (["alpha", "हिंदी", "beta", "हिंदी", "alpha"],)),
    (u62_03_price_lookup_sum, ({"A1": 10.0, "X": 5.0, "B22": 20.5}, 0.1)),
    (u62_04_inventory_key_sum, ({-3: 10, 4: 1, 7: 2, 0: 9},)),
    (u62_05_score_values_avg, ({"a": 10, "b": 20, "c": 30},)),
    (u62_06_weighted_bucket_total, ({1: 2.5, 4: -0.5, 10: 1.25},)),
    (u62_07_energy_norm_sq, ([float(i % 17) * 0.5 for i in range(400)],)),
    (u62_08_signal_threshold_energy, ([(i * 7) % 50 - 25 for i in range(400)], 0)),
    (u62_09_batch_span_sum, ([(i * 11) % 73 - 30 for i in range(300)],)),
    (u62_10_clipped_sensor_total, ([-5, 0, 3, 12, 7], 0, 10)),
    (u62_11_running_floor_sum, ([9, 4, 6, 2, 8, 1, 5],)),
    (u62_12_running_peak_sum, ([2, 5, 3, 8, 4, 9],)),
    (u62_13_dup_event_ids, ([i % 23 for i in range(150)],)),
    (u62_14_dup_usernames, ([f"u{i % 17}" for i in range(120)],)),
    (u62_15_group_region_qty, (["north", "south", "north", "east"], [5, 3, 7, 2])),
    (u62_16_multilingual_nonascii_cnt, ("hello हिंदी café 🌍 world",)),
    (u62_17_nested_grid_sum, (20, 15)),
    (u62_18_banner_repeat_len, ("=-", 12)),
    (u62_19_doc_span_distance, ("abc <tag>payload</tag> def", "<tag>", "</tag>")),
    (u62_20_neg_set_mixed_bool, ([1, 2, 3],)),
    (u62_21_log_error_ratio, ([200, 500, 404, 503, 200, 502],)),
    (u62_22_unique_customer_hashes, ([1, -2, 3, 1, -5, 4, 3],)),
    (u62_23_ledger_entry_sum, ({"cr_1": 100, "db_1": 50, "cr_2": 250},)),
    (u62_24_positive_dict_vals, ({1: -2.0, 2: 3.5, 3: 0.0, 4: 1.25},)),
    (u62_25_linear_affine_sum, ([(i * 9) % 61 - 30 for i in range(400)], -5)),
    (u62_26_float_weighted_bias, ([float(i % 29) * 0.5 for i in range(400)],)),
    (u62_27_prefix_min_budget, ([20, 15, 18, 12, 14, 10],)),
    (u62_28_dup_sku_codes, ([f"SKU-{i % 13}" for i in range(120)],)),
    (u62_29_unicode_nul_safe_cnt, ("a\x00b\x00\x00हिंदी",)),
    (u62_30_neg_ro_dict_mutate, ({"a": 1},)),
    (u62_31_neg_ro_dict_escape, ({1: 2},)),
    (u62_32_neg_set_shadow_alias, ([1, 2, 1],)),
]


def test_alpha62_32_unfamiliar_functions(tmp_path: Path) -> None:
    import importlib, inspect
    rows = []
    rejected = []
    for fn, args in CASES:
        nm = fn.__name__
        d = tmp_path / nm
        d.mkdir()
        fp = d / f"{nm}.py"
        src = "from hotloop import hotloop\n\n" + inspect.getsource(fn)
        fp.write_text(src, encoding="utf-8")
        br = subprocess.run(
            [sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"],
            capture_output=True, text=True,
        )
        compiled = (br.returncode == 0)
        if not compiled:
            rejected.append(nm)
        sys.path.insert(0, str(d))
        try:
            mod = importlib.import_module(nm)
            mfn = getattr(mod, nm)
            got = mfn(*copy.deepcopy(args))
            exp = mfn._original(*copy.deepcopy(args))
            be = mfn._last_backend
        finally:
            sys.path.remove(str(d))
            sys.modules.pop(nm, None)
        if isinstance(exp, float):
            assert abs(got - exp) <= 1e-9 * max(1.0, abs(exp)), (nm, got, exp)
        else:
            assert got == exp, (nm, got, exp)
        rows.append({"name": nm, "compiled": compiled, "backend": be, "parity": True})
    for neg_nm in ("u62_20_neg_set_mixed_bool", "u62_30_neg_ro_dict_mutate", "u62_31_neg_ro_dict_escape", "u62_32_neg_set_shadow_alias"):
        r = next(x for x in rows if x["name"] == neg_nm)
        assert not r["compiled"] and r["backend"] != "native", r
    assert len(rows) == 32
    out_ledger = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha62" / "alpha62_unfamiliar_32.json"
    if out_ledger.parent.exists():
        untouched = [r for r in rows if int(r["name"].split("_")[1]) >= 21]
        out_ledger.write_text(
            json.dumps(
                {
                    "total": len(rows),
                    "native": sum(1 for r in rows if r["backend"] == "native"),
                    "fallback": sum(1 for r in rows if r["backend"] != "native"),
                    "untouched_total": len(untouched),
                    "untouched_native": sum(1 for r in untouched if r["backend"] == "native"),
                    "parity_ok": sum(1 for r in rows if r["parity"]),
                    "rows": rows,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
