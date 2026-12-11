# World, ECS and Large-World Coordinates — Blueprint

> **Load when** a milestone lists `world-ecs-and-lwc` (entity storage, queries, ECB, scheduling, LWC, cell
> streaming) or gates `replay`/`perf` on simulation state; always when `profile.world_scale == large_world_64bit`.
> · **Module paths** `engine/ecs/`, `engine/sim/`, `engine/streaming/`
> · **Tiers** tier1_indie (flat SoA / EnTT), tier2_aa (EnTT / Flecs), tier3_aaa (custom 16 KB archetype ECS)
> · **Prerequisite blueprints** `references/blueprints/core-memory-and-cpp23.md` (Handle, LinearAllocator,
> AllocTag), `references/blueprints/jobs-and-threading.md` (parallel scheduling; without it the scheduler runs
> single-thread)

Everything here extends the M0 `engine/ecs` (`World`, `WorldPosition`) and `engine/sim` (`FixedTimestep`,
`extract()`) seams. Gameplay code sees only the **World façade** — `Entity`, `World::query<Ts...>()`,
`World::ecb()`, `World::singleton<T>()` — so each storage step on the fallback ladder is an internal swap.
Gameplay never includes `entt/` or `flecs.h` directly.

## Decision summary

| Profile | Default | Choose the alternative when (measured, `perf` gate evidence) | Rung-1 fallback |
| --- | --- | --- | --- |
| tier1_indie, 2D | Flat SoA arrays per entity kind (bullet pool, actors) | EnTT 3.16 when distinct compositions > 4 or per-tick add/remove > 1% of live entities | already bottom rung |
| tier1_indie 3D, tier2_aa | EnTT 3.16 sparse sets; groups for hot joins | Flecs 4.1 when entity relationships / hierarchy queries / prefab inheritance live in ECS; custom archetype when ≥3-component joins take > 25% of the sim tick AND structural changes touch < 5% of entities per tick | flat SoA |
| tier3_aaa | Custom 16 KB-chunk archetype ECS (+ sparse-set side stores) | Flecs 4.1 (buy) when < 2 engineers can own ECS internals for the project lifetime | EnTT sparse sets |
| `bounded_fp32` | `WorldPosition` = float32, camera-relative rendering anyway | `large_world_64bit` when any reachable coordinate exceeds R_max(ε) = 2^(⌊log2 ε⌋ + 24) m (ε = 2^-10 m ≈ 1 mm ⇒ 16 384 m) | origin rebasing |
| `large_world_64bit` | `WorldPosition` = double; camera-relative float32 GPU upload | `CellPosition` (int64 cell + float offset) when `lockstep_cross_platform` needs uniform precision or integer cell keys drive streaming/interest | float32 + origin rebasing at deterministic ticks |
| XR (`xr_mode != none`) | as above; camera-relative per eye | — | — |
| VisualECS (GPU instances) | tier3 only (tier2 when GPU-driven rendering is a slice requirement) | > 100k visual-only instances per frame | GameplayECS instances + CPU culling |

Thresholds are policy defaults recorded in the milestone ADR; change them only with new `perf` evidence.

## 1. Storage models and the progression

| Model | Iteration | Add/remove component | Random access by entity | Use for |
| --- | --- | --- | --- | --- |
| Flat SoA per kind | Fastest, zero indirection | N/A (fixed kinds) | index | ≤ 4 fixed compositions (bullets, tiles) |
| Sparse set (EnTT) | Fast: dense arrays per component; joins probe | Cheap, no move | O(1) | Ad-hoc add/remove, editor tooling, tier1/2 |
| Archetype (16 KB chunk) | Contiguous SoA streams per chunk, prefetch + SIMD | Moves entity to another archetype (memcpy) | Indirect: slot → chunk → row | Iteration-dominated simulation, tier3 |
| Archetype + sparse hybrid | Tunable | Tunable | Tunable | One authoritative store per component type |

If the workload is structural-change-dominated rather than iteration-dominated, sparse-set is the honest choice.
Hybrid rules (tier3):

- Register an immutable `StoragePolicy` per component type when the world schema is built: `Archetype`,
  `SparseSet`, or `ExternalHandle`. Changing the policy is an offline schema migration, never a runtime switch.
