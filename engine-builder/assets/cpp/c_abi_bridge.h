/* =============================================================================
 * c_abi_bridge.h — the engine's C ABI for editors, tools and managed hosts
 * (blueprint: gameplay-scripting-and-editor; managed side: assets/csharp/EditorBridge.cs)
 *
 * COPY TO: engine/editor/include/engine/editor/c_api.h (public, C-compatible header) and move
 *   the "platform block" below to engine/platform/include/engine/platform/api_export.h: it is
 *   the only compiler/OS conditional in this file, and those live only in engine/platform/.
 *   Put the ENGINE_CAPI_IMPLEMENTATION part in engine/editor/src/c_api.cpp (one TU only) and
 *   build it into the shared library `engine_core` with -DENGINE_CAPI_BUILD.
 * TESTS GO TO: tests/integration/editor/c_api_test.cpp (labels: unit, degenerate) — every
 *   function with NULL handles, NULL out-pointers, zero sizes, wrong struct_size, stale ids.
 *
 * Bridge invariants (never break one; each is a production crash class):
 *   - Only C types cross: fixed-width integers, float, size_t, opaque struct pointers, POD
 *     structs. No std::string, references, templates, C++ enums, RAII types, virtuals.
 *   - Nothing throws across the boundary: every export is extern "C" and noexcept; the
 *     implementation uses only non-throwing operations (new (std::nothrow)). A shim that must
 *     wrap throwing third-party code is a separate exceptions-enabled target (ADR).
 *   - Status codes are uint32_t constants, never a C enum type (its size is compiler-dependent).
 *   - Handles are opaque pointers; NULL is accepted by every destroy function (no-op).
 *   - Extensible structs start with uint32_t struct_size; the callee reads/writes only
 *     min(struct_size, sizeof(its version)), so old callers keep working (append-only fields).
 *   - Strings are UTF-8 with explicit lengths; the caller owns every buffer it passes in.
 *   - Calling convention (ENGINE_CALL) and symbol visibility (ENGINE_API) are pinned.
 *   - Component payloads are validated by ABI record (type id, abi version, size, alignment,
 *     layout hash) before any memcpy.
 *   - Not thread-safe per world: one caller thread (the editor's model thread) per EngineWorld.
 * ============================================================================= */
#ifndef ENGINE_C_ABI_BRIDGE_H
#define ENGINE_C_ABI_BRIDGE_H

#include <stddef.h>
#include <stdint.h>

/* ---- BEGIN platform block (move to engine/platform/include/engine/platform/api_export.h) ---- */
#ifndef ENGINE_API
#if defined(ENGINE_CAPI_STATIC)
#define ENGINE_API
#elif defined(_WIN32)
#if defined(ENGINE_CAPI_BUILD)
#define ENGINE_API __declspec(dllexport)
#else
#define ENGINE_API __declspec(dllimport)
#endif
#elif defined(__GNUC__) || defined(__clang__)
#define ENGINE_API __attribute__((visibility("default")))
#else
#define ENGINE_API
#endif
#endif
#ifndef ENGINE_CALL
#if defined(_WIN32)
#define ENGINE_CALL __cdecl
#else
#define ENGINE_CALL
#endif
#endif
/* ---- END platform block ---- */

