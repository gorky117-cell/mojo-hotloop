"""Alpha.63 compiler, return-origin, algorithmic (C24/C25/C26), cross-fn, alloc-guard, cost-model, and DX tests."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest


def _build_mod(tmp_path: Path, name: str, src: str):
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    mp = d / f"{name}.py"
    mp.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"])
    mojo_text = (d / "fast.mojo").read_text(encoding="utf-8")
    sys.path.insert(0, str(d))
    import importlib
    importlib.invalidate_caches()
    mod = importlib.import_module(name)
    return mod, mojo_text, d


def test_alpha63_phase_a_c24_c25_c26_phase_d_and_dx(tmp_path: Path) -> None:
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def dedup_int_set(xs: list[int]) -> list[int]:
    out: list[int] = []
    seen = set()
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

@hotloop(force_native=True)
def dedup_int_c24(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out

@hotloop(force_native=True)
def dedup_str_set(xs: list[str]) -> list[str]:
    out: list[str] = []
    seen = set()
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

@hotloop(force_native=True)
def dedup_str_c24(xs: list[str]) -> list[str]:
    out: list[str] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out

@hotloop(force_native=True)
def groupby_str_int(keys: list[str], vals: list[int]) -> dict[str, int]:
    d: dict[str, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0) + vals[i]
    return d

@hotloop(force_native=True)
def groupby_int_int(keys: list[int], vals: list[int]) -> dict[int, int]:
    d: dict[int, int] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0) + vals[i]
    return d

@hotloop(force_native=True)
def groupby_str_float(keys: list[str], vals: list[float]) -> dict[str, float]:
    d: dict[str, float] = {}
    for i in range(len(keys)):
        k = keys[i]
        d[k] = d.get(k, 0.0) + vals[i]
    return d

@hotloop(force_native=True)
def filter_dict_ii(d: dict[int, int], thr: int) -> dict[int, int]:
    out: dict[int, int] = {}
    for k, v in d.items():
        if v >= thr:
            out[k] = v
    return out

@hotloop(force_native=True)
def filter_dict_sf(d: dict[str, float], thr: float) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in d.items():
        if v > thr:
            out[k] = v
    return out

@hotloop(force_native=True)
def suffix_min_sum(xs: list[int]) -> int:
    tot = 0
    for i in range(len(xs)):
        tot += min(xs[i:])
    return tot

@hotloop(force_native=True)
def suffix_max_sum(xs: list[int]) -> int:
    tot = 0
    for i in range(len(xs)):
        tot += max(xs[i:])
    return tot

@hotloop(force_native=True)
def suffix_sum_total(xs: list[int]) -> int:
    tot = 0
    for i in range(len(xs)):
        tot += sum(xs[i:])
    return tot

@hotloop(force_native=True)
def suffix_min_plus1(xs: list[int]) -> int:
    tot = 0
    for i in range(len(xs)):
        tot += min(xs[i + 1:])
    return tot

@hotloop(force_native=True)
def pair_sum_cnt(xs: list[int], target: int) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] + xs[j] == target:
                c += 1
    return c

@hotloop(force_native=True)
def pair_sum_const(xs: list[int]) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] + xs[j] == 0:
                c += 1
    return c

def make_sq(xs: list[int], thr: int) -> list[int]:
    return [x * x for x in xs if x > thr]

@hotloop(force_native=True)
def pipe_sum_sq(xs: list[int], thr: int) -> int:
    return sum(make_sq(xs, thr))

def h1(x: int) -> int:
    return x * 3 + 1

def h2(x: int) -> int:
    return x ^ (x >> 1)

def h3(x: int) -> int:
    return x if x > 0 else -x

def h4(a: int, b: int) -> int:
    return h1(a) + h2(b)

@hotloop
def pipe5(n: int) -> int:
    s = 0
    for i in range(n):
        s += h3(h4(i, i + 1))
    return s

@hotloop
def u62_15_style_group(regions: list[str], qty: list[int]) -> int:
    totals = {}
    for i in range(len(regions)):
        r = regions[i]
        totals[r] = totals.get(r, 0) + qty[i]
    acc = 0
    for v in totals.values():
        acc += v
    return acc

@hotloop
def u62_02_style_set_str(tags: list[str]) -> int:
    seen = set()
    c = 0
    for t in tags:
        if t not in seen:
            seen.add(t)
            c += 1
    return c
"""
    mod, mojo, _ = _build_mod(tmp_path, "a63_feat_mod", src)

    for mk in (
        "# hotloop:a63_dedup_identity:int",
        "# hotloop:a63_dedup_identity:str",
        "# hotloop:c24_unique_ordered_o_n:int",
        "# hotloop:c24_unique_ordered_o_n:str",
        "# hotloop:a63_dict_ret:groupby_add_str_int",
        "# hotloop:a63_dict_ret:groupby_add_int_int",
        "# hotloop:a63_dict_ret:groupby_add_str_float",
        "# hotloop:a63_dict_ret:filter_dict_int_int",
        "# hotloop:a63_dict_ret:filter_dict_str_float",
        "# hotloop:c25_suffix_op_o_n:min",
        "# hotloop:c25_suffix_op_o_n:max",
        "# hotloop:c25_suffix_op_o_n:sum",
        "# hotloop:c26_pair_count_o_n:int",
        "# hotloop:d63_prod_cons_inlined:pipe_sum_sq:1",
        "# hotloop:e63_alloc_guard:dedup_int",
        "# hotloop:e63_alloc_guard:dedup_str",
        "# hotloop:e63_alloc_guard:dict_groupby",
        "# hotloop:e63_alloc_guard:dict_filter",
        "# hotloop:e63_alloc_guard:pair_map",
    ):
        assert mk in mojo, f"missing marker: {mk}"

    # Phase A + C24: identity-exact dedup (both < 32 and >= 32, empty, mixed duplicates)
    for xs_i in ([], [100001], [100001, 100002, 100001, -99999, 100002], [100000 + (i % 13) for i in range(80)]):
        for fn in (mod.dedup_int_set, mod.dedup_int_c24):
            got = fn(xs_i)
            exp = fn.__wrapped__(xs_i)
            assert got == exp and fn._last_backend == "native"
            if xs_i:
                assert got[0] is xs_i[0]

    # bool element inside list[int] must fall back to Python semantics!
    mixed_ib = [True, 1, 2]
    for fn in (mod.dedup_int_set, mod.dedup_int_c24):
        got = fn(mixed_ib)
        assert got == [True, 2] and got[0] is True and fn._last_backend == "python_fallback_semantics"

    s1 = "".join(["héllo ", "🌍!"])
    s2 = "".join(["a\x00b", "c"])
    s3 = "".join(["héllo ", "🌍!"])
    xs_s = [s1, s2, s3, "z", ""] * 10
    for fn in (mod.dedup_str_set, mod.dedup_str_c24):
        assert fn([]) == [] and fn._last_backend == "native"
        got = fn(xs_s)
        assert got == fn.__wrapped__(xs_s) and fn._last_backend == "native"
        assert got[0] is xs_s[0] and got[1] is xs_s[1] and got[2] is xs_s[3] and got[3] is xs_s[4]
    # lone surrogate falls back cleanly preserving Python behavior
    surr = ["ok", "\ud800", "ok"]
    for fn in (mod.dedup_str_set, mod.dedup_str_c24):
        _sg = fn(surr)
        assert _sg == ["ok", "\ud800"] and _sg[1] is surr[1] and fn._last_backend in ("native", "python_fallback_semantics")

    # Dict returns: groupby_add & identity-preserving filter_dict
    ks, vs, fv = ["us", "eu", "us", "ap", "eu", "us"], [10, 20, 5, 7, 3, 2], [1.5, 2.25, 0.5, 3.0, 1.0, 2.0]
    g_si = mod.groupby_str_int(ks, vs)
    assert g_si == {"us": 17, "eu": 23, "ap": 7} and list(g_si.keys()) == ["us", "eu", "ap"]
    assert mod.groupby_str_int._last_backend == "native"
    g_ii = mod.groupby_int_int([2, 1, 2, 3], [5, 4, 6, 1])
    assert g_ii == {2: 11, 1: 4, 3: 1} and list(g_ii.keys()) == [2, 1, 3]
    assert mod.groupby_int_int._last_backend == "native"
    g_sf = mod.groupby_str_float(ks, fv)
    assert g_sf == mod.groupby_str_float.__wrapped__(ks, fv) and list(g_sf.keys()) == ["us", "eu", "ap"]
    assert mod.groupby_str_float._last_backend == "native"

    src_ii = {100001: 500001, 100002: 100000, 100003: 900001}
    f_ii = mod.filter_dict_ii(src_ii, 200000)
    assert f_ii == {100001: 500001, 100003: 900001} and list(f_ii.keys()) == [100001, 100003]
    assert f_ii[100001] is src_ii[100001] and f_ii[100003] is src_ii[100003]
    assert mod.filter_dict_ii._last_backend == "native"
    # bool value in filter_dict must fall back cleanly
    assert mod.filter_dict_ii({1: True}, 0) == {1: True}
    assert mod.filter_dict_ii._last_backend == "python_fallback_semantics"

    k_sf1 = "".join(["alp", "ha"])
    src_sf = {k_sf1: 1.5, "beta": -0.5, "gamma": 3.0}
    f_sf = mod.filter_dict_sf(src_sf, 0.0)
    assert f_sf == {k_sf1: 1.5, "gamma": 3.0} and mod.filter_dict_sf._last_backend == "native"
    assert next(iter(f_sf.keys())) is k_sf1

    # C25 suffix extrema/sum (incl. empty-slice ValueError parity!)
    arr = [(i * 17) % 100 - 40 for i in range(90)]
    for fn in (mod.suffix_min_sum, mod.suffix_max_sum, mod.suffix_sum_total):
        assert fn([]) == 0 and fn._last_backend == "native"
        assert fn(arr) == fn.__wrapped__(arr) and fn._last_backend == "native"
    with pytest.raises(ValueError):
        mod.suffix_min_plus1([1, 2, 3])

    # C26 pair-sum count (below 64 AND above 64)
    small_a = [1, -1, 2, -2, 0, 0, 3, -3]
    assert mod.pair_sum_cnt(small_a, 0) == mod.pair_sum_cnt.__wrapped__(small_a, 0)
    assert mod.pair_sum_cnt(arr, 10) == mod.pair_sum_cnt.__wrapped__(arr, 10) and mod.pair_sum_cnt._last_backend == "native"
    assert mod.pair_sum_const(arr) == mod.pair_sum_const.__wrapped__(arr) and mod.pair_sum_const._last_backend == "native"

    # Phase D cross-function prod-cons inlining & 5-fn pipeline
    assert mod.pipe_sum_sq(arr, 5) == mod.pipe_sum_sq.__wrapped__(arr, 5)
    assert mod.pipe_sum_sq._last_backend == "native"
    assert mod.pipe5(200) == mod.pipe5.__wrapped__(200)
    assert mod.pipe5._last_backend == "native"

    # Phase B cost model recovery & Phase I enriched hotloop.why()
    import hotloop
    assert mod.u62_15_style_group([f"r{i%4}" for i in range(16)], list(range(16))) == 120
    assert mod.u62_15_style_group._last_backend == "native"
    assert mod.u62_02_style_set_str([f"t{i%20}" for i in range(256)]) == 20
    assert mod.u62_02_style_set_str._last_backend == "python_fallback_slower"

    assert mod.dedup_int_c24([10, 20, 10]) == [10, 20]
    w_nat = hotloop.why(mod.dedup_int_c24)
    assert w_nat["reason_code"] == "native" and w_nat["source_location"]
    assert any(o["name"] == "unique-ordered-O(N)" for o in w_nat["applied_optimizations"])
    assert w_nat["generated_but_unused_optimizations"] == []
    w_fb = hotloop.why(mod.u62_02_style_set_str)
    assert w_fb["reason_code"] == "unprofitable" and w_fb["source_location"] and w_fb["memory_rejection"] is False


