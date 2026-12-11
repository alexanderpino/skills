# Proves engine_validate_layering() bites: configuring the fixture with an upward link MUST fail
# with the layering message, and the same fixture without it MUST configure cleanly (so the
# failure is caused by the guard, not by a broken fixture).
#   cmake -DFIXTURE=<dir> -DWORK=<dir> -P run_layering_fixture.cmake
file(REMOVE_RECURSE "${WORK}")
execute_process(
  COMMAND "${CMAKE_COMMAND}" -S "${FIXTURE}" -B "${WORK}/bad" -DFIXTURE_UPWARD_LINK=ON
  RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
if(rc STREQUAL "0")
  message(FATAL_ERROR "fixture with an upward link configured successfully: the layering guard did not fire")
endif()
string(FIND "${err}" "engine layering violation" pos)
if(pos EQUAL -1)
  message(FATAL_ERROR "fixture failed for another reason:\n${err}")
endif()
execute_process(
  COMMAND "${CMAKE_COMMAND}" -S "${FIXTURE}" -B "${WORK}/good" -DFIXTURE_UPWARD_LINK=OFF
  RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
if(NOT rc STREQUAL "0")
  message(FATAL_ERROR "fixture without an upward link failed to configure:\n${err}")
endif()
message(STATUS "layering guard rejects upward links and accepts equal/lower ranks")
