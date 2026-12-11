// engine_world: entity storage, large-world coordinates, fixed timestep, extraction.
#include <cmath>
#include <cstdint>
#include <limits>
#include <memory>
#include <type_traits>

#include <engine/ecs/world.h>
#include <engine/ecs/world_position.h>
#include <engine/sim/extraction.h>
#include <engine/sim/fixed_timestep.h>

#include "engine_test.h"

using namespace engine;
using core::ErrorCode;

namespace {

ecs::Transform at(float x, float y) {
  ecs::Transform t;
  t.position = {static_cast<ecs::SimScalar>(x), static_cast<ecs::SimScalar>(y), 0};
  t.scale = 1.f;
  return t;
}

ecs::Renderable quad_renderable() {
  ecs::Renderable r;
  r.color = render::Rgba8{200, 100, 50, 255};
  r.primitive = render::Primitive::Quad;
  r.depth = 1.f;
  return r;
}

}  // namespace

// ---- world ---------------------------------------------------------------------------------------

TEST_CASE("unit/world/components are plain data") {
  static_assert(std::is_trivially_copyable_v<ecs::Transform> && std::is_standard_layout_v<ecs::Transform>);
  static_assert(std::is_trivially_copyable_v<ecs::Velocity> && std::is_standard_layout_v<ecs::Velocity>);
  static_assert(std::is_trivially_copyable_v<ecs::Renderable> && std::is_standard_layout_v<ecs::Renderable>);
  static_assert(std::is_same_v<ecs::SimScalar, std::conditional_t<ecs::kLargeWorld, double, float>>);
  CHECK(true);
}

TEST_CASE("unit/world/create destroy and stale entities") {
  auto w = std::make_unique<ecs::World>();
  auto a = w->create(at(1.f, 2.f), ecs::Velocity{1.f, 0.f, 0.f}, quad_renderable());
  auto b = w->create(at(3.f, 4.f), ecs::Velocity{}, quad_renderable());
  REQUIRE(a.has_value());
  REQUIRE(b.has_value());
  CHECK_EQ(w->size(), 2u);
  CHECK_EQ(static_cast<float>((*w->transform(*a))->position.y), 2.f);
  REQUIRE(w->destroy(*a).has_value());
  CHECK(!w->alive(*a));
  CHECK(w->transform(*a).error().code == ErrorCode::StaleHandle);
  CHECK(w->velocity(*a).error().code == ErrorCode::StaleHandle);
  CHECK(w->renderable(*a).error().code == ErrorCode::StaleHandle);
  CHECK(w->destroy(*a).error().code == ErrorCode::DoubleRelease);
  int visited = 0;
  w->for_each([&](ecs::Entity, ecs::Transform&, ecs::Velocity&, ecs::Renderable&) { ++visited; });
  CHECK_EQ(visited, 1);
}

TEST_CASE("unit/world/state hash tracks state") {
  auto w1 = std::make_unique<ecs::World>();
  auto w2 = std::make_unique<ecs::World>();
  REQUIRE(w1->create(at(1.f, 1.f), ecs::Velocity{}, quad_renderable()).has_value());
  REQUIRE(w2->create(at(1.f, 1.f), ecs::Velocity{}, quad_renderable()).has_value());
  CHECK_EQ(w1->state_hash(), w2->state_hash());
  w2->for_each([](ecs::Entity, ecs::Transform& t, ecs::Velocity&, ecs::Renderable&) { t.position.x += 1; });
  CHECK(w1->state_hash() != w2->state_hash());
}

TEST_CASE("degenerate/world/capacity null handle and negative zero") {
  auto w = std::make_unique<ecs::World>();
  for (std::size_t i = 0; i < ecs::kMaxEntities; ++i) {
    REQUIRE(w->create(at(0.f, 0.f), ecs::Velocity{}, quad_renderable()).has_value());
  }
  CHECK(w->create(at(0.f, 0.f), ecs::Velocity{}, quad_renderable()).error().code == ErrorCode::CapacityExceeded);
  CHECK(w->destroy(ecs::Entity{}).error().code == ErrorCode::InvalidArgument);
  CHECK(w->transform(ecs::Entity{UINT32_MAX, UINT32_MAX}).error().code == ErrorCode::StaleHandle);
  auto a = std::make_unique<ecs::World>();
  auto b = std::make_unique<ecs::World>();
  REQUIRE(a->create(at(0.f, 0.f), ecs::Velocity{}, quad_renderable()).has_value());
  REQUIRE(b->create(at(-0.f, -0.f), ecs::Velocity{-0.f, 0.f, 0.f}, quad_renderable()).has_value());
  CHECK_EQ(a->state_hash(), b->state_hash());  // -0.0 and +0.0 are the same state
}

