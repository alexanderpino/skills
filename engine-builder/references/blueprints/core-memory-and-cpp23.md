# Core Memory and C++23 — Blueprint

> **Load when:** the first M1+ milestone that lists `core-memory-and-cpp23` (normally M1 "core runtime"), and any milestone whose
> `perf` or `sanitizers` gate fails on allocation, fragmentation or error-handling evidence ·
> **Module paths:** `engine/core/`, `engine/memory/` ·
> **Tiers:** `tier1_indie`, `tier2_aa`, `tier3_aaa` (tier3-only items are marked) ·
> **Prerequisite blueprints:** none (builds on the M0 skeleton: `assert.h`, `result.h`, `handle.h`, `strong_id.h`, `allocator.h`, `hash.h`, `profile.h`, `engine_pal`).

M0 names (`LinearAllocator`, `ScopedMarker`, `AllocTag`, `HOT_PATH_SCOPE`, `Handle<Tag>`, `HandlePool`, `StrongID<Tag>`,
`Result<T>`, `engine::expected`) keep their M0 header, namespace and spelling: extend, never fork. `engine/memory/` compiles
into `engine_core` (rank 1); add the folder to `tools/validators/layering_lint.py`'s rank-1 list in the same commit.

## Decision summary

| Concern | tier1_indie | tier2_aa | tier3_aaa | Choose the alternative when | Rung-1 fallback |
| --- | --- | --- | --- | --- | --- |
| Persistent tier | TLSF over one VM reservation | TLSF per subsystem pool (Render, Asset, Physics) | TLSF per pool + VM reserve/commit growth, sparse residency on GPU heaps | `std::pmr` pools when ≥ 90% of persistent bytes fall in ≤ 8 size classes (tag histogram) | `std::pmr::unsynchronized_pool_resource` per tag over the VM range |
| Frame + Scratch tiers | linear arena per frame in flight; `LinearAllocator` per worker + `ScopedMarker` | same | same + per-queue arenas for async compute uploads | never (cheapest possible allocators) | unchanged |
| Containers | `std::` + `std::pmr` | `std::pmr` or project-owned flat containers | evidence-driven: EASTL / own / `std::pmr` per module | a second ecosystem only with a measured allocator, ABI, determinism or binary-size need (ADR) | `std::pmr` |
| Errors | `std::expected` (via `engine::expected`) | same | same | exceptions only in tools/editor binaries | `Result<T>` everywhere |
| Modules | headers | headers; `import std` probe | leaf libraries (math, containers) | every target toolchain passes the module probe in CI | headers |

## 1. DOD (hot) vs SOLID (cold) — the profiler decides

- **Hot, data-heavy runtime → data-oriented, SOLID is a liability.** Per-entity/frame/pixel code (ECS systems, culling,
  animation eval, particles, render submission): "program to an interface" becomes virtual dispatch in an inner loop;
  "single responsibility" fragments a hot transform into cache-missing object graphs; DI containers hide allocation.
- **Cold, logic-heavy, change-driven code → SOLID earns its keep.** Editor, tooling, import orchestration, cook graph,
  HAL backend selection, game-mode rules, sessions: interfaces + dependency inversion for testability.
- **The dividing line is the profiler, not taste.** Hot path or bulk data ⇒ DOD, justify every abstraction against
  cache/bandwidth; orchestration or tooling ⇒ SOLID, justify every concretion against testability and churn. State the
  side in the system's header comment. (Data-oriented design ≠ data-driven config ≠ measurement-driven decisions.)

## 2. Three-tier allocators and the tagged `IAllocator` seam

| Tier | Lifetime | Allocator | Reset cadence |
| --- | --- | --- | --- |
| **Persistent** | engine / level lifetime | TLSF (two-level segregated fit) | shutdown or level unload |
| **Frame** | one frame (until its GPU fence retires) | linear bump, atomic offset | after fence of frame `N − frames_in_flight` |
| **Scratch** | one scope / one job | per-thread `LinearAllocator` + `ScopedMarker` | end of scope (`Rewind`) |

