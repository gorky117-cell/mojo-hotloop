"""Unseen workload, performance, and adversarial tests for v0.3.0-alpha.7 features."""
import importlib.util
from pathlib import Path
import sys
import warnings

import pytest

from hotloop import HotloopFallbackWarning, HotloopNativeExecutionError
from hotloop.backends.mojo import MojoBackend


def _compile_and_load(tmp_path: Path, name: str, source: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(source, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(mod_path)
    assert ok, f"Build failed for {name}: {msg}"
    spec = importlib.util.spec_from_file_location(name, mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha7_strview_and_utf8_search_edge_parity(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def log_scan_metrics(line: str, needle: str) -> list[int]:
    sw: int = 1 if line.startswith(("ERR:", "WARN:")) else 0
    ew: int = 1 if line.endswith((".log", ".txt")) else 0
    has_tok: int = 1 if (needle in line and "DROP" not in line) else 0
    f_pos: int = line.find(needle)
    rf_pos: int = line.rfind(needle, 1, len(line))
    return [sw, ew, has_tok, f_pos, rf_pos]

@hotloop(force_native=True)
def unicode_search_bounds(s: str, sub: str, a: int, b: int) -> list[int]:
    c: int = s.count(sub, a, b)
    f: int = s.find(sub, a, b)
    r: int = s.rfind(sub, a, b)
    return [len(s), c, f, r, 1 if sub in s else 0]

@hotloop(force_native=True)
def strview_iter_and_compare(a: str, b: str) -> list[int]:
    n: int = 0
    for ch in a:
        if ch == "🚀":
            n += 1
    return [n, 1 if a == b else 0, 1 if a < b else 0, 1 if bool(a) else 0]
'''
    mod = _compile_and_load(tmp_path, "a7_strview", src)
    try:
        for line, needle in [
            ("ERR: " + ("abc " * 200) + "TARGET_X /var/a.log", "TARGET_X"),
            ("WARN: नमस्ते 🚀 DROP 🚀", "🚀"),
            ("", ""),
            ("abc", ""),
            ("a\x00b\x00c", "\x00b"),
            ("ascii_only", "🚀"),
        ]:
            assert mod.log_scan_metrics(line, needle) == mod.log_scan_metrics._original(line, needle)
            assert mod.log_scan_metrics._last_backend == "native"

        for s, sub, a, b in [
            ("a🚀नमस्ते🚀b", "🚀", 0, 100),
            ("a🚀नमस्ते🚀b", "🚀", -8, -1),
            ("a🚀नमस्ते🚀b", "", 2, 2),
            ("a🚀नमस्ते🚀b", "", 50, 2),
            ("aaaa", "aa", 0, 4),
            ("a" * 35 + "aa", "aa", 0, 37),
            ("a" * 31 + "XYZ" + "b" * 33, "XYZ", 0, 67),
            ("a" * 31 + "XY" + "a" * 31 + "XY" + "z", "XY", 0, 67),
            ("z" + "🚀" * 16 + "🛰️" + "a" * 40 + "🚀", "🚀", 0, 100),
            ("नमस्ते🚀" * 20 + "अन्त", "🚀", 1, 140),
            ("x" * 65, "x", 0, 65),
            ("x" * 64 + "y", "y", 0, 65),
            ("", "x", -5, 5),
        ]:
            assert mod.unicode_search_bounds(s, sub, a, b) == mod.unicode_search_bounds._original(s, sub, a, b)
            assert mod.unicode_search_bounds._last_backend == "native"

        for x, y in [("hi🚀", "hi🚀"), ("alpha", "beta"), ("", "a"), ("नमस्ते", "नमस्ते!")]:
            assert mod.strview_iter_and_compare(x, y) == mod.strview_iter_and_compare._original(x, y)
            assert mod.strview_iter_and_compare._last_backend == "native"

        # Lone surrogate rejection / safe fallback vs strict error
        non_strict = importlib.import_module("hotloop").hotloop(mod.log_scan_metrics._original)
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert non_strict("ERR: \ud800 x.log", "x") == non_strict._original("ERR: \ud800 x.log", "x")
            assert non_strict._last_backend == "python_fallback_surrogate"
            assert mod.log_scan_metrics("ERR: \ud800 x.log", "x") == mod.log_scan_metrics._original("ERR: \ud800 x.log", "x")
            assert mod.log_scan_metrics._last_backend == "python_fallback_surrogate"
        strict_fn = importlib.import_module("hotloop").hotloop(strict=True)(mod.log_scan_metrics._original)
        with pytest.raises(HotloopNativeExecutionError):
            strict_fn("ERR: \ud800 x.log", "x")
    finally:
        sys.modules.pop("a7_strview", None)
