# Engine layers. Each target lists its sources explicitly (no GLOB: adding a file is a reviewed
# change and CMake reconfigures deterministically). Ranks are enforced by engine_validate_layering().

# ---- rank 0: platform abstraction layer (the only place for OS/compiler/arch #if) ----------
add_library(engine_pal STATIC
  platform/src/clock.cpp
  platform/src/debug.cpp
  platform/src/file.cpp
  platform/src/memory.cpp
  platform/src/window.cpp)
target_include_directories(engine_pal PUBLIC platform/include)
target_link_libraries(engine_pal PUBLIC engine_config)
engine_configure_target(engine_pal)
engine_add_layer(engine_pal RANK 0)

# ---- rank 1: core (errors, asserts, handles, allocators, hashing, RNG, profiling) ----------
add_library(engine_core STATIC
  core/src/assert.cpp
  core/src/hot_path_guard.cpp
  core/src/profile.cpp)
target_include_directories(engine_core PUBLIC core/include)
target_link_libraries(engine_core PUBLIC engine_pal)
engine_configure_target(engine_core)
engine_add_layer(engine_core RANK 1)

# ---- rank 2: systems behind seams (input, renderer, audio, xr) -----------------------------
add_library(engine_systems STATIC
  input/src/input.cpp
  renderer/src/renderer.cpp
  audio/src/audio.cpp
  xr/src/xr.cpp)
target_include_directories(engine_systems PUBLIC
  input/include
  renderer/include
  audio/include
  xr/include)
target_link_libraries(engine_systems PUBLIC engine_core)
engine_configure_target(engine_systems)
engine_add_layer(engine_systems RANK 2)

# ---- rank 3: world (entity storage, large-world coordinates, fixed step, extraction) -------
add_library(engine_world STATIC
  ecs/src/world.cpp
  sim/src/fixed_timestep.cpp
  sim/src/extraction.cpp)
target_include_directories(engine_world PUBLIC ecs/include sim/include)
target_link_libraries(engine_world PUBLIC engine_systems)
engine_configure_target(engine_world)
engine_add_layer(engine_world RANK 3)
