"""Alpha.37 compiler intelligence tests: Pass C4 (lazy loop-invariant min/max/sum) & Pass C5 (O(N) prefix-sum)."""
import importlib.util
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import hotloop as hl

_INTEL37_SRC = '''
from hotloop import hotloop

# Pass C4: Lazy loop-invariant min/max/sum hoisting
@hotloop
def c4_int_minmax_sum_score(xs: list[int], refs: list[int]) -> int:
    total: int = 0
    for x in xs:
        total += (x - min(refs)) + (max(refs) - x) + sum(refs) + min(refs)
    return total

@hotloop
def c4_float_norm_sum(xs: list[float], base: list[float]) -> float:
    acc: float = 0.0
    for x in xs:
        span: float = max(base) - min(base)
        if span > 0.0:
            acc += (x - min(base)) / span + sum(base) * 0.001
    return acc

@hotloop
def c4_cond_empty_safe(xs: list[int], refs: list[int], check: bool) -> int:
    hits: int = 0
    for x in xs:
        if check and x > min(refs):
            hits += 1
    return hits

# Pass C4 adversarial negatives (MUST NOT emit _rlicm_done_)
@hotloop
def c4_neg_mutated_ref(xs: list[int], thresh: int) -> int:
    refs: list[int] = [1, 2, 3]
    total: int = 0
    for x in xs:
        if x > thresh:
            refs.append(x)
        total += max(refs)
    return total

@hotloop
def c4_neg_sum_with_start(xs: list[int], refs: list[int]) -> int:
    total: int = 0
    for x in xs:
        total += x + sum(refs, 10)
    return total

@hotloop
def c4_neg_min_with_default(xs: list[int], refs: list[int]) -> int:
    total: int = 0
    for x in xs:
        total += x + min(refs, default=-1)
    return total



# Pass C5: O(N) prefix-sum transformations
@hotloop
def c5_prefix_incl(vals: list[int], n: int) -> int:
    total: int = 0
    for i in range(n):
        pref: int = 0
        for j in range(i + 1):
            pref += vals[j]
        total += pref
    return total

@hotloop
def c5_prefix_excl_with_continue(vals: list[int], start: int, stop: int) -> int:
    best: int = 0
    for i in range(start, stop):
        if i % 7 == 3:
            continue
        pref: int = 0
        for j in range(0, i):
            pref = pref + vals[j]
        if pref > best:
            best = pref
    return best

@hotloop
def c5_prefix_exc_check(vals: list[int], stop: int) -> int:
    total: int = 0
    for i in range(stop):
        pref: int = 0
        for j in range(i + 1):
            pref += vals[j]
        total += pref
    return total

# Pass C5 adversarial negatives (MUST NOT emit _pf_val_)
@hotloop
def c5_neg_float_prefix(vals: list[float], n: int) -> float:
    total: float = 0.0
    for i in range(n):
        pref: float = 0.0
        for j in range(i + 1):
            pref += vals[j]
        total += pref
    return total

@hotloop
def c5_neg_stepped_prefix(vals: list[int], n: int) -> int:
    total: int = 0
    for i in range(n):
        pref: int = 0
        for j in range(0, i + 1, 2):
            pref += vals[j]
        total += pref
    return total

@hotloop
def c5_neg_leaked_j(vals: list[int], n: int) -> int:
    total: int = 0
    for i in range(n):
        pref: int = 0
        j: int = 0
        for j in range(i + 1):
            pref += vals[j]
        total += pref + j
    return total
'''


def _extract_native_fn(mojo_text: str, name: str) -> str:
    marker = f"def _native_{name}("
    i = mojo_text.find(marker)
    if i < 0:
        marker = f"def _native_return_origin_{name}("
        i = mojo_text.find(marker)
    assert i >= 0, f"missing {marker}"
    j = mojo_text.find("\ndef ", i + len(marker))
    return mojo_text[i:] if j < 0 else mojo_text[i:j]


