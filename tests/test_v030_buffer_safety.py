"""v0.3.0 safety, buffer-pinning, bounds-elimination, StaticTuple, and List[_PyStr] adversarial tests."""
import array
from pathlib import Path
import sys

import numpy as np
import pytest

from hotloop import HotloopNativeExecutionError, hotloop
from hotloop.backends.mojo import MojoBackend

ROOT = Path(__file__).resolve().parents[1]


class SubArray(np.ndarray):
    pass


class SubStr(str):
    pass


def test_examples_no_unsafe_pointer_shortcuts():
    for app in (
        "quant_backtest",
        "pii_scrubber",
        "pdf_cleaner",
        "ocr_matcher",
        "geo_distance",
        "ar_spatial",
        "rag_chunker",
    ):
        mj = ROOT / "examples" / app / "fast.mojo"
        src = mj.read_text(encoding="utf-8")
        assert "unsafe_from_address" not in src, f"unsafe_from_address found in {mj}"
        assert "ctypes.data" not in src, f"ctypes.data found in {mj}"


def test_buffer_pinning_and_adversarial_layouts(tmp_path):
    mod_file = tmp_path / "buf_adv.py"
    mod_file.write_text(
        """
from hotloop import hotloop

@hotloop
def dot_check(xs: list[float], ys: list[float]) -> float:
    n: int = len(xs)
    if n == 0 or len(ys) != n:
        return 0.0
    acc: float = 0.0
    for i in range(n):
        acc += xs[i] * ys[i]
    return acc

@hotloop
def first_elem(xs: list[float]) -> float:
    return xs[0]
""",
        encoding="utf-8",
    )
    ok, msg, _ = MojoBackend().build_ast(str(mod_file), mod_name="fast")
    assert ok, msg

    import importlib.util
    spec = importlib.util.spec_from_file_location("v030_buf_adv", str(mod_file))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v030_buf_adv"] = mod
    spec.loader.exec_module(mod)

    x = np.linspace(1.0, 100.0, 256, dtype=np.float64)
    y = np.linspace(-2.0, 3.0, 256, dtype=np.float64)
    assert mod.dot_check(x, y) == pytest.approx(mod.dot_check._original(x, y))
    assert mod.dot_check._last_backend == "native"

    # Array / memoryview buffer pinning on valid 1D aligned float64
    arr_d = array.array("d", x)
    mv_d = memoryview(arr_d)
    assert mod.dot_check(arr_d, mv_d) == pytest.approx(mod.dot_check._original(arr_d, mv_d))
    assert mod.dot_check._last_backend == "native"

    # Subclass must be rejected to Python semantics
    sub = x.view(SubArray)
    assert mod.dot_check(sub, y) == pytest.approx(mod.dot_check._original(sub, y))
    assert mod.dot_check._last_backend == "python_fallback_semantics"

    # Invalid layouts / dtypes / strides / alignments must fall back cleanly & fail in strict
    strict_dot = hotloop(strict=True)(mod.dot_check._original)
    strict_first = hotloop(strict=True)(mod.first_elem._original)
    unaligned = np.ndarray(32, dtype="float64", buffer=bytearray(32 * 8 + 1), offset=1)
    unaligned[:] = 1.0
    bad_objs = [
        np.ones(64, dtype="float32"),
        np.ones(64, dtype=">f8"),
        np.ones(128, dtype="float64")[::2],
        np.ones(64, dtype="float64")[::-1],
        np.ones((8, 8), dtype="float64"),
        unaligned,
    ]
    for bad in bad_objs:
        res = mod.first_elem(bad)
        assert np.array_equal(res, mod.first_elem._original(bad))
        assert mod.first_elem._last_backend == "python_fallback_semantics"
        with pytest.raises(HotloopNativeExecutionError):
            strict_first(bad)

    # Released memoryview -> ValueError parity
    mv2 = memoryview(bytearray(16 * 8)).cast("d")
    mv2.release()
    with pytest.raises(ValueError):
        mod.first_elem(mv2)

    # Empty buffer -> IndexError parity
    with pytest.raises(IndexError):
        mod.first_elem(np.array([], dtype=np.float64))

    # Native float division by zero vs list ZeroDivisionError parity on buffer calls
    div_file = tmp_path / "buf_div.py"
    div_file.write_text(
        """
from hotloop import hotloop

@hotloop(force_native=True)
def div_zero(xs: list[float]) -> float:
    acc: float = 0.0
    for i in range(len(xs)):
        acc += xs[i] / 0.0
    return acc
""",
        encoding="utf-8",
    )
    ok2, msg2, _ = MojoBackend().build_ast(str(div_file), mod_name="fast")
    assert ok2, msg2
    spec2 = importlib.util.spec_from_file_location("v030_buf_div", str(div_file))
    mod2 = importlib.util.module_from_spec(spec2)
    sys.modules["v030_buf_div"] = mod2
    spec2.loader.exec_module(mod2)

    arr_ones = np.ones(32, dtype=np.float64)
    # NumPy scalar / 0.0 -> +inf (fallback IEEE behavior) vs list[float] ZeroDivisionError
    res_np = mod2.div_zero(arr_ones)
    assert np.isinf(res_np)
    with pytest.raises(ZeroDivisionError):
        mod2.div_zero([1.0] * 32)