// ---- large-world coordinates ---------------------------------------------------------------------

TEST_CASE("unit/lwc/camera relative keeps millimetres far from the origin") {
  const ecs::WorldPosition camera{10'000'000.0, 0.0, -10'000'000.0};
  const ecs::WorldPosition p{10'000'000.001, 2.0, -10'000'000.0};
  const ecs::Float3 rel = ecs::to_camera_relative(p, camera);
  CHECK(std::fabs(rel.x - 0.001f) < 1e-5f);
  CHECK_EQ(rel.y, 2.f);
  // The naive path (narrow first, subtract second) loses the millimetre entirely.
  const float naive = static_cast<float>(p.x) - static_cast<float>(camera.x);
  CHECK(std::fabs(naive - 0.001f) > 1e-4f);
}

TEST_CASE("degenerate/lwc/extreme and nan inputs") {
  const ecs::WorldPosition zero{};
  const ecs::Float3 z = ecs::to_camera_relative(zero, zero);
  CHECK_EQ(z.x, 0.f);
  const ecs::WorldPosition huge{std::numeric_limits<double>::max(), 0.0, 0.0};
  CHECK(std::isinf(ecs::to_camera_relative(huge, zero).x));  // overflow saturates to inf, no UB
  const ecs::WorldPosition nan{std::numeric_limits<double>::quiet_NaN(), 0.0, 0.0};
  CHECK(std::isnan(ecs::to_camera_relative(nan, zero).x));  // propagates; validated upstream
}

// ---- fixed timestep ------------------------------------------------------------------------------

TEST_CASE("unit/timestep/one step per exact frame and alpha") {
  auto ts = sim::FixedTimestep::create();
  REQUIRE(ts.has_value());
  // 1/60 s rounds to the same 16666667 ns as the step, so a 60 Hz frame is exactly one step.
  CHECK_EQ(ts->advance(1.0 / 60.0), 1u);
  CHECK_EQ(ts->alpha(), 0.0);
  auto exact = sim::FixedTimestep::create(sim::FixedTimestepConfig{0.01, 0.25, 8});
  REQUIRE(exact.has_value());
  CHECK_EQ(exact->advance(0.005), 0u);
  CHECK_EQ(exact->alpha(), 0.5);
  CHECK_EQ(exact->advance(0.015), 2u);
  CHECK_EQ(exact->alpha(), 0.0);
  CHECK_EQ(exact->total_steps(), 2u);
}

TEST_CASE("degenerate/timestep/nan negative inf and spiral of death") {
  auto ts = sim::FixedTimestep::create(sim::FixedTimestepConfig{0.01, 0.25, 4});
  REQUIRE(ts.has_value());
  CHECK_EQ(ts->advance(std::numeric_limits<double>::quiet_NaN()), 0u);
  CHECK_EQ(ts->advance(-1.0), 0u);
  CHECK_EQ(ts->invalid_dt_count(), 2u);
  CHECK_EQ(ts->advance(std::numeric_limits<double>::infinity()), 4u);  // clamped to 0.25 s, capped at 4
  CHECK_EQ(ts->clamped_dt_count(), 1u);
  CHECK_EQ(ts->dropped_ns(), 21u * 10'000'000u);  // 25 steps due, 4 run, 21 dropped
  CHECK_EQ(ts->advance(0.0), 0u);
  CHECK_EQ(ts->advance(1e300), 4u);
  CHECK(!sim::FixedTimestep::create(sim::FixedTimestepConfig{0.0, 0.25, 4}).has_value());
  CHECK(!sim::FixedTimestep::create(sim::FixedTimestepConfig{-1.0, 0.25, 4}).has_value());
  CHECK(!sim::FixedTimestep::create(sim::FixedTimestepConfig{0.5, 0.25, 4}).has_value());
  CHECK(!sim::FixedTimestep::create(sim::FixedTimestepConfig{0.01, 0.25, 0}).has_value());
  CHECK(!sim::FixedTimestep::create(
             sim::FixedTimestepConfig{std::numeric_limits<double>::quiet_NaN(), 0.25, 4})
             .has_value());
  CHECK(!sim::FixedTimestep::create(sim::FixedTimestepConfig{1e-12, 0.25, 4}).has_value());
}

// ---- extraction ------------------------------------------------------------------------------------

