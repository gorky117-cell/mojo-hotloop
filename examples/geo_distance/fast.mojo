from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.collections import List
from std.ffi import c_int, c_double, external_call
from std.memory import Pointer, UnsafePointer, bitcast, stack_allocation
from std.os import abort
import std.math as math

# Checked Arithmetic and Error Signaling Helpers (Mojo 1.2.0)
@no_inline
def _raise_int_err(msg: StringLiteral) raises -> Int:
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
def _checked_pos_list_index(idx: Int, n: Int) raises -> Int:
    if idx >= n:
        return _raise_int_err("HOTLOOP_INDEX_ERROR: list index out of range")
    return idx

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

# Overload resolution is the operand proof at every lowered call, including
# helper results and temporaries. Deliberately no String/PythonObject overload.
# Exact Python input types/ranges are checked before the native body.
@always_inline
def _math_operand(x: Float64) -> Float64:
    return x

@always_inline
def _math_operand(x: Int) -> Float64:
    return Float64(x)

@always_inline
def _math_operand(x: Bool) -> Float64:
    return Float64(Int(x))

@always_inline
def _checked_sqrt(x: Float64) raises -> Float64:
    if x < 0.0:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["sqrt", c_double](c_double(x))

@always_inline
def _checked_math_sin(x: Float64) raises -> Float64:
    if math.isinf(x):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["sin", c_double](c_double(x))

@always_inline
def _checked_math_cos(x: Float64) raises -> Float64:
    if math.isinf(x):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["cos", c_double](c_double(x))

@always_inline
def _checked_math_atan2(y: Float64, x: Float64) raises -> Float64:
    # CPython m_atan2 returns its canonical NaN, not either input payload.
    if math.isnan(y) or math.isnan(x):
        return bitcast[DType.float64](UInt64(0x7ff8000000000000))
    return external_call["atan2", c_double](c_double(y), c_double(x))

