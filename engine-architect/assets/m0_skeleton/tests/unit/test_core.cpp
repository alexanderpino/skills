// engine_core: assertion tiers, Result, handles, strong ids, allocators, hot-path guard, clock,
// PCG32 known answers, state hashing, profiling ring.
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <memory>
#include <vector>

#include <engine/core/allocator.h>
#include <engine/core/assert.h>
#include <engine/core/handle.h>
#include <engine/core/hash.h>
#include <engine/core/hot_path_guard.h>
#include <engine/core/mock_clock.h>
#include <engine/core/profile.h>
#include <engine/core/random.h>
#include <engine/core/result.h>
#include <engine/core/strong_id.h>

#include "engine_test.h"

using namespace engine::core;

namespace {

int g_handler_calls = 0;
AssertTier g_last_tier = AssertTier::Dev;
void counting_handler(const AssertInfo& info) noexcept {
  ++g_handler_calls;
  g_last_tier = info.tier;
}

struct WidgetTag;
using WidgetPool = HandlePool<WidgetTag, int, 4>;

struct TextureTag;
struct MeshTag;
using TextureId = StrongID<TextureTag>;
using MeshId = StrongID<MeshTag, std::uint32_t>;

alignas(64) std::array<std::byte, 1024> g_arena{};

}  // namespace

// ---- assertion tiers -------------------------------------------------------------------------

TEST_CASE("unit/assert/ship assert counts and continues") {
  reset_assert_counts();
  g_handler_calls = 0;
  const AssertHandler previous = set_assert_handler(&counting_handler);
  int continued = 0;
  SHIP_ASSERT(1 + 1 == 3, "arithmetic is broken");
  ++continued;
  SHIP_ASSERT(true, "never fires");
  CHECK_EQ(continued, 1);
  CHECK_EQ(g_handler_calls, 1);
  CHECK(g_last_tier == AssertTier::Ship);
  CHECK_EQ(assert_count(AssertTier::Ship), 1u);
  (void)set_assert_handler(previous);
}

TEST_CASE("unit/assert/dev assert reaches handler only in dev builds") {
  reset_assert_counts();
  g_handler_calls = 0;
  const AssertHandler previous = set_assert_handler(&counting_handler);
  set_dev_assert_break(false);
  int side_effects = 0;
  // The condition is false; in ship builds it is not evaluated (sizeof is unevaluated).
  DEV_ASSERT(++side_effects < 0, "dev-only check");
  if constexpr (ENGINE_CONFIG_DEV != 0) {
    CHECK_EQ(g_handler_calls, 1);
    CHECK_EQ(side_effects, 1);
    CHECK_EQ(assert_count(AssertTier::Dev), 1u);
  } else {
    CHECK_EQ(g_handler_calls, 0);
    CHECK_EQ(side_effects, 0);
  }
  set_dev_assert_break(true);
  (void)set_assert_handler(previous);
}

// ---- Result ------------------------------------------------------------------------------------

TEST_CASE("unit/result/make_error and from_pal") {
  Result<int> r = make_error(ErrorCode::NotFound, "nope");
  CHECK(!r.has_value());
  CHECK(r.error().code == ErrorCode::NotFound);
  CHECK_EQ(std::string_view(to_string(ErrorCode::StaleHandle)), std::string_view("StaleHandle"));
  CHECK(from_pal(engine::pal::PalError::TooLarge).code == ErrorCode::OutOfRange);
}

// ---- handles -----------------------------------------------------------------------------------

TEST_CASE("unit/handle/acquire get release") {
  WidgetPool pool;
  auto a = pool.acquire(10);
  auto b = pool.acquire(20);
  REQUIRE(a.has_value());
  REQUIRE(b.has_value());
  CHECK_EQ(a->index, 0u);  // deterministic: lowest index first
  CHECK_EQ(b->index, 1u);
  CHECK_EQ(**pool.get(*a), 10);
  CHECK_EQ(pool.size(), 2u);
  CHECK(pool.release(*a).has_value());
  CHECK(!pool.contains(*a));
  CHECK_EQ(pool.size(), 1u);
  static_assert(std::is_trivially_copyable_v<Handle<WidgetTag>>);
}

