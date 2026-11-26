# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Offline, deterministic AST analyses for bounds elimination, bounded integers,
constant table promotion, and zero-copy _PyStr parameter propagation."""

import ast
from typing import Dict, List, Optional, Set, Tuple, Any

_INT62_MAX = 1 << 62
_INT62_MIN = -(1 << 62)
_MAX_MEM_LEN = 1 << 46


def _is_exact_int_const(node: ast.AST) -> Optional[int]:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _is_exact_int_const(node.operand)
        if inner is not None:
            return -inner
    return None


def _is_exact_num_const(node: ast.AST) -> Optional[Tuple[str, object]]:
    if isinstance(node, ast.Constant):
        if type(node.value) is int:
            return "Int", node.value
        if type(node.value) is float:
            return "Float64", node.value
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _is_exact_num_const(node.operand)
        if inner is not None:
            return inner[0], -inner[1]  # type: ignore[operator]
    return None


def collect_static_tuple_lists(func_def: ast.FunctionDef) -> Dict[str, Tuple[str, int, ast.List]]:
    """Find local read-only constant numeric list literals (len >= 4) safe to emit as StaticTuple."""
    param_names = {a.arg for a in func_def.args.args}
    assigns: Dict[str, List[ast.List]] = {}
    bad_vars: Set[str] = set(param_names)

    parent_map: Dict[int, ast.AST] = {}
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    for parent in ast.walk(body_mod):
        for child in ast.iter_child_nodes(parent):
            parent_map[id(child)] = parent

    for node in ast.walk(body_mod):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            v = node.target.id
            if isinstance(node.value, ast.List) and len(node.value.elts) >= 4:
                assigns.setdefault(v, []).append(node.value)
            else:
                bad_vars.add(v)
        elif isinstance(node, ast.Assign):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                v = node.targets[0].id
                if isinstance(node.value, ast.List) and len(node.value.elts) >= 4:
                    assigns.setdefault(v, []).append(node.value)
                else:
                    bad_vars.add(v)
            else:
                for t in node.targets:
                    for sub in ast.walk(t):
                        if isinstance(sub, ast.Name):
                            bad_vars.add(sub.id)
        elif isinstance(node, ast.AugAssign):
            for sub in ast.walk(node.target):
                if isinstance(sub, ast.Name):
                    bad_vars.add(sub.id)
        elif isinstance(node, ast.For):
            if isinstance(node.target, ast.Name):
                bad_vars.add(node.target.id)

    for node in ast.walk(body_mod):
        if isinstance(node, ast.Name) and node.id in assigns and node.id not in bad_vars:
            parent = parent_map.get(id(node))
            if isinstance(node.ctx, ast.Store):
                # Only allowed on the LHS of the single defining Assign/AnnAssign
                if isinstance(parent, (ast.Assign, ast.AnnAssign)):
                    continue
                bad_vars.add(node.id)
            elif isinstance(node.ctx, ast.Load):
                if (
                    isinstance(parent, ast.Subscript)
                    and parent.value is node
                    and isinstance(parent.ctx, ast.Load)
                    and not isinstance(parent.slice, ast.Slice)
                ):
                    continue
                if (
                    isinstance(parent, ast.Call)
                    and isinstance(parent.func, ast.Name)
                    and parent.func.id == "len"
                    and len(parent.args) == 1
                    and parent.args[0] is node
                ):
                    continue
                bad_vars.add(node.id)

    out: Dict[str, Tuple[str, int, ast.List]] = {}
    for v, lists in assigns.items():
        if v in bad_vars or len(lists) != 1:
            continue
        lst = lists[0]
        parsed = [_is_exact_num_const(e) for e in lst.elts]
        if any(p is None for p in parsed):
            continue
        has_float = any(p[0] == "Float64" for p in parsed if p is not None)
        elem_t = "Float64" if has_float else "Int"
        out[v] = (elem_t, len(lst.elts), lst)
    return out


def is_pure_int_expr(node: ast.expr, pure_int_vars: Set[str]) -> bool:
    if _is_exact_int_const(node) is not None:
        return True
    if isinstance(node, ast.Name):
        return node.id in pure_int_vars
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "len" and len(node.args) == 1:
            return True
        if node.func.id in ("min", "max") and len(node.args) >= 2:
            return all(is_pure_int_expr(a, pure_int_vars) for a in node.args)
        if node.func.id == "abs" and len(node.args) == 1:
            return is_pure_int_expr(node.args[0], pure_int_vars)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Invert)):
        return is_pure_int_expr(node.operand, pure_int_vars)
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult, ast.BitAnd, ast.BitOr, ast.BitXor, ast.Mod, ast.FloorDiv)
    ):
        return is_pure_int_expr(node.left, pure_int_vars) and is_pure_int_expr(node.right, pure_int_vars)
    return False


def eval_int_interval(
    node: ast.expr,
    intervals: Dict[str, Tuple[Optional[int], Optional[int]]],
    pure_int_vars: Set[str],
) -> Optional[Tuple[int, int]]:
    """Return conservative (lo, hi) within safe signed 64-bit bounds, or None if unbounded/non-int."""
    iv = _eval_int_interval_raw(node, intervals, pure_int_vars)
    if iv is _UNINIT or iv is None:
        return None
        return None
    lo, hi = iv
    if lo is None or hi is None:
        return None
    if lo < _INT62_MIN or hi > _INT62_MAX:
        return None
    return (lo, hi)


_UNINIT = object()


def _eval_int_interval_raw(
    node: ast.expr,
    intervals: Dict[str, Tuple[Optional[int], Optional[int]]],
    pure_int_vars: Set[str],
):
    c = _is_exact_int_const(node)
    if c is not None:
        return (c, c)
    if isinstance(node, ast.Name):
        if node.id not in pure_int_vars:
            return None
        if node.id not in intervals:
            return _UNINIT
        return intervals[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "len" and len(node.args) == 1:
            return (0, _MAX_MEM_LEN)
        if node.func.id in ("min", "max") and len(node.args) >= 2:
            sub = [_eval_int_interval_raw(a, intervals, pure_int_vars) for a in node.args]
            if any(s is None for s in sub):
                return None
            if any(s is _UNINIT for s in sub):
                return _UNINIT
            los = [s[0] for s in sub]  # type: ignore[index]
            his = [s[1] for s in sub]  # type: ignore[index]
            lo = None if any(x is None for x in los) else min(los)  # type: ignore[type-var]
            hi = None if any(x is None for x in his) else max(his)  # type: ignore[type-var]
            return (lo, hi)
        if node.func.id == "abs" and len(node.args) == 1:
            sub = _eval_int_interval_raw(node.args[0], intervals, pure_int_vars)
            if sub is None or sub is _UNINIT:
                return sub
            lo, hi = sub
            if lo is None or hi is None:
                return (0, None)
            return (0 if lo <= 0 <= hi else min(abs(lo), abs(hi)), max(abs(lo), abs(hi)))
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        sub = _eval_int_interval_raw(node.operand, intervals, pure_int_vars)
        if sub is None or sub is _UNINIT:
            return sub
        lo, hi = sub
        return (-hi if hi is not None else None, -lo if lo is not None else None)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.BitAnd):
            mc = _is_exact_int_const(node.right)
            if mc is not None and 0 <= mc <= 0xFFFFFFFFFFFF and is_pure_int_expr(node.left, pure_int_vars):
                return (0, mc)
            mc = _is_exact_int_const(node.left)
            if mc is not None and 0 <= mc <= 0xFFFFFFFFFFFF and is_pure_int_expr(node.right, pure_int_vars):
                return (0, mc)
            return None
        if isinstance(node.op, ast.Mod):
            mc = _is_exact_int_const(node.right)
            if mc is not None and 0 < mc <= 0xFFFFFFFF and is_pure_int_expr(node.left, pure_int_vars):
                liv = _eval_int_interval_raw(node.left, intervals, pure_int_vars)
                if liv is _UNINIT:
                    return _UNINIT
                if liv is not None and liv[0] is not None and liv[0] >= 0:
                    return (0, mc - 1)
                return (-(mc - 1), mc - 1)
            return None
        liv = _eval_int_interval_raw(node.left, intervals, pure_int_vars)
        riv = _eval_int_interval_raw(node.right, intervals, pure_int_vars)
        if liv is None or riv is None:
            return None
        if liv is _UNINIT or riv is _UNINIT:
            return _UNINIT
        la, ha = liv
        lb, hb = riv
        if isinstance(node.op, ast.Add):
            lo = None if (la is None or lb is None) else max(_INT62_MIN - 1, la + lb)
            hi = None if (ha is None or hb is None) else min(_INT62_MAX + 1, ha + hb)
            return (lo, hi)
        if isinstance(node.op, ast.Sub):
            lo = None if (la is None or hb is None) else max(_INT62_MIN - 1, la - hb)
            hi = None if (ha is None or lb is None) else min(_INT62_MAX + 1, ha - lb)
            return (lo, hi)
        if isinstance(node.op, ast.Mult):
            if la is None or ha is None or lb is None or hb is None:
                return None
            prods = (la * lb, la * hb, ha * lb, ha * hb)
            lo, hi = min(prods), max(prods)
            if lo < _INT62_MIN or hi > _INT62_MAX:
                return None
            return (lo, hi)
    return None


def analyze_int_intervals(
    func_def: ast.FunctionDef,
    args: List[Tuple[str, str, str, Optional[str]]],
    static_tuples: Dict[str, Tuple[str, int, ast.List]],
) -> Tuple[Set[str], Dict[str, Tuple[Optional[int], Optional[int]]]]:
    """
    Compute conservatively sound signed-int sets & intervals over local variables.
    Returns (pure_int_vars, intervals).
    """
    pure_int_vars: Set[str] = set()
    blocked: Set[str] = set(static_tuples.keys())
    for name, py_t, _, elem_t in args:
        if elem_t is None and py_t == "int":
            pure_int_vars.add(name)
        else:
            blocked.add(name)

    # First identify pure int variables vs potentially float/str/bool/collection vars
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    # Collect explicit annotations first
    for st in ast.walk(body_mod):
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
            ann = st.annotation
            if isinstance(ann, ast.Name) and ann.id == "int":
                if st.target.id not in blocked:
                    pure_int_vars.add(st.target.id)
            else:
                blocked.add(st.target.id)
        elif isinstance(st, ast.For) and isinstance(st.target, ast.Name):
            if isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                if st.target.id not in blocked:
                    pure_int_vars.add(st.target.id)
            else:
                blocked.add(st.target.id)

    # Fixed point discovery of unannotated int assignments
    for _ in range(5):
        changed = False
        for st in ast.walk(body_mod):
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                v = st.targets[0].id
                if v in blocked:
                    continue
                if is_pure_int_expr(st.value, pure_int_vars):
                    if v not in pure_int_vars:
                        pure_int_vars.add(v)
                        changed = True
                else:
                    pure_int_vars.discard(v)
                    blocked.add(v)
                    changed = True
            elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                v = st.target.id
                if v in blocked:
                    continue
                if isinstance(st.op, ast.Div) or not is_pure_int_expr(st.value, pure_int_vars):
                    pure_int_vars.discard(v)
                    blocked.add(v)
                    changed = True
        if not changed:
            break
    pure_int_vars -= blocked

    def _join(
        a: Optional[Tuple[Optional[int], Optional[int]]],
        b: Optional[Tuple[Optional[int], Optional[int]]],
    ) -> Tuple[Optional[int], Optional[int]]:
        if a is None:
            return b if b is not None else (None, None)
        if b is None:
            return a
        lo = None if (a[0] is None or b[0] is None) else min(a[0], b[0])
        hi = None if (a[1] is None or b[1] is None) else max(a[1], b[1])
        return (lo, hi)

    intervals: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
    for name, py_t, _, elem_t in args:
        if name in pure_int_vars:
            intervals[name] = (None, None)

    for iter_idx in range(6):
        seen_assigns: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
        for name, py_t, _, elem_t in args:
            if name in pure_int_vars:
                seen_assigns[name] = (None, None)

        def _record(v: str, iv) -> None:
            if v not in pure_int_vars or iv is _UNINIT:
                return
            if iv is None:
                seen_assigns[v] = (None, None)
            else:
                seen_assigns[v] = _join(seen_assigns.get(v), iv)

        def _clamp_with_cond(
            base_ivs: Dict[str, Tuple[Optional[int], Optional[int]]],
            cond: ast.expr,
        ) -> Dict[str, Tuple[Optional[int], Optional[int]]]:
            out = dict(base_ivs)
            clauses = cond.values if (isinstance(cond, ast.BoolOp) and isinstance(cond.op, ast.And)) else [cond]
            for cl in clauses:
                if isinstance(cl, ast.Compare) and len(cl.ops) == 1:
                    op, lhs, rhs = cl.ops[0], cl.left, cl.comparators[0]
                    vname = None
                    min_req = None
                    c_r = _is_exact_int_const(rhs)
                    c_l = _is_exact_int_const(lhs)
                    if isinstance(lhs, ast.Name) and c_r is not None:
                        if isinstance(op, ast.Gt):
                            vname, min_req = lhs.id, c_r + 1
                        elif isinstance(op, ast.GtE):
                            vname, min_req = lhs.id, c_r
                    elif isinstance(rhs, ast.Name) and c_l is not None:
                        if isinstance(op, ast.Lt):
                            vname, min_req = rhs.id, c_l + 1
                        elif isinstance(op, ast.LtE):
                            vname, min_req = rhs.id, c_l
                    if vname and min_req is not None and vname in out:
                        olo, ohi = out[vname]
                        nlo = max(olo, min_req) if olo is not None else min_req
                        out[vname] = (nlo, ohi)
            return out

        def _walk_stmts(stmts: List[ast.stmt], cur_ivs: Dict[str, Tuple[Optional[int], Optional[int]]]) -> None:
            for st in stmts:
                if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                    if st.value is not None:
                        _record(st.target.id, _eval_int_interval_raw(st.value, cur_ivs, pure_int_vars))
                elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    _record(st.targets[0].id, _eval_int_interval_raw(st.value, cur_ivs, pure_int_vars))
                elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                    v = st.target.id
                    if v in pure_int_vars:
                        fake_bin = ast.BinOp(
                            left=ast.Name(id=v, ctx=ast.Load()), op=st.op, right=st.value
                        )
                        _record(v, _eval_int_interval_raw(fake_bin, cur_ivs, pure_int_vars))
                elif isinstance(st, ast.If):
                    then_ivs = _clamp_with_cond(cur_ivs, st.test)
                    _walk_stmts(st.body, then_ivs)
                    _walk_stmts(st.orelse, cur_ivs)
                elif isinstance(st, ast.For) and isinstance(st.target, ast.Name):
                    if isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                        rargs = st.iter.args
                        if len(rargs) == 1:
                            lo_r = 0
                            stop_iv = _eval_int_interval_raw(rargs[0], cur_ivs, pure_int_vars)
                            hi_r = (stop_iv[1] - 1) if (stop_iv is not None and stop_iv is not _UNINIT and stop_iv[1] is not None) else None
                            _record(st.target.id, (lo_r, hi_r))
                        elif len(rargs) == 2:
                            s_iv = _eval_int_interval_raw(rargs[0], cur_ivs, pure_int_vars)
                            e_iv = _eval_int_interval_raw(rargs[1], cur_ivs, pure_int_vars)
                            lo_r = s_iv[0] if (s_iv is not None and s_iv is not _UNINIT) else None
                            hi_r = (e_iv[1] - 1) if (e_iv is not None and e_iv is not _UNINIT and e_iv[1] is not None) else None
                            _record(st.target.id, (lo_r, hi_r))
                        else:
                            _record(st.target.id, (None, None))
                    _walk_stmts(st.body, cur_ivs)
                    _walk_stmts(st.orelse, cur_ivs)
                elif isinstance(st, ast.While):
                    then_ivs = _clamp_with_cond(cur_ivs, st.test)
                    _walk_stmts(st.body, then_ivs)
                    _walk_stmts(st.orelse, cur_ivs)
                else:
                    for ch_attr in ("body", "orelse", "handlers", "finalbody"):
                        sub = getattr(st, ch_attr, None)
                        if isinstance(sub, list):
                            if ch_attr == "handlers":
                                for h in sub:
                                    _walk_stmts(getattr(h, "body", []), cur_ivs)
                            else:
                                _walk_stmts(sub, cur_ivs)

        _walk_stmts(func_def.body, intervals)

        if iter_idx >= 2:
            # Standard widening to ensure fast convergence on counters (`i += 1`)
            for v, (nlo, nhi) in list(seen_assigns.items()):
                if v in intervals:
                    olo, ohi = intervals[v]
                    wlo = None if (olo is None or (nlo is not None and nlo < olo)) else nlo
                    whi = None if (ohi is None or (nhi is not None and nhi > ohi)) else nhi
                    seen_assigns[v] = (wlo, whi)

        if seen_assigns == intervals:
            break
        intervals = seen_assigns

    return pure_int_vars, intervals


def analyze_bounds_context(
    func_def: ast.FunctionDef,
    args: List[Tuple[str, str, str, Optional[str]]],
    active_ptr_lens: Dict[str, str],
    static_tuples: Dict[str, Tuple[str, int, ast.List]],
    pure_int_vars: Set[str],
    int_intervals: Dict[str, Tuple[Optional[int], Optional[int]]],
) -> Tuple[
    Set[str],
    Dict[str, Set[str]],
    Dict[str, int],
    Dict[str, Set[str]],
    Dict[str, Tuple[str, int]],
]:
    """
    Analyze top-level prologue invariants & monotonic non-negative variables:
    Returns:
        ro_seqs: read-only sequences (parameters, static_tuples, post-init fixed local lists)
        seq_len_vars: length var -> set of seqs whose len(seq) == var
        fixed_seq_lens: seq -> exact constant length
        eq_len_groups: seq -> set of seqs proven equal in length
        plus_len_seqs: local list initialized by single `for _ in range(n + C): s.append(...)` -> (n_var, C)
    """
    ro_seqs: Set[str] = set(active_ptr_lens.keys()) | set(static_tuples.keys())
    mutated_vars: Set[str] = set()
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    for st in ast.walk(body_mod):
        if isinstance(st, ast.Call) and isinstance(st.func, ast.Attribute):
            if st.func.attr in ("append", "clear") and isinstance(st.func.value, ast.Name):
                mutated_vars.add(st.func.value.id)
        elif isinstance(st, ast.Subscript) and isinstance(st.ctx, ast.Store):
            if isinstance(st.value, ast.Name):
                # Subscript assignment doesn't change list length, only content
                pass

    for name, py_t, _, elem_t in args:
        if (py_t == "str" or elem_t is not None) and name not in mutated_vars:
            ro_seqs.add(name)

    reassigned_vars: Set[str] = set()
    assign_counts: Dict[str, int] = {}
    for st in ast.walk(body_mod):
        if isinstance(st, ast.Assign):
            for t in st.targets:
                if isinstance(t, ast.Name):
                    assign_counts[t.id] = assign_counts.get(t.id, 0) + 1
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
            assign_counts[st.target.id] = assign_counts.get(st.target.id, 0) + 1
        elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
            reassigned_vars.add(st.target.id)
        elif isinstance(st, ast.For) and isinstance(st.target, ast.Name):
            reassigned_vars.add(st.target.id)
    for k, cnt in assign_counts.items():
        if cnt > 1:
            reassigned_vars.add(k)

    # Detect local lists created empty and filled once in a prologue range loop (`for j in range(n + 1): prev.append(...)`)
    init_loop_lists: Dict[str, Tuple[str, int, ast.For]] = {}
    appends_by_var: Dict[str, List[ast.stmt]] = {}
    for st in ast.walk(body_mod):
        if (
            isinstance(st, ast.Expr)
            and isinstance(st.value, ast.Call)
            and isinstance(st.value.func, ast.Attribute)
            and st.value.func.attr == "append"
            and isinstance(st.value.func.value, ast.Name)
        ):
            appends_by_var.setdefault(st.value.func.value.id, []).append(st)

    for st in func_def.body:
        if (
            isinstance(st, ast.For)
            and isinstance(st.iter, ast.Call)
            and isinstance(st.iter.func, ast.Name)
            and st.iter.func.id == "range"
            and len(st.iter.args) == 1
        ):
            rarg = st.iter.args[0]  # type: ignore[union-attr]
            base_v: Optional[str] = None
            off_c = 0
            if isinstance(rarg, ast.Name) and rarg.id not in reassigned_vars:
                base_v, off_c = rarg.id, 0
            elif isinstance(rarg, ast.BinOp) and isinstance(rarg.op, ast.Add):
                c_r = _is_exact_int_const(rarg.right)
                if isinstance(rarg.left, ast.Name) and rarg.left.id not in reassigned_vars and c_r is not None:
                    base_v, off_c = rarg.left.id, c_r
            if base_v is not None and not st.orelse:
                for sub in st.body:
                    if (
                        isinstance(sub, ast.Expr)
                        and isinstance(sub.value, ast.Call)
                        and isinstance(sub.value.func, ast.Attribute)
                        and sub.value.func.attr == "append"
                        and isinstance(sub.value.func.value, ast.Name)
                    ):
                        lv = sub.value.func.value.id
                        if len(appends_by_var.get(lv, [])) == 1 and lv not in reassigned_vars:
                            # Ensure empty init before loop and no clear()
                            has_clear = any(
                                isinstance(x, ast.Call)
                                and isinstance(x.func, ast.Attribute)
                                and x.func.attr == "clear"
                                and isinstance(x.func.value, ast.Name)
                                and x.func.value.id == lv
                                for x in ast.walk(body_mod)
                            )
                            if not has_clear:
                                init_loop_lists[lv] = (base_v, off_c, st)

    fixed_seq_lens: Dict[str, int] = {k: tup[1] for k, tup in static_tuples.items()}
    seq_len_vars: Dict[str, Set[str]] = {}
    eq_len_groups: Dict[str, Set[str]] = {s: {s} for s in ro_seqs}

    def _merge_eq(s1: str, s2: str) -> None:
        g = eq_len_groups.setdefault(s1, {s1}) | eq_len_groups.setdefault(s2, {s2})
        for s in g:
            eq_len_groups[s] = g

    def _always_exits(stmts: List[ast.stmt]) -> bool:
        return bool(stmts) and isinstance(stmts[-1], (ast.Return, ast.Raise))

    def _extract_len_ref(e: ast.expr) -> Optional[str]:
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == "len" and len(e.args) == 1:
            if isinstance(e.args[0], ast.Name) and e.args[0].id in ro_seqs:
                return e.args[0].id
        if isinstance(e, ast.Name) and e.id in seq_len_vars and seq_len_vars[e.id]:
            return next(iter(seq_len_vars[e.id]))
        return None

    for st in func_def.body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            v = st.targets[0].id
            if v not in reassigned_vars and isinstance(st.value, ast.Call) and isinstance(st.value.func, ast.Name) and st.value.func.id == "len":
                if len(st.value.args) == 1 and isinstance(st.value.args[0], ast.Name) and st.value.args[0].id in ro_seqs:
                    seq_len_vars.setdefault(v, set()).add(st.value.args[0].id)
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            v = st.target.id
            if v not in reassigned_vars and isinstance(st.value, ast.Call) and isinstance(st.value.func, ast.Name) and st.value.func.id == "len":
                if len(st.value.args) == 1 and isinstance(st.value.args[0], ast.Name) and st.value.args[0].id in ro_seqs:
                    seq_len_vars.setdefault(v, set()).add(st.value.args[0].id)
        elif isinstance(st, ast.If) and _always_exits(st.body) and not st.orelse:
            # Top-level guard `if len(ys) != n or ...: return ...`
            clauses = st.test.values if (isinstance(st.test, ast.BoolOp) and isinstance(st.test.op, ast.Or)) else [st.test]
            for cl in clauses:
                if isinstance(cl, ast.Compare) and len(cl.ops) == 1 and isinstance(cl.ops[0], ast.NotEq):
                    s1 = _extract_len_ref(cl.left)
                    s2 = _extract_len_ref(cl.comparators[0])
                    if s1 is not None and s2 is not None:
                        _merge_eq(s1, s2)
                    c1 = _is_exact_int_const(cl.left)
                    c2 = _is_exact_int_const(cl.comparators[0])
                    if s1 is not None and c2 is not None and c2 >= 0:
                        fixed_seq_lens[s1] = c2
                    elif s2 is not None and c1 is not None and c1 >= 0:
                        fixed_seq_lens[s2] = c1
        elif isinstance(st, (ast.For, ast.While)):
            # Stop collecting top-level prologue invariants at first loop
            break

    # Propagate eq_len_groups into seq_len_vars
    for lv, seqs in list(seq_len_vars.items()):
        expanded = set(seqs)
        for s in list(seqs):
            expanded |= eq_len_groups.get(s, {s})
        seq_len_vars[lv] = expanded

    plus_len_seqs: Dict[str, Tuple[str, int]] = {}
    for lv, (bv, off_c, _) in init_loop_lists.items():
        plus_len_seqs[lv] = (bv, off_c)

    return ro_seqs, seq_len_vars, fixed_seq_lens, eq_len_groups, plus_len_seqs


def collect_pystr_params_and_lists(
    all_nodes: List[ast.FunctionDef],
    parse_type_annotation,
    return_origins: Dict[str, object],
    borrowed_list_is_read_only,
) -> Tuple[Dict[str, Set[int]], Dict[str, Set[int]]]:
    """
    Identify:
    - func_pystr_params: {fn_name: {arg_idx}} passed/used as zero-copy _PyStr
    - func_pystr_list_params: {fn_name: {arg_idx}} read-only list[str] lowered to List[_PyStr]
    """
    func_map = {fn.name: fn for fn in all_nodes}
    func_pystr_params: Dict[str, Set[int]] = {}
    for fn in all_nodes:
        ps: Set[int] = set()
        for idx, arg in enumerate(fn.args.args):
            if arg.annotation:
                _, m_t, _ = parse_type_annotation(arg.annotation)
                if m_t == "String" and any(
                    isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == arg.arg
                    for n in ast.walk(fn)
                ):
                    ps.add(idx)
        func_pystr_params[fn.name] = ps

    # Fixed-point propagate _PyStr params to callers that pass their own str param into _PyStr callee slots
    for _ in range(len(all_nodes) + 1):
        changed = False
        for fn in all_nodes:
            arg_idx_by_name = {a.arg: i for i, a in enumerate(fn.args.args)}
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in func_pystr_params:
                    callee_ps = func_pystr_params[node.func.id]
                    for c_i, c_arg in enumerate(node.args):
                        if c_i in callee_ps and isinstance(c_arg, ast.Name) and c_arg.id in arg_idx_by_name:
                            p_i = arg_idx_by_name[c_arg.id]
                            arg_ann = fn.args.args[p_i].annotation
                            if arg_ann and parse_type_annotation(arg_ann)[1] == "String":
                                if p_i not in func_pystr_params[fn.name]:
                                    func_pystr_params[fn.name].add(p_i)
                                    changed = True
        if not changed:
            break

    # Identify read-only list[str] parameters whose items only feed _PyStr uses (len, subscript, _PyStr callees)
    func_pystr_list_params: Dict[str, Set[int]] = {fn.name: set() for fn in all_nodes}
    for fn in all_nodes:
        body_mod = ast.Module(body=fn.body, type_ignores=[])
        plan = return_origins.get(fn.name)
        ret_set = getattr(plan, "returned", set()) if plan is not None else set()
        for arg_idx, arg in enumerate(fn.args.args):
            if not arg.annotation:
                continue
            py_t, _, elem_t = parse_type_annotation(arg.annotation)
            if py_t != "list[str]" or elem_t != "str":
                continue
            if arg_idx in ret_set or not borrowed_list_is_read_only(fn, arg.arg):
                continue

            # Track local vars holding an element from arg.arg: `cand = candidates[i]`
            item_vars: Set[str] = set()
            ok = True
            for node in ast.walk(body_mod):
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                    if isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name) and node.value.value.id == arg.arg:
                        item_vars.add(node.target.id)
                elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    if isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name) and node.value.value.id == arg.arg:
                        item_vars.add(node.targets[0].id)
                elif isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                    if isinstance(node.iter, ast.Name) and node.iter.id == arg.arg:
                        item_vars.add(node.target.id)

            if not item_vars:
                # Could still be subscripted directly without assigning to a local
                continue

            # Verify every use of item_vars is safe as _PyStr (passed to _PyStr param, len(), or subscript)
            parent_map: Dict[int, ast.AST] = {}
            for p in ast.walk(body_mod):
                for c in ast.iter_child_nodes(p):
                    parent_map[id(c)] = p

            for node in ast.walk(body_mod):
                if isinstance(node, ast.Name) and node.id in item_vars:
                    if isinstance(node.ctx, ast.Store):
                        # Only allowed at defining assignment from candidates[...] or for target
                        continue
                    p = parent_map.get(id(node))
                    if isinstance(p, ast.Subscript) and p.value is node:
                        continue
                    if isinstance(p, ast.Call) and isinstance(p.func, ast.Name):
                        if p.func.id == "len" and len(p.args) == 1 and p.args[0] is node:
                            continue
                        if p.func.id in func_pystr_params:
                            cal_ps = func_pystr_params[p.func.id]
                            if all(i in cal_ps for i, a in enumerate(p.args) if a is node):
                                continue
                    ok = False
                    break
            if ok:
                func_pystr_list_params[fn.name].add(arg_idx)

    return func_pystr_params, func_pystr_list_params


def collect_assigned_names(stmt: ast.AST) -> Set[str]:
    """Collect all variable names mutated/reassigned anywhere inside a statement subtree."""
    names: Set[str] = set()
    for node in ast.walk(stmt):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def decompose_affine_index(node: ast.expr) -> Optional[Tuple[Optional[str], int]]:
    """Decompose `C`, `v`, `v + C`, or `v - C` into `(base_var_or_none, constant_offset)`."""
    c = _is_exact_int_const(node)
    if c is not None:
        return (None, c)
    if isinstance(node, ast.Name):
        return (node.id, 0)
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Add):
            cr = _is_exact_int_const(node.right)
            if isinstance(node.left, ast.Name) and cr is not None:
                return (node.left.id, cr)
            cl = _is_exact_int_const(node.left)
            if isinstance(node.right, ast.Name) and cl is not None:
                return (node.right.id, cl)
        elif isinstance(node.op, ast.Sub):
            cr = _is_exact_int_const(node.right)
            if isinstance(node.left, ast.Name) and cr is not None:
                return (node.left.id, -cr)
    return None


def find_repeated_pystr_ord(
    expr: ast.expr, pystr_vars: Set[str]
) -> Optional[Tuple[str, ast.expr, str]]:
    """
    If `expr` is a pure boolean expression reading the same single-char `_PyStr[idx]`
    compared to single-char string literals >= 2 times, return `(seq_name, idx_ast, dump_key)`.
    """
    if not pystr_vars:
        return None
    parent_map: Dict[int, ast.AST] = {}
    for p in ast.walk(expr):
        for c in ast.iter_child_nodes(p):
            parent_map[id(c)] = p
    counts: Dict[Tuple[str, str], Tuple[int, ast.expr]] = {}
    for node in ast.walk(expr):
        if isinstance(node, ast.Call):
            if not (isinstance(node.func, ast.Name) and node.func.id in ("len", "ord")):
                return None
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in pystr_vars:
            if isinstance(node.slice, ast.Slice):
                return None
            parent = parent_map.get(id(node))
            if not isinstance(parent, ast.Compare):
                return None
            all_items = [parent.left] + list(parent.comparators)
            if not all(
                x is node
                or (isinstance(x, ast.Constant) and isinstance(x.value, str) and len(x.value) == 1)
                or (isinstance(x, ast.Subscript) and isinstance(x.value, ast.Name) and x.value.id in pystr_vars)
                for x in all_items
            ):
                return None
            key = (node.value.id, ast.dump(node.slice))
            cnt = counts.get(key, (0, node.slice))[0] + 1
            counts[key] = (cnt, node.slice)
    best: Optional[Tuple[int, str, ast.expr, str]] = None
    for (seq_name, dump_key), (cnt, idx_ast) in counts.items():
        if cnt >= 2 and (best is None or cnt > best[0]):
            best = (cnt, seq_name, idx_ast, dump_key)
    if best is None:
        return None
    # Soundness check: Python evaluates expr left-to-right with short-circuiting.
    # Hoisting s[idx] before `expr` is ONLY order-preserving if `expr` unconditionally
    # evaluates `best` before any other short-circuit guard can reject!
    cur: ast.AST = expr
    while True:
        if isinstance(cur, ast.UnaryOp):
            cur = cur.operand
        elif isinstance(cur, ast.BoolOp) and cur.values:
            cur = cur.values[0]
        elif isinstance(cur, ast.Compare):
            cur = cur.left
        else:
            break
    if (
        isinstance(cur, ast.Subscript)
        and isinstance(cur.value, ast.Name)
        and cur.value.id == best[1]
        and not isinstance(cur.slice, ast.Slice)
        and ast.dump(cur.slice) == best[3]
    ):
        return best[1], best[2], best[3]
    return None


def _eval_int_interval_with_cond_mins(
    node: ast.expr,
    intervals: Dict[str, Tuple[Optional[int], Optional[int]]],
    pure_int_vars: Set[str],
    var_min_val: Dict[str, int],
) -> Optional[Tuple[Optional[int], Optional[int]]]:
    if not var_min_val:
        return eval_int_interval(node, intervals, pure_int_vars)
    clamped = dict(intervals)
    for k, mv in var_min_val.items():
        if k in clamped:
            olo, ohi = clamped[k]
            clamped[k] = (max(olo, mv) if olo is not None else mv, ohi)
        elif k in pure_int_vars:
            clamped[k] = (mv, None)
    return eval_int_interval(node, clamped, pure_int_vars)


def analyze_fixed_dp_lists(func_def: ast.FunctionDef) -> Optional[Dict[str, Any]]:
    """
    Detect local fixed-size DP `list[int]` variables initialized via a single top-level
    `for idx in range(bound): lst.append(...)` loop and row-swapped via trailing
    `for k in range(bound): dst[k] = src[k]` inside an outer loop.
    Returns analysis metadata enabling capacity preallocation, O(1) swap, and safe
    bounded stack fast paths without altering semantics or overflow checks.
    """
    empty_decls: Dict[str, int] = {}
    for idx, st in enumerate(func_def.body):
        if (
            isinstance(st, ast.AnnAssign)
            and isinstance(st.target, ast.Name)
            and isinstance(st.value, ast.List)
            and len(st.value.elts) == 0
            and ast.unparse(st.annotation) in ("list[int]", "List[int]")
        ):
            empty_decls[st.target.id] = idx
    if len(empty_decls) < 1:
        return None

    # Disallow any return, call argument escape, aliasing, or mutation outside the init loop
    list_names = set(empty_decls.keys())
    init_loop_idx = -1
    init_bound_expr: Optional[ast.expr] = None
    init_bound_dump: str = ""
    init_iv: str = ""
    init_vals: Dict[str, ast.expr] = {}

    for idx, st in enumerate(func_def.body):
        if (
            isinstance(st, ast.For)
            and isinstance(st.target, ast.Name)
            and not st.orelse
            and isinstance(st.iter, ast.Call)
            and isinstance(st.iter.func, ast.Name)
            and st.iter.func.id == "range"
            and len(st.iter.args) == 1
            and st.body
            and all(
                isinstance(b, ast.Expr)
                and isinstance(b.value, ast.Call)
                and isinstance(b.value.func, ast.Attribute)
                and b.value.func.attr == "append"
                and isinstance(b.value.func.value, ast.Name)
                and b.value.func.value.id in list_names
                and len(b.value.args) == 1
                for b in st.body
            )
        ):
            appended = [b.value.func.value.id for b in st.body]  # type: ignore[union-attr]
            if len(appended) == len(set(appended)) and set(appended) == list_names:
                init_loop_idx = idx
                init_bound_expr = st.iter.args[0]
                init_bound_dump = ast.dump(init_bound_expr)
                init_iv = st.target.id
                init_vals = {
                    b.value.func.value.id: b.value.args[0]  # type: ignore[union-attr]
                    for b in st.body
                }
                break

    if init_loop_idx < 0 or init_bound_expr is None:
        return None
    if any(decl_i >= init_loop_idx for decl_i in empty_decls.values()):
        return None

    # Ensure declarations and init are clean and vars never escape or resize outside init_loop
    bound_names = {
        n.id for n in ast.walk(init_bound_expr) if isinstance(n, ast.Name)
    }
    post_mod = ast.Module(body=func_def.body[init_loop_idx + 1 :], type_ignores=[])
    for n in ast.walk(post_mod):
        if isinstance(n, (ast.Assign, ast.AugAssign)) and isinstance(
            getattr(n, "target", getattr(n, "targets", [None])[0]), ast.Name
        ):
            tname = n.target.id if isinstance(n, ast.AugAssign) else n.targets[0].id  # type: ignore[attr-defined]
            if tname in list_names or tname in bound_names:
                return None
        elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in list_names:
            return None
        elif isinstance(n, ast.Call):
            for a in n.args:
                if isinstance(a, ast.Name) and a.id in list_names:
                    return None
        elif isinstance(n, ast.Return) and isinstance(n.value, ast.Name) and n.value.id in list_names:
            return None

    # Verify list vars are not touched before init_loop_idx other than their empty decl
    for idx in range(init_loop_idx):
        if idx in empty_decls.values():
            continue
        for n in ast.walk(func_def.body[idx]):
            if isinstance(n, ast.Name) and n.id in list_names:
                return None

    # Detect trailing row-copy loop `for k in range(bound): dst[k] = src[k]` where src is
    # unconditionally overwritten row-by-row from 0..bound-1 before any next-row read
    swap_loops: Dict[int, Tuple[str, str]] = {}
    outer_row_loop_idx = -1
    outer_row_bound: Optional[ast.expr] = None
    for idx in range(init_loop_idx + 1, len(func_def.body)):
        st = func_def.body[idx]
        if (
            isinstance(st, ast.For)
            and isinstance(st.target, ast.Name)
            and not st.orelse
            and isinstance(st.iter, ast.Call)
            and isinstance(st.iter.func, ast.Name)
            and st.iter.func.id == "range"
            and len(st.iter.args) == 2
            and _is_exact_int_const(st.iter.args[0]) == 1
            and len(st.body) >= 2
        ):
            last_st = st.body[-1]
            if (
                isinstance(last_st, ast.For)
                and isinstance(last_st.target, ast.Name)
                and not last_st.orelse
                and isinstance(last_st.iter, ast.Call)
                and isinstance(last_st.iter.func, ast.Name)
                and last_st.iter.func.id == "range"
                and len(last_st.iter.args) == 1
                and ast.dump(last_st.iter.args[0]) == init_bound_dump
                and len(last_st.body) == 1
                and isinstance(last_st.body[0], ast.Assign)
                and len(last_st.body[0].targets) == 1
            ):
                assign = last_st.body[0]
                lhs, rhs = assign.targets[0], assign.value
                kv = last_st.target.id
                if (
                    isinstance(lhs, ast.Subscript)
                    and isinstance(lhs.value, ast.Name)
                    and isinstance(lhs.slice, ast.Name)
                    and lhs.slice.id == kv
                    and isinstance(rhs, ast.Subscript)
                    and isinstance(rhs.value, ast.Name)
                    and isinstance(rhs.slice, ast.Name)
                    and rhs.slice.id == kv
                    and lhs.value.id in list_names
                    and rhs.value.id in list_names
                    and lhs.value.id != rhs.value.id
                ):
                    dst_v, src_v = lhs.value.id, rhs.value.id
                    # Verify src_v[0] is written before any read of src_v and inner loop assigns src_v[j]
                    s0 = st.body[0]
                    src_0_written = (
                        isinstance(s0, ast.Assign)
                        and len(s0.targets) == 1
                        and isinstance(s0.targets[0], ast.Subscript)
                        and isinstance(s0.targets[0].value, ast.Name)
                        and s0.targets[0].value.id == src_v
                        and _is_exact_int_const(s0.targets[0].slice) == 0
                    )
                    dst_mutated = any(
                        isinstance(b, (ast.Assign, ast.AugAssign))
                        and any(
                            isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name) and sub.value.id == dst_v
                            for sub in ast.walk(b if isinstance(b, ast.AugAssign) else b.targets[0])
                        )
                        for b in st.body[:-1]
                    )
                    if src_0_written and not dst_mutated:
                        swap_loops[id(last_st)] = (dst_v, src_v)
                        outer_row_loop_idx = idx
                        outer_row_bound = st.iter.args[1]

    # Check eligibility for StaticTuple[Int, 128] stack fast path when tail of func matches bounded DP
    stack_safe = False
    if (
        len(empty_decls) == 2
        and len(swap_loops) == 1
        and outer_row_loop_idx == init_loop_idx + 1
        and outer_row_bound is not None
        and min(empty_decls.values()) == init_loop_idx - 2
    ):
        init_ok = all(
            (isinstance(v, ast.Name) and v.id == init_iv)
            or (_is_exact_int_const(v) is not None and 0 <= _is_exact_int_const(v) <= 16)
            for v in init_vals.values()
        )
        # Ensure all arithmetic/assignments inside DP only add small bounded non-negative values
        if init_ok:
            stack_safe = True
            row_st = func_def.body[outer_row_loop_idx]
            small_cost_vars: Set[str] = set()
            for sub in ast.walk(row_st):
                if isinstance(sub, (ast.AnnAssign, ast.Assign)):
                    tgt = sub.target if isinstance(sub, ast.AnnAssign) else sub.targets[0]
                    if isinstance(tgt, ast.Name) and sub.value is not None:
                        c = _is_exact_int_const(sub.value)
                        if c is not None and 0 <= c <= 16:
                            small_cost_vars.add(tgt.id)
            for sub in ast.walk(row_st):
                if isinstance(sub, ast.AugAssign):
                    stack_safe = False
                    break
                if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Add):
                    r = sub.right
                    rc = _is_exact_int_const(r)
                    if not (
                        (rc is not None and 0 <= rc <= 16)
                        or (isinstance(r, ast.Name) and r.id in small_cost_vars)
                    ):
                        stack_safe = False
                        break

    return {
        "list_vars": list_names,
        "decl_indices": set(empty_decls.values()),
        "init_loop_idx": init_loop_idx,
        "bound_expr": init_bound_expr,
        "swap_loops": swap_loops,
        "stack_safe": stack_safe,
        "outer_row_loop_idx": outer_row_loop_idx,
        "outer_row_bound": outer_row_bound,
    }


def analyze_ptr_simd_loop(
    for_node: ast.For,
    ptr_float_vars: Set[str],
    scalar_float_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Recognize pure elementwise Float64 reduction (`acc += expr`) or extrema (`argmin`/`argmax`)
    `for idx in range([start,] stop):` loops inside pointer-qualified functions for
    4-wide `SIMD[DType.float64, 4]` codegen while preserving exact exception/bounds/order parity.
    """
    if (
        not ptr_float_vars
        or for_node.orelse
        or not isinstance(for_node.target, ast.Name)
        or not isinstance(for_node.iter, ast.Call)
        or not isinstance(for_node.iter.func, ast.Name)
        or for_node.iter.func.id != "range"
        or len(for_node.iter.args) not in (1, 2)
        or not for_node.body
    ):
        return None

    ivar = for_node.target.id
    start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
    stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]

    buf_offsets: Dict[str, Tuple[int, int]] = {}
    loop_floats: Set[str] = set(scalar_float_vars)
    sqrt_checks: List[ast.expr] = []
    clamped_nonneg: Set[str] = set()
    clamped_unit: Set[str] = set()

    def _parse_ptr_sub(n: ast.Subscript) -> Optional[Tuple[str, int]]:
        if not isinstance(n.value, ast.Name) or n.value.id not in ptr_float_vars or isinstance(n.slice, ast.Slice):
            return None
        bname = n.value.id
        sl = n.slice
        off: Optional[int] = None
        if isinstance(sl, ast.Name) and sl.id == ivar:
            off = 0
        elif isinstance(sl, ast.BinOp) and isinstance(sl.left, ast.Name) and sl.left.id == ivar:
            c = _is_exact_int_const(sl.right)
            if c is not None:
                if isinstance(sl.op, ast.Add):
                    off = c
                elif isinstance(sl.op, ast.Sub):
                    off = -c
        if off is None or abs(off) > 16:
            return None
        lo, hi = buf_offsets.get(bname, (off, off))
        buf_offsets[bname] = (min(lo, off), max(hi, off))
        return bname, off

    def _is_safe_float_expr(e: ast.expr) -> bool:
        if isinstance(e, ast.Constant) and isinstance(e.value, (int, float)) and not isinstance(e.value, bool):
            return True
        if isinstance(e, ast.Name):
            return e.id in loop_floats
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd)):
            return _is_safe_float_expr(e.operand)
        if isinstance(e, ast.BinOp):
            if isinstance(e.op, (ast.Add, ast.Sub, ast.Mult)):
                return _is_safe_float_expr(e.left) and _is_safe_float_expr(e.right)
            if isinstance(e.op, ast.Div):
                # Allow division strictly by non-zero finite constant
                if (
                    isinstance(e.right, ast.Constant)
                    and isinstance(e.right.value, (int, float))
                    and not isinstance(e.right.value, bool)
                    and float(e.right.value) != 0.0
                ):
                    return _is_safe_float_expr(e.left)
                return False
            return False
        if isinstance(e, ast.Subscript):
            return _parse_ptr_sub(e) is not None
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and isinstance(e.func.value, ast.Name) and e.func.value.id == "math":
            if e.func.attr in ("sin", "cos", "fabs") and len(e.args) == 1:
                return _is_safe_float_expr(e.args[0])
            if e.func.attr == "atan2" and len(e.args) == 2:
                return _is_safe_float_expr(e.args[0]) and _is_safe_float_expr(e.args[1])
            if e.func.attr == "sqrt" and len(e.args) == 1:
                if not _is_safe_float_expr(e.args[0]):
                    return False
                arg0 = e.args[0]
                is_clamped = (
                    isinstance(arg0, ast.Name) and arg0.id in clamped_nonneg
                ) or (
                    isinstance(arg0, ast.BinOp)
                    and isinstance(arg0.op, ast.Sub)
                    and isinstance(arg0.left, ast.Constant)
                    and arg0.left.value == 1.0
                    and isinstance(arg0.right, ast.Name)
                    and arg0.right.id in clamped_unit
                )
                if not is_clamped:
                    sqrt_checks.append(arg0)
                return True
        return False

    def _is_simple_clamp_if(if_st: ast.If) -> Optional[Tuple[str, List[Tuple[str, ast.expr, ast.expr]]]]:
        branches: List[Tuple[str, ast.expr, ast.expr]] = []
        cur: Optional[ast.If] = if_st
        target_v: Optional[str] = None
        while cur is not None:
            if (
                len(cur.body) != 1
                or not isinstance(cur.test, ast.Compare)
                or len(cur.test.ops) != 1
                or not isinstance(cur.test.left, ast.Name)
            ):
                return None
            vn = cur.test.left.id
            if target_v is None:
                target_v = vn
            elif target_v != vn:
                return None
            if vn not in loop_floats:
                return None
            op = cur.test.ops[0]
            op_map = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}
            if type(op) not in op_map:
                return None
            rhs_t = cur.test.comparators[0]
            ass = cur.body[0]
            if not (
                isinstance(ass, ast.Assign)
                and len(ass.targets) == 1
                and isinstance(ass.targets[0], ast.Name)
                and ass.targets[0].id == vn
                and _is_safe_float_expr(rhs_t)
                and _is_safe_float_expr(ass.value)
            ):
                return None
            branches.append((op_map[type(op)], rhs_t, ass.value))
            if not cur.orelse:
                cur = None
            elif len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If):
                cur = cur.orelse[0]
            else:
                return None
        if target_v is None:
            return None
        return target_v, branches

    # Validate body[:-1]
    body = for_node.body
    if len(body) < 1:
        return None
    for st in body[:-1]:
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            if ast.unparse(st.annotation) != "float" or st.target.id == ivar or not _is_safe_float_expr(st.value):
                return None
            loop_floats.add(st.target.id)
        elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            tn = st.targets[0].id
            if tn == ivar or not _is_safe_float_expr(st.value):
                return None
            loop_floats.add(tn)
        elif isinstance(st, ast.If):
            clamp = _is_simple_clamp_if(st)
            if clamp is None:
                return None
            cv, cbr = clamp
            # Track `[0.0, 1.0]` clamp for sqrt domain elision
            has_ge_zero = any(op in ("<", "<=") and isinstance(r, ast.Constant) and float(r.value) >= 0.0 and isinstance(val, ast.Constant) and float(val.value) >= 0.0 for op, r, val in cbr)
            has_le_one = any(op in (">", ">=") and isinstance(r, ast.Constant) and float(r.value) <= 1.0 and isinstance(val, ast.Constant) and float(val.value) <= 1.0 for op, r, val in cbr)
            if has_ge_zero:
                clamped_nonneg.add(cv)
            if has_ge_zero and has_le_one:
                clamped_unit.add(cv)
        else:
            return None

    last = body[-1]
    # Check Pattern 1: `acc += term` OR `acc = acc + term` / `acc = acc - term` / `acc = term + acc`
    sum_match = None
    if (
        isinstance(last, ast.AugAssign)
        and isinstance(last.target, ast.Name)
        and isinstance(last.op, (ast.Add, ast.Sub))
        and last.target.id in scalar_float_vars
        and _is_safe_float_expr(last.value)
    ):
        sum_match = (last.target.id, "+" if isinstance(last.op, ast.Add) else "-", last.value)
    elif (
        isinstance(last, ast.Assign)
        and len(last.targets) == 1
        and isinstance(last.targets[0], ast.Name)
        and last.targets[0].id in scalar_float_vars
        and isinstance(last.value, ast.BinOp)
        and isinstance(last.value.op, (ast.Add, ast.Sub))
    ):
        acc_cand = last.targets[0].id
        if isinstance(last.value.left, ast.Name) and last.value.left.id == acc_cand and _is_safe_float_expr(last.value.right):
            sum_match = (acc_cand, "+" if isinstance(last.value.op, ast.Add) else "-", last.value.right)
        elif (
            isinstance(last.value.op, ast.Add)
            and isinstance(last.value.right, ast.Name)
            and last.value.right.id == acc_cand
            and _is_safe_float_expr(last.value.left)
        ):
            sum_match = (acc_cand, "+", last.value.left)

    if sum_match is not None:
        acc_var, op_str, term_node = sum_match
        # Ensure acc_var was not referenced anywhere in body[:-1] or inside term_node
        for st in body[:-1]:
            if any(isinstance(n, ast.Name) and n.id == acc_var for n in ast.walk(st)):
                return None
        if any(isinstance(n, ast.Name) and n.id == acc_var for n in ast.walk(term_node)):
            return None
        if not buf_offsets:
            return None
        return {
            "kind": "sum",
            "ivar": ivar,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "buf_offsets": buf_offsets,
            "acc_var": acc_var,
            "op": op_str,
            "term_expr": term_node,
            "sqrt_checks": sqrt_checks,
            "loop_floats": loop_floats,
        }

    # Check Pattern 2: `if cand < best_v: best_v = cand; best_idx = ivar` (or `>`)
    if (
        isinstance(last, ast.If)
        and not last.orelse
        and isinstance(last.test, ast.Compare)
        and len(last.test.ops) == 1
        and isinstance(last.test.ops[0], (ast.Lt, ast.Gt))
        and isinstance(last.test.left, ast.Name)
        and isinstance(last.test.comparators[0], ast.Name)
        and len(last.body) == 2
        and isinstance(last.body[0], ast.Assign)
        and isinstance(last.body[1], ast.Assign)
        and len(last.body[0].targets) == 1
        and len(last.body[1].targets) == 1
        and isinstance(last.body[0].targets[0], ast.Name)
        and isinstance(last.body[1].targets[0], ast.Name)
        and isinstance(last.body[0].value, ast.Name)
        and isinstance(last.body[1].value, ast.Name)
    ):
        cand_var = last.test.left.id
        best_var = last.test.comparators[0].id
        if (
            cand_var in loop_floats
            and best_var in scalar_float_vars
            and last.body[0].targets[0].id == best_var
            and last.body[0].value.id == cand_var
            and last.body[1].value.id == ivar
            and buf_offsets
        ):
            best_idx_var = last.body[1].targets[0].id
            for st in body[:-1]:
                if any(isinstance(n, ast.Name) and n.id in (best_var, best_idx_var) for n in ast.walk(st)):
                    return None
            return {
                "kind": "argmin" if isinstance(last.test.ops[0], ast.Lt) else "argmax",
                "ivar": ivar,
                "start_expr": start_expr,
                "stop_expr": stop_expr,
                "buf_offsets": buf_offsets,
                "cand_var": cand_var,
                "best_var": best_var,
                "best_idx_var": best_idx_var,
                "sqrt_checks": sqrt_checks,
                "loop_floats": loop_floats,
            }
    return None
