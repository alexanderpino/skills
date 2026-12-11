#pragma once
// StrongID<Tag>: a phantom-typed integer id. AssetId and EntityGuid cannot be mixed up even
// though both are 64-bit integers. from_literal() hashes the name at compile time (consteval),
// so string ids cost nothing at runtime and never allocate.

#include <compare>
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <type_traits>

#include <engine/core/hash.h>

namespace engine::core {

namespace detail {
// Deliberately not constexpr: calling it inside a consteval function is a compile error, which is
// how a literal whose hash collides with the reserved invalid value 0 is rejected at build time.
void strong_id_literal_hashes_to_zero_rename_it() noexcept;
}  // namespace detail

template <class Tag, class Rep = std::uint64_t>
struct StrongID {
  static_assert(std::is_unsigned_v<Rep> && (sizeof(Rep) == 4 || sizeof(Rep) == 8),
                "StrongID representation must be uint32_t or uint64_t");

  Rep value = 0;  // 0 is the invalid id

  [[nodiscard]] constexpr bool is_valid() const noexcept { return value != 0; }
  friend constexpr auto operator<=>(StrongID, StrongID) noexcept = default;

  template <std::size_t N>
  [[nodiscard]] static consteval StrongID from_literal(const char (&name)[N]) noexcept {
    const std::string_view text(name, N - 1);
    Rep h = 0;
    if constexpr (sizeof(Rep) == 8) {
      h = fnv1a64(text);
    } else {
      h = fnv1a32(text);
    }
    if (h == 0) {
      detail::strong_id_literal_hashes_to_zero_rename_it();
    }
    return StrongID{h};
  }
};

}  // namespace engine::core
