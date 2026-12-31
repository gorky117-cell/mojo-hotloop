"""Alpha.64 comprehensive compiler, cross-function, memory, cardinality, and negative-control suite."""
from __future__ import annotations

import importlib.util
import json
import math
import os
import pathlib
import resource
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

import pytest

import hotloop


REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_built(tmp_path: Path, name: str, src: str):
    mod_dir = tmp_path / name
    mod_dir.mkdir(exist_ok=True)
    mod_py = mod_dir / f"{name}.py"
    mod_py.write_text(src, encoding="utf-8")
    subprocess.check_call(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"],
        cwd=str(REPO_ROOT),
    )
    mojo_txt = (mod_dir / "fast.mojo").read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, mod_py)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod, mod_py, mojo_txt


def test_alpha64_c27_c28_c29_c30_phase_d_and_phase_f(tmp_path: Path) -> None:
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def rq_sum(xs: list[int], lo: list[int], hi: list[int]) -> int:
    acc: int = 0
    for q in range(len(lo)):
        acc += sum(xs[lo[q]:hi[q]])
    return acc

@hotloop(force_native=True)
def join_cnt(a: list[int], b: list[int]) -> int:
    acc: int = 0
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i] == b[j]:
                acc += 1
    return acc

@hotloop(force_native=True)
def join_w(a: list[int], b: list[int], wb: list[int]) -> int:
    acc: int = 0
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i] == b[j]:
                acc += wb[j]
    return acc

@hotloop(force_native=True)
def freq_str(keys: list[str]) -> dict[str, int]:
    d: dict[str, int] = {}
    for k in keys:
        d[k] = d.get(k, 0) + 1
    return d

@hotloop(force_native=True)
def freq_int(keys: list[int]) -> dict[int, int]:
    d: dict[int, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0) + 1
    return d

@hotloop(force_native=True)
def wgroup_si(keys: list[str], w: list[int], q: list[int]) -> dict[str, int]:
    d: dict[str, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0) + w[i] * q[i]
    return d

@hotloop(force_native=True)
def wgroup_sf(keys: list[str], w: list[float], q: list[float]) -> dict[str, float]:
    d: dict[str, float] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0.0) + w[i] * q[i]
    return d

