"""Private, verified Python owners for native return metadata. Never executes source."""
import ast
import builtins
import math
import dis
import hashlib
import json
import struct
import sys
import types
import platform
import sysconfig

PROFILE = "cpython-3.12.16-pylong30-linux-x86_64-gil"

ERROR = "HOTLOOP_PYTHON_SEMANTICS: return owner cannot be proven"
INTRINSICS={name:getattr(builtins,name) for name in ("len","range","enumerate","zip","reversed","ord","chr","abs","min","max","sum","any","all","int","float","str","bool")}
MATH={name:value for name,value in vars(math).items() if not name.startswith("_")}

# A snapshot taken after application monkeypatching is not proof of a stdlib
# operation. Qualify only referenced bindings, without executing the callable.
_LITERAL_TYPES = {"int": (0).__class__, "float": (0.0).__class__,
                  "str": "".__class__, "bool": True.__class__}
_MATH_CONSTANT_BITS = {
    "pi": "400921fb54442d18", "e": "4005bf0a8b145769",
    "tau": "401921fb54442d18", "inf": "7ff0000000000000",
    "nan": "7ff8000000000000",
}

def _canonical_intrinsic(name, value):
    if name in _LITERAL_TYPES:
        return value is _LITERAL_TYPES[name]
    if name in ("range", "enumerate", "zip", "reversed"):
        # Exact CPython profile: heap-type flag is Py_TPFLAGS_HEAPTYPE (1 << 9).
        # Python classes can spoof module/name; static builtin types cannot.
        return (type(value) is type and value.__module__ == "builtins"
                and value.__name__ == name and not value.__flags__ & (1 << 9))
    return (type(value) is types.BuiltinFunctionType and value.__self__ is builtins
            and value.__module__ == "builtins" and value.__name__ == name)

def _canonical_math(name, value):
    if type(value) is types.BuiltinFunctionType:
        return (value.__self__ is math and value.__module__ == "math"
                and value.__name__ == name)
    return (type(value) is _LITERAL_TYPES["float"]
            and struct.pack(">d", value).hex() == _MATH_CONSTANT_BITS.get(name))

def _value(value):
    if isinstance(value, types.CodeType):
        return _code(value)
    if type(value) is float:
        return ["float", struct.pack(">d", value).hex()]
    if type(value) is complex:
        return ["complex", _value(value.real), _value(value.imag)]
    if type(value) in (tuple, frozenset):
        items = [_value(x) for x in value]
        if type(value) is frozenset:
            items.sort(key=repr)
        return [type(value).__name__, items]
    if type(value) is bytes:
        return ["bytes", value.hex()]
    if value is None or type(value) in (str,int,bool):
        return [type(value).__name__,value]
    if value is Ellipsis:
        return ["ellipsis"]
    raise ValueError(ERROR)

def _code(code):
    return [code.co_code.hex(), code.co_exceptiontable.hex(), code.co_linetable.hex(),
            code.co_firstlineno, code.co_flags, code.co_argcount, code.co_posonlyargcount,
            code.co_kwonlyargcount, code.co_names, code.co_varnames, code.co_freevars,
            code.co_cellvars, [_value(x) for x in code.co_consts]]

def fingerprint(code):
    return hashlib.sha256(json.dumps(_code(code),ensure_ascii=True,separators=(",",":")).encode()).hexdigest()

def span(node):
    return (node.lineno, node.end_lineno, node.col_offset, node.end_col_offset)

