#pragma once
// =============================================================================
// alloc_error.h — the one definition of engine::memory::AllocError (blueprint: core-memory-and-cpp23 §2)
//
// COPY TO: engine/memory/include/engine/memory/alloc_error.h
// INCLUDE AS: #include <engine/memory/alloc_error.h>
// TESTS GO TO: tests/unit/memory/alloc_error_test.cpp (labels: unit) — to_core() maps every value.
//
// Raw allocators in engine/memory/ (TlsfAllocator) return AllocError; the IAllocator adapters
// (TlsfResource, BudgetedLinearAllocator) translate it with to_core() at the seam, so engine code
// only ever sees core::Error. Tags are engine::core::AllocTag (M0 allocator.h); there is no second
// tag enum. Include this header; never copy the enum into another one (two copies drift into an
// ODR violation).
// =============================================================================

#include <cstdint>

#include <engine/core/result.h>

namespace engine::memory {

enum class AllocError : std::uint8_t {
  InvalidArgument,  // size 0, alignment not a power of two, unknown tag, null buffer
  OutOfMemory,      // the bounded range is exhausted (no heap fallback, by design)
  BudgetExceeded,   // the tag's budget would be exceeded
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

// Exhaustive translation at the IAllocator seam (blueprint table, core-memory §2).
[[nodiscard]] constexpr core::Error to_core(AllocError e) noexcept {
  switch (e) {
    case AllocError::InvalidArgument: return core::Error{core::ErrorCode::InvalidArgument, "alloc: invalid argument"};
    case AllocError::OutOfMemory: return core::Error{core::ErrorCode::OutOfMemory, "alloc: out of memory"};
    case AllocError::BudgetExceeded: return core::Error{core::ErrorCode::CapacityExceeded, "alloc: tag budget exceeded"};
    case AllocError::InvalidPointer: return core::Error{core::ErrorCode::InvalidArgument, "alloc: foreign pointer"};
    case AllocError::DoubleFree: return core::Error{core::ErrorCode::DoubleRelease, "alloc: double free"};
    case AllocError::InvalidMarker: return core::Error{core::ErrorCode::InvalidState, "alloc: stale or foreign marker"};
  }
  return core::Error{core::ErrorCode::InvalidState, "alloc: unknown AllocError"};
}

static_assert(to_core(AllocError::BudgetExceeded).code == core::ErrorCode::CapacityExceeded);
static_assert(to_core(AllocError::DoubleFree).code == core::ErrorCode::DoubleRelease);
static_assert(to_core(AllocError::InvalidMarker).code == core::ErrorCode::InvalidState);

}  // namespace engine::memory
