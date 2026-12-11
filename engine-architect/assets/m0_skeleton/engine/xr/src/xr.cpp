#include <engine/xr/xr.h>

#include <cmath>

namespace engine::xr {

using core::ErrorCode;
using core::make_error;

Result<NullXRBackend> NullXRBackend::create(std::uint32_t refresh_hz, float ipd_m) noexcept {
  if (refresh_hz == 0 || refresh_hz > 1000) {
    return make_error(ErrorCode::InvalidArgument, "NullXRBackend: refresh rate must be 1..1000 Hz");
  }
  if (!std::isfinite(ipd_m) || ipd_m <= 0.f || ipd_m > 0.1f) {
    return make_error(ErrorCode::InvalidArgument, "NullXRBackend: IPD must be in (0, 0.1] m");
  }
  return NullXRBackend(1'000'000'000ull / refresh_hz, ipd_m);
}

Result<void> NullXRBackend::begin_session() noexcept {
  if (state_ != State::Idle) {
    return make_error(ErrorCode::InvalidState, "NullXRBackend: session already running");
  }
  state_ = State::Running;
  frame_ = 0;
  return {};
}

Result<XrFrameTiming> NullXRBackend::wait_frame() noexcept {
  if (state_ != State::Running) {
    return make_error(ErrorCode::InvalidState, "NullXRBackend: wait_frame needs a running session outside a frame");
  }
  state_ = State::InFrame;
  return XrFrameTiming{(frame_ + 1) * period_ns_, period_ns_, true};
}

XrPose NullXRBackend::head_pose(std::uint64_t display_time_ns) const noexcept {
  constexpr std::uint64_t kPeriodNs = 2'000'000'000ull;
  constexpr float kAmplitude = 0.05f;
  // Integer phase in [0, kPeriodNs) -> triangle wave in [-1, 1] using only exact-ish arithmetic.
  const std::uint64_t phase = display_time_ns % kPeriodNs;
  const float t = static_cast<float>(static_cast<double>(phase) / static_cast<double>(kPeriodNs));
  const float tri = t < 0.5f ? (4.f * t - 1.f) : (3.f - 4.f * t);
  XrPose p;
  p.position = {kAmplitude * tri, kHeadHeightM, 0.f};
  return p;
}

Result<std::array<XrView, 2>> NullXRBackend::locate_views(std::uint64_t display_time_ns) noexcept {
  if (state_ != State::InFrame) {
    return make_error(ErrorCode::InvalidState, "NullXRBackend: locate_views outside wait_frame/end_frame");
  }
  const XrPose head = head_pose(display_time_ns);
  std::array<XrView, 2> views{};
  const float half = ipd_m_ * 0.5f;
  views[0].pose = head;
  views[1].pose = head;
  // Identity head orientation: the eye axis is world X.
  views[0].pose.position[0] = head.position[0] - half;
  views[1].pose.position[0] = head.position[0] + half;
  return views;
}

Result<void> NullXRBackend::end_frame() noexcept {
  if (state_ != State::InFrame) {
    return make_error(ErrorCode::InvalidState, "NullXRBackend: end_frame without wait_frame");
  }
  state_ = State::Running;
  ++frame_;
  return {};
}

Result<void> NullXRBackend::end_session() noexcept {
  if (state_ == State::Idle) {
    return make_error(ErrorCode::InvalidState, "NullXRBackend: no session");
  }
  state_ = State::Idle;
  return {};
}

}  // namespace engine::xr
