#!/usr/bin/env python3
"""Offline, zero-telemetry developer evaluation script for Mojo Hotloop.

Checks environment readiness (`hotloop doctor --json`), static analysis (`hotloop explain --json`),
builds and runs 4 sample workloads (numeric loop, dictionary lookup, rolling computation,
Unicode processing) — or a user-supplied `--file` — verifies correctness against `_original`,
reports backend, warm median latency, and compile time, and prints a sanitized Markdown report.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import pathlib
import platform
import statistics
import subprocess
import sys
import tempfile
import time

SAMPLE_SRC = """
from hotloop import hotloop

@hotloop
def sum_filtered_squares(xs: list[int], threshold: int) -> int:
    tmp = [x * x for x in xs if x > threshold]
    return sum(tmp)

@hotloop
def dict_lookup_total(prices: dict[int, int], items: list[int]) -> int:
    total = 0
    for item in items:
        total += prices.get(item, 0)
    return total

@hotloop
def rolling_window_sum(xs: list[int], width: int) -> int:
    n = len(xs)
    best = 0
    for i in range(0, n - width + 1):
        s = 0
        for j in range(i, i + width):
            s += xs[j]
        if s > best:
            best = s
    return best

@hotloop
def unicode_span_search(text: str, needle: str) -> int:
    return text.find(needle)
"""


def _run_cmd(args: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(args, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def _bench(fn, args: tuple, iters: int = 50, reps: int = 7) -> float:
    for _ in range(3):
        fn(*args)
    samples = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        for _ in range(iters):
            fn(*args)
        samples.append((time.perf_counter_ns() - t0) / (iters * 1000.0))
    return round(statistics.median(samples), 3)


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline Mojo Hotloop developer evaluation script (zero telemetry).")
    ap.add_argument("--file", type=pathlib.Path, default=None, help="Optional path to your own Python file with @hotloop functions.")
    ap.add_argument("--json-out", type=pathlib.Path, default=None, help="Optional path to save sanitized JSON report.")
    args = ap.parse_args()

    rc_doc, out_doc, err_doc = _run_cmd([sys.executable, "-m", "hotloop.cli", "doctor", "--json"])
    try:
        doctor = json.loads(out_doc)
    except Exception:
        doctor = {"raw_rc": rc_doc, "stderr_tail": err_doc[-300:]}

    results: dict = {
        "os": platform.platform(),
        "python": platform.python_version(),
        "doctor_rc": rc_doc,
        "doctor": {
            "status": doctor.get("status"),
            "version": doctor.get("version"),
            "runtime": doctor.get("runtime"),
            "toolchain": {
                k: (doctor.get("toolchain") or {}).get(k)
                for k in ("mojo_version", "mojo_version_qualified")
            },
        },
        "explain_rc": None,
        "build_rc": None,
        "build_seconds": None,
        "samples": [],
    }

    with tempfile.TemporaryDirectory() as td:
        target = args.file.resolve() if args.file else (pathlib.Path(td) / "m1_sample.py")
        if args.file is None:
            target.write_text(SAMPLE_SRC, encoding="utf-8")

        rc_exp, _, _ = _run_cmd([sys.executable, "-m", "hotloop.cli", "explain", "--json", str(target)])
        results["explain_rc"] = rc_exp
        t0 = time.perf_counter()
        rc_bld, _, _ = _run_cmd([sys.executable, "-m", "hotloop.cli", "build", str(target)])
        results["build_rc"] = rc_bld
        results["build_seconds"] = round(time.perf_counter() - t0, 2)

        if args.file is None and rc_bld == 0:
            import hotloop as hl
            sys.path.insert(0, td)
            try:
                spec = importlib.util.spec_from_file_location("m1_sample", target)
                assert spec and spec.loader
                mod = importlib.util.module_from_spec(spec)
                sys.modules["m1_sample"] = mod
                spec.loader.exec_module(mod)
                xs = [(i * 7) % 2500 for i in range(4000)]
                prices = {i * 2: i + 1 for i in range(1000)}
                for name, category, fn, call_args, iters in [
                    ("sum_filtered_squares", "numeric_loop", mod.sum_filtered_squares, (xs, 500), 50),
                    ("dict_lookup_total", "dict_lookup", mod.dict_lookup_total, (prices, xs), 20),
                    ("rolling_window_sum", "rolling_comp", mod.rolling_window_sum, (xs[:1000], 64), 20),
                    ("unicode_span_search", "unicode", mod.unicode_span_search, ("नमस्ते hello " * 300 + "END", "END"), 100),
                ]:
                    got = fn(*call_args)
                    exp = fn._original(*call_args)
                    info = hl.why(fn)
                    hl_us = _bench(fn, call_args, iters=iters, reps=7)
                    py_us = _bench(fn._original, call_args, iters=max(5, iters // 4), reps=5)
                    results["samples"].append({
                        "name": name,
                        "category": category,
                        "correct": got == exp,
                        "backend": getattr(fn, "_last_backend", "unknown"),
                        "fallback_reason": info.get("reason_code"),
                        "hotloop_us": hl_us,
                        "cpython_us": py_us,
                        "speedup_x": round(py_us / hl_us, 2) if hl_us > 0 else None,
                    })
            finally:
                sys.modules.pop("m1_sample", None)
                sys.path.remove(td)

    if args.json_out:
        args.json_out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("## Mojo Hotloop Developer Evaluation Report (Sanitized, Zero Telemetry)")
    print(f"- **OS:** `{results['os']}`")
    print(f"- **Python:** `{results['python']}`")
    print(f"- **Doctor (`rc={results['doctor_rc']}`):** `{json.dumps(results['doctor'])}`")
    print(f"- **Explain `rc`:** `{results['explain_rc']}` | **Build `rc`:** `{results['build_rc']}` (`{results['build_seconds']} s`)")
    if results["samples"]:
        print("\n| Sample | Category | Backend | Correct | Hotloop (µs) | CPython (µs) | Speedup |")
        print("|---|---|---|---|---:|---:|---:|")
        for s in results["samples"]:
            print(f"| `{s['name']}` | `{s['category']}` | `{s['backend']}` | `{s['correct']}` | {s['hotloop_us']} | {s['cpython_us']} | {s['speedup_x']}x |")
    print("\n> If you try Mojo Hotloop on an existing Python function, I would appreciate feedback on installation, correctness, performance, unsupported patterns and where the developer experience can improve.")
    print("\nBefore pasting into GitHub Issues, remove any confidential source code, private datasets, credentials, or local usernames/paths.")
    return 0 if results["doctor_rc"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
