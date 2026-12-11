#include <engine/renderer/renderer.h>

#include <algorithm>
#include <charconv>
#include <cmath>
#include <limits>
#include <string>

#include <engine/platform/file.h>

namespace engine::render {
namespace {

using core::ErrorCode;
using core::make_error;

constexpr std::int64_t kSubpixelOne = std::int64_t{1} << kSubpixelBits;
// Vertices are clamped to a guard band this many pixels beyond the target, which bounds every
// edge-function product well inside int64 (|coord| < 2^(14+8+1) -> products < 2^47).
constexpr float kGuardBandPx = 4096.f;

// Edge function / doubled signed area of (a, b, p) in 24.8 fixed point.
constexpr std::int64_t orient(const std::array<std::int64_t, 2>& a, const std::array<std::int64_t, 2>& b,
                              std::int64_t px, std::int64_t py) noexcept {
  return (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]);
}

// Top-left rule for positive-area triangles in a y-down raster (clockwise on screen): a "top"
// edge is horizontal and runs in +x, a "left" edge runs upward (-y). Pixels whose centre lies
// exactly on such an edge are inside; on any other edge they are outside. Two triangles sharing
// an edge therefore never both cover (or both miss) a pixel centre on it.
constexpr bool is_top_left(const std::array<std::int64_t, 2>& a, const std::array<std::int64_t, 2>& b) noexcept {
  const std::int64_t dx = b[0] - a[0];
  const std::int64_t dy = b[1] - a[1];
  return (dy == 0 && dx > 0) || dy < 0;
}

}  // namespace

Result<void> RenderSnapshot::push(const DrawItem& item) noexcept {
  if (item_count >= kMaxDrawItems) {
    return make_error(ErrorCode::CapacityExceeded, "RenderSnapshot: draw item capacity reached");
  }
  items[item_count++] = item;
  return {};
}

// ---- Image / PPM ----------------------------------------------------------------------------

Result<void> Image::resize(std::uint32_t w, std::uint32_t h) {
  if (w == 0 || h == 0 || w > kMaxImageDim || h > kMaxImageDim) {
    return make_error(ErrorCode::InvalidArgument, "Image: dimensions must be in [1, 16384]");
  }
  width = w;
  height = h;
  rgb.assign(static_cast<std::size_t>(w) * h * 3u, 0u);
  return {};
}

Rgba8 Image::pixel(std::uint32_t x, std::uint32_t y) const noexcept {
  if (x >= width || y >= height) {
    return Rgba8{0, 0, 0, 0};
  }
  const std::size_t i = (static_cast<std::size_t>(y) * width + x) * 3u;
  return Rgba8{rgb[i], rgb[i + 1], rgb[i + 2], 255};
}

std::vector<std::byte> encode_ppm(const Image& image) {
  const std::string header = "P6\n" + std::to_string(image.width) + " " + std::to_string(image.height) + "\n255\n";
  std::vector<std::byte> out;
  out.reserve(header.size() + image.rgb.size());
  for (const char c : header) {
    out.push_back(static_cast<std::byte>(c));
  }
  for (const std::uint8_t v : image.rgb) {
    out.push_back(static_cast<std::byte>(v));
  }
  return out;
}

Result<Image> decode_ppm(std::span<const std::byte> bytes) {
  std::size_t pos = 0;
  auto at = [&](std::size_t i) { return static_cast<char>(bytes[i]); };
  auto skip_space_and_comments = [&] {
    while (pos < bytes.size()) {
      const char c = at(pos);
      if (c == '#') {
        while (pos < bytes.size() && at(pos) != '\n') {
          ++pos;
        }
      } else if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
        ++pos;
      } else {
        break;
      }
    }
  };
  auto read_uint = [&](std::uint32_t& out) -> bool {
    skip_space_and_comments();
    const std::size_t start = pos;
    while (pos < bytes.size() && at(pos) >= '0' && at(pos) <= '9') {
      ++pos;
    }
    if (pos == start || pos - start > 9) {
      return false;
    }
    std::uint32_t v = 0;
    for (std::size_t i = start; i < pos; ++i) {
      v = v * 10u + static_cast<std::uint32_t>(at(i) - '0');
    }
    out = v;
    return true;
  };

  if (bytes.size() < 2 || at(0) != 'P' || at(1) != '6') {
    return make_error(ErrorCode::ParseError, "PPM: missing P6 magic");
  }
  pos = 2;
  std::uint32_t w = 0;
  std::uint32_t h = 0;
  std::uint32_t maxval = 0;
  if (!read_uint(w) || !read_uint(h) || !read_uint(maxval)) {
    return make_error(ErrorCode::ParseError, "PPM: malformed header");
  }
  if (maxval != 255) {
    return make_error(ErrorCode::Unsupported, "PPM: only maxval 255 is supported");
  }
  // Exactly one whitespace byte separates the header from the raster.
  if (pos >= bytes.size()) {
    return make_error(ErrorCode::ParseError, "PPM: truncated header");
  }
  ++pos;
  Image img;
  if (auto r = img.resize(w, h); !r) {
    return engine::unexpected(r.error());
  }
  if (bytes.size() - pos < img.rgb.size()) {
    return make_error(ErrorCode::ParseError, "PPM: truncated pixel data");
  }
  for (std::size_t i = 0; i < img.rgb.size(); ++i) {
    img.rgb[i] = static_cast<std::uint8_t>(bytes[pos + i]);
  }
  return img;
}

