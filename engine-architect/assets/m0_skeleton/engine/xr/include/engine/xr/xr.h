#pragma once
// XR seam shaped like the OpenXR frame loop (xrBeginSession / xrWaitFrame / xrLocateViews /
// xrEndFrame) so the M1+ OpenXR backend is a drop-in. NullXRBackend needs no runtime: its head
// pose is a scripted, purely arithmetic function of the frame index (no libm calls), so stereo
// captures are bit-reproducible on every host.

#include <array>
#include <cstdint>

#include <engine/core/result.h>

namespace engine::xr {

using core::Result;

struct XrPose {
  std::array<float, 3> position{};                    // metres, stage space, +Y up
  std::array<float, 4> orientation{0.f, 0.f, 0.f, 1.f};  // x, y, z, w
};

struct XrFov {
  float angle_left = -0.785398f;  // radians
  float angle_right = 0.785398f;
  float angle_up = 0.785398f;
  float angle_down = -0.785398f;
};

struct XrView {
  XrPose pose{};
  XrFov fov{};
};

struct XrFrameTiming {
  std::uint64_t predicted_display_time_ns = 0;
  std::uint64_t predicted_period_ns = 0;
  bool should_render = true;
};

class IXRBackend {
 public:
  virtual ~IXRBackend() = default;
  [[nodiscard]] virtual Result<void> begin_session() noexcept = 0;
  // Blocks (real runtimes) until the next frame; returns when it will hit the display.
  [[nodiscard]] virtual Result<XrFrameTiming> wait_frame() noexcept = 0;
  // Eye poses predicted for `display_time_ns`; [0] = left, [1] = right.
  [[nodiscard]] virtual Result<std::array<XrView, 2>> locate_views(std::uint64_t display_time_ns) noexcept = 0;
  [[nodiscard]] virtual Result<void> end_frame() noexcept = 0;
  [[nodiscard]] virtual Result<void> end_session() noexcept = 0;
  [[nodiscard]] virtual const char* name() const noexcept = 0;

 protected:
  IXRBackend() = default;
  IXRBackend(const IXRBackend&) = default;
  IXRBackend& operator=(const IXRBackend&) = default;
  IXRBackend(IXRBackend&&) = default;
  IXRBackend& operator=(IXRBackend&&) = default;
};

class NullXRBackend final : public IXRBackend {
 public:
  static constexpr float kDefaultIpdM = 0.064f;
  static constexpr float kHeadHeightM = 1.7f;

  // refresh_hz in [1, 1000]; ipd_m finite in (0, 0.1].
  [[nodiscard]] static Result<NullXRBackend> create(std::uint32_t refresh_hz = 90, float ipd_m = kDefaultIpdM) noexcept;

  [[nodiscard]] Result<void> begin_session() noexcept override;
  [[nodiscard]] Result<XrFrameTiming> wait_frame() noexcept override;
  [[nodiscard]] Result<std::array<XrView, 2>> locate_views(std::uint64_t display_time_ns) noexcept override;
  [[nodiscard]] Result<void> end_frame() noexcept override;
  [[nodiscard]] Result<void> end_session() noexcept override;
  [[nodiscard]] const char* name() const noexcept override { return "null_xr"; }

  // Scripted head pose for a display time: a 0.05 m triangle-wave sway on X with a 2 s period.
  [[nodiscard]] XrPose head_pose(std::uint64_t display_time_ns) const noexcept;
  [[nodiscard]] float ipd() const noexcept { return ipd_m_; }
  [[nodiscard]] std::uint64_t frames() const noexcept { return frame_; }

 private:
  NullXRBackend(std::uint64_t period_ns, float ipd_m) noexcept : period_ns_(period_ns), ipd_m_(ipd_m) {}

  enum class State : std::uint8_t { Idle, Running, InFrame };
  std::uint64_t period_ns_;
  float ipd_m_;
  State state_ = State::Idle;
  std::uint64_t frame_ = 0;
};

}  // namespace engine::xr
