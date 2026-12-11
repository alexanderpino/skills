#ifndef ENGINE_TEMPLATE_LINEAR_ALLOCATOR_H
#define ENGINE_TEMPLATE_LINEAR_ALLOCATOR_H
// =============================================================================
// linear_allocator.h — Frame and Scratch tier bump allocator (blueprint: core-memory-and-cpp23)
//
// COPY TO: engine/memory/include/engine/memory/linear_allocator.h
//   (green-field repos created by engine-architect already ship the minimal version in
//    engine/core/include/engine/core/allocator.h; this file is its M1+ upgrade: per-tag budgets,
//    typed arrays, poison-on-rewind. Keep ONE of them per repo and route callers to it.)
// INCLUDE AS: #include <engine/memory/linear_allocator.h>
// TESTS GO TO: tests/unit/memory/linear_allocator_test.cpp (labels: unit, degenerate)
//
// Three-tier memory model
//   Persistent  lifetime = engine. TLSF (tlsf_allocator.h) or bulk-freed arenas. Never per frame.
//   Frame       lifetime = one frame. Reset at the end-of-frame barrier, after the GPU fence of
//               that frame retired. Command lists, culling results, transient staging.
//   Scratch     lifetime = one lexical scope / one job. Rewound with a Marker (ScopedMarker) on
//               scope exit. One allocator per worker thread, carved from the Persistent tier.
//
// This class serves Frame and Scratch. It owns no memory: the caller passes a byte range (usually
// a virtual-memory reservation). Exhaustion returns AllocError::OutOfMemory. There is NO heap
// fallback: a silent fallback hides exactly the budget overrun this allocator exists to expose.
//
// Thread-safety: single-threaded by design. One instance per thread (Scratch) or per producer
// (Frame). Fan results into shared frame data through lock-free queues, never a shared allocator.
//
// Standalone: compiles with only the standard library (C++23). Inside the engine repo it picks up
// engine::expected from <engine/platform/expected.h> (std::expected or the clang<19 polyfill).
// =============================================================================

#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <memory>
#include <span>
#include <type_traits>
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

// Poison rewound/reset bytes with 0xCD so use-after-rewind reads garbage deterministically.
// Default: on in dev builds (ENGINE_CONFIG_DEV=1), off otherwise. Define to 0/1 to force.
#ifndef ENGINE_MEMORY_POISON
#if defined(ENGINE_CONFIG_DEV) && ENGINE_CONFIG_DEV
#define ENGINE_MEMORY_POISON 1
#else
#define ENGINE_MEMORY_POISON 0
#endif
#endif

#ifndef ENGINE_MEMORY_COMMON_DEFINED
#define ENGINE_MEMORY_COMMON_DEFINED
namespace engine::memory {

enum class AllocError : std::uint8_t {
  InvalidArgument,  // size 0, alignment not a power of two, unknown tag, null buffer
  OutOfMemory,      // the bounded range is exhausted (no heap fallback, by design)
  BudgetExceeded,   // the tag's per-frame budget would be exceeded
  InvalidPointer,   // pointer not owned by this allocator or not a block start
  DoubleFree,       // block already free
  InvalidMarker,    // marker from another allocator, from before reset(), or ahead of the offset
};

[[nodiscard]] constexpr const char* to_string(AllocError e) noexcept {
  switch (e) {
    case AllocError::InvalidArgument: return "InvalidArgument";
    case AllocError::OutOfMemory: return "OutOfMemory";
    case AllocError::BudgetExceeded: return "BudgetExceeded";
    case AllocError::InvalidPointer: return "InvalidPointer";
    case AllocError::DoubleFree: return "DoubleFree";
    case AllocError::InvalidMarker: return "InvalidMarker";
  }
  return "Unknown";
}

// Every allocation names its owner so budgets are enforced and reported per subsystem.
enum class AllocTag : std::uint8_t { Core, Render, Physics, Audio, Asset, Sim, Editor, Debug, Count };
inline constexpr std::size_t kAllocTagCount = static_cast<std::size_t>(AllocTag::Count);

}  // namespace engine::memory
#endif  // ENGINE_MEMORY_COMMON_DEFINED

