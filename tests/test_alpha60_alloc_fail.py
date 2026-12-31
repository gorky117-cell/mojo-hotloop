"""Deterministic allocation-failure injection tests (Alpha.60 Phase F).

Uses CPython's official PyMem_SetAllocator(PYMEM_DOMAIN_OBJ) hook compiled into a
tiny helper extension in tmp_path to deterministically fail the K-th PyObject_Malloc
allocation >= min_size inside native Hotloop execution (e.g., hl_new_utf8_str_direct
-> PyUnicode_New in examples/pii_scrubber), verifying clean MemoryError propagation,
zero crash, allocator restoration, and full native recovery on subsequent calls.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

EXT_C = r"""
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stddef.h>

static PyMemAllocatorEx g_orig;
static int g_installed = 0;
static int g_armed = 0;
static int g_countdown = -1;
static size_t g_min_size = 0;
static long g_alloc_count = 0;
static long g_fail_count = 0;

static void *hl_hook_malloc(void *ctx, size_t size) {
    (void)ctx;
    if (g_armed && size >= g_min_size) {
        g_alloc_count++;
        if (g_countdown == 0) {
            g_countdown = -1;
            g_fail_count++;
            return NULL;
        }
        if (g_countdown > 0) {
            g_countdown--;
        }
    }
    return g_orig.malloc(g_orig.ctx, size);
}

static void *hl_hook_calloc(void *ctx, size_t nelem, size_t elsize) {
    (void)ctx;
    size_t size = (elsize != 0 && nelem > (size_t)-1 / elsize) ? (size_t)-1 : nelem * elsize;
    if (g_armed && size >= g_min_size) {
        g_alloc_count++;
        if (g_countdown == 0) {
            g_countdown = -1;
            g_fail_count++;
            return NULL;
        }
        if (g_countdown > 0) {
            g_countdown--;
        }
    }
    return g_orig.calloc(g_orig.ctx, nelem, elsize);
}

static void *hl_hook_realloc(void *ctx, void *ptr, size_t new_size) {
    (void)ctx;
    if (g_armed && new_size >= g_min_size) {
        g_alloc_count++;
        if (g_countdown == 0) {
            g_countdown = -1;
            g_fail_count++;
            return NULL;
        }
        if (g_countdown > 0) {
            g_countdown--;
        }
    }
    return g_orig.realloc(g_orig.ctx, ptr, new_size);
}

static void hl_hook_free(void *ctx, void *ptr) {
    (void)ctx;
    g_orig.free(g_orig.ctx, ptr);
}

static PyObject *py_install(PyObject *self, PyObject *args) {
    (void)self; (void)args;
    if (!g_installed) {
        PyMem_GetAllocator(PYMEM_DOMAIN_OBJ, &g_orig);
        PyMemAllocatorEx hook = {NULL, hl_hook_malloc, hl_hook_calloc, hl_hook_realloc, hl_hook_free};
        PyMem_SetAllocator(PYMEM_DOMAIN_OBJ, &hook);
        g_installed = 1;
    }
    Py_RETURN_NONE;
}

static PyObject *py_uninstall(PyObject *self, PyObject *args) {
    (void)self; (void)args;
    if (g_installed) {
        PyMem_SetAllocator(PYMEM_DOMAIN_OBJ, &g_orig);
        g_installed = 0;
    }
    g_armed = 0;
    Py_RETURN_NONE;
}

static PyObject *py_arm(PyObject *self, PyObject *args) {
    int cd;
    unsigned long long min_sz;
    if (!PyArg_ParseTuple(args, "iK", &cd, &min_sz)) return NULL;
    g_countdown = cd;
    g_min_size = (size_t)min_sz;
    g_alloc_count = 0;
    g_fail_count = 0;
    g_armed = 1;
    Py_RETURN_NONE;
}

