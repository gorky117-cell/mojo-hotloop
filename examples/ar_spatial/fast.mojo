from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.collections import Dict, List
from std.ffi import c_int, c_double, external_call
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
def _checked_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: index out of range")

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
def _len[K: KeyElement, V: Copyable](d: Dict[K, V]) -> Int:
    return len(d)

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

    @always_inline
    def __getitem__(self, idx: Int) raises -> _StrView:
        var item = self._items[unsafe_offset=idx]
        if _raw_unicode_is_compact_ascii(item):
            var alen = _raw_ascii_len(item)
            return _StrView(_raw_ascii_bytes(item), alen, alen)
        var sz: Int = 0
        var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
        if not cptr:
            external_call["PyErr_Clear", NoneType]()
            raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
        var py_len = external_call["PyUnicode_GetLength", Int](item)
        return _StrView(cptr.unsafe_value(), sz, py_len)

@always_inline
def _len(v: _PyListStrView) -> Int:
    return v._len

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
) raises -> Int:
    var tp = _raw_ob_type_addr(p)
    if tp == list_tp:
        is_np_out = False
        return -1
    var is_nd = (ndarray_tp != 0) and (tp == ndarray_tp)
    var is_arr = tp == array_tp
    var is_mv = tp == mv_tp
    if not (is_nd or is_arr or is_mv):
        is_np_out = False
        return -2
    if is_mv:
        external_call["Py_IncRef", NoneType](p)
        var mv_obj = PythonObject(from_owned=p)
        var _bmod = Python.import_module("hotloop._buffer")
        if not Bool(py=_bmod.verify_buffer_owner(mv_obj)):
            is_np_out = False
            return -2
    var rc = external_call["PyObject_GetBuffer", c_int](p, Pointer(to=pb), c_int(0x011C))
    if rc != 0:
        external_call["PyErr_Clear", NoneType]()
        is_np_out = False
        return -2
    pb.active = True
    if pb.ndim != 1 or pb.suboffsets != 0 or pb.itemsize != 8 or pb.shape == 0:
        external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
        pb.active = False
        is_np_out = False
        return -2
    var fmt_ok = _c_str_matches_f64(pb.format) if is_float64 else _c_str_matches_i64(pb.format)
    if not fmt_ok:
        external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
        pb.active = False
        is_np_out = False
        return -2
    var shape_p = Pointer(to=pb.shape).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    var length = shape_p[unsafe_offset=0]
    if length < 0 or pb.length != length * 8:
        external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
        pb.active = False
        is_np_out = False
        return -2
    if length > 0:
        if pb.strides == 0 or pb.buf == 0 or (pb.buf % 8) != 0:
            external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
            pb.active = False
            is_np_out = False
            return -2
        var stride_p = Pointer(to=pb.strides).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
        if stride_p[unsafe_offset=0] != 8:
            external_call["PyBuffer_Release", NoneType](Pointer(to=pb))
            pb.active = False
            is_np_out = False
            return -2
    is_np_out = is_nd
    return length

