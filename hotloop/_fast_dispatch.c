/*
 * Copyright 2026 Gaurav Kumar Singh
 * SPDX-License-Identifier: Apache-2.0
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <structmember.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <time.h>
#if !defined(_WIN32)
#include <dlfcn.h>
#endif
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#include <cpuid.h>
#include <immintrin.h>
#endif

#if PY_VERSION_HEX < 0x030c0000 || PY_VERSION_HEX >= 0x030d0000
#error "hotloop._fast_dispatch requires CPython 3.12 (PyListObject/PyASCIIObject ABI)"
#endif
#ifdef Py_GIL_DISABLED
#error "hotloop._fast_dispatch does not support free-threaded CPython builds"
#endif

/* Direct C-ABI capsule entrypoint exported by compiled Mojo fast.so modules. */
typedef PyObject *(*hotloop_fast_fn_t)(
    PyObject *const *pool_items,
    PyObject *ctx_obj,
    PyObject *const *args,
    const int64_t *type_ptrs,
    PyObject *buf_mod,
    PyObject **out_err_msg
);

#if defined(__GNUC__) || defined(__clang__)
#define HL_LIKELY(x) __builtin_expect(!!(x), 1)
#define HL_UNLIKELY(x) __builtin_expect(!!(x), 0)
#define HL_NOINLINE __attribute__((noinline))
#define HL_NOINLINE_COLD __attribute__((noinline, cold))
#else
#define HL_LIKELY(x) (x)
#define HL_UNLIKELY(x) (x)
#define HL_NOINLINE
#define HL_NOINLINE_COLD
#endif

#define HL_SLOW_CALL_ORIGINAL   0
#define HL_SLOW_GENERIC         1
#define HL_SLOW_SEMANTICS       2
#define HL_SLOW_SLOWER          3
#define HL_SLOW_NATIVE_EXC      4
#define HL_SLOW_PY_EXCEPTION    5

#define HL_GATE_HAS_GUARDS 0x01
#define HL_GATE_HAS_COLL   0x02
#define HL_GATE_UNPREPARED 0x04
#define HL_GATE_NO_BIND    0x08
#define HL_GATE_STALE_TSC  0x10
#define HL_GATE_STALE_SLOW 0x20

typedef struct {
    PyObject_HEAD
    PyObject *dict;
    PyObject *weakreflist;
    vectorcallfunc vectorcall;

    /* Cache-line 0-1: hot vectorcall dispatch metadata */
    PyObject *fn;
    PyObject *code;
    PyObject *defaults;
    PyObject *kwdefaults;
    PyObject *closure;

    PyObject *compiled;
    PyObject *provenance_entry;
    hotloop_fast_fn_t fast_fn;
    PyObject *const *pool_items;
    PyObject *ctx_tuple;
    PyObject *buf_mod;
    PyObject *last_backend;
    Py_ssize_t call_count_native;

    Py_ssize_t param_count;
    Py_ssize_t empty_str_arg;
    uint64_t scalar_tag_mask;
    int64_t check_interval_ns;
    int64_t last_check_ns;
    uint64_t last_tsc;
    uint64_t tsc_interval;
    uint64_t validated_epoch;
    uint64_t root_epoch;

    uint8_t gate_flags;
    char strict_flag;
    char force_native;
    char can_bind_sig;
    char returns_list_str;
    char has_ndarray_type;
    char prepared;
    char watchers_armed;
    char root_watched;
    char has_guards;
    char warned_slower;

    Py_ssize_t min_buf_len;
    Py_ssize_t min_list_len;
    Py_ssize_t min_ret_str_len;
    Py_ssize_t call_count_fallback;
    PyObject **guard_bdicts;
    PyObject **guard_funcs;
    Py_ssize_t n_guard_bdicts;
    int64_t type_ptrs[20];

    /* Cold metadata */
    PyObject *module;
    PyObject *fallback_reason;
    PyObject *cache_check;
    PyObject *mod_file;
    PyObject *source_hash;
    PyObject *source_stamp;

    PyObject *wrapped;
    PyObject *name;
    PyObject *qualname;
    PyObject *doc;
    PyObject *annotations;
    PyObject *mod_name;

    PyObject *pool_tuple;
    PyObject *cap_obj;
    PyObject *guards_tuple;
    PyObject *bg_tuple;
    PyObject *mg_tuple;

    PyObject *os_mod;
    PyObject *env_obj;
    PyObject *env_dict;
    PyObject *array_cls;
    PyObject *nd_cls;
    PyObject *dispatch_mod;

    PyObject *slow_handler;
    PyObject *stale_checker;
    PyObject *buf_validator;
    PyObject *prep_helper;
    uint64_t aux_coll_mask;
    uint64_t ro_dict_mask;
    uint64_t ro_set_mask;
} HotloopDispatcherObject;

static int g_dict_wid = -1;
static int g_func_wid = -1;
static uint64_t g_guard_epoch = 1;
static uint64_t g_root_epoch = 1;
static PyInterpreterState *g_watcher_interp = NULL;

static int
hl_dict_watch_cb(PyDict_WatchEvent event, PyObject *dict, PyObject *key, PyObject *new_value)
{
    (void)event;
    (void)dict;
    (void)key;
    (void)new_value;
    g_guard_epoch++;
    return 0;
}

static int
hl_func_watch_cb(PyFunction_WatchEvent event, PyFunctionObject *func, PyObject *new_value)
{
    (void)func;
    (void)new_value;
    if (event != PyFunction_EVENT_CREATE && event != PyFunction_EVENT_DESTROY) {
        g_guard_epoch++;
        g_root_epoch++;
    }
    return 0;
}

static inline int
hl_watch_dict(PyObject *d)
{
    if (g_dict_wid >= 0 && d != NULL && PyDict_CheckExact(d)) {
        if (PyDict_Watch(g_dict_wid, d) < 0) {
            PyErr_Clear();
            return 0;
        }
        return 1;
    }
    return 0;
}

static inline void
hl_clear_guard_bdicts(HotloopDispatcherObject *d)
{
    if (d->guard_bdicts) {
        for (Py_ssize_t i = 0; i < d->n_guard_bdicts; i++) {
            Py_CLEAR(d->guard_bdicts[i]);
        }
        PyMem_Free(d->guard_bdicts);
        d->guard_bdicts = NULL;
    }
    if (d->guard_funcs) {
        for (Py_ssize_t i = 0; i < d->n_guard_bdicts; i++) {
            Py_CLEAR(d->guard_funcs[i]);
        }
        PyMem_Free(d->guard_funcs);
        d->guard_funcs = NULL;
    }
    d->n_guard_bdicts = 0;
}

static inline int
hl_sync_guard_bdicts(HotloopDispatcherObject *d)
{
    if (!d->guards_tuple) {
        hl_clear_guard_bdicts(d);
        return 1;
    }
    Py_ssize_t ng = PyTuple_GET_SIZE(d->guards_tuple);
    if (d->n_guard_bdicts != ng) {
        hl_clear_guard_bdicts(d);
        if (ng > 0) {
            d->guard_bdicts = (PyObject **)PyMem_Calloc((size_t)ng, sizeof(PyObject *));
            d->guard_funcs = (PyObject **)PyMem_Calloc((size_t)ng, sizeof(PyObject *));
            if (!d->guard_bdicts || !d->guard_funcs) {
                PyErr_NoMemory();
                PyErr_Clear();
                hl_clear_guard_bdicts(d);
                return 0;
            }
            d->n_guard_bdicts = ng;
        }
    }
    for (Py_ssize_t i = 0; i < ng; i++) {
        PyObject *item = PyTuple_GET_ITEM(d->guards_tuple, i);
        if (!hl_watch_dict(PyTuple_GET_ITEM(item, 0))) {
            return 0;
        }
        PyObject *bound = PyTuple_GET_ITEM(item, 2);
        if (!PyFunction_Check(bound)) {
            return 0;
        }
        Py_XSETREF(d->guard_funcs[i], Py_NewRef(bound));
#if PY_VERSION_HEX >= 0x030c0000 && PY_VERSION_HEX < 0x030d0000
        PyObject *bdict = ((PyFunctionObject *)bound)->func_dict;
        if (bdict != NULL) {
            if (!hl_watch_dict(bdict)) {
                return 0;
            }
            Py_XSETREF(d->guard_bdicts[i], Py_NewRef(bdict));
        } else {
            Py_CLEAR(d->guard_bdicts[i]);
        }
#else
        return 0;
#endif
    }
    return 1;
}

static PyObject *g_str_native = NULL;
static PyObject *g_str_environ = NULL;
static PyObject *g_str_data = NULL;
static PyObject *g_str_get = NULL;
static PyObject *g_str_strip = NULL;
static PyObject *g_str_lower = NULL;
static PyObject *g_str_original = NULL;
static PyObject *g_str_dict = NULL;
static PyObject *g_str_math = NULL;
static PyObject *g_str_numpy = NULL;
static PyObject *g_str_ndarray = NULL;
static PyObject *g_str_verify_owner = NULL;
static PyObject *g_str_verify_extent = NULL;
static PyObject *g_str_strict_env = NULL;
static PyObject *g_str_force_env = NULL;
static PyObject *g_str_strict_perf_env = NULL;
static PyObject *g_str_fallback_slower = NULL;
static PyObject *g_bytes_strict_env = NULL;
static PyObject *g_bytes_force_env = NULL;
static PyObject *g_bytes_strict_perf_env = NULL;

static PyObject *g_str_reason_ownership = NULL;
static PyObject *g_str_reason_provenance = NULL;
static PyObject *g_str_reason_buf = NULL;
static PyObject *g_str_reason_obj = NULL;
static PyObject *g_str_empty = NULL;

static PyObject *g_set_truthy = NULL;
static PyObject *g_set_falsy = NULL;

static PyObject *g_np_mod_cached = NULL;
static PyObject *g_np_f64_cls = NULL;
static PyObject *g_np_i64_cls = NULL;
static PyObject *g_np_bool_cls = NULL;

static int g_tsc_guard_enabled = 0;
static uint64_t g_tsc_khz = 1000000ULL;
static int g_hl_avx2_hw = 0;
static int g_hl_vmath_init = 0;
static void *g_hl_mvec_handle = NULL;
static int64_t g_hl_vmath[8] = {0, 0, 0, 0, 0, 0, 0, 0};

static int
hl_detect_avx2_osxsave(void)
{
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
    unsigned int eax = 0, ebx = 0, ecx = 0, edx = 0;
    if (__get_cpuid_max(0u, NULL) < 7u) {
        return 0;
    }
    __cpuid(1u, eax, ebx, ecx, edx);
    if ((ecx & ((1u << 27) | (1u << 28))) != ((1u << 27) | (1u << 28))) {
        return 0;
    }
    uint32_t xcr0_lo = 0, xcr0_hi = 0;
    __asm__ __volatile__("xgetbv" : "=a"(xcr0_lo), "=d"(xcr0_hi) : "c"(0));
    if ((xcr0_lo & 0x6u) != 0x6u) {
        return 0;
    }
    __cpuid_count(7u, 0u, eax, ebx, ecx, edx);
    if ((ebx & (1u << 5)) == 0u) {
        return 0;
    }
    return 1;
#else
    return 0;
#endif
}

static void
hl_init_vecmath_once(void)
{
    if (g_hl_vmath_init) {
        return;
    }
    g_hl_vmath_init = 1;
    if (!g_hl_avx2_hw) {
        return;
    }
#if !defined(_WIN32) && defined(__x86_64__)
    static const char *const sym_names[8] = {
        "_ZGVdN4v_sin",
        "_ZGVdN4v_cos",
        "_ZGVdN4vv_atan2",
        "_ZGVdN4v_exp",
        "_ZGVdN4v_log",
        "_ZGVdN4vv_pow",
        "_ZGVdN4v_tan",
        "_ZGVdN4vv_hypot",
    };
    void *h = dlopen("libmvec.so.1", RTLD_LAZY);
    if (!h) {
        return;
    }
    g_hl_mvec_handle = h;
    for (int i = 0; i < 8; i++) {
        void *sym = dlsym(h, sym_names[i]);
        g_hl_vmath[i] = sym ? (int64_t)(uintptr_t)sym : 0;
    }
#endif
}

static int64_t hl_pyds_table_ptr(void);

static int64_t
hl_vecmath_table_ptr(void)
{
    if (!g_hl_avx2_hw) {
        return 0;
    }
    const char *disable = getenv("HOTLOOP_NO_AVX2");
    if (disable && (disable[0] == '1' || disable[0] == 't' || disable[0] == 'T' ||
                    disable[0] == 'y' || disable[0] == 'Y')) {
        return 0;
    }
    hl_init_vecmath_once();
    return g_hl_mvec_handle ? (int64_t)(uintptr_t)g_hl_vmath : 0;
}

static int
hl_detect_invariant_tsc(void)
{
    const char *disable = getenv("HOTLOOP_NO_RDTSC");
    if (disable && (disable[0] == '1' || disable[0] == 't' || disable[0] == 'T' ||
                    disable[0] == 'y' || disable[0] == 'Y')) {
        return 0;
    }
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
    unsigned int eax = 0, ebx = 0, ecx = 0, edx = 0;
    if (__get_cpuid_max(0x80000000u, NULL) >= 0x80000007u) {
        __cpuid(0x80000007u, eax, ebx, ecx, edx);
        if ((edx & (1u << 8)) != 0u) {
            return 1;
        }
    }
#endif
    return 0;
}

static inline uint64_t
hl_read_tsc(void)
{
#if defined(__x86_64__) || defined(_M_X64)
    uint32_t lo, hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((uint64_t)hi << 32) | (uint64_t)lo;
#else
    return 0;
#endif
}

static inline int64_t
hl_monotonic_ns(int use_coarse)
{
    struct timespec ts;
#ifdef CLOCK_MONOTONIC_COARSE
    if (use_coarse && clock_gettime(CLOCK_MONOTONIC_COARSE, &ts) == 0) {
        return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
    }
#else
    (void)use_coarse;
#endif
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return 0;
    }
    return (int64_t)ts.tv_sec * 1000000000LL + (int64_t)ts.tv_nsec;
}

static uint64_t
hl_calibrate_tsc_khz(void)
{
    uint64_t khz_samples[3];
    int valid = 0;
    for (int trial = 0; trial < 3; trial++) {
        uint64_t ca0 = hl_read_tsc();
        int64_t t0 = hl_monotonic_ns(0);
        uint64_t cb0 = hl_read_tsc();
        uint64_t ca1 = ca0, cb1 = cb0;
        int64_t t1 = t0;
        for (int spin = 0; spin < 1000000; spin++) {
            ca1 = hl_read_tsc();
            t1 = hl_monotonic_ns(0);
            cb1 = hl_read_tsc();
            if ((t1 - t0) >= 200000LL) {
                break;
            }
        }
        int64_t dt = t1 - t0;
        if (dt >= 100000LL && dt <= 2000000LL && cb0 >= ca0 && cb1 >= ca1 &&
            (cb0 - ca0) < 200000ULL && (cb1 - ca1) < 200000ULL) {
            uint64_t mid0 = ca0 + ((cb0 - ca0) >> 1);
            uint64_t mid1 = ca1 + ((cb1 - ca1) >> 1);
            if (mid1 > mid0) {
                uint64_t khz = ((mid1 - mid0) * 1000000ULL) / (uint64_t)dt;
                if (khz < 500000ULL) khz = 500000ULL;
                if (khz > 10000000ULL) khz = 10000000ULL;
                khz_samples[valid++] = khz;
            }
        }
    }
    if (valid == 3) {
        uint64_t a = khz_samples[0], b = khz_samples[1], c = khz_samples[2];
        if (a > b) { uint64_t tmp = a; a = b; b = tmp; }
        if (b > c) { uint64_t tmp = b; b = c; c = tmp; }
        if (a > b) { uint64_t tmp = a; a = b; b = tmp; }
        return b;
    }
    if (valid > 0) {
        return khz_samples[0];
    }
    return 1000000ULL;
}

static inline int
hl_bytes_env_is_truthy(PyObject *bval)
{
    const char *s = PyBytes_AS_STRING(bval);
    Py_ssize_t n = PyBytes_GET_SIZE(bval);
    Py_ssize_t l = 0, r = n;
    while (l < r && (s[l] == ' ' || s[l] == '\t' || s[l] == '\n' || s[l] == '\r')) l++;
    while (r > l && (s[r - 1] == ' ' || s[r - 1] == '\t' || s[r - 1] == '\n' || s[r - 1] == '\r')) r--;
    Py_ssize_t m = r - l;
    if (m == 1) return s[l] == '1';
    if (m == 3) {
        const char *p = s + l;
        return (p[0] == 'y' || p[0] == 'Y') && (p[1] == 'e' || p[1] == 'E') && (p[2] == 's' || p[2] == 'S');
    }
    if (m == 4) {
        const char *p = s + l;
        return (p[0] == 't' || p[0] == 'T') && (p[1] == 'r' || p[1] == 'R') && (p[2] == 'u' || p[2] == 'U') && (p[3] == 'e' || p[3] == 'E');
    }
    return 0;
}

static inline PyObject *
hl_get_live_env_dict(HotloopDispatcherObject *d)
{
    PyObject *ed = d->env_dict;
    if (HL_UNLIKELY(ed == NULL || !PyDict_CheckExact(ed) || d->os_mod == NULL || d->env_obj == NULL)) {
        return NULL;
    }
    PyObject *os_dict = PyModule_GetDict(d->os_mod);
    if (HL_UNLIKELY(!os_dict || !PyDict_CheckExact(os_dict))) {
        return NULL;
    }
    PyObject *cur_env = PyDict_GetItemWithError(os_dict, g_str_environ);
    if (HL_UNLIKELY(cur_env != d->env_obj)) {
        if (PyErr_Occurred()) PyErr_Clear();
        return NULL;
    }
    PyObject **edict_ptr = _PyObject_GetDictPtr(cur_env);
    if (HL_LIKELY(edict_ptr != NULL && *edict_ptr != NULL && PyDict_CheckExact(*edict_ptr))) {
        PyObject *cur_data = PyDict_GetItemWithError(*edict_ptr, g_str_data);
        if (HL_LIKELY(cur_data == ed)) {
            return ed;
        }
        if (PyErr_Occurred()) PyErr_Clear();
        return NULL;
    }
    return NULL;
}

static inline int
hl_env_truthy(HotloopDispatcherObject *d, PyObject *key_str, PyObject *key_bytes)
{
    PyObject *os_mod = d->os_mod;
    PyObject *env_dict = hl_get_live_env_dict(d);
    PyObject *val = NULL;
    if (HL_LIKELY(env_dict != NULL)) {
        PyObject *raw = key_bytes ? PyDict_GetItemWithError(env_dict, key_bytes) : NULL;
        if (raw == NULL && !PyErr_Occurred() && key_str) {
            raw = PyDict_GetItemWithError(env_dict, key_str);
        }
        if (raw == NULL) {
            if (PyErr_Occurred()) {
                PyErr_Clear();
            }
            return 0;
        }
        if (PyBytes_Check(raw)) {
            return hl_bytes_env_is_truthy(raw);
        }
        val = Py_NewRef(raw);
    } else {
        if (!os_mod) {
            return 0;
        }
        PyObject *os_dict = PyModule_GetDict(os_mod);
        if (!os_dict || !PyDict_CheckExact(os_dict)) {
            return 0;
        }
        PyObject *environ_obj = PyDict_GetItemWithError(os_dict, g_str_environ);
        if (!environ_obj) {
            if (PyErr_Occurred()) {
                PyErr_Clear();
            }
            return 0;
        }
        val = PyObject_CallMethodOneArg(environ_obj, g_str_get, key_str);
        if (!val) {
            PyErr_Clear();
            return 0;
        }
    }
    if (val == Py_None || !PyUnicode_Check(val)) {
        Py_DECREF(val);
        return 0;
    }
    int c1 = PySet_Contains(g_set_truthy, val);
    if (c1 > 0) {
        Py_DECREF(val);
        return 1;
    }
    if (c1 < 0) {
        PyErr_Clear();
    }
    int c2 = PySet_Contains(g_set_falsy, val);
    if (c2 > 0) {
        Py_DECREF(val);
        return 0;
    }
    if (c2 < 0) {
        PyErr_Clear();
    }
    PyObject *stripped = PyObject_CallMethodNoArgs(val, g_str_strip);
    Py_DECREF(val);
    if (!stripped) {
        PyErr_Clear();
        return 0;
    }
    PyObject *lowered = PyObject_CallMethodNoArgs(stripped, g_str_lower);
    Py_DECREF(stripped);
    if (!lowered) {
        PyErr_Clear();
        return 0;
    }
    int c3 = PySet_Contains(g_set_truthy, lowered);
    Py_DECREF(lowered);
    if (c3 < 0) {
        PyErr_Clear();
        return 0;
    }
    return c3 > 0;
}

