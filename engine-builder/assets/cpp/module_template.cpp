// =============================================================================
// module_template.cpp — implementation of module_template.h
//
// COPY TO: engine/<module>/src/<module>.cpp; change the include below to
//          #include <engine/<module>/<module>.h>
// Demonstrates: Result-returning lifecycle with full rollback, Persistent storage handed in (no
// heap), PROFILE_SCOPE on every non-trivial function, HOT_PATH_SCOPE on the per-frame loop,
// degenerate-input handling (NaN, negative, empty, mismatched sizes, capacity exhaustion).
// =============================================================================

#include "module_template.h"

#include <cmath>
#include <cstdint>
#include <memory>
#include <numbers>

namespace engine::foo {

namespace {

constexpr float kTwoPi = 2.0f * std::numbers::pi_v<float>;

[[nodiscard]] bool finite_non_negative(float v) noexcept { return std::isfinite(v) && v >= 0.0f; }

}  // namespace

Result<void> FooModule::init(const FooConfig& config, std::span<std::byte> persistent) noexcept {
  PROFILE_SCOPE("FooModule::init");
  if (initialized()) {
    return engine::unexpected(FooError::AlreadyInitialized);
  }
  if (config.max_resources == 0) {
    return engine::unexpected(FooError::InvalidArgument);
  }
  const auto addr = reinterpret_cast<std::uintptr_t>(persistent.data());
  if (persistent.data() == nullptr || addr % alignof(FooResource) != 0) {
    return engine::unexpected(FooError::InvalidArgument);
  }
  if (persistent.size() < storage_bytes(config)) {
    return engine::unexpected(FooError::OutOfMemory);
  }
  // Start object lifetimes in the caller's bytes (implicit-lifetime type, value-initialised).
  auto* first = reinterpret_cast<FooResource*>(persistent.data());
  std::uninitialized_value_construct_n(first, config.max_resources);
  resources_ = std::span<FooResource>(first, config.max_resources);
  count_ = 0;
  return {};
}

Result<void> FooModule::shutdown() noexcept {
  PROFILE_SCOPE("FooModule::shutdown");
  // Storage belongs to the caller (Persistent tier); the module only forgets it.
  resources_ = {};
  count_ = 0;
  return {};
}

Result<FooResourceId> FooModule::register_resource(const FooResourceDesc& desc) noexcept {
  PROFILE_SCOPE("FooModule::register_resource");
  if (!initialized()) {
    return engine::unexpected(FooError::NotInitialized);
  }
  if (!finite_non_negative(desc.rate_multiplier)) {
    return engine::unexpected(FooError::InvalidArgument);
  }
  if (count_ >= resources_.size()) {
    return engine::unexpected(FooError::CapacityExceeded);
  }
  FooResource& r = resources_[count_];
  r.rate_multiplier = desc.rate_multiplier;
  r.generation += 1;
  ++count_;
  return static_cast<FooResourceId>(count_);  // id = index + 1, so 0 stays invalid
}

Result<const FooResource*> FooModule::find(FooResourceId id) const noexcept {
  const auto raw = static_cast<std::uint32_t>(id);
  if (!initialized()) {
    return engine::unexpected(FooError::NotInitialized);
  }
  if (raw == 0 || raw > count_) {
    return engine::unexpected(FooError::NotFound);
  }
  return &resources_[raw - 1];
}

Result<std::uint32_t> FooSystem::update(const FooModule& module, std::span<const FooDriver> drivers,
                                        std::span<FooComponent> components, float dt) noexcept {
  PROFILE_SCOPE("FooSystem::update");
  if (!module.initialized()) {
    return engine::unexpected(FooError::NotInitialized);
  }
  if (!finite_non_negative(dt) || drivers.size() != components.size()) {
    return engine::unexpected(FooError::InvalidArgument);
  }
  HOT_PATH_SCOPE();
  std::uint32_t sanitized = 0;
  for (std::size_t i = 0; i < components.size(); ++i) {
    FooComponent& c = components[i];
    c.flags &= ~(kFooFlagDirty | kFooFlagSanitized);
    if ((c.flags & kFooFlagActive) == 0u) {
      continue;
    }
    float rate = 1.0f;
    if (auto r = module.find(c.resource)) {
      rate = (*r)->rate_multiplier;
    }
    const float scale = drivers[i].time_scale;
    const float next = c.phase + c.strength * rate * (std::isfinite(scale) ? scale : 0.0f) * dt;
    if (!std::isfinite(next) || !std::isfinite(c.strength)) {
      c.phase = 0.0f;
      c.flags |= kFooFlagSanitized | kFooFlagDirty;
      ++sanitized;
      continue;
    }
    float wrapped = std::fmod(next, kTwoPi);
    if (wrapped < 0.0f) {
      wrapped += kTwoPi;
    }
    if (wrapped != c.phase) {
      c.phase = wrapped;
      c.flags |= kFooFlagDirty;
    }
  }
  return sanitized;
}

}  // namespace engine::foo
