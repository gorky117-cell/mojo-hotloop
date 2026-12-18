from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.collections import List
from std.ffi import c_int, external_call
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
def _py_ob_type_addr(obj: PythonObject) -> Int:
    var p = Pointer(to=obj).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=1]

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

struct _PyCBuffer(Defaultable):
    var buf: Int
    var obj: Int
    var length: Int
    var itemsize: Int
    var readonly: c_int
    var ndim: c_int
    var format: Int
    var shape: Int
    var strides: Int
    var suboffsets: Int
    var internal: Int
    var active: Bool

    def __init__(out self):
        self.buf = 0
        self.obj = 0
        self.length = 0
        self.itemsize = 0
        self.readonly = 0
        self.ndim = 0
        self.format = 0
        self.shape = 0
        self.strides = 0
        self.suboffsets = 0
        self.internal = 0
        self.active = False

@always_inline
def _c_str_matches_f64(fmt_addr: Int) -> Bool:
    if fmt_addr == 0:
        return False
    var p = Pointer(to=fmt_addr).unsafe_bitcast[UnsafePointer[UInt8, ImmutAnyOrigin]]()[]
    var c0 = p[unsafe_offset=0]
    if c0 == 100:
        return p[unsafe_offset=1] == 0
    if c0 == 64:
        return p[unsafe_offset=1] == 100 and p[unsafe_offset=2] == 0
    return False

@always_inline
def _c_str_matches_i64(fmt_addr: Int) -> Bool:
    if fmt_addr == 0:
        return False
    var p = Pointer(to=fmt_addr).unsafe_bitcast[UnsafePointer[UInt8, ImmutAnyOrigin]]()[]
    var c0 = p[unsafe_offset=0]
    if c0 == 113 or c0 == 108:
        return p[unsafe_offset=1] == 0
    if c0 == 64:
        var c1 = p[unsafe_offset=1]
        return (c1 == 113 or c1 == 108) and p[unsafe_offset=2] == 0
    return False

