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
from typing import Dict, List, Optional, Set, Tuple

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

        for st in ast.walk(body_mod):
            if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                if st.value is not None:
                    _record(st.target.id, _eval_int_interval_raw(st.value, intervals, pure_int_vars))
            elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                _record(st.targets[0].id, _eval_int_interval_raw(st.value, intervals, pure_int_vars))
            elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                v = st.target.id
                if v in pure_int_vars:
                    fake_bin = ast.BinOp(
                        left=ast.Name(id=v, ctx=ast.Load()), op=st.op, right=st.value
                    )
                    _record(v, _eval_int_interval_raw(fake_bin, intervals, pure_int_vars))
            elif isinstance(st, ast.For) and isinstance(st.target, ast.Name):
                if isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                    rargs = st.iter.args
                    if len(rargs) == 1:
                        lo_r = 0
                        stop_iv = _eval_int_interval_raw(rargs[0], intervals, pure_int_vars)
                        hi_r = (stop_iv[1] - 1) if (stop_iv is not None and stop_iv is not _UNINIT and stop_iv[1] is not None) else None
                        _record(st.target.id, (lo_r, hi_r))
                    elif len(rargs) == 2:
                        s_iv = _eval_int_interval_raw(rargs[0], intervals, pure_int_vars)
                        e_iv = _eval_int_interval_raw(rargs[1], intervals, pure_int_vars)
                        lo_r = s_iv[0] if (s_iv is not None and s_iv is not _UNINIT) else None
                        hi_r = (e_iv[1] - 1) if (e_iv is not None and e_iv is not _UNINIT and e_iv[1] is not None) else None
                        _record(st.target.id, (lo_r, hi_r))
                    else:
                        _record(st.target.id, (None, None))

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
