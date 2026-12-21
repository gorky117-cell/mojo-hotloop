from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.bit import count_trailing_zeros
from std.collections import List
from std.utils import StaticTuple
from std.ffi import c_int, c_double, external_call
from std.memory import Pointer, UnsafePointer, bitcast, stack_allocation
from std.os import abort
from std.sys import llvm_intrinsic
from std.sys.info import CompilationTarget

# Checked Arithmetic and Error Signaling Helpers (Mojo 1.2.0)
@no_inline
def _raise_int_err(msg: StringLiteral) raises -> Int:
    raise Error(msg)

@no_inline
def _raise_math_err(msg: StringLiteral) raises -> Float64:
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
def _checked_mod(a: Int, b: Int) raises -> Int:
    if b == 0:
        return _raise_int_err("HOTLOOP_ZERO_DIVISION_ERROR: integer division or modulo by zero")
    if a == -9223372036854775808 and b == -1:
        return 0
    return a % b

@always_inline
def _checked_mod(a: Float64, b: Float64) raises -> Float64:
    return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: floating divmod requires Python rounding")

@always_inline
def _checked_mod(a: Float64, b: Int) raises -> Float64:
    return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: floating divmod requires Python rounding")

@always_inline
def _checked_mod(a: Int, b: Float64) raises -> Float64:
    return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: floating divmod requires Python rounding")

@always_inline
def _checked_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: index out of range")

@always_inline
def _checked_list_index(idx: Int, n: Int) raises -> Int:
    if UInt(idx) < UInt(n):
        return idx
    if idx < 0 and idx >= -n:
        return idx + n
    return _raise_int_err("HOTLOOP_INDEX_ERROR: list index out of range")

@always_inline
def _py_bool(x: Bool) -> Bool:
    return x

@always_inline
def _py_bool(x: Codepoint) -> Bool:
    return True

@always_inline
def _py_bool(x: Int) -> Bool:
    return x != 0

@always_inline
def _py_bool(x: Float64) -> Bool:
    return x != 0.0

@always_inline
def _py_bool(x: String) -> Bool:
    return x.byte_length() > 0

@always_inline
def _py_bool(x: List[Int]) -> Bool:
    return len(x) > 0

@always_inline
def _py_bool(x: List[Float64]) -> Bool:
    return len(x) > 0

@always_inline
def _py_bool(x: List[Bool]) -> Bool:
    return len(x) > 0

@always_inline
def _py_bool(x: List[String]) -> Bool:
    return len(x) > 0

@always_inline
def _py_bool(x: List[_PyStr]) -> Bool:
    return len(x) > 0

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

@always_inline
def _py_bool(x: _StrView) -> Bool:
    return x._blen > 0

@always_inline
def _py_bool(x: List[_StrView]) -> Bool:
    return len(x) > 0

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
def _py_bool(x: _PyStr) -> Bool:
    return len(x) > 0

@always_inline
def _raw_ob_type_addr(raw_ptr: PyObjectPtr) -> Int:
    var p = Pointer(to=raw_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=1]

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

@always_inline
def _rl_append[T: Copyable & Deinitable](
    st: Pointer[T, MutAnyOrigin],
    mut hp: List[T],
    mut cnt: Int,
    val: T,
):
    if cnt < 32:
        st[unsafe_offset=cnt] = val.copy()
    else:
        if cnt == 32:
            hp.reserve(64)
            for k in range(32):
                hp.append(st[unsafe_offset=k].copy())
        hp.append(val.copy())
    cnt += 1

@always_inline
def _rl_ptr[T: Copyable & Deinitable](
    st: Pointer[T, MutAnyOrigin],
    ref hp: List[T],
    cnt: Int,
) -> UnsafePointer[T, ImmUntrackedOrigin]:
    if cnt <= 32:
        return st.unsafe_mut_cast[False]().unsafe_origin_cast[ImmUntrackedOrigin]()
    return hp.unsafe_ptr().unsafe_mut_cast[False]().unsafe_origin_cast[ImmUntrackedOrigin]()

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
def _bs_find_first_lane(m: SIMD[DType.bool, 32]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = m.select(SIMD[DType.int8, 32](-1), SIMD[DType.int8, 32](0))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_trailing_zeros(mask))
    else:
        return Int(m.select(SIMD[DType.uint8, 32](0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31), SIMD[DType.uint8, 32](32)).reduce_min())

@always_inline
def _bs_find_first_lane8(m: SIMD[DType.bool, 8]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = bitcast[DType.int8, 32](m.select(SIMD[DType.int32, 8](-1), SIMD[DType.int32, 8](0)))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_trailing_zeros(mask)) >> 2
    else:
        return Int(m.select(SIMD[DType.uint8, 8](0, 1, 2, 3, 4, 5, 6, 7), SIMD[DType.uint8, 8](8)).reduce_min())

@always_inline
def _bs_find_first_lane16(m: SIMD[DType.bool, 16]) -> Int:
    comptime if CompilationTarget.has_avx2():
        var bvec = bitcast[DType.int8, 32](m.select(SIMD[DType.int16, 16](-1), SIMD[DType.int16, 16](0)))
        var mask = llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
        return Int(count_trailing_zeros(mask)) >> 1
    else:
        return Int(m.select(SIMD[DType.uint8, 16](0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15), SIMD[DType.uint8, 16](16)).reduce_min())

@always_inline
def _py_bool(x: _ByteSpan) -> Bool:
    return x._len > 0

@always_inline
def _len(x: _ByteSpan) -> Int:
    return x._len

