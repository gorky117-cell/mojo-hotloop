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

import argparse
import ast
import json
import os
import platform
import sys
import subprocess
from typing import Any, Dict, List

from . import __version__
from .backends.mojo import MojoBackend


def _is_hotloop_decorator(dec: ast.expr) -> bool:
    if isinstance(dec, ast.Name):
        return dec.id == "hotloop"
    if isinstance(dec, ast.Attribute):
        return dec.attr == "hotloop"
    if isinstance(dec, ast.Call):
        return _is_hotloop_decorator(dec.func)
    return False



def _doctor_cache_summary() -> Dict[str, Any]:
    """Read-only storage & runtime-cache summary for `hotloop doctor`."""
    import shutil
    home = os.path.expanduser("~")
    hl_cache = os.environ.get("HOTLOOP_RUNTIME_CACHE_DIR") or os.path.join(home, ".cache", "mojo-hotloop")
    def _dir_bytes(d: str) -> int:
        if not os.path.isdir(d):
            return 0
        tot = 0
        for root, _, files in os.walk(d):
            for fn in files:
                try:
                    tot += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
        return tot
    rt_dir = os.path.join(hl_cache, "rt_mojoc")
    rt_cnt = len(os.listdir(rt_dir)) if os.path.isdir(rt_dir) else 0
    du = shutil.disk_usage("/")
    return {
        "root_free_gb": round(du.free / (1024 ** 3), 2),
        "hotloop_cache_dir": hl_cache,
        "hotloop_cache_mb": round(_dir_bytes(hl_cache) / (1024 ** 2), 2),
        "rt_mojoc_entries": rt_cnt,
    }


def _run_doctor(as_json: bool = False, strict: bool = False) -> int:
    is_linux = sys.platform.startswith("linux")
    mach = platform.machine().lower()
    is_x86_64 = mach in ("x86_64", "amd64")
    py_ver = platform.python_version()
    py_ok = sys.version_info[:2] == (3, 12)
    gil_enabled = not bool(getattr(sys, "_is_gil_enabled", lambda: True)() is False)

    c_ext_loaded = False
    avx2_hw = False
    avx2_env_disabled = False
    avx2_active = False
    vmath_slots = 0
    try:
        from . import _fast_dispatch as fd  # type: ignore[attr-defined]
        c_ext_loaded = True
        st = fd.avx2_status()
        avx2_hw = bool(st[0])
        avx2_env_disabled = bool(st[1])
        avx2_active = avx2_hw and not avx2_env_disabled
        vmath_slots = int(st[2]) if len(st) > 2 else 0
    except Exception:
        pass

    backend = MojoBackend()
    mojo_bin = backend.mojo_bin
    mojo_ver = backend.get_compiler_version() if mojo_bin else None

    try:
        import numpy as _np
        np_ver = getattr(_np, "__version__", "unknown")
    except Exception:
        np_ver = None

    env_overrides = {
        k: os.environ[k]
        for k in (
            "HOTLOOP_STRICT",
            "HOTLOOP_FORCE_NATIVE",
            "HOTLOOP_STRICT_PERF",
            "HOTLOOP_NO_AVX2",
            "HOTLOOP_NO_RDTSC",
            "HOTLOOP_NO_FAST_DISPATCH",
            "HOTLOOP_CACHE_CHECK",
            "MOJO_BIN",
        )
        if k in os.environ
    }

    mojo_ver_ok = bool(mojo_ver and mojo_ver != "unknown" and ("1.2." in mojo_ver or mojo_ver.startswith("mojo 1.2")))
    platform_qualified = is_linux and is_x86_64 and py_ok and gil_enabled
    guidance: List[str] = []
    if not platform_qualified:
        status = "UNSUPPORTED_PLATFORM"
        guidance.append("Native execution requires Linux x86-64 (or WSL2), CPython 3.12, with GIL enabled.")
    elif not c_ext_loaded:
        status = "PYTHON_FALLBACK_ONLY"
        guidance.append("Compiled _fast_dispatch C extension is missing; reinstall from sdist/wheel or check build logs.")
    elif not mojo_bin or not mojo_ver or mojo_ver == "unknown":
        status = "PYTHON_FALLBACK_ONLY"
        guidance.append("Mojo toolchain not found on PATH/MOJO_BIN. Install mojo==1.2.0 or prebuild artifacts with 'hotloop build <file.py>'.")
    elif not mojo_ver_ok:
        status = "MOJO_VERSION_MISMATCH"
        guidance.append(f"Detected '{mojo_ver}', whereas this release is qualified on Mojo 1.2.0; verify toolchain compatibility before shipping artifacts.")
    else:
        status = "READY"

    report: Dict[str, Any] = {
        "version": __version__,
        "status": status,
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": py_ver,
            "gil_enabled": gil_enabled,
            "qualified_native_platform": platform_qualified,
        },
        "runtime": {
            "fast_dispatch_loaded": c_ext_loaded,
            "avx2_hardware": avx2_hw,
            "avx2_env_disabled": avx2_env_disabled,
            "avx2_active": avx2_active,
            "libmvec_avx2_slots": vmath_slots,
        },
        "toolchain": {
            "mojo_bin": mojo_bin,
            "mojo_version": mojo_ver,
            "mojo_version_qualified": mojo_ver_ok,
        },
        "guidance": guidance,
        "optional": {
            "numpy_version": np_ver,
        },
        "storage_and_cache": _doctor_cache_summary(),
        "env_overrides": env_overrides,
    }

    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print(f"mojo-hotloop doctor ({__version__})")
        print(f"  Status          : {status}")
        print(f"  Platform        : {platform.system()} {platform.machine()} (Python {py_ver}, GIL={'on' if gil_enabled else 'off'})")
        print(f"  C Dispatch Ext  : {'loaded' if c_ext_loaded else 'missing'} (AVX2 hw={avx2_hw}, active={avx2_active}, libmvec_slots={vmath_slots})")
        print(f"  Mojo Compiler   : {mojo_ver or 'not found'}" + (f" ({mojo_bin})" if mojo_bin else ""))
        print(f"  NumPy           : {np_ver or 'not installed'}")
        if env_overrides:
            print(f"  Env Overrides   : {env_overrides}")
        for g_line in guidance:
            print(f"  Guidance        : {g_line}")

    if strict and status != "READY":
        return 1
    return 0


