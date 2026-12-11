#pragma once
// M0 world storage: generational entity handles (HandlePool) + structure-of-arrays component
// columns indexed by slot. Deliberately the simplest correct thing (rung 2 of the ECS ladder:
// flat SoA arrays); the archetype ECS replaces the internals behind this API at its milestone.
// Components are plain data: trivially copyable (memcpy into snapshots, rollback buffers and
// jobs) and standard layout (stable offsets for tooling and the C ABI).

#include <array>
#include <cstddef>
#include <cstdint>
#include <type_traits>

#include <engine/core/handle.h>
#include <engine/core/result.h>
#include <engine/ecs/world_position.h>
#include <engine/renderer/renderer.h>

namespace engine::ecs {

using core::Result;

struct SimVec3 {
  SimScalar x = 0;
  SimScalar y = 0;
  SimScalar z = 0;
};

struct Transform {
  SimVec3 position{};
  float scale = 1.f;  // edge length of the drawn shape in metres
};

struct Velocity {
  float x = 0.f;  // metres per second
  float y = 0.f;
  float z = 0.f;
};

struct Renderable {
  render::Rgba8 color{};
  render::Primitive primitive = render::Primitive::Quad;
  std::array<std::uint8_t, 3> reserved{};  // explicit, zeroed: no indeterminate padding bytes
  float depth = 0.f;                       // metres in front of the camera, >= 0
};

static_assert(std::is_trivially_copyable_v<Transform> && std::is_standard_layout_v<Transform>);
static_assert(std::is_trivially_copyable_v<Velocity> && std::is_standard_layout_v<Velocity>);
static_assert(std::is_trivially_copyable_v<Renderable> && std::is_standard_layout_v<Renderable>);
static_assert(sizeof(Renderable) == 12, "Renderable must stay padding-free");

struct EntityTag;
using Entity = core::Handle<EntityTag>;

inline constexpr std::size_t kMaxEntities = 4096;

class World {
 public:
  [[nodiscard]] Result<Entity> create(const Transform& t, const Velocity& v, const Renderable& r) noexcept;
  [[nodiscard]] Result<void> destroy(Entity e) noexcept;
  [[nodiscard]] bool alive(Entity e) const noexcept { return entities_.contains(e); }
  [[nodiscard]] std::size_t size() const noexcept { return entities_.size(); }

  [[nodiscard]] Result<Transform*> transform(Entity e) noexcept;
  [[nodiscard]] Result<Velocity*> velocity(Entity e) noexcept;
  [[nodiscard]] Result<Renderable*> renderable(Entity e) noexcept;
  [[nodiscard]] Result<const Transform*> transform(Entity e) const noexcept;
  // State before the current fixed step (see begin_step); extraction interpolates towards transform().
  [[nodiscard]] Result<const Transform*> previous_transform(Entity e) const noexcept;

  // Copies current transforms to the previous-state column. Call once before each fixed step so
  // extraction can interpolate between the last two simulated states.
  void begin_step() noexcept { previous_ = transforms_; }

  // Slot-order iteration (deterministic). Callback: (Entity, Transform&, Velocity&, Renderable&).
  // Do not create/destroy inside the callback.
  template <class F>
  void for_each(F&& f) {
    entities_.for_each_alive([&](Entity e, std::uint32_t) { f(e, transforms_[e.index], velocities_[e.index], renderables_[e.index]); });
  }
  // Const callback: (Entity, const Transform& current, const Transform& previous, const Renderable&).
  template <class F>
  void for_each(F&& f) const {
    entities_.for_each_alive(
        [&](Entity e, std::uint32_t) { f(e, transforms_[e.index], previous_[e.index], renderables_[e.index]); });
  }

  // No camera lives here: the view is render-time state, late-latched and passed to extraction
  // (sim::extract_into), never written into the simulation or its hash.
  [[nodiscard]] float pixels_per_metre() const noexcept { return pixels_per_metre_; }
  void set_pixels_per_metre(float ppm) noexcept { pixels_per_metre_ = ppm; }

  // StateHasher digest over every live entity (slot order): handle, position, scale, velocity,
  // renderable fields. Two worlds hash equal iff the simulation state is equal.
  [[nodiscard]] std::uint64_t state_hash() const noexcept;

 private:
  core::HandlePool<EntityTag, std::uint32_t, kMaxEntities> entities_;
  std::array<Transform, kMaxEntities> transforms_{};
  std::array<Transform, kMaxEntities> previous_{};
  std::array<Velocity, kMaxEntities> velocities_{};
  std::array<Renderable, kMaxEntities> renderables_{};
  std::uint32_t spawn_counter_ = 0;
  float pixels_per_metre_ = 16.f;
};

}  // namespace engine::ecs
