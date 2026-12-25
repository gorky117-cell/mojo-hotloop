"""Alpha.50 diagnostics test: hotloop explain reports mojo-keyword-mangled, C16, and C17 cleanly."""
import json
import subprocess
import sys
from pathlib import Path

_SRC = """
from hotloop import hotloop

@hotloop
def exp_kw_var(xs: list[float], mut: float) -> float:
    var: float = 0.0
    for i in range(len(xs)):
        var += xs[i] * mut
    return var

@hotloop
def exp_c16(lo: int, hi: int, m: int, r: int) -> int:
    c: int = 0
    for x in range(lo, hi):
        if x % m == r:
            c += 1
    return c

@hotloop(force_native=True)
def exp_c17(keys: list[str], allowed: list[str]) -> int:
    d: dict[str, int] = dict((a, 0) for a in allowed)
    for k in keys:
        if k in d:
            d[k] += 1
    tot: int = 0
    for a in allowed:
        tot += d[a]
    return tot
"""


def test_explain_reports_keyword_mangling_c16_and_c17(tmp_path: Path):
    f = tmp_path / "exp50.py"
    f.write_text(_SRC, encoding="utf-8")
    hl = str(Path(sys.executable).parent / "hotloop")
    p = subprocess.run([hl, "explain", "--json", str(f)], capture_output=True, text=True, check=False)
    assert p.returncode == 0, f"explain failed:\n{p.stdout}\n{p.stderr}"
    data = json.loads(p.stdout)
    items = data["functions"] if isinstance(data, dict) else data
    by_fn = {item.get("name", item.get("function")): item for item in items}
    assert by_fn["exp_kw_var"]["status"] == "NATIVE_QUALIFIED"
    assert "mojo-keyword-mangled" in by_fn["exp_kw_var"]["modes"], by_fn["exp_kw_var"]
    assert "arith-periodic-count-O(1)" in by_fn["exp_c16"]["modes"], by_fn["exp_c16"]
    assert "dict-single-probe-update" in by_fn["exp_c17"]["modes"], by_fn["exp_c17"]
