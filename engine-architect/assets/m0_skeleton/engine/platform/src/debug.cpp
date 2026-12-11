#include <engine/platform/debug.h>
#include <engine/platform/platform.h>

#include <cstdio>
#include <cstdlib>

#if ENGINE_PAL_OS_WINDOWS
#include <intrin.h>
#else
#include <csignal>
#endif

namespace engine::pal {

void debug_break() noexcept {
#if ENGINE_PAL_OS_WINDOWS
  __debugbreak();
#else
  (void)std::raise(SIGTRAP);
#endif
}

void write_stderr(const char* message) noexcept {
  if (message != nullptr) {
    (void)std::fputs(message, stderr);
    (void)std::fflush(stderr);
  }
}

void fatal_abort(const char* message) noexcept {
  write_stderr("FATAL: ");
  write_stderr(message != nullptr ? message : "(no message)");
  write_stderr("\n");
  std::abort();
}

}  // namespace engine::pal
