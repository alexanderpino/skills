# Sanitizer wiring driven by the ENGINE_SANITIZE cache variable:
#   ENGINE_SANITIZE=address,undefined   (preset asan)
#   ENGINE_SANITIZE=thread              (preset tsan)
# ASAN and TSAN cannot share one binary, so they are separate presets and build trees.
include_guard(GLOBAL)

function(engine_enable_sanitizers target)
  if(ENGINE_SANITIZE STREQUAL "")
    return()
  endif()
  string(REPLACE "," ";" _sanitizers "${ENGINE_SANITIZE}")
  foreach(_s IN LISTS _sanitizers)
    if(NOT _s MATCHES "^(address|undefined|thread)$")
      message(FATAL_ERROR "ENGINE_SANITIZE: unsupported sanitizer '${_s}' (use address,undefined or thread)")
    endif()
  endforeach()
  if("thread" IN_LIST _sanitizers AND "address" IN_LIST _sanitizers)
    message(FATAL_ERROR "ENGINE_SANITIZE: thread and address sanitizers cannot be combined in one build")
  endif()

  if(MSVC)
    if(NOT _sanitizers STREQUAL "address")
      message(FATAL_ERROR "ENGINE_SANITIZE: MSVC supports only 'address'; run UBSAN/TSAN on a Clang or GCC host")
    endif()
    target_compile_options(${target} PRIVATE /fsanitize=address /Zi)
    return()
  endif()

  # -fno-omit-frame-pointer keeps sanitizer stack traces usable in optimised builds.
  # -fno-sanitize-recover=all turns every UBSAN finding into a process failure: a report that
  # only prints is a report CI never sees.
  set(_flags "-fsanitize=${ENGINE_SANITIZE}" -fno-omit-frame-pointer)
  if(NOT "thread" IN_LIST _sanitizers)
    list(APPEND _flags -fno-sanitize-recover=all)
  endif()
  target_compile_options(${target} PRIVATE ${_flags})
  target_link_options(${target} PRIVATE "-fsanitize=${ENGINE_SANITIZE}")
endfunction()
