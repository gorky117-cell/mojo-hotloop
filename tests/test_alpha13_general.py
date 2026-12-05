# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.13 compiler generalization & independent unseen holdout coverage taxonomy."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import warnings

import pytest


ROOT = Path(__file__).resolve().parent.parent

ALPHA13_SRC = """from hotloop import hotloop

@hotloop
def format_log_entry(lvl: str, code: int, ok: bool) -> str:
    return f"[{lvl}] code={code} ok={ok}"

@hotloop
def build_tag_or_self(flag: bool, name: str, tag: int) -> str:
    if flag:
        return name
    return f"{name}#{tag}"

@hotloop(force_native=True)
def join_csv_row(a: str, b: str, count: int) -> str:
    return "|".join([a.strip(), b.strip(), f"n={count}"])

@hotloop(force_native=True)
def mixed_branch_fstr(s: str, n: int) -> str:
    if not s:
        return ""
    return f"{s}:{n}"

@hotloop(force_native=True)
def count_and_find_tags(tags: list[str], target: str, start: int) -> list[int]:
    c: int = tags.count(target)
    has_it: int = 1 if target in tags else 0
    idx: int = tags.index(target, start)
    return [c, has_it, idx]

@hotloop
def unpack_split_kv(line: str) -> str:
    k, v = line.strip().split("=", 1)
    return f"{k.strip()}::{v.strip()}"

@hotloop(force_native=True)
def unpack_str_list_pair(pair: list[str], nums: list[int]) -> str:
    a, b = pair
    x, y = nums
    return f"{a}+{b}={x + y}"

@hotloop(force_native=True)
def sorted_gen_and_dict(items: list[str], threshold: int) -> list[str]:
    counts: dict[str, int] = {}
    for it in items:
        counts[it] = counts.get(it, 0) + 1
    if threshold <= 0 or "anchor" in counts.keys():
        return sorted(k for k in counts if counts[k] >= threshold)
    return sorted(k for k in counts if counts[k] > threshold)

@hotloop
def pow_and_mod_check(a: int, b: int, fx: float, fy: float) -> float:
    return pow(a, b) + pow(fx, fy)

@hotloop
def size_routed_kv_holdout(blob: str) -> list[str]:
    out: list[str] = []
    for raw in blob.splitlines():
        line: str = raw.strip()
        if not line or line.startswith(";"):
            continue
        k, v = line.split("=", 1)
        out.append(f"{k.strip()}={v.strip()}")
    return out

@hotloop
def semantic_fallback_upper_holdout(s: str) -> str:
    return f"[{s.strip().upper()}]"
"""


