# Copyright 2026 Gaurav Kumar Singh
# SPDX-License-Identifier: Apache-2.0
"""
Acquire pinned, validated, read-only native views of supported CPython buffers
and box NumPy scalar outputs matching CPython's exact scalar class.
"""

from __future__ import annotations

import sys

if False:
    from typing import Any, Optional, Tuple

_ARRAY_TYPE: Any = None


def _get_array_type() -> Any:
    global _ARRAY_TYPE
    if _ARRAY_TYPE is None:
        from array import array
        _ARRAY_TYPE = array
    return _ARRAY_TYPE

_PyBUF_SIMPLE = 0x0000
_PyBUF_FULL_RO = 0x011C

_CTYPES_BUFFER_API: Optional[Tuple[Any, Any, Any, Any]] = None


def _ensure_ctypes_buffer_api() -> Tuple[Any, Any, Any, Any]:
    global _CTYPES_BUFFER_API
    if _CTYPES_BUFFER_API is not None:
        return _CTYPES_BUFFER_API
    import ctypes

    class _PyBuffer(ctypes.Structure):
        """Layout matching CPython 3.12's public Py_buffer ABI."""

        _fields_ = [
            ("buf", ctypes.c_void_p),
            ("obj", ctypes.c_void_p),
            ("len", ctypes.c_ssize_t),
            ("itemsize", ctypes.c_ssize_t),
            ("readonly", ctypes.c_int),
            ("ndim", ctypes.c_int),
            ("format", ctypes.c_char_p),
            ("shape", ctypes.POINTER(ctypes.c_ssize_t)),
            ("strides", ctypes.POINTER(ctypes.c_ssize_t)),
            ("suboffsets", ctypes.POINTER(ctypes.c_ssize_t)),
            ("internal", ctypes.c_void_p),
        ]

    get_buffer = ctypes.pythonapi["PyObject_GetBuffer"]
    get_buffer.argtypes = (ctypes.py_object, ctypes.POINTER(_PyBuffer), ctypes.c_int)
    get_buffer.restype = ctypes.c_int
    release_buffer = ctypes.pythonapi["PyBuffer_Release"]
    release_buffer.argtypes = (ctypes.POINTER(_PyBuffer),)
    release_buffer.restype = None
    _CTYPES_BUFFER_API = (ctypes, _PyBuffer, get_buffer, release_buffer)
    return _CTYPES_BUFFER_API

_BOXED_INFO = (0, -1, None, False)
_UNSUPPORTED_INFO = (0, -2, None, False)

_NATIVE_FORMATS = {
    "float64": ("d", "@d"),
    "float32": ("f", "@f"),
    "int64": ("q", "@q", "l", "@l"),
    "int32": ("i", "@i"),
}

_ITEMSIZES = {
    "float64": 8,
    "float32": 4,
    "int64": 8,
    "int32": 4,
}


def _get_ndarray_type():
    numpy = sys.modules.get("numpy")
    return getattr(numpy, "ndarray", None) if numpy is not None else None


def box_numpy_scalar(kind: str, value: Any) -> Any:
    """Box a native Mojo scalar into the exact NumPy scalar class matching CPython."""
    numpy = sys.modules.get("numpy")
    if numpy is None:
        return value
    if kind == "Float64":
        return numpy.float64(value)
    if kind == "Int":
        return numpy.int64(value)
    if kind == "Bool":
        return numpy.bool_(value)
    return value


def _storage_owner(owner: Any, ndarray_type: Any) -> Any:
    """Follow ownership strictly through exact, unsubclassed CPython/NumPy exporters."""
    seen = set()
    while owner is not None:
        if id(owner) in seen:
            return None
        seen.add(id(owner))
        owner_type = type(owner)
        if owner_type is memoryview:
            owner = owner.obj
        elif ndarray_type is not None and owner_type is ndarray_type:
            base = owner.base
            if base is None:
                return owner if owner.flags.owndata else None
            owner = base
        elif owner_type in (bytes, bytearray) or owner_type is _get_array_type():
            return owner
        else:
            return None
    return None


def verify_buffer_owner(value: Any) -> bool:
    """Verify exact built-in/NumPy backing storage ownership without trusting subclasses."""
    ndarray_type = _get_ndarray_type()
    return _storage_owner(value, ndarray_type) is not None


def verify_strided_extent(value: Any, address: int, length: int, stride_bytes: int) -> bool:
    """Verify backing-storage bounds for a 1D strided buffer without trusting subclasses."""
    ndarray_type = _get_ndarray_type()
    source_type = type(value)
    owner = _storage_owner(value.obj if source_type is memoryview else value, ndarray_type)
    if owner is None or length < 0:
        return False
    if length == 0:
        return True
    if stride_bytes == 0 or (stride_bytes % 8) != 0:
        return False
    last_addr = address + (length - 1) * stride_bytes
    lo = address if address <= last_addr else last_addr
    hi = (last_addr if last_addr >= address else address) + 8
    if owner is not value:
        start, capacity = _buffer_extent(owner)
        if not start or lo < start or hi > start + capacity:
            return False
    return True


