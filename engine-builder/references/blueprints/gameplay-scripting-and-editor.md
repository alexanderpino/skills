# Gameplay, Scripting and Editor — Blueprint

> **Load when** a milestone lists `gameplay-scripting-and-editor` (gameplay module, scripting, save-game, C ABI, editor).
> · **Module paths** `engine/scripting/`, `engine/editor/`, `game/src/`
> · **Tiers** tier1_indie (data + hot-reload), tier2_aa (in-engine Dear ImGui editor), tier3_aaa (managed editor)
> · **Prerequisite blueprints** `references/blueprints/world-ecs-and-lwc.md`, `references/blueprints/core-memory-and-cpp23.md`

The editor is a consumer of the engine, never a peer: an editor-only path inside the runtime is a future bug. Gameplay state lives in ECS components
(data); gameplay code is reloadable behaviour. `engine/scripting/` compiles into `engine_world` (rank 3); `engine/editor/` into a new SHARED target
`engine_capi` (rank 4, added to `cmake/EngineLayering.cmake`); ship `engine_app` never links it (`ENGINE_EDITOR=OFF`).

## Decision summary

| Profile | Gameplay code | Editor (fallback-ladder entry rung) | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- |
| tier1_indie | C++ gameplay module (`game/src/`), hot-reload in dev | rung 2: data files + hot-reload + Dear ImGui dev panels | Lua 5.5 when non-programmers author ≥ 30% of behaviours or C++ edit→reload p50 > 10 s | none below rung 2: `blocked` |
| tier2_aa | C++ module + Lua for designer logic | rung 1: in-engine Dear ImGui 1.92 editor + ImGuizmo | C# when the team already ships .NET tools and wants one language for editor + gameplay | rung 2 |
| tier3_aaa | C++ module; C# (hosted CoreCLR in editor, NativeAOT on AOT-only targets) by ADR | rung 0: out-of-process managed editor over the C ABI | in-engine editor when < 3 tools engineers | rung 1 |

Thresholds are ADR policy defaults; tiers enter the one ladder at the rung shown. `lockstep_cross_platform`: C++ only for sim.

## 1. Gameplay language decision

| Option | Strengths | Costs / hard limits | Boundary |
| --- | --- | --- | --- |
| C++ gameplay module | One toolchain, full ECS access, same FP model as sim | Rebuild latency; reload discipline (§2) | `GameplayModuleApi` C ABI |
| Lua (PUC 5.4/5.5; current release: probe at build time) | Tiny, embeddable, interpreter runs on every platform | GC pauses, integer/float subtypes (integer overflow wraps, `//` vs `/`: pin both in lockstep), longjmp errors, randomized string-hash seed | Handle-based bindings, commands applied at barriers |
| C# hosted (CoreCLR via `hostfxr`) | Rich tooling; editor + gameplay one language | JIT forbidden on iOS/consoles → NativeAOT there; GC | Same `GameplayModuleApi`, exported via `[UnmanagedCallersOnly]` |

- Scripts hold `Entity` handles (validated every call) and `StrongID<Tag>` ids, never raw pointers; structural mutations enqueue ECB commands. Lua
  sandbox: only base, table, string, math, utf8, coroutine; delete `dofile`, `loadfile`, `load` (bytecode injection); the host loads chunks with
  `luaL_loadbufferx(L, buf, size, name, "t")`.
- Sim-script determinism: replace `math.random`/`math.randomseed` with the world's engine PCG32 stream; fix the string-hash seed (5.4: `luai_makeseed`
  build macro; 5.5: verify the seeding hook at build time) and never depend on `pairs` order (bind `sorted_pairs`); compile Lua with the engine FP
  flags; no `os.time`, use the sim clock.
- Per-call instruction budget: re-arm `lua_sethook(L, hook, LUA_MASKCOUNT, budget)` before each `lua_pcall` (setting the hook resets the count); the
  hook raises a Lua error, that call fails, the engine continues.
- `lua_error`/`luaL_check*` longjmp across C++ frames: bindings keep only trivially destructible locals before any raising call, or Lua is compiled as
  C++ with exceptions in that one target (ADR). LuaJIT is interpreter-only where JIT is forbidden.
