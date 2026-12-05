# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.10 compiler generalization, partition/rpartition, basic f-strings, and unseen holdouts."""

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

ALPHA10_SRC = """from hotloop import hotloop

@hotloop(force_native=True)
def parse_kv_partition(blob: str) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        line: str = raw.strip()
        if not line or line.startswith("#"):
            continue
        k, sep, v = line.partition("=")
        if sep:
            out.append(f"{k.strip().lower()}->{v.strip()}")
        else:
            out.append(f"raw:{k}")
    return out

@hotloop(force_native=True)
def split_url_leaf(path: str, sep: str) -> str:
    prefix, hit, leaf = path.strip().rpartition(sep)
    tag: str = f"[{len(prefix)}|{hit}|{leaf}]"
    tail_sub: str = path.partition(sep)[2]
    return f"{tag}:{len(tail_sub)}"

@hotloop(force_native=True)
def format_status_flags(name: str, count: int, active: bool) -> str:
    return f"{name}={count} active={active} empty={''} literal=ok"

@hotloop(force_native=True)
def filter_batch_records(records: list[str], needle: str) -> list[int]:
    hits: int = 0
    total_len: int = 0
    rev_first: int = 0
    has_needle: int = 1 if needle in records else 0
    ordered: list[str] = sorted(records, reverse=True)
    for idx, rec in enumerate(records):
        s: str = rec.strip()
        if not s or s.startswith("#"):
            continue
        k, sep, v = s.partition(":")
        if sep and needle in v:
            hits += 1
            total_len += len(k.strip()) + idx
    for r in reversed(records):
        rev_first = len(r)
        break
    last_len: int = len(ordered[0]) if len(ordered) > 0 else 0
    return [hits, total_len, has_needle, rev_first, last_len]

@hotloop
def classify_events_default(lines: list[str]) -> list[int]:
    crit: int = 0
    warn: int = 0
    score: int = 0
    for raw in lines:
        s: str = raw.strip()
        if not s:
            continue
        if s.startswith(("CRIT:", "FATAL:")):
            crit += 1
        elif s.startswith("WARN:"):
            warn += 1
        _, eq, val = s.partition("ms=")
        if eq:
            head = val.strip().split()[0]
            if head.isdigit():
                score += int(head)
    return [crit, warn, score]
"""


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(ALPHA10_SRC, encoding="utf-8")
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


def test_alpha10_partition_and_fstrings_parity(tmp_path: Path):
    mod = _build_and_load(tmp_path, "a10_general_mod_1")
    ascii_blob = "\n  HOST = api.example.com  \n# comment\n  MODE=prod\nPLAIN_TOKEN\n  PORT = 8080 \n"
    assert mod.parse_kv_partition(ascii_blob) == mod.parse_kv_partition._original(ascii_blob)
    assert mod.parse_kv_partition._last_backend == "native"

    # Non-ASCII key with .lower() must fall back cleanly to Python with exact parity
    unicode_blob = "\n  café = 42 🚀 \n"
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert mod.parse_kv_partition(unicode_blob) == mod.parse_kv_partition._original(unicode_blob)
        assert mod.parse_kv_partition._last_backend != "native"

    for p, sep in [
        ("  /v1/users/profile/99 ", "/"),
        ("no_separator_here", "/"),
        ("/a::b::café", "::"),
        ("", "/"),
    ]:
        assert mod.split_url_leaf(p, sep) == mod.split_url_leaf._original(p, sep)
        assert mod.split_url_leaf._last_backend == "native"

    with pytest.raises(ValueError):
        mod.split_url_leaf("abc", "")

    for nm, cnt, act in [("node-1", 0, False), ("café", -42, True), ("", 9999999999, True)]:
        assert mod.format_status_flags(nm, cnt, act) == mod.format_status_flags._original(nm, cnt, act)
        assert mod.format_status_flags._last_backend == "native"

    # Uncompiled / unsupported f-string float spec must fall back cleanly to Python
    from hotloop import hotloop as _hl
    @ _hl
    def format_float_spec_fallback(x: float) -> str:
        return f"{x:.3f}"
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        assert format_float_spec_fallback(3.14159) == "3.142"
        assert format_float_spec_fallback._last_backend != "native"


def test_alpha10_strview_list_and_holdouts_parity_and_speed(tmp_path: Path):
    mod = _build_and_load(tmp_path, "a10_general_mod_2")
    records = [
        f"  key_{i} : val={'ok' if i % 3 else 'ERR_HIT'}  " if i % 7 else " # skip "
        for i in range(160)
    ] + ["ERR_HIT"]
    assert mod.filter_batch_records(records, "ERR_HIT") == mod.filter_batch_records._original(records, "ERR_HIT")
    assert mod.filter_batch_records._last_backend == "native"

    assert mod.filter_batch_records([], "x") == mod.filter_batch_records._original([], "x")
    assert mod.filter_batch_records._last_backend == "native"

    # Unicode list items must still produce exact CPython counts/lengths
    u_records = ["  a:café ", " b:🚀 "]
    assert mod.filter_batch_records(u_records, "🚀") == mod.filter_batch_records._original(u_records, "🚀")
    assert mod.filter_batch_records._last_backend == "native"

    # Default native routing on unseen event log batch
    logs = [
        f"{'CRIT' if i % 9 == 0 else ('WARN' if i % 4 == 0 else 'INFO')}: path=/api/v2 ms={(i * 19) % 250} ok"
        for i in range(200)
    ]
    assert mod.classify_events_default(logs) == mod.classify_events_default._original(logs)
    assert mod.classify_events_default._last_backend == "native"

    def bench_pair_us(fn_a, fn_b, arg, iters=60, rounds=11):
        for _ in range(5):
            fn_a(arg)
            fn_b(arg)
        sa, sb = [], []
        for r in range(rounds):
            pair = ((fn_a, sa), (fn_b, sb)) if (r % 2 == 0) else ((fn_b, sb), (fn_a, sa))
            for fn, out in pair:
                gc.disable()
                t0 = time.perf_counter_ns()
                for _ in range(iters):
                    fn(arg)
                t1 = time.perf_counter_ns()
                gc.enable()
                out.append((t1 - t0) / (iters * 1000.0))
        return statistics.median(sa), statistics.median(sb)

    t_mojo, t_py = bench_pair_us(mod.classify_events_default, mod.classify_events_default._original, logs)
    assert t_mojo < t_py * 1.15
