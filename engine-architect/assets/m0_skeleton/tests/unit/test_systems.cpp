// engine_systems: input (contexts, JIT sampling, quantization, bit streams, scripts, haptics),
// CPU reference renderer (fill rule, depth, PPM), null audio, null XR.
#include <array>
#include <bit>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <memory>
#include <string>
#include <vector>

#include <engine/audio/audio.h>
#include <engine/core/random.h>
#include <engine/input/input.h>
#include <engine/renderer/renderer.h>
#include <engine/xr/xr.h>

#include "engine_test.h"

using namespace engine;
using core::ErrorCode;

namespace {

constexpr float kNaN = std::numeric_limits<float>::quiet_NaN();
constexpr float kInf = std::numeric_limits<float>::infinity();

struct InputFixture {
  input::ActionMap map;
  input::ActionId jump = 0;
  input::ActionId steer = 0;
  input::ActionId stick = 0;
  input::ActionId head = 0;
  InputFixture() {
    jump = *map.add("jump", input::ActionType::Bool);
    steer = *map.add("steer", input::ActionType::Axis1D);
    stick = *map.add("stick", input::ActionType::Axis2D);
    head = *map.add("head", input::ActionType::Pose6DoF);
  }
};

input::InputEvent ev(std::uint64_t t, input::Device d, std::uint16_t c, float v0, float v1 = 0.f, float v2 = 0.f,
                     float v3 = 0.f) {
  input::InputEvent e;
  e.timestamp_ns = t;
  e.device = d;
  e.control = c;
  e.value = {v0, v1, v2, v3};
  return e;
}

render::DrawItem quad(float x0, float y0, float x1, float y1, render::Rgba8 c, float depth) {
  render::DrawItem d;
  d.primitive = render::Primitive::Quad;
  d.color = c;
  d.depth = depth;
  d.v = {render::Vec2{x0, y0}, render::Vec2{x1, y0}, render::Vec2{x1, y1}, render::Vec2{x0, y1}};
  return d;
}

std::size_t count_color(const render::Image& img, render::Rgba8 c) {
  std::size_t n = 0;
  for (std::uint32_t y = 0; y < img.height; ++y) {
    for (std::uint32_t x = 0; x < img.width; ++x) {
      if (img.pixel(x, y) == c) {
        ++n;
      }
    }
  }
  return n;
}

render::Image render_one(const render::RenderSnapshot& s, std::uint32_t w = 16, std::uint32_t h = 16) {
  auto r = render::CpuReferenceRenderer::create(w, h);
  render::Image img;
  if (!r) {
    return img;
  }
  (void)r->begin_frame();
  (void)r->submit(s);
  (void)r->end_frame();
  (void)r->capture(img);
  return img;
}

}  // namespace

// ---- input: contexts and sampling ------------------------------------------------------------

TEST_CASE("unit/input/topmost binding context consumes the control") {
  InputFixture f;
  input::InputContext gameplay("gameplay");
  input::InputContext menu("menu");
  REQUIRE(gameplay.bind(input::Device::Keyboard, 32, f.jump).has_value());
  REQUIRE(menu.bind(input::Device::Keyboard, 32, f.steer).has_value());
  input::InputSystem sys(f.map);
  REQUIRE(sys.contexts().push(gameplay).has_value());
  REQUIRE(sys.contexts().push(menu).has_value());
  REQUIRE(sys.push_event(ev(10, input::Device::Keyboard, 32, 1.f)).has_value());
  auto s = sys.sample(10);
  CHECK(!s.pressed(f.jump));  // menu sits on top and binds key 32
  CHECK_EQ(s.axis1d(f.steer), 1.f);
  REQUIRE(sys.contexts().pop().has_value());
  REQUIRE(sys.push_event(ev(20, input::Device::Keyboard, 32, 1.f)).has_value());
  s = sys.sample(20);
  CHECK(s.pressed(f.jump));
}

TEST_CASE("unit/input/sample consumes only events at or before tick time") {
  InputFixture f;
  input::InputContext ctx("c");
  REQUIRE(ctx.bind(input::Device::Gamepad, 1, f.steer).has_value());
  input::InputSystem sys(f.map);
  REQUIRE(sys.contexts().push(ctx).has_value());
  REQUIRE(sys.push_event(ev(100, input::Device::Gamepad, 1, 0.25f)).has_value());
  REQUIRE(sys.push_event(ev(300, input::Device::Gamepad, 1, -0.5f)).has_value());
  auto s1 = sys.sample(200);
  CHECK_EQ(s1.axis1d(f.steer), input::dequantize_axis(input::quantize_axis(0.25f)));
  CHECK_EQ(sys.pending_events(), 1u);
  auto s2 = sys.sample(300);
  CHECK_EQ(s2.axis1d(f.steer), input::dequantize_axis(input::quantize_axis(-0.5f)));
  CHECK_EQ(sys.pending_events(), 0u);
  CHECK_EQ(s2.tick_time_ns, 300u);
}