def test_unequal_bounds_statictuple_and_pystr_list_parity(tmp_path):
    sys.path.insert(0, str(ROOT))
    from examples.geo_distance.original import accumulate_haversine_distance
    from examples.ocr_matcher.original import find_closest_match
    from examples.pii_scrubber.original import scrub_pii
    from examples.quant_backtest.original import stateful_trailing_backtest

    # geo_distance must preserve IndexError when lons is shorter than lats despite lats bounds-elim
    lats = np.linspace(10.0, 20.0, 64, dtype=np.float64)
    lons_short = np.linspace(10.0, 20.0, 16, dtype=np.float64)
    with pytest.raises(IndexError):
        accumulate_haversine_distance(lats, lons_short)

    # quant_backtest parity on masked LCG & edge stops
    for args in [(1000, 100.0, 0.05, 0.001), (10, 50.0, 0.0, 0.0), (0, 99.5, 0.1, 0.01)]:
        assert stateful_trailing_backtest(*args) == pytest.approx(
            stateful_trailing_backtest._original(*args)
        )

    # pii_scrubber Verhoeff StaticTuple & boundary checks parity
    sample = (
        "ID ABCDE1234F edge +919876543210 PAN XYZAB9999K "
        "aadhaar 234123412341 end XABCDE1234F A123456789 "
        "short +1 hello"
    )
    assert scrub_pii(sample) == scrub_pii._original(sample)
    assert scrub_pii._last_backend == "native"

    # ocr_matcher List[_PyStr] Unicode + subclass + surrogate safety
    cands = ["café", "नमस्ते🚀", "invoice", "invoicing", "hello"] * 10
    assert find_closest_match("invoic", cands, 3) == find_closest_match._original("invoic", cands, 3)
    assert find_closest_match._last_backend == "native"
    assert find_closest_match("नमस्ते🚀", cands, 2) == find_closest_match._original("नमस्ते🚀", cands, 2)
    assert find_closest_match._last_backend == "native"

    sub_cands = [SubStr("hello"), "world"] * 20
    assert find_closest_match("hello", sub_cands, 2) == find_closest_match._original("hello", sub_cands, 2)
    assert find_closest_match._last_backend == "python_fallback_semantics"

    surrogate_cands = ["abc", "\ud800bad"] * 20
    assert find_closest_match("abc", surrogate_cands, 2) == find_closest_match._original("abc", surrogate_cands, 2)
    assert find_closest_match._last_backend == "python_fallback_surrogate"

