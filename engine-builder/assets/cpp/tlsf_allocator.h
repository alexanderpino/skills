#ifndef ENGINE_TEMPLATE_TLSF_ALLOCATOR_H
#define ENGINE_TEMPLATE_TLSF_ALLOCATOR_H
// =============================================================================
// tlsf_allocator.h — Persistent tier: Two-Level Segregated Fit (blueprint: core-memory-and-cpp23)
//
// COPY TO: engine/memory/include/engine/memory/tlsf_allocator.h
// INCLUDE AS: #include <engine/memory/tlsf_allocator.h>
// TESTS GO TO: tests/unit/memory/tlsf_allocator_test.cpp (labels: unit, degenerate) — random
//   alloc/free stress with check_invariants() after every operation, run under the asan preset.
//
// O(1) allocate and free, bounded fragmentation, deterministic timing (Masmano et al., TLSF).
//   first level   fl = floor(log2(size))          (sizes >= kSmallBlock; row = fl - kFLShift + 1)
//   second level  sl = (size >> (fl - SLI)) - 2^SLI
//   small sizes   size < kSmallBlock = 2^(SLI + kAlignLog2) map linearly into row 0: sl = size >> 4
// Allocation rounds the request UP to the next second-level class before mapping
// (size += 2^(fl - SLI) - 1), so EVERY block in the list it finds fits: no list walk.
//
// Block layout (all sizes are payload bytes, multiples of 16):
//   [BlockHeader 16 B: prev_phys | size_and_flags][payload][next BlockHeader]
//   bit 0 of size_and_flags = this block is free, bit 1 = previous physical block is free.
//   A free block stores FreeLinks {next_free, prev_free} in its payload, so the minimum payload is
//   16 B and the minimum block is 32 B. A zero-size, always-used sentinel header ends the pool.
// Invariants (check_invariants() verifies all of them; call it after every op in dev tests):
//   I1 no two physically adjacent blocks are both free (free() coalesces with both neighbours);
//   I2 sl_bitmap[fl] bit s set <=> list (fl, s) non-empty; fl_bitmap bit fl set <=> sl_bitmap[fl] != 0;
//   I3 every free block is in exactly the list mapping_insert(size) names;
//   I4 next_phys(b)->prev_phys == b, and the prev-free bit mirrors the neighbour's free bit;
//   I5 after freeing everything the pool is ONE free block of the original usable size.
// Out of memory is an error value (AllocError::OutOfMemory), never a heap fallback, never a throw.
// Not thread-safe: one TLSF per owning thread/subsystem, or a mutex on cold paths only (loading).
// Requires a 64-bit size_t (pools up to 2^40 B).
// =============================================================================

#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <new>
#include <optional>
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

static_assert(sizeof(std::size_t) == 8, "tlsf_allocator.h requires a 64-bit size_t");

