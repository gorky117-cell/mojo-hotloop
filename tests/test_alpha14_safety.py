# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.14 safety tests: direct PyObject str ownership, nested f-strings/calls, tag -3 slices, min/max keys, threads."""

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

def _fmt_helper(s: str) -> str:
    return f"[{s}]"

@hotloop(force_native=True)
def return_helper_wrapped_fstr(a: str, b: str) -> str:
    return _fmt_helper(f"{a}:{b}")

@hotloop(force_native=True)
def return_fstr_method_chain(a: str, b: str) -> str:
    return f"{a}:{b}".upper().strip()

@hotloop(force_native=True)
def return_join_method_chain(a: str, b: str) -> str:
    return "||".join([a, b]).lower()

@hotloop(force_native=True)
def tagged_direct_vs_slice_fresh(s: str, a: str, b: str, mode: int) -> str:
    if mode == 0:
        return s
    if mode == 1:
        return f"{a}:{b}"
    if mode == 2:
        return s[::2]
    return ""

@hotloop(force_native=True)
def min_with_bytebuf_key(xs: list[str]) -> int:
    return len(min(xs, key=_fmt_helper))

@hotloop(force_native=True)
def direct_empty_and_unicode(a: str, b: str, flag: bool) -> str:
    if not flag:
        return ""
    return f"{a}||{b}"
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


def test_alpha14_direct_pyobj_safety_and_edge_cases(tmp_path):
    mod = _build_and_load(tmp_path, "alpha14_safety_mod")

    assert mod.return_helper_wrapped_fstr("x", "y") == "[x:y]"
    assert mod.return_helper_wrapped_fstr._last_backend == "native"

    assert mod.return_fstr_method_chain("  hi", "there  ") == "HI:THERE"
    assert mod.return_fstr_method_chain._last_backend == "native"

    assert mod.return_join_method_chain("FOO", "BAR") == "foo||bar"
    assert mod.return_join_method_chain._last_backend == "native"

    assert mod.min_with_bytebuf_key(["bbb", "aa", "c"]) == 2
    assert mod.min_with_bytebuf_key._last_backend == "native"

    # Tagged origin + direct PyObjectPtr + tag == -3 non-interned extended slice parity
    assert mod.tagged_direct_vs_slice_fresh("abcd", "x", "y", 0) == "abcd"
    assert mod.tagged_direct_vs_slice_fresh._last_backend == "native"
    assert mod.tagged_direct_vs_slice_fresh("abcd", "x", "y", 1) == "x:y"
    assert mod.tagged_direct_vs_slice_fresh._last_backend == "native"
    single_in = "x" + "".join(["y"])[:0]  # non-interned 1-char "x"
    single_out = mod.tagged_direct_vs_slice_fresh("xy", "a", "b", 2)
    assert mod.tagged_direct_vs_slice_fresh._last_backend == "native"
    assert single_out == "x" and type(single_out) is str and single_out is not single_in
    assert mod.tagged_direct_vs_slice_fresh("abcd", "x", "y", 3) == ""
    assert mod.tagged_direct_vs_slice_fresh._last_backend == "native"

    # Unicode, empty, and non-trivial multi-byte UTF-8 returns
    assert mod.direct_empty_and_unicode("", "", False) == ""
    assert mod.direct_empty_and_unicode._last_backend == "native"
    assert mod.direct_empty_and_unicode("héllo", "🌍", True) == "héllo||🌍"
    assert mod.direct_empty_and_unicode._last_backend == "native"
    assert type(mod.direct_empty_and_unicode("α", "β", True)) is str

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # Subclass input fallback keeps CPython semantics & refcounts clean
        sub = _SubStr("sub")
        assert mod.return_helper_wrapped_fstr(sub, "ok") == "[sub:ok]"
        assert mod.return_helper_wrapped_fstr._last_backend == "python_fallback_semantics"
        assert mod.tagged_direct_vs_slice_fresh(sub, "a", "b", 0) is sub

        # Lone surrogate falls back cleanly without crash or Unicode corruption
        surr = "\ud800"
        assert mod.return_fstr_method_chain(surr, "z") == f"{surr}:Z"
        assert mod.return_fstr_method_chain._last_backend == "python_fallback_surrogate"

    # Repeat refcount stability & tracemalloc zero-leak check
    arg_a = "alpha" * 5
    arg_b = "beta" * 5
    base_a_rc = sys.getrefcount(arg_a)
    base_b_rc = sys.getrefcount(arg_b)
    gc.collect()
    tracemalloc.start()
    snap0 = tracemalloc.take_snapshot()
    for i in range(4000):
        res = mod.direct_empty_and_unicode(arg_a, arg_b, (i & 1) == 0)
        assert len(res) == 0 or len(res) == 47
        res2 = mod.tagged_direct_vs_slice_fresh(arg_a, arg_a, arg_b, i % 4)
        assert type(res2) is str
    gc.collect()
    snap1 = tracemalloc.take_snapshot()
    tracemalloc.stop()
    assert sys.getrefcount(arg_a) == base_a_rc
    assert sys.getrefcount(arg_b) == base_b_rc
    growth = sum(stat.size_diff for stat in snap1.compare_to(snap0, "lineno") if stat.size_diff > 0)
    assert growth < 64 * 1024, f"Unexpected memory growth: {growth} bytes"

    # Multi-threaded stress under GIL serialization
    def _worker(tid: int) -> None:
        for k in range(400):
            assert mod.return_helper_wrapped_fstr(f"t{tid}", str(k)) == f"[t{tid}:{k}]"
            assert mod.tagged_direct_vs_slice_fresh("abcdef", f"t{tid}", str(k), k % 4) in (
                "abcdef",
                f"t{tid}:{k}",
                "ace",
                "",
            )

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker, tid) for tid in range(8)]
        for fut in futs:
            fut.result()
