"""Conservative input-object provenance for generated native return metadata."""
import ast
from ._opt_analysis import fast_iter_children, fast_walk, fast_walk_with_parents
from ._provenance import INTRINSICS

UNKNOWN = -(1 << 62)

# This release qualifies only these Python math call shapes. The table is also
# consumed by code generation; other operations keep Python semantics.
NATIVE_MATH_ARITIES = {
    "sin": 1, "cos": 1, "tan": 1, "sqrt": 1, "log": 1, "log1p": 1, "log2": 1, "log10": 1,
    "exp": 1, "expm1": 1, "sinh": 1, "cosh": 1, "tanh": 1, "asin": 1, "acos": 1, "atan": 1,
    "asinh": 1, "acosh": 1, "atanh": 1, "erf": 1, "erfc": 1, "gamma": 1, "lgamma": 1,
    "radians": 1, "degrees": 1, "fmod": 2,
    "atan2": 2, "hypot": 2, "copysign": 2, "isnan": 1, "isinf": 1, "isfinite": 1,
    "trunc": 1, "fabs": 1,
    "isqrt": 1, "factorial": 1, "comb": 2,
}
NATIVE_MATH_CONSTANTS = frozenset({"pi", "e", "tau", "inf", "nan"})

def native_math_call(node):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "math"):
        return False
    attr = node.func.attr
    if attr in NATIVE_MATH_ARITIES:
        return len(node.args) == NATIVE_MATH_ARITIES[attr] and not node.keywords
    if attr in ("gcd", "lcm"):
        return not node.keywords
    if attr == "perm":
        return not node.keywords and 1 <= len(node.args) <= 2
    if attr == "prod":
        return len(node.args) == 1 and (
            not node.keywords or (len(node.keywords) == 1 and node.keywords[0].arg == "start")
        )
    return False


def _extract_target_names(target):
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out = []
        for elt in target.elts:
            out.extend(_extract_target_names(elt))
        return out
    return []


def _match_unpack_pairs(lhs, rhs):
    if isinstance(lhs, ast.Name):
        return [(lhs.id, rhs)]
    if (
        isinstance(lhs, (ast.Tuple, ast.List))
        and isinstance(rhs, (ast.Tuple, ast.List))
        and len(lhs.elts) == len(rhs.elts)
    ):
        pairs = []
        for l_elt, r_elt in zip(lhs.elts, rhs.elts):
            sub = _match_unpack_pairs(l_elt, r_elt)
            if sub is None:
                return None
            pairs.extend(sub)
        return pairs
    return None


def _unpack_pairs(node):
    if (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], (ast.Tuple, ast.List))
        and isinstance(node.value, (ast.Tuple, ast.List))
    ):
        return _match_unpack_pairs(node.targets[0], node.value)
    return None


def _targets(node):
    if isinstance(node, ast.Assign):
        return [name for t in node.targets for name in _extract_target_names(t)]
    if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        return _extract_target_names(node.target)
    return []


def is_slice_list_str_eligible(fn):
    """
    Identify pure AST `-> list[str]` functions whose only returned list is a newly
    created local list populated exclusively with 2-index `str_param[start:end]`
    slices (step=None) of unmutated `str` parameters. Such functions can execute
    natively via CPython `PyUnicode_Substring` / `PyUnicode_ReadChar` preserving exact
    CPython identity (`chunks[0] is text`, interned singletons) and Unicode semantics.
    """
    if fn.returns is None or ast.unparse(fn.returns) not in ("list[str]", "List[str]"):
        return None
    if fn.args.posonlyargs or fn.args.kwonlyargs or fn.args.vararg or fn.args.kwarg:
        return None
    str_params = set()
    for a in fn.args.args:
        if not a.annotation:
            return None
        if ast.unparse(a.annotation) == "str":
            str_params.add(a.arg)
    if not str_params:
        return None

    returns = [n for n in fast_walk(fn) if isinstance(n, ast.Return)]
    if not returns or any(r.value is None for r in returns):
        return None
    ret_vars = set()
    for r in returns:
        if isinstance(r.value, ast.List) and len(r.value.elts) == 0:
            continue
        if isinstance(r.value, ast.Name) and r.value.id not in {a.arg for a in fn.args.args}:
            ret_vars.add(r.value.id)
        else:
            return None
    if len(ret_vars) != 1:
        return None
    ret_var = next(iter(ret_vars))

    fn_nodes, parent_map = fast_walk_with_parents(fn)

    sliced_params = set()
    for node in fn_nodes:
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "print":
                return None
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "math"
                and not native_math_call(node)
            ):
                return None
        if isinstance(node, ast.Name) and node.id == ret_var:
            parent = parent_map.get(id(node))
            if isinstance(node.ctx, ast.Store):
                if isinstance(parent, ast.AnnAssign) and parent.target is node and isinstance(parent.value, ast.List) and len(parent.value.elts) == 0:
                    continue
                if isinstance(parent, ast.Assign) and len(parent.targets) == 1 and parent.targets[0] is node and isinstance(parent.value, ast.List) and len(parent.value.elts) == 0:
                    continue
                return None
            if isinstance(node.ctx, ast.Load):
                if isinstance(parent, ast.Return) and parent.value is node:
                    continue
                if (
                    isinstance(parent, ast.Attribute)
                    and parent.value is node
                    and parent.attr == "append"
                ):
                    call = parent_map.get(id(parent))
                    stmt = parent_map.get(id(call))
                    if (
                        isinstance(call, ast.Call)
                        and call.func is parent
                        and len(call.args) == 1
                        and not call.keywords
                        and isinstance(stmt, ast.Expr)
                        and stmt.value is call
                    ):
                        arg0 = call.args[0]
                        if (
                            isinstance(arg0, ast.Subscript)
                            and isinstance(arg0.value, ast.Name)
                            and arg0.value.id in str_params
                            and isinstance(arg0.slice, ast.Slice)
                            and arg0.slice.step is None
                            and isinstance(arg0.ctx, ast.Load)
                        ):
                            sliced_params.add(arg0.value.id)
                            continue
                return None

    if not sliced_params:
        return None

    for node in fn_nodes:
        if isinstance(node, ast.Name) and node.id in sliced_params:
            if isinstance(node.ctx, ast.Store):
                return None
            parent = parent_map.get(id(node))
            if isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name) and parent.func.id == "len" and len(parent.args) == 1 and parent.args[0] is node:
                continue
            if isinstance(parent, ast.Subscript) and parent.value is node and isinstance(parent.ctx, ast.Load):
                if isinstance(parent.slice, ast.Slice):
                    call = parent_map.get(id(parent))
                    if (
                        parent.slice.step is None
                        and isinstance(call, ast.Call)
                        and isinstance(call.func, ast.Attribute)
                        and isinstance(call.func.value, ast.Name)
                        and call.func.value.id == ret_var
                        and call.func.attr == "append"
                    ):
                        continue
                    return None
                continue
            return None

    return (ret_var, sliced_params)


def _is_ro_pyds_param_ann(ann) -> bool:
    if ann is None:
        return False
    s = ast.unparse(ann).replace(" ", "")
    if s.startswith("typing."):
        s = s[7:]
    if s.startswith("Dict["):
        s = "dict[" + s[5:]
    elif s.startswith("Set["):
        s = "set[" + s[4:]
    return s in ("dict[int,int]", "dict[str,int]", "dict[int,float]", "dict[str,float]", "set[int]", "set[str]")



