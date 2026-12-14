# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.26 Phase A closure audit tests: watcher security, set order/aliasing, list insert/remove, strided gather, branchless int unboxing."""
from __future__ import annotations

import importlib.util
import math
import os
import subprocess
import sys
import warnings

import numpy as np
import pytest

from hotloop.backends.mojo import MojoBackend


AUDIT26_MOD_SRC = """
import math
from hotloop import hotloop

def helper_scale(v: int) -> int:
    return v * 3

@hotloop(force_native=True)
def guarded_root_fn(x: int, factor: int = 2) -> int:
    return helper_scale(x) * factor + 1

@hotloop
def unguarded_scalar_fn(x: int, y: int = 5) -> int:
    return x + y

@hotloop(force_native=True)
def set_str_len_unique(xs: list[str]) -> int:
    return len(set(xs))

@hotloop(force_native=True)
def set_edge_ops(xs: list[int], words: list[str]) -> int:
    si: set[int] = set(xs)
    ss: set[str] = set(words)
    si.add(0)
    si.discard(-999999999)
    cp = si.copy()
    cp.add(42)
    return len(si) * 100 + len(cp) * 10 + len(sorted(ss))

@hotloop(force_native=True)
def list_str_insert_remove(words: list[str], extra: str, drop: str) -> int:
    out: list[str] = [w for w in words]
    out.insert(-10, extra)
    out.insert(999, extra)
    out.remove(drop)
    tot: int = 0
    for i, item in enumerate(out):
        tot += (i + 1) * len(item)
    return tot

@hotloop(force_native=True)
def list_int_remove_bool_test(vals: list[int]) -> int:
    out = [v for v in vals]
    out.remove(True)
    return len(out) * 100 + (out[0] if len(out) > 0 else -1)

@hotloop
def gather_strided_vmath_f64(xs: list[float], ys: list[float]) -> float:
    acc: float = 0.0
    for x, y in zip(xs, ys, strict=True):
        acc += math.hypot(x, y) + math.exp(min(x * 0.1, 2.0))
    return acc

@hotloop
def gather_strided_i64_sum(xs: list[int], ys: list[int]) -> int:
    acc: int = 0
    for x, y in zip(xs, ys, strict=True):
        acc += (x - y) * 2
    return acc

@hotloop(force_native=True)
def branchless_int_unbox_sum(xs: list[int]) -> int:
    tot: int = 0
    for x in xs:
        tot += x
    return tot
"""

AUDIT26_FALLBACK_SRC = """
from hotloop import hotloop

@hotloop(force_native=True)
def set_iter_mutate_fb(xs: list[int]) -> int:
    s: set[int] = set(xs)
    for x in s:
        if x > 0:
            s.add(x + 100)
    return len(s)

@hotloop(force_native=True)
def set_iter_order_seq_fb(words: list[str]) -> str:
    s: set[str] = set(words)
    out: str = ""
    for w in s:
        out += w + ","
    return out

@hotloop(force_native=True)
def set_iter_listcomp_fb(xs: list[int]) -> int:
    s: set[int] = set(xs)
    items = [x for x in s]
    return items[0] if len(items) > 0 else -1

@hotloop(force_native=True)
def set_iter_enumerate_fb(xs: list[int]) -> int:
    s: set[int] = set(xs)
    tot: int = 0
    for i, x in enumerate(s):
        tot += (i + 1) * x
    return tot

@hotloop(force_native=True)
def set_alias_name_fb(xs: list[int]) -> int:
    a: set[int] = set(xs)
    b = a
    b.add(9999)
    return len(a)

@hotloop(force_native=True)
def set_chained_alias_fb(xs: list[int]) -> int:
    a = b = set(xs)
    a.add(9999)
    return len(b)

@hotloop(force_native=True)
def list_chained_alias_fb(xs: list[int]) -> int:
    a = b = [1, 2]
    a.insert(0, 99)
    return len(b)
"""


