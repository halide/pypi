cmake_minimum_required(VERSION 3.28)
project(halide-v8 LANGUAGES CXX)

include(CMakePackageConfigHelpers)

set(HALIDE_V8_PREBUILT_DIR "" CACHE PATH
    "Optional pre-staged V8 installation directory (skips building V8 from source)")

if (HALIDE_V8_PREBUILT_DIR)
    set(HALIDE_V8_STAGE_DIR "${HALIDE_V8_PREBUILT_DIR}")
else ()
    if (NOT CMAKE_SYSTEM_NAME STREQUAL "Linux"
        OR NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64)$")
        message(FATAL_ERROR
            "halide-v8 currently only supports building on Linux x86-64 "
            "(got ${CMAKE_SYSTEM_NAME}/${CMAKE_SYSTEM_PROCESSOR})."
        )
    endif ()

    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    set(HALIDE_V8_WORK_DIR "${CMAKE_CURRENT_BINARY_DIR}/v8-work")
    set(HALIDE_V8_STAGE_DIR "${CMAKE_CURRENT_BINARY_DIR}/v8-stage")

    add_custom_target(halide_v8_build ALL
        COMMAND
            "${Python3_EXECUTABLE}"
            "${CMAKE_CURRENT_SOURCE_DIR}/build_v8.py"
            --pyproject "${CMAKE_CURRENT_SOURCE_DIR}/pyproject.toml"
            --work-dir "${HALIDE_V8_WORK_DIR}"
            --stage-dir "${HALIDE_V8_STAGE_DIR}"
        WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
        COMMENT "Building and verifying static monolithic V8 (libv8_monolith.a)"
        USES_TERMINAL
    )
endif ()

# Parse the base numeric package version from pyproject.toml for V8ConfigVersion.cmake
# (stripping any PEP 440 .postN suffix, which CMake version files do not accept).
file(READ "${CMAKE_CURRENT_SOURCE_DIR}/pyproject.toml" _pyproject_contents)
string(REGEX MATCH "(^|\n)version[ \t]*=[ \t]*\"([0-9]+\\.[0-9]+\\.[0-9]+(\\.[0-9]+)?)" _version_match "${_pyproject_contents}")
if (NOT CMAKE_MATCH_2)
    message(FATAL_ERROR "Could not parse package version from pyproject.toml")
endif ()
set(HALIDE_V8_VERSION "${CMAKE_MATCH_2}")

set(HALIDE_V8_INSTALL_INCLUDEDIR "include")
set(HALIDE_V8_INSTALL_LIBDIR "lib")
set(HALIDE_V8_INSTALL_CMAKEDIR "lib/cmake/V8")

configure_package_config_file(
    "${CMAKE_CURRENT_SOURCE_DIR}/cmake/V8Config.cmake.in"
    "${CMAKE_CURRENT_BINARY_DIR}/V8Config.cmake"
    INSTALL_DESTINATION "${HALIDE_V8_INSTALL_CMAKEDIR}"
    PATH_VARS HALIDE_V8_INSTALL_INCLUDEDIR HALIDE_V8_INSTALL_LIBDIR
)

write_basic_package_version_file(
    "${CMAKE_CURRENT_BINARY_DIR}/V8ConfigVersion.cmake"
    VERSION "${HALIDE_V8_VERSION}"
    COMPATIBILITY SameMajorVersion
)

install(
    FILES "${HALIDE_V8_STAGE_DIR}/lib/libv8_monolith.a"
    DESTINATION "${HALIDE_V8_INSTALL_LIBDIR}"
)
install(
    DIRECTORY "${HALIDE_V8_STAGE_DIR}/include/"
    DESTINATION "${HALIDE_V8_INSTALL_INCLUDEDIR}"
)
install(
    DIRECTORY "${HALIDE_V8_STAGE_DIR}/share/doc/v8/"
    DESTINATION "share/doc/v8"
)
install(
    FILES
        "${CMAKE_CURRENT_BINARY_DIR}/V8Config.cmake"
        "${CMAKE_CURRENT_BINARY_DIR}/V8ConfigVersion.cmake"
    DESTINATION "${HALIDE_V8_INSTALL_CMAKEDIR}"
)