class Layout:
    def __init__(self, source, functions):
        module = compile(source, "<hotloop-source>", "exec", dont_inherit=True)
        self.function_nodes={fn.name:fn for fn in functions}
        self.constants = []
        self.maps = {}
        self.codes = {}
        self.canonical_tokens = set()
        self.canonical = []
        self.calls = {}
        self.builtins = {}
        self.math = {}
        for fn in functions:
            first = min([fn.lineno, *(n.lineno for n in fn.decorator_list)])
            found = [c for c in module.co_consts if isinstance(c,types.CodeType)
                     and c.co_name==fn.name and c.co_firstlineno==first]
            if len(found)!=1:
                raise ValueError("ambiguous function code mapping")
            code = found[0]
            self.codes[fn.name] = fingerprint(code)
            mapping = {}
            tuple_spans = {}
            for ins in dis.get_instructions(code):
                if ins.opname not in {"LOAD_CONST","RETURN_CONST"}:
                    continue
                p = ins.positions
                key = (p.lineno,p.end_lineno,p.col_offset,p.end_col_offset)
                if type(ins.argval) is tuple:
                    prev_t = tuple_spans.get(key)
                    if prev_t is not None and (prev_t == -1 or prev_t[0] != ins.arg):
                        tuple_spans[key] = -1
                    elif prev_t is None:
                        tuple_spans[key] = (ins.arg, ins.argval)
                    continue
                if type(ins.argval) not in (float,int,str,bool):
                    continue
                # Multiple instructions at one source span must agree on slot.
                previous = mapping.get(key)
                if previous is not None and self.constants[previous][1]!=ins.arg:
                    mapping[key] = -1
                    continue
                if previous is None:
                    mapping[key] = len(self.constants)
                    self.constants.append([fn.name,ins.arg])
                    if type(ins.argval) is bool or (type(ins.argval) is int and -5<=ins.argval<=256):
                        self.canonical_tokens.add(-(mapping[key]+2))
                        self.canonical.append(mapping[key])
            # Also map scalar elements of CPython constant-folded tuple literals/subtrees
            if tuple_spans:
                def _map_tuple_elems(ast_node, runtime_val, root_idx, path):
                    if isinstance(ast_node, ast.Tuple) and type(runtime_val) is tuple and len(ast_node.elts) == len(runtime_val):
                        for elt_i, (sub_ast, sub_val) in enumerate(zip(ast_node.elts, runtime_val)):
                            _map_tuple_elems(sub_ast, sub_val, root_idx, (*path, elt_i))
                    elif path and isinstance(ast_node, ast.expr) and type(runtime_val) in (float, int, str, bool):
                        ek = span(ast_node)
                        prev = mapping.get(ek)
                        path_spec = [root_idx, *path]
                        if prev is not None:
                            if prev >= 0 and self.constants[prev][1] != path_spec:
                                mapping[ek] = -1
                            return
                        slot = len(self.constants)
                        mapping[ek] = slot
                        self.constants.append([fn.name, path_spec])
                        if type(runtime_val) is bool or (type(runtime_val) is int and -5 <= runtime_val <= 256):
                            self.canonical_tokens.add(-(slot + 2))
                            self.canonical.append(slot)
                for node in ast.walk(fn):
                    if isinstance(node, ast.Tuple):
                        ts = tuple_spans.get(span(node))
                        if ts and ts != -1:
                            _map_tuple_elems(node, ts[1], ts[0], ())
            self.maps[fn.name] = mapping
            self.builtins[fn.name]=sorted({n.func.id for n in ast.walk(fn) if isinstance(n,ast.Call)
                and isinstance(n.func,ast.Name) and n.func.id in INTRINSICS})
            self.math[fn.name]=sorted({n.attr for n in ast.walk(fn) if isinstance(n,ast.Attribute)
                and isinstance(n.value,ast.Name) and n.value.id=="math"})
            self.calls[fn.name] = sorted({n.func.id for n in ast.walk(fn)
                if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)
                and any(other.name==n.func.id for other in functions)})
    def constant(self, owner, node):
        if not isinstance(node,ast.expr):
            return None
        index = self.maps[owner].get(span(node))
        return index if index is not None and index>=0 else None
    def spec(self):
        return dict(version=1,profile=PROFILE, codes=self.codes,calls=self.calls,constants=self.constants,canonical=self.canonical,builtins=self.builtins,math=self.math)

def _unwrap(fn):
    if type(fn) is not types.FunctionType:
        raise ValueError(ERROR)
    if type(fn.__dict__) is not dict:
        raise ValueError(ERROR)
    original = fn.__dict__.get("_original",fn)
    if original is not fn:
        # A decorated helper has observable policy (including strict-mode
        # exceptions) beyond its underlying code. Native inlining cannot prove
        # that policy, so refuse the parent before any native body executes.
        raise ValueError(ERROR)
    if type(original) is not types.FunctionType:
        raise ValueError(ERROR)
    return original

_MATH_MOD = math
_MATH_DICT = math.__dict__
_FUNC_TYPE = types.FunctionType


