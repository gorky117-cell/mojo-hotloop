> This guide describes AST lowering, not unconditional native qualification. `v0.3.0-alpha.37` (`0.3.0a37.dev0`) enforces exact interpreter/platform, return-object provenance, buffer lease, and input restrictions described in [README](../README.md). Unsupported calls fall back safely to Python even when syntax lowers (or raise `HotloopNativeExecutionError` under `strict=True`).

# Supported Python Syntax — mojo-hotloop AST Transpiler

> **Version**: mojo-hotloop `v0.3.0-alpha.37` (`0.3.0a37.dev0`, Development Build), Mojo 1.2.0 (`2016d0cd`) target  
> **Transpiler**: `hotloop/ast_transpiler.py`, offline AST engine (`0.3.0-ast`)

This document describes which Python constructs the AST transpiler lowers natively, what runtime admission rules apply, and what triggers automatic Python fallback.

---

## Qualified Native Platform & ABI

- **OS / Architecture**: 64-bit little-endian Linux `x86_64` (Ubuntu 24.04 LTS / WSL2 verified)
- **Python**: GIL-enabled CPython `3.12.16` with 30-bit `PyLong` digits
- **Mojo SDK**: External Mojo `1.2.0` (`2016d0cd`) CLI

Other Python versions, architectures, free-threaded builds, and native Windows/macOS safely fall back to Python (`HotloopFallbackWarning`) or fail under `strict=True`.

---

## Type Annotations & Container Qualification

All function parameters and return types **must** be annotated:

| Python annotation | Native representation & notes |
|-------------------|-------------------------------|
| `int` | `Int` (64-bit checked arithmetic with branchless 0 / +/-1-digit `PyLong` ABI fast unbox; overflow falls back cleanly to Python) |
| `float` | `Float64` (IEEE 754 with inline `PyFloat` fast unbox; `--fp-mode contract=off`) |
| `bool` | `Bool` |
| `str` | `_ByteSpan` (ASCII byte-stream with compiler-proven C-level empty-string passthrough), `_StrView` (zero-copy UTF-8 view for compact ASCII & compact non-ASCII via CPython 3.12 layout, with `@no_inline _capi_init_unicode_uptr_raw_fb` out-of-line cold fallback for non-compact layouts and direct promotion in `dp_stack_mode` index/ord/length functions), or `_PyStr` (UTF-8 / codepoints) |
| `list[int]`, `list[float]`, `list[bool]`, `list[str]` | Read-only qualified exact builtin `list` (private copy/validated buffer, or zero-copy read-only `_PyListStrView` with compact ASCII fast path & `@no_inline _nonascii_sv` cold path when `list[str]` is proven non-mutated and non-escaping) |
| Local `dict[int\|str, int\|float\|bool\|str]` | Local Mojo `Dict[K, V]` (`dict` literals with cross-entry key/value numeric unification, comprehensions, `d1 \| d2` / `d1 \|= d2` merge operators for matching key/value types, `.get()`, `.setdefault()`, `.pop()`, `.clear()`, `del d[k]`, `.keys()`, `.values()`, `.items()`, `in`, `d[k]` with `KeyError`); `dict` parameters and `dict` returns remain Python-only |
| Local `set[int\|str]` | Local non-escaping Mojo set (`s: set[int] = set()`, `set(iterable_or_genexp)`, `{x}` literals, `{expr for x in xs [if cond]}` comprehensions over `int`/`bool`/`str` sequences, `.add()`, `.discard()`, `.remove()` with `KeyError`, `.clear()`, `.copy()`, `.update()`, `in`/`not in`, `len()`, `bool()`, `for x in s:`, `sorted(s)`); `set` parameters/returns, escaping/chained sets, and order-sensitive `set` iterations remain Python-only |
| Homogeneous literal `tuple` | Local iteration (`for x in (1, 2, 3)`) and membership (`v in (10, 20, 30)`) |
| `numpy.ndarray`, `array.array`, `memoryview` | Qualified 1D PEP-3118 `float64` / `int64` buffer pinned via live buffer lease: C-contiguous, read-only 1D non-zero 8-byte-aligned strided, OR **writable 1D non-zero 8-byte-aligned strided** (`strides[0] != 0`, `(strides[0] % 8) == 0`, backed by verified standard owner & extent on `ndarray`/`memoryview`, and admitted strictly on kernels whose non-scalar parameters are all proven read-only and non-escaping; mutating/aliasing kernels, `stride == 0` broadcast views, unaligned views, custom subclasses, foreign non-owning views, multi-dimensional views, and non-native byte-order views fall back safely to Python as `python_fallback_incompatible_layout` / `python_fallback`). C-contiguous paths support 4-wide SIMD reductions, `argmin`/`argmax`, `minval`/`maxval`, loop-local `for`/`zip(..., strict=...)`, `IfExp` masks, `abs()`, 2-arg `min`/`max`, reciprocal `inv_div_vars`, AVX2 `libmvec` (`hypot`/`exp`/`log`), 4-wide overflow-checked `SIMD[DType.int64, 4]`, and mixed contiguous+strided/list dispatch with contiguous `unsafe_load[width=4]` fast path and 4-wide gather SIMD (`_hl_gather4_f64` / `_hl_gather4_i64` + `libmvec` / Neumaier parity) inside `_sptr_` kernels for qualified strided arguments; `has_loop` admission aligned to `len >= 4`, exact NumPy scalar return provenance across `sum()` over `range(...)` & filtered `sum(..., start=...)`, `len <= 3` default-slower fallback |
| Slice-list `list[str]` return (`out.append(s[a:b])`) | Two-pass slice-pair stack/heap buffer materialized via C-API (`chunks[0] is text` preserved) using 4-lane UCS-1/2/4 `maxchar` scanning in `hl_fast_unicode_substr_any`, BMP non-astral span reuse in UCS-4, next-slice prefetching, and AVX2 narrowing (`hl_narrow_u4_to_u2_avx2`, `hl_narrow_u4_to_u1_avx2`, `hl_narrow_u2_to_u1_avx2`) |