@always_inline
def _capi_try_acquire_buffer(
    arg: PythonObject,
    is_float64: Bool,
    htp: _HotloopTypes,
    mut pb: _PyCBuffer,
    mut is_np_out: Bool,
) raises -> Int:
    return _capi_try_acquire_buffer_ptr(
        arg._obj_ptr, is_float64, htp.list_tp, htp.ndarray_tp, htp.array_tp, htp.mv_tp, pb, is_np_out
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
        m.def_function[_pywrap_find_closest_point_to_ray]("find_closest_point_to_ray")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_find_closest_point_to_ray(_hotloop_origin_context: PythonObject, arg0: PythonObject, arg1: PythonObject, arg2: PythonObject, arg3: PythonObject, arg4: PythonObject, arg5: PythonObject, arg6: PythonObject, arg7: PythonObject, arg8: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 9)
    if _htp.valid:
        var _pb_xs = _PyCBuffer()
        var _plen_xs: Int = -1
        var _pnp_xs: Bool = False
        var _pb_ys = _PyCBuffer()
        var _plen_ys: Int = -1
        var _pnp_ys: Bool = False
        var _pb_zs = _PyCBuffer()
        var _plen_zs: Int = -1
        var _pnp_zs: Bool = False
        try:
            _plen_xs = _capi_try_acquire_buffer(arg0, True, _htp, _pb_xs, _pnp_xs)
            _plen_ys = _capi_try_acquire_buffer(arg1, True, _htp, _pb_ys, _pnp_ys)
            _plen_zs = _capi_try_acquire_buffer(arg2, True, _htp, _pb_zs, _pnp_zs)
            if _plen_xs >= 0 and _plen_ys >= 0 and _plen_zs >= 0:
                var _dummy_xs: Float64 = 0.0
                var _ptr_xs: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_xs).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_xs == 0 else Pointer(to=_pb_xs.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _dummy_ys: Float64 = 0.0
                var _ptr_ys: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_ys).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_ys == 0 else Pointer(to=_pb_ys.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _dummy_zs: Float64 = 0.0
                var _ptr_zs: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_zs).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_zs == 0 else Pointer(to=_pb_zs.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _p_ray_ox = _capi_check_float(arg3, _htp.float_tp)
                var _p_ray_oy = _capi_check_float(arg4, _htp.float_tp)
                var _p_ray_oz = _capi_check_float(arg5, _htp.float_tp)
                var _p_ray_dx = _capi_check_float(arg6, _htp.float_tp)
                var _p_ray_dy = _capi_check_float(arg7, _htp.float_tp)
                var _p_ray_dz = _capi_check_float(arg8, _htp.float_tp)
                var _ptr_res = _ptr_find_closest_point_to_ray(_ptr_xs, _plen_xs, _pnp_xs, _ptr_ys, _plen_ys, _pnp_ys, _ptr_zs, _plen_zs, _pnp_zs, _p_ray_ox, _p_ray_oy, _p_ray_oz, _p_ray_dx, _p_ray_dy, _p_ray_dz)
                if _ptr_res[1] == -2:
                    return _hotloop_origin_context[_ptr_res[2]]
                if _ptr_res[1] == 3:
                    return arg3
                if _ptr_res[1] == 4:
                    return arg4
                if _ptr_res[1] == 5:
                    return arg5
                if _ptr_res[1] == 6:
                    return arg6
                if _ptr_res[1] == 7:
                    return arg7
                if _ptr_res[1] == 8:
                    return arg8
                if _ptr_res[3]:
                    var _buf_mod = Python.import_module("hotloop._buffer")
                    return _buf_mod.box_numpy_scalar("Int", PythonObject(_ptr_res[0]))
                return PythonObject(_ptr_res[0])
            elif _plen_xs == -1 and _plen_ys == -1 and _plen_zs == -1:
                var xs = _capi_unbox_float_list(arg0, _htp.list_tp, _htp.float_tp)
                var ys = _capi_unbox_float_list(arg1, _htp.list_tp, _htp.float_tp)
                var zs = _capi_unbox_float_list(arg2, _htp.list_tp, _htp.float_tp)
                var ray_ox = _capi_check_float(arg3, _htp.float_tp)
                var ray_oy = _capi_check_float(arg4, _htp.float_tp)
                var ray_oz = _capi_check_float(arg5, _htp.float_tp)
                var ray_dx = _capi_check_float(arg6, _htp.float_tp)
                var ray_dy = _capi_check_float(arg7, _htp.float_tp)
                var ray_dz = _capi_check_float(arg8, _htp.float_tp)
                var _hotloop_origin_result = _native_return_origin_find_closest_point_to_ray(xs, ys, zs, ray_ox, ray_oy, ray_oz, ray_dx, ray_dy, ray_dz)
                if _hotloop_origin_result[1] == -2:
                    return _hotloop_origin_context[_hotloop_origin_result[2]]
                if _hotloop_origin_result[1] == 0:
                    if _hotloop_origin_result[2] >= 0:
                        var _el_p = external_call["PyList_GetItem", PyObjectPtr](arg0._obj_ptr, _hotloop_origin_result[2])
                        external_call["Py_IncRef", NoneType](_el_p)
                        return PythonObject(from_owned=_el_p)
                    return arg0
                if _hotloop_origin_result[1] == 1:
                    if _hotloop_origin_result[2] >= 0:
                        var _el_p = external_call["PyList_GetItem", PyObjectPtr](arg1._obj_ptr, _hotloop_origin_result[2])
                        external_call["Py_IncRef", NoneType](_el_p)
                        return PythonObject(from_owned=_el_p)
                    return arg1
                if _hotloop_origin_result[1] == 2:
                    if _hotloop_origin_result[2] >= 0:
                        var _el_p = external_call["PyList_GetItem", PyObjectPtr](arg2._obj_ptr, _hotloop_origin_result[2])
                        external_call["Py_IncRef", NoneType](_el_p)
                        return PythonObject(from_owned=_el_p)
                    return arg2
                if _hotloop_origin_result[1] == 3:
                    return arg3
                if _hotloop_origin_result[1] == 4:
                    return arg4
                if _hotloop_origin_result[1] == 5:
                    return arg5
                if _hotloop_origin_result[1] == 6:
                    return arg6
                if _hotloop_origin_result[1] == 7:
                    return arg7
                if _hotloop_origin_result[1] == 8:
                    return arg8
                var _res = _hotloop_origin_result[0]
                return PythonObject(_res)
            elif (_plen_xs == -2 and (_py_ob_type_addr(arg0) == _htp.array_tp or _py_ob_type_addr(arg0) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg0) == _htp.ndarray_tp))) or (_plen_ys == -2 and (_py_ob_type_addr(arg1) == _htp.array_tp or _py_ob_type_addr(arg1) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg1) == _htp.ndarray_tp))) or (_plen_zs == -2 and (_py_ob_type_addr(arg2) == _htp.array_tp or _py_ob_type_addr(arg2) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg2) == _htp.ndarray_tp))):
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
            if _pb_xs.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_xs))
            if _pb_ys.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_ys))
            if _pb_zs.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_zs))
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "list[float]")
    var _n_xs = Int(py=_input0.__len__())
    var xs = List[Float64](capacity=_n_xs)
    for _i in range(_n_xs):
        xs.append(Float64(py=_input0[_i]))
    var _input1 = _guard.checked_argument(arg1, "list[float]")
    var _n_ys = Int(py=_input1.__len__())
    var ys = List[Float64](capacity=_n_ys)
    for _i in range(_n_ys):
        ys.append(Float64(py=_input1[_i]))
    var _input2 = _guard.checked_argument(arg2, "list[float]")
    var _n_zs = Int(py=_input2.__len__())
    var zs = List[Float64](capacity=_n_zs)
    for _i in range(_n_zs):
        zs.append(Float64(py=_input2[_i]))
    var _input3 = _guard.checked_argument(arg3, "float")
    var ray_ox = Float64(py=_input3)
    var _input4 = _guard.checked_argument(arg4, "float")
    var ray_oy = Float64(py=_input4)
    var _input5 = _guard.checked_argument(arg5, "float")
    var ray_oz = Float64(py=_input5)
    var _input6 = _guard.checked_argument(arg6, "float")
    var ray_dx = Float64(py=_input6)
    var _input7 = _guard.checked_argument(arg7, "float")
    var ray_dy = Float64(py=_input7)
    var _input8 = _guard.checked_argument(arg8, "float")
    var ray_dz = Float64(py=_input8)
    var _hotloop_origin_result = _native_return_origin_find_closest_point_to_ray(xs, ys, zs, ray_ox, ray_oy, ray_oz, ray_dx, ray_dy, ray_dz)
    if _hotloop_origin_result[1] == -2:
        return _hotloop_origin_context[_hotloop_origin_result[2]]
    if _hotloop_origin_result[1] == 0:
        if _hotloop_origin_result[2] >= 0:
            return _input0[_hotloop_origin_result[2]]
        return arg0
    if _hotloop_origin_result[1] == 1:
        if _hotloop_origin_result[2] >= 0:
            return _input1[_hotloop_origin_result[2]]
        return arg1
    if _hotloop_origin_result[1] == 2:
        if _hotloop_origin_result[2] >= 0:
            return _input2[_hotloop_origin_result[2]]
        return arg2
    if _hotloop_origin_result[1] == 3:
        return arg3
    if _hotloop_origin_result[1] == 4:
        return arg4
    if _hotloop_origin_result[1] == 5:
        return arg5
    if _hotloop_origin_result[1] == 6:
        return arg6
    if _hotloop_origin_result[1] == 7:
        return arg7
    if _hotloop_origin_result[1] == 8:
        return arg8
    var _res = _hotloop_origin_result[0]
    return PythonObject(_res)

