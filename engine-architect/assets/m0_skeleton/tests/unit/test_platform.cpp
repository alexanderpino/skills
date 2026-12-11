// engine_pal: expected polyfill, platform constants, file I/O, headless surface, clock.
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>

#include <engine/platform/clock.h>
#include <engine/platform/expected.h>
#include <engine/platform/file.h>
#include <engine/platform/memory.h>
#include <engine/platform/platform.h>
#include <engine/platform/window.h>

#include "engine_test.h"

namespace pf = engine::polyfill;
using engine::pal::PalError;

namespace {

enum class E : std::uint8_t { Bad, Worse };

std::string temp_path(const char* name) {
  // Tests run with the build tree as working directory (set by CTest), never the source tree.
  return std::string("engine_test_") + name;
}

}  // namespace

// ---- polyfill: tested directly so it is exercised even where engine::expected = std::expected --

TEST_CASE("unit/expected/polyfill value and error") {
  pf::expected<int, E> ok = 7;
  CHECK(ok.has_value());
  CHECK(static_cast<bool>(ok));
  CHECK_EQ(*ok, 7);
  CHECK_EQ(ok.value(), 7);
  CHECK_EQ(ok.value_or(3), 7);
  pf::expected<int, E> bad = pf::unexpected(E::Worse);
  CHECK(!bad.has_value());
  CHECK(bad.error() == E::Worse);
  CHECK_EQ(bad.value_or(3), 3);
}

TEST_CASE("unit/expected/polyfill non-trivial payload copy and move") {
  pf::expected<std::vector<int>, std::string> a = std::vector<int>{1, 2, 3};
  pf::expected<std::vector<int>, std::string> b = a;
  CHECK_EQ(b->size(), 3u);
  pf::expected<std::vector<int>, std::string> c = std::move(a);
  CHECK_EQ(c->size(), 3u);
  pf::expected<std::vector<int>, std::string> err = pf::unexpected(std::string("boom"));
  c = err;
  CHECK(!c.has_value());
  CHECK_EQ(c.error(), std::string("boom"));
  c = b;
  CHECK(c.has_value());
  CHECK_EQ((*c)[2], 3);
  pf::expected<std::unique_ptr<int>, E> owned = std::make_unique<int>(5);
  auto moved = std::move(owned);
  CHECK_EQ(**moved, 5);
}

TEST_CASE("unit/expected/polyfill and_then and transform") {
  pf::expected<int, E> ok = 4;
  auto doubled = ok.transform([](int v) { return v * 2; });
  CHECK_EQ(*doubled, 8);
  auto chained = ok.and_then([](int v) -> pf::expected<long, E> { return static_cast<long>(v) + 1; });
  CHECK_EQ(*chained, 5L);
  pf::expected<int, E> bad = pf::unexpected(E::Bad);
  bool called = false;
  auto skipped = bad.and_then([&](int) -> pf::expected<int, E> {
    called = true;
    return 0;
  });
  CHECK(!called);
  CHECK(skipped.error() == E::Bad);
  auto t = bad.transform([](int v) { return v + 1; });
  CHECK(!t.has_value());
  auto to_void = ok.transform([](int) {});
  CHECK(to_void.has_value());
}

TEST_CASE("unit/expected/polyfill void specialisation") {
  pf::expected<void, E> ok;
  CHECK(ok.has_value());
  pf::expected<void, E> bad = pf::unexpected(E::Worse);
  CHECK(!bad.has_value());
  CHECK(bad.error() == E::Worse);
  int hits = 0;
  auto r = ok.and_then([&]() -> pf::expected<void, E> {
    ++hits;
    return {};
  });
  CHECK(r.has_value());
  auto r2 = bad.and_then([&]() -> pf::expected<void, E> {
    ++hits;
    return {};
  });
  CHECK(!r2.has_value());
  CHECK_EQ(hits, 1);
  auto value = ok.transform([] { return 42; });
  CHECK_EQ(*value, 42);
  pf::expected<void, E> copy = bad;
  CHECK(copy.error() == E::Worse);
}

TEST_CASE("unit/expected/engine alias behaves like std") {
  engine::expected<int, E> ok = 1;
  engine::expected<int, E> bad = engine::unexpected(E::Bad);
  CHECK(ok.has_value());
  CHECK(!bad.has_value());
  CHECK_EQ(ok.and_then([](int v) -> engine::expected<int, E> { return v + 1; }).value(), 2);
}

