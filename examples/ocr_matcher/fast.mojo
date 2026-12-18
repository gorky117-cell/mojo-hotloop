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
def _checked_neg(a: Int) raises -> Int:
    if a == -9223372036854775808:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer negation overflow")
    return -a

@always_inline
def _checked_neg(a: Float64) -> Float64:
    return -a

@always_inline
def _checked_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: index out of range")

@always_inline
def _checked_list_assignment_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: list assignment index out of range")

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

struct _StrView(Sized, ImplicitlyCopyable, Copyable, Movable):
    var _ptr: UnsafePointer[UInt8, ImmUntrackedOrigin]
    var _blen: Int
    var _cplen: Int

    @always_inline
    def __init__(out self, ptr: UnsafePointer[UInt8, ImmUntrackedOrigin], blen: Int, cplen: Int):
        self._ptr = ptr
        self._blen = blen
        self._cplen = cplen

    @always_inline
    def __len__(self) -> Int:
        return self._cplen

    @always_inline
    def to_string(self) -> String:
        if self._blen <= 0:
            return String()
        return String(unsafe_from_utf8=Span(unsafe_ptr=self._ptr, length=self._blen))

    @always_inline
    def as_slice(self) -> StringSlice[ImmUntrackedOrigin]:
        return StringSlice(unsafe_from_utf8=Span(unsafe_ptr=self._ptr, length=self._blen))

    @always_inline
    def startswith_lit(self, lptr: UnsafePointer[UInt8, _], plen: Int) -> Bool:
        if plen > self._blen:
            return False
        for k in range(plen):
            if self._ptr[unsafe_offset=k] != lptr[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def startswith(self, prefix: String) -> Bool:
        return self.startswith_lit(prefix.as_bytes().unsafe_ptr(), prefix.byte_length())

    @always_inline
    def startswith(self, prefix: _StrView) -> Bool:
        return self.startswith_lit(prefix._ptr, prefix._blen)

    @always_inline
    def endswith_lit(self, lptr: UnsafePointer[UInt8, _], slen: Int) -> Bool:
        if slen > self._blen:
            return False
        var off = self._blen - slen
        for k in range(slen):
            if self._ptr[unsafe_offset=off + k] != lptr[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def endswith(self, suffix: String) -> Bool:
        return self.endswith_lit(suffix.as_bytes().unsafe_ptr(), suffix.byte_length())

    @always_inline
    def endswith(self, suffix: _StrView) -> Bool:
        return self.endswith_lit(suffix._ptr, suffix._blen)

    @always_inline
    def eq_lit(self, lptr: UnsafePointer[UInt8, _], llen: Int) -> Bool:
        if self._blen != llen:
            return False
        for k in range(llen):
            if self._ptr[unsafe_offset=k] != lptr[unsafe_offset=k]:
                return False
        return True

    @always_inline
    def eq_slice(self, other: StringSlice) -> Bool:
        var res = self.eq_lit(other.unsafe_ptr(), other.byte_length())
        _ = other
        return res

    @always_inline
    def __eq__(self, other: _StrView) -> Bool:
        return self.eq_lit(other._ptr, other._blen)

    @always_inline
    def __ne__(self, other: _StrView) -> Bool:
        return not self.eq_lit(other._ptr, other._blen)

    @always_inline
    def __eq__(self, other: String) -> Bool:
        return self.eq_lit(other.as_bytes().unsafe_ptr(), other.byte_length())

    @always_inline
    def __ne__(self, other: String) -> Bool:
        return not self.eq_lit(other.as_bytes().unsafe_ptr(), other.byte_length())

@always_inline
def _len(s: _StrView) -> Int:
    return s._cplen

struct _PyListStrView(Sized, Copyable, Movable):
    var _items: UnsafePointer[PyObjectPtr, ImmUntrackedOrigin]
    var _len: Int

    @always_inline
    def __init__(out self, items: UnsafePointer[PyObjectPtr, ImmUntrackedOrigin], length: Int):
        self._items = items
        self._len = length

    @always_inline
    def __len__(self) -> Int:
        return self._len

    @no_inline
    @staticmethod
    def _nonascii_sv(item: PyObjectPtr) raises -> _StrView:
        var sz: Int = 0
        var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
        if not cptr:
            external_call["PyErr_Clear", NoneType]()
            raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
        var py_len = external_call["PyUnicode_GetLength", Int](item)
        return _StrView(cptr.unsafe_value(), sz, py_len)

    @always_inline
    def __getitem__(self, idx: Int) raises -> _StrView:
        var item = self._items[unsafe_offset=idx]
        if _raw_unicode_is_compact_ascii(item):
            var alen = _raw_ascii_len(item)
            return _StrView(_raw_ascii_bytes(item), alen, alen)
        return Self._nonascii_sv(item)

    @always_inline
    def get_pystr(self, idx: Int) raises -> _PyStr:
        var item = self._items[unsafe_offset=idx]
        if _raw_unicode_is_compact_ascii(item):
            var alen = _raw_ascii_len(item)
            return _PyStr(_raw_ascii_bytes(item), alen, alen)
        var sz: Int = 0
        var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
        if not cptr:
            external_call["PyErr_Clear", NoneType]()
            raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
        var py_len = external_call["PyUnicode_GetLength", Int](item)
        return _PyStr(cptr.unsafe_value(), sz, py_len)

@always_inline
def _len(v: _PyListStrView) -> Int:
    return v._len

@always_inline
def _len(l: List[_StrView]) -> Int:
    return len(l)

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
def _raw_list_size(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=2]

@always_inline
def _raw_list_items(raw_ptr: PyObjectPtr) -> UnsafePointer[PyObjectPtr, ImmutAnyOrigin]:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UnsafePointer[PyObjectPtr, ImmutAnyOrigin], ImmutAnyOrigin]]()[]
    return p[unsafe_offset=3]