- No `new` / `malloc` in a per-frame path. Target: zero heap allocation inside `HOT_PATH_SCOPE` (§5 enforces it).
- Every allocation carries an `AllocTag`; each tag has a budget; current + peak are reported per frame.
- Σ tag budgets ≤ `profile.performance.memory_budget_mb × 2^20`; boot returns an error otherwise.
- The seam is virtual (cold side). Hot loops call the concrete allocator type; no virtual call per allocation in an inner loop.
- Allocators never fall back to the heap on exhaustion: they return `AllocError::OutOfMemory`.

```cpp
// engine/memory/include/engine/memory/iallocator.h
#pragma once
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include "engine/core/allocator.h"      // M0: AllocTag (must end with enumerator Count)
#include "engine/platform/expected.h"   // engine::expected / engine::unexpected
#include "engine/platform/platform.h"   // engine::pal::kCacheLineBytes
namespace engine::memory {
enum class AllocError : std::uint8_t { InvalidArgument, OutOfMemory, BudgetExceeded, NotOwned };
class IAllocator {   // cold-path seam: Persistent owners, std::pmr adapter, rung-2 system allocator
public:
    virtual ~IAllocator() = default;
    [[nodiscard]] virtual engine::expected<void*, AllocError>
        allocate(std::size_t size, std::size_t align, AllocTag tag) noexcept = 0;
    virtual void deallocate(void* p, std::size_t size, AllocTag tag) noexcept = 0;
    [[nodiscard]] virtual bool owns(const void* p) const noexcept = 0;
};
class TagBudgets {
public:
    static constexpr std::size_t kCount = static_cast<std::size_t>(AllocTag::Count);
    void set_budget(AllocTag t, std::size_t bytes) noexcept { budget_[idx(t)] = bytes; }
    [[nodiscard]] bool try_charge(AllocTag t, std::size_t bytes) noexcept {   // false ⇒ caller returns BudgetExceeded
        auto& c = used_[idx(t)];
        const std::size_t limit = budget_[idx(t)];
        std::size_t cur = c.used.load(std::memory_order_relaxed);
        do {
            if (cur > limit || bytes > limit - cur) return false;            // overflow-safe compare
        } while (!c.used.compare_exchange_weak(cur, cur + bytes, std::memory_order_relaxed));
        std::size_t pk = c.peak.load(std::memory_order_relaxed);
        while (cur + bytes > pk && !c.peak.compare_exchange_weak(pk, cur + bytes, std::memory_order_relaxed)) {}
        return true;
    }
    void release(AllocTag t, std::size_t bytes) noexcept { used_[idx(t)].used.fetch_sub(bytes, std::memory_order_relaxed); }
    [[nodiscard]] std::size_t peak(AllocTag t) const noexcept { return used_[idx(t)].peak.load(std::memory_order_relaxed); }
private:
    struct alignas(engine::pal::kCacheLineBytes) Counter {      // one line per tag: no false sharing
        std::atomic<std::size_t> used{0};
        std::atomic<std::size_t> peak{0};
    };
    static constexpr std::size_t idx(AllocTag t) noexcept { return static_cast<std::size_t>(t); }
    std::array<std::size_t, kCount> budget_{};
    std::array<Counter, kCount> used_{};
};
} // namespace engine::memory
```

## 3. Persistent tier: TLSF

O(1) alloc/free, bounded fragmentation, deterministic timing. Copy `assets/cpp/tlsf_allocator.h` to
`engine/memory/include/engine/memory/tlsf_allocator.h`; it must satisfy the index math and invariants below (normative).
Index math (Masmano et al.): `fl = floor(log2(size))`, `sl = (size >> (fl − SLI)) − 2^SLI`; sizes below
`kSmallBlock = 2^(SLI + kAlignLog2)` map linearly into row 0. Allocation rounds the request **up** to the next
second-level class before mapping, so every block in the found list fits (no list walk).