@always_inline
def _hl_gather4_f64(ptr: UnsafePointer[Float64, ImmUntrackedOrigin], idx: Int, stride: Int) -> SIMD[DType.float64, 4]:
    if stride == 1:
        return ptr.unsafe_load[width=4](idx)
    var base = idx * stride
    return SIMD[DType.float64, 4](
        ptr[unsafe_offset=base],
        ptr[unsafe_offset=base + stride],
        ptr[unsafe_offset=base + 2 * stride],
        ptr[unsafe_offset=base + 3 * stride],
    )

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
def _capi_unbox_float_buf_ptr(
    p: PyObjectPtr,
    list_tp: Int,
    float_tp: Int,
    st_ptr: UnsafePointer[Float64, MutAnyOrigin],
    st_cap: Int,
    mut hp: List[Float64],
    mut out_len: Int,
) raises -> UnsafePointer[Float64, ImmUntrackedOrigin]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    out_len = n
    if n <= 0:
        return st_ptr.unsafe_mut_cast[False]().unsafe_origin_cast[ImmUntrackedOrigin]()
    var items = _raw_list_items(p)
    var dst: UnsafePointer[Float64, MutAnyOrigin]
    if n <= st_cap:
        dst = st_ptr
    else:
        hp = List[Float64](capacity=n)
        hp.resize(unsafe_uninit_length=n)
        dst = hp.unsafe_ptr().unsafe_origin_cast[MutAnyOrigin]()
    _capi_unbox_float_items_into(items, n, float_tp, dst)
    return dst.unsafe_mut_cast[False]().unsafe_origin_cast[ImmUntrackedOrigin]()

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
        m.def_function[_pywrap_accumulate_haversine_distance]("accumulate_haversine_distance")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_accumulate_haversine_distance(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 16)
    if _htp.valid:
        var _pb_lats = _PyCBuffer()
        var _plen_lats: Int = -1
        var _pstride_lats: Int = 1
        var _pnp_lats: Bool = False
        var _pb_lons = _PyCBuffer()
        var _plen_lons: Int = -1
        var _pstride_lons: Int = 1
        var _pnp_lons: Bool = False
        try:
            _plen_lats = _capi_try_acquire_buffer(arg0, True, _htp, _pb_lats, _pnp_lats, _pstride_lats, True)
            _plen_lons = _capi_try_acquire_buffer(arg1, True, _htp, _pb_lons, _pnp_lons, _pstride_lons, True)
            if _plen_lats >= 0 and _plen_lons >= 0:
                var _dummy_lats: Float64 = 0.0
                var _ptr_lats: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_lats).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_lats == 0 else Pointer(to=_pb_lats.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _dummy_lons: Float64 = 0.0
                var _ptr_lons: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_lons).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_lons == 0 else Pointer(to=_pb_lons.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _ptr_res: Tuple[Float64, Int, Int, Bool]
                if _pstride_lats == 1 and _pstride_lons == 1:
                    _ptr_res = _ptr_accumulate_haversine_distance(_ptr_lats, _plen_lats, _pnp_lats, _ptr_lons, _plen_lons, _pnp_lons)
                else:
                    _ptr_res = _sptr_accumulate_haversine_distance(_ptr_lats, _plen_lats, _pstride_lats, _pnp_lats, _ptr_lons, _plen_lons, _pstride_lons, _pnp_lons)
                if _ptr_res[1] == -2:
                    return _hotloop_origin_context[_ptr_res[2]]
                return PythonObject(_ptr_res[0])
            elif _plen_lats == -1 and _plen_lons == -1:
                var _bx_st_lats = stack_allocation[256, Float64]()
                var _bx_hp_lats = List[Float64]()
                var _bx_len_lats: Int = 0
                var _bx_ptr_lats = _capi_unbox_float_buf_ptr(arg0._obj_ptr, _htp.list_tp, _htp.float_tp, _bx_st_lats.unsafe_origin_cast[MutAnyOrigin](), 256, _bx_hp_lats, _bx_len_lats)
                var _bx_st_lons = stack_allocation[256, Float64]()
                var _bx_hp_lons = List[Float64]()
                var _bx_len_lons: Int = 0
                var _bx_ptr_lons = _capi_unbox_float_buf_ptr(arg1._obj_ptr, _htp.list_tp, _htp.float_tp, _bx_st_lons.unsafe_origin_cast[MutAnyOrigin](), 256, _bx_hp_lons, _bx_len_lons)
                var _bx_res = _ptr_accumulate_haversine_distance(_bx_ptr_lats, _bx_len_lats, False, _bx_ptr_lons, _bx_len_lons, False)
                _ = _bx_hp_lats
                _ = _bx_hp_lons
                if _bx_res[1] == -2:
                    return _hotloop_origin_context[_bx_res[2]]
                return PythonObject(_bx_res[0])
            elif _plen_lats >= -1 and _plen_lons >= -1:
                var _mx_st_lats = stack_allocation[256, Float64]()
                var _mx_hp_lats = List[Float64]()
                var _mx_dum_lats: Float64 = 0.0
                var _mx_len_lats: Int = _plen_lats
                var _mx_ptr_lats: UnsafePointer[Float64, ImmUntrackedOrigin]
                if _plen_lats == 0:
                    _mx_ptr_lats = Pointer(to=_mx_dum_lats).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                elif _plen_lats > 0:
                    _mx_ptr_lats = Pointer(to=_pb_lats.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                else:
                    var _mx_ub_lats = _capi_unbox_float_buf_ptr(arg0._obj_ptr, _htp.list_tp, _htp.float_tp, _mx_st_lats.unsafe_origin_cast[MutAnyOrigin](), 256, _mx_hp_lats, _mx_len_lats)
                    _mx_ptr_lats = _mx_ub_lats.unsafe_origin_cast[ImmUntrackedOrigin]()
                var _mx_st_lons = stack_allocation[256, Float64]()
                var _mx_hp_lons = List[Float64]()
                var _mx_dum_lons: Float64 = 0.0
                var _mx_len_lons: Int = _plen_lons
                var _mx_ptr_lons: UnsafePointer[Float64, ImmUntrackedOrigin]
                if _plen_lons == 0:
                    _mx_ptr_lons = Pointer(to=_mx_dum_lons).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                elif _plen_lons > 0:
                    _mx_ptr_lons = Pointer(to=_pb_lons.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                else:
                    var _mx_ub_lons = _capi_unbox_float_buf_ptr(arg1._obj_ptr, _htp.list_tp, _htp.float_tp, _mx_st_lons.unsafe_origin_cast[MutAnyOrigin](), 256, _mx_hp_lons, _mx_len_lons)
                    _mx_ptr_lons = _mx_ub_lons.unsafe_origin_cast[ImmUntrackedOrigin]()
                var _ptr_res: Tuple[Float64, Int, Int, Bool]
                if _pstride_lats == 1 and _pstride_lons == 1:
                    _ptr_res = _ptr_accumulate_haversine_distance(_mx_ptr_lats, _mx_len_lats, _pnp_lats, _mx_ptr_lons, _mx_len_lons, _pnp_lons)
                else:
                    _ptr_res = _sptr_accumulate_haversine_distance(_mx_ptr_lats, _mx_len_lats, _pstride_lats, _pnp_lats, _mx_ptr_lons, _mx_len_lons, _pstride_lons, _pnp_lons)
                _ = _mx_hp_lats
                _ = _mx_hp_lons
                if _ptr_res[1] == -2:
                    return _hotloop_origin_context[_ptr_res[2]]
                return PythonObject(_ptr_res[0])
            elif (_plen_lats == -2 and (_py_ob_type_addr(arg0) == _htp.array_tp or _py_ob_type_addr(arg0) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg0) == _htp.ndarray_tp))) or (_plen_lons == -2 and (_py_ob_type_addr(arg1) == _htp.array_tp or _py_ob_type_addr(arg1) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg1) == _htp.ndarray_tp))):
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
            if _pb_lats.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_lats))
            if _pb_lons.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_lons))
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "list[float]")
    var _n_lats = Int(py=_input0.__len__())
    var lats = List[Float64](capacity=_n_lats)
    for _i in range(_n_lats):
        lats.append(Float64(py=_input0[_i]))
    var _input1 = _guard.checked_argument(arg1, "list[float]")
    var _n_lons = Int(py=_input1.__len__())
    var lons = List[Float64](capacity=_n_lons)
    for _i in range(_n_lons):
        lons.append(Float64(py=_input1[_i]))
    var _hotloop_origin_result = _native_return_origin_accumulate_haversine_distance(lats, lons)
    if _hotloop_origin_result[1] == -2:
        return _hotloop_origin_context[_hotloop_origin_result[2]]
    var _res = _hotloop_origin_result[0]
    return PythonObject(_res)

@no_inline
def _fc_bx_accumulate_haversine_distance(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
) raises -> PyObjectPtr:
    var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
    var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
    var _bx_st_lats = stack_allocation[256, Float64]()
    var _bx_hp_lats = List[Float64]()
    var _bx_len_lats: Int = 0
    var _bx_ptr_lats = _capi_unbox_float_buf_ptr(args_ptr[unsafe_offset=0], _fc_tp_list_tp, _fc_tp_float_tp, _bx_st_lats.unsafe_origin_cast[MutAnyOrigin](), 256, _bx_hp_lats, _bx_len_lats)
    var _bx_st_lons = stack_allocation[256, Float64]()
    var _bx_hp_lons = List[Float64]()
    var _bx_len_lons: Int = 0
    var _bx_ptr_lons = _capi_unbox_float_buf_ptr(args_ptr[unsafe_offset=1], _fc_tp_list_tp, _fc_tp_float_tp, _bx_st_lons.unsafe_origin_cast[MutAnyOrigin](), 256, _bx_hp_lons, _bx_len_lons)
    var _bx_res = _ptr_accumulate_haversine_distance(_bx_ptr_lats, _bx_len_lats, False, _bx_ptr_lons, _bx_len_lons, False, types_ptr[unsafe_offset=14])
    _ = _bx_hp_lats
    _ = _bx_hp_lons
    if _bx_res[1] == -2:
        var _cp = pool_ptr[unsafe_offset=_bx_res[2]]
        _capi_incref(_cp)
        return _cp
    var _res = _bx_res[0]
    var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)
    if not _fp:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    return _fp

