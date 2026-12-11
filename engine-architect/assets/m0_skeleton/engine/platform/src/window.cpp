#include <engine/platform/window.h>

namespace engine::pal {

engine::expected<Surface, PalError> create_headless_surface(std::uint32_t width, std::uint32_t height) noexcept {
  if (width == 0 || height == 0 || width > kMaxSurfaceDim || height > kMaxSurfaceDim) {
    return engine::unexpected(PalError::InvalidArgument);
  }
  return Surface{width, height, true};
}

}  // namespace engine::pal