TEST_CASE("unit/input/pose slots and axis2d") {
  InputFixture f;
  input::InputContext ctx("xr");
  REQUIRE(ctx.bind(input::Device::XrHead, 0, f.head, 0).has_value());
  REQUIRE(ctx.bind(input::Device::XrHead, 1, f.head, 1).has_value());
  REQUIRE(ctx.bind(input::Device::Gamepad, 7, f.stick).has_value());
  input::InputSystem sys(f.map);
  REQUIRE(sys.contexts().push(ctx).has_value());
  REQUIRE(sys.push_event(ev(1, input::Device::XrHead, 0, 0.1f, 1.7f, -0.2f)).has_value());
  REQUIRE(sys.push_event(ev(1, input::Device::XrHead, 1, 0.f, 0.7071068f, 0.f, 0.7071068f)).has_value());
  REQUIRE(sys.push_event(ev(1, input::Device::Gamepad, 7, 0.5f, -0.5f)).has_value());
  const auto s = sys.sample(1);
  const auto p = s.pose(f.head);
  CHECK(std::fabs(p.position[1] - 1.7f) < 1e-3f);
  CHECK(std::fabs(p.orientation[1] - 0.7071068f) < 1e-3f);
  CHECK(std::fabs(s.axis2d(f.stick)[1] + 0.5f) < 1e-4f);
}

TEST_CASE("unit/input/snapshot serialization round trip is bit exact") {
  InputFixture f;
  input::InputContext ctx("all");
  REQUIRE(ctx.bind(input::Device::Script, 0, f.jump).has_value());
  REQUIRE(ctx.bind(input::Device::Script, 1, f.steer).has_value());
  REQUIRE(ctx.bind(input::Device::Script, 2, f.stick).has_value());
  REQUIRE(ctx.bind(input::Device::Script, 3, f.head, 0).has_value());
  REQUIRE(ctx.bind(input::Device::Script, 4, f.head, 1).has_value());
  input::InputSystem sys(f.map);
  REQUIRE(sys.contexts().push(ctx).has_value());
  core::Pcg32 rng(2024u);
  for (std::uint64_t tick = 1; tick <= 200; ++tick) {
    auto r = [&] { return rng.next_float_range(-1.f, 1.f); };
    (void)sys.push_event(ev(tick, input::Device::Script, 0, r() > 0.f ? 1.f : 0.f));
    (void)sys.push_event(ev(tick, input::Device::Script, 1, r()));
    (void)sys.push_event(ev(tick, input::Device::Script, 2, r(), r()));
    (void)sys.push_event(ev(tick, input::Device::Script, 3, r() * 50.f, r() * 3.f, r() * 50.f));
    (void)sys.push_event(ev(tick, input::Device::Script, 4, r(), r(), r(), r()));
    const input::InputSnapshot s = sys.sample(tick);
    std::array<std::uint8_t, input::kSnapshotMaxBytes> buf{};
    auto n = input::serialize(s, f.map, buf);
    REQUIRE(n.has_value());
    auto back = input::deserialize(std::span<const std::uint8_t>(buf.data(), *n), f.map);
    REQUIRE(back.has_value());
    CHECK_EQ(back->tick_time_ns, s.tick_time_ns);
    for (std::size_t a = 0; a < f.map.size(); ++a) {
      for (std::size_t k = 0; k < 7; ++k) {
        CHECK_EQ(std::bit_cast<std::uint32_t>(back->values[a][k]), std::bit_cast<std::uint32_t>(s.values[a][k]));
      }
    }
  }
}

TEST_CASE("unit/input/quantizers are idempotent on their grid") {
  for (int q = -32767; q <= 32767; q += 97) {
    const auto i16 = static_cast<std::int16_t>(q);
    CHECK_EQ(input::quantize_axis(input::dequantize_axis(i16)), i16);
  }
  for (std::int32_t q : {0, 1, -1, 1024, -1024, 123456, -(1 << 24), (1 << 24)}) {
    CHECK_EQ(input::quantize_position(input::dequantize_position(q)), q);
  }
  const auto s = input::snap_quat({0.1f, 0.2f, 0.3f, 0.9f});
  CHECK(input::dequantize_quat(input::quantize_quat(s)) == s);
}

