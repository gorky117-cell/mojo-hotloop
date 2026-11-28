from std.python import Python, PythonObject
from std.python._cpython import PyObjectPtr
from std.python.bindings import PythonModuleBuilder
from std.bit import count_trailing_zeros
from std.collections import List
from std.utils import StaticTuple
from std.ffi import c_int
from std.memory import Pointer, UnsafePointer, stack_allocation
from std.os import abort
from std.sys import llvm_intrinsic
from std.sys.info import CompilationTarget
import std.math as math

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
def _checked_lshift(a: Int, count: Int) raises -> Int:
    if count < 0:
        raise Error("HOTLOOP_VALUE_ERROR: negative shift count")
    if a == 0:
        return 0
    if count > 63:
        raise Error("HOTLOOP_INTEGER_OVERFLOW: left shift overflow")
    var wide = Int128(a) << Int128(count)
    var result = Int(wide)
    if Int128(result) != wide:
        raise Error("HOTLOOP_INTEGER_OVERFLOW: left shift overflow")
    return result

@always_inline
def _checked_rshift(a: Int, count: Int) raises -> Int:
    if count < 0:
        raise Error("HOTLOOP_VALUE_ERROR: negative shift count")
    return a >> min(count, 63)

@always_inline
def _checked_neg(a: Int) raises -> Int:
    if a == -9223372036854775808:
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer negation overflow")
    return -a

@always_inline
def _checked_neg(a: Float64) -> Float64:
    return -a

@always_inline
def _checked_div(a: Float64, b: Float64) raises -> Float64:
    if b == 0.0:
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return a / b

@always_inline
def _checked_div(a: Int, b: Int) raises -> Float64:
    if b == 0:
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: division by zero")
    if a > 9007199254740992 or a < -9007199254740992 or b > 9007199254740992 or b < -9007199254740992:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: integer true division requires exact rounding")
    return Float64(a) / Float64(b)

@always_inline
def _checked_div(a: Float64, b: Int) raises -> Float64:
    if b == 0:
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return a / Float64(b)

@always_inline
def _checked_div(a: Int, b: Float64) raises -> Float64:
    if b == 0.0:
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return Float64(a) / b

@always_inline
def _checked_np_div(a: Float64, a_np: Bool, b: Float64, b_np: Bool) raises -> Float64:
    if b == 0.0:
        if a_np or b_np:
            return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar division by zero requires Python")
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return a / b

@always_inline
def _checked_np_div(a: Float64, a_np: Bool, b: Int, b_np: Bool) raises -> Float64:
    if b == 0:
        if a_np or b_np:
            return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar division by zero requires Python")
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return a / Float64(b)

@always_inline
def _checked_np_div(a: Int, a_np: Bool, b: Float64, b_np: Bool) raises -> Float64:
    if b == 0.0:
        if a_np or b_np:
            return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar division by zero requires Python")
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")
    return Float64(a) / b

@always_inline
def _checked_np_div(a: Int, a_np: Bool, b: Int, b_np: Bool) raises -> Float64:
    if a_np or b_np:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: NumPy integer true division requires Python")
    return _checked_div(a, b)

@always_inline
def _checked_floordiv(a: Int, b: Int) raises -> Int:
    if b == 0:
        return _raise_int_err("HOTLOOP_ZERO_DIVISION_ERROR: integer division or modulo by zero")
    if a == -9223372036854775808 and b == -1:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer division overflow")
    return a // b

@always_inline
def _checked_floordiv(a: Float64, b: Float64) raises -> Float64:
    return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: floating divmod requires Python rounding")

@always_inline
def _checked_floordiv(a: Float64, b: Int) raises -> Float64:
    return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: floating divmod requires Python rounding")

@always_inline
def _checked_floordiv(a: Int, b: Float64) raises -> Float64:
    return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: floating divmod requires Python rounding")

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
def _checked_pow(base: Int, exp: Int) raises -> Int:
    if exp == 2:
        return _checked_mul(base, base)
    if exp == 1:
        return base
    if exp == 0:
        return 1
    if exp == 3:
        var b2 = _checked_mul(base, base)
        return _checked_mul(b2, base)
    if exp < 0:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: negative integer exponent requires Python")
    if base == 0:
        return 0
    if base == 1:
        return 1
    if base == -1:
        return 1 if (exp % 2 == 0) else -1
    if exp > 62:
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer power overflow")
    var res: Int = 1
    var cur_base: Int = base
    var cur_exp: Int = exp
    while cur_exp > 0:
        if cur_exp % 2 == 1:
            res = _checked_mul(res, cur_base)
        cur_exp = cur_exp // 2
        if cur_exp > 0:
            cur_base = _checked_mul(cur_base, cur_base)
    return res

@always_inline
def _checked_pow(base: Float64, exp: Float64) raises -> Float64:
    if base == 0.0 and exp < 0.0:
        raise Error("HOTLOOP_ZERO_DIVISION_ERROR: 0.0 cannot be raised to a negative power")
    if base < 0.0:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: negative real power")
    var result = base ** exp
    if not math.isfinite(result):
        raise Error("HOTLOOP_PYTHON_SEMANTICS: non-finite real power")
    return result

