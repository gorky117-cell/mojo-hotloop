from setuptools import Extension, setup

fast_dispatch_ext = Extension(
    "hotloop._fast_dispatch",
    sources=["hotloop/_fast_dispatch.c"],
    optional=True,
    extra_compile_args=["-O3", "-ffunction-sections", "-fdata-sections"],
    extra_link_args=["-Wl,--gc-sections"],
)

setup(
    ext_modules=[fast_dispatch_ext],
)
