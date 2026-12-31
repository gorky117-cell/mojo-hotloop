# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from typing import Optional, Tuple

from .base import BaseBackend
from ..ast_transpiler import (
    ASTTranspileError,
    build_hotloop_rt_source,
    prepare_mojoc_module,
    transpile_python_to_mojo,
)
from .._native_cache import (
    BUILD_FLAGS, _json_hash, binary_path, build_context, build_environment, build_identity,
    checked_binary, verify_cache_directory, verify_cache_file, file_hash, find_mojo, manifest_path, read_manifest,
)

TRANSPILER_VERSION = "0.3.0-ast"


def _atomic_publish(target: Path, data: bytes) -> None:
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=".hotloop-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def _locked_stage_dir(cache_dir: Path, mod_name: str):
    """Yield a deterministic, flock-guarded staging directory for Mojo builds."""
    verify_cache_directory(cache_dir)
    lock_path = cache_dir / f".{mod_name}.stage.lock"
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        lock_st = os.fstat(lock_fd)
        uid = os.geteuid()
        if not stat.S_ISREG(lock_st.st_mode) or lock_st.st_uid != uid or lock_st.st_nlink != 1:
            raise ValueError("Untrusted native build stage lock file")
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        stage_dir = cache_dir / f".stage_{mod_name}"
        stage_dir.mkdir(mode=0o700, exist_ok=True)
        verify_cache_directory(stage_dir)
        stage_st = stage_dir.lstat()
        if stage_st.st_uid != uid:
            raise ValueError("Untrusted native build stage directory owner")
        if stage_st.st_mode & 0o077:
            os.chmod(stage_dir, 0o700)

        def _clean_stage():
            for entry in stage_dir.iterdir():
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink(missing_ok=True)

        _clean_stage()
        try:
            yield stage_dir
        finally:
            _clean_stage()
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


