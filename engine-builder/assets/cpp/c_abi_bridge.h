/* =============================================================================
 * c_abi_bridge.h — the engine's one C ABI header (host <-> gameplay module, editor <-> engine)
 * (blueprint: gameplay-scripting-and-editor §2-§3; managed side: assets/csharp/EditorBridge.cs)
 *
 * COPY TO: engine/scripting/include/engine/scripting/engine_abi.h
 *   This IS the blueprint's engine_abi.h: the same status codes, structs and signatures, plus the
 *   example component and the two additive exports marked below. Needs
 *   engine/platform/include/engine/platform/export.h (assets/cpp/export.h).
 *   engine/editor/src/engine_capi.cpp is two lines:
 *     #define ENGINE_CAPI_IMPLEMENTATION
 *     #include "engine/scripting/engine_abi.h"
 *   (or move the implementation block below into it). It builds into the new SHARED target
 *   `engine_capi` (rank 4, registered in cmake/EngineLayering.cmake, compiled with
 *   -DENGINE_CAPI_BUILD, links engine_world). engine_core stays STATIC; ship builds never link
 *   engine_capi (ENGINE_EDITOR=OFF).
 * TESTS GO TO: tests/integration/editor/engine_abi_test.cpp (labels: unit, degenerate) — every
 *   export with NULL handles, NULL out-pointers, zero sizes, short struct_size, stale ids, NaN dt;
 *   plus one TU compiled as C11 that includes this header.
 *
 * Bridge invariants (each one is a production crash class):
 *   - Only C types cross: fixed-width integers, double, size_t, opaque struct pointers, POD structs.
 *     No std::string, references, templates, C++ enums, RAII types, virtuals.
 *   - Nothing throws across the boundary: every export is extern "C" and noexcept, and calls only
 *     noexcept engine code (new (std::nothrow), M0 Result APIs).
 *   - EngineStatus is uint32_t; the codes are anonymous-enum constants, never an enum TYPE.
 *   - Handles are opaque pointers; every destroy accepts NULL; every out-pointer is nulled before work.
 *   - Extensible structs start with struct_size; a larger struct_size is a newer caller (accepted).
 *   - Strings are UTF-8 with explicit lengths; the caller owns every buffer it passes in.
 *   - Component payloads are validated by ABI record (type id, abi version, size, alignment,
 *     layout hash) before any memcpy.
 *   - Not thread-safe per world: one caller thread (the editor's model thread) per WorldHandle.
 * ============================================================================= */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "engine/platform/export.h"
