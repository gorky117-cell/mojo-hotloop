---
name: Unexpected Fallback or Wrong Result
about: Report a mismatch between native Hotloop output and CPython __wrapped__, or an unexpected fallback reason
title: "[Correctness/Fallback] <short summary>"
labels: bug, triage
---

## Environment
- **Hotloop version:**
- **Python / Mojo / OS:**
- **`HOTLOOP_NO_AVX2` / `HOTLOOP_NO_FAST_DISPATCH`:** (unset / 1)

## Minimal Reproducer
```python
from hotloop import hotloop

@hotloop
def example(...):
    ...

native_out = example(...)
python_out = example._original(...)
print("backend:", example._last_backend, "why:", example.why())
print("native:", repr(native_out), "python:", repr(python_out))
```

## Expected vs Actual Behavior
- **Expected (`_original`):**
- **Actual (Hotloop):**
- **`hotloop explain --json` snippet:**
