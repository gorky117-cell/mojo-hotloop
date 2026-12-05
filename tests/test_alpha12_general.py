# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Alpha.12 compiler generalization: ByteBuf f-strings, streaming join, StrView removeprefix/suffix, size-aware str->list[str] routing."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys
import subprocess
import warnings

import pytest


ROOT = Path(__file__).resolve().parent.parent

ALPHA12_SRC = """from hotloop import hotloop

@hotloop
def parse_kv_auto(blob: str) -> list[str]:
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
def format_flags_direct(name: str, count: int, active: bool) -> str:
    return f"{name}={count} active={active}"

@hotloop(force_native=True)
def strip_prefix_suffix_unicode(path: str, pfx: str, sfx: str) -> str:
    trimmed: str = path.strip().removeprefix(pfx).removesuffix(sfx)
    head, sep, tail = trimmed.partition("?")
    return f"[{head.strip()}|{sep}|{tail.removeprefix('q=')}]={len(trimmed)}"

@hotloop(force_native=True)
def strip_prefix_suffix_chain(path: str, pfx: str, sfx: str) -> str:
    trimmed: str = path.strip().removeprefix(pfx).removesuffix(sfx)
    head, sep, tail = trimmed.partition("?")
    return f"[{head.strip().upper()}|{sep}|{tail.removeprefix('q=')}]={len(trimmed)}"

@hotloop(force_native=True)
def join_genexp_csv(blob: str, sep: str) -> str:
    return sep.join(f"[{w.strip().lower()}]" for w in blob.splitlines() if w.strip() and not w.strip().startswith("#"))

@hotloop(force_native=True)
def join_genexp_raw_identity(blob: str, sep: str) -> str:
    return sep.join(w.strip() for w in blob.splitlines() if w.strip())

@hotloop(force_native=True)
def join_nested_gen(blob: str) -> str:
    return "|".join(f"#{tok.removeprefix('id:')}" for line in blob.splitlines() for tok in line.split(",") if tok.startswith("id:"))

@hotloop(force_native=True)
def join_list_tuple_literals(a: str, b: str, n: int) -> list[str]:
    r1: str = "::".join([a.strip(), b.strip(), f"n={n}"])
    r2: str = "-".join((a.removeprefix("pre_"), b.removesuffix("_sfx"), "end"))
    r3: str = ",".join([f"solo:{n}"])
    r4: str = ",".join([])
    r5: str = "|".join([f"[{w.upper()}]" for w in a.split(",") if w])
    return [r1, r2, r3, r4, r5]

@hotloop(force_native=True)
def join_single_const(n: int) -> str:
    return ",".join([f"solo:{n}"])

@hotloop(force_native=True)
def fstring_control_flow(s: str, x: int, flag: bool) -> list[str]:
    items: list[str] = [f"{w}:{len(w)}" for w in s.split("|") if w]
    cond_s: str = f"ok:{x}" if flag else f"off:{s}"
    chained_ok: bool = "b" < f"{s}!" < "d"
    items.append(cond_s)
    items.append(f"c={chained_ok}")
    return items

@hotloop(force_native=True)
def nested_fstring_and_edges(s: str, neg: int) -> str:
    inner: str = f"<{s.strip()}>"
    return f"({inner})={neg}:zero={0}"

@hotloop(force_native=True)
def sum_strview_comp_len(blob: str) -> int:
    return sum(len(w.removeprefix("x:")) for w in blob.splitlines() if w)

@hotloop(force_native=True)
def any_all_strview_comp(blob: str) -> list[bool]:
    has_err: bool = any(line.strip().startswith("ERR") for line in blob.splitlines())
    all_ok: bool = all(len(tok) > 0 for tok in blob.split(","))
    return [has_err, all_ok]
"""


def _build_and_load(tmp_path: Path, name: str):
    mod_path = tmp_path / f"{name}.py"
    mod_path.write_text(ALPHA12_SRC, encoding="utf-8")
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


