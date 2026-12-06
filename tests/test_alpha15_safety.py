# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.15 safety tests: _ByteBuf format specs, heap growth, round/divmod overflow, list repeat refcounts, threads, surrogates, subclasses."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import gc
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tracemalloc
import warnings

import pytest


ROOT = Path(__file__).resolve().parent.parent

SAFETY_SRC = """from hotloop import hotloop

@hotloop(force_native=True)
def fmt_wide_heap_grow(n: int, x: float, s: str) -> str:
    return f"{n:=+0512d}|{s:_>512}|{x:+0256.4e}|{hex(n)}|{bin(n)}|{oct(n)}"

@hotloop(force_native=True)
def fmt_unicode_align(s: str) -> str:
    return f"[{s:<8}|{s:>8}|{s:^7}]"

@hotloop(force_native=True)
def fmt_param_identity(s: str) -> str:
    return f"{s:>3}"

@hotloop(force_native=True)
def fmt_native_direct_or_pad(s: str, direct: bool) -> str:
    if direct:
        return s
    return f"[{s:>3}]"

@hotloop(force_native=True)
def fmt_float_edge(x: float) -> str:
    return f"{x:+.2f}|{x:.2}|{x:08.2g}|{x:E}"

@hotloop(force_native=True)
def safe_round_divmod(x: float, a: int, b: int) -> list[int]:
    r: int = round(x)
    q, rem = divmod(a, b)
    return [r, q, rem]

@hotloop(force_native=True)
def safe_round_scalar(x: float) -> int:
    return round(x)

@hotloop(force_native=True)
def safe_divmod_sum(a: int, b: int) -> int:
    q, r = divmod(a, b)
    return q + r

@hotloop(force_native=True)
def safe_repeat_str(s: str, n: int) -> list[str]:
    return [s] * n

@hotloop(force_native=True)
def safe_repeat_str_native(s: str, n: int) -> str:
    xs: list[str] = [s] * n
    if not xs:
        return "empty"
    return f"{len(xs)}:{xs[0]}"

@hotloop(force_native=True)
def safe_repeat_int_left(n: int) -> list[int]:
    return n * [7]

@hotloop(force_native=True)
def consume_list_str_head(xs: list[str], extra: str) -> str:
    if not xs:
        return extra
    return f"{xs[0]}:{extra}"
"""


