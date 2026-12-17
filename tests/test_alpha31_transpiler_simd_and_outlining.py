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
    assert "_bw_find_last_lane32(" in mojo_src
    assert "_bw_find_last_lane16_u16(" in mojo_src
    assert "_bw_find_last_lane8_u32(" in mojo_src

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
    assert "@no_inline\ndef _fc_list_find_closest_point_to_ray(" in ar_mojo
    assert "@no_inline\ndef _fc_mx_find_closest_point_to_ray(" in ar_mojo
    assert "@no_inline\ndef _fc_list_accumulate_haversine_distance(" in geo_mojo
    assert "@no_inline\ndef _fc_mx_accumulate_haversine_distance(" in geo_mojo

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
