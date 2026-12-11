#pragma once
// Large-world coordinates. Absolute positions are double (WorldPosition): a float has 24
// mantissa bits, so at 10 km from the origin its spacing is ~1 mm and at 100 km ~8 mm, which is
// visible jitter. Rendering and physics work in float relative to the camera: subtract in
// double FIRST, then narrow, so precision is spent near the viewer where it matters.
//
// ENGINE_LARGE_WORLD selects the simulation storage type (SimScalar): double for
// large_world_64bit profiles, float for bounded_fp32 ones. WorldPosition is always double.

#include <type_traits>

#include <engine/core/macros.h>

namespace engine::ecs {

using SimScalar = std::conditional_t<ENGINE_LARGE_WORLD != 0, double, float>;
inline constexpr bool kLargeWorld = ENGINE_LARGE_WORLD != 0;

struct WorldPosition {
  double x = 0.0;
  double y = 0.0;
  double z = 0.0;
};

struct Float3 {
  float x = 0.f;
  float y = 0.f;
  float z = 0.f;
};

// Camera-relative position: computed in double, then narrowed once. NaN propagates (callers
// validate positions at the simulation boundary, not here in the hot path).
[[nodiscard]] constexpr Float3 to_camera_relative(const WorldPosition& p, const WorldPosition& camera) noexcept {
  return Float3{static_cast<float>(p.x - camera.x), static_cast<float>(p.y - camera.y),
                static_cast<float>(p.z - camera.z)};
}

}  // namespace engine::ecs
