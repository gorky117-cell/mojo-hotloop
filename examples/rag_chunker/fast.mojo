from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.bit import count_leading_zeros
from std.collections import List
from std.ffi import c_int, external_call
from std.memory import Pointer, UnsafePointer, bitcast, stack_allocation
from std.os import abort
from std.sys import llvm_intrinsic
from std.sys.info import CompilationTarget

# Checked Arithmetic and Error Signaling Helpers (Mojo 1.2.0)
@no_inline
def _raise_int_err(msg: StringLiteral) raises -> Int:
    raise Error(msg)

@no_inline
def _raise_pyobj_err(msg: StringLiteral) raises -> PyObjectPtr:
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
def _capi_check_str_ptr_raw(p: PyObjectPtr, str_tp: Int) raises -> PyObjectPtr:
    if _raw_ob_type_addr(p) != str_tp:
        return _raise_pyobj_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return p

@always_inline
def _capi_check_str_ptr(arg: PythonObject, str_tp: Int) raises -> PyObjectPtr:
    return _capi_check_str_ptr_raw(arg._obj_ptr, str_tp)

@no_inline
def _capi_init_unicode_uptr_fb(
    p: PyObjectPtr,
    mut out_kind: Int,
    mut out_ptr: UnsafePointer[UInt8, ImmUntrackedOrigin],
) -> Int:
    var ulen = external_call["PyUnicode_GetLength", Int](p)
    var utf8_sz: Int = 0
    var utf8_opt = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](p, Pointer(to=utf8_sz))
    if utf8_opt:
        if utf8_sz == ulen:
            out_kind = 1
            out_ptr = utf8_opt.unsafe_value()
            return ulen
    else:
        external_call["PyErr_Clear", NoneType]()
    out_kind = 0
    return ulen

@no_inline
def _capi_init_unicode_uptr_raw_fb(
    p: PyObjectPtr,
    uraw_addr: Int,
    mut out_kind: Int,
    mut out_ptr: UnsafePointer[UInt8, ImmUntrackedOrigin],
) -> Int:
    var fn_ptr = Pointer(to=uraw_addr).unsafe_bitcast[
        def(
            PyObjectPtr,
            Pointer[Int, MutAnyOrigin],
            Pointer[UnsafePointer[UInt8, ImmUntrackedOrigin], MutAnyOrigin],
        ) thin abi("C") -> Int
    ]()[]
    var meta = stack_allocation[1, Int]().unsafe_origin_cast[MutAnyOrigin]()
    var dslot = stack_allocation[1, UnsafePointer[UInt8, ImmUntrackedOrigin]]().unsafe_origin_cast[MutAnyOrigin]()
    var ulen = fn_ptr(p, meta, dslot)
    if ulen >= 0:
        out_kind = meta[unsafe_offset=0]
        out_ptr = dslot[unsafe_offset=0]
        return ulen
    return _capi_init_unicode_uptr_fb(p, out_kind, out_ptr)

@always_inline
def _capi_init_unicode_uptr(
    p: PyObjectPtr,
    uraw_addr: Int,
    mut out_kind: Int,
    mut out_ptr: UnsafePointer[UInt8, ImmUntrackedOrigin],
) -> Int:
    var pb = Pointer(to=p).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    var st = Int(pb[unsafe_offset=32])
    if (st & 0x20) != 0:
        var ck = (st >> 2) & 7
        if ck != 0:
            out_kind = ck
            out_ptr = pb.unsafe_offset(40 if (st & 0x40) != 0 else 56)
            return Pointer(to=p).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
    if uraw_addr != 0:
        return _capi_init_unicode_uptr_raw_fb(p, uraw_addr, out_kind, out_ptr)
    return _capi_init_unicode_uptr_fb(p, out_kind, out_ptr)

@always_inline
def _capi_read_char_uptr(
    p: PyObjectPtr,
    i: Int,
    ukind: Int,
    uptr: UnsafePointer[UInt8, ImmUntrackedOrigin],
) -> Int:
    if ukind == 1:
        return Int(uptr[unsafe_offset=i])
    if ukind == 2:
        return Int(uptr.unsafe_bitcast[UInt16]()[unsafe_offset=i])
    if ukind == 4:
        return Int(uptr.unsafe_bitcast[UInt32]()[unsafe_offset=i])
    return external_call["PyUnicode_ReadChar", Int](p, i)