#ifdef __cplusplus
extern "C" {
#endif

typedef uint32_t EngineStatus; /* fixed width; never a C enum type across the ABI */
enum { ENGINE_OK = 0, ENGINE_INVALID_ARGUMENT = 1, ENGINE_ABI_MISMATCH = 2, ENGINE_INTERNAL_ERROR = 3,
       ENGINE_INVALID_HANDLE = 4, ENGINE_OUT_OF_MEMORY = 5, ENGINE_BUFFER_TOO_SMALL = 6 };

/* ---- Gameplay module boundary (exported by the module, never by engine_capi) ---------------- */
enum { GAMEPLAY_MODULE_API_VERSION = 1 };
typedef struct GameplayModuleApi {
  uint32_t struct_size;       /* sizeof as compiled by the module; fields are append-only */
  uint32_t api_version;       /* GAMEPLAY_MODULE_API_VERSION */
  uint64_t state_schema_hash; /* combined ComponentTraits layout hash of the module's components */
  EngineStatus (ENGINE_CALL *register_systems)(void* registrar);
  EngineStatus (ENGINE_CALL *unregister_systems)(void* registrar);
  EngineStatus (ENGINE_CALL *save_transient)(uint8_t* out, size_t capacity, size_t* out_written);
  EngineStatus (ENGINE_CALL *load_transient)(const uint8_t* data, size_t size);
} GameplayModuleApi;
/* The single exported symbol; NULL when host_api_version is unsupported. */
ENGINE_EXPORT const GameplayModuleApi* ENGINE_CALL gameplay_get_api(uint32_t host_api_version) ENGINE_NOEXCEPT;

/* ---- Editor bridge, implemented in engine/editor (target engine_capi) ------------------------- */
enum { ENGINE_API_VERSION = 1 };
typedef struct EngineHandle EngineHandle; /* opaque; never dereferenced by callers */
typedef struct WorldHandle WorldHandle;   /* opaque; destroy every world before its engine */
typedef uint64_t EngineEntityId;          /* runtime id (generation << 32) | index, 0 = null; persist GUIDs, never this */
typedef struct EngineConfig { uint32_t struct_size, api_version, flags, reserved; } EngineConfig;
typedef struct EngineComponentAbi { uint32_t struct_size, component_type_id, abi_version, alignment; uint64_t size, layout_hash; } EngineComponentAbi;

ENGINE_API EngineStatus ENGINE_CALL engine_create(const EngineConfig* config, EngineHandle** out_engine) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_destroy(EngineHandle* engine) ENGINE_NOEXCEPT; /* NULL accepted */
/* name: UTF-8 bytes; name_length excludes any trailing NUL. */
ENGINE_API EngineStatus ENGINE_CALL engine_world_create(EngineHandle* engine, const char* name, size_t name_length, WorldHandle** out_world) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_world_destroy(WorldHandle* world) ENGINE_NOEXCEPT; /* NULL accepted */
/* dt_seconds >= 0 (0 = paused step), > 0.25 clamped like FixedTimestep; NaN, +-inf or negative => InvalidArgument, world untouched. */
ENGINE_API EngineStatus ENGINE_CALL engine_world_tick(WorldHandle* world, double dt_seconds) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_entity_spawn(WorldHandle* world, EngineEntityId* out_entity) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_get_abi(uint32_t type_id, EngineComponentAbi* out_abi) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_set(WorldHandle* world, EngineEntityId entity, uint32_t type_id, const void* data, size_t byte_count) ENGINE_NOEXCEPT;
/* Thread's last error as UTF-8, always NUL-terminated when capacity > 0; *out_length is the full length
   (without the NUL). ENGINE_OK only when the whole message and its NUL fit (capacity > length). */
ENGINE_API EngineStatus ENGINE_CALL engine_last_error(char* buffer, size_t capacity, size_t* out_length) ENGINE_NOEXCEPT;

/* ---- Additive exports (append-only, same ENGINE_API_VERSION): the inspector reads values back
 *      and undo destroys what it spawned. Removing or reordering anything above is a break. ---- */
ENGINE_API EngineStatus ENGINE_CALL engine_entity_destroy(WorldHandle* world, EngineEntityId entity) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_get(WorldHandle* world, EngineEntityId entity, uint32_t type_id, void* out_data, size_t byte_count) ENGINE_NOEXCEPT;

/* ---- Example component exposed to tools: the ABI view of M0 engine::ecs::Transform ------------
 * Fixed layout whatever ENGINE_LARGE_WORLD selects for SimScalar (positions cross as double).
 * Layout string hashed (FNV-1a 64) into ENGINE_TRANSFORM_LAYOUT_HASH:
 * "EngineTransform;position:f64x3@0;scale:f32@24;reserved:u32@28;size=32;align=8" */
enum { ENGINE_COMPONENT_TRANSFORM = 1, ENGINE_TRANSFORM_ABI_VERSION = 1 };
#define ENGINE_TRANSFORM_LAYOUT_HASH UINT64_C(0x70fcf155a888017c)
typedef struct EngineTransform {
  double position[3]; /* metres, absolute (large-world coordinates) */
  float scale;        /* edge length in metres, finite and > 0 */
  uint32_t reserved;  /* explicit padding: always 0 */
} EngineTransform;

#ifdef __cplusplus
} /* extern "C" */
#endif

/* ===== Reference implementation: exactly one TU (engine_capi.cpp) defines ENGINE_CAPI_IMPLEMENTATION ===== */
#if defined(ENGINE_CAPI_IMPLEMENTATION) && defined(__cplusplus)
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <new>
#include <string_view>
#include <type_traits>

#include <engine/core/hash.h>
#include <engine/core/result.h>
#include <engine/ecs/world.h>
#include <engine/sim/fixed_timestep.h>