struct _ByteBuf(Sized, Movable):
    var _ptr: UnsafePointer[UInt8, MutUntrackedOrigin]
    var _inline: UnsafePointer[UInt8, MutUntrackedOrigin]
    var _buf: List[UInt8]
    var _len: Int
    var _cap: Int
    var _heap: Bool

    @always_inline
    def __init__(out self, init_cap: Int = 64):
        var inl = stack_allocation[256, UInt8]().unsafe_origin_cast[MutUntrackedOrigin]()
        self._inline = inl
        self._len = 0
        if init_cap <= 256:
            self._buf = List[UInt8]()
            self._ptr = inl
            self._cap = 256
            self._heap = False
        else:
            self._buf = List[UInt8](capacity=init_cap)
            self._buf.resize(unsafe_uninit_length=init_cap)
            self._ptr = self._buf.unsafe_ptr().unsafe_origin_cast[MutUntrackedOrigin]()
            self._cap = init_cap
            self._heap = True

    @always_inline
    def __len__(self) -> Int:
        return self._len

    @always_inline
    def is_empty(self) -> Bool:
        return self._len == 0

    @no_inline
    def _grow(mut self, extra: Int):
        var need = self._len + extra
        var new_cap = max(max(256, self._cap * 2), need + (need >> 1))
        if not self._heap:
            self._buf = List[UInt8](capacity=new_cap)
            self._buf.resize(unsafe_uninit_length=new_cap)
            var hp = self._buf.unsafe_ptr().unsafe_origin_cast[MutUntrackedOrigin]()
            if self._len > 0:
                _ = external_call["memcpy", Int](hp, self._inline, self._len)
            self._ptr = hp
            self._heap = True
            self._cap = new_cap
        else:
            self._buf.resize(unsafe_uninit_length=new_cap)
            self._ptr = self._buf.unsafe_ptr().unsafe_origin_cast[MutUntrackedOrigin]()
            self._cap = new_cap

    @always_inline
    def write_byte(mut self, b: UInt8):
        if llvm_intrinsic["llvm.expect.i1", Bool](self._len >= self._cap, False):
            self._grow(1)
        self._ptr[unsafe_offset=self._len] = b
        self._len += 1

    @always_inline
    def write_byte2(mut self, b0: UInt8, b1: UInt8):
        if llvm_intrinsic["llvm.expect.i1", Bool](self._len + 2 > self._cap, False):
            self._grow(2)
        self._ptr[unsafe_offset=self._len] = b0
        self._ptr[unsafe_offset=self._len + 1] = b1
        self._len += 2

    @always_inline
    def write_simd32_prefix(mut self, v: SIMD[DType.uint8, 32], k: Int):
        if llvm_intrinsic["llvm.expect.i1", Bool](self._len + 32 > self._cap, False):
            self._grow(32)
        self._ptr.unsafe_store[width=32](self._len, v)
        self._len += k

    @always_inline
    def write_simd16_prefix(mut self, v: SIMD[DType.uint8, 16], k: Int):
        if llvm_intrinsic["llvm.expect.i1", Bool](self._len + 16 > self._cap, False):
            self._grow(16)
        self._ptr.unsafe_store[width=16](self._len, v)
        self._len += k

    @always_inline
    def write_simd8_prefix(mut self, v: SIMD[DType.uint8, 8], k: Int):
        if llvm_intrinsic["llvm.expect.i1", Bool](self._len + 8 > self._cap, False):
            self._grow(8)
        self._ptr.unsafe_store[width=8](self._len, v)
        self._len += k


    @always_inline
    def write_bytes(mut self, p: UnsafePointer[UInt8, _], n: Int):
        if n <= 0:
            return
        if llvm_intrinsic["llvm.expect.i1", Bool](self._len + n > self._cap, False):
            self._grow(n)
        var dst = self._ptr.unsafe_offset(self._len)
        if n <= 8:
            for k in range(n):
                dst[unsafe_offset=k] = p[unsafe_offset=k]
        elif n <= 16:
            dst.unsafe_store[width=8](0, p.unsafe_load[width=8](0))
            dst.unsafe_store[width=8](n - 8, p.unsafe_load[width=8](n - 8))
        elif n <= 32:
            dst.unsafe_store[width=16](0, p.unsafe_load[width=16](0))
            dst.unsafe_store[width=16](n - 16, p.unsafe_load[width=16](n - 16))
        else:
            _ = external_call["memcpy", Int](dst, p, n)
        self._len += n

    @always_inline
    def write_lit(mut self, p: UnsafePointer[UInt8, _], n: Int):
        self.write_bytes(p, n)

    @always_inline
    def write_span(mut self, s: _ByteSpan):
        self.write_bytes(s._ptr.unsafe_offset(s._start), s._len)

    @always_inline
    def write_str(mut self, s: String):
        self.write_bytes(s.as_bytes().unsafe_ptr(), s.byte_length())

    @always_inline
    def write_pystr(mut self, s: _PyStr):
        if s._ext_ptr:
            self.write_bytes(s._ext_ptr.unsafe_value(), s._ext_len)
        else:
            self.write_str(s._s)

    @always_inline
    def write_cp(mut self, cp: Codepoint):
        var code = Int(cp)
        if code < 128:
            self.write_byte(UInt8(code))
        else:
            self.write_str(String(cp))

    @always_inline
    def write_ord(mut self, code: Int):
        if code < 128:
            self.write_byte(UInt8(code))
        else:
            var cp_opt = Codepoint.from_u32(UInt32(code))
            if cp_opt:
                self.write_str(String(cp_opt.unsafe_value()))

    @always_inline
    def write_slice(mut self, s: StringSlice):
        self.write_bytes(s.unsafe_ptr(), s.byte_length())
        _ = s

    @always_inline
    def write_strview(mut self, s: _StrView):
        self.write_bytes(s._ptr, s._blen)

    @always_inline
    def write_bool(mut self, b: Bool):
        if b:
            self.write_bytes("True".as_bytes().unsafe_ptr(), 4)
        else:
            self.write_bytes("False".as_bytes().unsafe_ptr(), 5)

    @always_inline
    def write_int(mut self, v: Int):
        if v == 0:
            self.write_byte(48)
            return
        var d = stack_allocation[24, UInt8]()
        var idx = 24
        var neg = v < 0
        var uv = (UInt64(-1 - v) + 1) if neg else UInt64(v)
        while uv > 0:
            idx -= 1
            d[unsafe_offset=idx] = UInt8(48 + Int(uv % 10))
            uv //= 10
        if neg:
            idx -= 1
            d[unsafe_offset=idx] = 45
        self.write_bytes(d.unsafe_offset(idx), 24 - idx)

    @always_inline
    def _write_repeat_byte(mut self, b: UInt8, count: Int):
        if count <= 0:
            return
        if self._len + count > self._cap:
            self._grow(count)
        var dst = self._ptr.unsafe_offset(self._len)
        for k in range(count):
            dst[unsafe_offset=k] = b
        self._len += count

    @always_inline
    def _write_padded_token(
        mut self,
        body_p: UnsafePointer[UInt8, _],
        body_n: Int,
        pfx_p: UnsafePointer[UInt8, _],
        pfx_n: Int,
        align: Int,
        fill_byte: UInt8,
        width: Int,
    ):
        var marg = width - (pfx_n + body_n)
        if marg <= 0:
            if pfx_n > 0:
                self.write_bytes(pfx_p, pfx_n)
            self.write_bytes(body_p, body_n)
            return
        if align == 3:
            if pfx_n > 0:
                self.write_bytes(pfx_p, pfx_n)
            self._write_repeat_byte(fill_byte, marg)
            self.write_bytes(body_p, body_n)
        elif align == 0:
            if pfx_n > 0:
                self.write_bytes(pfx_p, pfx_n)
            self.write_bytes(body_p, body_n)
            self._write_repeat_byte(fill_byte, marg)
        elif align == 1:
            self._write_repeat_byte(fill_byte, marg)
            if pfx_n > 0:
                self.write_bytes(pfx_p, pfx_n)
            self.write_bytes(body_p, body_n)
        else:
            var lpad = marg >> 1
            self._write_repeat_byte(fill_byte, lpad)
            if pfx_n > 0:
                self.write_bytes(pfx_p, pfx_n)
            self.write_bytes(body_p, body_n)
            self._write_repeat_byte(fill_byte, marg - lpad)

    @always_inline
    def write_int_fmt(
        mut self,
        v: Int,
        base: Int,
        upper: Bool,
        alt: Bool,
        sign_mode: Int,
        align: Int,
        fill_byte: UInt8,
        width: Int,
    ):
        var pfx = stack_allocation[4, UInt8]()
        var pfx_n = 0
        var neg = v < 0
        if neg:
            pfx[unsafe_offset=pfx_n] = 45
            pfx_n += 1
        elif sign_mode == 1:
            pfx[unsafe_offset=pfx_n] = 43
            pfx_n += 1
        elif sign_mode == 2:
            pfx[unsafe_offset=pfx_n] = 32
            pfx_n += 1
        if alt and base != 10:
            pfx[unsafe_offset=pfx_n] = 48
            pfx_n += 1
            if base == 16:
                pfx[unsafe_offset=pfx_n] = 88 if upper else 120
            elif base == 8:
                pfx[unsafe_offset=pfx_n] = 111
            else:
                pfx[unsafe_offset=pfx_n] = 98
            pfx_n += 1
        var d = stack_allocation[72, UInt8]()
        var uv = (UInt64(-1 - v) + 1) if neg else UInt64(v)
        var idx = 72
        var ub = UInt64(base)
        var alpha_base = 55 if upper else 87
        if uv == 0:
            idx -= 1
            d[unsafe_offset=idx] = 48
        else:
            while uv > 0:
                idx -= 1
                var rem = Int(uv % ub)
                d[unsafe_offset=idx] = UInt8(48 + rem if rem < 10 else alpha_base + rem)
                uv //= ub
        self._write_padded_token(d.unsafe_offset(idx), 72 - idx, pfx, pfx_n, align, fill_byte, width)

    @always_inline
    def write_int_zpad(mut self, v: Int, width: Int):
        self.write_int_fmt(v, 10, False, False, 0, 3, 48, width)

    @always_inline
    def write_float_fmt(
        mut self,
        val: Float64,
        fmt_code: UInt8,
        prec: Int,
        flags: Int,
        sign_mode: Int,
        align: Int,
        fill_byte: UInt8,
        width: Int,
    ) raises:
        var cptr = external_call[
            "PyOS_double_to_string",
            Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]],
        ](c_double(val), Int8(fmt_code), c_int(prec), c_int(flags), Int(0))
        if not cptr:
            external_call["PyErr_Clear", NoneType]()
            raise Error("MemoryError")
        var rp = cptr.unsafe_value()
        var slen = external_call["strlen", Int](rp)
        var pfx = stack_allocation[2, UInt8]()
        var pfx_n = 0
        var body_off = 0
        if slen > 0 and rp[unsafe_offset=0] == 45:
            pfx[unsafe_offset=0] = 45
            pfx_n = 1
            body_off = 1
        elif sign_mode == 1:
            pfx[unsafe_offset=0] = 43
            pfx_n = 1
        elif sign_mode == 2:
            pfx[unsafe_offset=0] = 32
            pfx_n = 1
        self._write_padded_token(rp.unsafe_offset(body_off), slen - body_off, pfx, pfx_n, align, fill_byte, width)
        external_call["PyMem_Free", NoneType](rp)

    @always_inline
    def write_float(mut self, val: Float64, fmt_code: UInt8 = 114, prec: Int = 0, flags: Int = 2) raises:
        self.write_float_fmt(val, fmt_code, prec, flags, 0, 1, 32, 0)

    @always_inline
    def write_str_fmt(mut self, s: StringSlice, width: Int, align: Int, fill_byte: UInt8):
        var sp = s.unsafe_ptr()
        var blen = s.byte_length()
        if width <= 0:
            self.write_bytes(sp, blen)
            _ = s
            return
        var cp_len = _utf8_count_cps(sp, 0, blen)
        var marg = width - cp_len
        if marg <= 0:
            self.write_bytes(sp, blen)
        elif align == 0:
            self.write_bytes(sp, blen)
            self._write_repeat_byte(fill_byte, marg)
        elif align == 1:
            self._write_repeat_byte(fill_byte, marg)
            self.write_bytes(sp, blen)
        else:
            var lpad = marg >> 1
            self._write_repeat_byte(fill_byte, lpad)
            self.write_bytes(sp, blen)
            self._write_repeat_byte(fill_byte, marg - lpad)
        _ = s

    @always_inline
    def to_string(self) -> String:
        if self._len == 0:
            return String()
        var out = String(unsafe_from_utf8=Span(unsafe_ptr=self._ptr, length=self._len))
        _ = self
        return out^

    @always_inline
    def to_pyobject_ptr(self, ascii_fn: Int = 0) raises -> PyObjectPtr:
        var el: PyObjectPtr
        if ascii_fn != 0:
            var _afn = Pointer(to=ascii_fn).unsafe_bitcast[
                def(UnsafePointer[UInt8, MutUntrackedOrigin], Int) thin abi("C") -> PyObjectPtr
            ]()[]
            el = _afn(self._ptr, self._len)
        else:
            el = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](self._ptr, self._len)
        _ = self
        if not el:
            external_call["PyErr_Clear", NoneType]()
            return _raise_pyobj_err("MemoryError")
        return el

