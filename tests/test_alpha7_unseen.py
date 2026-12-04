"""Unseen workload, performance, and adversarial tests for v0.3.0-alpha.7 features."""
import importlib.util
from pathlib import Path
import sys
import warnings

import pytest

from hotloop import HotloopFallbackWarning, HotloopNativeExecutionError
from hotloop.backends.mojo import MojoBackend


def _compile_and_load(tmp_path: Path, name: str, source: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(source, encoding="utf-8")
    ok, msg, _ = MojoBackend().build_ast(mod_path)
    assert ok, f"Build failed for {name}: {msg}"
    spec = importlib.util.spec_from_file_location(name, mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha7_strview_and_utf8_search_edge_parity(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def log_scan_metrics(line: str, needle: str) -> list[int]:
    sw: int = 1 if line.startswith(("ERR:", "WARN:")) else 0
    ew: int = 1 if line.endswith((".log", ".txt")) else 0
    has_tok: int = 1 if (needle in line and "DROP" not in line) else 0
    f_pos: int = line.find(needle)
    rf_pos: int = line.rfind(needle, 1, len(line))
    return [sw, ew, has_tok, f_pos, rf_pos]

@hotloop(force_native=True)
def unicode_search_bounds(s: str, sub: str, a: int, b: int) -> list[int]:
    c: int = s.count(sub, a, b)
    f: int = s.find(sub, a, b)
    r: int = s.rfind(sub, a, b)
    return [len(s), c, f, r, 1 if sub in s else 0]

@hotloop(force_native=True)
def strview_iter_and_compare(a: str, b: str) -> list[int]:
    n: int = 0
    for ch in a:
        if ch == "🚀":
            n += 1
    return [n, 1 if a == b else 0, 1 if a < b else 0, 1 if bool(a) else 0]
'''
    mod = _compile_and_load(tmp_path, "a7_strview", src)
    try:
        for line, needle in [
            ("ERR: " + ("abc " * 200) + "TARGET_X /var/a.log", "TARGET_X"),
            ("WARN: नमस्ते 🚀 DROP 🚀", "🚀"),
            ("", ""),
            ("abc", ""),
            ("a\x00b\x00c", "\x00b"),
            ("ascii_only", "🚀"),
        ]:
            assert mod.log_scan_metrics(line, needle) == mod.log_scan_metrics._original(line, needle)
            assert mod.log_scan_metrics._last_backend == "native"

        for s, sub, a, b in [
            ("a🚀नमस्ते🚀b", "🚀", 0, 100),
            ("a🚀नमस्ते🚀b", "🚀", -8, -1),
            ("a🚀नमस्ते🚀b", "", 2, 2),
            ("a🚀नमस्ते🚀b", "", 50, 2),
            ("aaaa", "aa", 0, 4),
            ("a" * 35 + "aa", "aa", 0, 37),
            ("a" * 31 + "XYZ" + "b" * 33, "XYZ", 0, 67),
            ("a" * 31 + "XY" + "a" * 31 + "XY" + "z", "XY", 0, 67),
            ("z" + "🚀" * 16 + "🛰️" + "a" * 40 + "🚀", "🚀", 0, 100),
            ("नमस्ते🚀" * 20 + "अन्त", "🚀", 1, 140),
            ("x" * 65, "x", 0, 65),
            ("x" * 64 + "y", "y", 0, 65),
            ("", "x", -5, 5),
        ]:
            assert mod.unicode_search_bounds(s, sub, a, b) == mod.unicode_search_bounds._original(s, sub, a, b)
            assert mod.unicode_search_bounds._last_backend == "native"

        for x, y in [("hi🚀", "hi🚀"), ("alpha", "beta"), ("", "a"), ("नमस्ते", "नमस्ते!")]:
            assert mod.strview_iter_and_compare(x, y) == mod.strview_iter_and_compare._original(x, y)
            assert mod.strview_iter_and_compare._last_backend == "native"

        # Lone surrogate rejection / safe fallback vs strict error
        non_strict = importlib.import_module("hotloop").hotloop(mod.log_scan_metrics._original)
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert non_strict("ERR: \ud800 x.log", "x") == non_strict._original("ERR: \ud800 x.log", "x")
            assert non_strict._last_backend == "python_fallback_surrogate"
            assert mod.log_scan_metrics("ERR: \ud800 x.log", "x") == mod.log_scan_metrics._original("ERR: \ud800 x.log", "x")
            assert mod.log_scan_metrics._last_backend == "python_fallback_surrogate"
        strict_fn = importlib.import_module("hotloop").hotloop(strict=True)(mod.log_scan_metrics._original)
        with pytest.raises(HotloopNativeExecutionError):
            strict_fn("ERR: \ud800 x.log", "x")
    finally:
        sys.modules.pop("a7_strview", None)


def test_alpha7_str_strip_replace_split_int_mul_and_identity(tmp_path: Path):
    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def csv_clean_sum(line: str, sep: str, pad: str) -> list[str]:
    cleaned: str = line.strip()
    norm: str = cleaned.replace(";", sep).replace("-", "", 1)
    parts: list[str] = norm.split(sep)
    out: list[str] = []
    for tok in parts:
        t: str = tok.strip()
        if t:
            out.append("[" + t + "]")
    ws_norm: str = "|".join(cleaned.split())
    rep_tag: str = pad * 2 + ">" + ws_norm + "<"
    return [rep_tag, ",".join(out)]

@hotloop(force_native=True)
def strip_chars_edges(s: str, chars: str, old: str, new: str, cnt: int) -> str:
    a: str = s.lstrip(chars)
    b: str = a.rstrip(chars)
    return "<" + b.replace(old, new, cnt) + ">"

@hotloop(force_native=True)
def parse_and_split_edges(s: str, sep: str, maxs: int) -> list[int]:
    ws: list[str] = s.split(None, maxs)
    toks: list[str] = s.split(sep=sep, maxsplit=maxs)
    total: int = 0
    for p in toks:
        t: str = p.strip()
        if t:
            total += int(t)
    return [len(ws), len(toks), total]

@hotloop
def identity_escaping_strip(s: str) -> str:
    return s.strip()

@hotloop
def identity_escaping_replace(s: str) -> str:
    return s.replace("Z", "Y")
'''
    mod = _compile_and_load(tmp_path, "a7_strmethods", src)
    try:
        for line, sep, pad in [
            ("  \u00a0 -10 ; 20 ; \u2003 30 \n\t\x1f ", ",", "*"),
            ("", ",", "🚀"),
            ("   \t\n\u3000  ", ",", "x"),
            ("a;;b;c-d-e", ",", "-"),
            ("alpha;beta;gamma", ",", "🛰️"),
        ]:
            assert mod.csv_clean_sum(line, sep, pad) == mod.csv_clean_sum._original(line, sep, pad)
            assert mod.csv_clean_sum._last_backend == "native"

        for s, ch, o, n, c in [
            ("🚀🛰️hello🛰️🚀", "🚀🛰️", "", "|", -1),
            ("abc", "z", "", "|", 2),
            ("नमस्ते", "z", "", "|", 3),
            ("a" * 300, "z", "aa", "bbbb", -1),
            ("xxxx", "x", "y", "z", 0),
        ]:
            assert mod.strip_chars_edges(s, ch, o, n, c) == mod.strip_chars_edges._original(s, ch, o, n, c)
            assert mod.strip_chars_edges._last_backend == "native"

        for s, sep, maxs in [
            ("  10 , -20 , +1_000  ", ",", 2),
            ("10, 20, -30, 4_00", ",", 5),
            ("1, +2 , -30, 4_00", ",", -1),
            ("", ",", 0),
            ("  42  ", ",", 0),
            ("10🚀20🚀30", "🚀", 2),
        ]:
            assert mod.parse_and_split_edges(s, sep, maxs) == mod.parse_and_split_edges._original(s, sep, maxs)
            assert mod.parse_and_split_edges._last_backend == "native"

        # ValueError parity on empty split sep and invalid int() literals
        for bad_s, bad_sep in [("1,2", ""), ("_1", ","), ("1_", ","), ("1__0", ","), ("+", ","), ("abc", ",")]:
            with pytest.raises(ValueError):
                mod.parse_and_split_edges._original(bad_s, bad_sep, -1)
            with pytest.raises(ValueError):
                mod.parse_and_split_edges(bad_s, bad_sep, -1)

        # Non-ASCII Arabic digits fallback parity for int()
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert mod.parse_and_split_edges("١٢,3", ",", -1) == mod.parse_and_split_edges._original("١٢,3", ",", -1)

        # Identity ('is') soundness when strip()/replace() escapes directly
        s_plain = "abc"
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert mod.identity_escaping_strip(s_plain) is s_plain
            assert mod.identity_escaping_replace(s_plain) is s_plain
    finally:
        sys.modules.pop("a7_strmethods", None)


def test_alpha7_dict_list_sorted_strview_and_error_parity(tmp_path: Path):
    import math

    src = '''import math
from hotloop import hotloop

@hotloop(force_native=True)
def freq_and_set_dict(tokens: list[str], extra_k: str) -> int:
    counts: dict[str, int] = {k: 0 for k in tokens}
    for t in tokens:
        counts[t] = counts.get(t, 0) + 1
    _ = counts.setdefault(extra_k, 10)
    other: dict[str, int] = {extra_k: 10}
    other.update({"_sentinel": 1})
    snap: dict[str, int] = counts.copy()
    same: int = 1 if counts == snap else 0
    diff: int = 1 if counts != other else 0
    counts.update(other)
    acc: int = 0
    for k, v in counts.items():
        acc += len(k) * v
    return acc + same * 1000 + diff * 100

@hotloop(force_native=True)
def sort_and_list_ops(xs: list[int], fs: list[float], words: list[str], tag: str) -> list[int]:
    loc_i: list[int] = sorted(xs, reverse=True)
    tail: int = loc_i.pop()
    head: int = loc_i.pop(0)
    loc_i.extend([tail, head])
    loc_i.reverse()
    s_chars: list[str] = sorted(tag)
    s_words: list[str] = sorted(words)
    s_flt: list[float] = sorted(fs)
    empty: list[int] = sorted(xs)
    res_sum: int = sum(empty) + len(s_chars) + len(s_words) + int(s_flt[0])
    loc_i.append(res_sum)
    return [x + 0 for x in loc_i]

@hotloop(force_native=True)
def sort_neg_zero_signs(fs: list[float]) -> list[int]:
    return [1 if math.atan2(x, -1.0) > 0.0 else -1 for x in sorted(fs)]

@hotloop
def sort_preserves_elem_identity(fs: list[float]) -> list[float]:
    return sorted(fs)

@hotloop(force_native=True)
def pop_from_list(n: int, idx: int) -> int:
    arr: list[int] = [i * 10 for i in range(n)]
    return arr.pop(idx)

@hotloop(force_native=True)
def strview_concat_helper(prefix: str, item: str) -> str:
    return "[" + prefix.strip() + ":" + str(item) + ":" + min(prefix, item) + "]"
'''
    mod = _compile_and_load(tmp_path, "a7_containers", src)
    try:
        for toks, ek in [(["a", "b", "a", "🚀"], "z"), ([], "only"), (["a", "b"], "a")]:
            assert mod.freq_and_set_dict(toks, ek) == mod.freq_and_set_dict._original(toks, ek)
            assert mod.freq_and_set_dict._last_backend == "native"

        assert mod.sort_and_list_ops([5, 1, 9, 2], [3.5, 1.25, 2.0], ["z", "a", "🚀"], "cba🚀") == mod.sort_and_list_ops._original([5, 1, 9, 2], [3.5, 1.25, 2.0], ["z", "a", "🚀"], "cba🚀")
        assert mod.sort_and_list_ops._last_backend == "native"

        # Preserve -0.0 / +0.0 Timsort stability
        for fseq in ([0.0, -0.0, 1.0], [-0.0, 0.0, -1.0]):
            got = mod.sort_neg_zero_signs(fseq)
            ref = mod.sort_neg_zero_signs._original(fseq)
            assert got == ref
            assert mod.sort_neg_zero_signs._last_backend == "native"
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            f_in = [200.5, 100.5]
            f_out = mod.sort_preserves_elem_identity(f_in)
            assert f_out[0] is f_in[1]

        # IndexError parity for pop
        assert mod.pop_from_list(4, -2) == 20
        assert mod.pop_from_list._last_backend == "native"
        for n, bad_i in [(0, 0), (3, 5), (3, -4)]:
            with pytest.raises(IndexError):
                mod.pop_from_list._original(n, bad_i)
            with pytest.raises(IndexError):
                mod.pop_from_list(n, bad_i)

        # Mutating caller's parameter falls back safely to Python and mutates caller list
        from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
        mut_src = '''from hotloop import hotloop

@hotloop
def mutate_param_fallback(xs: list[int]) -> int:
    return xs.pop()
'''
        assert "# Python-only entries: mutate_param_fallback" in transpile_python_to_mojo(mut_src, "a7_mut_neg")
        mut_dict_src = '''from hotloop import hotloop

@hotloop
def mutate_dict_param(d: dict[str, int]) -> int:
    return d.setdefault("k", 1)
'''
        with pytest.raises(ASTTranspileError):
            transpile_python_to_mojo(mut_dict_src, "a7_dict_mut_neg")
        ns = {}
        exec(compile(mut_src, "a7_mut_neg.py", "exec"), ns)
        caller = [10, 20, 30]
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            assert ns["mutate_param_fallback"](caller) == 30
            assert caller == [10, 20]
            assert ns["mutate_param_fallback"]._last_backend != "native"

        assert mod.strview_concat_helper("  hi ", "bye") == "[hi:bye:  hi ]"
        assert mod.strview_concat_helper._last_backend == "native"
    finally:
        sys.modules.pop("a7_containers", None)


def test_alpha7_realworld_etl_log_pipeline_and_speedup(tmp_path: Path):
    import time

    src = '''from hotloop import hotloop

@hotloop(force_native=True)
def score_log_batch(records: list[str]) -> list[int]:
    err_cnt: int = 0
    warn_cnt: int = 0
    total_ms: int = 0
    codes: dict[str, int] = {"OK": 0}
    latencies: list[int] = []
    for raw in records:
        line: str = raw.strip()
        if not line or line.startswith("#"):
            continue
        norm: str = line.replace(";", ",")
        parts: list[str] = norm.split(",")
        if len(parts) < 3:
            continue
        lvl: str = parts[0].strip()
        code: str = parts[1].strip()
        ms: int = int(parts[2])
        if lvl == "ERR":
            err_cnt += 1
        elif lvl == "WARN":
            warn_cnt += 1
        _ = codes.setdefault(code, 0)
        codes[code] = codes[code] + 1
        total_ms += ms
        latencies.append(ms)
    ordered: list[int] = sorted(latencies)
    p50: int = ordered[len(ordered) // 2] if len(ordered) > 0 else 0
    return [err_cnt, warn_cnt, total_ms, len(codes), p50]
'''
    mod = _compile_and_load(tmp_path, "a7_etl", src)
    try:
        batch = [
            "  ERR ; E500 ; 142 \n",
            "# comment line\n",
            " WARN ; W102 ; 38 ",
            "   ",
            " INFO ; OK ; 12 ",
            " ERR , E502 , 250 ",
            " INFO , OK , 8 ",
        ] * 40
        got = mod.score_log_batch(batch)
        ref = mod.score_log_batch._original(batch)
        assert got == ref
        assert mod.score_log_batch._last_backend == "native"

        # Warm timing check: interleaved paired median should beat pure Python
        import statistics
        for _ in range(30):
            mod.score_log_batch(batch)
            mod.score_log_batch._original(batch)
        m_runs = []
        p_runs = []
        for _ in range(5):
            t0 = time.perf_counter_ns()
            for _ in range(100):
                mod.score_log_batch(batch)
            m_runs.append(time.perf_counter_ns() - t0)
            t0 = time.perf_counter_ns()
            for _ in range(100):
                mod.score_log_batch._original(batch)
            p_runs.append(time.perf_counter_ns() - t0)
        med_m = statistics.median(m_runs)
        med_p = statistics.median(p_runs)
        assert med_m < med_p * 1.25, f"Expected native ETL parity within 1.25x of Python ({med_m}ns vs {med_p}ns)"
    finally:
        sys.modules.pop("a7_etl", None)


