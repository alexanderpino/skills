#pragma once
// The ONLY bridge from simulation to rendering. Extraction reads the world (const), interpolates
// between the previous and current fixed step by alpha, converts positions to camera-relative
// floats (large-world safe), and writes plain DrawItems. The renderer never sees the World, so
// the two can run on different threads with a snapshot hand-off and no locks.
//
// The camera is a render-time input, never sim state: the host late-latches it each frame and
// passes it here. A camera that follows an entity must be built from that entity's interpolated
// position (interpolated_position with the same alpha), not from its current tick state;
// otherwise the followed entity is offset by (1 - alpha) * velocity * dt and judders on screen.

#include <engine/core/result.h>
#include <engine/ecs/world.h>
#include <engine/ecs/world_position.h>
#include <engine/renderer/renderer.h>

namespace engine::sim {

static_assert(render::kMaxDrawItems >= ecs::kMaxEntities, "every live entity must fit in one snapshot");

// alpha is clamped to [0, 1]; NaN uses 1 (latest state). camera is the render-time view origin
// in world space. Never allocates.
void extract_into(const ecs::World& world, double alpha, const ecs::WorldPosition& camera,
                  render::RenderSnapshot& out) noexcept;

// Convenience by-value form; prefer extract_into on hot paths (the snapshot is ~180 KB).
[[nodiscard]] render::RenderSnapshot extract(const ecs::World& world, double alpha,
                                             const ecs::WorldPosition& camera) noexcept;

// The position extract_into draws for e at this alpha (same clamp, same formula, bit-identical),
// for follow cameras and other render-time consumers. StaleHandle for a dead entity.
[[nodiscard]] core::Result<ecs::WorldPosition> interpolated_position(const ecs::World& world, ecs::Entity e,
                                                                     double alpha) noexcept;

}  // namespace engine::sim
