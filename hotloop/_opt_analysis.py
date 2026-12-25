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
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Set, Tuple

_INT62_MAX = 1 << 62
_INT62_MIN = -(1 << 62)
_MAX_MEM_LEN = 1 << 46
_AST_NODE_CLS = ast.AST


def _build_ast_walk_tables() -> Tuple[FrozenSet[type], FrozenSet[type]]:
    concrete: Set[type] = set()
    zero_field: Set[type] = set()
    stack = [ast.AST]
    while stack:
        cls = stack.pop()
        for sub in cls.__subclasses__():
            if sub not in concrete:
                concrete.add(sub)
                if not getattr(sub, "_fields", ()):
                    zero_field.add(sub)
                stack.append(sub)
    return frozenset(concrete), frozenset(zero_field)


_CONCRETE_AST_TYPES, _ZERO_FIELD_AST_TYPES = _build_ast_walk_tables()
_AST_CONST_TYPE = ast.Constant
_AST_CONST_PRIMS = frozenset((int, float, str, bool, bytes, type(None), type(...)))


def fast_iter_children(node: ast.AST) -> List[ast.AST]:
    """Return direct child AST nodes of `node`, matching `ast.iter_child_nodes(node)`."""
    t = type(node)
    if t in _ZERO_FIELD_AST_TYPES or (t is _AST_CONST_TYPE and type(node.value) in _AST_CONST_PRIMS):  # type: ignore[attr-defined]
        return []
    out: List[ast.AST] = []
    append = out.append
    d = node.__dict__
    ast_cls = _AST_NODE_CLS
    concrete = _CONCRETE_AST_TYPES
    for f in node._fields:
        val = d.get(f)
        if val is None:
            continue
        vt = type(val)
        if vt in concrete:
            append(val)
        elif vt is list:
            for item in val:
                it = type(item)
                if it in concrete or isinstance(item, ast_cls):
                    append(item)
        elif vt not in _AST_CONST_PRIMS and isinstance(val, ast_cls):
            append(val)
    return out


_PRIMITIVE_AST_FIELDS = frozenset(("id", "attr", "arg", "name", "asname", "module", "kind", "is_async", "level", "simple", "conversion"))


def fast_walk(node: ast.AST) -> List[ast.AST]:
    """Iterative non-generator AST traversal matching `ast.walk` BFS node order."""
    nt = type(node)
    if nt in _ZERO_FIELD_AST_TYPES or (nt is _AST_CONST_TYPE and type(node.value) in _AST_CONST_PRIMS):  # type: ignore[attr-defined]
        return [node]
    q: List[ast.AST] = [node]
    i = 0
    n = 1
    ast_cls = _AST_NODE_CLS
    concrete = _CONCRETE_AST_TYPES
    zero_t = _ZERO_FIELD_AST_TYPES
    const_t = _AST_CONST_TYPE
    const_prims = _AST_CONST_PRIMS
    skip_f = _PRIMITIVE_AST_FIELDS
    append = q.append
    while i < n:
        cur = q[i]
        i += 1
        ct = type(cur)
        if ct in zero_t or (ct is const_t and type(cur.value) in const_prims):  # type: ignore[attr-defined]
            continue
        d = cur.__dict__
        for f in cur._fields:
            if f in skip_f:
                continue
            val = d.get(f)
            if val is None:
                continue
            vt = type(val)
            if vt in concrete:
                append(val)
                n += 1
            elif vt is list:
                for item in val:
                    if type(item) in concrete or isinstance(item, ast_cls):
                        append(item)
                        n += 1
            elif vt not in const_prims and isinstance(val, ast_cls):
                append(val)
                n += 1
    return q


def fast_walk_with_parents(node: ast.AST) -> Tuple[List[ast.AST], Dict[int, ast.AST]]:
    """Single-pass iterative AST walk computing both node list and child->parent map."""
    nt = type(node)
    if nt in _ZERO_FIELD_AST_TYPES or (nt is _AST_CONST_TYPE and type(node.value) in _AST_CONST_PRIMS):  # type: ignore[attr-defined]
        return [node], {}
    q: List[ast.AST] = [node]
    parent_map: Dict[int, ast.AST] = {}
    i = 0
    n = 1
    ast_cls = _AST_NODE_CLS
    concrete = _CONCRETE_AST_TYPES
    zero_t = _ZERO_FIELD_AST_TYPES
    const_t = _AST_CONST_TYPE
    const_prims = _AST_CONST_PRIMS
    skip_f = _PRIMITIVE_AST_FIELDS
    append = q.append
    while i < n:
        cur = q[i]
        i += 1
        ct = type(cur)
        if ct in zero_t or (ct is const_t and type(cur.value) in const_prims):  # type: ignore[attr-defined]
            continue
        d = cur.__dict__
        for f in cur._fields:
            if f in skip_f:
                continue
            val = d.get(f)
            if val is None:
                continue
            vt = type(val)
            if vt in concrete:
                parent_map[id(val)] = cur
                append(val)
                n += 1
            elif vt is list:
                for item in val:
                    if type(item) in concrete or isinstance(item, ast_cls):
                        parent_map[id(item)] = cur
                        append(item)
                        n += 1
            elif vt not in const_prims and isinstance(val, ast_cls):
                parent_map[id(val)] = cur
                append(val)
                n += 1
    return q, parent_map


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

    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    all_nodes, parent_map = fast_walk_with_parents(body_mod)

    for node in all_nodes:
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
                    for sub in fast_walk(t):
                        if isinstance(sub, ast.Name):
                            bad_vars.add(sub.id)
        elif isinstance(node, ast.AugAssign):
            for sub in fast_walk(node.target):
                if isinstance(sub, ast.Name):
                    bad_vars.add(sub.id)
        elif isinstance(node, ast.For):
            if isinstance(node.target, ast.Name):
                bad_vars.add(node.target.id)

    for node in all_nodes:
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


def static_tuple_int_range(lst: ast.List) -> Optional[Tuple[int, int]]:
    """If every element of `lst` is an exact integer constant, return `(min_val, max_val)`."""
    lo: Optional[int] = None
    hi: Optional[int] = None
    for elt in lst.elts:
        c = _is_exact_int_const(elt)
        if c is None:
            return None
        lo = c if lo is None else min(lo, c)
        hi = c if hi is None else max(hi, c)
    if lo is None or hi is None:
        return None
    return (lo, hi)


