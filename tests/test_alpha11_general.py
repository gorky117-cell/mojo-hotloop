# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.11 compiler generalization, zero-copy string pipelines, single-eval subscript, and unseen holdouts."""

from __future__ import annotations

import gc
import importlib.util
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import warnings

import pytest


ROOT = Path(__file__).resolve().parent.parent

ALPHA11_SRC = """from hotloop import hotloop

@hotloop(force_native=True)
def pipeline_log_parser(records: list[str], target_tag: str) -> list[int]:
    hits: int = 0
    klen_sum: int = 0
    score_sum: int = 0
    rev_len: int = 0
    has_tag: int = 1 if target_tag in records else 0
    ordered: list[str] = sorted(records, reverse=True)
    for idx, rec in enumerate(records):
        s: str = rec.strip()
        if not s or s.startswith("#"):
            continue
        k, sep, v = s.partition("=")
        if sep:
            head: str = v.strip().split()[0]
            if head.isdigit():
                score_sum += int(head)
            if target_tag in v:
                hits += 1
                klen_sum += len(k.strip()) + idx
    for r in reversed(records):
        rev_len = len(r)
        break
    top_len: int = len(ordered[0]) if len(ordered) > 0 else 0
    return [hits, klen_sum, score_sum, has_tag, rev_len, top_len]

@hotloop(force_native=True)
def extract_url_segments(url: str, sep: str) -> list[str]:
    p0: str = url.strip().partition(sep)[2]
    p_neg: str = url.partition(sep)[-1]
    r0: str = url.strip().rpartition(sep)[0]
    r_neg: str = url.rpartition(sep)[-3]
    w0: str = url.strip().split()[0]
    w_last: str = url.strip().split()[-1]
    c0: str = url.rsplit(":", -1)[0]
    return [p0, p_neg, r0, r_neg, w0, w_last, c0]

def _make_seq(n: int) -> list[int]:
    return [n * 2, n * 3 + 1, n * 5 + 2]

@hotloop(force_native=True)
def eval_once_subscript(n: int, idx: int) -> int:
    return _make_seq(n)[idx]

@hotloop(force_native=True)
def edge_split_subscripts(s: str, sep: str, maxs: int) -> list[str]:
    a: str = s.split(sep, maxs)[0]
    b: str = s.split(sep, maxs)[-1]
    c: str = s.rsplit(sep, maxs)[0]
    d: str = s.rsplit(sep, maxs)[-1]
    return [a, b, c, d]

@hotloop(force_native=True)
def first_ws_token(s: str) -> str:
    return s.strip().split()[0]

@hotloop(force_native=True)
def last_ws_token(s: str) -> str:
    return s.split()[-1]

@hotloop(force_native=True)
def zero_maxsplit_ws(s: str) -> str:
    return s.split(None, 0)[0]
"""


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(ALPHA11_SRC, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    subprocess.run(
        [sys.executable, "-m", "hotloop.cli", "build", str(mod_path), "--no-verify"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_alpha11_zero_copy_pipelines_and_split_edges(tmp_path: Path):
    mod = _build_and_load(tmp_path, f"a11_gen_{tmp_path.name}")
    try:
        records = [
            f"  service_{i % 7} = {(i * 19) % 500} ms tag={(i % 5)} "
            if i % 4 else "  # comment row  "
            for i in range(180)
        ] + ["exact_target"]
        assert mod.pipeline_log_parser(records, "exact_target") == mod.pipeline_log_parser._original(records, "exact_target")
        assert mod.pipeline_log_parser._last_backend == "native"
        assert mod.pipeline_log_parser([], "x") == [0, 0, 0, 0, 0, 0]

        # Non-ASCII unicode triggers safe fallback if non-ASCII hits Python paths or runs natively cleanly
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            u_recs = ["  café = 42 🚀 ", "omega = 99 ", "# skip"]
            assert mod.pipeline_log_parser(u_recs, "🚀") == mod.pipeline_log_parser._original(u_recs, "🚀")

        # URL segment extraction parity
        for u, sep in [
            ("  https://host:8080/v1/items  ", "/"),
            ("no_sep_here", "/"),
            ("  alpha:beta  gamma:delta  ", ":"),
        ]:
            assert mod.extract_url_segments(u, sep) == mod.extract_url_segments._original(u, sep)
            assert mod.extract_url_segments._last_backend == "native"

        # Single-evaluation subscript & bounds parity
        for idx in (0, 1, 2, -1, -3):
            assert mod.eval_once_subscript(11, idx) == mod.eval_once_subscript._original(11, idx)
            assert mod.eval_once_subscript._last_backend == "native"
        with pytest.raises(IndexError):
            mod.eval_once_subscript(11, 3)

        # Overlapping separator split/rsplit [0] and [-1] exact parity ("aaa".split("aa") == ["", "a"])
        for s, sep, ms in [
            ("aaa", "aa", -1),
            ("aaaa", "aa", 1),
            ("", ":", 0),
            ("a:b:c", ":", -1),
            ("a:b:c", ":", 1),
        ]:
            assert mod.edge_split_subscripts(s, sep, ms) == mod.edge_split_subscripts._original(s, sep, ms)
            assert mod.edge_split_subscripts._last_backend == "native"
        with pytest.raises(ValueError):
            mod.edge_split_subscripts("abc", "", -1)

        # Whitespace split()[0] and [-1] with Unicode whitespace & empty IndexError
        for s in ["  \u2003café\t🚀 ", "single", "  first  middle  last \n"]:
            assert mod.first_ws_token(s) == mod.first_ws_token._original(s)
            assert mod.last_ws_token(s) == mod.last_ws_token._original(s)
            assert mod.zero_maxsplit_ws(s) == mod.zero_maxsplit_ws._original(s)
        for empty_s in ["", "   \t\u2003\n "]:
            with pytest.raises(IndexError):
                mod.first_ws_token(empty_s)
            with pytest.raises(IndexError):
                mod.last_ws_token(empty_s)
            with pytest.raises(IndexError):
                mod.zero_maxsplit_ws(empty_s)
    finally:
        sys.modules.pop(f"a11_gen_{tmp_path.name}", None)


def test_alpha11_zero_copy_pipeline_speedup(tmp_path: Path):
    mod = _build_and_load(tmp_path, f"a11_spd_{tmp_path.name}")
    try:
        records = [
            f"  service_{i % 11} = {(i * 17) % 400} ms tag={(i % 5)} "
            if i % 5 else "  # skip"
            for i in range(220)
        ]
        assert mod.pipeline_log_parser(records, "tag=2") == mod.pipeline_log_parser._original(records, "tag=2")
        assert mod.pipeline_log_parser._last_backend == "native"
        iters = 80
        m_samples, p_samples = [], []
        for r in range(15):
            gc.disable()
            if r % 2 == 0:
                t0 = time.perf_counter_ns()
                for _ in range(iters):
                    mod.pipeline_log_parser(records, "tag=2")
                t1 = time.perf_counter_ns()
                for _ in range(iters):
                    mod.pipeline_log_parser._original(records, "tag=2")
                t2 = time.perf_counter_ns()
                m_samples.append((t1 - t0) / iters)
                p_samples.append((t2 - t1) / iters)
            else:
                t0 = time.perf_counter_ns()
                for _ in range(iters):
                    mod.pipeline_log_parser._original(records, "tag=2")
                t1 = time.perf_counter_ns()
                for _ in range(iters):
                    mod.pipeline_log_parser(records, "tag=2")
                t2 = time.perf_counter_ns()
                p_samples.append((t1 - t0) / iters)
                m_samples.append((t2 - t1) / iters)
            gc.enable()
        speedup = statistics.median(p_samples) / statistics.median(m_samples)
        assert speedup >= 2.0, f"Expected >=2.0x speedup for pipeline_log_parser, got {speedup:.2f}x"
    finally:
        sys.modules.pop(f"a11_spd_{tmp_path.name}", None)