namespace {
bool same_bits(const std::array<float, 4>& a, const std::array<float, 4>& b) {
  for (std::size_t i = 0; i < 4; ++i) {
    if (std::bit_cast<std::uint32_t>(a[i]) != std::bit_cast<std::uint32_t>(b[i])) {
      return false;
    }
  }
  return true;
}
}  // namespace

TEST_CASE("unit/input/snap_quat is idempotent including near ties") {
  // Regression: a near tie between the two largest components used to re-encode with the other
  // index, so snap(snap(q)) != snap(q) and a held pose flipped every tick.
  core::Pcg32 rng(77u);
  auto r = [&] { return rng.next_float_range(-1.f, 1.f); };
  std::size_t bad = 0;
  auto check = [&](const std::array<float, 4>& q) {
    const auto s = input::snap_quat(q);
    const auto p = input::quantize_quat(s);
    const auto back = input::quantize_quat(input::dequantize_quat(p));
    if (!same_bits(input::dequantize_quat(p), s) || !same_bits(input::snap_quat(s), s) ||
        back.largest != p.largest || back.rest != p.rest) {
      ++bad;
    }
  };
  check({-0.279156864f, 0.678529978f, -0.0354772657f, 0.678535044f});  // reviewer's 2-cycles
  check({0.0148900934f, 0.0645668954f, 0.705553055f, 0.705552518f});
  check({0.600005984f, 0.599995255f, 0.502680898f, 0.165258452f});  // three-way near tie
  for (int i = 0; i < 500'000; ++i) {
    check({r(), r(), r(), r()});
  }
  for (int i = 0; i < 500'000; ++i) {  // forced near ties: two components within 1e-4, any pair/sign
    std::array<float, 4> q{r() * 0.3f, r() * 0.3f, r() * 0.3f, r() * 0.3f};
    const std::uint32_t a = rng.next_u32() % 4u;
    const std::uint32_t b = (a + 1u + rng.next_u32() % 3u) % 4u;
    const float m = 0.5f + 0.25f * (r() + 1.f);
    q[a] = r() < 0.f ? -m : m;
    q[b] = (r() < 0.f ? -1.f : 1.f) * (m + r() * 1e-4f);
    check(q);
  }
  CHECK_EQ(bad, std::size_t{0});
}

TEST_CASE("unit/input/held near-tie pose is identical live and replayed every tick") {
  InputFixture f;
  input::InputContext ctx("xr");
  REQUIRE(ctx.bind(input::Device::XrHead, 1, f.head, 1).has_value());
  input::InputSystem sys(f.map);
  REQUIRE(sys.contexts().push(ctx).has_value());
  REQUIRE(sys.push_event(ev(1, input::Device::XrHead, 1, 0.0148900934f, 0.0645668954f, 0.705553055f, 0.705552518f))
              .has_value());
  std::array<float, 4> first{};
  for (std::uint64_t tick = 1; tick <= 4; ++tick) {
    const input::InputSnapshot live = sys.sample(tick);
    std::array<std::uint8_t, input::kSnapshotMaxBytes> buf{};
    auto n = input::serialize(live, f.map, buf);
    REQUIRE(n.has_value());
    auto replay = input::deserialize(std::span<const std::uint8_t>(buf.data(), *n), f.map);
    REQUIRE(replay.has_value());
    const auto q = live.pose(f.head).orientation;
    CHECK(same_bits(replay->pose(f.head).orientation, q));
    if (tick == 1) {
      first = q;
    }
    CHECK(same_bits(q, first));  // a held pose does not move when re-snapped
  }
}

TEST_CASE("unit/input/bitstream round trip") {
  std::array<std::uint8_t, 16> buf{};
  input::BitWriter w(buf);
  REQUIRE(w.write(1, 1).has_value());
  REQUIRE(w.write(0x1234, 13).has_value());
  REQUIRE(w.write(UINT64_MAX, 64).has_value());
  CHECK_EQ(w.bits_written(), 78u);
  input::BitReader r(buf);
  CHECK_EQ(*r.read(1), 1u);
  CHECK_EQ(*r.read(13), 0x1234u);
  CHECK_EQ(*r.read(64), UINT64_MAX);
}

TEST_CASE("unit/input/script parsing") {
  InputFixture f;
  std::uint32_t line = 0;
  auto ok = input::parse_input_script("# comment\n\n20 steer -0.5\n10 jump 1\r\n10 steer 0.25 # trailing\n", f.map, &line);
  REQUIRE(ok.has_value());
  REQUIRE(ok->size() == 3u);
  CHECK_EQ((*ok)[0].tick, 10u);
  CHECK_EQ((*ok)[0].action, f.jump);  // stable sort keeps file order within a tick
  CHECK_EQ((*ok)[1].action, f.steer);
  CHECK_EQ((*ok)[2].tick, 20u);
}