- Archetype column: read with other hot components across many entities, stable composition, linear/SIMD.
  Sparse set: rare/optional, cold or large, frequently added/removed, accessed by entity or tools.
  ExternalHandle: variable-size payloads, graphs, physics SDK bodies, audio voices, GPU-owned data.
- Never move `Transform`/`Velocity` (frame-wide streams) into a sparse set for insertion convenience; never inline
  a 4 KB inventory blob in every chunk. Measure bytes scanned, join hit rate, structural moves, random lookups.
- The entity slot table is the authority for `{index, generation, alive}`. Sparse membership validates the
  generation, not just `entity.index`. Destroying an entity removes every sparse component it owns **before** the
  slot generation advances (keep a per-entity sparse-membership mask so destruction does not scan every pool).
- Sparse dense indices, archetype rows and chunk addresses are unstable: never serialize, replicate or expose them.
- Hybrid query planning: drive from the smallest required sparse set when that component is rare (validate the
  slot, resolve columns through the location table); otherwise drive from matching archetype chunks. Cache the plan
  and re-plan at a safe point when populations change materially.
- EnTT identifiers: declare a 64-bit entity type (`enum class entity : std::uint64_t {}`) so index and version
  get 32 bits each; the default 32-bit `entt::entity` has a much shorter version field (probe masks at build time).
  Emulate `Changed<T>` with `on_update` signals feeding a dirty set.

## 2. Entities, generations and the slot table

`Entity` is `engine::Handle<EntityTag>` from `engine/core/handle.h`: `{uint32 index; uint32 generation}`,
64-bit POD (restated below so the blocks compile standalone; `assets/cpp/handle_pool.h` is the pool template).

```cpp
#include <cstdint>
#include <expected>
#include <limits>
#include <type_traits>
#include <vector>

namespace engine::ecs {

struct Entity { std::uint32_t index = 0; std::uint32_t generation = 0; };   // index 0 = null
static_assert(sizeof(Entity) == 8 && std::is_trivially_copyable_v<Entity>);

inline constexpr std::uint32_t kDeadArchetype = std::numeric_limits<std::uint32_t>::max();
struct EntityLocation { std::uint32_t archetype, chunk, row, generation; bool retired; };

enum class EntityError : std::uint8_t { Null, OutOfRange, Stale, Full };

class SlotTable {
public:
    explicit SlotTable(std::uint32_t capacity) {           // persistent: reserved once, never grows in a tick
        slots_.resize(std::size_t{capacity} + 1, EntityLocation{kDeadArchetype, 0, 0, 1, false});
        free_.reserve(capacity);
        for (std::uint32_t i = capacity; i >= 1; --i) free_.push_back(i);
    }
    [[nodiscard]] std::expected<Entity, EntityError> create() noexcept {
        if (free_.empty()) return std::unexpected(EntityError::Full);
        const std::uint32_t i = free_.back(); free_.pop_back();
        return Entity{i, slots_[i].generation};
    }
    [[nodiscard]] std::expected<EntityLocation*, EntityError> resolve(Entity e) noexcept {
        if (e.index == 0) return std::unexpected(EntityError::Null);
        if (e.index >= slots_.size()) return std::unexpected(EntityError::OutOfRange);
        EntityLocation& s = slots_[e.index];
        if (s.retired || s.generation != e.generation) return std::unexpected(EntityError::Stale);
        return &s;
    }
    // Caller has already removed sparse components and the archetype row.
    [[nodiscard]] std::expected<void, EntityError> destroy(Entity e) noexcept {
        auto loc = resolve(e);
        if (!loc) return std::unexpected(loc.error());
        EntityLocation& s = **loc;
        s.archetype = kDeadArchetype;
        if (s.generation == std::numeric_limits<std::uint32_t>::max()) { s.retired = true; return {}; }
        ++s.generation;                                     // stale handles now fail resolve()
        free_.push_back(e.index);
        return {};
    }
private:
    std::vector<EntityLocation> slots_;
    std::vector<std::uint32_t> free_;
};

}  // namespace engine::ecs
```

- Generation defeats use-after-free: a captured `Entity` fails `generation == slots[index].generation` after
  destruction. A slot whose generation reaches `UINT32_MAX` is **retired**, never wrapped.
- Structural changes update the location record; the `Entity` value held by gameplay never changes.
- By-entity access costs one indirection (slot → chunk → row): design gameplay to iterate, not to chase entities.
- Runtime handles do not survive save/load: persist `StrongID<EntityGuidTag>` and remap on load.

