"""Alpha.21 general Python compatibility tests: mixed integer/string/dict/round/trunc/hypot pipelines and math.floor/ceil fallback safety."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import pytest


GEN21_SRC = """
import math
from hotloop import hotloop

@hotloop
def ceil_fallback_probe(x: float) -> int:
    return math.ceil(x)

@hotloop
def floor_fallback_probe(x: float) -> int:
    return math.floor(x)

@hotloop
def parse_bucket_dispatch(rows: list[str], step: float) -> str:
    counts: dict[str, int] = {}
    tot: int = 0
    for r in rows:
        s = r.strip()
        if not s or s.startswith("#"):
            continue
        k, _, raw_v = s.partition(":")
        val: int = int(raw_v.strip(), 0)
        b_num: int = math.trunc(float(val) / step)
        tag = f"{k.upper()}_{b_num:+03d}"
        counts[tag] = counts.get(tag, 0) + 1
        tot += val
    return f"keys={len(counts)}|tot={tot}|ok={counts.get('ERR_+002', 0)}"

@hotloop
def round_hypot_norm(xs: list[float], ys: list[float], scale: float) -> list[int]:
    n: int = min(len(xs), len(ys))
    out: list[int] = []
    for i in range(n):
        d: float = math.hypot(xs[i], ys[i])
        out.append(round(d * scale))
    return out
"""


@pytest.fixture(scope="module")
def gen21_mod(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha21_gen")
    src_p = td / "alpha21_gen_mod.py"
    src_p.write_text(GEN21_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("alpha21_gen_mod", src_p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["alpha21_gen_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha21_ceil_floor_safe_fallback_and_general_native_pipelines(gen21_mod):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for fn in (gen21_mod.ceil_fallback_probe, gen21_mod.floor_fallback_probe):
            for v in (-2.5, 0.0, 3.7, 1e30):
                assert fn(v) == fn._original(v)
                assert fn._last_backend == "python_fallback_semantics"
            with pytest.raises(ValueError):
                fn(float("nan"))
            with pytest.raises(OverflowError):
                fn(float("inf"))

    rows = [" # skip", "err: 0x1a", "ERR : 25", "ok : -0b101", "err: 0o31"] * 12
    assert gen21_mod.parse_bucket_dispatch(rows, 10.0) == gen21_mod.parse_bucket_dispatch._original(rows, 10.0)
    assert gen21_mod.parse_bucket_dispatch._last_backend == "native"

    xs = [3.0, -5.0, 0.0, 1.5, 8.0] * 10
    ys = [4.0, 12.0, -0.0, 2.5, 15.0] * 10
    assert gen21_mod.round_hypot_norm(xs, ys, 2.0) == gen21_mod.round_hypot_norm._original(xs, ys, 2.0)
    assert gen21_mod.round_hypot_norm._last_backend == "native"
