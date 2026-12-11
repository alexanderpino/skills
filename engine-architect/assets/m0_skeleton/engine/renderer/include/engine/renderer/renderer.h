#pragma once
// Renderer seam and the CPU reference renderer.
//
// RenderSnapshot is the ONLY thing a renderer sees: plain data produced by sim extraction, with
// positions already camera-relative (large-world coordinates resolved before this layer).
// CpuReferenceRenderer is the ground truth for the `visual` and `xr_stereo` gates: an integer
// fixed-point (8 sub-pixel bits) edge-function rasterizer with the top-left fill rule. Every
// coverage decision is integer arithmetic, and the only floating-point step (camera transform)
// uses IEEE-exact + - * / under -ffp-contract=off, so its output is bit-identical across
// compilers and optimisation levels. GPU backends (M1+) are compared against it with SSIM.

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#include <type_traits>
#include <vector>

#include <engine/core/result.h>

namespace engine::render {

using core::Result;

struct Rgba8 {
  std::uint8_t r = 0;
  std::uint8_t g = 0;
  std::uint8_t b = 0;
  std::uint8_t a = 255;
  friend constexpr bool operator==(Rgba8, Rgba8) noexcept = default;
};

enum class Primitive : std::uint8_t { Triangle, Quad };

struct Vec2 {
  float x = 0.f;
  float y = 0.f;
};

// Vertices in camera-relative metres (+X right, +Y up). Triangles use v[0..2]; quads use v[0..3]
// in winding order. depth >= 0 is metres in front of the camera; smaller depth wins.
struct DrawItem {
  Primitive primitive = Primitive::Triangle;
  Rgba8 color{};
  float depth = 0.f;
  std::array<Vec2, 4> v{};
};
static_assert(std::is_trivially_copyable_v<DrawItem>);

struct RenderCamera {
  float pixels_per_metre = 16.f;
  // Horizontal eye offset in metres for stereo; parallax shrinks with depth: shift = offset / (1 + depth).
  float eye_offset_m = 0.f;
};

inline constexpr std::size_t kMaxDrawItems = 4096;

struct RenderSnapshot {
  RenderCamera camera{};
  Rgba8 clear_color{16, 18, 32, 255};
  std::uint32_t item_count = 0;
  std::array<DrawItem, kMaxDrawItems> items{};

  // Fixed capacity: extraction must never allocate. Full -> CapacityExceeded (item dropped).
  [[nodiscard]] Result<void> push(const DrawItem& item) noexcept;
  [[nodiscard]] std::span<const DrawItem> view() const noexcept { return {items.data(), item_count}; }
};
static_assert(std::is_trivially_copyable_v<RenderSnapshot>);

// 8-bit RGB image, row-major, top row first (PPM order).
struct Image {
  std::uint32_t width = 0;
  std::uint32_t height = 0;
  std::vector<std::uint8_t> rgb;

  [[nodiscard]] Result<void> resize(std::uint32_t w, std::uint32_t h);
  [[nodiscard]] Rgba8 pixel(std::uint32_t x, std::uint32_t y) const noexcept;
};

inline constexpr std::uint32_t kMaxImageDim = 16384;

[[nodiscard]] std::vector<std::byte> encode_ppm(const Image& image);
[[nodiscard]] Result<Image> decode_ppm(std::span<const std::byte> bytes);
[[nodiscard]] Result<void> write_ppm(const Image& image, std::string_view path);
[[nodiscard]] Result<Image> read_ppm(std::string_view path);

class IRenderer {
 public:
  virtual ~IRenderer() = default;
  [[nodiscard]] virtual Result<void> begin_frame() noexcept = 0;
  [[nodiscard]] virtual Result<void> submit(const RenderSnapshot& snapshot) noexcept = 0;
  [[nodiscard]] virtual Result<void> end_frame() noexcept = 0;
  // Copies the last completed frame. Backends without readback return Unsupported.
  [[nodiscard]] virtual Result<void> capture(Image& out) = 0;
  [[nodiscard]] virtual const char* name() const noexcept = 0;

 protected:
  IRenderer() = default;
  IRenderer(const IRenderer&) = default;
  IRenderer& operator=(const IRenderer&) = default;
  IRenderer(IRenderer&&) = default;
  IRenderer& operator=(IRenderer&&) = default;
};

// Counts calls; draws nothing. Used for headless perf of everything except rasterization.
class NullRenderer final : public IRenderer {
 public:
  [[nodiscard]] Result<void> begin_frame() noexcept override;
  [[nodiscard]] Result<void> submit(const RenderSnapshot& snapshot) noexcept override;
  [[nodiscard]] Result<void> end_frame() noexcept override;
  [[nodiscard]] Result<void> capture(Image& out) override;
  [[nodiscard]] const char* name() const noexcept override { return "null"; }

  [[nodiscard]] std::uint64_t frames() const noexcept { return frames_; }
  [[nodiscard]] std::uint64_t submits() const noexcept { return submits_; }
  [[nodiscard]] std::uint64_t items() const noexcept { return items_; }

 private:
  bool in_frame_ = false;
  std::uint64_t frames_ = 0;
  std::uint64_t submits_ = 0;
  std::uint64_t items_ = 0;
};

inline constexpr std::uint32_t kReferenceWidth = 256;
inline constexpr std::uint32_t kReferenceHeight = 144;
inline constexpr int kSubpixelBits = 8;

class CpuReferenceRenderer final : public IRenderer {
 public:
  // Allocates the colour and depth targets once; frames never allocate.
  [[nodiscard]] static Result<CpuReferenceRenderer> create(std::uint32_t width = kReferenceWidth,
                                                           std::uint32_t height = kReferenceHeight);

  [[nodiscard]] Result<void> begin_frame() noexcept override;
  // Clears to snapshot.clear_color, then rasterizes every item. One submit per frame.
  [[nodiscard]] Result<void> submit(const RenderSnapshot& snapshot) noexcept override;
  [[nodiscard]] Result<void> end_frame() noexcept override;
  [[nodiscard]] Result<void> capture(Image& out) override;
  [[nodiscard]] const char* name() const noexcept override { return "cpu"; }

  [[nodiscard]] std::uint32_t width() const noexcept { return color_.width; }
  [[nodiscard]] std::uint32_t height() const noexcept { return color_.height; }
  // Items skipped because a coordinate or the depth was NaN/Inf/negative, or the area was zero.
  [[nodiscard]] std::uint64_t rejected_items() const noexcept { return rejected_; }

 private:
  CpuReferenceRenderer() = default;
  void draw_triangle(const std::array<std::array<std::int64_t, 2>, 3>& v, Rgba8 color, float depth) noexcept;

  Image color_;
  std::vector<float> depth_;
  bool in_frame_ = false;
  std::uint64_t rejected_ = 0;
};

}  // namespace engine::render
