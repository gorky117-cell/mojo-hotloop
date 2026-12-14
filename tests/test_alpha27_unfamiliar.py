# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.27 unfamiliar real-world workflow corpus & negative fallback controls."""
from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import numpy as np
import pytest


UNFAMILIAR27_SRC = """
import math
from hotloop import hotloop

@hotloop(force_native=True)
def http_status_window_audit(lines: list[str]) -> str:
    counts: dict[str, int] = {}
    ok_2xx: int = 0
    err_45: int = 0
    methods = {"GET", "POST", "PUT", "DELETE"}
    valid_m: int = 0
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        p1 = s.split(" ", 2)
        if len(p1) < 3:
            continue
        m = p1[0]
        if m in methods:
            valid_m += 1
        code = int(p1[1])
        if 200 <= code <= 299 or code == 304:
            ok_2xx += 1
        elif 400 <= code <= 599:
            err_45 += 1
        if p1[2].strip() in {"timeout", "reset", "oom"}:
            counts[m] = counts.get(m, 0) + 1
    return f"m={valid_m}|ok={ok_2xx}|err={err_45}|get_err={counts.get('GET', 0)}"

@hotloop(force_native=True)
def ascii_log_token_histogram(blobs: list[str]) -> int:
    seen: set[str] = {"SYS", "BOOT"}
    letters: int = 0
    digits: int = 0
    for b in blobs:
        n: int = len(b)
        i: int = 0
        while i < n:
            ch = b[i]
            if (ch >= "A" and ch <= "Z") or (ch >= "a" and ch <= "z"):
                letters += 1
            elif ch >= "0" and ch <= "9":
                digits += 1
            i += 1
        head = b.strip()
        if head.startswith("[") and len(head) >= 5:
            tag = head[1:4]
            if tag not in {"DBG", "NOP"}:
                seen.add(tag)
    return letters * 3 + digits + len(seen) * 10

@hotloop
def moving_bandpass_zscore(arr: list[float], lo: float, hi: float) -> float:
    return sum(math.sqrt(abs(x)) for x in arr if x >= lo and x <= hi)

@hotloop
def weighted_strict_percentile_dot(xs: list[float], ys: list[float], cap: float) -> float:
    tot: float = 0.0
    for x, y in zip(xs, ys, strict=True):
        vx = cap if x > cap else (-cap if x < -cap else x)
        tot += vx * y
    return tot

@hotloop
def packet_checksum_anomaly(vals: list[int]) -> int:
    flagged = {0, 255, 65535, 65536}
    clean_sum: int = 0
    hit: int = 0
    for v in vals:
        if 0 <= v <= 65535:
            clean_sum += v
        if v in flagged:
            hit += 1
    return clean_sum + hit * 1000

@hotloop
def interval_dp_edit_cost(s1: str, s2: str) -> int:
    m: int = len(s1)
    n: int = len(s2)
    prev = [j for j in range(n + 1)]
    curr = [0 for _ in range(n + 1)]
    for i in range(1, m + 1):
        curr[0] = i
        c1 = ord(s1[i - 1])
        for j in range(1, n + 1):
            cost = 0 if c1 == ord(s2[j - 1]) else 2
            sub = prev[j - 1] + cost
            ins = curr[j - 1] + 1
            dlt = prev[j] + 1
            best = sub if sub < ins else ins
            curr[j] = best if best < dlt else dlt
        prev, curr = curr, prev
    return prev[n]

@hotloop
def run_length_ascii_digest(text: str) -> int:
    n: int = len(text)
    if n == 0:
        return 0
    acc: int = 0
    i: int = 0
    while i < n:
        ch = text[i]
        run_len: int = 1
        while i + run_len < n and text[i + run_len] == ch:
            run_len += 1
        if 48 <= ord(ch) <= 57 or 65 <= ord(ch) <= 90:
            acc += run_len * 3
        else:
            acc += run_len
        i += run_len
    return acc

@hotloop
def sensor_threshold_band(samples: list[int], flags: list[int]) -> int:
    bad_codes = {13, 404, 500, 999}
    ok: int = 0
    for s, f in zip(samples, flags, strict=True):
        if -100 <= s <= 100 and f not in bad_codes:
            ok += 1
    return ok
"""

