#include <engine/core/profile.h>

#include <algorithm>
#include <array>
#include <atomic>

#include <engine/platform/clock.h>

namespace engine::core {
namespace {

constinit std::array<ProfileEvent, kProfileRingCapacity> g_ring{};
constinit std::atomic<std::uint64_t> g_cursor{0};
constinit thread_local std::uint32_t t_zone_depth = 0;

}  // namespace

void profile_record(const ProfileEvent& event) noexcept {
  const std::uint64_t slot = g_cursor.fetch_add(1, std::memory_order_relaxed);
  g_ring[static_cast<std::size_t>(slot % kProfileRingCapacity)] = event;
}

std::size_t profile_snapshot(std::span<ProfileEvent> out) noexcept {
  const std::uint64_t total = g_cursor.load(std::memory_order_acquire);
  const std::uint64_t available = std::min<std::uint64_t>(total, kProfileRingCapacity);
  const auto n = static_cast<std::size_t>(std::min<std::uint64_t>(available, out.size()));
  const std::uint64_t first = total - n;
  for (std::size_t i = 0; i < n; ++i) {
    out[i] = g_ring[static_cast<std::size_t>((first + i) % kProfileRingCapacity)];
  }
  return n;
}

std::uint64_t profile_event_count() noexcept { return g_cursor.load(std::memory_order_relaxed); }

void profile_reset() noexcept { g_cursor.store(0, std::memory_order_release); }

ProfileZone::ProfileZone(const char* name) noexcept : name_(name), begin_ns_(pal::now_ns()), depth_(t_zone_depth++) {}

ProfileZone::~ProfileZone() {
  --t_zone_depth;
  profile_record(ProfileEvent{name_, begin_ns_, pal::now_ns(), depth_});
}

}  // namespace engine::core
