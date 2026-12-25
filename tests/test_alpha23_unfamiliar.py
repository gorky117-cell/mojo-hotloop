# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.23 genuinely unfamiliar real-world functions and negative fallback corpus (Phase H)."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


ALPHA23_UNFAMILIAR_SRC = """
import math
from hotloop import hotloop


@hotloop
def uf_csv_log_sanitize(line: str) -> str:
    # Text normalization: collapse runs of tabs/spaces, strip leading/trailing space, lowercase ASCII
    out: str = ""
    prev_ws: bool = True
    n: int = len(line)
    for i in range(n):
        c: int = ord(line[i])
        if c == 32 or c == 9 or c == 13 or c == 10:
            if not prev_ws:
                out += " "
                prev_ws = True
        else:
            if 65 <= c <= 90:
                out += chr(c + 32)
            else:
                out += line[i]
            prev_ws = False
    if len(out) > 0 and out[len(out) - 1] == " ":
        return out[:len(out) - 1]
    return out


@hotloop
def uf_prefix_entity_score(query: str, entities: list[str], bonus: int) -> int:
    # Entity matching: exact / prefix / substring weighting over list[str]
    score: int = 0
    for ent in entities:
        if ent == query:
            score += bonus * 3
        elif ent.startswith(query):
            score += bonus * 2
        elif query in ent:
            score += bonus
    return score


@hotloop
def uf_sentence_split_lens(doc: str, min_len: int) -> list[int]:
    # Sentence segmentation lengths delimited by '.', '!', '?'
    out: list[int] = []
    start: int = 0
    n: int = len(doc)
    for i in range(n):
        ch: int = ord(doc[i])
        if ch == 46 or ch == 33 or ch == 63:
            seg_len: int = i - start
            if seg_len >= min_len:
                out.append(seg_len)
            start = i + 1
    if n - start >= min_len:
        out.append(n - start)
    return out


@hotloop
def uf_int_weighted_checksum(vals: list[int], weights: list[int], mask: int) -> int:
    acc: int = 0
    for v, w in zip(vals, weights):
        acc += (v ^ mask) * w
    return acc


@hotloop
def uf_float_band_energy(xs: list[float], ws: list[float], lo: float, hi: float) -> float:
    energy: float = 0.0
    for x, w in zip(xs, ws):
        if lo <= x <= hi:
            energy += (x * x) * w
    return energy


@hotloop
def uf_nested_grid_peaks(mat: list[float], rows: int, cols: int) -> int:
    if rows < 3 or cols < 3 or len(mat) < rows * cols:
        return 0
    peaks: int = 0
    for r in range(1, rows - 1):
        base: int = r * cols
        for c in range(1, cols - 1):
            v: float = mat[base + c]
            if (
                v > mat[base + c - 1]
                and v > mat[base + c + 1]
                and v > mat[base - cols + c]
                and v > mat[base + cols + c]
            ):
                peaks += 1
    return peaks


@hotloop
def uf_coin_min_ways(coins: list[int], amount: int) -> int:
    if amount <= 0:
        return 0
    inf: int = amount + 1
    dp: list[int] = [inf] * (amount + 1)
    dp[0] = 0
    for a in range(1, amount + 1):
        best: int = inf
        for c in coins:
            if c > 0 and c <= a:
                cand: int = dp[a - c] + 1
                if cand < best:
                    best = cand
        dp[a] = best
    res: int = dp[amount]
    return -1 if res >= inf else res


@hotloop
def uf_multi_sensor_fusion(ax: list[float], ay: list[float], az: list[float], bias: float) -> float:
    return sum(math.sqrt(x * x + y * y + z * z) - bias for x, y, z in zip(ax, ay, az))


@hotloop
def uf_mixed_threshold_stats(xs: list[int], scale: float, cutoff: int) -> float:
    total: float = 0.0
    for x in xs:
        if x > cutoff:
            total += float(x) * scale
    return total


@hotloop
def uf_strict_zip_margin(xs: list[float], ys: list[float]) -> float:
    return sum(abs(x - y) for x, y in zip(xs, ys, strict=True))


@hotloop
def uf_unsupported_math_ceil(x: float) -> int:
    return math.ceil(x)


@hotloop
def uf_unsupported_identity_passthrough(xs: list[int]) -> list[int]:
    return xs
"""