TEST_CASE("unit/handle/generation bump makes old handles stale") {
  WidgetPool pool;
  auto a = pool.acquire(1);
  REQUIRE(a.has_value());
  REQUIRE(pool.release(*a).has_value());
  auto c = pool.acquire(2);  // reuses slot 0 with a new generation
  REQUIRE(c.has_value());
  CHECK_EQ(c->index, a->index);
  CHECK(c->generation != a->generation);
  CHECK(pool.get(*a).error().code == ErrorCode::StaleHandle);
  CHECK(pool.release(*a).error().code == ErrorCode::StaleHandle);
  CHECK_EQ(**pool.get(*c), 2);
}

TEST_CASE("degenerate/handle/double release null and out of range") {
  WidgetPool pool;
  auto a = pool.acquire(1);
  REQUIRE(a.has_value());
  REQUIRE(pool.release(*a).has_value());
  CHECK(pool.release(*a).error().code == ErrorCode::DoubleRelease);
  CHECK(pool.release(Handle<WidgetTag>{}).error().code == ErrorCode::InvalidArgument);
  CHECK(pool.get(Handle<WidgetTag>{}).error().code == ErrorCode::InvalidArgument);
  CHECK(pool.get(Handle<WidgetTag>{UINT32_MAX, 1}).error().code == ErrorCode::OutOfRange);
  CHECK(pool.release(Handle<WidgetTag>{4, 1}).error().code == ErrorCode::OutOfRange);
  CHECK(pool.get(Handle<WidgetTag>{0, UINT32_MAX}).error().code == ErrorCode::StaleHandle);
}

TEST_CASE("degenerate/handle/capacity exhaustion and generation wrap") {
  WidgetPool pool;
  for (int i = 0; i < 4; ++i) {
    CHECK(pool.acquire(i).has_value());
  }
  CHECK(pool.acquire(99).error().code == ErrorCode::CapacityExceeded);
  CHECK_EQ(WidgetPool::next_generation(1), 2u);
  CHECK_EQ(WidgetPool::next_generation(UINT32_MAX - 1), UINT32_MAX);
  CHECK_EQ(WidgetPool::next_generation(UINT32_MAX), 0u);  // 0 => slot retired, never wraps
}

// ---- strong ids --------------------------------------------------------------------------------

TEST_CASE("unit/strong_id/compile-time hashing and type safety") {
  constexpr TextureId albedo = TextureId::from_literal("textures/albedo");
  constexpr TextureId albedo2 = TextureId::from_literal("textures/albedo");
  constexpr TextureId normal = TextureId::from_literal("textures/normal");
  static_assert(albedo == albedo2 && albedo != normal && albedo.is_valid());
  static_assert(!std::is_convertible_v<TextureId, MeshId>, "ids of different tags must not mix");
  static_assert(TextureId::from_literal("a").value == fnv1a64(std::string_view("a")));
  constexpr MeshId small = MeshId::from_literal("mesh");
  static_assert(small.value == fnv1a32("mesh"));
  CHECK(albedo.value == fnv1a64(std::string_view("textures/albedo")));
  CHECK(!TextureId{}.is_valid());
}

TEST_CASE("unit/hash/fnv1a known answers") {
  // Reference values of the FNV-1a specification.
  CHECK_EQ(fnv1a64(std::string_view("")), 0xcbf29ce484222325ull);
  CHECK_EQ(fnv1a64(std::string_view("a")), 0xaf63dc4c8601ec8cull);
  CHECK_EQ(fnv1a32(""), 0x811c9dc5u);
  CHECK_EQ(fnv1a32("a"), 0xe40c292cu);
}

// ---- allocator -----------------------------------------------------------------------------------

TEST_CASE("unit/allocator/alignment and stats") {
  LinearAllocator a(g_arena);
  auto p1 = a.allocate(3, 1, AllocTag::Core);
  auto p2 = a.allocate(16, 16, AllocTag::Render);
  REQUIRE(p1.has_value());
  REQUIRE(p2.has_value());
  CHECK_EQ(reinterpret_cast<std::uintptr_t>(*p2) % 16u, 0u);
  CHECK_EQ(a.stats(AllocTag::Core).allocations, 1u);
  CHECK_EQ(a.stats(AllocTag::Render).bytes, 16u);
  CHECK_EQ(a.stats(AllocTag::Physics).allocations, 0u);
  CHECK(a.used() >= 19u);
  CHECK_EQ(a.high_water(), a.used());
}