def _buffer_extent(exporter: Any) -> Tuple[int, int]:
    """Extract buffer address and byte length strictly via CPython PyObject_GetBuffer."""
    ctypes_mod, py_buf_cls, get_buffer, release_buffer = _ensure_ctypes_buffer_api()
    exported = py_buf_cls()
    reference = ctypes_mod.byref(exported)
    try:
        ret = get_buffer(exporter, reference, _PyBUF_SIMPLE)
    except (BufferError, TypeError, ValueError):
        ctypes_mod.pythonapi.PyErr_Clear()
        return 0, 0
    if ret != 0:
        ctypes_mod.pythonapi.PyErr_Clear()
        return 0, 0
    try:
        return (int(exported.buf or 0)), int(exported.len)
    finally:
        release_buffer(reference)


def _buffer_full_probe(exporter: Any) -> Optional[Tuple[int, int, int, int, str, int, int, bool]]:
    """Inspect authoritative C Py_buffer metadata via PyBUF_FULL_RO and release immediately."""
    ctypes_mod, py_buf_cls, get_buffer, release_buffer = _ensure_ctypes_buffer_api()
    exported = py_buf_cls()
    reference = ctypes_mod.byref(exported)
    try:
        ret = get_buffer(exporter, reference, _PyBUF_FULL_RO)
    except (BufferError, TypeError, ValueError):
        ctypes_mod.pythonapi.PyErr_Clear()
        return None
    if ret != 0:
        ctypes_mod.pythonapi.PyErr_Clear()
        return None
    try:
        address = int(exported.buf or 0)
        nbytes = int(exported.len)
        itemsize = int(exported.itemsize)
        ndim = int(exported.ndim)
        fmt_raw = exported.format
        if fmt_raw is None:
            return None
        fmt = fmt_raw.decode("ascii")
        has_suboffsets = bool(exported.suboffsets)
        shape0 = int(exported.shape[0]) if (ndim == 1 and exported.shape) else -1
        stride0 = int(exported.strides[0]) if (ndim == 1 and exported.strides) else 0
        return address, nbytes, itemsize, ndim, fmt, shape0, stride0, has_suboffsets
    except (UnicodeDecodeError, ValueError):
        return None
    finally:
        release_buffer(reference)


def numeric_lease_info(
    value: Any, dtype_str: str = "float64", permit_pointer: bool = True
) -> Tuple[int, int, Optional[memoryview], bool]:
    """Acquire a pinned, validated native buffer view plus exact exporter kind."""
    source_type = type(value)
    if source_type is list:
        return _BOXED_INFO
    if not permit_pointer:
        return _UNSUPPORTED_INFO

    ndarray_type = _get_ndarray_type()
    is_ndarray = ndarray_type is not None and source_type is ndarray_type
    is_mview = source_type is memoryview
    is_array = (not is_ndarray and not is_mview and source_type is _get_array_type())

    if not (is_ndarray or is_array or is_mview):
        return _UNSUPPORTED_INFO

    expected_formats = _NATIVE_FORMATS.get(dtype_str)
    expected_itemsize = _ITEMSIZES.get(dtype_str)
    if not expected_formats or not expected_itemsize:
        return _UNSUPPORTED_INFO

    probe = _buffer_full_probe(value)
    if probe is None:
        return _UNSUPPORTED_INFO
    address, nbytes, itemsize, ndim, fmt, length, stride0, has_suboffsets = probe

    if fmt not in expected_formats:
        return _UNSUPPORTED_INFO
    if ndim != 1 or has_suboffsets or itemsize != expected_itemsize or length < 0:
        return _UNSUPPORTED_INFO
    if nbytes != length * expected_itemsize:
        return _UNSUPPORTED_INFO
    if length > 0 and (stride0 != expected_itemsize or not address or (address % expected_itemsize != 0)):
        return _UNSUPPORTED_INFO

    view: Optional[memoryview] = None
    committed = False
    try:
        view = memoryview(value)
        if not view.c_contiguous or view.ndim != 1 or view.format != fmt:
            return _UNSUPPORTED_INFO

        view_addr, view_nbytes = _buffer_extent(view)
        if view_addr != address or view_nbytes != nbytes:
            return _UNSUPPORTED_INFO

        owner = _storage_owner(view.obj if is_mview else value, ndarray_type)
        if owner is None:
            return _UNSUPPORTED_INFO

        if length == 0:
            committed = True
            return 0, 0, view, is_ndarray

        if owner is not value:
            start, capacity = _buffer_extent(owner)
            if not start or not (start <= address and address + nbytes <= start + capacity):
                return _UNSUPPORTED_INFO

        committed = True
        return address, length, view, is_ndarray
    except (BufferError, TypeError, ValueError):
        ctypes.pythonapi.PyErr_Clear()
        return _UNSUPPORTED_INFO
    finally:
        if view is not None and not committed:
            view.release()


def numeric_lease(
    value: Any, dtype_str: str = "float64", permit_pointer: bool = True
) -> Tuple[int, int, Optional[memoryview]]:
    addr, length, pin, _ = numeric_lease_info(value, dtype_str, permit_pointer)
    return addr, length, pin