@always_inline
def _raw_unicode_is_compact_ascii(raw_ptr: PyObjectPtr) -> Bool:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[UInt8, ImmutAnyOrigin]]()[]
    return (Int(p[unsafe_offset=32]) & 0x7C) == 0x64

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

@no_inline
def _capi_sv_nonascii_ptr(p: PyObjectPtr) raises -> _StrView:
    var sz: Int = 0
    var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](p, Pointer(to=sz))
    if not cptr:
        external_call["PyErr_Clear", NoneType]()
        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    var py_len = external_call["PyUnicode_GetLength", Int](p)
    return _StrView(cptr.unsafe_value(), sz, py_len)

@always_inline
def _capi_unbox_strview_ptr(p: PyObjectPtr, str_tp: Int) raises -> _StrView:
    if _raw_ob_type_addr(p) != str_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    if _raw_unicode_is_compact_ascii(p):
        var alen = _raw_ascii_len(p)
        return _StrView(_raw_ascii_bytes(p), alen, alen)
    return _capi_sv_nonascii_ptr(p)

@always_inline
def _capi_unbox_strview(arg: PythonObject, str_tp: Int) raises -> _StrView:
    return _capi_unbox_strview_ptr(arg._obj_ptr, str_tp)

@always_inline
def _capi_unbox_strview_list_ptr(p: PyObjectPtr, list_tp: Int, str_tp: Int) raises -> _PyListStrView:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    var items = _raw_list_items(p)
    for i in range(n):
        var item = items[unsafe_offset=i]
        if _raw_ob_type_addr(item) != str_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        if not _raw_unicode_is_compact_ascii(item):
            var sz: Int = 0
            var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
            if not cptr:
                external_call["PyErr_Clear", NoneType]()
                raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    return _PyListStrView(items.unsafe_origin_cast[ImmUntrackedOrigin](), n)

@always_inline
def _capi_unbox_strview_list(arg: PythonObject, list_tp: Int, str_tp: Int) raises -> _PyListStrView:
    return _capi_unbox_strview_list_ptr(arg._obj_ptr, list_tp, str_tp)

