---
name: Independent Developer Evaluation (M1)
about: Share a sanitized evaluation summary of Mojo Hotloop on your own Python workload (no source upload required).
title: "[M1 Evaluation] <workload type> — <OS/CPU>"
labels: ["evaluation", "m1"]
---

Thank you for helping evaluate Mojo Hotloop (`v0.3.0a70`). **Do not paste proprietary source code, customer data, credentials, or personal filesystem paths/usernames.** Sanitized summaries only.

You can generate a local offline JSON summary (zero telemetry, zero upload) with:
- `hotloop doctor --json`
- `hotloop eval your_module.py --run --iters 40 --json` *(trusted code only)*
- or `python tools/m1_evaluate.py --json-out eval_report.json`

### 1. Operating system and environment
- OS / distro / kernel / CPU model:
- Python version & GIL status:
- Mojo version (`mojo --version`):
- Hotloop version (`0.3.0a70`):

### 2. Installation result
- Wheel or source install:
- Success / error summary (if failed, sanitized message):

### 3. Type of Python workload
*(e.g., numeric reduction, NumPy array loop, dict grouping, rolling window, UTF-8 text scanning — no proprietary logic needed)*

### 4. Native eligibility
- `native` / `python_fallback_*` / compile rejected:
- Active optimization tags from `hotloop explain` (optional):

### 5. Correctness result
- Output parity vs original Python (`PASS` / `FAIL`, note edge cases if any):

### 6. Original Python execution time (p50 / p95)

### 7. Hotloop execution time (p50 / p95)

### 8. Compilation time (cold / incremental, if measured)

### 9. Unexpected fallback (and `hotloop.why(fn)` / `_last_backend` message, if any)

### 10. Most significant adoption difficulty

### 11. Suggested improvements
