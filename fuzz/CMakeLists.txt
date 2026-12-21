cmake_minimum_required(VERSION 3.18)
project(vegam_fuzz LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(VEGAM_SOURCE_DIR "" CACHE PATH "Local vegam checkout to build instead of an installed package")
if(VEGAM_SOURCE_DIR)
  add_subdirectory("${VEGAM_SOURCE_DIR}" vegam EXCLUDE_FROM_ALL)
  file(STRINGS "${VEGAM_SOURCE_DIR}/VERSION" VEGAM_FUZZ_VERSION LIMIT_COUNT 1)
else()
  find_package(vegam CONFIG REQUIRED)
  if(DEFINED vegam_VERSION)
    set(VEGAM_FUZZ_VERSION "${vegam_VERSION}")
  else()
    set(VEGAM_FUZZ_VERSION "0.0.4")
  endif()
endif()

find_package(Threads REQUIRED)

add_executable(vegam_fuzz_1m cpp/fuzz_1m.cpp)
target_include_directories(vegam_fuzz_1m PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/cpp")
target_link_libraries(vegam_fuzz_1m PRIVATE vegam::vegam Threads::Threads)
target_compile_definitions(vegam_fuzz_1m PRIVATE VEGAM_VERSION="${VEGAM_FUZZ_VERSION}")
target_compile_options(vegam_fuzz_1m PRIVATE
  $<$<CONFIG:Release>:-O3 -DNDEBUG>
  -Wall -Wextra -Wno-unused-parameter
)