## 3. 16 KB chunk layout (tier3 archetype backend)

```
Chunk (16 KB = 16384 B), one per archetype page:
┌──────────────────────────────────────────────┐ offset 0
│ ChunkHeader (64 B): archetype, count, capacity, chunk_index
├──────────────────────────────────────────────┤ offset 64 (16-B aligned columns)
│ Entity[N]      e0 e1 … e(N-1)                │ back-references for swap-remove fix-up
│ Position[N]    p0 p1 … p(N-1)                │ one contiguous stream per component
│ Velocity[N]    v0 v1 … v(N-1)                │
└──────────────────────────────────────────────┘
N = floor((16384 − 64) / (sizeof(Entity) + Σ sizeof(C_i))), decremented until all column padding fits.
Change versions live in the archetype: versions[chunk_index * columns + c] (filters never touch skipped chunks).
```

```cpp
#include <array>
#include <cstddef>
#include <span>

namespace engine::ecs {

inline constexpr std::size_t kChunkBytes = 16 * 1024;
inline constexpr std::size_t kChunkHeaderBytes = 64;      // == engine_pal kCacheLineBytes on x86-64
inline constexpr std::size_t kColumnAlign = 16;           // SIMD-friendly column starts
inline constexpr std::size_t kMaxColumns = 32;

struct alignas(64) ChunkHeader { std::uint32_t archetype, count, capacity, chunk_index; };
static_assert(sizeof(ChunkHeader) == kChunkHeaderBytes);

struct ColumnDesc { std::uint32_t size; std::uint32_t align; };   // tag components (size 0) get no column
struct ChunkLayout {
    std::uint32_t capacity = 0, column_count = 0;
    std::array<std::uint32_t, kMaxColumns + 1> offset{};          // [0] = Entity column
};

constexpr std::size_t align_up(std::size_t v, std::size_t a) { return (v + a - 1) & ~(a - 1); }

constexpr std::size_t layout_bytes(std::span<const ColumnDesc> cols, std::size_t n, ChunkLayout* out) {
    std::size_t at = kChunkHeaderBytes;
    if (out) out->offset[0] = static_cast<std::uint32_t>(at);
    at += n * sizeof(Entity);
    for (std::size_t i = 0; i < cols.size(); ++i) {
        at = align_up(at, cols[i].align > kColumnAlign ? cols[i].align : kColumnAlign);
        if (out) out->offset[i + 1] = static_cast<std::uint32_t>(at);
        at += n * cols[i].size;
    }
    return at;
}

// capacity == 0 means "row too large for a chunk": registration must use StoragePolicy::ExternalHandle.
constexpr ChunkLayout compute_layout(std::span<const ColumnDesc> cols) {
    ChunkLayout l{};
    if (cols.size() > kMaxColumns) return l;
    std::size_t row = sizeof(Entity);
    for (const ColumnDesc& c : cols) row += c.size;
    std::size_t n = (kChunkBytes - kChunkHeaderBytes) / row;
    while (n > 0 && layout_bytes(cols, n, nullptr) > kChunkBytes) --n;
    l.capacity = static_cast<std::uint32_t>(n);
    l.column_count = static_cast<std::uint32_t>(cols.size());
    layout_bytes(cols, n, &l);
    return l;
}

// Position(12 B) + Velocity(12 B): (16384 - 64) / 32 = 510 before padding, 509 after 16-B column alignment.
inline constexpr std::array<ColumnDesc, 2> kPosVel{{{12, 4}, {12, 4}}};
static_assert(compute_layout(kPosVel).capacity == 509);
static_assert(compute_layout(kPosVel).offset[2] % kColumnAlign == 0);

}  // namespace engine::ecs
```

- Components are plain data: `static_assert(std::is_trivially_copyable_v<T> && std::is_standard_layout_v<T>)` at
  registration; that is what makes "move entity = memcpy columns" legal. Non-trivial lifecycle only through explicit
  component traits with measured cost; no virtual ownership graphs in chunks.
- The chunk is the unit of parallelism (one job owns disjoint chunks) and of change-version tracking.
- Chunks come from a persistent pool of 16 KB blocks (`AllocTag::Ecs`); an emptied chunk returns to the pool.
  Fragmentation alarm: one archetype per entity ⇒ 16 KB per entity; `perf` reports `entities / (chunks × capacity)`.