@always_inline
def _utf8_count_cps(ptr: UnsafePointer[UInt8, _], start_b: Int, end_b: Int) -> Int:
    var n = end_b - start_b
    if n <= 0:
        return 0
    var p = ptr.unsafe_offset(start_b)
    var cnt: Int = 0
    var i: Int = 0
    while i + 224 <= n:
        var acc = SIMD[DType.uint8, 32](0)
        for _k in range(7):
            var v = p.unsafe_load[width=32](i)
            var lead = (v & 0xC0).ne(0x80)
            acc += lead.select(SIMD[DType.uint8, 32](1), SIMD[DType.uint8, 32](0))
            i += 32
        cnt += Int(acc.reduce_add())
    while i + 32 <= n:
        var v = p.unsafe_load[width=32](i)
        var lead = (v & 0xC0).ne(0x80)
        cnt += Int(lead.select(SIMD[DType.uint8, 32](1), SIMD[DType.uint8, 32](0)).reduce_add())
        i += 32
    while i < n:
        if (p[unsafe_offset=i] & 0xC0) != 0x80:
            cnt += 1
        i += 1
    return cnt

@no_inline
def _capi_unbox_utf8_slow(p: PyObjectPtr, str_tp: Int) raises -> _ByteSpan:
    if _raw_ob_type_addr(p) != str_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    external_call["PyErr_Clear", NoneType]()
    raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")

@always_inline
def _capi_unbox_utf8_ptr(p: PyObjectPtr, str_tp: Int) raises -> _ByteSpan:
    if _raw_ob_type_addr(p) != str_tp:
        return _capi_unbox_utf8_slow(p, str_tp)
    if _raw_unicode_is_compact_ascii(p):
        var alen = _raw_ascii_len(p)
        return _ByteSpan(_raw_ascii_bytes(p), 0, alen, alen)
    var sz: Int = 0
    var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](p, Pointer(to=sz))
    if not cptr:
        return _capi_unbox_utf8_slow(p, str_tp)
    return _ByteSpan(cptr.unsafe_value(), 0, sz, sz)

@always_inline
def _capi_unbox_utf8(arg: PythonObject, str_tp: Int) raises -> _ByteSpan:
    return _capi_unbox_utf8_ptr(arg._obj_ptr, str_tp)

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
comptime _ST_U8_0 = StaticTuple[UInt8, 100](0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 1, 2, 3, 4, 0, 6, 7, 8, 9, 5, 2, 3, 4, 0, 1, 7, 8, 9, 5, 6, 3, 4, 0, 1, 2, 8, 9, 5, 6, 7, 4, 0, 1, 2, 3, 9, 5, 6, 7, 8, 5, 9, 8, 7, 6, 0, 4, 3, 2, 1, 6, 5, 9, 8, 7, 1, 0, 4, 3, 2, 7, 6, 5, 9, 8, 2, 1, 0, 4, 3, 8, 7, 6, 5, 9, 3, 2, 1, 0, 4, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0)
comptime _ST_U8_1 = StaticTuple[UInt8, 80](0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 1, 5, 7, 6, 2, 8, 3, 0, 9, 4, 5, 8, 0, 3, 7, 9, 6, 1, 4, 2, 8, 9, 1, 6, 0, 4, 3, 5, 2, 7, 9, 4, 5, 3, 1, 2, 6, 8, 7, 0, 4, 2, 8, 6, 5, 7, 3, 9, 0, 1, 2, 7, 9, 3, 8, 0, 6, 4, 1, 5, 7, 0, 4, 6, 9, 1, 3, 2, 5, 8)

