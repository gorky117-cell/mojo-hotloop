"""Alpha.32 compiler generalization, native syntax coverage, and semantic parity tests."""

from __future__ import annotations

import importlib.util
import math
import subprocess
import sys
import warnings

import pytest

from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo
from hotloop.backends.mojo import MojoBackend
from hotloop.decorator import _prove_collection_arg_roles


def _has_native_def(src: str, fn_name: str) -> bool:
    try:
        mojo = transpile_python_to_mojo(src, "t_a32")
    except ASTTranspileError:
        return False
    return f"caps[{repr(fn_name)}]" in mojo


A32_POS_SRC = """
from __future__ import annotations
import math
from hotloop import hotloop

@hotloop(force_native=True)
def hl_set_ops_int(xs: list[int], ys: list[int], zs: list[int]) -> int:
    a = set(xs)
    b = set(ys)
    c = set(zs)
    u = a | b
    u2 = a.union(ys, zs)
    i = a & b
    i2 = a.intersection(b, zs)
    d = a - b
    d2 = u2.difference(b, zs)
    sd = a ^ b
    sd2 = a.symmetric_difference(c)
    s1 = i <= a <= u
    s2 = i < u
    s3 = u >= a
    s4 = u > i
    s5 = (a & b) == (b & a)
    s6 = d.isdisjoint(b)
    s7 = u.issuperset(a)
    s8 = a.issubset(u)
    s9 = (a & b) != u
    chain = i <= a < u2
    mut_s = set(xs)
    mut_s.update(mut_s)
    mut_s.update(ys)
    mut_s |= c
    mut_s &= u2
    mut_s -= d
    mut_s ^= sd
    mut_s ^= mut_s
    return (
        len(u) * 2
        + len(u2) * 3
        + len(i) * 5
        + len(i2) * 7
        + len(d) * 11
        + len(d2) * 13
        + len(sd) * 17
        + len(sd2) * 19
        + (1 if s1 else 0)
        + (1 if s2 else 0)
        + (1 if s3 else 0)
        + (1 if s4 else 0)
        + (1 if s5 else 0)
        + (1 if s6 else 0)
        + (1 if s7 else 0)
        + (1 if s8 else 0)
        + (1 if s9 else 0)
        + (1 if chain else 0)
        + len(mut_s) * 23
    )

@hotloop(force_native=True)
def hl_set_ops_str(ws1: list[str], ws2: list[str]) -> bool:
    a = set(ws1)
    b = set(ws2)
    u = a.union(b)
    d = u.difference(b)
    return a.issubset(u) and u.issuperset(ws1) and d.isdisjoint(b) and (d <= a)

@hotloop(force_native=True)
def hl_branch_hoist(flag: int, x: float) -> float:
    if flag > 0:
        scale = 1.5
        label = "pos"
    elif flag == 0:
        scale = 2
        label = "zero"
    else:
        scale = -0.25
        label = "neg"
    return x * scale + float(len(label))

@hotloop(force_native=True)
def hl_branch_early_exit(flag: int, x: float) -> float:
    if flag < 0:
        return -1.0
    else:
        scale = 2.5
    return x * scale

@hotloop(force_native=True)
def hl_unann_list(n: int) -> int:
    xs = []
    for i in range(n):
        if i % 3 != 0:
            xs.append(i * 2)
    return sum(xs)

@hotloop(force_native=True)
def hl_math_extras(x: float, y: float) -> float:
    return (
        math.radians(x)
        + math.degrees(x)
        + math.erf(x)
        + math.erfc(x)
        + math.asinh(x)
        + (math.tau if math.isfinite(y) else 0.0)
        + (1.0 if math.isinf(math.inf) else 0.0)
        + (1.0 if math.isnan(math.nan) else 0.0)
    )

@hotloop(force_native=True)
def hl_math_domain_calls(op: int, x: float, y: float) -> float:
    if op == 0:
        return math.acosh(x)
    elif op == 1:
        return math.atanh(x)
    elif op == 2:
        return math.gamma(x)
    elif op == 3:
        return math.lgamma(x)
    else:
        return math.fmod(x, y)

@hotloop(force_native=True)
def hl_dict_zip_lookup(ks: list[str], vs: list[int], q: str) -> int:
    d = dict(zip(ks, vs))
    return (d.get(q, 0) * 10 + 1) if q in d else -999

@hotloop(force_native=True)
def hl_dict_zip_strict(ks: list[int], vs: list[float]) -> float:
    d = dict(zip(ks, vs, strict=True))
    tot = 0.0
    for k in d:
        tot += d[k]
    return tot
"""