- C#: `get_hostfxr_path` → `hostfxr_initialize_for_runtime_config` → `hostfxr_get_runtime_delegate` (`hdt_load_assembly_and_get_function_pointer`) →
  `[UnmanagedCallersOnly]` entry points; native holds managed objects only via `GCHandle`; NativeAOT builds export the same C entry points as the C++
  module.

## 2. Hot-reloadable gameplay module boundary and live editing

`engine/platform/include/engine/platform/export.h` (the only header allowed to spell `_WIN32`/`__declspec`) defines `ENGINE_EXPORT` (always export),
`ENGINE_API` (export when `ENGINE_CAPI_BUILD`, else import), `ENGINE_CALL` (`__cdecl` on Windows, empty elsewhere) and `ENGINE_NOEXCEPT` (`noexcept`
under C++, empty in C).
```c
/* engine/scripting/include/engine/scripting/engine_abi.h — the one C ABI header (host↔module, editor↔engine).
   Valid C11 and C++23; ctest compiles it with both compilers. */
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
enum { GAMEPLAY_MODULE_API_VERSION = 1 };
typedef struct GameplayModuleApi {
    uint32_t struct_size;        /* sizeof as compiled by the module; fields are append-only */
    uint32_t api_version;        /* GAMEPLAY_MODULE_API_VERSION */
    uint64_t state_schema_hash;  /* combined ComponentTraits layout hash of the module's components (§4) */
    EngineStatus (ENGINE_CALL *register_systems)(void* registrar);
    EngineStatus (ENGINE_CALL *unregister_systems)(void* registrar);
    EngineStatus (ENGINE_CALL *save_transient)(uint8_t* out, size_t capacity, size_t* out_written);
    EngineStatus (ENGINE_CALL *load_transient)(const uint8_t* data, size_t size);
} GameplayModuleApi;
/* The single exported symbol; NULL when host_api_version is unsupported. */
ENGINE_EXPORT const GameplayModuleApi* ENGINE_CALL gameplay_get_api(uint32_t host_api_version) ENGINE_NOEXCEPT;
/* Editor bridge, implemented in engine/editor (target engine_capi). */
enum { ENGINE_API_VERSION = 1 };
typedef struct EngineHandle EngineHandle; typedef struct WorldHandle WorldHandle;   /* opaque; never dereferenced by callers */
typedef uint64_t EngineEntityId;              /* runtime id, 0 = null; persist GUIDs, never this */
typedef struct EngineConfig { uint32_t struct_size, api_version, flags, reserved; } EngineConfig;
typedef struct EngineComponentAbi { uint32_t struct_size, component_type_id, abi_version, alignment; uint64_t size, layout_hash; } EngineComponentAbi;
ENGINE_API EngineStatus ENGINE_CALL engine_create(const EngineConfig* config, EngineHandle** out_engine) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_destroy(EngineHandle* engine) ENGINE_NOEXCEPT;            /* NULL accepted */
/* name: UTF-8 bytes; name_length excludes any trailing NUL. */
ENGINE_API EngineStatus ENGINE_CALL engine_world_create(EngineHandle* engine, const char* name, size_t name_length, WorldHandle** out_world) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_world_destroy(WorldHandle* world) ENGINE_NOEXCEPT;        /* NULL accepted */
/* dt_seconds ≥ 0 (0 = paused step), > 0.25 clamped like FixedTimestep; NaN, ±inf or negative ⇒ InvalidArgument, world untouched. */
ENGINE_API EngineStatus ENGINE_CALL engine_world_tick(WorldHandle* world, double dt_seconds) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_entity_spawn(WorldHandle* world, EngineEntityId* out_entity) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_get_abi(uint32_t type_id, EngineComponentAbi* out_abi) ENGINE_NOEXCEPT;
ENGINE_API EngineStatus ENGINE_CALL engine_component_set(WorldHandle* world, EngineEntityId entity, uint32_t type_id, const void* data, size_t byte_count) ENGINE_NOEXCEPT;
/* Thread's last error as UTF-8; *out_length is the full length even when truncated. */
ENGINE_API EngineStatus ENGINE_CALL engine_last_error(char* buffer, size_t capacity, size_t* out_length) ENGINE_NOEXCEPT;
#ifdef __cplusplus
}
#endif
```

Reload protocol (dev, `ENGINE_HOT_RELOAD=ON`; ship links the module statically and calls `gameplay_get_api` directly):
1. On a new module binary, copy it to `build/hot/game_module_<n>.<ext>` (Windows locks loaded files; a unique name defeats loader caching); load via
   `pal::SharedLibrary` (new `engine/platform` API).