@always_inline
def _checked_pow(base: Float64, exp: Int) raises -> Float64:
    if base == 0.0 and exp < 0:
        raise Error("HOTLOOP_ZERO_DIVISION_ERROR: 0.0 cannot be raised to a negative power")
    if exp > 9007199254740992 or exp < -9007199254740992:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: exponent exceeds exact float range")
    return _checked_pow(base, Float64(exp))

@always_inline
def _checked_pow(base: Int, exp: Float64) raises -> Float64:
    if base == 0 and exp < 0.0:
        raise Error("HOTLOOP_ZERO_DIVISION_ERROR: 0.0 cannot be raised to a negative power")
    return _checked_pow(Float64(base), exp)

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

@always_inline
def _py_int_cp(cp: Codepoint) raises -> Int:
    var o = Int(cp)
    if o >= 48 and o <= 57:
        return o - 48
    if o < 128:
        raise Error("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII int() requires Python")

struct _PyStr(Sized, Copyable, Movable):
    var _s: String
    var _ext_ptr: Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]
    var _ext_len: Int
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

    @always_inline
    def __init__(out self, ptr: UnsafePointer[UInt8, ImmUntrackedOrigin], byte_len: Int, py_len: Int):
        self._s = String()
        self._ext_ptr = ptr
        self._ext_len = byte_len
        var is_ascii = (byte_len == py_len)
        self._is_ascii = is_ascii
        self._cps = List[Codepoint]()
        if not is_ascii:
            var sp = StringSlice(unsafe_from_utf8=Span(unsafe_ptr=ptr, length=byte_len))
            self._cps = List[Codepoint](capacity=py_len)
            for cp in sp.codepoints():
                self._cps.append(cp)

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
        if self._is_ascii:
            return self._byte_len()
        return len(self._cps)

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
def _str_get(s: String, idx: Int) raises -> String:
    return _PyStr(s)[idx]

@always_inline
def _str_slice(s: String, has_start: Bool, start_val: Int, has_end: Bool, end_val: Int, step_val: Int) raises -> String:
    return _PyStr(s).slice_step(has_start, start_val, has_end, end_val, step_val)

@always_inline
def _py_ord(s: String) raises -> Int:
    var n = _len(s)
    if n != 1:
        raise Error("HOTLOOP_VALUE_ERROR: ord() expected a character, but string of length found")
    for cp in s.codepoints():
        return Int(cp)
    raise Error("HOTLOOP_VALUE_ERROR: ord() expected a character")

# Fixed C signatures: double op(double), double atan2(double, double).
# No borrowed storage, Python callback or GIL release crosses these calls.
from std.ffi import external_call, c_double
from std.memory import bitcast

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
def _checked_math_isnan(x: Float64) -> Bool:
    return math.isnan(x)

@always_inline
def _checked_math_isinf(x: Float64) -> Bool:
    return math.isinf(x)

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
def _checked_math_log(x: Float64) raises -> Float64:
    if x <= 0.0:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["log", c_double](c_double(x))

@always_inline
def _checked_math_exp(x: Float64) raises -> Float64:
    var result = external_call["exp", c_double](c_double(x))
    if math.isinf(result) and math.isfinite(x):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_atan2(y: Float64, x: Float64) raises -> Float64:
    # CPython m_atan2 returns its canonical NaN, not either input payload.
    if math.isnan(y) or math.isnan(x):
        return bitcast[DType.float64](UInt64(0x7ff8000000000000))
    return external_call["atan2", c_double](c_double(y), c_double(x))

@always_inline
def _unqualified_math() raises -> Float64:
    # The entry and transitive callers are replaced by refusal stubs before
    # emission. Never produce a numeric sentinel or evaluate application args.
    raise Error("HOTLOOP_PYTHON_SEMANTICS: unqualified math operation")

@always_inline
def _py_chr(code: Int) raises -> String:
    if code >= 0xD800 and code <= 0xDFFF:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: surrogate output requires Python")
    if code < 0 or code > 0x10FFFF:
        raise Error("HOTLOOP_VALUE_ERROR: chr() arg not in Unicode scalar range")
    return String(Codepoint(unsafe_unchecked_codepoint=UInt32(code)))

@always_inline
def _checked_abs(a: Int) raises -> Int:
    if a == -9223372036854775808:
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer abs overflow")
    return abs(a)

@always_inline
def _checked_abs(a: Float64) -> Float64:
    return abs(a)

@always_inline
def _py_ob_type_addr(obj: PythonObject) -> Int:
    var p = Pointer(to=obj).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]
    return p[unsafe_offset=1]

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

@no_inline
def _capi_check_int_slow(p: PyObjectPtr, int_tp: Int) raises -> Int:
    if _raw_ob_type_addr(p) != int_tp:
        return _raise_int_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")

@always_inline
def _capi_check_int_ptr(p: PyObjectPtr, int_tp: Int) raises -> Int:
    if _raw_ob_type_addr(p) != int_tp:
        return _capi_check_int_slow(p, int_tp)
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
    return external_call["PyFloat_AsDouble", Float64](p)

