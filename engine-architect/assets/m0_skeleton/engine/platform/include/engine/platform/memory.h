#pragma once
// Aligned raw-memory primitives. MSVC has no std::aligned_alloc and needs _aligned_malloc /
// _aligned_free; that platform split lives here so engine_core never sees it.

#include <cstddef>

namespace engine::pal {

// alignment must be a power of two; size 0 is promoted to 1 so the result is unique.
// Returns nullptr on failure or invalid alignment. Free only with aligned_free().
[[nodiscard]] void* aligned_malloc(std::size_t size, std::size_t alignment) noexcept;
void aligned_free(void* ptr) noexcept;

}  // namespace engine::pal