```cpp
// engine/memory/include/engine/memory/tlsf_index.h
#pragma once
#include <bit>
#include <cstddef>
#include <cstdint>
#include <optional>
namespace engine::memory::tlsf {
inline constexpr unsigned    kSLI        = 5;                          // log2(second-level lists)
inline constexpr unsigned    kSLCount    = 1u << kSLI;                 // 32
inline constexpr unsigned    kAlignLog2  = 4;                          // 16-byte granule
inline constexpr unsigned    kFLShift    = kSLI + kAlignLog2;          // 9
inline constexpr std::size_t kSmallBlock = std::size_t{1} << kFLShift; // 512 B
inline constexpr unsigned    kFLMax      = 40;                         // largest block class 2^40 B
inline constexpr unsigned    kFLCount    = kFLMax - kFLShift + 2;      // rows 0..32 → 33
inline constexpr std::size_t kMaxRequest = (std::size_t{1} << kFLMax) - 1;
struct Index { unsigned fl; unsigned sl; };
constexpr Index mapping_insert(std::size_t size) noexcept {          // free: block size → list
    if (size < kSmallBlock) return {0u, static_cast<unsigned>(size >> kAlignLog2)};
    const unsigned fl = static_cast<unsigned>(std::bit_width(size)) - 1u;   // floor(log2(size))
    const unsigned sl = static_cast<unsigned>(size >> (fl - kSLI)) - kSLCount;
    return {fl - kFLShift + 1u, sl};
}
constexpr std::optional<Index> mapping_search(std::size_t size) noexcept { // allocate: round up first
    if (size == 0 || size > kMaxRequest) return std::nullopt;
    if (size >= kSmallBlock) {
        const unsigned fl = static_cast<unsigned>(std::bit_width(size)) - 1u;
        size += (std::size_t{1} << (fl - kSLI)) - 1u;
    }
    return mapping_insert(size);
}
struct Bitmaps { std::uint64_t fl = 0; std::uint32_t sl[kFLCount] = {}; };
constexpr std::optional<Index> find_suitable(const Bitmaps& b, Index i) noexcept {
    std::uint32_t sl_map = b.sl[i.fl] & (~0u << i.sl);
    if (sl_map == 0) {
        const std::uint64_t fl_map = b.fl & (~std::uint64_t{0} << (i.fl + 1u));
        if (fl_map == 0) return std::nullopt;                         // out of memory
        i.fl = static_cast<unsigned>(std::countr_zero(fl_map));
        sl_map = b.sl[i.fl];
    }
    return Index{i.fl, static_cast<unsigned>(std::countr_zero(sl_map))};
}
static_assert(kSmallBlock / kSLCount == (std::size_t{1} << kAlignLog2));
static_assert(mapping_insert(511).fl == 0 && mapping_insert(511).sl == 31 && mapping_insert(512).fl == 1);
static_assert(mapping_insert(512).sl == 0 && mapping_insert(1023).fl == 1 && mapping_insert(1023).sl == 31);
static_assert(mapping_insert(1024).fl == 2 && mapping_insert(1024).sl == 0 && mapping_search(513)->fl == 1);
static_assert(mapping_search(513)->sl == 1);   // 513 rounds up to the 528 class
static_assert(mapping_insert(kMaxRequest).fl == kFLCount - 2);    // pools are < 2^40 B
static_assert(mapping_search(kMaxRequest)->fl == kFLCount - 1);   // round-up row: always empty ⇒ OOM
static_assert(!mapping_search(0) && !mapping_search(kMaxRequest + 1));
} // namespace engine::memory::tlsf
```

Block layout and invariants:
- Header `{ BlockHeader* prev_phys; std::size_t size_and_flags; }` precedes the payload (bit 0 = this block free, bit 1 =
  previous physical block free); free blocks add `{ next_free, prev_free }` in their payload. Sizes are multiples of 16;
  minimum block = 32 B so a free block can hold its links.
- No two physically adjacent free blocks ever exist: `free` coalesces with both neighbours before insertion.
- `sl[fl]` bit `s` set ⇔ list `(fl, s)` non-empty; `fl` bit set ⇔ `sl[fl] != 0`. Assert both after every operation in dev.
- After freeing everything, the pool holds exactly one free block of the original usable size (coalescing test).
- Alignment > 16: over-allocate `size + align` and split the leading gap into a free block (gap ≥ 32 B or bump to next).
- Not thread-safe: one TLSF per owning thread/subsystem, or a `std::mutex` on cold paths only (loads, streaming).

## 4. Frame and Scratch tiers