@always_inline
def _py_slice_clamp(s_in: Int, e_in: Int, n: Int) -> Tuple[Int, Int]:
    var s = s_in + n if s_in < 0 else s_in
    var e = e_in + n if e_in < 0 else e_in
    if s < 0:
        s = 0
    elif s > n:
        s = n
    if e < 0:
        e = 0
    elif e > n:
        e = n
    if e < s:
        e = s
    return (s, e)

@always_inline
def _capi_push_slice_item(dst: PyObjectPtr, k: Int, src: PyObjectPtr, s: Int, e: Int) raises:
    var sub = external_call["PyUnicode_Substring", PyObjectPtr](src, s, e)
    if not sub:
        external_call["Py_DecRef", NoneType](dst)
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    var rc = external_call["PyList_SetItem", c_int](dst, k, sub)
    if rc != 0:
        external_call["Py_DecRef", NoneType](dst)
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")

@no_inline
def _capi_empty_list_ptr() raises -> PyObjectPtr:
    var out = external_call["PyList_New", PyObjectPtr](0)
    if not out:
        external_call["PyErr_Clear", NoneType]()
        return _raise_pyobj_err("MemoryError")
    return out

@no_inline
def _capi_materialize_slice_list_1_fb(
    src: PyObjectPtr,
    cnt: Int,
    buf: Pointer[Int, MutAnyOrigin],
) raises -> PyObjectPtr:
    var out = external_call["PyList_New", PyObjectPtr](cnt)
    if not out:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    for k in range(cnt):
        var off = k * 2
        _capi_push_slice_item(out, k, src, buf[unsafe_offset=off], buf[unsafe_offset=off + 1])
    return out

@always_inline
def _capi_materialize_slice_list_1(
    src: PyObjectPtr,
    cnt: Int,
    buf: Pointer[Int, _],
    mat_addr: Int = 0,
) raises -> PyObjectPtr:
    var mb = buf.unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin]()
    if mat_addr != 0:
        var fn_ptr = Pointer(to=mat_addr).unsafe_bitcast[
            def(PyObjectPtr, Int, Pointer[Int, MutAnyOrigin]) thin abi("C") -> PyObjectPtr
        ]()[]
        var out_c = fn_ptr(src, cnt, mb)
        if not out_c:
            return _raise_pyobj_err("MemoryError")
        return out_c
    return _capi_materialize_slice_list_1_fb(src, cnt, mb)

@always_inline
def _capi_box_int_list_ptr(res: List[Int]) raises -> PyObjectPtr:
    var n = len(res)
    var py_list = external_call["PyList_New", PyObjectPtr](n)
    if not py_list:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    if n > 0:
        var rptr = res.unsafe_ptr()
        var items = _raw_list_items(py_list).unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin]()
        for i in range(n):
            var el = external_call["PyLong_FromLong", PyObjectPtr](rptr[unsafe_offset=i])
            if not el:
                external_call["PyErr_Clear", NoneType]()
                external_call["Py_DecRef", NoneType](py_list)
                raise Error("MemoryError")
            items[unsafe_offset=i] = el
    return py_list

@always_inline
def _capi_box_int_list(res: List[Int]) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_int_list_ptr(res))

@always_inline
def _bw_find_last_lane32(m: SIMD[DType.bool, 32]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = m.select(SIMD[DType.int8, 32](-1), SIMD[DType.int8, 32](0))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_leading_zeros(mask))
    else:
        return Int(m.select(SIMD[DType.uint8, 32](31, 30, 29, 28, 27, 26, 25, 24, 23, 22, 21, 20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0), SIMD[DType.uint8, 32](32)).reduce_min())

@always_inline
def _bw_find_last_lane16_u8(m: SIMD[DType.bool, 16]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = bitcast[DType.int8, 32](m.select(SIMD[DType.int16, 16](-1), SIMD[DType.int16, 16](0)))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_leading_zeros(mask)) >> 1
    else:
        return Int(m.select(SIMD[DType.uint8, 16](15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0), SIMD[DType.uint8, 16](16)).reduce_min())

@always_inline
def _bw_find_last_lane16_u16(m: SIMD[DType.bool, 16]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = bitcast[DType.int8, 32](m.select(SIMD[DType.int16, 16](-1), SIMD[DType.int16, 16](0)))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_leading_zeros(mask)) >> 1
    else:
        return Int(m.select(SIMD[DType.uint8, 16](15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0), SIMD[DType.uint8, 16](16)).reduce_min())

