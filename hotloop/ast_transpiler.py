# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import ast
import copy
import json
import math as _py_math
import re
import sys
import sysconfig

_CAN_INLINE_CPY312_INCREF = (
    sys.version_info[:2] == (3, 12)
    and sys.byteorder == "little"
    and sys.maxsize > (1 << 32)
    and not sysconfig.get_config_var("Py_DEBUG")
    and not sysconfig.get_config_var("Py_TRACE_REFS")
    and not sysconfig.get_config_var("Py_GIL_DISABLED")
    and not hasattr(sys, "gettotalrefcount")
)
from . import _opt_analysis
from . import _provenance
from . import _return_origin
import inspect
from typing import Dict, List, Optional, Set, Tuple, Any

TYPE_MAP = {
    "int": "Int",
    "float": "Float64",
    "bool": "Bool",
    "str": "String",
    "list[int]": "List[Int]",
    "list[float]": "List[Float64]",
    "list[bool]": "List[Bool]",
    "list[str]": "List[String]",
}

PY_CONVERT_MAP = {
    "int": "Int(py={var})",
    "float": "Float64(py={var})",
    "bool": "Bool(py={var})",
    "str": "String(py={var})",
    "list[str]": "List[String]()",
}

MOJO_RESERVED_IDENTIFIERS = frozenset({
    "fn", "var", "struct", "ref", "trait", "comptime", "Self",
})
MOJO_PARAM_KEYWORDS = MOJO_RESERVED_IDENTIFIERS | frozenset({
    "mut", "out", "owned", "borrowed", "inout", "read",
})

def parse_type_annotation(node: Optional[ast.AST]) -> Tuple[str, str, Optional[str]]:
    """
    Parses a Python AST type annotation node.
    Returns:
        (canonical_py_type, mojo_type, item_type_or_none)
    """
    if node is None:
        raise ASTTranspileError("Missing type annotation")

    if isinstance(node, ast.Name):
        t_id = node.id
        if t_id == "int":
            return "int", "Int", None
        elif t_id == "float":
            return "float", "Float64", None
        elif t_id == "bool":
            return "bool", "Bool", None
        elif t_id == "str":
            return "str", "String", None
        elif t_id in ("ndarray", "NDArray"):
            return "list[float]", "List[Float64]", "float"
        elif t_id in ("list", "List"):
            raise ASTTranspileError("Generic list must have element type, e.g. list[float] or list[int]")
        else:
            raise ASTTranspileError(f"Unsupported type '{t_id}'. Supported: int, float, bool, str, list[int], list[float]")

    elif isinstance(node, ast.Attribute):
        if node.attr in ("ndarray", "NDArray") or (isinstance(node.value, ast.Name) and node.value.id in ("np", "numpy")):
            return "list[float]", "List[Float64]", "float"
        raise ASTTranspileError(f"Unsupported type annotation attribute: {ast.dump(node)}")

    elif isinstance(node, ast.Subscript):
        is_list = isinstance(node.value, ast.Name) and node.value.id in ("list", "List")
        is_ndarray = (
            (isinstance(node.value, ast.Name) and node.value.id in ("ndarray", "NDArray"))
            or (isinstance(node.value, ast.Attribute) and node.value.attr in ("ndarray", "NDArray"))
        )
        if is_list or is_ndarray:
            elem_node = node.slice
            elem_id = ""
            if isinstance(elem_node, ast.Name):
                elem_id = elem_node.id
            elif isinstance(elem_node, ast.Attribute):
                elem_id = elem_node.attr
            if elem_id in ("int", "int64", "Int64", "int32"):
                return "list[int]", "List[Int]", "int"
            elif elem_id in ("float", "float64", "Float64", "float32"):
                return "list[float]", "List[Float64]", "float"
            elif elem_id == "bool":
                return "list[bool]", "List[Bool]", "bool"
            elif elem_id == "str":
                return "list[str]", "List[String]", "str"
            else:
                if is_ndarray:
                    return "list[float]", "List[Float64]", "float"
                raise ASTTranspileError(f"Unsupported list element type '{elem_id}'. Supported: int, float, bool, str")
        else:
            raise ASTTranspileError(f"Unsupported subscripted type annotation: {ast.dump(node)}")

    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        parsed = ast.parse(node.value, mode="eval")
        return parse_type_annotation(parsed.body)

    raise ASTTranspileError(f"Unsupported type annotation expression: {type(node).__name__}")


def parse_local_dict_type(node: Optional[ast.AST]) -> Optional[Tuple[str, str, str]]:
    """Parse local-only typed dict annotation (`dict[int|str, int|float|bool|str]`)."""
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in ("dict", "Dict"):
        if isinstance(node.slice, ast.Tuple) and len(node.slice.elts) == 2:
            try:
                k_py, k_mj, k_el = parse_type_annotation(node.slice.elts[0])
                v_py, v_mj, v_el = parse_type_annotation(node.slice.elts[1])
            except ASTTranspileError:
                return None
            if k_el is None and v_el is None and k_py in ("int", "str") and v_py in ("int", "float", "bool", "str"):
                return f"Dict[{k_mj}, {v_mj}]", k_mj, v_mj
    return None


def parse_local_tuple_type(node: Optional[ast.AST]) -> Optional[Tuple[str, str, Optional[str]]]:
    """Parse helper/local fixed tuple type annotation (`tuple[int, float, ...]`)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return parse_local_tuple_type(ast.parse(node.value, mode="eval").body)
        except Exception:
            return None
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in ("tuple", "Tuple"):
        elts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        if not elts:
            return None
        py_parts: List[str] = []
        mj_parts: List[str] = []
        for el in elts:
            if isinstance(el, ast.Constant) and el.value is Ellipsis:
                return None
            try:
                ep, em, eel = parse_type_annotation(el)
            except ASTTranspileError:
                return None
            if eel is not None or em not in ("Int", "Float64", "Bool", "String"):
                return None
            py_parts.append(ep)
            mj_parts.append(em)
        return f"tuple[{', '.join(py_parts)}]", f"Tuple[{', '.join(mj_parts)}]", None
    return None


def parse_local_set_type(node: Optional[ast.AST]) -> Optional[Tuple[str, str, str]]:
    """Parse local-only typed set annotation (`set[int|str]`)."""
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in ("set", "Set"):
        try:
            k_py, k_mj, k_el = parse_type_annotation(node.slice)
        except ASTTranspileError:
            return None
        if k_el is None and k_py in ("int", "str"):
            return f"Set[{k_mj}]", k_mj, f"Dict[{k_mj}, UInt8]"
    return None

CHECKED_HELPERS_MOJO = """# Checked Arithmetic and Error Signaling Helpers (Mojo 1.2.0)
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
def _raise_key_err(msg: StringLiteral) raises:
    raise Error(msg)

@no_inline
def _capi_set_err_out(e: Error, err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin]) -> PyObjectPtr:
    var _err_s = String(e)
    err_out[] = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](_err_s.as_bytes().unsafe_ptr(), _err_s.byte_length())
    return PyObjectPtr()

@no_inline
def _raise_span_err(msg: StringLiteral) raises -> Tuple[Int, Int]:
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
def _hl_neumaier_step(mut s: Float64, mut c: Float64, y: Float64):
    var t = s + y
    if (t - t) == 0.0 and ((s != 0.0) or (y != 0.0)):
        c += ((s - t) + y) if abs(s) >= abs(y) else ((y - t) + s)
    s = t

@always_inline
def _hl_neumaier_step4(mut sv: SIMD[DType.float64, 4], mut cv: SIMD[DType.float64, 4], y: SIMD[DType.float64, 4]):
    var t = sv + y
    var corr = abs(sv).ge(abs(y)).select((sv - t) + y, (y - t) + sv)
    var apply = (t - t).eq(0.0) & (sv.ne(0.0) | y.ne(0.0))
    cv += apply.select(corr, SIMD[DType.float64, 4](0.0))
    sv = t

@always_inline
def _hl_neumaier_finish(s: Float64, c: Float64) -> Float64:
    return (s + c) if (s - s) == 0.0 else s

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
        return _raise_int_err("HOTLOOP_VALUE_ERROR: negative shift count")
    if a == 0:
        return 0
    if count > 63:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: left shift overflow")
    var wide = Int128(a) << Int128(count)
    var result = Int(wide)
    if Int128(result) != wide:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: left shift overflow")
    return result

@always_inline
def _checked_rshift(a: Int, count: Int) raises -> Int:
    if count < 0:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: negative shift count")
    return a >> min(count, 63)

@always_inline
def _checked_neg(a: Int) raises -> Int:
    if a == -9223372036854775808:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer negation overflow")
    return -a

@always_inline
def _checked_neg(a: Float64) -> Float64:
    return -a

@always_inline
def _py_range_len(start: Int, stop: Int, step: Int) raises -> Int:
    if step == 0:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: range() arg 3 must not be zero")
    if step > 0:
        if stop <= start:
            return 0
        return Int((Int128(stop) - Int128(start) - Int128(1)) // Int128(step) + Int128(1))
    if stop >= start:
        return 0
    return Int((Int128(start) - Int128(stop) - Int128(1)) // Int128(-step) + Int128(1))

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
        return _raise_int_err("HOTLOOP_PYTHON_SEMANTICS: negative integer exponent requires Python")
    if base == 0:
        return 0
    if base == 1:
        return 1
    if base == -1:
        return 1 if (exp % 2 == 0) else -1
    if exp > 62:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer power overflow")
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
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: 0.0 cannot be raised to a negative power")
    if base < 0.0:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: negative real power")
    var result = base ** exp
    if not math.isfinite(result):
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: non-finite real power")
    return result

@always_inline
def _checked_pow(base: Float64, exp: Int) raises -> Float64:
    if base == 0.0 and exp < 0:
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: 0.0 cannot be raised to a negative power")
    if exp > 9007199254740992 or exp < -9007199254740992:
        return _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: exponent exceeds exact float range")
    return _checked_pow(base, Float64(exp))

@always_inline
def _checked_pow(base: Int, exp: Float64) raises -> Float64:
    if base == 0 and exp < 0.0:
        return _raise_math_err("HOTLOOP_ZERO_DIVISION_ERROR: 0.0 cannot be raised to a negative power")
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
def _py_seq_get[T: Copyable](xs: List[T], idx: Int) raises -> T:
    return xs[_checked_list_index(idx, len(xs))].copy()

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

@always_inline
def _py_int_cp(cp: Codepoint) raises -> Int:
    var o = Int(cp)
    if o >= 48 and o <= 57:
        return o - 48
    if o < 128:
        raise Error("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII int() requires Python")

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
def _py_bool(x: _PyListStrView) -> Bool:
    return x._len > 0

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

@always_inline
def _py_ord(cp: Codepoint) -> Int:
    return Int(cp)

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
def _checked_math_fabs(x: Float64) -> Float64:
    return abs(x)

@always_inline
def _checked_math_hypot(x: Float64, y: Float64) raises -> Float64:
    var result = external_call["hypot", c_double](c_double(x), c_double(y))
    if math.isinf(result) and math.isfinite(x) and math.isfinite(y):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_tan(x: Float64) raises -> Float64:
    if math.isinf(x):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["tan", c_double](c_double(x))

@always_inline
def _checked_math_expm1(x: Float64) raises -> Float64:
    var result = external_call["expm1", c_double](c_double(x))
    if math.isinf(result) and math.isfinite(x):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_log1p(x: Float64) raises -> Float64:
    if x <= -1.0:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["log1p", c_double](c_double(x))

@always_inline
def _checked_math_log2(x: Float64) raises -> Float64:
    if x <= 0.0:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["log2", c_double](c_double(x))

@always_inline
def _checked_math_log10(x: Float64) raises -> Float64:
    if x <= 0.0:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["log10", c_double](c_double(x))

@always_inline
def _checked_math_sinh(x: Float64) raises -> Float64:
    var result = external_call["sinh", c_double](c_double(x))
    if math.isinf(result) and math.isfinite(x):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_cosh(x: Float64) raises -> Float64:
    var result = external_call["cosh", c_double](c_double(x))
    if math.isinf(result) and math.isfinite(x):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_tanh(x: Float64) -> Float64:
    return external_call["tanh", c_double](c_double(x))

@always_inline
def _checked_math_asin(x: Float64) raises -> Float64:
    if abs(x) > 1.0 or math.isinf(x):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["asin", c_double](c_double(x))

@always_inline
def _checked_math_acos(x: Float64) raises -> Float64:
    if abs(x) > 1.0 or math.isinf(x):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["acos", c_double](c_double(x))

@always_inline
def _checked_math_atan(x: Float64) -> Float64:
    return external_call["atan", c_double](c_double(x))

@always_inline
def _checked_math_copysign(x: Float64, y: Float64) -> Float64:
    return external_call["copysign", c_double](c_double(x), c_double(y))

@always_inline
def _checked_math_isfinite(x: Float64) -> Bool:
    return math.isfinite(x)

@always_inline
def _checked_math_radians(x: Float64) -> Float64:
    return x * 0.017453292519943295

@always_inline
def _checked_math_degrees(x: Float64) -> Float64:
    return x * 57.29577951308232

@always_inline
def _checked_math_erf(x: Float64) -> Float64:
    return external_call["erf", c_double](c_double(x))

@always_inline
def _checked_math_erfc(x: Float64) -> Float64:
    return external_call["erfc", c_double](c_double(x))

@always_inline
def _checked_math_asinh(x: Float64) -> Float64:
    return external_call["asinh", c_double](c_double(x))

@always_inline
def _checked_math_acosh(x: Float64) raises -> Float64:
    if not math.isnan(x) and x < 1.0:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["acosh", c_double](c_double(x))

@always_inline
def _checked_math_atanh(x: Float64) raises -> Float64:
    if not math.isnan(x) and (x <= -1.0 or x >= 1.0):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["atanh", c_double](c_double(x))

@always_inline
def _checked_math_gamma(x: Float64) raises -> Float64:
    if (math.isfinite(x) and x <= 0.0 and external_call["trunc", c_double](c_double(x)) == x) or (math.isinf(x) and x < 0.0):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    var result = external_call["tgamma", c_double](c_double(x))
    if math.isinf(result) and math.isfinite(x):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_lgamma(x: Float64) raises -> Float64:
    if math.isfinite(x) and x <= 0.0 and external_call["trunc", c_double](c_double(x)) == x:
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    var result = external_call["lgamma", c_double](c_double(x))
    if math.isinf(result) and math.isfinite(x):
        raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return result

@always_inline
def _checked_math_fmod(x: Float64, y: Float64) raises -> Float64:
    if math.isnan(x) or math.isnan(y):
        return external_call["fmod", c_double](c_double(x), c_double(y))
    if y == 0.0 or math.isinf(x):
        raise Error("HOTLOOP_VALUE_ERROR: math domain error")
    return external_call["fmod", c_double](c_double(x), c_double(y))

@always_inline
def _simd_hypot(
    x: SIMD[DType.float64, 4], y: SIMD[DType.float64, 4], vm_hypot: Int
) raises -> SIMD[DType.float64, 4]:
    var res: SIMD[DType.float64, 4]
    if vm_hypot != 0:
        var _fn = Pointer(to=vm_hypot).unsafe_bitcast[
            def(SIMD[DType.float64, 4], SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]
        ]()[]
        res = _fn(x, y)
    else:
        res = SIMD[DType.float64, 4](
            external_call["hypot", c_double](c_double(x[0]), c_double(y[0])),
            external_call["hypot", c_double](c_double(x[1]), c_double(y[1])),
            external_call["hypot", c_double](c_double(x[2]), c_double(y[2])),
            external_call["hypot", c_double](c_double(x[3]), c_double(y[3])),
        )
    if any(res.gt(SIMD[DType.float64, 4](1.7976931348623157e308))):
        for _k in range(4):
            if math.isinf(res[_k]) and math.isfinite(x[_k]) and math.isfinite(y[_k]):
                raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return res

@always_inline
def _simd_exp(x: SIMD[DType.float64, 4], vm_exp: Int) raises -> SIMD[DType.float64, 4]:
    var res: SIMD[DType.float64, 4]
    if vm_exp != 0:
        var _fn = Pointer(to=vm_exp).unsafe_bitcast[
            def(SIMD[DType.float64, 4]) thin abi("C") -> SIMD[DType.float64, 4]
        ]()[]
        res = _fn(x)
    else:
        res = SIMD[DType.float64, 4](
            external_call["exp", c_double](c_double(x[0])),
            external_call["exp", c_double](c_double(x[1])),
            external_call["exp", c_double](c_double(x[2])),
            external_call["exp", c_double](c_double(x[3])),
        )
    if any(res.gt(SIMD[DType.float64, 4](1.7976931348623157e308))):
        for _k in range(4):
            if math.isinf(res[_k]) and math.isfinite(x[_k]):
                raise Error("HOTLOOP_MATH_RANGE_ERROR: math range error")
    return res

@always_inline
def _simd_min_f64(a: SIMD[DType.float64, 4], b: SIMD[DType.float64, 4]) -> SIMD[DType.float64, 4]:
    return b.lt(a).select(b, a)

@always_inline
def _simd_max_f64(a: SIMD[DType.float64, 4], b: SIMD[DType.float64, 4]) -> SIMD[DType.float64, 4]:
    return b.gt(a).select(b, a)

@always_inline
def _hl_gather4_f64(ptr: UnsafePointer[Float64, ImmUntrackedOrigin], idx: Int, stride: Int) -> SIMD[DType.float64, 4]:
    var base = idx * stride
    return SIMD[DType.float64, 4](
        ptr[unsafe_offset=base],
        ptr[unsafe_offset=base + stride],
        ptr[unsafe_offset=base + 2 * stride],
        ptr[unsafe_offset=base + 3 * stride],
    )

@always_inline
def _hl_gather4_i64(ptr: UnsafePointer[Int64, ImmUntrackedOrigin], idx: Int, stride: Int) -> SIMD[DType.int64, 4]:
    var base = idx * stride
    return SIMD[DType.int64, 4](
        ptr[unsafe_offset=base],
        ptr[unsafe_offset=base + stride],
        ptr[unsafe_offset=base + 2 * stride],
        ptr[unsafe_offset=base + 3 * stride],
    )

@always_inline
def _simd_i64_add(a: SIMD[DType.int64, 4], b: SIMD[DType.int64, 4]) raises -> SIMD[DType.int64, 4]:
    var r = a + b
    if any(((a ^ r) & (b ^ r)).lt(0)):
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer addition overflow")
    return r

@always_inline
def _simd_i64_sub(a: SIMD[DType.int64, 4], b: SIMD[DType.int64, 4]) raises -> SIMD[DType.int64, 4]:
    var r = a - b
    if any(((a ^ b) & (a ^ r)).lt(0)):
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer subtraction overflow")
    return r

@always_inline
def _simd_i64_neg(a: SIMD[DType.int64, 4]) raises -> SIMD[DType.int64, 4]:
    if any(a.eq(Int64(-9223372036854775808))):
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer unary negation overflow")
    return -a

@always_inline
def _simd_i64_abs(a: SIMD[DType.int64, 4]) raises -> SIMD[DType.int64, 4]:
    if any(a.eq(Int64(-9223372036854775808))):
        raise Error("HOTLOOP_INTEGER_OVERFLOW: integer abs overflow")
    return a.lt(0).select(-a, a)

@always_inline
def _simd_i64_mul(a: SIMD[DType.int64, 4], b: SIMD[DType.int64, 4]) raises -> SIMD[DType.int64, 4]:
    var outside32 = ((a >> 31) ^ (a >> 63)) | ((b >> 31) ^ (b >> 63))
    if any(outside32.ne(0)):
        var out_l = SIMD[DType.int64, 4](0)
        for k in range(4):
            out_l[k] = Int64(_checked_mul(Int(a[k]), Int(b[k])))
        return out_l
    return a * b

@always_inline
def _simd_i64_min(a: SIMD[DType.int64, 4], b: SIMD[DType.int64, 4]) -> SIMD[DType.int64, 4]:
    return b.lt(a).select(b, a)

@always_inline
def _simd_i64_max(a: SIMD[DType.int64, 4], b: SIMD[DType.int64, 4]) -> SIMD[DType.int64, 4]:
    return b.gt(a).select(b, a)

@always_inline
def _checked_math_trunc(x: Int) -> Int:
    return x

@always_inline
def _checked_math_trunc(x: Bool) -> Int:
    return 1 if x else 0

@always_inline
def _checked_math_trunc(x: Float64) raises -> Int:
    if math.isnan(x):
        return _raise_int_err("HOTLOOP_VALUE_ERROR: cannot convert float NaN to integer")
    if math.isinf(x):
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: cannot convert float infinity to integer")
    var tr = Float64(external_call["trunc", c_double](c_double(x)))
    if tr < -9223372036854775808.0 or tr >= 9223372036854775808.0:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: float outside int64 range")
    return Int(tr)

@always_inline
def _capi_format_float_spec(
    val: Float64,
    fmt_code: UInt8,
    prec: Int,
    flags: Int,
    sign_mode: Int,
    align: Int,
    fill_byte: UInt8,
    width: Int,
) raises -> String:
    var buf = _ByteBuf(max(32, width))
    buf.write_float_fmt(val, fmt_code, prec, flags, sign_mode, align, fill_byte, width)
    return buf.to_string()

@always_inline
def _capi_format_float(val: Float64, fmt_code: UInt8, prec: Int, flags: Int) raises -> String:
    return _capi_format_float_spec(val, fmt_code, prec, flags, 0, 1, 32, 0)

@always_inline
def _capi_format_int_spec(
    v: Int,
    base: Int,
    upper: Bool,
    alt: Bool,
    sign_mode: Int,
    align: Int,
    fill_byte: UInt8,
    width: Int,
) -> String:
    var buf = _ByteBuf(max(32, width))
    buf.write_int_fmt(v, base, upper, alt, sign_mode, align, fill_byte, width)
    return buf.to_string()

@always_inline
def _capi_format_int_zpad(v: Int, width: Int) -> String:
    return _capi_format_int_spec(v, 10, False, False, 0, 3, 48, width)

@always_inline
def _capi_format_str_spec(s: StringSlice, width: Int, align: Int, fill_byte: UInt8) -> String:
    var buf = _ByteBuf(max(32, max(width, s.byte_length())))
    buf.write_str_fmt(s, width, align, fill_byte)
    _ = s
    return buf.to_string()

@always_inline
def _checked_divmod(a: Int, b: Int) raises -> Tuple[Int, Int]:
    return (_checked_floordiv(a, b), _checked_mod(a, b))

@always_inline
def _checked_round(x: Int) -> Int:
    return x

@always_inline
def _checked_round(x: Bool) -> Int:
    return 1 if x else 0

@always_inline
def _checked_round(x: Float64) raises -> Int:
    if math.isnan(x):
        return _raise_int_err("HOTLOOP_VALUE_ERROR: cannot convert float NaN to integer")
    if math.isinf(x):
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: cannot convert float infinity to integer")
    var rv = Float64(llvm_intrinsic["llvm.roundeven.f64", Float64](x))
    if rv < -9223372036854775808.0 or rv >= 9223372036854775808.0:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: float outside int64 range")
    return Int(rv)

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
    if _raw_unicode_is_compact_ascii(p):
        return String(unsafe_from_utf8=Span(unsafe_ptr=_raw_ascii_bytes(p), length=_raw_ascii_len(p)))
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


@always_inline
def _fl_ptr[T: ImplicitlyCopyable & Deinitable](
    st: UnsafePointer[T, MutUntrackedOrigin],
    ref hp: List[T],
    cnt: Int,
) -> UnsafePointer[T, MutUntrackedOrigin]:
    if cnt <= 128:
        return st
    return hp.unsafe_ptr().unsafe_mut_cast[True]().unsafe_origin_cast[MutUntrackedOrigin]()


@always_inline
def _fl_get[T: ImplicitlyCopyable & Deinitable](
    st: UnsafePointer[T, MutUntrackedOrigin],
    ref hp: List[T],
    cnt: Int,
    raw_idx: Int,
) raises -> T:
    var idx = raw_idx
    if idx < 0:
        idx += cnt
    if idx < 0 or idx >= cnt:
        raise Error("HOTLOOP_INDEX_ERROR: list index out of range")
    if cnt <= 128:
        return st[unsafe_offset=idx]
    return hp[idx]


@always_inline
def _fl_set[T: ImplicitlyCopyable & Deinitable](
    st: UnsafePointer[T, MutUntrackedOrigin],
    mut hp: List[T],
    cnt: Int,
    raw_idx: Int,
    val: T,
) raises:
    var idx = raw_idx
    if idx < 0:
        idx += cnt
    if idx < 0 or idx >= cnt:
        raise Error("HOTLOOP_INDEX_ERROR: list index out of range")
    if cnt <= 128:
        st[unsafe_offset=idx] = val
    else:
        hp[idx] = val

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
def _capi_unbox_float_list(arg: PythonObject, list_tp: Int, float_tp: Int) raises -> List[Float64]:
    return _capi_unbox_float_list_ptr(arg._obj_ptr, list_tp, float_tp)

@always_inline
def _capi_unbox_int_val(item: PyObjectPtr, lv_tag: Int) raises -> Int:
    if lv_tag == 8:
        return Int(Pointer(to=item).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6])
    elif lv_tag == 10:
        return -Int(Pointer(to=item).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6])
    elif lv_tag == 1:
        return 0
    else:
        var ovf = c_int(0)
        var v = external_call["PyLong_AsLongAndOverflow", Int](item, Pointer(to=ovf))
        if ovf != 0:
            raise Error("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
        return v

@always_inline
def _capi_unbox_int_items_into(
    items: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    n: Int,
    int_tp: Int,
    dst: UnsafePointer[Int, MutAnyOrigin],
) raises:
    var i: Int = 0
    while i + 4 <= n:
        var p0 = items[unsafe_offset=i]
        var p1 = items[unsafe_offset=i + 1]
        var p2 = items[unsafe_offset=i + 2]
        var p3 = items[unsafe_offset=i + 3]
        if ((_raw_ob_type_addr(p0) ^ int_tp) | (_raw_ob_type_addr(p1) ^ int_tp) | (_raw_ob_type_addr(p2) ^ int_tp) | (_raw_ob_type_addr(p3) ^ int_tp)) != 0:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        var t0 = Pointer(to=p0).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
        var t1 = Pointer(to=p1).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
        var t2 = Pointer(to=p2).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
        var t3 = Pointer(to=p3).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
        var small0 = ((t0 == 1) | (((t0 ^ 8) & ~2) == 0))
        var small1 = ((t1 == 1) | (((t1 ^ 8) & ~2) == 0))
        var small2 = ((t2 == 1) | (((t2 ^ 8) & ~2) == 0))
        var small3 = ((t3 == 1) | (((t3 ^ 8) & ~2) == 0))
        if small0 and small1 and small2 and small3:
            var d0 = Int(Pointer(to=p0).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6]) & -Int(t0 >> 3)
            var d1 = Int(Pointer(to=p1).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6]) & -Int(t1 >> 3)
            var d2 = Int(Pointer(to=p2).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6]) & -Int(t2 >> 3)
            var d3 = Int(Pointer(to=p3).unsafe_bitcast[UnsafePointer[UInt32, ImmutAnyOrigin]]()[][unsafe_offset=6]) & -Int(t3 >> 3)
            var m0 = -Int((t0 >> 1) & 1)
            var m1 = -Int((t1 >> 1) & 1)
            var m2 = -Int((t2 >> 1) & 1)
            var m3 = -Int((t3 >> 1) & 1)
            dst[unsafe_offset=i] = (d0 ^ m0) - m0
            dst[unsafe_offset=i + 1] = (d1 ^ m1) - m1
            dst[unsafe_offset=i + 2] = (d2 ^ m2) - m2
            dst[unsafe_offset=i + 3] = (d3 ^ m3) - m3
        else:
            dst[unsafe_offset=i] = _capi_unbox_int_val(p0, t0)
            dst[unsafe_offset=i + 1] = _capi_unbox_int_val(p1, t1)
            dst[unsafe_offset=i + 2] = _capi_unbox_int_val(p2, t2)
            dst[unsafe_offset=i + 3] = _capi_unbox_int_val(p3, t3)
        i += 4
    while i < n:
        var item = items[unsafe_offset=i]
        if _raw_ob_type_addr(item) != int_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        var lv_tag = Pointer(to=item).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[][unsafe_offset=2]
        dst[unsafe_offset=i] = _capi_unbox_int_val(item, lv_tag)
        i += 1

@always_inline
def _capi_unbox_int_list_ptr(p: PyObjectPtr, list_tp: Int, int_tp: Int) raises -> List[Int]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    if n <= 0:
        return List[Int]()
    var items = _raw_list_items(p)
    var out = List[Int](capacity=n)
    out.resize(unsafe_uninit_length=n)
    _capi_unbox_int_items_into(items, n, int_tp, out.unsafe_ptr().unsafe_origin_cast[MutAnyOrigin]())
    return out^

@always_inline
def _capi_unbox_int_buf_ptr(
    p: PyObjectPtr,
    list_tp: Int,
    int_tp: Int,
    st_ptr: UnsafePointer[Int, MutAnyOrigin],
    st_cap: Int,
    mut hp: List[Int],
    mut out_len: Int,
) raises -> UnsafePointer[Int, ImmUntrackedOrigin]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    out_len = n
    if n <= 0:
        return st_ptr.unsafe_mut_cast[False]().unsafe_origin_cast[ImmUntrackedOrigin]()
    var items = _raw_list_items(p)
    var dst: UnsafePointer[Int, MutAnyOrigin]
    if n <= st_cap:
        dst = st_ptr
    else:
        hp = List[Int](capacity=n)
        hp.resize(unsafe_uninit_length=n)
        dst = hp.unsafe_ptr().unsafe_origin_cast[MutAnyOrigin]()
    _capi_unbox_int_items_into(items, n, int_tp, dst)
    return dst.unsafe_mut_cast[False]().unsafe_origin_cast[ImmUntrackedOrigin]()

@always_inline
def _capi_unbox_int_list(arg: PythonObject, list_tp: Int, int_tp: Int) raises -> List[Int]:
    return _capi_unbox_int_list_ptr(arg._obj_ptr, list_tp, int_tp)

@always_inline
def _capi_unbox_bool_list_ptr(p: PyObjectPtr, list_tp: Int, bool_tp: Int, true_ptr: Int) raises -> List[Bool]:
    if _raw_ob_type_addr(p) != list_tp:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: native collection entry requires an exact list")
    var n = _raw_list_size(p)
    var items = _raw_list_items(p)
    var out = List[Bool](capacity=n)
    for i in range(n):
        var item = items[unsafe_offset=i]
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
    var n = _raw_list_size(p)
    var items = _raw_list_items(p)
    var out = List[String](capacity=n)
    for i in range(n):
        var item = items[unsafe_offset=i]
        if _raw_ob_type_addr(item) != str_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        if _raw_unicode_is_compact_ascii(item):
            out.append(String(unsafe_from_utf8=Span(unsafe_ptr=_raw_ascii_bytes(item), length=_raw_ascii_len(item))))
        else:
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
    var n = _raw_list_size(p)
    var items = _raw_list_items(p)
    var out = List[_PyStr](capacity=n)
    for i in range(n):
        var item = items[unsafe_offset=i]
        if _raw_ob_type_addr(item) != str_tp:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        if _raw_unicode_is_compact_ascii(item):
            var alen = _raw_ascii_len(item)
            out.append(_PyStr(_raw_ascii_bytes(item), alen, alen))
        else:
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
def _capi_box_float_list_ptr(res: List[Float64]) raises -> PyObjectPtr:
    var n = len(res)
    var py_list = external_call["PyList_New", PyObjectPtr](n)
    if not py_list:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    if n > 0:
        var rptr = res.unsafe_ptr()
        var items = _raw_list_items(py_list).unsafe_mut_cast[True]().unsafe_origin_cast[MutAnyOrigin]()
        for i in range(n):
            var el = external_call["PyFloat_FromDouble", PyObjectPtr](rptr[unsafe_offset=i])
            if not el:
                external_call["PyErr_Clear", NoneType]()
                external_call["Py_DecRef", NoneType](py_list)
                raise Error("MemoryError")
            items[unsafe_offset=i] = el
    return py_list

@always_inline
def _capi_box_float_list(res: List[Float64]) raises -> PythonObject:
    return PythonObject(from_owned=_capi_box_float_list_ptr(res))

@always_inline
def _capi_box_bool_list_ptr(res: List[Bool]) raises -> PyObjectPtr:
    var n = len(res)
    var py_list = external_call["PyList_New", PyObjectPtr](n)
    if not py_list:
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    for i in range(n):
        var el = external_call["PyBool_FromLong", PyObjectPtr](Int(res[i]))
        if not el:
            external_call["PyErr_Clear", NoneType]()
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
        external_call["PyErr_Clear", NoneType]()
        raise Error("MemoryError")
    for i in range(n):
        var s = res[i]
        var el = external_call["PyUnicode_FromStringAndSize", PyObjectPtr](s.as_bytes().unsafe_ptr(), s.byte_length())
        _ = s^
        if not el:
            external_call["PyErr_Clear", NoneType]()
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

@always_inline
def _py_exact_int_to_float(v: Int) raises -> Float64:
    if v > 9007199254740992 or v < -9007199254740992:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: int float exact comparison requires Python")
    return Float64(v)

@always_inline
def _py_adj_bounds(has_start: Bool, start_in: Int, has_end: Bool, end_in: Int, n: Int) -> Tuple[Int, Int]:
    var s = start_in if has_start else 0
    var e = end_in if has_end else n
    if e > n:
        e = n
    elif e < 0:
        e += n
        if e < 0:
            e = 0
    if s < 0:
        s += n
        if s < 0:
            s = 0
    return (s, e)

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

@always_inline
def _utf8_advance_cps(ptr: UnsafePointer[UInt8, _], blen: Int, target_cp: Int) -> Int:
    if target_cp <= 0:
        return 0
    var seen: Int = 0
    for i in range(blen):
        if (ptr[unsafe_offset=i] & 0xC0) != 0x80:
            if seen == target_cp:
                return i
            seen += 1
    return blen

@always_inline
def _utf8_pmovmskb(m: SIMD[DType.bool, 32]) -> UInt32:
    comptime if CompilationTarget.has_avx2():
        var bvec = m.select(SIMD[DType.int8, 32](-1), SIMD[DType.int8, 32](0))
        return llvm_intrinsic["llvm.x86.avx2.pmovmskb", UInt32](bvec)
    else:
        var res: UInt32 = 0
        for k in range(32):
            if m[k]:
                res |= UInt32(1) << UInt32(k)
        return res

@always_inline
def _utf8_find_bytes(
    h_ptr: UnsafePointer[UInt8, _],
    lo_b: Int,
    hi_b: Int,
    n_ptr: UnsafePointer[UInt8, _],
    m: Int,
) -> Int:
    if m == 0:
        return lo_b
    var hay_len = hi_b - lo_b
    if m > hay_len:
        return -1
    if m == 1:
        var c = n_ptr[unsafe_offset=0]
        if hay_len <= 48:
            for i in range(lo_b, hi_b):
                if h_ptr[unsafe_offset=i] == c:
                    return i
            return -1
        comptime if CompilationTarget.has_avx2():
            if hay_len <= 512:
                var vc = SIMD[DType.uint8, 32](c)
                var cur = lo_b
                while cur + 32 <= hi_b:
                    var mv = h_ptr.unsafe_load[width=32](cur).eq(vc)
                    if any(mv):
                        return cur + Int(count_trailing_zeros(_utf8_pmovmskb(mv)))
                    cur += 32
                while cur < hi_b:
                    if h_ptr[unsafe_offset=cur] == c:
                        return cur
                    cur += 1
                return -1
        var hit = external_call["memchr", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](
            h_ptr.unsafe_offset(lo_b), Int(c), hay_len
        )
        if not hit:
            return -1
        return Int(hit.unsafe_value()) - Int(h_ptr)
    if hay_len <= 48:
        var limit = hi_b - m
        var first = n_ptr[unsafe_offset=0]
        var last = n_ptr[unsafe_offset=m - 1]
        for i in range(lo_b, limit + 1):
            if h_ptr[unsafe_offset=i] == first and h_ptr[unsafe_offset=i + m - 1] == last:
                var ok = True
                for k in range(1, m - 1):
                    if h_ptr[unsafe_offset=i + k] != n_ptr[unsafe_offset=k]:
                        ok = False
                        break
                if ok:
                    return i
        return -1
    comptime if CompilationTarget.has_avx2():
        if hay_len <= 2048:
            var limit = hi_b - m
            var first = n_ptr[unsafe_offset=0]
            var last = n_ptr[unsafe_offset=m - 1]
            var vf = SIMD[DType.uint8, 32](first)
            var vl = SIMD[DType.uint8, 32](last)
            var cur = lo_b
            while cur + 31 <= limit:
                var v0 = h_ptr.unsafe_load[width=32](cur)
                var v1 = h_ptr.unsafe_load[width=32](cur + m - 1)
                var mv = v0.eq(vf) & v1.eq(vl)
                if any(mv):
                    var mask = _utf8_pmovmskb(mv)
                    while mask != 0:
                        var lane = Int(count_trailing_zeros(mask))
                        var pos = cur + lane
                        var ok = True
                        for k in range(1, m - 1):
                            if h_ptr[unsafe_offset=pos + k] != n_ptr[unsafe_offset=k]:
                                ok = False
                                break
                        if ok:
                            return pos
                        mask &= mask - 1
                cur += 32
            for i in range(cur, limit + 1):
                if h_ptr[unsafe_offset=i] == first and h_ptr[unsafe_offset=i + m - 1] == last:
                    var ok = True
                    for k in range(1, m - 1):
                        if h_ptr[unsafe_offset=i + k] != n_ptr[unsafe_offset=k]:
                            ok = False
                            break
                    if ok:
                        return i
            return -1
    var hit = external_call["memmem", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](
        h_ptr.unsafe_offset(lo_b), hay_len, n_ptr, m
    )
    if not hit:
        return -1
    return Int(hit.unsafe_value()) - Int(h_ptr)

@always_inline
def _utf8_rfind_bytes(
    h_ptr: UnsafePointer[UInt8, _],
    lo_b: Int,
    hi_b: Int,
    n_ptr: UnsafePointer[UInt8, _],
    m: Int,
) -> Int:
    if m == 0:
        return hi_b
    if m > (hi_b - lo_b):
        return -1
    var first = n_ptr[unsafe_offset=0]
    var last = n_ptr[unsafe_offset=m - 1]
    var limit = hi_b - m
    var vf = SIMD[DType.uint8, 32](first)
    while limit - lo_b >= 31:
        var base = limit - 31
        var v = h_ptr.unsafe_load[width=32](base)
        var mv = v.eq(vf)
        if any(mv):
            var mask = _utf8_pmovmskb(mv)
            while mask != 0:
                var lane = 31 - Int(count_leading_zeros(mask))
                var pos = base + lane
                if m == 1:
                    return pos
                if h_ptr[unsafe_offset=pos + m - 1] == last:
                    var ok = True
                    for k in range(1, m - 1):
                        if h_ptr[unsafe_offset=pos + k] != n_ptr[unsafe_offset=k]:
                            ok = False
                            break
                    if ok:
                        return pos
                mask &= ~(UInt32(1) << UInt32(lane))
        limit = base - 1
    var i = limit
    while i >= lo_b:
        if h_ptr[unsafe_offset=i] == first and h_ptr[unsafe_offset=i + m - 1] == last:
            var ok = True
            for k in range(1, m - 1):
                if h_ptr[unsafe_offset=i + k] != n_ptr[unsafe_offset=k]:
                    ok = False
                    break
            if ok:
                return i
        i -= 1
    return -1

@always_inline
def _utf8_contains_raw(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    sub_ptr: UnsafePointer[UInt8, _],
    sub_blen: Int,
) -> Bool:
    return _utf8_find_bytes(s_ptr, 0, s_blen, sub_ptr, sub_blen) >= 0

@always_inline
def _utf8_find_raw(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    s_cplen_in: Int,
    sub_ptr: UnsafePointer[UInt8, _],
    sub_blen: Int,
    sub_cplen_in: Int,
    has_s: Bool,
    s_in: Int,
    has_e: Bool,
    e_in: Int,
) -> Int:
    if not has_s and not has_e:
        if sub_blen == 0:
            return 0
        var hit_b = _utf8_find_bytes(s_ptr, 0, s_blen, sub_ptr, sub_blen)
        if hit_b < 0:
            return -1
        if s_cplen_in >= 0 and s_cplen_in == s_blen:
            return hit_b
        if _bytes_is_ascii(s_ptr, hit_b):
            return hit_b
        if s_cplen_in >= 0 and hit_b > (s_blen >> 1):
            return s_cplen_in - _utf8_count_cps(s_ptr, hit_b, s_blen)
        return _utf8_count_cps(s_ptr, 0, hit_b)
    var s_cp = s_cplen_in if s_cplen_in >= 0 else (s_blen if _bytes_is_ascii(s_ptr, s_blen) else _utf8_count_cps(s_ptr, 0, s_blen))
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, s_cp)
    var s_c = b[0]
    var e_c = b[1]
    if s_c > e_c:
        return -1
    if sub_blen == 0:
        return s_c
    if s_cp == s_blen:
        if sub_cplen_in >= 0 and sub_cplen_in != sub_blen:
            return -1
        return _utf8_find_bytes(s_ptr, s_c, e_c, sub_ptr, sub_blen)
    var lo_b = 0 if s_c == 0 else _utf8_advance_cps(s_ptr, s_blen, s_c)
    var hi_b = s_blen if e_c == s_cp else _utf8_advance_cps(s_ptr, s_blen, e_c)
    var hit_b = _utf8_find_bytes(s_ptr, lo_b, hi_b, sub_ptr, sub_blen)
    if hit_b < 0:
        return -1
    if hit_b > ((lo_b + hi_b) >> 1) and (hi_b - hit_b) < (hit_b - lo_b):
        return e_c - _utf8_count_cps(s_ptr, hit_b, hi_b)
    return s_c + _utf8_count_cps(s_ptr, lo_b, hit_b)

@always_inline
def _utf8_rfind_raw(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    s_cplen_in: Int,
    sub_ptr: UnsafePointer[UInt8, _],
    sub_blen: Int,
    sub_cplen_in: Int,
    has_s: Bool,
    s_in: Int,
    has_e: Bool,
    e_in: Int,
) -> Int:
    var s_cp = s_cplen_in if s_cplen_in >= 0 else (s_blen if _bytes_is_ascii(s_ptr, s_blen) else _utf8_count_cps(s_ptr, 0, s_blen))
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, s_cp)
    var s_c = b[0]
    var e_c = b[1]
    if s_c > e_c:
        return -1
    if sub_blen == 0:
        return e_c
    if s_cp == s_blen:
        if sub_cplen_in >= 0 and sub_cplen_in != sub_blen:
            return -1
        return _utf8_rfind_bytes(s_ptr, s_c, e_c, sub_ptr, sub_blen)
    var lo_b = 0 if s_c == 0 else _utf8_advance_cps(s_ptr, s_blen, s_c)
    var hi_b = s_blen if e_c == s_cp else _utf8_advance_cps(s_ptr, s_blen, e_c)
    var hit_b = _utf8_rfind_bytes(s_ptr, lo_b, hi_b, sub_ptr, sub_blen)
    if hit_b < 0:
        return -1
    if (hi_b - hit_b) < (hit_b - lo_b):
        return e_c - _utf8_count_cps(s_ptr, hit_b, hi_b)
    return s_c + _utf8_count_cps(s_ptr, lo_b, hit_b)

@always_inline
def _utf8_count_raw(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    s_cplen_in: Int,
    sub_ptr: UnsafePointer[UInt8, _],
    sub_blen: Int,
    sub_cplen_in: Int,
    has_s: Bool,
    s_in: Int,
    has_e: Bool,
    e_in: Int,
) -> Int:
    var lo_b: Int
    var hi_b: Int
    if not has_s and not has_e and sub_blen > 0:
        if s_cplen_in >= 0 and s_cplen_in == s_blen and sub_cplen_in >= 0 and sub_cplen_in != sub_blen:
            return 0
        lo_b = 0
        hi_b = s_blen
    else:
        var s_cp = s_cplen_in if s_cplen_in >= 0 else (s_blen if _bytes_is_ascii(s_ptr, s_blen) else _utf8_count_cps(s_ptr, 0, s_blen))
        var b = _py_adj_bounds(has_s, s_in, has_e, e_in, s_cp)
        var s_c = b[0]
        var e_c = b[1]
        if s_c > e_c:
            return 0
        if sub_blen == 0:
            return (e_c - s_c) + 1
        if s_cp == s_blen:
            if sub_cplen_in >= 0 and sub_cplen_in != sub_blen:
                return 0
            lo_b = s_c
            hi_b = e_c
        else:
            lo_b = 0 if s_c == 0 else _utf8_advance_cps(s_ptr, s_blen, s_c)
            hi_b = s_blen if e_c == s_cp else _utf8_advance_cps(s_ptr, s_blen, e_c)
    var cnt: Int = 0
    var cur = lo_b
    if sub_blen == 1:
        var c = sub_ptr[unsafe_offset=0]
        var vc = SIMD[DType.uint8, 32](c)
        while cur + 32 <= hi_b:
            var v = s_ptr.unsafe_load[width=32](cur)
            var mv = v.eq(vc)
            if any(mv):
                cnt += Int(pop_count(_utf8_pmovmskb(mv)))
            cur += 32
        while cur < hi_b:
            if s_ptr[unsafe_offset=cur] == c:
                cnt += 1
            cur += 1
        return cnt
    var limit = hi_b - sub_blen
    var first = sub_ptr[unsafe_offset=0]
    var last = sub_ptr[unsafe_offset=sub_blen - 1]
    var vf = SIMD[DType.uint8, 32](first)
    while cur + 31 <= limit:
        var v = s_ptr.unsafe_load[width=32](cur)
        var mv = v.eq(vf)
        var jumped = False
        if any(mv):
            var mask = _utf8_pmovmskb(mv)
            while mask != 0:
                var lane = Int(count_trailing_zeros(mask))
                var pos = cur + lane
                if s_ptr[unsafe_offset=pos + sub_blen - 1] == last:
                    var ok = True
                    for k in range(1, sub_blen - 1):
                        if s_ptr[unsafe_offset=pos + k] != sub_ptr[unsafe_offset=k]:
                            ok = False
                            break
                    if ok:
                        cnt += 1
                        var nxt = pos + sub_blen
                        var shift = nxt - cur
                        if shift >= 32:
                            cur = nxt
                            jumped = True
                            break
                        mask &= (UInt32(0xFFFFFFFF) << UInt32(shift))
                        continue
                mask &= mask - 1
        if not jumped:
            cur += 32
    while cur <= limit:
        if s_ptr[unsafe_offset=cur] == first and s_ptr[unsafe_offset=cur + sub_blen - 1] == last:
            var ok = True
            for k in range(1, sub_blen - 1):
                if s_ptr[unsafe_offset=cur + k] != sub_ptr[unsafe_offset=k]:
                    ok = False
                    break
            if ok:
                cnt += 1
                cur += sub_blen
                continue
        cur += 1
    return cnt

@always_inline
def _utf8_index_raw(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    s_cplen_in: Int,
    sub_ptr: UnsafePointer[UInt8, _],
    sub_blen: Int,
    sub_cplen_in: Int,
    has_s: Bool,
    s_in: Int,
    has_e: Bool,
    e_in: Int,
) raises -> Int:
    var idx = _utf8_find_raw(s_ptr, s_blen, s_cplen_in, sub_ptr, sub_blen, sub_cplen_in, has_s, s_in, has_e, e_in)
    if idx < 0:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: substring not found")
    return idx

@always_inline
def _utf8_rindex_raw(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    s_cplen_in: Int,
    sub_ptr: UnsafePointer[UInt8, _],
    sub_blen: Int,
    sub_cplen_in: Int,
    has_s: Bool,
    s_in: Int,
    has_e: Bool,
    e_in: Int,
) raises -> Int:
    var idx = _utf8_rfind_raw(s_ptr, s_blen, s_cplen_in, sub_ptr, sub_blen, sub_cplen_in, has_s, s_in, has_e, e_in)
    if idx < 0:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: substring not found")
    return idx

@always_inline
def _utf8_py_ws_bytes(ptr: UnsafePointer[UInt8, _], pos: Int, blen: Int) -> Int:
    if pos >= blen:
        return 0
    var b0 = Int(ptr[unsafe_offset=pos])
    if b0 < 128:
        if b0 == 32 or (b0 >= 9 and b0 <= 13) or (b0 >= 28 and b0 <= 31):
            return 1
        return 0
    if b0 == 0xC2 and pos + 1 < blen:
        var b1 = Int(ptr[unsafe_offset=pos + 1])
        if b1 == 0x85 or b1 == 0xA0:
            return 2
        return 0
    if pos + 2 < blen:
        var b1 = Int(ptr[unsafe_offset=pos + 1])
        var b2 = Int(ptr[unsafe_offset=pos + 2])
        if b0 == 0xE1 and b1 == 0x9A and b2 == 0x80:
            return 3
        if b0 == 0xE2:
            if b1 == 0x80 and ((b2 >= 0x80 and b2 <= 0x8A) or b2 == 0xA8 or b2 == 0xA9 or b2 == 0xAF):
                return 3
            if b1 == 0x81 and b2 == 0x9F:
                return 3
        if b0 == 0xE3 and b1 == 0x80 and b2 == 0x80:
            return 3
    return 0

@always_inline
def _utf8_py_ws_prev_bytes(ptr: UnsafePointer[UInt8, _], end_pos: Int) -> Int:
    if end_pos <= 0:
        return 0
    var b_last = Int(ptr[unsafe_offset=end_pos - 1])
    if b_last < 128:
        return _utf8_py_ws_bytes(ptr, end_pos - 1, end_pos)
    if end_pos >= 2 and Int(ptr[unsafe_offset=end_pos - 2]) == 0xC2:
        return _utf8_py_ws_bytes(ptr, end_pos - 2, end_pos)
    if end_pos >= 3 and (Int(ptr[unsafe_offset=end_pos - 3]) & 0xF0) == 0xE0:
        return _utf8_py_ws_bytes(ptr, end_pos - 3, end_pos)
    return 0

@always_inline
def _utf8_cp_len_at(ptr: UnsafePointer[UInt8, _], pos: Int, blen: Int) -> Int:
    var b = Int(ptr[unsafe_offset=pos])
    if b < 128:
        return 1
    var w = 2 if b < 0xE0 else (3 if b < 0xF0 else 4)
    return min(w, blen - pos)

@always_inline
def _utf8_cp_prev_len(ptr: UnsafePointer[UInt8, _], end_pos: Int) -> Int:
    if end_pos <= 0:
        return 0
    var p = end_pos - 1
    if Int(ptr[unsafe_offset=p]) < 128:
        return 1
    while p > 0 and (Int(ptr[unsafe_offset=p]) & 0xC0) == 0x80:
        p -= 1
    return end_pos - p

@always_inline
def _utf8_bytes_in_chars(cp_ptr: UnsafePointer[UInt8, _], cp_len: Int, c_ptr: UnsafePointer[UInt8, _], c_blen: Int) -> Bool:
    if c_blen == 0 or cp_len > c_blen:
        return False
    if cp_len == 1:
        var b0 = cp_ptr[unsafe_offset=0]
        if b0 >= 128:
            return False
        for k in range(c_blen):
            if c_ptr[unsafe_offset=k] == b0:
                return True
        return False
    return _utf8_find_bytes(c_ptr, 0, c_blen, cp_ptr, cp_len) >= 0

@always_inline
def _utf8_strip_str(
    s: StringSlice,
    do_left: Bool,
    do_right: Bool,
    has_chars: Bool,
    chars: StringSlice,
) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var c_ptr = chars.unsafe_ptr()
    var c_blen = chars.byte_length()
    var lo = 0
    var hi = s_blen
    if not has_chars:
        if do_left:
            while lo < hi:
                var b = Int(s_ptr[unsafe_offset=lo])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        lo += 1
                        continue
                    break
                var step = _utf8_py_ws_bytes(s_ptr, lo, hi)
                if step == 0:
                    break
                lo += step
        if do_right:
            while hi > lo:
                var b = Int(s_ptr[unsafe_offset=hi - 1])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        hi -= 1
                        continue
                    break
                var step = _utf8_py_ws_prev_bytes(s_ptr, hi)
                if step == 0:
                    break
                hi -= step
    else:
        if do_left:
            while lo < hi:
                var cw = _utf8_cp_len_at(s_ptr, lo, hi)
                if not _utf8_bytes_in_chars(s_ptr.unsafe_offset(lo), cw, c_ptr, c_blen):
                    break
                lo += cw
        if do_right:
            while hi > lo:
                var cw = _utf8_cp_prev_len(s_ptr, hi)
                if not _utf8_bytes_in_chars(s_ptr.unsafe_offset(hi - cw), cw, c_ptr, c_blen):
                    break
                hi -= cw
    if hi <= lo:
        return String()
    var out = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(lo), length=hi - lo))
    _ = s
    _ = chars
    return out^

@always_inline
def _utf8_replace_str(
    s: StringSlice,
    old_s: StringSlice,
    new_s: StringSlice,
    has_count: Bool,
    count_in: Int,
) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var o_ptr = old_s.unsafe_ptr()
    var o_blen = old_s.byte_length()
    var n_ptr = new_s.unsafe_ptr()
    var n_blen = new_s.byte_length()
    if has_count and count_in == 0:
        if s_blen == 0:
            return String()
        var res0 = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        return res0^
    var rem = count_in if (has_count and count_in > 0) else -1
    if o_blen == 0:
        var est = s_blen + n_blen * (rem if rem > 0 else (s_blen + 1))
        var buf = _ByteBuf(max(64, est))
        var pos = 0
        while pos < s_blen:
            if rem == 0:
                buf.write_bytes(s_ptr.unsafe_offset(pos), s_blen - pos)
                _ = s
                _ = new_s
                return buf.to_string()
            if n_blen > 0:
                buf.write_bytes(n_ptr, n_blen)
            if rem > 0:
                rem -= 1
            var cw = _utf8_cp_len_at(s_ptr, pos, s_blen)
            buf.write_bytes(s_ptr.unsafe_offset(pos), cw)
            pos += cw
        if rem != 0 and n_blen > 0:
            buf.write_bytes(n_ptr, n_blen)
        _ = s
        _ = new_s
        return buf.to_string()
    if o_blen == 1 and n_blen == 1 and rem < 0 and s_blen <= 256:
        if s_blen == 0:
            return String()
        var ob0 = o_ptr[unsafe_offset=0]
        var nb0 = n_ptr[unsafe_offset=0]
        var st_buf = stack_allocation[256, UInt8]()
        for k in range(s_blen):
            var ch = s_ptr[unsafe_offset=k]
            st_buf[unsafe_offset=k] = nb0 if ch == ob0 else ch
        var res_fast = String(unsafe_from_utf8=Span(unsafe_ptr=st_buf, length=s_blen))
        _ = s
        _ = old_s
        _ = new_s
        return res_fast^
    var first_hit = _utf8_find_bytes(s_ptr, 0, s_blen, o_ptr, o_blen)
    if first_hit < 0:
        if s_blen == 0:
            return String()
        var res1 = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        _ = old_s
        return res1^
    var buf = _ByteBuf(max(64, s_blen + (n_blen - o_blen) * 4))
    var cur = 0
    var hit = first_hit
    while hit >= 0:
        if hit > cur:
            buf.write_bytes(s_ptr.unsafe_offset(cur), hit - cur)
        if n_blen > 0:
            buf.write_bytes(n_ptr, n_blen)
        cur = hit + o_blen
        if rem > 0:
            rem -= 1
            if rem == 0:
                break
        hit = _utf8_find_bytes(s_ptr, cur, s_blen, o_ptr, o_blen)
    if cur < s_blen:
        buf.write_bytes(s_ptr.unsafe_offset(cur), s_blen - cur)
    _ = s
    _ = old_s
    _ = new_s
    return buf.to_string()

@always_inline
def _utf8_split_vec(
    s: StringSlice,
    has_sep: Bool,
    sep: StringSlice,
    maxsplit_in: Int,
) raises -> List[String]:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    var rem = maxsplit_in if maxsplit_in >= 0 else -1
    var init_cap = (rem + 1) if (rem >= 0 and rem < 4) else 4
    if has_sep and sep_blen == 1 and rem < 0 and s_blen > 256:
        var n_hits = _utf8_count_raw(s_ptr, s_blen, -1, sep_ptr, 1, 1, False, 0, False, 0)
        if n_hits + 1 > init_cap:
            init_cap = n_hits + 1
    var out = List[String](capacity=init_cap)
    if not has_sep:
        var i = 0
        while i < s_blen:
            var step = _utf8_py_ws_bytes(s_ptr, i, s_blen)
            if step == 0:
                break
            i += step
        if i >= s_blen:
            return out^
        if rem == 0:
            out.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(i), length=s_blen - i)))
            _ = s
            return out^
        while i < s_blen:
            var tok_start = i
            while i < s_blen:
                var ws = _utf8_py_ws_bytes(s_ptr, i, s_blen)
                if ws > 0:
                    break
                i += _utf8_cp_len_at(s_ptr, i, s_blen)
            out.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(tok_start), length=i - tok_start)))
            while i < s_blen:
                var ws2 = _utf8_py_ws_bytes(s_ptr, i, s_blen)
                if ws2 == 0:
                    break
                i += ws2
            if i < s_blen and rem > 0:
                rem -= 1
                if rem == 0:
                    out.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(i), length=s_blen - i)))
                    break
        _ = s
        return out^
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    if rem == 0 or s_blen == 0:
        out.append(String() if s_blen == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen)))
        _ = s
        return out^
    var cur = 0
    if sep_blen == 1 and s_blen <= 256:
        var sb0 = sep_ptr[unsafe_offset=0]
        var i = 0
        while i < s_blen:
            if s_ptr[unsafe_offset=i] == sb0:
                if rem == 0:
                    break
                out.append(String() if i == cur else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=i - cur)))
                cur = i + 1
                if rem > 0:
                    rem -= 1
                    if rem == 0:
                        break
            i += 1
        out.append(String() if cur >= s_blen else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=s_blen - cur)))
        _ = s
        _ = sep
        return out^
    while cur <= s_blen - sep_blen:
        if rem == 0:
            break
        if sep_blen == 1:
            var sb = sep_ptr[unsafe_offset=0]
            var hit = -1
            for k in range(cur, s_blen):
                if s_ptr[unsafe_offset=k] == sb:
                    hit = k
                    break
            if hit < 0:
                break
            out.append(String() if hit == cur else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=hit - cur)))
            cur = hit + 1
            if rem > 0:
                rem -= 1
            continue
        var hit = _utf8_find_bytes(s_ptr, cur, s_blen, sep_ptr, sep_blen)
        if hit < 0:
            break
        out.append(String() if hit == cur else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=hit - cur)))
        cur = hit + sep_blen
        if rem > 0:
            rem -= 1
    out.append(String() if cur >= s_blen else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=s_blen - cur)))
    _ = s
    _ = sep
    return out^

@always_inline
def _utf8_cp_count(ptr: UnsafePointer[UInt8, _], blen: Int) -> Int:
    var cp: Int = 0
    for k in range(blen):
        if (Int(ptr[unsafe_offset=k]) & 0xC0) != 0x80:
            cp += 1
    return cp

@always_inline
def _utf8_strip_view(
    v: _StrView,
    do_left: Bool,
    do_right: Bool,
    has_chars: Bool,
    chars: StringSlice,
) -> _StrView:
    var s_ptr = v._ptr
    var s_blen = v._blen
    var c_ptr = chars.unsafe_ptr()
    var c_blen = chars.byte_length()
    var lo = 0
    var hi = s_blen
    if not has_chars:
        if do_left:
            while lo < hi:
                var b = Int(s_ptr[unsafe_offset=lo])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        lo += 1
                        continue
                    break
                var step = _utf8_py_ws_bytes(s_ptr, lo, hi)
                if step == 0:
                    break
                lo += step
        if do_right:
            while hi > lo:
                var b = Int(s_ptr[unsafe_offset=hi - 1])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        hi -= 1
                        continue
                    break
                var step = _utf8_py_ws_prev_bytes(s_ptr, hi)
                if step == 0:
                    break
                hi -= step
    else:
        if do_left:
            while lo < hi:
                var cw = _utf8_cp_len_at(s_ptr, lo, hi)
                if not _utf8_bytes_in_chars(s_ptr.unsafe_offset(lo), cw, c_ptr, c_blen):
                    break
                lo += cw
        if do_right:
            while hi > lo:
                var cw = _utf8_cp_prev_len(s_ptr, hi)
                if not _utf8_bytes_in_chars(s_ptr.unsafe_offset(hi - cw), cw, c_ptr, c_blen):
                    break
                hi -= cw
    _ = chars
    if hi <= lo:
        return _StrView(s_ptr, 0, 0)
    var nb = hi - lo
    var cp = nb if (v._blen == v._cplen) else _utf8_cp_count(s_ptr.unsafe_offset(lo), nb)
    return _StrView(s_ptr.unsafe_offset(lo), nb, cp)

@always_inline
def _utf8_next_splitlines_view(v: _StrView, keepends: Bool, mut pos: Int) -> _StrView:
    var s_ptr = v._ptr
    var s_blen = v._blen
    var start = pos
    var i = start
    var all_ascii = (v._blen == v._cplen)
    var non_ascii_seen = False
    while i < s_blen:
        var b = Int(s_ptr[unsafe_offset=i])
        if (b >= 32 and b < 128) or b == 9:
            i += 1
            continue
        if not all_ascii and b >= 128:
            non_ascii_seen = True
        var brk = 0
        if b == 13:
            brk = 2 if (i + 1 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 10) else 1
        elif b == 10 or b == 11 or b == 12 or b == 28 or b == 29 or b == 30:
            brk = 1
        elif b == 0xC2 and i + 1 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 0x85:
            brk = 2
        elif b == 0xE2 and i + 2 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 0x80:
            var b2 = Int(s_ptr[unsafe_offset=i + 2])
            if b2 == 0xA8 or b2 == 0xA9:
                brk = 3
        if brk == 0:
            i += 1
            continue
        var end_idx = (i + brk) if keepends else i
        pos = i + brk
        var nb = end_idx - start
        if nb <= 0:
            return _StrView(s_ptr, 0, 0)
        var cp = nb if not non_ascii_seen else _utf8_cp_count(s_ptr.unsafe_offset(start), nb)
        return _StrView(s_ptr.unsafe_offset(start), nb, cp)
    pos = s_blen
    var nb_t = s_blen - start
    if nb_t <= 0:
        return _StrView(s_ptr, 0, 0)
    var cp_t = nb_t if not non_ascii_seen else _utf8_cp_count(s_ptr.unsafe_offset(start), nb_t)
    return _StrView(s_ptr.unsafe_offset(start), nb_t, cp_t)

@always_inline
def _utf8_next_split_view(v: _StrView, sep: StringSlice, mut pos: Int, mut more: Bool) -> _StrView:
    var s_ptr = v._ptr
    var s_blen = v._blen
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    var hit = -1
    if sep_blen == 1:
        var sb = sep_ptr[unsafe_offset=0]
        for k in range(pos, s_blen):
            if s_ptr[unsafe_offset=k] == sb:
                hit = k
                break
    else:
        hit = _utf8_find_bytes(s_ptr, pos, s_blen, sep_ptr, sep_blen)
    _ = sep
    var all_ascii = (v._blen == v._cplen)
    if hit < 0:
        var nb = s_blen - pos
        var start_p = s_ptr.unsafe_offset(pos)
        pos = s_blen
        more = False
        if nb <= 0:
            return _StrView(s_ptr, 0, 0)
        var cp = nb if all_ascii else _utf8_cp_count(start_p, nb)
        return _StrView(start_p, nb, cp)
    var nb = hit - pos
    var start_p = s_ptr.unsafe_offset(pos)
    pos = hit + sep_blen
    more = True
    if nb <= 0:
        return _StrView(s_ptr, 0, 0)
    var cp = nb if all_ascii else _utf8_cp_count(start_p, nb)
    return _StrView(start_p, nb, cp)

@always_inline
def _utf8_split_view_into(
    v: _StrView,
    has_sep: Bool,
    sep: StringSlice,
    maxsplit_in: Int,
    mut out: List[_StrView],
) raises:
    out.clear()
    var s_ptr = v._ptr
    var s_blen = v._blen
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    var rem = maxsplit_in if maxsplit_in >= 0 else -1
    var all_ascii = (v._blen == v._cplen)
    if not has_sep:
        var i = 0
        while i < s_blen:
            var step = _utf8_py_ws_bytes(s_ptr, i, s_blen)
            if step == 0:
                break
            i += step
        if i >= s_blen:
            _ = sep
            return
        if rem == 0:
            var nb0 = s_blen - i
            var p0 = s_ptr.unsafe_offset(i)
            out.append(_StrView(p0, nb0, nb0 if all_ascii else _utf8_cp_count(p0, nb0)))
            _ = sep
            return
        while i < s_blen:
            var tok_start = i
            while i < s_blen:
                var ws = _utf8_py_ws_bytes(s_ptr, i, s_blen)
                if ws > 0:
                    break
                i += _utf8_cp_len_at(s_ptr, i, s_blen)
            var nb1 = i - tok_start
            var p1 = s_ptr.unsafe_offset(tok_start)
            out.append(_StrView(p1, nb1, nb1 if all_ascii else _utf8_cp_count(p1, nb1)))
            while i < s_blen:
                var ws2 = _utf8_py_ws_bytes(s_ptr, i, s_blen)
                if ws2 == 0:
                    break
                i += ws2
            if i < s_blen and rem > 0:
                rem -= 1
                if rem == 0:
                    var nb2 = s_blen - i
                    var p2 = s_ptr.unsafe_offset(i)
                    out.append(_StrView(p2, nb2, nb2 if all_ascii else _utf8_cp_count(p2, nb2)))
                    break
        _ = sep
        return
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    if rem == 0 or s_blen == 0:
        out.append(_StrView(s_ptr, 0, 0) if s_blen == 0 else _StrView(s_ptr, s_blen, v._cplen))
        _ = sep
        return
    var cur = 0
    if sep_blen == 1:
        var sb = sep_ptr[unsafe_offset=0]
        var k = 0
        while k < s_blen:
            if s_ptr[unsafe_offset=k] == sb:
                if rem == 0:
                    break
                var nb = k - cur
                if nb <= 0:
                    out.append(_StrView(s_ptr, 0, 0))
                else:
                    var p = s_ptr.unsafe_offset(cur)
                    out.append(_StrView(p, nb, nb if all_ascii else _utf8_cp_count(p, nb)))
                cur = k + 1
                if rem > 0:
                    rem -= 1
                    if rem == 0:
                        break
            k += 1
    else:
        while cur <= s_blen - sep_blen:
            if rem == 0:
                break
            var hit = _utf8_find_bytes(s_ptr, cur, s_blen, sep_ptr, sep_blen)
            if hit < 0:
                break
            var nb = hit - cur
            if nb <= 0:
                out.append(_StrView(s_ptr, 0, 0))
            else:
                var p = s_ptr.unsafe_offset(cur)
                out.append(_StrView(p, nb, nb if all_ascii else _utf8_cp_count(p, nb)))
            cur = hit + sep_blen
            if rem > 0:
                rem -= 1
    var nb_t = s_blen - cur
    if nb_t <= 0:
        out.append(_StrView(s_ptr, 0, 0))
    else:
        var pt = s_ptr.unsafe_offset(cur)
        out.append(_StrView(pt, nb_t, nb_t if all_ascii else _utf8_cp_count(pt, nb_t)))
    _ = sep

@always_inline
def _utf8_split_2bytes_view_into(
    v: _StrView,
    b1: UInt8,
    b2: UInt8,
    maxsplit_in: Int,
    mut out: List[_StrView],
):
    out.clear()
    var s_ptr = v._ptr
    var s_blen = v._blen
    var rem = maxsplit_in if maxsplit_in >= 0 else -1
    var all_ascii = (v._blen == v._cplen)
    var cur = 0
    if rem < 0:
        for k in range(s_blen):
            var ch = s_ptr[unsafe_offset=k]
            if ch == b1 or ch == b2:
                var nb = k - cur
                if nb <= 0:
                    out.append(_StrView(s_ptr, 0, 0))
                else:
                    var p = s_ptr.unsafe_offset(cur)
                    out.append(_StrView(p, nb, nb if all_ascii else _utf8_cp_count(p, nb)))
                cur = k + 1
    else:
        for k in range(s_blen):
            if rem == 0:
                break
            var ch = s_ptr[unsafe_offset=k]
            if ch == b1 or ch == b2:
                var nb = k - cur
                if nb <= 0:
                    out.append(_StrView(s_ptr, 0, 0))
                else:
                    var p = s_ptr.unsafe_offset(cur)
                    out.append(_StrView(p, nb, nb if all_ascii else _utf8_cp_count(p, nb)))
                cur = k + 1
                rem -= 1
    var nb_t = s_blen - cur
    if nb_t <= 0:
        out.append(_StrView(s_ptr, 0, 0))
    else:
        var pt = s_ptr.unsafe_offset(cur)
        out.append(_StrView(pt, nb_t, nb_t if all_ascii else _utf8_cp_count(pt, nb_t)))

@always_inline
def _utf8_assert_ascii_view(v: _StrView) raises:
    if v._blen != v._cplen:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII str.upper()/lower() requires Python")

@always_inline
def _utf8_ascii_case_eq_lit(
    s: StringSlice,
    to_upper: Bool,
    lptr: UnsafePointer[UInt8, _],
    llen: Int,
) raises -> Bool:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    for k in range(s_blen):
        if Int(s_ptr[unsafe_offset=k]) >= 128:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII str.upper()/lower() requires Python")
    if s_blen != llen:
        _ = s
        return False
    for k in range(llen):
        var b = Int(s_ptr[unsafe_offset=k])
        if to_upper:
            if b >= 97 and b <= 122:
                b -= 32
        else:
            if b >= 65 and b <= 90:
                b += 32
        if b != Int(lptr[unsafe_offset=k]):
            _ = s
            return False
    _ = s
    return True

@always_inline
def _utf8_partition_str(s: StringSlice, sep: StringSlice) raises -> Tuple[String, String, String]:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    var hit = _utf8_find_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
    if hit < 0:
        var full = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        _ = sep
        return (full^, String(), String())
    var head = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=hit))
    var mid = String(unsafe_from_utf8=Span(unsafe_ptr=sep_ptr, length=sep_blen))
    var tail_s = hit + sep_blen
    var tail = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(tail_s), length=s_blen - tail_s))
    _ = s
    _ = sep
    return (head^, mid^, tail^)

@always_inline
def _utf8_rpartition_str(s: StringSlice, sep: StringSlice) raises -> Tuple[String, String, String]:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    var hit = _utf8_rfind_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
    if hit < 0:
        var full = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        _ = sep
        return (String(), String(), full^)
    var head = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=hit))
    var mid = String(unsafe_from_utf8=Span(unsafe_ptr=sep_ptr, length=sep_blen))
    var tail_s = hit + sep_blen
    var tail = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(tail_s), length=s_blen - tail_s))
    _ = s
    _ = sep
    return (head^, mid^, tail^)

@always_inline
def _utf8_partition_view(s: _StrView, sep: StringSlice) raises -> Tuple[_StrView, _StrView, _StrView]:
    var s_ptr = s._ptr
    var s_blen = s._blen
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    var hit = _utf8_find_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
    if hit < 0:
        var emp = _StrView(s_ptr, 0, 0)
        _ = sep
        return (s, emp, emp)
    var is_ascii = s_blen == s._cplen
    var h_cp = hit if is_ascii else _utf8_cp_count(s_ptr, hit)
    var m_ptr = s_ptr.unsafe_offset(hit)
    var m_cp = sep_blen if is_ascii else _utf8_cp_count(m_ptr, sep_blen)
    var t_s = hit + sep_blen
    var t_bl = s_blen - t_s
    var t_ptr = s_ptr.unsafe_offset(t_s)
    var t_cp = t_bl if is_ascii else (s._cplen - h_cp - m_cp)
    _ = sep
    return (_StrView(s_ptr, hit, h_cp), _StrView(m_ptr, sep_blen, m_cp), _StrView(t_ptr, t_bl, t_cp))

@always_inline
def _utf8_rpartition_view(s: _StrView, sep: StringSlice) raises -> Tuple[_StrView, _StrView, _StrView]:
    var s_ptr = s._ptr
    var s_blen = s._blen
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    var hit = _utf8_rfind_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
    if hit < 0:
        var emp = _StrView(s_ptr, 0, 0)
        _ = sep
        return (emp, emp, s)
    var is_ascii = s_blen == s._cplen
    var h_cp = hit if is_ascii else _utf8_cp_count(s_ptr, hit)
    var m_ptr = s_ptr.unsafe_offset(hit)
    var m_cp = sep_blen if is_ascii else _utf8_cp_count(m_ptr, sep_blen)
    var t_s = hit + sep_blen
    var t_bl = s_blen - t_s
    var t_ptr = s_ptr.unsafe_offset(t_s)
    var t_cp = t_bl if is_ascii else (s._cplen - h_cp - m_cp)
    _ = sep
    return (_StrView(s_ptr, hit, h_cp), _StrView(m_ptr, sep_blen, m_cp), _StrView(t_ptr, t_bl, t_cp))

@always_inline
def _utf8_partition_elem(s: StringSlice, sep: StringSlice, idx: Int, from_end: Bool) raises -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    if sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    var hit = _utf8_rfind_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen) if from_end else _utf8_find_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
    if hit < 0:
        var out_s = String()
        if (not from_end and idx == 0) or (from_end and idx == 2):
            out_s = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        _ = sep
        return out_s^
    if idx == 0:
        var res = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=hit))
        _ = s
        _ = sep
        return res^
    if idx == 1:
        var res = String(unsafe_from_utf8=Span(unsafe_ptr=sep_ptr, length=sep_blen))
        _ = s
        _ = sep
        return res^
    var tail_s = hit + sep_blen
    var res = String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(tail_s), length=s_blen - tail_s))
    _ = s
    _ = sep
    return res^

@always_inline
def _utf8_partition_elem_view(s: _StrView, sep: StringSlice, idx: Int, from_end: Bool) raises -> _StrView:
    var tp = _utf8_rpartition_view(s, sep) if from_end else _utf8_partition_view(s, sep)
    if idx == 0:
        return tp[0]
    if idx == 1:
        return tp[1]
    return tp[2]

@always_inline
def _utf8_prev_ws(s_ptr: UnsafePointer[UInt8, _], hi: Int) -> Int:
    var b = Int(s_ptr[unsafe_offset=hi - 1])
    if b < 128:
        return 1 if (b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31)) else 0
    return _utf8_py_ws_prev_bytes(s_ptr, hi)

@always_inline
def _utf8_split_elem_span(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    has_sep: Bool,
    sep_ptr: UnsafePointer[UInt8, _],
    sep_blen: Int,
    maxsplit_in: Int,
    from_end: Bool,
    want_last: Bool,
) raises -> Tuple[Int, Int]:
    if has_sep and sep_blen == 0:
        raise Error("HOTLOOP_VALUE_ERROR: empty separator")
    if not has_sep:
        if maxsplit_in >= 0 and want_last:
            if maxsplit_in == 0:
                var i0 = 0
                while i0 < s_blen:
                    var step = _utf8_py_ws_bytes(s_ptr, i0, s_blen)
                    if step == 0:
                        break
                    i0 += step
                if i0 >= s_blen:
                    return _raise_span_err("HOTLOOP_INDEX_ERROR: list index out of range")
                return (i0, s_blen)
        if not want_last:
            var i = 0
            while i < s_blen:
                var b = Int(s_ptr[unsafe_offset=i])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        i += 1
                        continue
                    break
                var step = _utf8_py_ws_bytes(s_ptr, i, s_blen)
                if step == 0:
                    break
                i += step
            if i >= s_blen:
                return _raise_span_err("HOTLOOP_INDEX_ERROR: list index out of range")
            if maxsplit_in == 0:
                return (i, s_blen)
            var tok = i
            while i < s_blen:
                var b = Int(s_ptr[unsafe_offset=i])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        break
                    i += 1
                    continue
                var ws = _utf8_py_ws_bytes(s_ptr, i, s_blen)
                if ws > 0:
                    break
                i += _utf8_cp_len_at(s_ptr, i, s_blen)
            return (tok, i)
        var hi = s_blen
        while hi > 0:
            var step = _utf8_prev_ws(s_ptr, hi)
            if step == 0:
                break
            hi -= step
        if hi <= 0:
            return _raise_span_err("HOTLOOP_INDEX_ERROR: list index out of range")
        if maxsplit_in == 0:
            return (0, hi)
        var end_tok = hi
        while hi > 0:
            var ws2 = _utf8_prev_ws(s_ptr, hi)
            if ws2 > 0:
                break
            hi -= 1
            while hi > 0 and (Int(s_ptr[unsafe_offset=hi]) & 0xC0) == 0x80:
                hi -= 1
        return (hi, end_tok)
    if maxsplit_in == 0 or s_blen == 0:
        return (0, s_blen)
    if not want_last and not from_end:
        var hit = _utf8_find_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
        if hit < 0:
            return (0, s_blen)
        return (0, hit)
    if want_last and from_end:
        var hit = _utf8_rfind_bytes(s_ptr, 0, s_blen, sep_ptr, sep_blen)
        if hit < 0:
            return (0, s_blen)
        return (hit + sep_blen, s_blen)
    if want_last and not from_end:
        var hit = _utf8_rfind_bytes(s_ptr, 0, s_blen, sep_ptr, 1)
        if hit < 0:
            return (0, s_blen)
        return (hit + 1, s_blen)
    var hit = _utf8_find_bytes(s_ptr, 0, s_blen, sep_ptr, 1)
    if hit < 0:
        return (0, s_blen)
    return (0, hit)

@always_inline
def _utf8_split_elem(
    s: StringSlice,
    has_sep: Bool,
    sep: StringSlice,
    maxsplit_in: Int,
    from_end: Bool,
    want_last: Bool,
) raises -> String:
    var s_ptr = s.unsafe_ptr()
    var sp = _utf8_split_elem_span(s_ptr, s.byte_length(), has_sep, sep.unsafe_ptr(), sep.byte_length(), maxsplit_in, from_end, want_last)
    var lo = sp[0]
    var hi = sp[1]
    var res = String() if hi <= lo else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(lo), length=hi - lo))
    _ = s
    _ = sep
    return res^

@always_inline
def _utf8_split_elem_view(
    s: _StrView,
    has_sep: Bool,
    sep: StringSlice,
    maxsplit_in: Int,
    from_end: Bool,
    want_last: Bool,
) raises -> _StrView:
    var sp = _utf8_split_elem_span(s._ptr, s._blen, has_sep, sep.unsafe_ptr(), sep.byte_length(), maxsplit_in, from_end, want_last)
    var lo = sp[0]
    var hi = sp[1]
    var bl = hi - lo
    var cp = bl if (s._blen == s._cplen) else _utf8_cp_count(s._ptr.unsafe_offset(lo), bl)
    _ = sep
    return _StrView(s._ptr.unsafe_offset(lo), bl, cp)

@always_inline
def _utf8_ascii_case_span(s_ptr: UnsafePointer[UInt8, _], lo: Int, hi: Int, to_upper: Bool) raises -> String:
    var olen = hi - lo
    if olen <= 0:
        return String()
    if olen <= 256:
        var st_buf = stack_allocation[256, UInt8]()
        if to_upper:
            for k in range(olen):
                var b = s_ptr[unsafe_offset=lo + k]
                if b >= 128:
                    raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII case mapping requires Python")
                st_buf[unsafe_offset=k] = (b - 32) if (b >= 97 and b <= 122) else b
        else:
            for k in range(olen):
                var b = s_ptr[unsafe_offset=lo + k]
                if b >= 128:
                    raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII case mapping requires Python")
                st_buf[unsafe_offset=k] = (b + 32) if (b >= 65 and b <= 90) else b
        return String(unsafe_from_utf8=Span(unsafe_ptr=st_buf, length=olen))
    var out_b = List[UInt8](capacity=olen)
    out_b.resize(unsafe_uninit_length=olen)
    var dst = out_b.unsafe_ptr()
    if to_upper:
        for k in range(olen):
            var b = s_ptr[unsafe_offset=lo + k]
            if b >= 128:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII case mapping requires Python")
            dst[unsafe_offset=k] = (b - 32) if (b >= 97 and b <= 122) else b
    else:
        for k in range(olen):
            var b = s_ptr[unsafe_offset=lo + k]
            if b >= 128:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII case mapping requires Python")
            dst[unsafe_offset=k] = (b + 32) if (b >= 65 and b <= 90) else b
    var res_hp = String(unsafe_from_utf8=Span(unsafe_ptr=dst, length=olen))
    _ = out_b
    return res_hp^

@always_inline
def _utf8_ascii_case(s: StringSlice, to_upper: Bool) raises -> String:
    var res = _utf8_ascii_case_span(s.unsafe_ptr(), 0, s.byte_length(), to_upper)
    _ = s
    return res^

@always_inline
def _utf8_strip_bounds(
    s_ptr: UnsafePointer[UInt8, _],
    s_blen: Int,
    do_left: Bool,
    do_right: Bool,
    has_chars: Bool,
    c_ptr: UnsafePointer[UInt8, _],
    c_blen: Int,
) -> Tuple[Int, Int]:
    var lo = 0
    var hi = s_blen
    if not has_chars:
        if do_left:
            while lo < hi:
                var b = Int(s_ptr[unsafe_offset=lo])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        lo += 1
                        continue
                    break
                var step = _utf8_py_ws_bytes(s_ptr, lo, hi)
                if step == 0:
                    break
                lo += step
        if do_right:
            while hi > lo:
                var b = Int(s_ptr[unsafe_offset=hi - 1])
                if b < 128:
                    if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                        hi -= 1
                        continue
                    break
                var step = _utf8_py_ws_prev_bytes(s_ptr, hi)
                if step == 0:
                    break
                hi -= step
    else:
        if do_left:
            while lo < hi:
                var cw = _utf8_cp_len_at(s_ptr, lo, hi)
                if not _utf8_bytes_in_chars(s_ptr.unsafe_offset(lo), cw, c_ptr, c_blen):
                    break
                lo += cw
        if do_right:
            while hi > lo:
                var cw = _utf8_cp_prev_len(s_ptr, hi)
                if not _utf8_bytes_in_chars(s_ptr.unsafe_offset(hi - cw), cw, c_ptr, c_blen):
                    break
                hi -= cw
    return (lo, hi)

@always_inline
def _utf8_write_ascii_case_span(
    mut buf: _ByteBuf,
    s_ptr: UnsafePointer[UInt8, _],
    lo: Int,
    hi: Int,
    to_upper: Bool,
) raises:
    var olen = hi - lo
    if olen <= 0:
        return
    if buf._len + olen > buf._cap:
        buf._grow(olen)
    var dst = buf._ptr.unsafe_offset(buf._len)
    if to_upper:
        for k in range(olen):
            var b = s_ptr[unsafe_offset=lo + k]
            if b >= 128:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII case mapping requires Python")
            dst[unsafe_offset=k] = (b - 32) if (b >= 97 and b <= 122) else b
    else:
        for k in range(olen):
            var b = s_ptr[unsafe_offset=lo + k]
            if b >= 128:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII case mapping requires Python")
            dst[unsafe_offset=k] = (b + 32) if (b >= 65 and b <= 90) else b
    buf._len += olen

@always_inline
def _utf8_write_ascii_case(mut buf: _ByteBuf, s: StringSlice, to_upper: Bool) raises:
    _utf8_write_ascii_case_span(buf, s.unsafe_ptr(), 0, s.byte_length(), to_upper)
    _ = s

@always_inline
def _utf8_write_strip_ascii_case(
    mut buf: _ByteBuf,
    s: StringSlice,
    do_left: Bool,
    do_right: Bool,
    has_chars: Bool,
    chars: StringSlice,
    to_upper: Bool,
) raises:
    var bnd = _utf8_strip_bounds(
        s.unsafe_ptr(), s.byte_length(), do_left, do_right, has_chars, chars.unsafe_ptr(), chars.byte_length()
    )
    _utf8_write_ascii_case_span(buf, s.unsafe_ptr(), bnd[0], bnd[1], to_upper)
    _ = s
    _ = chars

@always_inline
def _utf8_strip_ascii_case(
    s: StringSlice,
    do_left: Bool,
    do_right: Bool,
    has_chars: Bool,
    chars: StringSlice,
    to_upper: Bool,
) raises -> String:
    var bnd = _utf8_strip_bounds(
        s.unsafe_ptr(), s.byte_length(), do_left, do_right, has_chars, chars.unsafe_ptr(), chars.byte_length()
    )
    var res = _utf8_ascii_case_span(s.unsafe_ptr(), bnd[0], bnd[1], to_upper)
    _ = s
    _ = chars
    return res^

@always_inline
def _utf8_split_2bytes_vec(
    s: StringSlice,
    b1: UInt8,
    b2: UInt8,
    maxsplit_in: Int,
) -> List[String]:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var rem = maxsplit_in if maxsplit_in >= 0 else -1
    var init_cap = (rem + 1) if (rem >= 0 and rem < 4) else 4
    var out = List[String](capacity=init_cap)
    var cur = 0
    if rem < 0:
        for k in range(s_blen):
            var ch = s_ptr[unsafe_offset=k]
            if ch == b1 or ch == b2:
                out.append(String() if k == cur else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=k - cur)))
                cur = k + 1
    else:
        for k in range(s_blen):
            if rem == 0:
                break
            var ch = s_ptr[unsafe_offset=k]
            if ch == b1 or ch == b2:
                out.append(String() if k == cur else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=k - cur)))
                cur = k + 1
                rem -= 1
    out.append(String() if cur >= s_blen else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(cur), length=s_blen - cur)))
    _ = s
    return out^

@always_inline
def _utf8_next_splitlines_str(s: StringSlice, keepends: Bool, mut pos: Int) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var start = pos
    var i = start
    while i < s_blen:
        var b = Int(s_ptr[unsafe_offset=i])
        if (b >= 32 and b < 128) or b == 9:
            i += 1
            continue
        var brk = 0
        if b == 13:
            brk = 2 if (i + 1 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 10) else 1
        elif b == 10 or b == 11 or b == 12 or b == 28 or b == 29 or b == 30:
            brk = 1
        elif b == 0xC2 and i + 1 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 0x85:
            brk = 2
        elif b == 0xE2 and i + 2 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 0x80:
            var b2 = Int(s_ptr[unsafe_offset=i + 2])
            if b2 == 0xA8 or b2 == 0xA9:
                brk = 3
        if brk == 0:
            i += 1
            continue
        var end_idx = (i + brk) if keepends else i
        pos = i + brk
        var res = String() if end_idx == start else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(start), length=end_idx - start))
        _ = s
        return res^
    pos = s_blen
    var res_tail = String() if start >= s_blen else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(start), length=s_blen - start))
    _ = s
    return res_tail^

@always_inline
def _utf8_next_split_str(s: StringSlice, sep: StringSlice, mut pos: Int, mut more: Bool) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    var hit = -1
    if sep_blen == 1:
        var sb = sep_ptr[unsafe_offset=0]
        for k in range(pos, s_blen):
            if s_ptr[unsafe_offset=k] == sb:
                hit = k
                break
    else:
        hit = _utf8_find_bytes(s_ptr, pos, s_blen, sep_ptr, sep_blen)
    if hit < 0:
        var tail = String() if pos >= s_blen else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(pos), length=s_blen - pos))
        pos = s_blen
        more = False
        _ = s
        _ = sep
        return tail^
    var piece = String() if hit == pos else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(pos), length=hit - pos))
    pos = hit + sep_blen
    more = True
    _ = s
    _ = sep
    return piece^

@always_inline
def _utf8_ascii_pred(s: StringSlice, kind: Int) raises -> Bool:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    if kind == 0:
        for k in range(s_blen):
            if Int(s_ptr[unsafe_offset=k]) >= 128:
                _ = s
                return False
        _ = s
        return True
    for k in range(s_blen):
        if Int(s_ptr[unsafe_offset=k]) >= 128:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII string predicate requires Python")
    if s_blen == 0:
        _ = s
        return False
    if kind == 1:
        for k in range(s_blen):
            var b = Int(s_ptr[unsafe_offset=k])
            if b < 48 or b > 57:
                _ = s
                return False
    elif kind == 2:
        for k in range(s_blen):
            var b = Int(s_ptr[unsafe_offset=k])
            if not ((b >= 65 and b <= 90) or (b >= 97 and b <= 122)):
                _ = s
                return False
    elif kind == 3:
        for k in range(s_blen):
            var b = Int(s_ptr[unsafe_offset=k])
            if not ((b >= 48 and b <= 57) or (b >= 65 and b <= 90) or (b >= 97 and b <= 122)):
                _ = s
                return False
    else:
        for k in range(s_blen):
            var b = Int(s_ptr[unsafe_offset=k])
            if not (b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31)):
                _ = s
                return False
    _ = s
    return True

@always_inline
def _utf8_splitlines_vec(s: StringSlice, keepends: Bool) -> List[String]:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var out = List[String](capacity=8)
    if s_blen == 0:
        _ = s
        return out^
    var line_start = 0
    var i = 0
    while i < s_blen:
        var b = Int(s_ptr[unsafe_offset=i])
        var brk = 0
        if b == 13:
            brk = 2 if (i + 1 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 10) else 1
        elif b == 10 or b == 11 or b == 12 or b == 28 or b == 29 or b == 30:
            brk = 1
        elif b == 0xC2 and i + 1 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 0x85:
            brk = 2
        elif b == 0xE2 and i + 2 < s_blen and Int(s_ptr[unsafe_offset=i + 1]) == 0x80:
            var b2 = Int(s_ptr[unsafe_offset=i + 2])
            if b2 == 0xA8 or b2 == 0xA9:
                brk = 3
        if brk == 0:
            i += 1
            continue
        var end_idx = (i + brk) if keepends else i
        out.append(String() if end_idx == line_start else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(line_start), length=end_idx - line_start)))
        i += brk
        line_start = i
    if line_start < s_blen:
        out.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(line_start), length=s_blen - line_start)))
    _ = s
    return out^

@always_inline
def _utf8_removeprefix(s: StringSlice, pfx: StringSlice) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var p_ptr = pfx.unsafe_ptr()
    var p_blen = pfx.byte_length()
    if s_blen >= p_blen:
        var eq = True
        for k in range(p_blen):
            if s_ptr[unsafe_offset=k] != p_ptr[unsafe_offset=k]:
                eq = False
                break
        if eq:
            var rem = s_blen - p_blen
            var res = String() if rem == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(p_blen), length=rem))
            _ = s
            _ = pfx
            return res^
    var res0 = String() if s_blen == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
    _ = s
    _ = pfx
    return res0^

@always_inline
def _utf8_removesuffix(s: StringSlice, sfx: StringSlice) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var f_ptr = sfx.unsafe_ptr()
    var f_blen = sfx.byte_length()
    if s_blen >= f_blen:
        var off = s_blen - f_blen
        var eq = True
        for k in range(f_blen):
            if s_ptr[unsafe_offset=off + k] != f_ptr[unsafe_offset=k]:
                eq = False
                break
        if eq:
            var res = String() if off == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=off))
            _ = s
            _ = sfx
            return res^
    var res0 = String() if s_blen == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
    _ = s
    _ = sfx
    return res0^

@always_inline
def _utf8_removeprefix_view(v: _StrView, pfx: StringSlice) -> _StrView:
    var s_ptr = v._ptr
    var s_blen = v._blen
    var p_ptr = pfx.unsafe_ptr()
    var p_blen = pfx.byte_length()
    if p_blen == 0 or s_blen < p_blen:
        _ = pfx
        return v
    for k in range(p_blen):
        if s_ptr[unsafe_offset=k] != p_ptr[unsafe_offset=k]:
            _ = pfx
            return v
    var rem = s_blen - p_blen
    var cp = rem if (v._blen == v._cplen) else _utf8_cp_count(s_ptr.unsafe_offset(p_blen), rem)
    _ = pfx
    return _StrView(s_ptr.unsafe_offset(p_blen), rem, cp)

@always_inline
def _utf8_removesuffix_view(v: _StrView, sfx: StringSlice) -> _StrView:
    var s_ptr = v._ptr
    var s_blen = v._blen
    var f_ptr = sfx.unsafe_ptr()
    var f_blen = sfx.byte_length()
    if f_blen == 0 or s_blen < f_blen:
        _ = sfx
        return v
    var off = s_blen - f_blen
    for k in range(f_blen):
        if s_ptr[unsafe_offset=off + k] != f_ptr[unsafe_offset=k]:
            _ = sfx
            return v
    var cp = off if (v._blen == v._cplen) else _utf8_cp_count(s_ptr, off)
    _ = sfx
    return _StrView(s_ptr, off, cp)

@always_inline
def _utf8_zfill(s: StringSlice, width: Int) raises -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var cp_len = _utf8_cp_count(s_ptr, s_blen)
    var pad = width - cp_len
    if pad <= 0:
        var res0 = String() if s_blen == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        return res0^
    if pad > 1073741824 - s_blen:
        raise Error("HOTLOOP_INTEGER_OVERFLOW: zfill width too large")
    var out_len = s_blen + pad
    var buf = _ByteBuf(max(32, out_len))
    var start = 0
    if s_blen > 0:
        var b0 = Int(s_ptr[unsafe_offset=0])
        if b0 == 43 or b0 == 45:
            buf.write_byte(UInt8(b0))
            start = 1
    for _ in range(pad):
        buf.write_byte(UInt8(48))
    if start < s_blen:
        buf.write_bytes(s_ptr.unsafe_offset(start), s_blen - start)
    _ = s
    return buf.to_string()

@always_inline
def _utf8_ascii_capitalize(s: StringSlice) raises -> String:
    var s_ptr = s.unsafe_ptr()
    var olen = s.byte_length()
    if olen <= 0:
        _ = s
        return String()
    var buf = _ByteBuf(max(64, olen))
    var b0 = s_ptr[unsafe_offset=0]
    if b0 >= 128:
        _ = s
        raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII capitalize requires Python")
    buf.write_byte((b0 - 32) if (b0 >= 97 and b0 <= 122) else b0)
    for k in range(1, olen):
        var bk = s_ptr[unsafe_offset=k]
        if bk >= 128:
            _ = s
            raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII capitalize requires Python")
        buf.write_byte((bk + 32) if (bk >= 65 and bk <= 90) else bk)
    _ = s
    return buf.to_string()

@always_inline
def _utf8_ascii_swapcase(s: StringSlice) raises -> String:
    var s_ptr = s.unsafe_ptr()
    var olen = s.byte_length()
    if olen <= 0:
        _ = s
        return String()
    var buf = _ByteBuf(max(64, olen))
    for k in range(olen):
        var b = s_ptr[unsafe_offset=k]
        if b >= 128:
            _ = s
            raise Error("HOTLOOP_PYTHON_SEMANTICS: non-ASCII swapcase requires Python")
        if b >= 97 and b <= 122:
            buf.write_byte(b - 32)
        elif b >= 65 and b <= 90:
            buf.write_byte(b + 32)
        else:
            buf.write_byte(b)
    _ = s
    return buf.to_string()

@always_inline
def _utf8_pad(s: StringSlice, width: Int, fill: StringSlice, mode: Int) raises -> String:
    var f_ptr = fill.unsafe_ptr()
    var f_len = fill.byte_length()
    if _utf8_cp_count(f_ptr, f_len) != 1:
        _ = s
        _ = fill
        raise Error("HOTLOOP_PYTHON_SEMANTICS: pad fill character must be 1 codepoint")
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var cp_len = _utf8_cp_count(s_ptr, s_blen)
    var pad = width - cp_len
    if pad <= 0:
        var res0 = String() if s_blen == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=s_blen))
        _ = s
        _ = fill
        return res0^
    if pad > (1073741824 - s_blen) // f_len:
        _ = s
        _ = fill
        raise Error("HOTLOOP_INTEGER_OVERFLOW: pad width too large")
    var left_pad = 0
    var right_pad = 0
    if mode == 0:
        right_pad = pad
    elif mode == 1:
        left_pad = pad
    else:
        left_pad = (pad >> 1) + (pad & width & 1)
        right_pad = pad - left_pad
    var out_len = s_blen + pad * f_len
    var buf = _ByteBuf(max(64, out_len))
    if f_len == 1:
        var fb = f_ptr[unsafe_offset=0]
        for _ in range(left_pad):
            buf.write_byte(fb)
        if s_blen > 0:
            buf.write_bytes(s_ptr, s_blen)
        for _ in range(right_pad):
            buf.write_byte(fb)
    else:
        for _ in range(left_pad):
            buf.write_bytes(f_ptr, f_len)
        if s_blen > 0:
            buf.write_bytes(s_ptr, s_blen)
        for _ in range(right_pad):
            buf.write_bytes(f_ptr, f_len)
    _ = s
    _ = fill
    return buf.to_string()

@always_inline
def _utf8_skip_ws(ptr: UnsafePointer[UInt8, _], blen: Int, pos_in: Int) -> Int:
    var i = pos_in
    while i < blen:
        var b = Int(ptr[unsafe_offset=i])
        if b < 128:
            if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                i += 1
                continue
            break
        var st = _utf8_py_ws_bytes(ptr, i, blen)
        if st == 0:
            break
        i += st
    return i

@always_inline
def _utf8_next_split_ws_view(v: _StrView, mut pos: Int) -> _StrView:
    var s_ptr = v._ptr
    var s_blen = v._blen
    var start = pos
    var i = start
    var all_ascii = (v._blen == v._cplen)
    var non_ascii_seen = False
    while i < s_blen:
        var b = Int(s_ptr[unsafe_offset=i])
        if b < 128:
            if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                break
            i += 1
            continue
        if not all_ascii:
            non_ascii_seen = True
        var st = _utf8_py_ws_bytes(s_ptr, i, s_blen)
        if st > 0:
            break
        i += _utf8_cp_len_at(s_ptr, i, s_blen)
    pos = _utf8_skip_ws(s_ptr, s_blen, i)
    var nb = i - start
    if nb <= 0:
        return _StrView(s_ptr, 0, 0)
    var cp = nb if not non_ascii_seen else _utf8_cp_count(s_ptr.unsafe_offset(start), nb)
    return _StrView(s_ptr.unsafe_offset(start), nb, cp)

@always_inline
def _utf8_next_split_ws_str(s: StringSlice, mut pos: Int) -> String:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var start = pos
    var i = start
    while i < s_blen:
        var b = Int(s_ptr[unsafe_offset=i])
        if b < 128:
            if b == 32 or (b >= 9 and b <= 13) or (b >= 28 and b <= 31):
                break
            i += 1
            continue
        var st = _utf8_py_ws_bytes(s_ptr, i, s_blen)
        if st > 0:
            break
        i += _utf8_cp_len_at(s_ptr, i, s_blen)
    pos = _utf8_skip_ws(s_ptr, s_blen, i)
    var res = String() if i <= start else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(start), length=i - start))
    _ = s
    return res^

@always_inline
def _utf8_rsplit_vec(
    s: StringSlice,
    has_sep: Bool,
    sep: StringSlice,
    maxsplit_in: Int,
) raises -> List[String]:
    var s_ptr = s.unsafe_ptr()
    var s_blen = s.byte_length()
    var sep_ptr = sep.unsafe_ptr()
    var sep_blen = sep.byte_length()
    var rem = maxsplit_in if maxsplit_in >= 0 else -1
    var rev = List[String](capacity=(rem + 1) if (rem >= 0 and rem < 4) else 4)
    if not has_sep:
        var hi = s_blen
        while hi > 0:
            var st = _utf8_py_ws_prev_bytes(s_ptr, hi)
            if st == 0:
                break
            hi -= st
        if hi <= 0:
            _ = s
            return rev^
        if rem == 0:
            var lo0 = 0
            while lo0 < hi:
                var st = _utf8_py_ws_bytes(s_ptr, lo0, hi)
                if st == 0:
                    break
                lo0 += st
            var out0 = List[String](capacity=1)
            out0.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(lo0), length=hi - lo0)))
            _ = s
            return out0^
        while hi > 0:
            if rem == 0:
                var lo_rem = 0
                while lo_rem < hi:
                    var st = _utf8_py_ws_bytes(s_ptr, lo_rem, hi)
                    if st == 0:
                        break
                    lo_rem += st
                if hi > lo_rem:
                    rev.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(lo_rem), length=hi - lo_rem)))
                break
            var j = hi
            while j > 0:
                var st = _utf8_py_ws_prev_bytes(s_ptr, j)
                if st > 0:
                    break
                j -= _utf8_cp_prev_len(s_ptr, j)
            rev.append(String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(j), length=hi - j)))
            hi = j
            while hi > 0:
                var st = _utf8_py_ws_prev_bytes(s_ptr, hi)
                if st == 0:
                    break
                hi -= st
            if rem > 0:
                rem -= 1
    else:
        if sep_blen == 0:
            raise Error("HOTLOOP_VALUE_ERROR: empty separator")
        var cur = s_blen
        while rem != 0 and cur >= sep_blen:
            var hit = -1
            if sep_blen == 1:
                var sb = sep_ptr[unsafe_offset=0]
                var k = cur - 1
                while k >= 0:
                    if s_ptr[unsafe_offset=k] == sb:
                        hit = k
                        break
                    k -= 1
            else:
                var k = cur - sep_blen
                while k >= 0:
                    var ok = True
                    for m in range(sep_blen):
                        if s_ptr[unsafe_offset=k + m] != sep_ptr[unsafe_offset=m]:
                            ok = False
                            break
                    if ok:
                        hit = k
                        break
                    k -= 1
            if hit < 0:
                break
            var piece_len = cur - (hit + sep_blen)
            rev.append(String() if piece_len == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr.unsafe_offset(hit + sep_blen), length=piece_len)))
            cur = hit
            if rem > 0:
                rem -= 1
        rev.append(String() if cur == 0 else String(unsafe_from_utf8=Span(unsafe_ptr=s_ptr, length=cur)))
    var n_rev = len(rev)
    var out = List[String](capacity=n_rev)
    var idx = n_rev - 1
    while idx >= 0:
        out.append(rev[idx].copy())
        idx -= 1
    _ = s
    _ = sep
    return out^

@always_inline
def _py_str_to_int_base(s: StringSlice, base_in: Int) raises -> Int:
    if base_in != 0 and (base_in < 2 or base_in > 36):
        return _raise_int_err("HOTLOOP_VALUE_ERROR: int() base must be >= 2 and <= 36, or 0")
    var ptr = s.unsafe_ptr()
    var blen = s.byte_length()
    var lo = 0
    var hi = blen
    while lo < hi:
        var st = _utf8_py_ws_bytes(ptr, lo, hi)
        if st == 0:
            break
        lo += st
    while hi > lo:
        var st = _utf8_py_ws_prev_bytes(ptr, hi)
        if st == 0:
            break
        hi -= st
    if lo >= hi:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
    var neg = False
    var b0 = Int(ptr[unsafe_offset=lo])
    if b0 == 45:
        neg = True
        lo += 1
    elif b0 == 43:
        lo += 1
    if lo >= hi:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
    var base = base_in
    var had_pfx = False
    if lo + 1 < hi and Int(ptr[unsafe_offset=lo]) == 48:
        var b1 = Int(ptr[unsafe_offset=lo + 1])
        if (b1 == 120 or b1 == 88) and (base == 0 or base == 16):
            base = 16
            lo += 2
            had_pfx = True
        elif (b1 == 98 or b1 == 66) and (base == 0 or base == 2):
            base = 2
            lo += 2
            had_pfx = True
        elif (b1 == 111 or b1 == 79) and (base == 0 or base == 8):
            base = 8
            lo += 2
            had_pfx = True
    if base == 0:
        base = 10
        if Int(ptr[unsafe_offset=lo]) == 48:
            for k in range(lo, hi):
                var ch = Int(ptr[unsafe_offset=k])
                if ch == 95:
                    if k + 1 < hi and Int(ptr[unsafe_offset=k + 1]) == 95:
                        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 0")
                    continue
                if ch != 48:
                    return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 0")
            if Int(ptr[unsafe_offset=hi - 1]) == 95:
                return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 0")
            _ = s
            return 0
    if lo >= hi:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
    if (not had_pfx and Int(ptr[unsafe_offset=lo]) == 95) or Int(ptr[unsafe_offset=hi - 1]) == 95:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
    var acc: Int128 = 0
    var prev_us = False
    var saw_digit = False
    for k in range(lo, hi):
        var c = Int(ptr[unsafe_offset=k])
        if c == 95:
            if prev_us:
                return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
            prev_us = True
            continue
        if c >= 128:
            return _raise_int_err("HOTLOOP_PYTHON_SEMANTICS: non-ASCII int() requires Python")
        var dv = -1
        if c >= 48 and c <= 57:
            dv = c - 48
        elif c >= 97 and c <= 122:
            dv = c - 87
        elif c >= 65 and c <= 90:
            dv = c - 55
        if dv < 0 or dv >= base:
            return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
        acc = acc * Int128(base) + Int128(dv)
        if acc > Int128(9223372036854775808):
            return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
        prev_us = False
        saw_digit = True
    _ = s
    if not saw_digit:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int()")
    var signed = -acc if neg else acc
    var out = Int(signed)
    if Int128(out) != signed:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
    return out

@always_inline
def _py_str_to_int(s: StringSlice) raises -> Int:
    var ptr = s.unsafe_ptr()
    var blen = s.byte_length()
    var lo = 0
    var hi = blen
    while lo < hi:
        var st = _utf8_py_ws_bytes(ptr, lo, hi)
        if st == 0:
            break
        lo += st
    while hi > lo:
        var st = _utf8_py_ws_prev_bytes(ptr, hi)
        if st == 0:
            break
        hi -= st
    if lo >= hi:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    var neg = False
    var b0 = Int(ptr[unsafe_offset=lo])
    if b0 == 45:
        neg = True
        lo += 1
    elif b0 == 43:
        lo += 1
    if lo >= hi:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    if Int(ptr[unsafe_offset=lo]) == 95 or Int(ptr[unsafe_offset=hi - 1]) == 95:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    if hi - lo <= 18:
        var acc64: Int = 0
        var ok64 = True
        for k in range(lo, hi):
            var d = Int(ptr[unsafe_offset=k]) - 48
            if d < 0 or d > 9:
                ok64 = False
                break
            acc64 = acc64 * 10 + d
        if ok64:
            _ = s
            return -acc64 if neg else acc64
    var acc: Int128 = 0
    var prev_us = False
    var saw_digit = False
    for k in range(lo, hi):
        var c = Int(ptr[unsafe_offset=k])
        if c >= 48 and c <= 57:
            acc = acc * 10 + Int128(c - 48)
            if acc > Int128(9223372036854775808):
                return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
            prev_us = False
            saw_digit = True
        elif c == 95:
            if prev_us:
                return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
            prev_us = True
        elif c >= 128:
            return _raise_int_err("HOTLOOP_PYTHON_SEMANTICS: non-ASCII int() requires Python")
        else:
            return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    _ = s
    if not saw_digit:
        return _raise_int_err("HOTLOOP_VALUE_ERROR: invalid literal for int() with base 10")
    var signed = -acc if neg else acc
    var out = Int(signed)
    if Int128(out) != signed:
        return _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer exceeds native range")
    return out

@always_inline
def _py_str_mul(s: StringSlice, n: Int) raises -> String:
    var s_ptr = s.unsafe_ptr()
    var blen = s.byte_length()
    if n <= 0 or blen == 0:
        return String()
    if n > 1073741824 // max(1, blen):
        raise Error("HOTLOOP_VALUE_ERROR: repeated string too large")
    var total = blen * n
    var buf = _ByteBuf(total)
    for _ in range(n):
        buf.write_bytes(s_ptr, blen)
    _ = s
    return buf.to_string()

@always_inline
def _py_pystr_eq(a: _PyStr, b: String) -> Bool:
    if a._ext_ptr:
        var blen = b.byte_length()
        if a._ext_len != blen:
            return False
        var ap = a._ext_ptr.unsafe_value()
        var bp = b.as_bytes().unsafe_ptr()
        for k in range(blen):
            if ap[unsafe_offset=k] != bp[unsafe_offset=k]:
                return False
        return True
    return a._s == b

@always_inline
def _bs_contains_lit(s: _ByteSpan, lptr: UnsafePointer[UInt8, _], m: Int) -> Bool:
    if m == 0:
        return True
    var n = s._len
    if m > n:
        return False
    var limit = n - m
    var sp = s._ptr
    var base = s._start
    var first = lptr[unsafe_offset=0]
    for i in range(limit + 1):
        if sp[unsafe_offset=base + i] == first:
            var ok = True
            for k in range(1, m):
                if sp[unsafe_offset=base + i + k] != lptr[unsafe_offset=k]:
                    ok = False
                    break
            if ok:
                return True
    return False

@always_inline
def _py_range_contains_int(v: Int, start: Int, stop: Int, step: Int) raises -> Bool:
    if step == 0:
        _ = _raise_int_err("HOTLOOP_VALUE_ERROR: range() arg 3 must not be zero")
    if step > 0:
        if v < start or v >= stop:
            return False
        return (Int128(v) - Int128(start)) % Int128(step) == 0
    if v > start or v <= stop:
        return False
    return (Int128(start) - Int128(v)) % Int128(-step) == 0

@always_inline
def _py_range_contains_float(v: Float64, start: Int, stop: Int, step: Int) raises -> Bool:
    if step == 0:
        _ = _raise_int_err("HOTLOOP_VALUE_ERROR: range() arg 3 must not be zero")
    if not math.isfinite(v) or math.trunc(v) != v:
        return False
    if v < -9223372036854775808.0 or v > 9223372036854774784.0:
        return False
    return _py_range_contains_int(Int(v), start, stop, step)

@always_inline
def _py_list_contains_int(xs: List[Int], v: Int) -> Bool:
    for k in range(len(xs)):
        if xs[k] == v:
            return True
    return False

@always_inline
def _py_ptr_contains_int(xs: UnsafePointer[Int, ImmUntrackedOrigin], n: Int, v: Int) -> Bool:
    for k in range(n):
        if xs[unsafe_offset=k] == v:
            return True
    return False

@always_inline
def _py_sptr_contains_int(xs: UnsafePointer[Int, ImmUntrackedOrigin], n: Int, stride: Int, v: Int) -> Bool:
    for k in range(n):
        if xs[unsafe_offset=k * stride] == v:
            return True
    return False

@always_inline
def _py_list_contains_float_of_int(xs: List[Int], v: Float64) -> Bool:
    if not math.isfinite(v) or math.trunc(v) != v or v < -9223372036854775808.0 or v > 9223372036854774784.0:
        return False
    return _py_list_contains_int(xs, Int(v))

@always_inline
def _py_list_contains_float(xs: List[Float64], v: Float64) raises -> Bool:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    for k in range(len(xs)):
        if xs[k] == v:
            return True
    return False

@always_inline
def _py_ptr_contains_float(xs: UnsafePointer[Float64, ImmUntrackedOrigin], n: Int, v: Float64) raises -> Bool:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    for k in range(n):
        if xs[unsafe_offset=k] == v:
            return True
    return False

@always_inline
def _py_sptr_contains_float(xs: UnsafePointer[Float64, ImmUntrackedOrigin], n: Int, stride: Int, v: Float64) raises -> Bool:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    for k in range(n):
        if xs[unsafe_offset=k * stride] == v:
            return True
    return False

@always_inline
def _py_list_contains_bool(xs: List[Bool], v: Int) -> Bool:
    for k in range(len(xs)):
        if (1 if xs[k] else 0) == v:
            return True
    return False

@always_inline
def _py_list_contains_str(xs: List[String], v: String) -> Bool:
    for k in range(len(xs)):
        if xs[k] == v:
            return True
    return False

@always_inline
def _py_list_contains_pystr(xs: List[_PyStr], v: String) -> Bool:
    for k in range(len(xs)):
        if _py_pystr_eq(xs[k], v):
            return True
    return False

@always_inline
def _sv_slice_eq(sv: _StrView, vp: UnsafePointer[UInt8, _], vl: Int) -> Bool:
    if sv._blen != vl:
        return False
    for j in range(vl):
        if sv._ptr[unsafe_offset=j] != vp[unsafe_offset=j]:
            return False
    return True

@always_inline
def _py_list_contains_strview(xs: _PyListStrView, v: StringSlice) raises -> Bool:
    var vp = v.unsafe_ptr()
    var vl = v.byte_length()
    for k in range(xs._len):
        if _sv_slice_eq(xs[k], vp, vl):
            _ = v
            return True
    _ = v
    return False

@always_inline
def _py_dict_get_req[K: KeyElement, V: Copyable](d: Dict[K, V], k: K) raises -> V:
    try:
        return d[k].copy()
    except:
        _raise_key_err("HOTLOOP_KEY_ERROR: key not found")
        raise Error("HOTLOOP_KEY_ERROR: key not found")

@always_inline
def _py_dict_get_req_str[V: Copyable](d: Dict[String, V], k: String) raises -> V:
    try:
        return d[k].copy()
    except:
        raise Error("HOTLOOP_KEY_ERROR_STR: " + k)

@always_inline
def _py_dict_get_req_int[V: Copyable](d: Dict[Int, V], k: Int) raises -> V:
    try:
        return d[k].copy()
    except:
        raise Error("HOTLOOP_KEY_ERROR_INT: " + String(k))

@always_inline
def _py_dict_get_def[K: KeyElement, V: Copyable](d: Dict[K, V], k: K, default_v: V) -> V:
    try:
        return d[k].copy()
    except:
        return default_v.copy()

@always_inline
def _py_dict_pop_req[K: KeyElement & Deinitable, V: Copyable](mut d: Dict[K, V], k: K) raises -> V:
    if k not in d:
        _raise_key_err("HOTLOOP_KEY_ERROR: key not found")
    return d.pop(k)

@always_inline
def _py_dict_pop_req_str[V: Copyable](mut d: Dict[String, V], k: String) raises -> V:
    if k not in d:
        raise Error("HOTLOOP_KEY_ERROR_STR: " + k)
    return d.pop(k)

@always_inline
def _py_dict_pop_req_int[V: Copyable](mut d: Dict[Int, V], k: Int) raises -> V:
    if k not in d:
        raise Error("HOTLOOP_KEY_ERROR_INT: " + String(k))
    return d.pop(k)

@always_inline
def _py_dict_pop_def[K: KeyElement & Deinitable, V: Copyable](mut d: Dict[K, V], k: K, default_v: V) -> V:
    if k in d:
        try:
            return d.pop(k)
        except:
            pass
    return default_v.copy()

@always_inline
def _py_dict_add_default_int[K: KeyElement & Copyable & Deinitable](mut d: Dict[K, Int], k: K, init_v: Int, delta: Int) raises:
    var miss = False
    var ovf = False
    try:
        ref v = d[k]
        if (delta > 0 and v > Int.MAX - delta) or (delta < 0 and v < Int.MIN - delta):
            ovf = True
        else:
            v += delta
    except:
        miss = True
    if ovf:
        _ = _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer addition overflow")
    if miss:
        var kc = k.copy()
        d[kc^] = _checked_add(init_v, delta)

@always_inline
def _py_dict_add_req_int[K: KeyElement & Copyable & Deinitable](mut d: Dict[K, Int], k: K, delta: Int) raises:
    var miss = False
    var ovf = False
    try:
        ref v = d[k]
        if (delta > 0 and v > Int.MAX - delta) or (delta < 0 and v < Int.MIN - delta):
            ovf = True
        else:
            v += delta
    except:
        miss = True
    if ovf:
        _ = _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer addition overflow")
    if miss:
        _raise_key_err("HOTLOOP_KEY_ERROR: key not found")

@always_inline
def _py_dict_add_req_int_str(mut d: Dict[String, Int], k: String, delta: Int) raises:
    var miss = False
    var ovf = False
    try:
        ref v = d[k]
        if (delta > 0 and v > Int.MAX - delta) or (delta < 0 and v < Int.MIN - delta):
            ovf = True
        else:
            v += delta
    except:
        miss = True
    if ovf:
        _ = _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer addition overflow")
    if miss:
        raise Error("HOTLOOP_KEY_ERROR_STR: " + k)

@always_inline
def _py_dict_add_req_int_int(mut d: Dict[Int, Int], k: Int, delta: Int) raises:
    var miss = False
    var ovf = False
    try:
        ref v = d[k]
        if (delta > 0 and v > Int.MAX - delta) or (delta < 0 and v < Int.MIN - delta):
            ovf = True
        else:
            v += delta
    except:
        miss = True
    if ovf:
        _ = _raise_int_err("HOTLOOP_INTEGER_OVERFLOW: integer addition overflow")
    if miss:
        raise Error("HOTLOOP_KEY_ERROR_INT: " + String(k))

@always_inline
def _py_dict_setdefault[K: KeyElement & Copyable & Deinitable, V: Copyable & Deinitable](mut d: Dict[K, V], k: K, default_v: V) -> V:
    try:
        return d[k].copy()
    except:
        var kc = k.copy()
        d[kc^] = default_v.copy()
        return default_v.copy()

@always_inline
def _py_dict_update[K: KeyElement & Copyable & Deinitable, V: Copyable & Deinitable](mut d: Dict[K, V], other: Dict[K, V]):
    for e in other.items():
        var kc = e.key.copy()
        d[kc^] = e.value.copy()

@always_inline
def _py_dict_eq[K: KeyElement & Copyable & Deinitable, V: Equatable & Copyable & Deinitable](a: Dict[K, V], b: Dict[K, V]) -> Bool:
    if len(a) != len(b):
        return False
    for e in a.items():
        if e.key not in b:
            return False
        try:
            var ov = b[e.key].copy()
            if ov != e.value:
                return False
        except:
            return False
    return True

@always_inline
def _py_bool[K: KeyElement, V: Copyable](d: Dict[K, V]) -> Bool:
    return len(d) > 0

@always_inline
def _py_list_extend[T: Copyable & Movable](mut xs: List[T], other: List[T]):
    xs.extend(other.copy())

@always_inline
def _py_set_add[K: KeyElement & Copyable & Deinitable](mut s: Dict[K, UInt8], k: K):
    s[k.copy()] = 1

@always_inline
def _py_set_discard[K: KeyElement & Deinitable](mut s: Dict[K, UInt8], k: K):
    try:
        _ = s.pop(k)
    except:
        pass

@always_inline
def _py_set_remove[K: KeyElement & Deinitable](mut s: Dict[K, UInt8], k: K) raises:
    try:
        _ = s.pop(k)
    except:
        _raise_key_err("HOTLOOP_KEY_ERROR: key not found in set")

@always_inline
def _py_set_update[K: KeyElement & Copyable & Deinitable](mut s: Dict[K, UInt8], other: Dict[K, UInt8]):
    for e in other.keys():
        s[e.copy()] = 1

@always_inline
def _py_set_to_list[K: KeyElement & Copyable & Deinitable](s: Dict[K, UInt8]) -> List[K]:
    var out = List[K](capacity=len(s))
    for e in s.keys():
        out.append(e.copy())
    return out^

@always_inline
def _py_set_union[K: KeyElement & Copyable & Deinitable](a: Dict[K, UInt8], b: Dict[K, UInt8]) -> Dict[K, UInt8]:
    var out = a.copy()
    for e in b.keys():
        out[e.copy()] = 1
    return out^

@always_inline
def _py_set_inter[K: KeyElement & Copyable & Deinitable](a: Dict[K, UInt8], b: Dict[K, UInt8]) -> Dict[K, UInt8]:
    var out = Dict[K, UInt8]()
    if len(a) <= len(b):
        for e in a.keys():
            if e in b:
                out[e.copy()] = 1
    else:
        for e in b.keys():
            if e in a:
                out[e.copy()] = 1
    return out^

@always_inline
def _py_set_diff[K: KeyElement & Copyable & Deinitable](a: Dict[K, UInt8], b: Dict[K, UInt8]) -> Dict[K, UInt8]:
    var out = Dict[K, UInt8]()
    for e in a.keys():
        if e not in b:
            out[e.copy()] = 1
    return out^

@always_inline
def _py_set_symdiff[K: KeyElement & Copyable & Deinitable](a: Dict[K, UInt8], b: Dict[K, UInt8]) -> Dict[K, UInt8]:
    var out = Dict[K, UInt8]()
    for e in a.keys():
        if e not in b:
            out[e.copy()] = 1
    for e in b.keys():
        if e not in a:
            out[e.copy()] = 1
    return out^

@always_inline
def _py_set_iinter[K: KeyElement & Copyable & Deinitable](mut a: Dict[K, UInt8], b: Dict[K, UInt8]):
    var tmp = _py_set_inter(a, b)
    a = tmp^

@always_inline
def _py_set_idiff[K: KeyElement & Copyable & Deinitable](mut a: Dict[K, UInt8], b: Dict[K, UInt8]):
    var tmp = _py_set_diff(a, b)
    a = tmp^

@always_inline
def _py_set_isymdiff[K: KeyElement & Copyable & Deinitable](mut a: Dict[K, UInt8], b: Dict[K, UInt8]):
    var tmp = _py_set_symdiff(a, b)
    a = tmp^

@always_inline
def _py_set_issubset[K: KeyElement & Copyable & Deinitable](a: Dict[K, UInt8], b: Dict[K, UInt8]) -> Bool:
    if len(a) > len(b):
        return False
    for e in a.keys():
        if e not in b:
            return False
    return True

@always_inline
def _py_set_isdisjoint[K: KeyElement & Copyable & Deinitable](a: Dict[K, UInt8], b: Dict[K, UInt8]) -> Bool:
    if len(a) <= len(b):
        for e in a.keys():
            if e in b:
                return False
    else:
        for e in b.keys():
            if e in a:
                return False
    return True

@always_inline
def _py_list_insert[T: Copyable & Movable & Deinitable](mut xs: List[T], idx_in: Int, val: T):
    var n = len(xs)
    var idx = idx_in
    if idx < 0:
        idx += n
    if idx < 0:
        idx = 0
    elif idx > n:
        idx = n
    xs.append(val.copy())
    var k = n
    while k > idx:
        xs[k] = xs[k - 1].copy()
        k -= 1
    xs[idx] = val.copy()

@always_inline
def _py_list_remove_eq[T: Equatable & Copyable & Movable & Deinitable](mut xs: List[T], val: T) raises:
    var n = len(xs)
    for i in range(n):
        if xs[i] == val:
            _ = xs.pop(i)
            return
    raise Error("HOTLOOP_VALUE_ERROR: list.remove(x): x not in list")

@always_inline
def _py_list_remove_float(mut xs: List[Float64], val: Float64) raises:
    if val != val:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var n = len(xs)
    for i in range(n):
        if xs[i] == val:
            _ = xs.pop(i)
            return
    raise Error("HOTLOOP_VALUE_ERROR: list.remove(x): x not in list")

@always_inline
def _py_list_del[T: Copyable & Deinitable](mut xs: List[T], idx_in: Int) raises:
    var n = len(xs)
    if n == 0:
        raise Error("HOTLOOP_INDEX_ERROR: list assignment index out of range")
    var idx = idx_in
    if idx < 0:
        idx += n
    if idx < 0 or idx >= n:
        raise Error("HOTLOOP_INDEX_ERROR: list assignment index out of range")
    _ = xs.pop(idx)

@always_inline
def _py_list_pop[T: Copyable & Movable](mut xs: List[T], has_idx: Bool, idx_in: Int) raises -> T:
    var n = len(xs)
    if n == 0:
        raise Error("HOTLOOP_INDEX_ERROR: pop from empty list")
    var idx = idx_in if has_idx else (n - 1)
    if idx < 0:
        idx += n
    if idx < 0 or idx >= n:
        raise Error("HOTLOOP_INDEX_ERROR: pop index out of range")
    return xs.pop(idx)

@always_inline
def _py_list_repeat[T: Copyable](val: T, count: Int) raises -> List[T]:
    if count <= 0:
        return List[T]()
    if count > 67108864:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: list repeat exceeds native cap")
    return List[T](length=count, fill=val)

@always_inline
def _py_list_reverse[T: Copyable & Movable](mut xs: List[T]):
    xs.reverse()

@always_inline
def _py_sorted_int(xs: List[Int], rev: Bool) -> List[Int]:
    var n = len(xs)
    var out = xs.copy()
    if n <= 1:
        return out^
    var tmp = List[Int](capacity=n)
    for k in range(n):
        tmp.append(out[k])
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var take_left = (out[i] >= out[j]) if rev else (out[i] <= out[j])
                if take_left:
                    tmp[k] = out[i]
                    i += 1
                else:
                    tmp[k] = out[j]
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = out[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = out[j]
                j += 1
                k += 1
            for m_i in range(lo, hi):
                out[m_i] = tmp[m_i]
            lo += 2 * w
        w *= 2
    return out^

@always_inline
def _py_sorted_float(xs: List[Float64], rev: Bool) raises -> List[Float64]:
    var n = len(xs)
    var out = xs.copy()
    if n <= 1:
        return out^
    var tmp = List[Float64](capacity=n)
    for k in range(n):
        var val = out[k]
        if val != val:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN ordering in sorted() requires Python")
        tmp.append(val)
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var take_left = (out[i] >= out[j]) if rev else (out[i] <= out[j])
                if take_left:
                    tmp[k] = out[i]
                    i += 1
                else:
                    tmp[k] = out[j]
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = out[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = out[j]
                j += 1
                k += 1
            for m_i in range(lo, hi):
                out[m_i] = tmp[m_i]
            lo += 2 * w
        w *= 2
    return out^

@always_inline
def _py_sorted_bool(xs: List[Bool], rev: Bool) -> List[Bool]:
    var n = len(xs)
    var n_true: Int = 0
    for k in range(n):
        if xs[k]:
            n_true += 1
    var n_false = n - n_true
    var out = List[Bool](capacity=n)
    if rev:
        for _ in range(n_true):
            out.append(True)
        for _ in range(n_false):
            out.append(False)
    else:
        for _ in range(n_false):
            out.append(False)
        for _ in range(n_true):
            out.append(True)
    return out^

@always_inline
def _py_sorted_str(xs: List[String], rev: Bool) -> List[String]:
    var n = len(xs)
    var out = xs.copy()
    if n <= 1:
        return out^
    var tmp = List[String](capacity=n)
    for k in range(n):
        tmp.append(out[k].copy())
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var take_left = (out[i] >= out[j]) if rev else (out[i] <= out[j])
                if take_left:
                    tmp[k] = out[i].copy()
                    i += 1
                else:
                    tmp[k] = out[j].copy()
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = out[i].copy()
                i += 1
                k += 1
            while j < hi:
                tmp[k] = out[j].copy()
                j += 1
                k += 1
            for m_i in range(lo, hi):
                out[m_i] = tmp[m_i].copy()
            lo += 2 * w
        w *= 2
    return out^

@always_inline
def _py_noop():
    pass

@always_inline
def _py_slice_bounds(
    n: Int,
    has_s: Bool,
    raw_s: Int,
    has_e: Bool,
    raw_e: Int,
    has_st: Bool,
    raw_st: Int,
) raises -> Tuple[Int, Int, Int]:
    var step: Int = raw_st if has_st else 1
    if step == 0:
        raise Error("HOTLOOP_VALUE_ERROR: slice step cannot be zero")
    var start: Int
    if not has_s:
        start = (n - 1) if step < 0 else 0
    else:
        start = raw_s
        if start < 0:
            if start < -n:
                start = -1 if step < 0 else 0
            else:
                start += n
        elif start >= n:
            start = (n - 1) if step < 0 else n
    var stop: Int
    if not has_e:
        stop = -1 if step < 0 else n
    else:
        stop = raw_e
        if stop < 0:
            if stop < -n:
                stop = -1 if step < 0 else 0
            else:
                stop += n
        elif stop >= n:
            stop = (n - 1) if step < 0 else n
    var cnt: Int = 0
    if step < 0:
        if stop < start:
            cnt = Int((Int128(start) - Int128(stop) - Int128(1)) // (-Int128(step)) + Int128(1))
    else:
        if start < stop:
            cnt = Int((Int128(stop) - Int128(start) - Int128(1)) // Int128(step) + Int128(1))
    return (start, step, cnt)

@always_inline
def _py_stable_sort_perm_int(keys: List[Int], rev: Bool) -> List[Int]:
    var n = len(keys)
    var out = List[Int](capacity=n)
    var tmp = List[Int](capacity=n)
    for k in range(n):
        out.append(k)
        tmp.append(k)
    if n <= 1:
        return out^
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var ki = keys[out[i]]
                var kj = keys[out[j]]
                var take_left = (ki >= kj) if rev else (ki <= kj)
                if take_left:
                    tmp[k] = out[i]
                    i += 1
                else:
                    tmp[k] = out[j]
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = out[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = out[j]
                j += 1
                k += 1
            for m_i in range(lo, hi):
                out[m_i] = tmp[m_i]
            lo += 2 * w
        w *= 2
    return out^

@always_inline
def _py_stable_sort_perm_float(keys: List[Float64], rev: Bool) raises -> List[Int]:
    var n = len(keys)
    var out = List[Int](capacity=n)
    var tmp = List[Int](capacity=n)
    for k in range(n):
        var kv = keys[k]
        if kv != kv:
            raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN ordering in sorted() requires Python")
        out.append(k)
        tmp.append(k)
    if n <= 1:
        return out^
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var ki = keys[out[i]]
                var kj = keys[out[j]]
                var take_left = (ki >= kj) if rev else (ki <= kj)
                if take_left:
                    tmp[k] = out[i]
                    i += 1
                else:
                    tmp[k] = out[j]
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = out[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = out[j]
                j += 1
                k += 1
            for m_i in range(lo, hi):
                out[m_i] = tmp[m_i]
            lo += 2 * w
        w *= 2
    return out^

@always_inline
def _py_stable_sort_perm_str(keys: List[String], rev: Bool) -> List[Int]:
    var n = len(keys)
    var out = List[Int](capacity=n)
    var tmp = List[Int](capacity=n)
    for k in range(n):
        out.append(k)
        tmp.append(k)
    if n <= 1:
        return out^
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var ki = keys[out[i]]
                var kj = keys[out[j]]
                var take_left = (ki >= kj) if rev else (ki <= kj)
                if take_left:
                    tmp[k] = out[i]
                    i += 1
                else:
                    tmp[k] = out[j]
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = out[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = out[j]
                j += 1
                k += 1
            for m_i in range(lo, hi):
                out[m_i] = tmp[m_i]
            lo += 2 * w
        w *= 2
    return out^

@always_inline
def _py_sorted_pystr(xs: List[_PyStr], rev: Bool) -> List[String]:
    var ss = List[String](capacity=len(xs))
    for k in range(len(xs)):
        ss.append(xs[k].to_string())
    return _py_sorted_str(ss, rev)

@always_inline
def _sv_le(a: _StrView, b: _StrView) -> Bool:
    var n = a._blen if a._blen < b._blen else b._blen
    for k in range(n):
        var ba = a._ptr[unsafe_offset=k]
        var bb = b._ptr[unsafe_offset=k]
        if ba != bb:
            return ba < bb
    return a._blen <= b._blen

@always_inline
def _sv_ge(a: _StrView, b: _StrView) -> Bool:
    return _sv_le(b, a)

@always_inline
def _py_sorted_strview(xs: _PyListStrView, rev: Bool) raises -> List[String]:
    var n = xs._len
    var res = List[String](capacity=n)
    if n == 0:
        return res^
    var svs = List[_StrView](capacity=n)
    var tmp = List[_StrView](capacity=n)
    for k in range(n):
        var el = xs[k]
        svs.append(el)
        tmp.append(el)
    var w: Int = 1
    while w < n:
        var lo: Int = 0
        while lo < n:
            var mid = min(lo + w, n)
            var hi = min(lo + 2 * w, n)
            var i = lo
            var j = mid
            var k = lo
            while i < mid and j < hi:
                var take_left = _sv_ge(svs[i], svs[j]) if rev else _sv_le(svs[i], svs[j])
                if take_left:
                    tmp[k] = svs[i]
                    i += 1
                else:
                    tmp[k] = svs[j]
                    j += 1
                k += 1
            while i < mid:
                tmp[k] = svs[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = svs[j]
                j += 1
                k += 1
            for m_i in range(lo, hi):
                svs[m_i] = tmp[m_i]
            lo += 2 * w
        w *= 2
    for k in range(n):
        res.append(svs[k].to_string())
    return res^

@always_inline
def _py_sorted_utf8(s: StringSlice, rev: Bool) -> List[String]:
    var ptr = s.unsafe_ptr()
    var blen = s.byte_length()
    var parts = List[String]()
    var i = 0
    while i < blen:
        var cw = _utf8_cp_len_at(ptr, i, blen)
        parts.append(String(unsafe_from_utf8=Span(unsafe_ptr=ptr.unsafe_offset(i), length=cw)))
        i += cw
    _ = s
    return _py_sorted_str(parts, rev)

@always_inline
def _py_list_count_int(xs: List[Int], v: Int) -> Int:
    var cnt: Int = 0
    for k in range(len(xs)):
        if xs[k] == v:
            cnt += 1
    return cnt

@always_inline
def _py_ptr_count_int(xs: UnsafePointer[Int, ImmUntrackedOrigin], n: Int, v: Int) -> Int:
    var cnt: Int = 0
    for k in range(n):
        if xs[unsafe_offset=k] == v:
            cnt += 1
    return cnt

@always_inline
def _py_sptr_count_int(xs: UnsafePointer[Int, ImmUntrackedOrigin], n: Int, stride: Int, v: Int) -> Int:
    var cnt: Int = 0
    for k in range(n):
        if xs[unsafe_offset=k * stride] == v:
            cnt += 1
    return cnt

@always_inline
def _py_list_count_float(xs: List[Float64], v: Float64) raises -> Int:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var cnt: Int = 0
    for k in range(len(xs)):
        if xs[k] == v:
            cnt += 1
    return cnt

@always_inline
def _py_ptr_count_float(xs: UnsafePointer[Float64, ImmUntrackedOrigin], n: Int, v: Float64) raises -> Int:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var cnt: Int = 0
    for k in range(n):
        if xs[unsafe_offset=k] == v:
            cnt += 1
    return cnt

@always_inline
def _py_sptr_count_float(xs: UnsafePointer[Float64, ImmUntrackedOrigin], n: Int, stride: Int, v: Float64) raises -> Int:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var cnt: Int = 0
    for k in range(n):
        if xs[unsafe_offset=k * stride] == v:
            cnt += 1
    return cnt

@always_inline
def _py_list_count_bool(xs: List[Bool], v: Int) -> Int:
    var cnt: Int = 0
    for k in range(len(xs)):
        if (1 if xs[k] else 0) == v:
            cnt += 1
    return cnt

@always_inline
def _py_list_count_str(xs: List[String], v: String) -> Int:
    var cnt: Int = 0
    for k in range(len(xs)):
        if xs[k] == v:
            cnt += 1
    return cnt

@always_inline
def _py_list_count_pystr(xs: List[_PyStr], v: String) -> Int:
    var cnt: Int = 0
    for k in range(len(xs)):
        if _py_pystr_eq(xs[k], v):
            cnt += 1
    return cnt

@always_inline
def _py_list_index_int(xs: List[Int], v: Int, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, len(xs))
    for k in range(b[0], b[1]):
        if xs[k] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_ptr_index_int(xs: UnsafePointer[Int, ImmUntrackedOrigin], n: Int, v: Int, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, n)
    for k in range(b[0], b[1]):
        if xs[unsafe_offset=k] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_sptr_index_int(xs: UnsafePointer[Int, ImmUntrackedOrigin], n: Int, stride: Int, v: Int, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, n)
    for k in range(b[0], b[1]):
        if xs[unsafe_offset=k * stride] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_list_index_float(xs: List[Float64], v: Float64, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, len(xs))
    for k in range(b[0], b[1]):
        if xs[k] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_ptr_index_float(xs: UnsafePointer[Float64, ImmUntrackedOrigin], n: Int, v: Float64, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, n)
    for k in range(b[0], b[1]):
        if xs[unsafe_offset=k] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_sptr_index_float(xs: UnsafePointer[Float64, ImmUntrackedOrigin], n: Int, stride: Int, v: Float64, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    if v != v:
        raise Error("HOTLOOP_PYTHON_SEMANTICS: NaN identity check requires Python")
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, n)
    for k in range(b[0], b[1]):
        if xs[unsafe_offset=k * stride] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_list_index_bool(xs: List[Bool], v: Int, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, len(xs))
    for k in range(b[0], b[1]):
        if (1 if xs[k] else 0) == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_list_index_str(xs: List[String], v: String, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, len(xs))
    for k in range(b[0], b[1]):
        if xs[k] == v:
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_list_index_pystr(xs: List[_PyStr], v: String, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, len(xs))
    for k in range(b[0], b[1]):
        if _py_pystr_eq(xs[k], v):
            return k
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

@always_inline
def _py_list_count_strview(xs: _PyListStrView, v: StringSlice) raises -> Int:
    var vp = v.unsafe_ptr()
    var vl = v.byte_length()
    var cnt: Int = 0
    for k in range(xs._len):
        if _sv_slice_eq(xs[k], vp, vl):
            cnt += 1
    _ = v
    return cnt

@always_inline
def _py_list_index_strview(xs: _PyListStrView, v: StringSlice, has_s: Bool, s_in: Int, has_e: Bool, e_in: Int) raises -> Int:
    var vp = v.unsafe_ptr()
    var vl = v.byte_length()
    var b = _py_adj_bounds(has_s, s_in, has_e, e_in, xs._len)
    for k in range(b[0], b[1]):
        if _sv_slice_eq(xs[k], vp, vl):
            _ = v
            return k
    _ = v
    raise Error("HOTLOOP_VALUE_ERROR: value is not in list")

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
    _capi_incref(_fp)
    _ = _fs^
    return _fp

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
"""
if not _CAN_INLINE_CPY312_INCREF:
    CHECKED_HELPERS_MOJO = CHECKED_HELPERS_MOJO.replace(
        '''@always_inline
def _capi_incref(p: PyObjectPtr):
    if not p:
        return
    var rp = Pointer(to=p).unsafe_bitcast[UnsafePointer[UInt32, MutAnyOrigin]]()[]
    var c = rp[unsafe_offset=0]
    var n = c + 1
    if n != 0:
        rp[unsafe_offset=0] = n''',
        '''@always_inline
def _capi_incref(p: PyObjectPtr):
    external_call["Py_IncRef", NoneType](p)''',
    )

class ASTTranspileError(Exception):
    """Raised when an AST node cannot be deterministically transpiled to Mojo."""
    pass


def _is_proven_empty_str_bb_passthrough(
    func_def: ast.FunctionDef,
    str_arg: str,
    bb_name: Optional[str],
) -> bool:
    if not bb_name or func_def.returns is None:
        return False
    body = func_def.body
    while_idx = -1
    for idx, stmt in enumerate(body):
        if isinstance(stmt, ast.While):
            while_idx = idx
            break
    if while_idx < 0 or while_idx + 2 != len(body):
        return False
    ret_st = body[-1]
    is_join_ret = (
        isinstance(ret_st, ast.Return)
        and isinstance(ret_st.value, ast.Call)
        and isinstance(ret_st.value.func, ast.Attribute)
        and ret_st.value.func.attr == "join"
        and isinstance(ret_st.value.func.value, ast.Constant)
        and ret_st.value.func.value.value == ""
        and len(ret_st.value.args) == 1
        and not ret_st.value.keywords
        and isinstance(ret_st.value.args[0], ast.Name)
        and ret_st.value.args[0].id == bb_name
    )
    is_direct_str_ret = (
        isinstance(ret_st, ast.Return)
        and isinstance(ret_st.value, ast.Name)
        and ret_st.value.id == bb_name
    )
    if not (is_join_ret or is_direct_str_ret):
        return False
    zero_vars: Set[str] = set()
    len_vars: Set[str] = set()
    saw_bb_init = False
    for stmt in body[:while_idx]:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            tname, val = stmt.target.id, stmt.value
        elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            tname, val = stmt.targets[0].id, stmt.value
        else:
            return False
        if tname == bb_name:
            if is_join_ret and isinstance(val, ast.List) and not val.elts:
                saw_bb_init = True
                continue
            if is_direct_str_ret and isinstance(val, ast.Constant) and val.value == "":
                saw_bb_init = True
                continue
            return False
        if isinstance(val, ast.Constant) and type(val.value) is int and val.value == 0:
            zero_vars.add(tname)
        elif (
            isinstance(val, ast.Call)
            and isinstance(val.func, ast.Name)
            and val.func.id == "len"
            and len(val.args) == 1
            and not val.keywords
            and isinstance(val.args[0], ast.Name)
            and val.args[0].id == str_arg
        ):
            len_vars.add(tname)
        else:
            return False
    w_test = body[while_idx].test
    if not (
        isinstance(w_test, ast.Compare)
        and len(w_test.ops) == 1
        and isinstance(w_test.ops[0], ast.Lt)
        and len(w_test.comparators) == 1
        and isinstance(w_test.left, ast.Name)
        and w_test.left.id in zero_vars
    ):
        return False
    if not saw_bb_init:
        return False
    comp = w_test.comparators[0]
    if isinstance(comp, ast.Name) and comp.id in len_vars:
        return True
    if (
        isinstance(comp, ast.Call)
        and isinstance(comp.func, ast.Name)
        and comp.func.id == "len"
        and len(comp.args) == 1
        and not comp.keywords
        and isinstance(comp.args[0], ast.Name)
        and comp.args[0].id == str_arg
    ):
        return True
    return False


def _collect_reassigned_vars(func_def: ast.FunctionDef) -> Set[str]:
    reassigned: Set[str] = set()
    for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    reassigned.add(t.id)
                elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
                    reassigned.add(t.value.id)
        elif isinstance(node, ast.AugAssign):
            if isinstance(node.target, ast.Name):
                reassigned.add(node.target.id)
            elif isinstance(node.target, ast.Subscript) and isinstance(node.target.value, ast.Name):
                reassigned.add(node.target.value.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            reassigned.add(node.target.id)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("append", "clear", "extend", "pop", "reverse", "setdefault", "update") and isinstance(node.func.value, ast.Name):
                reassigned.add(node.func.value.id)
    return reassigned


def _is_ro_seq_iter_consumer(
    iter_expr: ast.AST,
    parent_map: Dict[int, ast.AST],
    arg_name: str,
    *,
    allow_sorted_and_minmax: bool = True,
) -> bool:
    """Return True iff `iter_expr` is only consumed by a read-only iteration primitive."""
    consumer = parent_map.get(id(iter_expr))
    if isinstance(consumer, (ast.For, ast.comprehension)) and consumer.iter is iter_expr:
        return True
    if isinstance(consumer, ast.Call) and isinstance(consumer.func, ast.Name):
        cid = consumer.func.id
        if cid in ("any", "all") and len(consumer.args) == 1 and consumer.args[0] is iter_expr and not consumer.keywords:
            return True
        if cid == "sum" and 1 <= len(consumer.args) <= 2 and consumer.args[0] is iter_expr and not consumer.keywords:
            return True
        if (
            allow_sorted_and_minmax
            and cid == "sorted"
            and len(consumer.args) == 1
            and consumer.args[0] is iter_expr
            and all(
                kw.arg == "reverse"
                or (
                    kw.arg == "key"
                    and (
                        isinstance(kw.value, ast.Name)
                        or (isinstance(kw.value, ast.Constant) and kw.value.value is None)
                        or (
                            isinstance(kw.value, ast.Lambda)
                            and not any(isinstance(sub, ast.Name) and sub.id == arg_name for sub in _opt_analysis.fast_walk(kw.value.body))
                        )
                    )
                )
                for kw in consumer.keywords
            )
        ):
            return True
        if (
            allow_sorted_and_minmax
            and cid in ("min", "max")
            and len(consumer.args) == 1
            and consumer.args[0] is iter_expr
            and all(
                kw.arg == "default"
                or (
                    kw.arg == "key"
                    and (
                        isinstance(kw.value, ast.Name)
                        or (
                            isinstance(kw.value, ast.Lambda)
                            and not any(isinstance(sub, ast.Name) and sub.id == arg_name for sub in _opt_analysis.fast_walk(kw.value.body))
                        )
                    )
                )
                for kw in consumer.keywords
            )
        ):
            return True
        if cid == "reversed" and len(consumer.args) == 1 and consumer.args[0] is iter_expr and not consumer.keywords:
            return _is_ro_seq_iter_consumer(consumer, parent_map, arg_name, allow_sorted_and_minmax=allow_sorted_and_minmax)
        if (
            cid == "enumerate"
            and consumer.args
            and consumer.args[0] is iter_expr
            and all(kw.arg == "start" for kw in consumer.keywords)
        ):
            return _is_ro_seq_iter_consumer(consumer, parent_map, arg_name, allow_sorted_and_minmax=allow_sorted_and_minmax)
        if (
            cid == "zip"
            and all(
                kw.arg == "strict" and isinstance(kw.value, ast.Constant) and type(kw.value.value) is bool
                for kw in consumer.keywords
            )
            and any(a is iter_expr for a in consumer.args)
        ):
            return _is_ro_seq_iter_consumer(consumer, parent_map, arg_name, allow_sorted_and_minmax=allow_sorted_and_minmax)
        if (
            allow_sorted_and_minmax
            and cid == "dict"
            and not consumer.keywords
            and len(consumer.args) == 1
            and consumer.args[0] is iter_expr
            and isinstance(iter_expr, ast.Call)
            and isinstance(iter_expr.func, ast.Name)
            and iter_expr.func.id == "zip"
        ):
            return True
    return False


def _is_ptr_safe_arg(func_def: ast.FunctionDef, arg_name: str) -> bool:
    """Returns True iff every occurrence of arg_name in func_def.body is read-only len/sub/in/iter."""
    parent_map: Dict[int, ast.AST] = {}
    for parent in _opt_analysis.fast_walk(func_def):
        for child in ast.iter_child_nodes(parent):
            parent_map[id(child)] = parent

    body_nodes = ast.Module(body=func_def.body, type_ignores=[])
    for node in _opt_analysis.fast_walk(body_nodes):
        if isinstance(node, ast.Name) and node.id == arg_name:
            parent = parent_map.get(id(node))
            if (
                isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Name)
                and parent.func.id == "len"
                and len(parent.args) == 1
                and not parent.keywords
                and parent.args[0] is node
            ):
                continue
            if (
                isinstance(parent, ast.Subscript)
                and parent.value is node
                and isinstance(parent.ctx, ast.Load)
            ):
                continue
            if (
                isinstance(parent, ast.Compare)
                and parent.left is not node
                and len(parent.ops) == len(parent.comparators)
                and all(comp is not node or isinstance(op, (ast.In, ast.NotIn)) for op, comp in zip(parent.ops, parent.comparators))
            ):
                continue
            if _is_ro_seq_iter_consumer(node, parent_map, arg_name, allow_sorted_and_minmax=False):
                continue
            return False
    return True


def _collect_ptr_scalar_targets(func_def: ast.FunctionDef, exclude: Set[str]) -> Set[str]:
    """Collect local scalar variable names assigned inside func_def.body."""
    targets: Set[str] = set()
    body = ast.Module(body=func_def.body, type_ignores=[])
    for node in _opt_analysis.fast_walk(body):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for name in _return_origin._targets(node):
                if name not in exclude:
                    targets.add(name)
        elif isinstance(node, ast.For):
            for name in _return_origin._extract_target_names(node.target):
                if name not in exclude:
                    targets.add(name)
        elif isinstance(node, ast.comprehension):
            for name in _return_origin._extract_target_names(node.target):
                if name not in exclude:
                    targets.add(name)
    return targets


def _np_ptr_has_unsafe_ops(
    func_def: ast.FunctionDef,
    safe_coll_names: Set[str],
    known_funcs: Set[str],
    plan: Optional["_return_origin.ReturnOrigin"],
) -> bool:
    """Return True if any collection-derived value hits an operator where NumPy scalars diverge."""
    tainted: Set[str] = set()

    def _seed_iter_taint(tgt: ast.AST, it: ast.AST) -> None:
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Name):
            if it.func.id == "reversed" and len(it.args) == 1:
                _seed_iter_taint(tgt, it.args[0])
                return
            if it.func.id == "enumerate" and it.args:
                if isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == 2:
                    _seed_iter_taint(tgt.elts[1], it.args[0])
                elif isinstance(tgt, ast.Name):
                    pass
                return
            if it.func.id == "zip" and isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == len(it.args):
                for sub_t, sub_it in zip(tgt.elts, it.args):
                    _seed_iter_taint(sub_t, sub_it)
                return
        if isinstance(it, ast.Name) and it.id in safe_coll_names:
            for nm in _return_origin._extract_target_names(tgt):
                tainted.add(nm)

    body_root = ast.Module(body=func_def.body, type_ignores=[])
    for node in _opt_analysis.fast_walk(body_root):
        if isinstance(node, (ast.For, ast.comprehension)):
            _seed_iter_taint(node.target, node.iter)

    def expr_tainted(node: Optional[ast.AST]) -> bool:
        if node is None:
            return False
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            return node.value.id in safe_coll_names
        if isinstance(node, ast.Name):
            return node.id in tainted
        if isinstance(node, ast.Constant):
            return False
        if isinstance(node, ast.UnaryOp):
            return False if isinstance(node.op, ast.Not) else expr_tainted(node.operand)
        if isinstance(node, ast.BinOp):
            return expr_tainted(node.left) or expr_tainted(node.right)
        if isinstance(node, ast.IfExp):
            return expr_tainted(node.body) or expr_tainted(node.orelse)
        if isinstance(node, ast.Compare):
            return expr_tainted(node.left) or any(expr_tainted(c) for c in node.comparators)
        if isinstance(node, ast.BoolOp):
            return any(expr_tainted(v) for v in node.values)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("abs", "min", "max"):
                return any(expr_tainted(a) for a in node.args)
            return False
        return False

    stmts = [n for n in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))
             if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign))]
    changed = True
    while changed:
        changed = False
        for stmt in stmts:
            if expr_tainted(stmt.value):
                for name in _return_origin._targets(stmt):
                    if name not in tainted:
                        tainted.add(name)
                        changed = True

    unsafe_binops = (ast.FloorDiv, ast.Mod, ast.Pow, ast.LShift, ast.RShift, ast.BitAnd, ast.BitOr, ast.BitXor)
    for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
        if isinstance(node, ast.BinOp):
            t_any = expr_tainted(node.left) or expr_tainted(node.right)
            if t_any and isinstance(node.op, unsafe_binops):
                return True
            if t_any and isinstance(node.op, ast.Div) and plan is not None:
                lt = plan.expression_type(node.left)
                rt = plan.expression_type(node.right)
                if lt == "int" and rt == "int":
                    return True
        elif isinstance(node, ast.AugAssign):
            t_lhs = isinstance(node.target, ast.Name) and node.target.id in tainted
            t_any = t_lhs or expr_tainted(node.value)
            if t_any and isinstance(node.op, unsafe_binops):
                return True
            if t_any and isinstance(node.op, ast.Div) and plan is not None:
                lt = plan.expression_type(node.target)
                rt = plan.expression_type(node.value)
                if lt == "int" and rt == "int":
                    return True
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            if expr_tainted(node.operand):
                return True
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("min", "max"):
                if len(node.args) >= 2 and not node.keywords and any(expr_tainted(a) for a in node.args):
                    if plan is None:
                        return True
                    t0 = plan.expression_type(node.args[0])
                    if t0 not in ("int", "float", "bool") or any(plan.expression_type(a) != t0 for a in node.args[1:]):
                        return True
                elif any(expr_tainted(a) for a in node.args):
                    return True
            if node.func.id in known_funcs and any(expr_tainted(a) for a in node.args):
                return True
    return False


def _borrowed_list_is_read_only(func_def: ast.FunctionDef, arg_name: str) -> bool:
    """Only admit uses that cannot mutate, retain, alias or return the input list."""
    parent_map: Dict[int, ast.AST] = {}
    for parent in _opt_analysis.fast_walk(func_def):
        for child in ast.iter_child_nodes(parent):
            parent_map[id(child)] = parent

    def _is_ro_iter_consumer(iter_expr: ast.AST) -> bool:
        return _is_ro_seq_iter_consumer(iter_expr, parent_map, arg_name, allow_sorted_and_minmax=True)

    body_nodes = ast.Module(body=func_def.body, type_ignores=[])
    for node in _opt_analysis.fast_walk(body_nodes):
        if isinstance(node, ast.Name) and node.id == arg_name:
            parent = parent_map.get(id(node))
            if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
                continue
            if isinstance(parent, (ast.If, ast.While)) and parent.test is node:
                continue
            if isinstance(parent, (ast.For, ast.comprehension)) and parent.iter is node:
                continue
            if (
                isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Name)
                and len(parent.args) >= 1
            ):
                if parent.args[0] is node:
                    if parent.func.id == "len" and len(parent.args) == 1 and not parent.keywords:
                        continue
                    if parent.func.id in ("any", "all") and len(parent.args) == 1 and not parent.keywords:
                        continue
                    if parent.func.id == "sum" and len(parent.args) <= 2 and not parent.keywords:
                        continue
                    if (
                        parent.func.id == "sorted"
                        and len(parent.args) == 1
                        and all(
                            kw.arg == "reverse"
                            or (
                                kw.arg == "key"
                                and (
                                    isinstance(kw.value, ast.Name)
                                    or (isinstance(kw.value, ast.Constant) and kw.value.value is None)
                                    or (
                                        isinstance(kw.value, ast.Lambda)
                                        and not any(isinstance(sub, ast.Name) and sub.id == arg_name for sub in _opt_analysis.fast_walk(kw.value.body))
                                    )
                                )
                            )
                            for kw in parent.keywords
                        )
                    ):
                        continue
                    if parent.func.id == "set" and len(parent.args) == 1 and not parent.keywords:
                        continue
                    if (
                        parent.func.id in ("min", "max")
                        and len(parent.args) == 1
                        and (
                            not parent.keywords
                            or all(
                                kw.arg == "default"
                                or (
                                    kw.arg == "key"
                                    and (
                                        isinstance(kw.value, ast.Name)
                                        or (
                                            isinstance(kw.value, ast.Lambda)
                                            and not any(isinstance(sub, ast.Name) and sub.id == arg_name for sub in _opt_analysis.fast_walk(kw.value.body))
                                        )
                                    )
                                )
                                for kw in parent.keywords
                            )
                        )
                    ):
                        continue
                    if parent.func.id in ("enumerate", "reversed") and _is_ro_iter_consumer(parent):
                        continue
                if parent.func.id == "zip" and any(a is node for a in parent.args) and _is_ro_iter_consumer(parent):
                    continue
            if (
                isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Attribute)
                and parent.func.attr
                in (
                    "union",
                    "intersection",
                    "difference",
                    "symmetric_difference",
                    "issubset",
                    "issuperset",
                    "isdisjoint",
                    "update",
                )
                and not parent.keywords
                and any(a is node for a in parent.args)
            ):
                continue
            if (
                isinstance(parent, ast.Attribute)
                and parent.value is node
                and parent.attr in ("count", "index")
                and isinstance(parent_map.get(id(parent)), ast.Call)
                and parent_map[id(parent)].func is parent  # type: ignore[union-attr]
                and not parent_map[id(parent)].keywords  # type: ignore[union-attr]
            ):
                continue
            if (
                isinstance(parent, ast.Subscript)
                and parent.value is node
                and isinstance(parent.ctx, ast.Load)
            ):
                continue
            if (
                isinstance(parent, ast.Compare)
                and parent.left is not node
                and len(parent.ops) == len(parent.comparators)
                and all(comp is not node or isinstance(op, (ast.In, ast.NotIn)) for op, comp in zip(parent.ops, parent.comparators))
            ):
                continue
            if (
                isinstance(parent, ast.Assign)
                and len(parent.targets) == 1
                and isinstance(parent.targets[0], (ast.Tuple, ast.List))
                and parent.value is node
            ):
                continue
            return False
    return True


def _infer_list_mojo_type(elts: List[ast.expr]) -> Optional[str]:
    if not elts:
        return None
    has_float = False
    all_num = True
    all_bool = True
    all_str = True
    for e in elts:
        if isinstance(e, ast.Constant):
            if isinstance(e.value, bool):
                all_num = False
                all_str = False
            elif isinstance(e.value, int):
                all_bool = False
                all_str = False
            elif isinstance(e.value, float):
                has_float = True
                all_bool = False
                all_str = False
            elif isinstance(e.value, str):
                all_num = False
                all_bool = False
            else:
                return None
        elif isinstance(e, (ast.BinOp, ast.UnaryOp)):
            all_bool = False
            all_str = False
            if any(isinstance(c, ast.Constant) and isinstance(c.value, float) for c in _opt_analysis.fast_walk(e)):
                has_float = True
            if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Div):
                has_float = True
        else:
            return None
    if all_bool:
        return "List[Bool]"
    if all_str:
        return "List[String]"
    if all_num:
        return "List[Float64]" if has_float else "List[Int]"
    return None


def _collect_codepoint_vars(func_def: ast.FunctionDef, pystr_vars: Set[str]) -> Set[str]:
    """Identify local single-char `str` variables (from `_PyStr[i]`) safe to represent as `Codepoint`."""
    if not pystr_vars:
        return set()

    param_names = {a.arg for a in func_def.args.args}
    parent_map: Dict[int, ast.AST] = {}
    body_mod = ast.Module(body=func_def.body, type_ignores=[])
    for parent in _opt_analysis.fast_walk(body_mod):
        for child in ast.iter_child_nodes(parent):
            parent_map[id(child)] = parent

    def _is_pystr_single_sub(n: Optional[ast.expr]) -> bool:
        return (
            isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Name)
            and n.value.id in pystr_vars
            and not isinstance(n.slice, ast.Slice)
        )

    candidates: Set[str] = set()
    disqualified: Set[str] = set(param_names)

    for node in _opt_analysis.fast_walk(body_mod):
        if isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                v = node.target.id
                ann_is_str = isinstance(node.annotation, ast.Name) and node.annotation.id == "str"
                if ann_is_str and _is_pystr_single_sub(node.value):
                    candidates.add(v)
                else:
                    disqualified.add(v)
        elif isinstance(node, ast.Assign):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                v = node.targets[0].id
                if _is_pystr_single_sub(node.value):
                    candidates.add(v)
                else:
                    disqualified.add(v)
            else:
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        disqualified.add(t.id)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            disqualified.add(node.target.id)
        elif isinstance(node, ast.For) and isinstance(node.target, ast.Name):
            disqualified.add(node.target.id)

    candidates -= disqualified
    if not candidates:
        return set()

    def _is_single_char_const(n: ast.expr) -> bool:
        return isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) == 1

    changed = True
    while changed and candidates:
        changed = False
        for node in _opt_analysis.fast_walk(body_mod):
            if isinstance(node, ast.Name) and node.id in candidates and isinstance(node.ctx, ast.Load):
                parent = parent_map.get(id(node))
                ok = False
                if isinstance(parent, ast.Compare):
                    items = [parent.left] + list(parent.comparators)
                    if all(
                        _is_pystr_single_sub(x)
                        or _is_single_char_const(x)
                        or (isinstance(x, ast.Name) and x.id in candidates)
                        for x in items
                    ):
                        ok = True
                elif (
                    isinstance(parent, ast.AugAssign)
                    and isinstance(parent.op, ast.Add)
                    and parent.value is node
                    and isinstance(parent.target, ast.Name)
                    and parent.target.id not in candidates
                ):
                    ok = True
                elif (
                    isinstance(parent, ast.Call)
                    and isinstance(parent.func, ast.Name)
                    and parent.func.id in ("ord", "int")
                    and len(parent.args) == 1
                    and parent.args[0] is node
                ):
                    ok = True
                if not ok:
                    candidates.remove(node.id)
                    changed = True
                    break

    return candidates


def _eval_constant_expr(node: ast.expr) -> Optional[object]:
    """
    Evaluates constant math and literals at transpile time.
    Returns Python scalar value or None if not statically evaluable.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, bool)):
            return node.value
        return None
    elif isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id == "math":
            if node.attr == "pi":
                return 3.141592653589793
            elif node.attr == "e":
                return 2.718281828459045
            elif node.attr == "tau":
                return 6.283185307179586
            elif node.attr == "inf":
                return float("inf")
            elif node.attr == "nan":
                return float("nan")
        return None
    elif isinstance(node, ast.UnaryOp):
        val = _eval_constant_expr(node.operand)
        if val is not None and isinstance(val, (int, float, bool)):
            if isinstance(node.op, ast.USub):
                return -val
            elif isinstance(node.op, ast.UAdd):
                return +val
            elif isinstance(node.op, ast.Not):
                return not val
            elif isinstance(node.op, ast.Invert) and isinstance(val, int):
                return ~val
        return None
    elif isinstance(node, ast.BinOp):
        left = _eval_constant_expr(node.left)
        right = _eval_constant_expr(node.right)
        if left is not None and right is not None and isinstance(left, (int, float, bool)) and isinstance(right, (int, float, bool)):
            try:
                if isinstance(node.op, ast.Add):
                    return left + right
                elif isinstance(node.op, ast.Sub):
                    return left - right
                elif isinstance(node.op, ast.Mult):
                    return left * right
                elif isinstance(node.op, ast.Div):
                    return left / right if right != 0 else None
                elif isinstance(node.op, ast.FloorDiv):
                    return left // right if right != 0 else None
                elif isinstance(node.op, ast.Mod):
                    return left % right if right != 0 else None
                elif isinstance(node.op, ast.Pow):
                    if -100 < right < 100:
                        return left ** right
            except (ArithmeticError, ValueError):
                return None
        return None
    elif isinstance(node, ast.Call):
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "math"
        ):
            fn_name = node.func.attr
            c_args = [_eval_constant_expr(a) for a in node.args]
            if all(a is not None and isinstance(a, (int, float)) for a in c_args):
                try:
                    import math as _py_math
                    fn = getattr(_py_math, fn_name, None)
                    if fn and callable(fn):
                        return fn(*c_args)
                except Exception:
                    return None
    return None


class MojoASTTranspiler:
    def __init__(
        self,
        mod_name: str,
        known_funcs: Optional[Set[str]] = None,
        return_origins=None,
        meta_idx: int = 0,
        func_pystr_params: Optional[Dict[str, Set[int]]] = None,
        func_pystr_list_params: Optional[Dict[str, Set[int]]] = None,
        func_strview_params: Optional[Dict[str, Set[int]]] = None,
        func_strview_list_params: Optional[Dict[str, Set[int]]] = None,
        bytespan_helpers: Optional[Dict[str, Tuple[str, int]]] = None,
        byte_stream_plans: Optional[Dict[str, Dict[str, Any]]] = None,
        func_map: Optional[Dict[str, ast.FunctionDef]] = None,
        called_funcs: Optional[Set[str]] = None,
        helper_list_bounds: Optional[Dict[str, Dict[str, Tuple[int, int]]]] = None,
        restricted_funcs: Optional[Set[str]] = None,
        helper_names: Optional[Set[str]] = None,
    ):
        self.mod_name = mod_name
        self.restricted_funcs: Set[str] = restricted_funcs or set()
        self.helper_names: Set[str] = helper_names or set()
        self._in_restricted_fn: bool = False
        self.return_origins = return_origins or {}
        self.meta_idx = meta_idx
        self.func_pystr_params: Dict[str, Set[int]] = func_pystr_params or {}
        self.param_strview_vars: Set[str] = set()
        self.param_strview_list_vars: Set[str] = set()
        self.safe_local_strview_vars: Set[str] = set()
        self.hoisted_strview_lists: Dict[int, List[str]] = {}
        self.strview_split_lists: Set[str] = set()
        self.case_strview_vars: Dict[str, bool] = {}
        self.unused_dead_vars: Set[str] = set()
        self.func_pystr_list_params: Dict[str, Set[int]] = func_pystr_list_params or {}
        self.func_strview_params: Dict[str, Set[int]] = func_strview_params or {}
        self.func_strview_list_params: Dict[str, Set[int]] = func_strview_list_params or {}
        self.bytespan_helpers: Dict[str, Tuple[str, int]] = bytespan_helpers or {}
        self.byte_stream_plans: Dict[str, Dict[str, Any]] = byte_stream_plans or {}
        self.func_map: Dict[str, ast.FunctionDef] = func_map or {}
        self.called_funcs: Set[str] = called_funcs or set()
        self.helper_list_bounds: Dict[str, Dict[str, Tuple[int, int]]] = helper_list_bounds or {}
        self.nonraising_ptr_funcs: Set[str] = set()
        self.origin_plan = None
        self.ptr_buffer_safe_mode = False
        self.used_native_names = {"_native_" + name for name in (known_funcs or ())}
        self.known_funcs: Set[str] = known_funcs or set()
        self.tagged_names = {}
        for name in sorted(self.known_funcs):
            tagged = "_native_return_origin_" + name
            while tagged in self.used_native_names:
                tagged += "_"
            self.used_native_names.add(tagged)
            self.tagged_names[name] = tagged
        self.indent_level = 0
        self.scopes: List[Set[str]] = [set()]
        self.var_types: Dict[str, str] = {}
        self.has_math = False
        self.ret_mojo_type: str = "Int"
        self.ret_elem_type: Optional[str] = None
        self.codepoint_vars: Set[str] = set()
        self.pystr_local_vars: Set[str] = set()
        self.pystr_list_arg_names: Set[str] = set()
        self.active_ptr_lens: Dict[str, str] = {}
        self.active_ptr_strides: Dict[str, str] = {}
        self.ptr_np_tracking: bool = False
        self.ptr_np_prefix: str = ""
        self.ptr_np_vars: Set[str] = set()
        self.ptr_np_call_exprs: Dict[int, str] = {}
        self.static_tuple_lists: Dict[str, Tuple[str, int, ast.List]] = {}
        self.static_tuple_lens: Dict[str, int] = {}
        self.ptr_single_arg_funcs: Dict[str, str] = {}
        self.stack_reused_lists: Dict[str, str] = {}
        self.fixed_stack_lists: Dict[str, Tuple[str, ast.expr, ast.expr]] = {}
        self.ro_u8_tables: Dict[Tuple[int, Tuple[int, ...]], str] = {}
        self.ro_u8_table_order: List[Tuple[str, int, Tuple[int, ...]]] = []
        self.compact_u8_static_tuples: Dict[str, str] = {}
        self.guarded_ascii_digits: Set[str] = set()
        self.param_names: Set[str] = set()
        self.pure_int_vars: Set[str] = set()
        self.int_intervals: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
        self.ro_seqs: Set[str] = set()
        self.seq_len_vars: Dict[str, Set[str]] = {}
        self.fixed_seq_lens: Dict[str, int] = {}
        self.seq_min_lens: Dict[str, int] = {}
        self.eq_len_groups: Dict[str, Set[str]] = {}
        self.plus_len_seqs: Dict[str, Tuple[str, int]] = {}
        self.always_nonneg: Set[str] = set()
        self.bound_facts: Dict[str, List[Tuple[str, int, int]]] = {}
        self.var_min_val: Dict[str, int] = {}
        self.cse_ord_map: Dict[Tuple[str, str], str] = {}
        self.slice_list_ret_var: Optional[str] = None
        self.fc_funcs: Dict[str, str] = {}
        self.writable_strided_funcs: Set[str] = set()
        self._cur_func_def: Optional[ast.FunctionDef] = None
        self._cur_func_parents: Dict[int, ast.AST] = {}
        self.unicode_ptr_vars: Set[str] = set()
        self.unicode_ord_vars: Set[str] = set()
        self.byte_builder_var: Optional[str] = None
        self.byte_stream_plan: Optional[Dict[str, Any]] = None
        self.byte_stream_vars: Set[str] = set()
        self.byte_ord_vars: Set[str] = set()
        self.byte_span_vars: Set[str] = set()
        self.reusable_loop_lists_map: Dict[int, List[Tuple[str, str]]] = {}
        self.reused_list_vars: Set[str] = set()
        self.direct_pyobj_builder: bool = False
        self.direct_pystr_ret: bool = False
        self.direct_ascii_fn_param: bool = False
        self._want_direct_pystr: bool = False
        self._direct_pystr_tmps: Set[str] = set()
        self.licm_expr_map: Dict[str, str] = {}
        self._ptr_uses_vmath: bool = False
        self._sptr_uses_vmath: bool = False
        self._ptr_may_return_np: bool = False
        self._ptr_ret_np_exprs: List[str] = []
        self.dp_plan: Optional[Dict[str, Any]] = None
        self.dp_stack_mode: bool = False
        self.dp_stack_size: int = 128
        self.dp_ascii_ptrs: Dict[str, str] = {}
        self.dp_swap_loops: Dict[int, Tuple[str, str]] = {}
        self.dp_bound_code: str = ""
        self.dp_ptr_pool: Optional[str] = None
        self.dp_ptr_base: Optional[str] = None
        self.dp_ptr_slots: Dict[str, int] = {}
        self.pystr_unmutated_locals: Set[str] = set()
        self._last_simd_emitted: bool = False
        self._proven_safe_int_depth: int = 0
        self.safe_elem_for_ids: Set[int] = set()
        self.bounded_safe_binops: Set[Tuple[int, int]] = set()
        self.bounded_nonneg_slices: Set[Tuple[int, int]] = set()
        self.bounded_exact_slices: Set[Tuple[int, int]] = set()
        self.bounded_inbounds_slices: Set[Tuple[str, int, int]] = set()
        self.pinned_unicode_kinds: Dict[str, int] = {}
        self._tmp_counter: int = 0
        self._pre_stmt_lines: List[str] = []
        self._no_pre_stmt_depth: int = 0
        self._in_slow_clone: bool = False
        self._comp_var_map: Dict[str, str] = {}
        self._owned_tmps: Set[str] = set()
        self._loop_broke_vars: List[Optional[str]] = []
        self.known_func_ret_types: Dict[str, str] = {}

    def _slice_list_meta(self, var_name: str):
        srcs = sorted(self.unicode_ptr_vars)
        multi = len(srcs) > 1
        stack_pairs = 256
        stride = 3 if multi else 2
        return (
            srcs,
            multi,
            stack_pairs,
            stride,
            stack_pairs * stride,
            f"_sl_st_{var_name}",
            f"_sl_hp_{var_name}",
            f"_sl_cnt_{var_name}",
        )

    def _emit_slice_list_init(self, var_name: str, is_declared: bool) -> str:
        srcs, _, _, _, stack_cap, st_v, hp_v, cnt_v = self._slice_list_meta(var_name)
        ind = self.indent()
        if not srcs:
            if not is_declared:
                self.scopes[-1].add(var_name)
                self.var_types[var_name] = "_PyListObj"
                return (
                    f'{ind}var {var_name} = PythonObject(from_owned=external_call["PyList_New", PyObjectPtr](0))\n'
                    f'{ind}if not {var_name}._obj_ptr:\n'
                    f'{ind}    external_call["PyErr_Clear", NoneType]()\n'
                    f'{ind}    raise Error("MemoryError")'
                )
            return (
                f'{ind}{var_name} = PythonObject(from_owned=external_call["PyList_New", PyObjectPtr](0))\n'
                f'{ind}if not {var_name}._obj_ptr:\n'
                f'{ind}    external_call["PyErr_Clear", NoneType]()\n'
                f'{ind}    raise Error("MemoryError")'
            )
        self.var_types[var_name] = "_SliceListAcc"
        if not is_declared:
            self.scopes[-1].add(var_name)
            return (
                f"{ind}var {st_v} = stack_allocation[{stack_cap}, Int]()\n"
                f"{ind}var {hp_v} = List[Int]()\n"
                f"{ind}var {cnt_v}: Int = 0"
            )
        return (
            f"{ind}{cnt_v} = 0\n"
            f"{ind}{hp_v}.clear()"
        )

    def _emit_slice_list_return(self, var_name: str) -> str:
        srcs, multi, stack_pairs, _, _, st_v, hp_v, cnt_v = self._slice_list_meta(var_name)
        ind = self.indent()
        if not srcs:
            tptr = self._next_tmp("_slretp")
            return (
                f"{ind}var {tptr} = {var_name}._obj_ptr\n"
                f'{ind}_capi_incref({tptr})\n'
                f"{ind}_ = {var_name}^\n"
                f"{ind}return {tptr}"
            )
        tout = self._next_tmp("_slout")
        tsrc = self._next_tmp("_slsrcs")
        lines = [
            f"{ind}var {tout}: PyObjectPtr",
            f"{ind}if {cnt_v} == 0:",
            f"{ind}    {tout} = _capi_empty_list_ptr()",
        ]
        if not multi:
            src0 = srcs[0]
            lines.extend([
                f"{ind}elif {cnt_v} <= {stack_pairs}:",
                f"{ind}    {tout} = _capi_materialize_slice_list_1({src0}, {cnt_v}, {st_v}, _hl_mat)",
                f"{ind}else:",
                f"{ind}    {tout} = _capi_materialize_slice_list_1({src0}, {cnt_v}, {hp_v}.unsafe_ptr(), _hl_mat)",
                f"{ind}    _ = {hp_v}",
            ])
        else:
            lit_srcs = ", ".join(srcs)
            lines.extend([
                f"{ind}else:",
                f"{ind}    var {tsrc} = StaticTuple[PyObjectPtr, {len(srcs)}]({lit_srcs})",
                f"{ind}    if {cnt_v} <= {stack_pairs}:",
                f"{ind}        {tout} = _capi_materialize_slice_list_n({tsrc}, {cnt_v}, {st_v}, _hl_mat)",
                f"{ind}    else:",
                f"{ind}        {tout} = _capi_materialize_slice_list_n({tsrc}, {cnt_v}, {hp_v}.unsafe_ptr(), _hl_mat)",
                f"{ind}        _ = {hp_v}",
                f"{ind}    _ = {tsrc}",
            ])
        lines.append(f"{ind}return {tout}")
        return "\n".join(lines)

    @staticmethod
    def _is_direct_bytebuf_expr(expr: Optional[ast.AST]) -> bool:
        """Return True if expr can build its output straight into a _ByteBuf (multi-part f-string or literal str.join)."""
        if expr is None:
            return False
        if isinstance(expr, ast.JoinedStr):
            nonempty = sum(
                1 for p in expr.values
                if isinstance(p, ast.FormattedValue) or (isinstance(p, ast.Constant) and isinstance(p.value, str) and p.value != "")
            )
            return nonempty >= 2
        return (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Attribute)
            and expr.func.attr == "join"
            and not expr.keywords
            and len(expr.args) == 1
            and isinstance(expr.args[0], (ast.List, ast.Tuple))
            and len(expr.args[0].elts) >= 2
        )

    def _is_ascii_only_bytebuf_fn(self, func_def: ast.FunctionDef) -> bool:
        """Return True when every output byte produced from compact-ASCII input is proven ASCII."""
        _SAFE_CALLS = {"len", "ord", "int", "float", "bool", "min", "max", "abs", "range"}
        for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
            if isinstance(node, ast.JoinedStr):
                return False
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if not node.value.isascii():
                    return False
            if isinstance(node, ast.Constant) and isinstance(node.value, bytes):
                if any(b >= 128 for b in node.value):
                    return False
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name):
                    if fn.id in _SAFE_CALLS:
                        continue
                    hf = self.func_map.get(fn.id)
                    if hf is not None and hf.returns is not None:
                        try:
                            _, hm, he = parse_type_annotation(hf.returns)
                            if he is None and hm in ("Bool", "Int", "Float64"):
                                continue
                        except ASTTranspileError:
                            pass
                    return False
                elif isinstance(fn, ast.Attribute):
                    if fn.attr in (
                        "append", "clear", "startswith", "endswith",
                        "isdigit", "isalpha", "isalnum", "isspace",
                        "isascii", "find",
                    ):
                        continue
                    return False
                else:
                    return False
        return True

    @classmethod
    def _has_direct_bytebuf_return(cls, func_def: ast.FunctionDef) -> bool:
        """Return True if a -> str function returns a _ByteBuf, multi-part f-string, or literal str.join."""
        if _opt_analysis.analyze_byte_builder_var(func_def, parse_type_annotation) is not None:
            return True
        for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
            if isinstance(node, ast.Return) and cls._is_direct_bytebuf_expr(node.value):
                return True
        return False

    def _finish_bytebuf_value(self, buf_v: str, ind: str, want_ptr: bool, pfx: str) -> str:
        """Materialize a _ByteBuf directly into a PyObjectPtr (when returning) or a Mojo String."""
        if want_ptr:
            fp_v = self._next_tmp(f"{pfx}_ptr")
            _af = "_hl_ascii_fn" if self.direct_ascii_fn_param else ""
            self._pre_stmt_lines.append(f"{ind}var {fp_v}: PyObjectPtr = {buf_v}.to_pyobject_ptr({_af})")
            self._direct_pystr_tmps.add(fp_v)
            return fp_v
        fs_v = self._next_tmp(pfx)
        self._pre_stmt_lines.append(f"{ind}var {fs_v}: String = {buf_v}.to_string()")
        self.var_types[fs_v] = "String"
        self._owned_tmps.add(fs_v)
        return fs_v

    def _format_direct_pystr_expr(self, value_node: Optional[ast.AST], val: str) -> str:
        """Convert a return string expression into an owned PyObjectPtr without extra String copies."""
        if val in self._direct_pystr_tmps:
            return val
        if isinstance(value_node, ast.Name) and self.var_types.get(value_node.id) == "_ByteBuf":
            _af = "_hl_ascii_fn" if self.direct_ascii_fn_param else ""
            return f"{val}.to_pyobject_ptr({_af})"
        vtype = self.var_types.get(val)
        if vtype is None and isinstance(value_node, ast.Name):
            vtype = self.var_types.get(value_node.id)
        if vtype in ("_PyStr", "_StrView", "_ByteSpan"):
            return f"_capi_box_str_ptr({val}.to_string())"
        if vtype == "Codepoint":
            return f"_capi_box_str_ptr(String({val}))"
        return f"_capi_box_str_ptr({val})"

    def _emit_static_tuple_decl(self, var_name: str, is_declared: bool) -> str:
        st_elem, st_len, st_node = self.static_tuple_lists[var_name]
        if not is_declared and st_elem == "Int":
            rng = _opt_analysis.static_tuple_int_range(st_node)
            if rng is not None and 0 <= rng[0] and rng[1] <= 255:
                vals = tuple(_opt_analysis._is_exact_int_const(e) for e in st_node.elts)  # type: ignore[misc]
                if all(v is not None for v in vals):
                    cvals = tuple(int(v) for v in vals)  # type: ignore[arg-type]
                    key = (st_len, cvals)
                    sym = self.ro_u8_tables.get(key)
                    if sym is None:
                        sym = f"_ST_U8_{len(self.ro_u8_table_order)}"
                        self.ro_u8_tables[key] = sym
                        self.ro_u8_table_order.append((sym, st_len, cvals))
                    self.compact_u8_static_tuples[var_name] = sym
                    self.scopes[-1].add(var_name)
                    self.var_types[var_name] = f"StaticTuple[UInt8, {st_len}]"
                    return f"{self.indent()}pass"
        st_type = f"StaticTuple[{st_elem}, {st_len}]"
        self.var_types[var_name] = st_type
        elts = [self.visit_expr(e) for e in st_node.elts]
        if not is_declared:
            self.scopes[-1].add(var_name)
            return f"{self.indent()}var {var_name} = {st_type}({', '.join(elts)})"
        return f"{self.indent()}{var_name} = {st_type}({', '.join(elts)})"

    def _emit_fixed_stack_list_decl(self, var_name: str, is_declared: bool) -> str:
        et, elt_n, cnt_n = self.fixed_stack_lists[var_name]
        cnt_mt = self._infer_expr_mojo_type(cnt_n)
        if cnt_mt not in ("Int", "Bool"):
            raise ASTTranspileError("list repeat count must be an integer")
        cnt_c = self.visit_expr(cnt_n)
        if cnt_mt == "Bool":
            cnt_c = f"(1 if {cnt_c} else 0)"
        fill_c = self.visit_expr(elt_n)
        vt = self._infer_expr_mojo_type(elt_n)
        if et == "Float64" and vt == "Int":
            fill_c = f"Float64({fill_c})"
        if not is_declared:
            self.scopes[-1].add(var_name)
        self.var_types[var_name] = f"List[{et}]"
        ind = self.indent()
        return (
            f"{ind}var _fl_len_{var_name}: Int = {cnt_c}\n"
            f"{ind}if _fl_len_{var_name} < 0:\n"
            f"{ind}    _fl_len_{var_name} = 0\n"
            f"{ind}var _fl_fill_{var_name}: {et} = {fill_c}\n"
            f"{ind}var _fl_st_{var_name} = stack_allocation[128, {et}]()\n"
            f"{ind}var _fl_hp_{var_name} = List[{et}]()\n"
            f"{ind}if _fl_len_{var_name} <= 128:\n"
            f"{ind}    for _fl_i in range(_fl_len_{var_name}):\n"
            f"{ind}        _fl_st_{var_name}[unsafe_offset=_fl_i] = _fl_fill_{var_name}\n"
            f"{ind}else:\n"
            f"{ind}    _fl_hp_{var_name} = _py_list_repeat(_fl_fill_{var_name}, _fl_len_{var_name})"
        )

    @staticmethod
    def _stmts_always_exit(stmts: List[ast.stmt]) -> bool:
        for st in stmts:
            if isinstance(st, (ast.Return, ast.Break, ast.Continue, ast.Raise)):
                return True
            if isinstance(st, ast.If) and st.orelse:
                if MojoASTTranspiler._stmts_always_exit(st.body) and MojoASTTranspiler._stmts_always_exit(st.orelse):
                    return True
        return False

    @staticmethod
    def _analyze_fallthrough_writes(stmts: List[ast.stmt]) -> Tuple[bool, Set[str]]:
        """Return `(always_exits, names_modified_on_fallthrough)` for a statement sequence."""
        writes: Set[str] = set()
        for st in stmts:
            if isinstance(st, (ast.Return, ast.Break, ast.Continue, ast.Raise)):
                return True, set()
            if isinstance(st, ast.If):
                writes |= _opt_analysis.collect_assigned_names(st.test)
                b_exit, b_writes = MojoASTTranspiler._analyze_fallthrough_writes(st.body)
                if st.orelse:
                    o_exit, o_writes = MojoASTTranspiler._analyze_fallthrough_writes(st.orelse)
                    if b_exit and o_exit:
                        return True, set()
                    if not b_exit:
                        writes |= b_writes
                    if not o_exit:
                        writes |= o_writes
                else:
                    if not b_exit:
                        writes |= b_writes
            else:
                writes |= _opt_analysis.collect_assigned_names(st)
        return False, writes

    @staticmethod
    def _fallthrough_assigned_names(stmts: List[ast.stmt]) -> Set[str]:
        """Collect variable names potentially modified along any path that falls through `stmts`."""
        always_exits, names = MojoASTTranspiler._analyze_fallthrough_writes(stmts)
        return set() if always_exits else names

    def _or_np_expr(self, a: str, b: str) -> str:
        if a == "False":
            return b
        if b == "False" or a == b:
            return a
        return f"({a} or {b})"

    def _emit_is_np(self, node: Optional[ast.AST]) -> str:
        if node is None or isinstance(node, ast.Constant):
            return "False"
        if isinstance(node, ast.Name):
            if node.id in self.ptr_np_vars:
                return f"{self.ptr_np_prefix}{node.id}"
            return "False"
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in self.active_ptr_lens:
            return f"_np_{node.value.id}"
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                return "False"
            return self._emit_is_np(node.operand)
        if isinstance(node, ast.BinOp):
            return self._or_np_expr(self._emit_is_np(node.left), self._emit_is_np(node.right))
        if isinstance(node, ast.Compare):
            acc = self._emit_is_np(node.left)
            for comp in node.comparators:
                acc = self._or_np_expr(acc, self._emit_is_np(comp))
            return acc
        if isinstance(node, ast.IfExp):
            t_np = self._emit_is_np(node.body)
            f_np = self._emit_is_np(node.orelse)
            if t_np == f_np:
                return t_np
            return f"({t_np} if {self._emit_cond_expr(node.test)} else {f_np})"
        if isinstance(node, ast.BoolOp):
            acc = "False"
            for val in node.values:
                acc = self._or_np_expr(acc, self._emit_is_np(val))
            return acc
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if id(node) in self.ptr_np_call_exprs:
                return self.ptr_np_call_exprs[id(node)]
            if node.func.id == "abs" and len(node.args) == 1:
                return self._emit_is_np(node.args[0])
            if (
                node.func.id == "sum"
                and 1 <= len(node.args) <= 2
                and not node.keywords
            ):
                s_arg = node.args[0]
                if isinstance(s_arg, ast.Name) and s_arg.id in self.active_ptr_lens:
                    an = s_arg.id
                    return f"(_np_{an} and ({self.active_ptr_lens[an]} > 0))"
                if isinstance(s_arg, (ast.GeneratorExp, ast.ListComp)) and len(s_arg.generators) == 1 and not s_arg.generators[0].ifs:
                    g0 = s_arg.generators[0]
                    t_np_map = self._iter_target_np_map(g0.target, g0.iter)
                    elt_names = {n.id for n in _opt_analysis.fast_walk(s_arg.elt) if isinstance(n, ast.Name)}
                    used_np_vars = list(dict.fromkeys(t_np_map[nm] for nm in sorted(elt_names) if nm in t_np_map))
                    if t_np_map and used_np_vars:
                        if isinstance(g0.iter, ast.Name) and g0.iter.id in self.active_ptr_lens:
                            an = g0.iter.id
                            return f"(_np_{an} and ({self.active_ptr_lens[an]} > 0))"
                        if (
                            isinstance(g0.iter, ast.Call)
                            and isinstance(g0.iter.func, ast.Name)
                            and g0.iter.func.id == "zip"
                            and g0.iter.args
                            and all(isinstance(za, ast.Name) and za.id in self.active_ptr_lens for za in g0.iter.args)
                        ):
                            len_cond = " and ".join(f"({self.active_ptr_lens[za.id]} > 0)" for za in g0.iter.args)  # type: ignore[attr-defined]
                            np_cond = " or ".join(used_np_vars)
                            return f"(({len_cond}) and ({np_cond}))"
            return "False"
        return "False"

    def indent(self) -> str:
        return "    " * self.indent_level

    def _next_tmp(self, prefix: str = "_hot_tmp") -> str:
        self._tmp_counter += 1
        return f"{prefix}_{self._tmp_counter}"

    def _emit_cond_expr(self, node: ast.expr) -> str:
        expr_code = self.visit_expr(node)
        if isinstance(node, (ast.Compare, ast.BoolOp)):
            return expr_code
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return expr_code
        if isinstance(node, ast.Constant) and isinstance(node.value, bool):
            return expr_code
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("bool", "any", "all"):
            return expr_code
        if isinstance(node, ast.Name) and self.var_types.get(self._resolve_var_name(node.id)) == "Bool":
            return expr_code
        return f"_py_bool({expr_code})"

    def _is_python_list(self, node: ast.expr) -> bool:
        # Only emitted native List types with exact-list argument guards or
        # Python list construction qualify. Never infer from an IndexError.
        if isinstance(node, (ast.List, ast.ListComp)):
            return True
        if isinstance(node, ast.Name):
            _vt_l = self.var_types.get(self._resolve_var_name(node.id), "")
            return _vt_l.startswith("List[") or _vt_l == "_PyListStrView"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            plan = self.return_origins.get(node.func.id)
            return bool(plan and plan.fn.returns
                        and parse_type_annotation(plan.fn.returns)[1].startswith("List["))
        return False

    def _box_return_block(self, res_expr: str, indent: str, has_builtins: bool) -> str:
        if self.ret_elem_type is not None:
            lines = [f"{indent}var _res = {res_expr}"]
            if self.ret_elem_type == "int":
                lines.append(f"{indent}return _capi_box_int_list(_res)")
            elif self.ret_elem_type == "float":
                lines.append(f"{indent}return _capi_box_float_list(_res)")
            elif self.ret_elem_type == "bool":
                lines.append(f"{indent}return _capi_box_bool_list(_res)")
            else:
                lines.append(f"{indent}return _capi_box_str_list(_res)")
            return "\n".join(lines)
        if self.ret_mojo_type == "String":
            return f"{indent}var _res = {res_expr}\n{indent}return _capi_box_str(_res)"
        return f"{indent}var _res = {res_expr}\n{indent}return PythonObject(_res)"

    def _box_return_ptr_block(self, res_expr: str, indent: str, types_ptr_var: str = "types_ptr") -> str:
        lines = [f"{indent}var _res = {res_expr}"]
        if self.ret_elem_type is not None:
            if self.ret_elem_type == "int":
                lines.append(f"{indent}return _capi_box_int_list_ptr(_res)")
            elif self.ret_elem_type == "float":
                lines.append(f"{indent}return _capi_box_float_list_ptr(_res)")
            elif self.ret_elem_type == "bool":
                lines.append(f"{indent}return _capi_box_bool_list_ptr(_res)")
            else:
                lines.append(f"{indent}return _capi_box_str_list_ptr(_res)")
            return "\n".join(lines)
        if self.ret_mojo_type == "String":
            lines.append(f"{indent}return _capi_box_str_ptr(_res)")
        elif self.ret_mojo_type == "Bool":
            lines.append(f"{indent}var _bidx = 8 if _res else 9")
            lines.append(f"{indent}var _bp = {types_ptr_var}.unsafe_bitcast[PyObjectPtr]()[unsafe_offset=_bidx]")
            lines.append(f'{indent}_capi_incref(_bp)')
            lines.append(f"{indent}return _bp")
        elif self.ret_mojo_type == "Float64":
            lines.append(f'{indent}var _fp = external_call["PyFloat_FromDouble", PyObjectPtr](_res)')
            lines.append(f"{indent}if not _fp:")
            lines.append(f'{indent}    external_call["PyErr_Clear", NoneType]()')
            lines.append(f'{indent}    raise Error("MemoryError")')
            lines.append(f"{indent}return _fp")
        else:
            lines.append(f'{indent}var _lp = external_call["PyLong_FromLong", PyObjectPtr](_res)')
            lines.append(f"{indent}if not _lp:")
            lines.append(f'{indent}    external_call["PyErr_Clear", NoneType]()')
            lines.append(f'{indent}    raise Error("MemoryError")')
            lines.append(f"{indent}return _lp")
        return "\n".join(lines)

    def _emit_slice_expr(self, val: str, sl: ast.Slice, as_method: bool = True) -> str:
        if sl.step is not None:
            has_s = "True" if sl.lower is not None else "False"
            s_val = self.visit_expr(sl.lower) if sl.lower is not None else "0"
            has_e = "True" if sl.upper is not None else "False"
            e_val = self.visit_expr(sl.upper) if sl.upper is not None else "0"
            step_val = self.visit_expr(sl.step)
            if as_method:
                return f"{val}.slice_step({has_s}, {s_val}, {has_e}, {e_val}, {step_val})"
            return f"_str_slice({val}, {has_s}, {s_val}, {has_e}, {e_val}, {step_val})"
        start = self.visit_expr(sl.lower) if sl.lower else "0"
        end = self.visit_expr(sl.upper) if sl.upper else f"_len({val})"
        if as_method:
            return f"{val}[{start}:{end}]"
        return f"_str_slice({val}, True, {start}, True, {end}, 1)"

    def _snapshot_bounds(self):
        return (
            {k: list(v) for k, v in self.bound_facts.items()},
            dict(self.var_min_val),
            dict(self.seq_min_lens),
        )

    def _restore_bounds(self, snap) -> None:
        if len(snap) == 3:
            bf, mv, sml = snap
            self.bound_facts = bf
            self.var_min_val = mv
            self.seq_min_lens = sml
        else:
            bf, mv = snap
            self.bound_facts = bf
            self.var_min_val = mv

    def _invalidate_bounds(self, names: Set[str]) -> None:
        for n in names:
            self.bound_facts.pop(n, None)
            self.var_min_val.pop(n, None)
            self.seq_min_lens.pop(n, None)

    def _propagate_assign_bounds(self, var_name: str, val_node: Optional[ast.expr]) -> None:
        if val_node is None or var_name not in self.pure_int_vars:
            return
        if isinstance(val_node, ast.Name):
            src = val_node.id
            if src != var_name:
                if src in self.bound_facts:
                    self.bound_facts[var_name] = [
                        (fs, fmin, fmax) for (fs, fmin, fmax) in self.bound_facts[src] if fs != var_name
                    ]
                src_min = self.var_min_val.get(src, 0 if src in self.always_nonneg else None)
                if src_min is not None:
                    self.var_min_val[var_name] = src_min
            return
        c0 = _opt_analysis._is_exact_int_const(val_node)
        if c0 is not None and c0 >= 0:
            self.var_min_val[var_name] = c0
            return
        if isinstance(val_node, ast.BinOp) and isinstance(val_node.op, ast.Add):
            def _nonneg_min(e: ast.expr) -> Optional[int]:
                c = _opt_analysis._is_exact_int_const(e)
                if c is not None:
                    return c if c >= 0 else None
                if isinstance(e, ast.Name):
                    return self.var_min_val.get(e.id, 0 if e.id in self.always_nonneg else None)
                return None
            lm, rm = _nonneg_min(val_node.left), _nonneg_min(val_node.right)
            if lm is not None and rm is not None and lm >= 0 and rm >= 0:
                self.var_min_val[var_name] = lm + rm
                return
        if (
            isinstance(val_node, ast.Call)
            and isinstance(val_node.func, ast.Name)
            and val_node.func.id == "len"
            and len(val_node.args) == 1
        ):
            self.var_min_val[var_name] = 0

    def _is_nonfloat_cmp_expr(self, expr: ast.expr) -> bool:
        for node in _opt_analysis.fast_walk(expr):
            if isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
                return False
            if isinstance(node, ast.Name) and self.var_types.get(node.id) in ("Float64", "Float32"):
                return False
            if isinstance(node, ast.Div):
                return False
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "float":
                    return False
                if isinstance(node.func, ast.Attribute):
                    return False
        return True

    def _add_neg_cond_bounds(
        self,
        cond: ast.expr,
        facts: Dict[str, List[Tuple[str, int, int]]],
        min_vals: Dict[str, int],
        seq_mins: Optional[Dict[str, int]] = None,
    ) -> None:
        if seq_mins is None and facts is self.bound_facts:
            seq_mins = self.seq_min_lens
        if isinstance(cond, ast.BoolOp) and isinstance(cond.op, ast.Or):
            for v in cond.values:
                self._add_neg_cond_bounds(v, facts, min_vals, seq_mins)
            return
        if isinstance(cond, ast.Compare) and len(cond.ops) == 1 and isinstance(cond.ops[0], ast.Eq):
            lhs, rhs = cond.left, cond.comparators[0]
            if seq_mins is not None:
                c_rhs0 = _opt_analysis._is_exact_int_const(rhs)
                c_lhs0 = _opt_analysis._is_exact_int_const(lhs)
                if c_rhs0 == 0:
                    for s in self._extract_len_targets(lhs):
                        seq_mins[s] = max(seq_mins.get(s, 0), 1)
                if c_lhs0 == 0:
                    for s in self._extract_len_targets(rhs):
                        seq_mins[s] = max(seq_mins.get(s, 0), 1)
            dec0 = _opt_analysis.decompose_affine_index(lhs)
            if dec0 is not None and dec0[0] is not None:
                bv0, c0_off = dec0
                c0_rhs = _opt_analysis._is_exact_int_const(rhs)
                if c0_off == 0 and c0_rhs == 0:
                    cur_m = min_vals.get(bv0, 0 if bv0 in self.always_nonneg else -1)
                    if cur_m >= 0:
                        min_vals[bv0] = max(cur_m, 1)
                elif c0_off >= 0 and isinstance(rhs, ast.Name) and rhs.id in self.seq_len_vars:
                    cur_facts = facts.get(bv0, ())
                    for s in self.seq_len_vars[rhs.id]:
                        if any(fs == s and fmax >= c0_off - 1 for fs, _, fmax in cur_facts):
                            facts.setdefault(bv0, []).append((s, 0, c0_off))
            elif isinstance(rhs, ast.Name) and _opt_analysis._is_exact_int_const(lhs) == 0:
                cur_m = min_vals.get(rhs.id, 0 if rhs.id in self.always_nonneg else -1)
                if cur_m >= 0:
                    min_vals[rhs.id] = max(cur_m, 1)
            return
        if isinstance(cond, ast.Compare) and len(cond.ops) == 1:
            neg_map = {
                ast.Lt: ast.GtE,
                ast.LtE: ast.Gt,
                ast.Gt: ast.LtE,
                ast.GtE: ast.Lt,
                ast.NotEq: ast.Eq,
            }
            op_cls = neg_map.get(type(cond.ops[0]))
            if op_cls is not None and self._is_nonfloat_cmp_expr(cond.left) and self._is_nonfloat_cmp_expr(cond.comparators[0]):
                inv_cmp = ast.Compare(left=cond.left, ops=[op_cls()], comparators=[cond.comparators[0]])
                self._add_cond_bounds(inv_cmp, facts, min_vals, seq_mins)

    def _effective_int_intervals(self) -> Dict[str, Tuple[Optional[int], Optional[int]]]:
        if not self.bound_facts:
            return self.int_intervals
        eff: Optional[Dict[str, Tuple[Optional[int], Optional[int]]]] = None
        for bv, flist in self.bound_facts.items():
            if bv not in self.pure_int_vars:
                continue
            vmin = self.var_min_val.get(bv, 0 if bv in self.always_nonneg else None)
            if vmin is None or vmin < 0:
                continue
            for fs, _, fmax in flist:
                if fs in self.ro_seqs and -1024 <= fmax <= 1024:
                    if eff is None:
                        eff = dict(self.int_intervals)
                    cur_lo, cur_hi = eff.get(bv, (None, None))
                    nlo = vmin if cur_lo is None else max(cur_lo, vmin)
                    hi_cap = _opt_analysis._MAX_MEM_LEN + 1024
                    nhi = hi_cap if cur_hi is None else min(cur_hi, hi_cap)
                    eff[bv] = (nlo, nhi)
                    break
        return eff if eff is not None else self.int_intervals

    def _extract_len_targets(self, expr: ast.expr) -> List[str]:
        if isinstance(expr, ast.Name) and expr.id in self.seq_len_vars:
            return [s for s in self.seq_len_vars[expr.id] if s in self.ro_seqs]
        if (
            isinstance(expr, ast.Call)
            and isinstance(expr.func, ast.Name)
            and expr.func.id == "len"
            and len(expr.args) == 1
            and isinstance(expr.args[0], ast.Name)
            and expr.args[0].id in self.ro_seqs
        ):
            sid = expr.args[0].id
            return [s for s in self.eq_len_groups.get(sid, {sid}) if s in self.ro_seqs]
        return []

    def _add_cond_bounds(
        self,
        cond: ast.expr,
        facts: Dict[str, List[Tuple[str, int, int]]],
        min_vals: Dict[str, int],
        seq_mins: Optional[Dict[str, int]] = None,
    ) -> None:
        if seq_mins is None and facts is self.bound_facts:
            seq_mins = self.seq_min_lens
        clauses = cond.values if (isinstance(cond, ast.BoolOp) and isinstance(cond.op, ast.And)) else [cond]
        for cl in clauses:
            if isinstance(cl, ast.Compare) and len(cl.ops) == 1:
                op = cl.ops[0]
                lhs, rhs = cl.left, cl.comparators[0]
                # Normalize `v > 0` / `v >= 1` / `0 < v` / `1 <= v`
                if isinstance(op, ast.Gt) and isinstance(lhs, ast.Name):
                    c0 = _opt_analysis._is_exact_int_const(rhs)
                    if c0 is not None and c0 >= 0:
                        min_vals[lhs.id] = max(min_vals.get(lhs.id, 0), c0 + 1)
                elif isinstance(op, ast.GtE) and isinstance(lhs, ast.Name):
                    c0 = _opt_analysis._is_exact_int_const(rhs)
                    if c0 is not None and c0 >= 0:
                        min_vals[lhs.id] = max(min_vals.get(lhs.id, 0), c0)
                elif isinstance(op, ast.Lt) and isinstance(rhs, ast.Name):
                    c0 = _opt_analysis._is_exact_int_const(lhs)
                    if c0 is not None and c0 >= 0:
                        min_vals[rhs.id] = max(min_vals.get(rhs.id, 0), c0 + 1)
                elif isinstance(op, ast.LtE) and isinstance(rhs, ast.Name):
                    c0 = _opt_analysis._is_exact_int_const(lhs)
                    if c0 is not None and c0 >= 0:
                        min_vals[rhs.id] = max(min_vals.get(rhs.id, 0), c0)

                if seq_mins is not None:
                    min_len: Optional[int] = None
                    len_seqs = self._extract_len_targets(lhs)
                    if len_seqs:
                        c_rhs = _opt_analysis._is_exact_int_const(rhs)
                        if c_rhs is not None and c_rhs >= 0:
                            if isinstance(op, (ast.Eq, ast.GtE)):
                                min_len = c_rhs
                            elif isinstance(op, ast.Gt):
                                min_len = c_rhs + 1
                    else:
                        len_seqs = self._extract_len_targets(rhs)
                        if len_seqs:
                            c_lhs = _opt_analysis._is_exact_int_const(lhs)
                            if c_lhs is not None and c_lhs >= 0:
                                if isinstance(op, (ast.Eq, ast.LtE)):
                                    min_len = c_lhs
                                elif isinstance(op, ast.Lt):
                                    min_len = c_lhs + 1
                    if min_len is not None and min_len > 0:
                        for s in len_seqs:
                            seq_mins[s] = max(seq_mins.get(s, 0), min_len)

                if isinstance(op, (ast.Lt, ast.LtE)):
                    dec = _opt_analysis.decompose_affine_index(lhs)
                    if dec is not None and dec[0] is not None:
                        bvar, c_off = dec
                        if c_off >= 0 and (bvar in self.always_nonneg or min_vals.get(bvar, -1) >= 0):
                            max_d = c_off if isinstance(op, ast.Lt) else (c_off - 1)
                            target_seqs: List[str] = []
                            if isinstance(rhs, ast.Name) and rhs.id in self.seq_len_vars:
                                target_seqs.extend(self.seq_len_vars[rhs.id])
                            elif (
                                isinstance(rhs, ast.Call)
                                and isinstance(rhs.func, ast.Name)
                                and rhs.func.id == "len"
                                and len(rhs.args) == 1
                                and isinstance(rhs.args[0], ast.Name)
                                and rhs.args[0].id in self.ro_seqs
                            ):
                                target_seqs.extend(self.eq_len_groups.get(rhs.args[0].id, {rhs.args[0].id}))
                            if target_seqs:
                                mback = max(0, min_vals.get(bvar, 0 if bvar in self.always_nonneg else 0))
                                lst = facts.setdefault(bvar, [])
                                for s in target_seqs:
                                    lst.append((s, -mback, max_d))

    def _check_subscript_safety(self, seq_name: str, slice_node: ast.expr) -> str:
        if seq_name not in self.ro_seqs and seq_name not in self.plus_len_seqs:
            return "checked"
        _sl_loc = (seq_name, getattr(slice_node, "lineno", -1), getattr(slice_node, "col_offset", -1))
        if _sl_loc in self.bounded_inbounds_slices:
            return "inbounds"
        iv = _opt_analysis.eval_int_interval(slice_node, self.int_intervals, self.pure_int_vars)
        if iv is not None and iv[0] >= 0:
            if seq_name in self.fixed_seq_lens and iv[1] < self.fixed_seq_lens[seq_name]:
                return "inbounds"
            if seq_name in self.seq_min_lens and iv[1] < self.seq_min_lens[seq_name]:
                return "inbounds"
        dec = _opt_analysis.decompose_affine_index(slice_node)
        if dec is not None:
            bvar, delta = dec
            if bvar is None:
                if delta >= 0:
                    if seq_name in self.fixed_seq_lens and delta < self.fixed_seq_lens[seq_name]:
                        return "inbounds"
                    if seq_name in self.seq_min_lens and delta < self.seq_min_lens[seq_name]:
                        return "inbounds"
                    if (
                        delta == 0
                        and self.dp_stack_mode
                        and self.dp_plan is not None
                        and seq_name in self.dp_plan["list_vars"]
                    ):
                        return "inbounds"
                    return "nonneg"
                return "checked"
            bvar = self._resolve_var_name(bvar)
            bmin = self.var_min_val.get(bvar, 0 if bvar in self.always_nonneg else None)
            if bmin is not None and (bmin + delta) >= 0:
                for f_seq, f_min, f_max in self.bound_facts.get(bvar, ()):
                    eff_min = min(f_min, -bmin) if bmin > 0 else f_min
                    if f_seq == seq_name and eff_min <= delta <= f_max:
                        return "inbounds"
                return "nonneg"
        return "checked"

    def _emit_index_for_safety(self, slice_node: ast.expr, safety: str) -> str:
        if safety == "inbounds":
            self._proven_safe_int_depth += 1
            try:
                return self.visit_expr(slice_node)
            finally:
                self._proven_safe_int_depth -= 1
        return self.visit_expr(slice_node)

    def _resolve_var_name(self, name: str) -> str:
        return self._comp_var_map.get(name, name)

    def _capture_pre_stmt(self, fn):
        saved = self._pre_stmt_lines
        self._pre_stmt_lines = []
        try:
            res = fn()
            captured = self._pre_stmt_lines
        finally:
            self._pre_stmt_lines = saved
        return captured, res

    @staticmethod
    def _parse_dict_mojo_kv(mojo_t: Optional[str]) -> Optional[Tuple[str, str]]:
        if mojo_t and mojo_t.startswith("Dict[") and mojo_t.endswith("]") and "," in mojo_t:
            inner = mojo_t[5:-1]
            k_t, v_t = [p.strip() for p in inner.split(",", 1)]
            return k_t, v_t
        return None

    @staticmethod
    def _parse_set_mojo_k(mojo_t: Optional[str]) -> Optional[str]:
        if mojo_t == "Set[Int]":
            return "Int"
        if mojo_t == "Set[String]":
            return "String"
        return None

    @staticmethod
    def _const_int_or_char_ord(node: ast.expr, allow_char: bool) -> Optional[int]:
        if isinstance(node, ast.Constant):
            if type(node.value) is int and -9223372036854775808 <= node.value <= 9223372036854775807:
                return node.value
            if allow_char and isinstance(node.value, str) and len(node.value) == 1:
                return ord(node.value)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            if type(node.operand.value) is int:
                neg = -node.operand.value
                if -9223372036854775808 <= neg <= 9223372036854775807:
                    return neg
        elif (
            allow_char
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "ord"
            and len(node.args) == 1
            and not node.keywords
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and len(node.args[0].value) == 1
        ):
            return ord(node.args[0].value)
        return None

    @staticmethod
    def _emit_uint64_range_check(var_name: str, lo: int, hi: int) -> str:
        lo_s = f"UInt64({lo})" if lo >= 0 else f"UInt64(Int({lo}))"
        diff_u = hi - lo
        return f"((UInt64({var_name}) - {lo_s}) <= UInt64({diff_u}))"

    def _extract_pure_int_range_bound(self, node: ast.expr) -> Optional[Tuple[str, str, int]]:
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            return None
        op = node.ops[0]
        lhs, rhs = node.left, node.comparators[0]
        if isinstance(lhs, ast.Name) and isinstance(op, (ast.GtE, ast.LtE)):
            rn = self._resolve_var_name(lhs.id)
            vt = self.var_types.get(rn)
            is_ord = rn in self.cse_ord_map or vt in ("_ByteOrd", "_UnicodeOrd")
            if is_ord or vt == "Int":
                c = self._const_int_or_char_ord(rhs, is_ord)
                if c is not None:
                    return rn, ("ge" if isinstance(op, ast.GtE) else "le"), c
        if isinstance(rhs, ast.Name) and isinstance(op, (ast.GtE, ast.LtE)):
            rn = self._resolve_var_name(rhs.id)
            vt = self.var_types.get(rn)
            is_ord = rn in self.cse_ord_map or vt in ("_ByteOrd", "_UnicodeOrd")
            if is_ord or vt == "Int":
                c = self._const_int_or_char_ord(lhs, is_ord)
                if c is not None:
                    return rn, ("le" if isinstance(op, ast.GtE) else "ge"), c
        return None

    def _same_pure_compare_subject(self, exprs: List[ast.expr]) -> bool:
        names: Set[str] = set()
        for e in exprs:
            for nd in _opt_analysis.fast_walk(e):
                if isinstance(nd, ast.Name):
                    names.add(self._resolve_var_name(nd.id))
        return len(names) == 1

    def _is_pure_scalar_cmp_or_bool(self, node: ast.expr) -> bool:
        if isinstance(node, ast.Name):
            vt = self.var_types.get(self._resolve_var_name(node.id))
            return vt == "Bool"
        if isinstance(node, ast.Constant):
            return type(node.value) is bool
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return self._is_pure_scalar_cmp_or_bool(node.operand)
        if isinstance(node, ast.BoolOp):
            return all(self._is_pure_scalar_cmp_or_bool(v) for v in node.values)
        if isinstance(node, ast.Compare):
            if any(not isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops):
                return False
            all_ops = [node.left] + list(node.comparators)
            has_ord = any(
                isinstance(o, ast.Name) and (
                    self._resolve_var_name(o.id) in self.cse_ord_map
                    or self.var_types.get(self._resolve_var_name(o.id)) in ("_ByteOrd", "_UnicodeOrd")
                )
                for o in all_ops
            )
            for o in all_ops:
                if isinstance(o, ast.Name):
                    rn = self._resolve_var_name(o.id)
                    vt = self.var_types.get(rn)
                    if vt not in ("Int", "_ByteOrd", "_UnicodeOrd", "Bool") and rn not in self.cse_ord_map:
                        return False
                elif self._const_int_or_char_ord(o, allow_char=has_ord) is None and not (isinstance(o, ast.Constant) and type(o.value) is bool):
                    return False
            return True
        return False

    @staticmethod
    def _mojo_decl_type(mojo_t: str) -> str:
        if mojo_t == "Set[Int]":
            return "Dict[Int, UInt8]"
        if mojo_t == "Set[String]":
            return "Dict[String, UInt8]"
        return mojo_t

    def _coerce_dict_key(self, key_node: ast.expr, k_mj: str, own: bool = True) -> str:
        kt = self._infer_expr_mojo_type(key_node)
        kc = self.visit_expr(key_node)
        if k_mj == "Int":
            if kt == "Int":
                return kc
            if kt == "Bool":
                return f"(1 if {kc} else 0)"
            raise ASTTranspileError(f"Incompatible dict key type '{kt}' for int key")
        if k_mj == "String":
            if kt == "String":
                return (f"{kc}.copy()" if (own and isinstance(key_node, ast.Name)) else kc)
            if kt in ("_PyStr", "_ByteSpan", "_StrView"):
                return f"{kc}.to_string()"
            if kt == "Codepoint":
                return f"String({kc})"
            raise ASTTranspileError(f"Incompatible dict key type '{kt}' for str key")
        raise ASTTranspileError(f"Unsupported dict key type '{k_mj}'")

    def _analyze_dict_iter(self, iter_node: ast.AST) -> Optional[Tuple[str, ast.expr, str, str]]:
        if isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Attribute) and not iter_node.args and not iter_node.keywords:
            if iter_node.func.attr in ("keys", "values", "items"):
                dt = self._infer_expr_mojo_type(iter_node.func.value)
                kv = self._parse_dict_mojo_kv(dt)
                if kv is not None:
                    return iter_node.func.attr, iter_node.func.value, kv[0], kv[1]
        if isinstance(iter_node, ast.expr):
            dt = self._infer_expr_mojo_type(iter_node)
            kv = self._parse_dict_mojo_kv(dt)
            if kv is not None:
                return "keys", iter_node, kv[0], kv[1]
            sk = self._parse_set_mojo_k(dt)
            if sk is not None:
                return "keys", iter_node, sk, "UInt8"
        return None

    @staticmethod
    def _normalize_list_elem_type(mojo_t: Optional[str]) -> Optional[str]:
        if mojo_t in ("_PyStr", "Codepoint", "_ByteSpan", "_ByteBuf", "_StrView"):
            return "String"
        if mojo_t in ("_ByteOrd", "_UnicodeOrd"):
            return "Int"
        return mojo_t

    def _analyze_enumerate_iter(self, iter_node: ast.AST) -> Optional[Tuple[ast.expr, Optional[ast.expr]]]:
        if not (isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Name) and iter_node.func.id == "enumerate"):
            return None
        if len(iter_node.args) < 1 or len(iter_node.args) > 2:
            return None
        start_node: Optional[ast.expr] = iter_node.args[1] if len(iter_node.args) == 2 else None
        for kw in iter_node.keywords:
            if kw.arg == "start" and start_node is None:
                start_node = kw.value
            else:
                return None
        return iter_node.args[0], start_node

    def _analyze_zip_iter(self, iter_node: ast.AST) -> Optional[Tuple[List[ast.expr], bool]]:
        if not (isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Name) and iter_node.func.id == "zip"):
            return None
        if len(iter_node.args) < 1:
            raise ASTTranspileError("zip() requires at least 1 iterable")
        strict_flag = False
        seen_strict = False
        for kw in iter_node.keywords:
            if kw.arg == "strict" and not seen_strict and isinstance(kw.value, ast.Constant) and type(kw.value.value) is bool:
                strict_flag = bool(kw.value.value)
                seen_strict = True
            else:
                raise ASTTranspileError("Unsupported keyword argument in zip()")
        return list(iter_node.args), strict_flag

    def _analyze_reversed_iter(self, iter_node: ast.AST) -> Optional[ast.expr]:
        if not (isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Name) and iter_node.func.id == "reversed"):
            return None
        if iter_node.keywords or len(iter_node.args) != 1:
            raise ASTTranspileError("reversed() expects a single positional sequence argument")
        inner = iter_node.args[0]
        if isinstance(inner, ast.GeneratorExp):
            raise ASTTranspileError("reversed() requires a reversible sequence, not a generator")
        if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name) and inner.func.id in ("enumerate", "zip", "reversed"):
            raise ASTTranspileError(f"reversed() does not support {inner.func.id}()")
        return inner

    def _with_comp_type_bindings(self, generators: List[ast.comprehension], fn):
        saved_map = dict(self._comp_var_map)
        saved_types = dict(self.var_types)

        def _bind_comp_target(tgt: ast.expr, it_node: ast.expr) -> None:
            if isinstance(it_node, ast.Call) and isinstance(it_node.func, ast.Name) and it_node.func.id == "reversed" and len(it_node.args) == 1 and not it_node.keywords:
                _bind_comp_target(tgt, it_node.args[0])
                return
            enum_info = self._analyze_enumerate_iter(it_node)
            if enum_info is not None and isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == 2:
                seq_node, _ = enum_info
                t0, t1 = tgt.elts
                if isinstance(t0, ast.Name):
                    tmp0 = f"__tc_{t0.id}"
                    self._comp_var_map[t0.id] = tmp0
                    self.var_types[tmp0] = "Int"
                _bind_comp_target(t1, seq_node)
                return
            zip_info = self._analyze_zip_iter(it_node)
            if zip_info is not None and isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == len(zip_info[0]):
                for sub_t, sub_seq in zip(tgt.elts, zip_info[0]):
                    _bind_comp_target(sub_t, sub_seq)
                return
            d_iter = self._analyze_dict_iter(it_node)
            if d_iter is not None and d_iter[0] == "items" and isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == 2:
                _, _, k_t, v_t = d_iter
                if isinstance(tgt.elts[0], ast.Name):
                    tmp_k = f"__tc_{tgt.elts[0].id}"
                    self._comp_var_map[tgt.elts[0].id] = tmp_k
                    self.var_types[tmp_k] = k_t
                if isinstance(tgt.elts[1], ast.Name):
                    tmp_v = f"__tc_{tgt.elts[1].id}"
                    self._comp_var_map[tgt.elts[1].id] = tmp_v
                    self.var_types[tmp_v] = v_t
                return
            if isinstance(tgt, ast.Name):
                it_t = self._infer_expr_mojo_type(it_node)
                elem_t = self._iter_elem_mojo_type(it_node, it_t) or "Int"
                tmp = f"__tc_{tgt.id}"
                self._comp_var_map[tgt.id] = tmp
                self.var_types[tmp] = elem_t

        try:
            for comp in generators:
                _bind_comp_target(comp.target, comp.iter)
            return fn()
        finally:
            self._comp_var_map = saved_map
            self.var_types = saved_types

    def _iter_elem_mojo_type(self, iter_node: ast.expr, iter_t: Optional[str]) -> Optional[str]:
        if isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Name):
            if iter_node.func.id == "range":
                return "Int"
            if iter_node.func.id == "reversed" and len(iter_node.args) == 1 and not iter_node.keywords:
                inner = iter_node.args[0]
                return self._iter_elem_mojo_type(inner, self._infer_expr_mojo_type(inner))
        if iter_t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
            return "Codepoint"
        if iter_t == "_PyListStrView":
            return "_StrView"
        if iter_t and iter_t.startswith("List[") and iter_t.endswith("]"):
            return iter_t[5:-1]
        sk_t = self._parse_set_mojo_k(iter_t)
        if sk_t is not None:
            return sk_t
        d_iter = self._analyze_dict_iter(iter_node)
        if d_iter is not None:
            dkind, _, k_t, v_t = d_iter
            if dkind == "keys":
                return k_t
            if dkind == "values":
                return v_t
        if isinstance(iter_node, ast.Tuple) and iter_node.elts:
            return self._normalize_list_elem_type(self._infer_expr_mojo_type(iter_node.elts[0]))
        if iter_t and iter_t.startswith("StaticTuple[") and "," in iter_t:
            inner_st = iter_t[12:iter_t.index(",")].strip()
            return "Int" if inner_st == "UInt8" else inner_st
        if iter_t and iter_t.startswith("UnsafePointer["):
            return iter_t[14:iter_t.index(",")].strip()
        if iter_t and iter_t.startswith("Pointer["):
            return iter_t[8:iter_t.index(",")].strip()
        return None

    @staticmethod
    def _const_int_for_dict(expr: Optional[ast.expr]) -> Optional[int]:
        if isinstance(expr, ast.Constant) and isinstance(expr.value, int):
            return int(expr.value)
        if (
            isinstance(expr, ast.UnaryOp)
            and isinstance(expr.op, (ast.USub, ast.UAdd))
            and isinstance(expr.operand, ast.Constant)
            and isinstance(expr.operand.value, int)
        ):
            v = int(expr.operand.value)
            return -v if isinstance(expr.op, ast.USub) else v
        return None

    def _expr_mixes_numeric_types(self, expr: Optional[ast.expr]) -> bool:
        if expr is None:
            return False
        for sub in _opt_analysis.fast_walk(expr):
            if isinstance(sub, ast.IfExp):
                bt = self._normalize_list_elem_type(self._infer_expr_mojo_type(sub.body))
                et = self._normalize_list_elem_type(self._infer_expr_mojo_type(sub.orelse))
                if bt != et and {bt, et} <= {"Int", "Bool", "Float64"}:
                    return True
        return False

    def _dict_val_expr_f64_safe(self, expr: ast.expr) -> bool:
        t_v = self._normalize_list_elem_type(self._infer_expr_mojo_type(expr))
        if t_v in ("Int", "Bool"):
            cval = self._const_int_for_dict(expr)
            return cval is not None and abs(cval) <= (1 << 53)
        if isinstance(expr, ast.IfExp):
            return self._dict_val_expr_f64_safe(expr.body) and self._dict_val_expr_f64_safe(expr.orelse)
        return t_v == "Float64" and not self._expr_mixes_numeric_types(expr)

    def _is_dict_cross_type_safe(
        self,
        dict_node: ast.Dict,
        kt: str,
        kts: List[Optional[str]],
        vt: str,
        vts: List[Optional[str]],
    ) -> bool:
        fn_def = self._cur_func_def
        if fn_def is None:
            return False
        # Value promotion into Float64 must never lose precision (>2**53) or accept non-constant ints
        if vt == "Float64":
            for v_n, t_v in zip(dict_node.values, vts):
                if t_v in ("Int", "Bool") or self._expr_mixes_numeric_types(v_n):
                    if not self._dict_val_expr_f64_safe(v_n):
                        return False
        pmap = self._cur_func_parents or _opt_analysis.fast_walk_with_parents(fn_def)[1]
        d_par = pmap.get(id(dict_node))
        d_var: Optional[str] = None
        if isinstance(d_par, ast.Assign) and len(d_par.targets) == 1 and isinstance(d_par.targets[0], ast.Name):
            d_var = d_par.targets[0].id
        elif isinstance(d_par, ast.AnnAssign) and isinstance(d_par.target, ast.Name):
            d_var = d_par.target.id

        k_mixed = any(t == "Bool" for t in kts) or any(self._expr_mixes_numeric_types(k_n) for k_n in dict_node.keys)
        v_mixed = (
            (vt == "Int" and any(t == "Bool" for t in vts))
            or (vt == "Float64" and any(t in ("Int", "Bool") for t in vts))
            or any(self._expr_mixes_numeric_types(v_n) for v_n in dict_node.values)
        )
        if k_mixed:
            if any(self._const_int_for_dict(k_n) is None for k_n in dict_node.keys):
                return False

        local_ann: Dict[str, str] = {}
        for a in fn_def.args.args:
            if a.annotation is not None:
                local_ann[a.arg] = ast.unparse(a.annotation)
        for st in _opt_analysis.fast_walk(fn_def):
            if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                local_ann[st.target.id] = ast.unparse(st.annotation)

        def _is_f64_var(nm: str) -> bool:
            return self.var_types.get(nm) == "Float64" or local_ann.get(nm) == "float"

        def _is_int_or_f64_var(nm: str) -> bool:
            return self.var_types.get(nm) in ("Int", "Float64") or local_ann.get(nm) in ("int", "float")

        def _val_read_safe(read_node: ast.AST) -> bool:
            rp = pmap.get(id(read_node))
            if isinstance(rp, ast.AugAssign) and rp.value is read_node and isinstance(rp.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                if isinstance(rp.target, ast.Name):
                    if isinstance(rp.op, ast.Div):
                        if _is_f64_var(rp.target.id):
                            return True
                    elif vt == "Float64" and _is_f64_var(rp.target.id):
                        return True
                    elif vt == "Int" and _is_int_or_f64_var(rp.target.id):
                        return True
            if isinstance(rp, ast.BinOp) and isinstance(rp.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                other = rp.right if rp.left is read_node else rp.left
                ot = self._normalize_list_elem_type(self._infer_expr_mojo_type(other))
                if vt == "Float64" and ot == "Float64":
                    return True
                if vt == "Int" and ot == "Int":
                    return True
            if isinstance(rp, ast.Call) and isinstance(rp.func, ast.Name) and rp.func.id == "float" and len(rp.args) == 1 and rp.args[0] is read_node:
                return True
            return False

        if d_var is None:
            if k_mixed and isinstance(d_par, ast.Subscript) and d_par.value is dict_node:
                pass
            elif k_mixed:
                return False
            if v_mixed:
                if isinstance(d_par, ast.Subscript) and d_par.value is dict_node:
                    return _val_read_safe(d_par)
                if isinstance(d_par, ast.Attribute) and d_par.value is dict_node and d_par.attr == "get":
                    gc = pmap.get(id(d_par))
                    if isinstance(gc, ast.Call) and _val_read_safe(gc):
                        return True
                return False
            return True

        # Variable d_var: verify EVERY occurrence in function body
        for nd in _opt_analysis.fast_walk(fn_def):
            if isinstance(nd, ast.Name) and nd.id == d_var:
                if nd is (d_par.targets[0] if isinstance(d_par, ast.Assign) else d_par.target):
                    continue
                par = pmap.get(id(nd))
                if isinstance(par, ast.Subscript) and par.value is nd and not isinstance(par.slice, ast.Slice):
                    sub_par = pmap.get(id(par))
                    if isinstance(sub_par, ast.Delete):
                        continue
                    if isinstance(sub_par, ast.Assign) and len(sub_par.targets) == 1 and sub_par.targets[0] is par:
                        if v_mixed:
                            sv_t = self._normalize_list_elem_type(self._infer_expr_mojo_type(sub_par.value))
                            if vt == "Int":
                                if sv_t not in ("Int", "Bool") or self._expr_mixes_numeric_types(sub_par.value):
                                    return False
                            elif vt == "Float64":
                                if not self._dict_val_expr_f64_safe(sub_par.value):
                                    return False
                            elif sv_t != vt:
                                return False
                        continue
                    if v_mixed and not _val_read_safe(par):
                        return False
                    continue
                if isinstance(par, ast.Attribute) and par.value is nd and par.attr == "get":
                    call_p = pmap.get(id(par))
                    if isinstance(call_p, ast.Call) and call_p.func is par:
                        if v_mixed and not _val_read_safe(call_p):
                            return False
                        continue
                if isinstance(par, ast.Compare) and nd in par.comparators and all(isinstance(op, (ast.In, ast.NotIn)) for op in par.ops):
                    continue
                if not k_mixed and isinstance(par, ast.Call) and isinstance(par.func, ast.Name) and par.func.id == "len" and par.args == [nd]:
                    continue
                return False
        return True

    def _infer_expr_mojo_type(self, node: ast.expr) -> Optional[str]:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return "Bool"
            if isinstance(node.value, int):
                return "Int"
            if isinstance(node.value, float):
                return "Float64"
            if isinstance(node.value, str):
                return "String"
        if isinstance(node, ast.Name):
            vt = self.var_types.get(self._resolve_var_name(node.id))
            if vt in ("_ByteOrd", "_UnicodeOrd"):
                return "Int"
            return vt
        if isinstance(node, ast.UnaryOp):
            return "Bool" if isinstance(node.op, ast.Not) else self._infer_expr_mojo_type(node.operand)
        if isinstance(node, ast.Compare):
            return "Bool"
        if isinstance(node, ast.BoolOp):
            ts = [self._infer_expr_mojo_type(v) for v in node.values]
            if all(t == "Bool" for t in ts):
                return "Bool"
            if ts and ts[0] is not None and all(t == ts[0] for t in ts):
                return ts[0]
            return "Bool"
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Div):
                return "Float64"
            lt = self._infer_expr_mojo_type(node.left)
            rt = self._infer_expr_mojo_type(node.right)
            if isinstance(node.op, (ast.BitOr, ast.BitAnd, ast.Sub, ast.BitXor)):
                if self._parse_set_mojo_k(lt) is not None or self._parse_set_mojo_k(rt) is not None:
                    return lt if lt == rt else None
            if "Float64" in (lt, rt):
                return "Float64"
            if isinstance(node.op, ast.Add) and any(t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") for t in (lt, rt)):
                return "String"
            if isinstance(node.op, ast.Mult) and (
                (lt in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and rt in ("Int", "Bool"))
                or (rt in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and lt in ("Int", "Bool"))
            ):
                return "String"
            if isinstance(node.op, ast.Mult):
                if isinstance(node.left, ast.List) and len(node.left.elts) == 1 and rt in ("Int", "Bool") and lt and lt.startswith("List["):
                    return lt
                if isinstance(node.right, ast.List) and len(node.right.elts) == 1 and lt in ("Int", "Bool") and rt and rt.startswith("List["):
                    return rt
            if lt in ("Int", "Bool", None) and rt in ("Int", "Bool", None):
                return "Int"
            return lt or rt
        if isinstance(node, ast.IfExp):
            bt = self._infer_expr_mojo_type(node.body)
            et = self._infer_expr_mojo_type(node.orelse)
            if bt == et:
                return bt
            if {bt, et} <= {"Int", "Float64"}:
                return "Float64"
            if {bt, et} <= {"Int", "Bool"}:
                return "Int"
            return self._normalize_list_elem_type(bt or et)
        if isinstance(node, ast.Subscript):
            vt = self._infer_expr_mojo_type(node.value)
            kv = self._parse_dict_mojo_kv(vt)
            if kv is not None:
                return kv[1]
            if vt and vt.startswith("Tuple[") and vt.endswith("]"):
                parts_t = [p.strip() for p in vt[6:-1].split(",")]
                if isinstance(node.slice, ast.Constant) and type(node.slice.value) is int:
                    k_idx = node.slice.value
                    if k_idx < 0:
                        k_idx += len(parts_t)
                    if 0 <= k_idx < len(parts_t):
                        return parts_t[k_idx]
                return parts_t[0] if parts_t else None
            if isinstance(node.slice, ast.Slice):
                if vt in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                    return "String"
                if vt in ("_PyListStrView", "List[_PyStr]"):
                    return "List[String]"
                if vt == "UnsafePointer[Float64, ImmUntrackedOrigin]":
                    return "List[Float64]"
                if vt == "UnsafePointer[Int, ImmUntrackedOrigin]":
                    return "List[Int]"
                return vt
            if vt in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                return "Codepoint" if isinstance(node.value, ast.Name) and node.value.id in self.codepoint_vars else "String"
            return self._iter_elem_mojo_type(node.value, vt)
        if isinstance(node, ast.Tuple):
            if node.elts:
                t_parts: List[str] = []
                for e in node.elts:
                    et = self._normalize_list_elem_type(self._infer_expr_mojo_type(e))
                    if et not in ("Int", "Float64", "Bool", "String"):
                        return None
                    t_parts.append(et)
                return f"Tuple[{', '.join(t_parts)}]"
            return None
        if isinstance(node, ast.JoinedStr):
            return "String"
        if isinstance(node, ast.List):
            if not node.elts:
                return self.ret_mojo_type if self.ret_mojo_type.startswith("List[") else None
            elt_t = self._normalize_list_elem_type(self._infer_expr_mojo_type(node.elts[0]))
            return f"List[{elt_t}]" if elt_t else _infer_list_mojo_type(node.elts)
        if isinstance(node, ast.ListComp):
            elt_t = self._with_comp_type_bindings(
                node.generators,
                lambda: self._normalize_list_elem_type(self._infer_expr_mojo_type(node.elt)),
            )
            return f"List[{elt_t}]" if elt_t else None
        if isinstance(node, ast.Dict):
            if not node.keys or not node.values or len(node.keys) != len(node.values):
                return None
            kts = [
                self._normalize_list_elem_type(self._infer_expr_mojo_type(k)) if k is not None else None
                for k in node.keys
            ]
            vts = [
                self._normalize_list_elem_type(self._infer_expr_mojo_type(v))
                for v in node.values
            ]
            if all(t == "Int" for t in kts):
                kt = "Int"
            elif all(t in ("Int", "Bool") for t in kts):
                kt = "Int"
            elif all(t == "String" for t in kts):
                kt = "String"
            else:
                return None
            if all(t == "Bool" for t in vts):
                vt = "Bool"
            elif all(t == "Int" for t in vts):
                vt = "Int"
            elif all(t in ("Int", "Bool") for t in vts):
                vt = "Int"
            elif all(t == "Float64" for t in vts):
                vt = "Float64"
            elif all(t in ("Int", "Bool", "Float64") for t in vts):
                vt = "Float64"
            elif all(t == "String" for t in vts):
                vt = "String"
            else:
                return None
            k_mixed = any(t == "Bool" for t in kts) or any(
                self._expr_mixes_numeric_types(k) for k in node.keys if k is not None
            )
            v_mixed = (
                (vt == "Int" and any(t == "Bool" for t in vts))
                or (vt == "Float64" and any(t in ("Int", "Bool") for t in vts))
                or any(self._expr_mixes_numeric_types(v) for v in node.values)
            )
            if (k_mixed or v_mixed) and not self._is_dict_cross_type_safe(node, kt, kts, vt, vts):
                return None
            return f"Dict[{kt}, {vt}]"
        if isinstance(node, ast.Set):
            if not node.elts:
                return None
            ets = [self._infer_expr_mojo_type(e) for e in node.elts]
            if all(t in ("Int", "Bool") for t in ets):
                return "Set[Int]"
            if all(t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") for t in ets):
                return "Set[String]"
            return None
        if isinstance(node, ast.SetComp):
            et = self._with_comp_type_bindings(
                node.generators,
                lambda: self._normalize_list_elem_type(self._infer_expr_mojo_type(node.elt)),
            )
            if et in ("Int", "Bool"):
                return "Set[Int]"
            if et in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                return "Set[String]"
            return None
        if isinstance(node, ast.DictComp):
            def _dc_info():
                k_t = self._normalize_list_elem_type(self._infer_expr_mojo_type(node.key))
                v_t = self._normalize_list_elem_type(self._infer_expr_mojo_type(node.value))
                k_mix = self._expr_mixes_numeric_types(node.key)
                v_mix = self._expr_mixes_numeric_types(node.value)
                return k_t, v_t, k_mix, v_mix
            kt, vt, dc_kmix, dc_vmix = self._with_comp_type_bindings(node.generators, _dc_info)
            if dc_kmix or dc_vmix:
                return None
            if kt in ("Int", "String") and vt in ("Int", "Float64", "Bool", "String"):
                return f"Dict[{kt}, {vt}]"
            return None
        if isinstance(node, ast.GeneratorExp):
            return self._with_comp_type_bindings(node.generators, lambda: self._infer_expr_mojo_type(node.elt))
        if isinstance(node, ast.Call):
            dz_comp = self._as_dict_zip_comp(node)
            if dz_comp is not None:
                return self._infer_expr_mojo_type(dz_comp)
            if isinstance(node.func, ast.Name):
                fn_id = node.func.id
                if fn_id in ("bool", "any", "all"):
                    return "Bool"
                if fn_id in ("int", "len", "ord", "round"):
                    return "Int"
                if fn_id == "float":
                    return "Float64"
                if fn_id in ("str", "chr", "hex", "bin", "oct"):
                    return "String"
                if fn_id == "set" and len(node.args) == 1 and not node.keywords:
                    a0 = node.args[0]
                    if isinstance(a0, ast.GeneratorExp):
                        et = self._with_comp_type_bindings(a0.generators, lambda: self._normalize_list_elem_type(self._infer_expr_mojo_type(a0.elt)))
                    else:
                        et = self._normalize_list_elem_type(self._iter_elem_mojo_type(a0, self._infer_expr_mojo_type(a0)))
                    if et in ("Int", "String"):
                        return f"Set[{et}]"
                    return None
                if fn_id == "divmod":
                    return "Tuple[Int, Int]"
                if fn_id == "pow" and len(node.args) == 2 and not node.keywords:
                    return self._infer_expr_mojo_type(ast.BinOp(left=node.args[0], op=ast.Pow(), right=node.args[1]))
                if fn_id == "abs" and node.args:
                    arg_ts = [self._infer_expr_mojo_type(a) for a in node.args]
                    return "Float64" if "Float64" in arg_ts else "Int"
                if fn_id in ("min", "max") and node.args:
                    if len(node.args) >= 2:
                        ts = [self._infer_expr_mojo_type(a) for a in node.args]
                    else:
                        a0 = node.args[0]
                        if isinstance(a0, ast.GeneratorExp):
                            et = self._with_comp_type_bindings(a0.generators, lambda: self._infer_expr_mojo_type(a0.elt))
                        else:
                            et = self._iter_elem_mojo_type(a0, self._infer_expr_mojo_type(a0))
                        if et == "Codepoint":
                            et = "String"
                        ts = [et]
                        for kw in node.keywords:
                            if kw.arg == "default":
                                dt = self._infer_expr_mojo_type(kw.value)
                                ts.append("String" if dt in ("_PyStr", "_ByteSpan", "_StrView", "Codepoint") else dt)
                    ts = [("String" if t in ("_PyStr", "_ByteSpan", "_StrView") else t) for t in ts if t is not None]
                    if not ts:
                        return "Int"
                    if "Float64" in ts:
                        return "Float64"
                    if all(t == ts[0] for t in ts):
                        return ts[0]
                    if set(ts) <= {"Int", "Bool"}:
                        return "Int"
                    return ts[0]
                if fn_id == "sum" and node.args:
                    a0 = node.args[0]
                    if isinstance(a0, ast.GeneratorExp):
                        et = self._with_comp_type_bindings(a0.generators, lambda: self._infer_expr_mojo_type(a0.elt))
                    else:
                        et = self._iter_elem_mojo_type(a0, self._infer_expr_mojo_type(a0))
                    st = self._infer_expr_mojo_type(node.args[1]) if len(node.args) > 1 else None
                    return "Float64" if "Float64" in (et, st) else "Int"
                if fn_id == "sorted" and node.args:
                    a0 = node.args[0]
                    st = self._infer_expr_mojo_type(a0)
                    if isinstance(a0, ast.GeneratorExp):
                        et = self._normalize_list_elem_type(st)
                        return f"List[{et}]" if et else None
                    if st in ("String", "_PyStr", "_ByteSpan", "_StrView", "List[_PyStr]", "_PyListStrView", "Set[String]"):
                        return "List[String]"
                    if st == "Set[Int]":
                        return "List[Int]"
                    return st
                if fn_id in self.return_origins and self.return_origins[fn_id].fn.returns is not None:
                    rnode = self.return_origins[fn_id].fn.returns
                    if fn_id in self.helper_names:
                        lt = parse_local_tuple_type(rnode)
                        if lt is not None:
                            return lt[1]
                    return parse_type_annotation(rnode)[1]
            elif isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
                    if node.func.attr in ("isnan", "isinf", "isfinite"):
                        return "Bool"
                    if node.func.attr == "trunc":
                        return "Int"
                    return "Float64"
                if node.func.attr in ("union", "intersection", "difference", "symmetric_difference"):
                    rt_s = self._infer_expr_mojo_type(node.func.value)
                    if self._parse_set_mojo_k(rt_s) is not None:
                        return rt_s
                if node.func.attr in ("issubset", "issuperset", "isdisjoint"):
                    rt_s = self._infer_expr_mojo_type(node.func.value)
                    if self._parse_set_mojo_k(rt_s) is not None:
                        return "Bool"
                if node.func.attr in ("startswith", "endswith", "isdigit", "isalpha", "isalnum", "isascii", "isspace"):
                    return "Bool"
                if node.func.attr in ("count", "index", "find", "rfind", "rindex"):
                    return "Int"
                if node.func.attr in ("join", "strip", "lstrip", "rstrip", "replace", "lower", "upper", "capitalize", "swapcase", "ljust", "rjust", "center", "removeprefix", "removesuffix", "zfill"):
                    return "String"
                if node.func.attr in ("split", "rsplit", "splitlines"):
                    return "List[String]"
                if node.func.attr in ("partition", "rpartition"):
                    return "Tuple[String, String, String]"
                if node.func.attr == "copy":
                    return self._infer_expr_mojo_type(node.func.value)
                if node.func.attr in ("get", "pop", "setdefault"):
                    rt = self._infer_expr_mojo_type(node.func.value)
                    kv = self._parse_dict_mojo_kv(rt)
                    if kv is not None:
                        return kv[1]
                    if node.func.attr == "pop" and rt and rt.startswith("List[") and rt.endswith("]"):
                        return self._iter_elem_mojo_type(node.func.value, rt)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "math" and node.attr in ("pi", "e", "tau", "inf", "nan"):
                return "Float64"
        return None

    def _expr_is_float64(self, node: ast.expr) -> bool:
        return self._infer_expr_mojo_type(node) == "Float64"

    def _infer_unannotated_list_type(self, var_name: str) -> Optional[str]:
        """Infer List[T] for unannotated `xs = []` from uniform .append/.extend/subscript stores."""
        fn = getattr(self, "_cur_func_def", None)
        if fn is None:
            return None
        elem_ts: Set[str] = set()
        for nd in _opt_analysis.fast_walk(ast.Module(body=fn.body, type_ignores=[])):
            if (
                isinstance(nd, ast.Call)
                and isinstance(nd.func, ast.Attribute)
                and isinstance(nd.func.value, ast.Name)
                and nd.func.value.id == var_name
                and not nd.keywords
            ):
                if nd.func.attr == "append" and len(nd.args) == 1:
                    et = self._normalize_list_elem_type(self._infer_expr_mojo_type(nd.args[0]))
                    if et not in ("Int", "Float64", "Bool", "String"):
                        return None
                    elem_ts.add(et)
                elif nd.func.attr == "extend" and len(nd.args) == 1:
                    it_t = self._infer_expr_mojo_type(nd.args[0])
                    et = self._normalize_list_elem_type(self._iter_elem_mojo_type(nd.args[0], it_t))
                    if et not in ("Int", "Float64", "Bool", "String"):
                        return None
                    elem_ts.add(et)
            elif isinstance(nd, ast.Return) and isinstance(nd.value, ast.Name) and nd.value.id == var_name:
                if self.ret_mojo_type.startswith("List[") and self.ret_mojo_type.endswith("]"):
                    elem_ts.add(self.ret_mojo_type[5:-1])
        if len(elem_ts) == 1:
            return f"List[{next(iter(elem_ts))}]"
        return None

    def _hoist_if_branch_vars(self, node: ast.If) -> List[str]:
        """Hoist scalar/String locals definitely assigned across all non-exiting if/elif/else paths."""
        if not node.orelse:
            return []
        excluded = (
            set(self.static_tuple_lists)
            | set(self.fixed_stack_lists)
            | set(self.stack_reused_lists)
            | set(self.reused_list_vars)
            | set(self.pystr_local_vars)
            | set(self.safe_local_strview_vars)
            | set(self.case_strview_vars)
            | set(self.strview_split_lists)
            | set(self.byte_ord_vars)
            | set(self.byte_span_vars)
            | set(self.unicode_ord_vars)
            | set(self.codepoint_vars)
        )
        if self.slice_list_ret_var:
            excluded.add(self.slice_list_ret_var)
        declared = set().union(*self.scopes) | set(self.var_types.keys()) | excluded

        # Flatten if/elif/else branches: returns list of stmt lists.
        branches: List[List[ast.stmt]] = [node.body]
        cur_or = node.orelse
        has_else = False
        while cur_or:
            if len(cur_or) == 1 and isinstance(cur_or[0], ast.If):
                branches.append(cur_or[0].body)
                cur_or = cur_or[0].orelse
            else:
                branches.append(cur_or)
                has_else = True
                break
        if not has_else:
            return []

        def _branch_assign_info(stmts: List[ast.stmt]) -> Tuple[Dict[str, List[Tuple[Optional[str], Optional[ast.expr]]]], Set[str]]:
            assigns: Dict[str, List[Tuple[Optional[str], Optional[ast.expr]]]] = {}
            bad_before_def: Set[str] = set()
            seen_def: Set[str] = set()

            def _scan_loads(n: ast.AST) -> None:
                for sub in _opt_analysis.fast_walk(n):
                    if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id not in seen_def:
                        bad_before_def.add(sub.id)

            for st in stmts:
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    _scan_loads(st.value)
                    nm = st.targets[0].id
                    assigns.setdefault(nm, []).append((None, st.value))
                    seen_def.add(nm)
                elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                    if st.value is not None:
                        _scan_loads(st.value)
                    nm = st.target.id
                    try:
                        _, mt, _ = parse_type_annotation(st.annotation)
                    except Exception:
                        mt = None
                    assigns.setdefault(nm, []).append((mt, st.value))
                    seen_def.add(nm)
                else:
                    _scan_loads(st)
                    for sub in _opt_analysis.fast_walk(st):
                        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                            bad_before_def.add(sub.id)
            return assigns, bad_before_def

        br_data = [(_branch_assign_info(b), self._stmts_always_exit(b)) for b in branches]
        candidates: List[str] = []
        seen_cand: Set[str] = set()
        for (asg, _), _ in br_data:
            for nm in asg:
                if nm not in declared and nm not in seen_cand:
                    seen_cand.add(nm)
                    candidates.append(nm)

        hoist_lines: List[str] = []
        ind = self.indent()
        for nm in candidates:
            all_rhs: List[Tuple[Optional[str], Optional[ast.expr]]] = []
            ok = True
            assigned_branches = 0
            for (asg, bad), exits in br_data:
                if nm in bad:
                    ok = False
                    break
                if nm in asg:
                    assigned_branches += 1
                    all_rhs.extend(asg[nm])
                elif not exits:
                    ok = False
                    break
            if not ok or assigned_branches == 0 or not all_rhs:
                continue
            inferred_ts: List[str] = []
            t_ok = True
            for ann_t, rhs_n in all_rhs:
                mt = ann_t
                if mt is None and rhs_n is not None:
                    mt = self._infer_expr_mojo_type(rhs_n)
                if mt in ("_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                    mt = "String"
                if mt not in ("Int", "Float64", "Bool", "String"):
                    t_ok = False
                    break
                inferred_ts.append(mt)
            if not t_ok or not inferred_ts:
                continue
            tset = set(inferred_ts)
            if len(tset) == 1:
                unified = next(iter(tset))
            elif tset <= {"Int", "Bool"}:
                unified = "Int"
            elif tset <= {"Int", "Float64", "Bool"}:
                unified = "Float64"
            else:
                continue
            zero_val = {"Int": "0", "Float64": "0.0", "Bool": "False", "String": 'String("")'}[unified]
            self.scopes[-1].add(nm)
            self.var_types[nm] = unified
            hoist_lines.append(f"{ind}var {nm}: {unified} = {zero_val}")
        return hoist_lines

    def _as_dict_zip_comp(self, node: ast.Call) -> Optional[ast.DictComp]:
        """Lower pure `dict(zip(ks, vs))` (with optional `strict=`) to an equivalent DictComp."""
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "dict"
            and not node.keywords
            and len(node.args) == 1
            and isinstance(zcall := node.args[0], ast.Call)
            and isinstance(zcall.func, ast.Name)
            and zcall.func.id == "zip"
            and len(zcall.args) == 2
            and all(kw.arg == "strict" for kw in zcall.keywords)
        ):
            k_id = "__hl_dzk"
            v_id = "__hl_dzv"
            return ast.DictComp(
                key=ast.Name(id=k_id, ctx=ast.Load()),
                value=ast.Name(id=v_id, ctx=ast.Load()),
                generators=[
                    ast.comprehension(
                        target=ast.Tuple(
                            elts=[
                                ast.Name(id=k_id, ctx=ast.Store()),
                                ast.Name(id=v_id, ctx=ast.Store()),
                            ],
                            ctx=ast.Store(),
                        ),
                        iter=zcall,
                        ifs=[],
                        is_async=0,
                    )
                ],
            )
        return None

    def _emit_set_arg_expr(self, arg_n: ast.expr, sk_k: str, err_msg: str) -> str:
        """Emit an owned/borrowed Dict[K, UInt8] expression for a set or matching iterable arg."""
        arg_t = self._infer_expr_mojo_type(arg_n)
        if self._parse_set_mojo_k(arg_t) == sk_k:
            return self.visit_expr(arg_n)
        if self._parse_set_mojo_k(arg_t) is not None:
            raise ASTTranspileError("Cross-type set operation requires Python")
        if isinstance(arg_n, ast.GeneratorExp):
            et = self._with_comp_type_bindings(
                arg_n.generators,
                lambda: self._normalize_list_elem_type(self._infer_expr_mojo_type(arg_n.elt)),
            )
            if et == "Bool":
                et = "Int"
            if et != sk_k:
                raise ASTTranspileError(err_msg)
            return self._emit_iter_lowered("set_from_iter", arg_n.generators, arg_n.elt, acc_type=f"Set[{sk_k}]")
        elt_t = self._normalize_list_elem_type(self._iter_elem_mojo_type(arg_n, arg_t))
        if elt_t == "Bool":
            elt_t = "Int"
        if elt_t != sk_k:
            raise ASTTranspileError(err_msg)
        v_el = self._next_tmp("_set_el")
        comp_s = ast.comprehension(target=ast.Name(id=v_el, ctx=ast.Store()), iter=arg_n, ifs=[], is_async=0)
        return self._emit_iter_lowered("set_from_iter", [comp_s], ast.Name(id=v_el, ctx=ast.Load()), acc_type=f"Set[{sk_k}]")

    def _match_backward_unicode_delim_while(
        self, node: ast.While, body_mutated: Set[str]
    ) -> Optional[Tuple[str, str, ast.expr, bool, Tuple[int, ...]]]:
        """Match `while idx > lb: ch = u[idx]; if ch in delims: break; idx -= 1` for backward SIMD skip."""
        if node.orelse:
            return None
        if not (isinstance(node.test, ast.Compare) and len(node.test.ops) == 1 and len(node.test.comparators) == 1):
            return None
        op = node.test.ops[0]
        lhs, rhs = node.test.left, node.test.comparators[0]
        if isinstance(op, (ast.Gt, ast.GtE)) and isinstance(lhs, ast.Name):
            idx_var, lb_expr, is_strict = lhs.id, rhs, isinstance(op, ast.Gt)
        elif isinstance(op, (ast.Lt, ast.LtE)) and isinstance(rhs, ast.Name):
            idx_var, lb_expr, is_strict = rhs.id, lhs, isinstance(op, ast.Lt)
        else:
            return None
        if idx_var not in self.pure_int_vars:
            return None
        if _opt_analysis.analyze_unit_step_var(node.body, idx_var) != -1:
            return None

        # Ensure lb_expr is side-effect-free pure integer arithmetic invariant across the loop.
        def _is_pure_int_bound(e: ast.expr) -> bool:
            if isinstance(e, ast.Constant):
                return isinstance(e.value, int) and not isinstance(e.value, bool)
            if isinstance(e, ast.Name):
                return e.id != idx_var and e.id in self.pure_int_vars and e.id not in body_mutated
            if isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd)):
                return _is_pure_int_bound(e.operand)
            if isinstance(e, ast.BinOp) and isinstance(e.op, (ast.Add, ast.Sub, ast.Mult)):
                return _is_pure_int_bound(e.left) and _is_pure_int_bound(e.right)
            return False

        if not _is_pure_int_bound(lb_expr):
            return None

        stmts = node.body
        ch_var: Optional[str] = None
        ch_is_ord = False
        uvar: Optional[str] = None
        if len(stmts) == 3:
            s0, s1, s2 = stmts
            s0_tgt: Optional[str] = None
            s0_val: Optional[ast.expr] = None
            if isinstance(s0, ast.Assign) and len(s0.targets) == 1 and isinstance(s0.targets[0], ast.Name):
                s0_tgt = s0.targets[0].id
                s0_val = s0.value
            elif isinstance(s0, ast.AnnAssign) and isinstance(s0.target, ast.Name) and s0.value is not None:
                s0_tgt = s0.target.id
                s0_val = s0.value
            if s0_tgt is not None and s0_val is not None:
                ch_var = s0_tgt
                val = s0_val
                if (
                    isinstance(val, ast.Call)
                    and isinstance(val.func, ast.Name)
                    and val.func.id == "ord"
                    and len(val.args) == 1
                    and not val.keywords
                ):
                    ch_is_ord = True
                    val = val.args[0]
                if (
                    isinstance(val, ast.Subscript)
                    and isinstance(val.value, ast.Name)
                    and val.value.id in self.unicode_ptr_vars
                    and isinstance(val.slice, ast.Name)
                    and val.slice.id == idx_var
                ):
                    uvar = val.value.id
        elif len(stmts) == 2:
            s1, s2 = stmts
        else:
            return None
        if len(stmts) == 3 and uvar is None:
            return None

        # Last statement must be idx -= 1 (or idx = idx - 1)
        is_dec = (
            isinstance(s2, ast.AugAssign)
            and isinstance(s2.target, ast.Name)
            and s2.target.id == idx_var
            and isinstance(s2.op, ast.Sub)
            and isinstance(s2.value, ast.Constant)
            and type(s2.value.value) is int
            and s2.value.value == 1
        ) or (
            isinstance(s2, ast.Assign)
            and len(s2.targets) == 1
            and isinstance(s2.targets[0], ast.Name)
            and s2.targets[0].id == idx_var
            and isinstance(s2.value, ast.BinOp)
            and isinstance(s2.value.op, ast.Sub)
            and isinstance(s2.value.left, ast.Name)
            and s2.value.left.id == idx_var
            and isinstance(s2.value.right, ast.Constant)
            and type(s2.value.right.value) is int
            and s2.value.right.value == 1
        )
        if not is_dec:
            return None

        if not (isinstance(s1, ast.If) and not s1.orelse and len(s1.body) >= 1 and isinstance(s1.body[-1], ast.Break)):
            return None
        for b_st in s1.body[:-1]:
            if any(isinstance(n, (ast.For, ast.While, ast.Continue)) for n in _opt_analysis.fast_walk(b_st)):
                return None

        def _extract_subject(expr: ast.expr) -> Optional[Tuple[str, bool]]:
            nonlocal uvar
            if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "ord" and len(expr.args) == 1 and not expr.keywords:
                inner = expr.args[0]
                if ch_var is not None and not ch_is_ord and isinstance(inner, ast.Name) and inner.id == ch_var and uvar is not None:
                    return uvar, True
                if (
                    ch_var is None
                    and isinstance(inner, ast.Subscript)
                    and isinstance(inner.value, ast.Name)
                    and inner.value.id in self.unicode_ptr_vars
                    and isinstance(inner.slice, ast.Name)
                    and inner.slice.id == idx_var
                ):
                    uvar = inner.value.id
                    return uvar, True
                return None
            if ch_var is not None and isinstance(expr, ast.Name) and expr.id == ch_var and uvar is not None:
                return uvar, ch_is_ord
            if (
                ch_var is None
                and isinstance(expr, ast.Subscript)
                and isinstance(expr.value, ast.Name)
                and expr.value.id in self.unicode_ptr_vars
                and isinstance(expr.slice, ast.Name)
                and expr.slice.id == idx_var
            ):
                uvar = expr.value.id
                return uvar, False
            return None

        def _extract_consts(expr: ast.expr, as_ord: bool) -> Optional[List[int]]:
            if isinstance(expr, ast.Constant):
                if as_ord and type(expr.value) is int and 0 <= expr.value < 128:
                    return [expr.value]
                if not as_ord and type(expr.value) is str and len(expr.value) == 1 and ord(expr.value) < 128:
                    return [ord(expr.value)]
            return None

        found_ords: List[int] = []

        def _collect_delim_cond(cond: ast.expr) -> bool:
            if isinstance(cond, ast.BoolOp) and isinstance(cond.op, ast.Or):
                return all(_collect_delim_cond(v) for v in cond.values)
            if isinstance(cond, ast.Compare) and len(cond.ops) == 1 and len(cond.comparators) == 1:
                op_c, l_c, r_c = cond.ops[0], cond.left, cond.comparators[0]
                if isinstance(op_c, ast.Eq):
                    sb = _extract_subject(l_c)
                    cs = _extract_consts(r_c, sb[1]) if sb is not None else None
                    if sb is not None and cs is not None:
                        found_ords.extend(cs)
                        return True
                    sb2 = _extract_subject(r_c)
                    cs2 = _extract_consts(l_c, sb2[1]) if sb2 is not None else None
                    if sb2 is not None and cs2 is not None:
                        found_ords.extend(cs2)
                        return True
                elif isinstance(op_c, ast.In):
                    sb = _extract_subject(l_c)
                    if sb is None:
                        return False
                    as_ord = sb[1]
                    if not as_ord and isinstance(r_c, ast.Constant) and type(r_c.value) is str and 1 <= len(r_c.value) <= 12:
                        if all(ord(c) < 128 for c in r_c.value):
                            found_ords.extend(ord(c) for c in r_c.value)
                            return True
                    if isinstance(r_c, (ast.Tuple, ast.List, ast.Set)) and 1 <= len(r_c.elts) <= 12:
                        for elt in r_c.elts:
                            cs = _extract_consts(elt, as_ord)
                            if cs is None:
                                return False
                            found_ords.extend(cs)
                        return True
            return False

        if not _collect_delim_cond(s1.test) or uvar is None:
            return None
        dedup = tuple(dict.fromkeys(found_ords))
        if not (1 <= len(dedup) <= 12):
            return None
        return (uvar, idx_var, lb_expr, is_strict, dedup)

    def _collect_float_licm(self, stmts: List[ast.stmt], loop_mutated: Set[str]) -> List[Tuple[ast.BinOp, str]]:
        """Collect pure loop-invariant scalar Float64 (+, -, *) expressions safe to hoist before a loop."""
        declared = {n for s in self.scopes for n in s}
        seen_dumps: Set[str] = set(self.licm_expr_map.keys())
        found: List[Tuple[ast.BinOp, str]] = []

        def _is_safe_licm_subexpr(e: ast.expr) -> bool:
            if isinstance(e, ast.Constant):
                return type(e.value) in (int, float)
            if isinstance(e, ast.Name):
                return (
                    e.id in declared
                    and e.id not in loop_mutated
                    and self.var_types.get(e.id) in ("Float64", "Int")
                )
            if isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd)):
                return _is_safe_licm_subexpr(e.operand)
            if isinstance(e, ast.BinOp) and isinstance(e.op, (ast.Add, ast.Sub, ast.Mult)):
                return _is_safe_licm_subexpr(e.left) and _is_safe_licm_subexpr(e.right)
            return False

        def _visit(node: ast.AST) -> None:
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
                if (
                    self._expr_is_float64(node)
                    and _is_safe_licm_subexpr(node)
                    and any(isinstance(sub, ast.Name) for sub in _opt_analysis.fast_walk(node))
                    and (not self.ptr_np_tracking or self._emit_is_np(node) == "False")
                ):
                    dk = ast.dump(node)
                    if dk not in seen_dumps:
                        seen_dumps.add(dk)
                        found.append((node, dk))
                    return
            for child in ast.iter_child_nodes(node):
                _visit(child)

        for st in stmts:
            _visit(st)
        return found

    def _replace_cse_sub(self, node: ast.expr, seq_name: str, dump_key: str, cse_var: str) -> ast.expr:
        cloned = copy.deepcopy(node)

        class _Replacer(ast.NodeTransformer):
            def visit_Subscript(self, sub: ast.Subscript):
                if (
                    isinstance(sub.value, ast.Name)
                    and sub.value.id == seq_name
                    and not isinstance(sub.slice, ast.Slice)
                    and ast.dump(sub.slice) == dump_key
                ):
                    return ast.copy_location(ast.Name(id=cse_var, ctx=ast.Load()), sub)
                return self.generic_visit(sub)

        return _Replacer().visit(cloned)

    @staticmethod
    def _collect_ro_unicode_ptr_params(
        func_def: ast.FunctionDef,
        args: List[Tuple[str, str, str, Optional[str]]],
        exclude_vars: Set[str],
    ) -> Set[str]:
        if not any(isinstance(n, (ast.For, ast.While)) for n in _opt_analysis.fast_walk(func_def)):
            return set()
        str_names = {nm for nm, py_t, mojo_t, elem_t in args if py_t == "str" and elem_t is None and nm not in exclude_vars}
        if not str_names:
            return set()
        body_mod = ast.Module(body=func_def.body, type_ignores=[])
        parent_map: Dict[int, ast.AST] = {}
        for par in _opt_analysis.fast_walk(body_mod):
            for ch in ast.iter_child_nodes(par):
                parent_map[id(ch)] = par
        def _is_1char_str(node: ast.expr) -> bool:
            return isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) == 1

        def _is_nm_sub(node: ast.expr, nm: str) -> bool:
            return (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name)
                and node.value.id == nm
                and not isinstance(node.slice, ast.Slice)
            )

        ro_vars: Set[str] = set()
        for nm in str_names:
            cp_vars = _collect_codepoint_vars(func_def, {nm})
            bad_cp: Set[str] = set()
            for n in _opt_analysis.fast_walk(body_mod):
                if isinstance(n, ast.Name) and n.id in cp_vars and isinstance(n.ctx, ast.Load):
                    par = parent_map.get(id(n))
                    if isinstance(par, ast.Compare):
                        items = [par.left] + list(par.comparators)
                        if all(_is_1char_str(x) or _is_nm_sub(x, nm) or (isinstance(x, ast.Name) and x.id in cp_vars) for x in items):
                            continue
                    if isinstance(par, ast.Call) and isinstance(par.func, ast.Name) and par.func.id == "ord" and len(par.args) == 1 and par.args[0] is n and not par.keywords:
                        continue
                    bad_cp.add(n.id)
            cp_vars -= bad_cp

            used_sub = False
            ok = True
            for n in _opt_analysis.fast_walk(body_mod):
                if isinstance(n, ast.Name) and n.id == nm:
                    if not isinstance(n.ctx, ast.Load):
                        ok = False
                        break
                    par = parent_map.get(id(n))
                    if isinstance(par, ast.Subscript) and par.value is n and not isinstance(par.slice, ast.Slice):
                        gpar = parent_map.get(id(par))
                        sub_ok = False
                        if isinstance(gpar, ast.Call) and isinstance(gpar.func, ast.Name) and gpar.func.id == "ord" and len(gpar.args) == 1 and gpar.args[0] is par and not gpar.keywords:
                            sub_ok = True
                        elif isinstance(gpar, ast.Compare):
                            items = [gpar.left] + list(gpar.comparators)
                            if all(_is_1char_str(x) or _is_nm_sub(x, nm) or (isinstance(x, ast.Name) and x.id in cp_vars) for x in items):
                                sub_ok = True
                        elif isinstance(gpar, ast.AnnAssign) and gpar.value is par and isinstance(gpar.target, ast.Name) and gpar.target.id in cp_vars:
                            sub_ok = True
                        elif isinstance(gpar, ast.Assign) and gpar.value is par and len(gpar.targets) == 1 and isinstance(gpar.targets[0], ast.Name) and gpar.targets[0].id in cp_vars:
                            sub_ok = True
                        if not sub_ok:
                            ok = False
                            break
                        used_sub = True
                        continue
                    if (
                        isinstance(par, ast.Call)
                        and isinstance(par.func, ast.Name)
                        and par.func.id == "len"
                        and len(par.args) == 1
                        and par.args[0] is n
                        and not par.keywords
                    ):
                        continue
                    ok = False
                    break
            if ok and used_sub:
                ro_vars.add(nm)
        return ro_vars

    def _transpile_body(
        self,
        func_def: ast.FunctionDef,
        args: List[Tuple[str, str, str, Optional[str]]],
        subscripted_args: Set[str],
        reassigned_vars: Set[str],
        ptr_coll_names: Optional[Dict[str, str]] = None,
        ptr_coll_strides: Optional[Dict[str, str]] = None,
        bytespan_param: Optional[str] = None,
        bounded_guard: Optional[Tuple[str, List[str], List[str], Set[Tuple[int, int]], Set[Tuple[int, int]], int]] = None,
        bounded_inbounds: Optional[Set[Tuple[str, int, int]]] = None,
        bounded_exact_slices: Optional[Set[Tuple[int, int]]] = None,
    ) -> Tuple[List[str], str]:
        self.scopes = [set()]
        self.var_types.clear()
        self._cur_func_def = func_def
        _, self._cur_func_parents = _opt_analysis.fast_walk_with_parents(func_def)
        self._want_direct_pystr = False
        self._direct_pystr_tmps = set()
        self.active_ptr_lens = dict(ptr_coll_names) if ptr_coll_names else {}
        self.active_ptr_strides = dict(ptr_coll_strides) if ptr_coll_strides else {}
        self.ptr_np_tracking = bool(ptr_coll_names)
        if self.ptr_np_tracking:
            base_prefix = self.return_origins[func_def.name].prefix if func_def.name in self.return_origins else "_hotloop"
            self.ptr_np_prefix = base_prefix + "_np_"
            exclude_names = set(ptr_coll_names.keys())
            scalar_params = {n for n, _, _, elem in args if elem is None}
            self.ptr_np_vars = scalar_params | _collect_ptr_scalar_targets(func_def, exclude_names)
        else:
            self.ptr_np_prefix = ""
            self.ptr_np_vars = set()
        self.primary_str_arg = next((name for name, py_t, _, _ in args if py_t == "str"), None)
        fn_pystr_params = self.func_pystr_params.get(func_def.name, set())
        fn_pystr_list_params = self.func_pystr_list_params.get(func_def.name, set())
        fn_strview_params = self.func_strview_params.get(func_def.name, set())
        fn_strview_list_params = self.func_strview_list_params.get(func_def.name, set())
        self.pystr_list_arg_names = {
            name for idx, (name, _, _, _) in enumerate(args)
            if idx in fn_pystr_list_params or idx in fn_strview_list_params
        }
        plan_fn = self.return_origins.get(func_def.name)
        slice_list_spec = None if ptr_coll_names else (plan_fn.slice_list_str if plan_fn is not None else None)
        self.slice_list_ret_var = slice_list_spec[0] if slice_list_spec is not None else None
        self.unicode_ptr_vars = set(slice_list_spec[1]) if slice_list_spec is not None else set()
        if (
            not ptr_coll_names
            and bytespan_param is None
            and slice_list_spec is None
            and func_def.name not in self.called_funcs
        ):
            _bs_pre = _opt_analysis.analyze_utf8_byte_stream(func_def, self.bytespan_helpers, parse_type_annotation)
            _excl_uptr = {_bs_pre["str_param"]} if _bs_pre is not None else set()
            self.unicode_ptr_vars |= self._collect_ro_unicode_ptr_params(func_def, args, _excl_uptr)
        self.unicode_ord_vars = set()
        self.licm_expr_map = {}

        self.byte_builder_var = (
            None
            if (ptr_coll_names or slice_list_spec is not None or bytespan_param is not None)
            else _opt_analysis.analyze_byte_builder_var(func_def, parse_type_annotation)
        )
        self.byte_stream_plan = (
            None
            if (ptr_coll_names or slice_list_spec is not None or bytespan_param is not None)
            else _opt_analysis.analyze_utf8_byte_stream(func_def, self.bytespan_helpers, parse_type_annotation)
        )
        self.byte_stream_vars = set()
        self.byte_ord_vars = set()
        self.byte_span_vars = set()
        if bytespan_param is not None:
            self.byte_stream_vars = {bytespan_param}
            self.byte_ord_vars = _collect_codepoint_vars(func_def, {bytespan_param})
        elif self.byte_stream_plan is not None:
            self.byte_stream_vars = {self.byte_stream_plan["str_param"]}
            self.byte_ord_vars = set(self.byte_stream_plan["byte_ord_vars"])
            self.byte_span_vars = set(self.byte_stream_plan["byte_span_vars"])

        if not ptr_coll_names and bytespan_param is None:
            self.reusable_loop_lists_map, _ = _opt_analysis.analyze_reusable_loop_lists(
                func_def, parse_type_annotation, _borrowed_list_is_read_only, self.return_origins, self.func_map
            )
        else:
            self.reusable_loop_lists_map = {}
        self.reused_list_vars = set()
        self.stack_reused_lists = {}
        for _rv_list in self.reusable_loop_lists_map.values():
            for _rv, _rt in _rv_list:
                if _rt in ("List[Int]", "List[Float64]"):
                    _el_t = "Int" if _rt == "List[Int]" else "Float64"
                    _all_ptr_ok = True
                    for _cn in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
                        if (
                            isinstance(_cn, ast.Call)
                            and isinstance(_cn.func, ast.Name)
                            and _cn.func.id != "len"
                            and any(isinstance(_ca, ast.Name) and _ca.id == _rv for _ca in _cn.args)
                        ):
                            if self.ptr_single_arg_funcs.get(_cn.func.id) != _el_t or len(_cn.args) != 1:
                                _all_ptr_ok = False
                                break
                    if _all_ptr_ok:
                        self.stack_reused_lists[_rv] = _el_t

        pystr_arg_names = {
            name for idx, (name, _, mojo_type, _) in enumerate(args)
            if (idx in fn_pystr_params or name in subscripted_args or idx in fn_strview_params)
            and mojo_type == "String"
            and name not in self.unicode_ptr_vars
            and name not in self.byte_stream_vars
        }
        self.codepoint_vars = _collect_codepoint_vars(func_def, pystr_arg_names)
        if self.unicode_ptr_vars:
            # Local single-char reads `ch = text[idx]` on PyObjectPtr strings only compared/ordered can stay Int ordinals
            self.unicode_ord_vars = _collect_codepoint_vars(func_def, self.unicode_ptr_vars)
            # Only keep vars that are NOT concatenated into String (i.e. pure compares/ord/int)
            bad_ord: Set[str] = set()
            body_mod_ord = ast.Module(body=func_def.body, type_ignores=[])
            parent_map_ord: Dict[int, ast.AST] = {}
            for _p in _opt_analysis.fast_walk(body_mod_ord):
                for _c in ast.iter_child_nodes(_p):
                    parent_map_ord[id(_c)] = _p
            for _n in _opt_analysis.fast_walk(body_mod_ord):
                if isinstance(_n, ast.Name) and _n.id in self.unicode_ord_vars and isinstance(_n.ctx, ast.Load):
                    _par = parent_map_ord.get(id(_n))
                    if isinstance(_par, ast.Compare):
                        continue
                    if isinstance(_par, ast.Call) and isinstance(_par.func, ast.Name) and _par.func.id in ("ord", "int"):
                        continue
                    bad_ord.add(_n.id)
            self.unicode_ord_vars -= bad_ord
        self.pystr_local_vars = set()
        self.pystr_unmutated_locals = set()
        if self.pystr_list_arg_names:
            _pystr_assign_counts: Dict[str, int] = {}
            for _st in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
                if isinstance(_st, (ast.AnnAssign, ast.Assign)):
                    _tlist = [_st.target] if isinstance(_st, ast.AnnAssign) else _st.targets
                    for _t in _tlist:
                        if isinstance(_t, ast.Name):
                            _pystr_assign_counts[_t.id] = _pystr_assign_counts.get(_t.id, 0) + 1
                elif isinstance(_st, ast.AugAssign) and isinstance(_st.target, ast.Name):
                    _pystr_assign_counts[_st.target.id] = _pystr_assign_counts.get(_st.target.id, 0) + 2
                if (
                    isinstance(_st, (ast.AnnAssign, ast.Assign))
                    and isinstance(_st.value, ast.Subscript)
                    and isinstance(_st.value.value, ast.Name)
                    and _st.value.value.id in self.pystr_list_arg_names
                    and not isinstance(_st.value.slice, ast.Slice)
                ):
                    _tn = _st.target.id if isinstance(_st, ast.AnnAssign) else (
                        _st.targets[0].id if len(_st.targets) == 1 and isinstance(_st.targets[0], ast.Name) else None
                    )
                    if _tn is not None:
                        self.pystr_local_vars.add(_tn)
            self.pystr_unmutated_locals = {
                _tn for _tn in self.pystr_local_vars if _pystr_assign_counts.get(_tn, 0) == 1
            }
        self.static_tuple_lists = _opt_analysis.collect_static_tuple_lists(func_def)
        self.static_tuple_lens = {k: v[1] for k, v in self.static_tuple_lists.items()}
        self.compact_u8_static_tuples = {}
        self.guarded_ascii_digits = set()
        self.param_names = {name for name, _, _, _ in args}
        raw_fixed_stacks = _opt_analysis.collect_fixed_stack_lists(func_def, self.param_names)
        self.fixed_stack_lists = {
            k: v for k, v in raw_fixed_stacks.items()
            if k not in self.static_tuple_lists and k not in self.reused_list_vars and k not in self.stack_reused_lists
        }
        self.pure_int_vars, self.int_intervals = _opt_analysis.analyze_int_intervals(
            func_def, args, self.static_tuple_lists
        )
        (
            self.ro_seqs,
            self.seq_len_vars,
            self.fixed_seq_lens,
            self.eq_len_groups,
            self.plus_len_seqs,
        ) = _opt_analysis.analyze_bounds_context(
            func_def, args, self.active_ptr_lens, self.static_tuple_lists, self.pure_int_vars, self.int_intervals
        )
        for _lv, _lseqs in self.seq_len_vars.items():
            for _ls in _lseqs:
                if _ls in self.fixed_seq_lens and _lv in self.pure_int_vars:
                    _fc = self.fixed_seq_lens[_ls]
                    self.int_intervals[_lv] = (_fc, _fc)
                    break
        self.always_nonneg = {
            v for v in self.pure_int_vars
            if self.int_intervals.get(v, (None, None))[0] is not None
            and self.int_intervals[v][0] >= 0  # type: ignore[operator]
        }
        for _up in self.unicode_ptr_vars:
            self.ro_seqs.add(_up)
        for _bsv in self.byte_stream_vars:
            self.ro_seqs.add(_bsv)
        self.bound_facts = {}
        self.var_min_val = {}
        self.seq_min_lens = {}
        self.cse_ord_map = {}
        self._proven_safe_int_depth = 0
        self._tmp_counter = 0
        self.ptr_np_call_exprs = {}
        self.dp_plan = None
        self.dp_stack_mode = False
        self.dp_stack_size = 128
        self.dp_ascii_ptrs = {}
        self.dp_sv_pystr_map = {}
        self.dp_swap_loops = {}
        self.dp_bound_code = ""
        _for_cands: Set[int] = set()
        _for_tgts: Dict[str, int] = {}
        _unsafe_elem: Set[str] = set()
        def _walk_elem_loops(nd: ast.AST, active: Set[str]) -> None:
            if isinstance(nd, ast.For):
                _walk_elem_loops(nd.iter, active)
                if isinstance(nd.target, ast.Name):
                    _tnms = [nd.target.id]
                elif isinstance(nd.target, (ast.Tuple, ast.List)) and all(isinstance(el, ast.Name) for el in nd.target.elts):
                    _tnms = [el.id for el in nd.target.elts]  # type: ignore[attr-defined]
                else:
                    _tnms = []
                if _tnms:
                    for _tnm in _tnms:
                        if _tnm in active:
                            _unsafe_elem.add(_tnm)
                        _for_tgts.setdefault(_tnm, 0)
                        _for_tgts[_tnm] += 1
                    _for_cands.add(id(nd))
                    _sub_active = active | set(_tnms)
                else:
                    _walk_elem_loops(nd.target, active)
                    _sub_active = active
                for _sb in nd.body:
                    _walk_elem_loops(_sb, _sub_active)
                for _se in nd.orelse:
                    _walk_elem_loops(_se, active)
                return
            if isinstance(nd, ast.Name) and nd.id not in active:
                _unsafe_elem.add(nd.id)
                return
            for _ch in ast.iter_child_nodes(nd):
                _walk_elem_loops(_ch, active)
        for _bs in func_def.body:
            _walk_elem_loops(_bs, set())
        self.safe_elem_for_ids = {
            id(nd)
            for nd in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))
            if isinstance(nd, ast.For)
            and id(nd) in _for_cands
            and (
                (isinstance(nd.target, ast.Name) and nd.target.id not in _unsafe_elem)
                or (
                    isinstance(nd.target, (ast.Tuple, ast.List))
                    and all(isinstance(el, ast.Name) and el.id not in _unsafe_elem for el in nd.target.elts)
                )
            )
        }
        self.dp_ptr_pool = None
        self.dp_ptr_base = None
        self.dp_ptr_slots = {}
        self._last_simd_emitted = False
        # The existing provenance prefix excludes every source name.
        self._list_rhs_prefix = self.return_origins[func_def.name].prefix + "_list_rhs"
        self.borrowed_names = set()
        self.param_strview_vars = set()
        self.param_strview_list_vars = set()

        sig_args: List[str] = []
        body_prep: List[str] = []

        for idx, (name, py_type, mojo_type, elem_type) in enumerate(args):
            self.scopes[0].add(name)
            self.var_types[name] = mojo_type
            if ptr_coll_names and name in ptr_coll_names:
                inner_mojo = "Int" if elem_type == "int" else "Float64"
                sig_args.append(f"{name}: UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]")
                sig_args.append(f"{ptr_coll_names[name]}: Int")
                if self.active_ptr_strides and name in self.active_ptr_strides:
                    sig_args.append(f"{self.active_ptr_strides[name]}: Int")
                sig_args.append(f"_np_{name}: Bool")
                self.var_types[name] = f"UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]"
            elif name in self.unicode_ptr_vars:
                sig_args.append(f"{name}: PyObjectPtr")
                self.borrowed_names.add(name)
                self.var_types[name] = "_PyUnicodePtr"
                body_prep.extend([
                    f"    var _ukind_{name}: Int = 0",
                    f"    var _dummy_u8_{name}: UInt8 = 0",
                    f"    var _udata_{name} = Pointer(to=_dummy_u8_{name}).unsafe_bitcast[UnsafePointer[UInt8, ImmUntrackedOrigin]]()[]",
                    f"    var _py_len_{name}: Int = _capi_init_unicode_uptr({name}, _hl_uraw, _ukind_{name}, _udata_{name})",
                ])
            elif name in self.byte_stream_vars:
                sig_args.append(f"{name}: _ByteSpan")
                self.borrowed_names.add(name)
                self.var_types[name] = "_ByteSpan"
            elif idx in fn_pystr_list_params and elem_type == "str":
                sig_args.append(f"{name}: List[_PyStr]")
                self.borrowed_names.add(name)
                self.var_types[name] = "List[_PyStr]"
            elif idx in fn_strview_list_params and elem_type == "str":
                self.param_strview_list_vars.add(name)
                sig_args.append(f"{name}: _PyListStrView")
                self.borrowed_names.add(name)
                self.var_types[name] = "_PyListStrView"
            elif idx in fn_strview_params and mojo_type == "String":
                self.param_strview_vars.add(name)
                sig_args.append(f"{name}: _StrView")
                self.borrowed_names.add(name)
                self.var_types[name] = "_StrView"
            elif (idx in fn_pystr_params or name in subscripted_args) and mojo_type == "String":
                if name in reassigned_vars:
                    sig_args.append(f"_arg_{name}: _PyStr")
                    body_prep.append(f"    var {name}: _PyStr = _arg_{name}.copy()")
                else:
                    sig_args.append(f"{name}: _PyStr")
                    self.borrowed_names.add(name)
                self.var_types[name] = "_PyStr"
            elif name in reassigned_vars:
                sig_args.append(f"_arg_{name}: {mojo_type}")
                if elem_type is not None:
                    body_prep.append(f"    var {name}: {mojo_type} = _arg_{name}.copy()")
                else:
                    body_prep.append(f"    var {name}: {mojo_type} = _arg_{name}")
            else:
                sig_args.append(f"{name}: {mojo_type}")
                self.borrowed_names.add(name)

        self.indent_level = 1
        self.safe_local_strview_vars = self._collect_safe_local_strviews(func_def, self.param_strview_vars, self.param_strview_list_vars)
        if self.origin_plan is not None:
            for name, tag in self.origin_plan.tags.items():
                initial = self.origin_plan.arguments.get(name, -1)
                body_prep.append(f"    var {tag}: Int = {initial}")
                body_prep.append(f"    var {self.origin_plan.slots[name]}: Int = -1")
        if self.ptr_np_tracking:
            for vname in sorted(self.ptr_np_vars):
                body_prep.append(f"    var {self.ptr_np_prefix}{vname}: Bool = False")
        body_lines = list(body_prep)
        dp_plan = None if (self.active_ptr_lens or self.slice_list_ret_var) else _opt_analysis.analyze_fixed_dp_lists(func_def)
        if dp_plan is not None:
            self.dp_plan = dp_plan
            self.dp_swap_loops = dp_plan["swap_loops"]
            self.dp_bound_code = self.visit_expr(dp_plan["bound_expr"])

        if dp_plan is not None and dp_plan["stack_safe"]:
            min_decl = min(dp_plan["decl_indices"])
            for s_idx in range(min_decl):
                body_lines.append(self.visit_stmt(func_def.body[s_idx]))
            bnd_tmp = self._next_tmp("_dp_bnd")
            m_tmp = self._next_tmp("_dp_m")
            m_code = self.visit_expr(dp_plan["outer_row_bound"])
            body_lines.append(f"    var {bnd_tmp}: Int = {self.dp_bound_code}")
            body_lines.append(f"    var {m_tmp}: Int = {m_code}")
            self.dp_bound_code = bnd_tmp

            # Detect immutable _PyStr parameters used solely for len() and ord/char compares in body[min_decl:]
            tail_mod = ast.Module(body=func_def.body[min_decl:], type_ignores=[])
            tail_parents: Dict[int, ast.AST] = {}
            for _p in _opt_analysis.fast_walk(tail_mod):
                for _c in ast.iter_child_nodes(_p):
                    tail_parents[id(_c)] = _p
            mutated_tail = set()
            for _st in func_def.body[min_decl:]:
                mutated_tail |= _opt_analysis.collect_assigned_names(_st)
            dp_ascii_params: List[str] = []
            for _pname, _, _, _ in args:
                if self.var_types.get(_pname) not in ("_PyStr", "_StrView") or _pname in mutated_tail:
                    continue
                _p_ok = True
                _has_sub = False
                for _n in _opt_analysis.fast_walk(tail_mod):
                    if isinstance(_n, ast.Name) and _n.id == _pname and isinstance(_n.ctx, ast.Load):
                        _par = tail_parents.get(id(_n))
                        if isinstance(_par, ast.Call) and isinstance(_par.func, ast.Name) and _par.func.id == "len" and _par.args == [_n]:
                            continue
                        if isinstance(_par, ast.Subscript) and _par.value is _n and not isinstance(_par.slice, ast.Slice):
                            _has_sub = True
                            _spar = tail_parents.get(id(_par))
                            if isinstance(_spar, ast.Compare):
                                continue
                            if isinstance(_spar, ast.Call) and isinstance(_spar.func, ast.Name) and _spar.func.id in ("ord", "int") and _spar.args == [_par]:
                                continue
                            if (
                                isinstance(_spar, (ast.AnnAssign, ast.Assign))
                                and (
                                    (isinstance(_spar, ast.AnnAssign) and isinstance(_spar.target, ast.Name) and _spar.target.id in self.codepoint_vars)
                                    or (isinstance(_spar, ast.Assign) and len(_spar.targets) == 1 and isinstance(_spar.targets[0], ast.Name) and _spar.targets[0].id in self.codepoint_vars)
                                )
                            ):
                                _tgt_name = _spar.target.id if isinstance(_spar, ast.AnnAssign) else _spar.targets[0].id
                                # Ensure _tgt_name in tail_mod is only used in Compare or ord/int (never += String concat)
                                for _cn in _opt_analysis.fast_walk(tail_mod):
                                    if isinstance(_cn, ast.Name) and _cn.id == _tgt_name and isinstance(_cn.ctx, ast.Load):
                                        _cpar = tail_parents.get(id(_cn))
                                        if not (
                                            isinstance(_cpar, ast.Compare)
                                            or (isinstance(_cpar, ast.Call) and isinstance(_cpar.func, ast.Name) and _cpar.func.id in ("ord", "int"))
                                        ):
                                            _p_ok = False
                                            break
                                if _p_ok:
                                    continue
                        _p_ok = False
                        break
                if _p_ok and _has_sub:
                    dp_ascii_params.append(_pname)

            snap_scopes = [set(s) for s in self.scopes]
            snap_vt = dict(self.var_types)
            snap_st_lens = dict(self.static_tuple_lens)
            snap_ro = set(self.ro_seqs)
            snap_bounds = self._snapshot_bounds()

            def _emit_dp_body(stack_sz: int, use_ascii: bool) -> None:
                self.scopes = [set(s) for s in snap_scopes]
                self.var_types = dict(snap_vt)
                self.static_tuple_lens = dict(snap_st_lens)
                self.ro_seqs = set(snap_ro)
                self._restore_bounds(snap_bounds)
                self.dp_stack_mode = True
                self.dp_stack_size = stack_sz
                self.dp_ascii_ptrs = {p: f"_dp_aptr_{p}_{stack_sz}" for p in dp_ascii_params} if use_ascii else {}
                dp_lvs = sorted(self.dp_plan["list_vars"]) if self.dp_plan is not None else []
                if dp_lvs:
                    sfx = "a" if use_ascii else "u"
                    base_name = f"_dp_base_{stack_sz}_{sfx}"
                    total_slots = len(dp_lvs) * stack_sz
                    body_lines.append(f"{self.indent()}var {base_name} = stack_allocation[{total_slots}, Int]()")
                    dp_init_idx = self.dp_plan.get("init_loop_idx", -1) if self.dp_plan is not None else -1
                    dp_init_full = False
                    if dp_init_idx >= min_decl and dp_init_idx < len(func_def.body):
                        init_st = func_def.body[dp_init_idx]
                        dp_lv_set = set(dp_lvs)
                        pre_clean = all(
                            isinstance(pst, (ast.Assign, ast.AnnAssign))
                            and not any(
                                isinstance(n, ast.Name) and n.id in dp_lv_set and isinstance(n.ctx, ast.Load)
                                for n in _opt_analysis.fast_walk(pst)
                            )
                            for pst in func_def.body[min_decl:dp_init_idx]
                        )
                        if (
                            pre_clean
                            and isinstance(init_st, ast.For)
                            and not init_st.orelse
                            and isinstance(init_st.target, ast.Name)
                            and len(init_st.body) >= len(dp_lvs)
                        ):
                            app_lvs: Set[str] = set()
                            init_body_ok = True
                            for b_st in init_st.body:
                                if (
                                    isinstance(b_st, ast.Expr)
                                    and isinstance(b_st.value, ast.Call)
                                    and isinstance(b_st.value.func, ast.Attribute)
                                    and b_st.value.func.attr == "append"
                                    and not b_st.value.keywords
                                    and len(b_st.value.args) == 1
                                    and isinstance(b_st.value.func.value, ast.Name)
                                    and b_st.value.func.value.id in dp_lv_set
                                    and not any(
                                        isinstance(n, ast.Name) and n.id in dp_lv_set
                                        for n in _opt_analysis.fast_walk(b_st.value.args[0])
                                    )
                                ):
                                    app_lvs.add(b_st.value.func.value.id)
                                else:
                                    init_body_ok = False
                                    break
                            if init_body_ok and app_lvs == dp_lv_set:
                                dp_init_full = True
                    if not dp_init_full:
                        body_lines.append(f"{self.indent()}for _dp_zi_{stack_sz}_{sfx} in range({total_slots}):")
                        body_lines.append(f"{self.indent()}    {base_name}[unsafe_offset=_dp_zi_{stack_sz}_{sfx}] = 0")
                    self.dp_ptr_pool = None
                    self.dp_ptr_base = base_name
                    self.dp_ptr_slots = {lv: i for i, lv in enumerate(dp_lvs)}
                else:
                    self.dp_ptr_pool = None
                    self.dp_ptr_base = None
                    self.dp_ptr_slots = {}
                if use_ascii:
                    for p in dp_ascii_params:
                        _aptr_e = f"{p}._ptr" if self.var_types.get(p) == "_StrView" else f"{p}._ext_ptr.unsafe_value()"
                        body_lines.append(f"{self.indent()}var _dp_aptr_{p}_{stack_sz} = {_aptr_e}")
                else:
                    for p in dp_ascii_params:
                        if self.var_types.get(p) == "_StrView":
                            body_lines.append(f"{self.indent()}var _dp_ps_{p}_{stack_sz} = _PyStr({p}._ptr, {p}._blen, {p}._cplen)")
                            self.dp_sv_pystr_map[p] = f"_dp_ps_{p}_{stack_sz}"
                self._proven_safe_int_depth += 1
                try:
                    for s_idx in range(min_decl, len(func_def.body)):
                        body_lines.append(self.visit_stmt(func_def.body[s_idx]))
                finally:
                    self._proven_safe_int_depth -= 1
                    self.dp_ascii_ptrs = {}
                    self.dp_sv_pystr_map = {}
                    self.dp_stack_mode = False
                    self.dp_stack_size = 128
                    self.dp_ptr_pool = None
                    self.dp_ptr_base = None
                    self.dp_ptr_slots = {}

            for _tier_i, _stack_sz in enumerate((32, 128)):
                _kw = "if" if _tier_i == 0 else "elif"
                body_lines.append(f"    {_kw} ({bnd_tmp} > 0) and ({bnd_tmp} <= {_stack_sz}) and ({m_tmp} < 1000000000):")
                self.indent_level += 1
                if dp_ascii_params:
                    _cond_parts = [
                        f"({p}._blen == {p}._cplen)" if self.var_types.get(p) == "_StrView" else f"{p}._is_ascii and Bool({p}._ext_ptr)"
                        for p in dp_ascii_params
                    ]
                    body_lines.append(f"{self.indent()}if {' and '.join(_cond_parts)}:")
                    self.indent_level += 1
                    _emit_dp_body(_stack_sz, True)
                    self.indent_level -= 1
                    body_lines.append(f"{self.indent()}else:")
                    self.indent_level += 1
                    _emit_dp_body(_stack_sz, False)
                    self.indent_level -= 1
                else:
                    _emit_dp_body(_stack_sz, False)
                self.indent_level -= 1

            self.scopes = [set(s) for s in snap_scopes]
            self.var_types = dict(snap_vt)
            self.static_tuple_lens = dict(snap_st_lens)
            self.ro_seqs = set(snap_ro)
            self._restore_bounds(snap_bounds)

            body_lines.append("    else:")
            self.indent_level += 1
            for p in dp_ascii_params:
                if self.var_types.get(p) == "_StrView":
                    body_lines.append(f"{self.indent()}var _dp_ps_{p}_fb = _PyStr({p}._ptr, {p}._blen, {p}._cplen)")
                    self.dp_sv_pystr_map[p] = f"_dp_ps_{p}_fb"
            try:
                for s_idx in range(min_decl, len(func_def.body)):
                    body_lines.append(self.visit_stmt(func_def.body[s_idx]))
            finally:
                self.dp_sv_pystr_map = {}
            self.indent_level -= 1
        else:
            if bounded_guard is not None:
                slow_callee, b_int_params, b_seq_params, b_safe_ops, b_nonneg_slices, b_limit = bounded_guard
                g_conds: List[str] = []
                for bp in b_int_params:
                    bname = f"_arg_{bp}" if bp in reassigned_vars else bp
                    g_conds.append(f"({bname} < -{b_limit}) or ({bname} > {b_limit})")
                for bs_n in b_seq_params:
                    if bs_n in self.unicode_ptr_vars:
                        g_conds.append(f"(_py_len_{bs_n} > {b_limit})")
                    elif bs_n in self.byte_stream_vars:
                        g_conds.append(f"({bs_n}._len > {b_limit})")
                    else:
                        g_conds.append(f"(_len({bs_n}) > {b_limit})")
                fwd_names = [sa.split(":")[0].strip() for sa in sig_args]
                if self.unicode_ptr_vars:
                    fwd_names.append("_hl_uraw")
                if self.slice_list_ret_var is not None:
                    fwd_names.append("_hl_mat")
                if self.direct_ascii_fn_param:
                    fwd_names.append("_hl_ascii_fn")
                if g_conds:
                    body_lines.append(f"    if ({' or '.join(g_conds)}):")
                    body_lines.append(f"        return {slow_callee}({', '.join(fwd_names)})")
                self.bounded_safe_binops = b_safe_ops
                self.bounded_nonneg_slices = b_nonneg_slices
            self.bounded_inbounds_slices = bounded_inbounds or set()
            self.bounded_exact_slices = bounded_exact_slices or set()
            try:
                body_lines.extend(self._emit_stmt_block(func_def.body))
            finally:
                self.bounded_safe_binops = set()
                self.bounded_nonneg_slices = set()
                self.bounded_exact_slices = set()
                self.bounded_inbounds_slices = set()
        if self.unicode_ptr_vars:
            sig_args.append("_hl_uraw: Int = 0")
        if self.slice_list_ret_var is not None:
            sig_args.append("_hl_mat: Int = 0")
        if self.direct_ascii_fn_param:
            sig_args.append("_hl_ascii_fn: Int = 0")
        return sig_args, "\n".join(body_lines)

    def transpile_function_components(self, func_def: ast.FunctionDef, is_helper: bool = False) -> Tuple[str, str, str]:
        """
        Transpiles a single FunctionDef.
        Returns:
            export_registration: e.g. 'm.def_function[name]("name")'
            c_abi_wrapper: wrapper function callable from Python
            native_function: native compiled implementation
        """
        self._in_restricted_fn = func_def.name in self.restricted_funcs
        # 1. Validate argument types and reserved Mojo identifiers
        args = []
        for arg in func_def.args.args:
            arg_name = arg.arg
            if arg_name in MOJO_PARAM_KEYWORDS:
                raise ASTTranspileError(f"Parameter name '{arg_name}' conflicts with a Mojo reserved keyword")
            if not arg.annotation:
                raise ASTTranspileError(f"Argument '{arg_name}' must have explicit type annotation (e.g. int, float, list[float])")
            py_type, mojo_type, elem_type = parse_type_annotation(arg.annotation)
            args.append((arg_name, py_type, mojo_type, elem_type))
        for n in _opt_analysis.fast_walk(func_def):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in MOJO_RESERVED_IDENTIFIERS:
                raise ASTTranspileError(f"Variable name '{n.id}' conflicts with a Mojo reserved keyword")

        # 2. Validate return type
        if not func_def.returns:
            raise ASTTranspileError(f"Function '{func_def.name}' must have explicit return type annotation")
        if is_helper:
            _hlt = parse_local_tuple_type(func_def.returns)
            if _hlt is not None:
                ret_py_type, ret_mojo_type, ret_elem_type = _hlt
            else:
                ret_py_type, ret_mojo_type, ret_elem_type = parse_type_annotation(func_def.returns)
        else:
            ret_py_type, ret_mojo_type, ret_elem_type = parse_type_annotation(func_def.returns)
        self.ret_mojo_type = ret_mojo_type
        self.ret_elem_type = ret_elem_type

        # 2b. Analyze subscripted str arguments and reassigned/mutated variables
        subscripted_args = set()
        for arg in func_def.args.args:
            arg_name = arg.arg
            if any(isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == arg_name for n in _opt_analysis.fast_walk(func_def)):
                subscripted_args.add(arg_name)
        reassigned_vars = _collect_reassigned_vars(func_def)

        # 3. Transpile standard native implementation (with bounded-int fast path if proven)
        fn_st_lists = _opt_analysis.collect_static_tuple_lists(func_def)
        fn_exact_slices: Set[Tuple[int, int]] = set()
        fn_param_limit: List[int] = []
        bounded_info = _opt_analysis.prove_bounded_int_ops(
            func_def, args, fn_st_lists, out_exact_slices=fn_exact_slices, out_param_limit=fn_param_limit
        )
        b_param_limit = fn_param_limit[0] if fn_param_limit else (1 << 40)
        plan_pre = self.return_origins.get(func_def.name)
        fn_slice_list_str_pre = plan_pre.slice_list_str if plan_pre is not None else None
        has_tagged_pre = plan_pre is not None and bool(plan_pre.scalar and plan_pre.returned)
        has_bb_ret = (
            ret_mojo_type == "String"
            and func_def.name not in self.called_funcs
            and fn_slice_list_str_pre is None
            and not (plan_pre is not None and plan_pre.reason)
            and self._has_direct_bytebuf_return(func_def)
        )
        use_direct_pystr_native = bool(has_bb_ret and not has_tagged_pre)
        fn_bs_pre = self.byte_stream_plans.get(func_def.name)
        _has_compact_ascii_str0 = bool(
            len(args) == 1
            and args[0][1] == "str"
            and args[0][2] in ("String", "_ByteSpan")
            and args[0][3] is None
            and func_def.name not in self.called_funcs
            and fn_bs_pre is not None
            and fn_bs_pre.get("str_param") == args[0][0]
        )
        _ascii_bb_safe = bool(has_bb_ret and _has_compact_ascii_str0 and self._is_ascii_only_bytebuf_fn(func_def))
        is_str_kernel = bool(self.byte_stream_plans.get(func_def.name) is not None)
        _st_list_nodes = sum(sum(1 for _ in _opt_analysis.fast_walk(lst)) for _, _, lst in fn_st_lists.values())
        is_small_helper = (
            func_def.name in self.called_funcs
            and (sum(1 for _ in _opt_analysis.fast_walk(func_def)) - _st_list_nodes) <= 120
        )
        slow_native_code = ""
        self.direct_pystr_ret = use_direct_pystr_native
        self.direct_ascii_fn_param = bool(use_direct_pystr_native and _ascii_bb_safe)
        try:
            if bounded_info is not None:
                b_int_params, b_seq_params, b_safe_ops, b_nonneg_slices = bounded_info
                slow_fn_name = f"_native_{func_def.name}_slow"
                self._in_slow_clone = True
                try:
                    slow_args, slow_body = self._transpile_body(copy.deepcopy(func_def), args, subscripted_args, reassigned_vars)
                finally:
                    self._in_slow_clone = False
                native_args, body_code = self._transpile_body(
                    copy.deepcopy(func_def),
                    args,
                    subscripted_args,
                    reassigned_vars,
                    bounded_guard=(slow_fn_name, b_int_params, b_seq_params, b_safe_ops, b_nonneg_slices, b_param_limit),
                    bounded_exact_slices=fn_exact_slices,
                )
                _slow_ret_t = "PyObjectPtr" if ((plan_pre is not None and plan_pre.slice_list_str is not None) or use_direct_pystr_native) else ret_mojo_type
                slow_native_code = f"""@no_inline
def {slow_fn_name}({", ".join(slow_args)}) raises -> {_slow_ret_t}:
{slow_body}

"""
            else:
                native_args, body_code = self._transpile_body(copy.deepcopy(func_def), args, subscripted_args, reassigned_vars)
        finally:
            self.direct_pystr_ret = False
            self.direct_ascii_fn_param = False

        safe_coll_args = [
            (name, py_type, mojo_type, elem_type, i)
            for i, (name, py_type, mojo_type, elem_type) in enumerate(args)
            if elem_type in ("float", "int") and _is_ptr_safe_arg(func_def, name)
        ]
        plan = self.return_origins.get(func_def.name)
        coll_indices = {i for _, _, _, _, i in safe_coll_args}
        returns_coll = plan is not None and bool(plan.returned & coll_indices)
        safe_coll_set = {nm for nm, _, _, _, _ in safe_coll_args}
        has_loop_for_ptr = (
            any(isinstance(n, (ast.For, ast.While, ast.comprehension)) for n in _opt_analysis.fast_walk(func_def))
            or any(
                isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and n.func.id in ("sum", "any", "all")
                and not n.keywords
                and any(isinstance(a, ast.Name) and a.id in safe_coll_set for a in n.args)
                for n in _opt_analysis.fast_walk(func_def)
            )
        )
        ptr_buf_only = bool(
            plan is not None
            and plan.reason
            and getattr(plan, "ptr_buffer_only", False)
            and getattr(plan, "ptr_buf_req_ids", set()) <= coll_indices
        )
        can_use_ptr = (
            bool(safe_coll_args)
            and ret_elem_type is None
            and ret_mojo_type in ("Float64", "Int", "Bool")
            and (plan is None or not plan.reason or ptr_buf_only)
            and (not returns_coll or (bool(plan is not None and plan.scalar) and has_loop_for_ptr))
        )
        if can_use_ptr and len(args) == 1 and len(safe_coll_args) == 1:
            self.ptr_single_arg_funcs[func_def.name] = "Float64" if safe_coll_args[0][3] == "float" else "Int"
        safe_ptr_names = {name: f"_len_{name}" for name, _, _, _, _ in safe_coll_args} if can_use_ptr else {}
        safe_ptr_strides = {name: f"_stride_{name}" for name, _, _, _, _ in safe_coll_args} if can_use_ptr else {}
        can_allow_writable_strided = bool(
            can_use_ptr
            and all(elem_type is None or name in safe_ptr_names for name, _, _, elem_type in args)
        )
        if can_allow_writable_strided:
            self.writable_strided_funcs.add(func_def.name)
        np_ptr_unsafe = _np_ptr_has_unsafe_ops(func_def, set(safe_ptr_names.keys()), self.known_funcs, plan) if can_use_ptr else False
        ptr_native_code = ""
        if can_use_ptr:
            use_origin_on_ptr = plan is not None and bool(plan.scalar and (plan.returned or ptr_buf_only))
            if use_origin_on_ptr:
                self.origin_plan = plan
            self.ptr_buffer_safe_mode = ptr_buf_only
            ptr_l_bounds = self.helper_list_bounds.get(func_def.name)
            ptr_inbounds: Set[Tuple[str, int, int]] = set()
            ptr_b_info = _opt_analysis.prove_bounded_int_ops(
                func_def,
                args,
                fn_st_lists,
                list_elem_bounds=ptr_l_bounds,
                out_inbounds_slices=ptr_inbounds,
                allow_zero_int_params=True,
            )
            ptr_b_guard = None
            ptr_ib_arg: Optional[Set[Tuple[str, int, int]]] = None
            if ptr_b_info is not None and not ptr_b_info[0] and not ptr_b_info[1]:
                ptr_b_guard = ("", [], [], ptr_b_info[2], ptr_b_info[3], 1 << 40)
                ptr_ib_arg = ptr_inbounds
            self._ptr_uses_vmath = False
            self._ptr_may_return_np = False
            self._ptr_ret_np_exprs = []
            _saved_np_pfx = f"{plan.prefix}_np_" if plan is not None else "_hotloop_np_"
            try:
                ptr_args_def, ptr_body_code = self._transpile_body(
                    copy.deepcopy(func_def),
                    args,
                    subscripted_args,
                    reassigned_vars,
                    safe_ptr_names,
                    bounded_guard=ptr_b_guard,
                    bounded_inbounds=ptr_ib_arg,
                )
            finally:
                self.origin_plan = None
                self.ptr_buffer_safe_mode = False
                self.ptr_np_tracking = False
                self.ptr_np_prefix = ""
                self.ptr_np_vars = set()

            def _compute_ptr_may_np(body_src: str, ret_exprs: List[str]) -> bool:
                if not ret_exprs:
                    return False
                _tainted_np: Set[str] = {f"_np_{bn}" for bn in safe_ptr_names}
                _np_assigns: List[Tuple[str, str]] = []
                for _pl in body_src.splitlines():
                    _pls = _pl.strip()
                    if _saved_np_pfx in _pls and " = " in _pls:
                        _lhs_s, _rhs_s = _pls.split(" = ", 1)
                        if _lhs_s.startswith("var "):
                            _lhs_s = _lhs_s[4:].split(":", 1)[0].strip()
                        if _lhs_s.startswith(_saved_np_pfx):
                            _np_assigns.append((_lhs_s, _rhs_s))
                _np_ch = True
                while _np_ch:
                    _np_ch = False
                    for _lnm, _rex in _np_assigns:
                        if _lnm not in _tainted_np and _rex != "False":
                            _toks = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", _rex))
                            if "True" in _toks or (_toks & _tainted_np):
                                _tainted_np.add(_lnm)
                                _np_ch = True
                return any(
                    _rnp != "False"
                    and (
                        "True" in set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", _rnp))
                        or bool(set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", _rnp)) & _tainted_np)
                    )
                    for _rnp in ret_exprs
                )

            _ptr_may_np_1 = _compute_ptr_may_np(ptr_body_code, self._ptr_ret_np_exprs)
            _ptr_vmath_1 = self._ptr_uses_vmath
            if _ptr_vmath_1:
                ptr_args_def.append("_hl_vmath_ptr: Int = 0")
            _RAISE_MARKERS = (
                "raise ", "_checked_", "_raise_", "_capi_", "_py_int", "_py_ord", "_py_chr",
                "_str_", "String", "_PyStr", "_ByteBuf", ".get_cp(", ".get_ord(",
                ".slice_step(", ".to_pyobject_ptr(", "_unqualified_math", "PythonObject", "_hl_mat",
                "_py_ptr_contains_float", "_py_list_contains_float", "_py_sptr_contains_float",
                "_py_ptr_index_", "_py_sptr_index_", "_py_list_index_", "_py_dict_",
                "_py_cps_rindex", "_utf8_index_raw", "_utf8_rindex_raw",
            )
            _no_raise_markers = not any(m in ptr_body_code for m in _RAISE_MARKERS)
            _called_mods = re.findall(r"\b(_(?:ptr|native)_[A-Za-z0-9_]+)\s*\(", ptr_body_code)
            _no_raise_calls = all(cm in self.nonraising_ptr_funcs for cm in _called_mods)
            _raises_kw = "" if (_no_raise_markers and _no_raise_calls) else " raises"
            if _raises_kw == "":
                self.nonraising_ptr_funcs.add(f"_ptr_{func_def.name}")
            _ptr_deco = "@always_inline\n" if is_small_helper else ""
            ptr_native_code = f"""{_ptr_deco}def _ptr_{func_def.name}({", ".join(ptr_args_def)}){_raises_kw} -> Tuple[{ret_mojo_type}, Int, Int, Bool]:
{ptr_body_code}"""

            if use_origin_on_ptr:
                self.origin_plan = plan
            self.ptr_buffer_safe_mode = ptr_buf_only
            self._ptr_uses_vmath = False
            self._ptr_ret_np_exprs = []
            try:
                sptr_args_def, sptr_body_code = self._transpile_body(
                    copy.deepcopy(func_def),
                    args,
                    subscripted_args,
                    reassigned_vars,
                    safe_ptr_names,
                    ptr_coll_strides=safe_ptr_strides,
                    bounded_guard=ptr_b_guard,
                    bounded_inbounds=ptr_ib_arg,
                )
            finally:
                self.origin_plan = None
                self.ptr_buffer_safe_mode = False
                self.ptr_np_tracking = False
                self.ptr_np_prefix = ""
                self.ptr_np_vars = set()
            _ptr_may_np_2 = _compute_ptr_may_np(sptr_body_code, self._ptr_ret_np_exprs)
            self._ptr_may_return_np = _ptr_may_np_1 or _ptr_may_np_2
            _sptr_vmath_2 = self._ptr_uses_vmath
            if _sptr_vmath_2:
                sptr_args_def.append("_hl_vmath_ptr: Int = 0")
            self._ptr_uses_vmath = _ptr_vmath_1
            self._sptr_uses_vmath = _sptr_vmath_2
            _sptr_no_raise_m = not any(m in sptr_body_code for m in _RAISE_MARKERS)
            _sptr_called = re.findall(r"\b(_(?:ptr|sptr|native)_[A-Za-z0-9_]+)\s*\(", sptr_body_code)
            _sptr_no_raise_c = all(cm in self.nonraising_ptr_funcs for cm in _sptr_called)
            _sptr_raises_kw = "" if (_sptr_no_raise_m and _sptr_no_raise_c) else " raises"
            if _sptr_raises_kw == "":
                self.nonraising_ptr_funcs.add(f"_sptr_{func_def.name}")
            ptr_native_code += f"""\n\ndef _sptr_{func_def.name}({", ".join(sptr_args_def)}){_sptr_raises_kw} -> Tuple[{ret_mojo_type}, Int, Int, Bool]:
{sptr_body_code}"""

        context_name = self.return_origins[func_def.name].prefix + "_context"
        wrapper_args_def = ", ".join([f"{context_name}: PythonObject", *[f"arg{i}: PythonObject" for i in range(len(args))]])

        fn_pystr_params = self.func_pystr_params.get(func_def.name, set())
        fn_pystr_list_params = self.func_pystr_list_params.get(func_def.name, set())
        fn_strview_params = self.func_strview_params.get(func_def.name, set())
        fn_strview_list_params = self.func_strview_list_params.get(func_def.name, set())
        fn_slice_list_str = plan.slice_list_str if plan is not None else None
        fn_unicode_ptr_names = set(fn_slice_list_str[1]) if fn_slice_list_str is not None else set()
        if (
            not can_use_ptr
            and fn_slice_list_str is None
            and func_def.name not in self.called_funcs
        ):
            _bs_c = self.byte_stream_plans.get(func_def.name)
            _excl_c = {_bs_c["str_param"]} if _bs_c is not None else set()
            fn_unicode_ptr_names |= self._collect_ro_unicode_ptr_params(func_def, args, _excl_c)
        fn_bs_plan = self.byte_stream_plans.get(func_def.name)
        fn_byte_stream_names = {fn_bs_plan["str_param"]} if (fn_bs_plan is not None and fn_slice_list_str is None) else set()

        def _build_legacy_list_unbox(idx: int, name: str, mojo_type: str, elem_type: str, indent: str) -> str:
            if idx in fn_strview_list_params and elem_type == "str":
                return f"{indent}var {name} = _capi_unbox_strview_list_fb(_input{idx})"
            inner_mojo = "Float64" if elem_type == "float" else ("Int" if elem_type == "int" else ("String" if elem_type == "str" else "Bool"))
            is_ps_list = idx in fn_pystr_list_params and elem_type == "str"
            use_mojo_type = "List[_PyStr]" if is_ps_list else mojo_type
            conv = f"_PyStr(String(py=_input{idx}[_i]))" if is_ps_list else (f"String(py=_input{idx}[_i])" if elem_type == "str" else f"{inner_mojo}(py=_input{idx}[_i])")
            return (
                f"{indent}var _n_{name} = Int(py=_input{idx}.__len__())\n"
                f"{indent}var {name} = {use_mojo_type}(capacity=_n_{name})\n"
                f"{indent}for _i in range(_n_{name}):\n"
                f"{indent}    {name}.append({conv})"
            )

        def _build_capi_unbox_stmt(
            i: int,
            name: str,
            py_type: str,
            mojo_type: str,
            elem_type: Optional[str],
            indent: str,
            ptr_mode: bool = False,
        ) -> str:
            arg_ref = f"args_ptr[unsafe_offset={i}]" if ptr_mode else f"arg{i}"
            sfx = "_ptr" if ptr_mode else ""
            tp_pfx = "_fc_tp_" if ptr_mode else "_htp."
            if elem_type is None:
                if py_type == "int":
                    return f"{indent}var {name} = _capi_check_int{sfx}({arg_ref}, {tp_pfx}int_tp)"
                elif py_type == "float":
                    return f"{indent}var {name} = _capi_check_float{sfx}({arg_ref}, {tp_pfx}float_tp)"
                elif py_type == "bool":
                    return f"{indent}var {name} = _capi_check_bool{sfx}({arg_ref}, {tp_pfx}bool_tp, {tp_pfx}true_ptr)"
                elif py_type == "str":
                    if name in fn_unicode_ptr_names:
                        fn_n = "_capi_check_str_ptr_raw" if ptr_mode else "_capi_check_str_ptr"
                        return f"{indent}var {name} = {fn_n}({arg_ref}, {tp_pfx}str_tp)"
                    if name in fn_byte_stream_names:
                        return f"{indent}var {name} = _capi_unbox_utf8{sfx}({arg_ref}, {tp_pfx}str_tp)"
                    if i in fn_strview_params:
                        return f"{indent}var {name} = _capi_unbox_strview{sfx}({arg_ref}, {tp_pfx}str_tp)"
                    if i in fn_pystr_params or name in subscripted_args:
                        return f"{indent}var {name} = _capi_unbox_pystr{sfx}({arg_ref}, {tp_pfx}str_tp)"
                    fn_n = "_capi_check_str_val_ptr" if ptr_mode else "_capi_check_str"
                    return f"{indent}var {name} = {fn_n}({arg_ref}, {tp_pfx}str_tp)"
            else:
                if elem_type == "float":
                    return f"{indent}var {name} = _capi_unbox_float_list{sfx}({arg_ref}, {tp_pfx}list_tp, {tp_pfx}float_tp)"
                elif elem_type == "int":
                    return f"{indent}var {name} = _capi_unbox_int_list{sfx}({arg_ref}, {tp_pfx}list_tp, {tp_pfx}int_tp)"
                elif elem_type == "bool":
                    return f"{indent}var {name} = _capi_unbox_bool_list{sfx}({arg_ref}, {tp_pfx}list_tp, {tp_pfx}bool_tp, {tp_pfx}true_ptr)"
                elif elem_type == "str":
                    if i in fn_pystr_list_params:
                        return f"{indent}var {name} = _capi_unbox_pystr_list{sfx}({arg_ref}, {tp_pfx}list_tp, {tp_pfx}str_tp)"
                    if i in fn_strview_list_params:
                        return f"{indent}var {name} = _capi_unbox_strview_list{sfx}({arg_ref}, {tp_pfx}list_tp, {tp_pfx}str_tp)"
                    return f"{indent}var {name} = _capi_unbox_str_list{sfx}({arg_ref}, {tp_pfx}list_tp, {tp_pfx}str_tp)"
            raise ASTTranspileError(f"Unsupported C-API unbox type: {py_type}")

        legacy_convs = ['    var _guard = Python.import_module("hotloop._arguments")'] if args else []
        capi_convs = []
        fc_capi_convs = []
        call_args = []
        for i, (name, py_type, mojo_type, elem_type) in enumerate(args):
            legacy_convs.append(f'    var _input{i} = _guard.checked_argument(arg{i}, "{py_type}")')
            if elem_type is not None:
                legacy_convs.append(_build_legacy_list_unbox(i, name, mojo_type, elem_type, "    "))
            elif name in fn_unicode_ptr_names:
                legacy_convs.append(f"    var {name} = _input{i}._obj_ptr")
            elif name in fn_byte_stream_names:
                legacy_convs.append(f"    var _leg_sz_{name}: Int = 0")
                legacy_convs.append(f'    var _leg_cptr_{name} = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](_input{i}._obj_ptr, Pointer(to=_leg_sz_{name}))')
                legacy_convs.append(f"    if not _leg_cptr_{name}:")
                legacy_convs.append('        external_call["PyErr_Clear", NoneType]()')
                legacy_convs.append('        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")')
                legacy_convs.append(f"    var {name} = _ByteSpan(_leg_cptr_{name}.unsafe_value(), 0, _leg_sz_{name}, _leg_sz_{name})")
            elif py_type == "str" and i in fn_strview_params:
                legacy_convs.append(f"    var _leg_svsz_{name}: Int = 0")
                legacy_convs.append(f'    var _leg_svcptr_{name} = external_call["PyUnicode_AsUTF8AndSize", Optional[UnsafePointer[UInt8, ImmUntrackedOrigin]]](_input{i}._obj_ptr, Pointer(to=_leg_svsz_{name}))')
                legacy_convs.append(f"    if not _leg_svcptr_{name}:")
                legacy_convs.append('        external_call["PyErr_Clear", NoneType]()')
                legacy_convs.append('        raise Error("HOTLOOP_SURROGATE_ERROR: input contains lone surrogate codepoints")')
                legacy_convs.append(f'    var _leg_svcp_{name} = external_call["PyUnicode_GetLength", Int](_input{i}._obj_ptr)')
                legacy_convs.append(f"    var {name} = _StrView(_leg_svcptr_{name}.unsafe_value(), _leg_svsz_{name}, _leg_svcp_{name})")
            elif py_type == "str" and (i in fn_pystr_params or name in subscripted_args):
                legacy_convs.append(f"    var {name} = _PyStr(String(py=_input{i}))")
            else:
                legacy_convs.append(f"    var {name} = {mojo_type}(py=_input{i})")
            capi_convs.append(_build_capi_unbox_stmt(i, name, py_type, mojo_type, elem_type, "        "))
            fc_capi_convs.append(_build_capi_unbox_stmt(i, name, py_type, mojo_type, elem_type, "        ", ptr_mode=True))
            call_args.append(name)

        native_ret_type = "PyObjectPtr" if (fn_slice_list_str is not None or use_direct_pystr_native) else ret_mojo_type
        _nat_deco = "@always_inline\n" if (is_str_kernel or is_small_helper or fn_slice_list_str is not None or (use_direct_pystr_native and bounded_info is None)) else ""
        native_code = f"""{slow_native_code}{_nat_deco}def _native_{func_def.name}({", ".join(native_args)}) raises -> {native_ret_type}:
{body_code}"""

        if plan is not None and plan.reason and not can_use_ptr:
            native_code = (f"def _native_{func_def.name}({', '.join(native_args)}) raises -> {ret_mojo_type}:\n"
                           '    raise Error("HOTLOOP_PYTHON_SEMANTICS: return-object provenance is unproven")')
            if is_helper:
                return "", "", native_code
            wrapper_code = f"""def _pywrap_{func_def.name}({wrapper_args_def}) raises -> PythonObject:
    raise Error("HOTLOOP_PYTHON_SEMANTICS: return-object provenance is unproven")"""
            export_reg = f'        m.def_function[_pywrap_{func_def.name}]("{func_def.name}")'
            return export_reg, wrapper_code, native_code

        has_tagged = plan is not None and bool(plan.scalar and plan.returned)
        if plan is not None and plan.reason and can_use_ptr:
            native_code = (f"def _native_{func_def.name}({', '.join(native_args)}) raises -> {ret_mojo_type}:\n"
                           '    raise Error("HOTLOOP_PYTHON_SEMANTICS: return-object provenance is unproven")')
            if is_helper:
                return "", "", (ptr_native_code + "\n\n" + native_code)
            capi_call_block = '        raise Error("HOTLOOP_PYTHON_SEMANTICS: return-object provenance is unproven")'
            legacy_call_block = '    raise Error("HOTLOOP_PYTHON_SEMANTICS: return-object provenance is unproven")'
            fc_call_block = '        raise Error("HOTLOOP_PYTHON_SEMANTICS: return-object provenance is unproven")'
        elif has_tagged:
            tagged_name = self.tagged_names[func_def.name]
            use_direct_pyobj = bool(
                ret_mojo_type == "String"
                and func_def.name not in self.called_funcs
                and fn_slice_list_str is None
                and has_bb_ret
            )
            self.origin_plan = plan
            self.direct_pyobj_builder = use_direct_pyobj
            self.direct_ascii_fn_param = bool(use_direct_pyobj and _ascii_bb_safe)
            tagged_slow_code = ""
            try:
                if bounded_info is not None:
                    b_int_params, b_seq_params, b_safe_ops, b_nonneg_slices = bounded_info
                    tagged_slow_name = f"{tagged_name}_slow"
                    ts_args, ts_body = self._transpile_body(
                        copy.deepcopy(func_def), args, subscripted_args, reassigned_vars)
                    tagged_args, tagged_body = self._transpile_body(
                        copy.deepcopy(func_def),
                        args,
                        subscripted_args,
                        reassigned_vars,
                        bounded_guard=(tagged_slow_name, b_int_params, b_seq_params, b_safe_ops, b_nonneg_slices, b_param_limit),
                        bounded_exact_slices=fn_exact_slices,
                    )
                    _ts_ret_t = "PyObjectPtr" if use_direct_pyobj else ret_mojo_type
                    tagged_slow_code = f"""

@no_inline
def {tagged_slow_name}({", ".join(ts_args)}) raises -> Tuple[{_ts_ret_t}, Int, Int]:
{ts_body}"""
                else:
                    tagged_args, tagged_body = self._transpile_body(
                        copy.deepcopy(func_def), args, subscripted_args, reassigned_vars)
            finally:
                self.direct_pyobj_builder = False
                self.direct_ascii_fn_param = False
                self.origin_plan = None
            tagged_ret_t = "PyObjectPtr" if use_direct_pyobj else ret_mojo_type
            _tag_deco = "@always_inline\n" if (is_str_kernel or is_small_helper or (func_def.name not in self.called_funcs and bounded_info is None)) else ""
            native_code += f"""{tagged_slow_code}

{_tag_deco}def {tagged_name}({", ".join(tagged_args)}) raises -> Tuple[{tagged_ret_t}, Int, Int]:
{tagged_body}"""
            if is_helper:
                return "", "", (ptr_native_code + "\n\n" + native_code if can_use_ptr else native_code)
            result = plan.prefix + "_result"

            def _make_tagged_call_block(indent: str, use_capi_list_idx: bool, ptr_mode: bool = False, extra_call_args: Tuple[str, ...] = ()) -> str:
                _all_call_args = [*call_args, *extra_call_args]
                lines = [f"{indent}var {result} = {tagged_name}({', '.join(_all_call_args)})"]
                _has_canonical_ret = (
                    plan is None
                    or any(t <= -2 and t != _return_origin.UNKNOWN for t in plan.returned)
                )
                if ptr_mode:
                    if _has_canonical_ret:
                        lines += [
                            f"{indent}if {result}[1] == -2:",
                            f"{indent}    var _cp = pool_ptr[unsafe_offset={result}[2]]",
                            f'{indent}    _capi_incref(_cp)',
                            f"{indent}    return _cp",
                        ]
                    if ret_mojo_type == "String" and not use_direct_pyobj:
                        lines += [f"{indent}if {result}[1] == -3:", f"{indent}    return _capi_fresh_str_ptr({result}[0])"]
                    for i, (_, _, _, element) in enumerate(args):
                        if plan is not None and i not in plan.returned and _return_origin.UNKNOWN not in plan.returned:
                            continue
                        lines.append(f"{indent}if {result}[1] == {i}:")
                        if element is not None:
                            lines += [
                                f"{indent}    if {result}[2] >= 0:",
                                f'{indent}        var _el_p = external_call["PyList_GetItem", PyObjectPtr](args_ptr[unsafe_offset={i}], {result}[2])',
                                f'{indent}        _capi_incref(_el_p)',
                                f"{indent}        return _el_p",
                            ]
                        lines += [
                            f"{indent}    var _ap = args_ptr[unsafe_offset={i}]",
                            f'{indent}    _capi_incref(_ap)',
                            f"{indent}    return _ap",
                        ]
                    if use_direct_pyobj:
                        lines.append(f"{indent}return {result}[0]")
                    else:
                        lines.append(self._box_return_ptr_block(f"{result}[0]", indent))
                    return "\n".join(lines)
                if _has_canonical_ret:
                    lines += [f"{indent}if {result}[1] == -2:", f"{indent}    return {context_name}[{result}[2]]"]
                if ret_mojo_type == "String" and not use_direct_pyobj:
                    lines += [f"{indent}if {result}[1] == -3:",
                              f'{indent}    var _owners = Python.import_module("hotloop._provenance")',
                              f"{indent}    return _owners.fresh_string(PythonObject({result}[0]))"]
                for i, (_, _, _, element) in enumerate(args):
                    if plan is not None and i not in plan.returned and _return_origin.UNKNOWN not in plan.returned:
                        continue
                    lines.append(f"{indent}if {result}[1] == {i}:")
                    if element is not None:
                        if use_capi_list_idx:
                            lines += [
                                f"{indent}    if {result}[2] >= 0:",
                                f'{indent}        var _el_p = external_call["PyList_GetItem", PyObjectPtr](arg{i}._obj_ptr, {result}[2])',
                                f'{indent}        _capi_incref(_el_p)',
                                f"{indent}        return PythonObject(from_owned=_el_p)",
                            ]
                        else:
                            lines += [f"{indent}    if {result}[2] >= 0:",
                                      f"{indent}        return _input{i}[{result}[2]]"]
                    lines.append(f"{indent}    return arg{i}")
                if use_direct_pyobj:
                    lines.append(f"{indent}return PythonObject(from_owned={result}[0])")
                else:
                    lines.append(self._box_return_block(f"{result}[0]", indent, has_builtins=False))
                return "\n".join(lines)

            capi_call_block = _make_tagged_call_block("        ", True, ptr_mode=False)
            legacy_call_block = _make_tagged_call_block("    ", False, ptr_mode=False)
            fc_call_block = _make_tagged_call_block("        ", True, ptr_mode=True)
            fc_ascii_call_block = (
                _make_tagged_call_block("        ", True, ptr_mode=True, extra_call_args=("types_ptr[unsafe_offset=15]",))
                if (use_direct_pyobj and _ascii_bb_safe)
                else fc_call_block
            )
        elif fn_slice_list_str is not None:
            mat_slot = 12 if len(fn_unicode_ptr_names) > 1 else 11
            fc_sl_args = [*call_args, "types_ptr[unsafe_offset=10]", f"types_ptr[unsafe_offset={mat_slot}]"]
            capi_call_block = f"        return PythonObject(from_owned=_native_{func_def.name}({', '.join(call_args)}))"
            legacy_call_block = f"    return PythonObject(from_owned=_native_{func_def.name}({', '.join(call_args)}))"
            fc_call_block = f"        return _native_{func_def.name}({', '.join(fc_sl_args)})"
            fc_ascii_call_block = fc_call_block
        elif use_direct_pystr_native:
            capi_call_block = f"        return PythonObject(from_owned=_native_{func_def.name}({', '.join(call_args)}))"
            legacy_call_block = f"    return PythonObject(from_owned=_native_{func_def.name}({', '.join(call_args)}))"
            fc_call_block = f"        return _native_{func_def.name}({', '.join(call_args)})"
            fc_ascii_call_block = (
                f"        return _native_{func_def.name}({', '.join([*call_args, 'types_ptr[unsafe_offset=15]'])})"
                if _ascii_bb_safe
                else fc_call_block
            )
        else:
            if is_helper:
                return "", "", (ptr_native_code + "\n\n" + native_code if can_use_ptr else native_code)
            _fc_u_args = [*call_args, "types_ptr[unsafe_offset=10]"] if fn_unicode_ptr_names else call_args
            capi_call_block = self._box_return_block(f"_native_{func_def.name}({', '.join(call_args)})", "        ", has_builtins=False)
            legacy_call_block = self._box_return_block(f"_native_{func_def.name}({', '.join(call_args)})", "    ", has_builtins=False)
            fc_call_block = self._box_return_ptr_block(f"_native_{func_def.name}({', '.join(_fc_u_args)})", "        ")
            fc_ascii_call_block = fc_call_block

        fc_tp_decl = [
            "        var _fc_tp_int_tp = types_ptr[unsafe_offset=0]",
            "        var _fc_tp_float_tp = types_ptr[unsafe_offset=1]",
            "        var _fc_tp_bool_tp = types_ptr[unsafe_offset=2]",
            "        var _fc_tp_str_tp = types_ptr[unsafe_offset=3]",
            "        var _fc_tp_list_tp = types_ptr[unsafe_offset=4]",
            "        var _fc_tp_array_tp = types_ptr[unsafe_offset=5]",
            "        var _fc_tp_mv_tp = types_ptr[unsafe_offset=6]",
            "        var _fc_tp_ndarray_tp = types_ptr[unsafe_offset=7]",
            "        var _fc_tp_true_ptr = types_ptr[unsafe_offset=8]",
        ]

        def _prune_fc_tp(decls: List[str], *chunks: str) -> str:
            joined = "\n".join(chunks)
            kept = [d for d in decls if d.split("var ", 1)[1].split(" ", 1)[0] in joined]
            return "\n".join(kept)

        if can_use_ptr:
            lease_decl = []
            lease_acq = []
            fc_lease_acq = []
            finally_rel = []
            ptr_conds = []
            boxed_conds = []
            any_np_terms = []
            incompat_conds = []
            fc_incompat_conds = []
            for name, py_type, mojo_type, elem_type, idx in safe_coll_args:
                is_f64 = "True" if elem_type == "float" else "False"
                lease_decl.extend([
                    f"        var _pb_{name} = _PyCBuffer()",
                    f"        var _plen_{name}: Int = -1",
                    f"        var _pstride_{name}: Int = 1",
                    f"        var _pnp_{name}: Bool = False",
                ])
                ws_flag = "True" if can_allow_writable_strided else "False"
                lease_acq.append(
                    f"            _plen_{name} = _capi_try_acquire_buffer(arg{idx}, {is_f64}, _htp, _pb_{name}, _pnp_{name}, _pstride_{name}, {ws_flag})"
                )
                fc_lease_acq.append(
                    f"            _plen_{name} = _capi_try_acquire_buffer_ptr(args_ptr[unsafe_offset={idx}], {is_f64}, _fc_tp_list_tp, _fc_tp_ndarray_tp, _fc_tp_array_tp, _fc_tp_mv_tp, _pb_{name}, _pnp_{name}, _pstride_{name}, {ws_flag})"
                )
                finally_rel.append(
                    f'            if _pb_{name}.active: external_call["PyBuffer_Release", NoneType](Pointer(to=_pb_{name}))'
                )
                ptr_conds.append(f"_plen_{name} >= 0")
                boxed_conds.append(f"_plen_{name} == -1")
                any_np_terms.append(f"_pnp_{name}")
                incompat_conds.append(
                    f"(_plen_{name} == -2 and (_py_ob_type_addr(arg{idx}) == _htp.array_tp or _py_ob_type_addr(arg{idx}) == _htp.mv_tp or (_htp.ndarray_tp != 0 and _py_ob_type_addr(arg{idx}) == _htp.ndarray_tp)))"
                )
                fc_incompat_conds.append(
                    f"(_plen_{name} == -2 and (_raw_ob_type_addr(args_ptr[unsafe_offset={idx}]) == _fc_tp_array_tp or _raw_ob_type_addr(args_ptr[unsafe_offset={idx}]) == _fc_tp_mv_tp or (_fc_tp_ndarray_tp != 0 and _raw_ob_type_addr(args_ptr[unsafe_offset={idx}]) == _fc_tp_ndarray_tp)))"
                )

            ptr_cond = " and ".join(ptr_conds)
            all_unit_stride = " and ".join(f"_pstride_{name} == 1" for name, *_ in safe_coll_args)
            boxed_cond = " and ".join(boxed_conds)
            any_np_cond = " or ".join(any_np_terms)
            incompat_cond = " or ".join(incompat_conds)
            fc_incompat_cond = " or ".join(fc_incompat_conds)

            ptr_prep = []
            fc_ptr_prep = []
            if np_ptr_unsafe:
                ptr_prep.extend([
                    f"                if {any_np_cond}:",
                    '                    raise Error("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar semantics require Python")',
                ])
                fc_ptr_prep.extend([
                    f"                if {any_np_cond}:",
                    '                    raise Error("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar semantics require Python")',
                ])
            ptr_call_args = []
            sptr_call_args = []
            for j, (name, py_type, mojo_type, elem_type) in enumerate(args):
                if name in safe_ptr_names:
                    inner_mojo = "Int" if elem_type == "int" else "Float64"
                    dummy_val = "0" if elem_type == "int" else "0.0"
                    ptr_line_1 = f"                var _dummy_{name}: {inner_mojo} = {dummy_val}"
                    ptr_line_2 = f"                var _ptr_{name}: UnsafePointer[{inner_mojo}, ImmUntrackedOrigin] = Pointer(to=_dummy_{name}).unsafe_bitcast[UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]]()[] if _plen_{name} == 0 else Pointer(to=_pb_{name}.buf).unsafe_bitcast[UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]]()[]"
                    ptr_prep.extend([ptr_line_1, ptr_line_2])
                    fc_ptr_prep.extend([ptr_line_1, ptr_line_2])
                    ptr_call_args.extend([f"_ptr_{name}", f"_plen_{name}", f"_pnp_{name}"])
                    sptr_call_args.extend([f"_ptr_{name}", f"_plen_{name}", f"_pstride_{name}", f"_pnp_{name}"])
                else:
                    ptr_prep.append(_build_capi_unbox_stmt(j, f"_p_{name}", py_type, mojo_type, elem_type, "                "))
                    fc_ptr_prep.append(_build_capi_unbox_stmt(j, f"_p_{name}", py_type, mojo_type, elem_type, "                ", ptr_mode=True))
                    ptr_call_args.append(f"_p_{name}")
                    sptr_call_args.append(f"_p_{name}")

            _fc_ptr_call_args = [*ptr_call_args, "types_ptr[unsafe_offset=14]"] if self._ptr_uses_vmath else ptr_call_args
            _fc_sptr_call_args = [*sptr_call_args, "types_ptr[unsafe_offset=14]"] if self._sptr_uses_vmath else sptr_call_args
            _ptr_has_canonical = (
                use_origin_on_ptr
                and plan is not None
                and any(t <= -2 and t != _return_origin.UNKNOWN for t in plan.returned)
            )
            ptr_ret_lines = [
                f"                var _ptr_res: Tuple[{ret_mojo_type}, Int, Int, Bool]",
                f"                if {all_unit_stride}:",
                f"                    _ptr_res = _ptr_{func_def.name}({', '.join(ptr_call_args)})",
                "                else:",
                f"                    _ptr_res = _sptr_{func_def.name}({', '.join(sptr_call_args)})",
            ]
            fc_ptr_ret_lines = [
                f"                var _ptr_res: Tuple[{ret_mojo_type}, Int, Int, Bool]",
                f"                if {all_unit_stride}:",
                f"                    _ptr_res = _ptr_{func_def.name}({', '.join(_fc_ptr_call_args)})",
                "                else:",
                f"                    _ptr_res = _sptr_{func_def.name}({', '.join(_fc_sptr_call_args)})",
            ]
            _ptr_ret_tail_idx = 5
            if _ptr_has_canonical:
                ptr_ret_lines.extend([
                    "                if _ptr_res[1] == -2:",
                    f"                    return {context_name}[_ptr_res[2]]",
                ])
                fc_ptr_ret_lines.extend([
                    "                if _ptr_res[1] == -2:",
                    "                    var _cp = pool_ptr[unsafe_offset=_ptr_res[2]]",
                    '                    _capi_incref(_cp)',
                    "                    return _cp",
                ])
            for j, (_, _, _, element) in enumerate(args):
                if element is None and use_origin_on_ptr and plan is not None and (j in plan.returned or _return_origin.UNKNOWN in plan.returned):
                    ptr_ret_lines.extend([
                        f"                if _ptr_res[1] == {j}:",
                        f"                    return arg{j}",
                    ])
                    fc_ptr_ret_lines.extend([
                        f"                if _ptr_res[1] == {j}:",
                        f"                    var _ap = args_ptr[unsafe_offset={j}]",
                        '                    _capi_incref(_ap)',
                        "                    return _ap",
                    ])
            if self._ptr_may_return_np:
                ptr_ret_lines.extend([
                    "                if _ptr_res[3]:",
                    '                    var _buf_mod = Python.import_module("hotloop._buffer")',
                    f'                    return _buf_mod.box_numpy_scalar("{ret_mojo_type}", PythonObject(_ptr_res[0]))',
                    "                return PythonObject(_ptr_res[0])",
                ])
            else:
                ptr_ret_lines.append("                return PythonObject(_ptr_res[0])")
            if not self._ptr_may_return_np:
                fc_ptr_ret_lines.append(self._box_return_ptr_block("_ptr_res[0]", "                "))
            elif ret_mojo_type in ("Float64", "Int", "Bool"):
                if ret_mojo_type == "Float64":
                    np_kind_lit = 0
                    bits_line = "                        var _bx_bits = Pointer(to=_bx_v).unsafe_bitcast[Int]()[]"
                elif ret_mojo_type == "Int":
                    np_kind_lit = 1
                    bits_line = "                        var _bx_bits = _bx_v"
                else:
                    np_kind_lit = 2
                    bits_line = "                        var _bx_bits = 1 if _bx_v else 0"
                fc_ptr_ret_lines.extend([
                    "                if _ptr_res[3]:",
                    "                    var _box_addr = types_ptr[unsafe_offset=13]",
                    "                    if _box_addr != 0:",
                    "                        var _bx_v = _ptr_res[0]",
                    bits_line,
                    '                        var _box_fn = Pointer(to=_box_addr).unsafe_bitcast[def(Int, Int) thin abi("C") -> PyObjectPtr]()[]',
                    f"                        var _bxp = _box_fn({np_kind_lit}, _bx_bits)",
                    "                        if not _bxp:",
                    '                            external_call["PyErr_Clear", NoneType]()',
                    '                            raise Error("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar boxing failed")',
                    "                        return _bxp",
                    '                    var _buf_mod = Python.import_module("hotloop._buffer")',
                    f'                    var _bx = _buf_mod.box_numpy_scalar("{ret_mojo_type}", PythonObject(_ptr_res[0]))',
                    "                    var _bxp = _bx._obj_ptr",
                    '                    _capi_incref(_bxp)',
                    "                    _ = _bx^",
                    "                    return _bxp",
                    self._box_return_ptr_block("_ptr_res[0]", "                "),
                ])
            else:
                fc_ptr_ret_lines.extend([
                    "                if _ptr_res[3]:",
                    '                    var _buf_mod = Python.import_module("hotloop._buffer")',
                    f'                    var _bx = _buf_mod.box_numpy_scalar("{ret_mojo_type}", PythonObject(_ptr_res[0]))',
                    "                    var _bxp = _bx._obj_ptr",
                    '                    _capi_incref(_bxp)',
                    "                    _ = _bx^",
                    "                    return _bxp",
                    self._box_return_ptr_block("_ptr_res[0]", "                "),
                ])

            if ptr_buf_only:
                capi_boxed_convs = []
                fc_capi_boxed_convs = []
                capi_boxed_call = "\n".join("        " + line for line in capi_call_block.splitlines())
                fc_boxed_call = "\n".join("        " + line for line in fc_call_block.splitlines())
            elif returns_coll:
                capi_boxed_convs = [
                    _build_capi_unbox_stmt(j, name, py_type, mojo_type, elem_type, "                ")
                    for j, (name, py_type, mojo_type, elem_type) in enumerate(args)
                ]
                fc_capi_boxed_convs = [
                    _build_capi_unbox_stmt(j, name, py_type, mojo_type, elem_type, "                ", ptr_mode=True)
                    for j, (name, py_type, mojo_type, elem_type) in enumerate(args)
                ]
                capi_boxed_call = "\n".join("        " + line for line in capi_call_block.splitlines())
                fc_boxed_call = "\n".join("        " + line for line in fc_call_block.splitlines())
            else:
                bx_prep: List[str] = []
                fc_bx_prep: List[str] = []
                bx_keepalive: List[str] = []
                bx_call_args: List[str] = []
                for j, (name, py_type, mojo_type, elem_type) in enumerate(args):
                    if name in safe_ptr_names:
                        inner_mojo = "Int" if elem_type == "int" else "Float64"
                        unbox_fn = "_capi_unbox_int_buf_ptr" if elem_type == "int" else "_capi_unbox_float_buf_ptr"
                        tp_fld = "int_tp" if elem_type == "int" else "float_tp"
                        bx_prep.extend([
                            f"                var _bx_st_{name} = stack_allocation[256, {inner_mojo}]()",
                            f"                var _bx_hp_{name} = List[{inner_mojo}]()",
                            f"                var _bx_len_{name}: Int = 0",
                            f"                var _bx_ptr_{name} = {unbox_fn}(arg{j}._obj_ptr, _htp.list_tp, _htp.{tp_fld}, _bx_st_{name}.unsafe_origin_cast[MutAnyOrigin](), 256, _bx_hp_{name}, _bx_len_{name})",
                        ])
                        fc_bx_prep.extend([
                            f"                var _bx_st_{name} = stack_allocation[256, {inner_mojo}]()",
                            f"                var _bx_hp_{name} = List[{inner_mojo}]()",
                            f"                var _bx_len_{name}: Int = 0",
                            f"                var _bx_ptr_{name} = {unbox_fn}(args_ptr[unsafe_offset={j}], _fc_tp_list_tp, _fc_tp_{tp_fld}, _bx_st_{name}.unsafe_origin_cast[MutAnyOrigin](), 256, _bx_hp_{name}, _bx_len_{name})",
                        ])
                        bx_keepalive.append(f"                _ = _bx_hp_{name}")
                        bx_call_args.extend([f"_bx_ptr_{name}", f"_bx_len_{name}", "False"])
                    else:
                        bx_prep.append(_build_capi_unbox_stmt(j, f"_bx_s_{name}", py_type, mojo_type, elem_type, "                "))
                        fc_bx_prep.append(_build_capi_unbox_stmt(j, f"_bx_s_{name}", py_type, mojo_type, elem_type, "                ", ptr_mode=True))
                        bx_call_args.append(f"_bx_s_{name}")
                _fc_bx_call_args = [*bx_call_args, "types_ptr[unsafe_offset=14]"] if self._ptr_uses_vmath else bx_call_args
                bx_ret_lines = [
                    f"                var _bx_res = _ptr_{func_def.name}({', '.join(bx_call_args)})",
                    *bx_keepalive,
                ]
                fc_bx_ret_lines = [
                    f"                var _bx_res = _ptr_{func_def.name}({', '.join(_fc_bx_call_args)})",
                    *bx_keepalive,
                ]
                if _ptr_has_canonical:
                    bx_ret_lines.extend([
                        "                if _bx_res[1] == -2:",
                        f"                    return {context_name}[_bx_res[2]]",
                    ])
                    fc_bx_ret_lines.extend([
                        "                if _bx_res[1] == -2:",
                        "                    var _cp = pool_ptr[unsafe_offset=_bx_res[2]]",
                        '                    _capi_incref(_cp)',
                        "                    return _cp",
                    ])
                for j, (_, _, _, element) in enumerate(args):
                    if element is None and use_origin_on_ptr and plan is not None and (j in plan.returned or _return_origin.UNKNOWN in plan.returned):
                        bx_ret_lines.extend([
                            f"                if _bx_res[1] == {j}:",
                            f"                    return arg{j}",
                        ])
                        fc_bx_ret_lines.extend([
                            f"                if _bx_res[1] == {j}:",
                            f"                    var _ap = args_ptr[unsafe_offset={j}]",
                            '                    _capi_incref(_ap)',
                            "                    return _ap",
                        ])
                bx_ret_lines.append("                return PythonObject(_bx_res[0])")
                fc_bx_ret_lines.append(self._box_return_ptr_block("_bx_res[0]", "                "))
                capi_boxed_convs = bx_prep
                fc_capi_boxed_convs = fc_bx_prep
                capi_boxed_call = "\n".join(bx_ret_lines)
                fc_boxed_call = "\n".join(fc_bx_ret_lines)
            _py_mixed_branch = ""
            _fc_mixed_branch = ""
            if not ptr_buf_only and len(safe_coll_args) > 1:
                mixed_ptr_cond = " and ".join(f"_plen_{name} >= -1" for name, *_ in safe_coll_args)
                mx_prep: List[str] = []
                fc_mx_prep: List[str] = []
                mx_keepalive: List[str] = []
                mx_call_args: List[str] = []
                sptr_mx_call_args: List[str] = []
                if np_ptr_unsafe:
                    mx_prep.extend([
                        f"                if {any_np_cond}:",
                        '                    raise Error("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar semantics require Python")',
                    ])
                    fc_mx_prep.extend([
                        f"                if {any_np_cond}:",
                        '                    raise Error("HOTLOOP_PYTHON_SEMANTICS: NumPy scalar semantics require Python")',
                    ])
                for j, (name, py_type, mojo_type, elem_type) in enumerate(args):
                    if name in safe_ptr_names:
                        inner_mojo = "Int" if elem_type == "int" else "Float64"
                        dummy_val = "0" if elem_type == "int" else "0.0"
                        unbox_fn = "_capi_unbox_int_buf_ptr" if elem_type == "int" else "_capi_unbox_float_buf_ptr"
                        tp_fld = "int_tp" if elem_type == "int" else "float_tp"
                        for dst_l, arg_expr, list_tp_n, elem_tp_n in (
                            (mx_prep, f"arg{j}._obj_ptr", "_htp.list_tp", f"_htp.{tp_fld}"),
                            (fc_mx_prep, f"args_ptr[unsafe_offset={j}]", "_fc_tp_list_tp", f"_fc_tp_{tp_fld}"),
                        ):
                            dst_l.extend([
                                f"                var _mx_st_{name} = stack_allocation[256, {inner_mojo}]()",
                                f"                var _mx_hp_{name} = List[{inner_mojo}]()",
                                f"                var _mx_dum_{name}: {inner_mojo} = {dummy_val}",
                                f"                var _mx_len_{name}: Int = _plen_{name}",
                                f"                var _mx_ptr_{name}: UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]",
                                f"                if _plen_{name} == 0:",
                                f"                    _mx_ptr_{name} = Pointer(to=_mx_dum_{name}).unsafe_bitcast[UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]]()[]",
                                f"                elif _plen_{name} > 0:",
                                f"                    _mx_ptr_{name} = Pointer(to=_pb_{name}.buf).unsafe_bitcast[UnsafePointer[{inner_mojo}, ImmUntrackedOrigin]]()[]",
                                f"                else:",
                                f"                    var _mx_ub_{name} = {unbox_fn}({arg_expr}, {list_tp_n}, {elem_tp_n}, _mx_st_{name}.unsafe_origin_cast[MutAnyOrigin](), 256, _mx_hp_{name}, _mx_len_{name})",
                                f"                    _mx_ptr_{name} = _mx_ub_{name}.unsafe_origin_cast[ImmUntrackedOrigin]()",
                            ])
                        mx_keepalive.append(f"                _ = _mx_hp_{name}")
                        mx_call_args.extend([f"_mx_ptr_{name}", f"_mx_len_{name}", f"_pnp_{name}"])
                        sptr_mx_call_args.extend([f"_mx_ptr_{name}", f"_mx_len_{name}", f"_pstride_{name}", f"_pnp_{name}"])
                    else:
                        mx_prep.append(_build_capi_unbox_stmt(j, f"_p_{name}", py_type, mojo_type, elem_type, "                "))
                        fc_mx_prep.append(_build_capi_unbox_stmt(j, f"_p_{name}", py_type, mojo_type, elem_type, "                ", ptr_mode=True))
                        mx_call_args.append(f"_p_{name}")
                        sptr_mx_call_args.append(f"_p_{name}")
                _fc_mx_call_args = [*mx_call_args, "types_ptr[unsafe_offset=14]"] if self._ptr_uses_vmath else mx_call_args
                _fc_sptr_mx_call_args = [*sptr_mx_call_args, "types_ptr[unsafe_offset=14]"] if self._sptr_uses_vmath else sptr_mx_call_args
                _py_mx_lines = [
                    *mx_prep,
                    f"                var _ptr_res: Tuple[{ret_mojo_type}, Int, Int, Bool]",
                    f"                if {all_unit_stride}:",
                    f"                    _ptr_res = _ptr_{func_def.name}({', '.join(mx_call_args)})",
                    "                else:",
                    f"                    _ptr_res = _sptr_{func_def.name}({', '.join(sptr_mx_call_args)})",
                    *mx_keepalive,
                    *ptr_ret_lines[_ptr_ret_tail_idx:],
                ]
                _fc_mx_lines = [
                    *fc_mx_prep,
                    f"                var _ptr_res: Tuple[{ret_mojo_type}, Int, Int, Bool]",
                    f"                if {all_unit_stride}:",
                    f"                    _ptr_res = _ptr_{func_def.name}({', '.join(_fc_mx_call_args)})",
                    "                else:",
                    f"                    _ptr_res = _sptr_{func_def.name}({', '.join(_fc_sptr_mx_call_args)})",
                    *mx_keepalive,
                    *fc_ptr_ret_lines[_ptr_ret_tail_idx:],
                ]
                _py_mixed_branch = f"            elif {mixed_ptr_cond}:\n" + "\n".join(_py_mx_lines) + "\n"
                _fc_mixed_branch = f"            elif {mixed_ptr_cond}:\n" + "\n".join(_fc_mx_lines) + "\n"

            wrapper_code = f"""def _pywrap_{func_def.name}({wrapper_args_def}) raises -> PythonObject:
    var _htp = _extract_hotloop_types({context_name}, {self.meta_idx})
    if _htp.valid:
{chr(10).join(lease_decl)}
        try:
{chr(10).join(lease_acq)}
            if {ptr_cond}:
{chr(10).join(ptr_prep)}
{chr(10).join(ptr_ret_lines)}
            elif {boxed_cond}:
{chr(10).join(capi_boxed_convs)}
{capi_boxed_call}
{_py_mixed_branch}            elif {incompat_cond}:
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
{chr(10).join(finally_rel)}
{chr(10).join(legacy_convs)}
{legacy_call_block}"""
            _fc_fast_list_block = ""
            _fc_list_fast_cond = ""
            if not ptr_buf_only and safe_coll_args:
                _fc_list_fast_cond = " and ".join(
                    f"_raw_ob_type_addr(args_ptr[unsafe_offset={idx}]) == _fc_tp_list_tp"
                    for _, _, _, _, idx in safe_coll_args
                )
                _fast_list_lines = [
                    line[4:] if line.startswith("    ") else line
                    for line in [*fc_capi_boxed_convs, *fc_boxed_call.splitlines()]
                ]
                _fc_fast_list_block = (
                    f"        if {_fc_list_fast_cond}:\n"
                    + "\n".join(_fast_list_lines)
                    + "\n"
                )
            _fc_boxed_branch = ""
            if not _fc_fast_list_block:
                _fc_boxed_branch = (
                    f"            elif {boxed_cond}:\n"
                    f"{chr(10).join(fc_capi_boxed_convs)}\n"
                    f"{fc_boxed_call}\n"
                )
            _fc_body_str = "\n".join([
                _fc_fast_list_block,
                *lease_decl, *fc_lease_acq, ptr_cond, *fc_ptr_prep, *fc_ptr_ret_lines,
                _fc_boxed_branch, _fc_mixed_branch, fc_incompat_cond, *finally_rel,
            ])
            fc_code = f"""def _fc_{func_def.name}(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
{_prune_fc_tp(fc_tp_decl, _fc_body_str)}
{_fc_fast_list_block}{chr(10).join(lease_decl)}
        try:
{chr(10).join(fc_lease_acq)}
            if {ptr_cond}:
{chr(10).join(fc_ptr_prep)}
{chr(10).join(fc_ptr_ret_lines)}
{_fc_boxed_branch}{_fc_mixed_branch}            elif {fc_incompat_cond}:
                raise Error("HOTLOOP_INCOMPATIBLE_LAYOUT: incompatible buffer or mixed layout")
            else:
                raise Error("HOTLOOP_PYTHON_SEMANTICS: input type requires Python")
        finally:
{chr(10).join(finally_rel)}
    except e:
        return _capi_set_err_out(e, err_out)"""
            wrapper_code = wrapper_code + "\n\n" + fc_code
            native_code = ptr_native_code + "\n\n" + native_code
        else:
            if not args:
                wrapper_code = f"""def _pywrap_{func_def.name}({wrapper_args_def}) raises -> PythonObject:
{legacy_call_block}"""
                fc_code = f"""def _fc_{func_def.name}(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
{fc_call_block}
    except e:
        return _capi_set_err_out(e, err_out)"""
            else:
                wrapper_code = f"""def _pywrap_{func_def.name}({wrapper_args_def}) raises -> PythonObject:
    var _htp = _extract_hotloop_types({context_name}, {self.meta_idx})
    if _htp.valid:
{chr(10).join(capi_convs)}
{capi_call_block}
{chr(10).join(legacy_convs)}
{legacy_call_block}"""
                has_empty_fast = (
                    _has_compact_ascii_str0
                    and _is_proven_empty_str_bb_passthrough(
                        func_def,
                        args[0][0],
                        _opt_analysis.analyze_byte_builder_var(func_def, parse_type_annotation),
                    )
                )
                if _has_compact_ascii_str0:
                    _fc_tp_used = _prune_fc_tp(
                        [d for d in fc_tp_decl if "_fc_tp_str_tp" not in d],
                        fc_ascii_call_block,
                    )
                    _fc_tp_in = "\n".join("    " + ln for ln in _fc_tp_used.splitlines() if ln)
                    _fc_cb_in = "\n".join("    " + ln for ln in fc_ascii_call_block.splitlines() if ln)
                    _p0_nm = args[0][0]
                    _empty_guard_lines = (
                        "        if _alen0 == 0:\n"
                        "            _capi_incref(_ep0)\n"
                        "            return _ep0\n"
                        if has_empty_fast
                        else ""
                    )
                    fc_code = f"""def _fc_{func_def.name}(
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
{_empty_guard_lines}        try:
{(_fc_tp_in + chr(10)) if _fc_tp_in else ""}            var {_p0_nm} = _ByteSpan(_raw_ascii_bytes(_ep0), 0, _alen0, _alen0)
{_fc_cb_in}
        except e:
            return _capi_set_err_out(e, err_out)
    try:
{(_fc_tp_used + chr(10)) if _fc_tp_used else ""}{chr(10).join(fc_capi_convs)}
{fc_call_block}
    except e:
        return _capi_set_err_out(e, err_out)"""
                else:
                    _fc_tp_used = _prune_fc_tp(fc_tp_decl, *fc_capi_convs, fc_call_block)
                    fc_code = f"""def _fc_{func_def.name}(
    pool_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    ctx_obj: PyObjectPtr,
    args_ptr: UnsafePointer[PyObjectPtr, ImmutAnyOrigin],
    types_ptr: UnsafePointer[Int, ImmutAnyOrigin],
    buf_mod: PyObjectPtr,
    err_out: UnsafePointer[PyObjectPtr, MutAnyOrigin],
) abi("C") -> PyObjectPtr:
    try:
{_fc_tp_used}
{chr(10).join(fc_capi_convs)}
{fc_call_block}
    except e:
        return _capi_set_err_out(e, err_out)"""
            wrapper_code = wrapper_code + "\n\n" + fc_code

        self.fc_funcs[func_def.name] = f"_fc_{func_def.name}"
        export_reg = f'        m.def_function[_pywrap_{func_def.name}]("{func_def.name}")'

        return export_reg, wrapper_code, native_code

    def _origin_expr(self, node):
        """Emit each application expression once, in its original evaluation order."""
        plan=self.origin_plan
        kind,source=plan.descriptor(node)
        emit=lambda code: self.indent()+code
        if kind=="int_mod":
            # CPython 3.12.16 l_mod/long_rem: digit-count and top-digit
            # shortcut, excluding the single-digit allocating fast path.
            lines,left,lt,ls=self._origin_expr(source.left)
            lv,rv,value,tag,slot,ua,ub,da,db,ha,hb=(plan.temporary() for _ in range(11))
            _mod_loc = (getattr(source, "lineno", -1), getattr(source, "col_offset", -1))
            _rc_mod = _opt_analysis._is_exact_int_const(source.right)
            if _mod_loc in self.bounded_safe_binops and _rc_mod is not None and _rc_mod > 0:
                _mod_expr = f"({lv} & {_rc_mod - 1})" if (_rc_mod & (_rc_mod - 1)) == 0 else f"({lv} % {_rc_mod})"
            else:
                _mod_expr = f"_checked_mod({lv}, {rv})"
            lines += [emit(f"var {lv} = {left}"),emit(f"var {rv} = {self.visit_expr(source.right)}"),
                emit(f"var {value} = {_mod_expr}"),
                emit(f"var {ua} = UInt64({lv}) if {lv} >= 0 else UInt64(-1 - {lv}) + 1"),
                emit(f"var {ub} = UInt64({rv}) if {rv} >= 0 else UInt64(-1 - {rv}) + 1"),
                emit(f"var {da} = 0 if {ua} == 0 else (1 if {ua} < 1073741824 else (2 if {ua} < 1152921504606846976 else 3))"),
                emit(f"var {db} = 0 if {ub} == 0 else (1 if {ub} < 1073741824 else (2 if {ub} < 1152921504606846976 else 3))"),
                emit(f"var {ha} = {ua} if {da} <= 1 else ({ua} >> 30 if {da} == 2 else {ua} >> 60)"),
                emit(f"var {hb} = {ub} if {db} <= 1 else ({ub} >> 30 if {db} == 2 else {ub} >> 60)"),
                emit(f"var {tag}: Int = -1"),emit(f"var {slot}: Int = -1"),
                emit(f"if not ({da} == 1 and {db} == 1) and ({da} < {db} or ({da} == {db} and {ha} < {hb})) and (({rv} > 0 and {lv} >= 0) or ({rv} < 0 and {lv} <= 0)):"),
                emit(f"    {tag} = {lt}"),emit(f"    {slot} = {ls}")]
            return lines,value,tag,slot
        if kind=="format_int":
            return [],f"String({self.visit_expr(source)})","-3","-1"
        if kind=="string_identity":
            return self._origin_expr(source)
        if kind=="str_pad":
            recv_n=source.func.value
            w_n=source.args[0]
            lines,r_val,r_tag,r_slot=self._origin_expr(recv_n)
            emit=lambda code: (self.indent()+code)
            r_t=self._infer_expr_mojo_type(recv_n)
            if isinstance(recv_n,ast.Name) and self.var_types.get(self._resolve_var_name(recv_n.id)) in ("String","_PyStr","_ByteSpan","_StrView","_PyUnicodePtr"):
                r_ref=self._resolve_var_name(recv_n.id)
                r_ast=ast.Name(id=r_ref,ctx=ast.Load())
            else:
                r_ref=plan.temporary()
                lines.append(emit(f"var {r_ref} = {r_val}"))
                self.var_types[r_ref]=r_t or "String"
                r_ast=ast.Name(id=r_ref,ctx=ast.Load())
            s_sl=self._emit_utf8_slice_expr(r_ast)
            r_cp_len=f"_py_len_{r_ref}" if r_ref in self.unicode_ptr_vars else f"_len({r_ref})"
            wt=self._infer_expr_mojo_type(w_n)
            w_raw=self.visit_expr(w_n)
            w_v=plan.temporary()
            w_init=f"(1 if {w_raw} else 0)" if wt=="Bool" else w_raw
            lines.append(emit(f"var {w_v}: Int = {w_init}"))
            if len(source.args)==2:
                fill_sl=self._emit_utf8_slice_expr(source.args[1])
            else:
                fill_sl="' '"
            mode_id={"ljust":0,"rjust":1,"center":2}[source.func.attr]
            res_v,tag_v,slot_v=(plan.temporary() for _ in range(3))
            lines+=[
                emit(f"var {res_v}: String = _utf8_pad({s_sl}, {w_v}, {fill_sl}, {mode_id})"),
                emit(f"var {tag_v}: Int = {r_tag} if {w_v} <= {r_cp_len} else -1"),
                emit(f"var {slot_v}: Int = {r_slot} if {w_v} <= {r_cp_len} else -1"),
            ]
            self.var_types[res_v]="String"
            return lines,res_v,tag_v,slot_v
        if kind=="constant":
            return [],self.visit_expr(node),"-2",str(source)
        if kind=="name":
            tag,slot=plan.reference(source)
            return [],self.visit_expr(node),tag,slot
        if kind=="value":
            return [],self.visit_expr(node),"-1","-1"
        if kind=="ifexp":
            res_t=self._infer_expr_mojo_type(node) or "Int"
            bt=self._infer_expr_mojo_type(node.body)
            et=self._infer_expr_mojo_type(node.orelse)
            if res_t in ("_PyStr", "_ByteSpan") and bt != et:
                res_t="String"
            cond_c=self._emit_cond_expr(node.test)
            result,tag,slot=(plan.temporary() for _ in range(3))
            lines=[emit(f"var {result}: {res_t}"), emit(f"var {tag}: Int = -1"), emit(f"var {slot}: Int = -1")]
            self.indent_level += 1
            try:
                blines, bval, btag, bslot = self._origin_expr(node.body)
                elines, eval_, etag, eslot = self._origin_expr(node.orelse)
            finally:
                self.indent_level -= 1
            bc=self._coerce_typed_val(bval, bt, res_t)
            ec=self._coerce_typed_val(eval_, et, res_t)
            if bval in self._owned_tmps and bc == bval:
                bc=f"{bc}^"
            elif (res_t == "String" or res_t.startswith(("List[", "Dict["))) and isinstance(node.body, ast.Name) and bc == bval:
                bc=f"{bc}.copy()"
            if eval_ in self._owned_tmps and ec == eval_:
                ec=f"{ec}^"
            elif (res_t == "String" or res_t.startswith(("List[", "Dict["))) and isinstance(node.orelse, ast.Name) and ec == eval_:
                ec=f"{ec}.copy()"
            lines.append(emit(f"if {cond_c}:"))
            lines.extend(blines)
            lines.extend([emit(f"    {result} = {bc}"), emit(f"    {tag} = {btag}"), emit(f"    {slot} = {bslot}")])
            lines.append(emit("else:"))
            lines.extend(elines)
            lines.extend([emit(f"    {result} = {ec}"), emit(f"    {tag} = {etag}"), emit(f"    {slot} = {eslot}")])
            self.var_types[result]=res_t
            return lines,result,tag,slot
        if kind=="item":
            index=plan.temporary()
            container=source.value.id
            len_expr = self.active_ptr_lens.get(container, f"len({container})")
            if container in self.active_ptr_strides:
                elem_acc = f"{container}[unsafe_offset=({index}) * {self.active_ptr_strides[container]}]"
            elif container in self.active_ptr_lens:
                elem_acc = f"{container}[unsafe_offset={index}]"
            else:
                elem_acc = f"{container}[{index}]"
            lines=[emit(f"var {index} = _checked_list_index({self.visit_expr(source.slice)}, {len_expr})")]
            if container in self.active_ptr_lens:
                return lines,elem_acc,"-1","-1"
            return lines,elem_acc,str(plan.arguments[container]),index
        if kind=="slice":
            container=node.value.id
            sl=node.slice
            names=[]
            lines=[]
            for value,default in ((sl.lower,"0"),(sl.upper,f"_len({container})"),(sl.step,"1")):
                temp=plan.temporary()
                lines.append(emit(f"var {temp} = {self.visit_expr(value) if value is not None else default}"))
                names.append(temp)
            lower,upper,step=names
            replacement=copy.deepcopy(node)
            replacement.slice=ast.Slice(
                lower=ast.Name(id=lower,ctx=ast.Load()) if sl.lower is not None else None,
                upper=ast.Name(id=upper,ctx=ast.Load()) if sl.upper is not None else None,
                step=ast.Name(id=step,ctx=ast.Load()) if sl.step is not None else None)
            result,tag,slot=(plan.temporary() for _ in range(3))
            original_tag,original_slot=plan.reference(container)
            lines += [emit(f"var {result} = {self.visit_expr(replacement)}"),
                      emit(f"var {tag}: Int = -3 if {step} != 1 else -1"),emit(f"var {slot}: Int = -1"),
                      emit(f"if {step} == 1 and ({lower} == 0 or {lower} <= -_len({container})) and {upper} >= _len({container}):"),
                      emit(f"    {tag} = {original_tag}"),emit(f"    {slot} = {original_slot}")]
            self.var_types[result]="_ByteSpan" if self.var_types.get(container)=="_ByteSpan" else "String"
            return lines,result,tag,slot
        if kind=="concat":
            left,lval,lt,ls=self._origin_expr(node.left)
            # Capture the left operand before evaluating the right operand.
            lv=plan.temporary()
            ltype=self.var_types.get(lval)
            left.append(emit(f"var {lv} = {lval}.to_string()" if ltype in ("_PyStr", "_StrView") else f"var {lv} = String({lval})"))
            right,rval,rt,rs=self._origin_expr(node.right)
            rv=plan.temporary()
            rtype=self.var_types.get(rval)
            right.append(emit(f"var {rv} = {rval}.to_string()" if rtype in ("_PyStr", "_StrView") else f"var {rv} = String({rval})"))
            result,tag,slot=(plan.temporary() for _ in range(3))
            lines=left+right+[emit(f"var {result} = _checked_add({lv}, {rv})"),
                emit(f"var {tag}: Int = -1"),emit(f"var {slot}: Int = -1"),
                emit(f"if {lv}.byte_length() == 0:"),emit(f"    {tag} = {rt}"),emit(f"    {slot} = {rs}"),
                emit(f"elif {rv}.byte_length() == 0:"),emit(f"    {tag} = {lt}"),emit(f"    {slot} = {ls}")]
            self.var_types[result]="String"
            return lines,result,tag,slot
        if kind=="helper":
            callee=node.func.id
            callee_plan=self.return_origins[callee]
            if node.keywords or len(node.args)!=len(callee_plan.arguments) or not callee_plan.scalar or callee_plan.reason:
                raise ASTTranspileError("Unproven helper return provenance")
            if (
                len(node.args) == 1
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in self.stack_reused_lists
                and callee in self.ptr_single_arg_funcs
            ):
                _rl_a = node.args[0].id
                _ptr_call = f"_ptr_{callee}(_rl_ptr(_rl_st_{_rl_a}.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_{_rl_a}, _rl_cnt_{_rl_a}), _rl_cnt_{_rl_a}, False)"
                if not callee_plan.returned:
                    value = plan.temporary()
                    return [emit(f"var {value} = {_ptr_call}[0]")], value, "-1", "-1"
                result, tag, slot, value = (plan.temporary() for _ in range(4))
                lines = [
                    emit(f"var {result} = {_ptr_call}"),
                    emit(f"var {tag} = -1 if {result}[1] == 0 else {result}[1]"),
                    emit(f"var {slot} = -1 if {result}[1] == 0 else {result}[2]"),
                    emit(f"var {value} = {result}[0]"),
                ]
                return lines, value, tag, slot
            lines=[]
            values=[]
            owners=[]
            callee_pystr = self.func_pystr_params.get(callee, set())
            for arg_idx, arg in enumerate(node.args):
                prep,value,tag,slot=self._origin_expr(arg)
                lines.extend(prep)
                tmp=plan.temporary()
                val_type = self.var_types.get(value)
                if arg_idx in callee_pystr:
                    value = value if val_type == "_PyStr" else f"_PyStr({value})"
                else:
                    value=value+".to_string()" if val_type=="_PyStr" else value
                lines.append(emit(f"var {tmp} = {value}"))
                values.append(tmp)
                owners.append((tag,slot))
            result,tag,slot,value=(plan.temporary() for _ in range(4))
            # A helper with fresh-only returns uses the ordinary native ABI.
            if not callee_plan.returned:
                use_bs = len(values) == 1 and callee in self.bytespan_helpers and self.var_types.get(values[0]) == "_ByteSpan"
                cfn = f"_bs_{callee}" if use_bs else f"_native_{callee}"
                lines.append(emit(f"var {value} = {cfn}({', '.join(values)})"))
                return lines,value,"-1","-1"
            lines += [emit(f"var {result} = {self.tagged_names[callee]}({', '.join(values)})"),
                emit(f"var {tag} = {result}[1]"),emit(f"var {slot} = {result}[2]")]
            for index,(owner,item) in enumerate(owners):
                lines += [emit(f"if {result}[1] == {index}:"),emit(f"    {tag} = {owner}"),emit(f"    {slot} = {item}")]
            lines.append(emit(f"var {value} = {result}[0]"))
            _hlt_c = parse_local_tuple_type(callee_plan.fn.returns) if callee in self.helper_names else None
            self.var_types[value] = _hlt_c[1] if _hlt_c is not None else parse_type_annotation(callee_plan.fn.returns)[1]
            return lines,value,tag,slot
        if (
            self.ptr_buffer_safe_mode
            and plan is not None
            and (plan.origins(node) <= (plan.layout.canonical_tokens | plan.ptr_buf_req_ids))
        ):
            return [], self.visit_expr(node), "-1", "-1"
        raise ASTTranspileError("Unproven return expression")

    def _iter_target_np_map(self, target: ast.AST, iter_node: ast.AST) -> Dict[str, str]:
        out: Dict[str, str] = {}

        def _bind(tgt: ast.AST, it: ast.AST) -> None:
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Name):
                if it.func.id == "reversed" and len(it.args) == 1:
                    _bind(tgt, it.args[0])
                    return
                if it.func.id == "enumerate" and it.args and isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == 2:
                    _bind(tgt.elts[1], it.args[0])
                    return
                if it.func.id == "zip" and isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == len(it.args):
                    for sub_t, sub_it in zip(tgt.elts, it.args):
                        _bind(sub_t, sub_it)
                    return
            if isinstance(it, ast.Name) and it.id in self.active_ptr_lens:
                for nm in _return_origin._extract_target_names(tgt):
                    out[nm] = f"_np_{it.id}"

        _bind(target, iter_node)
        return out

    @staticmethod
    def _inject_for_np_upd(loop_code: str, ptr_np_upd: str) -> str:
        lines_f = loop_code.splitlines()
        if lines_f:
            for_idx = next((k for k, ln in enumerate(lines_f) if ln.lstrip().startswith(("for ", "while "))), 0)
            upd_ind = "\n".join("    " + ul for ul in ptr_np_upd.splitlines())
            lines_f.insert(for_idx + 1, upd_ind)
            return "\n".join(lines_f)
        return loop_code

    def _emit_ptr_np_update(self, node: ast.stmt) -> Optional[str]:
        if not self.ptr_np_tracking:
            return None
        targets = _return_origin._targets(node)
        upds = []
        if isinstance(node, ast.AnnAssign) and targets:
            tname = targets[0]
            if tname in self.ptr_np_vars:
                rhs_np = self._emit_is_np(node.value) if node.value is not None else "False"
                upds.append(f"{self.indent()}{self.ptr_np_prefix}{tname} = {rhs_np}")
        elif isinstance(node, ast.Assign) and targets:
            rhs_np = self._emit_is_np(node.value)
            for tname in targets:
                if tname in self.ptr_np_vars:
                    upds.append(f"{self.indent()}{self.ptr_np_prefix}{tname} = {rhs_np}")
        elif isinstance(node, ast.AugAssign) and targets:
            tname = targets[0]
            if tname in self.ptr_np_vars:
                lhs_np = f"{self.ptr_np_prefix}{tname}"
                rhs_np = self._emit_is_np(node.value)
                upds.append(f"{self.indent()}{lhs_np} = {self._or_np_expr(lhs_np, rhs_np)}")
        elif isinstance(node, ast.For):
            t_np_map = self._iter_target_np_map(node.target, node.iter)
            for tname in _return_origin._extract_target_names(node.target):
                if tname in self.ptr_np_vars:
                    upds.append(f"{self.indent()}{self.ptr_np_prefix}{tname} = {t_np_map.get(tname, 'False')}")
        return "\n".join(upds) if upds else None

    def _apply_range_bounds(self, var_name: str, rargs: List[ast.expr], unmutated: bool) -> None:
        if not unmutated:
            return
        start_min = 0
        stop_node = None
        if len(rargs) == 1:
            stop_node = rargs[0]
        elif len(rargs) == 2:
            c0 = _opt_analysis._is_exact_int_const(rargs[0])
            if c0 is not None and c0 >= 0:
                start_min = c0
                stop_node = rargs[1]
        if stop_node is not None and start_min >= 0:
            self.var_min_val[var_name] = start_min
            lst = self.bound_facts.setdefault(var_name, [])
            c_stop = _opt_analysis._is_exact_int_const(stop_node)
            if c_stop is not None and c_stop > 0:
                for seq_n, flen in self.fixed_seq_lens.items():
                    if flen >= c_stop:
                        lst.append((seq_n, -start_min, flen - c_stop))
            elif isinstance(stop_node, ast.Name):
                if stop_node.id in self.seq_len_vars:
                    for seq_n in self.seq_len_vars[stop_node.id]:
                        lst.append((seq_n, -start_min, 0))
                for pl_seq, (pl_v, pl_off) in self.plus_len_seqs.items():
                    if pl_v == stop_node.id and pl_off >= 0:
                        lst.append((pl_seq, -start_min, pl_off))
            elif isinstance(stop_node, ast.Call) and isinstance(stop_node.func, ast.Name) and stop_node.func.id == "len" and len(stop_node.args) == 1 and isinstance(stop_node.args[0], ast.Name):
                sn0 = stop_node.args[0].id
                if sn0 in self.ro_seqs:
                    for seq_n in self.eq_len_groups.get(sn0, {sn0}):
                        lst.append((seq_n, -start_min, 0))
                if sn0 in self.plus_len_seqs:
                    lst.append((sn0, -start_min, 0))
            elif isinstance(stop_node, ast.BinOp) and isinstance(stop_node.op, ast.Add):
                c_add = _opt_analysis._is_exact_int_const(stop_node.right)
                bv = stop_node.left.id if isinstance(stop_node.left, ast.Name) else None
                if bv is None:
                    c_add = _opt_analysis._is_exact_int_const(stop_node.left)
                    bv = stop_node.right.id if isinstance(stop_node.right, ast.Name) else None
                if bv is not None and c_add is not None and c_add >= 0:
                    if bv in self.seq_len_vars:
                        for seq_n in self.seq_len_vars[bv]:
                            lst.append((seq_n, -start_min, -c_add))
                    for pl_seq, (pl_v, pl_off) in self.plus_len_seqs.items():
                        if pl_v == bv and pl_off >= c_add:
                            lst.append((pl_seq, -start_min, pl_off - c_add))
            elif isinstance(stop_node, ast.BinOp) and isinstance(stop_node.op, ast.Sub):
                c_sub = _opt_analysis._is_exact_int_const(stop_node.right)
                if isinstance(stop_node.left, ast.Name) and c_sub is not None and c_sub >= 0:
                    bv = stop_node.left.id
                    for pl_seq, (pl_v, pl_off) in self.plus_len_seqs.items():
                        if pl_v == bv and pl_off >= -c_sub:
                            lst.append((pl_seq, -start_min, pl_off + c_sub))

    def _collect_safe_local_strviews(
        self,
        func_def: ast.FunctionDef,
        root_sv: Set[str],
        root_sv_lists: Optional[Set[str]] = None,
    ) -> Set[str]:
        self.hoisted_strview_lists = {}
        self.strview_split_lists = set()
        self.case_strview_vars = {}
        if not root_sv and not root_sv_lists:
            return set()
        sv_list_names = set(root_sv_lists) if root_sv_lists else set()
        def_count: Dict[str, int] = {}
        bad_vars: Set[str] = set()
        parent_map: Dict[int, ast.AST] = {}
        for parent in _opt_analysis.fast_walk(func_def):
            for child in ast.iter_child_nodes(parent):
                parent_map[id(child)] = parent

        load_names = {
            n.id for n in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        }
        discard_ok = "_" not in load_names

        def _is_ascii_char_lit(e: ast.expr) -> Optional[str]:
            if isinstance(e, ast.Constant) and isinstance(e.value, str) and len(e.value) == 1 and ord(e.value) < 128:
                return e.value
            return None

        def _is_str_chain_base(ex: ast.expr, cur_sv: Set[str], cur_split_lists: Optional[Set[str]] = None) -> bool:
            if isinstance(ex, ast.Name):
                return ex.id in cur_sv
            if (
                cur_split_lists
                and isinstance(ex, ast.Subscript)
                and isinstance(ex.value, ast.Name)
                and ex.value.id in cur_split_lists
                and not isinstance(ex.slice, ast.Slice)
                and isinstance(ex.ctx, ast.Load)
            ):
                return True
            if (
                isinstance(ex, ast.Call)
                and isinstance(ex.func, ast.Attribute)
                and not ex.keywords
                and (
                    (ex.func.attr in ("strip", "lstrip", "rstrip") and len(ex.args) <= 1)
                    or (ex.func.attr in ("removeprefix", "removesuffix") and len(ex.args) == 1)
                )
            ):
                return _is_str_chain_base(ex.func.value, cur_sv, cur_split_lists)
            return _is_safe_split_sub_sv(ex, cur_sv, cur_split_lists)

        def _is_safe_split_sub_sv(ex: ast.expr, cur_sv: Set[str], cur_split_lists: Optional[Set[str]] = None) -> bool:
            if not (isinstance(ex, ast.Subscript) and isinstance(ex.slice, ast.Constant) and type(ex.slice.value) is int):
                return False
            k_i = ex.slice.value
            call = ex.value
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)):
                return False
            if call.func.attr in ("partition", "rpartition"):
                return k_i in (0, 1, 2, -1, -2, -3) and not call.keywords and len(call.args) == 1 and _is_str_chain_base(call.func.value, cur_sv, cur_split_lists)
            if call.func.attr in ("split", "rsplit") and k_i in (0, -1):
                if len(call.args) > 2 or any(kw.arg not in ("sep", "maxsplit") for kw in call.keywords):
                    return False
                sep_n = call.args[0] if len(call.args) >= 1 else next((kw.value for kw in call.keywords if kw.arg == "sep"), None)
                max_n = call.args[1] if len(call.args) >= 2 else next((kw.value for kw in call.keywords if kw.arg == "maxsplit"), None)
                if max_n is not None and not (isinstance(max_n, ast.UnaryOp) and isinstance(max_n.op, ast.USub) and isinstance(max_n.operand, ast.Constant) and max_n.operand.value == 1) and not (isinstance(max_n, ast.Constant) and type(max_n.value) is int and max_n.value < 0):
                    if k_i != 0 or call.func.attr != "split":
                        return False
                has_sep = not (sep_n is None or (isinstance(sep_n, ast.Constant) and sep_n.value is None))
                if has_sep and (not (isinstance(sep_n, ast.Constant) and isinstance(sep_n.value, str) and len(sep_n.value.encode("utf-8")) == 1)):
                    if k_i == -1 and call.func.attr == "split":
                        return False
                    if k_i == 0 and call.func.attr == "rsplit":
                        return False
                return _is_str_chain_base(call.func.value, cur_sv, cur_split_lists)
            return False

        for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
            if isinstance(node, ast.Assign):
                if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    vn = node.targets[0].id
                    def_count[vn] = def_count.get(vn, 0) + 1
                elif (
                    len(node.targets) == 1
                    and isinstance(node.targets[0], (ast.Tuple, ast.List))
                    and len(node.targets[0].elts) == 3
                    and all(isinstance(t, ast.Name) for t in node.targets[0].elts)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Attribute)
                    and node.value.func.attr in ("partition", "rpartition")
                    and not node.value.keywords
                    and len(node.value.args) == 1
                ):
                    for t in node.targets[0].elts:
                        vn = t.id  # type: ignore[union-attr]
                        if not (discard_ok and vn == "_"):
                            def_count[vn] = def_count.get(vn, 0) + 1
                else:
                    for t in node.targets:
                        for sub in _opt_analysis.fast_walk(t):
                            if isinstance(sub, ast.Name):
                                bad_vars.add(sub.id)
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Name):
                    vn = node.target.id
                    def_count[vn] = def_count.get(vn, 0) + 1
                else:
                    bad_vars.update(n.id for n in _opt_analysis.fast_walk(node.target) if isinstance(n, ast.Name))
            elif isinstance(node, ast.AugAssign):
                for sub in _opt_analysis.fast_walk(node.target):
                    if isinstance(sub, ast.Name):
                        bad_vars.add(sub.id)
            elif isinstance(node, ast.For):
                if isinstance(node.target, ast.Name):
                    vn = node.target.id
                    def_count[vn] = def_count.get(vn, 0) + 1
                elif (
                    isinstance(node.target, (ast.Tuple, ast.List))
                    and len(node.target.elts) == 2
                    and all(isinstance(t, ast.Name) for t in node.target.elts)
                    and isinstance(node.iter, ast.Call)
                    and isinstance(node.iter.func, ast.Name)
                    and node.iter.func.id == "enumerate"
                    and node.iter.args
                    and isinstance(node.iter.args[0], ast.Name)
                    and node.iter.args[0].id in sv_list_names
                ):
                    vn_el = node.target.elts[1].id  # type: ignore[union-attr]
                    def_count[vn_el] = def_count.get(vn_el, 0) + 1
                else:
                    for sub in _opt_analysis.fast_walk(node.target):
                        if isinstance(sub, ast.Name):
                            bad_vars.add(sub.id)
            elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
                bad_vars.add(node.value.id)
            elif isinstance(node, ast.Name):
                par = parent_map.get(id(node))
                # Exclude user-defined function args / collection escapes if needed; conversions exist,
                # but skip direct subscript / return-str-var confusion if referenced outside defining For body
                if isinstance(par, ast.Subscript) and par.value is node:
                    bad_vars.add(node.id)

        # Ensure For targets are not read outside their For loop body
        for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
            if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                vn = node.target.id
                if def_count.get(vn, 0) == 1 and vn not in bad_vars:
                    in_body_ids = {id(x) for x in _opt_analysis.fast_walk(ast.Module(body=node.body, type_ignores=[]))} | {id(node.target)}
                    for other in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
                        if isinstance(other, ast.Name) and other.id == vn and id(other) not in in_body_ids:
                            bad_vars.add(vn)
                            break

        fused_split_aliases: Set[str] = set()
        for blk_parent in [ast.Module(body=func_def.body, type_ignores=[])] + [
            n for n in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))
            if isinstance(n, (ast.For, ast.While, ast.If))
        ]:
            for blk in (
                [blk_parent.body]
                if not isinstance(blk_parent, ast.If)
                else [blk_parent.body, blk_parent.orelse]
            ):
                for idx_b in range(len(blk) - 1):
                    sb1, sb2 = blk[idx_b], blk[idx_b + 1]
                    if isinstance(sb2, ast.For) and isinstance(sb2.iter, ast.Name) and not sb2.orelse:
                        t_nm = None
                        v_cl = None
                        if isinstance(sb1, ast.Assign) and len(sb1.targets) == 1 and isinstance(sb1.targets[0], ast.Name) and isinstance(sb1.value, ast.Call):
                            t_nm, v_cl = sb1.targets[0].id, sb1.value
                        elif isinstance(sb1, ast.AnnAssign) and isinstance(sb1.target, ast.Name) and isinstance(sb1.value, ast.Call):
                            t_nm, v_cl = sb1.target.id, sb1.value
                        if (
                            t_nm is not None
                            and t_nm == sb2.iter.id
                            and def_count.get(t_nm, 0) == 1
                            and isinstance(v_cl.func, ast.Attribute)
                            and v_cl.func.attr in ("split", "splitlines")
                            and isinstance(v_cl.func.value, ast.Name)
                            and v_cl.func.value.id in root_sv
                            and not any(isinstance(nd, ast.Name) and nd.id == t_nm for nd in _opt_analysis.fast_walk(ast.Module(body=sb2.body, type_ignores=[])))
                            and not any(isinstance(nd, ast.Name) and nd.id == t_nm for rem in blk[idx_b + 2:] for nd in _opt_analysis.fast_walk(rem))
                        ):
                            fused_split_aliases.add(t_nm)

        # Fixed-point propagate root_sv through:
        # 1) for v in src.splitlines()/split(sep) (or single-use alias `rows = root.split(...)`)
        # 2) v = src.strip/lstrip/rstrip(...) (v single-def, not bad, str annotation if AnnAssign)
        sv_vars = set(root_sv)
        changed = True
        for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
            if (
                isinstance(node, ast.For)
                and isinstance(node.target, (ast.Tuple, ast.List))
                and len(node.target.elts) == 2
                and all(isinstance(t, ast.Name) for t in node.target.elts)
                and isinstance(node.iter, ast.Call)
                and isinstance(node.iter.func, ast.Name)
                and node.iter.func.id == "enumerate"
                and node.iter.args
                and isinstance(node.iter.args[0], ast.Name)
                and node.iter.args[0].id in sv_list_names
            ):
                vn_el = node.target.elts[1].id  # type: ignore[union-attr]
                if def_count.get(vn_el, 0) == 1 and vn_el not in bad_vars:
                    in_body_ids = {id(x) for x in _opt_analysis.fast_walk(ast.Module(body=node.body, type_ignores=[]))} | {id(x) for x in _opt_analysis.fast_walk(node.target)}
                    if not any(isinstance(other, ast.Name) and other.id == vn_el and id(other) not in in_body_ids for other in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))):
                        sv_vars.add(vn_el)

        while changed:
            changed = False
            for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
                if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
                    vn = node.target.id
                    if def_count.get(vn, 0) == 1 and vn not in bad_vars and vn not in sv_vars:
                        if isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Attribute):
                            if node.iter.func.attr in ("splitlines", "split") and _is_str_chain_base(node.iter.func.value, sv_vars):
                                sv_vars.add(vn)
                                changed = True
                        elif isinstance(node.iter, ast.Name) and (node.iter.id in fused_split_aliases or node.iter.id in sv_list_names or node.iter.id in self.strview_split_lists):
                            sv_vars.add(vn)
                            changed = True
                        elif (
                            isinstance(node.iter, ast.Call)
                            and isinstance(node.iter.func, ast.Name)
                            and node.iter.func.id == "reversed"
                            and len(node.iter.args) == 1
                            and not node.iter.keywords
                            and isinstance(node.iter.args[0], ast.Name)
                            and node.iter.args[0].id in sv_list_names
                        ):
                            sv_vars.add(vn)
                            changed = True
                elif (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], (ast.Tuple, ast.List))
                    and len(node.targets[0].elts) == 3
                    and all(isinstance(t, ast.Name) for t in node.targets[0].elts)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Attribute)
                    and node.value.func.attr in ("partition", "rpartition")
                    and not node.value.keywords
                    and len(node.value.args) == 1
                    and _is_str_chain_base(node.value.func.value, sv_vars)
                ):
                    tnames = [t.id for t in node.targets[0].elts]  # type: ignore[union-attr]
                    if all((discard_ok and tn == "_") or (def_count.get(tn, 0) == 1 and tn not in bad_vars) for tn in tnames):
                        for tn in tnames:
                            if not (discard_ok and tn == "_") and tn not in sv_vars:
                                sv_vars.add(tn)
                                changed = True
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    tgt = node.targets[0] if isinstance(node, ast.Assign) else node.target
                    val = node.value
                    if isinstance(tgt, ast.Name) and val is not None:
                        vn = tgt.id
                        if isinstance(node, ast.AnnAssign):
                            if parse_local_dict_type(node.annotation) is not None or parse_local_set_type(node.annotation) is not None:
                                continue
                            _, mt, _ = parse_type_annotation(node.annotation)
                            if mt != "String":
                                continue
                        if def_count.get(vn, 0) == 1 and vn not in bad_vars and vn not in sv_vars:
                            if (
                                isinstance(val, ast.Call)
                                and isinstance(val.func, ast.Attribute)
                                and not val.keywords
                                and (
                                    (val.func.attr in ("strip", "lstrip", "rstrip") and len(val.args) <= 1)
                                    or (val.func.attr in ("removeprefix", "removesuffix") and len(val.args) == 1)
                                )
                                and _is_str_chain_base(val.func.value, sv_vars, self.strview_split_lists)
                            ) or _is_safe_split_sub_sv(val, sv_vars, self.strview_split_lists) or _is_str_chain_base(val, sv_vars, self.strview_split_lists | sv_list_names):
                                sv_vars.add(vn)
                                changed = True
            # Discover List[_StrView] split lists (top-level and inside loops)
            def _scan_split_block(stmts_blk: List[ast.stmt], scope_ids: Optional[Set[int]], outer_lp_id: Optional[int]) -> bool:
                found_new = False
                for st_i, st in enumerate(stmts_blk):
                    tgt_n: Optional[str] = None
                    val_ex: Optional[ast.expr] = None
                    if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                        tgt_n, val_ex = st.targets[0].id, st.value
                    elif isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
                        if parse_local_dict_type(st.annotation) is None and parse_local_set_type(st.annotation) is None and parse_type_annotation(st.annotation)[1] == "List[String]":
                            tgt_n, val_ex = st.target.id, st.value
                    if (
                        tgt_n is None
                        or tgt_n in self.strview_split_lists
                        or tgt_n in sv_list_names
                        or tgt_n in fused_split_aliases
                        or def_count.get(tgt_n, 0) != 1
                        or val_ex is None
                        or not isinstance(val_ex, ast.Call)
                        or not isinstance(val_ex.func, ast.Attribute)
                        or val_ex.func.attr != "split"
                        or len(val_ex.args) > 2
                        or any(kw.arg not in ("sep", "maxsplit") for kw in val_ex.keywords)
                    ):
                        continue
                    prior_ids = {id(x) for prev in stmts_blk[:st_i] for x in _opt_analysis.fast_walk(prev)}
                    outside_bad = any(
                        isinstance(nd, ast.Name)
                        and nd.id == tgt_n
                        and ((scope_ids is not None and id(nd) not in scope_ids) or id(nd) in prior_ids)
                        for nd in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))
                    )
                    if outside_bad:
                        continue
                    reads_ok = True
                    for post_st in stmts_blk[st_i + 1:]:
                        for nd in _opt_analysis.fast_walk(post_st):
                            if isinstance(nd, ast.Name) and nd.id == tgt_n:
                                if not isinstance(nd.ctx, ast.Load):
                                    reads_ok = False
                                    break
                                p = parent_map.get(id(nd))
                                if isinstance(p, ast.Subscript) and p.value is nd and not isinstance(p.slice, ast.Slice) and isinstance(p.ctx, ast.Load):
                                    continue
                                if isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id in ("len", "bool") and p.args == [nd] and not p.keywords:
                                    continue
                                if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not) and p.operand is nd:
                                    continue
                                if isinstance(p, (ast.If, ast.While, ast.IfExp)) and p.test is nd:
                                    continue
                                if isinstance(p, ast.BoolOp):
                                    continue
                                if isinstance(p, ast.For) and p.iter is nd:
                                    continue
                                if isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id == "enumerate" and p.args == [nd] and not p.keywords:
                                    gp = parent_map.get(id(p))
                                    if isinstance(gp, ast.For) and gp.iter is p:
                                        continue
                                reads_ok = False
                                break
                        if not reads_ok:
                            break
                    if not reads_ok:
                        continue
                    sep_ex = val_ex.args[0] if len(val_ex.args) >= 1 else next((kw.value for kw in val_ex.keywords if kw.arg == "sep"), None)
                    recv_ex = val_ex.func.value
                    split_ok = False
                    if _is_str_chain_base(recv_ex, sv_vars, self.strview_split_lists):
                        split_ok = True
                    elif (
                        isinstance(recv_ex, ast.Call)
                        and isinstance(recv_ex.func, ast.Attribute)
                        and recv_ex.func.attr == "replace"
                        and not recv_ex.keywords
                        and len(recv_ex.args) == 2
                        and _is_ascii_char_lit(recv_ex.args[0]) is not None
                        and _is_ascii_char_lit(recv_ex.args[1]) is not None
                        and sep_ex is not None
                        and _is_ascii_char_lit(sep_ex) == _is_ascii_char_lit(recv_ex.args[1])
                        and _is_str_chain_base(recv_ex.func.value, sv_vars, self.strview_split_lists)
                    ):
                        split_ok = True
                    elif (
                        st_i >= 1
                        and isinstance(recv_ex, ast.Name)
                        and not val_ex.keywords
                        and len(val_ex.args) == 1
                        and sep_ex is not None
                        and _is_ascii_char_lit(sep_ex) is not None
                        and def_count.get(recv_ex.id, 0) == 1
                    ):
                        p_st = stmts_blk[st_i - 1]
                        p_tgt: Optional[str] = None
                        p_val: Optional[ast.expr] = None
                        if isinstance(p_st, ast.Assign) and len(p_st.targets) == 1 and isinstance(p_st.targets[0], ast.Name):
                            p_tgt, p_val = p_st.targets[0].id, p_st.value
                        elif isinstance(p_st, ast.AnnAssign) and isinstance(p_st.target, ast.Name):
                            p_tgt, p_val = p_st.target.id, p_st.value
                        if (
                            p_tgt == recv_ex.id
                            and p_val is not None
                            and isinstance(p_val, ast.Call)
                            and isinstance(p_val.func, ast.Attribute)
                            and p_val.func.attr == "replace"
                            and not p_val.keywords
                            and len(p_val.args) == 2
                            and _is_ascii_char_lit(p_val.args[0]) is not None
                            and _is_ascii_char_lit(p_val.args[1]) == _is_ascii_char_lit(sep_ex)
                            and _is_str_chain_base(p_val.func.value, sv_vars, self.strview_split_lists)
                            and not any(
                                isinstance(nd, ast.Name) and nd.id == p_tgt
                                for rem_st in stmts_blk[st_i + 1:]
                                for nd in _opt_analysis.fast_walk(rem_st)
                            )
                            and not any(
                                isinstance(nd, ast.Name) and nd.id == p_tgt and (scope_ids is not None and id(nd) not in scope_ids)
                                for nd in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))
                            )
                        ):
                            split_ok = True
                    if split_ok:
                        self.strview_split_lists.add(tgt_n)
                        if outer_lp_id is not None:
                            self.hoisted_strview_lists.setdefault(outer_lp_id, []).append(tgt_n)
                        found_new = True
                return found_new

            if _scan_split_block(func_def.body, None, None):
                changed = True
            outer_loops = [st for st in func_def.body if isinstance(st, (ast.For, ast.While))]
            for outer_lp in outer_loops:
                inner_loops = [outer_lp] + [
                    nd for nd in _opt_analysis.fast_walk(ast.Module(body=outer_lp.body, type_ignores=[]))
                    if isinstance(nd, (ast.For, ast.While))
                ]
                for lp in inner_loops:
                    lp_body_ids = {id(x) for x in _opt_analysis.fast_walk(ast.Module(body=lp.body, type_ignores=[]))}
                    if _scan_split_block(lp.body, lp_body_ids, id(outer_lp)):
                        changed = True
                    for nd in _opt_analysis.fast_walk(ast.Module(body=lp.body, type_ignores=[])):
                        if (
                            isinstance(nd, ast.For)
                            and isinstance(nd.target, ast.Name)
                            and isinstance(nd.iter, ast.Name)
                            and nd.iter.id in self.strview_split_lists
                            and def_count.get(nd.target.id, 0) == 1
                            and nd.target.id not in bad_vars
                            and nd.target.id not in sv_vars
                        ):
                            in_lp_ids = {id(x) for x in _opt_analysis.fast_walk(ast.Module(body=nd.body, type_ignores=[]))} | {id(nd.target)}
                            if not any(isinstance(o, ast.Name) and o.id == nd.target.id and id(o) not in in_lp_ids for o in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[]))):
                                sv_vars.add(nd.target.id)
                                changed = True
        # Collect single-def `.upper()`/`.lower()` local strings used strictly in ==/!= str-literal checks
        for node in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                tgt = node.targets[0] if (isinstance(node, ast.Assign) and len(node.targets) == 1) else (node.target if isinstance(node, ast.AnnAssign) else None)
                val = node.value
                if not (isinstance(tgt, ast.Name) and val is not None):
                    continue
                vn = tgt.id
                if vn in sv_vars or vn in self.strview_split_lists or def_count.get(vn, 0) != 1:
                    continue
                if isinstance(node, ast.AnnAssign):
                    if parse_local_dict_type(node.annotation) is not None or parse_local_set_type(node.annotation) is not None or parse_type_annotation(node.annotation)[1] != "String":
                        continue
                if (
                    isinstance(val, ast.Call)
                    and isinstance(val.func, ast.Attribute)
                    and val.func.attr in ("upper", "lower")
                    and not val.keywords
                    and not val.args
                    and _is_str_chain_base(val.func.value, sv_vars, self.strview_split_lists)
                ):
                    cmps_ok = True
                    saw_read = False
                    for nd in _opt_analysis.fast_walk(ast.Module(body=func_def.body, type_ignores=[])):
                        if isinstance(nd, ast.Name) and nd.id == vn and isinstance(nd.ctx, ast.Load):
                            saw_read = True
                            p = parent_map.get(id(nd))
                            if (
                                isinstance(p, ast.Compare)
                                and len(p.ops) == 1
                                and isinstance(p.ops[0], (ast.Eq, ast.NotEq))
                            ):
                                other = p.comparators[0] if p.left is nd else (p.left if p.comparators[0] is nd else None)
                                if isinstance(other, ast.Constant) and isinstance(other.value, str):
                                    continue
                            cmps_ok = False
                            break
                    if cmps_ok and saw_read:
                        self.case_strview_vars[vn] = (val.func.attr == "upper")
        return sv_vars - root_sv

    def _is_set_iter_target(self, expr_node: Optional[ast.AST]) -> Optional[str]:
        if isinstance(expr_node, ast.Name):
            vt = self.var_types.get(self._resolve_var_name(expr_node.id))
            if self._parse_set_mojo_k(vt) is not None:
                return expr_node.id
        elif isinstance(expr_node, ast.expr) and self._parse_set_mojo_k(self._infer_expr_mojo_type(expr_node)) is not None:
            return ""
        return None

    @staticmethod
    def _ast_has_set_mutation_or_order_hazard(nodes: List[ast.AST], set_var: str) -> bool:
        for root in nodes:
            for nd in _opt_analysis.fast_walk(root):
                if set_var:
                    if isinstance(nd, ast.Call) and isinstance(nd.func, ast.Attribute):
                        if isinstance(nd.func.value, ast.Name) and nd.func.value.id == set_var:
                            if nd.func.attr in ("add", "discard", "remove", "clear", "update"):
                                return True
                    if isinstance(nd, (ast.Assign, ast.AnnAssign)):
                        for nm in _return_origin._targets(nd):
                            if nm == set_var:
                                return True
                if isinstance(nd, ast.BinOp) and isinstance(nd.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                    return True
                if isinstance(nd, ast.Subscript):
                    return True
                if isinstance(nd, ast.Call):
                    if isinstance(nd.func, ast.Name) and nd.func.id in ("abs", "min", "max", "len", "int", "float", "bool", "str"):
                        continue
                    return True
        return False

    def _set_for_body_is_order_independent(self, loop: ast.For, set_var: str) -> bool:
        if loop.orelse or not isinstance(loop.target, ast.Name):
            return False
        if self._ast_has_set_mutation_or_order_hazard(loop.body, set_var):
            # Allow a single target_set.add(x) if target_set != set_var; check below cleanly
            pass

        def _pure_expr_ok(e: ast.AST) -> bool:
            for nd in _opt_analysis.fast_walk(e):
                if isinstance(nd, (ast.Subscript, ast.Call, ast.ListComp, ast.GeneratorExp, ast.DictComp, ast.SetComp)):
                    return False
                if isinstance(nd, ast.BinOp) and isinstance(nd.op, (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
                    return False
            return True

        def _stmts_ok(stmts: List[ast.stmt]) -> bool:
            for st in stmts:
                if isinstance(st, ast.If):
                    if not _pure_expr_ok(st.test):
                        return False
                    if not _stmts_ok(st.body) or not _stmts_ok(st.orelse):
                        return False
                elif isinstance(st, ast.AugAssign) and isinstance(st.target, ast.Name):
                    if st.target.id == set_var:
                        return False
                    if not isinstance(st.op, (ast.Add, ast.BitXor, ast.BitOr, ast.BitAnd)):
                        return False
                    tgt_t = self.var_types.get(st.target.id)
                    if tgt_t != "Int":
                        return False
                    if not _pure_expr_ok(st.value):
                        return False
                elif (
                    isinstance(st, ast.Expr)
                    and isinstance(st.value, ast.Call)
                    and isinstance(st.value.func, ast.Attribute)
                    and st.value.func.attr in ("add", "discard")
                    and isinstance(st.value.func.value, ast.Name)
                    and st.value.func.value.id != set_var
                    and self._parse_set_mojo_k(self.var_types.get(st.value.func.value.id)) is not None
                    and len(st.value.args) == 1
                    and not st.value.keywords
                    and _pure_expr_ok(st.value.args[0])
                ):
                    continue
                else:
                    return False
            return True

        return _stmts_ok(loop.body)

    def _prepare_for_iter(
        self,
        target: ast.expr,
        iter_node: ast.expr,
        body_mutated: Set[str],
        use_comp_temps: bool = False,
        allow_comp_strview: bool = False,
    ) -> Tuple[List[str], str, List[str], List[Tuple[str, str]], Set[str], Dict[str, str], Optional[Tuple[str, List[str]]]]:
        ind = self.indent()
        setup_lines: List[str] = []
        body_prefix: List[str] = []
        bound_types: List[Tuple[str, str]] = []
        orig_names: Set[str] = set()
        remaps: Dict[str, str] = {}

        def _emit_name(py_n: str) -> str:
            orig_names.add(py_n)
            if use_comp_temps:
                tmp_n = self._next_tmp(f"_lc_{py_n}")
                remaps[py_n] = tmp_n
                self._comp_var_map[py_n] = tmp_n
                return tmp_n
            return py_n

        def _hold_if_needed(src_node: ast.expr, tag_pfx: str) -> Tuple[str, Optional[str]]:
            expr_s = self.visit_expr(src_node)
            is_comp_alias = isinstance(src_node, ast.Name) and src_node.id in self._comp_var_map
            if not isinstance(src_node, ast.Name) or expr_s in self._owned_tmps:
                hvar = self._next_tmp(tag_pfx)
                src_t = self._infer_expr_mojo_type(src_node)
                is_rvalue = isinstance(
                    src_node,
                    (ast.Call, ast.List, ast.ListComp, ast.Dict, ast.DictComp, ast.Set, ast.SetComp, ast.BinOp, ast.JoinedStr),
                ) or (isinstance(src_node, ast.Subscript) and isinstance(src_node.slice, ast.Slice))
                is_non_ic = src_t in ("String", "_PyStr") or (src_t is not None and src_t.startswith(("List[", "Dict[", "Set[")))
                mv = "^" if expr_s in self._owned_tmps else ("" if is_rvalue else (".copy()" if is_non_ic else ""))
                setup_lines.append(f"{ind}var {hvar} = {expr_s}{mv}")
                return hvar, None
            return expr_s, (None if is_comp_alias else src_node.id)  # type: ignore[union-attr]

        def _bind_seq_var(tgt_orig: str, acc_expr: str, elem_t: str, seq_name: Optional[str]) -> None:
            tgt_v = _emit_name(tgt_orig)
            if elem_t == "_StrView":
                if tgt_orig in self.safe_local_strview_vars:
                    bound_types.append((tgt_v, "_StrView"))
                    body_prefix.append(f"{ind}    var {tgt_v}: _StrView = {acc_expr}")
                else:
                    bound_types.append((tgt_v, "String"))
                    body_prefix.append(f"{ind}    var {tgt_v}: String = {acc_expr}.to_string()")
                return
            bound_types.append((tgt_v, elem_t))
            if elem_t == "_PyStr" and tgt_orig not in body_mutated:
                body_prefix.append(f"{ind}    ref {tgt_v} = {acc_expr}")
            elif elem_t in ("String", "_PyStr") or elem_t.startswith("List["):
                body_prefix.append(f"{ind}    var {tgt_v} = {acc_expr}.copy()")
            else:
                body_prefix.append(f"{ind}    var {tgt_v}: {elem_t} = {acc_expr}")

        def _prepare_seq_reader(seq_node: ast.expr, ctx_label: str) -> Tuple[str, str, Any, Optional[str]]:
            rev_inner = self._analyze_reversed_iter(seq_node)
            if rev_inner is not None:
                r_len_expr, elem_t, r_acc_fn, sname = _prepare_seq_reader(rev_inner, "reversed()")
                rv_l = self._next_tmp("_rvl")
                setup_lines.append(f"{ind}var {rv_l}: Int = {r_len_expr}")
                return rv_l, elem_t, (lambda k, lv=rv_l, af=r_acc_fn: af(f"({lv} - 1 - {k})")), sname

            if isinstance(seq_node, ast.Call) and isinstance(seq_node.func, ast.Name) and seq_node.func.id == "range":
                if seq_node.keywords or not (1 <= len(seq_node.args) <= 3):
                    raise ASTTranspileError(f"Unsupported range() call in {ctx_label}")
                for ra in seq_node.args:
                    if self._infer_expr_mojo_type(ra) == "Float64":
                        raise ASTTranspileError("range() integer step/bounds cannot be float")
                if len(seq_node.args) == 1:
                    stop_v = self._next_tmp("_zr_e")
                    setup_lines.append(f"{ind}var {stop_v}: Int = {self.visit_expr(seq_node.args[0])}")
                    len_v = f"({stop_v} if {stop_v} > 0 else 0)"
                    return len_v, "Int", (lambda k: k), None
                start_v = self._next_tmp("_zr_s")
                stop_v = self._next_tmp("_zr_e")
                setup_lines.append(f"{ind}var {start_v}: Int = {self.visit_expr(seq_node.args[0])}")
                setup_lines.append(f"{ind}var {stop_v}: Int = {self.visit_expr(seq_node.args[1])}")
                if len(seq_node.args) == 2:
                    len_expr = f"_py_range_len({start_v}, {stop_v}, 1)"
                    len_v = self._next_tmp("_zr_l")
                    setup_lines.append(f"{ind}var {len_v}: Int = {len_expr}")
                    return len_v, "Int", (lambda k, sv=start_v: f"({sv} + {k})"), None
                step_v = self._next_tmp("_zr_st")
                setup_lines.append(f"{ind}var {step_v}: Int = {self.visit_expr(seq_node.args[2])}")
                len_v = self._next_tmp("_zr_l")
                setup_lines.append(f"{ind}var {len_v}: Int = _py_range_len({start_v}, {stop_v}, {step_v})")
                return len_v, "Int", (lambda k, sv=start_v, stv=step_v: f"_checked_add({sv}, _checked_mul({k}, {stv}))"), None

            seq_t = self._infer_expr_mojo_type(seq_node)
            if seq_t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                seq_expr, _ = _hold_if_needed(seq_node, "_it_s")
                cp_v = self._next_tmp("_zcp")
                if seq_t == "String":
                    setup_lines.append(f"{ind}var {cp_v} = List[Codepoint](capacity={seq_expr}.byte_length())")
                    setup_lines.append(f"{ind}for _cp_it in {seq_expr}.codepoints():")
                    setup_lines.append(f"{ind}    {cp_v}.append(_cp_it)")
                elif seq_t == "_StrView":
                    setup_lines.append(f"{ind}var {cp_v} = List[Codepoint](capacity={seq_expr}._cplen)")
                    setup_lines.append(f"{ind}for _cp_it in {seq_expr}.as_slice().codepoints():")
                    setup_lines.append(f"{ind}    {cp_v}.append(_cp_it)")
                else:
                    setup_lines.append(f"{ind}var {cp_v} = {seq_expr}.codepoints()")
                return f"len({cp_v})", "Codepoint", (lambda k, cv=cp_v: f"{cv}[{k}]"), None

            if isinstance(seq_node, ast.Tuple):
                if not seq_node.elts:
                    return "0", "Int", (lambda k: "0"), None
                elt_ts = [self._normalize_list_elem_type(self._infer_expr_mojo_type(e)) for e in seq_node.elts]
                if "Float64" in elt_ts:
                    elem_t = "Float64"
                elif elt_ts[0] in ("Int", "Bool", "String") and all(t == elt_ts[0] or (elt_ts[0] in ("Int", "Bool") and t in ("Int", "Bool")) for t in elt_ts):
                    elem_t = "Int" if "Int" in elt_ts else elt_ts[0]  # type: ignore[assignment]
                else:
                    raise ASTTranspileError(f"Unsupported heterogeneous tuple in {ctx_label}")
                tp_l = self._next_tmp("_it_tpl")
                setup_lines.append(f"{ind}var {tp_l} = List[{elem_t}](capacity={len(seq_node.elts)})")
                for e in seq_node.elts:
                    et = self._infer_expr_mojo_type(e)
                    ec = self.visit_expr(e)
                    coerced = self._coerce_typed_val(ec, et, elem_t)
                    if ec in self._owned_tmps and coerced == ec:
                        coerced = f"{coerced}^"
                    elif elem_t == "String" and isinstance(e, ast.Name) and et == "String":
                        coerced = f"{coerced}.copy()"
                    setup_lines.append(f"{ind}{tp_l}.append({coerced})")
                return f"len({tp_l})", elem_t, (lambda k, lv=tp_l: f"{lv}[{k}]"), None

            d_iter = self._analyze_dict_iter(seq_node)
            if d_iter is not None:
                dkind, d_node, k_t, v_t = d_iter
                if dkind == "items":
                    raise ASTTranspileError(f"dict.items() not supported as nested sequence reader in {ctx_label}")
                d_expr, _ = _hold_if_needed(d_node, "_it_d")
                el_t = k_t if dkind == "keys" else v_t
                dl_v = self._next_tmp("_it_dl")
                setup_lines.append(f"{ind}var {dl_v} = List[{el_t}]()")
                src_m = "keys()" if dkind == "keys" else "values()"
                setup_lines.append(f"{ind}for _di_e in {d_expr}.{src_m}:")
                item_push = "_di_e.copy()" if el_t == "String" else "_di_e"
                setup_lines.append(f"{ind}    {dl_v}.append({item_push})")
                return f"len({dl_v})", el_t, (lambda k, lv=dl_v: f"{lv}[{k}]"), None

            elem_t = self._iter_elem_mojo_type(seq_node, seq_t)
            if elem_t is None:
                raise ASTTranspileError(f"Unsupported iterable in {ctx_label}")
            seq_expr, seq_name = _hold_if_needed(seq_node, "_it_seq")
            if seq_name and seq_name in self.active_ptr_lens:
                len_expr = self.active_ptr_lens[seq_name]
                if seq_name in self.active_ptr_strides:
                    acc_fmt = "{seq}[unsafe_offset=({k}) * " + self.active_ptr_strides[seq_name] + "]"
                else:
                    acc_fmt = "{seq}[unsafe_offset={k}]"
            elif seq_name and seq_name in self.static_tuple_lens:
                len_expr = str(self.static_tuple_lens[seq_name])
                acc_fmt = "{seq}[unsafe_offset={k}]" if seq_name in self.dp_ptr_slots else "{seq}[{k}]"
            elif seq_name and seq_name in self.stack_reused_lists:
                raise ASTTranspileError(f"{ctx_label} over stack-reused list requires Python fallback")
            else:
                len_expr = str(self.fixed_seq_lens[seq_name]) if (seq_name and seq_name in self.fixed_seq_lens) else f"len({seq_expr})"
                acc_fmt = "{seq}[{k}]"
            return len_expr, elem_t, (lambda k, se=seq_expr, af=acc_fmt: af.format(seq=se, k=k)), seq_name

        def _prepare_zip_block(z_seqs: List[ast.expr], z_strict: bool, k_v: str, z_target: ast.expr) -> Tuple[str, Optional[Tuple[str, List[str]]]]:
            if not (isinstance(z_target, (ast.Tuple, ast.List)) and len(z_target.elts) == len(z_seqs) and all(isinstance(e, ast.Name) for e in z_target.elts)):
                raise ASTTranspileError("zip() requires a matching tuple of variable targets")
            seen_t = set()
            for te in z_target.elts:
                tn = te.id  # type: ignore[union-attr]
                if tn in seen_t:
                    raise ASTTranspileError("zip() duplicate target variable requires Python")
                seen_t.add(tn)
            readers = [_prepare_seq_reader(sn, "zip()") for sn in z_seqs]
            len_vars: List[str] = []
            for idx_z, (len_expr, _, _, _) in enumerate(readers):
                lv = self._next_tmp(f"_zl_{idx_z}")
                setup_lines.append(f"{ind}var {lv}: Int = {len_expr}")
                len_vars.append(lv)
            min_v = self._next_tmp("_zmin")
            setup_lines.append(f"{ind}var {min_v}: Int = {len_vars[0]}")
            for lv in len_vars[1:]:
                setup_lines.append(f"{ind}if {lv} < {min_v}:")
                setup_lines.append(f"{ind}    {min_v} = {lv}")
            strict_ret: Optional[Tuple[str, List[str]]] = None
            if z_strict and len(len_vars) >= 2:
                broke_v = self._next_tmp("_zb")
                setup_lines.append(f"{ind}var {broke_v}: Bool = False")
                chk = " or ".join(f"{lv} != {len_vars[0]}" for lv in len_vars[1:])
                post_l = [
                    f"{ind}if not {broke_v}:",
                    f"{ind}    if {chk}:",
                    f'{ind}        raise Error("HOTLOOP_VALUE_ERROR: zip() argument has mismatched length")',
                ]
                strict_ret = (broke_v, post_l)
            for t_elt, (_, elem_t, acc_fn, sname) in zip(z_target.elts, readers):
                _bind_seq_var(t_elt.id, acc_fn(k_v), elem_t, sname)  # type: ignore[union-attr]
            return min_v, strict_ret

        zip_info = self._analyze_zip_iter(iter_node)
        if zip_info is not None:
            z_seqs, z_strict = zip_info
            k_v = self._next_tmp("_zk")
            min_v, strict_ret = _prepare_zip_block(z_seqs, z_strict, k_v, target)
            header_line = f"{ind}for {k_v} in range({min_v}):"
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, strict_ret

        enum_info = self._analyze_enumerate_iter(iter_node)
        if enum_info is not None:
            if not (isinstance(target, (ast.Tuple, ast.List)) and len(target.elts) == 2 and isinstance(target.elts[0], ast.Name)):
                raise ASTTranspileError("enumerate() requires a 2-variable target (i, x)")
            idx_orig = target.elts[0].id
            seq_node, start_node = enum_info
            if start_node is not None and self._infer_expr_mojo_type(start_node) == "Float64":
                raise ASTTranspileError("enumerate() start argument must be an integer")
            sub_zip = self._analyze_zip_iter(seq_node)
            if sub_zip is not None:
                z_seqs, z_strict = sub_zip
                if idx_orig in _return_origin._extract_target_names(target.elts[1]):
                    raise ASTTranspileError("enumerate(zip()) reusing variable name across index and element")
                idx_v = _emit_name(idx_orig)
                bound_types.append((idx_v, "Int"))
                k_sym = self._next_tmp("_enk")
                start_v = None
                if start_node is not None:
                    start_v = self._next_tmp("_ens")
                    setup_lines.append(f"{ind}var {start_v}: Int = {self.visit_expr(start_node)}")
                min_v, strict_ret = _prepare_zip_block(z_seqs, z_strict, k_sym, target.elts[1])
                header_line = f"{ind}for {k_sym} in range({min_v}):"
                idx_rhs = k_sym if start_v is None else f"_checked_add({start_v}, {k_sym})"
                body_prefix.insert(0, f"{ind}    var {idx_v}: Int = {idx_rhs}")
                return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, strict_ret

            if not isinstance(target.elts[1], ast.Name):
                raise ASTTranspileError("enumerate() requires a 2-variable target (i, x)")
            elem_orig = target.elts[1].id
            if self._analyze_reversed_iter(seq_node) is not None:
                if idx_orig == elem_orig:
                    raise ASTTranspileError("enumerate() reusing identical variable name across index and collection element")
                len_expr, elem_t, acc_fn, sname = _prepare_seq_reader(seq_node, "enumerate()")
                idx_v = _emit_name(idx_orig)
                bound_types.append((idx_v, "Int"))
                k_sym = self._next_tmp("_enk")
                start_v = None
                if start_node is not None:
                    start_v = self._next_tmp("_ens")
                    setup_lines.append(f"{ind}var {start_v}: Int = {self.visit_expr(start_node)}")
                header_line = f"{ind}for {k_sym} in range({len_expr}):"
                idx_rhs = k_sym if start_v is None else f"_checked_add({start_v}, {k_sym})"
                body_prefix.append(f"{ind}    var {idx_v}: Int = {idx_rhs}")
                _bind_seq_var(elem_orig, acc_fn(k_sym), elem_t, sname)
                return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None
            idx_v = _emit_name(idx_orig)
            elem_v = idx_v if idx_orig == elem_orig else _emit_name(elem_orig)
            bound_types.append((idx_v, "Int"))

            is_range = isinstance(seq_node, ast.Call) and isinstance(seq_node.func, ast.Name) and seq_node.func.id == "range"
            seq_t = "IntRange" if is_range else self._infer_expr_mojo_type(seq_node)
            if is_range or seq_t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                step_v = self._next_tmp("_en_st")
                setup_lines.append(f"{ind}var {step_v}: Int = -1")
                start_v = None
                if start_node is not None:
                    start_v = self._next_tmp("_en_s")
                    setup_lines.append(f"{ind}var {start_v}: Int = {self.visit_expr(start_node)}")
                if is_range:
                    r_args = ", ".join(self.visit_expr(a) for a in seq_node.args)  # type: ignore[attr-defined]
                    iter_code = f"range({r_args})"
                    elem_t = "Int"
                else:
                    seq_expr, _ = _hold_if_needed(seq_node, "_en_seq")
                    iter_code = f"{seq_expr}.as_slice().codepoints()" if seq_t == "_StrView" else f"{seq_expr}.codepoints()"
                    elem_t = "Codepoint"
                bound_types.append((elem_v, elem_t))
                same_name = idx_orig == elem_orig
                loop_el = self._next_tmp("_en_el") if same_name else elem_v
                header_line = f"{ind}for {loop_el} in {iter_code}:"
                body_prefix.append(f"{ind}    {step_v} += 1")
                idx_rhs = step_v if start_v is None else f"_checked_add({start_v}, {step_v})"
                body_prefix.append(f"{ind}    var {idx_v}: Int = {idx_rhs}")
                if same_name:
                    body_prefix.append(f"{ind}    {elem_v} = {loop_el}")
                return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

            elem_t = self._iter_elem_mojo_type(seq_node, seq_t)
            if elem_t is None:
                raise ASTTranspileError("Unsupported iterable in enumerate()")
            bound_types.append((elem_v, elem_t))
            seq_expr, seq_name = _hold_if_needed(seq_node, "_en_seq")
            if seq_name and seq_name in self.active_ptr_lens:
                len_expr = self.active_ptr_lens[seq_name]
                if seq_name in self.active_ptr_strides:
                    acc_fmt = "{seq}[unsafe_offset=({k}) * " + self.active_ptr_strides[seq_name] + "]"
                else:
                    acc_fmt = "{seq}[unsafe_offset={k}]"
            elif seq_name and seq_name in self.static_tuple_lens:
                len_expr = str(self.static_tuple_lens[seq_name])
                acc_fmt = "{seq}[unsafe_offset={k}]" if seq_name in self.dp_ptr_slots else "{seq}[{k}]"
            elif seq_name and seq_name in self.stack_reused_lists:
                raise ASTTranspileError("enumerate() over stack-reused list requires Python fallback")
            else:
                len_expr = str(self.fixed_seq_lens[seq_name]) if (seq_name and seq_name in self.fixed_seq_lens) else f"len({seq_expr})"
                acc_fmt = "{seq}[{k}]"

            if start_node is None and idx_orig not in body_mutated and idx_orig != elem_orig:
                header_line = f"{ind}for {idx_v} in range({len_expr}):"
                self.var_min_val[idx_v] = 0
                if seq_name and seq_name in self.ro_seqs:
                    lst_f = self.bound_facts.setdefault(idx_v, [])
                    for gn in self.eq_len_groups.get(seq_name, {seq_name}):
                        lst_f.append((gn, 0, 0))
                k_sym = idx_v
            else:
                k_sym = self._next_tmp("_en_k")
                start_v = None
                if start_node is not None:
                    start_v = self._next_tmp("_en_s")
                    setup_lines.append(f"{ind}var {start_v}: Int = {self.visit_expr(start_node)}")
                header_line = f"{ind}for {k_sym} in range({len_expr}):"
                idx_rhs = k_sym if start_v is None else f"_checked_add({start_v}, {k_sym})"
                body_prefix.append(f"{ind}    var {idx_v}: Int = {idx_rhs}")
                if idx_orig == elem_orig:
                    raise ASTTranspileError("enumerate() reusing identical variable name across index and collection element")
            elem_acc = acc_fmt.format(seq=seq_expr, k=k_sym)
            if elem_t == "_PyStr" and elem_orig not in body_mutated:
                body_prefix.append(f"{ind}    ref {elem_v} = {elem_acc}")
            elif elem_t in ("String", "_PyStr") or elem_t.startswith("List["):
                body_prefix.append(f"{ind}    var {elem_v} = {elem_acc}.copy()")
            else:
                body_prefix.append(f"{ind}    var {elem_v}: {elem_t} = {elem_acc}")
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        d_iter_direct = self._analyze_dict_iter(iter_node)
        if d_iter_direct is not None and d_iter_direct[0] == "items":
            if not (isinstance(target, (ast.Tuple, ast.List)) and len(target.elts) == 2 and isinstance(target.elts[0], ast.Name) and isinstance(target.elts[1], ast.Name)):
                raise ASTTranspileError("dict.items() requires a 2-variable target (k, v)")
            _, d_node, k_t, v_t = d_iter_direct
            if target.elts[0].id == target.elts[1].id:
                raise ASTTranspileError("dict.items() duplicate loop target variable requires Python")
            k_v = _emit_name(target.elts[0].id)
            v_v = _emit_name(target.elts[1].id)
            bound_types.append((k_v, k_t))
            bound_types.append((v_v, v_t))
            d_expr, _ = _hold_if_needed(d_node, "_it_d")
            it_entry = self._next_tmp("_de")
            header_line = f"{ind}for {it_entry} in {d_expr}.items():"
            k_acc = f"{it_entry}.key.copy()" if k_t == "String" else f"{it_entry}.key"
            v_acc = f"{it_entry}.value.copy()" if v_t == "String" else f"{it_entry}.value"
            body_prefix.append(f"{ind}    var {k_v}: {k_t} = {k_acc}")
            body_prefix.append(f"{ind}    var {v_v}: {v_t} = {v_acc}")
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        if not isinstance(target, ast.Name):
            raise ASTTranspileError("Only simple, enumerate(), or zip() loop targets are supported")
        t_orig = target.id
        if self._analyze_reversed_iter(iter_node) is not None:
            len_expr, elem_t, acc_fn, sname = _prepare_seq_reader(iter_node, "reversed()")
            k_v = self._next_tmp("_rvk")
            header_line = f"{ind}for {k_v} in range({len_expr}):"
            _bind_seq_var(t_orig, acc_fn(k_v), elem_t, sname)
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None
        t_bind = _emit_name(t_orig)

        if isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Name) and iter_node.func.id == "range":
            range_args = [self.visit_expr(a) for a in iter_node.args]
            header_line = f"{ind}for {t_bind} in range({', '.join(range_args)}):"
            bound_types.append((t_bind, "Int"))
            self._apply_range_bounds(t_bind, iter_node.args, t_orig not in body_mutated)
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        if d_iter_direct is not None and d_iter_direct[0] in ("keys", "values"):
            dkind, d_node, k_t, v_t = d_iter_direct
            if self._is_set_iter_target(d_node) is not None:
                if use_comp_temps:
                    pass  # validated by caller _emit_iter_lowered
            d_expr, _ = _hold_if_needed(d_node, "_it_d")
            el_t = k_t if dkind == "keys" else v_t
            t_bind = _emit_name(t_orig)
            bound_types.append((t_bind, el_t))
            src_m = "keys()" if dkind == "keys" else "values()"
            if el_t == "String":
                it_entry = self._next_tmp("_de")
                header_line = f"{ind}for {it_entry} in {d_expr}.{src_m}:"
                body_prefix.append(f"{ind}    var {t_bind}: String = {it_entry}.copy()")
            else:
                header_line = f"{ind}for {t_bind} in {d_expr}.{src_m}:"
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        if isinstance(iter_node, ast.Tuple):
            len_expr, elem_t, acc_fn, sname = _prepare_seq_reader(iter_node, "tuple iteration")
            k_v = self._next_tmp("_tpk")
            header_line = f"{ind}for {k_v} in range({len_expr}):"
            _bind_seq_var(t_orig, acc_fn(k_v), elem_t, sname)
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        # Lazy zero-List iteration for s.splitlines([keepends]) and s.split(sep)
        if isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Attribute):
            _attr = iter_node.func.attr
            _src_n = iter_node.func.value
            _src_t = self._infer_expr_mojo_type(_src_n)
            if _src_t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and _attr in ("splitlines", "split"):
                def _emit_lazy_src_slice() -> str:
                    _sl_v = self._next_tmp("_sl_s")
                    _safe_name = (
                        isinstance(_src_n, ast.Name)
                        and _src_n.id not in body_mutated
                        and _src_n.id not in self._comp_var_map
                        and _src_t in ("_StrView", "_ByteSpan", "String")
                    )
                    if _safe_name:
                        _rn = self._resolve_var_name(_src_n.id)  # type: ignore[union-attr]
                        if _src_t == "_StrView":
                            setup_lines.append(f"{ind}var {_sl_v} = {_rn}.as_slice()")
                        elif _src_t == "_ByteSpan":
                            setup_lines.append(f"{ind}var {_sl_v} = StringSlice(unsafe_from_utf8=Span(unsafe_ptr={_rn}._ptr.unsafe_offset({_rn}._start), length={_rn}._len))")
                        else:
                            setup_lines.append(f"{ind}var {_sl_v} = StringSlice(unsafe_from_utf8=Span(unsafe_ptr={_rn}.as_bytes().unsafe_ptr(), length={_rn}.byte_length()))")
                    else:
                        _hold_v = self._next_tmp("_sl_h")
                        _sp, _se = self._capture_pre_stmt(lambda: self._emit_utf8_slice_expr(_src_n))
                        setup_lines.extend(_sp)
                        setup_lines.append(f"{ind}var {_hold_v}: String = String({_se})")
                        setup_lines.append(f"{ind}var {_sl_v} = StringSlice(unsafe_from_utf8=Span(unsafe_ptr={_hold_v}.as_bytes().unsafe_ptr(), length={_hold_v}.byte_length()))")
                    return _sl_v

                if _attr == "splitlines" and len(iter_node.args) <= 1:
                    _ke_n: Optional[ast.expr] = iter_node.args[0] if len(iter_node.args) == 1 else None
                    _ke_ok = True
                    for kw in iter_node.keywords:
                        if kw.arg == "keepends" and _ke_n is None:
                            _ke_n = kw.value
                        else:
                            _ke_ok = False
                    if _ke_ok:
                        if _ke_n is None:
                            _ke_c = "False"
                        else:
                            _kp, _kc = self._capture_pre_stmt(lambda: self.visit_expr(_ke_n))
                            setup_lines.extend(_kp)
                            _kt = self._infer_expr_mojo_type(_ke_n)
                            _ke_c = _kc if _kt == "Bool" else f"_py_bool({_kc})"
                        if isinstance(_src_n, ast.Name) and (
                            (not use_comp_temps and t_orig in self.safe_local_strview_vars and _src_n.id in self.param_strview_vars)
                            or (use_comp_temps and allow_comp_strview and self.var_types.get(self._resolve_var_name(_src_n.id)) == "_StrView")
                        ):
                            _rn = self._resolve_var_name(_src_n.id)
                            _pos_v = self._next_tmp("_sl_pos")
                            _len_v = self._next_tmp("_sl_len")
                            _ke_v = self._next_tmp("_sl_ke")
                            setup_lines.append(f"{ind}var {_len_v}: Int = {_rn}._blen")
                            setup_lines.append(f"{ind}var {_pos_v}: Int = 0")
                            setup_lines.append(f"{ind}var {_ke_v}: Bool = {_ke_c}")
                            header_line = f"{ind}while {_pos_v} < {_len_v}:"
                            body_prefix.append(f"{ind}    var {t_bind}: _StrView = _utf8_next_splitlines_view({_rn}, {_ke_v}, {_pos_v})")
                            bound_types.append((t_bind, "_StrView"))
                            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None
                        _sl_v = _emit_lazy_src_slice()
                        _pos_v = self._next_tmp("_sl_pos")
                        _len_v = self._next_tmp("_sl_len")
                        _ke_v = self._next_tmp("_sl_ke")
                        setup_lines.append(f"{ind}var {_len_v}: Int = {_sl_v}.byte_length()")
                        setup_lines.append(f"{ind}var {_pos_v}: Int = 0")
                        setup_lines.append(f"{ind}var {_ke_v}: Bool = {_ke_c}")
                        header_line = f"{ind}while {_pos_v} < {_len_v}:"
                        body_prefix.append(f"{ind}    var {t_bind}: String = _utf8_next_splitlines_str({_sl_v}, {_ke_v}, {_pos_v})")
                        bound_types.append((t_bind, "String"))
                        return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

                if _attr == "split" and len(iter_node.args) == 0 and not iter_node.keywords:
                    if isinstance(_src_n, ast.Name) and (
                        (not use_comp_temps and t_orig in self.safe_local_strview_vars and _src_n.id in self.param_strview_vars)
                        or (use_comp_temps and allow_comp_strview and self.var_types.get(self._resolve_var_name(_src_n.id)) == "_StrView")
                    ):
                        _rn = self._resolve_var_name(_src_n.id)
                        _pos_v = self._next_tmp("_spw_pos")
                        _len_v = self._next_tmp("_spw_len")
                        setup_lines.append(f"{ind}var {_len_v}: Int = {_rn}._blen")
                        setup_lines.append(f"{ind}var {_pos_v}: Int = _utf8_skip_ws({_rn}._ptr, {_len_v}, 0)")
                        header_line = f"{ind}while {_pos_v} < {_len_v}:"
                        body_prefix.append(f"{ind}    var {t_bind}: _StrView = _utf8_next_split_ws_view({_rn}, {_pos_v})")
                        bound_types.append((t_bind, "_StrView"))
                        return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None
                    _sl_v = _emit_lazy_src_slice()
                    _pos_v = self._next_tmp("_spw_pos")
                    _len_v = self._next_tmp("_spw_len")
                    setup_lines.append(f"{ind}var {_len_v}: Int = {_sl_v}.byte_length()")
                    setup_lines.append(f"{ind}var {_pos_v}: Int = _utf8_skip_ws({_sl_v}.unsafe_ptr(), {_len_v}, 0)")
                    header_line = f"{ind}while {_pos_v} < {_len_v}:"
                    body_prefix.append(f"{ind}    var {t_bind}: String = _utf8_next_split_ws_str({_sl_v}, {_pos_v})")
                    bound_types.append((t_bind, "String"))
                    return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

                if _attr == "split" and len(iter_node.args) == 1 and not iter_node.keywords:
                    _sep_n = iter_node.args[0]
                    _sep_t = self._infer_expr_mojo_type(_sep_n)
                    if _sep_t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and not (isinstance(_sep_n, ast.Constant) and _sep_n.value is None):
                        if isinstance(_src_n, ast.Name) and (
                            (not use_comp_temps and t_orig in self.safe_local_strview_vars and _src_n.id in self.param_strview_vars)
                            or (use_comp_temps and allow_comp_strview and self.var_types.get(self._resolve_var_name(_src_n.id)) == "_StrView")
                        ):
                            _rn = self._resolve_var_name(_src_n.id)
                            _sep_hold = self._next_tmp("_sp_seph")
                            _sep_sl = self._next_tmp("_sp_sep")
                            _sep_p, _sep_e = self._capture_pre_stmt(lambda: self._emit_utf8_slice_expr(_sep_n))
                            setup_lines.extend(_sep_p)
                            setup_lines.append(f"{ind}var {_sep_hold}: String = String({_sep_e})")
                            setup_lines.append(f"{ind}if {_sep_hold}.byte_length() == 0:")
                            setup_lines.append(f'{ind}    raise Error("HOTLOOP_VALUE_ERROR: empty separator")')
                            setup_lines.append(f"{ind}var {_sep_sl} = StringSlice(unsafe_from_utf8=Span(unsafe_ptr={_sep_hold}.as_bytes().unsafe_ptr(), length={_sep_hold}.byte_length()))")
                            _pos_v = self._next_tmp("_sp_pos")
                            _more_v = self._next_tmp("_sp_more")
                            setup_lines.append(f"{ind}var {_pos_v}: Int = 0")
                            setup_lines.append(f"{ind}var {_more_v}: Bool = True")
                            header_line = f"{ind}while {_more_v}:"
                            body_prefix.append(f"{ind}    var {t_bind}: _StrView = _utf8_next_split_view({_rn}, {_sep_sl}, {_pos_v}, {_more_v})")
                            bound_types.append((t_bind, "_StrView"))
                            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None
                        _sl_v = _emit_lazy_src_slice()
                        _sep_hold = self._next_tmp("_sp_seph")
                        _sep_sl = self._next_tmp("_sp_sep")
                        _sep_p, _sep_e = self._capture_pre_stmt(lambda: self._emit_utf8_slice_expr(_sep_n))
                        setup_lines.extend(_sep_p)
                        setup_lines.append(f"{ind}var {_sep_hold}: String = String({_sep_e})")
                        setup_lines.append(f"{ind}if {_sep_hold}.byte_length() == 0:")
                        setup_lines.append(f'{ind}    raise Error("HOTLOOP_VALUE_ERROR: empty separator")')
                        setup_lines.append(f"{ind}var {_sep_sl} = StringSlice(unsafe_from_utf8=Span(unsafe_ptr={_sep_hold}.as_bytes().unsafe_ptr(), length={_sep_hold}.byte_length()))")
                        _pos_v = self._next_tmp("_sp_pos")
                        _more_v = self._next_tmp("_sp_more")
                        setup_lines.append(f"{ind}var {_pos_v}: Int = 0")
                        setup_lines.append(f"{ind}var {_more_v}: Bool = True")
                        header_line = f"{ind}while {_more_v}:"
                        body_prefix.append(f"{ind}    var {t_bind}: String = _utf8_next_split_str({_sl_v}, {_sep_sl}, {_pos_v}, {_more_v})")
                        bound_types.append((t_bind, "String"))
                        return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        iter_t = self._infer_expr_mojo_type(iter_node)
        seq_expr, seq_name = _hold_if_needed(iter_node, "_it_seq")
        if iter_t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
            cp_iter = f"{seq_expr}.as_slice().codepoints()" if iter_t == "_StrView" else f"{seq_expr}.codepoints()"
            header_line = f"{ind}for {t_bind} in {cp_iter}:"
            bound_types.append((t_bind, "Codepoint"))
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        if seq_name and seq_name in self.active_ptr_lens:
            ptr_len = self.active_ptr_lens[seq_name]
            k_v = self._next_tmp("_fi")
            elem_t = self._iter_elem_mojo_type(iter_node, iter_t) or "Float64"
            header_line = f"{ind}for {k_v} in range({ptr_len}):"
            off_e = f"({k_v} * {self.active_ptr_strides[seq_name]})" if seq_name in self.active_ptr_strides else k_v
            body_prefix.append(f"{ind}    var {t_bind}: {elem_t} = {seq_expr}[unsafe_offset={off_e}]")
            bound_types.append((t_bind, elem_t))
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        if seq_name and seq_name in self.static_tuple_lens:
            st_len = self.static_tuple_lens[seq_name]
            k_v = self._next_tmp("_fi")
            elem_t = self._iter_elem_mojo_type(iter_node, iter_t) or "Int"
            header_line = f"{ind}for {k_v} in range({st_len}):"
            acc = f"{seq_expr}[unsafe_offset={k_v}]" if seq_name in self.dp_ptr_slots else f"{seq_expr}[{k_v}]"
            body_prefix.append(f"{ind}    var {t_bind}: {elem_t} = {acc}")
            bound_types.append((t_bind, elem_t))
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        if iter_t == "_PyListStrView":
            k_v = self._next_tmp("_fi")
            header_line = f"{ind}for {k_v} in range({seq_expr}._len):"
            if t_orig in self.safe_local_strview_vars:
                body_prefix.append(f"{ind}    var {t_bind}: _StrView = {seq_expr}[{k_v}]")
                bound_types.append((t_bind, "_StrView"))
            else:
                body_prefix.append(f"{ind}    var {t_bind}: String = {seq_expr}[{k_v}].to_string()")
                bound_types.append((t_bind, "String"))
            return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

        elem_t = self._iter_elem_mojo_type(iter_node, iter_t) or ""
        header_line = f"{ind}for {t_bind} in {seq_expr}:"
        if elem_t:
            bound_types.append((t_bind, elem_t))
        return setup_lines, header_line, body_prefix, bound_types, orig_names, remaps, None

    def _eval_minmax_key(
        self, key_node: ast.expr, cand_var: str, cand_t: str
    ) -> Tuple[List[str], str, str]:
        if isinstance(key_node, ast.Name):
            kname = key_node.id
            if kname == "abs":
                return [], f"_checked_abs({cand_var})", ("Float64" if cand_t == "Float64" else "Int")
            if kname == "len":
                return [], f"_len({cand_var})", "Int"
            if kname in self.known_funcs:
                ro_k = self.return_origins.get(kname)
                _kh = parse_local_tuple_type(ro_k.fn.returns) if (ro_k is not None and kname in self.helper_names and ro_k.fn.returns is not None) else None
                fn_ret = _kh[1] if _kh is not None else (parse_type_annotation(ro_k.fn.returns)[1] if (ro_k is not None and ro_k.fn.returns is not None) else "Int")
                fn_ps = self.func_pystr_params.get(kname, set())
                arg_s = f"_PyStr({cand_var})" if (0 in fn_ps and cand_t == "String") else cand_var
                return [], f"_native_{kname}({arg_s})", fn_ret
            raise ASTTranspileError(f"Unsupported key callable '{kname}' in min()/max()")
        if isinstance(key_node, ast.Lambda):
            largs = key_node.args
            if (
                largs.posonlyargs
                or largs.kwonlyargs
                or largs.vararg is not None
                or largs.kwarg is not None
                or largs.defaults
                or len(largs.args) != 1
            ):
                raise ASTTranspileError("Unsupported lambda signature in min()/max() key")
            p_name = largs.args[0].arg
            saved_map = dict(self._comp_var_map)
            saved_vt = dict(self.var_types)
            saved_pure = set(self.pure_int_vars)
            try:
                self._comp_var_map[p_name] = cand_var
                self.var_types[cand_var] = cand_t
                if cand_t == "Int":
                    self.pure_int_vars.add(cand_var)
                else:
                    self.pure_int_vars.discard(cand_var)
                kt = self._infer_expr_mojo_type(key_node.body) or "Int"
                k_pre, k_expr = self._capture_pre_stmt(lambda: self.visit_expr(key_node.body))
                return k_pre, k_expr, kt
            finally:
                self._comp_var_map = saved_map
                self.var_types = saved_vt
                self.pure_int_vars = saved_pure
        raise ASTTranspileError("Unsupported key expression in min()/max()")

    @staticmethod
    def _cmp_lt_gt(lhs: str, rhs: str, op_sym: str, cmp_t: str) -> str:
        if cmp_t == "Bool":
            return f"(1 if {lhs} else 0) {op_sym} (1 if {rhs} else 0)"
        return f"{lhs} {op_sym} {rhs}"

    @staticmethod
    def _default_zero_for_type(mt: str) -> str:
        if mt == "Float64":
            return "0.0"
        if mt == "Bool":
            return "False"
        if mt == "String":
            return "String()"
        return "0"

    def _emit_strview_chain(self, expr_node: ast.expr) -> Optional[str]:
        if isinstance(expr_node, ast.Name):
            rn = self._resolve_var_name(expr_node.id)
            if self.var_types.get(rn) == "_StrView":
                return rn
            return None
        if (
            isinstance(expr_node, ast.Subscript)
            and not isinstance(expr_node.slice, ast.Slice)
            and isinstance(expr_node.value, ast.Name)
            and self.var_types.get(self._resolve_var_name(expr_node.value.id)) in ("List[_StrView]", "_PyListStrView")
        ):
            return self.visit_expr(expr_node)
        if (
            isinstance(expr_node, ast.Call)
            and isinstance(expr_node.func, ast.Attribute)
            and expr_node.func.attr in ("strip", "lstrip", "rstrip")
            and not expr_node.keywords
            and len(expr_node.args) <= 1
        ):
            inner_sv = self._emit_strview_chain(expr_node.func.value)
            if inner_sv is None:
                return None
            _st_attr = expr_node.func.attr
            _do_l = "True" if _st_attr in ("strip", "lstrip") else "False"
            _do_r = "True" if _st_attr in ("strip", "rstrip") else "False"
            if not expr_node.args or (isinstance(expr_node.args[0], ast.Constant) and expr_node.args[0].value is None):
                return f"_utf8_strip_view({inner_sv}, {_do_l}, {_do_r}, False, '')"
            if self._infer_expr_mojo_type(expr_node.args[0]) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                _c_sl = self._emit_utf8_slice_expr(expr_node.args[0])
                return f"_utf8_strip_view({inner_sv}, {_do_l}, {_do_r}, True, {_c_sl})"
        if (
            isinstance(expr_node, ast.Call)
            and isinstance(expr_node.func, ast.Attribute)
            and expr_node.func.attr in ("removeprefix", "removesuffix")
            and not expr_node.keywords
            and len(expr_node.args) == 1
            and self._infer_expr_mojo_type(expr_node.args[0]) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
        ):
            inner_sv = self._emit_strview_chain(expr_node.func.value)
            if inner_sv is not None:
                _a_sl = self._emit_utf8_slice_expr(expr_node.args[0])
                _hlp_v = "_utf8_removeprefix_view" if expr_node.func.attr == "removeprefix" else "_utf8_removesuffix_view"
                return f"{_hlp_v}({inner_sv}, {_a_sl})"
        if isinstance(expr_node, ast.Subscript):
            _k_i = self._const_int_expr(expr_node.slice)
            if _k_i is not None:
                k_i = _k_i
                call = expr_node.value
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                    if call.func.attr in ("partition", "rpartition") and not call.keywords and len(call.args) == 1:
                        inner_sv = self._emit_strview_chain(call.func.value)
                        if inner_sv is not None and -3 <= k_i <= 2:
                            kk = k_i + 3 if k_i < 0 else k_i
                            sep_sl = self._emit_utf8_slice_expr(call.args[0])
                            fe = "True" if call.func.attr == "rpartition" else "False"
                            return f"_utf8_partition_elem_view({inner_sv}, {sep_sl}, {kk}, {fe})"
                    if call.func.attr in ("split", "rsplit") and k_i in (0, -1):
                        inner_sv = self._emit_strview_chain(call.func.value)
                        if inner_sv is not None:
                            em = self._try_emit_split_sub_args(call, k_i)
                            if em is not None:
                                has_sep_f, sep_sl, max_c, fe, wl = em
                                return f"_utf8_split_elem_view({inner_sv}, {has_sep_f}, {sep_sl}, {max_c}, {fe}, {wl})"
        return None

    @staticmethod
    def _const_int_expr(expr: ast.AST) -> Optional[int]:
        if isinstance(expr, ast.Constant) and type(expr.value) is int:
            return expr.value
        if (
            isinstance(expr, ast.UnaryOp)
            and isinstance(expr.op, ast.USub)
            and isinstance(expr.operand, ast.Constant)
            and type(expr.operand.value) is int
        ):
            return -expr.operand.value
        return None

    def _try_emit_split_sub_args(self, call: ast.Call, k_i: int) -> Optional[Tuple[str, str, str, str, str]]:
        if not isinstance(call.func, ast.Attribute) or call.func.attr not in ("split", "rsplit") or k_i not in (0, -1):
            return None
        if len(call.args) > 2 or any(kw.arg not in ("sep", "maxsplit") for kw in call.keywords):
            return None
        sep_n: Optional[ast.expr] = call.args[0] if len(call.args) >= 1 else None
        max_n: Optional[ast.expr] = call.args[1] if len(call.args) >= 2 else None
        for kw in call.keywords:
            if kw.arg == "sep" and sep_n is None:
                sep_n = kw.value
            elif kw.arg == "maxsplit" and max_n is None:
                max_n = kw.value
        is_rsplit = call.func.attr == "rsplit"
        want_last = k_i == -1
        has_sep = not (sep_n is None or (isinstance(sep_n, ast.Constant) and sep_n.value is None))
        is_neg_max = False
        if max_n is None:
            max_c = "-1"
            is_neg_max = True
        else:
            mt_k = self._infer_expr_mojo_type(max_n)
            if mt_k not in ("Int", "Bool"):
                return None
            if isinstance(max_n, ast.Constant) and type(max_n.value) is int and max_n.value < 0:
                is_neg_max = True
            elif isinstance(max_n, ast.UnaryOp) and isinstance(max_n.op, ast.USub) and isinstance(max_n.operand, ast.Constant) and type(max_n.operand.value) is int and max_n.operand.value > 0:
                is_neg_max = True
            mc = self.visit_expr(max_n)
            max_c = f"(1 if {mc} else 0)" if mt_k == "Bool" else mc
        if not has_sep:
            if want_last and not is_neg_max:
                return None
            if not want_last and is_rsplit and not is_neg_max:
                return None
            return ("False", "''", max_c, "True" if is_rsplit else "False", "True" if want_last else "False")
        assert sep_n is not None
        if self._infer_expr_mojo_type(sep_n) not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
            return None
        if not is_neg_max and (want_last or is_rsplit):
            if not (isinstance(max_n, ast.Constant) and max_n.value == 0):
                return None
        is_len1 = isinstance(sep_n, ast.Constant) and isinstance(sep_n.value, str) and len(sep_n.value.encode("utf-8")) == 1
        if want_last and not is_rsplit and not is_len1:
            return None
        if not want_last and is_rsplit and not is_len1:
            return None
        sep_sl = self._emit_utf8_slice_expr(sep_n)
        return ("True", sep_sl, max_c, "True" if is_rsplit else "False", "True" if want_last else "False")

    def _emit_split_into_expr(self, list_var: str, call_node: ast.expr) -> Optional[str]:
        if not (isinstance(call_node, ast.Call) and isinstance(call_node.func, ast.Attribute) and call_node.func.attr == "split"):
            return None
        sep_n: Optional[ast.expr] = call_node.args[0] if len(call_node.args) >= 1 else None
        max_n: Optional[ast.expr] = call_node.args[1] if len(call_node.args) >= 2 else None
        for kw in call_node.keywords:
            if kw.arg == "sep" and sep_n is None:
                sep_n = kw.value
            elif kw.arg == "maxsplit" and max_n is None:
                max_n = kw.value
        if max_n is None:
            max_c = "-1"
        else:
            mt_k = self._infer_expr_mojo_type(max_n)
            if mt_k not in ("Int", "Bool"):
                return None
            mc = self.visit_expr(max_n)
            max_c = f"(1 if {mc} else 0)" if mt_k == "Bool" else mc
        recv_n = call_node.func.value
        if (
            isinstance(recv_n, ast.Call)
            and isinstance(recv_n.func, ast.Attribute)
            and recv_n.func.attr == "replace"
            and not recv_n.keywords
            and len(recv_n.args) == 2
            and isinstance(sep_n, ast.Constant)
            and isinstance(sep_n.value, str)
            and len(sep_n.value) == 1
            and ord(sep_n.value) < 128
            and isinstance(recv_n.args[0], ast.Constant)
            and isinstance(recv_n.args[0].value, str)
            and len(recv_n.args[0].value) == 1
            and ord(recv_n.args[0].value) < 128
            and isinstance(recv_n.args[1], ast.Constant)
            and recv_n.args[1].value == sep_n.value
        ):
            inner_sv = self._emit_strview_chain(recv_n.func.value)
            if inner_sv is not None:
                b1 = ord(recv_n.args[0].value)
                b2 = ord(sep_n.value)
                return f"_utf8_split_2bytes_view_into({inner_sv}, UInt8({b1}), UInt8({b2}), {max_c}, {list_var})"
        base_sv = self._emit_strview_chain(recv_n)
        if base_sv is None:
            return None
        if sep_n is None or (isinstance(sep_n, ast.Constant) and sep_n.value is None):
            return f"_utf8_split_view_into({base_sv}, False, '', {max_c}, {list_var})"
        sep_sl = self._emit_utf8_slice_expr(sep_n)
        return f"_utf8_split_view_into({base_sv}, True, {sep_sl}, {max_c}, {list_var})"

    def _emit_utf8_slice_expr(self, expr_node: ast.expr) -> str:
        """Return a lifetime-safe Mojo String / StringSlice expression for any str-like AST expr."""
        if isinstance(expr_node, ast.Constant) and isinstance(expr_node.value, str):
            return repr(expr_node.value)
        if not isinstance(expr_node, ast.Name):
            sv_chain = self._emit_strview_chain(expr_node)
            if sv_chain is not None:
                return f"{sv_chain}.as_slice()"
        code = self.visit_expr(expr_node)
        mt = self._infer_expr_mojo_type(expr_node)
        if mt == "_StrView":
            return f"{code}.as_slice()"
        if mt == "_ByteSpan":
            return f"StringSlice(unsafe_from_utf8=Span(unsafe_ptr={code}._ptr.unsafe_offset({code}._start), length={code}._len))"
        if mt == "_PyStr":
            return f"{code}.to_string()"
        if mt == "Codepoint":
            return f"String({code})"
        return code

    def _emit_utf8_span_args(self, expr_node: ast.expr) -> Tuple[str, str, str]:
        """Return `(ptr_expr, byte_len_expr, cp_len_expr)` for any str-like AST expr."""
        if isinstance(expr_node, ast.Constant) and isinstance(expr_node.value, str):
            sv = expr_node.value
            blen = len(sv.encode("utf-8"))
            cplen = len(sv)
            return f"{repr(sv)}.as_bytes().unsafe_ptr()", str(blen), str(cplen)
        code = self.visit_expr(expr_node)
        mt = self._infer_expr_mojo_type(expr_node)
        ind = self.indent()
        if mt == "Codepoint":
            tmp = self._next_tmp("_u8s")
            self._pre_stmt_lines.append(f"{ind}var {tmp}: String = String({code})")
            return f"{tmp}.as_bytes().unsafe_ptr()", f"{tmp}.byte_length()", "1"
        if mt == "_StrView":
            if isinstance(expr_node, ast.Name):
                ref_v = self._resolve_var_name(expr_node.id)
            else:
                ref_v = self._next_tmp("_u8sv")
                self._pre_stmt_lines.append(f"{ind}var {ref_v}: _StrView = {code}")
            return f"{ref_v}._ptr", f"{ref_v}._blen", f"{ref_v}._cplen"
        if mt == "_ByteSpan":
            if isinstance(expr_node, ast.Name):
                ref_v = self._resolve_var_name(expr_node.id)
            else:
                ref_v = self._next_tmp("_u8bs")
                self._pre_stmt_lines.append(f"{ind}var {ref_v}: _ByteSpan = {code}")
            return f"{ref_v}._ptr.unsafe_offset({ref_v}._start)", f"{ref_v}._len", f"{ref_v}._len"
        if mt == "_PyStr":
            if isinstance(expr_node, ast.Name):
                ref_v = self._resolve_var_name(expr_node.id)
                return f"{ref_v}._byte_ptr()", f"{ref_v}._byte_len()", f"{ref_v}._py_len"
            ref_v = self._next_tmp("_u8ps")
            mv = "^" if code in self._owned_tmps else ".copy()"
            self._pre_stmt_lines.append(f"{ind}var {ref_v}: _PyStr = {code}{mv}")
            return f"{ref_v}._byte_ptr()", f"{ref_v}._byte_len()", f"{ref_v}._py_len"
        if isinstance(expr_node, ast.Name):
            ref_v = self._resolve_var_name(expr_node.id)
            return f"{ref_v}.as_bytes().unsafe_ptr()", f"{ref_v}.byte_length()", "-1"
        ref_v = self._next_tmp("_u8s")
        self._pre_stmt_lines.append(f"{ind}var {ref_v}: String = {code}")
        return f"{ref_v}.as_bytes().unsafe_ptr()", f"{ref_v}.byte_length()", "-1"

    def _coerce_typed_val(self, expr_code: str, src_mt: Optional[str], dst_t: str) -> str:
        if src_mt in ("_PyStr", "_ByteSpan", "_StrView"):
            base = f"{expr_code}.to_string()" if dst_t == "String" else expr_code
        elif src_mt == "Codepoint" and dst_t == "String":
            base = f"String({expr_code})"
        else:
            base = expr_code
        if dst_t == "Float64":
            if src_mt == "Int":
                return f"Float64({base})"
            if src_mt == "Bool":
                return f"(1.0 if {base} else 0.0)"
        elif dst_t == "Int" and src_mt == "Bool":
            return f"(1 if {base} else 0)"
        elif dst_t == "Bool" and src_mt != "Bool":
            return f"_py_bool({base})"
        return base

    def _emit_bytebuf_write_lit(self, buf_v: str, s_lit: str, ind: str) -> None:
        bs = s_lit.encode("utf-8")
        if not bs:
            return
        if len(bs) == 1:
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_byte({bs[0]})")
        elif len(bs) == 2:
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_byte2({bs[0]}, {bs[1]})")
        else:
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_lit({repr(s_lit)}.as_bytes().unsafe_ptr(), {len(bs)})")

    @staticmethod
    def _parse_fstring_spec(part: ast.FormattedValue, vt: str) -> Optional[Tuple]:
        if part.format_spec is None:
            return None
        if isinstance(part.format_spec, ast.JoinedStr) and not part.format_spec.values:
            return None
        if not (isinstance(part.format_spec, ast.JoinedStr) and len(part.format_spec.values) == 1):
            raise ASTTranspileError("Dynamic f-string format specs require Python fallback")
        sp_node = part.format_spec.values[0]
        if not (isinstance(sp_node, ast.Constant) and isinstance(sp_node.value, str)):
            raise ASTTranspileError("Dynamic f-string format specs require Python fallback")
        spec = sp_node.value
        if spec == "":
            return None
        align_map = {"<": 0, ">": 1, "^": 2, "=": 3}
        if vt in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
            m_s = re.fullmatch(r"(?:([\x20-\x7e])?([<>^]))?(\d{1,3})?s?", spec)
            if m_s is None:
                raise ASTTranspileError(f"Unsupported str format spec '{spec}'")
            fill_b = ord(m_s.group(1)) if m_s.group(1) is not None else 32
            al = align_map[m_s.group(2)] if m_s.group(2) is not None else 0
            w = int(m_s.group(3)) if m_s.group(3) is not None else 0
            if w > 512:
                raise ASTTranspileError("Format width > 512 requires Python fallback")
            return ("str", w, al, fill_b)
        if vt in ("Int", "Bool"):
            m_i = re.fullmatch(r"(?:([\x20-\x7e])?([<>^=]))?([+\- ])?(#)?(0)?(\d{1,3})?([dxXob])?", spec)
            if m_i is None:
                raise ASTTranspileError(f"Unsupported int/bool format spec '{spec}'")
            f_ch, a_ch, s_ch, alt_ch, z_ch, w_str, tp_ch = m_i.groups()
            w = int(w_str) if w_str is not None else 0
            if w > 512:
                raise ASTTranspileError("Format width > 512 requires Python fallback")
            tp = tp_ch or "d"
            base = {"d": 10, "x": 16, "X": 16, "o": 8, "b": 2}[tp]
            upper = (tp == "X")
            alt = (alt_ch is not None)
            if alt and tp == "d":
                raise ASTTranspileError("Alternate form (#) not allowed with integer format 'd'")
            sign_mode = 1 if s_ch == "+" else (2 if s_ch == " " else 0)
            if a_ch is not None:
                al = align_map[a_ch]
                fill_b = ord(f_ch) if f_ch is not None else (48 if z_ch is not None else 32)
            elif z_ch is not None:
                al = 3
                fill_b = 48
            else:
                al = 1
                fill_b = 32
            return ("int", base, upper, alt, sign_mode, al, fill_b, w)
        if vt == "Float64":
            m_f = re.fullmatch(r"(?:([\x20-\x7e])?([<>^=]))?([+\- ])?(0)?(\d{1,3})?(?:\.(\d{1,2}))?([fFeEgG])?", spec)
            if m_f is None:
                raise ASTTranspileError(f"Unsupported float format spec '{spec}'")
            f_ch, a_ch, s_ch, z_ch, w_str, p_str, tp_ch = m_f.groups()
            w = int(w_str) if w_str is not None else 0
            if w > 512:
                raise ASTTranspileError("Format width > 512 requires Python fallback")
            sign_mode = 1 if s_ch == "+" else (2 if s_ch == " " else 0)
            if a_ch is not None:
                al = align_map[a_ch]
                fill_b = ord(f_ch) if f_ch is not None else (48 if z_ch is not None else 32)
            elif z_ch is not None:
                al = 3
                fill_b = 48
            else:
                al = 1
                fill_b = 32
            if tp_ch is None:
                if p_str is not None:
                    prec = max(1, int(p_str))
                    fmt_c, flags = ord("g"), 2
                else:
                    prec, fmt_c, flags = 0, ord("r"), 2
            else:
                prec = int(p_str) if p_str is not None else 6
                if tp_ch in ("g", "G"):
                    prec = max(1, prec)
                if prec > 50:
                    raise ASTTranspileError("Float precision > 50 requires Python fallback")
                fmt_c, flags = ord(tp_ch), 0
            return ("float", fmt_c, prec, flags, sign_mode, al, fill_b, w)
        raise ASTTranspileError(f"Unsupported f-string format spec '{spec}' for type '{vt}'")

    def _emit_bytebuf_write_expr(
        self, buf_v: str, vnode: ast.expr, vt: str, ind: str, fmt_spec: Optional[Tuple] = None
    ) -> None:
        if fmt_spec is None and (
            isinstance(vnode, ast.Call)
            and isinstance(vnode.func, ast.Attribute)
            and vnode.func.attr in ("lower", "upper")
            and not vnode.keywords
            and not vnode.args
        ):
            to_up = "True" if vnode.func.attr == "upper" else "False"
            rec = vnode.func.value
            if (
                isinstance(rec, ast.Call)
                and isinstance(rec.func, ast.Attribute)
                and rec.func.attr in ("strip", "lstrip", "rstrip")
                and not rec.keywords
                and len(rec.args) <= 1
                and self._infer_expr_mojo_type(rec.func.value) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
                and (
                    not rec.args
                    or (isinstance(rec.args[0], ast.Constant) and rec.args[0].value is None)
                    or self._infer_expr_mojo_type(rec.args[0]) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
                )
            ):
                sa = rec.func.attr
                dl = "True" if sa in ("strip", "lstrip") else "False"
                dr = "True" if sa in ("strip", "rstrip") else "False"
                s_sl = self._emit_utf8_slice_expr(rec.func.value)
                if not rec.args or (isinstance(rec.args[0], ast.Constant) and rec.args[0].value is None):
                    self._pre_stmt_lines.append(f"{ind}_utf8_write_strip_ascii_case({buf_v}, {s_sl}, {dl}, {dr}, False, '', {to_up})")
                else:
                    c_sl = self._emit_utf8_slice_expr(rec.args[0])
                    self._pre_stmt_lines.append(f"{ind}_utf8_write_strip_ascii_case({buf_v}, {s_sl}, {dl}, {dr}, True, {c_sl}, {to_up})")
                return
            if self._infer_expr_mojo_type(rec) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                r_sl = self._emit_utf8_slice_expr(rec)
                self._pre_stmt_lines.append(f"{ind}_utf8_write_ascii_case({buf_v}, {r_sl}, {to_up})")
                return
        if vt in ("String", "_PyStr", "_ByteSpan", "_StrView") and fmt_spec is None:
            sv_c = self._emit_strview_chain(vnode)
            if sv_c is not None:
                self._pre_stmt_lines.append(f"{ind}{buf_v}.write_strview({sv_c})")
                return
        if fmt_spec is not None and fmt_spec[0] == "str" and fmt_spec[1] > 0:
            s_sl = self._emit_utf8_slice_expr(vnode)
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_str_fmt({s_sl}, {fmt_spec[1]}, {fmt_spec[2]}, UInt8({fmt_spec[3]}))")
            return
        vc = self.visit_expr(vnode)
        if vt == "_StrView":
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_strview({vc})")
        elif vt == "_ByteSpan":
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_span({vc})")
        elif vt == "_PyStr":
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_pystr({vc})")
        elif vt == "String":
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_str({vc})")
        elif vt == "Codepoint":
            self._pre_stmt_lines.append(f"{ind}{buf_v}.write_cp({vc})")
        elif vt == "Int":
            if fmt_spec is not None and fmt_spec[0] == "int":
                _, b, up, alt, sm, al, fb, w = fmt_spec
                self._pre_stmt_lines.append(
                    f"{ind}{buf_v}.write_int_fmt({vc}, {b}, {up}, {alt}, {sm}, {al}, UInt8({fb}), {w})"
                )
            else:
                self._pre_stmt_lines.append(f"{ind}{buf_v}.write_int({vc})")
        elif vt == "Float64":
            if fmt_spec is not None and fmt_spec[0] == "float":
                _, fc, pr, flg, sm, al, fb, w = fmt_spec
                self._pre_stmt_lines.append(
                    f"{ind}{buf_v}.write_float_fmt({vc}, UInt8({fc}), {pr}, {flg}, {sm}, {al}, UInt8({fb}), {w})"
                )
            else:
                self._pre_stmt_lines.append(f"{ind}{buf_v}.write_float({vc}, UInt8(114), 0, 2)")
        else:
            if fmt_spec is not None and fmt_spec[0] == "int":
                _, b, up, alt, sm, al, fb, w = fmt_spec
                self._pre_stmt_lines.append(
                    f"{ind}{buf_v}.write_int_fmt((1 if {vc} else 0), {b}, {up}, {alt}, {sm}, {al}, UInt8({fb}), {w})"
                )
            else:
                self._pre_stmt_lines.append(f"{ind}{buf_v}.write_bool({vc})")

    def _emit_iter_lowered(
        self,
        kind: str,
        generators: List[ast.comprehension],
        elt_node: ast.expr,
        start_arg: Optional[ast.expr] = None,
        acc_type: Optional[str] = None,
        default_arg: Optional[ast.expr] = None,
        key_arg: Optional[ast.expr] = None,
        val_node: Optional[ast.expr] = None,
        call_node: Optional[ast.expr] = None,
    ) -> str:
        ind = self.indent()
        res_v = self._next_tmp(f"_{kind}_r")
        has_v = ""
        best_k_v = ""
        key_t = ""
        def_v = ""
        is_mm = kind in ("min", "max")
        sum_comp_v = ""
        sum_np_cond = ""
        sum_np_hit_v = ""
        sum_np_hit_expr = ""
        for comp_chk in generators:
            _sv_nm = self._is_set_iter_target(comp_chk.iter)
            if _sv_nm is not None:
                if kind in ("listcomp", "dictcomp", "join"):
                    raise ASTTranspileError("Set iteration order requires Python execution")
                _haz_nodes: List[ast.AST] = [elt_node, *comp_chk.ifs]
                if default_arg is not None:
                    _haz_nodes.append(default_arg)
                if key_arg is not None:
                    _haz_nodes.append(key_arg)
                if self._ast_has_set_mutation_or_order_hazard(_haz_nodes, _sv_nm):
                    raise ASTTranspileError("Mutating or order-sensitive set iteration requires Python execution")
            else:
                for _sub_nd in _opt_analysis.fast_walk(comp_chk.iter):
                    if isinstance(_sub_nd, ast.Call) and isinstance(_sub_nd.func, ast.Name) and _sub_nd.func.id in ("enumerate", "zip", "reversed"):
                        for _sa in _sub_nd.args:
                            if self._is_set_iter_target(_sa) is not None:
                                raise ASTTranspileError("Set iteration order requires Python execution")
        if kind == "listcomp":
            elt_t = acc_type or "Int"
            self._pre_stmt_lines.append(f"{ind}var {res_v}: List[{elt_t}] = List[{elt_t}]()")
            self._owned_tmps.add(res_v)
            self.var_types[res_v] = f"List[{elt_t}]"
        elif kind == "dictcomp":
            dt_str = acc_type or "Dict[Int, Int]"
            self._pre_stmt_lines.append(f"{ind}var {res_v}: {dt_str} = {dt_str}()")
            self._owned_tmps.add(res_v)
            self.var_types[res_v] = dt_str
        elif kind == "set_from_iter":
            st_str = acc_type or "Set[Int]"
            decl_s = self._mojo_decl_type(st_str)
            self._pre_stmt_lines.append(f"{ind}var {res_v}: {decl_s} = {decl_s}()")
            self._owned_tmps.add(res_v)
            self.var_types[res_v] = st_str
        elif kind in ("any", "all"):
            init_b = "False" if kind == "any" else "True"
            self._pre_stmt_lines.append(f"{ind}var {res_v}: Bool = {init_b}")
            self.var_types[res_v] = "Bool"
        elif kind == "sum":
            sum_t = acc_type or "Int"
            if start_arg is not None:
                s_code = self.visit_expr(start_arg)
                s_mt = self._infer_expr_mojo_type(start_arg)
                s_code = self._coerce_typed_val(s_code, s_mt, sum_t)
            else:
                s_code = "0.0" if sum_t == "Float64" else "0"
            self._pre_stmt_lines.append(f"{ind}var {res_v}: {sum_t} = {s_code}")
            self.var_types[res_v] = sum_t
            if self.active_ptr_lens and len(generators) == 1:
                _sg0 = generators[0]
                _st_np_map = self._iter_target_np_map(_sg0.target, _sg0.iter)
                _s_elt_names = {n.id for n in _opt_analysis.fast_walk(elt_node) if isinstance(n, ast.Name)}
                _s_used_np = list(dict.fromkeys(_st_np_map[nm] for nm in sorted(_s_elt_names) if nm in _st_np_map))
                if not _s_used_np and _st_np_map:
                    _s_used_np = list(dict.fromkeys(_st_np_map.values()))
                _elt_direct_np = ""
                if self.ptr_np_tracking:
                    def _gen_elt_np_expr(ex: Optional[ast.AST]) -> str:
                        if ex is None or isinstance(ex, ast.Constant):
                            return "False"
                        if isinstance(ex, ast.Name):
                            if ex.id in _st_np_map:
                                return _st_np_map[ex.id]
                            if ex.id in self.ptr_np_vars:
                                return f"{self.ptr_np_prefix}{ex.id}"
                            return "False"
                        if isinstance(ex, ast.Subscript) and isinstance(ex.value, ast.Name) and ex.value.id in self.active_ptr_lens:
                            return f"_np_{ex.value.id}"
                        if isinstance(ex, ast.UnaryOp):
                            return "False" if isinstance(ex.op, ast.Not) else _gen_elt_np_expr(ex.operand)
                        if isinstance(ex, ast.BinOp):
                            return self._or_np_expr(_gen_elt_np_expr(ex.left), _gen_elt_np_expr(ex.right))
                        if isinstance(ex, ast.Compare):
                            acc = _gen_elt_np_expr(ex.left)
                            for c in ex.comparators:
                                acc = self._or_np_expr(acc, _gen_elt_np_expr(c))
                            return acc
                        if isinstance(ex, ast.IfExp):
                            return self._or_np_expr(_gen_elt_np_expr(ex.body), _gen_elt_np_expr(ex.orelse))
                        if isinstance(ex, ast.BoolOp):
                            acc = "False"
                            for v in ex.values:
                                acc = self._or_np_expr(acc, _gen_elt_np_expr(v))
                            return acc
                        if isinstance(ex, ast.Call) and isinstance(ex.func, ast.Name) and ex.func.id == "abs" and len(ex.args) == 1:
                            return _gen_elt_np_expr(ex.args[0])
                        return "False"
                    _cand_np = _gen_elt_np_expr(elt_node)
                    if _cand_np and _cand_np != "False":
                        _elt_direct_np = _cand_np
                if _elt_direct_np:
                    sum_np_cond = _elt_direct_np
                if call_node is not None and self.ptr_np_tracking and (_elt_direct_np and (_sg0.ifs or not _s_used_np)):
                    sum_np_hit_v = self._next_tmp(f"{self.ptr_np_prefix}sum_hit")
                    sum_np_hit_expr = _elt_direct_np
                    _init_hit = self._emit_is_np(start_arg) if start_arg is not None else "False"
                    self._pre_stmt_lines.append(f"{ind}var {sum_np_hit_v}: Bool = {_init_hit}")
                    self.var_types[sum_np_hit_v] = "Bool"
                    self.ptr_np_call_exprs[id(call_node)] = sum_np_hit_v
            if sum_t == "Float64":
                sum_comp_v = self._next_tmp("_sum_c")
                self._pre_stmt_lines.append(f"{ind}var {sum_comp_v}: Float64 = -0.0")
                self.var_types[sum_comp_v] = "Float64"
            if (
                sum_t in ("Float64", "Int")
                and self.active_ptr_lens
                and not self.dp_stack_mode
                and not self._comp_var_map
                and len(generators) == 1
                and len(generators[0].ifs) <= 1
                and (not generators[0].ifs or start_arg is None or sum_np_hit_v != "" or not self.ptr_np_tracking)
            ):
                _sc = generators[0]
                _t_names = {n.id for n in _opt_analysis.fast_walk(_sc.target) if isinstance(n, ast.Name)}
                _scope_names = {nm for sc_s in self.scopes for nm in sc_s}
                if _t_names and not (_t_names & _scope_names):
                    _zero_if_e: ast.expr = (
                        ast.Constant(value=0)
                        if sum_t == "Int"
                        else ast.UnaryOp(op=ast.USub(), operand=ast.Constant(value=0.0))
                    )
                    _term_simd = (
                        elt_node
                        if not _sc.ifs
                        else ast.IfExp(
                            test=_sc.ifs[0],
                            body=elt_node,
                            orelse=_zero_if_e,
                        )
                    )
                    _synth_for = ast.For(
                        target=_sc.target,
                        iter=_sc.iter,
                        body=[ast.AugAssign(target=ast.Name(id=res_v, ctx=ast.Store()), op=ast.Add(), value=_term_simd)],
                        orelse=[],
                    )
                    if sum_t == "Float64":
                        _p_floats = {k for k, t in self.var_types.items() if t == "UnsafePointer[Float64, ImmUntrackedOrigin]"}
                        _s_floats = {k for k, t in self.var_types.items() if t == "Float64"}
                        _s_ints = {k for k, t in self.var_types.items() if t == "Int"}
                        _simd_plan = _opt_analysis.analyze_ptr_simd_loop(
                            _synth_for, _p_floats, _s_floats | {res_v}, {id(_synth_for)}, _s_ints
                        )
                        if _simd_plan is not None:
                            _simd_plan["is_builtin_sum"] = True
                            _simd_plan["sum_comp_var"] = sum_comp_v
                            _simd_plan["sum_np_cond"] = sum_np_cond
                            if sum_np_hit_v:
                                _simd_plan["sum_np_hit"] = (sum_np_hit_v, _sc.ifs[0] if _sc.ifs else None, sum_np_hit_expr)
                            _simd_src = self._emit_ptr_simd_for(_synth_for, _simd_plan)
                            self._pre_stmt_lines.extend(_simd_src.splitlines())
                            return res_v
                    else:
                        _p_ints = {k for k, t in self.var_types.items() if t == "UnsafePointer[Int, ImmUntrackedOrigin]"}
                        _s_ints = {k for k, t in self.var_types.items() if t == "Int"}
                        _is_plan = _opt_analysis.analyze_ptr_int_simd_loop(
                            _synth_for, _p_ints, _s_ints | {res_v}, {id(_synth_for)}
                        )
                        if _is_plan is not None:
                            _is_plan["is_builtin_sum"] = True
                            if sum_np_hit_v:
                                _is_plan["sum_np_hit"] = (sum_np_hit_v, _sc.ifs[0] if _sc.ifs else None, sum_np_hit_expr)
                            _simd_src = self._emit_ptr_int_simd_for(_synth_for, _is_plan)
                            self._pre_stmt_lines.extend(_simd_src.splitlines())
                            return res_v
        elif kind == "join":
            assert val_node is not None
            sep_lit: Optional[str] = val_node.value if (isinstance(val_node, ast.Constant) and isinstance(val_node.value, str)) else None
            sep_empty = (sep_lit == "")
            sep_hold = ""
            sep_kind = ""
            if sep_lit is None:
                sep_mt = self._infer_expr_mojo_type(val_node)
                if sep_mt == "_StrView" and isinstance(val_node, ast.Name):
                    sep_hold = self._resolve_var_name(val_node.id)
                    sep_kind = "strview"
                elif sep_mt == "_PyStr" and isinstance(val_node, ast.Name):
                    sep_hold = self._resolve_var_name(val_node.id)
                    sep_kind = "pystr"
                else:
                    sep_hold = self._next_tmp("_jsep")
                    s_raw = self.visit_expr(val_node)
                    if sep_mt in ("_PyStr", "_ByteSpan", "_StrView"):
                        s_val = f"{s_raw}.to_string()"
                    elif sep_mt == "Codepoint":
                        s_val = f"String({s_raw})"
                    else:
                        s_val = f"{s_raw}^" if s_raw in self._owned_tmps else (f"{s_raw}.copy()" if isinstance(val_node, ast.Name) else s_raw)
                    self._pre_stmt_lines.append(f"{ind}var {sep_hold}: String = {s_val}")
                    sep_kind = "str"
            self._pre_stmt_lines.append(f"{ind}var {res_v}: _ByteBuf = _ByteBuf(64)")
            if not sep_empty:
                has_v = self._next_tmp("_jfirst")
                self._pre_stmt_lines.append(f"{ind}var {has_v}: Bool = True")
        elif is_mm:
            best_t = acc_type or "Int"
            if best_t not in ("Int", "Float64", "Bool", "String"):
                raise ASTTranspileError(f"Unsupported {kind}() element type '{best_t}'")
            has_v = self._next_tmp(f"_{kind}_has")
            if default_arg is not None:
                def_mt = self._infer_expr_mojo_type(default_arg)
                def_raw = self.visit_expr(default_arg)
                def_coerced = self._coerce_typed_val(def_raw, def_mt, best_t)
                def_v = self._next_tmp(f"_{kind}_def")
                if def_raw in self._owned_tmps and def_coerced == def_raw:
                    def_bind = f"{def_coerced}^"
                elif best_t == "String" and isinstance(default_arg, ast.Name) and def_mt == "String":
                    def_bind = f"{def_coerced}.copy()"
                else:
                    def_bind = def_coerced
                self._pre_stmt_lines.append(f"{ind}var {def_v}: {best_t} = {def_bind}")
            self._pre_stmt_lines.append(f"{ind}var {has_v}: Bool = False")
            self._pre_stmt_lines.append(f"{ind}var {res_v}: {best_t} = {self._default_zero_for_type(best_t)}")
            if best_t == "String":
                self._owned_tmps.add(res_v)
            self.var_types[res_v] = best_t
            if key_arg is not None:
                best_k_v = self._next_tmp(f"_{kind}_bk")
                probe_k_tmp = self._next_tmp(f"_{kind}_kp")
                k_pre_probe, _, kt_inf = self._eval_minmax_key(key_arg, probe_k_tmp, best_t)
                key_t = kt_inf if kt_inf in ("Int", "Float64", "Bool", "String") else "Int"
                self._pre_stmt_lines.append(f"{ind}var {best_k_v}: {key_t} = {self._default_zero_for_type(key_t)}")

        def _emit_gen(gen_idx: int) -> None:
            comp = generators[gen_idx]
            snap = self._snapshot_bounds()
            saved_vt = dict(self.var_types)
            saved_cvm = dict(self._comp_var_map)
            saved_pure = set(self.pure_int_vars)
            _can_sv_comp = False
            if kind in ("join", "any", "all", "sum") and isinstance(comp.target, ast.Name):
                _ct_nm = comp.target.id
                _rem_nodes: List[ast.AST] = [elt_node, *comp.ifs, *generators[gen_idx + 1:]]
                _sub_hit = any(
                    isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == _ct_nm
                    for rn in _rem_nodes
                    for n in _opt_analysis.fast_walk(rn)
                )
                _can_sv_comp = not _sub_hit
            setup_l, hdr_l, pfx_l, b_types, _, _, strict_info = self._prepare_for_iter(
                comp.target, comp.iter, set(), use_comp_temps=True, allow_comp_strview=_can_sv_comp
            )
            self._pre_stmt_lines.extend(setup_l)
            self._pre_stmt_lines.append(hdr_l)
            self.indent_level += 1
            for vn, vt in b_types:
                if vt:
                    self.var_types[vn] = vt
                    if vt == "Int":
                        self.pure_int_vars.add(vn)
            self._pre_stmt_lines.extend(pfx_l)
            broke_v = strict_info[0] if strict_info is not None else None
            self._loop_broke_vars.append(broke_v)
            if_depth = 0
            try:
                for cond in comp.ifs:
                    c_pre, c_code = self._capture_pre_stmt(lambda: self._emit_cond_expr(cond))
                    self._pre_stmt_lines.extend(c_pre)
                    self._pre_stmt_lines.append(f"{self.indent()}if {c_code}:")
                    self._add_cond_bounds(cond, self.bound_facts, self.var_min_val)
                    self.indent_level += 1
                    if_depth += 1
                if gen_idx + 1 < len(generators):
                    _emit_gen(gen_idx + 1)
                    if kind in ("any", "all"):
                        chk = res_v if kind == "any" else f"not {res_v}"
                        cur_i = self.indent()
                        self._pre_stmt_lines.append(f"{cur_i}if {chk}:")
                        if broke_v is not None:
                            self._pre_stmt_lines.append(f"{cur_i}    {broke_v} = True")
                        self._pre_stmt_lines.append(f"{cur_i}    break")
                elif kind == "join":
                    cur_ind = self.indent()
                    elt_mt = self._infer_expr_mojo_type(elt_node)
                    if elt_mt not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError("str.join() elements must be str")
                    if not sep_empty:
                        self._pre_stmt_lines.append(f"{cur_ind}if not {has_v}:")
                        if sep_lit is not None:
                            self._emit_bytebuf_write_lit(res_v, sep_lit, cur_ind + "    ")
                        elif sep_kind == "strview":
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v}.write_strview({sep_hold})")
                        elif sep_kind == "pystr":
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v}.write_pystr({sep_hold})")
                        else:
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v}.write_str({sep_hold})")
                        self._pre_stmt_lines.append(f"{cur_ind}else:")
                        self._pre_stmt_lines.append(f"{cur_ind}    {has_v} = False")
                    self._emit_bytebuf_write_expr(res_v, elt_node, elt_mt, cur_ind)
                else:
                    elt_pre, elt_code = self._capture_pre_stmt(lambda: self.visit_expr(elt_node))
                    self._pre_stmt_lines.extend(elt_pre)
                    cur_ind = self.indent()
                    if kind == "listcomp":
                        elt_mt = self._infer_expr_mojo_type(elt_node)
                        if elt_code in self._owned_tmps:
                            append_arg = f"{elt_code}^"
                        elif elt_mt == "_PyStr":
                            append_arg = f"{elt_code}.to_string()"
                        elif elt_mt == "Codepoint":
                            append_arg = f"String({elt_code})"
                        elif isinstance(elt_node, ast.Name) and (elt_mt == "String" or (elt_mt and elt_mt.startswith("List["))):
                            append_arg = f"{elt_code}.copy()"
                        else:
                            append_arg = elt_code
                        self._pre_stmt_lines.append(f"{cur_ind}{res_v}.append({append_arg})")
                    elif kind == "dictcomp":
                        kv = self._parse_dict_mojo_kv(acc_type)
                        assert kv is not None and val_node is not None
                        k_mj, v_mj = kv
                        k_mt = self._infer_expr_mojo_type(elt_node)
                        k_coerced = self._coerce_typed_val(elt_code, k_mt, k_mj)
                        if elt_code in self._owned_tmps and k_coerced == elt_code:
                            k_bind = f"{k_coerced}^"
                        elif k_mj == "String" and isinstance(elt_node, ast.Name) and k_mt == "String":
                            k_bind = f"{k_coerced}.copy()"
                        else:
                            k_bind = k_coerced
                        v_pre, v_code = self._capture_pre_stmt(lambda: self.visit_expr(val_node))
                        self._pre_stmt_lines.extend(v_pre)
                        v_mt = self._infer_expr_mojo_type(val_node)
                        v_coerced = self._coerce_typed_val(v_code, v_mt, v_mj)
                        if v_code in self._owned_tmps and v_coerced == v_code:
                            v_bind = f"{v_coerced}^"
                        elif v_mj == "String" and isinstance(val_node, ast.Name) and v_mt == "String":
                            v_bind = f"{v_coerced}.copy()"
                        else:
                            v_bind = v_coerced
                        self._pre_stmt_lines.append(f"{cur_ind}{res_v}[{k_bind}] = {v_bind}")
                    elif kind == "set_from_iter":
                        k_mj = self._parse_set_mojo_k(acc_type) or "Int"
                        k_mt = self._infer_expr_mojo_type(elt_node)
                        k_coerced = self._coerce_typed_val(elt_code, k_mt, k_mj)
                        if elt_code in self._owned_tmps and k_coerced == elt_code:
                            k_bind = f"{k_coerced}^"
                        elif k_mj == "String" and isinstance(elt_node, ast.Name) and k_mt == "String":
                            k_bind = f"{k_coerced}.copy()"
                        else:
                            k_bind = k_coerced
                        self._pre_stmt_lines.append(f"{cur_ind}{res_v}[{k_bind}] = 1")
                    elif kind == "any":
                        self._pre_stmt_lines.append(f"{cur_ind}if _py_bool({elt_code}):")
                        self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = True")
                        if broke_v is not None:
                            self._pre_stmt_lines.append(f"{cur_ind}    {broke_v} = True")
                        self._pre_stmt_lines.append(f"{cur_ind}    break")
                    elif kind == "all":
                        self._pre_stmt_lines.append(f"{cur_ind}if not _py_bool({elt_code}):")
                        self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = False")
                        if broke_v is not None:
                            self._pre_stmt_lines.append(f"{cur_ind}    {broke_v} = True")
                        self._pre_stmt_lines.append(f"{cur_ind}    break")
                    elif kind == "sum":
                        elt_mt = self._infer_expr_mojo_type(elt_node)
                        sum_t = acc_type or "Int"
                        val_add = self._coerce_typed_val(elt_code, elt_mt, sum_t)
                        if sum_np_hit_v and sum_np_hit_expr:
                            self._pre_stmt_lines.append(f"{cur_ind}{sum_np_hit_v} = {sum_np_hit_v} or ({sum_np_hit_expr})")
                        if sum_comp_v:
                            if sum_np_cond:
                                self._pre_stmt_lines.append(f"{cur_ind}if {sum_np_cond}:")
                                self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = _checked_add({res_v}, {val_add})")
                                self._pre_stmt_lines.append(f"{cur_ind}else:")
                                self._pre_stmt_lines.append(f"{cur_ind}    _hl_neumaier_step({res_v}, {sum_comp_v}, {val_add})")
                            else:
                                self._pre_stmt_lines.append(f"{cur_ind}_hl_neumaier_step({res_v}, {sum_comp_v}, {val_add})")
                        else:
                            self._pre_stmt_lines.append(f"{cur_ind}{res_v} = _checked_add({res_v}, {val_add})")
                    elif is_mm:
                        best_t = acc_type or "Int"
                        elt_mt = self._infer_expr_mojo_type(elt_node)
                        val_c = self._coerce_typed_val(elt_code, elt_mt, best_t)
                        cand_v = self._next_tmp(f"_{kind}_c")
                        if elt_code in self._owned_tmps and val_c == elt_code:
                            cand_bind = f"{val_c}^"
                        elif best_t == "String" and isinstance(elt_node, ast.Name) and elt_mt == "String":
                            cand_bind = f"{val_c}.copy()"
                        else:
                            cand_bind = val_c
                        self._pre_stmt_lines.append(f"{cur_ind}var {cand_v}: {best_t} = {cand_bind}")
                        mv_c = "^" if best_t == "String" else ""
                        op_sym = "<" if kind == "min" else ">"
                        if key_arg is not None:
                            k_pre, k_expr, k_inf = self._eval_minmax_key(key_arg, cand_v, best_t)
                            self._pre_stmt_lines.extend(k_pre)
                            ck_v = self._next_tmp(f"_{kind}_ck")
                            if k_expr in self._owned_tmps:
                                ck_bind = f"{k_expr}^"
                            elif key_t == "String" and k_inf == "String":
                                ck_bind = f"{k_expr}.copy()" if not k_expr.startswith("String(") else k_expr
                            else:
                                ck_bind = k_expr
                            self._pre_stmt_lines.append(f"{cur_ind}var {ck_v}: {key_t} = {ck_bind}")
                            mv_k = "^" if key_t == "String" else ""
                            cmp_s = self._cmp_lt_gt(ck_v, best_k_v, op_sym, key_t)
                            self._pre_stmt_lines.append(f"{cur_ind}if not {has_v}:")
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = {cand_v}{mv_c}")
                            self._pre_stmt_lines.append(f"{cur_ind}    {best_k_v} = {ck_v}{mv_k}")
                            self._pre_stmt_lines.append(f"{cur_ind}    {has_v} = True")
                            self._pre_stmt_lines.append(f"{cur_ind}elif {cmp_s}:")
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = {cand_v}{mv_c}")
                            self._pre_stmt_lines.append(f"{cur_ind}    {best_k_v} = {ck_v}{mv_k}")
                        else:
                            cmp_s = self._cmp_lt_gt(cand_v, res_v, op_sym, best_t)
                            self._pre_stmt_lines.append(f"{cur_ind}if not {has_v}:")
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = {cand_v}{mv_c}")
                            self._pre_stmt_lines.append(f"{cur_ind}    {has_v} = True")
                            self._pre_stmt_lines.append(f"{cur_ind}elif {cmp_s}:")
                            self._pre_stmt_lines.append(f"{cur_ind}    {res_v} = {cand_v}{mv_c}")
            finally:
                self._loop_broke_vars.pop()
                self.indent_level -= if_depth + 1
                self._comp_var_map = saved_cvm
                self.var_types = saved_vt
                self.pure_int_vars = saved_pure
                self._restore_bounds(snap)
            if strict_info is not None:
                self._pre_stmt_lines.extend(strict_info[1])

        _emit_gen(0)
        if kind == "join":
            join_s = self._next_tmp("_joins")
            self._pre_stmt_lines.append(f"{ind}var {join_s}: String = {res_v}.to_string()")
            self._owned_tmps.add(join_s)
            self.var_types[join_s] = "String"
            return join_s
        if is_mm:
            best_t = acc_type or "Int"
            mv_d = "^" if best_t == "String" else ""
            if default_arg is not None:
                self._pre_stmt_lines.append(f"{ind}if not {has_v}:")
                self._pre_stmt_lines.append(f"{ind}    {res_v} = {def_v}{mv_d}")
            else:
                self._pre_stmt_lines.append(f"{ind}if not {has_v}:")
                self._pre_stmt_lines.append(f'{ind}    raise Error("HOTLOOP_VALUE_ERROR: {kind}() iterable argument is empty")')
        if sum_comp_v:
            self._pre_stmt_lines.append(f"{ind}{res_v} = _hl_neumaier_finish({res_v}, {sum_comp_v})")
        return res_v

    @staticmethod
    def _name_used_in_stmts(var_name: str, stmts: List[ast.stmt]) -> bool:
        for st in stmts:
            for nd in _opt_analysis.fast_walk(st):
                if isinstance(nd, ast.Name) and nd.id == var_name:
                    return True
        return False

    def _emit_stmt_block(self, stmts: List[ast.stmt]) -> List[str]:
        out: List[str] = []
        i = 0
        n = len(stmts)
        while i < n:
            if i + 1 < n:
                fused = self._try_fuse_dict_setdefault_pair(stmts[i], stmts[i + 1])
                if fused is not None:
                    out.append(fused)
                    i += 2
                    continue
                # Fuse `rows = src.split(sep)` + `for x in rows:` when rows is not used after the loop
                s1, s2 = stmts[i], stmts[i + 1]
                if isinstance(s2, ast.For) and isinstance(s2.iter, ast.Name) and not s2.orelse:
                    tgt_n = None
                    val_call = None
                    if isinstance(s1, ast.Assign) and len(s1.targets) == 1 and isinstance(s1.targets[0], ast.Name) and isinstance(s1.value, ast.Call):
                        tgt_n, val_call = s1.targets[0].id, s1.value
                    elif isinstance(s1, ast.AnnAssign) and isinstance(s1.target, ast.Name) and isinstance(s1.value, ast.Call):
                        tgt_n, val_call = s1.target.id, s1.value
                    if (
                        tgt_n is not None
                        and tgt_n == s2.iter.id
                        and not self._name_used_in_stmts(tgt_n, stmts[i + 2:])
                        and isinstance(val_call.func, ast.Attribute)
                        and val_call.func.attr in ("split", "splitlines")
                        and not any(isinstance(nd, ast.Name) and nd.id == tgt_n for nd in _opt_analysis.fast_walk(ast.Module(body=s2.body, type_ignores=[])))
                    ):
                        # Only safe if tgt_n wasn't previously bound in an outer scope that reads it later
                        if not any(tgt_n in sc for sc in self.scopes):
                            rewritten_for = ast.For(
                                target=s2.target,
                                iter=val_call,
                                body=s2.body,
                                orelse=s2.orelse,
                                type_comment=getattr(s2, "type_comment", None),
                            )
                            ast.copy_location(rewritten_for, s2)
                            out.append(self.visit_stmt(rewritten_for))
                            i += 2
                            continue
                # Fuse `norm = line.replace(c1, c2)` + `parts = norm.split(c2)` when norm is unused after s2
                if isinstance(s2, (ast.Assign, ast.AnnAssign)):
                    n1_tgt = None
                    n1_val = None
                    if isinstance(s1, ast.Assign) and len(s1.targets) == 1 and isinstance(s1.targets[0], ast.Name):
                        n1_tgt, n1_val = s1.targets[0].id, s1.value
                    elif isinstance(s1, ast.AnnAssign) and isinstance(s1.target, ast.Name):
                        n1_tgt, n1_val = s1.target.id, s1.value
                    n2_val = s2.value
                    if (
                        n1_tgt is not None
                        and not any(n1_tgt in sc for sc in self.scopes)
                        and isinstance(n1_val, ast.Call)
                        and isinstance(n1_val.func, ast.Attribute)
                        and n1_val.func.attr == "replace"
                        and not n1_val.keywords
                        and len(n1_val.args) == 2
                        and isinstance(n1_val.args[0], ast.Constant)
                        and isinstance(n1_val.args[0].value, str)
                        and len(n1_val.args[0].value) == 1
                        and ord(n1_val.args[0].value) < 128
                        and isinstance(n1_val.args[1], ast.Constant)
                        and isinstance(n1_val.args[1].value, str)
                        and len(n1_val.args[1].value) == 1
                        and ord(n1_val.args[1].value) < 128
                        and isinstance(n2_val, ast.Call)
                        and isinstance(n2_val.func, ast.Attribute)
                        and n2_val.func.attr == "split"
                        and not n2_val.keywords
                        and len(n2_val.args) == 1
                        and isinstance(n2_val.func.value, ast.Name)
                        and n2_val.func.value.id == n1_tgt
                        and isinstance(n2_val.args[0], ast.Constant)
                        and n2_val.args[0].value == n1_val.args[1].value
                        and not self._name_used_in_stmts(n1_tgt, stmts[i + 2:])
                    ):
                        chained = ast.Call(
                            func=ast.Attribute(value=n1_val, attr="split", ctx=ast.Load()),
                            args=n2_val.args,
                            keywords=n2_val.keywords,
                        )
                        ast.copy_location(chained, n2_val)
                        if isinstance(s2, ast.Assign):
                            rewritten_s2 = ast.Assign(targets=s2.targets, value=chained)
                        else:
                            rewritten_s2 = ast.AnnAssign(target=s2.target, annotation=s2.annotation, value=chained, simple=s2.simple)
                        ast.copy_location(rewritten_s2, s2)
                        out.append(self.visit_stmt(rewritten_s2))
                        i += 2
                        continue
            out.append(self.visit_stmt(stmts[i]))
            i += 1
        return out

    def _try_fuse_dict_setdefault_pair(self, s1: ast.stmt, s2: ast.stmt) -> Optional[str]:
        call_node: Optional[ast.Call] = None
        if isinstance(s1, ast.Expr) and isinstance(s1.value, ast.Call):
            call_node = s1.value
        elif (
            isinstance(s1, ast.Assign)
            and len(s1.targets) == 1
            and isinstance(s1.targets[0], ast.Name)
            and s1.targets[0].id == "_"
            and isinstance(s1.value, ast.Call)
        ):
            call_node = s1.value
        if call_node is None or not isinstance(call_node.func, ast.Attribute):
            return None
        if call_node.func.attr != "setdefault" or call_node.keywords or len(call_node.args) != 2:
            return None
        if not isinstance(call_node.func.value, ast.Name):
            return None
        d_name = call_node.func.value.id
        kv = self._parse_dict_mojo_kv(self._infer_expr_mojo_type(call_node.func.value))
        if kv is None or kv[1] != "Int":
            return None
        k_node = call_node.args[0]
        if not isinstance(k_node, (ast.Name, ast.Constant)):
            return None
        init_node = call_node.args[1]
        if self._infer_expr_mojo_type(init_node) not in ("Int", "Bool"):
            return None
        delta_expr: Optional[ast.expr] = None
        delta_neg = False
        if (
            isinstance(s2, ast.AugAssign)
            and isinstance(s2.target, ast.Subscript)
            and isinstance(s2.target.value, ast.Name)
            and s2.target.value.id == d_name
            and isinstance(s2.op, (ast.Add, ast.Sub))
            and ast.dump(s2.target.slice) == ast.dump(k_node)
        ):
            delta_expr = s2.value
            delta_neg = isinstance(s2.op, ast.Sub)
        elif (
            isinstance(s2, ast.Assign)
            and len(s2.targets) == 1
            and isinstance(s2.targets[0], ast.Subscript)
            and isinstance(s2.targets[0].value, ast.Name)
            and s2.targets[0].value.id == d_name
            and ast.dump(s2.targets[0].slice) == ast.dump(k_node)
            and isinstance(s2.value, ast.BinOp)
            and isinstance(s2.value.op, (ast.Add, ast.Sub))
            and isinstance(s2.value.left, ast.Subscript)
            and isinstance(s2.value.left.value, ast.Name)
            and s2.value.left.value.id == d_name
            and ast.dump(s2.value.left.slice) == ast.dump(k_node)
        ):
            delta_expr = s2.value.right
            delta_neg = isinstance(s2.value.op, ast.Sub)
        if delta_expr is None or self._infer_expr_mojo_type(delta_expr) not in ("Int", "Bool"):
            return None
        pre_lines, emitted = self._capture_pre_stmt(lambda: (
            self.visit_expr(call_node.func.value),
            self._coerce_dict_key(k_node, kv[0], own=False),
            self._infer_expr_mojo_type(init_node),
            self.visit_expr(init_node),
            self._infer_expr_mojo_type(delta_expr),
            self.visit_expr(delta_expr),
        ))
        arr_expr, kc, it_t, it_c, rt_t, rt_c = emitted
        init_i = f"(1 if {it_c} else 0)" if it_t == "Bool" else it_c
        rhs_i = f"(1 if {rt_c} else 0)" if rt_t == "Bool" else rt_c
        delta_c = f"(-({rhs_i}))" if delta_neg else rhs_i
        self._invalidate_bounds(set())
        ind = self.indent()
        return "\n".join([*pre_lines, f"{ind}_py_dict_add_default_int({arr_expr}, {kc}, {init_i}, {delta_c})"])

    def visit_stmt(self, node: ast.stmt) -> str:
        pre_lines, out = self._capture_pre_stmt(lambda: self._visit_stmt_with_origin(node))
        if pre_lines:
            return "\n".join([*pre_lines, out])
        return out

    def _visit_stmt_with_origin(self, node: ast.stmt) -> str:
        plan=self.origin_plan
        if plan is None:
            if not self.ptr_np_tracking:
                return self._visit_stmt(node)
            if isinstance(node, ast.Return):
                val_stmt = self._visit_stmt(node)
                np_flag = self._emit_is_np(node.value) if node.value is not None else "False"
                self._ptr_ret_np_exprs.append(np_flag)
                prefix = self.indent() + "return "
                if val_stmt.startswith(prefix):
                    return prefix + f"({val_stmt[len(prefix):]}, -1, -1, {np_flag})"
                return val_stmt
            self._last_simd_emitted = False
            res = self._visit_stmt(node)
            ptr_np_upd = self._emit_ptr_np_update(node)
            if ptr_np_upd is not None:
                if isinstance(node, ast.For) and self._last_simd_emitted:
                    self._last_simd_emitted = False
                    return res
                if isinstance(node, ast.For):
                    return self._inject_for_np_upd(res, ptr_np_upd)
                return res + "\n" + ptr_np_upd
            return res
        targets=_return_origin._targets(node)
        tracked=[name for name in targets if name in plan.tags]
        if isinstance(node, ast.Assign) and tracked:
            pairs = _return_origin._unpack_pairs(node)
            if pairs is not None:
                lines_u: List[str] = []
                ind = self.indent()
                staged = []
                for idx_p, (tname, rhs_elt) in enumerate(pairs):
                    el_lines, code_e, tag_e, slot_e = self._origin_expr(rhs_elt)
                    lines_u.extend(el_lines)
                    tmp_v = self._next_tmp(f"_tu_{idx_p}")
                    tmp_t = plan.temporary()
                    tmp_s = plan.temporary()
                    rhs_mt = self._infer_expr_mojo_type(rhs_elt)
                    if code_e in self._owned_tmps:
                        rhs_bind = f"{code_e}^"
                    elif isinstance(rhs_elt, ast.Name) and (rhs_mt in ("String", "_PyStr") or (rhs_mt is not None and rhs_mt.startswith("List["))):
                        rhs_bind = f"{code_e}.to_string()" if rhs_mt == "_PyStr" else f"{code_e}.copy()"
                    else:
                        rhs_bind = code_e
                    lines_u.append(f"{ind}var {tmp_v} = {rhs_bind}")
                    tmp_t = plan.temporary()
                    tmp_s = plan.temporary()
                    if tname in plan.tags:
                        lines_u.append(f"{ind}var {tmp_t}: Int = {tag_e}")
                        lines_u.append(f"{ind}var {tmp_s}: Int = {slot_e}")
                    staged.append((tname, tmp_v, tmp_t, tmp_s, "String" if rhs_mt == "_PyStr" else rhs_mt))
                self._invalidate_bounds({t for t, *_ in staged})
                for tname, tmp_v, tmp_t, tmp_s, tgt_mt in staged:
                    is_decl = any(tname in s for s in self.scopes)
                    move_sfx = "^" if (tgt_mt == "String" or (tgt_mt is not None and tgt_mt.startswith("List["))) else ""
                    if is_decl:
                        lines_u.append(f"{ind}{tname} = {tmp_v}{move_sfx}")
                    else:
                        self.scopes[-1].add(tname)
                        if tgt_mt:
                            self.var_types[tname] = tgt_mt
                        annot = f": {tgt_mt}" if tgt_mt else ""
                        lines_u.append(f"{ind}var {tname}{annot} = {tmp_v}{move_sfx}")
                    if tname in plan.tags:
                        lines_u.append(f"{ind}{plan.tags[tname]} = {tmp_t}")
                        lines_u.append(f"{ind}{plan.slots[tname]} = {tmp_s}")
                ptr_np_upd = self._emit_ptr_np_update(node)
                if ptr_np_upd is not None:
                    lines_u.append(ptr_np_upd)
                return "\n".join(lines_u)
        if isinstance(node,ast.AugAssign) and tracked and isinstance(node.op,ast.Mod) and self.var_types.get(targets[0])=="Int":
            expression=ast.copy_location(ast.BinOp(left=copy.deepcopy(node.target),op=ast.Mod(),right=node.value),node)
            replacement=ast.copy_location(ast.Assign(targets=[node.target],value=expression),node)
            return self.visit_stmt(replacement)
        if isinstance(node,ast.AugAssign) and tracked and self.var_types.get(targets[0]) in ("String", "_ByteBuf") and isinstance(node.op,ast.Add):
            name=targets[0]
            lines,value,tag,slot=self._origin_expr(node.value)
            target_tag,target_slot=plan.reference(name)
            # Materialize a nontrivial RHS before both its empty test and write.
            # Otherwise a fresh-return helper or formatting call would run twice.
            typ=self.var_types.get(value)
            if (not isinstance(node.value,(ast.Name,ast.Constant)) or typ=="_PyStr") and typ!="_ByteSpan":
                temp=plan.temporary()
                expression=value+".to_string()" if typ=="_PyStr" else value
                lines.append(self.indent()+f"var {temp} = {expression}")
                self.var_types[temp]="String" if typ=="_PyStr" or plan.expression_type(node.value)=="str" else (typ or "String")
                value=temp
            # Empty concatenation preserves an operand; nonempty construction is fresh.
            # Byte length is O(1); never scan UTF-8 output on every append.
            constant=isinstance(node.value,ast.Constant) and type(node.value.value) is str
            typ=self.var_types.get(value)
            rhs_empty=("True" if node.value.value=="" else "False") if constant else ("False" if typ in ("Codepoint","_ByteOrd","_UnicodeOrd") else f"not _py_bool({value})")
            empty_chk=f"{name}.is_empty()" if self.var_types.get(name)=="_ByteBuf" else f"{name}.byte_length() == 0"
            if rhs_empty!="True":
                outer=[] if rhs_empty=="False" else [self.indent()+f"if not ({rhs_empty}):"]
                level=self.indent()+("" if rhs_empty=="False" else "    ")
                if tag=="-1" and slot=="-1":
                    lines+=outer+[level+f"{target_tag} = -1",level+f"{target_slot} = -1"]
                else:
                    lines+=outer+[level+f"if {empty_chk}:",level+f"    {target_tag} = {tag}",level+f"    {target_slot} = {slot}",
                        level+"else:",level+f"    {target_tag} = -1",level+f"    {target_slot} = -1"]
            replacement=copy.deepcopy(node)
            if lines and not constant and typ!="_ByteSpan":
                temp=plan.temporary()
                # The lowered expression may be a string literal or a Codepoint.
                lines.append(self.indent()+f"var {temp} = {value}")
                self.var_types[temp]=typ or "String"
                replacement.value=ast.Name(id=temp,ctx=ast.Load())
            return "\n".join([*lines,self._visit_stmt(replacement)])
        _is_ann_empty_coll = (
            isinstance(node, ast.AnnAssign)
            and (parse_local_dict_type(node.annotation) is not None or parse_local_set_type(node.annotation) is not None)
            and (
                node.value is None
                or (isinstance(node.value, ast.Dict) and not node.value.keys)
                or (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == "set" and not node.value.args and not node.value.keywords)
            )
        )
        if isinstance(node,ast.Return) or (tracked and not isinstance(node,ast.AugAssign) and not _is_ann_empty_coll):
            value=node.value
            if value is None:
                raise ASTTranspileError("Unproven annotation-only/empty return")
            _pre_cnt = len(self._pre_stmt_lines)
            _old_want = self._want_direct_pystr
            if isinstance(node, ast.Return) and self.direct_pyobj_builder and self._no_pre_stmt_depth == 0:
                self._want_direct_pystr = self._is_direct_bytebuf_expr(value)
            try:
                lines,code,tag,slot=self._origin_expr(value)
            finally:
                self._want_direct_pystr = _old_want
            if isinstance(node, ast.Return) and plan.static_returns is not None:
                _rk = (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))
                if _rk in plan.static_returns:
                    tag, slot = plan.static_returns[_rk]
            replacement=copy.deepcopy(node)
            # Simple aliases keep existing _PyStr/Codepoint-aware statement lowering.
            if len(self._pre_stmt_lines) > _pre_cnt:
                replacement.value = ast.Name(id=code, ctx=ast.Load())
                if code in self._direct_pystr_tmps:
                    self.var_types[code] = "PyObjectPtr"
                else:
                    _inferred_c = self._infer_expr_mojo_type(value)
                    if _inferred_c:
                        self.var_types[code] = _inferred_c
            elif lines or code != self._capture_pre_stmt(lambda: self.visit_expr(value))[1]:
                tmp=plan.temporary()
                lines.append(self.indent()+f"var {tmp} = {code}")
                if code in self.var_types: self.var_types[tmp]=self.var_types[code]
                replacement.value=ast.Name(id=tmp,ctx=ast.Load())
            result=self._visit_stmt(replacement)
            if isinstance(node,ast.Assign) and isinstance(replacement.value,ast.Name):
                source_type=self.var_types.get(replacement.value.id)
                if source_type:
                    for name in targets:
                        self.var_types.setdefault(name,"String" if source_type=="_PyStr" else source_type)
            if isinstance(node,ast.Return):
                prefix=self.indent()+"return "
                if self.ptr_np_tracking:
                    np_flag = self._emit_is_np(value)
                    self._ptr_ret_np_exprs.append(np_flag)
                    result=prefix+f"({result[len(prefix):]}, {tag}, {slot}, {np_flag})"
                elif self.direct_pyobj_builder:
                    ind = self.indent()
                    if isinstance(value, ast.Name) and self.var_types.get(value.id) == "_ByteBuf":
                        _af = "_hl_ascii_fn" if self.direct_ascii_fn_param else ""
                        ptr_expr = f"{value.id}.to_pyobject_ptr({_af})"
                        if tag == "-1":
                            result = f"{ind}return ({ptr_expr}, -1, -1)"
                        else:
                            result = (
                                f"{ind}if {tag} != -1 and {tag} != -3:\n"
                                f"{ind}    return (PyObjectPtr(), {tag}, {slot})\n"
                                f"{ind}return ({ptr_expr}, -1, -1)"
                            )
                    elif isinstance(replacement.value, ast.Name) and replacement.value.id in self._direct_pystr_tmps:
                        ret_p = result[len(prefix):]
                        if tag == "-1":
                            result = f"{ind}return ({ret_p}, -1, -1)"
                        else:
                            result = (
                                f"{ind}if {tag} != -1 and {tag} != -3:\n"
                                f"{ind}    return (PyObjectPtr(), {tag}, {slot})\n"
                                f"{ind}return ({ret_p}, -1, -1)"
                            )
                    else:
                        ret_expr = result[len(prefix):]
                        if tag == "-1":
                            result = f"{ind}return (_capi_box_str_ptr({ret_expr}), -1, -1)"
                        elif tag == "-3":
                            result = f"{ind}return (_capi_fresh_str_ptr({ret_expr}), -1, -1)"
                        elif tag != "-1" and tag.lstrip("-").isdigit():
                            result = f"{ind}return (PyObjectPtr(), {tag}, {slot})"
                        else:
                            result = (
                                f"{ind}if {tag} == -3:\n"
                                f"{ind}    return (_capi_fresh_str_ptr({ret_expr}), -1, -1)\n"
                                f"{ind}if {tag} != -1:\n"
                                f"{ind}    return (PyObjectPtr(), {tag}, {slot})\n"
                                f"{ind}return (_capi_box_str_ptr({ret_expr}), -1, -1)"
                            )
                else:
                    result=prefix+f"({result[len(prefix):]}, {tag}, {slot})"
            else:
                for name in tracked:
                    result+=f"\n{self.indent()}{plan.tags[name]} = {tag}\n{self.indent()}{plan.slots[name]} = {slot}"
                ptr_np_upd = self._emit_ptr_np_update(node)
                if ptr_np_upd is not None:
                    result+=f"\n{ptr_np_upd}"
            return "\n".join([*lines,result])
        self._last_simd_emitted = False
        result=self._visit_stmt(node)
        for name in tracked:
            result+=f"\n{self.indent()}{plan.tags[name]} = -1\n{self.indent()}{plan.slots[name]} = -1"
        ptr_np_upd = self._emit_ptr_np_update(node)
        if ptr_np_upd is not None:
            if isinstance(node, ast.For) and self._last_simd_emitted:
                self._last_simd_emitted = False
                return result
            if isinstance(node, ast.For):
                return self._inject_for_np_upd(result, ptr_np_upd)
            result += f"\n{ptr_np_upd}"
        return result


    def _unicode_read(self, vname: str, safety: str, idx_code: str) -> str:
        safe_idx = idx_code if safety == "inbounds" else f"_checked_index({idx_code}, _py_len_{vname})"
        k = self.pinned_unicode_kinds.get(vname)
        if k == 1:
            return f"Int(_udata_{vname}[unsafe_offset={safe_idx}])"
        if k == 2:
            return f"Int(_udata_{vname}.unsafe_bitcast[UInt16]()[unsafe_offset={safe_idx}])"
        if k == 4:
            return f"Int(_udata_{vname}.unsafe_bitcast[UInt32]()[unsafe_offset={safe_idx}])"
        return f"_capi_read_char_uptr({vname}, {safe_idx}, _ukind_{vname}, _udata_{vname})"

    def _emit_ptr_simd_for(self, node: ast.For, plan: Dict[str, Any]) -> str:
        ind = self.indent()
        ivar = plan["ivar"]
        start_c = self.visit_expr(plan["start_expr"])
        stop_c = self.visit_expr(plan["stop_expr"])
        s_tmp = self._next_tmp("_s_start")
        e_tmp = self._next_tmp("_s_stop")
        safe_tmp = self._next_tmp("_s_safe")

        lines = [
            f"{ind}var {s_tmp}: Int = {start_c}",
            f"{ind}var {e_tmp}: Int = {stop_c}",
            f"{ind}var {safe_tmp}: Bool = ({s_tmp} >= 0)",
        ]
        buf_np_exprs = []
        for bname, (min_off, max_off) in sorted(plan["buf_offsets"].items()):
            ptr_len = self.active_ptr_lens[bname]
            if min_off != 0:
                lines.append(f"{ind}{safe_tmp} = {safe_tmp} and (({s_tmp} + ({min_off})) >= 0)")
            if max_off != 0:
                lines.append(f"{ind}{safe_tmp} = {safe_tmp} and (({e_tmp} + ({max_off})) <= {ptr_len})")
            else:
                lines.append(f"{ind}{safe_tmp} = {safe_tmp} and ({e_tmp} <= {ptr_len})")
            buf_np_exprs.append(f"_np_{bname}")

        min_trips = 8 if plan["kind"] in ("argmin", "argmax") else 4
        lines.append(f"{ind}if {safe_tmp} and (({e_tmp} - {s_tmp}) >= {min_trips}):")
        b_ind = ind + "    "
        lines.append(f"{b_ind}var {ivar}: Int = {s_tmp}")

        _MVEC_SLOTS = {
            "sin": (0, 1),
            "cos": (1, 1),
            "atan2": (2, 2),
            "exp": (3, 1),
            "log": (4, 1),
            "pow": (5, 2),
            "tan": (6, 1),
            "hypot": (7, 2),
        }
        iter_arr = plan.get("iter_arr")
        elem_var = plan.get("elem_var")
        iter_pairs: List[Tuple[str, str]] = list(
            plan.get("iter_pairs") or ([(elem_var, iter_arr)] if iter_arr is not None and elem_var is not None else [])
        )
        zip_strict = bool(plan.get("zip_strict", False))
        log_checks = plan.get("log_checks", ())
        for _dv in plan.get("inv_div_vars", ()):
            lines.append(f"{b_ind}if {_dv} == 0.0:")
            lines.append(f'{b_ind}    raise Error("HOTLOOP_ZERO_DIVISION_ERROR: float division by zero")')
        _used_mvec: Dict[str, Tuple[int, int]] = {}
        def _scan_mvec(e: ast.AST) -> None:
            for nd in _opt_analysis.fast_walk(e):
                if (
                    isinstance(nd, ast.Call)
                    and isinstance(nd.func, ast.Attribute)
                    and isinstance(nd.func.value, ast.Name)
                    and nd.func.value.id == "math"
                    and nd.func.attr in _MVEC_SLOTS
                ):
                    _used_mvec[nd.func.attr] = _MVEC_SLOTS[nd.func.attr]
        for st in node.body:
            _scan_mvec(st)
        for sq in plan["sqrt_checks"]:
            _scan_mvec(sq)
        for lc in log_checks:
            _scan_mvec(lc)
        if plan["kind"] == "sum":
            for _, _, _te in plan.get("sums", ()):
                _scan_mvec(_te)

        _vec_loop_vars: Set[str] = {ev for ev, _ in iter_pairs}
        _tail_n = plan.get("tail_count", 1)
        for _pst in node.body[:-_tail_n]:
            if isinstance(_pst, ast.AnnAssign) and isinstance(_pst.target, ast.Name):
                _vec_loop_vars.add(_pst.target.id)
            elif isinstance(_pst, ast.Assign) and len(_pst.targets) == 1 and isinstance(_pst.targets[0], ast.Name):
                _vec_loop_vars.add(_pst.targets[0].id)

        def _make_simd_expr(use_vmath: bool):
            def _simd_vec(e: ast.expr) -> str:
                if isinstance(e, ast.Name) and e.id not in _vec_loop_vars:
                    return f"SIMD[DType.float64, 4]({e.id})"
                return _simd_expr(e)

            _CMP_MAP = {ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.Eq: "eq", ast.NotEq: "ne"}

            def _simd_mask(cond: ast.expr) -> str:
                if isinstance(cond, ast.Compare):
                    cur_l = _simd_vec(cond.left)
                    parts: List[str] = []
                    for op, r_n in zip(cond.ops, cond.comparators):
                        cr = _simd_vec(r_n)
                        parts.append(f"({cur_l}).{_CMP_MAP[type(op)]}({cr})")
                        cur_l = cr
                    return f"({' & '.join(parts)})" if len(parts) > 1 else parts[0]
                if isinstance(cond, ast.BoolOp):
                    joiner = " & " if isinstance(cond.op, ast.And) else " | "
                    return f"({joiner.join(_simd_mask(v) for v in cond.values)})"
                if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
                    return f"(~{_simd_mask(cond.operand)})"
                raise ASTTranspileError(f"Unsupported SIMD condition: {ast.dump(cond)}")

            def _simd_expr(e: ast.expr) -> str:
                if isinstance(e, ast.Constant):
                    return f"SIMD[DType.float64, 4]({repr(float(e.value))})"
                if isinstance(e, ast.Name):
                    return e.id
                if isinstance(e, ast.UnaryOp):
                    opv = _simd_expr(e.operand)
                    return f"(-{opv})" if isinstance(e.op, ast.USub) else opv
                if isinstance(e, ast.Subscript):
                    bn = e.value.id  # type: ignore[attr-defined]
                    sl = e.slice
                    off = 0
                    if isinstance(sl, ast.BinOp):
                        c = _opt_analysis._is_exact_int_const(sl.right) or 0
                        off = c if isinstance(sl.op, ast.Add) else -c
                    idx_s = f"{ivar}" if off == 0 else f"({ivar} + ({off}))"
                    if bn in self.active_ptr_strides:
                        return f"_hl_gather4_f64({bn}, {idx_s}, {self.active_ptr_strides[bn]})"
                    return f"{bn}.unsafe_load[width=4]({idx_s})"
                if isinstance(e, ast.BinOp):
                    lv = _simd_expr(e.left)
                    rv = _simd_expr(e.right)
                    sym = self.visit_op(e.op)
                    return f"({lv} {sym} {rv})"
                if isinstance(e, ast.IfExp):
                    mk = _simd_mask(e.test)
                    bt = _simd_vec(e.body)
                    bf = _simd_vec(e.orelse)
                    return f"({mk}).select({bt}, {bf})"
                if isinstance(e, ast.Call) and isinstance(e.func, ast.Name):
                    if e.func.id == "abs" and len(e.args) == 1:
                        return f"abs({_simd_vec(e.args[0])})"
                    if e.func.id == "float" and len(e.args) == 1:
                        a0 = e.args[0]
                        if isinstance(a0, ast.Name) and self.var_types.get(a0.id) == "Int":
                            return f"SIMD[DType.float64, 4](Float64({a0.id}))"
                        return _simd_vec(a0)
                    if e.func.id in ("min", "max") and len(e.args) == 2:
                        return f"_simd_{e.func.id}_f64({_simd_vec(e.args[0])}, {_simd_vec(e.args[1])})"
                if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute):
                    fn = e.func.attr
                    if fn == "fabs":
                        return f"abs({_simd_vec(e.args[0])})"
                    cargs = ", ".join(_simd_vec(a) for a in e.args)
                    if fn in ("hypot", "exp"):
                        return f"_simd_{fn}({cargs}, {'_vm_' + fn if use_vmath else '0'})"
                    if use_vmath and fn in _used_mvec:
                        return f"_vfn_{fn}({cargs})"
                    return f"math.{fn}({cargs})"
                raise ASTTranspileError(f"Unsupported SIMD expr: {ast.dump(e)}")
            return _simd_expr

        _emit_vm_pre = bool(_used_mvec)
        if _emit_vm_pre:
            self._ptr_uses_vmath = True
            _vm_names = sorted(_used_mvec.keys())
            for _vn in _vm_names:
                lines.append(f"{b_ind}var _vm_{_vn}: Int = 0")
            lines.append(f"{b_ind}var _vm_ok: Bool = False")
            lines.append(f"{b_ind}if _hl_vmath_ptr != 0:")
            lines.append(f"{b_ind}    var _vm_tbl = Pointer(to=_hl_vmath_ptr).unsafe_bitcast[UnsafePointer[Int, ImmutAnyOrigin]]()[]")
            for _vn in _vm_names:
                _slot, _ = _used_mvec[_vn]
                lines.append(f"{b_ind}    _vm_{_vn} = _vm_tbl[unsafe_offset={_slot}]")
            _ok_expr = " and ".join(f"(_vm_{_vn} != 0)" for _vn in _vm_names)
            lines.append(f"{b_ind}    _vm_ok = {_ok_expr}")

        def _make_simd_mask_fn(_se):
            def _simd_mask(cond: ast.expr) -> str:
                if isinstance(cond, ast.Compare):
                    cur_l = _se(cond.left)
                    parts: List[str] = []
                    _CM = {ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.Eq: "eq", ast.NotEq: "ne"}
                    for op, r_n in zip(cond.ops, cond.comparators):
                        cr = _se(r_n)
                        parts.append(f"({cur_l}).{_CM[type(op)]}({cr})")
                        cur_l = cr
                    return f"({' & '.join(parts)})" if len(parts) > 1 else parts[0]
                if isinstance(cond, ast.BoolOp):
                    joiner = " & " if isinstance(cond.op, ast.And) else " | "
                    return f"({joiner.join(_simd_mask(v) for v in cond.values)})"
                if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
                    return f"(~{_simd_mask(cond.operand)})"
                raise ASTTranspileError(f"Unsupported SIMD condition: {ast.dump(cond)}")
            return _simd_mask

        def _emit_simd_prelude(use_vmath: bool, w_ind: str, _se) -> None:
            if use_vmath:
                for _vn in sorted(_used_mvec.keys()):
                    _, _arity = _used_mvec[_vn]
                    _sig_a = "SIMD[DType.float64, 4]" if _arity == 1 else "SIMD[DType.float64, 4], SIMD[DType.float64, 4]"
                    lines.append(f'{w_ind[:-4]}var _vfn_{_vn} = Pointer(to=_vm_{_vn}).unsafe_bitcast[def({_sig_a}) thin abi("C") -> SIMD[DType.float64, 4]]()[]')
            lines.append(f"{w_ind[:-4]}while ({ivar} + 4) <= {e_tmp}:")
            for _ev, _ia in iter_pairs:
                if _ia in self.active_ptr_strides:
                    lines.append(f"{w_ind}var {_ev} = _hl_gather4_f64({_ia}, {ivar}, {self.active_ptr_strides[_ia]})")
                else:
                    lines.append(f"{w_ind}var {_ev} = {_ia}.unsafe_load[width=4]({ivar})")
            for st in node.body[:-_tail_n]:
                if isinstance(st, (ast.AnnAssign, ast.Assign)):
                    tn = st.target.id if isinstance(st, ast.AnnAssign) else st.targets[0].id  # type: ignore[attr-defined]
                    lines.append(f"{w_ind}var {tn} = {_se(st.value)}")  # type: ignore[arg-type]
                elif isinstance(st, ast.If):
                    cur_if: Optional[ast.If] = st
                    while cur_if is not None:
                        lhs_v = cur_if.test.left.id  # type: ignore[attr-defined]
                        op = cur_if.test.ops[0]  # type: ignore[attr-defined]
                        cmp_m = {ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge"}[type(op)]
                        rhs_c = _se(cur_if.test.comparators[0])  # type: ignore[attr-defined]
                        val_c = _se(cur_if.body[0].value)  # type: ignore[attr-defined]
                        lines.append(f"{w_ind}{lhs_v} = {lhs_v}.{cmp_m}({rhs_c}).select({val_c}, {lhs_v})")
                        cur_if = cur_if.orelse[0] if cur_if.orelse else None  # type: ignore[assignment]
            for sq in plan["sqrt_checks"]:
                lines.append(f'{w_ind}if any(({_se(sq)}).lt(SIMD[DType.float64, 4](0.0))):')
                lines.append(f'{w_ind}    raise Error("HOTLOOP_VALUE_ERROR: math domain error")')
            for lc in log_checks:
                lines.append(f'{w_ind}if any(({_se(lc)}).le(SIMD[DType.float64, 4](0.0))):')
                lines.append(f'{w_ind}    raise Error("HOTLOOP_VALUE_ERROR: math domain error")')

        if plan["kind"] in ("argmin", "argmax", "minval", "maxval"):
            has_idx = plan["kind"] in ("argmin", "argmax")
            is_min = plan["kind"] in ("argmin", "minval")
            bv = plan["best_var"]
            bi = plan["best_idx_var"] if has_idx else ""
            sv_tmp = self._next_tmp("_s_best_v")
            ch_tmp = self._next_tmp("_s_chg")
            lines.append(f"{b_ind}var {sv_tmp} = SIMD[DType.float64, 4]({bv})")
            si_tmp = self._next_tmp("_s_best_i")
            st_tmp = self._next_tmp("_s_step")
            lines.append(f"{b_ind}var {si_tmp} = SIMD[DType.int64, 4](-1)")
            lines.append(f"{b_ind}var {st_tmp} = SIMD[DType.int64, 4](0, 1, 2, 3)")
            if not has_idx:
                win_i_v = self._next_tmp("_s_win_i")
                lines.append(f"{b_ind}var {win_i_v}: Int = -1")
            def _emit_arg_while(use_vmath: bool, w_ind: str) -> None:
                _se = _make_simd_expr(use_vmath)
                _emit_simd_prelude(use_vmath, w_ind, _se)
                cand_v = plan["cand_var"]
                mk_tmp = self._next_tmp("_s_mask")
                cmp_m = "lt" if is_min else "gt"
                lines.append(f"{w_ind}var {mk_tmp} = {cand_v}.{cmp_m}({sv_tmp})")
                lines.append(f"{w_ind}if any({mk_tmp}):")
                lines.append(f"{w_ind}    {sv_tmp} = {mk_tmp}.select({cand_v}, {sv_tmp})")
                lines.append(f"{w_ind}    {si_tmp} = {mk_tmp}.select(SIMD[DType.int64, 4]({ivar}) + {st_tmp}, {si_tmp})")
                lines.append(f"{w_ind}{ivar} += 4")
            cmp_sym = "<" if is_min else ">"
            if _emit_vm_pre:
                lines.append(f"{b_ind}if _vm_ok:")
                _emit_arg_while(True, b_ind + "        ")
                lines.append(f"{b_ind}else:")
                _emit_arg_while(False, b_ind + "        ")
            else:
                _emit_arg_while(False, b_ind + "    ")

            ln_v = self._next_tmp("_ln")
            dv_v = self._next_tmp("_dv")
            iv_v = self._next_tmp("_iv")
            lines.append(f"{b_ind}var {ch_tmp}: Bool = False")
            lines.append(f"{b_ind}for {ln_v} in range(4):")
            lines.append(f"{b_ind}    var {dv_v} = {sv_tmp}[{ln_v}]")
            lines.append(f"{b_ind}    var {iv_v} = Int({si_tmp}[{ln_v}])")
            if has_idx:
                lines.append(f"{b_ind}    if ({dv_v} {cmp_sym} {bv}) or (({dv_v} == {bv}) and ({iv_v} >= 0) and (({bi} < 0) or ({iv_v} < {bi}))):")
                lines.append(f"{b_ind}        {bv} = {dv_v}")
                lines.append(f"{b_ind}        {bi} = {iv_v}")
                lines.append(f"{b_ind}        {ch_tmp} = True")
                if self.origin_plan is not None and bi in self.origin_plan.tags:
                    lines.append(f"{b_ind}if {ch_tmp}:")
                    lines.append(f"{b_ind}    {self.origin_plan.tags[bi]} = -1")
                    lines.append(f"{b_ind}    {self.origin_plan.slots[bi]} = -1")
            else:
                lines.append(f"{b_ind}    if ({iv_v} >= 0) and (({dv_v} {cmp_sym} {bv}) or (({dv_v} == {bv}) and (({win_i_v} < 0) or ({iv_v} < {win_i_v})))):")
                lines.append(f"{b_ind}        {bv} = {dv_v}")
                lines.append(f"{b_ind}        {win_i_v} = {iv_v}")
                lines.append(f"{b_ind}        {ch_tmp} = True")
                if self.origin_plan is not None and bv in self.origin_plan.tags:
                    lines.append(f"{b_ind}if {ch_tmp}:")
                    lines.append(f"{b_ind}    {self.origin_plan.tags[bv]} = -1")
                    lines.append(f"{b_ind}    {self.origin_plan.slots[bv]} = -1")
                if self.ptr_np_tracking and bv in self.ptr_np_vars and buf_np_exprs:
                    lines.append(f"{b_ind}if {ch_tmp}:")
                    lines.append(f"{b_ind}    {self.ptr_np_prefix}{bv} = {self.ptr_np_prefix}{bv} or ({' or '.join(buf_np_exprs)})")
        elif plan.get("is_builtin_sum"):
            sums = plan.get("sums") or [(plan["acc_var"], plan["op"], plan["term_expr"])]
            _acc0, _, _term0 = sums[0]
            _comp0 = plan["sum_comp_var"]
            _bsum_np_cond = plan.get("sum_np_cond", "")
            _hit_info = plan.get("sum_np_hit")
            def _emit_bsum_while(use_vmath: bool, use_neu: bool, l_ind: str) -> None:
                _se = _make_simd_expr(use_vmath)
                def _simd_v_fn(ex: ast.expr) -> str:
                    if isinstance(ex, ast.Name) and ex.id in _vec_loop_vars:
                        return ex.id
                    if isinstance(ex, ast.Name) and (ex.id in self.s_floats if hasattr(self, "s_floats") else False):
                        return f"SIMD[DType.float64, 4]({ex.id})"
                    rv = _se(ex)
                    if isinstance(ex, ast.Name) and ex.id not in _vec_loop_vars and self.var_types.get(ex.id) in ("Float64", "Int"):
                        return f"SIMD[DType.float64, 4](Float64({rv}))" if self.var_types.get(ex.id) == "Int" else f"SIMD[DType.float64, 4]({rv})"
                    return rv
                _sm = _make_simd_mask_fn(_simd_v_fn)
                w_ind = l_ind + "    "
                if use_neu:
                    _sv = self._next_tmp("_s_nv")
                    _cv = self._next_tmp("_s_cv")
                    lines.append(f"{l_ind}var {_sv} = SIMD[DType.float64, 4]({_acc0}, -0.0, -0.0, -0.0)")
                    lines.append(f"{l_ind}var {_cv} = SIMD[DType.float64, 4](-0.0)")
                _emit_simd_prelude(use_vmath, w_ind, _se)
                _tv = self._next_tmp("_term_v")
                lines.append(f"{w_ind}var {_tv} = {_se(_term0)}")
                if _hit_info is not None:
                    _hv, _hc_ast, _hnp = _hit_info
                    if _hc_ast is None:
                        lines.append(f"{w_ind}{_hv} = {_hv} or ({_hnp})")
                    else:
                        lines.append(f"{w_ind}if any({_sm(_hc_ast)}):")
                        lines.append(f"{w_ind}    {_hv} = {_hv} or ({_hnp})")
                if use_neu:
                    lines.append(f"{w_ind}_hl_neumaier_step4({_sv}, {_cv}, {_tv})")
                else:
                    for ln_i in range(4):
                        lines.append(f"{w_ind}{_acc0} = _checked_add({_acc0}, {_tv}[{ln_i}])")
                lines.append(f"{w_ind}{ivar} += 4")
                if use_neu:
                    _mk = self._next_tmp("_nk")
                    lines.append(f"{l_ind}{_acc0} = -0.0")
                    lines.append(f"{l_ind}for {_mk} in range(4):")
                    lines.append(f"{l_ind}    _hl_neumaier_step({_acc0}, {_comp0}, {_sv}[{_mk}])")
                    lines.append(f"{l_ind}    _hl_neumaier_step({_acc0}, {_comp0}, {_cv}[{_mk}])")
            def _emit_bsum_vm(use_neu: bool, c_ind: str) -> None:
                if _emit_vm_pre:
                    lines.append(f"{c_ind}if _vm_ok:")
                    _emit_bsum_while(True, use_neu, c_ind + "    ")
                    lines.append(f"{c_ind}else:")
                    _emit_bsum_while(False, use_neu, c_ind + "    ")
                else:
                    _emit_bsum_while(False, use_neu, c_ind)
            if _bsum_np_cond:
                lines.append(f"{b_ind}if {_bsum_np_cond}:")
                _emit_bsum_vm(False, b_ind + "    ")
                lines.append(f"{b_ind}else:")
                _emit_bsum_vm(True, b_ind + "    ")
            else:
                _emit_bsum_vm(True, b_ind)
        else:
            sums = plan.get("sums") or [(plan["acc_var"], plan["op"], plan["term_expr"])]
            def _emit_sum_while(use_vmath: bool, w_ind: str) -> None:
                _se = _make_simd_expr(use_vmath)
                _emit_simd_prelude(use_vmath, w_ind, _se)
                tvs: List[Tuple[str, str, str]] = []
                for _acc, _op_s, _term_e in sums:
                    _tv = self._next_tmp("_term_v")
                    lines.append(f"{w_ind}var {_tv} = {_se(_term_e)}")
                    tvs.append((_acc, "_checked_add" if _op_s == "+" else "_checked_sub", _tv))
                for _acc, _helper, _tv in tvs:
                    for ln_i in range(4):
                        lines.append(f"{w_ind}{_acc} = {_helper}({_acc}, {_tv}[{ln_i}])")
                lines.append(f"{w_ind}{ivar} += 4")
            if _emit_vm_pre:
                lines.append(f"{b_ind}if _vm_ok:")
                _emit_sum_while(True, b_ind + "        ")
                lines.append(f"{b_ind}else:")
                _emit_sum_while(False, b_ind + "        ")
            else:
                _emit_sum_while(False, b_ind + "    ")
            for _acc, _, _ in sums:
                if self.origin_plan is not None and _acc in self.origin_plan.tags:
                    lines.append(f"{b_ind}{self.origin_plan.tags[_acc]} = -1")
                    lines.append(f"{b_ind}{self.origin_plan.slots[_acc]} = -1")
            if self.ptr_np_tracking and any(_acc in self.ptr_np_vars for _acc, _, _ in sums):
                _np_env: Dict[str, bool] = {_ev: True for _ev, _ in iter_pairs}
                def _expr_has_np(ex: ast.expr) -> bool:
                    if isinstance(ex, ast.Constant):
                        return False
                    if isinstance(ex, ast.Name):
                        if ex.id in _np_env:
                            return _np_env[ex.id]
                        return False
                    if isinstance(ex, ast.Subscript):
                        return True
                    if isinstance(ex, ast.IfExp):
                        return _expr_has_np(ex.body) or _expr_has_np(ex.orelse)
                    if isinstance(ex, ast.Call):
                        if isinstance(ex.func, ast.Name) and ex.func.id in ("abs", "min", "max", "float"):
                            return any(_expr_has_np(a) for a in ex.args)
                        return False
                    if isinstance(ex, ast.UnaryOp):
                        return _expr_has_np(ex.operand)
                    if isinstance(ex, ast.BinOp):
                        return _expr_has_np(ex.left) or _expr_has_np(ex.right)
                    return False
                for _bst in node.body[:-_tail_n]:
                    if isinstance(_bst, (ast.AnnAssign, ast.Assign)) and _bst.value is not None:
                        _tn = _bst.target.id if isinstance(_bst, ast.AnnAssign) else _bst.targets[0].id  # type: ignore[attr-defined]
                        _np_env[_tn] = _expr_has_np(_bst.value)
                    elif isinstance(_bst, ast.If):
                        _cv = _bst.test.left.id  # type: ignore[attr-defined]
                        _cur_np = _np_env.get(_cv, False)
                        _if_ptr: Optional[ast.If] = _bst
                        while _if_ptr is not None:
                            _cur_np = _cur_np or _expr_has_np(_if_ptr.body[0].value)  # type: ignore[attr-defined]
                            _if_ptr = _if_ptr.orelse[0] if _if_ptr.orelse else None  # type: ignore[assignment]
                        _np_env[_cv] = _cur_np
                for _acc, _, _term_e in sums:
                    if _acc in self.ptr_np_vars and _expr_has_np(_term_e) and buf_np_exprs:
                        lines.append(f"{b_ind}{self.ptr_np_prefix}{_acc} = {self.ptr_np_prefix}{_acc} or ({' or '.join(buf_np_exprs)})")

        def _emit_scalar_simd_body(in_while: bool) -> None:
            self.scopes.append({ivar})
            prev_it = self.var_types.get(ivar)
            self.var_types[ivar] = "Int"
            prev_el_vts = {ev: self.var_types.get(ev) for ev, _ in iter_pairs}
            snap_b = self._snapshot_bounds()
            if in_while:
                _min_neg = min([0] + [mo for mo, _ in plan["buf_offsets"].values()])
                self.var_min_val[ivar] = max(self.var_min_val.get(ivar, 0), -_min_neg)
                for _bn, (_mo, _mx) in plan["buf_offsets"].items():
                    self.bound_facts.setdefault(ivar, []).append((_bn, _mo, _mx))
            for _ev, _ia in iter_pairs:
                _b_ind = self.indent()
                _sc_off = f"({ivar}) * {self.active_ptr_strides[_ia]}" if _ia in self.active_ptr_strides else ivar
                if any(_ev in sc for sc in self.scopes):
                    lines.append(f"{_b_ind}{_ev} = {_ia}[unsafe_offset={_sc_off}]")
                else:
                    self.scopes[-1].add(_ev)
                    lines.append(f"{_b_ind}var {_ev}: Float64 = {_ia}[unsafe_offset={_sc_off}]")
                self.var_types[_ev] = "Float64"
                if self.ptr_np_tracking and _ev in self.ptr_np_vars:
                    lines.append(f"{_b_ind}{self.ptr_np_prefix}{_ev} = _np_{_ia}")
            if plan.get("is_builtin_sum"):
                _acc0 = plan["acc_var"]
                _comp0 = plan["sum_comp_var"]
                _bsum_np_cond = plan.get("sum_np_cond", "")
                _hit_info = plan.get("sum_np_hit")
                _term_node = plan["term_expr"]
                _sc_ind = self.indent()
                if _hit_info is not None and isinstance(_term_node, ast.IfExp) and _hit_info[1] is not None:
                    _hv, _hc_ast, _hnp = _hit_info
                    _hc_pre, _hc_expr = self._capture_pre_stmt(lambda: self._emit_cond_expr(_hc_ast))
                    lines.extend(_hc_pre)
                    lines.append(f"{_sc_ind}if {_hc_expr}:")
                    self.indent_level += 1
                    _in_ind = self.indent()
                    lines.append(f"{_in_ind}{_hv} = {_hv} or ({_hnp})")
                    _tp_pre, _tc_s = self._capture_pre_stmt(lambda: self.visit_expr(_term_node.body))
                    lines.extend(_tp_pre)
                    _tv_s = self._next_tmp("_tl_v")
                    lines.append(f"{_in_ind}var {_tv_s}: Float64 = {_tc_s}")
                    if _bsum_np_cond:
                        lines.append(f"{_in_ind}if {_bsum_np_cond}:")
                        lines.append(f"{_in_ind}    {_acc0} = _checked_add({_acc0}, {_tv_s})")
                        lines.append(f"{_in_ind}else:")
                        lines.append(f"{_in_ind}    _hl_neumaier_step({_acc0}, {_comp0}, {_tv_s})")
                    else:
                        lines.append(f"{_in_ind}_hl_neumaier_step({_acc0}, {_comp0}, {_tv_s})")
                    self.indent_level -= 1
                else:
                    if _hit_info is not None and _hit_info[1] is None:
                        lines.append(f"{_sc_ind}{_hit_info[0]} = {_hit_info[0]} or ({_hit_info[2]})")
                    _tp_pre, _tc_s = self._capture_pre_stmt(lambda: self.visit_expr(_term_node))
                    lines.extend(_tp_pre)
                    _tv_s = self._next_tmp("_tl_v")
                    lines.append(f"{_sc_ind}var {_tv_s}: Float64 = {_tc_s}")
                    if _bsum_np_cond:
                        lines.append(f"{_sc_ind}if {_bsum_np_cond}:")
                        lines.append(f"{_sc_ind}    {_acc0} = _checked_add({_acc0}, {_tv_s})")
                        lines.append(f"{_sc_ind}else:")
                        lines.append(f"{_sc_ind}    _hl_neumaier_step({_acc0}, {_comp0}, {_tv_s})")
                    else:
                        lines.append(f"{_sc_ind}_hl_neumaier_step({_acc0}, {_comp0}, {_tv_s})")
            else:
                for s in node.body:
                    lines.append(self.visit_stmt(s))
            if in_while:
                lines.append(f"{b_ind}    {ivar} += 1")
            for _ev, prev_el_vt in prev_el_vts.items():
                if prev_el_vt is not None:
                    self.var_types[_ev] = prev_el_vt
                else:
                    self.var_types.pop(_ev, None)
            if prev_it is not None:
                self.var_types[ivar] = prev_it
            else:
                self.var_types.pop(ivar, None)
            self.scopes.pop()
            self._restore_bounds(snap_b)

        lines.append(f"{b_ind}while {ivar} < {e_tmp}:")
        self.indent_level += 2
        _emit_scalar_simd_body(True)
        self.indent_level -= 2

        lines.append(f"{ind}else:")
        self.indent_level += 1
        lines.append(f"{ind}    for {ivar} in range({s_tmp}, {e_tmp}):")
        self.indent_level += 1
        _emit_scalar_simd_body(False)
        self.indent_level -= 2
        if zip_strict and len(iter_pairs) > 1:
            _base_len = self.active_ptr_lens[iter_pairs[0][1]]
            _mism = " or ".join(
                f"({self.active_ptr_lens[_ia]} != {_base_len})" for _, _ia in iter_pairs[1:]
            )
            lines.append(f"{ind}if {_mism}:")
            lines.append(f'{ind}    raise Error("HOTLOOP_VALUE_ERROR: zip() argument length mismatch")')
        if plan.get("is_builtin_sum"):
            lines.append(f"{ind}{plan['acc_var']} = _hl_neumaier_finish({plan['acc_var']}, {plan['sum_comp_var']})")
        self._last_simd_emitted = True
        return "\n".join(lines)

    def _emit_ptr_int_simd_for(self, node: ast.For, plan: Dict[str, Any]) -> str:
        ind = self.indent()
        ivar = plan["ivar"]
        start_c = self.visit_expr(plan["start_expr"])
        stop_c = self.visit_expr(plan["stop_expr"])
        s_tmp = self._next_tmp("_is_start")
        e_tmp = self._next_tmp("_is_stop")
        safe_tmp = self._next_tmp("_is_safe")

        lines = [
            f"{ind}var {s_tmp}: Int = {start_c}",
            f"{ind}var {e_tmp}: Int = {stop_c}",
            f"{ind}var {safe_tmp}: Bool = ({s_tmp} >= 0)",
        ]
        buf_np_exprs = []
        i64_ptrs: Dict[str, str] = {}
        for bname, (min_off, max_off) in sorted(plan["buf_offsets"].items()):
            ptr_len = self.active_ptr_lens[bname]
            if min_off != 0:
                lines.append(f"{ind}{safe_tmp} = {safe_tmp} and (({s_tmp} + ({min_off})) >= 0)")
            if max_off != 0:
                lines.append(f"{ind}{safe_tmp} = {safe_tmp} and (({e_tmp} + ({max_off})) <= {ptr_len})")
            else:
                lines.append(f"{ind}{safe_tmp} = {safe_tmp} and ({e_tmp} <= {ptr_len})")
            buf_np_exprs.append(f"_np_{bname}")
            i64_ptrs[bname] = f"_i64_{bname}"

        min_trips = 8 if plan["kind"] in ("argmin", "argmax") else 4
        lines.append(f"{ind}if {safe_tmp} and (({e_tmp} - {s_tmp}) >= {min_trips}):")
        b_ind = ind + "    "
        lines.append(f"{b_ind}var {ivar}: Int = {s_tmp}")
        for bname, alias in sorted(i64_ptrs.items()):
            lines.append(f"{b_ind}var {alias} = {bname}.unsafe_bitcast[Int64]()")

        iter_arr = plan.get("iter_arr")
        elem_var = plan.get("elem_var")
        iter_pairs: List[Tuple[str, str]] = list(
            plan.get("iter_pairs") or ([(elem_var, iter_arr)] if iter_arr is not None and elem_var is not None else [])
        )
        zip_strict = bool(plan.get("zip_strict", False))

        _vec_loop_vars: Set[str] = {ev for ev, _ in iter_pairs}
        _tail_n = plan.get("tail_count", 1)
        for _pst in node.body[:-_tail_n]:
            if isinstance(_pst, ast.AnnAssign) and isinstance(_pst.target, ast.Name):
                _vec_loop_vars.add(_pst.target.id)
            elif isinstance(_pst, ast.Assign) and len(_pst.targets) == 1 and isinstance(_pst.targets[0], ast.Name):
                _vec_loop_vars.add(_pst.targets[0].id)

        def _is_vec(e: ast.expr) -> str:
            if isinstance(e, ast.Name) and e.id not in _vec_loop_vars:
                return f"SIMD[DType.int64, 4](Int64({e.id}))"
            return _is_expr(e)

        _CMP_MAP = {ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.Eq: "eq", ast.NotEq: "ne"}

        def _is_mask(cond: ast.expr) -> str:
            if isinstance(cond, ast.Compare):
                cur_l = _is_vec(cond.left)
                parts: List[str] = []
                for op, r_n in zip(cond.ops, cond.comparators):
                    cr = _is_vec(r_n)
                    parts.append(f"({cur_l}).{_CMP_MAP[type(op)]}({cr})")
                    cur_l = cr
                return f"({' & '.join(parts)})" if len(parts) > 1 else parts[0]
            if isinstance(cond, ast.BoolOp):
                joiner = " & " if isinstance(cond.op, ast.And) else " | "
                return f"({joiner.join(_is_mask(v) for v in cond.values)})"
            if isinstance(cond, ast.UnaryOp) and isinstance(cond.op, ast.Not):
                return f"(~{_is_mask(cond.operand)})"
            raise ASTTranspileError(f"Unsupported Int SIMD condition: {ast.dump(cond)}")

        def _is_expr(e: ast.expr) -> str:
            if isinstance(e, ast.Constant):
                return f"SIMD[DType.int64, 4](Int64({int(e.value)}))"
            if isinstance(e, ast.Name):
                return e.id
            if isinstance(e, ast.UnaryOp):
                opv = _is_vec(e.operand)
                return f"_simd_i64_neg({opv})" if isinstance(e.op, ast.USub) else opv
            if isinstance(e, ast.Subscript):
                bn = e.value.id  # type: ignore[attr-defined]
                sl = e.slice
                off = 0
                if isinstance(sl, ast.BinOp):
                    c = _opt_analysis._is_exact_int_const(sl.right) or 0
                    off = c if isinstance(sl.op, ast.Add) else -c
                idx_s = f"{ivar}" if off == 0 else f"({ivar} + ({off}))"
                if bn in self.active_ptr_strides:
                    return f"_hl_gather4_i64({i64_ptrs[bn]}, {idx_s}, {self.active_ptr_strides[bn]})"
                return f"{i64_ptrs[bn]}.unsafe_load[width=4]({idx_s})"
            if isinstance(e, ast.BinOp):
                lv = _is_vec(e.left)
                rv = _is_vec(e.right)
                if isinstance(e.op, ast.Add):
                    return f"_simd_i64_add({lv}, {rv})"
                if isinstance(e.op, ast.Sub):
                    return f"_simd_i64_sub({lv}, {rv})"
                if isinstance(e.op, ast.Mult):
                    return f"_simd_i64_mul({lv}, {rv})"
                sym = self.visit_op(e.op)
                return f"({lv} {sym} {rv})"
            if isinstance(e, ast.IfExp):
                mk = _is_mask(e.test)
                bt = _is_vec(e.body)
                bf = _is_vec(e.orelse)
                return f"({mk}).select({bt}, {bf})"
            if isinstance(e, ast.Call) and isinstance(e.func, ast.Name):
                if e.func.id == "abs" and len(e.args) == 1:
                    return f"_simd_i64_abs({_is_vec(e.args[0])})"
                if e.func.id in ("min", "max") and len(e.args) == 2:
                    return f"_simd_i64_{e.func.id}({_is_vec(e.args[0])}, {_is_vec(e.args[1])})"
            raise ASTTranspileError(f"Unsupported Int SIMD expr: {ast.dump(e)}")

        def _emit_prelude(w_ind: str) -> None:
            lines.append(f"{w_ind[:-4]}while ({ivar} + 4) <= {e_tmp}:")
            for _ev, _ia in iter_pairs:
                if _ia in self.active_ptr_strides:
                    lines.append(f"{w_ind}var {_ev} = _hl_gather4_i64({i64_ptrs[_ia]}, {ivar}, {self.active_ptr_strides[_ia]})")
                else:
                    lines.append(f"{w_ind}var {_ev} = {i64_ptrs[_ia]}.unsafe_load[width=4]({ivar})")
            for st in node.body[:-_tail_n]:
                if isinstance(st, (ast.AnnAssign, ast.Assign)):
                    tn = st.target.id if isinstance(st, ast.AnnAssign) else st.targets[0].id  # type: ignore[attr-defined]
                    lines.append(f"{w_ind}var {tn} = {_is_vec(st.value)}")  # type: ignore[arg-type]

        if plan["kind"] in ("argmin", "argmax", "minval", "maxval"):
            has_idx = plan["kind"] in ("argmin", "argmax")
            is_min = plan["kind"] in ("argmin", "minval")
            bv = plan["best_var"]
            bi = plan["best_idx_var"] if has_idx else ""
            sv_tmp = self._next_tmp("_is_best_v")
            ch_tmp = self._next_tmp("_is_chg")
            lines.append(f"{b_ind}var {sv_tmp} = SIMD[DType.int64, 4](Int64({bv}))")
            if has_idx:
                si_tmp = self._next_tmp("_is_best_i")
                st_tmp = self._next_tmp("_is_step")
                lines.append(f"{b_ind}var {si_tmp} = SIMD[DType.int64, 4](-1)")
                lines.append(f"{b_ind}var {st_tmp} = SIMD[DType.int64, 4](0, 1, 2, 3)")
            _emit_prelude(b_ind + "    ")
            cand_v = plan["cand_var"]
            mk_tmp = self._next_tmp("_is_mask")
            cmp_m = "lt" if is_min else "gt"
            lines.append(f"{b_ind}    var {mk_tmp} = {cand_v}.{cmp_m}({sv_tmp})")
            lines.append(f"{b_ind}    if any({mk_tmp}):")
            lines.append(f"{b_ind}        {sv_tmp} = {mk_tmp}.select({cand_v}, {sv_tmp})")
            if has_idx:
                lines.append(f"{b_ind}        {si_tmp} = {mk_tmp}.select(SIMD[DType.int64, 4](Int64({ivar})) + {st_tmp}, {si_tmp})")
            lines.append(f"{b_ind}    {ivar} += 4")
            ln_v = self._next_tmp("_iln")
            dv_v = self._next_tmp("_idv")
            cmp_sym = "<" if is_min else ">"
            lines.append(f"{b_ind}var {ch_tmp}: Bool = False")
            lines.append(f"{b_ind}for {ln_v} in range(4):")
            lines.append(f"{b_ind}    var {dv_v}: Int = Int({sv_tmp}[{ln_v}])")
            if has_idx:
                iv_v = self._next_tmp("_iiv")
                lines.append(f"{b_ind}    var {iv_v}: Int = Int({si_tmp}[{ln_v}])")
                lines.append(f"{b_ind}    if ({dv_v} {cmp_sym} {bv}) or (({dv_v} == {bv}) and ({iv_v} >= 0) and (({bi} < 0) or ({iv_v} < {bi}))):")
                lines.append(f"{b_ind}        {bv} = {dv_v}")
                lines.append(f"{b_ind}        {bi} = {iv_v}")
                lines.append(f"{b_ind}        {ch_tmp} = True")
                if self.origin_plan is not None and bi in self.origin_plan.tags:
                    lines.append(f"{b_ind}if {ch_tmp}:")
                    lines.append(f"{b_ind}    {self.origin_plan.tags[bi]} = -1")
                    lines.append(f"{b_ind}    {self.origin_plan.slots[bi]} = -1")
            else:
                lines.append(f"{b_ind}    if ({dv_v} {cmp_sym} {bv}):")
                lines.append(f"{b_ind}        {bv} = {dv_v}")
                lines.append(f"{b_ind}        {ch_tmp} = True")
                if self.origin_plan is not None and bv in self.origin_plan.tags:
                    lines.append(f"{b_ind}if {ch_tmp}:")
                    lines.append(f"{b_ind}    {self.origin_plan.tags[bv]} = -1")
                    lines.append(f"{b_ind}    {self.origin_plan.slots[bv]} = -1")
                if self.ptr_np_tracking and bv in self.ptr_np_vars and buf_np_exprs:
                    lines.append(f"{b_ind}if {ch_tmp}:")
                    lines.append(f"{b_ind}    {self.ptr_np_prefix}{bv} = {self.ptr_np_prefix}{bv} or ({' or '.join(buf_np_exprs)})")
        else:
            sums = plan.get("sums") or [(plan["acc_var"], plan["op"], plan["term_expr"])]
            _hit_info = plan.get("sum_np_hit")
            sv_names: List[str] = []
            for idx_s, _ in enumerate(sums):
                _svn = self._next_tmp(f"_is_sv{idx_s}")
                lines.append(f"{b_ind}var {_svn} = SIMD[DType.int64, 4](0)")
                sv_names.append(_svn)
            _emit_prelude(b_ind + "    ")
            w_ind = b_ind + "    "
            tvs: List[Tuple[str, str, str, str, str, str]] = []
            for _svn, (_acc, _op_s, _term_e) in zip(sv_names, sums):
                _tv = self._next_tmp("_is_term")
                _nx = self._next_tmp("_is_nx")
                _ov = self._next_tmp("_is_ov")
                lines.append(f"{w_ind}var {_tv} = {_is_vec(_term_e)}")
                lines.append(f"{w_ind}var {_nx} = {_svn} + {_tv}")
                lines.append(f"{w_ind}var {_ov} = (({_svn} ^ {_nx}) & ({_tv} ^ {_nx})).lt(0)")
                tvs.append((_acc, "_checked_add" if _op_s == "+" else "_checked_sub", _svn, _tv, _nx, _ov))
            _ov_any = " | ".join(_ov for _, _, _, _, _, _ov in tvs)
            lines.append(f"{w_ind}if any({_ov_any}):")
            lines.append(f"{w_ind}    break")
            if _hit_info is not None:
                _hv, _hc_ast, _hnp = _hit_info
                if _hc_ast is None:
                    lines.append(f"{w_ind}{_hv} = {_hv} or ({_hnp})")
                else:
                    lines.append(f"{w_ind}if any({_is_mask(_hc_ast)}):")
                    lines.append(f"{w_ind}    {_hv} = {_hv} or ({_hnp})")
            for _, _, _svn, _, _nx, _ in tvs:
                lines.append(f"{w_ind}{_svn} = {_nx}")
            lines.append(f"{w_ind}{ivar} += 4")
            _mk = self._next_tmp("_ik")
            for _acc, _helper, _svn, _, _, _ in tvs:
                lines.append(f"{b_ind}for {_mk} in range(4):")
                lines.append(f"{b_ind}    {_acc} = {_helper}({_acc}, Int({_svn}[{_mk}]))")
            for _acc, _, _ in sums:
                if self.origin_plan is not None and _acc in self.origin_plan.tags:
                    lines.append(f"{b_ind}{self.origin_plan.tags[_acc]} = -1")
                    lines.append(f"{b_ind}{self.origin_plan.slots[_acc]} = -1")
            if self.ptr_np_tracking and any(_acc in self.ptr_np_vars for _acc, _, _ in sums):
                _np_env: Dict[str, bool] = {_ev: True for _ev, _ in iter_pairs}
                def _expr_has_np(ex: ast.expr) -> bool:
                    if isinstance(ex, ast.Constant):
                        return False
                    if isinstance(ex, ast.Name):
                        return _np_env.get(ex.id, False)
                    if isinstance(ex, ast.Subscript):
                        return True
                    if isinstance(ex, ast.IfExp):
                        return _expr_has_np(ex.test) or _expr_has_np(ex.body) or _expr_has_np(ex.orelse)
                    return any(_expr_has_np(ch) for ch in ast.iter_child_nodes(ex) if isinstance(ch, ast.expr))
                for _pst in node.body[:-_tail_n]:
                    if isinstance(_pst, (ast.AnnAssign, ast.Assign)) and _pst.value is not None:
                        _tn = _pst.target.id if isinstance(_pst, ast.AnnAssign) else _pst.targets[0].id  # type: ignore[attr-defined]
                        _np_env[_tn] = _expr_has_np(_pst.value)
                for _acc, _, _term_e in sums:
                    if _acc in self.ptr_np_vars and _expr_has_np(_term_e) and buf_np_exprs:
                        lines.append(f"{b_ind}{self.ptr_np_prefix}{_acc} = {self.ptr_np_prefix}{_acc} or ({' or '.join(buf_np_exprs)})")

        def _emit_scalar_int_body(in_while: bool) -> None:
            snap_b = self._snapshot_bounds()
            prev_it = self.var_types.get(ivar)
            prev_el_vts = {ev: self.var_types.get(ev) for ev, _ in iter_pairs}
            self.var_types[ivar] = "Int"
            self.scopes.append({ivar})
            if not plan["buf_offsets"] or len(plan["buf_offsets"]) > 0:
                _min_neg = min([0] + [mo for mo, _ in plan["buf_offsets"].values()])
                self.var_min_val[ivar] = max(self.var_min_val.get(ivar, 0), -_min_neg)
                for _bn, (_mo, _mx) in plan["buf_offsets"].items():
                    self.bound_facts.setdefault(ivar, []).append((_bn, _mo, _mx))
            for _ev, _ia in iter_pairs:
                _b_ind = self.indent()
                _sc_off = f"({ivar}) * {self.active_ptr_strides[_ia]}" if _ia in self.active_ptr_strides else ivar
                if any(_ev in sc for sc in self.scopes):
                    lines.append(f"{_b_ind}{_ev} = {_ia}[unsafe_offset={_sc_off}]")
                else:
                    self.scopes[-1].add(_ev)
                    lines.append(f"{_b_ind}var {_ev}: Int = {_ia}[unsafe_offset={_sc_off}]")
                self.var_types[_ev] = "Int"
                if self.ptr_np_tracking and _ev in self.ptr_np_vars:
                    lines.append(f"{_b_ind}{self.ptr_np_prefix}{_ev} = _np_{_ia}")
            if plan.get("is_builtin_sum"):
                _acc0 = plan["acc_var"]
                _hit_info = plan.get("sum_np_hit")
                _term_node = plan["term_expr"]
                _sc_ind = self.indent()
                if _hit_info is not None and isinstance(_term_node, ast.IfExp) and _hit_info[1] is not None:
                    _hv, _hc_ast, _hnp = _hit_info
                    _hc_pre, _hc_expr = self._capture_pre_stmt(lambda: self._emit_cond_expr(_hc_ast))
                    lines.extend(_hc_pre)
                    lines.append(f"{_sc_ind}if {_hc_expr}:")
                    self.indent_level += 1
                    _in_ind = self.indent()
                    lines.append(f"{_in_ind}{_hv} = {_hv} or ({_hnp})")
                    _tp_pre, _tc_s = self._capture_pre_stmt(lambda: self.visit_expr(_term_node.body))
                    lines.extend(_tp_pre)
                    lines.append(f"{_in_ind}{_acc0} = _checked_add({_acc0}, {_tc_s})")
                    self.indent_level -= 1
                else:
                    if _hit_info is not None and _hit_info[1] is None:
                        lines.append(f"{_sc_ind}{_hit_info[0]} = {_hit_info[0]} or ({_hit_info[2]})")
                    _tp_pre, _tc_s = self._capture_pre_stmt(lambda: self.visit_expr(_term_node))
                    lines.extend(_tp_pre)
                    lines.append(f"{_sc_ind}{_acc0} = _checked_add({_acc0}, {_tc_s})")
            else:
                for s in node.body:
                    lines.append(self.visit_stmt(s))
            if in_while:
                lines.append(f"{b_ind}    {ivar} += 1")
            for _ev, prev_el_vt in prev_el_vts.items():
                if prev_el_vt is not None:
                    self.var_types[_ev] = prev_el_vt
                else:
                    self.var_types.pop(_ev, None)
            if prev_it is not None:
                self.var_types[ivar] = prev_it
            else:
                self.var_types.pop(ivar, None)
            self.scopes.pop()
            self._restore_bounds(snap_b)

        lines.append(f"{b_ind}while {ivar} < {e_tmp}:")
        self.indent_level += 2
        _emit_scalar_int_body(True)
        self.indent_level -= 2

        lines.append(f"{ind}else:")
        self.indent_level += 1
        lines.append(f"{ind}    for {ivar} in range({s_tmp}, {e_tmp}):")
        self.indent_level += 1
        _emit_scalar_int_body(False)
        self.indent_level -= 2
        if zip_strict and len(iter_pairs) > 1:
            _base_len = self.active_ptr_lens[iter_pairs[0][1]]
            _mism = " or ".join(
                f"({self.active_ptr_lens[_ia]} != {_base_len})" for _, _ia in iter_pairs[1:]
            )
            lines.append(f"{ind}if {_mism}:")
            lines.append(f'{ind}    raise Error("HOTLOOP_VALUE_ERROR: zip() argument length mismatch")')
        self._last_simd_emitted = True
        return "\n".join(lines)

    def _visit_stmt(self, node: ast.stmt) -> str:
        if isinstance(node, ast.Return):
            if node.value is None:
                if self.dp_ptr_pool is not None:
                    return f"{self.indent()}_ = {self.dp_ptr_pool}\n{self.indent()}return"
                return f"{self.indent()}return"
            if self.slice_list_ret_var is not None:
                if isinstance(node.value, ast.List) and len(node.value.elts) == 0:
                    return f"{self.indent()}return _capi_empty_list_ptr()"
                if isinstance(node.value, ast.Name) and node.value.id == self.slice_list_ret_var:
                    return self._emit_slice_list_return(node.value.id)
            if isinstance(node.value, ast.List) and len(node.value.elts) == 0:
                if self.dp_ptr_pool is not None:
                    return f"{self.indent()}_ = {self.dp_ptr_pool}\n{self.indent()}return {self.ret_mojo_type}()"
                return f"{self.indent()}return {self.ret_mojo_type}()"
            _old_want = self._want_direct_pystr
            if self.direct_pystr_ret and self._no_pre_stmt_depth == 0:
                self._want_direct_pystr = self._is_direct_bytebuf_expr(node.value)
            try:
                val = self.visit_expr(node.value)
            finally:
                self._want_direct_pystr = _old_want
            if val in self._direct_pystr_tmps:
                if self.direct_pystr_ret and self.dp_ptr_pool is not None:
                    rv = self._next_tmp("_dp_rv")
                    ind = self.indent()
                    return f"{ind}var {rv} = {val}\n{ind}_ = {self.dp_ptr_pool}\n{ind}return {rv}"
                return f"{self.indent()}return {val}"
            if self.direct_pystr_ret:
                pval = self._format_direct_pystr_expr(node.value, val)
                if self.dp_ptr_pool is not None:
                    rv = self._next_tmp("_dp_rv")
                    ind = self.indent()
                    return f"{ind}var {rv} = {pval}\n{ind}_ = {self.dp_ptr_pool}\n{ind}return {rv}"
                return f"{self.indent()}return {pval}"
            if self._parse_set_mojo_k(self._infer_expr_mojo_type(node.value)) is not None:
                raise ASTTranspileError("Local sets cannot escape via return")
            if self.ret_mojo_type.startswith("Tuple[") and self.ret_mojo_type.endswith("]") and isinstance(node.value, ast.Tuple):
                _rt_parts = [p.strip() for p in self.ret_mojo_type[6:-1].split(",")]
                if len(_rt_parts) == len(node.value.elts):
                    _r_tmp = self._next_tmp("_rt")
                    _ind = self.indent()
                    _coerced_elts = []
                    for _ri, (_re, _rmt) in enumerate(zip(node.value.elts, _rt_parts)):
                        _ret_et = self._infer_expr_mojo_type(_re)
                        _rc_e = self._coerce_typed_val(f"{_r_tmp}[{_ri}]", _ret_et if _ret_et in ("Int", "Float64", "Bool", "String") else _rmt, _rmt)
                        if _rmt == "String":
                            _rc_e = f"{_rc_e}.copy()"
                        _coerced_elts.append(_rc_e)
                    return f"{_ind}var {_r_tmp} = {val}\n{_ind}return ({', '.join(_coerced_elts)})"
            if val in self._owned_tmps:
                return f"{self.indent()}return {val}^"
            if self.ret_mojo_type == "String" and isinstance(node.value, ast.Name) and self.var_types.get(node.value.id) == "_ByteBuf":
                return f"{self.indent()}return {val}.to_string()"
            if self.ret_mojo_type == "String" and isinstance(node.value, ast.Name) and self.var_types.get(node.value.id) in ("_PyStr", "_StrView"):
                return f"{self.indent()}return {val}.to_string()"
            if (self.ret_elem_type is not None or self.ret_mojo_type == "String") and isinstance(node.value, ast.Name):
                if node.value.id in self.borrowed_names:
                    return f"{self.indent()}return {val}.copy()"
                return f"{self.indent()}return {val}^"
            if self.dp_ptr_pool is not None:
                rv = self._next_tmp("_dp_rv")
                ind = self.indent()
                return f"{ind}var {rv} = {val}\n{ind}_ = {self.dp_ptr_pool}\n{ind}return {rv}"
            return f"{self.indent()}return {val}"

        elif isinstance(node, ast.AnnAssign):
            if not isinstance(node.target, ast.Name):
                raise ASTTranspileError("Annotated assignment target must be a simple variable name")
            var_name = node.target.id
            local_dict = parse_local_dict_type(node.annotation)
            if local_dict is not None:
                mojo_type, d_km, d_vm = local_dict
                self.var_types[var_name] = mojo_type
                is_declared = any(var_name in s for s in self.scopes)
                ind = self.indent()
                if not is_declared:
                    self.scopes[-1].add(var_name)
                    decl_pfx = f"{ind}var {var_name}: {mojo_type} = "
                else:
                    decl_pfx = f"{ind}{var_name} = "
                if node.value is None:
                    if not is_declared:
                        return f"{ind}var {var_name}: {mojo_type}"
                    return f"{ind}{var_name} = {mojo_type}()"
                if isinstance(node.value, ast.Dict):
                    lines_d = [f"{decl_pfx}{mojo_type}()"]
                    for k_n, v_n in zip(node.value.keys, node.value.values):
                        if k_n is None:
                            raise ASTTranspileError("Dict unpacking ** is not supported in native AST compilation")
                        kc = self._coerce_dict_key(k_n, d_km)
                        vt = self._infer_expr_mojo_type(v_n)
                        vc = self.visit_expr(v_n)
                        v_bind = self._coerce_typed_val(vc, vt, d_vm)
                        if vc in self._owned_tmps and v_bind == vc:
                            v_bind = f"{v_bind}^"
                        elif d_vm == "String" and isinstance(v_n, ast.Name) and vt == "String":
                            v_bind = f"{v_bind}.copy()"
                        lines_d.append(f"{ind}{var_name}[{kc}] = {v_bind}")
                    return "\n".join(lines_d)
                expr_code = self.visit_expr(node.value)
                mv = "^" if expr_code in self._owned_tmps else ".copy()"
                return f"{decl_pfx}{expr_code}{mv}"
            local_set = parse_local_set_type(node.annotation)
            if local_set is not None:
                set_vt, _, decl_set_t = local_set
                self.var_types[var_name] = set_vt
                is_declared = any(var_name in s for s in self.scopes)
                ind = self.indent()
                if not is_declared:
                    self.scopes[-1].add(var_name)
                    decl_pfx = f"{ind}var {var_name}: {decl_set_t} = "
                else:
                    decl_pfx = f"{ind}{var_name} = "
                if node.value is None:
                    if not is_declared:
                        return f"{ind}var {var_name}: {decl_set_t}"
                    return f"{ind}{var_name} = {decl_set_t}()"
                if (
                    isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "set"
                    and not node.value.args
                    and not node.value.keywords
                ):
                    return f"{decl_pfx}{decl_set_t}()"
                val_t = self._infer_expr_mojo_type(node.value)
                if val_t != set_vt:
                    raise ASTTranspileError(f"Set assignment type mismatch: expected {set_vt}, got {val_t}")
                expr_code = self.visit_expr(node.value)
                mv = "^" if expr_code in self._owned_tmps else ".copy()"
                return f"{decl_pfx}{expr_code}{mv}"
            local_tuple = parse_local_tuple_type(node.annotation)
            if local_tuple is not None:
                py_type, mojo_type, elem_type = local_tuple
            else:
                py_type, mojo_type, elem_type = parse_type_annotation(node.annotation)
            if var_name in self.strview_split_lists and node.value is not None:
                split_call_c = self._emit_split_into_expr(var_name, node.value)
                if split_call_c is not None:
                    self._invalidate_bounds({var_name})
                    ind = self.indent()
                    if not any(var_name in s for s in self.scopes):
                        self.scopes[-1].add(var_name)
                        self.var_types[var_name] = "List[_StrView]"
                        return f"{ind}var {var_name}: List[_StrView] = List[_StrView](capacity=16)\n{ind}{split_call_c}"
                    return f"{ind}{split_call_c}"
            if (
                not any(var_name in s for s in self.scopes)
                and var_name in self.case_strview_vars
                and mojo_type == "String"
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and node.value.func.attr in ("upper", "lower")
            ):
                _csv_chain = self._emit_strview_chain(node.value.func.value)
                if _csv_chain is not None:
                    self.var_types[var_name] = "_CaseStrView"
                    self.scopes[-1].add(var_name)
                    ind = self.indent()
                    return f"{ind}var {var_name}: _StrView = {_csv_chain}\n{ind}_utf8_assert_ascii_view({var_name})"
            if (
                not any(var_name in s for s in self.scopes)
                and var_name in self.safe_local_strview_vars
                and mojo_type == "String"
                and node.value is not None
            ):
                _sv_chain = self._emit_strview_chain(node.value)
                if _sv_chain is not None:
                    self.var_types[var_name] = "_StrView"
                    self.scopes[-1].add(var_name)
                    return f"{self.indent()}var {var_name}: _StrView = {_sv_chain}"
            self.var_types[var_name] = mojo_type

            if node.value is None:
                self.scopes[-1].add(var_name)
                return f"{self.indent()}var {var_name}: {mojo_type}"

            if var_name in self.static_tuple_lists:
                return self._emit_static_tuple_decl(var_name, any(var_name in s for s in self.scopes))
            if var_name in self.fixed_stack_lists:
                return self._emit_fixed_stack_list_decl(var_name, any(var_name in s for s in self.scopes))

            # Handle boolean OR-assign CSE (`boundary_after: bool = (cond0 or expr_with_repeated_sub)`)
            is_declared = any(var_name in s for s in self.scopes)
            if (
                not is_declared
                and mojo_type == "Bool"
                and isinstance(node.value, ast.BoolOp)
                and isinstance(node.value.op, ast.Or)
                and len(node.value.values) == 2
            ):
                pystr_vars = {k for k, vt in self.var_types.items() if vt in ("_PyStr", "_ByteSpan")}
                rep = _opt_analysis.find_repeated_pystr_ord(node.value.values[1], pystr_vars)
                if rep is not None:
                    r_seq, r_idx, r_dump = rep
                    self.scopes[-1].add(var_name)
                    c0_code = self._emit_cond_expr(node.value.values[0])
                    snap = self._snapshot_bounds()
                    # If first disjunct is `v + K == len_var`, false branch adds `v + K != len_var` widening `<= len` -> `< len`
                    d0 = node.value.values[0]
                    if isinstance(d0, ast.Compare) and len(d0.ops) == 1 and isinstance(d0.ops[0], ast.Eq):
                        dec0 = _opt_analysis.decompose_affine_index(d0.left)
                        if dec0 is not None and dec0[0] is not None:
                            bv0, c0_off = dec0
                            r0 = d0.comparators[0]
                            c0_rhs = _opt_analysis._is_exact_int_const(r0)
                            if c0_off == 0 and c0_rhs == 0:
                                self.var_min_val[bv0] = max(self.var_min_val.get(bv0, 0), 1)
                            elif isinstance(r0, ast.Name) and r0.id in self.seq_len_vars and r_seq in self.seq_len_vars[r0.id]:
                                self.bound_facts.setdefault(bv0, []).append((r_seq, 0, c0_off))
                    cse_var = self._next_tmp("_cse_ord")
                    r_safety = self._check_subscript_safety(r_seq, r_idx)
                    r_idx_code = self._emit_index_for_safety(r_idx, r_safety)
                    ord_fn = "get_ord_unchecked" if r_safety == "inbounds" else "get_ord"
                    rhs_rep = self._replace_cse_sub(node.value.values[1], r_seq, r_dump, cse_var)
                    self.cse_ord_map[cse_var] = cse_var
                    try:
                        c1_code = self._emit_cond_expr(rhs_rep)
                    finally:
                        self.cse_ord_map.pop(cse_var, None)
                        self._restore_bounds(snap)
                    ind = self.indent()
                    return (
                        f"{ind}var {var_name}: Bool = True\n"
                        f"{ind}if not ({c0_code}):\n"
                        f"{ind}    var {cse_var}: Int = {r_seq}.{ord_fn}({r_idx_code})\n"
                        f"{ind}    {var_name} = {c1_code}"
                    )

            if self.slice_list_ret_var is not None and var_name == self.slice_list_ret_var:
                return self._emit_slice_list_init(var_name, is_declared)
            elif var_name in self.stack_reused_lists and isinstance(node.value, ast.List) and len(node.value.elts) == 0:
                self.var_types[var_name] = mojo_type
                ind = self.indent()
                return (
                    f"{ind}_rl_cnt_{var_name} = 0\n"
                    f"{ind}if len(_rl_hp_{var_name}) > 0:\n"
                    f"{ind}    _rl_hp_{var_name}.clear()"
                )
            elif var_name in self.reused_list_vars and isinstance(node.value, ast.List) and len(node.value.elts) == 0:
                self.var_types[var_name] = mojo_type
                return f"{self.indent()}{var_name}.clear()"
            elif var_name in self.byte_ord_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name) and not isinstance(node.value.slice, ast.Slice):
                src_name = node.value.value.id
                safety = self._check_subscript_safety(src_name, node.value.slice)
                idx_code = self._emit_index_for_safety(node.value.slice, safety)
                mojo_type = "Int"
                self.var_types[var_name] = "_ByteOrd"
                if safety == "inbounds":
                    expr_code = f"Int({src_name}._ptr[unsafe_offset={src_name}._start + {idx_code}])"
                else:
                    expr_code = f"{src_name}.get_ord({idx_code})"
            elif var_name in self.byte_span_vars:
                mojo_type = "_ByteSpan"
                self.var_types[var_name] = "_ByteSpan"
                expr_code = self.visit_expr(node.value)
            elif var_name in self.unicode_ord_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name):
                src_name = node.value.value.id
                safety = self._check_subscript_safety(src_name, node.value.slice)
                idx_code = self._emit_index_for_safety(node.value.slice, safety)
                mojo_type = "Int"
                self.var_types[var_name] = "_UnicodeOrd"
                expr_code = self._unicode_read(src_name, safety, idx_code)
            elif var_name in self.pystr_local_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name):
                src_name = node.value.value.id
                safety = self._check_subscript_safety(src_name, node.value.slice)
                idx_code = self._emit_index_for_safety(node.value.slice, safety)
                mojo_type = "_PyStr"
                self.var_types[var_name] = "_PyStr"
                hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                if self.var_types.get(src_name) == "_PyListStrView":
                    c_idx = idx_code if safety == "inbounds" else f"{hlp}({idx_code}, len({src_name}))"
                    expr_code = f"{src_name}.get_pystr({c_idx})"
                else:
                    elem_ref = f"{src_name}[{idx_code}]" if safety == "inbounds" else f"{src_name}[{hlp}({idx_code}, len({src_name}))]"
                    if not is_declared and var_name in self.pystr_unmutated_locals:
                        self.scopes[-1].add(var_name)
                        return f"{self.indent()}ref {var_name} = {elem_ref}"
                    expr_code = f"{elem_ref}.copy()"
            elif var_name in self.codepoint_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name):
                src_name = node.value.value.id
                safety = self._check_subscript_safety(src_name, node.value.slice)
                idx_code = self._emit_index_for_safety(node.value.slice, safety)
                if src_name in self.dp_ascii_ptrs:
                    aptr = self.dp_ascii_ptrs[src_name]
                    mojo_type = "Int"
                    self.var_types[var_name] = "_UnicodeOrd"
                    if safety == "inbounds":
                        expr_code = f"Int({aptr}[unsafe_offset={idx_code}])"
                    else:
                        hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                        expr_code = f"Int({aptr}[unsafe_offset={hlp}({idx_code}, _len({src_name}))])"
                else:
                    mojo_type = "Codepoint"
                    self.var_types[var_name] = "Codepoint"
                    get_fn = "get_cp_unchecked" if safety == "inbounds" else "get_cp"
                    _ps_src = self.dp_sv_pystr_map.get(src_name, src_name)
                    expr_code = f"{_ps_src}.{get_fn}({idx_code})"
            elif isinstance(node.value, ast.List) and len(node.value.elts) == 0:
                if self.dp_plan is not None and var_name in self.dp_plan["list_vars"]:
                    if self.dp_stack_mode:
                        st_sz = self.dp_stack_size
                        self.static_tuple_lens[var_name] = st_sz
                        self.ro_seqs.add(var_name)
                        if self.dp_ptr_base is not None and var_name in self.dp_ptr_slots:
                            slot = self.dp_ptr_slots[var_name]
                            ptr_expr = self.dp_ptr_base if slot == 0 else f"{self.dp_ptr_base}.unsafe_offset({slot * st_sz})"
                            self.var_types[var_name] = f"Pointer[Int, MutAnyOrigin]"
                            if not is_declared:
                                self.scopes[-1].add(var_name)
                                return f"{self.indent()}var {var_name} = {ptr_expr}"
                            zi = self._next_tmp("_zi")
                            ind = self.indent()
                            return (
                                f"{ind}{var_name} = {ptr_expr}\n"
                                f"{ind}for {zi} in range({st_sz}):\n"
                                f"{ind}    {var_name}[unsafe_offset={zi}] = 0"
                            )
                        self.var_types[var_name] = f"StaticTuple[Int, {st_sz}]"
                        if not is_declared:
                            self.scopes[-1].add(var_name)
                            return f"{self.indent()}var {var_name} = StaticTuple[Int, {st_sz}](fill=0)"
                        return f"{self.indent()}{var_name} = StaticTuple[Int, {st_sz}](fill=0)"
                    else:
                        expr_code = f"{mojo_type}(capacity=max(0, {self.dp_bound_code}))"
                else:
                    expr_code = f"{mojo_type}()"
            elif mojo_type == "String" and isinstance(node.value, ast.Constant) and node.value.value == "" and self.byte_builder_var == var_name:
                _plen = (f"_py_len_{self.primary_str_arg}" if self.primary_str_arg in self.unicode_ptr_vars else f"_len({self.primary_str_arg})") if self.primary_str_arg else None
                init_cap = f"max(64, {_plen} + ({_plen} >> 2))" if _plen else "64"
                self.var_types[var_name] = "_ByteBuf"
                self.scopes[-1].add(var_name)
                return f"{self.indent()}var {var_name}: _ByteBuf = _ByteBuf({init_cap})"
            elif mojo_type == "String" and isinstance(node.value, ast.Constant) and node.value.value == "":
                _plen = (f"_py_len_{self.primary_str_arg}" if self.primary_str_arg in self.unicode_ptr_vars else f"_len({self.primary_str_arg})") if self.primary_str_arg else None
                reserve_call = f"\n{self.indent()}{var_name}.reserve_bytes({_plen})" if _plen else ""
                expr_code = f"String(){reserve_call}"
            elif mojo_type == "String" and isinstance(node.value, ast.Name) and self.var_types.get(node.value.id) == "_PyStr":
                expr_code = f"{node.value.id}.to_string()"
            else:
                expr_code = self.visit_expr(node.value)
                if expr_code in self._owned_tmps:
                    expr_code = f"{expr_code}^"

            if is_declared:
                self._invalidate_bounds({var_name})
                self._propagate_assign_bounds(var_name, node.value)
                return f"{self.indent()}{var_name} = {expr_code}"
            else:
                self.scopes[-1].add(var_name)
                self._propagate_assign_bounds(var_name, node.value)
                return f"{self.indent()}var {var_name}: {mojo_type} = {expr_code}"

        elif isinstance(node, ast.Assign):
            if len(node.targets) > 1:
                if not all(isinstance(t, (ast.Name, ast.Subscript)) for t in node.targets):
                    raise ASTTranspileError("Unsupported chained assignment target")
                ind = self.indent()
                rhs_mt = self._infer_expr_mojo_type(node.value)
                if (
                    (rhs_mt and (rhs_mt.startswith("List[") or rhs_mt.startswith("Dict[") or rhs_mt.startswith("Set[") or rhs_mt == "_PyListStrView"))
                    or isinstance(node.value, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp))
                    or (isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id in ("list", "dict", "set"))
                ):
                    raise ASTTranspileError("Mutable local container aliasing requires Python execution")
                expr_code = self.visit_expr(node.value)
                if expr_code in self._owned_tmps:
                    expr_code = f"{expr_code}^"
                tmp_ch = self._next_tmp("_ch")
                out_ch = [f"{ind}var {tmp_ch} = {expr_code}"]
                tgt_names = {t.id for t in node.targets if isinstance(t, ast.Name)}
                self._invalidate_bounds(tgt_names)
                for t in node.targets:
                    is_own = rhs_mt is not None and (rhs_mt == "String" or rhs_mt.startswith("List["))
                    val_use = f"{tmp_ch}.to_string()" if rhs_mt == "_PyStr" else (f"{tmp_ch}.copy()" if is_own else tmp_ch)
                    if isinstance(t, ast.Subscript):
                        out_ch.append(f"{ind}{self.visit_expr(t)} = {val_use}")
                    else:
                        tname = t.id  # type: ignore[union-attr]
                        tgt_mt = "String" if rhs_mt == "_PyStr" else rhs_mt
                        if any(tname in s for s in self.scopes):
                            out_ch.append(f"{ind}{tname} = {val_use}")
                        else:
                            self.scopes[-1].add(tname)
                            if tgt_mt:
                                self.var_types[tname] = tgt_mt
                            annot = f": {tgt_mt}" if tgt_mt else ""
                            out_ch.append(f"{ind}var {tname}{annot} = {val_use}")
                return "\n".join(out_ch)
            target = node.targets[0]
            if isinstance(target, (ast.Tuple, ast.List)):
                def _collect_nested_pairs(lhs_n: ast.expr, rhs_n: ast.expr) -> Optional[List[Tuple[ast.expr, ast.expr]]]:
                    if isinstance(lhs_n, (ast.Name, ast.Subscript)):
                        return [(lhs_n, rhs_n)]
                    if isinstance(lhs_n, (ast.Tuple, ast.List)) and isinstance(rhs_n, (ast.Tuple, ast.List)) and len(lhs_n.elts) == len(rhs_n.elts):
                        out_p: List[Tuple[ast.expr, ast.expr]] = []
                        for le, re_ in zip(lhs_n.elts, rhs_n.elts):
                            sub_p = _collect_nested_pairs(le, re_)
                            if sub_p is None:
                                return None
                            out_p.extend(sub_p)
                        return out_p
                    return None
                ind = self.indent()
                flat_pairs = _collect_nested_pairs(target, node.value) if isinstance(node.value, (ast.Tuple, ast.List)) else None
                if flat_pairs is not None:
                    staged = []
                    lines_u: List[str] = []
                    for idx_p, (t_elt, v_elt) in enumerate(flat_pairs):
                        rhs_mt = self._infer_expr_mojo_type(v_elt)
                        rhs_code = self.visit_expr(v_elt)
                        tmp_u = self._next_tmp(f"_tu_{idx_p}")
                        if rhs_code in self._owned_tmps:
                            rhs_bind = f"{rhs_code}^"
                        elif isinstance(v_elt, ast.Name) and (rhs_mt in ("String", "_PyStr") or (rhs_mt is not None and rhs_mt.startswith("List["))):
                            rhs_bind = f"{rhs_code}.to_string()" if rhs_mt == "_PyStr" else f"{rhs_code}.copy()"
                        else:
                            rhs_bind = rhs_code
                        tgt_mt = "String" if rhs_mt == "_PyStr" else rhs_mt
                        lines_u.append(f"{ind}var {tmp_u} = {rhs_bind}")
                        staged.append((t_elt, tmp_u, tgt_mt))
                    self._invalidate_bounds({t.id for t, _, _ in staged if isinstance(t, ast.Name)})
                    for t_elt, tmp_u, tgt_mt in staged:
                        move_sfx = "^" if (tgt_mt == "String" or (tgt_mt is not None and tgt_mt.startswith("List["))) else ""
                        if isinstance(t_elt, ast.Subscript):
                            t_sub_code = self.visit_expr(t_elt)
                            lines_u.append(f"{ind}{t_sub_code} = {tmp_u}{move_sfx}")
                        else:
                            tname = t_elt.id  # type: ignore[union-attr]
                            if any(tname in s for s in self.scopes):
                                lines_u.append(f"{ind}{tname} = {tmp_u}{move_sfx}")
                            else:
                                self.scopes[-1].add(tname)
                                if tgt_mt:
                                    self.var_types[tname] = tgt_mt
                                annot = f": {tgt_mt}" if tgt_mt else ""
                                lines_u.append(f"{ind}var {tname}{annot} = {tmp_u}{move_sfx}")
                    return "\n".join(lines_u)
                if any(not isinstance(t, (ast.Name, ast.Subscript)) for t in target.elts):
                    raise ASTTranspileError("Unsupported unpacked assignment target")
                def _bind_seq_unpack(elts_src: List[Tuple[str, str, bool]], initial_lines: List[str]) -> str:
                    lines_u = list(initial_lines)
                    self._invalidate_bounds({t.id for t in target.elts if isinstance(t, ast.Name)})
                    for t_elt, (elem_expr, elt_mt, needs_copy) in zip(target.elts, elts_src):
                        final_e = f"{elem_expr}.copy()" if needs_copy else elem_expr
                        if isinstance(t_elt, ast.Subscript):
                            lines_u.append(f"{ind}{self.visit_expr(t_elt)} = {final_e}")
                        else:
                            tname = t_elt.id  # type: ignore[union-attr]
                            if any(tname in s for s in self.scopes):
                                lines_u.append(f"{ind}{tname} = {final_e}")
                            else:
                                self.scopes[-1].add(tname)
                                self.var_types[tname] = elt_mt
                                lines_u.append(f"{ind}var {tname}: {elt_mt} = {final_e}")
                    return "\n".join(lines_u)

                rhs_mt = self._infer_expr_mojo_type(node.value)
                if rhs_mt and rhs_mt.startswith("Tuple[") and rhs_mt.endswith("]"):
                    inner_ts = [s.strip() for s in rhs_mt[6:-1].split(",")]
                    if len(inner_ts) == len(target.elts):
                        sv_tp_rhs: Optional[str] = None
                        if (
                            len(target.elts) == 3
                            and all(isinstance(t, ast.Name) for t in target.elts)
                            and isinstance(node.value, ast.Call)
                            and isinstance(node.value.func, ast.Attribute)
                            and node.value.func.attr in ("partition", "rpartition")
                            and not node.value.keywords
                            and len(node.value.args) == 1
                        ):
                            _sv_base = self._emit_strview_chain(node.value.func.value)
                            _tnames = [t.id for t in target.elts]  # type: ignore[union-attr]
                            if _sv_base is not None and all((tn in self.safe_local_strview_vars) or (tn == "_" and tn not in self.var_types) for tn in _tnames):
                                if any(tn in self.safe_local_strview_vars for tn in _tnames):
                                    _sep_sl = self._emit_utf8_slice_expr(node.value.args[0])
                                    _hlp_pv = "_utf8_partition_view" if node.value.func.attr == "partition" else "_utf8_rpartition_view"
                                    sv_tp_rhs = f"{_hlp_pv}({_sv_base}, {_sep_sl})"
                                    inner_ts = ["_StrView", "_StrView", "_StrView"]
                        tmp_tp = self._next_tmp("_tp")
                        rhs_code = sv_tp_rhs if sv_tp_rhs is not None else self.visit_expr(node.value)
                        elts_src = [
                            (f"{tmp_tp}[{idx_p}]", elt_mt, elt_mt == "String" or elt_mt.startswith("List["))
                            for idx_p, elt_mt in enumerate(inner_ts)
                        ]
                        return _bind_seq_unpack(elts_src, [f"{ind}var {tmp_tp} = {rhs_code}"])
                rhs_u_name = self._resolve_var_name(node.value.id) if isinstance(node.value, ast.Name) else None
                if (
                    (rhs_mt == "_PyListStrView" or (rhs_mt and rhs_mt.startswith("List[") and rhs_mt.endswith("]")))
                    and not (rhs_u_name and (rhs_u_name in self.active_ptr_lens or rhs_u_name in self.stack_reused_lists or rhs_u_name in self.unicode_ptr_vars))
                ):
                    n_elts = len(target.elts)
                    setup_u: List[str] = []
                    if isinstance(node.value, ast.Name):
                        seq_u_ref = self._resolve_var_name(node.value.id)
                    else:
                        seq_u_ref = self._next_tmp("_tl")
                        rhs_u_code = self.visit_expr(node.value)
                        bind_u = f"{rhs_u_code}^" if rhs_u_code in self._owned_tmps else rhs_u_code
                        setup_u.append(f"{ind}var {seq_u_ref} = {bind_u}")
                    setup_u.append(f"{ind}if len({seq_u_ref}) != {n_elts}:")
                    setup_u.append(f'{ind}    raise Error("HOTLOOP_PYTHON_SEMANTICS: unpack length mismatch")')
                    if rhs_mt == "_PyListStrView":
                        elts_src = [(f"{seq_u_ref}[{i_u}].to_string()", "String", False) for i_u in range(n_elts)]
                    else:
                        raw_et = rhs_mt[5:-1]
                        is_ps = raw_et == "_PyStr"
                        tgt_et = "String" if is_ps else raw_et
                        need_cp = (not is_ps) and (tgt_et == "String" or tgt_et.startswith("List["))
                        elts_src = [
                            (f"{seq_u_ref}[{i_u}].to_string()" if is_ps else f"{seq_u_ref}[{i_u}]", tgt_et, need_cp)
                            for i_u in range(n_elts)
                        ]
                    return _bind_seq_unpack(elts_src, setup_u)
                raise ASTTranspileError("Unsupported tuple unpacking expression")
            if isinstance(target, ast.Subscript):
                if isinstance(target.slice, ast.Slice):
                    raise ASTTranspileError("Slice assignment is not supported")
                arr_t = self._infer_expr_mojo_type(target.value)
                kv = self._parse_dict_mojo_kv(arr_t)
                if kv is not None:
                    if isinstance(target.slice, ast.Slice):
                        raise ASTTranspileError("Slice assignment is not supported on dict")
                    d_km, d_vm = kv
                    if (
                        d_vm == "Int"
                        and isinstance(target.value, ast.Name)
                        and isinstance(node.value, ast.BinOp)
                        and isinstance(node.value.op, (ast.Add, ast.Sub))
                        and self._infer_expr_mojo_type(node.value.right) in ("Int", "Bool")
                    ):
                        lhs_v = node.value.left
                        rhs_t = self._infer_expr_mojo_type(node.value.right)
                        rhs_c = self.visit_expr(node.value.right)
                        rhs_i = f"(1 if {rhs_c} else 0)" if rhs_t == "Bool" else rhs_c
                        delta_c = rhs_i if isinstance(node.value.op, ast.Add) else f"(-({rhs_i}))"
                        # d[k] = d[k] +/- delta (only when key expr is side-effect-free Name/Constant)
                        if (
                            isinstance(target.slice, (ast.Name, ast.Constant))
                            and isinstance(lhs_v, ast.Subscript)
                            and isinstance(lhs_v.value, ast.Name)
                            and lhs_v.value.id == target.value.id
                            and ast.dump(lhs_v.slice) == ast.dump(target.slice)
                        ):
                            arr_expr = self.visit_expr(target.value)
                            kc = self._coerce_dict_key(target.slice, d_km, own=False)
                            self._invalidate_bounds(set())
                            add_fn = "_py_dict_add_req_int_str" if d_km == "String" else ("_py_dict_add_req_int_int" if d_km == "Int" else "_py_dict_add_req_int")
                            return f"{self.indent()}{add_fn}({arr_expr}, {kc}, {delta_c})"
                        # d[k] = d.get(k, init_v) +/- delta
                        if (
                            isinstance(target.slice, (ast.Name, ast.Constant))
                            and isinstance(lhs_v, ast.Call)
                            and isinstance(lhs_v.func, ast.Attribute)
                            and lhs_v.func.attr == "get"
                            and isinstance(lhs_v.func.value, ast.Name)
                            and lhs_v.func.value.id == target.value.id
                            and not lhs_v.keywords
                            and len(lhs_v.args) == 2
                            and ast.dump(lhs_v.args[0]) == ast.dump(target.slice)
                            and self._infer_expr_mojo_type(lhs_v.args[1]) in ("Int", "Bool")
                        ):
                            arr_expr = self.visit_expr(target.value)
                            kc = self._coerce_dict_key(target.slice, d_km, own=False)
                            it_t = self._infer_expr_mojo_type(lhs_v.args[1])
                            it_c = self.visit_expr(lhs_v.args[1])
                            init_i = f"(1 if {it_c} else 0)" if it_t == "Bool" else it_c
                            self._invalidate_bounds(set())
                            return f"{self.indent()}_py_dict_add_default_int({arr_expr}, {kc}, {init_i}, {delta_c})"
                    arr_expr = self.visit_expr(target.value)
                    kc = self._coerce_dict_key(target.slice, d_km)
                    vt = self._infer_expr_mojo_type(node.value)
                    if d_vm == "Int" and vt == "Float64":
                        raise ASTTranspileError("Storing float into dict[K, int] requires Python fallback")
                    val_code = self.visit_expr(node.value)
                    v_bind = self._coerce_typed_val(val_code, vt, d_vm)
                    if val_code in self._owned_tmps and v_bind == val_code:
                        v_bind = f"{v_bind}^"
                    elif d_vm == "String" and isinstance(node.value, ast.Name) and vt == "String":
                        v_bind = f"{v_bind}.copy()"
                    self._invalidate_bounds(set())
                    return f"{self.indent()}{arr_expr}[{kc}] = {v_bind}"
                if isinstance(target.value, ast.Name) and target.value.id in self.fixed_stack_lists:
                    if isinstance(target.slice, ast.Slice):
                        raise ASTTranspileError("List slicing is not supported in native AST compilation")
                    arr_n = target.value.id
                    safety = self._check_subscript_safety(arr_n, target.slice)
                    val_c = self.visit_expr(node.value)
                    vt = self._infer_expr_mojo_type(node.value)
                    et = self.fixed_stack_lists[arr_n][0]
                    v_bind = self._coerce_typed_val(val_c, vt, et)
                    val_tmp = self._next_tmp("_fl_v")
                    idx_c = self._emit_index_for_safety(target.slice, safety)
                    if safety == "inbounds":
                        return (
                            f"{self.indent()}var {val_tmp} = {v_bind}\n"
                            f"{self.indent()}_fl_ptr(_fl_st_{arr_n}, _fl_hp_{arr_n}, _fl_len_{arr_n})[unsafe_offset={idx_c}] = {val_tmp}"
                        )
                    return (
                        f"{self.indent()}var {val_tmp} = {v_bind}\n"
                        f"{self.indent()}_fl_set(_fl_st_{arr_n}, _fl_hp_{arr_n}, _fl_len_{arr_n}, {idx_c}, {val_tmp})"
                    )
                target_code = self.visit_expr(target)
                expr_code = self.visit_expr(node.value)
                if self._is_python_list(target.value):
                    # Python evaluates the RHS before the list/index target.
                    value = self._next_tmp(self._list_rhs_prefix)
                    return (f"{self.indent()}var {value} = {expr_code}\n"
                            f"{self.indent()}{target_code} = {value}")
                return f"{self.indent()}{target_code} = {expr_code}"
            elif isinstance(target, ast.Name):
                var_name = target.id
                is_declared = any(var_name in s for s in self.scopes)
                inferred_annot = ""
                if var_name in self.static_tuple_lists:
                    return self._emit_static_tuple_decl(var_name, is_declared)
                if var_name in self.fixed_stack_lists:
                    return self._emit_fixed_stack_list_decl(var_name, is_declared)
                if (
                    not is_declared
                    and isinstance(node.value, ast.BoolOp)
                    and isinstance(node.value.op, ast.Or)
                    and len(node.value.values) == 2
                ):
                    pystr_vars = {k for k, vt in self.var_types.items() if vt in ("_PyStr", "_ByteSpan")}
                    rep = _opt_analysis.find_repeated_pystr_ord(node.value.values[1], pystr_vars)
                    if rep is not None:
                        r_seq, r_idx, r_dump = rep
                        self.scopes[-1].add(var_name)
                        self.var_types[var_name] = "Bool"
                        c0_code = self._emit_cond_expr(node.value.values[0])
                        snap = self._snapshot_bounds()
                        d0 = node.value.values[0]
                        if isinstance(d0, ast.Compare) and len(d0.ops) == 1 and isinstance(d0.ops[0], ast.Eq):
                            dec0 = _opt_analysis.decompose_affine_index(d0.left)
                            if dec0 is not None and dec0[0] is not None:
                                bv0, c0_off = dec0
                                r0 = d0.comparators[0]
                                c0_rhs = _opt_analysis._is_exact_int_const(r0)
                                if c0_off == 0 and c0_rhs == 0:
                                    self.var_min_val[bv0] = max(self.var_min_val.get(bv0, 0), 1)
                                elif isinstance(r0, ast.Name) and r0.id in self.seq_len_vars and r_seq in self.seq_len_vars[r0.id]:
                                    self.bound_facts.setdefault(bv0, []).append((r_seq, 0, c0_off))
                        cse_var = self._next_tmp("_cse_ord")
                        r_safety = self._check_subscript_safety(r_seq, r_idx)
                        r_idx_code = self._emit_index_for_safety(r_idx, r_safety)
                        ord_fn = "get_ord_unchecked" if r_safety == "inbounds" else "get_ord"
                        rhs_rep = self._replace_cse_sub(node.value.values[1], r_seq, r_dump, cse_var)
                        self.cse_ord_map[cse_var] = cse_var
                        try:
                            c1_code = self._emit_cond_expr(rhs_rep)
                        finally:
                            self.cse_ord_map.pop(cse_var, None)
                            self._restore_bounds(snap)
                        ind = self.indent()
                        return (
                            f"{ind}var {var_name}: Bool = True\n"
                            f"{ind}if not ({c0_code}):\n"
                            f"{ind}    var {cse_var}: Int = {r_seq}.{ord_fn}({r_idx_code})\n"
                            f"{ind}    {var_name} = {c1_code}"
                        )
                if self.slice_list_ret_var is not None and var_name == self.slice_list_ret_var:
                    return self._emit_slice_list_init(var_name, is_declared)
                if var_name in self.byte_ord_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name) and not isinstance(node.value.slice, ast.Slice):
                    src_name = node.value.value.id
                    safety = self._check_subscript_safety(src_name, node.value.slice)
                    idx_code = self._emit_index_for_safety(node.value.slice, safety)
                    self.var_types[var_name] = "_ByteOrd"
                    inferred_annot = ": Int"
                    if safety == "inbounds":
                        expr_code = f"Int({src_name}._ptr[unsafe_offset={src_name}._start + {idx_code}])"
                    else:
                        expr_code = f"{src_name}.get_ord({idx_code})"
                elif var_name in self.byte_span_vars:
                    self.var_types[var_name] = "_ByteSpan"
                    inferred_annot = ": _ByteSpan"
                    expr_code = self.visit_expr(node.value)
                elif var_name in self.unicode_ord_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name):
                    src_name = node.value.value.id
                    safety = self._check_subscript_safety(src_name, node.value.slice)
                    idx_code = self._emit_index_for_safety(node.value.slice, safety)
                    self.var_types[var_name] = "_UnicodeOrd"
                    inferred_annot = ": Int"
                    expr_code = self._unicode_read(src_name, safety, idx_code)
                elif var_name in self.pystr_local_vars and var_name not in self.safe_local_strview_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name):
                    src_name = node.value.value.id
                    safety = self._check_subscript_safety(src_name, node.value.slice)
                    idx_code = self._emit_index_for_safety(node.value.slice, safety)
                    self.var_types[var_name] = "_PyStr"
                    inferred_annot = ": _PyStr"
                    hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                    if self.var_types.get(src_name) == "_PyListStrView":
                        c_idx = idx_code if safety == "inbounds" else f"{hlp}({idx_code}, len({src_name}))"
                        expr_code = f"{src_name}.get_pystr({c_idx})"
                    else:
                        elem_ref = f"{src_name}[{idx_code}]" if safety == "inbounds" else f"{src_name}[{hlp}({idx_code}, len({src_name}))]"
                        if not is_declared and var_name in self.pystr_unmutated_locals:
                            self.scopes[-1].add(var_name)
                            return f"{self.indent()}ref {var_name} = {elem_ref}"
                        expr_code = f"{elem_ref}.copy()"
                elif var_name in self.codepoint_vars and isinstance(node.value, ast.Subscript) and isinstance(node.value.value, ast.Name):
                    src_name = node.value.value.id
                    safety = self._check_subscript_safety(src_name, node.value.slice)
                    idx_code = self._emit_index_for_safety(node.value.slice, safety)
                    if src_name in self.dp_ascii_ptrs:
                        aptr = self.dp_ascii_ptrs[src_name]
                        self.var_types[var_name] = "_UnicodeOrd"
                        inferred_annot = ": Int"
                        if safety == "inbounds":
                            expr_code = f"Int({aptr}[unsafe_offset={idx_code}])"
                        else:
                            hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                            expr_code = f"Int({aptr}[unsafe_offset={hlp}({idx_code}, _len({src_name}))])"
                    else:
                        self.var_types[var_name] = "Codepoint"
                        inferred_annot = ": Codepoint"
                        get_fn = "get_cp_unchecked" if safety == "inbounds" else "get_cp"
                        _ps_src = self.dp_sv_pystr_map.get(src_name, src_name)
                        expr_code = f"{_ps_src}.{get_fn}({idx_code})"
                elif isinstance(node.value, ast.List) and len(node.value.elts) == 0:
                    inferred_type = self.var_types.get(var_name) or self._infer_unannotated_list_type(var_name)
                    if not inferred_type:
                        raise ASTTranspileError("Empty list requires type annotation or inferable element append (e.g. xs: list[int] = [])")
                    self.var_types.setdefault(var_name, inferred_type)
                    if not is_declared and not inferred_annot:
                        inferred_annot = f": {inferred_type}"
                    expr_code = f"{inferred_type}()"
                elif isinstance(node.value, ast.List):
                    inferred_list = _infer_list_mojo_type(node.value.elts)
                    expr_code = self.visit_expr(node.value)
                    if expr_code in self._owned_tmps:
                        expr_code = f"{expr_code}^"
                    if not is_declared and inferred_list:
                        self.var_types[var_name] = inferred_list
                        inferred_annot = f": {inferred_list}"
                elif isinstance(node.value, (ast.Dict, ast.DictComp)):
                    dt = self._infer_expr_mojo_type(node.value)
                    if not dt:
                        raise ASTTranspileError("Empty or untyped dict literal requires type annotation (e.g. d: dict[str, int] = {})")
                    expr_code = self.visit_expr(node.value)
                    if expr_code in self._owned_tmps:
                        expr_code = f"{expr_code}^"
                    if not is_declared:
                        self.var_types[var_name] = dt
                        inferred_annot = f": {dt}"
                elif isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id == "set":
                    st_vt = self._infer_expr_mojo_type(node.value)
                    if not st_vt:
                        raise ASTTranspileError("Empty set() requires type annotation (e.g. s: set[int] = set())")
                    expr_code = self.visit_expr(node.value)
                    if expr_code in self._owned_tmps:
                        expr_code = f"{expr_code}^"
                    if not is_declared:
                        self.var_types[var_name] = st_vt
                        inferred_annot = f": {self._mojo_decl_type(st_vt)}"
                elif isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    self.var_types.setdefault(var_name, "String")
                    if node.value.value == "":
                        reserve_call = f"\n{self.indent()}{var_name}.reserve_bytes(_len({self.primary_str_arg}))" if self.primary_str_arg and not is_declared else ""
                        expr_code = f"String(){reserve_call}"
                    else:
                        expr_code = f"String({repr(node.value.value)})"
                elif var_name in self.strview_split_lists:
                    split_call_c = self._emit_split_into_expr(var_name, node.value)
                    if split_call_c is not None:
                        self._invalidate_bounds({var_name})
                        ind = self.indent()
                        if not is_declared:
                            self.scopes[-1].add(var_name)
                            self.var_types[var_name] = "List[_StrView]"
                            return f"{ind}var {var_name}: List[_StrView] = List[_StrView](capacity=16)\n{ind}{split_call_c}"
                        return f"{ind}{split_call_c}"
                    expr_code = self.visit_expr(node.value)
                elif (
                    not is_declared
                    and var_name in self.case_strview_vars
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Attribute)
                    and node.value.func.attr in ("upper", "lower")
                ):
                    _csv_chain = self._emit_strview_chain(node.value.func.value)
                    if _csv_chain is not None:
                        self.var_types[var_name] = "_CaseStrView"
                        self.scopes[-1].add(var_name)
                        ind = self.indent()
                        return f"{ind}var {var_name}: _StrView = {_csv_chain}\n{ind}_utf8_assert_ascii_view({var_name})"
                    expr_code = self.visit_expr(node.value)
                elif not is_declared and var_name in self.safe_local_strview_vars:
                    _sv_chain = self._emit_strview_chain(node.value)
                    if _sv_chain is not None:
                        self.var_types[var_name] = "_StrView"
                        self.scopes[-1].add(var_name)
                        return f"{self.indent()}var {var_name}: _StrView = {_sv_chain}"
                    inferred_mt = self._infer_expr_mojo_type(node.value)
                    norm_mt = "String"
                    self.var_types[var_name] = norm_mt
                    inferred_annot = ": String"
                    expr_code = self.visit_expr(node.value)
                    if inferred_mt in ("_PyStr", "_StrView", "_ByteSpan"):
                        expr_code = f"({expr_code}).to_string()"
                    elif inferred_mt == "Codepoint":
                        expr_code = f"String({expr_code})"
                elif isinstance(node.value, ast.Name) and self.var_types.get(node.value.id) in ("_PyStr", "_StrView", "_ByteSpan"):
                    self.var_types.setdefault(var_name, "String")
                    expr_code = f"{node.value.id}.to_string()"
                else:
                    inferred_mt = self._infer_expr_mojo_type(node.value)
                    if (
                        isinstance(node.value, ast.Name)
                        and node.value.id != var_name
                        and inferred_mt is not None
                        and (inferred_mt.startswith("List[") or inferred_mt.startswith("Dict[") or inferred_mt.startswith("Set[") or inferred_mt == "_PyListStrView")
                    ):
                        raise ASTTranspileError("Mutable local container aliasing requires Python execution")
                    if not is_declared and inferred_mt:
                        norm_mt = "String" if inferred_mt in ("_PyStr", "_StrView", "_ByteSpan") else inferred_mt
                        if var_name not in self.var_types:
                            self.var_types[var_name] = norm_mt
                            inferred_annot = f": {self._mojo_decl_type(norm_mt)}"
                    expr_code = self.visit_expr(node.value)
                    if self.var_types.get(var_name) == "String":
                        if inferred_mt in ("_PyStr", "_StrView", "_ByteSpan"):
                            expr_code = f"({expr_code}).to_string()"
                        elif inferred_mt == "Codepoint":
                            expr_code = f"String({expr_code})"
                    elif is_declared and self.var_types.get(var_name) == "Float64" and inferred_mt in ("Int", "Bool"):
                        expr_code = f"(1.0 if {expr_code} else 0.0)" if inferred_mt == "Bool" else f"Float64({expr_code})"
                    elif is_declared and self.var_types.get(var_name) == "Int" and inferred_mt == "Bool":
                        expr_code = f"(1 if {expr_code} else 0)"
                    if expr_code in self._owned_tmps:
                        expr_code = f"{expr_code}^"

                if not is_declared:
                    self.scopes[-1].add(var_name)
                    self._propagate_assign_bounds(var_name, node.value)
                    return f"{self.indent()}var {var_name}{inferred_annot} = {expr_code}"
                else:
                    self._invalidate_bounds({var_name})
                    self._propagate_assign_bounds(var_name, node.value)
                    return f"{self.indent()}{var_name} = {expr_code}"
            else:
                raise ASTTranspileError(f"Unsupported assignment target: {type(target).__name__}")

        elif isinstance(node, ast.AugAssign):
            op_helper_map = {
                ast.Add: "_checked_add",
                ast.Sub: "_checked_sub",
                ast.Mult: "_checked_mul",
                ast.Div: "_checked_div",
                ast.FloorDiv: "_checked_floordiv",
                ast.Mod: "_checked_mod",
                ast.Pow: "_checked_pow",
                ast.LShift: "_checked_lshift",
                ast.RShift: "_checked_rshift",
            }
            if isinstance(node.target, ast.Subscript):
                if not isinstance(node.target.value, ast.Name):
                    raise ASTTranspileError("Augmented subscript target must be a variable")
                if isinstance(node.target.slice, ast.Slice):
                    raise ASTTranspileError("Slice augmented assignment is not supported")
                arr_t = self._infer_expr_mojo_type(node.target.value)
                kv = self._parse_dict_mojo_kv(arr_t)
                if kv is not None:
                    d_km, d_vm = kv
                    arr_expr = self.visit_expr(node.target.value)
                    if d_vm == "Int" and (isinstance(node.op, ast.Div) or self._infer_expr_mojo_type(node.value) == "Float64"):
                        raise ASTTranspileError("Division or float update on dict[K, int] requires Python fallback")
                    if d_vm == "Int" and isinstance(node.op, (ast.Add, ast.Sub)) and self._infer_expr_mojo_type(node.value) in ("Int", "Bool"):
                        kc_r = self._coerce_dict_key(node.target.slice, d_km, own=False)
                        vt_r = self._infer_expr_mojo_type(node.value)
                        vc_r = self.visit_expr(node.value)
                        vi_r = f"(1 if {vc_r} else 0)" if vt_r == "Bool" else vc_r
                        delta_c = vi_r if isinstance(node.op, ast.Add) else f"(-({vi_r}))"
                        add_fn = "_py_dict_add_req_int_str" if d_km == "String" else ("_py_dict_add_req_int_int" if d_km == "Int" else "_py_dict_add_req_int")
                        return f"{self.indent()}{add_fn}({arr_expr}, {kc_r}, {delta_c})"
                    kc = self._coerce_dict_key(node.target.slice, d_km)
                    kt_tmp = self._next_tmp("_dk")
                    cur_v_tmp = self._next_tmp("_dv")
                    ind = self.indent()
                    lines = [
                        f"{ind}var {kt_tmp}: {d_km} = {kc}",
                        f"{ind}var {cur_v_tmp}: {d_vm} = {'_py_dict_get_req_str' if d_km == 'String' else ('_py_dict_get_req_int' if d_km == 'Int' else '_py_dict_get_req')}({arr_expr}, {kt_tmp})",
                    ]
                    val_code = self.visit_expr(node.value)
                    helper = next((h for cls, h in op_helper_map.items() if isinstance(node.op, cls)), None)
                    if helper and d_vm in ("Int", "Float64", "String"):
                        lines.append(f"{ind}{arr_expr}[{kt_tmp}] = {helper}({cur_v_tmp}, {val_code})")
                    else:
                        op = self.visit_op(node.op)
                        lines.append(f"{ind}{arr_expr}[{kt_tmp}] = ({cur_v_tmp} {op} {val_code})")
                    return "\n".join(lines)
                arr_name = node.target.value.id
                arr_type = self.var_types.get(arr_name)
                idx_code = self.visit_expr(node.target.slice)
                val_code = self.visit_expr(node.value)
                if arr_name in self.fixed_stack_lists:
                    safety = self._check_subscript_safety(arr_name, node.target.slice)
                    idx_code = self._emit_index_for_safety(node.target.slice, safety)
                    tmp_idx = self._next_tmp("_hot_idx")
                    cur_v = self._next_tmp("_fl_cur")
                    op_loc = (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))
                    helper = next((h for cls, h in op_helper_map.items() if isinstance(node.op, cls)), None)
                    if (
                        helper
                        and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult))
                        and arr_type == "List[Int]"
                        and op_loc in self.bounded_safe_binops
                    ):
                        helper = None
                    if safety == "inbounds":
                        ptr_e = f"_fl_ptr(_fl_st_{arr_name}, _fl_hp_{arr_name}, _fl_len_{arr_name})"
                        lines = [
                            f"{self.indent()}var {tmp_idx} = {idx_code}",
                            f"{self.indent()}var {cur_v} = {ptr_e}[unsafe_offset={tmp_idx}]",
                        ]
                        if helper and arr_type in ("List[Int]", "List[Float64]"):
                            upd_e = f"{helper}({cur_v}, {val_code})"
                        else:
                            op = self.visit_op(node.op)
                            upd_e = f"({cur_v} {op} {val_code})"
                        lines.append(f"{self.indent()}{ptr_e}[unsafe_offset={tmp_idx}] = {upd_e}")
                        return "\n".join(lines)
                    lines = [
                        f"{self.indent()}var {tmp_idx} = _checked_list_index({idx_code}, _fl_len_{arr_name})",
                        f"{self.indent()}var {cur_v} = _fl_get(_fl_st_{arr_name}, _fl_hp_{arr_name}, _fl_len_{arr_name}, {tmp_idx})",
                    ]
                    if helper and arr_type in ("List[Int]", "List[Float64]"):
                        upd_e = f"{helper}({cur_v}, {val_code})"
                    else:
                        op = self.visit_op(node.op)
                        upd_e = f"({cur_v} {op} {val_code})"
                    lines.append(
                        f"{self.indent()}_fl_set(_fl_st_{arr_name}, _fl_hp_{arr_name}, _fl_len_{arr_name}, {tmp_idx}, {upd_e})"
                    )
                    return "\n".join(lines)
                len_expr = self.active_ptr_lens.get(arr_name, f"len({arr_name})")
                tmp_idx = self._next_tmp("_hot_idx")
                index_helper = "_checked_list_index" if (self._is_python_list(node.target.value) or arr_name in self.active_ptr_lens) else "_checked_index"
                lines = [f"{self.indent()}var {tmp_idx} = {index_helper}({idx_code}, {len_expr})"]
                target_elem = f"{arr_name}[unsafe_offset={tmp_idx}]" if arr_name in self.active_ptr_lens else f"{arr_name}[{tmp_idx}]"
                helper = next((h for cls, h in op_helper_map.items() if isinstance(node.op, cls)), None)
                if helper and arr_type in ("List[Int]", "List[Float64]"):
                    lines.append(f"{self.indent()}{target_elem} = {helper}({target_elem}, {val_code})")
                else:
                    op = self.visit_op(node.op)
                    lines.append(f"{self.indent()}{target_elem} {op}= {val_code}")
                return "\n".join(lines)

            if not isinstance(node.target, ast.Name):
                raise ASTTranspileError("Only variable or subscript augmented assignments are supported")
            var_name = node.target.id
            _aug_set_k = self._parse_set_mojo_k(self.var_types.get(var_name))
            if _aug_set_k is not None and isinstance(node.op, (ast.BitOr, ast.BitAnd, ast.Sub, ast.BitXor)):
                _rhs_set_k = self._parse_set_mojo_k(self._infer_expr_mojo_type(node.value))
                if _rhs_set_k != _aug_set_k:
                    raise ASTTranspileError("Cross-type or incompatible set operation requires Python")
                ind = self.indent()
                if isinstance(node.value, ast.Name) and node.value.id == var_name:
                    if isinstance(node.op, (ast.BitOr, ast.BitAnd)):
                        return f"{ind}pass"
                    return f"{ind}{var_name}.clear()"
                rhs_code = self.visit_expr(node.value)
                fn_map = {
                    ast.BitOr: "_py_set_update",
                    ast.BitAnd: "_py_set_iinter",
                    ast.Sub: "_py_set_idiff",
                    ast.BitXor: "_py_set_isymdiff",
                }
                return f"{ind}{fn_map[type(node.op)]}({var_name}, {rhs_code})"
            if self.var_types.get(var_name) == "_ByteBuf" and isinstance(node.op, ast.Add):
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    bs = node.value.value.encode("utf-8")
                    if len(bs) == 0:
                        return f"{self.indent()}pass"
                    if len(bs) == 1:
                        return f"{self.indent()}{var_name}.write_byte(UInt8({bs[0]}))"
                    if len(bs) == 2:
                        return f"{self.indent()}{var_name}.write_byte2(UInt8({bs[0]}), UInt8({bs[1]}))"
                    return f"{self.indent()}{var_name}.write_lit({repr(node.value.value)}.as_bytes().unsafe_ptr(), {len(bs)})"
                if isinstance(node.value, ast.Name) and node.value.id in self.var_types:
                    rvt = self.var_types[node.value.id]
                    if rvt == "_ByteSpan":
                        return f"{self.indent()}{var_name}.write_span({node.value.id})"
                    if rvt == "_ByteOrd":
                        return f"{self.indent()}{var_name}.write_byte(UInt8({node.value.id}))"
                    if rvt == "_UnicodeOrd":
                        return f"{self.indent()}{var_name}.write_ord({node.value.id})"
                    if rvt == "Codepoint":
                        return f"{self.indent()}{var_name}.write_cp({node.value.id})"
                    if rvt == "_PyStr":
                        return f"{self.indent()}{var_name}.write_pystr({node.value.id})"
                if (
                    isinstance(node.value, ast.Subscript)
                    and isinstance(node.value.value, ast.Name)
                    and not isinstance(node.value.slice, ast.Slice)
                ):
                    sn = node.value.value.id
                    svt = self.var_types.get(sn)
                    idx_expr = self.visit_expr(node.value.slice)
                    if svt == "_ByteSpan":
                        safety = self._check_subscript_safety(sn, node.value.slice)
                        idx_c = self._emit_index_for_safety(node.value.slice, safety)
                        if safety == "inbounds":
                            return f"{self.indent()}{var_name}.write_byte({sn}._ptr[unsafe_offset={sn}._start + {idx_c}])"
                        return f"{self.indent()}{var_name}.write_byte(UInt8({sn}.get_ord({idx_c})))"
                    if svt == "_PyStr":
                        return f"{self.indent()}{var_name}.write_cp({sn}.get_cp({idx_expr}))"
                expr_code = self.visit_expr(node.value)
                return f"{self.indent()}{var_name}.write_str({expr_code})"
            if self.var_types.get(var_name) == "String" and isinstance(node.op, ast.Add):
                if (
                    isinstance(node.value, ast.Subscript)
                    and isinstance(node.value.value, ast.Name)
                    and self.var_types.get(node.value.value.id) == "_PyStr"
                    and not isinstance(node.value.slice, ast.Slice)
                ):
                    src_name = node.value.value.id
                    idx_expr = self.visit_expr(node.value.slice)
                    return f"{self.indent()}{var_name}.write({src_name}.get_cp({idx_expr}))"
                expr_code = self.visit_expr(node.value)
                return f"{self.indent()}{var_name}.write({expr_code})"

            expr_code = self.visit_expr(node.value)
            if self.ptr_np_tracking and isinstance(node.op, ast.Div):
                l_np = f"{self.ptr_np_prefix}{var_name}" if var_name in self.ptr_np_vars else "False"
                r_np = self._emit_is_np(node.value)
                if l_np != "False" or r_np != "False":
                    self._invalidate_bounds({var_name})
                    return f"{self.indent()}{var_name} = _checked_np_div({var_name}, {l_np}, {expr_code}, {r_np})"
            if isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
                _aug_loc = (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))
                if (
                    (_aug_loc in self.bounded_safe_binops)
                    or (self._proven_safe_int_depth > 0 and var_name in self.pure_int_vars and _opt_analysis.is_pure_int_expr(node.value, self.pure_int_vars))
                ):
                    op_sym = self.visit_op(node.op)
                    self._invalidate_bounds({var_name})
                    return f"{self.indent()}{var_name} {op_sym}= {expr_code}"
                _eff_ivs = self._effective_int_intervals()
                _lv_iv = _opt_analysis._eval_int_interval_with_cond_mins(ast.Name(id=var_name, ctx=ast.Load()), _eff_ivs, self.pure_int_vars, self.var_min_val)
                _rv_iv = _opt_analysis._eval_int_interval_with_cond_mins(node.value, _eff_ivs, self.pure_int_vars, self.var_min_val)
                if _lv_iv is not None and _rv_iv is not None:
                    _fake_b = ast.BinOp(left=ast.Name(id=var_name, ctx=ast.Load()), op=node.op, right=node.value)
                    if _opt_analysis._eval_int_interval_with_cond_mins(_fake_b, _eff_ivs, self.pure_int_vars, self.var_min_val) is not None:
                        op_sym = self.visit_op(node.op)
                        self._invalidate_bounds({var_name})
                        return f"{self.indent()}{var_name} {op_sym}= {expr_code}"
            helper = next((h for cls, h in op_helper_map.items() if isinstance(node.op, cls)), None)
            self._invalidate_bounds({var_name})
            if helper:
                return f"{self.indent()}{var_name} = {helper}({var_name}, {expr_code})"
            op = self.visit_op(node.op)
            return f"{self.indent()}{var_name} {op}= {expr_code}"

        elif isinstance(node, ast.If):
            # Detect single-branch `if A and ... and OrExprWithRepeatedSub:` -> nested guarded CSE
            pystr_vars = {k for k, vt in self.var_types.items() if vt in ("_PyStr", "_ByteSpan")}
            if not node.orelse and isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.And) and len(node.test.values) >= 2:
                last_conj = node.test.values[-1]
                rep = _opt_analysis.find_repeated_pystr_ord(last_conj, pystr_vars)
                if rep is not None:
                    r_seq, r_idx, r_dump = rep
                    lead_expr = node.test.values[0] if len(node.test.values) == 2 else ast.BoolOp(op=ast.And(), values=node.test.values[:-1])
                    lead_code = self._emit_cond_expr(lead_expr)
                    snap = self._snapshot_bounds()
                    self._add_cond_bounds(lead_expr, self.bound_facts, self.var_min_val)
                    cse_var = self._next_tmp("_cse_ord")
                    r_safety = self._check_subscript_safety(r_seq, r_idx)
                    r_idx_code = self._emit_index_for_safety(r_idx, r_safety)
                    ord_fn = "get_ord_unchecked" if r_safety == "inbounds" else "get_ord"
                    last_rep = self._replace_cse_sub(last_conj, r_seq, r_dump, cse_var)
                    self.cse_ord_map[cse_var] = cse_var
                    try:
                        last_code = self._emit_cond_expr(last_rep)
                    finally:
                        self.cse_ord_map.pop(cse_var, None)
                    ind0 = self.indent()
                    lines = [
                        f"{ind0}if {lead_code}:",
                        f"{ind0}    var {cse_var}: Int = {r_seq}.{ord_fn}({r_idx_code})",
                        f"{ind0}    if {last_code}:",
                    ]
                    self.indent_level += 2
                    self.scopes.append(set())
                    self._add_cond_bounds(last_conj, self.bound_facts, self.var_min_val)
                    added_digs = {v for v in (self.byte_ord_vars | self.unicode_ord_vars) if v not in self.guarded_ascii_digits and _opt_analysis._cond_guards_ascii_digit(node.test, v)}
                    self.guarded_ascii_digits |= added_digs
                    try:
                        for s in node.body:
                            lines.append(self.visit_stmt(s))
                    finally:
                        self.guarded_ascii_digits -= added_digs
                    self.scopes.pop()
                    self.indent_level -= 2
                    self._restore_bounds(snap)
                    mutated_on_fall = (
                        self._fallthrough_assigned_names(node.body)
                        | self._fallthrough_assigned_names(node.orelse)
                        | _opt_analysis.collect_assigned_names(node.test)
                    )
                    self._invalidate_bounds(mutated_on_fall)
                    return "\n".join(lines)

            hoist_lines = self._hoist_if_branch_vars(node)
            test_code = self._emit_cond_expr(node.test)
            snap = self._snapshot_bounds()
            lines = [*hoist_lines, f"{self.indent()}if {test_code}:"]
            self.indent_level += 1
            self.scopes.append(set())
            self._add_cond_bounds(node.test, self.bound_facts, self.var_min_val)
            added_digs = {v for v in (self.byte_ord_vars | self.unicode_ord_vars) if v not in self.guarded_ascii_digits and _opt_analysis._cond_guards_ascii_digit(node.test, v)}
            self.guarded_ascii_digits |= added_digs
            try:
                lines.extend(self._emit_stmt_block(node.body))
            finally:
                self.guarded_ascii_digits -= added_digs
            self.scopes.pop()
            self.indent_level -= 1
            self._restore_bounds(snap)
            mutated_on_fall = (
                self._fallthrough_assigned_names(node.body)
                | self._fallthrough_assigned_names(node.orelse)
                | _opt_analysis.collect_assigned_names(node.test)
            )
            curr_orelse = node.orelse
            extra_ind = 0
            while curr_orelse:
                if len(curr_orelse) == 1 and isinstance(curr_orelse[0], ast.If):
                    elif_stmt = curr_orelse[0]
                    el_pre, el_test = self._capture_pre_stmt(lambda: self._emit_cond_expr(elif_stmt.test))
                    if el_pre:
                        lines.append(f"{self.indent()}else:")
                        self.indent_level += 1
                        extra_ind += 1
                        lines.extend(f"    {pl}" for pl in el_pre)
                        lines.append(f"{self.indent()}if {el_test}:")
                    else:
                        lines.append(f"{self.indent()}elif {el_test}:")
                    snap_el = self._snapshot_bounds()
                    self.indent_level += 1
                    self.scopes.append(set())
                    self._add_cond_bounds(elif_stmt.test, self.bound_facts, self.var_min_val)
                    el_digs = {v for v in (self.byte_ord_vars | self.unicode_ord_vars) if v not in self.guarded_ascii_digits and _opt_analysis._cond_guards_ascii_digit(elif_stmt.test, v)}
                    self.guarded_ascii_digits |= el_digs
                    try:
                        for s in elif_stmt.body:
                            lines.append(self.visit_stmt(s))
                    finally:
                        self.guarded_ascii_digits -= el_digs
                    self.scopes.pop()
                    self.indent_level -= 1
                    self._restore_bounds(snap_el)
                    curr_orelse = elif_stmt.orelse
                else:
                    lines.append(f"{self.indent()}else:")
                    self.indent_level += 1
                    self.scopes.append(set())
                    lines.extend(self._emit_stmt_block(curr_orelse))
                    self.scopes.pop()
                    self.indent_level -= 1
                    break
            self.indent_level -= extra_ind
            self._invalidate_bounds(mutated_on_fall)
            if not node.orelse and self._stmts_always_exit(node.body) and not _opt_analysis.collect_assigned_names(node.test):
                self._add_neg_cond_bounds(node.test, self.bound_facts, self.var_min_val)
            elif (
                not node.orelse
                and len(node.body) == 1
                and isinstance(node.test, ast.Compare)
                and len(node.test.ops) == 1
                and self._is_nonfloat_cmp_expr(node.test.left)
                and self._is_nonfloat_cmp_expr(node.test.comparators[0])
            ):
                b0 = node.body[0]
                if isinstance(b0, (ast.Assign, ast.AnnAssign)) and b0.value is not None:
                    bt = (
                        b0.targets[0]
                        if (isinstance(b0, ast.Assign) and len(b0.targets) == 1)
                        else (b0.target if isinstance(b0, ast.AnnAssign) else None)
                    )
                    if isinstance(bt, ast.Name) and bt.id in self.pure_int_vars:
                        vn = bt.id
                        op = node.test.ops[0]
                        lhs, rhs = node.test.left, node.test.comparators[0]
                        is_lt = isinstance(op, (ast.Lt, ast.LtE)) and isinstance(lhs, ast.Name) and lhs.id == vn
                        is_gt = isinstance(op, (ast.Gt, ast.GtE)) and isinstance(rhs, ast.Name) and rhs.id == vn
                        bound_node = rhs if is_lt else (lhs if is_gt else None)
                        strict_lt = (isinstance(op, ast.Lt) and is_lt) or (isinstance(op, ast.Gt) and is_gt)
                        if bound_node is not None:
                            c_bound = _opt_analysis._is_exact_int_const(bound_node)
                            c_val = _opt_analysis._is_exact_int_const(b0.value)
                            if c_bound is not None and c_val is not None:
                                fall_min = c_bound if strict_lt else (c_bound + 1)
                                post_min = min(fall_min, c_val)
                                if post_min >= 0:
                                    self.var_min_val[vn] = max(self.var_min_val.get(vn, 0), post_min)
                            elif isinstance(bound_node, ast.Name) and isinstance(b0.value, ast.Name) and bound_node.id == b0.value.id:
                                bm = self.var_min_val.get(bound_node.id, 0 if bound_node.id in self.always_nonneg else None)
                                if bm is not None and bm >= 0:
                                    self.var_min_val[vn] = max(self.var_min_val.get(vn, 0), bm)
            return "\n".join(lines)

        elif isinstance(node, ast.For):
            def _extract_iterated_containers(it_expr: ast.expr) -> Set[str]:
                names: Set[str] = set()
                for sub in _opt_analysis.fast_walk(it_expr):
                    if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                        vt = self.var_types.get(sub.id, "")
                        if vt.startswith(("Dict[", "List[", "Set[")):
                            names.add(sub.id)
                return names
            _iter_conts = _extract_iterated_containers(node.iter)
            if _iter_conts:
                for _b_st in node.body:
                    for _sub_nd in _opt_analysis.fast_walk(_b_st):
                        if isinstance(_sub_nd, ast.Delete):
                            for _dt in _sub_nd.targets:
                                if isinstance(_dt, ast.Subscript) and isinstance(_dt.value, ast.Name) and _dt.value.id in _iter_conts:
                                    raise ASTTranspileError("Container deletion during iteration requires Python execution")
                        elif (
                            isinstance(_sub_nd, ast.Call)
                            and isinstance(_sub_nd.func, ast.Attribute)
                            and isinstance(_sub_nd.func.value, ast.Name)
                            and _sub_nd.func.value.id in _iter_conts
                            and _sub_nd.func.attr in ("pop", "clear", "setdefault", "update", "append", "insert", "remove", "extend")
                        ):
                            raise ASTTranspileError("Container size mutation during iteration requires Python execution")
                        elif isinstance(_sub_nd, ast.Assign):
                            for _at in _sub_nd.targets:
                                if (
                                    isinstance(_at, ast.Subscript)
                                    and isinstance(_at.value, ast.Name)
                                    and _at.value.id in _iter_conts
                                    and self.var_types.get(_at.value.id, "").startswith("Dict[")
                                ):
                                    raise ASTTranspileError("Dictionary subscript mutation during iteration requires Python execution")
            _set_for_nm = self._is_set_iter_target(node.iter)
            if _set_for_nm is not None:
                if not self._set_for_body_is_order_independent(node, _set_for_nm):
                    raise ASTTranspileError("Set iteration order or mutation requires Python execution")
            else:
                for _sub_nd in _opt_analysis.fast_walk(node.iter):
                    if isinstance(_sub_nd, ast.Call) and isinstance(_sub_nd.func, ast.Name) and _sub_nd.func.id in ("enumerate", "zip", "reversed"):
                        for _sa in _sub_nd.args:
                            if self._is_set_iter_target(_sa) is not None:
                                raise ASTTranspileError("Set iteration order requires Python execution")
            if id(node) in self.dp_swap_loops:
                dst_v, src_v = self.dp_swap_loops[id(node)]
                if self.dp_ptr_base is not None and dst_v in self.dp_ptr_slots and src_v in self.dp_ptr_slots:
                    ind = self.indent()
                    tsw = self._next_tmp("_dpsw")
                    return f"{ind}var {tsw} = {dst_v}\n{ind}{dst_v} = {src_v}\n{ind}{src_v} = {tsw}"
                return f"{self.indent()}swap({dst_v}, {src_v})"
            if self.active_ptr_lens and not self.dp_stack_mode:
                _p_floats = {k for k, t in self.var_types.items() if t == "UnsafePointer[Float64, ImmUntrackedOrigin]"}
                _s_floats = {k for k, t in self.var_types.items() if t == "Float64"}
                _s_ints = {k for k, t in self.var_types.items() if t == "Int"}
                _simd_plan = _opt_analysis.analyze_ptr_simd_loop(node, _p_floats, _s_floats, self.safe_elem_for_ids, _s_ints)
                if _simd_plan is not None:
                    return self._emit_ptr_simd_for(node, _simd_plan)
                _p_ints = {k for k, t in self.var_types.items() if t == "UnsafePointer[Int, ImmUntrackedOrigin]"}
                if _p_ints:
                    _int_simd_plan = _opt_analysis.analyze_ptr_int_simd_loop(node, _p_ints, _s_ints, self.safe_elem_for_ids)
                    if _int_simd_plan is not None:
                        return self._emit_ptr_int_simd_for(node, _int_simd_plan)
            hoist_decls: List[str] = []
            for _svl in self.hoisted_strview_lists.get(id(node), ()):
                if _svl not in self.var_types:
                    self.scopes[-1].add(_svl)
                    self.var_types[_svl] = "List[_StrView]"
                    hoist_decls.append(f"{self.indent()}var {_svl}: List[_StrView] = List[_StrView](capacity=16)")
            for _rv, _rt in self.reusable_loop_lists_map.get(id(node), ()):
                self.scopes[-1].add(_rv)
                self.var_types[_rv] = _rt
                self.reused_list_vars.add(_rv)
                if _rv in self.stack_reused_lists:
                    _rel = self.stack_reused_lists[_rv]
                    hoist_decls.extend([
                        f"{self.indent()}var _rl_st_{_rv} = stack_allocation[32, {_rel}]()",
                        f"{self.indent()}var _rl_hp_{_rv} = List[{_rel}]()",
                        f"{self.indent()}var _rl_cnt_{_rv}: Int = 0",
                    ])
                else:
                    hoist_decls.append(f"{self.indent()}var {_rv}: {_rt} = {_rt}(capacity=24)")
            body_mutated = set()
            for b in node.body:
                body_mutated |= _opt_analysis.collect_assigned_names(b)
            # Outer bounds on variables mutated in the loop cannot hold across iterations
            self._invalidate_bounds(body_mutated)
            snap = self._snapshot_bounds()

            setup_l, hdr_l, pfx_l, b_types, orig_names, _, strict_info = self._prepare_for_iter(
                node.target, node.iter, body_mutated, use_comp_temps=False
            )
            var_name = next(iter(orig_names)) if len(orig_names) == 1 else ""
            licm_cands = self._collect_float_licm(node.body, body_mutated | orig_names)
            lines = [*hoist_decls, *setup_l]
            prev_licm = dict(self.licm_expr_map)
            for l_node, l_dk in licm_cands:
                l_val = self.visit_expr(l_node)
                l_tmp = self._next_tmp("_licm")
                lines.append(f"{self.indent()}var {l_tmp}: Float64 = {l_val}")
                self.var_types[l_tmp] = "Float64"
                self.licm_expr_map[l_dk] = l_tmp

            lines.append(hdr_l)
            self.indent_level += 1
            self.scopes.append(set(orig_names) | {vn for vn, _ in b_types})
            prev_types = {vn: self.var_types.get(vn) for vn, _ in b_types}
            for vn, vt in b_types:
                if vt:
                    self.var_types[vn] = vt
            lines.extend(pfx_l)
            _prev_dp_iv = getattr(self, "_dp_init_ivar", None)
            if (
                self.dp_stack_mode
                and var_name
                and len(node.body) > 0
                and all(
                    isinstance(b, ast.Expr) and isinstance(b.value, ast.Call)
                    and isinstance(b.value.func, ast.Attribute) and b.value.func.attr == "append"
                    and isinstance(b.value.func.value, ast.Name) and b.value.func.value.id in self.static_tuple_lens
                    for b in node.body
                )
            ):
                self._dp_init_ivar = var_name
            self._loop_broke_vars.append(strict_info[0] if strict_info is not None else None)
            try:
                lines.extend(self._emit_stmt_block(node.body))
            finally:
                self._loop_broke_vars.pop()
            self._dp_init_ivar = _prev_dp_iv
            for vn, pt in prev_types.items():
                if pt is not None:
                    self.var_types[vn] = pt
                else:
                    self.var_types.pop(vn, None)
            self.scopes.pop()
            self.indent_level -= 1
            self.licm_expr_map = prev_licm
            self._restore_bounds(snap)
            self._invalidate_bounds(body_mutated | orig_names)
            if strict_info is not None:
                lines.extend(strict_info[1])
            return "\n".join(lines)

        elif isinstance(node, ast.While):
            hoist_w_decls: List[str] = []
            for _svl in self.hoisted_strview_lists.get(id(node), ()):
                if _svl not in self.var_types:
                    self.scopes[-1].add(_svl)
                    self.var_types[_svl] = "List[_StrView]"
                    hoist_w_decls.append(f"{self.indent()}var {_svl}: List[_StrView] = List[_StrView](capacity=16)")
            for _rv, _rt in self.reusable_loop_lists_map.get(id(node), ()):
                self.scopes[-1].add(_rv)
                self.var_types[_rv] = _rt
                self.reused_list_vars.add(_rv)
                if _rv in self.stack_reused_lists:
                    _rel = self.stack_reused_lists[_rv]
                    hoist_w_decls.extend([
                        f"{self.indent()}var _rl_st_{_rv} = stack_allocation[32, {_rel}]()",
                        f"{self.indent()}var _rl_hp_{_rv} = List[{_rel}]()",
                        f"{self.indent()}var _rl_cnt_{_rv}: Int = 0",
                    ])
                else:
                    hoist_w_decls.append(f"{self.indent()}var {_rv}: {_rt} = {_rt}(capacity=24)")
            body_mutated = set()
            for b in node.body:
                body_mutated |= _opt_analysis.collect_assigned_names(b)
            entry_facts = {k: list(v) for k, v in self.bound_facts.items()}
            entry_mins = dict(self.var_min_val)
            known_nonneg = set(self.always_nonneg) | {k for k, mv in entry_mins.items() if mv >= 0}
            self._invalidate_bounds(body_mutated)
            snap = self._snapshot_bounds()

            # Preserve loop invariants for strictly non-negative monotonic accumulators and
            # bounded backward unit-decrement loops (`while idx > lb: ... idx -= 1`).
            for mv in body_mutated & self.pure_int_vars:
                if entry_mins.get(mv, -1) >= 0 and _opt_analysis._is_nonneg_guard_or_assign_var(node.body, mv, known_nonneg):
                    self.var_min_val[mv] = 0
            w_clauses = node.test.values if (isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.And)) else [node.test]
            for cl in w_clauses:
                if isinstance(cl, ast.Compare) and len(cl.ops) == 1:
                    wop, wlhs, wrhs = cl.ops[0], cl.left, cl.comparators[0]
                    wvar = None
                    wlb = None
                    is_strict = False
                    if isinstance(wop, (ast.Gt, ast.GtE)) and isinstance(wlhs, ast.Name):
                        wvar, wlb, is_strict = wlhs.id, wrhs, isinstance(wop, ast.Gt)
                    elif isinstance(wop, (ast.Lt, ast.LtE)) and isinstance(wrhs, ast.Name):
                        wvar, wlb, is_strict = wrhs.id, wlhs, isinstance(wop, ast.Lt)
                    if (
                        wvar is not None
                        and wvar in self.pure_int_vars
                        and _opt_analysis.analyze_unit_step_var(node.body, wvar) == -1
                    ):
                        lb_min = _opt_analysis._is_exact_int_const(wlb)
                        if lb_min is None and isinstance(wlb, ast.Name) and wlb.id not in body_mutated:
                            lb_min = entry_mins.get(wlb.id, 0 if wlb.id in self.always_nonneg else None)
                        if lb_min is not None and lb_min >= 0:
                            req_m = (lb_min + 1) if is_strict else lb_min
                            self.var_min_val[wvar] = max(self.var_min_val.get(wvar, 0), req_m)
                            for fs, _, fmax in entry_facts.get(wvar, ()):
                                if fs in self.ro_seqs:
                                    self.bound_facts.setdefault(wvar, []).append((fs, 0, fmax))

            licm_cands = self._collect_float_licm(node.body, body_mutated)
            pre_licm_lines = []
            prev_licm = dict(self.licm_expr_map)
            for l_node, l_dk in licm_cands:
                l_val = self.visit_expr(l_node)
                l_tmp = self._next_tmp("_licm")
                pre_licm_lines.append(f"{self.indent()}var {l_tmp}: Float64 = {l_val}")
                self.var_types[l_tmp] = "Float64"
                self.licm_expr_map[l_dk] = l_tmp

            pystr_vars = {k for k, vt in self.var_types.items() if vt in ("_PyStr", "_ByteSpan")}
            if isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.And) and len(node.test.values) >= 2:
                last_conj = node.test.values[-1]
                rep = _opt_analysis.find_repeated_pystr_ord(last_conj, pystr_vars)
                if rep is not None:
                    r_seq, r_idx, r_dump = rep
                    lead_expr = node.test.values[0] if len(node.test.values) == 2 else ast.BoolOp(op=ast.And(), values=node.test.values[:-1])
                    lead_code = self._emit_cond_expr(lead_expr)
                    lines = [*hoist_w_decls, *pre_licm_lines, f"{self.indent()}while {lead_code}:"]
                    self.indent_level += 1
                    self.scopes.append(set())
                    self._add_cond_bounds(lead_expr, self.bound_facts, self.var_min_val)
                    cse_var = self._next_tmp("_cse_ord")
                    r_safety = self._check_subscript_safety(r_seq, r_idx)
                    r_idx_code = self._emit_index_for_safety(r_idx, r_safety)
                    ord_fn = "get_ord_unchecked" if r_safety == "inbounds" else "get_ord"
                    last_rep = self._replace_cse_sub(last_conj, r_seq, r_dump, cse_var)
                    self.cse_ord_map[cse_var] = cse_var
                    try:
                        last_code = self._emit_cond_expr(last_rep)
                    finally:
                        self.cse_ord_map.pop(cse_var, None)
                    lines.append(f"{self.indent()}var {cse_var}: Int = {r_seq}.{ord_fn}({r_idx_code})")
                    lines.append(f"{self.indent()}if not ({last_code}):")
                    lines.append(f"{self.indent()}    break")
                    self._add_cond_bounds(last_conj, self.bound_facts, self.var_min_val)
                    self._loop_broke_vars.append(None)
                    try:
                        for s in node.body:
                            lines.append(self.visit_stmt(s))
                    finally:
                        self._loop_broke_vars.pop()
                    self.scopes.pop()
                    self.indent_level -= 1
                    self.licm_expr_map = prev_licm
                    self._restore_bounds(snap)
                    self._invalidate_bounds(body_mutated)
                    return "\n".join(lines)

            lines = [*hoist_w_decls, *pre_licm_lines]
            w_test_pre, test_code = self._capture_pre_stmt(lambda: self._emit_cond_expr(node.test))
            if w_test_pre:
                lines.append(f"{self.indent()}while True:")
                self.indent_level += 1
                self.scopes.append(set())
                lines.extend(f"    {pl}" for pl in w_test_pre)
                lines.append(f"{self.indent()}if not ({test_code}):")
                lines.append(f"{self.indent()}    break")
                self._add_cond_bounds(node.test, self.bound_facts, self.var_min_val)
                self._loop_broke_vars.append(None)
                try:
                    lines.extend(self._emit_stmt_block(node.body))
                finally:
                    self._loop_broke_vars.pop()
                self.scopes.pop()
                self.indent_level -= 1
                self.licm_expr_map = prev_licm
                self._restore_bounds(snap)
                self._invalidate_bounds(body_mutated)
                return "\n".join(lines)
            bs_simd = (
                self.byte_stream_plan.get("simd_loops", {}).get(id(node))
                if (self.byte_stream_plan is not None and isinstance(self.byte_stream_plan.get("simd_loops"), dict))
                else None
            )
            unswitch_uvar: Optional[str] = None
            _unswitch_limit = 240 if self.slice_list_ret_var else 120
            if (
                self.unicode_ptr_vars
                and bs_simd is None
                and not self._in_slow_clone
                and not self.pinned_unicode_kinds
                and not any(isinstance(n, (ast.For, ast.While)) for s in node.body for n in _opt_analysis.fast_walk(s))
                and sum(1 for _ in _opt_analysis.fast_walk(node)) <= _unswitch_limit
            ):
                _u_subs = {
                    n.value.id
                    for s in node.body
                    for n in _opt_analysis.fast_walk(s)
                    if isinstance(n, ast.Subscript)
                    and isinstance(n.value, ast.Name)
                    and n.value.id in self.unicode_ptr_vars
                    and not isinstance(n.slice, ast.Slice)
                }
                _has_bad_call = any(
                    isinstance(n, ast.Call)
                    and not (
                        (
                            isinstance(n.func, ast.Name)
                            and n.func.id in ("ord", "len", "int", "min", "max", "abs")
                        )
                        or (
                            self.slice_list_ret_var is not None
                            and isinstance(n.func, ast.Attribute)
                            and isinstance(n.func.value, ast.Name)
                            and n.func.value.id == self.slice_list_ret_var
                            and n.func.attr == "append"
                        )
                    )
                    for s in node.body
                    for n in _opt_analysis.fast_walk(s)
                )
                _test_uses_u = any(
                    isinstance(n, ast.Subscript)
                    and isinstance(n.value, ast.Name)
                    and n.value.id in self.unicode_ptr_vars
                    for n in _opt_analysis.fast_walk(node.test)
                )
                if len(_u_subs) == 1 and not _has_bad_call and not _test_uses_u:
                    unswitch_uvar = next(iter(_u_subs))

            if unswitch_uvar is not None:
                u_ind = self.indent()
                snap_scopes_u = [set(sc) for sc in self.scopes]
                snap_vt_u = dict(self.var_types)
                snap_u_b = self._snapshot_bounds()
                snap_digs_u = set(self.guarded_ascii_digits)
                w_digs = {v for v in (self.byte_ord_vars | self.unicode_ord_vars) if v not in self.guarded_ascii_digits and _opt_analysis._cond_guards_ascii_digit(node.test, v)}
                for k_val, cond_kw in (
                    (1, f"if _ukind_{unswitch_uvar} == 1:"),
                    (2, f"elif _ukind_{unswitch_uvar} == 2:"),
                    (4, f"elif _ukind_{unswitch_uvar} == 4:"),
                    (None, "else:"),
                ):
                    self.scopes = [set(sc) for sc in snap_scopes_u]
                    self.var_types = dict(snap_vt_u)
                    self._restore_bounds(snap_u_b)
                    self.guarded_ascii_digits = set(snap_digs_u) | w_digs
                    lines.append(f"{u_ind}{cond_kw}")
                    self.indent_level += 1
                    lines.append(f"{self.indent()}while {test_code}:")
                    self.indent_level += 1
                    self.scopes.append(set())
                    self._add_cond_bounds(node.test, self.bound_facts, self.var_min_val)
                    self.pinned_unicode_kinds[unswitch_uvar] = k_val if k_val is not None else 0
                    self._loop_broke_vars.append(None)
                    try:
                        for s in node.body:
                            lines.append(self.visit_stmt(s))
                    finally:
                        self._loop_broke_vars.pop()
                        self.pinned_unicode_kinds.pop(unswitch_uvar, None)
                    self.scopes.pop()
                    self.indent_level -= 2
                self.guarded_ascii_digits -= w_digs
                self.licm_expr_map = prev_licm
                self._restore_bounds(snap)
                self._invalidate_bounds(body_mutated)
                return "\n".join(lines)

            lines.append(f"{self.indent()}while {test_code}:")
            self.indent_level += 1
            self.scopes.append(set())
            self._add_cond_bounds(node.test, self.bound_facts, self.var_min_val)
            if bs_simd is not None and bs_simd["idx_var"] in self.always_nonneg:
                idx_v = bs_simd["idx_var"]
                lim_v = bs_simd["limit_var"]
                sp_v = self.byte_stream_plan["str_param"]  # type: ignore[index]
                bb_v = self.byte_stream_plan["builder_var"]  # type: ignore[index]
                bs_ind = self.indent()
                bs_b0 = self._next_tmp("_bs_b0")
                bs_vec = self._next_tmp("_bs_v")
                bs_msk = self._next_tmp("_bs_m")
                bs_k = self._next_tmp("_bs_k")
                terms = [f"{bs_vec}.eq({b})" for b in bs_simd["eq_bytes"]]
                s_terms = [f"({bs_b0} == UInt8({b}))" for b in bs_simd["eq_bytes"]]
                for lo_b, hi_b in bs_simd["ranges"]:
                    span = hi_b - lo_b
                    terms.append(f"({bs_vec} - {lo_b}).le({span})")
                    if span >= 255:
                        s_terms.append("True")
                    else:
                        s_terms.append(f"(({bs_b0} - UInt8({lo_b})) <= UInt8({span}))")
                mask_expr = " | ".join(terms)
                scalar_trig = " or ".join(s_terms) if s_terms else "False"
                orig_lines_k = []
                orig_lines_32 = []
                if self.origin_plan is not None and bb_v in self.origin_plan.tags:
                    otag, oslot = self.origin_plan.reference(bb_v)
                    orig_lines_k.append(f"{bs_ind}                    {otag} = -1")
                    orig_lines_k.append(f"{bs_ind}                    {oslot} = -1")
                    orig_lines_32.append(f"{bs_ind}            {otag} = -1")
                    orig_lines_32.append(f"{bs_ind}            {oslot} = -1")
                bs_b0_16 = self._next_tmp("_bs_b0_16")
                bs_vec16 = self._next_tmp("_bs_v16")
                bs_msk16 = self._next_tmp("_bs_m16")
                bs_k16 = self._next_tmp("_bs_k16")
                terms16 = [f"{bs_vec16}.eq({b})" for b in bs_simd["eq_bytes"]]
                s_terms16 = [f"({bs_b0_16} == UInt8({b}))" for b in bs_simd["eq_bytes"]]
                for lo_b, hi_b in bs_simd["ranges"]:
                    span = hi_b - lo_b
                    terms16.append(f"({bs_vec16} - {lo_b}).le({span})")
                    if span >= 255:
                        s_terms16.append("True")
                    else:
                        s_terms16.append(f"(({bs_b0_16} - UInt8({lo_b})) <= UInt8({span}))")
                mask_expr16 = " | ".join(terms16)
                scalar_trig16 = " or ".join(s_terms16) if s_terms16 else "False"
                orig_lines_16k = []
                orig_lines_16 = []
                if self.origin_plan is not None and bb_v in self.origin_plan.tags:
                    otag, oslot = self.origin_plan.reference(bb_v)
                    orig_lines_16k.append(f"{bs_ind}                {otag} = -1")
                    orig_lines_16k.append(f"{bs_ind}                {oslot} = -1")
                    orig_lines_16.append(f"{bs_ind}            {otag} = -1")
                    orig_lines_16.append(f"{bs_ind}            {oslot} = -1")
                orig_lines_tail_k = [ln.replace(bs_ind, bs_ind + "    ", 1) for ln in orig_lines_16k]
                orig_lines_tail = [ln.replace(bs_ind, bs_ind + "    ", 1) for ln in orig_lines_16]
                lines.extend([
                    f"{bs_ind}if ({idx_v} + 32) <= {lim_v}:",
                    f"{bs_ind}    var {bs_b0} = {sp_v}._ptr[unsafe_offset={sp_v}._start + {idx_v}]",
                    f"{bs_ind}    if not ({scalar_trig}):",
                    f"{bs_ind}        while ({idx_v} + 32) <= {lim_v}:",
                    f"{bs_ind}            var {bs_vec} = {sp_v}._ptr.unsafe_load[width=32]({sp_v}._start + {idx_v})",
                    f"{bs_ind}            var {bs_msk} = {mask_expr}",
                    f"{bs_ind}            if any({bs_msk}):",
                    f"{bs_ind}                var {bs_k} = _bs_find_first_lane({bs_msk})",
                    f"{bs_ind}                if {bs_k} > 0:",
                    f"{bs_ind}                    {bb_v}.write_simd32_prefix({bs_vec}, {bs_k})",
                    f"{bs_ind}                    {idx_v} += {bs_k}",
                    *orig_lines_k,
                    f"{bs_ind}                break",
                    f"{bs_ind}            {bb_v}.write_simd32_prefix({bs_vec}, 32)",
                    f"{bs_ind}            {idx_v} += 32",
                    *orig_lines_32,
                    f"{bs_ind}        if {idx_v} >= {lim_v}:",
                    f"{bs_ind}            break",
                    f"{bs_ind}else:",
                    f"{bs_ind}    if ({idx_v} + 16) <= {lim_v}:",
                    f"{bs_ind}        var {bs_b0_16} = {sp_v}._ptr[unsafe_offset={sp_v}._start + {idx_v}]",
                    f"{bs_ind}        if not ({scalar_trig16}):",
                    f"{bs_ind}            var {bs_vec16} = {sp_v}._ptr.unsafe_load[width=16]({sp_v}._start + {idx_v})",
                    f"{bs_ind}            var {bs_msk16} = {mask_expr16}",
                    f"{bs_ind}            if any({bs_msk16}):",
                    f"{bs_ind}                var {bs_k16} = _bs_find_first_lane16({bs_msk16})",
                    f"{bs_ind}                if {bs_k16} > 0:",
                    f"{bs_ind}                    {bb_v}.write_simd16_prefix({bs_vec16}, {bs_k16})",
                    f"{bs_ind}                    {idx_v} += {bs_k16}",
                    *orig_lines_tail_k,
                    f"{bs_ind}            else:",
                    f"{bs_ind}                {bb_v}.write_simd16_prefix({bs_vec16}, 16)",
                    f"{bs_ind}                {idx_v} += 16",
                    *orig_lines_tail,
                    f"{bs_ind}                if {idx_v} >= {lim_v}:",
                    f"{bs_ind}                    break",
                    f"{bs_ind}    elif ({idx_v} + 8) <= {lim_v}:",
                    f"{bs_ind}        var _bs8_b0 = {sp_v}._ptr[unsafe_offset={sp_v}._start + {idx_v}]",
                    f"{bs_ind}        if not ({scalar_trig16.replace(bs_b0_16, '_bs8_b0')}):",
                    f"{bs_ind}            var _bs8_v = {sp_v}._ptr.unsafe_load[width=8]({sp_v}._start + {idx_v})",
                    f"{bs_ind}            var _bs8_m = {mask_expr16.replace(bs_vec16, '_bs8_v')}",
                    f"{bs_ind}            if any(_bs8_m):",
                    f"{bs_ind}                var _bs8_k = _bs_find_first_lane8(_bs8_m)",
                    f"{bs_ind}                if _bs8_k > 0:",
                    f"{bs_ind}                    {bb_v}.write_simd8_prefix(_bs8_v, _bs8_k)",
                    f"{bs_ind}                    {idx_v} += _bs8_k",
                    *orig_lines_tail_k,
                    f"{bs_ind}            else:",
                    f"{bs_ind}                {bb_v}.write_simd8_prefix(_bs8_v, 8)",
                    f"{bs_ind}                {idx_v} += 8",
                    *orig_lines_tail,
                    f"{bs_ind}                if {idx_v} >= {lim_v}:",
                    f"{bs_ind}                    break",
                ])
            w_digs = {v for v in (self.byte_ord_vars | self.unicode_ord_vars) if v not in self.guarded_ascii_digits and _opt_analysis._cond_guards_ascii_digit(node.test, v)}
            self.guarded_ascii_digits |= w_digs
            self._loop_broke_vars.append(None)
            try:
                lines.extend(self._emit_stmt_block(node.body))
            finally:
                self._loop_broke_vars.pop()
                self.guarded_ascii_digits -= w_digs
            self.scopes.pop()
            self.indent_level -= 1
            self.licm_expr_map = prev_licm
            self._restore_bounds(snap)
            self._invalidate_bounds(body_mutated)
            return "\n".join(lines)

        elif isinstance(node, ast.Pass):
            return f"{self.indent()}pass"

        elif isinstance(node, ast.Break):
            if self._loop_broke_vars and self._loop_broke_vars[-1] is not None:
                return f"{self.indent()}{self._loop_broke_vars[-1]} = True\n{self.indent()}break"
            return f"{self.indent()}break"

        elif isinstance(node, ast.Continue):
            return f"{self.indent()}continue"

        elif isinstance(node, ast.Expr):
            if (
                self.slice_list_ret_var is not None
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and node.value.func.attr == "append"
                and isinstance(node.value.func.value, ast.Name)
                and node.value.func.value.id == self.slice_list_ret_var
                and len(node.value.args) == 1
                and isinstance(node.value.args[0], ast.Subscript)
                and isinstance(node.value.args[0].value, ast.Name)
                and isinstance(node.value.args[0].slice, ast.Slice)
            ):
                sub_node = node.value.args[0]
                src_p = sub_node.value.id  # type: ignore[attr-defined]
                sl = sub_node.slice  # type: ignore[attr-defined]
                ind = self.indent()
                tb = self._next_tmp("_slb")
                s_code = self.visit_expr(sl.lower) if sl.lower is not None else "0"
                e_code = self.visit_expr(sl.upper) if sl.upper is not None else f"_py_len_{src_p}"
                _eff_ivs = self._effective_int_intervals()
                def _expr_is_nonneg(ex: Optional[ast.expr]) -> bool:
                    if ex is None:
                        return True
                    if isinstance(ex, ast.Constant) and type(ex.value) is int:
                        return ex.value >= 0
                    if isinstance(ex, ast.Name) and (ex.id in self.always_nonneg or self.var_min_val.get(ex.id, -1) >= 0):
                        return True
                    if isinstance(ex, ast.Call) and isinstance(ex.func, ast.Name) and ex.func.id == "len" and not ex.keywords:
                        return True
                    iv = _opt_analysis._eval_int_interval_with_cond_mins(ex, _eff_ivs, self.pure_int_vars, self.var_min_val)
                    return iv is not None and iv[0] is not None and iv[0] >= 0
                _sl_loc = (getattr(sub_node, "lineno", -1), getattr(sub_node, "col_offset", -1))
                exact_bounds = _sl_loc in self.bounded_exact_slices
                nonneg_bounds = exact_bounds or (_sl_loc in self.bounded_nonneg_slices) or (_expr_is_nonneg(sl.lower) and _expr_is_nonneg(sl.upper))
                if exact_bounds:
                    s_bound = s_code
                    e_bound = e_code
                    clamp_lines = ""
                elif nonneg_bounds:
                    tbs = self._next_tmp("_sls")
                    tbe = self._next_tmp("_sle")
                    clamp_lines = (
                        f"{ind}var {tbs} = {s_code}\n"
                        f"{ind}var {tbe} = {e_code}\n"
                        f"{ind}if {tbe} > _py_len_{src_p}:\n"
                        f"{ind}    {tbe} = _py_len_{src_p}\n"
                        f"{ind}if {tbs} > {tbe}:\n"
                        f"{ind}    {tbs} = {tbe}\n"
                    )
                    s_bound, e_bound = tbs, tbe
                else:
                    clamp_lines = f"{ind}var {tb} = _py_slice_clamp({s_code}, {e_code}, _py_len_{src_p})\n"
                    s_bound, e_bound = f"{tb}[0]", f"{tb}[1]"
                srcs, multi, stack_pairs, stride, stack_cap, st_v, hp_v, cnt_v = self._slice_list_meta(self.slice_list_ret_var)
                if src_p in srcs:
                    tbase = self._next_tmp("_slpos")
                    tsw = self._next_tmp("_slsp")
                    sid = srcs.index(src_p)
                    store_st = (
                        f"{ind}    {st_v}[unsafe_offset={tbase}] = {sid}\n{ind}    {st_v}[unsafe_offset={tbase} + 1] = {s_bound}\n{ind}    {st_v}[unsafe_offset={tbase} + 2] = {e_bound}"
                        if multi
                        else f"{ind}    {st_v}[unsafe_offset={tbase}] = {s_bound}\n{ind}    {st_v}[unsafe_offset={tbase} + 1] = {e_bound}"
                    )
                    store_hp = (
                        f"{ind}    {hp_v}.append({sid})\n{ind}    {hp_v}.append({s_bound})\n{ind}    {hp_v}.append({e_bound})"
                        if multi
                        else f"{ind}    {hp_v}.append({s_bound})\n{ind}    {hp_v}.append({e_bound})"
                    )
                    return (
                        f"{clamp_lines}"
                        f"{ind}if {cnt_v} < {stack_pairs}:\n"
                        f"{ind}    var {tbase} = {cnt_v} * {stride}\n"
                        f"{store_st}\n"
                        f"{ind}else:\n"
                        f"{ind}    if {cnt_v} == {stack_pairs}:\n"
                        f"{ind}        {hp_v}.reserve({stack_cap + 64})\n"
                        f"{ind}        for {tsw} in range({stack_cap}):\n"
                        f"{ind}            {hp_v}.append({st_v}[unsafe_offset={tsw}])\n"
                        f"{store_hp}\n"
                        f"{ind}{cnt_v} += 1"
                    )
                ts = self._next_tmp("_subp")
                trc = self._next_tmp("_apprc")
                return (
                    f'{clamp_lines}'
                    f'{ind}var {ts} = external_call["PyUnicode_Substring", PyObjectPtr]({src_p}, {s_bound}, {e_bound})\n'
                    f'{ind}if not {ts}:\n'
                    f'{ind}    external_call["PyErr_Clear", NoneType]()\n'
                    f'{ind}    raise Error("MemoryError")\n'
                    f'{ind}var {trc} = external_call["PyList_Append", c_int]({self.slice_list_ret_var}._obj_ptr, {ts})\n'
                    f'{ind}external_call["Py_DecRef", NoneType]({ts})\n'
                    f'{ind}if {trc} != 0:\n'
                    f'{ind}    external_call["PyErr_Clear", NoneType]()\n'
                    f'{ind}    raise Error("MemoryError")'
                )
            if (
                self.dp_stack_mode
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and node.value.func.attr == "append"
                and isinstance(node.value.func.value, ast.Name)
                and node.value.func.value.id in self.static_tuple_lens
                and len(node.value.args) == 1
                and getattr(self, "_dp_init_ivar", None) is not None
            ):
                ln = node.value.func.value.id
                arg_c = self.visit_expr(node.value.args[0])
                if self.dp_ptr_base is not None and ln in self.dp_ptr_slots:
                    return f"{self.indent()}{ln}[unsafe_offset={self._dp_init_ivar}] = {arg_c}"
                return f"{self.indent()}{ln}[{self._dp_init_ivar}] = {arg_c}"
            if (
                self.stack_reused_lists
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and isinstance(node.value.func.value, ast.Name)
                and node.value.func.value.id in self.stack_reused_lists
            ):
                _rl_v = node.value.func.value.id
                if node.value.func.attr == "append" and len(node.value.args) == 1:
                    _rl_arg = self.visit_expr(node.value.args[0])
                    return f"{self.indent()}_rl_append(_rl_st_{_rl_v}.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_{_rl_v}, _rl_cnt_{_rl_v}, {_rl_arg})"
                if node.value.func.attr == "clear" and len(node.value.args) == 0:
                    ind = self.indent()
                    return (
                        f"{ind}_rl_cnt_{_rl_v} = 0\n"
                        f"{ind}if len(_rl_hp_{_rl_v}) > 0:\n"
                        f"{ind}    _rl_hp_{_rl_v}.clear()"
                    )
            expr_code = self.visit_expr(node.value)
            if isinstance(node.value, ast.Call):
                if isinstance(node.value.func, ast.Attribute) and node.value.func.attr in (
                    "append", "clear", "write", "extend", "reverse", "update"
                ):
                    return f"{self.indent()}{expr_code}"
                return f"{self.indent()}_ = {expr_code}"
            return f"{self.indent()}{expr_code}"

        elif isinstance(node, ast.Delete):
            out_del: List[str] = []
            ind = self.indent()
            for tgt in node.targets:
                if not isinstance(tgt, ast.Subscript) or isinstance(tgt.slice, ast.Slice):
                    raise ASTTranspileError("del is only supported for dict[k] or list[i] subscript deletion")
                recv_n = tgt.value
                recv_name = self._resolve_var_name(recv_n.id) if isinstance(recv_n, ast.Name) else None
                if recv_name and (
                    recv_name in self.param_names
                    or recv_name in self.fixed_stack_lists
                    or recv_name in self.stack_reused_lists
                    or recv_name in self.active_ptr_lens
                ):
                    raise ASTTranspileError("Cannot delete element from parameter or fixed native buffer")
                recv_t = self._infer_expr_mojo_type(recv_n)
                kv = self._parse_dict_mojo_kv(recv_t)
                if kv is not None:
                    d_expr = self.visit_expr(recv_n)
                    kc = self._coerce_dict_key(tgt.slice, kv[0], own=False)
                    pop_fn = "_py_dict_pop_req_str" if kv[0] == "String" else ("_py_dict_pop_req_int" if kv[0] == "Int" else "_py_dict_pop_req")
                    out_del.append(f"{ind}_ = {pop_fn}({d_expr}, {kc})")
                    continue
                if recv_t and recv_t.startswith("List["):
                    idx_t = self._infer_expr_mojo_type(tgt.slice)
                    if idx_t not in ("Int", "Bool"):
                        raise ASTTranspileError("del list[i] index must be int")
                    obj_e = self.visit_expr(recv_n)
                    idx_c = self.visit_expr(tgt.slice)
                    idx_v = f"(1 if {idx_c} else 0)" if idx_t == "Bool" else idx_c
                    out_del.append(f"{ind}_ = _py_list_del({obj_e}, {idx_v})")
                    continue
                raise ASTTranspileError(f"Unsupported del target type '{recv_t}'")
            return "\n".join(out_del)

        else:
            raise ASTTranspileError(f"Unsupported statement type: {type(node).__name__}")

    def visit_expr(self, node: ast.expr) -> str:
        if self.licm_expr_map and isinstance(node, ast.BinOp):
            _licm_hit = self.licm_expr_map.get(ast.dump(node))
            if _licm_hit is not None:
                return _licm_hit
        if not isinstance(node, ast.Constant):
            c_val = _eval_constant_expr(node)
            if c_val is not None:
                if isinstance(c_val, bool):
                    return "True" if c_val else "False"
                return repr(c_val)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return "True" if node.value else "False"
            elif isinstance(node.value, (int, float)):
                return repr(node.value)
            elif isinstance(node.value, str):
                return repr(node.value)
            else:
                raise ASTTranspileError(f"Unsupported constant type: {type(node.value).__name__}")

        elif isinstance(node, ast.Name):
            return self._resolve_var_name(node.id)

        elif isinstance(node, ast.Subscript):
            if isinstance(node.value, ast.Name) and node.value.id in self.active_ptr_lens:
                if isinstance(node.slice, ast.Slice):
                    seq_n = node.value.id
                    ptr_len = self.active_ptr_lens[seq_n]
                    elem_mt = "Float64" if self.var_types.get(seq_n) in ("List[Float64]", "UnsafePointer[Float64, ImmUntrackedOrigin]") else "Int"
                    ind = self.indent()
                    sl = node.slice
                    has_s = "True" if sl.lower is not None else "False"
                    raw_s = self.visit_expr(sl.lower) if sl.lower is not None else "0"
                    has_e = "True" if sl.upper is not None else "False"
                    raw_e = self.visit_expr(sl.upper) if sl.upper is not None else "0"
                    has_st = "True" if sl.step is not None else "False"
                    raw_st = self.visit_expr(sl.step) if sl.step is not None else "1"
                    bnd_v = self._next_tmp("_slb")
                    out_v = self._next_tmp("_slout")
                    k_v = self._next_tmp("_slk")
                    stride_e = self.active_ptr_strides.get(seq_n)
                    idx_expr = f"({bnd_v}[0] + {k_v} * {bnd_v}[1])"
                    off_expr = f"({idx_expr}) * {stride_e}" if stride_e else idx_expr
                    self._pre_stmt_lines.extend([
                        f"{ind}var {bnd_v} = _py_slice_bounds({ptr_len}, {has_s}, {raw_s}, {has_e}, {raw_e}, {has_st}, {raw_st})",
                        f"{ind}var {out_v} = List[{elem_mt}](capacity={bnd_v}[2])",
                        f"{ind}for {k_v} in range({bnd_v}[2]):",
                        f"{ind}    {out_v}.append({seq_n}[unsafe_offset={off_expr}])",
                    ])
                    self._owned_tmps.add(out_v)
                    self.var_types[out_v] = f"List[{elem_mt}]"
                    return out_v
                seq_n = node.value.id
                ptr_len = self.active_ptr_lens[seq_n]
                safety = self._check_subscript_safety(seq_n, node.slice)
                idx = self._emit_index_for_safety(node.slice, safety)
                st_sfx = f" * {self.active_ptr_strides[seq_n]}" if seq_n in self.active_ptr_strides else ""
                if safety == "inbounds":
                    off_s = idx if not st_sfx else f"({idx}){st_sfx}"
                    return f"{seq_n}[unsafe_offset={off_s}]"
                chk_s = (
                    f"_checked_pos_list_index({idx}, {ptr_len})"
                    if safety == "nonneg"
                    else f"_checked_list_index({idx}, {ptr_len})"
                )
                off_s = chk_s if not st_sfx else f"({chk_s}){st_sfx}"
                return f"{seq_n}[unsafe_offset={off_s}]"
            if isinstance(node.value, ast.Name) and node.value.id in self.fixed_stack_lists:
                if isinstance(node.slice, ast.Slice):
                    raise ASTTranspileError("List slicing is not supported in native AST compilation")
                seq_n = node.value.id
                safety = self._check_subscript_safety(seq_n, node.slice)
                idx = self._emit_index_for_safety(node.slice, safety)
                if safety == "inbounds":
                    return f"_fl_ptr(_fl_st_{seq_n}, _fl_hp_{seq_n}, _fl_len_{seq_n})[unsafe_offset={idx}]"
                return f"_fl_get(_fl_st_{seq_n}, _fl_hp_{seq_n}, _fl_len_{seq_n}, {idx})"
            if isinstance(node.value, ast.Name) and node.value.id in self.stack_reused_lists:
                if isinstance(node.slice, ast.Slice):
                    raise ASTTranspileError("List slicing is not supported in native AST compilation")
                seq_n = node.value.id
                safety = self._check_subscript_safety(seq_n, node.slice)
                idx = self._emit_index_for_safety(node.slice, safety)
                ptr_e = f"_rl_ptr(_rl_st_{seq_n}.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_{seq_n}, _rl_cnt_{seq_n})"
                if safety == "inbounds":
                    return f"{ptr_e}[unsafe_offset={idx}]"
                hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                return f"{ptr_e}[unsafe_offset={hlp}({idx}, _rl_cnt_{seq_n})]"
            if isinstance(node.value, ast.Name) and node.value.id in self.static_tuple_lens:
                if isinstance(node.slice, ast.Slice):
                    raise ASTTranspileError("List slicing is not supported in native AST compilation")
                seq_n = node.value.id
                slen = self.dp_bound_code if (self.dp_stack_mode and self.dp_plan is not None and seq_n in self.dp_plan["list_vars"]) else str(self.static_tuple_lens[seq_n])
                safety = self._check_subscript_safety(seq_n, node.slice)
                idx = self._emit_index_for_safety(node.slice, safety)
                u8_sym = self.compact_u8_static_tuples.get(seq_n)
                acc_tgt = u8_sym if u8_sym is not None else seq_n
                use_uoff = (u8_sym is None and self.dp_ptr_base is not None and seq_n in self.dp_ptr_slots)
                if safety == "inbounds":
                    idx_expr = idx
                elif isinstance(node.ctx, ast.Store) and self.dp_stack_mode and self.dp_plan is not None and seq_n in self.dp_plan["list_vars"]:
                    idx_expr = f"_checked_list_assignment_index({idx}, {slen})"
                else:
                    hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                    idx_expr = f"{hlp}({idx}, {slen})"
                raw_acc = f"{acc_tgt}[unsafe_offset={idx_expr}]" if use_uoff else f"{acc_tgt}[{idx_expr}]"
                return f"Int({raw_acc})" if u8_sym is not None else raw_acc
            _sk = self._const_int_expr(node.slice)
            if (
                isinstance(node.ctx, ast.Load)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
                and _sk is not None
                and self._infer_expr_mojo_type(node.value.func.value) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
            ):
                _ca = node.value
                if _ca.func.attr in ("partition", "rpartition") and not _ca.keywords and len(_ca.args) == 1 and -3 <= _sk <= 2:
                    if self._infer_expr_mojo_type(_ca.args[0]) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        _kk = _sk + 3 if _sk < 0 else _sk
                        _s_sl = self._emit_utf8_slice_expr(_ca.func.value)
                        _sep_sl = self._emit_utf8_slice_expr(_ca.args[0])
                        _fe = "True" if _ca.func.attr == "rpartition" else "False"
                        return f"_utf8_partition_elem({_s_sl}, {_sep_sl}, {_kk}, {_fe})"
                if _ca.func.attr in ("split", "rsplit") and _sk in (0, -1):
                    _em = self._try_emit_split_sub_args(_ca, _sk)
                    if _em is not None:
                        _hs, _sep_sl, _mc, _fe, _wl = _em
                        _s_sl = self._emit_utf8_slice_expr(_ca.func.value)
                        return f"_utf8_split_elem({_s_sl}, {_hs}, {_sep_sl}, {_mc}, {_fe}, {_wl})"
            val_t = self._infer_expr_mojo_type(node.value)
            kv = self._parse_dict_mojo_kv(val_t)
            if kv is not None:
                if isinstance(node.slice, ast.Slice):
                    raise ASTTranspileError("Slice is not supported on dict")
                d_km, _ = kv
                d_expr = self.visit_expr(node.value)
                kc = self._coerce_dict_key(node.slice, d_km, own=False)
                get_fn = "_py_dict_get_req_str" if d_km == "String" else ("_py_dict_get_req_int" if d_km == "Int" else "_py_dict_get_req")
                return f"{get_fn}({d_expr}, {kc})"
            val = self.visit_expr(node.value)
            val_type = self.var_types.get(node.value.id) if isinstance(node.value, ast.Name) else None
            if val_type == "_ByteSpan":
                if isinstance(node.slice, ast.Slice):
                    if node.slice.step is not None:
                        raise ASTTranspileError("Stepped slice is not supported on _ByteSpan")
                    start = self.visit_expr(node.slice.lower) if node.slice.lower else "0"
                    end = self.visit_expr(node.slice.upper) if node.slice.upper else f"{val}._len"
                    def _is_nonneg_slice_bound(bnd: Optional[ast.expr]) -> bool:
                        if bnd is None:
                            return True
                        iv = _opt_analysis.eval_int_interval(bnd, self.int_intervals, self.pure_int_vars)
                        if iv is not None and iv[0] >= 0:
                            return True
                        dec = _opt_analysis.decompose_affine_index(bnd)
                        if dec is not None:
                            bv, dv = dec
                            if bv is None:
                                return dv >= 0
                            rbv = self._resolve_var_name(bv)
                            bmin = self.var_min_val.get(rbv, 0 if rbv in self.always_nonneg else None)
                            return bmin is not None and (bmin + dv) >= 0
                        return False
                    if _is_nonneg_slice_bound(node.slice.lower) and _is_nonneg_slice_bound(node.slice.upper):
                        return f"{val}.subspan_nonneg({start}, {end})"
                    return f"{val}.subspan({start}, {end})"
                safety = self._check_subscript_safety(node.value.id, node.slice)  # type: ignore[arg-type]
                idx = self._emit_index_for_safety(node.slice, safety)
                if safety == "inbounds":
                    return f"Int({val}._ptr[unsafe_offset={val}._start + {idx}])"
                return f"{val}.get_ord({idx})"
            if val_type == "_PyUnicodePtr":
                if isinstance(node.slice, ast.Slice):
                    raise ASTTranspileError("Slice expression on unicode pointer requires Python fallback")
                safety = self._check_subscript_safety(node.value.id, node.slice)  # type: ignore[arg-type]
                idx = self._emit_index_for_safety(node.slice, safety)
                return f"_py_chr({self._unicode_read(node.value.id, safety, idx)})"  # type: ignore[attr-defined]
            if val_type == "_PyStr":
                if isinstance(node.slice, ast.Slice):
                    return self._emit_slice_expr(val, node.slice, as_method=True)
                safety = self._check_subscript_safety(node.value.id, node.slice)  # type: ignore[arg-type]
                idx = self._emit_index_for_safety(node.slice, safety)
                if safety == "inbounds":
                    return f"String({val}.get_cp_unchecked({idx}))"
                return f"{val}[{idx}]"
            elif val_type == "String":
                if isinstance(node.slice, ast.Slice):
                    return self._emit_slice_expr(val, node.slice, as_method=False)
                idx = self.visit_expr(node.slice)
                return f"_str_get({val}, {idx})"
            elif val_t and val_t.startswith("Tuple[") and val_t.endswith("]"):
                if isinstance(node.slice, ast.Slice):
                    raise ASTTranspileError("Tuple slicing is not supported in native AST compilation")
                parts_t = [p.strip() for p in val_t[6:-1].split(",")]
                k_idx = self._const_int_expr(node.slice)
                if k_idx is None:
                    raise ASTTranspileError("Tuple indexing with dynamic index requires Python fallback")
                if k_idx < 0:
                    k_idx += len(parts_t)
                if not (0 <= k_idx < len(parts_t)):
                    raise ASTTranspileError("Tuple index out of range requires Python fallback")
                return f"{val}[{k_idx}]"
            else:
                if isinstance(node.slice, ast.Slice):
                    if not (val_t == "_PyListStrView" or (val_t and val_t.startswith("List[") and val_t.endswith("]"))):
                        raise ASTTranspileError("List slicing requires typed list")
                    sl = node.slice
                    has_s = "True" if sl.lower is not None else "False"
                    raw_s = self.visit_expr(sl.lower) if sl.lower is not None else "0"
                    has_e = "True" if sl.upper is not None else "False"
                    raw_e = self.visit_expr(sl.upper) if sl.upper is not None else "0"
                    has_st = "True" if sl.step is not None else "False"
                    raw_st = self.visit_expr(sl.step) if sl.step is not None else "1"
                    ind = self.indent()
                    seq_hold = self._next_tmp("_slseq")
                    bnd_v = self._next_tmp("_slb")
                    out_v = self._next_tmp("_slout")
                    k_v = self._next_tmp("_slk")
                    out_mt = "List[String]" if val_t in ("_PyListStrView", "List[_PyStr]") else val_t
                    raw_elem = "String" if val_t in ("_PyListStrView", "List[_PyStr]") else val_t[5:-1]
                    bind_seq = f"{val}^" if val in self._owned_tmps else (f"{val}.copy()" if val_t != "_PyListStrView" else val)
                    src_ref = val if (isinstance(node.value, ast.Name) and val_t == "_PyListStrView") else seq_hold
                    pre_bind = [] if src_ref == val else [f"{ind}var {seq_hold} = {bind_seq}"]
                    if val_t in ("_PyListStrView", "List[_PyStr]"):
                        item_expr = f"{src_ref}[{bnd_v}[0] + {k_v} * {bnd_v}[1]].to_string()"
                    elif raw_elem == "String" or raw_elem.startswith("List["):
                        item_expr = f"{src_ref}[{bnd_v}[0] + {k_v} * {bnd_v}[1]].copy()"
                    else:
                        item_expr = f"{src_ref}[{bnd_v}[0] + {k_v} * {bnd_v}[1]]"
                    self._pre_stmt_lines.extend([
                        *pre_bind,
                        f"{ind}var {bnd_v} = _py_slice_bounds(len({src_ref}), {has_s}, {raw_s}, {has_e}, {raw_e}, {has_st}, {raw_st})",
                        f"{ind}var {out_v} = {out_mt}(capacity={bnd_v}[2])",
                        f"{ind}for {k_v} in range({bnd_v}[2]):",
                        f"{ind}    {out_v}.append({item_expr})",
                    ])
                    self._owned_tmps.add(out_v)
                    self.var_types[out_v] = out_mt
                    return out_v
                safety = self._check_subscript_safety(node.value.id, node.slice) if isinstance(node.value, ast.Name) else "checked"
                idx = self._emit_index_for_safety(node.slice, safety)
                if safety == "inbounds":
                    if (
                        isinstance(node.ctx, ast.Load)
                        and isinstance(node.value, ast.Name)
                        and node.value.id in self.ro_seqs
                        and val_t in ("List[Float64]", "List[Int]", "List[Bool]")
                    ):
                        return f"{val}.unsafe_ptr()[unsafe_offset={idx}]"
                    return f"{val}[{idx}]"

                helper = "_checked_index"
                if self._is_python_list(node.value):
                    if isinstance(node.ctx, ast.Store):
                        helper = "_checked_list_assignment_index"
                    elif safety == "nonneg":
                        helper = "_checked_pos_list_index"
                    else:
                        helper = "_checked_list_index"
                if not isinstance(node.value, ast.Name) and isinstance(node.ctx, ast.Load) and helper == "_checked_list_index":
                    return f"_py_seq_get({val}, {idx})"
                return f"{val}[{helper}({idx}, len({val}))]"

        elif isinstance(node, ast.List):
            if len(node.elts) == 0:
                return f"{self.ret_mojo_type}()"
            elts: List[str] = []
            for e in node.elts:
                ec = self.visit_expr(e)
                et = self._infer_expr_mojo_type(e)
                if et in ("_PyStr", "_ByteSpan", "_StrView"):
                    ec = f"{ec}.to_string()"
                elif et == "Codepoint":
                    ec = f"String({ec})"
                elts.append(ec)
            return f"[{', '.join(elts)}]"

        elif isinstance(node, ast.BinOp):
            lt_bin = self._infer_expr_mojo_type(node.left)
            rt_bin = self._infer_expr_mojo_type(node.right)
            if isinstance(node.op, ast.Mult):
                if lt_bin in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and rt_bin in ("Int", "Bool"):
                    s_sl = self._emit_utf8_slice_expr(node.left)
                    rc = self.visit_expr(node.right)
                    cnt_c = f"(1 if {rc} else 0)" if rt_bin == "Bool" else rc
                    return f"_py_str_mul({s_sl}, {cnt_c})"
                if rt_bin in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and lt_bin in ("Int", "Bool"):
                    s_sl = self._emit_utf8_slice_expr(node.right)
                    lc = self.visit_expr(node.left)
                    cnt_c = f"(1 if {lc} else 0)" if lt_bin == "Bool" else lc
                    return f"_py_str_mul({s_sl}, {cnt_c})"
                list_rep_pair = None
                if isinstance(node.left, ast.List) and len(node.left.elts) == 1 and rt_bin in ("Int", "Bool"):
                    list_rep_pair = (node.left.elts[0], node.right, rt_bin)
                elif isinstance(node.right, ast.List) and len(node.right.elts) == 1 and lt_bin in ("Int", "Bool"):
                    list_rep_pair = (node.right.elts[0], node.left, lt_bin)
                if list_rep_pair is not None:
                    elt_n, cnt_n, cnt_t = list_rep_pair
                    et_raw = self._infer_expr_mojo_type(elt_n)
                    if et_raw not in ("Int", "Float64", "Bool", "String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported element type '{et_raw}' for list repetition")
                    ec = self.visit_expr(elt_n)
                    if et_raw in ("_PyStr", "_ByteSpan", "_StrView"):
                        ec = f"{ec}.to_string()"
                    elif et_raw == "Codepoint":
                        ec = f"String({ec})"
                    cc = self.visit_expr(cnt_n)
                    cnt_c = f"(1 if {cc} else 0)" if cnt_t == "Bool" else cc
                    return f"_py_list_repeat({ec}, {cnt_c})"
            left = self.visit_expr(node.left)
            right = self.visit_expr(node.right)
            if isinstance(node.op, (ast.BitOr, ast.BitAnd, ast.Sub, ast.BitXor)):
                sk_l = self._parse_set_mojo_k(lt_bin)
                sk_r = self._parse_set_mojo_k(rt_bin)
                if sk_l is not None or sk_r is not None:
                    if sk_l is None or sk_l != sk_r:
                        raise ASTTranspileError("Cross-type or mixed set binary operation requires Python")
                    set_fn = {
                        ast.BitOr: "_py_set_union",
                        ast.BitAnd: "_py_set_inter",
                        ast.Sub: "_py_set_diff",
                        ast.BitXor: "_py_set_symdiff",
                    }[type(node.op)]
                    return f"{set_fn}({left}, {right})"
            if isinstance(node.op, ast.Add) and (
                lt_bin in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
                or rt_bin in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
            ):
                if lt_bin in ("_PyStr", "_ByteSpan", "_StrView"):
                    left = f"{left}.to_string()"
                if rt_bin in ("_PyStr", "_ByteSpan", "_StrView"):
                    right = f"{right}.to_string()"
                return f"_checked_add({left}, {right})"
            if isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
                op_sym = self.visit_op(node.op)
                def _is_dp_sub(e: ast.expr) -> bool:
                    return (
                        self.dp_stack_mode
                        and isinstance(e, ast.Subscript)
                        and isinstance(e.value, ast.Name)
                        and e.value.id in self.static_tuple_lens
                    )
                def _is_dp_int_node(e: ast.expr) -> bool:
                    return _is_dp_sub(e) or _opt_analysis.is_pure_int_expr(e, self.pure_int_vars)
                if (
                    self._proven_safe_int_depth > 0
                    and (_is_dp_sub(node.left) or _is_dp_sub(node.right))
                    and _is_dp_int_node(node.left)
                    and _is_dp_int_node(node.right)
                ):
                    return f"({left} {op_sym} {right})"
                _bin_loc = (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))
                if _bin_loc in self.bounded_safe_binops:
                    return f"({left} {op_sym} {right})"
                _eff_ivs = self._effective_int_intervals()
                _liv = _opt_analysis._eval_int_interval_with_cond_mins(node.left, _eff_ivs, self.pure_int_vars, self.var_min_val)
                _riv = _opt_analysis._eval_int_interval_with_cond_mins(node.right, _eff_ivs, self.pure_int_vars, self.var_min_val)
                if _liv is not None and _riv is not None:
                    if _opt_analysis._eval_int_interval_with_cond_mins(node, _eff_ivs, self.pure_int_vars, self.var_min_val) is not None:
                        return f"({left} {op_sym} {right})"
            if isinstance(node.op, ast.Add):
                return f"_checked_add({left}, {right})"
            elif isinstance(node.op, ast.Sub):
                return f"_checked_sub({left}, {right})"
            elif isinstance(node.op, ast.Mult):
                return f"_checked_mul({left}, {right})"
            elif isinstance(node.op, ast.Div):
                if isinstance(node.right, ast.Constant) and type(node.right.value) in (int, float) and float(node.right.value) != 0.0:
                    _rv = float(node.right.value)
                    _is_pow2 = False
                    if _py_math.isfinite(_rv):
                        _m, _exp = _py_math.frexp(abs(_rv))
                        _is_pow2 = (_m == 0.5 and -1021 <= _exp <= 1023)
                    if _is_pow2:
                        _inv_rv = repr(1.0 / _rv)
                        if _opt_analysis.is_pure_int_expr(node.left, self.pure_int_vars):
                            return f"(Float64({left}) * {_inv_rv})"
                        if self._expr_is_float64(node.left):
                            return f"({left} * {_inv_rv})"
                    else:
                        if _opt_analysis.is_pure_int_expr(node.left, self.pure_int_vars):
                            return f"(Float64({left}) / {repr(_rv)})"
                        if self._expr_is_float64(node.left):
                            return f"({left} / {repr(_rv)})"
                if self.ptr_np_tracking:
                    l_np = self._emit_is_np(node.left)
                    r_np = self._emit_is_np(node.right)
                    if l_np != "False" or r_np != "False":
                        return f"_checked_np_div({left}, {l_np}, {right}, {r_np})"
                return f"_checked_div({left}, {right})"
            elif isinstance(node.op, ast.FloorDiv):
                return f"_checked_floordiv({left}, {right})"
            elif isinstance(node.op, ast.Mod):
                _rc = _opt_analysis._is_exact_int_const(node.right)
                if _rc is not None and _rc > 0:
                    _bin_loc = (getattr(node, "lineno", -1), getattr(node, "col_offset", -1))
                    if _bin_loc in self.bounded_safe_binops:
                        if (_rc & (_rc - 1)) == 0:
                            return f"({left} & {_rc - 1})"
                        return f"({left} % {_rc})"
                    _eff_ivs = self._effective_int_intervals()
                    _liv = _opt_analysis._eval_int_interval_with_cond_mins(node.left, _eff_ivs, self.pure_int_vars, self.var_min_val)
                    if _liv is not None and _liv[0] >= 0:
                        if (_rc & (_rc - 1)) == 0:
                            return f"({left} & {_rc - 1})"
                        return f"({left} % {_rc})"
                return f"_checked_mod({left}, {right})"
            elif isinstance(node.op, ast.Pow):
                return f"_checked_pow({left}, {right})"
            elif isinstance(node.op, ast.LShift):
                return f"_checked_lshift({left}, {right})"
            elif isinstance(node.op, ast.RShift):
                return f"_checked_rshift({left}, {right})"
            elif isinstance(node.op, (ast.BitAnd, ast.BitOr, ast.BitXor)):
                op = self.visit_op(node.op)
                return f"({left} {op} {right})"
            else:
                op = self.visit_op(node.op)
                return f"({left} {op} {right})"

        elif isinstance(node, ast.UnaryOp):
            operand = self.visit_expr(node.operand)
            if isinstance(node.op, ast.Not):
                return f"(not {self._emit_cond_expr(node.operand)})"
            elif isinstance(node.op, ast.USub):
                return f"_checked_neg({operand})"
            elif isinstance(node.op, ast.UAdd):
                return f"(+{operand})"
            elif isinstance(node.op, ast.Invert):
                return f"(~{operand})"
            else:
                raise ASTTranspileError(f"Unsupported unary operator: {type(node.op).__name__}")

        elif isinstance(node, ast.Compare):
            def _is_pystr_sub(n: ast.expr) -> bool:
                return (
                    isinstance(n, ast.Subscript)
                    and isinstance(n.value, ast.Name)
                    and (
                        self.var_types.get(n.value.id) == "_PyStr"
                        or (
                            self.var_types.get(n.value.id) == "_StrView"
                            and (n.value.id in self.dp_ascii_ptrs or n.value.id in self.dp_sv_pystr_map)
                        )
                    )
                    and not isinstance(n.slice, ast.Slice)
                )

            def _is_cp_var(n: ast.expr) -> bool:
                return isinstance(n, ast.Name) and self.var_types.get(n.id) == "Codepoint"

            def _is_cse_ord_var(n: ast.expr) -> bool:
                return isinstance(n, ast.Name) and (n.id in self.cse_ord_map or self.var_types.get(n.id) in ("_UnicodeOrd", "_ByteOrd"))

            def _is_bytespan_sub(n: ast.expr) -> bool:
                return (
                    isinstance(n, ast.Subscript)
                    and isinstance(n.value, ast.Name)
                    and self.var_types.get(n.value.id) == "_ByteSpan"
                    and not isinstance(n.slice, ast.Slice)
                )

            def _is_unicode_sub(n: ast.expr) -> bool:
                return (
                    isinstance(n, ast.Subscript)
                    and isinstance(n.value, ast.Name)
                    and self.var_types.get(n.value.id) == "_PyUnicodePtr"
                    and not isinstance(n.slice, ast.Slice)
                )

            def _is_single_char_const(n: ast.expr) -> bool:
                return isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) == 1

            all_items = [node.left] + list(node.comparators)
            has_char_subj = any(_is_pystr_sub(x) or _is_unicode_sub(x) or _is_bytespan_sub(x) or _is_cp_var(x) or _is_cse_ord_var(x) for x in all_items)
            all_char_compat = all(_is_pystr_sub(x) or _is_unicode_sub(x) or _is_bytespan_sub(x) or _is_cp_var(x) or _is_cse_ord_var(x) or _is_single_char_const(x) for x in all_items)

            if has_char_subj and all_char_compat:
                def _as_ord(n: ast.expr) -> str:
                    if _is_cse_ord_var(n):
                        return n.id  # type: ignore[attr-defined]
                    if _is_unicode_sub(n):
                        vname = n.value.id  # type: ignore[attr-defined]
                        safety = self._check_subscript_safety(vname, n.slice)  # type: ignore[attr-defined]
                        idx_c = self._emit_index_for_safety(n.slice, safety)  # type: ignore[attr-defined]
                        return self._unicode_read(vname, safety, idx_c)
                    if _is_bytespan_sub(n):
                        vname = n.value.id  # type: ignore[attr-defined]
                        safety = self._check_subscript_safety(vname, n.slice)  # type: ignore[attr-defined]
                        idx_c = self._emit_index_for_safety(n.slice, safety)  # type: ignore[attr-defined]
                        if safety == "inbounds":
                            return f"Int({vname}._ptr[unsafe_offset={vname}._start + {idx_c}])"
                        return f"{vname}.get_ord({idx_c})"
                    if _is_pystr_sub(n):
                        vname = n.value.id  # type: ignore[attr-defined]
                        safety = self._check_subscript_safety(vname, n.slice)  # type: ignore[attr-defined]
                        idx_c = self._emit_index_for_safety(n.slice, safety)  # type: ignore[attr-defined]
                        if vname in self.dp_ascii_ptrs:
                            aptr = self.dp_ascii_ptrs[vname]
                            if safety == "inbounds":
                                return f"Int({aptr}[unsafe_offset={idx_c}])"
                            hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                            return f"Int({aptr}[unsafe_offset={hlp}({idx_c}, _len({vname}))])"
                        ord_fn = "get_ord_unchecked" if safety == "inbounds" else "get_ord"
                        _ps_src = self.dp_sv_pystr_map.get(vname, vname)
                        return f"{_ps_src}.{ord_fn}({idx_c})"
                    if _is_cp_var(n):
                        return f"Int({self.visit_expr(n)})"
                    return str(ord(n.value))  # type: ignore[attr-defined]

                parts = [_as_ord(node.left)]
                for op, comparator in zip(node.ops, node.comparators):
                    parts.append(f"{self.visit_cmp_op(op)} {_as_ord(comparator)}")
                return f"({' '.join(parts)})"

            if len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
                def _match_pystr_slice_lit(a: ast.expr, b: ast.expr) -> Optional[str]:
                    if (
                        isinstance(a, ast.Subscript)
                        and isinstance(a.value, ast.Name)
                        and self.var_types.get(a.value.id) in ("_PyStr", "_ByteSpan")
                        and isinstance(a.slice, ast.Slice)
                        and a.slice.step is None
                        and isinstance(b, ast.Constant)
                        and isinstance(b.value, str)
                    ):
                        vname = a.value.id
                        s_c = self.visit_expr(a.slice.lower) if a.slice.lower else "0"
                        e_c = self.visit_expr(a.slice.upper) if a.slice.upper else f"_len({vname})"
                        if self.var_types.get(vname) == "_ByteSpan" and b.value.isascii() and len(b.value) > 0:
                            blen = len(b.value)
                            l_ptr = f"{repr(b.value)}.as_bytes().unsafe_ptr()"
                            _eff_ivs = self._effective_int_intervals()
                            _siv = _opt_analysis._eval_int_interval_with_cond_mins(a.slice.lower, _eff_ivs, self.pure_int_vars, self.var_min_val) if a.slice.lower else (0, 0)
                            _eiv = _opt_analysis._eval_int_interval_with_cond_mins(a.slice.upper, _eff_ivs, self.pure_int_vars, self.var_min_val) if a.slice.upper else (0, 0)
                            if _siv is not None and _siv[0] >= 0 and _eiv is not None and _eiv[0] >= 0:
                                eq_expr = f"{vname}.eq_lit_nonneg({s_c}, {e_c}, {l_ptr}, {blen})"
                            else:
                                eq_expr = f"{vname}.eq_lit({s_c}, {e_c}, {l_ptr}, {blen})"
                        else:
                            eq_expr = f"{vname}.eq_slice({s_c}, {e_c}, String({repr(b.value)}))"
                        return f"(not {eq_expr})" if isinstance(node.ops[0], ast.NotEq) else eq_expr
                    return None

                sl_opt = _match_pystr_slice_lit(node.left, node.comparators[0]) or _match_pystr_slice_lit(node.comparators[0], node.left)
                if sl_opt is not None:
                    return sl_opt

            if len(node.ops) == 1 and isinstance(node.ops[0], (ast.In, ast.NotIn)):
                is_not_in = isinstance(node.ops[0], ast.NotIn)
                lhs_n = node.left
                rhs_n = node.comparators[0]
                lhs_t = self._infer_expr_mojo_type(lhs_n)
                rhs_t = self._infer_expr_mojo_type(rhs_n)

                def _wrap_in_res(expr_s: str) -> str:
                    return f"(not ({expr_s}))" if is_not_in else expr_s

                # 1. String containment: sub in s / sub not in s
                if rhs_t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and lhs_t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                    sp, sbl, _ = self._emit_utf8_span_args(rhs_n)
                    lp, lbl, _ = self._emit_utf8_span_args(lhs_n)
                    return _wrap_in_res(f"_utf8_contains_raw({sp}, {sbl}, {lp}, {lbl})")

                # 2. Range containment: v in range(...)
                if isinstance(rhs_n, ast.Call) and isinstance(rhs_n.func, ast.Name) and rhs_n.func.id == "range" and not rhs_n.keywords and 1 <= len(rhs_n.args) <= 3:
                    for ra in rhs_n.args:
                        if self._infer_expr_mojo_type(ra) == "Float64":
                            raise ASTTranspileError("range() integer step/bounds cannot be float")
                    if len(rhs_n.args) == 1:
                        r_s, r_e, r_st = "0", self.visit_expr(rhs_n.args[0]), "1"
                    elif len(rhs_n.args) == 2:
                        r_s, r_e, r_st = self.visit_expr(rhs_n.args[0]), self.visit_expr(rhs_n.args[1]), "1"
                    else:
                        r_s, r_e, r_st = self.visit_expr(rhs_n.args[0]), self.visit_expr(rhs_n.args[1]), self.visit_expr(rhs_n.args[2])
                    lhs_code = self.visit_expr(lhs_n)
                    if lhs_t == "Int":
                        return _wrap_in_res(f"_py_range_contains_int({lhs_code}, {r_s}, {r_e}, {r_st})")
                    if lhs_t == "Bool":
                        return _wrap_in_res(f"_py_range_contains_int((1 if {lhs_code} else 0), {r_s}, {r_e}, {r_st})")
                    if lhs_t == "Float64":
                        return _wrap_in_res(f"_py_range_contains_float({lhs_code}, {r_s}, {r_e}, {r_st})")
                    raise ASTTranspileError(f"Unsupported range membership operand type '{lhs_t}'")

                # 3. Inline tuple / list / small set literal containment: v in (a, b) / [a, b] / {a, b}
                if isinstance(rhs_n, (ast.Tuple, ast.List)) or (
                    isinstance(rhs_n, ast.Set)
                    and len(rhs_n.elts) <= 8
                    and self._no_pre_stmt_depth == 0
                    and self._parse_set_mojo_k(rhs_t) is not None
                ):
                    if not rhs_n.elts:
                        return "True" if is_not_in else "False"
                    def _is_safe_str_const(elt_n: ast.expr) -> bool:
                        return (
                            isinstance(elt_n, ast.Constant)
                            and isinstance(elt_n.value, str)
                            and not any(0xD800 <= ord(ch_s) <= 0xDFFF for ch_s in elt_n.value)
                        )
                    def _is_pure_inline_elt(elt_n: ast.expr, elt_t: Optional[str]) -> bool:
                        if isinstance(elt_n, ast.Constant):
                            if isinstance(elt_n.value, str) and any(0xD800 <= ord(ch_s) <= 0xDFFF for ch_s in elt_n.value):
                                return False
                            return True
                        if (
                            isinstance(elt_n, ast.UnaryOp)
                            and isinstance(elt_n.op, ast.USub)
                            and isinstance(elt_n.operand, ast.Constant)
                            and type(elt_n.operand.value) is int
                        ):
                            return True
                        if isinstance(elt_n, ast.Name) and elt_t in ("Int", "Bool"):
                            return True
                        return False
                    for elt_chk in rhs_n.elts:
                        if (
                            isinstance(elt_chk, ast.Constant)
                            and isinstance(elt_chk.value, str)
                            and any(0xD800 <= ord(ch_s) <= 0xDFFF for ch_s in elt_chk.value)
                        ):
                            raise ASTTranspileError("Lone surrogate in string literal requires Python fallback")
                    _sv_in = self._emit_strview_chain(lhs_n)
                    if (
                        _sv_in is not None
                        and not isinstance(lhs_n, ast.Name)
                        and all(_is_safe_str_const(elt) for elt in rhs_n.elts)
                    ):
                        ind = self.indent()
                        sv_tmp = self._next_tmp("_in_sv")
                        self._pre_stmt_lines.append(f"{ind}var {sv_tmp} = {_sv_in}")
                        disj_sv = [
                            f"({sv_tmp}).eq_lit({repr(elt.value)}.as_bytes().unsafe_ptr(), {len(elt.value.encode('utf-8'))})"  # type: ignore[union-attr]
                            for elt in rhs_n.elts
                        ]
                        return _wrap_in_res(f"({' or '.join(disj_sv)})")
                    lhs_code = self.visit_expr(lhs_n)
                    ind = self.indent()
                    lv_tmp = self._next_tmp("_in_v")
                    lt_m = lhs_t or "Int"
                    if lt_m == "_PyStr":
                        self._pre_stmt_lines.append(f"{ind}var {lv_tmp}: String = {lhs_code}.to_string()")
                        lt_m = "String"
                    elif lt_m in ("_ByteSpan", "_StrView"):
                        if all(_is_safe_str_const(elt) for elt in rhs_n.elts):
                            disj_bs = []
                            self._pre_stmt_lines.append(f"{ind}var {lv_tmp} = {lhs_code}")
                            for elt in rhs_n.elts:
                                s_v = elt.value  # type: ignore[union-attr]
                                _lptr = f"{repr(s_v)}.as_bytes().unsafe_ptr()"
                                _llen = len(s_v.encode("utf-8"))
                                if lt_m == "_StrView":
                                    disj_bs.append(f"({lv_tmp}).eq_lit({_lptr}, {_llen})")
                                else:
                                    disj_bs.append(f"({lv_tmp}).eq_lit(0, {lv_tmp}._len, {_lptr}, {_llen})")
                            return _wrap_in_res(f"({' or '.join(disj_bs)})")
                        self._pre_stmt_lines.append(f"{ind}var {lv_tmp}: String = {lhs_code}.to_string()")
                        lt_m = "String"
                    elif lt_m == "Codepoint":
                        self._pre_stmt_lines.append(f"{ind}var {lv_tmp}: String = String({lhs_code})")
                        lt_m = "String"
                    elif lt_m in ("Int", "Bool", "String"):
                        bind_l = f"{lhs_code}.copy()" if lt_m == "String" and isinstance(lhs_n, ast.Name) else lhs_code
                        self._pre_stmt_lines.append(f"{ind}var {lv_tmp}: {lt_m} = {bind_l}")
                    else:
                        raise ASTTranspileError("Incompatible subject type in literal membership test")
                    disj = []
                    for elt in rhs_n.elts:
                        et = self._infer_expr_mojo_type(elt)
                        ec = self.visit_expr(elt)
                        if lt_m == "Float64" or et == "Float64":
                            raise ASTTranspileError("Float tuple/list literal membership requires Python NaN identity check")
                        if not _is_pure_inline_elt(elt, et):
                            if self._no_pre_stmt_depth != 0:
                                raise ASTTranspileError("Dynamic container membership inside guarded comparison requires pre-eval context")
                            ev_tmp = self._next_tmp("_in_e")
                            if et in ("_PyStr", "_ByteSpan", "_StrView"):
                                self._pre_stmt_lines.append(f"{ind}var {ev_tmp}: String = ({ec}).to_string()")
                                et_norm = "String"
                            elif et == "Codepoint":
                                self._pre_stmt_lines.append(f"{ind}var {ev_tmp}: String = String({ec})")
                                et_norm = "String"
                            elif et == "String":
                                bind_e = f"{ec}.copy()" if isinstance(elt, ast.Name) else ec
                                self._pre_stmt_lines.append(f"{ind}var {ev_tmp}: String = {bind_e}")
                                et_norm = "String"
                            elif et in ("Int", "Bool"):
                                self._pre_stmt_lines.append(f"{ind}var {ev_tmp}: {et} = {ec}")
                                et_norm = et
                            else:
                                raise ASTTranspileError("Incompatible element type in literal membership test")
                            ec_use, et_use = ev_tmp, et_norm
                        else:
                            if et in ("_PyStr", "_ByteSpan", "_StrView"):
                                ec_use, et_use = f"{ec}.to_string()", "String"
                            elif et == "Codepoint":
                                ec_use, et_use = f"String({ec})", "String"
                            else:
                                ec_use, et_use = ec, et
                        if lt_m == "Bool" and et_use == "Int":
                            disj.append(f"((1 if {lv_tmp} else 0) == {ec_use})")
                        elif lt_m == "Int" and et_use == "Bool":
                            disj.append(f"({lv_tmp} == (1 if {ec_use} else 0))")
                        elif lt_m == et_use:
                            disj.append(f"({lv_tmp} == {ec_use})")
                        else:
                            raise ASTTranspileError("Incompatible element type in literal membership test")
                    return _wrap_in_res(f"({' or '.join(disj)})")

                # 4a. Typed dict/set key membership: k in d / k in d.keys() / k in s
                sk_m = self._parse_set_mojo_k(rhs_t)
                if sk_m is not None:
                    kc = self._coerce_dict_key(lhs_n, sk_m, own=False)
                    rhs_code = self.visit_expr(rhs_n)
                    return _wrap_in_res(f"({kc} in {rhs_code})")
                kv_d = self._parse_dict_mojo_kv(rhs_t)
                if kv_d is not None:
                    d_km, _ = kv_d
                    kc = self._coerce_dict_key(lhs_n, d_km, own=False)
                    rhs_code = self.visit_expr(rhs_n)
                    return _wrap_in_res(f"({kc} in {rhs_code})")
                _d_in_iter = self._analyze_dict_iter(rhs_n)
                if _d_in_iter is not None and _d_in_iter[0] == "keys":
                    kc = self._coerce_dict_key(lhs_n, _d_in_iter[2], own=False)
                    rhs_code = self.visit_expr(_d_in_iter[1])
                    return _wrap_in_res(f"({kc} in {rhs_code})")

                # 4. Typed list / active ptr buffer containment: v in xs
                rhs_name = self._resolve_var_name(rhs_n.id) if isinstance(rhs_n, ast.Name) else None
                if rhs_name and (rhs_name in self.stack_reused_lists or rhs_name in self.unicode_ptr_vars):
                    raise ASTTranspileError("Membership test not supported on internal stack buffer")
                is_ptr = bool(rhs_name and rhs_name in self.active_ptr_lens)
                if rhs_t == "_PyListStrView":
                    if lhs_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError("Incompatible membership operand for list[str]")
                    v_sl = self._emit_utf8_slice_expr(lhs_n)
                    rhs_code = self.visit_expr(rhs_n)
                    return _wrap_in_res(f"_py_list_contains_strview({rhs_code}, {v_sl})")
                if is_ptr or (rhs_t and rhs_t.startswith("List[") and rhs_t.endswith("]")):
                    elem_t = self._iter_elem_mojo_type(rhs_n, rhs_t)
                    lhs_code = self.visit_expr(lhs_n)
                    rhs_code = self.visit_expr(rhs_n)
                    if elem_t == "Int":
                        _in_st_i = self.active_ptr_strides.get(rhs_name) if is_ptr and rhs_name else None
                        if lhs_t == "Int":
                            if is_ptr and _in_st_i:
                                call_s = f"_py_sptr_contains_int({rhs_code}, {self.active_ptr_lens[rhs_name]}, {_in_st_i}, {lhs_code})"
                            else:
                                call_s = f"_py_ptr_contains_int({rhs_code}, {self.active_ptr_lens[rhs_name]}, {lhs_code})" if is_ptr else f"_py_list_contains_int({rhs_code}, {lhs_code})"
                            return _wrap_in_res(call_s)
                        if lhs_t == "Bool":
                            v_c = f"(1 if {lhs_code} else 0)"
                            if is_ptr and _in_st_i:
                                call_s = f"_py_sptr_contains_int({rhs_code}, {self.active_ptr_lens[rhs_name]}, {_in_st_i}, {v_c})"
                            else:
                                call_s = f"_py_ptr_contains_int({rhs_code}, {self.active_ptr_lens[rhs_name]}, {v_c})" if is_ptr else f"_py_list_contains_int({rhs_code}, {v_c})"
                            return _wrap_in_res(call_s)
                        if lhs_t == "Float64" and not is_ptr:
                            return _wrap_in_res(f"_py_list_contains_float_of_int({rhs_code}, {lhs_code})")
                        raise ASTTranspileError("Incompatible membership operand for list[int]")
                    if elem_t == "Float64":
                        _in_st_f = self.active_ptr_strides.get(rhs_name) if is_ptr and rhs_name else None
                        if lhs_t == "Float64":
                            v_c = lhs_code
                        elif lhs_t == "Bool":
                            v_c = f"(1.0 if {lhs_code} else 0.0)"
                        elif lhs_t == "Int":
                            # Guard exact float64 precision range before coercion
                            ind = self.indent()
                            iv_t = self._next_tmp("_in_iv")
                            self._pre_stmt_lines.append(f"{ind}var {iv_t}: Int = {lhs_code}")
                            self._pre_stmt_lines.append(f"{ind}if {iv_t} > 9007199254740992 or {iv_t} < -9007199254740992:")
                            self._pre_stmt_lines.append(f'{ind}    _ = _raise_math_err("HOTLOOP_PYTHON_SEMANTICS: large int float equality requires Python")')
                            v_c = f"Float64({iv_t})"
                        else:
                            raise ASTTranspileError("Incompatible membership operand for list[float]")
                        if is_ptr and _in_st_f:
                            call_s = f"_py_sptr_contains_float({rhs_code}, {self.active_ptr_lens[rhs_name]}, {_in_st_f}, {v_c})"
                        else:
                            call_s = f"_py_ptr_contains_float({rhs_code}, {self.active_ptr_lens[rhs_name]}, {v_c})" if is_ptr else f"_py_list_contains_float({rhs_code}, {v_c})"
                        return _wrap_in_res(call_s)
                    if elem_t == "Bool":
                        if lhs_t not in ("Int", "Bool"):
                            raise ASTTranspileError("Incompatible membership operand for list[bool]")
                        v_c = f"(1 if {lhs_code} else 0)" if lhs_t == "Bool" else lhs_code
                        return _wrap_in_res(f"_py_list_contains_bool({rhs_code}, {v_c})")
                    if elem_t in ("String", "_PyStr"):
                        if lhs_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                            raise ASTTranspileError("Incompatible membership operand for list[str]")
                        v_c = f"String({lhs_code})" if lhs_t == "Codepoint" else (f"{lhs_code}.to_string()" if lhs_t in ("_PyStr", "_ByteSpan", "_StrView") else lhs_code)
                        helper_nm = "_py_list_contains_pystr" if elem_t == "_PyStr" else "_py_list_contains_str"
                        return _wrap_in_res(f"{helper_nm}({rhs_code}, {v_c})")
                    raise ASTTranspileError(f"Unsupported element type '{elem_t}' in membership test")

                raise ASTTranspileError("Unsupported 'in' / 'not in' membership target")

            if len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq, ast.LtE, ast.Lt, ast.GtE, ast.Gt)):
                lt_set_cmp = self._infer_expr_mojo_type(node.left)
                rt_set_cmp = self._infer_expr_mojo_type(node.comparators[0])
                sk_l = self._parse_set_mojo_k(lt_set_cmp)
                sk_r = self._parse_set_mojo_k(rt_set_cmp)
                if sk_l is not None or sk_r is not None:
                    if sk_l != sk_r:
                        raise ASTTranspileError("Cross-type or mixed set comparison requires Python")
                    sc_l = self.visit_expr(node.left)
                    sc_r = self.visit_expr(node.comparators[0])
                    op0 = node.ops[0]
                    if isinstance(op0, ast.Eq):
                        return f"_py_dict_eq({sc_l}, {sc_r})"
                    if isinstance(op0, ast.NotEq):
                        return f"(not _py_dict_eq({sc_l}, {sc_r}))"
                    if isinstance(op0, ast.LtE):
                        return f"_py_set_issubset({sc_l}, {sc_r})"
                    if isinstance(op0, ast.Lt):
                        return f"(len({sc_l}) < len({sc_r}) and _py_set_issubset({sc_l}, {sc_r}))"
                    if isinstance(op0, ast.GtE):
                        return f"_py_set_issubset({sc_r}, {sc_l})"
                    return f"(len({sc_r}) < len({sc_l}) and _py_set_issubset({sc_r}, {sc_l}))"

            if len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
                is_neq_c = isinstance(node.ops[0], ast.NotEq)
                # 1. Zero-alloc case-folded StrView equality (lvl == "ERR" / s.upper() == "ERR")
                for _ca, _cb in ((node.left, node.comparators[0]), (node.comparators[0], node.left)):
                    if isinstance(_cb, ast.Constant) and isinstance(_cb.value, str):
                        _lit_b = _cb.value.encode("utf-8")
                        _lit_ptr = f"{repr(_cb.value)}.as_bytes().unsafe_ptr()"
                        if isinstance(_ca, ast.Name) and _ca.id in self.case_strview_vars:
                            _to_up = "True" if self.case_strview_vars[_ca.id] else "False"
                            _ceq = f"_utf8_ascii_case_eq_lit({_ca.id}.as_slice(), {_to_up}, {_lit_ptr}, {len(_lit_b)})"
                            return f"(not {_ceq})" if is_neq_c else _ceq
                        if (
                            isinstance(_ca, ast.Call)
                            and isinstance(_ca.func, ast.Attribute)
                            and _ca.func.attr in ("upper", "lower")
                            and not _ca.keywords
                            and not _ca.args
                        ):
                            _sv_c = self._emit_strview_chain(_ca.func.value)
                            if _sv_c is not None:
                                _to_up = "True" if _ca.func.attr == "upper" else "False"
                                _ceq = f"_utf8_ascii_case_eq_lit({_sv_c}.as_slice(), {_to_up}, {_lit_ptr}, {len(_lit_b)})"
                                return f"(not {_ceq})" if is_neq_c else _ceq
                # 2. Zero-alloc _StrView == lit / _StrView == str
                for _ca, _cb in ((node.left, node.comparators[0]), (node.comparators[0], node.left)):
                    _sv_e = self._emit_strview_chain(_ca)
                    if _sv_e is not None:
                        if isinstance(_cb, ast.Constant) and isinstance(_cb.value, str):
                            _lb = len(_cb.value.encode("utf-8"))
                            _ceq = f"({_sv_e}).eq_lit({repr(_cb.value)}.as_bytes().unsafe_ptr(), {_lb})"
                            return f"(not {_ceq})" if is_neq_c else _ceq
                        _cb_t = self._infer_expr_mojo_type(_cb)
                        if _cb_t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                            _ceq = f"({_sv_e}).eq_slice({self._emit_utf8_slice_expr(_cb)})"
                            return f"(not {_ceq})" if is_neq_c else _ceq

                lt_cmp = self._infer_expr_mojo_type(node.left)
                rt_cmp = self._infer_expr_mojo_type(node.comparators[0])
                kv_l = self._parse_dict_mojo_kv(lt_cmp)
                kv_r = self._parse_dict_mojo_kv(rt_cmp)
                if kv_l is not None or kv_r is not None:
                    if kv_l != kv_r:
                        raise ASTTranspileError("Cross-type dict comparison requires Python")
                    dc_l = self.visit_expr(node.left)
                    dc_r = self.visit_expr(node.comparators[0])
                    eq_s = f"_py_dict_eq({dc_l}, {dc_r})"
                    return f"(not {eq_s})" if isinstance(node.ops[0], ast.NotEq) else eq_s

            if len(node.ops) > 1 and all(
                isinstance(o, (ast.Eq, ast.NotEq, ast.LtE, ast.Lt, ast.GtE, ast.Gt))
                for o in node.ops
            ):
                cmp_nodes = [node.left, *node.comparators]
                cmp_sks = [self._parse_set_mojo_k(self._infer_expr_mojo_type(cn)) for cn in cmp_nodes]
                if any(sk is not None for sk in cmp_sks):
                    if any(sk is None or sk != cmp_sks[0] for sk in cmp_sks):
                        raise ASTTranspileError("Cross-type or mixed set comparison requires Python")
                    if any(not isinstance(m, ast.Name) for m in node.comparators[:-1]):
                        raise ASTTranspileError("Complex chained set comparison requires Python")
                    s_parts: List[str] = []
                    self._no_pre_stmt_depth += 1
                    try:
                        cur_s = self.visit_expr(node.left)
                        for op_c, nxt_n in zip(node.ops, node.comparators):
                            nxt_s = self.visit_expr(nxt_n)
                            if isinstance(op_c, ast.Eq):
                                s_parts.append(f"_py_dict_eq({cur_s}, {nxt_s})")
                            elif isinstance(op_c, ast.NotEq):
                                s_parts.append(f"(not _py_dict_eq({cur_s}, {nxt_s}))")
                            elif isinstance(op_c, ast.LtE):
                                s_parts.append(f"_py_set_issubset({cur_s}, {nxt_s})")
                            elif isinstance(op_c, ast.Lt):
                                s_parts.append(f"(len({cur_s}) < len({nxt_s}) and _py_set_issubset({cur_s}, {nxt_s}))")
                            elif isinstance(op_c, ast.GtE):
                                s_parts.append(f"_py_set_issubset({nxt_s}, {cur_s})")
                            else:
                                s_parts.append(f"(len({nxt_s}) < len({cur_s}) and _py_set_issubset({nxt_s}, {cur_s}))")
                            cur_s = nxt_s
                    finally:
                        self._no_pre_stmt_depth -= 1
                    return f"({' and '.join(s_parts)})"

            if (
                len(node.ops) == 2
                and isinstance(node.comparators[0], ast.Name)
                and (
                    (isinstance(node.ops[0], ast.LtE) and isinstance(node.ops[1], ast.LtE))
                    or (isinstance(node.ops[0], ast.GtE) and isinstance(node.ops[1], ast.GtE))
                )
            ):
                _mid = node.comparators[0]
                _mid_r = self._resolve_var_name(_mid.id)
                _mid_t = self.var_types.get(_mid_r)
                if _mid_t in ("Int", "_ByteOrd", "_UnicodeOrd") or _mid_r in self.cse_ord_map:
                    _allow_c = _mid_r in self.cse_ord_map or _mid_t in ("_ByteOrd", "_UnicodeOrd")
                    _c0 = self._const_int_or_char_ord(node.left, _allow_c)
                    _c1 = self._const_int_or_char_ord(node.comparators[1], _allow_c)
                    if _c0 is not None and _c1 is not None:
                        _lo, _hi = (_c0, _c1) if isinstance(node.ops[0], ast.LtE) else (_c1, _c0)
                        if 0 <= (_hi - _lo) <= 9223372036854775807:
                            return self._emit_uint64_range_check(_mid_r, _lo, _hi)

            def _cmp_expr(n: ast.expr) -> str:
                if isinstance(n, ast.Name) and self.var_types.get(n.id) in ("_PyStr", "_StrView", "_ByteSpan"):
                    return f"{n.id}.to_string()"
                return self.visit_expr(n)

            parts = [_cmp_expr(node.left)]
            if len(node.ops) <= 1:
                parts.append(f"{self.visit_cmp_op(node.ops[0])} {_cmp_expr(node.comparators[0])}")
            else:
                self._no_pre_stmt_depth += 1
                try:
                    for op, comparator in zip(node.ops, node.comparators):
                        parts.append(f"{self.visit_cmp_op(op)} {_cmp_expr(comparator)}")
                finally:
                    self._no_pre_stmt_depth -= 1
            return f"({' '.join(parts)})"

        elif isinstance(node, ast.BoolOp):
            is_and = isinstance(node.op, ast.And)
            snap = self._snapshot_bounds()
            values = []
            pre_chunks: List[List[str]] = []
            try:
                for idx_v, v in enumerate(node.values):
                    if idx_v == 0:
                        values.append(self._emit_cond_expr(v))
                        pre_chunks.append([])
                    else:
                        p_k, c_k = self._capture_pre_stmt(lambda v=v: self._emit_cond_expr(v))
                        values.append(c_k)
                        pre_chunks.append(p_k)
                    if is_and:
                        self._add_cond_bounds(v, self.bound_facts, self.var_min_val)
                    else:
                        self._add_neg_cond_bounds(v, self.bound_facts, self.var_min_val)
            finally:
                self._restore_bounds(snap)
            if not any(pre_chunks):
                if is_and:
                    folded_nodes: List[ast.expr] = []
                    folded_vals: List[str] = []
                    idx_f = 0
                    nv = len(node.values)
                    while idx_f < nv:
                        if idx_f + 1 < nv:
                            b1 = self._extract_pure_int_range_bound(node.values[idx_f])
                            b2 = self._extract_pure_int_range_bound(node.values[idx_f + 1])
                            if b1 is not None and b2 is not None and b1[0] == b2[0] and b1[1] != b2[1]:
                                lo = b1[2] if b1[1] == "ge" else b2[2]
                                hi = b2[2] if b1[1] == "ge" else b1[2]
                                if 0 <= (hi - lo) <= 9223372036854775807:
                                    folded_vals.append(self._emit_uint64_range_check(b1[0], lo, hi))
                                    folded_nodes.append(ast.Compare(left=ast.Name(id=b1[0], ctx=ast.Load()), ops=[ast.LtE()], comparators=[ast.Constant(value=hi)]))
                                    idx_f += 2
                                    continue
                        folded_vals.append(values[idx_f])
                        folded_nodes.append(node.values[idx_f])
                        idx_f += 1
                    values = folded_vals
                    if len(values) == 1:
                        return values[0]
                    return f"({' and '.join(values)})"
                use_bitwise_or = (
                    len(values) >= 2
                    and all(self._infer_expr_mojo_type(vn) == "Bool" and self._is_pure_scalar_cmp_or_bool(vn) for vn in node.values)
                    and self._same_pure_compare_subject(node.values)
                )
                if use_bitwise_or:
                    wrapped = [v if (v.startswith("(") and v.endswith(")")) else f"({v})" for v in values]
                    return f"({' | '.join(wrapped)})"
                return f"({' or '.join(values)})"
            all_bool = all(self._infer_expr_mojo_type(v) == "Bool" for v in node.values)
            bo_v = self._next_tmp("_bo")
            ind = self.indent()
            if all_bool:
                self._pre_stmt_lines.append(f"{ind}var {bo_v}: Bool = {values[0]}")
            else:
                self._pre_stmt_lines.append(f"{ind}var {bo_v} = {values[0]}")
            for p_k, c_k in zip(pre_chunks[1:], values[1:]):
                cond_test = bo_v if all_bool else f"_py_bool({bo_v})"
                branch = cond_test if is_and else f"not {cond_test}"
                self._pre_stmt_lines.append(f"{ind}if {branch}:")
                for pl in p_k:
                    self._pre_stmt_lines.append(f"    {pl}")
                self._pre_stmt_lines.append(f"{ind}    {bo_v} = {c_k}")
            self.var_types[bo_v] = "Bool" if all_bool else (self._infer_expr_mojo_type(node.values[0]) or "Bool")
            return bo_v

        elif isinstance(node, ast.IfExp):
            res_t = self._infer_expr_mojo_type(node)
            if res_t is None:
                res_t = "Int"
            bt = self._infer_expr_mojo_type(node.body)
            et = self._infer_expr_mojo_type(node.orelse)
            if res_t in ("_PyStr", "_ByteSpan", "_StrView") and bt != et:
                res_t = "String"
            cond_c = self._emit_cond_expr(node.test)
            snap = self._snapshot_bounds()
            try:
                self._add_cond_bounds(node.test, self.bound_facts, self.var_min_val)
                self.indent_level += 1
                try:
                    pre_b, code_b = self._capture_pre_stmt(lambda: self.visit_expr(node.body))
                finally:
                    self.indent_level -= 1
            finally:
                self._restore_bounds(snap)
            snap_e = self._snapshot_bounds()
            try:
                self._add_neg_cond_bounds(node.test, self.bound_facts, self.var_min_val)
                self.indent_level += 1
                try:
                    pre_e, code_e = self._capture_pre_stmt(lambda: self.visit_expr(node.orelse))
                finally:
                    self.indent_level -= 1
            finally:
                self._restore_bounds(snap_e)
            cb = self._coerce_typed_val(code_b, bt, res_t)
            ce = self._coerce_typed_val(code_e, et, res_t)
            is_owned_t = res_t == "String" or res_t.startswith(("List[", "Dict["))
            if (
                not pre_b
                and not pre_e
                and res_t in ("Int", "Float64", "Bool")
                and isinstance(node.body, (ast.Constant, ast.Name))
                and isinstance(node.orelse, (ast.Constant, ast.Name))
            ):
                return f"({cb} if {cond_c} else {ce})"
            if code_b in self._owned_tmps and cb == code_b:
                cb = f"{cb}^"
            elif is_owned_t and isinstance(node.body, ast.Name) and cb == code_b:
                cb = f"{cb}.copy()"
            if code_e in self._owned_tmps and ce == code_e:
                ce = f"{ce}^"
            elif is_owned_t and isinstance(node.orelse, ast.Name) and ce == code_e:
                ce = f"{ce}.copy()"
            if_v = self._next_tmp("_ifexp")
            ind = self.indent()
            self._pre_stmt_lines.append(f"{ind}var {if_v}: {res_t}")
            self._pre_stmt_lines.append(f"{ind}if {cond_c}:")
            self._pre_stmt_lines.extend(pre_b)
            self._pre_stmt_lines.append(f"{ind}    {if_v} = {cb}")
            self._pre_stmt_lines.append(f"{ind}else:")
            self._pre_stmt_lines.extend(pre_e)
            self._pre_stmt_lines.append(f"{ind}    {if_v} = {ce}")
            if is_owned_t:
                self._owned_tmps.add(if_v)
            self.var_types[if_v] = res_t
            return if_v

        elif isinstance(node, ast.ListComp):
            lc_mt = self._infer_expr_mojo_type(node)
            if not (lc_mt and lc_mt.startswith("List[") and lc_mt.endswith("]")):
                raise ASTTranspileError("Unable to infer typed element representation for list comprehension")
            elt_t = lc_mt[5:-1]
            return self._emit_iter_lowered("listcomp", node.generators, node.elt, acc_type=elt_t)

        elif isinstance(node, ast.Set):
            st = self._infer_expr_mojo_type(node)
            sk = self._parse_set_mojo_k(st)
            if sk is None:
                raise ASTTranspileError("Unsupported element type for set literal (only non-escaping set[int] and set[str] are supported)")
            for e_n in node.elts:
                if (
                    isinstance(e_n, ast.Constant)
                    and isinstance(e_n.value, str)
                    and any(0xD800 <= ord(ch_s) <= 0xDFFF for ch_s in e_n.value)
                ):
                    raise ASTTranspileError("Lone surrogate in set string literal requires Python fallback")
            ind = self.indent()
            sv = self._next_tmp("_set_lit")
            self._pre_stmt_lines.append(f"{ind}var {sv}: Dict[{sk}, UInt8] = Dict[{sk}, UInt8]()")
            for e_n in node.elts:
                kc = self._coerce_dict_key(e_n, sk)
                self._pre_stmt_lines.append(f"{ind}{sv}[{kc}] = 1")
            self._owned_tmps.add(sv)
            self.var_types[sv] = f"Set[{sk}]"
            return sv

        elif isinstance(node, ast.SetComp):
            st_t = self._infer_expr_mojo_type(node)
            if not st_t or self._parse_set_mojo_k(st_t) is None:
                raise ASTTranspileError("Unable to infer typed set representation for set comprehension")
            for sub_c in _opt_analysis.fast_walk(node):
                if (
                    isinstance(sub_c, ast.Constant)
                    and isinstance(sub_c.value, str)
                    and any(0xD800 <= ord(ch_s) <= 0xDFFF for ch_s in sub_c.value)
                ):
                    raise ASTTranspileError("Lone surrogate in set comprehension string requires Python fallback")
            return self._emit_iter_lowered("set_from_iter", node.generators, node.elt, acc_type=st_t)

        elif isinstance(node, ast.Tuple):
            if not node.elts:
                raise ASTTranspileError("Empty tuple literal is not supported in native AST compilation")
            tp_parts: List[str] = []
            tp_types: List[str] = []
            for el in node.elts:
                emt = self._infer_expr_mojo_type(el)
                ec = self.visit_expr(el)
                nmt = self._normalize_list_elem_type(emt)
                if nmt not in ("Int", "Float64", "Bool", "String"):
                    raise ASTTranspileError(f"Unsupported tuple element type '{emt}'")
                cb = self._coerce_typed_val(ec, emt, nmt)
                if ec in self._owned_tmps and cb == ec:
                    cb = f"{cb}^"
                elif nmt == "String" and isinstance(el, ast.Name) and emt == "String":
                    cb = f"{cb}.copy()"
                tp_parts.append(cb)
                tp_types.append(nmt)
            tp_v = self._next_tmp("_tup")
            self._pre_stmt_lines.append(f"{self.indent()}var {tp_v}: Tuple[{', '.join(tp_types)}] = ({', '.join(tp_parts)})")
            self.var_types[tp_v] = f"Tuple[{', '.join(tp_types)}]"
            return tp_v

        elif isinstance(node, ast.Dict):
            dt = self._infer_expr_mojo_type(node)
            kv = self._parse_dict_mojo_kv(dt)
            if kv is None:
                raise ASTTranspileError("Empty or untyped dict literal requires type annotation (e.g. d: dict[str, int] = {})")
            for sub_c in (*node.keys, *node.values):
                if (
                    isinstance(sub_c, ast.Constant)
                    and isinstance(sub_c.value, str)
                    and any(0xD800 <= ord(ch_s) <= 0xDFFF for ch_s in sub_c.value)
                ):
                    raise ASTTranspileError("Lone surrogate in dict literal requires Python fallback")
            d_km, d_vm = kv
            ind = self.indent()
            dv = self._next_tmp("_dict_lit")
            self._pre_stmt_lines.append(f"{ind}var {dv}: {dt} = {dt}()")
            for k_n, v_n in zip(node.keys, node.values):
                if k_n is None:
                    raise ASTTranspileError("Dict unpacking ** is not supported in native AST compilation")
                kc = self._coerce_dict_key(k_n, d_km)
                vt = self._infer_expr_mojo_type(v_n)
                vc = self.visit_expr(v_n)
                vb = self._coerce_typed_val(vc, vt, d_vm)
                if vc in self._owned_tmps and vb == vc:
                    vb = f"{vb}^"
                elif d_vm == "String" and isinstance(v_n, ast.Name) and vt == "String":
                    vb = f"{vb}.copy()"
                self._pre_stmt_lines.append(f"{ind}{dv}[{kc}] = {vb}")
            self._owned_tmps.add(dv)
            self.var_types[dv] = dt  # type: ignore[assignment]
            return dv

        elif isinstance(node, ast.DictComp):
            dt = self._infer_expr_mojo_type(node)
            if not dt or self._parse_dict_mojo_kv(dt) is None:
                raise ASTTranspileError("Unable to infer typed dict representation for dict comprehension")
            return self._emit_iter_lowered("dictcomp", node.generators, node.key, acc_type=dt, val_node=node.value)

        elif isinstance(node, ast.Call):
            # Only literal str.join consumes _want_direct_pystr directly; never leak into call args or other receivers.
            _call_want_direct_pystr = self._want_direct_pystr and self._is_direct_bytebuf_expr(node)
            self._want_direct_pystr = False
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
                if fn_name in ("any", "all"):
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError(f"{fn_name}() expects a single positional iterable argument")
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.GeneratorExp):
                        return self._emit_iter_lowered(fn_name, arg0.generators, arg0.elt)
                    v_el = self._next_tmp("_it_el")
                    comp = ast.comprehension(target=ast.Name(id=v_el, ctx=ast.Store()), iter=arg0, ifs=[], is_async=0)
                    return self._emit_iter_lowered(fn_name, [comp], ast.Name(id=v_el, ctx=ast.Load()))
                if fn_name == "sum":
                    if node.keywords or not (1 <= len(node.args) <= 2):
                        raise ASTTranspileError("sum() expects 1 or 2 positional arguments")
                    arg0 = node.args[0]
                    start_arg = node.args[1] if len(node.args) == 2 else None
                    sum_t = self._infer_expr_mojo_type(node) or "Int"
                    if isinstance(arg0, ast.GeneratorExp):
                        return self._emit_iter_lowered("sum", arg0.generators, arg0.elt, start_arg=start_arg, acc_type=sum_t, call_node=node)
                    v_el = self._next_tmp("_sum_el")
                    comp = ast.comprehension(target=ast.Name(id=v_el, ctx=ast.Store()), iter=arg0, ifs=[], is_async=0)
                    return self._emit_iter_lowered("sum", [comp], ast.Name(id=v_el, ctx=ast.Load()), start_arg=start_arg, acc_type=sum_t, call_node=node)
                if fn_name in ("min", "max"):
                    if len(node.args) == 0:
                        raise ASTTranspileError(f"{fn_name}() expected at least 1 argument")
                    def_arg: Optional[ast.expr] = None
                    key_arg: Optional[ast.expr] = None
                    for kw in node.keywords:
                        if kw.arg == "default" and def_arg is None:
                            def_arg = kw.value
                        elif kw.arg == "key" and key_arg is None:
                            key_arg = kw.value
                        else:
                            raise ASTTranspileError(f"Unsupported keyword argument in {fn_name}()")
                    if len(node.args) >= 2:
                        if def_arg is not None:
                            raise ASTTranspileError(f"Cannot specify a default for {fn_name}() with multiple positional arguments")
                        mm_t = self._infer_expr_mojo_type(node) or "Int"
                        if mm_t not in ("Int", "Float64", "Bool", "String"):
                            raise ASTTranspileError(f"Unsupported {fn_name}() operand type '{mm_t}'")
                        ind_m = self.indent()
                        raw_vals = [self.visit_expr(a) for a in node.args]
                        raw_ts = [self._infer_expr_mojo_type(a) for a in node.args]
                        best_v = self._next_tmp(f"_{fn_name}_r")
                        op_sym = "<" if fn_name == "min" else ">"
                        val0 = self._coerce_typed_val(raw_vals[0], raw_ts[0], mm_t)
                        b0 = f"{val0}^" if (raw_vals[0] in self._owned_tmps and val0 == raw_vals[0]) else (f"{val0}.copy()" if (mm_t == "String" and isinstance(node.args[0], ast.Name) and raw_ts[0] == "String") else val0)
                        self._pre_stmt_lines.append(f"{ind_m}var {best_v}: {mm_t} = {b0}")
                        track_np_mm = bool(self.ptr_np_tracking and key_arg is None and mm_t in ("Int", "Float64", "Bool"))
                        best_np_v = ""
                        arg_np_exprs: List[str] = []
                        if track_np_mm:
                            arg_np_exprs = [self._emit_is_np(a) for a in node.args]
                            if any(e != "False" for e in arg_np_exprs):
                                best_np_v = self._next_tmp(f"_{fn_name}_np")
                                self._pre_stmt_lines.append(f"{ind_m}var {best_np_v}: Bool = {arg_np_exprs[0]}")
                                self.ptr_np_call_exprs[id(node)] = best_np_v
                            else:
                                track_np_mm = False
                        if mm_t == "String":
                            self._owned_tmps.add(best_v)
                        self.var_types[best_v] = mm_t
                        best_kv = ""
                        key_t = ""
                        if key_arg is not None:
                            best_kv = self._next_tmp(f"_{fn_name}_bk")
                            kp, k0, kt_inf = self._eval_minmax_key(key_arg, best_v, mm_t)
                            self._pre_stmt_lines.extend(kp)
                            key_t = kt_inf if kt_inf in ("Int", "Float64", "Bool", "String") else "Int"
                            k0b = f"{k0}^" if k0 in self._owned_tmps else k0
                            self._pre_stmt_lines.append(f"{ind_m}var {best_kv}: {key_t} = {k0b}")
                        for a_idx, (a_n, a_raw, a_rt) in enumerate(zip(node.args[1:], raw_vals[1:], raw_ts[1:]), start=1):
                            cand_v = self._next_tmp(f"_{fn_name}_c")
                            vc = self._coerce_typed_val(a_raw, a_rt, mm_t)
                            cb = f"{vc}^" if (a_raw in self._owned_tmps and vc == a_raw) else (f"{vc}.copy()" if (mm_t == "String" and isinstance(a_n, ast.Name) and a_rt == "String") else vc)
                            self._pre_stmt_lines.append(f"{ind_m}var {cand_v}: {mm_t} = {cb}")
                            mv_m = "^" if mm_t == "String" else ""
                            if key_arg is not None:
                                kp, kc, _ = self._eval_minmax_key(key_arg, cand_v, mm_t)
                                self._pre_stmt_lines.extend(kp)
                                ck_v = self._next_tmp(f"_{fn_name}_ck")
                                kcb = f"{kc}^" if kc in self._owned_tmps else kc
                                self._pre_stmt_lines.append(f"{ind_m}var {ck_v}: {key_t} = {kcb}")
                                mv_km = "^" if key_t == "String" else ""
                                cmp_s = self._cmp_lt_gt(ck_v, best_kv, op_sym, key_t)
                                self._pre_stmt_lines.append(f"{ind_m}if {cmp_s}:")
                                self._pre_stmt_lines.append(f"{ind_m}    {best_v} = {cand_v}{mv_m}")
                                self._pre_stmt_lines.append(f"{ind_m}    {best_kv} = {ck_v}{mv_km}")
                            else:
                                cmp_s = self._cmp_lt_gt(cand_v, best_v, op_sym, mm_t)
                                self._pre_stmt_lines.append(f"{ind_m}if {cmp_s}:")
                                self._pre_stmt_lines.append(f"{ind_m}    {best_v} = {cand_v}{mv_m}")
                                if track_np_mm:
                                    self._pre_stmt_lines.append(f"{ind_m}    {best_np_v} = {arg_np_exprs[a_idx]}")
                        return best_v
                    arg0 = node.args[0]
                    mm_t = self._infer_expr_mojo_type(node) or "Int"
                    if isinstance(arg0, ast.GeneratorExp):
                        return self._emit_iter_lowered(fn_name, arg0.generators, arg0.elt, acc_type=mm_t, default_arg=def_arg, key_arg=key_arg)
                    v_el = self._next_tmp(f"_{fn_name}_el")
                    comp = ast.comprehension(target=ast.Name(id=v_el, ctx=ast.Store()), iter=arg0, ifs=[], is_async=0)
                    return self._emit_iter_lowered(fn_name, [comp], ast.Name(id=v_el, ctx=ast.Load()), acc_type=mm_t, default_arg=def_arg, key_arg=key_arg)
                if fn_name == "sorted":
                    if len(node.args) != 1:
                        raise ASTTranspileError("sorted() expects exactly 1 positional iterable argument")
                    rev_expr = "False"
                    s_key_node: Optional[ast.expr] = None
                    for kw in node.keywords:
                        if kw.arg == "reverse":
                            rt_kw = self._infer_expr_mojo_type(kw.value)
                            rc_kw = self.visit_expr(kw.value)
                            rev_expr = rc_kw if rt_kw == "Bool" else f"_py_bool({rc_kw})"
                        elif kw.arg == "key":
                            if isinstance(kw.value, ast.Constant) and kw.value.value is None:
                                continue
                            if s_key_node is not None:
                                raise ASTTranspileError("Duplicate keyword argument 'key' in sorted()")
                            s_key_node = kw.value
                        else:
                            raise ASTTranspileError(f"Unsupported sorted() keyword argument '{kw.arg}'")
                    src_n = node.args[0]
                    if isinstance(src_n, ast.GeneratorExp):
                        src_n = ast.ListComp(elt=src_n.elt, generators=src_n.generators)
                    if isinstance(src_n, ast.Name) and self._resolve_var_name(src_n.id) in self.active_ptr_lens:
                        if s_key_node is None:
                            raise ASTTranspileError("sorted() on pointer buffer requires Python execution")
                    if isinstance(src_n, ast.Name) and self._resolve_var_name(src_n.id) in self.stack_reused_lists:
                        raise ASTTranspileError("sorted() on internal buffer requires Python execution")
                    src_t = self._infer_expr_mojo_type(src_n)
                    if s_key_node is None:
                        if src_t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                            s_sl = self._emit_utf8_slice_expr(src_n)
                            return f"_py_sorted_utf8({s_sl}, {rev_expr})"
                        src_c = self.visit_expr(src_n)
                        if src_t == "List[Int]":
                            return f"_py_sorted_int({src_c}, {rev_expr})"
                        if src_t == "List[Float64]":
                            return f"_py_sorted_float({src_c}, {rev_expr})"
                        if src_t == "List[Bool]":
                            return f"_py_sorted_bool({src_c}, {rev_expr})"
                        if src_t == "List[String]":
                            return f"_py_sorted_str({src_c}, {rev_expr})"
                        if src_t == "List[_PyStr]":
                            return f"_py_sorted_pystr({src_c}, {rev_expr})"
                        if src_t == "_PyListStrView":
                            return f"_py_sorted_strview({src_c}, {rev_expr})"
                        if src_t == "Set[Int]":
                            return f"_py_sorted_int(_py_set_to_list({src_c}), {rev_expr})"
                        if src_t == "Set[String]":
                            return f"_py_sorted_str(_py_set_to_list({src_c}), {rev_expr})"
                        raise ASTTranspileError(f"Unsupported iterable type '{src_t}' in sorted()")
                    ind = self.indent()
                    arr_v = self._next_tmp("_ks_arr")
                    if isinstance(src_n, ast.Name) and self._resolve_var_name(src_n.id) in self.active_ptr_lens:
                        p_nm = self._resolve_var_name(src_n.id)
                        p_len = self.active_ptr_lens[p_nm]
                        p_et = "Float64" if self.var_types.get(p_nm) == "List[Float64]" else "Int"
                        elem_t = p_et
                        out_mt = f"List[{elem_t}]"
                        st_e = self.active_ptr_strides.get(p_nm)
                        pk_v = self._next_tmp("_kspk")
                        off_e = f"({pk_v}) * {st_e}" if st_e else pk_v
                        self._pre_stmt_lines.extend([
                            f"{ind}var {arr_v} = {out_mt}(capacity={p_len})",
                            f"{ind}for {pk_v} in range({p_len}):",
                            f"{ind}    {arr_v}.append({p_nm}[unsafe_offset={off_e}])",
                        ])
                    elif src_t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                        s_sl = self._emit_utf8_slice_expr(src_n)
                        elem_t = "String"
                        out_mt = "List[String]"
                        _sk_c = self._next_tmp("_skch")
                        self._pre_stmt_lines.extend([
                            f"{ind}var {arr_v} = List[String]()",
                            f"{ind}for {_sk_c} in {s_sl}.codepoints():",
                            f"{ind}    {arr_v}.append(String({_sk_c}))",
                        ])
                    else:
                        src_c = self.visit_expr(src_n)
                        if src_t == "List[Int]":
                            elem_t, out_mt = "Int", "List[Int]"
                            self._pre_stmt_lines.append(f"{ind}var {arr_v} = {src_c}.copy()")
                        elif src_t == "List[Float64]":
                            elem_t, out_mt = "Float64", "List[Float64]"
                            self._pre_stmt_lines.append(f"{ind}var {arr_v} = {src_c}.copy()")
                        elif src_t == "List[Bool]":
                            elem_t, out_mt = "Bool", "List[Bool]"
                            self._pre_stmt_lines.append(f"{ind}var {arr_v} = {src_c}.copy()")
                        elif src_t == "List[String]":
                            elem_t, out_mt = "String", "List[String]"
                            self._pre_stmt_lines.append(f"{ind}var {arr_v} = {src_c}.copy()")
                        elif src_t in ("List[_PyStr]", "_PyListStrView"):
                            elem_t, out_mt = "String", "List[String]"
                            _ski = self._next_tmp("_ski")
                            self._pre_stmt_lines.extend([
                                f"{ind}var {arr_v} = List[String](capacity=len({src_c}))",
                                f"{ind}for {_ski} in range(len({src_c})):",
                                f"{ind}    {arr_v}.append({src_c}[{_ski}].to_string())",
                            ])
                        elif src_t == "Set[Int]":
                            elem_t, out_mt = "Int", "List[Int]"
                            self._pre_stmt_lines.append(f"{ind}var {arr_v} = _py_set_to_list({src_c})")
                        elif src_t == "Set[String]":
                            elem_t, out_mt = "String", "List[String]"
                            self._pre_stmt_lines.append(f"{ind}var {arr_v} = _py_set_to_list({src_c})")
                        else:
                            raise ASTTranspileError(f"Unsupported iterable type '{src_t}' in sorted(key=...)")
                    _n_v = self._next_tmp("_ksn")
                    _i_v = self._next_tmp("_ksi")
                    _cand_v = self._next_tmp("_ksc")
                    self.indent_level += 1
                    try:
                        k_pre, k_expr, key_t = self._eval_minmax_key(s_key_node, _cand_v, elem_t)
                    finally:
                        self.indent_level -= 1
                    key_mj = self._normalize_list_elem_type(key_t)
                    if key_mj == "Bool":
                        key_mj = "Int"
                        k_expr = f"(1 if {k_expr} else 0)"
                    if key_mj not in ("Int", "Float64", "String"):
                        raise ASTTranspileError(f"Unsupported sorted() key result type '{key_t}'")
                    perm_fn = {
                        "Int": "_py_stable_sort_perm_int",
                        "Float64": "_py_stable_sort_perm_float",
                        "String": "_py_stable_sort_perm_str",
                    }[key_mj]
                    _keys_v = self._next_tmp("_ksks")
                    _perm_v = self._next_tmp("_ksp")
                    _out_v = self._next_tmp("_kso")
                    _j_v = self._next_tmp("_ksj")
                    item_cp = f"{arr_v}[{_cand_v}].copy()" if elem_t == "String" else f"{arr_v}[{_cand_v}]"
                    self._pre_stmt_lines.extend([
                        f"{ind}var {_n_v} = len({arr_v})",
                        f"{ind}var {_keys_v} = List[{key_mj}](capacity={_n_v})",
                        f"{ind}for {_i_v} in range({_n_v}):",
                        f"{ind}    var {_cand_v} = {arr_v}[{_i_v}].copy()" if elem_t == "String" else f"{ind}    var {_cand_v} = {arr_v}[{_i_v}]",
                        *k_pre,
                        f"{ind}    {_keys_v}.append({k_expr})",
                        f"{ind}var {_perm_v} = {perm_fn}({_keys_v}, {rev_expr})",
                        f"{ind}var {_out_v} = {out_mt}(capacity={_n_v})",
                        f"{ind}for {_j_v} in range({_n_v}):",
                        f"{ind}    var {_cand_v} = {_perm_v}[{_j_v}]",
                        f"{ind}    {_out_v}.append({item_cp})",
                    ])
                    self._owned_tmps.add(_out_v)
                    self.var_types[_out_v] = out_mt
                    return _out_v
                if fn_name == "dict":
                    dz_comp = self._as_dict_zip_comp(node)
                    if dz_comp is not None:
                        dt = self._infer_expr_mojo_type(dz_comp)
                        if dt and self._parse_dict_mojo_kv(dt) is not None:
                            k_v = self._next_tmp("_dzk")
                            v_v = self._next_tmp("_dzv")
                            dz_comp.key = ast.Name(id=k_v, ctx=ast.Load())
                            dz_comp.value = ast.Name(id=v_v, ctx=ast.Load())
                            dz_comp.generators[0].target = ast.Tuple(
                                elts=[
                                    ast.Name(id=k_v, ctx=ast.Store()),
                                    ast.Name(id=v_v, ctx=ast.Store()),
                                ],
                                ctx=ast.Store(),
                            )
                            return self._emit_iter_lowered("dictcomp", dz_comp.generators, dz_comp.key, acc_type=dt, val_node=dz_comp.value)
                    raise ASTTranspileError("dict() call outside dict(zip(ks, vs)) requires Python")
                if fn_name == "set":
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("set() call outside annotation requires 1 positional iterable argument")
                    s_vt = self._infer_expr_mojo_type(node)
                    sk_it = self._parse_set_mojo_k(s_vt)
                    if sk_it is None:
                        raise ASTTranspileError("Unsupported iterable element type for set()")
                    src_s = node.args[0]
                    if isinstance(src_s, ast.GeneratorExp):
                        return self._emit_iter_lowered("set_from_iter", src_s.generators, src_s.elt, acc_type=s_vt)
                    v_el = self._next_tmp("_set_el")
                    comp_s = ast.comprehension(target=ast.Name(id=v_el, ctx=ast.Store()), iter=src_s, ifs=[], is_async=0)
                    return self._emit_iter_lowered("set_from_iter", [comp_s], ast.Name(id=v_el, ctx=ast.Load()), acc_type=s_vt)
                args = [self.visit_expr(a) for a in node.args]
                if fn_name == "len":
                    if len(node.args) == 1:
                        _len_sv = self._emit_strview_chain(node.args[0])
                        if _len_sv is not None and not isinstance(node.args[0], ast.Name):
                            return f"_len({_len_sv})"
                    if len(node.args) == 1 and isinstance(node.args[0], ast.Name):
                        aname = self._resolve_var_name(node.args[0].id)
                        if aname in self.unicode_ptr_vars:
                            return f"_py_len_{aname}"
                        if aname in self.byte_stream_vars or self.var_types.get(aname) == "_ByteSpan":
                            return f"{aname}._len"
                        if aname in self.active_ptr_lens:
                            return self.active_ptr_lens[aname]
                        if aname in self.stack_reused_lists:
                            return f"_rl_cnt_{aname}"
                        if aname in self.fixed_stack_lists:
                            return f"_fl_len_{aname}"
                        if aname in self.static_tuple_lens:
                            return str(self.static_tuple_lens[aname])
                    return f"_len({', '.join(args)})"
                elif fn_name == "ord":
                    if len(node.args) != 1:
                        raise ASTTranspileError("ord() expects exactly 1 argument")
                    a0 = node.args[0]
                    if (
                        isinstance(a0, ast.Subscript)
                        and isinstance(a0.value, ast.Name)
                        and self.var_types.get(a0.value.id) == "_PyUnicodePtr"
                        and not isinstance(a0.slice, ast.Slice)
                    ):
                        safety = self._check_subscript_safety(a0.value.id, a0.slice)
                        idx_c = self._emit_index_for_safety(a0.slice, safety)
                        return self._unicode_read(a0.value.id, safety, idx_c)
                    if (
                        isinstance(a0, ast.Subscript)
                        and isinstance(a0.value, ast.Name)
                        and (
                            self.var_types.get(a0.value.id) == "_PyStr"
                            or (
                                self.var_types.get(a0.value.id) == "_StrView"
                                and (a0.value.id in self.dp_ascii_ptrs or a0.value.id in self.dp_sv_pystr_map)
                            )
                        )
                        and not isinstance(a0.slice, ast.Slice)
                    ):
                        safety = self._check_subscript_safety(a0.value.id, a0.slice)
                        idx_c = self._emit_index_for_safety(a0.slice, safety)
                        if a0.value.id in self.dp_ascii_ptrs:
                            aptr = self.dp_ascii_ptrs[a0.value.id]
                            if safety == "inbounds":
                                return f"Int({aptr}[unsafe_offset={idx_c}])"
                            hlp = "_checked_pos_list_index" if safety == "nonneg" else "_checked_list_index"
                            return f"Int({aptr}[unsafe_offset={hlp}({idx_c}, _len({a0.value.id}))])"
                        ord_fn = "get_ord_unchecked" if safety == "inbounds" else "get_ord"
                        _ps_src = self.dp_sv_pystr_map.get(a0.value.id, a0.value.id)
                        return f"{_ps_src}.{ord_fn}({idx_c})"
                    if isinstance(a0, ast.Constant) and isinstance(a0.value, str) and len(a0.value) == 1:
                        return str(ord(a0.value))
                    if isinstance(a0, ast.Name) and self.var_types.get(a0.id) in ("_UnicodeOrd", "_ByteOrd"):
                        return args[0]
                    if isinstance(a0, ast.Name) and self.var_types.get(a0.id) == "Codepoint":
                        return f"Int({args[0]})"
                    return f"_py_ord({args[0]})"
                elif fn_name == "chr":
                    return f"_py_chr({', '.join(args)})"
                elif fn_name == "round":
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("2-arg or keyword round() requires Python fallback")
                    at = self._infer_expr_mojo_type(node.args[0])
                    if at not in ("Int", "Bool", "Float64"):
                        raise ASTTranspileError(f"Unsupported operand type '{at}' for round()")
                    return f"_checked_round({args[0]})"
                elif fn_name == "divmod":
                    if node.keywords or len(node.args) != 2:
                        raise ASTTranspileError("divmod() expects 2 positional arguments")
                    at0 = self._infer_expr_mojo_type(node.args[0])
                    at1 = self._infer_expr_mojo_type(node.args[1])
                    if at0 not in ("Int", "Bool") or at1 not in ("Int", "Bool"):
                        raise ASTTranspileError("Floating or unsupported divmod() requires Python fallback")
                    c0 = f"(1 if {args[0]} else 0)" if at0 == "Bool" else args[0]
                    c1 = f"(1 if {args[1]} else 0)" if at1 == "Bool" else args[1]
                    return f"_checked_divmod({c0}, {c1})"
                elif fn_name in ("hex", "bin", "oct"):
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError(f"{fn_name}() expects 1 positional argument")
                    at = self._infer_expr_mojo_type(node.args[0])
                    if at not in ("Int", "Bool"):
                        raise ASTTranspileError(f"Unsupported operand type '{at}' for {fn_name}()")
                    vi = f"(1 if {args[0]} else 0)" if at == "Bool" else args[0]
                    base = {"hex": 16, "bin": 2, "oct": 8}[fn_name]
                    return f"_capi_format_int_spec({vi}, {base}, False, True, 0, 1, UInt8(32), 0)"
                elif fn_name == "pow":
                    if node.keywords or len(node.args) != 2:
                        raise ASTTranspileError("pow() expects 2 positional arguments")
                    return self.visit_expr(ast.BinOp(left=node.args[0], op=ast.Pow(), right=node.args[1]))
                elif fn_name == "abs":
                    return f"_checked_abs({', '.join(args)})"
                elif fn_name == "bool":
                    return f"_py_bool({', '.join(args)})"
                elif fn_name == "str":
                    if len(node.args) == 1 and not node.keywords:
                        a0t = self._infer_expr_mojo_type(node.args[0])
                        if a0t in ("_PyStr", "_ByteSpan", "_StrView"):
                            return f"{args[0]}.to_string()"
                        if a0t == "Float64":
                            return f"_capi_format_float({args[0]}, UInt8(114), 0, 2)"
                        if a0t == "Bool":
                            return f"(String('True') if {args[0]} else String('False'))"
                    return f"String({', '.join(args)})"
                elif fn_name in ("int", "float"):
                    if fn_name == "int":
                        if len(node.args) == 1 and not node.keywords:
                            a0 = node.args[0]
                            a0t = self.var_types.get(a0.id) if isinstance(a0, ast.Name) else self._infer_expr_mojo_type(a0)
                            if a0t == "Codepoint":
                                return f"_py_int_cp({args[0]})"
                            if a0t in ("_UnicodeOrd", "_ByteOrd"):
                                if isinstance(a0, ast.Name) and a0.id in self.guarded_ascii_digits:
                                    return f"({args[0]} - 48)"
                                return f"_checked_digit_ord({args[0]})"
                            if a0t in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                                s_sl = self._emit_utf8_slice_expr(a0)
                                return f"_py_str_to_int({s_sl})"
                        elif len(node.args) <= 2:
                            s_n: Optional[ast.expr] = node.args[0] if len(node.args) >= 1 else None
                            b_n: Optional[ast.expr] = node.args[1] if len(node.args) >= 2 else None
                            kw_ok = True
                            for kw in node.keywords:
                                if kw.arg == "base" and b_n is None:
                                    b_n = kw.value
                                else:
                                    kw_ok = False
                            if kw_ok and s_n is not None and b_n is not None:
                                st = self._infer_expr_mojo_type(s_n)
                                bt = self._infer_expr_mojo_type(b_n)
                                if st in ("String", "_PyStr", "_ByteSpan", "_StrView") and bt in ("Int", "Bool"):
                                    s_sl = self._emit_utf8_slice_expr(s_n)
                                    bc = self.visit_expr(b_n)
                                    bi = f"(1 if {bc} else 0)" if bt == "Bool" else bc
                                    return f"_py_str_to_int_base({s_sl}, {bi})"
                        return f"Int({', '.join(args)})"
                    if fn_name == "float":
                        if len(node.args) == 1 and not node.keywords:
                            a0 = node.args[0]
                            a0t = self.var_types.get(a0.id) if isinstance(a0, ast.Name) else self._infer_expr_mojo_type(a0)
                            if a0t in ("_PyStr", "_ByteSpan", "_StrView") or self._emit_strview_chain(a0) is not None:
                                return f"Float64({self._emit_utf8_slice_expr(a0)})"
                        return f"Float64({', '.join(args)})"
                elif fn_name == "range":
                    return f"range({', '.join(args)})"
                elif fn_name in self.known_funcs:
                    if (
                        fn_name in self.bytespan_helpers
                        and len(node.args) == 1
                        and isinstance(node.args[0], ast.Name)
                        and self.var_types.get(node.args[0].id) == "_ByteSpan"
                    ):
                        return f"_bs_{fn_name}({args[0]})"
                    if (
                        len(node.args) == 1
                        and isinstance(node.args[0], ast.Name)
                        and node.args[0].id in self.stack_reused_lists
                        and fn_name in self.ptr_single_arg_funcs
                    ):
                        _rl_a = node.args[0].id
                        return f"_ptr_{fn_name}(_rl_ptr(_rl_st_{_rl_a}.unsafe_origin_cast[MutAnyOrigin](), _rl_hp_{_rl_a}, _rl_cnt_{_rl_a}), _rl_cnt_{_rl_a}, False)[0]"
                    callee_pystr = self.func_pystr_params.get(fn_name, set())
                    callee_strview = self.func_strview_params.get(fn_name, set())
                    conv_args = []
                    for idx_a, (a_node, a_str) in enumerate(zip(node.args, args)):
                        amt = self.var_types.get(a_node.id) if isinstance(a_node, ast.Name) else self._infer_expr_mojo_type(a_node)
                        is_ps = amt == "_PyStr"
                        is_sv = amt == "_StrView"
                        if idx_a in callee_pystr:
                            if is_ps:
                                conv_args.append(a_str)
                            elif (
                                isinstance(a_node, ast.Subscript)
                                and not isinstance(a_node.slice, ast.Slice)
                                and isinstance(a_node.value, ast.Name)
                                and self.var_types.get(a_node.value.id) == "_PyListStrView"
                            ):
                                _psv_nm = a_node.value.id
                                _psv_saf = self._check_subscript_safety(_psv_nm, a_node.slice)
                                _psv_idx = self._emit_index_for_safety(a_node.slice, _psv_saf)
                                _psv_hlp = "_checked_pos_list_index" if _psv_saf == "nonneg" else "_checked_list_index"
                                _psv_c = _psv_idx if _psv_saf == "inbounds" else f"{_psv_hlp}({_psv_idx}, len({_psv_nm}))"
                                conv_args.append(f"{_psv_nm}.get_pystr({_psv_c})")
                            elif is_sv:
                                _sv_t = self._next_tmp("_svps")
                                self._pre_stmt_lines.append(f"{self.indent()}var {_sv_t} = {a_str}")
                                conv_args.append(f"_PyStr({_sv_t}._ptr, {_sv_t}._blen, {_sv_t}._cplen)")
                            else:
                                conv_args.append(f"_PyStr({a_str})")
                        elif idx_a in callee_strview:
                            if is_sv:
                                conv_args.append(a_str)
                            elif is_ps:
                                conv_args.append(f"_StrView({a_str}._byte_ptr(), {a_str}._byte_len(), {a_str}._py_len)")
                            elif isinstance(a_node, ast.Constant) and isinstance(a_node.value, str):
                                sv_lit = a_node.value
                                conv_args.append(
                                    f"_StrView({repr(sv_lit)}.as_bytes().unsafe_ptr().unsafe_origin_cast[ImmUntrackedOrigin](), "
                                    f"{len(sv_lit.encode('utf-8'))}, {len(sv_lit)})"
                                )
                            elif isinstance(a_node, ast.Name) and amt == "String":
                                conv_args.append(f"_StrView({a_str}.as_bytes().unsafe_ptr().unsafe_origin_cast[ImmUntrackedOrigin](), {a_str}.byte_length(), _len({a_str}))")
                            elif amt == "String":
                                _sv_own = self._next_tmp("_sv_own")
                                _sv_mv = f"{a_str}^" if a_str in self._owned_tmps else a_str
                                self._pre_stmt_lines.append(f"{self.indent()}var {_sv_own}: String = {_sv_mv}")
                                conv_args.append(f"_StrView({_sv_own}.as_bytes().unsafe_ptr().unsafe_origin_cast[ImmUntrackedOrigin](), {_sv_own}.byte_length(), _len({_sv_own}))")
                            else:
                                raise ASTTranspileError("Helper _StrView parameter requires borrowed _StrView or constant string")
                        else:
                            conv_args.append(f"{a_str}.to_string()" if (is_ps or is_sv) else a_str)
                    return f"_native_{fn_name}({', '.join(conv_args)})"
                else:
                    return f"{fn_name}({', '.join(args)})"
            elif isinstance(node.func, ast.Attribute):
                def _reject_param_mutation(attr_nm: str) -> None:
                    if self._in_restricted_fn:
                        return
                    if isinstance(node.func.value, ast.Name):
                        rnm = self._resolve_var_name(node.func.value.id)
                        if rnm in self.param_names:
                            raise ASTTranspileError(f"In-place .{attr_nm}() on parameter requires Python execution")

                if node.func.attr == "append":
                    _reject_param_mutation("append")
                    obj = self.visit_expr(node.func.value)
                    arg = self.visit_expr(node.args[0])
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    arg_t = self._infer_expr_mojo_type(node.args[0])
                    if recv_t == "List[String]" and arg_t in ("_PyStr", "_ByteSpan", "_StrView"):
                        arg = f"{arg}.to_string()"
                    elif arg in self._owned_tmps:
                        arg = f"{arg}^"
                    return f"{obj}.append({arg})"
                elif node.func.attr == "clear":
                    _reject_param_mutation("clear")
                    obj = self.visit_expr(node.func.value)
                    return f"{obj}.clear()"
                elif node.func.attr == "extend":
                    _reject_param_mutation("extend")
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("list.extend() expects 1 positional iterable argument")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if not (recv_t and recv_t.startswith("List[") and recv_t.endswith("]")):
                        raise ASTTranspileError("list.extend() requires matching local list type")
                    elt_t = recv_t[5:-1]
                    arg0 = node.args[0]
                    obj = self.visit_expr(node.func.value)
                    other_t = self._infer_expr_mojo_type(arg0)
                    if other_t == recv_t:
                        other = self.visit_expr(arg0)
                        if isinstance(arg0, ast.Name):
                            ind = self.indent()
                            cp_v = self._next_tmp("_excp")
                            self._pre_stmt_lines.append(f"{ind}var {cp_v} = {other}.copy()")
                            return f"_py_list_extend({obj}, {cp_v})"
                        return f"_py_list_extend({obj}, {other})"
                    if isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "range" and elt_t in ("Int", "Float64"):
                        if arg0.keywords or not (1 <= len(arg0.args) <= 3):
                            raise ASTTranspileError("Unsupported range() arguments in list.extend()")
                        for ra in arg0.args:
                            if self._infer_expr_mojo_type(ra) == "Float64":
                                raise ASTTranspileError("range() integer step/bounds cannot be float")
                        ind = self.indent()
                        rk_v = self._next_tmp("_exrk")
                        if len(arg0.args) == 1:
                            re_v = self._next_tmp("_exre")
                            self._pre_stmt_lines.append(f"{ind}var {re_v}: Int = {self.visit_expr(arg0.args[0])}")
                            rl_v = self._next_tmp("_exrl")
                            self._pre_stmt_lines.append(f"{ind}var {rl_v}: Int = {re_v} if {re_v} > 0 else 0")
                            elem_raw = rk_v
                        else:
                            rs_v = self._next_tmp("_exrs")
                            re_v = self._next_tmp("_exre")
                            self._pre_stmt_lines.append(f"{ind}var {rs_v}: Int = {self.visit_expr(arg0.args[0])}")
                            self._pre_stmt_lines.append(f"{ind}var {re_v}: Int = {self.visit_expr(arg0.args[1])}")
                            if len(arg0.args) == 2:
                                rl_v = self._next_tmp("_exrl")
                                self._pre_stmt_lines.append(f"{ind}var {rl_v}: Int = _py_range_len({rs_v}, {re_v}, 1)")
                                elem_raw = f"({rs_v} + {rk_v})"
                            else:
                                rst_v = self._next_tmp("_exrst")
                                rl_v = self._next_tmp("_exrl")
                                self._pre_stmt_lines.append(f"{ind}var {rst_v}: Int = {self.visit_expr(arg0.args[2])}")
                                self._pre_stmt_lines.append(f"{ind}var {rl_v}: Int = _py_range_len({rs_v}, {re_v}, {rst_v})")
                                elem_raw = f"_checked_add({rs_v}, _checked_mul({rk_v}, {rst_v}))"
                        val_e = f"Float64({elem_raw})" if elt_t == "Float64" else elem_raw
                        self._pre_stmt_lines.extend([
                            f"{ind}for {rk_v} in range({rl_v}):",
                            f"{ind}    {obj}.append({val_e})",
                        ])
                        return "_py_noop()"
                    if isinstance(arg0, ast.GeneratorExp):
                        if isinstance(node.func.value, ast.Name):
                            recv_nm = node.func.value.id
                            if any(isinstance(nd, ast.Name) and nd.id == recv_nm for nd in _opt_analysis.fast_walk(arg0)):
                                raise ASTTranspileError("Self-referencing generator in list.extend() requires Python semantics")
                        lc_c = self._emit_iter_lowered("listcomp", arg0.generators, arg0.elt, acc_type=elt_t)
                        return f"_py_list_extend({obj}, {lc_c})"
                    if other_t and other_t.startswith("Tuple[") and other_t.endswith("]"):
                        t_parts = [p.strip() for p in other_t[6:-1].split(",")]
                        if all(tp == elt_t for tp in t_parts):
                            tup_v = self._next_tmp("_extp")
                            ind = self.indent()
                            self._pre_stmt_lines.append(f"{ind}var {tup_v} = {self.visit_expr(arg0)}")
                            for ti in range(len(t_parts)):
                                it_e = f"{tup_v}[{ti}].copy()" if elt_t == "String" else f"{tup_v}[{ti}]"
                                self._pre_stmt_lines.append(f"{ind}{obj}.append({it_e})")
                            return "_py_noop()"
                    raise ASTTranspileError("list.extend() requires matching local list type")
                elif node.func.attr == "reverse":
                    _reject_param_mutation("reverse")
                    if node.keywords or node.args:
                        raise ASTTranspileError("list.reverse() takes no arguments")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if not (recv_t and recv_t.startswith("List[")):
                        raise ASTTranspileError("list.reverse() requires local typed list")
                    obj = self.visit_expr(node.func.value)
                    return f"_py_list_reverse({obj})"
                elif node.func.attr == "copy":
                    if node.keywords or node.args:
                        raise ASTTranspileError("copy() takes no arguments")
                    obj = self.visit_expr(node.func.value)
                    return f"{obj}.copy()"
                elif node.func.attr == "get":
                    kv = self._parse_dict_mojo_kv(self._infer_expr_mojo_type(node.func.value))
                    if kv is None or node.keywords or len(node.args) != 2:
                        raise ASTTranspileError("dict.get() requires typed dict and 2 positional arguments (key, default)")
                    d_km, d_vm = kv
                    d_expr = self.visit_expr(node.func.value)
                    kc = self._coerce_dict_key(node.args[0], d_km, own=False)
                    dt = self._infer_expr_mojo_type(node.args[1])
                    dc = self.visit_expr(node.args[1])
                    db = self._coerce_typed_val(dc, dt, d_vm)
                    return f"_py_dict_get_def({d_expr}, {kc}, {db})"
                elif node.func.attr == "setdefault":
                    _reject_param_mutation("setdefault")
                    kv = self._parse_dict_mojo_kv(self._infer_expr_mojo_type(node.func.value))
                    if kv is None or node.keywords or len(node.args) != 2:
                        raise ASTTranspileError("dict.setdefault() requires typed dict and 2 positional arguments (key, default)")
                    d_km, d_vm = kv
                    d_expr = self.visit_expr(node.func.value)
                    kc = self._coerce_dict_key(node.args[0], d_km, own=False)
                    dt = self._infer_expr_mojo_type(node.args[1])
                    dc = self.visit_expr(node.args[1])
                    db = self._coerce_typed_val(dc, dt, d_vm)
                    return f"_py_dict_setdefault({d_expr}, {kc}, {db})"
                elif node.func.attr == "add":
                    _reject_param_mutation("add")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    sk = self._parse_set_mojo_k(recv_t)
                    if sk is None or node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("set.add() expects local typed set and 1 positional argument")
                    s_expr = self.visit_expr(node.func.value)
                    kc = self._coerce_dict_key(node.args[0], sk, own=False)
                    return f"_py_set_add({s_expr}, {kc})"
                elif node.func.attr == "discard":
                    _reject_param_mutation("discard")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    sk = self._parse_set_mojo_k(recv_t)
                    if sk is None or node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("set.discard() expects local typed set and 1 positional argument")
                    s_expr = self.visit_expr(node.func.value)
                    kc = self._coerce_dict_key(node.args[0], sk, own=False)
                    return f"_py_set_discard({s_expr}, {kc})"
                elif node.func.attr == "insert":
                    _reject_param_mutation("insert")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if not (recv_t and recv_t.startswith("List[") and recv_t.endswith("]")):
                        raise ASTTranspileError("list.insert() requires local typed list")
                    if node.keywords or len(node.args) != 2:
                        raise ASTTranspileError("list.insert() expects 2 positional arguments (index, object)")
                    idx_t = self._infer_expr_mojo_type(node.args[0])
                    if idx_t not in ("Int", "Bool"):
                        raise ASTTranspileError("list.insert() index must be int")
                    idx_c = self.visit_expr(node.args[0])
                    idx_v = f"(1 if {idx_c} else 0)" if idx_t == "Bool" else idx_c
                    elt_t = recv_t[5:-1]
                    vt = self._infer_expr_mojo_type(node.args[1])
                    vc = self.visit_expr(node.args[1])
                    vb = self._coerce_typed_val(vc, vt, elt_t)
                    obj = self.visit_expr(node.func.value)
                    return f"_py_list_insert({obj}, {idx_v}, {vb})"
                elif node.func.attr == "remove":
                    _reject_param_mutation("remove")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("remove() expects 1 positional argument")
                    sk = self._parse_set_mojo_k(recv_t)
                    if sk is not None:
                        s_expr = self.visit_expr(node.func.value)
                        kc = self._coerce_dict_key(node.args[0], sk, own=False)
                        return f"_py_set_remove({s_expr}, {kc})"
                    if recv_t and recv_t.startswith("List[") and recv_t.endswith("]"):
                        elt_t = recv_t[5:-1]
                        if elt_t not in ("Int", "Float64", "Bool", "String"):
                            raise ASTTranspileError(f"list.remove() unsupported element type '{elt_t}'")
                        vt = self._infer_expr_mojo_type(node.args[0])
                        vc = self.visit_expr(node.args[0])
                        obj = self.visit_expr(node.func.value)
                        if elt_t == "Float64":
                            vb = self._coerce_typed_val(vc, vt, "Float64")
                            return f"_py_list_remove_float({obj}, {vb})"
                        vb = self._coerce_typed_val(vc, vt, elt_t)
                        return f"_py_list_remove_eq({obj}, {vb})"
                    raise ASTTranspileError(f"Unsupported .remove() receiver type '{recv_t}'")
                elif node.func.attr == "update":
                    _reject_param_mutation("update")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    sk = self._parse_set_mojo_k(recv_t)
                    if sk is not None:
                        if node.keywords or len(node.args) != 1:
                            raise ASTTranspileError("set.update() expects 1 positional iterable argument")
                        s_expr = self.visit_expr(node.func.value)
                        if (
                            isinstance(node.func.value, ast.Name)
                            and isinstance(node.args[0], ast.Name)
                            and self._resolve_var_name(node.func.value.id) == self._resolve_var_name(node.args[0].id)
                        ):
                            if self._no_pre_stmt_depth > 0:
                                raise ASTTranspileError("Self-aliased set.update() requires statement context")
                            _upd_t = self._next_tmp("_setupd")
                            self._pre_stmt_lines.append(f"{self.indent()}var {_upd_t} = {s_expr}.copy()")
                            return f"_py_set_update({s_expr}, {_upd_t})"
                        other_expr = self._emit_set_arg_expr(node.args[0], sk, "set.update() requires matching typed iterable")
                        return f"_py_set_update({s_expr}, {other_expr})"
                    kv = self._parse_dict_mojo_kv(recv_t)
                    if kv is None or node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("dict.update() expects 1 positional typed dict argument")
                    other_t = self._infer_expr_mojo_type(node.args[0])
                    if other_t != recv_t:
                        raise ASTTranspileError("dict.update() requires matching typed dict")
                    d_expr = self.visit_expr(node.func.value)
                    other_expr = self.visit_expr(node.args[0])
                    return f"_py_dict_update({d_expr}, {other_expr})"
                elif node.func.attr in ("issubset", "issuperset", "isdisjoint", "symmetric_difference", "union", "intersection", "difference"):
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    sk = self._parse_set_mojo_k(recv_t)
                    if sk is None:
                        raise ASTTranspileError(f"Unsupported .{node.func.attr}() receiver type '{recv_t}'")
                    if node.keywords:
                        raise ASTTranspileError(f"set.{node.func.attr}() does not accept keyword arguments")
                    s_expr = self.visit_expr(node.func.value)
                    if node.func.attr in ("issubset", "issuperset", "isdisjoint", "symmetric_difference"):
                        if len(node.args) != 1:
                            raise ASTTranspileError(f"set.{node.func.attr}() expects 1 positional argument")
                        if node.func.attr == "issuperset":
                            if not isinstance(node.func.value, ast.Name):
                                if self._no_pre_stmt_depth > 0:
                                    raise ASTTranspileError("Complex set.issuperset() receiver requires statement context")
                                _ss_r = self._next_tmp("_ssr")
                                self._pre_stmt_lines.append(f"{self.indent()}var {_ss_r} = {s_expr}")
                                s_expr = _ss_r
                            other_expr = self._emit_set_arg_expr(node.args[0], sk, "set.issuperset() requires matching typed iterable")
                            return f"_py_set_issubset({other_expr}, {s_expr})"
                        other_expr = self._emit_set_arg_expr(node.args[0], sk, f"set.{node.func.attr}() requires matching typed iterable")
                        fn_set_1 = {
                            "issubset": "_py_set_issubset",
                            "isdisjoint": "_py_set_isdisjoint",
                            "symmetric_difference": "_py_set_symdiff",
                        }[node.func.attr]
                        return f"{fn_set_1}({s_expr}, {other_expr})"
                    if not node.args:
                        return f"{s_expr}.copy()"
                    op_set_n = {
                        "union": "_py_set_union",
                        "intersection": "_py_set_inter",
                        "difference": "_py_set_diff",
                    }[node.func.attr]
                    cur_s = s_expr
                    for arg_n in node.args:
                        arg_e = self._emit_set_arg_expr(arg_n, sk, f"set.{node.func.attr}() requires matching typed iterable")
                        cur_s = f"{op_set_n}({cur_s}, {arg_e})"
                    return cur_s
                elif node.func.attr == "pop":
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    kv = self._parse_dict_mojo_kv(recv_t)
                    if kv is not None:
                        _reject_param_mutation("pop")
                        if node.keywords or not (1 <= len(node.args) <= 2):
                            raise ASTTranspileError("dict.pop() expects 1 or 2 positional arguments")
                        d_km, d_vm = kv
                        d_expr = self.visit_expr(node.func.value)
                        kc = self._coerce_dict_key(node.args[0], d_km, own=False)
                        if len(node.args) == 1:
                            pop_fn = "_py_dict_pop_req_str" if d_km == "String" else ("_py_dict_pop_req_int" if d_km == "Int" else "_py_dict_pop_req")
                            return f"{pop_fn}({d_expr}, {kc})"
                        dt = self._infer_expr_mojo_type(node.args[1])
                        dc = self.visit_expr(node.args[1])
                        db = self._coerce_typed_val(dc, dt, d_vm)
                        return f"_py_dict_pop_def({d_expr}, {kc}, {db})"
                    if recv_t and recv_t.startswith("List["):
                        _reject_param_mutation("pop")
                        if node.keywords or len(node.args) > 1:
                            raise ASTTranspileError("list.pop() expects 0 or 1 positional integer argument")
                        obj = self.visit_expr(node.func.value)
                        if not node.args:
                            return f"_py_list_pop({obj}, False, 0)"
                        idx_t = self._infer_expr_mojo_type(node.args[0])
                        if idx_t not in ("Int", "Bool"):
                            raise ASTTranspileError("list.pop() index must be int")
                        idx_c = self.visit_expr(node.args[0])
                        idx_v = f"(1 if {idx_c} else 0)" if idx_t == "Bool" else idx_c
                        return f"_py_list_pop({obj}, True, {idx_v})"
                    raise ASTTranspileError(f"Unsupported .pop() receiver type '{recv_t}'")
                elif node.func.attr == "write":
                    obj = self.visit_expr(node.func.value)
                    arg = self.visit_expr(node.args[0])
                    return f"{obj}.write({arg})"
                elif node.func.attr in ("startswith", "endswith"):
                    if len(node.args) < 1 or len(node.args) > 3:
                        raise ASTTranspileError(f"{node.func.attr}() expects 1 to 3 arguments")
                    obj_t = self._infer_expr_mojo_type(node.func.value)
                    obj = self.visit_expr(node.func.value)
                    if obj_t == "Codepoint":
                        obj = f"String({obj})"
                    # Support tuple of prefixes/suffixes: line.startswith(('a', 'b'))
                    if isinstance(node.args[0], ast.Tuple):
                        tuple_elts = node.args[0].elts
                        if not tuple_elts:
                            return "False"
                        rest_args = [self.visit_expr(a) for a in node.args[1:]]
                        rest_suffix = (", " + ", ".join(rest_args)) if rest_args else ""
                        disjuncts = []
                        for elt in tuple_elts:
                            if obj_t == "_StrView" and not rest_args and isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                bl = len(elt.value.encode("utf-8"))
                                disjuncts.append(f"{obj}.{node.func.attr}_lit({repr(elt.value)}.as_bytes().unsafe_ptr(), {bl})")
                                continue
                            elt_expr = self.visit_expr(elt)
                            elt_type = self._infer_expr_mojo_type(elt)
                            if elt_type in ("_PyStr", "_ByteSpan", "_StrView"):
                                elt_expr = f"{elt_expr}.to_string()"
                            elif elt_type == "Codepoint":
                                elt_expr = f"String({elt_expr})"
                            disjuncts.append(f"{obj}.{node.func.attr}({elt_expr}{rest_suffix})")
                        return f"({' or '.join(disjuncts)})"

                    if obj_t == "_StrView" and len(node.args) == 1:
                        a0 = node.args[0]
                        if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                            bl = len(a0.value.encode("utf-8"))
                            return f"{obj}.{node.func.attr}_lit({repr(a0.value)}.as_bytes().unsafe_ptr(), {bl})"
                        a0_t = self._infer_expr_mojo_type(a0)
                        a0_c = self.visit_expr(a0)
                        if a0_t == "_StrView":
                            return f"{obj}.{node.func.attr}({a0_c})"
                    arg_strs = []
                    for idx_a, a in enumerate(node.args):
                        a_expr = self.visit_expr(a)
                        a_type = self._infer_expr_mojo_type(a)
                        if idx_a == 0:
                            if a_type in ("_PyStr", "_ByteSpan", "_StrView"):
                                a_expr = f"{a_expr}.to_string()"
                            elif a_type == "Codepoint":
                                a_expr = f"String({a_expr})"
                        arg_strs.append(a_expr)
                    return f"{obj}.{node.func.attr}({', '.join(arg_strs)})"
                elif node.func.attr == "join":
                    if len(node.args) != 1 or node.keywords:
                        raise ASTTranspileError("str.join() expects a single positional sequence argument")
                    sep_t = self._infer_expr_mojo_type(node.func.value)
                    if sep_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{sep_t}' for .join()")
                    parts_node = node.args[0]
                    if isinstance(parts_node, (ast.GeneratorExp, ast.ListComp)) and self._no_pre_stmt_depth == 0:
                        return self._emit_iter_lowered("join", parts_node.generators, parts_node.elt, val_node=node.func.value)
                    if isinstance(parts_node, (ast.List, ast.Tuple)) and self._no_pre_stmt_depth == 0:
                        for e in parts_node.elts:
                            if self._infer_expr_mojo_type(e) not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                                raise ASTTranspileError("str.join() elements must be str")
                        want_ptr_j = _call_want_direct_pystr
                        if not parts_node.elts:
                            _ = self.visit_expr(node.func.value)
                            return 'String("")'
                        if len(parts_node.elts) == 1:
                            _ = self.visit_expr(node.func.value)
                            e0 = parts_node.elts[0]
                            e0_t = self._infer_expr_mojo_type(e0)
                            e0_c = self.visit_expr(e0)
                            return f"{e0_c}.to_string()" if e0_t in ("_PyStr", "_ByteSpan", "_StrView") else f"String({e0_c})"
                        ind = self.indent()
                        sep_lit_l: Optional[str] = node.func.value.value if (isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str)) else None
                        sep_h_l = ""
                        sep_k_l = ""
                        if sep_lit_l is None:
                            if sep_t == "_StrView" and isinstance(node.func.value, ast.Name):
                                sep_h_l = self._resolve_var_name(node.func.value.id)
                                sep_k_l = "strview"
                            elif sep_t == "_PyStr" and isinstance(node.func.value, ast.Name):
                                sep_h_l = self._resolve_var_name(node.func.value.id)
                                sep_k_l = "pystr"
                            else:
                                sep_h_l = self._next_tmp("_jsep")
                                s_raw = self.visit_expr(node.func.value)
                                if sep_t in ("_PyStr", "_ByteSpan", "_StrView"):
                                    s_val = f"{s_raw}.to_string()"
                                elif sep_t == "Codepoint":
                                    s_val = f"String({s_raw})"
                                else:
                                    s_val = f"{s_raw}^" if s_raw in self._owned_tmps else (f"{s_raw}.copy()" if isinstance(node.func.value, ast.Name) else s_raw)
                                self._pre_stmt_lines.append(f"{ind}var {sep_h_l}: String = {s_val}")
                                sep_k_l = "str"
                        buf_j = self._next_tmp("_jb")
                        self._pre_stmt_lines.append(f"{ind}var {buf_j}: _ByteBuf = _ByteBuf(64)")
                        for idx_e, e in enumerate(parts_node.elts):
                            if idx_e > 0:
                                if sep_lit_l is not None:
                                    self._emit_bytebuf_write_lit(buf_j, sep_lit_l, ind)
                                elif sep_k_l == "strview":
                                    self._pre_stmt_lines.append(f"{ind}{buf_j}.write_strview({sep_h_l})")
                                elif sep_k_l == "pystr":
                                    self._pre_stmt_lines.append(f"{ind}{buf_j}.write_pystr({sep_h_l})")
                                else:
                                    self._pre_stmt_lines.append(f"{ind}{buf_j}.write_str({sep_h_l})")
                            et = self._infer_expr_mojo_type(e)
                            assert et is not None
                            self._emit_bytebuf_write_expr(buf_j, e, et, ind)
                        return self._finish_bytebuf_value(buf_j, ind, want_ptr_j, "_joins")
                    sep_expr = self.visit_expr(node.func.value)
                    if sep_t in ("_PyStr", "_ByteSpan", "_StrView"):
                        sep_expr = f"{sep_expr}.to_string()"
                    elif sep_t == "Codepoint":
                        sep_expr = f"String({sep_expr})"
                    if isinstance(parts_node, (ast.List, ast.Tuple)):
                        elts = [
                            (f"{self.visit_expr(e)}.to_string()" if self._infer_expr_mojo_type(e) in ("_PyStr", "_ByteSpan", "_StrView") else self.visit_expr(e))
                            for e in parts_node.elts
                        ]
                        if not elts:
                            return 'String("")'
                        if len(elts) == 1:
                            return f"String({elts[0]})"
                        parts_expr = "[" + ", ".join(f"String({el})" for el in elts) + "]"
                    elif isinstance(parts_node, ast.GeneratorExp):
                        lc_node = ast.ListComp(elt=parts_node.elt, generators=parts_node.generators)
                        parts_expr = self.visit_expr(lc_node)
                    else:
                        parts_expr = self.visit_expr(parts_node)
                    return f"_str_join({sep_expr}, {parts_expr})"
                elif node.func.attr in ("strip", "lstrip", "rstrip"):
                    attr = node.func.attr
                    if node.keywords or len(node.args) > 1:
                        raise ASTTranspileError(f"str.{attr}() expects 0 or 1 positional argument")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .{attr}()")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    do_l = "True" if attr in ("strip", "lstrip") else "False"
                    do_r = "True" if attr in ("strip", "rstrip") else "False"
                    if not node.args or (isinstance(node.args[0], ast.Constant) and node.args[0].value is None):
                        return f"_utf8_strip_str({s_sl}, {do_l}, {do_r}, False, '')"
                    ch_t = self._infer_expr_mojo_type(node.args[0])
                    if ch_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"str.{attr}() chars argument must be str or None")
                    c_sl = self._emit_utf8_slice_expr(node.args[0])
                    return f"_utf8_strip_str({s_sl}, {do_l}, {do_r}, True, {c_sl})"
                elif node.func.attr == "replace":
                    if node.keywords or not (2 <= len(node.args) <= 3):
                        raise ASTTranspileError("str.replace() expects 2 or 3 positional arguments")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .replace()")
                    for a in node.args[:2]:
                        if self._infer_expr_mojo_type(a) not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                            raise ASTTranspileError("str.replace() old/new arguments must be str")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    o_sl = self._emit_utf8_slice_expr(node.args[0])
                    n_sl = self._emit_utf8_slice_expr(node.args[1])
                    if len(node.args) == 3:
                        ct_t = self._infer_expr_mojo_type(node.args[2])
                        if ct_t not in ("Int", "Bool"):
                            raise ASTTranspileError("str.replace() count must be int")
                        cc = self.visit_expr(node.args[2])
                        cv = f"(1 if {cc} else 0)" if ct_t == "Bool" else cc
                        return f"_utf8_replace_str({s_sl}, {o_sl}, {n_sl}, True, {cv})"
                    return f"_utf8_replace_str({s_sl}, {o_sl}, {n_sl}, False, -1)"
                elif node.func.attr in ("partition", "rpartition"):
                    attr = node.func.attr
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError(f"str.{attr}() expects exactly 1 positional separator argument")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .{attr}()")
                    sep_t = self._infer_expr_mojo_type(node.args[0])
                    if sep_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"str.{attr}() separator must be str")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    sep_sl = self._emit_utf8_slice_expr(node.args[0])
                    helper = "_utf8_partition_str" if attr == "partition" else "_utf8_rpartition_str"
                    return f"{helper}({s_sl}, {sep_sl})"
                elif node.func.attr == "split":
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .split()")
                    if len(node.args) > 2:
                        raise ASTTranspileError("str.split() takes at most 2 positional arguments")
                    sep_n: Optional[ast.expr] = node.args[0] if len(node.args) >= 1 else None
                    max_n: Optional[ast.expr] = node.args[1] if len(node.args) >= 2 else None
                    for kw in node.keywords:
                        if kw.arg == "sep" and sep_n is None:
                            sep_n = kw.value
                        elif kw.arg == "maxsplit" and max_n is None:
                            max_n = kw.value
                        else:
                            raise ASTTranspileError(f"Unsupported keyword argument in str.split(): {kw.arg}")
                    if max_n is None:
                        max_c = "-1"
                    else:
                        mt_k = self._infer_expr_mojo_type(max_n)
                        if mt_k not in ("Int", "Bool"):
                            raise ASTTranspileError("str.split() maxsplit must be int")
                        mc = self.visit_expr(max_n)
                        max_c = f"(1 if {mc} else 0)" if mt_k == "Bool" else mc
                    # Fuse x.replace(c1, c2).split(c2) when c1, c2 are single-byte ASCII literals
                    if (
                        isinstance(node.func.value, ast.Call)
                        and isinstance(node.func.value.func, ast.Attribute)
                        and node.func.value.func.attr == "replace"
                        and not node.func.value.keywords
                        and len(node.func.value.args) == 2
                        and isinstance(sep_n, ast.Constant)
                        and isinstance(sep_n.value, str)
                        and len(sep_n.value) == 1
                        and ord(sep_n.value) < 128
                        and isinstance(node.func.value.args[0], ast.Constant)
                        and isinstance(node.func.value.args[0].value, str)
                        and len(node.func.value.args[0].value) == 1
                        and ord(node.func.value.args[0].value) < 128
                        and isinstance(node.func.value.args[1], ast.Constant)
                        and node.func.value.args[1].value == sep_n.value
                        and self._infer_expr_mojo_type(node.func.value.func.value) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
                    ):
                        inner_sl = self._emit_utf8_slice_expr(node.func.value.func.value)
                        b1 = ord(node.func.value.args[0].value)
                        b2 = ord(sep_n.value)
                        return f"_utf8_split_2bytes_vec({inner_sl}, UInt8({b1}), UInt8({b2}), {max_c})"
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    if sep_n is None or (isinstance(sep_n, ast.Constant) and sep_n.value is None):
                        return f"_utf8_split_vec({s_sl}, False, '', {max_c})"
                    st_k = self._infer_expr_mojo_type(sep_n)
                    if st_k not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError("str.split() separator must be str or None")
                    sep_sl = self._emit_utf8_slice_expr(sep_n)
                    return f"_utf8_split_vec({s_sl}, True, {sep_sl}, {max_c})"
                elif node.func.attr in ("lower", "upper"):
                    if node.keywords or node.args:
                        raise ASTTranspileError(f"str.{node.func.attr}() takes no arguments")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .{node.func.attr}()")
                    to_up = "True" if node.func.attr == "upper" else "False"
                    if (
                        isinstance(node.func.value, ast.Call)
                        and isinstance(node.func.value.func, ast.Attribute)
                        and node.func.value.func.attr in ("strip", "lstrip", "rstrip")
                        and not node.func.value.keywords
                        and len(node.func.value.args) <= 1
                        and self._infer_expr_mojo_type(node.func.value.func.value) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint")
                    ):
                        st_call = node.func.value
                        st_attr = st_call.func.attr  # type: ignore[union-attr]
                        do_l = "True" if st_attr in ("strip", "lstrip") else "False"
                        do_r = "True" if st_attr in ("strip", "rstrip") else "False"
                        inner_sl = self._emit_utf8_slice_expr(st_call.func.value)  # type: ignore[union-attr]
                        if not st_call.args or (isinstance(st_call.args[0], ast.Constant) and st_call.args[0].value is None):
                            return f"_utf8_strip_ascii_case({inner_sl}, {do_l}, {do_r}, False, '', {to_up})"
                        if self._infer_expr_mojo_type(st_call.args[0]) in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                            c_sl = self._emit_utf8_slice_expr(st_call.args[0])
                            return f"_utf8_strip_ascii_case({inner_sl}, {do_l}, {do_r}, True, {c_sl}, {to_up})"
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    return f"_utf8_ascii_case({s_sl}, {to_up})"
                elif node.func.attr in ("isascii", "isdigit", "isalpha", "isalnum", "isspace"):
                    if node.keywords or node.args:
                        raise ASTTranspileError(f"str.{node.func.attr}() takes no arguments")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .{node.func.attr}()")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    k_id = {"isascii": 0, "isdigit": 1, "isalpha": 2, "isalnum": 3, "isspace": 4}[node.func.attr]
                    return f"_utf8_ascii_pred({s_sl}, {k_id})"
                elif node.func.attr in ("removeprefix", "removesuffix"):
                    attr = node.func.attr
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError(f"str.{attr}() expects 1 positional argument")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    arg_t = self._infer_expr_mojo_type(node.args[0])
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") or arg_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported types for str.{attr}()")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    p_sl = self._emit_utf8_slice_expr(node.args[0])
                    hlp = "_utf8_removeprefix" if attr == "removeprefix" else "_utf8_removesuffix"
                    return f"{hlp}({s_sl}, {p_sl})"
                elif node.func.attr == "zfill":
                    if node.keywords or len(node.args) != 1:
                        raise ASTTranspileError("str.zfill() expects 1 positional argument")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    wt = self._infer_expr_mojo_type(node.args[0])
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") or wt not in ("Int", "Bool"):
                        raise ASTTranspileError("Unsupported argument types for str.zfill()")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    wc = self.visit_expr(node.args[0])
                    wi = f"(1 if {wc} else 0)" if wt == "Bool" else wc
                    return f"_utf8_zfill({s_sl}, {wi})"
                elif node.func.attr in ("capitalize", "swapcase"):
                    attr = node.func.attr
                    if node.keywords or node.args:
                        raise ASTTranspileError(f"str.{attr}() takes no arguments")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .{attr}()")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    hlp = "_utf8_ascii_capitalize" if attr == "capitalize" else "_utf8_ascii_swapcase"
                    return f"{hlp}({s_sl})"
                elif node.func.attr in ("ljust", "rjust", "center"):
                    attr = node.func.attr
                    if node.keywords or not (1 <= len(node.args) <= 2):
                        raise ASTTranspileError(f"str.{attr}() expects 1 or 2 positional arguments")
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    wt = self._infer_expr_mojo_type(node.args[0])
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") or wt not in ("Int", "Bool"):
                        raise ASTTranspileError(f"Unsupported argument types for str.{attr}()")
                    if len(node.args) == 2:
                        ft = self._infer_expr_mojo_type(node.args[1])
                        if ft not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                            raise ASTTranspileError(f"Unsupported fillchar type '{ft}' for str.{attr}()")
                        fill_sl = self._emit_utf8_slice_expr(node.args[1])
                    else:
                        fill_sl = "' '"
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    wc = self.visit_expr(node.args[0])
                    wi = f"(1 if {wc} else 0)" if wt == "Bool" else wc
                    mode_id = {"ljust": 0, "rjust": 1, "center": 2}[attr]
                    return f"_utf8_pad({s_sl}, {wi}, {fill_sl}, {mode_id})"
                elif node.func.attr == "rsplit":
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .rsplit()")
                    if len(node.args) > 2:
                        raise ASTTranspileError("str.rsplit() takes at most 2 positional arguments")
                    sep_n: Optional[ast.expr] = node.args[0] if len(node.args) >= 1 else None
                    max_n: Optional[ast.expr] = node.args[1] if len(node.args) >= 2 else None
                    for kw in node.keywords:
                        if kw.arg == "sep" and sep_n is None:
                            sep_n = kw.value
                        elif kw.arg == "maxsplit" and max_n is None:
                            max_n = kw.value
                        else:
                            raise ASTTranspileError(f"Unsupported keyword argument in str.rsplit(): {kw.arg}")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    if max_n is None:
                        max_c = "-1"
                    else:
                        mt_k = self._infer_expr_mojo_type(max_n)
                        if mt_k not in ("Int", "Bool"):
                            raise ASTTranspileError("str.rsplit() maxsplit must be int")
                        mc = self.visit_expr(max_n)
                        max_c = f"(1 if {mc} else 0)" if mt_k == "Bool" else mc
                    if sep_n is None or (isinstance(sep_n, ast.Constant) and sep_n.value is None):
                        return f"_utf8_rsplit_vec({s_sl}, False, '', {max_c})"
                    st_k = self._infer_expr_mojo_type(sep_n)
                    if st_k not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError("str.rsplit() separator must be str or None")
                    sep_sl = self._emit_utf8_slice_expr(sep_n)
                    return f"_utf8_rsplit_vec({s_sl}, True, {sep_sl}, {max_c})"
                elif node.func.attr == "splitlines":
                    recv_t = self._infer_expr_mojo_type(node.func.value)
                    if recv_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        raise ASTTranspileError(f"Unsupported receiver type '{recv_t}' for .splitlines()")
                    if len(node.args) > 1:
                        raise ASTTranspileError("str.splitlines() takes at most 1 positional argument")
                    ke_n: Optional[ast.expr] = node.args[0] if len(node.args) == 1 else None
                    for kw in node.keywords:
                        if kw.arg == "keepends" and ke_n is None:
                            ke_n = kw.value
                        else:
                            raise ASTTranspileError(f"Unsupported keyword argument in str.splitlines(): {kw.arg}")
                    s_sl = self._emit_utf8_slice_expr(node.func.value)
                    if ke_n is None:
                        ke_c = "False"
                    else:
                        kt = self._infer_expr_mojo_type(ke_n)
                        kc = self.visit_expr(ke_n)
                        ke_c = kc if kt == "Bool" else f"_py_bool({kc})"
                    return f"_utf8_splitlines_vec({s_sl}, {ke_c})"
                elif node.func.attr in ("count", "index", "find", "rfind", "rindex"):
                    attr = node.func.attr
                    if node.keywords:
                        raise ASTTranspileError(f"{attr}() takes no keyword arguments")
                    recv_node = node.func.value
                    recv_name = self._resolve_var_name(recv_node.id) if isinstance(recv_node, ast.Name) else None
                    if recv_name and (recv_name in self.stack_reused_lists or recv_name in self.unicode_ptr_vars):
                        raise ASTTranspileError(f"{attr}() not supported on special internal buffer '{recv_name}'")
                    recv_t = self._infer_expr_mojo_type(recv_node)

                    def _opt_slice_bound(arg_n: ast.expr) -> Tuple[str, str]:
                        if isinstance(arg_n, ast.Constant) and arg_n.value is None:
                            return "False", "0"
                        at = self._infer_expr_mojo_type(arg_n)
                        if at not in ("Int", "Bool"):
                            raise ASTTranspileError(f"{attr}() slice indices must be integer or None")
                        ac = self.visit_expr(arg_n)
                        return "True", (f"(1 if {ac} else 0)" if at == "Bool" else ac)

                    hs, sv = _opt_slice_bound(node.args[1]) if len(node.args) >= 2 else ("False", "0")
                    he, ev = _opt_slice_bound(node.args[2]) if len(node.args) >= 3 else ("False", "0")

                    if recv_t in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                        if not (1 <= len(node.args) <= 3):
                            raise ASTTranspileError(f"str.{attr}() expects 1 to 3 positional arguments")
                        sub_node = node.args[0]
                        sub_t = self._infer_expr_mojo_type(sub_node)
                        if sub_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                            raise ASTTranspileError(f"str.{attr}() substring argument must be str")
                        sp, sbl, scp = self._emit_utf8_span_args(recv_node)
                        np_, nbl, ncp = self._emit_utf8_span_args(sub_node)
                        helper_nm = {
                            "count": "_utf8_count_raw",
                            "index": "_utf8_index_raw",
                            "find": "_utf8_find_raw",
                            "rfind": "_utf8_rfind_raw",
                            "rindex": "_utf8_rindex_raw",
                        }[attr]
                        return f"{helper_nm}({sp}, {sbl}, {scp}, {np_}, {nbl}, {ncp}, {hs}, {sv}, {he}, {ev})"
                    if attr in ("find", "rfind", "rindex"):
                        raise ASTTranspileError(f"{attr}() is only supported on str")

                    is_ptr = bool(recv_name and recv_name in self.active_ptr_lens)
                    if is_ptr or recv_t == "_PyListStrView" or (recv_t and recv_t.startswith("List[") and recv_t.endswith("]")):
                        max_args = 1 if attr == "count" else 3
                        if not (1 <= len(node.args) <= max_args):
                            raise ASTTranspileError(f"list.{attr}() invalid positional argument count")
                        val_node = node.args[0]
                        val_t = self._infer_expr_mojo_type(val_node)
                        if recv_t == "_PyListStrView":
                            if val_t not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint"):
                                raise ASTTranspileError(f"list.{attr}() requires str target for list[str]")
                            v_sl = self._emit_utf8_slice_expr(val_node)
                            recv_code = self.visit_expr(recv_node)
                            if attr == "count":
                                return f"_py_list_count_strview({recv_code}, {v_sl})"
                            return f"_py_list_index_strview({recv_code}, {v_sl}, {hs}, {sv}, {he}, {ev})"
                        elem_t = self._iter_elem_mojo_type(recv_node, recv_t)
                        if elem_t not in ("Int", "Float64", "Bool", "String", "_PyStr"):
                            raise ASTTranspileError(f"list.{attr}() unsupported element type '{elem_t}'")
                        val_node = node.args[0]
                        val_t = self._infer_expr_mojo_type(val_node)
                        raw_v = self.visit_expr(val_node)
                        if elem_t in ("Int", "Bool"):
                            if val_t not in ("Int", "Bool"):
                                raise ASTTranspileError(f"list.{attr}() requires compatible int/bool target")
                            v_code = f"(1 if {raw_v} else 0)" if val_t == "Bool" else raw_v
                            tag = "int" if elem_t == "Int" else "bool"
                        elif elem_t == "Float64":
                            if val_t == "Float64":
                                v_code = raw_v
                            elif val_t == "Bool":
                                v_code = f"(1.0 if {raw_v} else 0.0)"
                            elif val_t == "Int":
                                v_code = f"_py_exact_int_to_float({raw_v})"
                            else:
                                raise ASTTranspileError(f"list.{attr}() requires numeric target for list[float]")
                            tag = "float"
                        else:
                            if val_t not in ("String", "_PyStr", "_ByteSpan", "_StrView"):
                                raise ASTTranspileError(f"list.{attr}() requires str target for list[str]")
                            v_code = f"{raw_v}.to_string()" if val_t in ("_PyStr", "_ByteSpan", "_StrView") else raw_v
                            tag = "pystr" if elem_t == "_PyStr" else "str"
                        recv_code = self.visit_expr(recv_node)
                        if is_ptr:
                            ptr_len = self.active_ptr_lens[recv_name]  # type: ignore[index]
                            if recv_name in self.active_ptr_strides:
                                st_e = self.active_ptr_strides[recv_name]
                                if attr == "count":
                                    return f"_py_sptr_count_{tag}({recv_code}, {ptr_len}, {st_e}, {v_code})"
                                return f"_py_sptr_index_{tag}({recv_code}, {ptr_len}, {st_e}, {v_code}, {hs}, {sv}, {he}, {ev})"
                            if attr == "count":
                                return f"_py_ptr_count_{tag}({recv_code}, {ptr_len}, {v_code})"
                            return f"_py_ptr_index_{tag}({recv_code}, {ptr_len}, {v_code}, {hs}, {sv}, {he}, {ev})"
                        if attr == "count":
                            return f"_py_list_count_{tag}({recv_code}, {v_code})"
                        return f"_py_list_index_{tag}({recv_code}, {v_code}, {hs}, {sv}, {he}, {ev})"

                    raise ASTTranspileError(f"Unsupported receiver type for .{attr}(): {recv_t}")
                elif isinstance(node.func.value, ast.Name) and node.func.value.id == "math":
                    if not _return_origin.native_math_call(node):
                        return "_unqualified_math()"
                    fn_name = node.func.attr
                    if fn_name == "trunc":
                        args = [self.visit_expr(a) for a in node.args]
                    else:
                        args = [f"_math_operand({self.visit_expr(a)})" for a in node.args]
                    helper = "_checked_sqrt" if fn_name == "sqrt" else f"_checked_math_{fn_name}"
                    return f"{helper}({', '.join(args)})"
                else:
                    raise ASTTranspileError(f"Unsupported method call: {ast.dump(node.func)}")
            else:
                raise ASTTranspileError(f"Unsupported function call expression: {type(node.func).__name__}")

        elif isinstance(node, ast.JoinedStr):
            want_ptr_f = self._want_direct_pystr
            self._want_direct_pystr = False
            if not node.values:
                return 'String("")'
            spec_parts = []
            est_cap = 0
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    if part.value != "":
                        spec_parts.append(("lit", part.value))
                        est_cap += len(part.value.encode("utf-8"))
                elif isinstance(part, ast.FormattedValue):
                    if part.conversion not in (-1, ord("s")):
                        raise ASTTranspileError("f-string !r/!a conversions require Python fallback")
                    vt = self._infer_expr_mojo_type(part.value)
                    if vt not in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint", "Int", "Float64", "Bool"):
                        raise ASTTranspileError(f"Unsupported f-string value type '{vt}'")
                    if part.conversion == ord("s") and part.format_spec is not None:
                        raise ASTTranspileError("f-string !s with format spec requires Python fallback")
                    fspec = self._parse_fstring_spec(part, vt)
                    spec_parts.append(("val", part.value, vt, fspec))
                    est_cap += 24 if vt == "Float64" else (12 if vt == "Int" else (5 if vt == "Bool" else 16))
                else:
                    raise ASTTranspileError("Unsupported f-string component")
            if not spec_parts:
                return 'String("")'
            def _fmt_single_part(vnode: ast.expr, vt: str, fspec: Optional[Tuple]) -> str:
                if fspec is not None and fspec[0] == "str" and fspec[1] > 0:
                    s_sl = self._emit_utf8_slice_expr(vnode)
                    return f"_capi_format_str_spec({s_sl}, {fspec[1]}, {fspec[2]}, UInt8({fspec[3]}))"
                vc = self.visit_expr(vnode)
                if vt == "String":
                    return vc
                if vt in ("_PyStr", "_ByteSpan", "_StrView"):
                    return f"{vc}.to_string()"
                if vt == "Codepoint":
                    return f"String({vc})"
                if vt == "Int":
                    if fspec is not None and fspec[0] == "int":
                        _, b, up, alt, sm, al, fb, w = fspec
                        return f"_capi_format_int_spec({vc}, {b}, {up}, {alt}, {sm}, {al}, UInt8({fb}), {w})"
                    return f"String({vc})"
                if vt == "Float64":
                    if fspec is not None and fspec[0] == "float":
                        _, fc, pr, flg, sm, al, fb, w = fspec
                        return f"_capi_format_float_spec({vc}, UInt8({fc}), {pr}, {flg}, {sm}, {al}, UInt8({fb}), {w})"
                    return f"_capi_format_float({vc}, UInt8(114), 0, 2)"
                if fspec is not None and fspec[0] == "int":
                    _, b, up, alt, sm, al, fb, w = fspec
                    return f"_capi_format_int_spec((1 if {vc} else 0), {b}, {up}, {alt}, {sm}, {al}, UInt8({fb}), {w})"
                return f"(String('True') if {vc} else String('False'))"

            if len(spec_parts) == 1:
                sp0 = spec_parts[0]
                if sp0[0] == "lit":
                    return f"String({repr(sp0[1])})"
                res0 = _fmt_single_part(sp0[1], sp0[2], sp0[3])
                return res0 if res0.startswith("String(") else f"String({res0})" if sp0[2] in ("String", "_PyStr", "_ByteSpan", "_StrView", "Codepoint") and sp0[3] is None else res0
            if self._no_pre_stmt_depth == 0:
                ind = self.indent()
                buf_v = self._next_tmp("_fb")
                init_c = max(64, est_cap) if est_cap > 256 else 64
                self._pre_stmt_lines.append(f"{ind}var {buf_v}: _ByteBuf = _ByteBuf({init_c})")
                for sp in spec_parts:
                    if sp[0] == "lit":
                        self._emit_bytebuf_write_lit(buf_v, sp[1], ind)
                    else:
                        self._emit_bytebuf_write_expr(buf_v, sp[1], sp[2], ind, sp[3])
                return self._finish_bytebuf_value(buf_v, ind, want_ptr_f, "_fs")

            pieces: List[str] = []
            for sp in spec_parts:
                if sp[0] == "lit":
                    pieces.append(f"String({repr(sp[1])})")
                else:
                    pieces.append(_fmt_single_part(sp[1], sp[2], sp[3]))
            if len(pieces) == 2:
                return f"({pieces[0]} + {pieces[1]})"
            return f'_str_join(String(""), [{", ".join(pieces)}])'

        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "math":
                _math_const_exprs = {
                    "pi": "3.141592653589793",
                    "e": "2.718281828459045",
                    "tau": "6.283185307179586",
                    "inf": "bitcast[DType.float64](UInt64(0x7ff0000000000000))",
                    "nan": "bitcast[DType.float64](UInt64(0x7ff8000000000000))",
                }
                if node.attr in _math_const_exprs:
                    return _math_const_exprs[node.attr]
                raise ASTTranspileError(f"Unsupported math attribute 'math.{node.attr}'")
            val = self.visit_expr(node.value)
            return f"{val}.{node.attr}"

        else:
            raise ASTTranspileError(f"Unsupported expression type: {type(node).__name__}")

    def visit_op(self, op: ast.operator) -> str:
        op_map = {
            ast.Add: "+",
            ast.Sub: "-",
            ast.Mult: "*",
            ast.Div: "/",
            ast.FloorDiv: "//",
            ast.Mod: "%",
            ast.Pow: "**",
            ast.BitAnd: "&",
            ast.BitOr: "|",
            ast.BitXor: "^",
            ast.LShift: "<<",
            ast.RShift: ">>",
        }
        for cls, sym in op_map.items():
            if isinstance(op, cls):
                return sym
        raise ASTTranspileError(f"Unsupported binary operator: {type(op).__name__}")

    def visit_cmp_op(self, op: ast.cmpop) -> str:
        cmp_map = {
            ast.Eq: "==",
            ast.NotEq: "!=",
            ast.Lt: "<",
            ast.LtE: "<=",
            ast.Gt: ">",
            ast.GtE: ">=",
        }
        for cls, sym in cmp_map.items():
            if isinstance(op, cls):
                return sym
        raise ASTTranspileError(f"Unsupported comparison operator: {type(op).__name__}")


_MOJO_BODY_MARKER = "# --- hotloop module body ---\n"
_MOJO_STD_IMPORTS: Tuple[Tuple[str, Tuple[str, ...], bool], ...] = (
    ("from std.python", ("Python", "PythonObject"), True),
    ("from std.python._cpython", ("PyObjectPtr",), True),
    ("from std.python.bindings", ("PythonModuleBuilder",), True),
    ("from std.bit", ("count_leading_zeros", "count_trailing_zeros", "pop_count"), False),
    ("from std.collections", ("Dict", "List",), False),
    ("from std.utils", ("StaticTuple",), False),
    ("from std.ffi", ("c_int", "c_double", "external_call"), False),
    ("from std.memory", ("Pointer", "UnsafePointer", "bitcast", "stack_allocation"), False),
    ("from std.os", ("abort",), True),
    ("from std.sys", ("llvm_intrinsic",), False),
    ("from std.sys.info", ("CompilationTarget",), False),
)
_MOJO_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_MOJO_MATH_RE = re.compile(r"\bmath\.")


def _init_preamble_index() -> Tuple[str, List[Tuple[str, str, Set[str], Tuple[str, ...]]], Optional[re.Pattern], Set[str]]:
    """Pre-index CHECKED_HELPERS_MOJO for tree-shaking and hotloop_rt precompilation."""
    raw_lines = [
        line for line in CHECKED_HELPERS_MOJO.splitlines()
        if not re.match(r"^(?:from|import)\s+std\.", line)
    ]
    starts = [
        idx for idx, line in enumerate(raw_lines)
        if re.match(r"^(?:def|struct|comptime)\s+[A-Za-z0-9_]+", line)
    ]
    ranges: List[Tuple[int, int]] = []
    for pos, st in enumerate(starts):
        b_start = st
        while b_start > 0 and (raw_lines[b_start - 1].startswith("@") or raw_lines[b_start - 1].startswith("#")):
            b_start -= 1
        if ranges and b_start < ranges[-1][1]:
            b_start = ranges[-1][1]
        if pos + 1 < len(starts):
            b_end = starts[pos + 1]
            while b_end > st + 1 and (raw_lines[b_end - 1].startswith("@") or raw_lines[b_end - 1].startswith("#")):
                b_end -= 1
        else:
            b_end = len(raw_lines)
        ranges.append((b_start, b_end))
    _REQ_OVERLOAD_TYPES = ("_StrView", "_PyListStrView", "_PyStr", "_ByteSpan", "Dict", "String")
    blocks: List[Tuple[str, str, Set[str], Tuple[str, ...]]] = []
    for a, b in ranges:
        blk = "\n".join(raw_lines[a:b]).strip()
        m = re.search(r"^(?:def|struct|comptime)\s+([A-Za-z0-9_]+)", blk, re.M)
        if m is None:
            continue
        nm = m.group(1)
        req_types: Tuple[str, ...] = ()
        if nm in ("_len", "_py_bool"):
            sig_line = blk[m.start():].splitlines()[0]
            sig_idents = set(_MOJO_IDENT_RE.findall(sig_line))
            req_types = tuple(t for t in _REQ_OVERLOAD_TYPES if t in sig_idents)
        blocks.append((nm, blk, set(_MOJO_IDENT_RE.findall(blk)), req_types))
    no_imports = "\n".join(raw_lines).strip()
    priv_decls = sorted(
        {m.group(1) for m in re.finditer(r"^(?:def|struct|comptime)\s+(_[A-Za-z0-9_]+)\b", no_imports, re.M)},
        key=len,
        reverse=True,
    )
    decl_re = (
        re.compile(r"(?<![.\"\'])(?<!var )\b(" + "|".join(re.escape(d) for d in priv_decls) + r")\b(?![\"\'])")
        if priv_decls else None
    )
    hlrt_exports = {f"hlrt{d}" for d in priv_decls}
    return no_imports, blocks, decl_re, hlrt_exports


_HELPERS_NO_IMPORTS, _HELPER_BLOCKS, _HELPER_DECL_RE, _HLRT_EXPORTS = _init_preamble_index()


def _format_std_imports(code_text: str, *, include_all: bool = False) -> str:
    tokens = set(_MOJO_IDENT_RE.findall(code_text))
    imps: List[str] = []
    for mod, items, req in _MOJO_STD_IMPORTS:
        used = [it for it in items if include_all or req or it in tokens]
        if used:
            imps.append(f"{mod} import {', '.join(used)}")
    if include_all or _MOJO_MATH_RE.search(code_text):
        imps.append("import std.math as math")
    return "\n".join(imps)


def tree_shake_preamble(body_text: str) -> str:
    """Emit a minimal standalone Mojo module retaining only referenced runtime helpers and imports."""
    needed = set(_MOJO_IDENT_RE.findall(body_text))
    kept: Set[int] = set()
    changed = True
    while changed:
        changed = False
        for idx, (nm, _blk, idents, req_types) in enumerate(_HELPER_BLOCKS):
            if idx not in kept and nm in needed and all(rt in needed for rt in req_types):
                kept.add(idx)
                needed |= idents
                changed = True
    helpers_text = "\n\n".join(_HELPER_BLOCKS[i][1] for i in range(len(_HELPER_BLOCKS)) if i in kept)
    combined = f"{helpers_text}\n\n{body_text}" if helpers_text else body_text
    imports_text = _format_std_imports(combined)
    if helpers_text:
        return f"{imports_text}\n\n{helpers_text}\n\n{_MOJO_BODY_MARKER}{body_text}"
    return f"{imports_text}\n\n{_MOJO_BODY_MARKER}{body_text}"


def build_hotloop_rt_source() -> str:
    """Return canonical Mojo package source for precompiled hotloop_rt.mojoc."""
    rt_body = (
        _HELPER_DECL_RE.sub(lambda m: "hlrt" + m.group(1), _HELPERS_NO_IMPORTS)
        if _HELPER_DECL_RE is not None else _HELPERS_NO_IMPORTS
    )
    return f"{_format_std_imports(_HELPERS_NO_IMPORTS, include_all=True)}\n\n{rt_body}\n"


def prepare_mojoc_module(mojo_source: str) -> Optional[Tuple[str, List[str]]]:
    """Rewrite a generated Mojo module into a thin module importing precompiled hotloop_rt."""
    idx = mojo_source.find(_MOJO_BODY_MARKER)
    if idx < 0:
        return None
    body_text = mojo_source[idx + len(_MOJO_BODY_MARKER):]
    rewritten_body = (
        _HELPER_DECL_RE.sub(lambda m: "hlrt" + m.group(1), body_text)
        if _HELPER_DECL_RE is not None else body_text
    )
    used_rt = sorted(set(_MOJO_IDENT_RE.findall(rewritten_body)) & _HLRT_EXPORTS)
    imports_text = _format_std_imports(rewritten_body)
    if used_rt:
        rt_imp = f"\nfrom hotloop_rt import {', '.join(used_rt)}"
    else:
        rt_imp = ""
    return f"{imports_text}{rt_imp}\n\n{_MOJO_BODY_MARKER}{rewritten_body}", used_rt


def transpile_python_to_mojo(source_code: str, mod_name: str) -> str:
    """Parses Python source, finds ALL @hotloop functions and helpers, and transpiles them into a unified Mojo module."""
    tree = ast.parse(source_code)
    hotloop_nodes = []
    helper_nodes = []
    all_func_names = set()

    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            all_func_names.add(node.name)
            is_hotloop = any(
                (isinstance(d, ast.Name) and d.id == "hotloop") or
                (isinstance(d, ast.Attribute) and d.attr == "hotloop") or
                (isinstance(d, ast.Call) and (
                    (isinstance(d.func, ast.Name) and d.func.id == "hotloop") or
                    (isinstance(d.func, ast.Attribute) and d.func.attr == "hotloop")
                ))
                for d in node.decorator_list
            )
            if is_hotloop:
                hotloop_nodes.append(node)
            else:
                helper_nodes.append(node)

    # If no explicit @hotloop decorator, default to all functions if only 1 exists
    target_nodes = hotloop_nodes if hotloop_nodes else (helper_nodes if len(helper_nodes) == 1 else [])
    if not target_nodes:
        raise ASTTranspileError("No @hotloop-decorated function found in source file.")

    if not hotloop_nodes and len(helper_nodes) == 1:
        helper_nodes = []

    # Withhold an entry if copying its list arguments can change Python behavior.
    # Propagate the restriction to native callers before generating any wrappers.
    restricted = set()
    calls = {}
    for node in (*helper_nodes, *target_nodes):
        fn_calls = {
            call.func.id for call in _opt_analysis.fast_walk(node)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
        }
        for call in _opt_analysis.fast_walk(node):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id in ("min", "max"):
                for kw in call.keywords:
                    if kw.arg == "key" and isinstance(kw.value, ast.Name):
                        fn_calls.add(kw.value.id)
        calls[node.name] = fn_calls
        for arg in node.args.args:
            if arg.annotation and parse_type_annotation(arg.annotation)[2] is not None:
                if not _borrowed_list_is_read_only(node, arg.arg):
                    restricted.add(node.name)
        if any(isinstance(item, (ast.For, ast.While)) and item.orelse for item in _opt_analysis.fast_walk(node)):
            restricted.add(node.name)
    while callers := {name for name, targets in calls.items() if targets & restricted} - restricted:
        restricted.update(callers)

    try:
        layout = _provenance.Layout(source_code,[*helper_nodes,*target_nodes])
    except (ValueError,TypeError) as exc:
        raise ASTTranspileError(f"Unproven Python code mapping: {exc}") from exc
    return_origins = _return_origin.analyze([*helper_nodes, *target_nodes],layout)
    # An unproven helper must not be reached through an otherwise fresh return.
    # Its native value may also differ (for example Python's operand-selecting or).
    for name, plan in return_origins.items():
        pending=list(calls[name])
        visited=set()
        while pending:
            callee=pending.pop()
            if callee==name:
                plan.reason="Python recursion semantics require Python"
                break
            if callee not in visited:
                visited.add(callee)
                pending.extend(calls.get(callee,()))
    unproven = {name for name, plan in return_origins.items() if plan.reason}
    while callers := {name for name, targets in calls.items() if targets & unproven} - unproven:
        for name in callers:
            return_origins[name].reason = "callee return semantics are unproven"
        unproven.update(callers)
    func_pystr_params, func_pystr_list_params = _opt_analysis.collect_pystr_params_and_lists(
        [*helper_nodes, *target_nodes],
        parse_type_annotation,
        return_origins,
        _borrowed_list_is_read_only,
    )
    all_nodes_list = [*helper_nodes, *target_nodes]
    func_map = {fn.name: fn for fn in all_nodes_list}
    bytespan_helpers = _opt_analysis.collect_bytespan_bool_helpers(all_nodes_list, parse_type_annotation)
    byte_stream_plans: Dict[str, Dict[str, Any]] = {}
    bytespan_helpers_called: Set[str] = set()
    for fn in all_nodes_list:
        ro_plan = return_origins.get(fn.name)
        has_slice_list = getattr(ro_plan, "slice_list_str", None) is not None if ro_plan is not None else False
        if not has_slice_list and fn.name not in restricted:
            bs_plan = _opt_analysis.analyze_utf8_byte_stream(fn, bytespan_helpers, parse_type_annotation)
            if bs_plan is not None:
                byte_stream_plans[fn.name] = bs_plan
                bytespan_helpers_called |= bs_plan["span_helpers_called"]

    helper_names_set = {fn.name for fn in helper_nodes}
    func_strview_params = _opt_analysis.collect_strview_params(
        all_nodes_list, parse_type_annotation, func_pystr_params, byte_stream_plans, return_origins
    )
    # Fixed-point safety filter: helper parameters may stay _StrView only when every
    # call site supplies a caller _StrView parameter or a static str literal.
    while True:
        sv_demoted = False
        for caller_fn in all_nodes_list:
            caller_sv = func_strview_params.get(caller_fn.name, set())
            caller_reassigned = _collect_reassigned_vars(caller_fn)
            caller_param_idx = {arg.arg: idx for idx, arg in enumerate(caller_fn.args.args)}
            for sub in _opt_analysis.fast_walk(caller_fn):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    callee = sub.func.id
                    if callee not in func_strview_params or not func_strview_params[callee]:
                        continue
                    if sub.keywords:
                        func_strview_params[callee].clear()
                        sv_demoted = True
                        continue
                    for a_idx, a_node in enumerate(sub.args):
                        if a_idx not in func_strview_params[callee]:
                            continue
                        is_caller_sv = (
                            isinstance(a_node, ast.Name)
                            and caller_param_idx.get(a_node.id) in caller_sv
                            and a_node.id not in caller_reassigned
                        )
                        is_str_lit = isinstance(a_node, ast.Constant) and isinstance(a_node.value, str)
                        if not (is_caller_sv or is_str_lit):
                            func_strview_params[callee].discard(a_idx)
                            sv_demoted = True
        if not sv_demoted:
            break
    # Promote immutable `str` params in stack-safe DP functions used solely for len() + char compare/ord to _StrView.
    _dp_sv_promoted: Dict[str, Set[int]] = {}
    for _fn in all_nodes_list:
        _ps_p = func_pystr_params.get(_fn.name)
        if not _ps_p or _fn.name in restricted:
            continue
        _dp_p = _opt_analysis.analyze_fixed_dp_lists(_fn)
        if _dp_p is None or not _dp_p["stack_safe"]:
            continue
        _min_decl = min(_dp_p["decl_indices"])
        _fmod = ast.Module(body=_fn.body, type_ignores=[])
        _fpm: Dict[int, ast.AST] = {}
        for _pp in _opt_analysis.fast_walk(_fmod):
            for _cc in ast.iter_child_nodes(_pp):
                _fpm[id(_cc)] = _pp
        _mut_all = _collect_reassigned_vars(_fn)
        _cp_cands = _collect_codepoint_vars(_fn, {arg.arg for arg in _fn.args.args})
        for _pi in list(_ps_p):
            if _pi >= len(_fn.args.args):
                continue
            _pnm = _fn.args.args[_pi].arg
            if _pnm in _mut_all:
                continue
            _ok_dp_sv = True
            _has_sub_dp = False
            for _nd in _opt_analysis.fast_walk(_fmod):
                if not (isinstance(_nd, ast.Name) and _nd.id == _pnm and isinstance(_nd.ctx, ast.Load)):
                    continue
                _par = _fpm.get(id(_nd))
                if isinstance(_par, ast.Call) and isinstance(_par.func, ast.Name) and _par.func.id == "len" and _par.args == [_nd] and not _par.keywords:
                    continue
                if isinstance(_par, ast.Subscript) and _par.value is _nd and not isinstance(_par.slice, ast.Slice):
                    _has_sub_dp = True
                    _spar = _fpm.get(id(_par))
                    if isinstance(_spar, ast.Compare):
                        continue
                    if isinstance(_spar, ast.Call) and isinstance(_spar.func, ast.Name) and _spar.func.id in ("ord", "int") and _spar.args == [_par]:
                        continue
                    _tgnm = None
                    if isinstance(_spar, ast.AnnAssign) and isinstance(_spar.target, ast.Name) and _spar.target.id in _cp_cands:
                        _tgnm = _spar.target.id
                    elif isinstance(_spar, ast.Assign) and len(_spar.targets) == 1 and isinstance(_spar.targets[0], ast.Name) and _spar.targets[0].id in _cp_cands:
                        _tgnm = _spar.targets[0].id
                    if _tgnm is not None:
                        _ch_ok = all(
                            isinstance(_fpm.get(id(_cn)), ast.Compare)
                            or (isinstance(_fpm.get(id(_cn)), ast.Call) and isinstance(_fpm.get(id(_cn)).func, ast.Name) and _fpm.get(id(_cn)).func.id in ("ord", "int"))
                            for _cn in _opt_analysis.fast_walk(_fmod)
                            if isinstance(_cn, ast.Name) and _cn.id == _tgnm and isinstance(_cn.ctx, ast.Load)
                        )
                        if _ch_ok:
                            continue
                _ok_dp_sv = False
                break
            if _ok_dp_sv and _has_sub_dp:
                _ps_p.discard(_pi)
                func_strview_params.setdefault(_fn.name, set()).add(_pi)
                _dp_sv_promoted.setdefault(_fn.name, set()).add(_pi)
    # Propagate _StrView to caller str params passed strictly into promoted DP _StrView callees (and safe str ops).
    if _dp_sv_promoted:
        for _fn in all_nodes_list:
            if _fn.name in byte_stream_plans or _fn.name in restricted:
                continue
            _ro_c = return_origins.get(_fn.name)
            _sl_c = getattr(_ro_c, "slice_list_str", None) if _ro_c is not None else None
            _sl_names = set(_sl_c[1]) if _sl_c is not None else set()
            _mut_c = _collect_reassigned_vars(_fn)
            _ps_c = func_pystr_params.get(_fn.name, set())
            _sv_c = func_strview_params.setdefault(_fn.name, set())
            _cmod = ast.Module(body=_fn.body, type_ignores=[])
            _cpm: Dict[int, ast.AST] = {}
            for _pp in _opt_analysis.fast_walk(_cmod):
                for _cc in ast.iter_child_nodes(_pp):
                    _cpm[id(_cc)] = _pp
            for _ci, _carg in enumerate(_fn.args.args):
                if not _carg.annotation or _ci in _sv_c or _carg.arg in _sl_names or _carg.arg in _mut_c:
                    continue
                _cpy, _cm, _ce = parse_type_annotation(_carg.annotation)
                if _ce is not None or _cpy != "str" or _cm != "String":
                    continue
                _uses_ok = True
                _calls_promo = False
                for _nd in _opt_analysis.fast_walk(_cmod):
                    if not (isinstance(_nd, ast.Name) and _nd.id == _carg.arg):
                        continue
                    if not isinstance(_nd.ctx, ast.Load):
                        _uses_ok = False
                        break
                    _par = _cpm.get(id(_nd))
                    if isinstance(_par, ast.Call) and isinstance(_par.func, ast.Name):
                        if _par.func.id in ("len", "bool") and _par.args == [_nd] and not _par.keywords:
                            continue
                        if _par.func.id in _dp_sv_promoted and not _par.keywords:
                            _m_i = [ii for ii, aa in enumerate(_par.args) if aa is _nd]
                            if len(_m_i) == 1 and _m_i[0] in _dp_sv_promoted[_par.func.id]:
                                _calls_promo = True
                                continue
                    if isinstance(_par, ast.Compare) or (isinstance(_par, ast.Return) and _par.value is _nd):
                        continue
                    _uses_ok = False
                    break
                if _uses_ok and _calls_promo:
                    _ps_c.discard(_ci)
                    _sv_c.add(_ci)
    func_strview_list_params = _opt_analysis.collect_strview_list_params(
        all_nodes_list, parse_type_annotation, func_pystr_list_params, return_origins, _borrowed_list_is_read_only
    )
    # Promote non-escaping read-only list[str] params from eager List[_PyStr] to zero-copy _PyListStrView.
    for _fn in all_nodes_list:
        _ps_idxs = func_pystr_list_params.get(_fn.name)
        if not _ps_idxs:
            continue
        _ro_plan_sv = return_origins.get(_fn.name)
        _has_slice_list_sv = getattr(_ro_plan_sv, "slice_list_str", None) is not None if _ro_plan_sv is not None else False
        if _has_slice_list_sv:
            continue
        _pmod = ast.Module(body=_fn.body, type_ignores=[])
        _pmap: Dict[int, ast.AST] = {}
        for _pp in _opt_analysis.fast_walk(_pmod):
            for _cc in ast.iter_child_nodes(_pp):
                _pmap[id(_cc)] = _pp
        for _a_idx in list(_ps_idxs):
            if _a_idx >= len(_fn.args.args):
                continue
            _pnm = _fn.args.args[_a_idx].arg
            _ok_sv = True
            for _nd in _opt_analysis.fast_walk(_pmod):
                if not (isinstance(_nd, ast.Name) and _nd.id == _pnm and isinstance(_nd.ctx, ast.Load)):
                    continue
                _par = _pmap.get(id(_nd))
                if isinstance(_par, ast.Subscript) and _par.value is _nd and not isinstance(_par.slice, ast.Slice) and isinstance(_par.ctx, ast.Load):
                    continue
                if isinstance(_par, ast.Call) and isinstance(_par.func, ast.Name) and _par.func.id in ("len", "sorted", "reversed", "enumerate") and _par.args and _par.args[0] is _nd:
                    continue
                if isinstance(_par, ast.For) and _par.iter is _nd:
                    continue
                if isinstance(_par, ast.comprehension) and _par.iter is _nd:
                    continue
                if isinstance(_par, ast.Compare) and len(_par.ops) == 1 and isinstance(_par.ops[0], (ast.In, ast.NotIn)) and _par.comparators == [_nd]:
                    continue
                if isinstance(_par, ast.Attribute) and _par.value is _nd and _par.attr in ("count", "index"):
                    continue
                if isinstance(_par, ast.Assign) and _par.value is _nd and len(_par.targets) == 1 and isinstance(_par.targets[0], (ast.Tuple, ast.List)):
                    continue
                _ok_sv = False
                break
            if _ok_sv:
                _ps_idxs.discard(_a_idx)
                func_strview_list_params.setdefault(_fn.name, set()).add(_a_idx)
    helper_list_bounds = _opt_analysis.collect_caller_list_elem_bounds(
        all_nodes_list, helper_names_set, parse_type_annotation, _borrowed_list_is_read_only
    )

    transpiler = MojoASTTranspiler(
        mod_name,
        known_funcs=all_func_names,
        return_origins=return_origins,
        meta_idx=len(layout.constants),
        func_pystr_params=func_pystr_params,
        func_pystr_list_params=func_pystr_list_params,
        func_strview_params=func_strview_params,
        func_strview_list_params=func_strview_list_params,
        bytespan_helpers=bytespan_helpers,
        byte_stream_plans=byte_stream_plans,
        func_map=func_map,
        called_funcs={c for targets in calls.values() for c in targets},
        helper_list_bounds=helper_list_bounds,
        restricted_funcs=restricted,
        helper_names=helper_names_set,
    )
    export_regs = []
    wrappers = []
    native_funcs = []

    # First, transpile unexported helper functions bottom-up (callees before callers)
    ordered_helpers: List[ast.FunctionDef] = []
    seen_helpers: Set[str] = set()
    helper_by_name = {h.name: h for h in helper_nodes}
    def _visit_helper_order(hname: str, stack: Set[str]) -> None:
        if hname in seen_helpers or hname in stack or hname not in helper_by_name:
            return
        stack.add(hname)
        for dep in calls.get(hname, ()):
            _visit_helper_order(dep, stack)
        stack.discard(hname)
        seen_helpers.add(hname)
        ordered_helpers.append(helper_by_name[hname])
    for hnode in helper_nodes:
        _visit_helper_order(hnode.name, set())

    for node in ordered_helpers:
        _, _, nat = transpiler.transpile_function_components(node, is_helper=True)
        if node.name not in restricted:
            native_funcs.append(nat)
            if node.name in bytespan_helpers_called:
                p_name, _ = bytespan_helpers[node.name]
                bs_args, bs_body = transpiler._transpile_body(
                    copy.deepcopy(node),
                    [(p_name, "str", "String", None)],
                    {p_name},
                    set(),
                    bytespan_param=p_name,
                )
                _bs_deco = "@always_inline\n" if sum(1 for _ in _opt_analysis.fast_walk(node)) <= 120 else ""
                native_funcs.append(f"{_bs_deco}def _bs_{node.name}({', '.join(bs_args)}) raises -> Bool:\n{bs_body}")

    # Next, transpile @hotloop target functions with C-ABI wrappers and module export
    exported_target_names: Set[str] = set()
    for node in target_nodes:
        reg, wrap, nat = transpiler.transpile_function_components(node)
        if node.name in restricted:
            continue
        exported_target_names.add(node.name)
        export_regs.append(reg)
        wrappers.append(wrap)
        native_funcs.append(nat)

    if "_hotloop_provenance_v1" in all_func_names or "_hotloop_capsules_v1" in all_func_names:
        raise ASTTranspileError("Function name is reserved for private provenance metadata")
    export_regs.append('        m.def_function[_hotloop_context_spec_impl]("_hotloop_provenance_v1")')
    export_regs.append('        m.def_function[_hotloop_capsules_v1_impl]("_hotloop_capsules_v1")')
    spec_dict = dict(layout.spec())
    if transpiler.writable_strided_funcs:
        spec_dict["writable_strided"] = sorted(
            fn_nm for fn_nm in transpiler.writable_strided_funcs if fn_nm in exported_target_names
        )
    spec_literal = repr(json.dumps(spec_dict,sort_keys=True,separators=(",",":")))
    wrappers.append(f"def _hotloop_context_spec_impl() raises -> PythonObject:\n    return PythonObject(String({spec_literal}))")
    cap_lines = ["def _hotloop_capsules_v1_impl() raises -> PythonObject:", "    var caps = Python.dict()"]
    for _cap_idx, (py_name, fc_sym) in enumerate(sorted(transpiler.fc_funcs.items())):
        if py_name not in exported_target_names:
            continue
        cap_lines.append(f"    var _fv_{_cap_idx} = {fc_sym}")
        cap_lines.append(f"    caps[{repr(py_name)}] = _capi_make_capsule(Pointer(to=_fv_{_cap_idx}).unsafe_bitcast[UnsafePointer[NoneType, MutAnyOrigin]]()[])")
    cap_lines.append("    return caps^")
    wrappers.append("\n".join(cap_lines))
    export_block = "\n".join(export_regs)
    wrappers_block = "\n\n".join(wrappers)
    native_block = "\n\n".join(native_funcs)

    ro_u8_lines = [
        f"comptime {sym} = StaticTuple[UInt8, {st_len}]({', '.join(str(v) for v in cvals)})"
        for sym, st_len, cvals in transpiler.ro_u8_table_order
    ]
    ro_u8_block = ("\n".join(ro_u8_lines) + "\n\n") if ro_u8_lines else ""

    body_text = f"""{ro_u8_block}# Python-only entries: {", ".join(sorted(restricted))}
@export
def PyInit_{mod_name}() abi("C") -> PythonObject:
    try:
        var m = PythonModuleBuilder("{mod_name}")
{export_block}
        return m.finalize()
    except e:
        abort(String("error creating Python Mojo module: ", e))

{wrappers_block}

{native_block}
"""
    return tree_shake_preamble(body_text)