def test_alpha63_helper_edit_invalidates_caller_cache(tmp_path: Path) -> None:
    d = tmp_path / "inv63"
    d.mkdir()
    mp = d / "inv63_mod.py"
    src1 = """from hotloop import hotloop
def helper_v(x: int) -> int:
    return x * 2
@hotloop
def caller_v(n: int) -> int:
    s = 0
    for i in range(n):
        s += helper_v(i)
    return s
"""
    mp.write_text(src1, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"])
    r1 = subprocess.check_output(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(d)!r}); import inv63_mod; print(inv63_mod.caller_v(10), inv63_mod.caller_v._last_backend)"],
        text=True,
    ).strip()
    assert r1 == "90 native", r1
    # Modify helper without modifying caller!
    src2 = src1.replace("return x * 2", "return x * 5")
    mp.write_text(src2, encoding="utf-8")
    r2 = subprocess.check_output(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(d)!r}); import inv63_mod; print(inv63_mod.caller_v(10), inv63_mod.caller_v._last_backend)"],
        text=True,
    ).strip()
    # Must NOT execute stale native code returning 90!
    assert r2.startswith("225 "), f"stale native result after helper edit: {r2}"
    # Rebuilding produces fresh native 225
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(mp), "--no-verify"])
    r3 = subprocess.check_output(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(d)!r}); import inv63_mod; print(inv63_mod.caller_v(10), inv63_mod.caller_v._last_backend)"],
        text=True,
    ).strip()
    assert r3 == "225 native", r3