TEST_CASE("unit/allocator/marker rewind and scoped marker") {
  LinearAllocator a(g_arena);
  REQUIRE(a.allocate(100, 8, AllocTag::Sim).has_value());
  const std::size_t before = a.used();
  {
    ScopedMarker scope(a);
    REQUIRE(a.allocate(500, 8, AllocTag::Sim).has_value());
    CHECK(a.used() > before);
  }
  CHECK_EQ(a.used(), before);
  const auto m = a.marker();
  REQUIRE(a.allocate(10, 1, AllocTag::Sim).has_value());
  CHECK(a.rewind(m).has_value());
  CHECK_EQ(a.used(), before);
}

TEST_CASE("unit/allocator/typed arrays are value initialised") {
  LinearAllocator a(g_arena);
  auto span = allocate_array<std::uint32_t>(a, 16, AllocTag::Debug);
  REQUIRE(span.has_value());
  CHECK_EQ(span->size(), 16u);
  CHECK_EQ((*span)[15], 0u);
}

TEST_CASE("degenerate/allocator/zero size bad alignment overflow") {
  LinearAllocator a(g_arena);
  CHECK(a.allocate(0, 8, AllocTag::Core).error().code == ErrorCode::InvalidArgument);
  CHECK(a.allocate(8, 0, AllocTag::Core).error().code == ErrorCode::InvalidArgument);
  CHECK(a.allocate(8, 3, AllocTag::Core).error().code == ErrorCode::InvalidArgument);
  CHECK(a.allocate(8, 8, static_cast<AllocTag>(200)).error().code == ErrorCode::InvalidArgument);
  CHECK(a.allocate(SIZE_MAX, 8, AllocTag::Core).error().code == ErrorCode::OutOfMemory);
  CHECK(a.allocate(SIZE_MAX - 3, 1, AllocTag::Core).error().code == ErrorCode::OutOfMemory);
  CHECK(a.allocate(8, std::size_t{1} << 62, AllocTag::Core).error().code == ErrorCode::OutOfMemory);
  CHECK(a.allocate(g_arena.size() + 1, 1, AllocTag::Core).error().code == ErrorCode::OutOfMemory);
  CHECK_EQ(a.used(), 0u);  // failed allocations consume nothing
  CHECK(a.allocate(g_arena.size(), 1, AllocTag::Core).has_value());  // exact fit at the boundary
  CHECK_EQ(a.remaining(), 0u);
  CHECK(a.allocate(1, 1, AllocTag::Core).error().code == ErrorCode::OutOfMemory);
  CHECK(allocate_array<std::uint64_t>(a, 0, AllocTag::Core).error().code == ErrorCode::InvalidArgument);
  CHECK(allocate_array<std::uint64_t>(a, SIZE_MAX, AllocTag::Core).error().code == ErrorCode::OutOfRange);
}

TEST_CASE("degenerate/allocator/null buffer and foreign or stale markers") {
  LinearAllocator inert(std::span<std::byte>{});
  CHECK(inert.allocate(1, 1, AllocTag::Core).error().code == ErrorCode::InvalidState);
  LinearAllocator a(g_arena);
  std::array<std::byte, 64> other_buf{};
  LinearAllocator b(other_buf);
  CHECK(a.rewind(b.marker()).error().code == ErrorCode::InvalidArgument);
  const auto m = a.marker();
  a.reset();
  CHECK(a.rewind(m).error().code == ErrorCode::InvalidState);
  REQUIRE(a.allocate(8, 1, AllocTag::Core).has_value());
  const auto ahead = a.marker();
  REQUIRE(a.rewind(a.marker()).has_value());
  const auto start = LinearAllocator::Marker{&a, 0, ahead.epoch};
  REQUIRE(a.rewind(start).has_value());
  CHECK(a.rewind(ahead).error().code == ErrorCode::InvalidArgument);  // ahead of current offset
}

