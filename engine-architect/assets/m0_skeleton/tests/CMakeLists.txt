# Test registration. Every test executable gets one CTest entry per label prefix it contains;
# the harness fails an entry that selects zero test cases, so a label can never pass vacuously.
#   labels: unit, degenerate, integration, replay, image, threading

function(engine_add_test_exe name)
  cmake_parse_arguments(PARSE_ARGV 1 ARG "" "" "SOURCES;LIBS;PREFIXES;INCLUDES")
  add_executable(${name} ${ARG_SOURCES})
  target_link_libraries(${name} PRIVATE ${ARG_LIBS})
  target_include_directories(${name} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/harness" ${ARG_INCLUDES})
  target_compile_features(${name} PRIVATE cxx_std_23)
  engine_configure_target(${name})
  foreach(prefix IN LISTS ARG_PREFIXES)
    add_test(NAME ${name}.${prefix} COMMAND ${name} --prefix ${prefix}/)
    set_tests_properties(${name}.${prefix} PROPERTIES LABELS ${prefix} WORKING_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}")
  endforeach()
endfunction()

engine_add_test_exe(test_platform SOURCES unit/test_platform.cpp LIBS engine_pal PREFIXES unit degenerate)
engine_add_test_exe(test_core SOURCES unit/test_core.cpp LIBS engine_core PREFIXES unit degenerate)
engine_add_test_exe(test_systems SOURCES unit/test_systems.cpp LIBS engine_systems PREFIXES unit degenerate)
engine_add_test_exe(test_world SOURCES unit/test_world.cpp LIBS engine_world PREFIXES unit degenerate)
find_package(Threads REQUIRED)
engine_add_test_exe(test_threading SOURCES unit/test_threading.cpp LIBS engine_core PREFIXES threading)
target_link_libraries(test_threading PRIVATE Threads::Threads)
engine_add_test_exe(test_image_diff SOURCES unit/test_image_diff.cpp
  INCLUDES "${PROJECT_SOURCE_DIR}/tools/validators/verify_image_diff" PREFIXES unit degenerate)

# ---- integration ---------------------------------------------------------------------------------
add_executable(fatal_assert_probe integration/fatal_assert_probe.cpp)
target_link_libraries(fatal_assert_probe PRIVATE engine_core)
engine_configure_target(fatal_assert_probe)
add_test(NAME integration.fatal_assert_aborts
  COMMAND ${CMAKE_COMMAND} -DPROBE=$<TARGET_FILE:fatal_assert_probe>
          "-DEXPECT=fatal-probe: unrecoverable state detected"
          -P "${CMAKE_CURRENT_SOURCE_DIR}/integration/run_expect_abort.cmake")
set_tests_properties(integration.fatal_assert_aborts PROPERTIES LABELS integration)

add_test(NAME integration.replay_determinism
  COMMAND ${CMAKE_COMMAND} -DAPP=$<TARGET_FILE:engine_app>
          "-DSCRIPT=${CMAKE_CURRENT_SOURCE_DIR}/replays/smoke.input"
          "-DHASH_FILE=${CMAKE_CURRENT_SOURCE_DIR}/replays/smoke.hash"
          -P "${CMAKE_CURRENT_SOURCE_DIR}/integration/run_replay.cmake")
set_tests_properties(integration.replay_determinism PROPERTIES LABELS "integration;replay")

# Image thresholds live in tests/golden/thresholds.json (also read by scripts/verify.py).
file(READ "${CMAKE_CURRENT_SOURCE_DIR}/golden/thresholds.json" _thresholds)
string(JSON ENGINE_VISUAL_SSIM_MIN GET "${_thresholds}" visual ssim_min)
string(JSON ENGINE_STEREO_SSIM_MIN GET "${_thresholds}" xr_stereo ssim_min)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/golden/thresholds.json")

add_test(NAME integration.visual_golden
  COMMAND ${CMAKE_COMMAND} -DMODE=visual -DAPP=$<TARGET_FILE:engine_app> -DDIFF=$<TARGET_FILE:verify_image_diff>
          "-DOUT_DIR=${CMAKE_CURRENT_BINARY_DIR}/capture/visual"
          "-DGOLDEN=${CMAKE_CURRENT_SOURCE_DIR}/golden/m0_reference.ppm" -DSSIM_MIN=${ENGINE_VISUAL_SSIM_MIN}
          -P "${CMAKE_CURRENT_SOURCE_DIR}/integration/run_image_check.cmake")
set_tests_properties(integration.visual_golden PROPERTIES LABELS "integration;image")

add_test(NAME integration.stereo_golden
  COMMAND ${CMAKE_COMMAND} -DMODE=stereo -DAPP=$<TARGET_FILE:engine_app> -DDIFF=$<TARGET_FILE:verify_image_diff>
          "-DOUT_DIR=${CMAKE_CURRENT_BINARY_DIR}/capture/stereo"
          "-DGOLDEN_LEFT=${CMAKE_CURRENT_SOURCE_DIR}/golden/m0_left.ppm"
          "-DGOLDEN_RIGHT=${CMAKE_CURRENT_SOURCE_DIR}/golden/m0_right.ppm" -DSSIM_MIN=${ENGINE_STEREO_SSIM_MIN}
          -P "${CMAKE_CURRENT_SOURCE_DIR}/integration/run_image_check.cmake")
set_tests_properties(integration.stereo_golden PROPERTIES LABELS "integration;image")

add_test(NAME integration.layering_guard_bites
  COMMAND ${CMAKE_COMMAND} "-DFIXTURE=${CMAKE_CURRENT_SOURCE_DIR}/integration/layering_fixture"
          "-DWORK=${CMAKE_CURRENT_BINARY_DIR}/layering_fixture"
          -P "${CMAKE_CURRENT_SOURCE_DIR}/integration/run_layering_fixture.cmake")
set_tests_properties(integration.layering_guard_bites PROPERTIES LABELS integration)

# ---- Python tooling (stdlib only) ------------------------------------------------------------------
find_package(Python3 3.9 COMPONENTS Interpreter)
if(Python3_Interpreter_FOUND)
  set(_tools "${PROJECT_SOURCE_DIR}/tools")
  add_test(NAME integration.layering_lint
    COMMAND "${Python3_EXECUTABLE}" "${_tools}/validators/layering_lint.py" --root "${PROJECT_SOURCE_DIR}" --json)
  add_test(NAME integration.layering_lint_selftest
    COMMAND "${Python3_EXECUTABLE}" "${_tools}/validators/layering_lint.py" --selftest)
  add_test(NAME integration.asset_lint_selftest
    COMMAND "${Python3_EXECUTABLE}" "${_tools}/validators/asset_lint.py" --selftest)
  add_test(NAME integration.procedural_assets_lint_clean
    COMMAND "${Python3_EXECUTABLE}" "${_tools}/asset-pipeline/procedural_assets.py"
            --out "${CMAKE_CURRENT_BINARY_DIR}/procedural" --lint-with "${_tools}/validators/asset_lint.py"
            --verify-deterministic)
  add_test(NAME integration.verify_selftest
    COMMAND "${Python3_EXECUTABLE}" "${PROJECT_SOURCE_DIR}/scripts/verify.py" --selftest)
  set_tests_properties(integration.layering_lint integration.layering_lint_selftest integration.asset_lint_selftest
                       integration.procedural_assets_lint_clean integration.verify_selftest
                       PROPERTIES LABELS integration)
else()
  # Never a silent skip: the missing interpreter shows up as a failing test with the reason.
  add_test(NAME integration.python_tools_unavailable
    COMMAND ${CMAKE_COMMAND} -E echo "python3 >= 3.9 not found: tooling tests cannot run")
  set_tests_properties(integration.python_tools_unavailable PROPERTIES LABELS integration WILL_FAIL TRUE)
endif()