#ifdef __cplusplus
#define ENGINE_NOEXCEPT noexcept
extern "C" {
#else
#define ENGINE_NOEXCEPT
#endif

/* Bump on any breaking change; additive changes append struct fields and keep the version. */
#define ENGINE_API_VERSION 1u

typedef uint32_t EngineStatus;
#define ENGINE_OK 0u
#define ENGINE_OUT_OF_MEMORY 1u
#define ENGINE_INVALID_HANDLE 2u
#define ENGINE_INVALID_ARGUMENT 3u
#define ENGINE_INVALID_STATE 4u
#define ENGINE_ALREADY_INITIALIZED 5u
#define ENGINE_NOT_INITIALIZED 6u
#define ENGINE_IO_ERROR 7u
#define ENGINE_UNSUPPORTED 8u
#define ENGINE_VERSION_MISMATCH 9u
#define ENGINE_BUFFER_TOO_SMALL 10u
#define ENGINE_CAPACITY_EXCEEDED 11u
#define ENGINE_INTERNAL_ERROR 0xFFFFFFFFu

typedef struct EngineHandle EngineHandle; /* opaque */
typedef struct EngineWorld EngineWorld;   /* opaque; destroy before its EngineHandle */
typedef uint64_t EngineEntityId;          /* (generation << 32) | (index + 1); 0 = invalid */

typedef struct EngineConfig {
  uint32_t struct_size; /* sizeof(EngineConfig) as compiled by the caller */
  uint32_t api_version; /* ENGINE_API_VERSION as compiled by the caller */
  uint32_t max_worlds;  /* >= 1 */
  uint32_t max_entities_per_world; /* >= 1 */
} EngineConfig;

typedef struct EngineComponentAbi {
  uint32_t struct_size; /* in: caller's sizeof; out: bytes written */
  uint32_t component_type_id;
  uint32_t abi_version;
  uint32_t reserved0; /* explicit padding: always 0 */
  size_t size;
  size_t alignment;
  uint64_t layout_hash; /* FNV-1a 64 of the canonical field list (see EngineTransform) */
} EngineComponentAbi;

/* Example component exposed to tools. Layout string hashed into ENGINE_TRANSFORM_LAYOUT_HASH:
 * "EngineTransform;position:f32x3@0;rotation:f32x4@12;scale:f32x3@28;size=40;align=4" */
#define ENGINE_COMPONENT_TRANSFORM 1u
#define ENGINE_TRANSFORM_ABI_VERSION 1u
#define ENGINE_TRANSFORM_LAYOUT_HASH 0xcced8b569bc2d5f5ull
typedef struct EngineTransform {
  float position[3];
  float rotation[4]; /* quaternion x, y, z, w */
  float scale[3];
} EngineTransform;

ENGINE_API uint32_t ENGINE_CALL engine_get_api_version(void) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_create(const EngineConfig* config, EngineHandle** out_engine) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_destroy(EngineHandle* engine) ENGINE_NOEXCEPT; /* NULL accepted */
ENGINE_API EngineStatus ENGINE_CALL engine_world_create(EngineHandle* engine, EngineWorld** out_world) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_world_destroy(EngineWorld* world) ENGINE_NOEXCEPT; /* NULL accepted */
ENGINE_API EngineStatus ENGINE_CALL engine_entity_spawn(EngineWorld* world, EngineEntityId* out_entity) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_entity_destroy(EngineWorld* world, EngineEntityId entity) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_get_abi(uint32_t type_id, EngineComponentAbi* out_abi) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_set(EngineWorld* world, EngineEntityId entity, uint32_t type_id,
                                                         const void* data, size_t byte_count) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_get(EngineWorld* world, EngineEntityId entity, uint32_t type_id,
                                                         void* out_data, size_t byte_count) ENGINE_NOEXCEPT;
/* Last error message of the calling thread, UTF-8, not NUL-terminated unless room allows.
 * out_length receives the full length; ENGINE_BUFFER_TOO_SMALL when capacity < length. */
ENGINE_API EngineStatus ENGINE_CALL engine_last_error(char* buffer, size_t capacity, size_t* out_length) ENGINE_NOEXCEPT;

#ifdef __cplusplus
} /* extern "C" */
#endif

/* ===== Reference implementation (exactly one TU: #define ENGINE_CAPI_IMPLEMENTATION) ===== */
#if defined(ENGINE_CAPI_IMPLEMENTATION) && defined(__cplusplus)
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <new>
#include <string_view>
#include <type_traits>

static_assert(sizeof(EngineTransform) == 40 && alignof(EngineTransform) == 4, "EngineTransform ABI drift");
static_assert(offsetof(EngineTransform, rotation) == 12 && offsetof(EngineTransform, scale) == 28);
static_assert(std::is_trivially_copyable_v<EngineTransform> && std::is_standard_layout_v<EngineTransform>);
static_assert(std::is_trivially_copyable_v<EngineConfig> && std::is_trivially_copyable_v<EngineComponentAbi>);
static_assert(sizeof(uint32_t) == 4 && sizeof(EngineEntityId) == 8);

