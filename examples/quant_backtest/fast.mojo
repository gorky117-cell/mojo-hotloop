from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.ffi import c_int, external_call
from std.memory import Pointer, UnsafePointer
from std.os import abort
from std.sys import llvm_intrinsic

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
def _checked_div(a: Float64, b: Float64) raises -> Float64:
    if llvm_intrinsic["llvm.expect.i1", Bool](b == 0.0, False):
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return a / b

@always_inline
def _checked_div(a: Int, b: Int) raises -> Float64:
    if llvm_intrinsic["llvm.expect.i1", Bool](b == 0, False):
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: division by zero")
    if llvm_intrinsic["llvm.expect.i1", Bool](a > 9007199254740992 or a < -9007199254740992 or b > 9007199254740992 or b < -9007199254740992, False):
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: integer true division requires exact rounding")
    return Float64(a) / Float64(b)

@always_inline
def _checked_div(a: Float64, b: Int) raises -> Float64:
    if llvm_intrinsic["llvm.expect.i1", Bool](b == 0, False):
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return a / Float64(b)

@always_inline
def _checked_div(a: Int, b: Float64) raises -> Float64:
    if llvm_intrinsic["llvm.expect.i1", Bool](b == 0.0, False):
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return Float64(a) / b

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
def _raw_ob_type_addr(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=1]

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

@no_inline
def _capi_check_int_slow(p: PyObjectPtr, int_tp: Int) raises -> Int:
    if _raw_ob_type_addr(p) != int_tp:
        return _raise_int_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")

@always_inline
def _capi_check_int_ptr(p: PyObjectPtr, int_tp: Int) raises -> Int:
    if _raw_ob_type_addr(p) != int_tp:
        return _capi_check_int_slow(p, int_tp)
    var lv_tag = Pointer(to=p).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
    if lv_tag == 8:
        return Int(Pointer(to=p).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6])
    if lv_tag == 10:
        return -Int(Pointer(to=p).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6])
    if lv_tag == 1:
        return 0
    var ovf = c_int(0)
    var val = external_call["PyLong_AsLongAndOverflow", Int](p, Pointer(to=ovf))
    if ovf != 0:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
    return val

@always_inline
def _capi_check_int(arg: PythonObject, int_tp: Int) raises -> Int:
    return _capi_check_int_ptr(arg._obj_ptr, int_tp)

@always_inline
def _capi_check_float_ptr(p: PyObjectPtr, float_tp: Int) raises -> Float64:
    if _raw_ob_type_addr(p) != float_tp:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return Pointer(to=p).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]

@always_inline
def _capi_check_float(arg: PythonObject, float_tp: Int) raises -> Float64:
    return _capi_check_float_ptr(arg._obj_ptr, float_tp)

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
        m.def_function[_pywrap_stateful_trailing_backtest]("stateful_trailing_backtest")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_stateful_trailing_backtest(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject, arg2: PythonObject, arg3: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 25)
    if _htp.valid:
        var ticks = _capi_check_int(arg0, _htp.int_tp)
        var start_price = _capi_check_float(arg1, _htp.float_tp)
        var stop_pct = _capi_check_float(arg2, _htp.float_tp)
        var fee_rate = _capi_check_float(arg3, _htp.float_tp)
        var _hotloop_origin_result = _native_return_origin_stateful_trailing_backtest(ticks, start_price, stop_pct, fee_rate)
        if _hotloop_origin_result[1] == -2:
            return _hotloop_origin_context[_hotloop_origin_result[2]]
        if _hotloop_origin_result[1] == 0:
            return arg0
        if _hotloop_origin_result[1] == 1:
            return arg1
        if _hotloop_origin_result[1] == 2:
            return arg2
        if _hotloop_origin_result[1] == 3:
            return arg3
        var _res = _hotloop_origin_result[0]
        return PythonObject(_res)
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "int")
    var ticks = Int(py=_input0)
    var _input1 = _guard.checked_argument(arg1, "float")
    var start_price = Float64(py=_input1)
    var _input2 = _guard.checked_argument(arg2, "float")
    var stop_pct = Float64(py=_input2)
    var _input3 = _guard.checked_argument(arg3, "float")
    var fee_rate = Float64(py=_input3)
    var _hotloop_origin_result = _native_return_origin_stateful_trailing_backtest(ticks, start_price, stop_pct, fee_rate)
    if _hotloop_origin_result[1] == -2:
        return _hotloop_origin_context[_hotloop_origin_result[2]]
    if _hotloop_origin_result[1] == 0:
        return arg0
    if _hotloop_origin_result[1] == 1:
        return arg1
    if _hotloop_origin_result[1] == 2:
        return arg2
    if _hotloop_origin_result[1] == 3:
        return arg3
    var _res = _hotloop_origin_result[0]
    return PythonObject(_res)

