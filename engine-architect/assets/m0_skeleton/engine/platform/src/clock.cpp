#include <engine/platform/clock.h>

#include <chrono>

namespace engine::pal {

std::uint64_t now_ns() noexcept {
  // steady_clock is monotonic on every supported OS (QueryPerformanceCounter, CLOCK_MONOTONIC,
  // mach_absolute_time); the cast keeps the unsigned contract the input system relies on.
  const auto since_epoch = std::chrono::steady_clock::now().time_since_epoch();
  const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(since_epoch).count();
  return ns < 0 ? 0u : static_cast<std::uint64_t>(ns);
}

}  // namespace engine::pal
