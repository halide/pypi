# halide-v8

Pre-built static monolithic [V8](https://v8.dev/) wheels (`libv8_monolith.a` +
public C++ headers) for [Halide](https://github.com/halide/Halide)'s
`Halide_WASM_BACKEND=V8` WebAssembly JIT backend, hosted on
[pypi.halide-lang.org](https://pypi.halide-lang.org/simple/).

## Installation

```bash
pip install halide-v8 \
  --extra-index-url https://pypi.halide-lang.org/simple/
```

### Available platforms

| Platform     | Wheel tag               |
|--------------|-------------------------|
| Linux x86-64 | `manylinux_2_28_x86_64` |

Other platforms (Linux x86-32/ARM, macOS, Windows) are intentionally omitted for
now to match Halide's Linux x86-64 V8 CI matrix.

## Usage with CMake and Halide

Halide's `cmake/FindV8.cmake` searches `V8_ROOT` and `CMAKE_PREFIX_PATH` for
`include/v8.h` and `lib/libv8_monolith.a`. After installing `halide-v8`, pass
its prefix to CMake:

```bash
# Via environment variable or CMake cache variable (honored by FindV8.cmake):
export V8_ROOT="$(halide-v8 --prefix)"
cmake -DHalide_WASM_BACKEND=V8 ...

# Or via explicit cache variables:
cmake -DHalide_WASM_BACKEND=V8 \
      -DV8_INCLUDE_DIR="$(halide-v8 --includedir)" \
      -DV8_LIBRARY="$(halide-v8 --library)" ...
```

The package also installs a relocatable `V8Config.cmake` under
`lib/cmake/V8/` for consumers using `find_package(V8 CONFIG REQUIRED)`.

### CLI options

```text
halide-v8 --prefix       # Installation root (default)
halide-v8 --includedir   # include/ directory (v8.h, libplatform/, cppgc/, ...)
halide-v8 --libdir       # lib/ directory
halide-v8 --library      # Path to libv8_monolith.a
halide-v8 --cmakedir     # CMake config directory (lib/cmake/V8)
halide-v8 --version      # Installed package version
```

### Usage from Python

```python
from halide_v8 import (
    get_root_dir,
    get_include_dir,
    get_lib_dir,
    get_library_path,
    get_cmake_dir,
)
```

## Build Architecture

Existing public static V8 distributions do not satisfy Halide's linking and ABI
constraints on Linux x86-64:

- `jeroen/build-v8-static` builds with GDB-JIT enabled, exporting `__jit_debug_*`
  symbols that collide with LLVM's JIT debug interface inside `libHalide.so`.
- `kuoruan/libv8` links against Chromium's bundled `libc++` instead of GCC's
  `libstdc++`.
- `just-js/v8` emits `R_X86_64_TPOFF32` local-exec TLS relocations that cannot
  be linked into shared `libHalide.so`.

`halide-v8` builds without `depot_tools` (adapted from
`jeroen/build-v8-static`) using pinned upstream sources declared under
`[tool.halide-v8]` in `pyproject.toml`:

1. Extracts `deps/v8` from a pinned **Node.js 22 LTS** source tarball (V8
   `12.4.254.21`, compatible with Halide's C++17 `WasmExecutor.cpp`).
2. Builds `gn` from a pinned commit and attaches `chromium/src/build.git` at a
   pinned commit with `checkout_google_benchmark = false`.
3. Compiles `v8_monolith` inside `manylinux_2_28_x86_64` with GCC 12 /
   `libstdc++` and Halide's required GN arguments (`v8_monolithic=true`,
   `v8_static_library=true`, `v8_enable_gdbjit=false`,
   `v8_enable_pointer_compression=false`, `v8_enable_sandbox=false`,
   `use_custom_libcxx=false`, `use_sysroot=false`, `is_clang=false`,
   `v8_enable_i18n_support=false`, `v8_use_external_startup_data=false`,
   `symbol_level=0`, and
   `v8_monolithic_for_shared_library=true` whenever declared by upstream V8).
4. Runs post-build verification before packaging and again after installing the
   built wheel:
   - `nm` reports zero `__jit_debug` / `GDBJIT` symbols in `libv8_monolith.a`.
   - `readelf -rW` reports zero `R_X86_64_TPOFF32` relocations.
   - A C++17 shared library (`.so`, linked with `-Wl,--no-undefined`) links
     against `libv8_monolith.a`, is loaded via `dlopen`, and executes a
     WebAssembly module.
   - Upstream `LICENSE*` files are bundled under `share/doc/v8/`.

## Local Build (Linux x86-64)

Building from source requires Linux x86-64 with GCC, CMake 3.28+, Ninja,
`pkg-config`, `glib2-devel` (`libglib2.0-dev`), `git`, `tar`, and `binutils`:

```bash
pip wheel packages/v8 -w dist -v
```
