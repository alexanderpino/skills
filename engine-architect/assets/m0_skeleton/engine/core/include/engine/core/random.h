#pragma once
// PCG32 (PCG-XSH-RR, 64-bit state, 32-bit output; O'Neill 2014). Chosen because it is tiny,
// fast, statistically strong, and fully specified by integer arithmetic: the same seed gives the
// same sequence on every compiler and ISA, which replay and lockstep require. std::mt19937 is
// also portable but 2.5 KB of state; std::uniform_*_distribution is NOT portable across
// standard libraries, so the bounded/float helpers below are defined here explicitly.
//
// Known-answer test (reference pcg32 demo): seed(42, 54) produces
//   0xa15c02b7 0x7b47f409 0xba1d3330 0x83d2f293 0xbfa4784b 0xcbed606e
// tests/unit/test_core.cpp checks this sequence.

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace engine::core {

class IRandom {
 public:
  virtual ~IRandom() = default;
  [[nodiscard]] virtual std::uint32_t next_u32() noexcept = 0;

 protected:
  IRandom() = default;
  IRandom(const IRandom&) = default;
  IRandom& operator=(const IRandom&) = default;
  IRandom(IRandom&&) = default;
  IRandom& operator=(IRandom&&) = default;
};

class Pcg32 final : public IRandom {
 public:
  static constexpr std::uint64_t kMultiplier = 6364136223846793005ull;
  static constexpr std::uint64_t kDefaultStream = 0xda3e39cb94b95bdbull;

  constexpr explicit Pcg32(std::uint64_t seed_value = 0x853c49e6748fea9bull,
                           std::uint64_t stream = kDefaultStream) noexcept {
    seed(seed_value, stream);
  }

  constexpr void seed(std::uint64_t initstate, std::uint64_t initseq) noexcept {
    state_ = 0u;
    inc_ = (initseq << 1u) | 1u;  // increment must be odd for a full-period LCG
    (void)next();
    state_ += initstate;
    (void)next();
  }

  constexpr std::uint32_t next() noexcept {
    const std::uint64_t old = state_;
    state_ = old * kMultiplier + inc_;
    const auto xorshifted = static_cast<std::uint32_t>(((old >> 18u) ^ old) >> 27u);
    const auto rot = static_cast<std::uint32_t>(old >> 59u);
    return (xorshifted >> rot) | (xorshifted << ((0u - rot) & 31u));
  }

  [[nodiscard]] std::uint32_t next_u32() noexcept override { return next(); }

  // Unbiased value in [0, bound) by rejection (the reference pcg32_boundedrand_r).
  // bound == 0 returns 0: there is no empty range to sample from, and callers get a defined value.
  constexpr std::uint32_t next_bounded(std::uint32_t bound) noexcept {
    if (bound == 0) {
      return 0;
    }
    const std::uint32_t threshold = (0u - bound) % bound;
    for (;;) {
      const std::uint32_t r = next();
      if (r >= threshold) {
        return r % bound;
      }
    }
  }

  // Uniform float in [0, 1) with 24 random bits: exact, identical on every IEEE-754 host.
  constexpr float next_float01() noexcept { return static_cast<float>(next() >> 8u) * 0x1.0p-24f; }

  // Uniform in [lo, hi); returns lo when hi <= lo.
  constexpr float next_float_range(float lo, float hi) noexcept {
    return hi > lo ? lo + (hi - lo) * next_float01() : lo;
  }

  [[nodiscard]] constexpr std::uint64_t state() const noexcept { return state_; }
  [[nodiscard]] constexpr std::uint64_t increment() const noexcept { return inc_; }

 private:
  std::uint64_t state_ = 0;
  std::uint64_t inc_ = 1;
};

// Scripted sequence for tests; repeats cyclically. An empty script yields 0 forever.
class MockRandom final : public IRandom {
 public:
  static constexpr std::size_t kMaxValues = 64;

  explicit MockRandom(std::span<const std::uint32_t> values) noexcept
      : count_(std::min(values.size(), kMaxValues)) {
    std::copy_n(values.begin(), count_, values_.begin());
  }

  [[nodiscard]] std::uint32_t next_u32() noexcept override {
    if (count_ == 0) {
      return 0;
    }
    const std::uint32_t v = values_[cursor_];
    cursor_ = (cursor_ + 1) % count_;
    return v;
  }

 private:
  std::array<std::uint32_t, kMaxValues> values_{};
  std::size_t count_ = 0;
  std::size_t cursor_ = 0;
};

}  // namespace engine::core