def test_alpha63_negative_controls_global_producer_and_dict_set() -> None:
    import ast
    from hotloop import _opt_analysis
    # 1. Producer capturing a module global must NOT be inlined
    mod_ast = ast.parse("""
FACTOR = 3
def prod_global(xs: list[int]) -> list[int]:
    return [x * FACTOR for x in xs]
def caller(xs: list[int]) -> int:
    return sum(prod_global(xs))
""")
    hmap = {"prod_global": mod_ast.body[1]}
    assert _opt_analysis.try_inline_prod_cons_calls(mod_ast.body[2], hmap) == 0
    # 2. Dedup with mutation inside loop must NOT match
    m2 = ast.parse("""
def bad_dedup(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        if x not in out:
            out.append(x)
            xs.append(x)
    return out
""")
    assert _opt_analysis.analyze_unique_ordered_dedup(m2.body[0]) is None
    # 3. C26 with non-unit increment must NOT match
    m3 = ast.parse("""
def bad_pair(xs: list[int], target: int) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] + xs[j] == target:
                c += 2
    return c
""")
    assert _opt_analysis.analyze_pair_sum_count_loop(m3.body[0].body[1], {"xs"}, {"i", "j", "c", "target"}, {"xs"}) is None


def test_alpha63_alloc_guards_isolated_rlimit_as(tmp_path: Path) -> None:
    """Verify _hl_alloc_fits guards in dedup/dict_ret with separated instrumented vs RLIMIT_AS child."""
    import hotloop
    import hotloop._fast_dispatch as _fd

    src = """from hotloop import hotloop

@hotloop(force_native=True)
def mk_dedup_int(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out

@hotloop(force_native=True)
def mk_groupby(keys: list[int], vals: list[int]) -> dict[int, int]:
    d: dict[int, int] = {}
    for i in range(len(keys)):
        d[keys[i]] = d.get(keys[i], 0) + vals[i]
    return d
"""
    mod, mojo, d = _build_mod(tmp_path, "ag63", src)
    assert "def _hl_alloc_fits(" in mojo

    def _has_asan(so_path: str) -> bool:
        r = subprocess.run(["readelf", "-d", so_path], capture_output=True, text=True, check=False)
        if r.returncode == 0:
            return any("NEEDED" in ln and ("libasan" in ln or "libubsan" in ln) for ln in r.stdout.splitlines())
        env_np = {k: v for k, v in os.environ.items() if k != "LD_PRELOAD"}
        r2 = subprocess.run(["ldd", so_path], env=env_np, capture_output=True, text=True, check=False)
        return "libasan" in r2.stdout or "libubsan" in r2.stdout

    fd_path = str(Path(_fd.__file__).resolve())
    fd_is_asan = _has_asan(fd_path)
    fd_c_sha = hashlib.sha256((Path(hotloop.__file__).resolve().parent / "_fast_dispatch.c").read_bytes()).hexdigest()

    # Phase 1: active runtime (ASan+UBSan when inside sanitizer harness) without incompatible RLIMIT_AS
    small = [1, 2, 1, 3]
    assert mod.mk_dedup_int(small) == [1, 2, 3] and mod.mk_dedup_int._last_backend == "native"
    assert mod.mk_groupby(small, [10, 20, 30, 40]) == {1: 40, 2: 20, 3: 40} and mod.mk_groupby._last_backend == "native"

    # Phase 2: RLIMIT_AS=768 MiB isolated uninstrumented child
    clean_env = {k: v for k, v in os.environ.items() if k not in ("LD_PRELOAD", "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS", "CC", "CFLAGS", "LDFLAGS")}
    uninst_root = tmp_path / "uninst_pkg"
    if fd_is_asan:
        uninst_hl = uninst_root / "hotloop"
        uninst_hl.mkdir(parents=True)
        src_hl = Path(hotloop.__file__).resolve().parent
        for item in src_hl.iterdir():
            if item.name.startswith("_fast_dispatch") and item.suffix == ".so":
                continue
            dst = uninst_hl / item.name
            shutil.copytree(item, dst) if item.is_dir() else shutil.copy2(item, dst)
        assert hashlib.sha256((uninst_hl / "_fast_dispatch.c").read_bytes()).hexdigest() == fd_c_sha
        ext_suffix = sysconfig.get_config_var("EXT_SUFFIX")
        uninst_so = uninst_hl / f"_fast_dispatch{ext_suffix}"
        subprocess.check_call([
            shutil.which("cc") or "gcc", "-shared", "-fPIC", "-O3", "-ffunction-sections", "-fdata-sections",
            f"-I{sysconfig.get_path('include')}", str(uninst_hl / "_fast_dispatch.c"),
            "-Wl,--gc-sections", "-o", str(uninst_so),
        ], env=clean_env)
        assert not _has_asan(str(uninst_so))
        clean_env["PYTHONPATH"] = str(uninst_root)
        expected_so = str(uninst_so.resolve())
    else:
        expected_so = fd_path

    _sp = f"sys.path.insert(0, {str(uninst_root)!r}); " if fd_is_asan else ""
    drv = (
        f"import pathlib, resource, subprocess, sys; sys.path.insert(0, {str(d)!r}); {_sp}"
        "import hotloop._fast_dispatch as fd, ag63; "
        "so = str(pathlib.Path(fd.__file__).resolve()); "
        "rd = subprocess.run(['readelf', '-d', so], capture_output=True, text=True).stdout; "
        "assert not any('NEEDED' in ln and ('libasan' in ln or 'libubsan' in ln) for ln in rd.splitlines()); "
        "resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024)); "
        "resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); "
        "assert ag63.mk_dedup_int([5, 6, 5]) == [5, 6]; "
        "assert ag63.mk_groupby([1, 2, 1], [1, 2, 3]) == {1: 4, 2: 2}; "
        f"print('AG63_RLIM_OK', so, 'match=' + str(so == {expected_so!r}))\n"
    )
    r = subprocess.run([sys.executable, "-c", drv], cwd=str(tmp_path), env=clean_env, capture_output=True, text=True)
    assert r.returncode == 0, f"rc={r.returncode}\nOUT={r.stdout}\nERR={r.stderr}"
    assert "AG63_RLIM_OK" in r.stdout and "match=True" in r.stdout, r.stdout


