# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.32 unfamiliar real-world workloads, HOTLOOP_STRICT, non-AVX2, and OOM fault-injection tests."""

from __future__ import annotations

import importlib.util
import math
import os
import shutil
import subprocess
import sys
import warnings

import pytest

from hotloop.backends.mojo import MojoBackend


UNFAMILIAR32_SRC = """
from __future__ import annotations
import math
from hotloop import hotloop

# 1. Data transformation: unannotated list + string strip/split + hoisted branch multiplier
@hotloop
def normalize_event_table(rows: list[str], threshold: int) -> int:
    vals = []
    for row in rows:
        rs = row.strip()
        if not rs or rs.startswith("#"):
            continue
        parts = rs.split(":")
        if len(parts) < 2:
            continue
        raw_v = int(parts[1].strip())
        if raw_v >= threshold:
            mult = 2
        else:
            mult = 1
        vals.append(raw_v * mult)
    return sum(vals)

# 2. Multilingual text/Unicode normalization with compound stop-word union filter
@hotloop
def clean_multilingual_tokens(docs: list[str], stop_a: list[str], stop_b: list[str]) -> int:
    stops = set(stop_a) | set(stop_b)
    kept_chars: int = 0
    for doc in docs:
        for tok in doc.strip().split():
            if tok and tok not in stops:
                kept_chars += len(tok)
    return kept_chars

# 3. Document preprocessing with auxiliary dict(zip) token weights (default native)
@hotloop
def rag_weighted_score(chunks: list[str], kw_keys: list[str], kw_vals: list[int]) -> int:
    weights = dict(zip(kw_keys, kw_vals))
    score: int = 0
    for ch in chunks:
        s = ch.strip()
        if not s:
            continue
        for w in s.split():
            score += weights.get(w, 0) + 1
    return score

# 4. Entity matching via set algebra operators & subset comparisons
@hotloop(force_native=True)
def entity_jaccard_flags(a_ids: list[int], b_ids: list[int], core_ids: list[int]) -> int:
    a = set(a_ids)
    b = set(b_ids)
    core = set(core_ids)
    inter = a & b
    uni = a | b
    sym = a ^ b
    diff = a - b
    mask: int = 0
    if core <= uni:
        mask |= 1
    if inter < uni:
        mask |= 2
    if diff.isdisjoint(b):
        mask |= 4
    if (a & b) == (b & a):
        mask |= 8
    return mask * 1000 + len(inter) * 10 + len(sym) + len(diff)

# 5. Sensor / scientific aggregation with expanded math (radians, erf, erfc, asinh, acosh, tau)
@hotloop
def sensor_erf_acosh_energy(angles_deg: list[float], gains: list[float]) -> float:
    n = min(len(angles_deg), len(gains))
    tot: float = 0.0
    for i in range(n):
        rad = math.radians(angles_deg[i])
        g = gains[i]
        if math.isfinite(rad) and math.isfinite(g) and g >= 1.0:
            tot += math.erf(rad) * math.acosh(g) + math.erfc(0.25) + math.asinh(rad) / math.tau
    return tot

# 6. Mixed-container lookup combining dict(zip) + set + hoisted branch bonus
@hotloop
def route_priority_lookup(events: list[str], vip_list: list[str], rt_keys: list[str], rt_prios: list[int], boost: bool) -> int:
    vips = set(vip_list)
    prios = dict(zip(rt_keys, rt_prios))
    total: int = 0
    for ev in events:
        parts = ev.strip().split(",")
        if len(parts) < 2:
            continue
        user = parts[0].strip()
        route = parts[1].strip()
        base = prios.get(route, 1)
        if user in vips:
            if boost:
                mult = 3
            else:
                mult = 2
        else:
            mult = 1
        total += base * mult
    return total

# 7. Business rules engine with multi-branch scalar hoisting & unannotated list return
@hotloop
def eval_underwriting_tier(scores: list[int], debt_ratios: list[float]) -> list[int]:
    n = min(len(scores), len(debt_ratios))
    tiers = []
    for i in range(n):
        sc = scores[i]
        dr = debt_ratios[i]
        if sc >= 760 and dr < 0.30:
            tier = 3
            bonus = 10
        elif sc >= 680 and dr < 0.45:
            tier = 2
            bonus = 5
        else:
            tier = 1
            bonus = 0
        tiers.append(tier * 1000 + bonus + (sc % 10))
    return tiers

# 8. CPU-bound AI token feature hashing over cleaned prompt strings
@hotloop
def tokenize_ascii_feature_hashes(prompts: list[str]) -> int:
    acc: int = 0
    for p in prompts:
        s = p.strip()
        if not s or s.startswith("[IGNORE]"):
            continue
        for tok in s.split():
            h: int = 2166136261
            for ch in tok:
                h = ((h ^ ord(ch)) * 16777619) & 0x7FFFFFFF
            acc = (acc + h) & 0x7FFFFFFF
    return acc
"""


