#pragma once
// The ONLY bridge from simulation to rendering. Extraction reads the world (const), interpolates
// between the previous and current fixed step by alpha, converts positions to camera-relative
// floats (large-world safe), and writes plain DrawItems. The renderer never sees the World, so
// the two can run on different threads with a snapshot hand-off and no locks.

#include <engine/ecs/world.h>
#include <engine/renderer/renderer.h>

namespace engine::sim {

static_assert(render::kMaxDrawItems >= ecs::kMaxEntities, "every live entity must fit in one snapshot");

// alpha is clamped to [0, 1]; NaN uses 1 (latest state). Never allocates.
void extract_into(const ecs::World& world, double alpha, render::RenderSnapshot& out) noexcept;

// Convenience by-value form; prefer extract_into on hot paths (the snapshot is ~180 KB).
[[nodiscard]] render::RenderSnapshot extract(const ecs::World& world, double alpha) noexcept;

}  // namespace engine::sim