def test_alpha63_closure_semantic_audit_regressions(tmp_path: Path) -> None:
    """Alpha.63 Phase B audit regressions: C25 negative start, C26 overflow,
    dedup bool/subclass/surrogate/NUL parity, Phase D early exception ordering,
    and sound direct_restricted preservation on escaped for-targets."""
    src = """from hotloop import hotloop

@hotloop(force_native=True)
def c25_neg_min(xs: list[int], start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop):
        acc += min(xs[i:])
    return acc

@hotloop(force_native=True)
def c25_neg_sum(xs: list[int], start: int, stop: int) -> int:
    acc: int = 0
    for i in range(start, stop):
        acc += sum(xs[i:])
    return acc

@hotloop(force_native=True)
def c26_pairs(xs: list[int], target: int) -> int:
    c: int = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] + xs[j] == target:
                c += 1
    return c

@hotloop(force_native=True)
def dedup_i(xs: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out

@hotloop(force_native=True)
def dedup_s(xs: list[str]) -> list[str]:
    out: list[str] = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out

def _prod_div(xs: list[int]) -> list[int]:
    return [10 // x for x in xs]

@hotloop(force_native=True)
def any_div_exc(xs: list[int]) -> bool:
    return any(_prod_div(xs))

def _prod_sq(xs: list[int]) -> list[int]:
    return [x * x for x in xs]

@hotloop(force_native=True)
def escaped_plus_inline(xs: list[int]) -> int:
    for z in xs:
        pass
    return sum(_prod_sq(xs)) + z
"""
    mod_dir = tmp_path / "a63_audit_mod"
    mod_dir.mkdir()
    mod_py = mod_dir / "a63_audit_mod.py"
    mod_py.write_text(src, encoding="utf-8")
    import importlib.util
    subprocess.check_call([sys.executable, '-m', 'hotloop.cli', 'build', str(mod_py), '--no-verify'])
    spec = importlib.util.spec_from_file_location("a63_audit_mod", mod_py)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["a63_audit_mod"] = mod
    spec.loader.exec_module(mod)

    class SubInt(int):
        pass

    class SubStr(str):
        pass

    try:
        # C25 negative start must fall back cleanly instead of clamping -1 -> 0
        assert mod.c25_neg_min([1, 20, 30, 99], -1, 1) == 100
        assert mod.c25_neg_min._last_backend == "python_fallback_semantics"
        assert mod.c25_neg_min([1, 20, 30, 99], -2, 0) == 129
        assert mod.c25_neg_sum([1, 20, 30, 99], -1, 1) == 249
        assert mod.c25_neg_sum._last_backend == "python_fallback_semantics"
        # Non-negative start stays native
        assert mod.c25_neg_min([1, 20, 30, 5], 0, 3) == 11
        assert mod.c25_neg_min._last_backend == "native"

        # C26 INT64_MIN & bigint overflow fallback
        assert mod.c26_pairs([-(1 << 63)] * 70, 0) == 0
        assert mod.c26_pairs._last_backend == "python_fallback_overflow"
        assert mod.c26_pairs([1 << 70, -(1 << 70)] * 40, 0) == 1600
        assert mod.c26_pairs._last_backend == "python_fallback_overflow"
        assert mod.c26_pairs([-5, 5, -5, 5] * 20, 0) == 1600
        assert mod.c26_pairs._last_backend == "native"

        # Dedup bool / subclass / surrogate / embedded NUL
        assert mod.dedup_i([True, 1, False, 0]) == [True, False]
        assert mod.dedup_i._last_backend == "python_fallback_semantics"
        assert mod.dedup_i([SubInt(5), 5, SubInt(6)]) == [5, 6]
        assert mod.dedup_s([SubStr("a"), "a"]) == ["a"]
        assert mod.dedup_s(["a", "\ud800", "a"]) == ["a", "\ud800"]
        got_u = mod.dedup_s(["x\x001", "x\x002", "x\x001", "é", "😀", "é"])
        assert got_u == ["x\x001", "x\x002", "é", "😀"]
        assert mod.dedup_s._last_backend == "native"

        # Phase D eager producer exception before short-circuit any()
        with pytest.raises(ZeroDivisionError):
            mod.any_div_exc([1, 0])

        # Sound direct_restricted: escaped loop target z must remain Python-only
        assert mod.escaped_plus_inline([2, 3, 4]) == (4 + 9 + 16 + 4)
        assert mod.escaped_plus_inline._last_backend == "python_fallback"
    finally:
        sys.modules.pop("a63_audit_mod", None)