**Admission & Identity Rules:**
- Calls returning unproven mutable/aliased objects or `list[str]` elements without slice/provenance proof fall back safely to preserve CPython `is` object identity.
- Collection arguments/returns trigger performance qualification unless `@hotloop(force_native=True)` or `HOTLOOP_FORCE_NATIVE=1` is set (configurable sequence floor via `HOTLOOP_MIN_SEQ_LEN`).
- Pre-import rebinding/shadowing of qualified stdlib `math` bindings or intrinsics is caught by CPython 3.12 function/dict guards and safely routes to Python.
- Throttled runtime cache staleness (`HOTLOOP_CACHE_CHECK=runtime`/`interval`, default `20 ms`) uses an invariant-TSC (`CPUID 0x80000007 EDX[8]`, disabled via `HOTLOOP_NO_RDTSC=1`) 50%-period pre-gate bounded to at most `check_interval + tsc_interval + coarse_tick` (~34 ms); `HOTLOOP_CACHE_CHECK=always` bypasses TSC and checks every call. Cached `os.environ._data` reads verify live `os.environ` and `_data` identity on slow paths. `HOTLOOP_NO_AVX2=1` disables `libmvec` AVX2 vector math and routes `exp`/`hypot` scalar fallbacks through IEEE-754 `libm` (`external_call`) preserving `NaN`/`Inf` parity.

---

## Local Variable Declarations & Tuple Unpacking

- Explicit type annotations are supported and checked on first assignment (`total: float = 0.0`), alongside local unannotated `xs = []` lists when all unambiguous `.append(...)` / return annotations agree on a single element type (`Alpha.32`).
- Exhaustive `if / elif / else` branches (including nested exhaustive branches) automatically hoist scalar/`str` variables assigned across every non-exiting path with unified type coercion (`Alpha.32`).
- Simultaneous tuple unpacking and swaps are lowered with safe RHS temporaries and move semantics:
  ```python
  a, b = 0, 1
  a, b = b, a + b
  x, (y, z) = 1, (2, 3)
  head, sep, tail = line.partition("=")
  left, right = line.split("=", 1)
  x, y = coords
  ```