def _run_explain(target_file: str, as_json: bool = False, strict: bool = False) -> int:
    target_abs = os.path.abspath(target_file)
    if not os.path.isfile(target_abs):
        if as_json:
            print(json.dumps({"error": f"File '{target_abs}' not found."}))
        else:
            print(f"Error: File '{target_abs}' not found.")
        return 1

    with open(target_abs, "r", encoding="utf-8") as f:
        source = f.read()

    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        if as_json:
            print(json.dumps({"file": target_abs, "syntax_error": {"line": e.lineno, "msg": e.msg}}))
        else:
            print(f"[-] SyntaxError at line {e.lineno}: {e.msg}")
        return 1

    from .ast_transpiler import transpile_python_to_mojo, ASTTranspileError

    hotloop_fns: List[ast.FunctionDef] = []
    shared_nodes: List[ast.stmt] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and any(_is_hotloop_decorator(d) for d in node.decorator_list):
            hotloop_fns.append(node)
        else:
            shared_nodes.append(node)

    results: List[Dict[str, Any]] = []
    any_non_native = False

    if not hotloop_fns:
        # Whole-file fallback check if user defined plain typed functions
        try:
            transpile_python_to_mojo(source, mod_name="explain_target")
            results.append({"name": "<module>", "lineno": 1, "status": "NATIVE_QUALIFIED", "reason": "All functions transpiled cleanly."})
        except ASTTranspileError as e:
            any_non_native = True
            results.append({"name": "<module>", "lineno": 1, "status": "UNSUPPORTED_SYNTAX", "reason": str(e), "hint": "Annotate parameters/return types and avoid unsupported dynamic constructs."})
    else:
        for fn in hotloop_fns:
            sub_mod = ast.Module(body=[*shared_nodes, fn], type_ignores=[])
            sub_src = ast.unparse(sub_mod)
            params = [
                f"{a.arg}: {ast.unparse(a.annotation)}" if a.annotation else a.arg
                for a in fn.args.args
            ]
            ret_str = ast.unparse(fn.returns) if fn.returns else "<unannotated>"
            item: Dict[str, Any] = {
                "name": fn.name,
                "lineno": fn.lineno,
                "signature": f"({', '.join(params)}) -> {ret_str}",
            }
            try:
                mojo_src = transpile_python_to_mojo(sub_src, mod_name=f"explain_{fn.name}")
                has_ptr = f"def _ptr_{fn.name}(" in mojo_src
                has_byte_stream = "_ByteSpan" in mojo_src and f"def _native_{fn.name}(" in mojo_src
                # Check if _native_ / _pywrap_ / _fc_ immediately refuses to semantic fallback
                fc_idx = mojo_src.find(f"def _fc_{fn.name}(")
                fc_slice = mojo_src[fc_idx:fc_idx + 1200] if fc_idx >= 0 else ""
                nat_idx = mojo_src.find(f"def _native_{fn.name}(")
                nat_slice = mojo_src[nat_idx:nat_idx + 600] if nat_idx >= 0 else ""
                pyw_idx = mojo_src.find(f"def _pywrap_{fn.name}(")
                pyw_slice = mojo_src[pyw_idx:pyw_idx + 600] if pyw_idx >= 0 else ""
                is_unproven_nat = (
                    "return-object provenance is unproven" in nat_slice
                    or ("HOTLOOP_PYTHON_SEMANTICS" in pyw_slice and f"_native_{fn.name}(" not in pyw_slice)
                ) and not has_ptr
                if is_unproven_nat or (
                    "HOTLOOP_PYTHON_SEMANTICS" in fc_slice and f"_native_{fn.name}(" not in fc_slice and not has_ptr
                ):
                    any_non_native = True
                    item["status"] = "SEMANTIC_FALLBACK"
                    item["reason"] = "Transpiled wrapper refuses native execution to preserve Python semantics (provenance/aliasing/math domain)."
                    item["hint"] = "Avoid escaping mutable local aliases or unsupported math rounding paths."
                else:
                    def _fn_block(prefix: str, mname: str) -> str:
                        marker = f"def {prefix}{mname}("
                        s_i = mojo_src.find(marker)
                        if s_i < 0:
                            return ""
                        e_i = mojo_src.find("\ndef ", s_i + len(marker))
                        return mojo_src[s_i:] if e_i < 0 else mojo_src[s_i:e_i]

                    fn_scope = (
                        _fn_block("_native_", fn.name)
                        + "\n" + _fn_block("_native_return_origin_", fn.name)
                        + "\n" + _fn_block("_ptr_", fn.name)
                        + "\n" + _fn_block("_sptr_", fn.name) + "\n" + _fn_block("_a66_c39_", fn.name) + "\n" + _fn_block("_a66_c40_", fn.name) + "\n" + _fn_block("_a66_dcomp_", fn.name) + "\n" + _fn_block("_a66_tup3_", fn.name) + "\n" + _fn_block("_a67_c43_", fn.name) + "\n" + _fn_block("_a67_c44_", fn.name) + "\n" + _fn_block("_a67_c45_", fn.name) + "\n" + _fn_block("_a67_c46_", fn.name) + "\n" + _fn_block("_a68_tcoll_", fn.name) + "\n" + _fn_block("_a68_cdict_", fn.name) + "\n" + _fn_block("_a69_fga_", fn.name) + "\n" + _fn_block("_a69_wgint_", fn.name) + "\n" + _fn_block("_a69_tflt_", fn.name) + "\n" + _fn_block("_a70_sfga_", fn.name) + "\n" + _fn_block("_a70_fdcomp_", fn.name) + "\n" + _fn_block("_a70_sdcomp_", fn.name) + "\n" + _fn_block("_fc_bx_", fn.name)
                    )
                    i64_dual_scope = _fn_block("_ptri_", fn.name) + "\n" + _fn_block("_sptri_", fn.name)
                    for hnode in shared_nodes:
                        if isinstance(hnode, ast.FunctionDef) and (f"_native_{hnode.name}(" in fn_scope or f"_native_return_origin_{hnode.name}(" in fn_scope):
                            fn_scope += "\n" + _fn_block("_native_", hnode.name) + "\n" + _fn_block("_native_return_origin_", hnode.name)

                    modes = []
                    if has_ptr:
                        modes.append("SIMD/buffer-ptr")
                    if "# hotloop:dual_np_f64_i64" in i64_dual_scope or f"def _ptri_{fn.name}(" in mojo_src:
                        modes.append("dual-dtype-np(f64/i64)")
                    if has_byte_stream and ("_ByteSpan" in fn_scope or "_py_byte" in fn_scope):
                        modes.append("UTF-8 byte-stream")
                    if (
                        "_py_build_set_from_" in fn_scope
                        or "# hotloop:a66_hset_snap_int:" in fn_scope
                        or "# hotloop:c37_reusable_grouped_index:" in fn_scope
                    ):
                        modes.append("loop-invariant-membership-set")
                    if "var _sw_val" in fn_scope:
                        modes.append("sliding-window-O(N)")
                    if "var _swc_val" in fn_scope:
                        modes.append("sliding-window-count-O(N)")
                    if "# hotloop:c19_sw_sum_sq:" in fn_scope:
                        modes.append("sliding-window-sum-sq-O(N)")
                    if "# hotloop:c18_nested_freq_hist:" in fn_scope:
                        modes.append("nested-freq-count-O(N+M)")
                    elif "# hotloop:c18_nested_freq_hist:" in i64_dual_scope:
                        modes.append("nested-freq-count-O(N+M)(i64)")
                    if "# hotloop:c19_sw_sum_sq:" not in fn_scope and "# hotloop:c19_sw_sum_sq:" in i64_dual_scope:
                        modes.append("sliding-window-sum-sq-O(N)(i64)")
                    if "var _swep_val" in fn_scope:
                        modes.append("sliding-window-extrema-pair-O(N)")
                    if "var _swe_val" in fn_scope:
                        modes.append("sliding-window-extrema-O(N)")
                    if "# hotloop:g1_multi_red_fused:" in fn_scope:
                        modes.append("multi-reduction-fusion")
                    if "# hotloop:f57_loop_fused:" in fn_scope:
                        modes.append("consecutive-loop-fusion")
                    if "# hotloop:f58_shared_pred_fused:" in fn_scope:
                        modes.append("shared-predicate-fusion")
                    if "# hotloop:f58_prod_cons_fused:" in fn_scope:
                        modes.append("producer-consumer-fusion")
                    if "# hotloop:algo_select:ro_pyds_snap:" in fn_scope:
                        modes.append("ro-dict-set-auto-snapshot")
                    if "_RoDictSF" in fn_scope:
                        modes.append("ro-dict-str-float")
                    elif "_pyds_dict_" in fn_scope or "_pyds_set_" in fn_scope:
                        modes.append("ro-dict-set-borrowed-capi")
                    if "_py_build_first_idx_" in fn_scope:
                        modes.append("loop-invariant-index-map")
                    if "# hotloop:c41_adaptive_algo_select:" in fn_scope:
                        modes.append("c41-adaptive-algo-select")
                    if "# hotloop:c43_grouped_agg_fusion:" in fn_scope:
                        modes.append("c43-grouped-agg-fusion")
                    if "# hotloop:c44_repeated_join_idx:" in fn_scope:
                        modes.append("c44-repeated-join-idx")
                    if "# hotloop:c45_streaming_bounded_red:" in fn_scope:
                        modes.append("c45-streaming-bounded-red")
                    if "# hotloop:c46_str_scan_fusion:" in fn_scope:
                        modes.append("c46-str-scan-fusion")
                    if "# hotloop:c47_layout_num_kernel:" in fn_scope:
                        modes.append("c47-layout-num-kernel")
                    if "# hotloop:c48_pure_helper_spec:" in fn_scope:
                        modes.append("c48-pure-helper-spec")
                    if "# hotloop:a68_c09_ilp4:" in fn_scope:
                        modes.append("a68-c09-ilp4")
                    if "# hotloop:a68_gen_grouped_agg:" in fn_scope:
                        modes.append("a68-gen-grouped-agg")
                    if "# hotloop:a68_tuple_list_ret:" in fn_scope:
                        modes.append("a68-tuple-list-ret")
                    if "# hotloop:a68_cond_dict_comp:" in fn_scope:
                        modes.append("a68-cond-dict-comp")
                    if "# hotloop:a69_fc_bx_inline:" in fn_scope:
                        modes.append("a69-fc-bx-inline")
                    if "# hotloop:a69_inv_scaled_thr:" in fn_scope:
                        modes.append("a69-inv-scaled-thr")
                    if "# hotloop:a69_bool_licm" in fn_scope:
                        modes.append("a69-bool-licm")
                    if "# hotloop:a69_u32_lcg:" in fn_scope:
                        modes.append("a69-u32-lcg")
                    if "# hotloop:a69_float_grouped_agg:" in fn_scope:
                        modes.append("a69-float-grouped-agg")
                    if "# hotloop:a69_weighted_grouped_int_agg:" in fn_scope:
                        modes.append("a69-weighted-grouped-int-agg")
                    if "# hotloop:a69_tuple_float_ret:" in fn_scope:
                        modes.append("a69-tuple-float-ret")
                    if "# hotloop:a70_c09_zero_safe_tag11" in fn_scope:
                        modes.append("a70-c09-tag11")
                    if "# hotloop:a70_c09_simd4_i64" in fn_scope:
                        modes.append("a70-c09-simd4-i64")
                    if "# hotloop:a70_str_float_gagg:" in fn_scope:
                        modes.append("a70-str-float-gagg")
                    if "# hotloop:a70_float_cond_dcomp:" in fn_scope:
                        modes.append("a70-float-cond-dcomp")
                    if "# hotloop:a70_str_cond_dcomp:" in fn_scope:
                        modes.append("a70-str-cond-dcomp")
                    if "_utf8_find_raw_cur(" in fn_scope or "_utf8_rfind_raw_cur(" in fn_scope:
                        modes.append("utf8-cursor-search")
                    if "var _licm_len" in fn_scope:
                        modes.append("loop-invariant-len")
                    if "var _my_m0: Int =" in fn_scope:
                        modes.append("myers-dp-fast-path")
                    if "var _rlicm_done" in fn_scope:
                        modes.append("loop-invariant-reduction")
                    if "var _pf_val" in fn_scope:
                        modes.append("prefix-sum-O(N)")
                    if "var _pfc_val" in fn_scope:
                        modes.append("prefix-count-O(N)")
                    if "# hotloop:c15_fused_comp:" in fn_scope:
                        modes.append("fused-comp-reduction")
                    if "var _ar_cnt" in fn_scope:
                        modes.append("arith-range-sum-O(1)")
                    if "var _asq_lo128" in fn_scope:
                        modes.append("arith-sum-squares-O(1)")
                    if "var _acb_lo128" in fn_scope:
                        modes.append("arith-sum-cubes-O(1)")
                    if "var _apc_st" in fn_scope:
                        modes.append("arith-periodic-count-O(1)")
                    if "_py_dict_inc_" in fn_scope or "var _dsp_hit" in fn_scope:
                        modes.append("dict-single-probe-update")
                    if "var _slicm_done" in fn_scope:
                        modes.append("loop-invariant-str-query")
                    if "var _spicm_done" in fn_scope:
                        modes.append("loop-invariant-str-pred")
                    if "var _dicm_done" in fn_scope:
                        modes.append("loop-invariant-dict-get")
                    if "var _fhist_done" in fn_scope:
                        modes.append("loop-invariant-count-hist")
                    if "_hl_kw_" in fn_scope:
                        modes.append("mojo-keyword-mangled")
                    if any("list[" in p.lower() for p in params):
                        modes.append("profitability-gated for small list inputs (use ndarray or force_native=True)")
                    item["status"] = "NATIVE_QUALIFIED"
                    item["modes"] = modes
                    item["reason"] = "Ready for native compilation." + (f" ({'; '.join(modes)})" if modes else "")
            except ASTTranspileError as e:
                any_non_native = True
                item["status"] = "UNSUPPORTED_SYNTAX"
                item["reason"] = str(e)
                item["hint"] = "Check docs/SUPPORTED_SYNTAX.md or rewrite unsupported construct outside hot loop."
            except Exception as e:
                any_non_native = True
                item["status"] = "ERROR"
                item["reason"] = f"{type(e).__name__}: {e}"
            results.append(item)

    if as_json:
        print(json.dumps({"file": target_abs, "functions": results}, indent=2))
    else:
        print(f"mojo-hotloop explain: {target_abs}")
        for r in results:
            sig = r.get("signature", "")
            print(f"  - {r['name']}{sig} (line {r['lineno']}): {r['status']}")
            print(f"      {r['reason']}")
            if r.get("hint"):
                print(f"      Hint: {r['hint']}")

    if strict and any_non_native:
        return 1
    return 0



