#include <engine/sim/extraction.h>

#include <algorithm>

namespace engine::sim {

void extract_into(const ecs::World& world, double alpha, render::RenderSnapshot& out) noexcept {
  const double a = (alpha == alpha) ? std::clamp(alpha, 0.0, 1.0) : 1.0;
  out.camera.pixels_per_metre = world.pixels_per_metre();
  out.camera.eye_offset_m = 0.f;
  out.item_count = 0;
  const ecs::WorldPosition camera = world.camera();
  world.for_each([&](ecs::Entity, const ecs::Transform& cur, const ecs::Transform& prev, const ecs::Renderable& r) {
    const ecs::WorldPosition p{
        static_cast<double>(prev.position.x) + (static_cast<double>(cur.position.x) - static_cast<double>(prev.position.x)) * a,
        static_cast<double>(prev.position.y) + (static_cast<double>(cur.position.y) - static_cast<double>(prev.position.y)) * a,
        static_cast<double>(prev.position.z) + (static_cast<double>(cur.position.z) - static_cast<double>(prev.position.z)) * a};
    const ecs::Float3 c = ecs::to_camera_relative(p, camera);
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

render::RenderSnapshot extract(const ecs::World& world, double alpha) noexcept {
  render::RenderSnapshot s;
  extract_into(world, alpha, s);
  return s;
}

}  // namespace engine::sim
