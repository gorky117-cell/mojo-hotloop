"""Alpha.60 compiler, runtime, diagnostics, and hygiene regression tests."""
from __future__ import annotations

import os
import random
import subprocess
import sys
from pathlib import Path

from hotloop import _cost_model, why


def _build_and_load(tmp_path: Path, name: str, code: str):
    mod_p = tmp_path / f"{name}.py"
    mod_p.write_text(code, encoding="utf-8")
    repo_root = str(Path(__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": repo_root,
        "PATH": os.path.dirname(sys.executable) + ":" + os.environ.get("PATH", ""),
    }
    subprocess.check_call(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_p), "--no-verify"],
        cwd=str(tmp_path),
        env=env,
    )
    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    if str(tmp_path) not in sys.path:
        sys.path.insert(0, str(tmp_path))
    if name in sys.modules:
        del sys.modules[name]
    mod = __import__(name)
    return mod, mojo_src


def _fn_scope(mojo_src: str, fn_name: str) -> str:
    out = []
    for pfx in ("_native_", "_native_return_origin_", "_ptr_", "_sptr_", "_ptri_", "_sptri_"):
        pos = mojo_src.find(f"def {pfx}{fn_name}(")
        if pos >= 0:
            nxt = mojo_src.find("\ndef ", pos + 1)
            out.append(mojo_src[pos:] if nxt < 0 else mojo_src[pos:nxt])
    return "\n".join(out)


def test_alpha60_cost_model_bitwise_f2_gate() -> None:
    assert _cost_model.BITWISE_F2_FUSION_DEFAULT_ENABLED is False
    mode, _ = _cost_model.choose_loop_fusion(False, False, False, has_bitwise=True)
    assert mode == "unfused_bitwise_unprofitable"
    mode_sp, _ = _cost_model.choose_loop_fusion(False, False, True, has_bitwise=True)
    assert mode_sp == "shared_pred_fusion"
    mode_optin, _ = _cost_model.choose_loop_fusion(
        False, False, False, has_bitwise=True, allow_bitwise_fusion=True
    )
    assert mode_optin == "consecutive_fusion"
    mode_simd, _ = _cost_model.choose_loop_fusion(True, True, True, has_bitwise=True)
    assert mode_simd == "unfused_simd"
    pol = _cost_model.explain_policy()
    assert pol["bitwise_f2_fusion_default"] is False
    assert pol["ro_pyds_str_snapshot"]["trip_ratio"] == 2
    assert pol["ro_pyds_str_snapshot"]["min_len"] == 8


