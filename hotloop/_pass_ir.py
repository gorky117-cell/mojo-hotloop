# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""Reusable optimization-candidate IR, deterministic planner, and workspace estimator (Alpha.68 Phase H)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_WORKSPACE_BUDGET_BYTES = 256 * 1024 * 1024  # 256 MiB recoverable workspace cap

# Deterministic family precedence: algorithmic complexity > streaming/memory > fusion > specialization
_FAMILY_PRIORITY = {
    "algorithmic": 400,
    "streaming": 300,
    "fusion": 200,
    "layout": 150,
    "specialization": 100,
    "diagnostic": 0,
}


@dataclass
class OptimizationCandidate:
    """Structured metadata for one candidate compiler transformation."""

    pass_id: str
    family: str  # algorithmic | streaming | fusion | layout | specialization | diagnostic
    semantic_assumptions: Tuple[str, ...] = ()
    input_types: Tuple[str, ...] = ()
    output_type: str = "any"
    mutation_constraints: str = "read_only_inputs"
    complexity_from: str = "O(N)"
    complexity_to: str = "O(N)"
    estimated_mem_bytes: int = 0
    estimated_compile_cost: float = 1.0
    ownership_constraint: str = "no_borrowed_escape"
    runtime_guards: Tuple[str, ...] = ()
    profitability_score: float = 1.0
    conflicts: Tuple[str, ...] = ()
    dependencies: Tuple[str, ...] = ()
    decision: str = "pending"  # selected | rejected
    reason: str = ""
    fallback_reason: str = ""
    source_lines: Optional[Tuple[int, int]] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def estimate_workspace_bytes(kind: str, n: int = 1024, span: Optional[int] = None) -> int:
    """Return a conservative checked temporary-memory estimate in bytes (capped overflow-safe)."""
    n_safe = max(0, int(n))
    if kind in ("streaming", "f64_direct_scan", "str_scan_fusion", "pure_helper_spec", "cond_dict_comp"):
        return 0
    if kind in ("int_snap_set_dense", "dense_direct_index"):
        s = n_safe if span is None else max(0, int(span))
        return min(DEFAULT_WORKSPACE_BUDGET_BYTES + 1, s + 64)
    if kind in ("int_snap_set_hash", "int_snap_map", "repeated_join_idx"):
        cap = 16
        while cap < max(16, n_safe * 2):
            cap *= 2
            if cap > DEFAULT_WORKSPACE_BUDGET_BYTES // 16:
                return DEFAULT_WORKSPACE_BUDGET_BYTES + 1
        return cap * 16
    if kind in ("multi_rolling_stats", "grouped_agg_fusion"):
        return min(DEFAULT_WORKSPACE_BUDGET_BYTES + 1, n_safe * 8 + 1024)
    if kind == "grouped_agg_fusion_minimal":
        # Role-pruned workspace estimate (only requested accumulator arrays allocated)
        roles = max(1, int(span) if span is not None else 2)
        return min(DEFAULT_WORKSPACE_BUDGET_BYTES + 1, n_safe * 8 * roles + 512)
    if kind == "tuple_list_ret":
        return min(DEFAULT_WORKSPACE_BUDGET_BYTES + 1, n_safe * 8)
    if kind == "sorted_binsearch":
        return min(DEFAULT_WORKSPACE_BUDGET_BYTES + 1, n_safe * 8)
    return 0


def choose_adaptive_lookup_strategy(
    n_keys: int,
    n_queries: int,
    span: Optional[int] = None,
    budget_bytes: int = DEFAULT_WORKSPACE_BUDGET_BYTES,
) -> Tuple[str, int, str]:
    """C41 general profitability decision between linear/dense/hash/sorted/borrowed lookup."""
    nk = max(0, int(n_keys))
    nq = max(0, int(n_queries))
    if nk == 0 or nq == 0:
        return ("linear_scan", 0, "empty keys or queries")
    if nq * nk <= 256:
        return ("linear_scan", 0, f"tiny work {nq}*{nk}<=256")
    if span is not None and 0 <= span <= 65536 and span <= max(64, nk * 8):
        est = estimate_workspace_bytes("dense_direct_index", nk, span=span)
        if est <= budget_bytes and nq >= 4:
            return ("dense_direct_index", est, f"compact span={span} within 8*N and budget")
    hash_est = estimate_workspace_bytes("int_snap_map", nk)
    if nq >= 2 * nk and hash_est <= budget_bytes:
        return ("hash_snap", hash_est, f"reuse ratio {nq}/{nk}>=2 fits hash budget")
    if nq < 2 * nk:
        return ("borrowed_batch_lookup", 0, f"low reuse ratio {nq}/{nk}<2 avoids snapshot alloc")
    sort_est = estimate_workspace_bytes("sorted_binsearch", nk)
    if sort_est <= budget_bytes:
        return ("sorted_binsearch", sort_est, "hash exceeds budget; sorted array fits")
    return ("linear_scan", 0, "all indexed structures exceed workspace budget")