def is_pure_int_expr(
    node: ast.expr,
    pure_int_vars: Set[str],
    int_static_tuples: Optional[Set[str]] = None,
) -> bool:
    if _is_exact_int_const(node) is not None:
        return True
    if isinstance(node, ast.Name):
        return node.id in pure_int_vars
    if (
        int_static_tuples
        and isinstance(node, ast.Subscript)
        and not isinstance(node.slice, ast.Slice)
        and isinstance(node.value, ast.Name)
        and node.value.id in int_static_tuples
    ):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "len" and len(node.args) == 1:
            return True
        if node.func.id in ("min", "max") and len(node.args) >= 2:
            return all(is_pure_int_expr(a, pure_int_vars, int_static_tuples) for a in node.args)
        if node.func.id == "abs" and len(node.args) == 1:
            return is_pure_int_expr(node.args[0], pure_int_vars, int_static_tuples)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Invert)):
        return is_pure_int_expr(node.operand, pure_int_vars, int_static_tuples)
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult, ast.BitAnd, ast.BitOr, ast.BitXor, ast.Mod, ast.FloorDiv)
    ):
        return is_pure_int_expr(node.left, pure_int_vars, int_static_tuples) and is_pure_int_expr(
            node.right, pure_int_vars, int_static_tuples
        )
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
    if isinstance(node, ast.IfExp):
        biv = _eval_int_interval_raw(node.body, intervals, pure_int_vars)
        eiv = _eval_int_interval_raw(node.orelse, intervals, pure_int_vars)
        if biv is None or eiv is None:
            return None
        if biv is _UNINIT or eiv is _UNINIT:
            return _UNINIT
        blo, bhi = biv
        elo, ehi = eiv
        lo = None if (blo is None or elo is None) else min(blo, elo)
        hi = None if (bhi is None or ehi is None) else max(bhi, ehi)
        return (lo, hi)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "len" and len(node.args) == 1:
            return (0, _MAX_MEM_LEN)
        if node.func.id == "ord" and len(node.args) == 1 and not node.keywords:
            return (0, 0x10FFFF)
        if node.func.id == "int" and len(node.args) == 1 and not node.keywords:
            sub = _eval_int_interval_raw(node.args[0], intervals, pure_int_vars)
            if sub is not None:
                return sub
            if isinstance(node.args[0], ast.Constant) and type(node.args[0].value) is bool:
                v = int(node.args[0].value)
                return (v, v)
            return None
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
        if isinstance(node.op, ast.FloorDiv):
            if lb is not None and hb is not None and lb == hb and 0 < lb <= _INT62_MAX:
                lo = None if la is None else (la // lb)
                hi = None if ha is None else (ha // lb)
                return (lo, hi)
            return None
        if isinstance(node.op, ast.RShift):
            if lb is not None and hb is not None and lb == hb and 0 <= lb <= 62:
                lo = None if la is None else (la >> lb)
                hi = None if ha is None else (ha >> lb)
                return (lo, hi)
            return None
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
    for st in fast_walk(body_mod):
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
            ann = st.annotation
            if isinstance(ann, ast.Name) and ann.id == "int":
                if st.target.id not in blocked:
                    pure_int_vars.add(st.target.id)
            else:
                blocked.add(st.target.id)
        elif isinstance(st, ast.For):
            if isinstance(st.target, ast.Name):
                if isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                    if st.target.id not in blocked:
                        pure_int_vars.add(st.target.id)
                else:
                    blocked.add(st.target.id)
            else:
                for sub in fast_walk(st.target):
                    if isinstance(sub, ast.Name):
                        blocked.add(sub.id)

    int_st_names = {
        k
        for k, (et, _, lst) in static_tuples.items()
        if et == "Int" and isinstance(lst, ast.List) and all(_is_exact_int_const(e) is not None for e in lst.elts)
    } | {name for name, _, _, et in args if et == "int"}

    # Fixed point discovery of unannotated int assignments
    for _ in range(5):
        changed = False
        for st in fast_walk(body_mod):
            if isinstance(st, ast.Assign):
                if len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    v = st.targets[0].id
                    if v in blocked:
                        continue
                    if is_pure_int_expr(st.value, pure_int_vars, int_st_names):
                        if v not in pure_int_vars:
                            pure_int_vars.add(v)
                            changed = True
                    else:
                        pure_int_vars.discard(v)
                        blocked.add(v)
                        changed = True
                else:
                    for t in st.targets:
                        for sub in fast_walk(t):
                            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store) and sub.id not in blocked:
                                pure_int_vars.discard(sub.id)
                                blocked.add(sub.id)
                                changed = True
            elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                v = st.target.id
                if v in blocked:
                    continue
                if isinstance(st.op, ast.Div) or not is_pure_int_expr(st.value, pure_int_vars, int_st_names):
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
                elif isinstance(st, ast.Assign):
                    if len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                        _record(st.targets[0].id, _eval_int_interval_raw(st.value, cur_ivs, pure_int_vars))
                    else:
                        for vn in collect_assigned_names(st):
                            _record(vn, (None, None))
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
                elif isinstance(st, ast.For):
                    if isinstance(st.target, ast.Name):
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
                        else:
                            _record(st.target.id, (None, None))
                    else:
                        for sub in fast_walk(st.target):
                            if isinstance(sub, ast.Name):
                                _record(sub.id, (None, None))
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


def _extract_repeat_list_spec(node: ast.AST) -> Optional[Tuple[ast.expr, ast.expr]]:
    """Return `(elem_node, count_node)` if `node` is `[c] * cnt` or `cnt * [c]`."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        if isinstance(node.left, ast.List) and len(node.left.elts) == 1:
            return node.left.elts[0], node.right
        if isinstance(node.right, ast.List) and len(node.right.elts) == 1:
            return node.right.elts[0], node.left
    return None


def _is_non_escaping_subscript_only(
    func_def: ast.FunctionDef, vname: str, decl_stmt: ast.stmt
) -> bool:
    """Return True iff `vname` is only defined in `decl_stmt` and used solely via `len(v)` or non-slice `v[idx]`."""
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    body_nodes, parent_map = fast_walk_with_parents(body_mod)
    for n in body_nodes:
        if isinstance(n, ast.Name) and n.id == vname:
            par = parent_map.get(id(n))
            if par is decl_stmt and isinstance(n.ctx, ast.Store):
                continue
            if (
                isinstance(par, ast.Call)
                and isinstance(par.func, ast.Name)
                and par.func.id == "len"
                and not par.keywords
                and len(par.args) == 1
                and par.args[0] is n
            ):
                continue
            if isinstance(par, ast.Subscript) and par.value is n and not isinstance(par.slice, ast.Slice):
                sub_par = parent_map.get(id(par))
                if isinstance(par.ctx, ast.Load):
                    continue
                if isinstance(par.ctx, ast.Store) and isinstance(sub_par, (ast.Assign, ast.AugAssign)):
                    if isinstance(sub_par, ast.Assign) and len(sub_par.targets) == 1 and sub_par.targets[0] is par:
                        continue
                    if isinstance(sub_par, ast.AugAssign) and sub_par.target is par:
                        continue
            return False
    return True


def collect_fixed_stack_lists(
    func_def: ast.FunctionDef, param_names: Set[str]
) -> Dict[str, Tuple[str, ast.expr, ast.expr]]:
    """
    Identify up to 4 top-level non-escaping scalar `[const] * cnt` lists eligible for
    small-size (`<= 128`) stack promotion (`_fl_st_*` / `_fl_hp_*`).
    Returns `{var_name: (mojo_elem_type, elem_const_node, count_node)}`.
    """
    assign_counts: Dict[str, int] = {}
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    for st in fast_walk(body_mod):
        if isinstance(st, ast.Assign):
            for t in st.targets:
                if isinstance(t, ast.Name):
                    assign_counts[t.id] = assign_counts.get(t.id, 0) + 1
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            assign_counts[st.target.id] = assign_counts.get(st.target.id, 0) + 1
        elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
            assign_counts[st.target.id] = assign_counts.get(st.target.id, 0) + 2
        elif isinstance(st, ast.For):
            for sub in fast_walk(st.target):
                if isinstance(sub, ast.Name):
                    assign_counts[sub.id] = assign_counts.get(sub.id, 0) + 2

    out: Dict[str, Tuple[str, ast.expr, ast.expr]] = {}
    for st in func_def.body:
        if isinstance(st, (ast.For, ast.While)):
            break
        vname: Optional[str] = None
        rhs: Optional[ast.expr] = None
        ann_t: Optional[str] = None
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            vname = st.target.id
            rhs = st.value
            ann_str = ast.unparse(st.annotation).replace(" ", "")
            if ann_str in ("list[int]", "List[int]"):
                ann_t = "Int"
            elif ann_str in ("list[float]", "List[float]"):
                ann_t = "Float64"
            elif ann_str in ("list[bool]", "List[bool]"):
                ann_t = "Bool"
            else:
                continue
        elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            vname = st.targets[0].id
            rhs = st.value
        if vname is None or rhs is None or vname in param_names or assign_counts.get(vname, 0) != 1:
            continue
        spec = _extract_repeat_list_spec(rhs)
        if spec is None:
            continue
        elt_n, cnt_n = spec
        if any(isinstance(sub, ast.Name) and sub.id == vname for sub in fast_walk(cnt_n)):
            continue
        et: Optional[str] = None
        if isinstance(elt_n, ast.Constant):
            if type(elt_n.value) is bool:
                et = "Bool"
            elif type(elt_n.value) is int:
                et = "Int"
            elif type(elt_n.value) is float:
                et = "Float64"
        elif isinstance(elt_n, ast.UnaryOp) and isinstance(elt_n.op, ast.USub) and isinstance(elt_n.operand, ast.Constant):
            if type(elt_n.operand.value) is int:
                et = "Int"
            elif type(elt_n.operand.value) is float:
                et = "Float64"
        if et is None:
            continue
        if ann_t is not None and ann_t != et:
            if ann_t == "Float64" and et == "Int":
                et = "Float64"
            else:
                continue
        if not _is_non_escaping_subscript_only(func_def, vname, st):
            continue
        out[vname] = (et, elt_n, cnt_n)
        if len(out) >= 4:
            break
    return out


def _collect_linear_repeat_int_lists(func_def: ast.FunctionDef) -> Dict[str, int]:
    """Detect top-level non-escaping `[c0] * cnt` integer lists with `-1024 <= c0 <= 1024`."""
    assign_counts: Dict[str, int] = {}
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    for st in fast_walk(body_mod):
        if isinstance(st, ast.Assign):
            for t in st.targets:
                if isinstance(t, ast.Name):
                    assign_counts[t.id] = assign_counts.get(t.id, 0) + 1
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            assign_counts[st.target.id] = assign_counts.get(st.target.id, 0) + 1
        elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
            assign_counts[st.target.id] = assign_counts.get(st.target.id, 0) + 2
        elif isinstance(st, ast.For):
            for sub in fast_walk(st.target):
                if isinstance(sub, ast.Name):
                    assign_counts[sub.id] = assign_counts.get(sub.id, 0) + 2

    out: Dict[str, int] = {}
    for st in func_def.body:
        if isinstance(st, (ast.For, ast.While)):
            break
        vname: Optional[str] = None
        rhs: Optional[ast.expr] = None
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            ann_str = ast.unparse(st.annotation).replace(" ", "")
            if ann_str not in ("list[int]", "List[int]"):
                continue
            vname, rhs = st.target.id, st.value
        elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            vname, rhs = st.targets[0].id, st.value
        if vname is None or rhs is None or assign_counts.get(vname, 0) != 1:
            continue
        spec = _extract_repeat_list_spec(rhs)
        if spec is None:
            continue
        c0 = _is_exact_int_const(spec[0])
        if c0 is None or not (-1024 <= c0 <= 1024):
            continue
        if not _is_non_escaping_subscript_only(func_def, vname, st):
            continue
        out[vname] = c0
    return out


def prove_bounded_int_ops(
    func_def: ast.FunctionDef,
    args: List[Tuple[str, str, str, Optional[str]]],
    static_tuples: Dict[str, Tuple[str, int, ast.List]],
    param_bound: int = 1 << 40,
    list_elem_bounds: Optional[Dict[str, Tuple[int, int]]] = None,
    out_inbounds_slices: Optional[Set[Tuple[str, int, int]]] = None,
    allow_zero_int_params: bool = False,
    out_exact_slices: Optional[Set[Tuple[int, int]]] = None,
    out_param_limit: Optional[List[int]] = None,
) -> Optional[Tuple[List[str], List[str], Set[Tuple[int, int]], Set[Tuple[int, int]]]]:
    """
    Flow-sensitive interval proof assuming non-bool scalar `int` parameters lie in
    `[-param_bound, param_bound]` and sequence lengths lie in `[0, param_bound]`.

    Returns `(int_param_names, seq_param_names, safe_binop_locs, nonneg_slice_locs)` if
    proven within `[-2^58, 2^58]`; otherwise returns `None`.
    """
    dp_repeat_lists = _collect_linear_repeat_int_lists(func_def)
    if out_param_limit is not None:
        cands = [param_bound]
        if dp_repeat_lists:
            for pb in (1 << 26, 1 << 20):
                if pb < param_bound:
                    cands.append(pb)
        best_res = None
        best_pb = param_bound
        best_ib: Set[Tuple[str, int, int]] = set()
        best_ex: Set[Tuple[int, int]] = set()
        for pb in cands:
            ib_try: Optional[Set[Tuple[str, int, int]]] = set() if out_inbounds_slices is not None else None
            ex_try: Optional[Set[Tuple[int, int]]] = set() if out_exact_slices is not None else None
            res_try = prove_bounded_int_ops(
                func_def,
                args,
                static_tuples,
                param_bound=pb,
                list_elem_bounds=list_elem_bounds,
                out_inbounds_slices=ib_try,
                allow_zero_int_params=allow_zero_int_params,
                out_exact_slices=ex_try,
                out_param_limit=None,
            )
            if res_try is not None and (best_res is None or len(res_try[2]) > len(best_res[2])):
                best_res = res_try
                best_pb = pb
                best_ib = ib_try or set()
                best_ex = ex_try or set()
            if not dp_repeat_lists and res_try is not None:
                break
        if best_res is not None:
            if out_inbounds_slices is not None:
                out_inbounds_slices.update(best_ib)
            if out_exact_slices is not None:
                out_exact_slices.update(best_ex)
            del out_param_limit[:]
            out_param_limit.append(best_pb)
        return best_res
    st_elem_bounds: Dict[str, Tuple[int, int]] = {}
    for st_name, (st_t, _, st_list) in static_tuples.items():
        if st_t == "Int" and isinstance(st_list, ast.List) and st_list.elts:
            st_vals: List[int] = []
            ok_st = True
            for el in st_list.elts:
                cv = _is_exact_int_const(el)
                if cv is None:
                    ok_st = False
                    break
                st_vals.append(cv)
            if ok_st and st_vals:
                st_elem_bounds[st_name] = (min(st_vals), max(st_vals))

    int_params = [name for name, py_t, _, elem_t in args if elem_t is None and py_t == "int"]
    seq_params = [name for name, py_t, _, elem_t in args if py_t == "str" or elem_t is not None]
    has_elem_knowledge = bool(list_elem_bounds or st_elem_bounds)
    if not (1 <= len(int_params) <= 4) and not (allow_zero_int_params and len(int_params) == 0 and has_elem_knowledge):
        return None
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    if not any(isinstance(n, (ast.For, ast.While)) for n in fast_walk(body_mod)):
        return None

    pure_int_vars, base_ivs = analyze_int_intervals(func_def, args, static_tuples)
    if not all(p in pure_int_vars for p in int_params):
        return None

    # Track un-reassigned length aliases `n = len(seq)` for read-only sequence parameters.
    write_counts: Dict[str, int] = {}
    mutated_seqs: Set[str] = set()
    for n in fast_walk(body_mod):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            write_counts[n.id] = write_counts.get(n.id, 0) + 1
            mutated_seqs.add(n.id)
        elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name):
            write_counts[n.target.id] = write_counts.get(n.target.id, 0) + 1
            mutated_seqs.add(n.target.id)
        elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and isinstance(n.value, ast.Name):
            mutated_seqs.add(n.value.id)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name):
            if n.func.attr in ("append", "clear", "extend", "insert", "pop", "remove", "sort", "reverse"):
                mutated_seqs.add(n.func.value.id)
    single_len_vars: Dict[str, List[str]] = {}
    for st in func_def.body:
        rhs = st.value if isinstance(st, (ast.Assign, ast.AnnAssign)) else None
        tgt = (
            st.target.id
            if (isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name))
            else (st.targets[0].id if (isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name)) else None)
        )
        if (
            tgt is not None
            and write_counts.get(tgt, 0) == 1
            and isinstance(rhs, ast.Call)
            and isinstance(rhs.func, ast.Name)
            and rhs.func.id == "len"
            and len(rhs.args) == 1
            and isinstance(rhs.args[0], ast.Name)
        ):
            sname = rhs.args[0].id
            if sname in seq_params and sname not in mutated_seqs:
                single_len_vars.setdefault(sname, []).append(tgt)

    _SAFE = 1 << 58
    _TOP = (None, None)

    def _target_names(stmt_node) -> List[str]:
        out_n: List[str] = []
        raw_ts = (
            [stmt_node.target]
            if isinstance(stmt_node, (ast.AnnAssign, ast.AugAssign, ast.For))
            else (stmt_node.targets if isinstance(stmt_node, ast.Assign) else [])
        )
        for root_t in raw_ts:
            for sub_n in fast_walk(root_t):
                if isinstance(sub_n, ast.Name):
                    out_n.append(sub_n.id)
        return out_n

    def _join_iv(a, b):
        if a is None:
            return b
        if b is None:
            return a
        lo = None if (a[0] is None or b[0] is None) else min(a[0], b[0])
        hi = None if (a[1] is None or b[1] is None) else max(a[1], b[1])
        return (lo, hi)

    def _join_env(e1, e2):
        if e1 is None:
            return dict(e2) if e2 is not None else None
        if e2 is None:
            return dict(e1)
        out = {}
        for k in set(e1.keys()) | set(e2.keys()):
            if k in e1 and k in e2:
                out[k] = _join_iv(e1[k], e2[k])
            elif k in e1:
                out[k] = _TOP
            else:
                out[k] = _TOP
        return out

    def _eval_bounded(node: ast.expr, env) -> Optional[Tuple[Optional[int], Optional[int]]]:
        c = _is_exact_int_const(node)
        if c is not None:
            return (c, c) if -_SAFE <= c <= _SAFE else _TOP
        if isinstance(node, ast.Name):
            if node.id not in pure_int_vars:
                return _TOP
            return env.get(node.id, _TOP)
        if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice) and isinstance(node.value, ast.Name):
            sn = node.value.id
            if sn in st_elem_bounds:
                return st_elem_bounds[sn]
            if list_elem_bounds and sn in list_elem_bounds:
                return list_elem_bounds[sn]
            if sn in dp_repeat_lists:
                return env.get(f"@dp:{sn}", _TOP)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "len" and len(node.args) == 1:
                if isinstance(node.args[0], ast.Name) and node.args[0].id in static_tuples:
                    stl = static_tuples[node.args[0].id][1]
                    return (stl, stl)
                return (0, None if (allow_zero_int_params and len(int_params) == 0) else param_bound)
            if node.func.id in ("min", "max") and len(node.args) >= 2:
                subs = [_eval_bounded(a, env) for a in node.args]
                los = [s[0] for s in subs]
                his = [s[1] for s in subs]
                if node.func.id == "min":
                    lo = None if any(x is None for x in los) else min(los)  # type: ignore[type-var]
                    hi_vals = [x for x in his if x is not None]
                    hi = min(hi_vals) if hi_vals else None
                else:
                    lo_vals = [x for x in los if x is not None]
                    lo = max(lo_vals) if lo_vals else None
                    hi = None if any(x is None for x in his) else max(his)  # type: ignore[type-var]
                return (lo, hi)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            s = _eval_bounded(node.operand, env)
            return (None if s[1] is None else -s[1], None if s[0] is None else -s[0])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return _eval_bounded(node.operand, env)
        if isinstance(node, ast.IfExp):
            tb = _eval_bounded(node.body, env)
            eb = _eval_bounded(node.orelse, env)
            return (
                None if (tb[0] is None or eb[0] is None) else min(tb[0], eb[0]),
                None if (tb[1] is None or eb[1] is None) else max(tb[1], eb[1]),
            )
        if isinstance(node, ast.BinOp):
            l = _eval_bounded(node.left, env)
            r = _eval_bounded(node.right, env)
            if isinstance(node.op, ast.BitAnd):
                c_r = _is_exact_int_const(node.right)
                if c_r is not None and c_r >= 0:
                    return (0, min(c_r, _SAFE))
            if isinstance(node.op, ast.Mod):
                c_r = _is_exact_int_const(node.right)
                if c_r is not None and c_r > 0 and l[0] is not None and l[0] >= 0:
                    hi = min(l[1], c_r - 1) if l[1] is not None else (c_r - 1)
                    return (0, min(hi, _SAFE))
            if isinstance(node.op, ast.Add):
                lo = None if (l[0] is None or r[0] is None) else l[0] + r[0]
                hi = None if (l[1] is None or r[1] is None) else l[1] + r[1]
                return (lo if (lo is not None and lo >= -_SAFE) else None, hi if (hi is not None and hi <= _SAFE) else None)
            if isinstance(node.op, ast.Sub):
                lo = None if (l[0] is None or r[1] is None) else l[0] - r[1]
                hi = None if (l[1] is None or r[0] is None) else l[1] - r[0]
                return (lo if (lo is not None and lo >= -_SAFE) else None, hi if (hi is not None and hi <= _SAFE) else None)
            if isinstance(node.op, ast.Mult):
                if None in (l[0], l[1], r[0], r[1]):
                    return _TOP
                ps = (l[0] * r[0], l[0] * r[1], l[1] * r[0], l[1] * r[1])  # type: ignore[operator]
                lo, hi = min(ps), max(ps)
                if -_SAFE <= lo and hi <= _SAFE:
                    return (lo, hi)
                return _TOP
        return _TOP

    def _narrow(env, cond: ast.expr, want_true: bool):
        if env is None:
            return None
        out = dict(env)
        if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
            return _narrow(out, cond.operand, not want_true)
        if isinstance(cond, ast.BoolOp):
            if (isinstance(cond.op, ast.And) and want_true) or (isinstance(cond.op, ast.Or) and not want_true):
                for v in cond.values:
                    out = _narrow(out, v, want_true)
                    if out is None:
                        return None
                return out
            return out
        if isinstance(cond, ast.Compare) and len(cond.ops) == 1:
            op = cond.ops[0]
            lhs, rhs = cond.left, cond.comparators[0]
            if not want_true:
                flip = {
                    ast.Lt: ast.GtE, ast.LtE: ast.Gt,
                    ast.Gt: ast.LtE, ast.GtE: ast.Lt,
                    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
                }.get(type(op))
                if flip is None:
                    return out
                op = flip()
            liv = _eval_bounded(lhs, out)
            riv = _eval_bounded(rhs, out)
            if isinstance(lhs, ast.Name) and lhs.id in pure_int_vars:
                lo, hi = out.get(lhs.id, _TOP)
                if isinstance(op, ast.Lt) and riv[1] is not None:
                    hi = riv[1] - 1 if hi is None else min(hi, riv[1] - 1)
                elif isinstance(op, ast.LtE) and riv[1] is not None:
                    hi = riv[1] if hi is None else min(hi, riv[1])
                elif isinstance(op, ast.Gt) and riv[0] is not None:
                    lo = riv[0] + 1 if lo is None else max(lo, riv[0] + 1)
                elif isinstance(op, ast.GtE) and riv[0] is not None:
                    lo = riv[0] if lo is None else max(lo, riv[0])
                elif isinstance(op, ast.Eq):
                    if riv[0] is not None:
                        lo = riv[0] if lo is None else max(lo, riv[0])
                    if riv[1] is not None:
                        hi = riv[1] if hi is None else min(hi, riv[1])
                if lo is not None and hi is not None and lo > hi:
                    return None
                out[lhs.id] = (lo, hi)
            if isinstance(rhs, ast.Name) and rhs.id in pure_int_vars:
                lo, hi = out.get(rhs.id, _TOP)
                if isinstance(op, ast.Gt) and liv[1] is not None:
                    hi = liv[1] - 1 if hi is None else min(hi, liv[1] - 1)
                elif isinstance(op, ast.GtE) and liv[1] is not None:
                    hi = liv[1] if hi is None else min(hi, liv[1])
                elif isinstance(op, ast.Lt) and liv[0] is not None:
                    lo = liv[0] + 1 if lo is None else max(lo, liv[0] + 1)
                elif isinstance(op, ast.LtE) and liv[0] is not None:
                    lo = liv[0] if lo is None else max(lo, liv[0])
                elif isinstance(op, ast.Eq):
                    if liv[0] is not None:
                        lo = liv[0] if lo is None else max(lo, liv[0])
                    if liv[1] is not None:
                        hi = liv[1] if hi is None else min(hi, liv[1])
                if lo is not None and hi is not None and lo > hi:
                    return None
                out[rhs.id] = (lo, hi)
        return out

    op_bounds: Dict[Tuple[int, int], bool] = {}
    slice_bounds: Dict[Tuple[int, int], bool] = {}
    inbounds_map: Dict[Tuple[str, int, int], bool] = {}

    def _check_expr_ops(expr: Optional[ast.AST], env, in_loop: bool) -> None:
        if expr is None or env is None:
            return
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Sub, ast.Mult)):
            loc = (getattr(expr, "lineno", -1), getattr(expr, "col_offset", -1))
            if loc[0] >= 0 and loc[1] >= 0:
                l = _eval_bounded(expr.left, env)
                r = _eval_bounded(expr.right, env)
                w = _eval_bounded(expr, env)
                ok = (
                    l[0] is not None and l[1] is not None and -_SAFE <= l[0] and l[1] <= _SAFE
                    and r[0] is not None and r[1] is not None and -_SAFE <= r[0] and r[1] <= _SAFE
                    and w[0] is not None and w[1] is not None and -_SAFE <= w[0] and w[1] <= _SAFE
                )
                op_bounds[loc] = op_bounds.get(loc, True) and ok
        elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod):
            loc = (getattr(expr, "lineno", -1), getattr(expr, "col_offset", -1))
            c_r = _is_exact_int_const(expr.right)
            if loc[0] >= 0 and loc[1] >= 0 and c_r is not None and c_r > 0:
                l = _eval_bounded(expr.left, env)
                ok = l[0] is not None and l[1] is not None and 0 <= l[0] and l[1] <= _SAFE
                op_bounds[loc] = op_bounds.get(loc, True) and ok
        elif isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Slice) and expr.slice.step is None:
            loc = (getattr(expr, "lineno", -1), getattr(expr, "col_offset", -1))
            if loc[0] >= 0 and loc[1] >= 0:
                lo_s = (0, 0) if expr.slice.lower is None else _eval_bounded(expr.slice.lower, env)
                hi_s = (0, 0) if expr.slice.upper is None else _eval_bounded(expr.slice.upper, env)
                s_ok = (lo_s[0] is not None and lo_s[0] >= 0 and hi_s[0] is not None and hi_s[0] >= 0)
                slice_bounds[loc] = slice_bounds.get(loc, True) and s_ok
        elif isinstance(expr, ast.Subscript) and not isinstance(expr.slice, ast.Slice) and isinstance(expr.value, ast.Name):
            sn = expr.value.id
            sl = expr.slice
            sloc = (sn, getattr(sl, "lineno", -1), getattr(sl, "col_offset", -1))
            if sloc[1] >= 0 and sloc[2] >= 0:
                siv = _eval_bounded(sl, env)
                min_slen = static_tuples[sn][1] if sn in static_tuples else -1
                if min_slen < 0 and sn in single_len_vars:
                    for lv in single_len_vars[sn]:
                        liv = env.get(lv, _TOP)
                        if liv[0] is not None and liv[0] > min_slen:
                            min_slen = liv[0]
                i_ok = (siv[0] is not None and siv[1] is not None and 0 <= siv[0] and siv[1] < min_slen)
                inbounds_map[sloc] = inbounds_map.get(sloc, True) and i_ok
        for ch in fast_iter_children(expr):
            _check_expr_ops(ch, env, in_loop)

    def _infer_linear_dp_loops(stmts: List[ast.stmt], trips: int, entry_env: Dict[str, Tuple[Optional[int], Optional[int]]]) -> Dict[str, Tuple[int, int]]:
        """Bound linear monotone DP recurrences over `dp_repeat_lists` inside a bounded loop."""
        if not dp_repeat_lists or trips < 0:
            return {}
        out_dps: Dict[str, Tuple[int, int]] = {}
        for vn in dp_repeat_lists:
            a0, a1 = entry_env.get(f"@dp:{vn}", _TOP)
            if a0 is None or a1 is None:
                continue

            def _iv_add(x: Tuple[Optional[int], Optional[int]], y: Tuple[Optional[int], Optional[int]]) -> Tuple[Optional[int], Optional[int]]:
                lo = None if (x[0] is None or y[0] is None) else (x[0] + y[0])
                hi = None if (x[1] is None or y[1] is None) else (x[1] + y[1])
                if lo is not None and lo < -_SAFE:
                    lo = None
                if hi is not None and hi > _SAFE:
                    hi = None
                return (lo, hi)

            def _iv_join(a, b):
                if a is None:
                    return b
                if b is None:
                    return a
                w = max(a[0], b[0])
                sls = [x for x in (a[1], b[1]) if x is not None]
                shs = [x for x in (a[2], b[2]) if x is not None]
                cls = [x for x in (a[3], b[3]) if x is not None]
                chs = [x for x in (a[4], b[4]) if x is not None]
                return (
                    w,
                    min(sls) if sls else None,
                    max(shs) if shs else None,
                    min(cls) if cls else None,
                    max(chs) if chs else None,
                )

            def _wenv_join(e1, e2):
                if e1 is None:
                    return dict(e2) if e2 is not None else None
                if e2 is None:
                    return dict(e1)
                res = {}
                for k in set(e1.keys()) | set(e2.keys()):
                    v1 = e1.get(k)
                    v2 = e2.get(k)
                    res[k] = None if (v1 is None or v2 is None) else _iv_join(v1, v2)
                return res

            def _no_taint(node: ast.AST, w_env: Dict[str, Optional[Tuple[int, Optional[int], Optional[int], Optional[int], Optional[int]]]]) -> bool:
                for sub in fast_walk(node):
                    if isinstance(sub, ast.Name):
                        if sub.id == vn:
                            return False
                        if sub.id in w_env:
                            wv = w_env[sub.id]
                            if wv is None or wv[0] > 0:
                                return False
                return True

            def _eval_aff(node: ast.AST, w_env: Dict[str, Any], n_env: Dict[str, Tuple[Optional[int], Optional[int]]]):
                if isinstance(node, ast.Constant):
                    if type(node.value) in (int, bool):
                        v = int(node.value)
                        return (0, None, None, v, v)
                    return None
                if isinstance(node, ast.Name):
                    if node.id == vn:
                        return None
                    if node.id in w_env:
                        return w_env[node.id]
                    iv = _eval_bounded(node, n_env)
                    if iv[0] is not None and iv[1] is not None:
                        return (0, None, None, iv[0], iv[1])
                    return None
                if isinstance(node, ast.Subscript):
                    if not isinstance(node.slice, ast.Slice) and isinstance(node.value, ast.Name) and node.value.id == vn:
                        return (1, 0, 0, None, None)
                    if _no_taint(node, w_env):
                        iv = _eval_bounded(node, n_env)
                        if iv[0] is not None and iv[1] is not None:
                            return (0, None, None, iv[0], iv[1])
                    return None
                if isinstance(node, ast.UnaryOp):
                    a = _eval_aff(node.operand, w_env, n_env)
                    if a is None:
                        return None
                    if isinstance(node.op, ast.UAdd):
                        return a
                    if isinstance(node.op, ast.USub) and a[0] == 0 and a[3] is not None and a[4] is not None:
                        return (0, None, None, -a[4], -a[3])
                    return None
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in ("min", "max") and len(node.args) >= 2:
                        subs = [_eval_aff(ar, w_env, n_env) for ar in node.args]
                        if any(s is None for s in subs):
                            return None
                        acc_s = subs[0]
                        for nxt_s in subs[1:]:
                            acc_s = _iv_join(acc_s, nxt_s)
                        return acc_s
                    if _no_taint(node, w_env):
                        iv = _eval_bounded(node, n_env)
                        if iv[0] is not None and iv[1] is not None:
                            return (0, None, None, iv[0], iv[1])
                    return None
                if isinstance(node, ast.IfExp):
                    ba = _eval_aff(node.body, w_env, n_env)
                    oa = _eval_aff(node.orelse, w_env, n_env)
                    if ba is None or oa is None:
                        return None
                    return _iv_join(ba, oa)
                if isinstance(node, ast.BinOp):
                    la = _eval_aff(node.left, w_env, n_env)
                    ra = _eval_aff(node.right, w_env, n_env)
                    if la is None or ra is None:
                        return None
                    if la[0] == 0 and ra[0] == 0:
                        assert la[3] is not None and la[4] is not None and ra[3] is not None and ra[4] is not None
                        if isinstance(node.op, ast.Add):
                            lo, hi = la[3] + ra[3], la[4] + ra[4]
                        elif isinstance(node.op, ast.Sub):
                            lo, hi = la[3] - ra[4], la[4] - ra[3]
                        elif isinstance(node.op, ast.Mult):
                            ps = (la[3] * ra[3], la[3] * ra[4], la[4] * ra[3], la[4] * ra[4])
                            lo, hi = min(ps), max(ps)
                        elif _no_taint(node, w_env):
                            iv = _eval_bounded(node, n_env)
                            if iv[0] is None or iv[1] is None:
                                return None
                            lo, hi = iv
                        else:
                            return None
                        if -_SAFE <= lo and hi <= _SAFE:
                            return (0, None, None, lo, hi)
                        return None
                    if isinstance(node.op, ast.Add):
                        if la[0] + ra[0] > 1:
                            return None
                        wa, ca = (la, ra) if la[0] == 1 else (ra, la)
                        assert ca[3] is not None and ca[4] is not None
                        ns_lo = None if wa[1] is None else wa[1] + ca[3]
                        ns_hi = None if wa[2] is None else wa[2] + ca[4]
                        nc_lo = None if wa[3] is None else wa[3] + ca[3]
                        nc_hi = None if wa[4] is None else wa[4] + ca[4]
                        return (1, ns_lo, ns_hi, nc_lo, nc_hi)
                    if isinstance(node.op, ast.Sub):
                        if ra[0] != 0:
                            return None
                        assert ra[3] is not None and ra[4] is not None
                        ns_lo = None if la[1] is None else la[1] - ra[4]
                        ns_hi = None if la[2] is None else la[2] - ra[3]
                        nc_lo = None if la[3] is None else la[3] - ra[4]
                        nc_hi = None if la[4] is None else la[4] - ra[3]
                        return (1, ns_lo, ns_hi, nc_lo, nc_hi)
                    if isinstance(node.op, ast.Mult):
                        if la[0] == 1 and _is_exact_int_const(node.right) == 1:
                            return la
                        if ra[0] == 1 and _is_exact_int_const(node.left) == 1:
                            return ra
                    return None
                return None

            def _step_dp(body: List[ast.stmt], w_env: Dict[str, Any], n_env: Dict[str, Tuple[Optional[int], Optional[int]]]):
                cw = dict(w_env)
                cn = dict(n_env)
                s_lo_sum = 0
                s_hi_sum = 0
                c_lo_min: Optional[int] = None
                c_hi_max: Optional[int] = None

                def _rec_write(va):
                    nonlocal s_lo_sum, s_hi_sum, c_lo_min, c_hi_max
                    if va is None:
                        return False
                    if va[1] is not None and va[1] < 0:
                        s_lo_sum += va[1]
                    if va[2] is not None and va[2] > 0:
                        s_hi_sum += va[2]
                    if va[3] is not None:
                        c_lo_min = va[3] if c_lo_min is None else min(c_lo_min, va[3])
                    if va[4] is not None:
                        c_hi_max = va[4] if c_hi_max is None else max(c_hi_max, va[4])
                    return True

                for s_st in body:
                    if isinstance(s_st, (ast.Pass, ast.Break, ast.Continue, ast.Return)):
                        if isinstance(s_st, (ast.Break, ast.Continue, ast.Return)):
                            break
                        continue
                    if isinstance(s_st, (ast.Expr, ast.Assert)):
                        if isinstance(s_st, ast.Assert):
                            cn = _narrow(cn, s_st.test, True) or cn
                        continue
                    if isinstance(s_st, (ast.Assign, ast.AnnAssign)):
                        rhs_e = s_st.value
                        if rhs_e is None:
                            continue
                        if isinstance(s_st, ast.Assign) and len(s_st.targets) == 1 and isinstance(s_st.targets[0], ast.Subscript):
                            sub_t = s_st.targets[0]
                            if isinstance(sub_t.value, ast.Name) and sub_t.value.id == vn:
                                va = _eval_aff(rhs_e, cw, cn)
                                if not _rec_write(va):
                                    return None
                                continue
                        ts_s = (
                            [s_st.target] if (isinstance(s_st, ast.AnnAssign) and isinstance(s_st.target, ast.Name))
                            else ([t for t in s_st.targets if isinstance(t, ast.Name)] if isinstance(s_st, ast.Assign) and all(isinstance(t, ast.Name) for t in s_st.targets) else [])
                        )
                        if ts_s:
                            va = _eval_aff(rhs_e, cw, cn)
                            for tn in ts_s:
                                cw[tn.id] = va
                                if va is not None and va[0] == 0 and va[3] is not None and va[4] is not None:
                                    cn[tn.id] = (va[3], va[4])
                                elif tn.id in pure_int_vars:
                                    cn[tn.id] = _TOP
                        else:
                            for tn_s in _target_names(s_st):
                                if tn_s == vn:
                                    return None
                                cw[tn_s] = None
                                if tn_s in pure_int_vars:
                                    cn[tn_s] = _TOP
                        continue
                    if isinstance(s_st, ast.AugAssign):
                        if isinstance(s_st.target, ast.Subscript) and isinstance(s_st.target.value, ast.Name) and s_st.target.value.id == vn:
                            if not isinstance(s_st.op, (ast.Add, ast.Sub)):
                                return None
                            fake_dp = ast.BinOp(left=s_st.target, op=s_st.op, right=s_st.value)
                            va = _eval_aff(fake_dp, cw, cn)
                            if not _rec_write(va):
                                return None
                            continue
                        if isinstance(s_st.target, ast.Name):
                            fake_sc = ast.BinOp(left=ast.Name(id=s_st.target.id, ctx=ast.Load()), op=s_st.op, right=s_st.value)
                            va = _eval_aff(fake_sc, cw, cn)
                            cw[s_st.target.id] = va
                            if va is not None and va[0] == 0 and va[3] is not None and va[4] is not None:
                                cn[s_st.target.id] = (va[3], va[4])
                            elif s_st.target.id in pure_int_vars:
                                cn[s_st.target.id] = _TOP
                        else:
                            for tn_s in _target_names(s_st):
                                if tn_s == vn:
                                    return None
                                cw[tn_s] = None
                                if tn_s in pure_int_vars:
                                    cn[tn_s] = _TOP
                        continue
                    if isinstance(s_st, ast.If):
                        t_res = _step_dp(s_st.body, cw, _narrow(cn, s_st.test, True) or cn)
                        f_res = _step_dp(s_st.orelse, cw, _narrow(cn, s_st.test, False) or cn) if s_st.orelse else (cw, 0, 0, None, None)
                        if t_res is None or f_res is None:
                            return None
                        cw = _wenv_join(t_res[0], f_res[0]) or {}
                        s_lo_sum += min(t_res[1], f_res[1])
                        s_hi_sum += max(t_res[2], f_res[2])
                        for cl_v in (t_res[3], f_res[3]):
                            if cl_v is not None:
                                c_lo_min = cl_v if c_lo_min is None else min(c_lo_min, cl_v)
                        for ch_v in (t_res[4], f_res[4]):
                            if ch_v is not None:
                                c_hi_max = ch_v if c_hi_max is None else max(c_hi_max, ch_v)
                        continue
                    if isinstance(s_st, ast.For) and not s_st.orelse:
                        in_t = s_st.target.id if isinstance(s_st.target, ast.Name) else None
                        in_r = _TOP
                        if in_t and isinstance(s_st.iter, ast.Call) and isinstance(s_st.iter.func, ast.Name) and s_st.iter.func.id == "range":
                            ir_args = s_st.iter.args
                            if len(ir_args) == 1:
                                e_iv = _eval_bounded(ir_args[0], cn)
                                in_r = (0, (e_iv[1] - 1) if e_iv[1] is not None else None)
                            elif len(ir_args) == 2:
                                s_iv = _eval_bounded(ir_args[0], cn)
                                e_iv = _eval_bounded(ir_args[1], cn)
                                in_r = (s_iv[0], (e_iv[1] - 1) if e_iv[1] is not None else None)
                        if in_t is None or in_r[0] is None or in_r[1] is None or in_r[0] < 0 or in_r[1] > 1024:
                            return None
                        in_trips = max(0, in_r[1] - in_r[0] + 1)
                        head_in = dict(cw)
                        in_cn = dict(cn)
                        if in_t in pure_int_vars:
                            in_cn[in_t] = in_r
                        head_in[in_t] = (0, None, None, in_r[0], in_r[1])
                        step_in = None
                        for _it in range(4):
                            b_in_w = dict(head_in)
                            b_in_w[in_t] = (0, None, None, in_r[0], in_r[1])
                            step_in = _step_dp(s_st.body, b_in_w, in_cn)
                            if step_in is None:
                                return None
                            nxt_w = _wenv_join(cw, step_in[0]) or {}
                            if nxt_w == head_in:
                                break
                            head_in = nxt_w
                        else:
                            return None
                        assert step_in is not None
                        cw = head_in
                        s_lo_sum += in_trips * step_in[1]
                        s_hi_sum += in_trips * step_in[2]
                        if step_in[3] is not None:
                            c_lo_min = step_in[3] if c_lo_min is None else min(c_lo_min, step_in[3])
                        if step_in[4] is not None:
                            c_hi_max = step_in[4] if c_hi_max is None else max(c_hi_max, step_in[4])
                        continue
                    return None
                return (cw, s_lo_sum, s_hi_sum, c_lo_min, c_hi_max)

            def _uncond_redefined(body_stmts: List[ast.stmt]) -> Set[str]:
                uncond: Set[str] = set()
                read_before: Set[str] = set()
                for bs in body_stmts:
                    if isinstance(bs, (ast.Assign, ast.AnnAssign)) and (isinstance(bs, ast.Assign) or bs.value is not None):
                        rhs_bs = bs.value
                        if rhs_bs is not None:
                            for sn_b in fast_walk(rhs_bs):
                                if isinstance(sn_b, ast.Name) and sn_b.id not in uncond:
                                    read_before.add(sn_b.id)
                        if isinstance(bs, ast.AnnAssign) and isinstance(bs.target, ast.Name):
                            if bs.target.id not in read_before:
                                uncond.add(bs.target.id)
                        elif isinstance(bs, ast.Assign) and all(isinstance(t, ast.Name) for t in bs.targets):
                            for t in bs.targets:
                                assert isinstance(t, ast.Name)
                                if t.id not in read_before:
                                    uncond.add(t.id)
                        else:
                            for sn_b in fast_walk(bs):
                                if isinstance(sn_b, ast.Name) and sn_b.id not in uncond:
                                    read_before.add(sn_b.id)
                    else:
                        for sn_b in fast_walk(bs):
                            if isinstance(sn_b, ast.Name) and sn_b.id not in uncond:
                                read_before.add(sn_b.id)
                return uncond

            local_dead_on_entry = _uncond_redefined(stmts)
            base_w: Dict[str, Any] = {}
            for k_e, iv_e in entry_env.items():
                if k_e.startswith("@") or k_e in local_dead_on_entry:
                    continue
                if iv_e[0] is not None and iv_e[1] is not None:
                    base_w[k_e] = (0, None, None, iv_e[0], iv_e[1])
                else:
                    base_w[k_e] = None
            head_w: Dict[str, Any] = dict(base_w)
            final_step = None
            for _it in range(4):
                final_step = _step_dp(stmts, head_w, entry_env)
                if final_step is None:
                    break
                joined_exit = {k: v for k, v in final_step[0].items() if k not in local_dead_on_entry}
                nxt_w = _wenv_join(base_w, joined_exit) or {}
                if nxt_w == head_w:
                    break
                head_w = nxt_w
            else:
                final_step = None
            if final_step is None:
                continue
            _, d_lo_step, d_hi_step, c_lo_in, c_hi_in = final_step
            base_lo = a0 if c_lo_in is None else min(a0, c_lo_in)
            base_hi = a1 if c_hi_in is None else max(a1, c_hi_in)
            lo_b = base_lo + trips * d_lo_step
            hi_b = base_hi + trips * d_hi_step
            if -_SAFE <= lo_b and hi_b <= _SAFE:
                out_dps[f"@dp:{vn}"] = (lo_b, hi_b)
        return out_dps

    def _run_stmts(stmts: List[ast.stmt], env, in_loop: bool, record: bool):
        cur = dict(env) if env is not None else None
        brk = None
        cont = None
        for st in stmts:
            if cur is None:
                break
            if isinstance(st, ast.Pass):
                continue
            if isinstance(st, ast.Break):
                brk = _join_env(brk, cur)
                cur = None
                continue
            if isinstance(st, ast.Continue):
                cont = _join_env(cont, cur)
                cur = None
                continue
            if isinstance(st, (ast.Return, ast.Raise)):
                if record and isinstance(st, ast.Return):
                    _check_expr_ops(st.value, cur, in_loop)
                cur = None
                continue
            if isinstance(st, ast.Expr):
                if record:
                    _check_expr_ops(st.value, cur, in_loop)
                continue
            if isinstance(st, ast.Assert):
                if record:
                    _check_expr_ops(st.test, cur, in_loop)
                cur = _narrow(cur, st.test, True)
                continue
            if isinstance(st, (ast.Assign, ast.AnnAssign)):
                rhs = st.value
                if isinstance(st, ast.AnnAssign):
                    if rhs is None:
                        continue
                    ts = [st.target] if isinstance(st.target, ast.Name) else []
                else:
                    ts = [t for t in st.targets if isinstance(t, ast.Name)] if all(isinstance(t, ast.Name) for t in st.targets) else []
                if record:
                    _check_expr_ops(rhs, cur, in_loop)
                val_iv = _eval_bounded(rhs, cur)
                if not ts:
                    if (
                        not in_loop
                        and isinstance(st, ast.Assign)
                        and len(st.targets) == 1
                        and isinstance(st.targets[0], ast.Subscript)
                        and isinstance(st.targets[0].value, ast.Name)
                        and st.targets[0].value.id in dp_repeat_lists
                    ):
                        dp_k = f"@dp:{st.targets[0].value.id}"
                        cur[dp_k] = _join_iv(cur.get(dp_k), val_iv)
                    for t in _target_names(st):
                        if t in pure_int_vars:
                            cur[t] = _TOP
                        if t in dp_repeat_lists and not (
                            not in_loop
                            and isinstance(st, ast.Assign)
                            and len(st.targets) == 1
                            and isinstance(st.targets[0], ast.Subscript)
                            and isinstance(st.targets[0].value, ast.Name)
                            and st.targets[0].value.id == t
                        ):
                            cur[f"@dp:{t}"] = _TOP
                else:
                    for t in ts:
                        if t.id in pure_int_vars:
                            cur[t.id] = val_iv
                        if not in_loop and t.id in dp_repeat_lists:
                            c0_dp = dp_repeat_lists[t.id]
                            cur[f"@dp:{t.id}"] = (c0_dp, c0_dp)
                continue
            if isinstance(st, ast.AugAssign):
                if record:
                    _check_expr_ops(st.value, cur, in_loop)
                if isinstance(st.target, ast.Name) and st.target.id in pure_int_vars:
                    fake = ast.BinOp(left=ast.Name(id=st.target.id, ctx=ast.Load()), op=st.op, right=st.value)
                    if record and isinstance(st.op, (ast.Add, ast.Sub, ast.Mult)):
                        aloc = (getattr(st, "lineno", -1), getattr(st, "col_offset", -1))
                        if aloc[0] >= 0 and aloc[1] >= 0:
                            l_a = _eval_bounded(fake.left, cur)
                            r_a = _eval_bounded(fake.right, cur)
                            w_a = _eval_bounded(fake, cur)
                            ok_a = (
                                l_a[0] is not None and l_a[1] is not None and -_SAFE <= l_a[0] and l_a[1] <= _SAFE
                                and r_a[0] is not None and r_a[1] is not None and -_SAFE <= r_a[0] and r_a[1] <= _SAFE
                                and w_a[0] is not None and w_a[1] is not None and -_SAFE <= w_a[0] and w_a[1] <= _SAFE
                            )
                            op_bounds[aloc] = op_bounds.get(aloc, True) and ok_a
                    cur[st.target.id] = _eval_bounded(fake, cur)
                else:
                    is_simple_dp_aug = (
                        not in_loop
                        and isinstance(st.target, ast.Subscript)
                        and isinstance(st.target.value, ast.Name)
                        and st.target.value.id in dp_repeat_lists
                    )
                    if is_simple_dp_aug:
                        dp_k = f"@dp:{st.target.value.id}"  # type: ignore[union-attr]
                        fake_d = ast.BinOp(left=st.target, op=st.op, right=st.value)
                        cur[dp_k] = _join_iv(cur.get(dp_k), _eval_bounded(fake_d, cur))
                    for t in _target_names(st):
                        if t in pure_int_vars:
                            cur[t] = _TOP
                        if t in dp_repeat_lists and not is_simple_dp_aug:
                            cur[f"@dp:{t}"] = _TOP
                continue
            if isinstance(st, ast.If):
                if record:
                    _check_expr_ops(st.test, cur, in_loop)
                t_in = _narrow(cur, st.test, True)
                f_in = _narrow(cur, st.test, False)
                t_ft, t_b, t_c = _run_stmts(st.body, t_in, in_loop, record)
                f_ft, f_b, f_c = _run_stmts(st.orelse, f_in, in_loop, record)
                cur = _join_env(t_ft, f_ft)
                brk = _join_env(brk, _join_env(t_b, f_b))
                cont = _join_env(cont, _join_env(t_c, f_c))
                continue
            if isinstance(st, ast.While):
                if st.orelse:
                    return None, None, None
                while_dp_keys: Set[str] = set()
                if dp_repeat_lists:
                    for sub in fast_walk(ast.Module(body=st.body, type_ignores=[])):
                        if isinstance(sub, ast.Subscript) and isinstance(sub.ctx, ast.Store) and isinstance(sub.value, ast.Name) and sub.value.id in dp_repeat_lists:
                            while_dp_keys.add(f"@dp:{sub.value.id}")
                head = dict(cur)
                for dk in while_dp_keys:
                    head[dk] = _TOP
                all_brk = None
                for it in range(6):
                    b_in = _narrow(head, st.test, True)
                    b_ft, b_b, b_c = _run_stmts(st.body, b_in, True, False)
                    all_brk = _join_env(all_brk, b_b)
                    back = _join_env(b_ft, b_c)
                    nxt = _join_env(cur, back)
                    if nxt is not None:
                        for dk in while_dp_keys:
                            nxt[dk] = _TOP
                    if it >= 3 and nxt is not None:
                        for k in list(nxt.keys()):
                            if k in while_dp_keys:
                                continue
                            olo, ohi = head.get(k, _TOP)
                            nlo, nhi = nxt[k]
                            wlo = None if (olo is None or (nlo is not None and nlo < olo)) else nlo
                            whi = None if (ohi is None or (nhi is not None and nhi > ohi)) else nhi
                            nxt[k] = (wlo, whi)
                    if nxt == head:
                        break
                    head = nxt
                else:
                    head = {k: _TOP for k in pure_int_vars}
                    for dk in while_dp_keys:
                        head[dk] = _TOP
                if record:
                    _check_expr_ops(st.test, head, True)
                    b_in = _narrow(head, st.test, True)
                    _run_stmts(st.body, b_in, True, True)
                cur = _join_env(_narrow(head, st.test, False), all_brk)
                continue
            if isinstance(st, ast.For):
                if st.orelse:
                    return None, None, None
                if record:
                    _check_expr_ops(st.iter, cur, in_loop)
                tname = st.target.id if isinstance(st.target, ast.Name) else None
                t_all = [s.id for s in fast_walk(st.target) if isinstance(s, ast.Name)]
                head = dict(cur)
                all_brk = None
                r_iv = _TOP
                if tname is not None and isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                    rargs = st.iter.args
                    if len(rargs) == 1:
                        s_iv = _eval_bounded(rargs[0], cur)
                        r_iv = (0, (s_iv[1] - 1) if s_iv[1] is not None else None)
                    elif len(rargs) == 2:
                        s_iv = _eval_bounded(rargs[0], cur)
                        e_iv = _eval_bounded(rargs[1], cur)
                        r_iv = (s_iv[0], (e_iv[1] - 1) if e_iv[1] is not None else None)
                # Additive loop accumulators with small proven trip counts keep exact linear bounds.
                fixed_accs: Dict[str, Tuple[int, int]] = {}
                if r_iv[0] is not None and r_iv[1] is not None and 0 <= r_iv[0] and r_iv[1] <= 1024:
                    trips = max(0, r_iv[1] - r_iv[0] + 1)
                    aug_only: Dict[str, bool] = {}
                    for body_s in st.body:
                        for sub in fast_walk(body_s):
                            if isinstance(sub, (ast.For, ast.While)):
                                for ns in _target_names(sub):
                                    aug_only[ns] = False
                            elif isinstance(sub, ast.AugAssign) and isinstance(sub.target, ast.Name) and isinstance(sub.op, (ast.Add, ast.Sub)):
                                vn = sub.target.id
                                if vn in pure_int_vars and vn not in aug_only:
                                    aug_only[vn] = not any(isinstance(r, ast.Name) and r.id == vn for r in fast_walk(sub.value))
                                elif vn in aug_only:
                                    aug_only[vn] = False
                            elif isinstance(sub, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                                for ns in _target_names(sub):
                                    aug_only[ns] = False
                    cand_accs: List[str] = []
                    for vn, ok_aug in aug_only.items():
                        if not ok_aug:
                            continue
                        a_iv = cur.get(vn, _TOP)
                        if a_iv[0] is None or a_iv[1] is None:
                            continue
                        # Verify vn is not read anywhere outside its own AugAssign LHS in st.body
                        read_elsewhere = False
                        for body_s in st.body:
                            for sub in fast_walk(body_s):
                                if isinstance(sub, ast.Name) and sub.id == vn and isinstance(sub.ctx, ast.Load):
                                    read_elsewhere = True
                                    break
                            if read_elsewhere:
                                break
                        if not read_elsewhere:
                            cand_accs.append(vn)
                    if cand_accs:
                        trial_in = dict(head)
                        if tname in pure_int_vars:
                            trial_in[tname] = r_iv
                        for vn in cand_accs:
                            trial_in[vn] = (0, 0)
                        t_ft, t_b, t_c = _run_stmts(st.body, trial_in, True, False)
                        t_back = _join_env(_join_env(t_ft, t_c), t_b)
                        if t_back is not None:
                            for vn in cand_accs:
                                a0, a1 = cur[vn]
                                d_lo, d_hi = t_back.get(vn, _TOP)
                                if d_lo is not None and d_hi is not None and a0 is not None and a1 is not None:
                                    lo_b = a0 + trips * min(0, d_lo)
                                    hi_b = a1 + trips * max(0, d_hi)
                                    if -_SAFE <= lo_b and hi_b <= _SAFE:
                                        fixed_accs[vn] = (lo_b, hi_b)
                fixed_dps: Dict[str, Tuple[int, int]] = {}
                if dp_repeat_lists and r_iv[0] is not None and r_iv[1] is not None and 0 <= r_iv[0] and r_iv[1] <= param_bound:
                    dp_trips = max(0, r_iv[1] - r_iv[0] + 1)
                    dp_entry = dict(cur)
                    if tname is not None and tname in pure_int_vars:
                        dp_entry[tname] = r_iv
                    fixed_dps = _infer_linear_dp_loops(st.body, dp_trips, dp_entry)
                unfixed_dp_keys: Set[str] = set()
                if dp_repeat_lists:
                    body_wrap = ast.Module(body=st.body, type_ignores=[])
                    for sub in fast_walk(body_wrap):
                        if isinstance(sub, ast.Subscript) and isinstance(sub.ctx, ast.Store) and isinstance(sub.value, ast.Name) and sub.value.id in dp_repeat_lists:
                            dk = f"@dp:{sub.value.id}"
                            if dk not in fixed_dps:
                                unfixed_dp_keys.add(dk)
                for it in range(6):
                    b_in = dict(head)
                    for vn_t in t_all:
                        if vn_t in pure_int_vars:
                            b_in[vn_t] = r_iv if vn_t == tname else _TOP
                    for vn, f_iv in fixed_accs.items():
                        b_in[vn] = f_iv
                    for dk, f_iv in fixed_dps.items():
                        b_in[dk] = f_iv
                    for dk in unfixed_dp_keys:
                        b_in[dk] = _TOP
                    b_ft, b_b, b_c = _run_stmts(st.body, b_in, True, False)
                    all_brk = _join_env(all_brk, b_b)
                    back = _join_env(b_ft, b_c)
                    nxt = _join_env(cur, back)
                    if nxt is not None:
                        for vn, f_iv in fixed_accs.items():
                            nxt[vn] = f_iv
                        for dk, f_iv in fixed_dps.items():
                            nxt[dk] = f_iv
                        for dk in unfixed_dp_keys:
                            nxt[dk] = _TOP
                    if it >= 3 and nxt is not None:
                        for k in list(nxt.keys()):
                            if k in fixed_accs or k in fixed_dps:
                                continue
                            olo, ohi = head.get(k, _TOP)
                            nlo, nhi = nxt[k]
                            wlo = None if (olo is None or (nlo is not None and nlo < olo)) else nlo
                            whi = None if (ohi is None or (nhi is not None and nhi > ohi)) else nhi
                            nxt[k] = (wlo, whi)
                    if nxt == head:
                        break
                    head = nxt
                else:
                    head = {k: _TOP for k in pure_int_vars}
                    for vn, f_iv in fixed_accs.items():
                        head[vn] = f_iv
                    for dk, f_iv in fixed_dps.items():
                        head[dk] = f_iv
                    for dk in unfixed_dp_keys:
                        head[dk] = _TOP
                if record:
                    b_in = dict(head)
                    for vn_t in t_all:
                        if vn_t in pure_int_vars:
                            b_in[vn_t] = r_iv if vn_t == tname else _TOP
                    for vn, f_iv in fixed_accs.items():
                        b_in[vn] = f_iv
                    for dk, f_iv in fixed_dps.items():
                        b_in[dk] = f_iv
                    for dk in unfixed_dp_keys:
                        b_in[dk] = _TOP
                    _run_stmts(st.body, b_in, True, True)
                cur = _join_env(head, all_brk)
                continue
            return None, None, None
        return cur, brk, cont

    init_env = {v: _TOP for v in pure_int_vars}
    for p in int_params:
        init_env[p] = (-param_bound, param_bound)
    _run_stmts(func_def.body, init_env, False, True)

    newly_safe: Set[Tuple[int, int]] = set()
    for loc, is_ok in op_bounds.items():
        if is_ok:
            newly_safe.add(loc)
    newly_inbounds: Set[Tuple[str, int, int]] = {sloc for sloc, is_ok in inbounds_map.items() if is_ok}
    if out_inbounds_slices is not None:
        out_inbounds_slices.update(newly_inbounds)
    nonneg_slices = {loc for loc, is_ok in slice_bounds.items() if is_ok}
    if len(int_params) == 0 and allow_zero_int_params:
        if not newly_safe and not newly_inbounds:
            return None
        return ([], [], newly_safe, nonneg_slices)
    # Only enable entry guard if at least one loop op was NOT statically bounded by base_ivs
    if not newly_safe:
        return None
    need_guard = False
    for node in fast_walk(body_mod):
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
            loc = (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))
            if loc in newly_safe and eval_int_interval(node, base_ivs, pure_int_vars) is None:
                need_guard = True
                break
    if not need_guard:
        return None
    if out_exact_slices is not None and nonneg_slices:
        len_aliases: Dict[str, str] = {
            lv: f"@len:{sn}" for sn, lvs in single_len_vars.items() for lv in lvs
        }

        def _rel_tok(e: Optional[ast.AST]) -> Optional[str]:
            if e is None:
                return None
            c = _is_exact_int_const(e)
            if c == 0:
                return "@0"
            if isinstance(e, ast.Name) and e.id in pure_int_vars:
                return e.id
            if (
                isinstance(e, ast.Call)
                and isinstance(e.func, ast.Name)
                and e.func.id == "len"
                and len(e.args) == 1
                and isinstance(e.args[0], ast.Name)
                and e.args[0].id in single_len_vars
            ):
                return f"@len:{e.args[0].id}"
            return None

        def _close_rels(edges: Set[Tuple[str, str]], e_map: Dict[str, Tuple[Optional[int], Optional[int]]]) -> FrozenSet[Tuple[str, str]]:
            cl: Set[Tuple[str, str]] = set(edges)
            for vn, (vlo, vhi) in e_map.items():
                if vlo is not None and vlo >= 0:
                    cl.add(("@0", vn))
                if vhi is not None and vhi <= 0:
                    cl.add((vn, "@0"))
            for sn in single_len_vars:
                lsym = f"@len:{sn}"
                cl.add(("@0", lsym))
            adj: Dict[str, Set[str]] = {}
            nodes: Set[str] = set()
            for u, v in cl:
                adj.setdefault(u, set()).add(v)
                nodes.add(u)
                nodes.add(v)
            for k in nodes:
                k_out = adj.get(k)
                if not k_out:
                    continue
                for u in nodes:
                    u_out = adj.get(u)
                    if u_out and k in u_out:
                        u_out.update(k_out)
            return frozenset((u, v) for u, vs in adj.items() for v in vs if u != v)

        def _join_rel_state(s1, s2):
            if s1 is None:
                return s2
            if s2 is None:
                return s1
            e1, r1 = s1
            e2, r2 = s2
            je = _join_env(e1, e2)
            assert je is not None
            return (je, _close_rels(set(r1 & r2), je))

        def _add_cond_edges(edges: Set[Tuple[str, str]], cond: ast.expr, w_true: bool) -> None:
            if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
                _add_cond_edges(edges, cond.operand, not w_true)
                return
            if isinstance(cond, ast.BoolOp):
                if (isinstance(cond.op, ast.And) and w_true) or (isinstance(cond.op, ast.Or) and not w_true):
                    for v in cond.values:
                        _add_cond_edges(edges, v, w_true)
                return
            if isinstance(cond, ast.Compare) and len(cond.ops) == 1:
                op = cond.ops[0]
                if not w_true:
                    flip = {
                        ast.Lt: ast.GtE, ast.LtE: ast.Gt,
                        ast.Gt: ast.LtE, ast.GtE: ast.Lt,
                        ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
                    }.get(type(op))
                    if flip is None:
                        return
                    op = flip()
                lt = _rel_tok(cond.left)
                rt = _rel_tok(cond.comparators[0])
                if lt and rt:
                    if isinstance(op, (ast.Lt, ast.LtE)):
                        edges.add((lt, rt))
                    elif isinstance(op, (ast.Gt, ast.GtE)):
                        edges.add((rt, lt))
                    elif isinstance(op, ast.Eq):
                        edges.add((lt, rt))
                        edges.add((rt, lt))

        def _narrow_rs(st, cond: ast.expr, w_true: bool):
            if st is None:
                return None
            ev, rels = st
            nev = _narrow(ev, cond, w_true)
            if nev is None:
                return None
            edges = set(rels)
            _add_cond_edges(edges, cond, w_true)
            return (nev, _close_rels(edges, nev))

        exact_map: Dict[Tuple[int, int], bool] = {}

        def _record_slices(expr: Optional[ast.AST], st) -> None:
            if expr is None or st is None:
                return
            ev, rels = st
            if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Slice) and expr.slice.step is None:
                loc = (getattr(expr, "lineno", -1), getattr(expr, "col_offset", -1))
                if loc in nonneg_slices and isinstance(expr.value, ast.Name) and expr.value.id in single_len_vars:
                    lsym = f"@len:{expr.value.id}"
                    lo_n, hi_n = expr.slice.lower, expr.slice.upper
                    utok = lsym if hi_n is None else _rel_tok(hi_n)
                    hi_ok = utok is not None and (utok == lsym or (utok, lsym) in rels)
                    lo_ok = False
                    if hi_ok and utok is not None:
                        if lo_n is None or _is_exact_int_const(lo_n) == 0:
                            lo_ok = True
                        else:
                            lc = _is_exact_int_const(lo_n)
                            if lc is not None and lc > 0:
                                u_iv = _eval_bounded(hi_n, ev) if hi_n is not None else (0, None)
                                lo_ok = utok != lsym and u_iv[0] is not None and u_iv[0] >= lc
                            else:
                                ltok = _rel_tok(lo_n)
                                if ltok is not None:
                                    l_iv = ev.get(ltok, _TOP)
                                    nonneg_ok = ("@0", ltok) in rels or (l_iv[0] is not None and l_iv[0] >= 0)
                                    le_hi_ok = (ltok == utok) or ((ltok, utok) in rels)
                                    lo_ok = nonneg_ok and le_hi_ok
                    exact_map[loc] = exact_map.get(loc, True) and lo_ok
            for ch in fast_iter_children(expr):
                _record_slices(ch, st)

        def _assign_rs(old_ev, new_ev, rels, tgt: str, rhs: Optional[ast.expr]):
            edges = {(u, v) for (u, v) in rels if u != tgt and v != tgt}
            if tgt in len_aliases:
                ls = len_aliases[tgt]
                edges.add((tgt, ls))
                edges.add((ls, tgt))
            elif rhs is not None and tgt in pure_int_vars:
                if isinstance(rhs, ast.Name) and rhs.id in pure_int_vars:
                    edges.add((rhs.id, tgt))
                    edges.add((tgt, rhs.id))
                elif isinstance(rhs, ast.BinOp) and isinstance(rhs.left, ast.Name) and rhs.left.id in pure_int_vars:
                    w_iv = _eval_bounded(rhs, old_ev)
                    src_n = rhs.left.id
                    if w_iv[0] is not None and w_iv[1] is not None and -_SAFE <= w_iv[0] and w_iv[1] <= _SAFE:
                        r_iv = _eval_bounded(rhs.right, old_ev)
                        is_le_old = (
                            (isinstance(rhs.op, ast.Sub) and r_iv[0] is not None and r_iv[0] >= 0)
                            or (isinstance(rhs.op, ast.Add) and r_iv[1] is not None and r_iv[1] <= 0)
                        )
                        is_ge_old = (
                            (isinstance(rhs.op, ast.Add) and r_iv[0] is not None and r_iv[0] >= 0)
                            or (isinstance(rhs.op, ast.Sub) and r_iv[1] is not None and r_iv[1] <= 0)
                        )
                        if src_n == tgt:
                            if is_ge_old:
                                edges.update((u, tgt) for (u, v) in rels if v == tgt and u != tgt)
                            if is_le_old:
                                edges.update((tgt, w) for (u, w) in rels if u == tgt and w != tgt)
                        else:
                            if is_ge_old:
                                edges.add((src_n, tgt))
                            if is_le_old:
                                edges.add((tgt, src_n))
                elif isinstance(rhs, ast.Call) and isinstance(rhs.func, ast.Name) and rhs.func.id in ("min", "max") and len(rhs.args) == 2:
                    t0, t1 = _rel_tok(rhs.args[0]), _rel_tok(rhs.args[1])
                    if t0 and t1:
                        if rhs.func.id == "min":
                            edges.add((tgt, t0))
                            edges.add((tgt, t1))
                        else:
                            edges.add((t0, tgt))
                            edges.add((t1, tgt))
            return _close_rels(edges, new_ev)

        def _run_rs(stmts: List[ast.stmt], state, record: bool):
            cur = state
            brk = None
            cont = None
            for st in stmts:
                if cur is None:
                    break
                ev, rels = cur
                if isinstance(st, ast.Pass):
                    continue
                if isinstance(st, ast.Break):
                    brk = _join_rel_state(brk, cur)
                    cur = None
                    continue
                if isinstance(st, ast.Continue):
                    cont = _join_rel_state(cont, cur)
                    cur = None
                    continue
                if isinstance(st, (ast.Return, ast.Raise)):
                    if record and isinstance(st, ast.Return):
                        _record_slices(st.value, cur)
                    cur = None
                    continue
                if isinstance(st, ast.Expr):
                    if record:
                        _record_slices(st.value, cur)
                    continue
                if isinstance(st, ast.Assert):
                    if record:
                        _record_slices(st.test, cur)
                    cur = _narrow_rs(cur, st.test, True)
                    continue
                if isinstance(st, (ast.Assign, ast.AnnAssign)):
                    rhs = st.value
                    if isinstance(st, ast.AnnAssign) and rhs is None:
                        continue
                    ts = (
                        [st.target] if (isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name))
                        else ([t for t in st.targets if isinstance(t, ast.Name)] if isinstance(st, ast.Assign) and all(isinstance(t, ast.Name) for t in st.targets) else [])
                    )
                    if record:
                        _record_slices(rhs, cur)
                    nev = dict(ev)
                    val_iv = _eval_bounded(rhs, ev) if rhs is not None else _TOP
                    if not ts:
                        new_r = rels
                        for t in _target_names(st):
                            if t in pure_int_vars:
                                nev[t] = _TOP
                            new_r = {(u, v) for (u, v) in new_r if u != t and v != t}
                        cur = (nev, _close_rels(set(new_r), nev))
                    else:
                        new_r = rels
                        for t in ts:
                            if t.id in pure_int_vars:
                                nev[t.id] = val_iv
                                new_r = _assign_rs(ev, nev, new_r, t.id, rhs)
                        cur = (nev, _close_rels(set(new_r), nev))
                    continue
                if isinstance(st, ast.AugAssign):
                    if record:
                        _record_slices(st.value, cur)
                    nev = dict(ev)
                    if isinstance(st.target, ast.Name) and st.target.id in pure_int_vars:
                        fake = ast.BinOp(left=ast.Name(id=st.target.id, ctx=ast.Load()), op=st.op, right=st.value)
                        nev[st.target.id] = _eval_bounded(fake, ev)
                        new_r = _assign_rs(ev, nev, rels, st.target.id, fake)
                        cur = (nev, new_r)
                    else:
                        new_r = rels
                        for t in _target_names(st):
                            if t in pure_int_vars:
                                nev[t] = _TOP
                            new_r = {(u, v) for (u, v) in new_r if u != t and v != t}
                        cur = (nev, _close_rels(set(new_r), nev))
                    continue
                if isinstance(st, ast.If):
                    if record:
                        _record_slices(st.test, cur)
                    t_ft, t_b, t_c = _run_rs(st.body, _narrow_rs(cur, st.test, True), record)
                    f_ft, f_b, f_c = _run_rs(st.orelse, _narrow_rs(cur, st.test, False), record)
                    cur = _join_rel_state(t_ft, f_ft)
                    brk = _join_rel_state(brk, _join_rel_state(t_b, f_b))
                    cont = _join_rel_state(cont, _join_rel_state(t_c, f_c))
                    continue
                if isinstance(st, ast.While):
                    if st.orelse:
                        return None, None, None
                    head = cur
                    all_brk = None
                    for it in range(8):
                        b_ft, b_b, b_c = _run_rs(st.body, _narrow_rs(head, st.test, True), False)
                        all_brk = _join_rel_state(all_brk, b_b)
                        nxt = _join_rel_state(cur, _join_rel_state(b_ft, b_c))
                        if it >= 3 and nxt is not None and head is not None:
                            nev_w = dict(nxt[0])
                            for k in list(nev_w.keys()):
                                olo, ohi = head[0].get(k, _TOP)
                                nlo, nhi = nev_w[k]
                                wlo = None if (olo is None or (nlo is not None and nlo < olo)) else nlo
                                whi = None if (ohi is None or (nhi is not None and nhi > ohi)) else nhi
                                nev_w[k] = (wlo, whi)
                            nxt = (nev_w, _close_rels(set(nxt[1]), nev_w))
                        if nxt == head:
                            break
                        head = nxt
                    else:
                        top_e = {k: _TOP for k in pure_int_vars}
                        head = (top_e, _close_rels(set(), top_e))
                    if record:
                        _record_slices(st.test, head)
                        _run_rs(st.body, _narrow_rs(head, st.test, True), True)
                    cur = _join_rel_state(_narrow_rs(head, st.test, False), all_brk)
                    continue
                if isinstance(st, ast.For):
                    if st.orelse:
                        return None, None, None
                    t_all = [s.id for s in fast_walk(st.target) if isinstance(s, ast.Name)]
                    tname = st.target.id if isinstance(st.target, ast.Name) else None
                    head = cur
                    all_brk = None
                    for it in range(6):
                        h_ev, h_r = head
                        b_ev = dict(h_ev)
                        b_r = set(h_r)
                        r_iv = _TOP
                        for vn_t in t_all:
                            if vn_t in pure_int_vars:
                                b_ev[vn_t] = r_iv if vn_t == tname else _TOP
                                b_r = {(u, v) for (u, v) in b_r if u != vn_t and v != vn_t}
                        if tname is not None and isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                            rargs = st.iter.args
                            if len(rargs) == 1:
                                s_iv = _eval_bounded(rargs[0], h_ev)
                                r_iv = (0, (s_iv[1] - 1) if s_iv[1] is not None else None)
                                ut = _rel_tok(rargs[0])
                                if tname in pure_int_vars:
                                    b_ev[tname] = r_iv
                                    if ut:
                                        b_r.add((tname, ut))
                            elif len(rargs) == 2:
                                s_iv = _eval_bounded(rargs[0], h_ev)
                                e_iv = _eval_bounded(rargs[1], h_ev)
                                r_iv = (s_iv[0], (e_iv[1] - 1) if e_iv[1] is not None else None)
                                lt, ut = _rel_tok(rargs[0]), _rel_tok(rargs[1])
                                if tname in pure_int_vars:
                                    b_ev[tname] = r_iv
                                    if lt:
                                        b_r.add((lt, tname))
                                    if ut:
                                        b_r.add((tname, ut))
                        b_ft, b_b, b_c = _run_rs(st.body, (b_ev, _close_rels(b_r, b_ev)), False)
                        all_brk = _join_rel_state(all_brk, b_b)
                        nxt = _join_rel_state(cur, _join_rel_state(b_ft, b_c))
                        if it >= 3 and nxt is not None and head is not None:
                            nev_w = dict(nxt[0])
                            for k in list(nev_w.keys()):
                                olo, ohi = head[0].get(k, _TOP)
                                nlo, nhi = nev_w[k]
                                wlo = None if (olo is None or (nlo is not None and nlo < olo)) else nlo
                                whi = None if (ohi is None or (nhi is not None and nhi > ohi)) else nhi
                                nev_w[k] = (wlo, whi)
                            nxt = (nev_w, _close_rels(set(nxt[1]), nev_w))
                        if nxt == head:
                            break
                        head = nxt
                    else:
                        top_e = {k: _TOP for k in pure_int_vars}
                        head = (top_e, _close_rels(set(), top_e))
                    if record:
                        h_ev, h_r = head
                        b_ev = dict(h_ev)
                        b_r = set(h_r)
                        r_iv = _TOP
                        for vn_t in t_all:
                            if vn_t in pure_int_vars:
                                b_ev[vn_t] = _TOP
                                b_r = {(u, v) for (u, v) in b_r if u != vn_t and v != vn_t}
                        if tname is not None and isinstance(st.iter, ast.Call) and isinstance(st.iter.func, ast.Name) and st.iter.func.id == "range":
                            rargs = st.iter.args
                            if len(rargs) == 1:
                                s_iv = _eval_bounded(rargs[0], h_ev)
                                r_iv = (0, (s_iv[1] - 1) if s_iv[1] is not None else None)
                                ut = _rel_tok(rargs[0])
                                if tname in pure_int_vars:
                                    b_ev[tname] = r_iv
                                    if ut:
                                        b_r.add((tname, ut))
                            elif len(rargs) == 2:
                                s_iv = _eval_bounded(rargs[0], h_ev)
                                e_iv = _eval_bounded(rargs[1], h_ev)
                                r_iv = (s_iv[0], (e_iv[1] - 1) if e_iv[1] is not None else None)
                                lt, ut = _rel_tok(rargs[0]), _rel_tok(rargs[1])
                                if tname in pure_int_vars:
                                    b_ev[tname] = r_iv
                                    if lt:
                                        b_r.add((lt, tname))
                                    if ut:
                                        b_r.add((tname, ut))
                        _run_rs(st.body, (b_ev, _close_rels(b_r, b_ev)), True)
                    cur = _join_rel_state(head, all_brk)
                    continue
                return None, None, None
            return cur, brk, cont

        init_rs = (init_env, _close_rels(set(), init_env))
        _run_rs(func_def.body, init_rs, True)
        out_exact_slices.update(loc for loc, ok in exact_map.items() if ok)
    return (int_params, seq_params, newly_safe, nonneg_slices)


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
    size_mutated_vars: Set[str] = set()
    arg_passed_vars: Set[str] = set()
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    for st in fast_walk(body_mod):
        if isinstance(st, ast.Call):
            if isinstance(st.func, ast.Attribute) and isinstance(st.func.value, ast.Name):
                if st.func.attr in ("append", "clear"):
                    mutated_vars.add(st.func.value.id)
                if st.func.attr in ("append", "clear", "extend", "insert", "pop", "remove"):
                    size_mutated_vars.add(st.func.value.id)
            is_len_call = isinstance(st.func, ast.Name) and st.func.id == "len"
            if not is_len_call:
                for ca in st.args:
                    if isinstance(ca, ast.Name):
                        arg_passed_vars.add(ca.id)
                for kw in st.keywords:
                    if isinstance(kw.value, ast.Name):
                        arg_passed_vars.add(kw.value.id)
        elif isinstance(st, ast.Subscript) and isinstance(st.ctx, ast.Store):
            if isinstance(st.value, ast.Name):
                # Subscript assignment doesn't change list length, only content
                pass

    for name, py_t, _, elem_t in args:
        if (py_t == "str" or elem_t is not None) and name not in mutated_vars and name not in size_mutated_vars:
            ro_seqs.add(name)

    reassigned_vars: Set[str] = set()
    assign_counts: Dict[str, int] = {}
    for st in fast_walk(body_mod):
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
    for st in fast_walk(body_mod):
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
                                for x in fast_walk(body_mod)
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

    def _extract_repeat_len(e: ast.expr):
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Mult):
            cnt_n: Optional[ast.expr] = None
            if isinstance(e.left, ast.List) and len(e.left.elts) == 1:
                cnt_n = e.right
            elif isinstance(e.right, ast.List) and len(e.right.elts) == 1:
                cnt_n = e.left
            if cnt_n is not None:
                c_fix = _is_exact_int_const(cnt_n)
                if c_fix is not None:
                    return ("fixed", max(0, c_fix))
                if isinstance(cnt_n, ast.Name) and cnt_n.id in pure_int_vars and cnt_n.id not in reassigned_vars:
                    return ("plus", (cnt_n.id, 0))
                if isinstance(cnt_n, ast.BinOp) and isinstance(cnt_n.op, ast.Add):
                    c_r = _is_exact_int_const(cnt_n.right)
                    c_l = _is_exact_int_const(cnt_n.left)
                    if isinstance(cnt_n.left, ast.Name) and cnt_n.left.id in pure_int_vars and cnt_n.left.id not in reassigned_vars and c_r is not None and -1024 <= c_r <= 1024:
                        return ("plus", (cnt_n.left.id, c_r))
                    if isinstance(cnt_n.right, ast.Name) and cnt_n.right.id in pure_int_vars and cnt_n.right.id not in reassigned_vars and c_l is not None and -1024 <= c_l <= 1024:
                        return ("plus", (cnt_n.right.id, c_l))
                if isinstance(cnt_n, ast.BinOp) and isinstance(cnt_n.op, ast.Sub):
                    c_r = _is_exact_int_const(cnt_n.right)
                    if isinstance(cnt_n.left, ast.Name) and cnt_n.left.id in pure_int_vars and cnt_n.left.id not in reassigned_vars and c_r is not None and -1024 <= -c_r <= 1024:
                        return ("plus", (cnt_n.left.id, -c_r))
        elif isinstance(e, ast.List) and not any(isinstance(el, ast.Starred) for el in e.elts):
            return ("fixed", len(e.elts))
        return None

    local_plus_seqs: Dict[str, Tuple[str, int]] = {}
    for st in func_def.body:
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            v = st.targets[0].id
            rhs_v: Optional[ast.expr] = st.value
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            v = st.target.id
            rhs_v = st.value
        else:
            v = ""
            rhs_v = None
        if v and rhs_v is not None:
            if v not in reassigned_vars and isinstance(rhs_v, ast.Call) and isinstance(rhs_v.func, ast.Name) and rhs_v.func.id == "len":
                if len(rhs_v.args) == 1 and isinstance(rhs_v.args[0], ast.Name) and rhs_v.args[0].id in ro_seqs:
                    seq_len_vars.setdefault(v, set()).add(rhs_v.args[0].id)
            elif (
                assign_counts.get(v, 0) == 1
                and v not in reassigned_vars
                and v not in size_mutated_vars
                and v not in arg_passed_vars
            ):
                rep_info = _extract_repeat_len(rhs_v)
                if rep_info is not None:
                    r_kind, r_val = rep_info
                    ro_seqs.add(v)
                    eq_len_groups.setdefault(v, {v})
                    if r_kind == "fixed":
                        fixed_seq_lens[v] = r_val
                    else:
                        local_plus_seqs[v] = r_val
        if isinstance(st, ast.If) and _always_exits(st.body) and not st.orelse:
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

    plus_len_seqs: Dict[str, Tuple[str, int]] = dict(local_plus_seqs)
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
    fn_nodes_map: Dict[str, List[ast.AST]] = {fn.name: fast_walk(fn) for fn in all_nodes}
    func_pystr_params: Dict[str, Set[int]] = {}
    for fn in all_nodes:
        ps: Set[int] = set()
        fn_nodes = fn_nodes_map[fn.name]
        sub_names = {
            n.value.id for n in fn_nodes
            if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name)
        }
        for idx, arg in enumerate(fn.args.args):
            if arg.annotation and arg.arg in sub_names:
                _, m_t, _ = parse_type_annotation(arg.annotation)
                if m_t == "String":
                    ps.add(idx)
        func_pystr_params[fn.name] = ps

    # Fixed-point propagate _PyStr params to callers that pass their own str param into _PyStr callee slots
    for _ in range(len(all_nodes) + 1):
        changed = False
        for fn in all_nodes:
            arg_idx_by_name = {a.arg: i for i, a in enumerate(fn.args.args)}
            for node in fn_nodes_map[fn.name]:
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
        body_nodes: Optional[List[ast.AST]] = None
        parent_map: Optional[Dict[int, ast.AST]] = None
        for arg_idx, arg in enumerate(fn.args.args):
            if not arg.annotation:
                continue
            py_t, _, elem_t = parse_type_annotation(arg.annotation)
            if py_t != "list[str]" or elem_t != "str":
                continue
            if arg_idx in ret_set or not borrowed_list_is_read_only(fn, arg.arg):
                continue

            if body_nodes is None:
                body_nodes, parent_map = fast_walk_with_parents(body_mod)

            # Track local vars holding an element from arg.arg: `cand = candidates[i]`
            item_vars: Set[str] = set()
            ok = True
            for node in body_nodes:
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
            assert parent_map is not None
            for node in body_nodes:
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
    st_type = type(stmt)
    if st_type is _AST_CONST_TYPE:
        return set()
    if st_type is ast.Name:
        return {stmt.id} if isinstance(stmt.ctx, ast.Store) else set()  # type: ignore[attr-defined]
    names: Set[str] = set()
    stack: List[ast.AST] = [stmt]
    ast_cls = _AST_NODE_CLS
    concrete = _CONCRETE_AST_TYPES
    zero_t = _ZERO_FIELD_AST_TYPES
    const_t = _AST_CONST_TYPE
    const_prims = _AST_CONST_PRIMS
    while stack:
        node = stack.pop()
        ct = type(node)
        if ct is const_t and type(node.value) in const_prims:  # type: ignore[attr-defined]
            continue
        if ct in zero_t:
            continue
        if ct is ast.Name:
            if isinstance(node.ctx, ast.Store):  # type: ignore[attr-defined]
                names.add(node.id)  # type: ignore[attr-defined]
            continue
        if ct is ast.AugAssign and isinstance(node.target, ast.Name):  # type: ignore[attr-defined]
            names.add(node.target.id)  # type: ignore[attr-defined]
        elif ct is ast.Delete:
            for tgt in node.targets:  # type: ignore[attr-defined]
                if isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                    names.add(tgt.value.id)
                elif isinstance(tgt, ast.Name):
                    names.add(tgt.id)
        d = node.__dict__
        for f in node._fields:
            val = d.get(f)
            if val is None:
                continue
            vt = type(val)
            if vt in concrete:
                stack.append(val)
            elif vt is list:
                for item in val:
                    if type(item) in concrete or isinstance(item, ast_cls):
                        stack.append(item)
            elif vt not in const_prims and isinstance(val, ast_cls):
                stack.append(val)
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
    expr_nodes, parent_map = fast_walk_with_parents(expr)
    counts: Dict[Tuple[str, str], Tuple[int, ast.expr]] = {}
    for node in expr_nodes:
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
        n.id for n in fast_walk(init_bound_expr) if isinstance(n, ast.Name)
    }
    post_mod = ast.Module(body=func_def.body[init_loop_idx + 1 :], type_ignores=[])
    for n in fast_walk(post_mod):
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
        for n in fast_walk(func_def.body[idx]):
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
                            for sub in fast_walk(b if isinstance(b, ast.AugAssign) else b.targets[0])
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
            for sub in fast_walk(row_st):
                if isinstance(sub, (ast.AnnAssign, ast.Assign)):
                    tgt = sub.target if isinstance(sub, ast.AnnAssign) else sub.targets[0]
                    if isinstance(tgt, ast.Name) and sub.value is not None:
                        c = _is_exact_int_const(sub.value)
                        if c is not None and 0 <= c <= 16:
                            small_cost_vars.add(tgt.id)
            for sub in fast_walk(row_st):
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


def analyze_edit_distance_dp(
    func_def: ast.FunctionDef,
    dp_plan: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    Detect canonical unit-cost Wagner-Fischer Levenshtein edit-distance DP over two
    immutable `str` parameters, enabling exact Myers bit-parallel execution for ASCII
    inputs when `1 <= min(len(s1), len(s2)) <= 64`.
    """
    if not dp_plan or not dp_plan.get("stack_safe"):
        return None
    if len(dp_plan["list_vars"]) != 2 or len(dp_plan["swap_loops"]) != 1:
        return None
    prev_var, curr_var = next(iter(dp_plan["swap_loops"].values()))
    if prev_var == curr_var:
        return None
    init_idx = dp_plan["init_loop_idx"]
    outer_idx = dp_plan["outer_row_loop_idx"]
    if outer_idx != init_idx + 1:
        return None

    # Trailing statements after outer_loop must be a single `return prev[n]`
    tail_after = func_def.body[outer_idx + 1 :]
    if len(tail_after) != 1 or not isinstance(tail_after[0], ast.Return):
        return None
    ret_val = tail_after[0].value
    if not (
        isinstance(ret_val, ast.Subscript)
        and isinstance(ret_val.value, ast.Name)
        and ret_val.value.id == prev_var
        and not isinstance(ret_val.slice, ast.Slice)
    ):
        return None

    str_params: Set[str] = set()
    for arg in func_def.args.args:
        if arg.annotation is not None and ast.unparse(arg.annotation).strip() == "str":
            str_params.add(arg.arg)
    if len(str_params) < 2:
        return None

    body_mutated = collect_assigned_names(ast.Module(body=func_def.body, type_ignores=[]))
    tail_mutated = collect_assigned_names(ast.Module(body=func_def.body[init_idx:], type_ignores=[]))
    pre_assign_counts: Dict[str, int] = {}
    for st_p in func_def.body[:init_idx]:
        for vn in collect_assigned_names(st_p):
            pre_assign_counts[vn] = pre_assign_counts.get(vn, 0) + 1
    ro_str_params = {p for p in str_params if p not in body_mutated}
    if len(ro_str_params) < 2:
        return None

    # Verify init loop: prev.append(iv), curr.append(0)
    init_loop = func_def.body[init_idx]
    assert isinstance(init_loop, ast.For) and isinstance(init_loop.target, ast.Name)
    init_iv = init_loop.target.id
    init_map: Dict[str, ast.expr] = {}
    for b in init_loop.body:
        assert isinstance(b, ast.Expr) and isinstance(b.value, ast.Call)
        assert isinstance(b.value.func, ast.Attribute) and isinstance(b.value.func.value, ast.Name)
        init_map[b.value.func.value.id] = b.value.args[0]
    p_init = init_map.get(prev_var)
    c_init = init_map.get(curr_var)
    if not (isinstance(p_init, ast.Name) and p_init.id == init_iv and _is_exact_int_const(c_init) == 0):
        return None

    # Track `var = len(str_param)` assigned cleanly before init_idx and never mutated
    len_locals: Dict[str, str] = {}
    for st in func_def.body[:init_idx]:
        if isinstance(st, (ast.AnnAssign, ast.Assign)):
            tgt = st.target if isinstance(st, ast.AnnAssign) else (st.targets[0] if len(st.targets) == 1 else None)
            val = st.value
            if (
                isinstance(tgt, ast.Name)
                and tgt.id not in tail_mutated
                and pre_assign_counts.get(tgt.id, 0) == 1
                and isinstance(val, ast.Call)
                and isinstance(val.func, ast.Name)
                and val.func.id == "len"
                and not val.keywords
                and len(val.args) == 1
                and isinstance(val.args[0], ast.Name)
                and val.args[0].id in ro_str_params
            ):
                len_locals[tgt.id] = val.args[0].id

    def _as_str_len_expr(expr: ast.expr) -> Optional[Tuple[str, ast.expr]]:
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "len"
            and not expr.keywords
            and len(expr.args) == 1
            and isinstance(expr.args[0], ast.Name)
            and expr.args[0].id in ro_str_params
        ):
            return expr.args[0].id, expr
        if isinstance(expr, ast.Name) and expr.id in len_locals:
            return len_locals[expr.id], expr
        return None

    def _extract_plus1_len(expr: Optional[ast.expr]) -> Optional[Tuple[str, ast.expr]]:
        if not isinstance(expr, ast.BinOp) or not isinstance(expr.op, ast.Add):
            return None
        if _is_exact_int_const(expr.right) == 1:
            return _as_str_len_expr(expr.left)
        if _is_exact_int_const(expr.left) == 1:
            return _as_str_len_expr(expr.right)
        return None

    row_spec = _extract_plus1_len(dp_plan["outer_row_bound"])
    col_spec = _extract_plus1_len(dp_plan["bound_expr"])
    if row_spec is None or col_spec is None:
        return None
    s1_param, m_expr = row_spec
    s2_param, n_expr = col_spec
    if s1_param == s2_param:
        return None

    ret_sl = _as_str_len_expr(ret_val.slice)
    if ret_sl is None or ret_sl[0] != s2_param:
        return None

    outer_loop = func_def.body[outer_idx]
    assert isinstance(outer_loop, ast.For) and isinstance(outer_loop.target, ast.Name)
    i_var = outer_loop.target.id

    def _is_var_minus1(expr: ast.expr, v: str) -> bool:
        return (
            isinstance(expr, ast.BinOp)
            and isinstance(expr.op, ast.Sub)
            and isinstance(expr.left, ast.Name)
            and expr.left.id == v
            and _is_exact_int_const(expr.right) == 1
        )

    def _is_idx_var_minus1(expr: ast.expr, seq_name: str, iv: str) -> bool:
        return (
            isinstance(expr, ast.Subscript)
            and isinstance(expr.value, ast.Name)
            and expr.value.id == seq_name
            and _is_var_minus1(expr.slice, iv)
        )

    def _is_subscript_var(expr: ast.expr, list_name: str, idx_kind: str, iv: str) -> bool:
        if not (isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Name) and expr.value.id == list_name):
            return False
        if idx_kind == "exact":
            return isinstance(expr.slice, ast.Name) and expr.slice.id == iv
        return _is_var_minus1(expr.slice, iv)

    # body[0] must be `curr[0] = i_var`
    b0 = outer_loop.body[0]
    if not (
        isinstance(b0, ast.Assign)
        and len(b0.targets) == 1
        and isinstance(b0.targets[0], ast.Subscript)
        and isinstance(b0.targets[0].value, ast.Name)
        and b0.targets[0].value.id == curr_var
        and _is_exact_int_const(b0.targets[0].slice) == 0
        and isinstance(b0.value, ast.Name)
        and b0.value.id == i_var
    ):
        return None

    # Locate the single inner `for` before trailing swap
    inner_idxs = [k for k in range(1, len(outer_loop.body) - 1) if isinstance(outer_loop.body[k], ast.For)]
    if len(inner_idxs) != 1:
        return None
    inner_idx = inner_idxs[0]
    inner_loop = outer_loop.body[inner_idx]
    assert isinstance(inner_loop, ast.For)
    if inner_loop.orelse or not isinstance(inner_loop.target, ast.Name):
        return None
    if not (
        isinstance(inner_loop.iter, ast.Call)
        and isinstance(inner_loop.iter.func, ast.Name)
        and inner_loop.iter.func.id == "range"
        and not inner_loop.iter.keywords
        and len(inner_loop.iter.args) == 2
        and _is_exact_int_const(inner_loop.iter.args[0]) == 1
        and ast.dump(inner_loop.iter.args[1]) == ast.dump(dp_plan["bound_expr"])
    ):
        return None
    j_var = inner_loop.target.id

    ch1_vars: Set[str] = set()
    min_vars: Set[str] = set()
    for st in outer_loop.body[1:inner_idx]:
        if isinstance(st, (ast.AnnAssign, ast.Assign)):
            tgt = st.target if isinstance(st, ast.AnnAssign) else (st.targets[0] if len(st.targets) == 1 else None)
            if not isinstance(tgt, ast.Name) or st.value is None:
                return None
            if isinstance(st.value, ast.Name) and st.value.id == i_var:
                min_vars.add(tgt.id)
            elif _is_idx_var_minus1(st.value, s1_param, i_var):
                ch1_vars.add(tgt.id)
            else:
                return None
        else:
            return None

    def _is_c1(expr: ast.expr) -> bool:
        return (isinstance(expr, ast.Name) and expr.id in ch1_vars) or _is_idx_var_minus1(expr, s1_param, i_var)

    def _is_c2(expr: ast.expr) -> bool:
        return _is_idx_var_minus1(expr, s2_param, j_var)

    def _is_char_eq_cmp(expr: ast.expr) -> bool:
        if not (isinstance(expr, ast.Compare) and len(expr.ops) == 1 and isinstance(expr.ops[0], ast.Eq)):
            return False
        lhs, rhs = expr.left, expr.comparators[0]
        return (_is_c1(lhs) and _is_c2(rhs)) or (_is_c2(lhs) and _is_c1(rhs))

    # Symbolically analyze inner_loop.body
    sym: Dict[str, Any] = {}

    def _eval_term(expr: ast.expr) -> Any:
        if isinstance(expr, ast.Name):
            return sym.get(expr.id)
        if _is_exact_int_const(expr) == 1:
            return ("const", 1)
        if _is_exact_int_const(expr) == 0:
            return ("const", 0)
        if isinstance(expr, ast.IfExp) and _is_char_eq_cmp(expr.test):
            if _is_exact_int_const(expr.body) == 0 and _is_exact_int_const(expr.orelse) == 1:
                return "eq_cost"
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            for a, b in ((expr.left, expr.right), (expr.right, expr.left)):
                if _is_subscript_var(a, prev_var, "exact", j_var) and _is_exact_int_const(b) == 1:
                    return "del"
                if _is_subscript_var(a, curr_var, "minus1", j_var) and _is_exact_int_const(b) == 1:
                    return "ins"
                if _is_subscript_var(a, prev_var, "minus1", j_var) and _eval_term(b) == "eq_cost":
                    return "sub"
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "min" and not expr.keywords and expr.args:
            tags: Set[str] = set()
            for a in expr.args:
                t = _eval_term(a)
                if t in ("del", "ins", "sub"):
                    tags.add(t)
                elif isinstance(t, tuple) and t[0] == "min_of":
                    tags |= t[1]
                else:
                    return None
            return ("min_of", frozenset(tags))
        return None

    wrote_curr_j = False
    val_var_name: Optional[str] = None
    saw_min_row = False
    min_row_var: Optional[str] = None

    for st in inner_loop.body:
        if isinstance(st, (ast.AnnAssign, ast.Assign)):
            tgt = st.target if isinstance(st, ast.AnnAssign) else (st.targets[0] if len(st.targets) == 1 else None)
            if tgt is None or st.value is None:
                return None
            if isinstance(tgt, ast.Name):
                t = _eval_term(st.value)
                if t is None:
                    return None
                if t in ("del", "ins", "sub"):
                    sym[tgt.id] = ("min_of", frozenset({t}))
                else:
                    sym[tgt.id] = t
                if tgt.id not in min_vars:
                    val_var_name = tgt.id
            elif _is_subscript_var(tgt, curr_var, "exact", j_var):
                t = _eval_term(st.value)
                if t != ("min_of", frozenset({"del", "ins", "sub"})):
                    return None
                wrote_curr_j = True
                if isinstance(st.value, ast.Name):
                    val_var_name = st.value.id
            else:
                return None
        elif isinstance(st, ast.If) and not st.orelse and len(st.body) == 1 and isinstance(st.body[0], ast.Assign):
            sub_a = st.body[0]
            if len(sub_a.targets) != 1 or not isinstance(sub_a.targets[0], ast.Name):
                return None
            dt = sub_a.targets[0].id
            dv = sub_a.value
            if _is_char_eq_cmp(st.test) and sym.get(dt) == ("const", 1) and _is_exact_int_const(dv) == 0:
                sym[dt] = "eq_cost"
            elif isinstance(st.test, ast.Compare) and len(st.test.ops) == 1 and isinstance(st.test.ops[0], (ast.Lt, ast.Gt)):
                cmp_l, cmp_r = st.test.left, st.test.comparators[0]
                if isinstance(st.test.ops[0], ast.Gt):
                    cmp_l, cmp_r = cmp_r, cmp_l
                # `if cand < cur: cur = cand`
                if isinstance(cmp_r, ast.Name) and cmp_r.id == dt and isinstance(dv, ast.Name) and dv.id == getattr(cmp_l, "id", None) or (
                    isinstance(cmp_r, ast.Name) and cmp_r.id == dt and ast.dump(cmp_l) == ast.dump(dv)
                ):
                    cand_sym = _eval_term(dv)
                    cur_sym = sym.get(dt)
                    if dt in min_vars and cur_sym is None and cand_sym == ("min_of", frozenset({"del", "ins", "sub"})):
                        saw_min_row = True
                        min_row_var = dt
                    elif (
                        isinstance(cur_sym, tuple)
                        and cur_sym[0] == "min_of"
                        and isinstance(cand_sym, tuple)
                        and cand_sym[0] == "min_of"
                    ):
                        sym[dt] = ("min_of", cur_sym[1] | cand_sym[1])
                    elif isinstance(cur_sym, tuple) and cur_sym[0] == "min_of" and cand_sym in ("del", "ins", "sub"):
                        sym[dt] = ("min_of", cur_sym[1] | {cand_sym})
                    else:
                        return None
                else:
                    return None
            else:
                return None
        else:
            return None

    if not wrote_curr_j:
        return None

    # Check post-inner statements before row swap: empty or `if min_row > max_dist: return max_dist + 1`
    post_inner = outer_loop.body[inner_idx + 1 : -1]
    max_dist_expr: Optional[ast.expr] = None
    if not post_inner:
        max_dist_expr = None
    elif (
        len(post_inner) == 1
        and saw_min_row
        and min_row_var is not None
        and isinstance(post_inner[0], ast.If)
        and not post_inner[0].orelse
        and len(post_inner[0].body) == 1
        and isinstance(post_inner[0].body[0], ast.Return)
        and isinstance(post_inner[0].test, ast.Compare)
        and len(post_inner[0].test.ops) == 1
        and isinstance(post_inner[0].test.ops[0], (ast.Gt, ast.Lt))
    ):
        tl, tr = post_inner[0].test.left, post_inner[0].test.comparators[0]
        if isinstance(post_inner[0].test.ops[0], ast.Lt):
            tl, tr = tr, tl
        if not (isinstance(tl, ast.Name) and tl.id == min_row_var):
            return None
        rv = post_inner[0].body[0].value
        if not (
            isinstance(rv, ast.BinOp)
            and isinstance(rv.op, ast.Add)
            and (
                (ast.dump(rv.left) == ast.dump(tr) and _is_exact_int_const(rv.right) == 1)
                or (ast.dump(rv.right) == ast.dump(tr) and _is_exact_int_const(rv.left) == 1)
            )
        ):
            return None
        tr_names = {n.id for n in fast_walk(tr) if isinstance(n, ast.Name)}
        outer_mut = collect_assigned_names(outer_loop)
        if tr_names & (outer_mut | {prev_var, curr_var, i_var, j_var, min_row_var}):
            return None
        max_dist_expr = tr
    else:
        return None

    return {
        "s1_param": s1_param,
        "s2_param": s2_param,
        "m_expr": m_expr,
        "n_expr": n_expr,
        "max_dist_expr": max_dist_expr,
    }