## 4. Archetype graph and structural moves

```
Archetype{Position, Velocity} ──+Mesh──▶ Archetype{Position, Velocity, Mesh}
            │ ──−Velocity──▶ Archetype{Position}
```

Each archetype caches edges `ComponentId → ArchetypeId` for add and remove (a small sorted flat map), so "add
`Mesh`" is one edge lookup, not a hash of the new component set. A move:

1. Allocate a row in the destination archetype's last non-full chunk (or a new chunk).
2. `memcpy` each shared column from source row to destination row.
3. Default-initialise added components; drop removed ones.
4. Swap-remove from the source chunk (move its last row into the hole), then update the location records of both
   the moved entity and the swapped entity.

Swap-remove keeps chunks dense at the cost of reordering: **systems never depend on intra-chunk order**.

## 5. Typed cached queries and `Changed<T>`

`world.query<Position, Velocity, const Mesh>()` resolves its component set at compile time. Matching ("which
archetypes contain all of them") is computed once and cached; each newly created archetype is tested against live
queries and appended. Steady-state iteration does zero hashing. Filters: `With<T>`, `Without<T>`, `Changed<T>`,
`Maybe<T>`; keep them archetype- or chunk-resolvable so they prune whole chunks. `const T` = read access (no
dirtying, parallel with other readers); `T` = write access (bumps the chunk version on iteration). Iterate
chunk-by-chunk (outer loop = `parallel_for` over chunks), row-by-row inside over `std::span`s so it vectorizes.
Dynamic (runtime-descriptor) queries are editor/debug only.

```cpp
namespace engine::ecs {

// One monotonic uint64 world version, bumped once per system run: no wrap handling needed.
struct ChangeFilterState { std::uint64_t last_seen = 0; };         // per (system, Changed<T>) pair

// A chunk passes Changed<T> iff its column version is newer than what this consumer last saw.
[[nodiscard]] constexpr bool chunk_changed(std::uint64_t column_version, ChangeFilterState s) noexcept {
    return column_version > s.last_seen;    // skip chunks whose version <= last_seen
}
// Writer: version[chunk][col] = world_version for every chunk a writing query touched (even if a value is unchanged).
// Consumer: after the system finishes, last_seen = world_version at the system's start.
static_assert(chunk_changed(5, {4}) && !chunk_changed(4, {4}) && chunk_changed(1, {0}));

}  // namespace engine::ecs
```

Granularity is the chunk: touching one entity dirties the whole chunk (false positives accepted vs. per-entity
bookkeeping). Consumers: transform hierarchy rebuild, GPU instance re-upload, network delta replication.

## 6. Entity Command Buffers (ECB) and the structural barrier

Never create/destroy entities or add/remove components while iterating. Record into an ECB, play back at an
exclusive structural barrier. ECB storage comes from the frame `LinearAllocator` (reset with the frame).

Determinism invariant: the merge order must not depend on which worker ran a job. Key every command by
`(system_order, job_index, sequence)` — job partitioning is by chunk range and identical for any thread count —
and play back sorted by that key. "Per-worker" buffers are an allocation detail; the **key** is per job.

```cpp
#include <algorithm>

namespace engine::ecs {

enum class EcbOp : std::uint8_t { Create, Destroy, Add, Remove, Set };

struct EcbCommand {
    std::uint64_t key;            // system_order:16 | job_index:24 | sequence:24
    EcbOp op;
    std::uint32_t component;      // ComponentId, unused for Create/Destroy
    Entity target;                // placeholder (index has kPlaceholderBit) for not-yet-created entities
    std::uint32_t payload_offset, payload_bytes;   // into the frame-arena payload blob
};

inline constexpr std::uint32_t kPlaceholderBit = 0x8000'0000u;

[[nodiscard]] constexpr std::uint64_t ecb_key(std::uint32_t system_order, std::uint32_t job,
                                              std::uint32_t seq) noexcept {
    return (std::uint64_t{system_order & 0xFFFFu} << 48) | (std::uint64_t{job & 0xFF'FFFFu} << 24) |
           std::uint64_t{seq & 0xFF'FFFFu};
}

// Keys are unique, so std::sort yields one total order regardless of thread count or recording interleaving.
inline void sort_for_playback(std::span<EcbCommand> merged) noexcept {
    std::sort(merged.begin(), merged.end(),
              [](const EcbCommand& a, const EcbCommand& b) { return a.key < b.key; });
}

}  // namespace engine::ecs
```

Playback rules:

- Deferred `Create` returns a placeholder `Entity` (index | `kPlaceholderBit`, generation = local counter);
  playback creates the real entity and remaps every later command that names the placeholder.
- A command whose target is dead at playback (destroyed earlier in the same playback, or stale) is skipped and
  counted (`ecb.skipped_dead` stat, DEV log) — never UB, never an assert in SHIP.
- Batch like changes: consecutive commands moving entities into the same destination archetype move together.
- Sparse-set insert/remove goes through the same ECB and the same barrier (immediate swap-remove would also
  invalidate iteration and make ordering nondeterministic).
- Playback runs on any thread; exclusivity and the key order are the requirements, not the main thread.
- Sequence overflow (> 2^24 commands from one job) fails the record call with an error; split the job.

## 7. System access declarations and parallel scheduling

Each system declares read and write component sets (derived from query types: `const T` read, `T` write) plus
resource sets (singletons, external stores). Two systems conflict iff one writes what the other reads or writes;
read-read never conflicts. Edges follow registration order, so the same access sets yield the same DAG.

```cpp
#include <bitset>

namespace engine::ecs {

inline constexpr std::size_t kMaxComponentTypes = 256;
struct SystemAccess { std::bitset<kMaxComponentTypes> reads, writes; };

[[nodiscard]] inline bool conflicts(const SystemAccess& a, const SystemAccess& b) noexcept {
    return (a.writes & (b.reads | b.writes)).any() || (b.writes & (a.reads | a.writes)).any();
}

// Edge i -> j (i registered before j) for every conflicting pair; indegree-0 systems are ready.
inline std::vector<std::vector<std::uint16_t>> build_dag(std::span<const SystemAccess> systems) {
    std::vector<std::vector<std::uint16_t>> succ(systems.size());
    for (std::size_t i = 0; i < systems.size(); ++i)
        for (std::size_t j = i + 1; j < systems.size(); ++j)
            if (conflicts(systems[i], systems[j])) succ[i].push_back(static_cast<std::uint16_t>(j));
    return succ;                                   // built once at schedule compile, not per tick
}

}  // namespace engine::ecs
```

- A sparse `Inventory` write conflicts with every `Inventory` read/write regardless of physical store; partition
  parallel sparse iteration by non-overlapping dense pages.
- Intra-system parallelism: `parallel_for` over matching chunks (job system); no synchronization inside a system.
- After the DAG drains: ECB playback (the structural barrier), then `engine/sim` `extract()` builds the read-only
  `RenderSnapshot`. Without the job system the same DAG runs in topological registration order on one thread.

## 8. Singletons, relationships, GameplayECS vs VisualECS

- Gameplay singletons are components on a singleton entity: `world.singleton<InputState>()`. Core engine services
  (`IRenderer`, `IAudio`, `IXRBackend`, the job system) **never** live in the ECS: inject them.
- Hierarchy: `Parent{Entity}` component + separately maintained child lists (or a relationship store; Flecs
  provides one). Never rebuild a pointer-chasing scene graph.
- **GameplayECS** (CPU): logic, structural changes, relationships, change detection; thousands to hundreds of
  thousands of entities. **VisualECS** (tier3; GPU-resident): millions of visual-only instances (foliage, debris) in
  a persistent GPU instance buffer consumed by GPU-driven culling. One-way bridge: gameplay writes spawn/despawn/
  transform deltas (driven by `Changed<Transform>`); the GPU never writes back into GameplayECS.
- Right-sizing: unused machinery (VisualECS, change versions, hybrid planner) costs ~0 when no query uses it.

## 9. Large-World Coordinates (LWC)

float32 ulp at |x|: `ulp(x) = 2^(⌊log2|x|⌋ − 23)`; float64: `2^(⌊log2|x|⌋ − 52)`. Largest extent with ulp ≤ ε
(ε a power of two): `R_max(ε) = 2^(log2 ε + 24)`.

```cpp
namespace engine::ecs {

constexpr int floor_log2(double m) { int e = 0; while (m >= 2.0) { m *= 0.5; ++e; } while (m < 1.0) { m *= 2.0; --e; } return e; }
constexpr double pow2(int e) { double r = 1.0; for (; e > 0; --e) r *= 2.0; for (; e < 0; ++e) r *= 0.5; return r; }
constexpr double ulp_f32(double x) { return pow2(floor_log2(x < 0 ? -x : x) - 23); }
constexpr double ulp_f64(double x) { return pow2(floor_log2(x < 0 ? -x : x) - 52); }

static_assert(ulp_f32(1'000.0) == 0x1p-14);     // 1 km   -> 61.04 um
static_assert(ulp_f32(10'000.0) == 0x1p-10);    // 10 km  -> 0.9765625 mm
static_assert(ulp_f32(16'383.0) == 0x1p-10 && ulp_f32(16'384.0) == 0x1p-9);   // R_max(2^-10 m) = 16384 m
static_assert(ulp_f32(100'000.0) == 0x1p-7);    // 100 km -> 7.8125 mm
static_assert(ulp_f64(1.0e7) == 0x1p-29);       // 10 000 km -> 1.86 nm
static_assert(ulp_f64(1.496e11) == 0x1p-15);    // 1 AU   -> 30.5 um

// large_world_64bit: M0 WorldPosition becomes double; bounded_fp32 keeps float (ENGINE_LARGE_WORLD=OFF).
struct WorldPosition { double x, y, z; };
static_assert(sizeof(WorldPosition) == 24 && std::is_trivially_copyable_v<WorldPosition>);

// Alternative (ADR): integer cell + float offset, offset in [0, kCellMeters). Worst offset ulp = 2^(k-24) for
// kCellMeters = 2^k: k = 10 (1024 m) -> 2^-14 m = 61 um everywhere in the world.
inline constexpr float kCellMeters = 1024.0f;
struct CellPosition { std::int64_t cx, cy, cz; float ox, oy, oz; };
static_assert(ulp_f32(1023.9) == 0x1p-14);

struct Float3 { float x, y, z; };

// Subtract in double, round once: |error| <= ulp_f32(|p - cam|) / 2 + ulp_f64(|p|).
[[nodiscard]] constexpr Float3 to_camera_relative(const WorldPosition& p, const WorldPosition& cam) noexcept {
    return {static_cast<float>(p.x - cam.x), static_cast<float>(p.y - cam.y), static_cast<float>(p.z - cam.z)};
}

// For shaders that need absolute positions (noise, triplanar, world-space UV): hi + lo float pair.
struct SplitDouble { float hi, lo; };
[[nodiscard]] constexpr SplitDouble split(double v) noexcept {
    const float hi = static_cast<float>(v);
    return {hi, static_cast<float>(v - static_cast<double>(hi))};
}

}  // namespace engine::ecs
```

Invariants:

- **Camera-relative rendering in every profile** (also `bounded_fp32`): the view matrix has zero translation;
  per-instance translation = `to_camera_relative(pos, camera)` computed on the CPU in double during `extract()`.
  The GPU never sees absolute world coordinates; at a 10 km draw distance the float32 error is ≤ 0.49 mm (half
  ulp), sub-pixel. XR: one camera origin per frame (head pose), per-eye offsets applied in float32 afterwards.
- Simulation (`large_world_64bit`) runs in double for positions; velocities, rotations and local offsets stay float.
  Physics: Jolt `JPH_DOUBLE_PRECISION` (positions as doubles; never mix the define across binaries — CMake option
  spelling: probe at build time) or per-region physics scenes with local origins.
- **Origin rebasing** (fallback, or `bounded_fp32` worlds slightly above R_max): when |camera − origin| > R_max(ε)/2,
  shift origin by the camera's cell-snapped position. It touches every position (ECS, physics, particles in flight,
  audio emitters, cached matrices) at one barrier; in lockstep it happens at a tick derived from sim state, identical
  on all peers. Camera-relative is preferred: it is O(visible) per frame and has no global event.