namespace engine::memory::tlsf {

inline constexpr unsigned kSLI = 5;                                       // log2(second-level lists)
inline constexpr unsigned kSLCount = 1u << kSLI;                          // 32
inline constexpr unsigned kAlignLog2 = 4;                                 // 16-byte granule
inline constexpr std::size_t kAlign = std::size_t{1} << kAlignLog2;       // 16
inline constexpr unsigned kFLShift = kSLI + kAlignLog2;                   // 9
inline constexpr std::size_t kSmallBlock = std::size_t{1} << kFLShift;    // 512 B
inline constexpr unsigned kFLMax = 40;                                    // largest class 2^40 B
inline constexpr unsigned kFLCount = kFLMax - kFLShift + 2;               // rows 0..32 -> 33
inline constexpr std::size_t kMaxRequest = (std::size_t{1} << kFLMax) - 1;

struct Index {
  unsigned fl;
  unsigned sl;
};

// Free: block size -> the list that holds it.
[[nodiscard]] constexpr Index mapping_insert(std::size_t size) noexcept {
  if (size < kSmallBlock) {
    return {0u, static_cast<unsigned>(size >> kAlignLog2)};
  }
  const unsigned fl = static_cast<unsigned>(std::bit_width(size)) - 1u;  // floor(log2(size))
  const unsigned sl = static_cast<unsigned>(size >> (fl - kSLI)) - kSLCount;
  return {fl - kFLShift + 1u, sl};
}

// Allocate: round up to the next second-level class first, so any block of the found list fits.
[[nodiscard]] constexpr std::optional<Index> mapping_search(std::size_t size) noexcept {
  if (size == 0 || size > kMaxRequest) {
    return std::nullopt;
  }
  if (size >= kSmallBlock) {
    const unsigned fl = static_cast<unsigned>(std::bit_width(size)) - 1u;
    size += (std::size_t{1} << (fl - kSLI)) - 1u;
  }
  return mapping_insert(size);
}

struct Bitmaps {
  std::uint64_t fl = 0;
  std::uint32_t sl[kFLCount] = {};
};

// First non-empty list at or above `i`: two find-first-set operations, O(1).
[[nodiscard]] constexpr std::optional<Index> find_suitable(const Bitmaps& b, Index i) noexcept {
  std::uint32_t sl_map = b.sl[i.fl] & (~0u << i.sl);
  if (sl_map == 0) {
    const std::uint64_t fl_map = b.fl & (~std::uint64_t{0} << (i.fl + 1u));
    if (fl_map == 0) {
      return std::nullopt;  // out of memory
    }
    i.fl = static_cast<unsigned>(std::countr_zero(fl_map));
    sl_map = b.sl[i.fl];
  }
  return Index{i.fl, static_cast<unsigned>(std::countr_zero(sl_map))};
}

static_assert(kSmallBlock / kSLCount == kAlign);
static_assert(kFLCount <= 64, "fl bitmap is 64 bits");
static_assert(mapping_insert(511).fl == 0 && mapping_insert(511).sl == 31 && mapping_insert(512).fl == 1);
static_assert(mapping_insert(512).sl == 0 && mapping_insert(1023).fl == 1 && mapping_insert(1023).sl == 31);
static_assert(mapping_insert(1024).fl == 2 && mapping_insert(1024).sl == 0 && mapping_search(513)->fl == 1);
static_assert(mapping_search(513)->sl == 1);                      // 513 rounds up to the 528 class
static_assert(mapping_search(528)->sl == 1 && mapping_search(529)->sl == 2);
static_assert(mapping_insert(kMaxRequest).fl == kFLCount - 2);    // pools are < 2^40 B
static_assert(mapping_search(kMaxRequest)->fl == kFLCount - 1);   // round-up row: always empty -> OOM
static_assert(!mapping_search(0) && !mapping_search(kMaxRequest + 1));

}  // namespace engine::memory::tlsf

namespace engine::memory {

class TlsfAllocator {
 public:
  struct Stats {
    std::size_t used_bytes = 0;    // payload bytes in used blocks
    std::size_t free_bytes = 0;    // payload bytes in free blocks
    std::size_t largest_free = 0;  // largest single free payload
    std::size_t used_blocks = 0;
    std::size_t free_blocks = 0;
  };

  static constexpr std::size_t kHeaderBytes = 16;
  static constexpr std::size_t kMinPayload = 16;
  static constexpr std::size_t kMinBlock = kHeaderBytes + kMinPayload;  // 32 B
  static constexpr std::size_t kMaxAlign = 4096;

  TlsfAllocator() noexcept = default;
  TlsfAllocator(const TlsfAllocator&) = delete;
  TlsfAllocator& operator=(const TlsfAllocator&) = delete;
  TlsfAllocator(TlsfAllocator&&) = delete;
  TlsfAllocator& operator=(TlsfAllocator&&) = delete;
  ~TlsfAllocator() = default;

  // Takes over `buffer` (not owned). Re-initialising frees everything previously allocated.
  [[nodiscard]] engine::expected<void, AllocError> init(std::span<std::byte> buffer) noexcept {
    state_ = State{};
    if (buffer.data() == nullptr) {
      return engine::unexpected(AllocError::InvalidArgument);
    }
    const auto addr = reinterpret_cast<std::uintptr_t>(buffer.data());
    const auto pad = static_cast<std::size_t>((std::uintptr_t{0} - addr) & (tlsf::kAlign - 1u));
    if (buffer.size() < pad) {
      return engine::unexpected(AllocError::InvalidArgument);
    }
    const std::size_t usable = (buffer.size() - pad) & ~(tlsf::kAlign - 1u);
    if (usable < kMinBlock + kHeaderBytes) {
      return engine::unexpected(AllocError::InvalidArgument);  // cannot hold one block + sentinel
    }
    const std::size_t payload = usable - 2 * kHeaderBytes;
    if (payload > tlsf::kMaxRequest) {
      return engine::unexpected(AllocError::InvalidArgument);  // pools are < 2^40 B
    }
    std::byte* start = buffer.data() + pad;
    Block* first = ::new (static_cast<void*>(start)) Block{nullptr, payload};
    Block* sentinel = ::new (static_cast<void*>(start + kHeaderBytes + payload)) Block{first, 0};
    state_.first = first;
    state_.sentinel = sentinel;
    state_.pool_payload = payload;
    set_free(first, true);
    insert_free(first);
    return {};
  }