namespace engine::capi {

constexpr std::uint64_t fnv1a64(std::string_view s) noexcept {
  std::uint64_t h = 14695981039346656037ull;
  for (const char c : s) {
    h ^= static_cast<std::uint64_t>(static_cast<unsigned char>(c));
    h *= 1099511628211ull;
  }
  return h;
}
static_assert(fnv1a64("EngineTransform;position:f32x3@0;rotation:f32x4@12;scale:f32x3@28;size=40;align=4") ==
                  ENGINE_TRANSFORM_LAYOUT_HASH,
              "layout string changed: bump ENGINE_TRANSFORM_ABI_VERSION and the hash, update managed mirrors");

thread_local char t_last_error[256] = {};
thread_local std::size_t t_last_error_length = 0;

inline EngineStatus fail(EngineStatus status, std::string_view message) noexcept {
  const std::size_t n = message.size() < sizeof(t_last_error) ? message.size() : sizeof(t_last_error) - 1;
  std::memcpy(t_last_error, message.data(), n);
  t_last_error[n] = '\0';
  t_last_error_length = n;
  return status;
}

struct Entity {
  std::uint32_t generation = 1;
  bool alive = false;
  bool has_transform = false;
  EngineTransform transform{};
};

}  // namespace engine::capi

struct EngineHandle {
  std::uint32_t max_worlds = 0;
  std::uint32_t max_entities = 0;
  std::uint32_t live_worlds = 0;
};

struct EngineWorld {
  EngineHandle* engine = nullptr;
  engine::capi::Entity* entities = nullptr;
  std::uint32_t capacity = 0;
};

namespace engine::capi {
inline Entity* resolve(EngineWorld* w, EngineEntityId id) noexcept {
  const auto index_plus_one = static_cast<std::uint32_t>(id & 0xFFFFFFFFu);
  const auto generation = static_cast<std::uint32_t>(id >> 32);
  if (w == nullptr || index_plus_one == 0 || index_plus_one > w->capacity) {
    return nullptr;
  }
  Entity& e = w->entities[index_plus_one - 1];
  return e.alive && e.generation == generation ? &e : nullptr;
}
}  // namespace engine::capi

