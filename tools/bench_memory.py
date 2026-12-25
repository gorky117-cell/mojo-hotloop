#!/usr/bin/env python3
"""Permanent reproducible memory benchmark framework for Mojo Hotloop (Phase E).

Measures SEPARATELY (never conflating tracemalloc with process RSS or native heap):
- Process baseline RSS, Private/PSS (via /proc/self/smaps_rollup when available)
- Import-time RSS delta
- Native artifact footprint (fast.mojo bytes, fast.so bytes)
- Warmup vs steady-state Python allocations (tracemalloc after warmup + gc.collect() + reset_peak())
- glibc native heap deltas via mallinfo2() (arena, uordblks, hblkhd, fordblks)
- Retained memory across repeated invocations (1x -> 5x)
- Peak compile RSS (via subprocess resource.getrusage RUSAGE_CHILDREN)
"""
from __future__ import annotations

import argparse
import ctypes
import gc
import importlib.util
import json
import pathlib
import resource
import subprocess
import sys
import tempfile
import time
import tracemalloc
import numpy as np


class _Mallinfo2(ctypes.Structure):
    _fields_ = [
        (nm, ctypes.c_size_t)
        for nm in (
            "arena", "ordblks", "smblks", "hblks", "hblkhd",
            "usmblks", "fsmblks", "uordblks", "fordblks", "keepcost",
        )
    ]


def _read_mallinfo2() -> dict[str, int]:
    try:
        libc = ctypes.CDLL("libc.so.6")
        libc.mallinfo2.restype = _Mallinfo2
        mi = libc.mallinfo2()
        return {
            "arena_bytes": int(mi.arena),
            "uordblks_bytes": int(mi.uordblks),
            "hblkhd_bytes": int(mi.hblkhd),
            "fordblks_bytes": int(mi.fordblks),
        }
    except Exception:
        return {"arena_bytes": -1, "uordblks_bytes": -1, "hblkhd_bytes": -1, "fordblks_bytes": -1}


def _read_mem_kb() -> dict[str, int]:
    out = {"rss_kb": 0, "pss_kb": 0, "private_clean_kb": 0, "private_dirty_kb": 0}
    try:
        for ln in pathlib.Path("/proc/self/status").read_text().splitlines():
            if ln.startswith("VmRSS:"):
                out["rss_kb"] = int(ln.split()[1])
    except OSError:
        pass
    try:
        for ln in pathlib.Path("/proc/self/smaps_rollup").read_text().splitlines():
            parts = ln.split()
            if ln.startswith("Pss:"):
                out["pss_kb"] = int(parts[1])
            elif ln.startswith("Private_Clean:"):
                out["private_clean_kb"] = int(parts[1])
            elif ln.startswith("Private_Dirty:"):
                out["private_dirty_kb"] = int(parts[1])
    except OSError:
        pass
    return out


def _workload_specs(repo: pathlib.Path) -> list[dict]:
    xs_f = np.linspace(0.0, 10.0, 4096)
    ys_f = np.linspace(-5.0, 5.0, 4096)
    zs_f = np.linspace(1.0, 20.0, 4096)
    lats = np.linspace(12.0, 14.0, 4096)
    lons = np.linspace(77.0, 79.0, 4096)
    pdf_txt = "Line one with hy-\nphen  spacing\f page two.  " * 200
    pii_txt = "Contact user@example.com or +919876543210 PAN ABCDE1234F card 4111-1111-1111-1111. " * 120
    rag_txt = "Paragraph sentence with café token and structured context data. " * 400
    cands = [f"document_{i:04d}_receipt" for i in range(64)]
    arr_np = np.linspace(1.0, 5.0, 4096)
    return [
        {"name": "quant_backtest", "path": str(repo / "examples/quant_backtest/original.py"), "fn": "stateful_trailing_backtest", "args": (5000, 100.0, 0.02, 0.001), "force": False, "iters": 200},
        {"name": "ar_spatial", "path": str(repo / "examples/ar_spatial/original.py"), "fn": "find_closest_point_to_ray", "args": (xs_f, ys_f, zs_f, 0.0, 0.0, 0.0, 1.0, 0.5, 2.0), "force": False, "iters": 200},
        {"name": "geo_distance", "path": str(repo / "examples/geo_distance/original.py"), "fn": "accumulate_haversine_distance", "args": (lats, lons), "force": False, "iters": 200},
        {"name": "pdf_cleaner", "path": str(repo / "examples/pdf_cleaner/original.py"), "fn": "clean_pdf_text", "args": (pdf_txt,), "force": False, "iters": 200},
        {"name": "pii_scrubber", "path": str(repo / "examples/pii_scrubber/original.py"), "fn": "scrub_pii", "args": (pii_txt,), "force": False, "iters": 200},
        {"name": "ocr_matcher", "path": str(repo / "examples/ocr_matcher/original.py"), "fn": "find_closest_match", "args": ("document_0017_reciept", cands, 3), "force": True, "iters": 200},
        {"name": "rag_chunker", "path": str(repo / "examples/rag_chunker/original.py"), "fn": "chunk_document", "args": (rag_txt, 256, 32), "force": False, "iters": 200},
        {"name": "numpy_vector", "path": str(repo / "examples/numpy_vector/original.py"), "fn": "exponential_decay_filter", "args": (arr_np, 0.15), "force": False, "iters": 200},
    ]


