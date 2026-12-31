"""Alpha.62 compiler, Cython-recovery, alloc-guard, ro-dict iter, empty-set, C22, and C23 verification."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pytest

import hotloop


def _build_mod(tmp_path: Path, name: str, src: str):
    p = tmp_path / f"{name}.py"
    p.write_text(src, encoding="utf-8")
    res = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + "\n" + res.stderr
    sys.path.insert(0, str(tmp_path))
    import importlib
    return importlib.import_module(name), (tmp_path / "fast.mojo").read_text(encoding="utf-8")


def test_alpha62_features_parity_markers_and_fallbacks(tmp_path: Path) -> None:
    src = """
from hotloop import hotloop
import numpy as np

@hotloop
def f_c01_flt(xs: list[float]) -> float:
    s = 0.0
    for x in xs:
        s += x * x
    return s

@hotloop
def f_c07_mrf(xs: list[int]) -> int:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop
def f_c09_sq(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def f_c19_aff(xs: list[int], lo: int) -> int:
    return sum([x * 2 + 1 for x in xs if x >= lo])

@hotloop(force_native=True)
def f_c14_nd(xs: np.ndarray) -> float:
    pos = 0
    for x in xs:
        if x > 0:
            pos += 1
    tot = 0.0
    for x in xs:
        tot += x
    return tot + pos

@hotloop(force_native=True)
def f_set_int(xs: list[int]) -> int:
    seen = set()
    c = 0
    for x in xs:
        if x not in seen:
            seen.add(x)
            c += 1
    return c

@hotloop(force_native=True)
def f_set_str(xs: list[str]) -> int:
    seen = set()
    for x in xs:
        seen.add(x)
    return len(seen)

@hotloop(force_native=True)
def f_ro_items_si(d: dict[str, int], thr: int) -> int:
    tot = 0
    for k, v in d.items():
        if v > thr:
            tot += len(k) * v
    return tot

@hotloop(force_native=True)
def f_ro_keys_ii(d: dict[int, int]) -> int:
    s = 0
    for k in d.keys():
        s += k
    return s

@hotloop(force_native=True)
def f_ro_bare_ii(d: dict[int, int]) -> int:
    s = 0
    for k in d:
        s += k
    return s

@hotloop(force_native=True)
def f_ro_vals_sf(d: dict[str, float]) -> float:
    s = 0.0
    for v in d.values():
        s += v
    return s

@hotloop(force_native=True)
def f_ro_items_if(d: dict[int, float]) -> float:
    s = 0.0
    for k, v in d.items():
        s += k * v
    return s

@hotloop(force_native=True)
def f_c22_pmin(xs: list[int]) -> int:
    tot = 0
    for i in range(1, len(xs) + 1):
        tot += min(xs[:i])
    return tot

@hotloop(force_native=True)
def f_c22_pmax(xs: list[int]) -> int:
    tot = 0
    for i in range(len(xs)):
        tot += max(xs[:i + 1])
    return tot

@hotloop(force_native=True)
def f_c22_pempty(xs: list[int]) -> int:
    tot = 0
    for i in range(0, len(xs)):
        tot += min(xs[:i])
    return tot

@hotloop(force_native=True)
def f_c23_dupi(xs: list[int]) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] == xs[j]:
                c += 1
                break
    return c

@hotloop(force_native=True)
def f_c23_dups(xs: list[str]) -> int:
    c = 0
    for i in range(len(xs)):
        for j in range(i + 1, len(xs)):
            if xs[i] == xs[j]:
                c += 1
                break
    return c

@hotloop
def f_str_rep_len(s: str, n: int) -> int:
    return len(s * n)

@hotloop
def f_list_rep_len(n: int) -> int:
    xs = [0] * n
    return len(xs)

