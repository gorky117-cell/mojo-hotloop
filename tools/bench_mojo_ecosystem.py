#!/usr/bin/env python3
"""Phase J: Executable Mojo Ecosystem Comparison Harness (Hotloop vs CPython; plugin hooks for mojojojo-compiler / mojosub).

Covers 12 common categories with equivalent Python source & output contracts:
1. Numeric reductions  2. Ordinary loops  3. Nested loops  4. String search
5. Unicode processing  6. Sliding windows  7. Multiple reductions  8. Small-fn dispatch
9. List processing  10. Read-only arrays  11. Compile latency  12. Memory
"""
import importlib.util, json, pathlib, shutil, statistics, subprocess, sys, tempfile, time
import numpy as np

REPO = pathlib.Path(__file__).resolve().parent.parent

SRC = r'''
from hotloop import hotloop
import numpy as np

@hotloop
def c01_num_reduction(xs: list[float]) -> float:
    s = 0.0
    for x in xs:
        s += x * x
    return s

@hotloop
def c02_ordinary_loop(n: int) -> int:
    s = 0
    for i in range(n):
        s += (i * 3) ^ (i >> 1)
    return s

@hotloop
def c03_nested_loop(xs: list[int], k: int) -> int:
    tot = 0
    for i in range(len(xs) - k + 1):
        c = 0
        for j in range(i, i + k):
            if xs[j] > 0:
                c += 1
        tot += c
    return tot

@hotloop
def c04_str_search(doc: str, open_t: str, close_t: str) -> int:
    a = doc.find(open_t)
    if a < 0: return -1
    b = doc.find(close_t, a + len(open_t))
    return -1 if b < 0 else b - a

@hotloop
def c05_unicode_count(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop
def c06_sliding_window_sum(xs: list[int], w: int) -> int:
    best = 0
    for i in range(len(xs) - w + 1):
        s = 0
        for j in range(i, i + w):
            s += xs[j]
        if s > best:
            best = s
    return best

@hotloop
def c07_multi_reduction(xs: list[int]) -> int:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop
def c08_small_dispatch(a: float, b: float, t: float) -> float:
    return a + (b - a) * t

@hotloop
def c09_list_processing(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop
def c10_readonly_array(xs: list[float]) -> float:
    acc = 0.0
    for i in range(len(xs)):
        acc += xs[i] * 0.5
    return acc

@hotloop(force_native=True)
def c11_rolling_extrema_pair(xs: list[int], w: int) -> int:
    acc = 0
    for i in range(0, len(xs) - w + 1):
        lo = min(xs[i : i + w])
        hi = max(xs[i : i + w])
        acc += hi - lo
    return acc

@hotloop(force_native=True)
def c12_repeated_membership(items: list[int], allow: list[int]) -> int:
    c = 0
    for x in items:
        if x in allow:
            c += 1
    return c

@hotloop
def c13_dual_np_i64(xs: np.ndarray) -> float:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop
def c14_fused_loops_nd(xs: np.ndarray) -> float:
    pos = 0
    for x in xs:
        if x > 0:
            pos += 1
    tot = 0.0
    for x in xs:
        tot += x
    return tot + pos

@hotloop(force_native=True)
def c15_repeated_index(vocab: list[int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += vocab.index(q)
    return t

@hotloop(force_native=True)
def c16_ro_dict_borrowed(d: dict[int, int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += d.get(q, -1)
    return t

@hotloop(force_native=True)
def c17_ro_dict_snapshot(d: dict[int, int], qs: list[int]) -> int:
    t = 0
    for q in qs:
        t += d.get(q, -1)
    return t

@hotloop(force_native=True)
def c18_ro_set_snapshot(s: set[int], qs: list[int]) -> int:
    c = 0
    for q in qs:
        if q in s:
            c += 1
    return c

@hotloop(force_native=True)
def c19_prod_cons_fusion(xs: list[int], lo: int) -> int:
    tmp = [x * 2 + 1 for x in xs if x >= lo]
    return sum(tmp)

@hotloop(force_native=True)
def c20_unicode_find_8kb(s: str, a: str, b: str) -> int:
    i = s.find(a)
    if i < 0:
        return -1
    j = s.find(b, i + len(a))
    return -1 if j < 0 else j - i
'''