static_assert(sizeof(EngineTransform) == 32 && alignof(EngineTransform) == 8, "EngineTransform ABI drift");
static_assert(offsetof(EngineTransform, scale) == 24 && offsetof(EngineTransform, reserved) == 28);
static_assert(sizeof(EngineConfig) == 16 && sizeof(EngineComponentAbi) == 32 && offsetof(EngineComponentAbi, size) == 16);
static_assert(std::is_trivially_copyable_v<EngineTransform> && std::is_standard_layout_v<EngineTransform>);
static_assert(engine::core::fnv1a64(std::string_view{
                  "EngineTransform;position:f64x3@0;scale:f32@24;reserved:u32@28;size=32;align=8"}) ==
                  ENGINE_TRANSFORM_LAYOUT_HASH,
              "layout string changed: bump ENGINE_TRANSFORM_ABI_VERSION and the hash, update managed mirrors");

struct EngineHandle {
  std::uint32_t flags = 0;
  std::uint32_t live_worlds = 0;
};

struct WorldHandle {
  WorldHandle(EngineHandle* e, const engine::sim::FixedTimestep& step) noexcept : owner(e), stepper(step) {}
  EngineHandle* owner;
  engine::sim::FixedTimestep stepper;  // M0 accumulator: clamps dt > 0.25 s, never spirals
  engine::ecs::World world;            // M0 world: HandlePool entities + SoA columns
  char name[64] = {};
  std::size_t name_length = 0;
};

namespace engine::capi {

inline thread_local char t_last_error[256] = {};
inline thread_local std::size_t t_last_error_length = 0;

inline EngineStatus fail(EngineStatus status, std::string_view message) noexcept {
  const std::size_t n = message.size() < sizeof(t_last_error) ? message.size() : sizeof(t_last_error) - 1;
  std::memcpy(t_last_error, message.data(), n);
  t_last_error_length = n;
  return status;
}

// core::Error -> EngineStatus at the boundary; the message (a string literal) becomes the last error.
inline EngineStatus fail(const core::Error& e) noexcept {
  switch (e.code) {
    case core::ErrorCode::OutOfMemory:
    case core::ErrorCode::CapacityExceeded: return fail(ENGINE_OUT_OF_MEMORY, e.what);
    case core::ErrorCode::StaleHandle:
    case core::ErrorCode::DoubleRelease: return fail(ENGINE_INVALID_HANDLE, e.what);
    case core::ErrorCode::InvalidArgument:
    case core::ErrorCode::OutOfRange: return fail(ENGINE_INVALID_ARGUMENT, e.what);
    default: return fail(ENGINE_INTERNAL_ERROR, e.what);
  }
}

[[nodiscard]] constexpr EngineEntityId to_id(ecs::Entity e) noexcept {
  return (static_cast<EngineEntityId>(e.generation) << 32) | e.index;
}
[[nodiscard]] constexpr ecs::Entity to_entity(EngineEntityId id) noexcept {
  return ecs::Entity{static_cast<std::uint32_t>(id & 0xFFFFFFFFu), static_cast<std::uint32_t>(id >> 32)};
}
static_assert(to_id(ecs::Entity{}) == 0 && to_entity(to_id(ecs::Entity{5, 7})) == ecs::Entity{5, 7});

// Shared by set/get: world, type id and byte count are checked before the entity is resolved.
[[nodiscard]] inline EngineStatus check_component_call(const WorldHandle* world, const void* data, std::uint32_t type_id,
                                                       std::size_t byte_count, const char* fn) noexcept {
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, fn);
  if (data == nullptr) return fail(ENGINE_INVALID_ARGUMENT, fn);
  if (type_id != ENGINE_COMPONENT_TRANSFORM) return fail(ENGINE_INVALID_ARGUMENT, "unknown component type id");
  if (byte_count != sizeof(EngineTransform)) return fail(ENGINE_ABI_MISMATCH, "component byte_count != native size");
  return ENGINE_OK;
}

}  // namespace engine::capi