```cpp
// engine/memory/include/engine/memory/frame_arena.h — shared by all workers of one frame
#pragma once
#include <atomic>
#include <cstddef>
#include "engine/memory/iallocator.h"
namespace engine::memory {
class FrameArena {
public:
    static constexpr std::size_t kMaxAlign = 4096;   // base is page-aligned (VM reserve), so offset alignment = address alignment
    FrameArena(std::byte* base, std::size_t capacity) noexcept : base_(base), capacity_(capacity) {}
    [[nodiscard]] engine::expected<void*, AllocError> allocate(std::size_t size, std::size_t align) noexcept {
        if (base_ == nullptr || size == 0 || align == 0 || align > kMaxAlign || (align & (align - 1)) != 0)
            return engine::unexpected(AllocError::InvalidArgument);
        std::size_t cur = offset_.load(std::memory_order_relaxed);
        for (;;) {
            if (align - 1 > capacity_ || cur > capacity_ - (align - 1)) return engine::unexpected(AllocError::OutOfMemory);
            const std::size_t aligned = (cur + (align - 1)) & ~(align - 1);
            if (size > capacity_ - aligned) return engine::unexpected(AllocError::OutOfMemory);
            if (offset_.compare_exchange_weak(cur, aligned + size, std::memory_order_relaxed))
                return static_cast<void*>(base_ + aligned);
        }
    }
    // Only at the frame boundary: this arena's GPU fence retired and no job of its frame is alive.
    void reset() noexcept { const std::size_t u = offset_.exchange(0, std::memory_order_relaxed); if (u > high_water_) high_water_ = u; }
    [[nodiscard]] std::size_t high_water() const noexcept { return high_water_; }
private:
    std::byte* base_;
    std::size_t capacity_;
    alignas(engine::pal::kCacheLineBytes) std::atomic<std::size_t> offset_{0};
    std::size_t high_water_ = 0;
};
} // namespace engine::memory
```

- One `FrameArena` per frame in flight (`frames_in_flight` = 2 or 3); index = `frame_number % frames_in_flight`.
- `relaxed` suffices: the CAS only hands out disjoint ranges; contents are published through job counters (acq/rel).
- Capacity per arena = measured `high_water() × 1.25`, rounded up to the VM page; the budget lives under its tag.
- Scratch: one M0 `LinearAllocator` per worker, carved from a Persistent VM range at job-system start, used inside a
  `ScopedMarker`. Resolve the current worker's scratch **at allocation time**; never cache it across a wait or suspension
  (a fiber/coroutine may resume on another worker). Markers from another allocator, from before `Reset()`, or beyond the
  current offset are rejected (`Rewind` returns false).

## 5. Hot-path guard (debug zero-allocation check)

`HOT_PATH_SCOPE()` (M0 macro) must expand to a `HotPathScope` object (replace a no-op M0 body). The guard TU replaces global
`operator new`/`delete` when `ENGINE_HOT_PATH_GUARD=ON` (presets `ci`, `dev`; OFF in `asan`/`tsan`: sanitizers interpose).

```cpp
// engine/memory/include/engine/memory/hot_path.h
#pragma once
#include <atomic>
#include <cstdint>
namespace engine::memory {
inline thread_local int t_hot_path_depth = 0;
inline std::atomic<std::uint64_t> g_hot_path_violations{0};   // read by tests and by --bench → perf.json
struct HotPathScope {
    HotPathScope() noexcept { ++t_hot_path_depth; }
    ~HotPathScope() noexcept { --t_hot_path_depth; }
    HotPathScope(const HotPathScope&) = delete;
};
inline void note_heap_allocation() noexcept {
    if (t_hot_path_depth > 0) g_hot_path_violations.fetch_add(1, std::memory_order_relaxed);
}
} // namespace engine::memory
```

```cpp
// engine/memory/src/hot_path_guard.cpp (only when ENGINE_HOT_PATH_GUARD=ON)
#include <cstdlib>
#include <new>
#include "engine/memory/hot_path.h"
#include "engine/platform/memory.h"   // engine::pal::aligned_malloc / aligned_free (PAL owns the OS spelling)
namespace {
void* checked(void* p) noexcept { if (p == nullptr) std::abort(); return p; }   // runtime OOM in global new is fatal
}
void* operator new(std::size_t n) { engine::memory::note_heap_allocation(); return checked(std::malloc(n ? n : 1)); }
void* operator new[](std::size_t n) { engine::memory::note_heap_allocation(); return checked(std::malloc(n ? n : 1)); }
void* operator new(std::size_t n, std::align_val_t a) {
    engine::memory::note_heap_allocation(); return checked(engine::pal::aligned_malloc(n ? n : 1, static_cast<std::size_t>(a)));
}
void* operator new[](std::size_t n, std::align_val_t a) { return ::operator new(n, a); }
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }
void operator delete(void* p, std::align_val_t) noexcept { engine::pal::aligned_free(p); }
void operator delete[](void* p, std::align_val_t) noexcept { engine::pal::aligned_free(p); }
void operator delete(void* p, std::size_t, std::align_val_t a) noexcept { ::operator delete(p, a); }
void operator delete[](void* p, std::size_t, std::align_val_t a) noexcept { ::operator delete(p, a); }
```