static PyObject *py_disarm(PyObject *self, PyObject *args) {
    (void)self; (void)args;
    g_armed = 0;
    g_countdown = -1;
    return Py_BuildValue("(ll)", g_alloc_count, g_fail_count);
}

static PyMethodDef methods[] = {
    {"install", py_install, METH_NOARGS, NULL},
    {"uninstall", py_uninstall, METH_NOARGS, NULL},
    {"arm", py_arm, METH_VARARGS, NULL},
    {"disarm", py_disarm, METH_NOARGS, NULL},
    {NULL, NULL, 0, NULL}
};
static struct PyModuleDef moddef = {PyModuleDef_HEAD_INIT, "hl_af_hook", NULL, -1, methods};
PyMODINIT_FUNC PyInit_hl_af_hook(void) { return PyModule_Create(&moddef); }
"""

DRIVER_PY = r"""
import gc, os, sys
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, os.path.join(sys.argv[1], "pii_pkg"))
sys.path.insert(0, sys.argv[2])
import hl_af_hook, pii_af, af_mod

hl_af_hook.install()
try:
    txt = ("hello नमस्ते 🚀 4111-1111-1111-1111 " * 60)
    exp_u8 = pii_af.scrub_pii.__wrapped__(txt)
    assert pii_af.scrub_pii(txt) == exp_u8
    assert pii_af.scrub_pii._last_backend == "native"

    tbl = {f"key_{i:03d}": float(i) * 0.25 for i in range(64)}
    keys = [f"key_{i % 64:03d}" for i in range(256)]
    exp_sf = af_mod.af_dict_sf_sum._original(tbl, keys)
    assert af_mod.af_dict_sf_sum(tbl, keys) == exp_sf
    assert af_mod.af_dict_sf_sum._last_backend == "native"

    # Measure PyObject_Malloc counts >= 512B on scrub_pii (hits PyUnicode_New in hl_new_utf8_str_direct)
    hl_af_hook.arm(-1, 512)
    r0 = pii_af.scrub_pii(txt)
    n_allocs, _ = hl_af_hook.disarm()
    assert r0 == exp_u8
    assert n_allocs >= 1, f"expected >=1 PyObject_Malloc >= 512B in scrub_pii, got {n_allocs}"

    # Deterministically fail each allocation index; verify MemoryError, zero crash, and native recovery!
    saw_memerr = False
    for k in range(n_allocs):
        gc.collect()
        hl_af_hook.arm(k, 512)
        try:
            r = pii_af.scrub_pii(txt)
            cnt, fails = hl_af_hook.disarm()
            if fails > 0:
                assert r == exp_u8
        except MemoryError:
            cnt, fails = hl_af_hook.disarm()
            assert fails == 1
            saw_memerr = True
        finally:
            hl_af_hook.disarm()
        rec = pii_af.scrub_pii(txt)
        assert rec == exp_u8, f"k={k}: failed recovery"
        assert pii_af.scrub_pii._last_backend == "native"
    assert saw_memerr, f"expected MemoryError on injected PyObject_Malloc failure (n_allocs={n_allocs})"

    # Also test short ASCII path (hl_new_ascii_str -> PyUnicode_New <= 512B)
    txt_s = "hello 4111-1111-1111-1111 world!"
    exp_s = pii_af.scrub_pii.__wrapped__(txt_s)
    hl_af_hook.arm(-1, 16)
    pii_af.scrub_pii(txt_s)
    n_s, _ = hl_af_hook.disarm()
    assert n_s >= 1
    saw_s_err = False
    for k in range(n_s):
        hl_af_hook.arm(k, 16)
        try:
            r = pii_af.scrub_pii(txt_s)
            _, fails = hl_af_hook.disarm()
            if fails > 0:
                assert r == exp_s
        except MemoryError:
            _, fails = hl_af_hook.disarm()
            assert fails == 1
            saw_s_err = True
        finally:
            hl_af_hook.disarm()
        assert pii_af.scrub_pii(txt_s) == exp_s
        assert pii_af.scrub_pii._last_backend == "native"
    assert saw_s_err, f"expected MemoryError on short ASCII alloc fail (n_s={n_s})"

    # Non-snapshot borrowed dict fallback path allocates PyUnicode key via PyObject_Malloc
    tbl_s = {f"k{i}": float(i) for i in range(16)}
    keys_s = [f"k{i % 16}" for i in range(16)]  # M/N=1 < 2 -> borrowed C-API path
    exp_ds = af_mod.af_dict_sf_sum._original(tbl_s, keys_s)
    hl_af_hook.arm(-1, 16)
    assert af_mod.af_dict_sf_sum(tbl_s, keys_s) == exp_ds
    n_d, _ = hl_af_hook.disarm()
    if n_d >= 1:
        hl_af_hook.arm(0, 16)
        try:
            r = af_mod.af_dict_sf_sum(tbl_s, keys_s)
            _, fails = hl_af_hook.disarm()
            if fails > 0:
                assert r == exp_ds
        except MemoryError:
            _, fails = hl_af_hook.disarm()
            assert fails == 1
        finally:
            hl_af_hook.disarm()
        assert af_mod.af_dict_sf_sum(tbl_s, keys_s) == exp_ds

    # Verify refcount stability across repeated failed + recovered calls
    rc_before = sys.getrefcount(txt)
    for _ in range(5):
        hl_af_hook.arm(0, 512)
        try:
            pii_af.scrub_pii(txt)
        except MemoryError:
            pass
        finally:
            hl_af_hook.disarm()
        assert pii_af.scrub_pii(txt) == exp_u8
    rc_after = sys.getrefcount(txt)
    assert rc_after == rc_before, f"refcount drift: {rc_before} -> {rc_after}"

    print(f"ALL_DETERMINISTIC_ALLOC_FAIL_TESTS_PASSED n_u8={n_allocs} n_ascii={n_s} n_dict_borrowed={n_d}")
