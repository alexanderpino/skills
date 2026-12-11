#pragma once
// Monotonic nanosecond clock. Raw input events are stamped with now_ns() at the moment the OS
// delivers them (not when the game polls), so InputSystem::sample() can consume exactly the
// events that happened before each simulation tick. Wall-clock time is never used for this:
// it jumps on NTP corrections and DST.

#include <cstdint>

namespace engine::pal {

// Nanoseconds since an unspecified, process-stable epoch. Never decreases.
[[nodiscard]] std::uint64_t now_ns() noexcept;

}  // namespace engine::pal