Dev builds `DEV_ASSERT(g_hot_path_violations == 0)` at frame end; tests read the counter; `--bench` writes
`"hot_path_allocs"` into `build/perf.json` and the milestone fails unless it is 0.

## 6. Virtual-memory seam (in `engine_pal`, no `engine_core` include)

```cpp
// engine/platform/include/engine/platform/memory.h
#pragma once
#include <cstddef>
#include "engine/platform/expected.h"
#include "engine/platform/platform.h"   // pal::PalError
namespace engine::pal {
struct VmRange { std::byte* base = nullptr; std::size_t size = 0; };
[[nodiscard]] std::size_t vm_page_size() noexcept;              // probe: 4 KiB x86_64, 16 KiB macOS arm64
[[nodiscard]] std::size_t vm_reserve_granularity() noexcept;    // probe: 64 KiB Windows, page size elsewhere
[[nodiscard]] engine::expected<VmRange, PalError> vm_reserve(std::size_t bytes) noexcept;          // address space only
[[nodiscard]] engine::expected<void, PalError> vm_commit(std::byte* p, std::size_t bytes) noexcept;  // page-aligned
[[nodiscard]] engine::expected<void, PalError> vm_decommit(std::byte* p, std::size_t bytes) noexcept;
void vm_release(VmRange range) noexcept;
[[nodiscard]] void* aligned_malloc(std::size_t size, std::size_t align) noexcept;  // align = power of two
void aligned_free(void* p) noexcept;
} // namespace engine::pal
```

| Operation | Linux / macOS | Windows |
| --- | --- | --- |
| reserve | `mmap(nullptr, n, PROT_NONE, MAP_PRIVATE\|MAP_ANONYMOUS\|MAP_NORESERVE, -1, 0)` | `VirtualAlloc(nullptr, n, MEM_RESERVE, PAGE_NOACCESS)` |
| commit | `mprotect(p, n, PROT_READ\|PROT_WRITE)` | `VirtualAlloc(p, n, MEM_COMMIT, PAGE_READWRITE)` |
| decommit | `madvise(p, n, MADV_DONTNEED)` then `mprotect(p, n, PROT_NONE)` | `VirtualFree(p, n, MEM_DECOMMIT)` |
| release | `munmap(base, size)` | `VirtualFree(base, 0, MEM_RELEASE)` |
| aligned heap | `posix_memalign` / `free` | `_aligned_malloc` / `_aligned_free` |

Reserve = 2 × tag budget, commit on demand in 2 MiB steps; tier3 may back Persistent/Frame with 2 MiB large pages (probe privilege at build time).

## 7. Container policy, `std::pmr`, ownership

- No default ecosystem. Choose EASTL, project-owned containers, `std::pmr` or `std::` per module from allocator, ABI,
  determinism, tooling and binary-size evidence; no parallel ecosystem without a measured need (ADR); never
  `reinterpret_cast` between container shells of different libraries (copy/move element-wise).
- Hot lookups: open-addressing flat hash maps keyed by `StrongID<Tag>` or pre-hashed ids; `std::unordered_map` is cold-only.
- Ownership: `std::unique_ptr` default; `std::shared_ptr` only where ownership is genuinely shared (editor-layer asset refs,
  third-party SDK hand-offs) and never per frame (atomic refcount = cache-line ping-pong); raw `T*` = non-owning observer
  with the owner named in a comment; `Handle<Tag>` for gameplay references; `StrongID<Tag>` for stable ids.

`std::pmr` bridge: `engine/memory/include/engine/memory/pmr_adapter.h` defines `final class PmrAdapter : public
std::pmr::memory_resource` holding `IAllocator*` + `AllocTag`; `do_allocate` forwards and `FATAL_ASSERT`s on failure (a
`memory_resource` may not return null), `do_deallocate` forwards size + tag, `do_is_equal` compares object identity.