TEST_CASE("unit/input/haptics queue and null backend") {
  InputFixture f;
  input::InputSystem sys(f.map);
  REQUIRE(sys.queue_haptic({input::Device::Gamepad, 0.5f, 160.f, 100}).has_value());
  REQUIRE(sys.queue_haptic({input::Device::XrLeftHand, 2.f, -1.f, 10}).has_value());
  std::array<input::HapticCommand, 4> out{};
  const std::size_t n = sys.drain_haptics(out);
  CHECK_EQ(n, 2u);
  CHECK_EQ(out[1].amplitude, 1.f);  // clamped
  CHECK_EQ(out[1].frequency_hz, 0.f);
  input::NullInput null_input;
  CHECK(null_input.poll(sys).has_value());
  null_input.apply_haptics(std::span<const input::HapticCommand>(out.data(), n));
  CHECK_EQ(null_input.haptics_applied(), 2u);
}

TEST_CASE("degenerate/input/nan inf values queue overflow and unbound controls") {
  InputFixture f;
  input::InputContext ctx("c");
  REQUIRE(ctx.bind(input::Device::Mouse, 0, f.steer).has_value());
  input::InputSystem sys(f.map);
  REQUIRE(sys.contexts().push(ctx).has_value());
  REQUIRE(sys.push_event(ev(0, input::Device::Mouse, 0, kNaN, kInf, -kInf, kNaN)).has_value());
  CHECK_EQ(sys.sanitized_values(), 4u);
  CHECK_EQ(sys.sample(0).axis1d(f.steer), 0.f);
  REQUIRE(sys.push_event(ev(0, input::Device::Mouse, 99, 1.f)).has_value());
  (void)sys.sample(0);
  CHECK_EQ(sys.unrouted_events(), 1u);
  for (std::size_t i = 0; i < input::kEventQueueCapacity; ++i) {
    REQUIRE(sys.push_event(ev(UINT64_MAX, input::Device::Mouse, 0, 1.f)).has_value());
  }
  CHECK(sys.push_event(ev(0, input::Device::Mouse, 0, 1.f)).error().code == ErrorCode::CapacityExceeded);
  CHECK_EQ(sys.dropped_events(), 1u);
  CHECK_EQ(sys.sample(UINT64_MAX).axis1d(f.steer), 1.f);
  CHECK_EQ(sys.pending_events(), 0u);
}

TEST_CASE("degenerate/input/quantizer extremes") {
  CHECK_EQ(input::quantize_axis(kNaN), 0);
  CHECK_EQ(input::quantize_axis(kInf), 32767);
  CHECK_EQ(input::quantize_axis(-kInf), -32767);
  CHECK_EQ(input::quantize_axis(-0.f), 0);
  CHECK_EQ(input::dequantize_axis(INT16_MIN), -1.f);
  CHECK_EQ(input::quantize_position(kNaN), 0);
  CHECK_EQ(input::quantize_position(1e30f), INT32_MAX);
  CHECK_EQ(input::quantize_position(-1e30f), INT32_MIN);
  const auto ident = input::dequantize_quat(input::quantize_quat({0.f, 0.f, 0.f, 0.f}));
  CHECK_EQ(ident[3], 1.f);
  const auto nanq = input::dequantize_quat(input::quantize_quat({kNaN, 0.f, 0.f, 1.f}));
  CHECK_EQ(nanq[3], 1.f);
  const auto neg = input::snap_quat({0.f, 0.f, 0.f, -1.f});  // -q is the same rotation as q
  CHECK_EQ(neg[3], 1.f);
  input::PackedQuat garbage;
  garbage.largest = 0xff;
  garbage.rest = {INT16_MIN, INT16_MAX, INT16_MIN};
  const auto g = input::dequantize_quat(garbage);
  CHECK(std::isfinite(g[0]) && std::isfinite(g[3]));
}

TEST_CASE("degenerate/input/bitstream bounds") {
  std::array<std::uint8_t, 1> one{};
  input::BitWriter w(one);
  CHECK(w.write(0, 0).error().code == ErrorCode::InvalidArgument);
  CHECK(w.write(0, 65).error().code == ErrorCode::InvalidArgument);
  CHECK(w.write(0xff, 8).has_value());
  CHECK(w.write(1, 1).error().code == ErrorCode::CapacityExceeded);
  input::BitReader r(std::span<const std::uint8_t>{});
  CHECK(r.read(1).error().code == ErrorCode::OutOfRange);
  InputFixture f;
  input::InputSnapshot s;
  std::array<std::uint8_t, 4> small{};
  CHECK(input::serialize(s, f.map, small).error().code == ErrorCode::CapacityExceeded);
  CHECK(!input::deserialize(small, f.map).has_value());
}