  [[nodiscard]] bool valid() const noexcept { return state_.first != nullptr; }

  // alignment: power of two in [1, kMaxAlign]. Returned memory is uninitialised.
  [[nodiscard]] engine::expected<void*, AllocError> allocate(std::size_t size,
                                                             std::size_t alignment = tlsf::kAlign) noexcept {
    if (size == 0 || !std::has_single_bit(alignment) || alignment > kMaxAlign) {
      return engine::unexpected(AllocError::InvalidArgument);
    }
    if (!valid() || size > tlsf::kMaxRequest) {
      return engine::unexpected(AllocError::OutOfMemory);
    }
    const std::size_t adjusted = round_up(size < kMinPayload ? kMinPayload : size);
    // Over-alignment: reserve room for a leading gap that is 0 or >= kMinBlock (gap <= align + 16).
    const std::size_t search = alignment <= tlsf::kAlign ? adjusted : adjusted + alignment + kMinBlock;
    if (search > tlsf::kMaxRequest) {
      return engine::unexpected(AllocError::OutOfMemory);
    }
    const auto wanted = tlsf::mapping_search(search);
    if (!wanted) {
      return engine::unexpected(AllocError::OutOfMemory);
    }
    Block* block = nullptr;
    if (const auto found = tlsf::find_suitable(state_.bitmaps, *wanted)) {
      block = state_.heads[found->fl][found->sl];
    } else {
      // Round-up found nothing. Check ONE block — the head of the un-rounded list — so a request
      // equal to the largest free block (e.g. the whole pool) can still succeed. Still O(1).
      const tlsf::Index exact = tlsf::mapping_insert(search);
      Block* head = state_.heads[exact.fl][exact.sl];
      if (head == nullptr || size_of(head) < search) {
        return engine::unexpected(AllocError::OutOfMemory);
      }
      block = head;
    }
    remove_free(block);

    if (alignment > tlsf::kAlign) {
      const auto p = reinterpret_cast<std::uintptr_t>(payload_of(block));
      std::uintptr_t a = (p + (alignment - 1u)) & ~static_cast<std::uintptr_t>(alignment - 1u);
      if (a != p && a - p < kMinBlock) {
        a += alignment;  // a gap of 16 B cannot hold a free block: move one alignment step further
      }
      const auto gap = static_cast<std::size_t>(a - p);
      if (gap != 0) {
        // Leading split: [block: gap - 16 payload][aligned: rest]. `block` stays free.
        std::byte* aligned_header = payload_of(block) + gap - kHeaderBytes;
        const std::size_t rest = size_of(block) - gap;
        set_size(block, gap - kHeaderBytes);
        Block* aligned = ::new (static_cast<void*>(aligned_header)) Block{block, rest};
        next_phys(aligned)->prev_phys = aligned;
        set_free(block, true);    // mirrors into aligned's prev-free bit
        set_free(aligned, true);  // still free until the end of allocate()
        insert_free(block);
        block = aligned;
      }
    }

    // Trailing split when the remainder can hold a whole free block.
    if (size_of(block) >= adjusted + kMinBlock) {
      const std::size_t rest = size_of(block) - adjusted - kHeaderBytes;
      set_size(block, adjusted);
      Block* tail = ::new (static_cast<void*>(payload_of(block) + adjusted)) Block{block, rest};
      next_phys(tail)->prev_phys = tail;
      set_free(tail, true);
      insert_free(tail);
    }
    set_free(block, false);
    return static_cast<void*>(payload_of(block));
  }

  // nullptr is a no-op (as std::free). Foreign pointers and double frees are detected on a
  // best-effort basis (header checks) and returned as errors; dev builds should FATAL_ASSERT them.
  [[nodiscard]] engine::expected<void, AllocError> deallocate(void* ptr) noexcept {
    if (ptr == nullptr) {
      return {};
    }
    Block* b = checked_block(ptr);
    if (b == nullptr) {
      return engine::unexpected(AllocError::InvalidPointer);
    }
    if (is_free(b)) {
      return engine::unexpected(AllocError::DoubleFree);
    }
    set_free(b, true);
    if (Block* prev = b->prev_phys; prev != nullptr && is_free(prev)) {
      remove_free(prev);
      set_size(prev, size_of(prev) + kHeaderBytes + size_of(b));
      next_phys(prev)->prev_phys = prev;
      b = prev;
    }
    if (Block* next = next_phys(b); next != state_.sentinel && is_free(next)) {
      remove_free(next);
      set_size(b, size_of(b) + kHeaderBytes + size_of(next));
      next_phys(b)->prev_phys = b;
    }
    set_free(b, true);  // refresh the new neighbour's prev-free bit after merging
    insert_free(b);
    return {};
  }

