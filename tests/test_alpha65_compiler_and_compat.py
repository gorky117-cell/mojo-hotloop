"""Alpha.65 compiler passes C31-C36, Phase D/E/F/G, why() source_location, and RLIMIT_AS suite."""
from __future__ import annotations

import ast
import importlib
import math
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

MOD_SRC = r'''
from hotloop import hotloop

@hotloop(force_native=True)
def swep_pair(xs: list[int], w: int) -> int:
    acc: int = 0
    for i in range(0, len(xs) - w + 1):
        lo = min(xs[i : i + w])
        hi = max(xs[i : i + w])
        acc += hi - lo
    return acc

@hotloop(force_native=True)
def snap_dict_ii(d: dict[int, int], qs: list[int]) -> int:
    t: int = 0
    for q in qs:
        t += d.get(q, -1)
    return t

@hotloop(force_native=True)
def snap_set_i(s: set[int], qs: list[int]) -> int:
    c: int = 0
    for q in qs:
        if q in s:
            c += 1
    return c

@hotloop(force_native=True)
def freq_str_fc(xs: list[str]) -> dict[str, int]:
    d: dict[str, int] = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d

@hotloop(force_native=True)
def freq_int_fc(xs: list[int]) -> dict[int, int]:
    d: dict[int, int] = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d

@hotloop(force_native=True)
def dedup_i_fc(xs: list[int]) -> list[int]:
    seen = set()
    out = []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

@hotloop(force_native=True)
def dedup_s_fc(xs: list[str]) -> list[str]:
    seen = set()
    out = []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

@hotloop(force_native=True)
def topk_i5(xs: list[int]) -> list[int]:
    return sorted(xs)[:5]

@hotloop(force_native=True)
def topk_f_rk(xs: list[float], k: int) -> list[float]:
    return sorted(xs, reverse=True)[:k]

@hotloop(force_native=True)
def sorted_min_i(xs: list[int]) -> int:
    return sorted(xs)[0]

@hotloop(force_native=True)
def sorted_max_f(xs: list[float]) -> float:
    return sorted(xs)[-1]

@hotloop(force_native=True)
def local_sum_2s(xs: list[int], thr: int) -> int:
    tmp = [x * 2 + 1 for x in xs if x >= thr]
    return sum(tmp)

@hotloop(force_native=True)
def local_len_2s(xs: list[int], thr: int) -> int:
    tmp = [x * 3 for x in xs if x > thr]
    return len(tmp)

@hotloop(force_native=True)
def local_max_2s(xs: list[int], thr: int) -> int:
    tmp = [x + 5 for x in xs if x >= thr]
    return max(tmp)

@hotloop(force_native=True)
def licm_f64(xs: list[float], a: float, b: float, c: float) -> float:
    acc: float = 0.0
    for x in xs:
        acc += x + (a * b + c * 2.5)
    return acc

@hotloop(force_native=True)
def cond_freq_i(xs: list[int], thr: int) -> dict[int, int]:
    d: dict[int, int] = {}
    for x in xs:
        if x > thr:
            d[x] = d.get(x, 0) + 1
    return d

@hotloop(force_native=True)
def cond_freq_i_flip(xs: list[int], thr: int) -> dict[int, int]:
    d: dict[int, int] = {}
    for x in xs:
        if thr <= x:
            d[x] = d.get(x, 0) + 1
    return d

@hotloop(force_native=True)
def cond_freq_s(xs: list[str], pfx: str) -> dict[str, int]:
    d: dict[str, int] = {}
    for x in xs:
        if x.startswith(pfx):
            d[x] = d.get(x, 0) + 1
    return d

@hotloop(force_native=True)
def minmax_i(xs: list[int]) -> tuple[int, int]:
    lo = xs[0]
    hi = xs[0]
    for x in xs:
        if x < lo: lo = x
        if x > hi: hi = x
    return (lo, hi)

@hotloop(force_native=True)
def sum_cnt_f(xs: list[float]) -> tuple[float, int]:
    s: float = 0.0
    c: int = 0
    for x in xs:
        s += x
        c += 1
    return (s, c)

@hotloop(force_native=True)
def sum_cnt_i(xs: list[int]) -> tuple[int, int]:
    s: int = 0
    c: int = 0
    for x in xs:
        s += x
        c += 1
    return (s, c)

def _imp_keep(xs: list[int], thr: int) -> list[int]:
    out = []
    for x in xs:
        if x >= thr:
            out.append(x * 2)
    return out

@hotloop(force_native=True)
def caller_imp(xs: list[int], thr: int) -> int:
    return sum(_imp_keep(xs, thr))

@hotloop(force_native=True)
def caller_imp_cfold(xs: list[int]) -> int:
    return sum(_imp_keep(xs, 3))
'''