2. Reject a NULL `gameplay_get_api`, `struct_size < sizeof(GameplayModuleApi)` or another `api_version`; a changed `state_schema_hash` (component
   layouts changed) is refused: restart through a save-game migration (§6).
3. At the structural barrier after ECB playback: old `save_transient` → old `unregister_systems` → new `register_systems` → new `load_transient`. On
   any failure: unregister new, re-register old, restore the transient state, keep the old library, report. Never a half-swapped schedule.
4. Unload the old library only after the barrier **and** after the job system drained every job that could hold one of its function pointers (systems,
   observers, script bindings, callbacks). Module-static mutable state is forbidden: anything not in ECS or `save_transient` is lost on reload by
   design.

Live editing at ECS barriers: tick order = drain editor commands (barrier 1, applied directly: no system runs) → system DAG (no editor mutation while
any system iterates) → ECB playback → drain editor commands (barrier 2) → pending module reload (step 3 above). Asset hot-reload (immutable
publication, fence-gated retirement, stable GUIDs) follows `references/blueprints/assets-providers-and-cooker.md`.

## 3. C ABI editor bridge

```cpp
// engine/editor/src/engine_capi.cpp — the pattern every export follows.
#include "engine/scripting/engine_abi.h"
#include <cstdint>
#include <new>
struct EngineHandle { std::uint32_t flags; };  // real type owns the engine instance
static EngineStatus create_engine_internal(const EngineConfig& cfg, EngineHandle*& out) noexcept {
    out = new (std::nothrow) EngineHandle{cfg.flags};  // cold path; persistent allocator in-repo
    return out != nullptr ? EngineStatus{ENGINE_OK} : EngineStatus{ENGINE_OUT_OF_MEMORY};
}
extern "C" ENGINE_API EngineStatus ENGINE_CALL engine_create(const EngineConfig* config, EngineHandle** out_engine) noexcept {
    if (out_engine == nullptr) return ENGINE_INVALID_ARGUMENT;
    *out_engine = nullptr;                              // every out handle nulled before any work
    if (config == nullptr) return ENGINE_INVALID_ARGUMENT;
    if (config->struct_size < sizeof(EngineConfig) || config->api_version != ENGINE_API_VERSION)
        return ENGINE_ABI_MISMATCH;                     // larger struct_size = newer caller: accepted
    static_assert(noexcept(create_engine_internal(*config, *out_engine)));   // no throw can reach the boundary
    return create_engine_internal(*config, *out_engine);
}
extern "C" ENGINE_API EngineStatus ENGINE_CALL engine_destroy(EngineHandle* engine) noexcept {
    delete engine;                                      // NULL is a no-op by contract
    return ENGINE_OK;
}
```

A shim that must wrap throwing third-party code is a separate exceptions-enabled target (ADR) whose exports wrap the internal call in a catch-all
handler that nulls every out handle and returns `ENGINE_INTERNAL_ERROR`; never paste try/catch into an exceptions-disabled target. Bridge invariants:
no `std::string`, references, templates, exceptions, compiler-dependent enums, RAII types or virtuals cross; ownership documented per function;
extensible structs carry `struct_size` + version; calling convention and visibility pinned; strings are UTF-8 + explicit length. Templates:
`assets/cpp/c_abi_bridge.h`, `assets/csharp/EditorBridge.cs`. Managed side: `LibraryImport` + `CallConvCdecl`; every owning handle is a `SafeHandle`
whose `ReleaseHandle` never throws (finalizer thread); component ABI (type id, abi version, size, alignment, layout hash) is validated before any
memcpy; status codes become exceptions only managed-side. MVVM: only the Model layer calls the bridge. UI stacks never cross (no Dear ImGui in a
managed/Qt window or vice versa); data crosses the C ABI.

## 4. `ComponentTraits` reflection for the inspector

