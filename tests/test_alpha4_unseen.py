import importlib.util
import math
import sys
import warnings
from pathlib import Path

import pytest

from hotloop.backends.mojo import MojoBackend


def _compile_and_load(tmp_path: Path, name: str, source: str):
    src_path = tmp_path / f"{name}.py"
    src_path.write_text(source, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(str(src_path))
    assert ok, diag
    spec = importlib.util.spec_from_file_location(name, src_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha4_step2a_constant_tuple_provenance(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop
def fib_tuple_init(n: int) -> int:
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a

@hotloop
def pick_big_int_tuple(flag: bool) -> int:
    a, b = (1000000000000, 2000000000000)
    if flag:
        return a
    return b

@hotloop
def pick_nested_str_tuple(idx: int) -> str:
    a, (b, c) = "alpha_long_noninterned_x", ("beta_long_noninterned_y", "gamma_long_noninterned_z")
    if idx == 0:
        return a
    if idx == 1:
        return b
    return c

@hotloop
def pick_neg_tuple(flag: bool) -> int:
    a, b = -1, -99999999
    if flag:
        return a
    return b
"""
    mod = _compile_and_load(tmp_path, "a4_tuple_prov", src)
    try:
        for n in (0, 1, 2, 10, 30):
            got = mod.fib_tuple_init(n)
            ref = mod.fib_tuple_init._original(n)
            assert got == ref
            assert mod.fib_tuple_init._last_backend == "native"
        assert mod.fib_tuple_init(0) is 0

        for fl in (True, False):
            r1 = mod.pick_big_int_tuple(fl)
            r2 = mod.pick_big_int_tuple(fl)
            ref = mod.pick_big_int_tuple._original(fl)
            assert r1 == ref and r1 is r2 and r1 is ref
            assert mod.pick_big_int_tuple._last_backend == "native"

        for idx in (0, 1, 2):
            s1 = mod.pick_nested_str_tuple(idx)
            s2 = mod.pick_nested_str_tuple(idx)
            ref = mod.pick_nested_str_tuple._original(idx)
            assert s1 == ref and s1 is s2 and s1 is ref
            assert mod.pick_nested_str_tuple._last_backend == "native"

        for fl in (True, False):
            p1 = mod.pick_neg_tuple(fl)
            p2 = mod.pick_neg_tuple(fl)
            ref = mod.pick_neg_tuple._original(fl)
            assert p1 == ref and p1 is p2 and p1 is ref
            assert mod.pick_neg_tuple._last_backend == "native"
    finally:
        sys.modules.pop("a4_tuple_prov", None)


def test_alpha4_step2b_zip_lowering_and_strict(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def dot_zip(xs: list[int], ys: list[int]) -> int:
    acc: int = 0
    for x, y in zip(xs, ys):
        acc += x * y
    return acc

@hotloop(force_native=True)
def zip_strict_sum(xs: list[int], ys: list[int]) -> int:
    return sum(a + b for a, b in zip(xs, ys, strict=True))

@hotloop(force_native=True)
def zip_strict_early_break(xs: list[int], ys: list[int], stop_val: int) -> int:
    total: int = 0
    for a, b in zip(xs, ys, strict=True):
        if a == stop_val:
            break
        # Inner loop break must not confuse outer strict=True tracking
        for k in range(3):
            if k == 1:
                break
            total += 1
        total += a + b
    return total

@hotloop(force_native=True)
def zip_any_strict(xs: list[int], ys: list[int]) -> bool:
    return any(a == b for a, b in zip(xs, ys, strict=True))

@hotloop
def enum_zip_unicode_range(s1: str, s2: str, start: int, stop: int, step: int) -> int:
    hits: int = 0
    for idx, (c1, c2) in enumerate(zip(s1, s2), 1):
        if c1 == c2:
            hits += idx
    for a, b in zip(range(start, stop, step), range(0, 100, 2)):
        hits += a - b
    return hits
"""
    mod = _compile_and_load(tmp_path, "a4_zip_mod", src)
    try:
        for xs, ys in [([1, 2, 3], [4, 5, 6]), ([1, 2], [9, 8, 7, 6]), ([], [1, 2])]:
            assert mod.dot_zip(xs, ys) == mod.dot_zip._original(xs, ys)
            assert mod.dot_zip._last_backend == "native"

        assert mod.zip_strict_sum([1, 2, 3], [10, 20, 30]) == 66
        assert mod.zip_strict_sum._last_backend == "native"
        with pytest.raises(ValueError):
            mod.zip_strict_sum([1, 2], [10, 20, 30])

        # Early break before mismatch does NOT raise
        assert mod.zip_strict_early_break([1, 5, 9], [2, 3], 5) == mod.zip_strict_early_break._original([1, 5, 9], [2, 3], 5)
        assert mod.zip_strict_early_break._last_backend == "native"
        # Exhausting shorter sequence without breaking raises ValueError
        with pytest.raises(ValueError):
            mod.zip_strict_early_break([1, 5, 9], [2, 3], 999)

        # any(..., zip(..., strict=True)) short-circuits before mismatch -> True
        assert mod.zip_any_strict([1, 2, 3], [9, 2]) is True
        assert mod.zip_any_strict._last_backend == "native"
        # No match -> reaches end -> ValueError
        with pytest.raises(ValueError):
            mod.zip_any_strict([1, 2, 3], [9, 8])

        for args in [
            ("🚀नमस्तेabc", "🛰️नमस्तXyz", 10, 2, -3),
            ("", "abc", 1, 5, 1),
            ("hello", "hallo", 0, 0, -1),
        ]:
            assert mod.enum_zip_unicode_range(*args) == mod.enum_zip_unicode_range._original(*args)
            assert mod.enum_zip_unicode_range._last_backend == "native"
        with pytest.raises(ValueError):
            mod.enum_zip_unicode_range("a", "a", 0, 5, 0)
    finally:
        sys.modules.pop("a4_zip_mod", None)


def test_alpha4_step2c_minmax_reductions_and_edges(tmp_path: Path):
    src = """from hotloop import hotloop

def score_elem(v: int) -> int:
    return (v - 4) * (v - 4)

@hotloop(force_native=True)
def minmax_pipeline(xs: list[int], thresh: int) -> int:
    a: int = min(xs)
    b: int = max(xs)
    c: int = min(x * x for x in xs if x >= thresh)
    d: int = max((x for x in xs if x > 1000), default=-7)
    return a + b + c + d

@hotloop
def minmax_float_parity(a: float, b: float, c: float) -> float:
    return min(a, b, c) + max(a, b)

@hotloop(force_native=True)
def minmax_keys_and_lambda(xs: list[int], words: list[str]) -> int:
    k1: int = min(xs, key=abs)
    k2: int = min(xs, key=score_elem)
    k3: int = max(xs, key=lambda v: v * 2 - v * v)
    w_s: str = min(words, key=len)
    return k1 + k2 + k3 + len(w_s)

@hotloop(force_native=True)
def min_empty_raises(xs: list[int]) -> int:
    return min(x + 0 for x in xs)

@hotloop
def min_char_of_str(s: str) -> int:
    return ord(min(s))

@hotloop(force_native=True)
def min_identity_preserved(xs: list[str]) -> str:
    return min(xs)
"""
    mod = _compile_and_load(tmp_path, "a4_minmax_mod", src)
    try:
        assert mod.minmax_pipeline([5, -3, 12, 8], 4) == mod.minmax_pipeline._original([5, -3, 12, 8], 4)
        assert mod.minmax_pipeline._last_backend == "native"

        # Float -0.0 / +0.0 sign preservation and NaN first-wins ordering
        for a, b, c in [
            (0.0, -0.0, 1.0),
            (-0.0, 0.0, 1.0),
            (1.0, float("nan"), 2.0),
            (float("nan"), 1.0, 2.0),
            (-math.inf, 0.0, math.inf),
        ]:
            got = mod.minmax_float_parity(a, b, c)
            ref = mod.minmax_float_parity._original(a, b, c)
            assert mod.minmax_float_parity._last_backend == "native"
            if math.isnan(ref):
                assert math.isnan(got)
            else:
                assert got == ref
                assert math.copysign(1.0, got) == math.copysign(1.0, ref)

        assert mod.minmax_keys_and_lambda([-2, 5, 2, 4, -10], ["zebra", "hi", "cat"]) == mod.minmax_keys_and_lambda._original([-2, 5, 2, 4, -10], ["zebra", "hi", "cat"])
        assert mod.minmax_keys_and_lambda._last_backend == "native"

        with pytest.raises(ValueError):
            mod.min_empty_raises([])
        assert mod.min_empty_raises([10, 3, 7]) == 3 and mod.min_empty_raises._last_backend == "native"
        assert mod.min_char_of_str("zxya") == ord("a") and mod.min_char_of_str._last_backend == "native"
        with pytest.raises(ValueError):
            mod.min_char_of_str("")

        # Identity preservation for list[str] elements must fall back cleanly to Python
        non_int = "".join(["un", "inter", "ned_str_alpha"])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            got_s = mod.min_identity_preserved([non_int, "zzz_other_str"])
        assert got_s is non_int
    finally:
        sys.modules.pop("a4_minmax_mod", None)

    bad_src = """from hotloop import hotloop

@hotloop
def bad_min_default_multi(a: int, b: int) -> int:
    return min(a, b, default=0)
"""
    bad_p = tmp_path / "a4_minmax_bad.py"
    bad_p.write_text(bad_src, encoding="utf-8")
    ok_bad, diag_bad, _ = MojoBackend().build_ast(str(bad_p))
    assert not ok_bad and "default" in diag_bad
    spec = importlib.util.spec_from_file_location("a4_minmax_bad", bad_p)
    mod_bad = importlib.util.module_from_spec(spec)
    sys.modules["a4_minmax_bad"] = mod_bad
    spec.loader.exec_module(mod_bad)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with pytest.raises(TypeError):
                mod_bad.bad_min_default_multi(1, 2)
    finally:
        sys.modules.pop("a4_minmax_bad", None)


def test_alpha4_step3_tree_shaking_and_mojoc_cache(tmp_path: Path, monkeypatch):
    import concurrent.futures
    import hashlib
    import json
    import subprocess
    from hotloop.ast_transpiler import CHECKED_HELPERS_MOJO, prepare_mojoc_module, transpile_python_to_mojo

    simple_src = """from hotloop import hotloop

@hotloop
def add1(x: int) -> int:
    return x + 1
"""
    shaken = transpile_python_to_mojo(simple_src, "a4_tree_mod")
    assert len(shaken.splitlines()) < 350
    assert len(CHECKED_HELPERS_MOJO.splitlines()) > 1500
    assert "import std.math as math" not in shaken
    assert prepare_mojoc_module(shaken) is not None

    rt_cache = tmp_path / "rt_cache"
    monkeypatch.setenv("HOTLOOP_RUNTIME_CACHE_DIR", str(rt_cache))
    monkeypatch.setenv("HOTLOOP_PRECOMPILE", "1")
    monkeypatch.delenv("HOTLOOP_NO_PRECOMPILE", raising=False)

    backend = MojoBackend()
    pkg_dir_1 = backend.ensure_runtime_mojoc()
    manifest_1 = pkg_dir_1 / "manifest.json"
    mojoc_1 = pkg_dir_1 / "hotloop_rt.mojoc"
    assert (pkg_dir_1.stat().st_mode & 0o777) == 0o700
    mdata_1 = json.loads(manifest_1.read_text(encoding="utf-8"))
    sha_1 = mdata_1["mojoc_sha256"]
    assert hashlib.sha256(mojoc_1.read_bytes()).hexdigest() == sha_1

    # Cache hit skips mojo precompile subprocess
    orig_run = subprocess.run
    precompile_calls = []

    def tracking_run(cmd, *args, **kwargs):
        if len(cmd) >= 2 and cmd[1] == "precompile":
            precompile_calls.append(cmd)
        return orig_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", tracking_run)
    pkg_dir_hit = backend.ensure_runtime_mojoc()
    assert pkg_dir_hit == pkg_dir_1
    assert precompile_calls == []

    # Corrupted .mojoc triggers automatic rebuild and passes sha256 verification
    mojoc_1.write_bytes(b"corrupted-mojoc-payload")
    pkg_dir_rebuilt = backend.ensure_runtime_mojoc()
    assert pkg_dir_rebuilt == pkg_dir_1
    assert len(precompile_calls) == 1
    mdata_rebuilt = json.loads(manifest_1.read_text(encoding="utf-8"))
    assert mojoc_1.read_bytes() != b"corrupted-mojoc-payload"
    assert hashlib.sha256(mojoc_1.read_bytes()).hexdigest() == mdata_rebuilt["mojoc_sha256"]
    assert transpile_python_to_mojo(simple_src, "a4_tree_mod") == shaken

    # Manifest tampering also triggers clean rebuild
    manifest_1.write_text('{"cache_key": "tampered"}', encoding="utf-8")
    backend.ensure_runtime_mojoc()
    assert len(precompile_calls) == 2
    mdata_rebuilt2 = json.loads(manifest_1.read_text(encoding="utf-8"))
    assert hashlib.sha256(mojoc_1.read_bytes()).hexdigest() == mdata_rebuilt2["mojoc_sha256"]

    # Build end-to-end with HOTLOOP_PRECOMPILE=1 and concurrent precompile access
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(backend.ensure_runtime_mojoc) for _ in range(3)]
        for f in futs:
            assert f.result() == pkg_dir_1

    mod = _compile_and_load(tmp_path, "a4_precomp_mod", simple_src)
    try:
        assert mod.add1(41) == 42
        assert mod.add1._last_backend == "native"
    finally:
        sys.modules.pop("a4_precomp_mod", None)

    # Unsafe permissions on runtime cache dir cleanly fall back to standalone compile_mojo
    rt_cache_bad = tmp_path / "rt_bad"
    rt_cache_bad.mkdir(mode=0o777)
    rt_cache_bad.chmod(0o777)
    monkeypatch.setenv("HOTLOOP_RUNTIME_CACHE_DIR", str(rt_cache_bad))
    fallback_dir = tmp_path / "fallback_case"
    fallback_dir.mkdir()
    mod_fb = _compile_and_load(fallback_dir, "a4_fallback_mod", simple_src)
    try:
        assert mod_fb.add1(99) == 100
        assert mod_fb.add1._last_backend == "native"
    finally:
        sys.modules.pop("a4_fallback_mod", None)

