"""Alpha.38 Phase B tests: persistent toolchain stamp cache safety and CLI parallel build hardening."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hotloop import _native_cache as nc


def test_tc_stamp_cache_rejects_tamper_symlink_and_optout(tmp_path: Path, monkeypatch):
    cache_file = tmp_path / "tc_dir" / "tc_stamps_v1.json"
    monkeypatch.setenv("HOTLOOP_TC_CACHE_PATH", str(cache_file))
    monkeypatch.delenv("HOTLOOP_NO_TC_CACHE", raising=False)

    # First write produces owner-only 0600 file inside 0700 dir
    data = {"schema": 1, "files": {"/tmp/x": {"stamp": [1, 2, 3, 4, 5, 6, 7], "sha256": "a" * 64}}, "versions": {}}
    nc._save_tc_cache(cache_file, data)
    assert cache_file.is_file()
    assert (cache_file.stat().st_mode & 0o077) == 0
    assert (cache_file.parent.stat().st_mode & 0o077) == 0
    cf, loaded = nc._load_tc_cache()
    assert cf == cache_file and loaded == data

    # Corrupt JSON cleanly falls back to empty schema (and disables cache use for this call)
    cache_file.write_text("{bad json", encoding="utf-8")
    os.chmod(cache_file, 0o600)
    cf2, loaded2 = nc._load_tc_cache()
    assert cf2 is None and loaded2 == {"schema": 1, "files": {}, "versions": {}}

    # World/group-readable permissions rejected
    nc._save_tc_cache(cache_file, data)
    os.chmod(cache_file, 0o644)
    cf3, _ = nc._load_tc_cache()
    assert cf3 is None

    # Symlink rejected
    os.chmod(cache_file, 0o600)
    sym = tmp_path / "tc_dir" / "sym.json"
    sym.symlink_to(cache_file)
    monkeypatch.setenv("HOTLOOP_TC_CACHE_PATH", str(sym))
    cf4, _ = nc._load_tc_cache()
    assert cf4 is None

    # Opt-out env var disables cache
    monkeypatch.setenv("HOTLOOP_TC_CACHE_PATH", str(cache_file))
    monkeypatch.setenv("HOTLOOP_NO_TC_CACHE", "1")
    cf5, _ = nc._load_tc_cache()
    assert cf5 is None


def test_tc_stamp_cache_racy_guard_and_version_invalidation(tmp_path: Path, monkeypatch):
    cache_file = tmp_path / "tc_dir2" / "tc_stamps_v1.json"
    monkeypatch.setenv("HOTLOOP_TC_CACHE_PATH", str(cache_file))
    monkeypatch.delenv("HOTLOOP_NO_TC_CACHE", raising=False)

    fake_bin = tmp_path / "fake_mojo"
    fake_bin.write_text("#!/bin/sh\necho 'Mojo 9.9.9 (test1)'\n", encoding="utf-8")
    os.chmod(fake_bin, 0o755)
    # File is <2s old, so racy-timestamp guard must NOT persist its digest yet.
    fp1 = nc.toolchain_fingerprint(str(fake_bin), {})
    cf, data = nc._load_tc_cache()
    assert str(fake_bin.resolve()) not in data["files"]

    # Backdate mtime by 10s (note ctime stays fresh on POSIX unless mocked); verify _load_tc_cache + digest consistency
    old_t = time.time() - 10
    os.utime(fake_bin, (old_t, old_t))
    # Mutating binary content must change fingerprint even with restored mtime
    fake_bin.write_text("#!/bin/sh\necho 'Mojo 9.9.9 (test2)'\n", encoding="utf-8")
    os.chmod(fake_bin, 0o755)
    os.utime(fake_bin, (old_t, old_t))
    fp2 = nc.toolchain_fingerprint(str(fake_bin), {})
    assert fp1 != fp2


def test_cli_parallel_build_dedup_and_same_dir_serialization(tmp_path: Path):
    d1 = tmp_path / "pkg1"
    d2 = tmp_path / "pkg2"
    d1.mkdir()
    d2.mkdir()
    f1 = d1 / "a.py"
    f1b = d1 / "b.py"
    f2 = d2 / "c.py"
    src_a = "from hotloop import hotloop\n@hotloop\ndef fa(x: int) -> int:\n    return x + 1\n"
    src_b = "from hotloop import hotloop\n@hotloop\ndef fb(x: int) -> int:\n    return x + 2\n"
    src_c = "from hotloop import hotloop\n@hotloop\ndef fc(x: int) -> int:\n    return x + 3\n"
    f1.write_text(src_a, encoding="utf-8")
    f1b.write_text(src_b, encoding="utf-8")
    f2.write_text(src_c, encoding="utf-8")

    # Pass duplicate f1 + sibling f1b in same dir + f2 in another dir
    p = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", "--no-verify", "--jobs", "2", str(f1), str(f1), str(f1b), str(f2)],
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stdout + p.stderr
    assert "building 3 files across 2 dir(s)" in p.stdout
    assert (d1 / "fast.so").is_file()
    assert (d2 / "fast.so").is_file()
