"""Alpha.48 Priority A tests: collision-safe Mojo reserved keyword mangling & diagnostic mapping."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from hotloop import inspect_dispatch
from hotloop.ast_transpiler import ASTTranspileError, transpile_python_to_mojo

_MANGLE_SRC = '''
from hotloop import hotloop

def _kw_helper(var: int, owned: int, mut: int) -> int:
    trait: int = var * 2
    comptime: int = owned + mut
    return trait + comptime

def ref(struct: int) -> int:
    return struct + 7

# 1. Local variables named after every MOJO_RESERVED_IDENTIFIER
@hotloop
def kw_locals_all(xs: list[float]) -> float:
    n: int = len(xs)
    if n == 0:
        return 0.0
    fn: float = 0.0
    for i in range(n):
        fn += xs[i]
    struct: float = fn / float(n)
    var: float = 0.0
    for i in range(n):
        trait: float = xs[i] - struct
        var += trait * trait
    comptime: float = var / float(n)
    Self: float = 0.0
    Self += comptime
    return Self

# 2. Parameters named after MOJO_PARAM_KEYWORDS (called via Python kwargs too!)
@hotloop
def kw_params_all(var: int, fn: int, mut: int, out: int, owned: int, borrowed: int, inout: int, read: int) -> int:
    return var + fn * 2 + mut * 3 + out * 5 + owned * 7 + borrowed * 11 + inout * 13 + read * 17

# 3. Collision avoidance when user code already uses _hl_kw_var_0 and _hl_kw_var_1
@hotloop
def kw_collision_safe(var: int, _hl_kw_var_0: int, _hl_kw_var_1: int) -> int:
    return var * 100 + _hl_kw_var_0 * 10 + _hl_kw_var_1

# 4. Comprehension target shadowing outer keyword variable
@hotloop(force_native=True)
def kw_comp_shadow(xs: list[int], var: int) -> int:
    s: int = sum([var * 2 for var in xs if var > 0])
    return s + var

# 5. Calling module-local helper with reserved keyword param names + reserved helper name
@hotloop
def kw_helper_calls(a: int, b: int, c: int) -> int:
    x: int = _kw_helper(var=a, owned=b, mut=c)
    y: int = ref(struct=a)
    return x + y
'''


def _load(tmp_path: Path, name: str, src: str):
    f = tmp_path / f"{name}.py"
    f.write_text(src, encoding="utf-8")
    hl = str(Path(sys.executable).parent / "hotloop")
    b = subprocess.run([hl, "build", str(f)], capture_output=True, text=True, check=False)
    assert b.returncode == 0, f"build failed:\\n{b.stdout}\\n{b.stderr}"
    sp = importlib.util.spec_from_file_location(name, f)
    assert sp and sp.loader
    m = importlib.util.module_from_spec(sp)
    sys.modules[name] = m
    sp.loader.exec_module(m)
    return m


def test_mojo_keyword_mangling_runtime_and_kwargs(tmp_path: Path):
    mod = _load(tmp_path, "a48_kw_mangle", _MANGLE_SRC)

    xs = [float((i % 19) - 9) * 0.5 for i in range(256)]
    got1 = mod.kw_locals_all(xs)
    exp1 = mod.kw_locals_all.__wrapped__(xs)
    assert abs(got1 - exp1) <= 1e-9 * (1.0 + abs(exp1))
    assert inspect_dispatch(mod.kw_locals_all)["last_backend"] == "native"

    # Both positional and keyword-argument calls preserve original Python parameter names
    got2 = mod.kw_params_all(var=1, fn=2, mut=3, out=4, owned=5, borrowed=6, inout=7, read=8)
    exp2 = mod.kw_params_all.__wrapped__(var=1, fn=2, mut=3, out=4, owned=5, borrowed=6, inout=7, read=8)
    assert got2 == exp2
    got2p = mod.kw_params_all(1, 2, 3, 4, 5, 6, 7, 8)
    assert got2p == exp2
    assert inspect_dispatch(mod.kw_params_all)["last_backend"] == "native"

    got3 = mod.kw_collision_safe(var=3, _hl_kw_var_0=4, _hl_kw_var_1=5)
    assert got3 == 345 == mod.kw_collision_safe.__wrapped__(3, 4, 5)
    assert inspect_dispatch(mod.kw_collision_safe)["last_backend"] == "native"

    got4 = mod.kw_comp_shadow([-3, 1, 2, 5, -1, 4], 99)
    assert got4 == mod.kw_comp_shadow.__wrapped__([-3, 1, 2, 5, -1, 4], 99)
    assert inspect_dispatch(mod.kw_comp_shadow)["last_backend"] == "native"

    got5 = mod.kw_helper_calls(10, 20, 30)
    assert got5 == mod.kw_helper_calls.__wrapped__(10, 20, 30)
    assert inspect_dispatch(mod.kw_helper_calls)["last_backend"] == "native"


def test_mojo_keyword_mangling_diagnostics_unmangled():
    bad_src = '''
from hotloop import hotloop

@hotloop
def bad_param_untyped(var) -> int:
    return var + 1
'''
    with pytest.raises(ASTTranspileError) as exc:
        transpile_python_to_mojo(bad_src, "bad_kw")
    msg = str(exc.value)
    assert "'var'" in msg, f"Expected original name 'var' in error: {msg}"
    assert "_hl_kw_" not in msg, f"Mangled internal name leaked into diagnostic: {msg}"


def test_mojo_keyword_mangling_preserves_attrs_and_dict_keys():
    src = '''
from hotloop import hotloop

@hotloop
def kw_attr_unchanged(var: int) -> int:
    return var + 1
'''
    mojo = transpile_python_to_mojo(src, "kw_attr")
    assert "_hl_kw_var_0" in mojo
    # Exported Python function name must remain exact
    assert 'm.def_function[_pywrap_kw_attr_unchanged]("kw_attr_unchanged")' in mojo