A32_NEG_SRC = """
from __future__ import annotations
import math
from hotloop import hotloop

@hotloop(force_native=True)
def keep_ceil(x: float) -> int:
    return math.ceil(x)

@hotloop(force_native=True)
def keep_floor(x: float) -> int:
    return math.floor(x)

@hotloop(force_native=True)
def partial_branch_unbound(flag: int) -> int:
    if flag > 0:
        r = 7
    return r

@hotloop(force_native=True)
def mixed_unann_list(n: int) -> int:
    xs = []
    xs.append(n)
    xs.append("bad")
    return len(xs)

@hotloop(force_native=True)
def cross_type_set_cmp(xs: list[int], ws: list[str]) -> bool:
    return set(xs) <= set(ws)

@hotloop(force_native=True)
def invalid_set_list_cmp(xs: list[int], ys: list[int]) -> bool:
    return set(xs) <= ys

@hotloop(force_native=True)
def bool_key_dict_zip(ks: list[bool], vs: list[int]) -> int:
    d = dict(zip(ks, vs))
    return len(d)

@hotloop(force_native=True)
def raw_elem_dict_zip_identity(ks: list[str], vs: list[int], q: str) -> int:
    d = dict(zip(ks, vs))
    return d.get(q, -999)
"""


@pytest.fixture(scope="module")
def a32_mods(tmp_path_factory):
    td = tmp_path_factory.mktemp("alpha32_comp")
    p_pos = td / "a32_pos.py"
    p_pos.write_text(A32_POS_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p_pos), "--no-verify"], check=True)
    sp_pos = importlib.util.spec_from_file_location("a32_pos_mod", p_pos)
    mod_pos = importlib.util.module_from_spec(sp_pos)
    sys.modules["a32_pos_mod"] = mod_pos
    assert sp_pos.loader is not None
    sp_pos.loader.exec_module(mod_pos)

    p_neg = td / "a32_neg.py"
    p_neg.write_text(A32_NEG_SRC, encoding="utf-8")
    sp_neg = importlib.util.spec_from_file_location("a32_neg_mod", p_neg)
    mod_neg = importlib.util.module_from_spec(sp_neg)
    sys.modules["a32_neg_mod"] = mod_neg
    assert sp_neg.loader is not None
    sp_neg.loader.exec_module(mod_neg)
    return mod_pos, mod_neg


def test_alpha32_native_lowering_and_intentional_fallbacks(tmp_path) -> None:
    for fn_name in (
        "hl_set_ops_int",
        "hl_set_ops_str",
        "hl_branch_hoist",
        "hl_branch_early_exit",
        "hl_unann_list",
        "hl_math_extras",
        "hl_math_domain_calls",
        "hl_dict_zip_lookup",
        "hl_dict_zip_strict",
    ):
        assert _has_native_def(A32_POS_SRC, fn_name), f"{fn_name} did not lower natively"

    for fn_name in (
        "keep_ceil",
        "keep_floor",
        "partial_branch_unbound",
        "mixed_unann_list",
        "cross_type_set_cmp",
        "invalid_set_list_cmp",
        "bool_key_dict_zip",
        "raw_elem_dict_zip_identity",
    ):
        idx = A32_NEG_SRC.index(f"def {fn_name}(")
        hdr_start = A32_NEG_SRC.rfind("@hotloop", 0, idx)
        next_at = A32_NEG_SRC.find("\n@hotloop", idx)
        fn_snip = "from __future__ import annotations\nimport math\nfrom hotloop import hotloop\n" + (
            A32_NEG_SRC[hdr_start:] if next_at == -1 else A32_NEG_SRC[hdr_start:next_at]
        )
        assert not _has_native_def(fn_snip, fn_name), f"{fn_name} should fall back cleanly"


