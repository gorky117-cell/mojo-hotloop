# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.8 Phase 4 compiler generalization, sorted() edge parity, and unseen ETL corpus."""

import importlib.util
import math
from pathlib import Path
import sys
import warnings

import pytest

from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
from hotloop.backends.mojo import MojoBackend


def _compile_and_load(tmp_path: Path, name: str, source: str):
    path = tmp_path / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(path)
    assert ok, diag
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_sorted_comprehensive_parity_and_safety(tmp_path: Path):
    """Validate sorted() on -0.0, NaN fallback, reverse, identity, key=None/custom, and exceptions."""
    src = """import math
from hotloop import hotloop

@hotloop(force_native=True)
def sorted_float_signs(xs: list[float], rev: bool) -> list[int]:
    ys: list[float] = sorted(xs, reverse=rev, key=None)
    return [1 if math.atan2(v, -1.0) > 0.0 else -1 for v in ys]

@hotloop(force_native=True)
def sorted_float_vals(xs: list[float], rev: bool) -> list[int]:
    ys: list[float] = sorted(xs, reverse=rev)
    return [int(v * 100.0) if not math.isnan(v) else -1 for v in ys]

@hotloop(force_native=True)
def sorted_ints_strs(xs: list[int], words: list[str], rev: bool) -> list[int]:
    si: list[int] = sorted(xs, reverse=rev)
    sw: list[str] = sorted(words, reverse=rev)
    return [si[0] + 0, si[-1] + 0, len(sw[0])]

@hotloop(force_native=True)
def sorted_raw_int_identity(xs: list[int], rev: bool) -> list[int]:
    si: list[int] = sorted(xs, reverse=rev)
    return [si[0], si[-1]]

@hotloop
def sorted_identity_default(xs: list[float]) -> list[float]:
    return sorted(xs)
"""
    mod = _compile_and_load(tmp_path, "a8_sorted", src)
    try:
        # 1. Signed zero stability across both rev=False and rev=True
        for rev in (False, True):
            for seq in ([0.0, -0.0, 1.0], [-0.0, 0.0, -1.0], [0.0, 0.0, -0.0]):
                got = mod.sorted_float_signs(seq, rev)
                ref = mod.sorted_float_signs._original(seq, rev)
                assert got == ref, f"Mismatch for {seq}, rev={rev}: {got} vs {ref}"
                assert mod.sorted_float_signs._last_backend == "native"

        # 2. NaN inputs must fall back safely to CPython Timsort (exact position-dependent order)
        for rev in (False, True):
            for seq in ([1.0, float("nan"), 0.0], [float("nan"), 1.0, 0.0], [2.5, 0.5, float("nan"), -1.0]):
                with warnings.catch_warnings(record=True):
                    warnings.simplefilter("always")
                    got = mod.sorted_float_vals(seq, rev)
                ref = mod.sorted_float_vals._original(seq, rev)
                assert got == ref
                assert mod.sorted_float_vals._last_backend != "native"

        # 3. Single-element NaN & non-NaN lists work natively cleanly
        assert mod.sorted_float_vals([2.5, 0.5, -1.0], False) == [-100, 50, 250]
        assert mod.sorted_float_vals._last_backend == "native"
        assert mod.sorted_float_vals([float("nan")], False) == [-1]
        assert mod.sorted_float_vals._last_backend == "native"

        # 4. Equality & reverse on ints/strs + identity preservation for raw int element return
        for rev in (False, True):
            assert mod.sorted_ints_strs([3, 3, 1, 3], ["b", "a", "b"], rev) == mod.sorted_ints_strs._original([3, 3, 1, 3], ["b", "a", "b"], rev)
            assert mod.sorted_ints_strs._last_backend == "native"
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            big_a = 1000003
            big_b = 1000001
            out_id = mod.sorted_raw_int_identity([big_a, big_b], False)
            assert out_id[0] is big_b and out_id[1] is big_a
            assert mod.sorted_raw_int_identity._last_backend != "native"

        # 5. Object identity preserved via default route when returning list elements from parameter
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            orig = [200.5, 100.5]
            out = mod.sorted_identity_default(orig)
            assert out[0] is orig[1] and out[1] is orig[0]
            assert mod.sorted_identity_default._last_backend != "native"

        # 6. Alpha.29 promoted sorted(xs, key=abs) to native; unsupported key= and unsupported types still fall back cleanly
        assert "def _pywrap_f(" in transpile_python_to_mojo(
            "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> list[int]:\n    return sorted(xs, key=abs)\n",
            "a8_sorted_key_abs",
        )
        for bad_src in [
            "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> list[int]:\n    return sorted(xs, key=str)\n",
            "from hotloop import hotloop\n@hotloop\ndef f(d: dict[str, int]) -> list[str]:\n    return sorted(d)\n",
        ]:
            with pytest.raises(ASTTranspileError):
                transpile_python_to_mojo(bad_src, "a8_sorted_bad")

        ns = {}
        exec(
            compile(
                "from hotloop import hotloop\n@hotloop\ndef sort_custom(xs: list[int]) -> list[int]:\n    return sorted(xs, key=str)\n",
                "a8_sort_custom.py",
                "exec",
            ),
            ns,
        )
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert ns["sort_custom"]([-5, 2, -1]) == [-1, -5, 2]
            assert ns["sort_custom"]._last_backend != "native"

        class BadCmp:
            def __lt__(self, other):
                raise RuntimeError("boom_cmp")

        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            with pytest.raises(RuntimeError, match="boom_cmp"):
                mod.sorted_identity_default([BadCmp(), BadCmp()])
            with pytest.raises(TypeError):
                mod.sorted_identity_default([1, "a"])
    finally:
        sys.modules.pop("a8_sorted", None)


