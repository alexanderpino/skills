#ifndef ENGINE_TEMPLATE_MODULE_TEMPLATE_H
#define ENGINE_TEMPLATE_MODULE_TEMPLATE_H
// =============================================================================
// module_template.h — scaffold for one engine module: lifecycle + components + one system
//
// COPY TO: engine/<module>/include/engine/<module>/<module>.h and
//          engine/<module>/src/<module>.cpp (from module_template.cpp), then rename:
//          namespace engine::foo -> engine::<module>; Foo* -> <Module>*; "foo" strings.
//          <module> must be a folder of the CMake layer target that owns it (engine_core,
//          engine_systems, engine_world); never include a higher layer.
// TESTS GO TO: tests/unit/<module>/<module>_test.cpp (labels: unit, degenerate).
//
// Rules this scaffold enforces (blueprints: core-memory-and-cpp23, world-ecs-and-lwc):
//   - C++23, no exceptions: every fallible call returns Result<T> (engine::expected<T, FooError>).
//     In-repo, swap FooError for engine::core::Error from <engine/core/result.h>.
//   - No heap: init() receives its Persistent-tier storage; the system writes no memory it did
//     not get as a span. HOT_PATH_SCOPE() marks the per-frame path (counted allocation guard).
//   - Components are plain data: trivially copyable, standard layout, no pointers, no bool
//     (use flag bits), size budgeted by static_assert. They live in ECS chunks, are memcpy'd
//     across threads and hashed for replay.
//   - Systems declare their access (reads / writes) so the scheduler can run non-conflicting
//     systems in parallel and order conflicting ones deterministically.
//   - PROFILE_SCOPE / HOT_PATH_SCOPE come from <engine/core/profile.h> / <engine/core/hot_path_guard.h>
//     when included first; otherwise they compile to nothing (zero cost).
// =============================================================================

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>
#include <type_traits>
#include <version>

#ifndef ENGINE_TEMPLATE_EXPECTED_SHIM
#define ENGINE_TEMPLATE_EXPECTED_SHIM
#if __has_include(<engine/platform/expected.h>)
#include <engine/platform/expected.h>  // engine repo: always this one
#elif defined(__cpp_lib_expected) && __cpp_lib_expected >= 202211L
#include <expected>
namespace engine {
using std::expected;
using std::unexpected;
}  // namespace engine
#elif __has_include("expected_shim.h")
#include "expected_shim.h"  // stand-alone compile of the skill's template folder only
#else
#error "std::expected unavailable (clang < 19 with libstdc++ 13): build inside the engine repo, which provides <engine/platform/expected.h>"
#endif
#endif  // ENGINE_TEMPLATE_EXPECTED_SHIM

#ifndef PROFILE_SCOPE
#define PROFILE_SCOPE(name_literal) static_cast<void>(0)
#endif
#ifndef HOT_PATH_SCOPE
#define HOT_PATH_SCOPE() static_cast<void>(0)
#endif

