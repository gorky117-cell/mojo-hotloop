"""Alpha.9 compiler generalization and unseen holdout verification suite."""

from __future__ import annotations

import gc
import importlib.util
import os
import statistics
import subprocess
import sys
import time
import warnings
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent

HOLDOUT_SRC = """from hotloop import hotloop

@hotloop
def parse_endpoint_id(path: str) -> str:
    clean: str = path.strip().removeprefix("/api/v2/").removesuffix(".json")
    parts: list[str] = clean.rsplit("/", 1)
    tail: str = parts[-1] if len(parts) > 0 else ""
    if tail.isdigit():
        return tail.zfill(6)
    return clean.lower()

@hotloop
def sum_hex_flags(blob: str) -> int:
    total: int = 0
    for tok in blob.split():
        clean: str = tok.strip().removeprefix("flags=")
        val: int = int(clean, 0)
        total += val
    return total

@hotloop
def split_and_pad_ids(raw: str, max_splits: int) -> list[str]:
    parts: list[str] = raw.rsplit("::", max_splits)
    out: list[str] = []
    for p in parts:
        out.append(p.strip().zfill(4))
    return out

@hotloop(force_native=True)
def batch_kv_tally(blob: str) -> list[int]:
    counts: dict[str, int] = {}
    bad: int = 0
    hex_sum: int = 0
    for line in blob.splitlines():
        s: str = line.strip()
        if not s or s.startswith("#"):
            continue
        cols: list[str] = s.replace(";", "|").split("|")
        if len(cols) < 2:
            bad += 1
            continue
        key: str = cols[0].strip().lower()
        val_s: str = cols[1].strip()
        if val_s.startswith("0x") or val_s.startswith("0X"):
            hex_sum += int(val_s, 16)
        elif val_s.lstrip("-").isdigit():
            hex_sum += int(val_s)
        else:
            bad += 1
            continue
        _ = counts.setdefault(key, 0)
        counts[key] = counts[key] + 1
    return [len(counts), hex_sum, bad]

@hotloop
def parse_signed_base(s: str, base: int) -> int:
    return int(s, base)
"""


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(HOLDOUT_SRC, encoding="utf-8")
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


def test_alpha9_string_and_base_parity_and_edge_cases(tmp_path: Path):
    mod = _build_and_load(tmp_path, f"a9_gen_{tmp_path.name}")

    # 1. removeprefix / removesuffix / rsplit / zfill
    for inp in [
        "  /api/v2/users/42.json  ",
        "/api/v2/items/abc.json",
        "no_prefix_here",
        "",
        "/api/v2/.json",
        "  /api/v2/café/7.json ",
    ]:
        assert mod.parse_endpoint_id(inp) == mod.parse_endpoint_id._original(inp)
        assert mod.parse_endpoint_id._last_backend == "native"

    # 2. Lazy whitespace split() + int(s, 0) + removeprefix
    for blob in [
        "",
        "   \t \n  ",
        "flags=0x10  flags=0b1010\t0o77  -42  00_0 ",
        "  flags=0XFF flags=+12   ",
    ]:
        assert mod.sum_hex_flags(blob) == mod.sum_hex_flags._original(blob)
        assert mod.sum_hex_flags._last_backend == "native"

    # 3. rsplit forced-native vs default perf fallback
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.split_and_pad_ids("a::b::c::d", 2) == mod.split_and_pad_ids._original("a::b::c::d", 2)
        assert mod.split_and_pad_ids._last_backend == "python_fallback_slower"
        mod.split_and_pad_ids._force_native = True
        assert mod.split_and_pad_ids("a::b::c::d", 2) == ["a::b", "000c", "000d"]
        assert mod.split_and_pad_ids._last_backend == "native"
        assert mod.split_and_pad_ids("-5::+7::abc", -1) == ["-005", "+007", "0abc"]

    # 4. batch_kv_tally combining splitlines, strip().lower(), 2-byte split, int(s, 16), dict.setdefault
    sample_blob = "\n".join(
        [f" SVC_{i % 6} ; 0x{(i * 13) % 256:x} " if i % 4 else f" svc_{i % 6} | -{i} " for i in range(120)]
        + ["# comment", "   ", "badrow", "ok | invalid"]
    )
    assert mod.batch_kv_tally(sample_blob) == mod.batch_kv_tally._original(sample_blob)
    assert mod.batch_kv_tally._last_backend == "native"

    # 5. int(s, base) parity and ValueError / overflow handling
    for s, b in [
        ("0x_1", 16),
        ("0x_1", 0),
        ("-0b101_0", 2),
        ("+0o7_7", 8),
        ("zz", 36),
        ("  101  ", 2),
        ("00_0", 0),
    ]:
        assert mod.parse_signed_base(s, b) == mod.parse_signed_base._original(s, b)
        assert mod.parse_signed_base._last_backend == "native"

    for bad_s, bad_b in [("", 10), ("_1", 16), ("0x_", 16), ("012", 0), ("9", 8), ("12", 1), ("12", 37)]:
        with pytest.raises(ValueError):
            mod.parse_signed_base(bad_s, bad_b)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        big_hex = "0x" + "f" * 24
        assert mod.parse_signed_base(big_hex, 16) == int(big_hex, 16)
        assert mod.parse_signed_base._last_backend == "python_fallback_overflow"


def test_alpha9_holdout_speedup(tmp_path: Path):
    mod = _build_and_load(tmp_path, f"a9_spd_{tmp_path.name}")
    blob = "  ".join(f"flags=0x{(i * 7) % 256:x}" for i in range(180))
    assert mod.sum_hex_flags(blob) == mod.sum_hex_flags._original(blob)

    for _ in range(4):
        mod.sum_hex_flags(blob)
        mod.sum_hex_flags._original(blob)

    tm, tp = [], []
    for r in range(15):
        for w in ((0, 1) if r % 2 == 0 else (1, 0)):
            gc.disable()
            t0 = time.perf_counter_ns()
            for _ in range(30):
                (mod.sum_hex_flags if w == 0 else mod.sum_hex_flags._original)(blob)
            dt = (time.perf_counter_ns() - t0) / 30000.0
            gc.enable()
            (tm if w == 0 else tp).append(dt)
    ratio = statistics.median(tp) / statistics.median(tm)
    assert ratio > 1.2, f"Expected >1.2x speedup on sum_hex_flags, got {ratio:.2f}x"
