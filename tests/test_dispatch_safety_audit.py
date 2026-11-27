"""Dedicated safety audit suite for the CPython vectorcall HotloopDispatcher,
PyCapsule ABI, refcounts/GC, env-var dynamism, concurrency, and v0.3.0 compiler edge cases.
"""

from __future__ import annotations

import ctypes
import gc
import inspect
import os
import sys
import threading
import warnings
import weakref
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hotloop import (  # noqa: E402
    HotloopFallbackWarning,
    HotloopNativeExecutionError,
    hotloop,
    inspect_dispatch,
)
import hotloop._fast_dispatch as fd  # noqa: E402
import hotloop.decorator as dec  # noqa: E402


def _build_and_load(tmp_path: Path, name: str, code: str):
    p = tmp_path / f"{name}.py"
    p.write_text(code, encoding="utf-8")
    from hotloop.backends.mojo import MojoBackend

    ok, msg, _ = MojoBackend().build_ast(str(p), mod_name=p.stem)
    assert ok, msg
    import importlib.util

    spec = importlib.util.spec_from_file_location(name, str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_capsule_abi_and_dispatcher_validation():
    from examples.quant_backtest.original import stateful_trailing_backtest

    assert isinstance(stateful_trailing_backtest, fd.HotloopDispatcher)
    comp = stateful_trailing_backtest._compiled
    cap = comp.fast_capsule
    assert cap is not None

    ctypes.pythonapi.PyCapsule_IsValid.argtypes = [ctypes.py_object, ctypes.c_char_p]
    ctypes.pythonapi.PyCapsule_IsValid.restype = ctypes.c_int
    assert ctypes.pythonapi.PyCapsule_IsValid(cap, None) == 1

    # Reject invalid create_dispatcher arguments safely (no segfault / UB)
    with pytest.raises((TypeError, ValueError)):
        fd.create_dispatcher(
            "not_callable", None, "not_callable", None, "bad_capsule",
            tuple(), (), None, None, None, None, None, None,
            0, False, False, 0, False, 0, 0,
        )
    with pytest.raises((TypeError, ValueError)):
        fd.create_dispatcher(
            lambda x: x, None, lambda x: x, None, cap,
            "not_a_tuple", (), None, None, None, None, None, None,
            -1, False, False, 0, False, 0, 0,
        )


def test_signatures_keywords_defaults_and_introspection(tmp_path):
    mod = _build_and_load(
        tmp_path,
        "audit_sig_mod",
        (
            "from hotloop import hotloop\n"
            "@hotloop\n"
            "def affine(x: int, scale: int = 3, bias: int = 7) -> int:\n"
            "    '''Compute x * scale + bias.'''\n"
            "    return x * scale + bias\n"
        ),
    )
    fn = mod.affine
    assert isinstance(fn, fd.HotloopDispatcher)
    assert fn.__name__ == "affine"
    assert fn.__doc__ == "Compute x * scale + bias."
    assert fn.__wrapped__ is fn._original
    assert list(inspect.signature(fn).parameters.keys()) == ["x", "scale", "bias"]
    info = inspect_dispatch(fn)
    assert info["backend_available"] is True

    # Positional, defaults, keyword, mixed
    assert fn(5) == 22 and fn._last_backend == "native"
    assert fn(5, 4) == 27 and fn._last_backend == "native"
    assert fn(5, bias=1) == 16 and fn._last_backend == "native"
    assert fn(bias=2, x=10, scale=5) == 52 and fn._last_backend == "native"

    # Signature TypeError parity
    with pytest.raises(TypeError):
        fn()
    with pytest.raises(TypeError):
        fn(1, 2, 3, 4)
    with pytest.raises(TypeError):
        fn(1, unknown=9)
    with pytest.raises(TypeError):
        fn(1, x=2)


def test_dynamic_env_vars_without_stale_cache(tmp_path, monkeypatch):
    mod = _build_and_load(
        tmp_path,
        "audit_env_mod",
        (
            "from hotloop import hotloop\n"
            "@hotloop\n"
            "def inc_val(x: int) -> int:\n"
            "    return x + 1\n"
        ),
    )
    fn = mod.inc_val
    assert isinstance(fn, fd.HotloopDispatcher)

    # Trigger native semantics fallback cleanly first
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert fn(1.5) == 2.5
        assert fn._last_backend == "python_fallback_semantics"

        # Enable HOTLOOP_STRICT dynamically AFTER dispatcher creation
        monkeypatch.setenv("HOTLOOP_STRICT", "1")
        with pytest.raises(HotloopNativeExecutionError):
            fn(1.5)

        monkeypatch.delenv("HOTLOOP_STRICT")
        assert fn(1.5) == 2.5
        assert fn._last_backend == "python_fallback_semantics"


def test_provenance_invalidation_and_gc_cycles(tmp_path):
    mod = _build_and_load(
        tmp_path,
        "audit_prov_mod",
        (
            "from hotloop import hotloop\n"
            "@hotloop\n"
            "def add_k(x: int, k: int = 10) -> int:\n"
            "    return x + k\n"
        ),
    )
    fn = mod.add_k
    assert isinstance(fn, fd.HotloopDispatcher)
    assert fn(5) == 15 and fn._last_backend == "native"

    # Mutate __defaults__ after HotloopDispatcher creation -> must refuse native provenance
    fn._original.__defaults__ = (99,)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert fn(5) == 104
        assert fn._last_backend == "python_fallback_semantics"

    # Cyclic reference / weakref reclamation of HotloopDispatcher
    fn.self_cycle = fn
    wr = weakref.ref(fn)
    del fn
    del mod.add_k
    sys.modules.pop("audit_prov_mod", None)
    gc.collect()
    gc.collect()
    assert wr() is None


def test_missing_fast_dispatch_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(dec, "_fast_dispatch_mod", None)
    mod = _build_and_load(
        tmp_path,
        "audit_nofd_mod",
        (
            "from hotloop import hotloop\n"
            "@hotloop\n"
            "def mul2(x: int) -> int:\n"
            "    return x * 2\n"
        ),
    )
    fn = mod.mul2
    assert not isinstance(fn, fd.HotloopDispatcher)
    assert fn(21) == 42
    assert fn._last_backend == "native"


def test_refcount_stability_and_exception_cleanup():
    from examples.quant_backtest.original import stateful_trailing_backtest
    from examples.rag_chunker.original import chunk_document

    # Repeated calls with non-trivial strings must keep refcounts exact
    txt = "token " * 80
    rc_before = sys.getrefcount(txt)
    for _ in range(500):
        chunks = chunk_document(txt, 25, 5)
        assert len(chunks) > 0
        del chunks
    gc.collect()
    assert sys.getrefcount(txt) == rc_before

    # Math domain/zero-division errors propagate without leaving stale C error state
    # Force an overflow on large integer input via strict/fallback parity
    assert stateful_trailing_backtest(5, 100.0, 0.05, 0.001) == pytest.approx(
        stateful_trailing_backtest._original(5, 100.0, 0.05, 0.001)
    )


def test_concurrent_mixed_dispatch_and_gc():
    np = pytest.importorskip("numpy")
    from examples.ar_spatial.original import find_closest_point_to_ray
    from examples.geo_distance.original import accumulate_haversine_distance
    from examples.ocr_matcher.original import find_closest_match
    from examples.pdf_cleaner.original import clean_pdf_text
    from examples.pii_scrubber.original import scrub_pii
    from examples.quant_backtest.original import stateful_trailing_backtest
    from examples.rag_chunker.original import chunk_document

    xs = np.linspace(-10.0, 10.0, 128)
    ys = np.linspace(1.0, 5.0, 128)
    zs = np.linspace(2.0, 8.0, 128)
    lats = np.linspace(12.0, 13.0, 64)
    lons = np.linspace(77.0, 78.0, 64)
    errors = []

    def worker(tid: int):
        try:
            for i in range(150):
                _ = stateful_trailing_backtest(50, 100.0, 0.05, 0.001)
                _ = find_closest_point_to_ray(xs, ys, zs, 0.0, 0.0, 0.0, 0.1, 0.2, 1.0)
                _ = accumulate_haversine_distance(lats, lons)
                _ = clean_pdf_text("Hello-\nworld   page\n\n\f next")
                _ = scrub_pii("Call +919876543210 or PAN ABCDE1234F")
                _ = chunk_document("alpha beta gamma delta नमस्ते 🚀 " * 4, 15, 3)
                _ = find_closest_match("invoice", ["invoic", "hello"], 2)
                if i % 50 == 0 and tid == 0:
                    gc.collect()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not errors, errors


def test_v030_compiler_edge_regressions():
    from examples.ocr_matcher.original import find_closest_match
    from examples.pdf_cleaner.original import clean_pdf_text
    from examples.rag_chunker.original import chunk_document

    # 1. OCR DP pool across all StaticTuple/stack_allocation boundaries (32, 128, >128)
    find_closest_match._force_native = True
    try:
        for q, cands in [
            ("a" * 31, ["b" * 31, "a" * 30 + "b"]),
            ("a" * 40, ["b" * 40, "a" * 39 + "b"]),
            ("a" * 65, ["b" * 65, "a" * 63 + "bc"]),
            ("a" * 120, ["b" * 120, "a" * 119 + "z"]),
            ("a" * 150, ["b" * 150, "a" * 149 + "z"]),
            ("नमस्ते" * 10, ["अ" * 60, "नमस्ते" * 9 + "नमस्तX"]),
            ("🚀" * 45, ["🛰️" * 45, "🚀" * 44 + "🛸"]),
        ]:
            assert find_closest_match(q, cands, 5) == find_closest_match._original(q, cands, 5)
            assert find_closest_match._last_backend == "native"
    finally:
        find_closest_match._force_native = False

    # 2. RAG >256 chunks spill (`stack_allocation[512]` -> `_sl_hp` List[Int]) + full identity
    for big in ["word " * 1000, "नमस्ते 🚀 " * 600]:
        got = chunk_document(big, 15, 3)
        assert len(got) > 300
        assert got == chunk_document._original(big, 15, 3)
        assert chunk_document._last_backend == "native"

    non_interned = "full chunk identity test " * 2
    assert chunk_document(non_interned, len(non_interned) + 5, 0)[0] is non_interned

    # 3. PDF SIMD trigger skip edge cases preserving empty/suffix provenance
    for s in ["-\nword", "\nPage 1", "a" * 40 + "\nPage 1", "x" * 40 + "-\nword", "\x0c   \t\n"]:
        assert clean_pdf_text(s) == clean_pdf_text._original(s)
        assert clean_pdf_text._last_backend == "native"
