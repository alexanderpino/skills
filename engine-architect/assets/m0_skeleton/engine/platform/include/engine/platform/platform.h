#pragma once
// The ONLY header in the tree that inspects compiler, OS and architecture predefined macros.
// Everything else asks the constexpr values below (or, inside engine/platform/src only, the
// ENGINE_PAL_* macros). tools/validators/layering_lint.py fails the build when a raw platform
// macro or an ENGINE_PAL_* macro appears outside engine/platform/.

#include <cstddef>
#include <cstdint>

// ---- operating system -------------------------------------------------------------------
#if defined(_WIN32)
#define ENGINE_PAL_OS_WINDOWS 1
#else
#define ENGINE_PAL_OS_WINDOWS 0
#endif
#if defined(__ANDROID__)
#define ENGINE_PAL_OS_ANDROID 1
#else
#define ENGINE_PAL_OS_ANDROID 0
#endif
#if defined(__APPLE__)
#define ENGINE_PAL_OS_APPLE 1
#else
#define ENGINE_PAL_OS_APPLE 0
#endif
// Android also defines __linux__; it is reported as Android, not Linux.
#if defined(__linux__) && !defined(__ANDROID__)
#define ENGINE_PAL_OS_LINUX 1
#else
#define ENGINE_PAL_OS_LINUX 0
#endif

// ---- compiler -------------------------------------------------------------------------
// clang-cl defines _MSC_VER too; it is reported as Clang.
#if defined(__clang__)
#define ENGINE_PAL_COMPILER_CLANG 1
#define ENGINE_PAL_COMPILER_GCC 0
#define ENGINE_PAL_COMPILER_MSVC 0
#elif defined(__GNUC__)
#define ENGINE_PAL_COMPILER_CLANG 0
#define ENGINE_PAL_COMPILER_GCC 1
#define ENGINE_PAL_COMPILER_MSVC 0
#elif defined(_MSC_VER)
#define ENGINE_PAL_COMPILER_CLANG 0
#define ENGINE_PAL_COMPILER_GCC 0
#define ENGINE_PAL_COMPILER_MSVC 1
#else
#define ENGINE_PAL_COMPILER_CLANG 0
#define ENGINE_PAL_COMPILER_GCC 0
#define ENGINE_PAL_COMPILER_MSVC 0
#endif

// ---- architecture ---------------------------------------------------------------------
#if defined(__x86_64__) || defined(_M_X64)
#define ENGINE_PAL_ARCH_X64 1
#else
#define ENGINE_PAL_ARCH_X64 0
#endif
#if defined(__aarch64__) || defined(_M_ARM64)
#define ENGINE_PAL_ARCH_ARM64 1
#else
#define ENGINE_PAL_ARCH_ARM64 0
#endif

namespace engine::pal {

enum class Os : std::uint8_t { Unknown, Windows, Linux, Android, Apple };
enum class Compiler : std::uint8_t { Unknown, Msvc, Gcc, Clang };
enum class Arch : std::uint8_t { Unknown, X64, Arm64 };

inline constexpr Os kOs = ENGINE_PAL_OS_WINDOWS   ? Os::Windows
                          : ENGINE_PAL_OS_ANDROID ? Os::Android
                          : ENGINE_PAL_OS_APPLE   ? Os::Apple
                          : ENGINE_PAL_OS_LINUX   ? Os::Linux
                                                  : Os::Unknown;

inline constexpr Compiler kCompiler = ENGINE_PAL_COMPILER_CLANG ? Compiler::Clang
                                      : ENGINE_PAL_COMPILER_GCC ? Compiler::Gcc
                                      : ENGINE_PAL_COMPILER_MSVC
                                          ? Compiler::Msvc
                                          : Compiler::Unknown;

inline constexpr Arch kArch = ENGINE_PAL_ARCH_X64     ? Arch::X64
                              : ENGINE_PAL_ARCH_ARM64 ? Arch::Arm64
                                                      : Arch::Unknown;

// Padding unit for false-sharing avoidance. Apple arm64 cores fetch 128-byte lines into L2, and
// std::hardware_destructive_interference_size is ABI-frozen at 64 on several toolchains, so the
// engine uses its own constant: 128 on Apple arm64, 64 everywhere else.
inline constexpr std::size_t kCacheLineBytes =
    (kOs == Os::Apple && kArch == Arch::Arm64) ? std::size_t{128} : std::size_t{64};

[[nodiscard]] constexpr const char* os_name(Os os) noexcept {
  switch (os) {
    case Os::Windows: return "windows";
    case Os::Linux: return "linux";
    case Os::Android: return "android";
    case Os::Apple: return "apple";
    case Os::Unknown: break;
  }
  return "unknown";
}

[[nodiscard]] constexpr const char* arch_name(Arch arch) noexcept {
  switch (arch) {
    case Arch::X64: return "x64";
    case Arch::Arm64: return "arm64";
    case Arch::Unknown: break;
  }
  return "unknown";
}

[[nodiscard]] constexpr const char* compiler_name(Compiler c) noexcept {
  switch (c) {
    case Compiler::Msvc: return "msvc";
    case Compiler::Gcc: return "gcc";
    case Compiler::Clang: return "clang";
    case Compiler::Unknown: break;
  }
  return "unknown";
}

}  // namespace engine::pal
