#pragma once
// Image comparison metrics for the visual and xr_stereo gates. Standalone (no engine headers) so
// the validator judges the engine without sharing its code.
//
//  * SSIM on luma (Wang et al. 2004): 11x11 Gaussian window, sigma 1.5, C1 = (0.01*255)^2,
//    C2 = (0.03*255)^2, mean over all window positions that fit inside the image ("valid"
//    region). Images smaller than 11 px in either dimension fall back to one global window.
//    Luma = 0.299 R + 0.587 G + 0.114 B on the 8-bit sRGB values (the reference implementation).
//  * Mean CIEDE2000 (Sharma, Wu, Dalal 2005) in CIELAB: sRGB -> linear -> XYZ (D65) -> Lab.
//  * Max absolute channel difference.
// NVIDIA FLIP is NOT reimplemented here; scripts/verify.py runs a host `flip` CLI when present.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <numbers>
#include <optional>
#include <string>
#include <vector>

namespace image_diff {

struct Image {
  std::uint32_t width = 0;
  std::uint32_t height = 0;
  std::vector<std::uint8_t> rgb;  // row-major, 3 bytes per pixel
};

struct LoadResult {
  std::optional<Image> image;
  std::string error;
};

// Parses binary PPM (P6, maxval 255, '#' comments allowed in the header).
inline LoadResult parse_ppm(const std::vector<std::uint8_t>& bytes) {
  std::size_t pos = 0;
  auto skip = [&] {
    while (pos < bytes.size()) {
      if (bytes[pos] == '#') {
        while (pos < bytes.size() && bytes[pos] != '\n') {
          ++pos;
        }
      } else if (bytes[pos] == ' ' || bytes[pos] == '\t' || bytes[pos] == '\n' || bytes[pos] == '\r') {
        ++pos;
      } else {
        break;
      }
    }
  };
  auto number = [&](std::uint32_t& out) {
    skip();
    std::uint64_t v = 0;
    const std::size_t start = pos;
    while (pos < bytes.size() && bytes[pos] >= '0' && bytes[pos] <= '9' && pos - start < 10) {
      v = v * 10 + static_cast<std::uint64_t>(bytes[pos] - '0');
      ++pos;
    }
    if (pos == start || v > 0xffffffffull) {
      return false;
    }
    out = static_cast<std::uint32_t>(v);
    return true;
  };
  LoadResult r;
  if (bytes.size() < 2 || bytes[0] != 'P' || bytes[1] != '6') {
    r.error = "not a binary PPM (P6)";
    return r;
  }
  pos = 2;
  Image img;
  std::uint32_t maxval = 0;
  if (!number(img.width) || !number(img.height) || !number(maxval)) {
    r.error = "malformed PPM header";
    return r;
  }
  if (maxval != 255) {
    r.error = "only maxval 255 is supported";
    return r;
  }
  if (img.width == 0 || img.height == 0 || img.width > 16384 || img.height > 16384) {
    r.error = "PPM dimensions must be in [1, 16384]";
    return r;
  }
  ++pos;  // single whitespace byte before the raster
  const std::size_t n = static_cast<std::size_t>(img.width) * img.height * 3u;
  if (pos > bytes.size() || bytes.size() - pos < n) {
    r.error = "truncated PPM pixel data";
    return r;
  }
  img.rgb.assign(bytes.begin() + static_cast<std::ptrdiff_t>(pos), bytes.begin() + static_cast<std::ptrdiff_t>(pos + n));
  r.image = std::move(img);
  return r;
}

inline LoadResult load_ppm(const std::string& path) {
  std::ifstream f(path, std::ios::binary);
  if (!f) {
    LoadResult r;
    r.error = "cannot open " + path;
    return r;
  }
  std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
  return parse_ppm(bytes);
}

inline std::vector<double> luma(const Image& img) {
  std::vector<double> y(static_cast<std::size_t>(img.width) * img.height);
  for (std::size_t i = 0; i < y.size(); ++i) {
    y[i] = 0.299 * img.rgb[i * 3] + 0.587 * img.rgb[i * 3 + 1] + 0.114 * img.rgb[i * 3 + 2];
  }
  return y;
}

// Requires equal dimensions (the caller checks).
inline double ssim_luma(const Image& a, const Image& b) {
  constexpr double c1 = (0.01 * 255.0) * (0.01 * 255.0);
  constexpr double c2 = (0.03 * 255.0) * (0.03 * 255.0);
  const std::vector<double> ya = luma(a);
  const std::vector<double> yb = luma(b);
  const std::size_t w = a.width;
  const std::size_t h = a.height;
  auto window_ssim = [&](std::size_t x0, std::size_t y0, std::size_t ww, std::size_t wh, const std::vector<double>& k) {
    double ma = 0, mb = 0;
    for (std::size_t y = 0; y < wh; ++y) {
      for (std::size_t x = 0; x < ww; ++x) {
        const double g = k[y * ww + x];
        ma += g * ya[(y0 + y) * w + x0 + x];
        mb += g * yb[(y0 + y) * w + x0 + x];
      }
    }
    double va = 0, vb = 0, cov = 0;
    for (std::size_t y = 0; y < wh; ++y) {
      for (std::size_t x = 0; x < ww; ++x) {
        const double g = k[y * ww + x];
        const double da = ya[(y0 + y) * w + x0 + x] - ma;
        const double db = yb[(y0 + y) * w + x0 + x] - mb;
        va += g * da * da;
        vb += g * db * db;
        cov += g * da * db;
      }
    }
    return ((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2));
  };
  constexpr std::size_t kWin = 11;
  if (w < kWin || h < kWin) {
    const std::vector<double> uniform(w * h, 1.0 / static_cast<double>(w * h));
    return window_ssim(0, 0, w, h, uniform);
  }
  std::vector<double> kernel(kWin * kWin);
  double sum = 0;
  for (std::size_t y = 0; y < kWin; ++y) {
    for (std::size_t x = 0; x < kWin; ++x) {
      const double dx = static_cast<double>(x) - 5.0;
      const double dy = static_cast<double>(y) - 5.0;
      kernel[y * kWin + x] = std::exp(-(dx * dx + dy * dy) / (2.0 * 1.5 * 1.5));
      sum += kernel[y * kWin + x];
    }
  }
  for (double& g : kernel) {
    g /= sum;
  }
  double total = 0;
  std::size_t count = 0;
  for (std::size_t y = 0; y + kWin <= h; ++y) {
    for (std::size_t x = 0; x + kWin <= w; ++x) {
      total += window_ssim(x, y, kWin, kWin, kernel);
      ++count;
    }
  }
  return total / static_cast<double>(count);
}

struct Lab {
  double l, a, b;
};

inline Lab srgb8_to_lab(std::uint8_t r8, std::uint8_t g8, std::uint8_t b8) {
  auto lin = [](std::uint8_t c8) {
    const double c = c8 / 255.0;
    return c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4);
  };
  const double r = lin(r8), g = lin(g8), b = lin(b8);
  const double x = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b;
  const double y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b;
  const double z = 0.0193339 * r + 0.1191920 * g + 0.9503041 * b;
  constexpr double xn = 0.95047, yn = 1.0, zn = 1.08883;  // D65 reference white
  auto f = [](double t) {
    constexpr double d = 6.0 / 29.0;
    return t > d * d * d ? std::cbrt(t) : t / (3.0 * d * d) + 4.0 / 29.0;
  };
  const double fx = f(x / xn), fy = f(y / yn), fz = f(z / zn);
  return Lab{116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)};
}