def analyze_ptr_simd_loop(
    for_node: ast.For,
    ptr_float_vars: Set[str],
    scalar_float_vars: Set[str],
    safe_elem_loops: Optional[Set[int]] = None,
    scalar_int_vars: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Recognize pure elementwise Float64 reduction (`acc += expr`), value extrema
    (`minval`/`maxval`), or index extrema (`argmin`/`argmax`) over `range(...)` or
    loop-local `for x in ptr_arr:` inside pointer-qualified functions for 4-wide
    `SIMD[DType.float64, 4]` codegen while preserving exact exception/order parity.
    """
    if not ptr_float_vars or for_node.orelse or not for_node.body:
        return None

    iter_arr: Optional[str] = None
    elem_var: Optional[str] = None
    iter_pairs: List[Tuple[str, str]] = []
    zip_strict: bool = False
    if (
        isinstance(for_node.target, ast.Name)
        and isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and len(for_node.iter.args) in (1, 2)
        and not for_node.iter.keywords
    ):
        ivar = for_node.target.id
        start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
        stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]
    elif (
        isinstance(for_node.target, ast.Name)
        and isinstance(for_node.iter, ast.Name)
        and for_node.iter.id in ptr_float_vars
        and (safe_elem_loops is None or id(for_node) in safe_elem_loops)
    ):
        iter_arr = for_node.iter.id
        elem_var = for_node.target.id
        iter_pairs = [(elem_var, iter_arr)]
        ivar = "_simd_idx"
        start_expr = ast.Constant(value=0)
        stop_expr = ast.Call(
            func=ast.Name(id="len", ctx=ast.Load()),
            args=[ast.Name(id=iter_arr, ctx=ast.Load())],
            keywords=[],
        )
    elif (
        isinstance(for_node.target, (ast.Tuple, ast.List))
        and isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "zip"
        and len(for_node.iter.args) >= 1
        and len(for_node.target.elts) == len(for_node.iter.args)
        and all(
            kw.arg == "strict" and isinstance(kw.value, ast.Constant) and type(kw.value.value) is bool
            for kw in for_node.iter.keywords
        )
        and (safe_elem_loops is None or id(for_node) in safe_elem_loops)
        and all(isinstance(el, ast.Name) for el in for_node.target.elts)
        and all(isinstance(arg, ast.Name) and arg.id in ptr_float_vars for arg in for_node.iter.args)
    ):
        elem_names = [el.id for el in for_node.target.elts]  # type: ignore[attr-defined]
        arr_names = [arg.id for arg in for_node.iter.args]  # type: ignore[attr-defined]
        if len(set(elem_names)) != len(elem_names):
            return None
        for kw in for_node.iter.keywords:
            if kw.arg == "strict" and isinstance(kw.value, ast.Constant):
                zip_strict = bool(kw.value.value)
        iter_pairs = list(zip(elem_names, arr_names))
        if len(iter_pairs) == 1:
            elem_var, iter_arr = iter_pairs[0]
        ivar = "_simd_idx"
        start_expr = ast.Constant(value=0)
        len_calls: List[ast.expr] = [
            ast.Call(
                func=ast.Name(id="len", ctx=ast.Load()),
                args=[ast.Name(id=aname, ctx=ast.Load())],
                keywords=[],
            )
            for aname in arr_names
        ]
        stop_expr = len_calls[0]
        for lc_call in len_calls[1:]:
            stop_expr = ast.Call(
                func=ast.Name(id="min", ctx=ast.Load()),
                args=[stop_expr, lc_call],
                keywords=[],
            )
    else:
        return None

    loop_mutated: Set[str] = set()
    for _bs in for_node.body:
        loop_mutated |= collect_assigned_names(_bs)
    elem_var_set = {ev for ev, _ in iter_pairs}
    if elem_var_set & loop_mutated:
        return None
    if elem_var_set & set(arr_names_set := {an for _, an in iter_pairs}):
        return None

    buf_offsets: Dict[str, Tuple[int, int]] = {}
    for _, an in iter_pairs:
        buf_offsets[an] = (0, 0)
    # Exclude any scalar mutated inside the loop until it is unconditionally assigned
    # in body[:-1]; prevents loop-carried recurrences (e.g. Kadane/EMA) from SIMDizing.
    loop_floats: Set[str] = (scalar_float_vars - loop_mutated) | elem_var_set
    sqrt_checks: List[ast.expr] = []
    log_checks: List[ast.expr] = []
    inv_div_vars: List[str] = []
    has_raising_math: List[bool] = [False]
    clamped_nonneg: Set[str] = set()
    clamped_unit: Set[str] = set()
    inv_int_vars: Set[str] = (set(scalar_int_vars) - loop_mutated - {ivar}) if scalar_int_vars else set()

    def _parse_ptr_sub(n: ast.Subscript) -> Optional[Tuple[str, int]]:
        if not isinstance(n.value, ast.Name) or n.value.id not in ptr_float_vars or isinstance(n.slice, ast.Slice):
            return None
        bname = n.value.id
        sl = n.slice
        off: Optional[int] = None
        if iter_arr is None:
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

    def _is_safe_cond_expr(cond: ast.expr) -> bool:
        if isinstance(cond, ast.Compare):
            if not cond.ops or len(cond.ops) != len(cond.comparators):
                return False
            if not all(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)) for op in cond.ops):
                return False
            return _is_safe_float_expr(cond.left, allow_raising=False) and all(
                _is_safe_float_expr(c, allow_raising=False) for c in cond.comparators
            )
        if isinstance(cond, ast.BoolOp) and isinstance(cond.op, (ast.And, ast.Or)) and cond.values:
            return all(_is_safe_cond_expr(v) for v in cond.values)
        if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
            return _is_safe_cond_expr(cond.operand)
        return False

    def _is_safe_float_expr(e: ast.expr, allow_raising: bool = True) -> bool:
        if isinstance(e, ast.Constant) and isinstance(e.value, (int, float)) and not isinstance(e.value, bool):
            return True
        if isinstance(e, ast.Name):
            return e.id in loop_floats
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd)):
            return _is_safe_float_expr(e.operand, allow_raising=allow_raising)
        if isinstance(e, ast.BinOp):
            if isinstance(e.op, (ast.Add, ast.Sub, ast.Mult)):
                return _is_safe_float_expr(e.left, allow_raising=allow_raising) and _is_safe_float_expr(e.right, allow_raising=allow_raising)
            if isinstance(e.op, ast.Div):
                # Allow division by non-zero finite constant OR invariant non-mutated scalar float
                if (
                    isinstance(e.right, ast.Constant)
                    and isinstance(e.right.value, (int, float))
                    and not isinstance(e.right.value, bool)
                    and float(e.right.value) != 0.0
                ):
                    return _is_safe_float_expr(e.left, allow_raising=allow_raising)
                if (
                    isinstance(e.right, ast.Name)
                    and e.right.id in scalar_float_vars
                    and e.right.id not in loop_mutated
                    and e.right.id not in elem_var_set
                ):
                    if not allow_raising:
                        return False
                    if e.right.id not in inv_div_vars:
                        inv_div_vars.append(e.right.id)
                    return _is_safe_float_expr(e.left, allow_raising=allow_raising)
                return False
            return False
        if isinstance(e, ast.Subscript):
            return _parse_ptr_sub(e) is not None
        if isinstance(e, ast.IfExp):
            if _is_safe_cond_expr(e.test):
                return _is_safe_float_expr(e.body, allow_raising=False) and _is_safe_float_expr(e.orelse, allow_raising=False)
            return False
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and not e.keywords:
            if e.func.id == "abs" and len(e.args) == 1:
                return _is_safe_float_expr(e.args[0], allow_raising=allow_raising)
            if e.func.id == "float" and len(e.args) == 1:
                a0 = e.args[0]
                if isinstance(a0, ast.Name) and a0.id in inv_int_vars:
                    return True
                return _is_safe_float_expr(a0, allow_raising=allow_raising)
            if e.func.id in ("min", "max") and len(e.args) == 2:
                return _is_safe_float_expr(e.args[0], allow_raising=allow_raising) and _is_safe_float_expr(e.args[1], allow_raising=allow_raising)
            return False
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and not e.keywords and isinstance(e.func.value, ast.Name) and e.func.value.id == "math":
            if e.func.attr in ("sin", "cos", "fabs") and len(e.args) == 1:
                return _is_safe_float_expr(e.args[0], allow_raising=allow_raising)
            if e.func.attr == "exp" and len(e.args) == 1:
                if not allow_raising:
                    return False
                has_raising_math[0] = True
                return _is_safe_float_expr(e.args[0], allow_raising=True)
            if e.func.attr == "log" and len(e.args) == 1:
                if not allow_raising or not _is_safe_float_expr(e.args[0], allow_raising=True):
                    return False
                has_raising_math[0] = True
                log_checks.append(e.args[0])
                return True
            if e.func.attr in ("atan2", "hypot") and len(e.args) == 2:
                if e.func.attr == "hypot":
                    if not allow_raising:
                        return False
                    has_raising_math[0] = True
                return _is_safe_float_expr(e.args[0], allow_raising=allow_raising) and _is_safe_float_expr(e.args[1], allow_raising=allow_raising)
            if e.func.attr == "sqrt" and len(e.args) == 1:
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
                if not is_clamped and not allow_raising:
                    return False
                if not _is_safe_float_expr(arg0, allow_raising=allow_raising):
                    return False
                if not is_clamped:
                    has_raising_math[0] = True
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

    def _match_sum_shape(st: ast.stmt) -> Optional[Tuple[str, str, ast.expr]]:
        if (
            isinstance(st, ast.AugAssign)
            and isinstance(st.target, ast.Name)
            and isinstance(st.op, (ast.Add, ast.Sub))
            and st.target.id in scalar_float_vars
        ):
            return (st.target.id, "+" if isinstance(st.op, ast.Add) else "-", st.value)
        if (
            isinstance(st, ast.Assign)
            and len(st.targets) == 1
            and isinstance(st.targets[0], ast.Name)
            and st.targets[0].id in scalar_float_vars
            and isinstance(st.value, ast.BinOp)
            and isinstance(st.value.op, (ast.Add, ast.Sub))
        ):
            acc_cand = st.targets[0].id
            if isinstance(st.value.left, ast.Name) and st.value.left.id == acc_cand:
                return (acc_cand, "+" if isinstance(st.value.op, ast.Add) else "-", st.value.right)
            if isinstance(st.value.op, ast.Add) and isinstance(st.value.right, ast.Name) and st.value.right.id == acc_cand:
                return (acc_cand, "+", st.value.left)
        return None

    body = for_node.body
    if len(body) < 1:
        return None

    # Determine prefix boundary: either 1..4 trailing independent sum reductions, or body[:-1] + trailing If
    sum_shapes_rev: List[Tuple[str, str, ast.expr]] = []
    seen_acc_names: Set[str] = set()
    idx_tail = len(body) - 1
    while idx_tail >= 0 and len(sum_shapes_rev) < 4:
        ms = _match_sum_shape(body[idx_tail])
        if ms is None or ms[0] in seen_acc_names or ms[0] in elem_var_set:
            break
        seen_acc_names.add(ms[0])
        sum_shapes_rev.append(ms)
        idx_tail -= 1

    prefix_end = (len(body) - len(sum_shapes_rev)) if sum_shapes_rev else (len(body) - 1)
    for st in body[:prefix_end]:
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

    # Also recognize trailing conditional sum reduction:
    #   if cond: acc += term1 [else: acc += term2]
    # lowered as acc += (term1 if cond else -0.0) [or term2] via 4-wide SIMD .select()
    # provided branch expressions cannot raise (`allow_raising=False`) and `-0.0` identity holds.
    if not sum_shapes_rev and isinstance(body[-1], ast.If):
        cif = body[-1]
        if (
            len(cif.body) == 1
            and _is_safe_cond_expr(cif.test)
        ):
            m_then = _match_sum_shape(cif.body[0])
            m_else = None
            else_ok = False
            if not cif.orelse:
                else_ok = True
            elif len(cif.orelse) == 1:
                m_else = _match_sum_shape(cif.orelse[0])
                if m_else is not None and m_then is not None and m_else[0] == m_then[0] and m_else[1] == m_then[1]:
                    else_ok = True
            if (
                m_then is not None
                and else_ok
                and m_then[0] not in elem_var_set
                and _is_safe_float_expr(m_then[2], allow_raising=False)
                and (m_else is None or _is_safe_float_expr(m_else[2], allow_raising=False))
            ):
                _zero_ident: ast.expr = (
                    ast.UnaryOp(op=ast.USub(), operand=ast.Constant(value=0.0))
                    if m_then[1] == "+"
                    else ast.Constant(value=0.0)
                )
                _orelse_e: ast.expr = m_else[2] if m_else is not None else _zero_ident
                _synth_ifexp = ast.IfExp(test=cif.test, body=m_then[2], orelse=_orelse_e)
                sum_shapes_rev = [(m_then[0], m_then[1], _synth_ifexp)]

    if sum_shapes_rev:
        sums = list(reversed(sum_shapes_rev))
        acc_set = {acc_v for acc_v, _, _ in sums}
        for _, _, term_node in sums:
            if not _is_safe_float_expr(term_node):
                return None
            if any(isinstance(n, ast.Name) and n.id in acc_set for n in fast_walk(term_node)):
                return None
        for st in body[:prefix_end]:
            if any(isinstance(n, ast.Name) and n.id in acc_set for n in fast_walk(st)):
                return None
        if not buf_offsets:
            return None
        if inv_div_vars and has_raising_math[0]:
            return None
        acc_var, op_str, term_node = sums[0]
        return {
            "kind": "sum",
            "ivar": ivar,
            "iter_arr": iter_arr,
            "elem_var": elem_var,
            "iter_pairs": iter_pairs,
            "zip_strict": zip_strict,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "buf_offsets": buf_offsets,
            "acc_var": acc_var,
            "op": op_str,
            "term_expr": term_node,
            "sums": sums,
            "tail_count": len(sums),
            "sqrt_checks": sqrt_checks,
            "log_checks": log_checks,
            "inv_div_vars": inv_div_vars,
            "loop_floats": loop_floats,
        }

    last = body[-1]

    # Check Pattern 2: `if cand < best_v: best_v = cand; best_idx = ivar` (or `>`)
    # and Pattern 3: `if cand < best_v: best_v = cand` (or `>`)
    if (
        isinstance(last, ast.If)
        and not last.orelse
        and isinstance(last.test, ast.Compare)
        and len(last.test.ops) == 1
        and isinstance(last.test.ops[0], (ast.Lt, ast.Gt))
        and isinstance(last.test.left, ast.Name)
        and isinstance(last.test.comparators[0], ast.Name)
        and len(last.body) in (1, 2)
        and isinstance(last.body[0], ast.Assign)
        and len(last.body[0].targets) == 1
        and isinstance(last.body[0].targets[0], ast.Name)
        and isinstance(last.body[0].value, ast.Name)
    ):
        cand_var = last.test.left.id
        best_var = last.test.comparators[0].id
        is_lt = isinstance(last.test.ops[0], ast.Lt)
        if (
            cand_var in loop_floats
            and best_var in scalar_float_vars
            and cand_var != best_var
            and last.body[0].targets[0].id == best_var
            and last.body[0].value.id == cand_var
            and buf_offsets
            and not (inv_div_vars and has_raising_math[0])
        ):
            if (
                len(last.body) == 2
                and not iter_pairs
                and isinstance(last.body[1], ast.Assign)
                and len(last.body[1].targets) == 1
                and isinstance(last.body[1].targets[0], ast.Name)
                and isinstance(last.body[1].value, ast.Name)
                and last.body[1].value.id == ivar
            ):
                best_idx_var = last.body[1].targets[0].id
                for st in body[:-1]:
                    if any(isinstance(n, ast.Name) and n.id in (best_var, best_idx_var) for n in fast_walk(st)):
                        return None
                return {
                    "kind": "argmin" if is_lt else "argmax",
                    "ivar": ivar,
                    "iter_arr": None,
                    "elem_var": None,
                    "iter_pairs": [],
                    "zip_strict": False,
                    "start_expr": start_expr,
                    "stop_expr": stop_expr,
                    "buf_offsets": buf_offsets,
                    "cand_var": cand_var,
                    "best_var": best_var,
                    "best_idx_var": best_idx_var,
                    "sqrt_checks": sqrt_checks,
                    "log_checks": log_checks,
                    "inv_div_vars": inv_div_vars,
                    "loop_floats": loop_floats,
                }
            if len(last.body) == 1:
                for st in body[:-1]:
                    if any(isinstance(n, ast.Name) and n.id == best_var for n in fast_walk(st)):
                        return None
                return {
                    "kind": "minval" if is_lt else "maxval",
                    "ivar": ivar,
                    "iter_arr": iter_arr,
                    "elem_var": elem_var,
                    "iter_pairs": iter_pairs,
                    "zip_strict": zip_strict,
                    "start_expr": start_expr,
                    "stop_expr": stop_expr,
                    "buf_offsets": buf_offsets,
                    "cand_var": cand_var,
                    "best_var": best_var,
                    "sqrt_checks": sqrt_checks,
                    "log_checks": log_checks,
                    "inv_div_vars": inv_div_vars,
                    "loop_floats": loop_floats,
                }
    return None


def analyze_ptr_int_simd_loop(
    for_node: ast.For,
    ptr_int_vars: Set[str],
    scalar_int_vars: Set[str],
    safe_elem_loops: Optional[Set[int]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Recognize pure elementwise Int64 reduction (`acc += expr`, `acc -= expr`),
    value extrema (`minval`/`maxval`), or index extrema (`argmin`/`argmax`) over
    `range(...)`, loop-local `for x in ptr_arr:`, or `zip(...)` inside
    pointer-qualified functions for 4-wide overflow-checked `SIMD[DType.int64, 4]`.
    """
    if not ptr_int_vars or for_node.orelse or not for_node.body:
        return None

    iter_arr: Optional[str] = None
    elem_var: Optional[str] = None
    iter_pairs: List[Tuple[str, str]] = []
    zip_strict: bool = False
    if (
        isinstance(for_node.target, ast.Name)
        and isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and len(for_node.iter.args) in (1, 2)
        and not for_node.iter.keywords
    ):
        ivar = for_node.target.id
        start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
        stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]
    elif (
        isinstance(for_node.target, ast.Name)
        and isinstance(for_node.iter, ast.Name)
        and for_node.iter.id in ptr_int_vars
        and (safe_elem_loops is None or id(for_node) in safe_elem_loops)
    ):
        iter_arr = for_node.iter.id
        elem_var = for_node.target.id
        iter_pairs = [(elem_var, iter_arr)]
        ivar = "_simd_idx"
        start_expr = ast.Constant(value=0)
        stop_expr = ast.Call(
            func=ast.Name(id="len", ctx=ast.Load()),
            args=[ast.Name(id=iter_arr, ctx=ast.Load())],
            keywords=[],
        )
    elif (
        isinstance(for_node.target, (ast.Tuple, ast.List))
        and isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "zip"
        and len(for_node.iter.args) >= 1
        and len(for_node.target.elts) == len(for_node.iter.args)
        and all(
            kw.arg == "strict" and isinstance(kw.value, ast.Constant) and type(kw.value.value) is bool
            for kw in for_node.iter.keywords
        )
        and (safe_elem_loops is None or id(for_node) in safe_elem_loops)
        and all(isinstance(el, ast.Name) for el in for_node.target.elts)
        and all(isinstance(arg, ast.Name) and arg.id in ptr_int_vars for arg in for_node.iter.args)
    ):
        elem_names = [el.id for el in for_node.target.elts]  # type: ignore[attr-defined]
        arr_names = [arg.id for arg in for_node.iter.args]  # type: ignore[attr-defined]
        if len(set(elem_names)) != len(elem_names):
            return None
        for kw in for_node.iter.keywords:
            if kw.arg == "strict" and isinstance(kw.value, ast.Constant):
                zip_strict = bool(kw.value.value)
        iter_pairs = list(zip(elem_names, arr_names))
        if len(iter_pairs) == 1:
            elem_var, iter_arr = iter_pairs[0]
        ivar = "_simd_idx"
        start_expr = ast.Constant(value=0)
        len_calls: List[ast.expr] = [
            ast.Call(
                func=ast.Name(id="len", ctx=ast.Load()),
                args=[ast.Name(id=aname, ctx=ast.Load())],
                keywords=[],
            )
            for aname in arr_names
        ]
        stop_expr = len_calls[0]
        for lc_call in len_calls[1:]:
            stop_expr = ast.Call(
                func=ast.Name(id="min", ctx=ast.Load()),
                args=[stop_expr, lc_call],
                keywords=[],
            )
    else:
        return None

    loop_mutated: Set[str] = set()
    for _bs in for_node.body:
        loop_mutated |= collect_assigned_names(_bs)
    elem_var_set = {ev for ev, _ in iter_pairs}
    if elem_var_set & loop_mutated:
        return None
    if elem_var_set & {an for _, an in iter_pairs}:
        return None

    buf_offsets: Dict[str, Tuple[int, int]] = {}
    for _, an in iter_pairs:
        buf_offsets[an] = (0, 0)
    loop_ints: Set[str] = ((scalar_int_vars - loop_mutated) | elem_var_set) - {ivar}

    def _parse_int_ptr_sub(n: ast.Subscript) -> Optional[Tuple[str, int]]:
        if not isinstance(n.value, ast.Name) or n.value.id not in ptr_int_vars or isinstance(n.slice, ast.Slice):
            return None
        bname = n.value.id
        sl = n.slice
        off: Optional[int] = None
        if iter_arr is None and not iter_pairs:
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

    def _is_safe_int_cond(cond: ast.expr) -> bool:
        if isinstance(cond, ast.Compare):
            if not cond.ops or len(cond.ops) != len(cond.comparators):
                return False
            if not all(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)) for op in cond.ops):
                return False
            return _is_safe_int_expr(cond.left, allow_overflow=False) and all(
                _is_safe_int_expr(c, allow_overflow=False) for c in cond.comparators
            )
        if isinstance(cond, ast.BoolOp) and isinstance(cond.op, (ast.And, ast.Or)) and cond.values:
            return all(_is_safe_int_cond(v) for v in cond.values)
        if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
            return _is_safe_int_cond(cond.operand)
        return False

    def _is_safe_int_expr(e: ast.expr, allow_overflow: bool = True) -> bool:
        if isinstance(e, ast.Constant) and type(e.value) is int:
            return -(1 << 62) <= e.value <= (1 << 62)
        if isinstance(e, ast.Name):
            return e.id in loop_ints
        if isinstance(e, ast.UnaryOp):
            if isinstance(e.op, ast.UAdd):
                return _is_safe_int_expr(e.operand, allow_overflow=allow_overflow)
            if isinstance(e.op, ast.USub):
                if not allow_overflow:
                    return isinstance(e.operand, ast.Constant) and type(e.operand.value) is int and -(1 << 62) <= e.operand.value <= (1 << 62)
                return _is_safe_int_expr(e.operand, allow_overflow=True)
            return False
        if isinstance(e, ast.BinOp):
            if isinstance(e.op, (ast.BitAnd, ast.BitOr, ast.BitXor)):
                return _is_safe_int_expr(e.left, allow_overflow=allow_overflow) and _is_safe_int_expr(e.right, allow_overflow=allow_overflow)
            if isinstance(e.op, (ast.Add, ast.Sub, ast.Mult)):
                if not allow_overflow:
                    return False
                return _is_safe_int_expr(e.left, allow_overflow=True) and _is_safe_int_expr(e.right, allow_overflow=True)
            return False
        if isinstance(e, ast.Subscript):
            return _parse_int_ptr_sub(e) is not None
        if isinstance(e, ast.IfExp):
            if _is_safe_int_cond(e.test):
                return _is_safe_int_expr(e.body, allow_overflow=False) and _is_safe_int_expr(e.orelse, allow_overflow=False)
            return False
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and not e.keywords:
            if e.func.id == "abs" and len(e.args) == 1:
                if not allow_overflow:
                    return False
                return _is_safe_int_expr(e.args[0], allow_overflow=True)
            if e.func.id in ("min", "max") and len(e.args) == 2:
                return _is_safe_int_expr(e.args[0], allow_overflow=allow_overflow) and _is_safe_int_expr(e.args[1], allow_overflow=allow_overflow)
            return False
        return False

    def _match_int_sum_shape(st: ast.stmt) -> Optional[Tuple[str, str, ast.expr]]:
        if (
            isinstance(st, ast.AugAssign)
            and isinstance(st.target, ast.Name)
            and isinstance(st.op, (ast.Add, ast.Sub))
            and st.target.id in scalar_int_vars
        ):
            return (st.target.id, "+" if isinstance(st.op, ast.Add) else "-", st.value)
        if (
            isinstance(st, ast.Assign)
            and len(st.targets) == 1
            and isinstance(st.targets[0], ast.Name)
            and st.targets[0].id in scalar_int_vars
            and isinstance(st.value, ast.BinOp)
            and isinstance(st.value.op, (ast.Add, ast.Sub))
        ):
            acc_cand = st.targets[0].id
            if isinstance(st.value.left, ast.Name) and st.value.left.id == acc_cand:
                return (acc_cand, "+" if isinstance(st.value.op, ast.Add) else "-", st.value.right)
            if isinstance(st.value.op, ast.Add) and isinstance(st.value.right, ast.Name) and st.value.right.id == acc_cand:
                return (acc_cand, "+", st.value.left)
        return None

    body = for_node.body
    sum_shapes_rev: List[Tuple[str, str, ast.expr]] = []
    seen_acc_names: Set[str] = set()
    idx_tail = len(body) - 1
    while idx_tail >= 0 and len(sum_shapes_rev) < 4:
        ms = _match_int_sum_shape(body[idx_tail])
        if ms is None or ms[0] in seen_acc_names or ms[0] in elem_var_set:
            break
        seen_acc_names.add(ms[0])
        sum_shapes_rev.append(ms)
        idx_tail -= 1

    prefix_end = (len(body) - len(sum_shapes_rev)) if sum_shapes_rev else (len(body) - 1)
    for st in body[:prefix_end]:
        if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            if ast.unparse(st.annotation) != "int" or st.target.id == ivar or not _is_safe_int_expr(st.value):
                return None
            loop_ints.add(st.target.id)
        elif isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            tn = st.targets[0].id
            if tn == ivar or not _is_safe_int_expr(st.value):
                return None
            loop_ints.add(tn)
        else:
            return None

    if not sum_shapes_rev and isinstance(body[-1], ast.If):
        cif = body[-1]
        if len(cif.body) == 1 and _is_safe_int_cond(cif.test):
            m_then = _match_int_sum_shape(cif.body[0])
            m_else = None
            else_ok = False
            if not cif.orelse:
                else_ok = True
            elif len(cif.orelse) == 1:
                m_else = _match_int_sum_shape(cif.orelse[0])
                if m_else is not None and m_then is not None and m_else[0] == m_then[0] and m_else[1] == m_then[1]:
                    else_ok = True
            if (
                m_then is not None
                and else_ok
                and m_then[0] not in elem_var_set
                and _is_safe_int_expr(m_then[2], allow_overflow=False)
                and (m_else is None or _is_safe_int_expr(m_else[2], allow_overflow=False))
            ):
                _orelse_e: ast.expr = m_else[2] if m_else is not None else ast.Constant(value=0)
                _synth_ifexp = ast.IfExp(test=cif.test, body=m_then[2], orelse=_orelse_e)
                sum_shapes_rev = [(m_then[0], m_then[1], _synth_ifexp)]

    if sum_shapes_rev:
        sums = list(reversed(sum_shapes_rev))
        acc_set = {acc_v for acc_v, _, _ in sums}
        for _, _, term_node in sums:
            if not _is_safe_int_expr(term_node):
                return None
            if any(isinstance(n, ast.Name) and n.id in acc_set for n in fast_walk(term_node)):
                return None
        for st in body[:prefix_end]:
            if any(isinstance(n, ast.Name) and n.id in acc_set for n in fast_walk(st)):
                return None
        if not buf_offsets:
            return None
        acc_var, op_str, term_node = sums[0]
        return {
            "kind": "sum",
            "is_int_simd": True,
            "ivar": ivar,
            "iter_arr": iter_arr,
            "elem_var": elem_var,
            "iter_pairs": iter_pairs,
            "zip_strict": zip_strict,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "buf_offsets": buf_offsets,
            "acc_var": acc_var,
            "op": op_str,
            "term_expr": term_node,
            "sums": sums,
            "tail_count": len(sums),
            "loop_ints": loop_ints,
        }

    last = body[-1]
    if (
        isinstance(last, ast.If)
        and not last.orelse
        and isinstance(last.test, ast.Compare)
        and len(last.test.ops) == 1
        and isinstance(last.test.ops[0], (ast.Lt, ast.Gt))
        and isinstance(last.test.left, ast.Name)
        and isinstance(last.test.comparators[0], ast.Name)
        and len(last.body) in (1, 2)
        and isinstance(last.body[0], ast.Assign)
        and len(last.body[0].targets) == 1
        and isinstance(last.body[0].targets[0], ast.Name)
        and isinstance(last.body[0].value, ast.Name)
    ):
        cand_var = last.test.left.id
        best_var = last.test.comparators[0].id
        is_lt = isinstance(last.test.ops[0], ast.Lt)
        if (
            cand_var in loop_ints
            and best_var in scalar_int_vars
            and cand_var != best_var
            and last.body[0].targets[0].id == best_var
            and last.body[0].value.id == cand_var
            and buf_offsets
        ):
            if (
                len(last.body) == 2
                and not iter_pairs
                and isinstance(last.body[1], ast.Assign)
                and len(last.body[1].targets) == 1
                and isinstance(last.body[1].targets[0], ast.Name)
                and isinstance(last.body[1].value, ast.Name)
                and last.body[1].value.id == ivar
            ):
                best_idx_var = last.body[1].targets[0].id
                for st in body[:-1]:
                    if any(isinstance(n, ast.Name) and n.id in (best_var, best_idx_var) for n in fast_walk(st)):
                        return None
                return {
                    "kind": "argmin" if is_lt else "argmax",
                    "is_int_simd": True,
                    "ivar": ivar,
                    "iter_arr": None,
                    "elem_var": None,
                    "iter_pairs": [],
                    "zip_strict": False,
                    "start_expr": start_expr,
                    "stop_expr": stop_expr,
                    "buf_offsets": buf_offsets,
                    "cand_var": cand_var,
                    "best_var": best_var,
                    "best_idx_var": best_idx_var,
                    "loop_ints": loop_ints,
                }
            if len(last.body) == 1:
                for st in body[:-1]:
                    if any(isinstance(n, ast.Name) and n.id == best_var for n in fast_walk(st)):
                        return None
                return {
                    "kind": "minval" if is_lt else "maxval",
                    "is_int_simd": True,
                    "ivar": ivar,
                    "iter_arr": iter_arr,
                    "elem_var": elem_var,
                    "iter_pairs": iter_pairs,
                    "zip_strict": zip_strict,
                    "start_expr": start_expr,
                    "stop_expr": stop_expr,
                    "buf_offsets": buf_offsets,
                    "cand_var": cand_var,
                    "best_var": best_var,
                    "loop_ints": loop_ints,
                }
    return None


