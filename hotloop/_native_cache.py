# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Shared identity and validation for locally built native artifacts."""

from functools import cache, lru_cache
import os
import stat
import sys

CACHE_SCHEMA = 4
BUILD_FLAGS = ("build", "-O3", "--fp-mode", "contract=off", "--emit", "shared-lib")
_BUILD_ENV = frozenset({
    "CC", "CXX", "LD", "CFLAGS", "CPPFLAGS", "LDFLAGS", "CPATH",
    "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "LIBRARY_PATH", "LD_LIBRARY_PATH",
    "LD_PRELOAD", "SDKROOT",
})


def _get_package_dir():
    from pathlib import Path
    return Path(__file__).resolve().parent


def verify_cache_directory(directory):
    """Reject symlinks and directories under another user's write control."""
    uid = os.geteuid()
    for path in (directory, *directory.parents):
        entry = path.lstat()
        if not stat.S_ISDIR(entry.st_mode) or entry.st_uid not in (0, uid):
            raise ValueError("Untrusted native cache directory")
        if entry.st_mode & 0o022:
            # A root-owned sticky ancestor such as /tmp protects the owned child.
            if path == directory or entry.st_uid != 0 or not entry.st_mode & stat.S_ISVTX:
                raise ValueError("Writable shared native cache directory")


def verify_cache_file(path):
    entry = path.lstat()
    if (not stat.S_ISREG(entry.st_mode) or entry.st_uid not in (0, os.geteuid())
            or entry.st_mode & 0o022):
        raise ValueError("Untrusted native cache file")