TEST_CASE("degenerate/input/action map and context limits") {
  input::ActionMap map;
  CHECK(map.add("", input::ActionType::Bool).error().code == ErrorCode::InvalidArgument);
  static const std::array<const char*, 17> names{"a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8",
                                                 "a9", "a10", "a11", "a12", "a13", "a14", "a15", "a16"};
  for (std::size_t i = 0; i < input::kMaxActions; ++i) {
    REQUIRE(map.add(names[i], input::ActionType::Bool).has_value());
  }
  CHECK(map.add("a0", input::ActionType::Bool).error().code == ErrorCode::InvalidArgument);
  CHECK(map.add(names[16], input::ActionType::Bool).error().code == ErrorCode::CapacityExceeded);
  CHECK(map.find("missing").error().code == ErrorCode::NotFound);
  input::InputContext ctx("c");
  REQUIRE(ctx.bind(input::Device::Keyboard, 1, 0).has_value());
  CHECK(ctx.bind(input::Device::Keyboard, 1, 1).error().code == ErrorCode::InvalidArgument);
  CHECK(ctx.bind(input::Device::Count, 2, 0).error().code == ErrorCode::InvalidArgument);
  CHECK(ctx.bind(input::Device::Keyboard, 3, 200).error().code == ErrorCode::InvalidArgument);
  input::ContextStack stack;
  CHECK(stack.pop().error().code == ErrorCode::InvalidState);
  for (std::size_t i = 0; i < input::kMaxContextDepth; ++i) {
    REQUIRE(stack.push(ctx).has_value());
  }
  CHECK(stack.push(ctx).error().code == ErrorCode::CapacityExceeded);
  CHECK(!stack.route(input::Device::Gamepad, 0).has_value());
}

TEST_CASE("degenerate/input/script errors") {
  InputFixture f;
  std::uint32_t line = 0;
  CHECK(input::parse_input_script("", f.map, &line)->empty());
  CHECK(input::parse_input_script("1 jump\n", f.map, &line).error().code == ErrorCode::ParseError);
  CHECK(input::parse_input_script("ok\n-1 jump 1\n", f.map, &line).error().code == ErrorCode::ParseError);
  CHECK_EQ(line, 1u);
  CHECK(input::parse_input_script("1 jump 1\n2 fly 1\n", f.map, &line).error().code == ErrorCode::NotFound);
  CHECK_EQ(line, 2u);
  CHECK(input::parse_input_script("1 jump nan\n", f.map, &line).error().code == ErrorCode::ParseError);
  CHECK(input::parse_input_script("4294967296 jump 1\n", f.map, &line).error().code == ErrorCode::ParseError);
  CHECK(input::parse_input_script("4294967295 jump 1 extra\n", f.map, &line).error().code == ErrorCode::ParseError);
  CHECK(input::parse_input_script("4294967295 jump 1\n", f.map, &line).has_value());
}

TEST_CASE("degenerate/input/haptic extremes") {
  InputFixture f;
  input::InputSystem sys(f.map);
  REQUIRE(sys.queue_haptic({input::Device::Gamepad, kNaN, kNaN, UINT32_MAX}).has_value());
  CHECK(sys.queue_haptic({input::Device::Count, 1.f, 1.f, 1}).error().code == ErrorCode::InvalidArgument);
  for (std::size_t i = 1; i < input::kHapticQueueCapacity; ++i) {
    REQUIRE(sys.queue_haptic({input::Device::Gamepad, 1.f, 1.f, 1}).has_value());
  }
  CHECK(sys.queue_haptic({input::Device::Gamepad, 1.f, 1.f, 1}).error().code == ErrorCode::CapacityExceeded);
  std::array<input::HapticCommand, 1> out{};
  CHECK_EQ(sys.drain_haptics(std::span<input::HapticCommand>{}), 0u);
  CHECK_EQ(sys.drain_haptics(out), 1u);
  CHECK_EQ(out[0].amplitude, 0.f);
}

// ---- renderer ------------------------------------------------------------------------------------

TEST_CASE("unit/renderer/axis-aligned quad covers exactly its pixels") {
  render::RenderSnapshot s;
  s.camera.pixels_per_metre = 1.f;  // 1 m == 1 px; target is 16x16 so the origin is pixel (8, 8)
  s.clear_color = {0, 0, 0, 255};
  const render::Rgba8 red{255, 0, 0, 255};
  REQUIRE(s.push(quad(-2.f, -2.f, 2.f, 2.f, red, 1.f)).has_value());
  const auto img = render_one(s);
  CHECK_EQ(count_color(img, red), 16u);  // 4x4 pixels, no gaps, no double-counted edges
  CHECK(img.pixel(6, 6) == red);
  CHECK(img.pixel(9, 9) == red);
  CHECK(!(img.pixel(10, 9) == red));
}

