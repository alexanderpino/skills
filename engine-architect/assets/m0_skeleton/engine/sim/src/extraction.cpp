#include <engine/sim/extraction.h>

#include <algorithm>

namespace engine::sim {
namespace {

double clamp_alpha(double alpha) noexcept { return (alpha == alpha) ? std::clamp(alpha, 0.0, 1.0) : 1.0; }

double lerp_axis(ecs::SimScalar prev, ecs::SimScalar cur, double a) noexcept {
  return static_cast<double>(prev) + (static_cast<double>(cur) - static_cast<double>(prev)) * a;
}

ecs::WorldPosition lerp_position(const ecs::Transform& prev, const ecs::Transform& cur, double a) noexcept {
  return ecs::WorldPosition{lerp_axis(prev.position.x, cur.position.x, a), lerp_axis(prev.position.y, cur.position.y, a),
                            lerp_axis(prev.position.z, cur.position.z, a)};
}

}  // namespace

void extract_into(const ecs::World& world, double alpha, const ecs::WorldPosition& camera,
                  render::RenderSnapshot& out) noexcept {
  const double a = clamp_alpha(alpha);
  out.camera.pixels_per_metre = world.pixels_per_metre();
  out.camera.eye_offset_m = 0.f;
  out.item_count = 0;
  world.for_each([&](ecs::Entity, const ecs::Transform& cur, const ecs::Transform& prev, const ecs::Renderable& r) {
    const ecs::Float3 c = ecs::to_camera_relative(lerp_position(prev, cur, a), camera);
    const float h = cur.scale * 0.5f;
    render::DrawItem item;
    item.primitive = r.primitive;
    item.color = r.color;
    item.depth = r.depth;
    if (r.primitive == render::Primitive::Quad) {
      item.v = {render::Vec2{c.x - h, c.y - h}, render::Vec2{c.x + h, c.y - h}, render::Vec2{c.x + h, c.y + h},
                render::Vec2{c.x - h, c.y + h}};
    } else {
      item.v = {render::Vec2{c.x - h, c.y - h}, render::Vec2{c.x + h, c.y - h}, render::Vec2{c.x, c.y + h},
                render::Vec2{}};
    }
    // Cannot fail: kMaxDrawItems >= kMaxEntities (static_assert in extraction.h).
    (void)out.push(item);
  });
}

render::RenderSnapshot extract(const ecs::World& world, double alpha, const ecs::WorldPosition& camera) noexcept {
  render::RenderSnapshot s;
  extract_into(world, alpha, camera, s);
  return s;
}

core::Result<ecs::WorldPosition> interpolated_position(const ecs::World& world, ecs::Entity e, double alpha) noexcept {
  auto cur = world.transform(e);
  auto prev = world.previous_transform(e);
  if (!cur || !prev) {
    return core::make_error(core::ErrorCode::StaleHandle, "interpolated_position: dead entity");
  }
  return lerp_position(**prev, **cur, clamp_alpha(alpha));
}

}  // namespace engine::sim