@always_inline
def _capi_check_float(arg: PythonObject, float_tp: Int) raises -> Float64:
    return _capi_check_float_ptr(arg._obj_ptr, float_tp)

@no_inline
def _raise_bool_err(msg: StringLiteral) raises -> Bool:
    raise Error(msg)

@always_inline
def _capi_check_bool_ptr(p: PyObjectPtr, bool_tp: Int, true_ptr: Int) raises -> Bool:
    if _raw_ob_type_addr(p) != bool_tp:
        return _raise_bool_err("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    return Pointer(to=p).unsafe_bitcast[Int]()[] == true_ptr

@always_inline
def _capi_check_bool(arg: PythonObject, bool_tp: Int, true_ptr: Int) raises -> Bool:
    return _capi_check_bool_ptr(arg._obj_ptr, bool_tp, true_ptr)

@always_inline
def _capi_check_str_val_ptr(p: PyObjectPtr, str_tp: Int) raises -> String:
    if _raw_ob_type_addr(p) != str_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
    var sz: Int = 0
    var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](p, Pointer(to=sz))
    if not cptr:
        external_call["PyErr_Clear", NoneType]()
        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
    return String(unsafe_from_utf8=Span(unsafe_ptr=cptr.unsafe_value(), length=sz))

@always_inline
def _capi_check_str(arg: PythonObject, str_tp: Int) raises -> String:
    return _capi_check_str_val_ptr(arg._obj_ptr, str_tp)

@always_inline
def _capi_unbox_pystr_ptr(p: PyObjectPtr, str_tp: Int) raises -> _PyStr:
    if _raw_ob_type_addr(p) != str_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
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

@no_inline
def _capi_materialize_slice_list_n_fb[M: Int](
    srcs: StaticTuple[PyObjectPtr, M],
    cnt: Int,
    buf: Pointer[Int, MutAnyOrigin],
) raises -> PyObjectPtr:
    var out = external_call["PyList_New", PyObjectPtr](cnt)
    if not out:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    for k in range(cnt):
        var off = k * 3
        _capi_push_slice_item(out, k, srcs[buf[unsafe_offset=off]], buf[unsafe_offset=off + 1], buf[unsafe_offset=off + 2])
    return out

@always_inline
def _capi_materialize_slice_list_n[M: Int](
    srcs: StaticTuple[PyObjectPtr, M],
    cnt: Int,
    buf: Pointer[Int, _],
    mat_addr: Int = 0,
) raises -> PyObjectPtr:
    var mb = buf.unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin]()
    if mat_addr != 0:
        var fn_ptr = Pointer(to=mat_addr).unsafe_bitcast[
            def(Pointer[PyObjectPtr, MutAnyOrigin], Int, Pointer[Int, MutAnyOrigin]) thin abi("C") -> PyObjectPtr
        ]()[]
        var ms = Pointer(to=srcs).unsafe_bitcast[Pointer[PyObjectPtr, MutAnyOrigin]]()[]
        var out_c = fn_ptr(ms, cnt, mb)
        if not out_c:
            return _raise_pyobj_err("MemoryError")
        return out_c
    return _capi_materialize_slice_list_n_fb(srcs, cnt, mb)

@always_inline
def _capi_unbox_float_list_ptr(p: PyObjectPtr, list_tp: Int, float_tp: Int) raises -> List[Float64]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = external_call["PyList_Size", Int](p)
    var out = List[Float64](capacity=n)
    for i in range(n):
        var item = external_call["PyList_GetItem", PyObjectPtr](p, i)
        if _raw_ob_type_addr(item) != float_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        out.append(external_call["PyFloat_AsDouble", Float64](item))
    return out^

@always_inline
def _capi_unbox_float_list(arg: PythonObject, list_tp: Int, float_tp: Int) raises -> List[Float64]:
    return _capi_unbox_float_list_ptr(arg._obj_ptr, list_tp, float_tp)

