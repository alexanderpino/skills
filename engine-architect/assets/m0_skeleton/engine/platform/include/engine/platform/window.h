#pragma once
// Window/surface seam. M0 is headless only: every gate runs on CI machines without a display.
// The windowed backend (SDL3 at M1) implements the same Surface contract, so code written against
// create_headless_surface() keeps working when presentation arrives.

#include <cstdint>

#include <engine/platform/expected.h>
#include <engine/platform/pal_error.h>

namespace engine::pal {

// Largest dimension any surface may have; matches the common 16K texture limit so a headless
// capture can always be uploaded by a real GPU backend later.
inline constexpr std::uint32_t kMaxSurfaceDim = 16384;

struct Surface {
  std::uint32_t width = 0;
  std::uint32_t height = 0;
  bool headless = true;
};

// width/height must be in [1, kMaxSurfaceDim]; anything else is InvalidArgument.
[[nodiscard]] engine::expected<Surface, PalError> create_headless_surface(std::uint32_t width,
                                                                         std::uint32_t height) noexcept;

}  // namespace engine::pal