- Constant-folded tuple loads (`LOAD_CONST` / `RETURN_CONST`) preserve CPython `co_consts` identity provenance when leaf elements are proven canonical or owned constants; unproven tuple provenance falls back cleanly.

---

## Control Flow & Iteration

| Construct | Supported | Notes |
|-----------|-----------|-------|
| `for i in range(...)` | Yes | 1-, 2-, and 3-argument `range(start, stop, step)` (`step == 0` raises `ValueError`) |
| `for x in xs` | Yes | Supported for read-only `list[*]` and `str` (codepoint iteration) |
| `for i, x in enumerate(it, [start])` | Yes | Arbitrary `start`, nested unpacking (`enumerate(zip(...))`), `continue`-safe stepping |
| `for a, b in zip(..., strict=...)` | Yes | Multiple iterators (`list`, `str`, `range`), nested unpacking, shortest-iterator semantics, and `strict=True` mismatch `ValueError` (skipping exhaustion raise on early `break`) |
| `for x in reversed(seq)` | Yes | Supported for `list[*]`, `str` (reverse codepoints), and `range(...)` (including nested composition inside `enumerate`, `zip`, `sum`, `any`, `all`, `min`, `max`, and comprehensions); `reversed(enumerate/zip/reversed/genexp)` falls back safely to Python (`TypeError`) |
| `while <condition>:` | Yes | Supports reduction pre-statements (e.g., `any(...)`) in test condition |
| `for ... else:` / `while ... else:` | Yes | Loop `else:` runs on normal exhaustion/false condition and is skipped on `break`, including nested inner/outer break isolation and `zip(..., strict=True)` exhaustion checks |
| `if / elif / else` | Yes | Arbitrarily nested lexical scopes, exhaustive branch variable hoisting, and trailing pure conditional `if cond: acc += term [else: acc += alt]` reductions promoted to `.select()` 4-wide SIMD with exact `-0.0`/NaN parity |
| `break`, `continue`, `return` | Yes | Including nested inner/outer `break` tracking |

---

## Comprehensions & Built-in Reductions

| Feature | Supported | Notes |
|---------|-----------|-------|
| List comprehensions (`[...]`) | Yes | Typed scalar/`str`/`List[...]` nested element expressions, multiple `for` clauses, `if` filters, lexical isolation |
| Set comprehensions (`{expr ...}`) | Yes | Local non-escaping `set[int\|str]` comprehensions with `if` filters and multiple `for` clauses (`bool` normalized to `int`, lone-surrogate literals & order-sensitive set iterations fall back cleanly) |
| Dict comprehensions (`{k: v ...}`) | Yes | Local typed `dict[int\|str, int\|float\|bool\|str]` comprehensions with filters and multiple `for` clauses |
| Generator expressions inside reductions | Yes | Fused inside `sum()`, `any()`, `all()`, `min()`, `max()`; `Float64` `sum(...)` and single-filter `sum(expr for ... if cond)` promote automatically to 4-wide SIMD over zero-copy buffers and 4-wide unboxed lists when branch expressions cannot raise |
| `sum(it, [start])` | Yes | Overflow-checked `Int` accumulation and CPython 3.12 Neumaier-compensated `Float64` accumulation on Python `float` sequences (4-wide SIMD Neumaier when contiguous; uncompensated CPython-matching `Float64` SIMD on `np.ndarray` inputs; dynamic `np.float64` return provenance on filtered `sum(... if cond)`) |
| `any(it)`, `all(it)` | Yes | Short-circuiting evaluation with Python truthiness (`Int`, `Float64`, `Bool`, `Codepoint`, `String`) |
| `min(...)`, `max(...)` | Yes | 1-iterable (lists, generators, comprehensions, strings) and N-arg scalar forms; `default=` and `key=` (builtin `abs`/`len`, local `lambda`, or user helper); empty iterable raises `ValueError`; IEEE `-0.0`/`NaN` first-wins parity; unsupported multi-arg `default=` raises `ASTTranspileError` -> `TypeError` fallback |