def test_alpha32_set_ops_native_parity(a32_mods) -> None:
    mod_pos, _ = a32_mods
    for xs, ys, zs in [
        ([1, 2, 3], [2, 3, 4], [4, 5]),
        ([], [1, 2], [2]),
        ([1, 1, 2], [1, 2], [1, 2]),
        ([-5, 0, 5], [10, 20], [-5, 10]),
    ]:
        assert mod_pos.hl_set_ops_int(xs, ys, zs) == mod_pos.hl_set_ops_int._original(xs, ys, zs)
        assert mod_pos.hl_set_ops_int._last_backend == "native"

    for w1, w2 in [
        (["alpha", "beta"], ["beta", "gamma"]),
        (["", "x"], ["y"]),
        ([], []),
    ]:
        assert mod_pos.hl_set_ops_str(w1, w2) == mod_pos.hl_set_ops_str._original(w1, w2)
        assert mod_pos.hl_set_ops_str._last_backend == "native"


def test_alpha32_branch_hoist_unann_list_and_negative_controls(a32_mods) -> None:
    mod_pos, mod_neg = a32_mods
    for flag in (-2, 0, 3):
        for x in (-1.5, 0.0, 4.25):
            assert mod_pos.hl_branch_hoist(flag, x) == pytest.approx(mod_pos.hl_branch_hoist._original(flag, x))
            assert mod_pos.hl_branch_hoist._last_backend == "native"
            assert mod_pos.hl_branch_early_exit(flag, x) == pytest.approx(mod_pos.hl_branch_early_exit._original(flag, x))
            assert mod_pos.hl_branch_early_exit._last_backend == "native"

    for n in (0, 1, 10, 64):
        assert mod_pos.hl_unann_list(n) == mod_pos.hl_unann_list._original(n)
        assert mod_pos.hl_unann_list._last_backend == "native"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod_neg.keep_ceil(2.1) == 3 and mod_neg.keep_ceil._last_backend != "native"
        assert mod_neg.keep_floor(-2.1) == -3 and mod_neg.keep_floor._last_backend != "native"
        assert mod_neg.partial_branch_unbound(1) == 7 and mod_neg.partial_branch_unbound._last_backend != "native"
        with pytest.raises(UnboundLocalError):
            mod_neg.partial_branch_unbound(0)
        assert mod_neg.mixed_unann_list(5) == 2 and mod_neg.mixed_unann_list._last_backend != "native"
        assert mod_neg.cross_type_set_cmp([1], ["a"]) is False
        assert mod_neg.cross_type_set_cmp._last_backend != "native"
        with pytest.raises(TypeError):
            mod_neg.invalid_set_list_cmp([1], [1])
        assert mod_neg.bool_key_dict_zip([True, False], [1, 2]) == 2 and mod_neg.bool_key_dict_zip._last_backend != "native"
        shared_big = 100000
        assert mod_neg.raw_elem_dict_zip_identity(["k"], [shared_big], "k") is shared_big