NEG32_SRC = """
from __future__ import annotations
import math
from hotloop import hotloop

@hotloop
def neg_ceil(x: float) -> int:
    return math.ceil(x)

@hotloop
def neg_cross_set(xs: list[int], ys: list[str]) -> bool:
    return set(xs) <= set(ys)

@hotloop
def neg_set_list_le(xs: list[int], ys: list[int]) -> bool:
    return set(xs) <= ys

@hotloop
def neg_unbound_branch(flag: int) -> int:
    if flag > 0:
        v = 5
    return v

@hotloop
def neg_str_passthrough(s: str) -> str:
    return s + "!"
"""


@pytest.fixture(scope="module")
def unf32_mods(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha32_unf")
    p_pos = td / "unf32_pos.py"
    p_pos.write_text(UNFAMILIAR32_SRC, encoding="utf-8")
    ok, diag, _ = MojoBackend().build_ast(str(p_pos))
    assert ok, diag
    sp_pos = importlib.util.spec_from_file_location("unf32_pos_mod", p_pos)
    mod_pos = importlib.util.module_from_spec(sp_pos)
    sys.modules["unf32_pos_mod"] = mod_pos
    assert sp_pos.loader is not None
    sp_pos.loader.exec_module(mod_pos)

    p_neg = td / "unf32_neg.py"
    p_neg.write_text(NEG32_SRC, encoding="utf-8")
    sp_neg = importlib.util.spec_from_file_location("unf32_neg_mod", p_neg)
    mod_neg = importlib.util.module_from_spec(sp_neg)
    sys.modules["unf32_neg_mod"] = mod_neg
    assert sp_neg.loader is not None
    sp_neg.loader.exec_module(mod_neg)
    return mod_pos, mod_neg, p_pos


def test_alpha32_unfamiliar_workloads_native_and_parity(unf32_mods) -> None:
    m, mod_neg, _ = unf32_mods

    # 1. Data transformation
    rows = ["# comment", "a: 10", "b: 2", "badrow", " c : -5 "] * 8  # 40 >= 16
    assert m.normalize_event_table(rows, 5) == m.normalize_event_table._original(rows, 5)
    assert m.normalize_event_table._last_backend == "native"

    # 2. Multilingual Unicode normalization + compound stop union
    docs = ["  hello café नमस्ते 🚀 world  ", "the and नमस्ते  ", "emoji 🧪 test "] * 16
    assert m.clean_multilingual_tokens(docs, ["the", "and"], ["नमस्ते"]) == m.clean_multilingual_tokens._original(
        docs, ["the", "and"], ["नमस्ते"]
    )
    assert m.clean_multilingual_tokens._last_backend == "native"

    # 3. Document preprocessing with aux dict(zip)
    chunks = [" alpha beta gamma ", "", " delta alpha "] * 16
    assert m.rag_weighted_score(chunks, ["alpha", "delta"], [5, 10]) == m.rag_weighted_score._original(
        chunks, ["alpha", "delta"], [5, 10]
    )
    assert m.rag_weighted_score._last_backend == "native"

    # 4. Entity matching via set algebra
    assert m.entity_jaccard_flags([1, 2, 3], [2, 3, 4], [1, 4]) == m.entity_jaccard_flags._original(
        [1, 2, 3], [2, 3, 4], [1, 4]
    )
    assert m.entity_jaccard_flags._last_backend == "native"

    # 5. Sensor aggregation with expanded math
    angles = [float(i * 5) for i in range(32)]
    gains = [1.0 + 0.1 * i for i in range(32)]
    assert m.sensor_erf_acosh_energy(angles, gains) == pytest.approx(
        m.sensor_erf_acosh_energy._original(angles, gains), rel=1e-12, abs=1e-12
    )
    assert m.sensor_erf_acosh_energy._last_backend == "native"

    # 6. Mixed-container lookup
    events = ["alice, /v1/chat", "bob, /health", "alice, /health", "bad"] * 12  # 48 >= 16
    assert m.route_priority_lookup(
        events, ["alice"], ["/v1/chat", "/health"], [10, 2], True
    ) == m.route_priority_lookup._original(events, ["alice"], ["/v1/chat", "/health"], [10, 2], True)
    assert m.route_priority_lookup._last_backend == "native"

    # 7. Underwriting rules returning unannotated list
    scores = [780, 700, 620, 760] * 8  # 32 >= 8
    drs = [0.2, 0.4, 0.5, 0.35] * 8
    assert m.eval_underwriting_tier(scores, drs) == m.eval_underwriting_tier._original(scores, drs)
    assert m.eval_underwriting_tier._last_backend == "native"

    # 8. AI feature hashing
    prompts = ["[IGNORE] secret", "  explain mojo simd compiler ", "vectorized loops"] * 12
    assert m.tokenize_ascii_feature_hashes(prompts) == m.tokenize_ascii_feature_hashes._original(prompts)
    assert m.tokenize_ascii_feature_hashes._last_backend == "native"

    # Negative controls
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod_neg.neg_ceil(3.2) == 4 and mod_neg.neg_ceil._last_backend != "native"
        assert mod_neg.neg_cross_set([1], ["a"]) is False and mod_neg.neg_cross_set._last_backend != "native"
        with pytest.raises(TypeError):
            mod_neg.neg_set_list_le([1], [1])
        with pytest.raises(UnboundLocalError):
            mod_neg.neg_unbound_branch(0)
        assert mod_neg.neg_str_passthrough("abc") == "abc!"


def test_alpha32_strict_and_no_avx2_execution(unf32_mods) -> None:
    _, _, p_pos = unf32_mods
    mod_dir = str(p_pos.parent)

    # 1. Genuine HOTLOOP_NO_AVX2=1 subprocess execution across new Alpha.32 workloads
    noavx_code = (
        f"import sys, hotloop._fast_dispatch as fd\n"
        f"sys.path.insert(0, {mod_dir!r})\n"
        f"import unf32_pos as m\n"
        f"st = fd.avx2_status()\n"
        f"assert st == (1, 1, 0), st\n"
        f"docs = ['  hello café नमस्ते 🚀 world  ', 'the and नमस्ते  '] * 20\n"
        f"assert m.clean_multilingual_tokens(docs, ['the'], ['नमस्ते']) == m.clean_multilingual_tokens._original(docs, ['the'], ['नमस्ते'])\n"
        f"assert m.clean_multilingual_tokens._last_backend == 'native'\n"
        f"assert m.entity_jaccard_flags([1, 2, 3], [2, 3, 4], [1, 4]) == m.entity_jaccard_flags._original([1, 2, 3], [2, 3, 4], [1, 4])\n"
        f"assert m.entity_jaccard_flags._last_backend == 'native'\n"
        f"angles = [float(i) for i in range(16)]; gains = [1.0 + 0.1 * i for i in range(16)]\n"
        f"assert abs(m.sensor_erf_acosh_energy(angles, gains) - m.sensor_erf_acosh_energy._original(angles, gains)) < 1e-11\n"
        f"assert m.sensor_erf_acosh_energy._last_backend == 'native'\n"
    )
    env_noavx = os.environ.copy()
    env_noavx["HOTLOOP_NO_AVX2"] = "1"
    env_noavx.pop("HOTLOOP_STRICT", None)
    r_noavx = subprocess.run([sys.executable, "-c", noavx_code], env=env_noavx, capture_output=True, text=True)
    assert r_noavx.returncode == 0, f"NO_AVX2 failed:\n{r_noavx.stdout}\n{r_noavx.stderr}"

    # 2. HOTLOOP_STRICT=1 blocks surrogate and non-native fallback on unf32_pos_mod
    strict_code = (
        f"import sys\n"
        f"from hotloop.decorator import HotloopNativeExecutionError\n"
        f"sys.path.insert(0, {mod_dir!r})\n"
        f"import unf32_pos as m\n"
        f"bad_docs = ['hello \\ud800'] * 20\n"
        f"try:\n"
        f"    m.clean_multilingual_tokens(bad_docs, ['a'], ['b'])\n"
        f"    raise AssertionError('Expected HotloopNativeExecutionError for surrogate under STRICT')\n"
        f"except HotloopNativeExecutionError:\n"
        f"    pass\n"
        f"class BadList(list):\n"
        f"    pass\n"
        f"try:\n"
        f"    m.normalize_event_table(BadList(['a: 1'] * 20), 0)\n"
        f"    raise AssertionError('Expected HotloopNativeExecutionError for BadList under STRICT')\n"
        f"except HotloopNativeExecutionError:\n"
        f"    pass\n"
    )
    env_strict = os.environ.copy()
    env_strict["HOTLOOP_STRICT"] = "1"
    r_strict = subprocess.run([sys.executable, "-c", strict_code], env=env_strict, capture_output=True, text=True)
    assert r_strict.returncode == 0, f"HOTLOOP_STRICT failed:\n{r_strict.stdout}\n{r_strict.stderr}"


def test_alpha32_real_oom_fault_injection_on_unann_list_return(unf32_mods, tmp_path) -> None:
    """Inject real CPython allocator OOM during unannotated list return boxing in eval_underwriting_tier."""
    import sysconfig

    if not shutil.which("gcc"):
        return
    _, _, p_pos = unf32_mods
    c_src = tmp_path / "oom_hook32.c"
    c_src.write_text(
        r"""
#define PY_SSIZE_T_CLEAN
#include <Python.h>

static PyMemAllocatorEx g_orig_obj, g_orig_mem;
static int g_armed = 0;
static long g_countdown = -1;
static long g_fail_count = 0;

static void *wrap_malloc(size_t size, PyMemAllocatorEx *orig) {
    if (g_armed && size > 0) {
        if (g_countdown == 0) { g_armed = 0; g_fail_count++; return NULL; }
        if (g_countdown > 0) g_countdown--;
    }
    return orig->malloc(orig->ctx, size);
}
static void *wrap_calloc(size_t n, size_t e, PyMemAllocatorEx *orig) {
    if (g_armed && n > 0 && e > 0) {
        if (g_countdown == 0) { g_armed = 0; g_fail_count++; return NULL; }
        if (g_countdown > 0) g_countdown--;
    }
    return orig->calloc(orig->ctx, n, e);
}
static void *obj_malloc(void *c, size_t s) { return wrap_malloc(s, &g_orig_obj); }
static void *obj_calloc(void *c, size_t n, size_t e) { return wrap_calloc(n, e, &g_orig_obj); }
static void *obj_realloc(void *c, void *p, size_t s) { return g_orig_obj.realloc(g_orig_obj.ctx, p, s); }
static void obj_free(void *c, void *p) { g_orig_obj.free(g_orig_obj.ctx, p); }
static void *mem_malloc(void *c, size_t s) { return wrap_malloc(s, &g_orig_mem); }
static void *mem_calloc(void *c, size_t n, size_t e) { return wrap_calloc(n, e, &g_orig_mem); }
static void *mem_realloc(void *c, void *p, size_t s) { return g_orig_mem.realloc(g_orig_mem.ctx, p, s); }
static void mem_free(void *c, void *p) { g_orig_mem.free(g_orig_mem.ctx, p); }

void hook_install(void) {
    PyMem_GetAllocator(PYMEM_DOMAIN_OBJ, &g_orig_obj);
    PyMem_GetAllocator(PYMEM_DOMAIN_MEM, &g_orig_mem);
    PyMemAllocatorEx oh = {NULL, obj_malloc, obj_calloc, obj_realloc, obj_free};
    PyMemAllocatorEx mh = {NULL, mem_malloc, mem_calloc, mem_realloc, mem_free};
    PyMem_SetAllocator(PYMEM_DOMAIN_OBJ, &oh);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &mh);
}
void hook_uninstall(void) {
    g_armed = 0;
    PyMem_SetAllocator(PYMEM_DOMAIN_OBJ, &g_orig_obj);
    PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &g_orig_mem);
}
void hook_arm(long countdown) { g_countdown = countdown; g_armed = 1; }
long hook_fail_count(void) { return g_fail_count; }
""",
        encoding="utf-8",
    )
    so_hook = tmp_path / "oom_hook32.so"
    inc = sysconfig.get_path("include")
    subprocess.run(["gcc", "-shared", "-fPIC", "-O2", f"-I{inc}", str(c_src), "-o", str(so_hook)], check=True)

    oom_script = f"""
import ctypes, sys
sys.path.insert(0, {str(p_pos.parent)!r})
import unf32_pos as m
hook = ctypes.CDLL({str(so_hook)!r})
hook.hook_install()
scores = [780, 700, 620, 760] * 16
drs = [0.2, 0.4, 0.5, 0.35] * 16
ref = m.eval_underwriting_tier._original(scores, drs)
assert m.eval_underwriting_tier(scores, drs) == ref
assert m.eval_underwriting_tier._last_backend == 'native'
caught = 0
try:
    for cd in (0, 1, 2, 8):
        hook.hook_arm(cd)
        try:
            m.eval_underwriting_tier(scores, drs)
            raise AssertionError(f'Expected MemoryError at cd={{cd}}')
        except MemoryError:
            caught += 1
finally:
    hook.hook_uninstall()
assert caught == 4 and hook.hook_fail_count() == 4
assert m.eval_underwriting_tier(scores, drs) == ref
assert m.eval_underwriting_tier._last_backend == 'native'
"""
    r_oom = subprocess.run([sys.executable, "-c", oom_script], capture_output=True, text=True)
    assert r_oom.returncode == 0, f"OOM fault-injection failed:\n{r_oom.stdout}\n{r_oom.stderr}"