---

## Expressions, Operators & Built-ins

- **Arithmetic & Bitwise**: `+`, `-`, `*`, `/`, `//`, `%`, `**`, `&`, `|`, `^`, `<<`, `>>`, unary `-`/`not`, augmented assignments (`+=`, `-=`, etc.) with Python overflow & `ZeroDivisionError` parity.
- **Comparisons & Membership**: `==`, `!=`, `<`, `<=`, `>`, `>=`, chained comparisons (`lo <= x <= hi`, `0 <= ord(c) <= 127`, with unsigned `UInt64` range folding and same-subject bitwise `|` over pure `int`/codepoint bounds), and `in` / `not in` across `str`, `range`, local `dict`, local non-escaping `set[int]` / `set[str]` literals (`{a, b, ...}` with zero-allocation inline matching up to 8 elements and `_StrView`/`_ByteSpan` constant-string matching), homogeneous tuple literals, and read-only `list[*]` / contiguous buffers.
- **Conditional Expressions (`IfExp`)**: `a if cond else b` with branch short-circuiting, bounds propagation, and scalar identity provenance tracking.
- **Built-ins**: `len()`, `range()`, `enumerate()`, `zip()`, `reversed()`, `list(iterable)` (`range`, generator expressions, lists, dicts/keys/values; order-sensitive set inputs cleanly excluded), `dict(zip(ks, vs, [strict=...]))`, `dict((k, v) for ...)`, `dict([(k, v) for ...])`, `dict.fromkeys(seq, val)`, `sorted()` (stable bottom-up merge sort on `int`/`float` with `-0.0` parity/`bool`/`str`/`dict`/`dict.keys()`/`dict.values()`/generator expressions, `reverse=...`, `key=None` or custom `key=`; `NaN` multi-element inputs fall back cleanly to CPython Timsort), `ord()`, `chr()`, `abs()` (with `INT64_MIN` guard), `int()` (base-10 fast 64-bit `<= 18`-digit path plus `int(s, base)` / `base=0` with `0x`/`0b`/`0o` prefixes, whitespace, signs, `_` separators, `ValueError` parity, and overflow/non-ASCII fallback), `float()`, `str()` (including exact CPython `PyOS_double_to_string` shortest-roundtrip `float` formatting), `bool()`, 2-arg and 3-arg modular `pow(base, exp[, mod])` (`_py_pow_mod` via 128-bit Python floor-modulo; `mod == 0 -> ValueError`, `exp < 0 ->` Python fallback), 1-arg `round(x)` (IEEE-754 half-to-even via `llvm.roundeven.f64`, `NaN -> ValueError`, inf/overflow Python fallback, `round(int)` identity passthrough; 2-arg `round(x, ndigits)` falls back cleanly), `divmod(int, int)` (`_checked_divmod` -> `Tuple[Int, Int]` with tuple unpack and overflow/`ZeroDivisionError` parity; float `divmod` falls back cleanly), `hex()`, `bin()`, `oct()`, `sum()`, `any()`, `all()`, `min()`, `max()`.
- **Sequence & String Methods**: Read-only `list[*].count(v)` & `list[*].index(v, [start, [end]])` (including zero-copy `_PyListStrView` via `_sv_slice_eq`) (`ValueError` parity + safe fallback on NaN/large mixed ints; `_py_seq_get` single-evaluation subscript indexing), and local list `[val] * n` / `n * [val]` homogeneous list repetition via ASAP-safe small stack buffer promotion (`stack_allocation[128, T]` via `_fl_ptr`/`_fl_get`/`_fl_set` with `_py_list_repeat[T]` heap fallback above 128 elements and soft native cap fallback above `67,108,864`, negative/zero count empty semantics, tightened linear monotone repeat-DP overflow & upper-bound monotonicity proofs via `_infer_linear_dp_loops` with `1<<40 -> 1<<26 -> 1<<20` entry guards to elide checked arithmetic on linear recurrences while preserving `HOTLOOP_INTEGER_OVERFLOW` fallback on exponential DP, fixed-length local list bounds-check elision via `_fl_ptr` across `range(start, n + c)` loops, and container-alias identity provenance guards), `.append()`, `.extend()`, `.insert(i, x)`, `.remove(x)` (with `ValueError` / float `NaN` fallback), `.pop([idx])`, `.reverse()`, `.clear()`; local `set.add()`, `set.discard()`, `set.remove()` (`KeyError`), `set.update()`, `set.copy()`, `set.clear()`; AVX2/SIMD UTF-8 `str.count`, `str.index`, `str.find`, `str.rfind`, `str.rindex` via zero-copy `_StrView`/`memchr`/`memmem`; backward Unicode delimiter SIMD scan (`UCS-1`/`UCS-2`/`UCS-4`); `str.strip`/`lstrip`/`rstrip` (exact CPython Unicode whitespace + zero-copy `_StrView` propagation across parameter-rooted loops/locals/`enumerate(list[str])`/`reversed(list[str])` + fused `.strip().upper()/lower()`), `str.removeprefix()`, `str.removesuffix()` (with zero-copy `_StrView` chaining via `_utf8_removeprefix_view` / `_utf8_removesuffix_view`), `str.zfill()`, `str.ljust(w, [ch])`/`str.rjust(w, [ch])`/`str.center(w, [ch])` (with UTF-8 codepoint width, CPython `(marg>>1)+(marg&w&1)` asymmetric centering, 1-codepoint ASCII fill, and identity-preserving passthrough when `w <= len(s)`), `str.replace(old, new, [count])` (with 1-byte ASCII stack path and fused `.replace(c1, c2).split(c2)`), `str.split([sep, [maxsplit]])` and `str.rsplit([sep, [maxsplit]])` (plus lazy zero-`List` iteration for `for x in s.splitlines()/split([sep]):`, zero-list `_utf8_split_elem`/`_utf8_split_elem_view` element fusion, and zero-alloc inline/loop-hoisted `List[_StrView]` split lists with `.replace(c1, c2).split(c2)` fusion, direct `float(_StrView)` parsing via `.as_slice()`, and zero-alloc ASCII `.upper()`/`.lower()` case-fold `==`/`!= str_lit` comparison with non-ASCII Python fallback), `str * int`, `str.join()` (direct single-buffer `_ByteBuf` lowering for generator expressions, list comprehensions, lists, and tuples), unbounded `startswith`/`endswith` (single or tuple literals, plus zero-copy `s[start:end].startswith/endswith(...)`), single-pass `str.lower()`/`upper()`, `str.capitalize()`/`str.swapcase()` (ASCII fast paths + safe non-ASCII fallback), `str.isascii()`/`isdigit()`/`isdecimal()`/`isnumeric()`/`isalpha()`/`isalnum()`/`isspace()`/`isupper()`/`islower()` (exact ASCII fast path with safe non-ASCII Python fallback), `int.bit_length()`/`int.bit_count()` (and `bool`), `str.splitlines([keepends])`, `str.partition(sep)` / `str.rpartition(sep)` (zero-copy `_utf8_partition_view`/`_utf8_rpartition_view`, tuple unpacking, static `[0..2]` / `[-3..-1]` indexing & `_utf8_partition_elem`/`_view` element fusion, `ValueError` on empty separator); AVX2 32-byte SIMD scan with 1-byte scalar trigger pre-check in `_utf8_find_bytes` (`find`/`in`) & byte-stream scanners; `sorted(list[str])` & `StringSlice in list[str]` on `_PyListStrView` (zero-`String`-alloc merge sort and membership scan); local `dict.get()`, `dict.setdefault()` (plus single-probe `setdefault`/`get`/`+=` integer updates), `dict.update()`, `dict.copy()`, `dict.pop()`, `dict.clear()`, `dict.keys()` (including `k in d.keys()`), `dict.values()` (including `v in d.values()` with `-0.0`/NaN/exact-int guards), `dict.items()`, `d1 | d2` / `d1 |= d2` merge operators.
- **F-Strings (`ast.JoinedStr`)**: `f"...{expr}..."` for `str`, `int`, `float`, `bool`, `Codepoint`, `_StrView`, and `_PyStr` expressions (with direct `_ByteBuf.to_pyobject_ptr()` `-> str` return lowering only on unnested direct tail expressions, avoiding intermediate Mojo `String` heap copies and `tag == -3` non-interned slice leaks); supports unified `_ByteBuf` and C-API format specifiers (`write_int_fmt`, `write_float_fmt`, `write_str_fmt`): integer `[[fill]align][sign][#][0][width][d|x|X|o|b]`, float `[[fill]align][sign][0][width][.prec][f|F|e|E|g|G]` (via `PyOS_double_to_string`, `-0.0`/`nan`/`inf` parity, and `Py_DTSF_ADD_DOT_0` on `.prec` without type char), UTF-8 string `[[fill]align][width][s]`, and `bool` inheritance of `int.__format__` for non-empty specs. Dynamic specs, commas/underscores grouping, widths > 512, precisions > 50, `!s` with `:spec`, and `!r`/`!a` conversions fall back cleanly to Python.
- **Collections, Slicing, Sorting & Dictionaries (`Alpha.21`–`Alpha.33`)**:
  - Local non-escaping typed `dict[K, V]` (`Dict`, `DictComp`, `dict(zip(ks, vs, [strict=...]))`, `dict((k, v) for ...)`, `dict([(k, v) for ...])`, `dict.fromkeys(seq, val)`, `sorted(d)`/`sorted(d.keys())`/`sorted(d.values())`, `v in d.values()`, `del d[k]` with exact `KeyError(k)` preservation, `d[k] += delta`, cross-entry `Int`/`Bool`/`Float64` qualification blocking mixed-numeric promotion/precision loss `> 2**53`, plus read-only auxiliary `dict(zip)`/`set` lookup table admission in multi-collection loops).
  - Pre-allocated `List[T].reserve(...)` on sized single-generator unfiltered list comprehensions, plus local AST-clone and read-only per-function analysis caching.
  - Local non-escaping typed `set[int|str]` (`set()`, `{...}` literals, `{expr for ...}` `SetComp`, `in`/`not in`, `add`/`discard`/`remove`/`clear`/`copy`/`update` including self-aliased `.update(s)`, binary algebra `|`/`&`/`-`/`^` and `|=`/`&=`/`-=`/`^=`, comparisons `<=`/`<`/`>=`/`>`/`==`/`!=` and chained set comparisons, `.union()`/`.intersection()`/`.difference()`/`.symmetric_difference()`/`.issubset()`/`.issuperset()`/`.isdisjoint()`, blocking cross-type set comparisons to Python and order-sensitive set iteration).
  - List and pointer slicing (`xs[start:stop:step]`, negative/reverse/clamped bounds via `Int128`, `step == 0` `ValueError`), `list.extend()` (`list`, `range(...)`, `GeneratorExp`, `tuple[...]`, self-aliasing `xs.extend(xs)`), `list.insert()`, `list.remove()`, `del list[i]`.
  - Stable `sorted(..., key=..., reverse=...)` (`key=abs`/`len`/helper/single-arg `lambda`, IEEE `-0.0` stability, safe `NaN` fallback).
  - Internal `tuple[...]` helper returns and local tuple unpacking (`lo, hi = helper(...)`), plus read-only and qualified writable 1D strided `ndarray`/`memoryview` PEP-3118 buffers.
