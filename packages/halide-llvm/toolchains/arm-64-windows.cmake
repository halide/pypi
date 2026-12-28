# LLVM toolchain for Windows ARM64 (native on a Windows-on-Arm runner).
#
# This toolchain file does not configure the compiler. MSVC must be set up
# in the environment before invoking CMake (e.g., by running vcvarsall.bat,
# using a VS Developer Command Prompt, or via ilammy/msvc-dev-cmd in GitHub
# Actions). Use arch: arm64 to configure the ARM64 native environment.
#
# Usage:
#   vcvarsall.bat arm64
#   cmake -G Ninja \
#     -DCMAKE_TOOLCHAIN_FILE=halide-llvm/toolchains/arm-64-windows.cmake \
#     -S llvm-project/llvm -B build

# Only compiler-rt is relevant on Windows. libc++, libc++abi, and libunwind
# are tied to the Itanium C++ ABI and do not build with MSVC.
set(LLVM_ENABLE_RUNTIMES "compiler-rt" CACHE STRING "")
set(LLVM_DEFAULT_TARGET_TRIPLE "aarch64-pc-windows-msvc" CACHE STRING "")

include("${CMAKE_CURRENT_LIST_DIR}/initial-cache.cmake")
