#pragma once
// Three assertion tiers, three audiences:
//   DEV_ASSERT   impossible states. Dev builds: handler, then debug_break(). Ship builds
//                (ENGINE_CONFIG_DEV == 0): compiled out, but the expression is still parsed and
//                type-checked inside an unevaluated sizeof, so a stale assert breaks the ship
//                build instead of rotting. Never put side effects in the condition.
//   SHIP_ASSERT  recoverable invariant breach seen in the field. Always on: handler + telemetry
//                counter, then execution CONTINUES. It is telemetry, not control flow: validate
//                untrusted input with an explicit branch that returns an Error.
//   FATAL_ASSERT unrecoverable corruption (allocator double free, save-data damage). Always on:
//                handler, then pal::fatal_abort(). Never returns.
// The handler is replaceable (tests count, shipping builds forward to crash telemetry).

#include <cstdint>

#include <engine/core/macros.h>

namespace engine::core {

enum class AssertTier : std::uint8_t { Dev, Ship, Fatal };

struct AssertInfo {
  AssertTier tier;
  const char* expression;
  const char* message;
  const char* file;
  int line;
};

using AssertHandler = void (*)(const AssertInfo&) noexcept;

// Installs `handler` (nullptr restores the default stderr handler); returns the previous one.
AssertHandler set_assert_handler(AssertHandler handler) noexcept;
void default_assert_handler(const AssertInfo& info) noexcept;

// Process-wide telemetry counters (thread-safe), incremented before the handler runs.
[[nodiscard]] std::uint64_t assert_count(AssertTier tier) noexcept;
void reset_assert_counts() noexcept;

// DEV_ASSERT traps into the debugger by default; tests that provoke dev asserts on purpose
// switch this off and count instead.
void set_dev_assert_break(bool enabled) noexcept;

namespace detail {
void report_dev_assert(const char* expr, const char* msg, const char* file, int line) noexcept;
void report_ship_assert(const char* expr, const char* msg, const char* file, int line) noexcept;
[[noreturn]] void report_fatal_assert(const char* expr, const char* msg, const char* file, int line) noexcept;
}  // namespace detail

}  // namespace engine::core

#if ENGINE_CONFIG_DEV
#define DEV_ASSERT(cond, msg)                                                       \
  do {                                                                              \
    if (!(cond)) [[unlikely]] {                                                     \
      ::engine::core::detail::report_dev_assert(#cond, (msg), __FILE__, __LINE__); \
    }                                                                               \
  } while (false)
#else
#define DEV_ASSERT(cond, msg) static_cast<void>(sizeof(static_cast<bool>(cond)) + sizeof(msg))
#endif

#define SHIP_ASSERT(cond, msg)                                                       \
  do {                                                                               \
    if (!(cond)) [[unlikely]] {                                                      \
      ::engine::core::detail::report_ship_assert(#cond, (msg), __FILE__, __LINE__); \
    }                                                                                \
  } while (false)

#define FATAL_ASSERT(cond, msg)                                                       \
  do {                                                                                \
    if (!(cond)) [[unlikely]] {                                                       \
      ::engine::core::detail::report_fatal_assert(#cond, (msg), __FILE__, __LINE__); \
    }                                                                                 \
  } while (false)