def _load_mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_a1_watcher_and_dispatcher_root_security(tmp_path):
    p = tmp_path / "a1_sec.py"
    p.write_text(AUDIT26_MOD_SRC, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(p)
    assert ok, msg
    mod = _load_mod(p, "a26_a1_sec")

    assert mod.guarded_root_fn(4) == 25
    assert mod.guarded_root_fn._last_backend == "native"
    assert mod.unguarded_scalar_fn(4) == 9
    assert mod.unguarded_scalar_fn._last_backend == "native"

    # Helper globals mutation invalidates guarded dispatcher
    old_helper = mod.helper_scale
    try:
        mod.helper_scale = lambda v: v * 10
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.guarded_root_fn(4) == 81
            assert mod.guarded_root_fn._last_backend.startswith("python_fallback")
    finally:
        mod.helper_scale = old_helper

    # __defaults__ & __kwdefaults__ mutations detected by PyFunction watcher
    def _alt_def(x: int, factor: int = 10) -> int:
        return x * factor

    fn_orig = mod.unguarded_scalar_fn._original
    old_defs = fn_orig.__defaults__
    try:
        fn_orig.__defaults__ = (100,)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.unguarded_scalar_fn(4) == 104
            assert mod.unguarded_scalar_fn._last_backend.startswith("python_fallback")
    finally:
        fn_orig.__defaults__ = old_defs

    g_orig = mod.guarded_root_fn._original
    old_kw = g_orig.__kwdefaults__
    try:
        g_orig.__kwdefaults__ = {"extra": 50}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.guarded_root_fn(4) == 25
            assert mod.guarded_root_fn._last_backend.startswith("python_fallback")
    finally:
        g_orig.__kwdefaults__ = old_kw

    # _original replacement with same-code different-closure function must fall back cleanly
    def _make_closed(k: int):
        def _f(x: int, y: int = 5) -> int:
            return x + k + y
        return _f

    saved_u = mod.unguarded_scalar_fn._original
    try:
        mod.unguarded_scalar_fn._original = _make_closed(1000)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.unguarded_scalar_fn(4) == 1009
            assert mod.unguarded_scalar_fn._last_backend.startswith("python_fallback")
    finally:
        mod.unguarded_scalar_fn._original = saved_u

    # Builtin non-PyFunction replacement also falls back cleanly
    try:
        mod.unguarded_scalar_fn._original = lambda x, y=5: x - y
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.unguarded_scalar_fn(10, 3) == 7
            assert mod.unguarded_scalar_fn._last_backend.startswith("python_fallback")
    finally:
        mod.unguarded_scalar_fn._original = saved_u


def test_a2_set_semantics_hashseed_and_negative_fallbacks(tmp_path):
    p = tmp_path / "a2_pos.py"
    p.write_text(AUDIT26_MOD_SRC, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(p)
    assert ok, msg
    mod = _load_mod(p, "a26_a2_pos")

    # Differential test across distinct PYTHONHASHSEED values
    probe_cmd = (
        "import sys; sys.path.insert(0, " + repr(str(tmp_path)) + "); "
        "import a2_pos as m; "
        "w = ['alpha', 'café', '🚀', 'alpha', 'beta']; "
        "assert m.set_str_len_unique(w) == m.set_str_len_unique._original(w) == 4; "
        "assert m.set_str_len_unique._last_backend == 'native'; "
        "ints = [-(1<<62), (1<<62), 0, -1, 1, -1, (1<<30)-1, 1<<30]; "
        "assert m.set_edge_ops(ints, w) == m.set_edge_ops._original(ints, w); "
        "assert m.set_edge_ops._last_backend == 'native'; "
    )
    for seed in ("0", "42", "1337"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, "-c", probe_cmd], env=env, capture_output=True, text=True)
        assert r.returncode == 0, f"seed={seed}: {r.stderr}"

    # Lone surrogates must fall back cleanly on set[str]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sur_in = ["ok", "\ud800bad", "ok"]
        assert mod.set_str_len_unique(sur_in) == 2
        assert mod.set_str_len_unique._last_backend == "python_fallback_surrogate"

    # Negative controls: mutating set during iteration, order-sensitive set iteration, and container aliasing
    fb = tmp_path / "a2_fb.py"
    fb.write_text(AUDIT26_FALLBACK_SRC, encoding="utf-8")
    ok_fb, msg_fb, _ = MojoBackend().build_ast(fb)
    assert not ok_fb or "Python-only entries:" in msg_fb
    fb_mod = _load_mod(fb, "a26_a2_fb")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(RuntimeError):
            fb_mod.set_iter_mutate_fb([1, 2, 3])
        assert fb_mod.set_iter_mutate_fb._last_backend.startswith("python_fallback")

        for fn_nm, arg in [
            ("set_iter_order_seq_fb", ["b", "a", "c"]),
            ("set_iter_listcomp_fb", [10, 2, 99, -5]),
            ("set_iter_enumerate_fb", [10, 2, 99, -5]),
            ("set_alias_name_fb", [1, 2]),
            ("set_chained_alias_fb", [1, 2]),
            ("list_chained_alias_fb", [1, 2]),
        ]:
            fn = getattr(fb_mod, fn_nm)
            got = fn(arg)
            assert got == fn._original(arg)
            assert fn._last_backend.startswith("python_fallback"), (fn_nm, fn._last_backend)


def test_a3_list_insert_remove_semantics(tmp_path):
    p = tmp_path / "a3_list.py"
    p.write_text(AUDIT26_MOD_SRC, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(p)
    assert ok, msg
    mod = _load_mod(p, "a26_a3_list")

    words = ["beta", "café", "beta", "🚀"]
    got = mod.list_str_insert_remove(words, "head", "beta")
    assert got == mod.list_str_insert_remove._original(words, "head", "beta")
    assert mod.list_str_insert_remove._last_backend == "native"

    with pytest.raises(ValueError):
        mod.list_str_insert_remove([], "x", "missing")

    # Bool True removes 1 cleanly in list[int]
    assert mod.list_int_remove_bool_test([0, 1, 2, 1]) == mod.list_int_remove_bool_test._original([0, 1, 2, 1])
    assert mod.list_int_remove_bool_test._last_backend == "native"
    with pytest.raises(ValueError):
        mod.list_int_remove_bool_test([0, 2, 3])


def test_a4_a5_strided_gather_and_branchless_int_boundaries(tmp_path):
    p = tmp_path / "a45_mod.py"
    p.write_text(AUDIT26_MOD_SRC, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(p)
    assert ok, msg
    mod = _load_mod(p, "a26_a45")

    base_f = np.linspace(-3.0, 5.0, 64, dtype=np.float64)
    base_i = np.arange(-40, 40, dtype=np.int64)
    for n in (0, 1, 3, 4, 5, 8, 9, 17):
        vx = base_f[1 : 1 + n * 2 : 2]
        vy = base_f[1 + n * 2 :: -2][:n]
        vx.flags.writeable = False
        vy.flags.writeable = False
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got_f = mod.gather_strided_vmath_f64(vx, vy)
            exp_f = mod.gather_strided_vmath_f64._original(vx, vy)
        assert math.isclose(float(got_f), float(exp_f), rel_tol=1e-12)
        if n >= 4:
            assert mod.gather_strided_vmath_f64._last_backend == "native"

        ix = base_i[2 : 2 + n * 3 : 3]
        iy = base_i[2 + n * 3 :: -2][:n]
        ix.flags.writeable = False
        iy.flags.writeable = False
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got_i = mod.gather_strided_i64_sum(ix, iy)
            exp_i = mod.gather_strided_i64_sum._original(ix, iy)
        assert int(got_i) == int(exp_i)
        if n >= 4:
            assert mod.gather_strided_i64_sum._last_backend == "native"

    # Branchless int unboxing around 0, +/-1-digit, 2^30 boundary, 64-bit extremes, stack(>64), and bool/subclass rejection
    boundary_lists = [
        [0, 0, 0, 0, 1, -1, 0, -1],
        [(1 << 30) - 1, -((1 << 30) - 1), (1 << 30), -(1 << 30), 0, 1, -1, 42],
        [(1 << 62), -(1 << 62), (1 << 63) - 1, -(1 << 63) + 1] * 20,  # >64 heap path + alternating extremes
    ]
    for xs in boundary_lists:
        assert mod.branchless_int_unbox_sum(xs) == sum(xs)
        assert mod.branchless_int_unbox_sum._last_backend == "native"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.branchless_int_unbox_sum([1, 2, 3, True]) == 7
        assert mod.branchless_int_unbox_sum._last_backend == "python_fallback_semantics"
        assert mod.branchless_int_unbox_sum([1, 2, 3, 1 << 70]) == 6 + (1 << 70)
        assert mod.branchless_int_unbox_sum._last_backend == "python_fallback_overflow"
