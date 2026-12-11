#pragma once
// Generational handles: the engine's only long-lived reference type. A raw pointer into a pool
// dangles silently after the slot is reused; a Handle{index, generation} is checked on every
// resolve, so a stale reference becomes a StaleHandle error instead of use-after-free.

#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <type_traits>

#include <engine/core/result.h>

namespace engine::core {

template <class Tag>
struct Handle {
  std::uint32_t index = 0;
  std::uint32_t generation = 0;  // 0 is the null generation: a default Handle never resolves

  [[nodiscard]] constexpr bool is_null() const noexcept { return generation == 0; }
  friend constexpr bool operator==(Handle, Handle) noexcept = default;
};

// Fixed-capacity slot pool. No allocation after construction (storage is inline), LIFO free
// list so the index sequence is a pure function of the acquire/release sequence (replay-safe).
// A slot whose generation would wrap past UINT32_MAX is retired forever instead of reusing
// generation values an old handle might still carry (ABA protection).
template <class Tag, class T, std::size_t Capacity>
class HandlePool {
  static_assert(Capacity > 0, "HandlePool needs at least one slot");
  static_assert(Capacity < std::numeric_limits<std::uint32_t>::max(), "index must fit in 32 bits");
  static_assert(std::is_default_constructible_v<T> && std::is_copy_assignable_v<T>,
                "HandlePool values are reset by assigning T{} on release");

 public:
  using HandleType = Handle<Tag>;

  constexpr HandlePool() noexcept {
    for (std::uint32_t i = 0; i < kCapacity32; ++i) {
      generations_[i] = 1;
      // Reverse order so index 0 is handed out first.
      free_[i] = kCapacity32 - 1u - i;
    }
  }

  // Returns the generation after `g`; 0 means "retire this slot" (wrap protection).
  [[nodiscard]] static constexpr std::uint32_t next_generation(std::uint32_t g) noexcept {
    return g == std::numeric_limits<std::uint32_t>::max() ? 0u : g + 1u;
  }

  [[nodiscard]] Result<HandleType> acquire(const T& value) noexcept {
    if (free_count_ == 0) {
      return make_error(ErrorCode::CapacityExceeded, "HandlePool: no free slot");
    }
    const std::uint32_t index = free_[--free_count_];
    alive_[index] = true;
    values_[index] = value;
    ++live_;
    return HandleType{index, generations_[index]};
  }

  [[nodiscard]] Result<void> release(HandleType h) noexcept {
    if (h.is_null()) {
      return make_error(ErrorCode::InvalidArgument, "HandlePool: null handle");
    }
    if (h.index >= kCapacity32) {
      return make_error(ErrorCode::OutOfRange, "HandlePool: index out of range");
    }
    if (!alive_[h.index] || generations_[h.index] != h.generation) {
      // Released and not reacquired since: the generation moved exactly one step past h.
      if (!alive_[h.index] && generations_[h.index] == next_generation(h.generation)) {
        return make_error(ErrorCode::DoubleRelease, "HandlePool: handle released twice");
      }
      return make_error(ErrorCode::StaleHandle, "HandlePool: stale handle");
    }
    alive_[h.index] = false;
    values_[h.index] = T{};
    --live_;
    const std::uint32_t next = next_generation(h.generation);
    generations_[h.index] = next;
    if (next == 0) {
      ++retired_;
    } else {
      free_[free_count_++] = h.index;
    }
    return {};
  }

  [[nodiscard]] Result<T*> get(HandleType h) noexcept {
    if (auto e = validate(h); !e) {
      return engine::unexpected(e.error());
    }
    return &values_[h.index];
  }
  [[nodiscard]] Result<const T*> get(HandleType h) const noexcept {
    if (auto e = validate(h); !e) {
      return engine::unexpected(e.error());
    }
    return &values_[h.index];
  }

  [[nodiscard]] bool contains(HandleType h) const noexcept { return validate(h).has_value(); }
  [[nodiscard]] std::size_t size() const noexcept { return live_; }
  [[nodiscard]] static constexpr std::size_t capacity() noexcept { return Capacity; }
  [[nodiscard]] std::size_t retired_slots() const noexcept { return retired_; }

  // Slot-order iteration: deterministic, independent of acquisition timing. Do not acquire or
  // release inside the callback; collect handles and act after the loop.
  template <class F>
  void for_each_alive(F&& f) {
    for (std::uint32_t i = 0; i < kCapacity32; ++i) {
      if (alive_[i]) {
        f(HandleType{i, generations_[i]}, values_[i]);
      }
    }
  }
  template <class F>
  void for_each_alive(F&& f) const {
    for (std::uint32_t i = 0; i < kCapacity32; ++i) {
      if (alive_[i]) {
        f(HandleType{i, generations_[i]}, values_[i]);
      }
    }
  }

 private:
  static constexpr std::uint32_t kCapacity32 = static_cast<std::uint32_t>(Capacity);

  [[nodiscard]] Result<void> validate(HandleType h) const noexcept {
    if (h.is_null()) {
      return make_error(ErrorCode::InvalidArgument, "HandlePool: null handle");
    }
    if (h.index >= kCapacity32) {
      return make_error(ErrorCode::OutOfRange, "HandlePool: index out of range");
    }
    if (!alive_[h.index] || generations_[h.index] != h.generation) {
      return make_error(ErrorCode::StaleHandle, "HandlePool: stale handle");
    }
    return {};
  }

  std::array<T, Capacity> values_{};
  std::array<std::uint32_t, Capacity> generations_{};
  std::array<std::uint32_t, Capacity> free_{};
  std::array<bool, Capacity> alive_{};
  std::uint32_t free_count_ = kCapacity32;
  std::uint32_t live_ = 0;
  std::uint32_t retired_ = 0;
};

}  // namespace engine::core