def test_alpha65_c31_c36_phase_efg_and_why(tmp_path: Path) -> None:
    from hotloop import why
    from hotloop._opt_analysis import try_fuse_local_listcomp

    # AST negative tests for C35: double-used temp and raising len() must NOT fuse
    src_dbl = "def f(xs: list[int]) -> int:\n    t = [x for x in xs]\n    s = sum(t)\n    return s + len(t)\n"
    fn_dbl = ast.parse(src_dbl).body[0]
    assert try_fuse_local_listcomp(fn_dbl) == 0  # type: ignore[arg-type]
    src_div = "def f(xs: list[int]) -> int:\n    t = [10 // x for x in xs]\n    return len(t)\n"
    fn_div = ast.parse(src_div).body[0]
    assert try_fuse_local_listcomp(fn_div) == 0  # type: ignore[arg-type]

    mod_dir = tmp_path / "a65_mod"
    mod_dir.mkdir()
    mod_py = mod_dir / "a65_mod.py"
    mod_py.write_text(MOD_SRC, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"], cwd=str(REPO_ROOT))
    mojo_txt = (mod_dir / "fast.mojo").read_text(encoding="utf-8")
    for mk in (
        "c31_swep_val_ring",
        "c32_flat_open_addr_snap",
        "c33_zero_copy_freq_dict",
        "c33_dense_int_hist",
        "c34_topk_selection",
        "c35_local_comp_fused",
        "c36_scalar_licm_cse",
        "e65_c24_c29_fast_capsule",
        "f65_cond_freq_dict",
        "f65_scalar_pair_tuple",
        "g65_imp_helper_inlined",
        "d64_helper_guard",
    ):
        assert mk in mojo_txt, f"Missing expected marker {mk} in fast.mojo"

    sys.path.insert(0, str(mod_dir))
    try:
        m = importlib.import_module("a65_mod")
        no_fd = os.environ.get("HOTLOOP_NO_FAST_DISPATCH") == "1"

        xs_i = [(i * 19 + 7) % 103 - 51 for i in range(250)]
        xs_f = [float((i * 17 + 3) % 97) * 0.25 for i in range(250)]

        # C31 stack & heap ring
        for w in (7, 8, 32, 100, 300):
            assert m.swep_pair(xs_i, w) == m.swep_pair._original(xs_i, w)
        assert m.swep_pair([], 16) == 0

        # C32 dense + sparse + 0 + extreme Int64
        d_dense = {k: k * 3 + 1 for k in range(-20, 20)}
        d_sparse = {0: 99, -(1 << 62): 7, (1 << 62): -3, **{i: i for i in range(1, 30)}}
        q_dense = np.array([-25, -20, 0, 19, 25] * 25, dtype=np.int64)
        q_sparse = np.array([0, -(1 << 62), (1 << 62), 5, 99999] * 20, dtype=np.int64)
        assert m.snap_dict_ii(d_dense, q_dense) == m.snap_dict_ii._original(d_dense, q_dense.tolist())
        assert m.snap_dict_ii(d_sparse, q_sparse) == m.snap_dict_ii._original(d_sparse, q_sparse.tolist())
        assert m.snap_set_i(set(d_dense.keys()), q_dense) == m.snap_set_i._original(set(d_dense.keys()), q_dense.tolist())
        assert m.snap_set_i(set(d_sparse.keys()), q_sparse) == m.snap_set_i._original(set(d_sparse.keys()), q_sparse.tolist())

        # C33 zero-copy PyObjectPtr str freq + refcount + NUL/astral + dense/wide int freq
        u_in = ["a\x00b", "a", "a\x00b", "🚀", "हिंदी", "🚀", ""]
        assert m.freq_str_fc(u_in) == m.freq_str_fc._original(u_in)
        assert list(m.freq_str_fc(u_in).keys()) == ["a\x00b", "a", "🚀", "हिंदी", ""]
        rc_s = "alpha65_refcheck_str_unique"
        rc_b = sys.getrefcount(rc_s)
        for _ in range(30):
            res_d = m.freq_str_fc([rc_s] * 8)
            assert res_d == {rc_s: 8}
            del res_d
        assert sys.getrefcount(rc_s) == rc_b
        wide_i = [0, -(1 << 62), (1 << 62), 0, -1, 42, -(1 << 62)] * 10
        assert m.freq_int_fc(xs_i) == m.freq_int_fc._original(xs_i)
        assert list(m.freq_int_fc(xs_i).keys()) == list(m.freq_int_fc._original(xs_i).keys())
        assert m.freq_int_fc(wide_i) == m.freq_int_fc._original(wide_i)
        assert list(m.freq_int_fc(wide_i).keys()) == list(m.freq_int_fc._original(wide_i).keys())
        assert m.freq_int_fc([]) == {}

        # Phase E: C24/C29/C34 bind HotloopDispatcher when fast dispatch enabled
        if not no_fd:
            for fn_nm in ("freq_str_fc", "freq_int_fc", "dedup_i_fc", "dedup_s_fc", "topk_i5", "cond_freq_i", "cond_freq_s", "minmax_i"):
                assert type(getattr(m, fn_nm)).__name__ == "HotloopDispatcher", fn_nm
        assert m.dedup_i_fc(xs_i + [0, 0, -(1 << 62), -(1 << 62)]) == m.dedup_i_fc._original(xs_i + [0, 0, -(1 << 62), -(1 << 62)])
        assert m.dedup_s_fc(u_in) == ["a\x00b", "a", "🚀", "हिंदी", ""]

        # C34 top-k / sorted extremum + NaN + signed-zero + empty IndexError + k<=0/k>64
        assert m.topk_i5(xs_i) == m.topk_i5._original(xs_i)
        assert m.topk_i5([]) == []
        assert m.topk_f_rk(xs_f, 7) == m.topk_f_rk._original(xs_f, 7)
        _nan_r = m.topk_f_rk([3.0, float("nan"), 1.0], 2)
        assert _nan_r[0] == 3.0 and math.isnan(_nan_r[1])
        sz_r = m.topk_f_rk([0.0, -0.0, 1.0], 3)
        assert math.copysign(1.0, sz_r[1]) == 1.0 and math.copysign(1.0, sz_r[2]) == -1.0
        assert m.topk_f_rk(xs_f, 0) == []
        assert m.topk_f_rk(xs_f, -2) == m.topk_f_rk._original(xs_f, -2)
        assert m.sorted_min_i(xs_i) == min(xs_i)
        assert m.sorted_max_f(xs_f) == max(xs_f)
        with pytest.raises(IndexError):
            m.sorted_min_i([])

        # C35 & C36
        assert m.local_sum_2s(xs_i, 0) == m.local_sum_2s._original(xs_i, 0)
        assert m.local_len_2s(xs_i, 0) == m.local_len_2s._original(xs_i, 0)
        assert m.local_max_2s(xs_i, 0) == m.local_max_2s._original(xs_i, 0)
        assert abs(m.licm_f64(xs_f, 1.5, 2.5, 3.5) - m.licm_f64._original(xs_f, 1.5, 2.5, 3.5)) <= 1e-11
        assert math.isnan(m.licm_f64([1.0, 2.0], float("nan"), 1.0, 0.0))

        # Phase F1 & F2
        assert m.cond_freq_i(xs_i, 0) == m.cond_freq_i._original(xs_i, 0)
        assert m.cond_freq_i_flip(xs_i, 0) == m.cond_freq_i_flip._original(xs_i, 0)
        ss = ["err_a", "ok", "err_🚀", "err_a\x00x", "err_a", "err_🚀"] * 5
        assert m.cond_freq_s(ss, "err_") == m.cond_freq_s._original(ss, "err_")
        assert m.cond_freq_s(ss, "") == m.cond_freq_s._original(ss, "")
        assert m.minmax_i(xs_i) == (min(xs_i), max(xs_i))
        with pytest.raises(IndexError):
            m.minmax_i([])
        sf = [0.1, 0.2, 0.3, 1e16, -1e16, 1.0]
        assert m.sum_cnt_f(sf) == m.sum_cnt_f._original(sf)
        assert m.sum_cnt_f([]) == (0.0, 0)
        assert m.sum_cnt_i(xs_i) == (sum(xs_i), len(xs_i))
        assert m.sum_cnt_i([1 << 70, 1]) == ((1 << 70) + 1, 2)

        # Phase G1/G2 & why() source_location
        assert m.caller_imp(xs_i, 3) == m.caller_imp._original(xs_i, 3)
        assert m.caller_imp_cfold(xs_i) == m.caller_imp_cfold._original(xs_i)
        w0 = why(m.caller_imp)
        assert "a65_mod.py:" in w0["source_location"], w0
        assert "decorator.py" not in w0["source_location"], w0
        assert "_imp_keep" in w0["inlined_helper_guards"], w0
        orig_h = m._imp_keep
        try:
            m._imp_keep = lambda a, t: [777 for x in a if x >= t]
            assert m.caller_imp(xs_i, 3) == m.caller_imp._original(xs_i, 3)
            w1 = why(m.caller_imp)
            assert w1["adaptive_routing_note"] == "helper_rebound:_imp_keep", w1
        finally:
            m._imp_keep = orig_h
    finally:
        sys.path.remove(str(mod_dir))
        sys.modules.pop("a65_mod", None)


def test_alpha65_alloc_guards_under_rlimit_as(tmp_path: Path) -> None:
    """Isolated uninstrumented child under RLIMIT_AS=768 MiB exercising Alpha.65 calloc/free paths."""
    uninst = tmp_path / "uninst_pkg"
    pkg = uninst / "hotloop"
    shutil.copytree(REPO_ROOT / "hotloop", pkg, ignore=shutil.ignore_patterns("*.so", "__pycache__"))
    so_name = f"_fast_dispatch{sysconfig.get_config_var('EXT_SUFFIX')}"
    cc = shutil.which("cc") or shutil.which("gcc")
    assert cc
    subprocess.check_call([
        cc, "-shared", "-fPIC", "-O2", "-Wall", "-Wextra",
        f"-I{sysconfig.get_path('include')}",
        str(REPO_ROOT / "hotloop" / "_fast_dispatch.c"),
        "-o", str(pkg / so_name),
    ])
    mod_dir = tmp_path / "ag65"
    mod_dir.mkdir()
    mod_py = mod_dir / "ag65.py"
    mod_py.write_text(MOD_SRC, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"], cwd=str(REPO_ROOT))
    child = (
        "import resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))\n"
        f"sys.path.insert(0, {str(mod_dir)!r})\n"
        "import ag65\n"
        "xs = list(range(300))\n"
        "assert ag65.swep_pair(xs, 200) == ag65.swep_pair._original(xs, 200)\n"
        "assert ag65.freq_int_fc(xs) == {i: 1 for i in xs}\n"
        "assert ag65.freq_str_fc(['k' + str(i % 15) for i in range(300)]) == ag65.freq_str_fc._original(['k' + str(i % 15) for i in range(300)])\n"
        "assert ag65.cond_freq_i(xs, 150) == ag65.cond_freq_i._original(xs, 150)\n"
        "assert ag65.minmax_i(xs) == (0, 299)\n"
        "assert ag65.topk_i5(xs) == [0, 1, 2, 3, 4]\n"
        "print('A65_RLIMIT_OK')\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("LD_PRELOAD", "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS")}
    env["PYTHONPATH"] = str(uninst)
    r = subprocess.run([sys.executable, "-c", child], cwd=str(tmp_path), env=env, capture_output=True, text=True)
    assert r.returncode == 0, f"rc={r.returncode}\nOUT:{r.stdout}\nERR:{r.stderr}"
    assert "A65_RLIMIT_OK" in r.stdout