def _run_eval(
    target_file: str,
    do_run: bool = False,
    args_json: str = "",
    iters: int = 200,
    as_json: bool = False,
    output_path: str = "",
) -> int:
    """Alpha.69 Phase M: Local-only external developer evaluation command (supports M1).

    Default mode is strictly static AST analysis (NEVER executes user code).
    Execution happens ONLY when `--run` is explicitly passed. Zero network/telemetry.
    """
    import importlib.util
    import resource
    import statistics
    import tempfile
    import time
    from ._opt_analysis import analyze_module_for_dx

    target_abs = os.path.abspath(target_file)
    if not os.path.isfile(target_abs):
        msg = f"File '{target_abs}' not found."
        print(json.dumps({"error": msg}) if as_json else f"Error: {msg}")
        return 1

    src = open(target_abs, "r", encoding="utf-8").read()
    try:
        dx = analyze_module_for_dx(src, filename=target_abs)
    except SyntaxError as e:
        err = {"file": target_abs, "syntax_error": {"line": e.lineno, "msg": e.msg}}
        print(json.dumps(err, indent=2) if as_json else f"[-] SyntaxError at line {e.lineno}: {e.msg}")
        return 1

    # Capture readiness summary without printing
    backend = MojoBackend()
    mojo_ver = backend.get_compiler_version() if backend.mojo_bin else None
    c_ext_ok = False
    try:
        from . import _fast_dispatch as _fd  # type: ignore[attr-defined]
        _ = _fd.avx2_status()
        c_ext_ok = True
    except Exception:
        pass

    report: Dict[str, Any] = {
        "schema": "hotloop-eval-v1",
        "version": __version__,
        "file": target_abs,
        "telemetry": "none (fully offline local evaluation)",
        "mode": "run_opt_in" if do_run else "static_only_not_executed",
        "environment": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "fast_dispatch_loaded": c_ext_ok,
            "mojo_version": mojo_ver,
            "storage_and_cache": _doctor_cache_summary(),
        },
        "static_analysis": dx,
        "reproducible_commands": {
            "doctor": "hotloop doctor --json",
            "explain": f"hotloop explain --json {target_abs}",
            "build": f"hotloop build --incremental --no-verify {target_abs}",
            "eval_run": f"hotloop eval --run --json {target_abs}",
        },
    }

    if do_run:
        import shutil
        run_results: List[Dict[str, Any]] = []
        parsed_cases: Dict[str, List[Any]] = {}
        if args_json:
            parsed_cases = json.loads(args_json)
        with tempfile.TemporaryDirectory(prefix="hotloop_eval_") as td:
            staged = os.path.join(td, os.path.basename(target_abs))
            shutil.copy2(target_abs, staged)
            t_b0 = time.perf_counter()
            ok, bmsg, so_path = backend.build(staged, engine="ast")
            build_ms = (time.perf_counter() - t_b0) * 1000.0
            report["build"] = {
                "success": ok,
                "build_ms": round(build_ms, 2),
                "artifact": os.path.basename(so_path) if so_path else None,
                "message": bmsg,
            }
            if ok:
                spec = importlib.util.spec_from_file_location("_hotloop_eval_user_mod", staged)
                if spec and spec.loader:
                    _mod_key = os.path.splitext(os.path.basename(staged))[0]
                    spec = importlib.util.spec_from_file_location(_mod_key, staged)
                    mod = importlib.util.module_from_spec(spec)
                    sys.modules[_mod_key] = mod
                    sys.path.insert(0, td)
                    try:
                        spec.loader.exec_module(mod)
                    finally:
                        sys.path.remove(td)
                    mod_cases = getattr(mod, "HOTLOOP_EVAL_CASES", {})
                    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    for fn_info in dx["functions"]:
                        fn_name = fn_info["name"]
                        fn_obj = getattr(mod, fn_name, None)
                        if fn_obj is None:
                            continue
                        orig = getattr(fn_obj, "_original", None)
                        sample = parsed_cases.get(fn_name) if isinstance(parsed_cases, dict) else None
                        if sample is None and isinstance(mod_cases, dict):
                            sample = mod_cases.get(fn_name)
                        if sample is None:
                            run_results.append({
                                "name": fn_name,
                                "executed": False,
                                "reason": "No sample inputs (provide --args-json or HOTLOOP_EVAL_CASES dict in file).",
                            })
                            continue
                        call_args = list(sample) if isinstance(sample, (list, tuple)) else [sample]
                        hl_val = fn_obj(*call_args)
                        py_val = orig(*call_args) if callable(orig) else hl_val
                        parity_ok = (hl_val == py_val)
                        bk = getattr(fn_obj, "_last_backend", "unknown")
                        fb = getattr(fn_obj, "_last_fallback_reason", None)
                        n_it = max(10, int(iters))
                        for _ in range(5):
                            fn_obj(*call_args)
                            if callable(orig):
                                orig(*call_args)
                        t_hl: List[float] = []
                        t_py: List[float] = []
                        for _ in range(9):
                            t0 = time.perf_counter_ns()
                            for _ in range(n_it):
                                fn_obj(*call_args)
                            t_hl.append((time.perf_counter_ns() - t0) / n_it / 1000.0)
                            if callable(orig):
                                t1 = time.perf_counter_ns()
                                for _ in range(n_it):
                                    orig(*call_args)
                                t_py.append((time.perf_counter_ns() - t1) / n_it / 1000.0)
                        hl_p50 = statistics.median(t_hl)
                        py_p50 = statistics.median(t_py) if t_py else 0.0
                        speedup = (py_p50 / hl_p50) if (hl_p50 > 0 and py_p50 > 0) else 0.0
                        saved_us = py_p50 - hl_p50
                        breakeven = int((build_ms * 1000.0) / saved_us) + 1 if saved_us > 0 else None
                        run_results.append({
                            "name": fn_name,
                            "executed": True,
                            "parity_ok": parity_ok,
                            "backend": bk,
                            "fallback_reason": fb,
                            "hotloop_p50_us": round(hl_p50, 3),
                            "hotloop_p95_us": round(sorted(t_hl)[min(len(t_hl) - 1, int(0.95 * len(t_hl)))], 3),
                            "python_p50_us": round(py_p50, 3),
                            "speedup_x": round(speedup, 3),
                            "breakeven_calls": breakeven,
                        })
                    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    report["maxrss_delta_kb"] = max(0, rss_after - rss_before)
        report["runtime_results"] = run_results

    if output_path:
        out_abs = os.path.abspath(output_path)
        with open(out_abs, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")

    if as_json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Hotloop local evaluation ({report['mode']}): {target_abs}")
        print(f"  version={__version__} python={report['environment']['python']} fast_dispatch={c_ext_ok} mojo={mojo_ver}")
        print(f"  functions={dx['function_count']} eligible={dx['eligible_count']} decorated={dx['decorated_count']}")
        for fn in dx["functions"]:
            opts = ", ".join(c["pass_id"] for c in fn["selected_optimizations"]) or "none"
            blk = ", ".join(fn["unsupported_constructs"]) or "none"
            print(f"  - {fn['name']}: eligible={fn['eligible']} passes=[{opts}] blockers=[{blk}]")
        if do_run:
            b = report.get("build", {})
            print(f"  build: ok={b.get('success')} time={b.get('build_ms')}ms")
            for rr in report.get("runtime_results", []):
                if rr.get("executed"):
                    print(f"    * {rr['name']}: parity={rr['parity_ok']} backend={rr['backend']} hl={rr['hotloop_p50_us']}us py={rr['python_p50_us']}us speedup={rr['speedup_x']}x breakeven={rr['breakeven_calls']}")
                else:
                    print(f"    * {rr['name']}: skipped ({rr.get('reason')})")
        if output_path:
            print(f"  report written: {os.path.abspath(output_path)}")
        print("  telemetry: none (fully offline)")
    return 0


def main():
    parser = argparse.ArgumentParser(
        prog="hotloop",
        description="mojo-hotloop: Accelerate Python hot loops with compiled Mojo shared libraries"
    )
    parser.add_argument(
        "-v", "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="Show program's version number and exit"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # hotloop build <file.py>
    build_parser = subparsers.add_parser("build", help="Transpile and build a hot loop shared library")
    build_parser.add_argument("files", nargs="+", help="One or more Python source files containing @hotloop functions")
    build_parser.add_argument(
        "-j", "--jobs",
        type=int,
        default=0,
        help="Parallel workers when building multiple files (default: auto up to min(files, cpu, 4))"
    )
    build_parser.add_argument(
        "--engine",
        choices=["ast", "auto"],
        default="ast",
        help="Transpilation engine: 'ast' (deterministic offline Python AST-to-Mojo compiler, default; 'auto' aliases 'ast')"
    )
    build_parser.add_argument(
        "--backend",
        choices=["mojo"],
        default="mojo",
        help="Target compilation backend (default: mojo)"
    )
    build_parser.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip automatic verification after build"
    )
    build_parser.add_argument(
        "--incremental",
        action="store_true",
        help="Enable dependency-local function-level incremental shard caching"
    )
    build_parser.add_argument(
        "--check-syntax", "--dry-run",
        dest="check_syntax",
        action="store_true",
        help="Perform offline AST transpilation and syntax check without invoking Mojo"
    )

    # hotloop check <file.py>
    check_parser = subparsers.add_parser("check", help="Offline syntax validation for @hotloop functions without invoking Mojo")
    check_parser.add_argument("file", help="Python source file containing the @hotloop function")

    # hotloop explain <file.py>
    explain_parser = subparsers.add_parser("explain", help="Inspect per-function native qualification, fallback reasons, and optimization hints")
    explain_parser.add_argument("file", help="Python source file to inspect")
    explain_parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    explain_parser.add_argument("--strict", action="store_true", help="Exit non-zero if any function cannot run natively")

    # hotloop doctor
    doctor_parser = subparsers.add_parser("doctor", help="Check Python ABI, C dispatch extension, AVX2, and Mojo toolchain readiness")
    analyze_parser = subparsers.add_parser("analyze", help="Static AST analysis of @hotloop eligibility, optimizations, and blockers (never executes user code)")
    analyze_parser.add_argument("file", help="Python source file to analyze statically")
    analyze_parser.add_argument("--json", action="store_true", help="Emit JSON report")
    eval_parser = subparsers.add_parser("eval", help="Local offline developer evaluation report (static-only unless --run is passed)")
    eval_parser.add_argument("file", help="Python source file to evaluate")
    eval_parser.add_argument("--run", action="store_true", help="Opt in to compiling and executing the file in an isolated temp directory")
    eval_parser.add_argument("--args-json", default="", help="JSON mapping {func_name: [arg0, ...]} for --run benchmarks")
    eval_parser.add_argument("--iters", type=int, default=200, help="Warm iterations per timing batch (default: 200)")
    eval_parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    eval_parser.add_argument("--output", default="", help="Write evaluation JSON report to path")
    doctor_parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    doctor_parser.add_argument("--strict", action="store_true", help="Exit non-zero unless native build and dispatch runtime are fully ready")

    args = parser.parse_args()

    if args.command == "analyze":
        import json as _json_a
        from ._opt_analysis import analyze_module_for_dx
        _af = os.path.abspath(args.file)
        if not os.path.isfile(_af):
            print(f"[-] File not found: {_af}", file=sys.stderr)
            return 1
        _src_a = open(_af, encoding="utf-8").read()
        _rep = analyze_module_for_dx(_src_a, filename=_af)
        if args.json:
            print(_json_a.dumps(_rep, indent=2))
        else:
            print(f"Static analysis (no user code executed): {_af}")
            print(f"  functions={_rep['function_count']} eligible={_rep['eligible_count']} decorated={_rep['decorated_count']}")
            for _fn in _rep["functions"]:
                _opts = ", ".join(c["pass_id"] for c in _fn["selected_optimizations"]) or "none"
                _blk = ", ".join(_fn["unsupported_constructs"]) or "none"
                _deps = ", ".join(_fn.get("compile_dependencies", [])) or "none"
                _rej = len(_fn.get("rejected_optimizations", []))
                print(f"  - {_fn['name']} (L{_fn['lineno']}): eligible={_fn['eligible']} (static-only) decorated={_fn['decorated']} passes=[{_opts}] rejected={_rej} deps=[{_deps}] ws={_fn['estimated_workspace_bytes']}B blockers=[{_blk}]")
                for _sg in _fn["suggestions"]:
                    print(f"      hint: {_sg}")
        return 0
    if args.command == "eval":
        sys.exit(_run_eval(args.file, do_run=args.run, args_json=args.args_json, iters=args.iters, as_json=args.json, output_path=args.output))

    if args.command == "doctor":
        sys.exit(_run_doctor(as_json=args.json, strict=args.strict))

    if args.command == "explain":
        sys.exit(_run_explain(args.file, as_json=args.json, strict=args.strict))

    if args.command == "check" or (args.command == "build" and getattr(args, "check_syntax", False)):
        target_file = os.path.abspath(args.file if args.command == "check" else args.files[0])
        if not os.path.isfile(target_file):
            print(f"Error: File '{target_file}' not found.")
            sys.exit(1)

        print(f"[*] mojo-hotloop checking syntax for '{target_file}' (offline AST engine)")
        try:
            with open(target_file, "r", encoding="utf-8") as f:
                source = f.read()
            from .ast_transpiler import transpile_python_to_mojo, ASTTranspileError
            transpile_python_to_mojo(source, mod_name="check_target")
            print("[+] Syntax check PASSED: All @hotloop functions are compatible")
            sys.exit(0)
        except ASTTranspileError as e:
            print(f"[-] Syntax check FAILED:\nASTTranspileError: {e}")
            sys.exit(1)
        except SyntaxError as e:
            print(f"[-] Syntax check FAILED:\nSyntaxError at line {e.lineno}: {e.msg}")
            sys.exit(1)
        except Exception as e:
            print(f"[-] Syntax check FAILED:\n{type(e).__name__}: {e}")
            sys.exit(1)

    if args.command == "build":
        # Normalize and deduplicate target paths while preserving order.
        raw_targets = [os.path.abspath(f) for f in args.files]
        target_files = []
        _seen_real = set()
        for tf in raw_targets:
            if not os.path.isfile(tf):
                print(f"Error: File '{tf}' not found.")
                sys.exit(1)
            rp = os.path.realpath(tf)
            if rp not in _seen_real:
                _seen_real.add(rp)
                target_files.append(tf)

        if args.backend != "mojo":
            print(f"Error: Unsupported backend '{args.backend}'")
            sys.exit(1)

        def _build_one(tf: str):
            b = MojoBackend()
            _use_inc = bool(getattr(args, "incremental", False)) or os.environ.get("HOTLOOP_INCREMENTAL", "").strip().lower() in ("1", "true", "yes")
            if _use_inc and args.engine == "ast" and args.backend == "mojo":
                from ._incremental_cache import build_incremental
                _r = build_incremental(tf, backend=b)
                return tf, (_r["success"], _r["message"], _r["artifact"])
            return tf, b.build(tf, engine=args.engine)

        if len(target_files) == 1:
            target_file = target_files[0]
            print(f"[*] mojo-hotloop building '{target_file}' using engine='{args.engine}', backend='{args.backend}'")
            _, (ok, msg, so_path) = _build_one(target_file)
            if not ok:
                print(f"[-] Build FAILED:\n{msg}")
                sys.exit(1)
            print(f"[+] Build SUCCESS: {msg}")
            if so_path:
                print(f"    Artifact: {so_path}")
        else:
            from concurrent.futures import ThreadPoolExecutor
            # Group targets sharing the same parent directory so they build sequentially
            # without racing on fast.mojo / fast.so / fast.hotloop_manifest.json.
            dir_groups = {}
            for tf in target_files:
                dkey = os.path.dirname(os.path.realpath(tf))
                dir_groups.setdefault(dkey, []).append(tf)
            groups = list(dir_groups.values())
            jobs = args.jobs if args.jobs > 0 else min(len(groups), max(1, os.cpu_count() or 1), 4)
            print(f"[*] mojo-hotloop building {len(target_files)} files across {len(groups)} dir(s) with {jobs} worker(s) (engine='{args.engine}', backend='{args.backend}')")

            def _build_group(grp):
                return [_build_one(tf) for tf in grp]

            with ThreadPoolExecutor(max_workers=jobs) as pool:
                grouped_results = list(pool.map(_build_group, groups))
            by_file = {tf: res for grp in grouped_results for tf, res in grp}
            build_results = [(tf, by_file[tf]) for tf in target_files]
            failed = False
            for target_file, (ok, msg, so_path) in build_results:
                if not ok:
                    print(f"[-] Build FAILED for '{target_file}':\n{msg}")
                    failed = True
                else:
                    print(f"[+] Build SUCCESS ({target_file}): {msg}")
                    if so_path:
                        print(f"    Artifact: {so_path}")
            if failed:
                sys.exit(1)

        # Verification step if verify.py is present
        if not args.no_verify:
            for target_file in target_files:
                target_dir = os.path.dirname(target_file)
                verify_script = os.path.join(target_dir, "verify.py")
                if os.path.isfile(verify_script):
                    print(f"[*] Running isolated verification suite: {verify_script}")
                    v_proc = subprocess.run([sys.executable, verify_script], capture_output=False)
                    if v_proc.returncode != 0:
                        print(f"[-] Verification FAILED (exit code {v_proc.returncode})")
                        sys.exit(v_proc.returncode)
                    else:
                        print("[+] Verification PASSED (0 mismatches)")

        print("[✓] Done.")

if __name__ == "__main__":
    main()
