# Minimal project that exercises cmake/EngineLayering.cmake without compiling anything.
cmake_minimum_required(VERSION 3.28)
project(layering_fixture LANGUAGES NONE)
option(FIXTURE_UPWARD_LINK "Make the rank-1 target link the rank-2 target" ON)
include("${CMAKE_CURRENT_LIST_DIR}/../../../cmake/EngineLayering.cmake")

add_library(fixture_pal INTERFACE)
add_library(fixture_core INTERFACE)
add_library(fixture_core_peer INTERFACE)
add_library(fixture_systems INTERFACE)
engine_add_layer(fixture_pal RANK 0)
engine_add_layer(fixture_core RANK 1)
engine_add_layer(fixture_core_peer RANK 1)
engine_add_layer(fixture_systems RANK 2)

target_link_libraries(fixture_core INTERFACE fixture_pal fixture_core_peer)  # lower and equal: allowed
target_link_libraries(fixture_systems INTERFACE fixture_core)
if(FIXTURE_UPWARD_LINK)
  target_link_libraries(fixture_core INTERFACE $<LINK_ONLY:fixture_systems>)  # upward: must fail
endif()

engine_validate_layering()