static inline int
hl_compute_is_forced(HotloopDispatcherObject *d)
{
    if (d->force_native || d->strict_flag) {
        return 1;
    }
    return hl_env_truthy(d, g_str_force_env, g_bytes_force_env)
        || hl_env_truthy(d, g_str_strict_env, g_bytes_strict_env);
}

static int64_t
hl_unicode_raw(PyObject *u, int64_t *out_meta, const void **out_data)
{
    if (!u || !PyUnicode_Check(u)) {
        if (out_meta) {
            out_meta[0] = 0;
        }
        if (out_data) {
            *out_data = NULL;
        }
        return -1;
    }
    if (out_meta) {
        out_meta[0] = (int64_t)PyUnicode_KIND(u);
    }
    if (out_data) {
        *out_data = PyUnicode_DATA(u);
    }
    return (int64_t)PyUnicode_GET_LENGTH(u);
}

static PyObject *
hl_new_ascii_str(const uint8_t *p, int64_t len)
{
    if (HL_UNLIKELY(len <= 0)) {
        return PyUnicode_New(0, 0);
    }
    if (HL_UNLIKELY(len == 1)) {
        return PyUnicode_FromKindAndData(PyUnicode_1BYTE_KIND, p, 1);
    }
    PyObject *sub = PyUnicode_New((Py_ssize_t)len, 127);
    if (!sub) {
        PyErr_Clear();
        return NULL;
    }
    memcpy(PyUnicode_1BYTE_DATA(sub), p, (size_t)len);
    return sub;
}

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
__attribute__((target("avx2")))
static int64_t
hl_utf8_scan_avx2(const uint8_t *p, int64_t len, uint32_t *out_max_cp)
{
    Py_ssize_t cp_len = 0;
    uint32_t max_cp = 0;
    int64_t i = 0;
    while (i < len) {
        if (i + 32 <= len) {
            __m256i v = _mm256_loadu_si256((const __m256i *)(p + i));
            uint32_t mask = (uint32_t)_mm256_movemask_epi8(v);
            if (mask == 0) {
                if (max_cp < 127u) {
                    max_cp = 127u;
                }
                cp_len += 32;
                i += 32;
                continue;
            }
            int tz = __builtin_ctz(mask);
            if (tz > 0) {
                if (max_cp < 127u) {
                    max_cp = 127u;
                }
                cp_len += tz;
                i += tz;
            }
        }
        uint8_t b0 = p[i];
        if (HL_LIKELY(b0 < 0x80u)) {
            if (b0 > max_cp) {
                max_cp = b0;
            }
            cp_len++;
            i++;
        } else if ((b0 & 0xE0u) == 0xC0u) {
            if (HL_UNLIKELY(i + 2 > len)) {
                return -1;
            }
            uint8_t b1 = p[i + 1];
            if (HL_UNLIKELY((b1 & 0xC0u) != 0x80u)) {
                return -1;
            }
            uint32_t cp = ((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(b1 & 0x3Fu);
            if (HL_UNLIKELY(cp < 0x80u)) {
                return -1;
            }
            if (cp > max_cp) {
                max_cp = cp;
            }
            cp_len++;
            i += 2;
        } else if ((b0 & 0xF0u) == 0xE0u) {
            if (HL_UNLIKELY(i + 3 > len)) {
                return -1;
            }
            uint8_t b1 = p[i + 1];
            uint8_t b2 = p[i + 2];
            if (HL_UNLIKELY(((b1 & 0xC0u) != 0x80u) || ((b2 & 0xC0u) != 0x80u))) {
                return -1;
            }
            uint32_t cp = ((uint32_t)(b0 & 0x0Fu) << 12) | ((uint32_t)(b1 & 0x3Fu) << 6) | (uint32_t)(b2 & 0x3Fu);
            if (HL_UNLIKELY(cp < 0x800u || (cp >= 0xD800u && cp <= 0xDFFFu))) {
                return -1;
            }
            if (cp > max_cp) {
                max_cp = cp;
            }
            cp_len++;
            i += 3;
        } else if ((b0 & 0xF8u) == 0xF0u) {
            if (HL_UNLIKELY(i + 4 > len)) {
                return -1;
            }
            uint8_t b1 = p[i + 1];
            uint8_t b2 = p[i + 2];
            uint8_t b3 = p[i + 3];
            if (HL_UNLIKELY(((b1 & 0xC0u) != 0x80u) || ((b2 & 0xC0u) != 0x80u) || ((b3 & 0xC0u) != 0x80u))) {
                return -1;
            }
            uint32_t cp = ((uint32_t)(b0 & 0x07u) << 18) | ((uint32_t)(b1 & 0x3Fu) << 12)
                        | ((uint32_t)(b2 & 0x3Fu) << 6) | (uint32_t)(b3 & 0x3Fu);
            if (HL_UNLIKELY(cp < 0x10000u || cp > 0x10FFFFu)) {
                return -1;
            }
            if (cp > max_cp) {
                max_cp = cp;
            }
            cp_len++;
            i += 4;
        } else {
            return -1;
        }
    }
    *out_max_cp = max_cp;
    return (int64_t)cp_len;
}

__attribute__((target("avx2")))
static void
hl_utf8_fill_u1_avx2(const uint8_t *p, int64_t len, Py_UCS1 *out)
{
    int64_t i = 0;
    Py_ssize_t k = 0;
    while (i < len) {
        if (i + 32 <= len) {
            __m256i v = _mm256_loadu_si256((const __m256i *)(p + i));
            uint32_t mask = (uint32_t)_mm256_movemask_epi8(v);
            if (mask == 0) {
                _mm256_storeu_si256((__m256i *)(out + k), v);
                i += 32;
                k += 32;
                continue;
            }
            int tz = __builtin_ctz(mask);
            if (tz > 0) {
                memcpy(out + k, p + i, (size_t)tz);
                i += tz;
                k += tz;
            }
        }
        uint8_t b0 = p[i];
        if (HL_LIKELY(b0 < 0x80u)) {
            out[k++] = b0;
            i++;
        } else {
            out[k++] = (Py_UCS1)(((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(p[i + 1] & 0x3Fu));
            i += 2;
        }
    }
}

__attribute__((target("avx2")))
static void
hl_utf8_fill_u2_avx2(const uint8_t *p, int64_t len, Py_UCS2 *out)
{
    int64_t i = 0;
    Py_ssize_t k = 0;
    while (i < len) {
        if (i + 16 <= len) {
            __m128i v = _mm_loadu_si128((const __m128i *)(p + i));
            uint32_t mask = (uint32_t)_mm_movemask_epi8(v);
            if (mask == 0) {
                _mm256_storeu_si256((__m256i *)(out + k), _mm256_cvtepu8_epi16(v));
                i += 16;
                k += 16;
                continue;
            }
            int tz = __builtin_ctz(mask);
            if (tz >= 8) {
                _mm_storeu_si128((__m128i *)(out + k), _mm_cvtepu8_epi16(v));
                i += 8;
                k += 8;
                tz -= 8;
            }
            for (int t = 0; t < tz; t++) {
                out[k++] = p[i++];
            }
        }
        uint8_t b0 = p[i];
        if (HL_LIKELY(b0 < 0x80u)) {
            out[k++] = b0;
            i++;
        } else if ((b0 & 0xE0u) == 0xC0u) {
            out[k++] = (Py_UCS2)(((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(p[i + 1] & 0x3Fu));
            i += 2;
        } else {
            out[k++] = (Py_UCS2)(((uint32_t)(b0 & 0x0Fu) << 12) | ((uint32_t)(p[i + 1] & 0x3Fu) << 6) | (uint32_t)(p[i + 2] & 0x3Fu));
            i += 3;
        }
    }
}

__attribute__((target("avx2")))
static void
hl_utf8_fill_u4_avx2(const uint8_t *p, int64_t len, Py_UCS4 *out)
{
    int64_t i = 0;
    Py_ssize_t k = 0;
    while (i < len) {
        if (i + 16 <= len) {
            __m128i v = _mm_loadu_si128((const __m128i *)(p + i));
            uint32_t mask = (uint32_t)_mm_movemask_epi8(v);
            if (mask == 0) {
                _mm256_storeu_si256((__m256i *)(out + k), _mm256_cvtepu8_epi32(v));
                _mm256_storeu_si256((__m256i *)(out + k + 8), _mm256_cvtepu8_epi32(_mm_srli_si128(v, 8)));
                i += 16;
                k += 16;
                continue;
            }
            int tz = __builtin_ctz(mask);
            if (tz >= 8) {
                _mm256_storeu_si256((__m256i *)(out + k), _mm256_cvtepu8_epi32(v));
                i += 8;
                k += 8;
                tz -= 8;
            }
            for (int t = 0; t < tz; t++) {
                out[k++] = p[i++];
            }
        }
        uint8_t b0 = p[i];
        if (HL_LIKELY(b0 < 0x80u)) {
            out[k++] = b0;
            i++;
        } else if ((b0 & 0xE0u) == 0xC0u) {
            out[k++] = ((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(p[i + 1] & 0x3Fu);
            i += 2;
        } else if ((b0 & 0xF0u) == 0xE0u) {
            out[k++] = ((uint32_t)(b0 & 0x0Fu) << 12) | ((uint32_t)(p[i + 1] & 0x3Fu) << 6) | (uint32_t)(p[i + 2] & 0x3Fu);
            i += 3;
        } else {
            out[k++] = ((uint32_t)(b0 & 0x07u) << 18) | ((uint32_t)(p[i + 1] & 0x3Fu) << 12)
                     | ((uint32_t)(p[i + 2] & 0x3Fu) << 6) | (uint32_t)(p[i + 3] & 0x3Fu);
            i += 4;
        }
    }
}
#endif

static inline int hl_env_no_avx2_disabled(void);

static PyObject *
hl_new_utf8_str_direct(const uint8_t *p, int64_t len)
{
    if (HL_UNLIKELY(len <= 0)) {
        return g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
    }
    if (HL_UNLIKELY(len > (int64_t)PY_SSIZE_T_MAX)) {
        return NULL;
    }
    if (len < 64) {
        uint64_t hi = 0;
        int64_t k = 0;
        for (; k + 8 <= len; k += 8) {
            uint64_t w;
            memcpy(&w, p + k, 8);
            hi |= w;
        }
        uint8_t tail_hi = 0;
        for (; k < len; k++) {
            tail_hi |= p[k];
        }
        if (HL_LIKELY(((hi & 0x8080808080808080ULL) | (uint64_t)(tail_hi & 0x80u)) == 0)) {
            PyObject *u = PyUnicode_New((Py_ssize_t)len, 127);
            if (HL_UNLIKELY(!u)) {
                return NULL;
            }
            memcpy((char *)(((PyASCIIObject *)u) + 1), p, (size_t)len);
            return u;
        }
        return PyUnicode_FromStringAndSize((const char *)p, (Py_ssize_t)len);
    }

    Py_ssize_t cp_len = 0;
    uint32_t max_cp = 0;
    int64_t i = 0;
    int use_avx2 = 0;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
    use_avx2 = (g_hl_avx2_hw && !hl_env_no_avx2_disabled());
    if (use_avx2) {
        int64_t res_len = hl_utf8_scan_avx2(p, len, &max_cp);
        if (HL_UNLIKELY(res_len < 0)) {
            goto fallback;
        }
        cp_len = (Py_ssize_t)res_len;
    } else
#endif
    {
        /* 8-byte SWAR ASCII fast-skip scalar fallback (non-AVX2 & short strings). */
        while (i < len) {
            while (i + 8 <= len) {
                uint64_t w;
                memcpy(&w, p + i, 8);
                if (w & 0x8080808080808080ULL) {
                    break;
                }
                if (max_cp < 127u) {
                    max_cp = 127u;
                }
                cp_len += 8;
                i += 8;
            }
            if (i >= len) {
                break;
            }
            uint8_t b0 = p[i];
            if (HL_LIKELY(b0 < 0x80u)) {
                if (b0 > max_cp) {
                    max_cp = b0;
                }
                cp_len++;
                i++;
            } else if ((b0 & 0xE0u) == 0xC0u) {
                if (HL_UNLIKELY(i + 2 > len)) {
                    goto fallback;
                }
                uint8_t b1 = p[i + 1];
                if (HL_UNLIKELY((b1 & 0xC0u) != 0x80u)) {
                    goto fallback;
                }
                uint32_t cp = ((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(b1 & 0x3Fu);
                if (HL_UNLIKELY(cp < 0x80u)) {
                    goto fallback;
                }
                if (cp > max_cp) {
                    max_cp = cp;
                }
                cp_len++;
                i += 2;
            } else if ((b0 & 0xF0u) == 0xE0u) {
                if (HL_UNLIKELY(i + 3 > len)) {
                    goto fallback;
                }
                uint8_t b1 = p[i + 1];
                uint8_t b2 = p[i + 2];
                if (HL_UNLIKELY(((b1 & 0xC0u) != 0x80u) || ((b2 & 0xC0u) != 0x80u))) {
                    goto fallback;
                }
                uint32_t cp = ((uint32_t)(b0 & 0x0Fu) << 12) | ((uint32_t)(b1 & 0x3Fu) << 6) | (uint32_t)(b2 & 0x3Fu);
                if (HL_UNLIKELY(cp < 0x800u || (cp >= 0xD800u && cp <= 0xDFFFu))) {
                    goto fallback;
                }
                if (cp > max_cp) {
                    max_cp = cp;
                }
                cp_len++;
                i += 3;
            } else if ((b0 & 0xF8u) == 0xF0u) {
                if (HL_UNLIKELY(i + 4 > len)) {
                    goto fallback;
                }
                uint8_t b1 = p[i + 1];
                uint8_t b2 = p[i + 2];
                uint8_t b3 = p[i + 3];
                if (HL_UNLIKELY(((b1 & 0xC0u) != 0x80u) || ((b2 & 0xC0u) != 0x80u) || ((b3 & 0xC0u) != 0x80u))) {
                    goto fallback;
                }
                uint32_t cp = ((uint32_t)(b0 & 0x07u) << 18) | ((uint32_t)(b1 & 0x3Fu) << 12)
                            | ((uint32_t)(b2 & 0x3Fu) << 6) | (uint32_t)(b3 & 0x3Fu);
                if (HL_UNLIKELY(cp < 0x10000u || cp > 0x10FFFFu)) {
                    goto fallback;
                }
                if (cp > max_cp) {
                    max_cp = cp;
                }
                cp_len++;
                i += 4;
            } else {
                goto fallback;
            }
        }
    }

    /* Single exact final-width allocation: avoids Latin-1 -> UCS-2 -> UCS-4 widening reallocs. */
    PyObject *sub = PyUnicode_New(cp_len, (Py_UCS4)max_cp);
    if (HL_UNLIKELY(!sub)) {
        PyErr_Clear();
        return NULL;
    }

    /* Pass 2: decode directly into the exact target width buffer. */
    if (max_cp < 0x80u) {
        memcpy(PyUnicode_1BYTE_DATA(sub), p, (size_t)len);
    } else if (max_cp < 0x100u) {
        Py_UCS1 *out = PyUnicode_1BYTE_DATA(sub);
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
        if (use_avx2) {
            hl_utf8_fill_u1_avx2(p, len, out);
        } else
#endif
        {
            Py_ssize_t k = 0;
            for (i = 0; i < len; ) {
                while (i + 8 <= len) {
                    uint64_t w;
                    memcpy(&w, p + i, 8);
                    if (w & 0x8080808080808080ULL) {
                        break;
                    }
                    memcpy(out + k, &w, 8);
                    i += 8;
                    k += 8;
                }
                if (i >= len) {
                    break;
                }
                uint8_t b0 = p[i];
                if (HL_LIKELY(b0 < 0x80u)) {
                    out[k++] = b0;
                    i++;
                } else {
                    out[k++] = (Py_UCS1)(((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(p[i + 1] & 0x3Fu));
                    i += 2;
                }
            }
        }
    } else if (max_cp < 0x10000u) {
        Py_UCS2 *out = PyUnicode_2BYTE_DATA(sub);
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
        if (use_avx2) {
            hl_utf8_fill_u2_avx2(p, len, out);
        } else
#endif
        {
            Py_ssize_t k = 0;
            for (i = 0; i < len; ) {
                uint8_t b0 = p[i];
                if (HL_LIKELY(b0 < 0x80u)) {
                    out[k++] = b0;
                    i++;
                } else if ((b0 & 0xE0u) == 0xC0u) {
                    out[k++] = (Py_UCS2)(((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(p[i + 1] & 0x3Fu));
                    i += 2;
                } else {
                    out[k++] = (Py_UCS2)(((uint32_t)(b0 & 0x0Fu) << 12) | ((uint32_t)(p[i + 1] & 0x3Fu) << 6) | (uint32_t)(p[i + 2] & 0x3Fu));
                    i += 3;
                }
            }
        }
    } else {
        Py_UCS4 *out = PyUnicode_4BYTE_DATA(sub);
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
        if (use_avx2) {
            hl_utf8_fill_u4_avx2(p, len, out);
        } else
#endif
        {
            Py_ssize_t k = 0;
            for (i = 0; i < len; ) {
                uint8_t b0 = p[i];
                if (HL_LIKELY(b0 < 0x80u)) {
                    out[k++] = b0;
                    i++;
                } else if ((b0 & 0xE0u) == 0xC0u) {
                    out[k++] = ((uint32_t)(b0 & 0x1Fu) << 6) | (uint32_t)(p[i + 1] & 0x3Fu);
                    i += 2;
                } else if ((b0 & 0xF0u) == 0xE0u) {
                    out[k++] = ((uint32_t)(b0 & 0x0Fu) << 12) | ((uint32_t)(p[i + 1] & 0x3Fu) << 6) | (uint32_t)(p[i + 2] & 0x3Fu);
                    i += 3;
                } else {
                    out[k++] = ((uint32_t)(b0 & 0x07u) << 18) | ((uint32_t)(p[i + 1] & 0x3Fu) << 12)
                             | ((uint32_t)(p[i + 2] & 0x3Fu) << 6) | (uint32_t)(p[i + 3] & 0x3Fu);
                    i += 4;
                }
            }
        }
    }
    return sub;

fallback:
    return PyUnicode_FromStringAndSize((const char *)p, (Py_ssize_t)len);
}

static int64_t
hl_try_acquire_buf1d(
    PyObject *p,
    int64_t is_float64,
    int64_t list_tp,
    int64_t ndarray_tp,
    int64_t array_tp,
    int64_t mv_tp,
    Py_buffer *pb,
    int64_t *is_np_out,
    int64_t *stride_elems_out,
    int64_t allow_writable_strided,
    PyObject *buf_mod
)
{
    uintptr_t tp = (uintptr_t)Py_TYPE(p);
    if (tp == (uintptr_t)list_tp) {
        *stride_elems_out = 1;
        *is_np_out = 0;
        return -1;
    }
    int is_nd = (ndarray_tp != 0) && (tp == (uintptr_t)ndarray_tp);
    int is_mv = (tp == (uintptr_t)mv_tp);
    if (HL_UNLIKELY(!(is_nd || (tp == (uintptr_t)array_tp) || is_mv))) {
        *stride_elems_out = 1;
        *is_np_out = 0;
        return -2;
    }
    if (HL_UNLIKELY(is_mv)) {
        PyObject *bm = (buf_mod && buf_mod != Py_None) ? Py_NewRef(buf_mod) : PyImport_ImportModule("hotloop._buffer");
        int owner_ok = 0;
        if (bm && g_str_verify_owner) {
            PyObject *res_o = PyObject_CallMethodOneArg(bm, g_str_verify_owner, p);
            if (res_o) {
                owner_ok = (PyObject_IsTrue(res_o) == 1);
                Py_DECREF(res_o);
            }
        }
        Py_XDECREF(bm);
        if (PyErr_Occurred()) {
            PyErr_Clear();
        }
        if (!owner_ok) {
            *stride_elems_out = 1;
            *is_np_out = 0;
            return -2;
        }
    }
    if (HL_UNLIKELY(PyObject_GetBuffer(p, pb, 0x011C) != 0)) {
        PyErr_Clear();
        *stride_elems_out = 1;
        *is_np_out = 0;
        return -2;
    }
    if (HL_UNLIKELY(pb->ndim != 1 || pb->suboffsets != NULL || pb->itemsize != 8 || pb->shape == NULL)) {
        PyBuffer_Release(pb);
        *stride_elems_out = 1;
        *is_np_out = 0;
        return -2;
    }
    const char *fmt = pb->format;
    int fmt_ok = 0;
    if (fmt != NULL) {
        if (is_float64) {
            fmt_ok = ((fmt[0] == 'd' && fmt[1] == '\0') || (fmt[0] == '@' && fmt[1] == 'd' && fmt[2] == '\0'));
        } else {
            fmt_ok = (((fmt[0] == 'q' || fmt[0] == 'l') && fmt[1] == '\0') ||
                      (fmt[0] == '@' && (fmt[1] == 'q' || fmt[1] == 'l') && fmt[2] == '\0'));
        }
    }
    if (HL_UNLIKELY(!fmt_ok)) {
        PyBuffer_Release(pb);
        *stride_elems_out = 1;
        *is_np_out = 0;
        return -2;
    }
    Py_ssize_t length = pb->shape[0];
    if (HL_UNLIKELY(length < 0 || pb->len != length * 8)) {
        PyBuffer_Release(pb);
        *stride_elems_out = 1;
        *is_np_out = 0;
        return -2;
    }
    int64_t stride_elems = 1;
    if (HL_LIKELY(length > 0)) {
        uintptr_t baddr = (uintptr_t)pb->buf;
        if (HL_UNLIKELY(pb->strides == NULL || baddr == 0 || (baddr & 7u) != 0)) {
            PyBuffer_Release(pb);
            *stride_elems_out = 1;
            *is_np_out = 0;
            return -2;
        }
        Py_ssize_t stride_b = pb->strides[0];
        if (HL_UNLIKELY(stride_b != 8)) {
            if (((!allow_writable_strided) && pb->readonly == 0) || stride_b == 0 || (stride_b & 7) != 0) {
                PyBuffer_Release(pb);
                *stride_elems_out = 1;
                *is_np_out = 0;
                return -2;
            }
            int64_t s_elems = (int64_t)stride_b >> 3;
            int64_t abs_se = s_elems >= 0 ? s_elems : -s_elems;
            if (abs_se > 1099511627776LL || (length > 1 && (length - 1) > (1099511627776LL / abs_se))) {
                PyBuffer_Release(pb);
                *stride_elems_out = 1;
                *is_np_out = 0;
                return -2;
            }
            int64_t min_byte_off = (stride_b < 0) ? ((int64_t)(length - 1) * (int64_t)stride_b) : 0;
            if ((int64_t)baddr + min_byte_off < 4096LL) {
                PyBuffer_Release(pb);
                *stride_elems_out = 1;
                *is_np_out = 0;
                return -2;
            }
            if (is_mv || pb->readonly == 0) {
                PyObject *bm = (buf_mod && buf_mod != Py_None) ? Py_NewRef(buf_mod) : PyImport_ImportModule("hotloop._buffer");
                int v_ok = 0;
                if (bm && g_str_verify_extent) {
                    PyObject *buf_i = PyLong_FromUnsignedLongLong((unsigned long long)baddr);
                    PyObject *len_i = PyLong_FromSsize_t(length);
                    PyObject *str_i = PyLong_FromSsize_t(stride_b);
                    if (buf_i && len_i && str_i) {
                        PyObject *vr = PyObject_CallMethodObjArgs(bm, g_str_verify_extent, p, buf_i, len_i, str_i, NULL);
                        if (vr) {
                            v_ok = (PyObject_IsTrue(vr) == 1);
                            Py_DECREF(vr);
                        }
                    }
                    Py_XDECREF(buf_i);
                    Py_XDECREF(len_i);
                    Py_XDECREF(str_i);
                }
                Py_XDECREF(bm);
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                }
                if (!v_ok) {
                    PyBuffer_Release(pb);
                    *stride_elems_out = 1;
                    *is_np_out = 0;
                    return -2;
                }
            }
            stride_elems = s_elems;
        }
    }
    *stride_elems_out = stride_elems;
    *is_np_out = (int64_t)is_nd;
    return (int64_t)length;
}

static inline int
hl_env_no_avx2_disabled(void)
{
    const char *disable = getenv("HOTLOOP_NO_AVX2");
    return (disable && (disable[0] == '1' || disable[0] == 't' || disable[0] == 'T' ||
                        disable[0] == 'y' || disable[0] == 'Y'));
}

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
__attribute__((target("avx2"), noinline))
static int
hl_materialize_slices_u4_avx2(
    PyObject *src,
    Py_ssize_t src_len,
    int exact,
    const Py_UCS4 *base,
    Py_ssize_t cnt,
    const int64_t *bp,
    PyObject **out_items
)
{
    Py_ssize_t w4 = -1;
    Py_ssize_t w2 = -1;
    Py_ssize_t asc_s = 0, asc_e = 0;
    Py_ssize_t no4_s = 0, no4_e = 0;
    const __m256i hi16 = _mm256_set1_epi32((int)0xFFFF0000u);
    const __m256i zero = _mm256_setzero_si256();
    const __m256i perm = _mm256_setr_epi32(0, 4, 1, 5, 2, 6, 3, 7);
    for (Py_ssize_t k = 0; k < cnt; k++, bp += 2) {
        if (k + 1 < cnt && (uint64_t)bp[3] <= (uint64_t)src_len && bp[3] > 0) {
            Py_ssize_t pf_idx = (Py_ssize_t)bp[3] > 8 ? (Py_ssize_t)bp[3] - 8 : 0;
            __builtin_prefetch(base + pf_idx, 0, 1);
        }
        int64_t raw_s = bp[0];
        int64_t raw_e = bp[1];
        PyObject *sub = NULL;
        if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        } else {
            Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
            if (HL_UNLIKELY(len == 0)) {
                sub = g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
            } else if (HL_UNLIKELY(len == src_len && exact)) {
                sub = Py_NewRef(src);
            } else if (HL_UNLIKELY(len == 1)) {
                sub = PyUnicode_FromKindAndData(PyUnicode_4BYTE_KIND, base + raw_s, 1);
            } else if (w4 >= (Py_ssize_t)raw_s && w4 < (Py_ssize_t)raw_e) {
                sub = PyUnicode_New(len, 0x10FFFF);
                if (sub) {
                    memcpy((Py_UCS4 *)(((PyCompactUnicodeObject *)sub) + 1), base + raw_s, (size_t)len * 4);
                }
            } else {
                const Py_UCS4 *p = base + raw_s;
                uint32_t acc = 0;
                Py_ssize_t hit4 = -1;
                Py_ssize_t scan_off = 0;
                Py_ssize_t scan_len = len;
                if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s < asc_e) {
                    if ((Py_ssize_t)raw_e <= asc_e) {
                        scan_len = 0;
                    } else {
                        scan_off = asc_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - asc_e;
                    }
                } else if ((Py_ssize_t)raw_s >= no4_s && (Py_ssize_t)raw_s < no4_e && w2 >= (Py_ssize_t)raw_s && w2 < (Py_ssize_t)raw_e) {
                    acc = 256u;
                    if ((Py_ssize_t)raw_e <= no4_e) {
                        scan_len = 0;
                    } else {
                        scan_off = no4_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - no4_e;
                    }
                }
                if (scan_len > 0) {
                    const Py_UCS4 *sp = p + scan_off;
                    __m256i vacc = zero;
                    Py_ssize_t i = scan_len;
                    for (; i >= 8; i -= 8) {
                        __m256i v = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 8));
                        if (HL_UNLIKELY(!_mm256_testz_si256(v, hi16))) {
                            __m256i eq = _mm256_cmpeq_epi32(_mm256_and_si256(v, hi16), zero);
                            unsigned nz = (unsigned)(~_mm256_movemask_ps(_mm256_castsi256_ps(eq)) & 0xFF);
                            hit4 = (i - 8) + (31 - __builtin_clz(nz));
                            break;
                        }
                        vacc = _mm256_or_si256(vacc, v);
                    }
                    if (hit4 < 0) {
                        __m128i lo = _mm256_castsi256_si128(vacc);
                        __m128i hi = _mm256_extracti128_si256(vacc, 1);
                        __m128i r = _mm_or_si128(lo, hi);
                        r = _mm_or_si128(r, _mm_srli_si128(r, 8));
                        r = _mm_or_si128(r, _mm_srli_si128(r, 4));
                        acc |= (uint32_t)_mm_cvtsi128_si32(r);
                        for (Py_ssize_t j = i - 1; j >= 0; j--) {
                            uint32_t c = sp[j];
                            acc |= c;
                            if (HL_UNLIKELY(c >= 65536u)) {
                                hit4 = j;
                                break;
                            }
                        }
                    }
                    if (hit4 >= 0) {
                        hit4 += scan_off;
                    }
                }
                if (hit4 >= 0) {
                    w4 = (Py_ssize_t)raw_s + hit4;
                    sub = PyUnicode_New(len, 0x10FFFF);
                    if (sub) {
                        memcpy((Py_UCS4 *)(((PyCompactUnicodeObject *)sub) + 1), p, (size_t)len * 4);
                    }
                } else if (acc < 256u) {
                    int is_a = acc < 128u;
                    if (is_a) {
                        if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s <= asc_e) {
                            if ((Py_ssize_t)raw_e > asc_e) {
                                asc_e = (Py_ssize_t)raw_e;
                            }
                        } else {
                            asc_s = (Py_ssize_t)raw_s;
                            asc_e = (Py_ssize_t)raw_e;
                        }
                    }
                    sub = PyUnicode_New(len, is_a ? 127 : 255);
                    if (sub) {
                        Py_UCS1 *dst = is_a
                            ? (Py_UCS1 *)(((PyASCIIObject *)sub) + 1)
                            : (Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1);
                        Py_ssize_t ni = 0;
                        for (; ni + 32 <= len; ni += 32) {
                            __m256i v0 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni));
                            __m256i v1 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni + 8));
                            __m256i v2 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni + 16));
                            __m256i v3 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni + 24));
                            __m256i p0 = _mm256_packus_epi32(v0, v1);
                            __m256i p1 = _mm256_packus_epi32(v2, v3);
                            __m256i b = _mm256_packus_epi16(p0, p1);
                            __m256i res = _mm256_permutevar8x32_epi32(b, perm);
                            _mm256_storeu_si256((__m256i *)(void *)(dst + ni), res);
                        }
                        for (; ni < len; ni++) {
                            dst[ni] = (Py_UCS1)p[ni];
                        }
                    }
                } else {
                    if ((Py_ssize_t)raw_s >= no4_s && (Py_ssize_t)raw_s <= no4_e) {
                        if ((Py_ssize_t)raw_e > no4_e) {
                            no4_e = (Py_ssize_t)raw_e;
                        }
                    } else {
                        no4_s = (Py_ssize_t)raw_s;
                        no4_e = (Py_ssize_t)raw_e;
                    }
                    if (!(w2 >= (Py_ssize_t)raw_s && w2 < (Py_ssize_t)raw_e)) {
                        for (Py_ssize_t wi = len - 1; wi >= 0; wi--) {
                            if (p[wi] >= 256u) {
                                w2 = (Py_ssize_t)raw_s + wi;
                                break;
                            }
                        }
                    }
                    sub = PyUnicode_New(len, 65535);
                    if (sub) {
                        Py_UCS2 *dst = (Py_UCS2 *)(((PyCompactUnicodeObject *)sub) + 1);
                        Py_ssize_t ni = 0;
                        for (; ni + 16 <= len; ni += 16) {
                            __m256i v0 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni));
                            __m256i v1 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni + 8));
                            __m256i pk = _mm256_packus_epi32(v0, v1);
                            __m256i res = _mm256_permute4x64_epi64(pk, 0xD8);
                            _mm256_storeu_si256((__m256i *)(void *)(dst + ni), res);
                        }
                        for (; ni < len; ni++) {
                            dst[ni] = (Py_UCS2)p[ni];
                        }
                    }
                }
            }
        }
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}