def _fc_stateful_trailing_backtest(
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
        var ticks = _capi_check_int_ptr(args_ptr[unsafe_offset=0], _fc_tp_int_tp)
        var start_price = _capi_check_float_ptr(args_ptr[unsafe_offset=1], _fc_tp_float_tp)
        var stop_pct = _capi_check_float_ptr(args_ptr[unsafe_offset=2], _fc_tp_float_tp)
        var fee_rate = _capi_check_float_ptr(args_ptr[unsafe_offset=3], _fc_tp_float_tp)
        var _hotloop_origin_result = _native_return_origin_stateful_trailing_backtest(ticks, start_price, stop_pct, fee_rate)
        if _hotloop_origin_result[1] == -2:
            var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
            external_call["Py_IncRef", NoneType](_cp)
            return _cp
        if _hotloop_origin_result[1] == 0:
            var _ap = args_ptr[unsafe_offset=0]
            external_call["Py_IncRef", NoneType](_ap)
            return _ap
        if _hotloop_origin_result[1] == 1:
            var _ap = args_ptr[unsafe_offset=1]
            external_call["Py_IncRef", NoneType](_ap)
            return _ap
        if _hotloop_origin_result[1] == 2:
            var _ap = args_ptr[unsafe_offset=2]
            external_call["Py_IncRef", NoneType](_ap)
            return _ap
        if _hotloop_origin_result[1] == 3:
            var _ap = args_ptr[unsafe_offset=3]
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
    return PythonObject(String('{"builtins":{"stateful_trailing_backtest":["range"]},"calls":{"stateful_trailing_backtest":[]},"canonical":[0,3,4,5,17,18,19,20,21,24],"codes":{"stateful_trailing_backtest":"c0a8b21cc63c4a1f8f542128f0d4872f02f52575ff64405b881fb8222c2396e5"},"constants":[["stateful_trailing_backtest",1],["stateful_trailing_backtest",2],["stateful_trailing_backtest",3],["stateful_trailing_backtest",4],["stateful_trailing_backtest",1],["stateful_trailing_backtest",5],["stateful_trailing_backtest",6],["stateful_trailing_backtest",7],["stateful_trailing_backtest",8],["stateful_trailing_backtest",9],["stateful_trailing_backtest",3],["stateful_trailing_backtest",10],["stateful_trailing_backtest",11],["stateful_trailing_backtest",2],["stateful_trailing_backtest",3],["stateful_trailing_backtest",3],["stateful_trailing_backtest",2],["stateful_trailing_backtest",12],["stateful_trailing_backtest",13],["stateful_trailing_backtest",1],["stateful_trailing_backtest",14],["stateful_trailing_backtest",1],["stateful_trailing_backtest",3],["stateful_trailing_backtest",2],["stateful_trailing_backtest",4]],"math":{"stateful_trailing_backtest":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_stateful_trailing_backtest
    caps['stateful_trailing_backtest'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

def _native_stateful_trailing_backtest(ticks: Int, start_price: Float64, stop_pct: Float64, fee_rate: Float64) raises -> Float64:
    if (ticks <= 0):
        return start_price
    var price: Float64 = start_price
    var peak_price: Float64 = start_price
    var cash: Float64 = 0.0
    var units: Float64 = 1.0
    var in_position: Bool = True
    var cooldown: Int = 0
    var lcg_state: Int = 42
    var _licm_1: Float64 = _checked_sub(1.0, stop_pct)
    var _licm_2: Float64 = _checked_sub(1.0, fee_rate)
    for _ in range(ticks):
        lcg_state = (((1664525 * lcg_state) + 1013904223) & 4294967295)
        var rand_val: Float64 = (Float64(lcg_state) * 2.3283064365386963e-10)
        price = _checked_mul(price, _checked_add(1.0, _checked_mul(_checked_sub(rand_val, 0.5), 0.02)))
        if in_position:
            if (price > peak_price):
                peak_price = price
            elif ((stop_pct > 0.0) and (price <= _checked_mul(peak_price, _licm_1))):
                cash = _checked_mul(_checked_mul(units, price), _licm_2)
                units = 0.0
                in_position = False
                cooldown = 5
        else:
            if (cooldown > 0):
                cooldown -= 1
            if (cooldown == 0):
                units = _checked_div(_checked_mul(cash, _licm_2), price)
                cash = 0.0
                in_position = True
                peak_price = price
    if in_position:
        return _checked_mul(units, price)
    else:
        return cash

@always_inline
def _native_return_origin_stateful_trailing_backtest(ticks: Int, start_price: Float64, stop_pct: Float64, fee_rate: Float64) raises -> Tuple[Float64, Int, Int]:
    if (ticks <= 0):
        return (start_price, 1, -1)
    var price: Float64 = start_price
    var peak_price: Float64 = start_price
    var cash: Float64 = 0.0
    var units: Float64 = 1.0
    var in_position: Bool = True
    var cooldown: Int = 0
    var lcg_state: Int = 42
    var _licm_1: Float64 = _checked_sub(1.0, stop_pct)
    var _licm_2: Float64 = _checked_sub(1.0, fee_rate)
    for _ in range(ticks):
        lcg_state = (((1664525 * lcg_state) + 1013904223) & 4294967295)
        var rand_val: Float64 = (Float64(lcg_state) * 2.3283064365386963e-10)
        price = _checked_mul(price, _checked_add(1.0, _checked_mul(_checked_sub(rand_val, 0.5), 0.02)))
        if in_position:
            if (price > peak_price):
                peak_price = price
            elif ((stop_pct > 0.0) and (price <= _checked_mul(peak_price, _licm_1))):
                cash = _checked_mul(_checked_mul(units, price), _licm_2)
                units = 0.0
                in_position = False
                cooldown = 5
        else:
            if (cooldown > 0):
                cooldown -= 1
            if (cooldown == 0):
                units = _checked_div(_checked_mul(cash, _licm_2), price)
                cash = 0.0
                in_position = True
                peak_price = price
    if in_position:
        return (_checked_mul(units, price), -1, -1)
    else:
        return (cash, -1, -1)