@hotloop(force_native=True)
def gby_min_si(keys: list[str], vals: list[int]) -> dict[str, int]:
    d: dict[str, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        v = vals[i]
        if k not in d or v < d[k]:
            d[k] = v
    return d

@hotloop(force_native=True)
def gby_max_sf(keys: list[str], vals: list[float]) -> dict[str, float]:
    d: dict[str, float] = {}
    for i in range(len(keys)):
        k = keys[i]
        v = vals[i]
        if k not in d or v > d[k]:
            d[k] = v
    return d

@hotloop(force_native=True)
def c07_stats(xs: list[int]) -> int:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop(force_native=True)
def c07_max_first(xs: list[int]) -> int:
    hi = max(xs)
    lo = min(xs)
    return hi - lo

def _keep_above(xs: list[int], thr: int) -> list[int]:
    cut = thr + 1
    return [x for x in xs if x > cut]

def _scale_list(xs: list[int], k: int) -> list[int]:
    fac = k * 2
    return [x * fac for x in xs]

def _cond_prod(xs: list[int], flag: int) -> list[int]:
    if flag > 0:
        return [x * x for x in xs]
    else:
        return [x + 1 for x in xs]

@hotloop(force_native=True)
def pipe_multi_stmt(xs: list[int], thr: int) -> int:
    return sum(_keep_above(xs, thr))

@hotloop(force_native=True)
def pipe_cond(xs: list[int], flag: int) -> int:
    return sum(_cond_prod(xs, flag))

@hotloop(force_native=True)
def pipe_len(xs: list[int], thr: int) -> int:
    return len(_keep_above(xs, thr))

@hotloop(force_native=True)
def pipe_chain(xs: list[int], thr: int, k: int) -> int:
    return sum(_scale_list(_keep_above(xs, thr), k))

# Negative control: recursive helper MUST NOT be inlined
def _rec_prod(xs: list[int]) -> list[int]:
    return _rec_prod(xs) if xs else []

@hotloop(force_native=True)
def call_rec(xs: list[int]) -> int:
    return sum(_rec_prod(xs))

# Negative control: side-effecting helper MUST NOT be inlined
def _impure_prod(xs: list[int]) -> list[int]:
    print("side")
    return [x for x in xs]

@hotloop(force_native=True)
def call_impure(xs: list[int]) -> int:
    return sum(_impure_prod(xs))

@hotloop
def adaptive_str_hist(keys: list[str], prune_lt: int) -> int:
    freq: dict[str, int] = {}
    for k in keys:
        freq[k] = freq.get(k, 0) + 1
    drops: list[str] = [k for k in freq.keys() if freq[k] < prune_lt]
    for dk in drops:
        del freq[dk]
    return len(freq) * 100 + sum(freq.values())
"""
    mod, _, mojo = _load_built(tmp_path, "a64_feat_mod", src)
    try:
        for mk in (
            "# hotloop:c27_range_query_prefix_o_nq:int",
            "# hotloop:e64_recoverable_calloc:prefix_i128",
            "# hotloop:c28_nested_join_o_nm:count",
            "# hotloop:c28_nested_join_o_nm:weighted",
            "# hotloop:c29_dict_ret:freq_count_str_int",
            "# hotloop:c29_dict_ret:freq_count_int_int",
            "# hotloop:c29_dict_ret:weighted_groupby_str_int",
            "# hotloop:c29_dict_ret:weighted_groupby_str_float",
            "# hotloop:c29_dict_ret:groupby_min_str_int",
            "# hotloop:c29_dict_ret:groupby_max_str_float",
            "# hotloop:c30_multi_red_1pass:int",
            "# hotloop:d64_helper_guard:pipe_multi_stmt:",
            "# hotloop:d64_helper_guard:pipe_chain:_keep_above,_scale_list",
        ):
            assert mk in mojo, f"missing marker: {mk}"

        xs = [(i * 13) % 50 - 20 for i in range(100)]
        lo = [i % 40 for i in range(25)]
        hi = [lo[i] + (i % 30) + 1 for i in range(25)]
        assert mod.rq_sum(xs, lo, hi) == mod.rq_sum._original(xs, lo, hi) and mod.rq_sum._last_backend == "native"
        assert mod.rq_sum([], [], []) == 0
        assert mod.rq_sum(xs, [50, 200], [10, 250]) == mod.rq_sum._original(xs, [50, 200], [10, 250])
        assert mod.rq_sum(xs, [-1, 0], [3, 5]) == mod.rq_sum._original(xs, [-1, 0], [3, 5])
        assert mod.rq_sum._last_backend == "python_fallback_semantics"
        # Overflow in C27 falls back cleanly to Python arbitrary precision
        big_xs = [(1 << 62)] * 40
        assert mod.rq_sum(big_xs, [0, 0, 0, 0], [10, 10, 10, 10]) == mod.rq_sum._original(big_xs, [0, 0, 0, 0], [10, 10, 10, 10])
        assert mod.rq_sum._last_backend == "python_fallback_overflow"

        # C28 joins (both <32 fallback loop and >=32 hash map + overflow fallback)
        b_arr = [i % 25 for i in range(60)]
        wb = [(i % 5) + 1 for i in range(60)]
        assert mod.join_cnt(xs[:10], b_arr[:10]) == mod.join_cnt._original(xs[:10], b_arr[:10])
        assert mod.join_cnt(xs, b_arr) == mod.join_cnt._original(xs, b_arr) and mod.join_cnt._last_backend == "native"
        assert mod.join_w(xs, b_arr, wb) == mod.join_w._original(xs, b_arr, wb) and mod.join_w._last_backend == "native"

        # C29 dict returns incl. empty, embedded NUL, Unicode, bool/subclass rejection, NaN
        ks = ["a\x00b", "é", "😀", "a\x00b", "z"] * 16
        ki = [i % 7 for i in range(80)]
        vi = [(i * 17) % 100 - 50 for i in range(80)]
        wi = [(i % 5) + 1 for i in range(80)]
        vf = [float(v) * 0.25 for v in vi]
        wf = [float(w) * 0.5 for w in wi]
        for fn, args in (
            (mod.freq_str, (ks,)),
            (mod.freq_str, ([],)),
            (mod.freq_int, (ki,)),
            (mod.wgroup_si, (ks, wi, vi)),
            (mod.wgroup_sf, (ks, wf, vf)),
            (mod.gby_min_si, (ks, vi)),
            (mod.gby_max_sf, (ks, vf)),
        ):
            assert fn(*args) == fn._original(*args) and fn._last_backend == "native"
        assert mod.freq_int([True, 1, False, 0]) == {True: 2, False: 2}
        assert mod.freq_int._last_backend == "python_fallback_semantics"
        # NaN parity on groupby_max
        got_nan = mod.gby_max_sf(["a", "a", "b", "b"], [1.0, float("nan"), float("nan"), 5.0])
        assert got_nan["a"] == 1.0 and math.isnan(got_nan["b"])

        # C30 single-pass multi-reduction (incl. ValueError order & bigint overflow fallback)
        assert mod.c07_stats(xs) == mod.c07_stats._original(xs) and mod.c07_stats._last_backend == "native"
        assert mod.c07_stats([1 << 70, 1]) == (2 << 70)
        assert mod.c07_stats._last_backend == "python_fallback_overflow"
        with pytest.raises(ValueError, match="min\\(\\)"):
            mod.c07_stats([])
        with pytest.raises(ValueError, match="max\\(\\)"):
            mod.c07_max_first([])

        # Phase D v2 + runtime helper-binding guard!
        assert mod.pipe_multi_stmt(xs, 5) == mod.pipe_multi_stmt._original(xs, 5) and mod.pipe_multi_stmt._last_backend == "native"
        assert mod.pipe_cond(xs, 1) == mod.pipe_cond._original(xs, 1) and mod.pipe_cond._last_backend == "native"
        assert mod.pipe_cond(xs, 0) == mod.pipe_cond._original(xs, 0) and mod.pipe_cond._last_backend == "native"
        assert mod.pipe_len(xs, 5) == mod.pipe_len._original(xs, 5) and mod.pipe_len._last_backend == "native"
        assert mod.pipe_chain(xs, 5, 3) == mod.pipe_chain._original(xs, 5, 3) and mod.pipe_chain._last_backend == "native"
        why_pc = hotloop.why(mod.pipe_chain)
        assert set(why_pc["inlined_helper_guards"]) == {"_keep_above", "_scale_list"}

        # Rebinding an inlined helper at runtime MUST fall back cleanly to Python!
        orig_keep = mod._keep_above
        try:
            mod._keep_above = lambda arr, t: [100]
            assert mod.pipe_chain(xs, 5, 3) == 600
            assert mod.pipe_chain._last_backend == "python_fallback_semantics"
            assert hotloop.why(mod.pipe_chain)["adaptive_routing_note"] == "helper_rebound:_keep_above"
        finally:
            mod._keep_above = orig_keep
        assert mod.pipe_chain(xs, 5, 3) == mod.pipe_chain._original(xs, 5, 3)
        assert mod.pipe_chain._last_backend == "native"

        # Negative controls stay Python fallback
        assert mod.call_rec([]) == 0 and mod.call_rec._last_backend == "python_fallback"
        assert mod.call_impure([1, 2]) == 3 and mod.call_impure._last_backend == "python_fallback"

        # Phase F adaptive cardinality sampler: low/mod stays native, high-uniq routes to Python
        low_keys = [f"k_{i % 15}" for i in range(180)]
        uniq_keys = [f"uniq_item_{i}" for i in range(180)]
        assert mod.adaptive_str_hist(low_keys, 10) == mod.adaptive_str_hist._original(low_keys, 10)
        assert mod.adaptive_str_hist._last_backend == "native"
        assert mod.adaptive_str_hist(uniq_keys, 2) == mod.adaptive_str_hist._original(uniq_keys, 2)
        assert mod.adaptive_str_hist._last_backend == "python_fallback_slower"
        assert hotloop.why(mod.adaptive_str_hist)["adaptive_routing_note"] == "high_cardinality_sample"
    finally:
        sys.modules.pop("a64_feat_mod", None)


def test_alpha64_alloc_guards_isolated_rlimit_as(tmp_path: Path) -> None:
    """Verify C27/C28/C29 allocation guards work cleanly under RLIMIT_AS=768 MiB using an
    isolated uninstrumented _fast_dispatch build (matching Alpha.62 isolation contract)."""
    uninst = tmp_path / "uninst"
    pkg = uninst / "hotloop"
    pkg.mkdir(parents=True)
    # Copy hotloop python files and compile uninstrumented _fast_dispatch.so
    for f in (REPO_ROOT / "hotloop").glob("*.py"):
        (pkg / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    (pkg / "backends").mkdir()
    for f in (REPO_ROOT / "hotloop" / "backends").glob("*.py"):
        (pkg / "backends" / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    import sysconfig
    so_name = f"_fast_dispatch{sysconfig.get_config_var('EXT_SUFFIX')}"
    subprocess.check_call([
        "gcc", "-O2", "-shared", "-fPIC",
        f"-I{sysconfig.get_path('include')}",
        str(REPO_ROOT / "hotloop" / "_fast_dispatch.c"),
        "-o", str(pkg / so_name),
    ])

    mod_dir = tmp_path / "ag64"
    mod_dir.mkdir()
    mod_py = mod_dir / "ag64.py"
    mod_py.write_text(
        "from hotloop import hotloop\n"
        "@hotloop(force_native=True)\n"
        "def rq_s(xs: list[int], lo: list[int], hi: list[int]) -> int:\n"
        "    a: int = 0\n"
        "    for q in range(len(lo)):\n"
        "        a += sum(xs[lo[q]:hi[q]])\n"
        "    return a\n"
        "@hotloop(force_native=True)\n"
        "def fc_i(xs: list[int]) -> dict[int, int]:\n"
        "    d: dict[int, int] = {}\n"
        "    for x in xs:\n"
        "        d[x] = d.get(x, 0) + 1\n"
        "    return d\n",
        encoding="utf-8",
    )
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"], cwd=str(REPO_ROOT))
    child = (
        "import resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))\n"
        f"sys.path.insert(0, {str(mod_dir)!r})\n"
        "import ag64\n"
        "xs = list(range(200))\n"
        "assert ag64.rq_s(xs, [0, 10, 20, 30], [50, 60, 70, 80]) == ag64.rq_s._original(xs, [0, 10, 20, 30], [50, 60, 70, 80])\n"
        "assert ag64.fc_i(xs) == {i: 1 for i in xs}\n"
        "print('A64_RLIMIT_OK')\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("LD_PRELOAD", "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS")}
    env["PYTHONPATH"] = str(uninst)
    r = subprocess.run([sys.executable, "-c", child], cwd=str(tmp_path), env=env, capture_output=True, text=True)
    assert r.returncode == 0, f"rc={r.returncode}\nOUT:{r.stdout}\nERR:{r.stderr}"
    assert "A64_RLIMIT_OK" in r.stdout


def test_alpha64_closure_semantic_audit_regressions(tmp_path: Path) -> None:
    """Alpha.64 closure audit: prevent Phase D v2 preamble silencing & var capture, and C27/C28 OOB reads."""
    import ast
    from hotloop._opt_analysis import try_inline_prod_cons_calls

    # 1. AST unit test: chained fusion must reject variable capture of outer free name by inner target
    src_cap = (
        "def inner_y(xs: list[int], k: int) -> list[int]:\n"
        "    return [y * k for y in xs]\n"
        "def outer_y(xs: list[int], k: int, y: int) -> list[int]:\n"
        "    return [x + y for x in inner_y(xs, k)]\n"
        "def caller(xs: list[int], k: int, y: int) -> int:\n"
        "    return sum(outer_y(xs, k, y))\n"
    )
    t_cap = ast.parse(src_cap)
    h_cap = {n.name: n for n in t_cap.body if isinstance(n, ast.FunctionDef) and n.name != "caller"}
    c_cap = next(n for n in t_cap.body if isinstance(n, ast.FunctionDef) and n.name == "caller")
    assert try_inline_prod_cons_calls(c_cap, h_cap) == 0

    # 2. AST unit test: chained arg fusion must reject variable capture too
    src_cap2 = (
        "def h1(xs: list[int], k: int) -> list[int]:\n"
        "    return [y * k for y in xs]\n"
        "def h2(zs: list[int], y: int) -> list[int]:\n"
        "    return [x + y for x in zs]\n"
        "def caller2(xs: list[int], k: int, y: int) -> int:\n"
        "    return sum(h2(h1(xs, k), y))\n"
    )
    t_cap2 = ast.parse(src_cap2)
    h_cap2 = {n.name: n for n in t_cap2.body if isinstance(n, ast.FunctionDef) and n.name != "caller2"}
    c_cap2 = next(n for n in t_cap2.body if isinstance(n, ast.FunctionDef) and n.name == "caller2")
    assert try_inline_prod_cons_calls(c_cap2, h_cap2) == 0

    # 3. Runtime tests: raising preamble on empty input, C27 lo>hi & hi>lo, C28 wb<b & empty a
    mod_dir = tmp_path / "a64_cl"
    mod_dir.mkdir()
    mod_py = mod_dir / "a64_cl.py"
    mod_py.write_text(
        "from hotloop import hotloop\n"
        "def helper_div(xs: list[int], d: int) -> list[int]:\n"
        "    s = 10 // d\n"
        "    return [x + s for x in xs]\n"
        "@hotloop(force_native=True)\n"
        "def caller_div(xs: list[int], d: int) -> int:\n"
        "    return sum(helper_div(xs, d))\n"
        "@hotloop(force_native=True)\n"
        "def rq_chk(xs: list[int], lo: list[int], hi: list[int]) -> int:\n"
        "    acc: int = 0\n"
        "    for q in range(len(lo)):\n"
        "        acc += sum(xs[lo[q]:hi[q]])\n"
        "    return acc\n"
        "@hotloop(force_native=True)\n"
        "def jn_chk(a: list[int], b: list[int], wb: list[int]) -> int:\n"
        "    acc: int = 0\n"
        "    for i in range(len(a)):\n"
        "        for j in range(len(b)):\n"
        "            if a[i] == b[j]:\n"
        "                acc += wb[j]\n"
        "    return acc\n",
        encoding="utf-8",
    )
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"], cwd=str(REPO_ROOT))
    sys.path.insert(0, str(mod_dir))
    try:
        import importlib
        m = importlib.import_module("a64_cl")
        with pytest.raises(ZeroDivisionError):
            m.caller_div([], 0)
        assert m.caller_div([1, 2, 3], 2) == 21
        xs = list(range(64))
        with pytest.raises(IndexError):
            m.rq_chk(xs, [0, 1, 2, 3, 4, 5], [10, 11, 12, 13])
        assert m.rq_chk(xs, [0, 0, 5, 10], [64, 32, 40, 200]) == m.rq_chk._original(xs, [0, 0, 5, 10], [64, 32, 40, 200])
        a = list(range(40))
        b = list(range(40))
        with pytest.raises(IndexError):
            m.jn_chk(a, b, [1] * 20)
        assert m.jn_chk([], b, [1] * 20) == 0
        assert m.jn_chk(a, b, [2] * 40) == 80
    finally:
        sys.path.remove(str(mod_dir))
        sys.modules.pop("a64_cl", None)