__attribute__((target("avx2"), noinline))
static int
hl_materialize_slices_u2_avx2(
    PyObject *src,
    Py_ssize_t src_len,
    int exact,
    const Py_UCS2 *base,
    Py_ssize_t cnt,
    const int64_t *bp,
    PyObject **out_items
)
{
    Py_ssize_t w2 = -1;
    Py_ssize_t asc_s = 0, asc_e = 0;
    const __m256i hi8 = _mm256_set1_epi16((short)0xFF00);
    const __m256i zero = _mm256_setzero_si256();
    for (Py_ssize_t k = 0; k < cnt; k++, bp += 2) {
        if (k + 1 < cnt && (uint64_t)bp[3] <= (uint64_t)src_len && bp[3] > 0) {
            Py_ssize_t pf_idx = (Py_ssize_t)bp[3] > 16 ? (Py_ssize_t)bp[3] - 16 : 0;
            __builtin_prefetch(base + pf_idx, 0, 1);
        }
        int64_t raw_s = bp[0];
        int64_t raw_e = bp[1];
        PyObject *sub = NULL;
        if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        } else {
            Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
            if (HL_UNLIKELY(len == 0)) {
                sub = g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
            } else if (HL_UNLIKELY(len == src_len && exact)) {
                sub = Py_NewRef(src);
            } else if (HL_UNLIKELY(len == 1)) {
                sub = PyUnicode_FromKindAndData(PyUnicode_2BYTE_KIND, base + raw_s, 1);
            } else if (w2 >= (Py_ssize_t)raw_s && w2 < (Py_ssize_t)raw_e) {
                sub = PyUnicode_New(len, 65535);
                if (sub) {
                    memcpy((Py_UCS2 *)(((PyCompactUnicodeObject *)sub) + 1), base + raw_s, (size_t)len * 2);
                }
            } else {
                const Py_UCS2 *p = base + raw_s;
                uint32_t acc = 0;
                Py_ssize_t hit2 = -1;
                Py_ssize_t scan_off = 0;
                Py_ssize_t scan_len = len;
                if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s < asc_e) {
                    if ((Py_ssize_t)raw_e <= asc_e) {
                        scan_len = 0;
                    } else {
                        scan_off = asc_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - asc_e;
                    }
                }
                if (scan_len > 0) {
                    const Py_UCS2 *sp = p + scan_off;
                    __m256i vacc = _mm256_setzero_si256();
                    Py_ssize_t i = scan_len;
                    for (; i >= 64; i -= 64) {
                        __m256i v0 = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 16));
                        __m256i v1 = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 32));
                        __m256i v2 = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 48));
                        __m256i v3 = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 64));
                        __m256i comb = _mm256_or_si256(_mm256_or_si256(v0, v1), _mm256_or_si256(v2, v3));
                        if (HL_UNLIKELY(!_mm256_testz_si256(comb, hi8))) {
                            uint32_t nz0 = ~(uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi16(_mm256_and_si256(v0, hi8), zero));
                            if (nz0) { hit2 = (i - 16) + ((31 - __builtin_clz(nz0)) >> 1); break; }
                            uint32_t nz1 = ~(uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi16(_mm256_and_si256(v1, hi8), zero));
                            if (nz1) { hit2 = (i - 32) + ((31 - __builtin_clz(nz1)) >> 1); break; }
                            uint32_t nz2 = ~(uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi16(_mm256_and_si256(v2, hi8), zero));
                            if (nz2) { hit2 = (i - 48) + ((31 - __builtin_clz(nz2)) >> 1); break; }
                            uint32_t nz3 = ~(uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi16(_mm256_and_si256(v3, hi8), zero));
                            hit2 = (i - 64) + ((31 - __builtin_clz(nz3)) >> 1);
                            break;
                        }
                        vacc = _mm256_or_si256(vacc, comb);
                    }
                    if (hit2 < 0) {
                        for (; i >= 16; i -= 16) {
                            __m256i v = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 16));
                            if (HL_UNLIKELY(!_mm256_testz_si256(v, hi8))) {
                                uint32_t nz = ~(uint32_t)_mm256_movemask_epi8(_mm256_cmpeq_epi16(_mm256_and_si256(v, hi8), zero));
                                hit2 = (i - 16) + ((31 - __builtin_clz(nz)) >> 1);
                                break;
                            }
                            vacc = _mm256_or_si256(vacc, v);
                        }
                    }
                    if (hit2 < 0) {
                        __m128i lo = _mm256_castsi256_si128(vacc);
                        __m128i hi = _mm256_extracti128_si256(vacc, 1);
                        __m128i r = _mm_or_si128(lo, hi);
                        r = _mm_or_si128(r, _mm_srli_si128(r, 8));
                        r = _mm_or_si128(r, _mm_srli_si128(r, 4));
                        r = _mm_or_si128(r, _mm_srli_epi32(r, 16));
                        acc = (uint32_t)(uint16_t)_mm_cvtsi128_si32(r);
                        for (Py_ssize_t j = i - 1; j >= 0; j--) {
                            uint32_t c = sp[j];
                            acc |= c;
                            if (HL_UNLIKELY(c >= 256u)) {
                                hit2 = j;
                                break;
                            }
                        }
                    }
                    if (hit2 >= 0) {
                        hit2 += scan_off;
                    }
                }
                if (hit2 >= 0) {
                    w2 = (Py_ssize_t)raw_s + hit2;
                    sub = PyUnicode_New(len, 65535);
                    if (sub) {
                        memcpy((Py_UCS2 *)(((PyCompactUnicodeObject *)sub) + 1), p, (size_t)len * 2);
                    }
                } else {
                    int is_a = acc < 128u;
                    if (is_a) {
                        if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s <= asc_e) {
                            if ((Py_ssize_t)raw_e > asc_e) {
                                asc_e = (Py_ssize_t)raw_e;
                            }
                        } else {
                            asc_s = (Py_ssize_t)raw_s;
                            asc_e = (Py_ssize_t)raw_e;
                        }
                    }
                    sub = PyUnicode_New(len, is_a ? 127 : 255);
                    if (sub) {
                        Py_UCS1 *dst = is_a
                            ? (Py_UCS1 *)(((PyASCIIObject *)sub) + 1)
                            : (Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1);
                        Py_ssize_t ni = 0;
                        for (; ni + 32 <= len; ni += 32) {
                            __m256i v0 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni));
                            __m256i v1 = _mm256_loadu_si256((const __m256i *)(const void *)(p + ni + 16));
                            __m256i b = _mm256_packus_epi16(v0, v1);
                            __m256i res = _mm256_permute4x64_epi64(b, 0xD8);
                            _mm256_storeu_si256((__m256i *)(void *)(dst + ni), res);
                        }
                        for (; ni < len; ni++) {
                            dst[ni] = (Py_UCS1)p[ni];
                        }
                    }
                }
            }
        }
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}

