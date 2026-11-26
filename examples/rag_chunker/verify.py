import os
import random
import sys

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from examples.rag_chunker.original import chunk_document, chunk_document_offsets

def run_tests():
    print("[*] Starting Stage D2: RAG Document Chunker Verification Suite...")

    # 1. Deterministic edge cases
    deterministic_cases = [
        ("", 100, 20),
        ("Short", 100, 20),
        ("Short", 5, 2),
        ("Exactly ten chars", 10, 2),
        ("NoSpacesHereJustOneLongStringOfCharacters", 10, 3),
        ("Word1 Word2 Word3 Word4 Word5", 15, 5),
        ("A\nB\nC\nD\nE\nF\nG", 6, 2),
        ("Line1\tLine2\tLine3\tLine4", 12, 4),
        ("नमस्ते भारत और पूरी दुनिया के लोगों को शुभकामनाएँ", 15, 5),
        ("🚀 🛰️ 🛸 🌍 🌕 ☀️ 🪐", 8, 3),
        ("Mixed text with hindi नमस्ते and emoji 🚀 and code `def fn():`", 25, 8),
        ("Multiple   spaces    and\n\nnewlines\t\ttabs", 15, 5),
        ("Invalid chunk size", 0, 0),
        ("Negative chunk size", -5, 2),
        ("Overlap equals chunk size", 20, 20),
        ("Overlap greater than chunk size", 20, 30),
        ("Single char chunk", 1, 0),
        ("Zero overlap", 10, 0),
        ("Exact word boundary matching end", 12, 4),
        ("Repeated letters " + "a" * 100, 20, 5),
    ]

    # 1b. Check default native execution on -> list[str] return via safe slice-list provenance
    fb_res = chunk_document("Hello world test", 10, 2)
    if fb_res != chunk_document._original("Hello world test", 10, 2) or chunk_document._last_backend != "native":
        print(f"[FAIL] Expected native backend for list[str] return, got {chunk_document._last_backend}")
        sys.exit(1)

    # 2. Default & strict modes execute natively and preserve full-slice object identity (`chunks[0] is text`).
    # Lone-surrogate strings still safely fall back in default mode and refuse under strict=True.
    text = "short non-interned document " * 2
    assert chunk_document(text, len(text) + 1, 0)[0] is text
    assert chunk_document._last_backend == "native"
    from hotloop import hotloop, HotloopNativeExecutionError
    strict_fn = hotloop(strict=True)(chunk_document._original)
    strict_res = strict_fn(text, len(text) + 1, 0)
    assert strict_res[0] is text and strict_fn._last_backend == "native"
    surr_txt = "bad\ud800surrogate"
    assert strict_fn(surr_txt, 10, 2) == chunk_document._original(surr_txt, 10, 2)
    assert strict_fn._last_backend == "native"
    class _StrSub(str):
        pass
    try:
        strict_fn(_StrSub("hello world"), 10, 2)
    except HotloopNativeExecutionError:
        pass
    else:
        raise AssertionError("strict chunk_document must reject str subclasses")

    # Verify all original 1020 value/reconstruction cases natively by default.
    try:
        deterministic_passed = 0
        for text, c_size, c_overlap in deterministic_cases:
            py_res = chunk_document._original(text, c_size, c_overlap)
            mojo_res = chunk_document(text, c_size, c_overlap)

            if chunk_document._last_backend != "native":
                print(f"[FAIL] Expected native backend, got {chunk_document._last_backend}")
                sys.exit(1)

            if type(mojo_res) is not list or any(type(item) is not str for item in mojo_res):
                raise AssertionError("chunk output types changed")
            if py_res != mojo_res:
                print(f"[FAIL] Mismatch in deterministic case: text={text!r}, size={c_size}, overlap={c_overlap}")
                print(f"  Py:   {py_res}")
                print(f"  Mojo: {mojo_res}")
                sys.exit(1)

            # Also verify chunk_document_offsets parity and chunk reconstruction
            chunk_document_offsets._force_native = True
            offs_mojo = chunk_document_offsets(text, c_size, c_overlap)
            offs_py = chunk_document_offsets._original(text, c_size, c_overlap)
            if chunk_document_offsets._last_backend != "native":
                raise AssertionError("integer offsets should remain native")
            if offs_mojo != offs_py:
                print(f"[FAIL] Mismatch in chunk_document_offsets: text={text!r}")
                print(f"  Py:   {offs_py}")
                print(f"  Mojo: {offs_mojo}")
                sys.exit(1)
            reconstructed = [text[offs_mojo[i]:offs_mojo[i+1]] for i in range(0, len(offs_mojo), 2)]
            if reconstructed != py_res:
                print(f"[FAIL] Reconstructed chunks mismatch in deterministic case: text={text!r}")
                sys.exit(1)

            deterministic_passed += 1

        print(f"  [✓] Deterministic cases passed ({deterministic_passed} tests)")

        # Randomized stress testing (1,000 cases)
        rng = random.Random(42)
        sample_words = [
            "the", "quick", "brown", "fox", "jumps", "over", "lazy", "dog",
            "नमस्ते", "दुनिया", "भारत", "ज्ञान", "प्रौद्योगिकी",
            "🚀", "🔥", "💻", "✨", "🎉",
            "function", "algorithm", "transpiler", "compilation", "benchmark",
            "word-with-hyphen", "path/to/file", "https://example.com/rag/chunk",
            "123456", "9876543210", "PAN:ABCDE1234F",
        ]

        random_passed = 0
        total_chunks_verified = 0

        for test_idx in range(1000):
            num_words = rng.randint(1, 150)
            doc_words = [rng.choice(sample_words) for _ in range(num_words)]
            sep_pool = [" ", "  ", "\n", "\t", " \n "]
            doc_parts = []
            for w in doc_words:
                doc_parts.append(w)
                doc_parts.append(rng.choice(sep_pool))
            text = "".join(doc_parts)

            c_size = rng.randint(5, 120)
            c_overlap = rng.randint(0, c_size + 10)

            py_res = chunk_document._original(text, c_size, c_overlap)
            mojo_res = chunk_document(text, c_size, c_overlap)

            if chunk_document._last_backend != "native":
                print(f"[FAIL] Expected native backend at #{test_idx}, got {chunk_document._last_backend}")
                sys.exit(1)

            if type(mojo_res) is not list or any(type(item) is not str for item in mojo_res):
                raise AssertionError("chunk output types changed")
            if py_res != mojo_res:
                print(f"[FAIL] Mismatch at random test #{test_idx}: size={c_size}, overlap={c_overlap}")
                print(f"  Text len: {len(text)}")
                print(f"  Py chunk count:   {len(py_res)}")
                print(f"  Mojo chunk count: {len(mojo_res)}")
                for i in range(min(len(py_res), len(mojo_res))):
                    if py_res[i] != mojo_res[i]:
                        print(f"  First chunk mismatch at [{i}]:")
                        print(f"    Py:   {py_res[i]!r}")
                        print(f"    Mojo: {mojo_res[i]!r}")
                        break
                sys.exit(1)

            random_passed += 1
            total_chunks_verified += len(mojo_res)
    finally:
        chunk_document._force_native = False

    total_tests = deterministic_passed + random_passed
    native_runs = chunk_document._call_count_native
    print(f"[✓] Stage D2: RAG Document Chunker PASSED: {total_tests} tests verified ({total_chunks_verified} total chunks, {native_runs} default-native executions, 0 mismatches). Zero errors.")

if __name__ == "__main__":
    run_tests()
