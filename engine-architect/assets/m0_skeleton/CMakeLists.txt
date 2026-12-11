# M0 walking skeleton. Zero third-party dependencies so the first build is hermetic:
# a fresh clone configures and builds with only a C++23 compiler, CMake >= 3.28 and Ninja.
cmake_minimum_required(VERSION 3.28)
project(__ENGINE_NAME__ VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
# GNU extensions change overload resolution and literal types between compilers; the
# determinism contract (bit-identical CPU reference images, replay hashes) needs ISO mode.
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
# Predictable artifact paths: scripts/verify.py looks for build/<preset>/bin/<exe>.
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")

option(ENGINE_WARNINGS_AS_ERRORS "Turn every compiler warning into an error (ci preset)" OFF)
option(ENGINE_HOT_PATH_GUARD "Count global operator new calls made inside HOT_PATH_SCOPE" ON)
option(ENGINE_LARGE_WORLD "Store simulation positions as double (large_world_64bit profiles)" OFF)
option(ENGINE_PROFILE "Record PROFILE_SCOPE zones into the in-engine ring buffer" OFF)
option(ENGINE_TRACY "Forward PROFILE_SCOPE to Tracy (requires Tracy from M1 onwards)" OFF)
option(ENGINE_BUILD_TESTS "Build tests and register them with CTest" ON)
option(ENGINE_BUILD_TOOLS "Build validators under tools/" ON)
set(ENGINE_SANITIZE "" CACHE STRING "Sanitizer set: empty, address,undefined or thread")

list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/cmake")
include(EngineWarnings)
include(EngineSanitizers)
include(EngineLayering)

if(ENGINE_TRACY)
  message(FATAL_ERROR "ENGINE_TRACY=ON needs Tracy as a dependency; add it to vcpkg.json at M1 first.")
endif()

# One place that applies the engine-wide compile policy to any target we own
# (engine layers, the app, tests and tools alike).
function(engine_configure_target target)
  engine_set_warnings(${target})
  engine_set_determinism(${target})
  engine_enable_sanitizers(${target})
endfunction()

# Build-configuration switches are compile definitions with explicit 0/1 values so code can
# use `#if ENGINE_X` and `if constexpr`, and a missing definition is a hard error, not a silent 0.
add_library(engine_config INTERFACE)
target_compile_features(engine_config INTERFACE cxx_std_23)
target_compile_definitions(engine_config INTERFACE
  ENGINE_CONFIG_DEV=$<IF:$<CONFIG:Release>,0,1>
  ENGINE_HOT_PATH_GUARD=$<BOOL:${ENGINE_HOT_PATH_GUARD}>
  ENGINE_LARGE_WORLD=$<BOOL:${ENGINE_LARGE_WORLD}>
  ENGINE_PROFILE=$<BOOL:${ENGINE_PROFILE}>
  ENGINE_TRACY=$<BOOL:${ENGINE_TRACY}>)

add_subdirectory(engine)
add_subdirectory(game)

if(ENGINE_BUILD_TOOLS)
  add_subdirectory(tools)
endif()

if(ENGINE_BUILD_TESTS)
  if(NOT ENGINE_BUILD_TOOLS)
    message(FATAL_ERROR "ENGINE_BUILD_TESTS=ON needs ENGINE_BUILD_TOOLS=ON (image tests use verify_image_diff)")
  endif()
  enable_testing()
  add_subdirectory(tests)
endif()

# Must run last: it inspects the link graph of every target registered with engine_add_layer().
engine_validate_layering()