namespace engine::memory {

// Cumulative since the last reset(): a rewind does not subtract, because the bytes were used
// inside this frame and the budget is a per-frame budget.
struct TagStats {
  std::uint64_t allocations = 0;
  std::uint64_t bytes = 0;
};

class LinearAllocator {
 public:
  // A checkpoint, valid only for the allocator that produced it and only until reset().
  struct Marker {
    const LinearAllocator* owner = nullptr;
    std::size_t offset = 0;
    std::uint64_t epoch = 0;
  };
  static_assert(std::is_trivially_copyable_v<Marker>, "Marker must be copyable across job boundaries");

  // A null or empty span creates an inert allocator: every allocation fails with OutOfMemory.
  explicit LinearAllocator(std::span<std::byte> buffer) noexcept
      : base_(buffer.data()), capacity_(buffer.data() == nullptr ? 0 : buffer.size()) {}

  LinearAllocator(const LinearAllocator&) = delete;
  LinearAllocator& operator=(const LinearAllocator&) = delete;
  LinearAllocator(LinearAllocator&&) = delete;
  LinearAllocator& operator=(LinearAllocator&&) = delete;
  ~LinearAllocator() = default;

  // 0 = unlimited. Budgets come from profile.json performance.memory_budget_mb split per tag.
  [[nodiscard]] engine::expected<void, AllocError> set_budget(AllocTag tag, std::uint64_t bytes) noexcept {
    const auto i = static_cast<std::size_t>(tag);
    if (i >= kAllocTagCount) {
      return engine::unexpected(AllocError::InvalidArgument);
    }
    budgets_[i] = bytes;
    return {};
  }

  [[nodiscard]] engine::expected<void*, AllocError> allocate(std::size_t size, std::size_t alignment,
                                                             AllocTag tag) noexcept {
    const auto tag_index = static_cast<std::size_t>(tag);
    if (size == 0 || !std::has_single_bit(alignment) || tag_index >= kAllocTagCount) {
      return engine::unexpected(AllocError::InvalidArgument);
    }
    if (base_ == nullptr || capacity_ == 0) {
      return engine::unexpected(AllocError::OutOfMemory);
    }
    // Padding is computed from the real address, not the offset: the buffer need not be aligned.
    const std::uintptr_t current = reinterpret_cast<std::uintptr_t>(base_) + offset_;
    const std::uintptr_t mask = static_cast<std::uintptr_t>(alignment) - 1u;
    const auto padding = static_cast<std::size_t>((std::uintptr_t{0} - current) & mask);
    const std::size_t remaining = capacity_ - offset_;
    // Two comparisons, never `padding + size > remaining`: that sum overflows for size near SIZE_MAX.
    if (padding > remaining || size > remaining - padding) {
      return engine::unexpected(AllocError::OutOfMemory);
    }
    TagStats& s = stats_[tag_index];
    const std::uint64_t budget = budgets_[tag_index];
    if (budget != 0 && (s.bytes > budget || size > budget - s.bytes)) {
      return engine::unexpected(AllocError::BudgetExceeded);
    }
    std::byte* p = base_ + offset_ + padding;
    offset_ += padding + size;
    high_water_ = offset_ > high_water_ ? offset_ : high_water_;
    s.allocations += 1;
    s.bytes += size;
    return static_cast<void*>(p);
  }

  // Typed array for implicit-lifetime types. Elements are value-initialised (zeroed for PODs).
  template <class T>
    requires(std::is_trivially_copyable_v<T> && std::is_trivially_destructible_v<T>)
  [[nodiscard]] engine::expected<std::span<T>, AllocError> allocate_array(std::size_t count,
                                                                          AllocTag tag) noexcept {
    if (count == 0) {
      return engine::unexpected(AllocError::InvalidArgument);
    }
    if (count > std::numeric_limits<std::size_t>::max() / sizeof(T)) {
      return engine::unexpected(AllocError::OutOfMemory);  // count * sizeof(T) would overflow
    }
    auto raw = allocate(count * sizeof(T), alignof(T), tag);
    if (!raw) {
      return engine::unexpected(raw.error());
    }
    T* first = static_cast<T*>(*raw);
    std::uninitialized_value_construct_n(first, count);
    return std::span<T>(first, count);
  }