__attribute__((target("avx2"), noinline))
static int
hl_materialize_slices_u1_avx2(
    PyObject *src,
    Py_ssize_t src_len,
    int exact,
    const Py_UCS1 *base,
    Py_ssize_t cnt,
    const int64_t *bp,
    PyObject **out_items
)
{
    Py_ssize_t w1 = -1;
    Py_ssize_t asc_s = 0, asc_e = 0;
    for (Py_ssize_t k = 0; k < cnt; k++, bp += 2) {
        if (k + 1 < cnt && (uint64_t)bp[3] <= (uint64_t)src_len && bp[3] > 0) {
            Py_ssize_t pf_idx = (Py_ssize_t)bp[3] > 32 ? (Py_ssize_t)bp[3] - 32 : 0;
            __builtin_prefetch(base + pf_idx, 0, 1);
        }
        int64_t raw_s = bp[0];
        int64_t raw_e = bp[1];
        PyObject *sub = NULL;
        if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        } else {
            Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
            if (HL_UNLIKELY(len == 0)) {
                sub = g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
            } else if (HL_UNLIKELY(len == src_len && exact)) {
                sub = Py_NewRef(src);
            } else if (HL_UNLIKELY(len == 1)) {
                sub = PyUnicode_FromKindAndData(PyUnicode_1BYTE_KIND, base + raw_s, 1);
            } else if (w1 >= (Py_ssize_t)raw_s && w1 < (Py_ssize_t)raw_e) {
                sub = PyUnicode_New(len, 255);
                if (sub) {
                    memcpy((Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1), base + raw_s, (size_t)len);
                }
            } else {
                const Py_UCS1 *p = base + raw_s;
                Py_ssize_t hit1 = -1;
                Py_ssize_t scan_off = 0;
                Py_ssize_t scan_len = len;
                if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s < asc_e) {
                    if ((Py_ssize_t)raw_e <= asc_e) {
                        scan_len = 0;
                    } else {
                        scan_off = asc_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - asc_e;
                    }
                }
                if (scan_len > 0) {
                    const Py_UCS1 *sp = p + scan_off;
                    Py_ssize_t i = scan_len;
                    for (; i >= 32; i -= 32) {
                        __m256i v = _mm256_loadu_si256((const __m256i *)(const void *)(sp + i - 32));
                        int m = _mm256_movemask_epi8(v);
                        if (HL_UNLIKELY(m != 0)) {
                            hit1 = (i - 32) + (31 - __builtin_clz((unsigned)m));
                            break;
                        }
                    }
                    if (hit1 < 0) {
                        for (Py_ssize_t j = i - 1; j >= 0; j--) {
                            if (sp[j] & 0x80u) {
                                hit1 = j;
                                break;
                            }
                        }
                    }
                    if (hit1 >= 0) {
                        hit1 += scan_off;
                    }
                }
                if (hit1 >= 0) {
                    w1 = (Py_ssize_t)raw_s + hit1;
                    sub = PyUnicode_New(len, 255);
                    if (sub) {
                        memcpy((Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1), p, (size_t)len);
                    }
                } else {
                    if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s <= asc_e) {
                        if ((Py_ssize_t)raw_e > asc_e) {
                            asc_e = (Py_ssize_t)raw_e;
                        }
                    } else {
                        asc_s = (Py_ssize_t)raw_s;
                        asc_e = (Py_ssize_t)raw_e;
                    }
                    sub = PyUnicode_New(len, 127);
                    if (sub) {
                        memcpy((Py_UCS1 *)(((PyASCIIObject *)sub) + 1), p, (size_t)len);
                    }
                }
            }
        }
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}
#endif

static inline PyObject *
hl_fast_unicode_substr_ascii(
    PyObject *src,
    const Py_UCS1 *data,
    Py_ssize_t src_len,
    int exact,
    int64_t raw_s,
    int64_t raw_e
)
{
    if (HL_LIKELY((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len)) {
        Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
        if (HL_LIKELY(len >= 2 && (len != src_len || !exact))) {
            PyObject *sub = PyUnicode_New(len, 127);
            if (!sub) {
                return NULL;
            }
            memcpy((Py_UCS1 *)(((PyASCIIObject *)sub) + 1), data + raw_s, (size_t)len);
            return sub;
        }
        if (len == src_len && exact) {
            return Py_NewRef(src);
        }
        if (len == 1) {
            return PyUnicode_FromKindAndData(PyUnicode_1BYTE_KIND, data + raw_s, 1);
        }
        return g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
    }
    return PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
}

static inline PyObject *
hl_fast_unicode_substr_any(
    PyObject *src,
    int kind,
    const void *data,
    Py_ssize_t src_len,
    int exact,
    int64_t raw_s,
    int64_t raw_e
)
{
    if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
        return PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
    }
    Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
    if (HL_UNLIKELY(len == 0)) {
        return PyUnicode_New(0, 0);
    }
    if (HL_UNLIKELY(len == src_len && exact)) {
        return Py_NewRef(src);
    }
    if (kind == PyUnicode_1BYTE_KIND) {
        const Py_UCS1 *p = (const Py_UCS1 *)data + raw_s;
        if (HL_UNLIKELY(len == 1)) {
            return PyUnicode_FromKindAndData(PyUnicode_1BYTE_KIND, p, 1);
        }
        int non_ascii = 0;
        Py_ssize_t i = 0;
        for (; i + 8 <= len; i += 8) {
            uint64_t w;
            memcpy(&w, p + i, 8);
            if (w & 0x8080808080808080ULL) {
                non_ascii = 1;
                break;
            }
        }
        if (!non_ascii) {
            for (; i < len; i++) {
                if (p[i] & 0x80u) {
                    non_ascii = 1;
                    break;
                }
            }
        }
        PyObject *sub = PyUnicode_New(len, non_ascii ? 255 : 127);
        if (!sub) {
            return NULL;
        }
        memcpy(PyUnicode_1BYTE_DATA(sub), p, (size_t)len);
        return sub;
    }
    if (kind == PyUnicode_2BYTE_KIND) {
        const Py_UCS2 *p = (const Py_UCS2 *)data + raw_s;
        if (HL_UNLIKELY(len == 1)) {
            return PyUnicode_FromKindAndData(PyUnicode_2BYTE_KIND, p, 1);
        }
        uint32_t acc = 0;
        Py_ssize_t i = 0;
        for (; i + 4 <= len; i += 4) {
            uint32_t m = (uint32_t)p[i] | (uint32_t)p[i + 1] | (uint32_t)p[i + 2] | (uint32_t)p[i + 3];
            acc |= m;
            if (m >= 256u) {
                PyObject *sub = PyUnicode_New(len, 65535);
                if (!sub) {
                    return NULL;
                }
                memcpy(PyUnicode_2BYTE_DATA(sub), p, (size_t)len * 2);
                return sub;
            }
        }
        for (; i < len; i++) {
            uint32_t c = p[i];
            acc |= c;
            if (c >= 256u) {
                PyObject *sub = PyUnicode_New(len, 65535);
                if (!sub) {
                    return NULL;
                }
                memcpy(PyUnicode_2BYTE_DATA(sub), p, (size_t)len * 2);
                return sub;
            }
        }
        PyObject *sub = PyUnicode_New(len, acc < 128u ? 127 : 255);
        if (!sub) {
            return NULL;
        }
        Py_UCS1 *dst = PyUnicode_1BYTE_DATA(sub);
        for (Py_ssize_t j = 0; j < len; j++) {
            dst[j] = (Py_UCS1)p[j];
        }
        return sub;
    }
    if (kind == PyUnicode_4BYTE_KIND) {
        const Py_UCS4 *p = (const Py_UCS4 *)data + raw_s;
        if (HL_UNLIKELY(len == 1)) {
            return PyUnicode_FromKindAndData(PyUnicode_4BYTE_KIND, p, 1);
        }
        uint32_t acc = 0;
        Py_ssize_t i = 0;
        for (; i + 4 <= len; i += 4) {
            uint32_t m = (uint32_t)p[i] | (uint32_t)p[i + 1] | (uint32_t)p[i + 2] | (uint32_t)p[i + 3];
            acc |= m;
            if (m >= 65536u) {
                PyObject *sub = PyUnicode_New(len, 0x10FFFF);
                if (!sub) {
                    return NULL;
                }
                memcpy(PyUnicode_4BYTE_DATA(sub), p, (size_t)len * 4);
                return sub;
            }
        }
        for (; i < len; i++) {
            uint32_t c = p[i];
            acc |= c;
            if (c >= 65536u) {
                PyObject *sub = PyUnicode_New(len, 0x10FFFF);
                if (!sub) {
                    return NULL;
                }
                memcpy(PyUnicode_4BYTE_DATA(sub), p, (size_t)len * 4);
                return sub;
            }
        }
        if (acc < 256u) {
            PyObject *sub = PyUnicode_New(len, acc < 128u ? 127 : 255);
            if (!sub) {
                return NULL;
            }
            Py_UCS1 *dst = PyUnicode_1BYTE_DATA(sub);
            for (Py_ssize_t i = 0; i < len; i++) {
                dst[i] = (Py_UCS1)p[i];
            }
            return sub;
        }
        PyObject *sub = PyUnicode_New(len, 65535);
        if (!sub) {
            return NULL;
        }
        Py_UCS2 *dst = PyUnicode_2BYTE_DATA(sub);
        for (Py_ssize_t i = 0; i < len; i++) {
            dst[i] = (Py_UCS2)p[i];
        }
        return sub;
    }
    return PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
}

static inline int
hl_materialize_ascii_slice_loop(
    PyObject *src,
    const Py_UCS1 *data,
    Py_ssize_t src_len,
    int exact,
    Py_ssize_t cnt,
    const int64_t *bp,
    PyObject **out_items
)
{
    for (Py_ssize_t k = 0; k < cnt; k++, bp += 2) {
        if (k + 1 < cnt && (uint64_t)bp[2] < (uint64_t)src_len) {
            __builtin_prefetch(data + bp[2], 0, 1);
        }
        PyObject *sub = hl_fast_unicode_substr_ascii(
            src, data, src_len, exact, bp[0], bp[1]
        );
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}

static HL_NOINLINE_COLD int
hl_materialize_slices_u4_scalar(
    PyObject *src, Py_ssize_t src_len, int exact,
    const Py_UCS4 *base, Py_ssize_t cnt, const int64_t *buf,
    PyObject **out_items
) {
    Py_ssize_t w4 = -1;
    Py_ssize_t asc_s = 0, asc_e = 0;
    const int64_t *bp = buf;
    for (Py_ssize_t k = 0; k < (Py_ssize_t)cnt; k++, bp += 2) {
        int64_t raw_s = bp[0];
        int64_t raw_e = bp[1];
        PyObject *sub = NULL;
        if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        } else {
            Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
            if (HL_UNLIKELY(len == 0)) {
                sub = g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
            } else if (HL_UNLIKELY(len == src_len && exact)) {
                sub = Py_NewRef(src);
            } else if (HL_UNLIKELY(len == 1)) {
                sub = PyUnicode_FromKindAndData(PyUnicode_4BYTE_KIND, base + raw_s, 1);
            } else if (w4 >= (Py_ssize_t)raw_s && w4 < (Py_ssize_t)raw_e) {
                sub = PyUnicode_New(len, 0x10FFFF);
                if (sub) {
                    memcpy((Py_UCS4 *)(((PyCompactUnicodeObject *)sub) + 1), base + raw_s, (size_t)len * 4);
                }
            } else {
                const Py_UCS4 *p = base + raw_s;
                uint32_t acc = 0;
                Py_ssize_t hit4 = -1;
                Py_ssize_t scan_off = 0;
                Py_ssize_t scan_len = len;
                if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s < asc_e) {
                    if ((Py_ssize_t)raw_e <= asc_e) {
                        scan_len = 0;
                    } else {
                        scan_off = asc_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - asc_e;
                    }
                }
                if (scan_len > 0) {
                    const Py_UCS4 *sp = p + scan_off;
                    Py_ssize_t i = scan_len;
                    for (; i >= 4; i -= 4) {
                        uint32_t m = (uint32_t)sp[i - 4] | (uint32_t)sp[i - 3] | (uint32_t)sp[i - 2] | (uint32_t)sp[i - 1];
                        acc |= m;
                        if (m >= 65536u) {
                            for (Py_ssize_t j = 3; j >= 0; j--) {
                                if (sp[i - 4 + j] >= 65536u) {
                                    hit4 = i - 4 + j;
                                    break;
                                }
                            }
                            break;
                        }
                    }
                    if (hit4 < 0) {
                        for (Py_ssize_t j = i - 1; j >= 0; j--) {
                            uint32_t c = sp[j];
                            acc |= c;
                            if (c >= 65536u) {
                                hit4 = j;
                                break;
                            }
                        }
                    }
                    if (hit4 >= 0) {
                        hit4 += scan_off;
                    }
                }
                if (hit4 >= 0) {
                    w4 = (Py_ssize_t)raw_s + hit4;
                    sub = PyUnicode_New(len, 0x10FFFF);
                    if (sub) {
                        memcpy((Py_UCS4 *)(((PyCompactUnicodeObject *)sub) + 1), p, (size_t)len * 4);
                    }
                } else if (acc < 256u) {
                    int is_a = acc < 128u;
                    if (is_a) {
                        if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s <= asc_e) {
                            if ((Py_ssize_t)raw_e > asc_e) {
                                asc_e = (Py_ssize_t)raw_e;
                            }
                        } else {
                            asc_s = (Py_ssize_t)raw_s;
                            asc_e = (Py_ssize_t)raw_e;
                        }
                    }
                    sub = PyUnicode_New(len, is_a ? 127 : 255);
                    if (sub) {
                        Py_UCS1 *dst = is_a
                            ? (Py_UCS1 *)(((PyASCIIObject *)sub) + 1)
                            : (Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1);
                        for (Py_ssize_t i = 0; i < len; i++) {
                            dst[i] = (Py_UCS1)p[i];
                        }
                    }
                } else {
                    sub = PyUnicode_New(len, 65535);
                    if (sub) {
                        Py_UCS2 *dst = (Py_UCS2 *)(((PyCompactUnicodeObject *)sub) + 1);
                        for (Py_ssize_t i = 0; i < len; i++) {
                            dst[i] = (Py_UCS2)p[i];
                        }
                    }
                }
            }
        }
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}

static HL_NOINLINE_COLD int
hl_materialize_slices_u2_scalar(
    PyObject *src, Py_ssize_t src_len, int exact,
    const Py_UCS2 *base, Py_ssize_t cnt, const int64_t *buf,
    PyObject **out_items
) {
    Py_ssize_t w2 = -1;
    Py_ssize_t asc_s = 0, asc_e = 0;
    const int64_t *bp = buf;
    for (Py_ssize_t k = 0; k < (Py_ssize_t)cnt; k++, bp += 2) {
        int64_t raw_s = bp[0];
        int64_t raw_e = bp[1];
        PyObject *sub = NULL;
        if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        } else {
            Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
            if (HL_UNLIKELY(len == 0)) {
                sub = g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
            } else if (HL_UNLIKELY(len == src_len && exact)) {
                sub = Py_NewRef(src);
            } else if (HL_UNLIKELY(len == 1)) {
                sub = PyUnicode_FromKindAndData(PyUnicode_2BYTE_KIND, base + raw_s, 1);
            } else if (w2 >= (Py_ssize_t)raw_s && w2 < (Py_ssize_t)raw_e) {
                sub = PyUnicode_New(len, 65535);
                if (sub) {
                    memcpy((Py_UCS2 *)(((PyCompactUnicodeObject *)sub) + 1), base + raw_s, (size_t)len * 2);
                }
            } else {
                const Py_UCS2 *p = base + raw_s;
                uint32_t acc = 0;
                Py_ssize_t hit2 = -1;
                Py_ssize_t scan_off = 0;
                Py_ssize_t scan_len = len;
                if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s < asc_e) {
                    if ((Py_ssize_t)raw_e <= asc_e) {
                        scan_len = 0;
                    } else {
                        scan_off = asc_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - asc_e;
                    }
                }
                if (scan_len > 0) {
                    const Py_UCS2 *sp = p + scan_off;
                    Py_ssize_t i = scan_len;
                    for (; i >= 4; i -= 4) {
                        uint32_t m = (uint32_t)sp[i - 4] | (uint32_t)sp[i - 3] | (uint32_t)sp[i - 2] | (uint32_t)sp[i - 1];
                        acc |= m;
                        if (m >= 256u) {
                            for (Py_ssize_t j = 3; j >= 0; j--) {
                                if (sp[i - 4 + j] >= 256u) {
                                    hit2 = i - 4 + j;
                                    break;
                                }
                            }
                            break;
                        }
                    }
                    if (hit2 < 0) {
                        for (Py_ssize_t j = i - 1; j >= 0; j--) {
                            uint32_t c = sp[j];
                            acc |= c;
                            if (c >= 256u) {
                                hit2 = j;
                                break;
                            }
                        }
                    }
                    if (hit2 >= 0) {
                        hit2 += scan_off;
                    }
                }
                if (hit2 >= 0) {
                    w2 = (Py_ssize_t)raw_s + hit2;
                    sub = PyUnicode_New(len, 65535);
                    if (sub) {
                        memcpy((Py_UCS2 *)(((PyCompactUnicodeObject *)sub) + 1), p, (size_t)len * 2);
                    }
                } else {
                    int is_a = acc < 128u;
                    if (is_a) {
                        if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s <= asc_e) {
                            if ((Py_ssize_t)raw_e > asc_e) {
                                asc_e = (Py_ssize_t)raw_e;
                            }
                        } else {
                            asc_s = (Py_ssize_t)raw_s;
                            asc_e = (Py_ssize_t)raw_e;
                        }
                    }
                    sub = PyUnicode_New(len, is_a ? 127 : 255);
                    if (sub) {
                        Py_UCS1 *dst = is_a
                            ? (Py_UCS1 *)(((PyASCIIObject *)sub) + 1)
                            : (Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1);
                        for (Py_ssize_t j = 0; j < len; j++) {
                            dst[j] = (Py_UCS1)p[j];
                        }
                    }
                }
            }
        }
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}

static HL_NOINLINE_COLD int
hl_materialize_slices_u1_scalar(
    PyObject *src, Py_ssize_t src_len, int exact,
    const Py_UCS1 *base, Py_ssize_t cnt, const int64_t *buf,
    PyObject **out_items
) {
    Py_ssize_t w1 = -1;
    Py_ssize_t asc_s = 0, asc_e = 0;
    const int64_t *bp = buf;
    for (Py_ssize_t k = 0; k < (Py_ssize_t)cnt; k++, bp += 2) {
        int64_t raw_s = bp[0];
        int64_t raw_e = bp[1];
        PyObject *sub = NULL;
        if (HL_UNLIKELY(!((uint64_t)raw_s <= (uint64_t)raw_e && (uint64_t)raw_e <= (uint64_t)src_len))) {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        } else {
            Py_ssize_t len = (Py_ssize_t)(raw_e - raw_s);
            if (HL_UNLIKELY(len == 0)) {
                sub = g_str_empty ? Py_NewRef(g_str_empty) : PyUnicode_New(0, 0);
            } else if (HL_UNLIKELY(len == src_len && exact)) {
                sub = Py_NewRef(src);
            } else if (HL_UNLIKELY(len == 1)) {
                sub = PyUnicode_FromKindAndData(PyUnicode_1BYTE_KIND, base + raw_s, 1);
            } else if (w1 >= (Py_ssize_t)raw_s && w1 < (Py_ssize_t)raw_e) {
                sub = PyUnicode_New(len, 255);
                if (sub) {
                    memcpy((Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1), base + raw_s, (size_t)len);
                }
            } else {
                const Py_UCS1 *p = base + raw_s;
                Py_ssize_t hit1 = -1;
                Py_ssize_t scan_off = 0;
                Py_ssize_t scan_len = len;
                if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s < asc_e) {
                    if ((Py_ssize_t)raw_e <= asc_e) {
                        scan_len = 0;
                    } else {
                        scan_off = asc_e - (Py_ssize_t)raw_s;
                        scan_len = (Py_ssize_t)raw_e - asc_e;
                    }
                }
                if (scan_len > 0) {
                    const Py_UCS1 *sp = p + scan_off;
                    Py_ssize_t i = scan_len;
                    for (; i >= 8; i -= 8) {
                        uint64_t w;
                        memcpy(&w, sp + i - 8, 8);
                        if (w & 0x8080808080808080ULL) {
                            for (Py_ssize_t j = 7; j >= 0; j--) {
                                if (sp[i - 8 + j] & 0x80u) {
                                    hit1 = i - 8 + j;
                                    break;
                                }
                            }
                            break;
                        }
                    }
                    if (hit1 < 0) {
                        for (Py_ssize_t j = i - 1; j >= 0; j--) {
                            if (sp[j] & 0x80u) {
                                hit1 = j;
                                break;
                            }
                        }
                    }
                    if (hit1 >= 0) {
                        hit1 += scan_off;
                    }
                }
                if (hit1 >= 0) {
                    w1 = (Py_ssize_t)raw_s + hit1;
                    sub = PyUnicode_New(len, 255);
                    if (sub) {
                        memcpy((Py_UCS1 *)(((PyCompactUnicodeObject *)sub) + 1), p, (size_t)len);
                    }
                } else {
                    if ((Py_ssize_t)raw_s >= asc_s && (Py_ssize_t)raw_s <= asc_e) {
                        if ((Py_ssize_t)raw_e > asc_e) {
                            asc_e = (Py_ssize_t)raw_e;
                        }
                    } else {
                        asc_s = (Py_ssize_t)raw_s;
                        asc_e = (Py_ssize_t)raw_e;
                    }
                    sub = PyUnicode_New(len, 127);
                    if (sub) {
                        memcpy((Py_UCS1 *)(((PyASCIIObject *)sub) + 1), p, (size_t)len);
                    }
                }
            }
        }
        if (HL_UNLIKELY(!sub)) {
            return -1;
        }
        out_items[k] = sub;
    }
    return 0;
}