def test_str_case_predicates_splitlines_and_unicode_fallbacks(tmp_path: Path):
    """Validate lower/upper, isascii/isdigit/isalpha/isalnum/isspace, and splitlines parity."""
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def inspect_text(s: str, keepends: bool) -> list[int]:
    lo: str = s.lower()
    up: str = s.upper()
    flags: int = (
        (1 if s.isascii() else 0)
        + (2 if s.isdigit() else 0)
        + (4 if s.isalpha() else 0)
        + (8 if s.isalnum() else 0)
        + (16 if s.isspace() else 0)
    )
    lines: list[str] = s.splitlines(keepends=keepends)
    return [len(lo), len(up), flags, len(lines)]

@hotloop(force_native=True)
def splitlines_total(s: str) -> int:
    acc: int = 0
    for ln in s.splitlines():
        acc += len(ln.strip())
    return acc
"""
    mod = _compile_and_load(tmp_path, "a8_str_ops", src)
    try:
        ascii_samples = [
            "",
            "12345",
            "HelloWorld",
            "abc123XYZ",
            "  \t\r\n\x0b\x0c\x1c ",
            "a\nb\r\nc\rd\x0be\x0cf\x1cg\x1dh\x1ei\n",
        ]
        for s in ascii_samples:
            for ke in (False, True):
                assert mod.inspect_text(s, ke) == mod.inspect_text._original(s, ke)
                assert mod.inspect_text._last_backend == "native"
            assert mod.splitlines_total(s) == mod.splitlines_total._original(s)
            assert mod.splitlines_total._last_backend == "native"

        # Unicode splitlines separators (\x85, \u2028, \u2029) work natively with exact CPython boundaries
        uni_lines = "alpha\x85beta\u2028gamma\u2029🚀\n"
        assert mod.splitlines_total(uni_lines) == mod.splitlines_total._original(uni_lines)
        assert mod.splitlines_total._last_backend == "native"

        # Non-ASCII case mapping / predicates fall back cleanly to preserve Unicode semantics (e.g., ß, İ, ²)
        for uni_s in ("Straße", "İstanbul", "²³", "αβγ", "\u2003"):
            with warnings.catch_warnings(record=True):
                warnings.simplefilter("always")
                assert mod.inspect_text(uni_s, False) == mod.inspect_text._original(uni_s, False)
                assert mod.inspect_text._last_backend != "native"
    finally:
        sys.modules.pop("a8_str_ops", None)


def test_unseen_etl_log_and_kv_pipelines_route_tracking(tmp_path: Path):
    """Independent unseen ETL/log pipelines tracking default-native, forced-native, and fallback."""
    src = """from hotloop import hotloop

