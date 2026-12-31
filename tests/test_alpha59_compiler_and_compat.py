"""Alpha.59 compiler passes, compatibility, diagnostics, and multilingual Unicode tests."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

import hotloop


def _build_and_load(tmp_path: Path, name: str, code: str):
    p = tmp_path / f"{name}.py"
    p.write_text(code, encoding="utf-8")
    res = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(p)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Build failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    mojo_src = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, str(p))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod, p, mojo_src


def test_alpha59_bitwise_fusion_c18_c19_semantics_and_neg_controls(tmp_path: Path) -> None:
    code = '''from hotloop import hotloop
import numpy as np

@hotloop(force_native=True)
def f2_bw_and(xs: list[int], t: int) -> int:
    s = 0
    for x in xs:
        if x > t and (x & 7) == 3:
            s += x
    c = 0
    for y in xs:
        if y > t and (y & 7) == 3:
            c += 1
    return s + c

@hotloop(force_native=True)
def f2_bw_or_xor(xs: list[int], mask: int) -> int:
    s = 0
    for x in xs:
        if (x | mask) > 8 and (x ^ 5) != 0:
            s += x
    c = 0
    for y in xs:
        if (y | mask) > 8 and (y ^ 5) != 0:
            c += 1
    return s - c

@hotloop(force_native=True)
def f2_neg_mutating_sep(xs: list[int], t: int) -> int:
    s = 0
    for x in xs:
        if x > t and (x & 7) == 3:
            s += x
    t = s + 1
    c = 0
    for y in xs:
        if y > t and (y & 7) == 3:
            c += 1
    return s + c

@hotloop(force_native=True)
def f2_neg_float_guard(xs: list[float], t: float) -> float:
    s = 0.0
    for x in xs:
        if x > t:
            s += x
    c = 0
    for y in xs:
        if y > t:
            c += 1
    return s + float(c)

@hotloop(force_native=True)
def c18_form_a(data: list[int], queries: list[int]) -> int:
    tot = 0
    for q in queries:
        c = 0
        for x in data:
            if x == q:
                c += 1
        tot += c * q
    return tot

@hotloop(force_native=True)
def c18_form_b(data: list[int], queries: list[int]) -> int:
    tot = 0
    for i in range(len(queries)):
        q = queries[i]
        c = 0
        for j in range(len(data)):
            if data[j] == q:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def c18_np_dual(data: np.ndarray, queries: np.ndarray) -> int:
    tot = 0
    for q in queries:
        c = 0
        for x in data:
            if q == x:
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def c18_neg_leaked_inner(data: list[int], queries: list[int]) -> int:
    tot = 0
    for q in queries:
        c = 0
        x = -1
        for x in data:
            if x == q:
                c += 1
        tot += c + x
    return tot

@hotloop(force_native=True)
def c18_neg_mutated_data(data: list[int], queries: list[int]) -> int:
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
def c18_neg_bool_q(data: list[int], flags: list[bool]) -> int:
    tot = 0
    for q in flags:
        c = 0
        for x in data:
            if x == (1 if q else 0):
                c += 1
        tot += c
    return tot

@hotloop(force_native=True)
def c19_temp(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(i, i + w):
            v = xs[j]
            s += v
            sq += v * v
        acc += sq - s
    return acc

@hotloop(force_native=True)
def c19_direct_offset(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        sq = 0
        s = 0
        for j in range(w):
            sq += xs[i + j] * xs[i + j]
            s += xs[i + j]
        acc += sq + s
    return acc

@hotloop(force_native=True)
def c19_neg_leaked_v(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        v = 0
        for j in range(i, i + w):
            v = xs[j]
            s += v
            sq += v * v
        acc += sq + s + v
    return acc

@hotloop(force_native=True)
def c19_neg_wrong_term(xs: list[int], w: int) -> int:
    acc = 0
    n = len(xs)
    for i in range(n - w + 1):
        s = 0
        sq = 0
        for j in range(i, i + w):
            v = xs[j]
            s += v
            sq += v * (v + 1)
        acc += sq - s
    return acc
'''
    mod, mod_p, mojo_src = _build_and_load(tmp_path, "a59_passes_mod", code)

    def _scope(fn_name: str) -> str:
        out = []
        for pfx in ("_native_", "_native_return_origin_", "_ptr_", "_sptr_", "_ptri_", "_sptri_"):
            mk = f"def {pfx}{fn_name}("
            pos = mojo_src.find(mk)
            if pos >= 0:
                nxt = mojo_src.find("\ndef ", pos + 1)
                out.append(mojo_src[pos:] if nxt < 0 else mojo_src[pos:nxt])
        return "\n".join(out)

    # Positive marker assertions
    assert "# hotloop:f58_shared_pred_fused:2" in _scope("f2_bw_and")
    assert "# hotloop:f58_shared_pred_fused:2" in _scope("f2_bw_or_xor")
    assert "# hotloop:c18_nested_freq_hist:" in _scope("c18_form_a")
    assert "# hotloop:c18_nested_freq_hist:" in _scope("c18_form_b")
    assert "# hotloop:c18_nested_freq_hist:" in _scope("c18_np_dual")
    assert "# hotloop:c19_sw_sum_sq:" in _scope("c19_temp")
    assert "# hotloop:c19_sw_sum_sq:" in _scope("c19_direct_offset")

    # Negative-control assertions (must NOT mis-fire)
    assert "# hotloop:f58_shared_pred_fused:" not in _scope("f2_neg_mutating_sep")
    assert "# hotloop:c18_nested_freq_hist:" not in _scope("c18_neg_leaked_inner")
    assert "# hotloop:c18_nested_freq_hist:" not in _scope("c18_neg_mutated_data")
    assert "# hotloop:c18_nested_freq_hist:" not in _scope("c18_neg_bool_q")
    assert "# hotloop:c19_sw_sum_sq:" not in _scope("c19_neg_leaked_v")
    assert "# hotloop:c19_sw_sum_sq:" not in _scope("c19_neg_wrong_term")

    # Differential correctness & edge cases
    rng = np.random.default_rng(5901)
    xs = [int(v) for v in rng.integers(-40, 80, 180)]
    xs_neg = [-17, -9, -5, -1, 0, 3, 11, 19] * 12
    qs = [int(v) for v in rng.integers(-50, 90, 35)]
    xs_arr = np.array(xs, dtype=np.int64)
    qs_arr = np.array(qs, dtype=np.int64)

    cases = [
        (mod.f2_bw_and, (xs, -10)),
        (mod.f2_bw_and, (xs_neg, -100)),
        (mod.f2_bw_and, ([], 0)),
        (mod.f2_bw_or_xor, (xs, 6)),
        (mod.f2_neg_mutating_sep, (xs[:30], -5)),
        (mod.f2_neg_float_guard, ([float(v) for v in xs[:30]], 0.5)),
        (mod.c18_form_a, (xs, qs)),
        (mod.c18_form_a, (xs[:12], qs[:4])),  # below crossover linear
        (mod.c18_form_a, ([], qs)),
        (mod.c18_form_a, (xs, [])),
        (mod.c18_form_b, (xs, qs)),
        (mod.c18_np_dual, (xs_arr, qs_arr)),
        (mod.c18_np_dual, (xs_arr[::2], qs_arr[::2])),  # strided ndarray
        (mod.c18_neg_leaked_inner, (xs[:40], qs[:10])),
        (mod.c18_neg_mutated_data, (list(xs[:20]), list(qs[:10]))),
        (mod.c18_neg_bool_q, ([0, 1, 1, 2, 0] * 10, [True, False] * 10)),
        (mod.c19_temp, (xs, 12)),
        (mod.c19_temp, (xs, 8)),   # exact min_w boundary
        (mod.c19_temp, (xs, 7)),   # below min_w else path
        (mod.c19_temp, (xs[:5], 10)),
        (mod.c19_temp, (xs_neg, 16)),
        (mod.c19_direct_offset, (xs, 16)),
        (mod.c19_neg_leaked_v, (xs[:40], 10)),
        (mod.c19_neg_wrong_term, (xs[:40], 10)),
    ]
    for fn, args in cases:
        if fn is mod.c18_neg_mutated_data:
            a1 = (list(args[0]), list(args[1]))
            a2 = (list(args[0]), list(args[1]))
            assert fn(*a1) == fn._original(*a2)
            assert a1[0] == a2[0]
        else:
            got = fn(*args)
            exp = fn._original(*args)
            assert got == exp, f"{fn.__name__} mismatch: got={got} exp={exp}"

    # C19 exact overflow parity -> Python arbitrary-precision fallback
    ovf_xs = [3_037_000_500] * 10
    got_ovf = mod.c19_temp(ovf_xs, 8)
    assert got_ovf == mod.c19_temp._original(ovf_xs, 8)
    assert mod.c19_temp._last_backend == "python_fallback_overflow"

    # Exact int64 sqrt boundary: 3_037_000_499^2 <= INT64_MAX, 8x overflows sum
    bnd_xs = [3_037_000_499] * 10
    assert mod.c19_temp(bnd_xs, 8) == mod.c19_temp._original(bnd_xs, 8)
    assert mod.c19_temp._last_backend == "python_fallback_overflow"

    # C19 negative boundary: (-3_037_000_500)^2 overflows
    neg_ovf_xs = [-3_037_000_500] * 10
    assert mod.c19_temp(neg_ovf_xs, 8) == mod.c19_temp._original(neg_ovf_xs, 8)
    assert mod.c19_temp._last_backend == "python_fallback_overflow"

    # Check hotloop.why() lazy enrichment & cli explain
    w_c18 = hotloop.why(mod.c18_np_dual)
    assert w_c18["reason_code"] == "native"
    assert w_c18["cache_status"] == "loaded"
    assert any(o["name"] == "nested-freq-count-O(N+M)" for o in w_c18["applied_optimizations"])
    assert any("trip >= 16" in n for n in w_c18["cost_model_notes"])

    exp_p = subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "explain", "--json", str(mod_p)],
        capture_output=True, text=True, check=True,
    )
    by_name = {r["name"]: r.get("modes", []) for r in json.loads(exp_p.stdout)["functions"]}
    assert "nested-freq-count-O(N+M)(i64)" in by_name["c18_np_dual"]
    assert "nested-freq-count-O(N+M)" in by_name["c18_form_b"]
    assert "sliding-window-sum-sq-O(N)" in by_name["c19_temp"]
    assert "shared-predicate-fusion" in by_name["f2_bw_and"]


def test_alpha59_dict_float_and_multilingual_unicode(tmp_path: Path) -> None:
    code = '''from hotloop import hotloop

@hotloop(force_native=True)
def dict_sf_score(weights: dict[str, float], tokens: list[str]) -> float:
    acc = float(len(weights)) * 0.0
    for tok in tokens:
        if tok in weights:
            acc += weights[tok]
    return acc

@hotloop(force_native=True)
def dict_sf_get(weights: dict[str, float], tokens: list[str], fallback: float) -> float:
    acc = 0.0
    for tok in tokens:
        acc += weights.get(tok, fallback)
    return acc

@hotloop(force_native=True)
def dict_sf_req(weights: dict[str, float], key: str) -> float:
    return weights[key] + 0.0

@hotloop(force_native=True)
def dict_if_snap_sum(table: dict[int, float], ids: list[int]) -> float:
    acc = 0.0
    for k in ids:
        if k in table:
            acc += table[k]
    return acc

@hotloop(force_native=True)
def dict_if_snap_get(table: dict[int, float], ids: list[int]) -> float:
    acc = 0.0
    for k in ids:
        acc += table.get(k, -0.25)
    return acc

@hotloop(force_native=True)
def dict_if_req(table: dict[int, float], k: int) -> float:
    return table[k] + 0.0

@hotloop(force_native=True)
def unicode_count_nonspace(text: str) -> int:
    cnt = 0
    for ch in text:
        if ch != " " and ch != "\\n" and ch != "\\t":
            cnt += 1
    return cnt

@hotloop(force_native=True)
def unicode_token_hits(text: str, needle: str) -> int:
    cnt = 0
    pos = 0
    n = len(text)
    m = len(needle)
    if m == 0:
        return 0
    while pos <= n - m:
        idx = text.find(needle, pos)
        if idx < 0:
            break
        cnt += 1
        pos = idx + m
    return cnt

@hotloop(force_native=True)
def unicode_replace_tag(text: str, old: str, new: str) -> str:
    return text.replace(old, new)
'''
    mod, _, mojo_src = _build_and_load(tmp_path, "a59_compat_mod", code)
    assert "_RoDictSF" in mojo_src
    assert "# hotloop:algo_select:ro_pyds_snap:table" in mojo_src
    assert "_pyds_snap_get_if(" in mojo_src

    # Multilingual dictionary (ASCII, Latin-1, Hindi/Devanagari, Hinglish, Bengali, Tamil, emoji, combining mark)
    weights = {
        "hello": 1.0,
        "café": 1.5,
        "नमस्ते": 2.25,
        "bhai": 0.75,
        "নমস্কার": 3.0,
        "வணக்கம்": 3.5,
        "🚀🔥": 4.25,
        "e\u0301": 1.125,
    }
    tokens = ["hello", "absent", "café", "नमस्ते", "bhai", "নমস্কার", "வணக்கம்", "🚀🔥", "e\u0301"]
    assert mod.dict_sf_score(weights, tokens) == mod.dict_sf_score._original(weights, tokens)
    assert mod.dict_sf_score._last_backend == "native"
    assert mod.dict_sf_get(weights, tokens, -0.5) == mod.dict_sf_get._original(weights, tokens, -0.5)
    assert mod.dict_sf_get._last_backend == "native"
    assert mod.dict_sf_req(weights, "নমস্কার") == 3.0
    assert mod.dict_sf_req._last_backend == "native"

    # KeyError parity with Unicode keys
    for mk in ("missing", "अनुपस्थित", "தமிழ்", "🔥"):
        with pytest.raises(KeyError) as exc:
            mod.dict_sf_req(weights, mk)
        assert exc.value.args == (mk,)

    # Safe fallback on non-float values, subclasses, EvilKey
    class SubFloat(float):
        pass

    class SubDict(dict):
        pass

    class EvilKey(str):
        def __hash__(self):
            return super().__hash__()
        def __eq__(self, other):
            return super().__eq__(other)

    for bad_d in ({"k": 1}, {"k": True}, {"k": SubFloat(2.0)}, SubDict({"k": 2.0})):
        assert mod.dict_sf_req(bad_d, "k") == mod.dict_sf_req._original(bad_d, "k")
        assert mod.dict_sf_req._last_backend != "native"

    assert mod.dict_sf_req({"k": 2.5}, EvilKey("k")) == 2.5
    assert mod.dict_sf_req._last_backend != "native"

    # dict[int, float] snapshot above and below crossover + bad entries
    table = {i: float(i) * 0.125 for i in range(48)}
    ids = [(i * 5) % 60 for i in range(160)]  # trip=160 >= 2*48=96
    assert mod.dict_if_snap_sum(table, ids) == mod.dict_if_snap_sum._original(table, ids)
    assert mod.dict_if_snap_sum._last_backend == "native"
    assert mod.dict_if_snap_get(table, ids) == mod.dict_if_snap_get._original(table, ids)
    assert mod.dict_if_snap_get._last_backend == "native"
    assert mod.dict_if_snap_sum({1: 0.5, 2: 1.0}, [1, 3, 2]) == 1.5
    assert mod.dict_if_snap_sum._last_backend == "native"

    with pytest.raises(KeyError) as exc_i:
        mod.dict_if_req(table, 999)
    assert exc_i.value.args == (999,)

    # Unqueried non-float entry declines snapshot cleanly and succeeds via borrowed C-API
    unq_tbl = dict(table)
    unq_tbl[7] = 7
    assert mod.dict_if_snap_sum(unq_tbl, ids) == mod.dict_if_snap_sum._original(unq_tbl, ids)
    assert mod.dict_if_snap_sum._last_backend == "native"
    # Queried non-float entry (5 is in ids) safely falls back to Python
    bad_tbl = dict(table)
    bad_tbl[5] = 7
    assert mod.dict_if_snap_sum(bad_tbl, ids) == mod.dict_if_snap_sum._original(bad_tbl, ids)
    assert mod.dict_if_snap_sum._last_backend != "native"

    # Multilingual Unicode strings (UCS-1, UCS-2, UCS-4, combining, mixed Latin+Indic)
    samples = [
        ("hello world ascii test", "world", "PLANET"),
        ("café naïve résumé façade", "café", "tea"),
        ("नमस्ते दुनिया आज मौसम अच्छा है नमस्ते", "नमस्ते", "प्रणाम"),
        ("Aaj mausam bahut achha hai yaar — नमस्ते दोस्त!", "नमस्ते", "hello"),
        ("বাংলা ভাষা এবং সাহিত্য বাংলা", "বাংলা", "Bangla"),
        ("தமிழ் மொழி இனிமையான தமிழ்", "தமிழ்", "Tamil"),
        ("Ship 🚀 launched 🔥 with café + हिंदी + বাংলা + தமிழ் 🎉", "🚀", "🛸"),
        ("e\u0301 combined mark test e\u0301 end", "e\u0301", "é"),
        ("", "a", "b"),
        ("no match here", "नमस्ते", "x"),
    ]
    for txt, old, new in samples:
        assert mod.unicode_count_nonspace(txt) == mod.unicode_count_nonspace._original(txt)
        assert mod.unicode_token_hits(txt, old) == mod.unicode_token_hits._original(txt, old)
        assert mod.unicode_replace_tag(txt, old, new) == mod.unicode_replace_tag._original(txt, old, new)

    # Lone surrogate safely preserves Python semantics via fallback
    surr = "abc\ud800def"
    assert mod.unicode_count_nonspace(surr) == mod.unicode_count_nonspace._original(surr)
    assert mod.unicode_count_nonspace._last_backend != "native"

    # why() enrichment check on dict_if_snap_sum
    w_snap = hotloop.why(mod.dict_if_snap_sum)
    assert any(o["name"] == "ro-dict-set-auto-snapshot" for o in w_snap["applied_optimizations"])
    assert any("16 <= len <= 65536" in n for n in w_snap["cost_model_notes"])


def test_alpha59_cost_model_policy_and_why_non_hotloop() -> None:
    from hotloop import _cost_model

    pol = _cost_model.explain_policy()
    assert pol["freq_hist"] == {"min_trip": 16, "min_len": 32, "max_len": 131072}
    assert pol["sliding_window_sum_sq"] == {"min_w": 8, "max_w": 1000000}

    def plain(x: int) -> int:
        return x

    w = hotloop.why(plain)
    assert w["reason_code"] == "not_hotloop"
    assert w["cache_status"] == "not_applicable"
    assert w["applied_optimizations"] == []