def test_alpha32_math_extras_and_errors_native_parity(a32_mods) -> None:
    mod_pos, _ = a32_mods
    for x in (-2.5, -0.25, 0.0, 0.5, 3.25):
        for y in (1.0, math.inf, -math.inf):
            got = mod_pos.hl_math_extras(x, y)
            exp = mod_pos.hl_math_extras._original(x, y)
            assert got == pytest.approx(exp, rel=1e-12, abs=1e-12)
            assert mod_pos.hl_math_extras._last_backend == "native"

    valid_domain = [
        (0, 1.0, 0.0),
        (0, 2.5, 0.0),
        (1, 0.0, 0.0),
        (1, -0.5, 0.0),
        (2, 0.5, 0.0),
        (2, 5.0, 0.0),
        (3, 1.0, 0.0),
        (3, -1.5, 0.0),
        (4, 5.5, 2.0),
        (4, -5.5, 2.0),
        (4, 0.0, -2.0),
        (4, float("nan"), 0.0),
    ]
    for op, x, y in valid_domain:
        got = mod_pos.hl_math_domain_calls(op, x, y)
        exp = mod_pos.hl_math_domain_calls._original(op, x, y)
        if math.isnan(exp):
            assert math.isnan(got)
        else:
            assert got == pytest.approx(exp, rel=1e-12, abs=1e-12)
        assert mod_pos.hl_math_domain_calls._last_backend == "native"

    error_domain = [
        (0, 0.5, 0.0),
        (1, 1.0, 0.0),
        (1, -1.0, 0.0),
        (1, 1.5, 0.0),
        (2, 0.0, 0.0),
        (2, -2.0, 0.0),
        (3, 0.0, 0.0),
        (3, -3.0, 0.0),
        (4, 1.0, 0.0),
        (4, math.inf, 2.0),
    ]
    for op, x, y in error_domain:
        with pytest.raises(ValueError):
            mod_pos.hl_math_domain_calls._original(op, x, y)
        with pytest.raises(ValueError):
            mod_pos.hl_math_domain_calls(op, x, y)


def test_alpha32_dict_zip_native_parity(a32_mods) -> None:
    mod_pos, _ = a32_mods
    assert mod_pos.hl_dict_zip_lookup(["a", "b", "c"], [10, 20], "b") == 201
    assert mod_pos.hl_dict_zip_lookup._last_backend == "native"
    assert mod_pos.hl_dict_zip_lookup(["a", "b"], [10, 20, 30], "z") == -999
    assert mod_pos.hl_dict_zip_lookup._last_backend == "native"
    assert mod_pos.hl_dict_zip_lookup(["a", "a"], [1, 2], "a") == 21
    assert mod_pos.hl_dict_zip_lookup._last_backend == "native"

    assert mod_pos.hl_dict_zip_strict([1, 2, 3], [0.5, 1.5, 2.5]) == pytest.approx(4.5)
    assert mod_pos.hl_dict_zip_strict._last_backend == "native"
    with pytest.raises(ValueError):
        mod_pos.hl_dict_zip_strict([1, 2], [0.5])


