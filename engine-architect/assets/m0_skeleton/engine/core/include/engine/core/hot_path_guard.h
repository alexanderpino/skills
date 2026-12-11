#pragma once
// HOT_PATH_SCOPE(): marks code that must not touch the general-purpose heap (per-frame
// simulation, extraction, render submission). With ENGINE_HOT_PATH_GUARD=1, engine_core replaces
// every global operator new/delete overload and counts allocations made while the calling
// thread is inside a hot-path scope. The count is the evidence; the gate fails on > 0.
//
// The guard is OFF in the asan/tsan presets on purpose: the sanitizers interpose operator new
// themselves to detect new/delete mismatches, and a second interposer would blind them.

#include <cstdint>

#include <engine/core/macros.h>

namespace engine::core {

inline constexpr bool kHotPathGuardEnabled = ENGINE_HOT_PATH_GUARD != 0;

class HotPathScope {
 public:
  HotPathScope() noexcept;
  ~HotPathScope();
  HotPathScope(const HotPathScope&) = delete;
  HotPathScope& operator=(const HotPathScope&) = delete;
  HotPathScope(HotPathScope&&) = delete;
  HotPathScope& operator=(HotPathScope&&) = delete;
};

// Nesting depth of HOT_PATH_SCOPE on the calling thread.
[[nodiscard]] std::uint32_t hot_path_depth() noexcept;
// Process-wide count of global operator new calls made inside a hot-path scope (any thread).
// Always 0 when the guard is compiled out.
[[nodiscard]] std::uint64_t hot_path_violations() noexcept;
void reset_hot_path_violations() noexcept;
// When true, the first violation calls pal::fatal_abort (useful under a debugger). Default false
// so tests and the gate runner can count and report instead of dying.
void set_hot_path_fatal(bool fatal) noexcept;

}  // namespace engine::core

#define HOT_PATH_SCOPE() const ::engine::core::HotPathScope ENGINE_CONCAT(engine_hot_path_scope_, __LINE__)
