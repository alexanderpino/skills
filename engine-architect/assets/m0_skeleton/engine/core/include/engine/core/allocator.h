#pragma once
// Allocation seam and the frame/scratch-tier LinearAllocator.
//
// Memory tiers: Persistent (engine lifetime, bulk-freed at shutdown), Frame (reset at the
// end-of-frame barrier), Scratch (rewound with a Marker on scope exit). LinearAllocator serves
// the Frame and Scratch tiers. It owns no memory: the caller supplies the buffer, and when the
// buffer is exhausted allocate() returns OutOfMemory. There is no heap fallback, because a
// silent fallback hides the budget overrun the frame allocator exists to expose.
//
// Thread-safety: single-threaded by design. Use one LinearAllocator per thread.

#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <span>
#include <type_traits>

#include <engine/core/result.h>

namespace engine::core {

// Every allocation names its owner so budgets can be enforced and reported per subsystem.
enum class AllocTag : std::uint8_t { Core, Render, Physics, Audio, Asset, Sim, Editor, Debug, Count };
inline constexpr std::size_t kAllocTagCount = static_cast<std::size_t>(AllocTag::Count);

[[nodiscard]] constexpr const char* to_string(AllocTag tag) noexcept {
  switch (tag) {
    case AllocTag::Core: return "core";
    case AllocTag::Render: return "render";
    case AllocTag::Physics: return "physics";
    case AllocTag::Audio: return "audio";
    case AllocTag::Asset: return "asset";
    case AllocTag::Sim: return "sim";
    case AllocTag::Editor: return "editor";
    case AllocTag::Debug: return "debug";
    case AllocTag::Count: break;
  }
  return "invalid";
}

class IAllocator {
 public:
  virtual ~IAllocator() = default;
  [[nodiscard]] virtual Result<void*> allocate(std::size_t size, std::size_t alignment, AllocTag tag) noexcept = 0;
  virtual void deallocate(void* ptr, std::size_t size, AllocTag tag) noexcept = 0;

 protected:
  IAllocator() = default;
  IAllocator(const IAllocator&) = default;
  IAllocator& operator=(const IAllocator&) = default;
  IAllocator(IAllocator&&) = default;
  IAllocator& operator=(IAllocator&&) = default;
};

// Cumulative since the last reset(): rewinding a Marker does not subtract (the bytes were used).
struct TagStats {
  std::uint64_t allocations = 0;
  std::uint64_t bytes = 0;
};

class LinearAllocator final : public IAllocator {
 public:
  // A checkpoint. Valid only for the allocator that produced it and only until reset().
  struct Marker {
    const LinearAllocator* owner = nullptr;
    std::size_t offset = 0;
    std::uint64_t epoch = 0;
  };
  static_assert(std::is_trivially_copyable_v<Marker>, "Marker must be copyable across job boundaries");

  // An empty span creates an inert allocator whose every allocation fails with InvalidState.
  explicit LinearAllocator(std::span<std::byte> buffer) noexcept
      : base_(buffer.data()), capacity_(buffer.data() == nullptr ? 0 : buffer.size()) {}

  LinearAllocator(const LinearAllocator&) = delete;
  LinearAllocator& operator=(const LinearAllocator&) = delete;
  LinearAllocator(LinearAllocator&&) = delete;
  LinearAllocator& operator=(LinearAllocator&&) = delete;
  ~LinearAllocator() override = default;

  [[nodiscard]] Result<void*> allocate(std::size_t size, std::size_t alignment, AllocTag tag) noexcept override {
    if (base_ == nullptr || capacity_ == 0) {
      return make_error(ErrorCode::InvalidState, "LinearAllocator: no backing buffer");
    }
    if (size == 0) {
      return make_error(ErrorCode::InvalidArgument, "LinearAllocator: size 0");
    }
    if (!std::has_single_bit(alignment)) {
      return make_error(ErrorCode::InvalidArgument, "LinearAllocator: alignment not a power of two");
    }
    const auto tag_index = static_cast<std::size_t>(tag);
    if (tag_index >= kAllocTagCount) {
      return make_error(ErrorCode::InvalidArgument, "LinearAllocator: invalid AllocTag");
    }
    // Pad from the real address, not the offset: the caller's buffer need not be aligned.
    const std::uintptr_t current = reinterpret_cast<std::uintptr_t>(base_) + offset_;
    const std::uintptr_t mask = static_cast<std::uintptr_t>(alignment) - 1u;
    const auto padding = static_cast<std::size_t>((static_cast<std::uintptr_t>(0) - current) & mask);
    const std::size_t remaining = capacity_ - offset_;
    // Two separate comparisons: `padding + size` itself could overflow for size near SIZE_MAX.
    if (padding > remaining || size > remaining - padding) {
      return make_error(ErrorCode::OutOfMemory, "LinearAllocator: buffer exhausted");
    }
    std::byte* p = base_ + offset_ + padding;
    offset_ += padding + size;
    if (offset_ > high_water_) {
      high_water_ = offset_;
    }
    stats_[tag_index].allocations += 1;
    stats_[tag_index].bytes += size;
    return static_cast<void*>(p);
  }