@always_inline
def _capi_unbox_int_list_ptr(p: PyObjectPtr, list_tp: Int, int_tp: Int) raises -> List[Int]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = external_call["PyList_Size", Int](p)
    var out = List[Int](capacity=n)
    for i in range(n):
        var item = external_call["PyList_GetItem", PyObjectPtr](p, i)
        if _raw_ob_type_addr(item) != int_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        var ovf = c_int(0)
        var v = external_call["PyLong_AsLongAndOverflow", Int](item, Pointer(to=ovf))
        if ovf != 0:
            raise Error("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
        out.append(v)
    return out^

@always_inline
def _capi_unbox_int_list(arg: PythonObject, list_tp: Int, int_tp: Int) raises -> List[Int]:
    return _capi_unbox_int_list_ptr(arg._obj_ptr, list_tp, int_tp)

@always_inline
def _capi_unbox_bool_list_ptr(p: PyObjectPtr, list_tp: Int, bool_tp: Int, true_ptr: Int) raises -> List[Bool]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = external_call["PyList_Size", Int](p)
    var out = List[Bool](capacity=n)
    for i in range(n):
        var item = external_call["PyList_GetItem", PyObjectPtr](p, i)
        if _raw_ob_type_addr(item) != bool_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        var addr = Pointer(to=item).unsafe_bitcast[Int]()[]
        out.append(addr == true_ptr)
    return out^

@always_inline
def _capi_unbox_bool_list(arg: PythonObject, list_tp: Int, bool_tp: Int, true_ptr: Int) raises -> List[Bool]:
    return _capi_unbox_bool_list_ptr(arg._obj_ptr, list_tp, bool_tp, true_ptr)

@always_inline
def _capi_unbox_str_list_ptr(p: PyObjectPtr, list_tp: Int, str_tp: Int) raises -> List[String]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = external_call["PyList_Size", Int](p)
    var out = List[String](capacity=n)
    for i in range(n):
        var item = external_call["PyList_GetItem", PyObjectPtr](p, i)
        if _raw_ob_type_addr(item) != str_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        var sz: Int = 0
        var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
        if not cptr:
            external_call["PyErr_Clear", NoneType]()
            raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
        out.append(String(unsafe_from_utf8=Span(unsafe_ptr=cptr.unsafe_value(), length=sz)))
    return out^

@always_inline
def _capi_unbox_str_list(arg: PythonObject, list_tp: Int, str_tp: Int) raises -> List[String]:
    return _capi_unbox_str_list_ptr(arg._obj_ptr, list_tp, str_tp)

@always_inline
def _capi_unbox_pystr_list_ptr(p: PyObjectPtr, list_tp: Int, str_tp: Int) raises -> List[_PyStr]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = external_call["PyList_Size", Int](p)
    var out = List[_PyStr](capacity=n)
    for i in range(n):
        var item = external_call["PyList_GetItem", PyObjectPtr](p, i)
        if _raw_ob_type_addr(item) != str_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        var sz: Int = 0
        var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](item, Pointer(to=sz))
        if not cptr:
            external_call["PyErr_Clear", NoneType]()
            raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")
        var py_len = external_call["PyUnicode_GetLength", Int](item)
        out.append(_PyStr(cptr.unsafe_value(), sz, py_len))
    return out^

@always_inline
def _capi_unbox_pystr_list(arg: PythonObject, list_tp: Int, str_tp: Int) raises -> List[_PyStr]:
    return _capi_unbox_pystr_list_ptr(arg._obj_ptr, list_tp, str_tp)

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

@always_inline
def _capi_box_float_list_ptr(res: List[Float64]) raises -> PyObjectPtr:
    var n = len(res)
    var py_list = external_call["PyList_New", PyObjectPtr](n)
    if not py_list:
        raise Error("MemoryError")
    for i in range(n):
        var el = external_call["PyFloat_FromDouble", PyObjectPtr](res[i])
        if not el:
            external_call["Py_DecRef", NoneType](py_list)
            raise Error("MemoryError")
        _ = external_call["PyList_SetItem", c_int](py_list, i, el)
    return py_list

@always_inline
def _capi_box_float_list(res: List[Float64]) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_float_list_ptr(res))

@always_inline
def _capi_box_bool_list_ptr(res: List[Bool]) raises -> PyObjectPtr:
    var n = len(res)
    var py_list = external_call["PyList_New", PyObjectPtr](n)
    if not py_list:
        raise Error("MemoryError")
    for i in range(n):
        var el = external_call["PyBool_FromLong", PyObjectPtr](Int(res[i]))
        if not el:
            external_call["Py_DecRef", NoneType](py_list)
            raise Error("MemoryError")
        _ = external_call["PyList_SetItem", c_int](py_list, i, el)
    return py_list

@always_inline
def _capi_box_bool_list(res: List[Bool]) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_bool_list_ptr(res))

@always_inline
def _capi_box_str_list_ptr(res: List[String]) raises -> PyObjectPtr:
    var n = len(res)
    var py_list = external_call["PyList_New", PyObjectPtr](n)
    if not py_list:
        raise Error("MemoryError")
    for i in range(n):
        var s = res[i]
        var el = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](s.as_bytes().unsafe_ptr(), s.byte_length())
        _ = s^
        if not el:
            external_call["Py_DecRef", NoneType](py_list)
            raise Error("MemoryError")
        _ = external_call["PyList_SetItem", c_int](py_list, i, el)
    return py_list

@always_inline
def _capi_box_str_list(res: List[String]) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_str_list_ptr(res))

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
def _py_bool(x: _ByteSpan) -> Bool:
    return x._len > 0

@always_inline
def _len(x: _ByteSpan) -> Int:
    return x._len

@always_inline
def _checked_digit_ord(c: Int) raises -> Int:
    if c >= 48 and c <= 57:
        return c - 48
    raise Error("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")