extern "C" {

ENGINE_API EngineStatus ENGINE_CALL engine_create(const EngineConfig* config, EngineHandle** out_engine) noexcept {
  using engine::capi::fail;
  if (out_engine == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_create: out_engine is NULL");
  *out_engine = nullptr;  // every out handle nulled before any work
  if (config == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_create: config is NULL");
  if (config->struct_size < sizeof(EngineConfig) || config->api_version != ENGINE_API_VERSION) {
    return fail(ENGINE_ABI_MISMATCH, "engine_create: struct_size or api_version");  // larger struct_size: accepted
  }
  if (config->reserved != 0) return fail(ENGINE_INVALID_ARGUMENT, "engine_create: reserved must be 0");
  auto* e = new (std::nothrow) EngineHandle{config->flags, 0};  // cold path; persistent allocator in-repo
  if (e == nullptr) return fail(ENGINE_OUT_OF_MEMORY, "engine_create: out of memory");
  *out_engine = e;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_destroy(EngineHandle* engine) noexcept {
  if (engine == nullptr) return ENGINE_OK;  // NULL is a no-op by contract
  if (engine->live_worlds != 0) return engine::capi::fail(ENGINE_INVALID_ARGUMENT, "engine_destroy: worlds still alive");
  delete engine;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_world_create(EngineHandle* engine, const char* name, size_t name_length,
                                                        WorldHandle** out_world) noexcept {
  using engine::capi::fail;
  if (out_world == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_world_create: out_world is NULL");
  *out_world = nullptr;
  if (engine == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_world_create: engine is NULL");
  if (name == nullptr && name_length != 0) return fail(ENGINE_INVALID_ARGUMENT, "engine_world_create: name is NULL");
  if (name_length >= sizeof(WorldHandle::name)) return fail(ENGINE_INVALID_ARGUMENT, "engine_world_create: name longer than 63 bytes");
  auto stepper = engine::sim::FixedTimestep::create();  // M0 defaults: 1/60 s step, 0.25 s clamp
  if (!stepper) return fail(stepper.error());
  auto* w = new (std::nothrow) WorldHandle(engine, *stepper);
  if (w == nullptr) return fail(ENGINE_OUT_OF_MEMORY, "engine_world_create: out of memory");
  if (name_length != 0) std::memcpy(w->name, name, name_length);
  w->name_length = name_length;
  ++engine->live_worlds;
  *out_world = w;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_world_destroy(WorldHandle* world) noexcept {
  if (world == nullptr) return ENGINE_OK;
  --world->owner->live_worlds;
  delete world;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_world_tick(WorldHandle* world, double dt_seconds) noexcept {
  using engine::capi::fail;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_world_tick: world is NULL");
  if (!std::isfinite(dt_seconds) || dt_seconds < 0.0) return fail(ENGINE_INVALID_ARGUMENT, "engine_world_tick: dt NaN, inf or negative");
  const std::uint32_t steps = world->stepper.advance(dt_seconds);  // clamps > 0.25 s
  const auto step = static_cast<engine::ecs::SimScalar>(world->stepper.step_seconds());
  for (std::uint32_t i = 0; i < steps; ++i) {
    // Stand-in for the registered system DAG (GameplayModuleApi::register_systems): integrate velocity.
    world->world.begin_step();
    world->world.for_each([&](engine::ecs::Entity, engine::ecs::Transform& t, engine::ecs::Velocity& v, engine::ecs::Renderable&) {
      t.position.x += static_cast<engine::ecs::SimScalar>(v.x) * step;
      t.position.y += static_cast<engine::ecs::SimScalar>(v.y) * step;
      t.position.z += static_cast<engine::ecs::SimScalar>(v.z) * step;
    });
  }
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_entity_spawn(WorldHandle* world, EngineEntityId* out_entity) noexcept {
  using engine::capi::fail;
  if (out_entity == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_entity_spawn: out_entity is NULL");
  *out_entity = 0;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_entity_spawn: world is NULL");
  auto e = world->world.create(engine::ecs::Transform{}, engine::ecs::Velocity{}, engine::ecs::Renderable{});
  if (!e) return fail(e.error());
  *out_entity = engine::capi::to_id(*e);
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_entity_destroy(WorldHandle* world, EngineEntityId entity) noexcept {
  using engine::capi::fail;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_entity_destroy: world is NULL");
  if (auto r = world->world.destroy(engine::capi::to_entity(entity)); !r) {
    // Any id that does not name a live entity (out-of-range index, stale generation) is a bad handle.
    const auto code = r.error().code;
    return code == engine::core::ErrorCode::InvalidArgument || code == engine::core::ErrorCode::OutOfRange
               ? fail(ENGINE_INVALID_HANDLE, r.error().what)
               : fail(r.error());
  }
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_component_get_abi(uint32_t type_id, EngineComponentAbi* out_abi) noexcept {
  using engine::capi::fail;
  if (out_abi == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get_abi: out_abi is NULL");
  if (out_abi->struct_size < sizeof(EngineComponentAbi)) return fail(ENGINE_ABI_MISMATCH, "engine_component_get_abi: struct_size");
  if (type_id != ENGINE_COMPONENT_TRANSFORM) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get_abi: unknown type id");
  EngineComponentAbi abi{};
  abi.struct_size = static_cast<uint32_t>(sizeof(EngineComponentAbi));
  abi.component_type_id = ENGINE_COMPONENT_TRANSFORM;
  abi.abi_version = ENGINE_TRANSFORM_ABI_VERSION;
  abi.alignment = static_cast<uint32_t>(alignof(EngineTransform));
  abi.size = sizeof(EngineTransform);
  abi.layout_hash = ENGINE_TRANSFORM_LAYOUT_HASH;
  std::memcpy(out_abi, &abi, sizeof(abi));  // writes only this version's bytes of a possibly larger struct
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_component_set(WorldHandle* world, EngineEntityId entity, uint32_t type_id,
                                                         const void* data, size_t byte_count) noexcept {
  using engine::capi::fail;
  if (const EngineStatus s = engine::capi::check_component_call(world, data, type_id, byte_count, "engine_component_set");
      s != ENGINE_OK) {
    return s;
  }
  EngineTransform in{};
  std::memcpy(&in, data, sizeof(in));
  const bool finite = std::isfinite(in.position[0]) && std::isfinite(in.position[1]) && std::isfinite(in.position[2]);
  if (!finite || !std::isfinite(in.scale) || in.scale <= 0.0f || in.reserved != 0) {
    return fail(ENGINE_INVALID_ARGUMENT, "engine_component_set: non-finite position, scale <= 0 or reserved != 0");
  }
  auto t = world->world.transform(engine::capi::to_entity(entity));
  if (!t) return fail(ENGINE_INVALID_HANDLE, "engine_component_set: stale or invalid entity");
  (*t)->position = engine::ecs::SimVec3{static_cast<engine::ecs::SimScalar>(in.position[0]),
                                        static_cast<engine::ecs::SimScalar>(in.position[1]),
                                        static_cast<engine::ecs::SimScalar>(in.position[2])};
  (*t)->scale = in.scale;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_component_get(WorldHandle* world, EngineEntityId entity, uint32_t type_id,
                                                         void* out_data, size_t byte_count) noexcept {
  using engine::capi::fail;
  if (const EngineStatus s = engine::capi::check_component_call(world, out_data, type_id, byte_count, "engine_component_get");
      s != ENGINE_OK) {
    return s;
  }
  auto t = static_cast<const engine::ecs::World&>(world->world).transform(engine::capi::to_entity(entity));
  if (!t) return fail(ENGINE_INVALID_HANDLE, "engine_component_get: stale or invalid entity");
  EngineTransform out{};
  out.position[0] = static_cast<double>((*t)->position.x);
  out.position[1] = static_cast<double>((*t)->position.y);
  out.position[2] = static_cast<double>((*t)->position.z);
  out.scale = (*t)->scale;
  std::memcpy(out_data, &out, sizeof(out));
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_last_error(char* buffer, size_t capacity, size_t* out_length) noexcept {
  if (out_length == nullptr) return ENGINE_INVALID_ARGUMENT;
  const std::size_t n = engine::capi::t_last_error_length;
  *out_length = n;
  if (buffer == nullptr && capacity != 0) return ENGINE_INVALID_ARGUMENT;
  if (capacity == 0) return n == 0 ? EngineStatus{ENGINE_OK} : EngineStatus{ENGINE_BUFFER_TOO_SMALL};
  std::size_t copy = n < capacity ? n : capacity - 1;  // one byte is always kept for the NUL
  // Truncate on a code-point boundary: never hand out half a UTF-8 sequence.
  while (copy < n && copy > 0 && (static_cast<unsigned char>(engine::capi::t_last_error[copy]) & 0xC0u) == 0x80u) --copy;
  if (copy != 0) std::memcpy(buffer, engine::capi::t_last_error, copy);
  buffer[copy] = '\0';
  return copy == n ? EngineStatus{ENGINE_OK} : EngineStatus{ENGINE_BUFFER_TOO_SMALL};
}

}  // extern "C"
#endif /* ENGINE_CAPI_IMPLEMENTATION */
