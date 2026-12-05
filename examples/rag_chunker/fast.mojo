from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.collections import List
from std.ffi import c_int, external_call
from std.memory import Pointer, UnsafePointer, stack_allocation
from std.os import abort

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
def _checked_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: index out of range")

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
def _len(l: List[_PyStr]) -> Int:
    return len(l)

@always_inline
def _bytes_is_ascii(ptr: UnsafePointer[UInt8, _], n: Int) -> Bool:
    var acc = SIMD[DType.uint8, 32](0)
    var k = 0
    while k + 32 <= n:
        acc |= ptr.unsafe_load[width=32](k)
        k += 32
    if (acc.reduce_or() & 0x80) != 0:
        return False
    while k < n:
        if ptr[unsafe_offset=k] >= 128:
            return False
        k += 1
    return True

struct _PyStr(Sized, Copyable, Movable):
    var _s: String
    var _ext_ptr: Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]
    var _ext_len: Int
    var _py_len: Int
    var _cps: List[Codepoint]
    var _is_ascii: Bool

    @always_inline
    def __init__(out self, s: String):
        self._s = s
        self._ext_ptr = None
        self._ext_len = 0
        var n = self._s.byte_length()
        var raw = self._s.as_bytes()
        var is_ascii = _bytes_is_ascii(raw.unsafe_ptr(), n)
        self._is_ascii = is_ascii
        self._cps = List[Codepoint]()
        if not is_ascii:
            self._cps = List[Codepoint](capacity=n)
            for cp in self._s.codepoints():
                self._cps.append(cp)
            self._py_len = len(self._cps)
        else:
            self._py_len = n

    @always_inline
    def __init__(out self, ptr: UnsafePointer[UInt8, ImmUntrackedOrigin], byte_len: Int):
        self._s = String()
        self._ext_ptr = ptr
        self._ext_len = byte_len
        var is_ascii = _bytes_is_ascii(ptr, byte_len)
        self._is_ascii = is_ascii
        self._cps = List[Codepoint]()
        if not is_ascii:
            var sp = StringSlice(unsafe_from_utf8=Span(unsafe_ptr=ptr, length=byte_len))
            self._cps = List[Codepoint](capacity=byte_len)
            for cp in sp.codepoints():
                self._cps.append(cp)
            self._py_len = len(self._cps)
        else:
            self._py_len = byte_len

    @always_inline
    def __init__(out self, ptr: UnsafePointer[UInt8, ImmUntrackedOrigin], byte_len: Int, py_len: Int):
        self._s = String()
        self._ext_ptr = ptr
        self._ext_len = byte_len
        self._py_len = py_len
        var is_ascii = (byte_len == py_len)
        self._is_ascii = is_ascii
        self._cps = List[Codepoint]()
        if not is_ascii:
            var sp = StringSlice(unsafe_from_utf8=Span(unsafe_ptr=ptr, length=byte_len))
            self._cps = List[Codepoint](capacity=py_len)
            for cp in sp.codepoints():
                self._cps.append(cp)

    @always_inline
    def _byte_ptr(self) -> UnsafePointer[UInt8, ImmUntrackedOrigin]:
        if self._ext_ptr:
            return self._ext_ptr.unsafe_value()
        return self._s.as_bytes().unsafe_ptr().unsafe_origin_cast[ImmUntrackedOrigin]()

    @always_inline
    def _byte_at(self, i: Int) -> UInt8:
        if self._ext_ptr:
            return self._ext_ptr.unsafe_value()[unsafe_offset=i]
        return self._s.as_bytes()[i]

    @always_inline
    def _byte_len(self) -> Int:
        return self._ext_len if self._ext_ptr else self._s.byte_length()

    @always_inline
    def __len__(self) -> Int:
        return self._py_len

    @always_inline
    def to_string(self) -> String:
        if self._ext_ptr:
            return String(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len))
        return self._s

    @always_inline
    def __getitem__(self, idx: Int) raises -> String:
        return String(self.get_cp(idx))

    @always_inline
    def get_cp(self, idx: Int) raises -> Codepoint:
        var i = _checked_index(idx, len(self))
        if self._is_ascii:
            return Codepoint(self._byte_at(i))
        return self._cps[i]

    @always_inline
    def get_cp_unchecked(self, i: Int) -> Codepoint:
        if self._is_ascii:
            return Codepoint(self._byte_at(i))
        return self._cps[i]

    @always_inline
    def get_ord(self, idx: Int) raises -> Int:
        var i = _checked_index(idx, len(self))
        if self._is_ascii:
            return Int(self._byte_at(i))
        return Int(self._cps[i])

    @always_inline
    def get_ord_unchecked(self, i: Int) -> Int:
        if self._is_ascii:
            return Int(self._byte_at(i))
        return Int(self._cps[i])

    @always_inline
    def __getitem__(self, s: Slice) -> String:
        var n = len(self)
        var start = s.start.or_else(0)
        var end = s.end.or_else(n)
        if start < 0:
            start += n
        if end < 0:
            end += n
        var s_c = max(0, min(n, start))
        var e_c = max(0, min(n, end))
        if s_c >= e_c:
            return String()
        if self._is_ascii:
            if self._ext_ptr:
                return String(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value().unsafe_offset(s_c), length=e_c - s_c))
            return String(self._s[byte=s_c:e_c])
        var res = String()
        res.reserve_bytes((e_c - s_c) * 4)
        for k in range(s_c, e_c):
            res.write(self._cps[k])
        return res^

    @always_inline
    def eq_slice(self, start_in: Int, end_in: Int, lit: String) -> Bool:
        var n = len(self)
        var start = start_in + n if start_in < 0 else start_in
        var end = end_in + n if end_in < 0 else end_in
        var s_c = max(0, min(n, start))
        var e_c = max(0, min(n, end))
        if s_c >= e_c:
            return lit.byte_length() == 0
        if self._is_ascii:
            var lraw = lit.as_bytes()
            if (e_c - s_c) != len(lraw):
                return False
            if self._ext_ptr:
                var ptr = self._ext_ptr.unsafe_value()
                for k in range(len(lraw)):
                    if ptr[unsafe_offset=s_c + k] != lraw[k]:
                        return False
                return True
            var raw = self._s.as_bytes()
            for k in range(len(lraw)):
                if raw[s_c + k] != lraw[k]:
                    return False
            return True
        return self[s_c:e_c] == lit

    @always_inline
    def slice_step(self, has_start: Bool, start_val: Int, has_end: Bool, end_val: Int, step_val: Int) raises -> String:
        if step_val == 0:
            raise Error("HOTLOOP_VALUE_ERROR: slice step cannot be zero")
        var n = len(self)
        var s_c: Int
        var e_c: Int
        if step_val > 0:
            s_c = start_val if has_start else 0
            if s_c < 0:
                s_c += n
            s_c = max(0, min(n, s_c))
            e_c = end_val if has_end else n
            if e_c < 0:
                e_c += n
            e_c = max(0, min(n, e_c))
        else:
            s_c = start_val if has_start else (n - 1)
            if s_c < 0:
                s_c += n
            s_c = max(-1, min(n - 1, s_c))
            if has_end:
                e_c = end_val
                if e_c < 0:
                    e_c += n
                e_c = max(-1, min(n - 1, e_c))
            else:
                e_c = -1
        var res = String()
        if self._is_ascii:
            res.reserve_bytes(n)
            var k = s_c
            if step_val > 0:
                while k < e_c:
                    res.write(Codepoint(self._byte_at(k)))
                    if step_val >= e_c - k:
                        break
                    k += step_val
            else:
                while k > e_c:
                    res.write(Codepoint(self._byte_at(k)))
                    if step_val <= e_c - k:
                        break
                    k += step_val
        else:
            res.reserve_bytes(n * 4)
            var k = s_c
            if step_val > 0:
                while k < e_c:
                    res.write(self._cps[k])
                    if step_val >= e_c - k:
                        break
                    k += step_val
            else:
                while k > e_c:
                    res.write(self._cps[k])
                    if step_val <= e_c - k:
                        break
                    k += step_val
        return res^

    @always_inline
    def codepoints(self) -> List[Codepoint]:
        if self._is_ascii:
            var blen = self._byte_len()
            var out = List[Codepoint](capacity=blen)
            if self._ext_ptr:
                var sp = StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=blen))
                for cp in sp.codepoints():
                    out.append(cp)
            else:
                for cp in self._s.codepoints():
                    out.append(cp)
            return out^
        return self._cps.copy()

    @always_inline
    def startswith(self, prefix: String) -> Bool:
        if self._ext_ptr:
            return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len)).startswith(prefix)
        return self._s.startswith(prefix)

    @always_inline
    def startswith(self, prefix: _PyStr) -> Bool:
        return self.startswith(prefix.to_string())

    @always_inline
    def startswith(self, prefix: _ByteSpan) -> Bool:
        return self.startswith(prefix.to_string())

    @always_inline
    def startswith(self, prefix: String, start: Int) -> Bool:
        if self._is_ascii:
            if self._ext_ptr:
                return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len)).startswith(prefix, start)
            return self._s.startswith(prefix, start)
        return self[start:].startswith(prefix)

    @always_inline
    def startswith(self, prefix: String, start: Int, end: Int) -> Bool:
        if self._is_ascii:
            if self._ext_ptr:
                return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len)).startswith(prefix, start, end)
            return self._s.startswith(prefix, start, end)
        return self[start:end].startswith(prefix)

    @always_inline
    def endswith(self, suffix: String) -> Bool:
        if self._ext_ptr:
            return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len)).endswith(suffix)
        return self._s.endswith(suffix)

    @always_inline
    def endswith(self, suffix: _PyStr) -> Bool:
        return self.endswith(suffix.to_string())

    @always_inline
    def endswith(self, suffix: _ByteSpan) -> Bool:
        return self.endswith(suffix.to_string())

    @always_inline
    def endswith(self, suffix: String, start: Int) -> Bool:
        if self._is_ascii:
            if self._ext_ptr:
                return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len)).endswith(suffix, start)
            return self._s.endswith(suffix, start)
        return self[start:].endswith(suffix)

    @always_inline
    def endswith(self, suffix: String, start: Int, end: Int) -> Bool:
        if self._is_ascii:
            if self._ext_ptr:
                return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ext_ptr.unsafe_value(), length=self._ext_len)).endswith(suffix, start, end)
            return self._s.endswith(suffix, start, end)
        return self[start:end].endswith(suffix)