@no_inline
def _capi_try_acquire_buffer_ptr_fb(
    p: PyObjectPtr,
    is_float64: Bool,
    list_tp: Int,
    ndarray_tp: Int,
    array_tp: Int,
    mv_tp: Int,
    mut pb: _PyCBuffer,
    mut is_np_out: Bool,
    mut stride_elems_out: Int,
    allow_writable_strided: Bool = False,
) raises -> Int:
    var tp = _raw_ob_type_addr(p)
    if tp == list_tp:
        stride_elems_out = 1
        is_np_out = False
        return -1
    var is_nd = (ndarray_tp != 0) and (tp == ndarray_tp)
    var is_arr = tp == array_tp
    var is_mv = tp == mv_tp
    if not (is_nd or is_arr or is_mv):
        stride_elems_out = 1
        is_np_out = False
        return -2
    if is_mv:
        _capi_incref(p)
        var mv_obj = PythonObject(from_owned=p)
        var _bmod = Python.import_module("hotloop._buffer")
        if not Bool(py=_bmod.verify_buffer_owner(mv_obj)):
            stride_elems_out = 1
            is_np_out = False
            return -2
    var rc = external_call["PyObject_GetBuffer", c_int](p, Pointer(to=pb), c_int(0x011C))
    if rc != 0:
        external_call["PyErr_Clear", NoneType]()
        stride_elems_out = 1
        is_np_out = False
        return -2
    pb.active = True
    if pb.ndim != 1 or pb.suboffsets != 0 or pb.itemsize != 8 or pb.shape == 0:
        external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
        pb.active = False
        stride_elems_out = 1
        is_np_out = False
        return -2
    var fmt_ok = _c_str_matches_f64(pb.format) if is_float64 else _c_str_matches_i64(pb.format)
    if not fmt_ok:
        external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
        pb.active = False
        stride_elems_out = 1
        is_np_out = False
        return -2
    var shape_p = Pointer(to=pb.shape).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    var length = shape_p[unsafe_offset=0]
    if length < 0 or pb.length != length * 8:
        external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
        pb.active = False
        stride_elems_out = 1
        is_np_out = False
        return -2
    var stride_elems: Int = 1
    if length > 0:
        if pb.strides == 0 or pb.buf == 0 or (pb.buf % 8) != 0:
            external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
            pb.active = False
            stride_elems_out = 1
            is_np_out = False
            return -2
        var stride_p = Pointer(to=pb.strides).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
        var stride_b = stride_p[unsafe_offset=0]
        if stride_b != 8:
            if ((not allow_writable_strided) and pb.readonly == 0) or stride_b == 0 or (stride_b & 7) != 0:
                external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
                pb.active = False
                stride_elems_out = 1
                is_np_out = False
                return -2
            var s_elems = stride_b >> 3
            var abs_se = s_elems if s_elems >= 0 else -s_elems
            if abs_se > 1099511627776 or (length > 1 and (length - 1) > (1099511627776 // abs_se)):
                external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
                pb.active = False
                stride_elems_out = 1
                is_np_out = False
                return -2
            var min_byte_off = (length - 1) * stride_b if stride_b < 0 else 0
            if pb.buf + min_byte_off < 4096:
                external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
                pb.active = False
                stride_elems_out = 1
                is_np_out = False
                return -2
            if is_mv or pb.readonly == 0:
                _capi_incref(p)
                var mv_obj2 = PythonObject(from_owned=p)
                var _bmod2 = Python.import_module("hotloop._buffer")
                if not Bool(py=_bmod2.verify_strided_extent(mv_obj2, pb.buf, length, stride_b)):
                    external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
                    pb.active = False
                    stride_elems_out = 1
                    is_np_out = False
                    return -2
            stride_elems = s_elems
    stride_elems_out = stride_elems
    is_np_out = is_nd
    return length

@always_inline
def _capi_try_acquire_buffer_ptr(
    p: PyObjectPtr,
    is_float64: Bool,
    list_tp: Int,
    ndarray_tp: Int,
    array_tp: Int,
    mv_tp: Int,
    mut pb: _PyCBuffer,
    mut is_np_out: Bool,
    mut stride_elems_out: Int,
    allow_writable_strided: Bool = False,
    acq_fn_addr: Int = 0,
    buf_mod: PyObjectPtr = PyObjectPtr(),
) raises -> Int:
    if acq_fn_addr != 0:
        if _raw_ob_type_addr(p) == list_tp:
            stride_elems_out = 1
            is_np_out = False
            return -1
        var _np_i: Int = 0
        var _st_i: Int = 1
        var _acq_fn = Pointer(to=acq_fn_addr).unsafe_bitcast[
            def(PyObjectPtr, Int, Int, Int, Int, Int, Pointer[_PyCBuffer, MutAnyOrigin], Pointer[Int, MutAnyOrigin], Pointer[Int, MutAnyOrigin], Int, PyObjectPtr) thin abi("C") -> Int
        ]()[]
        var _rlen = _acq_fn(
            p,
            Int(is_float64),
            list_tp,
            ndarray_tp,
            array_tp,
            mv_tp,
            Pointer(to=pb).unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin](),
            Pointer(to=_np_i).unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin](),
            Pointer(to=_st_i).unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin](),
            Int(allow_writable_strided),
            buf_mod,
        )
        is_np_out = (_np_i != 0)
        stride_elems_out = _st_i
        if _rlen >= 0:
            pb.active = True
        return _rlen
    return _capi_try_acquire_buffer_ptr_fb(
        p, is_float64, list_tp, ndarray_tp, array_tp, mv_tp, pb, is_np_out, stride_elems_out, allow_writable_strided
    )