  [[nodiscard]] std::size_t usable_size(const void* ptr) const noexcept {
    const Block* b = checked_block(ptr);
    return b != nullptr && !is_free(b) ? size_of(b) : 0;
  }

  [[nodiscard]] std::size_t pool_payload() const noexcept { return state_.pool_payload; }

  // O(blocks): tests, budget reports and leak dumps only, never per frame.
  [[nodiscard]] Stats stats() const noexcept {
    Stats s{};
    for (const Block* b = state_.first; b != nullptr && b != state_.sentinel; b = next_phys(b)) {
      if (is_free(b)) {
        s.free_bytes += size_of(b);
        s.free_blocks += 1;
        s.largest_free = size_of(b) > s.largest_free ? size_of(b) : s.largest_free;
      } else {
        s.used_bytes += size_of(b);
        s.used_blocks += 1;
      }
    }
    return s;
  }

  // Verifies I1..I4 (I5 is a test-level check: stats().free_blocks == 1 && largest == pool_payload()).
  [[nodiscard]] bool check_invariants() const noexcept {
    if (!valid()) {
      return false;
    }
    std::size_t walked_free = 0;
    const Block* prev = nullptr;
    for (const Block* b = state_.first; b != state_.sentinel; b = next_phys(b)) {
      if (b->prev_phys != prev || size_of(b) % tlsf::kAlign != 0 || size_of(b) < kMinPayload) {
        return false;
      }
      if (prev_free_bit(b) != (prev != nullptr && is_free(prev))) {
        return false;
      }
      if (prev != nullptr && is_free(prev) && is_free(b)) {
        return false;  // I1
      }
      if (is_free(b)) {
        ++walked_free;
        if (!in_list(b)) {
          return false;  // I3
        }
      }
      prev = b;
    }
    if (state_.sentinel->prev_phys != prev || prev_free_bit(state_.sentinel) != (prev != nullptr && is_free(prev))) {
      return false;  // I4 at the pool end
    }
    std::size_t listed_free = 0;
    for (unsigned fl = 0; fl < tlsf::kFLCount; ++fl) {
      const bool fl_bit = (state_.bitmaps.fl >> fl) & 1u;
      if (fl_bit != (state_.bitmaps.sl[fl] != 0)) {
        return false;  // I2 (first level)
      }
      for (unsigned sl = 0; sl < tlsf::kSLCount; ++sl) {
        const bool sl_bit = (state_.bitmaps.sl[fl] >> sl) & 1u;
        if (sl_bit != (state_.heads[fl][sl] != nullptr)) {
          return false;  // I2 (second level)
        }
        for (const Block* f = state_.heads[fl][sl]; f != nullptr; f = links(f)->next_free) {
          ++listed_free;
        }
      }
    }
    return listed_free == walked_free;
  }

 private:
  struct Block {
    Block* prev_phys;            // valid for every block; nullptr only for the first
    std::size_t size_and_flags;  // payload bytes | kFreeBit | kPrevFreeBit
  };
  struct FreeLinks {
    Block* next_free;
    Block* prev_free;
  };
  static_assert(sizeof(Block) == kHeaderBytes && std::is_trivially_copyable_v<Block>);
  static_assert(sizeof(FreeLinks) == kMinPayload && std::is_trivially_copyable_v<FreeLinks>);

  static constexpr std::size_t kFreeBit = 1u;
  static constexpr std::size_t kPrevFreeBit = 2u;
  static constexpr std::size_t kFlagMask = kFreeBit | kPrevFreeBit;

  struct State {
    tlsf::Bitmaps bitmaps{};
    Block* heads[tlsf::kFLCount][tlsf::kSLCount] = {};
    Block* first = nullptr;
    Block* sentinel = nullptr;
    std::size_t pool_payload = 0;
  };

