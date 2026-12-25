"""Alpha.53 A1 closure: genuine HOTLOOP_NO_FAST_DISPATCH=1 (_pywrap_*) verification.

Covers:
- All 8 canonical examples running natively via _pywrap_* with C dispatcher bypassed
- Explicit backend & wrapper-type verification (not HotloopDispatcher)
- Keyword arguments, mixed containers, exceptions, native provenance
- Cache invalidation under HOTLOOP_NO_FAST_DISPATCH=1
- Missing _fast_dispatch extension behavior
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_alpha53_no_fast_dispatch_all_8_examples_and_semantics():
    sub = r"""
import importlib.util, os, sys
import numpy as np

assert os.environ.get("HOTLOOP_NO_FAST_DISPATCH") == "1"
sys.path.insert(0, os.getcwd())
import hotloop as hl

def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(sp)
    sys.modules[name] = mod
    sp.loader.exec_module(mod)
    return mod

def chk_pywrap(fn):
    assert type(fn).__name__ != "HotloopDispatcher", (fn.__name__, type(fn).__name__)

# 1. quant_backtest (incl. kwargs)
m = load("nd_q", "examples/quant_backtest/original.py")
chk_pywrap(m.stateful_trailing_backtest)
r1 = m.stateful_trailing_backtest(500, 100.0, 0.02, 0.001)
r2 = m.stateful_trailing_backtest(fee_rate=0.001, stop_pct=0.02, start_price=100.0, ticks=500)
exp = m.stateful_trailing_backtest._original(500, 100.0, 0.02, 0.001)
assert r1 == exp and r2 == exp and m.stateful_trailing_backtest._last_backend == "native"

# 2. ar_spatial (ndarray native + mixed container fallback)
m = load("nd_ar", "examples/ar_spatial/original.py")
chk_pywrap(m.find_closest_point_to_ray)
xs = np.linspace(0.0, 10.0, 64)
ys = np.linspace(-5.0, 5.0, 64)
zs = np.linspace(1.0, 20.0, 64)
assert m.find_closest_point_to_ray(xs, ys, zs, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0) == m.find_closest_point_to_ray._original(xs, ys, zs, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0)
assert m.find_closest_point_to_ray._last_backend == "native"
assert m.find_closest_point_to_ray(xs.tolist(), ys, zs, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0) == m.find_closest_point_to_ray._original(xs.tolist(), ys, zs, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0)
# Lone surrogate fallback parity under _pywrap_*
m_pdf_exc = load("nd_pdf_e", "examples/pdf_cleaner/original.py")
s_surr = "bad" + chr(0xD800) + "text"
assert m_pdf_exc.clean_pdf_text(s_surr) == m_pdf_exc.clean_pdf_text._original(s_surr)
assert m_pdf_exc.clean_pdf_text._last_backend != "native"

# 3. geo_distance
m = load("nd_geo", "examples/geo_distance/original.py")
chk_pywrap(m.accumulate_haversine_distance)
lats = np.linspace(10.0, 11.0, 64)
lons = np.linspace(70.0, 71.0, 64)
assert abs(m.accumulate_haversine_distance(lats, lons) - m.accumulate_haversine_distance._original(lats, lons)) <= 1e-10
assert m.accumulate_haversine_distance._last_backend == "native"

# 4. pdf_cleaner
m = load("nd_pdf", "examples/pdf_cleaner/original.py")
chk_pywrap(m.clean_pdf_text)
txt = "Hello   world-\nline  two\f  page"
assert m.clean_pdf_text(txt) == m.clean_pdf_text._original(txt)
assert m.clean_pdf_text._last_backend == "native"

# 5. pii_scrubber
m = load("nd_pii", "examples/pii_scrubber/original.py")
chk_pywrap(m.scrub_pii)
ptxt = "Call +919876543210 or PAN ABCDE1234F today"
assert m.scrub_pii(ptxt) == m.scrub_pii._original(ptxt)
assert m.scrub_pii._last_backend == "native"

# 6. ocr_matcher (force_native for list[str])
m = load("nd_ocr", "examples/ocr_matcher/original.py")
chk_pywrap(m.find_closest_match)
m.find_closest_match._force_native = True
cands = ["invoice", "receipt", "statement", "summary"] * 8
assert m.find_closest_match("invioce", cands, 2) == m.find_closest_match._original("invioce", cands, 2)
assert m.find_closest_match._last_backend == "native"