TEST_CASE("unit/renderer/shared edges are covered exactly once (top-left rule)") {
  // A fan of thin triangles around a centre: with the top-left rule every pixel centre inside the
  // union is owned by exactly one triangle, so drawing them with distinct colours and counting
  // equals drawing the union once.
  render::RenderSnapshot fan;
  fan.camera.pixels_per_metre = 1.f;
  render::RenderSnapshot whole = fan;
  const render::Rgba8 white{255, 255, 255, 255};
  const std::array<render::Vec2, 8> ring{{{-6.f, -6.f}, {0.f, -7.f}, {6.f, -6.f}, {7.f, 0.f},
                                          {6.f, 6.f}, {0.f, 7.f}, {-6.f, 6.f}, {-7.f, 0.f}}};
  for (std::size_t i = 0; i < ring.size(); ++i) {
    render::DrawItem t;
    t.primitive = render::Primitive::Triangle;
    t.color = white;
    t.depth = 1.f;
    t.v = {render::Vec2{0.5f, 0.25f}, ring[i], ring[(i + 1) % ring.size()], render::Vec2{}};
    REQUIRE(fan.push(t).has_value());
  }
  // Sum of per-triangle coverage must equal the coverage of the whole fan: any pixel centre
  // claimed by two triangles would be counted twice.
  std::size_t owned_total = 0;
  for (std::size_t i = 0; i < ring.size(); ++i) {
    render::RenderSnapshot one = whole;
    REQUIRE(one.push(fan.items[i]).has_value());
    owned_total += count_color(render_one(one), white);
  }
  CHECK_EQ(owned_total, count_color(render_one(fan), white));
}

TEST_CASE("unit/renderer/depth test keeps the nearest item") {
  render::RenderSnapshot s;
  s.camera.pixels_per_metre = 1.f;
  const render::Rgba8 far_c{0, 0, 255, 255};
  const render::Rgba8 near_c{0, 255, 0, 255};
  REQUIRE(s.push(quad(-3.f, -3.f, 3.f, 3.f, near_c, 0.5f)).has_value());
  REQUIRE(s.push(quad(-4.f, -4.f, 4.f, 4.f, far_c, 2.f)).has_value());
  const auto img = render_one(s);
  CHECK(img.pixel(8, 8) == near_c);
  CHECK(img.pixel(4, 4) == far_c);
}

TEST_CASE("unit/renderer/stereo eye offset shifts by depth") {
  render::RenderSnapshot s;
  s.camera.pixels_per_metre = 1.f;
  const render::Rgba8 c{9, 9, 9, 255};
  REQUIRE(s.push(quad(-1.f, -1.f, 1.f, 1.f, c, 0.f)).has_value());
  s.camera.eye_offset_m = 2.f;
  const auto shifted = render_one(s);
  CHECK(shifted.pixel(5, 8) == c);   // moved 2 px left at depth 0
  CHECK(!(shifted.pixel(8, 8) == c));
}

TEST_CASE("unit/renderer/ppm round trip and null renderer") {
  render::Image img;
  REQUIRE(img.resize(3, 2).has_value());
  for (std::size_t i = 0; i < img.rgb.size(); ++i) {
    img.rgb[i] = static_cast<std::uint8_t>(i * 13);
  }
  const auto bytes = render::encode_ppm(img);
  auto back = render::decode_ppm(bytes);
  REQUIRE(back.has_value());
  CHECK(back->rgb == img.rgb);
  const std::string path = "engine_test_rt.ppm";
  REQUIRE(render::write_ppm(img, path).has_value());
  auto file = render::read_ppm(path);
  REQUIRE(file.has_value());
  CHECK_EQ(file->width, 3u);
  (void)std::remove(path.c_str());
  render::NullRenderer n;
  render::RenderSnapshot s;
  REQUIRE(n.begin_frame().has_value());
  REQUIRE(n.submit(s).has_value());
  REQUIRE(n.end_frame().has_value());
  CHECK_EQ(n.frames(), 1u);
  CHECK(n.capture(img).error().code == ErrorCode::Unsupported);
}