@always_inline
def _capi_unbox_strview_list_fb(arg: PythonObject) raises -> _PyListStrView:
    var p = arg._obj_ptr
    var n = _raw_list_size(p)
    var items = _raw_list_items(p)
    for i in range(n):
        var item = items[unsafe_offset=i]
        if not _raw_unicode_is_compact_ascii(item):
            var sz: Int = 0
            var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
            if not cptr:
                external_call["PyErr_Clear", NoneType]()
                raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    return _PyListStrView(items.unsafe_origin_cast[ImmUntrackedOrigin](), n)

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
    def subspan_nonneg(self, start: Int, end: Int) -> _ByteSpan:
        var n = self._len
        var s_c = min(n, start)
        var e_c = min(n, end)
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
        m.def_function[_pywrap_find_closest_match]("find_closest_match")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_find_closest_match(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject, arg2: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 23)
    if _htp.valid:
        var query = _capi_unbox_strview(arg0, _htp.str_tp)
        var candidates = _capi_unbox_strview_list(arg1, _htp.list_tp, _htp.str_tp)
        var max_distance = _capi_check_int(arg2, _htp.int_tp)
        var _hotloop_origin_result = _native_return_origin_find_closest_match(query, candidates, max_distance)
        if _hotloop_origin_result[1] == -2:
            return _hotloop_origin_context[_hotloop_origin_result[2]]
        var _res = _hotloop_origin_result[0]
        return PythonObject(_res)
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "str")
    var _leg_svsz_query: Int = 0
    var _leg_svcptr_query = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](_input0._obj_ptr, Pointer(to=_leg_svsz_query))
    if not _leg_svcptr_query:
        external_call["PyErr_Clear", NoneType]()
        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    var _leg_svcp_query = external_call["PyUnicode_GetLength", Int](_input0._obj_ptr)
    var query = _StrView(_leg_svcptr_query.unsafe_value(), _leg_svsz_query, _leg_svcp_query)
    var _input1 = _guard.checked_argument(arg1, "list[str]")
    var candidates = _capi_unbox_strview_list_fb(_input1)
    var _input2 = _guard.checked_argument(arg2, "int")
    var max_distance = Int(py=_input2)
    var _hotloop_origin_result = _native_return_origin_find_closest_match(query, candidates, max_distance)
    if _hotloop_origin_result[1] == -2:
        return _hotloop_origin_context[_hotloop_origin_result[2]]
    var _res = _hotloop_origin_result[0]
    return PythonObject(_res)