```cpp
#include <cstddef>
#include <cstdint>
#include <string_view>
#include <tuple>
#include <type_traits>
namespace engine::reflect {
struct Vec3 { float x, y, z; };  struct Quat { float x, y, z, w; };
struct Range { float min = 0.0f, max = 0.0f; bool enabled = false; };
enum class FieldKind : std::uint8_t { Unsupported, F32, U32, U8, Vec3, Quat };   // no bool: U8 flags
template<class M> inline constexpr FieldKind kind_of =
    std::is_same_v<M, float> ? FieldKind::F32 : std::is_same_v<M, std::uint32_t> ? FieldKind::U32
  : std::is_same_v<M, std::uint8_t> ? FieldKind::U8 : std::is_same_v<M, Vec3> ? FieldKind::Vec3
  : std::is_same_v<M, Quat> ? FieldKind::Quat : FieldKind::Unsupported;
template<class Owner, class M> struct Field {
    std::string_view name;  M Owner::*member;
    std::uint32_t stable_id;          // never reused; prefab overrides and saves key on it, never on name
    std::size_t offset;               // generator emits offsetof(Owner, member): a member reorder changes the hash
    Range range{};
    std::string_view tooltip{}, category{}, edit_condition{};
    bool hide_in_inspector = false;
    static constexpr FieldKind kind = kind_of<M>;
    static_assert(kind != FieldKind::Unsupported, "unreflectable field type");
    static constexpr std::size_t size = sizeof(M);
};
template<class T> struct ComponentTraits;   // primary undefined: unreflected types fail to compile in tools
template<std::size_t I = 0, class Tuple, class F> constexpr void for_each_field(const Tuple& t, F&& f) {
    if constexpr (I < std::tuple_size_v<Tuple>) { f(std::get<I>(t)); for_each_field<I + 1>(t, f); }
}
constexpr std::uint64_t fnv1a(std::uint64_t h, std::uint64_t v) {   // FNV-1a 64, one byte at a time
    for (int i = 0; i < 8; ++i) { h ^= (v >> (8 * i)) & 0xFFu; h *= 1099511628211ull; }
    return h;
}
// Hash of sizeof/alignof(T) and per field (stable_id, offset, kind, size, name): changes on any layout edit, reorders included.
template<class T> constexpr std::uint64_t layout_hash() {
    std::uint64_t h = fnv1a(fnv1a(14695981039346656037ull, sizeof(T)), alignof(T));
    for_each_field(ComponentTraits<T>::fields, [&h](const auto& f) {
        h = fnv1a(fnv1a(fnv1a(fnv1a(h, f.stable_id), f.offset), static_cast<std::uint64_t>(f.kind)), f.size);
        for (char c : f.name) h = fnv1a(h, static_cast<unsigned char>(c));
    });
    return h;
}
struct Transform { Vec3 position; Quat rotation; Vec3 scale; };
template<> struct ComponentTraits<Transform> {
    static constexpr std::string_view name = "Transform";
    static constexpr std::uint32_t type_id = 1, abi_version = 1;   // stable ids, never reused
    static constexpr auto fields = std::tuple{
        Field<Transform, Vec3>{.name = "position", .member = &Transform::position, .stable_id = 1,
                               .offset = offsetof(Transform, position), .range = {-10000.f, 10000.f, true}},
        Field<Transform, Quat>{.name = "rotation", .member = &Transform::rotation, .stable_id = 2,
                               .offset = offsetof(Transform, rotation)},
        Field<Transform, Vec3>{.name = "scale", .member = &Transform::scale, .stable_id = 3, .offset = offsetof(Transform, scale),
                               .range = {0.001f, 1000.f, true}, .tooltip = "Non-uniform allowed"}};
};
static_assert(std::is_trivially_copyable_v<Transform> && std::is_standard_layout_v<Transform> && layout_hash<Transform>() != 0);
}  // namespace engine::reflect
```

- Inspector: one `inspect(void* object, const TypeInfo&)` over a runtime table generated from the traits. Widgets: `float` → drag float (+`Range`);
  `Vec3` → three drag floats; colour → picker (LDR/HDR); `Handle<Texture2D>` → asset picker + thumbnail drop target; enum → combo; arrays →
  collapsible list with per-element recursion. Attributes: `Range`, `Tooltip`, `Category("Lighting")`, `EditCondition("cast_shadows")`,
  `HideInInspector`. Curves, gradients, clips register an `IPropertyDrawer`; all else uses the auto drawer. NaN/Inf input is rejected before a command
  exists; `Range` clamps.
