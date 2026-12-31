# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Opt-in experimental multicore execution helpers (Alpha.68 Phase E).

Default @hotloop execution remains strictly single-threaded. These helpers release
the CPython GIL ONLY over owned immutable snapshots (float64) or pinned immutable
objects (bytes / compact-ASCII str) with deterministic left-to-right chunk reduction.

Alpha.68 upgrades execution to a lazy, bounded, fork-safe persistent worker pool
(up to 3 background workers + calling thread = 4 total) with explicit shutdown,
Py_AtExit cleanup, single in-flight slot (controlled nested parallelism), and
evidence-based adaptive crossover thresholds (mode='pool' default; mode='per_call'
retained for controlled comparison against Alpha.67).
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Union

PARALLEL_MIN_WORK = 250000
ADAPTIVE_THRESHOLDS: Dict[str, int] = {
    "sum_sq_f64": 250000,
    "exp_decay_batch_f64": 131072,
    "count_byte_batch_bytes": 262144,
}
SUPPORTED_WORKERS = (1, 2, 4)
SUPPORTED_MODES = ("pool", "per_call")

try:
    from . import _fast_dispatch as _fd
except Exception:
    _fd = None


def parallel_available() -> bool:
    return _fd is not None and hasattr(_fd, "par_sum_sq_f64")


def pool_stats() -> Dict[str, Any]:
    """Return live persistent worker pool counters (or empty fallback status)."""
    if _fd is not None and hasattr(_fd, "par_pool_stats"):
        return dict(_fd.par_pool_stats())
    return {"available": False, "workers_alive": 0}


def shutdown_pool() -> None:
    """Deterministically join and stop persistent background worker threads."""
    if _fd is not None and hasattr(_fd, "par_pool_shutdown"):
        _fd.par_pool_shutdown()


def _check_workers(workers: int) -> int:
    if isinstance(workers, bool) or workers not in SUPPORTED_WORKERS:
        raise ValueError(f"workers must be one of {SUPPORTED_WORKERS}")
    return int(workers)


def _check_mode(mode: str) -> str:
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"mode must be one of {SUPPORTED_MODES}")
    return mode


def par_sum_sq_f64(
    buf: object,
    workers: int = 2,
    *,
    mode: str = "pool",
    adaptive: bool = True,
) -> float:
    """Opt-in deterministic chunked sum-of-squares over contiguous float64 buffer."""
    w = _check_workers(workers)
    m = _check_mode(mode)
    if parallel_available():
        return float(_fd.par_sum_sq_f64(buf, w, m, bool(adaptive)))
    mv = memoryview(buf)  # type: ignore[arg-type]
    s = 0.0
    for v in mv:
        s += v * v
    return s


def par_exp_decay_batch_f64(
    flat_buf: object,
    n_series: int,
    decay: float,
    workers: int = 2,
    *,
    mode: str = "pool",
    adaptive: bool = True,
) -> List[float]:
    """Opt-in parallel independent batch exponential decay (bit-exact across 1/2/4 workers)."""
    w = _check_workers(workers)
    m = _check_mode(mode)
    if parallel_available():
        return _fd.par_exp_decay_batch_f64(flat_buf, int(n_series), float(decay), w, m, bool(adaptive))
    mv = memoryview(flat_buf)  # type: ignore[arg-type]
    n = len(mv)
    if n_series <= 0 or n % n_series != 0:
        raise ValueError("n_series must be >0 and evenly divide buffer length")
    slen = n // n_series
    weight = 1.0 - float(decay)
    out: List[float] = []
    for r in range(n_series):
        base = r * slen
        if slen == 0:
            out.append(0.0)
            continue
        st = float(mv[base])
        for i in range(1, slen):
            st = st * float(decay) + float(mv[base + i]) * weight
        out.append(st)
    return out


def par_count_byte_batch(
    docs: Sequence[Union[bytes, str]],
    thr_byte: int = 127,
    workers: int = 2,
    *,
    mode: str = "pool",
    adaptive: bool = True,
) -> List[int]:
    """Opt-in parallel immutable byte/compact-ASCII count across document batches."""
    w = _check_workers(workers)
    m = _check_mode(mode)
    if parallel_available() and isinstance(docs, list):
        return _fd.par_count_byte_batch(docs, int(thr_byte), w, m, bool(adaptive))
    thr = int(thr_byte)
    if thr < 0 or thr > 255:
        raise ValueError("thr_byte must be in [0, 255]")
    res: List[int] = []
    for d in docs:
        if isinstance(d, bytes):
            res.append(sum(1 for b in d if b > thr))
        elif isinstance(d, str) and d.isascii():
            res.append(sum(1 for b in d.encode("ascii") if b > thr))
        else:
            raise TypeError("exact bytes or compact-ASCII str elements required")
    return res