- **Algorithms & Loop Optimization**:
  - Canonical unit-cost 2-row edit-distance DP loops automatically accelerate ASCII inputs (`1 <= min(m, n) <= 64`) via Myers' bit-parallel `UInt64` kernel, falling back seamlessly to 2-row DP for Unicode or longer sequences.
  - Loop-invariant membership-to-hashset hoisting (`O(N*M) -> O(N+M)`) promotes repeated `in` / `not in` queries against proven immutable, unaliased `int`/`bool`/`str` sequences when runtime trips `>= 8` and sequence length `>= 16`.
  - Inner contiguous integer sliding-window sum loops (`for j in range(i, i + w)` or `for j in range(w): acc += xs[i + j]`) promote to `O(1)` incremental updates using `Int128` tracking when window width `>= 8` and bounds are strictly valid, preserving exact overflow fallback and exception ordering.
  - Loop-invariant `len(str)` LICM hoists immutable string length scans before `for` / `while` loops.
- **Strings**: ASCII byte-stream lowering (`_ByteSpan` with `subspan_nonneg` when non-negative bounds are proven), zero-copy `_StrView` borrowed UTF-8 search/parsing, + Unicode `UCS1`/`UCS2`/`UCS4` indexing/slicing (`s[i]`, `s[a:b]`, `s[a:b:step]`, with single-load compact-header probing and AVX2 ASCII/UCS-1 narrowing), `+`, `*`, `+=`.
- **Standard Library (`import math`)**: Unary `math.sin`, `math.cos`, `math.tan`, `math.sqrt`, `math.log`, `math.log1p`, `math.log2`, `math.log10`, `math.exp`, `math.expm1`, `math.sinh`, `math.cosh`, `math.tanh`, `math.asin`, `math.acos`, `math.atan`, `math.asinh`, `math.acosh`, `math.atanh`, `math.erf`, `math.erfc`, `math.gamma`, `math.lgamma`, `math.radians`, `math.degrees`, `math.fabs`, `math.trunc` (exact 64-bit `Int`, `NaN -> ValueError`, inf/overflow fallback), `math.isqrt` (exact 64-bit `UInt64` Newton integer sqrt, negative -> `ValueError`, float -> fallback `TypeError`), `math.factorial` (exact int64 `0..20`, `>20` overflow -> Python fallback), variadic `math.gcd(*args)` / `math.lcm(*args)` (including safe `INT64_MIN` overflow fallback), `math.prod(iterable, *, start=1)` (overflow-checked product reduction over `range`/`list`/comprehensions/genexps), binary `math.atan2`, `math.hypot` (2-arg native scalar `_checked_math_hypot` & 4-wide SIMD `_simd_hypot` with finite-input `OverflowError` parity across `libmvec` AVX2 and scalar `libm`), `math.copysign`, `math.fmod` (matching `math.fmod(nan, 0.0) -> nan`), predicates `math.isnan`/`math.isinf`/`math.isfinite` (numeric `int`/`float`/`bool` operands only), constants `math.pi`, `math.e`, `math.tau`, `math.inf`, `math.nan`. (`math.floor`/`math.ceil`, non-numeric operands, complex numbers, and aliased bindings fall back cleanly as deliberate compatibility policies.)