def test_alpha60_dict_str_snapshots_c18_c19_and_why(tmp_path: Path) -> None:
    code = r"""from hotloop import hotloop

@hotloop(force_native=True)
def f2_consec_bw(xs: list[int]) -> int:
    s1 = 0
    for v in xs:
        s1 += (v & 255) ^ 17
    s2 = 0
    for v in xs:
        s2 += (v | 64) & 511
    return s1 + s2

@hotloop(force_native=True)
def d_sf_sum(table: dict[str, float], keys: list[str]) -> float:
    acc = 0.0
    for k in keys:
        acc += table[k]
    return acc

@hotloop(force_native=True)
def d_sf_get(table: dict[str, float], keys: list[str]) -> float:
    acc = 0.0
    for k in keys:
        acc += table.get(k, -2.5)
    return acc

@hotloop(force_native=True)
def d_si_in(table: dict[str, int], keys: list[str]) -> int:
    c = 0
    for k in keys:
        if k in table:
            c += 1
    return c

@hotloop(force_native=True)
def c18_str_freq(data: list[str], queries: list[str]) -> int:
    tot = 0
    for q in queries:
        c = 0
        for x in data:
            if x == q:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def c18_bool_freq(data: list[bool], queries: list[bool]) -> int:
    tot = 0
    for q in queries:
        c = 0
        for x in data:
            if x == q:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def c19_pow2(xs: list[int], w: int) -> int:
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

@hotloop(force_native=True)
def c18_neg_str_mut(data: list[str], queries: list[str]) -> int:
    tot = 0
    for q in queries:
        c = 0
        for x in data:
            if x == q:
                c += 1
        if c == 0:
            data.append(q)
        tot += c
    return tot

@hotloop(force_native=True)
def c19_neg_pow3(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(i, i + w):
            v = xs[j]
            s += v
            sq += v ** 3
        acc += sq - s
    return acc
"""
    mod, mojo_src = _build_and_load(tmp_path, "a60_comp_mod", code)

    # Bitwise consecutive fusion gated off by default
    assert "# hotloop:f57_loop_fused:" not in _fn_scope(mojo_src, "f2_consec_bw")
    # String dict snapshots active
    assert "# hotloop:algo_select:ro_pyds_snap:table" in _fn_scope(mojo_src, "d_sf_sum")
    assert "# hotloop:algo_select:ro_pyds_snap:table" in _fn_scope(mojo_src, "d_si_in")
    # C18 str/bool and C19 v**2 active; negative controls NOT mis-fired
    assert "# hotloop:c18_nested_freq_hist:data" in _fn_scope(mojo_src, "c18_str_freq")
    assert "# hotloop:c18_nested_freq_hist:data" in _fn_scope(mojo_src, "c18_bool_freq")
    assert "# hotloop:c19_sw_sum_sq:xs" in _fn_scope(mojo_src, "c19_pow2")
    assert "# hotloop:c18_nested_freq_hist:" not in _fn_scope(mojo_src, "c18_neg_str_mut")
    assert "# hotloop:c19_sw_sum_sq:" not in _fn_scope(mojo_src, "c19_neg_pow3")

    # Functional parity + adversarial edge cases
    xs = list(range(-50, 150))
    assert mod.f2_consec_bw(xs) == mod.f2_consec_bw._original(xs)
    assert mod.f2_consec_bw._last_backend == "native"

    t_sf = {"": 1.0, "a\x00b": 2.5, "café": -3.0, "नमस्ते": 4.25, "🚀": 5.5, "k0": 0.5, "k1": 1.5, "k2": 2.0, "k3": 3.0}
    k_sf = list(t_sf.keys()) * 4
    assert mod.d_sf_sum(t_sf, k_sf) == mod.d_sf_sum._original(t_sf, k_sf)
    assert mod.d_sf_sum._last_backend == "native"
    assert mod.d_sf_get(t_sf, k_sf + ["absent"]) == mod.d_sf_get._original(t_sf, k_sf + ["absent"])

    # Subclass, EvilKey, non-exact value, lone surrogate
    class EvilKey(str):
        def __hash__(self):
            return 13
        def __eq__(self, other):
            return True

    for bad in [
        {EvilKey("x"): 1.0, **{f"k{i}": float(i) for i in range(9)}},
        {"\ud800": 1.0, **{f"k{i}": float(i) for i in range(9)}},
        {"k0": 1, **{f"k{i}": float(i) for i in range(1, 10)}},
    ]:
        assert mod.d_sf_get(bad, ["k0", "k1", "z"] * 10) == mod.d_sf_get._original(bad, ["k0", "k1", "z"] * 10)

    t_si = {f"u_{i}": i - 5 for i in range(12)}
    k_si = [f"u_{i % 15}" for i in range(40)]
    assert mod.d_si_in(t_si, k_si) == mod.d_si_in._original(t_si, k_si)
    assert mod.d_si_in._last_backend == "native"

    rng = random.Random(60)
    ds = [f"w{int(rng.paretovariate(1.6)) % 25}" for _ in range(180)]
    qs = [f"w{i % 30}" for i in range(40)]
    assert mod.c18_str_freq(ds, qs) == mod.c18_str_freq._original(ds, qs)
    assert mod.c18_str_freq._last_backend == "native"
    assert mod.c18_bool_freq([True, False, True] * 30, [True, False] * 12) == mod.c18_bool_freq._original([True, False, True] * 30, [True, False] * 12)
    assert mod.c18_neg_str_mut(["a", "b"], ["c", "a"]) == mod.c18_neg_str_mut._original(["a", "b"], ["c", "a"])

    assert mod.c19_pow2([-5, 3, -1, 7, 2] * 30, 10) == mod.c19_pow2._original([-5, 3, -1, 7, 2] * 30, 10)
    assert mod.c19_pow2([10**10] * 12, 10) == mod.c19_pow2._original([10**10] * 12, 10)
    assert mod.c19_neg_pow3([1, 2, 3, 4] * 10, 8) == mod.c19_neg_pow3._original([1, 2, 3, 4] * 10, 8)

    # Diagnostics: hotloop.why() must report applied optimizations + str-dict policy notes
    info_d = why(mod.d_sf_sum)
    assert any(o["name"] == "ro-dict-set-auto-snapshot" for o in info_d["applied_optimizations"])
    assert any("ro_pyds str snapshot" in n for n in info_d["cost_model_notes"])


def test_alpha60_generalization_e6_does_not_mutate_tracked_json(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    out_file = tmp_path / "gen_out.json"
    env = {**os.environ, "HOTLOOP_GEN_RESULTS_OUT": str(out_file)}
    subprocess.check_call(
        [sys.executable, "-m", "pytest", "tests/test_generalization_e6.py", "-k", "test_06", "-q"],
        cwd=str(repo_root),
        env=env,
    )
    assert out_file.is_file()
    gd = subprocess.check_output(
        ["git", "-C", str(repo_root), "diff", "--name-only", "benchmarks/generalization_results.json"],
        text=True,
    ).strip()
    assert gd == ""