def select_candidates(
    candidates: List[OptimizationCandidate],
    memory_budget_bytes: int = DEFAULT_WORKSPACE_BUDGET_BYTES,
) -> Tuple[List[OptimizationCandidate], List[OptimizationCandidate]]:
    """Deterministically resolve conflicts, dependencies, compile cost, and workspace budget."""
    ranked = sorted(
        candidates,
        key=lambda c: (
            _FAMILY_PRIORITY.get(c.family, 50),
            float(c.profitability_score),
            -int(c.estimated_mem_bytes),
            -float(c.estimated_compile_cost),
            c.pass_id,
        ),
        reverse=True,
    )
    selected: List[OptimizationCandidate] = []
    rejected: List[OptimizationCandidate] = []
    selected_ids = set()
    blocked_ids = set()
    used_mem = 0

    for cand in ranked:
        if cand.pass_id in blocked_ids:
            cand.decision = "rejected"
            if not cand.reason:
                cand.reason = "conflicts with higher-priority selected pass"
            rejected.append(cand)
            continue
        missing_deps = [d for d in cand.dependencies if d not in selected_ids]
        if missing_deps:
            cand.decision = "rejected"
            cand.reason = f"missing dependency: {','.join(missing_deps)}"
            rejected.append(cand)
            continue
        if cand.estimated_mem_bytes > memory_budget_bytes or used_mem + cand.estimated_mem_bytes > memory_budget_bytes:
            cand.decision = "rejected"
            cand.reason = f"workspace estimate {cand.estimated_mem_bytes}B exceeds budget {memory_budget_bytes}B"
            rejected.append(cand)
            continue
        if cand.profitability_score <= 0.0:
            cand.decision = "rejected"
            cand.reason = "non-positive profitability estimate"
            rejected.append(cand)
            continue
        cand.decision = "selected"
        if not cand.reason:
            cand.reason = f"selected ({cand.family}: {cand.complexity_from} -> {cand.complexity_to})"
        selected.append(cand)
        selected_ids.add(cand.pass_id)
        used_mem += max(0, int(cand.estimated_mem_bytes))
        for conf in cand.conflicts:
            blocked_ids.add(conf)

    return selected, rejected


def build_pass_plan(
    candidates: List[OptimizationCandidate],
    memory_budget_bytes: int = DEFAULT_WORKSPACE_BUDGET_BYTES,
) -> Dict[str, Any]:
    """Build a deterministic JSON-serializable pass plan with conflict/cost accounting."""
    selected, rejected = select_candidates(list(candidates), memory_budget_bytes=memory_budget_bytes)
    payload = {
        "selected": [c.to_dict() for c in selected],
        "rejected": [c.to_dict() for c in rejected],
        "total_estimated_mem_bytes": sum(max(0, int(c.estimated_mem_bytes)) for c in selected),
        "total_estimated_compile_cost": round(sum(float(c.estimated_compile_cost) for c in selected), 3),
        "memory_budget_bytes": int(memory_budget_bytes),
    }
    digest_basis = json.dumps(
        {
            "sel": [(c.pass_id, c.reason) for c in selected],
            "rej": [(c.pass_id, c.reason) for c in rejected],
            "budget": int(memory_budget_bytes),
        },
        sort_keys=True,
    ).encode("utf-8")
    payload["deterministic_key"] = hashlib.sha256(digest_basis).hexdigest()[:16]
    return payload