@always_inline
def _len(s: _PyStr) -> Int:
    return len(s)

@always_inline
def _raw_ob_type_addr(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=1]

@always_inline
def _raw_unicode_is_compact_ascii(raw_ptr: PyObjectPtr) -> Bool:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UInt8, ImmutAnyOrigin]]()[]
    return (Int(p[unsafe_offset=32]) & 0x7C) == 0x64

@always_inline
def _raw_unicode_compact_nonascii_kind(raw_ptr: PyObjectPtr) -> Int:
    var st = Int(Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UInt8, ImmutAnyOrigin]]()[][unsafe_offset=32])
    if (st & 0x60) == 0x20:
        return (st >> 2) & 7
    return 0

@always_inline
def _raw_compact_nonascii_bytes(raw_ptr: PyObjectPtr) -> UnsafePointer[UInt8, ImmUntrackedOrigin]:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    return p.unsafe_offset(56)

@always_inline
def _raw_ascii_len(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=2]

@always_inline
def _raw_ascii_bytes(raw_ptr: PyObjectPtr) -> UnsafePointer[UInt8, ImmUntrackedOrigin]:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    return p.unsafe_offset(40)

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
def _capi_unbox_pystr_ptr(p: PyObjectPtr, str_tp: Int) raises -> _PyStr:
    if _raw_ob_type_addr(p) != str_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    if _raw_unicode_is_compact_ascii(p):
        var alen = _raw_ascii_len(p)
        return _PyStr(_raw_ascii_bytes(p), alen, alen)
    var sz: Int = 0
    var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](p, Pointer(to=sz))
    if not cptr:
        external_call["PyErr_Clear", NoneType]()
        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    var py_len = external_call["PyUnicode_GetLength", Int](p)
    return _PyStr(cptr.unsafe_value(), sz, py_len)