- `CellPosition` normalisation after every write: `k = floor(o / kCellMeters); c += k; o -= k * kCellMeters;`
  then if `o >= kCellMeters` (rounding) `o -= kCellMeters, ++c`. Cell arithmetic overflow (|c| near INT64_MAX) is an
  error, not a wrap. NaN/Inf positions are rejected at the write site (`DEV_ASSERT` + error return).
- State hashing (`StateHasher`, replay gate) hashes positions as raw bits after canonicalising −0.0 → +0.0.

## 10. Async cell streaming with budgets

`engine/streaming/` owns a world grid (cell edge = `kCellMeters` or a multiple) and a state machine per cell:

```
Unloaded ─(in load radius)─▶ Requested ─(I/O job done)─▶ Loaded ─(barrier, budget)─▶ Instantiating ─▶ Active
   ▲                                                                                                   │
   └────────── Unloading ◀──(outside unload radius = load radius + hysteresis, ≥ 1 cell)──────────────────┘
```

- Load radius: `r_in ≥ view_distance + v_max × (t_io_p99 + t_instantiate)`, where `v_max` is the fastest camera
  or player speed (m/s) and the times are measured p99 latencies (s). Unload radius `r_out = r_in + max(cell, h)`.
- Priority = distance from the predicted position `p + v × t_io_p99`, then cell key (int64 triple) as tie-break.
- I/O and decode run on the dedicated I/O pool; the sim thread never blocks. Instantiation turns the cell file
  (entity GUIDs + component blobs) into ECB `Create`/`Set` batches at the structural barrier, capped per tick by
  `max_entities_per_tick` and `instantiate_ms ≤ 0.1 × frame_budget_ms` (policy default).
