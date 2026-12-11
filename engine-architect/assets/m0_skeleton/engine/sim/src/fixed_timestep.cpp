#include <engine/sim/fixed_timestep.h>

#include <cmath>

namespace engine::sim {

using core::ErrorCode;
using core::make_error;

Result<FixedTimestep> FixedTimestep::create(const FixedTimestepConfig& c) noexcept {
  if (!std::isfinite(c.max_frame_dt) || c.max_frame_dt <= 0.0 || c.max_frame_dt > 10.0) {
    return make_error(ErrorCode::InvalidArgument, "FixedTimestep: max_frame_dt must be in (0, 10] s");
  }
  if (!std::isfinite(c.step_seconds) || c.step_seconds <= 0.0 || c.step_seconds > c.max_frame_dt) {
    return make_error(ErrorCode::InvalidArgument, "FixedTimestep: step must be in (0, max_frame_dt]");
  }
  if (c.max_steps_per_frame == 0) {
    return make_error(ErrorCode::InvalidArgument, "FixedTimestep: max_steps_per_frame must be >= 1");
  }
  const auto step_ns = static_cast<std::uint64_t>(std::llround(c.step_seconds * 1e9));
  if (step_ns == 0) {
    return make_error(ErrorCode::InvalidArgument, "FixedTimestep: step rounds to 0 ns");
  }
  const auto max_ns = static_cast<std::uint64_t>(std::llround(c.max_frame_dt * 1e9));
  return FixedTimestep(step_ns, max_ns, c.max_steps_per_frame);
}

std::uint32_t FixedTimestep::advance(double dt) noexcept {
  std::uint64_t dt_ns = 0;
  if (!(dt >= 0.0)) {  // NaN compares false: both NaN and negative land here
    ++invalid_dt_;
  } else if (dt * 1e9 >= static_cast<double>(max_frame_ns_)) {  // also catches +Inf
    if (dt * 1e9 > static_cast<double>(max_frame_ns_)) {
      ++clamped_dt_;
    }
    dt_ns = max_frame_ns_;
  } else {
    dt_ns = static_cast<std::uint64_t>(std::llround(dt * 1e9));
  }
  accumulator_ns_ += dt_ns;
  std::uint64_t steps = accumulator_ns_ / step_ns_;
  if (steps > max_steps_) {
    const std::uint64_t excess = steps - max_steps_;
    dropped_ns_ += excess * step_ns_;
    steps = max_steps_;
  }
  // Keep only the sub-step remainder; dropped whole steps are gone for good.
  accumulator_ns_ %= step_ns_;
  total_steps_ += steps;
  return static_cast<std::uint32_t>(steps);
}

}  // namespace engine::sim