# Python-only entries: 
@export
def PyInit_fast() abi("C") -> PythonObject:
    try:
        var m = PythonModuleBuilder("fast")
        m.def_function[_pywrap_scrub_pii]("scrub_pii")
        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")
        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

def _pywrap_scrub_pii(_hotloop_origin_context: PythonObject, arg0: PythonObject) raises -> PythonObject:
    var _htp = _extract_hotloop_types(_hotloop_origin_context, 122)
    if _htp.valid:
        var text = _capi_unbox_utf8(arg0, _htp.str_tp)
        var _hotloop_origin_result = _native_return_origin_scrub_pii(text)
        if _hotloop_origin_result[1] == -2:
            return _hotloop_origin_context[_hotloop_origin_result[2]]
        if _hotloop_origin_result[1] == 0:
            return arg0
        return PythonObject(from_owned=_hotloop_origin_result[0])
    var _guard = Python.import_module("hotloop._arguments")
    var _input0 = _guard.checked_argument(arg0, "str")
    var _leg_sz_text: Int = 0
    var _leg_cptr_text = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](_input0._obj_ptr, Pointer(to=_leg_sz_text))
    if not _leg_cptr_text:
        external_call["PyErr_Clear", NoneType]()
        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    var text = _ByteSpan(_leg_cptr_text.unsafe_value(), 0, _leg_sz_text, _leg_sz_text)
    var _hotloop_origin_result = _native_return_origin_scrub_pii(text)
    if _hotloop_origin_result[1] == -2:
        return _hotloop_origin_context[_hotloop_origin_result[2]]
    if _hotloop_origin_result[1] == 0:
        return arg0
    return PythonObject(from_owned=_hotloop_origin_result[0])