@always_inline
def _capi_unbox_pystr(arg: PythonObject, str_tp: Int) raises -> _PyStr:
    return _capi_unbox_pystr_ptr(arg._obj_ptr, str_tp)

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

@always_inline
def _capi_init_unicode_uptr(
    p: PyObjectPtr,
    uraw_addr: Int,
    mut out_kind: Int,
    mut out_ptr: UnsafePointer[UInt8, ImmUntrackedOrigin],
) -> Int:
    if _raw_unicode_is_compact_ascii(p):
        out_kind = 1
        out_ptr = _raw_ascii_bytes(p)
        return _raw_ascii_len(p)
    var ck = _raw_unicode_compact_nonascii_kind(p)
    if ck == 1 or ck == 2 or ck == 4:
        out_kind = ck
        out_ptr = _raw_compact_nonascii_bytes(p)
        return _raw_ascii_len(p)
    if uraw_addr != 0:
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
        raise Error("MemoryError")
    for i in range(n):
        var el = external_call["PyLong_FromLong", PyObjectPtr](res[i])
        if not el:
            external_call["Py_DecRef", NoneType](py_list)
            raise Error("MemoryError")
        _ = external_call["PyList_SetItem", c_int](py_list, i, el)
    return py_list

@always_inline
def _capi_box_int_list(res: List[Int]) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_int_list_ptr(res))