class _SubStr(str):
    pass


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(SAFETY_SRC, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_path), "--no-verify"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha15_safety_abi_memory_and_edge_cases(tmp_path):
    mod = _build_and_load(tmp_path, "alpha15_safety_mod")

    # 1. >256B heap realloc _ByteBuf formatting + Unicode alignments + empty string
    for n in (0, -42, (1 << 40) + 9):
        for x in (0.0, -0.0, -3.5, 1e-9):
            res = mod.fmt_wide_heap_grow(n, x, "α🚀")
            assert res == mod.fmt_wide_heap_grow._original(n, x, "α🚀")
            assert mod.fmt_wide_heap_grow._last_backend == "native"

    for s in ("", "x", "🚀β", "héllo", "abcdef"):
        assert mod.fmt_unicode_align(s) == mod.fmt_unicode_align._original(s)
        assert mod.fmt_unicode_align._last_backend == "native"

    # 2. Float specials: -0.0, nan, -nan, inf, -inf
    for x in (0.0, -0.0, float("nan"), -float("nan"), float("inf"), -float("inf")):
        assert mod.fmt_float_edge(x) == mod.fmt_float_edge._original(x)
        assert mod.fmt_float_edge._last_backend == "native"

    # 3. Direct parameter identity + refcount invariance (native + safe fallback parity)
    long_p = "alpha_omega_parameter"
    base_p_rc = sys.getrefcount(long_p)
    out_nat = mod.fmt_native_direct_or_pad(long_p, True)
    assert out_nat is long_p
    assert mod.fmt_native_direct_or_pad._last_backend == "native"
    del out_nat
    out_pad = mod.fmt_native_direct_or_pad("x", False)
    assert out_pad == "[  x]"
    assert mod.fmt_native_direct_or_pad._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out_p = mod.fmt_param_identity(long_p)
    assert out_p is long_p
    del out_p
    assert sys.getrefcount(long_p) == base_p_rc

    # 4. List repeat alias identity, negative/zero counts, native String/Int repeat & refcount stability
    assert mod.safe_repeat_str_native(long_p, -5) == "empty"
    assert mod.safe_repeat_str_native._last_backend == "native"
    assert mod.safe_repeat_str_native(long_p, 0) == "empty"
    assert mod.safe_repeat_str_native(long_p, 4) == f"4:{long_p}"
    assert mod.safe_repeat_str_native._last_backend == "native"

    assert mod.safe_repeat_int_left(-3) == []
    assert mod.safe_repeat_int_left._last_backend == "native"
    assert mod.safe_repeat_int_left(0) == []
    assert mod.safe_repeat_int_left(5) == [7, 7, 7, 7, 7]
    assert mod.safe_repeat_int_left._last_backend == "native"

    base_p_rc = sys.getrefcount(long_p)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.safe_repeat_str(long_p, -5) == []
        assert mod.safe_repeat_str._last_backend == "python_fallback_semantics"
        rep_out = mod.safe_repeat_str(long_p, 12)
    assert len(rep_out) == 12
    assert all(elt is long_p for elt in rep_out)
    del rep_out
    gc.collect()
    assert sys.getrefcount(long_p) == base_p_rc

    # 5. Fused fast-dispatch list[str] + extra arg path
    items = ["a" * 3, "β" * 10, "gamma" * 20]
    base_item_rc = sys.getrefcount(items)
    assert mod.consume_list_str_head(items, "tail") == "aaa:tail"
    assert mod.consume_list_str_head._last_backend == "native"
    assert sys.getrefcount(items) == base_item_rc

    # 6. Subclass and lone surrogate safe fallback
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sub = _SubStr("sub_val")
        assert mod.fmt_unicode_align(sub) == mod.fmt_unicode_align._original(sub)
        assert mod.fmt_unicode_align._last_backend == "python_fallback_semantics"
        assert mod.fmt_param_identity(sub) is sub

        surr = "\ud800"
        assert mod.fmt_unicode_align(surr) == mod.fmt_unicode_align._original(surr)
        assert mod.fmt_unicode_align._last_backend == "python_fallback_surrogate"
        assert mod.consume_list_str_head([surr], "ok") == f"{surr}:ok"
        assert mod.consume_list_str_head._last_backend == "python_fallback_surrogate"

    # 7. round / divmod exceptions & signed int64 overflow fallback parity
    with pytest.raises(ValueError):
        mod.safe_round_scalar(float("nan"))
    with pytest.raises(OverflowError):
        mod.safe_round_scalar(float("inf"))
    with pytest.raises(OverflowError):
        mod.safe_round_scalar(-float("inf"))
    with pytest.raises(ZeroDivisionError):
        mod.safe_divmod_sum(42, 0)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.safe_round_scalar(1e30) == round(1e30)
        assert "python_fallback" in mod.safe_round_scalar._last_backend
        assert mod.safe_divmod_sum(-(1 << 63), -1) == sum(divmod(-(1 << 63), -1))
        assert "python_fallback" in mod.safe_divmod_sum._last_backend

    # 8. Repeat tracemalloc leak check across 600 calls
    gc.collect()
    tracemalloc.start()
    snap0 = tracemalloc.take_snapshot()
    for i in range(600):
        s1 = mod.fmt_wide_heap_grow(i - 300, (i % 13) * 0.5, "αβ")
        assert len(s1) > 1000
        l1 = mod.safe_round_divmod(float(i) + 0.5, i - 250, 7)
        assert len(l1) == 3
        l2 = mod.safe_repeat_int_left(i % 5)
        assert len(l2) == (i % 5)
        s1b = mod.safe_repeat_str_native(long_p, (i % 4) - 1)
        assert s1b == ("empty" if (i % 4) - 1 <= 0 else f"{(i % 4) - 1}:{long_p}")
        s2 = mod.consume_list_str_head(items, "x")
        assert s2 == "aaa:x"
    gc.collect()
    snap1 = tracemalloc.take_snapshot()
    tracemalloc.stop()
    growth = sum(stat.size_diff for stat in snap1.compare_to(snap0, "lineno") if stat.size_diff > 0)
    assert growth < 64 * 1024, f"Unexpected memory growth: {growth} bytes"
    assert sys.getrefcount(long_p) == base_p_rc

    # 9. Multi-threaded stress under GIL
    def _worker(tid: int) -> None:
        for k in range(250):
            s_in = f"t{tid}_{k}"
            r = mod.fmt_unicode_align(s_in)
            assert r == f"[{s_in:<8}|{s_in:>8}|{s_in:^7}]"
            d = mod.safe_round_divmod(k + 0.5, k + 17, 5)
            assert d == [round(k + 0.5), *divmod(k + 17, 5)]
            rep = mod.safe_repeat_int_left(k % 4)
            assert rep == [7] * (k % 4)
            reps = mod.safe_repeat_str_native("ok", k % 3)
            assert reps == ("empty" if k % 3 == 0 else f"{k % 3}:ok")

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker, tid) for tid in range(8)]
        for fut in futs:
            fut.result()