def _fc_find_closest_point_to_ray(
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
        var _pb_xs = _PyCBuffer()
        var _plen_xs: Int = -1
        var _pnp_xs: Bool = False
        var _pb_ys = _PyCBuffer()
        var _plen_ys: Int = -1
        var _pnp_ys: Bool = False
        var _pb_zs = _PyCBuffer()
        var _plen_zs: Int = -1
        var _pnp_zs: Bool = False
        try:
            _plen_xs = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset=0], True, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_xs, _pnp_xs)
            _plen_ys = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset=1], True, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_ys, _pnp_ys)
            _plen_zs = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset=2], True, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_zs, _pnp_zs)
            if _plen_xs >= 0 and _plen_ys >= 0 and _plen_zs >= 0:
                var _dummy_xs: Float64 = 0.0
                var _ptr_xs: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_xs).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_xs == 0 else Pointer(to=_pb_xs.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _dummy_ys: Float64 = 0.0
                var _ptr_ys: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_ys).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_ys == 0 else Pointer(to=_pb_ys.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _dummy_zs: Float64 = 0.0
                var _ptr_zs: UnsafePointer[Float64, ImmUntrackedOrigin] = Pointer(to=_dummy_zs).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[] if _plen_zs == 0 else Pointer(to=_pb_zs.buf).unsafe_bitcast[UnsafePointer[Float64, ImmUntrackedOrigin]]()[]
                var _p_ray_ox = _capi_check_float_ptr(args_ptr[unsafe_offset=3], _fc_tp_float_tp)
                var _p_ray_oy = _capi_check_float_ptr(args_ptr[unsafe_offset=4], _fc_tp_float_tp)
                var _p_ray_oz = _capi_check_float_ptr(args_ptr[unsafe_offset=5], _fc_tp_float_tp)
                var _p_ray_dx = _capi_check_float_ptr(args_ptr[unsafe_offset=6], _fc_tp_float_tp)
                var _p_ray_dy = _capi_check_float_ptr(args_ptr[unsafe_offset=7], _fc_tp_float_tp)
                var _p_ray_dz = _capi_check_float_ptr(args_ptr[unsafe_offset=8], _fc_tp_float_tp)
                var _ptr_res = _ptr_find_closest_point_to_ray(_ptr_xs, _plen_xs, _pnp_xs, _ptr_ys, _plen_ys, _pnp_ys, _ptr_zs, _plen_zs, _pnp_zs, _p_ray_ox, _p_ray_oy, _p_ray_oz, _p_ray_dx, _p_ray_dy, _p_ray_dz)
                if _ptr_res[1] == -2:
                    var _cp = pool_ptr[unsafe_offset=_ptr_res[2]]
                    external_call["Py_IncRef", NoneType](_cp)
                    return _cp
                if _ptr_res[1] == 3:
                    var _ap = args_ptr[unsafe_offset=3]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _ptr_res[1] == 4:
                    var _ap = args_ptr[unsafe_offset=4]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _ptr_res[1] == 5:
                    var _ap = args_ptr[unsafe_offset=5]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _ptr_res[1] == 6:
                    var _ap = args_ptr[unsafe_offset=6]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _ptr_res[1] == 7:
                    var _ap = args_ptr[unsafe_offset=7]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _ptr_res[1] == 8:
                    var _ap = args_ptr[unsafe_offset=8]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _ptr_res[3]:
                    var _buf_mod = Python.import_module("hotloop._buffer")
                    var _bx = _buf_mod.box_numpy_scalar("Int", PythonObject(_ptr_res[0]))
                    var _bxp = _bx._obj_ptr
                    external_call["Py_IncRef", NoneType](_bxp)
                    _ = _bx^
                    return _bxp
                var _res = _ptr_res[0]
                var _lp = external_call["PyLong_FromLong", PyObjectPtr](_res)
                if not _lp:
                    external_call["PyErr_Clear", NoneType]()
                    raise Error("MemoryError")
                return _lp
            elif _plen_xs == -1 and _plen_ys == -1 and _plen_zs == -1:
                var xs = _capi_unbox_float_list_ptr(args_ptr[unsafe_offset=0], _fc_tp_list_tp, _fc_tp_float_tp)
                var ys = _capi_unbox_float_list_ptr(args_ptr[unsafe_offset=1], _fc_tp_list_tp, _fc_tp_float_tp)
                var zs = _capi_unbox_float_list_ptr(args_ptr[unsafe_offset=2], _fc_tp_list_tp, _fc_tp_float_tp)
                var ray_ox = _capi_check_float_ptr(args_ptr[unsafe_offset=3], _fc_tp_float_tp)
                var ray_oy = _capi_check_float_ptr(args_ptr[unsafe_offset=4], _fc_tp_float_tp)
                var ray_oz = _capi_check_float_ptr(args_ptr[unsafe_offset=5], _fc_tp_float_tp)
                var ray_dx = _capi_check_float_ptr(args_ptr[unsafe_offset=6], _fc_tp_float_tp)
                var ray_dy = _capi_check_float_ptr(args_ptr[unsafe_offset=7], _fc_tp_float_tp)
                var ray_dz = _capi_check_float_ptr(args_ptr[unsafe_offset=8], _fc_tp_float_tp)
                var _hotloop_origin_result = _native_return_origin_find_closest_point_to_ray(xs, ys, zs, ray_ox, ray_oy, ray_oz, ray_dx, ray_dy, ray_dz)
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
                    if _hotloop_origin_result[2] >= 0:
                        var _el_p = external_call["PyList_GetItem", PyObjectPtr](args_ptr[unsafe_offset=1], _hotloop_origin_result[2])
                        external_call["Py_IncRef", NoneType](_el_p)
                        return _el_p
                    var _ap = args_ptr[unsafe_offset=1]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 2:
                    if _hotloop_origin_result[2] >= 0:
                        var _el_p = external_call["PyList_GetItem", PyObjectPtr](args_ptr[unsafe_offset=2], _hotloop_origin_result[2])
                        external_call["Py_IncRef", NoneType](_el_p)
                        return _el_p
                    var _ap = args_ptr[unsafe_offset=2]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 3:
                    var _ap = args_ptr[unsafe_offset=3]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 4:
                    var _ap = args_ptr[unsafe_offset=4]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 5:
                    var _ap = args_ptr[unsafe_offset=5]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 6:
                    var _ap = args_ptr[unsafe_offset=6]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 7:
                    var _ap = args_ptr[unsafe_offset=7]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                if _hotloop_origin_result[1] == 8:
                    var _ap = args_ptr[unsafe_offset=8]
                    external_call["Py_IncRef", NoneType](_ap)
                    return _ap
                var _res = _hotloop_origin_result[0]
                var _lp = external_call["PyLong_FromLong", PyObjectPtr](_res)
                if not _lp:
                    external_call["PyErr_Clear", NoneType]()
                    raise Error("MemoryError")
                return _lp
            elif (_plen_xs == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset=0]) == _fc_tp_ndarray_tp))) or (_plen_ys == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset=1]) == _fc_tp_ndarray_tp))) or (_plen_zs == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset=2]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset=2]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset=2]) == _fc_tp_ndarray_tp))):
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
            if _pb_xs.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_xs))
            if _pb_ys.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_ys))
            if _pb_zs.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_zs))
    except e:
        var _err_s = String(e)
        err_out[] = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](_err_s.as_bytes().unsafe_ptr(), _err_s.byte_length())
        return PyObjectPtr()

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"find_closest_point_to_ray":["len","range"]},"calls":{"find_closest_point_to_ray":[]},"canonical":[0,1,3,5],"codes":{"find_closest_point_to_ray":"2e551af22b09ab3c01f1c6452440562276e152a93311d3eec0a01c9f2d0af899"},"constants":[["find_closest_point_to_ray",1],["find_closest_point_to_ray",2],["find_closest_point_to_ray",3],["find_closest_point_to_ray",2],["find_closest_point_to_ray",4],["find_closest_point_to_ray",2],["find_closest_point_to_ray",5],["find_closest_point_to_ray",3],["find_closest_point_to_ray",3]],"math":{"find_closest_point_to_ray":["sqrt"]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_find_closest_point_to_ray
    caps['find_closest_point_to_ray'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

def _ptr_find_closest_point_to_ray(xs: UnsafePointer[Float64, ImmUntrackedOrigin], _len_xs: Int, _np_xs: Bool, ys: UnsafePointer[Float64, ImmUntrackedOrigin], _len_ys: Int, _np_ys: Bool, zs: UnsafePointer[Float64, ImmUntrackedOrigin], _len_zs: Int, _np_zs: Bool, ray_ox: Float64, ray_oy: Float64, ray_oz: Float64, ray_dx: Float64, ray_dy: Float64, ray_dz: Float64) raises -> Tuple[Int, Int, Int, Bool]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var _hotloop_origin_np_best_idx: Bool = False
    var _hotloop_origin_np_dir_len_sq: Bool = False
    var _hotloop_origin_np_dist_sq: Bool = False
    var _hotloop_origin_np_dx: Bool = False
    var _hotloop_origin_np_dy: Bool = False
    var _hotloop_origin_np_dz: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_inv_len: Bool = False
    var _hotloop_origin_np_min_dist_sq: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_ray_dx: Bool = False
    var _hotloop_origin_np_ray_dy: Bool = False
    var _hotloop_origin_np_ray_dz: Bool = False
    var _hotloop_origin_np_ray_ox: Bool = False
    var _hotloop_origin_np_ray_oy: Bool = False
    var _hotloop_origin_np_ray_oz: Bool = False
    var _hotloop_origin_np_t: Bool = False
    var _hotloop_origin_np_vx: Bool = False
    var _hotloop_origin_np_vy: Bool = False
    var _hotloop_origin_np_vz: Bool = False
    var _hotloop_origin_np_wx: Bool = False
    var _hotloop_origin_np_wy: Bool = False
    var _hotloop_origin_np_wz: Bool = False
    var n: Int = _len_xs
    _hotloop_origin_np_n = False
    if ((n == 0) or (_len_ys != n) or (_len_zs != n)):
        return (-1, -2, 1, False)
    var dir_len_sq: Float64 = _checked_add(_checked_add(_checked_mul(ray_dx, ray_dx), _checked_mul(ray_dy, ray_dy)), _checked_mul(ray_dz, ray_dz))
    _hotloop_origin_np_dir_len_sq = ((_hotloop_origin_np_ray_dx or _hotloop_origin_np_ray_dy) or _hotloop_origin_np_ray_dz)
    if (dir_len_sq <= 0.0):
        return (-1, -2, 3, False)
    var inv_len: Float64 = _checked_div(1.0, _checked_sqrt(_math_operand(dir_len_sq)))
    _hotloop_origin_np_inv_len = False
    var dx: Float64 = _checked_mul(ray_dx, inv_len)
    _hotloop_origin_np_dx = (_hotloop_origin_np_ray_dx or _hotloop_origin_np_inv_len)
    var dy: Float64 = _checked_mul(ray_dy, inv_len)
    _hotloop_origin_np_dy = (_hotloop_origin_np_ray_dy or _hotloop_origin_np_inv_len)
    var dz: Float64 = _checked_mul(ray_dz, inv_len)
    _hotloop_origin_np_dz = (_hotloop_origin_np_ray_dz or _hotloop_origin_np_inv_len)
    var best_idx: Int = -1
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 5
    _hotloop_origin_np_best_idx = False
    var min_dist_sq: Float64 = 1e+30
    _hotloop_origin_np_min_dist_sq = False
    var _s_start_1: Int = 0
    var _s_stop_2: Int = n
    var _s_safe_3: Bool = (_s_start_1 >= 0)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_xs)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_ys)
    _s_safe_3 = _s_safe_3 and (_s_stop_2 <= _len_zs)
    if _s_safe_3 and ((_s_stop_2 - _s_start_1) >= 8):
        var i: Int = _s_start_1
        var _s_best_v_4 = SIMD[DType.float64, 4](min_dist_sq)
        var _s_best_i_5 = SIMD[DType.int64, 4](-1)
        var _s_step_6 = SIMD[DType.int64, 4](0, 1, 2, 3)
        while (i + 4) <= _s_stop_2:
            var vx = (xs.unsafe_load[width=4](i) - ray_ox)
            var vy = (ys.unsafe_load[width=4](i) - ray_oy)
            var vz = (zs.unsafe_load[width=4](i) - ray_oz)
            var t = (((vx * dx) + (vy * dy)) + (vz * dz))
            t = t.lt(SIMD[DType.float64, 4](0.0)).select(SIMD[DType.float64, 4](0.0), t)
            var wx = (vx - (t * dx))
            var wy = (vy - (t * dy))
            var wz = (vz - (t * dz))
            var dist_sq = (((wx * wx) + (wy * wy)) + (wz * wz))
            var _s_mask_8 = dist_sq.lt(_s_best_v_4)
            if any(_s_mask_8):
                _s_best_v_4 = _s_mask_8.select(dist_sq, _s_best_v_4)
                _s_best_i_5 = _s_mask_8.select(SIMD[DType.int64, 4](i) + _s_step_6, _s_best_i_5)
            i += 4
        var _s_chg_7: Bool = False
        for _ln_9 in range(4):
            var _dv_10 = _s_best_v_4[_ln_9]
            var _iv_11 = Int(_s_best_i_5[_ln_9])
            if (_dv_10 < min_dist_sq) or ((_dv_10 == min_dist_sq) and (_iv_11 >= 0) and ((best_idx < 0) or (_iv_11 < best_idx))):
                min_dist_sq = _dv_10
                best_idx = _iv_11
                _s_chg_7 = True
        if _s_chg_7:
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
        while i < _s_stop_2:
            var vx: Float64 = _checked_sub(xs[unsafe_offset=_checked_pos_list_index(i, _len_xs)], ray_ox)
            _hotloop_origin_np_vx = (_np_xs or _hotloop_origin_np_ray_ox)
            var vy: Float64 = _checked_sub(ys[unsafe_offset=_checked_pos_list_index(i, _len_ys)], ray_oy)
            _hotloop_origin_np_vy = (_np_ys or _hotloop_origin_np_ray_oy)
            var vz: Float64 = _checked_sub(zs[unsafe_offset=_checked_pos_list_index(i, _len_zs)], ray_oz)
            _hotloop_origin_np_vz = (_np_zs or _hotloop_origin_np_ray_oz)
            var t: Float64 = _checked_add(_checked_add(_checked_mul(vx, dx), _checked_mul(vy, dy)), _checked_mul(vz, dz))
            _hotloop_origin_np_t = (((_hotloop_origin_np_vx or _hotloop_origin_np_dx) or (_hotloop_origin_np_vy or _hotloop_origin_np_dy)) or (_hotloop_origin_np_vz or _hotloop_origin_np_dz))
            if (t < 0.0):
                t = 0.0
                _hotloop_origin_np_t = False
            var wx: Float64 = _checked_sub(vx, _checked_mul(t, dx))
            _hotloop_origin_np_wx = (_hotloop_origin_np_vx or (_hotloop_origin_np_t or _hotloop_origin_np_dx))
            var wy: Float64 = _checked_sub(vy, _checked_mul(t, dy))
            _hotloop_origin_np_wy = (_hotloop_origin_np_vy or (_hotloop_origin_np_t or _hotloop_origin_np_dy))
            var wz: Float64 = _checked_sub(vz, _checked_mul(t, dz))
            _hotloop_origin_np_wz = (_hotloop_origin_np_vz or (_hotloop_origin_np_t or _hotloop_origin_np_dz))
            var dist_sq: Float64 = _checked_add(_checked_add(_checked_mul(wx, wx), _checked_mul(wy, wy)), _checked_mul(wz, wz))
            _hotloop_origin_np_dist_sq = ((_hotloop_origin_np_wx or _hotloop_origin_np_wy) or _hotloop_origin_np_wz)
            if (dist_sq < min_dist_sq):
                min_dist_sq = dist_sq
                _hotloop_origin_np_min_dist_sq = _hotloop_origin_np_dist_sq
                best_idx = i
                _hotloop_origin_0 = -1
                _hotloop_origin_0_item = -1
                _hotloop_origin_np_best_idx = _hotloop_origin_np_i
            i += 1
    else:
        for i in range(_s_start_1, _s_stop_2):
            var vx: Float64 = _checked_sub(xs[unsafe_offset=_checked_pos_list_index(i, _len_xs)], ray_ox)
            _hotloop_origin_np_vx = (_np_xs or _hotloop_origin_np_ray_ox)
            var vy: Float64 = _checked_sub(ys[unsafe_offset=_checked_pos_list_index(i, _len_ys)], ray_oy)
            _hotloop_origin_np_vy = (_np_ys or _hotloop_origin_np_ray_oy)
            var vz: Float64 = _checked_sub(zs[unsafe_offset=_checked_pos_list_index(i, _len_zs)], ray_oz)
            _hotloop_origin_np_vz = (_np_zs or _hotloop_origin_np_ray_oz)
            var t: Float64 = _checked_add(_checked_add(_checked_mul(vx, dx), _checked_mul(vy, dy)), _checked_mul(vz, dz))
            _hotloop_origin_np_t = (((_hotloop_origin_np_vx or _hotloop_origin_np_dx) or (_hotloop_origin_np_vy or _hotloop_origin_np_dy)) or (_hotloop_origin_np_vz or _hotloop_origin_np_dz))
            if (t < 0.0):
                t = 0.0
                _hotloop_origin_np_t = False
            var wx: Float64 = _checked_sub(vx, _checked_mul(t, dx))
            _hotloop_origin_np_wx = (_hotloop_origin_np_vx or (_hotloop_origin_np_t or _hotloop_origin_np_dx))
            var wy: Float64 = _checked_sub(vy, _checked_mul(t, dy))
            _hotloop_origin_np_wy = (_hotloop_origin_np_vy or (_hotloop_origin_np_t or _hotloop_origin_np_dy))
            var wz: Float64 = _checked_sub(vz, _checked_mul(t, dz))
            _hotloop_origin_np_wz = (_hotloop_origin_np_vz or (_hotloop_origin_np_t or _hotloop_origin_np_dz))
            var dist_sq: Float64 = _checked_add(_checked_add(_checked_mul(wx, wx), _checked_mul(wy, wy)), _checked_mul(wz, wz))
            _hotloop_origin_np_dist_sq = ((_hotloop_origin_np_wx or _hotloop_origin_np_wy) or _hotloop_origin_np_wz)
            if (dist_sq < min_dist_sq):
                min_dist_sq = dist_sq
                _hotloop_origin_np_min_dist_sq = _hotloop_origin_np_dist_sq
                best_idx = i
                _hotloop_origin_0 = -1
                _hotloop_origin_0_item = -1
                _hotloop_origin_np_best_idx = _hotloop_origin_np_i
    return (best_idx, _hotloop_origin_0, _hotloop_origin_0_item, _hotloop_origin_np_best_idx)