# ---------------------------------------------------------------------------
# Phase B2: Byte-builder, UTF-8 byte-stream, and reusable loop-list analyses
# ---------------------------------------------------------------------------


def _is_ascii_single_char_const(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and len(node.value) == 1
        and ord(node.value) < 128
    )


def analyze_byte_builder_var(
    func_def: ast.FunctionDef, parse_type_annotation
) -> Optional[str]:
    """
    Identify a single local `str` accumulator `res: str = ""` that is initialized
    once at top-level of `func_def.body`, only appended via `res += ...`, and only
    read at `return res` (with no other string mutations or escapes).
    """
    if not func_def.returns:
        return None
    try:
        ret_py, _, _ = parse_type_annotation(func_def.returns)
    except Exception:
        return None
    if ret_py != "str":
        return None

    cand: Optional[str] = None
    decl_idx = -1
    for idx, st in enumerate(func_def.body):
        if (
            isinstance(st, ast.AnnAssign)
            and isinstance(st.target, ast.Name)
            and isinstance(st.value, ast.Constant)
            and st.value.value == ""
            and ast.unparse(st.annotation) == "str"
        ):
            cand = st.target.id
            decl_idx = idx
            break
    if cand is None:
        return None

    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    _, parent_map = fast_walk_with_parents(body_mod)

    has_aug_add = False
    for idx, st in enumerate(func_def.body):
        for n in fast_walk(st):
            if isinstance(n, ast.Name) and n.id == cand:
                if idx < decl_idx:
                    return None
                if idx == decl_idx and st.target is n:
                    continue
                par = parent_map.get(id(n))
                if (
                    isinstance(par, ast.AugAssign)
                    and par.target is n
                    and isinstance(par.op, ast.Add)
                ):
                    has_aug_add = True
                    continue
                if isinstance(par, ast.Return) and par.value is n:
                    continue
                return None

    return cand if has_aug_add else None


def _compare_uses_char_subj(node: ast.AST, is_char_subj) -> bool:
    for sub in fast_walk(node):
        if is_char_subj(sub):
            return True
    return False


def _expr_uses_char_subj_safely(
    node: ast.AST, is_char_subj, slice_lit_param: Optional[str] = None
) -> bool:
    """
    Verify every character comparison involving `is_char_subj(sub)` is invariant
    when executed on valid UTF-8 bytes vs decoded Unicode codepoints.

    Specifically:
    - All character constants must be strict ASCII (`ord < 128`).
    - Two non-constant char subjects may never be compared directly.
    - Unpaired ordering (`ch > 'a'`, `ch <= 'z'`) is disallowed outside a
      conjunctive ASCII interval (`lo <= ch <= hi` or `ch >= lo and ch <= hi`)
      or a disjunctive complement (`ch < lo or ch > hi`) where non-ASCII bytes
      `[128..255]` behave identically to codepoints `[128..]`.
    - Direct slice literal equality `text[a:b] == 'ascii'` is valid when `'ascii'`
      is pure non-empty ASCII (`ord < 128`).
    """

    def _subj_key(e: ast.AST) -> Optional[str]:
        if is_char_subj(e):
            return ast.dump(e)
        return None

    def _check_single_cmp(
        c: ast.Compare,
        and_lo: Optional[Dict[str, int]] = None,
        and_hi: Optional[Dict[str, int]] = None,
        or_lt: Optional[Dict[str, int]] = None,
        or_gt: Optional[Dict[str, int]] = None,
    ) -> bool:
        if slice_lit_param is not None:
            sl_ok = _check_slice_literal_ascii_cmp(c, slice_lit_param)
            if sl_ok is True:
                return True
            if sl_ok is False:
                return False

        items = [c.left] + list(c.comparators)
        has_s = any(_subj_key(x) is not None for x in items)
        if not has_s:
            return all(_expr_uses_char_subj_safely(x, is_char_subj, slice_lit_param) for x in items)
        # All items must be char subjects or 1-char ASCII consts, never two char subjects
        keys = [_subj_key(x) for x in items]
        consts = [
            ord(x.value) if _is_ascii_single_char_const(x) else None  # type: ignore[arg-type]
            for x in items
        ]
        if any(k is None and cv is None for k, cv in zip(keys, consts)):
            return False
        if sum(1 for k in keys if k is not None) != 1 and len(c.ops) == 1:
            return False

        # Chained range `lo <= x <= hi` (with 1 char subj in middle and ASCII constants at ends)
        if (
            len(c.ops) == 2
            and keys[0] is None
            and keys[1] is not None
            and keys[2] is None
            and consts[0] is not None
            and consts[2] is not None
        ):
            op0, op1 = c.ops[0], c.ops[1]
            if isinstance(op0, (ast.Lt, ast.LtE)) and isinstance(op1, (ast.Lt, ast.LtE)):
                return consts[0] <= consts[2] < 128
            if isinstance(op0, (ast.Gt, ast.GtE)) and isinstance(op1, (ast.Gt, ast.GtE)):
                return consts[2] <= consts[0] < 128
            return False

        if len(c.ops) != 1:
            return False

        op = c.ops[0]
        if isinstance(op, (ast.Eq, ast.NotEq)):
            return sum(1 for k in keys if k is not None) == 1 and sum(1 for cv in consts if cv is not None) == 1

        # Single ordering comparison: normalize to `(subj, norm_op, ascii_val)`
        if sum(1 for k in keys if k is not None) != 1 or sum(1 for cv in consts if cv is not None) != 1:
            return False
        if keys[0] is not None:
            sk, av = keys[0], consts[1]
            nop = op
        else:
            sk, av = keys[1], consts[0]
            flip = {ast.Lt: ast.Gt, ast.LtE: ast.GtE, ast.Gt: ast.Lt, ast.GtE: ast.LtE}
            nop = flip[type(op)]()
        assert sk is not None and av is not None and av < 128

        if isinstance(nop, (ast.GtE, ast.Gt)) and and_lo is not None:
            and_lo[sk] = max(and_lo.get(sk, -1), av)
            return True
        if isinstance(nop, (ast.LtE, ast.Lt)) and and_hi is not None:
            and_hi[sk] = min(and_hi.get(sk, 256), av)
            return True
        if isinstance(nop, (ast.Lt, ast.LtE)) and or_lt is not None:
            or_lt[sk] = max(or_lt.get(sk, -1), av)
            return True
        if isinstance(nop, (ast.Gt, ast.GtE)) and or_gt is not None:
            or_gt[sk] = min(or_gt.get(sk, 256), av)
            return True
        return False

    def _walk(
        e: ast.AST,
        and_lo: Optional[Dict[str, int]] = None,
        and_hi: Optional[Dict[str, int]] = None,
        or_lt: Optional[Dict[str, int]] = None,
        or_gt: Optional[Dict[str, int]] = None,
    ) -> bool:
        if isinstance(e, ast.Compare):
            return _check_single_cmp(e, and_lo, and_hi, or_lt, or_gt)
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.And):
            lo_map: Dict[str, int] = dict(and_lo) if and_lo is not None else {}
            hi_map: Dict[str, int] = dict(and_hi) if and_hi is not None else {}
            for v in e.values:
                if not _walk(v, lo_map, hi_map, None, None):
                    return False
            for k in set(lo_map) | set(hi_map):
                if k not in lo_map or k not in hi_map or lo_map[k] > hi_map[k] or hi_map[k] >= 128:
                    return False
            return True
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.Or):
            lt_map: Dict[str, int] = dict(or_lt) if or_lt is not None else {}
            gt_map: Dict[str, int] = dict(or_gt) if or_gt is not None else {}
            for v in e.values:
                if not _walk(v, None, None, lt_map, gt_map):
                    return False
            for k in set(lt_map) | set(gt_map):
                if k not in lt_map or k not in gt_map or lt_map[k] > gt_map[k] or gt_map[k] >= 128:
                    return False
            return True
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            return _walk(e.operand, None, None, None, None)
        if isinstance(e, (ast.Name, ast.Constant)):
            return True
        if is_char_subj(e):
            return False
        for ch in fast_iter_children(e):
            if not _walk(ch, None, None, None, None):
                return False
        return True

    return _walk(node)


def _cond_guards_ascii_digit(test: ast.AST, vname: str) -> bool:
    """Return True if condition `test` proves `vname` lies within `'0'..'9'` (inclusive)."""
    lo: Optional[int] = None
    hi: Optional[int] = None

    def _scan(e: ast.AST) -> None:
        nonlocal lo, hi
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.And):
            for v in e.values:
                _scan(v)
        elif isinstance(e, ast.Compare):
            if len(e.ops) == 1 and isinstance(e.left, ast.Name) and e.left.id == vname and _is_ascii_single_char_const(e.comparators[0]):
                av = ord(e.comparators[0].value)  # type: ignore[arg-type]
                op = e.ops[0]
                if isinstance(op, ast.GtE):
                    lo = av if lo is None else max(lo, av)
                elif isinstance(op, ast.Gt):
                    lo = (av + 1) if lo is None else max(lo, av + 1)
                elif isinstance(op, ast.LtE):
                    hi = av if hi is None else min(hi, av)
                elif isinstance(op, ast.Lt):
                    hi = (av - 1) if hi is None else min(hi, av - 1)
            elif (
                len(e.ops) == 2
                and isinstance(e.comparators[0], ast.Name)
                and e.comparators[0].id == vname
                and _is_ascii_single_char_const(e.left)
                and _is_ascii_single_char_const(e.comparators[1])
                and isinstance(e.ops[0], (ast.Lt, ast.LtE))
                and isinstance(e.ops[1], (ast.Lt, ast.LtE))
            ):
                l0 = ord(e.left.value) + (1 if isinstance(e.ops[0], ast.Lt) else 0)  # type: ignore[arg-type]
                h0 = ord(e.comparators[1].value) - (1 if isinstance(e.ops[1], ast.Lt) else 0)  # type: ignore[arg-type]
                lo = l0 if lo is None else max(lo, l0)
                hi = h0 if hi is None else min(hi, h0)

    _scan(test)
    return lo is not None and hi is not None and lo >= 48 and hi <= 57 and lo <= hi


