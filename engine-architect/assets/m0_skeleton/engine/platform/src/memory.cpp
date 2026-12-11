#include <engine/platform/memory.h>
#include <engine/platform/platform.h>

#include <cstdlib>

#if ENGINE_PAL_OS_WINDOWS
#include <malloc.h>
#endif

namespace engine::pal {

void* aligned_malloc(std::size_t size, std::size_t alignment) noexcept {
  if (alignment == 0 || (alignment & (alignment - 1)) != 0) {
    return nullptr;
  }
  if (alignment < sizeof(void*)) {
    alignment = sizeof(void*);
  }
  if (size == 0) {
    size = 1;
  }
  // std::aligned_alloc requires size to be a multiple of alignment.
  const std::size_t rounded = (size + alignment - 1) & ~(alignment - 1);
  if (rounded < size) {
    return nullptr;
  }
#if ENGINE_PAL_OS_WINDOWS
  return _aligned_malloc(rounded, alignment);
#else
  return std::aligned_alloc(alignment, rounded);
#endif
}

void aligned_free(void* ptr) noexcept {
#if ENGINE_PAL_OS_WINDOWS
  _aligned_free(ptr);
#else
  std::free(ptr);  // NOLINT(cppcoreguidelines-no-malloc): pairs with std::aligned_alloc
#endif
}

}  // namespace engine::pal
