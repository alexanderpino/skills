#ifndef ENGINE_TEMPLATE_HANDLE_POOL_H
#define ENGINE_TEMPLATE_HANDLE_POOL_H
// =============================================================================
// handle_pool.h — generation + slot handles over a dense, packed pool
// (blueprints: core-memory-and-cpp23 for Handle<Tag>, world-ecs-and-lwc for the slot-table pattern)
//
// COPY TO: engine/memory/include/engine/memory/handle_pool.h
//   Green-field repos already have engine/core/include/engine/core/handle.h (sparse, fixed slots).
//   This pool is the dense variant: live values are packed contiguously, so iteration touches only
//   live data (resource tables, audio voices, physics bodies). Keep both; pick per use.
// INCLUDE AS: #include <engine/memory/handle_pool.h>
// TESTS GO TO: tests/unit/memory/handle_pool_test.cpp (labels: unit, degenerate)
//
// Why handles: a raw pointer or index into a pool dangles silently once the slot is reused. A
// Handle{index, generation} is checked on every resolve, so a stale reference becomes a
// HandleError::Stale value instead of a use-after-free. Handles replace std::shared_ptr for
// gameplay references (no atomic refcount ping-pong, trivially copyable, serialisable as ids).
//
// Invariants
//   - generation 0 is the null generation: a default Handle never resolves.
//   - a slot's generation increments on every release; a slot whose generation would wrap past
//     UINT32_MAX is RETIRED forever (never reused), so an ancient handle can never alias (ABA).
//   - LIFO free list (intrusive, in the slot table): the index sequence is a pure function of the
//     acquire/release sequence, so pools are replay-deterministic.
//   - dense order changes on release (swap-remove). Never serialize or replicate dense indices.
//   - no allocation after construction: storage is inline (Capacity is a compile-time budget).
// =============================================================================

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <type_traits>
#include <utility>
#include <version>

#ifndef ENGINE_TEMPLATE_EXPECTED_SHIM
#define ENGINE_TEMPLATE_EXPECTED_SHIM
#if __has_include(<engine/platform/expected.h>)
#include <engine/platform/expected.h>  // engine repo: always this one
#elif defined(__cpp_lib_expected) && __cpp_lib_expected >= 202211L
#include <expected>
namespace engine {
using std::expected;
using std::unexpected;
}  // namespace engine
#elif __has_include("expected_shim.h")
#include "expected_shim.h"  // stand-alone compile of the skill's template folder only
#else
#error "std::expected unavailable (clang < 19 with libstdc++ 13): build inside the engine repo, which provides <engine/platform/expected.h>"
#endif
#endif  // ENGINE_TEMPLATE_EXPECTED_SHIM

namespace engine::memory {

template <class Tag>
struct Handle {
  std::uint32_t index = 0;
  std::uint32_t generation = 0;  // 0 = null

