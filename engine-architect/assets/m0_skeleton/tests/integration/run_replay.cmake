# Replay determinism: same seed + same input script twice -> identical STATE_HASH; a different
# seed -> a different hash (proves the hash actually depends on the simulation).
#   cmake -DAPP=<engine_app> -DSCRIPT=<smoke.input> [-DHASH_FILE=<smoke.hash>] -P run_replay.cmake
function(run_app seed out_var)
  execute_process(
    COMMAND "${APP}" --headless --frames 600 --seed ${seed} --input-script "${SCRIPT}" --print-hash
    RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
  if(NOT rc STREQUAL "0")
    message(FATAL_ERROR "engine_app failed (${rc}):\n${out}\n${err}")
  endif()
  string(REGEX MATCH "STATE_HASH ([0-9a-f]+)" m "${out}")
  if(NOT m)
    message(FATAL_ERROR "no STATE_HASH in output:\n${out}")
  endif()
  set(${out_var} "${CMAKE_MATCH_1}" PARENT_SCOPE)
endfunction()

run_app(1234 first)
run_app(1234 second)
run_app(4321 other)
if(NOT first STREQUAL second)
  message(FATAL_ERROR "replay is not deterministic: ${first} vs ${second}")
endif()
if(first STREQUAL other)
  message(FATAL_ERROR "different seeds produced the same hash ${first}: hash ignores the simulation")
endif()
if(DEFINED HASH_FILE AND EXISTS "${HASH_FILE}")
  file(READ "${HASH_FILE}" expected)
  string(STRIP "${expected}" expected)
  if(NOT first STREQUAL expected)
    message(FATAL_ERROR "hash ${first} differs from blessed ${HASH_FILE} (${expected}); if the change is intended run: python3 scripts/verify.py --milestone <ID> --gates replay --bless replay")
  endif()
endif()
message(STATUS "replay deterministic: ${first}")