// ---- platform constants ---------------------------------------------------------------------

TEST_CASE("unit/platform/constants are coherent") {
  using namespace engine::pal;
  CHECK(kCacheLineBytes == 64 || kCacheLineBytes == 128);
  if constexpr (kOs == Os::Apple && kArch == Arch::Arm64) {
    CHECK_EQ(kCacheLineBytes, 128u);
  } else {
    CHECK_EQ(kCacheLineBytes, 64u);
  }
  CHECK(std::string(os_name(kOs)).size() > 0);
  CHECK(std::string(arch_name(kArch)).size() > 0);
  CHECK(std::string(compiler_name(kCompiler)) != "unknown");
}

TEST_CASE("unit/platform/clock is monotonic") {
  const auto a = engine::pal::now_ns();
  const auto b = engine::pal::now_ns();
  CHECK(b >= a);
}

TEST_CASE("unit/platform/file round trip") {
  const std::string path = temp_path("roundtrip.bin");
  const std::vector<std::byte> data{std::byte{0}, std::byte{1}, std::byte{255}, std::byte{'\n'}};
  REQUIRE(engine::pal::write_file(path, data).has_value());
  auto back = engine::pal::read_file(path);
  REQUIRE(back.has_value());
  CHECK(*back == data);
  (void)std::remove(path.c_str());
}

TEST_CASE("unit/platform/aligned allocation") {
  void* p = engine::pal::aligned_malloc(100, 256);
  REQUIRE(p != nullptr);
  CHECK_EQ(reinterpret_cast<std::uintptr_t>(p) % 256u, 0u);
  engine::pal::aligned_free(p);
}

TEST_CASE("unit/platform/headless surface") {
  auto s = engine::pal::create_headless_surface(256, 144);
  REQUIRE(s.has_value());
  CHECK_EQ(s->width, 256u);
  CHECK(s->headless);
}

// ---- degenerate inputs ----------------------------------------------------------------------

TEST_CASE("degenerate/platform/empty path and missing file") {
  CHECK(engine::pal::read_file("").error() == PalError::InvalidArgument);
  CHECK(engine::pal::read_file("definitely/not/here.bin").error() == PalError::NotFound);
  CHECK(engine::pal::write_file("", {}).error() == PalError::InvalidArgument);
  CHECK(engine::pal::write_file("no_such_dir/x/y.bin", {}).error() == PalError::IoError);
}

TEST_CASE("degenerate/platform/empty file round trip") {
  const std::string path = temp_path("empty.bin");
  REQUIRE(engine::pal::write_file(path, {}).has_value());
  auto back = engine::pal::read_file(path);
  REQUIRE(back.has_value());
  CHECK(back->empty());
  (void)std::remove(path.c_str());
}

TEST_CASE("degenerate/platform/surface bounds") {
  using engine::pal::create_headless_surface;
  using engine::pal::kMaxSurfaceDim;
  CHECK(create_headless_surface(0, 144).error() == PalError::InvalidArgument);
  CHECK(create_headless_surface(256, 0).error() == PalError::InvalidArgument);
  CHECK(create_headless_surface(kMaxSurfaceDim + 1, 1).error() == PalError::InvalidArgument);
  CHECK(create_headless_surface(UINT32_MAX, UINT32_MAX).error() == PalError::InvalidArgument);
  CHECK(create_headless_surface(kMaxSurfaceDim, kMaxSurfaceDim).has_value());
  CHECK(create_headless_surface(1, 1).has_value());
}

TEST_CASE("degenerate/platform/aligned allocation arguments") {
  CHECK(engine::pal::aligned_malloc(16, 0) == nullptr);
  CHECK(engine::pal::aligned_malloc(16, 3) == nullptr);
  CHECK(engine::pal::aligned_malloc(SIZE_MAX, 64) == nullptr);
  void* z = engine::pal::aligned_malloc(0, 16);
  CHECK(z != nullptr);
  engine::pal::aligned_free(z);
  engine::pal::aligned_free(nullptr);
}

TEST_CASE("degenerate/expected/value_or on error with conversion") {
  pf::expected<double, E> bad = pf::unexpected(E::Bad);
  CHECK_EQ(bad.value_or(2), 2.0);
}

ENGINE_TEST_MAIN()