def test_numeric_lease_live_pinning_and_release():
    from hotloop._buffer import numeric_lease, numeric_lease_info

    # Active buffer lease must block resize on ndarray and BufferError on array.array
    arr = np.arange(16, dtype=np.float64)
    addr, length, pin = numeric_lease(arr, "float64")
    assert addr != 0 and length == 16 and pin is not None
    try:
        with pytest.raises(ValueError):
            arr.resize((4,), refcheck=True)
    finally:
        pin.release()
    arr.resize((4,), refcheck=True)
    assert len(arr) == 4

    # Array lease must block mutation while active and allow after release
    a = array.array("d", [1.0, 2.0, 3.0])
    addr_a, len_a, pin_a = numeric_lease(a, "float64")
    assert addr_a != 0 and len_a == 3 and pin_a is not None
    try:
        with pytest.raises(BufferError):
            a.append(4.0)
    finally:
        pin_a.release()
    a.append(4.0)
    assert len(a) == 4

    # Adversarial views must be rejected (0-stride broadcast, negative stride, readonly byte mismatch, 2D)
    bcast = np.broadcast_to(np.array([1.0]), (8,))
    rev = np.arange(8, dtype=np.float64)[::-1]
    mat = np.ones((4, 2), dtype=np.float64)
    assert numeric_lease(bcast, "float64")[2] is None
    assert numeric_lease(rev, "float64")[2] is None
    assert numeric_lease(mat, "float64")[2] is None
    assert numeric_lease(np.arange(8, dtype=np.uint64), "float64")[2] is None
    assert numeric_lease(bytearray(b"abcdefgh"), "float64")[2] is None
    assert numeric_lease_info([1.0, 2.0], "float64")[:2] == (0, -1)


def test_rag_slice_list_identity_unicode_surrogate_and_refcounts():
    import gc
    sys.path.insert(0, str(ROOT))
    from examples.rag_chunker.original import chunk_document

    # Full slice preserves exact CPython object identity (chunks[0] is text)
    full_txt = "Hello Mojo Hotloop! " * 30
    chunks = chunk_document(full_txt, 10000, 0)
    assert len(chunks) == 1
    assert chunks[0] is full_txt
    assert chunk_document._last_backend == "native"

    # Single-char Latin-1 singleton identity parity
    one = "x"
    c1 = chunk_document(one, 10, 0)
    assert c1 == ["x"] and c1[0] is one

    # Empty string and clamped step parity
    assert chunk_document("", 100, 10) == []
    assert chunk_document(full_txt, 0, 0) == []
    assert chunk_document(full_txt, 10, 10) == chunk_document._original(full_txt, 10, 10)
    assert chunk_document._last_backend == "native"

    # Non-ASCII UTF-8 (Latin-1 accented + Devanagari + 4-byte emoji)
    uni = "café नमस्ते 🚀 alpha beta gamma. " * 25
    assert chunk_document(uni, 45, 10) == chunk_document._original(uni, 45, 10)
    assert chunk_document._last_backend == "native"

    # Lone surrogate safety parity
    surr = "prefix \ud800 middle \udfff suffix. " * 15
    assert chunk_document(surr, 20, 5) == chunk_document._original(surr, 20, 5)

    # Subclass str must be rejected to python semantics
    sub = SubStr("word " * 80)
    sub_res = chunk_document(sub, 50, 10)
    assert sub_res == chunk_document._original(sub, 50, 10)
    assert chunk_document._last_backend == "python_fallback_semantics"

    # Exception parity: wrong argument types -> TypeError matching CPython
    with pytest.raises(TypeError):
        chunk_document(123, 10, 5)
    with pytest.raises(TypeError):
        chunk_document(uni, "bad", 5)

    # Refcount leak audit across repeated native calls and error calls
    gc.collect()
    base_rc = sys.getrefcount(uni)
    for _ in range(1000):
        out = chunk_document(uni, 60, 15)
        del out
    gc.collect()
    assert sys.getrefcount(uni) == base_rc

    for _ in range(200):
        with pytest.raises(TypeError):
            chunk_document(uni, "bad", 5)
    gc.collect()
    assert sys.getrefcount(uni) == base_rc