def _fc_find_closest_match(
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
        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]
        var query = _capi_unbox_strview_ptr(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var candidates = _capi_unbox_strview_list_ptr(args_ptr[unsafe_offset=1], _fc_tp_list_tp, _fc_tp_str_tp)
        var max_distance = _capi_check_int_ptr(args_ptr[unsafe_offset=2], _fc_tp_int_tp)
        var _hotloop_origin_result = _native_return_origin_find_closest_match(query, candidates, max_distance)
        if _hotloop_origin_result[1] == -2:
            var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
            _capi_incref(_cp)
            return _cp
        var _res = _hotloop_origin_result[0]
        var _lp = external_call["PyLong_FromLong", PyObjectPtr](_res)
        if not _lp:
            external_call["PyErr_Clear", NoneType]()
            raise Error("MemoryError")
        return _lp
    except e:
        return _capi_set_err_out(e, err_out)

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"find_closest_match":["len","range"],"levenshtein_distance":["len","range"]},"calls":{"find_closest_match":["levenshtein_distance"],"levenshtein_distance":[]},"canonical":[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22],"codes":{"find_closest_match":"484a448759d5b01ca34bf4be9be965c7a590eba9c45f9662976b21d04520dd3f","levenshtein_distance":"eb864d0882ce683e0a155ac489ed17ecbbf81efec4525f5a4dddddc979d67afd"},"constants":[["levenshtein_distance",1],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",1],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",1],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",1],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["levenshtein_distance",2],["find_closest_match",1],["find_closest_match",2],["find_closest_match",2],["find_closest_match",3]],"math":{"find_closest_match":[],"levenshtein_distance":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_find_closest_match
    caps['find_closest_match'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

@no_inline
def _native_levenshtein_distance_slow(s1: _StrView, s2: _StrView, max_dist: Int) raises -> Int:
    var m: Int = _len(s1)
    var n: Int = _len(s2)
    var diff: Int = (m - n)
    if (diff < 0):
        diff = _checked_neg(diff)
    if (diff > max_dist):
        return _checked_add(max_dist, 1)
    var _dp_bnd_1: Int = (n + 1)
    var _dp_m_2: Int = (m + 1)
    var _my_m0: Int = m
    var _my_n0: Int = n
    if (s1._blen == s1._cplen) and (s2._blen == s2._cplen) and (((_my_m0 >= 1) and (_my_m0 <= 64)) or ((_my_n0 >= 1) and (_my_n0 <= 64))):
        if _my_m0 == 0:
            return _my_n0
        var _my_p1 = s1._ptr
        var _my_p2 = s2._ptr
        var _my_m: Int = _my_m0
        var _my_n: Int = _my_n0
        if not ((_my_m >= 1) and (_my_m <= 64)):
            var _my_tp = _my_p1
            _my_p1 = _my_p2
            _my_p2 = _my_tp
            _my_m = _my_n0
            _my_n = _my_m0
        var _my_peq = stack_allocation[128, UInt64]()
        for _mz in range(128):
            _my_peq[unsafe_offset=_mz] = 0
        for _mi in range(_my_m):
            _my_peq[unsafe_offset=Int(_my_p1[unsafe_offset=_mi]) & 127] |= (UInt64(1) << UInt64(_mi))
        var _my_pv: UInt64 = ~UInt64(0)
        var _my_mv: UInt64 = 0
        var _my_score: Int = _my_m
        var _my_hi: UInt64 = UInt64(1) << UInt64(_my_m - 1)
        for _mj in range(_my_n):
            var _my_eq = _my_peq[unsafe_offset=Int(_my_p2[unsafe_offset=_mj]) & 127]
            var _my_xv = _my_eq | _my_mv
            var _my_xh = (((_my_eq & _my_pv) + _my_pv) ^ _my_pv) | _my_eq
            var _my_ph = _my_mv | ~(_my_xh | _my_pv)
            var _my_mh = _my_pv & _my_xh
            if (_my_ph & _my_hi) != 0:
                _my_score += 1
            elif (_my_mh & _my_hi) != 0:
                _my_score -= 1
            _my_ph = (_my_ph << 1) | 1
            _my_mh = _my_mh << 1
            _my_pv = _my_mh | ~(_my_xv | _my_ph)
            _my_mv = _my_ph & _my_xv
        var _my_md: Int = max_dist
        if _my_score > _my_md:
            return _checked_add(_my_md, 1)
        return _my_score
    elif (_dp_bnd_1 > 0) and (_dp_bnd_1 <= 32) and (_dp_m_2 < 1000000000):
        if (s1._blen == s1._cplen) and (s2._blen == s2._cplen):
            var _dp_base_32_a = stack_allocation[64, Int]()
            var _dp_aptr_s1_32 = s1._ptr
            var _dp_aptr_s2_32 = s2._ptr
            var prev = _dp_base_32_a.unsafe_offset(32)
            var curr = _dp_base_32_a
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Int = Int(_dp_aptr_s1_32[unsafe_offset=(i - 1)])
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (ch1 == Int(_dp_aptr_s2_32[unsafe_offset=(j - 1)])):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_3 = prev
                prev = curr
                curr = _dpsw_3
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
        else:
            var _dp_base_32_u = stack_allocation[64, Int]()
            var _dp_ps_s1_32 = _PyStr(s1._ptr, s1._blen, s1._cplen)
            var _dp_ps_s2_32 = _PyStr(s2._ptr, s2._blen, s2._cplen)
            var prev = _dp_base_32_u.unsafe_offset(32)
            var curr = _dp_base_32_u
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Codepoint = _dp_ps_s1_32.get_cp_unchecked((i - 1))
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (Int(ch1) == _dp_ps_s2_32.get_ord_unchecked((j - 1))):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_4 = prev
                prev = curr
                curr = _dpsw_4
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
    elif (_dp_bnd_1 > 0) and (_dp_bnd_1 <= 128) and (_dp_m_2 < 1000000000):
        if (s1._blen == s1._cplen) and (s2._blen == s2._cplen):
            var _dp_base_128_a = stack_allocation[256, Int]()
            var _dp_aptr_s1_128 = s1._ptr
            var _dp_aptr_s2_128 = s2._ptr
            var prev = _dp_base_128_a.unsafe_offset(128)
            var curr = _dp_base_128_a
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Int = Int(_dp_aptr_s1_128[unsafe_offset=(i - 1)])
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (ch1 == Int(_dp_aptr_s2_128[unsafe_offset=(j - 1)])):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_5 = prev
                prev = curr
                curr = _dpsw_5
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
        else:
            var _dp_base_128_u = stack_allocation[256, Int]()
            var _dp_ps_s1_128 = _PyStr(s1._ptr, s1._blen, s1._cplen)
            var _dp_ps_s2_128 = _PyStr(s2._ptr, s2._blen, s2._cplen)
            var prev = _dp_base_128_u.unsafe_offset(128)
            var curr = _dp_base_128_u
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Codepoint = _dp_ps_s1_128.get_cp_unchecked((i - 1))
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (Int(ch1) == _dp_ps_s2_128.get_ord_unchecked((j - 1))):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_6 = prev
                prev = curr
                curr = _dpsw_6
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
    else:
        var _dp_ps_s1_fb = _PyStr(s1._ptr, s1._blen, s1._cplen)
        var _dp_ps_s2_fb = _PyStr(s2._ptr, s2._blen, s2._cplen)
        var prev: List[Int] = List[Int](capacity=max(0, _dp_bnd_1))
        var curr: List[Int] = List[Int](capacity=max(0, _dp_bnd_1))
        for j in range((n + 1)):
            prev.append(j)
            curr.append(0)
        for i in range(1, (m + 1)):
            var _hotloop_origin_list_rhs_7 = i
            curr[_checked_list_assignment_index(0, len(curr))] = _hotloop_origin_list_rhs_7
            var min_row: Int = i
            var ch1: Codepoint = _dp_ps_s1_fb.get_cp_unchecked((i - 1))
            for j in range(1, (n + 1)):
                var cost: Int = 1
                if (Int(ch1) == _dp_ps_s2_fb.get_ord_unchecked((j - 1))):
                    cost = 0
                var del_cost: Int = _checked_add(prev[j], 1)
                var ins_cost: Int = _checked_add(curr[(j - 1)], 1)
                var sub_cost: Int = _checked_add(prev[(j - 1)], cost)
                var val: Int = del_cost
                if (ins_cost < val):
                    val = ins_cost
                if (sub_cost < val):
                    val = sub_cost
                var _hotloop_origin_list_rhs_8 = val
                curr[j] = _hotloop_origin_list_rhs_8
                if (val < min_row):
                    min_row = val
            if (min_row > max_dist):
                return _checked_add(max_dist, 1)
            swap(prev, curr)
        return prev[_checked_pos_list_index(n, len(prev))]

def _native_levenshtein_distance(s1: _StrView, s2: _StrView, max_dist: Int) raises -> Int:
    var m: Int = _len(s1)
    var n: Int = _len(s2)
    var diff: Int = (m - n)
    if (diff < 0):
        diff = _checked_neg(diff)
    if (diff > max_dist):
        return _checked_add(max_dist, 1)
    var _dp_bnd_1: Int = (n + 1)
    var _dp_m_2: Int = (m + 1)
    var _my_m0: Int = m
    var _my_n0: Int = n
    if (s1._blen == s1._cplen) and (s2._blen == s2._cplen) and (((_my_m0 >= 1) and (_my_m0 <= 64)) or ((_my_n0 >= 1) and (_my_n0 <= 64))):
        if _my_m0 == 0:
            return _my_n0
        var _my_p1 = s1._ptr
        var _my_p2 = s2._ptr
        var _my_m: Int = _my_m0
        var _my_n: Int = _my_n0
        if not ((_my_m >= 1) and (_my_m <= 64)):
            var _my_tp = _my_p1
            _my_p1 = _my_p2
            _my_p2 = _my_tp
            _my_m = _my_n0
            _my_n = _my_m0
        var _my_peq = stack_allocation[128, UInt64]()
        for _mz in range(128):
            _my_peq[unsafe_offset=_mz] = 0
        for _mi in range(_my_m):
            _my_peq[unsafe_offset=Int(_my_p1[unsafe_offset=_mi]) & 127] |= (UInt64(1) << UInt64(_mi))
        var _my_pv: UInt64 = ~UInt64(0)
        var _my_mv: UInt64 = 0
        var _my_score: Int = _my_m
        var _my_hi: UInt64 = UInt64(1) << UInt64(_my_m - 1)
        for _mj in range(_my_n):
            var _my_eq = _my_peq[unsafe_offset=Int(_my_p2[unsafe_offset=_mj]) & 127]
            var _my_xv = _my_eq | _my_mv
            var _my_xh = (((_my_eq & _my_pv) + _my_pv) ^ _my_pv) | _my_eq
            var _my_ph = _my_mv | ~(_my_xh | _my_pv)
            var _my_mh = _my_pv & _my_xh
            if (_my_ph & _my_hi) != 0:
                _my_score += 1
            elif (_my_mh & _my_hi) != 0:
                _my_score -= 1
            _my_ph = (_my_ph << 1) | 1
            _my_mh = _my_mh << 1
            _my_pv = _my_mh | ~(_my_xv | _my_ph)
            _my_mv = _my_ph & _my_xv
        var _my_md: Int = max_dist
        if _my_score > _my_md:
            return _checked_add(_my_md, 1)
        return _my_score
    elif (_dp_bnd_1 > 0) and (_dp_bnd_1 <= 32) and (_dp_m_2 < 1000000000):
        if (s1._blen == s1._cplen) and (s2._blen == s2._cplen):
            var _dp_base_32_a = stack_allocation[64, Int]()
            var _dp_aptr_s1_32 = s1._ptr
            var _dp_aptr_s2_32 = s2._ptr
            var prev = _dp_base_32_a.unsafe_offset(32)
            var curr = _dp_base_32_a
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Int = Int(_dp_aptr_s1_32[unsafe_offset=(i - 1)])
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (ch1 == Int(_dp_aptr_s2_32[unsafe_offset=(j - 1)])):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_3 = prev
                prev = curr
                curr = _dpsw_3
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
        else:
            var _dp_base_32_u = stack_allocation[64, Int]()
            var _dp_ps_s1_32 = _PyStr(s1._ptr, s1._blen, s1._cplen)
            var _dp_ps_s2_32 = _PyStr(s2._ptr, s2._blen, s2._cplen)
            var prev = _dp_base_32_u.unsafe_offset(32)
            var curr = _dp_base_32_u
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Codepoint = _dp_ps_s1_32.get_cp_unchecked((i - 1))
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (Int(ch1) == _dp_ps_s2_32.get_ord_unchecked((j - 1))):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_4 = prev
                prev = curr
                curr = _dpsw_4
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
    elif (_dp_bnd_1 > 0) and (_dp_bnd_1 <= 128) and (_dp_m_2 < 1000000000):
        if (s1._blen == s1._cplen) and (s2._blen == s2._cplen):
            var _dp_base_128_a = stack_allocation[256, Int]()
            var _dp_aptr_s1_128 = s1._ptr
            var _dp_aptr_s2_128 = s2._ptr
            var prev = _dp_base_128_a.unsafe_offset(128)
            var curr = _dp_base_128_a
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Int = Int(_dp_aptr_s1_128[unsafe_offset=(i - 1)])
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (ch1 == Int(_dp_aptr_s2_128[unsafe_offset=(j - 1)])):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_5 = prev
                prev = curr
                curr = _dpsw_5
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
        else:
            var _dp_base_128_u = stack_allocation[256, Int]()
            var _dp_ps_s1_128 = _PyStr(s1._ptr, s1._blen, s1._cplen)
            var _dp_ps_s2_128 = _PyStr(s2._ptr, s2._blen, s2._cplen)
            var prev = _dp_base_128_u.unsafe_offset(128)
            var curr = _dp_base_128_u
            for j in range((n + 1)):
                prev[unsafe_offset=j] = j
                curr[unsafe_offset=j] = 0
            for i in range(1, (m + 1)):
                curr[unsafe_offset=0] = i
                var min_row: Int = i
                var ch1: Codepoint = _dp_ps_s1_128.get_cp_unchecked((i - 1))
                for j in range(1, (n + 1)):
                    var cost: Int = 1
                    if (Int(ch1) == _dp_ps_s2_128.get_ord_unchecked((j - 1))):
                        cost = 0
                    var del_cost: Int = (prev[unsafe_offset=j] + 1)
                    var ins_cost: Int = (curr[unsafe_offset=(j - 1)] + 1)
                    var sub_cost: Int = (prev[unsafe_offset=(j - 1)] + cost)
                    var val: Int = del_cost
                    if (ins_cost < val):
                        val = ins_cost
                    if (sub_cost < val):
                        val = sub_cost
                    curr[unsafe_offset=j] = val
                    if (val < min_row):
                        min_row = val
                if (min_row > max_dist):
                    return _checked_add(max_dist, 1)
                var _dpsw_6 = prev
                prev = curr
                curr = _dpsw_6
            return prev[unsafe_offset=_checked_pos_list_index(n, _dp_bnd_1)]
    else:
        var _dp_ps_s1_fb = _PyStr(s1._ptr, s1._blen, s1._cplen)
        var _dp_ps_s2_fb = _PyStr(s2._ptr, s2._blen, s2._cplen)
        var prev: List[Int] = List[Int](capacity=max(0, _dp_bnd_1))
        var curr: List[Int] = List[Int](capacity=max(0, _dp_bnd_1))
        for j in range((n + 1)):
            prev.append(j)
            curr.append(0)
        for i in range(1, (m + 1)):
            var _hotloop_origin_list_rhs_7 = i
            curr[_checked_list_assignment_index(0, len(curr))] = _hotloop_origin_list_rhs_7
            var min_row: Int = i
            var ch1: Codepoint = _dp_ps_s1_fb.get_cp_unchecked((i - 1))
            for j in range(1, (n + 1)):
                var cost: Int = 1
                if (Int(ch1) == _dp_ps_s2_fb.get_ord_unchecked((j - 1))):
                    cost = 0
                var del_cost: Int = _checked_add(prev[j], 1)
                var ins_cost: Int = _checked_add(curr[(j - 1)], 1)
                var sub_cost: Int = _checked_add(prev[(j - 1)], cost)
                var val: Int = del_cost
                if (ins_cost < val):
                    val = ins_cost
                if (sub_cost < val):
                    val = sub_cost
                var _hotloop_origin_list_rhs_8 = val
                curr[j] = _hotloop_origin_list_rhs_8
                if (val < min_row):
                    min_row = val
            if (min_row > max_dist):
                return _checked_add(max_dist, 1)
            swap(prev, curr)
        return prev[_checked_pos_list_index(n, len(prev))]

@no_inline
def _native_find_closest_match_slow(query: _StrView, candidates: _PyListStrView, max_distance: Int) raises -> Int:
    var best_idx: Int = -1
    var best_dist: Int = _checked_add(max_distance, 1)
    var num_candidates: Int = _len(candidates)
    for i in range(num_candidates):
        var cand: _StrView = candidates[i]
        var dist: Int = _native_levenshtein_distance(query, cand, _checked_sub(best_dist, 1))
        if (dist < best_dist):
            best_dist = dist
            best_idx = i
            if (best_dist == 0):
                break
    return best_idx

def _native_find_closest_match(query: _StrView, candidates: _PyListStrView, max_distance: Int) raises -> Int:
    if ((max_distance < -1099511627776) or (max_distance > 1099511627776) or (_len(query) > 1099511627776) or (_len(candidates) > 1099511627776)):
        return _native_find_closest_match_slow(query, candidates, max_distance)
    var best_idx: Int = -1
    var best_dist: Int = (max_distance + 1)
    var num_candidates: Int = _len(candidates)
    for i in range(num_candidates):
        var cand: _StrView = candidates[i]
        var dist: Int = _native_levenshtein_distance(query, cand, _checked_sub(best_dist, 1))
        if (dist < best_dist):
            best_dist = dist
            best_idx = i
            if (best_dist == 0):
                break
    return best_idx

@no_inline
def _native_return_origin_find_closest_match_slow(query: _StrView, candidates: _PyListStrView, max_distance: Int) raises -> Tuple[Int, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var best_idx: Int = -1
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 19
    var best_dist: Int = _checked_add(max_distance, 1)
    var num_candidates: Int = _len(candidates)
    for i in range(num_candidates):
        var cand: _StrView = candidates[i]
        var dist: Int = _native_levenshtein_distance(query, cand, _checked_sub(best_dist, 1))
        if (dist < best_dist):
            best_dist = dist
            best_idx = i
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
            if (best_dist == 0):
                break
    return (best_idx, _hotloop_origin_0, _hotloop_origin_0_item)

def _native_return_origin_find_closest_match(query: _StrView, candidates: _PyListStrView, max_distance: Int) raises -> Tuple[Int, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    if ((max_distance < -1099511627776) or (max_distance > 1099511627776) or (_len(query) > 1099511627776) or (_len(candidates) > 1099511627776)):
        return _native_return_origin_find_closest_match_slow(query, candidates, max_distance)
    var best_idx: Int = -1
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 19
    var best_dist: Int = (max_distance + 1)
    var num_candidates: Int = _len(candidates)
    for i in range(num_candidates):
        var cand: _StrView = candidates[i]
        var dist: Int = _native_levenshtein_distance(query, cand, _checked_sub(best_dist, 1))
        if (dist < best_dist):
            best_dist = dist
            best_idx = i
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
            if (best_dist == 0):
                break
    return (best_idx, _hotloop_origin_0, _hotloop_origin_0_item)
