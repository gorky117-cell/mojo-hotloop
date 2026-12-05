# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.13 safety tests: 256-cp routing boundaries, direct PyObject str safety, list[str]/unpacking edges, concurrency."""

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

@hotloop
def route_kv_lines(blob: str) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        s: str = raw.strip()
        if not s or s.startswith("#"):
            continue
        k, sep, v = s.partition("=")
        if sep:
            out.append(f"{k.strip().lower()}->{v.strip()}")
        else:
            out.append(f"raw:{k}")
    return out

@hotloop(force_native=True)
def format_direct_boundary(tag: str, n: int, flag: bool) -> str:
    if tag == "ZERO_DIV":
        return f"z={1 // n}"
    return f"{tag}:{n}:{flag}"

@hotloop
def tagged_direct_or_arg(passthrough: bool, base: str, extra: int) -> str:
    if passthrough:
        return base
    return f"{base}+{extra}"

@hotloop(force_native=True)
def view_count_index(xs: list[str], needle: str, start: int, stop: int) -> list[int]:
    return [xs.count(needle), xs.index(needle, start, stop)]

@hotloop(force_native=True)
def unpack_pair_checked(blob: str, sep: str) -> str:
    left, right = blob.split(sep, 1)
    return f"{left.strip()}|{right.strip()}"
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


def test_alpha13_routing_boundaries_and_safety(tmp_path):
    mod = _build_and_load(tmp_path, "alpha13_safety_mod")

    # 1. Exact 256-codepoint threshold audit on ASCII and multi-byte UTF-8
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for n in (0, 1, 30, 127, 255, 256, 257, 512):
            s_ascii = "a=" + ("b" * max(0, n - 2)) if n >= 2 else "a" * n
            assert len(s_ascii) == n
            assert mod.route_kv_lines(s_ascii) == mod.route_kv_lines._original(s_ascii)
            expected = "native" if n >= 256 else "python_fallback_slower"
            assert mod.route_kv_lines._last_backend == expected

        # Multi-byte UTF-8: codepoint length >= 256 (even if byte length >> codepoint length)
        for ch in ("é", "🚀"):
            s_200 = ch * 200  # byte_len >= 400, cp_len == 200 (< 256)
            assert len(s_200) == 200
            assert mod.route_kv_lines(s_200) == mod.route_kv_lines._original(s_200)
            assert mod.route_kv_lines._last_backend == "python_fallback_slower"

            s_256 = ch * 256
            assert mod.route_kv_lines(s_256) == mod.route_kv_lines._original(s_256)
            assert mod.route_kv_lines._last_backend == "native"

        # Empty output on >=256 input (all comments) and huge 2000-line output
        all_comments = "# " + ("c" * 300)
        assert mod.route_kv_lines(all_comments) == []
        assert mod.route_kv_lines._last_backend == "native"
        huge = "\n".join(f"k_{i}=v_{i}" for i in range(2000))
        assert mod.route_kv_lines(huge) == mod.route_kv_lines._original(huge)
        assert mod.route_kv_lines._last_backend == "native"

        # str subclass & lone surrogate & non-str fallback
        sub = _SubStr("a=" + ("x" * 300))
        assert mod.route_kv_lines(sub) == mod.route_kv_lines._original(sub)
        assert mod.route_kv_lines._last_backend == "python_fallback_semantics"

        sur = "\ud800" * 300
        assert mod.route_kv_lines(sur) == mod.route_kv_lines._original(sur)
        assert mod.route_kv_lines._last_backend == "python_fallback_surrogate"

        with pytest.raises(AttributeError):
            mod.route_kv_lines(123)  # type: ignore[arg-type]

    # 2. Direct PyObjectPtr _ByteBuf 256B inline-to-heap boundary + refcounts + tracemalloc + exceptions
    for tag_len in (0, 10, 240, 245, 246, 260, 4096):
        tag = "x" * tag_len
        got = mod.format_direct_boundary(tag, 123, True)
        assert got == mod.format_direct_boundary._original(tag, 123, True)
        assert mod.format_direct_boundary._last_backend == "native"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ZeroDivisionError):
            mod.format_direct_boundary("ZERO_DIV", 0, False)
        sur_tag = "\ud800bad"
        assert mod.format_direct_boundary(sur_tag, 1, True) == mod.format_direct_boundary._original(sur_tag, 1, True)

    # Tagged identity + refcount stability + zero leaks
    s_in = "keep_me_alive_refcheck"
    rc_before = sys.getrefcount(s_in)
    gc.collect()
    tracemalloc.start()
    snap1 = tracemalloc.take_snapshot()
    for i in range(600):
        res_keep = mod.tagged_direct_or_arg(True, s_in, i)
        assert res_keep is s_in
        res_fmt = mod.format_direct_boundary("heap_" + ("y" * 300), i, (i % 2) == 0)
        assert len(res_fmt) > 305
        res_t = mod.tagged_direct_or_arg(False, s_in, i)
        assert res_t.endswith(f"+{i}")
        del res_keep, res_fmt, res_t
    gc.collect()
    snap2 = tracemalloc.take_snapshot()
    tracemalloc.stop()
    diff_kb = sum(s.size_diff for s in snap2.compare_to(snap1, "lineno")) / 1024.0
    assert diff_kb < 64.0
    assert sys.getrefcount(s_in) == rc_before

    # 3. _PyListStrView .count/.index slice bounds + str subclass + surrogates + unpack mismatch
    xs = ["aa", "bb", "cc", "bb", "dd"]
    assert mod.view_count_index(xs, "bb", -4, -1) == mod.view_count_index._original(xs, "bb", -4, -1)
    assert mod.view_count_index._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            mod.view_count_index(xs, "bb", 4, 5)
        sub_xs = [_SubStr("bb"), "cc"]
        assert mod.view_count_index(sub_xs, "bb", 0, 2) == [1, 0]
        assert mod.view_count_index._last_backend == "python_fallback_semantics"
        sur_xs = ["\ud800", "ok"]
        assert mod.view_count_index(sur_xs, "ok", 0, 2) == [1, 1]
        assert mod.view_count_index._last_backend == "python_fallback_surrogate"
        with pytest.raises(ValueError):
            mod.unpack_pair_checked("missing_delim", "=")

    # 4. Concurrent multi-thread execution across direct string return & routing
    def _worker(tid: int) -> None:
        for k in range(150):
            assert mod.format_direct_boundary(f"t{tid}_" + ("q" * (k % 300)), k, bool(k % 2)) == f"t{tid}_" + ("q" * (k % 300)) + f":{k}:{bool(k % 2)}"
            assert mod.unpack_pair_checked(f"k{tid}_{k}=v{k}", "=") == f"k{tid}_{k}|v{k}"
            blob = "\n".join(f"a_{j}=b_{j}" for j in range(30))
            assert mod.route_kv_lines(blob) == [f"a_{j}->b_{j}" for j in range(30)]

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_worker, i) for i in range(6)]
        for f in futs:
            f.result()