def test_slice_list_return_provenance_restrictions():
    import ast
    import inspect
    import textwrap
    from hotloop._return_origin import is_slice_list_str_eligible

    sys.path.insert(0, str(ROOT))
    from examples.rag_chunker.original import chunk_document

    def _fn_ast(fn):
        return ast.parse(textwrap.dedent(inspect.getsource(fn))).body[0]

    assert is_slice_list_str_eligible(_fn_ast(chunk_document._original)) is not None

    def bad_literal(s: str) -> list[str]:
        out: list[str] = []
        for i in range(0, len(s), 4):
            out.append("prefix")
        return out

    def bad_step_slice(s: str) -> list[str]:
        out: list[str] = []
        for i in range(0, len(s), 4):
            out.append(s[i : i + 4 : 2])
        return out

    def bad_alias(s: str) -> list[str]:
        out: list[str] = []
        alias = out
        for i in range(0, len(s), 4):
            alias.append(s[i : i + 4])
        return out

    def bad_param_reassign(s: str) -> list[str]:
        s = s.strip()
        out: list[str] = []
        for i in range(0, len(s), 4):
            out.append(s[i : i + 4])
        return out

    assert is_slice_list_str_eligible(_fn_ast(bad_literal)) is None
    assert is_slice_list_str_eligible(_fn_ast(bad_step_slice)) is None
    assert is_slice_list_str_eligible(_fn_ast(bad_alias)) is None
    assert is_slice_list_str_eligible(_fn_ast(bad_param_reassign)) is None


def test_concurrent_calls_and_transient_buffers():
    import threading

    sys.path.insert(0, str(ROOT))
    from examples.geo_distance.original import accumulate_haversine_distance
    from examples.ar_spatial.original import find_closest_point_to_ray
    from examples.rag_chunker.original import chunk_document

    lats = np.linspace(12.0, 48.0, 256, dtype=np.float64)
    lons = np.linspace(-70.0, 20.0, 256, dtype=np.float64)
    pts = np.linspace(-10.0, 10.0, 300, dtype=np.float64)
    txt = "Concurrent benchmark chunking payload sentence. " * 20

    ref_geo = accumulate_haversine_distance._original(lats, lons)
    ref_ar = find_closest_point_to_ray._original(pts, pts, pts, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    ref_rag = chunk_document._original(txt, 50, 10)

    errors = []

    def worker(tid: int):
        try:
            for i in range(60):
                assert accumulate_haversine_distance(lats, lons) == pytest.approx(ref_geo)
                assert find_closest_point_to_ray(
                    pts, pts, pts, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0
                ) == pytest.approx(ref_ar)
                assert chunk_document(txt, 50, 10) == ref_rag
                if i % 10 == 0:
                    tmp_a = np.ones(32, dtype=np.float64) * (tid + 1)
                    tmp_b = np.ones(32, dtype=np.float64) * (tid + 2)
                    val = accumulate_haversine_distance(tmp_a, tmp_b)
                    assert np.isfinite(val)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"Concurrent native execution errors: {errors}"


def test_corrupted_so_manifest_and_world_writable_cache(tmp_path):
    import importlib.util
    import os
    from hotloop._native_cache import verify_cache_directory

    ww_dir = tmp_path / "ww_cache"
    ww_dir.mkdir()
    os.chmod(ww_dir, 0o777)
def test_corrupted_so_manifest_and_world_writable_cache(tmp_path):
    import hashlib
    import json
    import os
    import subprocess
    from pathlib import Path
    from hotloop._native_cache import (
        binary_path,
        checked_binary,
        manifest_path,
        read_manifest,
        verify_cache_directory,
    )

    ww_dir = tmp_path / "ww_cache"
    ww_dir.mkdir()
    os.chmod(ww_dir, 0o777)
    try:
        with pytest.raises(ValueError):
            verify_cache_directory(ww_dir)
    finally:
        os.chmod(ww_dir, 0o755)

    bad_manifest = tmp_path / "corrupt.json"
    bad_manifest.write_text("{corrupt json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        read_manifest(bad_manifest)

    cache_sub = tmp_path / "cache_sub"
    cache_sub.mkdir()
    os.chmod(cache_sub, 0o755)
    raw_bytes = b"\x7fELF_TEST_PAYLOAD"
    so_digest = hashlib.sha256(raw_bytes).hexdigest()
    gen_digest = "a" * 64
    fake_identity = {
        "schema": 4,
        "source_file": "sample.py",
        "source_sha256": "0" * 64,
        "module": "fast",
        "context": {},
    }
    real_so = binary_path(cache_sub, fake_identity, so_digest)
    real_manifest = manifest_path(cache_sub, fake_identity, gen_digest)
    real_so.write_bytes(raw_bytes)
    payload = dict(fake_identity, so_sha256=so_digest, generated_sha256=gen_digest)
    assert checked_binary(real_manifest, payload, fake_identity) == real_so

    real_so.write_bytes(b"\x7fELF_TAMPERED_!!!")
    with pytest.raises(ValueError, match="SHA256 verification"):
        checked_binary(real_manifest, payload, fake_identity)

    mod_dir = tmp_path / "work"
    mod_dir.mkdir()
    os.chmod(mod_dir, 0o755)
    mod_path = mod_dir / "corrupt_mod.py"
    mod_path.write_text(
        f"""
from hotloop import hotloop

@hotloop
def sum_floats_corrupt_audit(xs: list[float]) -> float:
    # unique salt: {tmp_path.name}
    n: int = len(xs)
    acc: float = 0.0
    for i in range(n):
        acc += xs[i]
    return acc
""",
        encoding="utf-8",
    )

    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    os.chmod(fake_home, 0o755)
    child_env = dict(os.environ, HOME=str(fake_home))

    p1 = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util, numpy as np, sys; "
                "from hotloop.backends.mojo import MojoBackend; "
                f"ok, msg, _ = MojoBackend().build_ast({str(mod_path)!r}, mod_name='fast'); "
                "assert ok, msg; "
                f"spec = importlib.util.spec_from_file_location('cm1', {str(mod_path)!r}); "
                "m = importlib.util.module_from_spec(spec); sys.modules['cm1'] = m; "
                "spec.loader.exec_module(m); "
                "res = m.sum_floats_corrupt_audit(np.ones(64, dtype=np.float64)); "
                "print(m.sum_floats_corrupt_audit._last_backend); "
                "assert res == 64.0"
            ),
        ],
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert p1.stdout.strip().splitlines()[-1] == "native"

    # Corrupt all built/cached .so files under tmp_path while unmapped, verify child fails closed
    sos = list(tmp_path.rglob("*.so"))
    assert sos, f"Expected compiled .so under {tmp_path}"
    for so in sos:
        so.unlink()
        so.write_bytes(b"NOT_AN_ELF_BINARY_CORRUPTED_SO")

    p2 = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util, numpy as np, sys; "
                f"spec = importlib.util.spec_from_file_location('cm2', {str(mod_path)!r}); "
                "m = importlib.util.module_from_spec(spec); sys.modules['cm2'] = m; "
                "spec.loader.exec_module(m); "
                "res = m.sum_floats_corrupt_audit(np.ones(64, dtype=np.float64)); "
                "print(m.sum_floats_corrupt_audit._last_backend); "
                "assert res == 64.0"
            ),
        ],
        env=child_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert p2.stdout.strip().splitlines()[-1] == "python_fallback"
    assert "SHA256 verification" in p2.stderr


