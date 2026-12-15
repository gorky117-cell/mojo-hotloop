---
name: Independent External Evaluation (M1)
about: Submit independent non-maintainer evaluation metrics on unfamiliar Python functions
title: "[M1 Evaluation] <short summary>"
labels: evaluation, triage
---

## Evaluator Environment (No Maintainer Prompts Required)
- **Non-maintainer evaluator?** (Yes / No):
- **OS & Environment** (e.g. Ubuntu 24.04 native x86-64, WSL2 Ubuntu 24.04):
- **Python exact version** (`python --version`):
- **Mojo exact version** (`mojo --version`, or "Not installed"):
- **CPU model**:

## Installation & Quickstart Observations
- **Installation method** (`pip install <wheel>` / `pip install .` / offline):
- **Install succeeded on first attempt?** (Yes / No):
- **Time from clone/install to first `native` execution**:

## Unfamiliar Functions Tested (Your Own Python Code)
1. **Function(s) & workload type** (numerical, text/string, dict/set, buffer):
2. **Source modifications needed** (type hints, rewriting unsupported syntax, etc.):
3. **Observed `fn._last_backend` (`native` / `python_fallback*`)**:
4. **Correctness parity vs `fn._original(...)`**:
5. **Measured median runtime (Hotloop vs CPython) & compilation time**:
6. **Fallback reasons / warnings observed**:

## Top 3 Blockers & Practical Economic Value
1. Blocker 1:
2. Blocker 2:
3. Blocker 3:
- **Would you use this in its current state for a real hot loop? Why / why not?**:
