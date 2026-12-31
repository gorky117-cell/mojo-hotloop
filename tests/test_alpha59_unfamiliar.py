"""Alpha.59 Phase J: 32 genuinely new unfamiliar Python functions (504 -> 536 cumulative).

Frozen BEFORE any Alpha.59 tuning:
- u59_01 .. u59_24: general unfamiliar development holdouts
- u59_25 .. u59_32: separate untouched evaluation subset (never tuned for)
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

UNTOUCHED_SUBSET = (
    "u59_25_untouched_csv_numeric_sum",
    "u59_26_untouched_hinglish_marker_count",
    "u59_27_untouched_band_energy_delta",
    "u59_28_untouched_pair_xor_checksum",
    "u59_29_untouched_dict_if_weighted_err",
    "u59_30_untouched_emoji_span_count",
    "u59_31_untouched_prefix_above_count",
    "u59_32_untouched_np_ema_bias",
)

SOURCE_CODE = '''from hotloop import hotloop
import math
import numpy as np

# --- Document / RAG / Cleaning (1-4) ---
@hotloop(force_native=True)
def u59_01_markdown_heading_lines(doc: str) -> int:
    count = 0
    at_line_start = True
    for ch in doc:
        if at_line_start and ch == "#":
            count += 1
        at_line_start = (ch == "\\n")
    return count

@hotloop(force_native=True)
def u59_02_collapse_spaces_len(text: str) -> int:
    out_len = 0
    prev_sp = False
    for ch in text:
        if ch == " " or ch == "\\t":
            if not prev_sp:
                out_len += 1
            prev_sp = True
        else:
            out_len += 1
            prev_sp = False
    return out_len

@hotloop(force_native=True)
def u59_03_rag_keyword_hits(text: str, kws: list[str]) -> int:
    total = 0
    for kw in kws:
        if kw in text:
            total += 1
    return total

@hotloop(force_native=True)
def u59_04_slug_char_count(title: str) -> int:
    n = 0
    for ch in title:
        if ("a" <= ch <= "z") or ("0" <= ch <= "9") or ch == "-":
            n += 1
    return n

# --- CSV / Log / Telemetry (5-8) ---
@hotloop(force_native=True)
def u59_05_csv_quoted_commas(row: str) -> int:
    in_q = False
    commas = 0
    for ch in row:
        if ch == '"':
            in_q = not in_q
        elif ch == "," and not in_q:
            commas += 1
    return commas

@hotloop(force_native=True)
def u59_06_log_bucket_tally(ts: list[int], bucket: int) -> int:
    active = 0
    prev = -1
    for t in ts:
        b = t // bucket
        if b != prev:
            active += 1
            prev = b
    return active

@hotloop(force_native=True)
def u59_07_service_cost_lookup(rates: dict[str, float], events: list[str]) -> float:
    total = 0.0
    for ev in events:
        if ev in rates:
            total += rates[ev]
    return total

@hotloop(force_native=True)
def u59_08_status_code_freq(stream: list[int], watched: list[int]) -> int:
    total = 0
    for w in watched:
        hits = 0
        for code in stream:
            if code == w:
                hits += 1
        total += hits * w
    return total

# --- Frequency / Inventory / Dedup (9-12) ---
@hotloop(force_native=True)
def u59_09_sku_query_hits(inventory: list[int], queries: list[int]) -> int:
    acc = 0
    for i in range(len(queries)):
        q = queries[i]
        c = 0
        for j in range(len(inventory)):
            if inventory[j] == q:
                c += 1
        acc += c
    return acc

@hotloop(force_native=True)
def u59_10_allowlist_filter_count(items: list[str], allowed: set[str]) -> int:
    kept = 0
    for it in items:
        if it in allowed:
            kept += 1
    return kept

@hotloop(force_native=True)
def u59_11_list_count_batch(xs: list[int], targets: list[int]) -> int:
    s = 0
    for t in targets:
        s += xs.count(t)
    return s

@hotloop(force_native=True)
def u59_12_price_table_quote(prices: dict[int, float], basket: list[int]) -> float:
    bill = 0.0
    for sku in basket:
        bill += prices.get(sku, 0.0)
    return bill

# --- Sensor / Rolling Stats / Bitwise (13-16) ---
@hotloop(force_native=True)
def u59_13_rolling_energy_delta(signal: list[int], w: int) -> int:
    acc = 0
    n = len(signal)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(i, i + w):
            v = signal[j]
            s += v
            sq += v * v
        acc += sq - s
    return acc

@hotloop(force_native=True)
def u59_14_rolling_range_sum(readings: list[int], w: int) -> int:
    acc = 0
    n = len(readings)
    for i in range(n - w + 1):
        lo = readings[i]
        hi = readings[i]
        for j in range(i + 1, i + w):
            v = readings[j]
            if v < lo:
                lo = v
            if v > hi:
                hi = v
        acc += hi - lo
    return acc

@hotloop(force_native=True)
def u59_15_ema_peak(samples: list[float], alpha: float) -> float:
    if len(samples) == 0:
        return 0.0
    ema = samples[0]
    peak = ema
    one_m = 1.0 - alpha
    for i in range(1, len(samples)):
        ema = alpha * samples[i] + one_m * ema
        if ema > peak:
            peak = ema
    return peak

@hotloop(force_native=True)
def u59_16_flagged_packet_checksum(packets: list[int], min_len: int) -> int:
    total = 0
    for p in packets:
        if p > min_len and (p & 15) == 7:
            total += p
    cnt = 0
    for q in packets:
        if q > min_len and (q & 15) == 7:
            cnt += 1
    return total + cnt

# --- Numeric / Combinatorics (17-20) ---
@hotloop(force_native=True)
def u59_17_arith_plus_mod(n: int) -> int:
    s = 0
    for i in range(n):
        s += i
    m = 0
    for j in range(n):
        if j % 5 == 2:
            m += 1
    return s + m

@hotloop(force_native=True)
def u59_18_cubic_sum(a: int, b: int) -> int:
    s = 0
    for k in range(a, b):
        s += k * k * k
    return s

@hotloop(force_native=True)
def u59_19_prefix_balance(xs: list[int]) -> int:
    out = 0
    for i in range(len(xs)):
        p = 0
        for j in range(i + 1):
            p += xs[j]
        if p > 0:
            out += 1
    return out

@hotloop(force_native=True)
def u59_20_pairwise_close_count(xs: list[int], tol: int) -> int:
    cnt = 0
    n = len(xs)
    for i in range(n):
        for j in range(i + 1, n):
            d = xs[i] - xs[j]
            if -tol <= d <= tol:
                cnt += 1
    return cnt

# --- Multilingual Unicode & NumPy (21-24) ---
@hotloop(force_native=True)
def u59_21_devanagari_char_count(s: str) -> int:
    c = 0
    for ch in s:
        if 0x0900 <= ord(ch) <= 0x097F:
            c += 1
    return c

@hotloop(force_native=True)
def u59_22_np_weighted_mean(vals: np.ndarray, wts: np.ndarray) -> float:
    num = 0.0
    den = 0.0
    for i in range(len(vals)):
        num += vals[i] * wts[i]
        den += wts[i]
    if den == 0.0:
        return 0.0
    return num / den

@hotloop(force_native=True)
def u59_23_np_freq_dual(data: np.ndarray, qs: np.ndarray) -> int:
    tot = 0
    for q in qs:
        c = 0
        for x in data:
            if x == q:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def u59_24_multi_pass_combo(xs: list[int], lo: int, hi: int) -> int:
    valid_sum = 0
    for x in xs:
        if lo <= x <= hi:
            valid_sum += x
    valid_cnt = 0
    for y in xs:
        if lo <= y <= hi:
            valid_cnt += 1
    return valid_sum + valid_cnt * 10 + sum([z * z for z in xs if z > 0])

# --- SEPARATE UNTOUCHED EVALUATION SUBSET (25-32 — frozen before tuning) ---
@hotloop(force_native=True)
def u59_25_untouched_csv_numeric_sum(line: str) -> int:
    total = 0
    cur = 0
    in_num = False
    for ch in line:
        if "0" <= ch <= "9":
            cur = cur * 10 + (ord(ch) - 48)
            in_num = True
        else:
            if in_num:
                total += cur
                cur = 0
                in_num = False
    if in_num:
        total += cur
    return total

@hotloop(force_native=True)
def u59_26_untouched_hinglish_marker_count(text: str) -> int:
    hits = 0
    for tok in ("bhai", "yaar", "achha", "नमस्ते"):
        if tok in text:
            hits += 1
    return hits

@hotloop(force_native=True)
def u59_27_untouched_band_energy_delta(xs: list[int], w: int) -> int:
    total = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(w):
            v = xs[i + j]
            s += v
            sq += v * v
        total += sq + s
    return total

@hotloop(force_native=True)
def u59_28_untouched_pair_xor_checksum(xs: list[int], thresh: int) -> int:
    a = 0
    for x in xs:
        if (x ^ 12) > thresh:
            a += x
    b = 0
    for y in xs:
        if (y ^ 12) > thresh:
            b += 1
    return a - b

@hotloop(force_native=True)
def u59_29_untouched_dict_if_weighted_err(errs: dict[int, float], reqs: list[int]) -> float:
    tot = 0.0
    for r in reqs:
        if r in errs:
            tot += errs[r]
    return tot

@hotloop(force_native=True)
def u59_30_untouched_emoji_span_count(text: str) -> int:
    cnt = 0
    for ch in text:
        if ord(ch) >= 0x1F300:
            cnt += 1
    return cnt

@hotloop(force_native=True)
def u59_31_untouched_prefix_above_count(xs: list[int], thr: int) -> int:
    tot = 0
    for i in range(len(xs)):
        c = 0
        for j in range(i):
            if xs[j] > thr:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def u59_32_untouched_np_ema_bias(xs: np.ndarray, bias: float) -> float:
    acc = 0.0
    for i in range(len(xs)):
        v = xs[i] + bias
        acc += v * v
    return acc
'''


def _sample_inputs():
    rng = np.random.default_rng(5902)
    xs_int = [int(v) for v in rng.integers(-30, 80, 120)]
    qs_int = [int(v) for v in rng.integers(-35, 85, 36)]
    xs_f = rng.uniform(0.5, 10.0, 128).astype(np.float64)
    ws_f = rng.uniform(0.1, 2.0, 128).astype(np.float64)
    xs_i64 = np.array(xs_int, dtype=np.int64)
    qs_i64 = np.array(qs_int, dtype=np.int64)
    return {
        "u59_01_markdown_heading_lines": ("# Title\nbody\n## Sub\n### Deep\n# End",),
        "u59_02_collapse_spaces_len": ("  hello   world\t\tfoo   bar  ",),
        "u59_03_rag_keyword_hits": ("This RAG doc discusses Mojo, Python, और नमस्ते world.", ["Mojo", "Rust", "नमस्ते", "Python"]),
        "u59_04_slug_char_count": ("hello-world-2026! Café?",),
        "u59_05_csv_quoted_commas": ('1,"a,b,c",3,"d,e",5',),
        "u59_06_log_bucket_tally": ([10, 12, 25, 29, 30, 61, 62, 100], 10),
        "u59_07_service_cost_lookup": ({"read": 0.1, "write": 0.5, "नमस्ते": 1.25}, ["read", "miss", "write", "नमस्ते", "read"]),
        "u59_08_status_code_freq": ([200, 404, 200, 500, 200, 201, 404] * 12, [200, 404, 301, 500] * 6),
        "u59_09_sku_query_hits": (xs_int, qs_int),
        "u59_10_allowlist_filter_count": (["alpha", "beta", "gamma", "café", "नमस्ते"] * 8, {"alpha", "café", "नमस्ते"}),
        "u59_11_list_count_batch": (xs_int, qs_int[:20]),
        "u59_12_price_table_quote": ({i: float(i) * 0.5 for i in range(40)}, [(i * 3) % 50 for i in range(100)]),
        "u59_13_rolling_energy_delta": (xs_int, 12),
        "u59_14_rolling_range_sum": (xs_int[:80], 10),
        "u59_15_ema_peak": ([float(v) for v in xs_f[:64]], 0.2),
        "u59_16_flagged_packet_checksum": (xs_int, -5),
        "u59_17_arith_plus_mod": (250,),
        "u59_18_cubic_sum": (1, 60),
        "u59_19_prefix_balance": (xs_int[:80],),
        "u59_20_pairwise_close_count": (xs_int[:40], 5),
        "u59_21_devanagari_char_count": ("Hello नमस्ते दुनिया 2026 शुभ!",),
        "u59_22_np_weighted_mean": (xs_f, ws_f),
        "u59_23_np_freq_dual": (xs_i64, qs_i64),
        "u59_24_multi_pass_combo": (xs_int, -5, 40),
        "u59_25_untouched_csv_numeric_sum": ("12,45,abc,100;7,200",),
        "u59_26_untouched_hinglish_marker_count": ("Aaj yaar मौसम achha hai, नमस्ते!",),
        "u59_27_untouched_band_energy_delta": (xs_int, 12),
        "u59_28_untouched_pair_xor_checksum": (xs_int, 10),
        "u59_29_untouched_dict_if_weighted_err": ({i: float(i) * 0.25 for i in range(32)}, [(i * 5) % 40 for i in range(96)]),
        "u59_30_untouched_emoji_span_count": ("Hi 🚀🔥✨🎉 world café नमस्ते",),
        "u59_31_untouched_prefix_above_count": (xs_int[:80], 20),
        "u59_32_untouched_np_ema_bias": (xs_f, 1.25),
    }


def _compile_each_individually(tmp_path: Path):
    """Compile each function independently so one unsupported case cannot block others."""
    inputs = _sample_inputs()
    results = []
    # Split SOURCE_CODE into header + per-function blocks
    parts = SOURCE_CODE.split("@hotloop(force_native=True)\n")
    header = parts[0]
    for blk in parts[1:]:
        fn_name = blk.splitlines()[0].split("(")[0].replace("def ", "").strip()
        fn_dir = tmp_path / fn_name
        fn_dir.mkdir(parents=True, exist_ok=True)
        fp = fn_dir / f"{fn_name}.py"
        fp.write_text(header + "@hotloop(force_native=True)\n" + blk, encoding="utf-8")
        b = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(fp)], capture_output=True, text=True)
        build_ok = b.returncode == 0
        row = {
            "name": fn_name,
            "untouched_subset": fn_name in UNTOUCHED_SUBSET,
            "build_ok": build_ok,
            "parity_ok": False,
            "force_backend": "build_failed",
            "default_backend": "build_failed",
        }
        if build_ok:
            sp = importlib.util.spec_from_file_location(f"hl_u59_{fn_name}", str(fp))
            assert sp and sp.loader
            m = importlib.util.module_from_spec(sp)
            sys.modules[sp.name] = m
            sp.loader.exec_module(m)
            fn = getattr(m, fn_name)
            args = inputs[fn_name]
            got = fn(*args)
            exp = fn._original(*args)
            if isinstance(exp, (float, np.floating)):
                row["parity_ok"] = bool(abs(got - exp) <= 1e-9 * max(1.0, abs(exp)))
            else:
                row["parity_ok"] = bool(got == exp)
            row["force_backend"] = fn._last_backend
            fn._force_native = False
            got_d = fn(*args)
            if isinstance(exp, float):
                assert abs(got_d - exp) <= 1e-9 * max(1.0, abs(exp))
            else:
                assert got_d == exp
            row["default_backend"] = fn._last_backend
        results.append(row)
    return results


def test_alpha59_32_unfamiliar_holdouts(tmp_path: Path) -> None:
    results = _compile_each_individually(tmp_path)
    assert len(results) == 32
    assert len([r for r in results if r["untouched_subset"]]) == 8
    built = [r for r in results if r["build_ok"]]
    parity = [r for r in results if r["parity_ok"]]
    assert len(built) == 32, f"Build failures: {[r for r in results if not r['build_ok']]}"
    assert len(parity) == 32, f"Parity failures: {[r for r in results if not r['parity_ok']]}"


if __name__ == "__main__":
    import tempfile
    out_p = Path(sys.argv[1]) if len(sys.argv) > 1 else (Path(os.environ.get("HOTLOOP_HOLDOUT_DIR", tempfile.gettempdir())) / "hotloop_holdouts") / "alpha59" / "alpha59_unfamiliar_32.json"
    with tempfile.TemporaryDirectory(prefix="hl_u59_run_") as td:
        rows = _compile_each_individually(Path(td))
    summary = {
        "total": len(rows),
        "untouched_count": sum(1 for r in rows if r["untouched_subset"]),
        "build_ok": sum(1 for r in rows if r["build_ok"]),
        "parity_ok": sum(1 for r in rows if r["parity_ok"]),
        "force_native": sum(1 for r in rows if r["force_backend"] == "native"),
        "default_native": sum(1 for r in rows if r["default_backend"] == "native"),
        "untouched_force_native": sum(1 for r in rows if r["untouched_subset"] and r["force_backend"] == "native"),
        "untouched_default_native": sum(1 for r in rows if r["untouched_subset"] and r["default_backend"] == "native"),
        "rows": rows,
    }
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2))
    for r in rows:
        print(f"  {r['name']:42s} u={int(r['untouched_subset'])} build={int(r['build_ok'])} par={int(r['parity_ok'])} force={r['force_backend']:26s} def={r['default_backend']}")