- Resident budget: `Σ cell_bytes ≤ streaming_share × memory_budget_mb` (share recorded in the milestone ADR);
  at the cap, evict the farthest `Active` cell outside `r_in` first; never evict inside `r_in`.
- Cross-cell references use stable GUIDs resolved through a GUID → `Entity` map; a missing target resolves to null.
- `lockstep_cross_platform`: activation of sim-relevant cells is a sim event decided from sim state at a tick;
  if data is late, the tick waits (logged) — I/O timing never changes simulation results.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| `GameObject`/virtual entity hierarchies | Cache misses, no parallelism, no change detection | Entities + plain-data components |
| Structural change during iteration | Moves chunk memory under the loop (UB) | ECB playback at the barrier |
| ECB merged in worker/thread order | Thread-count-dependent results break `replay` | `(system, job, sequence)` key sort |
| `std::unordered_map<Entity, T>` component storage | Hashing per access, unstable iteration order | Archetype column or sparse set |
| `std::shared_ptr` in components or per-frame paths | Atomic refcount ping-pong | `Handle<`Tag`>`, `StrongID<`Tag`>` |
| Serializing `Entity`, rows, chunk pointers | Unstable across sessions | Stable GUIDs remapped on load |
| Engine services as ECS components | Hidden global state | Dependency injection |
| Absolute world positions uploaded as float32 | Jitter > 1 mm beyond 16 km | Camera-relative float32 upload |
| Depending on intra-chunk or sparse dense order | Changes on swap-remove | Sort by entity index when order matters |
| Blocking file I/O in streaming | Frame hitch | I/O pool + ECB instantiation |

