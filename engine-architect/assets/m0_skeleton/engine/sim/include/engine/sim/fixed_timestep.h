#pragma once
// Fixed-timestep accumulator (Gaffer, "Fix Your Timestep!"). The simulation always advances in
// exact `step` increments, which is what makes it reproducible; rendering interpolates with
// alpha = accumulator / step. Time is accumulated in integer nanoseconds so the step count for a
// given dt sequence never depends on floating-point summation order.
//
// Guards: frame dt is clamped to max_frame_dt (a debugger pause must not fast-forward the world);
// NaN or negative dt is treated as 0 and counted; at most max_steps_per_frame steps run per frame
// and the excess time is dropped and counted (no "spiral of death" when a step is slower than
// real time).

#include <cstdint>

#include <engine/core/result.h>

namespace engine::sim {

using core::Result;

struct FixedTimestepConfig {
  double step_seconds = 1.0 / 60.0;
  double max_frame_dt = 0.25;
  std::uint32_t max_steps_per_frame = 8;
};

class FixedTimestep {
 public:
  // step in (0, max_frame_dt], max_frame_dt finite and <= 10 s, max_steps >= 1.
  [[nodiscard]] static Result<FixedTimestep> create(const FixedTimestepConfig& config = {}) noexcept;

  // Feeds one frame's elapsed time; returns how many fixed steps to run now.
  [[nodiscard]] std::uint32_t advance(double frame_dt_seconds) noexcept;

  [[nodiscard]] double alpha() const noexcept {
    return static_cast<double>(accumulator_ns_) / static_cast<double>(step_ns_);
  }
  [[nodiscard]] std::uint64_t step_ns() const noexcept { return step_ns_; }
  [[nodiscard]] double step_seconds() const noexcept { return static_cast<double>(step_ns_) * 1e-9; }
  [[nodiscard]] std::uint64_t total_steps() const noexcept { return total_steps_; }
  [[nodiscard]] std::uint64_t invalid_dt_count() const noexcept { return invalid_dt_; }
  [[nodiscard]] std::uint64_t clamped_dt_count() const noexcept { return clamped_dt_; }
  [[nodiscard]] std::uint64_t dropped_ns() const noexcept { return dropped_ns_; }

 private:
  FixedTimestep(std::uint64_t step_ns, std::uint64_t max_frame_ns, std::uint32_t max_steps) noexcept
      : step_ns_(step_ns), max_frame_ns_(max_frame_ns), max_steps_(max_steps) {}

  std::uint64_t step_ns_;
  std::uint64_t max_frame_ns_;
  std::uint32_t max_steps_;
  std::uint64_t accumulator_ns_ = 0;
  std::uint64_t total_steps_ = 0;
  std::uint64_t invalid_dt_ = 0;
  std::uint64_t clamped_dt_ = 0;
  std::uint64_t dropped_ns_ = 0;
};

}  // namespace engine::sim