`Handle<Tag>` (M0 `handle.h`, generation+slot): 64-bit POD `{ uint32_t index; uint32_t generation; }`; index 0 is permanently
null; generations start at 1; a slot reaching `UINT32_MAX` is **retired**, never wrapped (no resurrection of an ancient
handle); `resolve` → `engine::expected<T*, HandleError>` (`Null | OutOfRange | Stale | Destroyed | Full`); resolved pointers
never escape a sync interval in which destruction can occur; handles do not survive save/load (persist `StrongID<Tag>`
GUIDs, remap). `StrongID<Tag>` is a phantom-typed `uint64_t`: `f(AssetId, EntityGuid)` called as `f(entity, asset)` fails to compile.

## 8. Errors: `std::expected` backbone, exceptions, assertions, crashes

- Expected failures return `Result<T>` = `engine::expected<T, Error>`; subsystem enums (`LoadError`, `AllocError`) are typed,
  `[[nodiscard]]`, switched exhaustively. Never `.value_or()` on a real error path; propagate to a logging boundary.
- **Polyfill note:** `engine::expected` = `std::expected` when `__cpp_lib_expected` is defined, else the M0 polyfill.
  Clang < 19 + libstdc++ ships `<expected>` without `__cpp_lib_expected` (libstdc++ requires `__cpp_concepts >= 202002L`,
  clang 18 reports `201907L`; observed on this build host, clang 18.1.3 + libstdc++ 13).
- Exceptions policy by boundary: engine runtime never throws and never lets a third-party exception escape (wrap, convert to
  `engine::expected`); tools/editor binaries may throw internally; the C ABI is `noexcept`; coroutine
  `unhandled_exception()` → `std::terminate()`. `-fno-exceptions` on runtime targets needs an ADR covering every dependency.
- Assertion tiers (M0 `assert.h`), expressions side-effect free:
  - `DEV_ASSERT(cond, msg)` — dev-only, compiled out in ship (condition **not evaluated**); impossible states, indexing, hot-path args.
  - `SHIP_ASSERT(cond, msg)` — always on, logs + telemetry, does **not** crash; recoverable breaches ("material slot count exceeded, clamping"). Telemetry, not control flow.
  - `FATAL_ASSERT(cond, msg)` — always on, writes a minidump, `std::abort()`; corruption (descriptor heap overflow, allocator double free).
    Untrusted input is never asserted away: explicit branch → `SHIP_ASSERT(false, …)` + `return engine::unexpected(…)`.
- Crash seam `engine/platform/crash.h`: `pal::install_crash_handler(const CrashConfig&)` (annotations: build id, commit,
  milestone); out-of-process minidumps (Crashpad) on desktop, SDK writers on NDA consoles; GPU hangs via D3D12 DRED
  breadcrumbs and vendor GPU-crash SDKs; dedupe by top-5 frame hash; symbols keyed by build id. `detail::capture_stack()`
  uses `<stacktrace>` only under `__cpp_lib_stacktrace` (GCC links `-lstdc++exp`; probe per toolchain), else the unwinder.
- Graceful degradation: features keyed on capability queries, never platform ids; adjacent fallback rungs differ in quality, not correctness.

## 9. C++23 feature gates, C++26 horizon, modules, concepts, coroutines

| Facility | Gate | Observed on this build host | Fallback |
| --- | --- | --- | --- |
| `std::expected` | `__cpp_lib_expected` | GCC 13 yes; clang 18 + libstdc++ no | M0 polyfill |
| deducing `this` | `__cpp_explicit_this_parameter` | neither GCC 13 nor clang 18 define it | CRTP |
| `std::mdspan` | `__cpp_lib_mdspan` | absent in libstdc++ 13 | own strided view |
| `<stacktrace>` | `__cpp_lib_stacktrace` | 202011L on both (libstdc++) | platform unwinder |
| multidim `operator[]` | `__cpp_multidimensional_subscript` | 202211L on both | `at(x, y, z)` |
| `std::move_only_function` | `__cpp_lib_move_only_function` | 202110L on both | function pointer + payload |
| reflection (P2996) | `__cpp_impl_reflection` / `__cpp_lib_reflection` | absent | generated `ComponentTraits<T>` |
| contracts (P2900) | `__cpp_contracts` | absent | `engine::expected` checks + asserts |
| senders (P2300) | `__cpp_lib_senders` | absent | job system continuations |