def _native_find_closest_point_to_ray(xs: List[Float64], ys: List[Float64], zs: List[Float64], ray_ox: Float64, ray_oy: Float64, ray_oz: Float64, ray_dx: Float64, ray_dy: Float64, ray_dz: Float64) raises -> Int:
    var n: Int = _len(xs)
    if ((n == 0) or (_len(ys) != n) or (_len(zs) != n)):
        return -1
    var dir_len_sq: Float64 = _checked_add(_checked_add(_checked_mul(ray_dx, ray_dx), _checked_mul(ray_dy, ray_dy)), _checked_mul(ray_dz, ray_dz))
    if (dir_len_sq <= 0.0):
        return -1
    var inv_len: Float64 = _checked_div(1.0, _checked_sqrt(_math_operand(dir_len_sq)))
    var dx: Float64 = _checked_mul(ray_dx, inv_len)
    var dy: Float64 = _checked_mul(ray_dy, inv_len)
    var dz: Float64 = _checked_mul(ray_dz, inv_len)
    var best_idx: Int = -1
    var min_dist_sq: Float64 = 1e+30
    for i in range(n):
        var vx: Float64 = _checked_sub(xs[i], ray_ox)
        var vy: Float64 = _checked_sub(ys[i], ray_oy)
        var vz: Float64 = _checked_sub(zs[i], ray_oz)
        var t: Float64 = _checked_add(_checked_add(_checked_mul(vx, dx), _checked_mul(vy, dy)), _checked_mul(vz, dz))
        if (t < 0.0):
            t = 0.0
        var wx: Float64 = _checked_sub(vx, _checked_mul(t, dx))
        var wy: Float64 = _checked_sub(vy, _checked_mul(t, dy))
        var wz: Float64 = _checked_sub(vz, _checked_mul(t, dz))
        var dist_sq: Float64 = _checked_add(_checked_add(_checked_mul(wx, wx), _checked_mul(wy, wy)), _checked_mul(wz, wz))
        if (dist_sq < min_dist_sq):
            min_dist_sq = dist_sq
            best_idx = i
    return best_idx