extern "C" {

ENGINE_API uint32_t ENGINE_CALL engine_get_api_version(void) noexcept { return ENGINE_API_VERSION; }

ENGINE_API EngineStatus ENGINE_CALL engine_create(const EngineConfig* config, EngineHandle** out_engine) noexcept {
  using engine::capi::fail;
  if (out_engine == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_create: out_engine is NULL");
  *out_engine = nullptr;
  if (config == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_create: config is NULL");
  if (config->struct_size < sizeof(EngineConfig)) return fail(ENGINE_VERSION_MISMATCH, "engine_create: EngineConfig too small");
  if (config->api_version != ENGINE_API_VERSION) return fail(ENGINE_VERSION_MISMATCH, "engine_create: api_version mismatch");
  if (config->max_worlds == 0 || config->max_entities_per_world == 0) {
    return fail(ENGINE_INVALID_ARGUMENT, "engine_create: zero capacity");
  }
  auto* e = new (std::nothrow) EngineHandle{config->max_worlds, config->max_entities_per_world, 0};
  if (e == nullptr) return fail(ENGINE_OUT_OF_MEMORY, "engine_create: out of memory");
  *out_engine = e;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_destroy(EngineHandle* engine) noexcept {
  if (engine == nullptr) return ENGINE_OK;
  if (engine->live_worlds != 0) return engine::capi::fail(ENGINE_INVALID_STATE, "engine_destroy: worlds still alive");
  delete engine;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_world_create(EngineHandle* engine, EngineWorld** out_world) noexcept {
  using engine::capi::fail;
  if (out_world == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_world_create: out_world is NULL");
  *out_world = nullptr;
  if (engine == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_world_create: engine is NULL");
  if (engine->live_worlds >= engine->max_worlds) return fail(ENGINE_CAPACITY_EXCEEDED, "engine_world_create: max_worlds");
  auto* entities = new (std::nothrow) engine::capi::Entity[engine->max_entities];
  auto* w = entities != nullptr ? new (std::nothrow) EngineWorld{engine, entities, engine->max_entities} : nullptr;
  if (w == nullptr) {
    delete[] entities;
    return fail(ENGINE_OUT_OF_MEMORY, "engine_world_create: out of memory");
  }
  ++engine->live_worlds;
  *out_world = w;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_world_destroy(EngineWorld* world) noexcept {
  if (world == nullptr) return ENGINE_OK;
  --world->engine->live_worlds;
  delete[] world->entities;
  delete world;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_entity_spawn(EngineWorld* world, EngineEntityId* out_entity) noexcept {
  using engine::capi::fail;
  if (out_entity == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_entity_spawn: out_entity is NULL");
  *out_entity = 0;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_entity_spawn: world is NULL");
  for (std::uint32_t i = 0; i < world->capacity; ++i) {
    engine::capi::Entity& e = world->entities[i];
    if (!e.alive && e.generation != 0) {  // generation 0 = retired after wrap
      e.alive = true;
      e.has_transform = false;
      *out_entity = (static_cast<EngineEntityId>(e.generation) << 32) | (i + 1u);
      return ENGINE_OK;
    }
  }
  return fail(ENGINE_CAPACITY_EXCEEDED, "engine_entity_spawn: world full");
}

ENGINE_API EngineStatus ENGINE_CALL engine_entity_destroy(EngineWorld* world, EngineEntityId entity) noexcept {
  using engine::capi::fail;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_entity_destroy: world is NULL");
  engine::capi::Entity* e = engine::capi::resolve(world, entity);
  if (e == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_entity_destroy: stale or invalid entity");
  e->alive = false;
  e->generation = e->generation == 0xFFFFFFFFu ? 0u : e->generation + 1u;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_component_get_abi(uint32_t type_id, EngineComponentAbi* out_abi) noexcept {
  using engine::capi::fail;
  if (out_abi == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get_abi: out_abi is NULL");
  if (out_abi->struct_size < offsetof(EngineComponentAbi, layout_hash) + sizeof(uint64_t)) {
    return fail(ENGINE_VERSION_MISMATCH, "engine_component_get_abi: EngineComponentAbi too small");
  }
  if (type_id != ENGINE_COMPONENT_TRANSFORM) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get_abi: unknown type id");
  EngineComponentAbi abi{};
  abi.struct_size = static_cast<uint32_t>(sizeof(EngineComponentAbi));
  abi.component_type_id = ENGINE_COMPONENT_TRANSFORM;
  abi.abi_version = ENGINE_TRANSFORM_ABI_VERSION;
  abi.size = sizeof(EngineTransform);
  abi.alignment = alignof(EngineTransform);
  abi.layout_hash = ENGINE_TRANSFORM_LAYOUT_HASH;
  std::memcpy(out_abi, &abi, sizeof(abi));  // caller's struct is at least this version (checked above)
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_component_set(EngineWorld* world, EngineEntityId entity, uint32_t type_id,
                                                         const void* data, size_t byte_count) noexcept {
  using engine::capi::fail;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_component_set: world is NULL");
  if (data == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_set: data is NULL");
  if (type_id != ENGINE_COMPONENT_TRANSFORM) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_set: unknown type id");
  if (byte_count != sizeof(EngineTransform)) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_set: size mismatch");
  engine::capi::Entity* e = engine::capi::resolve(world, entity);
  if (e == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_component_set: stale or invalid entity");
  std::memcpy(&e->transform, data, sizeof(EngineTransform));
  e->has_transform = true;
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_component_get(EngineWorld* world, EngineEntityId entity, uint32_t type_id,
                                                         void* out_data, size_t byte_count) noexcept {
  using engine::capi::fail;
  if (world == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_component_get: world is NULL");
  if (out_data == nullptr) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get: out_data is NULL");
  if (type_id != ENGINE_COMPONENT_TRANSFORM) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get: unknown type id");
  if (byte_count != sizeof(EngineTransform)) return fail(ENGINE_INVALID_ARGUMENT, "engine_component_get: size mismatch");
  engine::capi::Entity* e = engine::capi::resolve(world, entity);
  if (e == nullptr) return fail(ENGINE_INVALID_HANDLE, "engine_component_get: stale or invalid entity");
  if (!e->has_transform) return fail(ENGINE_INVALID_STATE, "engine_component_get: entity has no such component");
  std::memcpy(out_data, &e->transform, sizeof(EngineTransform));
  return ENGINE_OK;
}

ENGINE_API EngineStatus ENGINE_CALL engine_last_error(char* buffer, size_t capacity, size_t* out_length) noexcept {
  if (out_length == nullptr) return ENGINE_INVALID_ARGUMENT;
  *out_length = engine::capi::t_last_error_length;
  if (buffer == nullptr || capacity < engine::capi::t_last_error_length) return ENGINE_BUFFER_TOO_SMALL;
  std::memcpy(buffer, engine::capi::t_last_error, engine::capi::t_last_error_length);
  if (capacity > engine::capi::t_last_error_length) buffer[engine::capi::t_last_error_length] = '\0';
  return ENGINE_OK;
}

}  // extern "C"
#endif /* ENGINE_CAPI_IMPLEMENTATION */

#endif /* ENGINE_C_ABI_BRIDGE_H */