static PyObject *
hl_materialize_slice_list_1(PyObject *src, int64_t cnt, const int64_t *buf)
{
    if (cnt < 0 || !src || (cnt > 0 && !buf)) {
        return NULL;
    }
    PyObject *out = PyList_New((Py_ssize_t)cnt);
    if (!out) {
        PyErr_Clear();
        return NULL;
    }
    PyObject **out_items = ((PyListObject *)out)->ob_item;
    if (HL_LIKELY(PyUnicode_Check(src))) {
        Py_ssize_t src_len = PyUnicode_GET_LENGTH(src);
        int exact = PyUnicode_CheckExact(src);
        if (PyUnicode_IS_COMPACT_ASCII(src)) {
            const Py_UCS1 *data = PyUnicode_1BYTE_DATA(src);
            if (HL_UNLIKELY(hl_materialize_ascii_slice_loop(src, data, src_len, exact, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                Py_DECREF(out);
                PyErr_Clear();
                return NULL;
            }
            return out;
        }
        int kind = PyUnicode_KIND(src);
        const void *data = PyUnicode_DATA(src);
        if (HL_LIKELY(data != NULL && kind == PyUnicode_1BYTE_KIND && PyUnicode_IS_ASCII(src))) {
            const Py_UCS1 *cdata = (const Py_UCS1 *)data;
            if (HL_UNLIKELY(hl_materialize_ascii_slice_loop(src, cdata, src_len, exact, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                Py_DECREF(out);
                PyErr_Clear();
                return NULL;
            }
            return out;
        }
        if (HL_LIKELY(data != NULL)) {
            int use_avx2 = 0;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
            use_avx2 = g_hl_avx2_hw && !hl_env_no_avx2_disabled();
#endif
            if (kind == PyUnicode_4BYTE_KIND) {
                const Py_UCS4 *base = (const Py_UCS4 *)data;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
                if (use_avx2) {
                    if (HL_UNLIKELY(hl_materialize_slices_u4_avx2(src, src_len, exact, base, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                        Py_DECREF(out);
                        PyErr_Clear();
                        return NULL;
                    }
                    return out;
                }
#endif
                if (HL_UNLIKELY(hl_materialize_slices_u4_scalar(src, src_len, exact, base, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                    Py_DECREF(out);
                    PyErr_Clear();
                    return NULL;
                }
                return out;
            }
            if (kind == PyUnicode_2BYTE_KIND) {
                const Py_UCS2 *base = (const Py_UCS2 *)data;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
                if (use_avx2) {
                    if (HL_UNLIKELY(hl_materialize_slices_u2_avx2(src, src_len, exact, base, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                        Py_DECREF(out);
                        PyErr_Clear();
                        return NULL;
                    }
                    return out;
                }
#endif
                if (HL_UNLIKELY(hl_materialize_slices_u2_scalar(src, src_len, exact, base, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                    Py_DECREF(out);
                    PyErr_Clear();
                    return NULL;
                }
                return out;
            }
            if (kind == PyUnicode_1BYTE_KIND) {
                const Py_UCS1 *base = (const Py_UCS1 *)data;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
                if (use_avx2) {
                    if (HL_UNLIKELY(hl_materialize_slices_u1_avx2(src, src_len, exact, base, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                        Py_DECREF(out);
                        PyErr_Clear();
                        return NULL;
                    }
                    return out;
                }
#endif
                if (HL_UNLIKELY(hl_materialize_slices_u1_scalar(src, src_len, exact, base, (Py_ssize_t)cnt, buf, out_items) != 0)) {
                    Py_DECREF(out);
                    PyErr_Clear();
                    return NULL;
                }
                return out;
            }
            for (Py_ssize_t k = 0; k < (Py_ssize_t)cnt; k++) {
                PyObject *sub = hl_fast_unicode_substr_any(
                    src, kind, data, src_len, exact, buf[k * 2], buf[k * 2 + 1]
                );
                if (!sub) {
                    Py_DECREF(out);
                    PyErr_Clear();
                    return NULL;
                }
                out_items[k] = sub;
            }
            return out;
        }
    }
    for (Py_ssize_t k = 0; k < (Py_ssize_t)cnt; k++) {
        PyObject *sub = PyUnicode_Substring(src, (Py_ssize_t)buf[k * 2], (Py_ssize_t)buf[k * 2 + 1]);
        if (!sub) {
            Py_DECREF(out);
            PyErr_Clear();
            return NULL;
        }
        out_items[k] = sub;
    }
    return out;
}

static PyObject *
hl_materialize_slice_list_n(PyObject *const *srcs, int64_t cnt, const int64_t *buf)
{
    if (cnt < 0 || (cnt > 0 && (!srcs || !buf))) {
        return NULL;
    }
    PyObject *out = PyList_New((Py_ssize_t)cnt);
    if (!out) {
        PyErr_Clear();
        return NULL;
    }
    for (Py_ssize_t k = 0; k < (Py_ssize_t)cnt; k++) {
        PyObject *src = srcs[buf[k * 3]];
        int64_t raw_s = buf[k * 3 + 1];
        int64_t raw_e = buf[k * 3 + 2];
        PyObject *sub;
        if (PyUnicode_Check(src)) {
            if (PyUnicode_IS_COMPACT_ASCII(src)) {
                sub = hl_fast_unicode_substr_ascii(
                    src,
                    PyUnicode_1BYTE_DATA(src),
                    PyUnicode_GET_LENGTH(src),
                    PyUnicode_CheckExact(src),
                    raw_s,
                    raw_e
                );
            } else {
                sub = hl_fast_unicode_substr_any(
                    src,
                    PyUnicode_KIND(src),
                    PyUnicode_DATA(src),
                    PyUnicode_GET_LENGTH(src),
                    PyUnicode_CheckExact(src),
                    raw_s,
                    raw_e
                );
            }
        } else {
            sub = PyUnicode_Substring(src, (Py_ssize_t)raw_s, (Py_ssize_t)raw_e);
        }
        if (!sub) {
            Py_DECREF(out);
            PyErr_Clear();
            return NULL;
        }
        PyList_SET_ITEM(out, k, sub);
    }
    return out;
}

static PyObject *
hl_box_numpy_scalar(int64_t kind, int64_t raw_bits)
{
    PyObject *mods = PyImport_GetModuleDict();
    PyObject *np_mod = mods ? PyDict_GetItemWithError(mods, g_str_numpy) : NULL;
    if (!np_mod) {
        if (PyErr_Occurred()) {
            PyErr_Clear();
        }
        return NULL;
    }
    if (HL_UNLIKELY(np_mod != g_np_mod_cached || !g_np_f64_cls || !g_np_i64_cls || !g_np_bool_cls)) {
        PyObject *f64 = PyObject_GetAttrString(np_mod, "float64");
        PyObject *i64 = PyObject_GetAttrString(np_mod, "int64");
        PyObject *bl = PyObject_GetAttrString(np_mod, "bool_");
        if (!f64 || !i64 || !bl) {
            Py_XDECREF(f64);
            Py_XDECREF(i64);
            Py_XDECREF(bl);
            if (PyErr_Occurred()) {
                PyErr_Clear();
            }
            return NULL;
        }
        Py_XSETREF(g_np_mod_cached, Py_NewRef(np_mod));
        Py_XSETREF(g_np_f64_cls, f64);
        Py_XSETREF(g_np_i64_cls, i64);
        Py_XSETREF(g_np_bool_cls, bl);
    }
    if (kind == 0) {
        double dv;
        memcpy(&dv, &raw_bits, sizeof(double));
        PyObject *py_val = PyFloat_FromDouble(dv);
        if (!py_val) {
            return NULL;
        }
        PyObject *res = PyObject_CallOneArg(g_np_f64_cls, py_val);
        Py_DECREF(py_val);
        return res;
    }
    if (kind == 1) {
        PyObject *py_val = PyLong_FromLongLong((long long)raw_bits);
        if (!py_val) {
            return NULL;
        }
        PyObject *res = PyObject_CallOneArg(g_np_i64_cls, py_val);
        Py_DECREF(py_val);
        return res;
    }
    if (kind == 2) {
        return PyObject_CallOneArg(g_np_bool_cls, raw_bits ? Py_True : Py_False);
    }
    return NULL;
}

static PyObject *
hl_call_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    PyObject *kwnames,
    int mode,
    PyObject *detail
)
{
    PyObject *args_tuple = PyTuple_New(nargs);
    if (!args_tuple) {
        return NULL;
    }
    for (Py_ssize_t i = 0; i < nargs; i++) {
        PyTuple_SET_ITEM(args_tuple, i, Py_NewRef(args[i]));
    }
    PyObject *kw_dict = NULL;
    if (kwnames && PyTuple_GET_SIZE(kwnames) > 0) {
        Py_ssize_t nkw = PyTuple_GET_SIZE(kwnames);
        kw_dict = PyDict_New();
        if (!kw_dict) {
            Py_DECREF(args_tuple);
            return NULL;
        }
        for (Py_ssize_t i = 0; i < nkw; i++) {
            PyObject *k = PyTuple_GET_ITEM(kwnames, i);
            PyObject *v = args[nargs + i];
            if (PyDict_SetItem(kw_dict, k, v) < 0) {
                Py_DECREF(kw_dict);
                Py_DECREF(args_tuple);
                return NULL;
            }
        }
    } else {
        kw_dict = Py_NewRef(Py_None);
    }
    PyObject *mode_obj = PyLong_FromLong(mode);
    if (!mode_obj) {
        Py_DECREF(kw_dict);
        Py_DECREF(args_tuple);
        return NULL;
    }
    PyObject *det_obj = detail ? detail : Py_None;
    PyObject *call_args[4] = {args_tuple, kw_dict, mode_obj, det_obj};
    PyObject *res = PyObject_Vectorcall(d->slow_handler, call_args, 4, NULL);
    Py_DECREF(mode_obj);
    Py_DECREF(kw_dict);
    Py_DECREF(args_tuple);
    return res;
}

static inline int
hl_check_root_valid(HotloopDispatcherObject *d)
{
    PyObject *fn = d->fn;
    if (!PyFunction_Check(fn)) {
        return 0;
    }
    return (
        PyFunction_GET_CODE(fn) == d->code &&
        PyFunction_GET_DEFAULTS(fn) == d->defaults &&
        PyFunction_GET_KW_DEFAULTS(fn) == d->kwdefaults &&
        PyFunction_GET_CLOSURE(fn) == d->closure
    );
}

static inline int
hl_check_guards(HotloopDispatcherObject *d)
{
    if (d->guards_tuple) {
        Py_ssize_t ng = PyTuple_GET_SIZE(d->guards_tuple);
        for (Py_ssize_t i = 0; i < ng; i++) {
            PyObject *item = PyTuple_GET_ITEM(d->guards_tuple, i);
            PyObject *ns = PyTuple_GET_ITEM(item, 0);
            PyObject *name = PyTuple_GET_ITEM(item, 1);
            PyObject *bound = PyTuple_GET_ITEM(item, 2);
            PyObject *inner = PyTuple_GET_ITEM(item, 3);
            PyObject *bcode = PyTuple_GET_ITEM(item, 4);
            PyObject *code = PyTuple_GET_ITEM(item, 5);
            PyObject *defs = PyTuple_GET_ITEM(item, 6);
            PyObject *kwdefs = PyTuple_GET_ITEM(item, 7);

            if (!PyDict_CheckExact(ns)) {
                return 0;
            }
            PyObject *cur_bound = PyDict_GetItemWithError(ns, name);
            if (cur_bound != bound) {
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                }
                return 0;
            }
            if (!PyFunction_Check(bound)) {
                return 0;
            }
#if PY_VERSION_HEX >= 0x030c0000 && PY_VERSION_HEX < 0x030d0000
            PyObject *bdict = ((PyFunctionObject *)bound)->func_dict;
            if (bdict != NULL) {
                if (!PyDict_CheckExact(bdict)) {
                    return 0;
                }
                PyObject *orig = PyDict_GetItemWithError(bdict, g_str_original);
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                    return 0;
                }
                if ((orig ? orig : bound) != inner) {
                    return 0;
                }
            } else if (bound != inner) {
                return 0;
            }
#else
            PyObject *bdict = PyObject_GetAttr(bound, g_str_dict);
            if (!bdict) {
                PyErr_Clear();
                return 0;
            }
            if (!PyDict_CheckExact(bdict)) {
                Py_DECREF(bdict);
                return 0;
            }
            PyObject *orig = PyDict_GetItemWithError(bdict, g_str_original);
            int ok_orig = !PyErr_Occurred() && ((orig ? orig : bound) == inner);
            if (PyErr_Occurred()) {
                PyErr_Clear();
            }
            Py_DECREF(bdict);
            if (!ok_orig) {
                return 0;
            }
#endif
            PyObject *cur_defs = PyFunction_GET_DEFAULTS(inner);
            if (!cur_defs) {
                cur_defs = Py_None;
            }
            PyObject *cur_kwdefs = PyFunction_GET_KW_DEFAULTS(inner);
            if (!cur_kwdefs) {
                cur_kwdefs = Py_None;
            }
            if (
                PyFunction_GET_CODE(bound) != bcode ||
                PyFunction_GET_CODE(inner) != code ||
                cur_defs != defs ||
                cur_kwdefs != kwdefs
            ) {
                return 0;
            }
        }
    }

    if (d->bg_tuple) {
        Py_ssize_t nb = PyTuple_GET_SIZE(d->bg_tuple);
        for (Py_ssize_t i = 0; i < nb; i++) {
            PyObject *item = PyTuple_GET_ITEM(d->bg_tuple, i);
            PyObject *ns = PyTuple_GET_ITEM(item, 0);
            PyObject *src = PyTuple_GET_ITEM(item, 1);
            PyObject *nm = PyTuple_GET_ITEM(item, 2);
            PyObject *exp = PyTuple_GET_ITEM(item, 3);
            if (!PyDict_CheckExact(ns) || !PyDict_CheckExact(src)) {
                return 0;
            }
            PyObject *v = PyDict_GetItemWithError(ns, nm);
            if (v == NULL) {
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                    return 0;
                }
                v = PyDict_GetItemWithError(src, nm);
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                    return 0;
                }
            }
            if (v != exp) {
                return 0;
            }
        }
    }

    if (d->mg_tuple) {
        Py_ssize_t nm_cnt = PyTuple_GET_SIZE(d->mg_tuple);
        for (Py_ssize_t i = 0; i < nm_cnt; i++) {
            PyObject *item = PyTuple_GET_ITEM(d->mg_tuple, i);
            PyObject *ns = PyTuple_GET_ITEM(item, 0);
            PyObject *m_mod = PyTuple_GET_ITEM(item, 1);
            PyObject *m_dict = PyTuple_GET_ITEM(item, 2);
            PyObject *nm = PyTuple_GET_ITEM(item, 3);
            PyObject *exp = PyTuple_GET_ITEM(item, 4);
            if (!PyDict_CheckExact(ns) || !PyDict_CheckExact(m_dict)) {
                return 0;
            }
            PyObject *cur_m = PyDict_GetItemWithError(ns, g_str_math);
            if (cur_m != m_mod) {
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                }
                return 0;
            }
            PyObject *cur_v = PyDict_GetItemWithError(m_dict, nm);
            if (cur_v != exp) {
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                }
                return 0;
            }
        }
    }
    return 1;
}


static HL_NOINLINE_COLD PyObject *
hl_handle_unready_slow(HotloopDispatcherObject *d, PyObject *const *args, Py_ssize_t nargs)
{
    if (d->compiled != Py_None && d->compiled != d->provenance_entry) {
        if (!hl_check_root_valid(d)) {
            return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_ownership);
        }
    }
    return hl_call_slow(d, args, nargs, NULL, HL_SLOW_GENERIC, NULL);
}

static HL_NOINLINE_COLD PyObject *
hl_prepare_slow(HotloopDispatcherObject *d, PyObject *const *args, Py_ssize_t nargs)
{
    PyObject *prep_res = PyObject_CallNoArgs(d->prep_helper);
    if (!prep_res) {
        PyErr_Clear();
        return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_provenance);
    }
    Py_DECREF(prep_res);
    if (!d->prepared) {
        return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_provenance);
    }
    return Py_None;
}

static HL_NOINLINE_COLD PyObject *
hl_revalidate_guards_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    int watchers_ok
)
{
    uint64_t snap_epoch = g_guard_epoch;
    if (!hl_check_guards(d)) {
        d->validated_epoch = 0;
        return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_provenance);
    }
    if (watchers_ok && hl_sync_guard_bdicts(d) && snap_epoch == g_guard_epoch) {
        d->validated_epoch = snap_epoch;
    } else {
        d->validated_epoch = 0;
    }
    return NULL;
}

static HL_NOINLINE_COLD PyObject *
hl_check_nonscalar_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    Py_ssize_t i,
    int *is_forced,
    int *needs_slower,
    int *handled
)
{
    *handled = 1;
    PyObject *val = args[i];
    PyTypeObject *vt = Py_TYPE(val);
    PyObject *nd_cls = d->nd_cls;
    PyObject *array_cls = d->array_cls;
    int is_aux = (i < 64) && (((d->aux_coll_mask >> i) & 1ULL) != 0);
    if (vt == &PyDict_Type && i < 64 && (((d->ro_dict_mask >> i) & 1ULL) != 0)) {
        return NULL;
    }
    if (vt == &PySet_Type && i < 64 && (((d->ro_set_mask >> i) & 1ULL) != 0)) {
        return NULL;
    }
    if (vt == &PyList_Type) {
        Py_ssize_t req_list = is_aux ? 1 : d->min_list_len;
        if (!(*needs_slower) && PyList_GET_SIZE(val) < req_list) {
            if (*is_forced < 0) {
                *is_forced = hl_compute_is_forced(d);
            }
            if (!(*is_forced)) {
                *needs_slower = 1;
            }
        }
        return NULL;
    }
    if (nd_cls == NULL) {
        PyObject *mods = PyImport_GetModuleDict();
        PyObject *np_mod = mods ? PyDict_GetItemWithError(mods, g_str_numpy) : NULL;
        if (PyErr_Occurred()) {
            PyErr_Clear();
            np_mod = NULL;
        }
        if (np_mod != NULL) {
            PyObject *nd = PyObject_GetAttr(np_mod, g_str_ndarray);
            if (nd != NULL && nd != Py_None) {
                Py_XSETREF(d->nd_cls, nd);
                nd_cls = nd;
                d->type_ptrs[7] = (int64_t)(uintptr_t)nd;
                d->has_ndarray_type = 1;
            } else {
                if (PyErr_Occurred()) {
                    PyErr_Clear();
                }
                Py_XDECREF(nd);
            }
        }
    }
    if ((PyObject *)vt == nd_cls || (PyObject *)vt == array_cls || vt == &PyMemoryView_Type) {
        Py_ssize_t buf_len = PyObject_Length(val);
        if (buf_len < 0) {
            PyErr_Clear();
            *handled = 0;
            return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_buf);
        }
        Py_ssize_t req_buf = is_aux ? 1 : d->min_buf_len;
        if (buf_len < req_buf) {
            if (*is_forced < 0) {
                *is_forced = hl_compute_is_forced(d);
            }
            if (!(*is_forced)) {
                PyObject *vargs[2] = {val, nd_cls ? nd_cls : Py_None};
                PyObject *vres = PyObject_Vectorcall(d->buf_validator, vargs, 2, NULL);
                if (!vres) {
                    *handled = 0;
                    return NULL;
                }
                int valid = PyObject_IsTrue(vres);
                Py_DECREF(vres);
                if (valid <= 0) {
                    if (valid < 0) {
                        PyErr_Clear();
                    }
                    *handled = 0;
                    return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_buf);
                }
                *needs_slower = 1;
            }
        }
        return NULL;
    }
    *handled = 0;
    return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_obj);
}

