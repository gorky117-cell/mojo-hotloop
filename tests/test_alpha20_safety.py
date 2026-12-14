"""Alpha.20 safety tests: Unicode fallback uptr, return-origin pruning, strided/unaligned NumPy, refcounts."""

from __future__ import annotations

import importlib.util
import subprocess
import sys

import numpy as np
import pytest


SAFE20_SRC = """
from hotloop import hotloop

@hotloop
def identity_or_fallback(a: str, b: str, flag: bool) -> str:
    if flag:
        return a
    return ""

@hotloop
def noncompact_chunks(text: str, size: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or size <= 0:
        return out
    i: int = 0
    while i < n:
        end: int = i + size
        if end > n:
            end = n
        out.append(text[i:end])
        i = end
    return out

@hotloop
def ptr_identity_param(xs: list[float], scale: float, ret_scale: bool) -> float:
    if ret_scale:
        return scale
    acc: float = 0.0
    for i in range(len(xs)):
        acc += xs[i]
    return acc
"""


@pytest.fixture(scope="module")
def safe20_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha20_safe")
    src_p = td / "alpha20_safe_mod.py"
    src_p.write_text(SAFE20_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    mojo_src = next(td.rglob("*.mojo")).read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location("alpha20_safe_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha20_safe_mod"] = mod
    spec.loader.exec_module(mod)
    mod._mojo_src = mojo_src
    return mod


def test_alpha20_return_origin_pruning_preserves_identity(safe20_mod):
    s = "hello_world_" + "x"
    r1 = safe20_mod.identity_or_fallback(s, "ignored", True)
    r2 = safe20_mod.identity_or_fallback(s, "ignored", False)
    assert r1 is s
    assert r2 == ""
    fc_id = safe20_mod._mojo_src.split("def _fc_identity_or_fallback(")[1].split("\n\n")[0]
    assert "== 0:" in fc_id
    assert "== 1:" not in fc_id  # argument `b` is never returned!
    assert "== 2:" not in fc_id  # argument `flag` is never returned!

    arr = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float64)
    sc = 42.5
    assert safe20_mod.ptr_identity_param(arr, sc, True) is sc
    assert float(safe20_mod.ptr_identity_param(arr, sc, False)) == 15.0


def test_alpha20_noncompact_unicode_slice_list_and_refcounts(safe20_mod):
    safe20_mod.noncompact_chunks._force_native = True
    try:
        for sample in (
            "αβγδεζηθικλμ",
            "😀😃😄😁😆😅😂🤣",
            "mix-α-🚀-end-ω-✨",
        ):
            got = safe20_mod.noncompact_chunks(sample, 3)
            exp = safe20_mod.noncompact_chunks._original(sample, 3)
            assert got == exp
            assert safe20_mod.noncompact_chunks._last_backend == "native"
    finally:
        safe20_mod.noncompact_chunks._force_native = False

    base_sc = 123456.75
    arr = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float64)
    rc0 = sys.getrefcount(base_sc)
    for k in range(3000):
        _ = safe20_mod.ptr_identity_param(arr, base_sc, (k & 1) == 0)
    assert sys.getrefcount(base_sc) == rc0


def test_alpha20_strided_unaligned_endian_numpy_safety(safe20_mod):
    base = np.arange(16, dtype=np.float64)
    strided = base[::2]
    rev = base[::-1]
    be = base.astype(">f8")
    raw = bytearray(b"\x01" + np.arange(8, dtype="<f8").tobytes())
    unaligned = np.ndarray(shape=(8,), dtype="<f8", buffer=memoryview(raw)[1:])

    for ok in (strided, rev):
        got = safe20_mod.ptr_identity_param(ok, 0.0, False)
        assert safe20_mod.ptr_identity_param._last_backend == "native"
        assert float(got) == float(np.sum(ok))
    bcast = np.broadcast_to(base[:1], (16,))
    for bad in (be, unaligned, bcast):
        got = safe20_mod.ptr_identity_param(bad, 0.0, False)
        assert safe20_mod.ptr_identity_param._last_backend == "python_fallback_incompatible_layout"
        assert float(got) == float(np.sum(bad))


def test_alpha20_concurrency_and_cache_invalidation(safe20_mod, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import time

    arr = np.linspace(1.0, 20.0, 65, dtype=np.float64)
    expected = float(np.sum(arr))

    def worker(idx: int) -> float:
        out = 0.0
        for _ in range(100):
            out = float(safe20_mod.ptr_identity_param(arr, float(idx), False))
        return out

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(worker, range(8)))
    assert all(r == expected for r in results)

    # Fresh module to test source edit invalidation without corrupting fixture
    mod_p = tmp_path / "cache_inv20.py"
    mod_p.write_text(
        "from hotloop import hotloop\n"
        "@hotloop\n"
        "def f_add(xs: list[float]) -> float:\n"
        "    acc: float = 0.0\n"
        "    for x in xs:\n"
        "        acc += x\n"
        "    return acc\n",
        encoding="utf-8",
    )
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(mod_p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("cache_inv20_mod", mod_p)
    assert spec is not None and spec.loader is not None
    m1 = importlib.util.module_from_spec(spec)
    sys.modules["cache_inv20_mod"] = m1
    spec.loader.exec_module(m1)
    assert float(m1.f_add(arr)) == expected
    assert m1.f_add._last_backend == "native"

    # Mutate source beyond stale window -> cache invalidates -> falls back cleanly to Python
    time.sleep(0.05)
    mod_p.write_text(
        "from hotloop import hotloop\n"
        "@hotloop\n"
        "def f_add(xs: list[float]) -> float:\n"
        "    acc: float = 100.0\n"
        "    for x in xs:\n"
        "        acc += x\n"
        "    return acc\n",
        encoding="utf-8",
    )
    # Force immediate source re-hash by clearing dispatcher last_check or waiting past 20ms interval
    time.sleep(0.05)
    sys.modules.pop("cache_inv20_mod", None)
    spec2 = importlib.util.spec_from_file_location("cache_inv20_mod2", mod_p)
    assert spec2 is not None and spec2.loader is not None
    m2 = importlib.util.module_from_spec(spec2)
    sys.modules["cache_inv20_mod2"] = m2
    spec2.loader.exec_module(m2)
    got2 = float(m2.f_add(arr))
    assert got2 == expected + 100.0
    assert m2.f_add._last_backend == "python_fallback_stale_cache"