TEST_CASE("unit/extraction/interpolates and goes camera relative") {
  auto w = std::make_unique<ecs::World>();
  auto e = w->create(at(0.f, 0.f), ecs::Velocity{}, quad_renderable());
  REQUIRE(e.has_value());
  w->begin_step();
  (*w->transform(*e))->position.x = 2;
  auto snap = std::make_unique<render::RenderSnapshot>();
  sim::extract_into(*w, 0.5, ecs::WorldPosition{1.0, 0.0, 0.0}, *snap);
  REQUIRE(snap->item_count == 1u);
  const auto& item = snap->items[0];
  // centre = lerp(0, 2, 0.5) - camera 1 = 0; quad half extent 0.5
  CHECK_EQ(item.v[0].x, -0.5f);
  CHECK_EQ(item.v[2].x, 0.5f);
  CHECK(item.color == render::Rgba8{200, 100, 50, 255});
  CHECK_EQ(snap->camera.pixels_per_metre, w->pixels_per_metre());
}

TEST_CASE("unit/extraction/follow camera interpolates with the followed entity") {
  // Regression: extraction used the World's current-tick camera while lerping entities, so an
  // entity the camera followed was drawn (1 - alpha) * v * dt off centre and juddered.
  auto w = std::make_unique<ecs::World>();
  auto player = w->create(at(10.f, -3.f), ecs::Velocity{4.f, 0.f, 0.f}, quad_renderable());
  auto rock = w->create(at(12.f, -3.f), ecs::Velocity{}, quad_renderable());
  REQUIRE(player.has_value() && rock.has_value());
  w->begin_step();
  (*w->transform(*player))->position.x = static_cast<ecs::SimScalar>(10.f + 4.f / 60.f);  // one 60 Hz step
  auto snap = std::make_unique<render::RenderSnapshot>();
  const std::uint64_t hash_before = w->state_hash();
  for (double alpha : {0.0, 0.25, 0.5, 0.75, 1.0}) {
    auto cam = sim::interpolated_position(*w, *player, alpha);
    REQUIRE(cam.has_value());
    sim::extract_into(*w, alpha, *cam, *snap);
    REQUIRE(snap->item_count == 2u);
    CHECK_EQ(snap->items[0].v[0].x, -0.5f);  // followed player: centred at every alpha
    CHECK_EQ(snap->items[0].v[2].x, 0.5f);
    CHECK_EQ(snap->items[0].v[0].y, -0.5f);
    // The static rock moves against the camera by the interpolated player offset.
    const double expected = 2.0 - 4.0 / 60.0 * alpha;
    CHECK(std::fabs(static_cast<double>(snap->items[1].v[0].x) + 0.5 - expected) < 1e-5);
  }
  CHECK_EQ(w->state_hash(), hash_before);  // the render camera never touches sim state
  const auto mid = sim::interpolated_position(*w, *player, 0.5);
  REQUIRE(mid.has_value());
  CHECK(std::fabs(mid->x - (10.0 + 2.0 / 60.0)) < 1e-6);
  CHECK_EQ(sim::interpolated_position(*w, *player, std::numeric_limits<double>::quiet_NaN())->x,
           sim::interpolated_position(*w, *player, 1.0)->x);  // NaN alpha -> latest, like extraction
  REQUIRE(w->destroy(*rock).has_value());
  const auto stale = sim::interpolated_position(*w, *rock, 0.5);
  REQUIRE(!stale.has_value());
  CHECK(stale.error().code == ErrorCode::StaleHandle);
}

TEST_CASE("degenerate/extraction/empty world and nan alpha") {
  auto w = std::make_unique<ecs::World>();
  auto snap = std::make_unique<render::RenderSnapshot>();
  snap->item_count = 7;
  sim::extract_into(*w, 0.0, ecs::WorldPosition{}, *snap);
  CHECK_EQ(snap->item_count, 0u);
  auto e = w->create(at(0.f, 0.f), ecs::Velocity{}, quad_renderable());
  REQUIRE(e.has_value());
  w->begin_step();
  (*w->transform(*e))->position.x = 4;
  sim::extract_into(*w, std::numeric_limits<double>::quiet_NaN(), ecs::WorldPosition{}, *snap);
  CHECK_EQ(snap->items[0].v[0].x, 3.5f);  // NaN alpha -> latest state
  sim::extract_into(*w, -5.0, ecs::WorldPosition{}, *snap);
  CHECK_EQ(snap->items[0].v[0].x, -0.5f);  // clamped to 0 -> previous state
  sim::extract_into(*w, 1e9, ecs::WorldPosition{}, *snap);
  CHECK_EQ(snap->items[0].v[0].x, 3.5f);
}

ENGINE_TEST_MAIN()
