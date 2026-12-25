"""Alpha.45 unfamiliar holdout cohort (10 diverse functions -> 279 cumulative unique holdouts)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

from hotloop import inspect_dispatch

_ALPHA45_HOLDOUT_SRC = '''
from hotloop import hotloop

# 1. SLA billing-cycle periodic slot count (Pass C16)
@hotloop
def h45_01_sla_audit_slots(day_start: int, day_end: int, period: int, phase: int) -> int:
    hits: int = 0
    for d in range(day_start, day_end):
        if d % period == phase:
            hits += 1
    return hits

# 2. Signed-offset shard rebalance fee accrual (Pass C16)
@hotloop
def h45_02_shard_rebalance_cost(lo: int, hi: int, shards: int, target_shard: int, unit_cost: int) -> int:
    total: int = 0
    for idx in range(lo, hi):
        if target_shard == idx % shards:
            total = total + unit_cost
    return total

# 3. Telemetry negative-divisor parity check (Pass C16)
@hotloop
def h45_03_neg_parity_tally(start: int, stop: int) -> int:
    score: int = 0
    for k in range(start, stop):
        if k % -7 == -3:
            score += 2
    return score

# 4. Multi-script unicode log splitter (AVX2 movemask+clz materializer)
@hotloop
def h45_04_multiscript_split(text: str, width: int, ovlp: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or width <= 0:
        return out
    step: int = width - ovlp
    if step <= 0:
        step = 1
    pos: int = 0
    while pos < n:
        end: int = pos + width
        if end >= n:
            out.append(text[pos:n])
            break
        lim: int = end - ovlp
        if lim < pos:
            lim = pos
        j: int = end
        cut: int = -1
        while j > lim:
            ch: str = text[j]
            if ch == " " or ch == "\\n":
                cut = j
                break
            j -= 1
        if cut > pos:
            end = cut
        out.append(text[pos:end])
        nxt: int = end - ovlp
        if nxt <= pos:
            nxt = pos + step
        pos = nxt
    return out

# 5. Filtered comprehension squared energy (Pass C15)
@hotloop(force_native=True)
def h45_05_signal_energy(xs: list[int], gate: int) -> int:
    return sum([x * x for x in xs if x > gate or x < -gate])

# 6. Comprehension length count (Pass C15)
@hotloop(force_native=True)
def h45_06_spike_count(xs: list[int], thr: int) -> int:
    return len([x for x in xs if x >= thr])

# 7. Coupon-schedule combined C6 + C16 accrual
@hotloop
def h45_07_coupon_schedule(days: int, freq: int, coupon: int) -> int:
    acc: int = 0
    for t in range(days):
        if t % freq == 0:
            acc += coupon
    drift: int = 0
    for t in range(days):
        drift += t
    return acc + (drift % 1000)

# 8. Warehouse pricing lookup with invariant dict.get (Pass C14)
@hotloop(force_native=True)
def h45_08_warehouse_tariff(weights: list[int], zones: list[str], vals: list[int], zone: str, fallback_rate: int) -> int:
    rates: dict[str, int] = dict(zip(zones, vals))
    total: int = 0
    for w in weights:
        total += w * rates.get(zone, fallback_rate)
    return total

# 9. Running balance with capped drawdown (stateful scalar loop)
@hotloop
def h45_09_capped_balance(steps: int, seed: int, cap: int) -> int:
    bal: int = 1000
    s: int = seed
    for _ in range(steps):
        s = (1103515245 * s + 12345) & 0x7FFFFFFF
        delta: int = (s % 21) - 10
        bal += delta
        if bal > cap:
            bal = cap
        elif bal < 0:
            bal = 0
    return bal

# 10. Nested loop invariant str predicate (Pass C11)
@hotloop
def h45_10_batch_title_weight(tag: str, reps: int) -> int:
    tot: int = 0
    for i in range(reps):
        if tag.istitle():
            tot += i + 1
    return tot
'''


def _load(tmp_path: Path, name: str, src: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(src, encoding="utf-8")
    hl_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    spec = importlib.util.spec_from_file_location(name, mod_file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha45_unfamiliar_holdouts(tmp_path: Path):
    mod = _load(tmp_path, "a45_holdouts", _ALPHA45_HOLDOUT_SRC)

    cases = [
        (mod.h45_01_sla_audit_slots, (0, 500_000, 7, 3)),
        (mod.h45_02_shard_rebalance_cost, (-250_000, 250_000, 16, 5, 11)),
        (mod.h45_03_neg_parity_tally, (-200_000, 200_000)),
        (mod.h45_04_multiscript_split, (("alpha café 日本語 🚀 beta\n" * 60), 120, 20)),
        (mod.h45_05_signal_energy, ([((i * 37) % 101) - 50 for i in range(1024)], 20)),
        (mod.h45_06_spike_count, ([((i * 19) % 100) for i in range(1024)], 75)),
        (mod.h45_07_coupon_schedule, (100_000, 30, 50)),
        (mod.h45_08_warehouse_tariff, ([i % 50 + 1 for i in range(512)], ["EU", "US"], [12, 9], "APAC", 15)),
        (mod.h45_09_capped_balance, (50_000, 42, 1500)),
        (mod.h45_10_batch_title_weight, ("Hello World", 5000)),
    ]
    for fn, args in cases:
        got = fn(*args)
        exp = fn.__wrapped__(*args)
        assert got == exp, f"{fn.__name__}: {got!r} != {exp!r}"
        assert inspect_dispatch(fn)["last_backend"] == "native", f"{fn.__name__}: {inspect_dispatch(fn)}"