- C++23 today: specializations are generated (§9) into `build/generated/*.generated.h` (hand-written allowed). C++26 static reflection (P2996)
  replaces the generator only when every toolchain in `.engine/host-capabilities.json` defines `__cpp_impl_reflection` (support is experimental where it
  exists; flags and versions: probe at build time), exposing the identical `name`/`type_id`/`fields` shape.

## 5. Transactional undo/redo

```cpp
#include <cstdint>
#include <expected>
#include <memory>
#include <string_view>
#include <vector>
namespace engine::editor {
enum class EditError : std::uint8_t { InvalidCommand, HistoryFull, EmptyHistory, HistoryPoisoned, TargetMissing };
class BinaryWriter;
struct ICommand {   // cold path: virtual dispatch and unique_ptr are fine here (SOLID side of the line)
    virtual ~ICommand() = default;
    virtual std::expected<void, EditError> execute() = 0;
    virtual std::expected<void, EditError> undo() = 0;
    virtual std::string_view name() const noexcept = 0;
    virtual void serialize(BinaryWriter& out) const = 0;               // entities by stable GUID, never pointers
    virtual std::uint64_t merge_key() const noexcept { return 0; }     // 0 = never merges
    virtual bool can_merge(const ICommand&) const noexcept { return false; }
    virtual void absorb(const ICommand&) noexcept {}                   // take later's new value, keep own undo value
};
struct CompoundCommand final : ICommand {
    std::vector<std::unique_ptr<ICommand>> children;
    std::expected<void, EditError> execute() override {
        std::size_t applied = 0;
        for (; applied < children.size(); ++applied) {
            if (auto r = children[applied]->execute(); !r) {
                while (applied != 0)
                    if (auto rollback = children[--applied]->undo(); !rollback)
                        return std::unexpected(EditError::HistoryPoisoned);
                return std::unexpected(r.error());
            }
        }
        return {};
    }
    std::expected<void, EditError> undo() override {
        std::size_t remaining = children.size();
        while (remaining != 0) {
            if (auto r = children[remaining - 1]->undo(); !r) {
                for (std::size_t i = remaining; i < children.size(); ++i)
                    if (auto restore = children[i]->execute(); !restore)
                        return std::unexpected(EditError::HistoryPoisoned);
                return std::unexpected(r.error());
            }
            --remaining;
        }
        return {};
    }
    std::string_view name() const noexcept override { return "Compound"; }
    void serialize(BinaryWriter& out) const override { for (const auto& c : children) c->serialize(out); }
};
using Stack = std::vector<std::unique_ptr<ICommand>>;
class UndoStack {   // fixed capacity reserved once; every capacity check happens before execute()/undo()
public:
    UndoStack(std::size_t cap, std::uint64_t merge_window_ms) : cap_(cap), window_(merge_window_ms) { undo_.reserve(cap); redo_.reserve(cap); }
    std::expected<void, EditError> push(std::unique_ptr<ICommand> cmd, std::uint64_t now_ms) {
        if (poisoned_) return std::unexpected(EditError::HistoryPoisoned);
        if (!cmd) return std::unexpected(EditError::InvalidCommand);
        const bool merge = merge_open_ && !undo_.empty() && cmd->merge_key() != 0 &&
                           cmd->merge_key() == undo_.back()->merge_key() && now_ms >= last_ms_ &&
                           now_ms - last_ms_ <= window_ && undo_.back()->can_merge(*cmd);
        if (!merge && undo_.size() == cap_) return std::unexpected(EditError::HistoryFull);
        if (auto r = cmd->execute(); !r) return fail(r.error());      // both stacks unchanged
        redo_.clear(); merge_open_ = true; last_ms_ = now_ms;
        if (merge) undo_.back()->absorb(*cmd); else undo_.push_back(std::move(cmd));
        return {};
    }
    std::expected<void, EditError> undo() { return move_top(undo_, redo_, true); }
    std::expected<void, EditError> redo() { return move_top(redo_, undo_, false); }
    bool poisoned() const noexcept { return poisoned_; }   // true => reload the last consistent snapshot
private:
    std::unexpected<EditError> fail(EditError e) { poisoned_ = poisoned_ || e == EditError::HistoryPoisoned; return std::unexpected(e); }
    std::expected<void, EditError> move_top(Stack& from, Stack& to, bool is_undo) {
        if (poisoned_) return std::unexpected(EditError::HistoryPoisoned);
        if (from.empty()) return std::unexpected(EditError::EmptyHistory);
        if (to.size() == cap_) return std::unexpected(EditError::HistoryFull);
        if (auto r = is_undo ? from.back()->undo() : from.back()->execute(); !r) return fail(r.error());
        to.push_back(std::move(from.back())); from.pop_back();
        merge_open_ = false;                               // undo/redo closes the merge window
        return {};
    }
    Stack undo_, redo_;  std::size_t cap_;  std::uint64_t window_, last_ms_ = 0;
    bool merge_open_ = false, poisoned_ = false;
};
}  // namespace engine::editor
```