def test_alpha32_cold_import_skips_heavy_stdlib() -> None:
    code = (
        "import sys, hotloop; "
        "assert 'pathlib' not in sys.modules; "
        "assert 'array' not in sys.modules; "
        "print('LAZY_OK')"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert "LAZY_OK" in res.stdout


A32_ROLE_SRC = """
from __future__ import annotations
from hotloop import hotloop

@hotloop
def score_weighted_rows(rows: list[str], tag_keys: list[str], tag_vals: list[int]) -> int:
    weights = dict(zip(tag_keys, tag_vals))
    tot: int = 0
    for r in rows:
        rs = r.strip()
        if not rs:
            continue
        parts = rs.split(",")
        if len(parts) >= 2:
            tot += weights.get(parts[0].strip(), 0) * int(parts[1].strip())
    return tot

@hotloop
def filter_union_rows(rows: list[str], allow_a: list[str], allow_b: list[str]) -> int:
    allowed = set(allow_a) | set(allow_b)
    tot: int = 0
    for r in rows:
        rs = r.strip()
        if not rs:
            continue
        parts = rs.split(",")
        if len(parts) >= 2 and parts[0].strip() in allowed:
            tot += int(parts[1].strip())
    return tot
"""


def _neg_only_dict_zip(ks: list[str], vs: list[int], q: str) -> int:
    weights = dict(zip(ks, vs))
    return weights.get(q, 0)


def _neg_iter_dict_zip(rows: list[str], ks: list[str], vs: list[int]) -> int:
    weights = dict(zip(ks, vs))
    tot = 0
    for k in weights:
        tot += len(k)
    return tot + len(rows)


def _neg_escaped_set_union(rows: list[str], a: list[str], b: list[str]):
    allowed = set(a) | set(b)
    c = 0
    for r in rows:
        if r in allowed:
            c += 1
    return allowed, c


def _neg_strict_dict_zip(rows: list[str], ks: list[str], vs: list[int]) -> int:
    weights = dict(zip(ks, vs, strict=True))
    tot = 0
    for r in rows:
        tot += weights.get(r, 0)
    return tot


def test_alpha32_default_aux_set_algebra_and_dict_zip_roles(tmp_path) -> None:
    assert _prove_collection_arg_roles(_neg_only_dict_zip) == 0
    assert _prove_collection_arg_roles(_neg_iter_dict_zip) == 0
    assert _prove_collection_arg_roles(_neg_escaped_set_union) == 0
    assert _prove_collection_arg_roles(_neg_strict_dict_zip) == 0

    p = tmp_path / "a32_roles.py"
    p.write_text(A32_ROLE_SRC, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(p), "--no-verify"], check=True)
    sp = importlib.util.spec_from_file_location("a32_roles_mod", p)
    m = importlib.util.module_from_spec(sp)
    sys.modules["a32_roles_mod"] = m
    assert sp.loader is not None
    sp.loader.exec_module(m)

    assert _prove_collection_arg_roles(m.score_weighted_rows._original) == 0b110
    assert _prove_collection_arg_roles(m.filter_union_rows._original) == 0b110

    rows = [" OK , 10 ", " ERR , 25 ", " WARN , -3 ", " SKIP , 99 "] * 16
    assert m.score_weighted_rows(rows, ["OK", "ERR"], [2, 5]) == m.score_weighted_rows._original(rows, ["OK", "ERR"], [2, 5])
    assert m.score_weighted_rows._last_backend == "native"
    assert m.filter_union_rows(rows, ["OK"], ["ERR", "WARN"]) == m.filter_union_rows._original(rows, ["OK"], ["ERR", "WARN"])
    assert m.filter_union_rows._last_backend == "native"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert m.score_weighted_rows(rows, [], [1]) == 0
        assert m.score_weighted_rows._last_backend == "python_fallback_slower"
        assert m.filter_union_rows(rows[:4], ["OK"], ["ERR"]) == m.filter_union_rows._original(rows[:4], ["OK"], ["ERR"])
        assert m.filter_union_rows._last_backend == "python_fallback_slower"

