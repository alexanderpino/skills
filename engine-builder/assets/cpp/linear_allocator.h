#pragma once
// =============================================================================
// linear_allocator.h — per-tag budgets and poison-on-rewind on top of the M0 LinearAllocator
// (blueprint: core-memory-and-cpp23 §2 three tiers, §4 Frame and Scratch)
//
// COPY TO: engine/memory/include/engine/memory/budgeted_linear_allocator.h
// INCLUDE AS: #include <engine/memory/budgeted_linear_allocator.h>
// TESTS GO TO: tests/unit/memory/budgeted_linear_allocator_test.cpp (labels: unit, degenerate)
//
// This header EXTENDS M0; it forks nothing. engine::core::{AllocTag, IAllocator, LinearAllocator,
// ScopedMarker, TagStats, allocate_array} stay in <engine/core/allocator.h> and stay the names
// callers use. BudgetedLinearAllocator is one more IAllocator: it owns a core::LinearAllocator
// (composition, because the M0 class is final) and adds what M1 needs on the Scratch tier:
//   - a per-tag byte budget per reset cycle: exceeding it returns ErrorCode::CapacityExceeded
//     (to_core(AllocError::BudgetExceeded)) with the allocator untouched;
//   - poison-on-rewind: in dev builds (ENGINE_CONFIG_DEV=1) rewound and reset bytes are filled with
//     0xCD, so a use-after-rewind reads garbage deterministically instead of stale valid data.
// Everything else (alignment from the real address, overflow-safe exhaustion, markers with an
// epoch, cumulative TagStats, high water) is the M0 implementation, unchanged.
//
// Tiers: Persistent = TLSF (tlsf_allocator.h behind TlsfResource). Frame = the blueprint's
// FrameArena (one shared atomic-offset arena per frame in flight). Scratch = one LinearAllocator
// per worker, plain M0 or this budgeted wrapper, always inside a scope that rewinds it. This class
// is single-threaded like the M0 one: never share one instance between threads.
// No heap fallback: exhaustion is ErrorCode::OutOfMemory from M0, never a silent malloc.
// =============================================================================

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>

#include <engine/core/allocator.h>
#include <engine/core/macros.h>
#include <engine/core/result.h>
#include <engine/memory/alloc_error.h>

namespace engine::memory {

// Dev builds poison reclaimed bytes; ship builds skip the memset.
inline constexpr bool kPoisonReclaimed = ENGINE_CONFIG_DEV != 0;
inline constexpr std::byte kPoisonByte{0xCD};

class BudgetedLinearAllocator final : public core::IAllocator {
 public:
  using Marker = core::LinearAllocator::Marker;

  // An empty span creates an inert allocator (M0 semantics: every allocation is InvalidState).
  explicit BudgetedLinearAllocator(std::span<std::byte> buffer) noexcept
      : inner_(buffer), base_(buffer.data()) {}

  BudgetedLinearAllocator(const BudgetedLinearAllocator&) = delete;
  BudgetedLinearAllocator& operator=(const BudgetedLinearAllocator&) = delete;
  BudgetedLinearAllocator(BudgetedLinearAllocator&&) = delete;
  BudgetedLinearAllocator& operator=(BudgetedLinearAllocator&&) = delete;
  ~BudgetedLinearAllocator() override = default;

  // 0 = unlimited. Budgets come from profile.performance.memory_budget_mb split per tag; the sum
  // over tags is checked once at boot (core-memory §2), not here.
  [[nodiscard]] core::Result<void> set_budget(core::AllocTag tag, std::uint64_t bytes) noexcept {
    const auto i = static_cast<std::size_t>(tag);
    if (i >= core::kAllocTagCount) {
      return core::make_error(core::ErrorCode::InvalidArgument, "BudgetedLinearAllocator: invalid AllocTag");
    }
    budgets_[i] = bytes;
    return {};
  }
  [[nodiscard]] std::uint64_t budget(core::AllocTag tag) const noexcept {
    const auto i = static_cast<std::size_t>(tag);
    return i < core::kAllocTagCount ? budgets_[i] : 0u;
  }

