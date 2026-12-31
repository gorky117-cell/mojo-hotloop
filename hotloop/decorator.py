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

from __future__ import annotations

import functools
import math as _math_mod
import os
import sys
import _thread
import time
import types
import warnings

ast = None  # lazy-loaded on first @hotloop use

if False:
    import array
    import ast
    from pathlib import Path
    from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import _buffer as _buffer_mod
from ._native_cache import (
    build_context, build_environment, build_identity, checked_binary,
    file_hash as _compute_file_hash, file_stamp, verify_cache_directory, find_mojo, read_manifest,
)

try:
    from . import _fast_dispatch as _fast_dispatch_mod
except ImportError:
    _fast_dispatch_mod = None

class HotloopError(Exception):
    """Base exception for all hotloop runtime errors."""
    pass

class HotloopNativeExecutionError(HotloopError):
    """Raised when native execution fails or is unavailable in strict mode."""
    pass

class HotloopFallbackWarning(UserWarning):
    """Warning issued when execution falls back to the original Python implementation."""
    pass

_STATE_LOCK = _thread.allocate_lock()

# Global cache of loaded native modules keyed by canonical absolute .so path
_LOADED_MODULES: Dict[Tuple[str, str], types.ModuleType] = {}
_PINNED_MODULE_FDS: list[int] = []

# Set of (function_qualname, reason_key) to prevent warning spam
_WARNED_FALLBACKS: Set[Tuple[str, str]] = set()

# Cache of dispatch qualification decisions keyed by (function_qualname, tuple(arg_types))
_DISPATCH_QUALIFIER_CACHE: Dict[Tuple[str, Tuple[type, ...]], Tuple[str, str]] = {}


def _warn_once(warn_key: Tuple[str, str], message: str) -> None:
    with _STATE_LOCK:
        if warn_key in _WARNED_FALLBACKS:
            return
        _WARNED_FALLBACKS.add(warn_key)
    warnings.warn(message, HotloopFallbackWarning, stacklevel=3)


