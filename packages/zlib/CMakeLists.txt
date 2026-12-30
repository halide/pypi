cmake_minimum_required(VERSION 3.28)
project(halide-zlib LANGUAGES C)

include(CMakePackageConfigHelpers)

set(CMAKE_POSITION_INDEPENDENT_CODE ON CACHE BOOL "" FORCE)
set(CMAKE_INSTALL_LIBDIR "lib" CACHE STRING "" FORCE)

set(ZLIB_BUILD_SHARED OFF CACHE BOOL "" FORCE)
set(ZLIB_BUILD_STATIC ON CACHE BOOL "" FORCE)
set(ZLIB_BUILD_TESTING OFF CACHE BOOL "" FORCE)
set(ZLIB_INSTALL OFF CACHE BOOL "" FORCE)

add_subdirectory(repo)

# On Windows, zlib 1.3.2 names the static library `zs.lib`, which CMake's
# FindZLIB module only searches when ZLIB_USE_STATIC_LIBS is ON. Naming it
# `zlibstatic` ensures find_package(ZLIB) finds it regardless of whether
# ZLIB_USE_STATIC_LIBS is set (e.g. from older LLVMConfig.cmake files).
if (WIN32)
    set_target_properties(zlibstatic PROPERTIES OUTPUT_NAME zlibstatic)
endif ()

# Clear zlib's PUBLIC _LARGEFILE64_SOURCE=1 interface definition so ZLIB::ZLIB
# matches CMake's FindZLIB module and does not inject extra -D flags into
# consumers (which breaks GCC precompiled header reuse under -Werror=invalid-pch).
set_target_properties(zlibstatic PROPERTIES EXPORT_NAME ZLIB)
set_property(TARGET zlibstatic PROPERTY INTERFACE_COMPILE_DEFINITIONS)

install(
    TARGETS zlibstatic
    EXPORT halide-zlib-targets
    ARCHIVE DESTINATION lib
    LIBRARY DESTINATION lib
)
install(
    EXPORT halide-zlib-targets
    FILE halide-zlib-targets.cmake
    NAMESPACE ZLIB::
    DESTINATION lib/cmake/halide-zlib
)

get_directory_property(_zlib_version DIRECTORY repo DEFINITION PROJECT_VERSION)
write_basic_package_version_file(
    "${CMAKE_CURRENT_BINARY_DIR}/halide-zlib-config-version.cmake"
    VERSION "${_zlib_version}"
    COMPATIBILITY SameMajorVersion
)
install(
    FILES
        "${CMAKE_CURRENT_SOURCE_DIR}/cmake/halide-zlib-config.cmake"
        "${CMAKE_CURRENT_BINARY_DIR}/halide-zlib-config-version.cmake"
    DESTINATION lib/cmake/halide-zlib
)
install(
    FILES
        "${CMAKE_CURRENT_BINARY_DIR}/repo/zconf.h"
        "${CMAKE_CURRENT_SOURCE_DIR}/repo/zlib.h"
    DESTINATION include
)
install(
    FILES "${CMAKE_CURRENT_SOURCE_DIR}/repo/LICENSE"
    DESTINATION share/doc/zlib
)