  // Individual frees are a no-op by design; memory returns via rewind() or reset().
  void deallocate(void* /*ptr*/, std::size_t /*size*/, AllocTag /*tag*/) noexcept override {}

  [[nodiscard]] Marker marker() const noexcept { return Marker{this, offset_, epoch_}; }

  [[nodiscard]] Result<void> rewind(Marker m) noexcept {
    if (m.owner != this) {
      return make_error(ErrorCode::InvalidArgument, "LinearAllocator: marker from another allocator");
    }
    if (m.epoch != epoch_) {
      return make_error(ErrorCode::InvalidState, "LinearAllocator: marker predates reset()");
    }
    if (m.offset > offset_) {
      return make_error(ErrorCode::InvalidArgument, "LinearAllocator: marker ahead of current offset");
    }
    offset_ = m.offset;
    return {};
  }

  void reset() noexcept {
    offset_ = 0;
    ++epoch_;  // invalidates every outstanding Marker
    stats_ = {};
  }

  [[nodiscard]] std::size_t used() const noexcept { return offset_; }
  [[nodiscard]] std::size_t remaining() const noexcept { return capacity_ - offset_; }
  [[nodiscard]] std::size_t capacity() const noexcept { return capacity_; }
  [[nodiscard]] std::size_t high_water() const noexcept { return high_water_; }
  [[nodiscard]] TagStats stats(AllocTag tag) const noexcept {
    const auto i = static_cast<std::size_t>(tag);
    return i < kAllocTagCount ? stats_[i] : TagStats{};
  }

 private:
  std::byte* base_;
  std::size_t capacity_;
  std::size_t offset_ = 0;
  std::size_t high_water_ = 0;
  std::uint64_t epoch_ = 1;
  std::array<TagStats, kAllocTagCount> stats_{};
};

// RAII scratch scope: everything allocated after construction is reclaimed on destruction.
class ScopedMarker {
 public:
  explicit ScopedMarker(LinearAllocator& allocator) noexcept : allocator_(allocator), marker_(allocator.marker()) {}
  ~ScopedMarker() {
    // A failure here means reset() ran inside the scope; the memory is already reclaimed.
    (void)allocator_.rewind(marker_);
  }
  ScopedMarker(const ScopedMarker&) = delete;
  ScopedMarker& operator=(const ScopedMarker&) = delete;
  ScopedMarker(ScopedMarker&&) = delete;
  ScopedMarker& operator=(ScopedMarker&&) = delete;

 private:
  LinearAllocator& allocator_;
  LinearAllocator::Marker marker_;
};

// Typed array allocation for implicit-lifetime element types. Value-initialises the elements.
template <class T>
  requires(std::is_trivially_copyable_v<T> && std::is_trivially_destructible_v<T>)
[[nodiscard]] Result<std::span<T>> allocate_array(IAllocator& allocator, std::size_t count, AllocTag tag) noexcept {
  if (count == 0) {
    return make_error(ErrorCode::InvalidArgument, "allocate_array: count 0");
  }
  if (count > SIZE_MAX / sizeof(T)) {
    return make_error(ErrorCode::OutOfRange, "allocate_array: count * sizeof(T) overflows");
  }
  auto raw = allocator.allocate(count * sizeof(T), alignof(T), tag);
  if (!raw) {
    return engine::unexpected(raw.error());
  }
  T* first = static_cast<T*>(*raw);
  std::uninitialized_value_construct_n(first, count);
  return std::span<T>(first, count);
}

}  // namespace engine::core
