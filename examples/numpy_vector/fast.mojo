from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.collections import List
from std.ffi import external_call
from std.memory import Pointer, UnsafePointer
from std.os import abort

# Checked Arithmetic and Error Signaling Helpers (Mojo 1.2.0)
@no_inline
def _raise_int_err(msg: StringLiteral) raises -> Int:
    raise Error(msg)

@no_inline
def _raise_math_err(msg: StringLiteral) raises -> Float64:
    raise Error(msg)

@no_inline
def _capi_set_err_out(e: Error, err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin]) -> PyObjectPtr:
    var _err_s = String(e)
    err_out[] = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](_err_s.as_bytes().unsafe_ptr(), _err_s.byte_length())
    return PyObjectPtr()

@always_inline
def _checked_add(a: Int, b: Int) raises -> Int:
    if (a ^ b) < 0:
        return a + b
    if a >= 0:
        if a <= 4611686018427387903 and b <= 4611686018427387903:
            return a + b
        if a > 9223372036854775807 - b:
            return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer addition overflow")
        return a + b
    if a >= -4611686018427387904 and b >= -4611686018427387904:
        return a + b
    if a < -9223372036854775808 - b:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer addition underflow")
    return a + b

@always_inline
def _checked_add(a: Float64, b: Float64) -> Float64:
    return a + b

@always_inline
def _checked_add(a: Float64, b: Int) -> Float64:
    return a + Float64(b)

@always_inline
def _checked_add(a: Int, b: Float64) -> Float64:
    return Float64(a) + b

@always_inline
def _checked_sub(a: Int, b: Int) raises -> Int:
    if (a >= 0 and b >= 0) or (a < 0 and b > -9223372036854775808 and b <= 0):
        return a - b
    if b > 0 and a < -9223372036854775808 + b:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer subtraction underflow")
    if b < 0 and a > 9223372036854775807 + b:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer subtraction overflow")
    return a - b

@always_inline
def _checked_sub(a: Float64, b: Float64) -> Float64:
    return a - b

@always_inline
def _checked_sub(a: Float64, b: Int) -> Float64:
    return a - Float64(b)

@always_inline
def _checked_sub(a: Int, b: Float64) -> Float64:
    return Float64(a) - b

@always_inline
def _checked_mul(a: Int, b: Int) raises -> Int:
    # A product of two signed 64-bit operands always fits in signed Int128.
    # Narrow and sign-extend to check whether the result still fits in Int.
    var wide = Int128(a) * Int128(b)
    var result = Int(wide)
    if wide != Int128(result):
        if wide < Int128(0):
            return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer multiplication underflow")
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer multiplication overflow")
    return result

@always_inline
def _checked_mul(a: Float64, b: Float64) -> Float64:
    return a * b

@always_inline
def _checked_mul(a: Float64, b: Int) -> Float64:
    return a * Float64(b)

@always_inline
def _checked_mul(a: Int, b: Float64) -> Float64:
    return Float64(a) * b

@always_inline
def _checked_list_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: list index out of range")

@always_inline
def _checked_add(a: String, b: String) -> String:
    var res = String()
    res.reserve_bytes(a.byte_length() + b.byte_length())
    res.write(a)
    res.write(b)
    return res^

@always_inline
def _checked_add(a: String, b: Codepoint) -> String:
    var res = String()
    res.reserve_bytes(a.byte_length() + 4)
    res.write(a)
    res.write(b)
    return res^

@always_inline
def _len(s: String) -> Int:
    var raw = s.as_bytes()
    for k in range(len(raw)):
        if raw[k] >= 128:
            return len(s.codepoints())
    return len(raw)

@always_inline
def _len(l: List[Int]) -> Int:
    return len(l)

@always_inline
def _len(l: List[Float64]) -> Int:
    return len(l)

@always_inline
def _len(l: List[Bool]) -> Int:
    return len(l)

@always_inline
def _len(l: List[String]) -> Int:
    return len(l)

@always_inline
def _raw_ob_type_addr(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=1]

@always_inline
def _raw_list_size(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=2]

@always_inline
def _raw_list_items(raw_ptr: PyObjectPtr) -> UnsafePointer[PyObjectPtr, ImmutAnyOrigin]:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UnsafePointer[PyObjectPtr, ImmutAnyOrigin], ImmutAnyOrigin]]()[]
    return p[unsafe_offset=3]

@always_inline
def _py_obj_addr(obj: PythonObject) -> Int:
    return Pointer(to=obj).unsafe_bitcast[Int]()[]