@always_inline
def _bw_find_last_lane8_u32(m: SIMD[DType.bool, 8]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = bitcast[DType.int8, 32](m.select(SIMD[DType.int32, 8](-1), SIMD[DType.int32, 8](0)))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_leading_zeros(mask)) >> 2
    else:
        return Int(m.select(SIMD[DType.uint8, 8](7, 6, 5, 4, 3, 2, 1, 0), SIMD[DType.uint8, 8](8)).reduce_min())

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
        m.def_function[_pywrap_chunk_document]("chunk_document")
        m.def_function[_pywrap_chunk_document_offsets]("chunk_document_offsets")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_chunk_document(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject, arg2: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 22)
    if _htp.valid:
        var text = _capi_check_str_ptr(arg0, _htp.str_tp)
        var chunk_size = _capi_check_int(arg1, _htp.int_tp)
        var chunk_overlap = _capi_check_int(arg2, _htp.int_tp)
        return PythonObject(from_owned=_native_chunk_document(text, chunk_size, chunk_overlap))
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "str")
    var text = _input0._obj_ptr
    var _input1 = _guard.checked_argument(arg1, "int")
    var chunk_size = Int(py=_input1)
    var _input2 = _guard.checked_argument(arg2, "int")
    var chunk_overlap = Int(py=_input2)
    return PythonObject(from_owned=_native_chunk_document(text, chunk_size, chunk_overlap))

