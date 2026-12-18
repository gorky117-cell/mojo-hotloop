"""Alpha.35 Phase G Developer UX, CLI diagnostics (doctor/explain), and time-to-first-native tests."""

from __future__ import annotations

import importlib
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import hotloop as hl


def test_hotloop_doctor_json():
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    res = subprocess.run([hotloop_bin, "doctor", "--json"], capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    assert data["status"] == "READY", data
    assert data["platform"]["qualified_native_platform"] is True
    assert data["runtime"]["fast_dispatch_loaded"] is True
    assert data["toolchain"]["mojo_version_qualified"] is True
    assert isinstance(data["guidance"], list)


def test_hotloop_explain_semantic_and_syntax_diagnostics(tmp_path: Path):
    src_file = tmp_path / "ux_diag_target.py"
    src_file.write_text(
        '''import math
from hotloop import hotloop

@hotloop
def fast_norm(xs: list[float]) -> float:
    return math.sqrt(sum(x * x for x in xs))

@hotloop
def ceil_fallback(x: float) -> int:
    return math.ceil(x)

@hotloop
def bad_isqrt(x: float) -> int:
    return math.isqrt(x)  # type: ignore[arg-type]

@hotloop
def bad_syntax(xs: list[float]) -> float:
    with open("/dev/null") as f:  # unsupported with
        return float(len(xs))
''',
        encoding="utf-8",
    )
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    res = subprocess.run(
        [hotloop_bin, "explain", "--json", "--strict", str(src_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 1
    report = json.loads(res.stdout)
    by_name = {f["name"]: f for f in report["functions"]}
    assert by_name["fast_norm"]["status"] == "NATIVE_QUALIFIED"
    assert by_name["ceil_fallback"]["status"] == "SEMANTIC_FALLBACK"
    assert by_name["bad_isqrt"]["status"] == "SEMANTIC_FALLBACK"
    assert by_name["bad_syntax"]["status"] == "UNSUPPORTED_SYNTAX"


def test_explain_fallback_why_and_time_to_first_native(tmp_path: Path):
    # 1. Dynamic function
    ns = {}
    exec("from hotloop import hotloop\n@hotloop\ndef dyn(x: int) -> int:\n    return x + 1\n", ns)
    assert hl.explain_fallback(ns["dyn"])["reason_code"] == "dynamic_source"
    assert ns["dyn"](5) == 6
    assert hl.why(ns["dyn"])["reason_code"] == "dynamic_source"

    # 2. Unbuilt file function
    unbuilt = tmp_path / "unbuilt_ux.py"
    unbuilt.write_text(
        "from hotloop import hotloop\n@hotloop\ndef unbuilt_add(x: int) -> int:\n    return x + 2\n",
        encoding="utf-8",
    )
    sys.path.insert(0, str(tmp_path))
    try:
        m_u = importlib.import_module("unbuilt_ux")
        assert m_u.unbuilt_add(3) == 5
        assert hl.explain_fallback(m_u.unbuilt_add)["reason_code"] == "unbuilt"
    finally:
        sys.path.pop(0)

    # 3. Built module: measure time to first native call + overflow / unprofitable explanations
    built_mod = tmp_path / "first_native_ux.py"
    built_mod.write_text(
        '''import math
from hotloop import hotloop

@hotloop
def fact_fn(n: int) -> int:
    return math.factorial(n)

@hotloop
def sum_list(xs: list[int]) -> int:
    return sum(xs)
''',
        encoding="utf-8",
    )
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    t0 = time.perf_counter()
    subprocess.run([hotloop_bin, "build", str(built_mod)], check=True, capture_output=True, text=True)
    sys.path.insert(0, str(tmp_path))
    try:
        m_b = importlib.import_module("first_native_ux")
        assert hl.explain_fallback(m_b.fact_fn)["reason_code"] == "native"
        assert hl.explain_fallback(m_b.fact_fn)["call_count_native"] == 0
        assert m_b.fact_fn(10) == math.factorial(10)
        elapsed = time.perf_counter() - t0
        info_nat = hl.why(m_b.fact_fn)
        assert info_nat["reason_code"] == "native"
        assert elapsed > 0.0

        # Overflow fallback -> integer_overflow reason_code
        assert m_b.fact_fn(21) == math.factorial(21)
        assert hl.explain_fallback(m_b.fact_fn)["reason_code"] == "integer_overflow"

        # Unprofitable small list -> unprofitable reason_code
        assert m_b.sum_list([1, 2, 3]) == 6
        assert hl.explain_fallback(m_b.sum_list)["reason_code"] == "unprofitable"
    finally:
        if sys.path and sys.path[0] == str(tmp_path):
            sys.path.pop(0)