static HL_NOINLINE_COLD PyObject *
hl_check_stale_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    int64_t now_ns,
    int *out_abort
)
{
    *out_abort = 0;
    if (d->check_interval_ns > 0 && now_ns == 0) {
        now_ns = hl_monotonic_ns(d->check_interval_ns >= 10000000LL);
    }
    if (HL_UNLIKELY(d->check_interval_ns == 0 || (now_ns - d->last_check_ns) >= d->check_interval_ns)) {
        d->last_check_ns = now_ns;
        PyObject *stale_res = PyObject_CallNoArgs(d->stale_checker);
        if (!stale_res) {
            *out_abort = 1;
            return NULL;
        }
        int is_stale = PyObject_IsTrue(stale_res);
        Py_DECREF(stale_res);
        if (is_stale < 0) {
            *out_abort = 1;
            return NULL;
        }
        if (is_stale || d->compiled != d->provenance_entry) {
            *out_abort = 1;
            return hl_call_slow(d, args, nargs, NULL, HL_SLOW_GENERIC, NULL);
        }
    }
    return NULL;
}

static inline PyObject *
hl_dispatch_check_coll(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    int *aborted
)
{
    int is_forced = -1;
    int needs_slower = 0;
    Py_ssize_t max_u = -1;
    int check_ret_list = d->returns_list_str;
    uint64_t aux_m = d->aux_coll_mask;
    Py_ssize_t min_ll = d->min_list_len;
    if (HL_UNLIKELY(check_ret_list && d->min_ret_str_len < 0)) {
        is_forced = hl_compute_is_forced(d);
        if (!is_forced) {
            needs_slower = 1;
        }
        check_ret_list = 0;
    }

    for (Py_ssize_t i = 0; i < nargs; i++) {
        PyTypeObject *vt = Py_TYPE(args[i]);
        if (HL_LIKELY(
            vt == &PyLong_Type ||
            vt == &PyFloat_Type ||
            vt == &PyUnicode_Type ||
            vt == &PyBool_Type
        )) {
            if (HL_UNLIKELY(check_ret_list && vt == &PyUnicode_Type)) {
                Py_ssize_t ulen = PyUnicode_GET_LENGTH(args[i]);
                if (ulen > max_u) {
                    max_u = ulen;
                }
            }
            continue;
        }
        if (HL_LIKELY(vt == &PyList_Type)) {
            Py_ssize_t req_list = min_ll;
            if (HL_UNLIKELY(aux_m != 0 && i < 64 && (((aux_m >> i) & 1ULL) != 0))) {
                req_list = 1;
            }
            if (HL_LIKELY(PyList_GET_SIZE(args[i]) >= req_list)) {
                continue;
            }
        }
        int handled = 0;
        PyObject *slow_ret = hl_check_nonscalar_slow(d, args, nargs, i, &is_forced, &needs_slower, &handled);
        if (!handled) {
            *aborted = 1;
            return slow_ret;
        }
    }

    if (HL_UNLIKELY(check_ret_list && max_u < d->min_ret_str_len)) {
        is_forced = hl_compute_is_forced(d);
        if (!is_forced) {
            needs_slower = 1;
        }
    }

    if (HL_UNLIKELY(needs_slower)) {
        PyObject *live_ed = d->warned_slower ? hl_get_live_env_dict(d) : NULL;
        if (HL_LIKELY(live_ed != NULL)) {
            PyObject *sp = PyDict_GetItemWithError(live_ed, g_bytes_strict_perf_env);
            if (sp == NULL && !PyErr_Occurred()) {
                sp = PyDict_GetItemWithError(live_ed, g_str_strict_perf_env);
            }
            if (HL_LIKELY(sp == NULL && !PyErr_Occurred())) {
                if (HL_UNLIKELY(d->last_backend != g_str_fallback_slower)) {
                    Py_SETREF(d->last_backend, Py_NewRef(g_str_fallback_slower));
                }
                d->call_count_fallback++;
                *aborted = 1;
                return PyObject_Vectorcall(d->fn, args, (size_t)nargs, NULL);
            }
            if (PyErr_Occurred()) {
                PyErr_Clear();
            }
        }
        PyObject *slow_res = hl_call_slow(d, args, nargs, NULL, HL_SLOW_SLOWER, NULL);
        if (slow_res != NULL) {
            d->warned_slower = 1;
        }
        *aborted = 1;
        return slow_res;
    }

    *aborted = 0;
    return NULL;
}

static inline void
hl_refresh_gate_flags(HotloopDispatcherObject *d)
{
    uint8_t flags = (uint8_t)(
        (d->prepared ? 0 : HL_GATE_UNPREPARED) |
        (d->has_guards ? HL_GATE_HAS_GUARDS : 0) |
        ((d->min_buf_len >= 0 || d->min_list_len >= 0 || d->returns_list_str) ? HL_GATE_HAS_COLL : 0) |
        (d->can_bind_sig ? 0 : HL_GATE_NO_BIND)
    );
    if (d->check_interval_ns >= 0 && d->mod_file != NULL && d->mod_file != Py_None) {
        if (d->check_interval_ns >= 10000000LL && d->tsc_interval > 0) {
            flags |= HL_GATE_STALE_TSC;
        } else {
            flags |= HL_GATE_STALE_SLOW;
        }
    }
    d->gate_flags = flags;
}

static HL_NOINLINE_COLD PyObject *
hl_handle_fast_err_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    PyObject *err_msg
)
{
    if (err_msg != NULL) {
        PyObject *slow_res = hl_call_slow(d, args, nargs, NULL, HL_SLOW_NATIVE_EXC, err_msg);
        Py_DECREF(err_msg);
        return slow_res;
    }
    if (!PyErr_Occurred()) {
        PyErr_SetString(PyExc_RuntimeError, "Native execution returned NULL without exception");
    }
    d->call_count_native++;
    return NULL;
}

static HL_NOINLINE_COLD void
hl_set_backend_native_cold(HotloopDispatcherObject *d)
{
    Py_SETREF(d->last_backend, Py_NewRef(g_str_native));
}

static HL_NOINLINE_COLD PyObject *
hl_invalidate_root_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs
)
{
    d->validated_epoch = 0;
    d->root_epoch = 0;
    return hl_call_slow(d, args, nargs, NULL, HL_SLOW_SEMANTICS, g_str_reason_ownership);
}

static HL_NOINLINE_COLD PyObject *
hl_check_stale_tsc_edge_slow(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    uint64_t now_tsc,
    int *out_abort
)
{
    d->last_tsc = now_tsc;
    int64_t now_ns = hl_monotonic_ns(1);
    if (HL_UNLIKELY((now_ns - d->last_check_ns) >= d->check_interval_ns)) {
        return hl_check_stale_slow(d, args, nargs, now_ns, out_abort);
    }
    *out_abort = 0;
    return NULL;
}

static inline PyObject *
hl_check_stale_non_tsc_inline(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    int *out_abort
)
{
    if (HL_LIKELY(d->check_interval_ns >= 10000000LL)) {
        int64_t now_ns = hl_monotonic_ns(1);
        if (HL_UNLIKELY((now_ns - d->last_check_ns) >= d->check_interval_ns)) {
            return hl_check_stale_slow(d, args, nargs, now_ns, out_abort);
        }
        *out_abort = 0;
        return NULL;
    }
    return hl_check_stale_slow(d, args, nargs, 0, out_abort);
}

static HL_NOINLINE int
hl_check_empty_str_scalar_tags_slow(
    const HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs
)
{
    uint64_t tags = d->scalar_tag_mask;
    for (Py_ssize_t i = 0; i < nargs; i++) {
        PyTypeObject *vt = Py_TYPE(args[i]);
        unsigned tag = (unsigned)((tags >> (2 * i)) & 3u);
        if ((tag == 0 && vt != &PyLong_Type) ||
            (tag == 1 && vt != &PyFloat_Type) ||
            (tag == 2 && vt != &PyBool_Type) ||
            (tag == 3 && vt != &PyUnicode_Type)) {
            return 0;
        }
    }
    return 1;
}

static inline PyObject *
hl_dispatch_fast_inline(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs
)
{
    PyObject *err_msg = NULL;
    PyObject *res = d->fast_fn(
        d->pool_items,
        d->ctx_tuple,
        args,
        d->type_ptrs,
        d->buf_mod,
        &err_msg
    );
    if (HL_LIKELY(res != NULL)) {
        if (HL_UNLIKELY(d->last_backend != g_str_native)) {
            hl_set_backend_native_cold(d);
        }
        d->call_count_native++;
        return res;
    }
    return hl_handle_fast_err_slow(d, args, nargs, err_msg);
}

static HL_NOINLINE PyObject *
hl_return_empty_native_cold(HotloopDispatcherObject *d, PyObject *es)
{
    hl_set_backend_native_cold(d);
    d->call_count_native++;
    return Py_NewRef(es);
}

static HL_NOINLINE PyObject *
hl_vectorcall_empty_str_n_tail(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    PyObject *es
)
{
    if (hl_check_empty_str_scalar_tags_slow(d, args, nargs)) {
        if (HL_UNLIKELY(d->last_backend != g_str_native)) {
            hl_set_backend_native_cold(d);
        }
        d->call_count_native++;
        return Py_NewRef(es);
    }
    return hl_dispatch_fast_inline(d, args, nargs);
}

static HL_NOINLINE PyObject *
hl_dispatch_fast_tail(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs
)
{
    return hl_dispatch_fast_inline(d, args, nargs);
}

static inline PyObject *
hl_vectorcall_finish_after_guards(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs
)
{
    if (d->empty_str_arg >= 0) {
        PyObject *es = args[d->empty_str_arg];
        if (HL_LIKELY(Py_TYPE(es) == &PyUnicode_Type) && PyUnicode_GET_LENGTH(es) == 0) {
            if (HL_LIKELY(nargs == 1) || hl_check_empty_str_scalar_tags_slow(d, args, nargs)) {
                if (HL_UNLIKELY(d->last_backend != g_str_native)) {
                    hl_set_backend_native_cold(d);
                }
                d->call_count_native++;
                return Py_NewRef(es);
            }
        }
    }
    return hl_dispatch_fast_inline(d, args, nargs);
}

static HL_NOINLINE_COLD PyObject *
hl_vectorcall_tsc_edge_tail(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    uint64_t now_tsc
)
{
    int aborted = 0;
    PyObject *st_ret = hl_check_stale_tsc_edge_slow(d, args, nargs, now_tsc, &aborted);
    if (aborted) {
        return st_ret;
    }
    return hl_vectorcall_finish_after_guards(d, args, nargs);
}

static HL_NOINLINE_COLD PyObject *
hl_vectorcall_unready_tail(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs,
    PyObject *kwnames
)
{
    uint8_t gflags = d->gate_flags;
    if (kwnames != NULL || nargs != d->param_count || (gflags & HL_GATE_NO_BIND)) {
        return hl_call_slow(d, args, nargs, kwnames, HL_SLOW_GENERIC, NULL);
    }
    if (d->compiled != d->provenance_entry || d->fast_fn == NULL) {
        return hl_handle_unready_slow(d, args, nargs);
    }
    PyObject *prep_ok = hl_prepare_slow(d, args, nargs);
    if (prep_ok != Py_None) {
        return prep_ok;
    }
    return d->vectorcall((PyObject *)d, args, (size_t)nargs, NULL);
}

static inline int
hl_fast_guards_valid(HotloopDispatcherObject *d)
{
    PyInterpreterState *cur = PyInterpreterState_Get();
    if (HL_UNLIKELY(!d->root_watched || !d->watchers_armed || cur != g_watcher_interp)) {
        return 0;
    }
    if (HL_UNLIKELY(d->root_epoch != g_root_epoch || d->validated_epoch != g_guard_epoch)) {
        return 0;
    }
#if PY_VERSION_HEX >= 0x030c0000 && PY_VERSION_HEX < 0x030d0000
    Py_ssize_t ng = d->n_guard_bdicts;
    if (ng > 0) {
        PyObject *const *gf = d->guard_funcs;
        PyObject *const *gb = d->guard_bdicts;
        for (Py_ssize_t i = 0; i < ng; i++) {
            if (HL_UNLIKELY(((PyFunctionObject *)gf[i])->func_dict != gb[i])) {
                return 0;
            }
        }
    }
    return 1;
#else
    return 0;
#endif
}

static HL_NOINLINE PyObject *
hl_vectorcall_full_tail(
    HotloopDispatcherObject *d,
    PyObject *const *args,
    Py_ssize_t nargs
)
{
    uint8_t gflags = d->gate_flags;
    if (gflags & HL_GATE_HAS_GUARDS) {
        int same_interp = (g_watcher_interp == PyInterpreterState_Get());
        if (HL_UNLIKELY(!d->root_watched || !same_interp || d->root_epoch != g_root_epoch)) {
            uint64_t snap_re = g_root_epoch;
            if (HL_UNLIKELY(!hl_check_root_valid(d))) {
                return hl_invalidate_root_slow(d, args, nargs);
            }
            if (d->root_watched && same_interp && snap_re == g_root_epoch) {
                d->root_epoch = snap_re;
            }
        }
        int watchers_ok = d->watchers_armed && same_interp;
        int need_full_guards = !watchers_ok || (d->validated_epoch != g_guard_epoch);
        if (HL_LIKELY(!need_full_guards && d->n_guard_bdicts > 0)) {
#if PY_VERSION_HEX >= 0x030c0000 && PY_VERSION_HEX < 0x030d0000
            Py_ssize_t ng = d->n_guard_bdicts;
            PyObject **gf = d->guard_funcs;
            PyObject **gb = d->guard_bdicts;
            for (Py_ssize_t i = 0; i < ng; i++) {
                if (HL_UNLIKELY(((PyFunctionObject *)gf[i])->func_dict != gb[i])) {
                    need_full_guards = 1;
                    break;
                }
            }
#else
            need_full_guards = 1;
#endif
        }
        if (HL_UNLIKELY(need_full_guards)) {
            PyObject *g_fail = hl_revalidate_guards_slow(d, args, nargs, watchers_ok);
            if (g_fail != NULL) {
                return g_fail;
            }
        }
    } else if (HL_UNLIKELY(!hl_check_root_valid(d))) {
        return hl_invalidate_root_slow(d, args, nargs);
    }

    if (gflags & HL_GATE_HAS_COLL) {
        int coll_abort = 0;
        PyObject *coll_ret = hl_dispatch_check_coll(d, args, nargs, &coll_abort);
        if (HL_UNLIKELY(coll_abort)) {
            return coll_ret;
        }
    }

    if (HL_LIKELY(gflags & HL_GATE_STALE_TSC)) {
        uint64_t now_tsc = hl_read_tsc();
        if (HL_UNLIKELY(d->last_tsc == 0 || (now_tsc - d->last_tsc) >= d->tsc_interval)) {
            int aborted = 0;
            PyObject *st_ret = hl_check_stale_tsc_edge_slow(d, args, nargs, now_tsc, &aborted);
            if (aborted) {
                return st_ret;
            }
        }
    } else if (HL_UNLIKELY(gflags & HL_GATE_STALE_SLOW)) {
        int aborted = 0;
        PyObject *st_ret = hl_check_stale_non_tsc_inline(d, args, nargs, &aborted);
        if (aborted) {
            return st_ret;
        }
    }

    return hl_vectorcall_finish_after_guards(d, args, nargs);
}

static PyObject *
HotloopDispatcher_vectorcall(
    PyObject *self_obj,
    PyObject *const *args,
    size_t nargsf,
    PyObject *kwnames
)
{
    HotloopDispatcherObject *d = (HotloopDispatcherObject *)self_obj;
    Py_ssize_t nargs = PyVectorcall_NARGS(nargsf);
    uint8_t gflags = d->gate_flags;

    if (HL_UNLIKELY(
            kwnames != NULL ||
            nargs != d->param_count ||
            (gflags & (HL_GATE_NO_BIND | HL_GATE_UNPREPARED)) ||
            d->compiled != d->provenance_entry ||
            d->fast_fn == NULL
        )) {
        return hl_vectorcall_unready_tail(d, args, nargs, kwnames);
    }

    if (HL_UNLIKELY(gflags & (HL_GATE_HAS_COLL | HL_GATE_STALE_SLOW))) {
        return hl_vectorcall_full_tail(d, args, nargs);
    }

    if (gflags & HL_GATE_HAS_GUARDS) {
        if (HL_UNLIKELY(!hl_fast_guards_valid(d))) {
            return hl_vectorcall_full_tail(d, args, nargs);
        }
    } else if (HL_UNLIKELY(!hl_check_root_valid(d))) {
        return hl_invalidate_root_slow(d, args, nargs);
    }

    if (HL_LIKELY(gflags & HL_GATE_STALE_TSC)) {
        uint64_t now_tsc = hl_read_tsc();
        if (HL_UNLIKELY(d->last_tsc == 0 || (now_tsc - d->last_tsc) >= d->tsc_interval)) {
            return hl_vectorcall_tsc_edge_tail(d, args, nargs, now_tsc);
        }
    }

    if (d->empty_str_arg >= 0) {
        PyObject *es = args[d->empty_str_arg];
        if (HL_LIKELY(Py_TYPE(es) == &PyUnicode_Type) && PyUnicode_GET_LENGTH(es) == 0) {
            if (HL_LIKELY(nargs == 1)) {
                if (HL_LIKELY(d->last_backend == g_str_native)) {
                    d->call_count_native++;
                    return Py_NewRef(es);
                }
                return hl_return_empty_native_cold(d, es);
            }
            return hl_vectorcall_empty_str_n_tail(d, args, nargs, es);
        }
    }

    return hl_dispatch_fast_tail(d, args, nargs);
}

static PyObject *
HotloopDispatcher_descr_get(PyObject *self, PyObject *obj, PyObject *type)
{
    if (obj == NULL || obj == Py_None) {
        return Py_NewRef(self);
    }
    return PyMethod_New(self, obj);
}

static int
HotloopDispatcher_traverse(HotloopDispatcherObject *self, visitproc visit, void *arg)
{
    Py_VISIT(self->dict);
    Py_VISIT(self->fn);
    Py_VISIT(self->code);
    Py_VISIT(self->defaults);
    Py_VISIT(self->kwdefaults);
    Py_VISIT(self->closure);
    Py_VISIT(self->compiled);
    Py_VISIT(self->provenance_entry);
    Py_VISIT(self->module);
    Py_VISIT(self->fallback_reason);
    Py_VISIT(self->cache_check);
    Py_VISIT(self->last_backend);
    Py_VISIT(self->mod_file);
    Py_VISIT(self->source_hash);
    Py_VISIT(self->source_stamp);
    Py_VISIT(self->wrapped);
    Py_VISIT(self->name);
    Py_VISIT(self->qualname);
    Py_VISIT(self->doc);
    Py_VISIT(self->annotations);
    Py_VISIT(self->mod_name);
    Py_VISIT(self->pool_tuple);
    Py_VISIT(self->ctx_tuple);
    Py_VISIT(self->cap_obj);
    Py_VISIT(self->guards_tuple);
    Py_VISIT(self->bg_tuple);
    Py_VISIT(self->mg_tuple);
    Py_VISIT(self->os_mod);
    Py_VISIT(self->env_obj);
    Py_VISIT(self->env_dict);
    Py_VISIT(self->buf_mod);
    Py_VISIT(self->array_cls);
    Py_VISIT(self->nd_cls);
    Py_VISIT(self->dispatch_mod);
    Py_VISIT(self->slow_handler);
    Py_VISIT(self->stale_checker);
    Py_VISIT(self->buf_validator);
    Py_VISIT(self->prep_helper);
    if (self->guard_bdicts) {
        for (Py_ssize_t i = 0; i < self->n_guard_bdicts; i++) {
            Py_VISIT(self->guard_bdicts[i]);
        }
    }
    if (self->guard_funcs) {
        for (Py_ssize_t i = 0; i < self->n_guard_bdicts; i++) {
            Py_VISIT(self->guard_funcs[i]);
        }
    }
    return 0;
}

