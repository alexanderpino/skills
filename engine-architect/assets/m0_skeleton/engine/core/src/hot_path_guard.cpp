// Global operator new/delete replacement for the hot-path guard. This translation unit also
// defines HotPathScope, so any program that uses HOT_PATH_SCOPE links it (and the replacement)
// in from the static library; there is no way to use the macro and silently lose the guard.

#include <engine/core/hot_path_guard.h>

#include <atomic>
#include <cstddef>
#include <cstdlib>
#include <new>

#include <engine/platform/debug.h>
#include <engine/platform/memory.h>

namespace engine::core {
namespace {

// constinit: no dynamic initialisation, so operator new may run before main() or during thread
// teardown and still see valid state.
constinit thread_local std::uint32_t t_depth = 0;
constinit std::atomic<std::uint64_t> g_violations{0};
constinit std::atomic<bool> g_fatal{false};

}  // namespace

HotPathScope::HotPathScope() noexcept { ++t_depth; }
HotPathScope::~HotPathScope() { --t_depth; }

std::uint32_t hot_path_depth() noexcept { return t_depth; }
std::uint64_t hot_path_violations() noexcept { return g_violations.load(std::memory_order_relaxed); }
void reset_hot_path_violations() noexcept { g_violations.store(0, std::memory_order_relaxed); }
void set_hot_path_fatal(bool fatal) noexcept { g_fatal.store(fatal, std::memory_order_relaxed); }

namespace detail {
void note_heap_allocation() noexcept {
  if (t_depth > 0) {
    g_violations.fetch_add(1, std::memory_order_relaxed);
    if (g_fatal.load(std::memory_order_relaxed)) {
      pal::fatal_abort("heap allocation inside HOT_PATH_SCOPE");
    }
  }
}
}  // namespace detail

}  // namespace engine::core

#if ENGINE_HOT_PATH_GUARD

namespace {

void* guarded_malloc(std::size_t size) noexcept {
  engine::core::detail::note_heap_allocation();
  return std::malloc(size == 0 ? 1 : size);  // NOLINT(cppcoreguidelines-no-malloc)
}

void* guarded_aligned(std::size_t size, std::align_val_t alignment) noexcept {
  engine::core::detail::note_heap_allocation();
  return engine::pal::aligned_malloc(size, static_cast<std::size_t>(alignment));
}

// Engine code does not use exceptions, so allocation failure in the throwing overloads aborts
// with a message instead of throwing std::bad_alloc.
void* must(void* p) noexcept {
  if (p == nullptr) {
    engine::pal::fatal_abort("operator new: out of memory");
  }
  return p;
}

}  // namespace

// NOLINTBEGIN(cppcoreguidelines-no-malloc,misc-new-delete-overloads)
void* operator new(std::size_t size) { return must(guarded_malloc(size)); }
void* operator new[](std::size_t size) { return must(guarded_malloc(size)); }
void* operator new(std::size_t size, const std::nothrow_t&) noexcept { return guarded_malloc(size); }
void* operator new[](std::size_t size, const std::nothrow_t&) noexcept { return guarded_malloc(size); }
void* operator new(std::size_t size, std::align_val_t al) { return must(guarded_aligned(size, al)); }
void* operator new[](std::size_t size, std::align_val_t al) { return must(guarded_aligned(size, al)); }
void* operator new(std::size_t size, std::align_val_t al, const std::nothrow_t&) noexcept {
  return guarded_aligned(size, al);
}
void* operator new[](std::size_t size, std::align_val_t al, const std::nothrow_t&) noexcept {
  return guarded_aligned(size, al);
}

void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }
void operator delete(void* p, const std::nothrow_t&) noexcept { std::free(p); }
void operator delete[](void* p, const std::nothrow_t&) noexcept { std::free(p); }
void operator delete(void* p, std::align_val_t) noexcept { engine::pal::aligned_free(p); }
void operator delete[](void* p, std::align_val_t) noexcept { engine::pal::aligned_free(p); }
void operator delete(void* p, std::size_t, std::align_val_t) noexcept { engine::pal::aligned_free(p); }
void operator delete[](void* p, std::size_t, std::align_val_t) noexcept { engine::pal::aligned_free(p); }
void operator delete(void* p, std::align_val_t, const std::nothrow_t&) noexcept { engine::pal::aligned_free(p); }
void operator delete[](void* p, std::align_val_t, const std::nothrow_t&) noexcept { engine::pal::aligned_free(p); }
// NOLINTEND(cppcoreguidelines-no-malloc,misc-new-delete-overloads)

#endif  // ENGINE_HOT_PATH_GUARD
