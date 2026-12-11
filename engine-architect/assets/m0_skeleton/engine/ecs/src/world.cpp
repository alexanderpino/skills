#include <engine/ecs/world.h>

#include <engine/core/hash.h>

namespace engine::ecs {

Result<Entity> World::create(const Transform& t, const Velocity& v, const Renderable& r) noexcept {
  auto e = entities_.acquire(spawn_counter_);
  if (!e) {
    return e;
  }
  ++spawn_counter_;
  transforms_[e->index] = t;
  previous_[e->index] = t;  // a new entity has no motion to interpolate
  velocities_[e->index] = v;
  renderables_[e->index] = r;
  renderables_[e->index].reserved = {};
  return e;
}

Result<void> World::destroy(Entity e) noexcept {
  auto r = entities_.release(e);
  if (!r) {
    return r;
  }
  transforms_[e.index] = Transform{};
  previous_[e.index] = Transform{};
  velocities_[e.index] = Velocity{};
  renderables_[e.index] = Renderable{};
  return {};
}

Result<Transform*> World::transform(Entity e) noexcept {
  if (!entities_.contains(e)) {
    return core::make_error(core::ErrorCode::StaleHandle, "World: dead entity");
  }
  return &transforms_[e.index];
}

Result<const Transform*> World::transform(Entity e) const noexcept {
  if (!entities_.contains(e)) {
    return core::make_error(core::ErrorCode::StaleHandle, "World: dead entity");
  }
  return &transforms_[e.index];
}

Result<const Transform*> World::previous_transform(Entity e) const noexcept {
  if (!entities_.contains(e)) {
    return core::make_error(core::ErrorCode::StaleHandle, "World: dead entity");
  }
  return &previous_[e.index];
}

Result<Velocity*> World::velocity(Entity e) noexcept {
  if (!entities_.contains(e)) {
    return core::make_error(core::ErrorCode::StaleHandle, "World: dead entity");
  }
  return &velocities_[e.index];
}

Result<Renderable*> World::renderable(Entity e) noexcept {
  if (!entities_.contains(e)) {
    return core::make_error(core::ErrorCode::StaleHandle, "World: dead entity");
  }
  return &renderables_[e.index];
}

std::uint64_t World::state_hash() const noexcept {
  core::StateHasher h;
  h.add(static_cast<std::uint64_t>(entities_.size()));
  entities_.for_each_alive([&](Entity e, std::uint32_t spawn_order) {
    const Transform& t = transforms_[e.index];
    const Velocity& v = velocities_[e.index];
    const Renderable& r = renderables_[e.index];
    h.add(e.index);
    h.add(e.generation);
    h.add(spawn_order);
    h.add(t.position.x);
    h.add(t.position.y);
    h.add(t.position.z);
    h.add(t.scale);
    h.add(v.x);
    h.add(v.y);
    h.add(v.z);
    h.add(r.color.r);
    h.add(r.color.g);
    h.add(r.color.b);
    h.add(r.color.a);
    h.add(r.primitive);
    h.add(r.depth);
  });
  return h.digest();
}

}  // namespace engine::ecs