static int
HotloopDispatcher_clear(HotloopDispatcherObject *self)
{
    Py_CLEAR(self->dict);
    Py_CLEAR(self->fn);
    Py_CLEAR(self->code);
    Py_CLEAR(self->defaults);
    Py_CLEAR(self->kwdefaults);
    Py_CLEAR(self->closure);
    Py_CLEAR(self->compiled);
    Py_CLEAR(self->provenance_entry);
    Py_CLEAR(self->module);
    Py_CLEAR(self->fallback_reason);
    Py_CLEAR(self->cache_check);
    Py_CLEAR(self->last_backend);
    Py_CLEAR(self->mod_file);
    Py_CLEAR(self->source_hash);
    Py_CLEAR(self->source_stamp);
    Py_CLEAR(self->wrapped);
    Py_CLEAR(self->name);
    Py_CLEAR(self->qualname);
    Py_CLEAR(self->doc);
    Py_CLEAR(self->annotations);
    Py_CLEAR(self->mod_name);
    Py_CLEAR(self->pool_tuple);
    Py_CLEAR(self->ctx_tuple);
    Py_CLEAR(self->cap_obj);
    Py_CLEAR(self->guards_tuple);
    Py_CLEAR(self->bg_tuple);
    Py_CLEAR(self->mg_tuple);
    Py_CLEAR(self->os_mod);
    Py_CLEAR(self->env_obj);
    Py_CLEAR(self->env_dict);
    Py_CLEAR(self->buf_mod);
    Py_CLEAR(self->array_cls);
    Py_CLEAR(self->nd_cls);
    Py_CLEAR(self->dispatch_mod);
    Py_CLEAR(self->slow_handler);
    Py_CLEAR(self->stale_checker);
    Py_CLEAR(self->buf_validator);
    Py_CLEAR(self->prep_helper);
    hl_clear_guard_bdicts(self);
    self->fast_fn = NULL;
    self->pool_items = NULL;
    return 0;
}

static void
HotloopDispatcher_dealloc(HotloopDispatcherObject *self)
{
    PyObject_GC_UnTrack(self);
    if (self->weakreflist != NULL) {
        PyObject_ClearWeakRefs((PyObject *)self);
    }
    HotloopDispatcher_clear(self);
    Py_TYPE(self)->tp_free((PyObject *)self);
}

static int
HotloopDispatcher_init(HotloopDispatcherObject *self, PyObject *args, PyObject *kwds)
{
    PyErr_SetString(PyExc_TypeError, "HotloopDispatcher cannot be instantiated directly");
    return -1;
}

static PyObject *
HotloopDispatcher_set_prepared(PyObject *self_obj, PyObject *const *args, Py_ssize_t nargs)
{
    if (nargs != 7) {
        PyErr_SetString(PyExc_TypeError, "_set_prepared expects 7 arguments");
        return NULL;
    }
    HotloopDispatcherObject *d = (HotloopDispatcherObject *)self_obj;
    PyObject *pool_tuple = args[0];
    PyObject *ctx_tuple = args[1];
    PyObject *guards_tuple = args[2];
    PyObject *bg_tuple = args[3];
    PyObject *mg_tuple = args[4];
    PyObject *nd_cls = args[5];
    PyObject *buf_mod = args[6];

    if (!PyTuple_CheckExact(pool_tuple) || !PyTuple_CheckExact(ctx_tuple)) {
        PyErr_SetString(PyExc_TypeError, "pool and ctx must be tuples");
        return NULL;
    }
    Py_XSETREF(d->pool_tuple, Py_NewRef(pool_tuple));
    Py_XSETREF(d->ctx_tuple, Py_NewRef(ctx_tuple));
    d->pool_items = PyTuple_GET_SIZE(pool_tuple) > 0 ? &PyTuple_GET_ITEM(pool_tuple, 0) : NULL;

    Py_XSETREF(d->guards_tuple, (guards_tuple != Py_None && PyTuple_GET_SIZE(guards_tuple) > 0) ? Py_NewRef(guards_tuple) : NULL);
    Py_XSETREF(d->bg_tuple, (bg_tuple != Py_None && PyTuple_GET_SIZE(bg_tuple) > 0) ? Py_NewRef(bg_tuple) : NULL);
    Py_XSETREF(d->mg_tuple, (mg_tuple != Py_None && PyTuple_GET_SIZE(mg_tuple) > 0) ? Py_NewRef(mg_tuple) : NULL);

    if (nd_cls != Py_None) {
        Py_XSETREF(d->nd_cls, Py_NewRef(nd_cls));
        d->type_ptrs[7] = (int64_t)(uintptr_t)nd_cls;
        d->has_ndarray_type = 1;
    } else {
        Py_CLEAR(d->nd_cls);
        d->type_ptrs[7] = 0;
        d->has_ndarray_type = 0;
    }
    Py_XSETREF(d->buf_mod, Py_NewRef(buf_mod));
    d->prepared = 1;
    d->validated_epoch = 0;
    d->root_epoch = 0;
    d->watchers_armed = 0;
    d->root_watched = 0;
    d->has_guards = (d->guards_tuple || d->bg_tuple || d->mg_tuple) ? 1 : 0;
    hl_refresh_gate_flags(d);
    hl_clear_guard_bdicts(d);
    if (g_dict_wid >= 0 && g_func_wid >= 0 && g_watcher_interp == PyInterpreterState_Get()) {
        uint64_t snap_re = g_root_epoch;
        if (PyFunction_Check(d->fn) && hl_check_root_valid(d)) {
            d->root_watched = 1;
            if (snap_re == g_root_epoch) {
                d->root_epoch = snap_re;
            }
        }
        int ok = hl_sync_guard_bdicts(d);
        if (ok && d->bg_tuple) {
            Py_ssize_t nb = PyTuple_GET_SIZE(d->bg_tuple);
            for (Py_ssize_t i = 0; i < nb; i++) {
                PyObject *item = PyTuple_GET_ITEM(d->bg_tuple, i);
                if (!hl_watch_dict(PyTuple_GET_ITEM(item, 0)) || !hl_watch_dict(PyTuple_GET_ITEM(item, 1))) {
                    ok = 0;
                    break;
                }
            }
        }
        if (ok && d->mg_tuple) {
            Py_ssize_t nm = PyTuple_GET_SIZE(d->mg_tuple);
            for (Py_ssize_t i = 0; i < nm; i++) {
                PyObject *item = PyTuple_GET_ITEM(d->mg_tuple, i);
                if (!hl_watch_dict(PyTuple_GET_ITEM(item, 0)) || !hl_watch_dict(PyTuple_GET_ITEM(item, 2))) {
                    ok = 0;
                    break;
                }
            }
        }
        d->watchers_armed = ok ? 1 : 0;
    }
    Py_RETURN_NONE;
}

static PyObject *
HotloopDispatcher_get_original(PyObject *self_obj, void *closure)
{
    (void)closure;
    HotloopDispatcherObject *d = (HotloopDispatcherObject *)self_obj;
    if (!d->fn) {
        PyErr_SetString(PyExc_AttributeError, "_original");
        return NULL;
    }
    return Py_NewRef(d->fn);
}

static int
HotloopDispatcher_set_original(PyObject *self_obj, PyObject *value, void *closure)
{
    (void)closure;
    if (!value) {
        PyErr_SetString(PyExc_TypeError, "cannot delete _original attribute");
        return -1;
    }
    HotloopDispatcherObject *d = (HotloopDispatcherObject *)self_obj;
    Py_XSETREF(d->fn, Py_NewRef(value));
    d->root_watched = 0;
    d->root_epoch = 0;
    d->validated_epoch = 0;
    return 0;
}

static PyObject *
HotloopDispatcher_get_mod_file(PyObject *self_obj, void *closure)
{
    (void)closure;
    HotloopDispatcherObject *d = (HotloopDispatcherObject *)self_obj;
    if (!d->mod_file) {
        PyErr_SetString(PyExc_AttributeError, "_mod_file");
        return NULL;
    }
    return Py_NewRef(d->mod_file);
}

static int
HotloopDispatcher_set_mod_file(PyObject *self_obj, PyObject *value, void *closure)
{
    (void)closure;
    HotloopDispatcherObject *d = (HotloopDispatcherObject *)self_obj;
    if (!value) {
        Py_CLEAR(d->mod_file);
    } else {
        Py_XSETREF(d->mod_file, Py_NewRef(value));
    }
    hl_refresh_gate_flags(d);
    return 0;
}

static PyGetSetDef HotloopDispatcher_getset[] = {
    {"_original", HotloopDispatcher_get_original, HotloopDispatcher_set_original, NULL, NULL},
    {"_mod_file", HotloopDispatcher_get_mod_file, HotloopDispatcher_set_mod_file, NULL, NULL},
    {NULL, NULL, NULL, NULL, NULL}
};

static PyMemberDef HotloopDispatcher_members[] = {
    {"__dict__", T_OBJECT, offsetof(HotloopDispatcherObject, dict), READONLY, NULL},
    {"_compiled", T_OBJECT_EX, offsetof(HotloopDispatcherObject, compiled), 0, NULL},
    {"_module", T_OBJECT_EX, offsetof(HotloopDispatcherObject, module), 0, NULL},
    {"_fallback_reason", T_OBJECT_EX, offsetof(HotloopDispatcherObject, fallback_reason), 0, NULL},
    {"_is_strict", T_BOOL, offsetof(HotloopDispatcherObject, strict_flag), 0, NULL},
    {"_force_native", T_BOOL, offsetof(HotloopDispatcherObject, force_native), 0, NULL},
    {"_cache_check", T_OBJECT_EX, offsetof(HotloopDispatcherObject, cache_check), 0, NULL},
    {"_last_backend", T_OBJECT_EX, offsetof(HotloopDispatcherObject, last_backend), 0, NULL},
    {"_call_count_native", T_PYSSIZET, offsetof(HotloopDispatcherObject, call_count_native), 0, NULL},
    {"_call_count_fallback", T_PYSSIZET, offsetof(HotloopDispatcherObject, call_count_fallback), 0, NULL},
    {"_source_hash", T_OBJECT_EX, offsetof(HotloopDispatcherObject, source_hash), 0, NULL},
    {"_source_stamp", T_OBJECT_EX, offsetof(HotloopDispatcherObject, source_stamp), 0, NULL},
    {"__wrapped__", T_OBJECT_EX, offsetof(HotloopDispatcherObject, wrapped), 0, NULL},
    {"__name__", T_OBJECT_EX, offsetof(HotloopDispatcherObject, name), 0, NULL},
    {"__qualname__", T_OBJECT_EX, offsetof(HotloopDispatcherObject, qualname), 0, NULL},
    {"__doc__", T_OBJECT_EX, offsetof(HotloopDispatcherObject, doc), 0, NULL},
    {"__annotations__", T_OBJECT_EX, offsetof(HotloopDispatcherObject, annotations), 0, NULL},
    {"__module__", T_OBJECT_EX, offsetof(HotloopDispatcherObject, mod_name), 0, NULL},
    {NULL, 0, 0, 0, NULL}
};

static PyMethodDef HotloopDispatcher_methods[] = {
    {"_set_prepared", (PyCFunction)(void (*)(void))HotloopDispatcher_set_prepared, METH_FASTCALL, NULL},
    {NULL, NULL, 0, NULL}
};

static PyTypeObject HotloopDispatcherType = {
    PyVarObject_HEAD_INIT(NULL, 0)
    .tp_name = "hotloop._fast_dispatch.HotloopDispatcher",
    .tp_basicsize = sizeof(HotloopDispatcherObject),
    .tp_itemsize = 0,
    .tp_dealloc = (destructor)HotloopDispatcher_dealloc,
    .tp_vectorcall_offset = offsetof(HotloopDispatcherObject, vectorcall),
    .tp_call = PyVectorcall_Call,
    .tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC | Py_TPFLAGS_HAVE_VECTORCALL,
    .tp_traverse = (traverseproc)HotloopDispatcher_traverse,
    .tp_clear = (inquiry)HotloopDispatcher_clear,
    .tp_methods = HotloopDispatcher_methods,
    .tp_getset = HotloopDispatcher_getset,
    .tp_members = HotloopDispatcher_members,
    .tp_dictoffset = offsetof(HotloopDispatcherObject, dict),
    .tp_weaklistoffset = offsetof(HotloopDispatcherObject, weakreflist),
    .tp_descr_get = HotloopDispatcher_descr_get,
    .tp_init = (initproc)HotloopDispatcher_init,
};

static PyObject *
create_dispatcher(PyObject *self, PyObject *const *args, Py_ssize_t nargs)
{
    if (nargs < 23 || nargs > 29) {
        PyErr_SetString(PyExc_TypeError, "create_dispatcher expects 23 to 29 arguments");
        return NULL;
    }
    PyObject *fn = args[0];
    if (!PyFunction_Check(fn)) {
        PyErr_SetString(PyExc_TypeError, "fn must be a Python function");
        return NULL;
    }
    PyObject *cap_obj = args[4];
    hotloop_fast_fn_t fast_fn = NULL;
    if (cap_obj != Py_None) {
        if (!PyCapsule_CheckExact(cap_obj)) {
            PyErr_SetString(PyExc_TypeError, "capsule required");
            return NULL;
        }
        fast_fn = (hotloop_fast_fn_t)PyCapsule_GetPointer(cap_obj, NULL);
        if (!fast_fn) {
            return NULL;
        }
    }
    PyObject *helpers = args[21];
    if (!PyTuple_CheckExact(helpers) || PyTuple_GET_SIZE(helpers) != 4) {
        PyErr_SetString(PyExc_TypeError, "helpers must be a 4-tuple");
        return NULL;
    }

    HotloopDispatcherObject *d = PyObject_GC_New(HotloopDispatcherObject, &HotloopDispatcherType);
    if (!d) {
        return NULL;
    }
    d->dict = NULL;
    d->weakreflist = NULL;
    d->vectorcall = HotloopDispatcher_vectorcall;
    d->fn = NULL;
    d->code = NULL;
    d->defaults = NULL;
    d->kwdefaults = NULL;
    d->closure = NULL;
    d->compiled = NULL;
    d->provenance_entry = NULL;
    d->module = NULL;
    d->fallback_reason = NULL;
    d->cache_check = NULL;
    d->last_backend = NULL;
    d->mod_file = NULL;
    d->source_hash = NULL;
    d->source_stamp = NULL;
    d->wrapped = NULL;
    d->name = NULL;
    d->qualname = NULL;
    d->doc = NULL;
    d->annotations = NULL;
    d->mod_name = NULL;
    d->pool_tuple = NULL;
    d->ctx_tuple = NULL;
    d->cap_obj = NULL;
    d->guards_tuple = NULL;
    d->bg_tuple = NULL;
    d->mg_tuple = NULL;
    d->os_mod = NULL;
    d->env_obj = NULL;
    d->env_dict = NULL;
    d->buf_mod = NULL;
    d->warned_slower = 0;
    d->array_cls = NULL;
    d->nd_cls = NULL;
    d->dispatch_mod = NULL;
    d->slow_handler = NULL;
    d->stale_checker = NULL;
    d->buf_validator = NULL;
    d->prep_helper = NULL;
    d->fast_fn = fast_fn;
    d->pool_items = NULL;
    d->guard_bdicts = NULL;
    d->guard_funcs = NULL;
    d->n_guard_bdicts = 0;
    d->has_guards = 0;
    PyObject_GC_Track(d);

    d->fn = Py_NewRef(fn);
    d->code = Py_NewRef(PyFunction_GET_CODE(fn));
    PyObject *defs = PyFunction_GET_DEFAULTS(fn);
    d->defaults = defs ? Py_NewRef(defs) : NULL;
    PyObject *kwdefs = PyFunction_GET_KW_DEFAULTS(fn);
    d->kwdefaults = kwdefs ? Py_NewRef(kwdefs) : NULL;
    PyObject *clos = PyFunction_GET_CLOSURE(fn);
    d->closure = clos ? Py_NewRef(clos) : NULL;

    d->compiled = Py_NewRef(args[1]);
    d->provenance_entry = Py_NewRef(args[2]);
    d->module = Py_NewRef(args[3]);
    d->cap_obj = Py_NewRef(cap_obj);
    d->fast_fn = fast_fn;

    d->fallback_reason = Py_NewRef(args[5]);
    d->strict_flag = (char)PyObject_IsTrue(args[6]);
    d->force_native = (char)PyObject_IsTrue(args[7]);
    d->cache_check = Py_NewRef(args[8]);
    d->check_interval_ns = PyLong_AsLongLong(args[9]);
    d->last_check_ns = 0;
    d->last_tsc = 0;
    if (g_tsc_guard_enabled && d->check_interval_ns >= 10000000LL) {
        uint64_t iv = (((uint64_t)(d->check_interval_ns / 1000000LL)) * g_tsc_khz) / 2ULL;
        d->tsc_interval = iv > 0 ? iv : 1ULL;
    } else {
        d->tsc_interval = 0;
    }

    d->param_count = PyLong_AsSsize_t(args[10]);
    d->can_bind_sig = (char)PyObject_IsTrue(args[11]);
    d->returns_list_str = (char)PyObject_IsTrue(args[12]);
    d->min_buf_len = PyLong_AsSsize_t(args[13]);
    d->min_list_len = PyLong_AsSsize_t(args[14]);
    d->min_ret_str_len = (nargs >= 24) ? PyLong_AsSsize_t(args[23]) : -1;
    d->empty_str_arg = (nargs >= 25) ? PyLong_AsSsize_t(args[24]) : -1;
    d->scalar_tag_mask = (nargs >= 26) ? (uint64_t)PyLong_AsUnsignedLongLong(args[25]) : 0ULL;
    d->aux_coll_mask = (nargs >= 27) ? (uint64_t)PyLong_AsUnsignedLongLong(args[26]) : 0ULL;
    d->ro_dict_mask = (nargs >= 28 && args[27] != Py_None) ? (uint64_t)PyLong_AsUnsignedLongLong(args[27]) : 0ULL;
    if (PyErr_Occurred()) { Py_DECREF(d); return NULL; }
    d->ro_set_mask = (nargs >= 29 && args[28] != Py_None) ? (uint64_t)PyLong_AsUnsignedLongLong(args[28]) : 0ULL;
    if (PyErr_Occurred()) { Py_DECREF(d); return NULL; }
    if (d->min_ret_str_len == -1 && PyErr_Occurred()) {
        Py_DECREF(d);
        return NULL;
    }

    d->mod_file = Py_NewRef(args[15]);
    d->source_hash = Py_NewRef(args[16]);
    d->source_stamp = Py_NewRef(args[17]);

    d->os_mod = Py_NewRef(args[18]);
    {
        PyObject *env_obj = PyObject_GetAttr(d->os_mod, g_str_environ);
        if (env_obj) {
            PyObject *ed = PyObject_GetAttr(env_obj, g_str_data);
            if (ed && PyDict_CheckExact(ed)) {
                d->env_obj = Py_NewRef(env_obj);
                d->env_dict = ed;
            } else {
                Py_XDECREF(ed);
                if (PyErr_Occurred()) PyErr_Clear();
            }
            Py_DECREF(env_obj);
        } else if (PyErr_Occurred()) {
            PyErr_Clear();
        }
    }
    d->array_cls = Py_NewRef(args[19]);
    d->nd_cls = args[20] != Py_None ? Py_NewRef(args[20]) : NULL;
    d->buf_mod = NULL;
    d->dispatch_mod = Py_NewRef(self);

    d->slow_handler = Py_NewRef(PyTuple_GET_ITEM(helpers, 0));
    d->stale_checker = Py_NewRef(PyTuple_GET_ITEM(helpers, 1));
    d->buf_validator = Py_NewRef(PyTuple_GET_ITEM(helpers, 2));
    d->prep_helper = Py_NewRef(PyTuple_GET_ITEM(helpers, 3));

    d->last_backend = Py_NewRef(args[22]);
    d->call_count_native = 0;
    d->call_count_fallback = 0;

    d->wrapped = Py_NewRef(fn);
    d->name = PyObject_GetAttrString(fn, "__name__");
    d->qualname = PyObject_GetAttrString(fn, "__qualname__");
    d->doc = PyObject_GetAttrString(fn, "__doc__");
    d->annotations = PyObject_GetAttrString(fn, "__annotations__");
    d->mod_name = PyObject_GetAttrString(fn, "__module__");
    if (!d->name || !d->qualname || !d->doc || !d->annotations || !d->mod_name) {
        Py_DECREF(d);
        return NULL;
    }

    d->pool_tuple = NULL;
    d->ctx_tuple = NULL;
    d->guards_tuple = NULL;
    d->bg_tuple = NULL;
    d->mg_tuple = NULL;
    d->pool_items = NULL;

    d->type_ptrs[0] = (int64_t)(uintptr_t)&PyLong_Type;
    d->type_ptrs[1] = (int64_t)(uintptr_t)&PyFloat_Type;
    d->type_ptrs[2] = (int64_t)(uintptr_t)&PyBool_Type;
    d->type_ptrs[3] = (int64_t)(uintptr_t)&PyUnicode_Type;
    d->type_ptrs[4] = (int64_t)(uintptr_t)&PyList_Type;
    d->type_ptrs[5] = (int64_t)(uintptr_t)d->array_cls;
    d->type_ptrs[6] = (int64_t)(uintptr_t)&PyMemoryView_Type;
    d->type_ptrs[7] = d->nd_cls ? (int64_t)(uintptr_t)d->nd_cls : 0;
    d->type_ptrs[8] = (int64_t)(uintptr_t)Py_True;
    d->type_ptrs[9] = (int64_t)(uintptr_t)Py_False;
    d->type_ptrs[10] = (int64_t)(uintptr_t)&hl_unicode_raw;
    d->type_ptrs[11] = (int64_t)(uintptr_t)&hl_materialize_slice_list_1;
    d->type_ptrs[12] = (int64_t)(uintptr_t)&hl_materialize_slice_list_n;
    d->type_ptrs[13] = (int64_t)(uintptr_t)&hl_box_numpy_scalar;
    d->type_ptrs[14] = hl_vecmath_table_ptr();
    d->type_ptrs[15] = (int64_t)(uintptr_t)&hl_new_ascii_str;
    d->type_ptrs[16] = (int64_t)(uintptr_t)&hl_try_acquire_buf1d;
    d->type_ptrs[17] = (int64_t)(uintptr_t)&hl_new_utf8_str_direct;
    d->type_ptrs[18] = hl_pyds_table_ptr();
    d->has_ndarray_type = d->nd_cls != NULL;
    d->prepared = 0;
    d->watchers_armed = 0;
    d->root_watched = 0;
    d->validated_epoch = 0;
    d->root_epoch = 0;
    hl_refresh_gate_flags(d);

    if (PyErr_Occurred()) {
        Py_DECREF(d);
        return NULL;
    }
    return (PyObject *)d;
}