struct _ByteSpan(Sized, ImplicitlyCopyable, Copyable, Movable):
    var _ptr: UnsafePointer[UInt8, ImmUntrackedOrigin]
    var _start: Int
    var _len: Int
    var _total_len: Int

    @always_inline
    def __init__(out self, ptr: UnsafePointer[UInt8, ImmUntrackedOrigin], start: Int, length: Int, total_len: Int):
        self._ptr = ptr
        self._start = start
        self._len = length
        self._total_len = total_len

    @always_inline
    def __len__(self) -> Int:
        return self._len

    @always_inline
    def get_ord_unchecked(self, i: Int) -> Int:
        return Int(self._ptr[unsafe_offset=self._start + i])

    @always_inline
    def get_ord(self, idx: Int) raises -> Int:
        var i = _checked_index(idx, self._len)
        return Int(self._ptr[unsafe_offset=self._start + i])

    @always_inline
    def get_cp_unchecked(self, i: Int) -> Codepoint:
        return Codepoint(self._ptr[unsafe_offset=self._start + i])

    @always_inline
    def get_cp(self, idx: Int) raises -> Codepoint:
        var i = _checked_index(idx, self._len)
        return Codepoint(self._ptr[unsafe_offset=self._start + i])

    @always_inline
    def subspan(self, start_in: Int, end_in: Int) -> _ByteSpan:
        var n = self._len
        var start = start_in + n if start_in < 0 else start_in
        var end = end_in + n if end_in < 0 else end_in
        var s_c = max(0, min(n, start))
        var e_c = max(0, min(n, end))
        var slen = max(0, e_c - s_c)
        return _ByteSpan(self._ptr, self._start + s_c, slen, self._total_len)

    @always_inline
    def eq_lit(self, start_in: Int, end_in: Int, lptr: UnsafePointer[UInt8, _], llen: Int) -> Bool:
        var n = self._len
        var start = start_in + n if start_in < 0 else start_in
        var end = end_in + n if end_in < 0 else end_in
        var s_c = max(0, min(n, start))
        var e_c = max(0, min(n, end))
        if s_c >= e_c:
            return llen == 0
        if (e_c - s_c) != llen:
            return False
        var base = self._start + s_c
        for k in range(llen):
            if self._ptr[unsafe_offset=base + k] != lptr[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def eq_lit_nonneg(self, start: Int, end: Int, lptr: UnsafePointer[UInt8, _], llen: Int) -> Bool:
        if end > self._len or (end - start) != llen:
            return False
        var base = self._start + start
        for k in range(llen):
            if self._ptr[unsafe_offset=base + k] != lptr[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def eq_slice(self, start_in: Int, end_in: Int, lit: String) -> Bool:
        return self.eq_lit(start_in, end_in, lit.as_bytes().unsafe_ptr(), lit.byte_length())

    @always_inline
    def codepoints(self) -> List[Codepoint]:
        var out = List[Codepoint](capacity=self._len)
        for k in range(self._len):
            out.append(Codepoint(self._ptr[unsafe_offset=self._start + k]))
        return out^

    @always_inline
    def startswith(self, prefix: String) -> Bool:
        var plen = prefix.byte_length()
        if plen > self._len:
            return False
        var p = prefix.as_bytes().unsafe_ptr()
        for k in range(plen):
            if self._ptr[unsafe_offset=self._start + k] != p[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def startswith(self, prefix: _ByteSpan) -> Bool:
        var plen = prefix._len
        if plen > self._len:
            return False
        for k in range(plen):
            if self._ptr[unsafe_offset=self._start + k] != prefix._ptr[unsafe_offset=prefix._start + k]:
                return False
        return True

    @always_inline
    def startswith(self, prefix: _PyStr) -> Bool:
        return self.startswith(prefix.to_string())

    @always_inline
    def endswith(self, suffix: String) -> Bool:
        var slen = suffix.byte_length()
        if slen > self._len:
            return False
        var p = suffix.as_bytes().unsafe_ptr()
        var off = self._start + self._len - slen
        for k in range(slen):
            if self._ptr[unsafe_offset=off + k] != p[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def endswith(self, suffix: _ByteSpan) -> Bool:
        var slen = suffix._len
        if slen > self._len:
            return False
        var off = self._start + self._len - slen
        for k in range(slen):
            if self._ptr[unsafe_offset=off + k] != suffix._ptr[unsafe_offset=suffix._start + k]:
                return False
        return True

    @always_inline
    def endswith(self, suffix: _PyStr) -> Bool:
        return self.endswith(suffix.to_string())

    @always_inline
    def to_string(self) -> String:
        if self._len <= 0:
            return String()
        return String(unsafe_from_utf8=Span(unsafe_ptr=self._ptr.unsafe_offset(self._start), length=self._len))

@always_inline
def _len(x: _ByteSpan) -> Int:
    return x._len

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
        var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
        var _fc_tp_bool_tp = types_ptr[unsafe_offset=2]
        var _fc_tp_str_tp = types_ptr[unsafe_offset=3]
        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
        var _fc_tp_array_tp = types_ptr[unsafe_offset=5]
        var _fc_tp_mv_tp = types_ptr[unsafe_offset=6]
        var _fc_tp_ndarray_tp = types_ptr[unsafe_offset=7]
        var _fc_tp_true_ptr = types_ptr[unsafe_offset=8]
        var text = _capi_check_str_ptr_raw(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var chunk_size = _capi_check_int_ptr(args_ptr[unsafe_offset=1], _fc_tp_int_tp)
        var chunk_overlap = _capi_check_int_ptr(args_ptr[unsafe_offset=2], _fc_tp_int_tp)
        return _native_chunk_document(text, chunk_size, chunk_overlap, types_ptr[unsafe_offset=10], types_ptr[unsafe_offset=11])
    except e:
        return _capi_set_err_out(e, err_out)

def _pywrap_chunk_document_offsets(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject, arg2: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 22)
    if _htp.valid:
        var text = _capi_unbox_pystr(arg0, _htp.str_tp)
        var chunk_size = _capi_check_int(arg1, _htp.int_tp)
        var chunk_overlap = _capi_check_int(arg2, _htp.int_tp)
        var _res = _native_chunk_document_offsets(text, chunk_size, chunk_overlap)
        return _capi_box_int_list(_res)
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "str")
    var text = _PyStr(String(py=_input0))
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
        var _fc_tp_float_tp = types_ptr[unsafe_offset=1]
        var _fc_tp_bool_tp = types_ptr[unsafe_offset=2]
        var _fc_tp_str_tp = types_ptr[unsafe_offset=3]
        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
        var _fc_tp_array_tp = types_ptr[unsafe_offset=5]
        var _fc_tp_mv_tp = types_ptr[unsafe_offset=6]
        var _fc_tp_ndarray_tp = types_ptr[unsafe_offset=7]
        var _fc_tp_true_ptr = types_ptr[unsafe_offset=8]
        var text = _capi_unbox_pystr_ptr(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var chunk_size = _capi_check_int_ptr(args_ptr[unsafe_offset=1], _fc_tp_int_tp)
        var chunk_overlap = _capi_check_int_ptr(args_ptr[unsafe_offset=2], _fc_tp_int_tp)
        var _res = _native_chunk_document_offsets(text, chunk_size, chunk_overlap)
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
    var _sl_st_chunks = stack_allocation[256, Int]()
    var _sl_hp_chunks = List[Int]()
    var _sl_cnt_chunks: Int = 0
    var n: Int = _py_len_text
    if ((n == 0) or (chunk_size <= 0)):
        var _slout_1: PyObjectPtr
        if _sl_cnt_chunks == 0:
            _slout_1 = _capi_empty_list_ptr()
        elif _sl_cnt_chunks <= 128:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
        else:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
            _ = _sl_hp_chunks
        return _slout_1
    var step: Int = _checked_sub(chunk_size, chunk_overlap)
    if (step <= 0):
        step = 1
    var start: Int = 0
    if _ukind_text == 1:
        while (start < n):
            var ideal_end: Int = _checked_add(start, chunk_size)
            if (ideal_end >= n):
                var _sls_4 = start
                var _sle_5 = n
                if _sle_5 > _py_len_text:
                    _sle_5 = _py_len_text
                if _sls_4 > _sle_5:
                    _sls_4 = _sle_5
                if _sl_cnt_chunks < 128:
                    var _slpos_6 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_6] = _sls_4
                    _sl_st_chunks[unsafe_offset=_slpos_6 + 1] = _sle_5
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_7 in range(256):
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
                var ch: Int = Int(_udata_text[unsafe_offset=idx])
                if ((ch == 32) or (ch == 10) or (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            var _slb_8 = _py_slice_clamp(start, end, _py_len_text)
            if _sl_cnt_chunks < 128:
                var _slpos_9 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_9] = _slb_8[0]
                _sl_st_chunks[unsafe_offset=_slpos_9 + 1] = _slb_8[1]
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_10 in range(256):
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
    elif _ukind_text == 2:
        while (start < n):
            var ideal_end: Int = _checked_add(start, chunk_size)
            if (ideal_end >= n):
                var _sls_12 = start
                var _sle_13 = n
                if _sle_13 > _py_len_text:
                    _sle_13 = _py_len_text
                if _sls_12 > _sle_13:
                    _sls_12 = _sle_13
                if _sl_cnt_chunks < 128:
                    var _slpos_14 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_14] = _sls_12
                    _sl_st_chunks[unsafe_offset=_slpos_14 + 1] = _sle_13
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_15 in range(256):
                            _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_15])
                    _sl_hp_chunks.append(_sls_12)
                    _sl_hp_chunks.append(_sle_13)
                _sl_cnt_chunks += 1
                break
            var lookback_limit: Int = _checked_sub(ideal_end, chunk_overlap)
            if (lookback_limit < start):
                lookback_limit = start
            var boundary: Int = -1
            var idx: Int = ideal_end
            while (idx > lookback_limit):
                var ch: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                if ((ch == 32) or (ch == 10) or (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            var _slb_16 = _py_slice_clamp(start, end, _py_len_text)
            if _sl_cnt_chunks < 128:
                var _slpos_17 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_17] = _slb_16[0]
                _sl_st_chunks[unsafe_offset=_slpos_17 + 1] = _slb_16[1]
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_18 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_18])
                _sl_hp_chunks.append(_slb_16[0])
                _sl_hp_chunks.append(_slb_16[1])
            _sl_cnt_chunks += 1
            var next_start: Int = _checked_sub(end, chunk_overlap)
            if (next_start <= start):
                next_start = _checked_add(start, step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    elif _ukind_text == 4:
        while (start < n):
            var ideal_end: Int = _checked_add(start, chunk_size)
            if (ideal_end >= n):
                var _sls_20 = start
                var _sle_21 = n
                if _sle_21 > _py_len_text:
                    _sle_21 = _py_len_text
                if _sls_20 > _sle_21:
                    _sls_20 = _sle_21
                if _sl_cnt_chunks < 128:
                    var _slpos_22 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_22] = _sls_20
                    _sl_st_chunks[unsafe_offset=_slpos_22 + 1] = _sle_21
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_23 in range(256):
                            _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_23])
                    _sl_hp_chunks.append(_sls_20)
                    _sl_hp_chunks.append(_sle_21)
                _sl_cnt_chunks += 1
                break
            var lookback_limit: Int = _checked_sub(ideal_end, chunk_overlap)
            if (lookback_limit < start):
                lookback_limit = start
            var boundary: Int = -1
            var idx: Int = ideal_end
            while (idx > lookback_limit):
                var ch: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                if ((ch == 32) or (ch == 10) or (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            var _slb_24 = _py_slice_clamp(start, end, _py_len_text)
            if _sl_cnt_chunks < 128:
                var _slpos_25 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_25] = _slb_24[0]
                _sl_st_chunks[unsafe_offset=_slpos_25 + 1] = _slb_24[1]
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_26 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_26])
                _sl_hp_chunks.append(_slb_24[0])
                _sl_hp_chunks.append(_slb_24[1])
            _sl_cnt_chunks += 1
            var next_start: Int = _checked_sub(end, chunk_overlap)
            if (next_start <= start):
                next_start = _checked_add(start, step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    else:
        while (start < n):
            var ideal_end: Int = _checked_add(start, chunk_size)
            if (ideal_end >= n):
                var _sls_28 = start
                var _sle_29 = n
                if _sle_29 > _py_len_text:
                    _sle_29 = _py_len_text
                if _sls_28 > _sle_29:
                    _sls_28 = _sle_29
                if _sl_cnt_chunks < 128:
                    var _slpos_30 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_30] = _sls_28
                    _sl_st_chunks[unsafe_offset=_slpos_30 + 1] = _sle_29
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_31 in range(256):
                            _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_31])
                    _sl_hp_chunks.append(_sls_28)
                    _sl_hp_chunks.append(_sle_29)
                _sl_cnt_chunks += 1
                break
            var lookback_limit: Int = _checked_sub(ideal_end, chunk_overlap)
            if (lookback_limit < start):
                lookback_limit = start
            var boundary: Int = -1
            var idx: Int = ideal_end
            if _ukind_text == 1:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text[unsafe_offset=idx])
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            elif _ukind_text == 2:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            elif _ukind_text == 4:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            else:
                while (idx > lookback_limit):
                    var ch: Int = _capi_read_char_uptr(text, idx, _ukind_text, _udata_text)
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            var _slb_32 = _py_slice_clamp(start, end, _py_len_text)
            if _sl_cnt_chunks < 128:
                var _slpos_33 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_33] = _slb_32[0]
                _sl_st_chunks[unsafe_offset=_slpos_33 + 1] = _slb_32[1]
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_34 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_34])
                _sl_hp_chunks.append(_slb_32[0])
                _sl_hp_chunks.append(_slb_32[1])
            _sl_cnt_chunks += 1
            var next_start: Int = _checked_sub(end, chunk_overlap)
            if (next_start <= start):
                next_start = _checked_add(start, step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    var _slout_35: PyObjectPtr
    if _sl_cnt_chunks == 0:
        _slout_35 = _capi_empty_list_ptr()
    elif _sl_cnt_chunks <= 128:
        _slout_35 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
    else:
        _slout_35 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
        _ = _sl_hp_chunks
    return _slout_35

@always_inline
def _native_chunk_document(text: PyObjectPtr, chunk_size: Int, chunk_overlap: Int, _hl_uraw: Int = 0, _hl_mat: Int = 0) raises -> PyObjectPtr:
    var _ukind_text: Int = 0
    var _dummy_u8_text: UInt8 = 0
    var _udata_text = Pointer(to=_dummy_u8_text).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]
    var _py_len_text: Int = _capi_init_unicode_uptr(text, _hl_uraw, _ukind_text, _udata_text)
    if ((chunk_size < -1099511627776) or (chunk_size > 1099511627776) or (chunk_overlap < -1099511627776) or (chunk_overlap > 1099511627776) or (_py_len_text > 1099511627776)):
        return _native_chunk_document_slow(text, chunk_size, chunk_overlap, _hl_uraw, _hl_mat)
    var _sl_st_chunks = stack_allocation[256, Int]()
    var _sl_hp_chunks = List[Int]()
    var _sl_cnt_chunks: Int = 0
    var n: Int = _py_len_text
    if ((n == 0) or (chunk_size <= 0)):
        var _slout_1: PyObjectPtr
        if _sl_cnt_chunks == 0:
            _slout_1 = _capi_empty_list_ptr()
        elif _sl_cnt_chunks <= 128:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
        else:
            _slout_1 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
            _ = _sl_hp_chunks
        return _slout_1
    var step: Int = (chunk_size - chunk_overlap)
    if (step <= 0):
        step = 1
    var start: Int = 0
    if _ukind_text == 1:
        while (start < n):
            var ideal_end: Int = (start + chunk_size)
            if (ideal_end >= n):
                if _sl_cnt_chunks < 128:
                    var _slpos_4 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_4] = start
                    _sl_st_chunks[unsafe_offset=_slpos_4 + 1] = n
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_5 in range(256):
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
            while (idx > lookback_limit):
                var ch: Int = Int(_udata_text[unsafe_offset=idx])
                if ((ch == 32) or (ch == 10) or (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            if _sl_cnt_chunks < 128:
                var _slpos_7 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_7] = start
                _sl_st_chunks[unsafe_offset=_slpos_7 + 1] = end
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_8 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_8])
                _sl_hp_chunks.append(start)
                _sl_hp_chunks.append(end)
            _sl_cnt_chunks += 1
            var next_start: Int = (end - chunk_overlap)
            if (next_start <= start):
                next_start = (start + step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    elif _ukind_text == 2:
        while (start < n):
            var ideal_end: Int = (start + chunk_size)
            if (ideal_end >= n):
                if _sl_cnt_chunks < 128:
                    var _slpos_10 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_10] = start
                    _sl_st_chunks[unsafe_offset=_slpos_10 + 1] = n
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_11 in range(256):
                            _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_11])
                    _sl_hp_chunks.append(start)
                    _sl_hp_chunks.append(n)
                _sl_cnt_chunks += 1
                break
            var lookback_limit: Int = (ideal_end - chunk_overlap)
            if (lookback_limit < start):
                lookback_limit = start
            var boundary: Int = -1
            var idx: Int = ideal_end
            while (idx > lookback_limit):
                var ch: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                if ((ch == 32) or (ch == 10) or (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            if _sl_cnt_chunks < 128:
                var _slpos_13 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_13] = start
                _sl_st_chunks[unsafe_offset=_slpos_13 + 1] = end
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_14 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_14])
                _sl_hp_chunks.append(start)
                _sl_hp_chunks.append(end)
            _sl_cnt_chunks += 1
            var next_start: Int = (end - chunk_overlap)
            if (next_start <= start):
                next_start = (start + step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    elif _ukind_text == 4:
        while (start < n):
            var ideal_end: Int = (start + chunk_size)
            if (ideal_end >= n):
                if _sl_cnt_chunks < 128:
                    var _slpos_16 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_16] = start
                    _sl_st_chunks[unsafe_offset=_slpos_16 + 1] = n
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_17 in range(256):
                            _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_17])
                    _sl_hp_chunks.append(start)
                    _sl_hp_chunks.append(n)
                _sl_cnt_chunks += 1
                break
            var lookback_limit: Int = (ideal_end - chunk_overlap)
            if (lookback_limit < start):
                lookback_limit = start
            var boundary: Int = -1
            var idx: Int = ideal_end
            while (idx > lookback_limit):
                var ch: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                if ((ch == 32) or (ch == 10) or (ch == 9)):
                    boundary = idx
                    break
                idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            if _sl_cnt_chunks < 128:
                var _slpos_19 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_19] = start
                _sl_st_chunks[unsafe_offset=_slpos_19 + 1] = end
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_20 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_20])
                _sl_hp_chunks.append(start)
                _sl_hp_chunks.append(end)
            _sl_cnt_chunks += 1
            var next_start: Int = (end - chunk_overlap)
            if (next_start <= start):
                next_start = (start + step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    else:
        while (start < n):
            var ideal_end: Int = (start + chunk_size)
            if (ideal_end >= n):
                if _sl_cnt_chunks < 128:
                    var _slpos_22 = _sl_cnt_chunks * 2
                    _sl_st_chunks[unsafe_offset=_slpos_22] = start
                    _sl_st_chunks[unsafe_offset=_slpos_22 + 1] = n
                else:
                    if _sl_cnt_chunks == 128:
                        _sl_hp_chunks.reserve(320)
                        for _slsp_23 in range(256):
                            _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_23])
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
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text[unsafe_offset=idx])
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            elif _ukind_text == 2:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt16]()[unsafe_offset=idx])
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            elif _ukind_text == 4:
                while (idx > lookback_limit):
                    var ch: Int = Int(_udata_text.unsafe_bitcast[UInt32]()[unsafe_offset=idx])
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            else:
                while (idx > lookback_limit):
                    var ch: Int = _capi_read_char_uptr(text, idx, _ukind_text, _udata_text)
                    if ((ch == 32) or (ch == 10) or (ch == 9)):
                        boundary = idx
                        break
                    idx -= 1
            var end: Int = ideal_end
            if (boundary > start):
                end = boundary
            if _sl_cnt_chunks < 128:
                var _slpos_25 = _sl_cnt_chunks * 2
                _sl_st_chunks[unsafe_offset=_slpos_25] = start
                _sl_st_chunks[unsafe_offset=_slpos_25 + 1] = end
            else:
                if _sl_cnt_chunks == 128:
                    _sl_hp_chunks.reserve(320)
                    for _slsp_26 in range(256):
                        _sl_hp_chunks.append(_sl_st_chunks[unsafe_offset=_slsp_26])
                _sl_hp_chunks.append(start)
                _sl_hp_chunks.append(end)
            _sl_cnt_chunks += 1
            var next_start: Int = (end - chunk_overlap)
            if (next_start <= start):
                next_start = (start + step)
                if (next_start <= start):
                    next_start = (start + 1)
            start = next_start
    var _slout_27: PyObjectPtr
    if _sl_cnt_chunks == 0:
        _slout_27 = _capi_empty_list_ptr()
    elif _sl_cnt_chunks <= 128:
        _slout_27 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_st_chunks, _hl_mat)
    else:
        _slout_27 = _capi_materialize_slice_list_1(text, _sl_cnt_chunks, _sl_hp_chunks.unsafe_ptr(), _hl_mat)
        _ = _sl_hp_chunks
    return _slout_27