def file_stamp(path):
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def file_hash(path):
    import hashlib
    try:
        with open(path, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None


def _json_hash(value):
    import hashlib
    import json
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@cache
def implementation_revision():
    # Installed wheels and editable checkouts use the same bytes. The imported
    # implementation is fixed for the lifetime of a Python process.
    pkg = _get_package_dir()
    return _json_hash({
        path.relative_to(pkg).as_posix(): file_hash(path)
        for pattern in ("*.py", "*.c")
        for path in sorted(pkg.rglob(pattern))
    })


@cache
def host_abi():
    import platform
    import struct
    import sysconfig
    cpu = {}
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as stream:
            for line in stream:
                if not line.strip() and cpu:
                    break
                name, _, value = line.partition(":")
                if name.strip() in {"vendor_id", "cpu family", "model", "stepping", "flags"}:
                    cpu[name.strip()] = value.strip()
    except OSError:
        pass
    return _json_hash([
        sys.platform, platform.machine(), sys.byteorder, struct.calcsize("P"),
        sys.implementation.cache_tag, sysconfig.get_config_var("SOABI"),
        sysconfig.get_config_var("Py_DEBUG"), sysconfig.get_config_var("Py_TRACE_REFS"),
        sysconfig.get_config_var("Py_GIL_DISABLED"), hasattr(sys, "gettotalrefcount"),
        sys.flags.optimize, platform.libc_ver(), cpu,
    ])


def build_environment():
    from pathlib import Path
    env = os.environ.copy()
    venv = Path(sys.executable).absolute().parent.parent
    if (venv / "pyvenv.cfg").is_file():
        env["VIRTUAL_ENV"] = str(venv)
    if "PYTHONEXECUTABLE" in env:
        env["PYTHONEXECUTABLE"] = sys.executable
    return env


def find_mojo():
    from pathlib import Path
    import shutil
    env_bin = os.environ.get("MOJO_BIN", "").strip()
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return str(Path(env_bin).absolute())
    venv_mojo = Path(sys.executable).absolute().with_name("mojo")
    if os.path.isfile(venv_mojo) and os.access(venv_mojo, os.X_OK):
        return str(venv_mojo)
    which_mojo = shutil.which("mojo")
    if which_mojo and os.path.isfile(which_mojo) and os.access(which_mojo, os.X_OK):
        return str(Path(which_mojo).absolute())
    home_mojo = Path.home() / ".modular/bin/mojo"
    if os.path.isfile(home_mojo) and os.access(home_mojo, os.X_OK):
        return str(home_mojo.absolute())
    return None


def _sdk_files(root):
    lib = root / "lib"
    return {
        root / "bin/mojo", root / "bin/lld",
        lib / "libKGENCompilerRTShared.so", lib / "mojo/std.mojoc",
    }


def _toolchain_files(launcher, env):
    from pathlib import Path
    # Support the SDK executable and its wheel launcher. Other executables are
    # fingerprinted themselves together with explicitly selected SDK assets.
    path = Path(launcher)
    real_path = path.resolve()
    files = {real_path}
    for root in {path.parent.parent, real_path.parent.parent}:
        files.update(file for file in _sdk_files(root) if file.is_file())
        for site in root.glob("lib/python*/site-packages"):
            files.update(file for file in _sdk_files(site / "modular") if file.is_file())
            files.update(
                file for file in (site / "mojo").glob("*.py") if file.is_file()
            )
            for distribution in ("mojo", "mojo_compiler", "mojo_runtime"):
                files.update(site.glob(f"{distribution}-*.dist-info/METADATA"))
    for key in ("MODULAR_MAX_PACKAGE_ROOT", "MODULAR_MOJO_MAX_PACKAGE_ROOT", "MODULAR_HOME"):
        if location := env.get(key):
            files.update(file for file in _sdk_files(Path(location)) if file.is_file())
    for key in ("MODULAR_MOJO_MAX_DRIVER_PATH", "MODULAR_MOJO_MAX_LLD_PATH"):
        if location := env.get(key):
            files.add(Path(location))
    for location in env.get("MODULAR_MOJO_MAX_IMPORT_PATH", "").split(os.pathsep):
        if location:
            files.update(Path(location).glob("*.mojoc"))
    return sorted({str(file.resolve()) for file in files})


def _tc_cache_path():
    from pathlib import Path
    if os.environ.get("HOTLOOP_NO_TC_CACHE", "").strip().lower() in ("1", "true", "yes"):
        return None
    override = os.environ.get("HOTLOOP_TC_CACHE_PATH", "").strip()
    if override:
        return Path(override).expanduser().absolute()
    return Path.home() / ".cache" / "mojo-hotloop" / "toolchain_stamps_v1.json"


def _load_tc_cache():
    import json
    cache_file = _tc_cache_path()
    if cache_file is None:
        return None, {"schema": 1, "files": {}, "versions": {}}
    try:
        root = cache_file.parent
        if not root.exists():
            return cache_file, {"schema": 1, "files": {}, "versions": {}}
        verify_cache_directory(root)
        if not cache_file.exists():
            return cache_file, {"schema": 1, "files": {}, "versions": {}}
        verify_cache_file(cache_file)
        st = cache_file.lstat()
        if st.st_uid != os.geteuid() or (st.st_mode & 0o077):
            return None, {"schema": 1, "files": {}, "versions": {}}
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("schema") != 1
            or not isinstance(data.get("files"), dict)
            or not isinstance(data.get("versions"), dict)
        ):
            return cache_file, {"schema": 1, "files": {}, "versions": {}}
        return cache_file, data
    except (OSError, ValueError, TypeError):
        return None, {"schema": 1, "files": {}, "versions": {}}


def _save_tc_cache(cache_file, data):
    import json
    import tempfile
    if cache_file is None:
        return
    try:
        root = cache_file.parent
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        verify_cache_directory(root)
        if root.lstat().st_uid == os.geteuid() and (root.lstat().st_mode & 0o077):
            os.chmod(root, 0o700)
        # Bound cache size deterministically
        if len(data["files"]) > 512:
            data["files"] = dict(list(data["files"].items())[-256:])
        if len(data["versions"]) > 64:
            data["versions"] = dict(list(data["versions"].items())[-32:])
        payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        fd, tmp = tempfile.mkstemp(dir=root, prefix=".tc-stamps-")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
            os.replace(tmp, cache_file)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
    except (OSError, ValueError, TypeError):
        pass


def _strict_file_stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_mode, st.st_uid]


@lru_cache(maxsize=256)
def _stamped_hash(path, stamp):
    digest = file_hash(path) if stamp is not None else None
    return digest if file_stamp(path) == stamp else None