static PyObject *
hl_avx2_status(PyObject *self, PyObject *args)
{
    (void)self;
    (void)args;
    const char *disable = getenv("HOTLOOP_NO_AVX2");
    int env_off = (disable && (disable[0] == '1' || disable[0] == 't' || disable[0] == 'T' ||
                               disable[0] == 'y' || disable[0] == 'Y')) ? 1 : 0;
    int64_t tbl = hl_vecmath_table_ptr();
    int active_slots = 0;
    if (tbl != 0) {
        for (int i = 0; i < 8; i++) {
            if (g_hl_vmath[i] != 0) {
                active_slots++;
            }
        }
    }
    return Py_BuildValue("(iii)", g_hl_avx2_hw, env_off, active_slots);
}


/* ---- Alpha.58 Phase D: read-only exact dict/set C-API table (GIL held) ---- */
static inline int64_t hl_pyds_extract_i64(PyObject *v, int64_t *out_val)
{
    if (HL_UNLIKELY(Py_TYPE(v) != &PyLong_Type)) {
        return -2;
    }
    int ovf = 0;
    long long lv = PyLong_AsLongLongAndOverflow(v, &ovf);
    if (HL_UNLIKELY(ovf != 0)) {
        return -2;
    }
    if (HL_UNLIKELY(lv == -1 && PyErr_Occurred())) {
        PyErr_Clear();
        return -2;
    }
    *out_val = (int64_t)lv;
    return 1;
}

static int64_t hl_pydict_get_ii(PyObject *d, int64_t k, int64_t *out_val)
{
    PyObject *ko = PyLong_FromLongLong((long long)k);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    PyObject *v = PyDict_GetItemWithError(d, ko);
    Py_DECREF(ko);
    if (v == NULL) {
        if (HL_UNLIKELY(PyErr_Occurred())) {
            PyErr_Clear();
            return -2;
        }
        return 0;
    }
    return hl_pyds_extract_i64(v, out_val);
}

static int64_t hl_pydict_get_si(PyObject *d, const uint8_t *kp, int64_t klen, int64_t *out_val)
{
    if (HL_UNLIKELY(klen < 0 || klen > (int64_t)PY_SSIZE_T_MAX)) {
        return -2;
    }
    PyObject *ko = PyUnicode_FromStringAndSize((const char *)kp, (Py_ssize_t)klen);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    PyObject *v = PyDict_GetItemWithError(d, ko);
    Py_DECREF(ko);
    if (v == NULL) {
        if (HL_UNLIKELY(PyErr_Occurred())) {
            PyErr_Clear();
            return -2;
        }
        return 0;
    }
    return hl_pyds_extract_i64(v, out_val);
}

static int64_t hl_pydict_get_if(PyObject *d, int64_t k, double *out_val)
{
    PyObject *ko = PyLong_FromLongLong((long long)k);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    PyObject *v = PyDict_GetItemWithError(d, ko);
    Py_DECREF(ko);
    if (v == NULL) {
        if (HL_UNLIKELY(PyErr_Occurred())) {
            PyErr_Clear();
            return -2;
        }
        return 0;
    }
    if (HL_UNLIKELY(Py_TYPE(v) != &PyFloat_Type)) {
        return -2;
    }
    *out_val = PyFloat_AS_DOUBLE(v);
    return 1;
}

static int64_t hl_pydict_contains_i(PyObject *d, int64_t k)
{
    PyObject *ko = PyLong_FromLongLong((long long)k);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    PyObject *v = PyDict_GetItemWithError(d, ko);
    Py_DECREF(ko);
    if (v == NULL) {
        if (HL_UNLIKELY(PyErr_Occurred())) {
            PyErr_Clear();
            return -2;
        }
        return 0;
    }
    return 1;
}

static int64_t hl_pydict_contains_s(PyObject *d, const uint8_t *kp, int64_t klen)
{
    if (HL_UNLIKELY(klen < 0 || klen > (int64_t)PY_SSIZE_T_MAX)) {
        return -2;
    }
    PyObject *ko = PyUnicode_FromStringAndSize((const char *)kp, (Py_ssize_t)klen);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    PyObject *v = PyDict_GetItemWithError(d, ko);
    Py_DECREF(ko);
    if (v == NULL) {
        if (HL_UNLIKELY(PyErr_Occurred())) {
            PyErr_Clear();
            return -2;
        }
        return 0;
    }
    return 1;
}

static int64_t hl_pyset_contains_i(PyObject *s, int64_t k)
{
    PyObject *ko = PyLong_FromLongLong((long long)k);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    int r = PySet_Contains(s, ko);
    Py_DECREF(ko);
    if (HL_UNLIKELY(r < 0)) {
        PyErr_Clear();
        return -2;
    }
    return (int64_t)r;
}

static int64_t hl_pyset_contains_s(PyObject *s, const uint8_t *kp, int64_t klen)
{
    if (HL_UNLIKELY(klen < 0 || klen > (int64_t)PY_SSIZE_T_MAX)) {
        return -2;
    }
    PyObject *ko = PyUnicode_FromStringAndSize((const char *)kp, (Py_ssize_t)klen);
    if (HL_UNLIKELY(!ko)) {
        PyErr_Clear();
        return -2;
    }
    int r = PySet_Contains(s, ko);
    Py_DECREF(ko);
    if (HL_UNLIKELY(r < 0)) {
        PyErr_Clear();
        return -2;
    }
    return (int64_t)r;
}

static int64_t hl_pydict_len(PyObject *d)
{
    return (int64_t)PyDict_Size(d);
}

static int64_t hl_pyset_len(PyObject *s)
{
    return (int64_t)PySet_Size(s);
}

static int64_t hl_pydict_snap_ii(PyObject *d, int64_t *keys_out, int64_t *vals_out, int64_t cap)
{
    Py_ssize_t sz = PyDict_Size(d);
    if (HL_UNLIKELY(sz < 0 || (int64_t)sz > cap)) {
        return -2;
    }
    Py_ssize_t pos = 0;
    PyObject *k = NULL;
    PyObject *v = NULL;
    int64_t idx = 0;
    while (PyDict_Next(d, &pos, &k, &v)) {
        if (HL_UNLIKELY(idx >= cap)) {
            return -2;
        }
        int64_t kv = 0, vv = 0;
        if (HL_UNLIKELY(hl_pyds_extract_i64(k, &kv) != 1 || hl_pyds_extract_i64(v, &vv) != 1)) {
            return -2;
        }
        keys_out[idx] = kv;
        vals_out[idx] = vv;
        idx++;
    }
    return idx;
}

static int64_t hl_pyset_snap_i(PyObject *s, int64_t *keys_out, int64_t cap)
{
    Py_ssize_t sz = PySet_Size(s);
    if (HL_UNLIKELY(sz < 0 || (int64_t)sz > cap)) {
        return -2;
    }
    PyObject *it = PyObject_GetIter(s);
    if (HL_UNLIKELY(!it)) {
        PyErr_Clear();
        return -2;
    }
    int64_t idx = 0;
    PyObject *item = NULL;
    while ((item = PyIter_Next(it)) != NULL) {
        if (HL_UNLIKELY(idx >= cap)) {
            Py_DECREF(item);
            Py_DECREF(it);
            return -2;
        }
        int64_t kv = 0;
        int64_t ok = hl_pyds_extract_i64(item, &kv);
        Py_DECREF(item);
        if (HL_UNLIKELY(ok != 1)) {
            Py_DECREF(it);
            return -2;
        }
        keys_out[idx++] = kv;
    }
    Py_DECREF(it);
    if (HL_UNLIKELY(PyErr_Occurred())) {
        PyErr_Clear();
        return -2;
    }
    return idx;
}

static int64_t g_hl_pyds_table[13];
static int g_hl_pyds_inited = 0;

static int64_t hl_pyds_table_ptr(void)
{
    if (!g_hl_pyds_inited) {
        g_hl_pyds_table[0] = (int64_t)(uintptr_t)&hl_pydict_get_ii;
        g_hl_pyds_table[1] = (int64_t)(uintptr_t)&hl_pydict_get_si;
        g_hl_pyds_table[2] = (int64_t)(uintptr_t)&hl_pydict_get_if;
        g_hl_pyds_table[3] = (int64_t)(uintptr_t)&hl_pydict_contains_i;
        g_hl_pyds_table[4] = (int64_t)(uintptr_t)&hl_pydict_contains_s;
        g_hl_pyds_table[5] = (int64_t)(uintptr_t)&hl_pyset_contains_i;
        g_hl_pyds_table[6] = (int64_t)(uintptr_t)&hl_pyset_contains_s;
        g_hl_pyds_table[7] = (int64_t)(uintptr_t)&hl_pydict_len;
        g_hl_pyds_table[8] = (int64_t)(uintptr_t)&hl_pyset_len;
        g_hl_pyds_table[9] = (int64_t)(uintptr_t)&PyDict_Type;
        g_hl_pyds_table[10] = (int64_t)(uintptr_t)&PySet_Type;
        g_hl_pyds_table[11] = (int64_t)(uintptr_t)&hl_pydict_snap_ii;
        g_hl_pyds_table[12] = (int64_t)(uintptr_t)&hl_pyset_snap_i;
        g_hl_pyds_inited = 1;
    }
    return (int64_t)(uintptr_t)g_hl_pyds_table;
}

static PyObject *hl_pyds_table_ptr_py(PyObject *self, PyObject *Py_UNUSED(ignored))
{
    (void)self;
    return PyLong_FromLongLong((long long)hl_pyds_table_ptr());
}

static PyMethodDef FastDispatchMethods[] = {
    {"create_dispatcher", (PyCFunction)(void (*)(void))create_dispatcher, METH_FASTCALL, NULL},
    {"avx2_status", hl_avx2_status, METH_NOARGS, NULL},
    {"_pyds_table_ptr", hl_pyds_table_ptr_py, METH_NOARGS, NULL},
    {NULL, NULL, 0, NULL}
};

static void
fastdispatch_free(void *m)
{
    (void)m;
    if (g_watcher_interp != NULL && PyInterpreterState_Get() == g_watcher_interp) {
        if (g_dict_wid >= 0) {
            if (PyDict_ClearWatcher(g_dict_wid) < 0) {
                PyErr_Clear();
            }
            g_dict_wid = -1;
        }
        if (g_func_wid >= 0) {
            if (PyFunction_ClearWatcher(g_func_wid) < 0) {
                PyErr_Clear();
            }
            g_func_wid = -1;
        }
        g_watcher_interp = NULL;
        g_guard_epoch++;
        g_root_epoch++;
    }
    Py_CLEAR(g_str_native);
    Py_CLEAR(g_str_environ);
    Py_CLEAR(g_str_data);
    Py_CLEAR(g_str_empty);
    Py_CLEAR(g_str_get);
    Py_CLEAR(g_str_strip);
    Py_CLEAR(g_str_lower);
    Py_CLEAR(g_str_original);
    Py_CLEAR(g_str_dict);
    Py_CLEAR(g_str_math);
    Py_CLEAR(g_str_numpy);
    Py_CLEAR(g_str_ndarray);
    Py_CLEAR(g_str_strict_env);
    Py_CLEAR(g_str_force_env);
    Py_CLEAR(g_str_strict_perf_env);
    Py_CLEAR(g_str_fallback_slower);
    Py_CLEAR(g_bytes_strict_env);
    Py_CLEAR(g_bytes_force_env);
    Py_CLEAR(g_bytes_strict_perf_env);
    Py_CLEAR(g_str_reason_ownership);
    Py_CLEAR(g_str_reason_provenance);
    Py_CLEAR(g_str_reason_buf);
    Py_CLEAR(g_str_reason_obj);
    Py_CLEAR(g_set_truthy);
    Py_CLEAR(g_set_falsy);
    Py_CLEAR(g_np_mod_cached);
    Py_CLEAR(g_np_f64_cls);
    Py_CLEAR(g_np_i64_cls);
    Py_CLEAR(g_np_bool_cls);
#if !defined(_WIN32)
    if (g_hl_mvec_handle != NULL) {
        dlclose(g_hl_mvec_handle);
        g_hl_mvec_handle = NULL;
    }
#endif
    memset(g_hl_vmath, 0, sizeof(g_hl_vmath));
    g_hl_vmath_init = 0;
}

static struct PyModuleDef fastdispatchmodule = {
    PyModuleDef_HEAD_INIT,
    "_fast_dispatch",
    NULL,
    0,
    FastDispatchMethods,
    NULL,
    NULL,
    NULL,
    fastdispatch_free
};

PyMODINIT_FUNC
PyInit__fast_dispatch(void)
{
    if (((Py_Version >> 16) & 0xFFFFUL) != 0x030CUL) {
        PyErr_Format(
            PyExc_ImportError,
            "hotloop._fast_dispatch requires CPython 3.12 runtime (got Py_Version=0x%08lx)",
            Py_Version
        );
        return NULL;
    }
    if (PyType_Ready(&HotloopDispatcherType) < 0) {
        return NULL;
    }
    PyObject *m = PyModule_Create(&fastdispatchmodule);
    if (!m) {
        return NULL;
    }
    Py_INCREF(&HotloopDispatcherType);
    if (PyModule_AddObject(m, "HotloopDispatcher", (PyObject *)&HotloopDispatcherType) < 0) {
        Py_DECREF(&HotloopDispatcherType);
        Py_DECREF(m);
        return NULL;
    }

    g_tsc_guard_enabled = hl_detect_invariant_tsc();
    if (g_tsc_guard_enabled) {
        g_tsc_khz = hl_calibrate_tsc_khz();
    }
    g_hl_avx2_hw = hl_detect_avx2_osxsave();
    if (!g_str_native) g_str_native = PyUnicode_InternFromString("native");
    if (!g_str_environ) g_str_environ = PyUnicode_InternFromString("environ");
    if (!g_str_data) g_str_data = PyUnicode_InternFromString("_data");
    if (!g_str_get) g_str_get = PyUnicode_InternFromString("get");
    if (!g_str_strip) g_str_strip = PyUnicode_InternFromString("strip");
    if (!g_str_lower) g_str_lower = PyUnicode_InternFromString("lower");
    if (!g_str_original) g_str_original = PyUnicode_InternFromString("_original");
    if (!g_str_dict) g_str_dict = PyUnicode_InternFromString("__dict__");
    if (!g_str_math) g_str_math = PyUnicode_InternFromString("math");
    if (!g_str_numpy) g_str_numpy = PyUnicode_InternFromString("numpy");
    if (!g_str_ndarray) g_str_ndarray = PyUnicode_InternFromString("ndarray");
    if (!g_str_verify_owner) g_str_verify_owner = PyUnicode_InternFromString("verify_buffer_owner");
    if (!g_str_verify_extent) g_str_verify_extent = PyUnicode_InternFromString("verify_strided_extent");
    if (!g_str_strict_env) g_str_strict_env = PyUnicode_InternFromString("HOTLOOP_STRICT");
    if (!g_str_force_env) g_str_force_env = PyUnicode_InternFromString("HOTLOOP_FORCE_NATIVE");
    if (!g_str_strict_perf_env) g_str_strict_perf_env = PyUnicode_InternFromString("HOTLOOP_STRICT_PERF");
    if (!g_str_fallback_slower) g_str_fallback_slower = PyUnicode_InternFromString("python_fallback_slower");
    if (!g_bytes_strict_env) g_bytes_strict_env = PyBytes_FromString("HOTLOOP_STRICT");
    if (!g_bytes_force_env) g_bytes_force_env = PyBytes_FromString("HOTLOOP_FORCE_NATIVE");
    if (!g_bytes_strict_perf_env) g_bytes_strict_perf_env = PyBytes_FromString("HOTLOOP_STRICT_PERF");

    if (!g_str_reason_ownership) g_str_reason_ownership = PyUnicode_InternFromString("callable code/default ownership changed");
    if (!g_str_reason_provenance) g_str_reason_provenance = PyUnicode_InternFromString("return owner cannot be proven");
    if (!g_str_reason_buf) g_str_reason_buf = PyUnicode_InternFromString("buffer layout requires Python semantics");
    if (!g_str_reason_obj) g_str_reason_obj = PyUnicode_InternFromString("input requires Python object semantics");
    if (!g_str_empty) g_str_empty = PyUnicode_FromStringAndSize("", 0);

    const char *truthy_vals[5] = {"1", "true", "yes", "TRUE", "YES"};
    const char *falsy_vals[6] = {"0", "false", "no", "", "FALSE", "NO"};
    if (!g_set_truthy) {
        g_set_truthy = PySet_New(NULL);
        if (!g_set_truthy) {
            Py_DECREF(m);
            return NULL;
        }
        for (int i = 0; i < 5; i++) {
            PyObject *s = PyUnicode_InternFromString(truthy_vals[i]);
            if (!s || PySet_Add(g_set_truthy, s) < 0) {
                Py_XDECREF(s);
                Py_DECREF(m);
                return NULL;
            }
            Py_DECREF(s);
        }
    }
    if (!g_set_falsy) {
        g_set_falsy = PySet_New(NULL);
        if (!g_set_falsy) {
            Py_DECREF(m);
            return NULL;
        }
        for (int i = 0; i < 6; i++) {
            PyObject *s = PyUnicode_InternFromString(falsy_vals[i]);
            if (!s || PySet_Add(g_set_falsy, s) < 0) {
                Py_XDECREF(s);
                Py_DECREF(m);
                return NULL;
            }
            Py_DECREF(s);
        }
    }
    if (g_watcher_interp == NULL) {
        int dw = PyDict_AddWatcher(hl_dict_watch_cb);
        if (dw < 0) {
            PyErr_Clear();
        }
        int fw = PyFunction_AddWatcher(hl_func_watch_cb);
        if (fw < 0) {
            PyErr_Clear();
        }
        if (dw >= 0 && fw >= 0) {
            g_dict_wid = dw;
            g_func_wid = fw;
            g_watcher_interp = PyInterpreterState_Get();
        } else {
            if (dw >= 0 && PyDict_ClearWatcher(dw) < 0) {
                PyErr_Clear();
            }
            if (fw >= 0 && PyFunction_ClearWatcher(fw) < 0) {
                PyErr_Clear();
            }
        }
    }
    return m;
}