  [[nodiscard]] core::Result<void*> allocate(std::size_t size, std::size_t alignment,
                                             core::AllocTag tag) noexcept override {
    const auto i = static_cast<std::size_t>(tag);
    if (i < core::kAllocTagCount && budgets_[i] != 0) {
      const std::uint64_t used = inner_.stats(tag).bytes;  // cumulative since reset(): rewinds do not refund
      const std::uint64_t limit = budgets_[i];
      if (used > limit || size > limit - used) {  // two compares: `used + size` could overflow
        return engine::unexpected(to_core(AllocError::BudgetExceeded));
      }
    }
    return inner_.allocate(size, alignment, tag);  // M0 validates size, alignment, tag, capacity
  }

  // Individual frees are a no-op (M0 semantics); memory returns through rewind() or reset().
  void deallocate(void* ptr, std::size_t size, core::AllocTag tag) noexcept override {
    inner_.deallocate(ptr, size, tag);
  }

  [[nodiscard]] Marker marker() const noexcept { return inner_.marker(); }

  // M0 errors: marker from another allocator (InvalidArgument), from before reset() (InvalidState),
  // ahead of the offset (InvalidArgument). Poisons only after the M0 rewind accepted the marker.
  [[nodiscard]] core::Result<void> rewind(Marker m) noexcept {
    const std::size_t before = inner_.used();
    auto r = inner_.rewind(m);
    if (r) {
      poison(inner_.used(), before);
    }
    return r;
  }

  // End of the reset cycle (job end or frame end): invalidates every Marker and every budget charge.
  void reset() noexcept {
    const std::size_t before = inner_.used();
    inner_.reset();
    poison(0, before);
  }

  [[nodiscard]] std::size_t used() const noexcept { return inner_.used(); }
  [[nodiscard]] std::size_t remaining() const noexcept { return inner_.remaining(); }
  [[nodiscard]] std::size_t capacity() const noexcept { return inner_.capacity(); }
  [[nodiscard]] std::size_t high_water() const noexcept { return inner_.high_water(); }
  [[nodiscard]] core::TagStats stats(core::AllocTag tag) const noexcept { return inner_.stats(tag); }

 private:
  void poison(std::size_t from, std::size_t to) noexcept {
    if constexpr (kPoisonReclaimed) {
      if (base_ != nullptr && to > from) {
        std::memset(base_ + from, std::to_integer<int>(kPoisonByte), to - from);
      }
    } else {
      static_cast<void>(from);
      static_cast<void>(to);
    }
  }

  core::LinearAllocator inner_;
  std::byte* base_;  // M0 offsets are relative to the buffer start
  std::array<std::uint64_t, core::kAllocTagCount> budgets_{};
};

// RAII scratch scope for the budgeted allocator, the counterpart of core::ScopedMarker (which takes
// a core::LinearAllocator&): everything allocated after construction is reclaimed and poisoned.
//   BudgetedLinearAllocator& scratch = worker_scratch();   // resolve at allocation time (§4)
//   BudgetedScope scope{scratch};
//   auto tmp = core::allocate_array<std::uint32_t>(scratch, n, core::AllocTag::Sim);
//   if (!tmp) return engine::unexpected(tmp.error());
class BudgetedScope {
 public:
  explicit BudgetedScope(BudgetedLinearAllocator& allocator) noexcept
      : allocator_(allocator), marker_(allocator.marker()) {}
  ~BudgetedScope() {
    // Fails only if reset() ran inside the scope; that memory is already reclaimed.
    static_cast<void>(allocator_.rewind(marker_));
  }
  BudgetedScope(const BudgetedScope&) = delete;
  BudgetedScope& operator=(const BudgetedScope&) = delete;
  BudgetedScope(BudgetedScope&&) = delete;
  BudgetedScope& operator=(BudgetedScope&&) = delete;

 private:
  BudgetedLinearAllocator& allocator_;
  BudgetedLinearAllocator::Marker marker_;
};

}  // namespace engine::memory
