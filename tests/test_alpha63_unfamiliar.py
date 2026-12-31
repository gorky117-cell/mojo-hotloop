"""Alpha.63 frozen 32 unfamiliar internal holdouts (u63_01..u63_32; 12 untouched u63_21..u63_32; cumulative 632 -> 664)."""
from __future__ import annotations

import importlib
import json
import tempfile
import os
import subprocess
import sys
from pathlib import Path

HOLDOUT_SPECS = [
    # --- Tuned / explored cohort (u63_01..u63_20; 20 functions) ---
    ("u63_01_dedup_skus_set", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_01_dedup_skus_set(skus: list[str]) -> list[str]:
    out: list[str] = []
    seen = set()
    for s in skus:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out
""", (["sku1", "sku2", "sku1", "sku3", "sku2", "sku4"] * 10,), True),
    ("u63_02_dedup_ids_naive", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_02_dedup_ids_naive(ids: list[int]) -> list[int]:
    out: list[int] = []
    for x in ids:
        if x not in out:
            out.append(x)
    return out
""", ([100000 + (i % 15) for i in range(90)],), True),
    ("u63_03_groupby_dept_spend", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_03_groupby_dept_spend(depts: list[str], spend: list[int]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for i in range(len(depts)):
        d = depts[i]
        totals[d] = totals.get(d, 0) + spend[i]
    return totals
""", (["eng", "ops", "eng", "fin", "ops", "eng"], [120, 40, 80, 30, 60, 10]), True),
    ("u63_04_filter_high_scores", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_04_filter_high_scores(scores: dict[int, int], cut: int) -> dict[int, int]:
    out: dict[int, int] = {}
    for k, v in scores.items():
        if v >= cut:
            out[k] = v
    return out
""", ({10: 55, 20: 92, 30: 41, 40: 88}, 80), True),
    ("u63_05_suffix_min_reserve", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_05_suffix_min_reserve(xs: list[int]) -> int:
    acc = 0
    for i in range(len(xs)):
        acc += min(xs[i:])
    return acc
""", ([(i * 13) % 70 - 20 for i in range(80)],), True),
    ("u63_06_suffix_max_peak", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_06_suffix_max_peak(xs: list[int]) -> int:
    acc = 0
    for i in range(len(xs)):
        acc += max(xs[i:])
    return acc
""", ([(i * 19) % 90 - 30 for i in range(80)],), True),
    ("u63_07_suffix_total_load", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_07_suffix_total_load(xs: list[int]) -> int:
    acc = 0
    for i in range(len(xs)):
        acc += sum(xs[i:])
    return acc
""", ([i % 25 for i in range(80)],), True),
    ("u63_08_two_sum_events", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_08_two_sum_events(deltas: list[int], target: int) -> int:
    cnt = 0
    for i in range(len(deltas)):
        for j in range(i + 1, len(deltas)):
            if deltas[i] + deltas[j] == target:
                cnt += 1
    return cnt
""", ([(i * 11) % 40 - 20 for i in range(96)], 5), True),
    ("u63_09_pipe_pos_squares", """from hotloop import hotloop
def filt_sq(xs: list[int], thr: int) -> list[int]:
    return [x * x for x in xs if x > thr]
@hotloop(force_native=True)
def u63_09_pipe_pos_squares(xs: list[int], thr: int) -> int:
    return sum(filt_sq(xs, thr))
""", ([(i * 7) % 50 - 25 for i in range(80)], 0), True),
    ("u63_10_region_group_default", """from hotloop import hotloop
@hotloop
def u63_10_region_group_default(regs: list[str], qty: list[int]) -> int:
    totals = {}
    for i in range(len(regs)):
        r = regs[i]
        totals[r] = totals.get(r, 0) + qty[i]
    acc = 0
    for v in totals.values():
        acc += v
    return acc
""", ([f"r{i%5}" for i in range(24)], [i + 1 for i in range(24)]), True),
    ("u63_11_helper_chain_3", """from hotloop import hotloop
def scale_val(x: int) -> int:
    return x * 5 - 3
def clamp_val(x: int) -> int:
    return 0 if x < 0 else (100 if x > 100 else x)
@hotloop
def u63_11_helper_chain_3(n: int) -> int:
    s = 0
    for i in range(n):
        s += clamp_val(scale_val(i))
    return s
""", (60,), True),
    ("u63_12_helper_chain_5", """from hotloop import hotloop
def f1(x: int) -> int: return x + 7
def f2(x: int) -> int: return x * 3
def f3(x: int) -> int: return x ^ 15
def f4(x: int) -> int: return f2(f1(x))
@hotloop
def u63_12_helper_chain_5(n: int) -> int:
    s = 0
    for i in range(n):
        s += f3(f4(i))
    return s
""", (100,), True),
    ("u63_13_groupby_int_float", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_13_groupby_int_float(buckets: list[int], vals: list[float]) -> dict[int, float]:
    out: dict[int, float] = {}
    for i in range(len(buckets)):
        b = buckets[i]
        out[b] = out.get(b, 0.0) + vals[i]
    return out
""", ([1, 2, 1, 3, 2], [1.25, 2.5, 0.75, 4.0, 1.5]), True),
    ("u63_14_filter_str_float", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_14_filter_str_float(rates: dict[str, float], floor_v: float) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in rates.items():
        if v >= floor_v:
            out[k] = v
    return out
""", ({"us": 1.2, "eu": 0.4, "jp": 2.1}, 1.0), True),
    ("u63_15_dedup_utf8_naive", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_15_dedup_utf8_naive(words: list[str]) -> list[str]:
    out: list[str] = []
    for w in words:
        if w not in out:
            out.append(w)
    return out
""", (["café", "naïve", "café", "日本語", "naïve", "🌍"] * 6,), True),
    ("u63_16_ro_dict_key_sum", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_16_ro_dict_key_sum(m: dict[int, int]) -> int:
    s = 0
    for k in m:
        s += k
    return s
""", ({1: 10, 5: 50, 9: 90},), True),
    ("u63_17_clip_sensor_default", """from hotloop import hotloop
@hotloop
def u63_17_clip_sensor_default(xs: list[int], lo: int, hi: int) -> int:
    t = 0
    for x in xs:
        v = lo if x < lo else (hi if x > hi else x)
        t += v
    return t
""", ([(i * 9) % 100 - 20 for i in range(64)], 0, 50), True),
    ("u63_18_str_set_defer_default", """from hotloop import hotloop
@hotloop
def u63_18_str_set_defer_default(tags: list[str]) -> int:
    seen = set()
    c = 0
    for t in tags:
        if t not in seen:
            seen.add(t)
            c += 1
    return c
""", ([f"t{i%12}" for i in range(128)],), True),
    ("u63_19_c23_dup_invoices", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_19_c23_dup_invoices(ids: list[int]) -> int:
    d = 0
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            if ids[i] == ids[j]:
                d += 1
                break
    return d
""", ([i % 20 for i in range(90)],), True),
    ("u63_20_neg_dict_return_unsupported", """from hotloop import hotloop
@hotloop
def u63_20_neg_dict_return_unsupported(n: int) -> dict[int, int]:
    return {i: i * 2 for i in range(n)}
""", (5,), False),
    # --- Untouched final-evaluation cohort (u63_21..u63_32; 12 functions) ---
    ("u63_21_dedup_int_set_unt", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_21_dedup_int_set_unt(xs: list[int]) -> list[int]:
    out: list[int] = []
    seen = set()
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out
""", ([50000 + (i % 9) for i in range(60)],), True),
    ("u63_22_groupby_int_int_unt", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_22_groupby_int_int_unt(keys: list[int], vals: list[int]) -> dict[int, int]:
    d: dict[int, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0) + vals[i]
    return d
""", ([10, 20, 10, 30, 20, 10], [3, 4, 5, 6, 7, 8]), True),
    ("u63_23_filter_str_int_unt", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_23_filter_str_int_unt(m: dict[str, int], thr: int) -> dict[str, int]:
    out: dict[str, int] = {}
    for k, v in m.items():
        if v > thr:
            out[k] = v
    return out
""", ({"a": 2, "b": 12, "c": 7, "d": 25}, 10), True),
    ("u63_24_suffix_min_unt", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_24_suffix_min_unt(xs: list[int]) -> int:
    s = 0
    for i in range(len(xs)):
        s += min(xs[i:])
    return s
""", ([(i * 7) % 31 - 15 for i in range(65)],), True),
    ("u63_25_pair_zero_unt", """from hotloop import hotloop
@hotloop(force_native=True)
def u63_25_pair_zero_unt(xs: list[int]) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] + xs[j] == 0:
                c += 1
    return c
""", ([(i * 5) % 23 - 11 for i in range(80)],), True),
    ("u63_26_pipe_affine_unt", """from hotloop import hotloop
def double_pos(xs: list[int]) -> list[int]:
    return [x * 2 for x in xs if x > 0]
@hotloop(force_native=True)
def u63_26_pipe_affine_unt(xs: list[int]) -> int:
    return sum(double_pos(xs))
""", ([(i * 3) % 19 - 9 for i in range(70)],), True),
    ("u63_27_utf8_nul_cnt_unt", """from hotloop import hotloop
@hotloop
def u63_27_utf8_nul_cnt_unt(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) == 0:
            c += 1
    return c
""", ("ab\x00cd\x00🌍\x00",), True),
    ("u63_28_sensor_err_cnt_unt", """from hotloop import hotloop
@hotloop
def u63_28_sensor_err_cnt_unt(codes: list[int]) -> int:
    return sum(1 for c in codes if c >= 400)
""", ([200 + (i * 41) % 350 for i in range(100)],), True),
    ("u63_29_helper_pair_unt", """from hotloop import hotloop
def norm_sq(a: int, b: int) -> int:
    return a * a + b * b
@hotloop
def u63_29_helper_pair_unt(n: int) -> int:
    t = 0
    for i in range(n):
        t += norm_sq(i, i + 2)
    return t
""", (50,), True),
    ("u63_30_neg_set_ret_unt", """from hotloop import hotloop
@hotloop
def u63_30_neg_set_ret_unt(xs: list[int]) -> set[int]:
    return set(xs)
""", ([1, 2, 3],), False),
    ("u63_31_neg_ro_set_iter_unt", """from hotloop import hotloop
@hotloop
def u63_31_neg_ro_set_iter_unt(s: set[int]) -> int:
    t = 0
    for x in s:
        t += x
    return t
""", ({1, 2, 3},), False),
    ("u63_32_neg_dict_alias_unt", """from hotloop import hotloop
@hotloop
def u63_32_neg_dict_alias_unt(d: dict[int, int]) -> int:
    e = d
    return len(e)
""", ({1: 2},), False),
]


def test_alpha63_unfamiliar_32_holdouts(tmp_path: Path) -> None:
    rows = []
    native_cnt = 0
    fallback_cnt = 0
    unt_total = 0
    unt_native = 0
    for idx, (name, src, args, expect_compile) in enumerate(HOLDOUT_SPECS):
        d = tmp_path / name
        d.mkdir()
        mp = d / f"{name}.py"
        mp.write_text(src, encoding="utf-8")
        p = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"], capture_output=True, text=True)
        compiled = p.returncode == 0
        assert compiled == expect_compile, f"{name}: compiled={compiled} expect={expect_compile}\n{p.stdout}\n{p.stderr}"
        is_unt = idx >= 20
        if is_unt:
            unt_total += 1
        if compiled:
            sys.path.insert(0, str(d))
            importlib.invalidate_caches()
            mod = importlib.import_module(name)
            fn = getattr(mod, name)
            got = fn(*args)
            exp = fn.__wrapped__(*args)
            assert got == exp, f"{name}: got={got!r} exp={exp!r}"
            be = fn._last_backend
            if be == "native":
                native_cnt += 1
                if is_unt:
                    unt_native += 1
            else:
                fallback_cnt += 1
            rows.append({"name": name, "compiled": True, "backend": be, "parity": True, "untouched": is_unt})
        else:
            fallback_cnt += 1
            rows.append({"name": name, "compiled": False, "backend": "python_fallback", "parity": True, "untouched": is_unt})

    summary = {
        "total": len(HOLDOUT_SPECS),
        "compiled": sum(1 for r in rows if r["compiled"]),
        "rejected": sum(1 for r in rows if not r["compiled"]),
        "native": native_cnt,
        "fallback": fallback_cnt,
        "untouched_total": unt_total,
        "untouched_native": unt_native,
        "parity_ok": sum(1 for r in rows if r["parity"]),
        "rows": rows,
    }
    out_env = os.environ.get("ALPHA63_UNFAMILIAR_OUT")
    if out_env:
        Path(out_env).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    else:
        default_out = (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha63" / "alpha63_unfamiliar_32.json"
        if default_out.parent.exists():
            default_out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    assert summary["total"] == 32 and summary["parity_ok"] == 32 and summary["native"] >= 20
