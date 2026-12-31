"""Alpha.61 Phase J: 32 frozen unfamiliar developer workloads (u61_01..u61_32; 568 -> 600 cumulative internal holdouts).

u61_21..u61_32 form the 12-function untouched evaluation slice frozen prior to final tuning.
Internal holdouts do NOT constitute independent external M1 developer validation.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

MOD_SRC = '''
from hotloop import hotloop
import numpy as np

@hotloop
def u61_01_bitwise_lin_accum(n: int) -> int:
    acc = 0
    for i in range(n):
        acc += (i * 5) ^ (i >> 2)
    return acc

@hotloop
def u61_02_shift_xor_checksum(n: int) -> int:
    chk = 0
    for i in range(n):
        chk += (i & 255) + (i >> 3)
    return chk

@hotloop
def u61_03_masked_step_sum(n: int) -> int:
    tot = 0
    for i in range(n):
        tot += (i * 2) | (i & 7)
    return tot

@hotloop
def u61_04_cond_range_sum(n: int, lo: int) -> int:
    s = 0
    for i in range(n):
        if i >= lo:
            s += i * 3
    return s

@hotloop(force_native=True)
def u61_05_sku_price_lookup(prices: dict[str, float], cart: list[str]) -> float:
    total = 0.0
    for item in cart:
        total += prices.get(item, 0.0)
    return total

@hotloop
def u61_06_log_level_freq(levels: list[str], queries: list[str]) -> int:
    tot = 0
    for q in queries:
        c = 0
        for lv in levels:
            if lv == q:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def u61_07_int_bucket_lookup(buckets: dict[int, float], ids: list[int]) -> float:
    acc = 0.0
    for k in ids:
        acc += buckets.get(k, -1.5)
    return acc

@hotloop
def u61_08_dict_neg_mut_local(d: dict[str, int], keys: list[str]) -> int:
    d["__mut__"] = 99
    acc = 0
    for k in keys:
        acc += d.get(k, 0)
    return acc

@hotloop
def u61_09_devanagari_cp_count(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) >= 2304:
            c += 1
    return c

@hotloop
def u61_10_hinglish_nonascii(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop
def u61_11_ascii_byte_count(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) <= 127:
            c += 1
    return c

@hotloop
def u61_12_nul_char_count(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) == 0:
            c += 1
    return c

@hotloop
def u61_13_gen_nonascii_count(s: str) -> int:
    return sum(1 for ch in s if ord(ch) >= 128)

@hotloop
def u61_14_doc_marker_span(doc: str, a: str, b: str) -> int:
    i = doc.find(a)
    if i < 0:
        return -1
    j = doc.find(b, i + len(a))
    return -1 if j < 0 else j - i

@hotloop(force_native=True)
def u61_15_inv_reconcile(stock: dict[str, int], orders: list[str]) -> int:
    matched = 0
    for sku in orders:
        if sku in stock:
            matched += stock[sku]
    return matched

@hotloop
def u61_16_dup_code_count(codes: list[int], probe: list[int]) -> int:
    tot = 0
    for p in probe:
        c = 0
        for x in codes:
            if x == p:
                c += 1
        tot += c
    return tot

@hotloop
def u61_17_bool_flag_freq(flags: list[bool], qs: list[bool]) -> int:
    tot = 0
    for q in qs:
        c = 0
        for f in flags:
            if f == q:
                c += 1
        tot += c
    return tot

@hotloop
def u61_18_threshold_pos_sum(xs: list[int], thr: int) -> int:
    s = 0
    for x in xs:
        if x > thr:
            s += x
    return s

@hotloop
def u61_19_filtered_sq_sum(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop(force_native=True)
def u61_20_rolling_sum_sq_pow2(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(i, i + w):
            v = xs[j]
            s += v
            sq += v ** 2
        acc += sq - s
    return acc

@hotloop
def u61_21_nested_comp_grid_sum(n: int, m: int) -> int:
    return sum([i * j for i in range(n) for j in range(m)])

@hotloop
def u61_22_gen_expr_filtered_sum(xs: list[int], lo: int) -> int:
    return sum(x * 3 + 2 for x in xs if x >= lo)

@hotloop
def u61_23_gen_expr_any_thresh(xs: list[int], thr: int) -> bool:
    return any(x > thr for x in xs)

@hotloop(force_native=True)
def u61_24_prod_cons_affine_sum(xs: list[int], thr: int) -> int:
    tmp = [x * 5 - 3 for x in xs if x > thr]
    return sum(tmp)

@hotloop
def u61_25_dual_float_count_fusion(xs: np.ndarray) -> float:
    cnt = 0
    for x in xs:
        if x > 0.0:
            cnt += 1
    tot = 0.0
    for x in xs:
        tot += x
    return tot + cnt

@hotloop
def u61_26_multi_red_span_plus_sum(xs: list[int]) -> int:
    lo = min(xs)
    hi = max(xs)
    s = sum(xs)
    return (hi - lo) + s

@hotloop
def u61_27_utf8_emoji_nonascii_gen(s: str) -> int:
    return sum(1 for ch in s if ord(ch) > 127)

@hotloop
def u61_28_range_acc_overflow_neg(n: int) -> int:
    acc = 9223372036854775800
    for i in range(n):
        acc += i * 2 + (i >> 1)
    return acc

@hotloop
def u61_29_c20_wrap_overflow_neg(xs: list[int], thr: int) -> int:
    return sum([x * x for x in xs if x > thr])

@hotloop
def u61_30_c21_shadowed_ord_neg(s: str) -> int:
    def _fake_ord(c: str) -> int:
        return 200
    ord = _fake_ord
    c = 0
    for ch in s:
        if ord(ch) > 127:
            c += 1
    return c

@hotloop
def u61_31_dict_aliasing_neg(d: dict[str, int], keys: list[str]) -> int:
    e = d
    e["z"] = 1
    return d.get(keys[0], 0)

@hotloop
def u61_32_unicode_tamil_bengali_pred(s: str) -> int:
    c = 0
    for ch in s:
        if ord(ch) > 255:
            c += 1
    return c
'''

UNTOUCHED_SLICE = [f"u61_{i:02d}" for i in range(21, 33)]


def _cases():
    import numpy as np
    xs_i = [(i * 17 + 5) % 97 - 48 for i in range(200)]
    xs_f = np.linspace(-10.0, 10.0, 256, dtype=np.float64)
    mix = "Hello नमस्ते বাংলা தமிழ் café 🚀\x00end " * 8
    return {
        "u61_01_bitwise_lin_accum": (5000,),
        "u61_02_shift_xor_checksum": (5000,),
        "u61_03_masked_step_sum": (5000,),
        "u61_04_cond_range_sum": (1000, 120),
        "u61_05_sku_price_lookup": ({f"स_{i}": float(i) * 0.25 for i in range(32)}, [f"स_{i % 40}" for i in range(128)]),
        "u61_06_log_level_freq": (["INFO", "WARN", "ERR", "DEBUG", "नमस्ते"] * 20, ["INFO", "ERR", "MISSING", "नमस्ते"]),
        "u61_07_int_bucket_lookup": ({i * 2: float(i) * 1.5 for i in range(32)}, [i % 64 for i in range(128)]),
        "u61_08_dict_neg_mut_local": ({"a": 1, "b": 2}, ["a", "__mut__"]),
        "u61_09_devanagari_cp_count": (mix,),
        "u61_10_hinglish_nonascii": (mix,),
        "u61_11_ascii_byte_count": (mix,),
        "u61_12_nul_char_count": (mix,),
        "u61_13_gen_nonascii_count": (mix,),
        "u61_14_doc_marker_span": ("prefix हिंदी [[A]]mid[[B]] tail", "[[A]]", "[[B]]"),
        "u61_15_inv_reconcile": ({f"SKU_{i}": i * 2 for i in range(32)}, [f"SKU_{i % 40}" for i in range(128)]),
        "u61_16_dup_code_count": (xs_i, [-10, 0, 5, 999]),
        "u61_17_bool_flag_freq": ([True, False, True, True, False] * 20, [True, False, True]),
        "u61_18_threshold_pos_sum": (xs_i, 0),
        "u61_19_filtered_sq_sum": (xs_i, -5),
        "u61_20_rolling_sum_sq_pow2": (xs_i[:80], 8),
        "u61_21_nested_comp_grid_sum": (25, 30),
        "u61_22_gen_expr_filtered_sum": (xs_i, -10),
        "u61_23_gen_expr_any_thresh": (xs_i, 40),
        "u61_24_prod_cons_affine_sum": (xs_i, 0),
        "u61_25_dual_float_count_fusion": (xs_f,),
        "u61_26_multi_red_span_plus_sum": (xs_i,),
        "u61_27_utf8_emoji_nonascii_gen": (mix,),
        "u61_28_range_acc_overflow_neg": (20,),
        "u61_29_c20_wrap_overflow_neg": ([10**10, 10**10, 5, -3], 0),
        "u61_30_c21_shadowed_ord_neg": ("abc",),
        "u61_31_dict_aliasing_neg": ({"a": 5, "z": 0}, ["z"]),
        "u61_32_unicode_tamil_bengali_pred": (mix,),
    }


def test_alpha61_32_unfamiliar_functions(tmp_path: Path) -> None:
    repo_root = str(Path(__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": repo_root,
        "PATH": os.path.dirname(sys.executable) + ":" + os.environ.get("PATH", ""),
    }
    tree = ast.parse(MOD_SRC)
    fn_defs = {
        n.name: ("@hotloop(force_native=True)\n" if n.name in (
            "u61_05_sku_price_lookup", "u61_07_int_bucket_lookup", "u61_15_inv_reconcile",
            "u61_20_rolling_sum_sq_pow2", "u61_24_prod_cons_affine_sum"
        ) else "@hotloop\n") + ast.get_source_segment(MOD_SRC, n)
        for n in tree.body if isinstance(n, ast.FunctionDef)
    }
    assert len(fn_defs) == 32
    cases = _cases()
    # Keep negative-control mutation/shadow functions isolated so clean functions batch-build cleanly.
    isolated_neg = {"u61_08_dict_neg_mut_local", "u61_30_c21_shadowed_ord_neg", "u61_31_dict_aliasing_neg"}
    batch_names = [k for k in fn_defs if k not in isolated_neg]
    bdir = tmp_path / "u61_batch"
    bdir.mkdir()
    bp = bdir / "u61_batch.py"
    bp.write_text("from hotloop import hotloop\nimport numpy as np\n\n" + "\n\n".join(fn_defs[k] for k in batch_names) + "\n", encoding="utf-8")
    bpr = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(bp), "--no-verify"], cwd=str(bdir), env=env, text=True, capture_output=True)
    built_fns = {}
    rejected = []
    if bpr.returncode == 0:
        sys.path.insert(0, str(bdir))
        sys.modules.pop("u61_batch", None)
        bm = __import__("u61_batch")
        for nm in batch_names:
            built_fns[nm] = (getattr(bm, nm), True)
    else:
        for nm in batch_names:
            fd = tmp_path / nm
            fd.mkdir()
            fp = fd / f"{nm}.py"
            fp.write_text(f"from hotloop import hotloop\nimport numpy as np\n\n{fn_defs[nm]}\n", encoding="utf-8")
            pr = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"], cwd=str(fd), env=env, text=True, capture_output=True)
            sys.path.insert(0, str(fd))
            sys.modules.pop(nm, None)
            fm = __import__(nm)
            built_fns[nm] = (getattr(fm, nm), pr.returncode == 0)
            if pr.returncode != 0:
                rejected.append(nm)

    for nm in sorted(isolated_neg):
        fd = tmp_path / nm
        fd.mkdir()
        fp = fd / f"{nm}.py"
        fp.write_text(f"from hotloop import hotloop\nimport numpy as np\n\n{fn_defs[nm]}\n", encoding="utf-8")
        pr = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(fp), "--no-verify"], cwd=str(fd), env=env, text=True, capture_output=True)
        sys.path.insert(0, str(fd))
        sys.modules.pop(nm, None)
        fm = __import__(nm)
        built_fns[nm] = (getattr(fm, nm), pr.returncode == 0)
        if pr.returncode != 0:
            rejected.append(nm)

    rows = []
    for nm, (fn, compiled) in built_fns.items():
        args = cases[nm]
        # Copy mutable dict arguments so _original sees identical initial input
        import copy
        orig_args = copy.deepcopy(args)
        got = fn(*copy.deepcopy(args))
        exp = fn._original(*orig_args)
        if isinstance(exp, float):
            assert abs(got - exp) <= 1e-9 * max(1.0, abs(exp)), (nm, got, exp)
        else:
            assert got == exp, (nm, got, exp)
        rows.append({"name": nm, "compiled": compiled, "backend": fn._last_backend, "parity": True})

    out_path = os.environ.get("HOTLOOP_U61_OUT")
    if out_path:
        Path(out_path).write_text(json.dumps({"total": len(rows), "rejected": rejected, "rows": rows}, indent=2) + "\n", encoding="utf-8")

    # Overflow and shadowed-ord negative controls MUST fall back safely with exact Python parity
    for neg in ("u61_28_range_acc_overflow_neg", "u61_29_c20_wrap_overflow_neg"):
        r = next(x for x in rows if x["name"] == neg)
        assert "python" in r["backend"], f"{neg} did not fall back on overflow: {r}"
    # Shadowed ord must either be rejected or match Python (returning 3, NOT 0)
    r30 = next(x for x in rows if x["name"] == "u61_30_c21_shadowed_ord_neg")
    assert r30["parity"] is True
    # Mutated dict controls must safely preserve Python semantics
    assert all(r["parity"] for r in rows)
    # Count default-native executions among clean workloads
    default_native = sum(1 for r in rows if r["backend"] == "native")
    assert default_native >= 24, f"Expected >=24 native executions across 32 holdouts, got {default_native}: {rows}"