def toolchain_fingerprint(launcher, env):
    import time
    files = _toolchain_files(launcher, env)
    cache_file, cache_data = _load_tc_cache()
    cached_files = cache_data["files"]
    now_ns = time.time_ns()
    dirty = False
    contents = {}
    for path in files:
        s_stamp = _strict_file_stamp(path)
        if s_stamp is None:
            raise ValueError("Could not verify the selected Mojo toolchain files")
        # Racy-timestamp guard: never trust cached digest for files touched in the last 2s.
        racy = (now_ns - max(s_stamp[3], s_stamp[4])) < 2_000_000_000
        entry = cached_files.get(path) if (cache_file is not None and not racy) else None
        if (
            isinstance(entry, dict)
            and entry.get("stamp") == s_stamp
            and isinstance(entry.get("sha256"), str)
            and len(entry["sha256"]) == 64
        ):
            digest = entry["sha256"]
        else:
            digest = _stamped_hash(path, file_stamp(path))
            if digest is None:
                raise ValueError("Could not verify the selected Mojo toolchain files")
            if cache_file is not None and not racy and _strict_file_stamp(path) == s_stamp:
                cached_files[path] = {"stamp": s_stamp, "sha256": digest}
                dirty = True
        contents[path] = digest
    if dirty:
        _save_tc_cache(cache_file, cache_data)
    return _json_hash(contents)


def compilation_settings(env):
    return _json_hash([
        BUILD_FLAGS,
        {
            name: value for name, value in env.items()
            if name in _BUILD_ENV
            or (
                name != "MOJO_BIN"
                and name.startswith(("MODULAR_", "MOJO_"))
            )
        },
    ])


@lru_cache(maxsize=16)
def _version(launcher, fingerprint, settings, env):
    import subprocess
    cache_file, cache_data = _load_tc_cache()
    vkey = _json_hash([launcher, fingerprint, settings, env])
    if cache_file is not None:
        cached_v = cache_data["versions"].get(vkey)
        if isinstance(cached_v, str) and cached_v:
            return cached_v
    try:
        probe = subprocess.run(
            [launcher, "--version"], check=True, capture_output=True, text=True,
            env=dict(env), timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    ver = probe.stdout.strip() or None
    if ver and cache_file is not None:
        cache_data["versions"][vkey] = ver
        _save_tc_cache(cache_file, cache_data)
    return ver


def build_context(launcher, env):
    from pathlib import Path
    launcher = str(Path(launcher).absolute())
    settings = compilation_settings(env)
    fingerprint = toolchain_fingerprint(launcher, env)
    version = _version(
        launcher, fingerprint, settings,
        tuple(sorted((key, value) for key, value in env.items() if key != "PWD")),
    )
    if not version:
        raise ValueError("Could not identify the selected Mojo toolchain version")
    return {
        "implementation": implementation_revision(),
        "abi": host_abi(),
        "settings": settings,
        "toolchain": fingerprint,
        "launcher": launcher,
        "compiler_version": version,
    }


def build_identity(source, source_hash, module, context):
    return {
        "schema": CACHE_SCHEMA,
        "source_file": source.name,
        "source_sha256": source_hash,
        "module": module,
        "context": context,
    }


def manifest_path(directory, identity, generated):
    key = _json_hash([identity, generated])
    name = f"{identity['module']}_{identity['source_sha256']}_{key}.json"
    return directory / name


def binary_path(directory, identity, digest):
    return directory / f"{identity['module']}_{_json_hash(identity)}_{digest}.so"


def read_manifest(path):
    import json
    verify_cache_file(path)
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("Invalid native build manifest")
    return data


def checked_binary(manifest, data, identity):
    if any(data.get(key) != value for key, value in identity.items()):
        raise ValueError("Native build identity mismatch")
    digest = data.get("so_sha256")
    generated = data.get("generated_sha256")
    if not all(
        isinstance(value, str) and len(value) == 64
        and all(digit in "0123456789abcdef" for digit in value)
        for value in (digest, generated)
    ):
        raise ValueError("Invalid native build checksum")
    if manifest != manifest_path(manifest.parent, identity, generated):
        raise ValueError("Native build manifest filename mismatch")
    path = binary_path(manifest.parent, identity, digest)
    verify_cache_file(path)
    if file_hash(path) != digest:
        raise ValueError("Native binary is missing or failed SHA256 verification")
    return path
