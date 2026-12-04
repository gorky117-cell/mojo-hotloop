# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.8 Phase 3 safety, RDTSC fallback, _StrView lifetime, and stage hardening tests."""

from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import warnings

import pytest

from hotloop.backends.mojo import MojoBackend, _locked_stage_dir


def test_rdtsc_and_no_rdtsc_stale_cache_invalidation(tmp_path: Path):
    """Both CPUID-gated RDTSC and HOTLOOP_NO_RDTSC=1 detect modified source cleanly."""
    sub = """from hotloop import hotloop

@hotloop
def scale_val(x: int) -> int:
    return x * 3
"""
    p = tmp_path / "stale_mod.py"
    for no_rdtsc in ("0", "1"):
        p.write_text(sub, encoding="utf-8")
        ok, diag, _ = MojoBackend().build_ast(p)
        assert ok, diag
        inv_runner = (
            "import sys, time, importlib.util, warnings\n"
            "from pathlib import Path\n"
            f"p = Path({str(p)!r})\n"
            "sp = importlib.util.spec_from_file_location('stale_mod', p)\n"
            "m = importlib.util.module_from_spec(sp)\n"
            "sys.modules['stale_mod'] = m\n"
            "sp.loader.exec_module(m)\n"
            "for _ in range(5):\n"
            "    assert m.scale_val(5) == 15 and m.scale_val._last_backend == 'native'\n"
            "p.write_text(p.read_text().replace('x * 3', 'x * 7'))\n"
            "time.sleep(0.035)\n"
            "with warnings.catch_warnings(record=True):\n"
            "    warnings.simplefilter('always')\n"
            "    got = m.scale_val(5)\n"
            "assert got == 15\n"
            "assert 'stale_cache' in m.scale_val._last_backend, m.scale_val._last_backend\n"
        )
        env = {**os.environ, "HOTLOOP_NO_RDTSC": no_rdtsc, "HOTLOOP_CACHE_CHECK": "runtime"}
        subprocess.run([sys.executable, "-c", inv_runner], env=env, check=True)


def test_strview_helper_lifetimes_aliasing_and_unicode(tmp_path: Path):
    """Borrowed _StrView helpers, long temp String arguments, NULs, and aliasing stay safe."""
    src = """from hotloop import hotloop

def _helper_view(v: str) -> int:
    return v.find("TARGET") + v.count("X")

def _helper_temp_consumer(v: str) -> int:
    return v.find("TARGET") + v.count("X")

@hotloop(force_native=True)
def probe_lifetimes(s: str) -> list[int]:
    a: int = _helper_view(s)
    b: int = _helper_view("LITERAL_TARGET_XX")
    c: int = _helper_temp_consumer(s.strip() + "_LONG_HEAP_TEMP_OVER_32_BYTES_TARGET_XXX")
    d: int = (s.replace("z", "q") + "_SECOND_LONG_HEAP_TEMP_TARGET").find("TARGET")
    e: int = 1 if ("TARGET" in (s + "_IN_LONG_TEMP_BUFFER_TARGET_TAIL")) else 0
    parts_self: list[str] = s.split(s)
    stripped_self: str = s.strip(s)
    return [a, b, c, d, e, len(parts_self), len(stripped_self)]
"""
    p = tmp_path / "sv_life.py"
    p.write_text(src, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag
    sp = importlib.util.spec_from_file_location("sv_life", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["sv_life"] = m
    sp.loader.exec_module(m)
    try:
        for sample in [
            "  " + ("A" * 100) + "zTARGET_X  ",
            "🚀नमस्ते\x00TARGET_XX" + ("β" * 50),
            "nonempty",
        ]:
            assert m.probe_lifetimes(sample) == m.probe_lifetimes._original(sample)
            assert m.probe_lifetimes._last_backend == "native"
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            sur = "\ud800_TARGET_X"
            assert m.probe_lifetimes(sur) == m.probe_lifetimes._original(sur)
            assert m.probe_lifetimes._last_backend != "native"
    finally:
        sys.modules.pop("sv_life", None)


def test_stage_dir_hardlink_fifo_debris_and_concurrency(tmp_path: Path):
    """Reject hardlink/FIFO locks, wipe interrupted debris, and serialize concurrent builds."""
    cache_dir = tmp_path / "__mojocache__"
    cache_dir.mkdir(mode=0o700)

    # 1. Hardlink on lock file must fail closed
    real_target = tmp_path / "innocent.txt"
    real_target.write_text("hi", encoding="utf-8")
    os.link(real_target, cache_dir / ".hlmod.stage.lock")
    with pytest.raises(ValueError, match="Untrusted native build stage lock"):
        with _locked_stage_dir(cache_dir, "hlmod"):
            pass

    # 2. FIFO (named pipe) on lock file must reject immediately without hanging
    os.mkfifo(cache_dir / ".fifomod.stage.lock", 0o600)
    with pytest.raises(ValueError, match="Untrusted native build stage lock"):
        with _locked_stage_dir(cache_dir, "fifomod"):
            pass

    # 3. Interrupted-build debris inside .stage_cleanmod must be wiped before & after
    stage = cache_dir / ".stage_cleanmod"
    stage.mkdir(mode=0o700)
    (stage / "stale.so").write_bytes(b"CORRUPT")
    (stage / "stale.mojo").write_text("broken", encoding="utf-8")
    (stage / "subdir").mkdir()
    (stage / "subdir" / "x").write_text("junk", encoding="utf-8")
    with _locked_stage_dir(cache_dir, "cleanmod") as work:
        assert not list(work.iterdir())
        (work / "cleanmod.mojo").write_text("# clean\n", encoding="utf-8")
    assert not list(stage.iterdir())

    # 4. Concurrent MojoBackend builds on the same module path must succeed cleanly
    cdir = tmp_path / "concurrent_proj"
    cdir.mkdir()
    src_p = cdir / "conc_sub.py"
    src_p.write_text(
        "from hotloop import hotloop\n\n@hotloop\ndef add_one(x: int) -> int:\n    return x + 1\n",
        encoding="utf-8",
    )

    def _run_build(_i: int):
        return MojoBackend().build_ast(src_p)

    with ThreadPoolExecutor(max_workers=3) as ex:
        results = list(ex.map(_run_build, range(3)))
    for ok, msg, _ in results:
        assert ok, msg