def test_alpha12_generalization_and_parity(tmp_path):
    mod = _build_and_load(tmp_path, "alpha12_gen_mod")
    mojo_src = next(tmp_path.rglob("*.mojo")).read_text(encoding="utf-8")

    # Verify generated Mojo uses _ByteBuf & zero-copy _StrView removeprefix/suffix & streaming join
    assert "_ByteBuf" in mojo_src
    assert "_utf8_removeprefix_view" in mojo_src
    assert "_utf8_removesuffix_view" in mojo_src
    assert "_utf8_write_strip_ascii_case" in mojo_src
    assert '_str_join(String(""))' not in mojo_src.split("def _native_parse_kv_auto")[1].split("\ndef ")[0]

    # 1. Size-aware routing for str -> list[str] loops (parse_kv_auto)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        short_blob = "  KEY_1 = v1\\nrawrow  "
        assert len(short_blob) < 256
        assert mod.parse_kv_auto(short_blob) == mod.parse_kv_auto._original(short_blob)
        assert mod.parse_kv_auto._last_backend == "python_fallback_slower"

    long_blob = "\\n".join(f"  KEY_{i} = val_{i}  " if i % 4 else f"# c{i}" if i % 8 == 0 else f"plain_{i}" for i in range(40))
    assert len(long_blob) >= 256
    assert mod.parse_kv_auto(long_blob) == mod.parse_kv_auto._original(long_blob)
    assert mod.parse_kv_auto._last_backend == "native"

    # 2. Direct stack-buffered f-string formatting
    for nm, cnt, act in [
        ("worker-01", 4096, True),
        ("", 0, False),
        ("srv-αβγ", -123456789, True),
        ("long-" + "x" * 350, 9223372036854775807, False),
    ]:
        assert mod.format_flags_direct(nm, cnt, act) == mod.format_flags_direct._original(nm, cnt, act)
        assert mod.format_flags_direct._last_backend == "native"

    # 3. Chained _StrView strip + removeprefix + removesuffix + partition (Unicode native + non-ASCII .upper() fallback)
    for path, pfx, sfx in [
        ("  /v2/orders?q=fast  ", "/v2/", ".json"),
        ("/v2/items.json?q=abc.json", "/v2/", ".json"),
        ("exact", "exact", ""),
        ("   /api/café?q=π  ", "/api/", ".txt"),
        ("café-π-αβγ", "café-", "-αβγ"),
        ("", "a", "b"),
    ]:
        assert mod.strip_prefix_suffix_unicode(path, pfx, sfx) == mod.strip_prefix_suffix_unicode._original(path, pfx, sfx)
        assert mod.strip_prefix_suffix_unicode._last_backend == "native"
        if any(ord(c) >= 128 for c in path):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                assert mod.strip_prefix_suffix_chain(path, pfx, sfx) == mod.strip_prefix_suffix_chain._original(path, pfx, sfx)
                assert mod.strip_prefix_suffix_chain._last_backend == "python_fallback_semantics"
        else:
            assert mod.strip_prefix_suffix_chain(path, pfx, sfx) == mod.strip_prefix_suffix_chain._original(path, pfx, sfx)
            assert mod.strip_prefix_suffix_chain._last_backend == "native"

    # 4. Streaming join(genexp / listcomp / list / tuple)
    for blob, sep in [
        ("", ","),
        ("# only comment\\n   ", "|"),
        ("  ALPHA  \\n# skip\\n  Beta  \\n GAMMA ", " -> "),
        ("café", "•"),
    ]:
        if any(ord(c) >= 128 for c in blob):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                assert mod.join_genexp_csv(blob, sep) == mod.join_genexp_csv._original(blob, sep)
                assert mod.join_genexp_csv._last_backend == "python_fallback_semantics"
        else:
            assert mod.join_genexp_csv(blob, sep) == mod.join_genexp_csv._original(blob, sep)
            assert mod.join_genexp_csv._last_backend == "native"

    # Explicit CPython `is`-identity guard parity for unprefixed 1-element join(genexp)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ident_s = "abc_xyz_long"
        r_ident = mod.join_genexp_raw_identity(ident_s, ",")
        assert r_ident == ident_s and r_ident is ident_s
        assert mod.join_genexp_raw_identity._last_backend == "python_fallback_semantics"

    for nested in [
        "id:1,nope,id:2\\nid:3,x",
        "no_ids_here",
        "",
        "id:α,id:β",
    ]:
        assert mod.join_nested_gen(nested) == mod.join_nested_gen._original(nested)
        assert mod.join_nested_gen._last_backend == "native"

    for a, b, n in [
        ("pre_a,b", "val_sfx", 7),
        ("x", "y", -99),
        ("hello,world", "z", 0),
    ]:
        assert mod.join_list_tuple_literals(a, b, n) == mod.join_list_tuple_literals._original(a, b, n)
        assert mod.join_list_tuple_literals._last_backend == "native"
    assert mod.join_single_const(7) == "solo:7"
    assert mod.join_single_const._last_backend == "native"

    # 5. Control-flow + chained Compare + nested f-strings + comp StrView consumers
    for s, x, flag in [("c|d", 5, True), ("a|b", -3, False), ("|only|", 0, True)]:
        assert mod.fstring_control_flow(s, x, flag) == mod.fstring_control_flow._original(s, x, flag)
        assert mod.fstring_control_flow._last_backend == "native"

    assert mod.nested_fstring_and_edges("  hi  ", -9223372036854775808) == mod.nested_fstring_and_edges._original("  hi  ", -9223372036854775808)
    assert mod.nested_fstring_and_edges._last_backend == "native"

    assert mod.sum_strview_comp_len("x:abc\\nx:defg\\nhi\\n") == mod.sum_strview_comp_len._original("x:abc\\nx:defg\\nhi\\n")
    assert mod.sum_strview_comp_len._last_backend == "native"

    for btxt in ["ok,fine\\n  ERR: boom", "ok,,fine", ""]:
        assert mod.any_all_strview_comp(btxt) == mod.any_all_strview_comp._original(btxt)
        assert mod.any_all_strview_comp._last_backend == "native"
