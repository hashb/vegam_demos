cmake_minimum_required(VERSION 3.18)
project(vegam_fuzz LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(VEGAM_SOURCE_DIR "" CACHE PATH "Local vegam checkout containing tests/fuzz/")
if(NOT VEGAM_SOURCE_DIR AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/../../vegam/tests/fuzz/fuzz_1m.cpp")
  get_filename_component(VEGAM_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../vegam" ABSOLUTE)
endif()
if(NOT VEGAM_SOURCE_DIR OR NOT EXISTS "${VEGAM_SOURCE_DIR}/tests/fuzz/fuzz_1m.cpp")
  message(FATAL_ERROR
    "The C++ fuzzer moved to vegam/tests/fuzz/. "
    "Pass -DVEGAM_SOURCE_DIR=/path/to/vegam containing tests/fuzz/fuzz_1m.cpp.")
endif()

add_subdirectory("${VEGAM_SOURCE_DIR}" vegam EXCLUDE_FROM_ALL)
file(STRINGS "${VEGAM_SOURCE_DIR}/VERSION" VEGAM_FUZZ_VERSION LIMIT_COUNT 1)

find_package(Threads REQUIRED)

add_executable(vegam_fuzz_1m "${VEGAM_SOURCE_DIR}/tests/fuzz/fuzz_1m.cpp")
target_include_directories(vegam_fuzz_1m PRIVATE "${VEGAM_SOURCE_DIR}/tests/fuzz")
target_link_libraries(vegam_fuzz_1m PRIVATE vegam::vegam Threads::Threads)
target_compile_definitions(vegam_fuzz_1m PRIVATE VEGAM_VERSION="${VEGAM_FUZZ_VERSION}")
target_compile_options(vegam_fuzz_1m PRIVATE
  $<$<CONFIG:Release>:-O3 -DNDEBUG>
  -Wall -Wextra -Wno-unused-parameter
)