// CIEDE2000 with kL = kC = kH = 1 (Sharma et al. 2005, equations 1-24).
inline double ciede2000(const Lab& c1, const Lab& c2) {
  constexpr double pi = std::numbers::pi;
  auto deg = [](double rad) { return rad * 180.0 / pi; };
  auto rad = [](double d) { return d * pi / 180.0; };
  const double cab1 = std::hypot(c1.a, c1.b), cab2 = std::hypot(c2.a, c2.b);
  const double cab = (cab1 + cab2) / 2.0;
  const double cab7 = std::pow(cab, 7.0);
  const double g = 0.5 * (1.0 - std::sqrt(cab7 / (cab7 + std::pow(25.0, 7.0))));
  const double a1p = (1.0 + g) * c1.a, a2p = (1.0 + g) * c2.a;
  const double c1p = std::hypot(a1p, c1.b), c2p = std::hypot(a2p, c2.b);
  auto hue = [&](double bb, double ap) {
    if (bb == 0.0 && ap == 0.0) {
      return 0.0;
    }
    double h = deg(std::atan2(bb, ap));
    return h < 0.0 ? h + 360.0 : h;
  };
  const double h1p = hue(c1.b, a1p), h2p = hue(c2.b, a2p);
  const double dlp = c2.l - c1.l;
  const double dcp = c2p - c1p;
  double dhp = 0.0;
  if (c1p * c2p != 0.0) {
    dhp = h2p - h1p;
    if (dhp > 180.0) {
      dhp -= 360.0;
    } else if (dhp < -180.0) {
      dhp += 360.0;
    }
  }
  const double dHp = 2.0 * std::sqrt(c1p * c2p) * std::sin(rad(dhp / 2.0));
  const double lbp = (c1.l + c2.l) / 2.0;
  const double cbp = (c1p + c2p) / 2.0;
  double hbp = h1p + h2p;
  if (c1p * c2p != 0.0) {
    if (std::fabs(h1p - h2p) <= 180.0) {
      hbp /= 2.0;
    } else if (h1p + h2p < 360.0) {
      hbp = (hbp + 360.0) / 2.0;
    } else {
      hbp = (hbp - 360.0) / 2.0;
    }
  }
  const double t = 1.0 - 0.17 * std::cos(rad(hbp - 30.0)) + 0.24 * std::cos(rad(2.0 * hbp)) +
                   0.32 * std::cos(rad(3.0 * hbp + 6.0)) - 0.20 * std::cos(rad(4.0 * hbp - 63.0));
  const double dtheta = 30.0 * std::exp(-std::pow((hbp - 275.0) / 25.0, 2.0));
  const double cbp7 = std::pow(cbp, 7.0);
  const double rc = 2.0 * std::sqrt(cbp7 / (cbp7 + std::pow(25.0, 7.0)));
  const double sl = 1.0 + (0.015 * (lbp - 50.0) * (lbp - 50.0)) / std::sqrt(20.0 + (lbp - 50.0) * (lbp - 50.0));
  const double sc = 1.0 + 0.045 * cbp;
  const double sh = 1.0 + 0.015 * cbp * t;
  const double rt = -std::sin(rad(2.0 * dtheta)) * rc;
  const double tl = dlp / sl, tc = dcp / sc, th = dHp / sh;
  return std::sqrt(tl * tl + tc * tc + th * th + rt * tc * th);
}

struct Metrics {
  double ssim = 0;
  double ciede2000_mean = 0;
  int max_channel_diff = 0;
  std::size_t differing_pixels = 0;
};

inline Metrics compare(const Image& a, const Image& b) {
  Metrics m;
  m.ssim = ssim_luma(a, b);
  double de_sum = 0;
  const std::size_t n = static_cast<std::size_t>(a.width) * a.height;
  for (std::size_t i = 0; i < n; ++i) {
    const std::uint8_t* pa = &a.rgb[i * 3];
    const std::uint8_t* pb = &b.rgb[i * 3];
    int pixel_max = 0;
    for (int c = 0; c < 3; ++c) {
      pixel_max = std::max(pixel_max, std::abs(static_cast<int>(pa[c]) - static_cast<int>(pb[c])));
    }
    if (pixel_max > 0) {
      ++m.differing_pixels;
      de_sum += ciede2000(srgb8_to_lab(pa[0], pa[1], pa[2]), srgb8_to_lab(pb[0], pb[1], pb[2]));
    }
    m.max_channel_diff = std::max(m.max_channel_diff, pixel_max);
  }
  m.ciede2000_mean = n == 0 ? 0.0 : de_sum / static_cast<double>(n);
  return m;
}

}  // namespace image_diff