class Entry:
    """All owner proof precedes the native body, including private direct calls."""
    __slots__ = (
        "fn", "raw", "spec", "code", "defaults", "kwdefaults", "closure",
        "context", "guards", "builtin_guards", "math_guards",
        "owners", "_pool", "_pool_len", "_has_ndarray_type", "_types_tuple",
        "_bg_fast", "_mg_fast", "fast_capsule", "allow_writable_strided",
    )

    def __init__(self, fn, raw, spec):
        self.fn,self.raw,self.spec = fn,raw,spec
        self.code,self.defaults,self.kwdefaults = fn.__code__,fn.__defaults__,fn.__kwdefaults__
        self.closure = fn.__closure__
        self.context = None
        self.guards = ()
        self.builtin_guards=()
        self.math_guards=()
        self.owners = None
        self._pool = ()
        self._pool_len = 0
        self._has_ndarray_type = False
        self._types_tuple = ()
        self._bg_fast = ()
        self._mg_fast = ()
        self.fast_capsule = None
        ws_list = spec.get("writable_strided", ()) if isinstance(spec, dict) else ()
        self.allow_writable_strided = fn.__name__ in ws_list
    def root_valid(self):
        fn=self.fn
        return (fn.__code__ is self.code and fn.__defaults__ is self.defaults
                and fn.__kwdefaults__ is self.kwdefaults and fn.__closure__ is self.closure)
    def _prepare(self):
        if not self.root_valid():
            raise ValueError(ERROR)
        code=self.fn.__code__
        if code.co_posonlyargcount or code.co_kwonlyargcount or code.co_flags & 12:
            raise ValueError(ERROR)
        spec=self.spec
        if (spec.get("version")!=1 or spec.get("profile")!=PROFILE
            or sys.implementation.name!="cpython" or sys.version_info[:3]!=(3,12,16)
            or sys.int_info.bits_per_digit!=30
            or sys.platform!="linux" or platform.machine()!="x86_64"
            or sys.byteorder!="little" or struct.calcsize("P")!=8
            or bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
            or not getattr(sys,"_is_gil_enabled",lambda:True)()):
            raise ValueError(ERROR)
        owners={}
        guards=[]
        def visit(name, actual):
            if type(actual.__globals__) is not dict or type(actual.__builtins__) is not dict:
                raise ValueError(ERROR)
            if name in owners:
                if owners[name] is not actual:
                    raise ValueError(ERROR)
                return
            if fingerprint(actual.__code__)!=spec["codes"].get(name):
                raise ValueError(ERROR)
            owners[name]=actual
            for callee in spec["calls"].get(name,()):
                bound=actual.__globals__.get(callee)
                inner=_unwrap(bound)
                guards.append((actual.__globals__,callee,bound,inner,bound.__code__,
                               inner.__code__,inner.__defaults__,inner.__kwdefaults__))
                visit(callee,inner)
        visit(self.fn.__name__,self.fn)
        pool=[]
        for name,index in spec["constants"]:
            owner=owners.get(name)
            if owner is None:
                pool.append(None)
            elif isinstance(index, list):
                cval = owner.__code__.co_consts[index[0]]
                for sub_i in index[1:]:
                    cval = cval[sub_i]
                pool.append(cval)
            else:
                pool.append(owner.__code__.co_consts[index])
        # Concrete CPython/SDK ABI qualification, not an interning assumption.
        for index in spec.get("canonical",()):
            owner=spec["constants"][index][0]
            if owner not in owners:
                continue
            value=pool[index]
            if type(value) is bool:
                if value is not bool(int(value)):
                    raise ValueError(ERROR)
            elif type(value) is not int or value is not int(str(value)):
                raise ValueError(ERROR)
        builtin_guards={}
        math_guards={}
        for name,actual in owners.items():
            namespace=actual.__globals__
            for item in spec.get("builtins",{}).get(name,()):
                if item not in INTRINSICS or not _canonical_intrinsic(item, INTRINSICS[item]):
                    raise ValueError(ERROR)
                builtin_guards[(id(namespace),id(actual.__builtins__),item)]=(namespace,actual.__builtins__,item,INTRINSICS[item])
            for item in spec.get("math",{}).get(name,()):
                if item not in MATH or not _canonical_math(item, MATH[item]):
                    raise ValueError(ERROR)
                math_guards[(id(namespace),item)]=(namespace,item,MATH[item])
        self.builtin_guards=tuple(builtin_guards.values())
        self.math_guards=tuple(math_guards.values())
        self._bg_fast = tuple(
            (ns, src.get, nm, exp) for ns, src, nm, exp in self.builtin_guards
        )
        self._mg_fast = self.math_guards
        # Keep actual owners/code and constants alive; never retain just object ids.
        import array as _array_mod
        self.owners=owners
        self.guards=tuple(guards)
        self._pool=tuple(pool)
        self._pool_len=len(pool)
        _np_mod = sys.modules.get("numpy")
        _nd_type = getattr(_np_mod, "ndarray", None) if _np_mod is not None else None
        self._has_ndarray_type = _nd_type is not None
        self._types_tuple = (
            int, float, bool, str, list,
            _array_mod.array, memoryview, _nd_type, True,
        )
        self.context = self._pool + (self._types_tuple,)

    def _call_tuple(self, args):
        fn = self.fn
        if (fn.__code__ is not self.code or fn.__defaults__ is not self.defaults
                or fn.__kwdefaults__ is not self.kwdefaults):
            raise ValueError(ERROR)
        ctx = self.context
        if ctx is None:
            self._prepare()
            ctx = self.context
        elif not self._has_ndarray_type:
            _np_mod = sys.modules.get("numpy")
            if _np_mod is not None:
                _nd_type = getattr(_np_mod, "ndarray", None)
                if _nd_type is not None:
                    self._has_ndarray_type = True
                    self._types_tuple = (*self._types_tuple[:7], _nd_type, True)
                    ctx = self._pool + (self._types_tuple,)
                    self.context = ctx
        guards = self.guards
        if guards:
            fn_type = _FUNC_TYPE
            for namespace,name,bound,inner,bcode,code,defaults,kwdefaults in guards:
                if namespace.get(name) is not bound:
                    raise ValueError(ERROR)
                if type(bound) is not fn_type or type(bound.__dict__) is not dict or bound.__dict__.get("_original", bound) is not inner:
                    raise ValueError(ERROR)
                if (bound.__code__ is not bcode or inner.__code__ is not code
                    or inner.__defaults__ is not defaults or inner.__kwdefaults__ is not kwdefaults):
                    raise ValueError(ERROR)
        bg_fast = self._bg_fast
        if bg_fast:
            for ns, src_get, nm, exp in bg_fast:
                if (ns[nm] if nm in ns else src_get(nm)) is not exp:
                    raise ValueError(ERROR)
        mg_fast = self._mg_fast
        if mg_fast:
            m_mod = _MATH_MOD
            m_dict = _MATH_DICT
            for ns, nm, exp in mg_fast:
                if ns.get("math") is not m_mod or m_dict.get(nm) is not exp:
                    raise ValueError(ERROR)
        raw = self.raw
        n = len(args)
        if n == 1:
            return raw(ctx, args[0])
        if n == 2:
            return raw(ctx, args[0], args[1])
        if n == 3:
            return raw(ctx, args[0], args[1], args[2])
        if n == 4:
            return raw(ctx, args[0], args[1], args[2], args[3])
        if n == 9:
            return raw(ctx, args[0], args[1], args[2], args[3], args[4], args[5], args[6], args[7], args[8])
        return raw(ctx, *args)

    def __call__(self,*args):
        return self._call_tuple(args)

def bind(fn,raw,module):
    """Called only after existing artifact/ABI/inode verification and loading."""
    spec=json.loads(module._hotloop_provenance_v1())
    entry = Entry(fn,raw,spec)
    caps_fn = getattr(module, "_hotloop_capsules_v1", None)
    if caps_fn is not None:
        try:
            entry.fast_capsule = caps_fn().get(fn.__name__)
        except Exception:
            entry.fast_capsule = None
    return entry


def fresh_string(value):
    # CPython's extended slice / integer formatting allocate even one-character
    # strings. SDK UTF-8 boxing may instead return a cached Latin-1 character.
    # A two-item join forces the equivalent allocation; empty remains canonical.
    if type(value) is not str:
        raise ValueError(ERROR)
    return "".join((value,""))
