from setuptools import Extension, setup

fast_dispatch_ext = Extension(
    "hotloop._fast_dispatch",
    sources=["hotloop/_fast_dispatch.c"],
    optional=True,
    extra_compile_args=["-O3", "-ffunction-sections", "-fdata-sections", "-pthread"],
    extra_link_args=["-Wl,--gc-sections", "-pthread"],
)

setup(
    ext_modules=[fast_dispatch_ext],
)
