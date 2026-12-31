# Independent Developer Evaluation Kit (`v0.3.0a70`)

> If you try Mojo Hotloop on an existing Python function, I would appreciate feedback on installation, correctness, performance, unsupported patterns and where the developer experience can improve.

Independent external developer validation is **not yet complete**. Zero telemetry is collected and nothing is uploaded automatically.

## 1. Quick Evaluation Workflow

1. **Install & verify environment:** `hotloop doctor`
2. **Run 4 built-in sample workloads** (numeric loop, dictionary lookup, rolling computation, Unicode processing):
   ```bash
   python tools/m1_evaluate.py
   ```
3. **Evaluate your own `@hotloop` function:**
   ```bash
   hotloop explain path/to/your_module.py
   python tools/m1_evaluate.py --file path/to/your_module.py --json-out eval_report.json
   # Or export a local static / opt-in runtime JSON report:
   hotloop eval path/to/your_module.py --json
   hotloop eval path/to/your_module.py --run --iters 40 --json   # trusted code only
   ```
4. **Inspect backend, correctness, warm timing, and fallback:** Compare `fn(...)` vs `fn._original(...)`, check `fn._last_backend`, and call `hotloop.why(fn)`.

## 2. Privacy Before Sharing Feedback

Do **not** post confidential source code, private customer datasets, credentials, API keys, or personal filesystem paths/usernames. Reduce failing cases to a minimal synthetic reproducer before filing an issue.

## 3. GitHub Issue Templates (`.github/ISSUE_TEMPLATE/`)

- **Developer evaluation feedback:** `external_evaluation.md`
- **Installation problems:** `installation_failure.md`
- **Unsupported Python patterns:** `unsupported_pattern.md`
- **Incorrect results / unexpected fallback:** `fallback_or_wrong_result.md`
- **Performance regressions:** `performance_regression.md`
- **Compiler bug / native crash:** `compiler_bug.md`, `native_crash.md`
