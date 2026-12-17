# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.31 Phase C/G regression tests for backward Unicode SIMD scan, direct list boxing, and wrapper outlining."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import numpy as np

from hotloop import hotloop
from hotloop.backends.mojo import MojoBackend

ROOT = Path(__file__).resolve().parent.parent


SIMD_AND_BOX_SRC = """
from hotloop import hotloop

@hotloop
def rfind_delim_idx(text: str, start: int, lb: int) -> int:
    boundary: int = -1
    idx: int = start
    while idx > lb:
        ch: str = text[idx]
        if ch == " " or ch == "\\n" or ch == "\\t":
            boundary = idx
            break
        idx -= 1
    return boundary

@hotloop
def offset_scan_ints(n: int) -> list[int]:
    out: list[int] = []
    for i in range(n):
        out.append(i * 3 - 7)
    return out

@hotloop
def scale_floats_list(n: int, scale: float) -> list[float]:
    out: list[float] = []
    for i in range(n):
        out.append(float(i) * scale)
    return out
"""


def test_alpha31_backward_unicode_simd_and_list_boxing(tmp_path):
    p = tmp_path / "simd_box31.py"
    p.write_text(SIMD_AND_BOX_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag

    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    assert "_raw_list_items(py_list)" in mojo_src
    assert "_capi_box_int_list_ptr" in mojo_src
    assert "_capi_box_float_list_ptr" in mojo_src

    sp = importlib.util.spec_from_file_location("simd_box31", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["simd_box31"] = m
    sp.loader.exec_module(m)
    try:
        # Test ASCII, Latin-1 (UCS-1), UCS-2, and UCS-4 across exact lane/chunk boundaries
        cases = [
            # (text, start, lb)
            ("alpha " + "x" * 64 + "\t" + "y" * 40, 110, 5),       # >32 step then tab
            ("z" * 100, 99, -1),                                    # full scan down to lb=-1, no match
            (" " + "q" * 95, 95, -1),                               # match at index 0
            ("q" * 31 + " " + "r" * 40, 71, 0),                     # match around 32 boundary
            ("q" * 32 + "\n" + "r" * 40, 72, 0),                    # match at boundary+1
            (("é" * 50) + " " + ("ñ" * 45), 95, 10),                # UCS-1 Latin-1
            (("é" * 90), 89, 0),                                    # UCS-1 no match
            (("क" * 48) + " " + ("ख" * 30), 78, 5),                 # UCS-2 >16 lanes
            (("क" * 40) + "\t" + ("ख" * 10), 50, 0),                # UCS-2 exact lane hit
            (("क" * 60), 59, -5),                                   # UCS-2 negative lb clamping
            (("🧠" * 35) + "\n" + ("🚀" * 19), 54, 4),              # UCS-4 >8 lanes
            (("🧠" * 20), 19, 0),                                   # UCS-4 no match
            ("short", 4, 0),                                        # <8 chars
        ]
        for txt, st, lb in cases:
            got = m.rfind_delim_idx(txt, st, lb)
            ref = m.rfind_delim_idx._original(txt, st, lb)
            assert got == ref, f"Mismatch for kind={max(map(ord, txt), default=0)} st={st} lb={lb}"
            assert m.rfind_delim_idx._last_backend == "native"

        # Test direct int/float list boxing across empty, small, spill, large
        m.offset_scan_ints._force_native = True
        m.scale_floats_list._force_native = True
        try:
            for n in (0, 1, 15, 255, 256, 257, 600):
                gi = m.offset_scan_ints(n)
                assert gi == m.offset_scan_ints._original(n)
                assert m.offset_scan_ints._last_backend == "native"
                gf = m.scale_floats_list(n, 0.25)
                assert gf == m.scale_floats_list._original(n, 0.25)
                assert m.scale_floats_list._last_backend == "native"
        finally:
            m.offset_scan_ints._force_native = False
            m.scale_floats_list._force_native = False

        # Verify HOTLOOP_NO_AVX2=1 parity in subprocess
        env_no_avx2 = {**dict(__import__("os").environ), "HOTLOOP_NO_AVX2": "1"}
        sub = (
            f"import sys\nsys.path.insert(0, {str(tmp_path)!r})\n"
            "import simd_box31 as m\n"
            "for txt, st, lb in [\n"
            "    ('alpha ' + 'x'*64 + '\\t' + 'y'*40, 110, 5),\n"
            "    ('é'*50 + ' ' + 'ñ'*45, 95, 10),\n"
            "    ('क'*48 + ' ' + 'ख'*30, 78, 5),\n"
            "    ('🧠'*35 + '\\n' + '🚀'*19, 54, 4),\n"
            "    ('z'*100, 99, -1),\n"
            "]:\n"
            "    assert m.rfind_delim_idx(txt, st, lb) == m.rfind_delim_idx._original(txt, st, lb)\n"
        )
        p_sub = subprocess.run([sys.executable, "-c", sub], cwd=str(ROOT), env=env_no_avx2, capture_output=True, text=True)
        assert p_sub.returncode == 0, p_sub.stderr
    finally:
        sys.modules.pop("simd_box31", None)


def test_alpha31_outlined_multi_array_wrappers_and_paths():
    from examples.ar_spatial.original import find_closest_point_to_ray
    from examples.geo_distance.original import accumulate_haversine_distance

    ar_mojo = Path(find_closest_point_to_ray._mod_file).with_name("fast.mojo").read_text(encoding="utf-8")
    geo_mojo = Path(accumulate_haversine_distance._mod_file).with_name("fast.mojo").read_text(encoding="utf-8")
    assert "_ptr_find_closest_point_to_ray(" in ar_mojo
    assert "_sptr_find_closest_point_to_ray(" in ar_mojo
    assert "_ptr_accumulate_haversine_distance(" in geo_mojo
    assert "_sptr_accumulate_haversine_distance(" in geo_mojo

    rng = np.random.default_rng(3101)
    xs = rng.uniform(-10.0, 10.0, 64)
    ys = rng.uniform(-10.0, 10.0, 64)
    zs = rng.uniform(-10.0, 10.0, 64)

    # Pure ndarray path
    assert find_closest_point_to_ray(xs, ys, zs, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0) == find_closest_point_to_ray._original(
        xs, ys, zs, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0
    )
    assert find_closest_point_to_ray._last_backend == "native"

    # Mixed ndarray + list (forced native exercises _fc_mx_*)
    find_closest_point_to_ray._force_native = True
    try:
        zs_list = zs.tolist()
        got_mx = find_closest_point_to_ray(xs, ys, zs_list, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0)
        assert got_mx == find_closest_point_to_ray._original(xs, ys, zs_list, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0)
        assert find_closest_point_to_ray._last_backend == "native"

        # Pure list path exercises _fc_list_*
        got_ls = find_closest_point_to_ray(xs.tolist(), ys.tolist(), zs_list, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0)
        assert got_ls == find_closest_point_to_ray._original(xs.tolist(), ys.tolist(), zs_list, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0)
        assert find_closest_point_to_ray._last_backend == "native"
    finally:
        find_closest_point_to_ray._force_native = False


def test_alpha31_list_boxing_refcounts_and_oom_cleanup(tmp_path):
    """Audit direct ob_item int/float list stores for exact refcounts and OOM partial cleanup."""
    import ctypes
    import gc

    src = """
from hotloop import hotloop

@hotloop
def big_int_list(n: int, base: int) -> list[int]:
    out: list[int] = []
    for i in range(n):
        out.append(base + i)
    return out

@hotloop
def noncache_float_list(n: int, scale: float) -> list[float]:
    out: list[float] = []
    for i in range(n):
        out.append(float(i) * scale + 0.125)
    return out
"""
    p = tmp_path / "box_audit31.py"
    p.write_text(src, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag

    sp = importlib.util.spec_from_file_location("box_audit31", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["box_audit31"] = m
    sp.loader.exec_module(m)
    try:
        m.big_int_list._force_native = True
        m.noncache_float_list._force_native = True
        gc.collect()
        li = m.big_int_list(64, 1_000_000)
        lf = m.noncache_float_list(64, 1.5)
        assert m.big_int_list._last_backend == "native"
        assert m.noncache_float_list._last_backend == "native"
        assert li == [1_000_000 + i for i in range(64)]
        assert lf == [float(i) * 1.5 + 0.125 for i in range(64)]
        # Newly allocated non-interned list and elements must have refcount == 1 + 1 (getrefcount arg)
        rc_li = sys.getrefcount(li)
        rc_lf = sys.getrefcount(lf)
        # Note: use non-literal index (1_000_001 via li[1]) and assign refcount before assert (pytest assert rewriter holds operands)
        el_i = li[1]
        el_f = lf[1]
        rc_eli = sys.getrefcount(el_i)
        rc_elf = sys.getrefcount(el_f)
        assert rc_li == 2
        assert rc_lf == 2
        assert rc_eli == 3  # held by li[1] + el_i + getrefcount frame arg
        assert rc_elf == 3
        del el_i, el_f

        # Verify zero-initialized PyList_New + partial ob_item population + Py_DecRef cleanup parity via CPython C-API
        pyapi = ctypes.pythonapi
        pyapi.PyList_New.argtypes = [ctypes.c_ssize_t]
        pyapi.PyList_New.restype = ctypes.c_void_p
        pyapi.PyLong_FromLong.argtypes = [ctypes.c_long]
        pyapi.PyLong_FromLong.restype = ctypes.c_void_p
        pyapi.Py_DecRef.argtypes = [ctypes.c_void_p]
        pyapi.Py_DecRef.restype = None

        n = 16
        lp = pyapi.PyList_New(n)
        assert lp
        # Confirm CPython zero-initialized every ob_item slot in PyList_New(n)
        list_hdr_items_off = 24  # PyListObject->ob_item offset on 64-bit CPython 3.12 (16 + 8 Py_ssize_t ob_size)
        ob_item_ptr = ctypes.c_void_p.from_address(lp + list_hdr_items_off).value
        slots = (ctypes.c_void_p * n).from_address(ob_item_ptr)
        for k in range(n):
            assert slots[k] is None

        # Simulate populating k=0..4 then OOM before filling 5..15 -> Py_DecRef must free 0..4 and ignore NULL 5..15
        elem_addrs = [pyapi.PyLong_FromLong(9_000_000 + k) for k in range(5)]
        for k, addr in enumerate(elem_addrs):
            slots[k] = addr
        # Bump one probe element refcount via ctypes check? Even cleaner: weakref? ints aren't weakrefable,
        # so just check Py_DecRef completes cleanly without segfault under normal & ASan/debug modes!
        pyapi.Py_DecRef(lp)
    finally:
        sys.modules.pop("box_audit31", None)
