#pragma once
// PROFILE_SCOPE("name"): zero cost unless ENGINE_PROFILE=1. When enabled, an RAII zone records
// {name, begin, end, depth} into a fixed-size ring buffer (no allocation, oldest entries are
// overwritten). ENGINE_TRACY=1 additionally forwards each zone to Tracy; that path needs the
// Tracy dependency, so it is a hook point only until a milestone adds it.

#include <cstddef>
#include <cstdint>
#include <span>

#include <engine/core/macros.h>

#if ENGINE_TRACY
#include <tracy/Tracy.hpp>
#define ENGINE_TRACY_ZONE(name_literal) ZoneScopedN(name_literal)
#else
#define ENGINE_TRACY_ZONE(name_literal) static_cast<void>(0)
#endif

namespace engine::core {

inline constexpr bool kProfileEnabled = ENGINE_PROFILE != 0;
inline constexpr std::size_t kProfileRingCapacity = 4096;

struct ProfileEvent {
  const char* name = nullptr;  // string literal
  std::uint64_t begin_ns = 0;
  std::uint64_t end_ns = 0;
  std::uint32_t depth = 0;
};

// Writers claim slots with an atomic cursor. Take snapshots at a frame boundary, when no zone is
// being written; a snapshot racing a writer can observe a half-written event.
void profile_record(const ProfileEvent& event) noexcept;
// Copies the most recent min(recorded, out.size(), capacity) events, oldest first.
[[nodiscard]] std::size_t profile_snapshot(std::span<ProfileEvent> out) noexcept;
[[nodiscard]] std::uint64_t profile_event_count() noexcept;
void profile_reset() noexcept;

class ProfileZone {
 public:
  explicit ProfileZone(const char* name) noexcept;
  ~ProfileZone();
  ProfileZone(const ProfileZone&) = delete;
  ProfileZone& operator=(const ProfileZone&) = delete;
  ProfileZone(ProfileZone&&) = delete;
  ProfileZone& operator=(ProfileZone&&) = delete;

 private:
  const char* name_;
  std::uint64_t begin_ns_;
  std::uint32_t depth_;
};

}  // namespace engine::core

#if ENGINE_PROFILE
#define PROFILE_SCOPE(name_literal)                                                   \
  const ::engine::core::ProfileZone ENGINE_CONCAT(engine_profile_zone_, __LINE__){name_literal}; \
  ENGINE_TRACY_ZONE(name_literal)
#else
#define PROFILE_SCOPE(name_literal) ENGINE_TRACY_ZONE(name_literal)
#endif
