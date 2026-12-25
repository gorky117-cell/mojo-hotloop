"""Alpha.46 unfamiliar holdout cohort (10 diverse functions -> 289 cumulative unique holdouts)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from hotloop import inspect_dispatch

_ALPHA46_HOLDOUT_SRC = '''
from hotloop import hotloop

# 1. Server log status-code tally (Pass C17 inc_or_set on int keys)
@hotloop(force_native=True)
def h46_01_http_status_tally(codes: list[int]) -> int:
    hist: dict[int, int] = {}
    for c in codes:
        if c in hist:
            hist[c] += 1
        else:
            hist[c] = 1
    return hist.get(200, 0) * 10 + hist.get(404, 0) + len(hist)

# 2. Nucleotide/alphabet subset counter (Pass C17 inc_if_present on str keys)
@hotloop(force_native=True)
def h46_02_base_subset_count(tokens: list[str], allowed: list[str]) -> int:
    counts: dict[str, int] = dict((a, 0) for a in allowed)
    for t in tokens:
        if t in counts:
            counts[t] += 1
    tot: int = 0
    for a in allowed:
        tot += counts[a]
    return tot

# 3. SKU price sum with missing-item skip (Pass C17 read_add_if_present)
@hotloop(force_native=True)
def h46_03_cart_price_sum(items: list[str], skus: list[str], prices: list[int]) -> int:
    catalog: dict[str, int] = dict(zip(skus, prices))
    total: int = 0
    for sku in items:
        if sku in catalog:
            total += catalog[sku]
    return total

# 4. Flipped not-in inventory decrement (Pass C17 inc_or_set with sub)
@hotloop(force_native=True)
def h46_04_inventory_adjust(events: list[int], start_stock: int, unit_use: int) -> int:
    stock: dict[int, int] = {}
    for e in events:
        if e not in stock:
            stock[e] = start_stock
        else:
            stock[e] -= unit_use
    tot: int = 0
    for v in stock.values():
        tot += v
    return tot

# 5. Periodic batch window billing (Pass C16 + scalar arithmetic)
@hotloop
def h46_05_billing_cycles(day_lo: int, day_hi: int, cycle: int, anchor: int, fee: int) -> int:
    billed: int = 0
    for d in range(day_lo, day_hi):
        if d % cycle == anchor:
            billed += fee
    return billed

# 6. Pop-with-default cache eviction score (single-probe dict.pop)
@hotloop(force_native=True)
def h46_06_cache_evict_score(keys: list[str], weights: list[int], target: str) -> int:
    tbl: dict[str, int] = dict(zip(keys, weights))
    ev: int = tbl.pop(target, -1)
    return ev + len(tbl) * 100

# 7. Fused filtered comprehension min/max spread (Pass C15)
@hotloop(force_native=True)
def h46_07_bandpass_spread(samples: list[int], lo: int, hi: int) -> int:
    a: int = max([x for x in samples if x >= lo and x <= hi])
    b: int = min([x for x in samples if x >= lo and x <= hi])
    return a - b

# 8. Unicode log chunking with Latin-1 & emoji (branchless AVX2 materializer)
@hotloop
def h46_08_mixed_log_chunks(text: str, sz: int, ov: int) -> list[str]:
    res: list[str] = []
    n: int = len(text)
    if n == 0 or sz <= 0:
        return res
    step: int = sz - ov
    if step <= 0:
        step = 1
    p: int = 0
    while p < n:
        e: int = p + sz
        if e >= n:
            res.append(text[p:n])
            break
        lim: int = e - ov
        if lim < p:
            lim = p
        j: int = e
        cut: int = -1
        while j > lim:
            ch: str = text[j]
            if ch == " " or ch == "\\t":
                cut = j
                break
            j -= 1
        if cut > p:
            e = cut
        res.append(text[p:e])
        nxt: int = e - ov
        if nxt <= p:
            nxt = p + step
        p = nxt
    return res

# 9. Combined C16 + C15 + C17 multi-stage analytics
@hotloop(force_native=True)
def h46_09_combined_analytics(days: int, keys: list[str], tkeys: list[str], tvals: list[int]) -> int:
    slots: int = 0
    for d in range(days):
        if d % 5 == 2:
            slots += 1
    tbl: dict[str, int] = dict(zip(tkeys, tvals))
    rev: int = 0
    for k in keys:
        if k in tbl:
            rev += tbl[k]
    bonus: int = sum([v * 2 for v in tvals if v > 5])
    return slots + rev + bonus

# 10. Default-mode scalar EWMA-style decay accumulator
@hotloop
def h46_10_decay_accumulator(steps: int, alpha: float, seed: int) -> float:
    val: float = 1.0
    s: int = seed
    for _ in range(steps):
        s = (1664525 * s + 1013904223) & 0xFFFFFFFF
        x: float = (s / 4294967296.0) - 0.5
        val = val * (1.0 - alpha) + x * alpha
    return val
'''


def _load(tmp_path: Path, name: str, src: str):
    f = tmp_path / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    hl = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl, "build", str(f)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    sp = importlib.util.spec_from_file_location(name, f)
    assert sp and sp.loader
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


def test_alpha46_unfamiliar_holdouts(tmp_path: Path):
    mod = _load(tmp_path, "a46_holdouts", _ALPHA46_HOLDOUT_SRC)

    cases = [
        (mod.h46_01_http_status_tally, ([200, 404, 200, 500, 200, 302, 404, 200] * 100,)),
        (mod.h46_02_base_subset_count, (["A", "C", "N", "G", "T", "X", "A", "café"] * 100, ["A", "C", "G", "T", "café"])),
        (mod.h46_03_cart_price_sum, (["sku1", "sku9", "sku2", "sku3", "sku1"] * 100, ["sku1", "sku2", "sku3"], [15, 30, 45])),
        (mod.h46_04_inventory_adjust, ([1, 2, 1, 3, 2, 1, 4] * 100, 500, 3)),
        (mod.h46_05_billing_cycles, (-10_000, 40_000, 30, 7, 12)),
        (mod.h46_06_cache_evict_score, (["a", "b", "c"], [10, 20, 30], "b")),
        (mod.h46_07_bandpass_spread, ([(i * 29) % 200 - 100 for i in range(512)], -40, 60)),
        (mod.h46_08_mixed_log_chunks, (("entry café résumé 🚀\t" * 50), 100, 16)),
        (mod.h46_09_combined_analytics, (100_000, ["a", "x", "b", "c"] * 50, ["a", "b", "c"], [4, 8, 12])),
        (mod.h46_10_decay_accumulator, (25_000, 0.05, 7)),
    ]
    for fn, args in cases:
        got = fn(*args)
        exp = fn.__wrapped__(*args)
        assert got == exp, f"{fn.__name__}: {got!r} != {exp!r}"
        assert inspect_dispatch(fn)["last_backend"] == "native", f"{fn.__name__}: {inspect_dispatch(fn)}"