def test_simd_argmin_sum_edge_cases_bounds_ties_and_domain_errors(tmp_path):
    import importlib.util

    sys.path.insert(0, str(ROOT))
    from examples.ar_spatial.original import find_closest_point_to_ray
    from examples.geo_distance.original import accumulate_haversine_distance

    # 1. geo_distance unequal array length across SIMD threshold must raise IndexError
    lats_65 = np.linspace(10.0, 20.0, 65, dtype=np.float64)
    lons_17 = np.linspace(10.0, 20.0, 17, dtype=np.float64)
    with pytest.raises(IndexError):
        accumulate_haversine_distance(lats_65, lons_17)

    # Odd / unaligned lengths across SIMD + scalar tail -> exact float type and value parity
    for ln in (0, 1, 2, 5, 7, 8, 9, 13, 17, 65, 259):
        la = np.linspace(12.0, 45.0, ln, dtype=np.float64)
        lo = np.linspace(-70.0, 25.0, ln, dtype=np.float64)
        res = accumulate_haversine_distance(la, lo)
        ref = accumulate_haversine_distance._original(la, lo)
        assert type(res) is float
        assert res == pytest.approx(ref, rel=1e-12, abs=1e-12)

    # 2. ar_spatial tie-breaking, NaN skipping, and unequal bounds across SIMD lanes
    # Equal points at indices 1, 5, 9, 13, 17 across 4-wide SIMD vectors (len >= 16 triggers native SIMD!) -> picks 1
    xs = np.array([10.0, 1.0, 8.0, 7.0, 6.0, 1.0, 5.0, 4.0, 3.0, 1.0, 2.0, 9.0, 11.0, 1.0, 12.0, 13.0, 14.0, 1.0, 15.0, 16.0], dtype=np.float64)
    ys = np.zeros(20, dtype=np.float64)
    zs = np.ones(20, dtype=np.float64)
    idx_tie = find_closest_point_to_ray(xs, ys, zs, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
    assert idx_tie == find_closest_point_to_ray._original(xs, ys, zs, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0) == 1
    assert find_closest_point_to_ray._last_backend == "native"

    # Also test tie inside the exact same SIMD vector (indices 2 and 3) + scalar tail
    xs2 = np.array([10.0, 9.0, 0.5, 0.5] + [8.0] * 17, dtype=np.float64)
    assert find_closest_point_to_ray(xs2, np.zeros(21), np.ones(21), 0.0, 0.0, 0.0, 0.0, 0.0, 1.0) == 2

    # NaN mixed into SIMD vector -> must skip NaN and pick exact Python winner
    xs_nan = np.array([float("nan"), 10.0, float("nan"), 9.0, 2.0, float("nan"), 5.0, 6.0, 3.0, 4.0] + [11.0] * 10, dtype=np.float64)
    ys_nan = np.zeros(20, dtype=np.float64)
    zs_nan = np.ones(20, dtype=np.float64)
    assert find_closest_point_to_ray(xs_nan, ys_nan, zs_nan, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0) == 4
    assert find_closest_point_to_ray._last_backend == "native"

    assert find_closest_point_to_ray(xs, ys, np.ones(25, dtype=np.float64), 0.0, 0.0, 0.0, 0.0, 0.0, 1.0) == -1
    assert find_closest_point_to_ray._last_backend == "native"

    # 3. Unclamped math.sqrt inside SIMD loop must preserve ValueError on negative element
    sqrt_mod = tmp_path / "simd_sqrt.py"
    sqrt_mod.write_text(
        """
import math
from hotloop import hotloop

@hotloop
def sum_sqrt_arr(xs: list[float]) -> float:
    n: int = len(xs)
    acc: float = 0.0
    for i in range(n):
        acc += math.sqrt(xs[i])
    return acc
""",
        encoding="utf-8",
    )
    ok, msg, _ = MojoBackend().build_ast(str(sqrt_mod), mod_name="fast")
    assert ok, msg
    spec = importlib.util.spec_from_file_location("v030_simd_sqrt", str(sqrt_mod))
    sm = importlib.util.module_from_spec(spec)
    sys.modules["v030_simd_sqrt"] = sm
    spec.loader.exec_module(sm)

    pos = np.arange(1.0, 17.0, dtype=np.float64)
    assert sm.sum_sqrt_arr(pos) == pytest.approx(sm.sum_sqrt_arr._original(pos))
    assert sm.sum_sqrt_arr._last_backend == "native"

    neg_in_simd = np.array([1.0, 4.0, 9.0, -0.5] + [16.0] * 16, dtype=np.float64)
    with pytest.raises(ValueError):
        sm.sum_sqrt_arr(neg_in_simd)


def test_dp_stack_boundary_128_and_large_overflow_safety():
    sys.path.insert(0, str(ROOT))
    from examples.ocr_matcher.original import find_closest_match

    # Exact 127 / 128 / 129 / 160 boundary crossing between StaticTuple stack path and List heap path
    for nlen in (0, 1, 126, 127, 128, 129, 160):
        q = "a" * max(1, nlen)
        cands = [
            "b" * max(1, nlen),
            ("a" * max(0, nlen - 2)) + "zz",
            "a" * max(1, nlen),
            "café" * 35,
        ] * 4
        got = find_closest_match(q, cands, 5)
        ref = find_closest_match._original(q, cands, 5)
        assert got == ref
        assert find_closest_match._last_backend == "native"

    # Large max_distance (near int64 ceiling) must never wrap silently
    assert find_closest_match("abc", ["def", "xyz"] * 10, (1 << 62) - 10) == 0
    assert find_closest_match("abc", ["def", "xyz"] * 10, 0) == -1