def _load_native_module(so_path: str, export_symbol: str, digest: str):
    """Pin the verified inode through dlopen; never resolve its filename a second time."""
    key = (so_path, digest)
    with _STATE_LOCK:
        if key in _LOADED_MODULES:
            return _LOADED_MODULES[key], None
        try:
            fd = os.open(so_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as binary:
                if binary.read(4) != b"\x7fELF":
                    return None, "Native artifact is not ELF"
                binary.seek(0)
                import hashlib
                if hashlib.file_digest(binary, "sha256").hexdigest() != digest:
                    return None, "Native artifact changed before import"
                # Keep a distinct descriptor path alive for each resident extension.
                # CPython and the dynamic linker can cache an extension by this path.
                pinned = os.dup(binary.fileno())
            import importlib.machinery
            import importlib.util
            name = f"_hotloop_mod_{len(_LOADED_MODULES)}.{export_symbol}"
            path = f"/proc/self/fd/{pinned}"
            original_env = {k: os.environ.get(k) for k in ("PYTHONEXECUTABLE", "PYTHONPATH", "MOJO_PYTHON_LIBRARY")}
            try:
                loader = importlib.machinery.ExtensionFileLoader(name, path)
                spec = importlib.util.spec_from_loader(name, loader)
                mod = importlib.util.module_from_spec(spec)
                loader.exec_module(mod)
                _LOADED_MODULES[key] = mod
                _PINNED_MODULE_FDS.append(pinned)
                return mod, None
            finally:
                if key not in _LOADED_MODULES:
                    os.close(pinned)
                for k, value in original_env.items():
                    if value is None:
                        os.environ.pop(k, None)
                        # Mojo can set libc environ without updating os.environ.
                        os.unsetenv(k)
                    else:
                        os.environ[k] = value
        except Exception as exc:
            return None, f"Dynamic load error ({type(exc).__name__}): {exc}"


def _is_binary_stale(so_path: str, mod_file: str, current_hash: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Use the adjacent export manifest for stale-source diagnostics."""
    from pathlib import Path
    path = Path(so_path).with_suffix(".hotloop_manifest.json")
    try:
        data = read_manifest(path)
    except (OSError, ValueError):
        return False, None
    if data.get("source_sha256") != current_hash or data.get("source_file") != os.path.basename(mod_file):
        return True, f"Source SHA256 mismatch (source modified after '{os.path.basename(so_path)}' was built)"
    return False, None


def _find_and_load_native_fn(fn: Callable):
    """Load a validated immutable artifact for the defining Python source."""
    fn_name = fn.__name__
    module = sys.modules.get(fn.__module__)
    mod_file = getattr(module, "__file__", None)
    if not mod_file:
        return None, None, f"Cannot determine defining source file for function '{fn_name}'", None, None, None

    src_abs = os.path.abspath(mod_file)
    src_dir = os.path.dirname(src_abs)
    src_name = os.path.basename(src_abs)
    src_stem = os.path.splitext(src_name)[0]
    source_stamp = file_stamp(src_abs)
    source_hash = _compute_file_hash(src_abs)
    stems = tuple(dict.fromkeys((src_stem, f"{src_stem}_mojo", "fast")))
    cache_dir_str = os.path.join(src_dir, "__mojocache__")
    has_cache_dir = os.path.exists(cache_dir_str) or os.path.islink(cache_dir_str)
    has_alias = any(os.path.isfile(os.path.join(src_dir, f"{stem}.so")) for stem in stems)
    if not has_cache_dir and not has_alias:
        return None, None, f"No native binary found for {src_name}", mod_file, source_hash, source_stamp

    from pathlib import Path
    source = Path(src_abs)
    cache_dir = Path(cache_dir_str)
    if cache_dir.exists() or cache_dir.is_symlink():
        try:
            verify_cache_directory(cache_dir)
        except (OSError, ValueError) as exc:
            return None, None, str(exc), mod_file, source_hash, source_stamp
    errors = []
    stale = []
    contexts = {}
    selected = find_mojo() if cache_dir.is_dir() else None
    env = build_environment()
    for stem in stems:
        for manifest in sorted(cache_dir.glob(f"{stem}_{source_hash}_*.json")):
            try:
                data = read_manifest(manifest)
                recorded = data.get("context")
                if not isinstance(recorded, dict):
                    raise ValueError("Invalid native build context")
                if not selected:
                    raise ValueError("Cannot independently identify a local Mojo toolchain")
                if selected not in contexts:
                    contexts[selected] = build_context(selected, env)
                identity = build_identity(source, source_hash, stem, contexts[selected])
                if recorded != identity["context"] or data.get("schema") != identity["schema"]:
                    stale.append("Compiler revision, toolchain, runtime ABI or build settings changed")
                    continue
                binary = checked_binary(manifest, data, identity)
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
                continue

            if source_stamp != file_stamp(source):
                stale.append("Source file changed while checking the native build")
                break
            native_module, load_error = _load_native_module(str(binary), stem, data["so_sha256"])
            if native_module is not None and hasattr(native_module, fn_name):
                return getattr(native_module, fn_name), native_module, None, mod_file, source_hash, source_stamp
            errors.append(load_error or f"Native module has no qualified entry for '{fn_name}' (Python list identity, mutation or control flow may require Python)")

        alias = source.with_name(f"{stem}.so")
        if alias.is_file():
            is_stale, reason = _is_binary_stale(str(alias), mod_file, source_hash)
            if is_stale:
                stale.append(reason)
            else:
                errors.append(f"No verified cache entry for {alias.name}; rebuild with hotloop build")

    if stale:
        reason = "Stale native binary detected: " + stale[0]
    elif errors:
        reason = errors[0]
    else:
        reason = f"No native binary found for {source.name}"
    return None, None, reason, mod_file, source_hash, source_stamp


def _env_truthy(key_str: str) -> bool:
    val = os.environ.get(key_str)
    return isinstance(val, str) and val.strip().lower() in ("1", "true", "yes")


def _is_strict_active(explicit_strict: bool) -> bool:
    return explicit_strict or _env_truthy("HOTLOOP_STRICT")


def _is_force_native(explicit_force: bool, explicit_strict: bool) -> bool:
    return explicit_force or explicit_strict or _env_truthy("HOTLOOP_FORCE_NATIVE")

_SCALAR_EXACT_TYPES = frozenset((int, float, str, bool))
_ARRAY_CLS = None
_BASE_ALLOWED_TUPLE = None
_BASE_BUF_TYPES = None
_CACHED_ND_CLS = None
_CACHED_ALLOWED_TUPLE = None
_CACHED_BUF_TYPES = None
_BUILTIN_INTRINSICS = frozenset({"len", "range", "enumerate", "zip", "reversed", "ord", "chr", "abs", "min", "max", "sum", "any", "all", "int", "float", "str", "bool"})

def _get_array_cls():
    global _ARRAY_CLS
    if _ARRAY_CLS is None:
        import array as _arr_mod
        _ARRAY_CLS = _arr_mod.array
    return _ARRAY_CLS

def _get_allowed_types():
    global _BASE_ALLOWED_TUPLE, _BASE_BUF_TYPES, _CACHED_ND_CLS, _CACHED_ALLOWED_TUPLE, _CACHED_BUF_TYPES
    arr_cls = _get_array_cls()
    if _BASE_ALLOWED_TUPLE is None:
        _BASE_ALLOWED_TUPLE = (int, float, str, bool, list, arr_cls, memoryview)
        _BASE_BUF_TYPES = (arr_cls, memoryview)
        _CACHED_ALLOWED_TUPLE = _BASE_ALLOWED_TUPLE
        _CACHED_BUF_TYPES = _BASE_BUF_TYPES
    if _CACHED_ND_CLS is None and "numpy" in sys.modules:
        nd = getattr(sys.modules["numpy"], "ndarray", None)
        if nd is not None:
            _CACHED_ND_CLS = nd
            _CACHED_ALLOWED_TUPLE = (int, float, str, bool, list, arr_cls, memoryview, nd)
            _CACHED_BUF_TYPES = (arr_cls, memoryview, nd)
    return _CACHED_ALLOWED_TUPLE, _CACHED_BUF_TYPES, _CACHED_ND_CLS


def _is_valid_native_buffer(value: Any, nd_cls: Any, allow_writable_strided: bool = False) -> bool:
    t = type(value)
    if nd_cls is not None and t is nd_cls:
        dt = value.dtype
        if not (
            value.ndim == 1
            and value.flags.aligned
            and value.itemsize == 8
            and dt.isnative
            and dt.kind in ("f", "i")
        ):
            return False
        if value.flags.c_contiguous:
            return True
        if (allow_writable_strided or not value.flags.writeable) and len(value.strides) == 1:
            st = value.strides[0]
            if not (st != 0 and (st % 8) == 0 and abs(st) <= (1 << 43)):
                return False
            if value.flags.writeable and not _buffer_mod.verify_buffer_owner(value):
                return False
            return True
        return False
    if t is _get_array_cls():
        return value.itemsize == 8 and value.typecode in ("d", "l", "q")
    if t is memoryview:
        try:
            if not (
                value.ndim == 1
                and value.itemsize == 8
                and value.format in ("d", "q", "l", "@d", "@q", "@l")
            ):
                return False
            if value.c_contiguous:
                return True
            if (allow_writable_strided or value.readonly) and len(value.strides) == 1:
                st = value.strides[0]
                if not (st != 0 and (st % 8) == 0 and abs(st) <= (1 << 43)):
                    return False
                if not value.readonly and not _buffer_mod.verify_buffer_owner(value):
                    return False
                return True
            return False
        except ValueError:
            return False
    return False

_PERF_PROFILE_CACHE: Dict[Any, Tuple[bool, int, int]] = {}


_PERF_PROFILE_V2_CACHE: Dict[Any, Tuple[bool, int, int, int]] = {}


def _is_str_ann(ann: Optional[ast.expr]) -> bool:
    return (isinstance(ann, ast.Name) and ann.id == "str") or (
        isinstance(ann, ast.Constant) and ann.value == "str"
    )


def _is_fixed_scalar_ann(ann: Optional[ast.expr]) -> bool:
    return (isinstance(ann, ast.Name) and ann.id in ("int", "float", "bool", "str")) or (
        isinstance(ann, ast.Constant) and ann.value in ("int", "float", "bool", "str")
    )


def _is_coll_ann(ann: Optional[ast.expr]) -> bool:
    if isinstance(ann, ast.Name) and ann.id in ("list", "dict", "set"):
        return True
    if isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name) and ann.value.id in ("list", "dict", "set"):
        return True
    return False


def _is_str_list_ann(ann: Optional[ast.expr]) -> bool:
    return isinstance(ann, ast.Subscript) and isinstance(ann.value, ast.Name) and ann.value.id == "list" and _is_str_ann(ann.slice)


def _scalar_ann_tag(ann: Optional[ast.expr]) -> int:
    nm = ann.id if isinstance(ann, ast.Name) else (ann.value if isinstance(ann, ast.Constant) and isinstance(ann.value, str) else None)
    if nm == "int":
        return 0
    if nm == "float":
        return 1
    if nm == "bool":
        return 2
    if nm == "str":
        return 3
    return -1


_EMPTY_SENTINEL = object()


def _prove_empty_str_passthrough(fn: Callable) -> Tuple[int, int]:
    """
    Conservatively prove whether a fixed-scalar str->str function always returns
    an empty str without side effects or exceptions when str parameter k has len == 0.
    Returns (empty_str_arg_idx, scalar_tag_mask). Returns (-1, 0) if unproven.
    """
    global ast
    if ast is None:
        import ast as _ast
        ast = _ast
    import inspect
    import textwrap
    try:
        src = textwrap.dedent(inspect.getsource(fn))
        tree = ast.parse(src)
        fdef = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)), None)
    except Exception:
        return -1, 0
    if fdef is None or not _is_str_ann(fdef.returns):
        return -1, 0
    if fdef.args.vararg is not None or fdef.args.kwarg is not None:
        return -1, 0
    params = list(getattr(fdef.args, "posonlyargs", ())) + list(fdef.args.args) + list(fdef.args.kwonlyargs)
    if not params or len(params) > 16:
        return -1, 0
    tags = [_scalar_ann_tag(a.annotation) for a in params]
    if any(t < 0 for t in tags):
        return -1, 0
    str_indices = [i for i, t in enumerate(tags) if t == 3]
    if not str_indices:
        return -1, 0
    mask = 0
    for i, t in enumerate(tags):
        mask |= (t & 3) << (2 * i)

    def _eval_expr(node: ast.expr, env: Dict[str, Any]) -> Any:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, bool, str)):
                return node.value
            return _EMPTY_SENTINEL
        if isinstance(node, ast.Name):
            return env.get(node.id, _EMPTY_SENTINEL)
        if isinstance(node, ast.List) and not node.elts:
            return []
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            v = _eval_expr(node.operand, env)
            return _EMPTY_SENTINEL if v is _EMPTY_SENTINEL else (not bool(v))
        if isinstance(node, ast.BoolOp):
            is_and = isinstance(node.op, ast.And)
            for v_n in node.values:
                v = _eval_expr(v_n, env)
                if v is _EMPTY_SENTINEL:
                    return _EMPTY_SENTINEL
                if is_and and not bool(v):
                    return False
                if (not is_and) and bool(v):
                    return True
            return True if is_and else False
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
            lv = _eval_expr(node.left, env)
            rv = _eval_expr(node.comparators[0], env)
            if lv is _EMPTY_SENTINEL or rv is _EMPTY_SENTINEL:
                return _EMPTY_SENTINEL
            op = node.ops[0]
            try:
                if isinstance(op, ast.Eq): return lv == rv
                if isinstance(op, ast.NotEq): return lv != rv
                if isinstance(op, ast.Lt): return lv < rv
                if isinstance(op, ast.LtE): return lv <= rv
                if isinstance(op, ast.Gt): return lv > rv
                if isinstance(op, ast.GtE): return lv >= rv
            except Exception:
                return _EMPTY_SENTINEL
            return _EMPTY_SENTINEL
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1 and not node.keywords:
                av = _eval_expr(node.args[0], env)
                if isinstance(av, (str, list)):
                    return len(av)
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "join"
                and len(node.args) == 1
                and not node.keywords
            ):
                sv = _eval_expr(node.func.value, env)
                av = _eval_expr(node.args[0], env)
                if sv == "" and av == []:
                    return ""
            return _EMPTY_SENTINEL
        return _EMPTY_SENTINEL

    def _run_stmts(stmts: List[ast.stmt], env: Dict[str, Any]) -> Tuple[bool, Any]:
        for st in stmts:
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
                continue
            if isinstance(st, (ast.Assign, ast.AnnAssign)):
                if isinstance(st, ast.Assign):
                    if len(st.targets) != 1 or not isinstance(st.targets[0], ast.Name):
                        return False, None
                    tname = st.targets[0].id
                    val_node = st.value
                else:
                    if not isinstance(st.target, ast.Name):
                        return False, None
                    tname = st.target.id
                    if st.value is None:
                        continue
                    val_node = st.value
                val = _eval_expr(val_node, env)
                if val is _EMPTY_SENTINEL:
                    return False, None
                env[tname] = val
            elif isinstance(st, ast.If):
                tv = _eval_expr(st.test, env)
                if tv is _EMPTY_SENTINEL:
                    return False, None
                branch = st.body if bool(tv) else st.orelse
                if branch:
                    done, rv = _run_stmts(branch, env)
                    if done:
                        return True, rv
                    if rv is _EMPTY_SENTINEL:
                        return False, _EMPTY_SENTINEL
            elif isinstance(st, ast.While) and not st.orelse:
                tv = _eval_expr(st.test, env)
                if tv is _EMPTY_SENTINEL or bool(tv):
                    return False, _EMPTY_SENTINEL
            elif isinstance(st, ast.For) and not st.orelse:
                iv = _eval_expr(st.iter, env)
                if iv not in ("", []):
                    if (
                        isinstance(st.iter, ast.Call)
                        and isinstance(st.iter.func, ast.Name)
                        and st.iter.func.id == "range"
                        and len(st.iter.args) == 1
                        and not st.iter.keywords
                        and _eval_expr(st.iter.args[0], env) == 0
                    ):
                        continue
                    return False, _EMPTY_SENTINEL
            elif isinstance(st, ast.Return) and st.value is not None:
                rv = _eval_expr(st.value, env)
                return True, rv
            else:
                return False, _EMPTY_SENTINEL
        return False, None

    for k in str_indices:
        env: Dict[str, Any] = {params[k].arg: ""}
        done, rv = _run_stmts(fdef.body, env)
        if done and rv == "":
            return k, mask
    return -1, 0


def _is_coll_or_buf_ann(ann: Optional[ast.expr]) -> bool:
    if ann is None:
        return False
    if isinstance(ann, ast.Subscript):
        ann = ann.value
    if isinstance(ann, ast.Name):
        return ann.id in ("list", "List", "dict", "Dict", "set", "Set", "tuple", "Tuple", "Sequence", "ndarray", "array", "memoryview")
    if isinstance(ann, ast.Attribute):
        return ann.attr in ("ndarray", "array", "List", "Sequence")
    return False


def _prove_collection_arg_roles(fn: Callable) -> int:
    """
    Statically prove from the Python AST which parameters (bits 0..63) are
    strictly read-only AUXILIARY_LOOKUP collections/buffers rather than primary
    or co-length iteration drivers (e.g., zip(xs, ys) or range(len(p))).

    An auxiliary parameter may safely be small (len >= 1) whenever at least one
    primary non-auxiliary collection/buffer driver parameter exists, while
    empty ([]) or unknown/aliasing/zip/indexed parameters still fall back.
    """
    global ast
    if ast is None:
        import ast as _ast
        ast = _ast
    import inspect
    import textwrap

    try:
        src = textwrap.dedent(inspect.getsource(fn))
        tree = ast.parse(src)
        fdef = next((n for n in tree.body if isinstance(n, ast.FunctionDef)), None)
        if fdef is None:
            fdef = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)), None)
    except Exception:
        return 0
    if fdef is None or fdef.args.vararg is not None or fdef.args.kwarg is not None:
        return 0
    params = list(getattr(fdef.args, "posonlyargs", ())) + list(fdef.args.args) + list(fdef.args.kwonlyargs)
    if len(params) < 2:
        return 0

    limited = params[:64]
    param_names = [p.arg for p in limited]
    param_set = set(param_names)
    param_idx = {p.arg: i for i, p in enumerate(limited)}
    param_map = {p.arg: p for p in limited}

    # Pre-identify local set/dict lookup aliases (`set(p)`, `set(a) | set(b)`, `dict(zip(ks, vs))`)
    # used solely for read-only membership (`in`/`not in`) or `.get()` lookup.
    set_alias_source: Dict[str, Tuple[str, ...]] = {}
    lookup_alias_kind: Dict[str, str] = {}
    set_alias_bad: set[str] = set()
    set_alias_used: set[str] = set()

    def _extract_set_param_names(expr: ast.expr) -> Optional[List[str]]:
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "set"
            and len(expr.args) == 1
            and not expr.keywords
            and isinstance(expr.args[0], ast.Name)
            and expr.args[0].id in param_set
        ):
            return [expr.args[0].id]
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.BitOr, ast.BitAnd, ast.Sub, ast.BitXor)):
            lp = _extract_set_param_names(expr.left)
            rp = _extract_set_param_names(expr.right)
            if lp is not None and rp is not None:
                return lp + rp
        return None

    def _extract_lookup_alias(expr: ast.expr) -> Optional[Tuple[str, Tuple[str, ...]]]:
        sp = _extract_set_param_names(expr)
        if sp is not None:
            return ("set", tuple(sp))
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "dict"
            and not expr.keywords
            and len(expr.args) == 1
            and isinstance(zc := expr.args[0], ast.Call)
            and isinstance(zc.func, ast.Name)
            and zc.func.id == "zip"
            and not zc.keywords
            and len(zc.args) == 2
            and isinstance(zc.args[0], ast.Name)
            and isinstance(zc.args[1], ast.Name)
            and zc.args[0].id in param_set
            and zc.args[1].id in param_set
        ):
            return ("dict", (zc.args[0].id, zc.args[1].id))
        return None

    def _collect_set_aliases(stmts: List[ast.stmt]) -> None:
        for st in stmts:
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                tgt = st.targets[0].id
                ext = _extract_lookup_alias(st.value)
                if tgt not in param_set and ext is not None:
                    kind, pnames = ext
                    if tgt in set_alias_source:
                        set_alias_bad.add(tgt)
                    else:
                        set_alias_source[tgt] = pnames
                        lookup_alias_kind[tgt] = kind
            elif isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for child in ast.iter_child_nodes(st):
                if isinstance(child, ast.stmt):
                    _collect_set_aliases([child])

    _collect_set_aliases(fdef.body)

    accounted_loads: Dict[str, set[int]] = {p: set() for p in param_names}
    all_loads: Dict[str, set[int]] = {p: set() for p in param_names}
    disqualified: set[str] = set()
    outer_drivers: set[str] = set()
    aux_used: set[str] = set()

    def _extract_len_arg(expr: ast.expr) -> Optional[str]:
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "len"
            and len(expr.args) == 1
            and not expr.keywords
            and isinstance(expr.args[0], ast.Name)
            and expr.args[0].id in param_set
        ):
            return expr.args[0].id
        return None

    def _extract_iter_drivers(iter_expr: ast.expr) -> Tuple[List[str], bool]:
        """Returns (driver_names, is_zip_or_multi)."""
        if isinstance(iter_expr, ast.Name) and iter_expr.id in param_set:
            return [iter_expr.id], False
        if isinstance(iter_expr, ast.Call) and isinstance(iter_expr.func, ast.Name):
            fn_id = iter_expr.func.id
            if fn_id in ("enumerate", "reversed") and len(iter_expr.args) >= 1 and not iter_expr.keywords:
                a0 = iter_expr.args[0]
                if isinstance(a0, ast.Name) and a0.id in param_set:
                    return [a0.id], False
            if fn_id == "range" and not iter_expr.keywords:
                hits: List[str] = []
                for ra in iter_expr.args:
                    ln = _extract_len_arg(ra)
                    if ln is not None:
                        hits.append(ln)
                if hits:
                    return hits, len(hits) > 1
            if fn_id == "zip":
                hits_z: List[str] = []
                for za in iter_expr.args:
                    d_names, _ = _extract_iter_drivers(za)
                    hits_z.extend(d_names)
                return hits_z, True
        return [], False

    def _visit_expr(expr: ast.AST, enclosing_drivers: Tuple[str, ...]) -> None:
        if isinstance(expr, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            for n in ast.walk(expr):
                if isinstance(n, ast.Name):
                    if n.id in param_set:
                        disqualified.add(n.id)
                    if n.id in set_alias_source:
                        set_alias_bad.add(n.id)
            return

        if isinstance(expr, ast.Compare):
            _visit_expr(expr.left, enclosing_drivers)
            for op, comp in zip(expr.ops, expr.comparators):
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(comp, ast.Name):
                    if comp.id in param_set:
                        accounted_loads[comp.id].add(id(comp))
                        all_loads[comp.id].add(id(comp))
                        aux_used.add(comp.id)
                        continue
                    if comp.id in set_alias_source:
                        set_alias_used.add(comp.id)
                        continue
                _visit_expr(comp, enclosing_drivers)
            return

        if isinstance(expr, ast.Subscript):
            if (
                isinstance(expr.value, ast.Name)
                and expr.value.id in param_set
                and isinstance(expr.ctx, ast.Load)
                and isinstance(expr.slice, ast.Constant)
                and isinstance(expr.slice.value, int)
                and not isinstance(expr.slice.value, bool)
            ):
                accounted_loads[expr.value.id].add(id(expr.value))
                all_loads[expr.value.id].add(id(expr.value))
                aux_used.add(expr.value.id)
                return
            _visit_expr(expr.value, enclosing_drivers)
            _visit_expr(expr.slice, enclosing_drivers)
            return

        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not) and isinstance(expr.operand, ast.Name):
            if expr.operand.id in param_set:
                accounted_loads[expr.operand.id].add(id(expr.operand))
                all_loads[expr.operand.id].add(id(expr.operand))
                return

        if isinstance(expr, ast.Call):
            if (
                isinstance(expr.func, ast.Attribute)
                and isinstance(expr.func.value, ast.Name)
                and lookup_alias_kind.get(expr.func.value.id) == "dict"
                and expr.func.attr == "get"
                and not expr.keywords
                and 1 <= len(expr.args) <= 2
            ):
                set_alias_used.add(expr.func.value.id)
                for ca in expr.args:
                    _visit_expr(ca, enclosing_drivers)
                return
            if isinstance(expr.func, ast.Name):
                if expr.func.id == "len" and len(expr.args) == 1 and not expr.keywords and isinstance(expr.args[0], ast.Name):
                    pname = expr.args[0].id
                    if pname in param_set:
                        accounted_loads[pname].add(id(expr.args[0]))
                        all_loads[pname].add(id(expr.args[0]))
                        return
                if expr.func.id in ("min", "max", "zip", "map"):
                    for a in expr.args:
                        ln = _extract_len_arg(a)
                        if ln is not None:
                            disqualified.add(ln)
                        elif isinstance(a, ast.Name) and a.id in param_set:
                            disqualified.add(a.id)
            _visit_expr(expr.func, enclosing_drivers)
            for a in expr.args:
                _visit_expr(a, enclosing_drivers)
            for kw in expr.keywords:
                _visit_expr(kw.value, enclosing_drivers)
            return

        if isinstance(expr, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            cur_drv = enclosing_drivers
            for g in expr.generators:
                d_names, is_multi = _extract_iter_drivers(g.iter)
                if is_multi:
                    for dn in d_names:
                        disqualified.add(dn)
                elif len(d_names) == 1 and not cur_drv:
                    outer_drivers.add(d_names[0])
                elif len(d_names) == 1 and cur_drv:
                    dn = d_names[0]
                    if any(ed != dn for ed in cur_drv):
                        for nd in ast.walk(g.iter):
                            if isinstance(nd, ast.Name) and nd.id == dn:
                                accounted_loads[dn].add(id(nd))
                                all_loads[dn].add(id(nd))
                        aux_used.add(dn)
                _visit_expr(g.iter, cur_drv)
                for ifc in g.ifs:
                    _visit_expr(ifc, cur_drv + tuple(d_names))
                cur_drv = cur_drv + tuple(d_names)
            for fld_name, val in ast.iter_fields(expr):
                if fld_name != "generators":
                    if isinstance(val, ast.AST):
                        _visit_expr(val, cur_drv)
            return

        if isinstance(expr, ast.Name):
            if expr.id in param_set:
                all_loads[expr.id].add(id(expr))
                if not isinstance(expr.ctx, ast.Load):
                    disqualified.add(expr.id)
            elif expr.id in set_alias_source:
                set_alias_bad.add(expr.id)
            return

        for child in ast.iter_child_nodes(expr):
            _visit_expr(child, enclosing_drivers)

    def _visit_stmts(stmts: List[ast.stmt], enclosing_drivers: Tuple[str, ...]) -> None:
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for n in ast.walk(st):
                    if isinstance(n, ast.Name):
                        if n.id in param_set:
                            disqualified.add(n.id)
                        if n.id in set_alias_source:
                            set_alias_bad.add(n.id)
                continue
            if (
                isinstance(st, ast.Assign)
                and len(st.targets) == 1
                and isinstance(st.targets[0], ast.Name)
                and st.targets[0].id in set_alias_source
                and _extract_lookup_alias(st.value) is not None
            ):
                sname = st.targets[0].id
                if sname not in set_alias_bad:
                    for sub_n in ast.walk(st.value):
                        if isinstance(sub_n, ast.Name) and sub_n.id in param_set:
                            accounted_loads[sub_n.id].add(id(sub_n))
                            all_loads[sub_n.id].add(id(sub_n))
                    continue
            if isinstance(st, ast.For):
                d_names, is_multi = _extract_iter_drivers(st.iter)
                if is_multi:
                    for dn in d_names:
                        disqualified.add(dn)
                        if not enclosing_drivers:
                            outer_drivers.add(dn)
                elif len(d_names) == 1:
                    dn = d_names[0]
                    if not enclosing_drivers:
                        outer_drivers.add(dn)
                    elif any(ed != dn for ed in enclosing_drivers):
                        for nd in ast.walk(st.iter):
                            if isinstance(nd, ast.Name) and nd.id == dn:
                                accounted_loads[dn].add(id(nd))
                                all_loads[dn].add(id(nd))
                        aux_used.add(dn)
                _visit_expr(st.iter, enclosing_drivers)
                _visit_expr(st.target, enclosing_drivers)
                _visit_stmts(st.body, enclosing_drivers + tuple(d_names))
                _visit_stmts(st.orelse, enclosing_drivers)
                continue
            if isinstance(st, ast.While):
                for nd in ast.walk(st.test):
                    if isinstance(nd, ast.Name) and nd.id in param_set:
                        disqualified.add(nd.id)
                _visit_expr(st.test, enclosing_drivers)
                _visit_stmts(st.body, enclosing_drivers)
                _visit_stmts(st.orelse, enclosing_drivers)
                continue
            match_cls = getattr(ast, "Match", None)
            if match_cls is not None and isinstance(st, match_cls):
                for nd in ast.walk(st):
                    if isinstance(nd, ast.Name):
                        if nd.id in param_set:
                            disqualified.add(nd.id)
                        elif nd.id in set_alias_source:
                            set_alias_bad.add(nd.id)
                continue
            for _field, val in ast.iter_fields(st):
                if isinstance(val, ast.AST):
                    if isinstance(val, ast.stmt):
                        _visit_stmts([val], enclosing_drivers)
                    else:
                        _visit_expr(val, enclosing_drivers)
                elif isinstance(val, list):
                    for item in val:
                        if isinstance(item, ast.stmt):
                            _visit_stmts([item], enclosing_drivers)
                        elif isinstance(item, ast.expr):
                            _visit_expr(item, enclosing_drivers)
                        elif isinstance(item, ast.AST):
                            for sub in ast.iter_child_nodes(item):
                                if isinstance(sub, ast.stmt):
                                    _visit_stmts([sub], enclosing_drivers)
                                elif isinstance(sub, ast.AST):
                                    _visit_expr(sub, enclosing_drivers)

    _visit_stmts(fdef.body, ())

    for sname, pnames in set_alias_source.items():
        if sname in set_alias_bad:
            disqualified.update(pnames)
        elif sname in set_alias_used:
            aux_used.update(pnames)

    aux_mask = 0
    for p in param_names:
        if (
            p in aux_used
            and p not in disqualified
            and p not in outer_drivers
            and all_loads[p]
            and all_loads[p].issubset(accounted_loads[p])
        ):
            aux_mask |= (1 << param_idx[p])

    if aux_mask == 0:
        return 0

    has_primary_coll = False
    for p in outer_drivers:
        if not ((aux_mask >> param_idx[p]) & 1):
            pnode = param_map[p]
            ann = pnode.annotation
            is_str_ann = _is_str_ann(ann) if ann is not None else False
            if not is_str_ann and _is_coll_or_buf_ann(ann):
                has_primary_coll = True
                break
    return aux_mask if has_primary_coll else 0


def _compute_ro_dict_set_masks(fn: Callable) -> Tuple[int, int]:
    """Return (ro_dict_mask, ro_set_mask) bitmasks for exact read-only dict/set parameters."""
    anns = getattr(fn, "__annotations__", None)
    code = getattr(fn, "__code__", None)
    if not anns or code is None:
        return 0, 0
    names = code.co_varnames[:code.co_argcount]
    dmask = 0
    smask = 0
    import typing as _typing
    for i, nm in enumerate(names):
        if i >= 64 or nm not in anns:
            continue
        ann = anns[nm]
        if isinstance(ann, str):
            s = ann.strip()
            if s.startswith(("dict[", "Dict[", "typing.Dict[")):
                dmask |= 1 << i
            elif s.startswith(("set[", "Set[", "typing.Set[")):
                smask |= 1 << i
            continue
        org = _typing.get_origin(ann)
        if org is dict:
            dmask |= 1 << i
        elif org is set:
            smask |= 1 << i
    return dmask, smask


def _compute_perf_profile_v2(fn: Callable) -> Tuple[bool, int, int, int]:
    """
    Derive collection admission thresholds statically from the function AST:
    (returns_list_str, min_buffer_len, min_list_len, min_ret_str_len).
    Zero workload names; solely inspects loop nesting and per-element work.
    """
    code_key = getattr(fn, "__code__", None)
    if code_key is not None:
        cached = _PERF_PROFILE_V2_CACHE.get(code_key)
        if cached is not None:
            return cached
    returns_list_str = False
    try:
        ret_type = getattr(fn, "__annotations__", {}).get("return")
        if ret_type in (list[str], "list[str]"):
            returns_list_str = True
    except Exception:
        pass

    has_loop = False
    heavy_loop = False
    str_work_ops = 0
    all_fixed_scalar = False
    has_str_list_param = False
    _STR_WORK_METHODS = frozenset({
        "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines",
        "lower", "upper", "casefold", "replace", "find", "rfind",
        "index", "rindex", "startswith", "endswith", "partition",
        "rpartition", "isnumeric", "isdigit", "isalpha", "isalnum",
        "isspace", "isupper", "islower",
    })
    _STR_PARSE_BUILTINS = frozenset({"int", "float", "ord"})
    global ast
    if ast is None:
        import ast as _ast
        ast = _ast
    import inspect
    import textwrap
    try:
        src = textwrap.dedent(inspect.getsource(fn))
        tree = ast.parse(src)
        fdef = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)), None)
        if fdef is not None:
            if fdef.args.vararg is None and fdef.args.kwarg is None:
                _all_params = list(getattr(fdef.args, "posonlyargs", ())) + list(fdef.args.args) + list(fdef.args.kwonlyargs)
                all_fixed_scalar = all(_is_fixed_scalar_ann(a.annotation) for a in _all_params)
                has_str_list_param = any(_is_str_list_ann(a.annotation) for a in _all_params)
            def _walk_loop(stmts, depth):
                nonlocal has_loop, heavy_loop, str_work_ops
                for st in stmts:
                    if isinstance(st, (ast.For, ast.While)):
                        has_loop = True
                        if depth >= 1:
                            heavy_loop = True
                        _walk_loop(st.body, depth + 1)
                        _walk_loop(st.orelse, depth + 1)
                    else:
                        if depth >= 1:
                            for node in ast.walk(st):
                                if isinstance(node, ast.Call):
                                    if isinstance(node.func, ast.Name):
                                        if node.func.id in _STR_PARSE_BUILTINS:
                                            str_work_ops += 1
                                        if node.func.id not in _BUILTIN_INTRINSICS:
                                            heavy_loop = True
                                    elif isinstance(node.func, ast.Attribute):
                                        if isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
                                            heavy_loop = True
                                        elif node.func.attr in _STR_WORK_METHODS:
                                            str_work_ops += 1
                        for child_attr in ("body", "orelse", "handlers", "finalbody"):
                            sub = getattr(st, child_attr, None)
                            if isinstance(sub, list):
                                _walk_loop(sub, depth)
            _walk_loop(fdef.body, 0)
            if not has_loop:
                for node in ast.walk(fdef):
                    if isinstance(node, ast.comprehension) or (
                        isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and (
                            node.func.id in ("sum", "any", "all")
                            or (node.func.id in ("min", "max") and len(node.args) == 1 and not node.keywords)
                        )
                    ):
                        has_loop = True
                        break
        if returns_list_str:
            from . import _return_origin
            if fdef is None or _return_origin.is_slice_list_str_eligible(fdef) is None:
                min_s = -1
                if fdef is not None and has_loop:
                    all_args = list(getattr(fdef.args, "posonlyargs", ())) + list(fdef.args.args) + list(fdef.args.kwonlyargs)
                    has_str_p = any(_is_str_ann(a.annotation) for a in all_args)
                    has_coll_p = any(_is_coll_ann(a.annotation) for a in all_args)
                    if has_str_p and not has_coll_p:
                        min_s = 256
                res = (True, 1_000_000_000, 1_000_000_000, min_s)
                if code_key is not None:
                    if len(_PERF_PROFILE_V2_CACHE) > 512:
                        _PERF_PROFILE_V2_CACHE.clear()
                    _PERF_PROFILE_V2_CACHE[code_key] = res
                return res
    except Exception:
        return False, 16, 1_000_000_000, -1

    multi_op_num_loop = False
    has_explicit_loop = False
    has_sorted_call = False
    has_slice_node = False
    has_local_hash_coll = False
    has_local_dict_coll = False
    if fdef is not None:
        for _st_m in ast.walk(fdef):
            if isinstance(_st_m, (ast.For, ast.While)):
                has_explicit_loop = True
                if not heavy_loop and not has_str_list_param:
                    _bin_ops = sum(1 for _bn in ast.walk(_st_m) if isinstance(_bn, ast.BinOp))
                    _aug_mul = any(isinstance(_bn, ast.AugAssign) and not isinstance(_bn.op, (ast.Add, ast.Sub)) for _bn in ast.walk(_st_m))
                    _subs = sum(1 for _bn in ast.walk(_st_m) if isinstance(_bn, ast.Subscript))
                    if _bin_ops >= 2 or (_bin_ops >= 1 and _subs >= 2) or _aug_mul:
                        multi_op_num_loop = True
            elif isinstance(_st_m, (ast.Dict, ast.DictComp)):
                has_local_hash_coll = True
                has_local_dict_coll = True
            elif isinstance(_st_m, (ast.Set, ast.SetComp)):
                has_local_hash_coll = True
            elif isinstance(_st_m, ast.Call) and isinstance(_st_m.func, ast.Name):
                if _st_m.func.id == "sorted":
                    has_sorted_call = True
                elif _st_m.func.id == "dict":
                    has_local_hash_coll = True
                    has_local_dict_coll = True
                elif _st_m.func.id == "set":
                    has_local_hash_coll = True
            elif isinstance(_st_m, ast.Slice):
                has_slice_node = True
        if not multi_op_num_loop and not has_explicit_loop and has_loop and not has_str_list_param:
            _red_calls = sum(
                1 for _bn in ast.walk(fdef)
                if isinstance(_bn, ast.Call)
                and isinstance(_bn.func, ast.Name)
                and (
                    _bn.func.id in ("sum", "any", "all")
                    or (_bn.func.id in ("min", "max") and len(_bn.args) == 1 and not _bn.keywords)
                )
            )
            _fn_bin_ops = sum(1 for _bn in ast.walk(fdef) if isinstance(_bn, ast.BinOp))
            if _red_calls >= 2 or _fn_bin_ops >= 2:
                multi_op_num_loop = True
    if all_fixed_scalar:
        res = (False, -1, -1, -1)
    elif (heavy_loop or multi_op_num_loop) and not has_str_list_param:
        res = (False, 4, 4, -1)
    elif has_loop:
        if has_str_list_param:
            if heavy_loop or str_work_ops >= 2:
                min_lst = 16
            elif has_sorted_call:
                min_lst = 512
            elif has_local_hash_coll:
                if has_local_dict_coll:
                    min_lst = 8
                else:
                    min_lst = 2048 if str_work_ops == 0 else 32
            else:
                min_lst = 16
        elif has_slice_node and not has_explicit_loop and not multi_op_num_loop:
            min_lst = 1024
        elif has_sorted_call and not heavy_loop and not multi_op_num_loop:
            min_lst = 512
        else:
            min_lst = 8
        res = (False, 4, min_lst, -1)
    else:
        res = (False, 1_000_000_000, 1_000_000_000, -1)
    if code_key is not None:
        if len(_PERF_PROFILE_V2_CACHE) > 512:
            _PERF_PROFILE_V2_CACHE.clear()
        _PERF_PROFILE_V2_CACHE[code_key] = res
    return res



def _d64_load_helper_guards(mod_file: Optional[str], fn_name: str, fn_globals: Dict[str, Any]) -> Tuple[Tuple[str, Any], ...]:
    """Read `# hotloop:d64_helper_guard:<fn>:<h1,h2,...>` from sibling fast.mojo (once at wrap time)."""
    if not mod_file:
        return ()
    try:
        mojo_p = os.path.join(os.path.dirname(mod_file), "fast.mojo")
        if not os.path.isfile(mojo_p):
            return ()
        prefix = f"# hotloop:d64_helper_guard:{fn_name}:"
        with open(mojo_p, "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith(prefix):
                    names = [x.strip() for x in line[len(prefix):].strip().split(",") if x.strip()]
                    return tuple((nm, fn_globals.get(nm)) for nm in names)
                if line.startswith("@export"):
                    break
    except OSError:
        pass
    return ()


def _a64_is_high_card_str_list(xs: list) -> bool:
    """Alpha.64 Phase F: Bounded O(1) 16-point exact-str cardinality sampler (zero side effects).
    Returns True when >= 15 of 16 evenly-spaced elements are distinct exact str objects,
    indicating high cardinality where CPython dict/set beats Mojo Dict[String, Int] rehashing.
    """
    n = len(xs)
    if n < 16 or n > 2048:
        return False
    seen = set()
    step_span = n - 1
    for k in range(16):
        el = xs[(k * step_span) // 15]
        if type(el) is not str:
            return False
        seen.add(el)
    return len(seen) == 16


def _compute_perf_profile(fn: Callable) -> Tuple[bool, int, int]:
    """
    Derive collection admission thresholds statically from the function AST:
    (returns_list_str, min_buffer_len, min_list_len).
    """
    rls, mbl, mll, _ = _compute_perf_profile_v2(fn)
    return (rls, mbl, mll)

def _is_slower_workload(
    args: Tuple,
    kwargs: Dict,
    fn: Optional[Callable] = None,
    perf_profile: Optional[Tuple[bool, int, int]] = None,
    buf_types: Optional[Tuple[type, ...]] = None,
    aux_coll_mask: int = 0,
    param_names: Tuple[str, ...] = (),
) -> bool:
    """
    Checks whether collection arguments or return types have insufficient work
    to amortize FFI/copy overhead compared to pure Python.
    """
    if buf_types is None:
        buf_types = (_get_array_cls(), memoryview)
    if perf_profile is None:
        if fn is not None:
            try:
                ret_type = getattr(fn, "__annotations__", {}).get("return")
                if ret_type in (list[str], "list[str]"):
                    return True
            except Exception:
                pass
        for a in args:
            if isinstance(a, (list, set)):
                return True
        for v in kwargs.values():
            if isinstance(v, (list, set)):
                return True
        return False

    if len(perf_profile) >= 4:
        returns_list_str, min_buf_len, min_list_len, min_ret_str_len = perf_profile  # type: ignore[misc]
    else:
        returns_list_str, min_buf_len, min_list_len = perf_profile
        min_ret_str_len = -1
    if returns_list_str:
        if min_ret_str_len < 0:
            return True
        max_u = max(
            (len(a) for a in args if type(a) is str),
            default=-1,
        )
        max_kw = max(
            (len(v) for v in kwargs.values() if type(v) is str),
            default=-1,
        )
        if max(max_u, max_kw) < min_ret_str_len:
            return True

    for idx, a in enumerate(args):
        is_aux = bool((aux_coll_mask >> idx) & 1) if idx < 64 else False
        t = type(a)
        if t is list:
            if len(a) < (1 if is_aux else min_list_len):
                return True
        elif t is set:
            return True
        elif t in buf_types:
            try:
                if len(a) < (1 if is_aux else min_buf_len):
                    return True
            except TypeError:
                return True
    kw_map = {n: i for i, n in enumerate(param_names[:64])} if aux_coll_mask and param_names else {}
    for k, v in kwargs.items():
        idx = kw_map.get(k, -1)
        is_aux = bool((aux_coll_mask >> idx) & 1) if idx >= 0 else False
        t = type(v)
        if t is list:
            if len(v) < (1 if is_aux else min_list_len):
                return True
        elif t is set:
            return True
        elif t in buf_types:
            try:
                if len(v) < (1 if is_aux else min_buf_len):
                    return True
            except TypeError:
                return True
    return False

def _has_unsupported_surrogates(args: Tuple, kwargs: Dict) -> bool:
    """
    Checks if any string input argument contains lone surrogates (U+D800 - U+DFFF),
    which are invalid in UTF-8 and cannot be converted across C-ABI boundary.
    """
    for a in args:
        if isinstance(a, str) and not a.isascii():
            try:
                a.encode("utf-8")
            except UnicodeEncodeError:
                return True
    for v in kwargs.values():
        if isinstance(v, str) and not v.isascii():
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                return True
    return False

def _create_hotloop_wrapper(fn: Callable, strict: bool = False, force_native: bool = False, cache_check: Optional[str] = None) -> Callable:
    compiled_fn, loaded_mod, init_error, mod_file, source_hash, source_stamp = _find_and_load_native_fn(fn)

    provenance_entry = None
    if compiled_fn is not None:
        try:
            from ._provenance import bind
            compiled_fn = provenance_entry = bind(fn,compiled_fn,loaded_mod)
        except Exception as exc:
            compiled_fn = None
            init_error = f"Unproven return context: {exc}"

    # Determine cache check policy:
    # "import": check cache only at decoration/import time (zero runtime filesystem overhead)
    # "runtime" or "interval": throttled check (at most once every check_interval seconds)
    # "always": check on every single call
    env_cache_mode = os.environ.get("HOTLOOP_CACHE_CHECK", "").strip().lower()
    mode = (cache_check or env_cache_mode or "runtime").lower()
    if mode in ("import", "none", "off"):
        check_interval: Optional[float] = None
    elif mode == "always":
        check_interval = 0.0
    else:
        # Default runtime mode: throttled to 20ms
        check_interval = 0.02

    import inspect
    try:
        _sig = inspect.signature(fn)
        _params = list(_sig.parameters.values())
        _can_bind_sig = not any(
            p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            for p in _params
        )
        _param_count = len(_params)
    except (ValueError, TypeError):
        _sig = None
        _can_bind_sig = False
        _param_count = -1

    last_check_time = 0.0
    _returns_list_str, _min_buf_len, _min_list_len, _min_ret_str_len = _compute_perf_profile_v2(fn)
    _aux_coll_mask = _prove_collection_arg_roles(fn)
    _ro_dict_mask, _ro_set_mask = _compute_ro_dict_set_masks(fn)
    _warned_slower = False
    _scalar_exact = _SCALAR_EXACT_TYPES
    _strict_flag = strict
    _arr_cls = _get_array_cls()
    _mv_cls = memoryview

    _monotonic = time.monotonic

    # Eagerly resolve ndarray class at decoration time if numpy is already imported
    if _CACHED_ND_CLS is None and "numpy" in sys.modules:
        _get_allowed_types()
    _nd_cls_local = _CACHED_ND_CLS
    target = None

    def _compute_is_forced():
        return (
            target._force_native
            or target._is_strict
            or _env_truthy("HOTLOOP_FORCE_NATIVE")
            or _env_truthy("HOTLOOP_STRICT")
        )

    def python_semantics(args, kwargs, reason):
        if _is_strict_active(target._is_strict):
            target._last_backend = "native_error"
            raise HotloopNativeExecutionError(f"Strict native mode: {reason}")
        target._last_backend = "python_fallback_semantics"
        target._call_count_fallback += 1
        _warn_once((fn.__qualname__, "python_semantics"), f"[mojo-hotloop] {fn.__name__}: {reason}")
        return target._original(*args, **kwargs)

    def _handle_slower(args, kwargs):
        if _env_truthy("HOTLOOP_STRICT_PERF"):
            target._last_backend = "performance_not_qualified"
            raise HotloopNativeExecutionError(
                f"Strict performance mode enabled: native Mojo backend for '{fn.__name__}' is not "
                f"qualified as faster than pure Python for standard collection inputs."
            )
        target._last_backend = "python_fallback_slower"
        target._call_count_fallback += 1
        nonlocal _warned_slower
        if not _warned_slower:
            _warned_slower = True
            _warn_once(
                (f"{fn.__module__}.{fn.__qualname__}", "slower_than_python"),
                f"[mojo-hotloop] Python collection input/output detected for '{fn.__name__}'; "
                f"per-element FFI conversion overhead makes native execution slower than pure Python. "
                f"Safely executing pure Python implementation. "
                f"(force_native=True may enable a qualified read-only list kernel.)"
            )
        return target._original(*args, **kwargs)

    def _check_runtime_stale():
        nonlocal last_check_time
        current_stamp = file_stamp(target._mod_file)
        if current_stamp != target._source_stamp:
            curr_hash = _compute_file_hash(target._mod_file)
            if curr_hash != target._source_hash:
                target._compiled = None
                target._fallback_reason = "Stale native binary detected: Source file modified during runtime"
                return True
            target._source_stamp = current_stamp
        return False

    def _handle_native_error_msg(err_str, args, kwargs, exc_obj=None):
        is_strict = _is_strict_active(target._is_strict)
        if "HOTLOOP_PYTHON_SEMANTICS" in err_str:
            return python_semantics(args, kwargs, "native conversion cannot preserve Python semantics")
        if "HOTLOOP_SURROGATE_ERROR" in err_str:
            if is_strict:
                target._last_backend = "native_error"
                raise HotloopNativeExecutionError(
                    f"Strict native mode enabled: input contains lone surrogate codepoints (U+D800 - U+DFFF) "
                    f"which cannot be converted across UTF-8 C-ABI boundary."
                ) from exc_obj
            target._last_backend = "python_fallback_surrogate"
            target._call_count_fallback += 1
            _warn_once(
                (f"{fn.__module__}.{fn.__qualname__}", "surrogate_fallback"),
                f"[mojo-hotloop] Input contains lone surrogate codepoints for '{fn.__name__}'; "
                f"UTF-8 C-ABI boundary cannot represent surrogates. Safely executing pure Python implementation."
            )
            return target._original(*args, **kwargs)
        if "HOTLOOP_INCOMPATIBLE_LAYOUT" in err_str:
            if is_strict:
                target._last_backend = "native_error"
                raise HotloopNativeExecutionError(
                    f"Strict native mode enabled: {err_str}"
                ) from exc_obj
            target._last_backend = "python_fallback_incompatible_layout"
            target._call_count_fallback += 1
            _warn_once(
                (f"{fn.__module__}.{fn.__qualname__}", "incompatible_layout"),
                f"[mojo-hotloop] Incompatible buffer or mixed container layout for '{fn.__name__}'; "
                f"safely falling back to pure Python implementation: {err_str}"
            )
            return target._original(*args, **kwargs)
        if ("HOTLOOP_INTEGER_OVERFLOW" in err_str or
            "Python int too large to convert to C ssize_t" in err_str):
            if is_strict:
                target._last_backend = "native_error"
                raise HotloopNativeExecutionError(
                    f"Strict native mode enabled: native Mojo 64-bit integer overflow occurred: {err_str}"
                ) from exc_obj

            target._last_backend = "python_fallback_overflow"
            target._call_count_fallback += 1
            _warn_once(
                (f"{fn.__module__}.{fn.__qualname__}", "integer_overflow"),
                f"[mojo-hotloop] Integer overflow in native execution for '{fn.__name__}'; "
                f"falling back to arbitrary-precision Python: {err_str}"
            )
            return target._original(*args, **kwargs)

        if "HOTLOOP_MATH_RANGE_ERROR" in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_MATH_RANGE_ERROR: ", 1)[-1]
            raise OverflowError(msg) from None

        if "HOTLOOP_ZERO_DIVISION_ERROR" in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_ZERO_DIVISION_ERROR: ", 1)[-1]
            raise ZeroDivisionError(msg) from None

        if "HOTLOOP_VALUE_ERROR" in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_VALUE_ERROR: ", 1)[-1]
            raise ValueError(msg) from None

        if "HOTLOOP_INDEX_ERROR" in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_INDEX_ERROR: ", 1)[-1]
            raise IndexError(msg) from None

        if "HOTLOOP_KEY_ERROR_INT: " in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_KEY_ERROR_INT: ", 1)[-1]
            raise KeyError(int(msg)) from None

        if "HOTLOOP_KEY_ERROR_STR: " in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_KEY_ERROR_STR: ", 1)[-1]
            raise KeyError(msg) from None

        if "HOTLOOP_KEY_ERROR" in err_str:
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_KEY_ERROR: ", 1)[-1]
            raise KeyError(msg) from None

        if err_str == "MemoryError" or "HOTLOOP_MEMORY_ERROR" in err_str:
            target._last_backend = "native"
            target._call_count_native += 1
            msg = err_str.split("HOTLOOP_MEMORY_ERROR: ", 1)[-1] if "HOTLOOP_MEMORY_ERROR" in err_str else ""
            raise MemoryError(msg) from None

        target._call_count_native += 1
        if exc_obj is not None:
            raise exc_obj
        raise RuntimeError(err_str)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        nonlocal last_check_time, _warned_slower, _nd_cls_local
        comp = target._compiled
        if comp is not None:
            if target._original is not fn or (provenance_entry is not None and not provenance_entry.root_valid()):
                return python_semantics(args, kwargs, "callable code/default ownership changed")
            if not _can_bind_sig:
                return python_semantics(args, kwargs, "callable signature requires Python execution")
            if kwargs or len(args) != _param_count:
                try:
                    bound = _sig.bind(*args, **kwargs)
                    bound.apply_defaults()
                    call_args = bound.args
                except TypeError:
                    return target._original(*args, **kwargs)
            else:
                call_args = args

            is_forced = None
            needs_slower = False
            if _returns_list_str:
                is_forced = _compute_is_forced()
                if not is_forced:
                    if _min_ret_str_len < 0:
                        needs_slower = True
                    else:
                        max_u = -1
                        for _a in call_args:
                            if type(_a) is str:
                                _ul = len(_a)
                                if _ul > max_u:
                                    max_u = _ul
                        if max_u < _min_ret_str_len:
                            needs_slower = True
            nd_cls = _nd_cls_local
            if nd_cls is None:
                nd_cls = _CACHED_ND_CLS
                if nd_cls is None and "numpy" in sys.modules:
                    _, _, nd_cls = _get_allowed_types()
                if nd_cls is not None:
                    _nd_cls_local = nd_cls
            for _arg_idx, value in enumerate(call_args):
                vt = type(value)
                if vt in _scalar_exact:
                    continue
                _is_aux_arg = bool((_aux_coll_mask >> _arg_idx) & 1) if _arg_idx < 64 else False
                if vt is dict and _arg_idx < 64 and ((_ro_dict_mask >> _arg_idx) & 1):
                    continue
                if vt is set and _arg_idx < 64 and ((_ro_set_mask >> _arg_idx) & 1):
                    continue
                if vt is list:
                    _req_list = 1 if _is_aux_arg else _min_list_len
                    if not needs_slower and len(value) < _req_list:
                        if is_forced is None:
                            is_forced = _compute_is_forced()
                        if not is_forced:
                            needs_slower = True
                    continue
                if vt is nd_cls or vt is _arr_cls or vt is _mv_cls:
                    try:
                        buf_len = len(value)
                    except TypeError:
                        return python_semantics(args, kwargs, "buffer layout requires Python semantics")
                    _req_buf = 1 if _is_aux_arg else _min_buf_len
                    if buf_len < _req_buf:
                        if is_forced is None:
                            is_forced = _compute_is_forced()
                        if not is_forced:
                            if not _is_valid_native_buffer(value, nd_cls, _allow_writable_strided):
                                return python_semantics(args, kwargs, "buffer layout requires Python semantics")
                            needs_slower = True
                    continue
                return python_semantics(args, kwargs, "input requires Python object semantics")

            if needs_slower:
                return _handle_slower(args, kwargs)

            if check_interval is not None and target._mod_file:
                now = _monotonic() if check_interval > 0.0 else 0.0
                if check_interval == 0.0 or (now - last_check_time) >= check_interval:
                    last_check_time = now
                    if _check_runtime_stale():
                        comp = None
        else:
            call_args = args

        if comp is not None and _d64_helper_guards:
            _fg = getattr(fn, '__globals__', {})
            for _hn, _expected_h in _d64_helper_guards:
                if _fg.get(_hn) is not _expected_h:
                    target._a64_routing_note = f'helper_rebound:{_hn}'
                    return python_semantics(args, kwargs, f"inlined helper '{_hn}' was rebound at runtime")
        if comp is not None and _a64_adaptive_str_dict and not needs_slower:
            for _av in call_args:
                if type(_av) is list and _a64_is_high_card_str_list(_av):
                    if is_forced is None:
                        is_forced = _compute_is_forced()
                    if not is_forced:
                        target._a64_routing_note = 'high_cardinality_sample'
                        return _handle_slower(args, kwargs)
        if comp is not None:
            target._a64_routing_note = None
            target._last_backend = "native"
            try:
                res = comp._call_tuple(call_args) if comp is provenance_entry else comp(*call_args)
                target._call_count_native += 1
                return res
            except Exception as e:
                return _handle_native_error_msg(str(e), args, kwargs, exc_obj=e)

        is_strict = _is_strict_active(target._is_strict)
        reason = target._fallback_reason or "Compiled native implementation not available"
        is_stale = "Stale native binary" in reason or "stale cache" in reason

        if is_strict:
            target._last_backend = "native_error"
            raise HotloopNativeExecutionError(
                f"Strict native mode enabled: failed to execute native Mojo backend for '{fn.__name__}'. "
                f"Reason: {reason}"
            )

        target._last_backend = "python_fallback_stale_cache" if is_stale else "python_fallback"
        target._call_count_fallback += 1
        cache_sig = (f"{fn.__module__}.{fn.__qualname__}", tuple(type(a) for a in call_args))
        _DISPATCH_QUALIFIER_CACHE[cache_sig] = ("fallback", target._last_backend)

        _warn_once(
            (f"{fn.__module__}.{fn.__qualname__}", reason),
            f"[mojo-hotloop] Falling back to Python implementation for '{fn.__name__}': {reason}"
        )

        return target._original(*args, **kwargs)

    fast_capsule = getattr(provenance_entry, "fast_capsule", None) if provenance_entry is not None else None
    _allow_writable_strided = bool(getattr(provenance_entry, "allow_writable_strided", False)) if provenance_entry is not None else False
    _buf_validator_fn = (
        (lambda value, nd_cls: _is_valid_native_buffer(value, nd_cls, True))
        if _allow_writable_strided
        else _is_valid_native_buffer
    )
    init_backend = "native" if compiled_fn is not None else ("python_fallback_stale_cache" if ("Stale" in (init_error or "")) else "python_fallback")

    _d64_helper_guards = _d64_load_helper_guards(mod_file, fn.__name__, getattr(fn, '__globals__', {}))
    _a64_adaptive_str_dict = False
    if _min_list_len == 8 and not _returns_list_str and not force_native:
        try:
            import ast as _ast64
            import inspect as _insp64
            import textwrap as _tw64
            _fn_src_t = _ast64.parse(_tw64.dedent(_insp64.getsource(fn)))
            _fd_t = next((n for n in _fn_src_t.body if isinstance(n, _ast64.FunctionDef)), None)
            if _fd_t is not None:
                _has_sl = any(a.annotation is not None and 'list[str]' in _ast64.unparse(a.annotation).replace(' ', '') for a in _fd_t.args.args)
                _has_dk = any(isinstance(n, (_ast64.Dict, _ast64.DictComp)) or (isinstance(n, _ast64.Call) and isinstance(n.func, _ast64.Name) and n.func.id == 'dict') for n in _ast64.walk(_fd_t))
                _a64_adaptive_str_dict = _has_sl and _has_dk
        except (OSError, TypeError, SyntaxError):
            _a64_adaptive_str_dict = False
    if target is not None:
        target._d64_helper_guards = _d64_helper_guards
        target._a64_routing_note = None
    if (
        _fast_dispatch_mod is not None
        and not _env_truthy("HOTLOOP_NO_FAST_DISPATCH")
        and fast_capsule is not None
        and _can_bind_sig
        and not _d64_helper_guards
        and not _a64_adaptive_str_dict
    ):
        def _slow_handler(args_tuple, kw_dict, mode_code, detail):
            kw = kw_dict or {}
            if mode_code == 2:
                return python_semantics(args_tuple, kw, detail)
            if mode_code == 3:
                return _handle_slower(args_tuple, kw)
            if mode_code == 4:
                return _handle_native_error_msg(detail, args_tuple, kw)
            if mode_code == 5:
                target._call_count_native += 1
                raise
            return wrapper(*args_tuple, **kw)

        def _prep_helper():
            provenance_entry._prepare()
            if _CACHED_ND_CLS is None and "numpy" in sys.modules:
                _get_allowed_types()
            nd_now = _CACHED_ND_CLS
            bg = tuple((ns, src, nm, exp) for ns, src, nm, exp in provenance_entry.builtin_guards)
            mg = tuple((ns, _math_mod, _math_mod.__dict__, nm, exp) for ns, nm, exp in provenance_entry.math_guards)
            target._set_prepared(
                provenance_entry._pool,
                provenance_entry.context,
                provenance_entry.guards,
                bg,
                mg,
                nd_now,
                _buffer_mod,
            )

        _empty_str_arg, _scalar_tag_mask = _prove_empty_str_passthrough(fn)
        interval_ns = -1 if check_interval is None else int(check_interval * 1_000_000_000)
        disp = _fast_dispatch_mod.create_dispatcher(
            fn,
            compiled_fn,
            provenance_entry,
            loaded_mod,
            fast_capsule,
            init_error,
            strict,
            force_native,
            mode,
            interval_ns,
            _param_count,
            _can_bind_sig,
            _returns_list_str,
            _min_buf_len,
            _min_list_len,
            mod_file,
            source_hash,
            source_stamp,
            os,
            _arr_cls,
            _nd_cls_local,
            (_slow_handler, _check_runtime_stale, _buf_validator_fn, _prep_helper),
            init_backend,
            _min_ret_str_len,
            _empty_str_arg,
            _scalar_tag_mask,
            _aux_coll_mask,
            _ro_dict_mask,
            _ro_set_mask,
        )
        target = disp
        return disp

    target = wrapper
    # Attach diagnostic and inspectable attributes
    wrapper._original = fn
    wrapper._compiled = compiled_fn
    wrapper._module = loaded_mod
    wrapper._fallback_reason = init_error
    wrapper._is_strict = strict
    wrapper._force_native = force_native
    wrapper._cache_check = mode
    wrapper._last_backend = init_backend
    wrapper._call_count_native = 0
    wrapper._call_count_fallback = 0
    wrapper._mod_file = mod_file
    wrapper._d64_helper_guards = _d64_helper_guards
    wrapper._a64_routing_note = None
    wrapper._source_hash = source_hash
    wrapper._source_stamp = source_stamp

    return wrapper

def hotloop(fn: Optional[Callable] = None, *, strict: bool = False, force_native: bool = False, cache_check: Optional[str] = None):
    """
    Route qualified calls to a verified locally compiled Mojo extension,
    falling back to Python or raising
    HotloopNativeExecutionError in strict mode.
    Supports @hotloop, @hotloop(strict=True), @hotloop(force_native=True), and @hotloop(cache_check="import").
    """
    if fn is None:
        return lambda f: _create_hotloop_wrapper(f, strict=strict, force_native=force_native, cache_check=cache_check)
    return _create_hotloop_wrapper(fn, strict=strict, force_native=force_native, cache_check=cache_check)


def inspect_dispatch(fn: Callable) -> Dict[str, Any]:
    """
    Inspect the runtime dispatch state and configuration of a @hotloop-decorated function.
    Returns a dictionary detailing:
    - is_hotloop: bool (whether fn is a hotloop wrapper)
    - backend_available: bool (whether compiled native shared library is available)
    - last_backend: str (last backend used: 'native', 'python_fallback', 'python_fallback_slower', etc.)
    - call_count_native: int (number of native invocations)
    - call_count_fallback: int (number of Python fallback invocations)
    - fallback_reason: Optional[str] (reason native compilation/loading failed or fell back)
    - strict: bool (whether strict native execution is enforced)
    - force_native: bool (whether native execution is forced)
    - cache_check: Optional[str] (cache check mode: None, 'call', 'import')
    - binary_path: Optional[str] (path to loaded shared object, if any)
    - source_hash: Optional[str] (source code hash used for cache invalidation)
    - module_loaded: bool (whether the Mojo shared object module is currently loaded)
    """
    if not hasattr(fn, "_original") or not hasattr(fn, "_compiled"):
        return {
            "is_hotloop": False,
            "backend_available": False,
            "last_backend": "none",
            "call_count_native": 0,
            "call_count_fallback": 0,
            "fallback_reason": "Not a hotloop-decorated function",
            "strict": False,
            "force_native": False,
            "cache_check": None,
            "binary_path": None,
            "source_hash": None,
            "module_loaded": False,
        }

    return {
        "is_hotloop": True,
        "backend_available": getattr(fn, "_compiled", None) is not None,
        "last_backend": getattr(fn, "_last_backend", "none"),
        "call_count_native": getattr(fn, "_call_count_native", 0),
        "call_count_fallback": getattr(fn, "_call_count_fallback", 0),
        "fallback_reason": getattr(fn, "_fallback_reason", None),
        "strict": getattr(fn, "_is_strict", False),
        "force_native": getattr(fn, "_force_native", False),
        "cache_check": getattr(fn, "_cache_check", None),
        "binary_path": getattr(fn, "_mod_file", None),
        "source_hash": getattr(fn, "_source_hash", None),
        "module_loaded": getattr(fn, "_module", None) is not None,
    }


def _lazy_why_enrichment(fn: Callable, info: Dict[str, Any], reason_code: str) -> Dict[str, Any]:
    """Lazily inspect sibling fast.mojo/manifest ONLY when hotloop.why() is called.
    Zero cost on the @hotloop execution path.
    """
    applied_opts: list = []
    cost_notes: list = []
    bin_p = info.get("binary_path")
    low_reason = (info.get("fallback_reason") or "").lower()
    if reason_code == "stale_cache" or "stale" in low_reason:
        cache_status = "stale"
    elif not bin_p:
        cache_status = "unbuilt"
    elif info.get("module_loaded"):
        cache_status = "loaded"
    elif os.path.exists(bin_p):
        cache_status = "present_unloaded"
    else:
        cache_status = "missing_binary"

    fn_name = getattr(getattr(fn, "_original", fn), "__name__", None)
    if bin_p and fn_name:
        mojo_p = os.path.join(os.path.dirname(bin_p), "fast.mojo")
        if os.path.isfile(mojo_p):
            try:
                from . import _cost_model as _cm
                with open(mojo_p, "r", encoding="utf-8") as mf:
                    mojo_src = mf.read()

                def _slice_fn(pfx: str) -> str:
                    marker = f"def {pfx}{fn_name}("
                    pos = mojo_src.find(marker)
                    if pos < 0:
                        return ""
                    nxt = mojo_src.find("\ndef ", pos + 1)
                    return mojo_src[pos:] if nxt < 0 else mojo_src[pos:nxt]

                scope = "\n".join(_slice_fn(_p) for _p in ("_native_", "_native_return_origin_", "_ptr_", "_sptr_", "_ptri_", "_sptri_", "_a63_kern_"))
                if scope.strip():
                    applied_opts = _cm.describe_mojo_markers(scope)
                    names = {o["name"] for o in applied_opts}
                    pol = _cm.explain_policy()
                    if "ro-dict-set-auto-snapshot" in names:
                        rp = pol["ro_pyds_snapshot"]
                        cost_notes.append(f"ro_pyds snapshot activates when {rp['min_len']} <= len <= {rp['max_len']} and trip >= {rp['trip_ratio']} * len")
                        rps = pol["ro_pyds_str_snapshot"]
                        cost_notes.append(f"ro_pyds str snapshot activates when {rps['min_len']} <= len <= {rps['max_len']}, bytes <= {rps['max_bytes']}, and trip >= {rps['trip_ratio']} * len")
                    if "nested-freq-count-O(N+M)" in names:
                        fh = pol["freq_hist"]
                        cost_notes.append(f"nested freq histogram activates when trip >= {fh['min_trip']} and {fh['min_len']} <= len <= {fh['max_len']}")
                    if "sliding-window-sum-sq-O(N)" in names:
                        swq = pol["sliding_window_sum_sq"]
                        cost_notes.append(f"sliding-window sum+sq O(N) activates when {swq['min_w']} <= w <= {swq['max_w']}")
                    if "loop-invariant-index-map" in names:
                        im = pol["index_map"]
                        cost_notes.append(f"first-occurrence index map activates when trip >= {im['min_trip']} and len >= {im['min_len']}")
            except OSError:
                pass
    if reason_code == "unprofitable":
        cost_notes.append("Input fell below profitability crossover; native dispatch overhead exceeded estimated speedup.")
    _orig_fn = getattr(fn, "_original", fn)
    _code_obj = getattr(_orig_fn, "__code__", None)
    source_location = (
        f"{_code_obj.co_filename}:{_code_obj.co_firstlineno}"
        if _code_obj is not None
        else None
    )
    generated_but_unused = [] if reason_code == "native" else list(applied_opts)
    memory_rejection = any(
        tok in low_reason for tok in ("allocation guard", "memoryerror", "memory error", "256 mib", "alloc")
    )
    if memory_rejection:
        cost_notes.append("Memory-aware allocation guard deferred execution to Python to avoid unsafe native allocation.")
    unsupported_syntax = (
        info.get("fallback_reason")
        if reason_code in ("semantics", "fallback", "disabled_platform") and (
            any(tok in low_reason for tok in ("unsupported", "syntax", "dict", "set", "annotation", "unproven", "signature"))
        )
        else None
    )
    return {
        "applied_optimizations": applied_opts if reason_code == "native" else applied_opts,
        "generated_but_unused_optimizations": generated_but_unused,
        "cost_model_notes": cost_notes,
        "cache_status": cache_status,
        "source_location": source_location,
        "memory_rejection": memory_rejection,
        "unsupported_syntax": unsupported_syntax,
        "inlined_helper_guards": [nm for nm, _ in getattr(fn, "_d64_helper_guards", ())],
        "source_location": (lambda f: (f"{getattr(getattr(f, '__code__', None), 'co_filename', '?')}:{getattr(getattr(f, '__code__', None), 'co_firstlineno', 0)}"))(getattr(fn, "_original", fn)),
        "adaptive_routing_note": getattr(fn, "_a64_routing_note", None),
        "rejected_optimizations": (
            [f"profitability_gate: {info['fallback_reason']}"] if reason_code == "unprofitable" else
            ([f"memory_guard: {info['fallback_reason']}"] if memory_rejection else
             ([f"semantics_guard: {unsupported_syntax}"] if unsupported_syntax else []))
        ),
        "cache_invalidation_reason": (info.get("fallback_reason") if cache_status == "stale" else None),
        "economics_hint": (
            "Amortized on repeated warm calls; cold Mojo build cost recovered after ~1k-16k calls depending on workload."
            if reason_code == "native" else
            "For small inputs Python dispatch may win; use force_native=True or batch larger inputs to amortize native overhead."
        ),
        "memory_guard_info": (
            "256 MiB overflow-safe allocation cap / recoverable calloc where applicable (external Mojo allocator aborts remain possible)."
        ),
        "workspace_estimate_note": "Use `hotloop analyze --json <file.py>` for static Pass-IR workspace estimates (distinguished from runtime RSS/PSS/USS).",
        "parallel_experimental": "Default execution is single-threaded; opt-in GIL-released pthread helpers live in hotloop._parallel.",
    }


def explain_fallback(fn: Callable) -> Dict[str, Any]:
    """
    Explain why a @hotloop function used Python fallback or native execution,
    including a normalized `reason_code`, human `summary`, `actionable_hint`,
    and lazy optimization/cost-model/cache diagnostics (zero hot-path overhead).
    """
    info = inspect_dispatch(fn)
    if not info["is_hotloop"]:
        return {
            **info,
            "reason_code": "not_hotloop",
            "summary": "Target is not wrapped with @hotloop.",
            "actionable_hint": "Decorate the function with @hotloop and run 'hotloop build <file.py>'.",
            "applied_optimizations": [],
            "cost_model_notes": [],
            "cache_status": "not_applicable",
        }

    backend = info["last_backend"]
    reason = info["fallback_reason"] or ""
    low = reason.lower()

    if backend == "native":
        return {
            **info,
            "reason_code": "native",
            "summary": f"Last call ran natively via {info['binary_path'] or 'compiled extension'}.",
            "actionable_hint": "No action needed.",
            **_lazy_why_enrichment(fn, info, "native"),
        }

    if backend == "none" and not reason:
        code = "uncalled"
        hint = "Function has not been invoked yet. Call it once to inspect live routing or run 'hotloop explain <file.py>'."
    elif "stale" in low or backend == "python_fallback_stale_cache":
        code = "stale_cache"
        hint = "Source, compiler, or ABI changed since fast.so was built. Run 'hotloop build <file.py>' to refresh."
    elif backend == "python_fallback_overflow" or "overflow" in low:
        code = "integer_overflow"
        hint = "Value exceeded signed int64 bounds; automatically fell back to arbitrary-precision Python integer arithmetic."
    elif "defining source file" in low:
        code = "dynamic_source"
        hint = "Function was defined dynamically (exec/eval/<string>) rather than in an importable .py file; place it in a module and run 'hotloop build <file.py>'."
    elif "incompatible" in low or backend == "python_fallback_incompatible_layout":
        code = "incompatible_layout"
        hint = "Use contiguous or 1D native-endian float64/int64 NumPy ndarray/array.array/memoryview inputs without mixing unsupported types."
    elif backend == "python_fallback_slower" or "unprofitable" in low or "overhead" in low:
        code = "unprofitable"
        hint = "Input size or C-builtin workload was below profitability crossover; use NumPy ndarray or @hotloop(force_native=True) if benchmarking native."
    elif backend == "python_fallback_semantics" or "semantics" in low or "provenance" in low or "ownership" in low or "surrogate" in low:
        code = "semantics"
        hint = "Preserving Python semantics (e.g., object identity, lone surrogates, NaN/neg-zero, or mutable aliasing). Avoid aliasing mutable locals or use @hotloop(strict=True) to reject fallback."
    elif "no native binary" in low or "missing" in low or not info["backend_available"]:
        code = "unbuilt"
        hint = "No compiled fast.so found for this module. Run 'hotloop build <file.py>' or run 'hotloop explain <file.py>' to check compatibility."
    elif "platform" in low or "unsupported" in low:
        code = "disabled_platform"
        hint = "Native execution requires Linux x86-64 / WSL2 with GIL-enabled CPython 3.12."
    else:
        code = "fallback"
        hint = "Run 'hotloop explain <file.py>' and 'hotloop doctor' to inspect syntax and toolchain readiness."

    summary = f"Fallback ({code})" + (f": {reason}" if reason else f" [{backend}]")
    return {
        **info,
        "reason_code": code,
        "summary": summary,
        "actionable_hint": hint,
        **_lazy_why_enrichment(fn, info, code),
    }


why = explain_fallback


