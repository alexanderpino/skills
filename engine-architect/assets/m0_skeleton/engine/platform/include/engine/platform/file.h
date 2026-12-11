#pragma once
// Whole-file I/O. Deliberately blocking and small: M0 only loads replay scripts and writes
// captures. Streaming I/O arrives with the asset milestone behind its own seam.

#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#include <vector>

#include <engine/platform/expected.h>
#include <engine/platform/pal_error.h>

namespace engine::pal {

// Hard ceiling so a corrupt length or a wrong path (e.g. a device file) cannot exhaust memory.
inline constexpr std::uint64_t kMaxFileBytes = 1ull << 30;

[[nodiscard]] engine::expected<std::vector<std::byte>, PalError> read_file(std::string_view path);

// Creates or truncates. Writing zero bytes is valid and produces an empty file.
[[nodiscard]] engine::expected<void, PalError> write_file(std::string_view path,
                                                         std::span<const std::byte> bytes);

}  // namespace engine::pal