finally:
    hl_af_hook.uninstall()
"""

TARGET_PY = r"""
from hotloop import hotloop

@hotloop(force_native=True)
def af_dict_sf_sum(table: dict[str, float], keys: list[str]) -> float:
    acc: float = 0.0
    for k in keys:
        acc += table[k]
    return acc
"""


def test_alpha60_deterministic_alloc_fail_injection(tmp_path: Path) -> None:
    py_inc = sysconfig.get_path("include")
    ext_c = tmp_path / "hl_af_hook.c"
    ext_so = tmp_path / "hl_af_hook.so"
    ext_c.write_text(EXT_C, encoding="utf-8")
    subprocess.check_call(
        ["gcc", "-O2", "-shared", "-fPIC", f"-I{py_inc}", str(ext_c), "-o", str(ext_so)]
    )

    repo_root = str(Path(__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": repo_root,
        "PATH": os.path.dirname(sys.executable) + ":" + os.environ.get("PATH", ""),
    }

    mod_py = tmp_path / "af_mod.py"
    mod_py.write_text(TARGET_PY, encoding="utf-8")
    subprocess.check_call(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_py), "--no-verify"],
        cwd=str(tmp_path),
        env=env,
    )

    pii_dir = tmp_path / "pii_pkg"
    pii_dir.mkdir()
    shutil.copy2(Path(repo_root) / "examples" / "pii_scrubber" / "original.py", pii_dir / "pii_af.py")
    subprocess.check_call(
        [sys.executable, "-m", "hotloop.cli", "build", str(pii_dir / "pii_af.py"), "--no-verify"],
        cwd=str(pii_dir),
        env=env,
    )

    drv = tmp_path / "driver.py"
    drv.write_text(DRIVER_PY, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(drv), str(tmp_path), repo_root],
        env=env,
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "ALL_DETERMINISTIC_ALLOC_FAIL_TESTS_PASSED" in proc.stdout