@always_inline
def _capi_try_acquire_buffer(
    arg: PythonObject,
    is_float64: Bool,
    htp: _HotloopTypes,
    mut pb: _PyCBuffer,
    mut is_np_out: Bool,
    mut stride_elems_out: Int,
    allow_writable_strided: Bool = False,
) raises -> Int:
    return _capi_try_acquire_buffer_ptr(
        arg._obj_ptr, is_float64, htp.list_tp, htp.ndarray_tp, htp.array_tp, htp.mv_tp, pb, is_np_out, stride_elems_out, allow_writable_strided
    )

@always_inline
def _capi_check_float_ptr(p: PyObjectPtr, float_tp: Int) raises -> Float64:
    if _raw_ob_type_addr(p) != float_tp:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return Pointer(to=p).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]

@always_inline
def _capi_check_float(arg: PythonObject, float_tp: Int) raises -> Float64:
    return _capi_check_float_ptr(arg._obj_ptr, float_tp)

@always_inline
def _capi_unbox_float_items_into(
    items: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    n: Int,
    float_tp: Int,
    dst: UnsafePointer[Float64, MutAnyOrigin],
) raises:
    var i: Int = 0
    while i + 4 <= n:
        var p0 = items[unsafe_offset=i]
        var p1 = items[unsafe_offset=i + 1]
        var p2 = items[unsafe_offset=i + 2]
        var p3 = items[unsafe_offset=i + 3]
        if ((_raw_ob_type_addr(p0) ^ float_tp) | (_raw_ob_type_addr(p1) ^ float_tp) | (_raw_ob_type_addr(p2) ^ float_tp) | (_raw_ob_type_addr(p3) ^ float_tp)) != 0:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        dst[unsafe_offset=i] = Pointer(to=p0).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]
        dst[unsafe_offset=i + 1] = Pointer(to=p1).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]
        dst[unsafe_offset=i + 2] = Pointer(to=p2).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]
        dst[unsafe_offset=i + 3] = Pointer(to=p3).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]
        i += 4
    while i < n:
        var item = items[unsafe_offset=i]
        if _raw_ob_type_addr(item) != float_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        dst[unsafe_offset=i] = Pointer(to=item).unsafe_bitcast[UnsafePointer[Float64, ImmutAnyOrigin]]()[][unsafe_offset=2]
        i += 1

@always_inline
def _capi_unbox_float_list_ptr(p: PyObjectPtr, list_tp: Int, float_tp: Int) raises -> List[Float64]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    if n <= 0:
        return List[Float64]()
    var items = _raw_list_items(p)
    var out = List[Float64](capacity=n)
    out.resize(unsafe_uninit_length=n)
    _capi_unbox_float_items_into(items, n, float_tp, out.unsafe_ptr().unsafe_origin_cast[MutAnyOrigin]())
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