- Transactions: begin on mouse-down or gizmo grab, collect children, commit one `CompoundCommand` on mouse-up; discard a no-op transaction. Merge
  window (policy default 500 ms, ADR-tunable) merges consecutive nudges whose `merge_key` = hash(target GUID, component type id, field stable id);
  `now_ms` from the M0 clock (`MockClock` in tests).
- Compensation failure poisons the history: stop accepting edits and reload the last consistent snapshot — never pretend the transaction was atomic.
  Serialized commands enable collaborative editing.

## 6. Prefabs and the versioned save-game format

Prefab = template sub-hierarchy; instance = template + **override delta** of tuples `(stable_node_guid, stable_component_type_id, stable_field_id,
value)`. Display names and hierarchy paths are metadata, not identity: rename/reparent never orphans an override. Nested prefabs propagate to every
instance; depth limit 8 (9 is an authoring error); cycles rejected. On disk as JSON under `assets/raw/prefabs/`:
```json
{ "$schema_version": 3, "prefab_ref": "guid:7a2c0e51-93d4-4f0e-9a51-1c2b3d4e5f60",
  "overrides": [ { "node": "guid:0b1e7c22-5a10-4c3e-8f7d-2e9a4b6c8d01", "component": 1, "field": 1, "value": [10, 0, 5] },
                 { "node": "guid:4f6a2d93-7b21-4e8c-a0d5-3c1f9e7b2a46", "component": 7, "field": 2, "value": 400 } ] }
```

The save-game payload holds entities keyed by `EntityGuid` (128-bit), components serialized field-wise by `(type_id, field stable_id)`: unknown fields
preserved, missing fields defaulted. Prefabs, save-games and component data share one migration-chain pattern:
```cpp
#include <bit>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <expected>
#include <span>
#include <vector>
namespace engine::save {
static_assert(std::endian::native == std::endian::little, "on-disk format is little-endian");
struct SaveHeader { char magic[4]; std::uint32_t format_version, header_bytes, flags;   // 32 B, magic "ESAV"
                   std::uint64_t payload_bytes, payload_hash; };                       // XXH3-64 (StateHasher)
static_assert(sizeof(SaveHeader) == 32 && offsetof(SaveHeader, payload_hash) == 24);
enum class SaveError : std::uint8_t { Truncated, BadMagic, UnsupportedVersion, FutureVersion, PayloadTooLarge,
                                      ChecksumMismatch, InvalidStep };
inline constexpr std::uint32_t kCurrentVersion = 3;  struct Document { std::uint32_t version; std::vector<std::byte> payload; };
using MigrationFn = std::expected<Document, SaveError> (*)(const Document&);   // v -> v+1; input untouched
// migrations[v] upgrades v -> v+1; index 0 unused. Entries are never deleted: old saves outlive the code.
[[nodiscard]] inline std::expected<Document, SaveError> migrate(Document doc, std::span<const MigrationFn> steps) {
    if (doc.version == 0) return std::unexpected(SaveError::UnsupportedVersion);
    if (doc.version > kCurrentVersion) return std::unexpected(SaveError::FutureVersion);
    while (doc.version < kCurrentVersion) {
        if (doc.version >= steps.size() || steps[doc.version] == nullptr)
            return std::unexpected(SaveError::UnsupportedVersion);
        auto next = steps[doc.version](doc);
        if (!next) return std::unexpected(next.error());
        if (next->version != doc.version + 1) return std::unexpected(SaveError::InvalidStep);
        doc = std::move(*next);
    }
    return doc;
}
}  // namespace engine::save
```

- `parse_header` order (each failure a distinct `SaveError`): size ≥ 32 → magic → `header_bytes` in [32, file size] → `payload_bytes ≤ max_payload`
  (before allocating) → payload fits the file → XXH3-64 matches `payload_hash`.