# 7. rag_chunker
m = load("nd_rag", "examples/rag_chunker/original.py")
chk_pywrap(m.chunk_document)
doc = "Sentence one. Sentence two. Sentence three. " * 20
assert m.chunk_document(doc, 80, 10) == m.chunk_document._original(doc, 80, 10)
assert m.chunk_document._last_backend == "native"

# 8. numpy_vector
m = load("nd_np", "examples/numpy_vector/original.py")
chk_pywrap(m.exponential_decay_filter)
arr = np.linspace(1.0, 5.0, 128)
g = m.exponential_decay_filter(arr, 0.25)
e = m.exponential_decay_filter._original(arr, 0.25)
assert abs(g - e) <= 1e-12 and m.exponential_decay_filter._last_backend == "native"

# Exception & boundary parity under _pywrap_* (mismatched lengths + TypeError parity)
m_bad = load("nd_rag_e", "examples/rag_chunker/original.py")
assert m_bad.chunk_document("abc", 0, 0) == m_bad.chunk_document._original("abc", 0, 0)
m_bad_ar = load("nd_ar_e", "examples/ar_spatial/original.py")
assert m_bad_ar.find_closest_point_to_ray(xs, ys[:2], zs, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0) == m_bad_ar.find_closest_point_to_ray._original(xs, ys[:2], zs, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0)
m_q_e = load("nd_q_e", "examples/quant_backtest/original.py")
try:
    m_q_e.stateful_trailing_backtest(500, "bad", 0.02, 0.001)
    assert False, "expected TypeError"
except TypeError:
    pass

info = hl.inspect_dispatch(m.exponential_decay_filter)
assert info["is_hotloop"] and info["last_backend"] == "native" and info["call_count_native"] >= 1
print("ALL_8_PYWRAP_OK")
"""
    env = dict(os.environ)
    env["HOTLOOP_NO_FAST_DISPATCH"] = "1"
    p = subprocess.run([sys.executable, "-c", sub], cwd=str(ROOT), env=env, capture_output=True, text=True)
    assert p.returncode == 0, f"STDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}"
    assert "ALL_8_PYWRAP_OK" in p.stdout


def test_alpha53_no_fast_dispatch_missing_ext_and_cache_invalidation(tmp_path: Path):
    src = """
from hotloop import hotloop

@hotloop(force_native=True)
def add_one_nd(x: int) -> int:
    return x + 1
"""
    mod_p = tmp_path / "nd_cache_mod.py"
    mod_p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mod_p)], cwd=str(ROOT))

    sub = f"""
import importlib.util, os, sys
from pathlib import Path
sys.modules["hotloop._fast_dispatch"] = None
sys.path.insert(0, {str(ROOT)!r})
import hotloop.decorator as dec
assert dec._fast_dispatch_mod is None

sp = importlib.util.spec_from_file_location("nd_cm", {str(mod_p)!r})
mod = importlib.util.module_from_spec(sp)
sys.modules["nd_cm"] = mod
sp.loader.exec_module(mod)
assert type(mod.add_one_nd).__name__ != "HotloopDispatcher"
assert mod.add_one_nd(41) == 42
assert mod.add_one_nd._last_backend == "native"

p = Path({str(mod_p)!r})
p.write_text(p.read_text().replace("return x + 1", "return x + 2"), encoding="utf-8")
os.utime(p, (p.stat().st_atime + 2, p.stat().st_mtime + 2))
sp2 = importlib.util.spec_from_file_location("nd_cm2", str(p))
mod2 = importlib.util.module_from_spec(sp2)
sys.modules["nd_cm2"] = mod2
sp2.loader.exec_module(mod2)
assert mod2.add_one_nd(41) == 43
assert mod2.add_one_nd._last_backend != "native"
print("MISSING_EXT_AND_STALE_OK")
"""
    p = subprocess.run([sys.executable, "-c", sub], cwd=str(ROOT), capture_output=True, text=True)
    assert p.returncode == 0, f"STDOUT:\n{p.stdout}\nSTDERR:\n{p.stderr}"
    assert "MISSING_EXT_AND_STALE_OK" in p.stdout
