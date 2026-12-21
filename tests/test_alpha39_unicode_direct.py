"""Alpha.39 Phase B tests: direct final-width Unicode output construction (AVX2 + SWAR non-AVX2)."""
import gc
import importlib.util
import os
import subprocess
import sys
import tracemalloc
from pathlib import Path

import pytest

from benchmarks.payload_gen import get_pdf_payloads, get_pii_payloads
from examples.pdf_cleaner.original import clean_pdf_text
from examples.pii_scrubber.original import scrub_pii


def test_alpha39_direct_unicode_parity_and_edges():
    cases = [
        "",
        "a",
        "\x00",
        "hello\x00world" * 10,
        "A" * 63,
        "A" * 64,
        "A" * 65,
        "A" * 95 + "\xe9" + "B" * 33,  # Latin-1 after >64 ASCII
        "x" * 70 + "\u007f\u0080\u00ff\u0100\u07ff\u0800\uffff" + "y" * 40,  # BMP boundaries
        "z" * 80 + "\U00010000\U0001f680\U0010ffff" + "w" * 50,  # Astral boundaries
        ("ascii_run_" * 8 + "café " + "雪☃ " + "🚀✨ ") * 20,  # Mixed widening
    ]
    for s in cases:
        for fn in (clean_pdf_text, scrub_pii):
            got = fn(s)
            exp = fn.__wrapped__(s)
            assert got == exp, f"{fn.__name__} mismatch on {s[:20]!r}"
            assert sys.getsizeof(got) == sys.getsizeof(exp)
            assert fn._last_backend == "native"


def test_alpha39_direct_unicode_peak_memory_matches_cpython():
    for fn, text in [
        (clean_pdf_text, get_pdf_payloads()["large"]["text"]),
        (scrub_pii, get_pii_payloads()["large"]["text"]),
    ]:
        assert fn(text) == fn.__wrapped__(text)
        gc.collect()
        tracemalloc.start()
        tracemalloc.reset_peak()
        _ = fn(text)
        _, mojo_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        out_sz = sys.getsizeof(fn(text))
        # Direct PyUnicode_New(cp_len, max_cp) must allocate essentially 1x output size (no 1.67x-1.81x widening spike).
        assert mojo_peak <= out_sz * 1.05, f"{fn.__name__}: peak={mojo_peak} > 1.05 * sizeof={out_sz}"


def test_alpha39_direct_unicode_non_avx2_and_custom_fn(tmp_path: Path):
    src = """
from hotloop import hotloop
@hotloop
def echo_strip_spaces(s: str) -> str:
    out: str = ""
    for ch in s:
        if ch != " ":
            out += ch
    return out
"""
    f = tmp_path / "u39_echo.py"
    f.write_text(src, encoding="utf-8")
    b = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(f)], capture_output=True, text=True)
    assert b.returncode == 0, b.stdout + b.stderr

    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check = (
        f"import sys; sys.path.insert(0, {str(tmp_path)!r}); "
        "import u39_echo as m; "
        "from examples.pdf_cleaner.original import clean_pdf_text; "
        "from examples.pii_scrubber.original import scrub_pii; "
        "s = ('A'*40 + ' café ' + '雪☃ ' + '🚀\\x00') * 5; "
        "assert clean_pdf_text(s) == clean_pdf_text.__wrapped__(s); "
        "assert scrub_pii(s) == scrub_pii.__wrapped__(s); "
        "assert m.echo_strip_spaces(s) == m.echo_strip_spaces.__wrapped__(s); "
        "print('NOAVX2_U39_OK')"
    )
    r = subprocess.run([sys.executable, "-c", check], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "NOAVX2_U39_OK" in r.stdout, r.stdout + r.stderr