---

## Compilation Modes

- `import hotloop`: Lazy startup deferral for compiler-only, cache-inspection, and heavyweight stdlib modules (`ast`, `inspect`, `hashlib`, `json`, `sysconfig`, `textwrap`, `pathlib`, `array`, `importlib`).
- `hotloop build file.py --engine=ast`: Offline tree-shaken standalone `.mojo` generation (with `_REQ_OVERLOAD_TYPES` gating for `_len`/`_py_bool` overloads, `llvm.expect.i1` branch hints on `_ByteBuf._grow`, pruned unreachable branches in `_make_tagged_call_block`/`ptr_ret_lines`/`fc_ptr_ret_lines`, `@no_inline` `_capi_set_err_out` cold error outlining, `@no_inline` `_fc_slow_` empty-passthrough fast entries, outer `_ukind` loop unswitching with `_SliceListAcc` excluding nested `while` loops from 4x duplication, and C vectorcall dispatcher skipping redundant scalar type loops for fixed-scalar signatures while using `CLOCK_MONOTONIC_COARSE` cache freshness checking and length-threshold fast routing before env-override lookup) and `mojo build -O3 --fp-mode contract=off --emit shared-lib` compilation via deterministic `flock`-guarded `__mojocache__/.stage_<module>/` staging (with `O_NOFOLLOW`/hardlink/FIFO/owner verification reusing Mojo's incremental compiler cache across edit/rebuild cycles) and cached in `__mojocache__/` with SHA-256 verification.
- `HotloopDispatcher_vectorcall` zero-frame tail-call gatekeeper for unguarded scalar/empty-string dispatch and `HL_GATE_STALE_TSC` / `HL_GATE_STALE_SLOW` flag encoding, plus non-generator iterative `fast_walk` AST analysis (`hotloop/_opt_analysis.py`) cutting AST transpilation overhead.
- `HOTLOOP_PRECOMPILE=1`: Optional verified `hotloop_rt.mojoc` precompiled preamble cache (`HOTLOOP_RUNTIME_CACHE_DIR` or `~/.cache/mojo-hotloop/rt_mojoc`), with `flock` locking, permission/SHA-256 checks, and automatic standalone fallback.

---

## Unsupported / Python Fallback Constructs

Functions using any of the following safely fall back to pure Python (or raise `HotloopNativeExecutionError` under `@hotloop(strict=True)`):
- `dict` or `set` parameter/return annotations, mutable container aliasing (`b = a`), escaping `{x}` set literals or set comprehensions, float set literals (`{1.0, 2.0}`), order-dependent or mutating `for x in s:` set iteration, `frozenset`, custom user `class` definitions, `yield` generators, `*args` / `**kwargs` variadic signatures
- `try` / `except` / `finally`, `with` context managers, `global` / `nonlocal`, `del x` / `del` on function parameters or slices, walrus `:=`, f-strings with dynamic/unsupported format specs (e.g. `,`/`_`, `%`, width > 512, prec > 50, `!s` with `:spec`) or non-trivial `!r`/`!a` conversions, 2-arg `round(x, ndigits)`, float `divmod()`, unproven `IfExp` object/container provenance
- Bounded `s.startswith(p, start, end)` / `s.endswith(p, start, end)` (policy-routed to Python semantics while `s[start:end].startswith/endswith(p)` executes natively), mutating/escaping writable strided / custom-subclass / foreign non-owning / unaligned / 0-stride broadcast / multi-dimensional NumPy buffers, slice assignment (`xs[1:3] = ...`), slice augmented assignment (`xs[1:3] += ...`), slice deletion (`del xs[1:3]`), empty untyped `list()` outside annotation, and self-referencing generator `xs.extend(x for x in xs)`
- Mojo reserved/convention keywords (`fn`, `var`, `struct`, `ref`, `trait`, `comptime`, `Self`, `out`, `mut`, `owned`, `borrowed`, `inout`, `read`) as identifiers


## Alpha.37 Additions
- **Exact Integer Combinatorics:** `math.comb(n, k)` and `math.perm(n, k)` (`perm(n)`) with `Int128` gcd-reduced arithmetic, `ValueError` domain checks, and arbitrary-precision `HOTLOOP_INTEGER_OVERFLOW` Python fallback.
- **ASCII String Predicate:** `str.istitle()` (ASCII fast path; non-ASCII falls back safely to Python).
- **Generalized Compiler Passes:** Lazy loop-invariant `min(s)` / `max(s)` / `sum(s)` hoisting (`loop-invariant-reduction`), `O(N)` prefix-sum transformation (`prefix-sum-O(N)`), and parallel multi-file `hotloop build f1.py f2.py ... --jobs N`.