## Fallback ladder

| Rung | Storage | Trigger to step down (3 consecutive failing attempts) | What is lost |
| --- | --- | --- | --- |
| 0 | 16 KB-chunk archetype ECS | `unit`/`sanitizers`/`tsan` failures in chunk moves or ECB, or `perf` p99 over budget from structural-change cost | — |
| 1 | EnTT sparse sets | `perf` p99 still over budget, or EnTT integration fails `build`/`sanitizers` | chunk-granular `Changed<T>`, SIMD-perfect joins, VisualECS bridge simplicity |
| 2 | flat SoA arrays | — (bottom; exhausted ⇒ milestone `blocked`) | ad-hoc composition, generic queries, editor component add/remove |

Each step is taken by `engine-architect escalate`, which writes the superseding ADR; the World façade keeps game code
unchanged. The LWC choice is not on this ladder: `large_world_64bit` falls back only to float32 + origin rebasing.

## Milestone acceptance

Unit tests (`tests/unit/ecs_*.cpp`, label `unit`; degenerate cases also labelled `degenerate`):

- `slot_null_entity_rejected`, `slot_out_of_range_index` (index = `UINT32_MAX`), `slot_stale_after_destroy`,
  `slot_generation_retired_at_uint32_max`, `slot_table_full_returns_error` (capacity 0 and capacity N+1 creates).
- `chunk_layout_posvel_capacity_509`, `chunk_layout_row_larger_than_chunk_is_zero`, `chunk_layout_33_columns_rejected`,
  `chunk_tag_component_has_no_column`, `chunk_boundary_capacity_plus_one_opens_second_chunk`.
