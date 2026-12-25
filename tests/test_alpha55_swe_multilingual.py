"""Alpha.55 tests:
- Phase F1: monotonic-deque sliding-window-extrema-O(N) (Form A, B, C; min & max;
  stack buffer w<=64 & heap buffer w>64; edge widths -1..len+3; duplicates, ties,
  INT64_MAX/MIN; negative controls for mutated seq & leaked loop var; explain tag).
- Phase H: multilingual Unicode cursor & search parity across ASCII, Latin-1,
  Hindi/Devanagari, mixed Hindi-English, CJK, Arabic, Emoji, combining marks,
  embedded NUL, mixed widths, and lone surrogate fallback.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from hotloop.ast_transpiler import transpile_python_to_mojo


def _fn_sec(mojo: str, name: str) -> str:
    for prefix in ("def _native_", "def _native_return_origin_", "def _ptr_"):
        i = mojo.find(f"{prefix}{name}(")
        if i >= 0:
            nxt = mojo.find("\ndef ", i + 10)
            return mojo[i : nxt if nxt >= 0 else len(mojo)]
    return ""


def test_phase_f1_sliding_window_extrema_ir_parity_and_edges(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def swe_form_a_max(xs: list[int], k: int) -> int:
    tot = 0
    for i in range(len(xs) - k + 1):
        m = xs[i]
        for j in range(i + 1, i + k):
            if xs[j] > m:
                m = xs[j]
        tot += m
    return tot

@hotloop(force_native=True)
def swe_form_b_min_flipped(xs: list[int], k: int) -> int:
    best = 0
    first = True
    for i in range(len(xs) - k + 1):
        m = xs[i]
        for j in range(1, k):
            if m > xs[i + j]:
                m = xs[i + j]
        if first or m < best:
            best = m
            first = False
    return best

@hotloop(force_native=True)
def swe_form_c_slice_max(xs: list[int], k: int) -> int:
    tot = 0
    for i in range(len(xs) - k + 1):
        m = max(xs[i : i + k])
        tot += m
    return tot

@hotloop(force_native=True)
def swe_neg_mutated(xs: list[int], k: int) -> int:
    tot = 0
    for i in range(len(xs) - k + 1):
        m = xs[i]
        for j in range(i + 1, i + k):
            if xs[j] > m:
                m = xs[j]
        if i == 0 and len(xs) > 0:
            xs[0] = -999
        tot += m
    return tot

@hotloop(force_native=True)
def swe_neg_leaked_j(xs: list[int], k: int) -> int:
    tot = 0
    for i in range(len(xs) - k + 1):
        m = xs[i]
        j = 0
        for j in range(i + 1, i + k):
            if xs[j] > m:
                m = xs[j]
        tot += m + j
    return tot
'''
    mojo = transpile_python_to_mojo(src, "a55_swe")
    for fn in ("swe_form_a_max", "swe_form_b_min_flipped", "swe_form_c_slice_max"):
        assert "var _swe_val" in _fn_sec(mojo, fn), f"expected _swe_val in {fn}"
    for fn in ("swe_neg_mutated", "swe_neg_leaked_j"):
        assert "var _swe_val" not in _fn_sec(mojo, fn), f"neg control {fn} must NOT trigger _swe"

    p = tmp_path / "a55_swe_mod.py"
    p.write_text(src, encoding="utf-8")
    exp_out = subprocess.check_output(
        [sys.executable, "-m", "hotloop.cli", "explain", str(p), "--json"], text=True
    )
    by_fn = {f["name"]: f for f in json.loads(exp_out)["functions"]}
    assert "sliding-window-extrema-O(N)" in by_fn["swe_form_a_max"]["modes"]

    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    sp = importlib.util.spec_from_file_location("a55_swe_mod", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a55_swe_mod"] = mod
    sp.loader.exec_module(mod)

    I64_MAX, I64_MIN = (1 << 63) - 1, -(1 << 63)
    seqs = [
        [],
        [5],
        [3, 3, 3, 3, 3, 3, 3, 3, 3, 3],
        [(i * 19 - 7) % 13 - 6 for i in range(90)],
        [I64_MAX if i % 11 == 0 else (I64_MIN if i % 13 == 0 else i) for i in range(80)],
        [(i * 31) % 97 - 48 for i in range(160)],
    ]
    for xs in seqs:
        for k in (-2, 0, 1, 7, 8, 9, 63, 64, 65, 100, len(xs), len(xs) + 3):
            for fn in (mod.swe_form_a_max, mod.swe_form_b_min_flipped, mod.swe_form_c_slice_max):
                try:
                    exp, exp_e = fn._original(xs, k), None
                except Exception as e:
                    exp, exp_e = None, type(e).__name__
                try:
                    got, got_e = fn(xs, k), None
                except Exception as e:
                    got, got_e = None, type(e).__name__
                assert got_e == exp_e, (fn.__name__, len(xs), k, got_e, exp_e)
                if exp_e is None:
                    assert got == exp, (fn.__name__, len(xs), k, got, exp)
    # Specifically test Form C empty-slice ValueError parity
    try:
        mod.swe_form_c_slice_max([1, 2, 3], 0)
        assert False, "expected ValueError"
    except ValueError:
        pass
    assert mod.swe_form_a_max(seqs[-1], 70) == mod.swe_form_a_max._original(seqs[-1], 70)
    assert mod.swe_form_a_max._last_backend == "native"


def test_phase_h_multilingual_unicode_search_and_cursor_parity(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def ml_span(doc: str, open_tag: str, close_tag: str) -> int:
    a = doc.find(open_tag)
    if a < 0:
        return -1
    b = doc.find(close_tag, a + len(open_tag))
    return -1 if b < 0 else b - a

@hotloop(force_native=True)
def ml_multi_find(doc: str, sep: str) -> int:
    pos = 0
    hits = 0
    while True:
        idx = doc.find(sep, pos)
        if idx < 0:
            break
        hits += 1
        pos = idx + len(sep)
    return hits

@hotloop(force_native=True)
def ml_rfind_span(doc: str, a_tag: str, b_tag: str) -> int:
    e = doc.rfind(b_tag)
    if e < 0:
        return -1
    s = doc.rfind(a_tag, 0, e)
    return -1 if s < 0 else e - s
'''
    p = tmp_path / "a55_ml.py"
    p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p)])
    sp = importlib.util.spec_from_file_location("a55_ml_mod", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a55_ml_mod"] = mod
    sp.loader.exec_module(mod)

    samples = [
        ("ascii", "hello | world | test | " * 20 + "[S]body[E]"),
        ("latin1", "café naïve résumé | " * 20 + "[S]über[E]"),
        ("hindi", "नमस्ते दुनिया। हिंदी दस्तावेज़ | " * 20 + "[S]पाठ[E]"),
        ("hi_en", "नमस्ते world और भारत analytics | " * 20 + "[S]डेटा[E]"),
        ("cjk", "日本語テスト中文文档한국어 | " * 20 + "[S]内容[E]"),
        ("arabic", "مرحبا بالعالم نص عربي | " * 20 + "[S]محتوى[E]"),
        ("emoji", "🚀🔥💡🎉🌍 | " * 20 + "[S]✨ok✨[E]"),
        ("combining", "e\u0301 a\u0300 n\u0303 | " * 20 + "[S]e\u0301[E]"),
        ("nul", "ab\x00cd | ef\x00gh | " * 15 + "[S]\x00x\x00[E]"),
        ("mixed_all", "ASCII café नमस्ते 日本語 مرحبا 🚀 e\u0301 \x00 | " * 15 + "[S]end[E]"),
    ]
    for label, txt in samples:
        assert mod.ml_span(txt, "[S]", "[E]") == mod.ml_span._original(txt, "[S]", "[E]"), label
        assert mod.ml_span._last_backend == "native", label
        assert mod.ml_multi_find(txt, " | ") == mod.ml_multi_find._original(txt, " | "), label
        assert mod.ml_rfind_span(txt, "[S]", "[E]") == mod.ml_rfind_span._original(txt, "[S]", "[E]"), label
    # Lone surrogate safely falls back
    bad = "नमस्ते" + chr(0xD800) + "[S]x[E]"
    assert mod.ml_span(bad, "[S]", "[E]") == mod.ml_span._original(bad, "[S]", "[E]")
    assert mod.ml_span._last_backend != "native"
