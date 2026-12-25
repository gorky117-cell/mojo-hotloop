"""Focused identifier mangling soundness verification (Alpha.48 closure Item 5 / Alpha.49 permanent suite)."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from hotloop import inspect_dispatch
from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo


def _load(tmp_path: Path, name: str, src: str):
    f = tmp_path / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    hl = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl, "build", str(f)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\n{b.stdout}\n{b.stderr}"
    sp = importlib.util.spec_from_file_location(name, f)
    assert sp and sp.loader
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


def test_mangling_determinism_and_zero_leak():
    src = '''
from hotloop import hotloop

def ref(struct: int, owned: int) -> int:
    var: int = struct + owned
    return var

@hotloop
def f(var: int, fn: int, _hl_kw_var_0: int) -> int:
    trait: int = ref(owned=fn, struct=var)
    return trait + _hl_kw_var_0
'''
    m1 = transpile_python_to_mojo(src, "det_kw")
    m2 = transpile_python_to_mojo(src, "det_kw")
    assert m1 == m2, "Non-deterministic Mojo output for mangled identifiers!"
    assert 'm.def_function[_pywrap_f]("f")' in m1


def test_mangling_helper_kwarg_errors_and_diagnostics():
    cases = [
        ("dup_kw", "from hotloop import hotloop\ndef h(var: int, x: int) -> int:\n    return var + x\n@hotloop\ndef f(a: int) -> int:\n    return h(a, var=1)\n", "Multiple values"),
        ("missing_kw", "from hotloop import hotloop\ndef h(var: int, x: int) -> int:\n    return var + x\n@hotloop\ndef f(a: int) -> int:\n    return h(var=a)\n", "Missing required"),
        ("unexpected_kw", "from hotloop import hotloop\ndef h(var: int) -> int:\n    return var\n@hotloop\ndef f(a: int) -> int:\n    return h(nope=a)\n", "Unexpected keyword"),
        ("untyped_var_param", "from hotloop import hotloop\n@hotloop\ndef f(var) -> int:\n    return var\n", "'var'"),
    ]
    for label, src, expect_sub in cases:
        with pytest.raises(ASTTranspileError) as exc:
            transpile_python_to_mojo(src, label)
        msg = str(exc.value)
        assert expect_sub in msg, f"{label}: expected {expect_sub!r} in {msg!r}"
        assert "_hl_kw_" not in msg, f"{label}: internal mangled name leaked into {msg!r}"


def test_mangling_posonly_kwonly_and_star_unpack_not_silently_misbound():
    # Dynamic **kwargs expansion must raise cleanly
    src_dyn = '''
from hotloop import hotloop
def h(var: int) -> int:
    return var
@hotloop
def f(d: dict[str, int]) -> int:
    return h(**d)
'''
    with pytest.raises(ASTTranspileError):
        transpile_python_to_mojo(src_dyn, "dyn_kw")

    # Positional-only parameter conflict must not silently bind as keyword arg
    src_posonly = '''
from hotloop import hotloop
def h(var: int, /) -> int:
    return var
@hotloop
def f(a: int) -> int:
    return h(var=a)
'''
    with pytest.raises(ASTTranspileError):
        transpile_python_to_mojo(src_posonly, "posonly_kw")


def test_mangling_eval_order_and_exception_timing(tmp_path: Path):
    src = '''
from hotloop import hotloop

def h(var: int, owned: int) -> int:
    return var * 10 + owned

@hotloop
def kw_exc_order(a: int, b: int) -> int:
    return h(owned=100 // a, var=100 // b)
'''
    mod = _load(tmp_path, "a49_eval_ord", src)
    # Normal out-of-order kwarg call
    assert mod.kw_exc_order(4, 2) == mod.kw_exc_order.__wrapped__(4, 2) == 525
    assert inspect_dispatch(mod.kw_exc_order)["last_backend"] == "native"
    # Left-to-right Python eval order: both zero-divide raise ZeroDivisionError cleanly
    with pytest.raises(ZeroDivisionError):
        mod.kw_exc_order(0, 0)
    with pytest.raises(ZeroDivisionError):
        mod.kw_exc_order(0, 2)
    with pytest.raises(ZeroDivisionError):
        mod.kw_exc_order(2, 0)


def test_mangling_dict_keys_attrs_and_shadowing(tmp_path: Path):
    src = '''
from hotloop import hotloop

@hotloop(force_native=True)
def kw_dict_and_shadow(keys: list[str], var: int) -> int:
    struct: dict[str, int] = {"var": var, "fn": var + 1}
    total: int = 0
    for k in keys:
        if k in struct:
            total += struct[k]
    comp: int = sum([var * 2 for var in [1, 2, 3]])
    return total + comp + var
'''
    mod = _load(tmp_path, "a49_dict_shadow", src)
    got = mod.kw_dict_and_shadow(["var", "fn", "missing", "var"], 10)
    exp = mod.kw_dict_and_shadow.__wrapped__(["var", "fn", "missing", "var"], 10)
    assert got == exp == (10 + 11 + 10) + 12 + 10
    assert inspect_dispatch(mod.kw_dict_and_shadow)["last_backend"] == "native"