struct _HotloopTypes(Copyable, Movable):
    var valid: Bool
    var int_tp: Int
    var float_tp: Int
    var bool_tp: Int
    var str_tp: Int
    var list_tp: Int
    var array_tp: Int
    var mv_tp: Int
    var ndarray_tp: Int
    var true_ptr: Int

    def __init__(out self):
        self.valid = False
        self.int_tp = 0
        self.float_tp = 0
        self.bool_tp = 0
        self.str_tp = 0
        self.list_tp = 0
        self.array_tp = 0
        self.mv_tp = 0
        self.ndarray_tp = 0
        self.true_ptr = 0

@always_inline
def _extract_hotloop_types(ctx: PythonObject, meta_idx: Int) -> _HotloopTypes:
    var res = _HotloopTypes()
    var ctx_len = external_call["PyTuple_Size", Int](ctx._obj_ptr)
    if ctx_len <= meta_idx:
        return res^
    var tbl = external_call["PyTuple_GetItem", Int](ctx._obj_ptr, meta_idx)
    if tbl == 0:
        return res^
    res.valid = True
    res.int_tp = external_call["PyTuple_GetItem", Int](tbl, 0)
    res.float_tp = external_call["PyTuple_GetItem", Int](tbl, 1)
    res.bool_tp = external_call["PyTuple_GetItem", Int](tbl, 2)
    res.str_tp = external_call["PyTuple_GetItem", Int](tbl, 3)
    res.list_tp = external_call["PyTuple_GetItem", Int](tbl, 4)
    res.array_tp = external_call["PyTuple_GetItem", Int](tbl, 5)
    res.mv_tp = external_call["PyTuple_GetItem", Int](tbl, 6)
    var nd_raw = external_call["PyTuple_GetItem", Int](tbl, 7)
    res.true_ptr = external_call["PyTuple_GetItem", Int](tbl, 8)
    var none_ptr = _py_obj_addr(PythonObject(None))
    res.ndarray_tp = 0 if nd_raw == none_ptr else nd_raw
    return res^

@always_inline
def _capi_check_float_ptr(p: PyObjectPtr, float_tp: Int) raises -> Float64:
    if _raw_ob_type_addr(p) != float_tp:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return Pointer(to=p).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]

@always_inline
def _capi_check_float(arg: PythonObject, float_tp: Int) raises -> Float64:
    return _capi_check_float_ptr(arg._obj_ptr, float_tp)

@always_inline
def _capi_unbox_float_list_ptr(p: PyObjectPtr, list_tp: Int, float_tp: Int) raises -> List[Float64]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    var items = _raw_list_items(p)
    var out = List[Float64](capacity=n)
    for i in range(n):
        var item = items[unsafe_offset=i]
        if _raw_ob_type_addr(item) != float_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        out.append(external_call["PyFloat_AsDouble", Float64](item))
    return out^

@always_inline
def _capi_unbox_float_list(arg: PythonObject, list_tp: Int, float_tp: Int) raises -> List[Float64]:
    return _capi_unbox_float_list_ptr(arg._obj_ptr, list_tp, float_tp)

@always_inline
def _capi_make_capsule(ptr: UnsafePointer[NoneType, MutAnyOrigin]) raises -> PythonObject:
    var cap = external_call["PyCapsule_New", PyObjectPtr](ptr, Int(0), Int(0))
    if not cap:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    return PythonObject(from_owned=cap)

# --- hotloop module body ---
# Python-only entries: 
@export
def PyInit_fast() abi("C") -> PythonObject:
    try:
        var m = PythonModuleBuilder("fast")
        m.def_function[_pywrap_exponential_decay_filter]("exponential_decay_filter")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_exponential_decay_filter(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 5)
    if _htp.valid:
        var signal = _capi_unbox_float_list(arg0, _htp.list_tp, _htp.float_tp)
        var decay = _capi_check_float(arg1, _htp.float_tp)
        var _hotloop_origin_result = _native_return_origin_exponential_decay_filter(signal, decay)
        if _hotloop_origin_result[1] == -2:
            return _hotloop_origin_context[_hotloop_origin_result[2]]
        if _hotloop_origin_result[1] == 0:
            if _hotloop_origin_result[2] >= 0:
                var _el_p = external_call["PyList_GetItem", PyObjectPtr](arg0._obj_ptr, _hotloop_origin_result[2])
                external_call["Py_IncRef", NoneType](_el_p)
                return PythonObject(from_owned=_el_p)
            return arg0
        if _hotloop_origin_result[1] == 1:
            return arg1
        var _res = _hotloop_origin_result[0]
        return PythonObject(_res)
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "list[float]")
    var _n_signal = Int(py=_input0.__len__())
    var signal = List[Float64](capacity=_n_signal)
    for _i in range(_n_signal):
        signal.append(Float64(py=_input0[_i]))
    var _input1 = _guard.checked_argument(arg1, "float")
    var decay = Float64(py=_input1)
    var _hotloop_origin_result = _native_return_origin_exponential_decay_filter(signal, decay)
    if _hotloop_origin_result[1] == -2:
        return _hotloop_origin_context[_hotloop_origin_result[2]]
    if _hotloop_origin_result[1] == 0:
        if _hotloop_origin_result[2] >= 0:
            return _input0[_hotloop_origin_result[2]]
        return arg0
    if _hotloop_origin_result[1] == 1:
        return arg1
    var _res = _hotloop_origin_result[0]
    return PythonObject(_res)

