#pragma once
// FNV-1a and the StateHasher used for replay/lockstep desync detection.
// FNV-1a is not collision-resistant; it detects divergence, it does not authenticate. Swap for
// xxhash3 behind the same StateHasher API when a dependency is acceptable (M1+).

#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#include <type_traits>

namespace engine::core {

inline constexpr std::uint64_t kFnv1a64Offset = 14695981039346656037ull;
inline constexpr std::uint64_t kFnv1a64Prime = 1099511628211ull;
inline constexpr std::uint32_t kFnv1a32Offset = 2166136261u;
inline constexpr std::uint32_t kFnv1a32Prime = 16777619u;

[[nodiscard]] constexpr std::uint64_t fnv1a64(std::span<const std::byte> bytes,
                                              std::uint64_t state = kFnv1a64Offset) noexcept {
  for (const std::byte b : bytes) {
    state ^= static_cast<std::uint64_t>(b);
    state *= kFnv1a64Prime;
  }
  return state;
}

[[nodiscard]] constexpr std::uint64_t fnv1a64(std::string_view text, std::uint64_t state = kFnv1a64Offset) noexcept {
  for (const char c : text) {
    state ^= static_cast<std::uint64_t>(static_cast<unsigned char>(c));
    state *= kFnv1a64Prime;
  }
  return state;
}

[[nodiscard]] constexpr std::uint32_t fnv1a32(std::string_view text) noexcept {
  std::uint32_t state = kFnv1a32Offset;
  for (const char c : text) {
    state ^= static_cast<std::uint32_t>(static_cast<unsigned char>(c));
    state *= kFnv1a32Prime;
  }
  return state;
}

// Accumulates a 64-bit digest over simulation state.
// Invariants that make equal states hash equal:
//  * integers are fed little-endian regardless of host byte order;
//  * floats are fed by bit pattern after canonicalisation: -0.0 -> +0.0 (they compare equal),
//    and every NaN payload -> one quiet NaN (payloads differ between compilers/ISAs);
//  * generic add<T> only accepts types with unique object representations, so padding bytes
//    (indeterminate values) can never leak into the digest. Structs with floats or padding
//    must be hashed field by field.
class StateHasher {
 public:
  static constexpr std::uint32_t kCanonicalNan32 = 0x7fc00000u;
  static constexpr std::uint64_t kCanonicalNan64 = 0x7ff8000000000000ull;

  [[nodiscard]] static constexpr std::uint32_t canonical_bits(float v) noexcept {
    if (v != v) {
      return kCanonicalNan32;
    }
    if (v == 0.0f) {
      return 0u;
    }
    return std::bit_cast<std::uint32_t>(v);
  }
  [[nodiscard]] static constexpr std::uint64_t canonical_bits(double v) noexcept {
    if (v != v) {
      return kCanonicalNan64;
    }
    if (v == 0.0) {
      return 0u;
    }
    return std::bit_cast<std::uint64_t>(v);
  }

  constexpr void add_bytes(std::span<const std::byte> bytes) noexcept { state_ = fnv1a64(bytes, state_); }

  constexpr void add(bool v) noexcept { add_le(static_cast<std::uint8_t>(v ? 1u : 0u)); }
  constexpr void add(float v) noexcept { add_le(canonical_bits(v)); }
  constexpr void add(double v) noexcept { add_le(canonical_bits(v)); }

  template <class T>
    requires(std::is_trivially_copyable_v<T> && std::has_unique_object_representations_v<T> &&
             !std::is_floating_point_v<T> && !std::is_same_v<T, bool>)
  constexpr void add(const T& value) noexcept {
    if constexpr (std::is_integral_v<T>) {
      add_le(value);
    } else if constexpr (std::is_enum_v<T>) {
      add_le(static_cast<std::underlying_type_t<T>>(value));
    } else {
      const auto bytes = std::bit_cast<std::array<std::byte, sizeof(T)>>(value);
      add_bytes(bytes);
    }
  }

  [[nodiscard]] constexpr std::uint64_t digest() const noexcept { return state_; }
  constexpr void reset() noexcept { state_ = kFnv1a64Offset; }

 private:
  template <class I>
  constexpr void add_le(I value) noexcept {
    using U = std::make_unsigned_t<I>;
    const U u = static_cast<U>(value);
    for (std::size_t i = 0; i < sizeof(U); ++i) {
      state_ ^= static_cast<std::uint64_t>((u >> (8u * i)) & 0xffu);
      state_ *= kFnv1a64Prime;
    }
  }

  std::uint64_t state_ = kFnv1a64Offset;
};

}  // namespace engine::core