def _fc_chunk_document(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
        var _fc_tp_int_tp = types_ptr[unsafe_offset=0]
        var _fc_tp_str_tp = types_ptr[unsafe_offset=3]
        var text = _capi_check_str_ptr_raw(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var chunk_size = _capi_check_int_ptr(args_ptr[unsafe_offset=1], _fc_tp_int_tp)
        var chunk_overlap = _capi_check_int_ptr(args_ptr[unsafe_offset=2], _fc_tp_int_tp)
        return _native_chunk_document(text, chunk_size, chunk_overlap, types_ptr[unsafe_offset=10], types_ptr[unsafe_offset=11])
    except e:
        return _capi_set_err_out(e, err_out)

def _pywrap_chunk_document_offsets(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject, arg2: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 22)
    if _htp.valid:
        var text = _capi_check_str_ptr(arg0, _htp.str_tp)
        var chunk_size = _capi_check_int(arg1, _htp.int_tp)
        var chunk_overlap = _capi_check_int(arg2, _htp.int_tp)
        var _res = _native_chunk_document_offsets(text, chunk_size, chunk_overlap)
        return _capi_box_int_list(_res)
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "str")
    var text = _input0._obj_ptr
    var _input1 = _guard.checked_argument(arg1, "int")
    var chunk_size = Int(py=_input1)
    var _input2 = _guard.checked_argument(arg2, "int")
    var chunk_overlap = Int(py=_input2)
    var _res = _native_chunk_document_offsets(text, chunk_size, chunk_overlap)
    return _capi_box_int_list(_res)

def _fc_chunk_document_offsets(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
        var _fc_tp_int_tp = types_ptr[unsafe_offset=0]
        var _fc_tp_str_tp = types_ptr[unsafe_offset=3]
        var text = _capi_check_str_ptr_raw(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var chunk_size = _capi_check_int_ptr(args_ptr[unsafe_offset=1], _fc_tp_int_tp)
        var chunk_overlap = _capi_check_int_ptr(args_ptr[unsafe_offset=2], _fc_tp_int_tp)
        var _res = _native_chunk_document_offsets(text, chunk_size, chunk_overlap, types_ptr[unsafe_offset=10])
        return _capi_box_int_list_ptr(_res)
    except e:
        return _capi_set_err_out(e, err_out)

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"chunk_document":["len"],"chunk_document_offsets":["len"]},"calls":{"chunk_document":[],"chunk_document_offsets":[]},"canonical":[0,1,2,3,4,5,9,10,11,12,13,14,15,16,20,21],"codes":{"chunk_document":"9a60db27637725574c1e9d8ebdd9d6359a4790d2bb5413547fdd76d1a2ff485d","chunk_document_offsets":"c527696d069be1440496b455208f82734670b42312e8ecabfab19c09e6a5b769"},"constants":[["chunk_document",1],["chunk_document",1],["chunk_document",1],["chunk_document",2],["chunk_document",1],["chunk_document",3],["chunk_document",4],["chunk_document",5],["chunk_document",6],["chunk_document",2],["chunk_document",2],["chunk_document_offsets",1],["chunk_document_offsets",1],["chunk_document_offsets",1],["chunk_document_offsets",2],["chunk_document_offsets",1],["chunk_document_offsets",3],["chunk_document_offsets",4],["chunk_document_offsets",5],["chunk_document_offsets",6],["chunk_document_offsets",2],["chunk_document_offsets",2]],"math":{"chunk_document":[],"chunk_document_offsets":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_chunk_document
    caps['chunk_document'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    var _fv_1 = _fc_chunk_document_offsets
    caps['chunk_document_offsets'] = _capi_make_capsule(Pointer(to=_fv_1).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

@no_inline
def _native_chunk_document_slow(text: PyObjectPtr, chunk_size: Int, chunk_overlap: Int, _hl_uraw: Int = 0, _hl_mat: Int = 0) raises -> PyObjectPtr:
    var _ukind_text: Int = 0
    var _dummy_u8_text: UInt8 = 0
    var _udata_text = Pointer(to=_dummy_u8_text).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    var _py_len_text: Int = _capi_init_unicode_uptr(text, _hl_uraw, _ukind_text, _udata_text)
    var _sl_st_chunks = stack_allocation[512, Int]()
    var _sl_hp_chunks = List[Int]()
    var _sl_cnt_chunks: Int = 0
    var n: Int = _py_len_text
    if ((n == 0) or (chunk_size <= 0)):
        var _slout_1: PyObjectPtr
        if _sl_cnt_chunks == 0:
            _slout_1 = _capi_empty_list_ptr()
        elif _sl_cnt_chunks <= 256:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
        else:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
            _ = _sl_hp_chunks
        return _slout_1
    var step: Int = _checked_sub(chunk_size, chunk_overlap)
    if (step <= 0):
        step = 1
    var start: Int = 0
    while (start < n):
        var ideal_end: Int = _checked_add(start, chunk_size)
        if (ideal_end >= n):
            var _sls_4 = start
            var _sle_5 = n
            if _sle_5 > _py_len_text:
                _sle_5 = _py_len_text
            if _sls_4 > _sle_5:
                _sls_4 = _sle_5
            if _sl_cnt_chunks < 256:
                var _slpos_6 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_6] = _sls_4
                _sl_st_chunks[unsafe_offset=_slpos_6 + 1] = _sle_5
            else:
                if _sl_cnt_chunks == 256:
                    _sl_hp_chunks.reserve(576)
                    for _slsp_7 in range(512):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_7])
                _sl_hp_chunks.append(_sls_4)
                _sl_hp_chunks.append(_sle_5)
            _sl_cnt_chunks += 1
            break
        var lookback_limit: Int = _checked_sub(ideal_end, chunk_overlap)
        if (lookback_limit < start):
            lookback_limit = start
        var boundary: Int = -1
        var idx: Int = ideal_end
        while (idx > lookback_limit):
            var ch: Int = _capi_read_char_uptr(text, idx, _ukind_text, _udata_text)
            if ((ch == 32) | (ch == 10) | (ch == 9)):
                boundary = idx
                break
            idx -= 1
        var end: Int = ideal_end
        if (boundary > start):
            end = boundary
        var _slb_8 = _py_slice_clamp(start, end, _py_len_text)
        if _sl_cnt_chunks < 256:
            var _slpos_9 = _sl_cnt_chunks * 2
            _sl_st_chunks[unsafe_offset=_slpos_9] = _slb_8[0]
            _sl_st_chunks[unsafe_offset=_slpos_9 + 1] = _slb_8[1]
        else:
            if _sl_cnt_chunks == 256:
                _sl_hp_chunks.reserve(576)
                for _slsp_10 in range(512):
                    _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_10])
            _sl_hp_chunks.append(_slb_8[0])
            _sl_hp_chunks.append(_slb_8[1])
        _sl_cnt_chunks += 1
        var next_start: Int = _checked_sub(end, chunk_overlap)
        if (next_start <= start):
            next_start = _checked_add(start, step)
            if (next_start <= start):
                next_start = (start + 1)
        start = next_start
    var _slout_11: PyObjectPtr
    if _sl_cnt_chunks == 0:
        _slout_11 = _capi_empty_list_ptr()
    elif _sl_cnt_chunks <= 256:
        _slout_11 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
    else:
        _slout_11 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
        _ = _sl_hp_chunks
    return _slout_11