def _fc_scrub_pii(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    var _fc_tp_str_tp = types_ptr[unsafe_offset=3]
    var _ep0 = args_ptr[unsafe_offset=0]
    if _raw_ob_type_addr(_ep0) == _fc_tp_str_tp and _raw_unicode_is_compact_ascii(_ep0):
        var _alen0 = _raw_ascii_len(_ep0)
        if _alen0 == 0:
            _capi_incref(_ep0)
            return _ep0
        try:
            var text = _ByteSpan(_raw_ascii_bytes(_ep0), 0, _alen0, _alen0)
            var _hotloop_origin_result = _native_return_origin_scrub_pii(text, types_ptr[unsafe_offset=15])
            if _hotloop_origin_result[1] == -2:
                var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
                _capi_incref(_cp)
                return _cp
            if _hotloop_origin_result[1] == 0:
                var _ap = args_ptr[unsafe_offset=0]
                _capi_incref(_ap)
                return _ap
            return _hotloop_origin_result[0]
        except e:
            return _capi_set_err_out(e, err_out)
    try:
        var text = _capi_unbox_utf8_ptr(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var _hotloop_origin_result = _native_return_origin_scrub_pii(text, types_ptr[unsafe_offset=17])
        if _hotloop_origin_result[1] == -2:
            var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
            _capi_incref(_cp)
            return _cp
        if _hotloop_origin_result[1] == 0:
            var _ap = args_ptr[unsafe_offset=0]
            _capi_incref(_ap)
            return _ap
        return _hotloop_origin_result[0]
    except e:
        return _capi_set_err_out(e, err_out)

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"check_luhn":["len","range"],"check_pan":["len","range"],"check_phone":["len"],"check_verhoeff":["len","range"],"scrub_pii":["int","len"]},"calls":{"check_luhn":[],"check_pan":[],"check_phone":[],"check_verhoeff":[],"scrub_pii":["check_luhn","check_pan","check_phone","check_verhoeff"]},"canonical":[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,43,44,45,48,49,53,56,57,59,61,63,65,66,67,68,70,72,74,77,81,82,84,86,87,89,91,93,95,97,101,103,106,107,109,111,121],"codes":{"check_luhn":"b7ddaff453a545c044096974b68576a01f56e957054cf51c61ced1d6b7883ecd","check_pan":"75bab45b808ef52c814a78ffb4de7ec10b0d44fbfe12c20ef1190d507523629f","check_phone":"c84a00dd49aced46f138e8fb0e10f3a373be1a25062c87545318959ed615092c","check_verhoeff":"47102f3abbbe9baac5e5879c8b36ef438deab35bba78e10a30c8c6d5535cab89","scrub_pii":"97aed1cdd5f59be96c6a469431e0ad1b1b06f303a91411d03220f0b459ca3b8b"},"constants":[["check_luhn",1],["check_luhn",2],["check_luhn",3],["check_luhn",4],["check_luhn",5],["check_luhn",5],["check_luhn",5],["check_luhn",6],["check_luhn",6],["check_luhn",7],["check_luhn",4],["check_verhoeff",1],["check_verhoeff",2],["check_verhoeff",3],["check_verhoeff",4],["check_verhoeff",2],["check_verhoeff",3],["check_verhoeff",7],["check_verhoeff",8],["check_verhoeff",9],["check_verhoeff",8],["check_verhoeff",3],["check_phone",1],["check_phone",2],["check_phone",3],["check_phone",4],["check_phone",2],["check_phone",2],["check_phone",5],["check_phone",3],["check_phone",6],["check_phone",2],["check_phone",7],["check_phone",5],["check_phone",5],["check_phone",8],["check_phone",3],["check_phone",9],["check_pan",1],["check_pan",2],["check_pan",3],["check_pan",4],["check_pan",5],["check_pan",2],["check_pan",3],["check_pan",6],["check_pan",7],["check_pan",8],["check_pan",2],["check_pan",6],["check_pan",4],["check_pan",5],["scrub_pii",1],["scrub_pii",2],["scrub_pii",3],["scrub_pii",4],["scrub_pii",2],["scrub_pii",5],["scrub_pii",3],["scrub_pii",5],["scrub_pii",4],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",8],["scrub_pii",8],["scrub_pii",8],["scrub_pii",8],["scrub_pii",3],["scrub_pii",8],["scrub_pii",4],["scrub_pii",8],["scrub_pii",6],["scrub_pii",8],["scrub_pii",7],["scrub_pii",9],["scrub_pii",8],["scrub_pii",6],["scrub_pii",7],["scrub_pii",10],["scrub_pii",5],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",2],["scrub_pii",5],["scrub_pii",3],["scrub_pii",5],["scrub_pii",4],["scrub_pii",5],["scrub_pii",11],["scrub_pii",5],["scrub_pii",12],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",6],["scrub_pii",7],["scrub_pii",5],["scrub_pii",10],["scrub_pii",5],["scrub_pii",13],["scrub_pii",14],["scrub_pii",5],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",5],["scrub_pii",3],["scrub_pii",4],["scrub_pii",11],["scrub_pii",12],["scrub_pii",6],["scrub_pii",7],["scrub_pii",15],["scrub_pii",16],["scrub_pii",17],["scrub_pii",5]],"math":{"check_luhn":[],"check_pan":[],"check_phone":[],"check_verhoeff":[],"scrub_pii":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1,"writable_strided":[]}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_0 = _fc_scrub_pii
    caps['scrub_pii'] = _capi_make_capsule(Pointer(to=_fv_0).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
    return caps^

@always_inline
def _ptr_check_luhn(digits: UnsafePointer[Int, ImmUntrackedOrigin], _len_digits: Int, _np_digits: Bool) -> Tuple[Bool, Int, Int, Bool]:
    var _hotloop_origin_np_d: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_parity: Bool = False
    var _hotloop_origin_np_total: Bool = False
    var n: Int = _len_digits
    _hotloop_origin_np_n = False
    if ((n < 13) | (n > 19)):
        return (False, -2, 2, False)
    var total: Int = 0
    _hotloop_origin_np_total = False
    var parity: Int = (n & 1)
    _hotloop_origin_np_parity = _hotloop_origin_np_n
    for i in range(n):
        _hotloop_origin_np_i = False
        var d: Int = digits[unsafe_offset=i]
        _hotloop_origin_np_d = _np_digits
        if ((i & 1) == parity):
            d = (d * 2)
            _hotloop_origin_np_d = _hotloop_origin_np_d
            if (d > 9):
                d = (d - 9)
                _hotloop_origin_np_d = _hotloop_origin_np_d
        total += d
        _hotloop_origin_np_total = (_hotloop_origin_np_total or _hotloop_origin_np_d)
    return (((total % 10) == 0), -1, -1, _hotloop_origin_np_total)

def _sptr_check_luhn(digits: UnsafePointer[Int, ImmUntrackedOrigin], _len_digits: Int, _stride_digits: Int, _np_digits: Bool) -> Tuple[Bool, Int, Int, Bool]:
    var _hotloop_origin_np_d: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_parity: Bool = False
    var _hotloop_origin_np_total: Bool = False
    var n: Int = _len_digits
    _hotloop_origin_np_n = False
    if ((n < 13) | (n > 19)):
        return (False, -2, 2, False)
    var total: Int = 0
    _hotloop_origin_np_total = False
    var parity: Int = (n & 1)
    _hotloop_origin_np_parity = _hotloop_origin_np_n
    for i in range(n):
        _hotloop_origin_np_i = False
        var d: Int = digits[unsafe_offset=(i) * _stride_digits]
        _hotloop_origin_np_d = _np_digits
        if ((i & 1) == parity):
            d = (d * 2)
            _hotloop_origin_np_d = _hotloop_origin_np_d
            if (d > 9):
                d = (d - 9)
                _hotloop_origin_np_d = _hotloop_origin_np_d
        total += d
        _hotloop_origin_np_total = (_hotloop_origin_np_total or _hotloop_origin_np_d)
    return (((total % 10) == 0), -1, -1, _hotloop_origin_np_total)

@always_inline
def _native_check_luhn(digits: List[Int]) raises -> Bool:
    var n: Int = _len(digits)
    if ((n < 13) | (n > 19)):
        return False
    var total: Int = 0
    var parity: Int = (n & 1)
    for i in range(n):
        var d: Int = digits.unsafe_ptr()[unsafe_offset=i]
        if ((i & 1) == parity):
            d = _checked_mul(d, 2)
            if (d > 9):
                d = _checked_sub(d, 9)
        total = _checked_add(total, d)
    return (_checked_mod(total, 10) == 0)

@always_inline
def _native_return_origin_check_luhn(digits: List[Int]) raises -> Tuple[Bool, Int, Int]:
    var n: Int = _len(digits)
    if ((n < 13) | (n > 19)):
        return (False, -2, 2)
    var total: Int = 0
    var parity: Int = (n & 1)
    for i in range(n):
        var d: Int = digits.unsafe_ptr()[unsafe_offset=i]
        if ((i & 1) == parity):
            d = _checked_mul(d, 2)
            if (d > 9):
                d = _checked_sub(d, 9)
        total = _checked_add(total, d)
    return ((_checked_mod(total, 10) == 0), -1, -1)

def _ptr_check_verhoeff(digits: UnsafePointer[Int, ImmUntrackedOrigin], _len_digits: Int, _np_digits: Bool) -> Tuple[Bool, Int, Int, Bool]:
    var _hotloop_origin_np_c: Bool = False
    var _hotloop_origin_np_d_table: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_p_table: Bool = False
    var _hotloop_origin_np_val: Bool = False
    var n: Int = _len_digits
    _hotloop_origin_np_n = False
    if (n != 12):
        return (False, -2, 12, False)
    if (digits[unsafe_offset=0] < 2):
        return (False, -2, 15, False)
    pass
    _hotloop_origin_np_d_table = False
    pass
    _hotloop_origin_np_p_table = False
    var c: Int = 0
    _hotloop_origin_np_c = False
    for i in range(n):
        _hotloop_origin_np_i = False
        var val: Int = digits[unsafe_offset=((n - 1) - i)]
        _hotloop_origin_np_val = _np_digits
        c = Int(_ST_U8_0[((c * 10) + Int(_ST_U8_1[(((i & 7) * 10) + val)]))])
        _hotloop_origin_np_c = False
    return ((c == 0), -1, -1, _hotloop_origin_np_c)

def _sptr_check_verhoeff(digits: UnsafePointer[Int, ImmUntrackedOrigin], _len_digits: Int, _stride_digits: Int, _np_digits: Bool) -> Tuple[Bool, Int, Int, Bool]:
    var _hotloop_origin_np_c: Bool = False
    var _hotloop_origin_np_d_table: Bool = False
    var _hotloop_origin_np_i: Bool = False
    var _hotloop_origin_np_n: Bool = False
    var _hotloop_origin_np_p_table: Bool = False
    var _hotloop_origin_np_val: Bool = False
    var n: Int = _len_digits
    _hotloop_origin_np_n = False
    if (n != 12):
        return (False, -2, 12, False)
    if (digits[unsafe_offset=(0) * _stride_digits] < 2):
        return (False, -2, 15, False)
    pass
    _hotloop_origin_np_d_table = False
    pass
    _hotloop_origin_np_p_table = False
    var c: Int = 0
    _hotloop_origin_np_c = False
    for i in range(n):
        _hotloop_origin_np_i = False
        var val: Int = digits[unsafe_offset=(((n - 1) - i)) * _stride_digits]
        _hotloop_origin_np_val = _np_digits
        c = Int(_ST_U8_0[((c * 10) + Int(_ST_U8_1[(((i & 7) * 10) + val)]))])
        _hotloop_origin_np_c = False
    return ((c == 0), -1, -1, _hotloop_origin_np_c)

def _native_check_verhoeff(digits: List[Int]) raises -> Bool:
    var n: Int = _len(digits)
    if (n != 12):
        return False
    if (digits.unsafe_ptr()[unsafe_offset=0] < 2):
        return False
    pass
    pass
    var c: Int = 0
    for i in range(n):
        var val: Int = digits[_checked_list_index(((n - 1) - i), len(digits))]
        c = Int(_ST_U8_0[_checked_list_index(_checked_add(_checked_mul(c, 10), Int(_ST_U8_1[_checked_list_index(_checked_add(((i & 7) * 10), val), 80)])), 100)])
    return (c == 0)

def _native_return_origin_check_verhoeff(digits: List[Int]) raises -> Tuple[Bool, Int, Int]:
    var n: Int = _len(digits)
    if (n != 12):
        return (False, -2, 12)
    if (digits.unsafe_ptr()[unsafe_offset=0] < 2):
        return (False, -2, 15)
    pass
    pass
    var c: Int = 0
    for i in range(n):
        var val: Int = digits[_checked_list_index(((n - 1) - i), len(digits))]
        c = Int(_ST_U8_0[_checked_list_index(_checked_add(_checked_mul(c, 10), Int(_ST_U8_1[_checked_list_index(_checked_add(((i & 7) * 10), val), 80)])), 100)])
    return ((c == 0), -1, -1)

@always_inline
def _ptr_check_phone(digits: UnsafePointer[Int, ImmUntrackedOrigin], _len_digits: Int, _np_digits: Bool) -> Tuple[Bool, Int, Int, Bool]:
    var _hotloop_origin_np_n: Bool = False
    var n: Int = _len_digits
    _hotloop_origin_np_n = False
    if (n == 10):
        return ((digits[unsafe_offset=0] >= 6), -1, -1, _np_digits)
    elif ((n == 11) and (digits[unsafe_offset=0] == 0)):
        return ((digits[unsafe_offset=1] >= 6), -1, -1, _np_digits)
    elif ((n == 12) and (digits[unsafe_offset=0] == 9) and (digits[unsafe_offset=1] == 1)):
        return ((digits[unsafe_offset=2] >= 6), -1, -1, _np_digits)
    return (False, -2, 37, False)

def _sptr_check_phone(digits: UnsafePointer[Int, ImmUntrackedOrigin], _len_digits: Int, _stride_digits: Int, _np_digits: Bool) -> Tuple[Bool, Int, Int, Bool]:
    var _hotloop_origin_np_n: Bool = False
    var n: Int = _len_digits
    _hotloop_origin_np_n = False
    if (n == 10):
        return ((digits[unsafe_offset=(0) * _stride_digits] >= 6), -1, -1, _np_digits)
    elif ((n == 11) and (digits[unsafe_offset=(0) * _stride_digits] == 0)):
        return ((digits[unsafe_offset=(1) * _stride_digits] >= 6), -1, -1, _np_digits)
    elif ((n == 12) and (digits[unsafe_offset=(0) * _stride_digits] == 9) and (digits[unsafe_offset=(1) * _stride_digits] == 1)):
        return ((digits[unsafe_offset=(2) * _stride_digits] >= 6), -1, -1, _np_digits)
    return (False, -2, 37, False)

@always_inline
def _native_check_phone(digits: List[Int]) raises -> Bool:
    var n: Int = _len(digits)
    if (n == 10):
        return (digits.unsafe_ptr()[unsafe_offset=0] >= 6)
    elif ((n == 11) and (digits.unsafe_ptr()[unsafe_offset=0] == 0)):
        return (digits.unsafe_ptr()[unsafe_offset=1] >= 6)
    elif ((n == 12) and (digits.unsafe_ptr()[unsafe_offset=0] == 9) and (digits.unsafe_ptr()[unsafe_offset=1] == 1)):
        return (digits.unsafe_ptr()[unsafe_offset=2] >= 6)
    return False

@always_inline
def _native_return_origin_check_phone(digits: List[Int]) raises -> Tuple[Bool, Int, Int]:
    var n: Int = _len(digits)
    if (n == 10):
        return ((digits.unsafe_ptr()[unsafe_offset=0] >= 6), -1, -1)
    elif ((n == 11) and (digits.unsafe_ptr()[unsafe_offset=0] == 0)):
        return ((digits.unsafe_ptr()[unsafe_offset=1] >= 6), -1, -1)
    elif ((n == 12) and (digits.unsafe_ptr()[unsafe_offset=0] == 9) and (digits.unsafe_ptr()[unsafe_offset=1] == 1)):
        return ((digits.unsafe_ptr()[unsafe_offset=2] >= 6), -1, -1)
    return (False, -2, 37)

@always_inline
def _native_check_pan(s: _PyStr) raises -> Bool:
    if (_len(s) != 10):
        return False
    for i in range(5):
        var ch: Codepoint = s.get_cp_unchecked(i)
        if ((Int(ch) < 65) or (Int(ch) > 90)):
            return False
    for i in range(5, 9):
        var ch: Codepoint = s.get_cp_unchecked(i)
        if ((Int(ch) < 48) or (Int(ch) > 57)):
            return False
    var ch_last: Codepoint = s.get_cp_unchecked(9)
    return ((Int(ch_last) >= 65) and (Int(ch_last) <= 90))

@always_inline
def _native_return_origin_check_pan(s: _PyStr) raises -> Tuple[Bool, Int, Int]:
    if (_len(s) != 10):
        return (False, -2, 39)
    for i in range(5):
        var ch: Codepoint = s.get_cp_unchecked(i)
        if ((Int(ch) < 65) or (Int(ch) > 90)):
            return (False, -2, 43)
    for i in range(5, 9):
        var ch: Codepoint = s.get_cp_unchecked(i)
        if ((Int(ch) < 48) or (Int(ch) > 57)):
            return (False, -2, 48)
    var ch_last: Codepoint = s.get_cp_unchecked(9)
    return (((Int(ch_last) >= 65) and (Int(ch_last) <= 90)), -1, -1)

@always_inline
def _bs_check_pan(s: _ByteSpan) raises -> Bool:
    if (s._len != 10):
        return False
    for i in range(5):
        var ch: Int = Int(s._ptr[unsafe_offset=s._start + i])
        if ((ch < 65) | (ch > 90)):
            return False
    for i in range(5, 9):
        var ch: Int = Int(s._ptr[unsafe_offset=s._start + i])
        if ((ch < 48) | (ch > 57)):
            return False
    var ch_last: Int = Int(s._ptr[unsafe_offset=s._start + 9])
    return ((UInt64(ch_last) - UInt64(65)) <= UInt64(25))

@always_inline
def _native_scrub_pii(text: _ByteSpan) raises -> String:
    var result: _ByteBuf = _ByteBuf(max(64, _len(text) + (_len(text) >> 2)))
    var n: Int = text._len
    var i: Int = 0
    var _rl_st_digits = stack_allocation[32, Int]()
    var _rl_hp_digits = List[Int]()
    var _rl_cnt_digits: Int = 0
    while (i < n):
        if (i + 32) <= n:
            var _bs_b0_1 = text._ptr[unsafe_offset=text._start + i]
            if not ((_bs_b0_1 == UInt8(43)) or ((_bs_b0_1 - UInt8(48)) <= UInt8(9)) or ((_bs_b0_1 - UInt8(65)) <= UInt8(25))):
                while (i + 32) <= n:
                    var _bs_v_2 = text._ptr.unsafe_load[width=32](text._start + i)
                    var _bs_m_3 = _bs_v_2.eq(43) | (_bs_v_2 - 48).le(9) | (_bs_v_2 - 65).le(25)
                    if any(_bs_m_3):
                        var _bs_k_4 = _bs_find_first_lane(_bs_m_3)
                        if _bs_k_4 > 0:
                            result.write_simd32_prefix(_bs_v_2, _bs_k_4)
                            i += _bs_k_4
                        break
                    result.write_simd32_prefix(_bs_v_2, 32)
                    i += 32
                if i >= n:
                    break
        else:
            if (i + 16) <= n:
                var _bs_b0_16_5 = text._ptr[unsafe_offset=text._start + i]
                if not ((_bs_b0_16_5 == UInt8(43)) or ((_bs_b0_16_5 - UInt8(48)) <= UInt8(9)) or ((_bs_b0_16_5 - UInt8(65)) <= UInt8(25))):
                    var _bs_v16_6 = text._ptr.unsafe_load[width=16](text._start + i)
                    var _bs_m16_7 = _bs_v16_6.eq(43) | (_bs_v16_6 - 48).le(9) | (_bs_v16_6 - 65).le(25)
                    if any(_bs_m16_7):
                        var _bs_k16_8 = _bs_find_first_lane16(_bs_m16_7)
                        if _bs_k16_8 > 0:
                            result.write_simd16_prefix(_bs_v16_6, _bs_k16_8)
                            i += _bs_k16_8
                    else:
                        result.write_simd16_prefix(_bs_v16_6, 16)
                        i += 16
                        if i >= n:
                            break
            elif (i + 8) <= n:
                var _bs8_b0 = text._ptr[unsafe_offset=text._start + i]
                if not ((_bs8_b0 == UInt8(43)) or ((_bs8_b0 - UInt8(48)) <= UInt8(9)) or ((_bs8_b0 - UInt8(65)) <= UInt8(25))):
                    var _bs8_v = text._ptr.unsafe_load[width=8](text._start + i)
                    var _bs8_m = _bs8_v.eq(43) | (_bs8_v - 48).le(9) | (_bs8_v - 65).le(25)
                    if any(_bs8_m):
                        var _bs8_k = _bs_find_first_lane8(_bs8_m)
                        if _bs8_k > 0:
                            result.write_simd8_prefix(_bs8_v, _bs8_k)
                            i += _bs8_k
                    else:
                        result.write_simd8_prefix(_bs8_v, 8)
                        i += 8
                        if i >= n:
                            break
        var ch: Int = Int(text._ptr[unsafe_offset=text._start + i])
        if (((UInt64(ch) - UInt64(65)) <= UInt64(25)) and ((i == 0) or (not (((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 65) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 90)) or ((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 57)))))):
            if ((i + 10) <= n):
                var candidate: _ByteSpan = text.subspan_nonneg(i, (i + 10))
                var boundary_after: Bool = True
                if not (((i + 10) == n)):
                    var _cse_ord_9: Int = text.get_ord_unchecked((i + 10))
                    boundary_after = (not (((UInt64(_cse_ord_9) - UInt64(65)) <= UInt64(25)) | ((UInt64(_cse_ord_9) - UInt64(48)) <= UInt64(9))))
                if (boundary_after and _py_bool(_bs_check_pan(candidate))):
                    result.write_lit('[REDACTED_PAN]'.as_bytes().unsafe_ptr(), 14)
                    i += 10
                    continue
        var is_num_start: Bool = (((UInt64(ch) - UInt64(48)) <= UInt64(9)) or ((ch == 43) and ((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57)))
        var boundary_before: Bool = True
        if not ((i == 0)):
            var _cse_ord_10: Int = text.get_ord_unchecked((i - 1))
            boundary_before = (not (((UInt64(_cse_ord_10) - UInt64(65)) <= UInt64(25)) | ((UInt64(_cse_ord_10) - UInt64(97)) <= UInt64(25)) | ((UInt64(_cse_ord_10) - UInt64(48)) <= UInt64(9))))
        if (is_num_start and boundary_before):
            var start_idx: Int = i
            _rl_cnt_digits = 0
            if len(_rl_hp_digits) > 0:
                _rl_hp_digits.clear()
            while (i < n):
                var curr: Int = Int(text._ptr[unsafe_offset=text._start + i])
                if ((UInt64(curr) - UInt64(48)) <= UInt64(9)):
                    _rl_append(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits, (curr - 48))
                    i += 1
                elif ((curr == 43) and (i == start_idx)):
                    i += 1
                elif (((curr == 32) | (curr == 45)) and (((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57))):
                    i += 1
                else:
                    break
            var candidate_num: _ByteSpan = text.subspan_nonneg(start_idx, i)
            var boundary_after_num: Bool = True
            if not ((i == n)):
                var _cse_ord_11: Int = text.get_ord_unchecked(i)
                boundary_after_num = (not (((UInt64(_cse_ord_11) - UInt64(65)) <= UInt64(25)) | ((UInt64(_cse_ord_11) - UInt64(97)) <= UInt64(25)) | ((UInt64(_cse_ord_11) - UInt64(48)) <= UInt64(9))))
            if (boundary_after_num and _py_bool(_ptr_check_luhn(_rl_ptr(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits), _rl_cnt_digits, False)[0])):
                result.write_lit('[REDACTED_CC]'.as_bytes().unsafe_ptr(), 13)
            elif (boundary_after_num and _py_bool(_ptr_check_verhoeff(_rl_ptr(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits), _rl_cnt_digits, False)[0])):
                result.write_lit('[REDACTED_AADHAAR]'.as_bytes().unsafe_ptr(), 18)
            elif (boundary_after_num and _py_bool(_ptr_check_phone(_rl_ptr(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits), _rl_cnt_digits, False)[0])):
                result.write_lit('[REDACTED_PHONE]'.as_bytes().unsafe_ptr(), 16)
            else:
                result.write_span(candidate_num)
            continue
        result.write_byte(UInt8(ch))
        i += 1
    return result.to_string()

@always_inline
def _native_return_origin_scrub_pii(text: _ByteSpan, _hl_ascii_fn: Int = 0) raises -> Tuple[PyObjectPtr, Int, Int]:
    var _hotloop_origin_0: Int = -1
    var _hotloop_origin_0_item: Int = -1
    var _hotloop_origin_1: Int = -1
    var _hotloop_origin_1_item: Int = -1
    var result: _ByteBuf = _ByteBuf(max(64, _len(text) + (_len(text) >> 2)))
    _hotloop_origin_1 = -2
    _hotloop_origin_1_item = 52
    var n: Int = text._len
    var i: Int = 0
    var _rl_st_digits = stack_allocation[32, Int]()
    var _rl_hp_digits = List[Int]()
    var _rl_cnt_digits: Int = 0
    while (i < n):
        if (i + 32) <= n:
            var _bs_b0_1 = text._ptr[unsafe_offset=text._start + i]
            if not ((_bs_b0_1 == UInt8(43)) or ((_bs_b0_1 - UInt8(48)) <= UInt8(9)) or ((_bs_b0_1 - UInt8(65)) <= UInt8(25))):
                while (i + 32) <= n:
                    var _bs_v_2 = text._ptr.unsafe_load[width=32](text._start + i)
                    var _bs_m_3 = _bs_v_2.eq(43) | (_bs_v_2 - 48).le(9) | (_bs_v_2 - 65).le(25)
                    if any(_bs_m_3):
                        var _bs_k_4 = _bs_find_first_lane(_bs_m_3)
                        if _bs_k_4 > 0:
                            result.write_simd32_prefix(_bs_v_2, _bs_k_4)
                            i += _bs_k_4
                            _hotloop_origin_1 = -1
                            _hotloop_origin_1_item = -1
                        break
                    result.write_simd32_prefix(_bs_v_2, 32)
                    i += 32
                    _hotloop_origin_1 = -1
                    _hotloop_origin_1_item = -1
                if i >= n:
                    break
        else:
            if (i + 16) <= n:
                var _bs_b0_16_5 = text._ptr[unsafe_offset=text._start + i]
                if not ((_bs_b0_16_5 == UInt8(43)) or ((_bs_b0_16_5 - UInt8(48)) <= UInt8(9)) or ((_bs_b0_16_5 - UInt8(65)) <= UInt8(25))):
                    var _bs_v16_6 = text._ptr.unsafe_load[width=16](text._start + i)
                    var _bs_m16_7 = _bs_v16_6.eq(43) | (_bs_v16_6 - 48).le(9) | (_bs_v16_6 - 65).le(25)
                    if any(_bs_m16_7):
                        var _bs_k16_8 = _bs_find_first_lane16(_bs_m16_7)
                        if _bs_k16_8 > 0:
                            result.write_simd16_prefix(_bs_v16_6, _bs_k16_8)
                            i += _bs_k16_8
                            _hotloop_origin_1 = -1
                            _hotloop_origin_1_item = -1
                    else:
                        result.write_simd16_prefix(_bs_v16_6, 16)
                        i += 16
                        _hotloop_origin_1 = -1
                        _hotloop_origin_1_item = -1
                        if i >= n:
                            break
            elif (i + 8) <= n:
                var _bs8_b0 = text._ptr[unsafe_offset=text._start + i]
                if not ((_bs8_b0 == UInt8(43)) or ((_bs8_b0 - UInt8(48)) <= UInt8(9)) or ((_bs8_b0 - UInt8(65)) <= UInt8(25))):
                    var _bs8_v = text._ptr.unsafe_load[width=8](text._start + i)
                    var _bs8_m = _bs8_v.eq(43) | (_bs8_v - 48).le(9) | (_bs8_v - 65).le(25)
                    if any(_bs8_m):
                        var _bs8_k = _bs_find_first_lane8(_bs8_m)
                        if _bs8_k > 0:
                            result.write_simd8_prefix(_bs8_v, _bs8_k)
                            i += _bs8_k
                            _hotloop_origin_1 = -1
                            _hotloop_origin_1_item = -1
                    else:
                        result.write_simd8_prefix(_bs8_v, 8)
                        i += 8
                        _hotloop_origin_1 = -1
                        _hotloop_origin_1_item = -1
                        if i >= n:
                            break
        var ch: Int = Int(text._ptr[unsafe_offset=text._start + i])
        if (((UInt64(ch) - UInt64(65)) <= UInt64(25)) and ((i == 0) or (not (((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 65) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 90)) or ((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 57)))))):
            if ((i + 10) <= n):
                var candidate: _ByteSpan = text.subspan_nonneg(i, (i + 10))
                var boundary_after: Bool = True
                if not (((i + 10) == n)):
                    var _cse_ord_9: Int = text.get_ord_unchecked((i + 10))
                    boundary_after = (not (((UInt64(_cse_ord_9) - UInt64(65)) <= UInt64(25)) | ((UInt64(_cse_ord_9) - UInt64(48)) <= UInt64(9))))
                if (boundary_after and _py_bool(_bs_check_pan(candidate))):
                    if result.is_empty():
                        _hotloop_origin_1 = -2
                        _hotloop_origin_1_item = 76
                    else:
                        _hotloop_origin_1 = -1
                        _hotloop_origin_1_item = -1
                    result.write_lit('[REDACTED_PAN]'.as_bytes().unsafe_ptr(), 14)
                    i += 10
                    continue
        var is_num_start: Bool = (((UInt64(ch) - UInt64(48)) <= UInt64(9)) or ((ch == 43) and ((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57)))
        var boundary_before: Bool = True
        if not ((i == 0)):
            var _cse_ord_10: Int = text.get_ord_unchecked((i - 1))
            boundary_before = (not (((UInt64(_cse_ord_10) - UInt64(65)) <= UInt64(25)) | ((UInt64(_cse_ord_10) - UInt64(97)) <= UInt64(25)) | ((UInt64(_cse_ord_10) - UInt64(48)) <= UInt64(9))))
        if (is_num_start and boundary_before):
            var start_idx: Int = i
            _rl_cnt_digits = 0
            if len(_rl_hp_digits) > 0:
                _rl_hp_digits.clear()
            while (i < n):
                var curr: Int = Int(text._ptr[unsafe_offset=text._start + i])
                if ((UInt64(curr) - UInt64(48)) <= UInt64(9)):
                    _rl_append(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits, (curr - 48))
                    i += 1
                elif ((curr == 43) and (i == start_idx)):
                    i += 1
                elif (((curr == 32) | (curr == 45)) and (((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57))):
                    i += 1
                else:
                    break
            var _hotloop_origin_index_1 = start_idx
            var _hotloop_origin_index_2 = i
            var _hotloop_origin_index_3 = 1
            var _hotloop_origin_index_4 = text.subspan(_hotloop_origin_index_1, _hotloop_origin_index_2)
            var _hotloop_origin_index_5: Int = -3 if _hotloop_origin_index_3 != 1 else -1
            var _hotloop_origin_index_6: Int = -1
            if _hotloop_origin_index_3 == 1 and (_hotloop_origin_index_1 == 0 or _hotloop_origin_index_1 <= -_len(text)) and _hotloop_origin_index_2 >= _len(text):
                _hotloop_origin_index_5 = 0
                _hotloop_origin_index_6 = -1
            var _hotloop_origin_index_7 = _hotloop_origin_index_4
            var candidate_num: _ByteSpan = _hotloop_origin_index_7
            _hotloop_origin_0 = _hotloop_origin_index_5
            _hotloop_origin_0_item = _hotloop_origin_index_6
            var boundary_after_num: Bool = True
            if not ((i == n)):
                var _cse_ord_11: Int = text.get_ord_unchecked(i)
                boundary_after_num = (not (((UInt64(_cse_ord_11) - UInt64(65)) <= UInt64(25)) | ((UInt64(_cse_ord_11) - UInt64(97)) <= UInt64(25)) | ((UInt64(_cse_ord_11) - UInt64(48)) <= UInt64(9))))
            if (boundary_after_num and _py_bool(_ptr_check_luhn(_rl_ptr(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits), _rl_cnt_digits, False)[0])):
                if result.is_empty():
                    _hotloop_origin_1 = -2
                    _hotloop_origin_1_item = 118
                else:
                    _hotloop_origin_1 = -1
                    _hotloop_origin_1_item = -1
                result.write_lit('[REDACTED_CC]'.as_bytes().unsafe_ptr(), 13)
            elif (boundary_after_num and _py_bool(_ptr_check_verhoeff(_rl_ptr(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits), _rl_cnt_digits, False)[0])):
                if result.is_empty():
                    _hotloop_origin_1 = -2
                    _hotloop_origin_1_item = 119
                else:
                    _hotloop_origin_1 = -1
                    _hotloop_origin_1_item = -1
                result.write_lit('[REDACTED_AADHAAR]'.as_bytes().unsafe_ptr(), 18)
            elif (boundary_after_num and _py_bool(_ptr_check_phone(_rl_ptr(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits), _rl_cnt_digits, False)[0])):
                if result.is_empty():
                    _hotloop_origin_1 = -2
                    _hotloop_origin_1_item = 120
                else:
                    _hotloop_origin_1 = -1
                    _hotloop_origin_1_item = -1
                result.write_lit('[REDACTED_PHONE]'.as_bytes().unsafe_ptr(), 16)
            else:
                if not (not _py_bool(candidate_num)):
                    if result.is_empty():
                        _hotloop_origin_1 = _hotloop_origin_0
                        _hotloop_origin_1_item = _hotloop_origin_0_item
                    else:
                        _hotloop_origin_1 = -1
                        _hotloop_origin_1_item = -1
                result.write_span(candidate_num)
            continue
        _hotloop_origin_1 = -1
        _hotloop_origin_1_item = -1
        var _hotloop_origin_index_8 = ch
        result.write_byte(UInt8(_hotloop_origin_index_8))
        i += 1
    if _hotloop_origin_1 != -1 and _hotloop_origin_1 != -3:
        return (PyObjectPtr(), _hotloop_origin_1, _hotloop_origin_1_item)
    return (result.to_pyobject_ptr(_hl_ascii_fn), -1, -1)