Result<void> write_ppm(const Image& image, std::string_view path) {
  if (image.width == 0 || image.height == 0 ||
      image.rgb.size() != static_cast<std::size_t>(image.width) * image.height * 3u) {
    return make_error(ErrorCode::InvalidArgument, "write_ppm: empty or inconsistent image");
  }
  const auto bytes = encode_ppm(image);
  if (auto r = pal::write_file(path, bytes); !r) {
    return engine::unexpected(core::from_pal(r.error()));
  }
  return {};
}

Result<Image> read_ppm(std::string_view path) {
  auto bytes = pal::read_file(path);
  if (!bytes) {
    return engine::unexpected(core::from_pal(bytes.error()));
  }
  return decode_ppm(*bytes);
}

// ---- NullRenderer -----------------------------------------------------------------------------

Result<void> NullRenderer::begin_frame() noexcept {
  if (in_frame_) {
    return make_error(ErrorCode::InvalidState, "NullRenderer: begin_frame twice");
  }
  in_frame_ = true;
  return {};
}

Result<void> NullRenderer::submit(const RenderSnapshot& snapshot) noexcept {
  if (!in_frame_) {
    return make_error(ErrorCode::InvalidState, "NullRenderer: submit outside a frame");
  }
  ++submits_;
  items_ += snapshot.item_count;
  return {};
}

Result<void> NullRenderer::end_frame() noexcept {
  if (!in_frame_) {
    return make_error(ErrorCode::InvalidState, "NullRenderer: end_frame without begin_frame");
  }
  in_frame_ = false;
  ++frames_;
  return {};
}

Result<void> NullRenderer::capture(Image& /*out*/) {
  return make_error(ErrorCode::Unsupported, "NullRenderer: no readback (use the cpu backend)");
}

// ---- CpuReferenceRenderer -------------------------------------------------------------------

Result<CpuReferenceRenderer> CpuReferenceRenderer::create(std::uint32_t width, std::uint32_t height) {
  CpuReferenceRenderer r;
  if (auto ok = r.color_.resize(width, height); !ok) {
    return engine::unexpected(ok.error());
  }
  r.depth_.assign(static_cast<std::size_t>(width) * height, std::numeric_limits<float>::infinity());
  return r;
}

Result<void> CpuReferenceRenderer::begin_frame() noexcept {
  if (in_frame_) {
    return make_error(ErrorCode::InvalidState, "CpuReferenceRenderer: begin_frame twice");
  }
  in_frame_ = true;
  return {};
}

Result<void> CpuReferenceRenderer::end_frame() noexcept {
  if (!in_frame_) {
    return make_error(ErrorCode::InvalidState, "CpuReferenceRenderer: end_frame without begin_frame");
  }
  in_frame_ = false;
  return {};
}

Result<void> CpuReferenceRenderer::capture(Image& out) {
  if (in_frame_) {
    return make_error(ErrorCode::InvalidState, "CpuReferenceRenderer: capture inside a frame");
  }
  out = color_;
  return {};
}