TEST_CASE("degenerate/renderer/nan negative depth zero area and huge coordinates") {
  render::RenderSnapshot s;
  s.camera.pixels_per_metre = 1.f;
  const render::Rgba8 c{1, 2, 3, 255};
  REQUIRE(s.push(quad(kNaN, 0.f, 1.f, 1.f, c, 0.f)).has_value());
  REQUIRE(s.push(quad(0.f, 0.f, 1.f, 1.f, c, -1.f)).has_value());
  REQUIRE(s.push(quad(0.f, 0.f, 1.f, 1.f, c, kNaN)).has_value());
  REQUIRE(s.push(quad(2.f, 2.f, 2.f, 2.f, c, 0.f)).has_value());  // zero area
  REQUIRE(s.push(quad(-1e30f, -1e30f, 1e30f, 1e30f, c, 0.f)).has_value());  // clamped to guard band
  auto r = render::CpuReferenceRenderer::create(16, 16);
  REQUIRE(r.has_value());
  REQUIRE(r->begin_frame().has_value());
  REQUIRE(r->submit(s).has_value());
  REQUIRE(r->end_frame().has_value());
  CHECK_EQ(r->rejected_items(), 5u);  // NaN, negative depth, NaN depth, two zero-area triangles
  render::Image img;
  REQUIRE(r->capture(img).has_value());
  CHECK_EQ(count_color(img, c), 256u);  // the huge quad still covers the whole target
}

TEST_CASE("degenerate/renderer/call order and bad camera") {
  auto r = render::CpuReferenceRenderer::create(4, 4);
  REQUIRE(r.has_value());
  render::RenderSnapshot s;
  CHECK(r->submit(s).error().code == ErrorCode::InvalidState);
  CHECK(r->end_frame().error().code == ErrorCode::InvalidState);
  REQUIRE(r->begin_frame().has_value());
  CHECK(r->begin_frame().error().code == ErrorCode::InvalidState);
  render::Image img;
  CHECK(r->capture(img).error().code == ErrorCode::InvalidState);
  s.camera.pixels_per_metre = 0.f;
  CHECK(r->submit(s).error().code == ErrorCode::InvalidArgument);
  s.camera.pixels_per_metre = kNaN;
  CHECK(r->submit(s).error().code == ErrorCode::InvalidArgument);
  CHECK(!render::CpuReferenceRenderer::create(0, 4).has_value());
  CHECK(!render::CpuReferenceRenderer::create(render::kMaxImageDim + 1, 4).has_value());
}

TEST_CASE("degenerate/renderer/snapshot capacity") {
  auto s = std::make_unique<render::RenderSnapshot>();
  for (std::size_t i = 0; i < render::kMaxDrawItems; ++i) {
    REQUIRE(s->push(render::DrawItem{}).has_value());
  }
  CHECK(s->push(render::DrawItem{}).error().code == ErrorCode::CapacityExceeded);
}

TEST_CASE("degenerate/renderer/malformed ppm") {
  auto bytes = [](std::string_view t) {
    std::vector<std::byte> v;
    for (const char ch : t) {
      v.push_back(static_cast<std::byte>(ch));
    }
    return v;
  };
  CHECK(render::decode_ppm(bytes("")).error().code == ErrorCode::ParseError);
  CHECK(render::decode_ppm(bytes("P3\n1 1\n255\n")).error().code == ErrorCode::ParseError);
  CHECK(render::decode_ppm(bytes("P6\n1 1\n65535\n")).error().code == ErrorCode::Unsupported);
  CHECK(render::decode_ppm(bytes("P6\n0 1\n255\n")).error().code == ErrorCode::InvalidArgument);
  CHECK(render::decode_ppm(bytes("P6\n99999 1\n255\n")).error().code == ErrorCode::InvalidArgument);
  CHECK(render::decode_ppm(bytes("P6\n4294967295 1\n255\n")).error().code == ErrorCode::ParseError);
  CHECK(render::decode_ppm(bytes("P6\n2 1\n255\nabc")).error().code == ErrorCode::ParseError);
  CHECK(render::decode_ppm(bytes("P6\n# comment\n1 1\n255\nabc")).has_value());
  CHECK(render::read_ppm("missing_file.ppm").error().code == ErrorCode::NotFound);
  render::Image empty;
  CHECK(render::write_ppm(empty, "never.ppm").error().code == ErrorCode::InvalidArgument);
}

// ---- audio ---------------------------------------------------------------------------------------