"""
    mod, mojo = _build_mod(tmp_path, "a62_mod", src)

    # Confirm optimization & guard markers emitted
    for mk in (
        "c22_pylist_direct_scan:float_sum",
        "c22_pylist_direct_scan:int_multi_red",
        "c22_pylist_direct_scan:int_sum_sq",
        "c20_simd_wrap_sum:",
        "g1_simd_multi_red",
        "a62_inferred_empty_set:",
        "a62_ro_dict_iter:",
        "c22_prefix_extrema_o_n:",
        "c23_dup_count_o_n:",
        "f62_alloc_guard:list_repeat",
        "f62_alloc_guard:str_repeat",
        "f62_alloc_guard:dup_set",
    ):
        assert mk in mojo, f"Missing marker {mk}"

    # Verify numerical/behavioral parity & native execution
    xs_f = [float((i * 13) % 41) * 0.125 for i in range(600)]
    assert mod.f_c01_flt(xs_f) == pytest.approx(mod.f_c01_flt._original(xs_f), rel=1e-12)
    assert mod.f_c01_flt._last_backend == "native"
    assert mod.f_c01_flt([]) == 0.0

    # Non-exact type fallback on direct PyList float scan
    assert mod.f_c01_flt([1, 2.0]) == 5.0
    assert mod.f_c01_flt._last_backend != "native"

    xs_i = [(i * 19 + 7) % 103 - 51 for i in range(400)]
    assert mod.f_c07_mrf(xs_i) == mod.f_c07_mrf._original(xs_i)
    assert mod.f_c07_mrf._last_backend == "native"
    with pytest.raises(ValueError):
        mod.f_c07_mrf([])

    # Overflow + bigint + bool-in-list fallback on direct PyList int scan
    assert mod.f_c09_sq(xs_i, 0) == mod.f_c09_sq._original(xs_i, 0)
    assert mod.f_c09_sq._last_backend == "native"
    big = [10**20, 2, -3]
    assert mod.f_c09_sq(big, -10) == mod.f_c09_sq._original(big, -10)
    assert mod.f_c09_sq._last_backend != "native"
    assert mod.f_c09_sq([True, 2, 3], 0) == mod.f_c09_sq._original([True, 2, 3], 0)
    assert mod.f_c09_sq._last_backend != "native"
    # Overflow via large 64-bit ints whose squares overflow Int64
    ovf = [3_000_000_000, 3_000_000_000]
    assert mod.f_c09_sq(ovf, 0) == mod.f_c09_sq._original(ovf, 0)

    # SIMD c20 lengths around boundary (0,1,3,4,15,16,17,63,64,500)
    for n in (0, 1, 3, 4, 15, 16, 17, 63, 64, 500):
        arr = np.arange(-n, n, dtype=np.int64)
        assert mod.f_c19_aff(arr, 0) == mod.f_c19_aff._original(arr.tolist(), 0)
        assert mod.f_c19_aff._last_backend == "native"
    # INT64_MIN overflow guard in c20 SIMD
    arr_min = np.array([-(2**62), 5, 10], dtype=np.int64)
    assert mod.f_c19_aff(arr_min, -(2**63)) == mod.f_c19_aff._original(arr_min.tolist(), -(2**63))

    # Branchless f57 NaN / -0.0 / +0.0 parity
    arr_f = np.array([float("nan"), -0.0, 0.0, 1.5, -2.5, 3.0], dtype=np.float64)
    assert mod.f_c14_nd(arr_f) != mod.f_c14_nd(arr_f)  # NaN propagates
    arr_f2 = np.linspace(-25.0, 25.0, 500, dtype=np.float64)
    assert mod.f_c14_nd(arr_f2) == pytest.approx(mod.f_c14_nd._original(arr_f2.tolist()), rel=1e-12)
    assert mod.f_c14_nd._last_backend == "native"

    # Empty set inference
    assert mod.f_set_int([3, 1, 2, 1, 3, 4]) == 4
    assert mod.f_set_int._last_backend == "native"
    assert mod.f_set_str(["a", "हिंदी", "a", "", "\x00", "हिंदी"]) == 4
    assert mod.f_set_str._last_backend == "native"

    # Read-only dict iteration (ii/if/si/sf + empty + UTF-8 + lone surrogate + bigint fallback)
    assert mod.f_ro_items_si({"ab": 5, "xyz": 1, "हिंदी": 4, "k\x00": 3}, 2) == 36
    assert mod.f_ro_items_si._last_backend == "native"
    assert mod.f_ro_items_si({}, 0) == 0
    assert mod.f_ro_items_si({"\ud800": 5}, 0) == 5
    assert mod.f_ro_items_si._last_backend != "native"
    assert mod.f_ro_keys_ii({10: 1, -5: 2, 7: 3}) == 12
    assert mod.f_ro_keys_ii._last_backend == "native"
    assert mod.f_ro_keys_ii({10**25: 1}) == 10**25
    assert mod.f_ro_keys_ii._last_backend != "native"
    assert mod.f_ro_bare_ii({2: 1, 3: 4}) == 5
    assert mod.f_ro_bare_ii._last_backend == "native"
    assert mod.f_ro_vals_sf({"a": 1.5, "b": -0.25}) == pytest.approx(1.25)
    assert mod.f_ro_vals_sf._last_backend == "native"
    assert mod.f_ro_items_if({2: 1.5, 3: 2.0}) == pytest.approx(9.0)
    assert mod.f_ro_items_if._last_backend == "native"

    # C22 prefix extrema + empty ValueError parity
    assert mod.f_c22_pmin([5, 3, 4, 1, 2, 8]) == mod.f_c22_pmin._original([5, 3, 4, 1, 2, 8])
    assert mod.f_c22_pmin._last_backend == "native"
    assert mod.f_c22_pmax([1, 4, 2, 6, 3]) == mod.f_c22_pmax._original([1, 4, 2, 6, 3])
    assert mod.f_c22_pmax._last_backend == "native"
    assert mod.f_c22_pmin([]) == 0
    assert mod.f_c22_pmax([]) == 0
    with pytest.raises(ValueError):
        mod.f_c22_pempty([5, 3, 4])

    # C23 dup count across below-64 and above-64 boundaries
    for n in (0, 1, 63, 64, 200):
        di = [i % 31 for i in range(n)]
        assert mod.f_c23_dupi(di) == mod.f_c23_dupi._original(di)
        assert mod.f_c23_dupi._last_backend == "native"
        ds = [f"s{i % 19}" for i in range(n)]
        assert mod.f_c23_dups(ds) == mod.f_c23_dups._original(ds)
        assert mod.f_c23_dups._last_backend == "native"

    # Guarded str/list repeat
    assert mod.f_str_rep_len("ab", 5) == 10
    assert mod.f_str_rep_len("ab", -3) == 0
    assert mod.f_list_rep_len(12) == 12
    assert mod.f_list_rep_len(-2) == 0

    # Negative controls compile-rejected cleanly in standalone modules
    for nm_n, n_src in (
        ("neg_set_mixed", "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> int:\n    seen = set()\n    seen.add(1)\n    seen.add(True)\n    return len(seen)\n"),
        ("neg_ro_mut", "from hotloop import hotloop\n@hotloop\ndef f(d: dict[int, int]) -> int:\n    d[1] = 2\n    return len(d)\n"),
        ("neg_ro_alias", "from hotloop import hotloop\n@hotloop\ndef f(d: dict[int, int]) -> int:\n    e = d\n    return len(e)\n"),
        ("neg_set_escape", "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int]) -> int:\n    seen = set()\n    for x in xs:\n        seen.add(x)\n    other = seen\n    return len(other)\n"),
    ):
        nd = tmp_path / nm_n
        nd.mkdir()
        np_f = nd / f"{nm_n}.py"
        np_f.write_text(n_src, encoding="utf-8")
        r_neg = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(np_f), "--no-verify"], capture_output=True, text=True)
        assert r_neg.returncode != 0, f"{nm_n} unexpectedly compiled!"

    # Diagnostics visibility via hotloop.why()
    w_c09 = json.dumps(hotloop.why(mod.f_c09_sq))
    assert "pylist-direct-scan" in w_c09 or "c22_pylist_direct_scan" in w_c09 or "native" in w_c09


def test_alpha62_alloc_guards_under_rlimit_as(tmp_path: Path) -> None:
    """Verify checked 256 MiB guards with separated instrumented vs RLIMIT_AS uninstrumented isolation."""
    import hashlib
    import os
    import shutil
    import sysconfig
    import hotloop
    import hotloop._fast_dispatch as _fd

    src = """
