"""Alpha.41 regression test: live HOTLOOP_NO_AVX2 environment semantics (before/after import, toggle, removal, subprocess)."""
import os
import subprocess
import sys

import hotloop._fast_dispatch as fd
from benchmarks.payload_gen import get_pdf_payloads, get_pii_payloads, get_rag_payloads
from examples.pdf_cleaner.original import clean_pdf_text
from examples.pii_scrubber.original import scrub_pii
from examples.rag_chunker.original import chunk_document


def test_live_hotloop_no_avx2_runtime_toggle():
    pdf_txt = get_pdf_payloads()["small"]["text"]
    pii_txt = get_pii_payloads()["medium"]["text"]
    rag_txt = get_rag_payloads()["medium"]["text"]
    orig = os.environ.get("HOTLOOP_NO_AVX2")
    try:
        os.environ.pop("HOTLOOP_NO_AVX2", None)
        hw, off0, _ = fd.avx2_status()
        assert off0 == 0
        assert clean_pdf_text(pdf_txt) == clean_pdf_text.__wrapped__(pdf_txt)
        assert clean_pdf_text._last_backend == "native"
        assert scrub_pii(pii_txt) == scrub_pii.__wrapped__(pii_txt)
        assert scrub_pii._last_backend == "native"
        assert chunk_document(rag_txt, 1024, 128) == chunk_document.__wrapped__(rag_txt, 1024, 128)
        assert chunk_document._last_backend == "native"

        # Toggle ON after import & native load
        os.environ["HOTLOOP_NO_AVX2"] = "1"
        hw1, off1, active1 = fd.avx2_status()
        assert hw1 == hw and off1 == 1 and active1 == 0
        assert clean_pdf_text(pdf_txt) == clean_pdf_text.__wrapped__(pdf_txt)
        assert clean_pdf_text._last_backend == "native"
        assert scrub_pii(pii_txt) == scrub_pii.__wrapped__(pii_txt)
        assert scrub_pii._last_backend == "native"
        assert chunk_document(rag_txt, 1024, 128) == chunk_document.__wrapped__(rag_txt, 1024, 128)
        assert chunk_document._last_backend == "native"

        # Toggle OFF again
        os.environ.pop("HOTLOOP_NO_AVX2", None)
        _, off2, _ = fd.avx2_status()
        assert off2 == 0
        assert clean_pdf_text(pdf_txt) == clean_pdf_text.__wrapped__(pdf_txt)
        assert clean_pdf_text._last_backend == "native"

        # Truthy variant ("yes") -> disabled; falsy ("0") -> enabled
        os.environ["HOTLOOP_NO_AVX2"] = "yes"
        assert fd.avx2_status()[1] == 1
        os.environ["HOTLOOP_NO_AVX2"] = "0"
        assert fd.avx2_status()[1] == 0
    finally:
        if orig is None:
            os.environ.pop("HOTLOOP_NO_AVX2", None)
        else:
            os.environ["HOTLOOP_NO_AVX2"] = orig

    # Subprocess inheritance check
    env_sub = dict(os.environ, HOTLOOP_NO_AVX2="1")
    r = subprocess.run(
        [sys.executable, "-c", "import hotloop._fast_dispatch as fd; s=fd.avx2_status(); assert s[1]==1 and s[2]==0, s"],
        env=env_sub, capture_output=True, text=True, check=True,
    )
    assert r.returncode == 0