@always_inline
def _capi_incref(p: PyObjectPtr):
    if not p:
        return
    var rp = Pointer(to=p).unsafe_bitcast[UnsafePointer[UInt32, MutAnyOrigin]]()[]
    var c = rp[unsafe_offset=0]
    var n = c + 1
    if n != 0:
        rp[unsafe_offset=0] = n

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
        var _pb_signal = _PyCBuffer()
        var _plen_signal: Int = -1
        var _pstride_signal: Int = 1
        var _pnp_signal: Bool = False
        try:
            _plen_signal = _capi_try_acquire_buffer(arg0, True, _htp, _pb_signal, _pnp_signal, _pstride_signal, True)
            if _plen_signal >= 0:
                var _dummy_signal: Float64 = 0.0
                var _ptr_signal: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_signal).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_signal == 0 else Pointer(to=_pb_signal.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _p_decay = _capi_check_float(arg1, _htp.float_tp)
                var _ptr_res: Tuple[Float64, Int, Int, Bool]
                if _pstride_signal == 1:
                    _ptr_res = _ptr_exponential_decay_filter(_ptr_signal, _plen_signal, _pnp_signal, _p_decay)
                else:
                    _ptr_res = _sptr_exponential_decay_filter(_ptr_signal, _plen_signal, _pstride_signal, _pnp_signal, _p_decay)
                if _ptr_res[1] == -2:
                    return _hotloop_origin_context[_ptr_res[2]]
                if _ptr_res[3]:
                    var _buf_mod = Python.import_module("hotloop._buffer")
                    return _buf_mod.box_numpy_scalar("Float64", PythonObject(_ptr_res[0]))
                return PythonObject(_ptr_res[0])
            elif _plen_signal == -1:
                var signal = _capi_unbox_float_list(arg0, _htp.list_tp, _htp.float_tp)
                var decay = _capi_check_float(arg1, _htp.float_tp)
                var _hotloop_origin_result = _native_return_origin_exponential_decay_filter(signal, decay)
                if _hotloop_origin_result[1] == -2:
                    return _hotloop_origin_context[_hotloop_origin_result[2]]
                if _hotloop_origin_result[1] == 0:
                    if _hotloop_origin_result[2] >= 0:
                        var _el_p = external_call["PyList_GetItem", PyObjectPtr](arg0._obj_ptr, _hotloop_origin_result[2])
                        _capi_incref(_el_p)
                        return PythonObject(from_owned=_el_p)
                    return arg0
                var _res = _hotloop_origin_result[0]
                return PythonObject(_res)
            elif (_plen_signal == -2 and (_py_ob_type_addr(arg0) == _htp.array_tp or _py_ob_type_addr(arg0) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg0) == _htp.ndarray_tp))):
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
            if _pb_signal.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_signal))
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
    var _res = _hotloop_origin_result[0]
    return PythonObject(_res)

@no_inline
def _fc_bx_exponential_decay_filter(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
) raises -> PyObjectPtr:
    var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
    var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
    var signal = _capi_unbox_float_list_ptr(args_ptr[unsafe_offset=0], _fc_tp_list_tp, _fc_tp_float_tp)
    var decay = _capi_check_float_ptr(args_ptr[unsafe_offset=1], _fc_tp_float_tp)
    var _hotloop_origin_result = _native_return_origin_exponential_decay_filter(signal, decay)
    if _hotloop_origin_result[1] == -2:
        var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
        _capi_incref(_cp)
        return _cp
    if _hotloop_origin_result[1] == 0:
        if _hotloop_origin_result[2] >= 0:
            var _el_p = external_call["PyList_GetItem", PyObjectPtr](args_ptr[unsafe_offset=0], _hotloop_origin_result[2])
            _capi_incref(_el_p)
            return _el_p
        var _ap = args_ptr[unsafe_offset=0]
        _capi_incref(_ap)
        return _ap
    var _res = _hotloop_origin_result[0]
    var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)
    if not _fp:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    return _fp

