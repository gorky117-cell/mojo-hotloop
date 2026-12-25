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
        guidance.append(f"Detected '{mojo_ver}', whereas Alpha.35 is qualified on Mojo 1.2.0; verify toolchain compatibility before shipping artifacts.")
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
                        + "\n" + _fn_block("_sptr_", fn.name)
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
                    if "_py_build_set_from_" in fn_scope:
                        modes.append("loop-invariant-membership-set")
                    if "var _sw_val" in fn_scope:
                        modes.append("sliding-window-O(N)")
                    if "var _swc_val" in fn_scope:
                        modes.append("sliding-window-count-O(N)")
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
                    elif "_pyds_dict_" in fn_scope or "_pyds_set_" in fn_scope:
                        modes.append("ro-dict-set-borrowed-capi")
                    if "_py_build_first_idx_" in fn_scope:
                        modes.append("loop-invariant-index-map")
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
    doctor_parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    doctor_parser.add_argument("--strict", action="store_true", help="Exit non-zero unless native build and dispatch runtime are fully ready")

    args = parser.parse_args()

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