struct _ByteBuf(Sized, Movable):
    var _inline: UnsafePointer[UInt8, MutUntrackedOrigin]
    var _buf: List[UInt8]
    var _len: Int
    var _cap: Int
    var _heap: Bool

    @always_inline
    def __init__(out self, init_cap: Int = 64):
        self._inline = stack_allocation[128, UInt8]().unsafe_origin_cast[MutUntrackedOrigin]()
        self._len = 0
        if init_cap <= 128:
            self._buf = List[UInt8]()
            self._cap = 128
            self._heap = False
        else:
            self._buf = List[UInt8](capacity=init_cap)
            self._buf.resize(unsafe_uninit_length=init_cap)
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
            if self._len > 0:
                _ = external_call["memcpy", Int](self._buf.unsafe_ptr(), self._inline, self._len)
            self._heap = True
            self._cap = new_cap
        else:
            self._buf.resize(unsafe_uninit_length=new_cap)
            self._cap = new_cap

    @always_inline
    def write_byte(mut self, b: UInt8):
        if self._len >= self._cap:
            self._grow(1)
        if self._heap:
            self._buf.unsafe_ptr()[unsafe_offset=self._len] = b
        else:
            self._inline[unsafe_offset=self._len] = b
        self._len += 1

    @always_inline
    def write_byte2(mut self, b0: UInt8, b1: UInt8):
        if self._len + 2 > self._cap:
            self._grow(2)
        if self._heap:
            var p = self._buf.unsafe_ptr()
            p[unsafe_offset=self._len] = b0
            p[unsafe_offset=self._len + 1] = b1
        else:
            self._inline[unsafe_offset=self._len] = b0
            self._inline[unsafe_offset=self._len + 1] = b1
        self._len += 2

    @always_inline
    def write_simd32_prefix(mut self, v: SIMD[DType.uint8, 32], k: Int):
        if self._len + 32 > self._cap:
            self._grow(32)
        var base = self._buf.unsafe_ptr() if self._heap else self._inline
        base.unsafe_store[width=32](self._len, v)
        self._len += k

    @always_inline
    def write_bytes(mut self, p: UnsafePointer[UInt8, _], n: Int):
        if n <= 0:
            return
        if self._len + n > self._cap:
            self._grow(n)
        var base = self._buf.unsafe_ptr() if self._heap else self._inline
        var dst = base.unsafe_offset(self._len)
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
    def to_string(self) -> String:
        if self._len == 0:
            return String()
        var src = self._buf.unsafe_ptr() if self._heap else self._inline
        var out = String(unsafe_from_utf8=Span(unsafe_ptr=src, length=self._len))
        _ = self
        return out^

    @always_inline
    def to_pyobject_ptr(self) raises -> PyObjectPtr:
        var src = self._buf.unsafe_ptr() if self._heap else self._inline
        var el = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](src, self._len)
        _ = self
        if not el:
            external_call["PyErr_Clear", NoneType]()
            return _raise_pyobj_err("MemoryError")
        return el

@always_inline
def _str_join(sep: String, parts: List[String]) -> String:
    var n = _len(parts)
    if n == 0:
        return String()
    if n == 1:
        return parts[0]
    var sep_len = sep.byte_length()
    var cap = sep_len * (n - 1)
    for k in range(n):
        cap += parts[k].byte_length()
    var buf = _ByteBuf(cap)
    var sep_ptr = sep.as_bytes().unsafe_ptr()
    buf.write_str(parts[0])
    for k in range(1, n):
        if sep_len > 0:
            buf.write_bytes(sep_ptr, sep_len)
        buf.write_str(parts[k])
    _ = sep
    return buf.to_string()

@always_inline
def _str_join(sep: String, parts: List[_PyStr]) -> String:
    var n = _len(parts)
    if n == 0:
        return String()
    if n == 1:
        return parts[0].to_string()
    var sep_len = sep.byte_length()
    var cap = sep_len * (n - 1)
    for k in range(n):
        cap += parts[k]._ext_len if parts[k]._ext_ptr else parts[k]._s.byte_length()
    var buf = _ByteBuf(cap)
    var sep_ptr = sep.as_bytes().unsafe_ptr()
    buf.write_pystr(parts[0])
    for k in range(1, n):
        if sep_len > 0:
            buf.write_bytes(sep_ptr, sep_len)
        buf.write_pystr(parts[k])
    _ = sep
    return buf.to_string()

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
    var sz: Int = 0
    var cptr = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](p, Pointer(to=sz))
    if not cptr:
        return _capi_unbox_utf8_slow(p, str_tp)
    return _ByteSpan(cptr.unsafe_value(), 0, sz, sz)

@always_inline
def _capi_unbox_utf8(arg: PythonObject, str_tp: Int) raises -> _ByteSpan:
    return _capi_unbox_utf8_ptr(arg._obj_ptr, str_tp)

@always_inline
def _capi_box_str_ptr(s: String) raises -> PyObjectPtr:
    var el = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](s.as_bytes().unsafe_ptr(), s.byte_length())
    _ = s
    if not el:
        external_call["PyErr_Clear", NoneType]()
        return _raise_pyobj_err("MemoryError")
    return el

@always_inline
def _capi_box_str(s: String) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_str_ptr(s))