- Migrate a copy, validate stable IDs and value types, then publish: temp file → fsync → atomic rename; keep the previous file until the new one
  re-reads and validates. Never key a migration on display names. `max_payload` = ADR share of `memory_budget_mb`; GUIDs (never handles) on disk.
- Fixtures: every released version leaves `tests/golden/saves/v<N>.sav` + `v<N>.expected.json` committed forever; a test migrates each to
  `kCurrentVersion` and compares with the expected JSON.

## 7. Gizmos, viewport and selection (rung 0/1 editors)

- Camera-relative gizmo: model translation = `to_camera_relative(pos, cam.position)` (world-ecs-and-lwc §9), view without translation; when
  `ImGuizmo::Manipulate(view, proj, op, mode, model, nullptr, snap)` returns true, set `pos = cam.position + {model[12], model[13], model[14]}` in
  double and record a `SetField` command; `ImGuizmo::IsUsing()` edges open/commit the transaction. Pass a conventional projection, not the
  reverse-Z/infinite-far one (probe the pinned ImGuizmo revision's depth handling at build time).
- Snaps (Ctrl toggles): translate 0.01, 0.1, 0.5, 1.0, 5.0 m; rotate 1°, 5°, 15°, 45°, 90°; scale 0.1× steps or power-of-2; modes local/world,
  screen-aligned/axis-aligned. Camera profiles (bound in a profile file): orbit (Alt+LMB orbit, Alt+MMB pan, Alt+RMB dolly, F frames selection) and
  fly (RMB-hold, WASD + QE, wheel = speed, Shift = sprint).
- Picking: render entity ids to an `R32_UINT` target, read the pixel under the cursor; marquee = frustum cull against the rectangle; Shift-click add,
  Ctrl-click toggle, Alt-click subtract; outline via Jump Flood (1–2 px). Four panes (top/front/side/perspective) cost ~4× GPU: render unfocused panes
  at reduced resolution.

## 8. Python tooling glue

`tools/codegen/gen_reflection.py` (libclang) emits `ComponentTraits` specializations until C++26 reflection lands: fail on any libclang diagnostic;
take only explicitly annotated definitions from project headers; reject private, anonymous, bit-field and duplicate members; dedupe canonical
declarations (USRs); declare every parsed header + the generator version as build dependencies; sort by qualified name; temp file → fsync → atomic
replace. Python orchestrates; C++ does the work.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| Exceptions, `std::string`, templates, C enums, RAII, unversioned structs across the C ABI | ABI breaks across compilers/languages | `extern "C"` + `noexcept` + fixed-width codes + `struct_size` |
| Persisting `Entity` handles or pointers | Invalid after reload/restart | Stable GUIDs remapped on load |
| Migration keyed on display names; deleting a migration | Old saves break | Stable ids; chain kept forever |
| Editor-only branches inside runtime systems | Divergent behaviour, ship bugs | Editor drives the engine through the C ABI |
| World mutation from editor/scripts mid-tick | Invalidates iteration (UB) | Command queue drained at barriers |
| Module-static mutable state in the gameplay module | Lost on hot-reload | ECS components / `save_transient` |
| Unloading a module while its function pointers live | Use-after-unload | Unload after barrier + job drain |
| Sim scripts using `pairs` order, `os.time`, unseeded `math.random` | Replay divergence | Sorted iteration, engine PCG32, sim clock |

## Fallback ladder

| Rung | Editor architecture | Trigger to step down (3 consecutive failing attempts) | What is lost |
| --- | --- | --- | --- |
| 0 | out-of-process managed editor over the C ABI | `build`/`unit` failures in the bridge or ABI validation, or no managed runtime on the host (`host-capabilities`) | — |
| 1 | in-engine Dear ImGui editor | `unit`/`sanitizers` failures in inspector/undo/gizmo integration | MVVM tooling, editor scripting in C#, docking outside the game window |
| 2 | data files + hot-reload only | — (bottom; exhausted ⇒ milestone `blocked`) | interactive inspector, gizmos, undo UI (undo core and save migrations remain: runtime features) |

`engine-architect escalate` takes each step (superseding ADR). Module, scripting and save failures block instead.

## Milestone acceptance

Unit tests (`tests/unit/`, label `unit`; degenerate cases also `degenerate`):
- C ABI: `capi_null_out_handle_invalid_argument`, `capi_out_handle_nulled_on_failure`, `capi_struct_size_zero_and_small_abi_mismatch`,
  `capi_struct_size_larger_accepted`, `capi_api_version_mismatch`, `capi_destroy_null_ok`, `capi_name_length_zero`, `capi_name_invalid_utf8_rejected`,
  `capi_component_set_size_mismatch`, `capi_last_error_truncates_and_reports_length`, `capi_header_compiles_as_c11`,
  `capi_tick_dt_negative_nan_inf_rejected_large_clamped`, `capi_null_world_and_null_data_invalid_argument` (tick, spawn, component_set).
- Module: `module_get_api_null_rejected`, `module_version_mismatch_keeps_old`, `module_schema_hash_change_refused`,
  `module_reload_failure_restores_old_schedule`, `module_transient_state_roundtrip` (state hash equal).
- Reflection: `layout_hash_changes_on_reorder_rename_or_type_change`, `inspector_rejects_nan_and_inf`, `range_clamps`.
- Undo: `undo_empty_history`, `redo_empty_history`, `history_full_checked_before_execute`, `capacity_zero_rejects_push`,
  `failed_execute_leaves_stacks_unchanged`, `compound_partial_failure_rolls_back`, `compound_compensation_failure_poisons`, `merge_within_window`,
  `merge_window_boundary` (Δ = window merges, window + 1 does not), `no_merge_after_undo`, `redo_cleared_by_push`.
- Save/prefab: `migrate_every_fixture_to_current`, `version_zero_unsupported`, `future_version_rejected`, `missing_migration_step`,
  `step_skipping_version_invalid`, `truncated_header`, `bad_magic`, `checksum_mismatch`, `payload_bytes_uint64_max_rejected_without_allocation`,
  `prefab_depth_8_ok_9_rejected`, `prefab_cycle_rejected`, `override_survives_rename_and_reparent`, `unknown_fields_preserved`.
- Lua (when bound): `lua_instruction_budget_exceeded_is_script_error`, `lua_sandbox_has_no_io_os_load`, `lua_random_uses_world_seed`,
  `lua_pairs_order_independent_hash` (two states, different seeds, same sim hash).

Gates (`python3 scripts/verify.py --milestone <ID>`): `configure`; `build` (C ABI target warning-free on both compilers); `unit`; `sanitizers`
(ASAN+UBSAN over C ABI, migrations, undo); `replay` — 600 frames with a forced module reload at frame 300 hash-equal to the run without reload, and
save at 300 → load → continue hash-equal to the uninterrupted run; `perf` — script time per tick p99 ≤ 0.2 × (1000 / `sim_tick_hz`) ms (policy share
in the ADR).

## Host cooperation

- `role_bindings["gameplay-scripting-and-editor"]` names the host role (gameplay/tools/editor domain); the builder delegates implementation to it as a
  subagent with this blueprint as the brief and keeps every gate itself.
- Load host path rules matching `engine/scripting/`, `engine/editor/`, `game/src/` before writing (gameplay rules often target `game/src/**`); host
  DoD items are appended to this acceptance list.
- Reviews: bound `architecture` (ABI, layering), `security` (sandbox, untrusted saves). Content: none required; viewport tests request
  `mesh_3d`/`sprite_2d` via Asset Request Briefs (`procedural_fallback`).

## Sources (verified 2026-12)

- Lua (release list; versions: probe at build time): https://www.lua.org/download.html ; manual: https://www.lua.org/manual/5.5/
- .NET hosting: https://learn.microsoft.com/en-us/dotnet/core/tutorials/netcore-hosting ; NativeAOT:
  https://learn.microsoft.com/en-us/dotnet/core/deploying/native-aot/
- `LibraryImport`: https://learn.microsoft.com/en-us/dotnet/standard/native-interop/pinvoke-source-generation
- Dear ImGui 1.92.x: https://github.com/ocornut/imgui/releases ; ImGuizmo (pin a commit): https://github.com/CedricGuillemet/ImGuizmo
- P2996 reflection: https://open-std.org/JTC1/SC22/WG21/docs/papers/2025/p2996r11.html ; compiler status (probe at build time):
  https://gcc.gnu.org/projects/cxx-status.html
- libclang Python bindings: https://libclang.readthedocs.io/ ; xxHash (XXH3): https://github.com/Cyan4973/xxHash