def _load_built_module(tmp_path: Path, name: str, src: str):
    mod_file = tmp_path / f"{name}.py"
    mod_file.write_text(src, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    spec = importlib.util.spec_from_file_location(name, mod_file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha37_compiler_intelligence_and_negatives(tmp_path: Path):
    mod = _load_built_module(tmp_path, "intel37_mod", _INTEL37_SRC)
    mojo_text = (tmp_path / "fast.mojo").read_text(encoding="utf-8")

    # Codegen checks for Pass C4
    c4_int_mj = _extract_native_fn(mojo_text, "c4_int_minmax_sum_score")
    assert c4_int_mj.count("var _rlicm_done_") == 3  # min, max, sum (CSE shared min!)
    assert "_rlicm_done_" in _extract_native_fn(mojo_text, "c4_float_norm_sum")
    assert "_rlicm_done_" in _extract_native_fn(mojo_text, "c4_cond_empty_safe")
    assert "_rlicm_done_" not in _extract_native_fn(mojo_text, "c4_neg_mutated_ref")
    assert "_rlicm_done_" not in _extract_native_fn(mojo_text, "c4_neg_sum_with_start")
    assert "_rlicm_done_" not in _extract_native_fn(mojo_text, "c4_neg_min_with_default")

    # Codegen check for Pass C1 mixed-probe safety (rejected at AST level)
    from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
    with pytest.raises(ASTTranspileError, match="Incompatible membership operand"):
        transpile_python_to_mojo(
            "from hotloop import hotloop\n@hotloop\ndef f(xs: list[int], allow: list[int], fp: float) -> int:\n"
            "    h: int = 0\n    for x in xs:\n        if (x in allow) or (fp in allow):\n            h += 1\n    return h\n",
            "c1_mix_neg",
        )

    # Codegen checks for Pass C5
    assert "_pf_val_" in _extract_native_fn(mojo_text, "c5_prefix_incl")
    assert "_pf_val_" in _extract_native_fn(mojo_text, "c5_prefix_excl_with_continue")
    assert "_pf_val_" in _extract_native_fn(mojo_text, "c5_prefix_exc_check")
    assert "_pf_val_" not in _extract_native_fn(mojo_text, "c5_neg_float_prefix")
    assert "_pf_val_" not in _extract_native_fn(mojo_text, "c5_neg_stepped_prefix")
    assert "def _native_c5_neg_leaked_j(" not in mojo_text

    # Pass C4 runtime parity (list, ndarray, strided, zero-trip, conditional empty, ValueError)
    xs_i = list(range(50))
    ref_i = [(i * 13) % 37 - 10 for i in range(40)]
    assert mod.c4_int_minmax_sum_score(xs_i, ref_i) == mod.c4_int_minmax_sum_score.__wrapped__(xs_i, ref_i)
    assert hl.inspect_dispatch(mod.c4_int_minmax_sum_score)["last_backend"] == "native"
    # Zero-trip loop with EMPTY refs MUST NOT raise!
    assert mod.c4_int_minmax_sum_score([], []) == 0
    # Non-zero-trip with EMPTY refs MUST raise ValueError!
    with pytest.raises(ValueError):
        mod.c4_int_minmax_sum_score([1, 2, 3], [])
    # Conditional guard short-circuits empty min()
    assert mod.c4_cond_empty_safe([1, 2, 3, 4], [], False) == 0
    with pytest.raises(ValueError):
        mod.c4_cond_empty_safe([1, 2, 3, 4], [], True)

    # Float + NumPy contiguous & strided views
    rng = np.random.default_rng(37)
    fx = rng.normal(size=120)
    fb = rng.normal(size=80)
    fb_list = fb.tolist()
    got_f = mod.c4_float_norm_sum(fx, fb_list)
    exp_f = mod.c4_float_norm_sum.__wrapped__(fx.tolist(), fb_list)
    assert math.isclose(got_f, exp_f, rel_tol=1e-11, abs_tol=1e-11)
    assert hl.inspect_dispatch(mod.c4_float_norm_sum)["last_backend"] == "native"
    # Mixed ndarray+ndarray falls back cleanly with exact parity
    assert math.isclose(mod.c4_float_norm_sum(fx, fb), exp_f, rel_tol=1e-11, abs_tol=1e-11)
    got_fs = mod.c4_float_norm_sum(fx[::2], fb[::-2].tolist())
    exp_fs = mod.c4_float_norm_sum.__wrapped__(fx[::2].tolist(), fb[::-2].tolist())
    assert math.isclose(got_fs, exp_fs, rel_tol=1e-11, abs_tol=1e-11)

    # C4 negatives parity
    assert mod.c4_neg_mutated_ref([1, 5, 2, 9], 3) == mod.c4_neg_mutated_ref.__wrapped__([1, 5, 2, 9], 3)
    assert mod.c4_neg_sum_with_start(xs_i, ref_i) == mod.c4_neg_sum_with_start.__wrapped__(xs_i, ref_i)
    assert mod.c4_neg_min_with_default(xs_i, []) == mod.c4_neg_min_with_default.__wrapped__(xs_i, [])


    # Pass C5 runtime parity
    vals = [(i * 19) % 41 - 15 for i in range(200)]
    assert mod.c5_prefix_incl(vals, 0) == 0
    assert mod.c5_prefix_incl(vals, 1) == vals[0]
    assert mod.c5_prefix_incl(vals, 120) == mod.c5_prefix_incl.__wrapped__(vals, 120)
    assert hl.inspect_dispatch(mod.c5_prefix_incl)["last_backend"] == "native"
    assert mod.c5_prefix_excl_with_continue(vals, 0, 150) == mod.c5_prefix_excl_with_continue.__wrapped__(vals, 0, 150)
    assert mod.c5_prefix_excl_with_continue(vals, 10, 10) == 0

    np_v = np.array(vals, dtype=np.int64)[::2]
    assert mod.c5_prefix_incl(np_v, len(np_v)) == mod.c5_prefix_incl.__wrapped__(np_v.tolist(), len(np_v))

    # C5 Exception & Overflow cancellation parity
    with pytest.raises(IndexError):
        mod.c5_prefix_exc_check([1, 2, 3, 4], 10)
    huge = [2**62, 2**62, -(2**62), -(2**62), 7, 11]
    assert mod.c5_prefix_exc_check(huge, len(huge)) == mod.c5_prefix_exc_check.__wrapped__(huge, len(huge))

    # C5 negatives parity
    assert math.isclose(mod.c5_neg_float_prefix(fb.tolist(), 40), mod.c5_neg_float_prefix.__wrapped__(fb.tolist(), 40), rel_tol=1e-12)
    assert mod.c5_neg_stepped_prefix(vals, 80) == mod.c5_neg_stepped_prefix.__wrapped__(vals, 80)
    assert mod.c5_neg_leaked_j(vals, 80) == mod.c5_neg_leaked_j.__wrapped__(vals, 80)

    # Verify CLI explain attributes Pass C4 & C5 per-function
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    ex = subprocess.run([hotloop_bin, "explain", "--json", str(tmp_path / "intel37_mod.py")], capture_output=True, text=True, check=True)
    by_fn = {fn["name"]: fn.get("modes", []) for fn in json.loads(ex.stdout)["functions"]}
    assert "loop-invariant-reduction" in by_fn["c4_int_minmax_sum_score"]
    assert "prefix-sum-O(N)" not in by_fn["c4_int_minmax_sum_score"]
    assert "prefix-sum-O(N)" in by_fn["c5_prefix_incl"]
    assert "loop-invariant-reduction" not in by_fn["c5_prefix_incl"]


def test_alpha37_compiler_intel_non_avx2(tmp_path: Path):
    mod_file = tmp_path / "intel37_noavx.py"
    mod_file.write_text(_INTEL37_SRC, encoding="utf-8")
    hotloop_bin = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hotloop_bin, "build", str(mod_file)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, b.stderr
    env = dict(os.environ)
    env["HOTLOOP_NO_AVX2"] = "1"
    check_py = (
        f"import sys, numpy as np; sys.path.insert(0, {str(tmp_path)!r}); "
        "import intel37_noavx as m; "
        "assert m.c4_int_minmax_sum_score(list(range(20)), list(range(30))) == m.c4_int_minmax_sum_score.__wrapped__(list(range(20)), list(range(30))); "
        "assert m.c5_prefix_incl(list(range(60)), 60) == m.c5_prefix_incl.__wrapped__(list(range(60)), 60)"
    )
    r = subprocess.run([sys.executable, "-c", check_py], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