@no_inline
def _fc_mx_accumulate_haversine_distance(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    _pbuf_lats: Int,
    _plen_lats: Int,
    _pstride_lats: Int,
    _pnp_lats: Bool,
    _pbuf_lons: Int,
    _plen_lons: Int,
    _pstride_lons: Int,
    _pnp_lons: Bool,
) raises -> PyObjectPtr:
    var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
    var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
    var _mx_st_lats = stack_allocation[256, Float64]()
    var _mx_hp_lats = List[Float64]()
    var _mx_dum_lats: Float64 = 0.0
    var _mx_len_lats: Int = _plen_lats
    var _mx_ptr_lats: UnsafePointer[Float64, ImmUntrackedOrigin]
    if _plen_lats == 0:
        _mx_ptr_lats = Pointer(to=_mx_dum_lats).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
    elif _plen_lats > 0:
        var _mx_buf_lats: Int = _pbuf_lats
        _mx_ptr_lats = Pointer(to=_mx_buf_lats).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
    else:
        var _mx_ub_lats = _capi_unbox_float_buf_ptr(args_ptr[unsafe_offset=0], _fc_tp_list_tp, _fc_tp_float_tp, _mx_st_lats.unsafe_origin_cast[MutAnyOrigin](), 256, _mx_hp_lats, _mx_len_lats)
        _mx_ptr_lats = _mx_ub_lats.unsafe_origin_cast[ImmUntrackedOrigin]()
    var _mx_st_lons = stack_allocation[256, Float64]()
    var _mx_hp_lons = List[Float64]()
    var _mx_dum_lons: Float64 = 0.0
    var _mx_len_lons: Int = _plen_lons
    var _mx_ptr_lons: UnsafePointer[Float64, ImmUntrackedOrigin]
    if _plen_lons == 0:
        _mx_ptr_lons = Pointer(to=_mx_dum_lons).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
    elif _plen_lons > 0:
        var _mx_buf_lons: Int = _pbuf_lons
        _mx_ptr_lons = Pointer(to=_mx_buf_lons).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
    else:
        var _mx_ub_lons = _capi_unbox_float_buf_ptr(args_ptr[unsafe_offset=1], _fc_tp_list_tp, _fc_tp_float_tp, _mx_st_lons.unsafe_origin_cast[MutAnyOrigin](), 256, _mx_hp_lons, _mx_len_lons)
        _mx_ptr_lons = _mx_ub_lons.unsafe_origin_cast[ImmUntrackedOrigin]()
    var _ptr_res: Tuple[Float64, Int, Int, Bool]
    if _pstride_lats == 1 and _pstride_lons == 1:
        _ptr_res = _ptr_accumulate_haversine_distance(_mx_ptr_lats, _mx_len_lats, _pnp_lats, _mx_ptr_lons, _mx_len_lons, _pnp_lons, types_ptr[unsafe_offset=14])
    else:
        _ptr_res = _sptr_accumulate_haversine_distance(_mx_ptr_lats, _mx_len_lats, _pstride_lats, _pnp_lats, _mx_ptr_lons, _mx_len_lons, _pstride_lons, _pnp_lons, types_ptr[unsafe_offset=14])
    _ = _mx_hp_lats
    _ = _mx_hp_lons
    if _ptr_res[1] == -2:
        var _cp = pool_ptr[unsafe_offset=_ptr_res[2]]
        _capi_incref(_cp)
        return _cp
    var _res = _ptr_res[0]
    var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)
    if not _fp:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    return _fp

