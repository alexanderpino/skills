// verify_image_diff REF TEST [--ssim-min X] [--json OUT] [--expect-differ]
// Prints a JSON report to stdout (and to OUT with --json).
// Exit: 0 pass; 1 SSIM below --ssim-min (or, with --expect-differ, the images are identical);
//       2 usage error, unreadable image, or size mismatch.
#include <charconv>
#include <cstdio>
#include <format>
#include <fstream>
#include <string>
#include <string_view>

#include "image_diff.h"

namespace {

int usage() {
  std::fputs("usage: verify_image_diff REF TEST [--ssim-min X] [--json OUT] [--expect-differ]\n", stderr);
  return 2;
}

std::string json_escape(std::string_view s) {
  std::string out;
  for (const char c : s) {
    if (c == '"' || c == '\\') {
      out += '\\';
    }
    out += c;
  }
  return out;
}

}  // namespace

int main(int argc, char** argv) {
  std::string ref_path;
  std::string test_path;
  std::string json_path;
  double ssim_min = -1.0;  // no threshold unless given
  bool expect_differ = false;
  for (int i = 1; i < argc; ++i) {
    const std::string_view a = argv[i];
    if (a == "--ssim-min" && i + 1 < argc) {
      const std::string_view v = argv[++i];
      const auto r = std::from_chars(v.data(), v.data() + v.size(), ssim_min);
      if (r.ec != std::errc{} || r.ptr != v.data() + v.size() || !(ssim_min >= -1.0 && ssim_min <= 1.0)) {
        std::fputs("--ssim-min must be a number in [-1, 1]\n", stderr);
        return 2;
      }
    } else if (a == "--json" && i + 1 < argc) {
      json_path = argv[++i];
    } else if (a == "--expect-differ") {
      expect_differ = true;
    } else if (!a.empty() && a[0] != '-' && ref_path.empty()) {
      ref_path = a;
    } else if (!a.empty() && a[0] != '-' && test_path.empty()) {
      test_path = a;
    } else {
      return usage();  // unknown flag, flag missing its value, or a third positional argument
    }
  }
  if (ref_path.empty() || test_path.empty()) {
    return usage();
  }
  const auto ref = image_diff::load_ppm(ref_path);
  const auto test = image_diff::load_ppm(test_path);
  if (!ref.image || !test.image) {
    std::fprintf(stderr, "verify_image_diff: %s\n", !ref.image ? (ref_path + ": " + ref.error).c_str()
                                                               : (test_path + ": " + test.error).c_str());
    return 2;
  }
  if (ref.image->width != test.image->width || ref.image->height != test.image->height) {
    std::fprintf(stderr, "verify_image_diff: size mismatch %ux%u vs %ux%u\n", ref.image->width, ref.image->height,
                 test.image->width, test.image->height);
    std::printf("{\"pass\": false, \"error\": \"size mismatch\", \"reference\": \"%s\", \"test\": \"%s\"}\n",
                json_escape(ref_path).c_str(), json_escape(test_path).c_str());
    return 2;
  }
  const auto m = image_diff::compare(*ref.image, *test.image);
  bool pass = ssim_min < -0.5 || m.ssim >= ssim_min;
  if (expect_differ) {
    pass = pass && m.max_channel_diff > 0;
  }
  const std::string report = std::format(
      "{{\"reference\": \"{}\", \"test\": \"{}\", \"width\": {}, \"height\": {}, \"ssim\": {:.6f}, "
      "\"ssim_min\": {:.6f}, \"ciede2000_mean\": {:.6f}, \"max_channel_diff\": {}, \"differing_pixels\": {}, "
      "\"expect_differ\": {}, \"pass\": {}}}\n",
      json_escape(ref_path), json_escape(test_path), ref.image->width, ref.image->height, m.ssim, ssim_min,
      m.ciede2000_mean, m.max_channel_diff, m.differing_pixels, expect_differ, pass);
  std::fputs(report.c_str(), stdout);
  if (!json_path.empty()) {
    std::ofstream out(json_path);
    out << report;
    if (!out) {
      std::fprintf(stderr, "verify_image_diff: cannot write %s\n", json_path.c_str());
      return 2;
    }
  }
  return pass ? 0 : 1;
}