- `archetype_edge_cached` (second add uses the edge, zero set hashing), `swap_remove_fixes_moved_entity_location`.
- `query_empty_world_visits_nothing`, `query_new_archetype_appended_to_cache`, `changed_skips_unwritten_chunks`,
  `changed_first_run_sees_all` (last_seen = 0), `const_access_does_not_dirty`.
- `ecb_empty_playback_noop`, `ecb_destroy_then_add_same_entity_skipped_and_counted`, `ecb_placeholder_remap`,
  `ecb_merge_identical_for_1_and_8_threads` (same sorted key sequence and world hash), `ecb_sequence_overflow_errors`.
- `scheduler_read_read_parallel`, `scheduler_write_read_ordered_by_registration`.
- `lwc_ulp_constants` (static_asserts above), `lwc_camera_relative_error_bound_at_1e7m` (error ≤ ulp_f32(|Δ|)/2 +
  ulp_f64(1e7)), `lwc_nan_position_rejected`, `cell_normalize_negative_offset` (−0.5 → cell −1, 1023.5),
  `cell_normalize_offset_equal_cell_size`, `cell_overflow_near_int64_max_errors`.
- `streaming_hysteresis_no_thrash` (oscillate on the `r_in` boundary 100 ticks ⇒ ≤ 1 load + 0 unloads),
  `streaming_budget_caps_entities_per_tick`, `streaming_missing_cell_file_reports_error`.

Integration and gates (`python3 scripts/verify.py --milestone <ID>`):

- `replay`: 600-frame smoke with spawn/destroy churn; hash equal twice and with `--threads 1`; entities hashed in
  ascending entity-index order, never chunk order.
- `tsan`: ECB recording from 8 jobs + scheduler DAG, 0 reports. `sanitizers`: all ECS tests under ASAN+UBSAN.
- `perf` (`--bench 600`): ECS overhead (scheduling + ECB playback + query matching) p99 ≤ 0.1 × (1000 /
  `sim_tick_hz`) ms; streaming fly-through at `v_max`: no frame over `frame_budget_ms`, instantiation per frame
  ≤ 0.1 × `frame_budget_ms`; resident streaming bytes ≤ the ADR share of `memory_budget_mb`.
- `visual` (large_world_64bit): golden captured with the camera at (1e7, 0, 1e7) m equals the golden at the origin
  (SSIM ≥ threshold) — proves camera-relative upload.

## Host cooperation

- `role_bindings["world-ecs-and-lwc"]` names the host role (ECS/world/gameplay-engine domain); the builder delegates
  implementation to that role as a subagent with this blueprint as the brief and keeps all gates itself.
- Before writing under `engine/ecs/`, `engine/sim/`, `engine/streaming/`, load every host path rule whose glob
  matches; stricter rule wins (e.g. a host ban on templates in headers is honoured via explicit instantiation).
- Review goes to the bound `performance` and `architecture` review roles (chunk layout, ECB determinism).
- Content: `terrain_world` via an Asset Request Brief when cells need heightfields (`heightfield_exr`).

## Sources (verified 2026-12)

- EnTT 3.16.0 releases: https://github.com/skypjack/entt/releases ; wiki (sparse sets, groups, signals):
  https://github.com/skypjack/entt/wiki — 64-bit identifier masks: probe at build time.
- Flecs 4.1.x releases: https://github.com/SanderMertens/flecs/releases ; docs: https://www.flecs.dev/flecs/
- 16 KiB archetype chunks (prior art): https://docs.unity3d.com/Packages/com.unity.entities@1.4/manual/concepts-archetypes.html
- Double-precision world positions (prior art): https://dev.epicgames.com/documentation/en-us/unreal-engine/large-world-coordinates-in-unreal-engine-5
- Jolt `JPH_DOUBLE_PRECISION`: https://jrouwe.github.io/JoltPhysics/md__build_2_r_e_a_d_m_e.html ; release notes:
  https://jrouwe.github.io/JoltPhysics/md__docs_2_release_notes.html
- IEEE 754 binary32/binary64 spacing (ulp formula): https://en.wikipedia.org/wiki/Single-precision_floating-point_format
- Godot double-precision emulation for rendering: https://godotengine.org/article/emulating-double-precision-gpu-render-large-worlds