class ReturnOrigin:
    def __init__(self, fn, summaries, layout):
        self.fn = fn
        self.layout = layout
        fn_nodes = fast_walk(fn)
        self.arguments = {a.arg: i for i, a in enumerate(fn.args.args)}
        self.types = {a.arg: ast.unparse(a.annotation) for a in fn.args.args if a.annotation}
        self.types.update({n.target.id: ast.unparse(n.annotation) for n in fn_nodes
                           if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)})
        self.sources = {name: {index} for name, index in self.arguments.items()}
        self.summaries = summaries
        self.assignments = [n for n in fn_nodes if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign))]
        sub_dict_assigns = [
            n for n in fn_nodes
            if isinstance(n, ast.Assign) and len(n.targets) == 1
            and isinstance(n.targets[0], ast.Subscript)
            and isinstance(n.targets[0].value, ast.Name)
        ]
        coll_mut_calls = [
            n for n in fn_nodes
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in ("append", "add", "insert", "extend", "update")
            and isinstance(n.func.value, ast.Name)
        ]
        str_aug_assigns = [
            n for n in self.assignments
            if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name)
        ]
        for_nodes = [n for n in fn_nodes if isinstance(n, ast.For)]
        changed = True
        while changed:
            previous = {name: set(items) for name, items in self.sources.items()}
            for node in self.assignments:
                pairs = _unpack_pairs(node)
                if pairs is not None:
                    for name, rhs_elt in pairs:
                        self.sources.setdefault(name, set()).update(self.origins(rhs_elt))
                        inferred = self.expression_type(rhs_elt)
                        if inferred and name not in self.types:
                            self.types[name] = inferred
                        if isinstance(rhs_elt, ast.Name) and name not in self.types and rhs_elt.id in self.types:
                            self.types[name] = self.types[rhs_elt.id]
                    continue
                t_names = _targets(node)
                inferred = self.expression_type(node.value)
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], (ast.Tuple, ast.List))
                    and not isinstance(node.value, (ast.Tuple, ast.List))
                    and inferred
                    and inferred.startswith("list[")
                    and inferred.endswith("]")
                ):
                    inferred = inferred[5:-1]
                for name in t_names:
                    if not isinstance(node,ast.AugAssign) or self.types.get(name)=="str":
                        self.sources.setdefault(name, set()).update(self.origins(node.value))
                    if inferred and name not in self.types:
                        self.types[name]=inferred
                    if isinstance(node.value, ast.Name) and name not in self.types and not (isinstance(node, ast.Assign) and isinstance(node.targets[0], (ast.Tuple, ast.List))):
                        if node.value.id in self.types:
                            self.types[name] = self.types[node.value.id]
            for node in sub_dict_assigns:
                dn = node.targets[0].value.id  # type: ignore[union-attr]
                if self.types.get(dn, "").startswith("dict[") or self.types.get(dn, "").startswith("Dict["):
                    self.sources.setdefault(dn, set()).update(self.origins(node.value))
            for node in coll_mut_calls:
                self.sources.setdefault(node.func.value.id, set()).update(  # type: ignore[union-attr]
                    set().union(*(self.origins(arg) for arg in node.args)))
                if node.func.attr == "append" and node.args and node.func.value.id not in self.types:  # type: ignore[union-attr]
                    et = self.expression_type(node.args[0])
                    if et in ("int", "float", "bool", "str"):
                        self.types[node.func.value.id] = f"list[{et}]"  # type: ignore[union-attr]
            for node in str_aug_assigns:
                if self.types.get(node.target.id) == "str":  # type: ignore[union-attr]
                    self.sources.setdefault(node.target.id, set()).update(self.origins(node.value))  # type: ignore[union-attr]
            for node in for_nodes:
                self._update_for_target_sources_and_types(node.target, node.iter)
            changed = self.sources != previous
        self.returns = [n.value for n in fn_nodes if isinstance(n, ast.Return) and n.value is not None]
        self.returned = set().union(*(self.origins(n) for n in self.returns))
        self.needed = {n.id for value in self.returns for n in self._alias_names(value)}
        changed = True
        while changed:
            previous = set(self.needed)
            for node in self.assignments:
                pairs = _unpack_pairs(node)
                if pairs is not None:
                    for name, rhs_elt in pairs:
                        if name in self.needed:
                            self.needed.update(n.id for n in self._alias_names(rhs_elt))
                elif set(_targets(node)) & self.needed:
                    if isinstance(node, ast.AugAssign) and self.types.get(_targets(node)[0]) in ("int", "float", "bool"):
                        continue
                    self.needed.update(n.id for n in self._alias_names(node.value))
            changed = previous != self.needed
        self.needed = {name for name in self.needed if self.sources.get(name)}
        self.assigned = {name for node in fn_nodes for name in _targets(node)}
        self.slice_list_str = is_slice_list_str_eligible(fn)
        from . import _opt_analysis as _oa63
        self.dedup_list_spec = _oa63.analyze_unique_ordered_dedup(fn)
        self.dict_ret_spec = _oa63.analyze_dict_return_kernel(fn)
        self.multi_red_spec = _oa63.analyze_multi_reduction_single_pass(fn)
        self.topk_spec = _oa63.analyze_topk_or_sorted_extremum(fn)
        self.pair_tuple_spec = _oa63.analyze_scalar_pair_return(fn)
        self.ptr_buffer_only = False
        self.ptr_buf_req_ids = set()
        self.reason = self._restriction()
        self.scalar = (self.fn.returns is not None and not ast.unparse(self.fn.returns).startswith("list[")) and (self.slice_list_str is None)
        occupied = {n.id for n in fn_nodes if isinstance(n, ast.Name)} | set(self.arguments)
        prefix = "_hotloop_origin"
        while any(name.startswith(prefix) for name in occupied):
            prefix += "_"
        self.prefix = prefix
        self.counter = 0
        self.tags = {name: f"{prefix}_{i}" for i, name in enumerate(sorted(self.needed & self.assigned))}
        self.slots = {name: tag + "_item" for name, tag in self.tags.items()}
        self.static_returns = self._solve_static_returns()
        if self.static_returns is not None:
            # Proven static per-return origins: no runtime tag/slot locals needed.
            self.tags = {}
            self.slots = {}

    def _solve_static_returns(self):
        """Prove static per-Return (tag, slot) across <=4 bool flag variables."""
        if self.reason or not self.scalar or not self.tags:
            return None
        if any(isinstance(n, (ast.NamedExpr, ast.Delete, ast.Global, ast.Nonlocal)) for n in fast_walk(self.fn)):
            return None
        simple_kinds = ("constant", "format_int", "value", "string_identity", "name")
        ret_stmts = [n for n in fast_walk(self.fn) if isinstance(n, ast.Return)]
        if not ret_stmts:
            return None
        ret_keys = []
        for rnode in ret_stmts:
            if rnode.value is None or self.descriptor(rnode.value)[0] not in simple_kinds:
                return None
            rk = (getattr(rnode, "lineno", -1), getattr(rnode, "col_offset", -1))
            if rk[0] < 0 or rk[1] < 0 or rk in ret_keys:
                return None
            ret_keys.append(rk)

        # Identify pure local boolean flags: never parameters, never loop targets,
        # and only assigned literal Python bools (True/False).
        non_bool_targets = set(self.arguments)
        for node in fast_walk(self.fn):
            if isinstance(node, ast.For):
                non_bool_targets.update(_targets(node.target))
            elif isinstance(node, ast.AugAssign):
                non_bool_targets.update(_targets(node.target))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                ts = _targets(node)
                val = node.value
                if (
                    len(ts) != 1
                    or val is None
                    or not (isinstance(val, ast.Constant) and type(val.value) is bool)
                ):
                    non_bool_targets.update(ts)
        bool_vars = tuple(sorted(
            name for name in self.assigned if name not in non_bool_targets
        ))
        if len(bool_vars) > 4:
            return None
        bool_idx = {name: i for i, name in enumerate(bool_vars)}
        tracked = tuple(sorted((self.needed & self.assigned) | set(self.arguments)))
        tr_idx = {name: i for i, name in enumerate(tracked)}

        _DYN = ("__DYN__", "__DYN__")
        _UNSET = None
        MAX_STATES = 64

        def eval_bool(test, b_tuple):
            if isinstance(test, ast.Constant) and type(test.value) is bool:
                return test.value
            if isinstance(test, ast.Name) and test.id in bool_idx:
                return b_tuple[bool_idx[test.id]]
            if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
                sub = eval_bool(test.operand, b_tuple)
                return None if sub is None else (not sub)
            if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
                vals = [eval_bool(v, b_tuple) for v in test.values]
                if any(v is False for v in vals):
                    return False
                if all(v is True for v in vals):
                    return True
                return None
            if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
                vals = [eval_bool(v, b_tuple) for v in test.values]
                if any(v is True for v in vals):
                    return True
                if all(v is False for v in vals):
                    return False
                return None
            return None

        def eval_expr_origin(expr, o_tuple):
            kind, src = self.descriptor(expr)
            if kind == "constant":
                return ("-2", str(src))
            if kind == "format_int":
                return ("-3", "-1")
            if kind == "value":
                return ("-1", "-1")
            if kind == "string_identity":
                return eval_expr_origin(src, o_tuple)
            if kind == "name":
                if src in tr_idx:
                    return o_tuple[tr_idx[src]]
                if src in self.arguments:
                    return (str(self.arguments[src]), "-1")
                return _UNSET
            return _DYN

        def filter_states(states, test, want_true):
            out = set()
            for b_t, o_t in states:
                ev = eval_bool(test, b_t)
                if ev is None or ev is want_true:
                    out.add((b_t, o_t))
            return out

        def kill_names(states, names):
            kills = [tr_idx[n] for n in names if n in tr_idx]
            if not kills:
                return states
            out = set()
            for b_t, o_t in states:
                nl = list(o_t)
                for idx in kills:
                    nl[idx] = _DYN
                out.add((b_t, tuple(nl)))
            return out

        ret_map = {rk: set() for rk in ret_keys}

        def exec_stmts(stmts, states):
            cur = set(states)
            brk = set()
            cont = set()
            for stmt in stmts:
                if not cur:
                    break
                if len(cur) > MAX_STATES:
                    raise ValueError("state limit exceeded")
                if isinstance(stmt, ast.Pass):
                    continue
                if isinstance(stmt, ast.Expr):
                    continue
                if isinstance(stmt, ast.Break):
                    brk |= cur
                    cur = set()
                    continue
                if isinstance(stmt, ast.Continue):
                    cont |= cur
                    cur = set()
                    continue
                if isinstance(stmt, ast.Raise):
                    cur = set()
                    continue
                if isinstance(stmt, ast.Assert):
                    cur = filter_states(cur, stmt.test, True)
                    continue
                if isinstance(stmt, ast.Return):
                    rid = (stmt.lineno, stmt.col_offset)
                    for _b_t, o_t in cur:
                        orig = eval_expr_origin(stmt.value, o_t)
                        if orig is _UNSET or orig == _DYN:
                            raise ValueError("dynamic return")
                        ret_map[rid].add(orig)
                    cur = set()
                    continue
                if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                    pairs = _unpack_pairs(stmt)
                    if pairs is not None:
                        nxt = set()
                        for b_t, o_t in cur:
                            bl = list(b_t)
                            ol = list(o_t)
                            rhs_origs = [eval_expr_origin(rhs_e, o_t) for _, rhs_e in pairs]
                            for (tname, rhs_e), rhs_orig in zip(pairs, rhs_origs):
                                if isinstance(rhs_e, ast.Constant) and type(rhs_e.value) is bool and tname in bool_idx:
                                    bl[bool_idx[tname]] = rhs_e.value
                                if tname in tr_idx:
                                    ol[tr_idx[tname]] = rhs_orig if rhs_orig is not None else _DYN
                            nxt.add((tuple(bl), tuple(ol)))
                        cur = nxt
                        continue
                    if isinstance(stmt, ast.AnnAssign):
                        if stmt.value is None or not isinstance(stmt.target, ast.Name):
                            cur = kill_names(cur, _targets(stmt))
                            continue
                        t_names = [stmt.target.id]
                        rhs = stmt.value
                    else:
                        if not all(isinstance(t, ast.Name) for t in stmt.targets):
                            cur = kill_names(cur, _targets(stmt))
                            continue
                        t_names = [t.id for t in stmt.targets]
                        rhs = stmt.value
                    nxt = set()
                    is_lit_bool = isinstance(rhs, ast.Constant) and type(rhs.value) is bool
                    for b_t, o_t in cur:
                        bl = list(b_t)
                        ol = list(o_t)
                        rhs_orig = eval_expr_origin(rhs, o_t)
                        for tname in t_names:
                            if is_lit_bool and tname in bool_idx:
                                bl[bool_idx[tname]] = rhs.value
                            if tname in tr_idx:
                                ol[tr_idx[tname]] = rhs_orig if rhs_orig is not None else _DYN
                        nxt.add((tuple(bl), tuple(ol)))
                    cur = nxt
                    continue
                if isinstance(stmt, ast.AugAssign):
                    if not isinstance(stmt.target, ast.Name):
                        cur = kill_names(cur, _targets(stmt))
                        continue
                    tname = stmt.target.id
                    if tname in tr_idx:
                        idx = tr_idx[tname]
                        is_scalar_num = (
                            self.types.get(tname) in ("int", "float", "bool")
                            and not isinstance(stmt.op, ast.Mod)
                        )
                        new_val = ("-1", "-1") if is_scalar_num else _DYN
                        cur = {
                            (b_t, o_t[:idx] + (new_val,) + o_t[idx + 1:])
                            for b_t, o_t in cur
                        }
                    continue
                if isinstance(stmt, ast.If):
                    t_in = filter_states(cur, stmt.test, True)
                    f_in = filter_states(cur, stmt.test, False)
                    t_ft, t_brk, t_cont = exec_stmts(stmt.body, t_in) if t_in else (set(), set(), set())
                    f_ft, f_brk, f_cont = exec_stmts(stmt.orelse, f_in) if f_in else (set(), set(), set())
                    cur = t_ft | f_ft
                    brk |= t_brk | f_brk
                    cont |= t_cont | f_cont
                    continue
                if isinstance(stmt, (ast.For, ast.While)):
                    head = set(cur)
                    all_brk = set()
                    t_names = _targets(stmt.target) if isinstance(stmt, ast.For) else []
                    for _ in range(32):
                        if isinstance(stmt, ast.While):
                            b_in = filter_states(head, stmt.test, True)
                        else:
                            b_in = kill_names(head, t_names)
                        b_ft, b_brk, b_cont = exec_stmts(stmt.body, b_in) if b_in else (set(), set(), set())
                        all_brk |= b_brk
                        next_head = head | b_ft | b_cont
                        if len(next_head) > MAX_STATES:
                            raise ValueError("loop state limit")
                        if next_head == head:
                            break
                        head = next_head
                    else:
                        raise ValueError("loop did not converge")
                    normal_exit = filter_states(head, stmt.test, False) if isinstance(stmt, ast.While) else head
                    if stmt.orelse:
                        e_ft, e_brk, e_cont = exec_stmts(stmt.orelse, normal_exit) if normal_exit else (set(), set(), set())
                        cur = e_ft | all_brk
                        brk |= e_brk
                        cont |= e_cont
                    else:
                        cur = normal_exit | all_brk
                    continue
                raise ValueError(f"unsupported stmt {type(stmt).__name__}")
            return cur, brk, cont

        init_bool = (None,) * len(bool_vars)
        init_orig = tuple(
            (str(self.arguments[name]), "-1") if name in self.arguments else _UNSET
            for name in tracked
        )
        try:
            exec_stmts(self.fn.body, {(init_bool, init_orig)})
        except ValueError:
            return None

        result = {}
        for rnode in ret_stmts:
            rid = (rnode.lineno, rnode.col_offset)
            pairs = ret_map[rid]
            if len(pairs) != 1:
                return None
            pair = next(iter(pairs))
            if pair == _DYN or pair[0] is None or pair[1] is None:
                return None
            result[rid] = pair
        return result

    def _bind_iter_target(self, target, iter_node, update_fn):
        def _bind_spec(tgt, spec):
            kind = spec[0]
            if kind == "scalar":
                _, srcs, typ = spec
                if isinstance(tgt, ast.Name):
                    update_fn(tgt.id, srcs, typ)
            elif kind == "tuple":
                _, elt_specs = spec
                if isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == len(elt_specs):
                    for sub_t, sub_spec in zip(tgt.elts, elt_specs):
                        _bind_spec(sub_t, sub_spec)
                    return
                for tname in _extract_target_names(tgt):
                    update_fn(tname, {UNKNOWN}, None)

        def _iter_spec(it):
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Name):
                fid = it.func.id
                if fid == "enumerate" and it.args:
                    seq_node = it.args[0]
                    start_node = it.args[1] if len(it.args) > 1 else None
                    for kw in it.keywords:
                        if kw.arg == "start" and start_node is None:
                            start_node = kw.value
                    idx_srcs = self.origins(start_node) if (start_node is not None and not isinstance(start_node, ast.Constant)) else set()
                    return ("tuple", [("scalar", idx_srcs, "int"), _iter_spec(seq_node)])
                if fid == "zip" and it.args:
                    return ("tuple", [_iter_spec(a) for a in it.args])
                if fid == "reversed" and len(it.args) == 1 and not it.keywords:
                    return _iter_spec(it.args[0])
                if fid == "range":
                    return ("scalar", set(), "int")
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and isinstance(it.func.value, ast.Name):
                dt = self.types.get(it.func.value.id, "")
                if dt.startswith(("dict[", "Dict[")) and dt.endswith("]") and "," in dt:
                    inner = dt[5:-1]
                    kt, vt = [p.strip() for p in inner.split(",", 1)]
                    if it.func.attr == "keys":
                        return ("scalar", set(), kt)
                    if it.func.attr == "values":
                        return ("scalar", self.origins(it.func.value), vt)
                    if it.func.attr == "items":
                        return ("tuple", [("scalar", set(), kt), ("scalar", self.origins(it.func.value), vt)])
            if isinstance(it, ast.Tuple) and it.elts:
                elem_t = self.expression_type(it.elts[0])
                return ("scalar", set().union(*(self.origins(e) for e in it.elts)), elem_t)
            it_t = self.expression_type(it)
            if it_t == "str":
                elem_t = "str"
            elif it_t and it_t.startswith("list["):
                elem_t = it_t[5:-1]
            elif it_t and it_t.startswith(("dict[", "Dict[")) and it_t.endswith("]") and "," in it_t:
                elem_t = it_t[5:-1].split(",", 1)[0].strip()
            elif it_t and it_t.startswith(("set[", "Set[")) and it_t.endswith("]"):
                elem_t = it_t[4:-1].strip()
            else:
                elem_t = None
            return ("scalar", self.origins(it), elem_t)

        _bind_spec(target, _iter_spec(iter_node))

    def _update_for_target_sources_and_types(self, target, iter_node):
        def _upd(name, srcs, typ):
            self.sources.setdefault(name, set()).update(srcs)
            if typ and name not in self.types:
                self.types[name] = typ
        self._bind_iter_target(target, iter_node, _upd)

    def _with_comp_generators(self, generators, fn):
        saved_sources = {}
        saved_types = {}
        def _upd(name, srcs, typ):
            if name not in saved_sources:
                saved_sources[name] = self.sources.get(name)
            if name not in saved_types:
                saved_types[name] = self.types.get(name)
            self.sources[name] = set(srcs)
            if typ:
                self.types[name] = typ
        for comp in generators:
            self._bind_iter_target(comp.target, comp.iter, _upd)
        try:
            return fn()
        finally:
            for k, old in saved_sources.items():
                if old is None:
                    self.sources.pop(k, None)
                else:
                    self.sources[k] = old
            for k, old in saved_types.items():
                if old is None:
                    self.types.pop(k, None)
                else:
                    self.types[k] = old

    def expression_type(self,node):
        if isinstance(node,ast.Name):
            return self.types.get(node.id)
        if isinstance(node,ast.Constant) and type(node.value) in (str,float,int,bool):
            return type(node.value).__name__
        if isinstance(node,ast.UnaryOp):
            return self.expression_type(node.operand)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "math" and node.attr in NATIVE_MATH_CONSTANTS:
                return "float"
            return None
        if isinstance(node,ast.BinOp):
            left,right=self.expression_type(node.left),self.expression_type(node.right)
            if isinstance(node.op, (ast.BitOr, ast.BitAnd, ast.Sub, ast.BitXor)):
                if left and right and left == right and left.startswith("set["):
                    return left
            if left==right=="str" and isinstance(node.op, ast.Add): return "str"
            if isinstance(node.op, ast.Mult) and ((left == "str" and right in ("int", "bool")) or (right == "str" and left in ("int", "bool"))):
                return "str"
            if isinstance(node.op, ast.Mult):
                if left and left.startswith("list[") and right in ("int", "bool"):
                    return left
                if right and right.startswith("list[") and left in ("int", "bool"):
                    return right
            if left in ("int","float") and right in ("int","float"):
                return "float" if "float" in (left,right) or isinstance(node.op,ast.Div) else "int"
        if isinstance(node,ast.Subscript):
            value=self.expression_type(node.value)
            if value=="str": return "str"
            if value and value.startswith("list["): return value[5:-1]
            if value and value.startswith(("dict[", "Dict[")) and value.endswith("]") and "," in value:
                return value[5:-1].split(",", 1)[1].strip()
        if isinstance(node,ast.IfExp):
            bt = self.expression_type(node.body)
            et = self.expression_type(node.orelse)
            if bt == et:
                return bt
            if {bt, et} <= {"int", "float"}:
                return "float"
            return bt or et
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            elt_t = self._with_comp_generators(node.generators, lambda: self.expression_type(node.elt))
            if elt_t:
                return f"list[{elt_t}]" if isinstance(node, ast.ListComp) else elt_t
        if isinstance(node, ast.SetComp):
            elt_t = self._with_comp_generators(node.generators, lambda: self.expression_type(node.elt))
            if elt_t == "bool":
                elt_t = "int"
            if elt_t in ("int", "str"):
                return f"set[{elt_t}]"
        if isinstance(node, ast.List) and node.elts:
            et = self.expression_type(node.elts[0])
            if et:
                return f"list[{et}]"
        if isinstance(node, ast.Set) and node.elts:
            et = self.expression_type(node.elts[0])
            if et == "bool":
                et = "int"
            if et in ("int", "str") and all(
                self.expression_type(e) in (("int", "bool") if et == "int" else ("str",))
                for e in node.elts
            ):
                return f"set[{et}]"
        if isinstance(node, ast.Dict) and node.keys and node.values:
            kts = [self.expression_type(k) if k is not None else None for k in node.keys]
            vts = [self.expression_type(v) for v in node.values]
            if all(t in ("int", "bool") for t in kts):
                kt = "int"
            elif all(t == "str" for t in kts):
                kt = "str"
            else:
                kt = None
            if all(t == "bool" for t in vts):
                vt = "bool"
            elif all(t in ("int", "bool") for t in vts):
                vt = "int"
            elif all(t in ("int", "bool", "float") for t in vts):
                vt = "float"
            elif all(t == "str" for t in vts):
                vt = "str"
            else:
                vt = None
            if kt and vt:
                return f"dict[{kt}, {vt}]"
        if isinstance(node, ast.DictComp):
            kt = self._with_comp_generators(node.generators, lambda: self.expression_type(node.key))
            vt = self._with_comp_generators(node.generators, lambda: self.expression_type(node.value))
            if kt and vt:
                return f"dict[{kt}, {vt}]"
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name):
            def _iter_elem_t(seq_node: ast.AST):
                if isinstance(seq_node, ast.GeneratorExp):
                    return self._with_comp_generators(seq_node.generators, lambda: self.expression_type(seq_node.elt))
                if isinstance(seq_node, ast.Call) and isinstance(seq_node.func, ast.Name) and seq_node.func.id == "range":
                    return "int"
                st = self.expression_type(seq_node)
                if st == "str":
                    return "str"
                if st and st.startswith(("list[", "List[")) and st.endswith("]"):
                    return st[5:-1].strip()
                if st and st.startswith(("set[", "Set[")) and st.endswith("]"):
                    return st[4:-1].strip()
                return None

            if node.func.id == "set" and len(node.args) == 1 and not node.keywords:
                et = _iter_elem_t(node.args[0])
                if et in ("int", "str"):
                    return f"set[{et}]"
            if (
                node.func.id == "dict"
                and not node.keywords
                and len(node.args) == 1
                and isinstance(zc := node.args[0], ast.Call)
                and isinstance(zc.func, ast.Name)
                and zc.func.id == "zip"
                and len(zc.args) == 2
                and all(kw.arg == "strict" for kw in zc.keywords)
            ):
                kt = _iter_elem_t(zc.args[0])
                vt = _iter_elem_t(zc.args[1])
                if kt in ("int", "str") and vt in ("int", "float", "bool", "str"):
                    return f"dict[{kt}, {vt}]"
            if node.func.id in ("str","int","float","bool"): return node.func.id
            if node.func.id in ("len","ord"): return "int"
            if node.func.id in ("any","all"): return "bool"
            if node.func.id=="sum" and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "reversed" and len(arg0.args) == 1 and not arg0.keywords:
                    arg0 = arg0.args[0]
                if isinstance(arg0, ast.GeneratorExp):
                    et = self._with_comp_generators(arg0.generators, lambda: self.expression_type(arg0.elt))
                elif isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "range":
                    et = "int"
                else:
                    at = self.expression_type(arg0)
                    et = at[5:-1] if (at and at.startswith("list[")) else "int"
                st = self.expression_type(node.args[1]) if len(node.args) > 1 else None
                if "float" in (et, st):
                    return "float"
                return "int"
            if node.func.id in ("min", "max") and node.args:
                if len(node.args) >= 2:
                    ts = [self.expression_type(a) for a in node.args]
                else:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "reversed" and len(arg0.args) == 1 and not arg0.keywords:
                        arg0 = arg0.args[0]
                    if isinstance(arg0, ast.GeneratorExp):
                        et = self._with_comp_generators(arg0.generators, lambda: self.expression_type(arg0.elt))
                    elif isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "range":
                        et = "int"
                    else:
                        at = self.expression_type(arg0)
                        et = "str" if at == "str" else (at[5:-1] if (at and at.startswith("list[")) else None)
                    ts = [et]
                    for kw in node.keywords:
                        if kw.arg == "default":
                            ts.append(self.expression_type(kw.value))
                ts = [t for t in ts if t is not None]
                if ts:
                    if "float" in ts:
                        return "float"
                    if all(t == ts[0] for t in ts):
                        return ts[0]
                    if set(ts) <= {"int", "bool"}:
                        return "int"
            if node.func.id == "pow" and len(node.args) == 2 and not node.keywords:
                return self.expression_type(ast.BinOp(left=node.args[0], op=ast.Pow(), right=node.args[1]))
            if node.func.id in ("str", "chr", "hex", "bin", "oct"): return "str"
            if node.func.id == "round": return "int"
            if node.func.id == "divmod": return "tuple[int, int]"
            if node.func.id == "sorted" and node.args:
                arg0 = node.args[0]
                if isinstance(arg0, ast.GeneratorExp):
                    et = self._with_comp_generators(arg0.generators, lambda: self.expression_type(arg0.elt))
                    return f"list[{et}]" if et else None
                st = self.expression_type(arg0)
                if st == "str":
                    return "list[str]"
                return st
            fn=self.layout.function_nodes.get(node.func.id)
            if fn and fn.returns: return ast.unparse(fn.returns)
        if isinstance(node,ast.Compare):
            return "bool"
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
                if node.func.attr in ("trunc", "isqrt", "factorial", "gcd", "lcm", "comb", "perm"):
                    return "int"
                if node.func.attr == "prod":
                    pts = []
                    if node.args:
                        a0 = node.args[0]
                        if isinstance(a0, ast.GeneratorExp):
                            pts.append(self.expression_type(a0.elt))
                        else:
                            it_t = self.expression_type(a0)
                            if it_t and it_t.startswith("list[") and it_t.endswith("]"):
                                pts.append(it_t[5:-1])
                            else:
                                pts.append("int")
                    for kw in node.keywords:
                        if kw.arg == "start":
                            pts.append(self.expression_type(kw.value))
                    return "float" if "float" in pts else "int"
                if node.func.attr in ("isnan", "isinf", "isfinite"):
                    return "bool"
                return "float"
            if node.func.attr in ("union", "intersection", "difference", "symmetric_difference"):
                rt = self.expression_type(node.func.value)
                if rt and rt.startswith("set["):
                    return rt
            if node.func.attr in ("issubset", "issuperset", "isdisjoint"):
                rt = self.expression_type(node.func.value)
                if rt and rt.startswith("set["):
                    return "bool"
            if node.func.attr in ("count", "index", "find", "rfind", "rindex"):
                return "int"
            if node.func.attr in ("get", "pop", "setdefault"):
                rt = self.expression_type(node.func.value)
                if rt and rt.startswith(("dict[", "Dict[")) and rt.endswith("]") and "," in rt:
                    return rt[5:-1].split(",", 1)[1].strip()
                if node.func.attr == "pop" and rt and rt.startswith("list["):
                    return rt[5:-1]
            if node.func.attr == "copy":
                return self.expression_type(node.func.value)
            if node.func.attr in ("startswith", "endswith", "isascii", "isdigit", "isalpha", "isalnum", "isspace"):
                return "bool"
            if node.func.attr in ("join", "strip", "lstrip", "rstrip", "replace", "lower", "upper", "capitalize", "swapcase", "ljust", "rjust", "center", "removeprefix", "removesuffix", "zfill"):
                return "str"
            if node.func.attr in ("split", "rsplit", "splitlines"):
                return "list[str]"
            if node.func.attr in ("partition", "rpartition"):
                return "tuple[str, str, str]"
        if isinstance(node, ast.JoinedStr):
            return "str"
        return None

    def origins(self, node):
        if node is None:
            return set()
        if isinstance(node, ast.JoinedStr):
            if not node.values:
                return set()
            has_nonempty_lit = any(isinstance(v, ast.Constant) and isinstance(v.value, str) and len(v.value) > 0 for v in node.values)
            if has_nonempty_lit:
                return set()
            if len(node.values) == 1 and isinstance(node.values[0], ast.FormattedValue):
                return self.origins(node.values[0].value) | {UNKNOWN}
            return {UNKNOWN}
        if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            return self._with_comp_generators(node.generators, lambda: self.origins(node.elt))
        constant=self.layout.constant(self.fn.name,node)
        if constant is not None:
            return {-(constant+2)}
        if isinstance(node,ast.Constant):
            return {UNKNOWN}
        if isinstance(node,ast.Attribute):
            return {UNKNOWN}
        if isinstance(node, ast.Name):
            return self.sources.get(node.id, set())
        if isinstance(node, ast.UnaryOp):
            return self.origins(node.operand) if isinstance(node.op, ast.UAdd) else set()
        if isinstance(node, ast.Subscript):
            # A list lookup retains the element. A full string slice may
            # retain its source; without a slice identity proof, fall back.
            value_type = self.types.get(node.value.id) if isinstance(node.value, ast.Name) else None
            if value_type and (value_type.startswith("list[") or
                               value_type.startswith(("dict[", "Dict[")) or
                               (value_type == "str" and isinstance(node.slice, ast.Slice))):
                return self.origins(node.value)
            return set()
        if isinstance(node, ast.Dict):
            return set().union(*(self.origins(v) for v in node.values))
        if isinstance(node, ast.DictComp):
            return self._with_comp_generators(node.generators, lambda: self.origins(node.value))
        if isinstance(node, (ast.BoolOp, ast.List, ast.Tuple, ast.Set)):
            children = node.values if isinstance(node, ast.BoolOp) else node.elts
            return set().union(*(self.origins(n) for n in children))
        if isinstance(node, ast.IfExp):
            return self.origins(node.body) | self.origins(node.orelse)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op,ast.Mod) and self.expression_type(node)=="int":
                return self.origins(node.left)
            left,right=self.expression_type(node.left),self.expression_type(node.right)
            if left=="str" or right=="str":
                if isinstance(node.op, ast.Mult):
                    return self.origins(node.left if left == "str" else node.right)
                def _prov_nonempty(ex):
                    if isinstance(ex, ast.Constant) and isinstance(ex.value, str):
                        return len(ex.value) > 0
                    if isinstance(ex, ast.BinOp) and isinstance(ex.op, ast.Add) and self.expression_type(ex) == "str":
                        return _prov_nonempty(ex.left) or _prov_nonempty(ex.right)
                    return False
                res = set()
                if not _prov_nonempty(node.right):
                    res |= self.origins(node.left)
                if not _prov_nonempty(node.left):
                    res |= self.origins(node.right)
                if self.expression_type(node) != "str":
                    res.add(UNKNOWN)
                return res
            if left and left.startswith("list[") and isinstance(node.op, ast.Mult):
                return self.origins(node.left)
            if right and right.startswith("list[") and isinstance(node.op, ast.Mult):
                return self.origins(node.right)
            return set()
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                name = node.func.id
                if name=="str" and len(node.args)==1 and self.expression_type(node.args[0])!="str":
                    return {UNKNOWN}
                if (
                    name == "dict"
                    and not node.keywords
                    and len(node.args) == 1
                    and isinstance(zc := node.args[0], ast.Call)
                    and isinstance(zc.func, ast.Name)
                    and zc.func.id == "zip"
                    and len(zc.args) == 2
                    and all(kw.arg == "strict" for kw in zc.keywords)
                ):
                    return self.origins(zc.args[1])
                if name == "int" and node.args and self.expression_type(node.args[0]) in ("str", "float"):
                    return set()
                if name == "float" and node.args and self.expression_type(node.args[0]) in ("str", "int"):
                    return set()
                if name == "round" and len(node.args) == 1 and not node.keywords:
                    return self.origins(node.args[0]) if self.expression_type(node.args[0]) == "int" else set()
                if name in {"len", "range", "ord", "chr", "bool", "any", "all", "divmod", "hex", "bin", "oct", "pow", "list"}:
                    return set()
                if name == "sum":
                    if len(node.args) <= 1:
                        return set()
                    start_arg = node.args[1]
                    if isinstance(start_arg, ast.Constant) and type(start_arg.value) in (int, float):
                        return set()
                    return self.origins(start_arg) | {UNKNOWN}
                if name in self.summaries:
                    values=self.summaries[name]
                    constants={x for x in values if x<0}
                    if any(x>=0 for x in values):
                        constants.update(set().union(*(self.origins(n) for n in node.args)))
                    return constants
                return set().union(*(self.origins(n) for n in
                                         [*node.args, *(kw.value for kw in node.keywords)]))
            if isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
                    if node.func.attr == "trunc" and len(node.args) == 1 and self.expression_type(node.args[0]) == "int":
                        return self.origins(node.args[0])
                    return set()
                if node.func.attr in ("get", "pop"):
                    dt = self.expression_type(node.func.value)
                    if dt and dt.startswith(("dict[", "Dict[")):
                        return self.origins(node.func.value) | (self.origins(node.args[1]) if len(node.args) >= 2 else set())
                if node.func.attr in ("strip", "lstrip", "rstrip", "replace", "split", "partition", "rpartition", "lower", "upper", "capitalize", "swapcase", "ljust", "rjust", "center", "splitlines"):
                    return self.origins(node.func.value)
                if node.func.attr == "join" and len(node.args) == 1 and not node.keywords:
                    arg0 = node.args[0]
                    if isinstance(arg0, (ast.List, ast.Tuple)):
                        if len(arg0.elts) == 0:
                            return set()
                        if len(arg0.elts) == 1:
                            return self.origins(arg0.elts[0])
                        # CPython sep.join(parts) with len >= 2 and total fixed constant bytes >= 2
                        # (with constant non-empty separator or provably non-empty literal parts)
                        # strictly exceeds every input length and cannot be 1-char interned.
                        def _min_const_bytes(ex: ast.expr) -> int:
                            if isinstance(ex, ast.Constant) and isinstance(ex.value, str):
                                return len(ex.value.encode("utf-8"))
                            if isinstance(ex, ast.JoinedStr):
                                return sum(
                                    len(v.value.encode("utf-8"))
                                    for v in ex.values
                                    if isinstance(v, ast.Constant) and isinstance(v.value, str)
                                )
                            return 0
                        sep_node = node.func.value
                        sep_const_b = _min_const_bytes(sep_node) if isinstance(sep_node, ast.Constant) else 0
                        min_parts_b = sum(_min_const_bytes(e) for e in arg0.elts)
                        if sep_const_b * (len(arg0.elts) - 1) + min_parts_b >= 2 and (
                            sep_const_b >= 1 or sum(1 for e in arg0.elts if _min_const_bytes(e) >= 1) >= 2
                        ):
                            return set()
                        return {x for x in self.origins(arg0) if x >= 0}
                    raw_o = self.origins(arg0)
                    if not any(x >= 0 for x in raw_o) and isinstance(arg0, ast.Name):
                        all_fresh_appends = True
                        for st in fast_walk(self.fn):
                            if isinstance(st, (ast.Assign, ast.AnnAssign)) and arg0.id in _targets(st):
                                if not (isinstance(st.value, ast.List) and len(st.value.elts) == 0):
                                    all_fresh_appends = False
                                    break
                            elif isinstance(st, ast.Call) and isinstance(st.func, ast.Attribute) and isinstance(st.func.value, ast.Name) and st.func.value.id == arg0.id:
                                if st.func.attr != "append" or len(st.args) != 1 or not (isinstance(st.args[0], ast.BinOp) and isinstance(st.args[0].op, ast.Add)):
                                    all_fresh_appends = False
                                    break
                            elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name) and st.target.id == arg0.id:
                                all_fresh_appends = False
                                break
                            elif isinstance(st, ast.Subscript) and isinstance(st.ctx, ast.Store) and isinstance(st.value, ast.Name) and st.value.id == arg0.id:
                                all_fresh_appends = False
                                break
                        if all_fresh_appends:
                            return set()
                    return raw_o
            return set()
        return set()

    def _alias_names(self, node):
        if isinstance(node, ast.Name):
            return [node]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return self._alias_names(node.operand)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=="str" and node.args and self.expression_type(node.args[0])!="str":
            return []
        if self.origins(node):
            if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Mod) and self.expression_type(node)=="int":
                return self._alias_names(node.left)
            if isinstance(node,ast.Subscript):
                return self._alias_names(node.value)
            if isinstance(node,ast.BinOp):
                return self._alias_names(node.left)+self._alias_names(node.right)
            if isinstance(node,ast.IfExp):
                return self._alias_names(node.body)+self._alias_names(node.orelse)
            if isinstance(node,ast.Call):
                return [name for arg in node.args for name in self._alias_names(arg)]
        return []

    def descriptor(self, node):
        constant=self.layout.constant(self.fn.name,node)
        if constant is not None:
            return "constant",constant
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=="str":
            if len(node.args)==1 and not node.keywords:
                kind=self.expression_type(node.args[0])
                if kind=="int": return "format_int",node.args[0]
                if kind=="str": return "string_identity",node.args[0]
            return "unknown",None
        if not self.origins(node):
            return "value", None
        if isinstance(node, ast.BinOp) and isinstance(node.op,ast.Mod) and self.expression_type(node)=="int":
            return "int_mod",node
        if isinstance(node, ast.Name):
            return "name", node.id
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            if any(self.types.get(name) in {"bool", "list[bool]"}
                   for name in self.arguments if self.arguments[name] in self.origins(node)):
                return "unknown", None
            return self.descriptor(node.operand)
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id in self.arguments and not isinstance(node.slice, ast.Slice)
                and self.types.get(node.value.id, "").startswith("list[")):
            return "item", node
        if isinstance(node,ast.Subscript) and isinstance(node.value,ast.Name) and self.types.get(node.value.id)=="str" and isinstance(node.slice,ast.Slice):
            return "slice",node
        if isinstance(node,ast.BinOp) and isinstance(node.op,ast.Add):
            if self.expression_type(node)=="str":
                return "concat",node
        if isinstance(node,(ast.List,ast.ListComp)) and self.fn.returns is not None and ast.unparse(self.fn.returns).startswith("list["):
            return "container",node
        if isinstance(node,ast.IfExp):
            return "ifexp",node
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=="round" and len(node.args)==1 and not node.keywords and self.expression_type(node.args[0])=="int":
            return self.descriptor(node.args[0])
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in self.summaries:
            return "helper",node
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and not node.keywords
        ):
            if (
                isinstance(node.func.value, ast.Name)
                and node.func.value.id == "math"
                and node.func.attr == "trunc"
                and len(node.args) == 1
                and self.expression_type(node.args[0]) == "int"
            ):
                return self.descriptor(node.args[0])
            if (
                node.func.attr in ("ljust", "rjust", "center")
                and 1 <= len(node.args) <= 2
                and self.expression_type(node.func.value) == "str"
            ):
                return "str_pad", node
        if all(token in self.layout.canonical_tokens for token in self.origins(node)):
            return "value", None
        return "unknown", None

    def _container_aliases_safe(self):
        parents={}
        for parent in fast_walk(self.fn):
            for child in fast_iter_children(parent): parents[child]=parent
        groups={}
        def root(name):
            while groups.get(name,name)!=name: name=groups[name]
            return name
        for node in self.assignments:
            aliases=[]
            if isinstance(node, ast.AugAssign):
                if isinstance(node.op, ast.Add) and isinstance(node.value, ast.Name) and self.expression_type(node.value) == "str":
                    aliases = [node.value.id]
            else:
                if isinstance(node.value,ast.Name): aliases=[node.value.id]
                if isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name):
                    if node.value.func.id in {"int","float","str","abs","min","max"} or any(v>=0 for v in self.summaries.get(node.value.func.id,())):
                        aliases=[arg.id for arg in node.value.args if isinstance(arg,ast.Name)]
                if isinstance(node.value,ast.BinOp) and isinstance(node.value.op,ast.Mod) and isinstance(node.value.left,ast.Name):
                    aliases=[node.value.left.id]
            for alias in aliases:
                for name in _targets(node): groups[root(name)]=root(alias)
        def escaped(value):
            if isinstance(value,ast.Subscript): return [None]
            if isinstance(value,ast.Name): return [value.id]
            if isinstance(value,ast.UnaryOp) and isinstance(value.op,ast.UAdd): return escaped(value.operand)
            if isinstance(value,ast.BinOp) and isinstance(value.op,ast.Mod): return escaped(value.left)
            if isinstance(value,ast.Call) and isinstance(value.func,ast.Name):
                if value.func.id in {"int","float","str","abs","min","max"} or any(v>=0 for v in self.summaries.get(value.func.id,())):
                    return [name for arg in value.args for name in escaped(arg)]
            return []
        uses=[]
        for node in fast_walk(self.fn):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=="append" and node.args:
                if isinstance(node.args[0],ast.Subscript):
                    return False
                uses.extend((node,name) for name in escaped(node.args[0]))
            if isinstance(node,ast.List):
                for value in node.elts:
                    if isinstance(value,ast.Subscript):
                        return False
                    uses.extend((value,name) for name in escaped(value))
        def lineage(node):
            result=[]
            while node in parents:
                node=parents[node]; result.append(node)
            return result
        def terminal(node,loop):
            # Only a guaranteed break in this exact statement block qualifies.
            stmt=node
            while stmt in parents and not isinstance(stmt,ast.stmt): stmt=parents[stmt]
            parent=parents.get(stmt)
            for field in ("body","orelse"):
                block=getattr(parent,field,())
                if stmt in block:
                    if any(isinstance(n,ast.Break) for n in block[block.index(stmt)+1:]):
                        nearest=next((n for n in lineage(stmt) if isinstance(n,(ast.For,ast.While))),None)
                        return nearest is loop
            return False
        def exclusive(a,b):
            for loop in (x for x in lineage(a) if isinstance(x,(ast.For,ast.While)) and x in lineage(b)):
                for first,last in ((a,b),(b,a)):
                    if not terminal(first,loop): continue
                    branch=first
                    while parents.get(branch) is not loop and branch in parents: branch=parents[branch]
                    other=last
                    while parents.get(other) is not loop and other in parents: other=parents[other]
                    if branch is not other and branch in loop.body and other in loop.body and loop.body.index(branch)<loop.body.index(other):
                        return True
            return False
        def fresh(value,seen=()):
            if isinstance(value,ast.Constant):
                token=self.layout.constant(self.fn.name,value)
                return token is not None and -(token+2) in self.layout.canonical_tokens
            if isinstance(value,ast.BinOp):
                return self.expression_type(value) in ("int","float") and not isinstance(value.op,ast.Mod)
            if isinstance(value,ast.UnaryOp) and not isinstance(value.op,ast.UAdd):
                return self.expression_type(value) in ("int","float")
            if isinstance(value,ast.Call) and isinstance(value.func,ast.Name):
                if value.func.id in {"len","ord","bool"}:
                    return True
                if value.func.id == "int" and value.args and self.expression_type(value.args[0]) in ("str", "float"):
                    return True
                if value.func.id == "float" and value.args and self.expression_type(value.args[0]) in ("str", "int"):
                    return True
            if isinstance(value,ast.Name) and value.id not in seen:
                values=[n for n in self.assignments if value.id in _targets(n)]
                return bool(values) and all(
                    (isinstance(n,ast.AugAssign) and not isinstance(n.op,ast.Mod) and self.types.get(value.id) in ("int","float"))
                    or (not isinstance(n,ast.AugAssign) and fresh(n.value,(*seen,value.id))) for n in values)
            return False
        for i,(node,name) in enumerate(uses):
            if name is None: return False
            for other,alias in uses[:i]:
                if root(name)==root(alias) and not exclusive(node,other): return False
            for loop in (n for n in lineage(node) if isinstance(n,(ast.For,ast.While))):
                if terminal(node,loop): continue
                if isinstance(loop,ast.For) and isinstance(loop.target,ast.Name) and loop.target.id==name:
                    continue
                loop_assigns=[n for n in fast_walk(loop) if isinstance(n,(ast.Assign,ast.AnnAssign,ast.AugAssign)) and name in _targets(n) and
                    ((isinstance(n,ast.AugAssign) and not isinstance(n.op,ast.Mod) and self.types.get(name) in ("int","float")) or
                     (not isinstance(n,ast.AugAssign) and fresh(n.value,(name,))))]
                if not fresh(ast.Name(id=name,ctx=ast.Load())):
                    return False
                if not loop_assigns:
                    return False
                has_continue = any(isinstance(n,ast.Continue) for n in fast_walk(loop))
                body_assigns = [a for a in loop_assigns if a in loop.body]
                if has_continue or not body_assigns:
                    assigns_set = set(loop_assigns)
                    cur = node
                    while not isinstance(cur, ast.stmt) and cur in parents:
                        cur = parents[cur]
                    safe_before = False
                    while cur in parents:
                        par = parents[cur]
                        for seq_attr in ("body", "orelse"):
                            seq = getattr(par, seq_attr, None)
                            if isinstance(seq, list) and cur in seq:
                                idx = seq.index(cur)
                                if any(prev in assigns_set and not any(isinstance(sub, ast.Continue) for sub in fast_walk(prev)) for prev in seq[:idx]):
                                    safe_before = True
                                break
                        if safe_before or par is loop or not isinstance(par, ast.If):
                            break
                        cur = par
                    if not safe_before:
                        return False
        return True

    def _restriction(self):
        if self.fn.returns is None:
            return "return annotation is required"
        bound=set(self.arguments)|self.assigned
        for call in fast_walk(self.fn):
            if isinstance(call,ast.Call) and isinstance(call.func,ast.Name) and call.func.id=="print":
                return "Python stream effects require Python execution"
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "math"):
                if not native_math_call(call):
                    return "unqualified math operation or signature requires Python"
                if call.func.attr in ("isqrt", "factorial", "gcd", "lcm", "comb", "perm"):
                    if any(self.expression_type(a) not in ("int", "bool") for a in call.args):
                        return "unqualified math operation or signature requires Python"
                elif call.func.attr == "prod":
                    for kw in call.keywords:
                        if self.expression_type(kw.value) not in ("int", "float", "bool"):
                            return "unqualified math operation or signature requires Python"
            if (isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute)
                    and call.func.attr in {"startswith","endswith"}
                    and (len(call.args)>1 or call.keywords)):
                return "bounded or keyword string-prefix comparisons require Python"
            if isinstance(call,ast.Call) and isinstance(call.func,ast.Name) and call.func.id in INTRINSICS and (call.func.id in bound or call.func.id in self.layout.function_nodes):
                return "shadowed Python intrinsic requires Python"
            if isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr in {"write","clear"} and self.expression_type(call.func.value)=="str":
                return "Python strings do not support native builder methods"
        if self.fn.args.posonlyargs or self.fn.args.kwonlyargs or self.fn.args.vararg or self.fn.args.kwarg:
            return "return provenance for this signature is unproven"
        if self.slice_list_str is not None:
            return None
        if self.dedup_list_spec is not None or self.dict_ret_spec is not None or self.multi_red_spec is not None or self.topk_spec is not None or self.pair_tuple_spec is not None:
            return None
        if ast.unparse(self.fn.returns).startswith(("dict[", "Dict[", "typing.Dict[")):
            return "dict returns require Python execution"
        if any(ast.unparse(a.annotation).startswith(("dict[", "Dict[", "typing.Dict[")) and not _is_ro_pyds_param_ann(a.annotation) for a in self.fn.args.args if a.annotation):
            return "dict arguments require Python execution"
        if ast.unparse(self.fn.returns).startswith(("set[", "Set[", "typing.Set[")):
            return "set returns require Python execution"
        if any(ast.unparse(a.annotation).startswith(("set[", "Set[", "typing.Set[")) and not _is_ro_pyds_param_ann(a.annotation) for a in self.fn.args.args if a.annotation):
            return "set arguments require Python execution"
        if ast.unparse(self.fn.returns).startswith("list["):
            canonical = self.layout.canonical_tokens
            if any(token not in canonical for token in self.returned):
                return "container return may retain Python objects"
            if not self._container_aliases_safe():
                return "container element sharing is unproven"
        first_prov_err = None
        unknown_exprs = []
        for node in self.returns:
            if self.descriptor(node)[0] == "unknown":
                if first_prov_err is None:
                    first_prov_err = "return expression has unproven object provenance"
                unknown_exprs.append(node)
        for node in self.assignments:
            pairs = _unpack_pairs(node)
            if pairs is not None:
                for tname, rhs_elt in pairs:
                    if tname in self.needed:
                        if self.descriptor(rhs_elt)[0] == "unknown":
                            if first_prov_err is None:
                                first_prov_err = "local alias has unproven object provenance"
                            unknown_exprs.append(rhs_elt)
                        if isinstance(rhs_elt, ast.Name) and self.types.get(tname) and self.types.get(rhs_elt.id) and self.types[tname] != self.types[rhs_elt.id]:
                            return "alias annotation changes the native representation"
            elif set(_targets(node)) & self.needed:
                if isinstance(node, ast.AnnAssign) and node.value is None:
                    return "annotation-only alias binding is unproven"
                if (not isinstance(node,ast.AugAssign) or self.types.get(_targets(node)[0])=="str") and self.descriptor(node.value)[0] == "unknown":
                    if first_prov_err is None:
                        first_prov_err = "local alias has unproven object provenance"
                    unknown_exprs.append(node.value)
                if isinstance(node.value, ast.Name):
                    target = _targets(node)[0]
                    if (self.types.get(target) and self.types.get(node.value.id)
                            and self.types[target] != self.types[node.value.id]):
                        return "alias annotation changes the native representation"
        loop_target_names = set()
        for node in fast_walk(self.fn):
            if isinstance(node, ast.For):
                for tname in _extract_target_names(node.target):
                    if tname in self.needed:
                        loop_target_names.add(tname)
        if loop_target_names and first_prov_err is None:
            first_prov_err = "loop target return provenance is unproven"
        if first_prov_err is not None:
            ret_t = ast.unparse(self.fn.returns)
            buf_ids = {
                self.arguments[name]
                for name in self.arguments
                if self.types.get(name) in ("list[int]", "list[float]")
            }
            if ret_t in ("int", "float", "bool") and buf_ids:
                allowed = self.layout.canonical_tokens | buf_ids
                req = set()
                ok = True
                for ex in unknown_exprs:
                    origs = self.origins(ex)
                    if not (origs <= allowed):
                        ok = False
                        break
                    req |= (origs & buf_ids)
                if ok:
                    for tn in loop_target_names:
                        origs = self.sources.get(tn, set())
                        if not (origs <= allowed):
                            ok = False
                            break
                        req |= (origs & buf_ids)
                if ok and req:
                    self.ptr_buffer_only = True
                    self.ptr_buf_req_ids = req
            return first_prov_err
        return None

    def temporary(self):
        self.counter += 1
        return f"{self.prefix}_index_{self.counter}"

    def reference(self, name):
        if name in self.tags:
            return self.tags[name], self.slots[name]
        if name in self.arguments:
            return str(self.arguments[name]), "-1"
        return "-1", "-1"


def analyze(functions,layout):
    summaries = {fn.name: set() for fn in functions}
    while True:
        plans = {fn.name: ReturnOrigin(fn, summaries,layout) for fn in functions}
        updated = {name: plan.returned for name, plan in plans.items()}
        if updated == summaries:
            return plans
        summaries = updated