@hotloop
def parse_audit_blob_default(blob: str) -> list[int]:
    err_ms: int = 0
    ok_cnt: int = 0
    users: dict[str, int] = {}
    latencies: list[int] = []
    for raw in blob.splitlines():
        line: str = raw.strip()
        if not line or line.startswith("#"):
            continue
        cols: list[str] = line.replace(";", "|").split("|")
        if len(cols) < 4:
            continue
        lvl: str = cols[0].strip().upper()
        user: str = cols[1].strip().lower()
        ms_tok: str = cols[2].strip()
        if not ms_tok.isdigit():
            continue
        ms: int = int(ms_tok)
        _ = users.setdefault(user, 0)
        users[user] = users[user] + 1
        if lvl == "ERR":
            err_ms += ms
        elif lvl == "OK":
            ok_cnt += 1
        latencies.append(ms)
    ordered: list[int] = sorted(latencies)
    p95: int = ordered[(len(ordered) * 95) // 100] if len(ordered) > 0 else 0
    return [ok_cnt, err_ms, len(users), p95]

@hotloop(force_native=True)
def csv_clean_sum_a8(blob: str) -> list[int]:
    rows: list[str] = blob.split("\\n")
    valid: list[int] = []
    total: int = 0
    for r in rows:
        s: str = r.strip()
        if not s or s.startswith("#"):
            continue
        cols: list[str] = s.replace(";", ",").split(",")
        if len(cols) >= 2:
            v: int = int(cols[1])
            valid.append(v)
            total += v
    svals: list[int] = sorted(valid)
    p90: int = svals[(len(svals) * 9) // 10] if len(svals) > 0 else 0
    return [len(svals), total, p90]
"""
    mod = _compile_and_load(tmp_path, "a8_etl_unseen", src)
    try:
        audit_blob = "\n".join(
            [
                " ok ; Alice ; 12 ; GET /home\r",
                "# comment",
                " ERR ; Bob ; 250 ; POST /pay",
                " err ; alice ; bad_int ; GET /x",
                " OK ; Charlie ; 18 ; GET /health",
                " ERR ; Bob ; 140 ; POST /checkout",
            ]
            * 25
        )
        assert mod.parse_audit_blob_default(audit_blob) == mod.parse_audit_blob_default._original(audit_blob)
        assert mod.parse_audit_blob_default._last_backend == "native"

        csv_blob = "\n".join([f"row_{i} ; {(i * 31) % 500} " if i % 4 else "# skip" for i in range(120)])
        assert mod.csv_clean_sum_a8(csv_blob) == mod.csv_clean_sum_a8._original(csv_blob)
        assert mod.csv_clean_sum_a8._last_backend == "native"

        # Unqualified dict parameter rejects AST lowering and runs safely via Python fallback
        fb_src = """from hotloop import hotloop

@hotloop
def kv_merge_fallback(base: dict[str, int], extra: str) -> int:
    for line in extra.splitlines():
        if "=" in line:
            parts = line.split("=", 1)
            base[parts[0].strip()] = int(parts[1])
    return len(base)
"""
        with pytest.raises(ASTTranspileError):
            transpile_python_to_mojo(fb_src, "a8_kv_fb")
        ns = {}
        exec(compile(fb_src, "a8_kv_fb.py", "exec"), ns)
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            d = {"a": 1}
            assert ns["kv_merge_fallback"](d, "b=2\nc=3") == 3
            assert d == {"a": 1, "b": 2, "c": 3}
            assert "python" in ns["kv_merge_fallback"]._last_backend
    finally:
        sys.modules.pop("a8_etl_unseen", None)