@pytest.fixture(scope="module")
def alpha23_uf_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha23_unfamiliar")
    src_p = td / "alpha23_uf_mod.py"
    src_p.write_text(ALPHA23_UNFAMILIAR_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha23_uf_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha23_uf_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha23_unfamiliar_buildability_and_unsupported_fallbacks(alpha23_uf_mod, tmp_path):
    assert "_ptr_uf_float_band_energy" in alpha23_uf_mod._mojo_src
    assert "unsafe_load[width=4]" in alpha23_uf_mod._mojo_src

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert alpha23_uf_mod.uf_unsupported_math_ceil(3.2) == 4
        assert alpha23_uf_mod.uf_unsupported_math_ceil._last_backend == "python_fallback_semantics"
        inp = [1, 2, 3, 4, 5, 6, 7, 8]
        out_id = alpha23_uf_mod.uf_unsupported_identity_passthrough(inp)
        assert out_id is inp
        assert alpha23_uf_mod.uf_unsupported_identity_passthrough._last_backend.startswith("python_fallback")

    # Unsupported dict param / set literal return / SetComp fail closed cleanly at build time
    for idx_neg, bad_src in enumerate([
        "from hotloop import hotloop\n@hotloop\ndef f(d: dict[str, str], k: str) -> str:\n    return d.get(k, '')\n",  # Alpha.58 promoted read-only dict[str,int]
        "from hotloop import hotloop\n@hotloop\ndef f(x: int) -> set[int]:\n    return {x, x + 1}\n",
        "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> set[int]:\n    return {x * 2 for x in xs}\n",
    ]):
        dp = tmp_path / f"neg_{idx_neg}.py"
        dp.write_text(bad_src, encoding="utf-8")
        proc = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(dp), "--no-verify"], capture_output=True, text=True)
        assert (proc.returncode != 0) or ("Python-only entries: f" in (proc.stdout + proc.stderr))

    # Alpha.28 promotion: local non-escaping SetComp now lowers cleanly
    pos_sc_p = tmp_path / "pos_setcomp.py"
    pos_sc_p.write_text(
        "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> int:\n    return len({x * 2 for x in xs})\n",
        encoding="utf-8",
    )
    proc_sc = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(pos_sc_p), "--no-verify"], capture_output=True, text=True)
    assert proc_sc.returncode == 0 and "Python-only entries: f" not in (proc_sc.stdout + proc_sc.stderr)

    # Alpha.26 promotion: local non-escaping set(xs) now lowers cleanly
    pos_set_p = tmp_path / "pos_set.py"
    pos_set_p.write_text(
        "from hotloop import hotloop\n@hotloop\ndef f(xs: list[str]) -> int:\n    return len(set(xs))\n",
        encoding="utf-8",
    )
    proc_set = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(pos_set_p), "--no-verify"], capture_output=True, text=True)
    assert proc_set.returncode == 0 and "Python-only entries: f" not in (proc_set.stdout + proc_set.stderr)