def collect_bytespan_bool_helpers(
    all_nodes: List[ast.FunctionDef],
    parse_type_annotation,
) -> Dict[str, Tuple[str, int]]:
    """
    Identify pure internal helpers `def h(s: str) -> bool` that require a fixed
    length `K` and prove every character `0..K-1` is ASCII (< 128).
    Returns `{helper_name: (param_name, fixed_len)}` so callers using UTF-8
    `_ByteSpan` slices of length `K` can specialize `h` with zero heap allocs.
    """
    helpers: Dict[str, Tuple[str, int]] = {}
    for fn in all_nodes:
        if len(fn.args.args) != 1 or not fn.args.args[0].annotation or not fn.returns:
            continue
        try:
            p_py, _, _ = parse_type_annotation(fn.args.args[0].annotation)
            r_py, _, _ = parse_type_annotation(fn.returns)
        except Exception:
            continue
        if p_py != "str" or r_py != "bool":
            continue
        pname = fn.args.args[0].arg

        if not fn.body:
            continue
        st0 = fn.body[0]
        if not (
            isinstance(st0, ast.If)
            and not st0.orelse
            and len(st0.body) == 1
            and isinstance(st0.body[0], ast.Return)
            and isinstance(st0.body[0].value, ast.Constant)
            and st0.body[0].value.value is False
            and isinstance(st0.test, ast.Compare)
            and len(st0.test.ops) == 1
            and isinstance(st0.test.ops[0], ast.NotEq)
            and isinstance(st0.test.left, ast.Call)
            and isinstance(st0.test.left.func, ast.Name)
            and st0.test.left.func.id == "len"
            and len(st0.test.left.args) == 1
            and isinstance(st0.test.left.args[0], ast.Name)
            and st0.test.left.args[0].id == pname
        ):
            continue
        fixed_k = _is_exact_int_const(st0.test.comparators[0])
        if fixed_k is None or fixed_k <= 0 or fixed_k > 256:
            continue

        char_locals: Set[str] = set()
        tail_mod = ast.Module(body=fn.body[1:], type_ignores=[])
        tail_nodes, tail_parents = fast_walk_with_parents(tail_mod)

        ok = True
        for n in tail_nodes:
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
                if n.func.id not in ("range",):
                    ok = False
                    break
            elif isinstance(n, ast.Attribute):
                ok = False
                break
            elif isinstance(n, (ast.AnnAssign, ast.Assign)):
                tgt = n.target if isinstance(n, ast.AnnAssign) else (n.targets[0] if len(n.targets) == 1 else None)
                if (
                    isinstance(tgt, ast.Name)
                    and isinstance(n.value, ast.Subscript)
                    and isinstance(n.value.value, ast.Name)
                    and n.value.value.id == pname
                    and not isinstance(n.value.slice, ast.Slice)
                ):
                    char_locals.add(tgt.id)
                elif isinstance(tgt, ast.Name) and tgt.id == pname:
                    ok = False
                    break
        if not ok:
            continue

        def _is_helper_char(e: ast.AST) -> bool:
            return (
                (isinstance(e, ast.Name) and e.id in char_locals)
                or (isinstance(e, ast.Subscript) and isinstance(e.value, ast.Name) and e.value.id == pname and not isinstance(e.slice, ast.Slice))
            )

        for n in tail_nodes:
            if isinstance(n, ast.Name) and n.id == pname:
                par = tail_parents.get(id(n))
                if not (isinstance(par, ast.Subscript) and par.value is n and not isinstance(par.slice, ast.Slice)):
                    ok = False
                    break
            elif isinstance(n, ast.Name) and n.id in char_locals and isinstance(n.ctx, ast.Load):
                cur = tail_parents.get(id(n))
                top_bool = None
                while cur is not None and isinstance(cur, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
                    top_bool = cur
                    cur = tail_parents.get(id(cur))
                if top_bool is None or not _expr_uses_char_subj_safely(top_bool, _is_helper_char):
                    ok = False
                    break
        if not ok:
            continue

        for n in fast_walk(tail_mod):
            if isinstance(n, ast.If) and not _expr_uses_char_subj_safely(n.test, _is_helper_char):
                ok = False
                break
            elif isinstance(n, ast.Return) and n.value is not None and _compare_uses_char_subj(n.value, _is_helper_char):
                if not _expr_uses_char_subj_safely(n.value, _is_helper_char):
                    ok = False
                    break
        if ok:
            helpers[fn.name] = (pname, fixed_k)
    return helpers


def _check_slice_literal_ascii_cmp(node: ast.AST, str_param: str) -> Optional[bool]:
    """If `node` is `text[a:b] == 'lit'` (or !=), return True if pure non-empty ASCII lit, False if invalid."""
    if not isinstance(node, ast.Compare) or len(node.ops) != 1 or not isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
        return None
    l, r = node.left, node.comparators[0]
    for sl_n, c_n in ((l, r), (r, l)):
        if (
            isinstance(sl_n, ast.Subscript)
            and isinstance(sl_n.value, ast.Name)
            and sl_n.value.id == str_param
            and isinstance(sl_n.slice, ast.Slice)
            and sl_n.slice.step is None
        ):
            if isinstance(c_n, ast.Constant) and isinstance(c_n.value, str) and len(c_n.value) > 0 and c_n.value.isascii():
                return True
            return False
    return None


def analyze_utf8_byte_stream(
    func_def: ast.FunctionDef,
    bytespan_helpers: Dict[str, Tuple[str, int]],
    parse_type_annotation,
) -> Optional[Dict[str, Any]]:
    """
    Determine whether `func_def` can execute directly on CPython's UTF-8 byte
    buffer (`_ByteSpan`) and `_ByteBuf` accumulator instead of decoding `_PyStr`
    `List[Codepoint]`, while remaining 100% semantically identical for ASCII and
    arbitrary multi-byte UTF-8 text.
    """
    builder_var = analyze_byte_builder_var(func_def, parse_type_annotation)
    if builder_var is None:
        return None

    str_params = []
    for arg in func_def.args.args:
        if not arg.annotation:
            return None
        py_t, _, elem_t = parse_type_annotation(arg.annotation)
        if elem_t is not None:
            return None
        if py_t == "str":
            str_params.append(arg.arg)
    if len(str_params) != 1:
        return None
    str_param = str_params[0]

    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    all_nodes, parent_map = fast_walk_with_parents(body_mod)

    len_vars: Set[str] = set()
    byte_ord_vars: Set[str] = set()
    byte_span_vars: Set[str] = set()
    mutated: Set[str] = set()
    assign_counts: Dict[str, int] = {}

    for n in all_nodes:
        if isinstance(n, ast.For) and isinstance(n.iter, ast.Name) and n.iter.id == str_param:
            return None
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            mutated.add(n.id)
        elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name):
            mutated.add(n.target.id)
            assign_counts[n.target.id] = assign_counts.get(n.target.id, 0) + 2
        elif isinstance(n, ast.Delete):
            for tgt in n.targets:
                if isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                    mutated.add(tgt.value.id)
                elif isinstance(tgt, ast.Name):
                    mutated.add(tgt.id)
        if isinstance(n, (ast.AnnAssign, ast.Assign)):
            tgt = n.target if isinstance(n, ast.AnnAssign) else (n.targets[0] if len(n.targets) == 1 else None)
            if isinstance(tgt, ast.Name):
                if isinstance(n, ast.Assign) or n.value is not None:
                    assign_counts[tgt.id] = assign_counts.get(tgt.id, 0) + 1
                if n.value is not None:
                    vname = tgt.id
                    if (
                        isinstance(n.value, ast.Call)
                        and isinstance(n.value.func, ast.Name)
                        and n.value.func.id == "len"
                        and len(n.value.args) == 1
                        and isinstance(n.value.args[0], ast.Name)
                        and n.value.args[0].id == str_param
                    ):
                        len_vars.add(vname)
                    elif (
                        isinstance(n.value, ast.Subscript)
                        and isinstance(n.value.value, ast.Name)
                        and n.value.value.id == str_param
                    ):
                        if isinstance(n.value.slice, ast.Slice):
                            if n.value.slice.step is not None:
                                return None
                            byte_span_vars.add(vname)
                        else:
                            byte_ord_vars.add(vname)

    if str_param in mutated:
        return None

    for lv in len_vars | byte_ord_vars | byte_span_vars:
        if assign_counts.get(lv, 0) != 1:
            return None

    def _is_stream_char(e: ast.AST) -> bool:
        return (
            (isinstance(e, ast.Name) and e.id in byte_ord_vars)
            or (
                isinstance(e, ast.Subscript)
                and isinstance(e.value, ast.Name)
                and e.value.id == str_param
                and not isinstance(e.slice, ast.Slice)
            )
        )

    span_helpers_called: Set[str] = set()
    int_digit_vars: Set[str] = set()

    for n in fast_walk(body_mod):
        if isinstance(n, ast.Name) and n.id == str_param:
            par = parent_map.get(id(n))
            if isinstance(par, ast.Call) and isinstance(par.func, ast.Name) and par.func.id == "len" and par.args == [n]:
                continue
            if isinstance(par, ast.Subscript) and par.value is n:
                if not isinstance(par.slice, ast.Slice):
                    gpar = parent_map.get(id(par))
                    if isinstance(gpar, ast.AnnAssign) and gpar.value is par and isinstance(gpar.target, ast.Name) and gpar.target.id in byte_ord_vars:
                        continue
                    if isinstance(gpar, ast.Assign) and gpar.value is par and len(gpar.targets) == 1 and isinstance(gpar.targets[0], ast.Name) and gpar.targets[0].id in byte_ord_vars:
                        continue
                    if isinstance(gpar, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
                        continue
                    return None
                else:
                    if par.slice.step is not None:
                        return None
                    gpar = parent_map.get(id(par))
                    if isinstance(gpar, ast.AnnAssign) and gpar.value is par and isinstance(gpar.target, ast.Name) and gpar.target.id in byte_span_vars:
                        continue
                    if isinstance(gpar, ast.Assign) and gpar.value is par and len(gpar.targets) == 1 and isinstance(gpar.targets[0], ast.Name) and gpar.targets[0].id in byte_span_vars:
                        continue
                    sl_ok = _check_slice_literal_ascii_cmp(gpar, str_param) if gpar is not None else None
                    if sl_ok is True:
                        continue
                    return None
            return None

        elif isinstance(n, ast.Name) and n.id in len_vars and isinstance(n.ctx, ast.Load):
            par = parent_map.get(id(n))
            if isinstance(par, ast.Compare):
                cur = parent_map.get(id(par))
                if isinstance(cur, (ast.If, ast.While, ast.BoolOp, ast.UnaryOp, ast.Assign, ast.AnnAssign)):
                    continue
            return None

        elif isinstance(n, ast.Name) and n.id in byte_ord_vars and isinstance(n.ctx, ast.Load):
            par = parent_map.get(id(n))
            if isinstance(par, ast.AugAssign) and par.target is not n and isinstance(par.target, ast.Name) and par.target.id == builder_var and par.value is n:
                continue
            if isinstance(par, ast.Call) and isinstance(par.func, ast.Name) and par.func.id == "int" and par.args == [n]:
                int_digit_vars.add(n.id)
                continue
            if isinstance(par, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
                continue
            return None

        elif isinstance(n, ast.Name) and n.id in byte_span_vars and isinstance(n.ctx, ast.Load):
            par = parent_map.get(id(n))
            if isinstance(par, ast.AugAssign) and par.target is not n and isinstance(par.target, ast.Name) and par.target.id == builder_var and par.value is n:
                continue
            if (
                isinstance(par, ast.Call)
                and isinstance(par.func, ast.Name)
                and par.func.id in bytespan_helpers
                and not par.keywords
                and par.args == [n]
            ):
                span_helpers_called.add(par.func.id)
                continue
            return None

    for n in fast_walk(body_mod):
        if isinstance(n, (ast.If, ast.While)):
            if _compare_uses_char_subj(n.test, _is_stream_char):
                if not _expr_uses_char_subj_safely(n.test, _is_stream_char, slice_lit_param=str_param):
                    return None
            elif not _expr_uses_char_subj_safely(n.test, _is_stream_char, slice_lit_param=str_param):
                return None
        elif isinstance(n, (ast.AnnAssign, ast.Assign)) and n.value is not None:
            if _compare_uses_char_subj(n.value, _is_stream_char):
                tgt = n.target if isinstance(n, ast.AnnAssign) else (n.targets[0] if len(n.targets) == 1 else None)
                if isinstance(tgt, ast.Name) and tgt.id in byte_ord_vars and n.value is not None:
                    continue
                if not _expr_uses_char_subj_safely(n.value, _is_stream_char, slice_lit_param=str_param):
                    return None
        elif isinstance(n, ast.Return) and n.value is not None:
            if isinstance(n.value, ast.Name) and n.value.id == builder_var:
                continue
            if isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                continue
            return None

    def _has_unguarded_int(node: ast.AST, g: Set[str]) -> bool:
        for sub in fast_walk(node):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Name)
                and sub.func.id == "int"
                and len(sub.args) == 1
                and isinstance(sub.args[0], ast.Name)
                and sub.args[0].id in int_digit_vars
                and sub.args[0].id not in g
            ):
                return True
        return False

    def _verify_stmts(
        stmts: List[ast.stmt], active_ascii_strides: Set[int], guarded_digits: Set[str]
    ) -> bool:
        for st in stmts:
            if isinstance(st, ast.If):
                if _has_unguarded_int(st.test, guarded_digits):
                    return False
                extra = set(active_ascii_strides)
                for sub in fast_walk(st.test):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                        if sub.func.id in span_helpers_called:
                            _, fixed_k = bytespan_helpers[sub.func.id]
                            extra.add(fixed_k)
                extra_digits = set(guarded_digits)
                for dv in int_digit_vars:
                    if _cond_guards_ascii_digit(st.test, dv):
                        extra_digits.add(dv)
                if not _verify_stmts(st.body, extra, extra_digits):
                    return False
                if not _verify_stmts(st.orelse, active_ascii_strides, guarded_digits):
                    return False
            elif isinstance(st, ast.While):
                if _has_unguarded_int(st.test, guarded_digits):
                    return False
                extra_digits = set(guarded_digits)
                for dv in int_digit_vars:
                    if _cond_guards_ascii_digit(st.test, dv):
                        extra_digits.add(dv)
                if not _verify_stmts(st.body, active_ascii_strides, extra_digits):
                    return False
            else:
                # Any int(digit_var) outside guarded '0'..'9' branch is rejected (e.g., Unicode digits)
                for sub in fast_walk(st):
                    if (
                        isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Name)
                        and sub.func.id == "int"
                        and len(sub.args) == 1
                        and isinstance(sub.args[0], ast.Name)
                        and sub.args[0].id in int_digit_vars
                        and sub.args[0].id not in guarded_digits
                    ):
                        return False
                if isinstance(st, ast.AugAssign) and isinstance(st.op, ast.Add):
                    if isinstance(st.target, ast.Name) and st.target.id != builder_var:
                        c_inc = _is_exact_int_const(st.value)
                        if c_inc is None or c_inc < 0:
                            return False
                        if c_inc > 1 and c_inc not in active_ascii_strides:
                            return False
        return True

    if not _verify_stmts(func_def.body, set(), set()):
        return None

    simd_loops = _analyze_utf8_byte_stream_triggers(
        func_def, str_param, builder_var, len_vars, byte_ord_vars
    )

    return {
        "str_param": str_param,
        "builder_var": builder_var,
        "len_vars": len_vars,
        "byte_ord_vars": byte_ord_vars,
        "byte_span_vars": byte_span_vars,
        "span_helpers_called": span_helpers_called,
        "int_digit_vars": int_digit_vars,
        "simd_loops": simd_loops,
    }


def _analyze_utf8_byte_stream_triggers(
    func_def: ast.FunctionDef,
    str_param: str,
    builder_var: str,
    len_vars: Set[str],
    byte_ord_vars: Set[str],
) -> Dict[int, Dict[str, Any]]:
    """
    Identify top-level `while idx < n:` UTF-8 byte-stream loops whose unguarded
    fallthrough is `builder += ch; idx += 1` and where every intermediate `if` has no
    `else` and triggers only on a small static set of ASCII bytes (`0..127`).
    Returns `{id(while_node): {"idx_var", "limit_var", "ch_var", "eq_bytes", "ranges"}}`.
    """
    out: Dict[int, Dict[str, Any]] = {}

    # Find top-level variables initialized to constant >= 0 before a loop and never assigned < 0
    all_body_names: Set[str] = {a.arg for a in func_def.args.args}
    for n in fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
        if isinstance(n, ast.Name):
            all_body_names.add(n.id)

    def _is_nonneg_init_before(var_name: str, loop_idx: int) -> bool:
        saw_nonneg = False
        for k in range(loop_idx):
            st = func_def.body[k]
            if isinstance(st, (ast.AnnAssign, ast.Assign)):
                tgt = st.target if isinstance(st, ast.AnnAssign) else (st.targets[0] if len(st.targets) == 1 else None)
                if isinstance(tgt, ast.Name) and tgt.id == var_name and st.value is not None:
                    c = _is_exact_int_const(st.value)
                    saw_nonneg = c is not None and c >= 0
                elif var_name in collect_assigned_names(st):
                    saw_nonneg = False
            elif var_name in collect_assigned_names(st):
                saw_nonneg = False
        return saw_nonneg

    def _expr_is_safe_bounded_guard(expr: ast.expr, idx_var: str, limit_var: str, ch_var: str, pure_locals: Set[str]) -> bool:
        """Return True if `expr` is pure and cannot raise IndexError when `0 <= idx_var < limit_var`."""
        allowed_vars = pure_locals | {idx_var, limit_var, ch_var}

        def _is_str_idx(sub: ast.Subscript, safe_offsets: Set[int]) -> bool:
            if not (isinstance(sub.value, ast.Name) and sub.value.id == str_param and not isinstance(sub.slice, ast.Slice)):
                return False
            dec = decompose_affine_index(sub.slice)
            if dec is None:
                return False
            bv, off = dec
            return bv == idx_var and off in safe_offsets

        def _check(e: ast.AST, safe_offsets: Set[int]) -> bool:
            if isinstance(e, ast.Constant):
                return isinstance(e.value, (int, bool, str))
            if isinstance(e, ast.Name):
                return e.id in allowed_vars
            if isinstance(e, ast.BoolOp):
                if isinstance(e.op, ast.And):
                    cur_safe = set(safe_offsets)
                    for val in e.values:
                        if not _check(val, cur_safe):
                            return False
                        # Recognize `idx > 0` / `idx + K < limit` / `idx + K <= limit`
                        if isinstance(val, ast.Compare) and len(val.ops) == 1:
                            op = val.ops[0]
                            l, r = val.left, val.comparators[0]
                            if isinstance(op, ast.Gt) and isinstance(l, ast.Name) and l.id == idx_var:
                                c0 = _is_exact_int_const(r)
                                if c0 is not None and c0 >= 0:
                                    cur_safe.add(-(c0 + 1))
                            elif isinstance(op, ast.GtE) and isinstance(l, ast.Name) and l.id == idx_var:
                                c0 = _is_exact_int_const(r)
                                if c0 is not None and c0 >= 1:
                                    cur_safe.add(-c0)
                            elif isinstance(op, ast.Lt) and isinstance(r, ast.Name) and r.id == limit_var:
                                dec = decompose_affine_index(l)
                                if dec is not None and dec[0] == idx_var and 0 <= dec[1] <= 16:
                                    for off in range(0, dec[1] + 1):
                                        cur_safe.add(off)
                            elif isinstance(op, ast.LtE) and isinstance(r, ast.Name) and r.id == limit_var:
                                dec = decompose_affine_index(l)
                                if dec is not None and dec[0] == idx_var and 1 <= dec[1] <= 16:
                                    for off in range(0, dec[1]):
                                        cur_safe.add(off)
                    return True
                if isinstance(e.op, ast.Or):
                    cur_safe = set(safe_offsets)
                    for val in e.values:
                        if not _check(val, cur_safe):
                            return False
                        # Recognize `idx == 0 or ...` making `-1` safe in subsequent disjuncts
                        if isinstance(val, ast.Compare) and len(val.ops) == 1 and isinstance(val.ops[0], ast.Eq):
                            if isinstance(val.left, ast.Name) and val.left.id == idx_var and _is_exact_int_const(val.comparators[0]) == 0:
                                cur_safe.add(-1)
                    return True
                return False
            if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
                return _check(e.operand, safe_offsets)
            if isinstance(e, ast.Compare):
                # Do not allow slice comparisons unless LHS bounds slice safely, ignore complex slices
                all_parts = [e.left, *e.comparators]
                return all(_check(p, safe_offsets) for p in all_parts)
            if isinstance(e, ast.Subscript):
                return _is_str_idx(e, safe_offsets)
            if isinstance(e, ast.BinOp) and isinstance(e.op, (ast.Add, ast.Sub)):
                return _check(e.left, safe_offsets) and _check(e.right, safe_offsets)
            return False

        return _check(expr, {0})

    def _byte_mask_all(val: bool = True) -> List[bool]:
        return [val] * 256

    def _mask_may_true(
        e: ast.expr, ch_var: str, local_masks: Dict[str, Tuple[List[bool], bool]]
    ) -> Tuple[List[bool], bool]:
        """Return `(may_be_true_for_byte_0..255, depends_only_on_ch)`."""
        if isinstance(e, ast.Name):
            if e.id in local_masks:
                return list(local_masks[e.id][0]), local_masks[e.id][1]
            return _byte_mask_all(True), False
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, ast.Not):
            sub_m, pure_ch = _mask_may_true(e.operand, ch_var, local_masks)
            if pure_ch:
                return [not b for b in sub_m], True
            return _byte_mask_all(True), False
        if isinstance(e, ast.BoolOp):
            if isinstance(e.op, ast.And):
                acc = _byte_mask_all(True)
                all_pure = True
                for v in e.values:
                    vm, vp = _mask_may_true(v, ch_var, local_masks)
                    acc = [a and b for a, b in zip(acc, vm)]
                    all_pure = all_pure and vp
                return acc, all_pure
            if isinstance(e.op, ast.Or):
                acc = _byte_mask_all(False)
                all_pure = True
                for v in e.values:
                    vm, vp = _mask_may_true(v, ch_var, local_masks)
                    acc = [a or b for a, b in zip(acc, vm)]
                    all_pure = all_pure and vp
                return acc, all_pure
            return _byte_mask_all(True), False
        if isinstance(e, ast.Compare):
            # Support single or chained comparison referencing `ch_var`
            nodes = [e.left, *e.comparators]
            acc = _byte_mask_all(True)
            used_ch = False
            for idx_op, op in enumerate(e.ops):
                l_n, r_n = nodes[idx_op], nodes[idx_op + 1]
                for subj, cmp_op, cst in ((l_n, op, r_n), (r_n, _flip_cmp_op(op), l_n)):
                    if isinstance(subj, ast.Name) and subj.id == ch_var and _is_ascii_single_char_const(cst):
                        av = ord(cst.value)  # type: ignore[arg-type]
                        used_ch = True
                        if isinstance(cmp_op, ast.Eq):
                            acc = [a and (b == av) for b, a in enumerate(acc)]
                        elif isinstance(cmp_op, ast.NotEq):
                            acc = [a and (b != av) for b, a in enumerate(acc)]
                        elif isinstance(cmp_op, ast.Lt):
                            acc = [a and (b < av) for b, a in enumerate(acc)]
                        elif isinstance(cmp_op, ast.LtE):
                            acc = [a and (b <= av) for b, a in enumerate(acc)]
                        elif isinstance(cmp_op, ast.Gt):
                            acc = [a and (b > av) for b, a in enumerate(acc)]
                        elif isinstance(cmp_op, ast.GtE):
                            acc = [a and (b >= av) for b, a in enumerate(acc)]
                        break
            only_ch = used_ch and all(
                (isinstance(n, ast.Name) and n.id == ch_var) or _is_ascii_single_char_const(n) for n in nodes
            )
            return acc, only_ch
        return _byte_mask_all(True), False

    def _flip_cmp_op(op: ast.cmpop) -> ast.cmpop:
        if isinstance(op, ast.Lt):
            return ast.Gt()
        if isinstance(op, ast.LtE):
            return ast.GtE()
        if isinstance(op, ast.Gt):
            return ast.Lt()
        if isinstance(op, ast.GtE):
            return ast.LtE()
        return op

    for top_idx, st in enumerate(func_def.body):
        if not isinstance(st, ast.While) or st.orelse or len(st.body) < 4:
            continue
        t = st.test
        if not (
            isinstance(t, ast.Compare)
            and len(t.ops) == 1
            and isinstance(t.ops[0], ast.Lt)
            and isinstance(t.left, ast.Name)
            and isinstance(t.comparators[0], ast.Name)
            and t.comparators[0].id in len_vars
        ):
            continue
        idx_var = t.left.id
        limit_var = t.comparators[0].id
        if not _is_nonneg_init_before(idx_var, top_idx):
            continue

        # Expect body[0] = `ch_var = str_param[idx_var]`
        b0 = st.body[0]
        if isinstance(b0, ast.AnnAssign) and isinstance(b0.target, ast.Name):
            ch_var, b0_val = b0.target.id, b0.value
        elif isinstance(b0, ast.Assign) and len(b0.targets) == 1 and isinstance(b0.targets[0], ast.Name):
            ch_var, b0_val = b0.targets[0].id, b0.value
        else:
            continue
        if not (
            ch_var in byte_ord_vars
            and isinstance(b0_val, ast.Subscript)
            and isinstance(b0_val.value, ast.Name)
            and b0_val.value.id == str_param
            and isinstance(b0_val.slice, ast.Name)
            and b0_val.slice.id == idx_var
        ):
            continue

        # Expect tail: `builder_var += ch_var` and `idx_var += 1`
        t0, t1 = st.body[-2], st.body[-1]
        if not (
            isinstance(t0, ast.AugAssign)
            and isinstance(t0.op, ast.Add)
            and isinstance(t0.target, ast.Name)
            and t0.target.id == builder_var
            and isinstance(t0.value, ast.Name)
            and t0.value.id == ch_var
        ):
            continue
        if not (
            isinstance(t1, ast.AugAssign)
            and isinstance(t1.op, ast.Add)
            and isinstance(t1.target, ast.Name)
            and t1.target.id == idx_var
            and _is_exact_int_const(t1.value) == 1
        ):
            continue

        middle = st.body[1:-2]
        if not middle:
            continue

        # Collect pure locals assigned cleanly in middle and never read after/outside middle
        middle_locals: Set[str] = set()
        for ms in middle:
            if isinstance(ms, (ast.AnnAssign, ast.Assign)):
                mt = ms.target if isinstance(ms, ast.AnnAssign) else (ms.targets[0] if len(ms.targets) == 1 else None)
                if isinstance(mt, ast.Name) and mt.id not in (idx_var, limit_var, ch_var, builder_var, str_param):
                    middle_locals.add(mt.id)

        outside_nodes = func_def.body[:top_idx] + func_def.body[top_idx + 1 :] + [t0, t1]
        escaped_local = False
        for on in outside_nodes:
            for sub in fast_walk(on):
                if isinstance(sub, ast.Name) and sub.id in middle_locals:
                    escaped_local = True
                    break
            if escaped_local:
                break
        if escaped_local:
            continue

        local_masks: Dict[str, Tuple[List[bool], bool]] = {}
        total_mask = _byte_mask_all(False)
        ok_mid = True
        defined_mids: Set[str] = set()
        for ms in middle:
            if isinstance(ms, (ast.AnnAssign, ast.Assign)) and ms.value is not None:
                mt = ms.target if isinstance(ms, ast.AnnAssign) else (ms.targets[0] if len(ms.targets) == 1 else None)
                if not (isinstance(mt, ast.Name) and mt.id in middle_locals and mt.id not in defined_mids):
                    ok_mid = False
                    break
                if not _expr_is_safe_bounded_guard(ms.value, idx_var, limit_var, ch_var, defined_mids):
                    ok_mid = False
                    break
                local_masks[mt.id] = _mask_may_true(ms.value, ch_var, local_masks)
                defined_mids.add(mt.id)
            elif isinstance(ms, ast.If) and not ms.orelse:
                if not _expr_is_safe_bounded_guard(ms.test, idx_var, limit_var, ch_var, defined_mids):
                    ok_mid = False
                    break
                if_m, _ = _mask_may_true(ms.test, ch_var, local_masks)
                total_mask = [a or b for a, b in zip(total_mask, if_m)]
            else:
                ok_mid = False
                break

        if not ok_mid or any(total_mask[128:]) or not any(total_mask[:128]):
            continue

        # Compress ASCII mask into minimal runs (ranges length >= 3, else single bytes)
        eq_bytes: List[int] = []
        ranges: List[Tuple[int, int]] = []
        b_cur = 0
        while b_cur < 128:
            if not total_mask[b_cur]:
                b_cur += 1
                continue
            b_end = b_cur
            while b_end + 1 < 128 and total_mask[b_end + 1]:
                b_end += 1
            if (b_end - b_cur + 1) >= 3:
                ranges.append((b_cur, b_end))
            else:
                for x in range(b_cur, b_end + 1):
                    eq_bytes.append(x)
            b_cur = b_end + 1

        if (len(eq_bytes) + len(ranges)) <= 8:
            out[id(st)] = {
                "idx_var": idx_var,
                "limit_var": limit_var,
                "ch_var": ch_var,
                "eq_bytes": eq_bytes,
                "ranges": ranges,
            }

    return out


def analyze_reusable_loop_lists(
    func_def: ast.FunctionDef,
    parse_type_annotation,
    borrowed_list_is_read_only,
    return_origins: Dict[str, object],
    func_map: Optional[Dict[str, ast.FunctionDef]] = None,
) -> Tuple[Dict[int, List[Tuple[str, str]]], Set[str]]:
    """
    Detect local empty list accumulators (`v: list[int] = []` / `list[float] = []`)
    recreated on each iteration of a loop that never escape or return, so they
    can be hoisted once before the outer loop and reset with `.clear()`.
    Returns `({outer_loop_stmt_id: [(var_name, mojo_list_type)]}, all_var_names)`.
    """
    top_loops = [st for st in func_def.body if isinstance(st, (ast.For, ast.While))]
    if not top_loops:
        return {}, set()

    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    _, parent_map = fast_walk_with_parents(body_mod)

    hoisted: Dict[int, List[Tuple[str, str]]] = {}
    reused_vars: Set[str] = set()

    for loop_st in top_loops:
        cands: Dict[str, str] = {}
        decl_ids: Dict[str, int] = {}
        loop_mod = ast.Module(body=loop_st.body, type_ignores=[])
        for n in fast_walk(loop_mod):
            if (
                isinstance(n, ast.AnnAssign)
                and isinstance(n.target, ast.Name)
                and isinstance(n.value, ast.List)
                and len(n.value.elts) == 0
            ):
                py_t, m_t, el_t = parse_type_annotation(n.annotation)
                if el_t in ("int", "float", "bool") and py_t.startswith("list["):
                    vn = n.target.id
                    if vn in decl_ids:
                        cands.pop(vn, None)
                    else:
                        cands[vn] = m_t
                        decl_ids[vn] = id(n)
        if not cands:
            continue

        for vn, m_t in list(cands.items()):
            appears_outside = False
            for st in func_def.body:
                if st is loop_st:
                    continue
                if any(isinstance(x, ast.Name) and x.id == vn for x in fast_walk(st)):
                    appears_outside = True
                    break
            if appears_outside:
                continue

            decl_id = decl_ids[vn]
            ok = True
            for n in fast_walk(loop_mod):
                if isinstance(n, ast.Name) and n.id == vn:
                    if isinstance(n.ctx, ast.Store):
                        par = parent_map.get(id(n))
                        if isinstance(par, ast.AnnAssign) and id(par) == decl_id:
                            continue
                        ok = False
                        break
                    par = parent_map.get(id(n))
                    if isinstance(par, ast.Attribute) and par.value is n and par.attr in ("append", "clear"):
                        continue
                    if isinstance(par, ast.Subscript) and par.value is n and not isinstance(par.slice, ast.Slice):
                        continue
                    if isinstance(par, ast.Call) and isinstance(par.func, ast.Name):
                        if par.func.id == "len" and par.args == [n]:
                            continue
                        if par.func.id in return_origins and not par.keywords:
                            c_plan = return_origins[par.func.id]
                            ret_set = getattr(c_plan, "returned", set())
                            arg_idxs = [ai for ai, av in enumerate(par.args) if av is n]
                            if len(arg_idxs) == 1 and arg_idxs[0] not in ret_set:
                                if func_map is not None and par.func.id in func_map:
                                    cfn = func_map[par.func.id]
                                    if arg_idxs[0] < len(cfn.args.args):
                                        p_arg_name = cfn.args.args[arg_idxs[0]].arg
                                        if not borrowed_list_is_read_only(cfn, p_arg_name):
                                            ok = False
                                            break
                                continue
                    ok = False
                    break
            if ok:
                hoisted.setdefault(id(loop_st), []).append((vn, m_t))
                reused_vars.add(vn)

    return hoisted, reused_vars


def analyze_unit_step_var(stmts: List[ast.stmt], var_name: str) -> Optional[int]:
    """
    If every mutation of `var_name` inside `stmts` is strictly a unit increment
    (`v += 1`, `v = v + 1`, `v = 1 + v`) or strictly a unit decrement
    (`v -= 1`, `v = v - 1`), return +1 or -1 respectively; otherwise None.
    """
    step_seen: Optional[int] = None
    mod = ast.Module(body=stmts, type_ignores=[])
    for n in fast_walk(mod):
        if isinstance(n, ast.For):
            for t in fast_walk(n.target):
                if isinstance(t, ast.Name) and t.id == var_name:
                    return None
        elif isinstance(n, ast.AugAssign):
            if isinstance(n.target, ast.Name) and n.target.id == var_name:
                if _is_exact_int_const(n.value) != 1:
                    return None
                if isinstance(n.op, ast.Add):
                    cur = 1
                elif isinstance(n.op, ast.Sub):
                    cur = -1
                else:
                    return None
                if step_seen is None:
                    step_seen = cur
                elif step_seen != cur:
                    return None
        elif isinstance(n, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == var_name for t in n.targets):
                if len(n.targets) != 1 or not isinstance(n.value, ast.BinOp):
                    return None
                b = n.value
                if isinstance(b.op, ast.Add):
                    is_v_left = isinstance(b.left, ast.Name) and b.left.id == var_name and _is_exact_int_const(b.right) == 1
                    is_v_right = isinstance(b.right, ast.Name) and b.right.id == var_name and _is_exact_int_const(b.left) == 1
                    if not (is_v_left or is_v_right):
                        return None
                    cur = 1
                elif isinstance(b.op, ast.Sub):
                    if not (isinstance(b.left, ast.Name) and b.left.id == var_name and _is_exact_int_const(b.right) == 1):
                        return None
                    cur = -1
                else:
                    return None
                if step_seen is None:
                    step_seen = cur
                elif step_seen != cur:
                    return None
        elif isinstance(n, ast.AnnAssign):
            if isinstance(n.target, ast.Name) and n.target.id == var_name:
                return None
        elif isinstance(n, ast.NamedExpr) and isinstance(n.target, ast.Name) and n.target.id == var_name:
            return None
        elif isinstance(n, ast.Delete):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == var_name:
                    return None
    return step_seen


def _is_nonneg_guard_or_assign_var(
    stmts: List[ast.stmt],
    var_name: str,
    known_nonneg: Set[str],
) -> bool:
    """
    Conservative intra-loop monotonicity check: return True if `var_name` starts >= 0
    at loop entry (caller checks) and every path through `stmts` can only update
    `var_name` to values guaranteed >= 0 (`var_name += pos`, `var_name = expr_nonneg`,
    or `next_v = ...; if next_v <= var_name: next_v = var_name + pos; ...; var_name = next_v`).
    """
    # Require top-level linear statement sequence for var_name updates (or AugAssign += nonneg)
    has_other_nested_mut = False
    top_assigns: List[int] = []
    for idx_s, st in enumerate(stmts):
        if isinstance(st, (ast.Assign, ast.AnnAssign)):
            t = st.targets[0] if (isinstance(st, ast.Assign) and len(st.targets) == 1) else (st.target if isinstance(st, ast.AnnAssign) else None)
            if isinstance(t, ast.Name) and t.id == var_name:
                top_assigns.append(idx_s)
                continue
        if isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name) and st.target.id == var_name:
            if isinstance(st.op, ast.Add) and ((isinstance(st.value, ast.Name) and st.value.id in known_nonneg) or ((_is_exact_int_const(st.value) or -1) >= 0)):
                continue
            return False
        if var_name in collect_assigned_names(st):
            has_other_nested_mut = True
            break
    if has_other_nested_mut:
        return False
    for idx_s in top_assigns:
        st = stmts[idx_s]
        val = st.value  # type: ignore[union-attr]
        if isinstance(val, ast.Name) and val.id in known_nonneg:
            continue
        c0 = _is_exact_int_const(val) if val is not None else None
        if c0 is not None and c0 >= 0:
            continue
        if isinstance(val, ast.Name) and idx_s >= 1:
            nv = val.id
            # Accept a preceding `if nv <= var_name: nv = var_name + pos_or_1` (optionally with nested fallback `if nv <= var_name: ...`)
            prev_st = stmts[idx_s - 1]
            if (
                isinstance(prev_st, ast.If)
                and not prev_st.orelse
                and isinstance(prev_st.test, ast.Compare)
                and len(prev_st.test.ops) == 1
            ):
                op = prev_st.test.ops[0]
                lhs, rhs = prev_st.test.left, prev_st.test.comparators[0]
                is_lb_chk = (
                    (isinstance(op, (ast.LtE, ast.Lt)) and isinstance(lhs, ast.Name) and lhs.id == nv and isinstance(rhs, ast.Name) and rhs.id == var_name)
                    or (isinstance(op, (ast.GtE, ast.Gt)) and isinstance(rhs, ast.Name) and rhs.id == nv and isinstance(lhs, ast.Name) and lhs.id == var_name)
                )
                if is_lb_chk and prev_st.body:
                    first_b = prev_st.body[0]
                    fv = first_b.value if isinstance(first_b, (ast.Assign, ast.AnnAssign)) else None
                    ft = (first_b.targets[0] if (isinstance(first_b, ast.Assign) and len(first_b.targets) == 1) else (first_b.target if isinstance(first_b, ast.AnnAssign) else None))
                    if isinstance(ft, ast.Name) and ft.id == nv and isinstance(fv, ast.BinOp) and isinstance(fv.op, ast.Add):
                        is_v_plus_nonneg = (
                            isinstance(fv.left, ast.Name) and fv.left.id == var_name
                            and ((isinstance(fv.right, ast.Name) and fv.right.id in known_nonneg) or ((_is_exact_int_const(fv.right) or -1) >= 0))
                        )
                        if is_v_plus_nonneg:
                            # If there are further statements in prev_st.body, allow nested lower-bound clamp `if nv <= var_name: nv = var_name + const>=0`
                            rest_ok = True
                            for extra_s in prev_st.body[1:]:
                                if (
                                    isinstance(extra_s, ast.If)
                                    and not extra_s.orelse
                                    and len(extra_s.body) == 1
                                    and isinstance(extra_s.test, ast.Compare)
                                    and len(extra_s.test.ops) == 1
                                    and isinstance(extra_s.test.ops[0], (ast.LtE, ast.Lt))
                                    and isinstance(extra_s.test.left, ast.Name) and extra_s.test.left.id == nv
                                    and isinstance(extra_s.test.comparators[0], ast.Name) and extra_s.test.comparators[0].id == var_name
                                ):
                                    eb = extra_s.body[0]
                                    ev = eb.value if isinstance(eb, (ast.Assign, ast.AnnAssign)) else None
                                    if isinstance(ev, ast.BinOp) and isinstance(ev.op, ast.Add) and isinstance(ev.left, ast.Name) and ev.left.id == var_name and ((_is_exact_int_const(ev.right) or -1) >= 0):
                                        continue
                                rest_ok = False
                                break
                            if rest_ok:
                                continue
        return False
    return True


