// tools/validators/verify_image_diff: metric correctness (SSIM identities, CIEDE2000 reference
// pairs from Sharma et al. 2005) and PPM parsing edge cases.
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#include "engine_test.h"
#include "image_diff.h"

namespace {

image_diff::Image solid(std::uint32_t w, std::uint32_t h, std::uint8_t r, std::uint8_t g, std::uint8_t b) {
  image_diff::Image img;
  img.width = w;
  img.height = h;
  img.rgb.resize(static_cast<std::size_t>(w) * h * 3u);
  for (std::size_t i = 0; i < img.rgb.size(); i += 3) {
    img.rgb[i] = r;
    img.rgb[i + 1] = g;
    img.rgb[i + 2] = b;
  }
  return img;
}

image_diff::Image gradient(std::uint32_t w, std::uint32_t h) {
  image_diff::Image img = solid(w, h, 0, 0, 0);
  for (std::uint32_t y = 0; y < h; ++y) {
    for (std::uint32_t x = 0; x < w; ++x) {
      const std::size_t i = (static_cast<std::size_t>(y) * w + x) * 3u;
      img.rgb[i] = static_cast<std::uint8_t>((x * 7u + y * 3u) & 0xffu);
      img.rgb[i + 1] = static_cast<std::uint8_t>((x * 11u) & 0xffu);
      img.rgb[i + 2] = static_cast<std::uint8_t>((y * 13u) & 0xffu);
    }
  }
  return img;
}

std::vector<std::uint8_t> bytes(const std::string& s) { return {s.begin(), s.end()}; }

}  // namespace

TEST_CASE("unit/image_diff/identical images") {
  const auto a = gradient(32, 24);
  const auto m = image_diff::compare(a, a);
  CHECK(std::fabs(m.ssim - 1.0) < 1e-12);
  CHECK_EQ(m.max_channel_diff, 0);
  CHECK_EQ(m.ciede2000_mean, 0.0);
  CHECK_EQ(m.differing_pixels, 0u);
}

TEST_CASE("unit/image_diff/distortion lowers ssim") {
  const auto a = gradient(64, 48);
  auto b = a;
  for (std::size_t i = 0; i < b.rgb.size(); i += 7) {
    b.rgb[i] = static_cast<std::uint8_t>(255 - b.rgb[i]);
  }
  const auto m = image_diff::compare(a, b);
  CHECK(m.ssim < 0.95);
  CHECK(m.ssim > -1.0);
  CHECK(m.max_channel_diff > 0);
  CHECK(m.ciede2000_mean > 0.0);
}

TEST_CASE("unit/image_diff/ciede2000 reference pairs") {
  // Sharma, Wu, Dalal (2005), test data pairs 1-3 and 17.
  CHECK(std::fabs(image_diff::ciede2000({50.0, 2.6772, -79.7751}, {50.0, 0.0, -82.7485}) - 2.0425) < 1e-4);
  CHECK(std::fabs(image_diff::ciede2000({50.0, 3.1571, -77.2803}, {50.0, 0.0, -82.7485}) - 2.8615) < 1e-4);
  CHECK(std::fabs(image_diff::ciede2000({50.0, 2.8361, -74.0200}, {50.0, 0.0, -82.7485}) - 3.4412) < 1e-4);
  CHECK(std::fabs(image_diff::ciede2000({50.0, 2.5, 0.0}, {73.0, 25.0, -18.0}) - 27.1492) < 1e-4);
}

TEST_CASE("unit/image_diff/srgb to lab anchors") {
  const auto white = image_diff::srgb8_to_lab(255, 255, 255);
  CHECK(std::fabs(white.l - 100.0) < 1e-3);
  CHECK(std::fabs(white.a) < 1e-2);
  const auto black = image_diff::srgb8_to_lab(0, 0, 0);
  CHECK(std::fabs(black.l) < 1e-9);
}

TEST_CASE("unit/image_diff/ppm parse") {
  auto r = image_diff::parse_ppm(bytes(std::string("P6\n# c\n2 1\n255\n") + std::string("\x01\x02\x03\x04\x05\x06", 6)));
  REQUIRE(r.image.has_value());
  CHECK_EQ(r.image->width, 2u);
  CHECK_EQ(r.image->rgb[5], 6u);
}

TEST_CASE("degenerate/image_diff/tiny and flat images") {
  const auto one = solid(1, 1, 10, 20, 30);
  CHECK(std::fabs(image_diff::compare(one, one).ssim - 1.0) < 1e-12);
  const auto black = solid(16, 16, 0, 0, 0);
  const auto white = solid(16, 16, 255, 255, 255);
  const auto m = image_diff::compare(black, white);
  CHECK(m.ssim < 0.01);  // constant images: only the luminance term contributes
  CHECK_EQ(m.max_channel_diff, 255);
  CHECK(std::fabs(m.ciede2000_mean - 100.0) < 0.5);
}

TEST_CASE("degenerate/image_diff/malformed ppm") {
  CHECK(!image_diff::parse_ppm({}).image.has_value());
  CHECK(!image_diff::parse_ppm(bytes(std::string("P5\n1 1\n255\n\x00", 12))).image.has_value());
  CHECK(!image_diff::parse_ppm(bytes("P6\n0 0\n255\n")).image.has_value());
  CHECK(!image_diff::parse_ppm(bytes("P6\n1 1\n1023\n")).image.has_value());
  CHECK(!image_diff::parse_ppm(bytes("P6\n99999999999 1\n255\n")).image.has_value());
  CHECK(!image_diff::parse_ppm(bytes("P6\n2 2\n255\nabc")).image.has_value());
  CHECK(!image_diff::parse_ppm(bytes("P6\n")).image.has_value());
  CHECK(!image_diff::load_ppm("no/such/file.ppm").image.has_value());
}

ENGINE_TEST_MAIN()
