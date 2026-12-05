# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.11 ABI safety, zero-frame empty passthrough, cold error outlining, UTF-8 sort, and concurrency checks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import warnings

import pytest


ROOT = Path(__file__).resolve().parent.parent

SAFETY_SRC = """from hotloop import hotloop

@hotloop(force_native=True)
def sorted_str_view_parity(xs: list[str], rev: bool) -> str:
    ordered: list[str] = sorted(xs, reverse=rev)
    return "[" + "|".join(ordered) + "]"

@hotloop(force_native=True)
def passthrough_empty_bb(text: str) -> str:
    result: str = ""
    n: int = len(text)
    i: int = 0
    while i < n:
        ch: str = text[i]
        if ch == "X":
            result += "Y"
        else:
            result += ch
        i += 1
    return result

@hotloop(force_native=True)
def err_outline_checks(kind: int, s: str, x: int) -> int:
    if kind == 0:
        return int(s.split(":")[0])
    if kind == 1:
        return len(s.split()[0])
    if kind == 2:
        return x // 0
    return x * 1000000000000000000
"""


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


def test_alpha11_empty_passthrough_subclass_and_refcounts():
    from examples.pii_scrubber.original import scrub_pii

    class _StrSub(str):
        pass

    empty_plain = ""
    base_rc = sys.getrefcount(empty_plain)
    for _ in range(3000):
        res = scrub_pii(empty_plain)
        assert res == "" and res is empty_plain
        assert scrub_pii._last_backend == "native"
    assert abs(sys.getrefcount(empty_plain) - base_rc) <= 2

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        sub_empty = _StrSub("")
        r_sub = scrub_pii(sub_empty)
        assert r_sub == "" and type(r_sub) is str
        assert scrub_pii._last_backend == "python_fallback_semantics"

        sub_pan = _StrSub("ABCDE1234F")
        assert scrub_pii(sub_pan) == "[REDACTED_PAN]"
        assert scrub_pii._last_backend == "python_fallback_semantics"

        assert scrub_pii("\ud800") == "\ud800"
        assert scrub_pii._last_backend != "native"


def test_alpha11_utf8_sorted_strview_and_error_outline(tmp_path: Path):
    mod = _build_and_load(tmp_path, f"a11_saf_{tmp_path.name}")
    try:
        empty_in = ""
        assert mod.passthrough_empty_bb(empty_in) is empty_in
        assert mod.passthrough_empty_bb._last_backend == "native"
        assert mod.passthrough_empty_bb("aXb") == "aYb"

        lists = [
            [],
            ["single"],
            ["z", "a", "Z", "A", "0", "", "a"],
            ["café", "cafe", "éclair", "Ω", "中", "अ", "🚀", "🦀", "🎉", "\x00a", "\x00"],
        ]
        for xs in lists:
            for rev in (False, True):
                assert mod.sorted_str_view_parity(xs, rev) == "[" + "|".join(sorted(xs, reverse=rev)) + "]"
                assert mod.sorted_str_view_parity._last_backend == "native"

        # Error outlining parity (_capi_set_err_out -> Python exception fallback)
        with pytest.raises(ValueError):
            mod.err_outline_checks(0, "abc", 1)
        with pytest.raises(IndexError):
            mod.err_outline_checks(1, "   ", 1)
        with pytest.raises(ZeroDivisionError):
            mod.err_outline_checks(2, "1", 5)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert mod.err_outline_checks(3, "1", 10**6) == (10**6) * (10**18)
            assert mod.err_outline_checks._last_backend == "python_fallback_overflow"
    finally:
        sys.modules.pop(f"a11_saf_{tmp_path.name}", None)


def test_alpha11_debug_malloc_concurrency(tmp_path: Path):
    src_path = tmp_path / "conc_a11.py"
    src_path.write_text(SAFETY_SRC, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(src_path), "--no-verify"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    script = f"""
import importlib.util, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, {str(ROOT)!r})
from examples.pii_scrubber.original import scrub_pii
from examples.rag_chunker.original import chunk_document
spec = importlib.util.spec_from_file_location("conc_a11", {str(src_path)!r})
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

def worker(tid: int) -> int:
    acc = 0
    items = ["zeta", "alpha", "café", "🚀", "beta"]
    for i in range(150):
        assert scrub_pii("") == ""
        assert scrub_pii("ID ABCDE1234F") == "ID [REDACTED_PAN]"
        assert mod.passthrough_empty_bb("") == ""
        assert mod.sorted_str_view_parity(items, (i & 1) == 1) == "[" + "|".join(sorted(items, reverse=(i & 1) == 1)) + "]"
        ch = chunk_document("one two three four five", 10, 2)
        acc += len(ch)
    return acc

with ThreadPoolExecutor(max_workers=4) as ex:
    res = list(ex.map(worker, range(4)))
assert len(set(res)) == 1 and res[0] > 0
print("ALPHA11_DEBUG_CONCURRENCY_OK", res)
"""
    dbg_env = env.copy()
    dbg_env["PYTHONMALLOC"] = "debug"
    proc = subprocess.run(
        [sys.executable, "-X", "dev", "-c", script],
        env=dbg_env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "ALPHA11_DEBUG_CONCURRENCY_OK" in proc.stdout