TEST_CASE("unit/audio/null mixer is silent and retires one-shots") {
  audio::NullAudio a;
  REQUIRE(a.start({48000, 2}).has_value());
  auto once = a.play({1, 1.f, 1000, false});
  auto loop = a.play({2, 0.5f, 300, true});
  REQUIRE(once.has_value());
  REQUIRE(loop.has_value());
  CHECK_EQ(a.voice_count(), 2u);
  std::vector<float> buf(std::size_t{512} * 2, 1.f);
  REQUIRE(a.mix(buf, 512).has_value());
  for (const float v : buf) {
    CHECK_EQ(v, 0.f);
  }
  REQUIRE(a.mix(buf, 512).has_value());  // 1024 frames >= 1000: one-shot finished
  CHECK_EQ(a.voice_count(), 1u);
  CHECK(a.stop(*once).error().code == ErrorCode::DoubleRelease);
  CHECK(a.stop(*loop).has_value());
  CHECK_EQ(a.voice_count(), 0u);
  CHECK_EQ(a.frames_mixed(), 1024u);
}

TEST_CASE("degenerate/audio/format state and capacity") {
  audio::NullAudio a;
  std::vector<float> buf(16);
  CHECK(a.mix(buf, 1).error().code == ErrorCode::InvalidState);
  CHECK(a.play({1, 1.f, 10, false}).error().code == ErrorCode::InvalidState);
  CHECK(a.start({0, 2}).error().code == ErrorCode::InvalidArgument);
  CHECK(a.start({48000, 0}).error().code == ErrorCode::InvalidArgument);
  CHECK(a.start({UINT32_MAX, 2}).error().code == ErrorCode::InvalidArgument);
  REQUIRE(a.start({44100, 1}).has_value());
  CHECK(a.mix(buf, 17).error().code == ErrorCode::InvalidArgument);
  CHECK(a.mix(buf, UINT32_MAX).error().code == ErrorCode::InvalidArgument);
  CHECK(a.mix(std::span<float>{}, 0).has_value());
  CHECK(a.play({1, 1.f, 0, false}).error().code == ErrorCode::InvalidArgument);
  CHECK(a.play({1, kNaN, 10, false}).has_value());
  for (std::size_t i = 1; i < audio::kMaxVoices; ++i) {
    REQUIRE(a.play({1, 1.f, 10, true}).has_value());
  }
  CHECK(a.play({1, 1.f, 10, true}).error().code == ErrorCode::CapacityExceeded);
  CHECK(a.stop(audio::VoiceId{}).error().code == ErrorCode::InvalidArgument);
}

// ---- xr ------------------------------------------------------------------------------------------

TEST_CASE("unit/xr/null backend frame loop and stereo views") {
  auto b = xr::NullXRBackend::create(90, 0.064f);
  REQUIRE(b.has_value());
  REQUIRE(b->begin_session().has_value());
  auto t = b->wait_frame();
  REQUIRE(t.has_value());
  CHECK_EQ(t->predicted_period_ns, 1'000'000'000u / 90u);
  auto v = b->locate_views(t->predicted_display_time_ns);
  REQUIRE(v.has_value());
  const float ipd = (*v)[1].pose.position[0] - (*v)[0].pose.position[0];
  CHECK(std::fabs(ipd - 0.064f) < 1e-6f);
  CHECK_EQ((*v)[0].pose.position[1], xr::NullXRBackend::kHeadHeightM);
  REQUIRE(b->end_frame().has_value());
  CHECK_EQ(b->frames(), 1u);
  const auto p0 = b->head_pose(0);
  const auto p1 = b->head_pose(500'000'000);
  CHECK(p0.position[0] != p1.position[0]);  // scripted sway moves the head
  CHECK(b->end_session().has_value());
}

TEST_CASE("degenerate/xr/call order and parameters") {
  CHECK(xr::NullXRBackend::create(0).error().code == ErrorCode::InvalidArgument);
  CHECK(xr::NullXRBackend::create(1001).error().code == ErrorCode::InvalidArgument);
  CHECK(xr::NullXRBackend::create(90, kNaN).error().code == ErrorCode::InvalidArgument);
  CHECK(xr::NullXRBackend::create(90, -0.064f).error().code == ErrorCode::InvalidArgument);
  CHECK(xr::NullXRBackend::create(90, 0.f).error().code == ErrorCode::InvalidArgument);
  auto b = xr::NullXRBackend::create(1);
  REQUIRE(b.has_value());
  CHECK(b->wait_frame().error().code == ErrorCode::InvalidState);
  CHECK(b->locate_views(0).error().code == ErrorCode::InvalidState);
  CHECK(b->end_frame().error().code == ErrorCode::InvalidState);
  CHECK(b->end_session().error().code == ErrorCode::InvalidState);
  REQUIRE(b->begin_session().has_value());
  CHECK(b->begin_session().error().code == ErrorCode::InvalidState);
  REQUIRE(b->wait_frame().has_value());
  CHECK(b->wait_frame().error().code == ErrorCode::InvalidState);
  CHECK(b->locate_views(UINT64_MAX).has_value());
}

ENGINE_TEST_MAIN()
