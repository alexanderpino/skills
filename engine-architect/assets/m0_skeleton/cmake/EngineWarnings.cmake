# Warning and floating-point policy. Applied to every target the engine owns via
# engine_configure_target() in the top-level CMakeLists.txt.
include_guard(GLOBAL)

# engine_set_warnings(<target>)
# The flag set catches the defect classes that cost the most in engines: silent narrowing
# (-Wconversion/-Wsign-conversion), shadowed members, accidental double math in float code
# (-Wdouble-promotion), deleting through a base without a virtual destructor, and fallthrough.
function(engine_set_warnings target)
  if(MSVC)
    target_compile_options(${target} PRIVATE /W4 /permissive- /utf-8 /Zc:__cplusplus /Zc:preprocessor)
    # fopen/strerror are the portable C API; the _s variants do not exist on other platforms.
    target_compile_definitions(${target} PRIVATE _CRT_SECURE_NO_WARNINGS)
    if(ENGINE_WARNINGS_AS_ERRORS)
      target_compile_options(${target} PRIVATE /WX)
    endif()
  elseif(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(${target} PRIVATE
      -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion -Wold-style-cast
      -Wnon-virtual-dtor -Woverloaded-virtual -Wnull-dereference -Wdouble-promotion
      -Wformat=2 -Wimplicit-fallthrough)
    if(ENGINE_WARNINGS_AS_ERRORS)
      target_compile_options(${target} PRIVATE -Werror)
    endif()
  else()
    message(WARNING "engine_set_warnings: unknown compiler '${CMAKE_CXX_COMPILER_ID}', no warning flags applied")
  endif()
endfunction()

# engine_set_determinism(<target>)
# Replays, lockstep and the CPU reference renderer compare bits, not tolerances. Fused
# multiply-add contraction changes rounding depending on the compiler's mood and target ISA,
# and fast-math reorders reductions and flushes NaN handling, so both are forbidden.
# Never add -ffast-math (or /fp:fast) anywhere in this tree; scripts/verify.py does not
# second-guess flags, so this file is the single point of truth.
function(engine_set_determinism target)
  if(MSVC)
    target_compile_options(${target} PRIVATE /fp:strict)
  elseif(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(${target} PRIVATE -ffp-contract=off -fno-fast-math)
  endif()
endfunction()
