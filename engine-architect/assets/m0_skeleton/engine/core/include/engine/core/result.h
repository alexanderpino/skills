#pragma once
// Engine-wide error vocabulary. Fallible engine APIs return Result<T>; engine code never throws.
// Error::what points at a string literal (static storage): building an error never allocates,
// so error paths stay usable when the allocator itself is what failed.

#include <cstdint>

#include <engine/platform/expected.h>
#include <engine/platform/pal_error.h>

namespace engine::core {

enum class ErrorCode : std::uint16_t {
  InvalidArgument = 1,  // caller broke a documented precondition (size 0, NaN, null)
  OutOfMemory,          // a bounded allocator is exhausted; there is no heap fallback
  OutOfRange,           // index or value outside the representable/allowed range
  CapacityExceeded,     // fixed-capacity container is full
  StaleHandle,          // handle generation no longer matches its slot
  DoubleRelease,        // handle released twice
  NotFound,             // lookup of a name/file/key failed
  IoError,              // platform I/O failed
  ParseError,           // malformed text or binary input
  InvalidState,         // call order violated (e.g. wait_frame before begin_session)
  Unsupported,          // feature not compiled into this build or not available on this host
};

[[nodiscard]] constexpr const char* to_string(ErrorCode c) noexcept {
  switch (c) {
    case ErrorCode::InvalidArgument: return "InvalidArgument";
    case ErrorCode::OutOfMemory: return "OutOfMemory";
    case ErrorCode::OutOfRange: return "OutOfRange";
    case ErrorCode::CapacityExceeded: return "CapacityExceeded";
    case ErrorCode::StaleHandle: return "StaleHandle";
    case ErrorCode::DoubleRelease: return "DoubleRelease";
    case ErrorCode::NotFound: return "NotFound";
    case ErrorCode::IoError: return "IoError";
    case ErrorCode::ParseError: return "ParseError";
    case ErrorCode::InvalidState: return "InvalidState";
    case ErrorCode::Unsupported: return "Unsupported";
  }
  return "Unknown";
}

struct Error {
  ErrorCode code = ErrorCode::InvalidArgument;
  const char* what = "";  // string literal only; never owned, never freed
};

template <class T>
using Result = engine::expected<T, Error>;

[[nodiscard]] constexpr engine::unexpected<Error> make_error(ErrorCode code, const char* what) noexcept {
  return engine::unexpected<Error>(Error{code, what});
}

// Translate a pal error at the layer boundary (engine_pal cannot see core::Error).
[[nodiscard]] constexpr Error from_pal(pal::PalError e) noexcept {
  switch (e) {
    case pal::PalError::InvalidArgument: return Error{ErrorCode::InvalidArgument, "pal: invalid argument"};
    case pal::PalError::NotFound: return Error{ErrorCode::NotFound, "pal: not found"};
    case pal::PalError::IoError: return Error{ErrorCode::IoError, "pal: i/o error"};
    case pal::PalError::TooLarge: return Error{ErrorCode::OutOfRange, "pal: file too large"};
    case pal::PalError::Unsupported: return Error{ErrorCode::Unsupported, "pal: unsupported"};
  }
  return Error{ErrorCode::IoError, "pal: unknown error"};
}

}  // namespace engine::core