@always_inline
def _capi_fresh_str_ptr(s: String) raises -> PyObjectPtr:
    var _owners = Python.import_module("hotloop._provenance")
    var _fs = _owners.fresh_string(_capi_box_str(s))
    var _fp = _fs._obj_ptr
    external_call["Py_IncRef", NoneType](_fp)
    _ = _fs^
    return _fp

@always_inline
def _capi_make_capsule(ptr: UnsafePointer[NoneType, MutAnyOrigin]) raises -> PythonObject:
    var cap = external_call["PyCapsule_New", PyObjectPtr](ptr, Int(0), Int(0))
    if not cap:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    return PythonObject(from_owned=cap)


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
        var text = _capi_unbox_utf8_ptr(args_ptr[unsafe_offset=0], _fc_tp_str_tp)
        var _hotloop_origin_result = _native_return_origin_scrub_pii(text)
        if _hotloop_origin_result[1] == -2:
            var _cp = pool_ptr[unsafe_offset=_hotloop_origin_result[2]]
            external_call["Py_IncRef", NoneType](_cp)
            return _cp
        if _hotloop_origin_result[1] == 0:
            var _ap = args_ptr[unsafe_offset=0]
            external_call["Py_IncRef", NoneType](_ap)
            return _ap
        return _hotloop_origin_result[0]
    except e:
        var _err_s = String(e)
        err_out[] = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](_err_s.as_bytes().unsafe_ptr(), _err_s.byte_length())
        return PyObjectPtr()

def _hotloop_context_spec_impl() raises -> PythonObject:
    return PythonObject(String('{"builtins":{"check_luhn":["len","range"],"check_pan":["len","range"],"check_phone":["len"],"check_verhoeff":["len","range"],"scrub_pii":["int","len"]},"calls":{"check_luhn":[],"check_pan":[],"check_phone":[],"check_verhoeff":[],"scrub_pii":["check_luhn","check_pan","check_phone","check_verhoeff"]},"canonical":[0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,43,44,45,48,49,53,56,57,59,61,63,65,66,67,68,70,72,74,77,81,82,84,86,87,89,91,93,95,97,101,103,106,107,109,111,121],"codes":{"check_luhn":"b7ddaff453a545c044096974b68576a01f56e957054cf51c61ced1d6b7883ecd","check_pan":"75bab45b808ef52c814a78ffb4de7ec10b0d44fbfe12c20ef1190d507523629f","check_phone":"c84a00dd49aced46f138e8fb0e10f3a373be1a25062c87545318959ed615092c","check_verhoeff":"47102f3abbbe9baac5e5879c8b36ef438deab35bba78e10a30c8c6d5535cab89","scrub_pii":"97aed1cdd5f59be96c6a469431e0ad1b1b06f303a91411d03220f0b459ca3b8b"},"constants":[["check_luhn",1],["check_luhn",2],["check_luhn",3],["check_luhn",4],["check_luhn",5],["check_luhn",5],["check_luhn",5],["check_luhn",6],["check_luhn",6],["check_luhn",7],["check_luhn",4],["check_verhoeff",1],["check_verhoeff",2],["check_verhoeff",3],["check_verhoeff",4],["check_verhoeff",2],["check_verhoeff",3],["check_verhoeff",7],["check_verhoeff",8],["check_verhoeff",9],["check_verhoeff",8],["check_verhoeff",3],["check_phone",1],["check_phone",2],["check_phone",3],["check_phone",4],["check_phone",2],["check_phone",2],["check_phone",5],["check_phone",3],["check_phone",6],["check_phone",2],["check_phone",7],["check_phone",5],["check_phone",5],["check_phone",8],["check_phone",3],["check_phone",9],["check_pan",1],["check_pan",2],["check_pan",3],["check_pan",4],["check_pan",5],["check_pan",2],["check_pan",3],["check_pan",6],["check_pan",7],["check_pan",8],["check_pan",2],["check_pan",6],["check_pan",4],["check_pan",5],["scrub_pii",1],["scrub_pii",2],["scrub_pii",3],["scrub_pii",4],["scrub_pii",2],["scrub_pii",5],["scrub_pii",3],["scrub_pii",5],["scrub_pii",4],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",8],["scrub_pii",8],["scrub_pii",8],["scrub_pii",8],["scrub_pii",3],["scrub_pii",8],["scrub_pii",4],["scrub_pii",8],["scrub_pii",6],["scrub_pii",8],["scrub_pii",7],["scrub_pii",9],["scrub_pii",8],["scrub_pii",6],["scrub_pii",7],["scrub_pii",10],["scrub_pii",5],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",2],["scrub_pii",5],["scrub_pii",3],["scrub_pii",5],["scrub_pii",4],["scrub_pii",5],["scrub_pii",11],["scrub_pii",5],["scrub_pii",12],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",6],["scrub_pii",7],["scrub_pii",5],["scrub_pii",10],["scrub_pii",5],["scrub_pii",13],["scrub_pii",14],["scrub_pii",5],["scrub_pii",5],["scrub_pii",6],["scrub_pii",5],["scrub_pii",7],["scrub_pii",5],["scrub_pii",3],["scrub_pii",4],["scrub_pii",11],["scrub_pii",12],["scrub_pii",6],["scrub_pii",7],["scrub_pii",15],["scrub_pii",16],["scrub_pii",17],["scrub_pii",5]],"math":{"check_luhn":[],"check_pan":[],"check_phone":[],"check_verhoeff":[],"scrub_pii":[]},"profile":"cpython-3.12.16-pylong30-linux-x86_64-gil","version":1}'))