C++26 values (cppreference): `__cpp_contracts` 202502L, `__cpp_lib_senders` 202406L, `__cpp_impl_reflection` 202603L — they
move until toolchains ship: gate on `defined()`, record the probed value. Pattern matching is not in C++26 (use `std::visit`
+ overload set); `__cpp_lib_execution` is the C++17 policies macro, not senders. `engine/core/include/engine/core/feature_gates.h`
includes `<version>` and maps every row to `ENGINE_HAS_<X>` = 1/0 via `#if defined(<macro>)`; code branches on `ENGINE_HAS_*`,
never on compiler versions. Modules: headers are the baseline; leaf libraries first, only when every target toolchain passes
a module probe in CI; ship header + module interface in transition; modules export no macros; BMIs are compiler-specific.

```cpp
// engine/core/include/engine/core/concepts.h
#pragma once
#include <concepts>
#include <type_traits>
#include "engine/memory/iallocator.h"
namespace engine {
template <class T>   // archetype chunk storage constraint
concept Component = std::is_trivially_copyable_v<T> && std::is_standard_layout_v<T> && sizeof(T) <= 256;
template <class A>   // bump tiers (FrameArena, LinearAllocator) reclaim only in bulk: no per-allocation free
concept BumpAllocator = requires(A a, std::size_t n, std::size_t align) {
    { a.allocate(n, align) } -> std::same_as<engine::expected<void*, memory::AllocError>>;
    { a.reset() } noexcept;
};
template <class A>   // free-list tiers (TLSF, pools) refine with individual free + ownership query
concept FreeListAllocator = BumpAllocator<A> && requires(A a, void* p, std::size_t n) {
    { a.deallocate(p, n) } noexcept;
    { a.owns(p) } -> std::convertible_to<bool>;
};
} // namespace engine
```

Coroutines (I/O, sequences, dialogue), frame-affine: promise `operator new` uses a long-lived coroutine pool, never a Frame
arena that resets while suspended; resume only through the scheduler at a named phase (`co_await next_phase(Phase::PreSim)`);
the scheduler owns the frame after `start()`; `final_suspend` publishes the result and queues destruction at a safe point;
cancellation also retires through the scheduler; no fire-and-forget without a supervisor consuming the error.

## Forbidden in this domain

| Pattern | Why | Use instead |
| --- | --- | --- |
| `new` / `malloc` in a per-frame path | heap cost, fragmentation, contention | Frame / Scratch tier |
| `std::shared_ptr` for gameplay refs or per frame | atomic refcount cache-line ping-pong | `Handle<Tag>` |
| Exceptions across engine or C ABI boundaries | uncontrolled ABI, size, failure behaviour | `engine::expected` |
| Strings as runtime identifiers | hash per frame, cache misses | `StrongID<Tag>` / pre-hashed id |
| Side effects inside `DEV_ASSERT` | vanish in ship builds | compute first, assert the value |
| Unguarded C++26 facility | breaks lagging SDKs | `feature_gates.h` + C++23 fallback |
| Heap fallback on arena exhaustion | hides budget bugs | `AllocError::OutOfMemory` + tag telemetry |
| `std::hardware_destructive_interference_size` in a header | GCC `-Winterference-size` fails `-Werror`; value varies with `-mtune` | `engine::pal::kCacheLineBytes` |

## Fallback ladder

TLSF + linear frame + per-thread scratch → linear + scratch + `std::pmr` pools → system allocator behind the tagged `IAllocator` seam

| Rung | Trigger (3 failed attempts on the same gate) | What is lost |
| --- | --- | --- |
| 0 → 1 | `sanitizers` (TLSF corruption/coalescing reports) or `unit` TLSF invariant tests | O(1) worst-case free; fragmentation bound becomes the pool's |
| 1 → 2 | `sanitizers` or `perf` (pool overhead or `hot_path_allocs > 0` from pool refills) | deterministic timing and per-pool locality; budgets still enforced per tag |