Result<void> CpuReferenceRenderer::submit(const RenderSnapshot& snapshot) noexcept {
  if (!in_frame_) {
    return make_error(ErrorCode::InvalidState, "CpuReferenceRenderer: submit outside a frame");
  }
  if (snapshot.item_count > kMaxDrawItems) {
    return make_error(ErrorCode::InvalidArgument, "CpuReferenceRenderer: corrupt snapshot item_count");
  }
  const Rgba8 clear = snapshot.clear_color;
  for (std::size_t i = 0; i < color_.rgb.size(); i += 3) {
    color_.rgb[i] = clear.r;
    color_.rgb[i + 1] = clear.g;
    color_.rgb[i + 2] = clear.b;
  }
  std::fill(depth_.begin(), depth_.end(), std::numeric_limits<float>::infinity());

  const float ppm = snapshot.camera.pixels_per_metre;
  const float eye = snapshot.camera.eye_offset_m;
  if (!std::isfinite(ppm) || ppm <= 0.f || !std::isfinite(eye)) {
    return make_error(ErrorCode::InvalidArgument, "CpuReferenceRenderer: invalid camera");
  }
  const float half_w = static_cast<float>(color_.width) * 0.5f;
  const float half_h = static_cast<float>(color_.height) * 0.5f;

  for (const DrawItem& item : snapshot.view()) {
    if (!std::isfinite(item.depth) || item.depth < 0.f) {
      ++rejected_;
      continue;
    }
    const float shift = eye / (1.f + item.depth);
    const std::size_t count = item.primitive == Primitive::Quad ? 4u : 3u;
    std::array<std::array<std::int64_t, 2>, 4> fixed{};
    bool valid = true;
    for (std::size_t k = 0; k < count; ++k) {
      const float sx = half_w + (item.v[k].x - shift) * ppm;
      const float sy = half_h - item.v[k].y * ppm;  // +Y up in metres, y down in pixels
      if (!std::isfinite(sx) || !std::isfinite(sy)) {
        valid = false;
        break;
      }
      const float cx = std::clamp(sx, -kGuardBandPx, static_cast<float>(color_.width) + kGuardBandPx);
      const float cy = std::clamp(sy, -kGuardBandPx, static_cast<float>(color_.height) + kGuardBandPx);
      // float * 256 is exact in double; llround is rounding-mode independent.
      fixed[k][0] = std::llround(static_cast<double>(cx) * static_cast<double>(kSubpixelOne));
      fixed[k][1] = std::llround(static_cast<double>(cy) * static_cast<double>(kSubpixelOne));
    }
    if (!valid) {
      ++rejected_;
      continue;
    }
    draw_triangle({fixed[0], fixed[1], fixed[2]}, item.color, item.depth);
    if (count == 4) {
      draw_triangle({fixed[0], fixed[2], fixed[3]}, item.color, item.depth);
    }
  }
  return {};
}

void CpuReferenceRenderer::draw_triangle(const std::array<std::array<std::int64_t, 2>, 3>& in, Rgba8 color,
                                         float depth) noexcept {
  std::array<std::array<std::int64_t, 2>, 3> v = in;
  std::int64_t area = orient(v[0], v[1], v[2][0], v[2][1]);
  if (area == 0) {
    ++rejected_;
    return;
  }
  if (area < 0) {
    std::swap(v[1], v[2]);  // normalise winding so "inside" is always edge >= 0
  }
  const std::int64_t min_x = std::min({v[0][0], v[1][0], v[2][0]});
  const std::int64_t max_x = std::max({v[0][0], v[1][0], v[2][0]});
  const std::int64_t min_y = std::min({v[0][1], v[1][1], v[2][1]});
  const std::int64_t max_y = std::max({v[0][1], v[1][1], v[2][1]});
  const std::int64_t w = color_.width;
  const std::int64_t h = color_.height;
  // Pixel (px, py) has its centre at ((px + 0.5) << 8, (py + 0.5) << 8).
  const std::int64_t x0 = std::max<std::int64_t>(0, (min_x - kSubpixelOne / 2) >> kSubpixelBits);
  const std::int64_t x1 = std::min<std::int64_t>(w - 1, (max_x - kSubpixelOne / 2) >> kSubpixelBits);
  const std::int64_t y0 = std::max<std::int64_t>(0, (min_y - kSubpixelOne / 2) >> kSubpixelBits);
  const std::int64_t y1 = std::min<std::int64_t>(h - 1, (max_y - kSubpixelOne / 2) >> kSubpixelBits);
  const bool tl01 = is_top_left(v[0], v[1]);
  const bool tl12 = is_top_left(v[1], v[2]);
  const bool tl20 = is_top_left(v[2], v[0]);
  for (std::int64_t py = y0; py <= y1; ++py) {
    const std::int64_t cy = (py << kSubpixelBits) + kSubpixelOne / 2;
    for (std::int64_t px = x0; px <= x1; ++px) {
      const std::int64_t cx = (px << kSubpixelBits) + kSubpixelOne / 2;
      const std::int64_t e01 = orient(v[0], v[1], cx, cy);
      const std::int64_t e12 = orient(v[1], v[2], cx, cy);
      const std::int64_t e20 = orient(v[2], v[0], cx, cy);
      const bool inside = (tl01 ? e01 >= 0 : e01 > 0) && (tl12 ? e12 >= 0 : e12 > 0) && (tl20 ? e20 >= 0 : e20 > 0);
      if (!inside) {
        continue;
      }
      const auto idx = static_cast<std::size_t>(py * w + px);
      if (depth < depth_[idx]) {
        depth_[idx] = depth;
        color_.rgb[idx * 3] = color.r;
        color_.rgb[idx * 3 + 1] = color.g;
        color_.rgb[idx * 3 + 2] = color.b;
      }
    }
  }
}

}  // namespace engine::render