// ---- hot-path guard ----------------------------------------------------------------------------

// Why the sink: C++14 lets the optimizer elide a new-expression whose result never escapes (Clang
// does this at -O1 and above), which would hide the allocation from the guard and make the counts
// below compiler-dependent. Storing the pointer through a volatile makes it escape.
namespace {
void* volatile g_alloc_sink = nullptr;
}  // namespace

TEST_CASE("unit/hot_path/allocations inside scope are counted") {
  reset_hot_path_violations();
  CHECK_EQ(hot_path_depth(), 0u);
  {
    HOT_PATH_SCOPE();
    CHECK_EQ(hot_path_depth(), 1u);
    auto p = std::make_unique<int>(1);  // deliberate violation
    g_alloc_sink = p.get();
    CHECK_EQ(*p, 1);
    std::vector<double> v(32);
    g_alloc_sink = v.data();
    CHECK_EQ(v.size(), 32u);
  }
  CHECK_EQ(hot_path_depth(), 0u);
  if constexpr (kHotPathGuardEnabled) {
    CHECK_EQ(hot_path_violations(), 2u);
  } else {
    CHECK_EQ(hot_path_violations(), 0u);
  }
  auto outside = std::make_unique<int>(2);  // not in a hot path: not counted
  g_alloc_sink = outside.get();
  CHECK_EQ(*outside, 2);
  if constexpr (kHotPathGuardEnabled) {
    CHECK_EQ(hot_path_violations(), 2u);
  }
  reset_hot_path_violations();
}

TEST_CASE("unit/hot_path/over-aligned new is routed through the guard") {
  reset_hot_path_violations();
  struct alignas(128) Wide {
    std::array<float, 32> v{};
  };
  {
    HOT_PATH_SCOPE();
    auto w = std::make_unique<Wide>();
    g_alloc_sink = w.get();
    CHECK_EQ(reinterpret_cast<std::uintptr_t>(w.get()) % 128u, 0u);
  }
  if constexpr (kHotPathGuardEnabled) {
    CHECK_EQ(hot_path_violations(), 1u);
  }
  g_alloc_sink = nullptr;
  reset_hot_path_violations();
}

// ---- clock ---------------------------------------------------------------------------------------

TEST_CASE("unit/clock/mock clock steps exactly") {
  MockClock c(100);
  const IClock& ic = c;
  CHECK_EQ(ic.now_ns(), 100u);
  c.advance_ns(16'666'667);
  CHECK_EQ(c.now_ns(), 16'666'767u);
  c.set_ns(5);
  CHECK_EQ(c.now_ns(), 5u);
  SystemClock s;
  CHECK(s.now_ns() > 0u);
}

TEST_CASE("degenerate/clock/advance saturates at UINT64_MAX") {
  MockClock c(std::numeric_limits<std::uint64_t>::max() - 1);
  c.advance_ns(10);
  CHECK_EQ(c.now_ns(), std::numeric_limits<std::uint64_t>::max());
  c.advance_ns(0);
  CHECK_EQ(c.now_ns(), std::numeric_limits<std::uint64_t>::max());
}

// ---- random --------------------------------------------------------------------------------------

TEST_CASE("unit/random/pcg32 known-answer sequence") {
  Pcg32 rng(42u, 54u);
  const std::array<std::uint32_t, 6> expected{0xa15c02b7u, 0x7b47f409u, 0xba1d3330u,
                                              0x83d2f293u, 0xbfa4784bu, 0xcbed606eu};
  for (const std::uint32_t e : expected) {
    CHECK_EQ(rng.next(), e);
  }
}

TEST_CASE("unit/random/bounded and float ranges") {
  Pcg32 rng(7u);
  for (int i = 0; i < 1000; ++i) {
    CHECK(rng.next_bounded(6) < 6u);
    const float f = rng.next_float01();
    CHECK(f >= 0.f && f < 1.f);
    const float r = rng.next_float_range(-2.f, 3.f);
    CHECK(r >= -2.f && r < 3.f);
  }
  Pcg32 a(99u);
  Pcg32 b(99u);
  CHECK_EQ(a.next(), b.next());
}