@always_inline
def _native_return_origin_find_closest_point_to_ray(xs: List[Float64], ys: List[Float64], zs: List[Float64], ray_ox: Float64, ray_oy: Float64, ray_oz: Float64, ray_dx: Float64, ray_dy: Float64, ray_dz: Float64) raises -> Tuple[Int, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var n: Int = _len(xs)
    if ((n == 0) or (_len(ys) != n) or (_len(zs) != n)):
        return (-1, -2, 1)
    var dir_len_sq: Float64 = _checked_add(_checked_add(_checked_mul(ray_dx, ray_dx), _checked_mul(ray_dy, ray_dy)), _checked_mul(ray_dz, ray_dz))
    if (dir_len_sq <= 0.0):
        return (-1, -2, 3)
    var inv_len: Float64 = _checked_div(1.0, _checked_sqrt(_math_operand(dir_len_sq)))
    var dx: Float64 = _checked_mul(ray_dx, inv_len)
    var dy: Float64 = _checked_mul(ray_dy, inv_len)
    var dz: Float64 = _checked_mul(ray_dz, inv_len)
    var best_idx: Int = -1
    _hotloop_origin_0 = -2
    _hotloop_origin_0_item = 5
    var min_dist_sq: Float64 = 1e+30
    for i in range(n):
        var vx: Float64 = _checked_sub(xs[i], ray_ox)
        var vy: Float64 = _checked_sub(ys[i], ray_oy)
        var vz: Float64 = _checked_sub(zs[i], ray_oz)
        var t: Float64 = _checked_add(_checked_add(_checked_mul(vx, dx), _checked_mul(vy, dy)), _checked_mul(vz, dz))
        if (t < 0.0):
            t = 0.0
        var wx: Float64 = _checked_sub(vx, _checked_mul(t, dx))
        var wy: Float64 = _checked_sub(vy, _checked_mul(t, dy))
        var wz: Float64 = _checked_sub(vz, _checked_mul(t, dz))
        var dist_sq: Float64 = _checked_add(_checked_add(_checked_mul(wx, wx), _checked_mul(wy, wy)), _checked_mul(wz, wz))
        if (dist_sq < min_dist_sq):
            min_dist_sq = dist_sq
            best_idx = i
            _hotloop_origin_0 = -1
            _hotloop_origin_0_item = -1
    return (best_idx, _hotloop_origin_0, _hotloop_origin_0_item)
