// Gives ThreadSanitizer real concurrency to check: per-thread LinearAllocator + PCG32 on four
// std::threads, shared state only through atomics, results compared with a serial recomputation.
// A data race introduced into these primitives (or their shared counters) fails the tsan gate.
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <thread>
#include <vector>

#include <engine/core/allocator.h>
#include <engine/core/assert.h>
#include <engine/core/hash.h>
#include <engine/core/hot_path_guard.h>
#include <engine/core/random.h>

#include "engine_test.h"

using namespace engine::core;

namespace {

constexpr std::size_t kThreads = 4;
constexpr std::size_t kIterations = 2000;

// The work each thread does; also run serially to produce the expected digest.
std::uint64_t worker(std::size_t index, std::span<std::byte> arena, std::atomic<std::uint64_t>& total_allocs) {
  LinearAllocator alloc(arena);
  Pcg32 rng(1000u + index, index);
  StateHasher h;
  for (std::size_t i = 0; i < kIterations; ++i) {
    ScopedMarker scope(alloc);
    const std::uint32_t n = 1 + rng.next_bounded(64);
    auto values = allocate_array<std::uint32_t>(alloc, n, AllocTag::Sim);
    if (!values) {
      return 0;
    }
    for (auto& v : *values) {
      v = rng.next();
    }
    for (const auto v : *values) {
      h.add(v);
    }
    total_allocs.fetch_add(1, std::memory_order_relaxed);
  }
  return h.digest();
}

}  // namespace

TEST_CASE("threading/allocator and pcg32 per thread match serial results") {
  std::vector<std::vector<std::byte>> arenas(kThreads, std::vector<std::byte>(4096));
  std::atomic<std::uint64_t> allocs{0};
  std::array<std::uint64_t, kThreads> parallel{};
  {
    std::vector<std::thread> threads;
    threads.reserve(kThreads);
    for (std::size_t t = 0; t < kThreads; ++t) {
      threads.emplace_back([&, t] { parallel[t] = worker(t, arenas[t], allocs); });
    }
    for (auto& th : threads) {
      th.join();
    }
  }
  CHECK_EQ(allocs.load(), kThreads * kIterations);
  std::atomic<std::uint64_t> serial_allocs{0};
  for (std::size_t t = 0; t < kThreads; ++t) {
    CHECK(parallel[t] != 0u);
    CHECK_EQ(parallel[t], worker(t, arenas[t], serial_allocs));
  }
}

TEST_CASE("threading/assert counters and hot-path depth are thread safe") {
  reset_assert_counts();
  const AssertHandler previous = set_assert_handler([](const AssertInfo&) noexcept {});
  std::vector<std::thread> threads;
  std::atomic<int> depth_errors{0};
  for (std::size_t t = 0; t < kThreads; ++t) {
    threads.emplace_back([&] {
      for (int i = 0; i < 500; ++i) {
        SHIP_ASSERT(i < 0, "counted from many threads");
        HOT_PATH_SCOPE();
        if (hot_path_depth() != 1u) {
          depth_errors.fetch_add(1);
        }
      }
    });
  }
  for (auto& th : threads) {
    th.join();
  }
  CHECK_EQ(assert_count(AssertTier::Ship), kThreads * 500u);
  CHECK_EQ(depth_errors.load(), 0);  // depth is thread_local: threads never see each other's scopes
  (void)set_assert_handler(previous);
}

ENGINE_TEST_MAIN()