@always_inline
def _native_chunk_document(text: PyObjectPtr, chunk_size: Int, chunk_overlap: Int, _hl_uraw: Int = 0, _hl_mat: Int = 0) raises -> PyObjectPtr:
    var _ukind_text: Int = 0
    var _dummy_u8_text: UInt8 = 0
    var _udata_text = Pointer(to=_dummy_u8_text).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    var _py_len_text: Int = _capi_init_unicode_uptr(text, _hl_uraw, _ukind_text, _udata_text)
    if ((chunk_size < -1099511627776) or (chunk_size > 1099511627776) or (chunk_overlap < -1099511627776) or (chunk_overlap > 1099511627776) or (_py_len_text > 1099511627776)):
        return _native_chunk_document_slow(text, chunk_size, chunk_overlap, _hl_uraw, _hl_mat)
    var _sl_st_chunks = stack_allocation[512, Int]()
    var _sl_hp_chunks = List[Int]()
    var _sl_cnt_chunks: Int = 0
    var n: Int = _py_len_text
    if ((n == 0) or (chunk_size <= 0)):
        var _slout_1: PyObjectPtr
        if _sl_cnt_chunks == 0:
            _slout_1 = _capi_empty_list_ptr()
        elif _sl_cnt_chunks <= 256:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
        else:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
            _ = _sl_hp_chunks
        return _slout_1
    var step: Int = (chunk_size - chunk_overlap)
    if (step <= 0):
        step = 1
    var start: Int = 0
    while (start < n):
        var ideal_end: Int = (start + chunk_size)
        if (ideal_end >= n):
            if _sl_cnt_chunks < 256:
                var _slpos_4 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_4] = start
                _sl_st_chunks[unsafe_offset=_slpos_4 + 1] = n
            else:
                if _sl_cnt_chunks == 256:
                    _sl_hp_chunks.reserve(576)
                    for _slsp_5 in range(512):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_5])
                _sl_hp_chunks.append(start)
                _sl_hp_chunks.append(n)
            _sl_cnt_chunks += 1
            break
        var lookback_limit: Int = (ideal_end - chunk_overlap)
        if (lookback_limit < start):
            lookback_limit = start
        var boundary: Int = -1
        var idx: Int = ideal_end
        if _ukind_text == 1:
            var _bw_lb_6: Int = lookback_limit
            var _bw_brk_8: Bool = False
            if (idx < _py_len_text) and (_bw_lb_6 < _py_len_text):
                var _bw_min_7: Int = _bw_lb_6 + 1
                if (_bw_min_7 >= 0) and (idx >= _bw_min_7):
                    var _bw_peel_11: Int = 0
                    while (_bw_peel_11 < 8) and (idx >= _bw_min_7):
                        var _bw_pch_12: Int = Int(_udata_text[unsafe_offset=idx])
                        if ((_bw_pch_12 == 32) | (_bw_pch_12 == 10) | (_bw_pch_12 == 9)):
                            boundary = idx
                            _bw_brk_8 = True
                            break
                        idx -= 1
                        _bw_peel_11 += 1
                    while (not _bw_brk_8) and ((idx - _bw_min_7) >= 31):
                        var _bw_v_9 = _udata_text.unsafe_load[width=32](idx - 31)
                        var _bw_m_10 = _bw_v_9.eq(UInt8(32)) | _bw_v_9.eq(UInt8(10)) | _bw_v_9.eq(UInt8(9))
                        if any(_bw_m_10):
                            idx -= _bw_find_last_lane32(_bw_m_10)
                            boundary = idx
                            _bw_brk_8 = True
                            break
                        idx -= 32
                    if (not _bw_brk_8) and ((idx - _bw_min_7) >= 15):
                        var _bw_v16_13 = _udata_text.unsafe_load[width=16](idx - 15)
                        var _bw_m16_14 = _bw_v16_13.eq(UInt8(32)) | _bw_v16_13.eq(UInt8(10)) | _bw_v16_13.eq(UInt8(9))
                        if any(_bw_m16_14):
                            idx -= _bw_find_last_lane16_u8(_bw_m16_14)
                            boundary = idx
                            _bw_brk_8 = True
                        else:
                            idx -= 16
            if not _bw_brk_8:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text[unsafe_offset=idx])
                    if ((ch == 32) | (ch == 10) | (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
        elif _ukind_text == 2:
            var _bw_lb_15: Int = lookback_limit
            var _bw_brk_17: Bool = False
            if (idx < _py_len_text) and (_bw_lb_15 < _py_len_text):
                var _bw_min_16: Int = _bw_lb_15 + 1
                if (_bw_min_16 >= 0) and (idx >= _bw_min_16):
                    var _bw_peel_20: Int = 0
                    while (_bw_peel_20 < 8) and (idx >= _bw_min_16):
                        var _bw_pch_21: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                        if ((_bw_pch_21 == 32) | (_bw_pch_21 == 10) | (_bw_pch_21 == 9)):
                            boundary = idx
                            _bw_brk_17 = True
                            break
                        idx -= 1
                        _bw_peel_20 += 1
                    while (not _bw_brk_17) and ((idx - _bw_min_16) >= 15):
                        var _bw_v_18 = _udata_text.unsafe_bitcast[UInt16]().unsafe_load[width=16](idx - 15)
                        var _bw_m_19 = _bw_v_18.eq(UInt16(32)) | _bw_v_18.eq(UInt16(10)) | _bw_v_18.eq(UInt16(9))
                        if any(_bw_m_19):
                            idx -= _bw_find_last_lane16_u16(_bw_m_19)
                            boundary = idx
                            _bw_brk_17 = True
                            break
                        idx -= 16
            if not _bw_brk_17:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                    if ((ch == 32) | (ch == 10) | (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
        elif _ukind_text == 4:
            var _bw_lb_22: Int = lookback_limit
            var _bw_brk_24: Bool = False
            if (idx < _py_len_text) and (_bw_lb_22 < _py_len_text):
                var _bw_min_23: Int = _bw_lb_22 + 1
                if (_bw_min_23 >= 0) and (idx >= _bw_min_23):
                    var _bw_peel_27: Int = 0
                    while (_bw_peel_27 < 8) and (idx >= _bw_min_23):
                        var _bw_pch_28: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                        if ((_bw_pch_28 == 32) | (_bw_pch_28 == 10) | (_bw_pch_28 == 9)):
                            boundary = idx
                            _bw_brk_24 = True
                            break
                        idx -= 1
                        _bw_peel_27 += 1
                    while (not _bw_brk_24) and ((idx - _bw_min_23) >= 7):
                        var _bw_v_25 = _udata_text.unsafe_bitcast[UInt32]().unsafe_load[width=8](idx - 7)
                        var _bw_m_26 = _bw_v_25.eq(UInt32(32)) | _bw_v_25.eq(UInt32(10)) | _bw_v_25.eq(UInt32(9))
                        if any(_bw_m_26):
                            idx -= _bw_find_last_lane8_u32(_bw_m_26)
                            boundary = idx
                            _bw_brk_24 = True
                            break
                        idx -= 8
            if not _bw_brk_24:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                    if ((ch == 32) | (ch == 10) | (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
        else:
            while (idx > lookback_limit):
                var ch: Int = _capi_read_char_uptr(text, idx, _ukind_text, _udata_text)
                if ((ch == 32) | (ch == 10) | (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
        var end: Int = ideal_end
        if (boundary > start):
            end = boundary
        if _sl_cnt_chunks < 256:
            var _slpos_30 = _sl_cnt_chunks * 2
            _sl_st_chunks[unsafe_offset=_slpos_30] = start
            _sl_st_chunks[unsafe_offset=_slpos_30 + 1] = end
        else:
            if _sl_cnt_chunks == 256:
                _sl_hp_chunks.reserve(576)
                for _slsp_31 in range(512):
                    _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_31])
            _sl_hp_chunks.append(start)
            _sl_hp_chunks.append(end)
        _sl_cnt_chunks += 1
        var next_start: Int = (end - chunk_overlap)
        if (next_start <= start):
            next_start = (start + step)
            if (next_start <= start):
                next_start = (start + 1)
        start = next_start
    var _slout_32: PyObjectPtr
    if _sl_cnt_chunks == 0:
        _slout_32 = _capi_empty_list_ptr()
    elif _sl_cnt_chunks <= 256:
        _slout_32 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
    else:
        _slout_32 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
        _ = _sl_hp_chunks
    return _slout_32

@no_inline
def _native_chunk_document_offsets_slow(text: PyObjectPtr, chunk_size: Int, chunk_overlap: Int, _hl_uraw: Int = 0) raises -> List[Int]:
    var _ukind_text: Int = 0
    var _dummy_u8_text: UInt8 = 0
    var _udata_text = Pointer(to=_dummy_u8_text).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    var _py_len_text: Int = _capi_init_unicode_uptr(text, _hl_uraw, _ukind_text, _udata_text)
    '\n    Computes [start_0, end_0, start_1, end_1, ...] offsets.\n    Returning paired integer offsets eliminates the per-chunk string object allocation\n    across the FFI boundary. Slices can be viewed or materialized in Python as text[s:e].\n    '
    var offsets: List[Int] = List[Int]()
    var n: Int = _py_len_text
    if ((n == 0) or (chunk_size <= 0)):
        return offsets^
    var step: Int = _checked_sub(chunk_size, chunk_overlap)
    if (step <= 0):
        step = 1
    var start: Int = 0
    while (start < n):
        var ideal_end: Int = _checked_add(start, chunk_size)
        if (ideal_end >= n):
            offsets.append(start)
            offsets.append(n)
            break
        var lookback_limit: Int = _checked_sub(ideal_end, chunk_overlap)
        if (lookback_limit < start):
            lookback_limit = start
        var boundary: Int = -1
        var idx: Int = ideal_end
        while (idx > lookback_limit):
            var ch: Int = _capi_read_char_uptr(text, idx, _ukind_text, _udata_text)
            if ((ch == 32) | (ch == 10) | (ch == 9)):
                boundary = idx
                break
            idx -= 1
        var end: Int = ideal_end
        if (boundary > start):
            end = boundary
        offsets.append(start)
        offsets.append(end)
        var next_start: Int = _checked_sub(end, chunk_overlap)
        if (next_start <= start):
            next_start = _checked_add(start, step)
            if (next_start <= start):
                next_start = (start + 1)
        start = next_start
    return offsets^

def _native_chunk_document_offsets(text: PyObjectPtr, chunk_size: Int, chunk_overlap: Int, _hl_uraw: Int = 0) raises -> List[Int]:
    var _ukind_text: Int = 0
    var _dummy_u8_text: UInt8 = 0
    var _udata_text = Pointer(to=_dummy_u8_text).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    var _py_len_text: Int = _capi_init_unicode_uptr(text, _hl_uraw, _ukind_text, _udata_text)
    if ((chunk_size < -1099511627776) or (chunk_size > 1099511627776) or (chunk_overlap < -1099511627776) or (chunk_overlap > 1099511627776) or (_py_len_text > 1099511627776)):
        return _native_chunk_document_offsets_slow(text, chunk_size, chunk_overlap, _hl_uraw)
    '\n    Computes [start_0, end_0, start_1, end_1, ...] offsets.\n    Returning paired integer offsets eliminates the per-chunk string object allocation\n    across the FFI boundary. Slices can be viewed or materialized in Python as text[s:e].\n    '
    var offsets: List[Int] = List[Int]()
    var n: Int = _py_len_text
    if ((n == 0) or (chunk_size <= 0)):
        return offsets^
    var step: Int = (chunk_size - chunk_overlap)
    if (step <= 0):
        step = 1
    var start: Int = 0
    while (start < n):
        var ideal_end: Int = (start + chunk_size)
        if (ideal_end >= n):
            offsets.append(start)
            offsets.append(n)
            break
        var lookback_limit: Int = (ideal_end - chunk_overlap)
        if (lookback_limit < start):
            lookback_limit = start
        var boundary: Int = -1
        var idx: Int = ideal_end
        if _ukind_text == 1:
            var _bw_lb_1: Int = lookback_limit
            var _bw_brk_3: Bool = False
            if (idx < _py_len_text) and (_bw_lb_1 < _py_len_text):
                var _bw_min_2: Int = _bw_lb_1 + 1
                if (_bw_min_2 >= 0) and (idx >= _bw_min_2):
                    var _bw_peel_6: Int = 0
                    while (_bw_peel_6 < 8) and (idx >= _bw_min_2):
                        var _bw_pch_7: Int = Int(_udata_text[unsafe_offset=idx])
                        if ((_bw_pch_7 == 32) | (_bw_pch_7 == 10) | (_bw_pch_7 == 9)):
                            boundary = idx
                            _bw_brk_3 = True
                            break
                        idx -= 1
                        _bw_peel_6 += 1
                    while (not _bw_brk_3) and ((idx - _bw_min_2) >= 31):
                        var _bw_v_4 = _udata_text.unsafe_load[width=32](idx - 31)
                        var _bw_m_5 = _bw_v_4.eq(UInt8(32)) | _bw_v_4.eq(UInt8(10)) | _bw_v_4.eq(UInt8(9))
                        if any(_bw_m_5):
                            idx -= _bw_find_last_lane32(_bw_m_5)
                            boundary = idx
                            _bw_brk_3 = True
                            break
                        idx -= 32
                    if (not _bw_brk_3) and ((idx - _bw_min_2) >= 15):
                        var _bw_v16_8 = _udata_text.unsafe_load[width=16](idx - 15)
                        var _bw_m16_9 = _bw_v16_8.eq(UInt8(32)) | _bw_v16_8.eq(UInt8(10)) | _bw_v16_8.eq(UInt8(9))
                        if any(_bw_m16_9):
                            idx -= _bw_find_last_lane16_u8(_bw_m16_9)
                            boundary = idx
                            _bw_brk_3 = True
                        else:
                            idx -= 16
            if not _bw_brk_3:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text[unsafe_offset=idx])
                    if ((ch == 32) | (ch == 10) | (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
        elif _ukind_text == 2:
            var _bw_lb_10: Int = lookback_limit
            var _bw_brk_12: Bool = False
            if (idx < _py_len_text) and (_bw_lb_10 < _py_len_text):
                var _bw_min_11: Int = _bw_lb_10 + 1
                if (_bw_min_11 >= 0) and (idx >= _bw_min_11):
                    var _bw_peel_15: Int = 0
                    while (_bw_peel_15 < 8) and (idx >= _bw_min_11):
                        var _bw_pch_16: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                        if ((_bw_pch_16 == 32) | (_bw_pch_16 == 10) | (_bw_pch_16 == 9)):
                            boundary = idx
                            _bw_brk_12 = True
                            break
                        idx -= 1
                        _bw_peel_15 += 1
                    while (not _bw_brk_12) and ((idx - _bw_min_11) >= 15):
                        var _bw_v_13 = _udata_text.unsafe_bitcast[UInt16]().unsafe_load[width=16](idx - 15)
                        var _bw_m_14 = _bw_v_13.eq(UInt16(32)) | _bw_v_13.eq(UInt16(10)) | _bw_v_13.eq(UInt16(9))
                        if any(_bw_m_14):
                            idx -= _bw_find_last_lane16_u16(_bw_m_14)
                            boundary = idx
                            _bw_brk_12 = True
                            break
                        idx -= 16
            if not _bw_brk_12:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                    if ((ch == 32) | (ch == 10) | (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
        elif _ukind_text == 4:
            var _bw_lb_17: Int = lookback_limit
            var _bw_brk_19: Bool = False
            if (idx < _py_len_text) and (_bw_lb_17 < _py_len_text):
                var _bw_min_18: Int = _bw_lb_17 + 1
                if (_bw_min_18 >= 0) and (idx >= _bw_min_18):
                    var _bw_peel_22: Int = 0
                    while (_bw_peel_22 < 8) and (idx >= _bw_min_18):
                        var _bw_pch_23: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                        if ((_bw_pch_23 == 32) | (_bw_pch_23 == 10) | (_bw_pch_23 == 9)):
                            boundary = idx
                            _bw_brk_19 = True
                            break
                        idx -= 1
                        _bw_peel_22 += 1
                    while (not _bw_brk_19) and ((idx - _bw_min_18) >= 7):
                        var _bw_v_20 = _udata_text.unsafe_bitcast[UInt32]().unsafe_load[width=8](idx - 7)
                        var _bw_m_21 = _bw_v_20.eq(UInt32(32)) | _bw_v_20.eq(UInt32(10)) | _bw_v_20.eq(UInt32(9))
                        if any(_bw_m_21):
                            idx -= _bw_find_last_lane8_u32(_bw_m_21)
                            boundary = idx
                            _bw_brk_19 = True
                            break
                        idx -= 8
            if not _bw_brk_19:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                    if ((ch == 32) | (ch == 10) | (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
        else:
            while (idx > lookback_limit):
                var ch: Int = _capi_read_char_uptr(text, idx, _ukind_text, _udata_text)
                if ((ch == 32) | (ch == 10) | (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
        var end: Int = ideal_end
        if (boundary > start):
            end = boundary
        offsets.append(start)
        offsets.append(end)
        var next_start: Int = (end - chunk_overlap)
        if (next_start <= start):
            next_start = (start + step)
            if (next_start <= start):
                next_start = (start + 1)
        start = next_start
    return offsets^
