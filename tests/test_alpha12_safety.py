# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.12 runtime safety: ByteBuf stack/heap boundaries, INT64_MIN, min_ret_str_len exact-type subclass guards, refcounts, concurrency, PYTHONMALLOC=debug."""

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

ALPHA12_SAF_SRC = """from hotloop import hotloop

@hotloop
def saf_parse_kv(blob: str) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        line: str = raw.strip()
        if not line:
            continue
        k, sep, v = line.partition("=")
        if sep:
            out.append(f"{k.strip().lower()}->{v.strip()}")
        else:
            out.append(f"raw:{k}")
    return out

@hotloop(force_native=True)
def saf_fstring(prefix: str, val: int, ok: bool, mid: str) -> str:
    return f"{prefix}:{val}:{ok}:{mid.removeprefix('PRE_').removesuffix('_SFX')}"

@hotloop(force_native=True)
def saf_join(blob: str) -> str:
    return "|".join(f"<{w.strip()}>" for w in blob.splitlines() if w.strip())
"""


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(ALPHA12_SAF_SRC, encoding="utf-8")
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


def test_alpha12_bytebuf_boundaries_int64_min_and_refcounts(tmp_path):
    mod = _build_and_load(tmp_path, "a12_saf_mod")

    # 1. Exact stack-to-heap growth boundaries in JoinedStr and streaming join(genexp)
    for n in (0, 1, 250, 255, 256, 257, 512, 4096):
        payload = "x" * n
        got = mod.saf_fstring(payload, -9223372036854775808, False, "PRE_" + payload + "_SFX")
        ref = mod.saf_fstring._original(payload, -9223372036854775808, False, "PRE_" + payload + "_SFX")
        assert got == ref
        assert mod.saf_fstring._last_backend == "native"

        lines_blob = "\n".join(f"  row_{i}_{'a' * 20}  " for i in range(max(1, n // 20))) if n > 0 else ""
        jgot = mod.saf_join(lines_blob)
        jref = mod.saf_join._original(lines_blob)
        assert jgot == jref
        assert mod.saf_join._last_backend == "native"

    # 2. Big-int bounds parity
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for big in (-9223372036854775809, 9223372036854775808):
            assert mod.saf_fstring("p", big, True, "m") == mod.saf_fstring._original("p", big, True, "m")
            assert mod.saf_fstring._last_backend == "python_fallback_overflow"

    # 3. Refcount invariance across 2000 native calls
    s_in = "worker-42"
    m_in = "PRE_hello_SFX"
    blob_in = ("A=1\nB=2\n" * 40)
    rc_s0 = sys.getrefcount(s_in)
    rc_b0 = sys.getrefcount(blob_in)
    for _ in range(1000):
        assert mod.saf_fstring(s_in, 0, True, m_in) == "worker-42:0:True:hello"
        assert mod.saf_parse_kv(blob_in) == ["a->1", "b->2"] * 40
    assert abs(sys.getrefcount(s_in) - rc_s0) <= 2
    assert abs(sys.getrefcount(blob_in) - rc_b0) <= 2


def test_alpha12_min_ret_str_len_boundary_subclass_and_surrogates(tmp_path):
    mod = _build_and_load(tmp_path, "a12_saf_mod2")

    class _StrSub(str):
        pass

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # Exact boundary: 255 -> python_fallback_slower, 256 -> native
        b255 = "k=" + ("x" * 253)
        b256 = "k=" + ("x" * 254)
        assert len(b255) == 255 and len(b256) == 256

        assert mod.saf_parse_kv(b255) == mod.saf_parse_kv._original(b255)
        assert mod.saf_parse_kv._last_backend == "python_fallback_slower"

        assert mod.saf_parse_kv(b256) == mod.saf_parse_kv._original(b256)
        assert mod.saf_parse_kv._last_backend == "native"

        # str subclass >= 256 chars MUST NOT use native or PyUnicode_GET_LENGTH blindly
        sub_long = _StrSub(b256)
        assert mod.saf_parse_kv(sub_long) == mod.saf_parse_kv._original(sub_long)
        assert mod.saf_parse_kv._last_backend == "python_fallback_semantics"

        # Non-ASCII lowercase triggers exact Python fallback inside ByteBuf fused lower
        uni_blob = "KEY_\u00c9=" + ("a" * 260)
        assert mod.saf_parse_kv(uni_blob) == mod.saf_parse_kv._original(uni_blob)
        assert mod.saf_parse_kv._last_backend == "python_fallback_semantics"

        # Surrogate safety
        assert mod.saf_fstring("\ud800", 1, True, "z") == mod.saf_fstring._original("\ud800", 1, True, "z")
        assert mod.saf_fstring._last_backend != "native"


def test_alpha12_concurrent_and_pythonmalloc_debug(tmp_path):
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    mod = _build_and_load(tmp_path, "a12_saf_conc")
    from examples.pii_scrubber.original import scrub_pii
    from examples.rag_chunker.original import chunk_document

    long_kv = "\n".join(f"K_{i}=v_{i}" for i in range(40))
    short_kv = "K=v"

    def _worker(wid: int) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for k in range(25):
                assert mod.saf_fstring(f"w{wid}", k - 5, (k % 2 == 0), "PRE_ok_SFX") == f"w{wid}:{k - 5}:{(k % 2 == 0)}:ok"
                assert mod.saf_join("  a \n b \n c ") == "<a>|<b>|<c>"
                assert mod.saf_parse_kv(long_kv) == [f"k_{i}->v_{i}" for i in range(40)]
                assert mod.saf_parse_kv(short_kv) == ["k->v"]
                assert scrub_pii("Call +919876543210") == "Call [REDACTED_PHONE]"
                assert chunk_document("hello world " * 8, 25, 5)

    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_worker, wid) for wid in range(6)]
        for f in futs:
            f.result()

    # Subprocess stress under PYTHONMALLOC=debug -X dev
    script = (
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('a12_saf_conc', {repr(str(tmp_path / 'a12_saf_conc.py'))})\n"
        "m = importlib.util.module_from_spec(spec); sys.modules['a12_saf_conc'] = m; spec.loader.exec_module(m)\n"
        "kv = '\\n'.join(f'K_{i}=V_{i}' for i in range(40))\n"
        "for i in range(200):\n"
        "    assert m.saf_fstring('x' * (i % 300), -i, i % 2 == 0, 'PRE_mid_SFX') == m.saf_fstring._original('x' * (i % 300), -i, i % 2 == 0, 'PRE_mid_SFX')\n"
        "    assert m.saf_parse_kv(kv) == [f'k_{j}->V_{j}' for j in range(40)]\n"
        "    assert m.saf_join(' a \\n b ') == '<a>|<b>'\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONMALLOC"] = "debug"
    proc = subprocess.run(
        [sys.executable, "-X", "dev", "-c", script],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"PYTHONMALLOC=debug failed: {proc.stdout}\n{proc.stderr}"
