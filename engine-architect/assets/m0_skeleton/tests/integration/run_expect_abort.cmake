# cmake -DPROBE=<exe> -DEXPECT=<substring> -P run_expect_abort.cmake
# Passes only when PROBE exits abnormally (non-zero or signal) and stderr contains EXPECT.
execute_process(COMMAND "${PROBE}" RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
if(rc STREQUAL "0")
  message(FATAL_ERROR "probe exited 0: FATAL_ASSERT did not abort\nstdout: ${out}\nstderr: ${err}")
endif()
string(FIND "${err}" "${EXPECT}" pos)
if(pos EQUAL -1)
  message(FATAL_ERROR "probe died (${rc}) but stderr lacks '${EXPECT}':\n${err}")
endif()
message(STATUS "probe aborted as required (${rc})")
