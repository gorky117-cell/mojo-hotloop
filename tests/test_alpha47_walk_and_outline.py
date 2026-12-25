"""Alpha.47 targeted regressions for fast_walk_with_parents and outlined scalar slice helpers."""
import ast
import os
import sys
from pathlib import Path

from hotloop._opt_analysis import fast_walk, fast_walk_with_parents


def _reference_walk_with_parents(root: ast.AST):
    from collections import deque
    nodes = []
    pmap = {}
    dq = deque([root])
    while dq:
        cur = dq.popleft()
        nodes.append(cur)
        for ch in ast.iter_child_nodes(cur):
            pmap[id(ch)] = cur
            dq.append(ch)
    return nodes, pmap


def test_fast_walk_with_parents_exact_parity():
    repo = Path(__file__).resolve().parent.parent
    samples = [
        ast.parse("x = 1"),
        ast.parse("def f(a: int, b: str = 'hi', *args, **kw) -> list[int]:\n    return [a + i for i in range(3) if i > 0]\n"),
        ast.parse((repo / "examples/pii_scrubber/bench.py").read_text(encoding="utf-8")),
        ast.parse((repo / "examples/rag_chunker/bench.py").read_text(encoding="utf-8")),
        ast.Constant(42),
        ast.Load(),
    ]
    for tree in samples:
        got_nodes, got_pm = fast_walk_with_parents(tree)
        ref_nodes, ref_pm = _reference_walk_with_parents(tree)
        assert [id(n) for n in got_nodes] == [id(n) for n in ref_nodes]
        assert [id(n) for n in got_nodes] == [id(n) for n in fast_walk(tree)]
        assert got_pm.keys() == ref_pm.keys()
        for k in ref_pm:
            assert got_pm[k] is ref_pm[k]


def test_rag_chunker_avx2_and_live_scalar_outlined_parity():
    """Verify outlined HL_NOINLINE_COLD scalar helpers match AVX2 and CPython across all Unicode widths."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "examples/rag_chunker"))
    import importlib
    orig_mod = importlib.import_module("original")
    fn = orig_mod.chunk_text if hasattr(orig_mod, "chunk_text") else None
    if fn is None:
        # Locate the decorated RAG chunker entrypoint
        for v in vars(orig_mod).values():
            if hasattr(v, "__wrapped__"):
                fn = v
                break
    assert fn is not None

    docs = [
        "",
        "short",
        "word " * 120,
        ("café naïve résumé " * 60),
        ("Ωλψδ αβγδ 漢字テスト " * 50),
        ("alpha 🚀🔥🎉 café Ωλ\x00beta gamma delta " * 50),
    ]
    from hotloop import inspect_dispatch
    prev = os.environ.get("HOTLOOP_NO_AVX2")
    try:
        for doc in docs:
            expected = fn.__wrapped__(doc, 80, 16)
            os.environ["HOTLOOP_NO_AVX2"] = "0"
            got_avx2 = fn(doc, 80, 16)
            assert inspect_dispatch(fn)["last_backend"] == "native", f"avx2 not native: {inspect_dispatch(fn)}"
            os.environ["HOTLOOP_NO_AVX2"] = "1"
            got_scalar = fn(doc, 80, 16)
            assert inspect_dispatch(fn)["last_backend"] == "native", f"scalar not native: {inspect_dispatch(fn)}"
            assert got_avx2 == expected
            assert got_scalar == expected
            for a, b, e in zip(got_avx2, got_scalar, expected):
                assert type(a) is str and type(b) is str
                assert a == b == e
    finally:
        if prev is None:
            os.environ.pop("HOTLOOP_NO_AVX2", None)
        else:
            os.environ["HOTLOOP_NO_AVX2"] = prev
