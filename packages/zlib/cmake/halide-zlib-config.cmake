if (NOT TARGET ZLIB::ZLIB)
    include("${CMAKE_CURRENT_LIST_DIR}/halide-zlib-targets.cmake")
endif ()
