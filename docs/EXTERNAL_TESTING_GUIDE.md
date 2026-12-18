# External Testing Guide — mojo-hotloop (`v0.3.0a30` public / `v0.3.0-alpha.35` engineering)

This guide explains how to independently verify the mojo-hotloop project
from scratch on your own machine.

---

## Prerequisites

### Required

- **Tested Linux Host:** **Ubuntu 24.04 LTS** (`x86_64`, native or **WSL2** on Windows 11; wheel ELF requires `GLIBC_2.34+` and untested distros are not qualified)
- **CPython 3.12** (`python3.12 --version` — tested on **3.12.16**, GIL-enabled)
- **git**

### For Native Mojo Acceleration (Optional but Recommended)

- **Mojo 1.2.0** via Modular toolchain:
  ```bash
  pip install mojo==1.2.0
  # Verify:
  mojo --version  # Should print: Mojo 1.2.0 (2016d0cd)
  ```

> [!NOTE]
> Without Mojo installed, all functions will execute via the Python fallback
> path. All correctness tests will still pass. Only the benchmark numbers
> will not be reproducible.

---

## Step 1 — Clone Alpha.30 (or Install Release Artifacts)

> Protected `main` intentionally remains on `v0.2.1`. Check out `v0.3.0a30` explicitly (or download the `v0.3.0a30` wheel/sdist from [GitHub Releases](https://github.com/gorky117-cell/mojo-hotloop/releases/tag/v0.3.0a30)):

```bash
git clone --branch v0.3.0a30 https://github.com/gorky117-cell/mojo-hotloop
cd mojo-hotloop

# Verify git HEAD / branch
git log --oneline -1

# Create venv and install
python3 -m venv .venv
.venv/bin/pip install -e .

# Verify install & environment readiness
.venv/bin/hotloop doctor
.venv/bin/python -c "from hotloop import hotloop, explain_fallback; print('Import OK')"
```

Use `.venv/bin/hotloop explain path/to/your_kernel.py` to inspect per-function AST eligibility and profitability hints before running `.venv/bin/hotloop build`.

---

## Step 2 — Smoke Test (No Mojo Required)

```bash
cat > /tmp/test_hotloop.py << 'EOF'
import warnings
warnings.simplefilter("always")
from hotloop import hotloop

@hotloop
def sum_squares(xs: list[float]) -> float:
    total: float = 0.0
    for i in range(len(xs)):
        total += xs[i] * xs[i]
    return total

data = [1.0, 2.0, 3.0, 4.0, 5.0]
result = sum_squares(data)
print(f"Result: {result}")
print(f"Backend: {sum_squares._last_backend}")
expected = sum(x*x for x in data)
assert abs(result - expected) < 1e-9, f"Mismatch: {result} != {expected}"
print("SMOKE TEST: PASS")
EOF

.venv/bin/python /tmp/test_hotloop.py
```

**Expected output** (without Mojo installed):
```
/tmp/test_hotloop.py:14: HotloopFallbackWarning: [mojo-hotloop] Falling back to Python implementation ...
Result: 55.0
Backend: python_fallback
SMOKE TEST: PASS
```

**Expected output** (with Mojo installed and `.so` pre-built):
```
Result: 55.0
Backend: native
SMOKE TEST: PASS
```

---

## Step 3 — Adversarial Compiler Tests (No Mojo Required)

```bash
.venv/bin/python tests/test_compiler_adversarial.py
```

**Expected output** (last 5 lines):
```
...
========================================================================
TOTAL: 50 tests  |  PASS: 49  |  EXP_FAIL: 1  |  UNEXPECTED FAIL: 0
========================================================================
```

Exit code should be `0`.

With Mojo installed, you can also run the runtime security & unfamiliar-function suites:

```bash
.venv/bin/python tests/test_runtime_security.py
.venv/bin/python tests/test_unfamiliar_functions.py
```

---

## Step 4 — Build All 7 Use Cases (Requires Mojo)

```bash
.venv/bin/python audit/test_ast_provenance.py
```

Each use case should report:
```
Return code: 0
STDOUT:
[*] mojo-hotloop building '...' using engine='ast', backend='mojo'
[+] Build SUCCESS: Successfully transpiled and built .../fast.so via AST engine.
```

All 7 must return code 0.

---

## Step 5 — Run All Verification Suites (Requires Mojo + pre-built .so)

```bash
cd /home/<user>/mojo-hotloop    # adjust path
.venv/bin/python audit/run_all_verifications.py
```

**Expected output**:
```
Discovered 7 verification suites.
--- Running examples/ar_spatial/verify.py ---
PASSED: ...1010 tests verified... 0 mismatches...
--- Running examples/geo_distance/verify.py ---
PASSED: ...1014 tests verified... 0 mismatches...
--- Running examples/ocr_matcher/verify.py ---
PASSED: ...1020 tests verified...
--- Running examples/pdf_cleaner/verify.py ---
PASSED: ...1020 tests verified...
--- Running examples/pii_scrubber/verify.py ---
PASSED: ...1019 tests verified...
--- Running examples/quant_backtest/verify.py ---
PASSED: ...1117 tests...
--- Running examples/rag_chunker/verify.py ---
PASSED: ...1020 tests verified...
=======================================================
Verification Suites Summary: 7/7 Passed
ALL VERIFICATION SUITES PASSED!
```

---

## Step 6 — Verify Clean pip Install

```bash
python3 -m venv /tmp/hl_external_test
/tmp/hl_external_test/bin/pip install /path/to/mojo-hotloop  # or pip install mojo-hotloop

/tmp/hl_external_test/bin/python /tmp/test_hotloop.py
# Should print: SMOKE TEST: PASS
```

---

## Step 7 — Verify Stale Cache Detection

```bash
cat > /tmp/stale_test.py << 'EOF'
import hashlib, json, os, tempfile
from hotloop.decorator import _is_binary_stale, _compute_file_hash

with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, "mod.py")
    so  = os.path.join(d, "mod.so")
    mf  = os.path.join(d, "mod.hotloop_manifest.json")

    with open(src, "w") as f: f.write("x = 1\n")
    with open(so, "wb") as f: f.write(b"\x7fELF")
    # Write a stale (wrong) hash in the manifest
    with open(mf, "w") as f:
        json.dump({"source_sha256": "deadbeef" * 8}, f)

    cur = _compute_file_hash(src)
    is_stale, reason = _is_binary_stale(so, src, cur)
    assert is_stale, f"Expected stale, got: {is_stale}, {reason}"
    print(f"STALE DETECTION: PASS ({reason})")
EOF

.venv/bin/python /tmp/stale_test.py
```

---

## Reporting Issues

If any step produces unexpected results:

1. Note the exact command you ran
2. Copy the full output (stdout + stderr)
3. Note your OS, Python version, and Mojo version (`mojo --version`)
4. Open a GitHub issue using the appropriate template:
   - `Installation Failure` — pip install fails
   - `Compiler Bug` — wrong transpiler output
   - `Native Crash` — SIGSEGV or abort

---

## What Cannot Be Independently Verified Without Mojo

- Native backend activation (`_last_backend == "native"`)
- Benchmark speedup numbers
- Correct Mojo compilation of generated `.mojo` source
- The 7,220-test verification suite results

All **correctness** properties (Python fallback behavior, stale cache
detection, adversarial transpiler tests) can be verified without Mojo.


---

## Measuring Time-to-First-Native Execution

To measure developer cold onboarding time in a clean environment:

```bash
python3 - << 'EOF'
import time
from hotloop import hotloop, explain_fallback

t0 = time.perf_counter()
@hotloop
def dot_diff(a: list[float], b: list[float]) -> float:
    return sum((x - y) * (x - y) for x, y in zip(a, b))

import numpy as np
x = np.linspace(0.0, 1.0, 1024)
y = np.linspace(0.0, 0.5, 1024)
_ = dot_diff(x, y)
print("First native call elapsed:", round(time.perf_counter() - t0, 3), "s", explain_fallback(dot_diff))
EOF
```

## M1 Independent External Evaluation Protocol (Non-Maintainers)

> **Milestone M1 Status:** Remains **incomplete** until at least two unaffiliated external developers submit independent evaluations under this protocol. Internal holdouts and synthetic benchmarks do not substitute for M1.

Internal project holdouts test compiler coverage but **do not** count as independent external validation (`M1`). Before advancing beyond `M1`, at least **two distinct non-maintainers** must independently install Hotloop and evaluate their own unfamiliar Python functions without maintainer source edits.

Use the [External Evaluation Issue Template](../.github/ISSUE_TEMPLATE/external_evaluation.md) or record the following fields verbatim:

1. **Installation success** (wheel/source install, Mojo present vs absent, OS/WSL2/Python exact version).
2. **Time to first native execution** (`_last_backend == "native"`).
3. **Required source modifications** (type annotations, unsupported syntax edits).
4. **Native admission rate** (functions compiled & executed natively vs fallen back).
5. **Correctness parity** (`fn(*args)` vs `fn._original(*args)` including edge cases & exceptions).
6. **Measured end-to-end performance** (warm `p50` Hotloop vs CPython, explicitly noting unprofitable cases).
7. **Compilation overhead** (`hotloop build` cold vs warm `.mojoc`/`.so` time).
8. **Observed fallback reasons & warnings** (`HotloopFallbackWarning` / `inspect_dispatch(fn)`).
9. **Top three practical blockers**.
10. **Practical economic value assessment**.

For error diagnosis during evaluation, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