def _fc_exponential_decay_filter(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
        var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
        var _fc_tp_array_tp = types_ptr[unsafe_offset=5]
        var _fc_tp_mv_tp = types_ptr[unsafe_offset=6]
        var _fc_tp_ndarray_tp = types_ptr[unsafe_offset=7]
        var _fc_tp_acq_fn = types_ptr[unsafe_offset=16]
        if _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_list_tp:
            return _fc_bx_exponential_decay_filter(pool_ptr, args_ptr, types_ptr)
        var _pb_signal = _PyCBuffer()
        var _plen_signal: Int = -1
        var _pstride_signal: Int = 1
        var _pnp_signal: Bool = False
        try:
            _plen_signal = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset=0], True, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_signal, _pnp_signal, _pstride_signal, True, _fc_tp_acq_fn, buf_mod)
            if _plen_signal >= 0:
                var _dummy_signal: Float64 = 0.0
                var _ptr_signal: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_signal).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_signal == 0 else Pointer(to=_pb_signal.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _p_decay = _capi_check_float_ptr(args_ptr[unsafe_offset=1], _fc_tp_float_tp)
                var _ptr_res: Tuple[Float64, Int, Int, Bool]
                if _pstride_signal == 1:
                    _ptr_res = _ptr_exponential_decay_filter(_ptr_signal, _plen_signal, _pnp_signal, _p_decay)
                else:
                    _ptr_res = _sptr_exponential_decay_filter(_ptr_signal, _plen_signal, _pstride_signal, _pnp_signal, _p_decay)
                if _ptr_res[1] == -2:
                    var _cp = pool_ptr[unsafe_offset=_ptr_res[2]]
                    _capi_incref(_cp)
                    return _cp
                if _ptr_res[3]:
                    var _box_addr = types_ptr[unsafe_offset=13]
                    if _box_addr != 0:
                        var _bx_v = _ptr_res[0]
                        var _bx_bits = Pointer(to=_bx_v).unsafe_bitcast[Int]()[]
                        var _box_fn = Pointer(to=_box_addr).unsafe_bitcast[def(Int, Int) thin abi("C") -> PyObjectPtr]()[]
                        var _bxp = _box_fn(0, _bx_bits)
                        if not _bxp:
                            external_call["PyErr_Clear", NoneType]()
                            raise Error("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar boxing failed")
                        return _bxp
                    var _buf_mod = Python.import_module("hotloop._buffer")
                    var _bx = _buf_mod.box_numpy_scalar("Float64", PythonObject(_ptr_res[0]))
                    var _bxp = _bx._obj_ptr
                    _capi_incref(_bxp)
                    _ = _bx^
                    return _bxp
                var _res = _ptr_res[0]
                var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)
                if not _fp:
                    external_call["PyErr_Clear", NoneType]()
                    raise Error("MemoryError")
                return _fp
            elif (_plen_signal == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_ndarray_tp))):
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
            if _pb_signal.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_signal))
    except e:
        return _capi_set_err_out(e, err_out)

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"exponential_decay_filter":["len","range"]},"calls":{"exponential_decay_filter":[]},"canonical":[0,2,4],"codes":{"exponential_decay_filter":"1e3c4b9a100e1d6a779fbea9a83c295902d84eca73d027dabc20a445f503c964"},"constants":[["exponential_decay_filter",1],["exponential_decay_filter",2],["exponential_decay_filter",1],["exponential_decay_filter",3],["exponential_decay_filter",4]],"math":{"exponential_decay_filter":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1,"writable_strided":["exponential_decay_filter"]}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_exponential_decay_filter
    caps['exponential_decay_filter'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

def _ptr_exponential_decay_filter(signal: UnsafePointer[Float64, ImmUntrackedOrigin], _len_signal: Int, _np_signal: Bool, decay: Float64) raises -> Tuple[Float64, Int, Int, Bool]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var _hotloop_origin_np_decay: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_state: Bool = False
    var _hotloop_origin_np_weight: Bool = False
    '\n    Computes an autoregressive recursive exponential decay filter over a 1D float array.\n    Recursive loops cannot be vectorized in standard NumPy without writing custom C extensions.\n    Mojo Hotloop compiles this to native SIMD-capable machine code with zero copy overhead.\n    '
    var n: Int = _len_signal
    _hotloop_origin_np_n = False
    if (n == 0):
        return (0.0, -2, 1, False)
    var _hotloop_origin_index_1 = _checked_list_index(0, _len_signal)
    var _hotloop_origin_index_2 = signal[unsafe_offset=_hotloop_origin_index_1]
    var state: Float64 = _hotloop_origin_index_2
    _hotloop_origin_0 = -1
    _hotloop_origin_0_item = -1
    _hotloop_origin_np_state = _np_signal
    var weight: Float64 = _checked_sub(1.0, decay)
    _hotloop_origin_np_weight = _hotloop_origin_np_decay
    for i in range(1, n):
        _hotloop_origin_np_i = False
        state = _checked_add(_checked_mul(state, decay), _checked_mul(signal[unsafe_offset=i], weight))
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
        _hotloop_origin_np_state = ((_hotloop_origin_np_state or _hotloop_origin_np_decay) or (_np_signal or _hotloop_origin_np_weight))
    return (state, _hotloop_origin_0, _hotloop_origin_0_item, _hotloop_origin_np_state)

def _sptr_exponential_decay_filter(signal: UnsafePointer[Float64, ImmUntrackedOrigin], _len_signal: Int, _stride_signal: Int, _np_signal: Bool, decay: Float64) raises -> Tuple[Float64, Int, Int, Bool]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var _hotloop_origin_np_decay: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_state: Bool = False
    var _hotloop_origin_np_weight: Bool = False
    '\n    Computes an autoregressive recursive exponential decay filter over a 1D float array.\n    Recursive loops cannot be vectorized in standard NumPy without writing custom C extensions.\n    Mojo Hotloop compiles this to native SIMD-capable machine code with zero copy overhead.\n    '
    var n: Int = _len_signal
    _hotloop_origin_np_n = False
    if (n == 0):
        return (0.0, -2, 1, False)
    var _hotloop_origin_index_3 = _checked_list_index(0, _len_signal)
    var _hotloop_origin_index_4 = signal[unsafe_offset=(_hotloop_origin_index_3) * _stride_signal]
    var state: Float64 = _hotloop_origin_index_4
    _hotloop_origin_0 = -1
    _hotloop_origin_0_item = -1
    _hotloop_origin_np_state = _np_signal
    var weight: Float64 = _checked_sub(1.0, decay)
    _hotloop_origin_np_weight = _hotloop_origin_np_decay
    for i in range(1, n):
        _hotloop_origin_np_i = False
        state = _checked_add(_checked_mul(state, decay), _checked_mul(signal[unsafe_offset=(i) * _stride_signal], weight))
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
        _hotloop_origin_np_state = ((_hotloop_origin_np_state or _hotloop_origin_np_decay) or (_np_signal or _hotloop_origin_np_weight))
    return (state, _hotloop_origin_0, _hotloop_origin_0_item, _hotloop_origin_np_state)

def _native_exponential_decay_filter(signal: List[Float64], decay: Float64) raises -> Float64:
    '\n    Computes an autoregressive recursive exponential decay filter over a 1D float array.\n    Recursive loops cannot be vectorized in standard NumPy without writing custom C extensions.\n    Mojo Hotloop compiles this to native SIMD-capable machine code with zero copy overhead.\n    '
    var n: Int = _len(signal)
    if (n == 0):
        return 0.0
    var state: Float64 = signal.unsafe_ptr()[unsafe_offset=0]
    var weight: Float64 = _checked_sub(1.0, decay)
    for i in range(1, n):
        state = _checked_add(_checked_mul(state, decay), _checked_mul(signal.unsafe_ptr()[unsafe_offset=i], weight))
    return state

@always_inline
def _native_return_origin_exponential_decay_filter(signal: List[Float64], decay: Float64) raises -> Tuple[Float64, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    '\n    Computes an autoregressive recursive exponential decay filter over a 1D float array.\n    Recursive loops cannot be vectorized in standard NumPy without writing custom C extensions.\n    Mojo Hotloop compiles this to native SIMD-capable machine code with zero copy overhead.\n    '
    var n: Int = _len(signal)
    if (n == 0):
        return (0.0, -2, 1)
    var _hotloop_origin_index_5 = _checked_list_index(0, len(signal))
    var _hotloop_origin_index_6 = signal[_hotloop_origin_index_5]
    var state: Float64 = _hotloop_origin_index_6
    _hotloop_origin_0 = 0
    _hotloop_origin_0_item = _hotloop_origin_index_5
    var weight: Float64 = _checked_sub(1.0, decay)
    for i in range(1, n):
        state = _checked_add(_checked_mul(state, decay), _checked_mul(signal.unsafe_ptr()[unsafe_offset=i], weight))
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
    return (state, _hotloop_origin_0, _hotloop_origin_0_item)