def _measure_one(spec: dict) -> dict:
    p = pathlib.Path(spec["path"])
    ex_dir = p.parent
    so_bytes = (ex_dir / "fast.so").stat().st_size if (ex_dir / "fast.so").exists() else 0
    mojo_bytes = (ex_dir / "fast.mojo").stat().st_size if (ex_dir / "fast.mojo").exists() else 0

    sp = importlib.util.spec_from_file_location(f"mem_{spec['name']}", str(p))
    mod = importlib.util.module_from_spec(sp)
    sys.modules[sp.name] = mod
    sp.loader.exec_module(mod)
    fn = getattr(mod, spec["fn"])
    orig = fn._original
    if spec["force"]:
        fn._force_native = True

    args = spec["args"]
    # Warmup phase (metadata & native cache initialization excluded from steady-state)
    for _ in range(5):
        fn(*args)
        orig(*args)
    gc.collect()
    backend = fn._last_backend

    def _tm(call, iters):
        tracemalloc.start()
        # Extra unmeasured call ensures dispatch lazy state is warmed under tracemalloc
        _ = call(*args)
        gc.collect()
        tracemalloc.reset_peak()
        snap0 = tracemalloc.take_snapshot()
        c0, _ = tracemalloc.get_traced_memory()
        t0 = time.perf_counter_ns()
        for _ in range(iters):
            _ = call(*args)
        t1 = time.perf_counter_ns()
        cur, peak = tracemalloc.get_traced_memory()
        snap1 = tracemalloc.take_snapshot()
        stats = snap1.statistics("lineno")
        alloc_cnt = sum(s.count for s in stats)
        pos_diff = sum(d.size_diff for d in snap1.compare_to(snap0, "lineno") if d.size_diff > 0)
        tracemalloc.stop()
        return {
            "start_cur_bytes": c0,
            "cur_bytes": cur,
            "net_retained_bytes": cur - c0,
            "peak_bytes": peak,
            "transient_above_start_bytes": max(0, peak - c0),
            "positive_diff_bytes": pos_diff,
            "live_alloc_blocks": alloc_cnt,
            "us_per_call_under_tm": round(((t1 - t0) / iters) / 1000.0, 3),
        }

    tm_hl_1 = _tm(fn, 1)
    tm_py_1 = _tm(orig, 1)
    tm_hl_20 = _tm(fn, 20)
    tm_py_20 = _tm(orig, 20)

    # Steady-state RSS + glibc native heap (NO tracemalloc overhead)
    gc.collect()
    m0 = _read_mem_kb()
    nh0 = _read_mallinfo2()
    for _ in range(spec["iters"]):
        _ = fn(*args)
    m1 = _read_mem_kb()
    nh1 = _read_mallinfo2()
    for _ in range(spec["iters"] * 4):
        _ = fn(*args)
    m2 = _read_mem_kb()
    nh2 = _read_mallinfo2()

    return {
        "name": spec["name"],
        "backend": backend,
        "fast_mojo_bytes": mojo_bytes,
        "fast_so_bytes": so_bytes,
        "tracemalloc_hl_1call": tm_hl_1,
        "tracemalloc_py_1call": tm_py_1,
        "tracemalloc_hl_20calls": tm_hl_20,
        "tracemalloc_py_20calls": tm_py_20,
        "native_heap_delta_1x_to_5x_bytes": (nh2["uordblks_bytes"] - nh1["uordblks_bytes"]) if nh1["uordblks_bytes"] >= 0 else -1,
        "native_mmap_delta_1x_to_5x_bytes": (nh2["hblkhd_bytes"] - nh1["hblkhd_bytes"]) if nh1["hblkhd_bytes"] >= 0 else -1,
        "native_heap_uordblks_end_bytes": nh2["uordblks_bytes"],
        "rss_before_kb": m0["rss_kb"],
        "rss_after_1x_kb": m1["rss_kb"],
        "rss_after_5x_kb": m2["rss_kb"],
        "rss_delta_1x_to_5x_kb": m2["rss_kb"] - m1["rss_kb"],
        "pss_after_5x_kb": m2["pss_kb"],
        "private_after_5x_kb": m2["private_clean_kb"] + m2["private_dirty_kb"],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", required=True)
    ap.add_argument("--measure-compile-rss", action="store_true")
    args = ap.parse_args()

    repo = pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(repo))

    base_mem = _read_mem_kb()
    import hotloop  # noqa: F401
    imp_mem = _read_mem_kb()

    rows = []
    for spec in _workload_specs(repo):
        code = (
            "import json, sys; sys.path.insert(0, " + repr(str(repo)) + "); "
            "sys.path.insert(0, " + repr(str(repo / 'tools')) + "); "
            "import bench_memory as bm; "
            "spec = [s for s in bm._workload_specs(bm.pathlib.Path(" + repr(str(repo)) + ")) if s['name']==" + repr(spec["name"]) + "][0]; "
            "print('JSON:' + json.dumps(bm._measure_one(spec)))"
        )
        p = subprocess.run([sys.executable, "-c", code], cwd=str(repo), capture_output=True, text=True, check=True)
        jln = [ln[5:] for ln in p.stdout.splitlines() if ln.startswith("JSON:")][-1]
        r = json.loads(jln)
        rows.append(r)
        print(
            f"  {r['name']:16s} b={r['backend']:6s} so={r['fast_so_bytes']:7d}B "
            f"tm1_hl_tr={r['tracemalloc_hl_1call']['transient_above_start_bytes']:7d}B "
            f"tm1_py_tr={r['tracemalloc_py_1call']['transient_above_start_bytes']:7d}B "
            f"nh_d={r['native_heap_delta_1x_to_5x_bytes']:+8d}B "
            f"rss_d={r['rss_delta_1x_to_5x_kb']:+4d}KB pss={r['pss_after_5x_kb']:6d}KB"
        )

    compile_rss = None
    if args.measure_compile_rss:
        with tempfile.TemporaryDirectory(prefix="hl_cmem_") as td:
            src_p = pathlib.Path(td) / "k.py"
            src_p.write_text(
                "from hotloop import hotloop\n@hotloop\ndef f(xs: list[float]) -> float:\n    s = 0.0\n    for x in xs:\n        s += x\n    return s\n",
                encoding="utf-8",
            )
            subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(src_p)], cwd=str(repo), capture_output=True, text=True, check=True)
            ru = resource.getrusage(resource.RUSAGE_CHILDREN)
            compile_rss = {"max_rss_child_kb": ru.ru_maxrss}
            print("  compile_peak_rss_kb:", ru.ru_maxrss)

    report = {
        "head": subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
        "hotloop_version": hotloop.__version__,
        "baseline_rss_kb": base_mem["rss_kb"],
        "import_rss_kb": imp_mem["rss_kb"],
        "import_rss_delta_kb": imp_mem["rss_kb"] - base_mem["rss_kb"],
        "compile_rss": compile_rss,
        "workloads": rows,
        "note": (
            "tracemalloc tracks Python-domain allocations after warmup+gc+reset_peak(); "
            "native_heap_* comes from glibc mallinfo2() without tracemalloc active; "
            "RSS/PSS/Private come from /proc/self/{status,smaps_rollup}."
        ),
    }
    out_p = pathlib.Path(args.output)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved {out_p}")


if __name__ == "__main__":
    main()