def _build_and_load(tmp_path: Path, name: str, src: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(src, encoding="utf-8")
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


def test_alpha13_generalization_and_holdout_matrix(tmp_path):
    mod = _build_and_load(tmp_path, "alpha13_gen_mod", ALPHA13_SRC)
    mojo_src = next(tmp_path.rglob("*.mojo")).read_text(encoding="utf-8")

    # Verify direct PyObjectPtr string returns and tree-shaken helpers in generated Mojo
    assert "def _native_format_log_entry(" in mojo_src
    assert ") raises -> PyObjectPtr:" in mojo_src.split("def _native_format_log_entry(")[1].split("\n")[0]
    assert ".to_pyobject_ptr()" in mojo_src.split("def _native_format_log_entry(")[1].split("\ndef ")[0]
    assert "_py_list_count_strview" in mojo_src
    assert "_py_list_index_strview" in mojo_src

    outcomes = []

    # 1. direct_pystr_ret on non-tagged, tagged, join, and mixed-branch -> str
    for lvl, code, ok in [("INFO", 200, True), ("WARN", -7, False), ("αβγ-" + "z" * 300, 999999, True)]:
        assert mod.format_log_entry(lvl, code, ok) == mod.format_log_entry._original(lvl, code, ok)
        assert mod.format_log_entry._last_backend == "native"
    outcomes.append(("format_log_entry", mod.format_log_entry._last_backend, True))

    s_keep = "alpha_keep_identity_check"
    r_id = mod.build_tag_or_self(True, s_keep, 1)
    assert r_id == s_keep and r_id is s_keep
    assert mod.build_tag_or_self._last_backend == "native"
    assert mod.build_tag_or_self(False, s_keep, 42) == mod.build_tag_or_self._original(False, s_keep, 42)
    assert mod.build_tag_or_self._last_backend == "native"
    outcomes.append(("build_tag_or_self", mod.build_tag_or_self._last_backend, True))

    assert mod.join_csv_row("  foo ", " bar  ", 12) == "foo|bar|n=12"
    assert mod.join_csv_row._last_backend == "native"
    outcomes.append(("join_csv_row", mod.join_csv_row._last_backend, True))

    assert mod.mixed_branch_fstr("", 5) == ""
    assert mod.mixed_branch_fstr("ok", 5) == "ok:5"
    assert mod.mixed_branch_fstr._last_backend == "native"

    # 2. _PyListStrView .count() & .index() including UTF-8 and missing ValueError parity
    tags = ["go", "café", "rust", "café", "日本語", "go"]
    assert mod.count_and_find_tags(tags, "café", 0) == mod.count_and_find_tags._original(tags, "café", 0)
    assert mod.count_and_find_tags._last_backend == "native"
    assert mod.count_and_find_tags(tags, "café", 2) == [2, 1, 3]
    assert mod.count_and_find_tags._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            mod.count_and_find_tags(tags, "missing", 0)
        assert mod.count_and_find_tags._last_backend == "native"
    outcomes.append(("count_and_find_tags", "native", True))

    # 3. Sequence unpacking of List[str] / _PyListStrView / List[int] + length mismatch fallback
    assert mod.unpack_split_kv("  key = a=b  ") == "key::a=b"
    assert mod.unpack_split_kv._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            mod.unpack_split_kv("no_equals_here")
        assert mod.unpack_split_kv._last_backend.startswith("python_fallback")
    outcomes.append(("unpack_split_kv", "native", True))

    assert mod.unpack_str_list_pair(["lhs", "rhs"], [10, 32]) == "lhs+rhs=42"
    assert mod.unpack_str_list_pair._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError):
            mod.unpack_str_list_pair(["only_one"], [1, 2])
    outcomes.append(("unpack_str_list_pair", "native", True))

    # 4. sorted(<GeneratorExp>) + k in dict.keys() + pow(a, b)
    words = ["anchor", "beta", "alpha", "beta", "gamma", "alpha", "alpha"]
    assert mod.sorted_gen_and_dict(words, 2) == mod.sorted_gen_and_dict._original(words, 2)
    assert mod.sorted_gen_and_dict._last_backend == "native"
    assert mod.sorted_gen_and_dict(["x", "y", "y"], 1) == mod.sorted_gen_and_dict._original(["x", "y", "y"], 1) == ["y"]
    assert mod.sorted_gen_and_dict._last_backend == "native"
    assert mod.sorted_gen_and_dict(["x", "y", "y"], 0) == mod.sorted_gen_and_dict._original(["x", "y", "y"], 0) == ["x", "y"]
    assert mod.sorted_gen_and_dict._last_backend == "native"
    outcomes.append(("sorted_gen_and_dict", "native", True))

    assert mod.pow_and_mod_check(2, 5, 4.0, 0.5) == pytest.approx(34.0)
    assert mod.pow_and_mod_check._last_backend == "native"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod.pow_and_mod_check(2, -1, 4.0, 0.5) == pytest.approx(2.5)
        assert mod.pow_and_mod_check._last_backend == "python_fallback_semantics"
    outcomes.append(("pow_and_mod_check[pos]", "native", True))
    outcomes.append(("pow_and_mod_check[neg_int_exp]", mod.pow_and_mod_check._last_backend, True))

    # 5. Size-aware holdout + semantic fallback + unsupported syntax fallback
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        short_kv = "a = 1\nb = 2"
        assert mod.size_routed_kv_holdout(short_kv) == ["a=1", "b=2"]
        assert mod.size_routed_kv_holdout._last_backend == "python_fallback_slower"
        outcomes.append(("size_routed_kv_holdout[short]", mod.size_routed_kv_holdout._last_backend, True))

        long_kv = "\n".join(f"key_{i} = val_{i}" if i % 3 else f"; skip {i}" for i in range(40))
        assert mod.size_routed_kv_holdout(long_kv) == mod.size_routed_kv_holdout._original(long_kv)
        assert mod.size_routed_kv_holdout._last_backend == "native"
        outcomes.append(("size_routed_kv_holdout[long]", mod.size_routed_kv_holdout._last_backend, True))

        assert mod.semantic_fallback_upper_holdout("café") == "[CAFÉ]"
        assert mod.semantic_fallback_upper_holdout._last_backend == "python_fallback_semantics"
        outcomes.append(("semantic_fallback_upper_holdout", mod.semantic_fallback_upper_holdout._last_backend, True))

        from hotloop import hotloop

        @hotloop
        def unsupported_set_holdout(xs: list[int]) -> int:
            seen = {x * 2 for x in xs}
            return len(seen)

        assert unsupported_set_holdout([1, 2, 2, 3]) == 3
        assert unsupported_set_holdout._last_backend.startswith("python_fallback")
        outcomes.append(("unsupported_set_holdout", unsupported_set_holdout._last_backend, True))

    assert all(ok for _, _, ok in outcomes)