@no_inline
def _native_chunk_document_offsets_slow(text: _PyStr, chunk_size: Int, chunk_overlap: Int) raises -> List[Int]:
    '\n    Computes [start_0, end_0, start_1, end_1, ...] offsets.\n    Returning paired integer offsets eliminates the per-chunk string object allocation\n    across the FFI boundary. Slices can be viewed or materialized in Python as text[s:e].\n    '
    var offsets: List[Int] = List[Int]()
    var n: Int = _len(text)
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
            var ch: Codepoint = text.get_cp_unchecked(idx)
            if ((Int(ch) == 32) or (Int(ch) == 10) or (Int(ch) == 9)):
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

def _native_chunk_document_offsets(text: _PyStr, chunk_size: Int, chunk_overlap: Int) raises -> List[Int]:
    if ((chunk_size < -1099511627776) or (chunk_size > 1099511627776) or (chunk_overlap < -1099511627776) or (chunk_overlap > 1099511627776) or (_len(text) > 1099511627776)):
        return _native_chunk_document_offsets_slow(text, chunk_size, chunk_overlap)
    '\n    Computes [start_0, end_0, start_1, end_1, ...] offsets.\n    Returning paired integer offsets eliminates the per-chunk string object allocation\n    across the FFI boundary. Slices can be viewed or materialized in Python as text[s:e].\n    '
    var offsets: List[Int] = List[Int]()
    var n: Int = _len(text)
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
        while (idx > lookback_limit):
            var ch: Codepoint = text.get_cp_unchecked(idx)
            if ((Int(ch) == 32) or (Int(ch) == 10) or (Int(ch) == 9)):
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