Ladder exhausted ⇒ milestone `blocked`; in `co_architect` mode hand it to the human.

## Milestone acceptance

Unit tests (`tests/unit/memory/`, `tests/unit/core/`, label `unit`; degenerate cases label `degenerate`):
- `tlsf_mapping`: compile-time asserts above + runtime sweep of every size 1..65 536 (inserted class ≤ size < next class).
- `tlsf_degenerate`: size 0 → `InvalidArgument`; `SIZE_MAX`, `kMaxRequest + 1` → `OutOfMemory` (no wrap in round-up);
  align 0, 3, 48 → `InvalidArgument`; free(`nullptr`) no-op; foreign pointer → `NotOwned` in dev.
- `tlsf_soak`: 100 000 seeded (PCG32, seed 1234) alloc/free ops vs a shadow model; no overlap; bitmaps consistent; free all ⇒ one block.
- `frame_arena`: zero size, exhaustion at exactly `capacity`, align 4096, `INT_MAX` request, `SIZE_MAX` request, reset;
  label `threading`: W threads × 10 000 allocations, ranges pairwise disjoint. `scoped_marker`: foreign, stale, nested.
- `hot_path_guard`: `new` inside `HOT_PATH_SCOPE()` raises the counter by exactly 1; nested scopes; outside 0. `feature_gates`: logs probed values.
- `tag_budgets`: budget 0 rejects all; no overflow at `bytes = SIZE_MAX`; peak; Σ budgets > `memory_budget_mb × 2^20` ⇒ boot error.
- `vm_seam`: reserve 0 → error; reserve 1 GiB, commit one page, write, decommit, release.
- `handles_ids`: null handle, stale generation, retire at `UINT32_MAX` (test hook), `static_assert(sizeof(Handle<T>) == 8)`,
  `static_assert(!std::is_convertible_v<StrongID<A>, StrongID<B>>)`.
- `assert_tiers`: `DEV_ASSERT` condition with a side-effect counter is not evaluated when `ENGINE_CONFIG_DEV=0`;
  `SHIP_ASSERT` returns; a `FATAL_ASSERT` executable registered with ctest `WILL_FAIL TRUE`.

Gates: `configure`, `build` (GCC + clang presets, proves the polyfill path), `unit`, `sanitizers`, `tsan` (frame arena,
tag budgets), `perf`: `hot_path_allocs == 0` over `--bench 600`, allocator zones (`PROFILE_SCOPE("alloc")`) ≤
`0.02 × frame_budget_ms` per frame as a target, and `max(Σ tag peaks) ≤ memory_budget_mb × 2^20`.

## Host cooperation

- `role_bindings["core-memory-and-cpp23"]` names the host role for core/memory work; the builder delegates implementation
  to it as a subagent with this file as the brief and keeps running `scripts/verify.py` itself.
- Before writing under `engine/core/` or `engine/memory/`, load every host path rule whose glob matches; stricter wins.
- Host Definition of Done items join this acceptance; bound architecture + performance review roles review allocator and
  error-model changes. No content capability roles (no Asset Request Briefs) are requested.

## Sources (verified 2026-12)

- TLSF: Masmano et al., "TLSF: a new dynamic memory allocator for real-time systems", ECRTS 2004 — https://doi.org/10.1109/EMRTS.2004.1311009 ; implementation https://github.com/mattconte/tlsf
- Feature-test macros (C++26 values move; probe at build time): https://en.cppreference.com/w/cpp/feature_test.html ; libc++ status https://libcxx.llvm.org/FeatureTestMacroTable.html
- P2996 reflection https://wg21.link/p2996 ; P2900 contracts https://wg21.link/p2900 ; P2300 `std::execution` https://wg21.link/p2300
- GCC `-Winterference-size` (C++ dialect options) https://gcc.gnu.org/onlinedocs/gcc/C_002b_002b-Dialect-Options.html
- CMake 4.2 release notes (`import std` support) https://cmake.org/cmake/help/v4.2/release/4.2.html — module adoption: probe at build time
- Mike Acton, "Data-Oriented Design and C++", CppCon 2014 — https://www.youtube.com/watch?v=rX0ItVEVjHc
- Clang/libstdc++ `std::expected` gap and `-lstdc++exp`: observed on this build host (GCC 13.3, clang 18.1.3); re-probe per toolchain.