def _hotloop_capsules_v1_impl() raises -> PythonObject:
    var caps = Python.dict()
    var _fv_4 = _fc_scrub_pii
    caps['scrub_pii'] = _capi_make_capsule(Pointer(to=_fv_4).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])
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
    if ((n < 13) or (n > 19)):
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

@always_inline
def _native_check_luhn(digits: List[Int]) raises -> Bool:
    var n: Int = _len(digits)
    if ((n < 13) or (n > 19)):
        return False
    var total: Int = 0
    var parity: Int = (n & 1)
    for i in range(n):
        var d: Int = digits[i]
        if ((i & 1) == parity):
            d = _checked_mul(d, 2)
            if (d > 9):
                d = _checked_sub(d, 9)
        total = _checked_add(total, d)
    return (_checked_mod(total, 10) == 0)

@always_inline
def _native_return_origin_check_luhn(digits: List[Int]) raises -> Tuple[Bool, Int, Int]:
    var n: Int = _len(digits)
    if ((n < 13) or (n > 19)):
        return (False, -2, 2)
    var total: Int = 0
    var parity: Int = (n & 1)
    for i in range(n):
        var d: Int = digits[i]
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

def _native_check_verhoeff(digits: List[Int]) raises -> Bool:
    var n: Int = _len(digits)
    if (n != 12):
        return False
    if (digits[0] < 2):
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
    if (digits[0] < 2):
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

@always_inline
def _native_check_phone(digits: List[Int]) raises -> Bool:
    var n: Int = _len(digits)
    if (n == 10):
        return (digits[0] >= 6)
    elif ((n == 11) and (digits[0] == 0)):
        return (digits[1] >= 6)
    elif ((n == 12) and (digits[0] == 9) and (digits[1] == 1)):
        return (digits[2] >= 6)
    return False

@always_inline
def _native_return_origin_check_phone(digits: List[Int]) raises -> Tuple[Bool, Int, Int]:
    var n: Int = _len(digits)
    if (n == 10):
        return ((digits[0] >= 6), -1, -1)
    elif ((n == 11) and (digits[0] == 0)):
        return ((digits[1] >= 6), -1, -1)
    elif ((n == 12) and (digits[0] == 9) and (digits[1] == 1)):
        return ((digits[2] >= 6), -1, -1)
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

