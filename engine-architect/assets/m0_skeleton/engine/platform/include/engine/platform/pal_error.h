#pragma once
// engine_pal sits below engine_core, so it cannot use core::Error. It reports its own small
// error enum and core translates it at the boundary.

#include <cstdint>

namespace engine::pal {

enum class PalError : std::uint8_t {
  InvalidArgument,  // empty path, zero-sized surface, null data with non-zero size
  NotFound,         // file does not exist or cannot be opened for reading
  IoError,          // short read/write, close failure
  TooLarge,         // file exceeds kMaxFileBytes
  Unsupported,      // capability not available on this host or build
};

[[nodiscard]] constexpr const char* to_string(PalError e) noexcept {
  switch (e) {
    case PalError::InvalidArgument: return "invalid argument";
    case PalError::NotFound: return "not found";
    case PalError::IoError: return "i/o error";
    case PalError::TooLarge: return "too large";
    case PalError::Unsupported: return "unsupported";
  }
  return "unknown pal error";
}

}  // namespace engine::pal
