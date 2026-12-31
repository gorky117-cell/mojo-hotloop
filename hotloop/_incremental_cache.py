# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Dependency-local function-level incremental shard compiler for Mojo Hotloop (Alpha.66 Phase D).

Partitions multi-function Python modules into per-@hotloop-function compile shards inside
`<parent>/__mojocache__/inc_shards/`, keying each shard by:
  - normalized AST dump of the target function
  - transitive AST dumps of referenced same-module helpers/constants
  - content hashes of local imported helper modules (where resolvable on disk)
  - Mojo compiler flags, Python ABI, Mojo version/toolchain fingerprint, runtime config hash

Only changed functions and their transitive dependents are recompiled; unchanged shards are
reused verbatim with atomic manifest writes and strict cache verification.
"""

from __future__ import annotations

import ast
import fcntl
import hashlib
import resource
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ._native_cache import (
    BUILD_FLAGS,
    _json_hash,
    build_context,
    build_environment,
    file_hash,
    verify_cache_directory,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".hl_inc_", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _is_hotloop_fn(node: ast.AST) -> bool:
    if not isinstance(node, ast.FunctionDef):
        return False
    for dec in node.decorator_list:
        tgt = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(tgt, ast.Name) and tgt.id == "hotloop":
            return True
        if isinstance(tgt, ast.Attribute) and tgt.attr == "hotloop":
            return True
    return False


def _strip_hotloop_decorators(fn: ast.FunctionDef) -> ast.FunctionDef:
    cp = ast.parse(ast.unparse(fn)).body[0]
    assert isinstance(cp, ast.FunctionDef)
    cp.decorator_list = [
        d for d in cp.decorator_list
        if not (
            (isinstance(d, ast.Name) and d.id == "hotloop")
            or (isinstance(d, ast.Attribute) and d.attr == "hotloop")
            or (isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id == "hotloop")
            or (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == "hotloop")
        )
    ]
    return cp


def _resolve_local_import_hashes(tree: ast.Module, base_dir: Path) -> Dict[str, str]:
    """Hash local sibling `.py` modules imported by `tree` (invalidates on dependency edits)."""
    out: Dict[str, str] = {}
    for node in ast.walk(tree):
        mods: List[str] = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module]
        for m in mods:
            cand = base_dir / (m.replace(".", "/") + ".py")
            if cand.is_file():
                try:
                    out[m] = file_hash(cand)
                except OSError:
                    pass
    return out


def compute_function_dep_hashes(source: str, base_dir: Path) -> Tuple[List[str], Dict[str, str], Dict[str, Any]]:
    """Compute exact content-addressed dependency keys for every @hotloop function in `source`."""
    tree = ast.parse(source)
    funcs: Dict[str, ast.FunctionDef] = {}
    consts: Dict[str, ast.stmt] = {}
    hotloop_names: List[str] = []
    imports_src: List[str] = []

    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef):
            funcs[stmt.name] = stmt
            if _is_hotloop_fn(stmt):
                hotloop_names.append(stmt.name)
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            imports_src.append(ast.unparse(stmt))
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            t = stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 else (stmt.target if isinstance(stmt, ast.AnnAssign) else None)
            if isinstance(t, ast.Name):
                consts[t.id] = stmt

    local_imports = _resolve_local_import_hashes(tree, base_dir)
    shard_keys: Dict[str, str] = {}
    meta: Dict[str, Any] = {}

    for hname in hotloop_names:
        visited_fns: Set[str] = set()
        visited_consts: Set[str] = set()
        stack = [hname]
        while stack:
            cur = stack.pop()
            if cur in visited_fns or cur not in funcs:
                continue
            visited_fns.add(cur)
            fnode = funcs[cur]
            for nd in ast.walk(fnode):
                if isinstance(nd, ast.Name):
                    if nd.id in funcs and nd.id != cur and nd.id not in visited_fns:
                        stack.append(nd.id)
                    elif nd.id in consts and nd.id not in visited_consts:
                        visited_consts.add(nd.id)
        helper_names = sorted(visited_fns - {hname})
        dep_payload = {
            "fn": hname,
            "fn_ast": ast.dump(_strip_hotloop_decorators(funcs[hname]), include_attributes=False),
            "helpers": {hn: ast.dump(funcs[hn], include_attributes=False) for hn in helper_names},
            "consts": {cn: ast.dump(consts[cn], include_attributes=False) for cn in sorted(visited_consts)},
            "imports": sorted(imports_src),
            "local_imports": local_imports,
        }
        shard_keys[hname] = _json_hash(dep_payload)
        meta[hname] = {
            "helpers": helper_names,
            "consts": sorted(visited_consts),
            "local_imports": sorted(local_imports.keys()),
            "shard_source": "\n\n".join(
                imports_src
                + [ast.unparse(consts[cn]) for cn in sorted(visited_consts)]
                + [ast.unparse(funcs[hn]) for hn in helper_names]
                + [ast.unparse(funcs[hname])]
            ) + "\n",
        }
    return hotloop_names, shard_keys, meta


def _runtime_config_hash(env: dict) -> str:
    keys = (
        "HOTLOOP_NO_AVX2",
        "HOTLOOP_NO_PRECOMPILE",
        "HOTLOOP_NO_FAST_DISPATCH",
        "HOTLOOP_EXTRA_MOJO_FLAGS",
    )
    return _json_hash({k: env.get(k, "") for k in keys})


def build_incremental(file_path: str, backend: Any = None, *, flags_override: Optional[Tuple[str, ...]] = None, auto_precompile: bool = True) -> Dict[str, Any]:
    """Incrementally build per-function native shards for `file_path` and report exact reuse/rebuild stats."""
    t0 = time.perf_counter()
    source_path = Path(file_path).absolute()
    source = source_path.read_text(encoding="utf-8")
    if backend is None:
        from .backends.mojo import MojoBackend
        backend = MojoBackend()
    if not backend.mojo_bin:
        return {"success": False, "message": "Mojo compiler not found", "artifact": None, "rebuilt": [], "reused": []}

    env = build_environment()
    if flags_override is not None:
        env["HOTLOOP_EXTRA_MOJO_FLAGS"] = " ".join(flags_override)
    ctx = build_context(backend.mojo_bin, env)
    rt_cfg = _runtime_config_hash(env)
    flags_eff = tuple(BUILD_FLAGS) + (tuple(flags_override) if flags_override else ())

    hotloop_names, dep_keys, meta = compute_function_dep_hashes(source, source_path.parent)
    cache_dir = source_path.parent / "__mojocache__" / "inc_shards"
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    verify_cache_directory(source_path.parent / "__mojocache__")

    idx_path = cache_dir / f"{source_path.stem}.inc_manifest.json"
    lock_path = cache_dir / f".{source_path.stem}.lock"
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    corrupt_recovered = False
    try:
        prev_shards: Dict[str, Any] = {}
        prev_env: Dict[str, Any] = {}
        if idx_path.is_file():
            try:
                old_m = json.loads(idx_path.read_text(encoding="utf-8"))
                if isinstance(old_m, dict) and isinstance(old_m.get("shards"), dict):
                    prev_shards = old_m.get("shards", {})
                    prev_env = old_m.get("env", {}) if isinstance(old_m.get("env"), dict) else {}
                else:
                    corrupt_recovered = True
            except (OSError, ValueError):
                prev_shards = {}
                corrupt_recovered = True


        cur_env_sig = {
            "compiler_version": ctx.get("compiler_version"),
            "toolchain_fingerprint": ctx.get("toolchain_fingerprint"),
            "host_abi": ctx.get("host_abi"),
            "flags": list(flags_eff),
            "runtime_cfg": rt_cfg,
        }
        global_invalidated: List[str] = []
        if prev_env:
            for k, v in cur_env_sig.items():
                if prev_env.get(k) != v:
                    global_invalidated.append(k)

        rebuilt: List[str] = []
        reused: List[str] = []
        reasons: Dict[str, str] = {}
        shards_out: Dict[str, Any] = {}
        total_mojo_bytes = 0
        total_so_bytes = 0

        from .ast_transpiler import ASTTranspileError, transpile_python_to_mojo

        _mojoc_prep_ms = 0.0
        _transpile_ms_total = 0.0
        _no_pre = os.environ.get("HOTLOOP_NO_PRECOMPILE", "").strip().lower() in ("1", "true", "yes")
        _pre_checked = False
        for hname in hotloop_names:
            full_key = _json_hash({"dep_key": dep_keys[hname], "env": cur_env_sig})
            shard_dir = cache_dir / f"{hname}_{full_key[:16]}"
            so_path = shard_dir / f"hl_inc_{hname}.so"
            mojo_path = shard_dir / f"hl_inc_{hname}.mojo"
            prev_rec = prev_shards.get(hname)

            if (
                not global_invalidated
                and isinstance(prev_rec, dict)
                and prev_rec.get("full_key") == full_key
                and so_path.is_file()
                and file_hash(so_path) == prev_rec.get("so_sha256")
            ):
                reused.append(hname)
                reasons[hname] = "cache_hit"
                shards_out[hname] = prev_rec
                total_mojo_bytes += int(prev_rec.get("mojo_bytes", 0))
                total_so_bytes += int(prev_rec.get("so_bytes", 0))
                continue

            if global_invalidated:
                reasons[hname] = "env_changed:" + ",".join(global_invalidated)
            elif prev_rec is None:
                reasons[hname] = "first_build"
            elif prev_rec.get("full_key") != full_key:
                reasons[hname] = "dep_or_source_changed"
            else:
                reasons[hname] = "missing_or_corrupt_binary"

            shard_src = meta[hname]["shard_source"]
            _t_tr0 = time.perf_counter()
            try:
                mojo_src = transpile_python_to_mojo(shard_src, f"hl_inc_{hname}")
            except ASTTranspileError as exc:
                shards_out[hname] = {"full_key": full_key, "status": "fallback", "reason": str(exc)}
                reasons[hname] = f"transpile_fallback:{exc}"
                continue

            _transpile_ms_total += (time.perf_counter() - _t_tr0) * 1000.0
            mojo_bytes = mojo_src.encode("utf-8")
            shard_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            _atomic_write_bytes(mojo_path, mojo_bytes)
            tmp_so = shard_dir / f".hl_inc_{hname}.tmp.so"
            tmp_so.unlink(missing_ok=True)
            if (
                not _pre_checked
                and auto_precompile
                and not _no_pre
                and flags_override is None
                and len(hotloop_names) >= 2
                and hasattr(backend, "ensure_runtime_mojoc")
            ):
                _pre_checked = True
                try:
                    _tp0 = time.perf_counter()
                    backend.ensure_runtime_mojoc(env=env, context=ctx)
                    _mojoc_prep_ms = round((time.perf_counter() - _tp0) * 1000.0, 2)
                except Exception:
                    pass
            t_mj0 = time.perf_counter()
            used_mj = False
            if flags_override is None and hasattr(backend, "_try_compile_with_mojoc"):
                try:
                    used_mj = bool(backend._try_compile_with_mojoc(shard_dir, f"hl_inc_{hname}", mojo_bytes, tmp_so, env, ctx))
                except Exception:
                    used_mj = False
            if not used_mj:
                ok, diag = backend.compile_mojo(str(mojo_path), str(tmp_so), env=env)
            else:
                ok, diag = True, ""
            mojo_ms_shard = round((time.perf_counter() - t_mj0) * 1000.0, 2)
            if not ok or not tmp_so.is_file():
                tmp_so.unlink(missing_ok=True)
                return {
                    "success": False,
                    "message": f"Incremental shard '{hname}' failed: {diag}",
                    "artifact": None,
                    "rebuilt": rebuilt,
                    "reused": reused,
                    "reasons": reasons,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
            os.replace(tmp_so, so_path)
            (shard_dir / f"hl_inc_{hname}_rt.mojo").unlink(missing_ok=True)
            so_bytes = so_path.stat().st_size
            rec = {
                "full_key": full_key,
                "dep_key": dep_keys[hname],
                "status": "native",
                "so_path": str(so_path),
                "so_sha256": file_hash(so_path),
                "mojo_bytes": len(mojo_bytes),
                "so_bytes": so_bytes,
                "used_mojoc": used_mj,
                "mojo_build_ms": mojo_ms_shard,
                "helpers": meta[hname]["helpers"],
                "local_imports": meta[hname]["local_imports"],
            }
            shards_out[hname] = rec
            rebuilt.append(hname)
            total_mojo_bytes += len(mojo_bytes)
            total_so_bytes += so_bytes

        manifest_data = {
            "schema": 1,
            "source_path": str(source_path),
            "env": cur_env_sig,
            "shards": shards_out,
        }
        _atomic_write_bytes(idx_path, (json.dumps(manifest_data, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)
    return {
        "success": True,
        "message": f"Incremental build OK: rebuilt={len(rebuilt)} reused={len(reused)} elapsed={elapsed_ms}ms",
        "artifact": str(idx_path),
        "manifest_path": str(idx_path),
        "rebuilt": rebuilt,
        "reused": reused,
        "reasons": reasons,
        "global_invalidated": global_invalidated,
        "mojo_bytes": total_mojo_bytes,
        "so_bytes": total_so_bytes,
        "elapsed_ms": elapsed_ms,
        "corrupt_recovered": corrupt_recovered,
        "mojoc_prep_ms": _mojoc_prep_ms,
        "transpile_ms_total": round(_transpile_ms_total, 2),
        "used_mojoc_shards": [k for k, v in shards_out.items() if isinstance(v, dict) and v.get("used_mojoc")],
        "mojo_build_ms_total": round(sum(float(shards_out[k].get("mojo_build_ms", 0.0)) for k in rebuilt if isinstance(shards_out.get(k), dict)), 2),
        "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "shards": shards_out,
    }
