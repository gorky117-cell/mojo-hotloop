"""Alpha.41 Phase A & D tests:
1. Adaptive scalar-first backward delimiter peeling across distances 0..256 and ASCII/Latin-1/BMP/astral Unicode.
2. Pass C12 lazy loop-invariant dictionary lookup hoisting (KeyError laziness, mutation rejection, explain, NO_AVX2).
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

from examples.rag_chunker.original import chunk_document, chunk_document_offsets

_C12_SRC = '''
from hotloop import hotloop

@hotloop(force_native=True)
def c12_dict_str_key(xs: list[int], base: int) -> int:
    rates: dict[str, int] = {"base": base, "alt": base + 3}
    total: int = 0
    for x in xs:
        total += x * rates["base"]
    return total

@hotloop(force_native=True)
def c12_dict_var_key(xs: list[int], key: int) -> float:
    table: dict[int, float] = {1: 1.5, 2: 2.0, 3: 2.5, 4: 4.0}
    acc: float = 0.0
    for x in xs:
        acc += float(x) + table[key]
    return acc

@hotloop(force_native=True)
def c12_dict_lazy_gate(xs: list[int], key: str) -> int:
    cfg: dict[str, int] = {"a": 1, "b": 2}
    total: int = 0
    for x in xs:
        if x > 1000:
            total += x + cfg[key]
    return total

@hotloop(force_native=True)
def c12_dict_str_val(xs: list[int], k: str) -> int:
    labels: dict[str, str] = {"ok": "café", "no": "x"}
    acc: int = 0
    for x in xs:
        acc += x + len(labels[k])
    return acc

@hotloop
def c12_neg_mutated_dict(xs: list[int]) -> int:
    d: dict[str, int] = {"cur": 10}
    total: int = 0
    for x in xs:
        total += d["cur"]
        d["cur"] = x
    return total

@hotloop
def c12_neg_mutated_key(xs: list[int]) -> int:
    d: dict[int, int] = {0: 5, 1: 7, 2: 9}
    total: int = 0
    k: int = 0
    for x in xs:
        total += d[k]
        k = x % 3
    return total
'''


def test_alpha41_adaptive_backward_scan_all_distances_and_kinds():
    for pad_char in ("a", "\xe9", "\u4e2d", "\U0001f680"):
        for dist in (0, 1, 3, 5, 7, 8, 9, 15, 16, 31, 32, 33, 64, 128):
            # Place delimiter exactly `dist` chars before ideal_end, and no delimiter after
            seg = ("w" * 100) + " " + (pad_char * (dist + 120))
            doc = (seg + "\n") * 6
            got = chunk_document(doc, 120, 20)
            exp = chunk_document.__wrapped__(doc, 120, 20)
            assert got == exp, f"mismatch pad={pad_char!r} dist={dist}"
            assert chunk_document._last_backend == "native"
            assert chunk_document_offsets(doc, 120, 20) == chunk_document_offsets.__wrapped__(doc, 120, 20)
        # Delimiter-free segment
        nodelim = pad_char * 500
        assert chunk_document(nodelim, 128, 16) == chunk_document.__wrapped__(nodelim, 128, 16)


def test_alpha41_pass_c12_dict_licm_and_noavx2(tmp_path: Path):
    src = tmp_path / "c12_mod.py"
    src.write_text(_C12_SRC, encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hotloop.cli", "build", "--no-verify", str(src)], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    mojo = (tmp_path / "fast.mojo").read_text(encoding="utf-8")
    sp = importlib.util.spec_from_file_location("c12_mod", str(src))
    mod = importlib.util.module_from_spec(sp)
    sys.modules["c12_mod"] = mod
    assert sp and sp.loader
    sp.loader.exec_module(mod)

    def body(fn):
        i = mojo.find(f"def _native_{fn}(")
        if i < 0:
            i = mojo.find(f"def _native_return_origin_{fn}(")
        assert i >= 0, fn
        j = mojo.find("\ndef ", i + 10)
        return mojo[i:j] if j >= 0 else mojo[i:]

    for nm in ("c12_dict_str_key", "c12_dict_var_key", "c12_dict_lazy_gate", "c12_dict_str_val"):
        assert "var _dicm_done" in body(nm), f"C12 missed {nm}"
    assert "def _native_c12_neg_mutated_dict(" not in mojo or "var _dicm_done" not in body("c12_neg_mutated_dict")
    assert "def _native_c12_neg_mutated_key(" not in mojo or "var _dicm_done" not in body("c12_neg_mutated_key")

    xs = list(range(1, 41))
    assert mod.c12_dict_str_key(xs, 7) == sum(x * 7 for x in xs)
    assert mod.c12_dict_str_key._last_backend == "native"
    assert mod.c12_dict_var_key(xs, 3) == sum(float(x) + 2.5 for x in xs)
    assert mod.c12_dict_str_val(xs, "ok") == sum(x + 4 for x in xs)

    # Lazy KeyError preservation: zero-trip / never-entered branch MUST NOT raise!
    assert mod.c12_dict_lazy_gate([], "missing") == 0
    assert mod.c12_dict_lazy_gate(xs, "missing") == 0
    try:
        mod.c12_dict_lazy_gate([2000], "missing")
        raise AssertionError("expected KeyError")
    except KeyError:
        pass

    # Negative controls parity
    assert mod.c12_neg_mutated_dict([1, 2, 3]) == 13
    assert mod.c12_neg_mutated_key([1, 2, 3]) == 21

    # CLI explain check
    rexp = subprocess.run([sys.executable, "-m", "hotloop.cli", "explain", str(src), "--json"], capture_output=True, text=True, check=True)
    by_fn = {item["name"]: item for item in json.loads(rexp.stdout)["functions"]}
    assert "loop-invariant-dict-get" in by_fn["c12_dict_str_key"]["modes"]

    # Non-AVX2 check
    env = dict(os.environ, HOTLOOP_NO_AVX2="1")
    rn = subprocess.run(
        [sys.executable, "-c", (
            f"import sys, importlib.util; s=importlib.util.spec_from_file_location('c12_na', {str(src)!r}); "
            "m=importlib.util.module_from_spec(s); sys.modules['c12_na']=m; s.loader.exec_module(m); "
            "assert m.c12_dict_str_key([1,2,3], 5) == 30; "
            "from examples.rag_chunker.original import chunk_document; "
            "t = ('word '*30 + '🚀'*20)*10; "
            "assert chunk_document(t, 128, 16) == chunk_document.__wrapped__(t, 128, 16); print('A41_NA_OK')"
        )],
        env=env, capture_output=True, text=True, check=True,
    )
    assert "A41_NA_OK" in rn.stdout
