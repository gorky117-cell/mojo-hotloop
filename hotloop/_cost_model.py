"""Deterministic, explainable algorithm-selection cost model for Mojo Hotloop (Alpha.58 Phase E)."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

# Empirically calibrated from Alpha.57 B3 (len=1000: K=7 linear 4.12 us vs K=8 dict 39.57 us; K=50 40.59 vs 288.2 us).
INDEX_MAP_MIN_TRIP: int = 32
INDEX_MAP_MIN_LEN: int = 32

# Empirically calibrated from Alpha.57 Phase H & Alpha.58 Phase D size x query matrix.
RO_PYDS_SNAP_MIN_LEN: int = 16
RO_PYDS_SNAP_MAX_LEN: int = 65536
RO_PYDS_SNAP_TRIP_RATIO: int = 2

# Alpha.60 Phase E: String-keyed dict snapshots eliminate per-lookup PyUnicode_FromStringAndSize;
# initial conservative bounds calibrated against live N x M sweep.
RO_PYDS_STR_SNAP_MIN_LEN: int = 8
RO_PYDS_STR_SNAP_MAX_LEN: int = 65536
RO_PYDS_STR_SNAP_MAX_BYTES: int = 4 * 1024 * 1024
RO_PYDS_STR_SNAP_TRIP_RATIO: int = 2
NATIVE_ALLOC_MAX_BYTES: int = 256 * 1024 * 1024  # Phase F checked cap for user-derived native allocs

# Membership hash-set hoisting thresholds.
HSET_MIN_TRIP: int = 8
HSET_MIN_LEN: int = 16

# Sliding-window O(N) deque/prefix threshold.
SLIDING_WINDOW_MIN_W: int = 8

# Alpha.60 Phase D: Non-shared-predicate bitwise consecutive fusion showed inconsistent 0.87x-1.19x
# (0.93x-0.97x at 10k-50k). Shared-predicate bitwise fusion cuts predicate checks and DRAM sweeps
# (1.00x-1.27x on array('q') across 1k..1M), so only non-shared-pred bitwise fusion is gated off.
BITWISE_F2_FUSION_DEFAULT_ENABLED: bool = False

# Nested-loop frequency histogram O(N+M) thresholds (Alpha.59 Phase B/C).
FREQ_HIST_MIN_TRIP: int = 16
FREQ_HIST_MIN_LEN: int = 32
FREQ_HIST_MAX_LEN: int = 131072

# Combined sliding-window sum + sum-of-squares O(N) thresholds (Alpha.59 Phase B/C).
SW_SUM_SQ_MIN_W: int = 8
SW_SUM_SQ_MAX_W: int = 1000000

# Single source of truth for generated Mojo optimization markers (cli.py & hotloop.why).
MARKER_DESCRIPTIONS: Tuple[Tuple[str, str, str], ...] = (
    ("var _sw_val", "sliding-window-O(N)", "Converted nested O(N*W) rolling sum into O(N) Int128 sliding update."),
    ("var _swc_val", "sliding-window-count-O(N)", "Converted nested O(N*W) rolling count into O(N) sliding update."),
    ("var _swep_val", "sliding-window-extrema-pair-O(N)", "Converted rolling min+max pair into O(N) monotonic deque pair."),
    ("var _swe_val", "sliding-window-extrema-O(N)", "Converted rolling min/max into O(N) monotonic deque."),
    ("# hotloop:c19_sw_sum_sq:", "sliding-window-sum-sq-O(N)", "Converted combined rolling sum and sum-of-squares into O(N) Int128 update."),
    ("# hotloop:c18_nested_freq_hist:", "nested-freq-count-O(N+M)", "Replaced repeated inner equality-count scan with lazy O(N+M) histogram."),
    ("# hotloop:g1_multi_red_fused:", "multi-reduction-fusion", "Fused multiple reductions into a single pass."),
    ("# hotloop:f57_loop_fused:", "consecutive-loop-fusion", "Fused consecutive read-only loops over the same sequence."),
    ("# hotloop:f58_shared_pred_fused:", "shared-predicate-fusion", "Fused consecutive loops sharing an identical guard predicate."),
    ("# hotloop:f58_prod_cons_fused:", "producer-consumer-fusion", "Fused producer-consumer sequence pass to avoid intermediate allocation."),
    ("# hotloop:algo_select:ro_pyds_snap:", "ro-dict-set-auto-snapshot", "Lazily snapshots read-only exact dict/set into native hash table when query ratio pays off."),
    ("_pyds_dict_", "ro-dict-set-borrowed-capi", "Uses borrowed exact-type C-API lookups on read-only dict/set parameters."),
    ("_py_build_set_from_", "loop-invariant-membership-set", "Hoisted repeated sequence membership checks into a hash set."),
    ("_py_build_first_idx_", "loop-invariant-index-map", "Hoisted repeated list.index() scans into a first-occurrence map."),
    ("var _fhist_done", "loop-invariant-count-hist", "Hoisted repeated seq.count() scans into a lazy histogram."),
    ("var _pf_val", "prefix-sum-O(N)", "Converted nested prefix sum into O(N) running accumulation."),
    ("var _pfc_val", "prefix-count-O(N)", "Converted nested prefix count into O(N) running count."),
    ("# hotloop:c15_fused_comp:", "fused-comp-reduction", "Fused list comprehension directly into consumer reduction without materializing list."),
    ("var _ar_cnt", "arith-range-sum-O(1)", "Folded arithmetic range sum into O(1) closed form."),
    ("var _asq_lo128", "arith-sum-squares-O(1)", "Folded range sum-of-squares into O(1) closed form."),
    ("var _acb_lo128", "arith-sum-cubes-O(1)", "Folded range sum-of-cubes into O(1) closed form."),
    ("var _apc_st", "arith-periodic-count-O(1)", "Folded modular periodic count loop into O(1) closed form."),
    ("var _licm_len", "loop-invariant-len", "Hoisted loop-invariant len() out of loop."),
    ("var _rlicm_done", "loop-invariant-reduction", "Hoisted loop-invariant min/max/sum reduction out of loop."),
    ("var _slicm_done", "loop-invariant-str-query", "Hoisted loop-invariant string query out of loop."),
    ("var _spicm_done", "loop-invariant-str-pred", "Hoisted loop-invariant string predicate out of loop."),
    ("var _dicm_done", "loop-invariant-dict-get", "Hoisted loop-invariant dict lookup out of loop."),
    ("var _my_m0: Int =", "myers-dp-fast-path", "Dispatched edit distance to bit-parallel Myers fast path."),
    ("_utf8_find_raw_cur(", "utf8-cursor-search", "Used byte-cursor UTF-8 substring search."),
    ("_py_dict_inc_", "dict-single-probe-update", "Combined dictionary lookup and increment into a single probe."),
    ("# hotloop:c21_utf8_cp_count:", "utf8-cp-pred-count", "Counted codepoints matching ord(ch) predicate directly over UTF-8 bytes without Codepoint decoding or per-char overflow checks."),
    ("# hotloop:c20_wrap_sum_red:", "wrapped-range-checked-sum-reduction", "Executed wrapping Int64/UInt64 fused sum reduction with single end-of-loop overflow bound check."),
    ("# hotloop:c21_safe_range_acc:", "hoisted-range-overflow-proof", "Hoisted linear range(n) accumulator overflow check out of loop body."),
    ("# hotloop:f61_alloc_guard:", "checked-native-alloc-guard", "Guarded user-derived native allocation size to fall back to Python before Mojo OOM abort."),
    ("# hotloop:f62_alloc_guard:", "checked-native-alloc-guard", "Enforced overflow-safe 256 MiB native allocation cap on list/string/workspace allocations."),
    ("# hotloop:c22_pylist_direct_scan:", "pylist-direct-scan", "Fused single-pass PyList_ITEMS reduction eliminating temporary buffer allocation and second pass."),
    ("# hotloop:c20_simd_wrap_sum:", "c20-simd-wrap-sum", "Vectorized 4-wide SIMD wrapping Int64/UInt64 sum reduction with single end-of-loop overflow check."),
    ("# hotloop:g1_simd_multi_red", "g1-simd-multi-red", "Vectorized 4-wide SIMD fused min/max/sum multi-reduction over contiguous Int64 buffers."),
    ("# hotloop:c22_prefix_extrema_o_n:", "prefix-extrema-O(N)", "Converted nested O(N^2) prefix min/max slice scan into O(N) running extrema update."),
    ("# hotloop:a63_dedup_identity:", "dedup-list-identity-preserving", "Identity-preserving order-preserving dedup returning original PyObject elements."),
    ("# hotloop:c24_unique_ordered_o_n:", "unique-ordered-O(N)", "Converted O(N^2) order-preserving unique extraction into expected O(N) hash-set dedup."),
    ("# hotloop:c25_suffix_op_o_n:", "suffix-extrema-sum-O(N)", "Converted O(N^2) suffix min/max/sum loop into O(N) backward running pass."),
    ("# hotloop:c26_pair_count_o_n:", "pair-sum-count-O(N)", "Converted O(N^2) two-sum pair counting loop into expected O(N) complement hash-map count."),
    ("# hotloop:a63_dict_ret:", "native-dict-return", "Constructs and returns a fresh CPython dict natively (group-by or identity-preserving filter)."),
    ("# hotloop:d63_prod_cons_inlined:", "cross-fn-prod-cons-fusion", "Inlined pure list-producing helper directly into consumer reduction with zero intermediate list."),
    ("# hotloop:e63_alloc_guard:", "memory-aware-alloc-guard", "Checked overflow-safe native allocation bound before workspace or container growth."),
    ("# hotloop:c27_range_query_prefix_o_nq:", "range-query-prefix-O(N+Q)", "Converted repeated O(Q*N) range-sum queries into O(N+Q) recoverable Int128 prefix sums."),
    ("# hotloop:c28_nested_join_o_nm:", "nested-join-match-O(N+M)", "Converted O(N*M) equality join loop into expected O(N+M) hash-map aggregation."),
    ("# hotloop:c29_dict_ret:", "dict-agg-return-O(N)", "Constructs fresh CPython dict natively for freq_count, weighted_groupby, or groupby_min/max."),
    ("# hotloop:c30_multi_red_1pass:", "multi-reduction-single-pass", "Fused consecutive min/max/sum calls over immutable list[int] into one C-API memory pass."),
    ("# hotloop:d64_helper_guard:", "cross-fn-binding-guard", "Verified module-global helper identity before executing natively inlined pipeline."),
    ("# hotloop:e64_recoverable_calloc:", "recoverable-c-calloc", "Uses C calloc/free with explicit null-to-MemoryError handling instead of aborting allocator."),
    ("# hotloop:c23_dup_count_o_n:", "dup-count-O(N)", "Converted O(N^2) duplicate-index scan into O(N) bounded hash-set counting."),
    ("# hotloop:a62_ro_dict_iter:", "ro-dict-iter-capi", "Iterated read-only exact dict parameter via zero-allocation CPython PyDict_Next."),
    ("# hotloop:a62_inferred_empty_set:", "inferred-empty-set", "Inferred homogeneous native Set type for unannotated local set()."),
    ("# hotloop:c31_swep_val_ring:", "sliding-window-extrema-pair-ring", "Uses parallel (val, idx) power-of-2 ring-buffer monotonic deques eliminating indirect gathers and wrap branches."),
    ("# hotloop:c32_flat_open_addr_snap:", "flat-open-addr-snapshot-O(1)", "Replaced stdlib Dict/Set snapshot with recoverable calloc/free Fibonacci-hashed open-addressing table."),
    ("# hotloop:c33_zero_copy_freq_dict:", "zero-copy-freq-dict-O(N)", "Aggregates list[str] frequencies using borrowed PyObjectPtr keys and CPython cached hashes without string copies."),
    ("# hotloop:c33_dense_int_hist:", "dense-int-histogram-O(N+R)", "Uses recoverable dense calloc/free histogram array with order preservation for bounded integer domains."),
    ("# hotloop:c34_topk_selection:", "top-k-selection-O(N*K)", "Replaced full sorted(xs)[:k] / [0] / [-1] with bounded O(N*K) or O(N) selection."),
    ("# hotloop:c35_local_comp_fused:", "local-comp-producer-fused", "Fused single-use local list comprehension directly into consumer reduction without allocating intermediate list."),
    ("# hotloop:c36_scalar_licm_cse:", "scalar-licm-cse", "Hoisted pure non-raising loop-invariant scalar subexpression out of loop body."),
    ("# hotloop:e65_recoverable_calloc:", "recoverable-c-calloc-v2", "Uses recoverable calloc/free native tables with __deinit__/finally cleanup and explicit MemoryError handling."),
    ("# hotloop:e65_c24_c29_fast_capsule:", "c24-c29-fast-capsule", "Dispatches C24 dedup and C29 dict-returning kernels through _fc_ fast capsules with cached types_ptr."),
    ("# hotloop:f65_cond_freq_dict:", "cond-freq-dict-return-O(N)", "Builds filtered frequency dict natively via _fc_ fast capsule using dense int or zero-copy PyObjectPtr str table."),
    ("# hotloop:f65_scalar_pair_tuple:", "scalar-pair-tuple-return", "Executes single-pass reduction returning fresh CPython 2-tuple natively via _fc_ fast capsule."),
    ("# hotloop:g65_imp_helper_inlined:", "imp-loop-helper-inlined", "Converted pure imperative append-loop producer helper into fused comprehension with runtime rebinding guard."),
    ("# hotloop:a66_f64_direct_scan:", "pylist-float-direct-scan", "Fused single-pass PyList_ITEMS stateful float recurrence eliminating heap List[Float64] copy."),
    ("# hotloop:a66_hset_snap_int:", "recoverable-hset-snapshot-O(1)", "Replaced stdlib Dict membership set with recoverable calloc/free dense direct-index or Fibonacci open-addr _IntSnapSet."),
    ("# hotloop:a66_ro_dict_batch_sum:", "ro-dict-batch-sum-capi", "Batched repeated read-only dict.get(k, default) integer sum into one CPython C-API loop with Int128 overflow guard."),
    ("# hotloop:a66_fc_batched_float_guard:", "fc-batched-float-guard", "Combined multiple exact float type checks into a single bitwise-OR guard in _fc_ capsule."),
    ("# hotloop:c37_reusable_grouped_index:", "reusable-grouped-index-O(1)", "Detected repeated membership queries over an unmodified list[int] eligible for a shared recoverable _IntSnapSet index."),
    ("# hotloop:c38_multistage_pipeline_fused:", "multistage-pipeline-fused", "Fused multi-stage sequential pure list comprehensions into a single zero-intermediate pass."),
    ("# hotloop:c39_multi_rolling_stats:", "multi-rolling-stats-O(N)", "Fused rolling window sum and threshold count into a single O(N) sliding pass with Int128 overflow guard."),
    ("# hotloop:c40_str_pipeline_fused:", "str-pipeline-fused", "Fused multiple character-predicate counts over the same string into one UTF-8/Unicode pass."),
    ("# hotloop:c41_data_dependent_algo:", "data-dependent-algo-select", "Selects dynamically between direct C-API batch lookup and C32 dense/open-addr snapshot by query ratio."),
    ("# hotloop:c42_pure_cse_reuse:", "pure-reduction-cse", "Reused repeated identical pure reduction calls over an unmodified sequence within one block."),
    ("# hotloop:f66_workspace_reuse:", "recoverable-workspace-reuse", "Uses overflow-capped (256 MiB) recoverable calloc/free _HlIntWorkspace with __deinit__ cleanup."),
    ("# hotloop:g66_dict_comp_ret:", "native-dict-comp-return", "Constructs fresh CPython dict from dictionary comprehension natively via _fc_ capsule and PyDict_SetItem."),
    ("# hotloop:g66_tuple3_ret:", "scalar-tuple3-return", "Executes single-pass reduction returning fresh CPython 3-tuple natively via _fc_ capsule."),
    ("# hotloop:h66_multi_helper_pipe:", "multi-helper-pipeline-inlined", "Inlined multi-stage pure helper chain with transitive runtime rebinding guards."),
)


def choose_freq_hist_expr(trip_expr: str, len_expr: str) -> str:
    """Mojo boolean expression deciding lazy O(N+M) frequency histogram vs linear scan."""
    return (
        f"(({trip_expr}) >= {FREQ_HIST_MIN_TRIP}) and (({len_expr}) >= {FREQ_HIST_MIN_LEN}) "
        f"and (({len_expr}) <= {FREQ_HIST_MAX_LEN})"
    )


def describe_mojo_markers(fn_scope: str) -> List[Dict[str, str]]:
    """Return structured optimization descriptions detected in a generated Mojo function scope."""
    found: List[Dict[str, str]] = []
    seen = set()
    for needle, name, desc in MARKER_DESCRIPTIONS:
        if needle in fn_scope and name not in seen:
            seen.add(name)
            found.append({"name": name, "description": desc})
    return found


def choose_loop_fusion(
    is_ptr: bool,
    any_simd_eligible: bool,
    shared_pred: bool,
    has_bitwise: bool = False,
    allow_bitwise_fusion: bool = BITWISE_F2_FUSION_DEFAULT_ENABLED,
) -> Tuple[str, str]:
    """Select between separate SIMD/bitwise loops, shared-predicate fusion, or consecutive fusion."""
    if is_ptr and any_simd_eligible:
        return ("unfused_simd", "constituent pointer loop qualifies for 4-wide AVX2 SIMD; scalar fusion would suppress vectorization")
    if has_bitwise and not shared_pred and not allow_bitwise_fusion:
        return ("unfused_bitwise_unprofitable", "non-shared-predicate bitwise consecutive fusion adds branch/register pressure without consistent speedup; shared-predicate fusion remains enabled")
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
        "ro_pyds_str_snapshot": {
            "min_len": RO_PYDS_STR_SNAP_MIN_LEN,
            "max_len": RO_PYDS_STR_SNAP_MAX_LEN,
            "max_bytes": RO_PYDS_STR_SNAP_MAX_BYTES,
            "trip_ratio": RO_PYDS_STR_SNAP_TRIP_RATIO,
        },
        "hset_hoist": {"min_trip": HSET_MIN_TRIP, "min_len": HSET_MIN_LEN},
        "sliding_window": {"min_w": SLIDING_WINDOW_MIN_W},
        "sliding_window_sum_sq": {"min_w": SW_SUM_SQ_MIN_W, "max_w": SW_SUM_SQ_MAX_W},
        "freq_hist": {"min_trip": FREQ_HIST_MIN_TRIP, "min_len": FREQ_HIST_MIN_LEN, "max_len": FREQ_HIST_MAX_LEN},
        "bitwise_f2_fusion_default": BITWISE_F2_FUSION_DEFAULT_ENABLED,
        "loop_fusion_rule": "skip scalar fusion when a pointer loop qualifies for AVX2 SIMD or on non-shared-predicate bitwise consecutive loops (default off)",
    }