def collect_caller_list_elem_bounds(
    all_funcs: List[ast.FunctionDef],
    helper_names: Set[str],
    parse_type_fn: Callable[[Optional[ast.AST]], Tuple[str, str, Optional[str]]],
    is_ro_list_fn: Callable[[ast.FunctionDef, str], bool],
) -> Dict[str, Dict[str, Tuple[int, int]]]:
    """
    Inter-procedural proof for unexported helper `list[int]` parameters:
    returns `{helper_name: {param_name: (lo, hi)}}` when every module call site passes
    a local `list[int]` variable whose appended elements all provably lie in `[lo, hi]`.
    """
    func_map = {fn.name: fn for fn in all_funcs}
    helper_int_params: Dict[str, List[Tuple[int, str]]] = {}
    for hname in helper_names:
        hfn = func_map.get(hname)
        if hfn is None:
            continue
        p_list: List[Tuple[int, str]] = []
        for idx, arg in enumerate(hfn.args.args):
            _, _, elem_t = parse_type_fn(arg.annotation)
            if elem_t == "int" and is_ro_list_fn(hfn, arg.arg):
                p_list.append((idx, arg.arg))
        if p_list:
            helper_int_params[hname] = p_list
    if not helper_int_params:
        return {}

    # Reject helpers referenced outside direct `helper(...)` calls
    non_direct_helpers: Set[str] = set()
    for fn in all_funcs:
        fn_nodes = fast_walk(fn)
        call_func_ids = {id(n.func) for n in fn_nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        for n in fn_nodes:
            if isinstance(n, ast.Name) and n.id in helper_int_params and id(n) not in call_func_ids:
                non_direct_helpers.add(n.id)

    # Analyze each caller function's local list[int] element intervals
    caller_local_bounds: Dict[str, Dict[str, Tuple[int, int]]] = {}
    for fn in all_funcs:
        params = {a.arg for a in fn.args.args}
        fn_st_lists = collect_static_tuple_lists(fn)
        pure_ints, base_ivs = analyze_int_intervals(fn, [(a.arg, *parse_type_fn(a.annotation)) for a in fn.args.args], fn_st_lists)
        init_empty: Set[str] = set()
        bad_lists: Set[str] = set(params)
        elem_ivs: Dict[str, List[Tuple[int, int]]] = {}

        def _is_empty_list_node(e: Optional[ast.expr]) -> bool:
            return isinstance(e, ast.List) and len(e.elts) == 0

        def _append_iv(arg_e: ast.expr, ascii_digs: Set[str]) -> Optional[Tuple[int, int]]:
            if isinstance(arg_e, ast.Call) and isinstance(arg_e.func, ast.Name):
                if arg_e.func.id == "int" and len(arg_e.args) == 1 and isinstance(arg_e.args[0], ast.Name):
                    if arg_e.args[0].id in ascii_digs:
                        return (0, 9)
            if (
                isinstance(arg_e, ast.BinOp)
                and isinstance(arg_e.op, ast.Sub)
                and isinstance(arg_e.left, ast.Call)
                and isinstance(arg_e.left.func, ast.Name)
                and arg_e.left.func.id == "ord"
                and len(arg_e.left.args) == 1
                and isinstance(arg_e.left.args[0], ast.Name)
                and arg_e.left.args[0].id in ascii_digs
                and _is_exact_int_const(arg_e.right) == 48
            ):
                return (0, 9)
            iv = eval_int_interval(arg_e, base_ivs, pure_ints)
            if iv is not None and -1_000_000 <= iv[0] and iv[1] <= 1_000_000:
                return iv
            return None

        # Collect ascii digit guards enclosing statements and reject unknown mutations on local lists
        str_names: Set[str] = {a.arg for a in fn.args.args if parse_type_fn(a.annotation)[0] == "str"}
        for n in fast_walk(fn):
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                if parse_type_fn(n.annotation)[0] == "str":
                    str_names.add(n.target.id)

        append_call_ids: Set[int] = set()
        clear_call_ids: Set[int] = set()

        def _scan_stmts(stmts: List[ast.stmt], ascii_digs: Set[str]) -> None:
            for st in stmts:
                if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                    vn = st.target.id
                    _, _, et = parse_type_fn(st.annotation)
                    if et == "int" and _is_empty_list_node(st.value) and vn not in bad_lists:
                        init_empty.add(vn)
                    elif vn in init_empty or et is not None:
                        bad_lists.add(vn)
                elif isinstance(st, ast.Assign):
                    for t in st.targets:
                        if isinstance(t, ast.Name):
                            vn = t.id
                            if len(st.targets) == 1 and _is_empty_list_node(st.value) and vn not in bad_lists:
                                init_empty.add(vn)
                            else:
                                bad_lists.add(vn)
                        else:
                            for sn in fast_walk(t):
                                if isinstance(sn, ast.Name):
                                    bad_lists.add(sn.id)
                elif isinstance(st, ast.AugAssign):
                    for sn in fast_walk(st.target):
                        if isinstance(sn, ast.Name):
                            bad_lists.add(sn.id)
                elif isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) and isinstance(st.value.func, ast.Attribute) and isinstance(st.value.func.value, ast.Name):
                    vn = st.value.func.value.id
                    attr = st.value.func.attr
                    if attr == "append" and len(st.value.args) == 1 and not st.value.keywords:
                        append_call_ids.add(id(st.value))
                        biv = _append_iv(st.value.args[0], ascii_digs)
                        if biv is None:
                            bad_lists.add(vn)
                        else:
                            elem_ivs.setdefault(vn, []).append(biv)
                    elif attr == "clear" and not st.value.args and not st.value.keywords:
                        clear_call_ids.add(id(st.value))
                    else:
                        bad_lists.add(vn)
                elif isinstance(st, ast.If):
                    mut_in_body = {
                        sn.id
                        for sb in st.body
                        for sn in fast_walk(sb)
                        if isinstance(sn, ast.Name) and isinstance(sn.ctx, ast.Store)
                    }
                    new_digs = (ascii_digs - mut_in_body) | {
                        sv for sv in str_names if sv not in mut_in_body and _cond_guards_ascii_digit(st.test, sv)
                    }
                    _scan_stmts(st.body, new_digs)
                    _scan_stmts(st.orelse, ascii_digs)
                elif isinstance(st, (ast.While, ast.For)):
                    _scan_stmts(st.body, ascii_digs)
                    _scan_stmts(st.orelse, ascii_digs)

        _scan_stmts(fn.body, set())
        # Reject any list variable accessed via nested Store or escaping via non-helper calls / unknown attributes
        for n in fast_walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name):
                if id(n) not in append_call_ids and id(n) not in clear_call_ids:
                    if n.func.attr in ("extend", "insert", "pop", "remove", "sort", "reverse"):
                        bad_lists.add(n.func.value.id)
            elif isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in helper_int_params):
                for a in n.args:
                    if isinstance(a, ast.Name) and a.id in init_empty:
                        bad_lists.add(a.id)
            elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and isinstance(n.value, ast.Name):
                bad_lists.add(n.value.id)
        f_bounds: Dict[str, Tuple[int, int]] = {}
        for vn in init_empty - bad_lists:
            ivs = elem_ivs.get(vn)
            if ivs:
                f_bounds[vn] = (min(lo for lo, _ in ivs), max(hi for _, hi in ivs))
        caller_local_bounds[fn.name] = f_bounds

    # Intersect across all call sites of each helper parameter
    agg: Dict[Tuple[str, str], List[Tuple[int, int]]] = {}
    unproven: Set[Tuple[str, str]] = set()
    for fn in all_funcs:
        f_bnds = caller_local_bounds.get(fn.name, {})
        for n in fast_walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in helper_int_params:
                hname = n.func.id
                if hname in non_direct_helpers or n.keywords:
                    for _, pname in helper_int_params[hname]:
                        unproven.add((hname, pname))
                    continue
                for idx, pname in helper_int_params[hname]:
                    if idx < len(n.args) and isinstance(n.args[idx], ast.Name) and n.args[idx].id in f_bnds:
                        agg.setdefault((hname, pname), []).append(f_bnds[n.args[idx].id])
                    else:
                        unproven.add((hname, pname))
    out: Dict[str, Dict[str, Tuple[int, int]]] = {}
    for (hname, pname), ivs in agg.items():
        if (hname, pname) not in unproven and ivs:
            out.setdefault(hname, {})[pname] = (min(lo for lo, _ in ivs), max(hi for _, hi in ivs))
    return out


def collect_strview_params(
    all_nodes: List[ast.FunctionDef],
    parse_type_annotation,
    func_pystr_params: Dict[str, Set[int]],
    byte_stream_plans: Dict[str, Dict[str, Any]],
    return_origins: Dict[str, object],
) -> Dict[str, Set[int]]:
    """
    Identify unmutated, unsubscripted `str` parameters safely lowerable as zero-copy
    `_StrView` (borrowed CPython UTF-8 pointer + byte_len + cp_len).
    """
    _SAFE_STR_METHODS = frozenset({
        "startswith", "endswith", "find", "rfind", "index", "rindex", "count",
        "strip", "lstrip", "rstrip", "replace", "split", "rsplit", "partition", "rpartition",
        "join", "lower", "upper", "isascii", "isdigit", "isalpha", "isalnum", "isspace", "splitlines",
        "removeprefix", "removesuffix", "zfill",
    })
    _SAFE_STR_ARG_METHODS = frozenset({
        "find", "rfind", "index", "rindex", "count",
        "strip", "lstrip", "rstrip", "replace", "split", "rsplit", "partition", "rpartition",
        "startswith", "endswith", "join", "removeprefix", "removesuffix",
    })
    func_map = {fn.name: fn for fn in all_nodes}
    strview_params: Dict[str, Set[int]] = {fn.name: set() for fn in all_nodes}
    call_deps: Dict[Tuple[str, int], List[Tuple[str, int]]] = {}

    for fn in all_nodes:
        body_mod = ast.Module(body=fn.body, type_ignores=[])
        body_nodes, parent_map = fast_walk_with_parents(body_mod)
        assigned = collect_assigned_names(body_mod)
        ps = func_pystr_params.get(fn.name, set())
        bs_param = byte_stream_plans[fn.name]["str_param"] if fn.name in byte_stream_plans else None
        ro = return_origins.get(fn.name)
        slice_spec = getattr(ro, "slice_list_str", None) if ro is not None else None
        slice_names = set(slice_spec[1]) if slice_spec is not None else set()

        for idx, arg in enumerate(fn.args.args):
            if not arg.annotation:
                continue
            py_t, m_t, elem_t = parse_type_annotation(arg.annotation)
            if elem_t is not None or py_t != "str" or m_t != "String":
                continue
            if idx in ps or arg.arg == bs_param or arg.arg in slice_names or arg.arg in assigned:
                continue

            ok = True
            deps: List[Tuple[str, int]] = []
            for node in body_nodes:
                if isinstance(node, ast.Name) and node.id == arg.arg:
                    if not isinstance(node.ctx, ast.Load):
                        ok = False
                        break
                    p = parent_map.get(id(node))
                    if isinstance(p, ast.Call) and isinstance(p.func, ast.Name):
                        if p.func.id in ("len", "bool", "str", "int") and len(p.args) == 1 and p.args[0] is node and not p.keywords:
                            continue
                        if p.func.id in func_map and not p.keywords:
                            matched = [c_i for c_i, ca in enumerate(p.args) if ca is node]
                            if len(matched) == 1 and len(p.args) == len(func_map[p.func.id].args.args):
                                deps.append((p.func.id, matched[0]))
                                continue
                    if isinstance(p, ast.BinOp) and isinstance(p.op, ast.Add):
                        continue
                    if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
                        continue
                    if isinstance(p, (ast.If, ast.While, ast.IfExp)) and p.test is node:
                        continue
                    if isinstance(p, ast.BoolOp) or (isinstance(p, ast.comprehension) and node in p.ifs):
                        continue
                    if isinstance(p, (ast.For, ast.comprehension)) and p.iter is node:
                        continue
                    if isinstance(p, ast.Return) and p.value is node:
                        continue
                    if isinstance(p, ast.Compare) and all(
                        isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn))
                        for op in p.ops
                    ):
                        continue
                    if isinstance(p, ast.Attribute) and p.value is node and p.attr in _SAFE_STR_METHODS:
                        gp = parent_map.get(id(p))
                        if isinstance(gp, ast.Call) and gp.func is p and not gp.keywords:
                            continue
                    if isinstance(p, ast.Call) and isinstance(p.func, ast.Attribute) and p.func.attr in _SAFE_STR_ARG_METHODS and not p.keywords:
                        if p.args and node in p.args:
                            continue
                    if isinstance(p, ast.FormattedValue) and p.value is node and p.format_spec is None and p.conversion in (-1, ord("s")):
                        continue
                    ok = False
                    break
            if ok:
                strview_params[fn.name].add(idx)
                if deps:
                    call_deps[(fn.name, idx)] = deps

    changed = True
    while changed:
        changed = False
        for (fname, idx), deps in list(call_deps.items()):
            if idx not in strview_params.get(fname, ()):
                continue
            for callee, c_i in deps:
                if c_i not in strview_params.get(callee, ()):
                    strview_params[fname].discard(idx)
                    changed = True
                    break

    return strview_params


def collect_strview_list_params(
    all_nodes: List[ast.FunctionDef],
    parse_type_annotation,
    func_pystr_list_params: Dict[str, Set[int]],
    return_origins: Dict[str, object],
    borrowed_list_is_read_only,
) -> Dict[str, Set[int]]:
    """
    Identify read-only `list[str]` parameters safe to borrow via zero-copy `_PyListStrView`
    instead of allocating a copied `List[String]`.
    """
    result: Dict[str, Set[int]] = {fn.name: set() for fn in all_nodes}
    for fn in all_nodes:
        body_mod = ast.Module(body=fn.body, type_ignores=[])
        plan = return_origins.get(fn.name)
        ret_set = getattr(plan, "returned", set()) if plan is not None else set()
        ps_lists = func_pystr_list_params.get(fn.name, set())
        body_nodes: Optional[List[ast.AST]] = None
        parent_map: Optional[Dict[int, ast.AST]] = None

        for idx, arg in enumerate(fn.args.args):
            if not arg.annotation:
                continue
            py_t, _, elem_t = parse_type_annotation(arg.annotation)
            if py_t != "list[str]" or elem_t != "str":
                continue
            if idx in ret_set or idx in ps_lists or not borrowed_list_is_read_only(fn, arg.arg):
                continue

            if body_nodes is None:
                body_nodes, parent_map = fast_walk_with_parents(body_mod)
            assert parent_map is not None
            ok = True
            for node in body_nodes:
                if isinstance(node, ast.Name) and node.id == arg.arg:
                    if not isinstance(node.ctx, ast.Load):
                        ok = False
                        break
                    p = parent_map.get(id(node))
                    if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
                        continue
                    if isinstance(p, (ast.If, ast.While, ast.IfExp)) and p.test is node:
                        continue
                    if isinstance(p, ast.BoolOp):
                        continue
                    if isinstance(p, ast.For) and p.iter is node:
                        continue
                    if isinstance(p, ast.Subscript) and p.value is node and not isinstance(p.slice, ast.Slice):
                        gp = parent_map.get(id(p))
                        if isinstance(gp, ast.Return) and gp.value is p:
                            ok = False
                            break
                        continue
                    if (
                        isinstance(p, ast.Compare)
                        and p.left is not node
                        and len(p.ops) == len(p.comparators)
                        and all(c is not node or isinstance(op, (ast.In, ast.NotIn)) for op, c in zip(p.ops, p.comparators))
                    ):
                        continue
                    if isinstance(p, ast.Call) and isinstance(p.func, ast.Name):
                        cid = p.func.id
                        if cid in ("len", "bool", "reversed") and len(p.args) == 1 and p.args[0] is node and not p.keywords:
                            continue
                        if cid == "sorted" and len(p.args) == 1 and p.args[0] is node and all(kw.arg == "reverse" for kw in p.keywords):
                            continue
                        if cid == "enumerate" and p.args and p.args[0] is node and all(kw.arg == "start" for kw in p.keywords):
                            continue
                    if isinstance(p, ast.Attribute) and p.value is node and p.attr in ("count", "index"):
                        gp = parent_map.get(id(p))
                        if isinstance(gp, ast.Call) and gp.func is p and not gp.keywords:
                            continue
                    if (
                        isinstance(p, ast.Assign)
                        and len(p.targets) == 1
                        and isinstance(p.targets[0], (ast.Tuple, ast.List))
                        and p.value is node
                    ):
                        continue
                    ok = False
                    break
            if ok:
                result[fn.name].add(idx)
    return result


_PURE_READ_LIST_BUILTINS: FrozenSet[str] = frozenset({
    "len",
    "bool",
    "sorted",
    "enumerate",
    "zip",
    "reversed",
    "any",
    "all",
    "min",
    "max",
    "sum",
    "tuple",
    "set",
})


def collect_immutable_nonaliased_seq_vars(
    func_def: ast.FunctionDef,
    param_names: Set[str],
) -> Tuple[Set[str], Dict[str, int]]:
    """
    Identify parameters and top-level local sequence variables that are never
    mutated, reassigned, escaped, or aliased anywhere in ``func_def``.
    """
    nodes, parent_map = fast_walk_with_parents(func_def)
    top_defs: Dict[str, int] = {}
    disqualified: Set[str] = set()
    store_counts: Dict[str, int] = {}

    for stmt_idx, st in enumerate(func_def.body):
        if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
            nm = st.targets[0].id
            if nm not in top_defs:
                top_defs[nm] = stmt_idx
        elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
            nm = st.target.id
            if nm not in top_defs:
                top_defs[nm] = stmt_idx

    for nd in nodes:
        if isinstance(nd, ast.Name):
            nm = nd.id
            if isinstance(nd.ctx, (ast.Store, ast.Del)):
                store_counts[nm] = store_counts.get(nm, 0) + 1
        elif isinstance(nd, ast.AugAssign) and isinstance(nd.target, ast.Name):
            disqualified.add(nd.target.id)
        elif isinstance(nd, ast.Delete):
            for dt in nd.targets:
                if isinstance(dt, ast.Name):
                    disqualified.add(dt.id)
                elif isinstance(dt, ast.Subscript) and isinstance(dt.value, ast.Name):
                    disqualified.add(dt.value.id)
        elif isinstance(nd, ast.Attribute) and isinstance(nd.value, ast.Name):
            if nd.attr not in ("count", "index"):
                disqualified.add(nd.value.id)

    candidates: Set[str] = set()
    for nm in param_names:
        if nm not in disqualified and store_counts.get(nm, 0) == 0:
            candidates.add(nm)
    for nm, def_idx in top_defs.items():
        if nm in param_names or nm in disqualified or store_counts.get(nm, 0) != 1:
            continue
        def_stmt = func_def.body[def_idx]
        def_target = def_stmt.targets[0] if isinstance(def_stmt, ast.Assign) else def_stmt.target  # type: ignore[union-attr]
        if any(isinstance(sub, ast.Name) and sub is def_target for sub in fast_walk(def_stmt)):
            # Verify nm is not read before or inside its own defining statement.
            def_node_ids = {id(sub) for sub in fast_walk(def_stmt)}
            if any(isinstance(sub, ast.Name) and sub.id == nm and sub is not def_target for sub in nodes if id(sub) in def_node_ids):
                continue
            read_before = False
            for pre_st in func_def.body[:def_idx]:
                if any(isinstance(sub, ast.Name) and sub.id == nm for sub in fast_walk(pre_st)):
                    read_before = True
                    break
            if read_before:
                continue
            candidates.add(nm)

    if not candidates:
        return set(), {}

    for nd in nodes:
        if not isinstance(nd, ast.Name) or not isinstance(nd.ctx, ast.Load) or nd.id not in candidates:
            continue
        nm = nd.id
        p = parent_map.get(id(nd))
        if isinstance(p, ast.Subscript) and p.value is nd:
            gp = parent_map.get(id(p))
            _is_pure_slice_read = (
                isinstance(p.slice, ast.Slice)
                and isinstance(p.ctx, ast.Load)
                and isinstance(gp, ast.Call)
                and isinstance(gp.func, ast.Name)
                and gp.func.id in ("min", "max", "sum")
                and not gp.keywords
                and len(gp.args) == 1
                and gp.args[0] is p
            )
            if (isinstance(p.slice, ast.Slice) and not _is_pure_slice_read) or not isinstance(p.ctx, ast.Load) or isinstance(gp, ast.Delete):
                disqualified.add(nm)
            continue
        if isinstance(p, (ast.For, ast.comprehension)) and p.iter is nd:
            continue
        if (
            isinstance(p, ast.Compare)
            and p.left is not nd
            and len(p.ops) == len(p.comparators)
            and all(c is not nd or isinstance(op, (ast.In, ast.NotIn)) for op, c in zip(p.ops, p.comparators))
        ):
            continue
        if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
            continue
        if isinstance(p, ast.BoolOp):
            continue
        if isinstance(p, (ast.If, ast.While, ast.IfExp)) and p.test is nd:
            continue
        if isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id in _PURE_READ_LIST_BUILTINS:
            # Builtin read calls do not alias or mutate the sequence.
            continue
        if isinstance(p, ast.Attribute) and p.value is nd and p.attr in ("count", "index"):
            gp = parent_map.get(id(p))
            if isinstance(gp, ast.Call) and gp.func is p and not gp.keywords:
                continue
        if isinstance(p, ast.Return) and p.value is nd:
            continue
        disqualified.add(nm)

    valid = candidates - disqualified
    def_map = {nm: (-1 if nm in param_names else top_defs[nm]) for nm in valid}
    return valid, def_map


def collect_loop_membership_candidates(
    for_node: ast.For,
    immutable_seqs: Set[str],
) -> List[str]:
    """Return sorted immutable sequence variable names queried by `in`/`not in` in ``for_node``."""
    if not immutable_seqs:
        return []
    found: Set[str] = set()
    for st in for_node.body:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Compare)
                and len(nd.ops) == 1
                and isinstance(nd.ops[0], (ast.In, ast.NotIn))
                and len(nd.comparators) == 1
                and isinstance(nd.comparators[0], ast.Name)
                and nd.comparators[0].id in immutable_seqs
            ):
                found.add(nd.comparators[0].id)
    return sorted(found)


def collect_loop_invariant_len_vars(
    stmts: List[ast.stmt],
    loop_mutated: Set[str],
    candidate_str_vars: Set[str],
) -> List[str]:
    """
    Return sorted loop-invariant string variables whose `len(s)` is evaluated inside ``stmts``.
    """
    if not candidate_str_vars:
        return []
    inv_vars = candidate_str_vars - loop_mutated
    if not inv_vars:
        return []
    found: Set[str] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Name)
                and nd.func.id == "len"
                and len(nd.args) == 1
                and not nd.keywords
                and isinstance(nd.args[0], ast.Name)
                and nd.args[0].id in inv_vars
            ):
                found.add(nd.args[0].id)
    return sorted(found)


def _is_pure_invariant_int_expr(
    expr: ast.expr,
    forbidden: Set[str],
    pure_ints: Set[str],
    immutable_seqs: Optional[Set[str]] = None,
) -> bool:
    if isinstance(expr, ast.Name):
        return expr.id not in forbidden and expr.id in pure_ints
    if isinstance(expr, ast.Constant):
        return type(expr.value) is int and abs(expr.value) <= _INT62_MAX
    if isinstance(expr, ast.BinOp):
        return (
            isinstance(expr.op, (ast.Add, ast.Sub, ast.Mult))
            and _is_pure_invariant_int_expr(expr.left, forbidden, pure_ints, immutable_seqs)
            and _is_pure_invariant_int_expr(expr.right, forbidden, pure_ints, immutable_seqs)
        )
    if isinstance(expr, ast.UnaryOp):
        return (
            isinstance(expr.op, (ast.USub, ast.UAdd))
            and _is_pure_invariant_int_expr(expr.operand, forbidden, pure_ints, immutable_seqs)
        )
    if (
        immutable_seqs is not None
        and isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Name)
        and expr.func.id == "len"
        and not expr.keywords
        and len(expr.args) == 1
        and isinstance(expr.args[0], ast.Name)
        and expr.args[0].id in immutable_seqs
        and expr.args[0].id not in forbidden
    ):
        return True
    return False