def _bs_check_pan(s: _ByteSpan) raises -> Bool:
    if (s._len != 10):
        return False
    for i in range(5):
        var ch: Int = Int(s._ptr[unsafe_offset=s._start + i])
        if ((ch < 65) or (ch > 90)):
            return False
    for i in range(5, 9):
        var ch: Int = Int(s._ptr[unsafe_offset=s._start + i])
        if ((ch < 48) or (ch > 57)):
            return False
    var ch_last: Int = Int(s._ptr[unsafe_offset=s._start + 9])
    return ((ch_last >= 65) and (ch_last <= 90))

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
            while (i + 32) <= n:
                var _bs_v_1 = text._ptr.unsafe_load[width=32](text._start + i)
                var _bs_m_2 = _bs_v_1.eq(43) | (_bs_v_1 - 48).le(9) | (_bs_v_1 - 65).le(25)
                if any(_bs_m_2):
                    var _bs_k_3 = _bs_find_first_lane(_bs_m_2)
                    if _bs_k_3 > 0:
                        result.write_simd32_prefix(_bs_v_1, _bs_k_3)
                        i += _bs_k_3
                    break
                result.write_simd32_prefix(_bs_v_1, 32)
                i += 32
            if i >= n:
                break
        var ch: Int = Int(text._ptr[unsafe_offset=text._start + i])
        if ((ch >= 65) and (ch <= 90) and ((i == 0) or (not (((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 65) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 90)) or ((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 57)))))):
            if ((i + 10) <= n):
                var candidate: _ByteSpan = text.subspan(i, (i + 10))
                var boundary_after: Bool = True
                if not (((i + 10) == n)):
                    var _cse_ord_4: Int = text.get_ord_unchecked((i + 10))
                    boundary_after = (not (((_cse_ord_4 >= 65) and (_cse_ord_4 <= 90)) or ((_cse_ord_4 >= 48) and (_cse_ord_4 <= 57))))
                if (boundary_after and _py_bool(_bs_check_pan(candidate))):
                    result.write_lit('[REDACTED_PAN]'.as_bytes().unsafe_ptr(), 14)
                    i += 10
                    continue
        var is_num_start: Bool = (((ch >= 48) and (ch <= 57)) or ((ch == 43) and ((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57)))
        var boundary_before: Bool = True
        if not ((i == 0)):
            var _cse_ord_5: Int = text.get_ord_unchecked((i - 1))
            boundary_before = (not (((_cse_ord_5 >= 65) and (_cse_ord_5 <= 90)) or ((_cse_ord_5 >= 97) and (_cse_ord_5 <= 122)) or ((_cse_ord_5 >= 48) and (_cse_ord_5 <= 57))))
        if (is_num_start and boundary_before):
            var start_idx: Int = i
            _rl_cnt_digits = 0
            if len(_rl_hp_digits) > 0:
                _rl_hp_digits.clear()
            while (i < n):
                var curr: Int = Int(text._ptr[unsafe_offset=text._start + i])
                if ((curr >= 48) and (curr <= 57)):
                    _rl_append(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits, (curr - 48))
                    i += 1
                elif ((curr == 43) and (i == start_idx)):
                    i += 1
                elif (((curr == 32) or (curr == 45)) and (((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57))):
                    i += 1
                else:
                    break
            var candidate_num: _ByteSpan = text.subspan(start_idx, i)
            var boundary_after_num: Bool = True
            if not ((i == n)):
                var _cse_ord_6: Int = text.get_ord_unchecked(i)
                boundary_after_num = (not (((_cse_ord_6 >= 65) and (_cse_ord_6 <= 90)) or ((_cse_ord_6 >= 97) and (_cse_ord_6 <= 122)) or ((_cse_ord_6 >= 48) and (_cse_ord_6 <= 57))))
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
def _native_return_origin_scrub_pii(text: _ByteSpan) raises -> Tuple[PyObjectPtr, Int, Int]:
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
            while (i + 32) <= n:
                var _bs_v_1 = text._ptr.unsafe_load[width=32](text._start + i)
                var _bs_m_2 = _bs_v_1.eq(43) | (_bs_v_1 - 48).le(9) | (_bs_v_1 - 65).le(25)
                if any(_bs_m_2):
                    var _bs_k_3 = _bs_find_first_lane(_bs_m_2)
                    if _bs_k_3 > 0:
                        result.write_simd32_prefix(_bs_v_1, _bs_k_3)
                        i += _bs_k_3
                        _hotloop_origin_1 = -1
                        _hotloop_origin_1_item = -1
                    break
                result.write_simd32_prefix(_bs_v_1, 32)
                i += 32
                _hotloop_origin_1 = -1
                _hotloop_origin_1_item = -1
            if i >= n:
                break
        var ch: Int = Int(text._ptr[unsafe_offset=text._start + i])
        if ((ch >= 65) and (ch <= 90) and ((i == 0) or (not (((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 65) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 90)) or ((Int(text._ptr[unsafe_offset=text._start + (i - 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i - 1)]) <= 57)))))):
            if ((i + 10) <= n):
                var candidate: _ByteSpan = text.subspan(i, (i + 10))
                var boundary_after: Bool = True
                if not (((i + 10) == n)):
                    var _cse_ord_4: Int = text.get_ord_unchecked((i + 10))
                    boundary_after = (not (((_cse_ord_4 >= 65) and (_cse_ord_4 <= 90)) or ((_cse_ord_4 >= 48) and (_cse_ord_4 <= 57))))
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
        var is_num_start: Bool = (((ch >= 48) and (ch <= 57)) or ((ch == 43) and ((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57)))
        var boundary_before: Bool = True
        if not ((i == 0)):
            var _cse_ord_5: Int = text.get_ord_unchecked((i - 1))
            boundary_before = (not (((_cse_ord_5 >= 65) and (_cse_ord_5 <= 90)) or ((_cse_ord_5 >= 97) and (_cse_ord_5 <= 122)) or ((_cse_ord_5 >= 48) and (_cse_ord_5 <= 57))))
        if (is_num_start and boundary_before):
            var start_idx: Int = i
            _rl_cnt_digits = 0
            if len(_rl_hp_digits) > 0:
                _rl_hp_digits.clear()
            while (i < n):
                var curr: Int = Int(text._ptr[unsafe_offset=text._start + i])
                if ((curr >= 48) and (curr <= 57)):
                    _rl_append(_rl_st_digits.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_digits, _rl_cnt_digits, (curr - 48))
                    i += 1
                elif ((curr == 43) and (i == start_idx)):
                    i += 1
                elif (((curr == 32) or (curr == 45)) and (((i + 1) < n) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) >= 48) and (Int(text._ptr[unsafe_offset=text._start + (i + 1)]) <= 57))):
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
                var _cse_ord_6: Int = text.get_ord_unchecked(i)
                boundary_after_num = (not (((_cse_ord_6 >= 65) and (_cse_ord_6 <= 90)) or ((_cse_ord_6 >= 97) and (_cse_ord_6 <= 122)) or ((_cse_ord_6 >= 48) and (_cse_ord_6 <= 57))))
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
    if _hotloop_origin_1 != -1:
        return (PyObjectPtr(), _hotloop_origin_1, _hotloop_origin_1_item)
    return (result.to_pyobject_ptr(), -1, -1)