  [[nodiscard]] static constexpr std::size_t round_up(std::size_t n) noexcept {
    return (n + (tlsf::kAlign - 1u)) & ~(tlsf::kAlign - 1u);
  }
  [[nodiscard]] static std::size_t size_of(const Block* b) noexcept { return b->size_and_flags & ~kFlagMask; }
  [[nodiscard]] static bool is_free(const Block* b) noexcept { return (b->size_and_flags & kFreeBit) != 0; }
  [[nodiscard]] static bool prev_free_bit(const Block* b) noexcept { return (b->size_and_flags & kPrevFreeBit) != 0; }
  static void set_size(Block* b, std::size_t size) noexcept {
    b->size_and_flags = size | (b->size_and_flags & kFlagMask);
  }
  [[nodiscard]] static std::byte* payload_of(Block* b) noexcept {
    return reinterpret_cast<std::byte*>(b) + kHeaderBytes;
  }
  [[nodiscard]] static Block* next_phys(Block* b) noexcept {
    return std::launder(reinterpret_cast<Block*>(payload_of(b) + size_of(b)));
  }
  [[nodiscard]] static const Block* next_phys(const Block* b) noexcept {
    return std::launder(reinterpret_cast<const Block*>(reinterpret_cast<const std::byte*>(b) + kHeaderBytes + size_of(b)));
  }
  [[nodiscard]] static FreeLinks* links(Block* b) noexcept {
    return std::launder(reinterpret_cast<FreeLinks*>(payload_of(b)));
  }
  [[nodiscard]] static const FreeLinks* links(const Block* b) noexcept {
    return std::launder(reinterpret_cast<const FreeLinks*>(reinterpret_cast<const std::byte*>(b) + kHeaderBytes));
  }
  // Sets this block's free bit AND mirrors it into the next block's prev-free bit (I4).
  static void set_free(Block* b, bool free) noexcept {
    Block* next = next_phys(b);
    if (free) {
      b->size_and_flags |= kFreeBit;
      next->size_and_flags |= kPrevFreeBit;
    } else {
      b->size_and_flags &= ~kFreeBit;
      next->size_and_flags &= ~kPrevFreeBit;
    }
  }

  void insert_free(Block* b) noexcept {
    const tlsf::Index i = tlsf::mapping_insert(size_of(b));
    Block* head = state_.heads[i.fl][i.sl];
    ::new (static_cast<void*>(payload_of(b))) FreeLinks{head, nullptr};
    if (head != nullptr) {
      links(head)->prev_free = b;
    }
    state_.heads[i.fl][i.sl] = b;
    state_.bitmaps.sl[i.fl] |= 1u << i.sl;
    state_.bitmaps.fl |= std::uint64_t{1} << i.fl;
  }

  void remove_free(Block* b) noexcept {
    const tlsf::Index i = tlsf::mapping_insert(size_of(b));
    FreeLinks* l = links(b);
    if (l->next_free != nullptr) {
      links(l->next_free)->prev_free = l->prev_free;
    }
    if (l->prev_free != nullptr) {
      links(l->prev_free)->next_free = l->next_free;
    } else {
      state_.heads[i.fl][i.sl] = l->next_free;
      if (l->next_free == nullptr) {
        state_.bitmaps.sl[i.fl] &= ~(1u << i.sl);
        if (state_.bitmaps.sl[i.fl] == 0) {
          state_.bitmaps.fl &= ~(std::uint64_t{1} << i.fl);
        }
      }
    }
  }

  [[nodiscard]] bool in_list(const Block* b) const noexcept {
    const tlsf::Index i = tlsf::mapping_insert(size_of(b));
    for (const Block* f = state_.heads[i.fl][i.sl]; f != nullptr; f = links(f)->next_free) {
      if (f == b) {
        return true;
      }
    }
    return false;
  }

  // Header of `ptr` if it plausibly starts a block of this pool, else nullptr.
  [[nodiscard]] Block* checked_block(const void* ptr) const noexcept {
    if (!valid() || ptr == nullptr) {
      return nullptr;
    }
    const auto p = reinterpret_cast<std::uintptr_t>(ptr);
    const auto lo = reinterpret_cast<std::uintptr_t>(state_.first) + kHeaderBytes;
    const auto hi = reinterpret_cast<std::uintptr_t>(state_.sentinel);
    if (p < lo || p >= hi || (p - lo) % tlsf::kAlign != 0) {
      return nullptr;
    }
    Block* b = std::launder(reinterpret_cast<Block*>(const_cast<std::byte*>(static_cast<const std::byte*>(ptr)) - kHeaderBytes));
    const std::size_t size = size_of(b);
    if (size % tlsf::kAlign != 0 || size < kMinPayload || size > hi - p) {
      return nullptr;
    }
    if (next_phys(b)->prev_phys != b) {
      return nullptr;
    }
    return b;
  }

  State state_{};
};

}  // namespace engine::memory

#endif  // ENGINE_TEMPLATE_TLSF_ALLOCATOR_H