  [[nodiscard]] constexpr bool is_null() const noexcept { return generation == 0; }
  [[nodiscard]] constexpr std::uint64_t packed() const noexcept {
    return (std::uint64_t{generation} << 32) | index;
  }
  [[nodiscard]] static constexpr Handle unpack(std::uint64_t v) noexcept {
    return Handle{static_cast<std::uint32_t>(v & 0xFFFF'FFFFu), static_cast<std::uint32_t>(v >> 32)};
  }
  friend constexpr bool operator==(Handle, Handle) noexcept = default;
};

enum class HandleError : std::uint8_t {
  Null,        // generation 0
  OutOfRange,  // index >= Capacity (corrupt or foreign handle)
  Stale,       // slot released (and possibly reused) since the handle was issued
  Full,        // no free slot (capacity is a budget: raise it in the profile, never grow at runtime)
};

[[nodiscard]] constexpr const char* to_string(HandleError e) noexcept {
  switch (e) {
    case HandleError::Null: return "Null";
    case HandleError::OutOfRange: return "OutOfRange";
    case HandleError::Stale: return "Stale";
    case HandleError::Full: return "Full";
  }
  return "Unknown";
}

template <class Tag, class T, std::uint32_t Capacity>
class HandlePool {
  static_assert(Capacity > 0, "HandlePool needs at least one slot");
  static_assert(Capacity < std::numeric_limits<std::uint32_t>::max(), "kNone must not be a valid index");
  static_assert(std::is_nothrow_move_constructible_v<T> && std::is_nothrow_move_assignable_v<T> &&
                    std::is_nothrow_default_constructible_v<T>,
                "values are swap-removed and reset with noexcept moves");

 public:
  using HandleType = Handle<Tag>;
  static constexpr std::uint32_t kNone = std::numeric_limits<std::uint32_t>::max();

  constexpr HandlePool() noexcept {
    for (std::uint32_t i = 0; i < Capacity; ++i) {
      slots_[i].generation = 1;
      slots_[i].dense = kNone;
      // Chain so that index 0 is handed out first.
      slots_[i].next_free = i + 1 < Capacity ? i + 1 : kNone;
    }
    free_head_ = 0;
  }

  [[nodiscard]] engine::expected<HandleType, HandleError> acquire(T value) noexcept {
    if (free_head_ == kNone) {
      return engine::unexpected(HandleError::Full);
    }
    const std::uint32_t index = free_head_;
    Slot& s = slots_[index];
    free_head_ = s.next_free;
    s.next_free = kNone;
    s.dense = live_;
    values_[live_] = std::move(value);
    dense_to_slot_[live_] = index;
    ++live_;
    return HandleType{index, s.generation};
  }

  [[nodiscard]] engine::expected<void, HandleError> release(HandleType h) noexcept {
    auto checked = check(h);
    if (!checked) {
      return engine::unexpected(checked.error());
    }
    Slot& s = slots_[h.index];
    const std::uint32_t hole = s.dense;
    const std::uint32_t last = live_ - 1;
    if (hole != last) {  // swap-remove: move the last live value into the hole
      values_[hole] = std::move(values_[last]);
      dense_to_slot_[hole] = dense_to_slot_[last];
      slots_[dense_to_slot_[hole]].dense = hole;
    }
    values_[last] = T{};
    --live_;
    s.dense = kNone;
    if (s.generation == std::numeric_limits<std::uint32_t>::max()) {
      s.generation = 0;  // retired: no future handle can collide with an old one
      ++retired_;
    } else {
      ++s.generation;
      s.next_free = free_head_;  // LIFO
      free_head_ = h.index;
    }
    return {};
  }

  [[nodiscard]] engine::expected<T*, HandleError> resolve(HandleType h) noexcept {
    auto checked = check(h);
    if (!checked) {
      return engine::unexpected(checked.error());
    }
    return &values_[slots_[h.index].dense];
  }
  [[nodiscard]] engine::expected<const T*, HandleError> resolve(HandleType h) const noexcept {
    auto checked = check(h);
    if (!checked) {
      return engine::unexpected(checked.error());
    }
    return &values_[slots_[h.index].dense];
  }

  [[nodiscard]] bool contains(HandleType h) const noexcept { return check(h).has_value(); }

  // Live values, packed. Order is deterministic but changes on release (swap-remove).
  [[nodiscard]] std::span<T> dense() noexcept { return std::span<T>(values_.data(), live_); }
  [[nodiscard]] std::span<const T> dense() const noexcept { return std::span<const T>(values_.data(), live_); }
  // Handle of the value at dense position i (for iteration that must report handles).
  [[nodiscard]] HandleType handle_at(std::uint32_t dense_index) const noexcept {
    if (dense_index >= live_) {
      return HandleType{};
    }
    const std::uint32_t slot = dense_to_slot_[dense_index];
    return HandleType{slot, slots_[slot].generation};
  }

  [[nodiscard]] std::uint32_t size() const noexcept { return live_; }
  [[nodiscard]] static constexpr std::uint32_t capacity() noexcept { return Capacity; }
  [[nodiscard]] std::uint32_t retired() const noexcept { return retired_; }

  // Test hook: force a slot's generation to exercise wrap-around retirement without 2^32 cycles.
  void debug_set_generation(std::uint32_t index, std::uint32_t generation) noexcept {
    if (index < Capacity && generation != 0) {
      slots_[index].generation = generation;
    }
  }

 private:
  struct Slot {
    std::uint32_t generation;  // 0 = retired
    std::uint32_t dense;       // kNone when free
    std::uint32_t next_free;   // intrusive LIFO free list, kNone terminates
  };

  [[nodiscard]] engine::expected<void, HandleError> check(HandleType h) const noexcept {
    if (h.is_null()) {
      return engine::unexpected(HandleError::Null);
    }
    if (h.index >= Capacity) {
      return engine::unexpected(HandleError::OutOfRange);
    }
    const Slot& s = slots_[h.index];
    if (s.generation != h.generation || s.dense == kNone) {
      return engine::unexpected(HandleError::Stale);
    }
    return {};
  }

  std::array<Slot, Capacity> slots_{};
  std::array<T, Capacity> values_{};
  std::array<std::uint32_t, Capacity> dense_to_slot_{};
  std::uint32_t free_head_ = kNone;
  std::uint32_t live_ = 0;
  std::uint32_t retired_ = 0;
};

static_assert(sizeof(Handle<struct HandlePoolSelfTestTag>) == 8);
static_assert(std::is_trivially_copyable_v<Handle<struct HandlePoolSelfTestTag>>);
static_assert(Handle<struct HandlePoolSelfTestTag>::unpack(Handle<struct HandlePoolSelfTestTag>{7, 9}.packed()) ==
              Handle<struct HandlePoolSelfTestTag>{7, 9});

}  // namespace engine::memory

#endif  // ENGINE_TEMPLATE_HANDLE_POOL_H