def test_alpha23_unfamiliar_native_parity_and_boundaries(alpha23_uf_mod):
    # 1. Text normalization
    for txt in ("", "   ", "  ERROR\tUser   ALPHA\nLine2  ", "café\tLATTE  "):
        got = alpha23_uf_mod.uf_csv_log_sanitize(txt)
        assert got == alpha23_uf_mod.uf_csv_log_sanitize._original(txt)
        assert alpha23_uf_mod.uf_csv_log_sanitize._last_backend == "native"

    # 2. Entity matching (>= 16 triggers list[str] native)
    ents = [f"acme_corp_{i}" for i in range(20)] + ["acme", "sub_acme_x"]
    got_ent = alpha23_uf_mod.uf_prefix_entity_score("acme", ents, 5)
    assert got_ent == alpha23_uf_mod.uf_prefix_entity_score._original("acme", ents, 5)
    assert alpha23_uf_mod.uf_prefix_entity_score._last_backend == "native"

    # 3. Sentence segmentation
    doc = "First sentence. Second! Third? Short."
    assert alpha23_uf_mod.uf_sentence_split_lens(doc, 4) == alpha23_uf_mod.uf_sentence_split_lens._original(doc, 4)
    assert alpha23_uf_mod.uf_sentence_split_lens._last_backend == "native"

    # 4. Integer reduction (>= 8 default native)
    vals = [10, -3, 0, 7, 12, -9, 15, 22, 100, -5]
    wts = [1, 2, 3, -1, 4, 5, 2, -2, 3, 1]
    assert alpha23_uf_mod.uf_int_weighted_checksum(vals, wts, 0xFF) == alpha23_uf_mod.uf_int_weighted_checksum._original(vals, wts, 0xFF)
    assert alpha23_uf_mod.uf_int_weighted_checksum._last_backend == "native"

    # 5. Conditional band energy + 8. Multi-sensor fusion (float list + ndarray)
    f1 = [float(i % 13) * 0.5 - 2.0 for i in range(64)]
    f2 = [float(i % 7) * 0.4 + 0.1 for i in range(64)]
    f3 = [float(i % 5) * 0.3 - 0.5 for i in range(64)]
    assert math.isclose(
        alpha23_uf_mod.uf_float_band_energy(f1, f2, -1.0, 2.5),
        alpha23_uf_mod.uf_float_band_energy._original(f1, f2, -1.0, 2.5),
        rel_tol=1e-11,
    )
    assert alpha23_uf_mod.uf_float_band_energy._last_backend == "native"

    na = np.array(f1, dtype=np.float64)
    nb = np.array(f2, dtype=np.float64)
    nc = np.array(f3, dtype=np.float64)
    got_fus = alpha23_uf_mod.uf_multi_sensor_fusion(na, nb, nc, 0.25)
    assert isinstance(got_fus, np.float64)
    assert math.isclose(float(got_fus), alpha23_uf_mod.uf_multi_sensor_fusion._original(f1, f2, f3, 0.25), rel_tol=1e-11)

    # 6. Nested loops grid peaks
    grid = [float((r * 7 + c * 13) % 11) for r in range(12) for c in range(12)]
    assert alpha23_uf_mod.uf_nested_grid_peaks(grid, 12, 12) == alpha23_uf_mod.uf_nested_grid_peaks._original(grid, 12, 12)
    assert alpha23_uf_mod.uf_nested_grid_peaks._last_backend == "native"

    # 7. Dynamic programming coin change
    coins = [1, 3, 4, 7, 10, 15, 21, 25]
    assert alpha23_uf_mod.uf_coin_min_ways(coins, 63) == alpha23_uf_mod.uf_coin_min_ways._original(coins, 63)
    assert alpha23_uf_mod.uf_coin_min_ways._last_backend == "native"

    # 9. Mixed int list + float scalar
    assert math.isclose(
        alpha23_uf_mod.uf_mixed_threshold_stats(vals, 1.5, 5),
        alpha23_uf_mod.uf_mixed_threshold_stats._original(vals, 1.5, 5),
    )
    assert alpha23_uf_mod.uf_mixed_threshold_stats._last_backend == "native"

    # 10. Boundary & strict=True exception parity
    assert math.isclose(
        alpha23_uf_mod.uf_strict_zip_margin(f1, f2),
        alpha23_uf_mod.uf_strict_zip_margin._original(f1, f2),
        rel_tol=1e-11,
    )
    with pytest.raises(ValueError):
        alpha23_uf_mod.uf_strict_zip_margin(f1, f2[:-1])