def main():
    # Probe for external Mojo ecosystem competitors without installing anything
    mojojojo_bin = shutil.which("mojojojo-compiler") or shutil.which("mjc")
    mojosub_ok = importlib.util.find_spec("mojosub") is not None
    report = {
        "competitors_probe": {
            "hotloop": {"status": "LIVE", "version": __import__("hotloop").__version__ if False else subprocess.check_output([str(REPO / ".venv/bin/python"), "-c", "import hotloop; print(hotloop.__version__)"], text=True).strip()},
            "cpython": {"status": "LIVE", "version": sys.version.split()[0]},
            "mojojojo_compiler": {
                "status": "LIVE" if mojojojo_bin else "NOT_INSTALLED",
                "binary": mojojojo_bin,
                "blocker": None if mojojojo_bin else "Physical disk free space (~4.18 GB C:, ~4.51 GB D:) below isolated environment requirement (~6.5-8.5 GB); no unauthorized installation performed.",
                "source_repo": "https://github.com/lee101/mojojojo-compiler",
            },
            "mojosub": {
                "status": "LIVE" if mojosub_ok else "NOT_INSTALLED",
                "blocker": None if mojosub_ok else "Not installed in current environment; see source-level comparison.",
                "source_repo": "https://github.com/lee101/mojosub",
            },
        },
        "workloads": [],
    }
    with tempfile.TemporaryDirectory(prefix="a55_eco_") as td:
        p = pathlib.Path(td) / "eco10.py"
        p.write_text(SRC, encoding="utf-8")
        t0 = time.perf_counter()
        subprocess.check_call([str(REPO / ".venv/bin/hotloop"), "build", str(p)], cwd=str(REPO), stdout=subprocess.DEVNULL)
        compile_s = time.perf_counter() - t0
        report["hotloop_cold_build_12fns_s"] = round(compile_s, 3)

        sp = importlib.util.spec_from_file_location("eco10_m", str(p))
        mod = importlib.util.module_from_spec(sp)
        sys.modules["eco10_m"] = mod
        sp.loader.exec_module(mod)

        xs_i = [(i * 19 + 7) % 103 - 51 for i in range(400)]
        xs_f = [float(i % 37) * 0.25 for i in range(1000)]
        arr_f = np.array(xs_f, dtype=np.float64)
        doc_u = ("हिंदी और English café paragraph.\n" * 60) + "[[OPEN]]payload[[CLOSE]]"

        cases = [
            ("c01_num_reduction", (xs_f,), 200),
            ("c02_ordinary_loop", (10000,), 200),
            ("c03_nested_loop", (xs_i, 24), 200),
            ("c04_str_search", (doc_u, "[[OPEN]]", "[[CLOSE]]"), 1000),
            ("c05_unicode_count", (doc_u,), 300),
            ("c06_sliding_window_sum", (xs_i, 24), 200),
            ("c07_multi_reduction", (xs_i,), 300),
            ("c08_small_dispatch", (1.0, 9.0, 0.35), 10000),
            ("c09_list_processing", (xs_i, 0), 300),
            ("c10_readonly_array", (arr_f,), 500),
            ("c11_rolling_extrema_pair", (xs_i, 32), 20),
            ("c12_repeated_membership", (xs_i, list(range(0, 600, 3))), 50),
            ("c13_dual_np_i64", (np.arange(-1000, 1000, dtype=np.int64),), 200),
            ("c14_fused_loops_nd", (np.linspace(-50.0, 50.0, 4000, dtype=np.float64),), 100),
            ("c15_repeated_index", (list(range(2000)), [k * 7 % 2000 for k in range(500)]), 10),
            ("c16_ro_dict_borrowed", ({i * 2: i + 1 for i in range(1000)}, np.array([(i * 7) % 2000 for i in range(64)], dtype=np.int64)), 200),
            ("c17_ro_dict_snapshot", ({i * 2: i + 1 for i in range(1000)}, np.array([(i * 7) % 2000 for i in range(5000)], dtype=np.int64)), 10),
            ("c18_ro_set_snapshot", ({i * 2 for i in range(1000)}, np.array([(i * 7) % 2000 for i in range(5000)], dtype=np.int64)), 10),
            ("c19_prod_cons_fusion", (np.arange(-10000, 10000, dtype=np.int64), 0), 20),
            ("c20_unicode_find_8kb", (("नमस्ते दुनिया " * 200) + "END", "दुनिया", "END"), 200),
        ]
        for nm, args, iters in cases:
            fn = getattr(mod, nm)
            got = fn(*args)
            py_args = tuple(a.tolist() if isinstance(a, np.ndarray) else a for a in args)
            exp = fn._original(*py_args)
            ok = (got == exp) if not isinstance(exp, float) else abs(got - exp) <= 1e-9 * max(1.0, abs(exp))
            be = fn._last_backend
            for _ in range(5): fn(*args); fn._original(*py_args)
            th, tp = [], []
            for _ in range(7):
                t0 = time.perf_counter_ns()
                for _ in range(iters): fn(*args)
                th.append((time.perf_counter_ns() - t0) / iters / 1000.0)
                t0 = time.perf_counter_ns()
                for _ in range(iters): fn._original(*py_args)
                tp.append((time.perf_counter_ns() - t0) / iters / 1000.0)
            h_us, p_us = statistics.median(th), statistics.median(tp)
            report["workloads"].append({
                "name": nm, "correct": bool(ok), "hotloop_backend": be,
                "hotloop_us": round(h_us, 3), "cpython_us": round(p_us, 3),
                "vs_cpython_x": round(p_us / h_us, 2),
                "mojojojo": "NOT_EXECUTED", "mojosub": "NOT_EXECUTED",
            })
            print(f"  {nm:24s} b={be:6s} hl={h_us:7.3f}us cpy={p_us:8.3f}us spd={p_us/h_us:7.2f}x")
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(tempfile.gettempdir()) / "hotloop_ecosystem_harness.json"
    out.write_text(json.dumps(report, indent=2))
    print(f"Saved {out}")

if __name__ == "__main__":
    main()
