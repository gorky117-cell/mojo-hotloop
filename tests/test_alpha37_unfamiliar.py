"""Alpha.37 unfamiliar-function holdouts (16 diverse domains) + negative/fallback controls."""
import importlib.util
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import hotloop as hl

_ALPHA37_HOLDOUT_SRC = '''
import math
from hotloop import hotloop

# 1. Hypergeometric numerator sum via math.comb
@hotloop(strict=True)
def h37_01_hypergeom_ways(total_n: int, success_k: int, draws: int) -> int:
    ways: int = 0
    for j in range(draws + 1):
        ways += math.comb(success_k, j) * math.comb(total_n - success_k, draws - j)
    return ways

# 2. Derangement-weighted k-permutation score via math.perm
@hotloop(strict=True)
def h37_02_perm_schedule_score(n: int, max_k: int) -> int:
    acc: int = 0
    for k in range(max_k + 1):
        acc += math.perm(n, k) * (k + 1)
    return acc

# 3. Single-arg math.perm(n) parity
@hotloop(strict=True)
def h37_03_perm_single_sum(limit: int) -> int:
    s: int = 0
    for k in range(limit + 1):
        s += math.perm(k)
    return s

# 4. Title-case header classifier via str.istitle + str.isupper + str.islower
@hotloop(strict=True)
def h37_04_title_header_stats(lines: list[str]) -> int:
    score: int = 0
    for ln in lines:
        s = ln.strip()
        if s.istitle():
            score += 10
        elif s.isupper():
            score += 3
        elif s.islower():
            score += 1
    return score

# 5. Min-max feature scaling energy (Pass C4 lazy loop-invariant min/max/sum)
@hotloop(strict=True)
def h37_05_minmax_norm_l1(samples: list[int], calib: list[int]) -> int:
    acc: int = 0
    for x in samples:
        span: int = max(calib) - min(calib)
        if span > 0:
            acc += abs((x - min(calib)) * 100 // span) + (sum(calib) % 7)
    return acc

# 6. Cumulative inventory deficit count (Pass C5 O(N) prefix-sum)
@hotloop(strict=True)
def h37_06_inventory_deficit_days(deltas: list[int], safety_floor: int) -> int:
    deficits: int = 0
    n: int = len(deltas)
    for day in range(n):
        bal: int = 0
        for j in range(day + 1):
            bal += deltas[j]
        if bal < safety_floor:
            deficits += 1
    return deficits

# 7. Strict lag prefix balance (Pass C5 range(0, i))
@hotloop(strict=True)
def h37_07_prior_balance_peak(deltas: list[int]) -> int:
    best: int = 0
    n: int = len(deltas)
    for i in range(n):
        prior: int = 0
        for j in range(0, i):
            prior += deltas[j]
        if prior > best:
            best = prior
    return best

# 8. URL path prefix/suffix normalization & segment count
@hotloop(strict=True)
def h37_08_clean_api_routes(routes: list[str]) -> int:
    valid_segs: int = 0
    for r in routes:
        c = r.strip().removeprefix("/api/v1/").removesuffix(".json")
        if c and not c.startswith("_"):
            valid_segs += len(c.split("/"))
    return valid_segs

# 9. Zero-padded invoice ID checksum
@hotloop(strict=True)
def h37_09_padded_id_checksum(codes: list[str], width: int) -> int:
    chk: int = 0
    for c in codes:
        p = c.strip().zfill(width)
        if p.isdigit():
            chk += int(p[:3]) + len(p)
    return chk

# 10. Dict setdefault first-seen index span
@hotloop(strict=True)
def h37_10_first_seen_span(events: list[str]) -> int:
    first_idx: dict[str, int] = {}
    max_span: int = 0
    for idx, ev in enumerate(events):
        f = first_idx.setdefault(ev, idx)
        sp = idx - f
        if sp > max_span:
            max_span = sp
    return max_span

# 11. 2D bounding-box IoU batch filter (contiguous/strided ndarray SIMD)
@hotloop(strict=True)
def h37_11_box_area_weighted_sum(w: list[float], h: list[float], scale: float) -> float:
    n: int = min(len(w), len(h))
    acc: float = 0.0
    for i in range(n):
        area: float = w[i] * h[i]
        acc += (area * scale) if area > 0.25 else 0.0
    return acc

# 12. Popcount parity syndrome XOR (coding theory)
@hotloop(strict=True)
def h37_12_parity_syndrome(words: list[int], mask: int) -> int:
    syn: int = 0
    for idx, w in enumerate(words):
        if (w & mask).bit_count() % 2 == 1:
            syn ^= idx
    return syn

# 13. Sliding-window burst detector (Pass C2)
@hotloop(strict=True)
def h37_13_burst_windows(pkts: list[int], win: int, cap: int) -> int:
    bursts: int = 0
    n: int = len(pkts)
    for i in range(n - win + 1):
        wsum: int = 0
        for j in range(i, i + win):
            wsum += pkts[j]
        if wsum >= cap:
            bursts += 1
    return bursts

# 14. Allowlist + denylist dual membership filter (Pass C1)
@hotloop(strict=True)
def h37_14_dual_acl_net(uids: list[int], allow: list[int], deny: list[int]) -> int:
    passed: int = 0
    for u in uids:
        if (u in allow) and (u not in deny):
            passed += 1
    return passed

# 15. Catalan number table trace via math.comb(2n, n) // (n + 1)
@hotloop(strict=True)
def h37_15_catalan_prefix_sum(max_n: int) -> int:
    total: int = 0
    for n in range(max_n + 1):
        total += math.comb(2 * n, n) // (n + 1)
    return total

# 16. Mixed BMP + astral document paragraph chunk count
@hotloop(strict=True)
def h37_16_unicode_window_lengths(doc: str, w: int, step: int) -> int:
    n: int = len(doc)
    out: list[str] = []
    i: int = 0
    while i < n:
        out.append(doc[i : i + w])
        i += step
    return len(out)

# 17. Negative / fallback control: math.comb overflow > int64 falls back cleanly to Python bigint
@hotloop
def h37_17_comb_overflow_fallback(n: int, k: int) -> int:
    return math.comb(n, k)

# 18. Negative / fallback control: non-ASCII str.istitle() falls back cleanly to Python
@hotloop
def h37_18_nonascii_istitle(s: str) -> bool:
    return s.istitle()
'''