def analyze_sliding_window_int_sum(
    for_node: ast.For,
    immutable_seqs: Set[str],
    pure_int_vars: Set[str],
    int_seq_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Recognize an inner contiguous `O(W)` integer summation loop inside a unit-step
    outer `range` loop (`O(N * W) -> O(N)` sliding update when safe at runtime).
    """
    eligible_seqs = immutable_seqs & int_seq_vars
    if not eligible_seqs or for_node.orelse or len(for_node.body) < 2:
        return None
    if not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    if len(for_node.iter.args) == 3 and _is_exact_int_const(for_node.iter.args[2]) != 1:
        return None
    start_expr: ast.expr = (
        ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
    )
    stop_expr: ast.expr = (
        for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]
    )

    outer_mut: Set[str] = set()
    for st in for_node.body:
        outer_mut |= collect_assigned_names(st)
    if ivar in outer_mut:
        return None
    if not (
        _is_pure_invariant_int_expr(start_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
        and _is_pure_invariant_int_expr(stop_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
    ):
        return None

    for idx in range(len(for_node.body) - 1):
        st_acc = for_node.body[idx]
        st_loop = for_node.body[idx + 1]
        acc_var: Optional[str] = None
        if (
            isinstance(st_acc, ast.Assign)
            and len(st_acc.targets) == 1
            and isinstance(st_acc.targets[0], ast.Name)
            and _is_exact_int_const(st_acc.value) == 0
        ):
            acc_var = st_acc.targets[0].id
        elif (
            isinstance(st_acc, ast.AnnAssign)
            and isinstance(st_acc.target, ast.Name)
            and st_acc.value is not None
            and _is_exact_int_const(st_acc.value) == 0
            and isinstance(st_acc.annotation, ast.Name)
            and st_acc.annotation.id == "int"
        ):
            acc_var = st_acc.target.id
        if acc_var is None or acc_var not in pure_int_vars or acc_var == ivar:
            continue

        if (
            not isinstance(st_loop, ast.For)
            or st_loop.orelse
            or not isinstance(st_loop.target, ast.Name)
            or len(st_loop.body) != 1
        ):
            continue
        jvar = st_loop.target.id
        if jvar in (ivar, acc_var):
            continue
        # Reject if Python's leaked loop variable `jvar` is read outside `st_loop`.
        leaked = False
        for o_idx, ost in enumerate(for_node.body):
            if o_idx == idx + 1:
                continue
            if any(isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id == jvar for nd in fast_walk(ost)):
                leaked = True
                break
        if leaked:
            continue

        if not (
            isinstance(st_loop.iter, ast.Call)
            and isinstance(st_loop.iter.func, ast.Name)
            and st_loop.iter.func.id == "range"
            and not st_loop.iter.keywords
            and len(st_loop.iter.args) in (1, 2, 3)
        ):
            continue
        if len(st_loop.iter.args) == 3 and _is_exact_int_const(st_loop.iter.args[2]) != 1:
            continue

        s1 = st_loop.body[0]
        rhs_sub: Optional[ast.expr] = None
        if isinstance(s1, ast.AugAssign) and isinstance(s1.target, ast.Name) and s1.target.id == acc_var and isinstance(s1.op, ast.Add):
            rhs_sub = s1.value
        elif (
            isinstance(s1, ast.Assign)
            and len(s1.targets) == 1
            and isinstance(s1.targets[0], ast.Name)
            and s1.targets[0].id == acc_var
            and isinstance(s1.value, ast.BinOp)
            and isinstance(s1.value.op, ast.Add)
        ):
            if isinstance(s1.value.left, ast.Name) and s1.value.left.id == acc_var:
                rhs_sub = s1.value.right
            elif isinstance(s1.value.right, ast.Name) and s1.value.right.id == acc_var:
                rhs_sub = s1.value.left
        if (
            not isinstance(rhs_sub, ast.Subscript)
            or isinstance(rhs_sub.slice, ast.Slice)
            or not isinstance(rhs_sub.value, ast.Name)
            or rhs_sub.value.id not in eligible_seqs
        ):
            continue
        seq_var = rhs_sub.value.id
        sl = rhs_sub.slice

        w_expr: Optional[ast.expr] = None
        if len(st_loop.iter.args) >= 2 and isinstance(st_loop.iter.args[0], ast.Name) and st_loop.iter.args[0].id == ivar:
            # Form A: for j in range(i, i + w): acc += seq[j]
            stop_j = st_loop.iter.args[1]
            if isinstance(sl, ast.Name) and sl.id == jvar and isinstance(stop_j, ast.BinOp) and isinstance(stop_j.op, ast.Add):
                if isinstance(stop_j.left, ast.Name) and stop_j.left.id == ivar:
                    w_expr = stop_j.right
                elif isinstance(stop_j.right, ast.Name) and stop_j.right.id == ivar:
                    w_expr = stop_j.left
        elif len(st_loop.iter.args) == 1 or _is_exact_int_const(st_loop.iter.args[0]) == 0:
            # Form B: for j in range(w): acc += seq[i + j]
            cand_w = st_loop.iter.args[0] if len(st_loop.iter.args) == 1 else st_loop.iter.args[1]
            if isinstance(sl, ast.BinOp) and isinstance(sl.op, ast.Add):
                if (
                    isinstance(sl.left, ast.Name) and sl.left.id == ivar
                    and isinstance(sl.right, ast.Name) and sl.right.id == jvar
                ) or (
                    isinstance(sl.right, ast.Name) and sl.right.id == ivar
                    and isinstance(sl.left, ast.Name) and sl.left.id == jvar
                ):
                    w_expr = cand_w
        if w_expr is None or not _is_pure_invariant_int_expr(w_expr, outer_mut | {ivar, jvar, acc_var}, pure_int_vars, immutable_seqs):
            continue
        return {
            "stmt_idx": idx,
            "ivar": ivar,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "acc_var": acc_var,
            "seq_var": seq_var,
            "w_expr": w_expr,
            "inner_stmt": st_loop,
            "acc_stmt": st_acc,
        }
    return None





def collect_loop_invariant_reductions(
    stmts: List[ast.stmt],
    immutable_seqs: Set[str],
    eligible_seq_vars: Set[str],
) -> List[Tuple[str, str]]:
    """
    Identify sorted `(fn_name, seq_var)` pairs where single-argument `min(s)`,
    `max(s)`, or `sum(s)` (no keywords, no start argument) is called inside a
    loop over a proven immutable, non-aliased int/float sequence `s`.
    """
    allowed = immutable_seqs & eligible_seq_vars
    if not allowed:
        return []
    found: Set[Tuple[str, str]] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Name)
                and nd.func.id in ("min", "max", "sum")
                and not nd.keywords
                and len(nd.args) == 1
                and isinstance(nd.args[0], ast.Name)
                and nd.args[0].id in allowed
            ):
                found.add((nd.func.id, nd.args[0].id))
    return sorted(found)


def analyze_prefix_int_sum(
    for_node: ast.For,
    immutable_seqs: Set[str],
    pure_int_vars: Set[str],
    int_seq_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Recognize an inner prefix integer summation loop inside a unit-step outer
    `range` loop:
      - `for j in range(i): acc += seq[j]`         (delta = 0)
      - `for j in range(0, i): acc += seq[j]`      (delta = 0)
      - `for j in range(i + 1): acc += seq[j]`     (delta = 1)
      - `for j in range(0, i + 1): acc += seq[j]`  (delta = 1)
    Transforms O(N^2) cumulative recalculation into O(N) Int128 running accumulation.
    """
    eligible_seqs = immutable_seqs & int_seq_vars
    if not eligible_seqs or for_node.orelse or not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    if len(for_node.iter.args) == 3 and _is_exact_int_const(for_node.iter.args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
    stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]

    outer_mut: Set[str] = set()
    for st in for_node.body:
        outer_mut |= collect_assigned_names(st)
    if ivar in outer_mut:
        return None
    if not (
        _is_pure_invariant_int_expr(start_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
        and _is_pure_invariant_int_expr(stop_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
    ):
        return None

    for idx in range(len(for_node.body) - 1):
        st_acc = for_node.body[idx]
        st_loop = for_node.body[idx + 1]
        acc_var: Optional[str] = None
        if (
            isinstance(st_acc, ast.Assign)
            and len(st_acc.targets) == 1
            and isinstance(st_acc.targets[0], ast.Name)
            and _is_exact_int_const(st_acc.value) == 0
        ):
            acc_var = st_acc.targets[0].id
        elif (
            isinstance(st_acc, ast.AnnAssign)
            and isinstance(st_acc.target, ast.Name)
            and st_acc.value is not None
            and _is_exact_int_const(st_acc.value) == 0
            and isinstance(st_acc.annotation, ast.Name)
            and st_acc.annotation.id == "int"
        ):
            acc_var = st_acc.target.id
        if acc_var is None or acc_var not in pure_int_vars or acc_var == ivar:
            continue
        if (
            not isinstance(st_loop, ast.For)
            or st_loop.orelse
            or not isinstance(st_loop.target, ast.Name)
            or len(st_loop.body) != 1
        ):
            continue
        jvar = st_loop.target.id
        if jvar in (ivar, acc_var):
            continue
        # Reject if Python's leaked inner loop var `jvar` is read outside `st_loop`.
        if any(
            any(isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id == jvar for nd in fast_walk(ost))
            for o_idx, ost in enumerate(for_node.body)
            if o_idx != idx + 1
        ):
            continue
        if not (
            isinstance(st_loop.iter, ast.Call)
            and isinstance(st_loop.iter.func, ast.Name)
            and st_loop.iter.func.id == "range"
            and not st_loop.iter.keywords
            and len(st_loop.iter.args) in (1, 2, 3)
        ):
            continue
        if len(st_loop.iter.args) == 3 and _is_exact_int_const(st_loop.iter.args[2]) != 1:
            continue
        if len(st_loop.iter.args) == 1:
            stop_j = st_loop.iter.args[0]
        elif _is_exact_int_const(st_loop.iter.args[0]) == 0:
            stop_j = st_loop.iter.args[1]
        else:
            continue

        delta: Optional[int] = None
        if isinstance(stop_j, ast.Name) and stop_j.id == ivar:
            delta = 0
        elif isinstance(stop_j, ast.BinOp) and isinstance(stop_j.op, ast.Add):
            if isinstance(stop_j.left, ast.Name) and stop_j.left.id == ivar and _is_exact_int_const(stop_j.right) == 1:
                delta = 1
            elif isinstance(stop_j.right, ast.Name) and stop_j.right.id == ivar and _is_exact_int_const(stop_j.left) == 1:
                delta = 1
        if delta is None:
            continue

        s1 = st_loop.body[0]
        rhs_sub: Optional[ast.expr] = None
        if isinstance(s1, ast.AugAssign) and isinstance(s1.target, ast.Name) and s1.target.id == acc_var and isinstance(s1.op, ast.Add):
            rhs_sub = s1.value
        elif (
            isinstance(s1, ast.Assign)
            and len(s1.targets) == 1
            and isinstance(s1.targets[0], ast.Name)
            and s1.targets[0].id == acc_var
            and isinstance(s1.value, ast.BinOp)
            and isinstance(s1.value.op, ast.Add)
        ):
            if isinstance(s1.value.left, ast.Name) and s1.value.left.id == acc_var:
                rhs_sub = s1.value.right
            elif isinstance(s1.value.right, ast.Name) and s1.value.right.id == acc_var:
                rhs_sub = s1.value.left
        if (
            not isinstance(rhs_sub, ast.Subscript)
            or isinstance(rhs_sub.slice, ast.Slice)
            or not isinstance(rhs_sub.value, ast.Name)
            or rhs_sub.value.id not in eligible_seqs
            or not (isinstance(rhs_sub.slice, ast.Name) and rhs_sub.slice.id == jvar)
        ):
            continue
        return {
            "stmt_idx": idx,
            "ivar": ivar,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "acc_var": acc_var,
            "seq_var": rhs_sub.value.id,
            "delta": delta,
            "inner_stmt": st_loop,
            "acc_stmt": st_acc,
        }
    return None


_PF_CMP_OPS: Dict[type, str] = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}
_PF_CMP_FLIP: Dict[str, str] = {
    "==": "==",
    "!=": "!=",
    "<": ">",
    "<=": ">=",
    ">": "<",
    ">=": "<=",
}


def analyze_prefix_int_count(
    for_node: ast.For,
    immutable_seqs: Set[str],
    pure_int_vars: Set[str],
    int_seq_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Recognize an inner prefix conditional counting loop inside a unit-step outer
    `range` loop:
      - `c = 0; for j in range(i): if seq[j] <cmp> thr: c += 1`         (delta = 0)
      - `c = 0; for j in range(0, i): if seq[j] <cmp> thr: c += 1`      (delta = 0)
      - `c = 0; for j in range(i + 1): if seq[j] <cmp> thr: c += 1`     (delta = 1)
      - `c = 0; for j in range(0, i + 1): if seq[j] <cmp> thr: c += 1`  (delta = 1)
    where `seq` is immutable/non-aliased `List[Int]` or contiguous int pointer,
    `<cmp>` is in `(==, !=, <, <=, >, >=)`, and `thr` is a loop-invariant exact
    int constant or pure int variable. Lowers O(N^2) to O(N) incremental counting.
    """
    eligible_seqs = immutable_seqs & int_seq_vars
    if not eligible_seqs or for_node.orelse or not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    if len(for_node.iter.args) == 3 and _is_exact_int_const(for_node.iter.args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
    stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]

    outer_mut: Set[str] = set()
    for st in for_node.body:
        outer_mut |= collect_assigned_names(st)
    if ivar in outer_mut:
        return None
    def _is_pfc_bound(expr: ast.expr) -> bool:
        if _is_pure_invariant_int_expr(expr, outer_mut | {ivar}, pure_int_vars):
            return True
        return (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "len"
            and not expr.keywords
            and len(expr.args) == 1
            and isinstance(expr.args[0], ast.Name)
            and expr.args[0].id in eligible_seqs
            and expr.args[0].id not in outer_mut
        )

    if not (_is_pfc_bound(start_expr) and _is_pfc_bound(stop_expr)):
        return None

    for idx in range(len(for_node.body) - 1):
        st_acc = for_node.body[idx]
        st_loop = for_node.body[idx + 1]
        acc_var: Optional[str] = None
        if (
            isinstance(st_acc, ast.Assign)
            and len(st_acc.targets) == 1
            and isinstance(st_acc.targets[0], ast.Name)
            and _is_exact_int_const(st_acc.value) == 0
        ):
            acc_var = st_acc.targets[0].id
        elif (
            isinstance(st_acc, ast.AnnAssign)
            and isinstance(st_acc.target, ast.Name)
            and st_acc.value is not None
            and _is_exact_int_const(st_acc.value) == 0
            and isinstance(st_acc.annotation, ast.Name)
            and st_acc.annotation.id == "int"
        ):
            acc_var = st_acc.target.id
        if acc_var is None or acc_var not in pure_int_vars or acc_var == ivar:
            continue
        if (
            not isinstance(st_loop, ast.For)
            or st_loop.orelse
            or not isinstance(st_loop.target, ast.Name)
            or len(st_loop.body) != 1
        ):
            continue
        jvar = st_loop.target.id
        if jvar in (ivar, acc_var):
            continue
        if any(
            any(isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id == jvar for nd in fast_walk(ost))
            for o_idx, ost in enumerate(for_node.body)
            if o_idx != idx + 1
        ):
            continue
        if not (
            isinstance(st_loop.iter, ast.Call)
            and isinstance(st_loop.iter.func, ast.Name)
            and st_loop.iter.func.id == "range"
            and not st_loop.iter.keywords
            and len(st_loop.iter.args) in (1, 2, 3)
        ):
            continue
        if len(st_loop.iter.args) == 3 and _is_exact_int_const(st_loop.iter.args[2]) != 1:
            continue
        if len(st_loop.iter.args) == 1:
            stop_j = st_loop.iter.args[0]
        elif _is_exact_int_const(st_loop.iter.args[0]) == 0:
            stop_j = st_loop.iter.args[1]
        else:
            continue

        delta: Optional[int] = None
        if isinstance(stop_j, ast.Name) and stop_j.id == ivar:
            delta = 0
        elif isinstance(stop_j, ast.BinOp) and isinstance(stop_j.op, ast.Add):
            if isinstance(stop_j.left, ast.Name) and stop_j.left.id == ivar and _is_exact_int_const(stop_j.right) == 1:
                delta = 1
            elif isinstance(stop_j.right, ast.Name) and stop_j.right.id == ivar and _is_exact_int_const(stop_j.left) == 1:
                delta = 1
        if delta is None:
            continue

        if_st = st_loop.body[0]
        if not (
            isinstance(if_st, ast.If)
            and not if_st.orelse
            and len(if_st.body) == 1
            and isinstance(if_st.test, ast.Compare)
            and len(if_st.test.ops) == 1
            and len(if_st.test.comparators) == 1
            and type(if_st.test.ops[0]) in _PF_CMP_OPS
        ):
            continue
        b0 = if_st.body[0]
        inc_ok = False
        if (
            isinstance(b0, ast.AugAssign)
            and isinstance(b0.target, ast.Name)
            and b0.target.id == acc_var
            and isinstance(b0.op, ast.Add)
            and _is_exact_int_const(b0.value) == 1
        ):
            inc_ok = True
        elif (
            isinstance(b0, ast.Assign)
            and len(b0.targets) == 1
            and isinstance(b0.targets[0], ast.Name)
            and b0.targets[0].id == acc_var
            and isinstance(b0.value, ast.BinOp)
            and isinstance(b0.value.op, ast.Add)
        ):
            if (
                (isinstance(b0.value.left, ast.Name) and b0.value.left.id == acc_var and _is_exact_int_const(b0.value.right) == 1)
                or (isinstance(b0.value.right, ast.Name) and b0.value.right.id == acc_var and _is_exact_int_const(b0.value.left) == 1)
            ):
                inc_ok = True
        if not inc_ok:
            continue

        cmp_sym = _PF_CMP_OPS[type(if_st.test.ops[0])]
        lhs_e = if_st.test.left
        rhs_e = if_st.test.comparators[0]

        def _is_seq_j(expr: ast.expr) -> Optional[str]:
            if (
                isinstance(expr, ast.Subscript)
                and not isinstance(expr.slice, ast.Slice)
                and isinstance(expr.value, ast.Name)
                and expr.value.id in eligible_seqs
                and isinstance(expr.slice, ast.Name)
                and expr.slice.id == jvar
            ):
                return expr.value.id
            return None

        def _is_inv_int_thr(expr: ast.expr) -> bool:
            if _is_exact_int_const(expr) is not None:
                return True
            return (
                isinstance(expr, ast.Name)
                and expr.id in pure_int_vars
                and expr.id not in (outer_mut | {ivar, jvar, acc_var})
            )

        seq_nm = _is_seq_j(lhs_e)
        thr_expr: Optional[ast.expr] = None
        if seq_nm is not None and _is_inv_int_thr(rhs_e):
            thr_expr = rhs_e
        else:
            seq_nm = _is_seq_j(rhs_e)
            if seq_nm is not None and _is_inv_int_thr(lhs_e):
                thr_expr = lhs_e
                cmp_sym = _PF_CMP_FLIP[cmp_sym]
        if seq_nm is None or thr_expr is None:
            continue

        return {
            "stmt_idx": idx,
            "ivar": ivar,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "acc_var": acc_var,
            "seq_var": seq_nm,
            "delta": delta,
            "cmp_op": cmp_sym,
            "thr_expr": thr_expr,
            "inner_stmt": st_loop,
            "acc_stmt": st_acc,
        }
    return None


def analyze_arith_range_sum(
    for_node: ast.For,
    pure_int_vars: Set[str],
    declared_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Recognize a pure arithmetic progression summation loop:
      - `for i in range(stop): acc += i`
      - `for i in range(start, stop): acc += i`
      - `for i in range(start, stop, step): acc += i`
      (or `acc = acc + i` / `acc = i + acc`)
    Lowers O(N) iteration into O(1) exact Int128 Gauss summation with overflow
    parity and exact runtime `step == 0` ValueError fallback.
    """
    if for_node.orelse or len(for_node.body) != 1 or not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    args = for_node.iter.args
    start_expr: ast.expr = ast.Constant(value=0) if len(args) == 1 else args[0]
    stop_expr: ast.expr = args[0] if len(args) == 1 else args[1]
    step_expr: ast.expr = ast.Constant(value=1) if len(args) < 3 else args[2]
    # Reject explicit constant step == 0 so original loop raises ValueError cleanly.
    if _is_exact_int_const(step_expr) == 0:
        return None

    st0 = for_node.body[0]
    acc_var: Optional[str] = None
    if isinstance(st0, ast.AugAssign) and isinstance(st0.target, ast.Name) and isinstance(st0.op, ast.Add):
        if isinstance(st0.value, ast.Name) and st0.value.id == ivar:
            acc_var = st0.target.id
    elif (
        isinstance(st0, ast.Assign)
        and len(st0.targets) == 1
        and isinstance(st0.targets[0], ast.Name)
        and isinstance(st0.value, ast.BinOp)
        and isinstance(st0.value.op, ast.Add)
    ):
        lhs, rhs = st0.value.left, st0.value.right
        tgt = st0.targets[0].id
        if isinstance(lhs, ast.Name) and isinstance(rhs, ast.Name):
            if lhs.id == tgt and rhs.id == ivar:
                acc_var = tgt
            elif rhs.id == tgt and lhs.id == ivar:
                acc_var = tgt
    if acc_var is None or acc_var == ivar or acc_var not in pure_int_vars or acc_var not in declared_vars:
        return None
    forbidden = {ivar, acc_var}
    if not (
        _is_pure_invariant_int_expr(start_expr, forbidden, pure_int_vars)
        and _is_pure_invariant_int_expr(stop_expr, forbidden, pure_int_vars)
        and _is_pure_invariant_int_expr(step_expr, forbidden, pure_int_vars)
    ):
        return None
    return {
        "ivar": ivar,
        "acc_var": acc_var,
        "start_expr": start_expr,
        "stop_expr": stop_expr,
        "step_expr": step_expr,
    }


def collect_loop_invariant_str_queries(
    stmts: List[ast.stmt],
    loop_mutated: Set[str],
    candidate_str_vars: Set[str],
) -> List[Tuple[str, str, str]]:
    """
    Identify sorted `(recv_var, attr, needle)` tuples where `recv.count(lit)`,
    `recv.find(lit)`, or `recv.rfind(lit)` (1 constant str arg, no keywords) is
    called inside a loop on a loop-invariant str variable.
    """
    inv_vars = candidate_str_vars - loop_mutated
    if not inv_vars:
        return []
    found: Set[Tuple[str, str, str]] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and nd.func.attr in ("count", "find", "rfind")
                and not nd.keywords
                and len(nd.args) == 1
                and isinstance(nd.func.value, ast.Name)
                and nd.func.value.id in inv_vars
                and isinstance(nd.args[0], ast.Constant)
                and isinstance(nd.args[0].value, str)
                and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in nd.args[0].value)
            ):
                found.add((nd.func.value.id, nd.func.attr, nd.args[0].value))
    return sorted(found)


def _is_int_square_expr(expr: ast.expr, ivar: str) -> bool:
    """Return True if `expr` is strictly `ivar * ivar` or `ivar ** 2`."""
    if (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Mult)
        and isinstance(expr.left, ast.Name)
        and isinstance(expr.right, ast.Name)
        and expr.left.id == ivar
        and expr.right.id == ivar
    ):
        return True
    if (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Pow)
        and isinstance(expr.left, ast.Name)
        and expr.left.id == ivar
        and _is_exact_int_const(expr.right) == 2
    ):
        return True
    return False


def analyze_arith_sum_squares(
    for_node: ast.For,
    pure_int_vars: Set[str],
    declared_vars: Set[str],
    int_typed_vars: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Recognize a pure unit-step arithmetic sum-of-squares loop:
      - `for i in range(stop): acc += i * i`
      - `for i in range(start, stop): acc += i * i`
      - `for i in range(start, stop, 1): acc += i ** 2`
      (or `acc = acc + (i * i)` / `acc = (i * i) + acc`)
    Lowers O(N) iteration into O(1) exact Int128 closed-form summation with
    exact overflow parity for every `[lo, hi]` range.
    """
    if for_node.orelse or len(for_node.body) != 1 or not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    args = for_node.iter.args
    if len(args) == 3 and _is_exact_int_const(args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(args) == 1 else args[0]
    stop_expr: ast.expr = args[0] if len(args) == 1 else args[1]

    st0 = for_node.body[0]
    acc_var: Optional[str] = None
    if isinstance(st0, ast.AugAssign) and isinstance(st0.target, ast.Name) and isinstance(st0.op, ast.Add):
        if _is_int_square_expr(st0.value, ivar):
            acc_var = st0.target.id
    elif (
        isinstance(st0, ast.Assign)
        and len(st0.targets) == 1
        and isinstance(st0.targets[0], ast.Name)
        and isinstance(st0.value, ast.BinOp)
        and isinstance(st0.value.op, ast.Add)
    ):
        lhs, rhs = st0.value.left, st0.value.right
        tgt = st0.targets[0].id
        if isinstance(lhs, ast.Name) and lhs.id == tgt and _is_int_square_expr(rhs, ivar):
            acc_var = tgt
        elif isinstance(rhs, ast.Name) and rhs.id == tgt and _is_int_square_expr(lhs, ivar):
            acc_var = tgt
    _valid_acc = pure_int_vars | (int_typed_vars or set())
    if acc_var is None or acc_var == ivar or acc_var not in _valid_acc or acc_var not in declared_vars:
        return None
    forbidden = {ivar, acc_var}
    if not (
        _is_pure_invariant_int_expr(start_expr, forbidden, pure_int_vars)
        and _is_pure_invariant_int_expr(stop_expr, forbidden, pure_int_vars)
    ):
        return None
    return {
        "ivar": ivar,
        "acc_var": acc_var,
        "start_expr": start_expr,
        "stop_expr": stop_expr,
    }


def collect_loop_invariant_count_hists(
    stmts: List[ast.stmt],
    loop_mutated: Set[str],
    immutable_seqs: Set[str],
    eligible_seq_vars: Set[str],
) -> List[str]:
    """
    Identify sorted variable names `seq` where `seq.count(x)` (1 positional
    arg, no keywords) is called inside a loop on a proven immutable,
    non-aliased, loop-invariant sequence eligible for lazy O(N+M) histogram
    hoisting.
    """
    allowed = (immutable_seqs & eligible_seq_vars) - loop_mutated
    if not allowed:
        return []
    found: Set[str] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and nd.func.attr == "count"
                and not nd.keywords
                and len(nd.args) == 1
                and isinstance(nd.func.value, ast.Name)
                and nd.func.value.id in allowed
            ):
                found.add(nd.func.value.id)
    return sorted(found)


def _is_int_cube_expr(expr: ast.expr, ivar: str) -> bool:
    """Return True if `expr` is strictly `ivar * ivar * ivar` or `ivar ** 3`."""
    if (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Pow)
        and isinstance(expr.left, ast.Name)
        and expr.left.id == ivar
        and _is_exact_int_const(expr.right) == 3
    ):
        return True
    if (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Mult)
        and isinstance(expr.right, ast.Name)
        and expr.right.id == ivar
        and _is_int_square_expr(expr.left, ivar)
    ):
        return True
    if (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Mult)
        and isinstance(expr.left, ast.Name)
        and expr.left.id == ivar
        and _is_int_square_expr(expr.right, ivar)
    ):
        return True
    return False


def analyze_arith_sum_cubes(
    for_node: ast.For,
    pure_int_vars: Set[str],
    declared_vars: Set[str],
    int_typed_vars: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Recognize a pure unit-step arithmetic sum-of-cubes loop:
      - `for i in range([start,] stop[, 1]): acc += i * i * i`
      - `for i in range([start,] stop[, 1]): acc += i ** 3`
      (or `acc = acc + (i ** 3)` / `acc = (i * i * i) + acc`)
    Lowers O(N) iteration into O(1) exact Int128 Nicomachus closed form
    `sum_{k=0..m} k^3 = (m*(m+1)//2)^2` with exact overflow parity.
    """
    if for_node.orelse or len(for_node.body) != 1 or not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    args = for_node.iter.args
    if len(args) == 3 and _is_exact_int_const(args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(args) == 1 else args[0]
    stop_expr: ast.expr = args[0] if len(args) == 1 else args[1]

    st0 = for_node.body[0]
    acc_var: Optional[str] = None
    if isinstance(st0, ast.AugAssign) and isinstance(st0.target, ast.Name) and isinstance(st0.op, ast.Add):
        if _is_int_cube_expr(st0.value, ivar):
            acc_var = st0.target.id
    elif (
        isinstance(st0, ast.Assign)
        and len(st0.targets) == 1
        and isinstance(st0.targets[0], ast.Name)
        and isinstance(st0.value, ast.BinOp)
        and isinstance(st0.value.op, ast.Add)
    ):
        lhs, rhs = st0.value.left, st0.value.right
        tgt = st0.targets[0].id
        if isinstance(lhs, ast.Name) and lhs.id == tgt and _is_int_cube_expr(rhs, ivar):
            acc_var = tgt
        elif isinstance(rhs, ast.Name) and rhs.id == tgt and _is_int_cube_expr(lhs, ivar):
            acc_var = tgt
    _valid_acc = pure_int_vars | (int_typed_vars or set())
    if acc_var is None or acc_var == ivar or acc_var not in _valid_acc or acc_var not in declared_vars:
        return None
    forbidden = {ivar, acc_var}
    if not (
        _is_pure_invariant_int_expr(start_expr, forbidden, pure_int_vars)
        and _is_pure_invariant_int_expr(stop_expr, forbidden, pure_int_vars)
    ):
        return None
    return {
        "ivar": ivar,
        "acc_var": acc_var,
        "start_expr": start_expr,
        "stop_expr": stop_expr,
    }


_STR_PRED_ATTRS = (
    "isascii", "isdigit", "isdecimal", "isnumeric",
    "isalpha", "isalnum", "isspace", "isupper", "islower", "istitle",
)


def collect_loop_invariant_str_preds(
    stmts: List[ast.stmt],
    loop_mutated: Set[str],
    candidate_str_vars: Set[str],
) -> List[Tuple[str, str]]:
    """
    Identify sorted `(recv_var, attr)` tuples where a 0-arg string predicate
    (`s.isdigit()`, `s.isalpha()`, `s.istitle()`, etc.) is called inside a
    loop on a loop-invariant str variable.
    """
    inv_vars = candidate_str_vars - loop_mutated
    if not inv_vars:
        return []
    found: Set[Tuple[str, str]] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and nd.func.attr in _STR_PRED_ATTRS
                and not nd.keywords
                and not nd.args
                and isinstance(nd.func.value, ast.Name)
                and nd.func.value.id in inv_vars
            ):
                found.add((nd.func.value.id, nd.func.attr))
    return sorted(found)


_DICT_MUT_METHODS = ("pop", "update", "clear", "setdefault", "popitem")


def _dict_licm_arg_tag(expr: ast.expr, loop_mutated: Set[str], allow_float_bool: bool = False) -> Optional[str]:
    if isinstance(expr, ast.Name) and expr.id not in loop_mutated:
        return f"name:{expr.id}"
    if isinstance(expr, ast.Constant):
        if type(expr.value) is int:
            return f"int:{expr.value}"
        if allow_float_bool and type(expr.value) is bool:
            return f"bool:{int(expr.value)}"
        if allow_float_bool and type(expr.value) is float:
            import math as _m
            if _m.isnan(expr.value):
                return "float:nan"
            return f"float:{expr.value.hex()}"
        if type(expr.value) is str and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in expr.value):
            return f"str:{expr.value}"
    return None


def collect_loop_invariant_dict_lookups(
    stmts: List[ast.stmt],
    loop_mutated: Set[str],
    candidate_dict_vars: Set[str],
) -> List[Tuple[str, str]]:
    """
    Identify sorted `(dict_var, key_tag)` pairs where `d[k]` (Load context) or
    `d.get(k, default)` (2 positional args, no keywords) is called inside a loop
    on a proven loop-invariant, non-mutated mapping `d` with loop-invariant
    variable or constant key `k` (and loop-invariant `default` for `.get`).
    """
    mutated_dicts: Set[str] = set(loop_mutated)
    for st in stmts:
        for nd in fast_walk(st):
            if isinstance(nd, ast.Subscript) and isinstance(nd.ctx, (ast.Store, ast.Del)):
                if isinstance(nd.value, ast.Name):
                    mutated_dicts.add(nd.value.id)
            elif (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and nd.func.attr in _DICT_MUT_METHODS
                and isinstance(nd.func.value, ast.Name)
            ):
                mutated_dicts.add(nd.func.value.id)
            elif isinstance(nd, ast.Delete):
                for tgt in nd.targets:
                    if isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                        mutated_dicts.add(tgt.value.id)
    inv_dicts = candidate_dict_vars - mutated_dicts
    if not inv_dicts:
        return []
    found: Set[Tuple[str, str]] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Subscript)
                and isinstance(nd.ctx, ast.Load)
                and isinstance(nd.value, ast.Name)
                and nd.value.id in inv_dicts
                and not isinstance(nd.slice, ast.Slice)
            ):
                ktag = _dict_licm_arg_tag(nd.slice, loop_mutated, allow_float_bool=False)
                if ktag is not None:
                    found.add((nd.value.id, ktag))
            elif (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and nd.func.attr == "get"
                and isinstance(nd.func.value, ast.Name)
                and nd.func.value.id in inv_dicts
                and not nd.keywords
                and len(nd.args) == 2
            ):
                ktag = _dict_licm_arg_tag(nd.args[0], loop_mutated, allow_float_bool=False)
                dtag = _dict_licm_arg_tag(nd.args[1], loop_mutated, allow_float_bool=True)
                if ktag is not None and dtag is not None:
                    found.add((nd.func.value.id, f"get|{ktag}|{dtag}"))
    return sorted(found)

_COMP_MUT_METHODS = frozenset((
    "append", "extend", "insert", "pop", "remove", "clear",
    "sort", "reverse", "update", "setdefault", "popitem", "add", "discard",
))