def _fc_exponential_decay_filter(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
        var _fc_tp_int_tp = types_ptr[unsafe_offset=0]
        var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
        var _fc_tp_bool_tp = types_ptr[unsafe_offset=2]
        var _fc_tp_str_tp = types_ptr[unsafe_offset=3]
        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
        var _fc_tp_array_tp = types_ptr[unsafe_offset=5]
        var _fc_tp_mv_tp = types_ptr[unsafe_offset=6]
        var _fc_tp_ndarray_tp = types_ptr[unsafe_offset=7]
        var _fc_tp_true_ptr = types_ptr[unsafe_offset=8]
        var signal = _capi_unbox_float_list_ptr(args_ptr[unsafe_offset=0], _fc_tp_list_tp, _fc_tp_float_tp)
        var decay = _capi_check_float_ptr(args_ptr[unsafe_offset=1], _fc_tp_float_tp)
        var _hotloop_origin_result = _native_return_origin_exponential_decay_filter(signal, decay)
        if _hotloop_origin_result[1] == -2:
            var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
            external_call["Py_IncRef", NoneType](_cp)
            return _cp
        if _hotloop_origin_result[1] == 0:
            if _hotloop_origin_result[2] >= 0:
                var _el_p = external_call["PyList_GetItem", PyObjectPtr](args_ptr[unsafe_offset=0], _hotloop_origin_result[2])
                external_call["Py_IncRef", NoneType](_el_p)
                return _el_p
            var _ap = args_ptr[unsafe_offset=0]
            external_call["Py_IncRef", NoneType](_ap)
            return _ap
        if _hotloop_origin_result[1] == 1:
            var _ap = args_ptr[unsafe_offset=1]
            external_call["Py_IncRef", NoneType](_ap)
            return _ap
        var _res = _hotloop_origin_result[0]
        var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)
        if not _fp:
            external_call["PyErr_Clear", NoneType]()
            raise Error("MemoryError")
        return _fp
    except e:
        return _capi_set_err_out(e, err_out)

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"exponential_decay_filter":["len","range"]},"calls":{"exponential_decay_filter":[]},"canonical":[0,2,4],"codes":{"exponential_decay_filter":"1e3c4b9a100e1d6a779fbea9a83c295902d84eca73d027dabc20a445f503c964"},"constants":[["exponential_decay_filter",1],["exponential_decay_filter",2],["exponential_decay_filter",1],["exponential_decay_filter",3],["exponential_decay_filter",4]],"math":{"exponential_decay_filter":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_exponential_decay_filter
    caps['exponential_decay_filter'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

def _native_exponential_decay_filter(signal: List[Float64], decay: Float64) raises -> Float64:
    '\n    Computes an autoregressive recursive exponential decay filter over a 1D float array.\n    Recursive loops cannot be vectorized in standard NumPy without writing custom C extensions.\n    Mojo Hotloop compiles this to native SIMD-capable machine code with zero copy overhead.\n    '
    var n: Int = _len(signal)
    if (n == 0):
        return 0.0
    var state: Float64 = signal[0]
    var weight: Float64 = _checked_sub(1.0, decay)
    for i in range(1, n):
        state = _checked_add(_checked_mul(state, decay), _checked_mul(signal[i], weight))
    return state

@always_inline
def _native_return_origin_exponential_decay_filter(signal: List[Float64], decay: Float64) raises -> Tuple[Float64, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    '\n    Computes an autoregressive recursive exponential decay filter over a 1D float array.\n    Recursive loops cannot be vectorized in standard NumPy without writing custom C extensions.\n    Mojo Hotloop compiles this to native SIMD-capable machine code with zero copy overhead.\n    '
    var n: Int = _len(signal)
    if (n == 0):
        return (0.0, -2, 1)
    var _hotloop_origin_index_1 = _checked_list_index(0, len(signal))
    var _hotloop_origin_index_2 = signal[_hotloop_origin_index_1]
    var state: Float64 = _hotloop_origin_index_2
    _hotloop_origin_0 = 0
    _hotloop_origin_0_item = _hotloop_origin_index_1
    var weight: Float64 = _checked_sub(1.0, decay)
    for i in range(1, n):
        state = _checked_add(_checked_mul(state, decay), _checked_mul(signal[i], weight))
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
    return (state, _hotloop_origin_0, _hotloop_origin_0_item)