  [[nodiscard]] Marker marker() const noexcept { return Marker{this, offset_, epoch_}; }

  // Everything allocated after `m` becomes invalid. Rewinding past an older marker invalidates the
  // newer ones: markers are linear capabilities, not reusable bookmarks.
  [[nodiscard]] engine::expected<void, AllocError> rewind(Marker m) noexcept {
    if (m.owner != this || m.epoch != epoch_ || m.offset > offset_) {
      return engine::unexpected(AllocError::InvalidMarker);
    }
    poison(m.offset, offset_);
    offset_ = m.offset;
    return {};
  }

  // End-of-frame (Frame tier) or end-of-job (Scratch tier). Invalidates every outstanding Marker.
  void reset() noexcept {
    poison(0, offset_);
    offset_ = 0;
    ++epoch_;
    if (epoch_ == 0) {
      epoch_ = 1;  // 0 is the epoch of a default-constructed Marker; never hand it out
    }
    stats_ = {};
  }

  [[nodiscard]] std::size_t used() const noexcept { return offset_; }
  [[nodiscard]] std::size_t remaining() const noexcept { return capacity_ - offset_; }
  [[nodiscard]] std::size_t capacity() const noexcept { return capacity_; }
  [[nodiscard]] std::size_t high_water() const noexcept { return high_water_; }  // survives reset()
  [[nodiscard]] TagStats stats(AllocTag tag) const noexcept {
    const auto i = static_cast<std::size_t>(tag);
    return i < kAllocTagCount ? stats_[i] : TagStats{};
  }
  [[nodiscard]] bool owns(const void* p) const noexcept {
    const auto a = reinterpret_cast<std::uintptr_t>(p);
    const auto b = reinterpret_cast<std::uintptr_t>(base_);
    return base_ != nullptr && a >= b && a - b < capacity_;
  }

 private:
  void poison(std::size_t from, std::size_t to) noexcept {
    if constexpr (ENGINE_MEMORY_POISON != 0) {
      if (base_ != nullptr && to > from) {
        std::memset(base_ + from, 0xCD, to - from);
      }
    } else {
      static_cast<void>(from);
      static_cast<void>(to);
    }
  }

  std::byte* base_;
  std::size_t capacity_;
  std::size_t offset_ = 0;
  std::size_t high_water_ = 0;
  std::uint64_t epoch_ = 1;
  std::array<TagStats, kAllocTagCount> stats_{};
  std::array<std::uint64_t, kAllocTagCount> budgets_{};
};

// RAII scratch scope: everything allocated after construction is reclaimed on destruction.
//   LinearAllocator& scratch = worker_scratch();
//   ScopedMarker scope{scratch};
//   auto tmp = scratch.allocate_array<std::uint32_t>(n, AllocTag::Sim);
//   if (!tmp) return engine::unexpected(tmp.error());
class ScopedMarker {
 public:
  explicit ScopedMarker(LinearAllocator& allocator) noexcept : allocator_(allocator), marker_(allocator.marker()) {}
  ~ScopedMarker() {
    // Fails only if reset() ran inside the scope; that memory is already reclaimed.
    static_cast<void>(allocator_.rewind(marker_));
  }
  ScopedMarker(const ScopedMarker&) = delete;
  ScopedMarker& operator=(const ScopedMarker&) = delete;
  ScopedMarker(ScopedMarker&&) = delete;
  ScopedMarker& operator=(ScopedMarker&&) = delete;

 private:
  LinearAllocator& allocator_;
  LinearAllocator::Marker marker_;
};

}  // namespace engine::memory

#endif  // ENGINE_TEMPLATE_LINEAR_ALLOCATOR_H
