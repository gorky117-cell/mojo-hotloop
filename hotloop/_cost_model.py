"""Deterministic, explainable algorithm-selection cost model for Mojo Hotloop (Alpha.58 Phase E)."""
from __future__ import annotations

from typing import Any, Dict, Tuple

# Empirically calibrated from Alpha.57 B3 (len=1000: K=7 linear 4.12 us vs K=8 dict 39.57 us; K=50 40.59 vs 288.2 us).
INDEX_MAP_MIN_TRIP: int = 32
INDEX_MAP_MIN_LEN: int = 32

# Empirically calibrated from Alpha.57 Phase H & Alpha.58 Phase D size x query matrix.
RO_PYDS_SNAP_MIN_LEN: int = 16
RO_PYDS_SNAP_MAX_LEN: int = 65536
RO_PYDS_SNAP_TRIP_RATIO: int = 2

# Membership hash-set hoisting thresholds.
HSET_MIN_TRIP: int = 8
HSET_MIN_LEN: int = 16

# Sliding-window O(N) deque/prefix threshold.
SLIDING_WINDOW_MIN_W: int = 8


def choose_loop_fusion(is_ptr: bool, any_simd_eligible: bool, shared_pred: bool) -> Tuple[str, str]:
    """Select between separate SIMD loops, shared-predicate fusion, or consecutive fusion."""
    if is_ptr and any_simd_eligible:
        return ("unfused_simd", "constituent pointer loop qualifies for 4-wide AVX2 SIMD; scalar fusion would suppress vectorization")
    if shared_pred:
        return ("shared_pred_fusion", "consecutive read-only loops share an identical pure guard predicate")
    return ("consecutive_fusion", "consecutive read-only loops share one pass without suppressing SIMD")


def choose_index_map_expr(trip_expr: str, len_expr: str) -> str:
    """Mojo boolean expression deciding lazy first-occurrence index-map vs linear scan."""
    return f"(({trip_expr}) >= {INDEX_MAP_MIN_TRIP}) and (({len_expr}) >= {INDEX_MAP_MIN_LEN})"


def choose_ro_pyds_snap_expr(trip_expr: str, len_expr: str) -> str:
    """Mojo boolean expression deciding lazy native dict/set snapshot vs borrowed C-API."""
    return (
        f"(({len_expr}) >= {RO_PYDS_SNAP_MIN_LEN}) and (({len_expr}) <= {RO_PYDS_SNAP_MAX_LEN}) "
        f"and (({trip_expr}) >= ({RO_PYDS_SNAP_TRIP_RATIO} * ({len_expr})))"
    )


def explain_policy() -> Dict[str, Any]:
    """Return human- and machine-readable thresholds for diagnostics."""
    return {
        "index_map": {"min_trip": INDEX_MAP_MIN_TRIP, "min_len": INDEX_MAP_MIN_LEN},
        "ro_pyds_snapshot": {
            "min_len": RO_PYDS_SNAP_MIN_LEN,
            "max_len": RO_PYDS_SNAP_MAX_LEN,
            "trip_ratio": RO_PYDS_SNAP_TRIP_RATIO,
        },
        "hset_hoist": {"min_trip": HSET_MIN_TRIP, "min_len": HSET_MIN_LEN},
        "sliding_window": {"min_w": SLIDING_WINDOW_MIN_W},
        "loop_fusion_rule": "skip scalar fusion when any constituent pointer loop qualifies for AVX2 SIMD",
    }