TEST_CASE("unit/random/mock random scripted") {
  const std::array<std::uint32_t, 3> seq{1, 2, 3};
  MockRandom m(seq);
  IRandom& r = m;
  CHECK_EQ(r.next_u32(), 1u);
  CHECK_EQ(r.next_u32(), 2u);
  CHECK_EQ(r.next_u32(), 3u);
  CHECK_EQ(r.next_u32(), 1u);
}

TEST_CASE("degenerate/random/zero bound inverted range empty mock") {
  Pcg32 rng(1u);
  CHECK_EQ(rng.next_bounded(0), 0u);
  CHECK_EQ(rng.next_bounded(1), 0u);
  CHECK(rng.next_bounded(UINT32_MAX) < UINT32_MAX);
  CHECK_EQ(rng.next_float_range(5.f, 5.f), 5.f);
  CHECK_EQ(rng.next_float_range(5.f, -5.f), 5.f);
  MockRandom empty(std::span<const std::uint32_t>{});
  CHECK_EQ(empty.next_u32(), 0u);
}

// ---- state hashing -------------------------------------------------------------------------------

TEST_CASE("unit/hash/state hasher is order and value sensitive") {
  StateHasher a;
  StateHasher b;
  a.add(std::uint32_t{1});
  a.add(std::uint32_t{2});
  b.add(std::uint32_t{2});
  b.add(std::uint32_t{1});
  CHECK(a.digest() != b.digest());
  StateHasher c;
  c.add(std::uint32_t{1});
  c.add(std::uint32_t{2});
  CHECK_EQ(a.digest(), c.digest());
}

TEST_CASE("degenerate/hash/negative zero and NaN canonicalisation") {
  StateHasher pz;
  StateHasher nz;
  pz.add(0.0f);
  nz.add(-0.0f);
  CHECK_EQ(pz.digest(), nz.digest());
  StateHasher n1;
  StateHasher n2;
  n1.add(std::numeric_limits<float>::quiet_NaN());
  n2.add(std::bit_cast<float>(0xffc00123u));  // negative NaN with a payload
  CHECK_EQ(n1.digest(), n2.digest());
  CHECK_EQ(StateHasher::canonical_bits(std::bit_cast<double>(0xfff0000000000001ull)), StateHasher::kCanonicalNan64);
  CHECK_EQ(StateHasher::canonical_bits(-0.0), 0u);
  StateHasher inf;
  inf.add(std::numeric_limits<float>::infinity());
  CHECK(inf.digest() != n1.digest());
  StateHasher empty;
  CHECK_EQ(empty.digest(), kFnv1a64Offset);
  StateHasher ext;
  ext.add(std::numeric_limits<std::int64_t>::min());
  ext.add(std::numeric_limits<std::uint64_t>::max());
  ext.add(true);
  CHECK(ext.digest() != empty.digest());
}

// ---- profiling ring ------------------------------------------------------------------------------

TEST_CASE("unit/profile/ring keeps the most recent events") {
  profile_reset();
  for (std::uint64_t i = 0; i < kProfileRingCapacity + 10; ++i) {
    profile_record(ProfileEvent{"evt", i, i + 1, 0});
  }
  CHECK_EQ(profile_event_count(), kProfileRingCapacity + 10);
  std::vector<ProfileEvent> out(kProfileRingCapacity);
  const std::size_t n = profile_snapshot(out);
  CHECK_EQ(n, kProfileRingCapacity);
  CHECK_EQ(out[0].begin_ns, 10u);
  CHECK_EQ(out[n - 1].begin_ns, kProfileRingCapacity + 9);
  profile_reset();
  {
    PROFILE_SCOPE("zone");
  }
  CHECK_EQ(profile_event_count(), kProfileEnabled ? 1u : 0u);
  profile_reset();
}

TEST_CASE("degenerate/profile/empty snapshot span") {
  profile_reset();
  profile_record(ProfileEvent{"x", 1, 2, 0});
  CHECK_EQ(profile_snapshot(std::span<ProfileEvent>{}), 0u);
  profile_reset();
}

ENGINE_TEST_MAIN()