def test_alpha32_soundness_audit_regressions(tmp_path) -> None:
    src = '''from __future__ import annotations
import math
from hotloop import hotloop

@hotloop(force_native=True)
def hl_chained_set_sc(xs: list[int], ys: list[int], d: int) -> bool:
    a = set(xs)
    b = set(ys)
    ok = False
    for _ in range(1):
        ok = a <= b <= {10 // d}
    return ok

@hotloop(force_native=True)
def hl_non_exhaustive_loop(a: int) -> int:
    tot = 0
    for _ in range(1):
        if a > 0:
            x = 42
        tot += x
    return tot

@hotloop(force_native=True)
def hl_nested_partial_loop(a: int, b: int) -> int:
    tot = 0
    for _ in range(1):
        if a > 0:
            if b > 0:
                v = 10
        else:
            v = 20
        tot += v
    return tot

@hotloop(force_native=True)
def hl_math_edge_scalar(op: int, x: float, y: float) -> float:
    acc = 0.0
    for _ in range(1):
        if op == 0:
            acc = math.fmod(x, y)
        elif op == 1:
            acc = math.gamma(x)
        elif op == 2:
            acc = math.lgamma(x)
        elif op == 3:
            acc = math.atanh(x)
        else:
            acc = math.erf(x)
    return acc
'''
    def _snip(fn_name: str) -> str:
        idx = src.index(f"def {fn_name}(")
        hdr = src.rfind("@hotloop", 0, idx)
        nxt = src.find("\n@hotloop", idx)
        return "from __future__ import annotations\nimport math\nfrom hotloop import hotloop\n" + (
            src[hdr:] if nxt == -1 else src[hdr:nxt]
        )

    assert not _has_native_def(_snip("hl_non_exhaustive_loop"), "hl_non_exhaustive_loop")
    assert not _has_native_def(_snip("hl_nested_partial_loop"), "hl_nested_partial_loop")
    assert _has_native_def(_snip("hl_chained_set_sc"), "hl_chained_set_sc")
    assert _has_native_def(_snip("hl_math_edge_scalar"), "hl_math_edge_scalar")

    pos_src = _snip("hl_chained_set_sc") + "\n" + _snip("hl_math_edge_scalar").split("from hotloop import hotloop\n", 1)[1]
    mod_p = tmp_path / "a32_audit_reg.py"
    mod_p.write_text(pos_src, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "hotloop.cli", "build", str(mod_p), "--no-verify"], check=True)
    sp = importlib.util.spec_from_file_location("a32_audit_reg_mod", mod_p)
    mod = importlib.util.module_from_spec(sp)
    sys.modules["a32_audit_reg_mod"] = mod
    assert sp.loader is not None
    sp.loader.exec_module(mod)

    neg_src = _snip("hl_non_exhaustive_loop") + "\n" + _snip("hl_nested_partial_loop").split("from hotloop import hotloop\n", 1)[1]
    neg_p = tmp_path / "a32_audit_neg.py"
    neg_p.write_text(neg_src, encoding="utf-8")
    sp_n = importlib.util.spec_from_file_location("a32_audit_neg_mod", neg_p)
    mod_n = importlib.util.module_from_spec(sp_n)
    sys.modules["a32_audit_neg_mod"] = mod_n
    assert sp_n.loader is not None
    sp_n.loader.exec_module(mod_n)

    # Short-circuit chained set comparison
    assert mod.hl_chained_set_sc([9], [1, 2], 0) is False
    assert mod.hl_chained_set_sc._last_backend == "native"
    assert mod.hl_chained_set_sc([2], [1, 2], 5) is False
    assert mod.hl_chained_set_sc._last_backend == "native"
    assert mod.hl_chained_set_sc([2], [2], 5) is True
    assert mod.hl_chained_set_sc._last_backend == "native"
    with pytest.raises(ZeroDivisionError):
        mod.hl_chained_set_sc([2], [1, 2], 0)

    # Partial branches cleanly fall back to Python without emitting broken Mojo
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert mod_n.hl_non_exhaustive_loop(1) == 42
        assert mod_n.hl_non_exhaustive_loop._last_backend != "native"
        with pytest.raises(UnboundLocalError):
            mod_n.hl_non_exhaustive_loop(0)
        with pytest.raises(UnboundLocalError):
            mod_n.hl_nested_partial_loop(1, 0)

    # Signed zero, OverflowError, and +/-inf domain parity
    z_fmod = mod.hl_math_edge_scalar(0, -0.0, 2.0)
    assert z_fmod == 0.0 and math.copysign(1.0, z_fmod) == -1.0
    assert mod.hl_math_edge_scalar._last_backend == "native"
    z_atanh = mod.hl_math_edge_scalar(3, -0.0, 0.0)
    assert z_atanh == 0.0 and math.copysign(1.0, z_atanh) == -1.0
    z_erf = mod.hl_math_edge_scalar(4, -0.0, 0.0)
    assert z_erf == 0.0 and math.copysign(1.0, z_erf) == -1.0
    assert math.isinf(mod.hl_math_edge_scalar(2, float("-inf"), 0.0))
    with pytest.raises(ValueError):
        mod.hl_math_edge_scalar(1, float("-inf"), 0.0)
    with pytest.raises(OverflowError):
        mod.hl_math_edge_scalar(1, 200.0, 0.0)
    with pytest.raises(OverflowError):
        mod.hl_math_edge_scalar(2, 1e308, 0.0)