def _load_built_module(tmp_path: Path, name: str, src: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(src, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    spec = importlib.util.spec_from_file_location(name, mod_file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha37_unfamiliar_holdouts_and_negatives(tmp_path: Path):
    mod = _load_built_module(tmp_path, "a37_holdouts", _ALPHA37_HOLDOUT_SRC)

    # 1, 2, 3, 15: Combinatorics + ValueError boundaries
    assert mod.h37_01_hypergeom_ways(52, 13, 5) == mod.h37_01_hypergeom_ways.__wrapped__(52, 13, 5)
    assert hl.inspect_dispatch(mod.h37_01_hypergeom_ways)["last_backend"] == "native"
    assert mod.h37_02_perm_schedule_score(12, 6) == mod.h37_02_perm_schedule_score.__wrapped__(12, 6)
    assert mod.h37_03_perm_single_sum(12) == mod.h37_03_perm_single_sum.__wrapped__(12)
    assert mod.h37_15_catalan_prefix_sum(18) == mod.h37_15_catalan_prefix_sum.__wrapped__(18)
    with pytest.raises(ValueError):
        mod.h37_17_comb_overflow_fallback(-1, 2)
    with pytest.raises(ValueError):
        mod.h37_17_comb_overflow_fallback(5, -1)

    # 4: Title-case & case predicates
    hdrs = ["", "Hello World", "Hello_World", "HELLO WORLD", "hello world", "Hello world", "A1 B2", "123", "McDonald"]
    assert mod.h37_04_title_header_stats(hdrs) == mod.h37_04_title_header_stats.__wrapped__(hdrs)
    assert hl.inspect_dispatch(mod.h37_04_title_header_stats)["last_backend"] == "native"

    # 5, 6, 7: Pass C4 & C5 holdouts
    samps = [(i * 23) % 97 for i in range(150)]
    calib = [(i * 11) % 83 + 5 for i in range(60)]
    assert mod.h37_05_minmax_norm_l1(samps, calib) == mod.h37_05_minmax_norm_l1.__wrapped__(samps, calib)
    deltas = [((i * 17) % 29) - 14 for i in range(180)]
    assert mod.h37_06_inventory_deficit_days(deltas, -10) == mod.h37_06_inventory_deficit_days.__wrapped__(deltas, -10)
    assert mod.h37_07_prior_balance_peak(deltas) == mod.h37_07_prior_balance_peak.__wrapped__(deltas)

    # 8, 9, 10: String & dict operations
    routes = [" /api/v1/users/profile.json ", "/api/v1/_internal.json", "/health", "/api/v1/orders/42/items.json"] * 10
    assert mod.h37_08_clean_api_routes(routes) == mod.h37_08_clean_api_routes.__wrapped__(routes)
    codes = ["7", "42", "999", "abc", "0012"] * 12
    assert mod.h37_09_padded_id_checksum(codes, 6) == mod.h37_09_padded_id_checksum.__wrapped__(codes, 6)
    evs = ["login", "view", "click", "view", "login", "checkout"] * 10
    assert mod.h37_10_first_seen_span(evs) == mod.h37_10_first_seen_span.__wrapped__(evs)

    # 11: Contiguous + strided ndarray
    rng = np.random.default_rng(370)
    bw = rng.uniform(0.1, 2.0, size=256)
    bh = rng.uniform(0.1, 2.0, size=256)
    assert math.isclose(mod.h37_11_box_area_weighted_sum(bw, bh, 1.25), mod.h37_11_box_area_weighted_sum.__wrapped__(bw.tolist(), bh.tolist(), 1.25), rel_tol=1e-12)
    assert math.isclose(mod.h37_11_box_area_weighted_sum(bw[::2], bh[::2], 1.25), mod.h37_11_box_area_weighted_sum.__wrapped__(bw[::2].tolist(), bh[::2].tolist(), 1.25), rel_tol=1e-12)

    # 12, 13, 14, 16
    assert mod.h37_12_parity_syndrome(samps, 0x55) == mod.h37_12_parity_syndrome.__wrapped__(samps, 0x55)
    assert mod.h37_13_burst_windows(samps, 16, 700) == mod.h37_13_burst_windows.__wrapped__(samps, 16, 700)
    uids = list(range(200))
    allow = list(range(0, 200, 2))
    deny = list(range(0, 200, 6))
    assert mod.h37_14_dual_acl_net(uids, allow, deny) == mod.h37_14_dual_acl_net.__wrapped__(uids, allow, deny)
    udoc = "\U0001f680" + "alpha beta " * 40 + "\u2603" * 20
    assert mod.h37_16_unicode_window_lengths(udoc, 50, 35) == mod.h37_16_unicode_window_lengths.__wrapped__(udoc, 50, 35)

    # 17, 18 Negative / fallback parity controls
    assert mod.h37_17_comb_overflow_fallback(66, 33) == math.comb(66, 33)  # fits in int64: 7219428434016265740
    assert hl.inspect_dispatch(mod.h37_17_comb_overflow_fallback)["last_backend"] == "native"
    assert mod.h37_17_comb_overflow_fallback(100, 50) == math.comb(100, 50)  # > int64: clean Python fallback!
    assert mod.h37_18_nonascii_istitle("Hello World") is True
    assert mod.h37_18_nonascii_istitle("Hello world") is False
    assert mod.h37_18_nonascii_istitle("\u00c9cole Normale") is True
    assert mod.h37_18_nonascii_istitle("\u00c9COLE") is False


def test_alpha37_unfamiliar_non_avx2(tmp_path: Path):
    mod_file = tmp_path / "a37_noavx.py"
    mod_file.write_text(_ALPHA37_HOLDOUT_SRC, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, b.stderr
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check_py = (
        f"import sys, math; sys.path.insert(0, {str(tmp_path)!r}); "
        "import a37_noavx as m; "
        "assert m.h37_01_hypergeom_ways(20, 7, 4) == m.h37_01_hypergeom_ways.__wrapped__(20, 7, 4); "
        "assert m.h37_04_title_header_stats(['Hello World', 'UPPER']) == 13; "
        "assert m.h37_06_inventory_deficit_days([5, -10, 2, -3], 0) == 3; "
        "assert m.h37_17_comb_overflow_fallback(100, 50) == math.comb(100, 50)"
    )
    r = subprocess.run([sys.executable, "-c", check_py], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