def _is_pure_nonraising_comp_elt(expr: ast.expr) -> bool:
    """
    Strictly prove a comprehension element expression cannot raise, mutate state,
    or produce observable side effects. Required before fusing consumers that
    skip element evaluation (`len`) or short-circuit (`any`, `all`).
    """
    for nd in fast_walk(expr):
        if isinstance(nd, (ast.Call, ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom, ast.Lambda, ast.Subscript)):
            return False
        if isinstance(nd, ast.BinOp) and isinstance(nd.op, (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
            return False
        if isinstance(nd, ast.Attribute) and not isinstance(nd.ctx, ast.Load):
            return False
        if isinstance(nd, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return False
    return True


def _match_mod_eq_expr(expr: ast.expr, ivar: str) -> Optional[Tuple[ast.expr, ast.expr]]:
    """Match `ivar % d == r` or `r == ivar % d`, returning `(d_expr, r_expr)`."""
    if (
        isinstance(expr, ast.Compare)
        and len(expr.ops) == 1
        and isinstance(expr.ops[0], ast.Eq)
        and len(expr.comparators) == 1
    ):
        lhs, rhs = expr.left, expr.comparators[0]
        if (
            isinstance(lhs, ast.BinOp)
            and isinstance(lhs.op, ast.Mod)
            and isinstance(lhs.left, ast.Name)
            and lhs.left.id == ivar
        ):
            return (lhs.right, rhs)
        if (
            isinstance(rhs, ast.BinOp)
            and isinstance(rhs.op, ast.Mod)
            and isinstance(rhs.left, ast.Name)
            and rhs.left.id == ivar
        ):
            return (rhs.right, lhs)
    return None


def analyze_arith_periodic_count(
    for_node: ast.For,
    pure_int_vars: Set[str],
    declared_vars: Set[str],
    int_typed_vars: Optional[Set[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Pass C16 (`arith-periodic-count-O(1)`): recognize a pure unit-step periodic
    counting/accumulation loop:
      - `for i in range(stop): if i % d == r: acc += k`
      - `for i in range(start, stop): if i % d == r: acc += k`
      - `for i in range(start, stop, 1): if i % d == r: acc += k`
      (or `r == i % d`, `acc = acc + k`, `acc = k + acc`)
    Lowers O(N) iteration into O(1) exact Int128 closed-form counting with exact
    Python floor-modulo semantics (negative `start`/`stop`/`d`/`r`), exact
    empty-range `d == 0` non-raising parity, and exact Int64 overflow fallback.
    """
    if for_node.orelse or len(for_node.body) != 1 or not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    args = for_node.iter.args
    if len(args) == 3 and _is_exact_int_const(args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(args) == 1 else args[0]
    stop_expr: ast.expr = args[0] if len(args) == 1 else args[1]

    if_node = for_node.body[0]
    if not isinstance(if_node, ast.If) or if_node.orelse or len(if_node.body) != 1:
        return None
    mod_pair = _match_mod_eq_expr(if_node.test, ivar)
    if mod_pair is None:
        return None
    d_expr, r_expr = mod_pair
    # Reject literal d == 0 so Python ZeroDivisionError runs on the normal path.
    if _is_exact_int_const(d_expr) == 0:
        return None

    st0 = if_node.body[0]
    acc_var: Optional[str] = None
    inc_expr: Optional[ast.expr] = None
    if isinstance(st0, ast.AugAssign) and isinstance(st0.target, ast.Name) and isinstance(st0.op, ast.Add):
        acc_var = st0.target.id
        inc_expr = st0.value
    elif (
        isinstance(st0, ast.Assign)
        and len(st0.targets) == 1
        and isinstance(st0.targets[0], ast.Name)
        and isinstance(st0.value, ast.BinOp)
        and isinstance(st0.value.op, ast.Add)
    ):
        tgt = st0.targets[0].id
        lhs, rhs = st0.value.left, st0.value.right
        if isinstance(lhs, ast.Name) and lhs.id == tgt:
            acc_var = tgt
            inc_expr = rhs
        elif isinstance(rhs, ast.Name) and rhs.id == tgt:
            acc_var = tgt
            inc_expr = lhs
    if acc_var is None or inc_expr is None or acc_var == ivar:
        return None
    if acc_var not in pure_int_vars or acc_var not in declared_vars:
        return None
    if int_typed_vars is not None and acc_var not in int_typed_vars:
        return None

    forbidden = {ivar, acc_var}

    def _is_inv_exact_int_atom(e: ast.expr) -> bool:
        c = _is_exact_int_const(e)
        if c is not None:
            return -(1 << 63) <= c <= (1 << 63) - 1
        if isinstance(e, ast.Name) and e.id not in forbidden and e.id in pure_int_vars:
            if int_typed_vars is not None and e.id not in int_typed_vars:
                return False
            return True
        return False

    if not (
        _is_inv_exact_int_atom(start_expr)
        and _is_inv_exact_int_atom(stop_expr)
        and _is_inv_exact_int_atom(d_expr)
        and _is_inv_exact_int_atom(r_expr)
        and _is_inv_exact_int_atom(inc_expr)
    ):
        return None
    return {
        "ivar": ivar,
        "acc_var": acc_var,
        "start_expr": start_expr,
        "stop_expr": stop_expr,
        "d_expr": d_expr,
        "r_expr": r_expr,
        "inc_expr": inc_expr,
    }


def _match_key_in_dict(test: ast.expr) -> Optional[Tuple[str, ast.expr, bool]]:
    """Match `k in d` or `k not in d` where `d` is a Name and `k` is a simple Name/Constant."""
    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and isinstance(test.ops[0], (ast.In, ast.NotIn))
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Name)
    ):
        k_expr = test.left
        if isinstance(k_expr, ast.Name):
            if k_expr.id == test.comparators[0].id:
                return None
        elif isinstance(k_expr, ast.Constant):
            if isinstance(k_expr.value, bool) or not isinstance(k_expr.value, (int, str)):
                return None
        else:
            return None
        return (test.comparators[0].id, k_expr, isinstance(test.ops[0], ast.NotIn))
    return None


def _same_simple_key(a: ast.expr, b: ast.expr) -> bool:
    if isinstance(a, ast.Name) and isinstance(b, ast.Name):
        return a.id == b.id
    if isinstance(a, ast.Constant) and isinstance(b, ast.Constant):
        return type(a.value) is type(b.value) and a.value == b.value
    return False


def analyze_dict_single_probe_if(
    if_node: ast.If,
    dict_int_vars: Set[str],
    int_typed_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Pass C17 (`dict-single-probe-update`): fuse dictionary membership test +
    subsequent lookup/update on the same unchanged key into a single hash-table
    probe, preserving exact missing-key, insertion-order, overflow, and lazy
    branch-evaluation semantics:
      1) `if k in d: d[k] += delta` (or `-=`, or `d[k] = d[k] +/- delta`)
      2) `if k in d: d[k] += delta else: d[k] = init_v` (and `not in` flipped)
      3) `if k in d: acc += d[k]` (or `-=`)
    """
    km = _match_key_in_dict(if_node.test)
    if km is None:
        return None
    d_name, k_expr, is_not_in = km
    if d_name not in dict_int_vars:
        return None

    def _is_int_atom(e: ast.expr, forbid: Set[str]) -> bool:
        c = _is_exact_int_const(e)
        if c is not None:
            return -(1 << 63) <= c <= (1 << 63) - 1
        return isinstance(e, ast.Name) and e.id not in forbid and e.id in int_typed_vars

    def _match_dict_inc(stmts: List[ast.stmt]) -> Optional[Tuple[ast.expr, bool]]:
        if len(stmts) != 1:
            return None
        st = stmts[0]
        if (
            isinstance(st, ast.AugAssign)
            and isinstance(st.op, (ast.Add, ast.Sub))
            and isinstance(st.target, ast.Subscript)
            and isinstance(st.target.value, ast.Name)
            and st.target.value.id == d_name
            and _same_simple_key(st.target.slice, k_expr)
            and _is_int_atom(st.value, {d_name})
        ):
            return (st.value, isinstance(st.op, ast.Sub))
        if (
            isinstance(st, ast.Assign)
            and len(st.targets) == 1
            and isinstance(st.targets[0], ast.Subscript)
            and isinstance(st.targets[0].value, ast.Name)
            and st.targets[0].value.id == d_name
            and _same_simple_key(st.targets[0].slice, k_expr)
            and isinstance(st.value, ast.BinOp)
            and isinstance(st.value.op, (ast.Add, ast.Sub))
        ):
            lhs, rhs = st.value.left, st.value.right
            is_sub = isinstance(st.value.op, ast.Sub)
            if (
                isinstance(lhs, ast.Subscript)
                and isinstance(lhs.value, ast.Name)
                and lhs.value.id == d_name
                and _same_simple_key(lhs.slice, k_expr)
                and _is_int_atom(rhs, {d_name})
            ):
                return (rhs, is_sub)
            if (
                not is_sub
                and isinstance(rhs, ast.Subscript)
                and isinstance(rhs.value, ast.Name)
                and rhs.value.id == d_name
                and _same_simple_key(rhs.slice, k_expr)
                and _is_int_atom(lhs, {d_name})
            ):
                return (lhs, False)
        return None

    def _match_dict_set(stmts: List[ast.stmt]) -> Optional[ast.expr]:
        if len(stmts) != 1:
            return None
        st = stmts[0]
        if (
            isinstance(st, ast.Assign)
            and len(st.targets) == 1
            and isinstance(st.targets[0], ast.Subscript)
            and isinstance(st.targets[0].value, ast.Name)
            and st.targets[0].value.id == d_name
            and _same_simple_key(st.targets[0].slice, k_expr)
            and _is_int_atom(st.value, {d_name})
        ):
            return st.value
        return None

    def _match_acc_read(stmts: List[ast.stmt]) -> Optional[Tuple[str, bool]]:
        if len(stmts) != 1:
            return None
        st = stmts[0]
        if (
            isinstance(st, ast.AugAssign)
            and isinstance(st.op, (ast.Add, ast.Sub))
            and isinstance(st.target, ast.Name)
            and st.target.id in int_typed_vars
            and st.target.id != d_name
            and isinstance(st.value, ast.Subscript)
            and isinstance(st.value.value, ast.Name)
            and st.value.value.id == d_name
            and _same_simple_key(st.value.slice, k_expr)
        ):
            return (st.target.id, isinstance(st.op, ast.Sub))
        return None

    if not is_not_in and not if_node.orelse:
        inc = _match_dict_inc(if_node.body)
        if inc is not None:
            return {"kind": "inc_if_present", "d_name": d_name, "k_expr": k_expr, "delta_expr": inc[0], "is_sub": inc[1]}
        rd = _match_acc_read(if_node.body)
        if rd is not None:
            return {"kind": "read_add_if_present", "d_name": d_name, "k_expr": k_expr, "acc_var": rd[0], "is_sub": rd[1]}
    # Alpha.46 profitability gate: `inc_or_set` measured 0.781x-0.888x on 3/4 cells
    # (try/except miss handler adds register pressure on upsert loops), so retain the
    # faster existing native if/else lowering unless future Dict APIs avoid it.
    return None


def can_fuse_listcomp_consumer(lc: ast.ListComp, consumer: str) -> bool:
    """
    Pass C15 (`fused-comp-reduction`): decide whether an immediately consumed
    `ast.ListComp` inside `sum/min/max/any/all/len/set/prod` can be fused into
    a single-pass, zero-allocation loop without changing observable Python semantics.
    """
    if not isinstance(lc, ast.ListComp) or not lc.generators:
        return False
    if any(g.is_async for g in lc.generators):
        return False
    for nd in fast_walk(lc):
        if isinstance(nd, ast.NamedExpr):
            return False
        if isinstance(nd, ast.Call) and isinstance(nd.func, ast.Attribute) and nd.func.attr in _COMP_MUT_METHODS:
            return False
    if consumer in ("len", "any", "all"):
        if not _is_pure_nonraising_comp_elt(lc.elt):
            return False
        # Also ensure filter clauses do not contain mutating/walrus calls already rejected above;
        # short-circuiting any/all must preserve exact left-to-right filter evaluation order,
        # which could skip a raising filter in a later element.
        if consumer in ("any", "all"):
            for g in lc.generators:
                for cond in g.ifs:
                    if not _is_pure_nonraising_comp_elt(cond):
                        return False
    elif consumer not in ("sum", "min", "max", "set", "prod"):
        return False
    return True


def infer_empty_dict_type(
    func_def: ast.FunctionDef,
    var_name: str,
    var_types: Dict[str, str],
) -> Optional[str]:
    """Conservatively infer `Dict[K, V]` for a local `var_name = {}` assignment.

    Requires:
    - `var_name` is assigned exactly once (the empty dict literal itself).
    - `var_name` never escapes (not returned, not passed as a call arg, not aliased/stored
      into another container, not deleted).
    - At least one write (`var_name[k] = v`, `var_name[k] += v`, or `var_name.setdefault(k, v)`)
      exists in `func_def`, and all inferred key/value types unify cleanly to a single
      supported Mojo type pair `(Int|String, Int|Float64|Bool|String)`.
    """
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    nodes, parent_map = fast_walk_with_parents(body_mod)

    assign_count = 0
    key_types: Set[str] = set()
    val_types: Set[str] = set()

    def _infer_simple(expr: Optional[ast.expr]) -> Optional[str]:
        if expr is None:
            return None
        if isinstance(expr, ast.Constant):
            if type(expr.value) is bool:
                return "Bool"
            if type(expr.value) is int:
                return "Int"
            if type(expr.value) is float:
                return "Float64"
            if type(expr.value) is str:
                return "String"
            return None
        if isinstance(expr, ast.Name):
            vt = var_types.get(expr.id)
            if vt in ("Int", "Float64", "Bool", "String"):
                return vt
            return None
        if isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Name) and not isinstance(expr.slice, ast.Slice):
            svt = var_types.get(expr.value.id, "")
            if svt == "List[Int]":
                return "Int"
            if svt == "List[Float64]":
                return "Float64"
            if svt == "List[Bool]":
                return "Bool"
            if svt in ("List[String]", "_PyListStrView"):
                return "String"
            if svt == var_name:
                return None
            return None
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, (ast.USub, ast.UAdd)):
            inner = _infer_simple(expr.operand)
            if inner in ("Int", "Float64"):
                return inner
            if inner == "Bool":
                return "Int"
            return None
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            return "Bool"
        if isinstance(expr, ast.Compare):
            return "Bool"
        if isinstance(expr, ast.BinOp):
            lt = _infer_simple(expr.left)
            rt = _infer_simple(expr.right)
            if isinstance(expr.op, ast.Div) and lt in ("Int", "Float64", "Bool") and rt in ("Int", "Float64", "Bool"):
                return "Float64"
            if lt == "String" and rt == "String" and isinstance(expr.op, ast.Add):
                return "String"
            if lt in ("Int", "Bool") and rt in ("Int", "Bool"):
                return "Int"
            if lt in ("Int", "Float64", "Bool") and rt in ("Int", "Float64", "Bool") and "Float64" in (lt, rt):
                return "Float64"
            return None
        if isinstance(expr, ast.Call):
            if isinstance(expr.func, ast.Name):
                if expr.func.id in ("len", "int", "ord") and len(expr.args) == 1:
                    return "Int"
                if expr.func.id == "float" and len(expr.args) == 1:
                    return "Float64"
                if expr.func.id == "bool" and len(expr.args) == 1:
                    return "Bool"
                if expr.func.id == "str" and len(expr.args) == 1:
                    return "String"
                if expr.func.id == "abs" and len(expr.args) == 1:
                    t = _infer_simple(expr.args[0])
                    return "Int" if t == "Bool" else t
            elif (
                isinstance(expr.func, ast.Attribute)
                and isinstance(expr.func.value, ast.Name)
                and expr.func.value.id == var_name
                and expr.func.attr == "get"
                and len(expr.args) == 2
                and not expr.keywords
            ):
                return _infer_simple(expr.args[1])
        return None

    # Pre-seed simple local bindings (e.g. `k = keys[i]`, `for k in keys:`) so
    # writes inside loops after `d = {}` resolve their key/value types cleanly.
    local_vt: Dict[str, str] = dict(var_types)
    for _k_vt, _v_vt in list(local_vt.items()):
        if _v_vt.startswith("UnsafePointer[Int"):
            local_vt[_k_vt] = "List[Int]"
        elif _v_vt.startswith("UnsafePointer[Float64"):
            local_vt[_k_vt] = "List[Float64]"
        elif _v_vt.startswith("UnsafePointer[Bool"):
            local_vt[_k_vt] = "List[Bool]"
        elif _v_vt in ("_PyStr", "_StrView", "_ByteSpan"):
            local_vt[_k_vt] = "String"
    for _arg in func_def.args.args:
        if _arg.arg not in local_vt and _arg.annotation is not None:
            _an = _arg.annotation
            if isinstance(_an, ast.Name):
                local_vt[_arg.arg] = {"int": "Int", "float": "Float64", "bool": "Bool", "str": "String"}.get(_an.id, "")
            elif isinstance(_an, ast.Subscript):
                _el = _an.slice.id if isinstance(_an.slice, ast.Name) else ""
                _hd = _an.value.id if isinstance(_an.value, ast.Name) else (_an.value.attr if isinstance(_an.value, ast.Attribute) else "")
                if _hd in ("list", "List") and _el in ("int", "float", "bool", "str"):
                    local_vt[_arg.arg] = "List[" + {"int": "Int", "float": "Float64", "bool": "Bool", "str": "String"}[_el] + "]"
    local_vt = {k: v for k, v in local_vt.items() if v}
    for _pass in range(2):
        for _st in nodes:
            if isinstance(_st, ast.Assign) and len(_st.targets) == 1 and isinstance(_st.targets[0], ast.Name):
                _tn = _st.targets[0].id
                if _tn != var_name and _tn not in local_vt:
                    _it = _infer_simple(_st.value)
                    if _it is not None:
                        local_vt[_tn] = _it
            elif isinstance(_st, ast.AnnAssign) and isinstance(_st.target, ast.Name) and _st.value is not None:
                _tn = _st.target.id
                if _tn != var_name and _tn not in local_vt:
                    _it = _infer_simple(_st.value)
                    if _it is not None:
                        local_vt[_tn] = _it
            elif (
                isinstance(_st, ast.For)
                and isinstance(_st.target, ast.Name)
                and isinstance(_st.iter, ast.Call)
                and isinstance(_st.iter.func, ast.Name)
                and _st.iter.func.id == "range"
            ):
                if _st.target.id != var_name and _st.target.id not in local_vt:
                    local_vt[_st.target.id] = "Int"
            elif isinstance(_st, ast.For) and isinstance(_st.target, ast.Name) and isinstance(_st.iter, ast.Name):
                _tn = _st.target.id
                _svt = local_vt.get(_st.iter.id, "")
                if _tn != var_name and _tn not in local_vt:
                    if _svt == "List[Int]":
                        local_vt[_tn] = "Int"
                    elif _svt == "List[Float64]":
                        local_vt[_tn] = "Float64"
                    elif _svt == "List[Bool]":
                        local_vt[_tn] = "Bool"
                    elif _svt in ("List[String]", "_PyListStrView"):
                        local_vt[_tn] = "String"
        # Ensure nested helper closure reads updated local_vt via var_types copy
        var_types = local_vt

    for n in nodes:
        if not isinstance(n, ast.Name) or n.id != var_name:
            continue
        par = parent_map.get(id(n))
        if isinstance(n.ctx, ast.Store):
            if isinstance(par, ast.Assign) and len(par.targets) == 1 and isinstance(par.value, ast.Dict) and not par.value.keys:
                assign_count += 1
                continue
            return None
        if isinstance(n.ctx, ast.Del):
            return None
        # Must not escape or be aliased: allow only safe structural parent patterns
        if isinstance(par, ast.Subscript) and par.value is n and not isinstance(par.slice, ast.Slice):
            pp = parent_map.get(id(par))
            kt = _infer_simple(par.slice)
            if isinstance(par.ctx, ast.Store):
                if kt is None:
                    return None
                if isinstance(pp, ast.Assign) and len(pp.targets) == 1 and pp.targets[0] is par:
                    def _infer_rhs_v(expr: ast.expr) -> Optional[str]:
                        _direct = _infer_simple(expr)
                        if _direct is not None:
                            return _direct
                        if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Add, ast.Sub, ast.Mult)):
                            _l_self = isinstance(expr.left, ast.Subscript) and isinstance(expr.left.value, ast.Name) and expr.left.value.id == var_name
                            _r_self = isinstance(expr.right, ast.Subscript) and isinstance(expr.right.value, ast.Name) and expr.right.value.id == var_name
                            if _l_self and not _r_self:
                                return _infer_simple(expr.right)
                            if _r_self and not _l_self:
                                return _infer_simple(expr.left)
                            return None
                        if isinstance(expr, ast.IfExp):
                            _bt = _infer_rhs_v(expr.body)
                            _ot = _infer_rhs_v(expr.orelse)
                            if _bt is not None and _ot is not None:
                                if _bt == _ot:
                                    return _bt
                                if {_bt, _ot} <= {"Int", "Float64"}:
                                    return "Float64"
                            return None
                        return None
                    vt = _infer_rhs_v(pp.value)
                    if vt is None:
                        return None
                    key_types.add(kt)
                    val_types.add(vt)
                    continue
                if isinstance(pp, ast.AugAssign) and pp.target is par:
                    vt = _infer_simple(pp.value)
                    if vt is None:
                        return None
                    key_types.add(kt)
                    val_types.add(vt)
                    continue
                return None
            if isinstance(par.ctx, ast.Load):
                if kt is not None:
                    key_types.add(kt)
                continue
            return None
        if isinstance(par, ast.Compare) and n in par.comparators:
            continue
        if isinstance(par, ast.For) and par.iter is n:
            continue
        if isinstance(par, ast.Call) and isinstance(par.func, ast.Name) and par.func.id == "len" and par.args == [n]:
            continue
        if isinstance(par, ast.Attribute) and par.value is n:
            pp = parent_map.get(id(par))
            if isinstance(pp, ast.Call) and pp.func is par:
                if par.attr in ("get", "keys", "values", "items", "pop", "setdefault"):
                    if par.attr in ("get", "pop", "setdefault") and pp.args:
                        kt = _infer_simple(pp.args[0])
                        if kt is not None:
                            key_types.add(kt)
                    if par.attr == "setdefault" and len(pp.args) >= 2:
                        vt = _infer_simple(pp.args[1])
                        if vt is None:
                            return None
                        val_types.add(vt)
                    continue
            return None
        # Any other use (return d, foo(d), other = d, [d], etc.) -> escape/alias -> reject
        return None

    if assign_count != 1 or not key_types or not val_types:
        return None
    if key_types == {"Int"} or key_types == {"Int", "Bool"}:
        k_mojo = "Int"
    elif key_types == {"String"}:
        k_mojo = "String"
    else:
        return None
    if len(val_types) == 1:
        v_mojo = next(iter(val_types))
    elif val_types == {"Int", "Bool"}:
        v_mojo = "Int"
    elif val_types == {"Int", "Float64"}:
        v_mojo = "Float64"
    else:
        return None
    if v_mojo not in ("Int", "Float64", "Bool", "String"):
        return None
    return f"Dict[{k_mojo}, {v_mojo}]"


def analyze_sliding_window_int_count(
    for_node: ast.For,
    immutable_seqs: Set[str],
    pure_int_vars: Set[str],
    int_seq_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Recognize an inner contiguous `O(W)` conditional integer counting loop inside a
    unit-step outer `range` loop (`O(N * W) -> O(N)` incremental sliding window):
      - Form A: `c = 0; for j in range(i, i + w): if seq[j] <cmp> thr: c += 1`
      - Form B: `c = 0; for j in range(w): if seq[i + j] <cmp> thr: c += 1`
    Supports `len(immutable_seq)` inside `start`, `stop`, and `w`. Zero overflow risk
    because the rolling count is bounded in `[0, w] <= len(seq)`.
    """
    eligible_seqs = immutable_seqs & int_seq_vars
    if not eligible_seqs or for_node.orelse or len(for_node.body) < 2:
        return None
    if not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    if len(for_node.iter.args) == 3 and _is_exact_int_const(for_node.iter.args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
    stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]

    outer_mut: Set[str] = set()
    for st in for_node.body:
        outer_mut |= collect_assigned_names(st)
    if ivar in outer_mut:
        return None
    if not (
        _is_pure_invariant_int_expr(start_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
        and _is_pure_invariant_int_expr(stop_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
    ):
        return None

    for idx in range(len(for_node.body) - 1):
        st_acc = for_node.body[idx]
        st_loop = for_node.body[idx + 1]
        acc_var: Optional[str] = None
        if (
            isinstance(st_acc, ast.Assign)
            and len(st_acc.targets) == 1
            and isinstance(st_acc.targets[0], ast.Name)
            and _is_exact_int_const(st_acc.value) == 0
        ):
            acc_var = st_acc.targets[0].id
        elif (
            isinstance(st_acc, ast.AnnAssign)
            and isinstance(st_acc.target, ast.Name)
            and st_acc.value is not None
            and _is_exact_int_const(st_acc.value) == 0
            and isinstance(st_acc.annotation, ast.Name)
            and st_acc.annotation.id == "int"
        ):
            acc_var = st_acc.target.id
        if acc_var is None or acc_var not in pure_int_vars or acc_var == ivar:
            continue

        if (
            not isinstance(st_loop, ast.For)
            or st_loop.orelse
            or not isinstance(st_loop.target, ast.Name)
            or len(st_loop.body) != 1
        ):
            continue
        jvar = st_loop.target.id
        if jvar in (ivar, acc_var):
            continue
        # Reject if Python's leaked loop variable `jvar` is read outside `st_loop`
        leaked = False
        for o_idx, ost in enumerate(for_node.body):
            if o_idx == idx + 1:
                continue
            if any(isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id == jvar for nd in fast_walk(ost)):
                leaked = True
                break
        if leaked:
            continue

        if not (
            isinstance(st_loop.iter, ast.Call)
            and isinstance(st_loop.iter.func, ast.Name)
            and st_loop.iter.func.id == "range"
            and not st_loop.iter.keywords
            and len(st_loop.iter.args) in (1, 2, 3)
        ):
            continue
        if len(st_loop.iter.args) == 3 and _is_exact_int_const(st_loop.iter.args[2]) != 1:
            continue

        if_st = st_loop.body[0]
        if not (
            isinstance(if_st, ast.If)
            and not if_st.orelse
            and len(if_st.body) == 1
            and isinstance(if_st.test, ast.Compare)
            and len(if_st.test.ops) == 1
            and len(if_st.test.comparators) == 1
            and type(if_st.test.ops[0]) in _PF_CMP_OPS
        ):
            continue
        b0 = if_st.body[0]
        inc_ok = False
        if (
            isinstance(b0, ast.AugAssign)
            and isinstance(b0.target, ast.Name)
            and b0.target.id == acc_var
            and isinstance(b0.op, ast.Add)
            and _is_exact_int_const(b0.value) == 1
        ):
            inc_ok = True
        elif (
            isinstance(b0, ast.Assign)
            and len(b0.targets) == 1
            and isinstance(b0.targets[0], ast.Name)
            and b0.targets[0].id == acc_var
            and isinstance(b0.value, ast.BinOp)
            and isinstance(b0.value.op, ast.Add)
        ):
            if (
                (isinstance(b0.value.left, ast.Name) and b0.value.left.id == acc_var and _is_exact_int_const(b0.value.right) == 1)
                or (isinstance(b0.value.right, ast.Name) and b0.value.right.id == acc_var and _is_exact_int_const(b0.value.left) == 1)
            ):
                inc_ok = True
        if not inc_ok:
            continue

        cmp_sym = _PF_CMP_OPS[type(if_st.test.ops[0])]
        lhs_e = if_st.test.left
        rhs_e = if_st.test.comparators[0]

        # Match either Form A (`seq[j]` with `range(i, i + w)`) or Form B (`seq[i + j]` with `range(w)`)
        def _extract_sub(expr: ast.expr) -> Optional[Tuple[str, ast.expr]]:
            if (
                isinstance(expr, ast.Subscript)
                and not isinstance(expr.slice, ast.Slice)
                and isinstance(expr.value, ast.Name)
                and expr.value.id in eligible_seqs
            ):
                return expr.value.id, expr.slice
            return None

        def _is_inv_int_thr(expr: ast.expr) -> bool:
            if _is_exact_int_const(expr) is not None:
                return True
            return (
                isinstance(expr, ast.Name)
                and expr.id in pure_int_vars
                and expr.id not in (outer_mut | {ivar, jvar, acc_var})
            )

        sub_l = _extract_sub(lhs_e)
        thr_expr: Optional[ast.expr] = None
        seq_nm: Optional[str] = None
        sl_expr: Optional[ast.expr] = None
        if sub_l is not None and _is_inv_int_thr(rhs_e):
            seq_nm, sl_expr = sub_l
            thr_expr = rhs_e
        else:
            sub_r = _extract_sub(rhs_e)
            if sub_r is not None and _is_inv_int_thr(lhs_e):
                seq_nm, sl_expr = sub_r
                thr_expr = lhs_e
                cmp_sym = _PF_CMP_FLIP[cmp_sym]
        if seq_nm is None or sl_expr is None or thr_expr is None:
            continue

        w_expr: Optional[ast.expr] = None
        if len(st_loop.iter.args) >= 2 and isinstance(st_loop.iter.args[0], ast.Name) and st_loop.iter.args[0].id == ivar:
            # Form A
            stop_j = st_loop.iter.args[1]
            if isinstance(sl_expr, ast.Name) and sl_expr.id == jvar and isinstance(stop_j, ast.BinOp) and isinstance(stop_j.op, ast.Add):
                if isinstance(stop_j.left, ast.Name) and stop_j.left.id == ivar:
                    w_expr = stop_j.right
                elif isinstance(stop_j.right, ast.Name) and stop_j.right.id == ivar:
                    w_expr = stop_j.left
        elif len(st_loop.iter.args) == 1 or _is_exact_int_const(st_loop.iter.args[0]) == 0:
            # Form B
            cand_w = st_loop.iter.args[0] if len(st_loop.iter.args) == 1 else st_loop.iter.args[1]
            if isinstance(sl_expr, ast.BinOp) and isinstance(sl_expr.op, ast.Add):
                if (
                    (isinstance(sl_expr.left, ast.Name) and sl_expr.left.id == ivar and isinstance(sl_expr.right, ast.Name) and sl_expr.right.id == jvar)
                    or (isinstance(sl_expr.right, ast.Name) and sl_expr.right.id == ivar and isinstance(sl_expr.left, ast.Name) and sl_expr.left.id == jvar)
                ):
                    w_expr = cand_w

        if w_expr is None or not _is_pure_invariant_int_expr(w_expr, outer_mut | {ivar, jvar, acc_var}, pure_int_vars, immutable_seqs):
            continue
        return {
            "stmt_idx": idx,
            "ivar": ivar,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "acc_var": acc_var,
            "seq_var": seq_nm,
            "w_expr": w_expr,
            "thr_expr": thr_expr,
            "cmp_op": cmp_sym,
            "inner_stmt": st_loop,
            "acc_stmt": st_acc,
        }
    return None


def analyze_sliding_window_int_extrema(
    for_node: ast.For,
    immutable_seqs: Set[str],
    pure_int_vars: Set[str],
    int_seq_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """
    Alpha.55 Phase F1: Recognize an inner contiguous O(W) rolling min/max over an
    immutable integer sequence inside a unit-step outer range loop, lowering to an
    O(N) monotonic deque (stack ring buffer for w <= 64, preallocated List for w > 64):
      - Form A: `m = seq[i]; for j in range(i [+ 1], i + w): if seq[j] > m: m = seq[j]`
      - Form B: `m = seq[i]; for j in range([1,] w): if seq[i + j] > m: m = seq[i + j]`
      - Form C: `m = max(seq[i : i + w])` (or `min`)
    Supports `<` (min) and `>` (max), flipped comparisons, and `len(immutable_seq)`.
    Zero overflow risk for extrema values themselves.
    """
    eligible_seqs = immutable_seqs & int_seq_vars
    if not eligible_seqs or for_node.orelse or len(for_node.body) < 1:
        return None
    if not isinstance(for_node.target, ast.Name):
        return None
    ivar = for_node.target.id
    if ivar not in pure_int_vars:
        return None
    if not (
        isinstance(for_node.iter, ast.Call)
        and isinstance(for_node.iter.func, ast.Name)
        and for_node.iter.func.id == "range"
        and not for_node.iter.keywords
        and len(for_node.iter.args) in (1, 2, 3)
    ):
        return None
    if len(for_node.iter.args) == 3 and _is_exact_int_const(for_node.iter.args[2]) != 1:
        return None
    start_expr: ast.expr = ast.Constant(value=0) if len(for_node.iter.args) == 1 else for_node.iter.args[0]
    stop_expr: ast.expr = for_node.iter.args[0] if len(for_node.iter.args) == 1 else for_node.iter.args[1]

    outer_mut: Set[str] = set()
    for st in for_node.body:
        outer_mut |= collect_assigned_names(st)
    if ivar in outer_mut:
        return None
    if not (
        _is_pure_invariant_int_expr(start_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
        and _is_pure_invariant_int_expr(stop_expr, outer_mut | {ivar}, pure_int_vars, immutable_seqs)
    ):
        return None

    def _is_i_plus_k(expr: ast.expr, k_req: int) -> bool:
        if k_req == 0:
            return isinstance(expr, ast.Name) and expr.id == ivar
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return (
                (isinstance(expr.left, ast.Name) and expr.left.id == ivar and _is_exact_int_const(expr.right) == k_req)
                or (isinstance(expr.right, ast.Name) and expr.right.id == ivar and _is_exact_int_const(expr.left) == k_req)
            )
        return False

    def _extract_sub(expr: ast.expr) -> Optional[Tuple[str, ast.expr]]:
        if (
            isinstance(expr, ast.Subscript)
            and not isinstance(expr.slice, ast.Slice)
            and isinstance(expr.value, ast.Name)
            and expr.value.id in eligible_seqs
        ):
            return expr.value.id, expr.slice
        return None

    # First check Form C: `m = max(seq[i : i + w])` or `min(...)`
    for idx, st_c in enumerate(for_node.body):
        acc_var: Optional[str] = None
        val_c: Optional[ast.expr] = None
        if isinstance(st_c, ast.Assign) and len(st_c.targets) == 1 and isinstance(st_c.targets[0], ast.Name):
            acc_var, val_c = st_c.targets[0].id, st_c.value
        elif (
            isinstance(st_c, ast.AnnAssign)
            and isinstance(st_c.target, ast.Name)
            and st_c.value is not None
            and isinstance(st_c.annotation, ast.Name)
            and st_c.annotation.id == "int"
        ):
            acc_var, val_c = st_c.target.id, st_c.value
        if (
            acc_var is not None
            and acc_var != ivar
            and (acc_var in pure_int_vars or sum(1 for _ost in for_node.body if acc_var in collect_assigned_names(_ost)) == 1)
            and isinstance(val_c, ast.Call)
            and isinstance(val_c.func, ast.Name)
            and val_c.func.id in ("min", "max")
            and not val_c.keywords
            and len(val_c.args) == 1
            and isinstance(val_c.args[0], ast.Subscript)
            and isinstance(val_c.args[0].value, ast.Name)
            and val_c.args[0].value.id in eligible_seqs
            and isinstance(val_c.args[0].slice, ast.Slice)
            and val_c.args[0].slice.step is None
            and val_c.args[0].slice.lower is not None
            and val_c.args[0].slice.upper is not None
            and _is_i_plus_k(val_c.args[0].slice.lower, 0)
        ):
            up = val_c.args[0].slice.upper
            w_e: Optional[ast.expr] = None
            if isinstance(up, ast.BinOp) and isinstance(up.op, ast.Add):
                if isinstance(up.left, ast.Name) and up.left.id == ivar:
                    w_e = up.right
                elif isinstance(up.right, ast.Name) and up.right.id == ivar:
                    w_e = up.left
            if w_e is not None and _is_pure_invariant_int_expr(w_e, outer_mut | {ivar, acc_var}, pure_int_vars, immutable_seqs):
                return {
                    "form": "slice",
                    "stmt_idx": idx,
                    "span": 1,
                    "ivar": ivar,
                    "start_expr": start_expr,
                    "stop_expr": stop_expr,
                    "acc_var": acc_var,
                    "seq_var": val_c.args[0].value.id,
                    "w_expr": w_e,
                    "is_max": val_c.func.id == "max",
                    "stmts": [st_c],
                }

    # Check Form A & B: `m = seq[i]; for j in range(...): if seq[...] >/< m: m = seq[...]`
    for idx in range(len(for_node.body) - 1):
        st_acc = for_node.body[idx]
        st_loop = for_node.body[idx + 1]
        acc_var = None
        init_e: Optional[ast.expr] = None
        if isinstance(st_acc, ast.Assign) and len(st_acc.targets) == 1 and isinstance(st_acc.targets[0], ast.Name):
            acc_var, init_e = st_acc.targets[0].id, st_acc.value
        elif (
            isinstance(st_acc, ast.AnnAssign)
            and isinstance(st_acc.target, ast.Name)
            and st_acc.value is not None
            and isinstance(st_acc.annotation, ast.Name)
            and st_acc.annotation.id == "int"
        ):
            acc_var, init_e = st_acc.target.id, st_acc.value
        if acc_var is None or acc_var not in pure_int_vars or acc_var == ivar or init_e is None:
            continue
        init_sub = _extract_sub(init_e)
        if init_sub is None or not _is_i_plus_k(init_sub[1], 0):
            continue
        seq_nm = init_sub[0]

        if (
            not isinstance(st_loop, ast.For)
            or st_loop.orelse
            or not isinstance(st_loop.target, ast.Name)
            or len(st_loop.body) != 1
        ):
            continue
        jvar = st_loop.target.id
        if jvar in (ivar, acc_var):
            continue
        leaked = False
        for o_idx, ost in enumerate(for_node.body):
            if o_idx == idx + 1:
                continue
            if (
                isinstance(ost, ast.For)
                and isinstance(ost.target, ast.Name)
                and ost.target.id == jvar
                and not any(isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id == jvar for nd in fast_walk(ost.iter))
                and not ost.orelse
            ):
                continue
            if any(isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id == jvar for nd in fast_walk(ost)):
                leaked = True
                break
        if leaked:
            continue
        if not (
            isinstance(st_loop.iter, ast.Call)
            and isinstance(st_loop.iter.func, ast.Name)
            and st_loop.iter.func.id == "range"
            and not st_loop.iter.keywords
            and len(st_loop.iter.args) in (1, 2, 3)
        ):
            continue
        if len(st_loop.iter.args) == 3 and _is_exact_int_const(st_loop.iter.args[2]) != 1:
            continue
        if_st = st_loop.body[0]
        if not (
            isinstance(if_st, ast.If)
            and not if_st.orelse
            and len(if_st.body) == 1
            and isinstance(if_st.test, ast.Compare)
            and len(if_st.test.ops) == 1
            and len(if_st.test.comparators) == 1
            and type(if_st.test.ops[0]) in (ast.Gt, ast.Lt)
        ):
            continue
        b0 = if_st.body[0]
        if not (
            isinstance(b0, ast.Assign)
            and len(b0.targets) == 1
            and isinstance(b0.targets[0], ast.Name)
            and b0.targets[0].id == acc_var
        ):
            continue
        rhs_b0 = _extract_sub(b0.value)
        if rhs_b0 is None or rhs_b0[0] != seq_nm:
            continue

        op_t = type(if_st.test.ops[0])
        lhs_e, rhs_e = if_st.test.left, if_st.test.comparators[0]
        is_max: Optional[bool] = None
        cmp_sub: Optional[Tuple[str, ast.expr]] = None
        if isinstance(rhs_e, ast.Name) and rhs_e.id == acc_var:
            cmp_sub = _extract_sub(lhs_e)
            is_max = (op_t is ast.Gt)
        elif isinstance(lhs_e, ast.Name) and lhs_e.id == acc_var:
            cmp_sub = _extract_sub(rhs_e)
            is_max = (op_t is ast.Lt)
        if cmp_sub is None or cmp_sub[0] != seq_nm or is_max is None:
            continue
        # Ensure assigned subscript matches compared subscript verbatim
        if ast.dump(cmp_sub[1]) != ast.dump(rhs_b0[1]):
            continue
        sl_expr = cmp_sub[1]
        w_expr: Optional[ast.expr] = None
        rargs = st_loop.iter.args
        if len(rargs) >= 2 and (_is_i_plus_k(rargs[0], 0) or _is_i_plus_k(rargs[0], 1)):
            # Form A: range(i, i + w) or range(i + 1, i + w)
            stop_j = rargs[1]
            if isinstance(sl_expr, ast.Name) and sl_expr.id == jvar and isinstance(stop_j, ast.BinOp) and isinstance(stop_j.op, ast.Add):
                if isinstance(stop_j.left, ast.Name) and stop_j.left.id == ivar:
                    w_expr = stop_j.right
                elif isinstance(stop_j.right, ast.Name) and stop_j.right.id == ivar:
                    w_expr = stop_j.left
        elif len(rargs) == 1 or _is_exact_int_const(rargs[0]) in (0, 1):
            # Form B: range(w) / range(0, w) / range(1, w)
            cand_w = rargs[0] if len(rargs) == 1 else rargs[1]
            if isinstance(sl_expr, ast.BinOp) and isinstance(sl_expr.op, ast.Add):
                if (
                    (isinstance(sl_expr.left, ast.Name) and sl_expr.left.id == ivar and isinstance(sl_expr.right, ast.Name) and sl_expr.right.id == jvar)
                    or (isinstance(sl_expr.right, ast.Name) and sl_expr.right.id == ivar and isinstance(sl_expr.left, ast.Name) and sl_expr.left.id == jvar)
                ):
                    w_expr = cand_w
        if w_expr is None or not _is_pure_invariant_int_expr(w_expr, outer_mut | {ivar, jvar, acc_var}, pure_int_vars, immutable_seqs):
            continue
        return {
            "form": "loop",
            "stmt_idx": idx,
            "span": 2,
            "ivar": ivar,
            "start_expr": start_expr,
            "stop_expr": stop_expr,
            "acc_var": acc_var,
            "seq_var": seq_nm,
            "w_expr": w_expr,
            "is_max": is_max,
            "stmts": [st_acc, st_loop],
        }
    return None


def analyze_sliding_window_int_extrema_pair(
    for_node: ast.For,
    immutable_seqs: Set[str],
    pure_int_vars: Set[str],
    int_seq_vars: Set[str],
) -> Optional[Dict[str, Any]]:
    """Alpha.56 Phase F2: Recognize two adjacent rolling min/max statements over the
    exact same immutable integer sequence and window `(seq, i, w)` inside a unit-step
    outer range loop, lowering BOTH into a single O(N) dual-monotonic-deque pass
    (two stack ring buffers for w <= 64, preallocated List[Int] for w > 64).
    """
    if for_node.orelse or len(for_node.body) < 2:
        return None
    p1 = analyze_sliding_window_int_extrema(for_node, immutable_seqs, pure_int_vars, int_seq_vars)
    if p1 is None:
        return None
    idx1 = int(p1["stmt_idx"])
    span1 = int(p1["span"])
    idx2 = idx1 + span1
    if idx2 >= len(for_node.body):
        return None
    # Probe remainder starting at idx2 using a shallow view of for_node
    sub_for = ast.For(
        target=for_node.target,
        iter=for_node.iter,
        body=for_node.body[idx2:],
        orelse=[],
    )
    p2 = analyze_sliding_window_int_extrema(sub_for, immutable_seqs, pure_int_vars, int_seq_vars)
    if p2 is None or int(p2["stmt_idx"]) != 0:
        return None
    if p2["seq_var"] != p1["seq_var"] or bool(p2["is_max"]) == bool(p1["is_max"]):
        return None
    if p2["acc_var"] == p1["acc_var"]:
        return None
    if ast.dump(p1["w_expr"]) != ast.dump(p2["w_expr"]):
        return None
    # Ensure p1.acc_var is not referenced inside p2's statements
    p1_acc = p1["acc_var"]
    for st2 in p2["stmts"]:
        if any(isinstance(nd, ast.Name) and nd.id == p1_acc for nd in fast_walk(st2)):
            return None
    # Also ensure p1/p2 don't mutate w_expr/start_expr/stop_expr vars (already ensured against outer_mut)
    p_lo, p_hi = (p2, p1) if bool(p1["is_max"]) else (p1, p2)
    return {
        "stmt_idx": idx1,
        "span": span1 + int(p2["span"]),
        "ivar": p1["ivar"],
        "start_expr": p1["start_expr"],
        "stop_expr": p1["stop_expr"],
        "seq_var": p1["seq_var"],
        "w_expr": p1["w_expr"],
        "lo_acc_var": p_lo["acc_var"],
        "hi_acc_var": p_hi["acc_var"],
        "stmts": list(p1["stmts"]) + list(p2["stmts"]),
    }


def _clf_is_pure_const_init(st: ast.stmt) -> Optional[str]:
    """Return target name iff `st` is `name = <int|float|bool literal>`."""
    if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
        tgt, val = st.targets[0].id, st.value
    elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
        tgt, val = st.target.id, st.value
    else:
        return None
    if isinstance(val, ast.Constant) and isinstance(val.value, (int, float, bool)):
        return tgt
    if isinstance(val, ast.UnaryOp) and isinstance(val.op, (ast.USub, ast.UAdd)) and isinstance(val.operand, ast.Constant) and isinstance(val.operand.value, (int, float)) and not isinstance(val.operand.value, bool):
        return tgt
    return None


def _clf_check_body_and_rw(
    stmts: List[ast.stmt], lvar: str, seq_name: str
) -> Optional[Tuple[Set[str], Set[str]]]:
    """Verify loop body is pure scalar accumulation/comparison over `lvar`, returning (reads, writes)."""
    reads: Set[str] = set()
    writes: Set[str] = set()

    def _chk_expr(e: Optional[ast.expr], allow_cmp_bool: bool = False) -> bool:
        if e is None:
            return False
        if isinstance(e, ast.Constant):
            return isinstance(e.value, (int, float, bool))
        if isinstance(e, ast.Name):
            if e.id == seq_name:
                return False
            if e.id != lvar:
                reads.add(e.id)
            return True
        if isinstance(e, ast.UnaryOp):
            if isinstance(e.op, ast.Not):
                return allow_cmp_bool and _chk_expr(e.operand, True)
            return isinstance(e.op, (ast.USub, ast.UAdd)) and _chk_expr(e.operand, False)
        if isinstance(e, ast.BinOp):
            return isinstance(e.op, (ast.Add, ast.Sub, ast.Mult)) and _chk_expr(e.left) and _chk_expr(e.right)
        if isinstance(e, ast.Compare):
            if not allow_cmp_bool:
                return False
            return _chk_expr(e.left) and all(_chk_expr(c) for c in e.comparators) and all(
                isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)) for op in e.ops
            )
        if isinstance(e, ast.BoolOp):
            return allow_cmp_bool and all(_chk_expr(v, True) for v in e.values)
        if isinstance(e, ast.IfExp):
            return _chk_expr(e.test, True) and _chk_expr(e.body) and _chk_expr(e.orelse)
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and not e.keywords:
            if e.func.id in ("abs", "min", "max") and len(e.args) >= (1 if e.func.id == "abs" else 2):
                return all(_chk_expr(a) for a in e.args)
        return False

    def _walk(body: List[ast.stmt]) -> bool:
        for st in body:
            if isinstance(st, ast.Pass):
                continue
            if isinstance(st, ast.AugAssign):
                if not isinstance(st.target, ast.Name) or not isinstance(st.op, (ast.Add, ast.Sub, ast.Mult)):
                    return False
                tn = st.target.id
                if tn in (lvar, seq_name):
                    return False
                writes.add(tn)
                reads.add(tn)
                if not _chk_expr(st.value):
                    return False
            elif isinstance(st, ast.Assign):
                if len(st.targets) != 1 or not isinstance(st.targets[0], ast.Name):
                    return False
                tn = st.targets[0].id
                if tn in (lvar, seq_name):
                    return False
                writes.add(tn)
                if not _chk_expr(st.value):
                    return False
            elif isinstance(st, ast.AnnAssign):
                if not isinstance(st.target, ast.Name) or st.value is None:
                    return False
                tn = st.target.id
                if tn in (lvar, seq_name):
                    return False
                writes.add(tn)
                if not _chk_expr(st.value):
                    return False
            elif isinstance(st, ast.If):
                if not _chk_expr(st.test, True):
                    return False
                if not _walk(st.body) or not _walk(st.orelse):
                    return False
            else:
                return False
        return True

    if not stmts or not _walk(stmts):
        return None
    return reads, writes


def analyze_fusible_consecutive_loops(
    stmts: List[ast.stmt],
    start: int,
    immutable_seqs: Set[str],
) -> Optional[Dict[str, Any]]:
    """Alpha.57 Phase F: Identify >= 2 consecutive pure read-only `for v in seq:` loops
    (with optional pure scalar constant initializers between them) over the same
    immutable non-aliased sequence with zero cross-loop RAW/WAR/WAW dependencies.
    """
    n = len(stmts)
    if start + 1 >= n or not immutable_seqs:
        return None
    first = stmts[start]
    if not (
        isinstance(first, ast.For)
        and not first.orelse
        and isinstance(first.target, ast.Name)
        and isinstance(first.iter, ast.Name)
        and first.iter.id in immutable_seqs
    ):
        return None
    seq_name = first.iter.id
    rw0 = _clf_check_body_and_rw(first.body, first.target.id, seq_name)
    if rw0 is None:
        return None
    loops: List[Tuple[str, ast.For, Set[str], Set[str]]] = [(first.target.id, first, rw0[0], rw0[1])]
    pre_inits: List[ast.stmt] = []
    k = start + 1
    while k < n:
        pending: List[Tuple[str, ast.stmt]] = []
        j = k
        while j < n and not isinstance(stmts[j], ast.For):
            tn = _clf_is_pure_const_init(stmts[j])
            if tn is None or tn == seq_name:
                break
            # Must not touch anything read or written by earlier fused loops
            if any(tn in r or tn in w or tn == lv for lv, _, r, w in loops):
                break
            pending.append((tn, stmts[j]))
            j += 1
        if j >= n or not isinstance(stmts[j], ast.For):
            break
        cand = stmts[j]
        if not (
            not cand.orelse
            and isinstance(cand.target, ast.Name)
            and isinstance(cand.iter, ast.Name)
            and cand.iter.id == seq_name
        ):
            break
        rw_c = _clf_check_body_and_rw(cand.body, cand.target.id, seq_name)
        if rw_c is None:
            break
        rc, wc = rw_c
        # Reject any RAW/WAR/WAW with earlier fused loops
        conflict = False
        for lv_p, _, r_p, w_p in loops:
            if (wc & w_p) or (wc & r_p) or (w_p & rc) or (lv_p in wc) or (cand.target.id in w_p):
                conflict = True
                break
        if conflict:
            break
        # Reject duplicate pending init names touching earlier pending inits or cand lvar
        pend_names = {tn for tn, _ in pending}
        if cand.target.id in pend_names or len(pend_names) != len(pending):
            break
        loops.append((cand.target.id, cand, rc, wc))
        pre_inits.extend(st for _, st in pending)
        k = j + 1
    if len(loops) < 2:
        return None
    return {
        "seq_name": seq_name,
        "loops": [(lv, fn) for lv, fn, _, _ in loops],
        "pre_inits": pre_inits,
        "consumed": k - start,
    }


def collect_loop_invariant_index_maps(
    stmts: List[ast.stmt],
    loop_mutated: Set[str],
    immutable_seqs: Set[str],
    eligible_seq_vars: Set[str],
) -> List[str]:
    """Alpha.57 Phase G: Identify sorted variable names `seq` where 1-arg `seq.index(q)`
    (no start/stop, no keywords) is called inside a loop on a proven immutable,
    non-aliased, loop-invariant integer sequence eligible for lazy O(N+M)
    first-occurrence index-map hoisting.
    """
    allowed = (immutable_seqs & eligible_seq_vars) - loop_mutated
    if not allowed:
        return []
    found: Set[str] = set()
    for st in stmts:
        for nd in fast_walk(st):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and nd.func.attr == "index"
                and not nd.keywords
                and len(nd.args) == 1
                and isinstance(nd.func.value, ast.Name)
                and nd.func.value.id in allowed
            ):
                found.add(nd.func.value.id)
    return sorted(found)