from hotloop import hotloop

@hotloop
def mk_rep_list(n: int) -> int:
    xs = [0] * n
    return len(xs)

@hotloop
def mk_rep_str(s: str, n: int) -> int:
    return len(s * n)

@hotloop
def mk_str_lc(n: int) -> int:
    xs = ["x" for _ in range(n)]
    return len(xs)
"""
    p = tmp_path / "ag62.py"
    p.write_text(src, encoding="utf-8")
    subprocess.check_call([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"])

    def _has_asan(so_path: str) -> bool:
        r = subprocess.run(["readelf", "-d", so_path], capture_output=True, text=True, check=False)
        if r.returncode == 0:
            return any("NEEDED" in ln and ("libasan" in ln or "libubsan" in ln) for ln in r.stdout.splitlines())
        env_no_pre = {k: v for k, v in os.environ.items() if k != "LD_PRELOAD"}
        r2 = subprocess.run(["ldd", so_path], env=env_no_pre, capture_output=True, text=True, check=False)
        return "libasan" in r2.stdout or "libubsan" in r2.stdout

    fd_path = str(Path(_fd.__file__).resolve())
    fd_is_asan = _has_asan(fd_path)
    fd_c = Path(hotloop.__file__).resolve().parent / "_fast_dispatch.c"
    fd_c_sha = hashlib.sha256(fd_c.read_bytes()).hexdigest()

    # Phase 1: Instrumented (or active runtime) path WITHOUT incompatible RLIMIT_AS.
    # Verifies the 256 MiB guard fires cleanly and falls back without ASan/UBSan errors.
    drv_inst = (
        f"import resource, subprocess, sys; sys.path.insert(0, {str(tmp_path)!r}); "
        "import hotloop._fast_dispatch as fd, ag62; "
        "resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); "
        "rd = subprocess.run(['readelf', '-d', fd.__file__], capture_output=True, text=True).stdout; "
        "print('EXT1', fd.__file__, 'asan=' + str(any('NEEDED' in ln and ('libasan' in ln or 'libubsan' in ln) for ln in rd.splitlines()))); "
        "r1 = ag62.mk_rep_list(40_000_000); b1 = ag62.mk_rep_list._last_backend; "
        "r2 = ag62.mk_rep_str('a', 300_000_000); b2 = ag62.mk_rep_str._last_backend; "
        "r3 = ag62.mk_str_lc(100_000); b3 = ag62.mk_str_lc._last_backend; "
        "assert r1 == 40_000_000 and b1 == 'python_fallback_semantics', (r1, b1); "
        "assert r2 == 300_000_000 and b2 == 'python_fallback_semantics', (r2, b2); "
        "assert r3 == 100_000, (r3, b3); "
        "assert ag62.mk_rep_list(10) == 10; "
        "print('AG62_INST_OK', b1, b2, b3)\n"
    )
    r_inst = subprocess.run([sys.executable, "-c", drv_inst], capture_output=True, text=True)
    assert r_inst.returncode == 0, f"INST rc={r_inst.returncode}\nOUT={r_inst.stdout}\nERR={r_inst.stderr}"
    assert "AG62_INST_OK" in r_inst.stdout
    assert f"EXT1 {fd_path} asan={fd_is_asan}" in r_inst.stdout or f"asan={fd_is_asan}" in r_inst.stdout

    # Phase 2: Resource-limited child (RLIMIT_AS=768 MiB) using a verified equivalent uninstrumented extension.
    clean_env = {
        k: v for k, v in os.environ.items()
        if k not in ("LD_PRELOAD", "ASAN_OPTIONS", "UBSAN_OPTIONS", "LSAN_OPTIONS", "CC", "CFLAGS", "LDFLAGS")
    }
    if fd_is_asan:
        uninst_root = tmp_path / "uninst_pkg"
        uninst_hl = uninst_root / "hotloop"
        uninst_hl.mkdir(parents=True)
        src_hl = Path(hotloop.__file__).resolve().parent
        for item in src_hl.iterdir():
            if item.name.startswith("_fast_dispatch") and item.suffix == ".so":
                continue
            dst = uninst_hl / item.name
            if item.is_dir():
                shutil.copytree(item, dst)
            else:
                shutil.copy2(item, dst)
        copied_sha = hashlib.sha256((uninst_hl / "_fast_dispatch.c").read_bytes()).hexdigest()
        assert copied_sha == fd_c_sha, "copied _fast_dispatch.c SHA mismatch"
        ext_suffix = sysconfig.get_config_var("EXT_SUFFIX")
        uninst_so = uninst_hl / f"_fast_dispatch{ext_suffix}"
        py_inc = sysconfig.get_path("include")
        cc_cmd = [
            shutil.which("cc") or "gcc",
            "-shared", "-fPIC", "-O3", "-ffunction-sections", "-fdata-sections",
            f"-I{py_inc}", str(uninst_hl / "_fast_dispatch.c"),
            "-Wl,--gc-sections", "-o", str(uninst_so),
        ]
        subprocess.check_call(cc_cmd, env=clean_env)
        assert not _has_asan(str(uninst_so)), f"uninstrumented build unexpectedly linked ASan: {uninst_so}"
        expected_rlimit_so = str(uninst_so.resolve())
        existing_pp = clean_env.get("PYTHONPATH", "")
        clean_env["PYTHONPATH"] = str(uninst_root)
    else:
        expected_rlimit_so = fd_path

    _rlim_sys_path = (f"sys.path.insert(0, {str(uninst_root)!r}); " if fd_is_asan else "")
    drv_rlim = (
        f"import pathlib, resource, subprocess, sys; sys.path.insert(0, {str(tmp_path)!r}); {_rlim_sys_path}"
        "import hotloop._fast_dispatch as fd, ag62; "
        "so = str(pathlib.Path(fd.__file__).resolve()); "
        "rd = subprocess.run(['readelf', '-d', so], capture_output=True, text=True).stdout; "
        "assert not any('NEEDED' in ln and ('libasan' in ln or 'libubsan' in ln) for ln in rd.splitlines()), 'unexpected sanitizer lib in ' + so; "
        "print('EXT2', so, 'asan=False', 'src_sha=' + " + repr(fd_c_sha) + "); "
        "resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024)); "
        "resource.setrlimit(resource.RLIMIT_CORE, (0, 0)); "
        "caught = []\n"
        "for fn, args in [(ag62.mk_rep_list, (100_000_000,)), (ag62.mk_rep_str, ('a', 300_000_000)), (ag62.mk_str_lc, (20_000_000,))]:\n"
        "    try:\n"
        "        v = fn(*args)\n"
        "        caught.append(('val', v, fn._last_backend))\n"
        "    except MemoryError:\n"
        "        caught.append(('MemoryError', fn._last_backend))\n"
        "assert ag62.mk_rep_list(10) == 10\n"
        "print('AG62_RLIM_OK', caught)\n"
    )
    r_rlim = subprocess.run([sys.executable, "-c", drv_rlim], cwd=str(tmp_path), env=clean_env, capture_output=True, text=True)
    assert r_rlim.returncode == 0, f"RLIM rc={r_rlim.returncode}\nOUT={r_rlim.stdout}\nERR={r_rlim.stderr}"
    assert f"EXT2 {expected_rlimit_so} asan=False src_sha={fd_c_sha}" in r_rlim.stdout, r_rlim.stdout
    assert "AG62_RLIM_OK" in r_rlim.stdout
    assert "MemoryError" in r_rlim.stdout
