# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.26 general Python coverage: local non-escaping set[int]/set[str], list.insert/remove."""
from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import pytest


GEN26_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def set_int_ops(xs: list[int], probes: list[int]) -> int:
    seen: set[int] = set()
    for x in xs:
        seen.add(x)
    seen.discard(999999)
    if len(probes) > 0 and probes[0] in seen:
        seen.remove(probes[0])
    hits: int = len(seen)
    for p in probes:
        if p in seen:
            hits += 10
        if p not in seen:
            hits += 1
    dup = seen.copy()
    dup.update(set(probes))
    if not bool(dup):
        return -1
    tot: int = 0
    for v in dup:
        tot += v
    seen.clear()
    return hits * 100 + len(seen) * 1000 + tot + len(sorted(dup))

@hotloop(force_native=True)
def set_str_dedup(words: list[str], extra: list[str]) -> int:
    seen: set[str] = set()
    for w in words:
        seen.add(w)
    for e in extra:
        seen.add(e)
    if "drop_me" in seen:
        seen.remove("drop_me")
    seen.discard("missing_word")
    ordered = sorted(seen)
    score: int = len(ordered) * 1000
    for i, item in enumerate(ordered):
        score += (i + 1) * len(item)
    return score

@hotloop(force_native=True)
def set_gen_and_eq(xs: list[int], thresh: int) -> int:
    a = set(x * 2 for x in xs if x > thresh)
    b = set(x * 2 for x in xs if x > thresh)
    if a != b:
        return -1
    if a == set(x * 2 + 1 for x in xs if x > thresh):
        return -2
    return sum(a)

@hotloop(force_native=True)
def set_missing_remove_err(xs: list[int], needle: int) -> int:
    s: set[int] = set(xs)
    s.remove(needle)
    return len(s)

@hotloop(force_native=True)
def list_insert_remove_int(xs: list[int], idx: int, val: int, drop: int) -> int:
    out = [i * 10 + 1 for i in range(len(xs))]
    out.insert(idx, val)
    out.remove(drop)
    acc: int = 0
    for i, v in enumerate(out):
        acc += (i + 1) * v
    return acc

@hotloop(force_native=True)
def list_remove_float_ops(xs: list[float], idx: int, val: float, drop: float) -> float:
    out = [float(i) + 1.5 for i in range(len(xs))]
    out.insert(idx, val)
    out.remove(drop)
    acc: float = 0.0
    for i, v in enumerate(out):
        acc += float(i + 1) * v
    return acc
"""

GEN26_FALLBACK_SRC = """
from hotloop import hotloop

@hotloop
def set_param_fallback(s: set[int]) -> int:
    return len(s)

@hotloop
def set_return_fallback(xs: list[int]) -> set[int]:
    return set(xs)
"""


def _load_gen26(tmp_path):
    p = tmp_path / "gen26_mod.py"
    p.write_text(GEN26_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("gen26_mod", p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gen26_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha26_local_sets_and_list_methods_native(tmp_path):
    mod = _load_gen26(tmp_path)

    for xs, probes in [
        ([1, 2, 2, 3, -5], [2, 99]),
        ([], [1, 2]),
        ([10, 20, 30], []),
    ]:
        got = mod.set_int_ops(xs, probes)
        assert mod.set_int_ops._last_backend == "native"
        assert got == mod.set_int_ops._original(xs, probes)

    words = ["beta", "alpha", "drop_me", "alpha", "café"]
    extra = ["gamma", "beta", "delta"]
    assert mod.set_str_dedup(words, extra) == mod.set_str_dedup._original(words, extra)
    assert mod.set_str_dedup._last_backend == "native"

    assert mod.set_gen_and_eq([1, 5, 3, 5, 8], 2) == mod.set_gen_and_eq._original([1, 5, 3, 5, 8], 2)
    assert mod.set_gen_and_eq._last_backend == "native"

    # Exception parity: KeyError on missing set.remove()
    assert mod.set_missing_remove_err([1, 2, 3], 2) == 2
    assert mod.set_missing_remove_err._last_backend == "native"
    with pytest.raises(KeyError):
        mod.set_missing_remove_err([1, 2, 3], 99)

    # list.insert clamping (negative, beyond len) and list.remove (first hit & ValueError)
    for idx, val, drop in [(0, 99, 11), (-1, 77, 1), (-100, 55, 21), (999, 88, 31)]:
        got_l = mod.list_insert_remove_int([1, 2, 3, 2], idx, val, drop)
        assert mod.list_insert_remove_int._last_backend == "native"
        assert got_l == mod.list_insert_remove_int._original([1, 2, 3, 2], idx, val, drop)

    with pytest.raises(ValueError):
        mod.list_insert_remove_int([1, 2, 3], 0, 5, 999)

    # list[float] remove NaN safety fallback vs normal remove
    got_f = mod.list_remove_float_ops([1.5, 2.5, 3.5], 1, 9.5, 2.5)
    assert mod.list_remove_float_ops._last_backend == "native"
    assert got_f == mod.list_remove_float_ops._original([1.5, 2.5, 3.5], 1, 9.5, 2.5)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            mod.list_remove_float_ops([1.0, float("nan")], 0, 2.0, float("nan"))
        assert mod.list_remove_float_ops._last_backend.startswith("python_fallback")

    # ABI boundary fallback for set params / return
    fb_p = tmp_path / "gen26_fb.py"
    fb_p.write_text(GEN26_FALLBACK_SRC, encoding="utf-8")
    from hotloop.backends.mojo import MojoBackend
    ok_fb, _, _ = MojoBackend().build_ast(fb_p)
    assert not ok_fb
    fb_spec = importlib.util.spec_from_file_location("gen26_fb", fb_p)
    fb_mod = importlib.util.module_from_spec(fb_spec)
    fb_spec.loader.exec_module(fb_mod)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert fb_mod.set_param_fallback({1, 2, 3}) == 3
        assert fb_mod.set_param_fallback._last_backend.startswith("python_fallback")
        assert fb_mod.set_return_fallback([1, 2, 2]) == {1, 2}
        assert fb_mod.set_return_fallback._last_backend.startswith("python_fallback")