NEG27_SRC = """
import math
from hotloop import hotloop

@hotloop
def floor_control_a27(x: float) -> int:
    return math.floor(x)

@hotloop
def set_escape_control_a27(x: int) -> set[int]:
    s = {x, x + 10}
    return s
"""


def test_alpha27_unfamiliar_positive_and_negative(tmp_path):
    p = tmp_path / "uf27.py"
    p.write_text(UNFAMILIAR27_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    spec = importlib.util.spec_from_file_location("uf27", p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["uf27"] = mod
    spec.loader.exec_module(mod)

    logs = [
        "# header",
        "GET 200 ok",
        "POST 504 timeout",
        "GET 408 timeout",
        "PUT 304 cached",
        "PATCH 204 ok",
        "GET 502 reset",
    ] * 15
    assert mod.http_status_window_audit(logs) == mod.http_status_window_audit._original(logs)
    assert mod.http_status_window_audit._last_backend == "native"

    blobs = ["[ERR] A12b ", "[SYS] OK9 ", "[NOP] 007 ", "[API] xyz "] * 20
    assert mod.ascii_log_token_histogram(blobs) == mod.ascii_log_token_histogram._original(blobs)
    assert mod.ascii_log_token_histogram._last_backend == "native"

    rng = np.random.default_rng(2727)
    base_f = rng.uniform(-10.0, 20.0, size=400)
    ro_f = base_f[::-2]
    ro_f.flags.writeable = False
    assert math.isclose(
        float(mod.moving_bandpass_zscore(ro_f, -2.5, 12.5)),
        float(mod.moving_bandpass_zscore._original(ro_f, -2.5, 12.5)),
        rel_tol=1e-12,
    )
    assert mod.moving_bandpass_zscore._last_backend == "native"

    xs = base_f[::2].copy()
    ys = base_f[1::2].copy()
    xs.flags.writeable = False
    ys.flags.writeable = False
    assert math.isclose(
        float(mod.weighted_strict_percentile_dot(xs, ys, 5.0)),
        float(mod.weighted_strict_percentile_dot._original(xs, ys, 5.0)),
        rel_tol=1e-12,
    )
    assert mod.weighted_strict_percentile_dot._last_backend == "native"

    ro_i = np.array([0, 255, 65535, 65536, 123, -5, 70000] * 30, dtype=np.int64)[::2]
    ro_i.flags.writeable = False
    assert mod.packet_checksum_anomaly(ro_i) == mod.packet_checksum_anomaly._original(ro_i)
    assert mod.packet_checksum_anomaly._last_backend == "native"

    assert mod.interval_dp_edit_cost("kitten🚀abc", "sitting🚀adc") == mod.interval_dp_edit_cost._original("kitten🚀abc", "sitting🚀adc")
    assert mod.interval_dp_edit_cost._last_backend == "native"

    txt_d = "AAAABBB11222xxx   \tZZ" * 5
    assert mod.run_length_ascii_digest(txt_d) == mod.run_length_ascii_digest._original(txt_d)
    assert mod.run_length_ascii_digest._last_backend == "native"

    arr_s = np.arange(-120, 120, dtype=np.int64)
    arr_f = np.array([0, 13, 1, 404, 2, 500, 3, 999] * 30, dtype=np.int64)
    assert mod.sensor_threshold_band(arr_s, arr_f) == mod.sensor_threshold_band._original(arr_s, arr_f)
    assert mod.sensor_threshold_band._last_backend == "native"

    from hotloop.backends.mojo import MojoBackend
    np_f = tmp_path / "neg27.py"
    np_f.write_text(NEG27_SRC, encoding="utf-8")
    ok_n, _, _ = MojoBackend().build_ast(np_f)
    assert not ok_n
    spec_n = importlib.util.spec_from_file_location("neg27", np_f)
    assert spec_n is not None and spec_n.loader is not None
    mod_n = importlib.util.module_from_spec(spec_n)
    spec_n.loader.exec_module(mod_n)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod_n.floor_control_a27(3.9) == 3
        assert mod_n.floor_control_a27._last_backend.startswith("python_fallback")
        assert mod_n.set_escape_control_a27(5) == {5, 15}
        assert mod_n.set_escape_control_a27._last_backend.startswith("python_fallback")
