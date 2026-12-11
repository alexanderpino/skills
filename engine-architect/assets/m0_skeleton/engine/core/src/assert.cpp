#include <engine/core/assert.h>

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdio>

#include <engine/platform/debug.h>

namespace engine::core {
namespace {

constinit std::atomic<AssertHandler> g_handler{nullptr};
constinit std::atomic<bool> g_dev_break{true};
constinit std::array<std::atomic<std::uint64_t>, 3> g_counts{};

const char* tier_name(AssertTier tier) noexcept {
  switch (tier) {
    case AssertTier::Dev: return "DEV_ASSERT";
    case AssertTier::Ship: return "SHIP_ASSERT";
    case AssertTier::Fatal: return "FATAL_ASSERT";
  }
  return "ASSERT";
}

void dispatch(const AssertInfo& info) noexcept {
  g_counts[static_cast<std::size_t>(info.tier)].fetch_add(1, std::memory_order_relaxed);
  AssertHandler handler = g_handler.load(std::memory_order_acquire);
  (handler != nullptr ? handler : &default_assert_handler)(info);
}

}  // namespace

void default_assert_handler(const AssertInfo& info) noexcept {
  // fprintf to unbuffered stderr does not allocate; safe inside hot paths and OOM handling.
  (void)std::fprintf(stderr, "%s:%d: %s(%s) failed: %s\n", info.file != nullptr ? info.file : "?", info.line,
                     tier_name(info.tier), info.expression != nullptr ? info.expression : "?",
                     info.message != nullptr ? info.message : "");
  (void)std::fflush(stderr);
}

AssertHandler set_assert_handler(AssertHandler handler) noexcept {
  return g_handler.exchange(handler, std::memory_order_acq_rel);
}

std::uint64_t assert_count(AssertTier tier) noexcept {
  const auto i = static_cast<std::size_t>(tier);
  return i < g_counts.size() ? g_counts[i].load(std::memory_order_relaxed) : 0u;
}

void reset_assert_counts() noexcept {
  for (auto& c : g_counts) {
    c.store(0, std::memory_order_relaxed);
  }
}

void set_dev_assert_break(bool enabled) noexcept { g_dev_break.store(enabled, std::memory_order_relaxed); }

namespace detail {

void report_dev_assert(const char* expr, const char* msg, const char* file, int line) noexcept {
  dispatch(AssertInfo{AssertTier::Dev, expr, msg, file, line});
  if (g_dev_break.load(std::memory_order_relaxed)) {
    pal::debug_break();
  }
}

void report_ship_assert(const char* expr, const char* msg, const char* file, int line) noexcept {
  dispatch(AssertInfo{AssertTier::Ship, expr, msg, file, line});
}

void report_fatal_assert(const char* expr, const char* msg, const char* file, int line) noexcept {
  dispatch(AssertInfo{AssertTier::Fatal, expr, msg, file, line});
  pal::fatal_abort(msg);
}

}  // namespace detail
}  // namespace engine::core
