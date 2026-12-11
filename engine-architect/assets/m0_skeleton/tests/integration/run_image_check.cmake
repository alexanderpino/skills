# Image checks against goldens with verify_image_diff.
#   MODE=visual : APP capture after 60 frames vs GOLDEN, SSIM >= SSIM_MIN
#   MODE=stereo : APP --xr null stereo capture vs GOLDEN_LEFT/GOLDEN_RIGHT, and the eyes must differ
# Required: -DAPP -DDIFF -DOUT_DIR -DMODE (+ goldens and -DSSIM_MIN)
file(MAKE_DIRECTORY "${OUT_DIR}")
function(check_ok rc what out err)
  if(NOT rc STREQUAL "0")
    message(FATAL_ERROR "${what} failed (${rc}):\n${out}\n${err}")
  endif()
endfunction()

if(MODE STREQUAL "visual")
  execute_process(COMMAND "${APP}" --headless --frames 60 --capture "${OUT_DIR}/frame.ppm"
                  RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
  check_ok("${rc}" "capture" "${out}" "${err}")
  execute_process(COMMAND "${DIFF}" "${GOLDEN}" "${OUT_DIR}/frame.ppm" --ssim-min ${SSIM_MIN}
                  RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
  check_ok("${rc}" "verify_image_diff vs ${GOLDEN}" "${out}" "${err}")
elseif(MODE STREQUAL "stereo")
  execute_process(COMMAND "${APP}" --headless --xr null --frames 60 --capture-stereo
                          "${OUT_DIR}/left.ppm" "${OUT_DIR}/right.ppm"
                  RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
  check_ok("${rc}" "stereo capture" "${out}" "${err}")
  foreach(eye left right)
    string(TOUPPER "${eye}" EYE)
    execute_process(COMMAND "${DIFF}" "${GOLDEN_${EYE}}" "${OUT_DIR}/${eye}.ppm" --ssim-min ${SSIM_MIN}
                    RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
    check_ok("${rc}" "verify_image_diff ${eye} eye" "${out}" "${err}")
  endforeach()
  execute_process(COMMAND "${DIFF}" "${OUT_DIR}/left.ppm" "${OUT_DIR}/right.ppm" --expect-differ
                  RESULT_VARIABLE rc OUTPUT_VARIABLE out ERROR_VARIABLE err)
  check_ok("${rc}" "eyes must differ (disparity > 0)" "${out}" "${err}")
else()
  message(FATAL_ERROR "MODE must be visual or stereo")
endif()
message(STATUS "${MODE} image check passed")
