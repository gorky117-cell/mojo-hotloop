"""Alpha.9 low-level ABI, subclass, shutdown, RDTSC, and staging/cache safety tests."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import sysconfig
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import hotloop._provenance as _prov
from hotloop._native_cache import verify_cache_directory, verify_cache_file
from hotloop.backends.mojo import _locked_stage_dir


ROOT = Path(__file__).resolve().parent.parent


def _build_module(mod_path: Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_path), "--no-verify"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def _load_fresh_module(mod_path: Path, name: str):
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_probe_module(tmp_path: Path, filename: str = "abi_probe_mod.py") -> Path:
    src = """from hotloop import hotloop

@hotloop
def str_len_plus_first_ord(s: str) -> int:
    if len(s) == 0:
        return 0
    return len(s) * 1000 + ord(s[0])

@hotloop(force_native=True)
def sum_str_lens(items: list[str]) -> int:
    total: int = 0
    for s in items:
        total += len(s)
    return total

@hotloop(force_native=True)
def sum_int_list(xs: list[int]) -> int:
    total: int = 0
    for x in xs:
        total += x
    return total
"""
    p = tmp_path / filename
    p.write_text(src, encoding="utf-8")
    return p


def test_c_ext_compile_rejects_gil_disabled():
    import hotloop

    inc = sysconfig.get_path("include")
    c_file = Path(hotloop.__file__).resolve().parent / "_fast_dispatch.c"
    if not c_file.is_file():
        c_file = ROOT / "hotloop" / "_fast_dispatch.c"
    assert c_file.is_file(), f"Missing _fast_dispatch.c at {c_file}"
    proc = subprocess.run(
        ["cc", "-fsyntax-only", "-DPy_GIL_DISABLED", f"-I{inc}", str(c_file)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "does not support free-threaded CPython builds" in proc.stderr


def test_immortal_interned_compact_ascii_and_unicode(tmp_path: Path):
    mod_path = _write_probe_module(tmp_path)
    _build_module(mod_path)
    mod = _load_fresh_module(mod_path, f"abi_probe_{tmp_path.name}_1")

    for s in [
        "",
        "a",
        "z",
        sys.intern("interned_key_alpha9_test"),
        "hello_ascii",
        "café",
        "नमस्ते",
        "🚀",
    ]:
        expected = 0 if not s else len(s) * 1000 + ord(s[0])
        assert mod.str_len_plus_first_ord(s) == expected
        assert mod.str_len_plus_first_ord._last_backend == "native"

    mixed = ["", "a", sys.intern("tok"), "café", "🚀"]
    assert mod.sum_str_lens(mixed) == sum(len(x) for x in mixed)
    assert mod.sum_str_lens._last_backend == "native"


def test_subclasses_rejected_to_python_fallback(tmp_path: Path):
    class S(str):
        def __len__(self) -> int:
            return 99

    class L(list):
        def __len__(self) -> int:
            return 77

    class I(int):
        pass

    mod_path = _write_probe_module(tmp_path)
    _build_module(mod_path)
    mod = _load_fresh_module(mod_path, f"abi_probe_{tmp_path.name}_2")

    assert mod.str_len_plus_first_ord("abc") == 3097
    assert mod.str_len_plus_first_ord._last_backend == "native"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res_s = mod.str_len_plus_first_ord(S("abc"))
        assert res_s == 99097
        assert mod.str_len_plus_first_ord._last_backend == "python_fallback_semantics"

        res_l = mod.sum_str_lens(L(["hi"]))
        assert res_l == 2
        assert mod.sum_str_lens._last_backend == "python_fallback_semantics"

        res_elem_s = mod.sum_str_lens([S("abc")])
        assert res_elem_s == 99
        assert "fallback" in mod.sum_str_lens._last_backend

        res_elem_i = mod.sum_int_list([1, I(2), 3])
        assert res_elem_i == 6
        assert "fallback" in mod.sum_int_list._last_backend


def test_unsupported_abi_and_gil_profiles_fallback_safely(tmp_path: Path, monkeypatch):
    mod_path = _write_probe_module(tmp_path)
    _build_module(mod_path)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")

        monkeypatch.setattr(_prov.sys, "version_info", (3, 13, 0, "final", 0))
        mod1 = _load_fresh_module(mod_path, f"abi_probe_{tmp_path.name}_313")
        assert mod1.str_len_plus_first_ord("hello") == 5104
        assert mod1.str_len_plus_first_ord._last_backend == "python_fallback_semantics"
        assert mod1.sum_int_list([10, 20, 30]) == 60
        assert mod1.sum_int_list._last_backend == "python_fallback_semantics"

        monkeypatch.undo()
        orig_get_cfg = _prov.sysconfig.get_config_var
        monkeypatch.setattr(
            _prov.sysconfig,
            "get_config_var",
            lambda k: 1 if k == "Py_GIL_DISABLED" else orig_get_cfg(k),
        )
        mod2 = _load_fresh_module(mod_path, f"abi_probe_{tmp_path.name}_nogil")
        assert mod2.str_len_plus_first_ord("hello") == 5104
        assert mod2.str_len_plus_first_ord._last_backend == "python_fallback_semantics"

        monkeypatch.undo()
        monkeypatch.setattr(_prov.sys, "_is_gil_enabled", lambda: False, raising=False)
        mod3 = _load_fresh_module(mod_path, f"abi_probe_{tmp_path.name}_gil_rt")
        assert mod3.str_len_plus_first_ord("hello") == 5104
        assert mod3.str_len_plus_first_ord._last_backend == "python_fallback_semantics"

        monkeypatch.undo()
        monkeypatch.setattr(_prov.platform, "machine", lambda: "aarch64")
        mod4 = _load_fresh_module(mod_path, f"abi_probe_{tmp_path.name}_arm64")
        assert mod4.str_len_plus_first_ord("hello") == 5104
        assert mod4.str_len_plus_first_ord._last_backend == "python_fallback_semantics"


def test_rdtsc_disabled_and_stale_invalidation(tmp_path: Path):
    mod_path = tmp_path / "tsc_probe.py"
    mod_path.write_text(
        "from hotloop import hotloop\n"
        "@hotloop(cache_check='runtime')\n"
        "def calc(n: int) -> int:\n"
        "    return n + 1\n",
        encoding="utf-8",
    )
    _build_module(mod_path)

    script = (
        f"import sys, time, warnings\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        f"import tsc_probe\n"
        f"assert tsc_probe.calc(5) == 6\n"
        f"assert tsc_probe.calc._last_backend == 'native'\n"
        f"with open({str(mod_path)!r}, 'w', encoding='utf-8') as f:\n"
        f"    f.write('from hotloop import hotloop\\n@hotloop(cache_check=\"runtime\")\\ndef calc(n: int) -> int:\\n    return n + 2\\n')\n"
        f"time.sleep(0.05)\n"
        f"with warnings.catch_warnings():\n"
        f"    warnings.simplefilter('ignore')\n"
        f"    r = tsc_probe.calc(5)\n"
        f"assert r == 6, r\n"
        f"assert tsc_probe.calc._last_backend == 'python_fallback_stale_cache', tsc_probe.calc._last_backend\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["HOTLOOP_NO_RDTSC"] = "1"
    proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_interpreter_shutdown_with_malloc_debug(tmp_path: Path):
    mod_path = _write_probe_module(tmp_path, "shutdown_mod.py")
    _build_module(mod_path)

    script = (
        f"import sys, warnings\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        f"import shutdown_mod\n"
        f"class S(str): pass\n"
        f"for v in ['', 'a', 'hello', 'café', '🚀']:\n"
        f"    _ = shutdown_mod.str_len_plus_first_ord(v)\n"
        f"_ = shutdown_mod.sum_int_list([1, 2, 3, 4])\n"
        f"with warnings.catch_warnings():\n"
        f"    warnings.simplefilter('ignore')\n"
        f"    _ = shutdown_mod.str_len_plus_first_ord(S('xyz'))\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONMALLOC"] = "debug"
    proc = subprocess.run(
        [sys.executable, "-X", "dev", "-c", script],
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_stage_dir_hardlink_symlink_fifo_corrupt_cache(tmp_path: Path):
    # 1. Corrupt cache manifest and binary in __mojocache__ (isolated dirs before dlopen)
    for idx, mode in enumerate(["bad_so", "bad_manifest", "symlink_so"]):
        mod_dir = tmp_path / f"corrupt_{mode}"
        mod_dir.mkdir()
        mod_path = _write_probe_module(mod_dir, f"cache_tgt_{idx}.py")
        _build_module(mod_path)

        cache_dir = mod_dir / "__mojocache__"
        verify_cache_directory(cache_dir)
        manifest_path, = cache_dir.glob("*.json")
        so_path, = cache_dir.glob("*.so")
        verify_cache_file(so_path)

        if mode == "bad_so":
            so_path.unlink()
            so_path.write_bytes(b"not-an-elf-binary")
        elif mode == "bad_manifest":
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["so_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        else:
            so_backup = mod_dir / "backup.so"
            shutil.copy2(so_path, so_backup)
            so_path.unlink()
            os.symlink(so_backup, so_path)
            with pytest.raises(ValueError, match="Untrusted native cache file"):
                verify_cache_file(so_path)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            mod = _load_fresh_module(mod_path, f"cache_{mode}_{tmp_path.name}")
            assert mod.str_len_plus_first_ord("hi") == 2104
            assert "fallback" in mod.str_len_plus_first_ord._last_backend

    # 2. Adversarial symlink / hardlink / FIFO at staging dir & lock inside __mojocache__
    adv_cache_root = tmp_path / "adv_cache"
    adv_cache_root.mkdir(mode=0o700)

    canary = tmp_path / "canary_do_not_touch.txt"
    canary.write_text("CANARY_INTACT", encoding="utf-8")

    # Pre-placed symlink at .stage_fast must be rejected without touching canary
    stage_link = adv_cache_root / ".stage_fast"
    os.symlink(canary, stage_link)
    with pytest.raises((OSError, ValueError)):
        with _locked_stage_dir(adv_cache_root, "fast"):
            pass
    assert canary.read_text(encoding="utf-8") == "CANARY_INTACT"
    stage_link.unlink()

    # Pre-placed symlink lock file must be rejected without touching canary
    lock_file = adv_cache_root / ".fast.stage.lock"
    lock_file.unlink(missing_ok=True)
    os.symlink(canary, lock_file)
    with pytest.raises((OSError, ValueError)):
        with _locked_stage_dir(adv_cache_root, "fast"):
            pass
    assert canary.read_text(encoding="utf-8") == "CANARY_INTACT"
    lock_file.unlink()

    if hasattr(os, "mkfifo"):
        fifo_path = adv_cache_root / ".fast.stage.lock"
        fifo_path.unlink(missing_ok=True)
        os.mkfifo(fifo_path)
        assert stat.S_ISFIFO(os.lstat(fifo_path).st_mode)
        with pytest.raises((OSError, ValueError)):
            with _locked_stage_dir(adv_cache_root, "fast"):
                pass
        fifo_path.unlink()

        stage_fifo = adv_cache_root / ".stage_fast"
        if stage_fifo.exists() or stage_fifo.is_symlink():
            shutil.rmtree(stage_fifo) if stage_fifo.is_dir() else stage_fifo.unlink()
        os.mkfifo(stage_fifo)
        assert stat.S_ISFIFO(os.lstat(stage_fifo).st_mode)
        with pytest.raises((OSError, ValueError)):
            with _locked_stage_dir(adv_cache_root, "fast"):
                pass
        stage_fifo.unlink()

    # Pre-placed hardlink inside .stage_fast must be safely unlinked during real build without altering canary2
    adv_dir = tmp_path / "adv_build"
    adv_dir.mkdir()
    adv_mod = _write_probe_module(adv_dir, "adv_mod.py")
    adv_mod_cache = adv_dir / "__mojocache__"
    adv_mod_cache.mkdir(mode=0o700)
    canary2 = tmp_path / "canary_hardlink.txt"
    canary2.write_text("CANARY2_INTACT", encoding="utf-8")
    real_stage = adv_mod_cache / ".stage_fast"
    real_stage.mkdir(mode=0o700)
    os.link(canary2, real_stage / "fast.mojo")
    _build_module(adv_mod)
    assert canary2.read_text(encoding="utf-8") == "CANARY2_INTACT"
    mod_adv = _load_fresh_module(adv_mod, f"adv_mod_{tmp_path.name}")
    assert mod_adv.str_len_plus_first_ord("ok") == 2111
    assert mod_adv.str_len_plus_first_ord._last_backend == "native"

    # 3. Concurrent builds of the same module must succeed cleanly under flock
    conc_dir = tmp_path / "conc_case"
    conc_dir.mkdir()
    conc_mod = _write_probe_module(conc_dir, "conc_mod.py")
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(_build_module, conc_mod) for _ in range(3)]
        for fut in futures:
            fut.result()
    mod_conc = _load_fresh_module(conc_mod, f"conc_mod_{tmp_path.name}")
    assert mod_conc.str_len_plus_first_ord("ok") == 2111
    assert mod_conc.str_len_plus_first_ord._last_backend == "native"