class MojoBackend(BaseBackend):
    def __init__(self, mojo_bin: Optional[str] = None):
        self.mojo_bin = (shutil.which(mojo_bin) or mojo_bin) if mojo_bin else find_mojo()

    def _get_subprocess_env(self) -> dict:
        return build_environment()

    def get_compiler_version(self) -> str:
        if self.mojo_bin:
            try:
                return build_context(self.mojo_bin, self._get_subprocess_env())["compiler_version"]
            except (OSError, ValueError):
                pass
        return "mojo unknown"

    def compile_mojo(self, mojo_path: str, so_path: str, *, env=None) -> Tuple[bool, str]:
        if not self.mojo_bin:
            return False, "Mojo compiler not found"
        cmd = [self.mojo_bin, *BUILD_FLAGS, mojo_path, "-o", so_path]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, env=env if env is not None else self._get_subprocess_env())
        except OSError as exc:
            return False, f"Failed to execute '{self.mojo_bin}': {exc}"
        return proc.returncode == 0, proc.stdout if proc.returncode == 0 else proc.stderr

    def _runtime_cache_root(self) -> Path:
        override = os.environ.get("HOTLOOP_RUNTIME_CACHE_DIR", "").strip()
        if override:
            return Path(override).expanduser().absolute()
        return Path.home() / ".cache" / "mojo-hotloop" / "rt_mojoc"

    def _runtime_cache_context(self, env: dict, context: dict, rt_source_sha256: str) -> dict:
        return {
            **context,
            "schema": 1,
            "rt_source_sha256": rt_source_sha256,
            "build_flags": list(BUILD_FLAGS),
        }

    def ensure_runtime_mojoc(
        self,
        env: Optional[dict] = None,
        context: Optional[dict] = None,
    ) -> Path:
        if not self.mojo_bin:
            raise ValueError("Mojo compiler not found")
        use_env = env if env is not None else self._get_subprocess_env()
        use_ctx = context if context is not None else build_context(self.mojo_bin, use_env)
        rt_source = build_hotloop_rt_source().encode("utf-8")
        rt_sha = hashlib.sha256(rt_source).hexdigest()
        rt_ctx = self._runtime_cache_context(use_env, use_ctx, rt_sha)
        cache_key = _json_hash(rt_ctx)

        rt_root = self._runtime_cache_root()
        rt_root.mkdir(parents=True, mode=0o700, exist_ok=True)
        verify_cache_directory(rt_root)
        lock_path = rt_root / f".{cache_key}.lock"
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | nofollow, 0o600)
        try:
            os.chmod(lock_path, 0o600)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            pkg_root = rt_root / cache_key
            manifest_file = pkg_root / "manifest.json"
            mojoc_file = pkg_root / "hotloop_rt.mojoc"
            if pkg_root.exists():
                try:
                    verify_cache_directory(pkg_root)
                    verify_cache_file(manifest_file)
                    verify_cache_file(mojoc_file)
                    mdata = json.loads(manifest_file.read_text(encoding="utf-8"))
                    expected_sha = mdata.get("mojoc_sha256") if isinstance(mdata, dict) else None
                    valid_hex = (
                        isinstance(expected_sha, str)
                        and len(expected_sha) == 64
                        and all(ch in "0123456789abcdef" for ch in expected_sha)
                    )
                    if (
                        isinstance(mdata, dict)
                        and mdata.get("cache_key") == cache_key
                        and mdata.get("context") == rt_ctx
                        and valid_hex
                        and mojoc_file.stat().st_size > 0
                        and file_hash(mojoc_file) == expected_sha
                    ):
                        return pkg_root
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    pass

            pkg_root.mkdir(mode=0o700, exist_ok=True)
            verify_cache_directory(pkg_root)
            with tempfile.TemporaryDirectory(dir=rt_root, prefix=f".{cache_key}-") as stage:
                stage_path = Path(stage)
                pkg_dir = stage_path / "hotloop_rt"
                pkg_dir.mkdir(mode=0o700)
                (pkg_dir / "__init__.mojo").write_bytes(rt_source)
                tmp_mojoc = stage_path / "hotloop_rt.mojoc"
                proc = subprocess.run(
                    [self.mojo_bin, "precompile", str(pkg_dir), "-o", str(tmp_mojoc)],
                    capture_output=True,
                    text=True,
                    env=use_env,
                )
                if proc.returncode != 0 or not tmp_mojoc.is_file():
                    raise ValueError(f"Mojo precompile failed: {proc.stderr.strip()}")
                mojoc_bytes = tmp_mojoc.read_bytes()
                if not mojoc_bytes:
                    raise ValueError("Mojo precompile produced an empty package")
                mojoc_sha = hashlib.sha256(mojoc_bytes).hexdigest()
                m_bytes = (
                    json.dumps(
                        {"cache_key": cache_key, "context": rt_ctx, "mojoc_sha256": mojoc_sha},
                        indent=2,
                        sort_keys=True,
                    ).encode("utf-8")
                    + b"\n"
                )
                _atomic_publish(mojoc_file, mojoc_bytes)
                _atomic_publish(manifest_file, m_bytes)
                verify_cache_file(mojoc_file)
                verify_cache_file(manifest_file)
                return pkg_root
        finally:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)

    def _try_compile_with_mojoc(
        self,
        work_dir: Path,
        mod_name: str,
        mojo_code: bytes,
        built: Path,
        env: dict,
        context: dict,
    ) -> bool:
        self.last_build_telemetry = {"used_mojoc": False, "mojoc_prep_ms": 0.0, "mojo_compile_ms": 0.0, "auto_precompiled": False}
        if os.environ.get("HOTLOOP_NO_PRECOMPILE", "").strip().lower() in ("1", "true", "yes"):
            return False
        _want_pre = os.environ.get("HOTLOOP_PRECOMPILE", "").strip().lower() in ("1", "true", "yes")
        if getattr(self.compile_mojo, "__func__", None) is not MojoBackend.compile_mojo:
            return False
        code_str = mojo_code.decode("utf-8")
        prepared = prepare_mojoc_module(code_str)
        if prepared is None:
            return False
        thin_src, _ = prepared
        try:
            import time as _t_mj
            _rt_root = self._runtime_cache_root()
            _rt_src_sha = hashlib.sha256(build_hotloop_rt_source().encode("utf-8")).hexdigest()
            _rt_key = _json_hash(self._runtime_cache_context(env, context, _rt_src_sha))
            _manifest_present = (_rt_root / _rt_key / "manifest.json").is_file()
            # Alpha.68 Phase D: auto-prepare hotloop_rt.mojoc on substantial multi-function builds
            # (never during `import hotloop`), while preserving HOTLOOP_NO_PRECOMPILE=1 opt-out.
            _auto_multi = (
                not _manifest_present
                and os.environ.get("HOTLOOP_NO_AUTO_PRECOMPILE", "").strip().lower() not in ("1", "true", "yes")
                and (len(mojo_code) >= 80000 or code_str.count("\ndef _fc_") >= 4)
            )
            if not _want_pre and not _manifest_present and not _auto_multi:
                return False
            _t0_p = _t_mj.perf_counter()
            rt_dir = self.ensure_runtime_mojoc(env=env, context=context)
            _prep_ms = round((_t_mj.perf_counter() - _t0_p) * 1000.0, 2) if not _manifest_present else 0.0
            thin_path = work_dir / f"{mod_name}_rt.mojo"
            thin_path.write_bytes(thin_src.encode("utf-8"))
            cmd = [self.mojo_bin, "build", "-I", str(rt_dir), *BUILD_FLAGS[1:], str(thin_path), "-o", str(built)]
            _t0_c = _t_mj.perf_counter()
            proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
            _comp_ms = round((_t_mj.perf_counter() - _t0_c) * 1000.0, 2)
            if proc.returncode == 0 and built.is_file() and built.read_bytes().startswith(b"\x7fELF"):
                self.last_build_telemetry = {
                    "used_mojoc": True,
                    "mojoc_prep_ms": _prep_ms,
                    "mojo_compile_ms": _comp_ms,
                    "auto_precompiled": bool(_auto_multi),
                }
                return True
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        if built.exists():
            try:
                built.unlink()
            except OSError:
                pass
        return False

    def build_ast(self, file_path: str, mod_name: str = "fast") -> Tuple[bool, str, Optional[str]]:
        source_path = Path(file_path).absolute()
        if not mod_name.isascii() or not mod_name.isidentifier():
            return False, "Native module name must be an ASCII identifier", None
        try:
            source = source_path.read_bytes()
            mojo_code = transpile_python_to_mojo(source.decode("utf-8"), mod_name).encode("utf-8")
        except ASTTranspileError as exc:
            return False, f"AST Transpiler rejected code: {exc}", None
        except (OSError, SyntaxError, UnicodeError) as exc:
            return False, f"AST Parsing error: {exc}", None

        # Keep generated source available for diagnostics even on Mojo failures.
        try:
            verify_cache_directory(source_path.parent)
            _atomic_publish(source_path.with_name(f"{mod_name}.mojo"), mojo_code)
            if not self.mojo_bin:
                return False, "Mojo compiler not found", None
            return self._build_verified(source_path, source, mod_name, mojo_code)
        except (OSError, ValueError) as exc:
            return False, f"Native build failed: {exc}", None

    def _build_verified(self, source_path, source, mod_name, mojo_code):
        env = self._get_subprocess_env()
        context = build_context(self.mojo_bin, env)
        source_hash = hashlib.sha256(source).hexdigest()
        identity = build_identity(source_path, source_hash, mod_name, context)
        generated_hash = hashlib.sha256(mojo_code).hexdigest()
        cache_dir = source_path.parent / "__mojocache__"
        cache_dir.mkdir(mode=0o700, exist_ok=True)
        verify_cache_directory(cache_dir)
        manifest = manifest_path(cache_dir, identity, generated_hash)

        try:
            data = read_manifest(manifest)
            cached = checked_binary(manifest, data, identity)
        except (OSError, ValueError):
            cached = None

        cache_hit = cached is not None
        if not cache_hit:
            with _locked_stage_dir(cache_dir, mod_name) as work_dir:
                generated = work_dir / f"{mod_name}.mojo"
                gen_fd = os.open(str(generated), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                try:
                    gen_st = os.fstat(gen_fd)
                    if not stat.S_ISREG(gen_st.st_mode) or gen_st.st_nlink != 1:
                        raise ValueError("Untrusted staged Mojo source file")
                    with os.fdopen(gen_fd, "wb", closefd=False) as gen_stream:
                        gen_stream.write(mojo_code)
                finally:
                    os.close(gen_fd)
                built = work_dir / f"{mod_name}.so"
                used_mojoc = self._try_compile_with_mojoc(work_dir, mod_name, mojo_code, built, env, context)
                if not used_mojoc:
                    ok, diagnostic = self.compile_mojo(str(generated), str(built), env=env)
                    if not ok:
                        # Expose the stable generated filename in compiler diagnostics.
                        return False, f"Mojo compilation failed:\n{diagnostic.replace(str(generated), str(source_path.with_name(generated.name)))}", None
                if build_context(self.mojo_bin, self._get_subprocess_env()) != context:
                    return False, "Mojo toolchain or build settings changed during compilation", None
                built_st = built.lstat()
                if not stat.S_ISREG(built_st.st_mode) or built_st.st_uid != os.geteuid() or built_st.st_nlink != 1:
                    return False, "Untrusted staged native binary", None
                binary = built.read_bytes()
            if not binary.startswith(b"\x7fELF"):
                return False, "Mojo did not produce an ELF shared library", None
            data = {
                **identity,
                "compiler_version": context["compiler_version"],
                "transpiler_version": TRANSPILER_VERSION,
                "generated_sha256": generated_hash,
                "so_sha256": hashlib.sha256(binary).hexdigest(),
            }
            cached = binary_path(cache_dir, identity, data["so_sha256"])
        else:
            binary = cached.read_bytes()
            if hashlib.sha256(binary).hexdigest() != data["so_sha256"]:
                return False, "Cached native binary changed during build", None

        if file_hash(source_path) != source_hash:
            return False, "Python source changed during native compilation; build again", None

        metadata = json.dumps(data, indent=2, sort_keys=True).encode() + b"\n"
        if not cache_hit:
            if file_hash(cached) != data["so_sha256"]:
                _atomic_publish(cached, binary)
            _atomic_publish(manifest, metadata)

        # Preserve the public build artifact. Runtime dispatch reads only the
        # verified immutable cache entry, so concurrent alias updates are safe.
        so_path = source_path.with_name(f"{mod_name}.so")
        _atomic_publish(so_path, binary)
        _atomic_publish(source_path.with_name(f"{mod_name}.hotloop_manifest.json"), metadata)
        message = "Reused verified AST build" if cache_hit else "Successfully transpiled and built"
        note = next((line[2:] for line in mojo_code.decode().splitlines()
                     if line.startswith("# Python-only entries:") and line.split(":", 1)[1].strip()), "")
        return True, f"{message} {so_path} via AST engine. {note}".rstrip(), str(so_path)

    def build(self, file_path: str, engine: str = "ast") -> Tuple[bool, str, Optional[str]]:
        if engine in ("ast", "auto"):
            ok, msg, so_path = self.build_ast(file_path)
            return ok, f"[Engine: AST] {msg}", so_path
        if engine == "gemini":
            return False, "The 'gemini' engine is not supported; mojo-hotloop compiles strictly offline using engine='ast'.", None
        return False, f"Unknown engine '{engine}'. Choose 'ast'.", None
