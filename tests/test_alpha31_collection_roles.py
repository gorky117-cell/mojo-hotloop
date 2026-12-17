# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.31 Phase F AST per-parameter collection-role admission and safety tests."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from hotloop import hotloop
from hotloop.backends.mojo import MojoBackend
from hotloop.decorator import _prove_collection_arg_roles

ROOT = Path(__file__).resolve().parent.parent


ROLE_SRC = """
import math
from hotloop import hotloop

@hotloop
def csv_allow_in(rows: list[str], allow: list[str]) -> int:
    tot: int = 0
    for r in rows:
        rs = r.strip()
        if not rs or rs.startswith("#"):
            continue
        parts = rs.split(",")
        if len(parts) >= 3 and parts[0].strip() in allow:
            tot += int(parts[2].strip())
    return tot

@hotloop
def csv_allow_set(rows: list[str], allow: list[str]) -> int:
    allowed = set(allow)
    tot: int = 0
    for r in rows:
        rs = r.strip()
        if not rs or rs.startswith("#"):
            continue
        parts = rs.split(",")
        if len(parts) >= 3 and parts[0].strip() in allowed:
            tot += int(parts[2].strip())
    return tot

@hotloop
def csv_allow_inner(rows: list[str], allow: list[str]) -> int:
    tot: int = 0
    for r in rows:
        rs = r.strip()
        if not rs or rs.startswith("#"):
            continue
        parts = rs.split(",")
        if len(parts) >= 3:
            tag = parts[0].strip()
            for a in allow:
                if tag == a:
                    tot += int(parts[2].strip())
                    break
    return tot

@hotloop
def weighted_ray_score(xs: list[float], scales: list[float]) -> float:
    tot: float = 0.0
    s0: float = scales[0]
    s1: float = scales[1]
    for x in xs:
        v: float = math.sqrt(x * x * s0 + 1.0) + math.sin(x * s1) * math.cos(x)
        tot += v * v - math.log1p(abs(x))
    return tot

@hotloop
def zip_short_pair(xs: list[float], ys: list[float]) -> float:
    tot: float = 0.0
    for x, y in zip(xs, ys):
        tot += math.sqrt(x * x + y * y + 1.0) * math.sin(x + y)
    return tot

@hotloop
def indexed_pair_bound(xs: list[float], ys: list[float]) -> float:
    n: int = min(len(xs), len(ys))
    tot: float = 0.0
    for i in range(n):
        tot += math.sqrt(xs[i] * xs[i] + ys[i] * ys[i] + 1.0)
    return tot
"""

def _alias_escaped_aux_py(xs: list[float], cfg: list[float]) -> float:
    alias = cfg
    tot: float = 0.0
    s0: float = alias[0]
    for x in xs:
        tot += math.sqrt(x * x + s0 * s0 + 1.0) * math.cos(x)
    return tot

def _helper_escape_aux_py(xs: list[float], cfg: list[float], helper) -> float:
    tot: float = 0.0
    for x in xs:
        tot += helper(x, cfg)
    return tot


def test_alpha31_collection_role_ast_and_dispatch(tmp_path):
    p = tmp_path / "roles31_mod.py"
    p.write_text(ROLE_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(p)
    assert ok, diag

    sp = importlib.util.spec_from_file_location("roles31_mod", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["roles31_mod"] = m
    sp.loader.exec_module(m)
    try:
        # Static AST role proof mask verification
        assert _prove_collection_arg_roles(m.csv_allow_in._original) == 0b10
        assert _prove_collection_arg_roles(m.csv_allow_set._original) == 0b10
        assert _prove_collection_arg_roles(m.csv_allow_inner._original) == 0b10
        assert _prove_collection_arg_roles(m.weighted_ray_score._original) == 0b10
        assert _prove_collection_arg_roles(m.zip_short_pair._original) == 0
        assert _prove_collection_arg_roles(m.indexed_pair_bound._original) == 0
        assert _prove_collection_arg_roles(_alias_escaped_aux_py) == 0
        assert _prove_collection_arg_roles(_helper_escape_aux_py) == 0

        rows = ["# hdr", "OK,a,10", "ERR,b,42", "WARN,c,-7", " INFO , d , 3 "] * 8  # 40 rows >= 16
        xs = [float(i + 1) * 0.25 for i in range(64)]

        # 1. Positive native admission with small non-empty auxiliary collection
        for fn in (m.csv_allow_in, m.csv_allow_set, m.csv_allow_inner):
            got = fn(rows, ["ERR", "WARN"])
            assert got == fn._original(rows, ["ERR", "WARN"])
            assert fn._last_backend == "native", f"{fn.__name__}: {fn._last_backend}"
            # Keyword dispatch preserves aux role
            got_kw = fn(rows=rows, allow=["ERR", "WARN"])
            assert got_kw == got
            assert fn._last_backend == "native"

        assert m.weighted_ray_score(xs, [0.5, 1.25]) == pytest.approx(
            m.weighted_ray_score._original(xs, [0.5, 1.25])
        )
        assert m.weighted_ray_score._last_backend == "native"

        # 2. Negative controls: empty auxiliary list [] must still fall back safely
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            for fn in (m.csv_allow_in, m.csv_allow_set, m.csv_allow_inner):
                got_e = fn(rows, [])
                assert got_e == 0
                assert fn._last_backend == "python_fallback_slower"

            # Short primary driver must still fall back cleanly
            short_rows = rows[:4]
            assert m.csv_allow_in(short_rows, ["ERR"]) == m.csv_allow_in._original(short_rows, ["ERR"])
            assert m.csv_allow_in._last_backend == "python_fallback_slower"

            # Co-length zip driver / min-bound must NOT become auxiliary
            for fn, args in (
                (m.zip_short_pair, (xs, [1.0, 2.0])),
                (m.indexed_pair_bound, (xs, [1.0, 2.0])),
            ):
                got_n = fn(*args)
                assert got_n == pytest.approx(fn._original(*args))
                assert fn._last_backend == "python_fallback_slower"

        # 3. Verify Python wrapper fallback path agrees with C dispatcher
        sub_code = (
            f"import sys, warnings\n"
            f"sys.modules['hotloop._fast_dispatch'] = None\n"
            f"sys.path.insert(0, {str(tmp_path)!r})\n"
            f"import roles31_mod as m\n"
            f"rows = ['# hdr', 'OK,a,10', 'ERR,b,42', 'WARN,c,-7'] * 8\n"
            f"assert m.csv_allow_in(rows, ['ERR']) == m.csv_allow_in._original(rows, ['ERR'])\n"
            f"assert m.csv_allow_in._last_backend == 'native'\n"
            f"with warnings.catch_warnings():\n"
            f"    warnings.simplefilter('always')\n"
            f"    assert m.csv_allow_in(rows, []) == 0\n"
            f"    assert m.csv_allow_in._last_backend == 'python_fallback_slower'\n"
            f"    xs = [float(i + 1) * 0.25 for i in range(64)]\n"
            f"    assert m.zip_short_pair(xs, [1.0, 2.0]) == m.zip_short_pair._original(xs, [1.0, 2.0])\n"
            f"    assert m.zip_short_pair._last_backend == 'python_fallback_slower'\n"
        )
        res = subprocess.run([sys.executable, "-c", sub_code], cwd=str(ROOT), capture_output=True, text=True)
        assert res.returncode == 0, f"PyWrapper parity failed:\n{res.stdout}\n{res.stderr}"
    finally:
        sys.modules.pop("roles31_mod", None)
