---
name: Unsupported Python Pattern
about: Report a real Python function or construct that Hotloop currently rejects or falls back on
title: "[Unsupported] <short pattern name>"
labels: enhancement, triage
---

## Environment
- **Hotloop version:** (`python -c "import hotloop; print(hotloop.__version__)"`)
- **Python / Mojo / OS:**

## Minimal Python Function
```python
from hotloop import hotloop

@hotloop
def example(...):
    ...
```

## Output of `hotloop explain --json <file>`
```json
```

## Why This Pattern Matters
Briefly describe how common this function is in your codebase and whether you expected automatic acceleration.