namespace engine::foo {

enum class FooError : std::uint8_t {
  InvalidArgument,     // NaN/negative dt, mismatched spans, bad config
  OutOfMemory,         // persistent storage too small for the configured capacity
  CapacityExceeded,    // resource table full
  AlreadyInitialized,  // init() twice without shutdown()
  NotInitialized,      // call before init() or after shutdown()
  NotFound,            // resource id unknown
};

template <class T>
using Result = engine::expected<T, FooError>;

// Stable id of a module-owned resource. 0 is invalid. Never an index into an unstable array.
enum class FooResourceId : std::uint32_t { Invalid = 0 };

enum FooFlagBits : std::uint32_t {
  kFooFlagNone = 0u,
  kFooFlagActive = 1u << 0,
  kFooFlagDirty = 1u << 1,  // set when the system changed the component this tick
  kFooFlagSanitized = 1u << 2,  // a non-finite value was reset (counted, reported once per frame)
};

// --- Components (plain data) -------------------------------------------------------------------
struct FooComponent {
  FooResourceId resource{FooResourceId::Invalid};
  float strength = 1.0f;  // units per second
  float phase = 0.0f;     // radians, kept in [0, 2*pi)
  std::uint32_t flags = kFooFlagNone;
};
static_assert(std::is_trivially_copyable_v<FooComponent>, "components are memcpy'd across threads and chunks");
static_assert(std::is_standard_layout_v<FooComponent>, "stable layout for the C ABI and tooling reflection");
static_assert(sizeof(FooComponent) == 16 && alignof(FooComponent) == 4, "budget: 4 per 64 B cache line");

struct FooDriver {  // read-only input written by another system
  float time_scale = 1.0f;
};
static_assert(std::is_trivially_copyable_v<FooDriver> && sizeof(FooDriver) == 4);

// --- Module-owned resources (Persistent tier) ---------------------------------------------------
struct FooResourceDesc {
  float rate_multiplier = 1.0f;  // must be finite and >= 0
};
struct FooResource {
  float rate_multiplier = 1.0f;
  std::uint32_t generation = 0;
};
static_assert(std::is_trivially_copyable_v<FooResource>);

struct FooConfig {
  std::uint32_t max_resources = 256;  // budget from profile.json; never grows at runtime
};

class FooModule {
 public:
  FooModule() noexcept = default;
  ~FooModule() = default;
  FooModule(const FooModule&) = delete;
  FooModule& operator=(const FooModule&) = delete;
  FooModule(FooModule&&) = delete;
  FooModule& operator=(FooModule&&) = delete;

  // Bytes of Persistent-tier storage init() needs for `config` (alignment: alignof(FooResource)).
  [[nodiscard]] static constexpr std::size_t storage_bytes(const FooConfig& config) noexcept {
    return std::size_t{config.max_resources} * sizeof(FooResource);
  }

  // Errors: AlreadyInitialized, InvalidArgument (capacity 0 or misaligned storage), OutOfMemory.
  [[nodiscard]] Result<void> init(const FooConfig& config, std::span<std::byte> persistent) noexcept;
  // Idempotent: shutting down a module that is not initialised succeeds.
  [[nodiscard]] Result<void> shutdown() noexcept;
  [[nodiscard]] bool initialized() const noexcept { return resources_.data() != nullptr; }

  [[nodiscard]] Result<FooResourceId> register_resource(const FooResourceDesc& desc) noexcept;
  [[nodiscard]] Result<const FooResource*> find(FooResourceId id) const noexcept;
  [[nodiscard]] std::uint32_t resource_count() const noexcept { return count_; }

 private:
  std::span<FooResource> resources_{};
  std::uint32_t count_ = 0;
};

// --- System with declared access ----------------------------------------------------------------
enum class ComponentId : std::uint16_t { FooComponent = 1, FooDriver = 2 };

struct SystemAccess {
  std::span<const ComponentId> reads;
  std::span<const ComponentId> writes;
};

// Two systems conflict when either writes something the other reads or writes. Non-conflicting
// systems may run in parallel; conflicting ones run in registration order (deterministic).
[[nodiscard]] constexpr bool conflicts(const SystemAccess& a, const SystemAccess& b) noexcept {
  for (const ComponentId w : a.writes) {
    for (const ComponentId r : b.reads) {
      if (w == r) return true;
    }
    for (const ComponentId x : b.writes) {
      if (w == x) return true;
    }
  }
  for (const ComponentId w : b.writes) {
    for (const ComponentId r : a.reads) {
      if (w == r) return true;
    }
  }
  return false;
}

class FooSystem {
 public:
  static constexpr std::array<ComponentId, 1> kReads{ComponentId::FooDriver};
  static constexpr std::array<ComponentId, 1> kWrites{ComponentId::FooComponent};
  static constexpr const char* kName = "FooSystem";

  [[nodiscard]] static constexpr SystemAccess access() noexcept { return SystemAccess{kReads, kWrites}; }

  // Advances every component of one chunk. `drivers` and `components` are parallel columns of
  // the same chunk (same length). Non-finite state is reset and flagged, never propagated.
  // Returns the number of components that had to be sanitised.
  [[nodiscard]] static Result<std::uint32_t> update(const FooModule& module, std::span<const FooDriver> drivers,
                                                    std::span<FooComponent> components, float dt) noexcept;
};

}  // namespace engine::foo

#endif  // ENGINE_TEMPLATE_MODULE_TEMPLATE_H
