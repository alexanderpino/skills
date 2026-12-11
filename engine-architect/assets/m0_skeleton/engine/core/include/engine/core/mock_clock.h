#pragma once
// Clock seam. Simulation and tests take an IClock& instead of calling pal::now_ns() directly,
// so a test can step time exactly and a replay never depends on how fast the host is.

#include <cstdint>
#include <limits>

#include <engine/platform/clock.h>

namespace engine::core {

class IClock {
 public:
  virtual ~IClock() = default;
  [[nodiscard]] virtual std::uint64_t now_ns() const noexcept = 0;

 protected:
  IClock() = default;
  IClock(const IClock&) = default;
  IClock& operator=(const IClock&) = default;
  IClock(IClock&&) = default;
  IClock& operator=(IClock&&) = default;
};

class SystemClock final : public IClock {
 public:
  [[nodiscard]] std::uint64_t now_ns() const noexcept override { return pal::now_ns(); }
};

class MockClock final : public IClock {
 public:
  explicit MockClock(std::uint64_t start_ns = 0) noexcept : now_(start_ns) {}
  [[nodiscard]] std::uint64_t now_ns() const noexcept override { return now_; }
  void set_ns(std::uint64_t ns) noexcept { now_ = ns; }
  // Saturates at UINT64_MAX instead of wrapping: a monotonic clock must never go backwards.
  void advance_ns(std::uint64_t delta) noexcept {
    const std::uint64_t max = std::numeric_limits<std::uint64_t>::max();
    now_ = (delta > max - now_) ? max : now_ + delta;
  }

 private:
  std::uint64_t now_;
};

}  // namespace engine::core