def _fc_accumulate_haversine_distance(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
        var _fc_tp_array_tp = types_ptr[unsafe_offset=5]
        var _fc_tp_mv_tp = types_ptr[unsafe_offset=6]
        var _fc_tp_ndarray_tp = types_ptr[unsafe_offset=7]
        var _fc_tp_acq_fn = types_ptr[unsafe_offset=16]
        if _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_list_tp and _raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_list_tp:
            return _fc_bx_accumulate_haversine_distance(pool_ptr, args_ptr, types_ptr)
        var _pb_lats = _PyCBuffer()
        var _plen_lats: Int = -1
        var _pstride_lats: Int = 1
        var _pnp_lats: Bool = False
        var _pb_lons = _PyCBuffer()
        var _plen_lons: Int = -1
        var _pstride_lons: Int = 1
        var _pnp_lons: Bool = False
        try:
            _plen_lats = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset=0], True, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_lats, _pnp_lats, _pstride_lats, True, _fc_tp_acq_fn, buf_mod)
            _plen_lons = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset=1], True, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_lons, _pnp_lons, _pstride_lons, True, _fc_tp_acq_fn, buf_mod)
            if _plen_lats >= 0 and _plen_lons >= 0:
                var _dummy_lats: Float64 = 0.0
                var _ptr_lats: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_lats).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_lats == 0 else Pointer(to=_pb_lats.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _dummy_lons: Float64 = 0.0
                var _ptr_lons: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_lons).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_lons == 0 else Pointer(to=_pb_lons.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _ptr_res: Tuple[Float64, Int, Int, Bool]
                if _pstride_lats == 1 and _pstride_lons == 1:
                    _ptr_res = _ptr_accumulate_haversine_distance(_ptr_lats, _plen_lats, _pnp_lats, _ptr_lons, _plen_lons, _pnp_lons, types_ptr[unsafe_offset=14])
                else:
                    _ptr_res = _sptr_accumulate_haversine_distance(_ptr_lats, _plen_lats, _pstride_lats, _pnp_lats, _ptr_lons, _plen_lons, _pstride_lons, _pnp_lons, types_ptr[unsafe_offset=14])
                if _ptr_res[1] == -2:
                    var _cp = pool_ptr[unsafe_offset=_ptr_res[2]]
                    _capi_incref(_cp)
                    return _cp
                var _res = _ptr_res[0]
                var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)
                if not _fp:
                    external_call["PyErr_Clear", NoneType]()
                    raise Error("MemoryError")
                return _fp
            elif _plen_lats >= -1 and _plen_lons >= -1:
                return _fc_mx_accumulate_haversine_distance(pool_ptr, args_ptr, types_ptr, _pb_lats.buf, _plen_lats, _pstride_lats, _pnp_lats, _pb_lons.buf, _plen_lons, _pstride_lons, _pnp_lons)
            elif (_plen_lats == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_ndarray_tp))) or (_plen_lons == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_ndarray_tp))):
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
            if _pb_lats.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_lats))
            if _pb_lons.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_lons))
    except e:
        return _capi_set_err_out(e, err_out)

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"accumulate_haversine_distance":["len","range"]},"calls":{"accumulate_haversine_distance":[]},"canonical":[0,5,6,7],"codes":{"accumulate_haversine_distance":"b44f0d78991f83b90c9c6ecbf0f08b389177835bf85ea1765fe99a9befd9cf94"},"constants":[["accumulate_haversine_distance",1],["accumulate_haversine_distance",2],["accumulate_haversine_distance",2],["accumulate_haversine_distance",3],["accumulate_haversine_distance",4],["accumulate_haversine_distance",1],["accumulate_haversine_distance",1],["accumulate_haversine_distance",1],["accumulate_haversine_distance",5],["accumulate_haversine_distance",5],["accumulate_haversine_distance",6],["accumulate_haversine_distance",6],["accumulate_haversine_distance",2],["accumulate_haversine_distance",2],["accumulate_haversine_distance",7],["accumulate_haversine_distance",6]],"math":{"accumulate_haversine_distance":["atan2","cos","sin","sqrt"]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1,"writable_strided":["accumulate_haversine_distance"]}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_accumulate_haversine_distance
    caps['accumulate_haversine_distance'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

def _ptr_accumulate_haversine_distance(lats: UnsafePointer[Float64, ImmUntrackedOrigin], _len_lats: Int, _np_lats: Bool, lons: UnsafePointer[Float64, ImmUntrackedOrigin], _len_lons: Int, _np_lons: Bool, _hl_vmath_ptr: Int = 0) raises -> Tuple[Float64, Int, Int, Bool]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var _hotloop_origin_np_a: Bool = False
    var _hotloop_origin_np_c: Bool = False
    var _hotloop_origin_np_dlat: Bool = False
    var _hotloop_origin_np_dlon: Bool = False
    var _hotloop_origin_np_half_dlat: Bool = False
    var _hotloop_origin_np_half_dlon: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_lat1: Bool = False
    var _hotloop_origin_np_lat2: Bool = False
    var _hotloop_origin_np_lon1: Bool = False
    var _hotloop_origin_np_lon2: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_r: Bool = False
    var _hotloop_origin_np_rad_factor: Bool = False
    var _hotloop_origin_np_sin_dlat: Bool = False
    var _hotloop_origin_np_sin_dlon: Bool = False
    var _hotloop_origin_np_total_dist: Bool = False
    var n: Int = _len_lats
    _hotloop_origin_np_n = False
    if (n <= 1):
        return (0.0, -2, 1, False)
    var total_dist: Float64 = 0.0
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 2
    _hotloop_origin_np_total_dist = False
    var r: Float64 = 6371.0
    _hotloop_origin_np_r = False
    var rad_factor: Float64 = 0.017453292519943295
    _hotloop_origin_np_rad_factor = False
    var _s_start_1: Int = 1
    var _s_stop_2: Int = n
    var _s_safe_3: Bool = (_s_start_1 >= 0)
    _s_safe_3 = _s_safe_3 and ((_s_start_1 + (-1)) >= 0)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_lats)
    _s_safe_3 = _s_safe_3 and ((_s_start_1 + (-1)) >= 0)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_lons)
    if _s_safe_3 and ((_s_stop_2 - _s_start_1) >= 4):
        var i: Int = _s_start_1
        var _vm_atan2: Int = 0
        var _vm_cos: Int = 0
        var _vm_sin: Int = 0
        var _vm_ok: Bool = False
        if _hl_vmath_ptr != 0:
            var _vm_tbl = Pointer(to=_hl_vmath_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
            _vm_atan2 = _vm_tbl[unsafe_offset=2]
            _vm_cos = _vm_tbl[unsafe_offset=1]
            _vm_sin = _vm_tbl[unsafe_offset=0]
            _vm_ok = (_vm_atan2 != 0) and (_vm_cos != 0) and (_vm_sin != 0)
        if _vm_ok:
            var _vfn_atan2 = Pointer(to=_vm_atan2).unsafe_bitcast[def(SIMD[DType.float64, 4], SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]]()[]
            var _vfn_cos = Pointer(to=_vm_cos).unsafe_bitcast[def(SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]]()[]
            var _vfn_sin = Pointer(to=_vm_sin).unsafe_bitcast[def(SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]]()[]
            while (i + 4) <= _s_stop_2:
                var lat1 = (lats.unsafe_load[width=4]((i + (-1))) * rad_factor)
                var lon1 = (lons.unsafe_load[width=4]((i + (-1))) * rad_factor)
                var lat2 = (lats.unsafe_load[width=4](i) * rad_factor)
                var lon2 = (lons.unsafe_load[width=4](i) * rad_factor)
                var dlat = (lat2 - lat1)
                var dlon = (lon2 - lon1)
                var half_dlat = (dlat * SIMD[DType.float64, 4](0.5))
                var half_dlon = (dlon * SIMD[DType.float64, 4](0.5))
                var sin_dlat = _vfn_sin(half_dlat)
                var sin_dlon = _vfn_sin(half_dlon)
                var a = ((sin_dlat * sin_dlat) + (((_vfn_cos(lat1) * _vfn_cos(lat2)) * sin_dlon) * sin_dlon))
                a = a.gt(SIMD[DType.float64, 4](1.0)).select(SIMD[DType.float64, 4](1.0), a)
                a = a.lt(SIMD[DType.float64, 4](0.0)).select(SIMD[DType.float64, 4](0.0), a)
                var c = (SIMD[DType.float64, 4](2.0) * _vfn_atan2(math.sqrt(a), math.sqrt((SIMD[DType.float64, 4](1.0) - a))))
                var _term_v_4 = (r * c)
                total_dist = _checked_add(total_dist, _term_v_4[0])
                total_dist = _checked_add(total_dist, _term_v_4[1])
                total_dist = _checked_add(total_dist, _term_v_4[2])
                total_dist = _checked_add(total_dist, _term_v_4[3])
                i += 4
        else:
            while (i + 4) <= _s_stop_2:
                var lat1 = (lats.unsafe_load[width=4]((i + (-1))) * rad_factor)
                var lon1 = (lons.unsafe_load[width=4]((i + (-1))) * rad_factor)
                var lat2 = (lats.unsafe_load[width=4](i) * rad_factor)
                var lon2 = (lons.unsafe_load[width=4](i) * rad_factor)
                var dlat = (lat2 - lat1)
                var dlon = (lon2 - lon1)
                var half_dlat = (dlat * SIMD[DType.float64, 4](0.5))
                var half_dlon = (dlon * SIMD[DType.float64, 4](0.5))
                var sin_dlat = math.sin(half_dlat)
                var sin_dlon = math.sin(half_dlon)
                var a = ((sin_dlat * sin_dlat) + (((math.cos(lat1) * math.cos(lat2)) * sin_dlon) * sin_dlon))
                a = a.gt(SIMD[DType.float64, 4](1.0)).select(SIMD[DType.float64, 4](1.0), a)
                a = a.lt(SIMD[DType.float64, 4](0.0)).select(SIMD[DType.float64, 4](0.0), a)
                var c = (SIMD[DType.float64, 4](2.0) * math.atan2(math.sqrt(a), math.sqrt((SIMD[DType.float64, 4](1.0) - a))))
                var _term_v_5 = (r * c)
                total_dist = _checked_add(total_dist, _term_v_5[0])
                total_dist = _checked_add(total_dist, _term_v_5[1])
                total_dist = _checked_add(total_dist, _term_v_5[2])
                total_dist = _checked_add(total_dist, _term_v_5[3])
                i += 4
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
        while i < _s_stop_2:
            var lat1: Float64 = _checked_mul(lats[unsafe_offset=(i - 1)], rad_factor)
            _hotloop_origin_np_lat1 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon1: Float64 = _checked_mul(lons[unsafe_offset=(i - 1)], rad_factor)
            _hotloop_origin_np_lon1 = (_np_lons or _hotloop_origin_np_rad_factor)
            var lat2: Float64 = _checked_mul(lats[unsafe_offset=i], rad_factor)
            _hotloop_origin_np_lat2 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon2: Float64 = _checked_mul(lons[unsafe_offset=i], rad_factor)
            _hotloop_origin_np_lon2 = (_np_lons or _hotloop_origin_np_rad_factor)
            var dlat: Float64 = _checked_sub(lat2, lat1)
            _hotloop_origin_np_dlat = (_hotloop_origin_np_lat2 or _hotloop_origin_np_lat1)
            var dlon: Float64 = _checked_sub(lon2, lon1)
            _hotloop_origin_np_dlon = (_hotloop_origin_np_lon2 or _hotloop_origin_np_lon1)
            var half_dlat: Float64 = _checked_mul(dlat, 0.5)
            _hotloop_origin_np_half_dlat = _hotloop_origin_np_dlat
            var half_dlon: Float64 = _checked_mul(dlon, 0.5)
            _hotloop_origin_np_half_dlon = _hotloop_origin_np_dlon
            var sin_dlat: Float64 = _checked_math_sin(_math_operand(half_dlat))
            _hotloop_origin_np_sin_dlat = False
            var sin_dlon: Float64 = _checked_math_sin(_math_operand(half_dlon))
            _hotloop_origin_np_sin_dlon = False
            var a: Float64 = _checked_add(_checked_mul(sin_dlat, sin_dlat), _checked_mul(_checked_mul(_checked_mul(_checked_math_cos(_math_operand(lat1)), _checked_math_cos(_math_operand(lat2))), sin_dlon), sin_dlon))
            _hotloop_origin_np_a = (_hotloop_origin_np_sin_dlat or _hotloop_origin_np_sin_dlon)
            if (a > 1.0):
                a = 1.0
                _hotloop_origin_np_a = False
            elif (a < 0.0):
                a = 0.0
                _hotloop_origin_np_a = False
            var c: Float64 = _checked_mul(2.0, _checked_math_atan2(_math_operand(_checked_sqrt(_math_operand(a))), _math_operand(_checked_sqrt(_math_operand(_checked_sub(1.0, a))))))
            _hotloop_origin_np_c = False
            total_dist = _checked_add(total_dist, _checked_mul(r, c))
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
            _hotloop_origin_np_total_dist = (_hotloop_origin_np_total_dist or (_hotloop_origin_np_r or _hotloop_origin_np_c))
            i += 1
    else:
        for i in range(_s_start_1, _s_stop_2):
            var lat1: Float64 = _checked_mul(lats[unsafe_offset=_checked_list_index((i - 1), _len_lats)], rad_factor)
            _hotloop_origin_np_lat1 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon1: Float64 = _checked_mul(lons[unsafe_offset=_checked_list_index((i - 1), _len_lons)], rad_factor)
            _hotloop_origin_np_lon1 = (_np_lons or _hotloop_origin_np_rad_factor)
            var lat2: Float64 = _checked_mul(lats[unsafe_offset=_checked_pos_list_index(i, _len_lats)], rad_factor)
            _hotloop_origin_np_lat2 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon2: Float64 = _checked_mul(lons[unsafe_offset=_checked_pos_list_index(i, _len_lons)], rad_factor)
            _hotloop_origin_np_lon2 = (_np_lons or _hotloop_origin_np_rad_factor)
            var dlat: Float64 = _checked_sub(lat2, lat1)
            _hotloop_origin_np_dlat = (_hotloop_origin_np_lat2 or _hotloop_origin_np_lat1)
            var dlon: Float64 = _checked_sub(lon2, lon1)
            _hotloop_origin_np_dlon = (_hotloop_origin_np_lon2 or _hotloop_origin_np_lon1)
            var half_dlat: Float64 = _checked_mul(dlat, 0.5)
            _hotloop_origin_np_half_dlat = _hotloop_origin_np_dlat
            var half_dlon: Float64 = _checked_mul(dlon, 0.5)
            _hotloop_origin_np_half_dlon = _hotloop_origin_np_dlon
            var sin_dlat: Float64 = _checked_math_sin(_math_operand(half_dlat))
            _hotloop_origin_np_sin_dlat = False
            var sin_dlon: Float64 = _checked_math_sin(_math_operand(half_dlon))
            _hotloop_origin_np_sin_dlon = False
            var a: Float64 = _checked_add(_checked_mul(sin_dlat, sin_dlat), _checked_mul(_checked_mul(_checked_mul(_checked_math_cos(_math_operand(lat1)), _checked_math_cos(_math_operand(lat2))), sin_dlon), sin_dlon))
            _hotloop_origin_np_a = (_hotloop_origin_np_sin_dlat or _hotloop_origin_np_sin_dlon)
            if (a > 1.0):
                a = 1.0
                _hotloop_origin_np_a = False
            elif (a < 0.0):
                a = 0.0
                _hotloop_origin_np_a = False
            var c: Float64 = _checked_mul(2.0, _checked_math_atan2(_math_operand(_checked_sqrt(_math_operand(a))), _math_operand(_checked_sqrt(_math_operand(_checked_sub(1.0, a))))))
            _hotloop_origin_np_c = False
            total_dist = _checked_add(total_dist, _checked_mul(r, c))
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
            _hotloop_origin_np_total_dist = (_hotloop_origin_np_total_dist or (_hotloop_origin_np_r or _hotloop_origin_np_c))
    return (total_dist, _hotloop_origin_0, _hotloop_origin_0_item, _hotloop_origin_np_total_dist)

def _sptr_accumulate_haversine_distance(lats: UnsafePointer[Float64, ImmUntrackedOrigin], _len_lats: Int, _stride_lats: Int, _np_lats: Bool, lons: UnsafePointer[Float64, ImmUntrackedOrigin], _len_lons: Int, _stride_lons: Int, _np_lons: Bool, _hl_vmath_ptr: Int = 0) raises -> Tuple[Float64, Int, Int, Bool]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var _hotloop_origin_np_a: Bool = False
    var _hotloop_origin_np_c: Bool = False
    var _hotloop_origin_np_dlat: Bool = False
    var _hotloop_origin_np_dlon: Bool = False
    var _hotloop_origin_np_half_dlat: Bool = False
    var _hotloop_origin_np_half_dlon: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_lat1: Bool = False
    var _hotloop_origin_np_lat2: Bool = False
    var _hotloop_origin_np_lon1: Bool = False
    var _hotloop_origin_np_lon2: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_r: Bool = False
    var _hotloop_origin_np_rad_factor: Bool = False
    var _hotloop_origin_np_sin_dlat: Bool = False
    var _hotloop_origin_np_sin_dlon: Bool = False
    var _hotloop_origin_np_total_dist: Bool = False
    var n: Int = _len_lats
    _hotloop_origin_np_n = False
    if (n <= 1):
        return (0.0, -2, 1, False)
    var total_dist: Float64 = 0.0
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 2
    _hotloop_origin_np_total_dist = False
    var r: Float64 = 6371.0
    _hotloop_origin_np_r = False
    var rad_factor: Float64 = 0.017453292519943295
    _hotloop_origin_np_rad_factor = False
    var _s_start_1: Int = 1
    var _s_stop_2: Int = n
    var _s_safe_3: Bool = (_s_start_1 >= 0)
    _s_safe_3 = _s_safe_3 and ((_s_start_1 + (-1)) >= 0)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_lats)
    _s_safe_3 = _s_safe_3 and ((_s_start_1 + (-1)) >= 0)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_lons)
    if _s_safe_3 and ((_s_stop_2 - _s_start_1) >= 4):
        var i: Int = _s_start_1
        var _vm_atan2: Int = 0
        var _vm_cos: Int = 0
        var _vm_sin: Int = 0
        var _vm_ok: Bool = False
        if _hl_vmath_ptr != 0:
            var _vm_tbl = Pointer(to=_hl_vmath_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
            _vm_atan2 = _vm_tbl[unsafe_offset=2]
            _vm_cos = _vm_tbl[unsafe_offset=1]
            _vm_sin = _vm_tbl[unsafe_offset=0]
            _vm_ok = (_vm_atan2 != 0) and (_vm_cos != 0) and (_vm_sin != 0)
        if _vm_ok:
            var _vfn_atan2 = Pointer(to=_vm_atan2).unsafe_bitcast[def(SIMD[DType.float64, 4], SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]]()[]
            var _vfn_cos = Pointer(to=_vm_cos).unsafe_bitcast[def(SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]]()[]
            var _vfn_sin = Pointer(to=_vm_sin).unsafe_bitcast[def(SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]]()[]
            while (i + 4) <= _s_stop_2:
                var lat1 = (_hl_gather4_f64(lats, (i + (-1)), _stride_lats) * rad_factor)
                var lon1 = (_hl_gather4_f64(lons, (i + (-1)), _stride_lons) * rad_factor)
                var lat2 = (_hl_gather4_f64(lats, i, _stride_lats) * rad_factor)
                var lon2 = (_hl_gather4_f64(lons, i, _stride_lons) * rad_factor)
                var dlat = (lat2 - lat1)
                var dlon = (lon2 - lon1)
                var half_dlat = (dlat * SIMD[DType.float64, 4](0.5))
                var half_dlon = (dlon * SIMD[DType.float64, 4](0.5))
                var sin_dlat = _vfn_sin(half_dlat)
                var sin_dlon = _vfn_sin(half_dlon)
                var a = ((sin_dlat * sin_dlat) + (((_vfn_cos(lat1) * _vfn_cos(lat2)) * sin_dlon) * sin_dlon))
                a = a.gt(SIMD[DType.float64, 4](1.0)).select(SIMD[DType.float64, 4](1.0), a)
                a = a.lt(SIMD[DType.float64, 4](0.0)).select(SIMD[DType.float64, 4](0.0), a)
                var c = (SIMD[DType.float64, 4](2.0) * _vfn_atan2(math.sqrt(a), math.sqrt((SIMD[DType.float64, 4](1.0) - a))))
                var _term_v_4 = (r * c)
                total_dist = _checked_add(total_dist, _term_v_4[0])
                total_dist = _checked_add(total_dist, _term_v_4[1])
                total_dist = _checked_add(total_dist, _term_v_4[2])
                total_dist = _checked_add(total_dist, _term_v_4[3])
                i += 4
        else:
            while (i + 4) <= _s_stop_2:
                var lat1 = (_hl_gather4_f64(lats, (i + (-1)), _stride_lats) * rad_factor)
                var lon1 = (_hl_gather4_f64(lons, (i + (-1)), _stride_lons) * rad_factor)
                var lat2 = (_hl_gather4_f64(lats, i, _stride_lats) * rad_factor)
                var lon2 = (_hl_gather4_f64(lons, i, _stride_lons) * rad_factor)
                var dlat = (lat2 - lat1)
                var dlon = (lon2 - lon1)
                var half_dlat = (dlat * SIMD[DType.float64, 4](0.5))
                var half_dlon = (dlon * SIMD[DType.float64, 4](0.5))
                var sin_dlat = math.sin(half_dlat)
                var sin_dlon = math.sin(half_dlon)
                var a = ((sin_dlat * sin_dlat) + (((math.cos(lat1) * math.cos(lat2)) * sin_dlon) * sin_dlon))
                a = a.gt(SIMD[DType.float64, 4](1.0)).select(SIMD[DType.float64, 4](1.0), a)
                a = a.lt(SIMD[DType.float64, 4](0.0)).select(SIMD[DType.float64, 4](0.0), a)
                var c = (SIMD[DType.float64, 4](2.0) * math.atan2(math.sqrt(a), math.sqrt((SIMD[DType.float64, 4](1.0) - a))))
                var _term_v_5 = (r * c)
                total_dist = _checked_add(total_dist, _term_v_5[0])
                total_dist = _checked_add(total_dist, _term_v_5[1])
                total_dist = _checked_add(total_dist, _term_v_5[2])
                total_dist = _checked_add(total_dist, _term_v_5[3])
                i += 4
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
        while i < _s_stop_2:
            var lat1: Float64 = _checked_mul(lats[unsafe_offset=((i - 1)) * _stride_lats], rad_factor)
            _hotloop_origin_np_lat1 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon1: Float64 = _checked_mul(lons[unsafe_offset=((i - 1)) * _stride_lons], rad_factor)
            _hotloop_origin_np_lon1 = (_np_lons or _hotloop_origin_np_rad_factor)
            var lat2: Float64 = _checked_mul(lats[unsafe_offset=(i) * _stride_lats], rad_factor)
            _hotloop_origin_np_lat2 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon2: Float64 = _checked_mul(lons[unsafe_offset=(i) * _stride_lons], rad_factor)
            _hotloop_origin_np_lon2 = (_np_lons or _hotloop_origin_np_rad_factor)
            var dlat: Float64 = _checked_sub(lat2, lat1)
            _hotloop_origin_np_dlat = (_hotloop_origin_np_lat2 or _hotloop_origin_np_lat1)
            var dlon: Float64 = _checked_sub(lon2, lon1)
            _hotloop_origin_np_dlon = (_hotloop_origin_np_lon2 or _hotloop_origin_np_lon1)
            var half_dlat: Float64 = _checked_mul(dlat, 0.5)
            _hotloop_origin_np_half_dlat = _hotloop_origin_np_dlat
            var half_dlon: Float64 = _checked_mul(dlon, 0.5)
            _hotloop_origin_np_half_dlon = _hotloop_origin_np_dlon
            var sin_dlat: Float64 = _checked_math_sin(_math_operand(half_dlat))
            _hotloop_origin_np_sin_dlat = False
            var sin_dlon: Float64 = _checked_math_sin(_math_operand(half_dlon))
            _hotloop_origin_np_sin_dlon = False
            var a: Float64 = _checked_add(_checked_mul(sin_dlat, sin_dlat), _checked_mul(_checked_mul(_checked_mul(_checked_math_cos(_math_operand(lat1)), _checked_math_cos(_math_operand(lat2))), sin_dlon), sin_dlon))
            _hotloop_origin_np_a = (_hotloop_origin_np_sin_dlat or _hotloop_origin_np_sin_dlon)
            if (a > 1.0):
                a = 1.0
                _hotloop_origin_np_a = False
            elif (a < 0.0):
                a = 0.0
                _hotloop_origin_np_a = False
            var c: Float64 = _checked_mul(2.0, _checked_math_atan2(_math_operand(_checked_sqrt(_math_operand(a))), _math_operand(_checked_sqrt(_math_operand(_checked_sub(1.0, a))))))
            _hotloop_origin_np_c = False
            total_dist = _checked_add(total_dist, _checked_mul(r, c))
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
            _hotloop_origin_np_total_dist = (_hotloop_origin_np_total_dist or (_hotloop_origin_np_r or _hotloop_origin_np_c))
            i += 1
    else:
        for i in range(_s_start_1, _s_stop_2):
            var lat1: Float64 = _checked_mul(lats[unsafe_offset=(_checked_list_index((i - 1), _len_lats)) * _stride_lats], rad_factor)
            _hotloop_origin_np_lat1 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon1: Float64 = _checked_mul(lons[unsafe_offset=(_checked_list_index((i - 1), _len_lons)) * _stride_lons], rad_factor)
            _hotloop_origin_np_lon1 = (_np_lons or _hotloop_origin_np_rad_factor)
            var lat2: Float64 = _checked_mul(lats[unsafe_offset=(_checked_pos_list_index(i, _len_lats)) * _stride_lats], rad_factor)
            _hotloop_origin_np_lat2 = (_np_lats or _hotloop_origin_np_rad_factor)
            var lon2: Float64 = _checked_mul(lons[unsafe_offset=(_checked_pos_list_index(i, _len_lons)) * _stride_lons], rad_factor)
            _hotloop_origin_np_lon2 = (_np_lons or _hotloop_origin_np_rad_factor)
            var dlat: Float64 = _checked_sub(lat2, lat1)
            _hotloop_origin_np_dlat = (_hotloop_origin_np_lat2 or _hotloop_origin_np_lat1)
            var dlon: Float64 = _checked_sub(lon2, lon1)
            _hotloop_origin_np_dlon = (_hotloop_origin_np_lon2 or _hotloop_origin_np_lon1)
            var half_dlat: Float64 = _checked_mul(dlat, 0.5)
            _hotloop_origin_np_half_dlat = _hotloop_origin_np_dlat
            var half_dlon: Float64 = _checked_mul(dlon, 0.5)
            _hotloop_origin_np_half_dlon = _hotloop_origin_np_dlon
            var sin_dlat: Float64 = _checked_math_sin(_math_operand(half_dlat))
            _hotloop_origin_np_sin_dlat = False
            var sin_dlon: Float64 = _checked_math_sin(_math_operand(half_dlon))
            _hotloop_origin_np_sin_dlon = False
            var a: Float64 = _checked_add(_checked_mul(sin_dlat, sin_dlat), _checked_mul(_checked_mul(_checked_mul(_checked_math_cos(_math_operand(lat1)), _checked_math_cos(_math_operand(lat2))), sin_dlon), sin_dlon))
            _hotloop_origin_np_a = (_hotloop_origin_np_sin_dlat or _hotloop_origin_np_sin_dlon)
            if (a > 1.0):
                a = 1.0
                _hotloop_origin_np_a = False
            elif (a < 0.0):
                a = 0.0
                _hotloop_origin_np_a = False
            var c: Float64 = _checked_mul(2.0, _checked_math_atan2(_math_operand(_checked_sqrt(_math_operand(a))), _math_operand(_checked_sqrt(_math_operand(_checked_sub(1.0, a))))))
            _hotloop_origin_np_c = False
            total_dist = _checked_add(total_dist, _checked_mul(r, c))
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
            _hotloop_origin_np_total_dist = (_hotloop_origin_np_total_dist or (_hotloop_origin_np_r or _hotloop_origin_np_c))
    return (total_dist, _hotloop_origin_0, _hotloop_origin_0_item, _hotloop_origin_np_total_dist)

def _native_accumulate_haversine_distance(lats: List[Float64], lons: List[Float64]) raises -> Float64:
    var n: Int = _len(lats)
    if (n <= 1):
        return 0.0
    var total_dist: Float64 = 0.0
    var r: Float64 = 6371.0
    var rad_factor: Float64 = 0.017453292519943295
    for i in range(1, n):
        var lat1: Float64 = _checked_mul(lats.unsafe_ptr()[unsafe_offset=(i - 1)], rad_factor)
        var lon1: Float64 = _checked_mul(lons[_checked_pos_list_index((i - 1), len(lons))], rad_factor)
        var lat2: Float64 = _checked_mul(lats.unsafe_ptr()[unsafe_offset=i], rad_factor)
        var lon2: Float64 = _checked_mul(lons[_checked_pos_list_index(i, len(lons))], rad_factor)
        var dlat: Float64 = _checked_sub(lat2, lat1)
        var dlon: Float64 = _checked_sub(lon2, lon1)
        var half_dlat: Float64 = _checked_mul(dlat, 0.5)
        var half_dlon: Float64 = _checked_mul(dlon, 0.5)
        var sin_dlat: Float64 = _checked_math_sin(_math_operand(half_dlat))
        var sin_dlon: Float64 = _checked_math_sin(_math_operand(half_dlon))
        var a: Float64 = _checked_add(_checked_mul(sin_dlat, sin_dlat), _checked_mul(_checked_mul(_checked_mul(_checked_math_cos(_math_operand(lat1)), _checked_math_cos(_math_operand(lat2))), sin_dlon), sin_dlon))
        if (a > 1.0):
            a = 1.0
        elif (a < 0.0):
            a = 0.0
        var c: Float64 = _checked_mul(2.0, _checked_math_atan2(_math_operand(_checked_sqrt(_math_operand(a))), _math_operand(_checked_sqrt(_math_operand(_checked_sub(1.0, a))))))
        total_dist = _checked_add(total_dist, _checked_mul(r, c))
    return total_dist

@always_inline
def _native_return_origin_accumulate_haversine_distance(lats: List[Float64], lons: List[Float64]) raises -> Tuple[Float64, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var n: Int = _len(lats)
    if (n <= 1):
        return (0.0, -2, 1)
    var total_dist: Float64 = 0.0
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 2
    var r: Float64 = 6371.0
    var rad_factor: Float64 = 0.017453292519943295
    for i in range(1, n):
        var lat1: Float64 = _checked_mul(lats.unsafe_ptr()[unsafe_offset=(i - 1)], rad_factor)
        var lon1: Float64 = _checked_mul(lons[_checked_pos_list_index((i - 1), len(lons))], rad_factor)
        var lat2: Float64 = _checked_mul(lats.unsafe_ptr()[unsafe_offset=i], rad_factor)
        var lon2: Float64 = _checked_mul(lons[_checked_pos_list_index(i, len(lons))], rad_factor)
        var dlat: Float64 = _checked_sub(lat2, lat1)
        var dlon: Float64 = _checked_sub(lon2, lon1)
        var half_dlat: Float64 = _checked_mul(dlat, 0.5)
        var half_dlon: Float64 = _checked_mul(dlon, 0.5)
        var sin_dlat: Float64 = _checked_math_sin(_math_operand(half_dlat))
        var sin_dlon: Float64 = _checked_math_sin(_math_operand(half_dlon))
        var a: Float64 = _checked_add(_checked_mul(sin_dlat, sin_dlat), _checked_mul(_checked_mul(_checked_mul(_checked_math_cos(_math_operand(lat1)), _checked_math_cos(_math_operand(lat2))), sin_dlon), sin_dlon))
        if (a > 1.0):
            a = 1.0
        elif (a < 0.0):
            a = 0.0
        var c: Float64 = _checked_mul(2.0, _checked_math_atan2(_math_operand(_checked_sqrt(_math_operand(a))), _math_operand(_checked_sqrt(_math_operand(_checked_sub(1.0, a))))))
        total_dist = _checked_add(total_dist, _checked_mul(r, c))
        _hotloop_origin_0 = -1
        _hotloop_origin_0_item = -1
    return (total_dist, _hotloop_origin_0, _hotloop_origin_0_item)
