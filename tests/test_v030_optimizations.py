"""Independent v0.3.0 regression tests for compiler & dispatcher optimizations:
1. Boolean-correlated static return-origin elision (positive + negative control).
2. CPython 3.12 watchers and guard_bdicts invalidation across mutations and GC.
3. _ByteBuf.write_bytes boundary widths (0..40) and multibyte UTF-8 correctness.
4. Bounded-int prover positive/fallback/adversarial cases and boundary inputs.
5. slice_list_str stack->heap spill and StaticTuple/fixed-list boundary sizes.
"""

from __future__ import annotations

import gc
import importlib.util
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import hotloop._fast_dispatch as fd  # noqa: E402
from hotloop import inspect_dispatch  # noqa: E402
from hotloop.ast_transpiler import transpile_python_to_mojo  # noqa: E402
from hotloop.backends.mojo import MojoBackend  # noqa: E402


def _build_and_load(tmp_path: Path, name: str, code: str):
    p = tmp_path / f"{name}.py"
    p.write_text(code, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(str(p), mod_name=p.stem)
    assert ok, msg
    spec = importlib.util.spec_from_file_location(name, str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_static_return_origin_boolean_correlated(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop
def corr_return(x: float, n: int) -> float:
    entered: bool = False
    res: float = 0.0
    for i in range(n):
        entered = True
        res = res + float(i) + 1.5
    if not entered:
        return x
    return res

@hotloop
def dyn_return(x: float, y: float, n: int) -> float:
    out: float = x
    for i in range(n):
        if i % 2 == 0:
            out = out + y
        else:
            out = x
    return out
"""
    mojo_code = transpile_python_to_mojo(src, "v030_ret_origin")

    def _fn_body(code: str, fn_prefix: str) -> str:
        start = code.index(fn_prefix)
        nxt = code.find("\ndef ", start + len(fn_prefix))
        return code[start:] if nxt == -1 else code[start:nxt]

    # Static boolean-correlated function should not emit dynamic origin tags.
    corr_body = _fn_body(mojo_code, "def _native_return_origin_corr_return(")
    assert "_hotloop_origin_" not in corr_body
    assert "return (x, 0, -1)" in corr_body
    assert "return (res, -1, -1)" in corr_body

    # Non-elidable control case must retain dynamic provenance tracking.
    dyn_body = _fn_body(mojo_code, "def _native_return_origin_dyn_return(")
    assert "_hotloop_origin_" in dyn_body

    mod = _build_and_load(tmp_path, "v030_ret_origin_mod", src)

    x_obj = float("1234.5")
    y_obj = float("9876.25")
    assert mod.corr_return(x_obj, 0) is x_obj
    assert mod.corr_return(x_obj, -3) is x_obj
    res_pos = mod.corr_return(x_obj, 4)
    assert res_pos == mod.corr_return._original(x_obj, 4)
    assert res_pos is not x_obj

    assert mod.dyn_return(x_obj, y_obj, 0) is x_obj
    assert mod.dyn_return(x_obj, y_obj, 1) == mod.dyn_return._original(x_obj, y_obj, 1)
    assert mod.dyn_return(x_obj, y_obj, 2) is x_obj


def test_watcher_and_guard_bdicts_invalidation(tmp_path: Path):
    src = """import math
from hotloop import hotloop

def _helper(v: int) -> int:
    return v + 2

_helper.pre_existing_attr = 123

@hotloop
def compute_entry(n: int) -> int:
    total: int = 0
    for i in range(n):
        total += _helper(i) + len("a")
    return total

@hotloop
def math_entry(x: float) -> float:
    return math.sqrt(x)
"""
    mod = _build_and_load(tmp_path, "v030_watcher_mod", src)
    assert isinstance(mod.compute_entry, fd.HotloopDispatcher)

    # Warm up fast path cleanly.
    assert mod.compute_entry(5) == sum((i + 2 + 1) for i in range(5))
    info = inspect_dispatch(mod.compute_entry)
    assert info["backend_available"] is True
    assert info["last_backend"] == "native"

    # 1. Helper pre-existing __dict__ mutation & global helper swap.
    orig_helper = mod._helper
    mod._helper.__dict__["extra"] = 999
    assert mod.compute_entry(5) == sum((i + 2 + 1) for i in range(5))

    def _new_helper(v: int) -> int:
        return v + 100

    mod._helper = _new_helper
    try:
        assert mod.compute_entry(5) == sum((i + 100 + 1) for i in range(5))
    finally:
        mod._helper = orig_helper

    # 2. Replacing helper.__dict__ directly.
    saved_dict = dict(mod._helper.__dict__)
    try:
        mod._helper.__dict__ = {"replaced": 1}
        assert mod._helper.__dict__["replaced"] == 1
        assert mod.compute_entry(5) == sum((i + 2 + 1) for i in range(5))
    finally:
        mod._helper.__dict__ = saved_dict

    # 3. Mutating helper.__code__.
    saved_code = mod._helper.__code__

    def _alt_code(v: int) -> int:
        return v + 50

    try:
        mod._helper.__code__ = _alt_code.__code__
        assert mod.compute_entry(4) == sum((i + 50 + 1) for i in range(4))
    finally:
        mod._helper.__code__ = saved_code

    # 4. Mutating module dict (globals watcher).
    try:
        mod.EXTRA_GLOBAL = 10
        assert mod.compute_entry(4) == sum((i + 2 + 1) for i in range(4))
    finally:
        del mod.EXTRA_GLOBAL

    # 5. Builtin shadowing in module globals.
    try:
        mod.len = lambda s: 7
        assert mod.compute_entry(4) == sum((i + 2 + 7) for i in range(4))
    finally:
        del mod.len
        assert mod.compute_entry(4) == sum((i + 2 + 1) for i in range(4))

    # 6. math attribute mutation.
    assert mod.math_entry(16.0) == 4.0
    orig_sqrt = math.sqrt
    try:
        math.sqrt = lambda x: x + 5.0
        assert mod.math_entry(16.0) == 21.0
    finally:
        math.sqrt = orig_sqrt
        assert mod.math_entry(16.0) == 4.0


def test_dispatcher_gc_repeated_create_collect(tmp_path: Path):
    src = """from hotloop import hotloop

def _h(x: int) -> int:
    return x + 1

_h.tag = 7

@hotloop
def f_gc(n: int) -> int:
    s: int = 0
    for i in range(n):
        s += _h(i)
    return s
"""
    p = tmp_path / "v030_gc_mod.py"
    p.write_text(src, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(str(p), mod_name=p.stem)
    assert ok, msg

    for round_idx in range(5):
        mod_name = f"v030_gc_mod_{round_idx}"
        spec = importlib.util.spec_from_file_location(mod_name, str(p))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        assert mod.f_gc(6) == 21
        info_gc = inspect_dispatch(mod.f_gc)
        assert info_gc["backend_available"] is True
        assert info_gc["last_backend"] == "native"
        del mod
        sys.modules.pop(mod_name, None)
        gc.collect()


def test_bytebuf_write_bytes_boundaries(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop
def redact_join(text: str, marker: str, width: int) -> str:
    n: int = len(text)
    out: str = ""
    pos: int = 0
    while pos < n:
        end: int = pos + width
        if end > n:
            end = n
        out += text[pos:end]
        out += marker
        pos = end
    return out
"""
    mod = _build_and_load(tmp_path, "v030_bytebuf_mod", src)

    markers = [
        "",
        "a",
        "ab",
        "1234567",
        "12345678",
        "123456789",
        "0123456789abcde",
        "0123456789abcdef",
        "0123456789abcdefX",
        "a" * 31,
        "a" * 32,
        "a" * 33,
        "b" * 40,
        "é",
        "€",
        "🚀",
        "αβγδεζηθικλμνξοπ",
        "mix-é-€-🚀-tail-0123456789abcdef",
    ]
    texts = ["", "x", "hello world 0123456789", "café 🚀 € naïve résumé 123456789"]
    for t in texts:
        for m in markers:
            for w in (1, 7, 8, 9, 15, 16, 17, 31, 32, 33, 40):
                got = mod.redact_join(t, m, w)
                exp = mod.redact_join._original(t, m, w)
                assert got == exp, f"mismatch for len(m)={len(m)} w={w}"
                assert mod.redact_join._last_backend == "native"


def test_bounded_int_ops_prover_positive_and_adversarial(tmp_path: Path):
    bounded_src = """from hotloop import hotloop

@hotloop
def bounded_chunker(text: str, size: int, overlap: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or size <= 0:
        return out
    step: int = size - overlap
    if step <= 0:
        step = 1
    pos: int = 0
    while pos < n:
        end: int = pos + size
        if end > n:
            end = n
        out.append(text[pos:end])
        if end == n:
            break
        pos += step
    return out
"""
    mojo_bounded = transpile_python_to_mojo(bounded_src, "v030_bounded_pos")
    # Prover emits bounded fast path calling @no_inline _slow fallback for oversized params.
    assert "_native_bounded_chunker_slow" in mojo_bounded

    mod_pos = _build_and_load(tmp_path, "v030_bounded_pos_mod", bounded_src)
    sample = "abcdefghij" * 20
    for sz, ov in [
        (5, 1),
        (1, 0),
        (1 << 39, 1),
        (1 << 40, 0),
        ((1 << 40) + 1, 0),
        (2**62, 0),
        (2**62, 1 << 40),
    ]:
        assert mod_pos.bounded_chunker(sample, sz, ov) == mod_pos.bounded_chunker._original(
            sample, sz, ov
        )

    adv_src = """from hotloop import hotloop

@hotloop
def adv_double(n: int) -> int:
    x: int = 1
    for i in range(n):
        x = x + x
    return x

@hotloop
def adv_unbounded_while(n: int, step: int) -> int:
    s: int = 0
    i: int = 0
    while i < n:
        s += step
        i += 1
    return s
"""
    mojo_adv = transpile_python_to_mojo(adv_src, "v030_bounded_adv")
    assert "_native_adv_double_slow" not in mojo_adv
    assert "_native_adv_unbounded_while_slow" not in mojo_adv

    mod_adv = _build_and_load(tmp_path, "v030_bounded_adv_mod", adv_src)
    # Normal values match Python.
    assert mod_adv.adv_double(10) == 1024
    assert mod_adv.adv_unbounded_while(10, 5) == 50
    # Overflow / giant step must fall back to Python or match Python cleanly (never silently wrap).
    assert mod_adv.adv_double(70) == mod_adv.adv_double._original(70)
    assert mod_adv.adv_unbounded_while(4, 2**62) == mod_adv.adv_unbounded_while._original(
        4, 2**62
    )


def test_slice_list_spill_and_static_tuple_boundaries(tmp_path: Path):
    src = """from hotloop import hotloop

@hotloop
def split_exact(text: str, width: int) -> list[str]:
    out: list[str] = []
    n: int = len(text)
    if n == 0 or width <= 0:
        return out
    pos: int = 0
    while pos < n:
        end: int = pos + width
        if end > n:
            end = n
        out.append(text[pos:end])
        pos = end
    return out

@hotloop
def fixed_acc_31(x: int) -> int:
    buf: list[int] = []
    for i in range(31):
        buf.append(0)
    for i in range(31):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(31):
        total += buf[i]
    return total

@hotloop
def fixed_acc_32(x: int) -> int:
    buf: list[int] = []
    for i in range(32):
        buf.append(0)
    for i in range(32):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(32):
        total += buf[i]
    return total

@hotloop
def fixed_acc_33(x: int) -> int:
    buf: list[int] = []
    for i in range(33):
        buf.append(0)
    for i in range(33):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(33):
        total += buf[i]
    return total

@hotloop
def fixed_acc_127(x: int) -> int:
    buf: list[int] = []
    for i in range(127):
        buf.append(0)
    for i in range(127):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(127):
        total += buf[i]
    return total

@hotloop
def fixed_acc_128(x: int) -> int:
    buf: list[int] = []
    for i in range(128):
        buf.append(0)
    for i in range(128):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(128):
        total += buf[i]
    return total

@hotloop
def fixed_acc_129(x: int) -> int:
    buf: list[int] = []
    for i in range(129):
        buf.append(0)
    for i in range(129):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(129):
        total += buf[i]
    return total

@hotloop
def fixed_acc_255(x: int) -> int:
    buf: list[int] = []
    for i in range(255):
        buf.append(0)
    for i in range(255):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(255):
        total += buf[i]
    return total

@hotloop
def fixed_acc_256(x: int) -> int:
    buf: list[int] = []
    for i in range(256):
        buf.append(0)
    for i in range(256):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(256):
        total += buf[i]
    return total

@hotloop
def fixed_acc_257(x: int) -> int:
    buf: list[int] = []
    for i in range(257):
        buf.append(0)
    for i in range(257):
        buf[i] = (i + x) * 3
    total: int = 0
    for i in range(257):
        total += buf[i]
    return total
"""
    mod = _build_and_load(tmp_path, "v030_boundaries_mod", src)

    # slice_list_str stack->heap spill boundaries: 0, 1, 127, 128, 129, 255, 256, 257, 512.
    mod.split_exact._force_native = True
    try:
        assert mod.split_exact("", 1) == []
        assert mod.split_exact._last_backend == "native"
        assert mod.split_exact("ab", 5) == ["ab"]
        assert mod.split_exact._last_backend == "native"
        for count in (127, 128, 129, 255, 256, 257, 512):
            payload = "".join(chr(65 + (i % 26)) * 3 for i in range(count))
            got = mod.split_exact(payload, 3)
            exp = mod.split_exact._original(payload, 3)
            assert len(got) == count
            assert got == exp
            assert mod.split_exact._last_backend == "native"
    finally:
        mod.split_exact._force_native = False

    # Fixed-size list / StaticTuple stack-allocation boundary sizes.
    for size in (31, 32, 33, 127, 128, 129, 255, 256, 257):
        fn = getattr(mod, f"fixed_acc_{size}")
        for x in (-7, 0, 19):
            assert fn(x) == fn._original(x)
            assert fn._last_backend == "native"
