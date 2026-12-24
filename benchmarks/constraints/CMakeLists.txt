cmake_minimum_required(VERSION 3.18)
project(vegam_constraint_benchmark LANGUAGES CXX)

set(VEGAM_SOURCE_DIR "" CACHE PATH "vegam checkout to measure instead of an installed package")
if(VEGAM_SOURCE_DIR)
  add_subdirectory("${VEGAM_SOURCE_DIR}" vegam EXCLUDE_FROM_ALL)
else()
  find_package(vegam CONFIG REQUIRED)
endif()

add_executable(constraint_scaling constraint_scaling.cpp)
target_include_directories(constraint_scaling PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/../../ext")
target_link_libraries(constraint_scaling PRIVATE vegam::vegam)
